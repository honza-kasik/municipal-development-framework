"""Regression tests for conditional age composition findings and publication."""

from __future__ import annotations

import csv
import io
import json
import math

import pytest

from municipal_framework import age_composition as ac
from municipal_framework import composition
from municipal_framework.publication_checks import verify_composition_publication
from municipal_framework.publication_composition import publish_composition
from tests import test_composition as ct

FIELDS = [
    "municipality_code",
    "scenario_or_method",
    "reference_date",
    "resolution",
    "age_group",
    "sex",
    "population",
    "unit",
    "status",
]


def _row(
    group,
    *,
    scenario="recent",
    date="2026-12-31",
    resolution="policy",
    sex="all",
    population="100",
    status="conditional_scenario",
    code="111111",
    unit="people",
):
    return {
        "municipality_code": code,
        "scenario_or_method": scenario,
        "reference_date": date,
        "resolution": resolution,
        "age_group": group,
        "sex": sex,
        "population": population,
        "unit": unit,
        "status": status,
    }


def _simple_policy_rows(
    *,
    scenario="recent",
    date="2026-12-31",
    total=1000.0,
    child_share=0.15,
    working_share=0.60,
    senior_share=0.25,
    with_sex=True,
    children_blank=None,
    status="conditional_scenario",
):
    children_total = total * child_share
    working = total * working_share
    senior = total * senior_share
    values = {
        "children_0_2": (children_total / 3, None),
        "preschool_3_5": (children_total / 3, None),
        "school_6_14": (children_total / 3, None),
        "working_age_15_64": (working, None),
        "age_65_plus": (senior, None),
    }
    rows = [
        _row(
            "total",
            scenario=scenario,
            date=date,
            population=total,
            status=status,
        )
    ]
    if with_sex:
        rows.extend(
            _row(
                "total",
                scenario=scenario,
                date=date,
                sex=sex,
                population=total * share,
                status=status,
            )
            for sex, share in (("male", 0.49), ("female", 0.51))
        )
    for group, (value, _unused) in values.items():
        display = "" if group == children_blank else value
        rows.append(
            _row(
                group,
                scenario=scenario,
                date=date,
                population=display,
                status=status,
            )
        )
        if with_sex:
            for sex, share in (("male", 0.49), ("female", 0.51)):
                rows.append(
                    _row(
                        group,
                        scenario=scenario,
                        date=date,
                        sex=sex,
                        population=value * share,
                        status=status,
                    )
                )
    return rows


def _projection_rows(*, scenario="recent", date="2026-12-31", total=1000.0):
    return [
        {
            "municipality_code": "111111",
            "scenario": scenario,
            "reference_date": date,
            "opening_population": 950.0,
            "closing_population": total,
            "status": "conditional_scenario",
        }
    ]


def test_reference_date_must_be_year_end_and_unique():
    rows = _simple_policy_rows()
    rows[0]["reference_date"] = "2026-06-30"
    with pytest.raises(ValueError, match="YYYY-12-31"):
        ac.validate_projection_groups(rows)
    rows = _simple_policy_rows()
    rows.append(dict(rows[0]))
    with pytest.raises(ValueError, match="Duplicate projection_groups row"):
        ac.validate_projection_groups(rows)
    rows = _simple_policy_rows()
    rows[0]["reference_date"] = "not-a-date"
    with pytest.raises(ValueError, match="Invalid reference_date"):
        ac.validate_projection_groups(rows)


