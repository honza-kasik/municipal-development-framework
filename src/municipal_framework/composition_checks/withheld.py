"""Which details of a check cannot be stated when the composition as a whole failed."""

# Values that become empty, by check. The other listed checks only lose their standing.
WITHHELD = {
    "spatial_capacity_stock_flow_and_bounds": (
        "coverage_non_modelled_count",
        "summary_non_modelled_count",
    ),
    "spatial_plan_geometry_and_regulatory_coverage": (
        "planning_effective_plan_area_count",
        "planning_document_counts",
        "planning_constraint_layers",
        "capacity_geometry_status",
        "capacity_evaluated_area_count",
        "capacity_unavailable_area_count",
        "non_modelled_opportunity_count",
        "non_modelled_opportunity_gross_area_m2",
        "area_specific_rule_verified_area_count",
        "area_specific_rule_not_supplied_area_count",
        "area_specific_rule_conflict_area_count",
    ),
    "spatial_source_dates_plan_effective_date_and_adapter_identity": (
        "planning_summary_effective_plan_area_count",
        "capacity_reference_cutoff_date",
    ),
    "spatial_capacity_demand_scenario_horizon_compatibility": (),
    "spatial_geospatial_artifacts_and_usability_metadata": (),
}
# What stays known about a capacity scenario.
SCENARIO_STATES = frozenset(
    {
        "capacity_status",
        "row_status",
        "row_usable",
        "exact_value_withheld_bounded",
        "stock_flow_accounting_status",
    }
)


def _emptied(value):
    return dict.fromkeys(value) if isinstance(value, dict) else None


def withhold_details(check):
    """Leave only what explains the failure."""
    detail = check["detail"]
    if check["check_id"] not in WITHHELD:
        return
    for name in WITHHELD[check["check_id"]]:
        if name in detail:
            detail[name] = _emptied(detail[name])
    for scenario in (detail.get("scenarios") or {}).values():
        if isinstance(scenario, dict):
            scenario.update(dict.fromkeys(scenario.keys() - SCENARIO_STATES))
    detail["diagnostic_only"] = True
