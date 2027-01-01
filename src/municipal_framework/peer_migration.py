"""Three-year migration rates of a municipality and of the similar municipalities.

The rates come from the validated housing run. A municipality with a missing, rejected or
territorially incomparable observation is left out, never counted as zero.
"""

from __future__ import annotations

from collections import defaultdict
from statistics import median

from municipal_framework.publication_common import _year_from_value
from municipal_framework.publication_values import number
from municipal_framework.status_rules import Metric, Value

EXPORT = "data/peer-migration-comparison.csv"
EXPORT_COLUMNS = (
    "period_start", "period_end", "cohort", "cohort_rule",
    "fixed_cohort_municipalities", "included_municipalities", "excluded_municipalities",
    "focus_municipality_code", "focus_municipality_name", "metric",
    "focus_value", "peer_median", "unit", "status", "source_reference",
)
PERIOD_YEARS = 3
FLOWS = ("immigration", "emigration", "net_migration")
RATES = tuple(f"{flow}_per_1000" for flow in FLOWS)
ACCEPTED = {
    Metric.VERIFIED, Value.LIMITED, Value.DERIVED, Value.DERIVED_WITH_LIMITATIONS,
    Value.OBSERVED, Value.VALIDATED,
}
BREAKS = ("territorial_break", "census_break")


def _text(row, *fields):
    return next((str(row[field]).strip() for field in fields if row.get(field)), "")


def _is_comparable(row):
    """Whether the row is accepted and has no break of territory or census."""
    if _text(row, "status").casefold() not in ACCEPTED:
        return False
    for field in ("migration_status", "population_status"):
        status = _text(row, field).casefold()
        if status and status not in ACCEPTED:
            return False
    reason = _text(row, "reason").casefold()
    return not any(
        _text(row, name).casefold() in {"true", "1", "yes", "y"} or name in reason
        for name in BREAKS
    )


def _observation(row):
    """Numbers of one municipality and year, or ``None`` when they cannot be compared."""
    if not isinstance(row, dict) or not _is_comparable(row):
        return None
    values = {
        field: number(row.get(field), decimal_comma=True)
        for field in (*FLOWS, "population_midyear")
    }
    if None in values.values() or values["population_midyear"] <= 0:
        return None
    if values["immigration"] < 0 or values["emigration"] < 0:
        return None
    return values | {"natural_change": number(row.get("natural_change"), decimal_comma=True)}


def _by_municipality(rows):
    """``{code: {year: row}}`` of the annual panel."""
    panel = defaultdict(dict)
    for row in rows or []:
        if isinstance(row, dict):
            code, year = _text(row, "municipality_code", "code"), _year_from_value(row.get("year"))
            if code and year is not None:
                panel[code][year] = row
    return panel


def _latest_period(observations):
    """The latest consecutive years in which the municipality has every observation."""
    for last in sorted(observations, reverse=True):
        years = list(range(last - PERIOD_YEARS + 1, last + 1))
        if all(year in observations for year in years):
            return years
    return None


def _totals(rows, years):
    """Sums over the period, or ``None`` when an observation is missing."""
    observations = [_observation(rows.get(year)) for year in years]
    if None in observations:
        return None
    totals = {
        f"{flow}_total": sum(item[flow] for item in observations) for flow in FLOWS
    }
    natural = [item["natural_change"] for item in observations]
    return totals | {
        "population_midyear_sum": sum(item["population_midyear"] for item in observations),
        "natural_change_total": None if None in natural else sum(natural),
    }


def _rates(totals):
    population = totals["population_midyear_sum"]
    return {
        rate: totals[f"{flow}_total"] / population * 1000.0
        for rate, flow in zip(RATES, FLOWS, strict=True)
    }


def _cohort_rule(selection, options):
    if selection.get("mode") == "explicit":
        return "explicit_list"
    if options.get("peer_min") is not None or selection.get("band_source") == "user":
        return "user_supplied_population_band"
    if selection.get("population_band") and options.get("mode") == "auto":
        return "adaptive_population_band"
    return "fixed_cohort_from_validated_housing_run"


