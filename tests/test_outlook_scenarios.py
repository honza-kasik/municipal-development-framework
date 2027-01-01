"""The table of all scenarios at the end of the outlook and the limits on the method page."""

from types import SimpleNamespace

import pytest

from municipal_framework.composition_findings import BOUNDARIES
from municipal_framework.publication_pages import method_checks
from municipal_framework.publication_pages import outlook_scenarios as outlook


def _row(scenario, population, dwellings=None, revenue=None, **changes):
    return {
        "scenario": scenario, "opening_year": "2025", "horizon_year": "2040",
        "demography_usable": True, "demography_opening_population": "9000",
        "demography_horizon_population": str(population),
        "housing_demand_usable": dwellings is not None,
        "housing_demand_additional_occupied_requirement": dwellings,
        "fiscal_usable": revenue is not None,
        "fiscal_cumulative_demographic_effect_czk": revenue,
    } | changes


def _context(baseline=None, domains=("demography", "fiscal", "housing-demand")):
    claims = []
    cells = {("constant_population", "pace"): {"additional": baseline}} if baseline else {}
    return SimpleNamespace(
        domains=dict.fromkeys(domains, {}), effective_horizon=2040, claims=claims,
        highlights={"demography": {"scenarios": {
            "recent": {"usable": True}, "stress": {"usable": True}}}},
        add_claim=lambda *args, **kwargs: claims.append((args, kwargs)),
        defer_claim=lambda *args, **kwargs: claims.append((args, kwargs)),
        usable_evidence_ids=lambda ids: [item for item in ids if item],
        _housing_profile_data={"cells": cells, "published": "pace"},
    )


def _section(rows, context=None):
    context = context or _context()
    context.scenario_linkage = rows
    context.findings_for = lambda *_args, **_kwargs: []
    return str(outlook.build_outlook_scenarios(context))


def test_scenarios_are_ordered_by_population_with_the_unchanged_one_as_the_base():
    rows = [_row("stress", 6000, "-1200", "-5e8"), _row("recent", 8387.4, "-118", "-204227538")]
    found = outlook.connections(_context(374.1), rows)
    assert [row["scenario"] for row in found["rows"]] == ["constant_population", "recent", "stress"]
    table = outlook.connection_table(found)
    assert table["rows"][0][1:] == ["9\u00a0000", "+370", "základ srovnání"]
    assert table["rows"][1][1:] == ["8\u00a0390", "−120", "−204\u00a0mil.\u00a0Kč"]
    page = _section(rows)
    assert "do roku 2040. U bytů je změna od začátku výhledu. U příjmů" in page
    assert "obyvatel. Co který scénář" in page


def test_refused_values_are_missing_and_never_zero():
    rows = [_row("recent", 8400, "-118", None), _row("stress", 6000, None, "-5e8")]
    found = outlook.connections(_context(), rows)
    cells = {row[0]: row[2:] for row in outlook.connection_table(found)["rows"]}
    assert ["−120", "—"] in cells.values() and ["—", "−500\u00a0mil.\u00a0Kč"] in cells.values()


def test_a_topic_without_values_has_no_column_and_no_explanation():
    page = _section([_row("recent", 8400, "-118")])
    assert "U bytů" in page and "U příjmů" not in page and "sdílených daní</th>" not in page


@pytest.mark.parametrize("rows", [
    [], [_row("recent", 8400)], [_row("recent", 8400, "-118", demography_usable=False)],
])
def test_without_anything_to_connect_there_is_no_section(rows):
    assert _section(rows) == ""


def test_only_displayed_values_become_claims():
    alone, mixed = _context(), _context(374.1)
    _section([_row("recent", 8400)], alone)
    assert alone.claims == []
    refused = _row("stress", 6000, "-900", "-5e8", demography_usable=False)
    page = _section([refused, _row("recent", 8400, "-118")], mixed)
    assert [fields["value"] for _args, fields in mixed.claims] == [8400, -118, 374.1]
    assert "900" not in page


def test_revenue_known_only_by_its_bounds_is_shown_as_a_range():
    context = _context()
    bounds = dict(zip(outlook.REVENUE_BOUNDS, ("-3e8", "-1e8"), strict=True))
    page = _section([_row("recent", 8400, fiscal_usable=True, **bounds)], context)
    assert "−300\u00a0mil. až −100\u00a0mil.\u00a0Kč" in page.replace("&nbsp;", "\u00a0")
    assert [fields["value"] for _args, fields in context.claims] == [8400, -3e8, -1e8]
    half = _row("recent", 8400, fiscal_usable=True, **{outlook.REVENUE_BOUNDS[0]: "-3e8"})
    assert _section([half]) == ""


def test_an_earlier_year_of_a_scenario_is_not_mixed_in():
    rows = [_row("recent", 8400, "-118"), _row("stress", 8800, horizon_year="2035")]
    found = outlook.connections(_context(), rows)
    assert "stress" not in [row["scenario"] for row in found["rows"]]


def test_an_unknown_limit_stays_only_among_the_technical_codes():
    finding = {"kind": "cross_domain_interpretation_boundary", "statement_code": "new", "id": "X"}
    context = SimpleNamespace(findings_for=lambda *_args, **_kwargs: [finding])
    found = method_checks.interpretation_boundaries(context)
    assert found["meanings"] == [] and found["technical"] == [["new", method_checks.NOT_EXPLAINED]]


def test_every_limit_of_the_composition_is_explained():
    codes = {code for _domains, _name, code in BOUNDARIES}
    assert codes <= method_checks.STATEMENT_MEANING_CS.keys()
