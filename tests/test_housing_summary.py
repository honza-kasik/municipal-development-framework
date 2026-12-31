"""The summary and the evidence of housing demand for any year of the calculation."""

import csv

import pytest

from municipal_framework import housing_summary
from municipal_framework.domains.housing_demand import HousingDemand

NAME = "low|reference|reference"
VARIANT = {
    "scenario_id": NAME,
    "demographic_scenario": "low",
    "assumption_profile": "reference",
    "stock_scenario": "reference",
}
HISTORY = {
    "historical_mean_annual_completions": 5.0,
    "historical_mean_intensity_per_1000": 4.0,
    "historical_status": "available",
}


def _annual(last_year, status="conditional_scenario"):
    return [
        {
            **VARIANT,
            "year": year,
            "status": status,
            "population": 1000.0 - 10 * (year - 2025),
            "households": 400.0,
            "occupied_dwellings": 380.0 + year - 2025,
            "model_opening_population": 1000.0,
            "model_opening_occupied_dwellings": 380.0,
            "cumulative_gross_new_construction": 2.0 * (year - 2025),
            "cumulative_losses": 0.5 * (year - 2025),
        }
        for year in range(2026, last_year + 1)
    ]


def _summary(last_year):
    return housing_summary.summary_to_year(
        _annual(last_year), last_year, opening_year=2025, history=HISTORY, is_preferred=True
    )


def _as_read(rows, path):
    """The rows after they are written to a table and read again."""
    with path.open("w", newline="") as file:
        writer = csv.DictWriter(file, list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return list(csv.DictReader(path.open()))


def _numbers(row):
    return {name: value for name, value in row.items() if isinstance(value, int | float)}


def _run(tmp_path, status="conditional_scenario"):
    annual = _annual(2040, status)
    _as_read(annual, tmp_path / housing_summary.ANNUAL_FILE)
    _as_read([_summary(2040)], tmp_path / housing_summary.SUMMARY_FILE)
    return {"result_dir": tmp_path, "horizon_year": 2040, "opening_year": 2025, "parameters": {}}


def test_an_earlier_year_of_a_longer_run_equals_a_run_to_that_year(tmp_path):
    annual = _as_read(_annual(2040), tmp_path / "annual.csv")
    longer = _as_read([_summary(2040)], tmp_path / "summary.csv")
    [earlier] = housing_summary.summaries_to_year(annual, longer, 2030)
    exact = _summary(2030)
    assert exact["required_average_annual_construction"] == 2
    assert {name: earlier[name] for name in _numbers(exact) if not name.startswith("hist")} == {
        name: value for name, value in _numbers(exact).items() if not name.startswith("hist")
    } | {"is_preferred_demographic_scenario": "True"}


def test_the_evidence_of_a_series_gives_the_value_of_the_target_year(tmp_path):
    findings = housing_summary.scenario_findings(_summary(2040), ["people"], ["people", "homes"])
    other = {"id": "other", "year": 2021, "value": 1}
    earlier = HousingDemand().findings(_run(tmp_path), [*findings, other], 2030, [])
    exact = housing_summary.scenario_findings(_summary(2030), ["people"], ["people", "homes"])
    assert earlier[-1] is other
    for finding, expected in zip(earlier, exact, strict=False):
        assert finding["id"] == expected["id"] and finding["year"] == 2030
        assert finding["value"] == pytest.approx(expected["value"])
        assert (finding["first_year"], finding["last_year"]) == (2026, 2030)
    assert HousingDemand().findings(_run(tmp_path), findings, 2040, []) is findings


def test_the_evidence_points_to_the_value_in_the_annual_table():
    row = _annual(2030)[-1] | {"cumulative_additional_occupied_requirement": 5.0}
    findings = housing_summary.scenario_findings(_summary(2030), [], [])
    assert len(findings) == len(housing_summary.METRICS)
    for finding in findings:
        assert finding["row_key"] == row["scenario_id"] and finding["year"] == row["year"]
        if finding["column"] is None:
            assert finding["derived_from"]
        else:
            assert finding["value"] == row[finding["column"]], finding["id"]


def test_a_refused_year_has_no_value(tmp_path):
    findings = housing_summary.scenario_findings(_summary(2040), [], [])
    run = _run(tmp_path, status="rejected")
    refused = HousingDemand().findings(run, findings, 2030, [])
    assert {(finding["value"], finding["status"]) for finding in refused} == {(None, "unavailable")}


def test_a_year_that_the_table_does_not_have_is_unavailable():
    annual = [row for row in _annual(2040) if row["year"] != 2030]
    [row] = housing_summary.summaries_to_year(annual, [_summary(2040)], 2030)
    assert (row["status"], row["reason"]) == ("unavailable", "missing_year")
