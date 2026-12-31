"""Housing demand of one scenario summed up to any year, with its evidence.

The annual rows are the result; a summary is always derived from them.  The calculation uses it for
the last year and the composition for an earlier target year.
"""

import re
from math import fsum

from municipal_framework.run_values import as_float, as_int

# Version 2 states the evidence for a whole series of years.
CONTRACT_VERSION = "2.0.0"
ANNUAL_FILE = "demand_scenarios_annual.csv"
SUMMARY_FILE = "horizon_summary.csv"
CALCULATED = "conditional_scenario"
PERSONS_PER_HOUSEHOLD = "horizon_population_per_household"
# The evidence of a scenario: end of the name, column of the summary, unit and definition.
METRICS = (
    (
        "POPULATION",
        "horizon_population",
        "people",
        "Conditional demographic scenario population, not a forecast or market demand",
    ),
    (
        "OCCUPIED-DWELLINGS",
        "horizon_occupied_dwellings",
        "occupied dwellings",
        "Conditional occupied dwelling requirement under explicit household/occupancy assumptions",
    ),
    (
        "GROSS-CONSTRUCTION",
        "cumulative_gross_new_construction",
        "dwellings",
        "Conditional cumulative gross new construction requirement, distinct from additional "
        "occupied demand and not a market feasibility estimate",
    ),
    (
        "HOUSEHOLDS",
        "horizon_households",
        "households",
        "Conditional number of households at the horizon under the household profile; households "
        "are not dwellings",
    ),
    (
        "ADDITIONAL-OCCUPIED",
        "additional_occupied_requirement",
        "occupied dwellings",
        "Signed change in required occupied dwellings from the opening year to the horizon; "
        "negative values mean fewer occupied dwellings, not demolition",
    ),
    (
        "CUMULATIVE-LOSSES",
        "cumulative_losses",
        "dwellings",
        "Cumulative dwelling losses implied by the stock scenario's assumed annual loss rate; an "
        "assumption, not observed demolitions",
    ),
    (
        "PERSONS-PER-HOUSEHOLD",
        PERSONS_PER_HOUSEHOLD,
        "people per household",
        "Horizon population divided by horizon households (residents per household, including "
        "residents outside private households)",
    ),
)
# Where the annual table has the value under another name; None is a value calculated from others.
ANNUAL_COLUMNS = {
    "horizon_population": "population",
    "horizon_occupied_dwellings": "occupied_dwellings",
    "horizon_households": "households",
    "additional_occupied_requirement": "cumulative_additional_occupied_requirement",
    "scenario_status": "status",
    PERSONS_PER_HOUSEHOLD: None,
}
# Columns of the annual table that a summary reads.
NUMBERS = (
    "population",
    "households",
    "occupied_dwellings",
    "opening_population",
    "opening_modelled_occupied_dwellings",
    "opening_total_stock",
    "model_opening_population",
    "model_opening_households",
    "model_opening_occupied_dwellings",
    "total_stock_if_requirements_met",
    "cumulative_gross_new_construction",
    "cumulative_built_for_occupancy",
    "cumulative_built_for_market_reserve",
    "cumulative_reuse",
    "cumulative_conversion_additions",
    "cumulative_losses",
)


def stable_slug(value):
    text = str(value).replace("+", "_plus_").replace("-", "_minus_")
    return re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_") or "value"


def finding_id(scenario_id, suffix):
    return f"HDB-SCENARIO-{stable_slug(scenario_id)}-HORIZON-{suffix}"


# Summary


def _minus(value, other):
    return value - other if value is not None and other is not None else None


def _ratio(value, other):
    return value / other if value is not None and other else None


def _change(first, last):
    """What changed from the opening year to the year of the summary."""
    occupied = first.get(
        "model_opening_occupied_dwellings", first.get("opening_modelled_occupied_dwellings")
    )
    population = first.get("model_opening_population", first.get("opening_population"))
    households = first.get("model_opening_households")
    additional = _minus(last.get("occupied_dwellings"), occupied)
    return {
        "opening_population": population,
        "horizon_population": last.get("population"),
        "population_change": _minus(last.get("population"), population),
        "opening_households": households,
        "horizon_households": last.get("households"),
        "households_change": _minus(last.get("households"), households),
        "opening_occupied_dwellings": occupied,
        "horizon_occupied_dwellings": last.get("occupied_dwellings"),
        "additional_occupied_dwellings": additional,
        "additional_occupied_requirement": additional,
        "opening_total_stock_reconstructed": first.get("opening_total_stock"),
        "horizon_total_stock_if_requirements_met": last.get("total_stock_if_requirements_met"),
    }


def _construction(rows, years, history):
    """Construction a year, also per 1,000 residents, against construction in the past."""
    residents = [row.get("population") for row in rows]
    mean = fsum(residents) / len(residents) if None not in residents else None
    average = _ratio(rows[-1].get("cumulative_gross_new_construction"), years)
    intensity = _ratio(average * 1000, mean) if average is not None else None
    past_average = as_float(history.get("historical_mean_annual_completions"))
    past_intensity = as_float(history.get("historical_mean_intensity_per_1000"))
    past_status = history.get("historical_status") if past_average is not None else None
    return {
        "required_average_annual_construction": average,
        "mean_projected_population": mean,
        "required_average_annual_construction_per_1000_population": intensity,
        "required_intensity_denominator_basis": "mean_projected_closing_population",
        "historical_intensity_denominator_basis": "sum_published_population_exposure",
        "required_gross_construction_vs_historical_annual_ratio": _ratio(average, past_average),
        "required_intensity_vs_historical_ratio": _ratio(intensity, past_intensity),
        "required_minus_historical_average_annual_construction": _minus(average, past_average),
        "required_minus_historical_intensity_per_1000": _minus(intensity, past_intensity),
        "historical_comparison_status": past_status or "unavailable",
    }