def migration_rates(annual_rows, membership_rows, focus_code, *, selection=None, options=None):
    """Rates per 1,000 mid-year residents and their median in the fixed peer cohort."""
    focus_code, selection = str(focus_code or "").strip(), selection or {}
    panel = _by_municipality(annual_rows)
    if not panel:
        return {"available": False, "reason": "annual_construction_unavailable"}
    focus_rows = panel.get(focus_code, {})
    years = _latest_period({year for year, row in focus_rows.items() if _observation(row)})
    if years is None:
        return {"available": False, "reason": "fewer_than_three_complete_focus_years"}
    cohort = "explicit" if selection.get("mode") == "explicit" else "fixed"
    peers = {
        _text(row, "municipality_code", "code")
        for row in membership_rows or []
        if isinstance(row, dict) and _text(row, "cohort").casefold() == cohort
    } - {"", focus_code}
    included = [
        _rates(totals) for code in peers if (totals := _totals(panel.get(code, {}), years))
    ]
    if not included:
        return {"available": False, "reason": "no_comparable_peer_municipalities"}
    focus_totals = _totals(focus_rows, years)
    return {
        "available": True,
        "period_start": years[0],
        "period_end": years[-1],
        "years": years,
        "cohort": cohort,
        "cohort_rule": _cohort_rule(selection, options or {}),
        "population_band": selection.get("population_band") or [],
        "fixed_cohort_municipalities": len(peers),
        "included_municipalities": len(included),
        "excluded_municipalities": len(peers) - len(included),
        "focus_municipality_code": focus_code,
        "focus_municipality_name": "",
        "focus_rates": _rates(focus_totals),
        "focus_totals": focus_totals,
        "peer_median_rates": {rate: median(item[rate] for item in included) for rate in RATES},
        "source_reference": (
            "upstream:housing:annual_construction.csv+peer_membership.csv:"
            f"{cohort}:{years[0]}-{years[-1]}"
        ),
    }


def _comparison(context):
    if "housing" not in context.domains:
        return {"available": False, "reason": "housing_domain_not_selected"}
    annual_rows = context.historical_rows("housing", "annual_construction.csv")
    membership_rows = context.upstream_rows("housing", "peer_membership.csv")
    if not annual_rows or not membership_rows:
        return {"available": False, "reason": "housing_peer_inputs_unavailable"}
    validation = context.upstream_object("housing", "validation.json") or {}
    parameters = context.upstream_object("housing", "parameters.json") or {}
    result = migration_rates(
        annual_rows, membership_rows, context.code,
        selection=validation.get("peer_selection"), options=parameters.get("peer_option"),
    )
    return result | {"focus_municipality_name": context.town} if result["available"] else result


def peer_migration_comparison(context):
    if getattr(context, "_peer_migration_comparison", None) is None:
        context._peer_migration_comparison = _comparison(context)
    return context._peer_migration_comparison


def export_rows(comparison):
    """Rows of the public CSV file: rates with the median, then totals of the municipality."""
    if not comparison or not comparison.get("available"):
        return []
    base = {
        **{key: comparison[key] for key in EXPORT_COLUMNS[:9]},
        "status": "derived_from_validated_observations",
        "source_reference": comparison["source_reference"],
    }
    rows = [
        {
            **base,
            "metric": rate,
            "focus_value": round(comparison["focus_rates"][rate], 6),
            "peer_median": round(comparison["peer_median_rates"][rate], 6),
            "unit": "osob na 1 000 obyvatel a rok",
        }
        for rate in RATES
    ]
    totals = comparison["focus_totals"]
    for metric in (
        *(f"{flow}_total" for flow in FLOWS), "natural_change_total", "population_midyear_sum"
    ):
        if totals.get(metric) is not None:
            rows.append({
                **base, "metric": metric, "focus_value": round(totals[metric], 6),
                "peer_median": "", "unit": "osob",
            })
    return rows
