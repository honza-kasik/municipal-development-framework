"""Checks that values with different definitions, prices or laws are not mixed."""

import json

from municipal_framework import status_rules
from municipal_framework.composition_checks.base import check, verdict
from municipal_framework.run_candidates import read_csv_optional
from municipal_framework.run_values import as_float, as_int, is_close
from municipal_framework.status_rules import Check

UNITS = {"population": "persons", "households": "households", "dwellings": "dwellings"}
COUNTS = (
    "households_total",
    "dwellings_occupied",
    "dwellings_total",
    "residents_in_dwellings",
    "population_2021",
    "household_members",
)
# Codes of dwelling occupancy in the census table.
OCCUPIED, UNOCCUPIED, ALL_DWELLINGS = "1", "52", ""
HYPOTHETICAL_LAW = "hypothetical_not_guaranteed_future_law"


def _total_mismatch(field, occupied, unoccupied, total):
    """Occupied and unoccupied dwellings must add up to all dwellings."""
    values = {"occupied": occupied, "unoccupied": unoccupied, "total": total}
    if None in values.values() or is_close(occupied + unoccupied, total):
        return []
    return [{"field": field, **values}]


def _demand_unit_mismatches(baseline, units, stock_flow):
    counts = {field: as_float(baseline.get(field)) for field in COUNTS}
    found = _total_mismatch(
        "census_dwellings_total_identity",
        counts["dwellings_occupied"],
        as_float(baseline.get("dwellings_unoccupied")),
        counts["dwellings_total"],
    )
    found += [
        {"field": f"units.{field}", "expected": unit, "observed": units.get(field)}
        for field, unit in UNITS.items()
        if units.get(field) != unit
    ]
    found += [
        {"field": field, "reason": "negative_count", "value": value}
        for field, value in counts.items()
        if value is not None and value < 0
    ]
    if stock_flow and stock_flow.get("status") != Check.PASSED:
        found.append({"field": "stock_flow_identities", "status": stock_flow.get("status")})
    return found


def _occupancy_code(row):
    try:
        codes = json.loads(row.get("dimension_codes") or "{}")
    except ValueError:
        codes = {}
    return str(codes.get("category", ""))


def _census_dwellings(run):
    """Dwellings of the municipality by the code of their occupancy."""
    code = str(run["municipality"]["code"])
    values = {
        _occupancy_code(row): as_float(row.get("value"))
        for row in read_csv_optional(run["result_dir"] / "census_dwellings.csv")
        if str(row.get("municipality_code")) == code
        and row.get("metric") == "dwelling_occupancy"
        and status_rules.row_usable(row.get("status"))
        and as_float(row.get("value")) is not None
    }
    return values


def _shared_unit_mismatches(inputs, units):
    found = []
    if inputs.has("housing") and units and units.get("dwellings") != "dwellings":
        found.append({"field": "cross_domain_dwelling_unit", "value": units})
    population = str(units.get("population", ""))
    if population and population != "persons":
        found.append({"field": "population_population_unit", "observed": population})
    return found


def units_and_denominators(inputs):
    if not inputs.present("housing", "housing-demand"):
        return None
    detail, mismatches, units = {}, [], {}
    if inputs.has("housing-demand"):
        validation = inputs.part("housing-demand", "validation")
        baseline = inputs.part("housing-demand", "parameters").get("baseline_observed") or {}
        recorded = (validation.get("baseline") or {}).get("units")
        stock_flow, units = validation.get("stock_flow_identities"), recorded or {}
        detail = {
            "baseline_observed": baseline,
            "units": recorded,
            "stock_flow_identities": stock_flow,
        }
        mismatches += _demand_unit_mismatches(baseline, units, stock_flow or {})
    if inputs.has("housing"):
        dwellings = _census_dwellings(inputs.selected["housing"])
        detail["housing_census_dwellings"] = dwellings
        values = (dwellings.get(code) for code in (OCCUPIED, UNOCCUPIED, ALL_DWELLINGS))
        mismatches += _total_mismatch("housing_census_dwellings_total_identity", *values)
    mismatches += _shared_unit_mismatches(inputs, units)
    return check(
        "statistical_units_and_denominators",
        inputs.present("housing", "housing-demand", "demography", "fiscal"),
        "resident, household, occupied-dwelling and total-dwelling units kept distinct; counts "
        "additive",
        **verdict(mismatches),
        policy="households, occupied dwellings, total dwellings and residents are distinct units; "
        "one household is never equated with one dwelling",
        detail={**detail, "mismatches": mismatches},
    )


