"""Checks between domains: when they apply, what counts as a mismatch and what only limits."""

import ast
from pathlib import Path

import pytest

from municipal_framework import composition_checks
from municipal_framework.composition_checks import capacity, methodology, population, scenarios
from municipal_framework.composition_checks.base import Inputs, YearlyComparison, verdict
from municipal_framework.evidence_policy import build_policy

ALWAYS = {
    "municipality_identity",
    "dependency_graph_and_contracts",
    "domain_scope_completeness",
    "missing_rejected_limited_observations",
}


def test_without_domains_only_the_general_checks_apply():
    results = composition_checks.run_checks(Inputs({}, {}))
    assert {result["check_id"] for result in results} == ALWAYS
    assert results[0]["status"] == "unavailable" and not results[0]["is_contradiction"]


def test_checks_do_not_import_the_composition():
    for path in Path(composition_checks.__file__).parent.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom):
                names = {alias.name for alias in node.names}
                assert node.module != "municipal_framework.composition", path.name
                assert node.module != "municipal_framework" or "composition" not in names, path.name


def test_mismatch_outweighs_a_limitation():
    assert verdict([], limited=True)["status"] == "limited"
    assert verdict(["x"], limited=True) == {
        "status": "mismatch",
        "is_contradiction": True,
        "mismatch_count": 1,
    }


def test_yearly_comparison_says_what_it_could_not_compare():
    result = YearlyComparison("left", "right")
    assert result.result()["status"] == "unavailable"
    result.compare(2024, 10.0, 10.0, year=2024)
    assert result.result()["status"] == "consistent"
    result.skip("missing", year=2025)
    assert result.result()["status"] == "limited"
    result.compare(2026, 12.0, 10.0, year=2026)
    assert result.result()["status"] == "mismatch"
    assert result.mismatches == [{"year": 2026, "left": 12.0, "right": 10.0, "difference": 2.0}]


def _population_inputs(basis, exposure):
    annual = {
        2023: {"population": 100, "territorial_break": False},
        2024: {"population": 110, "territorial_break": False},
    }
    data = {
        "demography": {"annual": annual},
        "finance": {"exposure": exposure, "exposure_basis": basis},
    }
    return Inputs({"demography": {}, "finance": {}}, data)


@pytest.mark.parametrize(
    ("basis", "expected"),
    [("same_year_year_end_closing_population", "consistent"), (None, "mismatch")],
)
def test_finance_population_is_compared_at_its_own_date(basis, expected):
    result = population.finance_and_demography(_population_inputs(basis, {2024: 110}))
    assert result["status"] == expected


def _scenario_inputs(last_year, requested_to):
    selected = {
        "demography": {"opening_year": 2025, "end_year": 2040},
        "fiscal": {"first_fiscal_year": 2026, "last_fiscal_year": last_year},
    }
    years = range(2026, min(last_year, requested_to or last_year) + 1)
    data = {"fiscal": {"by_scenario_year": {("recent", year): {} for year in years}}}
    return Inputs(selected, data, requested_to)


@pytest.mark.parametrize(
    ("last_year", "requested_to", "expected"),
    [(2040, None, "consistent"), (2040, 2035, "consistent"), (2034, 2035, "mismatch")],
)
def test_longer_run_can_answer_an_earlier_target_year(last_year, requested_to, expected):
    result = scenarios.horizons(_scenario_inputs(last_year, requested_to))
    assert result["status"] == expected
    is_longer = requested_to is not None and last_year > requested_to
    assert bool(result["detail"]["clipped_upstream_horizons"]) == is_longer


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        (["hypothetical_not_guaranteed_future_law"], "consistent"),
        (["guaranteed"], "mismatch"),
        ([], "mismatch"),
    ],
)
def test_future_law_must_be_stated_as_an_assumption(statuses, expected):
    rows = [{"legislative_assumption_status": status} for status in statuses]
    result = methodology.future_law(Inputs({"fiscal": {}}, {"fiscal": {"annual": rows}}))
    assert result["status"] == expected


def _capacity_status(**values):
    row = {"capacity_scenario_id": "central", "status": "validated", **values}
    row.setdefault("existing_dwelling_data_complete", "True")
    selected = {"spatial-capacity": {"validation_status": "complete"}}
    data = {"spatial-capacity": {"summary_rows": [row]}}
    return capacity.arithmetic(Inputs(selected, data, policy=build_policy([])))["status"]


def test_capacity_known_only_by_bounds_is_limited_and_reversed_bounds_are_wrong():
    low, high = "additional_capacity_lower_bound", "additional_capacity_upper_bound"
    exact = "potential_additional_dwellings"
    assert _capacity_status(**{low: "5", high: "5", exact: "5"}) == "consistent"
    assert _capacity_status(**{low: "5", high: "9"}) == "limited"
    assert _capacity_status(**{low: "9", high: "5"}) == "mismatch"
    assert _capacity_status(**{low: "5", high: "9", exact: "7"}) == "mismatch"
