"""Household profiles and housing sensitivities on the housing-requirement page (#39, #31)."""

# ruff: noqa: E501

import re

from municipal_framework import publication_composition as pc
from municipal_framework.publication_pages import housing_demand as page_housing_demand
from municipal_framework.publication_pages.housing_construction import build_construction_range
from municipal_framework.publication_pages.housing_profile import (
    build_housing_profile_section,
    housing_profile_data,
)
from municipal_framework.publication_pages.housing_sensitivity import (
    build_housing_sensitivity_section,
)
from municipal_framework.publication_readability import (
    internal_identifier_problems,
    page_readability_problems,
)

SIZES = {
    "households_as_in_2021": 2.26,
    "long_term_pace": 2.02,
    "recent_pace": 1.86,
}
REQUIREMENT = {
    ("recent", "households_as_in_2021"): -439.0,
    ("recent", "long_term_pace"): -118.0,
    ("recent", "recent_pace"): 151.0,
    ("constant_population", "households_as_in_2021"): 0.0,
    ("constant_population", "long_term_pace"): 374.0,
    ("constant_population", "recent_pace"): 686.0,
}
PACES = {"households_as_in_2021": 0.0, "long_term_pace": -0.0059, "recent_pace": -0.0103}
PROFILE_OPTIONS = {
    name: {"household_size_change_per_year": change} for name, change in PACES.items()
}


def annual_rows():
    return [
        {
            "scenario_id": f"recent|{name}|reference", "year": str(year),
            "status": "conditional_scenario", "model_opening_population": "9448",
            "occupied_dwellings": str(4000 + index * 100 + year - 2026),
        }
        for index, name in enumerate(PACES) for year in (2026, 2027, 2040, 2045)
    ]


