"""Regression tests for conditional fiscal sensitivity presentation and aggregation."""

from __future__ import annotations

import csv
import io
import json
import math

import pytest

from municipal_framework import composition
from municipal_framework import fiscal_sensitivity as fs
from municipal_framework.fiscal_sensitivity_publication import SECTION_TITLE
from municipal_framework.publication_composition import (
    publish_composition,
    verify_composition_publication,
)
from tests import test_composition as ct

FIELDS = [
    "scenario",
    "year",
    "sensitivity_dimension",
    "effect_type",
    "assumption_value",
    "status",
    "effect_vs_core_czk",
    "effect_vs_core_lower_czk",
    "effect_vs_core_upper_czk",
    "core_total_revenue_czk",
    "note",
    "tax_base_year",
]


def _finding(
    *,
    scenario="recent",
    dimension="tax_base_real_growth",
    effect_type="macroeconomic",
    assumption="real_growth_+1.0_pct_per_year_from_2025",
    value=1000.0,
    lower=None,
    upper=None,
    status="exact",
    consumption="conditional",
    usable=True,
    year=2030,
    **extra,
):
    return {
        "id": f"FISCAL-{scenario}-{dimension}-{assumption}",
        "domain": "fiscal",
        "kind": "conditional_sensitivity",
        "scenario": scenario,
        "year": year,
        "effect_type": effect_type,
        "sensitivity_dimension": dimension,
        "assumption_value": assumption,
        "value": value,
        "value_lower": lower if lower is not None else value,
        "value_upper": upper if upper is not None else value,
        "status": status,
        "consumption_status": consumption,
        "usable": usable,
        **extra,
    }


def _annual_rows():
    rows = []
    plus = "real_growth_+1.0_pct_per_year_from_2025"
    minus = "real_growth_-1.0_pct_per_year_from_2025"
    legislation = "hold_rud-301-2025_coefficients_and_rates_constant"
    values = {
        ("recent", "tax_base_real_growth", plus): (1000.0, 1.0),
        ("recent", "tax_base_real_growth", minus): (-500.0, -0.5),
        ("recent", "legislation", legislation): (-300.0, -1.0),
        ("recent", "school_criterion", "constant_baseline_school_count"): (0.0, 0.0),
        ("recent", "employment", "working_age_15_64_proportional"): (-200.0, -0.25),
        ("stress", "tax_base_real_growth", plus): (700.0, 2.0),
        ("constant_population_baseline", "tax_base_real_growth", plus): (600.0, 3.0),
        ("constant_population_baseline", "legislation", legislation): (-400.0, -2.0),
    }
    effect_types = {
        "tax_base_real_growth": "macroeconomic",
        "legislation": "legislative",
        "school_criterion": "school_criterion_sensitivity",
        "employment": "employment_assumption_sensitivity",
    }
    for (scenario, dimension, assumption), (per_year, delta) in values.items():
        for year in range(2026, 2031):
            effect = per_year + delta * (year - 2026)
            lower = effect - (abs(effect) * 0.01 if dimension == "legislation" else 0)
            upper = effect + (abs(effect) * 0.01 if dimension == "legislation" else 0)
            rows.append(
                {
                    "scenario": scenario,
                    "year": year,
                    "sensitivity_dimension": dimension,
                    "effect_type": effect_types[dimension],
                    "assumption_value": assumption,
                    "status": "exact",
                    "effect_vs_core_czk": effect,
                    "effect_vs_core_lower_czk": lower,
                    "effect_vs_core_upper_czk": upper,
                    "core_total_revenue_czk": 1000000.0,
                    "note": "synthetic test sensitivity",
                    "tax_base_year": 2025,
                }
            )
    return rows


