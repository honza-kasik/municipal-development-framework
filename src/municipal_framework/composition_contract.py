"""What the outputs of the composition are and how they may be used."""
# ruff: noqa: E501

from municipal_framework import dependencies
from municipal_framework.status_rules import RunState

EXECUTION_METADATA_FILE = "execution.json"
ANALYTICAL_OUTPUT_FILES = {
    "manifest.json",
    "domain_summary.csv",
    "cross_domain_consistency.csv",
    "scenario_linkage.csv",
    "integrated_indicators.csv",
    "evidence.json",
    "validation.json",
    "parameters.json",
    "sources.json",
    "run_identity.json",
    "report.md",
}
REQUIRED_OUTPUT_FILES = ANALYTICAL_OUTPUT_FILES | {EXECUTION_METADATA_FILE}
COMPOSITION_CONTRACT = {
    "name": "municipal-cross-domain-composition",
    "version": "2.1.0",
    "dependency_contract_versions": {
        kind: spec["analytical_contract_version"]
        for kind, spec in dependencies.DOMAIN_CONTRACTS.items()
    },
}
DEFAULT_LIMITATIONS = [
    "cross_domain_findings_are_consistency_and_conditional_cooccurrence_not_causality",
    "cross_domain_peers_are_descriptive_context_not_controls",
    "conditional_scenario_results_are_not_forecasts_or_legal_entitlements",
    "spatial_registered_land_category_is_not_physical_land_use_or_available_land",
    "spatial_mapped_occupation_is_not_available_land",
    "spatial_effective_plans_only_not_draft_or_superseded",
    "spatial_verified_constraints_are_not_standalone_prohibitions_or_analytical_assumptions",
    "spatial_stabilized_areas_are_not_development_opportunities",
    "spatial_capacity_gross_new_build_additional_replacement_signed_net_and_bounds_remain_distinct",
    "spatial_capacity_theoretical_and_conditional_delivery_not_guaranteed_supply",
    "spatial_resident_capacity_not_demographic_forecast_or_fiscal_revenue_basis",
    "spatial_capacity_requirements_not_market_demand_or_legal_entitlement",
    "spatial_capacity_demand_comparisons_require_selected_validated_housing_demand_identity_effective_horizon_and_valid_contract",
    "explicit_planning_adapter_inputs_require_exact_content_identity_per_requested_role",
    "spatial_consumer_values_fail_closed_on_rejected_unavailable_or_unknown_status",
    "no_web_publication",
    "publication_approval_remains_pending",
]
CONSISTENCY_FIELDS = (
    "check_id",
    "domains",
    "comparison",
    "status",
    "is_contradiction",
    "reference_dates",
    "checked_years",
    "comparable_years",
    "skipped_years",
    "mismatch_count",
    "policy",
    "detail",
)
DOMAIN_SUMMARY_FIELDS = (
    "domain",
    "role",
    "selection",
    "status",
    "contract_version",
    "analytical_fingerprint",
    "artifact_fingerprint",
    "analytical_inventory_sha256",
    "horizon_start",
    "horizon_end",
    "scope_coverage_status",
    "financial_scope_kind",
    "requested_first",
    "requested_through",
    "actual_years",
    "omitted_requested_years",
    "unsupported_requested_years",
    "peer_scope_status",
    "dependency_fingerprints",
    "findings_count",
    "usable_findings_count",
    "rejected_findings_count",
    "unavailable_findings_count",
    "issues_count",
    "limitations_count",
    "unavailable_areas",
    "geospatial_contract_version",
    "geospatial_analytical_contract_version",
    "geospatial_crs",
    "source_snapshot_or_as_of",
    "capacity_scenario_version",
    "capacity_bounds_status",
)
INDICATOR_FIELDS = (
    "indicator_id",
    "domain",
    "metric",
    "year",
    "scenario",
    "value",
    "unit",
    "status",
    "consumption_status",
    "usable",
    "evidence_id",
    "reference_file",
    "reference_run_fingerprint",
)
IDENTITY_CONTRACT = {
    "analytical_fingerprint": (
        "Stable identity of normalized municipality, requested domain scope, selected "
        "upstream analytical fingerprints and normalized analytical file inventories, "
        "composition contract version, code and runtime."
    ),
    "artifact_fingerprint": "Hash of the complete emitted file inventory including execution.json.",
    "execution_metadata_file": EXECUTION_METADATA_FILE,
    "rule": (
        "Workspace location, invocation paths, execution mode, discovery/rejection records, "
        "automatic execution details and absolute upstream execution metadata are stored "
        "only in execution.json. Upstream analytical inventory excludes execution metadata."
    ),
}
DEFINITIONS = {
    "composition": (
        "Cross-domain consolidation of independently validated domain runs linked by "
        "official municipality identity and compatible scenario identities."
    ),
    "cross_domain_findings": (
        "Cross-domain derived findings describe consistency or conditional co-occurrence; "
        "they are not causal, strategic or net-benefit conclusions."
    ),
    "conditional_scenarios": (
        "Fiscal and housing-demand scenarios are conditional on explicit assumptions. "
        "Additional RUD revenue is not net municipal fiscal benefit; conditional housing "
        "requirements are not market demand, financially feasible construction or legally available capacity."
    ),
    "units": (
        "Residents, households, occupied dwellings and total dwellings remain distinct; "
        "finance values are CZK with named nominal/real price basis; fiscal values are CZK."
    ),
    "reference_dates": (
        "Census 2021-03-26 is not equated with annual 2021-12-31; finance exposure at "
        "1 January Y corresponds to annual year-end stock at 31 December Y-1."
    ),
    "spatial_distinctions": (
        "Registered cadastral land categories are not physical land cover or actual land use; "
        "mapped building occupation is not available development land; only effective validated "
        "plan areas are capacity-eligible (draft/superseded excluded); verified constraints are "
        "preserved separately from analytical overlay deduction assumptions; stabilized "
        "residential areas are not development opportunities."
    ),
    "capacity_stock_flow_and_bounds": (
        "Theoretical capacity, conditional gross new-build capacity, exact additional dwellings, "
        "replacement units, unreplaced stock loss, signed net stock change and conditional "
        "bounds remain distinct. Bounded values are never exact and unavailable values are never "
        "zero; theoretical/conditional delivery is not guaranteed supply; housing requirements are "
        "not market demand; potential residents are not a demographic forecast or direct fiscal "
        "revenue basis."
    ),
    "geospatial_artifacts": (
        "Geospatial layers and datasets are referenced with their SHA-256 checksums, CRS "
        "(EPSG:5514 analytical, EPSG:4326/CRS84 web GeoJSON), contract versions, source dates and "
        "usability metadata; composition never simplifies or recalculates authoritative geometry."
    ),
}
CONSUMPTION_CONTRACT = {
    "authoritative_statuses": [RunState.COMPLETE, RunState.COMPLETE_WITH_LIMITATIONS, RunState.PARTIAL_FAILURE],
    "rejected_rule": (
        "Findings with consumption_status rejected or unavailable, or usable=false, must not be "
        "used for interpretation, aggregation or decisions even after composition. Rejected "
        "domain runs are never selected as reusable dependencies."
    ),
    "conditional_rule": (
        "conditional findings describe scenario outputs under explicit assumptions, not observed "
        "statistics, forecasts, legal entitlements or guarantees."
    ),
    "cross_domain_rule": (
        "Cross-domain linkage identifies compatible scenario identities and conditional "
        "co-occurrence; it does not establish causality or support strategic conclusions alone."
    ),
    "partial_failure_rule": (
        "partial_failure means requested scope is incomplete. Successful independent domains "
        "remain traceable, failed or unavailable domains are not replaced by zero and must not be "
        "described as covered."
    ),
    "boundaries": {
        "additional_rud_revenue_is_not_net_municipal_fiscal_benefit": True,
        "conditional_housing_requirements_are_not_market_demand": True,
        "peers_are_descriptive_not_causal_controls": True,
        "future_legislation_is_conditional_assumption": True,
        "spatial_registered_category_not_physical_land_use_or_available_land": True,
        "spatial_mapped_occupation_not_available_land": True,
        "spatial_effective_plans_only_not_draft_or_superseded": True,
        "spatial_verified_constraints_not_standalone_prohibitions": True,
        "spatial_stabilized_areas_not_development_opportunities": True,
        "spatial_capacity_gross_exact_bounds_and_replacement_distinct": True,
        "spatial_capacity_bounds_never_promoted_to_exact_or_unavailable_to_zero": True,
        "spatial_capacity_theoretical_and_conditional_delivery_not_guaranteed": True,
        "spatial_resident_capacity_not_demographic_forecast_or_fiscal_revenue_basis": True,
        "spatial_capacity_requirements_not_market_demand": True,
    },
}
EVIDENCE_ASSUMPTIONS = [
    "All selected domains identify the same official municipality and were validated against their own contracts.",
    "Selected upstream analytical inventories exclude upstream execution metadata from downstream identity.",
    "Cross-domain population comparisons use identical reference dates and skip disclosed territorial breaks.",
    "Census stock observations and annual population stocks are distinct reference dates and are not forced equal.",
    "Spatial, spatial-planning and spatial-capacity outputs are reused with exact municipality, contract, dependency fingerprint, snapshot/source date and local adapter identities; geospatial artifacts are referenced by checksum without geometry simplification.",
    "Spatial capacity is conditional planning capacity; registered land categories, mapped occupation, effective plan designations, verified constraints, stabilized stock, gross new-build, exact additions, replacement, signed net change and bounds remain distinct and are never equated with available land, legal permission, market demand or fiscal revenue.",
]
PUBLICATION = {"publication_approval": "pending", "web_publication": "not_implemented"}
PARAMETER_ASSUMPTIONS = [
    "Composition reuses validated domain outputs and does not recalculate domain analytics.",
    "Missing dependencies are acquired only through the standard domain workflows.",
    "Cross-domain findings describe consistency and conditional co-occurrence, not causality.",
]
