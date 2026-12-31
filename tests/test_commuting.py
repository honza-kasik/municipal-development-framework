import csv
import json
import math
from pathlib import Path

import pytest

from municipal_framework import (
    commuting,
    commuting_publication,
    composition,
    dependencies,
    publication_common,
    publication_exports,
    run_store,
)
from municipal_framework import publication_composition as pc
from municipal_framework.publication_pages import commuting as page_commuting
from municipal_framework.publication_pages import overview_cards
from municipal_framework.publication_readability import (
    internal_identifier_problems,
    page_readability_problems,
)
from tests import test_composition as ct

CODE = ct.CODE
MUNICIPALITY = dict(ct.MUNICIPALITY)
NAMES = {
    CODE: {"name": ct.NAME, "district": ct.DISTRICT, "orp_name": ct.ORP},
    "222222": {"name": "Velké Město", "district": "Okres Jinde", "orp_name": "ORP Jinde"},
    "333333": {"name": "Ves", "district": ct.DISTRICT, "orp_name": ct.ORP},
}


def _flow(category, origin, destination, work, school, daily):
    origin_name = (NAMES.get(origin) or {}).get("name", "JINDE").upper()
    destination_name = (NAMES.get(destination) or {}).get("name", "").upper()
    return {
        "lokalizace": category,
        "op_lau1_kod": "CZ0000",
        "op_okres": "OKRES",
        "op_orp_kod": "0000",
        "op_orp": "ORP",
        "op_obec_kod": origin,
        "op_obec": origin_name,
        "doj_lau1_kod": "",
        "doj_okres": "",
        "doj_orp_kod": "",
        "doj_orp": "",
        "doj_obec_kod": destination,
        "doj_obec": destination_name,
        "dojizdka_prace": str(work),
        "dojizdka_skola": str(school),
        "dojizdka_celkova": str(work + school),
        "dojizdka_celkova_denni": str(daily),
    }


def write_sources(tmp_path, *, census_total=171, abroad=True, totals_abroad=2):
    rows = [
        _flow("0_na_adrese_OP", CODE, CODE, 20, 0, 0),
        _flow("3_v_ramci_obce", CODE, CODE, 30, 25, 40),
        _flow("1_meziobecni", CODE, "222222", 50, 10, 45),
        _flow("1_meziobecni", CODE, "333333", 5, 1, 6),
        _flow("1_meziobecni", CODE, "444444", 3, 0, 3),
        _flow("4_bez_staleho_mista", CODE, "888888", 15, 0, 0),
        _flow("99_nezjisteno", CODE, "999999", 9, 1, 0),
        _flow("1_meziobecni", "222222", CODE, 40, 2, 30),
        _flow("1_meziobecni", "333333", CODE, 70, 8, 60),
        _flow("1_meziobecni", "333333", "222222", 500, 0, 400),
    ]
    if abroad:
        rows.append(_flow("2_zahranici", CODE, "888888", 2, 0, 1))
    flows = tmp_path / "flows.csv"
    with flows.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=commuting.FLOW_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    schema = tmp_path / "schema.json"
    schema.write_text(
        json.dumps(
            {"tableSchema": {"columns": [{"name": name} for name in commuting.FLOW_COLUMNS]}}
        ),
        encoding="utf-8",
    )
    totals = tmp_path / "totals.csv"
    fields = [
        "hodnota",
        "aktivita_kod",
        "pracoviste_skola_kod",
        "pohlavi_kod",
        "uzemi_kod",
        "uzemi_typ",
    ]
    values = {
        "": census_total,
        "11": 20,
        "57": 55,
        "2": 65,
        "51": 4,
        "55": 0,
        "54": totals_abroad,
        "8": 15,
        "99": 10,
    }
    with totals.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for code, value in values.items():
            if value is None:
                continue
            writer.writerow(
                {
                    "hodnota": value,
                    "aktivita_kod": "58",
                    "pracoviste_skola_kod": code,
                    "pohlavi_kod": "",
                    "uzemi_kod": CODE,
                    "uzemi_typ": "obec",
                }
            )
            writer.writerow(
                {
                    "hodnota": 999,
                    "aktivita_kod": "58",
                    "pracoviste_skola_kod": code,
                    "pohlavi_kod": "1",
                    "uzemi_kod": CODE,
                    "uzemi_typ": "obec",
                }
            )
    return {
        "csu_commuting_flows_2021": flows,
        "csu_commuting_flows_2021_schema": schema,
        "csu_commuting_totals_2021": totals,
    }