def test_presentation_preserves_comparison_basis_sign_unit_price_base_and_zero():
    findings = [
        _finding(
            id="S1",
            assumption="real_growth_+1.0_pct_per_year_from_2025",
            value=1500.0,
        ),
        _finding(
            id="S2",
            assumption="real_growth_-1.0_pct_per_year_from_2025",
            value=-600.0,
        ),
        _finding(
            id="S3",
            dimension="legislation",
            effect_type="legislative",
            assumption="hold_rud-301-2025_coefficients_and_rates_constant",
            value=-350.0,
        ),
        _finding(
            id="S4",
            dimension="school_criterion",
            effect_type="school_criterion_sensitivity",
            assumption="constant_baseline_school_count",
            value=0.0,
        ),
        _finding(
            id="S5",
            dimension="employment",
            effect_type="employment_assumption_sensitivity",
            assumption="working_age_15_64_proportional",
            value=-250.0,
        ),
        _finding(
            id="S6",
            scenario="stress",
            value=1200.0,
        ),
    ]
    presentation = fs.build_fiscal_sensitivity_presentation(
        findings,
        effective_horizon=2030,
        first_fiscal_year=2026,
        tax_base_year=2025,
        selected_regime_id="rud-145-2026",
    )
    assert presentation["status"] == "available"
    assert presentation["reference_scenario"] == "recent"
    assert presentation["scenario_count"] == 2
    assert presentation["total_available_variants"] == 6
    assert presentation["horizon"] == 2030
    assert presentation["tax_base_year"] == 2025
    assert presentation["price_basis"] == fs.DEFAULT_PRICE_BASIS
    assert presentation["unit"] == "CZK"
    recent = next(s for s in presentation["scenarios"] if s["id"] == "recent")
    assert recent["available_variant_count"] == 5
    entries = {
        entry["id"]: entry
        for entry in presentation["variants"]
        if entry["scenario"] == "recent"
    }
    assert entries["S1"]["value"] == 1500.0
    assert entries["S2"]["value"] == -600.0
    assert entries["S4"]["value"] == 0.0
    assert entries["S4"]["available"] is True
    basis = entries["S1"]["comparison_basis"]
    assert "základní fiskální scénář" in basis
    assert "0 %" in basis and "2025" in basis
    assert "vyhlášky č. 145/2026 Sb." in entries["S3"]["comparison_basis"]
    assert "rud-145-2026" not in entries["S3"]["comparison_basis"]
    assert "+1,0" in entries["S1"]["assumption_label"]
    assert "−1,0" in entries["S2"]["assumption_label"]
    assert entries["S1"]["unit"] == "CZK"
    assert entries["S1"]["price_base_year"] == 2025
    assert entries["S1"]["first_year"] == 2026
    assert entries["S1"]["last_year"] == 2030
    assert entries["S1"]["group_id"] == "tax_base_real_growth"
    assert entries["S3"]["group_id"] == "legislation"
    # Positive and negative variants remain separate; no additive total is created.
    assert not any(
        key.lower() in {"sum", "total", "additive_total"} for key in entries["S1"]
    )
    grouped = {group["group_id"] for group in recent["groups"]}
    assert grouped == {
        "tax_base_real_growth",
        "legislation",
        "school_criterion",
        "employment",
    }


def test_unavailable_inputs_are_not_zero_and_bounded_values_keep_bounds():
    findings = [
        _finding(id="ok", value=500.0),
        _finding(
            id="unavailable",
            assumption="real_growth_-1.0_pct_per_year_from_2025",
            value=None,
            lower=None,
            upper=None,
            status="unavailable",
            consumption="unavailable",
            usable=False,
        ),
        _finding(
            id="bounded",
            dimension="legislation",
            effect_type="legislative",
            assumption="hold_rud-301-2025_coefficients_and_rates_constant",
            value=None,
            lower=-900.0,
            upper=-700.0,
            status="bounded_uncertain_raw_area",
            consumption="bounded",
            usable=True,
        ),
    ]
    presentation = fs.build_fiscal_sensitivity_presentation(
        findings,
        effective_horizon=2030,
        first_fiscal_year=2026,
        tax_base_year=2025,
    )
    assert presentation["status"] == "available"
    assert presentation["total_available_variants"] == 2
    assert presentation["total_unavailable_variants"] == 1
    entries = {entry["id"]: entry for entry in presentation["variants"]}
    assert entries["ok"]["value"] == 500.0
    assert entries["unavailable"]["available"] is False
    assert entries["unavailable"]["value"] is None
    assert entries["bounded"]["available"] is True
    assert entries["bounded"]["bounded"] is True
    assert entries["bounded"]["value"] is None
    assert entries["bounded"]["value_lower"] == -900.0
    assert entries["bounded"]["value_upper"] == -700.0
    rows = fs.csv_rows_for_presentation(presentation)
    by_id = {row["finding_id"]: row for row in rows}
    assert by_id["unavailable"]["value_czk"] == ""
    assert by_id["unavailable"]["available"] == "False"
    assert by_id["ok"]["value_czk"] == "500.0"
    assert by_id["bounded"]["value_czk"] == ""
    assert by_id["bounded"]["value_lower_czk"] == "-900.0"


