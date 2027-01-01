"""Whether the comparison of capacity with housing demand fits the selected demand run.

The capacity run calculates the comparison for one demand run.  It can be used only with that
run, up to its target year and for its baseline assumptions.
"""

from municipal_framework.domains import spatial_runs
from municipal_framework.evidence_policy import gate_value, has_usable_status
from municipal_framework.run_candidates import same_inventory
from municipal_framework.run_values import as_float, as_int, is_true
from municipal_framework.status_rules import Consumption, RunState, Value

COMPARISON = "capacity_demand_comparison.csv"
CONDITIONAL = "conditional_demand_comparison"
BEYOND_TARGET_YEAR = "upstream_demand_horizon_beyond_effective_horizon"
FIELDS = (
    "remaining_overlap_years",
    "remaining_gross_new_construction_requirement",
    "remaining_additional_occupied_requirement",
    "conditional_deliverable_gross_dwellings_within_remaining_overlap",
    "gross_capacity_minus_gross_new_construction_requirement_dwellings",
)
VALIDATED = {
    RunState.COMPLETE,
    RunState.COMPLETE_WITH_LIMITATIONS,
    Value.VALIDATED,
    Value.VALIDATED_WITH_LIMITATIONS,
}


def _different_run(candidate, demand):
    """Why the selected demand run is not the one that the capacity was compared with."""
    if not demand:
        return "housing_demand_not_selected"
    state = demand.get("validation_status") or demand.get("state")
    if state and str(state) not in VALIDATED:
        return "selected_housing_demand_not_validated"
    parameters, result_dir = candidate.get("parameters") or {}, candidate.get("result_dir")
    recorded = spatial_runs.recorded_inputs(parameters, result_dir).get("housing-demand")
    if not recorded:
        return "capacity_housing_demand_dependency_not_recorded"
    if recorded != (demand.get("fingerprint") or demand.get("analytical_fingerprint")):
        return "capacity_housing_demand_identity_mismatch"
    inventory = spatial_runs.recorded_inventories(candidate).get("housing-demand")
    if inventory and not same_inventory(inventory, demand):
        return "capacity_housing_demand_analytical_inventory_mismatch"
    return None


def _different_period(candidate, opening, last, horizon):
    if opening is None or last is None:
        return "selected_housing_demand_scope_missing"
    metadata = (candidate.get("upstream_dependency_metadata") or {}).get("housing-demand") or {}
    recorded = metadata.get("domain_scope") or {}
    if as_int(recorded.get("opening_year")) not in (None, opening):
        return "capacity_housing_demand_opening_year_mismatch"
    if as_int(recorded.get("horizon_year")) not in (None, last):
        return "capacity_housing_demand_horizon_mismatch"
    if horizon is None:
        return "effective_horizon_unavailable"
    if horizon > last:
        return "effective_horizon_exceeds_selected_housing_demand_horizon"
    return None


def comparison_context(selected, candidate, horizon):
    """What the rows of the comparison must agree with, or the reason why none can be used."""
    demand, period, variant = selected.get("housing-demand"), {}, {}
    reason = _different_run(candidate, demand)
    if reason is None:
        parameters = demand.get("parameters") or {}
        for key in ("opening_year", "horizon_year"):
            value = demand.get(key)
            period[key] = as_int(parameters.get(key) if value is None else value)
        for key in ("profile", "stock_scenario"):
            variant[key] = str(parameters.get(f"baseline_{key}") or "reference")
        reason = _different_period(candidate, *period.values(), horizon)
    return {
        "available": reason is None,
        "reason": reason,
        "effective_horizon": horizon,
        "opening_year": period.get("opening_year"),
        "horizon_year": period.get("horizon_year"),
        "profile": variant.get("profile"),
        "stock_scenario": variant.get("stock_scenario"),
    }


def obstacle(context, central, problem):
    """Why no row can be used: the central scenario or the demand run does not allow it."""
    if central is None:
        return problem
    if not has_usable_status(central):
        return "central_capacity_summary_not_usable"
    return context["reason"]


def demographic_scenario(row):
    named = str(row.get("demographic_scenario") or "")
    return named or str(row.get("demand_scenario_id") or "").split("|")[0]


def _different_demand(context, row, scenario):
    """Why the row describes another demand than the selected run and target year."""
    last, opening = as_int(row.get("demand_horizon_year")), as_int(row.get("demand_opening_year"))
    if last is None:
        return "missing_demand_horizon_year"
    if last > context["effective_horizon"]:
        return BEYOND_TARGET_YEAR
    if last != context["effective_horizon"]:
        return "demand_horizon_mismatch"
    if opening is None:
        return "missing_demand_opening_year"
    if opening != context["opening_year"]:
        return "demand_opening_year_mismatch"
    demand_id = str(row.get("demand_scenario_id") or "").strip()
    if not demand_id:
        return "missing_demand_scenario_id"
    scenario = scenario or demographic_scenario(row)
    if not scenario:
        return "missing_demand_demographic_scenario"
    expected = {
        "demographic_scenario": str(scenario),
        "assumption_profile": context["profile"],
        "stock_scenario": context["stock_scenario"],
    }
    if demand_id != "|".join(expected.values()):
        return "demand_scenario_id_mismatch"
    for column, value in expected.items():
        if row.get(column) not in (None, "") and str(row[column]) != value:
            return f"{column}_mismatch"
    return None


