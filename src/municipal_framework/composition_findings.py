"""Findings that no single domain can make: agreement, linked scenarios and their limits."""

import re

from municipal_framework.composition_evidence import usage_scope
from municipal_framework.domains.spatial_runs import SPATIAL_DOMAINS
from municipal_framework.status_rules import Consumption, Value, is_usable

DOMAIN = "cross-domain"
# Checks whose result is also a finding.
REPORTED_CHECKS = {
    "municipality_identity",
    "population_demography_housing_same_date",
    "population_finance_exposure_same_reference_date",
    "population_fiscal_demography_scenarios",
    "population_housing_demand_demography_scenarios",
    "population_fiscal_housing_demand_scenario_inputs",
    "scenario_horizons",
    "scenario_population_baseline",
    "dependency_identity_compatibility",
    "spatial_dependency_identity_compatibility",
    "spatial_source_dates_plan_effective_date_and_adapter_identity",
    "spatial_capacity_stock_flow_and_bounds",
    "spatial_plan_geometry_and_regulatory_coverage",
    "spatial_capacity_demand_scenario_horizon_compatibility",
    "spatial_geospatial_artifacts_and_usability_metadata",
}
# The status and the consumption status of a check that is not simply in agreement.
CHECK_STATUSES = {
    "unavailable": (Value.UNAVAILABLE, Consumption.UNAVAILABLE),
    "limited": (Value.VALIDATED_WITH_LIMITATIONS, Consumption.LIMITED),
    "legitimate_methodological_difference": (Value.VALIDATED_WITH_LIMITATIONS, Consumption.LIMITED),
}
LINKED_FIELDS = {
    "demography_opening_population",
    "demography_horizon_population",
    "fiscal_population_input",
    "fiscal_cumulative_demographic_effect_czk",
    "fiscal_summary_status",
    "housing_demand_horizon_population",
    "housing_demand_additional_occupied_requirement",
    "housing_demand_cumulative_gross_new_construction",
    "housing_demand_summary_status",
}
# What the results do not mean: the domains it concerns, the identifier and the statement.
BOUNDARIES = (
    (
        ("fiscal", "rud"),
        "RUD-REVENUE-NOT-NET-FISCAL-BENEFIT",
        "additional_rud_revenue_is_not_net_municipal_fiscal_benefit",
    ),
    (
        ("housing-demand", "housing"),
        "HOUSING-CONDITIONAL-NOT-MARKET-DEMAND",
        "conditional_housing_requirements_are_not_market_demand_or_legal_capacity",
    ),
    (
        ("demography",),
        "DEMOGRAPHY-AGE-COMPOSITION-CONDITIONAL",
        "age_composition_groups_are_conditional_scenario_residents_not_observed_future_structure",
    ),
    (
        ("demography",),
        "DEMOGRAPHY-SCHOOL-AGE-NOT-PUPILS",
        "school_age_residents_are_not_pupils_and_age_structure_is_not_service_demand",
    ),
    (
        ("demography",),
        "DEMOGRAPHY-OVERLAPPING-GROUPS-NOT-ADDITIVE",
        "overlapping_age_groups_are_not_additive_totals",
    ),
    (
        ("spatial",),
        "SPATIAL-REGISTERED-CATEGORY-NOT-LAND-USE",
        "registered_cadastral_land_category_is_not_physical_land_cover_or_actual_land_use",
    ),
    (
        ("spatial",),
        "SPATIAL-OCCUPATION-NOT-AVAILABLE-LAND",
        "mapped_building_occupation_is_not_available_development_land",
    ),
    (
        ("spatial",),
        "SPATIAL-REGISTERED-DWELLINGS-NOT-OCCUPIED-OR-POPULATION",
        "registered_vfr_dwellings_are_not_occupied_dwellings_or_population",
    ),
    (
        ("spatial-planning",),
        "SPATIAL-PLANNING-EFFECTIVE-PLAN-ONLY",
        "only_effective_validated_plan_areas_are_capacity_eligible_not_draft_or_superseded",
    ),
    (
        ("spatial-planning",),
        "SPATIAL-PLANNING-VERIFIED-CONSTRAINTS-NOT-PROHIBITIONS-OR-ASSUMPTIONS",
        "verified_constraint_overlays_are_not_standalone_legal_prohibitions_or_analytical_"
        "assumption_deductions",
    ),
    (
        ("spatial-capacity",),
        "SPATIAL-CAPACITY-CONDITIONAL-STOCK-FLOW-AND-BOUNDS",
        "spatial_capacity_gross_new_build_additional_replacement_signed_net_exact_and_bounds_"
        "remain_distinct_and_conditional",
    ),
    (
        ("spatial-capacity",),
        "SPATIAL-CAPACITY-NOT-THEORETICAL-DELIVERY",
        "theoretical_or_conditional_capacity_is_not_guaranteed_delivery_or_construction_readiness",
    ),
    (
        ("spatial-capacity",),
        "SPATIAL-CAPACITY-REQUIREMENTS-NOT-MARKET-DEMAND",
        "housing_demand_requirements_are_not_market_demand_or_satisfied_demand",
    ),
    (
        ("spatial-capacity",),
        "SPATIAL-CAPACITY-RESIDENTS-NOT-FISCAL-OR-DEMOGRAPHIC-FORECAST",
        "potential_resident_capacity_is_not_a_demographic_forecast_or_direct_fiscal_revenue_basis",
    ),
)


