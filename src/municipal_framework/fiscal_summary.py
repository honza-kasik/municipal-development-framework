"""Fiscal scenarios summed up to any year, with their evidence.

The annual rows are the result; a summary is always derived from them.  The calculation uses it for
the last year and the composition for an earlier target year.
"""

from decimal import Decimal

from municipal_framework.run_values import as_float, as_int, stable_slug
from municipal_framework.status_rules import Value

# Version 2 states the evidence for a whole series of years.
CONTRACT_VERSION = "2.0.0"
BASELINE = "constant_population_baseline"
ANNUAL_FILE = "annual.csv"
BASELINE_FILE = "constant_population_baseline.csv"
SUMMARY_FILE = "horizon_summary.csv"
LEGISLATION = "hypothetical_not_guaranteed_future_law"
EFFECT = "cumulative_difference_vs_constant_population"
EFFECT_DEFINITION = (
    "Cumulative difference of fully recalculated RUD-based modelled revenue from "
    "constant-population baseline under identical legislation, tax base and other municipalities."
)
BASELINE_DEFINITION = (
    "Cumulative modelled RUD revenue under the constant-population baseline with identical "
    "legislation, real tax base and other municipalities."
)


def finding_id(scenario):
    if scenario == BASELINE:
        return "FISCAL-CONSTANT-POPULATION-BASELINE-HORIZON"
    return f"FISCAL-DEMOGRAPHIC-CUMULATIVE-{stable_slug(scenario)}"


# Summary


def _difference(value, other):
    if value is None or other is None:
        return None
    return float(Decimal(str(value)) - Decimal(str(other)))


def _revenue(row, name, is_exact):
    """A cumulative revenue with its bounds; without the exact value only the bounds are known."""
    lower, upper = as_float(row.get(f"{name}_lower")), as_float(row.get(f"{name}_upper"))
    return as_float(row.get(name)) if is_exact else None, lower, upper


def summary_to_year(scenario, row, constant, *, first_year, baseline_population):
    """The summary of a scenario from its annual row and the constant-population row of the year."""
    status = row.get("cumulative_status") or row.get("status")
    is_exact, is_baseline = status == Value.EXACT, scenario == BASELINE
    name = "cumulative_revenue_czk" if is_baseline else "cumulative_scenario_revenue_czk"
    revenue, lower, upper = _revenue(row, name, is_exact)
    base, base_lower, base_upper = _revenue(constant, "cumulative_revenue_czk", True)
    effect = 0.0 if is_baseline else as_float(row.get(f"{EFFECT}_czk"))
    population, year = as_float(row.get("population_input")), as_int(row["year"])
    column = "cumulative_constant_population_baseline_revenue_czk"
    return {
        "scenario": scenario,
        "first_year": first_year,
        "last_year": year,
        "years": year - first_year + 1,
        "baseline_population": baseline_population,
        "final_population_input": population,
        "final_population_difference": _difference(population, baseline_population),
        "final_statutory_share_pct": as_float(row.get("statutory_share_pct")),
        "final_statutory_share_pct_lower": as_float(row.get("statutory_share_pct_lower")),
        "final_statutory_share_pct_upper": as_float(row.get("statutory_share_pct_upper")),
        "cumulative_revenue_czk": revenue,
        "cumulative_revenue_czk_lower": lower,
        "cumulative_revenue_czk_upper": upper,
        column: base,
        f"{column}_lower": base_lower,
        f"{column}_upper": base_upper,
        "cumulative_demographic_effect_czk": effect if is_exact else None,
        "cumulative_demographic_effect_lower_czk": (
            0.0 if is_baseline else as_float(row.get(f"{EFFECT}_lower_czk"))
        ),
        "cumulative_demographic_effect_upper_czk": (
            0.0 if is_baseline else as_float(row.get(f"{EFFECT}_upper_czk"))
        ),
        "status": status,
        "final_year_status": row.get("status"),
        "legislative_assumption_status": LEGISLATION,
    }


def summaries_to_year(annual, constant, horizon, year):
    """Summaries of all scenarios of a finished run to a year before its last one."""
    rows = {(row.get("scenario"), as_int(row.get("year"))): row for row in annual}
    rows |= {(BASELINE, as_int(row.get("year"))): row for row in constant}
    earlier = []
    for summary in horizon:
        scenario = summary.get("scenario")
        row, first_year = rows.get((scenario, year)), as_int(summary.get("first_year"))
        population = as_float(summary.get("baseline_population"))
        known = {"first_year": first_year, "baseline_population": population}
        if row is None:
            missing = {"status": Value.UNAVAILABLE, "reason": "missing_year"}
            earlier.append({"scenario": scenario, "last_year": year, **known, **missing})
        else:
            base = rows.get((BASELINE, year), {})
            earlier.append(summary_to_year(scenario, row, base, **known))
    return earlier


# Evidence


def _values(summary):
    """The value with its bounds and the status."""
    names = [f"cumulative_demographic_effect{bound}_czk" for bound in ("", "_lower", "_upper")]
    if summary["scenario"] == BASELINE:
        names = [f"cumulative_revenue_czk{bound}" for bound in ("", "_lower", "_upper")]
    values = [summary.get(name) for name in names]
    return {
        **dict(zip(("value", "value_lower", "value_upper"), values, strict=True)),
        "status": summary["status"],
        "final_year_status": summary.get("final_year_status"),
    }


def scenario_finding(summary, source_ids):
    """The finding of a scenario; it holds for all years up to the summary."""
    is_baseline = summary["scenario"] == BASELINE
    column = "cumulative_revenue_czk" if is_baseline else f"{EFFECT}_czk"
    return {
        "id": finding_id(summary["scenario"]),
        "kind": BASELINE if is_baseline else "conditional_scenario",
        "scenario": summary["scenario"],
        "year": summary["last_year"],
        "first_year": summary["first_year"],
        "last_year": summary["last_year"],
        "field": column,
        **_values(summary),
        "source_file": BASELINE_FILE if is_baseline else ANNUAL_FILE,
        "column": column,
        "row_key": summary["scenario"],
        "source_ids": source_ids,
        "definition": BASELINE_DEFINITION if is_baseline else EFFECT_DEFINITION,
    }


def finding_in_year(finding, summaries):
    """The finding of a series with the values of an earlier year; others stay as they are."""
    summary = summaries.get(finding.get("scenario"))
    if summary is None or "first_year" not in finding:
        return finding
    year = summary["last_year"]
    return {**finding, "year": year, "last_year": year, **_values(summary)}
