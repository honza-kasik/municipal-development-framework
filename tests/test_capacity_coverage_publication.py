# ruff: noqa: E501
import re

from municipal_framework import publication_composition as pc
from municipal_framework.capacity_coverage_publication import (
    capacity_coverage_data,
    csv_rows,
)
from municipal_framework.publication_pages import capacity_coverage as page_capacity_coverage
from municipal_framework.publication_pages import spatial_capacity as page_spatial_capacity
from municipal_framework.publication_readability import (
    internal_identifier_problems,
    page_readability_problems,
)

CATEGORY_COUNTS = {
    "existing_stabilized_residential": (3, 30_000.0),
    "designated_development": (2, 20_000.0),
    "redevelopment_transformation": (1, 8_000.0),
    "mixed_use_residential": (0, 0),
    "conditional_restriction_not_modelled": (2, 5_000.0),
    "not_residential_eligible": (4, 400_000.0),
}


def _finding(original, kind, value, *, field="value", unit="", row_key="", spatial="municipality:1",
             usable=True, status="validated", reason=None):
    return {
        "id": f"spatial-capacity:{original}",
        "original_id": original,
        "domain": "spatial-capacity",
        "kind": kind,
        "value": value,
        "field": field,
        "unit": unit,
        "row_key": row_key,
        "spatial_reference": spatial,
        "usable": usable,
        "consumption_status": status if usable else "unavailable",
        "status": status,
        "reason": reason,
    }


def _area(index, area_id, opportunity, unique, central, low, high, lower, upper, exact=None,
          rule="conditional_on_unmodelled_area_specific_conditions"):
    spatial = f"plan_area:plan::{area_id}"
    prefix = f"RES-AREA-{index:05d}"
    values = {
        "OPPORTUNITY-TYPE": opportunity,
        "FUNCTIONAL-USE": "Plochy smíšené obytné",
        "FUNCTIONAL-USE-CODE": "SU",
        "AREA-SPECIFIC-REGULATION-STATUS": "verified_rule",
        "RULE-CONDITIONALITY": rule,
        "GROSS-DESIGNATED-AREA": unique,
        "UNIQUE-ALLOCATED-AREA": unique,
        "GROSS-NEW-STOCK": central,
        "GROSS-NEW-STOCK-LOW": low,
        "GROSS-NEW-STOCK-HIGH": high,
        "ADDITIONAL-DWELLINGS": exact,
        "ADDITIONAL-LOWER-BOUND": lower,
        "ADDITIONAL-UPPER-BOUND": upper,
    }
    return [
        _finding(
            f"{prefix}-{suffix}", "area_capacity", value, spatial=spatial,
            row_key=f"plan::{area_id}", usable=value is not None, status="limited",
        )
        for suffix, value in values.items()
    ]


def all_findings():
    findings = []
    for category, (count, gross) in CATEGORY_COUNTS.items():
        base = f"INV-CATEGORY-{category.upper()}"
        findings.append(_finding(base, "residential_area_inventory", count, field="area_count"))
        findings.append(_finding(f"{base}-GROSS-AREA", "residential_area_inventory", gross))
        findings.append(_finding(f"{base}-GROSS-AREA-KNOWN-COUNT", "residential_area_inventory", count))
        if category in {"designated_development", "redevelopment_transformation"}:
            findings.append(_finding(f"{base}-UNIQUE-AREA", "residential_area_inventory", gross * 0.9))
    for index, (category, code, count) in enumerate(
        [
            ("conditional_restriction_not_modelled", "PU", 2),
            ("not_residential_eligible", "AU", 3),
            ("not_residential_eligible", "LU", 1),
            ("designated_development", "SU", 2),
            ("redevelopment_transformation", "SU", 1),
            ("existing_stabilized_residential", "SU", 3),
        ],
        start=1,
    ):
        findings.append(
            _finding(
                f"OPP-COVERAGE-{index:05d}", "opportunity_coverage", count, field="count",
                row_key=f"{category}|development|{code}|reason|geometry", status="limited",
            )
        )
    findings += _area(1, "SU.A1", "designated_development", 9_000.0, 10, 4, 20, 10, 10, exact=10)
    findings += _area(2, "SU.A2", "designated_development", 9_000.0, 8, 3, 17, 6, 8)
    findings += _area(3, "SU.B1", "redevelopment_transformation", 7_200.0, 5, 1, 11, 0, 5,
                      rule="conditional_on_unverified_area_specific_coverage")
    shared = "zástavba v plochách SU.A1, SU.A2 nepřekročí výškovou hladinu 11 m"
    for index, area_id in enumerate(("SU.A1", "SU.A2"), start=1):
        for field in ("area_specific_height_limit_condition", "spatial_restriction_text"):
            findings.append(
                _finding(
                    f"CONDITION-AREA-SPECIFIC-{index}{field[:4]}", "development_conditions", shared,
                    field=field, row_key=f"plan::{area_id}::SU-5-b-2", spatial=f"plan_area:plan::{area_id}",
                    status="limited",
                )
            )
    findings.append(
        _finding(
            "CONDITION-AREA-SPECIFIC-9", "development_conditions", "jeden rodinný dům jako součást farmy",
            field="area_specific_regulation_condition", row_key="plan::HU.M1::rule",
            spatial="plan_area:plan::HU.M1", status="limited",
        )
    )
    return findings