def test_all_sensitivity_findings_unusable_produce_unavailable_section_data():
    findings = [
        _finding(
            id="bad",
            value=None,
            lower=None,
            upper=None,
            status="unavailable",
            consumption="unavailable",
            usable=False,
        )
    ]
    presentation = fs.build_fiscal_sensitivity_presentation(
        findings,
        effective_horizon=2030,
        first_fiscal_year=2026,
        tax_base_year=2025,
    )
    assert presentation["status"] == "unavailable"
    assert presentation["total_available_variants"] == 0
    assert presentation["scenarios"] == []


def test_conflicting_duplicate_sensitivity_findings_fail_closed():
    findings = [
        _finding(id="a", value=1000.0),
        _finding(id="b", value=1200.0),
    ]
    with pytest.raises(ValueError, match="Conflicting fiscal sensitivity"):
        fs.build_fiscal_sensitivity_presentation(
            findings,
            effective_horizon=2030,
            first_fiscal_year=2026,
            tax_base_year=2025,
        )


def test_horizon_aggregation_sums_annual_rows_with_complete_lineage_and_bounds():
    annual_rows = _annual_rows()
    existing = [
        _finding(
            id="UPSTREAM",
            year=2040,
            value=999999.0,
            source_ids=["demography:d" * 1],
        )
    ]
    annual, horizon = fs.derive_horizon_sensitivity_findings(
        annual_rows,
        existing,
        effective_horizon=2030,
        first_fiscal_year=2026,
        tax_base_year=2025,
        default_source_ids=["demography:x", "finance:y", "rud:z"],
    )
    assert len(horizon) == 8
    assert len(annual) == 40
    by_key = {
        (
            finding["scenario"],
            finding["sensitivity_dimension"],
            finding["assumption_value"],
        ): finding
        for finding in horizon
    }
    recent = by_key[
        (
            "recent",
            "tax_base_real_growth",
            "real_growth_+1.0_pct_per_year_from_2025",
        )
    ]
    expected = sum(1000.0 + 1.0 * (year - 2026) for year in range(2026, 2031))
    assert math.isclose(recent["value"], expected)
    assert recent["value_lower"] is not None and recent["value_upper"] is not None
    assert recent["year"] == 2030
    assert recent["status"] == "exact"
    assert len(recent["derived_from"]) == 5
    assert recent["aggregation"]["years"] == [2026, 2027, 2028, 2029, 2030]
    assert recent["aggregation"]["status"] == "verified"
    annual_ids = {finding["id"] for finding in annual}
    assert all(ref in annual_ids for ref in recent["derived_from"])
    assert all(finding["unit"] == "CZK" for finding in horizon)
    assert all(finding["price_basis"] == fs.DEFAULT_PRICE_BASIS for finding in horizon)
    assert all(finding["year"] == 2030 for finding in horizon)
    assert all(finding["value"] != 999999.0 for finding in horizon)
    # Zero annual effect is preserved as an exact zero, not treated as unavailable.
    school = by_key[
        ("recent", "school_criterion", "constant_baseline_school_count")
    ]
    assert school["value"] == 0.0
    assert school["status"] == "exact"


def test_unavailable_annual_year_prevents_full_horizon_sum():
    annual_rows = _annual_rows()
    annual_rows = [
        row
        for row in annual_rows
        if not (
            row["scenario"] == "recent"
            and row["year"] == 2028
            and row["assumption_value"] == "real_growth_+1.0_pct_per_year_from_2025"
        )
    ]
    _, horizon = fs.derive_horizon_sensitivity_findings(
        annual_rows,
        [],
        effective_horizon=2030,
        first_fiscal_year=2026,
        tax_base_year=2025,
    )
    finding = next(
        f
        for f in horizon
        if f["scenario"] == "recent"
        and f["assumption_value"] == "real_growth_+1.0_pct_per_year_from_2025"
    )
    assert finding["value"] is None
    assert finding["value_lower"] is None
    assert finding["value_upper"] is None
    assert finding["status"] == "partial_unavailable"
    assert "2028" in finding["years_unavailable"]
    assert finding["aggregation"]["status"] == "partial_or_unavailable"


