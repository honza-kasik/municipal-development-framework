"""Household profiles and housing sensitivities on the housing-requirement page (#39, #31)."""

# ruff: noqa: E501

import re

from municipal_framework import publication_composition as pc
from municipal_framework.publication_pages import housing_demand as page_housing_demand
from municipal_framework.publication_readability import (
    internal_identifier_problems,
    page_readability_problems,
)

SIZES = {
    "shared_occupancy": 2.32,
    "reference": 2.26,
    "higher_formation": 2.09,
    "declining_household_size": 2.05,
}
REQUIREMENT = {
    ("recent", "shared_occupancy"): -780.0,
    ("recent", "reference"): -439.0,
    ("recent", "higher_formation"): -76.0,
    ("recent", "declining_household_size"): -77.0,
    ("constant_population", "shared_occupancy"): -384.0,
    ("constant_population", "reference"): 0.0,
    ("constant_population", "higher_formation"): 410.0,
    ("constant_population", "declining_household_size"): 408.0,
}
PROFILE_OPTIONS = {
    "reference": {},
    "declining_household_size": {"singleton_factor_2040": 1.15, "multi_person_size_factor_2040": 0.9},
    "higher_formation": {"singleton_factor_2040": 1.12, "households_per_dwelling_factor_2040": 0.98},
    "shared_occupancy": {"households_per_dwelling_factor_2040": 1.08},
}


def scenario_findings(scenario, profile, stock="reference", year=2040):
    scenario_id = f"{scenario}|{profile}|{stock}"
    prefix = f"HDB-SCENARIO-{scenario}_{profile}_{stock}-HORIZON-"
    common = {
        "domain": "housing-demand",
        "year": year,
        "scenario_id": scenario_id,
        "demographic_scenario": scenario,
        "assumption_profile": profile,
        "stock_scenario": stock,
        "opening_year": 2025,
    }
    values = {
        "ADDITIONAL-OCCUPIED": ("additional_occupied_requirement", REQUIREMENT[(scenario, profile)]),
        "PERSONS-PER-HOUSEHOLD": ("horizon_population_per_household", SIZES[profile]),
        "HOUSEHOLDS": ("horizon_households", 4000.0),
        "GROSS-CONSTRUCTION": ("cumulative_gross_new_construction", 0.0),
        "OCCUPIED-DWELLINGS": ("horizon_occupied_dwellings", 3474.8),
        "CUMULATIVE-LOSSES": ("cumulative_losses", 0.0),
    }
    return [
        {**common, "id": f"housing-demand:{prefix}{suffix}", "original_id": prefix + suffix, "field": field, "value": value}
        for suffix, (field, value) in values.items()
    ]


def sensitivity(dimension, label, parameter, value, base, occupied, gross, year=2040):
    common = {
        "domain": "housing-demand",
        "year": year,
        "sensitivity_dimension": dimension,
        "sensitivity_label": label,
        "parameter": parameter,
        "parameter_value": f'{{"{parameter}": {value}}}',
        "base_parameter_value": f'{{"{parameter}": {base}}}',
        "demographic_scenario": "recent",
        "assumption_profile": "reference",
        "stock_scenario": "reference",
    }
    stem = f"HDB-SENSITIVITY-{dimension}-{label}"
    return [
        {**common, "id": f"housing-demand:{stem}-OCCUPIED-DELTA", "original_id": f"{stem}-OCCUPIED-DELTA", "value": occupied},
        {**common, "id": f"housing-demand:{stem}-DELTA", "original_id": f"{stem}-DELTA", "value": gross},
    ]


