"""Household size changes by a pace per year that comes from censuses."""

import json

import pytest

from municipal_framework import household_pace, housing_demand, housing_model
from municipal_framework.domains.housing_demand import HousingDemand

AGES = {("male", "30_34"): 500.0, ("female", "30_34"): 500.0}
RATES = dict.fromkeys(AGES, 0.2)
ANCHOR = housing_model.household_anchor(AGES, 1000.0, 1000.0, 450.0, 160.0, 430.0, RATES)


def formation(change, year):
    options = {household_pace.OPTION: change, "flat_singleton_rate": True}
    return housing_model.formation(AGES, RATES, ANCHOR, options, year)


def test_household_size_follows_the_pace_from_the_census():
    census = formation(-0.01, 2021)
    assert census["households"] == pytest.approx(450.0)
    assert census["one_person_households"] == pytest.approx(160.0)
    later = formation(-0.01, 2035)
    size = later["household_population"] / later["households"]
    assert size == pytest.approx(1000 / 450 * 0.99**14)
    # More people live alone and the other households are smaller too.
    assert later["one_person_households"] > census["one_person_households"]
    assert 2 < later["multi_person_household_size"] < census["multi_person_household_size"]
    assert formation(0.0, 2035)["occupied_dwellings"] == pytest.approx(430.0)
    assert formation(0.005, 2035)["households"] < 450.0


def test_impossible_household_size_is_an_error():
    with pytest.raises(ValueError, match="below two|zero and one"):
        formation(-0.05, 2060)


def test_variant_that_cannot_last_until_the_last_year_stops_the_run():
    def config(change):
        profile = {"options": {household_pace.OPTION: change}}
        return {"baseline_profile": "main", "profiles": {"main": profile}}

    household_pace.require_possible(ANCHOR, config(-0.01), None, 2040)
    with pytest.raises(ValueError, match="profile main: .* until 2060"):
        household_pace.require_possible(ANCHOR, config(-0.05), None, 2060)


def census_rows(residents_2011, residents_2021, occupied_2011):
    history = [
        {"municipality_code": "1", "census_year": year, "indicator": "population",
         "status": "observed", "value": value}
        for year, value in (("2011", residents_2011), ("2021", residents_2021))
    ]
    dwellings = [{
        "municipality_code": "1", "census_year": "2011", "metric": "dwelling_occupancy_2011",
        "building_type": "all", "category": "occupied", "status": "observed",
        "value": occupied_2011,
    }]
    return dwellings, history


def test_recent_pace_is_local_only_in_larger_municipalities():
    change = household_pace.census_change("1", *census_rows("10000", "9000", "4000"), 4000)
    assert change["recent_pace_basis"] == "municipality_2011_2021"
    assert change["recent_pace"] == pytest.approx(0.9**0.1 - 1)
    national = household_pace.national_pace(2011)
    small = household_pace.census_change("1", *census_rows("900", "990", "400"), 400)
    assert (small["recent_pace_basis"], small["recent_pace"]) == ("czechia_2011_2021", national)
    missing = household_pace.census_change("1", [], [], 400)
    assert missing["recent_pace"] == national
    assert household_pace.baseline_rows(missing) == []


def test_unreliable_local_change_is_replaced_by_the_national_one():
    rows = census_rows("10000", "9000", "4000")
    annual = [{"municipality_code": "1", "year": "2016", "territorial_break": "True"}]
    changed = household_pace.census_change("1", *rows, 4000, annual)
    assert changed["recent_pace_basis"] == "czechia_2011_2021"
    # The ratio of 2011 would divide residents and dwellings of two different territories.
    assert changed["residents_per_occupied_dwelling_2011"] is None
    annual[0]["year"] = "2011"
    unchanged = household_pace.census_change("1", *rows, 4000, annual)
    assert unchanged["recent_pace_basis"] == "municipality_2011_2021"
    extreme = household_pace.census_change("1", *census_rows("6000", "6000", "1000"), 2000)
    assert extreme["recent_pace"] == household_pace.national_pace(2011)


def test_option_outside_a_variant_stops_instead_of_being_ignored():
    with pytest.raises(ValueError, match="add it to a profile"):
        housing_demand.run("Any", assumptions={household_pace.OPTION: -0.01})


def test_need_above_the_dwelling_stock_waits_for_the_first_year():
    stock = housing_model.opening_dwelling_stock(100, 103, 2, 0)
    assert (stock.occupied, stock.total) == (100, 100)
    _, year = housing_model.dwelling_year(stock, 103, 0, 0, 1, 0)
    assert year["gross_new_construction"] == 3


def test_old_percentages_stop_with_the_new_option_named():
    for assumptions in (
        {"singleton_factor_2040": 1.1},
        {"profiles": {"mine": {"multi_person_size_factor_2040": 0.9}}},
        {"sensitivities": {"size": [{"overrides": {"singleton_factor_2040": 1.1}}]}},
    ):
        with pytest.raises(ValueError, match="household_size_change_per_year"):
            housing_demand.run("Any", assumptions=assumptions)


def test_run_of_another_version_says_to_calculate_it_again(monkeypatch, tmp_path):
    domain = HousingDemand()
    parameters = {"opening_year": 2025, "horizon_year": 2040}
    monkeypatch.setattr(
        type(domain), "checked_run", lambda self, *args: {"parameters": parameters}
    )
    recorded = tmp_path / "parameters.json"
    for version in (None, "1.0.0"):
        recorded.write_text(json.dumps({"analytical_contract_version": version}))
        with pytest.raises(ValueError, match="calculate it, the capacity"):
            domain.validate(tmp_path, {}, tmp_path, {})
    recorded.write_text(json.dumps({"analytical_contract_version": "2.0.0"}))
    assert domain.validate(tmp_path, {}, tmp_path, {})["horizon_year"] == 2040