class FakeContext:
    domains = ["spatial-capacity"]
    map_data = {"available": True, "layers": []}

    def __init__(self, findings):
        self.findings = findings
        self.all_findings = {item["id"]: item for item in findings}
        self.claims = []

    def findings_for(self, domain, *, kind=None, usable=True, **_):
        return [
            item for item in self.findings
            if item["domain"] == domain and (kind is None or item["kind"] == kind)
            and (not usable or item["usable"])
        ]

    def add_claim(self, page, section, label, **kwargs):
        self.claims.append((label, kwargs))


def test_category_inventory_keeps_counts_areas_and_scope():
    data = capacity_coverage_data(all_findings(), {"PU": "Veřejná prostranství"}, total_plan_areas=12)
    by_key = {entry["key"]: entry for entry in data["categories"]}
    assert data["category_total"] == 12 and data["totals_consistent"]
    assert by_key["designated_development"]["counted"] is True
    assert by_key["not_residential_eligible"]["counted"] is False
    # Unique area only where the overlap allocation applies; never a fake zero.
    assert by_key["designated_development"]["unique_area"]["value"] == 18_000.0
    assert by_key["existing_stabilized_residential"]["unique_area"]["value"] is None
    # Observed zero category stays zero.
    assert by_key["mixed_use_residential"]["count"]["value"] == 0
    assert data["breakdown_complete"] is True
    pu = next(item for item in data["breakdown"] if item["code"] == "PU")
    assert pu["name"] == "Veřejná prostranství" and pu["value"] == 2


def test_total_mismatch_and_missing_counts_are_reported_not_zeroed():
    findings = [
        dict(item, usable=False, value=None)
        if item["original_id"] == "INV-CATEGORY-NOT_RESIDENTIAL_ELIGIBLE" else item
        for item in all_findings()
    ]
    data = capacity_coverage_data(findings, total_plan_areas=99)
    entry = next(item for item in data["categories"] if item["key"] == "not_residential_eligible")
    assert entry["count"]["value"] is None
    assert data["category_total"] is None
    assert data["breakdown_complete"] is False
    data = capacity_coverage_data(all_findings(), total_plan_areas=99)
    assert data["totals_consistent"] is False


def test_modelled_areas_bounds_and_conditions():
    data = capacity_coverage_data(all_findings())
    areas = {area["area_id"]: area for area in data["areas"]}
    assert set(areas) == {"SU.A1", "SU.A2", "SU.B1"}
    assert areas["SU.A2"]["additional_exact"]["value"] is None
    assert areas["SU.A2"]["additional_lower"]["value"] == 6
    assert data["central_total"] == 23
    # Duplicate condition rows (same rule and text) collapse into one entry.
    assert len(areas["SU.A1"]["conditions"]) == 1
    assert areas["SU.A1"]["conditions"][0]["types"] == ["výšková hladina", "prostorové omezení"]
    assert [item["area_id"] for item in data["other_conditions"]] == ["HU.M1"]


def test_csv_rows_cover_categories_areas_and_conditions():
    rows = csv_rows(capacity_coverage_data(all_findings()))
    types = {row["record_type"] for row in rows}
    assert types == {
        "category", "functional_use_breakdown", "area", "area_condition",
        "area_condition_not_modelled",
    }
    missing = [row for row in rows if row["area_id"] == "SU.A2"
               and row["metric"] == "potential_additional_dwellings_central"]
    assert missing[0]["value"] == "" and missing[0]["status"] == "unavailable"


