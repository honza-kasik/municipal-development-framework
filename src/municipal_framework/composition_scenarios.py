"""Puts the results of the domains for one demographic scenario side by side.

The domains share only the identity of the scenario.  Their values stay separate and conditional.
"""

from municipal_framework.composition_sources import in_order
from municipal_framework.domains import DOMAINS
from municipal_framework.domains.fiscal import BASELINE

CONDITIONALITY = (
    "conditional_scenario_linkage_not_causality_not_net_fiscal_benefit_not_market_demand"
)
BOUNDARY = (
    "Demographic, fiscal and housing-demand results share a scenario identity but remain "
    "separate conditional outputs; additional RUD revenue is not net municipal fiscal "
    "benefit and housing requirements are not market demand or legally available capacity."
)
CAPACITY_BOUNDARY = (
    " Spatial capacity is conditional planning capacity distinct from gross new-build, "
    "exact additional/replacement/signed-net values and conditional bounds; resident "
    "capacity is not a demographic forecast or fiscal revenue basis."
)

# Columns of the exported table, in this order.
LINKAGE_FIELDS = (
    "scenario",
    "opening_year",
    "horizon_year",
    "demography_opening_population",
    "demography_horizon_population",
    "fiscal_population_input",
    "fiscal_tax_base_year",
    "fiscal_cumulative_demographic_effect_czk",
    "fiscal_cumulative_effect_lower_czk",
    "fiscal_cumulative_effect_upper_czk",
    "fiscal_summary_status",
    "housing_demand_baseline_scenario_id",
    "housing_demand_horizon_population",
    "housing_demand_horizon_households",
    "housing_demand_horizon_occupied_dwellings",
    "housing_demand_additional_occupied_requirement",
    "housing_demand_cumulative_gross_new_construction",
    "housing_demand_required_average_annual_construction",
    "housing_demand_required_average_annual_construction_per_1000_population",
    "housing_demand_historical_mean_annual_completions",
    "housing_demand_historical_mean_intensity_per_1000",
    "housing_demand_summary_status",
    "housing_demand_finding_id",
    "spatial_capacity_planning_as_of",
    "spatial_capacity_scenario_version",
    "spatial_capacity_conditional_gross_dwellings",
    "spatial_capacity_conditional_gross_dwellings_evidence_id",
    "spatial_capacity_gross_new_stock_dwellings",
    "spatial_capacity_gross_new_stock_dwellings_evidence_id",
    "spatial_capacity_additional_exact_dwellings",
    "spatial_capacity_additional_exact_dwellings_evidence_id",
    "spatial_capacity_additional_lower_bound",
    "spatial_capacity_additional_lower_bound_evidence_id",
    "spatial_capacity_additional_upper_bound",
    "spatial_capacity_additional_upper_bound_evidence_id",
    "spatial_capacity_replacement_lower_bound",
    "spatial_capacity_replacement_lower_bound_evidence_id",
    "spatial_capacity_replacement_upper_bound",
    "spatial_capacity_replacement_upper_bound_evidence_id",
    "spatial_capacity_signed_net_lower_bound",
    "spatial_capacity_signed_net_lower_bound_evidence_id",
    "spatial_capacity_signed_net_upper_bound",
    "spatial_capacity_signed_net_upper_bound_evidence_id",
    "spatial_capacity_existing_stock_data_complete",
    "spatial_capacity_stock_flow_accounting_status",
    "spatial_capacity_stock_flow_accounting_status_evidence_id",
    "spatial_capacity_demand_comparison_status",
    "spatial_capacity_remaining_overlap_years",
    "spatial_capacity_remaining_overlap_years_evidence_id",
    "spatial_capacity_remaining_gross_new_construction_requirement",
    "spatial_capacity_remaining_gross_new_construction_requirement_evidence_id",
    "spatial_capacity_remaining_additional_occupied_requirement",
    "spatial_capacity_remaining_additional_occupied_requirement_evidence_id",
    "spatial_capacity_conditional_deliverable_gross_dwellings",
    "spatial_capacity_conditional_deliverable_gross_dwellings_evidence_id",
    "spatial_capacity_gross_minus_remaining_gross_requirement_dwellings",
    "spatial_capacity_gross_minus_remaining_gross_requirement_dwellings_evidence_id",
    "spatial_capacity_conditionality",
    "conditionality",
    "interpretation_boundary",
)


def link_scenarios(selected, data, policy, horizon):
    """One row for each demographic scenario with the values of every domain that has them."""
    demography = data.get("demography") or {}
    opening = demography.get("opening_year")
    projected = "demography" in selected and demography.get("projection_available", True)
    if not projected or horizon is None or opening is None:
        return []
    columns = [
        DOMAINS[kind].scenario_columns(
            policy, selected[kind], data.get(kind) or {}, horizon, selected
        )
        for kind in in_order(selected)
    ]
    fiscal = set((data.get("fiscal") or {}).get("scenarios") or []) - {BASELINE}
    common = {
        "opening_year": opening,
        "horizon_year": horizon,
        "conditionality": CONDITIONALITY,
        "interpretation_boundary": BOUNDARY
        + (CAPACITY_BOUNDARY if "spatial-capacity" in selected else ""),
    }
    rows = []
    for scenario in sorted(fiscal.union(demography.get("scenarios") or [])):
        row = {"scenario": scenario, **common}
        for of_scenario in columns:
            row |= of_scenario(scenario)
        rows.append(row)
    return rows