def test_group_aggregation_uses_sex_all_once_and_derives_children_0_14():
    rows = _simple_policy_rows(total=900.0)
    findings = ac.build_age_composition_findings(
        rows,
        projection_rows=_projection_rows(total=900.0),
        municipality_code="111111",
    )
    by_id = {
        item["original_id"] if "original_id" in item else item["id"]: item
        for item in findings
    }
    children = by_id["AGE-2026-RECENT-DERIVED-CHILDREN_0_14"]
    assert math.isclose(children["value"], 135.0)
    assert children["sex"] == "all"
    assert children["derived"] is True
    assert len(children["component_finding_ids"]) == 3
    assert "sex=all" in children["aggregation_formula"]
    working = by_id["AGE-2026-RECENT-POLICY-WORKING_AGE_15_64"]
    assert math.isclose(working["value"], 540.0)
    # The sum of all components plus working age and 65+ equals the total once, not
    # twice and not tripled by male+female rows.
    total = by_id["AGE-2026-RECENT-POLICY-TOTAL"]
    assert math.isclose(
        children["value"] + working["value"] + by_id["AGE-2026-RECENT-POLICY-AGE_65_PLUS"]["value"],
        total["value"],
    )
    presentation = ac.presentation_from_findings(findings)
    assert presentation["status"] == "available"
    assert "children_0_14" in presentation["default_groups"]
    child_group = next(g for g in presentation["groups"] if g["id"] == "children_0_14")
    assert math.isclose(child_group["values"]["recent"][0], 135.0)


def test_sex_all_mismatch_is_rejected_and_not_double_counted():
    rows = _simple_policy_rows(total=1000.0)
    # Break the total sex=all row relative to male+female.
    total_all = next(r for r in rows if r["age_group"] == "total" and r["sex"] == "all")
    total_all["population"] = 999.0
    with pytest.raises(ValueError, match="sex=all differs from male\\+female"):
        ac.validate_projection_groups(rows)
    # Once sex rows agree, presentation consumes sex=all once (not all + male + female).
    rows = _simple_policy_rows(total=1000.0)
    findings = ac.build_age_composition_findings(
        rows, projection_rows=_projection_rows(), municipality_code="111111"
    )
    total = next(f for f in findings if f["age_group"] == "total")
    assert math.isclose(total["value"], 1000.0)
    assert total["sex"] == "all"


def test_derived_children_cross_check_rejects_five_year_mismatch():
    rows = _simple_policy_rows(total=1000.0)
    # Add a complete five-year partition whose 0-14 sum differs from policy bands.
    for group in ac.FIVE_GROUPS:
        value = {
            "0_4": 10.0,
            "5_9": 10.0,
            "10_14": 10.0,
        }.get(group, 0.0)
        if group == "15_19":
            value = 1000.0 - 30.0
        rows.append(
            _row(group, date="2026-12-31", resolution="five_year", population=value)
        )
    with pytest.raises(ValueError, match="Derived children 0-14"):
        ac.validate_projection_groups(rows)


def test_total_must_match_projection_closing_population_same_date():
    rows = _simple_policy_rows(total=1000.0)
    with pytest.raises(ValueError, match="projection.csv closing_population"):
        ac.validate_projection_groups(
            rows,
            projection_rows=_projection_rows(total=1010.0),
            municipality_code="111111",
        )
    # A total in groups with no same-date projection row is not silently accepted.
    with pytest.raises(ValueError, match="lacks matching projection.csv total"):
        ac.validate_projection_groups(
            rows,
            projection_rows=_projection_rows(date="2027-12-31"),
            municipality_code="111111",
        )