def _write_csv(rows, fields=FIELDS):
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def test_composition_and_publication_respect_effective_horizon_and_aggregate(tmp_path):
    existing = [
        _finding(
            id="FISCAL-MACROECONOMIC-recent-real_growth_+1.0_pct_per_year_from_2025",
            year=2040,
            value=999999.0,
            source_ids=[
                "demography:" + "d" * 64,
                "finance:" + "f" * 64,
                "rud:" + "r" * 64,
                "fa_statutory_gross_revenue",
                "rud_decree_145_2026",
            ],
        )
    ]
    sensitivity_csv = _write_csv(_annual_rows())
    ct.make_demography(tmp_path, end_year=2040)
    ct.make_finance(tmp_path)
    ct.make_rud(tmp_path)
    ct.make_fiscal(
        tmp_path,
        first_year=2026,
        last_year=2040,
        findings=existing,
        extra_files={"sensitivity.csv": sensitivity_csv},
    )
    out = tmp_path / "composition"
    checkpoint, _ = composition.run(
        ct.NAME,
        district=ct.DISTRICT,
        domains=["fiscal"],
        runs_root=tmp_path / "runs",
        out=out,
        to=2030,
        offline=True,
    )
    result = out / "results" / checkpoint["fingerprint"]
    evidence = json.loads((result / "evidence.json").read_text(encoding="utf-8"))
    validation = json.loads((result / "validation.json").read_text(encoding="utf-8"))
    sensitivity = [
        finding
        for finding in evidence["findings"]
        if finding.get("domain") == "fiscal"
        and finding.get("kind") == "conditional_sensitivity"
    ]
    assert sensitivity
    admitted = [finding for finding in sensitivity if finding.get("usable")]
    assert admitted
    assert all(finding["year"] == 2030 for finding in admitted)
    excluded = [finding for finding in sensitivity if not finding.get("usable")]
    assert all(
        finding["year"] == 2040
        and finding.get("composition_scope_status")
        == "excluded_upstream_beyond_effective_horizon"
        and finding.get("value") is None
        for finding in excluded
    )
    recent = next(
        finding
        for finding in admitted
        if finding.get("scenario") == "recent"
        and finding.get("assumption_value")
        == "real_growth_+1.0_pct_per_year_from_2025"
    )
    assert math.isclose(
        recent["value"],
        sum(1000.0 + 1.0 * (year - 2026) for year in range(2026, 2031)),
    )
    assert recent["derived_from"]
    all_ids = {finding["id"] for finding in evidence["findings"]}
    assert all(ref in all_ids for ref in recent["derived_from"])
    assert all(
        ref.startswith("fiscal:FISCAL-SENSITIVITY-ANNUAL-")
        for ref in recent["derived_from"]
    )
    assert recent["aggregation"]["status"] == "verified"
    assert recent["unit"] == "CZK"
    assert recent["price_basis"] == fs.DEFAULT_PRICE_BASIS
    assert recent["price_base_year"] == 2025
    assert recent["source_ids"] and recent["resolved_source_ids"]
    assert validation["evidence_integrity"]["fiscal_sensitivity_aggregation"]["status"] == "passed"
    site = tmp_path / "site"
    publish_composition(out, site)
    html = (site / "fiskalni-scenare.html").read_text(encoding="utf-8")
    assert SECTION_TITLE in html
    assert 'id="jak-vysledek-zavisi-na-predpokladech"' in html
    assert "Vybrat citlivostní varianty" in html
    assert "Zobrazit přesné hodnoty" in html
    assert "Srovnávací varianta:" in html
    assert "Kč" in html
    assert "nejde o předpověď" in html or "nikoli o předpověď" in html
    index = (site / "index.html").read_text(encoding="utf-8")
    assert "fiskalni-scenare.html#jak-vysledek-zavisi-na-predpokladech" in index
    rows = list(csv.DictReader((site / "data/fiskalni-citlivosti.csv").open(encoding="utf-8")))
    assert rows
    assert {int(row["last_year"]) for row in rows} == {2030}
    assert all(int(row["first_year"]) == 2026 for row in rows)
    assert {row["unit"] for row in rows} == {"CZK"}
    assert {row["price_base_year"] for row in rows} == {"2025"}
    recent_csv = next(
        row
        for row in rows
        if row["scenario"] == "recent"
        and row["assumption_value"] == "real_growth_+1.0_pct_per_year_from_2025"
    )
    assert math.isclose(
        float(recent_csv["value_czk"]),
        sum(1000.0 + 1.0 * (year - 2026) for year in range(2026, 2031)),
    )
    payload = json.loads(
        (site / "assets/data/fiskalni_citlivosti.json").read_text(encoding="utf-8")
    )
    assert payload["horizon"] == 2030
    assert payload["years"] == [2026, 2027, 2028, 2029, 2030]
    assert payload["reference_scenario"] == "recent"
    assert payload["total_available_variants"] == len(rows)
    assert "2031" not in json.dumps(payload["years"])
    claims = list(csv.DictReader((site / "claim-register.csv").open(encoding="utf-8")))
    sensitivity_claims = [
        row for row in claims if row["section"] == SECTION_TITLE
    ]
    assert sensitivity_claims
    assert any(
        "fiscal:FISCAL-SENSITIVITY-HORIZON-2030" in row["evidence_ids"]
        for row in sensitivity_claims
        if row["evidence_ids"]
    )
    inventory = json.loads((site / "distribution-inventory.json").read_text(encoding="utf-8"))
    component_ids = {component["component_id"] for component in inventory["components"]}
    assert "fiscal-sensitivity-extracts" in component_ids
    assert "generated-fiscal-sensitivity-chart" in component_ids
    assert verify_composition_publication(site) == []