def _finding(
    name, kind, unit, source_ids, status=Value.VALIDATED, consumption=Consumption.VALIDATED, **facts
):
    return {
        "id": f"{DOMAIN}:XD-{name}",
        "original_id": f"XD-{name}",
        "domain": DOMAIN,
        "kind": kind,
        "status": status,
        "consumption_status": consumption,
        "usable": is_usable(consumption),
        "value": None,
        "unit": unit,
        "source_ids": source_ids,
        **facts,
    }


def _name(text):
    return re.sub(r"[^A-Za-z0-9]+", "-", text)


def _of_check(check, source_ids):
    status, consumption = CHECK_STATUSES.get(
        check["status"], (Value.VALIDATED, Consumption.VALIDATED)
    )
    if check["is_contradiction"]:
        status, consumption = Value.REJECTED, Consumption.REJECTED
    scope = "consistency_assertion_not_causal_claim"
    return _finding(
        _name(check["check_id"]).upper(),
        "cross_domain_consistency",
        "consistency_status",
        source_ids,
        status,
        consumption,
        usage_scope=scope if is_usable(consumption) else usage_scope(consumption),
        **{key: check[key] for key in ("check_id", "domains", "detail")},
    )


def _of_scenario(row, source_ids):
    return _finding(
        f"LINK-{_name(row['scenario']).strip('-').upper()}",
        "cross_domain_conditional_scenario_linkage",
        "mixed_units_linked_by_scenario_identity",
        source_ids,
        "conditional_scenario",
        "conditional",
        usage_scope=usage_scope("conditional"),
        scenario=row["scenario"],
        year=row["horizon_year"],
        fields={key: value for key, value in row.items() if key in LINKED_FIELDS},
        interpretation_boundary=row["interpretation_boundary"],
    )


def cross_domain_findings(selected, checks, linkage, sources):
    """The findings about the selected domains together, in a fixed order."""
    runs = sorted(sources.references)
    # A domain with map outputs can be selected alone, without any run it was made from.
    runs_or_files = runs or sorted(sources.objects)
    found = [_of_check(check, runs) for check in checks if check["check_id"] in REPORTED_CHECKS]
    found += [_of_scenario(row, runs) for row in linkage]
    for kinds, name, statement in BOUNDARIES:
        if not selected.keys().isdisjoint(kinds):
            source_ids = runs_or_files if set(kinds) <= set(SPATIAL_DOMAINS) else runs
            found.append(
                _finding(
                    name,
                    "cross_domain_interpretation_boundary",
                    "definition",
                    source_ids,
                    usage_scope="definition_boundary",
                    statement_code=statement,
                )
            )
    return found
