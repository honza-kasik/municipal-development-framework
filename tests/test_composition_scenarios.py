"""Scenarios of several domains side by side, and the findings about them together."""

import pytest

from municipal_framework.composition_findings import cross_domain_findings
from municipal_framework.composition_scenarios import link_scenarios
from municipal_framework.composition_sources import SourceGraph
from municipal_framework.evidence_policy import build_policy

DEMOGRAPHY = {
    "annual": {2025: {"population": 1000}},
    "opening_year": 2025,
    "projection": {("recent", 2030): {"closing_population": 900}},
    "scenarios": ["recent"],
}
FISCAL_ROW = {
    "scenario": "recent",
    "last_year": "2030",
    "final_population_input": "900",
    "cumulative_demographic_effect_czk": "-5",
}


def _fiscal(status):
    row = {**FISCAL_ROW, "status": status}
    return {"annual": [], "horizon": [row], "scenarios": ["constant_population_baseline", "recent"]}


def _link(data, horizon=2030, terminal=False, **runs):
    selected = {kind: runs.get(kind, {}) for kind in data}
    return link_scenarios(selected, data, build_policy([], terminal=terminal), horizon)


def _findings(*kinds, checks=(), linkage=(), references=()):
    sources = SourceGraph(objects={"parcels": {}}, references=dict.fromkeys(references, {}))
    return cross_domain_findings(dict.fromkeys(kinds, {}), checks, linkage, sources)


def test_domains_meet_in_the_row_of_a_scenario():
    data = {"demography": DEMOGRAPHY, "fiscal": _fiscal("conditional_scenario")}
    (row,) = _link(data, fiscal={"last_fiscal_year": 2030})
    assert (row["demography_opening_population"], row["demography_horizon_population"]) == (
        1000,
        900,
    )
    assert row["fiscal_cumulative_demographic_effect_czk"] == "-5"
    assert row["fiscal_usable"] is True


def test_a_rejected_domain_does_not_hide_the_others():
    data = {"demography": DEMOGRAPHY, "fiscal": _fiscal("rejected")}
    (row,) = _link(data, fiscal={"last_fiscal_year": 2030})
    assert row["demography_horizon_population"] == 900
    assert row["fiscal_cumulative_demographic_effect_czk"] is None


def test_a_failed_composition_shows_no_value():
    (row,) = _link({"demography": DEMOGRAPHY}, terminal=True)
    assert row["demography_opening_population"] is None
    assert row["demography_horizon_population"] is None


@pytest.mark.parametrize(
    ("data", "horizon"),
    [
        ({}, 2030),
        ({"demography": DEMOGRAPHY}, None),
        ({"demography": {**DEMOGRAPHY, "projection_available": False}}, 2030),
    ],
)
def test_nothing_is_linked_without_a_projection_or_a_target_year(data, horizon):
    assert _link(data, horizon) == []


@pytest.mark.parametrize(
    ("status", "contradiction", "expected"),
    [
        ("consistent", False, ("validated", True)),
        ("limited", False, ("limited", True)),
        ("unavailable", False, ("unavailable", False)),
        ("mismatch", True, ("rejected", False)),
    ],
)
def test_a_reported_check_becomes_a_finding(status, contradiction, expected):
    check = {
        "check_id": "scenario_horizons",
        "domains": ["demography"],
        "detail": {},
        "status": status,
        "is_contradiction": contradiction,
    }
    (finding,) = _findings(checks=[check, {**check, "check_id": "not_reported"}])
    assert finding["id"] == "cross-domain:XD-SCENARIO-HORIZONS"
    assert (finding["consumption_status"], finding["usable"]) == expected


def test_limits_of_interpretation_follow_the_selected_domains():
    (finding,) = _findings("rud", "fiscal", references=["demography:x"])
    assert finding["statement_code"].startswith("additional_rud_revenue")
    assert finding["source_ids"] == ["demography:x"]
    # The territory is not made from another run, so its files are the sources.
    assert {tuple(each["source_ids"]) for each in _findings("spatial")} == {("parcels",)}