def historical_breaks(inputs):
    compared = inputs.present("demography", "housing", "housing-demand")
    if not compared:
        return None
    population = inputs.data.get("demography", {}).get("breaks", {})
    housing = inputs.data.get("housing", {})
    breaks = {
        "demography_territorial_break_years": population.get("territorial", []),
        "demography_census_break_years": population.get("census", []),
        "housing_housing_method_break_years": housing.get("method_break_years", []),
        "housing_territorial_break_years": housing.get("territorial_break_years", []),
    }
    detail = dict(breaks)
    if inputs.has("housing-demand"):
        baseline = inputs.part("housing-demand", "validation").get("baseline") or {}
        detail |= {
            "housing_demand_opening_bridge_breaks": baseline.get("opening_stock_bridge_breaks"),
            "housing_demand_historical_coverage": baseline.get("historical_coverage"),
            "housing_demand_population_reference_check": baseline.get(
                "cross_domain_population_reconciliation"
            ),
        }
    return check(
        "historical_breaks_and_methodology",
        compared,
        "territorial, census and housing-method breaks and historical comparison limitations",
        **verdict([], limited=any(breaks.values())),
        policy="breaks limit like-for-like comparison; they are disclosed and never converted into "
        "artificial equality or silent period merging",
        detail=detail,
    )


def _price_mismatches(inputs, finance, fiscal, tax_year, annual_tax_years):
    requested = (inputs.part("finance", "identity").get("request") or {}).get("price_base_year")
    base, found = finance.get("base_year"), []
    if None not in (requested, base) and int(requested) != int(base):
        found.append({"field": "finance_price_base_year", "request": requested, "validation": base})
    used = fiscal.get("base_year")
    if inputs.has("finance", "fiscal") and int(base or -1) != int(used or -2):
        found.append(
            {
                "field": "fiscal_finance_price_base_year",
                "finance": base,
                "fiscal_finance_baseline": used,
            }
        )
    if tax_year is not None and annual_tax_years and {int(tax_year)} != annual_tax_years:
        found.append(
            {
                "field": "fiscal_constant_real_tax_base_year",
                "parameter_tax_base_year": tax_year,
                "annual_tax_base_years": sorted(annual_tax_years),
            }
        )
    return found


def price_base(inputs):
    compared = inputs.present("finance", "fiscal")
    if not compared:
        return None
    finance = inputs.part("finance", "validation").get("price_index") or {}
    baseline = inputs.part("fiscal", "validation").get("finance_baseline") or {}
    fiscal = baseline.get("price_index") or {}
    tax_year = inputs.part("fiscal", "parameters").get("tax_base_year")
    rows = inputs.data.get("fiscal", {}).get("annual", [])
    annual_tax_years = {as_int(row.get("tax_base_year")) for row in rows} - {None}
    mismatches = _price_mismatches(inputs, finance, fiscal, tax_year, annual_tax_years)
    return check(
        "monetary_price_base_assumptions",
        compared,
        "CPI price-base year and constant-real tax-base year consistency across historical finance "
        "and conditional fiscal outputs",
        **verdict(mismatches),
        policy="nominal and real values name their price base; conditional fiscal real tax base "
        "uses the complete statutory year and never mixes price bases silently",
        detail={
            "finance_price_index": finance,
            "fiscal_finance_baseline_price_index": fiscal,
            "fiscal_tax_base_year": tax_year,
            "fiscal_annual_tax_base_years": sorted(annual_tax_years),
            "monetary_note": "finance historical values are nominal and constant-price values use "
            "the named CPI base year; fiscal conditional tax base is held constant in real CZK of "
            "the complete statutory tax-base year unless an explicit real-growth sensitivity is "
            "selected",
            "mismatches": mismatches,
        },
    )


def _law_mismatches(inputs, regime, known_regimes, statuses):
    found = []
    if inputs.has("rud") and regime and regime not in known_regimes:
        found.append(
            {
                "field": "selected_regime_id",
                "fiscal_regime": regime,
                "rud_period_regimes": sorted(known_regimes),
            }
        )
    status = {
        "field": "legislative_assumption_status",
        "statuses": statuses,
        "expected": HYPOTHETICAL_LAW,
    }
    if not statuses:
        found.append({**status, "reason": "missing"})
    elif any("hypothetical" not in name for name in statuses):
        found.append(status)
    return found


def future_law(inputs):
    if not inputs.has("fiscal"):
        return None
    legislation = inputs.part("fiscal", "validation").get("legislation") or {}
    regime = legislation.get("selected_regime_id")
    periods = inputs.data["rud"]["periods"] if inputs.has("rud") else []
    known_regimes = {row.get("regime_id") for row in periods}
    recorded = (row.get("legislative_assumption_status") for row in inputs.data["fiscal"]["annual"])
    statuses = sorted({str(status) for status in recorded if status})
    mismatches = _law_mismatches(inputs, regime, known_regimes, statuses)
    return check(
        "legislative_and_future_law_assumptions",
        inputs.present("rud", "fiscal"),
        "fiscal selected legislative regime exists in selected RUD periods and future-law "
        "assumptions are explicitly hypothetical",
        **verdict(mismatches),
        policy="future legislation is a conditional assumption, never a guaranteed legal regime; "
        "current parameters are not extrapolated as observed future law",
        detail={
            "selected_regime_id": regime,
            "rud_regime_ids": sorted(known_regimes),
            "legislative_assumption_statuses": statuses,
            "legislation": legislation,
            "mismatches": mismatches,
        },
    )