def test_unavailable_values_remain_null_not_zero_and_zeros_are_preserved():
    rows = _simple_policy_rows(total=1000.0, children_blank="school_6_14")
    # Remove school_6_14 from rows so only the unavailable component position is built.
    rows = [
        row
        for row in rows
        if not (
            row["age_group"] == "school_6_14" and row["sex"] == "all"
        )
    ]
    rows.append(
        _row(
            "school_6_14",
            sex="all",
            population="",
            status="conditional_scenario",
        )
    )
    findings = ac.build_age_composition_findings(
        rows, projection_rows=_projection_rows(), municipality_code="111111"
    )
    derived = next(
        f
        for f in findings
        if f["age_group"] == "children_0_14"
        and f["kind"] == "conditional_age_composition"
    )
    assert derived["value"] is None
    assert derived["status"] == "unavailable"
    presentation = ac.presentation_from_findings(findings)
    csv_rows = ac.csv_rows_for_presentation(presentation)
    school = [
        row for row in csv_rows
        if row["age_group"] == "school_6_14" and row["scenario_or_method"] == "recent"
    ]
    assert school and school[0]["population"] is None
    assert school[0]["status"] == "unavailable"
    # Zero is a real value and must stay zero, not become unavailable.
    zero_rows = _simple_policy_rows(total=1000.0)
    zero_rows = [
        row
        for row in zero_rows
        if row["age_group"] != "young_adults_20_34"
    ]
    zero_rows.extend(
        _row("young_adults_20_34", population="0", sex=sex, status="conditional_scenario")
        for sex in ("all", "male", "female")
    )
    zero_findings = ac.build_age_composition_findings(
        zero_rows, projection_rows=_projection_rows(), municipality_code="111111"
    )
    zero = next(
        f for f in zero_findings
        if f["age_group"] == "young_adults_20_34" and f["kind"] == "conditional_age_composition"
    )
    assert zero["value"] == 0.0
    assert zero["status"] == "conditional_scenario"


def test_overlapping_groups_are_detected_and_never_added():
    assert ac.groups_overlap("children_0_14", "0_4")
    assert ac.groups_overlap("age_65_plus", "age_85_plus")
    assert ac.groups_overlap("working_age_15_64", "women_15_49")
    assert not ac.groups_overlap("working_age_15_64", "age_65_plus")
    assert not ac.groups_overlap("0_4", "5_9")
    pairs = ac.overlap_pairs(
        ["children_0_14", "working_age_15_64", "age_65_plus", "age_85_plus", "0_4"]
    )
    assert ("age_65_plus", "age_85_plus") in pairs
    assert ("children_0_14", "0_4") in pairs
    assert ("working_age_15_64", "age_65_plus") not in pairs
    selected = ac.select_age_groups(
        ["age_85_plus", "unknown", "children_0_14", "age_85_plus"],
        available_ids=["children_0_14", "age_85_plus"],
    )
    assert selected == ["age_85_plus", "children_0_14"]


def test_horizon_clipping_drops_later_years_from_findings_and_presentation():
    rows = []
    for year in (2026, 2027, 2028):
        total = 1000.0 + (year - 2026) * 10
        rows.extend(
            _simple_policy_rows(total=total, date=f"{year}-12-31")
        )
    projections = []
    for year in (2026, 2027, 2028):
        total = 1000.0 + (year - 2026) * 10
        projections.extend(
            _projection_rows(date=f"{year}-12-31", total=total)
        )
    findings = ac.build_age_composition_findings(
        rows,
        projection_rows=projections,
        municipality_code="111111",
        effective_horizon=2027,
    )
    assert {f["year"] for f in findings} == {2026, 2027}
    presentation = ac.presentation_from_findings(findings, effective_horizon=2027)
    assert presentation["years"] == [2026, 2027]
    assert all(
        len(values) == 2
        for group in presentation["groups"]
        for values in group["values"].values()
    )
    full = ac.prepare_age_composition(
        rows,
        projection_rows=projections,
        municipality_code="111111",
        effective_horizon=2027,
    )
    assert full["years"] == [2026, 2027]


