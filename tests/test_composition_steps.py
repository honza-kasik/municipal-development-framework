"""The steps of the composition, each without a whole run."""

from pathlib import Path

import pytest

from municipal_framework import composition_request, composition_summary
from municipal_framework.composition_checks.withheld import withhold_details
from municipal_framework.composition_request import Arguments, read_request
from municipal_framework.composition_scope import overall_status
from municipal_framework.composition_selection import Selection, _coverage_order
from municipal_framework.domains import DOMAINS

NOT_IDENTIFYING = {
    "offline": True,
    "refresh": True,
    "execute_missing": False,
    "runs_root": Path("elsewhere"),
    "out": Path("other"),
    "cache": Path("cache"),
}


def _plan(**coverage):
    return {"coverage": {"status": "consistent", **coverage}, "dependency_minimum_scope": {}}


# The request


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"to": "soon"}, "horizon --to must be an integer year: 'soon'"),
        ({"first": 2020, "through": 2010}, "--from year exceeds"),
        ({"to": 2020, "through": 2024}, "precedes requested --through"),
        ({"as_of": "1.1.2026"}, "must be an ISO date"),
        ({"overrides": {"weather": "x"}}, "weather"),
        ({"domains": "waste", "capacity_assumptions": "x.json"}, "spatial-capacity is not"),
        ({"assumptions": {"turnover_assumptions": {}}}, "no longer exist"),
    ],
)
def test_a_wrong_option_is_refused_before_any_work(options, message):
    with pytest.raises(ValueError, match=message):
        read_request(Arguments("Obec", **options))


def test_the_way_of_starting_does_not_identify_the_result():
    plain = read_request(Arguments("Obec", domains="waste"))
    other = read_request(Arguments("Obec", domains="waste", **NOT_IDENTIFYING))
    assert plain.identity() == other.identity()
    assert plain.invocation() != other.invocation()
    assert read_request(Arguments("Obec", to=2040)).identity() != plain.identity()


def test_a_comparison_of_capacity_brings_the_housing_demand():
    request = read_request(
        Arguments("Obec", domains="spatial-capacity", capacity_demand_comparison=True)
    )
    assert request.role("housing-demand") == "requested"
    assert request.role("demography") == "dependency"


def test_an_offline_composition_calculates_nothing():
    request = read_request(Arguments("Obec", offline=True, execute_missing=True))
    assert request.options["execute_missing"] is False
    own = Arguments("Obec", cache="all", waste_cache="mine")
    assert own.cache_of("waste") == Path("mine")
    assert own.cache_of("finance") == Path("all/cz-finance")
    assert set(composition_request.RECORDED_CACHES) < set(composition_request.CACHES)


# The choice of runs


def test_a_run_that_covers_more_of_the_request_goes_first():
    whole = _plan()
    peers = _plan(peers={"satisfied": False})
    one_year = _plan(status="limited", omitted_requested_years=[2020], issues=["a"])
    two_years = _plan(status="limited", omitted_requested_years=[2020, 2021], issues=["a"])
    ordered = sorted([two_years, peers, whole, one_year], key=_coverage_order, reverse=True)
    assert ordered == [whole, peers, one_year, two_years]


def test_a_failed_domain_makes_the_whole_scope_unavailable():
    plans = {"waste": _plan(), "rud": _plan(status="limited")}
    assert overall_status(plans, Selection()) == "limited"
    assert overall_status(plans, Selection(failures={"finance": {}})) == "unavailable"


# What the composition states about its domains


def test_a_refused_finding_takes_its_value_out_of_the_table(monkeypatch):
    finding = {
        "id": "waste:A",
        "domain": "waste",
        "original_id": "A",
        "usable": False,
        "consumption_status": "rejected",
    }
    refused = {"metric": "m", "value": 5, "unit": "t", "original_id": "A"}
    without_reason = {"metric": "n", "value": None, "unit": "t"}
    monkeypatch.setattr(DOMAINS["waste"], "indicators", lambda _: [refused, without_reason])
    runs = {"waste": {"fingerprint": "f"}}
    (row,) = composition_summary.integrated_indicators(runs, {"waste": {}}, [finding])
    assert row["value"] is None and row["usable"] is False
    assert row["status"] == "rejected" and row["evidence_id"] == "waste:A"


def test_only_the_spatial_domains_list_refused_sources():
    run = {"sources": {"rejected_or_unavailable": {"b": 1}, "unavailable": ["a"]}}
    assert composition_summary.unavailable_in("spatial", run) == ["source:a", "source:b"]
    assert composition_summary.unavailable_in("waste", run) == ["source:a"]


def test_limitations_are_read_from_every_form_that_a_run_uses():
    run = {
        "validation": {"limitations": "one"},
        "parameters": {"limitations": ["two", "", {"b": 1}]},
        "state": "complete_with_limitations",
    }
    expected = ["complete_with_limitations", "one", "two", '{"b": 1}']
    assert composition_summary.limitations_of(run) == expected


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        ([], "missing_central_capacity_scenario"),
        ([{"capacity_scenario_id": "central", "status": "rejected"}], "not_usable:rejected"),
    ],
)
def test_capacity_says_why_it_cannot_be_used(rows, expected):
    ((area, reason),) = DOMAINS["spatial-capacity"].unavailable_areas({"summary_rows": rows}, {})
    assert area == "capacity_summary" and reason.endswith(expected)


def test_a_failed_composition_leaves_no_value_in_the_checks():
    scenario = {"capacity_status": "exact", "gross": 120}
    detail = {"scenarios": {"central": scenario}, "coverage_non_modelled_count": 3}
    withhold_details({"check_id": "spatial_capacity_stock_flow_and_bounds", "detail": detail})
    assert detail == {
        "scenarios": {"central": {"capacity_status": "exact", "gross": None}},
        "coverage_non_modelled_count": None,
        "diagnostic_only": True,
    }
    other = {"check_id": "population", "detail": {"years": [2020]}}
    withhold_details(other)
    assert other["detail"] == {"years": [2020]}
