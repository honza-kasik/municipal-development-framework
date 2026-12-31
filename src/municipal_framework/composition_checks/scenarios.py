"""Checks that the scenario domains use the same scenarios and years."""

from municipal_framework.composition_checks.base import check, verdict
from municipal_framework.domains.fiscal import BASELINE

LAST_YEAR = {"fiscal": "last_fiscal_year", "housing-demand": "horizon_year"}
FIRST_YEAR = {"fiscal": "first_fiscal_year", "housing-demand": "opening_year"}


def fiscal_identities(inputs):
    if not inputs.has("demography", "fiscal"):
        return None
    population = set(inputs.data["demography"]["scenarios"])
    fiscal = set(inputs.data["fiscal"]["scenarios"]) - {BASELINE}
    missing, extra = sorted(population - fiscal), sorted(fiscal - population)
    return check(
        "scenario_identities_demography_fiscal",
        ["demography", "fiscal"],
        "demographic scenario identities present in both projection and conditional fiscal outputs",
        **verdict(missing + extra),
        policy="fiscal conditional scenarios retain the validated demographic scenario identities "
        "and do not invent equivalent scenarios",
        detail={
            "demography_scenarios": sorted(population),
            "fiscal_scenarios": sorted(fiscal),
            "missing_from_fiscal": missing,
            "extra_in_fiscal": extra,
        },
    )


def demand_identities(inputs):
    if not inputs.has("demography", "housing-demand"):
        return None
    population = set(inputs.data["demography"]["scenarios"])
    recorded = inputs.part("housing-demand", "parameters").get("demographic_scenarios") or {}
    available = {
        name
        for name, info in recorded.items()
        if str((info or {}).get("status") or "").startswith("available")
    }
    unavailable = set(recorded) - available
    expected = population | {"constant_population"}
    missing, extra = sorted(expected - set(recorded)), sorted(available - expected)
    extra_unavailable = sorted(unavailable - expected)
    return check(
        "scenario_identities_demography_housing_demand",
        ["demography", "housing-demand"],
        "demographic scenario identities in housing-demand, including the explicit "
        "constant-population baseline",
        **verdict(missing + extra, limited=extra_unavailable),
        policy="available housing-demand scenarios correspond to validated demography scenarios "
        "plus an explicit constant-population baseline; explicitly unavailable scenario records "
        "remain isolated",
        detail={
            "demography_scenarios": sorted(population),
            "housing_demand_scenarios": sorted(recorded),
            "housing_demand_available_scenarios": sorted(available),
            "housing_demand_unavailable_scenarios": sorted(unavailable),
            "missing_from_housing_demand": missing,
            "extra_available_in_housing_demand": extra,
            "extra_unavailable_in_housing_demand": extra_unavailable,
        },
    )


def _difference(kind, field, expected, observed):
    return {"domain": kind, "field": field, "expected": expected, "observed": observed}


def _is_longer_than_requested(inputs, last):
    horizon = inputs.horizon
    return inputs.requested_to is not None and horizon is not None and last > horizon


def _period_mismatches(inputs, kind, start, first_projected, table, years):
    """What differs in the first year, the last year and the years of the table."""
    run, horizon = inputs.selected[kind], inputs.horizon
    first, last = run[FIRST_YEAR[kind]], run[LAST_YEAR[kind]]
    found = []
    if first != start:
        found.append(_difference(kind, FIRST_YEAR[kind], start, first))
    if last != horizon and not _is_longer_than_requested(inputs, last):
        found.append(_difference(kind, LAST_YEAR[kind], horizon, last))
    expected = set(range(first_projected, (horizon or last) + 1))
    if years and years != expected:
        field = f"{table}_year_coverage"
        found.append(_difference(kind, field, sorted(expected), sorted(years)))
    return found


def _horizon_mismatches(inputs):
    opening, found = inputs.selected["demography"]["opening_year"], []
    if inputs.has("fiscal"):
        rows = inputs.data["fiscal"]["by_scenario_year"]
        years = {year for scenario, year in rows if scenario != BASELINE}
        first = inputs.selected["fiscal"]["first_fiscal_year"]
        found += _period_mismatches(inputs, "fiscal", opening + 1, first, "annual.csv", years)
    if inputs.has("housing-demand"):
        years = {year for _scenario, year in inputs.data["housing-demand"]["population"]}
        first = inputs.selected["housing-demand"]["opening_year"] + 1
        table = "demand_scenarios_annual.csv"
        found += _period_mismatches(inputs, "housing-demand", opening, first, table, years)
    if inputs.has("housing") and inputs.selected["housing"]["last_year"] < opening:
        last = inputs.selected["housing"]["last_year"]
        found.append(_difference("housing", "last_year", f">={opening}", last))
    return found


def _clipped(inputs):
    """Runs that go beyond the target year of the composition."""
    horizon = inputs.horizon
    last_years = {
        kind: inputs.selected[kind].get(LAST_YEAR[kind]) for kind in LAST_YEAR if inputs.has(kind)
    }
    return {
        kind: {"upstream_horizon": last, "effective_horizon": horizon}
        for kind, last in last_years.items()
        if horizon is not None and last > horizon
    }


def horizons(inputs):
    compared = inputs.present("demography", "housing", "fiscal", "housing-demand")
    if not inputs.has("demography") or len(compared) < 2:
        return None
    mismatches = _horizon_mismatches(inputs)
    return check(
        "scenario_horizons",
        compared,
        "opening year, first projected year and effective final horizon across scenario domains",
        **verdict(mismatches),
        policy="conditional scenarios must share a compatible opening year and requested horizon; "
        "missing dependencies never silently reduce scope",
        detail={
            "requested_to": inputs.requested_to,
            "effective_horizon": inputs.horizon,
            "clipped_upstream_horizons": _clipped(inputs),
            "mismatches": mismatches,
        },
    )