def _different_units(row):
    compatible, demand, capacity = (
        row.get(column) for column in ("units_compatible", "demand_units", "capacity_units")
    )
    if all(value in (None, "") for value in (compatible, demand, capacity)):
        return "missing_comparison_units_contract"
    if compatible not in (None, "") and not is_true(compatible):
        return "comparison_units_incompatible"
    if demand not in (None, "") and str(demand).strip() != "dwellings":
        return "comparison_demand_units_incompatible"
    if capacity not in (None, "") and "dwell" not in str(capacity).casefold():
        return "comparison_capacity_units_incompatible"
    return None


def _wrong_overlap(row, opening, last):
    """Why the years that capacity and demand have in common cannot be right."""
    overlap = as_float(row.get("remaining_overlap_years"))
    if overlap is None or overlap <= 0:
        return "invalid_remaining_overlap_years"
    if row.get("demand_accounting_years_projected") not in (None, ""):
        projected = as_float(row["demand_accounting_years_projected"])
        if projected is None or projected <= 0:
            return "invalid_demand_accounting_years_projected"
        if overlap > projected + 1e-6:
            return "remaining_overlap_exceeds_projected_years"
    if last > opening and overlap > (last - opening) + 1e-6:
        return "remaining_overlap_exceeds_horizon_span"
    years = []
    for field in ("remaining_overlap_start_year", "remaining_overlap_end_year"):
        if row.get(field) in (None, ""):
            continue
        year = as_int(row[field])
        if year is None:
            return f"invalid_{field}"
        if year < opening + 1:
            return f"{field}_before_first_demand_year"
        if year > last:
            return f"{field}_after_horizon"
        years.append(year)
    return "remaining_overlap_start_after_end" if years != sorted(years) else None


def refusal(context, row, scenario=None):
    """Why the row cannot be used for the demographic scenario; None when it can."""
    if not context["available"]:
        return context["reason"]
    if reason := _different_demand(context, row, scenario):
        return reason
    status = str(row.get("comparison_status") or "").strip()
    if status != CONDITIONAL:
        return f"comparison_status_not_conditional:{status}" if status else (
            "missing_comparison_status"
        )
    if reason := _different_units(row):
        return reason
    annual = str(row.get("annual_slice_status") or "").strip()
    if not annual:
        return "missing_annual_slice_status"
    if not annual.casefold().startswith("validated_annual"):
        return "annual_slice_status_not_validated"
    return _wrong_overlap(row, context["opening_year"], context["effective_horizon"])


def row_key(row):
    return f"scenario:{row.get('capacity_scenario_id')}|demand:{row.get('demand_scenario_id')}"


def rows_by_key(rows):
    """Rows that name both scenarios, by the key that the findings use."""
    mapping = {}
    for row in rows:
        if row.get("capacity_scenario_id") and row.get("demand_scenario_id"):
            mapping.setdefault(row_key(row), row)
    return mapping


def gated_row(policy, context, row, scenario=None):
    """The values of one row; either all of them can be used, or none and the reason is given."""
    reason, fields = refusal(context, row, scenario), {}
    for field in FIELDS if reason is None else ():
        gate = gate_value(
            policy,
            "spatial-capacity",
            as_float(row.get(field)),
            raw_status=Value.CONDITIONAL,
            default_consumption=Consumption.CONDITIONAL,
            default_status=CONDITIONAL,
            dataset=COMPARISON,
            field=field,
            row_key=row_key(row),
        )
        if not gate["usable"]:
            reason = f"comparison_metric_not_usable:{field}:{gate['consumption_status']}"
            break
        fields[field] = gate
    return {"usable": reason is None, "reason": reason, "fields": fields}


def _is_comparison(finding):
    return (
        finding.get("dataset") == COMPARISON
        or str(finding.get("kind") or "").casefold() == "capacity_demand_comparison"
        or str(finding.get("id") or "").startswith("DEMAND-COMPARISON-")
    )


def _explained(reason):
    """The status and the explanation of a comparison that cannot be used."""
    if reason == BEYOND_TARGET_YEAR:
        return (
            "excluded_upstream_beyond_effective_horizon",
            "Upstream capacity-demand comparison refers to a demand horizon beyond the effective "
            "composition horizon; retained only as labelled upstream source scope diagnostic and "
            "not usable in composition evidence.",
        )
    if reason == "housing_demand_not_selected":
        return (
            "withheld_capacity_comparison_housing_demand_not_selected",
            "Capacity-demand comparison requires a selected validated housing-demand dependency; "
            "no housing-demand run is selected.",
        )
    return (
        "withheld_capacity_comparison_not_consumable",
        "Capacity-demand comparison row does not match the selected housing-demand dependency "
        "identity, scenario, opening year, effective horizon, units or overlap semantics: "
        f"{reason}",
    )


def exclusion(candidate, selected, horizon):
    """A function that says why a finding about the comparison cannot be used."""
    context = comparison_context(selected, candidate, horizon)
    rows = rows_by_key(candidate.get("capacity_demand_comparison_rows") or [])

    def excluded(finding):
        if not _is_comparison(finding):
            return None
        row = rows.get(str(finding.get("row_key")))
        if row is None:
            return (
                "withheld_capacity_comparison_row_unavailable",
                "Capacity-demand comparison finding lacks a verified comparison CSV row identity; "
                "retained as labelled upstream scope diagnostic and not usable in composition "
                "evidence.",
            )
        reason = refusal(context, row, demographic_scenario(row))
        return _explained(reason) if reason else None

    return excluded