def test_bar_geometry_handles_negative_positive_crossing_and_equal_bounds():
    from municipal_framework.fiscal_sensitivity_publication import _bar_geometry

    scale = 1000.0
    neg = _bar_geometry({"bounded": True, "value_lower": -900.0, "value_upper": -700.0}, scale)
    assert math.isclose(neg[0], 5.0) and math.isclose(neg[1], 10.0)
    assert neg[2] == "is-bounded"
    pos = _bar_geometry({"bounded": True, "value_lower": 700.0, "value_upper": 900.0}, scale)
    assert math.isclose(pos[0], 85.0) and math.isclose(pos[1], 10.0)
    cross = _bar_geometry({"bounded": True, "value_lower": -300.0, "value_upper": 500.0}, scale)
    assert math.isclose(cross[0], 35.0) and math.isclose(cross[1], 40.0)
    equal = _bar_geometry({"bounded": True, "value_lower": -200.0, "value_upper": -200.0}, scale)
    assert math.isclose(equal[0], 40.0) and equal[1] == 0.0
    assert equal[2] == "is-bounded is-equal-bounds"
    exact_neg = _bar_geometry({"bounded": False, "value": -250.0}, scale)
    assert math.isclose(exact_neg[0], 37.5) and math.isclose(exact_neg[1], 12.5)
    assert "is-exact" in exact_neg[2] and "is-negative" in exact_neg[2]
    exact_zero = _bar_geometry({"bounded": False, "value": 0.0}, scale)
    assert math.isclose(exact_zero[0], 50.0) and exact_zero[1] == 0.0
    assert "is-zero" in exact_zero[2]


def test_static_interval_geometry_uses_true_bounds_and_visible_zero_axis():
    from municipal_framework.fiscal_sensitivity_publication import _bar_chart_html

    findings = [
        _finding(
            id="neg",
            assumption="real_growth_-1.0_pct_per_year_from_2025",
            value=None,
            lower=-900.0,
            upper=-700.0,
            status="bounded_uncertain_raw_area",
            consumption="bounded",
            usable=True,
        ),
        _finding(
            id="pos",
            dimension="legislation",
            effect_type="legislative",
            assumption="hold_rud-301-2025_coefficients_and_rates_constant",
            value=None,
            lower=700.0,
            upper=900.0,
            status="bounded_uncertain_raw_area",
            consumption="bounded",
            usable=True,
        ),
    ]
    presentation = fs.build_fiscal_sensitivity_presentation(
        findings,
        effective_horizon=2030,
        first_fiscal_year=2026,
        tax_base_year=2025,
    )
    html = _bar_chart_html(presentation, "recent")
    assert html.count("fiscal-sensitivity-zero-axis") == 2
    # Scale is 900 (largest absolute bound): -900..-700 sits 0-11.11% left of zero,
    # 700..900 sits 88.89-100% right of zero; not -900..0 or 0..900.
    assert 'left:0.0000%;width:11.1111%' in html
    assert 'left:88.8889%;width:11.1111%' in html
    assert "−900 až −700" in html
    assert "+700 až +900" in html
    assert "is-bounded" in html and "is-exact" not in html