def test_section_tables_links_claims_and_readability():
    context = FakeContext(all_findings())
    section = page_capacity_coverage.build_capacity_coverage_section(context, "kapacita")
    assert 'id="plochy-v-kapacite"' in section
    assert 'id="kapacita-plochy-tabulka"' in section
    assert 'href="mapy.html?plocha=SU.A1"' in section
    assert "data/kapacita-plochy.csv" in section
    assert "<script" not in section
    # One shared rule listed once, naming both areas and linked from both rows.
    assert section.count("nepřekročí výškovou hladinu 11 m") == 1
    anchor = re.search(r'<li id="(podminky-ploch-\d+)"><strong>SU-5-b-2', section).group(1)
    assert section.count(f'href="#{anchor}"') == 2
    assert "HU.M1 (mimo model)" in section
    assert getattr(context, "capacity_area_script", False) is True
    for label, kwargs in context.claims:
        values = [context.all_findings[item]["value"] for item in kwargs["evidence_ids"]]
        assert values == [kwargs["value"]], label
    reader = pc._dedupe_keyed_blocks(pc._dedupe_identical_paragraphs(pc._dedupe_table_hints(section)))
    page = f"<html><body><main><h1>Kapacita</h1>{reader}</main></body></html>"
    assert internal_identifier_problems("kapacita.html", page) == []
    assert page_readability_problems("kapacita.html", page) == []


def test_section_without_map_or_findings():
    context = FakeContext(all_findings())
    context.map_data = {"available": False}
    section = page_capacity_coverage.build_capacity_coverage_section(context, "kapacita")
    assert "mapy.html" not in section
    assert page_capacity_coverage.build_capacity_coverage_section(FakeContext([]), "kapacita") == ""


def test_review_regressions_labels_identifiers_scope_and_gating():
    findings = all_findings()
    # Unresolved rules must not read as verified even with a verified regulation status.
    for item in findings:
        if item["original_id"] == "RES-AREA-00002-RULE-CONDITIONALITY":
            item["value"] = "conditional_on_unresolved_area_specific_rules"
    # A condition without a plan identifier: row_key ends with the condition type.
    findings.append(
        _finding(
            "CONDITION-AREA-SPECIFIC-77", "development_conditions", "výška nejvýše 9 m",
            field="area_specific_height_limit_condition",
            row_key="plan::SU.B1::area_specific_height_limit_condition",
            spatial="plan_area:plan::SU.B1", status="limited",
        )
    )
    # Non-effective plan areas are not part of the effective-plan total.
    findings.append(
        _finding("INV-CATEGORY-EXCLUDED_NOT_EFFECTIVE_PLAN", "residential_area_inventory", 5,
                 field="area_count")
    )
    data = capacity_coverage_data(findings, total_plan_areas=12)
    assert data["category_total"] == 12 and data["totals_consistent"]
    b1 = next(area for area in data["areas"] if area["area_id"] == "SU.B1")
    assert b1["conditions"][0]["identifier"] == ""
    context = FakeContext(findings)
    section = page_capacity_coverage.build_capacity_coverage_section(context, "kapacita")
    row = re.search(r"SU\.A2</a>.*?</tr>", section, re.S).group(0)
    assert "nevyjasněné" in row and "ověřené, nezapočtené" not in row
    assert "area_specific_height_limit_condition" not in section
    assert "Dalších 5 ploch pochází z neúčinných" in section
    # Fail closed: with every finding gated the section is not rendered.
    gated = [dict(item, usable=False) for item in all_findings()]
    assert capacity_coverage_data(gated)["status"] == "unavailable"
    assert page_capacity_coverage.build_capacity_coverage_section(FakeContext(gated), "kapacita") == ""


def test_partial_gross_area_marks_total_and_counted_area():
    findings = all_findings()
    for item in findings:
        if item["original_id"] == "INV-CATEGORY-NOT_RESIDENTIAL_ELIGIBLE-GROSS-AREA-KNOWN-COUNT":
            item["value"] = 3
        if item["original_id"] == "INV-CATEGORY-DESIGNATED_DEVELOPMENT-UNIQUE-AREA":
            item["consumption_status"] = "limited"
    section = page_capacity_coverage.build_capacity_coverage_section(FakeContext(findings), "kapacita")
    total = re.search(r"Celkem</span></th>.*?</tr>", section, re.S).group(0)
    assert total.count("(část)") == 2
    assert "o celkové výměře nejméně" in section


def test_comparison_chart_keeps_values_from_one_thousand_up():
    row = {
        "scenario": "recent",
        "horizon_year": 2040,
        "spatial_capacity_demand_comparison_status": "conditional_demand_comparison",
        "spatial_capacity_remaining_gross_new_construction_requirement": 1234.56,
        "spatial_capacity_conditional_deliverable_gross_dwellings": 251.9,
    }
    context = FakeContext([])
    context.scenario_linkage, context.effective_horizon = [row], 2040
    context.usable_evidence_ids = lambda ids: []
    comparison = page_spatial_capacity._comparison(context, "kapacita", {"comparison_row_count": 1})
    assert [bar[1] for bar in comparison["bars"]] == [1234.6, 251.9]
