"""Defaults of the housing need that come from data of the municipality."""

import pytest

from municipal_framework import housing_assumptions
from municipal_framework.housing_demand import DEFAULT_ASSUMPTIONS


def opening_changes(census_stock):
    baseline = {"opening": {"census_stock": census_stock}}
    defaults = housing_assumptions.for_municipality(DEFAULT_ASSUMPTIONS, baseline)
    return [
        entry["overrides"]["opening_net_other_per_year"]
        for entry in defaults["sensitivities"][housing_assumptions.OPENING_STOCK]
        if "opening_net_other_per_year" in entry["overrides"]
    ]


def test_completions_after_the_census_follow_from_its_date():
    assert housing_assumptions.SHARE_OF_2021_AFTER_CENSUS == pytest.approx(280 / 365)


def test_unexplained_change_of_the_stock_is_in_proportion_to_the_municipality():
    assert opening_changes(80) == pytest.approx([-0.04, 0.04])
    assert opening_changes(40_000) == pytest.approx([-20.0, 20.0])
    assert opening_changes(None) == []


def test_removed_assumptions_about_moving_groups_stop_with_a_message():
    housing_assumptions.check_user_options({"population_targets": []})
    with pytest.raises(ValueError, match="turnover_assumptions no longer exist"):
        housing_assumptions.check_user_options({"turnover_assumptions": {}})