def test_public_payload_csv_matches_full_csv_for_exact_and_bounded_variants():
    from types import SimpleNamespace

    from municipal_framework import fiscal_sensitivity_publication as fsp

    findings = [
        _finding(id="exact", value=500.0),
        _finding(
            id="bounded",
            dimension="legislation",
            effect_type="legislative",
            assumption="hold_rud-301-2025_coefficients_and_rates_constant",
            value=None,
            lower=-900.0,
            upper=-700.0,
            status="bounded_uncertain_raw_area",
            consumption="bounded",
            usable=True,
            source_ids=["demography:d" * 1],
        ),
    ]
    context = SimpleNamespace(
        highlights={"fiscal": {"tax_base_year": 2025, "first_fiscal_year": 2026}},
        effective_horizon=2030,
        findings=findings,
        upstream_object=lambda domain, name: {},
        add_claim=lambda *args, **kwargs: None,
        defer_claim=lambda *args, **kwargs: None,
    )
    payload = fsp.fiscal_sensitivity_public_payload(context)
    assert payload["csv_fields"] == list(fsp.CSV_FIELDS)
    variants = {
        variant["id"]: variant
        for scenario in payload["scenarios"]
        for group in scenario["groups"]
        for variant in group["variants"]
    }
    assert variants["exact"]["csv"]["status"] == "exact"
    assert variants["exact"]["csv"]["consumption_status"] == "conditional"
    assert variants["exact"]["csv"]["value_czk"] == "500.0"
    assert variants["bounded"]["csv"]["status"] == "bounded_uncertain_raw_area"
    assert variants["bounded"]["csv"]["consumption_status"] == "bounded"
    assert variants["bounded"]["csv"]["value_czk"] == ""
    assert variants["bounded"]["csv"]["value_lower_czk"] == "-900.0"
    assert variants["bounded"]["csv"]["value_upper_czk"] == "-700.0"
    full_rows = fs.csv_rows_for_presentation(fsp.fiscal_sensitivity_data(context))
    full_by_id = {row["finding_id"]: row for row in full_rows}
    assert full_by_id["exact"] == variants["exact"]["csv"]
    assert full_by_id["bounded"] == variants["bounded"]["csv"]