class FakeContext:
    def __init__(self, findings, gated=(), horizon="2040", loss_rate=0.0):
        self.all_findings = {item["id"]: item for item in findings}
        self.gated = set(gated)
        self.claims = []
        self.effective_horizon = horizon
        self.highlights = {
            "housing-demand": {
                "baseline_profile": "reference",
                "baseline_stock_scenario": "reference",
                "preferred_demographic_scenario": "recent",
                "reference_profile_horizon_summary": [
                    {"demographic_scenario": "constant_population"},
                    {"demographic_scenario": "recent"},
                ],
            }
        }
        self.parameters = {
            "profiles": {
                name: {"effective_options": options} for name, options in PROFILE_OPTIONS.items()
            },
            "stock_scenarios": {"reference": {"effective_options": {"annual_stock_loss_rate": loss_rate}}},
        }

    def usable_original(self, domain, original_id):
        item = self.all_findings.get(f"{domain}:{original_id}")
        if item is None or original_id in self.gated:
            return None
        return item

    def upstream_object(self, domain, name):
        return self.parameters if name == "parameters.json" else None

    def add_claim(self, page, section, label, **kwargs):
        self.claims.append((label, kwargs))


def all_findings():
    findings = []
    for scenario, profile in REQUIREMENT:
        findings += scenario_findings(scenario, profile)
    findings += sensitivity(
        "dwelling_stock_replacement_rates", "loss_rate_0_01", "annual_stock_loss_rate", 0.01, 0.0, 0.0, 119.04
    )
    findings += sensitivity(
        "dwelling_stock_replacement_rates", "loss_rate_0_005", "annual_stock_loss_rate", 0.005, 0.0, 0.0, 0.0
    )
    findings += sensitivity(
        "household_size_and_occupancy_density", "multi_person_size_0_95",
        "multi_person_size_factor_2040", 0.95, 1.0, 117.6, 0.0,
    )
    findings += sensitivity(
        "future_construction_intensity", "historical_factor_1_5",
        "historical_construction_factor", 1.5, 1.0, 0.0, None,
    )
    return findings


def page(section):
    return f"<html><body><main><h1>Potřeba bydlení</h1>{section}</main></body></html>"


def test_slider_steps_are_the_validated_profiles_ordered_by_household_size():
    context = FakeContext(all_findings())
    data = page_housing_demand.housing_profile_data(context)
    assert data["profiles"] == [
        "shared_occupancy", "reference", "higher_formation", "declining_household_size",
    ]
    html_text = page_housing_demand.build_housing_profile_section(context, "potreba-bydleni")
    assert 'max="3"' in html_text and 'value="1"' in html_text
    assert "Profil 2 z 4: 2,26 · Referenční vývoj domácností" in html_text
    steps = re.findall(r'<div class="hp-profile" data-step="(\d)"[^>]*?( hidden)?>', html_text)
    assert [(step, hidden) for step, hidden in steps] == [
        ("0", " hidden"), ("1", ""), ("2", " hidden"), ("3", " hidden"),
    ]
    # Controls stay hidden until the script reveals them; no values are computed in the browser.
    assert '<div class="hp-controls" hidden>' in html_text
    assert "<script" not in html_text
    assert "−77" in html_text and "+408" in html_text


def test_no_js_exact_table_holds_every_profile_and_scenario():
    context = FakeContext(all_findings())
    html_text = page_housing_demand.build_housing_profile_section(context, "potreba-bydleni")
    table = html_text.split("Zobrazit přesné hodnoty pro všechny profily a scénáře")[1]
    table = table.split("</details>")[0]
    assert len(re.findall(r"<tr>", table)) - 1 == len(REQUIREMENT)
    assert "Klesající velikost domácností" in table and "(hlavní výsledek)" in table
    fields, rows = pc.housing_profile_csv_export(context)
    assert len(rows) == len(REQUIREMENT)
    assert {row["horizon_year"] for row in rows} == {2040}


def test_reader_text_has_no_profile_codes_and_passes_editorial_checks():
    context = FakeContext(all_findings())
    section = page_housing_demand.build_housing_profile_section(context, "potreba-bydleni")
    section += page_housing_demand.build_housing_sensitivity_section(context, "potreba-bydleni")
    section = pc._dedupe_keyed_blocks(pc._dedupe_identical_paragraphs(pc._dedupe_table_hints(section)))
    for code in PROFILE_OPTIONS:
        assert code not in re.sub(r'data-[a-z-]+="[^"]*"', "", section)
    assert internal_identifier_problems("potreba-bydleni.html", page(section)) == []
    assert page_readability_problems("potreba-bydleni.html", page(section)) == []