def summary_to_year(rows, year, *, opening_year, history, is_preferred):
    """The summary of one scenario from its annual rows, which end in the year."""
    last = rows[-1]
    names = ("municipality_code", "scenario_id", "demographic_scenario")
    totals = ("gross_new_construction", "built_for_occupancy", "built_for_market_reserve")
    totals += ("reuse", "conversion_additions", "losses")
    return {
        **{name: last.get(name) for name in (*names, "assumption_profile", "stock_scenario")},
        "opening_year": opening_year,
        "horizon_year": year,
        "years_projected": year - opening_year,
        "status": last.get("status", CALCULATED),
        **_change(rows[0], last),
        **{f"cumulative_{name}": last.get(f"cumulative_{name}") for name in totals},
        **_construction(rows, year - opening_year, history),
        "is_preferred_demographic_scenario": is_preferred,
        "conditionality": last.get("conditionality"),
        **history,
    }


def _with_numbers(row):
    return {**row, **{name: as_float(row[name]) for name in NUMBERS if name in row}}


def _earlier(summary, rows, year):
    """The summary to an earlier year, or why the scenario has none."""
    ended = bool(rows) and as_int(rows[-1].get("year")) == year
    refused = [row for row in rows if row.get("status") != CALCULATED]
    if not ended or refused:
        same = ("municipality_code", "scenario_id", "demographic_scenario", "assumption_profile")
        why = refused[-1] if refused else {"status": "unavailable", "reason": "missing_year"}
        return {
            **{name: summary.get(name) for name in (*same, "stock_scenario", "opening_year")},
            "horizon_year": year,
            "status": why.get("status") or "unavailable",
            "reason": why.get("reason"),
        }
    return summary_to_year(
        [_with_numbers(row) for row in rows],
        year,
        opening_year=as_int(summary.get("opening_year")),
        history={name: value for name, value in summary.items() if name.startswith("historical_")},
        is_preferred=summary.get("is_preferred_demographic_scenario"),
    )


def summaries_to_year(annual, summaries, year):
    """Summaries of all scenarios of a finished run to a year before its last one."""
    by_scenario = {}
    for row in annual:
        if (as_int(row.get("year")) or year + 1) <= year:
            by_scenario.setdefault(row.get("scenario_id"), []).append(row)
    return [_earlier(row, by_scenario.get(row.get("scenario_id"), []), year) for row in summaries]


# Evidence


def _value(summary, column):
    if column == PERSONS_PER_HOUSEHOLD:
        people, households = summary.get("horizon_population"), summary.get("horizon_households")
        return _ratio(people, households)
    return summary.get(column)


def _series(summary, column):
    """Where the values of all years are."""
    return {
        "scenario_id": summary["scenario_id"],
        "field": column,
        "year": summary["horizon_year"],
        "first_year": summary["opening_year"] + 1,
        "last_year": summary["horizon_year"],
        "file": ANNUAL_FILE,
        "column": ANNUAL_COLUMNS.get(column, column),
        "row_key": summary["scenario_id"],
    }


def scenario_findings(summary, population_sources, sources):
    """One finding for each metric of a scenario; it holds for all years up to the summary."""
    name = summary["scenario_id"]
    if summary.get("status") != CALCULATED:
        return [
            {
                "id": finding_id(name, "UNAVAILABLE"),
                "kind": CALCULATED,
                "value": None,
                "status": "unavailable",
                "source_ids": sources,
                "reason": summary.get("reason"),
                **_series(summary, "scenario_status"),
            }
        ]
    same = ("demographic_scenario", "assumption_profile", "stock_scenario", "opening_year")
    findings = []
    for suffix, column, unit, definition in METRICS:
        value = _value(summary, column)
        if column == PERSONS_PER_HOUSEHOLD and value is None:
            continue
        finding = {
            "id": finding_id(name, suffix),
            "kind": CALCULATED,
            "value": value,
            "unit": unit,
            "status": "validated_with_limitations",
            "source_ids": population_sources if suffix == "POPULATION" else sources,
            **{field: summary.get(field) for field in same},
            **_series(summary, column),
            "definition": definition,
        }
        if column == PERSONS_PER_HOUSEHOLD:
            parts = ("POPULATION", "HOUSEHOLDS")
            finding["derived_from"] = [finding_id(name, part) for part in parts]
        findings.append(finding)
    return findings


def finding_in_year(finding, summaries):
    """The finding of a series with the value of an earlier year; others stay as they are."""
    summary = summaries.get(finding.get("scenario_id"))
    if summary is None or "first_year" not in finding:
        return finding
    usable = summary.get("status") == CALCULATED
    return {
        **finding,
        "year": summary["horizon_year"],
        "last_year": summary["horizon_year"],
        "value": _value(summary, finding["field"]) if usable else None,
        "status": finding["status"] if usable else "unavailable",
    }
