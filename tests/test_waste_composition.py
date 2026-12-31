"""The waste domain inside a cross-domain composition (issue #74)."""

import csv
import json

import pytest

from municipal_framework import (
    composition,
    publication_common,
    publication_composition,
    run_store,
    waste,
)
from municipal_framework.composition_selection import mismatches
from municipal_framework.domains.base import Request
from tests.test_waste import FOCUS, _run


@pytest.fixture
def waste_run(tmp_path, monkeypatch):
    monkeypatch.setattr(waste, "LAST_YEAR", 2022)
    runs = tmp_path / "runs"
    runs.mkdir()
    return runs, _run(runs, monkeypatch)[2]


def _compose(tmp_path, runs, **options):
    options = {"domains": "waste", "offline": True, **options}
    checkpoint, reused = composition.run("Testov", runs_root=runs, out=tmp_path / "out", **options)
    result = tmp_path / "out" / checkpoint["result_directory"]
    return checkpoint, json.loads((result / "manifest.json").read_text()), result, reused


def _edit(folder, name, change):
    """Rewrite one output and keep the checkpoint consistent, as another producer could."""
    path = folder / name
    data = json.loads(path.read_text())
    change(data)
    path.write_text(json.dumps(data))
    checkpoint_path = folder.parents[1] / "checkpoint.json"
    checkpoint = json.loads(checkpoint_path.read_text())
    digest = run_store.file_sha256(path)
    checkpoint["files"][name] = checkpoint["analytical_files"][name] = digest
    checkpoint["artifact_fingerprint"] = run_store.artifact_fingerprint(checkpoint["files"])
    checkpoint_path.write_text(json.dumps(checkpoint))


def test_waste_alone_uses_the_years_covered_by_the_data(tmp_path, waste_run):
    checkpoint, manifest, result, _ = _compose(tmp_path, waste_run[0])
    assert manifest["failed_domains"] == {}
    highlight = manifest["domains"]["waste"]["highlights"]
    assert highlight["window"] == {"first": 2021, "last": 2022}
    assert highlight["selection"]["peer_count"] == 3 and len(highlight["members"]) == 3
    comparison = {(r["metric"], r["year"]): r for r in highlight["comparison"]}
    row = comparison["mixed_waste_kg", "2022"]
    assert row["focus_value"] == 200 and row["peer_median"] == 200
    assert {r["municipality_code"] for r in highlight["quantities"]} == {FOCUS}
    total = next(
        row for row in highlight["quantities"]
        if (row["metric"], row["year"]) == ("municipal_waste", "2022")
    )
    assert (total["reported_t"], total["adjusted_t"]) == (450, 400)
    assert [r["net_contribution_czk"] for r in highlight["finance"]] == [500, 500]
    assert highlight["corrections"] == [
        {"year": "2022", "waste_code": "200399", "waste_name": "jine",
         "correction": "povodnovy_odpad"}
    ]
    with (result / "domain_summary.csv").open() as stream:
        summary = {row["domain"]: row for row in csv.DictReader(stream)}["waste"]
    assert (summary["horizon_start"], summary["horizon_end"]) == ("2021", "2022")
    assert _compose(tmp_path, waste_run[0])[3] is True


def test_value_without_a_finding_is_unavailable_not_zero(tmp_path, waste_run):
    def drop(evidence):
        evidence["findings"] = [
            f for f in evidence["findings"]
            if not (f["dataset"] == "waste_finance.csv" and f["field"] == "net_contribution_czk")
        ]

    _edit(waste_run[1], "evidence.json", drop)
    highlight = _compose(tmp_path, waste_run[0])[1]["domains"]["waste"]["highlights"]
    assert [r["net_contribution_czk"] for r in highlight["finance"]] == [None, None]
    assert [r["fees_czk"] for r in highlight["finance"]] == [400, 400]


