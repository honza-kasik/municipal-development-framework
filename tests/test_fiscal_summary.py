"""The summary and the evidence of fiscal scenarios for any year of the calculation."""

from municipal_framework import fiscal_summary
from municipal_framework.domains import fiscal
from municipal_framework.domains.fiscal import Fiscal
from municipal_framework.fiscal_summary import BASELINE, EFFECT

KNOWN = {"first_year": 2026, "baseline_population": 1000.0}


def _tables(last_year, uncertain_from=None):
    """One scenario that loses 10 a year against a revenue of 100 a year."""
    annual, constant = [], []
    for year in range(2026, last_year + 1):
        count = year - 2025
        is_exact = uncertain_from is None or year < uncertain_from
        status = "exact" if is_exact else "bounded_uncertain_raw_area"
        annual.append(
            {
                "scenario": "low-growth",
                "year": str(year),
                "status": "exact",
                "cumulative_status": status,
                "population_input": str(1000 - count),
                f"{EFFECT}_czk": str(-10 * count) if is_exact else "",
                f"{EFFECT}_lower_czk": str(-11 * count),
                f"{EFFECT}_upper_czk": str(-9 * count),
                "cumulative_scenario_revenue_czk": str(90 * count),
            }
        )
        base = {"cumulative_revenue_czk": str(100 * count), "population_input": "1000"}
        constant.append({"year": str(year), "status": "exact", **base})
    rows = {"low-growth": annual[-1], BASELINE: constant[-1]}
    horizon = [
        fiscal_summary.summary_to_year(name, row, constant[-1], **KNOWN)
        for name, row in rows.items()
    ]
    return {"annual": annual, "constant": constant, "horizon": horizon}


def test_an_earlier_year_of_a_longer_run_equals_a_run_to_that_year():
    earlier = Fiscal().summaries_at(_tables(2040), 2030)
    assert earlier == _tables(2030)["horizon"]
    [low, baseline] = earlier
    assert low["cumulative_demographic_effect_czk"] == -50
    assert low["cumulative_constant_population_baseline_revenue_czk"] == 500
    assert baseline["cumulative_revenue_czk"] == 500


def test_the_evidence_of_a_series_gives_the_value_of_the_target_year():
    findings = [fiscal_summary.scenario_finding(row, ["rud"]) for row in _tables(2040)["horizon"]]
    summaries = {row["scenario"]: row for row in Fiscal().summaries_at(_tables(2040), 2030)}
    earlier = [fiscal_summary.finding_in_year(finding, summaries) for finding in findings]
    expected = [fiscal_summary.scenario_finding(row, ["rud"]) for row in _tables(2030)["horizon"]]
    assert earlier == expected
    assert [finding["value"] for finding in earlier] == [-50, 500]
    other = {"id": "sensitivity", "scenario": "low-growth", "year": 2040}
    assert fiscal_summary.finding_in_year(other, summaries) is other


def test_an_uncertain_year_before_the_target_leaves_only_bounds():
    [low, _] = Fiscal().summaries_at(_tables(2040, uncertain_from=2028), 2030)
    assert low["status"] == "bounded_uncertain_raw_area" and low["final_year_status"] == "exact"
    assert low["cumulative_demographic_effect_czk"] is None
    assert low["cumulative_demographic_effect_lower_czk"] == -55
    # Before the uncertain year the same run is exact.
    [low, _] = Fiscal().summaries_at(_tables(2040, uncertain_from=2028), 2027)
    assert low["cumulative_demographic_effect_czk"] == -20


def test_a_year_that_the_table_does_not_have_is_unavailable():
    tables = _tables(2040)
    tables["annual"] = [row for row in tables["annual"] if row["year"] != "2030"]
    [low, baseline] = Fiscal().summaries_at(tables, 2030)
    assert (low["status"], low["reason"]) == ("unavailable", "missing_year")
    assert baseline["cumulative_revenue_czk"] == 500


def test_a_missing_baseline_is_reported():
    tables = _tables(2040)
    at_target = Fiscal().summaries_at(tables, 2030)
    assert fiscal._scenario_endpoints(tables, at_target) == ([], [])
    tables["constant"] = [row for row in tables["constant"] if row["year"] != "2030"]
    at_target = Fiscal().summaries_at(tables, 2030)
    assert fiscal._scenario_endpoints(tables, at_target) == ([BASELINE], [BASELINE])
