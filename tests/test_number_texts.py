"""Czech number texts and annual scenario values shared by the pages."""

from municipal_framework import publication_common
from municipal_framework.publication_checks import _states_day
from municipal_framework.publication_render import cz_about, cz_change, cz_day, cz_percent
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


def test_dates_are_written_in_czech_and_other_values_stay():
    assert cz_day("2021-03-26") == "26. 3. 2021"
    assert [cz_day(value) for value in (None, "", 2011, "2011", "neuvedeno")] == [
        "", "", "2011", "2011", "neuvedeno",
    ]
    dates = {"ruian": "2026-12-10", "cadastre_1": "2026-09-07", "cadastre_2": "2026-12-13"}
    assert publication_common._spatial_dates_text(dates) == (
        "RÚIAN 10. 12. 2026; katastrální data 7. 9. 2026 až 13. 12. 2026"
    )
    period = {"verified_period": ["2026-09-01", "2026-12-16"]}
    assert publication_common.verified_period_text(period) == "1. 9. 2026 až 16. 12. 2026"
    assert publication_common.verified_period_text({}) == "—"


def test_check_finds_a_date_in_both_forms():
    assert _states_day("platí k 2031-05-05.", "2031-05-05")
    assert _states_day("platí k 5. 5. 2031.", "2031-05-05")
    assert not _states_day("platí k 15. 5. 2031.", "2031-05-05")
    assert not _states_day("bez data", None)
