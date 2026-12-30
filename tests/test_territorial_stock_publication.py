# ruff: noqa: E501
import math
import re

from municipal_framework import publication_composition as pc
from municipal_framework.publication_pages import overview_cards
from municipal_framework.publication_pages import spatial as page_spatial
from municipal_framework.publication_readability import (
    internal_identifier_problems,
    page_readability_problems,
)
from municipal_framework.territorial_stock_publication import (
    csv_rows,
    territorial_stock_data,
)

TYPES = ("family", "apartment", "residential_other", "non_residential", "unknown_use")
# code, name, building counts by type, dwellings, missing dwelling count
PARTS = {
    "100": ("Město", (60, 10, 0, 25, 1), 300, 2),
    "200": ("Ves", (20, 0, 1, 4, 0), 24, 0),
    "": ("Neuvedená část obce (VFR)", (0, 0, 0, 9, 0), 0, 9),
}
REFERENCE_DATE = "2026-10-31"


def _evidence_id(level, code, group, field):
    return f"spatial:SPATIAL-BUILDING-{level}-{code or 'municipality'}-{group}-{field.upper()}"


def _row(level, code, name, group, values, *, missing_evidence=False, usable=True):
    metric_status = {}
    findings = []
    for field, value in values.items():
        evidence_id = _evidence_id(level, code, group, field)
        if field == "dwelling_count_missing_count" and missing_evidence:
            metric_status[field] = {"usable": True, "evidence_id": None, "consumption_status": "limited"}
            continue
        metric_status[field] = {
            "usable": usable,
            "evidence_id": evidence_id,
            "consumption_status": "limited" if usable else "unavailable",
        }
        findings.append(
            {
                "id": evidence_id,
                "domain": "spatial",
                "dataset": "registered_building_statistics.csv",
                "field": field,
                "value": value,
                "usable": usable,
                "consumption_status": "limited" if usable else "unavailable",
                "kind": "observed_registered",
            }
        )
    row = {
        "geography_level": level,
        "geography_code": code,
        "geography_name": name,
        "residential_type": group,
        "reference_date": REFERENCE_DATE,
        "upstream_row_status": "validated_with_limitations",
        "metric_status": metric_status,
        **{field: value if usable else None for field, value in values.items()},
    }
    return row, findings


def fixture(*, missing_evidence=True, municipal_buildings=None):
    part_rows, municipal_rows, findings = [], [], []
    totals = [0] * len(TYPES)
    dwellings_total = 0
    missing_total = 0
    for code, (name, counts, dwellings, missing) in PARTS.items():
        row, items = _row(
            "municipality_part", code, name, "all",
            {"building_count": sum(counts), "dwelling_count_sum": dwellings, "dwelling_count_missing_count": missing},
            missing_evidence=missing_evidence,
        )
        part_rows.append(row)
        findings += items
        for index, group in enumerate(TYPES):
            row, items = _row("municipality_part", code, name, group, {"building_count": counts[index]})
            part_rows.append(row)
            findings += items
            totals[index] += counts[index]
        dwellings_total += dwellings
        missing_total += missing
    row, items = _row(
        "municipality", "", "", "all",
        {
            "building_count": municipal_buildings if municipal_buildings is not None else sum(totals),
            "dwelling_count_sum": dwellings_total,
            "dwelling_count_missing_count": missing_total,
        },
        missing_evidence=missing_evidence,
    )
    municipal_rows.append(row)
    findings += items
    for index, group in enumerate(TYPES):
        row, items = _row("municipality", "", "", group, {"building_count": totals[index]})
        municipal_rows.append(row)
        findings += items
    for key, value in (("all_registered_buildings:all:dwelling_count", 72.0), ("residential_buildings:all:dwelling_count", 99.907)):
        findings.append(
            {
                "id": f"spatial:SPATIAL-BUILDINGATTR-{key}",
                "domain": "spatial",
                "dataset": "building_attribute_coverage.csv",
                "row_key": key,
                "field": "coverage_pct",
                "value": value,
                "usable": True,
                "consumption_status": "limited",
            }
        )
    return municipal_rows, part_rows, findings


