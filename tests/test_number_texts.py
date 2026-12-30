"""Czech number texts and annual scenario values shared by the pages."""

from municipal_framework.publication_render import cz_about, cz_change, cz_percent
from municipal_framework.publication_series import scenario_dataset

FIELDS = {"people": ("Obyvatelé", "osob", 0), "flats": ("Byty", "bytů", 1)}


def test_change_has_a_sign_unless_it_rounds_to_zero():
    values = (2.5, -2.5, 0.49, -0.49, 0, -1234.5)
    assert [cz_change(value) for value in values] == ["+3", "−3", "0", "0", "0", "−1\u00a0235"]


def test_about_rounds_to_tens_from_one_hundred():
    assert [cz_about(value) for value in (-99.5, 104, -1236, 0.5)] == [
        "100", "100", "1\u00a0240", "1"
    ]


def test_percent_uses_only_the_decimal_places_it_needs():
    assert [cz_percent(value) for value in (0.05, 0.005, 0.1234, 0)] == [
        "5 %", "0,5 %", "12,34 %", "0 %"
    ]


def test_scenario_chart_leaves_out_a_metric_without_values():
    series = {"a": {2025: {"people": 5, "flats": None}}, "b": {2026: {"people": 0, "flats": None}}}
    data = scenario_dataset({"a": "A", "b": "B"}, series, FIELDS, "zdroj", zero=set())
    assert list(data["indicators"]) == ["people"] and data["years"] == [2025, 2026]
    values = data["indicators"]["people"]["variants"]["abs"]["values"]
    assert values == {"a": [5, None], "b": [None, 0]}
    assert scenario_dataset({}, {}, FIELDS, "zdroj", zero=set()) is None