def test_claims_match_their_findings():
    context = FakeContext(all_findings())
    page_housing_demand.build_housing_profile_section(context, "potreba-bydleni")
    page_housing_demand.build_housing_sensitivity_section(context, "potreba-bydleni")
    assert context.claims
    for _, kwargs in context.claims:
        (evidence_id,) = kwargs["evidence_ids"]
        assert context.all_findings[evidence_id]["value"] == kwargs["value"]


def test_gated_or_out_of_horizon_profile_rows_stay_absent():
    beyond = {item["id"] for item in scenario_findings("recent", "shared_occupancy")}
    findings = [item for item in all_findings() if item["id"] not in beyond]
    findings += scenario_findings("recent", "shared_occupancy", year=2045)
    context = FakeContext(
        findings,
        gated={"HDB-SCENARIO-constant_population_declining_household_size_reference-HORIZON-ADDITIONAL-OCCUPIED"},
    )
    data = page_housing_demand.housing_profile_data(context)
    assert ("constant_population", "declining_household_size") not in data["cells"]
    assert ("recent", "shared_occupancy") not in data["cells"]
    # A profile without a value at the effective horizon is not a slider step.
    assert "shared_occupancy" not in data["profiles"]
    html_text = page_housing_demand.build_housing_profile_section(context, "potreba-bydleni")
    assert "+408" not in html_text and "nelze určit" in html_text
    assert "−780" not in html_text


def test_sensitivities_keep_unavailable_results_and_name_the_largest_effect():
    context = FakeContext(all_findings())
    html_text = page_housing_demand.build_housing_sensitivity_section(context, "potreba-bydleni")
    assert 'id="citlivost-bydleni"' in html_text
    assert "každý rok zanikne 1 % bytů: pak by bylo potřeba postavit zhruba 120 bytů navíc" in html_text
    assert "Menší roční úbytek (0,5 %) by výstavbu nevyvolal" in html_text
    assert "nelze určit (mění jen srovnání s možnou budoucí výstavbou" in html_text
    fields, rows = pc.housing_sensitivity_csv_export(context)
    supply = next(row for row in rows if row["parameter"] == "historical_construction_factor")
    assert supply["cumulative_gross_new_construction_delta"] == ""
    assert supply["occupied_dwellings_delta"] == 0.0


def test_sensitivity_beyond_effective_horizon_is_not_published():
    context = FakeContext(all_findings(), horizon="2035")
    html_text = page_housing_demand.build_housing_sensitivity_section(context, "potreba-bydleni")
    assert "nejsou v tomto ověřeném běhu k dispozici" in html_text


def test_main_result_states_profile_and_zero_dwelling_loss_assumption():
    context = FakeContext(all_findings())
    text = page_housing_demand._housing_assumption_statements(context, page_housing_demand.housing_profile_data(context))
    assert "profilem domácností „Referenční vývoj domácností“" in text
    assert "žádný byt nezanikne (roční úbytek 0 %" in text
    assert "neznamená bourání" in text
    assert 'href="#citlivost-bydleni"' in text and 'href="#velikost-domacnosti"' in text
    other = FakeContext(all_findings(), loss_rate=0.005)
    text = page_housing_demand._housing_assumption_statements(other, page_housing_demand.housing_profile_data(other))
    assert "ročním úbytkem 0,5 % bytů" in text and "žádný byt nezanikne" not in text


def test_negative_change_is_explained_as_pressure_not_empty_dwellings():
    text = page_housing_demand._housing_negative_change_explanation([0.0, -439.0], 2025, 2040)
    assert "stačilo méně obydlených bytů než v roce 2025" in text
    assert "nepočítá s tím, že by přebytek bytů zlevnil bydlení" in text
    assert "ne počet prázdných bytů v roce 2040" in text
    assert page_housing_demand._housing_negative_change_explanation([0.0, 12.0, None], 2025, 2040) == ""