class FakeContext:
    domains = ["spatial"]
    map_data = {"available": True}

    def __init__(self, municipal_rows, part_rows, findings):
        self.highlights = {
            "spatial": {
                "registered_building_statistics": municipal_rows,
                "registered_building_statistics_by_part": part_rows,
            }
        }
        self.findings = findings
        self.all_findings = {item["id"]: item for item in findings}
        self.claims = []

    def findings_for(self, domain, *, usable=True, **_):
        return [item for item in self.findings if item["domain"] == domain and (not usable or item["usable"])]

    def add_claim(self, page, section, label, **kwargs):
        self.claims.append((label, kwargs))


def test_parts_reconcile_with_municipality_and_keep_unassigned_separate():
    municipal, parts, findings = fixture()
    data = territorial_stock_data(municipal, parts)
    assert data["status"] == "available"
    assert [part["name"] for part in data["parts"]] == ["Město", "Ves"]
    assert data["unassigned"]["name"] == "Bez uvedené části obce"
    assert data["unassigned"]["buildings"]["value"] == 9
    assert data["reconciliation"]["buildings"] == {"status": "consistent", "parts_sum": 130, "total": 130}
    assert data["reconciliation"]["dwellings"]["status"] == "consistent"
    town = data["parts"][0]
    assert town["residential_buildings"]["value"] == 70
    assert len(town["residential_buildings"]["ids"]) == 3
    assert math.isclose(town["dwelling_share"], 100 * 300 / 324)
    assert town["types_complete"] is True
    # Missing-count values without their own evidence are not published.
    assert town["dwellings_missing"]["value"] is None
    assert data["missing_by_part_available"] is False


def test_mismatch_and_gated_values_are_reported_never_zero():
    municipal, parts, findings = fixture(municipal_buildings=140)
    data = territorial_stock_data(municipal, parts)
    assert data["reconciliation"]["buildings"]["status"] == "inconsistent"
    for row in parts:
        if row["geography_code"] == "200" and row["residential_type"] == "apartment":
            row["metric_status"]["building_count"]["usable"] = False
            row["building_count"] = None
    data = territorial_stock_data(municipal, parts)
    village = next(part for part in data["parts"] if part["code"] == "200")
    assert village["types"]["apartment"]["value"] is None
    assert village["residential_buildings"]["value"] is None
    assert village["types_complete"] is False
    # No usable part at all: the comparison is withheld.
    for row in parts:
        if row["geography_code"]:
            row["metric_status"]["building_count"]["usable"] = False
    assert territorial_stock_data(municipal, parts)["status"] == "unavailable"


def test_missing_counts_with_evidence_are_shown():
    municipal, parts, findings = fixture(missing_evidence=False)
    data = territorial_stock_data(municipal, parts)
    assert data["missing_by_part_available"] is True
    section = page_spatial.build_territorial_stock_section(FakeContext(municipal, parts, findings), "uzemi")
    assert "Budovy bez údaje o počtu bytů" in section
    assert "evidence po částech obce neuvádí" not in section


def test_csv_rows_cover_parts_types_unassigned_and_total():
    municipal, parts, _ = fixture()
    rows = csv_rows(territorial_stock_data(municipal, parts))
    assert len(rows) == 4 * 6
    assert {row["record_type"] for row in rows} == {"municipality_part", "unassigned_buildings", "municipality"}
    town = next(row for row in rows if row["municipality_part_code"] == "100" and row["building_type"] == "all")
    assert town["building_count"] == 96 and town["dwelling_count_sum"] == 300
    assert town["dwelling_count_missing_count"] == ""


