"""Values of the capacity summary, which has one row for each capacity scenario."""

from municipal_framework.evidence_policy import gate_row_value
from municipal_framework.run_values import as_float, is_true
from municipal_framework.status_rules import Consumption, Value

SUMMARY = "capacity_summary.csv"
# Values that can have a finding of their own, with the end of its identifier.
FINDINGS = {
    "capacity_evaluated_area_count": "EVALUATED-COUNT",
    "capacity_unavailable_area_count": "UNAVAILABLE-COUNT",
    "gross_theoretical_capacity_dwellings": "GROSS-THEORETICAL",
    "conditional_net_residential_area_m2": "CONDITIONAL-NET-AREA",
    "potential_additional_dwellings": "ADDITIONAL-DWELLINGS",
    "replacement_or_redevelopment_capacity_dwellings": "REPLACEMENT-POTENTIAL",
    "potential_resident_capacity": "RESIDENT-CAPACITY",
    "gross_new_stock_capacity_dwellings": "GROSS-NEW-STOCK",
    "conditional_gross_capacity_dwellings": "GROSS-NEW-STOCK",
    "signed_net_stock_change_dwellings": "SIGNED-NET-STOCK",
    "positive_additional_dwellings": "POSITIVE-ADDITIONAL",
    "unreplaced_stock_loss_dwellings": "UNREPLACED-LOSS",
    "existing_stock_affected_dwellings": "EXISTING-STOCK-AFFECTED",
    "removed_stock_dwellings": "REMOVED-STOCK",
    "additional_capacity_lower_bound": "ADDITIONAL-LOWER-BOUND",
    "additional_capacity_upper_bound": "ADDITIONAL-UPPER-BOUND",
    "replacement_capacity_lower_bound": "REPLACEMENT-LOWER-BOUND",
    "replacement_capacity_upper_bound": "REPLACEMENT-UPPER-BOUND",
    "signed_net_stock_change_lower_bound": "SIGNED-NET-LOWER-BOUND",
    "signed_net_stock_change_upper_bound": "SIGNED-NET-UPPER-BOUND",
    "unreplaced_stock_loss_lower_bound": "UNREPLACED-LOSS-LOWER-BOUND",
    "unreplaced_stock_loss_upper_bound": "UNREPLACED-LOSS-UPPER-BOUND",
    "existing_stock_affected_lower_bound": "EXISTING-STOCK-AFFECTED-LOWER-BOUND",
    "existing_stock_affected_upper_bound": "EXISTING-STOCK-AFFECTED-UPPER-BOUND",
    "removed_stock_lower_bound": "REMOVED-STOCK-LOWER-BOUND",
    "removed_stock_upper_bound": "REMOVED-STOCK-UPPER-BOUND",
    "resident_capacity_lower_bound": "RESIDENT-CAPACITY-LOWER-BOUND",
    "resident_capacity_upper_bound": "RESIDENT-CAPACITY-UPPER-BOUND",
    "modeled_opportunity_area_count": "MODELED-OPPORTUNITY-COUNT",
    "non_modelled_opportunity_count": "NON-MODELED-OPPORTUNITY-COUNT",
    "non_modelled_opportunity_gross_area_m2": "NON-MODELED-OPPORTUNITY-GROSS-AREA",
    "non_modelled_opportunity_unknown_geometry_count": (
        "NON-MODELED-OPPORTUNITY-UNKNOWN-GEOMETRY-COUNT"
    ),
    "existing_dwelling_data_complete": "EXISTING-DATA-COMPLETE",
    "existing_dwelling_count_lower_bound": "EXISTING-COUNT-LOWER-BOUND",
    "existing_dwelling_count_upper_bound": "EXISTING-COUNT-UPPER-BOUND",
    "existing_dwelling_missing_attribute_count": "EXISTING-MISSING-ATTRIBUTES",
    "existing_dwelling_missing_geometry_count": "EXISTING-MISSING-GEOMETRY",
    "area_specific_rule_verified_area_count": "AREA-SPECIFIC-RULE-VERIFIED",
    "area_specific_rule_not_supplied_area_count": "AREA-SPECIFIC-RULE-NOT-SUPPLIED",
    "area_specific_rule_conflict_area_count": "AREA-SPECIFIC-RULE-CONFLICT",
    "eligibility_coverage_status": "ELIGIBILITY-COVERAGE-STATUS",
    "stock_flow_accounting_status": "STOCK-FLOW-ACCOUNTING-STATUS",
}
BOUNDS = {name for name in FINDINGS if name.endswith(("_lower_bound", "_upper_bound"))}
TEXTS = {
    "eligibility_coverage_status",
    "stock_flow_accounting_status",
    "capacity_status",
    "capacity_scenario_version",
    "summary_scope",
    "status",
}


def scenario_id(row):
    return str(row.get("capacity_scenario_id") or "")


def finding_id(scenario, field):
    """The identifier of the finding about a value; None when it cannot have one."""
    if not scenario or field not in FINDINGS:
        return None
    return f"CAP-SUMMARY-{scenario.upper()}-{FINDINGS[field]}"


def _parsed(field, raw):
    if raw in (None, ""):
        return None
    if field in TEXTS:
        return raw
    return is_true(raw) if field == "existing_dwelling_data_complete" else as_float(raw)


def summary_value(policy, row, field):
    """One value of a scenario with its status; a usable bound always says that it is one."""
    scenario = scenario_id(row)
    gate = gate_row_value(
        policy,
        "spatial-capacity",
        row,
        _parsed(field, row.get(field)),
        original_id=finding_id(scenario, field),
        dataset=SUMMARY,
        field=field,
        row_key=f"scenario:{scenario}" if scenario else None,
    )
    if field in BOUNDS and gate["usable"]:
        return {**gate, "status": Value.BOUNDED, "consumption_status": Consumption.BOUNDED}
    return gate


def central_row(rows):
    """The row of the central scenario, or None and the reason why there is not exactly one."""
    central = [row for row in rows or [] if scenario_id(row) == "central"]
    if len(central) == 1:
        return central[0], None
    if central:
        return None, "ambiguous_multiple_central_capacity_scenarios"
    return None, "missing_central_capacity_scenario"
