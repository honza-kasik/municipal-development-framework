"""Capacity next to a demographic scenario: its own values and what is left of the demand."""

from municipal_framework.domains import capacity_comparison, capacity_values
from municipal_framework.evidence_policy import has_usable_status
from municipal_framework.run_values import as_int

PREFIX = "spatial_capacity_"
CONDITIONALITY = (
    "conditional_planning_capacity_and_housing_demand_remaining_slice_not_market_demand_or_"
    "satisfied_demand"
)
# Columns and the values of the central capacity scenario; they do not depend on the demand.
SUMMARY_COLUMNS = {
    "conditional_gross_dwellings": "conditional_gross_capacity_dwellings",
    "gross_new_stock_dwellings": "gross_new_stock_capacity_dwellings",
    "additional_exact_dwellings": "potential_additional_dwellings",
    "additional_lower_bound": "additional_capacity_lower_bound",
    "additional_upper_bound": "additional_capacity_upper_bound",
    "replacement_lower_bound": "replacement_capacity_lower_bound",
    "replacement_upper_bound": "replacement_capacity_upper_bound",
    "signed_net_lower_bound": "signed_net_stock_change_lower_bound",
    "signed_net_upper_bound": "signed_net_stock_change_upper_bound",
    "existing_stock_data_complete": "existing_dwelling_data_complete",
    "stock_flow_accounting_status": "stock_flow_accounting_status",
}
COMPARISON_COLUMNS = {
    "remaining_overlap_years": "remaining_overlap_years",
    "remaining_gross_new_construction_requirement": "remaining_gross_new_construction_requirement",
    "remaining_additional_occupied_requirement": "remaining_additional_occupied_requirement",
    "conditional_deliverable_gross_dwellings": (
        "conditional_deliverable_gross_dwellings_within_remaining_overlap"
    ),
    "gross_minus_remaining_gross_requirement_dwellings": (
        "gross_capacity_minus_gross_new_construction_requirement_dwellings"
    ),
}


def _columns(names, gates):
    """The value and its evidence in two columns; both are empty for a missing value."""
    columns = {}
    for column, field in names.items():
        gate = gates.get(field) or {}
        columns[PREFIX + column] = gate.get("value")
        columns[f"{PREFIX}{column}_evidence_id"] = gate.get("evidence_id")
    return columns


def _no_match(context, rows, scenario):
    """Why no row compares the capacity with the baseline demand of the scenario."""
    variant = {
        "demographic_scenario": str(scenario),
        "assumption_profile": context["profile"],
        "stock_scenario": context["stock_scenario"],
    }
    unknown = "no_matching_baseline_comparison"
    for row in rows:
        # The scenario must be named, the assumptions only must not differ.
        stated = {name: str(row.get(name) or "") for name in variant}
        assumed = {name: stated[name] or variant[name] for name in variant}
        if stated["demographic_scenario"] and assumed == variant:
            return capacity_comparison.refusal(context, row, scenario) or unknown
    last = as_int(rows[0].get("demand_horizon_year")) if rows else None
    later = last is not None and last > context["effective_horizon"]
    return capacity_comparison.BEYOND_TARGET_YEAR if later else unknown


def _comparison(policy, context, rows, scenario):
    """The status of the comparison for one demographic scenario, and its values."""
    wanted = f"{scenario}|{context['profile']}|{context['stock_scenario']}"
    matching = [row for row in rows if str(row.get("demand_scenario_id") or "") == wanted]
    if not matching:
        return f"unavailable_{_no_match(context, rows, scenario)}", {}
    if len(matching) > 1:
        return "unavailable_ambiguous_multiple_matching_comparison_rows", {}
    gated = capacity_comparison.gated_row(policy, context, matching[0], scenario)
    if not gated["usable"]:
        return f"unavailable_comparison_{gated['reason']}", {}
    return capacity_comparison.CONDITIONAL, gated["fields"]


def scenario_columns(policy, candidate, data, horizon, selected):
    """A function that returns the columns of capacity for a demographic scenario."""
    central, problem = capacity_values.central_row(data.get("summary_rows"))
    context = capacity_comparison.comparison_context(selected, candidate, horizon)
    obstacle = capacity_comparison.obstacle(context, central, problem)
    if central and not has_usable_status(central):
        obstacle = "capacity_summary_rejected_or_unavailable"
    gates = {
        field: capacity_values.summary_value(policy, central, field)
        for field in (SUMMARY_COLUMNS.values() if central else ())
    }
    fixed = {
        f"{PREFIX}planning_as_of": candidate.get("planning_as_of"),
        f"{PREFIX}scenario_version": candidate.get("scenario_version"),
        **_columns(SUMMARY_COLUMNS, gates),
        f"{PREFIX}conditionality": CONDITIONALITY,
    }
    # Whether the data are complete is a fact about the run, not a value with evidence.
    del fixed[f"{PREFIX}existing_stock_data_complete_evidence_id"]
    rows = [
        row
        for row in data.get("comparison_rows") or []
        if capacity_values.scenario_id(row) == "central"
    ]

    def columns(scenario):
        status, compared = f"unavailable_{obstacle}", {}
        if obstacle is None:
            status, compared = _comparison(policy, context, rows, scenario)
        return {
            **fixed,
            f"{PREFIX}demand_comparison_status": status,
            **_columns(COMPARISON_COLUMNS, compared),
        }

    return columns