def test_section_text_claims_and_readability():
    municipal, parts, findings = fixture()
    context = FakeContext(municipal, parts, findings)
    section = page_spatial.build_territorial_stock_section(context, "uzemi")
    assert 'id="budovy-podle-casti-obce"' in section
    assert "data/budovy-a-byty-podle-casti-obce.csv" in section
    assert "<script" not in section
    assert "Obec má <strong>2 části obce</strong>" in section
    assert "přesně odpovídá celku obce (130 budov, 324 bytů)" in section
    assert "9 budov, které registr nepřiřazuje k žádné části obce" in section
    # 99.907 % must not be rounded to a full 100 %.
    assert "99,9\u00a0% obytných budov" in section
    assert "Budovy bez údaje o počtu bytů" not in section
    unassigned = re.search(r"Bez uvedené části obce</span></th>.*?</tr>", section, re.S).group(0)
    assert "0\u00a0%" in unassigned
    for label, kwargs in context.claims:
        values = [context.all_findings[item]["value"] for item in kwargs["evidence_ids"]]
        if kwargs.get("kind") == "spatial_aggregate":
            assert math.isclose(sum(values), kwargs["value"]), label
        elif kwargs.get("kind") == "spatial_share":
            part, whole = sorted(values)
            assert math.isclose(100 * part / whole, kwargs["value"], abs_tol=1e-3), label
        else:
            assert values == [kwargs["value"]], label
    reader = pc._dedupe_keyed_blocks(pc._dedupe_identical_paragraphs(pc._dedupe_table_hints(section)))
    page = f"<html><body><main><h1>Území</h1>{reader}</main></body></html>"
    assert internal_identifier_problems("uzemi.html", page) == []
    assert page_readability_problems("uzemi.html", page) == []
    assert overview_cards.build_territorial_stock_overview_card(context).count('href="uzemi.html#budovy-podle-casti-obce"') == 1


def test_section_absent_without_spatial_domain():
    municipal, parts, findings = fixture()
    context = FakeContext(municipal, parts, findings)
    context.domains = ["finance"]
    assert page_spatial.build_territorial_stock_section(context, "uzemi") == ""
    assert overview_cards.build_territorial_stock_overview_card(context) == ""


def test_review_regressions_unofficial_codes_shares_map_and_claims():
    municipal, parts, findings = fixture(missing_evidence=False)
    # A register part code missing from the RÚIAN part inventory (no official name).
    for group, counts in (("all", 3), *((g, 3 if g == "family" else 0) for g in TYPES)):
        values = {"building_count": counts}
        if group == "all":
            values.update({"dwelling_count_sum": 3, "dwelling_count_missing_count": 0})
        row, items = _row("municipality_part", "999", None, group, values)
        parts.append(row)
        findings += items
    for row in municipal:
        if row["residential_type"] in {"all", "family"}:
            row["building_count"] += 3
            for item in findings:
                if item["id"] == row["metric_status"]["building_count"]["evidence_id"]:
                    item["value"] = row["building_count"]
        if row["residential_type"] == "all":
            row["dwelling_count_sum"] += 3
            for item in findings:
                if item["id"] == row["metric_status"]["dwelling_count_sum"]["evidence_id"]:
                    item["value"] = row["dwelling_count_sum"]
    data = territorial_stock_data(municipal, parts)
    assert [part["code"] for part in data["parts"]] == ["100", "200"]
    assert data["unofficial"][0]["name"] == "Kód 999 mimo seznam částí obce"
    assert data["reconciliation"]["dwellings"]["status"] == "consistent"
    context = FakeContext(municipal, parts, findings)
    section = page_spatial.build_territorial_stock_section(context, "uzemi")
    assert "Obec má <strong>2 části obce</strong>" in section
    assert "mimo seznam částí obce“ patří budovám" in section
    assert 'href="mapy.html"' in section
    labels = {label: kwargs for label, kwargs in context.claims}
    assert "Obec celkem – budovy bez údaje o počtu bytů" in labels
    share = labels["Město – podíl na registrovaných bytech obce"]
    assert share["kind"] == "spatial_share" and len(share["evidence_ids"]) == 2
    assert {row["record_type"] for row in csv_rows(data)} >= {"part_code_not_in_inventory"}
    # Without a verified map the section does not promise one.
    context = FakeContext(municipal, parts, findings)
    context.map_data = {"available": False}
    assert "mapy.html" not in page_spatial.build_territorial_stock_section(context, "uzemi")


def test_shares_withheld_when_parts_do_not_reconcile():
    municipal, parts, findings = fixture()
    for row in municipal:
        if row["residential_type"] == "all":
            row["dwelling_count_sum"] = 200
    data = territorial_stock_data(municipal, parts)
    assert data["reconciliation"]["dwellings"]["status"] == "inconsistent"
    assert data["shares_available"] is False
    assert all(part["dwelling_share"] is None for part in data["parts"])
    section = page_spatial.build_territorial_stock_section(FakeContext(municipal, parts, findings), "uzemi")
    assert "Podíl na bytech obce" not in section
    assert "více než 99,9" not in section
    assert "Podíly částí na bytech obce neuvádíme" in section
    assert "Nejvíc bytů je v části" not in section
