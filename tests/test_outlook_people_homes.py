"""Residents next to occupied dwellings in the overview (issue #122)."""

import re
from types import SimpleNamespace

import pytest

from municipal_framework.publication_pages import outlook_people_homes as page

HOUSING = "recent|pace|reference"


def _shown(people, homes, **changes):
    """Text for 1,000 residents in 400 dwellings of the year 2025, and the registered claims."""
    claims = []
    row = {
        "scenario": "recent", "housing_demand_baseline_scenario_id": HOUSING,
        "opening_year": "2025", "horizon_year": "2040",
        "demography_usable": True, "housing_demand_usable": True,
        "demography_opening_population": 1000, "demography_horizon_population": people[2040],
        "housing_demand_horizon_occupied_dwellings": homes[2040],
        "housing_demand_additional_occupied_requirement": homes[2040] - 400,
    } | changes
    series = [
        {"domain": domain, "metric": metric, "scenario": scenario, "year": year, "value": value,
         "unit": "x", "status": "conditional_scenario", "source_reference": "upstream:x"}
        for domain, metric, scenario, values in (
            ("demography", "closing_population", "recent", people),
            ("housing-demand", "occupied_dwellings", HOUSING, homes),
        ) for year, value in values.items()
    ]
    def claim(_page, _section, label, **fields):
        claims.append((label, fields["value"]))

    context = SimpleNamespace(
        scenario_linkage=[row], scenario_series=series, effective_horizon=2040,
        add_claim=claim, defer_claim=claim,
    )
    html = page.build_people_homes(context, "Byty", "recent", HOUSING)
    text = re.sub(r"<[^>]+>", " ", html).replace("\xa0", " ")
    return re.sub(r"\s+", " ", text).strip(), claims


def test_smaller_households_explain_why_dwellings_fall_less_than_people():
    text, claims = _shown({2026: 990, 2040: 800}, {2026: 399, 2040: 380})
    assert "klesne asi o 20 %, počet obydlených bytů klesne asi o 5 %" in text
    assert "Domácnosti se totiž zmenšují" in text and "2,50" in text and "2,11" in text
    assert ("Obyvatelé (2025)", 1000) in claims and ("Obydlené byty (2025)", 400) in claims


def test_the_text_and_the_chart_name_their_scenario():
    text, _claims = _shown({2040: 800}, {2040: 380})
    assert text.startswith("Ve scénáři „Pokračování nedávné migrace“ počet obyvatel")
    assert "byty ve scénáři „Pokračování nedávné migrace“: změna" in text


@pytest.mark.parametrize("people, homes, phrase", [
    # 2.500 and 2.497 residents per dwelling look the same.
    (1048.74, 420, "proto se obojí mění podobně"),
    (1200, 420, "Domácnosti se totiž zvětšují"), (1050, 420, "proto se obojí mění podobně"),
])
def test_other_directions_have_their_own_explanation(people, homes, phrase):
    text, _claims = _shown({2040: people}, {2040: homes})
    assert phrase in text and "vzroste" in text and "klesne" not in text


@pytest.mark.parametrize("changes", [
    {"demography_usable": False}, {"housing_demand_usable": False}, {"horizon_year": "2035"},
    {"demography_opening_population": None}, {"housing_demand_baseline_scenario_id": "other"},
])
def test_without_both_usable_numbers_there_is_no_chart(changes):
    assert _shown({2040: 800}, {2040: 380}, **changes) == ("", [])