def test_publication_integrates_age_findings_chart_table_csv_and_claims(tmp_path):
    rows = []
    for year in range(2026, 2031):
        total = ct._projection_population("recent", year, 2025)
        rows.extend(
            _simple_policy_rows(scenario="recent", date=f"{year}-12-31", total=total)
        )
        stress_total = ct._projection_population("stress", year, 2025)
        rows.extend(
            _simple_policy_rows(
                scenario="stress", date=f"{year}-12-31", total=stress_total
            )
        )
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows(rows)
    ct.make_demography(
        tmp_path / "runs",
        extra_files={"projection_groups.csv": buffer.getvalue()},
    )
    out = tmp_path / "composition"
    checkpoint, _ = composition.run(
        ct.NAME,
        district=ct.DISTRICT,
        domains=["demography"],
        runs_root=tmp_path / "runs",
        out=out,
        to=2028,
        offline=True,
    )
    result = out / "results" / checkpoint["fingerprint"]
    evidence = json.loads((result / "evidence.json").read_text(encoding="utf-8"))
    age = [
        item
        for item in evidence["findings"]
        if str(item.get("original_id", "")).startswith("AGE-")
    ]
    assert age
    assert all(item["consumption_status"] == "conditional" for item in age)
    assert {item["year"] for item in age} <= {2026, 2027, 2028}
    assert any(item["kind"] == "conditional_age_composition_change" for item in age)
    assert all(item["source_ids"] and item["resolved_source_ids"] for item in age)
    age_ids = {item["id"] for item in age}
    for item in age:
        for ref in item.get("derived_from") or []:
            assert ref in age_ids
            assert ref.startswith("demography:AGE-")
    validation = json.loads((result / "validation.json").read_text(encoding="utf-8"))
    assert (
        validation["evidence_integrity"]["age_composition_provenance"]["status"]
        == "passed"
    )
    site = tmp_path / "site"
    manifest = publish_composition(out, site)
    assert manifest["status"] == "generated"
    html = (site / "obyvatelstvo.html").read_text(encoding="utf-8")
    assert "Jak se může změnit věkové složení obyvatel?" in html
    assert html.count('id="vekove-slozeni"') == 1
    assert "Vybrat věkové skupiny" in html
    assert "Přesné hodnoty" in html
    assert "nejde o předpověď" in html.casefold()
    assert "nejde o předpověď" in html or "není počtem žáků" in html
    assert "věková struktura sama" in html.casefold()
    assert "data/vekove-slozeni.csv" in html
    assert "obyvatelstvo.html#vekove-slozeni" in (site / "index.html").read_text(
        encoding="utf-8"
    )
    payload = json.loads(
        (site / "assets/data/vekove_slozeni.json").read_text(encoding="utf-8")
    )
    assert payload["years"] == [2026, 2027, 2028]
    assert payload["available_group_count"] == len(payload["groups"])
    assert payload["available_scenario_count"] == 2
    assert payload["default_groups"] == [
        "children_0_14",
        "working_age_15_64",
        "age_65_plus",
    ]
    tree = list(csv.DictReader((site / "data/vekove-slozeni.csv").open(encoding="utf-8")))
    assert tree
    assert {int(row["year"]) for row in tree} <= {2026, 2027, 2028}
    assert {row["sex"] for row in tree} == {"all"}
    assert any(row["population"] != "" for row in tree)
    claims = list(csv.DictReader((site / "claim-register.csv").open(encoding="utf-8")))
    age_claims = [
        row for row in claims if row["section"] == "Jak se může změnit věkové složení obyvatel?"
    ]
    assert age_claims
    assert any(row["evidence_ids"].startswith("demography:AGE-") for row in age_claims)
    assert all(
        "demography:AGE-" in row["evidence_ids"]
        for row in age_claims
        if row["kind"] == "finding_value"
    )
    public_evidence = json.loads(
        (site / "evidence-public.json").read_text(encoding="utf-8")
    )
    public_sources = json.loads(
        (site / "data/sources-public.json").read_text(encoding="utf-8")
    )["sources"]
    public_ids = {item["id"] for item in public_evidence["findings"]}
    public_age = [
        item
        for item in public_evidence["findings"]
        if item["id"].startswith("demography:AGE-")
    ]
    assert public_age
    for item in public_age:
        assert item["source_ids"]
        assert item["resolved_source_ids"] == item["source_ids"]
        assert all(source_id in public_sources for source_id in item["source_ids"])
        assert "projection_groups.csv" in item["source_reference"]
        assert item["source_rows"]
        for ref in item.get("derived_from") or []:
            assert ref in public_ids
    finding_register = list(
        csv.DictReader((site / "finding-register.csv").open(encoding="utf-8"))
    )
    register_by_id = {row["evidence_id"]: row for row in finding_register}
    for item in public_age:
        row = register_by_id[item["id"]]
        assert row["source_ids"].split(";") == item["source_ids"]
        if item.get("derived_from"):
            assert set(row["derived_from"].split(";")) == set(item["derived_from"])
    inventory = json.loads((site / "distribution-inventory.json").read_text(encoding="utf-8"))
    component_ids = {component["component_id"] for component in inventory["components"]}
    assert "demography-age-composition-extracts" in component_ids
    assert "generated-demography-age-composition-chart" in component_ids
    assert "assets/age-composition.js" in (site / "manifest.json").read_text(encoding="utf-8")
    assert verify_composition_publication(site) == []
    # Static no-JS fallback tables contain all available group values, not just the default.
    assert "Všechny dostupné věkové skupiny a scénáře" in html
    assert "Děti 0–14 let" in html
    assert "Školní věk 6–14 let" in html