def test_changed_file_is_not_composed(tmp_path, waste_run):
    (waste_run[1] / "waste_finance.csv").write_text("changed")
    checkpoint, manifest, _result, _reused = _compose(tmp_path, waste_run[0])
    assert checkpoint["state"] not in {"complete", "complete_with_limitations"}
    assert set(manifest["failed_domains"]) == {"waste"}
    assert "waste" not in manifest["domains"] or not manifest["domains"]["waste"].get("highlights")


def test_run_for_other_years_is_not_reused(monkeypatch):
    monkeypatch.setattr(waste, "LAST_YEAR", 2022)
    candidate = {"kind": "waste", "first_year": 2021, "last_year": 2022}
    options = {"closure": ["waste"], "first": 2010, "through": 2030}
    assert not mismatches("waste", candidate, Request(options, {}))
    candidate["first_year"] = 2020
    (reason,) = mismatches("waste", candidate, Request(options, {}))
    assert "2021-2022" in reason


def test_years_without_waste_data_are_disclosed(tmp_path, waste_run):
    _checkpoint, manifest, result, _reused = _compose(
        tmp_path, waste_run[0], first=2010, through=2025
    )
    coverage = json.loads((result / "validation.json").read_text())["scope_coverage"]["waste"][
        "coverage"
    ]
    assert coverage["status"] == "limited" and coverage["covered_years"] == [2021, 2022]
    assert coverage["years_outside_waste_data"] == [*range(2010, 2021), 2023, 2024, 2025]
    # The fixture uses its own peer settings.
    assert coverage["issues"] == [
        "requested_years_outside_waste_data", "waste_peer_options_differ_from_defaults"
    ]
    assert manifest["failed_domains"] == {}


def test_single_year_is_extended_and_no_year_is_refused(tmp_path, waste_run):
    single = _compose(tmp_path, waste_run[0], first=2022, through=2022)[1]
    assert single["domains"]["waste"]["highlights"]["window"] == {"first": 2021, "last": 2022}
    none = _compose(tmp_path, waste_run[0], first=2010, through=2020)[1]
    assert "no waste data for the requested years 2010-2020" in (
        none["failed_domains"]["waste"]["reason"]
    )


def test_run_with_all_sources_is_preferred_and_a_gap_is_named(tmp_path, monkeypatch):
    monkeypatch.setattr(waste, "LAST_YEAR", 2022)
    runs = {}
    for name, fail in (("gap", 2022), ("whole", None)):
        (tmp_path / name).mkdir()
        _run(tmp_path / name, monkeypatch, fail_year=fail)
        runs[name] = tmp_path / name / "run"
    gap = _compose(tmp_path, tmp_path / "none", overrides={"waste": runs["gap"]})
    scope = json.loads((gap[2] / "validation.json").read_text())
    assert scope["scope_coverage"]["waste"]["coverage"]["unavailable_inputs"] == [
        "budget_year:2022"
    ]
    areas = {(item["domain"], item["area"]) for item in scope["unavailable_areas"]}
    assert ("waste", "budget_year") in areas
    chosen = _compose(tmp_path, tmp_path)[1]["domains"]["waste"]["highlights"]["finance"]
    assert [row["net_contribution_czk"] for row in chosen] == [500, 500]


def test_missing_budget_year_is_acquired_again(tmp_path, monkeypatch):
    monkeypatch.setattr(waste, "LAST_YEAR", 2022)
    _run(tmp_path, monkeypatch, fail_year=2022)
    calls = []

    def unavailable(*_args, **options):
        calls.append(options)
        raise OSError("source is still unavailable")

    monkeypatch.setattr(waste, "run", unavailable)
    _compose(tmp_path, tmp_path, offline=False)
    assert [(call["first"], call["last"]) for call in calls] == [(2021, 2022)]


def test_composition_without_a_publishable_domain_is_refused(tmp_path, waste_run, monkeypatch):
    for module in (publication_common, publication_composition):
        monkeypatch.setattr(module, "DOMAIN_ORDER", ("demography",))
    _compose(tmp_path, waste_run[0])
    with pytest.raises(ValueError, match="no domain that has a page"):
        publication_composition.publish_composition(tmp_path / "out", tmp_path / "site")
    assert not (tmp_path / "site" / "index.html").exists()