def census_findings():
    stem = "HDB-BASELINE-household_pace-residents_per_occupied_dwelling_"
    return [
        {"domain": "housing-demand", "id": f"housing-demand:{stem}{year}",
         "original_id": f"{stem}{year}", "value": value}
        for year, value in ((2011, 2.677), (2021, 2.414))
    ]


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
        "POPULATION": ("horizon_population", 8387.0),
        "HOUSEHOLDS": ("horizon_households", 4000.0),
        "GROSS-CONSTRUCTION": ("cumulative_gross_new_construction", 0.0),
        "OCCUPIED-DWELLINGS": ("horizon_occupied_dwellings", 3474.8),
        "CUMULATIVE-LOSSES": ("cumulative_losses", 0.0),
    }
    findings = [
        {**common, "id": f"housing-demand:{prefix}{suffix}", "original_id": prefix + suffix, "field": field, "value": value}
        for suffix, (field, value) in values.items()
    ]
    # As in real results, only some findings state the opening year.
    findings[-1].pop("opening_year")
    return findings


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
        "assumption_profile": "long_term_pace",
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
        self.deferred = []
        self.effective_horizon = horizon
        self.scenario_series = []
        self.highlights = {
            "housing-demand": {
                "opening_year": 2025,
                "baseline_profile": "long_term_pace",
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
            "household_pace": {
                "recent_pace_basis": "municipality_2011_2021",
                "national_members_per_household": {"1991": 2.57, "2021": 2.15},
                "national_source": {"publisher": "ČSÚ", "url": "https://csu.gov.cz/x"},
            },
        }

    def usable_original(self, domain, original_id):
        item = self.all_findings.get(f"{domain}:{original_id}")
        if item is None or original_id in self.gated:
            return None
        return item

    def upstream_object(self, domain, name):
        return self.parameters if name == "parameters.json" else None

    def upstream_rows(self, domain, name):
        return annual_rows()

    def defer_claim(self, page, section, label, **kwargs):
        self.deferred.append((label, kwargs))

    def add_claim(self, page, section, label, **kwargs):
        self.claims.append((label, kwargs))


def all_findings():
    findings = census_findings()
    for scenario, profile in REQUIREMENT:
        findings += scenario_findings(scenario, profile)
    findings += sensitivity(
        "dwelling_stock_replacement_rates", "loss_rate_0_01", "annual_stock_loss_rate", 0.01, 0.0, 0.0, 119.04
    )
    findings += sensitivity(
        "dwelling_stock_replacement_rates", "loss_rate_0_005", "annual_stock_loss_rate", 0.005, 0.0, 0.0, 0.0
    )
    findings += sensitivity(
        "future_construction_intensity", "historical_factor_1_5",
        "historical_construction_factor", 1.5, 1.0, 0.0, None,
    )
    return findings


def change_notes(context, changes=()):
    return page_housing_demand.build_change_notes(
        context, housing_profile_data(context), changes, 2040
    )


def page(section):
    return f"<html><body><main><h1>Potřeba bydlení</h1>{section}</main></body></html>"


def section_text(context):
    section = build_housing_profile_section(context, "potreba-bydleni")
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", section))


def test_section_explains_every_variant_before_the_numbers():
    context = FakeContext(all_findings())
    assert housing_profile_data(context)["profiles"] == list(PACES)
    text = section_text(context)
    assert "připadlo v obci na jeden obydlený byt 2,68 obyvatele, v roce 2021 už jen 2,41" in text
    assert "zůstanou stejně velké jako v roce 2021: asi o 440 obydlených bytů méně" in text
    assert "zmenšovat jako v celém Česku od roku 1991, o 0,6 % ročně (hlavní varianta): asi o 120" in text
    assert "jako v této obci mezi sčítáními 2011 a 2021, o 1,0 % ročně: asi o 150 obydlených bytů více" in text
    assert "z 9 448 na 8 387" in text.replace("\u00a0", " ")
    assert "ne o počet bytů, které je potřeba postavit" in text
    assert "Za hlavní bereme dlouhodobé tempo, protože vychází ze třiceti let" in text
    assert "Tak malé domácnosti v roce 2021 neměla žádná česká obec" in text


def test_annual_course_ends_at_the_horizon_and_shows_every_variant():
    html_text = build_housing_profile_section(FakeContext(all_findings()), "potreba-bydleni")
    assert html_text.count('class="line-series') >= 3 or "line-series-3" in html_text
    assert "2040" in html_text and "2045" not in html_text
    assert "<script" not in html_text


def test_growing_households_and_national_pace_are_described_as_such():
    context = FakeContext(all_findings())
    context.parameters["household_pace"]["recent_pace_basis"] = "czechia_2011_2021"
    context.parameters["profiles"]["recent_pace"]["effective_options"] = {
        "household_size_change_per_year": 0.004
    }
    text = section_text(context)
    assert "budou zvětšovat jako v celém Česku mezi sčítáními 2011 a 2021" in text
    assert "proto používáme celostátní" in text
    del context.parameters["household_pace"]["recent_pace_basis"]
    context._housing_profile_data = None
    assert "celostátní" not in section_text(context)


def test_no_js_exact_table_holds_every_profile_and_scenario():
    context = FakeContext(all_findings())
    html_text = build_housing_profile_section(context, "potreba-bydleni")
    table = html_text.split("Zobrazit všechny scénáře vývoje obyvatel")[1]
    table = table.split("</details>")[0]
    assert len(re.findall(r"<tr>", table)) - 1 == len(REQUIREMENT)
    assert "Nedávné tempo změny velikosti domácností" in table and "(hlavní výsledek)" in table
    fields, rows = pc.housing_profile_csv_export(context)
    assert len(rows) == len(REQUIREMENT)
    assert {row["horizon_year"] for row in rows} == {2040}


def test_reader_text_has_no_profile_codes_and_passes_editorial_checks():
    context = FakeContext(all_findings())
    section = build_housing_profile_section(context, "potreba-bydleni")
    section += build_housing_sensitivity_section(context, "potreba-bydleni")
    section = pc.without_repetition(section)
    for code in PROFILE_OPTIONS:
        assert code not in re.sub(r'data-[a-z-]+="[^"]*"', "", section)
    assert internal_identifier_problems("potreba-bydleni.html", page(section)) == []
    assert page_readability_problems("potreba-bydleni.html", page(section)) == []


def test_claims_match_their_findings():
    context = FakeContext(all_findings())
    build_housing_profile_section(context, "potreba-bydleni")
    build_housing_sensitivity_section(context, "potreba-bydleni")
    assert context.claims
    for _, kwargs in context.claims:
        (evidence_id,) = kwargs["evidence_ids"]
        assert context.all_findings[evidence_id]["value"] == kwargs["value"]


def test_gated_or_out_of_horizon_profile_rows_stay_absent():
    beyond = {item["id"] for item in scenario_findings("recent", "recent_pace")}
    findings = [item for item in all_findings() if item["id"] not in beyond]
    findings += scenario_findings("recent", "recent_pace", year=2045)
    context = FakeContext(
        findings,
        gated={"HDB-SCENARIO-constant_population_long_term_pace_reference-HORIZON-ADDITIONAL-OCCUPIED"},
    )
    data = housing_profile_data(context)
    assert ("constant_population", "long_term_pace") not in data["cells"]
    assert ("recent", "recent_pace") not in data["cells"]
    # A variant without a value at the effective horizon is not shown.
    assert "recent_pace" not in data["profiles"]
    html_text = build_housing_profile_section(context, "potreba-bydleni")
    assert "374" not in html_text and "151" not in html_text


def test_sensitivities_keep_unavailable_results_and_name_the_largest_effect():
    context = FakeContext(all_findings())
    html_text = build_housing_sensitivity_section(context, "potreba-bydleni")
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
    html_text = build_housing_sensitivity_section(context, "potreba-bydleni")
    assert "nejsou v tomto ověřeném běhu k dispozici" in html_text


def test_main_result_states_profile_and_zero_dwelling_loss_assumption():
    context = FakeContext(all_findings())
    text = change_notes(context)
    assert "předpokladem „Dlouhodobé tempo změny velikosti domácností“" in text
    assert "žádný byt nezanikne (roční úbytek 0 %" in text
    assert "neznamená bourání" in text
    assert 'href="#citlivost-bydleni"' in text and 'href="#velikost-domacnosti"' in text
    other = FakeContext(all_findings(), loss_rate=0.005)
    text = change_notes(other)
    assert "ročním úbytkem 0,5 % bytů" in text and "žádný byt nezanikne" not in text


def test_negative_change_is_explained_as_pressure_not_empty_dwellings():
    context = FakeContext(all_findings())
    text = change_notes(context, [0.0, -439.0])
    assert "stačilo méně obydlených bytů než v roce 2025" in text
    assert "nepočítá s tím, že by přebytek bytů zlevnil bydlení" in text
    assert "ne počet prázdných bytů v roce 2040" in text
    assert "Záporné číslo znamená" not in change_notes(context, [0.0, 12.0])


def construction_text(context):
    section = build_construction_range(context, "potreba-bydleni")
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", section))


def test_new_construction_is_a_range_by_the_yearly_loss_of_dwellings():
    context = FakeContext(all_findings())
    text = construction_text(context)
    assert "Za roky 2026–2040 by bylo potřeba postavit asi 0, když žádný byt nezanikne" in text
    assert "asi 120, když každý rok zanikne 1 % bytů" in text
    assert "příklady, ne odhad pro tuto obec" in text
    values = [claim["value"] for _label, claim in context.deferred]
    assert values == [0.0, 0.0, 119.04]


def test_new_construction_without_two_values_is_not_presented_as_one_number():
    findings = [item for item in all_findings() if "loss_rate" not in item["id"]]
    assert build_construction_range(FakeContext(findings), "potreba-bydleni") == ""


def test_new_construction_of_a_thousand_dwellings_or_more_is_readable():
    findings = all_findings()
    for item in findings:
        if item["id"].endswith("loss_rate_0_01-DELTA"):
            item["value"] = 1234.0
    text = construction_text(FakeContext(findings))
    assert "asi 1 230, když každý rok zanikne 1 % bytů" in text


def test_new_construction_before_the_last_year_of_the_run_comes_from_annual_scenarios():
    context = FakeContext(all_findings(), horizon="2035")
    context.parameters["stock_scenarios"]["replacement_maintenance"] = {
        "effective_options": {"annual_stock_loss_rate": 0.005}
    }
    context.scenario_series = [
        {"domain": "housing-demand", "metric": "cumulative_gross_new_construction", "year": 2035,
         "scenario": f"recent|long_term_pace|{stock}", "value": value, "source_reference": stock}
        for stock, value in (("reference", 12.0), ("replacement_maintenance", 90.0))
    ]
    text = construction_text(context)
    assert "Za roky 2026–2035 by bylo potřeba postavit asi 12, když žádný byt nezanikne" in text
    assert "asi 90, když každý rok zanikne 0,5 % bytů" in text