def test_children_0_14_can_be_derived_from_non_overlapping_five_year_bands():
    rows = [_row("total", population="1000.0")]
    for group in ac.FIVE_GROUPS:
        if group in {"0_4", "5_9", "10_14"}:
            value = 50.0
        elif group == "15_19":
            value = 1000.0 - 150.0
        else:
            value = 0.0
        rows.append(
            _row(group, resolution="five_year", population=value)
        )
    findings = ac.build_age_composition_findings(
        rows, projection_rows=_projection_rows(), municipality_code="111111"
    )
    children = next(
        f for f in findings if f["age_group"] == "children_0_14"
    )
    assert math.isclose(children["value"], 150.0)
    assert "resolution=five_year" in children["source_reference"]
    assert len(children["derived_from"]) == 3


def test_out_of_horizon_rows_do_not_require_projection_totals():
    rows = _simple_policy_rows(total=1000.0, date="2026-12-31")
    rows.extend(_simple_policy_rows(total=2000.0, date="2031-12-31"))
    index = ac.validate_projection_groups(
        rows,
        projection_rows=_projection_rows(total=1000.0),
        municipality_code="111111",
        effective_horizon=2030,
    )
    assert all(item["year"] == 2026 for item in index.values())
    findings = ac.build_age_composition_findings(
        rows,
        projection_rows=_projection_rows(total=1000.0),
        municipality_code="111111",
        effective_horizon=2030,
    )
    assert {f["year"] for f in findings} == {2026}


def test_presentation_derives_children_0_14_when_direct_findings_lack_it():
    findings = [
        {
            "id": "demography:AGE-2026-RECENT-POLICY-CHILDREN_0_2",
            "original_id": "AGE-2026-RECENT-POLICY-CHILDREN_0_2",
            "kind": "conditional_age_composition",
            "scenario": "recent",
            "year": 2026,
            "reference_date": "2026-12-31",
            "age_group": "children_0_2",
            "value": 10.0,
            "status": "conditional_scenario",
            "usable": True,
        },
        {
            "id": "demography:AGE-2026-RECENT-POLICY-PRESCHOOL_3_5",
            "original_id": "AGE-2026-RECENT-POLICY-PRESCHOOL_3_5",
            "kind": "conditional_age_composition",
            "scenario": "recent",
            "year": 2026,
            "reference_date": "2026-12-31",
            "age_group": "preschool_3_5",
            "value": 20.0,
            "status": "conditional_scenario",
            "usable": True,
        },
        {
            "id": "demography:AGE-2026-RECENT-POLICY-SCHOOL_6_14",
            "original_id": "AGE-2026-RECENT-POLICY-SCHOOL_6_14",
            "kind": "conditional_age_composition",
            "scenario": "recent",
            "year": 2026,
            "reference_date": "2026-12-31",
            "age_group": "school_6_14",
            "value": 30.0,
            "status": "conditional_scenario",
            "usable": True,
        },
    ]
    presentation = ac.presentation_from_findings(findings)
    group = next(g for g in presentation["groups"] if g["id"] == "children_0_14")
    assert math.isclose(group["values"]["recent"][0], 60.0)
    assert presentation["default_groups"] == ["children_0_14"]