def test_missing_annual_year_is_partial_unavailable_not_integrity_failure(tmp_path):
    annual = _annual_rows()
    missing = [
        row
        for row in annual
        if not (
            row["scenario"] == "recent"
            and row["year"] == 2028
            and row["assumption_value"] == "real_growth_+1.0_pct_per_year_from_2025"
        )
    ]
    existing = [
        _finding(
            id="FISCAL-MACROECONOMIC-recent-real_growth_+1.0_pct_per_year_from_2025",
            year=2040,
            value=999999.0,
            source_ids=[
                "demography:" + "d" * 64,
                "finance:" + "f" * 64,
                "rud:" + "r" * 64,
                "fa_statutory_gross_revenue",
                "rud_decree_145_2026",
            ],
        )
    ]
    ct.make_demography(tmp_path, end_year=2040)
    ct.make_finance(tmp_path)
    ct.make_rud(tmp_path)
    ct.make_fiscal(
        tmp_path,
        first_year=2026,
        last_year=2040,
        findings=existing,
        extra_files={"sensitivity.csv": _write_csv(missing)},
    )
    out = tmp_path / "composition"
    checkpoint, _ = composition.run(
        ct.NAME,
        district=ct.DISTRICT,
        domains=["fiscal"],
        runs_root=tmp_path / "runs",
        out=out,
        to=2030,
        offline=True,
    )
    assert checkpoint["state"] != "validation_failed"
    result = out / "results" / checkpoint["fingerprint"]
    evidence = json.loads((result / "evidence.json").read_text(encoding="utf-8"))
    validation = json.loads((result / "validation.json").read_text(encoding="utf-8"))
    assert validation["evidence_integrity"]["fiscal_sensitivity_aggregation"]["status"] == "passed"
    sensitivities = {
        (
            finding.get("scenario"),
            finding.get("assumption_value"),
        ): finding
        for finding in evidence["findings"]
        if finding.get("domain") == "fiscal"
        and finding.get("kind") == "conditional_sensitivity"
        and finding.get("year") == 2030
    }
    affected = sensitivities[
        ("recent", "real_growth_+1.0_pct_per_year_from_2025")
    ]
    assert affected["status"] == "partial_unavailable"
    assert affected["consumption_status"] == "unavailable"
    assert affected["usable"] is False
    assert affected["value"] is None
    assert "2028" in affected["years_unavailable"]
    assert "2028" not in affected["years_available"]
    assert "2028" in affected["years_requested"]
    assert len(affected["derived_from"]) == 4
    assert all(ref in {f["id"] for f in evidence["findings"]} for ref in affected["derived_from"])
    assert affected["aggregation"]["years"] == [2026, 2027, 2028, 2029, 2030]
    assert affected["aggregation"]["years_available"] == [2026, 2027, 2029, 2030]
    assert affected["aggregation"]["years_unavailable"] == [2028]
    assert "2028" in affected["reason"]
    other = sensitivities[
        ("recent", "real_growth_-1.0_pct_per_year_from_2025")
    ]
    assert other["usable"] is True
    assert other["value"] is not None
    site = tmp_path / "site"
    publish_composition(out, site)
    html = (site / "fiskalni-scenare.html").read_text(encoding="utf-8")
    assert SECTION_TITLE in html
    rows = list(csv.DictReader((site / "data/fiskalni-citlivosti.csv").open(encoding="utf-8")))
    row_by_id = {row["finding_id"]: row for row in rows}
    affected_csv = row_by_id[affected["id"]]
    assert affected_csv["available"] == "False"
    assert affected_csv["value_czk"] == ""
    assert affected_csv["status"] == "partial_unavailable"
    assert "2028" in affected_csv["aggregation_years"]
    assert row_by_id[other["id"]]["available"] == "True"
    assert float(row_by_id[other["id"]]["value_czk"]) == other["value"]
    assert verify_composition_publication(site) == []


def test_integrity_flags_broken_lineage_but_allows_expected_incomplete_coverage():
    annual = _annual_rows()
    missing = [
        row for row in annual
        if not (
            row["scenario"] == "recent"
            and row["year"] == 2028
            and row["assumption_value"] == "real_growth_+1.0_pct_per_year_from_2025"
        )
    ]
    annual_findings, horizon = fs.derive_horizon_sensitivity_findings(
        missing,
        [],
        effective_horizon=2030,
        first_fiscal_year=2026,
        tax_base_year=2025,
    )
    for finding in annual_findings:
        finding["domain"] = "fiscal"
    for finding in horizon:
        finding["domain"] = "fiscal"
        finding["source_ids"] = ["demography:x"]
        finding["resolved_source_ids"] = ["demography:x"]
    all_findings = annual_findings + horizon
    partial = next(
        f for f in horizon
        if f["scenario"] == "recent"
        and f["assumption_value"] == "real_growth_+1.0_pct_per_year_from_2025"
    )
    assert partial["status"] == "partial_unavailable"
    assert fs.fiscal_sensitivity_integrity_problems(all_findings) == []
    # A reference to a finding that should exist but is absent remains an error.
    partial["derived_from"].append("fiscal:FISCAL-SENSITIVITY-ANNUAL-missing")
    problems = fs.fiscal_sensitivity_integrity_problems(all_findings)
    assert any("unknown_annual_finding" in problem for problem in problems)
    # A complete result missing one expected annual reference is still an error.
    partial["derived_from"].pop()
    complete = next(
        f for f in horizon
        if f["scenario"] == "recent"
        and f["assumption_value"] == "real_growth_-1.0_pct_per_year_from_2025"
    )
    complete["derived_from"] = complete["derived_from"][:-1]
    problems = fs.fiscal_sensitivity_integrity_problems(all_findings)
    assert any("annual_lineage_years_mismatch" in problem for problem in problems)