def make_run(tmp_path, monkeypatch, *, census_total=171, out=None, **source_options):
    sources = write_sources(tmp_path, census_total=census_total, **source_options)

    def acquire(name, spec, cache, *, offline=False, refresh=False):
        path = sources[name]
        return {"sha256": run_store.file_sha256(path), "url": spec["url"]}, path, None

    monkeypatch.setattr(commuting.spatial_sources, "acquire_one", acquire)
    monkeypatch.setattr(
        commuting,
        "_resolve_municipality",
        lambda *args: (
            dict(MUNICIPALITY),
            NAMES,
            (
                "territories",
                {"provider": "ČSÚ", "license": "open", "reference_period": "x"},
                {"sha256": "0" * 64, "url": "https://example.invalid/territories.csv"},
            ),
            None,
        ),
    )
    out = out or tmp_path / "runs" / "commuting"
    result, reused = commuting.run(CODE, out=out, cache=tmp_path / "cache")
    return out, result, reused


def _result_rows(out, result, name):
    with open(Path(out) / result["result_directory"] / name, encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def test_categories_balance_and_named_flows(tmp_path, monkeypatch):
    out, result, reused = make_run(tmp_path, monkeypatch)
    assert not reused and result["state"] == "complete_with_limitations"
    summary = {
        (row["direction"], row["category"]): row
        for row in _result_rows(out, result, "commuting_summary.csv")
    }
    assert summary[("outbound", "all")]["total"] == "171"
    assert summary[("outbound", "other_municipality")]["total"] == "69"
    assert summary[("inbound", "other_municipality")]["total"] == "120"
    assert summary[("net", "other_municipality")]["total"] == "51"
    assert summary[("outbound", "all")]["status"] == commuting.STATUS_VALIDATED
    flows = _result_rows(out, result, "commuting_flows.csv")
    outbound = [row for row in flows if row["direction"] == "outbound"]
    assert [row["municipality_code"] for row in outbound] == ["222222", "333333", "444444"]
    assert outbound[0]["municipality_name"] == "Velké Město"
    # A destination missing from the territory register keeps the census name and says so.
    assert outbound[2]["name_source"] == "census_uppercase"
    inbound = [row for row in flows if row["direction"] == "inbound"]
    assert {row["municipality_code"] for row in inbound} == {"222222", "333333"}


def test_evidence_is_unique_and_daily_undefined_categories_have_no_finding(tmp_path, monkeypatch):
    out, result, _ = make_run(tmp_path, monkeypatch)
    evidence = json.loads((Path(out) / result["result_directory"] / "evidence.json").read_text())
    ids = [item["id"] for item in evidence["findings"]]
    assert len(ids) == len(set(ids))
    assert "COMMUTING-OUTBOUND-AT_HOME-DAILY" not in ids
    assert "COMMUTING-OUTBOUND-WITHIN_MUNICIPALITY-DAILY" in ids
    assert all(item["reference_date"] == commuting.CENSUS_DATE for item in evidence["findings"])


def test_reconciliation_mismatch_limits_summary(tmp_path, monkeypatch):
    out, result, _ = make_run(tmp_path, monkeypatch, census_total=170)
    validation = json.loads(
        (Path(out) / result["result_directory"] / "validation.json").read_text()
    )
    assert validation["census_totals_reconciled"] is False
    rows = _result_rows(out, result, "commuting_summary.csv")
    assert {row["status"] for row in rows} == {commuting.STATUS_LIMITED}


def test_schema_change_is_rejected(tmp_path):
    schema = tmp_path / "schema.json"
    schema.write_text(json.dumps({"tableSchema": {"columns": [{"name": "x"}]}}), encoding="utf-8")
    with pytest.raises(ValueError, match="schema"):
        commuting.verify_schema(schema)


def test_run_is_reused_and_tamper_detected(tmp_path, monkeypatch):
    out, first, _ = make_run(tmp_path, monkeypatch)
    _, again, reused = make_run(tmp_path, monkeypatch, out=out)
    assert reused and again["fingerprint"] == first["fingerprint"]
    candidate = dependencies.validate_candidate(out)
    assert candidate["kind"] == "commuting" and candidate["census_totals_reconciled"] is True
    (Path(out) / first["result_directory"] / "commuting_flows.csv").write_text(
        "x", encoding="utf-8"
    )
    with pytest.raises(ValueError):
        dependencies.validate_candidate(out)
    _, third, reused = make_run(tmp_path, monkeypatch, out=out)
    assert not reused


def test_unknown_contract_is_rejected(tmp_path, monkeypatch):
    out, result, _ = make_run(tmp_path, monkeypatch)
    checkpoint_path = Path(out) / "checkpoint.json"
    checkpoint = json.loads(checkpoint_path.read_text())
    checkpoint["contract_version"] = "9.0.0"
    checkpoint_path.write_text(json.dumps(checkpoint))
    with pytest.raises(ValueError, match="contract version"):
        dependencies.validate_candidate(out)


def _compose(tmp_path, monkeypatch):
    runs = tmp_path / "runs"
    make_run(tmp_path, monkeypatch, out=runs / "commuting")
    out = tmp_path / "composition"
    checkpoint, _ = composition.run(
        ct.NAME, district=ct.DISTRICT, domains="commuting", runs_root=runs, out=out, offline=True
    )
    manifest = json.loads(
        (out / "results" / checkpoint["fingerprint"] / "manifest.json").read_text()
    )
    return out, checkpoint, manifest


def test_composition_gates_commuting_values(tmp_path, monkeypatch):
    _, checkpoint, manifest = _compose(tmp_path, monkeypatch)
    assert "commuting" in manifest["domains"] and not manifest.get("failed_domains")
    highlight = manifest["domains"]["commuting"]["highlights"]
    summary = {(row["direction"], row["category"]): row for row in highlight["summary"]}
    net = summary[("net", "other_municipality")]
    assert net["total"] == 51.0
    assert (
        net["metric_status"]["total"]["evidence_id"]
        == "commuting:COMMUTING-NET-OTHER_MUNICIPALITY-TOTAL"
    )
    at_home = summary[("outbound", "at_home")]
    assert at_home["daily"] is None and at_home["metric_status"]["daily"]["usable"] is False


class FakeContext:
    def __init__(self, highlight, findings, domains=("commuting",)):
        self.domains = list(domains)
        self.highlights = {"commuting": highlight}
        self.all_findings = {item["id"]: item for item in findings}
        self.claims = []

    def add_claim(self, page, section, label, **kwargs):
        self.claims.append((label, kwargs))


def _context(tmp_path, monkeypatch):
    out, checkpoint, manifest = _compose(tmp_path, monkeypatch)
    evidence = json.loads(
        (out / "results" / checkpoint["fingerprint"] / "evidence.json").read_text()
    )
    return FakeContext(manifest["domains"]["commuting"]["highlights"], evidence["findings"])


def test_page_claims_and_readability(tmp_path, monkeypatch):
    context = _context(tmp_path, monkeypatch)
    monkeypatch.setattr(publication_common, "_scope_box", lambda *_args: "")
    body = page_commuting.build_commuting_page(context)["body"]
    assert f'id="{commuting_publication.SECTION_ANCHOR}"' in body
    assert "<script" not in body
    assert "saldo +51" in body
    assert "Velké Město (Okres Jinde)" in body
    for label, kwargs in context.claims:
        values = [context.all_findings[item]["value"] for item in kwargs["evidence_ids"]]
        if kwargs.get("kind") == "commuting_aggregate":
            assert math.isclose(sum(values), kwargs["value"]), label
        else:
            assert values == [kwargs["value"]], label
    reader = pc._dedupe_keyed_blocks(pc._dedupe_identical_paragraphs(pc._dedupe_table_hints(body)))
    page = f"<html><body><main><h1>Dojížďka</h1>{reader}</main></body></html>"
    assert internal_identifier_problems("dojizdka.html", page) == []
    assert page_readability_problems("dojizdka.html", page) == []
    card = overview_cards.build_commuting_overview_card(context)
    assert card.count(f'href="dojizdka.html#{commuting_publication.SECTION_ANCHOR}"') == 1
    assert "o 51 lidí více" in card


def test_page_data_hold_values_and_no_html(tmp_path, monkeypatch):
    data = page_commuting.commuting_page(_context(tmp_path, monkeypatch))
    assert data["balance"] == 51 and data["balance_kind"] == "more_arrive"
    assert data["directions"][2][3] == "+51"
    assert "<" not in str(data)


def test_page_takes_the_census_day_from_the_data(tmp_path, monkeypatch):
    context = _context(tmp_path, monkeypatch)
    monkeypatch.setattr(publication_common, "_scope_box", lambda *_args: "")
    body = page_commuting.build_commuting_page(context)["body"]
    assert "Při sčítání 26. 3. 2021" in body and "pandemická opatření" in body
    context._commuting_cache["census_date"] = "2031-04-01"
    body = page_commuting.build_commuting_page(context)["body"]
    assert "Při sčítání 1. 4. 2031" in body and "bytů 2031" in body
    assert "2021" not in body and "pandemická opatření" not in body


@pytest.mark.parametrize(
    "balance, kind", [(3, "more_arrive"), (-3, "more_leave"), (0, "even"), (None, "even")]
)
def test_balance_kind(balance, kind):
    assert page_commuting._balance_kind(balance) == kind


def test_page_escapes_names_from_the_source(tmp_path, monkeypatch):
    context = _context(tmp_path, monkeypatch)
    context.highlights["commuting"]["flows"][0]["municipality_name"] = "<script>x</script>"
    monkeypatch.setattr(publication_common, "_scope_box", lambda *_args: "")
    body = page_commuting.build_commuting_page(context)["body"]
    assert "<script" not in body and "&lt;script&gt;" in body


def test_page_unavailable_without_domain(tmp_path, monkeypatch):
    context = _context(tmp_path, monkeypatch)
    context.domains = []
    monkeypatch.setattr(publication_common, "_scope_box", lambda *_args: "")
    assert "nejsou v této edici k dispozici" in page_commuting.build_commuting_page(context)["body"]
    assert overview_cards.build_commuting_overview_card(context) == ""
    assert publication_exports.domain_export(context, commuting_publication) is None


def test_rest_aggregate_is_withheld_when_a_value_is_missing():
    rows = []
    for index in range(12):
        status = {"evidence_id": f"F{index}", "usable": True, "consumption_status": "validated"}
        rows.append(
            {
                "direction": "outbound",
                "municipality_code": str(index),
                "municipality_name": f"Obec {index}",
                **{purpose: 100 - index for purpose in commuting_publication.PURPOSES},
                "metric_status": {
                    purpose: dict(status) for purpose in commuting_publication.PURPOSES
                },
            }
        )
    rows[-1]["metric_status"]["total"]["usable"] = False
    data = commuting_publication.commuting_data({"flows": rows})
    assert data["rest"]["outbound"]["count"] == 2
    assert data["rest"]["outbound"]["cells"]["total"]["value"] is None
    assert data["rest"]["outbound"]["cells"]["work"]["value"] == 90 + 89


def _summary(out, result):
    rows = _result_rows(out, result, "commuting_summary.csv")
    return {(row["direction"], row["category"]): row for row in rows}


def test_absent_category_is_unavailable_not_zero(tmp_path, monkeypatch):
    out, result, _ = make_run(
        tmp_path, monkeypatch, census_total=169, abroad=False, totals_abroad=None
    )
    summary = _summary(out, result)
    abroad = summary[("outbound", "abroad")]
    assert abroad["total"] == "" and abroad["status"] == commuting.STATUS_UNAVAILABLE
    assert summary[("outbound", "all")]["total"] == ""
    # Absent on both sides is not a reconciliation mismatch for that category.
    validation = json.loads(
        (Path(out) / result["result_directory"] / "validation.json").read_text()
    )
    assert not any(issue.get("category") == "abroad" for issue in validation["issues"])
    evidence = json.loads((Path(out) / result["result_directory"] / "evidence.json").read_text())
    ids = {item["id"] for item in evidence["findings"]}
    assert "COMMUTING-OUTBOUND-ABROAD-TOTAL" not in ids
    assert "COMMUTING-OUTBOUND-ALL-TOTAL" not in ids
    assert "COMMUTING-NET-OTHER_MUNICIPALITY-TOTAL" in ids


def test_absent_category_confirmed_zero_by_totals(tmp_path, monkeypatch):
    out, result, _ = make_run(
        tmp_path, monkeypatch, census_total=169, abroad=False, totals_abroad=0
    )
    summary = _summary(out, result)
    abroad = summary[("outbound", "abroad")]
    assert abroad["total"] == "0" and abroad["status"] == commuting.STATUS_VALIDATED
    assert "zero_confirmed" in abroad["limitations"]
    assert summary[("outbound", "all")]["total"] == "169"


def _territories(monkeypatch, records):
    monkeypatch.setattr(
        commuting.spatial_sources,
        "acquire_one",
        lambda *args, **kwargs: ({"sha256": "0" * 64, "url": "u"}, Path("x"), None),
    )
    monkeypatch.setattr(commuting.normalize, "territory_years", lambda *args: records)


def test_municipality_is_resolved_on_the_census_day(monkeypatch):
    records = {
        ("500001", 2021): ("Stará Ves", "Okres A", "ORP A"),
        ("500002", 2021): ("Jiná", "Okres A", "ORP A"),
        ("500002", 2026): ("Jiná", "Okres A", "ORP A"),
    }
    _territories(monkeypatch, records)
    found, names, _source, change = commuting._resolve_municipality(
        "Stará Ves", None, None, True, False
    )
    assert found["code"] == "500001" and found["name"] == "Stará Ves"
    assert change == "municipality_no_longer_in_the_current_territory_register"
    assert names["500001"]["name"] == "Stará Ves"
    found, _names, _source, change = commuting._resolve_municipality(
        "Jiná", None, None, True, False
    )
    assert found["code"] == "500002" and change is None


def test_renamed_municipality_resolves_by_current_name_and_flags_change(monkeypatch):
    records = {
        ("500003", 2021): ("Dolní", "Okres A", "ORP A"),
        ("500003", 2026): ("Horní", "Okres A", "ORP A"),
        ("500004", 2026): ("Nová", "Okres A", "ORP A"),
    }
    _territories(monkeypatch, records)
    found, _names, _source, change = commuting._resolve_municipality(
        "Horní", None, None, True, False
    )
    assert found["code"] == "500003" and found["name"] == "Horní"
    assert change == "name_or_district_changed_since_census"
    with pytest.raises(ValueError, match="did not exist on the census day"):
        commuting._resolve_municipality("Nová", None, None, True, False)