def test_unverified_inputs_cannot_produce_usable_derived_change():
    rows = [
        _row("age_65_plus", date="2026-12-31", population="100", status="unverified"),
        _row("age_65_plus", date="2027-12-31", population="200", status="unverified"),
    ]
    findings = ac.build_age_composition_findings(rows)
    direct = next(
        f for f in findings if f["age_group"] == "age_65_plus"
        and f["kind"] == "conditional_age_composition"
    )
    assert direct["value"] is None
    assert direct["status"] == "unverified"
    assert direct.get("reason")
    change = next(
        f for f in findings if f["kind"] == "conditional_age_composition_change"
    )
    assert change["value"] is None
    assert change["status"] != "conditional_scenario"
    assert "unverified" in str(change.get("reason"))
    assert change["derived_from"]
    assert set(change["input_statuses"].values()) == {"unverified"}


def test_mixed_usable_and_unusable_aggregation_preserves_restriction_and_lineage():
    rows = [
        _row("children_0_2", population="10", status="conditional_scenario"),
        _row("preschool_3_5", population="20", status="conditional_scenario"),
        _row("school_6_14", population="30", status="unverified"),
    ]
    findings = ac.build_age_composition_findings(rows)
    derived = next(
        f for f in findings if f["age_group"] == "children_0_14"
        and f["kind"] == "conditional_age_composition"
    )
    assert derived["value"] is None
    assert derived["status"] not in {"conditional_scenario", "validated", "observed"}
    assert derived["usable"] is False if "usable" in derived else True
    assert "unverified" in str(derived.get("reason"))
    assert len(derived["derived_from"]) == 3
    assert derived["input_statuses"]["school_6_14"] == "unverified"
    assert derived["component_finding_ids"] == derived["derived_from"]
    indexes = {f["id"]: f for f in findings}
    assert all(ref in indexes for ref in derived["derived_from"])
    school = indexes["AGE-2026-RECENT-POLICY-SCHOOL_6_14"]
    assert school["value"] is None
    assert school["status"] == "unverified"


def test_main_age_groups_must_sum_to_total_same_scenario_and_date():
    rows = [
        _row("children_0_2", population="50"),
        _row("preschool_3_5", population="50"),
        _row("school_6_14", population="50"),
        _row("working_age_15_64", population="1600"),
        _row("age_65_plus", population="250"),
        _row("total", population="1000"),
    ]
    with pytest.raises(ValueError, match="main age groups 0-14 \\+ 15-64 \\+ 65\\+"):
        ac.validate_projection_groups(rows)


def test_full_five_year_bands_do_not_hide_wrong_aligned_policy_group():
    rows = [_row("total", population="1000")]
    five_values = {
        "0_4": 50, "5_9": 50, "10_14": 50,
        "15_19": 60, "20_24": 60, "25_29": 60, "30_34": 60, "35_39": 60,
        "40_44": 60, "45_49": 60, "50_54": 60, "55_59": 60, "60_64": 60,
        "65_69": 40, "70_74": 40, "75_79": 40, "80_84": 30, "85_89": 30,
        "90_94": 30, "95_99": 20, "100_plus": 20,
    }
    for group, value in five_values.items():
        rows.append(_row(group, resolution="five_year", population=str(value)))
    rows.extend(
        [
            _row("children_0_2", population="50"),
            _row("preschool_3_5", population="50"),
            _row("school_6_14", population="50"),
            _row("working_age_15_64", population="600"),
            _row("age_65_plus", population="250"),
            # Full five-year bands and total are correct, but this aligned policy group is wrong.
            _row("young_adults_20_34", population="999"),
        ]
    )
    with pytest.raises(ValueError, match="policy group young_adults_20_34"):
        ac.validate_projection_groups(rows)
    # Repairing the aligned policy group makes the complete data pass.
    rows[-1]["population"] = "180"
    index = ac.validate_projection_groups(rows)
    assert len(index) == 28


