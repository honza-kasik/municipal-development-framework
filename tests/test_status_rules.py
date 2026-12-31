import copy
import csv
import json

import pytest

from municipal_framework import composition, publication_composition, status_rules
from municipal_framework.domains import find_domain
from tests import test_composition as ct
from tests import test_composition_spatial as cst


def _compose_all(tmp_path):
    checkpoint, _ = composition.run(
        ct.NAME,
        district=ct.DISTRICT,
        domains="all",
        runs_root=cst.make_nine_domain_workspace(tmp_path),
        out=tmp_path / "out",
        offline=True,
    )
    return tmp_path / "out" / "results" / checkpoint["fingerprint"], checkpoint


def _read(result, name):
    return json.loads((result / name).read_text(encoding="utf-8"))


def test_every_listed_status_is_consistent():
    for name, status in status_rules.VALUE_STATUSES.items():
        assert name == name.casefold()
        assert status.consumption in status_rules.CONSUMPTION_STATUSES
        assert status.display in status_rules.VALUE_STATUSES
        assert status.meaning
    assert not set(status_rules.METRIC_STATUSES) & set(status_rules.VALUE_STATUSES)
    assert status_rules.ACCEPTED_COMPOSITION_STATES <= set(status_rules.RUN_STATES)


def test_unknown_statuses_never_allow_use():
    for misspelt in ("unavailble", "rejcted", "validated!"):
        assert not status_rules.is_usable(misspelt)
        assert status_rules.forbids_use(misspelt)
        assert not status_rules.row_usable(misspelt)
        assert not status_rules.finding_usable({"usable": True, "consumption_status": misspelt})
        assert status_rules.status_policy(misspelt)[:2] == (False, "unavailable")
        assert status_rules.settle(misspelt) == ("unavailable", False)
    # A status that forbids use wins over a consumption status given by the caller.
    assert status_rules.settle("suppressed", "limited", True) == ("unavailable", False)
    assert status_rules.settle("invalid", "conditional", True) == ("rejected", False)
    assert status_rules.settle("observed", "conditional") == ("conditional", True)
    assert not status_rules.finding_usable({"usable": True})
    assert status_rules.row_usable(None)
    assert status_rules.row_usable("verified")
    reasons = "act_version_not_validated; national_tax_collections_not_available_for_year"
    assert status_rules.classify_metric(reasons) == ("unavailable", "unavailable", None)
    assert status_rules.classify_metric("verified; mystery")[2]
    assert status_rules.refusal_reason("rejected", None) == "metric_status_not_usable"
    assert status_rules.refusal_reason("act_version_not_validated", None) == (
        "metric_status_not_usable:act_version_not_validated"
    )
    assert not status_rules.forbids_use(None)


def test_verified_construction_years_count_as_covered(tmp_path):
    table = tmp_path / "annual_construction.csv"
    table.write_text(
        "municipality_code,year,status,population_status,completion_status\n"
        "1,2020,verified,verified,verified\n"
        "1,2021,limited,verified,limited\n"
        "1,2022,rejected,verified,verified\n"
        "1,2023,verifed,verified,verified\n",
        encoding="utf-8",
    )
    candidate = {"kind": "housing", "result_dir": tmp_path, "municipality": {"code": "1"}}
    assert set(find_domain("housing").observed_years(candidate)) == {2020, 2021}


def test_composed_outputs_contain_only_listed_statuses(tmp_path):
    result, _ = _compose_all(tmp_path)
    findings = _read(result, "evidence.json")["findings"]
    assert findings
    for finding in findings:
        assert finding["consumption_status"] in status_rules.CONSUMPTION_STATUSES
        for field in ("status", "original_status"):
            status = finding.get(field)
            assert not status or status.casefold() in status_rules.VALUE_STATUSES, finding["id"]
    with (result / "integrated_indicators.csv").open(encoding="utf-8", newline="") as stream:
        indicators = list(csv.DictReader(stream))
    assert indicators
    assert status_rules.unrecognized(indicators) == []
    validation = _read(result, "validation.json")
    assert validation["evidence_integrity"]["unclassified_evidence_statuses"] == []
    assert _read(result, "manifest.json")["status"] in status_rules.RUN_STATES


@pytest.mark.parametrize(
    ("name", "column", "status", "metric", "shown"),
    [
        ("annual_construction.csv", "completion_status", "verified",
         "latest_annual_completed_dwellings", True),
        ("census_dwellings.csv", "status", "observd", "census_2021_dwellings_total", False),
    ],
)
def test_status_in_a_domain_table_decides_and_an_unknown_one_is_reported(
    tmp_path, name, column, status, metric, shown
):
    ct.make_demography(tmp_path)
    ct.make_housing(tmp_path)
    run_dir = tmp_path / "runs" / "housing"
    table = next(run_dir.rglob(name))
    with table.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    for row in rows:
        row[column] = status
    with table.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    ct._refresh_run_checkpoint(run_dir)
    checkpoint, _ = composition.run(
        ct.NAME,
        district=ct.DISTRICT,
        domains=["housing"],
        runs_root=tmp_path / "runs",
        out=tmp_path / "out",
        offline=True,
    )
    result = tmp_path / "out" / "results" / checkpoint["fingerprint"]
    highlights = _read(result, "manifest.json")["domains"]["housing"]["highlights"]
    integrity = _read(result, "validation.json")["evidence_integrity"]
    errors = {item["error"] for item in integrity["unclassified_evidence_statuses"]}
    assert (highlights[metric] is not None) is shown
    assert errors == (set() if shown else {f"unrecognized_metric_status:{status}"})


def test_misspelt_metric_status_hides_the_indicator_and_is_reported(tmp_path, monkeypatch):
    original = composition._domain_highlights

    def with_misspelt_status(kind, *args, **kwargs):
        highlights = original(kind, *args, **kwargs)
        if kind == "finance":
            entry = highlights["metric_status"]["latest_actual_total_revenue_czk_nominal"]
            entry.update(status="observd", consumption_status=None, usable=True)
        return highlights

    ct.make_finance(tmp_path)
    monkeypatch.setattr(composition, "_domain_highlights", with_misspelt_status)
    checkpoint, _ = composition.run(
        ct.NAME,
        district=ct.DISTRICT,
        domains=["finance"],
        runs_root=tmp_path / "runs",
        out=tmp_path / "out",
        offline=True,
    )
    result = tmp_path / "out" / "results" / checkpoint["fingerprint"]
    with (result / "integrated_indicators.csv").open(encoding="utf-8", newline="") as stream:
        row = next(row for row in csv.DictReader(stream) if row["status"] == "observd")
    assert (row["value"], row["usable"]) == ("", "False")
    assert row["consumption_status"] == "unavailable"
    reported = _read(result, "validation.json")["evidence_integrity"]
    assert [item["error"] for item in reported["unclassified_evidence_statuses"]] == [
        "unrecognized_metric_status:observd"
    ]
    assert checkpoint["state"] == "complete_with_limitations"


def test_publication_refuses_an_unknown_consumption_status(tmp_path):
    result, checkpoint = _compose_all(tmp_path)
    payloads = [
        _read(result, name)
        for name in ("manifest.json", "validation.json", "evidence.json", "run_identity.json")
    ]
    check = publication_composition._verify_analytical_fingerprints
    check(result, *payloads, checkpoint["fingerprint"])
    altered = copy.deepcopy(payloads)
    finding = next(item for item in altered[2]["findings"] if item["usable"])
    finding["consumption_status"] = "unavailble"
    with pytest.raises(ValueError, match="unknown status 'unavailble'"):
        check(result, *altered, checkpoint["fingerprint"])
