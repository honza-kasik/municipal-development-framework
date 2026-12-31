"""Domains that answer for themselves, and the direction of imports between the layers."""

import ast
from pathlib import Path

import pytest

from municipal_framework import dependencies
from municipal_framework.domains import DOMAINS, find_domain
from municipal_framework.domains.base import Domain, Request
from municipal_framework.domains.fiscal import BASELINE, rows_at_horizon

PACKAGE = Path(dependencies.__file__).parent
SHARED = ("run_values.py", "run_candidates.py", "evidence_policy.py")
REQUIRED = (
    "validate", "summary", "period", "requested_scope", "scope", "mismatches", "calculate",
    "load", "highlights",
)


def _imports(path):
    """Package modules imported when the module is loaded."""
    found = set()
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.ImportFrom) and node.module == "municipal_framework":
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module.startswith("municipal_framework."):
            found.add(node.module.split(".")[1])
    return found


@pytest.mark.parametrize("kind", DOMAINS)
def test_domain_answers_every_question(kind):
    domain = find_domain(kind)
    assert domain.kind == kind and dependencies.DOMAIN_CONTRACTS[kind] is domain.contract
    missing = [name for name in REQUIRED if getattr(type(domain), name) is getattr(Domain, name)]
    assert missing == []
    assert domain.distinct_files <= set(domain.workflow.ANALYTICAL_OUTPUT_FILES)
    assert dependencies.detect_domain(PACKAGE, domain.distinct_files) == kind


def test_imports_go_one_way():
    above = {"dependencies", "composition", "domains"}
    for name in SHARED:
        assert not _imports(PACKAGE / name) & above, name
    calculations = {domain.workflow_module for domain in DOMAINS.values()}
    for path in (PACKAGE / "domains").glob("*.py"):
        assert not _imports(path) & {"dependencies", "composition", *calculations}, path.name


def test_target_year_before_the_end_of_the_run_comes_from_the_annual_table():
    annual = {"population_input": "90", "cumulative_scenario_revenue_czk": "5", "status": "x"}
    data = {
        "horizon": [{"scenario": "low", "last_year": "2040"}],
        "by_scenario_year": {("low", 2030): annual},
        "scenarios": ["low", "high", BASELINE],
    }
    candidate = {"first_fiscal_year": 2026, "last_fiscal_year": 2040}
    rows = {row["scenario"]: row for row in rows_at_horizon(data, candidate, 2030)}
    assert rows["low"]["cumulative_revenue_czk"] == "5" and rows["low"]["last_year"] == 2030
    # A year without a value is named, never replaced by a later one.
    assert rows["high"]["cumulative_revenue_czk"] is None
    assert rows["high"]["status"] == rows[BASELINE]["status"] == "unavailable"


def test_fiscal_run_must_come_from_the_selected_runs():
    selected = {
        name: {"fingerprint": name, "opening_year": 2025, "end_year": 2040}
        for name in ("demography", "finance", "rud")
    }
    candidate = {
        "first_fiscal_year": 2026,
        "last_fiscal_year": 2040,
        "parameters": {"dependencies": {name: {"fingerprint": name} for name in selected}},
    }
    fiscal = find_domain("fiscal")
    assert fiscal.mismatches(candidate, Request({}, selected, 2035)) == []
    assert len(fiscal.mismatches({**candidate, "last_fiscal_year": 2030},
                                 Request({}, selected, 2035))) == 1
    selected["rud"] = {"fingerprint": "other"}
    (reason,) = fiscal.mismatches(candidate, Request({}, selected, 2035))
    assert "rud" in reason