def test_incomplete_inputs_are_marked_by_actual_coverage_not_complete():
    rows = [
        _row("children_0_2", population="50"),
        _row("preschool_3_5", population="50"),
        _row("school_6_14", population="50"),
        # working age and total are omitted
    ]
    findings = ac.build_age_composition_findings(rows)
    derived = next(
        f for f in findings if f["age_group"] == "children_0_14"
        and f["kind"] == "conditional_age_composition"
    )
    assert derived["main_groups_sum_status"] == "partial"
    assert derived["five_year_partition_status"] == "unavailable"
    assert derived["value"] is not None


def test_age_provenance_uses_only_verified_source_records_and_full_lineage():
    rows = _simple_policy_rows(total=900.0) + _simple_policy_rows(
        total=905.0, date="2027-12-31"
    )
    sources = {
        "mos_territories": {"url": "https://example.test/territories"},
        "mos_2025": {"url": "https://example.test/mos2025"},
    }
    findings = ac.build_age_composition_findings(
        rows,
        projection_rows=_projection_rows(total=900.0)
        + _projection_rows(date="2027-12-31", total=905.0),
        municipality_code="111111",
        verified_sources=sources,
        scenario_parameters={"opening_year": 2025, "scenarios": {"recent": {}}},
    )
    derived = next(
        f for f in findings if f["age_group"] == "children_0_14"
        and f["kind"] == "conditional_age_composition"
    )
    assert derived["source_ids"] == ["mos_2025", "mos_territories"]
    assert all(key in sources for key in derived["source_ids"])
    assert derived["row_key"]
    assert len(derived["source_rows"]) == 3
    assert all(number for number in derived["source_row_numbers"])
    assert derived["derived_from"]
    assert all(ref.startswith("AGE-") for ref in derived["derived_from"])
    assert set(derived["lineage_finding_ids"]) == set(derived["derived_from"])
    change = next(
        f for f in findings if f["kind"] == "conditional_age_composition_change"
    )
    assert change["source_ids"]
    assert change["derived_from"]
    assert change["input_finding_ids"]
    # No synthetic source identifiers: unknown manifest keys are ignored.
    assert "OBY02E" not in derived["source_ids"]


def test_unverified_change_is_not_published_as_usable_composition_value(tmp_path):
    rows = [
        _row("age_65_plus", date="2026-12-31", population="100", status="unverified"),
        _row("age_65_plus", date="2027-12-31", population="200", status="unverified"),
    ]
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows(rows)
    ct.make_demography(
        tmp_path / "runs",
        extra_files={"projection_groups.csv": buffer.getvalue()},
    )
    out = tmp_path / "composition"
    checkpoint, _ = composition.run(
        ct.NAME,
        district=ct.DISTRICT,
        domains=["demography"],
        runs_root=tmp_path / "runs",
        out=out,
        to=2028,
        offline=True,
    )
    result = out / "results" / checkpoint["fingerprint"]
    evidence = json.loads((result / "evidence.json").read_text(encoding="utf-8"))
    age = [
        item
        for item in evidence["findings"]
        if str(item.get("original_id", "")).startswith("AGE-")
    ]
    changes = [
        item
        for item in age
        if item.get("kind") == "conditional_age_composition_change"
    ]
    assert changes
    assert all(item["usable"] is False and item["value"] is None for item in changes)
    assert all(item["consumption_status"] == "unavailable" for item in changes)
    assert all(item["source_ids"] for item in age)
    assert all(item.get("reason") for item in changes)
    assert all(item.get("derived_from") for item in changes)
    site = tmp_path / "site"
    publish_composition(out, site)
    public = json.loads((site / "evidence-public.json").read_text(encoding="utf-8"))
    public_ids = {item["id"] for item in public["findings"]}
    assert not any(
        item.get("kind") == "conditional_age_composition_change"
        for item in public["findings"]
    )
    assert not any(item.startswith("demography:AGE-") for item in public_ids) or all(
        item["value"] is not None
        for item in public["findings"]
        if item["id"].startswith("demography:AGE-")
    )
