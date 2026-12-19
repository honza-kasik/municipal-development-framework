# ruff: noqa: E501
"""Autonomous residential development capacity and conditional demand comparison (phase 8C).

Reuses validated phase 8A spatial, phase 8B spatial-planning and phase 6C
housing-demand runs.  It does not acquire new spatial sources or implement a
parallel geometry engine; it applies versioned conditional assumptions to
validated planning areas, parcel/building/constraint geometry and reported
regulations.  Capacity results are conditional analytical outputs, not legally
available land, construction readiness or feasible financial capacity.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import platform
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import UTC, date, datetime
from pathlib import Path

import geopandas as gpd
import pandas as pd
import shapely
from shapely.geometry import GeometryCollection

from municipal_framework import (
    dependencies,
    spatial_capacity,
    spatial_planning,
)
from municipal_framework.ingest import checksum
from municipal_framework.regulation_review import REVIEW_CONTRACT_VERSION
from municipal_framework.spatial import (
    _canonical_geojson,
    _json_ready,
    _plain,
    _runtime_versions,
    _write_csv,
    _write_json,
)
from municipal_framework.spatial_layers import (
    METRIC_CRS,
    SLIVER_M2,
    coordinate_extent,
    validate_layer,
)

STATUS_VALIDATED = "validated"
STATUS_LIMITED = "validated_with_limitations"
STATUS_REJECTED = "rejected"
STATUS_UNAVAILABLE = "unavailable"
ACCEPTED_DEPENDENCY_STATES = {"complete", "complete_with_limitations"}
SUPPORTED_SPATIAL_CONTRACTS = {"1.2.0"}
SUPPORTED_PLANNING_CONTRACTS = {"1.1.0"}
SUPPORTED_HOUSING_DEMAND_CONTRACTS = {"1.0.0"}
EXECUTION_METADATA_FILE = "execution.json"
OUTPUT_DIRECTORY = "results"
OUTPUT_CONTRACT_VERSION = "1.1.0"
ANALYTICAL_CONTRACT_VERSION = "1.1.0"
GEOPARQUET_SCHEMA_VERSION = "1.1.0"
DEFAULT_OUT = Path("runs/spatial-capacity")
CHECK_STATUS_MAP = {
    STATUS_VALIDATED: "passed",
    STATUS_LIMITED: "limited",
    STATUS_REJECTED: "rejected",
    STATUS_UNAVAILABLE: "unavailable",
    "passed": "passed",
    "limited": "limited",
    "rejected": "rejected",
    "unavailable": "unavailable",
}
MIXED_USE_RESIDENTIAL_CODES = {"SU"}
AREA_ID_PATTERN = re.compile(r"\b([A-Z]{2})\.([A-Z]\d{3})\b")
MIXED_USE_MARKERS = (
    "smisene_obytne",
    "smisene_bytove",
    "mixed_use_residential",
    "mixed_residential",
    "mixed_use_housing",
)
RESIDENTIAL_MARKERS = (
    "bydleni",
    "rodinne_domy",
    "rezidencni",
    "obytne_plochy",
    "pure_residential",
)
REGULATORY_CONDITION_PATTERNS = {
    "planning_agreement_reference": r"pl[aá]novac[ií] smlouv|pl[aá]novací smlouv",
    "required_planning_study": r"územn[ií] studi|uzemn[ií] studi",
    "development_sequencing": (
        r"etapizac|pořad[ií] změn|poradi zmen|rozhodování o změnách[^.]{0,500}podmíněno|"
        r"rozhodovani o zmenach[^.]{0,500}podmine|předešlým stavebním využitím|"
        r"predeslym stavebnim vyuzitim|podmíněno výstavbou|podmineno vystavbou"
    ),
    "infrastructure_prerequisite": r"veřejn[aá] infrastruktura|verejna infrastruktura|kapacit|zásobování|zasobovani|přípojk|pripojk|kanaliz|vodovod|dopravn[ií] infrastruktura",
    "spatial_restriction_text": r"výškov|vysk|podlaž|podlaz|hranic|oplocen|zastavěnost|zastavenost|odstup",
    "agricultural_soil_protection": r"zemědělského půdního fondu|zemedelskeho pudniho fondu|tříd[a-zěy]* ochrany|trid[a-zěy]* ochrany|BPEJ|bonitovan",
    "flood_or_environmental_condition": r"záplav|zaplav|(?<!proti)povod[nň]|CHKO|Natura|biokoridor|biocentrum|\bÚSES\b|\bUSES\b",
}

CSV_FIELDS = {
    "residential_area_inventory.csv": [
        "municipality_code",
        "municipality_name",
        "plan_id",
        "plan_document_id",
        "plan_name",
        "plan_status",
        "applicable_as_of",
        "analysis_included",
        "effective_date",
        "area_id",
        "area_original_id",
        "area_name",
        "area_type",
        "area_type_original",
        "functional_use",
        "functional_use_code",
        "functional_use_class",
        "mixed_use_residential",
        "mixed_use_permitting_residential",
        "residential_eligible",
        "residential_eligibility_status",
        "declared_residential_eligible",
        "declared_residential_eligibility_status",
        "regulation_count",
        "applicable_regulation_count",
        "regulation_status",
        "regulation_ids",
        "valid_regulation_ids",
        "regulation_scopes",
        "area_specific_regulation_present",
        "area_specific_regulation_status",
        "regulation_identifier_conflict_status",
        "regulation_reference",
        "residential_eligibility_conditions",
        "residential_opportunity_type",
        "capacity_relevant",
        "capacity_eligibility_status",
        "capacity_eligibility_reason",
        "gross_area_m2",
        "unique_allocated_area_m2",
        "overlap_excluded_area_m2",
        "source_geometry_area_m2",
        "boundary_clipped",
        "existing_dwelling_count",
        "existing_dwelling_data_status",
        "existing_dwelling_missing_attribute_count",
        "occupied_footprint_area_m2",
        "occupied_footprint_building_count",
        "registered_building_point_count",
        "parcel_count",
        "parcel_intersection_area_m2",
        "parcel_data_status",
        "footprint_data_status",
        "point_data_status",
        "combined_constraint_area_m2",
        "combined_legally_binding_area_m2",
        "combined_potentially_limiting_area_m2",
        "combined_constraint_coverage_status",
        "source_id",
        "source_reference",
        "source_url",
        "status",
        "limitations",
        "upstream_resolved_residential_eligible",
        "upstream_resolved_residential_eligibility_status",
        "residential_eligibility_evidence_status",
        "regulation_limited_evidence_present",
        "rule_conditionality_status",
        "area_specific_regulation_coverage_status",
        "area_specific_condition_types",
        "geometry_available",
        "capacity_geometry_status",
        "existing_dwelling_count_observed",
        "existing_dwelling_count_lower_bound",
        "existing_dwelling_count_upper_bound",
        "existing_dwelling_missing_geometry_count",
        "existing_dwelling_assignment_rule",
        "existing_assigned_building_count",
        "existing_dwelling_boundary_tie_break_count",
        "applicable_constraint_coverage_status",
    ],
    "area_capacity.csv": [
        "municipality_code",
        "plan_id",
        "area_id",
        "area_name",
        "area_type",
        "functional_use_code",
        "functional_use_class",
        "mixed_use_residential",
        "residential_opportunity_type",
        "capacity_relevant",
        "capacity_scenario_id",
        "capacity_scenario_version",
        "capacity_status",
        "capacity_eligibility_status",
        "capacity_eligibility_reason",
        "gross_designated_area_m2",
        "unique_allocated_area_m2",
        "overlap_excluded_area_m2",
        "existing_dwelling_count",
        "existing_dwelling_data_status",
        "existing_mapped_footprint_area_m2",
        "occupied_footprint_building_count",
        "existing_mapped_footprint_status",
        "parcel_count",
        "parcel_intersection_area_m2",
        "parcel_coverage_pct",
        "parcel_data_status",
        "combined_constraint_area_m2",
        "legally_binding_constraint_area_m2",
        "potentially_limiting_constraint_area_m2",
        "applicable_constraint_area_m2",
        "constraint_overlay_nonoccupied_area_m2",
        "constraint_coverage_status",
        "regulation_status",
        "area_specific_regulation_status",
        "regulation_identifier_conflict_status",
        "dwelling_density_per_net_residential_ha",
        "residential_share_of_available_land",
        "public_space_infrastructure_deduction_share",
        "constraint_overlay_deduction_share",
        "residents_per_additional_dwelling",
        "realization_rate_within_horizon",
        "delivery_period_years",
        "conditional_available_land_after_occupation_m2",
        "constraint_deduction_area_m2",
        "available_after_constraint_deduction_m2",
        "conditional_net_residential_area_m2",
        "gross_theoretical_capacity_dwellings",
        "theoretical_gross_resident_capacity",
        "conditional_gross_capacity_dwellings",
        "conditional_gross_resident_capacity",
        "replacement_or_redevelopment_capacity_dwellings",
        "potential_additional_dwellings",
        "potential_resident_capacity",
        "ownership_availability_status",
        "infrastructure_capacity_status",
        "economic_viability_status",
        "developer_interest_status",
        "construction_readiness_status",
        "readiness_status",
        "capacity_units",
        "resident_units",
        "conditionality",
        "status",
        "limitations",
        "existing_dwelling_count_observed",
        "existing_dwelling_count_lower_bound",
        "existing_dwelling_count_upper_bound",
        "existing_dwelling_missing_attribute_count",
        "existing_dwelling_missing_geometry_count",
        "existing_dwelling_assignment_rule",
        "existing_dwelling_boundary_tie_break_count",
        "geometry_available",
        "capacity_geometry_status",
        "applicable_constraint_coverage_status",
        "rule_conditionality_status",
        "area_specific_regulation_coverage_status",
        "existing_stock_affected_dwellings",
        "removed_stock_dwellings",
        "gross_new_stock_capacity_dwellings",
        "positive_additional_dwellings",
        "unreplaced_stock_loss_dwellings",
        "signed_net_stock_change_dwellings",
        "stock_flow_accounting_status",
        "existing_stock_affected_lower_bound",
        "existing_stock_affected_upper_bound",
        "removed_stock_lower_bound",
        "removed_stock_upper_bound",
        "replacement_capacity_lower_bound",
        "replacement_capacity_upper_bound",
        "additional_capacity_lower_bound",
        "additional_capacity_upper_bound",
        "resident_capacity_lower_bound",
        "resident_capacity_upper_bound",
        "unreplaced_stock_loss_lower_bound",
        "unreplaced_stock_loss_upper_bound",
        "signed_net_stock_change_lower_bound",
        "signed_net_stock_change_upper_bound",
    ],
    "capacity_assumptions.csv": [
        "municipality_code",
        "scenario_version",
        "row_type",
        "scenario_id",
        "parameter",
        "value",
        "unit",
        "status",
        "definition",
        "source_basis",
    ],
    "development_conditions.csv": [
        "municipality_code",
        "plan_id",
        "area_id",
        "area_name",
        "condition_id",
        "condition_type",
        "condition_status",
        "condition_text",
        "condition_scope",
        "source_basis",
        "source_document",
        "condition_identifier",
        "source_reference",
        "regulation_id",
        "page_reference",
        "constraint_descriptor_ids",
        "quantity",
        "unit",
        "verification_note",
        "limitations",
        "status",
    ],
    "capacity_summary.csv": [
        "municipality_code",
        "municipality_name",
        "scenario_version",
        "capacity_scenario_id",
        "summary_scope",
        "status",
        "capacity_status",
        "plan_document_count",
        "effective_plan_area_count",
        "existing_stabilized_residential_count",
        "designated_development_count",
        "redevelopment_transformation_count",
        "mixed_use_residential_count",
        "mixed_use_permitting_residential_count",
        "territorial_reserve_count",
        "unknown_residential_eligibility_count",
        "conditional_restriction_not_modelled_count",
        "not_residential_eligible_count",
        "other_residential_designation_count",
        "excluded_not_effective_plan_count",
        "capacity_candidate_area_count",
        "capacity_evaluated_area_count",
        "capacity_conditional_area_count",
        "capacity_unavailable_area_count",
        "gross_designated_area_m2",
        "unique_allocated_area_m2",
        "overlap_excluded_area_m2",
        "existing_mapped_footprint_area_m2",
        "existing_dwelling_count",
        "conditional_net_residential_area_m2",
        "gross_theoretical_capacity_dwellings",
        "theoretical_gross_resident_capacity",
        "conditional_gross_capacity_dwellings",
        "conditional_gross_resident_capacity",
        "replacement_or_redevelopment_capacity_dwellings",
        "potential_additional_dwellings",
        "potential_resident_capacity",
        "demand_comparison_status",
        "compatible_demand_scenario_count",
        "incompatible_demand_scenario_count",
        "conditionality",
        "limitations",
        "non_modelled_opportunity_count",
        "non_modelled_opportunity_gross_area_m2",
        "non_modelled_opportunity_unknown_geometry_count",
        "modeled_opportunity_area_count",
        "eligibility_coverage_status",
        "area_specific_rule_verified_area_count",
        "area_specific_rule_not_supplied_area_count",
        "area_specific_rule_conflict_area_count",
        "existing_dwelling_data_complete",
        "existing_dwelling_count_lower_bound",
        "existing_dwelling_count_upper_bound",
        "existing_dwelling_missing_attribute_count",
        "existing_dwelling_missing_geometry_count",
        "existing_stock_affected_dwellings",
        "removed_stock_dwellings",
        "gross_new_stock_capacity_dwellings",
        "positive_additional_dwellings",
        "unreplaced_stock_loss_dwellings",
        "signed_net_stock_change_dwellings",
        "stock_flow_accounting_status",
        "existing_stock_affected_lower_bound",
        "existing_stock_affected_upper_bound",
        "removed_stock_lower_bound",
        "removed_stock_upper_bound",
        "replacement_capacity_lower_bound",
        "replacement_capacity_upper_bound",
        "additional_capacity_lower_bound",
        "additional_capacity_upper_bound",
        "resident_capacity_lower_bound",
        "resident_capacity_upper_bound",
        "unreplaced_stock_loss_lower_bound",
        "unreplaced_stock_loss_upper_bound",
        "signed_net_stock_change_lower_bound",
        "signed_net_stock_change_upper_bound",
    ],
    "opportunity_coverage.csv": [
        "municipality_code",
        "plan_status",
        "analysis_included",
        "opportunity_type",
        "area_type",
        "functional_use_code",
        "functional_use_class",
        "residential_eligible",
        "residential_eligibility_status",
        "eligibility_reason",
        "geometry_status",
        "capacity_geometry_status",
        "area_specific_regulation_status",
        "capacity_relevant",
        "included_in_capacity",
        "count",
        "gross_area_known_count",
        "gross_area_m2",
        "unique_allocated_area_m2",
    ],
    "capacity_demand_comparison.csv": [
        "municipality_code",
        "capacity_scenario_id",
        "capacity_scenario_version",
        "comparison_status",
        "comparison_reason",
        "demand_scenario_id",
        "demographic_scenario",
        "assumption_profile",
        "stock_scenario",
        "demand_status",
        "demand_opening_year",
        "demand_horizon_year",
        "demand_accounting_years_projected",
        "capacity_planning_as_of_date",
        "capacity_plan_effective_date_max",
        "capacity_reference_cutoff_date",
        "remaining_overlap_start_year",
        "remaining_overlap_end_year",
        "remaining_overlap_years",
        "annual_slice_status",
        "demand_units",
        "capacity_units",
        "units_compatible",
        "demand_full_horizon_additional_occupied_requirement",
        "demand_full_horizon_gross_new_construction_requirement",
        "demand_full_horizon_cumulative_losses",
        "remaining_additional_occupied_requirement",
        "remaining_gross_new_construction_requirement",
        "remaining_exogenous_losses_requirement",
        "remaining_replacement_need_within_occupied_gap",
        "historical_mean_annual_completions",
        "historical_window_years",
        "capacity_conditionality_status",
        "conditional_gross_new_build_capacity_dwellings",
        "theoretical_additional_capacity_dwellings",
        "conditional_net_stock_change_capacity_dwellings",
        "capacity_replacement_units_dwellings",
        "capacity_unreplaced_stock_loss_dwellings",
        "capacity_existing_stock_affected_dwellings",
        "capacity_additional_lower_bound",
        "capacity_additional_upper_bound",
        "capacity_signed_net_lower_bound",
        "capacity_signed_net_upper_bound",
        "capacity_replacement_lower_bound",
        "capacity_replacement_upper_bound",
        "conditional_realization_rate_within_horizon",
        "delivery_period_years",
        "linear_annual_realization_fraction",
        "conditional_deliverable_gross_dwellings_within_remaining_overlap",
        "conditional_deliverable_additional_dwellings_within_remaining_overlap",
        "conditional_deliverable_replacement_units_within_remaining_overlap",
        "conditional_deliverable_signed_net_stock_change_within_remaining_overlap",
        "conditional_gross_annual_equivalent_dwellings_per_year",
        "conditional_additional_annual_equivalent_dwellings_per_year",
        "gross_comparison_assumption",
        "gross_capacity_minus_gross_new_construction_requirement_dwellings",
        "gross_capacity_vs_gross_new_construction_requirement_contextual_ratio",
        "net_stock_change_minus_additional_occupied_requirement_dwellings",
        "net_stock_change_vs_additional_occupied_requirement_contextual_ratio",
        "replacement_units_minus_exogenous_losses_requirement_dwellings",
        "replacement_units_vs_exogenous_losses_requirement_contextual_ratio",
        "gross_annual_equivalent_minus_historical_mean_annual_completions",
        "gross_annual_equivalent_vs_historical_mean_annual_completions_ratio",
        "households_change_context",
        "population_change_context",
        "conditionality",
        "limitations",
    ],
    "capacity_validation.csv": [
        "municipality_code",
        "check_id",
        "layer_or_source",
        "feature_class",
        "check",
        "status",
        "observed_value",
        "expected_or_threshold",
        "unit",
        "affected_count",
        "detail",
        "source_id",
        "reference_date",
    ],
}

GEOSPATIAL_LAYERS = {
    "residential_areas": {
        "crs": "EPSG:5514",
        "web_crs": "EPSG:4326",
        "geometry_types": ["Polygon", "MultiPolygon"],
        "key": "residential_area_uid",
        "properties": [
            "residential_area_uid",
            "municipality_code",
            "plan_id",
            "area_id",
            "area_name",
            "area_type",
            "functional_use_code",
            "functional_use_class",
            "residential_eligible",
            "residential_opportunity_type",
            "capacity_relevant",
            "gross_area_m2",
            "unique_allocated_area_m2",
            "existing_dwelling_count",
            "occupied_footprint_area_m2",
            "combined_constraint_area_m2",
            "combined_constraint_coverage_status",
            "status",
        ],
    },
    "capacity_areas": {
        "crs": "EPSG:5514",
        "web_crs": "EPSG:4326",
        "geometry_types": ["Polygon", "MultiPolygon"],
        "key": "capacity_area_uid",
        "properties": [
            "capacity_area_uid",
            "municipality_code",
            "plan_id",
            "area_id",
            "area_name",
            "area_type",
            "functional_use_code",
            "functional_use_class",
            "residential_opportunity_type",
            "capacity_status",
            "scenario_version",
            "gross_designated_area_m2",
            "unique_allocated_area_m2",
            "existing_dwelling_count",
            "central_conditional_net_residential_area_m2",
            "central_theoretical_gross_capacity_dwellings",
            "central_conditional_gross_capacity_dwellings",
            "central_replacement_or_redevelopment_capacity_dwellings",
            "central_potential_additional_dwellings",
            "central_potential_resident_capacity",
            "status",
        ],
    },
}

ANALYTICAL_OUTPUT_FILES = (
    set(CSV_FIELDS)
    | {
        "evidence.json",
        "validation.json",
        "parameters.json",
        "sources.json",
        "run_identity.json",
        "geospatial_contract.json",
        "report.md",
    }
    | {
        f"{name}.{extension}"
        for name in GEOSPATIAL_LAYERS
        for extension in ("parquet", "geojson")
    }
)

HARD_FAILURE_CHECKS = {
    "capacity_scenario_bounds",
    "capacity_stock_flow_accounting",
    "capacity_arithmetic_reconciliation",
    "capacity_consumption_integrity",
    "demand_comparison_integrity",
    "inventory_eligibility_upstream_integrity",
    "existing_dwelling_assignment_reconciliation",
    "opportunity_coverage_reconciliation",
    "evidence_source_reference_integrity",
}
TERMINAL_CLEAR_FIELDS = (
    "gross_designated_area_m2",
    "unique_allocated_area_m2",
    "overlap_excluded_area_m2",
    "conditional_available_land_after_occupation_m2",
    "constraint_deduction_area_m2",
    "available_after_constraint_deduction_m2",
    "conditional_net_residential_area_m2",
    "gross_theoretical_capacity_dwellings",
    "theoretical_gross_resident_capacity",
    "conditional_gross_capacity_dwellings",
    "conditional_gross_resident_capacity",
    "replacement_or_redevelopment_capacity_dwellings",
    "potential_additional_dwellings",
    "potential_resident_capacity",
    "gross_area_m2",
    "combined_constraint_area_m2",
    "combined_legally_binding_area_m2",
    "combined_potentially_limiting_area_m2",
    "applicable_constraint_area_m2",
    "constraint_overlay_nonoccupied_area_m2",
    "existing_dwelling_count",
    "existing_dwelling_count_observed",
    "existing_dwelling_count_lower_bound",
    "existing_dwelling_count_upper_bound",
    "existing_mapped_footprint_area_m2",
    "parcel_intersection_area_m2",
    "theoretical_capacity_gross_dwellings",
    "theoretical_capacity_additional_dwellings",
    "theoretical_resident_capacity",
    "conditional_deliverable_additional_dwellings",
    "conditional_deliverable_resident_capacity",
    "capacity_annual_equivalent_dwellings_per_year",
    "existing_stock_affected_dwellings",
    "removed_stock_dwellings",
    "gross_new_stock_capacity_dwellings",
    "positive_additional_dwellings",
    "unreplaced_stock_loss_dwellings",
    "signed_net_stock_change_dwellings",
    "existing_stock_affected_lower_bound",
    "existing_stock_affected_upper_bound",
    "removed_stock_lower_bound",
    "removed_stock_upper_bound",
    "replacement_capacity_lower_bound",
    "replacement_capacity_upper_bound",
    "additional_capacity_lower_bound",
    "additional_capacity_upper_bound",
    "resident_capacity_lower_bound",
    "resident_capacity_upper_bound",
    "unreplaced_stock_loss_lower_bound",
    "unreplaced_stock_loss_upper_bound",
    "signed_net_stock_change_lower_bound",
    "signed_net_stock_change_upper_bound",
    "capacity_additional_lower_bound",
    "capacity_additional_upper_bound",
    "capacity_signed_net_lower_bound",
    "capacity_signed_net_upper_bound",
    "capacity_replacement_lower_bound",
    "capacity_replacement_upper_bound",
    "conditional_gross_new_build_capacity_dwellings",
    "theoretical_additional_capacity_dwellings",
    "conditional_net_stock_change_capacity_dwellings",
    "capacity_replacement_units_dwellings",
    "capacity_unreplaced_stock_loss_dwellings",
    "capacity_existing_stock_affected_dwellings",
    "linear_annual_realization_fraction",
    "conditional_deliverable_gross_dwellings_within_remaining_overlap",
    "conditional_deliverable_additional_dwellings_within_remaining_overlap",
    "conditional_deliverable_replacement_units_within_remaining_overlap",
    "conditional_deliverable_signed_net_stock_change_within_remaining_overlap",
    "conditional_gross_annual_equivalent_dwellings_per_year",
    "conditional_additional_annual_equivalent_dwellings_per_year",
    "gross_capacity_minus_gross_new_construction_requirement_dwellings",
    "gross_capacity_vs_gross_new_construction_requirement_contextual_ratio",
    "net_stock_change_minus_additional_occupied_requirement_dwellings",
    "net_stock_change_vs_additional_occupied_requirement_contextual_ratio",
    "replacement_units_minus_exogenous_losses_requirement_dwellings",
    "replacement_units_vs_exogenous_losses_requirement_contextual_ratio",
    "gross_annual_equivalent_minus_historical_mean_annual_completions",
    "gross_annual_equivalent_vs_historical_mean_annual_completions_ratio",
    "remaining_additional_occupied_requirement",
    "remaining_gross_new_construction_requirement",
    "remaining_exogenous_losses_requirement",
    "remaining_replacement_need_within_occupied_gap",
)


def _normalise_text(value):
    if value is None:
        return ""
    try:
        if bool(pd.isna(value)) and not isinstance(value, (list, tuple, dict)):
            return ""
    except (TypeError, ValueError):
        pass
    text = unicodedata.normalize("NFKD", str(value).casefold())
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"[\s\-]+", "_", text.strip())


def _read_csv_rows(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _bool(value):
    if isinstance(value, bool):
        return value
    return _normalise_text(value) in {"true", "1", "yes", "y"}


def _number(value):
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if not math.isfinite(float(value)):
            return None
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _int_or_none(value):
    number = _number(value)
    if number is None:
        return None
    return int(round(number))


def _safe_divide(numerator, denominator):
    if numerator is None or denominator in (None, 0):
        return None
    return numerator / denominator


def _sha256(path):
    return checksum(Path(path))


def _code_hashes():
    package = Path(__file__).parent
    files = [
        package / "spatial_capacity_workflow.py",
        package / "spatial_capacity.py",
        package / "spatial_planning.py",
        package / "spatial.py",
        package / "spatial_layers.py",
        package / "dependencies.py",
        package / "cz/spatial_planning_sources.py",
        package / "schemas/cz-spatial-planning-sources.json",
        package / "schemas/cz-bpej-protection-classes.json",
    ]
    return {
        path.relative_to(package).as_posix(): _sha256(path)
        for path in files
        if path.is_file()
    }


def _runtime_versions_full():
    result = _runtime_versions()
    result["python"] = platform.python_version()
    return result


def _issue(municipality_code, issues, check, *, layer, detail, status=STATUS_LIMITED,
           source_id=None, affected_count=1, **extra):
    payload = {
        "municipality_code": str(municipality_code),
        "check": check,
        "layer": layer,
        "feature_class": None,
        "detail": detail,
        "status": status,
        "source_id": source_id,
        "affected_count": affected_count,
    }
    payload.update(extra)
    issues.append(payload)


def _check_row(municipality_code, *, layer_or_source, feature_class, check, status,
               observed_value=None, expected_or_threshold=None, unit=None,
               affected_count=None, detail=None, source_id=None, reference_date=None):
    return {
        "municipality_code": str(municipality_code),
        "check_id": "",
        "layer_or_source": layer_or_source,
        "feature_class": feature_class,
        "check": check,
        "status": CHECK_STATUS_MAP.get(status, status),
        "observed_value": _plain(observed_value),
        "expected_or_threshold": expected_or_threshold,
        "unit": unit,
        "affected_count": affected_count,
        "detail": detail,
        "source_id": source_id,
        "reference_date": reference_date,
    }


def _safe_result_dir(run_dir, checkpoint):
    relative = checkpoint.get("result_directory")
    if not relative:
        raise ValueError("Checkpoint lacks result_directory")
    destination = (Path(run_dir) / str(relative)).resolve()
    try:
        destination.relative_to(Path(run_dir).resolve())
    except ValueError as error:
        raise ValueError("Checkpoint result directory escapes run workspace") from error
    if not destination.is_dir():
        raise ValueError(f"Checkpoint result directory missing: {destination}")
    return destination


def validate_spatial_planning_run(run_dir, *, query=None, district=None):
    """Validate a phase 8B spatial-planning run checkpoint and analytical inventory."""
    run_dir = Path(run_dir)
    checkpoint_path = run_dir / "checkpoint.json"
    if not checkpoint_path.is_file():
        raise ValueError(f"Validated spatial-planning checkpoint missing: {checkpoint_path}")
    checkpoint = _read_json(checkpoint_path)
    state = checkpoint.get("state")
    if state not in ACCEPTED_DEPENDENCY_STATES:
        raise ValueError(f"Spatial-planning run state is not accepted: {state!r}")
    if checkpoint.get("validation_status") not in (None, state):
        raise ValueError("Spatial-planning checkpoint validation status mismatch")
    destination = _safe_result_dir(run_dir, checkpoint)
    files = checkpoint.get("files") or {}
    if not isinstance(files, dict) or not files:
        raise ValueError("Spatial-planning checkpoint lacks verified file inventory")
    actual_files = {path.name for path in destination.iterdir() if path.is_file()}
    execution_name = checkpoint.get("execution_metadata_file") or EXECUTION_METADATA_FILE
    expected_files = set(files)
    if actual_files != expected_files:
        raise ValueError(
            "Spatial-planning checkpoint inventory differs from result directory: "
            f"missing={sorted(expected_files - actual_files)}; "
            f"unexpected={sorted(actual_files - expected_files)}"
        )
    for name, digest in sorted(files.items()):
        path = destination / name
        if not path.is_file() or _sha256(path) != digest:
            raise ValueError(f"Spatial-planning file hash mismatch: {name}")
    if checkpoint.get("artifact_fingerprint"):
        if dependencies.artifact_fingerprint(files) != checkpoint["artifact_fingerprint"]:
            raise ValueError("Spatial-planning artifact fingerprint mismatch")
    analytical_files = checkpoint.get("analytical_files")
    expected_analytical = {
        name: digest for name, digest in files.items() if name != execution_name
    }
    if analytical_files is not None and analytical_files != expected_analytical:
        raise ValueError("Spatial-planning analytical file inventory differs from checkpoint")
    required = {
        "plan_documents.csv",
        "plan_regulations.csv",
        "development_area_inventory.csv",
        "plan_parcel_intersections.csv",
        "plan_building_intersections.csv",
        "constraint_intersections.csv",
        "constraint_coverage.csv",
        "source_coverage.csv",
        "planning_summary.csv",
        "planning_validation.csv",
        "evidence.json",
        "validation.json",
        "parameters.json",
        "sources.json",
        "run_identity.json",
        "geospatial_contract.json",
        "report.md",
        "development_areas.parquet",
        "development_areas.geojson",
        "constraint_layers.parquet",
        "constraint_layers.geojson",
        "combined_constraints.parquet",
        "combined_constraints.geojson",
    }
    missing = required - set(files)
    if missing:
        raise ValueError(
            f"Spatial-planning run lacks required outputs {sorted(missing)}: {run_dir}"
        )
    validation = _read_json(destination / "validation.json")
    citation_review = validation.get("regulation_citation_review")
    if citation_review is not None and (
        not isinstance(citation_review, dict)
        or citation_review.get("contract_version") != REVIEW_CONTRACT_VERSION
    ):
        raise ValueError("Unsupported regulation citation review contract; rerun spatial-planning")
    if validation.get("status") != state:
        raise ValueError("Spatial-planning validation.json status differs from checkpoint")
    if validation.get("hard_failure_checks"):
        raise ValueError("Spatial-planning run records hard validation failures")
    consumption = validation.get("consumption_contract") or {}
    authoritative = set(consumption.get("authoritative_statuses") or [])
    if not {STATUS_VALIDATED, STATUS_LIMITED} <= authoritative:
        raise ValueError("Spatial-planning consumption contract is not authoritative")
    parameters = _read_json(destination / "parameters.json")
    municipality = parameters.get("municipality") or {}
    code = str(municipality.get("code") or "")
    if not re.fullmatch(r"\d{6}", code) or not municipality.get("name"):
        raise ValueError("Spatial-planning parameters lack municipality identity")
    if query is not None and not dependencies.municipality_matches(municipality, query, district):
        raise ValueError(
            f"Spatial-planning municipality {municipality.get('name')!r} ({code}) "
            f"does not match requested query {query!r} / district {district!r}"
        )
    contract = _read_json(destination / "geospatial_contract.json")
    contract_version = str(contract.get("contract_version") or "")
    if contract_version not in SUPPORTED_PLANNING_CONTRACTS:
        raise ValueError(
            f"Unsupported spatial-planning output contract {contract_version!r}; "
            f"supported: {sorted(SUPPORTED_PLANNING_CONTRACTS)}"
        )
    analytical_contract = str(contract.get("analytical_contract_version") or "")
    if analytical_contract not in SUPPORTED_PLANNING_CONTRACTS:
        raise ValueError(
            f"Unsupported spatial-planning analytical contract {analytical_contract!r}"
        )
    identity = _read_json(destination / "run_identity.json")
    fingerprint = checkpoint.get("analytical_fingerprint") or checkpoint.get("fingerprint")
    if not fingerprint:
        raise ValueError("Spatial-planning checkpoint lacks analytical fingerprint")
    if identity.get("analytical_fingerprint") != fingerprint:
        raise ValueError("Spatial-planning identity analytical fingerprint mismatch")
    identity_contract = identity.get("contract") or {}
    for key in ("analytical_contract_version", "planning_output_contract_version"):
        if str(identity_contract.get(key) or "") not in SUPPORTED_PLANNING_CONTRACTS:
            raise ValueError(
                f"Spatial-planning identity {key} contract is unsupported"
            )
    identity_municipality = (
        (identity.get("parameters") or {}).get("municipality")
        if isinstance(identity.get("parameters"), dict)
        else None
    ) or {}
    if str(identity_municipality.get("code")) != code:
        raise ValueError("Spatial-planning identity municipality mismatch")
    summary_rows = _read_csv_rows(destination / "planning_summary.csv")
    summary = summary_rows[0] if summary_rows else {}
    upstream = parameters.get("upstream_spatial") or {}
    upstream_fp = str(upstream.get("analytical_fingerprint") or "")
    summary_fp = str(summary.get("upstream_spatial_analytical_fingerprint") or "")
    if upstream_fp and summary_fp and upstream_fp != summary_fp:
        raise ValueError("Spatial-planning upstream spatial fingerprint differs from summary")
    upstream_fp = upstream_fp or summary_fp
    if not upstream_fp:
        raise ValueError("Spatial-planning run lacks upstream spatial fingerprint")
    upstream_contract = str(upstream.get("contract_version") or "")
    if upstream_contract and upstream_contract not in SUPPORTED_SPATIAL_CONTRACTS:
        raise ValueError(
            f"Spatial-planning upstream spatial contract {upstream_contract!r} is unsupported"
        )
    evidence = _read_json(destination / "evidence.json")
    if evidence.get("status") not in (None, state):
        raise ValueError("Spatial-planning evidence status conflicts with checkpoint")
    return {
        "kind": "spatial-planning",
        "run_dir": run_dir,
        "destination": destination,
        "checkpoint": checkpoint,
        "validation": validation,
        "parameters": parameters,
        "municipality": municipality,
        "analytical_fingerprint": fingerprint,
        "artifact_fingerprint": checkpoint.get("artifact_fingerprint")
        or dependencies.artifact_fingerprint(files),
        "analytical_files": expected_analytical,
        "files": files,
        "geospatial_contract": contract,
        "contract_version": contract_version,
        "analytical_contract_version": analytical_contract,
        "identity": identity,
        "summary": summary,
        "upstream_spatial_fingerprint": upstream_fp,
        "upstream_spatial_contract": upstream_contract,
        "as_of": str(parameters.get("as_of") or summary.get("as_of_date") or ""),
        "state": state,
        "sources": _read_json(destination / "sources.json"),
    }


def _load_spatial_geometry(spatial_run, *, query, district, runs_root):
    try:
        upstream = spatial_planning._load_spatial_dependencies(
            query,
            district=district,
            spatial_run=Path(spatial_run),
            runs_root=Path(runs_root),
            cache=None,
            offline=True,
            refresh=False,
        )
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as error:
        raise ValueError(f"Phase 8A spatial dependency rejected: {error}") from error
    if upstream["checkpoint"].get("state") not in ACCEPTED_DEPENDENCY_STATES:
        raise ValueError("Phase 8A spatial dependency state is not accepted")
    contract = upstream.get("geospatial_contract") or {}
    if str(contract.get("contract_version") or "") not in SUPPORTED_SPATIAL_CONTRACTS:
        raise ValueError(
            f"Unsupported phase 8A spatial contract {contract.get('contract_version')!r}"
        )
    spatial_planning._prepare_upstream_indexes(upstream)
    return upstream


def _resolve_spatial_run(planning_info, *, spatial_run, query, district, runs_root):
    expected_fp = planning_info["upstream_spatial_fingerprint"]
    if spatial_run is not None:
        info = spatial_planning._validate_spatial_run(
            Path(spatial_run), query=query, district=district
        )
        if str(info.get("analytical_fingerprint")) != expected_fp:
            raise ValueError(
                "Explicit phase 8A spatial run fingerprint does not match the "
                "spatial-planning dependency fingerprint"
            )
        return Path(spatial_run)
    candidates = []
    runs_root = Path(runs_root)
    if runs_root.is_dir():
        for checkpoint_path in sorted(runs_root.rglob("checkpoint.json")):
            if ".municipal-cache" in checkpoint_path.parts:
                continue
            try:
                checkpoint = _read_json(checkpoint_path)
                analytical = checkpoint.get("analytical_files") or {}
                if "municipality_boundary.parquet" not in analytical:
                    continue
                info = spatial_planning._validate_spatial_run(
                    checkpoint_path.parent, query=query, district=district
                )
                if str(info.get("analytical_fingerprint")) == expected_fp:
                    candidates.append(checkpoint_path.parent)
            except (OSError, ValueError, KeyError, json.JSONDecodeError):
                continue
    if not candidates:
        raise ValueError(
            "No validated phase 8A spatial run matches the spatial-planning dependency "
            f"fingerprint {expected_fp}; pass --spatial-run explicitly"
        )
    if len(candidates) > 1:
        distinct = {str(path) for path in candidates}
        if len(distinct) > 1:
            raise ValueError(
                "Multiple phase 8A spatial runs match the dependency; pass --spatial-run explicitly"
            )
    return candidates[0]


def _discover_spatial_planning_run(query, district, runs_root):
    runs_root = Path(runs_root)
    candidates = []
    if runs_root.is_dir():
        for checkpoint_path in sorted(runs_root.rglob("checkpoint.json")):
            if ".municipal-cache" in checkpoint_path.parts:
                continue
            try:
                checkpoint = _read_json(checkpoint_path)
                files = checkpoint.get("files") or {}
                if "development_area_inventory.csv" not in files:
                    continue
                candidates.append(
                    validate_spatial_planning_run(
                        checkpoint_path.parent, query=query, district=district
                    )
                )
            except (OSError, ValueError, KeyError, json.JSONDecodeError):
                continue
    if not candidates:
        raise ValueError(
            "No validated phase 8B spatial-planning run found under runs root; "
            "pass --planning-run explicitly"
        )
    candidates.sort(
        key=lambda item: (
            str(item.get("as_of") or ""),
            str(item.get("analytical_fingerprint") or ""),
        )
    )
    latest_as_of = candidates[-1].get("as_of")
    latest = [item for item in candidates if item.get("as_of") == latest_as_of]
    if len(latest) > 1:
        fingerprints = {item["analytical_fingerprint"] for item in latest}
        if len(fingerprints) > 1:
            raise ValueError(
                "Multiple validated spatial-planning runs match at the latest as-of; "
                "pass --planning-run explicitly"
            )
    return candidates[-1]


def validate_housing_demand_run(run_dir, *, query=None, district=None):
    try:
        candidate = dependencies.validate_candidate(Path(run_dir))
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as error:
        raise ValueError(f"Housing-demand dependency rejected: {error}") from error
    if candidate.get("kind") != "housing-demand":
        raise ValueError(
            f"Dependency is not a housing-demand run: {candidate.get('kind')!r}"
        )
    municipality = candidate.get("municipality") or {}
    if query is not None and not dependencies.municipality_matches(
        municipality, query, district
    ):
        raise ValueError(
            f"Housing-demand municipality {municipality.get('name')!r} "
            f"({municipality.get('code')}) does not match requested query {query!r}"
        )
    if str(candidate.get("contract_version") or "") not in SUPPORTED_HOUSING_DEMAND_CONTRACTS:
        raise ValueError(
            f"Unsupported housing-demand contract {candidate.get('contract_version')!r}"
        )
    destination = Path(candidate["result_dir"])
    horizon_rows = _read_csv_rows(destination / "horizon_summary.csv")
    candidate["horizon_rows"] = horizon_rows
    annual_path = destination / "construction_requirements.csv"
    candidate["construction_requirement_rows"] = (
        _read_csv_rows(annual_path) if annual_path.is_file() else []
    )
    candidate["horizon_fieldnames"] = _demand_header_fields(
        destination / "horizon_summary.csv"
    )
    candidate["construction_requirement_fieldnames"] = (
        _demand_header_fields(annual_path) if annual_path.is_file() else []
    )
    candidate["demand_sources_path"] = destination / "sources.json"
    return candidate


def _discover_housing_demand_run(query, district, runs_root):
    runs_root = Path(runs_root)
    candidates = []
    explicit = []
    independent, _ = dependencies.discover_run_directories(runs_root, explicit=explicit)
    for run_dir in independent:
        checkpoint_path = run_dir / "checkpoint.json"
        try:
            checkpoint = _read_json(checkpoint_path)
            files = checkpoint.get("files") or {}
            if not ({"demand_scenarios_annual.csv", "baseline_stock.csv"} <= set(files)):
                continue
            candidate = validate_housing_demand_run(
                run_dir, query=query, district=district
            )
            candidates.append(candidate)
        except (OSError, ValueError, KeyError, json.JSONDecodeError):
            continue
    if not candidates:
        return None
    if len(candidates) > 1:
        candidates.sort(
            key=lambda item: (
                item.get("horizon_year") or 0,
                item.get("opening_year") or 0,
                str(item.get("analytical_fingerprint") or ""),
            )
        )
    return candidates[-1]


def _load_planning_data(planning_info, spatial_info, issues):
    code = str(planning_info["municipality"]["code"])
    destination = planning_info["destination"]
    inventory_rows = _read_csv_rows(destination / "development_area_inventory.csv")
    regulation_rows = _read_csv_rows(destination / "plan_regulations.csv")
    document_rows = _read_csv_rows(destination / "plan_documents.csv")
    constraint_coverage_rows = _read_csv_rows(destination / "constraint_coverage.csv")
    constraint_intersection_rows = _read_csv_rows(destination / "constraint_intersections.csv")
    parcel_intersection_rows = _read_csv_rows(destination / "plan_parcel_intersections.csv")

    def read_layer(name):
        path = destination / f"{name}.parquet"
        frame = gpd.read_parquet(path)
        if frame.crs is None or not frame.crs.equals(METRIC_CRS):
            raise ValueError(f"Spatial-planning layer {name} has unexpected CRS")
        if not frame.empty:
            converted = []
            for geometry in frame.geometry.tolist():
                polygonal = _polygonal(geometry)
                converted.append(polygonal)
            frame = frame.copy()
            frame["geometry"] = converted
            frame = frame.loc[frame.geometry.notna()].reset_index(drop=True)
            validate_layer(
                frame,
                f"spatial_planning_{name}",
                METRIC_CRS,
                {"Polygon", "MultiPolygon"},
                allow_empty=True,
            )
            if not frame.empty:
                coordinate_extent(frame, f"spatial_planning_{name}")
        return frame

    development_areas = read_layer("development_areas")
    constraint_layers = read_layer("constraint_layers")
    read_layer("combined_constraints")
    plan_geometries = {}
    for _, row in development_areas.iterrows():
        key = (str(row.get("plan_id") or ""), str(row.get("area_id") or ""))
        if not key[0] or not key[1]:
            continue
        if key in plan_geometries:
            _issue(
                code,
                issues,
                "plan_area_geometry_duplicate_quarantined",
                layer="spatial_planning_development_areas",
                source_id="spatial_planning_run",
                status=STATUS_REJECTED,
                detail=f"Duplicate plan area geometry key {key} quarantined",
            )
            plan_geometries[key] = None
            continue
        geometry = row.get("geometry")
        if geometry is None or geometry.is_empty or not geometry.is_valid:
            _issue(
                code,
                issues,
                "plan_area_geometry_invalid",
                layer="spatial_planning_development_areas",
                source_id="spatial_planning_run",
                status=STATUS_LIMITED,
                detail=f"Plan area geometry invalid or empty for {key}",
            )
            plan_geometries[key] = None
        else:
            plan_geometries[key] = geometry
    coverage_by_descriptor = {}
    numeric_descriptor_ids = set()
    for row in constraint_coverage_rows:
        descriptor = str(row.get("constraint_descriptor_id") or "")
        if not descriptor:
            continue
        coverage_by_descriptor[descriptor] = row
        if _bool(row.get("numeric_known")):
            numeric_descriptor_ids.add(descriptor)

    def descriptor_complete(row):
        if not _bool(row.get("numeric_known")):
            return False
        if not _bool(row.get("source_date_known")):
            return False
        if row.get("inventory_complete") not in (None, "") and not _bool(
            row.get("inventory_complete")
        ):
            return False
        if row.get("spatial_coverage_complete") not in (None, "") and not _bool(
            row.get("spatial_coverage_complete")
        ):
            return False
        status = str(row.get("coverage_status") or "")
        if status not in {
            "available_with_overlap",
            "verified_absent",
            "available_no_overlap_in_declared_layer",
            "available_no_overlap_not_verified_absence",
        }:
            return False
        spatial = str(row.get("spatial_coverage_status") or "")
        if spatial and spatial not in {
            "complete_layer_coverage",
            "verified_absent_in_complete_layer",
            "declared_designations_only",
        }:
            return False
        return True

    applicable_statuses = {"legally_binding", "potentially_limiting"}
    applicable_rows = [
        row
        for row in constraint_coverage_rows
        if str(row.get("legal_status") or "") in applicable_statuses
    ]
    applicable_numeric_rows = [
        row for row in applicable_rows if _bool(row.get("numeric_known"))
    ]
    applicable_numeric_ids = {
        str(row.get("constraint_descriptor_id") or "")
        for row in applicable_numeric_rows
        if row.get("constraint_descriptor_id")
    }
    advisory_only_numeric = bool(
        not applicable_numeric_ids
        and any(
            str(row.get("legal_status") or "") in {"advisory", "analytical"}
            and _bool(row.get("numeric_known"))
            for row in constraint_coverage_rows
        )
    )
    if not applicable_numeric_ids:
        applicable_coverage_status = (
            "advisory_only_unavailable"
            if advisory_only_numeric
            else "unavailable"
        )
    elif len(applicable_numeric_rows) < len(applicable_rows) or not all(
        descriptor_complete(row) for row in applicable_numeric_rows
    ):
        applicable_coverage_status = "partial"
    else:
        applicable_coverage_status = "complete"
    numeric_constraint_layers = constraint_layers
    if not constraint_layers.empty and "constraint_descriptor_id" in constraint_layers:
        if numeric_descriptor_ids:
            numeric_constraint_layers = constraint_layers[
                constraint_layers["constraint_descriptor_id"].astype(str).isin(
                    numeric_descriptor_ids
                )
            ].copy()
    constraint_unions_by_status = {}
    if not numeric_constraint_layers.empty:
        for legal_status, group in numeric_constraint_layers.groupby("legal_status", dropna=False):
            geometries = [
                geom
                for geom in group.geometry.tolist()
                if geom is not None and not geom.is_empty
            ]
            if geometries:
                constraint_unions_by_status[str(legal_status or "unknown")] = shapely.union_all(
                    geometries
                )
    all_constraint_geometries = list(constraint_unions_by_status.values())
    all_constraint_union = (
        shapely.union_all(all_constraint_geometries) if all_constraint_geometries else None
    )
    applicable_layers = constraint_layers
    if not constraint_layers.empty and "constraint_descriptor_id" in constraint_layers:
        applicable_layers = constraint_layers[
            constraint_layers["constraint_descriptor_id"].astype(str).isin(
                applicable_numeric_ids
            )
        ].copy()
    applicable_geometries = [
        geom
        for geom in applicable_layers.geometry.tolist()
        if geom is not None and not geom.is_empty
    ] if not applicable_layers.empty else []
    applicable_constraint_union = (
        shapely.union_all(applicable_geometries) if applicable_geometries else None
    )
    # Phase 8A contextual observed density (not a statutory limit).
    density_context = []
    density_path = spatial_info["destination"] / "residential_density.csv"
    if density_path.is_file():
        for row in _read_csv_rows(density_path):
            metric = str(row.get("metric") or "")
            if metric in {
                "gross_grid_recorded_dwellings_per_gross_ha",
                "mapped_residential_footprint_coverage_pct",
            }:
                density_context.append(row)
    return {
        "inventory_rows": inventory_rows,
        "regulation_rows": regulation_rows,
        "document_rows": document_rows,
        "constraint_coverage_rows": constraint_coverage_rows,
        "constraint_intersection_rows": constraint_intersection_rows,
        "parcel_intersection_rows": parcel_intersection_rows,
        "coverage_by_descriptor": coverage_by_descriptor,
        "numeric_descriptor_ids": numeric_descriptor_ids,
        "applicable_numeric_descriptor_ids": applicable_numeric_ids,
        "applicable_coverage_status": applicable_coverage_status,
        "applicable_descriptor_count": len(applicable_rows),
        "applicable_numeric_descriptor_count": len(applicable_numeric_rows),
        "advisory_only_numeric_descriptors": advisory_only_numeric,
        "constraint_unions_by_status": constraint_unions_by_status,
        "all_constraint_union": all_constraint_union,
        "applicable_constraint_union": applicable_constraint_union,
        "plan_geometries": plan_geometries,
        "density_context": density_context,
    }


def _extract_area_tokens(text):
    return sorted({f"{a}.{b}" for a, b in AREA_ID_PATTERN.findall(str(text or ""))})


def _functional_use_class(code, name):
    norm_code = _normalise_text(code)
    norm_name = _normalise_text(name)
    combined = f"{norm_code} {norm_name}".strip()
    if norm_code in {x.casefold() for x in MIXED_USE_RESIDENTIAL_CODES} or any(
        marker in combined for marker in MIXED_USE_MARKERS
    ):
        return "mixed_use_residential"
    if any(marker in combined for marker in RESIDENTIAL_MARKERS):
        return "residential"
    if any(marker in combined for marker in ("smisene", "mixed_use", "mixed")):
        return "mixed_use_other"
    if not combined:
        return "unknown"
    return "non_residential"


def _regulation_scope(row, signature_counts):
    reg_type = _normalise_text(row.get("regulation_type"))
    signature = (
        str(row.get("plan_id") or ""),
        str(row.get("regulation_type") or ""),
        str(row.get("regulation_name") or ""),
        str(row.get("regulation_text") or ""),
        str(row.get("regulation_reference") or ""),
    )
    if "area_specific" in reg_type or "site_specific" in reg_type or "specific_area" in reg_type:
        return "area_specific_rule"
    if "functional" in reg_type or "general" in reg_type:
        return "general_functional_rule"
    if signature_counts.get(signature, 0) > 1:
        return "general_functional_rule"
    return "area_specific_rule"


def _prepare_regulation_index(regulation_rows):
    applicable = []
    for row in regulation_rows:
        if not _bool(row.get("applicable_as_of")):
            continue
        status = str(row.get("status") or "")
        if status in {STATUS_VALIDATED, "passed"}:
            validated = True
            limited = False
        elif status in {STATUS_LIMITED, "limited"}:
            validated = False
            limited = True
        else:
            continue
        enriched = dict(row)
        enriched["_row_validated"] = validated
        enriched["_row_limited"] = limited
        applicable.append(enriched)
    signature_counts = Counter(
        (
            str(row.get("plan_id") or ""),
            str(row.get("regulation_type") or ""),
            str(row.get("regulation_name") or ""),
            str(row.get("regulation_text") or ""),
            str(row.get("regulation_reference") or ""),
        )
        for row in applicable
    )
    by_plan_area = defaultdict(list)
    by_plan = defaultdict(list)
    for row in applicable:
        row["_scope"] = _regulation_scope(row, signature_counts)
        area_id = str(row.get("area_id") or "").strip()
        plan_id = str(row.get("plan_id") or "").strip()
        if not plan_id:
            continue
        if area_id:
            by_plan_area[(plan_id, area_id)].append(row)
        else:
            by_plan[plan_id].append(row)
    return by_plan_area, by_plan


def _resolve_area_regulations(row, plan_id, area_id, by_plan_area, by_plan):
    matches = list(by_plan.get(plan_id, [])) + list(
        by_plan_area.get((plan_id, area_id), [])
    )
    upstream_resolved_eligible = str(row.get("residential_eligible") or "unknown").strip().casefold()
    if upstream_resolved_eligible not in {"yes", "no", "conditional", "unknown"}:
        upstream_resolved_eligible = "unknown"
    upstream_resolved_status = str(row.get("residential_eligibility_status") or "")
    valid = []
    limited = []
    conflicts = []
    area_specific_rows = []
    all_ids = []
    valid_ids = []
    limited_ids = []
    scopes = set()
    conflict_status = "none"
    conditions_parts = []
    references = []
    area_specific_condition_types = set()
    for reg in matches:
        regulation_id = str(reg.get("regulation_id") or "")
        if regulation_id:
            all_ids.append(regulation_id)
        scope = reg.get("_scope") or "general_functional_rule"
        scopes.add(scope)
        if scope == "area_specific_rule":
            area_specific_rows.append(reg)
        row_conflict = False
        condition_text = str(reg.get("residential_eligibility_conditions") or "")
        condition_tokens = _extract_area_tokens(condition_text)
        if condition_tokens and area_id not in condition_tokens:
            row_conflict = True
        if scope == "area_specific_rule":
            rule_tokens = set()
            for field_name in (
                "regulation_text",
                "regulation_name",
                "regulation_reference",
                "residential_eligibility_conditions",
            ):
                rule_tokens.update(_extract_area_tokens(reg.get(field_name) or ""))
            if rule_tokens and area_id not in rule_tokens:
                row_conflict = True
        if row_conflict:
            conflicts.append(reg)
            conflict_status = "unresolved_identifier_discrepancy"
            continue
        if reg.get("_row_validated"):
            valid.append(reg)
            if regulation_id:
                valid_ids.append(regulation_id)
        else:
            limited.append(reg)
            if regulation_id:
                limited_ids.append(regulation_id)
        if condition_text:
            conditions_parts.append(condition_text)
        for field_name in ("regulation_reference", "page_reference"):
            value = str(reg.get(field_name) or "")
            if value:
                references.append(value)
        if scope == "area_specific_rule":
            reg_type = _normalise_text(reg.get("regulation_type"))
            reg_name = _normalise_text(reg.get("regulation_name"))
            area_specific_condition_types.add(reg_type or reg_name or "area_specific_rule")
    area_specific_present = bool(area_specific_rows)
    if conflict_status == "unresolved_identifier_discrepancy" and any(
        (reg.get("_scope") or "") == "area_specific_rule" for reg in conflicts
    ):
        area_specific_status = "unresolved_identifier_discrepancy"
    elif any(
        (reg.get("_scope") or "") == "area_specific_rule" for reg in valid
    ):
        area_specific_status = "verified_rule"
    elif any(
        (reg.get("_scope") or "") == "area_specific_rule" for reg in limited
    ):
        area_specific_status = "limited_rule_evidence_not_definitive"
    elif conflict_status == "unresolved_identifier_discrepancy":
        area_specific_status = "unresolved_identifier_discrepancy"
    else:
        area_specific_status = "not_supplied_unverified"

    def explicit_values(rows):
        return {
            str(reg.get("residential_eligible") or "")
            for reg in rows
            if str(reg.get("residential_eligibility_status") or "") == "explicit"
            and str(reg.get("residential_eligible") or "") in {"yes", "no", "conditional"}
        }

    valid_values = explicit_values(valid)
    limited_values = explicit_values(limited)
    upstream_definitive = upstream_resolved_status in {
        "explicit_from_regulation",
        "explicit_from_verified_regulation",
    }
    upstream_conflict = (
        "conflict" in upstream_resolved_status.casefold()
        or upstream_resolved_status
        in {
            "rejected",
            "unverified_no_applicable_regulation",
            "no_verified_applicable_regulation",
            "limited_regulation_evidence_not_definitive",
            "limited_regulation_evidence_only",
        }
    )
    declared_status = str(row.get("declared_residential_eligibility_status") or "").strip()
    declared_value = str(row.get("declared_residential_eligible") or "").strip().casefold()
    declared_conflict = (
        declared_status == "explicit"
        and declared_value in {"yes", "no", "conditional"}
        and declared_value != upstream_resolved_eligible
    )
    eligibility = "unknown"
    eligibility_status = upstream_resolved_status or "unknown"
    if upstream_conflict or upstream_resolved_eligible == "unknown":
        # Preserve upstream conflict/rejection/unknown status; never promote from rules.
        if "conflict" in upstream_resolved_status.casefold():
            eligibility_status = f"upstream_conflict_preserved:{upstream_resolved_status}"
        elif upstream_resolved_status:
            eligibility_status = f"upstream_unknown_preserved:{upstream_resolved_status}"
        else:
            eligibility_status = "upstream_unknown_preserved"
    elif declared_conflict:
        # Preserve both original declared and upstream resolved values; never
        # let a regulation adapter silently override an explicit conflict.
        eligibility_status = "declared_upstream_residential_eligibility_conflict_preserved"
    elif not upstream_definitive:
        eligibility_status = f"upstream_status_not_definitive:{upstream_resolved_status or 'missing'}"
    elif len(valid_values) > 1:
        eligibility = "unknown"
        eligibility_status = "conflicting_verified_regulations"
    elif len(valid_values) == 1:
        value = next(iter(valid_values))
        if value != upstream_resolved_eligible:
            eligibility = "unknown"
            eligibility_status = "upstream_regulation_resolution_conflict_preserved"
        else:
            eligibility = value
            eligibility_status = "explicit_from_verified_regulation"
    else:
        eligibility = "unknown"
        if limited_values or limited:
            eligibility_status = "limited_regulation_evidence_not_definitive"
        elif conflicts:
            eligibility_status = "unverified_regulation_identifier_conflict"
        else:
            eligibility_status = "no_verified_applicable_regulation"

    if conflict_status == "unresolved_identifier_discrepancy":
        rule_conditionality_status = "conditional_on_unresolved_area_specific_rules"
    elif limited:
        rule_conditionality_status = "conditional_on_limited_regulation_evidence"
    elif area_specific_status == "verified_rule":
        rule_conditionality_status = "conditional_on_unmodelled_area_specific_conditions"
    elif area_specific_status == "not_supplied_unverified":
        rule_conditionality_status = "conditional_on_unverified_area_specific_coverage"
    else:
        rule_conditionality_status = "verified_general_functional_eligibility"

    if conflicts and (valid or limited):
        regulation_status = "present_with_limitations"
    elif conflicts and not (valid or limited):
        regulation_status = "missing_or_unresolved"
    elif valid:
        regulation_status = "present_with_limitations" if limited else "present"
    elif limited:
        regulation_status = "limited_evidence_only"
    else:
        regulation_status = "missing"
    refs = list(dict.fromkeys(references))
    return {
        "matches": matches,
        "valid_regulations": valid,
        "limited_regulations": limited,
        "conflict_regulations": conflicts,
        "regulation_count": len(matches),
        "applicable_regulation_count": len(valid),
        "validated_regulation_count": len(valid),
        "limited_regulation_count": len(limited),
        "valid_regulation_ids": ";".join(sorted(set(valid_ids))),
        "limited_regulation_ids": ";".join(sorted(set(limited_ids))),
        "all_regulation_ids": ";".join(sorted(set(all_ids))),
        "regulation_scopes": ";".join(sorted(scopes)),
        "area_specific_regulation_present": area_specific_present,
        "area_specific_regulation_status": area_specific_status,
        "area_specific_regulation_coverage_status": area_specific_status,
        "area_specific_condition_types": ";".join(sorted(area_specific_condition_types)),
        "regulation_identifier_conflict_status": conflict_status,
        "regulation_status": regulation_status,
        "regulation_reference": " | ".join(refs),
        "residential_eligibility_conditions": " | ".join(dict.fromkeys(conditions_parts)),
        "eligible": eligibility,
        "eligibility_status": eligibility_status,
        "residential_eligibility_evidence_status": eligibility_status,
        "regulation_limited_evidence_present": bool(limited),
        "rule_conditionality_status": rule_conditionality_status,
        "upstream_resolved_residential_eligible": upstream_resolved_eligible,
        "upstream_resolved_residential_eligibility_status": upstream_resolved_status,
        "declared_residential_eligible": (
            row.get("declared_residential_eligible")
            if row.get("declared_residential_eligible") not in (None, "")
            else upstream_resolved_eligible
        ),
        "declared_residential_eligibility_status": (
            row.get("declared_residential_eligibility_status")
            if row.get("declared_residential_eligibility_status") not in (None, "")
            else upstream_resolved_status
        ),
    }


def _opportunity_classification(row, reg_info, functional_class):
    analysis_included = _bool(row.get("analysis_included"))
    plan_status = str(row.get("plan_status") or "")
    area_type = str(row.get("area_type") or "unknown").strip().casefold() or "unknown"
    eligibility = reg_info["eligible"]
    if not analysis_included or plan_status != "effective":
        return "excluded_not_effective_plan", False, "plan_version_not_effective_or_excluded"
    if (
        reg_info.get("regulation_identifier_conflict_status")
        == "unresolved_identifier_discrepancy"
        and not reg_info.get("valid_regulations")
    ):
        return "unknown_residential_eligibility", False, "unresolved_regulation_identifier_discrepancy"
    if eligibility == "unknown":
        reason = "eligibility_not_verified"
        status = str(reg_info.get("eligibility_status") or "")
        if "limited_regulation" in status:
            reason = "limited_regulation_evidence_not_definitive"
        elif "conflict" in status:
            reason = "upstream_or_regulation_conflict_preserved"
        elif "upstream_status_not_definitive" in status:
            reason = "upstream_eligibility_status_not_definitive"
        elif reg_info.get("regulation_status") in {"missing", "missing_or_unresolved"}:
            reason = "missing_or_unverified_regulation"
        return "unknown_residential_eligibility", False, reason
    if eligibility == "no":
        return "not_residential_eligible", False, "regulation_prohibits_residential_use"
    if eligibility == "conditional":
        return "conditional_restriction_not_modelled", False, "conditional_or_exception_residential_eligibility_not_modelled"
    const_eligibility_basis = (
        "verified_general_functional_eligibility_only"
        if reg_info.get("rule_conditionality_status")
        in {
            "conditional_on_unresolved_area_specific_rules",
            "conditional_on_unverified_area_specific_coverage",
            "conditional_on_unmodelled_area_specific_conditions",
            "conditional_on_limited_regulation_evidence",
        }
        else "verified_residential_eligibility"
    )
    if area_type == "stabilized":
        return "existing_stabilized_residential", False, "existing_stabilized_not_additional_capacity"
    if area_type == "reserve":
        return "territorial_reserve", False, "territorial_reserve_not_quantified_development"
    if area_type == "development":
        return "designated_development", True, const_eligibility_basis
    if area_type == "redevelopment":
        return "redevelopment_transformation", True, const_eligibility_basis
    if area_type in {"other", "unknown"} and functional_class == "mixed_use_residential":
        return (
            "mixed_use_unknown_stage",
            False,
            "mixed_use_requires_verified_development_or_redevelopment_designation",
        )
    return "other_residential_designation", False, "area_stage_or_designation_not_identified_as_development"


def _allocate_unique_capacity_geometries(inventory_rows, plan_geometries):
    candidates = [row for row in inventory_rows if row.get("_capacity_relevant")]
    candidates.sort(key=lambda row: (str(row.get("plan_id") or ""), str(row.get("area_id") or "")))
    previous = GeometryCollection()
    for row in candidates:
        key = (str(row.get("plan_id") or ""), str(row.get("area_id") or ""))
        geom = plan_geometries.get(key)
        if geom is None or geom.is_empty:
            row["_geometry_missing"] = True
            row["geometry_available"] = False
            row["capacity_geometry_status"] = "missing_effective_plan_geometry"
            row["_unique_geometry"] = None
            row["_overlap_excluded_area_m2"] = None
            row["_unique_allocated_area_m2"] = None
            row["unique_allocated_area_m2"] = None
            row["overlap_excluded_area_m2"] = None
            continue
        row["_geometry_missing"] = False
        row["geometry_available"] = True
        unique = geom if previous.is_empty else geom.difference(previous)
        if unique is None or unique.is_empty:
            unique = GeometryCollection()
        unique = _polygonal(unique)
        if unique is None:
            unique = GeometryCollection()
        unique_area = float(unique.area)
        overlap_excluded = max(0.0, float(geom.area) - unique_area)
        row["_unique_geometry"] = unique if unique_area > SLIVER_M2 else None
        row["_unique_allocated_area_m2"] = unique_area if unique_area > SLIVER_M2 else 0.0
        row["_overlap_excluded_area_m2"] = overlap_excluded
        row["unique_allocated_area_m2"] = (
            unique_area if unique_area > SLIVER_M2 else 0.0
        )
        row["overlap_excluded_area_m2"] = overlap_excluded
        row["capacity_geometry_status"] = (
            "available_unique_geometry"
            if unique_area > SLIVER_M2
            else "fully_overlapped_by_other_capacity_area"
        )
        if unique_area > SLIVER_M2:
            previous = previous.union(geom)
    for row in inventory_rows:
        if row.get("_capacity_relevant"):
            continue
        key = (str(row.get("plan_id") or ""), str(row.get("area_id") or ""))
        geom = plan_geometries.get(key)
        row["_geometry_missing"] = geom is None or geom.is_empty
        row["geometry_available"] = not row["_geometry_missing"]
        row["capacity_geometry_status"] = (
            "available_original_geometry"
            if row["_geometry_missing"] is False
            else "missing_effective_plan_geometry"
        )
    return inventory_rows


def _allocate_existing_dwellings(inventory_rows, upstream):
    point_status = upstream.get("point_data_status", "unavailable")
    points = upstream.get("building_points")
    assigned_ids = set()
    assignment_counts = {}
    assigned_dwelling_sum = 0.0
    missing_attribute_count = 0
    missing_geometry_count = 0
    duplicate_building_id_count = 0
    boundary_tie_break_count = 0
    unassigned_residential_count = 0
    area_stats = {
        (str(row.get("plan_id")), str(row.get("area_id"))): {
            "observed": 0.0,
            "missing_attributes": 0,
            "assigned_ids": set(),
            "boundary_tie_breaks": 0,
            "status": "unavailable" if point_status == "unavailable" else "complete",
        }
        for row in inventory_rows
    }
    for row in inventory_rows:
        row["existing_dwelling_count_observed"] = None
        row["existing_dwelling_count"] = None
        row["existing_dwelling_count_lower_bound"] = None
        row["existing_dwelling_count_upper_bound"] = None
        row["existing_dwelling_missing_attribute_count"] = None
        row["existing_dwelling_missing_geometry_count"] = missing_geometry_count
        row["existing_dwelling_data_status"] = (
            "unavailable" if point_status == "unavailable" else "partial"
        )
        row["existing_dwelling_assignment_rule"] = (
            "global_building_id_interior_then_boundary_lexicographic_tie_break"
        )
        row["existing_assigned_building_count"] = None
        row["existing_dwelling_boundary_tie_break_count"] = 0
    if point_status == "unavailable":
        return inventory_rows, {
            "assigned_building_count": 0,
            "assigned_dwelling_count": None,
            "capacity_relevant_assigned_building_count": None,
            "capacity_relevant_assigned_dwelling_count": None,
            "missing_attribute_building_count": None,
            "missing_geometry_point_count": None,
            "duplicate_building_id_count": None,
            "boundary_tie_break_assignment_count": None,
            "unassigned_residential_building_count": None,
            "assignment_reconciled": False,
            "point_data_status": point_status,
        }
    candidate_rows = sorted(
        [row for row in inventory_rows if row.get("_capacity_relevant")],
        key=lambda row: (str(row.get("plan_id") or ""), str(row.get("area_id") or "")),
    )
    other_rows = sorted(
        [
            row
            for row in inventory_rows
            if not row.get("_capacity_relevant")
            and _bool(row.get("analysis_included"))
            and str(row.get("plan_status") or "") == "effective"
        ],
        key=lambda row: (str(row.get("plan_id") or ""), str(row.get("area_id") or "")),
    )

    def row_geometry(row):
        return row.get("_unique_geometry") if row.get("_capacity_relevant") else row.get("_geometry")

    residential_rows = []
    if points is not None and not points.empty:
        for position, point_row in enumerate(points.itertuples(index=False)):
            point = point_row.geometry
            residential_type = _plain(getattr(point_row, "residential_type", None))
            if point is None or getattr(point, "is_empty", True):
                missing_geometry_count += 1
                continue
            if residential_type in (None, ""):
                continue
            building_id = str(getattr(point_row, "building_id", "") or "")
            if not building_id:
                building_id = f"missing-building-id-{position}"
            residential_rows.append(
                {
                    "building_id": building_id,
                    "point": point,
                    "dwelling_count": _number(getattr(point_row, "dwelling_count", None)),
                }
            )
    id_counts = Counter(item["building_id"] for item in residential_rows)
    duplicate_building_id_count = sum(
        1 for count in id_counts.values() if count > 1
    )
    for item in sorted(residential_rows, key=lambda value: value["building_id"]):
        if id_counts[item["building_id"]] > 1:
            continue
        point = item["point"]
        chosen_row = None
        chosen_rule = "unassigned_outside_effective_areas"
        candidate_boundary_hits = []
        for row in candidate_rows:
            geometry = row.get("_unique_geometry")
            if geometry is None or geometry.is_empty:
                continue
            if geometry.contains(point):
                chosen_row = row
                chosen_rule = "strict_interior_contains"
                break
            if geometry.covers(point):
                candidate_boundary_hits.append(row)
        if chosen_row is None and candidate_boundary_hits:
            chosen_row = candidate_boundary_hits[0]
            chosen_rule = "shared_boundary_lexicographic_tie_break"
            if len(candidate_boundary_hits) > 1:
                boundary_tie_break_count += 1
        if chosen_row is None:
            other_boundary_hits = []
            for row in other_rows:
                geometry = row_geometry(row)
                if geometry is None or geometry.is_empty:
                    continue
                if geometry.contains(point):
                    chosen_row = row
                    chosen_rule = "strict_interior_contains_non_capacity_area"
                    break
                if geometry.covers(point):
                    other_boundary_hits.append(row)
            if chosen_row is None and other_boundary_hits:
                chosen_row = other_boundary_hits[0]
                chosen_rule = "shared_boundary_lexicographic_tie_break_non_capacity_area"
        if chosen_row is None:
            unassigned_residential_count += 1
            continue
        key = (str(chosen_row.get("plan_id")), str(chosen_row.get("area_id")))
        stats = area_stats[key]
        building_id = item["building_id"]
        if building_id in assigned_ids:
            continue
        assigned_ids.add(building_id)
        assignment_counts[key] = assignment_counts.get(key, 0) + 1
        stats["assigned_ids"].add(building_id)
        stats["observed"] += max(0.0, item["dwelling_count"] or 0.0)
        if item["dwelling_count"] is None or item["dwelling_count"] < 0:
            stats["missing_attributes"] += 1
            missing_attribute_count += 1
        else:
            assigned_dwelling_sum += item["dwelling_count"]
        if chosen_rule.startswith("shared_boundary"):
            stats["boundary_tie_breaks"] += 1
    observed_total = 0.0
    missing_area_geometry_keys = {
        (str(row.get("plan_id")), str(row.get("area_id")))
        for row in inventory_rows
        if _bool(row.get("_geometry_missing"))
    }
    for row in inventory_rows:
        key = (str(row.get("plan_id")), str(row.get("area_id")))
        stats = area_stats[key]
        observed = int(round(stats["observed"]))
        status = "complete"
        if point_status == "unavailable":
            status = "unavailable"
        elif missing_geometry_count > 0:
            status = "partial_missing_point_geometry"
        elif duplicate_building_id_count > 0:
            status = "partial_duplicate_building_ids"
        elif stats["missing_attributes"] > 0:
            status = "partial_missing_dwelling_attributes"
        elif point_status == "available":
            status = "partial_point_coverage_available_only"
        elif point_status == "complete":
            status = "complete"
        else:
            status = "partial_point_coverage"
        if key in missing_area_geometry_keys:
            # Without effective plan geometry, existing stock on the area is
            # unknown, never observed zero with complete status/upper bound.
            row["existing_dwelling_count_observed"] = None
            row["existing_dwelling_count"] = None
            row["existing_dwelling_count_lower_bound"] = None
            row["existing_dwelling_count_upper_bound"] = None
            row["existing_dwelling_missing_attribute_count"] = None
            row["existing_dwelling_missing_geometry_count"] = missing_geometry_count
            row["existing_dwelling_data_status"] = "unavailable_missing_area_geometry"
            row["existing_dwelling_boundary_tie_break_count"] = None
            row["_assigned_building_count"] = None
            row["existing_assigned_building_count"] = None
            continue
        observed_total += stats["observed"]
        row["existing_dwelling_count_observed"] = observed
        row["existing_dwelling_count"] = observed
        row["existing_dwelling_count_lower_bound"] = observed
        row["existing_dwelling_count_upper_bound"] = (
            observed if status == "complete" else None
        )
        row["existing_dwelling_missing_attribute_count"] = int(
            stats["missing_attributes"]
        )
        row["existing_dwelling_missing_geometry_count"] = missing_geometry_count
        row["existing_dwelling_data_status"] = status
        row["existing_dwelling_boundary_tie_break_count"] = int(
            stats["boundary_tie_breaks"]
        )
        row["_assigned_building_count"] = len(stats["assigned_ids"])
        row["existing_assigned_building_count"] = len(stats["assigned_ids"])
    assigned_count = sum(len(stats["assigned_ids"]) for stats in area_stats.values())
    capacity_relevant_keys = {
        (str(row.get("plan_id")), str(row.get("area_id"))) for row in candidate_rows
    } - missing_area_geometry_keys
    capacity_assigned_ids = sum(
        len(stats["assigned_ids"])
        for key, stats in area_stats.items()
        if key in capacity_relevant_keys
    )
    capacity_observed_total = sum(
        stats["observed"]
        for key, stats in area_stats.items()
        if key in capacity_relevant_keys
    )
    reconciled = (
        len(assigned_ids) == assigned_count
        and round(observed_total, 6) == round(assigned_dwelling_sum, 6)
        and capacity_assigned_ids <= assigned_count
        and capacity_observed_total <= observed_total + 1e-6
    )
    return inventory_rows, {
        "assigned_building_count": len(assigned_ids),
        "assigned_dwelling_count": int(round(assigned_dwelling_sum)),
        "capacity_relevant_assigned_building_count": capacity_assigned_ids,
        "capacity_relevant_assigned_dwelling_count": int(round(capacity_observed_total)),
        "missing_attribute_building_count": missing_attribute_count,
        "missing_geometry_point_count": missing_geometry_count,
        "duplicate_building_id_count": duplicate_building_id_count,
        "boundary_tie_break_assignment_count": boundary_tie_break_count,
        "unassigned_residential_building_count": unassigned_residential_count,
        "assignment_reconciled": bool(reconciled),
        "point_data_status": point_status,
    }


def _prepare_inventory(
    planning_info,
    spatial_info,
    planning_data,
    issues,
):
    code = str(planning_info["municipality"]["code"])
    by_plan_area, by_plan = _prepare_regulation_index(planning_data["regulation_rows"])
    review_by_area = defaultdict(list)
    review = (planning_info.get("validation") or {}).get("regulation_citation_review") or {}
    if review.get("consumable"):
        for item in review["assertions"]:
            if item["capacity_scope_matched"]:
                review_by_area[(item["plan_id"], item["area_id"])].append(item)
    plan_geoms = planning_data["plan_geometries"]
    rows = []
    seen_keys = Counter()
    for raw in planning_data["inventory_rows"]:
        row = dict(raw)
        plan_id = str(row.get("plan_id") or "")
        area_id = str(row.get("area_id") or "")
        if not plan_id or not area_id:
            _issue(
                code,
                issues,
                "inventory_missing_identifier_quarantined",
                layer="residential_area_inventory",
                source_id="spatial_planning_run",
                status=STATUS_REJECTED,
                detail="Planning inventory row lacks plan_id or area_id; excluded from capacity",
            )
            continue
        key = (plan_id, area_id)
        seen_keys[key] += 1
        if seen_keys[key] > 1:
            _issue(
                code,
                issues,
                "inventory_duplicate_identifier_quarantined",
                layer="residential_area_inventory",
                source_id="spatial_planning_run",
                status=STATUS_REJECTED,
                detail=f"Duplicate planning inventory key {key} quarantined",
                plan_id=plan_id,
                area_id=area_id,
            )
            continue
        reg_info = _resolve_area_regulations(
            row, plan_id, area_id, by_plan_area, by_plan
        )
        functional_class = _functional_use_class(
            row.get("functional_use_code"), row.get("functional_use")
        )
        opportunity_type, capacity_relevant, eligibility_reason = _opportunity_classification(
            row, reg_info, functional_class
        )
        geom = plan_geoms.get(key)
        gross = _number(row.get("gross_area_m2"))
        original_declared_eligible = reg_info.get("declared_residential_eligible")
        original_declared_status = reg_info.get(
            "declared_residential_eligibility_status"
        )
        row.update(
            {
                "municipality_code": code,
                "municipality_name": planning_info["municipality"].get("name"),
                "functional_use_class": functional_class,
                "mixed_use_residential": functional_class == "mixed_use_residential",
                "mixed_use_permitting_residential": (
                    functional_class == "mixed_use_residential"
                    and reg_info["eligible"] == "yes"
                ),
                "residential_eligible": reg_info["eligible"],
                "residential_eligibility_status": reg_info["eligibility_status"],
                "declared_residential_eligible": original_declared_eligible,
                "declared_residential_eligibility_status": original_declared_status,
                "upstream_resolved_residential_eligible": reg_info[
                    "upstream_resolved_residential_eligible"
                ],
                "upstream_resolved_residential_eligibility_status": reg_info[
                    "upstream_resolved_residential_eligibility_status"
                ],
                "residential_eligibility_evidence_status": reg_info[
                    "residential_eligibility_evidence_status"
                ],
                "regulation_limited_evidence_present": reg_info[
                    "regulation_limited_evidence_present"
                ],
                "rule_conditionality_status": reg_info[
                    "rule_conditionality_status"
                ],
                "regulation_count": reg_info["regulation_count"],
                "applicable_regulation_count": reg_info["applicable_regulation_count"],
                "regulation_status": reg_info["regulation_status"],
                "regulation_ids": reg_info["all_regulation_ids"],
                "valid_regulation_ids": reg_info["valid_regulation_ids"],
                "regulation_scopes": reg_info["regulation_scopes"],
                "area_specific_regulation_present": reg_info[
                    "area_specific_regulation_present"
                ],
                "area_specific_regulation_status": reg_info[
                    "area_specific_regulation_status"
                ],
                "area_specific_regulation_coverage_status": reg_info[
                    "area_specific_regulation_coverage_status"
                ],
                "area_specific_condition_types": reg_info[
                    "area_specific_condition_types"
                ],
                "regulation_identifier_conflict_status": reg_info[
                    "regulation_identifier_conflict_status"
                ],
                "regulation_reference": reg_info["regulation_reference"],
                "residential_eligibility_conditions": reg_info[
                    "residential_eligibility_conditions"
                ],
                "residential_opportunity_type": opportunity_type,
                "capacity_relevant": capacity_relevant,
                "capacity_eligibility_status": (
                    "eligible_conditional_capacity"
                    if capacity_relevant
                    else "not_eligible_for_additional_capacity"
                ),
                "capacity_eligibility_reason": eligibility_reason,
                "combined_constraint_coverage_status": (
                    row.get("combined_constraint_coverage_status")
                    or row.get("constraint_coverage_status")
                ),
                "applicable_constraint_coverage_status": planning_data.get(
                    "applicable_coverage_status"
                ),
                "gross_area_m2": gross,
                "unique_allocated_area_m2": None,
                "overlap_excluded_area_m2": None,
                "_capacity_relevant": capacity_relevant,
                "_regulations": reg_info,
                "_citation_assertions": review_by_area.get(key, []),
                "_geometry": geom,
                "_effective_date": str(row.get("effective_date") or ""),
            }
        )
        rows.append(row)
    _allocate_unique_capacity_geometries(rows, plan_geoms)
    rows, assignment_summary = _allocate_existing_dwellings(rows, spatial_info)
    planning_data["existing_assignment_summary"] = assignment_summary
    if assignment_summary.get("point_data_status") != "unavailable" and not assignment_summary.get(
        "assignment_reconciled", False
    ):
        _issue(
            code,
            issues,
            "existing_dwelling_assignment_reconciliation_failed",
            layer="existing_dwellings",
            source_id="spatial_8a_run",
            status=STATUS_REJECTED,
            detail="Global existing-dwelling building assignment reconciliation failed",
        )
    return rows


def _sentence_matches(text, pattern, *, split_numbered=True):
    if not text:
        return []
    normalized = re.sub(r"\s+", " ", str(text)).strip()
    splitter = (
        r"(?<=[.!?])\s+(?=[A-ZČŠŽŘÁÉÍÓÚŮĎŤŇ(0-9])|\s+(?=\d+\.\s)"
        if split_numbered
        else r"(?<=[.!?])\s+(?=[A-ZČŠŽŘÁÉÍÓÚŮĎŤŇ(0-9])"
    )
    sentences = re.split(splitter, normalized)
    matches = []
    for sentence in sentences:
        sentence = sentence.strip()
        if sentence and re.search(pattern, sentence, re.I):
            matches.append(sentence)
    return matches


def _build_development_conditions(inventory_rows, planning_data, issues):
    code = str(
        inventory_rows[0].get("municipality_code")
        if inventory_rows
        else ""
    )
    intersections_by_area = defaultdict(list)
    for row in planning_data["constraint_intersection_rows"]:
        key = (str(row.get("plan_id") or ""), str(row.get("area_id") or ""))
        value = _number(row.get("intersection_area_m2"))
        if value is not None and value > SLIVER_M2:
            intersections_by_area[key].append(row)
    parcel_by_area = defaultdict(list)
    for row in planning_data["parcel_intersection_rows"]:
        key = (str(row.get("plan_id") or ""), str(row.get("area_id") or ""))
        parcel_by_area[key].append(row)
    coverage_by_descriptor = planning_data["coverage_by_descriptor"]
    included_types = {
        "designated_development",
        "redevelopment_transformation",
        "mixed_use_residential",
        "territorial_reserve",
        "unknown_residential_eligibility",
        "conditional_restriction_not_modelled",
        "other_residential_designation",
        "mixed_use_unknown_stage",
    }
    rows = []
    family_labels = {
        "flood": "flood_constraint_overlay",
        "soil": "agricultural_soil_protection_overlay",
        "nature": "environmental_nature_constraint_overlay",
        "water_protection": "water_protection_constraint_overlay",
        "water": "water_protection_constraint_overlay",
        "forest": "forest_land_constraint_overlay",
        "infrastructure": "infrastructure_constraint_overlay",
    }
    for area in inventory_rows:
        if area.get("residential_opportunity_type") not in included_types:
            continue
        plan_id = str(area.get("plan_id") or "")
        area_id = str(area.get("area_id") or "")
        key = (plan_id, area_id)
        reg_info = area.get("_regulations") or {}
        variants = []
        if reg_info.get("regulation_identifier_conflict_status") == "unresolved_identifier_discrepancy":
            conflict_text = str(area.get("residential_eligibility_conditions") or "")
            variants.append(
                {
                    "condition_type": "unresolved_identifier_discrepancy",
                    "condition_status": "unverified_quarantined",
                    "condition_scope": "unresolved_area_specific_rule",
                    "condition_text": (
                        "Linked regulation references an area identifier inconsistent with "
                        f"{area_id}; area-specific rule/conditions not applied"
                        + (f": {conflict_text}" if conflict_text else "")
                    ),
                    "source_basis": "plan_regulations.csv",
                    "source_document": str(area.get("regulation_reference") or ""),
                    "condition_identifier": str(area.get("valid_regulation_ids") or ""),
                    "source_reference": str(area.get("regulation_reference") or ""),
                    "regulation_id": str(area.get("valid_regulation_ids") or ""),
                    "page_reference": "",
                    "constraint_descriptor_ids": "",
                    "quantity": None,
                    "unit": None,
                    "verification_note": "Unresolved PDF/GIS identifier discrepancy; rule quarantined and not silently reassigned.",
                    "limitations": "Regulation identifier conflict unresolved.",
                    "status": STATUS_LIMITED,
                }
            )
        seen_sentence_keys = set()
        regulation_entries = [
            (reg, True) for reg in (reg_info.get("valid_regulations") or [])
        ] + [
            (reg, False) for reg in (reg_info.get("limited_regulations") or [])
        ]
        for reg, reg_validated in regulation_entries:
            reg_scope = str(reg.get("_scope") or "general_functional_rule")
            reg_condition_status = (
                "verified_regulatory_text"
                if reg_validated
                else "limited_regulatory_evidence_not_definitive"
            )
            reg_source_document = str(
                reg.get("source_reference")
                or reg.get("regulation_reference")
                or "plan_regulations.csv"
            )
            reg_identifier = str(reg.get("regulation_id") or "")
            if reg_scope == "area_specific_rule":
                reg_type = str(reg.get("regulation_type") or "area_specific_rule").strip()
                variants.append(
                    {
                        "condition_type": reg_type,
                        "condition_status": reg_condition_status,
                        "condition_text": str(reg.get("regulation_text") or ""),
                        "condition_scope": "area_specific",
                        "source_basis": "plan_regulations.csv:area_specific_rule",
                        "source_document": reg_source_document,
                        "condition_identifier": reg_identifier,
                        "source_reference": str(reg.get("regulation_reference") or ""),
                        "regulation_id": reg_identifier,
                        "page_reference": str(reg.get("page_reference") or ""),
                        "constraint_descriptor_ids": "",
                        "quantity": None,
                        "unit": None,
                        "verification_note": (
                            "Verbatim area-specific regulation/condition linked by exact plan and "
                            "area ID with document/page scope; prerequisite fulfilment and legal "
                            "satisfaction are not verified and numeric capacity does not claim compliance."
                        ),
                        "limitations": (
                            "Verified regulatory condition text only; not evidence of fulfilled "
                            "agreement/study/sequencing/infrastructure condition or permit compliance."
                        ),
                        "status": STATUS_LIMITED,
                    }
                )
            condition_text_raw = str(reg.get("residential_eligibility_conditions") or "").strip()
            if condition_text_raw:
                condition_scope = str(reg.get("_scope") or "general_functional_rule")
                condition_tokens = _extract_area_tokens(condition_text_raw)
                condition_is_area_specific = (
                    condition_scope == "area_specific_rule"
                    or (condition_tokens and area_id in condition_tokens)
                )
                variants.append(
                    {
                        "condition_type": (
                            "area_specific_regulation_condition"
                            if condition_is_area_specific
                            else "general_functional_rule_condition"
                        ),
                        "condition_status": reg_condition_status,
                        "condition_text": condition_text_raw,
                        "condition_scope": (
                            "area_specific"
                            if condition_is_area_specific
                            else "general_functional"
                        ),
                        "source_basis": "plan_regulations.csv",
                        "source_document": reg_source_document,
                        "condition_identifier": reg_identifier,
                        "source_reference": str(reg.get("regulation_reference") or ""),
                        "regulation_id": reg_identifier,
                        "page_reference": str(reg.get("page_reference") or ""),
                        "constraint_descriptor_ids": "",
                        "quantity": None,
                        "unit": None,
                        "verification_note": "Verbatim condition from linked regulation; fulfilment/satisfaction not verified.",
                        "limitations": "Regulatory condition text only; prerequisite fulfilment and permission status unknown.",
                        "status": STATUS_LIMITED,
                    }
                )
            text = str(reg.get("regulation_text") or "")
            for condition_type, pattern in REGULATORY_CONDITION_PATTERNS.items():
                matches = _sentence_matches(
                    text,
                    pattern,
                    split_numbered=condition_type != "spatial_restriction_text",
                )
                kept = 0
                for sentence in matches:
                    signature = (condition_type, sentence)
                    if signature in seen_sentence_keys:
                        continue
                    seen_sentence_keys.add(signature)
                    variants.append(
                        {
                            "condition_type": condition_type,
                            "condition_status": reg_condition_status,
                            "condition_text": sentence,
                            "condition_scope": (
                                "area_specific"
                                if reg_scope == "area_specific_rule"
                                else "general_functional"
                            ),
                            "source_basis": "plan_regulations.csv:regulation_text",
                            "source_document": reg_source_document,
                            "condition_identifier": reg_identifier,
                            "source_reference": str(reg.get("regulation_reference") or ""),
                            "regulation_id": reg_identifier,
                            "page_reference": str(reg.get("page_reference") or ""),
                            "constraint_descriptor_ids": "",
                            "quantity": None,
                            "unit": None,
                            "verification_note": "Verbatim regulatory text reference; not evidence of fulfilled prerequisite or permit.",
                            "limitations": "Regulation text reference; no ownership, network capacity, economic viability or construction readiness inferred.",
                            "status": STATUS_LIMITED,
                        }
                    )
                    kept += 1
                    if kept >= 2:
                        break
        # Constraint overlay conditions from validated spatial-planning intersections.
        for inter in intersections_by_area.get(key, []):
            descriptor_id = str(inter.get("constraint_descriptor_id") or "")
            coverage = coverage_by_descriptor.get(descriptor_id) or {}
            if coverage and not _bool(coverage.get("numeric_known")):
                continue
            family = str(inter.get("constraint_family") or "")
            condition_type = family_labels.get(family, "spatial_constraint_overlay")
            quantity = _number(inter.get("intersection_area_m2"))
            variants.append(
                {
                    "condition_type": condition_type,
                    "condition_status": "verified_constraint_overlay",
                    "condition_text": (
                        f"Overlay intersection with {inter.get('constraint_layer_name') or family} "
                        f"({inter.get('legal_status') or 'unknown'}; "
                        f"{inter.get('designation_status') or 'unspecified'})"
                    ),
                    "condition_scope": "constraint_overlay",
                    "source_basis": "planning_constraint_intersections.csv",
                    "source_document": "spatial-planning constraint layers",
                    "condition_identifier": descriptor_id,
                    "source_reference": descriptor_id,
                    "regulation_id": "",
                    "page_reference": "",
                    "constraint_descriptor_ids": descriptor_id,
                    "quantity": quantity,
                    "unit": "m2",
                    "verification_note": "Verified spatial overlay intersection; not a standalone legal prohibition or permit decision.",
                    "limitations": str(inter.get("limitations") or ""),
                    "status": str(inter.get("status") or STATUS_LIMITED),
                }
            )
        # Registered agricultural land category context (not a legal constraint or land availability).
        parcel_rows = parcel_by_area.get(key, [])
        agricultural_codes = {"2", "3", "4", "5", "6", "7"}
        agricultural_area = sum(
            _number(row.get("intersection_area_m2")) or 0.0
            for row in parcel_rows
            if str(row.get("category_code") or "").strip() in agricultural_codes
        )
        if agricultural_area > SLIVER_M2:
            variants.append(
                {
                    "condition_type": "contextual_registered_agricultural_land",
                    "condition_status": "contextual_registered_land_category_not_legal_constraint",
                    "condition_text": "Registered cadastral agricultural parcel categories intersect the plan area",
                    "condition_scope": "contextual_registered_land_category",
                    "source_basis": "plan_parcel_intersections.csv",
                    "source_document": "phase 8A validated parcel inventory",
                    "condition_identifier": "",
                    "source_reference": "registered_land_category",
                    "regulation_id": "",
                    "page_reference": "",
                    "constraint_descriptor_ids": "",
                    "quantity": agricultural_area,
                    "unit": "m2",
                    "verification_note": "Registered land category is not physical land cover, land use, ownership or available development land.",
                    "limitations": "Parcel structure context only; parcels without mapped buildings are not treated as automatically available.",
                    "status": STATUS_LIMITED,
                }
            )
        for item in variants:
            item.setdefault("condition_scope", "general_functional")
            item.setdefault(
                "source_document", str(item.get("source_reference") or "")
            )
            item.setdefault(
                "condition_identifier",
                str(
                    item.get("regulation_id")
                    or item.get("constraint_descriptor_ids")
                    or ""
                ),
            )
            item.update(
                {
                    "municipality_code": area.get("municipality_code") or code,
                    "plan_id": plan_id,
                    "area_id": area_id,
                    "area_name": area.get("area_name"),
                }
            )
            rows.append(item)
    rows.sort(
        key=lambda row: (
            str(row.get("plan_id") or ""),
            str(row.get("area_id") or ""),
            str(row.get("condition_type") or ""),
            str(row.get("condition_text") or ""),
            str(row.get("regulation_id") or ""),
            str(row.get("constraint_descriptor_ids") or ""),
        )
    )
    for index, row in enumerate(rows, start=1):
        row["condition_id"] = f"COND-{index:05d}"
    return rows


def _footprint_union_for_geometry(geometry, upstream):
    footprints = upstream.get("building_footprints")
    if footprints is None or footprints.empty or geometry is None or geometry.is_empty:
        return GeometryCollection()
    tree = upstream.get("_building_footprints_tree")
    positions = (
        sorted(int(value) for value in tree.query(geometry, predicate="intersects"))
        if tree is not None
        else range(len(footprints))
    )
    geoms = []
    for position in positions:
        row = footprints.iloc[position]
        footprint = row.geometry
        if footprint is not None and not footprint.is_empty and geometry.intersects(footprint):
            geoms.append(footprint)
    return shapely.union_all(geoms) if geoms else GeometryCollection()


def _safe_intersection_area(geometry, union_geometry):
    if geometry is None or geometry.is_empty or union_geometry is None or union_geometry.is_empty:
        return 0.0
    return max(0.0, float(geometry.intersection(union_geometry).area))


def _capacity_row_template(row, scenario_name, scenario_version, scenario):
    return {
        "municipality_code": row.get("municipality_code"),
        "plan_id": row.get("plan_id"),
        "area_id": row.get("area_id"),
        "area_name": row.get("area_name"),
        "area_type": row.get("area_type"),
        "functional_use_code": row.get("functional_use_code"),
        "functional_use_class": row.get("functional_use_class"),
        "mixed_use_residential": row.get("mixed_use_residential"),
        "residential_opportunity_type": row.get("residential_opportunity_type"),
        "capacity_relevant": row.get("capacity_relevant"),
        "capacity_scenario_id": scenario_name,
        "capacity_scenario_version": scenario_version,
        "capacity_status": None,
        "capacity_eligibility_status": row.get("capacity_eligibility_status"),
        "capacity_eligibility_reason": row.get("capacity_eligibility_reason"),
        "gross_designated_area_m2": None,
        "unique_allocated_area_m2": None,
        "overlap_excluded_area_m2": None,
        "existing_dwelling_count": row.get("existing_dwelling_count"),
        "existing_dwelling_data_status": row.get("existing_dwelling_data_status"),
        "existing_mapped_footprint_area_m2": None,
        "occupied_footprint_building_count": None,
        "existing_mapped_footprint_status": row.get("footprint_data_status"),
        "parcel_count": None,
        "parcel_intersection_area_m2": None,
        "parcel_coverage_pct": None,
        "parcel_data_status": row.get("parcel_data_status"),
        "combined_constraint_area_m2": _number(row.get("combined_constraint_area_m2")),
        "legally_binding_constraint_area_m2": _number(
            row.get("combined_legally_binding_area_m2")
        ),
        "potentially_limiting_constraint_area_m2": _number(
            row.get("combined_potentially_limiting_area_m2")
        ),
        "applicable_constraint_area_m2": None,
        "constraint_overlay_nonoccupied_area_m2": None,
        "constraint_coverage_status": row.get("constraint_coverage_status"),
        "regulation_status": row.get("regulation_status"),
        "area_specific_regulation_status": row.get("area_specific_regulation_status"),
        "regulation_identifier_conflict_status": row.get(
            "regulation_identifier_conflict_status"
        ),
        "dwelling_density_per_net_residential_ha": scenario[
            "dwelling_density_per_net_residential_ha"
        ],
        "residential_share_of_available_land": scenario[
            "residential_share_of_available_land"
        ],
        "public_space_infrastructure_deduction_share": scenario[
            "public_space_infrastructure_deduction_share"
        ],
        "constraint_overlay_deduction_share": scenario[
            "constraint_overlay_deduction_share"
        ],
        "residents_per_additional_dwelling": scenario[
            "residents_per_additional_dwelling"
        ],
        "realization_rate_within_horizon": scenario[
            "realization_rate_within_horizon"
        ],
        "delivery_period_years": scenario["delivery_period_years"],
        "conditional_available_land_after_occupation_m2": None,
        "constraint_deduction_area_m2": None,
        "available_after_constraint_deduction_m2": None,
        "conditional_net_residential_area_m2": None,
        "gross_theoretical_capacity_dwellings": None,
        "theoretical_gross_resident_capacity": None,
        "conditional_gross_capacity_dwellings": None,
        "conditional_gross_resident_capacity": None,
        "replacement_or_redevelopment_capacity_dwellings": None,
        "potential_additional_dwellings": None,
        "potential_resident_capacity": None,
        "ownership_availability_status": "unknown_not_assessed",
        "infrastructure_capacity_status": "unknown_not_assessed",
        "economic_viability_status": "unknown_not_assessed",
        "developer_interest_status": "unknown_not_assessed",
        "construction_readiness_status": "unknown_not_assessed",
        "readiness_status": "not_determined_from_geometry",
        "capacity_units": "dwellings",
        "resident_units": "residents",
        "conditionality": (
            "conditional_planning_capacity_not_legally_available_land_or_construction_readiness"
        ),
        "status": STATUS_LIMITED,
        "limitations": "",
        "existing_dwelling_count_observed": row.get("existing_dwelling_count_observed"),
        "existing_dwelling_count_lower_bound": row.get("existing_dwelling_count_lower_bound"),
        "existing_dwelling_count_upper_bound": row.get("existing_dwelling_count_upper_bound"),
        "existing_dwelling_missing_attribute_count": row.get(
            "existing_dwelling_missing_attribute_count"
        ),
        "existing_dwelling_missing_geometry_count": row.get(
            "existing_dwelling_missing_geometry_count"
        ),
        "existing_dwelling_assignment_rule": row.get("existing_dwelling_assignment_rule"),
        "existing_dwelling_boundary_tie_break_count": row.get(
            "existing_dwelling_boundary_tie_break_count"
        ),
        "geometry_available": row.get("geometry_available"),
        "capacity_geometry_status": row.get("capacity_geometry_status"),
        "applicable_constraint_coverage_status": row.get(
            "applicable_constraint_coverage_status"
        ),
        "rule_conditionality_status": row.get("rule_conditionality_status"),
        "area_specific_regulation_coverage_status": row.get(
            "area_specific_regulation_coverage_status"
        ),
        "existing_stock_affected_dwellings": None,
        "removed_stock_dwellings": None,
        "gross_new_stock_capacity_dwellings": None,
        "positive_additional_dwellings": None,
        "unreplaced_stock_loss_dwellings": None,
        "signed_net_stock_change_dwellings": None,
        "stock_flow_accounting_status": None,
        "existing_stock_affected_lower_bound": None,
        "existing_stock_affected_upper_bound": None,
        "removed_stock_lower_bound": None,
        "removed_stock_upper_bound": None,
        "replacement_capacity_lower_bound": None,
        "replacement_capacity_upper_bound": None,
        "additional_capacity_lower_bound": None,
        "additional_capacity_upper_bound": None,
        "resident_capacity_lower_bound": None,
        "resident_capacity_upper_bound": None,
        "unreplaced_stock_loss_lower_bound": None,
        "unreplaced_stock_loss_upper_bound": None,
        "signed_net_stock_change_lower_bound": None,
        "signed_net_stock_change_upper_bound": None,
    }


def _prepare_capacity(
    inventory_rows,
    planning_data,
    spatial_info,
    scenarios,
    scenario_version,
    issues,
):
    code = (
        str(inventory_rows[0].get("municipality_code"))
        if inventory_rows
        else ""
    )
    upstream = spatial_info
    point_status = upstream.get("point_data_status", "unavailable")
    footprint_status_upstream = upstream.get("footprint_data_status", "unavailable")
    all_constraint_union = planning_data["all_constraint_union"]
    applicable_constraint_union = planning_data["applicable_constraint_union"]
    applicable_coverage_status = planning_data.get("applicable_coverage_status", "unavailable")
    advisory_only = bool(planning_data.get("advisory_only_numeric_descriptors"))
    unions_by_status = planning_data["constraint_unions_by_status"]
    capacity_rows = []

    def set_rule_conditionality(area, row, limitations):
        rule_conditionality = str(area.get("rule_conditionality_status") or "")
        area_specific_status = str(
            area.get("area_specific_regulation_coverage_status")
            or area.get("area_specific_regulation_status")
            or "not_supplied_unverified"
        )
        row["rule_conditionality_status"] = rule_conditionality
        row["area_specific_regulation_coverage_status"] = area_specific_status
        suffix = ""
        if rule_conditionality == "conditional_on_unresolved_area_specific_rules":
            suffix = "_unresolved_area_rules"
            limitations.append(
                "unresolved_area_specific_rules_capacity_conditional_no_compliance_claim"
            )
        elif rule_conditionality == "conditional_on_limited_regulation_evidence":
            suffix = "_limited_regulation_evidence"
            limitations.append("limited_regulation_evidence_capacity_conditional")
        elif rule_conditionality == "conditional_on_unmodelled_area_specific_conditions":
            suffix = "_unmodelled_area_specific_conditions"
            limitations.append(
                "verified_area_specific_conditions_not_translated_to_dwelling_capacity_no_compliance_claim"
            )
        elif rule_conditionality == "conditional_on_unverified_area_specific_coverage":
            suffix = "_unverified_area_specific_coverage"
            limitations.append(
                "area_specific_rule_coverage_not_supplied_not_verified_absence_capacity_conditional"
            )
        return suffix

    def set_exact_bounds(row, suffix_fields):
        for field in suffix_fields:
            value = row.get(field)
            lower_key = field.replace("_dwellings", "_lower_bound") if field.endswith(
                "_dwellings"
            ) else field
            if field == "replacement_or_redevelopment_capacity_dwellings":
                lower_key = "replacement_capacity_lower_bound"
                upper_key = "replacement_capacity_upper_bound"
            elif field == "potential_additional_dwellings":
                lower_key = "additional_capacity_lower_bound"
                upper_key = "additional_capacity_upper_bound"
            elif field == "potential_resident_capacity":
                lower_key = "resident_capacity_lower_bound"
                upper_key = "resident_capacity_upper_bound"
            elif field == "existing_stock_affected_dwellings":
                lower_key = "existing_stock_affected_lower_bound"
                upper_key = "existing_stock_affected_upper_bound"
            elif field == "removed_stock_dwellings":
                lower_key = "removed_stock_lower_bound"
                upper_key = "removed_stock_upper_bound"
            elif field == "unreplaced_stock_loss_dwellings":
                lower_key = "unreplaced_stock_loss_lower_bound"
                upper_key = "unreplaced_stock_loss_upper_bound"
            elif field == "signed_net_stock_change_dwellings":
                lower_key = "signed_net_stock_change_lower_bound"
                upper_key = "signed_net_stock_change_upper_bound"
            else:
                continue
            row[lower_key] = value
            row[upper_key] = value

    for area in inventory_rows:
        base_status = None
        capacity_values = None
        limitations = []
        if area.get("plan_status") != "effective" or not _bool(area.get("analysis_included")):
            base_status = "excluded_not_effective_plan"
        elif area.get("residential_opportunity_type") == "existing_stabilized_residential":
            base_status = "existing_stabilized_not_additional_capacity"
        elif area.get("residential_opportunity_type") == "territorial_reserve":
            base_status = "territorial_reserve_not_quantified"
        elif area.get("residential_opportunity_type") == "unknown_residential_eligibility":
            base_status = "unavailable_unknown_residential_eligibility"
        elif area.get("residential_opportunity_type") == "not_residential_eligible":
            base_status = "not_residential_eligible"
        elif area.get("residential_opportunity_type") == "conditional_restriction_not_modelled":
            base_status = "conditional_restriction_not_modelled"
        elif area.get("residential_opportunity_type") == "mixed_use_unknown_stage":
            base_status = "unavailable_mixed_use_unknown_stage"
        elif area.get("residential_opportunity_type") == "other_residential_designation":
            base_status = "unavailable_stage_or_designation_not_modelled"
        elif not area.get("capacity_relevant"):
            base_status = "not_eligible_for_additional_capacity"
        else:
            unique_geom = area.get("_unique_geometry")
            if area.get("_geometry_missing") or area.get("_unique_allocated_area_m2") is None:
                base_status = "unavailable_missing_effective_plan_geometry"
                limitations.append("capacity area geometry is missing; not treated as complete overlap")
            elif unique_geom is None or unique_geom.is_empty:
                if (area.get("_overlap_excluded_area_m2") or 0.0) > SLIVER_M2:
                    base_status = "unavailable_fully_overlapped_by_other_capacity_area"
                    limitations.append(
                        "capacity area geometry is fully allocated away by earlier overlapping capacity areas"
                    )
                else:
                    base_status = "unavailable_zero_allocated_geometry"
                    limitations.append("capacity area has zero usable allocated geometry")
            else:
                area_key = {
                    "plan_id": area.get("plan_id"),
                    "area_id": area.get("area_id"),
                    "area_name": area.get("area_name"),
                    "effective_date": area.get("effective_date"),
                }
                try:
                    _, bmetrics = spatial_planning._building_metrics_for_area(
                        unique_geom,
                        area_key,
                        upstream.get("building_points"),
                        upstream.get("building_footprints"),
                        upstream,
                        code,
                    )
                    _, pmetrics = spatial_planning._parcel_metrics_for_area(
                        unique_geom,
                        area_key,
                        upstream.get("parcels"),
                        upstream,
                        code,
                    )
                except (ValueError, TypeError, KeyError) as error:
                    base_status = "unavailable_geometry_metric_failure"
                    limitations.append(f"geometry metric failure: {error.__class__.__name__}")
                    bmetrics, pmetrics = {}, {}
                if bmetrics:
                    occupied_area = bmetrics.get("occupied_footprint_area_m2")
                    occupied_count = bmetrics.get("occupied_footprint_building_count")
                    footprint_status = (
                        bmetrics.get("footprint_data_status")
                        or area.get("footprint_data_status")
                        or footprint_status_upstream
                    )
                    point_data_status = (
                        bmetrics.get("point_data_status")
                        or area.get("point_data_status")
                        or point_status
                    )
                    parcel_status = pmetrics.get("parcel_data_status") or upstream.get(
                        "parcel_data_status", area.get("parcel_data_status")
                    )
                    parcel_area = pmetrics.get("parcel_intersection_area_m2")
                    parcel_count = pmetrics.get("intersecting_parcel_count")
                    parcel_cov = pmetrics.get("parcel_intersection_coverage_pct")
                    unique_combined = _safe_intersection_area(
                        unique_geom, all_constraint_union
                    )
                    unique_legal = _safe_intersection_area(
                        unique_geom, unions_by_status.get("legally_binding")
                    )
                    unique_potential = _safe_intersection_area(
                        unique_geom, unions_by_status.get("potentially_limiting")
                    )
                    unique_applicable = _safe_intersection_area(
                        unique_geom, applicable_constraint_union
                    )
                    existing_status = str(
                        area.get("existing_dwelling_data_status") or "unavailable"
                    )
                    area_constraint_status = str(
                        area.get("constraint_coverage_status") or ""
                    ).strip().casefold()
                    if (
                        applicable_coverage_status
                        in {"unavailable", "advisory_only_unavailable"}
                        or area_constraint_status == "unavailable"
                    ):
                        base_status = "unavailable_missing_applicable_constraint_coverage"
                        limitations.append(
                            "advisory_only_constraint_coverage_cannot_establish_zero_deduction"
                            if advisory_only
                            else "verified_applicable_constraint_coverage_unavailable"
                        )
                    elif occupied_area is None or footprint_status == "unavailable":
                        base_status = "unavailable_missing_building_occupation"
                        limitations.append(
                            "mapped building footprint occupation is unavailable; unknown not zero"
                        )
                    elif existing_status in {"unavailable", "unavailable_unique_geometry"}:
                        base_status = "unavailable_missing_existing_dwelling_data"
                        limitations.append(
                            "registered existing dwelling count is unavailable; unknown not zero"
                        )
                    else:
                        footprint_union = _footprint_union_for_geometry(
                            unique_geom, upstream
                        )
                        occupied_geom = (
                            unique_geom.intersection(footprint_union)
                            if footprint_union is not None and not footprint_union.is_empty
                            else GeometryCollection()
                        )
                        constraint_overlap = (
                            unique_geom.intersection(applicable_constraint_union)
                            if applicable_constraint_union is not None
                            and not applicable_constraint_union.is_empty
                            else GeometryCollection()
                        )
                        nonoccupied_constraint = (
                            constraint_overlap.difference(occupied_geom)
                            if constraint_overlap is not None
                            and not constraint_overlap.is_empty
                            else GeometryCollection()
                        )
                        constraint_nonoccupied_area = (
                            float(nonoccupied_constraint.area)
                            if nonoccupied_constraint is not None
                            and not nonoccupied_constraint.is_empty
                            else 0.0
                        )
                        constraint_deduction_base_area = (
                            unique_applicable
                            if area.get("residential_opportunity_type")
                            == "redevelopment_transformation"
                            else constraint_nonoccupied_area
                        )
                        base_status = "conditional_capacity"
                        if footprint_status != "complete" or footprint_status_upstream != "complete":
                            limitations.append(
                                "phase_8A_mapped_footprint_coverage_partial_observed_lower_bound"
                            )
                            base_status = "conditional_capacity_partial_inputs"
                        if applicable_coverage_status != "complete":
                            limitations.append(
                                "applicable_constraint_coverage_partial_observed_layers_only"
                            )
                            base_status = "conditional_capacity_partial_inputs"
                        if parcel_status != "complete":
                            limitations.append("parcel_structure_incomplete")
                            base_status = "conditional_capacity_partial_inputs"
                        if existing_status.startswith("partial"):
                            limitations.append(
                                f"existing_dwelling_data_{existing_status}_not_complete_stock"
                            )
                            base_status = "conditional_capacity_partial_inputs"
                        if str(area.get("temporal_compatibility") or "") not in {
                            "same_reference_date",
                            "not_applicable_document_effective_date",
                            "",
                        }:
                            limitations.append(
                                "mixed_reference_dates_conditional_cross_vintage"
                            )
                            base_status = "conditional_capacity_partial_inputs"
                        capacity_values = {
                            "gross_unique_area_m2": float(unique_geom.area),
                            "occupied_area": float(occupied_area),
                            "occupied_count": occupied_count,
                            "footprint_status": footprint_status,
                            "point_data_status": point_data_status,
                            "parcel_status": parcel_status,
                            "parcel_area": parcel_area,
                            "parcel_count": parcel_count,
                            "parcel_cov": parcel_cov,
                            "combined_area": unique_combined,
                            "legal_area": unique_legal,
                            "potential_area": unique_potential,
                            "applicable_area": unique_applicable,
                            "constraint_nonoccupied_area": constraint_nonoccupied_area,
                            "constraint_deduction_base_area": constraint_deduction_base_area,
                            "constraint_status": applicable_coverage_status,
                            "existing_dwellings_observed": int(
                                area.get("existing_dwelling_count_observed")
                                or area.get("existing_dwelling_count")
                                or 0
                            ),
                            "existing_dwelling_status": existing_status,
                            "existing_complete": existing_status == "complete",
                        }
        active_review = [
            item for item in area.get("_citation_assertions", [])
            if item["capacity_effect"] != "context_only" and capacity_values is not None
        ]
        area["_material_citation_review"] = active_review
        if any(item["capacity_effect"] == "required" for item in active_review):
            area["_material_citation_outcome"] = "affected_capacity_withheld"
            base_status = "unavailable_required_regulation_review"
            limitations.append("capacity_withheld_pending_required_regulation_model_input")
            capacity_values = None
        elif active_review:
            area["_material_citation_outcome"] = "conditional_without_input"
            limitations.append("capacity_conditional_without_unresolved_regulation_input")
        for scenario_name in ("low", "central", "high"):
            scenario = scenarios[scenario_name]
            row = _capacity_row_template(
                area, scenario_name, scenario_version, scenario
            )
            row["capacity_status"] = base_status
            suffix = set_rule_conditionality(area, row, limitations)
            if active_review and capacity_values is not None:
                # The stock-bounds path selects its own capacity status prefix.
                suffix += "_without_unresolved_regulation_input"
            if capacity_values is not None:
                row["gross_designated_area_m2"] = capacity_values["gross_unique_area_m2"]
                row["unique_allocated_area_m2"] = capacity_values["gross_unique_area_m2"]
                row["overlap_excluded_area_m2"] = area.get("_overlap_excluded_area_m2")
                row["existing_mapped_footprint_area_m2"] = capacity_values["occupied_area"]
                row["occupied_footprint_building_count"] = capacity_values["occupied_count"]
                row["existing_mapped_footprint_status"] = capacity_values["footprint_status"]
                row["parcel_count"] = capacity_values["parcel_count"]
                row["parcel_intersection_area_m2"] = capacity_values["parcel_area"]
                row["parcel_coverage_pct"] = capacity_values["parcel_cov"]
                row["parcel_data_status"] = capacity_values["parcel_status"]
                row["combined_constraint_area_m2"] = capacity_values["combined_area"]
                row["legally_binding_constraint_area_m2"] = capacity_values["legal_area"]
                row["potentially_limiting_constraint_area_m2"] = capacity_values[
                    "potential_area"
                ]
                row["applicable_constraint_area_m2"] = capacity_values["applicable_area"]
                row["constraint_overlay_nonoccupied_area_m2"] = capacity_values[
                    "constraint_nonoccupied_area"
                ]
                row["constraint_coverage_status"] = capacity_values["constraint_status"]
                row["applicable_constraint_coverage_status"] = applicable_coverage_status
                observed_existing = capacity_values["existing_dwellings_observed"]
                existing_complete = capacity_values["existing_complete"]
                is_redevelopment = (
                    area.get("residential_opportunity_type")
                    == "redevelopment_transformation"
                )
                if existing_complete or not is_redevelopment:
                    calculated = spatial_capacity.calculate_area_capacity(
                        gross_area_m2=capacity_values["gross_unique_area_m2"],
                        occupied_footprint_area_m2=capacity_values["occupied_area"],
                        existing_dwelling_count=observed_existing,
                        constraint_nonoccupied_area_m2=capacity_values[
                            "constraint_deduction_base_area"
                        ],
                        scenario=scenario,
                        area_type=area.get("area_type"),
                        opportunity_type=area.get("residential_opportunity_type"),
                    )
                    row.update(calculated)
                    if not existing_complete:
                        row["existing_dwelling_count"] = observed_existing
                        row["existing_dwelling_count_upper_bound"] = None
                        row["stock_flow_accounting_status"] = (
                            "exact_new_build_independent_of_existing_stock_reporting_partial"
                        )
                    set_exact_bounds(
                        row,
                        (
                            "existing_stock_affected_dwellings",
                            "removed_stock_dwellings",
                            "replacement_or_redevelopment_capacity_dwellings",
                            "potential_additional_dwellings",
                            "potential_resident_capacity",
                            "unreplaced_stock_loss_dwellings",
                            "signed_net_stock_change_dwellings",
                        ),
                    )
                    row["positive_additional_dwellings"] = row.get(
                        "potential_additional_dwellings"
                    )
                else:
                    # Existing stock is incomplete for a redevelopment area:
                    # retain gross/net/gross-new metrics, publish bounds and withhold
                    # exact replacement/additional/signed-net stock metrics.
                    calculated = spatial_capacity.calculate_area_capacity(
                        gross_area_m2=capacity_values["gross_unique_area_m2"],
                        occupied_footprint_area_m2=capacity_values["occupied_area"],
                        existing_dwelling_count=None,
                        constraint_nonoccupied_area_m2=capacity_values[
                            "constraint_deduction_base_area"
                        ],
                        scenario=scenario,
                        area_type=area.get("area_type"),
                        opportunity_type=area.get("residential_opportunity_type"),
                    )
                    row.update(calculated)
                    row["existing_dwelling_count"] = observed_existing
                    gross_capacity = int(
                        calculated["conditional_gross_capacity_dwellings"]
                    )
                    residents = float(
                        scenario["residents_per_additional_dwelling"]
                    )
                    addition_upper = max(0, gross_capacity - observed_existing)
                    row["stock_flow_accounting_status"] = (
                        "unavailable_existing_stock_incomplete_bounds_only"
                    )
                    row["capacity_status"] = (
                        "conditional_capacity_partial_existing_stock"
                        + (suffix or "")
                    )
                    row["existing_stock_affected_lower_bound"] = observed_existing
                    row["existing_stock_affected_upper_bound"] = None
                    row["removed_stock_lower_bound"] = observed_existing
                    row["removed_stock_upper_bound"] = None
                    row["replacement_capacity_lower_bound"] = min(
                        gross_capacity, observed_existing
                    )
                    row["replacement_capacity_upper_bound"] = gross_capacity
                    row["additional_capacity_lower_bound"] = 0
                    row["additional_capacity_upper_bound"] = addition_upper
                    row["resident_capacity_lower_bound"] = 0
                    row["resident_capacity_upper_bound"] = (
                        addition_upper * residents
                    )
                    row["unreplaced_stock_loss_lower_bound"] = max(
                        0, observed_existing - gross_capacity
                    )
                    row["unreplaced_stock_loss_upper_bound"] = None
                    row["signed_net_stock_change_lower_bound"] = None
                    row["signed_net_stock_change_upper_bound"] = (
                        gross_capacity - observed_existing
                    )
                    row["gross_new_stock_capacity_dwellings"] = gross_capacity
                    row["positive_additional_dwellings"] = None
                    row["capacity_status"] = (
                        "conditional_capacity_partial_existing_stock"
                        + (suffix or "")
                    )
                if not (
                    not existing_complete and is_redevelopment
                ):
                    row["capacity_status"] = str(base_status) + (suffix or "")
                if not existing_complete and not is_redevelopment:
                    # exact new-build values remain independent of existing stock count;
                    # bounds equal exact values and existing reporting status is partial.
                    for field in (
                        "existing_stock_affected_dwellings",
                        "removed_stock_dwellings",
                        "replacement_or_redevelopment_capacity_dwellings",
                        "potential_additional_dwellings",
                        "potential_resident_capacity",
                        "unreplaced_stock_loss_dwellings",
                        "signed_net_stock_change_dwellings",
                    ):
                        set_exact_bounds(row, (field,))
                row["existing_dwelling_count_observed"] = observed_existing
                row["existing_dwelling_count_lower_bound"] = observed_existing
                if existing_complete:
                    row["existing_dwelling_count_upper_bound"] = observed_existing
                row["limitations"] = "; ".join(
                    dict.fromkeys(
                        [
                            *(
                                [str(area.get("limitations"))]
                                if area.get("limitations")
                                else []
                            ),
                            *limitations,
                            "versioned_conditional_capacity_scenarios_not_statutory_density",
                            "constraint_overlay_deduction_is_analytical_assumption_not_legal_prohibition",
                            "not_legally_available_land_or_feasible_construction_capacity",
                        ]
                    )
                )
                row["status"] = STATUS_LIMITED
            elif base_status in {
                "conditional_restriction_not_modelled",
                "unavailable_unknown_residential_eligibility",
                "not_residential_eligible",
                "existing_stabilized_not_additional_capacity",
                "territorial_reserve_not_quantified",
                "excluded_not_effective_plan",
                "other_residential_designation",
                "unavailable_stage_or_designation_not_modelled",
                "unavailable_mixed_use_unknown_stage",
            }:
                if base_status in {
                    "unavailable_unknown_residential_eligibility",
                    "unavailable_stage_or_designation_not_modelled",
                    "unavailable_mixed_use_unknown_stage",
                }:
                    row["status"] = STATUS_UNAVAILABLE
                else:
                    row["status"] = STATUS_LIMITED
                row["limitations"] = "; ".join(
                    dict.fromkeys(
                        [
                            str(area.get("capacity_eligibility_reason") or ""),
                            *limitations,
                            "no_capacity_calculated_for_this_category",
                        ]
                    )
                )
            else:
                row["status"] = (
                    STATUS_UNAVAILABLE
                    if base_status and base_status.startswith("unavailable")
                    else STATUS_LIMITED
                )
                row["gross_designated_area_m2"] = None
                row["unique_allocated_area_m2"] = area.get("_unique_allocated_area_m2")
                row["overlap_excluded_area_m2"] = area.get("_overlap_excluded_area_m2")
                row["limitations"] = "; ".join(
                    dict.fromkeys(
                        [
                            str(area.get("limitations") or ""),
                            *limitations,
                            "no_capacity_calculated_missing_or_unsupported_inputs",
                        ]
                    )
                )
            capacity_rows.append(row)
    return capacity_rows


def _regulation_review_outcome(inventory_rows):
    results, expert_queue, model_input_queue, source_input_queue = [], [], [], []
    for area in inventory_rows:
        active_ids = {
            item["review_id"] for item in area.get("_material_citation_review", [])
        }
        for item in area.get("_citation_assertions", []):
            effect = item["capacity_effect"]
            material = item["review_id"] in active_ids
            disposition = (item.get("decision") or {}).get("disposition")
            if effect == "context_only":
                outcome = "context_only"
            elif not material:
                outcome = "no_otherwise_modelled_capacity"
            else:
                outcome = area["_material_citation_outcome"]
            result = {**item, "capacity_outcome": outcome}
            results.append(result)
            if not material:
                continue
            if item["citation_status"] != "matched" or item["evidence_status"] == "binding_mismatch":
                source_input_queue.append(result)
            elif disposition == "needs_model_input":
                model_input_queue.append(result)
            elif disposition not in {"context_only", "conditional_without_input"}:
                expert_queue.append(result)
    return {
        "contract_version": REVIEW_CONTRACT_VERSION,
        "assertions": sorted(results, key=lambda row: row["review_id"]),
        "expert_review_queue": sorted(expert_queue, key=lambda row: row["review_id"]),
        "model_input_queue": sorted(model_input_queue, key=lambda row: row["review_id"]),
        "source_input_queue": sorted(source_input_queue, key=lambda row: row["review_id"]),
    }


def _prepare_summary(
    municipality,
    planning_info,
    demand_info,
    inventory_rows,
    capacity_rows,
    scenarios,
    scenario_version,
    comparison_status_summary,
):
    code = str(municipality["code"])
    rows = []
    category_counts = Counter(
        str(row.get("residential_opportunity_type") or "unknown")
        for row in inventory_rows
    )
    effective_inventory = [
        row
        for row in inventory_rows
        if row.get("plan_status") == "effective" and _bool(row.get("analysis_included"))
    ]
    effective_plan_area_count = len(effective_inventory)
    non_modelled_types = {
        "mixed_use_unknown_stage",
        "territorial_reserve",
        "unknown_residential_eligibility",
        "conditional_restriction_not_modelled",
        "other_residential_designation",
    }
    non_modelled_inventory = [
        row
        for row in effective_inventory
        if str(row.get("residential_opportunity_type") or "") in non_modelled_types
    ]
    non_modelled_count = len(non_modelled_inventory)
    non_modelled_gross_area = sum(
        _number(row.get("gross_area_m2")) or 0.0
        for row in non_modelled_inventory
        if _number(row.get("gross_area_m2")) is not None
    )
    non_modelled_unknown_geometry = sum(
        1 for row in non_modelled_inventory if not _bool(row.get("geometry_available"))
    )
    unknown_eligibility_count = category_counts.get(
        "unknown_residential_eligibility", 0
    )
    verified_rule_count = sum(
        1
        for row in effective_inventory
        if str(row.get("area_specific_regulation_status") or "")
        == "verified_rule"
    )
    not_supplied_rule_count = sum(
        1
        for row in effective_inventory
        if str(row.get("area_specific_regulation_status") or "")
        == "not_supplied_unverified"
    )
    conflict_rule_count = sum(
        1
        for row in effective_inventory
        if str(row.get("regulation_identifier_conflict_status") or "")
        == "unresolved_identifier_discrepancy"
    )
    for scenario_name in ("low", "central", "high"):
        selected = [
            row
            for row in capacity_rows
            if row.get("capacity_scenario_id") == scenario_name
        ]
        candidates = [row for row in selected if row.get("capacity_relevant")]
        evaluated = [
            row
            for row in candidates
            if str(row.get("capacity_status") or "").startswith("conditional_capacity")
            and _number(row.get("conditional_gross_capacity_dwellings")) is not None
        ]
        unavailable_candidates = [
            row
            for row in candidates
            if not str(row.get("capacity_status") or "").startswith("conditional_capacity")
        ]
        conditional_partial = [
            row
            for row in evaluated
            if "partial" in str(row.get("capacity_status") or "")
        ]
        missing_geometry_candidates = [
            row
            for row in candidates
            if not _bool(row.get("geometry_available"))
            or str(row.get("capacity_geometry_status") or "")
            == "missing_effective_plan_geometry"
        ]

        def sum_exact(field):
            if not evaluated:
                return None
            values = [_number(row.get(field)) for row in evaluated]
            if any(value is None for value in values):
                return None
            return float(sum(values))

        def sum_numeric(field):
            values = [
                _number(row.get(field))
                for row in evaluated
                if _number(row.get(field)) is not None
            ]
            return float(sum(values)) if values else None

        def sum_bound(field):
            if not evaluated:
                return None
            values = [_number(row.get(field)) for row in evaluated]
            if any(value is None for value in values):
                return None
            return float(sum(values))

        if not evaluated:
            if effective_plan_area_count == 0:
                capacity_status = "unavailable_no_effective_plan_geometry"
            elif not candidates:
                capacity_status = "unavailable_no_eligible_development_areas"
            else:
                capacity_status = "unavailable_all_candidates_missing_required_inputs"
            status = STATUS_UNAVAILABLE
        else:
            components = []
            if conditional_partial or unavailable_candidates:
                components.append("partial_inputs")
            if any(
                "without_unresolved_regulation_input" in row["capacity_status"]
                for row in evaluated
            ):
                components.append("without_unresolved_regulation_input")
            if unknown_eligibility_count > 0 or missing_geometry_candidates:
                components.append("partial_eligibility_coverage")
            elif non_modelled_count > 0:
                components.append("partial_non_modelled_opportunities")
            rule_conditionalities = {
                str(row.get("rule_conditionality_status") or "") for row in evaluated
            }
            if "conditional_on_unresolved_area_specific_rules" in rule_conditionalities:
                components.append("unresolved_area_rules")
            elif "conditional_on_unmodelled_area_specific_conditions" in rule_conditionalities:
                components.append("unmodelled_area_specific_conditions")
            elif "conditional_on_unverified_area_specific_coverage" in rule_conditionalities:
                components.append("unverified_area_specific_coverage")
            elif "conditional_on_limited_regulation_evidence" in rule_conditionalities:
                components.append("limited_regulation_evidence")
            capacity_status = "conditional_capacity" + (
                "_" + "_".join(components) if components else ""
            )
            status = STATUS_LIMITED
        eligibility_coverage_status = (
            "unavailable_no_effective_plan_geometry"
            if effective_plan_area_count == 0
            else "partial_unknown_eligibility_or_missing_geometry"
            if unknown_eligibility_count > 0 or missing_geometry_candidates
            else "partial_non_modelled_opportunities_present"
            if non_modelled_count > 0
            else "complete"
        )
        limitations = []
        if unavailable_candidates:
            limitations.append("some_capacity_candidates_unavailable_missing_inputs")
        if missing_geometry_candidates:
            limitations.append("capacity_candidates_missing_effective_plan_geometry")
        if conditional_partial:
            limitations.append("conditional_capacity_partial_inputs")
        if non_modelled_count > 0:
            limitations.append(
                "non_modelled_opportunities_excluded_from_capacity_subtotal"
            )
        if unknown_eligibility_count > 0:
            limitations.append("unknown_eligibility_opportunities_not_modeled")
        if not_supplied_rule_count > 0:
            limitations.append(
                "area_specific_rule_coverage_not_supplied_not_verified_absence"
            )
        if verified_rule_count > 0:
            limitations.append(
                "area_specific_conditions_not_translated_to_dwelling_capacity_no_compliance_claim"
            )
        if conflict_rule_count > 0:
            limitations.append("unresolved_area_specific_rule_discrepancies_present")
        if any(
            str(row.get("limitations") or "").find("constraint_overlay_deduction") >= 0
            for row in evaluated
        ):
            limitations.append("constraint_overlay_deduction_is_analytical_assumption")
        if demand_info is None:
            limitations.append("housing_demand_dependency_unavailable")
        existing_complete = bool(evaluated) and all(
            str(row.get("existing_dwelling_data_status") or "") == "complete"
            for row in evaluated
        )
        exact_stock_fields_present = bool(evaluated) and all(
            all(
                _number(row.get(field)) is not None
                for field in (
                    "replacement_or_redevelopment_capacity_dwellings",
                    "potential_additional_dwellings",
                    "potential_resident_capacity",
                    "unreplaced_stock_loss_dwellings",
                    "signed_net_stock_change_dwellings",
                    "existing_stock_affected_dwellings",
                    "removed_stock_dwellings",
                )
            )
            for row in evaluated
        )
        stock_flow_status = (
            "unavailable_no_evaluated_areas"
            if not evaluated
            else "exact_conditional_full_replacement_complete_existing_stock"
            if existing_complete and exact_stock_fields_present
            else "partial_existing_stock_bounds_only"
        )
        rows.append(
            {
                "municipality_code": code,
                "municipality_name": municipality.get("name"),
                "scenario_version": scenario_version,
                "capacity_scenario_id": scenario_name,
                "summary_scope": "municipality",
                "status": status,
                "capacity_status": capacity_status,
                "plan_document_count": _int_or_none(
                    planning_info.get("summary", {}).get("plan_document_count")
                ),
                "effective_plan_area_count": effective_plan_area_count,
                "existing_stabilized_residential_count": category_counts.get(
                    "existing_stabilized_residential", 0
                ),
                "designated_development_count": category_counts.get(
                    "designated_development", 0
                ),
                "redevelopment_transformation_count": category_counts.get(
                    "redevelopment_transformation", 0
                ),
                "mixed_use_residential_count": category_counts.get(
                    "mixed_use_residential", 0
                ),
                "mixed_use_permitting_residential_count": sum(
                    1
                    for row in inventory_rows
                    if _bool(row.get("mixed_use_permitting_residential"))
                ),
                "territorial_reserve_count": category_counts.get("territorial_reserve", 0),
                "unknown_residential_eligibility_count": category_counts.get(
                    "unknown_residential_eligibility", 0
                ),
                "conditional_restriction_not_modelled_count": category_counts.get(
                    "conditional_restriction_not_modelled", 0
                ),
                "not_residential_eligible_count": category_counts.get(
                    "not_residential_eligible", 0
                ),
                "other_residential_designation_count": category_counts.get(
                    "other_residential_designation", 0
                ),
                "excluded_not_effective_plan_count": category_counts.get(
                    "excluded_not_effective_plan", 0
                ),
                "capacity_candidate_area_count": len(candidates),
                "capacity_evaluated_area_count": len(evaluated),
                "capacity_conditional_area_count": len(conditional_partial),
                "capacity_unavailable_area_count": len(unavailable_candidates),
                "gross_designated_area_m2": sum_numeric("unique_allocated_area_m2"),
                "unique_allocated_area_m2": sum_numeric("unique_allocated_area_m2"),
                "overlap_excluded_area_m2": sum_numeric("overlap_excluded_area_m2"),
                "existing_mapped_footprint_area_m2": sum_numeric(
                    "existing_mapped_footprint_area_m2"
                ),
                "existing_dwelling_count": sum_numeric("existing_dwelling_count_observed"),
                "conditional_net_residential_area_m2": sum_numeric(
                    "conditional_net_residential_area_m2"
                ),
                "gross_theoretical_capacity_dwellings": sum_numeric(
                    "gross_theoretical_capacity_dwellings"
                ),
                "theoretical_gross_resident_capacity": sum_numeric(
                    "theoretical_gross_resident_capacity"
                ),
                "conditional_gross_capacity_dwellings": sum_numeric(
                    "conditional_gross_capacity_dwellings"
                ),
                "conditional_gross_resident_capacity": sum_numeric(
                    "conditional_gross_resident_capacity"
                ),
                "replacement_or_redevelopment_capacity_dwellings": sum_exact(
                    "replacement_or_redevelopment_capacity_dwellings"
                ),
                "potential_additional_dwellings": sum_exact(
                    "potential_additional_dwellings"
                ),
                "potential_resident_capacity": sum_exact(
                    "potential_resident_capacity"
                ),
                "demand_comparison_status": comparison_status_summary.get(
                    scenario_name, "not_evaluated"
                ),
                "compatible_demand_scenario_count": comparison_status_summary.get(
                    f"{scenario_name}_compatible", 0
                )
                if isinstance(comparison_status_summary, dict)
                else 0,
                "incompatible_demand_scenario_count": comparison_status_summary.get(
                    f"{scenario_name}_incompatible", 0
                )
                if isinstance(comparison_status_summary, dict)
                else 0,
                "conditionality": (
                    "conditional_planning_capacity_low_central_high_scenarios_not_legal_availability_or_delivery_forecast"
                ),
                "limitations": "; ".join(dict.fromkeys(limitations)),
                "non_modelled_opportunity_count": non_modelled_count,
                "non_modelled_opportunity_gross_area_m2": non_modelled_gross_area,
                "non_modelled_opportunity_unknown_geometry_count": non_modelled_unknown_geometry,
                "modeled_opportunity_area_count": len(candidates),
                "eligibility_coverage_status": eligibility_coverage_status,
                "area_specific_rule_verified_area_count": verified_rule_count,
                "area_specific_rule_not_supplied_area_count": not_supplied_rule_count,
                "area_specific_rule_conflict_area_count": conflict_rule_count,
                "existing_dwelling_data_complete": existing_complete,
                "existing_dwelling_count_lower_bound": sum_bound(
                    "existing_dwelling_count_lower_bound"
                ),
                "existing_dwelling_count_upper_bound": sum_bound(
                    "existing_dwelling_count_upper_bound"
                ),
                "existing_dwelling_missing_attribute_count": sum_numeric(
                    "existing_dwelling_missing_attribute_count"
                ),
                "existing_dwelling_missing_geometry_count": sum_numeric(
                    "existing_dwelling_missing_geometry_count"
                ),
                "existing_stock_affected_dwellings": sum_exact(
                    "existing_stock_affected_dwellings"
                ),
                "removed_stock_dwellings": sum_exact("removed_stock_dwellings"),
                "gross_new_stock_capacity_dwellings": sum_numeric(
                    "gross_new_stock_capacity_dwellings"
                ),
                "positive_additional_dwellings": sum_exact(
                    "positive_additional_dwellings"
                ),
                "unreplaced_stock_loss_dwellings": sum_exact(
                    "unreplaced_stock_loss_dwellings"
                ),
                "signed_net_stock_change_dwellings": sum_exact(
                    "signed_net_stock_change_dwellings"
                ),
                "stock_flow_accounting_status": stock_flow_status,
                "existing_stock_affected_lower_bound": sum_bound(
                    "existing_stock_affected_lower_bound"
                ),
                "existing_stock_affected_upper_bound": sum_bound(
                    "existing_stock_affected_upper_bound"
                ),
                "removed_stock_lower_bound": sum_bound("removed_stock_lower_bound"),
                "removed_stock_upper_bound": sum_bound("removed_stock_upper_bound"),
                "replacement_capacity_lower_bound": sum_bound(
                    "replacement_capacity_lower_bound"
                ),
                "replacement_capacity_upper_bound": sum_bound(
                    "replacement_capacity_upper_bound"
                ),
                "additional_capacity_lower_bound": sum_bound(
                    "additional_capacity_lower_bound"
                ),
                "additional_capacity_upper_bound": sum_bound(
                    "additional_capacity_upper_bound"
                ),
                "resident_capacity_lower_bound": sum_bound(
                    "resident_capacity_lower_bound"
                ),
                "resident_capacity_upper_bound": sum_bound(
                    "resident_capacity_upper_bound"
                ),
                "unreplaced_stock_loss_lower_bound": sum_bound(
                    "unreplaced_stock_loss_lower_bound"
                ),
                "unreplaced_stock_loss_upper_bound": sum_bound(
                    "unreplaced_stock_loss_upper_bound"
                ),
                "signed_net_stock_change_lower_bound": sum_bound(
                    "signed_net_stock_change_lower_bound"
                ),
                "signed_net_stock_change_upper_bound": sum_bound(
                    "signed_net_stock_change_upper_bound"
                ),
            }
        )
    return rows


def _build_opportunity_coverage(inventory_rows, capacity_rows):
    central_status = {
        (str(row.get("plan_id")), str(row.get("area_id"))): str(
            row.get("capacity_status") or ""
        )
        for row in capacity_rows
        if row.get("capacity_scenario_id") == "central"
    }
    groups = defaultdict(
        lambda: {
            "count": 0,
            "gross_area_known_count": 0,
            "gross_area_m2": 0.0,
            "unique_allocated_area_m2": 0.0,
            "capacity_relevant": False,
        }
    )
    for row in inventory_rows:
        key_plan = (str(row.get("plan_id")), str(row.get("area_id")))
        cap_status = central_status.get(key_plan, "")
        relevant = _bool(row.get("capacity_relevant"))
        included = str(cap_status).startswith("conditional_capacity")
        key = (
            str(row.get("municipality_code") or ""),
            str(row.get("plan_status") or ""),
            str(bool(_bool(row.get("analysis_included")))),
            str(row.get("residential_opportunity_type") or "unknown"),
            str(row.get("area_type") or "unknown"),
            str(row.get("functional_use_code") or ""),
            str(row.get("functional_use_class") or "unknown"),
            str(row.get("residential_eligible") or "unknown"),
            str(row.get("residential_eligibility_status") or ""),
            str(row.get("capacity_eligibility_reason") or ""),
            str(row.get("geometry_status") or ""),
            str(row.get("capacity_geometry_status") or ""),
            str(
                row.get("area_specific_regulation_coverage_status")
                or row.get("area_specific_regulation_status")
                or "not_supplied_unverified"
            ),
            included,
        )
        group = groups[key]
        group["count"] += 1
        gross = _number(row.get("gross_area_m2"))
        if gross is not None:
            group["gross_area_known_count"] += 1
            group["gross_area_m2"] += gross
        unique = _number(row.get("unique_allocated_area_m2"))
        if unique is not None:
            group["unique_allocated_area_m2"] += unique
        group["capacity_relevant"] = group["capacity_relevant"] or relevant
    rows = []
    for key, group in sorted(groups.items()):
        rows.append(
            {
                "municipality_code": key[0],
                "plan_status": key[1],
                "analysis_included": key[2],
                "opportunity_type": key[3],
                "area_type": key[4],
                "functional_use_code": key[5],
                "functional_use_class": key[6],
                "residential_eligible": key[7],
                "residential_eligibility_status": key[8],
                "eligibility_reason": key[9],
                "geometry_status": key[10],
                "capacity_geometry_status": key[11],
                "area_specific_regulation_status": key[12],
                "capacity_relevant": group["capacity_relevant"],
                "included_in_capacity": key[13],
                "count": group["count"],
                "gross_area_known_count": group["gross_area_known_count"],
                "gross_area_m2": group["gross_area_m2"]
                if group["gross_area_known_count"]
                else None,
                "unique_allocated_area_m2": group["unique_allocated_area_m2"],
            }
        )
    return rows


SCENARIO_PARAMETER_DEFINITIONS = {
    "dwelling_density_per_net_residential_ha": (
        "Illustrative conditional dwelling density applied to conditional net residential "
        "hectares (low/central/high 12/20/30); not calibrated to match observed gross-grid "
        "denominators, not a statutory density, height, floor-area or plot-size limit.",
        "dwellings_per_net_residential_hectare",
    ),
    "residential_share_of_available_land": (
        "Conditional share of screened available land assigned to residential use, "
        "including mixed-use areas; explicit analytical assumption.",
        "fraction",
    ),
    "public_space_infrastructure_deduction_share": (
        "Conditional share deducted for public space and infrastructure within "
        "residential land; explicit analytical assumption, not verified capacity.",
        "fraction",
    ),
    "constraint_overlay_deduction_share": (
        "Conditional share of constraint-overlay affected unoccupied land deducted "
        "from available land; overlay intersection is not a standalone prohibition "
        "and this factor is an explicit analytical assumption.",
        "fraction",
    ),
    "realization_rate_within_horizon": (
        "Conditional share of theoretical capacity assumed realized under a linear "
        "delivery schedule over delivery_period_years; prorated to each validated "
        "remaining overlap period and not a delivery forecast.",
        "fraction",
    ),
    "delivery_period_years": (
        "Parameterized linear delivery period in years; used for prorated within-overlap "
        "delivery and gross annual-equivalent comparison with historical completions; "
        "not a forecast schedule.",
        "years",
    ),
    "residents_per_additional_dwelling": (
        "Conditional residents per additional dwelling used to express resident "
        "capacity; not a demographic forecast or statutory occupancy standard.",
        "residents_per_dwelling",
    ),
}


def _scenario_assumption_rows(
    municipality_code,
    scenario_version,
    scenarios,
    density_context,
    assumptions_source_basis,
):
    rows = []
    for scenario_name in ("low", "central", "high"):
        for key in spatial_capacity.CAPACITY_SCENARIO_KEYS:
            definition, unit = SCENARIO_PARAMETER_DEFINITIONS[key]
            rows.append(
                {
                    "municipality_code": str(municipality_code),
                    "scenario_version": scenario_version,
                    "row_type": "scenario_parameter",
                    "scenario_id": scenario_name,
                    "parameter": key,
                    "value": scenarios[scenario_name][key],
                    "unit": unit,
                    "status": "conditional_assumption",
                    "definition": definition,
                    "source_basis": assumptions_source_basis,
                }
            )
    for row in density_context:
        metric = str(row.get("metric") or "")
        if metric == "gross_grid_recorded_dwellings_per_gross_ha":
            value = _number(row.get("median"))
            definition = (
                "Observed phase 8A residential gross-grid density context "
                f"(group={row.get('geographic_group')}, composition={row.get('composition')}, "
                f"q25={row.get('q25')}, median={row.get('median')}, q75={row.get('q75')}, "
                f"cells={row.get('cell_count')}); gross-grid denominator differs from conditional net residential land, so this is contextual plausibility only, not a calibrated transfer or statutory limit."
            )
            unit = str(row.get("unit") or "recorded_dwellings_per_gross_grid_hectare")
        elif metric == "mapped_residential_footprint_coverage_pct":
            value = _number(row.get("value"))
            definition = (
                "Observed phase 8A mapped residential footprint coverage percentage; "
                "context only, not available development land."
            )
            unit = "percent"
        else:
            continue
        if value is None:
            continue
        rows.append(
            {
                "municipality_code": str(municipality_code),
                "scenario_version": scenario_version,
                "row_type": "observed_density_context",
                "scenario_id": "context",
                "parameter": f"{metric}:{row.get('geographic_group')}:{row.get('composition')}",
                "value": value,
                "unit": unit,
                "status": "observed_context_not_statutory_limit",
                "definition": definition,
                "source_basis": "phase8a_residential_density.csv",
            }
        )
    gross_context_summary = []
    footprint_context_summary = []
    for row in density_context:
        metric = str(row.get("metric") or "")
        if metric == "gross_grid_recorded_dwellings_per_gross_ha":
            gross_context_summary.append(
                f"{row.get('geographic_group')}/{row.get('composition')}:median={row.get('median')} (q25={row.get('q25')}, q75={row.get('q75')}, n={row.get('cell_count')})"
            )
        elif metric == "mapped_residential_footprint_coverage_pct":
            footprint_context_summary.append(f"coverage_pct={row.get('value')}")
    local_density_context = (
        ("; observed_gross_grid_context=" + " | ".join(sorted(gross_context_summary)))
        if gross_context_summary
        else "; observed_gross_grid_context=unavailable"
    ) + (
        ("; observed_mapped_footprint_context=" + " | ".join(sorted(footprint_context_summary)))
        if footprint_context_summary
        else ""
    )
    for parameter, value, definition in (
        (
            "constraint_overlay_layer_scope",
            "legally_binding_and_potentially_limiting_overlay",
            "Applicable constraint geometry used for the conditional overlay deduction includes dissolved legally_binding and potentially_limiting available layers; advisory/analytical layers remain contextual.",
        ),
        (
            "physical_occupation_deduction",
            "mapped_footprints_dissolved_then_union_with_constraint_deduction",
            "Mapped footprint occupation is excluded first; constraint deduction applies only to constraint-covered unoccupied land to avoid double counting.",
        ),
        (
            "existing_dwelling_handling",
            "deduct_existing_dwellings_from_additional_for_redevelopment_separate_replacement_potential",
            "Existing registered residential dwellings are counted once on unique allocated geometry; redevelopment replacement potential is reported separately from additional capacity.",
        ),
        (
            "functional_use_classification",
            "official_functional_name_pattern_descriptive_not_legal_determination",
            "Functional use classes (mixed-use residential, residential, mixed-use other, non-residential) are descriptive mapping from official functional use codes/names; they are not legal eligibility determinations by themselves.",
        ),
        (
            "redevelopment_replacement_scenario",
            "full_existing_redevelopment_stock_affected_and_replaced_only_within_gross_new_capacity_no_demolition_predicted",
            "Redevelopment areas are reported under an explicit full-replacement accounting scenario for stock-flow reconciliation: existing registered dwellings on the redevelopment site (when exact) are shown as old stock affected/removed, gross new-build capacity replaces up to that stock, and any shortfall is an unreplaced stock loss. This is not a demolition prediction; unknown existing stock yields bounds and withheld exact stock metrics.",
        ),
        (
            "density_calibration_limits",
            "illustrative_12_20_30_not_statistically_calibrated_against_gross_grid_denominator",
            "The 12/20/30 dwellings per net residential hectare defaults are illustrative conditional assumptions. Phase 8A observed gross-grid density includes all land uses in gross cells and is not denominator-compatible with conditional net residential land after footprint/constraint/deduction screens; observed context is used only for plausibility/order-of-magnitude context, not as a calibrated transfer or statutory limit."
            + local_density_context,
        ),
        (
            "existing_building_assignment_and_partial_stock",
            "global_unique_building_id_assignment_strict_interior_then_lexicographic_boundary_tie_break_observed_lower_bound_available_only_partial",
            "Each registered building ID is assigned once globally to eligible unique geometry; strict interior contains wins, shared edge/vertex boundary hits use deterministic lexicographic plan/area tie-break. Available-only point coverage, missing dwelling attributes, missing point geometry or duplicate IDs are partial observables and cannot be exact inputs to replacement or net stock metrics.",
        ),
        (
            "demand_comparison_temporal_and_concept_semantics",
            "remaining_annual_demand_slice_after_max_planning_asof_effective_date_linear_schedule_and_gross_net_loss_concepts_separate",
            "Demand comparison uses exact planning reference cutoff max(as-of, effective_date_max), validated remaining annual construction requirement rows with linear partial-year proration, scenario realization rate and delivery period prorated to remaining overlap, status allowlist, nonnegative gross/loss semantic checks while signed occupied change is allowed, zero/negative denominators yield no ratio, and separate gross new-build vs gross requirement, contextual signed net vs occupied requirement, replacement vs exogenous losses and historical gross completions vs gross annual equivalent.",
        ),
        (
            "area_specific_rule_coverage",
            "verified_adapter_rules_condition_scope_and_remaining_unverified_areas_disclosed",
            "Verified area-specific planning regulation/condition records are linked by exact plan/area ID with document/page and scope; areas without a supplied area-specific record are marked not_supplied_unverified, not verified absence. Numeric capacity does not claim compliance with untranslated height, floor-area, plot-size, agreement, study or sequencing rules and remains explicitly conditional on unmodelled/unverified rules.",
        ),
    ):
        rows.append(
            {
                "municipality_code": str(municipality_code),
                "scenario_version": scenario_version,
                "row_type": "method_boundary",
                "scenario_id": "all",
                "parameter": parameter,
                "value": value,
                "unit": "text",
                "status": "analytical_assumption_not_legal_determination",
                "definition": definition,
                "source_basis": assumptions_source_basis,
            }
        )
    return rows


def _demand_header_fields(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        return list(reader.fieldnames or [])


CONSUMABLE_DEMAND_STATUSES = {
    "conditional_scenario",
    "validated",
    "validated_with_limitations",
    "observed",
    "limited",
}
REQUIRED_DEMAND_HORIZON_COLUMNS = {
    "scenario_id",
    "municipality_code",
    "opening_year",
    "horizon_year",
    "years_projected",
    "additional_occupied_requirement",
    "cumulative_gross_new_construction",
    "cumulative_losses",
}
REQUIRED_DEMAND_ANNUAL_COLUMNS = {
    "scenario_id",
    "year",
    "status",
    "annual_additional_occupied_requirement",
    "gross_new_construction",
    "losses",
}


def _comparison_date(value):
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _comparison_positive_divide(numerator, denominator):
    if numerator is None or denominator is None or denominator <= 0:
        return None
    return numerator / denominator


def _comparison_row_skeleton(code, scenario_name, scenario_version):
    return {
        "municipality_code": code,
        "capacity_scenario_id": scenario_name,
        "capacity_scenario_version": scenario_version,
        "comparison_status": None,
        "comparison_reason": "",
        "demand_scenario_id": None,
        "demographic_scenario": None,
        "assumption_profile": None,
        "stock_scenario": None,
        "demand_status": None,
        "demand_opening_year": None,
        "demand_horizon_year": None,
        "demand_accounting_years_projected": None,
        "capacity_planning_as_of_date": None,
        "capacity_plan_effective_date_max": None,
        "capacity_reference_cutoff_date": None,
        "remaining_overlap_start_year": None,
        "remaining_overlap_end_year": None,
        "remaining_overlap_years": None,
        "annual_slice_status": None,
        "demand_units": None,
        "capacity_units": "dwellings_and_residents",
        "units_compatible": False,
        "demand_full_horizon_additional_occupied_requirement": None,
        "demand_full_horizon_gross_new_construction_requirement": None,
        "demand_full_horizon_cumulative_losses": None,
        "remaining_additional_occupied_requirement": None,
        "remaining_gross_new_construction_requirement": None,
        "remaining_exogenous_losses_requirement": None,
        "remaining_replacement_need_within_occupied_gap": None,
        "historical_mean_annual_completions": None,
        "historical_window_years": None,
        "capacity_conditionality_status": None,
        "conditional_gross_new_build_capacity_dwellings": None,
        "theoretical_additional_capacity_dwellings": None,
        "conditional_net_stock_change_capacity_dwellings": None,
        "capacity_replacement_units_dwellings": None,
        "capacity_unreplaced_stock_loss_dwellings": None,
        "capacity_existing_stock_affected_dwellings": None,
        "capacity_additional_lower_bound": None,
        "capacity_additional_upper_bound": None,
        "capacity_signed_net_lower_bound": None,
        "capacity_signed_net_upper_bound": None,
        "capacity_replacement_lower_bound": None,
        "capacity_replacement_upper_bound": None,
        "conditional_realization_rate_within_horizon": None,
        "delivery_period_years": None,
        "linear_annual_realization_fraction": None,
        "conditional_deliverable_gross_dwellings_within_remaining_overlap": None,
        "conditional_deliverable_additional_dwellings_within_remaining_overlap": None,
        "conditional_deliverable_replacement_units_within_remaining_overlap": None,
        "conditional_deliverable_signed_net_stock_change_within_remaining_overlap": None,
        "conditional_gross_annual_equivalent_dwellings_per_year": None,
        "conditional_additional_annual_equivalent_dwellings_per_year": None,
        "gross_comparison_assumption": None,
        "gross_capacity_minus_gross_new_construction_requirement_dwellings": None,
        "gross_capacity_vs_gross_new_construction_requirement_contextual_ratio": None,
        "net_stock_change_minus_additional_occupied_requirement_dwellings": None,
        "net_stock_change_vs_additional_occupied_requirement_contextual_ratio": None,
        "replacement_units_minus_exogenous_losses_requirement_dwellings": None,
        "replacement_units_vs_exogenous_losses_requirement_contextual_ratio": None,
        "gross_annual_equivalent_minus_historical_mean_annual_completions": None,
        "gross_annual_equivalent_vs_historical_mean_annual_completions_ratio": None,
        "households_change_context": None,
        "population_change_context": None,
        "conditionality": None,
        "limitations": None,
    }


def _fill_comparison_capacity(row, summary, scenario):
    if not summary:
        return
    gross = _number(summary.get("gross_new_stock_capacity_dwellings"))
    if gross is None:
        gross = _number(summary.get("conditional_gross_capacity_dwellings"))
    row.update(
        {
            "capacity_conditionality_status": summary.get("capacity_status"),
            "conditional_gross_new_build_capacity_dwellings": gross,
            "theoretical_additional_capacity_dwellings": _number(
                summary.get("potential_additional_dwellings")
            ),
            "conditional_net_stock_change_capacity_dwellings": _number(
                summary.get("signed_net_stock_change_dwellings")
            ),
            "capacity_replacement_units_dwellings": _number(
                summary.get("replacement_or_redevelopment_capacity_dwellings")
            ),
            "capacity_unreplaced_stock_loss_dwellings": _number(
                summary.get("unreplaced_stock_loss_dwellings")
            ),
            "capacity_existing_stock_affected_dwellings": _number(
                summary.get("existing_stock_affected_dwellings")
            ),
            "capacity_additional_lower_bound": _number(
                summary.get("additional_capacity_lower_bound")
            ),
            "capacity_additional_upper_bound": _number(
                summary.get("additional_capacity_upper_bound")
            ),
            "capacity_signed_net_lower_bound": _number(
                summary.get("signed_net_stock_change_lower_bound")
            ),
            "capacity_signed_net_upper_bound": _number(
                summary.get("signed_net_stock_change_upper_bound")
            ),
            "capacity_replacement_lower_bound": _number(
                summary.get("replacement_capacity_lower_bound")
            ),
            "capacity_replacement_upper_bound": _number(
                summary.get("replacement_capacity_upper_bound")
            ),
            "conditional_realization_rate_within_horizon": scenario[
                "realization_rate_within_horizon"
            ],
            "delivery_period_years": scenario["delivery_period_years"],
        }
    )


def _prepare_demand_comparison(
    municipality,
    planning_info,
    demand_info,
    inventory_rows,
    summary_rows,
    scenarios,
    scenario_version,
    issues,
):
    code = str(municipality["code"])
    summary_by_scenario = {
        row.get("capacity_scenario_id"): row for row in summary_rows
    }
    planning_as_of = _comparison_date(planning_info.get("as_of")) or _comparison_date(
        (planning_info.get("summary") or {}).get("as_of_date")
    )
    effective_dates = [
        parsed
        for row in inventory_rows
        if _bool(row.get("analysis_included"))
        and str(row.get("plan_status") or "") == "effective"
        for parsed in [_comparison_date(row.get("effective_date"))]
        if parsed is not None
    ]
    effective_max = max(effective_dates) if effective_dates else None
    cutoff_candidates = [item for item in (planning_as_of, effective_max) if item is not None]
    cutoff_date = max(cutoff_candidates) if cutoff_candidates else None
    planning_as_of_text = planning_as_of.isoformat() if planning_as_of else None
    effective_max_text = effective_max.isoformat() if effective_max else None
    cutoff_text = cutoff_date.isoformat() if cutoff_date else None
    planning_dates = {
        "capacity_planning_as_of_date": planning_as_of_text,
        "capacity_plan_effective_date_max": effective_max_text,
        "capacity_reference_cutoff_date": cutoff_text,
    }
    has_redevelopment_scope = any(
        str(row.get("residential_opportunity_type") or "")
        == "redevelopment_transformation"
        and bool(row.get("capacity_relevant"))
        and _bool(row.get("analysis_included"))
        for row in inventory_rows
    )
    gross_assumption = (
        "full_replacement_redevelopment_gross_new_build_compared_with_gross_new_"
        "construction_requirement_replacement_units_not_added_again_and_exogenous_"
        "losses_shown_separately"
        if has_redevelopment_scope
        else "designated_and_mixed_gross_new_build_compared_with_gross_new_"
        "construction_requirement_replacement_and_losses_separately_reported"
    )

    def base_rows_for_unavailable(status, reason, conditionality, limitation):
        output = []
        for scenario_name in ("low", "central", "high"):
            scenario = scenarios[scenario_name]
            summary = summary_by_scenario.get(scenario_name, {})
            row = _comparison_row_skeleton(code, scenario_name, scenario_version)
            row.update(planning_dates)
            _fill_comparison_capacity(row, summary, scenario)
            row.update(
                {
                    "comparison_status": status,
                    "comparison_reason": reason,
                    "demand_units": "unverified_or_unavailable",
                    "units_compatible": False,
                    "gross_comparison_assumption": gross_assumption,
                    "conditionality": conditionality,
                    "limitations": limitation,
                }
            )
            output.append(row)
        return output

    rows = []
    summary_map = {}
    if demand_info is None:
        rows = base_rows_for_unavailable(
            "unavailable_housing_demand",
            "validated_housing_demand_dependency_unavailable",
            "unavailable_comparison_when_housing_demand_dependency_insufficient",
            "No validated compatible housing-demand run; comparison unavailable, never zero.",
        )
        for scenario_name in ("low", "central", "high"):
            summary_map[scenario_name] = "unavailable_housing_demand"
            summary_map[f"{scenario_name}_compatible"] = 0
            summary_map[f"{scenario_name}_incompatible"] = 0
        return rows, summary_map

    demand_rows = demand_info.get("horizon_rows") or []
    horizon_path = Path(
        demand_info.get("result_dir") or demand_info.get("destination") or "."
    ) / "horizon_summary.csv"
    fieldnames = demand_info.get("horizon_fieldnames")
    if not fieldnames:
        if horizon_path.is_file():
            fieldnames = _demand_header_fields(horizon_path)
        else:
            fieldnames = [key for row in demand_rows for key in row]
    missing_columns = sorted(REQUIRED_DEMAND_HORIZON_COLUMNS - set(fieldnames))
    if missing_columns:
        rows = base_rows_for_unavailable(
            "incompatible_demand_contract",
            "missing_demand_columns:" + ",".join(missing_columns),
            "unavailable_comparison_due_to_incompatible_demand_contract",
            "Housing-demand horizon_summary contract lacks required fields or units.",
        )
        for scenario_name in ("low", "central", "high"):
            summary_map[scenario_name] = "unavailable_incompatible_demand_contract"
            summary_map[f"{scenario_name}_compatible"] = 0
            summary_map[f"{scenario_name}_incompatible"] = 1
        return rows, summary_map
    if not demand_rows:
        rows = base_rows_for_unavailable(
            "unavailable_housing_demand_no_horizon_rows",
            "horizon_summary_empty",
            "unavailable_comparison_no_demand_horizon_rows",
            "No demand horizon rows available; comparison unavailable, never zero.",
        )
        for scenario_name in ("low", "central", "high"):
            summary_map[scenario_name] = "unavailable_no_demand_horizon_rows"
            summary_map[f"{scenario_name}_compatible"] = 0
            summary_map[f"{scenario_name}_incompatible"] = 0
        return rows, summary_map

    annual_rows_all = demand_info.get("construction_requirement_rows") or []
    annual_fieldnames = set(
        demand_info.get("construction_requirement_fieldnames")
        or [key for row in annual_rows_all for key in row]
    )
    annual_missing_columns = sorted(
        REQUIRED_DEMAND_ANNUAL_COLUMNS - annual_fieldnames
    )
    demand_rows_sorted = sorted(
        demand_rows,
        key=lambda row: (
            str(row.get("scenario_id") or ""),
            str(row.get("opening_year") or ""),
            str(row.get("horizon_year") or ""),
        ),
    )
    compatible_counts = Counter()
    incompatible_counts = Counter()
    capacity_unavailable_counts = Counter()
    for demand_row in demand_rows_sorted:
        reasons = []
        demand_code = str(demand_row.get("municipality_code") or "").strip()
        if demand_code and demand_code != code:
            reasons.append("incompatible_demand_municipality")
        opening_year = _int_or_none(demand_row.get("opening_year"))
        horizon_year = _int_or_none(demand_row.get("horizon_year"))
        years_raw = demand_row.get("years_projected")
        years_projected = _number(years_raw)
        horizon_values_valid = True
        if (
            opening_year is None
            or horizon_year is None
            or horizon_year <= opening_year
        ):
            reasons.append("incompatible_demand_horizon")
            horizon_values_valid = False
        if not horizon_values_valid:
            pass
        elif (
            years_projected is None
            or years_projected <= 0
            or abs(years_projected - round(years_projected)) > 1e-9
            or int(round(years_projected)) != horizon_year - opening_year
        ):
            reasons.append("incompatible_demand_years_projected")
            horizon_values_valid = False
        if cutoff_date is None:
            reasons.append("incompatible_planning_reference_dates_unavailable")
        elif horizon_year is not None and cutoff_date >= date(horizon_year, 12, 31):
            reasons.append("incompatible_plan_snapshot_outside_demand_horizon")
            horizon_values_valid = False
        demand_status = str(demand_row.get("status") or "").strip()
        if not demand_status:
            reasons.append("unavailable_demand_status_missing")
        elif demand_status == "unavailable":
            reasons.append("unavailable_demand_status_unavailable")
        elif demand_status == "rejected":
            reasons.append("unavailable_demand_status_rejected")
        elif demand_status == "validation_failed":
            reasons.append("unavailable_demand_status_validation_failed")
        elif demand_status not in CONSUMABLE_DEMAND_STATUSES:
            reasons.append("incompatible_unknown_demand_status")
        raw_numeric_fields = {
            "additional_occupied_requirement": demand_row.get(
                "additional_occupied_requirement"
            ),
            "cumulative_gross_new_construction": demand_row.get(
                "cumulative_gross_new_construction"
            ),
            "cumulative_losses": demand_row.get("cumulative_losses"),
        }
        parsed = {}
        nonnumeric = []
        for field, raw in raw_numeric_fields.items():
            if raw in (None, ""):
                parsed[field] = None
            else:
                value = _number(raw)
                if value is None:
                    nonnumeric.append(field)
                parsed[field] = value
        if nonnumeric:
            reasons.append("incompatible_demand_units_or_values")
        additional_required = parsed["additional_occupied_requirement"]
        gross_required = parsed["cumulative_gross_new_construction"]
        losses_required = parsed["cumulative_losses"]
        if additional_required is None or gross_required is None:
            if not nonnumeric:
                reasons.append("unavailable_demand_requirement_fields")
        if (
            gross_required is not None
            and gross_required < -1e-9
        ):
            reasons.append("incompatible_demand_negative_gross_or_losses")
        if losses_required is not None and losses_required < -1e-9:
            reasons.append("incompatible_demand_negative_gross_or_losses")
        historical_mean = _number(demand_row.get("historical_mean_annual_completions"))
        historical_window_years = _number(demand_row.get("historical_window_years"))
        units_compatible = not any(
            reason
            in {
                "incompatible_demand_units_or_values",
                "incompatible_demand_contract",
            }
            for reason in reasons
        )

        annual_by_year = {}
        replacement_need_available = True
        replacement_need_issue = None
        remaining_additional = None
        remaining_gross = None
        remaining_losses = None
        remaining_replacement_need = None
        overlap_years = None
        overlap_start = None
        overlap_end = None
        annual_slice_status = None
        if not reasons and horizon_values_valid:
            scenario_id = str(demand_row.get("scenario_id") or "")
            if not annual_rows_all:
                reasons.append("unavailable_demand_annual_slice")
            elif annual_missing_columns:
                reasons.append("incompatible_demand_annual_contract")
            else:
                matching = [
                    row
                    for row in annual_rows_all
                    if str(row.get("scenario_id") or "") == scenario_id
                ]
                if not matching:
                    reasons.append("unavailable_demand_annual_slice")
                else:
                    expected_years = set(range(opening_year + 1, horizon_year + 1))
                    annual_problem = False
                    for annual_row in matching:
                        annual_code = str(annual_row.get("municipality_code") or "").strip()
                        if annual_code and annual_code != code:
                            reasons.append("incompatible_demand_municipality")
                            annual_problem = True
                            break
                        annual_status = str(annual_row.get("status") or "").strip()
                        if not annual_status or annual_status in {
                            "unavailable",
                            "rejected",
                            "validation_failed",
                        }:
                            reasons.append(
                                f"unavailable_demand_status_{annual_status or 'missing'}"
                            )
                            annual_problem = True
                            break
                        if annual_status not in CONSUMABLE_DEMAND_STATUSES:
                            reasons.append("incompatible_unknown_demand_status")
                            annual_problem = True
                            break
                        year_value = _number(annual_row.get("year"))
                        if (
                            year_value is None
                            or abs(year_value - round(year_value)) > 1e-9
                        ):
                            reasons.append("incompatible_demand_annual_slice")
                            annual_problem = True
                            break
                        year = int(round(year_value))
                        if year in annual_by_year:
                            reasons.append("incompatible_demand_annual_slice")
                            annual_problem = True
                            break
                        raw_fields = {
                            "annual_additional_occupied_requirement": annual_row.get(
                                "annual_additional_occupied_requirement"
                            ),
                            "gross_new_construction": annual_row.get(
                                "gross_new_construction"
                            ),
                            "losses": annual_row.get("losses"),
                            "replacement_need_within_occupied_gap": annual_row.get(
                                "replacement_need_within_occupied_gap"
                            ),
                        }
                        parsed_annual = {}
                        for key, raw in raw_fields.items():
                            if key == "replacement_need_within_occupied_gap":
                                if raw in (None, ""):
                                    parsed_annual[key] = None
                                    replacement_need_available = False
                                    replacement_need_issue = (
                                        replacement_need_issue or "missing"
                                    )
                                    continue
                                value = _number(raw)
                                if value is None or value < -1e-9:
                                    parsed_annual[key] = None
                                    replacement_need_available = False
                                    replacement_need_issue = "invalid"
                                    continue
                                parsed_annual[key] = value
                                continue
                            value = _number(raw)
                            if value is None:
                                reasons.append("incompatible_demand_units_or_values")
                                annual_problem = True
                                break
                            parsed_annual[key] = value
                        if annual_problem:
                            break
                        if (
                            parsed_annual["gross_new_construction"] < -1e-9
                            or parsed_annual["losses"] < -1e-9
                        ):
                            reasons.append("incompatible_demand_negative_gross_or_losses")
                            annual_problem = True
                            break
                        annual_by_year[year] = parsed_annual
                    if not annual_problem and set(annual_by_year) != expected_years:
                        reasons.append("incompatible_demand_annual_slice")
                        annual_problem = True
                    if not annual_problem:
                        sum_additional = sum(
                            item["annual_additional_occupied_requirement"]
                            for item in annual_by_year.values()
                        )
                        sum_gross = sum(
                            item["gross_new_construction"]
                            for item in annual_by_year.values()
                        )
                        sum_losses = sum(
                            item["losses"] for item in annual_by_year.values()
                        )
                        tolerance = 1e-4 * max(
                            1.0,
                            abs(additional_required or 0.0),
                            abs(gross_required or 0.0),
                            abs(losses_required or 0.0),
                        )
                        if additional_required is not None and abs(
                            sum_additional - additional_required
                        ) > tolerance:
                            reasons.append("incompatible_demand_annual_slice_reconciliation")
                            annual_problem = True
                        if gross_required is not None and abs(
                            sum_gross - gross_required
                        ) > tolerance:
                            reasons.append("incompatible_demand_annual_slice_reconciliation")
                            annual_problem = True
                        if losses_required is not None and abs(
                            sum_losses - losses_required
                        ) > tolerance:
                            reasons.append("incompatible_demand_annual_slice_reconciliation")
                            annual_problem = True
                    if not annual_problem:
                        previous_gross = 0.0
                        previous_losses = 0.0
                        for year in sorted(annual_by_year):
                            item = annual_by_year[year]
                            raw_row = next(
                                row
                                for row in matching
                                if _int_or_none(row.get("year")) == year
                            )
                            cumulative_gross = raw_row.get(
                                "cumulative_gross_new_construction"
                            )
                            cumulative_losses = raw_row.get("cumulative_losses")
                            if cumulative_gross not in (None, ""):
                                value = _number(cumulative_gross)
                                if value is None or value < -1e-9:
                                    reasons.append(
                                        "incompatible_demand_annual_slice_reconciliation"
                                    )
                                    annual_problem = True
                                    break
                                previous_gross += item["gross_new_construction"]
                                if abs(value - previous_gross) > tolerance:
                                    reasons.append(
                                        "incompatible_demand_annual_slice_reconciliation"
                                    )
                                    annual_problem = True
                                    break
                                previous_gross = value
                            if cumulative_losses not in (None, ""):
                                value = _number(cumulative_losses)
                                if value is None or value < -1e-9:
                                    reasons.append(
                                        "incompatible_demand_annual_slice_reconciliation"
                                    )
                                    annual_problem = True
                                    break
                                previous_losses += item["losses"]
                                if abs(value - previous_losses) > tolerance:
                                    reasons.append(
                                        "incompatible_demand_annual_slice_reconciliation"
                                    )
                                    annual_problem = True
                                    break
                                previous_losses = value
                    if not annual_problem and cutoff_date is not None:
                        fractions = {}
                        for year in sorted(annual_by_year):
                            year_start = date(year, 1, 1)
                            year_end = date(year + 1, 1, 1)
                            if cutoff_date <= year_start:
                                fraction = 1.0
                            elif cutoff_date >= year_end:
                                fraction = 0.0
                            else:
                                fraction = (
                                    (year_end - cutoff_date).days
                                    / (year_end - year_start).days
                                )
                            fractions[year] = fraction
                        included_years = [
                            year for year, fraction in fractions.items() if fraction > 0
                        ]
                        if not included_years:
                            reasons.append(
                                "incompatible_plan_snapshot_outside_demand_horizon"
                            )
                        else:
                            overlap_start = min(included_years)
                            overlap_end = max(included_years)
                            overlap_years = sum(fractions.values())
                            remaining_additional = sum(
                                annual_by_year[year][
                                    "annual_additional_occupied_requirement"
                                ]
                                * fractions[year]
                                for year in included_years
                            )
                            remaining_gross = sum(
                                annual_by_year[year]["gross_new_construction"]
                                * fractions[year]
                                for year in included_years
                            )
                            remaining_losses = sum(
                                annual_by_year[year]["losses"] * fractions[year]
                                for year in included_years
                            )
                            if replacement_need_available and all(
                                annual_by_year[year][
                                    "replacement_need_within_occupied_gap"
                                ]
                                is not None
                                for year in included_years
                            ):
                                remaining_replacement_need = sum(
                                    annual_by_year[year][
                                        "replacement_need_within_occupied_gap"
                                    ]
                                    * fractions[year]
                                    for year in included_years
                                )
                            else:
                                remaining_replacement_need = None
                            has_partial_year = any(
                                0.0 < fraction < 1.0 for fraction in fractions.values()
                            )
                            annual_slice_status = (
                                "validated_annual_remaining_slice_prorated_linear_partial_year"
                                if has_partial_year
                                else "validated_annual_remaining_slice_full_remaining_years"
                            )

        for scenario_name in ("low", "central", "high"):
            scenario = scenarios[scenario_name]
            summary = summary_by_scenario.get(scenario_name, {})
            row = _comparison_row_skeleton(code, scenario_name, scenario_version)
            row.update(planning_dates)
            _fill_comparison_capacity(row, summary, scenario)
            gross_capacity = _number(
                row.get("conditional_gross_new_build_capacity_dwellings")
            )
            additional_exact = _number(
                row.get("theoretical_additional_capacity_dwellings")
            )
            net_exact = _number(
                row.get("conditional_net_stock_change_capacity_dwellings")
            )
            replacement_exact = _number(row.get("capacity_replacement_units_dwellings"))
            unreplaced_exact = _number(
                row.get("capacity_unreplaced_stock_loss_dwellings")
            )
            realization_rate = scenario["realization_rate_within_horizon"]
            delivery_period = scenario["delivery_period_years"]
            limitations = []
            scenario_reasons = list(reasons)
            capacity_unavailable = (
                gross_capacity is None
                or not str(summary.get("capacity_status") or "").startswith(
                    "conditional_capacity"
                )
            )
            row.update(
                {
                    "demand_scenario_id": demand_row.get("scenario_id"),
                    "demographic_scenario": demand_row.get("demographic_scenario"),
                    "assumption_profile": demand_row.get("assumption_profile"),
                    "stock_scenario": demand_row.get("stock_scenario"),
                    "demand_status": demand_status,
                    "demand_opening_year": opening_year,
                    "demand_horizon_year": horizon_year,
                    "demand_accounting_years_projected": years_projected,
                    "remaining_overlap_start_year": overlap_start,
                    "remaining_overlap_end_year": overlap_end,
                    "remaining_overlap_years": overlap_years,
                    "annual_slice_status": annual_slice_status,
                    "demand_units": "dwellings"
                    if units_compatible
                    else "incompatible_or_unverified",
                    "units_compatible": units_compatible,
                    "demand_full_horizon_additional_occupied_requirement": additional_required,
                    "demand_full_horizon_gross_new_construction_requirement": gross_required,
                    "demand_full_horizon_cumulative_losses": losses_required,
                    "remaining_additional_occupied_requirement": remaining_additional,
                    "remaining_gross_new_construction_requirement": remaining_gross,
                    "remaining_exogenous_losses_requirement": remaining_losses,
                    "remaining_replacement_need_within_occupied_gap": remaining_replacement_need,
                    "historical_mean_annual_completions": historical_mean,
                    "historical_window_years": historical_window_years,
                    "gross_comparison_assumption": gross_assumption,
                    "households_change_context": _number(
                        demand_row.get("households_change")
                    ),
                    "population_change_context": _number(
                        demand_row.get("population_change")
                    ),
                }
            )
            if scenario_reasons:
                comparison_status = sorted(set(scenario_reasons))[0]
                comparison_reason = ";".join(dict.fromkeys(scenario_reasons))
                limitations.append(comparison_reason)
                compatible = False
            elif capacity_unavailable:
                comparison_status = "unavailable_capacity"
                comparison_reason = (
                    "capacity_scenario_unavailable_no_comparable_dwellings"
                )
                limitations.append(comparison_reason)
                compatible = False
            else:
                compatible = True
                comparison_status = "conditional_demand_comparison"
                comparison_reason = ""
                if overlap_years is not None and overlap_years < (years_projected or 0) - 1e-9:
                    limitations.append(
                        "remaining_overlap_demand_slice_after_planning_reference_cutoff_not_full_horizon"
                    )
                if annual_slice_status and "partial_year" in annual_slice_status:
                    limitations.append(
                        "within_year_remaining_demand_slice_prorated_linearly_from_annual_requirement_output"
                    )
                if additional_exact is None or net_exact is None:
                    limitations.append(
                        "capacity_additional_net_replacement_exact_unavailable_partial_existing_stock_bounds_published_gross_comparison_only"
                    )
                if remaining_replacement_need is None:
                    limitations.append(
                        "replacement_need_within_occupied_gap_unavailable_not_zero"
                    )
                    if replacement_need_issue == "invalid":
                        limitations.append(
                            "replacement_need_within_occupied_gap_missing_or_invalid_not_zero"
                        )
                if historical_mean is None:
                    limitations.append("historical_construction_rate_unavailable")
                limitations.append(
                    "gross_capacity_compared_with_gross_new_construction_requirement_under_explicit_redevelopment_and_removal_accounting_no_replacement_double_counting"
                )
                limitations.append(
                    "net_stock_change_and_additional_occupied_requirement_compared_as_contextual_signed_difference_not_occupancy_reserve_or_reuse_satisfaction"
                )
                limitations.append(
                    "conditional_linear_realization_schedule_prorated_to_remaining_overlap_planning_assumption_not_delivery_forecast"
                )
            if compatible:
                overlap_years_value = overlap_years or 0.0
                if delivery_period and delivery_period > 0:
                    linear_fraction = min(
                        1.0, overlap_years_value / float(delivery_period)
                    )
                else:
                    linear_fraction = 0.0
                row["linear_annual_realization_fraction"] = linear_fraction
                schedule_factor = (
                    realization_rate * linear_fraction
                    if delivery_period and delivery_period > 0
                    else None
                )
                annual_rate_factor = (
                    realization_rate / float(delivery_period)
                    if delivery_period and delivery_period > 0
                    else None
                )
                deliverable_gross = (
                    gross_capacity * schedule_factor
                    if gross_capacity is not None and schedule_factor is not None
                    else None
                )
                deliverable_additional = (
                    additional_exact * schedule_factor
                    if additional_exact is not None and schedule_factor is not None
                    else None
                )
                deliverable_replacement = (
                    replacement_exact * schedule_factor
                    if replacement_exact is not None and schedule_factor is not None
                    else None
                )
                deliverable_net = (
                    net_exact * schedule_factor
                    if net_exact is not None and schedule_factor is not None
                    else None
                )
                gross_annual_equivalent = (
                    gross_capacity * annual_rate_factor
                    if gross_capacity is not None and annual_rate_factor is not None
                    else None
                )
                additional_annual_equivalent = (
                    additional_exact * annual_rate_factor
                    if additional_exact is not None and annual_rate_factor is not None
                    else None
                )
                gross_diff = (
                    gross_capacity - remaining_gross
                    if gross_capacity is not None and remaining_gross is not None
                    else None
                )
                gross_ratio = _comparison_positive_divide(
                    gross_capacity, remaining_gross
                )
                net_diff = (
                    net_exact - remaining_additional
                    if net_exact is not None and remaining_additional is not None
                    else None
                )
                net_ratio = _comparison_positive_divide(
                    net_exact, remaining_additional
                )
                replacement_diff = (
                    replacement_exact - remaining_losses
                    if replacement_exact is not None and remaining_losses is not None
                    else None
                )
                replacement_ratio = _comparison_positive_divide(
                    replacement_exact, remaining_losses
                )
                annual_diff = (
                    gross_annual_equivalent - historical_mean
                    if gross_annual_equivalent is not None and historical_mean is not None
                    else None
                )
                annual_ratio = _comparison_positive_divide(
                    gross_annual_equivalent, historical_mean
                )
                row.update(
                    {
                        "conditional_deliverable_gross_dwellings_within_remaining_overlap": deliverable_gross,
                        "conditional_deliverable_additional_dwellings_within_remaining_overlap": deliverable_additional,
                        "conditional_deliverable_replacement_units_within_remaining_overlap": deliverable_replacement,
                        "conditional_deliverable_signed_net_stock_change_within_remaining_overlap": deliverable_net,
                        "conditional_gross_annual_equivalent_dwellings_per_year": gross_annual_equivalent,
                        "conditional_additional_annual_equivalent_dwellings_per_year": additional_annual_equivalent,
                        "gross_capacity_minus_gross_new_construction_requirement_dwellings": gross_diff,
                        "gross_capacity_vs_gross_new_construction_requirement_contextual_ratio": gross_ratio,
                        "net_stock_change_minus_additional_occupied_requirement_dwellings": net_diff,
                        "net_stock_change_vs_additional_occupied_requirement_contextual_ratio": net_ratio,
                        "replacement_units_minus_exogenous_losses_requirement_dwellings": replacement_diff,
                        "replacement_units_vs_exogenous_losses_requirement_contextual_ratio": replacement_ratio,
                        "gross_annual_equivalent_minus_historical_mean_annual_completions": annual_diff,
                        "gross_annual_equivalent_vs_historical_mean_annual_completions_ratio": annual_ratio,
                    }
                )
                explicit_unreplaced = (
                    f";full_replacement_scenario_unreplaced_capacity_stock_loss={unreplaced_exact}"
                    if unreplaced_exact is not None
                    else ""
                )
                conditionality = (
                    "conditional_planning_capacity_vs_conditional_demand_remaining_overlap_"
                    "slice_dwellings_only_gross_and_net_concepts_distinct_not_demand_"
                    "satisfaction_or_delivery_forecast" + explicit_unreplaced
                )
                compatible_counts[scenario_name] += 1
            else:
                if comparison_status == "unavailable_capacity":
                    capacity_unavailable_counts[scenario_name] += 1
                else:
                    incompatible_counts[scenario_name] += 1
                conditionality = (
                    "unavailable_or_incompatible_comparison_not_zero_not_satisfaction_or_coverage"
                )
            row["comparison_status"] = comparison_status
            row["comparison_reason"] = comparison_reason
            row["conditionality"] = conditionality
            row["limitations"] = "; ".join(dict.fromkeys(limitations))
            rows.append(row)
    for scenario_name in ("low", "central", "high"):
        compatible = compatible_counts.get(scenario_name, 0)
        incompatible = incompatible_counts.get(scenario_name, 0)
        if compatible and not incompatible:
            summary_map[scenario_name] = "conditional_demand_comparison_available"
        elif compatible:
            summary_map[scenario_name] = (
                "conditional_demand_comparison_available_with_incompatible_rows"
            )
        elif capacity_unavailable_counts.get(scenario_name, 0) and not incompatible:
            summary_map[scenario_name] = "unavailable_capacity"
        else:
            summary_map[scenario_name] = "unavailable_or_incompatible_demand_comparison"
        summary_map[f"{scenario_name}_compatible"] = compatible
        summary_map[f"{scenario_name}_incompatible"] = incompatible
    return rows, summary_map


def _strip_internal_fields(row):
    return {
        key: value
        for key, value in row.items()
        if not str(key).startswith("_")
    }


def _build_checks(
    municipality,
    planning_info,
    spatial_info,
    demand_info,
    inventory_rows,
    capacity_rows,
    summary_rows,
    condition_rows,
    comparison_rows,
    scenario_version,
    scenarios,
    issues,
    demand_summary_map,
    opportunity_coverage_rows=None,
    existing_assignment_summary=None,
):
    code = str(municipality["code"])
    checks = []
    for issue in issues:
        checks.append(
            {
                "municipality_code": code,
                "check_id": "",
                "layer_or_source": issue.get("layer") or issue.get("source_id") or "capacity",
                "feature_class": issue.get("feature_class"),
                "check": issue.get("check"),
                "status": CHECK_STATUS_MAP.get(issue.get("status", STATUS_LIMITED), issue.get("status")),
                "observed_value": issue.get("observed_value"),
                "expected_or_threshold": issue.get("expected_or_threshold"),
                "unit": issue.get("unit"),
                "affected_count": issue.get("affected_count"),
                "detail": issue.get("detail"),
                "source_id": issue.get("source_id"),
                "reference_date": issue.get("reference_date"),
            }
        )
    reference_date = (
        str(planning_info.get("as_of") or "")
        or date.today().isoformat()
    )
    checks.append(
        _check_row(
            code,
            layer_or_source="spatial_8a_dependency",
            feature_class="dependency",
            check="dependency_spatial_8a_validated",
            status=(
                STATUS_VALIDATED
                if spatial_info.get("checkpoint", {}).get("state") == "complete"
                else STATUS_LIMITED
                if spatial_info.get("checkpoint", {}).get("state") == "complete_with_limitations"
                else STATUS_UNAVAILABLE
            ),
            observed_value=spatial_info.get("analytical_fingerprint"),
            expected_or_threshold="validated phase 8A spatial run, supported contract 1.2.0",
            unit="analytical fingerprint",
            affected_count=0,
            detail=(
                f"state={spatial_info.get('checkpoint', {}).get('state')}; "
                f"contract={spatial_info.get('geospatial_contract', {}).get('contract_version')}; "
                f"parcel_data_status={spatial_info.get('parcel_data_status')}; "
                f"building_data_status={spatial_info.get('building_data_status')}"
            ),
            source_id="spatial_8a_run",
            reference_date=reference_date,
        )
    )
    checks.append(
        _check_row(
            code,
            layer_or_source="spatial_planning_dependency",
            feature_class="dependency",
            check="dependency_spatial_planning_validated",
            status=STATUS_VALIDATED
            if planning_info.get("state") == "complete"
            else STATUS_LIMITED,
            observed_value=planning_info.get("analytical_fingerprint"),
            expected_or_threshold="validated phase 8B spatial-planning run, output/analytical contract 1.1.0",
            unit="analytical fingerprint",
            affected_count=0,
            detail=(
                f"state={planning_info.get('state')}; as_of={planning_info.get('as_of')}; "
                f"contract={planning_info.get('contract_version')}; "
                f"upstream_spatial={planning_info.get('upstream_spatial_fingerprint')}"
            ),
            source_id="spatial_planning_run",
            reference_date=reference_date,
        )
    )
    checks.append(
        _check_row(
            code,
            layer_or_source="spatial_planning_dependency",
            feature_class="dependency",
            check="dependency_planning_spatial_match",
            status=STATUS_VALIDATED
            if str(planning_info.get("upstream_spatial_fingerprint"))
            == str(spatial_info.get("analytical_fingerprint"))
            else STATUS_REJECTED,
            observed_value=planning_info.get("upstream_spatial_fingerprint"),
            expected_or_threshold=str(spatial_info.get("analytical_fingerprint")),
            unit="analytical fingerprint",
            affected_count=0
            if str(planning_info.get("upstream_spatial_fingerprint"))
            == str(spatial_info.get("analytical_fingerprint"))
            else 1,
            detail="Spatial-planning upstream spatial fingerprint matches selected phase 8A spatial run",
            source_id="spatial_planning_run",
            reference_date=reference_date,
        )
    )
    if demand_info is None:
        demand_status = STATUS_UNAVAILABLE
        demand_detail = "No validated compatible housing-demand run supplied or discovered"
    else:
        demand_status = (
            STATUS_VALIDATED if demand_info.get("state") == "complete" else STATUS_LIMITED
        )
        demand_detail = (
            f"state={demand_info.get('state')}; "
            f"contract={demand_info.get('contract_version')}; "
            f"opening_year={demand_info.get('opening_year')}; "
            f"horizon_year={demand_info.get('horizon_year')}; "
            f"horizon_rows={len(demand_info.get('horizon_rows') or [])}"
        )
    checks.append(
        _check_row(
            code,
            layer_or_source="housing_demand_dependency",
            feature_class="dependency",
            check="dependency_housing_demand_validated",
            status=demand_status,
            observed_value=(
                demand_info.get("analytical_fingerprint")
                if demand_info is not None
                else None
            ),
            expected_or_threshold="validated housing-demand run, supported analytical contract 1.0.0",
            unit="analytical fingerprint",
            affected_count=0 if demand_info is not None else 1,
            detail=demand_detail,
            source_id="housing_demand_run",
            reference_date=reference_date,
        )
    )
    effective_rows = [
        row
        for row in inventory_rows
        if _bool(row.get("analysis_included"))
        and str(row.get("plan_status") or "") == "effective"
    ]
    effective_capacity_relevant = [
        row for row in effective_rows if _bool(row.get("capacity_relevant"))
    ]
    checks.append(
        _check_row(
            code,
            layer_or_source="residential_area_inventory",
            feature_class="plan_area",
            check="inventory_effective_plan_only",
            status=STATUS_VALIDATED
            if len(effective_capacity_relevant)
            == sum(1 for row in capacity_rows if row.get("capacity_scenario_id") == "central"
                   and _bool(row.get("capacity_relevant")))
            else STATUS_REJECTED,
            observed_value=len(effective_capacity_relevant),
            expected_or_threshold="only effective, analysis-included planning areas may be capacity-relevant",
            unit="plan areas",
            affected_count=max(
                0,
                sum(1 for row in capacity_rows if row.get("capacity_scenario_id") == "central"
                    and _bool(row.get("capacity_relevant")))
                - len(effective_capacity_relevant),
            ),
            detail=(
                f"inventory_rows={len(inventory_rows)}; effective_rows={len(effective_rows)}; "
                f"capacity_relevant={len(effective_capacity_relevant)}"
            ),
            source_id="spatial_planning_run",
            reference_date=reference_date,
        )
    )
    regulation_missing = [
        row
        for row in effective_rows
        if _bool(row.get("capacity_relevant"))
        and (
            row.get("regulation_status") != "present"
            or row.get("applicable_regulation_count") in (0, "0", None, "")
            or not str(row.get("valid_regulation_ids") or "").strip()
        )
    ]
    checks.append(
        _check_row(
            code,
            layer_or_source="plan_regulations",
            feature_class="regulation",
            check="inventory_regulation_verification",
            status=(
                STATUS_UNAVAILABLE
                if not effective_rows
                else STATUS_LIMITED
                if regulation_missing
                else STATUS_VALIDATED
            ),
            observed_value=len(effective_capacity_relevant) - len(regulation_missing),
            expected_or_threshold="capacity-relevant areas require applicable verified linked regulations",
            unit="plan areas",
            affected_count=len(regulation_missing),
            detail=(
                f"effective_areas={len(effective_rows)}; capacity_relevant={len(effective_capacity_relevant)}; "
                f"missing_or_unverified_regulations={len(regulation_missing)}"
            ),
            source_id="spatial_planning_run",
            reference_date=reference_date,
        )
    )
    conflict_rows = [
        row
        for row in effective_rows
        if row.get("regulation_identifier_conflict_status")
        == "unresolved_identifier_discrepancy"
    ]
    checks.append(
        _check_row(
            code,
            layer_or_source="plan_regulations",
            feature_class="regulation",
            check="regulation_identifier_discrepancy_handling",
            status=STATUS_LIMITED if conflict_rows else STATUS_VALIDATED,
            observed_value=len(conflict_rows),
            expected_or_threshold="area-specific rules with unresolved PDF/GIS identifier discrepancies are quarantined, not silently reassigned",
            unit="plan areas",
            affected_count=len(conflict_rows),
            detail=(
                f"areas_with_identifier_conflict={len(conflict_rows)}; "
                "exact plan/area regulation matching only; no suffix or fuzzy fallback"
            ),
            source_id="spatial_planning_run",
            reference_date=reference_date,
        )
    )
    checks.append(
        _check_row(
            code,
            layer_or_source="capacity_assumptions",
            feature_class="scenario",
            check="capacity_scenarios_versioned",
            status=STATUS_VALIDATED,
            observed_value=scenario_version,
            expected_or_threshold="explicit versioned low/central/high scenario definitions",
            unit="scenario version",
            affected_count=0,
            detail="Scenario parameter bounds and low/central/high ordering validated",
            source_id="capacity_assumptions",
            reference_date=reference_date,
        )
    )
    # K1: consume verified phase 8B eligibility consistently and never promote
    # upstream conflicts, rejections or limited-only evidence.
    eligibility_violations = []
    for row in effective_rows:
        upstream_status = str(
            row.get("upstream_resolved_residential_eligibility_status") or ""
        )
        upstream_eligible = str(
            row.get("upstream_resolved_residential_eligible") or ""
        )
        resolved_status = str(row.get("residential_eligibility_status") or "")
        capacity_relevant = _bool(row.get("capacity_relevant"))
        if capacity_relevant and (
            upstream_eligible != "yes"
            or upstream_status
            not in {"explicit_from_regulation", "explicit_from_verified_regulation"}
        ):
            eligibility_violations.append(
                f"{row.get('plan_id')}::{row.get('area_id')}: capacity target from non-definitive upstream status {upstream_status!r}/{upstream_eligible!r}"
            )
        if capacity_relevant and (
            "conflict" in upstream_status.casefold()
            or "conflict" in resolved_status.casefold()
            or upstream_status in {"rejected", "limited_regulation_evidence_not_definitive"}
        ):
            eligibility_violations.append(
                f"{row.get('plan_id')}::{row.get('area_id')}: conflict or rejection promoted to capacity"
            )
        if upstream_status in {"rejected"} and str(row.get("residential_eligible")) != "unknown":
            eligibility_violations.append(
                f"{row.get('plan_id')}::{row.get('area_id')}: rejected upstream eligibility was rewritten"
            )
        if capacity_relevant and _int_or_none(row.get("applicable_regulation_count")) == 0 and _bool(
            row.get("regulation_limited_evidence_present")
        ):
            eligibility_violations.append(
                f"{row.get('plan_id')}::{row.get('area_id')}: limited-only regulation treated as definitive"
            )
    checks.append(
        _check_row(
            code,
            layer_or_source="residential_area_inventory",
            feature_class="eligibility",
            check="inventory_eligibility_upstream_integrity",
            status=STATUS_VALIDATED if not eligibility_violations else STATUS_REJECTED,
            observed_value=len(effective_capacity_relevant),
            expected_or_threshold="capacity only from verified 8B eligibility; upstream conflict/rejection/limited-only evidence never promoted",
            unit="plan areas",
            affected_count=len(eligibility_violations),
            detail="; ".join(eligibility_violations[:10])
            or "Declared and upstream eligibility preserved; no conflict or limited-only promotion",
            source_id="spatial_planning_run",
            reference_date=reference_date,
        )
    )
    area_rule_counts = Counter(
        str(
            row.get("area_specific_regulation_coverage_status")
            or row.get("area_specific_regulation_status")
            or "not_supplied_unverified"
        )
        for row in effective_capacity_relevant
    )
    area_rule_incomplete = sum(
        count
        for value, count in area_rule_counts.items()
        if value in {
            "not_supplied_unverified",
            "unresolved_identifier_discrepancy",
            "limited_rule_evidence_not_definitive",
        }
    )
    checks.append(
        _check_row(
            code,
            layer_or_source="plan_regulations",
            feature_class="regulation",
            check="area_specific_rule_coverage",
            status=(
                STATUS_UNAVAILABLE
                if not effective_capacity_relevant
                else STATUS_LIMITED
                if area_rule_incomplete or area_rule_counts.get("verified_rule", 0)
                else STATUS_LIMITED
            ),
            observed_value=area_rule_counts.get("verified_rule", 0),
            expected_or_threshold="verified area-specific conditions distinguished from unverified missing coverage; coverage never treated as verified absence or compliance",
            unit="plan areas",
            affected_count=area_rule_incomplete,
            detail=(
                f"verified_rule={area_rule_counts.get('verified_rule', 0)}; "
                f"limited={area_rule_counts.get('limited_rule_evidence_not_definitive', 0)}; "
                f"unresolved={area_rule_counts.get('unresolved_identifier_discrepancy', 0)}; "
                f"not_supplied_unverified={area_rule_counts.get('not_supplied_unverified', 0)}"
            ),
            source_id="spatial_planning_run",
            reference_date=reference_date,
        )
    )
    # Scenario bounds, per-area stock-flow arithmetic and partial-stock bounds.
    bound_violations = []
    stock_flow_violations = []
    by_area = defaultdict(dict)
    no_capacity_fields = (
        "conditional_net_residential_area_m2",
        "gross_theoretical_capacity_dwellings",
        "conditional_gross_capacity_dwellings",
        "replacement_or_redevelopment_capacity_dwellings",
        "potential_additional_dwellings",
        "potential_resident_capacity",
        "gross_new_stock_capacity_dwellings",
        "positive_additional_dwellings",
        "unreplaced_stock_loss_dwellings",
        "signed_net_stock_change_dwellings",
        "existing_stock_affected_dwellings",
        "removed_stock_dwellings",
    )
    ordered_increasing_fields = (
        "conditional_net_residential_area_m2",
        "gross_theoretical_capacity_dwellings",
        "conditional_gross_capacity_dwellings",
        "replacement_or_redevelopment_capacity_dwellings",
        "potential_additional_dwellings",
        "positive_additional_dwellings",
        "potential_resident_capacity",
        "signed_net_stock_change_dwellings",
        "gross_new_stock_capacity_dwellings",
    )
    ordered_decreasing_fields = ("unreplaced_stock_loss_dwellings",)
    exact_stock_fields = (
        "existing_stock_affected_dwellings",
        "removed_stock_dwellings",
        "replacement_or_redevelopment_capacity_dwellings",
        "potential_additional_dwellings",
        "positive_additional_dwellings",
        "potential_resident_capacity",
        "unreplaced_stock_loss_dwellings",
        "signed_net_stock_change_dwellings",
    )
    bound_pairs = (
        ("existing_stock_affected", "existing_stock_affected_lower_bound", "existing_stock_affected_upper_bound", "existing_stock_affected_dwellings"),
        ("removed_stock", "removed_stock_lower_bound", "removed_stock_upper_bound", "removed_stock_dwellings"),
        ("replacement", "replacement_capacity_lower_bound", "replacement_capacity_upper_bound", "replacement_or_redevelopment_capacity_dwellings"),
        ("additional", "additional_capacity_lower_bound", "additional_capacity_upper_bound", "potential_additional_dwellings"),
        ("resident", "resident_capacity_lower_bound", "resident_capacity_upper_bound", "potential_resident_capacity"),
        ("unreplaced_loss", "unreplaced_stock_loss_lower_bound", "unreplaced_stock_loss_upper_bound", "unreplaced_stock_loss_dwellings"),
        ("signed_net", "signed_net_stock_change_lower_bound", "signed_net_stock_change_upper_bound", "signed_net_stock_change_dwellings"),
    )
    tolerance = 1e-3

    def close_enough(left, right):
        return left is not None and right is not None and abs(left - right) <= tolerance

    for row in capacity_rows:
        key = (str(row.get("plan_id")), str(row.get("area_id")))
        by_area[key][str(row.get("capacity_scenario_id"))] = row
        if not _bool(row.get("capacity_relevant")):
            for field in no_capacity_fields:
                if _number(row.get(field)) is not None:
                    bound_violations.append(
                        f"{key}: non-relevant area carries {field}"
                    )
                    break
    for key, scenario_map in by_area.items():
        low, central, high = (
            scenario_map.get("low"),
            scenario_map.get("central"),
            scenario_map.get("high"),
        )
        if not (low and central and high):
            bound_violations.append(f"{key}: missing scenario row")
            continue
        for field in ordered_increasing_fields:
            values = [_number(scenario_map[name].get(field)) for name in ("low", "central", "high")]
            present = [value for value in values if value is not None]
            if present and len(present) != len(values):
                bound_violations.append(f"{key}: inconsistent scenario availability for {field}")
            elif len(present) == len(values) and not (
                values[0] <= values[1] + tolerance and values[1] <= values[2] + tolerance
            ):
                bound_violations.append(f"{key}: {field} is not ordered low<=central<=high")
        for field in ordered_decreasing_fields:
            values = [_number(scenario_map[name].get(field)) for name in ("low", "central", "high")]
            present = [value for value in values if value is not None]
            if present and len(present) != len(values):
                bound_violations.append(f"{key}: inconsistent scenario availability for {field}")
            elif len(present) == len(values) and not (
                values[0] >= values[1] - tolerance and values[1] >= values[2] - tolerance
            ):
                bound_violations.append(f"{key}: {field} is not ordered low>=central>=high")
        for scenario_name in ("low", "central", "high"):
            row = scenario_map[scenario_name]
            label = f"{key}[{scenario_name}]"
            status = str(row.get("capacity_status") or "")
            gross = _number(row.get("conditional_gross_capacity_dwellings"))
            evaluated = status.startswith("conditional_capacity") and gross is not None
            if not evaluated:
                if _bool(row.get("capacity_relevant")):
                    for field in no_capacity_fields:
                        if _number(row.get(field)) is not None:
                            bound_violations.append(
                                f"{label}: unavailable/missing-input row carries {field}"
                            )
                            break
                continue
            net = _number(row.get("conditional_net_residential_area_m2"))
            available = _number(row.get("conditional_available_land_after_occupation_m2"))
            deduction = _number(row.get("constraint_deduction_area_m2"))
            gross_area = _number(row.get("gross_designated_area_m2"))
            gross_theoretical = _number(row.get("gross_theoretical_capacity_dwellings"))
            residents = _number(row.get("residents_per_additional_dwelling"))
            if net is not None and net < -tolerance:
                bound_violations.append(f"{label}: negative net residential area")
            if gross_area is not None and net is not None and net > gross_area + tolerance:
                bound_violations.append(f"{label}: net residential area exceeds gross allocated area")
            if deduction is not None and deduction < -tolerance:
                bound_violations.append(f"{label}: negative constraint deduction")
            if deduction is not None and available is not None and deduction > available + tolerance:
                bound_violations.append(f"{label}: constraint deduction exceeds available land")
            if gross_theoretical is not None and gross_theoretical < gross - tolerance:
                bound_violations.append(f"{label}: conditional gross exceeds gross theoretical capacity")
            if gross < -tolerance:
                bound_violations.append(f"{label}: negative conditional gross capacity")
            opportunity_type = str(row.get("residential_opportunity_type") or "")
            is_redevelopment = opportunity_type == "redevelopment_transformation"
            existing_status = str(row.get("existing_dwelling_data_status") or "")
            observed_existing = _number(row.get("existing_dwelling_count_observed"))
            if observed_existing is None:
                observed_existing = _number(row.get("existing_dwelling_count"))
            stock_status = str(row.get("stock_flow_accounting_status") or "")
            gross_new = _number(row.get("gross_new_stock_capacity_dwellings"))
            if gross_new is not None and not close_enough(gross_new, gross):
                stock_flow_violations.append(
                    f"{label}: gross new stock capacity {gross_new} != conditional gross {gross}"
                )
            if is_redevelopment and existing_status.startswith("partial"):
                for field in exact_stock_fields:
                    if _number(row.get(field)) is not None:
                        stock_flow_violations.append(
                            f"{label}: partial existing stock must withhold exact {field}"
                        )
                if stock_status != "unavailable_existing_stock_incomplete_bounds_only":
                    stock_flow_violations.append(
                        f"{label}: partial redevelopment lacks expected stock-flow status"
                    )
                if observed_existing is not None:
                    expected_bounds = {
                        "existing_stock_affected_lower_bound": observed_existing,
                        "existing_stock_affected_upper_bound": None,
                        "removed_stock_lower_bound": observed_existing,
                        "removed_stock_upper_bound": None,
                        "replacement_capacity_lower_bound": min(gross, observed_existing),
                        "replacement_capacity_upper_bound": gross,
                        "additional_capacity_lower_bound": 0.0,
                        "additional_capacity_upper_bound": max(0.0, gross - observed_existing),
                        "resident_capacity_lower_bound": 0.0,
                        "resident_capacity_upper_bound": max(0.0, gross - observed_existing)
                        * (residents or 0.0),
                        "unreplaced_stock_loss_lower_bound": max(0.0, observed_existing - gross),
                        "unreplaced_stock_loss_upper_bound": None,
                        "signed_net_stock_change_lower_bound": None,
                        "signed_net_stock_change_upper_bound": gross - observed_existing,
                    }
                    for field, expected in expected_bounds.items():
                        stored = _number(row.get(field))
                        if expected is None:
                            if stored is not None:
                                stock_flow_violations.append(
                                    f"{label}: {field} must be unavailable for partial stock, got {stored}"
                                )
                        elif not close_enough(stored, expected):
                            stock_flow_violations.append(
                                f"{label}: {field}={stored} expected {expected}"
                            )
            else:
                for field in exact_stock_fields:
                    if _number(row.get(field)) is None:
                        stock_flow_violations.append(
                            f"{label}: exact stock-flow field {field} unavailable without partial-existing basis"
                        )
                replacement = _number(row.get("replacement_or_redevelopment_capacity_dwellings"))
                additional = _number(row.get("potential_additional_dwellings"))
                positive = _number(row.get("positive_additional_dwellings"))
                resident_capacity = _number(row.get("potential_resident_capacity"))
                unreplaced = _number(row.get("unreplaced_stock_loss_dwellings"))
                signed_net = _number(row.get("signed_net_stock_change_dwellings"))
                affected = _number(row.get("existing_stock_affected_dwellings"))
                removed = _number(row.get("removed_stock_dwellings"))
                if None not in (replacement, additional, positive, unreplaced, signed_net, affected, removed):
                    if positive < -tolerance or unreplaced < -tolerance or replacement < -tolerance:
                        stock_flow_violations.append(f"{label}: negative non-loss stock-flow component")
                    if not close_enough(replacement + positive, gross):
                        stock_flow_violations.append(
                            f"{label}: replacement + positive additions does not equal gross new build capacity"
                        )
                    if not close_enough((gross_new or 0.0) - (removed or 0.0), signed_net):
                        stock_flow_violations.append(
                            f"{label}: gross_new - removed does not equal signed net stock change"
                        )
                    if not close_enough(positive - unreplaced, signed_net):
                        stock_flow_violations.append(
                            f"{label}: positive additions - unreplaced loss does not equal signed net stock change"
                        )
                    if is_redevelopment:
                        if not close_enough(affected, removed):
                            stock_flow_violations.append(f"{label}: redevelopment affected/removed mismatch")
                        if observed_existing is not None and not close_enough(removed, observed_existing):
                            stock_flow_violations.append(f"{label}: removed stock differs from complete existing stock")
                        if not close_enough(replacement, min(gross, removed)):
                            stock_flow_violations.append(f"{label}: replacement differs from min(gross, existing)")
                        if not close_enough(positive, max(0.0, gross - removed)):
                            stock_flow_violations.append(f"{label}: positive additions differ from max(0, gross-existing)")
                        if not close_enough(unreplaced, max(0.0, removed - gross)):
                            stock_flow_violations.append(f"{label}: unreplaced loss differs from max(0, existing-gross)")
                    else:
                        if not (
                            close_enough(affected, 0.0)
                            and close_enough(removed, 0.0)
                            and close_enough(replacement, 0.0)
                            and close_enough(unreplaced, 0.0)
                        ):
                            stock_flow_violations.append(f"{label}: non-redevelopment area carries stock removal/replacement")
                        if not close_enough(additional, gross) or not close_enough(positive, gross):
                            stock_flow_violations.append(f"{label}: designated/mixed addition differs from gross capacity")
                        if not close_enough(signed_net, gross):
                            stock_flow_violations.append(f"{label}: designated/mixed net stock change differs from gross capacity")
                    if residents is not None and resident_capacity is not None and not close_enough(
                        resident_capacity, additional * residents
                    ):
                        bound_violations.append(f"{label}: resident capacity mismatch")
            if residents is not None:
                gross_residents = _number(row.get("conditional_gross_resident_capacity"))
                if gross_residents is not None and not close_enough(gross_residents, gross * residents):
                    bound_violations.append(f"{label}: conditional gross resident capacity mismatch")
            for pair_name, low_field, up_field, exact_field in bound_pairs:
                low_value = _number(row.get(low_field))
                up_value = _number(row.get(up_field))
                exact_value = _number(row.get(exact_field))
                if low_value is not None and up_value is not None and low_value > up_value + tolerance:
                    bound_violations.append(f"{label}: {pair_name} lower bound exceeds upper bound")
                if pair_name != "signed_net":
                    if low_value is not None and low_value < -tolerance:
                        bound_violations.append(f"{label}: negative {pair_name} lower bound")
                    if up_value is not None and up_value < -tolerance:
                        bound_violations.append(f"{label}: negative {pair_name} upper bound")
                if exact_value is not None:
                    if not (
                        close_enough(low_value, exact_value)
                        and close_enough(up_value, exact_value)
                    ):
                        stock_flow_violations.append(
                            f"{label}: {pair_name} bounds do not equal exact value"
                        )
    checks.append(
        _check_row(
            code,
            layer_or_source="area_capacity",
            feature_class="capacity",
            check="capacity_scenario_bounds",
            status=STATUS_VALIDATED if not bound_violations else STATUS_REJECTED,
            observed_value=len(capacity_rows),
            expected_or_threshold="nonnegative bounded capacity; low<=central<=high; gross/net/deduction and partial-stock bounds hold",
            unit="capacity rows",
            affected_count=len(bound_violations),
            detail="; ".join(bound_violations[:10])
            or "All scenario bounds, ordering and partial-stock bounds hold",
            source_id="capacity_assumptions",
            reference_date=reference_date,
        )
    )
    checks.append(
        _check_row(
            code,
            layer_or_source="area_capacity",
            feature_class="stock_flow",
            check="capacity_stock_flow_accounting",
            status=STATUS_VALIDATED if not stock_flow_violations else STATUS_REJECTED,
            observed_value=len(capacity_rows),
            expected_or_threshold="gross - removed = signed net = positive additions - unreplaced loss; partial existing stock withholds exact replacement/net metrics and publishes justified bounds",
            unit="capacity rows",
            affected_count=len(stock_flow_violations),
            detail="; ".join(stock_flow_violations[:10])
            or "All per-area stock-flow identities and partial-stock bounds hold",
            source_id="capacity_assumptions",
            reference_date=reference_date,
        )
    )
    # K2: global unique building assignment and observed partial stock reconciliation.
    assignment_violations = []
    if existing_assignment_summary is not None:
        point_status = str(existing_assignment_summary.get("point_data_status") or "")
        if point_status == "unavailable":
            if existing_assignment_summary.get("assigned_building_count") not in (0, None):
                assignment_violations.append("unavailable point data carries assigned buildings")
        else:
            if not existing_assignment_summary.get("assignment_reconciled", False):
                assignment_violations.append("global building/dwelling assignment not reconciled")
            assigned_ids = 0
            assigned_dwellings = 0.0
            for row in inventory_rows:
                status = str(row.get("existing_dwelling_data_status") or "")
                observed = _number(row.get("existing_dwelling_count_observed"))
                if status == "unavailable_missing_area_geometry" or _bool(
                    row.get("_geometry_missing")
                ):
                    if any(
                        _number(row.get(field)) is not None
                        for field in (
                            "existing_dwelling_count_observed",
                            "existing_dwelling_count_lower_bound",
                            "existing_dwelling_count_upper_bound",
                        )
                    ):
                        assignment_violations.append(
                            f"{row.get('plan_id')}::{row.get('area_id')}: missing area geometry published existing stock count"
                        )
                    continue
                if observed is None:
                    assignment_violations.append(
                        f"{row.get('plan_id')}::{row.get('area_id')}: missing observed count"
                    )
                    continue
                assigned_ids += _int_or_none(row.get("_assigned_building_count")) or 0
                assigned_dwellings += observed
                lower = _number(row.get("existing_dwelling_count_lower_bound"))
                upper = _number(row.get("existing_dwelling_count_upper_bound"))
                if lower is None or not close_enough(lower, observed):
                    assignment_violations.append(
                        f"{row.get('plan_id')}::{row.get('area_id')}: partial lower bound differs from observed count"
                    )
                if status == "complete":
                    if upper is None or not close_enough(upper, observed):
                        assignment_violations.append(
                            f"{row.get('plan_id')}::{row.get('area_id')}: complete stock lacks exact upper bound"
                        )
                    if point_status != "complete":
                        assignment_violations.append(
                            f"{row.get('plan_id')}::{row.get('area_id')}: stock marked complete from non-complete point coverage"
                        )
                else:
                    if upper is not None:
                        assignment_violations.append(
                            f"{row.get('plan_id')}::{row.get('area_id')}: partial stock carries exact upper bound"
                        )
            expected_ids = _int_or_none(
                existing_assignment_summary.get("assigned_building_count")
            )
            expected_dwellings = _number(
                existing_assignment_summary.get("assigned_dwelling_count")
            )
            if expected_ids is None or assigned_ids != expected_ids:
                assignment_violations.append(
                    f"assigned building ID reconciliation mismatch: {assigned_ids} vs {expected_ids}"
                )
            if expected_dwellings is None or not close_enough(
                assigned_dwellings, expected_dwellings
            ):
                assignment_violations.append(
                    f"assigned dwelling reconciliation mismatch: {assigned_dwellings} vs {expected_dwellings}"
                )
            capacity_ids = sum(
                _int_or_none(row.get("_assigned_building_count")) or 0
                for row in inventory_rows
                if _bool(row.get("capacity_relevant"))
            )
            capacity_dwellings = sum(
                _number(row.get("existing_dwelling_count_observed")) or 0.0
                for row in inventory_rows
                if _bool(row.get("capacity_relevant"))
            )
            if _int_or_none(
                existing_assignment_summary.get("capacity_relevant_assigned_building_count")
            ) != capacity_ids:
                assignment_violations.append(
                    "capacity-relevant assigned building reconciliation mismatch"
                )
            if not close_enough(
                capacity_dwellings,
                _number(
                    existing_assignment_summary.get(
                        "capacity_relevant_assigned_dwelling_count"
                    )
                ),
            ):
                assignment_violations.append(
                    "capacity-relevant assigned dwelling reconciliation mismatch"
                )
    checks.append(
        _check_row(
            code,
            layer_or_source="existing_dwellings",
            feature_class="existing_stock",
            check="existing_dwelling_assignment_reconciliation",
            status=STATUS_VALIDATED if not assignment_violations else STATUS_REJECTED,
            observed_value=(
                existing_assignment_summary.get("assigned_dwelling_count")
                if existing_assignment_summary is not None
                else None
            ),
            expected_or_threshold="each registered building ID assigned once globally; per-area observed lower bounds reconcile to unique assigned IDs and dwellings; complete only when point coverage complete",
            unit="dwellings",
            affected_count=len(assignment_violations),
            detail="; ".join(assignment_violations[:10])
            or (
                "No global assignment summary supplied"
                if existing_assignment_summary is None
                else "Unique building and dwelling assignment reconciles"
            ),
            source_id="spatial_8a_run",
            reference_date=reference_date,
        )
    )
    # Summary reconciliation against rows.
    arithmetic_violations = []
    for summary in summary_rows:
        scenario_name = summary.get("capacity_scenario_id")
        selected = [
            row
            for row in capacity_rows
            if row.get("capacity_scenario_id") == scenario_name
        ]
        evaluated = [
            row
            for row in selected
            if _bool(row.get("capacity_relevant"))
            and str(row.get("capacity_status") or "").startswith("conditional_capacity")
            and _number(row.get("conditional_gross_capacity_dwellings")) is not None
        ]
        if summary.get("capacity_candidate_area_count") != sum(
            1 for row in selected if _bool(row.get("capacity_relevant"))
        ):
            arithmetic_violations.append(f"{scenario_name}: candidate count mismatch")
        if summary.get("capacity_evaluated_area_count") != len(evaluated):
            arithmetic_violations.append(f"{scenario_name}: evaluated count mismatch")

        def sum_numeric(field):
            values = [
                _number(row.get(field))
                for row in evaluated
                if _number(row.get(field)) is not None
            ]
            return float(sum(values)) if values else None

        def sum_exact(field):
            if not evaluated:
                return None
            values = [_number(row.get(field)) for row in evaluated]
            if any(value is None for value in values):
                return None
            return float(sum(values))

        numeric_fields = (
            "unique_allocated_area_m2",
            "gross_designated_area_m2",
            "existing_mapped_footprint_area_m2",
            "existing_dwelling_count",
            "conditional_net_residential_area_m2",
            "gross_theoretical_capacity_dwellings",
            "conditional_gross_capacity_dwellings",
            "gross_new_stock_capacity_dwellings",
        )
        exact_fields = (
            "existing_stock_affected_dwellings",
            "removed_stock_dwellings",
            "replacement_or_redevelopment_capacity_dwellings",
            "potential_additional_dwellings",
            "positive_additional_dwellings",
            "potential_resident_capacity",
            "unreplaced_stock_loss_dwellings",
            "signed_net_stock_change_dwellings",
        )
        bound_fields = (
            "existing_stock_affected_lower_bound",
            "existing_stock_affected_upper_bound",
            "removed_stock_lower_bound",
            "removed_stock_upper_bound",
            "replacement_capacity_lower_bound",
            "replacement_capacity_upper_bound",
            "additional_capacity_lower_bound",
            "additional_capacity_upper_bound",
            "resident_capacity_lower_bound",
            "resident_capacity_upper_bound",
            "unreplaced_stock_loss_lower_bound",
            "unreplaced_stock_loss_upper_bound",
            "signed_net_stock_change_lower_bound",
            "signed_net_stock_change_upper_bound",
            "existing_dwelling_count_lower_bound",
            "existing_dwelling_count_upper_bound",
        )
        for field in numeric_fields:
            expected = sum_numeric(field)
            stored = _number(summary.get(field))
            if expected is None and stored is not None:
                arithmetic_violations.append(f"{scenario_name}: {field} expected null")
            elif expected is not None and (
                stored is None or abs(stored - expected) > tolerance
            ):
                arithmetic_violations.append(
                    f"{scenario_name}: {field} stored={stored} expected={expected}"
                )
        for field in exact_fields:
            expected = sum_exact(field)
            stored = _number(summary.get(field))
            if expected is None and stored is not None:
                arithmetic_violations.append(
                    f"{scenario_name}: exact {field} expected null for partial stock"
                )
            elif expected is not None and (
                stored is None or abs(stored - expected) > tolerance
            ):
                arithmetic_violations.append(
                    f"{scenario_name}: exact {field} stored={stored} expected={expected}"
                )
        for field in bound_fields:
            if not evaluated:
                expected = None
            else:
                values = [_number(row.get(field)) for row in evaluated]
                expected = (
                    None
                    if any(value is None for value in values)
                    else float(sum(values))
                )
            stored = _number(summary.get(field))
            if expected is None and stored is not None:
                arithmetic_violations.append(f"{scenario_name}: bound {field} expected null")
            elif expected is not None and (
                stored is None or abs(stored - expected) > tolerance
            ):
                arithmetic_violations.append(
                    f"{scenario_name}: bound {field} stored={stored} expected={expected}"
                )
        for scenario_bound in (
            ("additional_capacity_lower_bound", "additional_capacity_upper_bound", "potential_additional_dwellings"),
            ("signed_net_stock_change_lower_bound", "signed_net_stock_change_upper_bound", "signed_net_stock_change_dwellings"),
            ("replacement_capacity_lower_bound", "replacement_capacity_upper_bound", "replacement_or_redevelopment_capacity_dwellings"),
            ("resident_capacity_lower_bound", "resident_capacity_upper_bound", "potential_resident_capacity"),
            ("unreplaced_stock_loss_lower_bound", "unreplaced_stock_loss_upper_bound", "unreplaced_stock_loss_dwellings"),
            ("existing_stock_affected_lower_bound", "existing_stock_affected_upper_bound", "existing_stock_affected_dwellings"),
            ("removed_stock_lower_bound", "removed_stock_upper_bound", "removed_stock_dwellings"),
        ):
            lower = _number(summary.get(scenario_bound[0]))
            upper = _number(summary.get(scenario_bound[1]))
            exact_value = _number(summary.get(scenario_bound[2]))
            if lower is not None and upper is not None and lower > upper + tolerance:
                arithmetic_violations.append(
                    f"{scenario_name}: {scenario_bound[0]} exceeds upper bound"
                )
            if exact_value is not None and not (
                close_enough(lower, exact_value) and close_enough(upper, exact_value)
            ):
                arithmetic_violations.append(
                    f"{scenario_name}: exact {scenario_bound[2]} differs from bounds"
                )
        existing_complete = bool(evaluated) and all(
            str(row.get("existing_dwelling_data_status") or "") == "complete"
            for row in evaluated
        )
        exact_available = bool(evaluated) and all(
            _number(row.get(field)) is not None
            for row in evaluated
            for field in exact_fields
        )
        expected_stock_status = (
            "unavailable_no_evaluated_areas"
            if not evaluated
            else "exact_conditional_full_replacement_complete_existing_stock"
            if existing_complete and exact_available
            else "partial_existing_stock_bounds_only"
        )
        if str(summary.get("stock_flow_accounting_status") or "") != expected_stock_status:
            arithmetic_violations.append(
                f"{scenario_name}: stock_flow_accounting_status mismatch"
            )
        if _bool(summary.get("existing_dwelling_data_complete")) != existing_complete:
            arithmetic_violations.append(
                f"{scenario_name}: existing_dwelling_data_complete mismatch"
            )
    checks.append(
        _check_row(
            code,
            layer_or_source="capacity_summary",
            feature_class="capacity",
            check="capacity_arithmetic_reconciliation",
            status=STATUS_VALIDATED if not arithmetic_violations else STATUS_REJECTED,
            observed_value=len(summary_rows),
            expected_or_threshold="municipality summary totals, exact fields, partial-stock bounds and counts equal evaluated area rows",
            unit="scenarios",
            affected_count=len(arithmetic_violations),
            detail="; ".join(arithmetic_violations[:10])
            or "All summary totals, exact stock fields and bounds reconcile to area capacity rows",
            source_id="capacity_summary",
            reference_date=reference_date,
        )
    )
    coverage_violations = []
    if opportunity_coverage_rows is not None:
        if inventory_rows and not opportunity_coverage_rows:
            coverage_violations.append("nonempty inventory has no opportunity coverage rows")
        else:
            coverage_count = sum(
                _int_or_none(row.get("count")) or 0 for row in opportunity_coverage_rows
            )
            if coverage_count != len(inventory_rows):
                coverage_violations.append(
                    f"coverage count {coverage_count} != inventory rows {len(inventory_rows)}"
                )
            coverage_gross_known = sum(
                _int_or_none(row.get("gross_area_known_count")) or 0
                for row in opportunity_coverage_rows
            )
            inventory_gross_known = sum(
                1 for row in inventory_rows if _number(row.get("gross_area_m2")) is not None
            )
            if coverage_gross_known != inventory_gross_known:
                coverage_violations.append("coverage known gross area count mismatch")
            coverage_gross = sum(
                _number(row.get("gross_area_m2")) or 0.0
                for row in opportunity_coverage_rows
            )
            inventory_gross = sum(
                _number(row.get("gross_area_m2")) or 0.0 for row in inventory_rows
            )
            if abs(coverage_gross - inventory_gross) > tolerance:
                coverage_violations.append("coverage gross area sum mismatch")
            coverage_unique = sum(
                _number(row.get("unique_allocated_area_m2")) or 0.0
                for row in opportunity_coverage_rows
            )
            inventory_unique = sum(
                _number(row.get("unique_allocated_area_m2")) or 0.0
                for row in inventory_rows
            )
            if abs(coverage_unique - inventory_unique) > tolerance:
                coverage_violations.append("coverage unique allocated area sum mismatch")
    checks.append(
        _check_row(
            code,
            layer_or_source="opportunity_coverage",
            feature_class="coverage",
            check="opportunity_coverage_reconciliation",
            status=STATUS_VALIDATED if not coverage_violations else STATUS_REJECTED,
            observed_value=len(opportunity_coverage_rows or []),
            expected_or_threshold="opportunity coverage groups reconcile counts, known gross area and unique allocated geometry to the full inventory including non-modelled and unknown-geometry opportunities",
            unit="coverage groups",
            affected_count=len(coverage_violations),
            detail="; ".join(coverage_violations[:10])
            or "Opportunity coverage reconciles to inventory",
            source_id="residential_area_inventory",
            reference_date=reference_date,
        )
    )
    # K5: demand comparison integrity, temporal compatibility, concept matching and
    # signed/nonnegative semantics.
    comparison_violations = []
    computed_fields = (
        "linear_annual_realization_fraction",
        "conditional_deliverable_gross_dwellings_within_remaining_overlap",
        "conditional_deliverable_additional_dwellings_within_remaining_overlap",
        "conditional_deliverable_replacement_units_within_remaining_overlap",
        "conditional_deliverable_signed_net_stock_change_within_remaining_overlap",
        "conditional_gross_annual_equivalent_dwellings_per_year",
        "conditional_additional_annual_equivalent_dwellings_per_year",
        "gross_capacity_minus_gross_new_construction_requirement_dwellings",
        "gross_capacity_vs_gross_new_construction_requirement_contextual_ratio",
        "net_stock_change_minus_additional_occupied_requirement_dwellings",
        "net_stock_change_vs_additional_occupied_requirement_contextual_ratio",
        "replacement_units_minus_exogenous_losses_requirement_dwellings",
        "replacement_units_vs_exogenous_losses_requirement_contextual_ratio",
        "gross_annual_equivalent_minus_historical_mean_annual_completions",
        "gross_annual_equivalent_vs_historical_mean_annual_completions_ratio",
    )
    for row in comparison_rows:
        status = str(row.get("comparison_status") or "")
        label = (
            f"{row.get('capacity_scenario_id')}::{row.get('demand_scenario_id')}"
        )
        compatible = status.startswith("conditional_demand_comparison")
        if not compatible and any(row.get(field) not in (None, "") for field in computed_fields):
            comparison_violations.append(
                f"{label}: computed comparison present for non-comparable status"
            )
        if row.get("units_compatible") in (False, "False") and not status.startswith(
            ("incompatible", "unavailable", "conditional", "validation_failed")
        ):
            comparison_violations.append(
                f"{label}: inconsistent units/status"
            )
        if not compatible:
            continue
        if row.get("units_compatible") not in (True, "True"):
            comparison_violations.append(f"{label}: compatible comparison lacks compatible units")
        opening = _int_or_none(row.get("demand_opening_year"))
        horizon = _int_or_none(row.get("demand_horizon_year"))
        years = _number(row.get("demand_accounting_years_projected"))
        overlap_years = _number(row.get("remaining_overlap_years"))
        if (
            opening is None
            or horizon is None
            or years is None
            or years <= 0
            or abs(years - round(years)) > 1e-9
            or int(round(years)) != horizon - opening
        ):
            comparison_violations.append(f"{label}: inconsistent demand accounting years")
        if overlap_years is None or overlap_years <= 0:
            comparison_violations.append(f"{label}: remaining overlap years unavailable/nonpositive")
        elif years is not None and overlap_years > years + tolerance:
            comparison_violations.append(f"{label}: remaining overlap exceeds demand horizon")
        start_year = _int_or_none(row.get("remaining_overlap_start_year"))
        end_year = _int_or_none(row.get("remaining_overlap_end_year"))
        if (
            opening is not None
            and horizon is not None
            and (
                start_year is None
                or end_year is None
                or start_year < opening + 1
                or end_year > horizon
                or end_year < start_year
            )
        ):
            comparison_violations.append(f"{label}: remaining overlap year bounds invalid")
        if not str(row.get("annual_slice_status") or "").startswith("validated_annual"):
            comparison_violations.append(f"{label}: remaining demand annual slice not validated")
        gross_required = _number(
            row.get("demand_full_horizon_gross_new_construction_requirement")
        )
        losses_required = _number(row.get("demand_full_horizon_cumulative_losses"))
        remaining_gross = _number(
            row.get("remaining_gross_new_construction_requirement")
        )
        remaining_losses = _number(
            row.get("remaining_exogenous_losses_requirement")
        )
        remaining_additional = _number(
            row.get("remaining_additional_occupied_requirement")
        )
        if gross_required is not None and gross_required < -tolerance:
            comparison_violations.append(f"{label}: negative full-horizon gross requirement")
        if losses_required is not None and losses_required < -tolerance:
            comparison_violations.append(f"{label}: negative full-horizon losses requirement")
        if remaining_gross is not None and remaining_gross < -tolerance:
            comparison_violations.append(f"{label}: negative remaining gross requirement")
        if remaining_losses is not None and remaining_losses < -tolerance:
            comparison_violations.append(f"{label}: negative remaining losses requirement")
        remaining_replacement_need = _number(
            row.get("remaining_replacement_need_within_occupied_gap")
        )
        if remaining_replacement_need is not None and remaining_replacement_need < -tolerance:
            comparison_violations.append(
                f"{label}: negative remaining replacement need"
            )
        gross_capacity = _number(
            row.get("conditional_gross_new_build_capacity_dwellings")
        )
        realization = _number(row.get("conditional_realization_rate_within_horizon"))
        delivery = _number(row.get("delivery_period_years"))
        linear_fraction = _number(row.get("linear_annual_realization_fraction"))
        if gross_capacity is None:
            comparison_violations.append(f"{label}: compatible comparison lacks gross capacity")
        if delivery is None or delivery <= 0:
            comparison_violations.append(f"{label}: delivery period must be positive")
        if overlap_years is not None and delivery is not None and delivery > 0 and linear_fraction is not None:
            expected_fraction = min(1.0, overlap_years / delivery)
            if abs(linear_fraction - expected_fraction) > tolerance:
                comparison_violations.append(f"{label}: linear realization fraction mismatch")
        if (
            gross_capacity is not None
            and realization is not None
            and delivery is not None
            and delivery > 0
        ):
            expected_deliverable = (
                gross_capacity * realization * (linear_fraction or 0.0)
            )
            stored_deliverable = _number(
                row.get("conditional_deliverable_gross_dwellings_within_remaining_overlap")
            )
            if stored_deliverable is None or abs(stored_deliverable - expected_deliverable) > tolerance:
                comparison_violations.append(f"{label}: deliverable gross capacity mismatch")
            expected_annual = gross_capacity * realization / delivery
            stored_annual = _number(
                row.get("conditional_gross_annual_equivalent_dwellings_per_year")
            )
            if stored_annual is None or abs(stored_annual - expected_annual) > tolerance:
                comparison_violations.append(f"{label}: gross annual equivalent mismatch")
            if remaining_gross is not None:
                expected_diff = gross_capacity - remaining_gross
                stored_diff = _number(
                    row.get(
                        "gross_capacity_minus_gross_new_construction_requirement_dwellings"
                    )
                )
                if stored_diff is None or abs(stored_diff - expected_diff) > tolerance:
                    comparison_violations.append(f"{label}: gross difference mismatch")
            stored_ratio = _number(
                row.get("gross_capacity_vs_gross_new_construction_requirement_contextual_ratio")
            )
            if remaining_gross is None or remaining_gross <= 0:
                if stored_ratio is not None:
                    comparison_violations.append(f"{label}: contextual ratio with zero/negative denominator")
            else:
                expected_ratio = gross_capacity / remaining_gross
                if stored_ratio is None or abs(stored_ratio - expected_ratio) > tolerance:
                    comparison_violations.append(f"{label}: gross contextual ratio mismatch")
        additional = _number(row.get("theoretical_additional_capacity_dwellings"))
        net_capacity = _number(
            row.get("conditional_net_stock_change_capacity_dwellings")
        )
        replacement = _number(row.get("capacity_replacement_units_dwellings"))
        deliverable_additional = _number(
            row.get("conditional_deliverable_additional_dwellings_within_remaining_overlap")
        )
        deliverable_net = _number(
            row.get("conditional_deliverable_signed_net_stock_change_within_remaining_overlap")
        )
        deliverable_replacement = _number(
            row.get("conditional_deliverable_replacement_units_within_remaining_overlap")
        )
        if additional is None:
            if deliverable_additional is not None:
                comparison_violations.append(f"{label}: deliverable additional present without exact additional capacity")
            if _number(row.get("net_stock_change_minus_additional_occupied_requirement_dwellings")) is not None:
                comparison_violations.append(f"{label}: net comparison present without exact net capacity")
        else:
            if (
                realization is not None
                and delivery is not None
                and delivery > 0
                and linear_fraction is not None
            ):
                expected = additional * realization * linear_fraction
                if deliverable_additional is None or abs(deliverable_additional - expected) > tolerance:
                    comparison_violations.append(f"{label}: deliverable additional mismatch")
                expected_annual = additional * realization / delivery
                stored_annual = _number(
                    row.get("conditional_additional_annual_equivalent_dwellings_per_year")
                )
                if stored_annual is None or abs(stored_annual - expected_annual) > tolerance:
                    comparison_violations.append(f"{label}: additional annual equivalent mismatch")
        if net_capacity is None:
            if deliverable_net is not None:
                comparison_violations.append(f"{label}: deliverable net present without exact net capacity")
        elif remaining_additional is not None:
            expected_diff = net_capacity - remaining_additional
            stored_diff = _number(
                row.get("net_stock_change_minus_additional_occupied_requirement_dwellings")
            )
            if stored_diff is None or abs(stored_diff - expected_diff) > tolerance:
                comparison_violations.append(f"{label}: net signed difference mismatch")
            stored_ratio = _number(
                row.get("net_stock_change_vs_additional_occupied_requirement_contextual_ratio")
            )
            if remaining_additional <= 0 and stored_ratio is not None:
                comparison_violations.append(f"{label}: net contextual ratio with zero/negative denominator")
            if remaining_additional > 0:
                expected_ratio = net_capacity / remaining_additional
                if stored_ratio is None or abs(stored_ratio - expected_ratio) > tolerance:
                    comparison_violations.append(f"{label}: net contextual ratio mismatch")
        if replacement is None:
            if deliverable_replacement is not None:
                comparison_violations.append(f"{label}: deliverable replacement present without exact replacement capacity")
        elif remaining_losses is not None:
            if remaining_losses < -tolerance:
                comparison_violations.append(f"{label}: negative remaining exogenous losses")
            replacement_ratio = _number(
                row.get("replacement_units_vs_exogenous_losses_requirement_contextual_ratio")
            )
            if remaining_losses <= 0 and replacement_ratio is not None:
                comparison_violations.append(
                    f"{label}: replacement contextual ratio with zero/negative denominator"
                )
            if remaining_losses > 0:
                expected_ratio = replacement / remaining_losses
                if replacement_ratio is None or abs(replacement_ratio - expected_ratio) > tolerance:
                    comparison_violations.append(f"{label}: replacement contextual ratio mismatch")
        for lower_field, upper_field in (
            ("capacity_additional_lower_bound", "capacity_additional_upper_bound"),
            ("capacity_signed_net_lower_bound", "capacity_signed_net_upper_bound"),
            ("capacity_replacement_lower_bound", "capacity_replacement_upper_bound"),
        ):
            lower = _number(row.get(lower_field))
            upper = _number(row.get(upper_field))
            if lower is not None and upper is not None and lower > upper + tolerance:
                comparison_violations.append(f"{label}: {lower_field} exceeds {upper_field}")
        historical = _number(row.get("historical_mean_annual_completions"))
        annual_diff = _number(
            row.get("gross_annual_equivalent_minus_historical_mean_annual_completions")
        )
        annual_ratio = _number(
            row.get("gross_annual_equivalent_vs_historical_mean_annual_completions_ratio")
        )
        if historical is not None and historical <= 0 and annual_ratio is not None:
            comparison_violations.append(f"{label}: historical ratio with zero/negative denominator")
        if historical is None and (annual_diff is not None or annual_ratio is not None):
            comparison_violations.append(f"{label}: historical comparison present without historical rate")
    checks.append(
        _check_row(
            code,
            layer_or_source="capacity_demand_comparison",
            feature_class="demand_comparison",
            check="demand_comparison_integrity",
            status=STATUS_VALIDATED if not comparison_violations else STATUS_REJECTED,
            observed_value=len(comparison_rows),
            expected_or_threshold="time-matched remaining annual demand slice and linear schedule semantics; gross and net concepts distinct; compatible units/years/statuses; signed differences with nonpositive denominators yielding no ratio",
            unit="comparison rows",
            affected_count=len(comparison_violations),
            detail="; ".join(comparison_violations[:10])
            or "Demand comparison statuses, temporal slice, schedule and concept arithmetic are consistent",
            source_id="housing_demand_run",
            reference_date=reference_date,
        )
    )
    consumption_violations = []
    for row in capacity_rows:
        label = f"{row.get('plan_id')}::{row.get('area_id')}[{row.get('capacity_scenario_id')}]"
        status = str(row.get("capacity_status") or "")
        if not status:
            consumption_violations.append(f"{label}: missing capacity_status")
        if not status.startswith("conditional_capacity"):
            for field in no_capacity_fields:
                if _number(row.get(field)) is not None:
                    consumption_violations.append(
                        f"{label}: non-consumable status carries {field}"
                    )
                    break
        if status.startswith("unavailable_missing_effective_plan_geometry"):
            if _number(row.get("conditional_gross_capacity_dwellings")) is not None:
                consumption_violations.append(f"{label}: missing geometry fabricated gross capacity")
        if _bool(row.get("capacity_relevant")) and "advisory_only" in str(
            row.get("applicable_constraint_coverage_status") or ""
        ) and status.startswith("conditional_capacity"):
            consumption_violations.append(f"{label}: advisory-only constraint coverage used as zero deduction")
    checks.append(
        _check_row(
            code,
            layer_or_source="capacity_outputs",
            feature_class="evidence",
            check="capacity_consumption_integrity",
            status=STATUS_VALIDATED if not consumption_violations else STATUS_REJECTED,
            observed_value=len(capacity_rows),
            expected_or_threshold="explicit consumption statuses and no fabricated capacity for unavailable/missing/advisory-only inputs",
            unit="capacity rows",
            affected_count=len(consumption_violations),
            detail="; ".join(consumption_violations[:10])
            or "Capacity rows carry explicit statuses and no fabricated or advisory-only-zero capacity",
            source_id="capacity_summary",
            reference_date=reference_date,
        )
    )
    checks.append(
        _check_row(
            code,
            layer_or_source="geospatial_output",
            feature_class="geojson",
            check="capacity_geospatial_crs",
            status=STATUS_VALIDATED,
            observed_value=4326,
            expected_or_threshold="EPSG:4326 web GeoJSON; EPSG:5514 analytical GeoParquet",
            unit="EPSG",
            affected_count=0,
            detail="Validated residential_areas and capacity_areas layers use EPSG:5514/4326",
            source_id="capacity_outputs",
            reference_date=reference_date,
        )
    )
    checks.sort(
        key=lambda row: (
            str(row.get("layer_or_source") or ""),
            str(row.get("check") or ""),
            str(row.get("feature_class") or ""),
            str(row.get("detail") or ""),
        )
    )
    for index, row in enumerate(checks, start=1):
        row["check_id"] = f"SCP-{index:04d}"
    return checks


def _valid_source_ids(candidates, valid_source_ids, fallback):
    resolved = [str(item) for item in candidates if item and str(item) in valid_source_ids]
    if not resolved:
        resolved = [fallback]
    return sorted(dict.fromkeys(resolved))


def _build_evidence(
    municipality,
    validation_status,
    planning_info,
    spatial_info,
    demand_info,
    inventory_rows,
    capacity_rows,
    summary_rows,
    condition_rows,
    comparison_rows,
    scenario_version,
    valid_source_ids,
    consumption_contract=None,
    opportunity_coverage_rows=None,
    existing_assignment_summary=None,
):
    code = str(municipality["code"])
    findings = []
    reference_date = str(planning_info.get("as_of") or "") or date.today().isoformat()

    def add_finding(identifier, kind, status, value, dataset, row_key, field, unit,
                    source_ids, definition, reason=None, denominator=None,
                    reference=None, spatial_reference=None):
        findings.append(
            {
                "id": identifier,
                "kind": kind,
                "status": status,
                "value": value,
                "dataset": dataset,
                "row_key": row_key,
                "field": field,
                "unit": unit,
                "denominator": denominator,
                "source_ids": _valid_source_ids(
                    source_ids,
                    valid_source_ids,
                    "spatial_planning_run",
                ),
                "reference_date": reference or reference_date,
                "spatial_reference": spatial_reference or f"municipality:{code}",
                "definition": definition,
                "reason": reason,
            }
        )

    add_finding(
        "DEP-SPATIAL-8A",
        "dependency",
        STATUS_VALIDATED
        if spatial_info.get("checkpoint", {}).get("state") == "complete"
        else STATUS_LIMITED,
        spatial_info.get("analytical_fingerprint"),
        "sources.json",
        "dependency:spatial_8a",
        "analytical_fingerprint",
        "fingerprint",
        ["spatial_8a_run"],
        "Validated phase 8A spatial run analytical fingerprint used as geometry/dwelling dependency",
    )
    add_finding(
        "DEP-SPATIAL-PLANNING",
        "dependency",
        STATUS_VALIDATED if planning_info.get("state") == "complete" else STATUS_LIMITED,
        planning_info.get("analytical_fingerprint"),
        "sources.json",
        "dependency:spatial_planning",
        "analytical_fingerprint",
        "fingerprint",
        ["spatial_planning_run"],
        "Validated phase 8B spatial-planning run analytical fingerprint supplying effective plan areas, regulations and constraint coverage",
    )
    if demand_info is None:
        add_finding(
            "DEP-HOUSING-DEMAND",
            "dependency",
            STATUS_UNAVAILABLE,
            None,
            "sources.json",
            "dependency:housing_demand",
            "analytical_fingerprint",
            "fingerprint",
            ["housing_demand_run"],
            "Validated housing-demand run dependency; unavailable means comparisons are unavailable, never zero",
            reason="validated_housing_demand_dependency_unavailable",
        )
    else:
        add_finding(
            "DEP-HOUSING-DEMAND",
            "dependency",
            STATUS_VALIDATED if demand_info.get("state") == "complete" else STATUS_LIMITED,
            demand_info.get("analytical_fingerprint"),
            "sources.json",
            "dependency:housing_demand",
            "analytical_fingerprint",
            "fingerprint",
            ["housing_demand_run"],
            "Validated housing-demand run analytical fingerprint supplying comparable conditional demand horizons",
        )
    categories = (
        "existing_stabilized_residential",
        "designated_development",
        "redevelopment_transformation",
        "mixed_use_residential",
        "territorial_reserve",
        "unknown_residential_eligibility",
        "conditional_restriction_not_modelled",
        "not_residential_eligible",
        "other_residential_designation",
        "excluded_not_effective_plan",
    )
    counts = Counter(str(row.get("residential_opportunity_type") or "") for row in inventory_rows)
    for category in categories:
        add_finding(
            f"INV-CATEGORY-{category.upper()}",
            "residential_area_inventory",
            STATUS_LIMITED if category in {
                "unknown_residential_eligibility",
                "conditional_restriction_not_modelled",
                "other_residential_designation",
                "excluded_not_effective_plan",
            } else STATUS_VALIDATED,
            counts.get(category, 0),
            "residential_area_inventory.csv",
            f"category:{category}",
            "area_count",
            "plan areas",
            ["spatial_planning_run"],
            "Count of effective/excluded plan areas by residential opportunity classification; no capacity implied for non-development categories",
        )
        category_rows = [
            row
            for row in inventory_rows
            if str(row.get("residential_opportunity_type") or "") == category
        ]
        gross_values = [_number(row.get("gross_area_m2")) for row in category_rows]
        known_gross = [value for value in gross_values if value is not None]
        add_finding(
            f"INV-CATEGORY-{category.upper()}-GROSS-AREA-KNOWN-COUNT",
            "residential_area_inventory",
            STATUS_VALIDATED,
            len(known_gross),
            "residential_area_inventory.csv",
            f"category:{category}",
            "gross_area_known_count",
            "plan areas",
            ["spatial_planning_run"],
            "Number of plan areas in the category with a known gross designated area; a smaller value than the area count means the gross area is a partial sum",
        )
        add_finding(
            f"INV-CATEGORY-{category.upper()}-GROSS-AREA",
            "residential_area_inventory",
            (
                STATUS_UNAVAILABLE
                if category_rows and not known_gross
                else STATUS_LIMITED
                if len(known_gross) < len(category_rows)
                else STATUS_VALIDATED
            ),
            (sum(known_gross) if known_gross or not category_rows else None),
            "residential_area_inventory.csv",
            f"category:{category}",
            "gross_area_m2",
            "m2",
            ["spatial_planning_run"],
            "Sum of gross designated plan-area geometry in the category before overlap allocation; overlapping plan areas may be counted more than once and the area is not available land",
        )
        if any(_bool(row.get("capacity_relevant")) for row in category_rows):
            unique_values = [
                _number(row.get("unique_allocated_area_m2")) for row in category_rows
            ]
            known_unique = [value for value in unique_values if value is not None]
            add_finding(
                f"INV-CATEGORY-{category.upper()}-UNIQUE-AREA",
                "residential_area_inventory",
                (
                    STATUS_UNAVAILABLE
                    if not known_unique
                    else STATUS_LIMITED
                    if len(known_unique) < len(category_rows)
                    else STATUS_VALIDATED
                ),
                sum(known_unique) if known_unique else None,
                "residential_area_inventory.csv",
                f"category:{category}",
                "unique_allocated_area_m2",
                "m2",
                ["spatial_planning_run"],
                "Sum of uniquely allocated capacity-area geometry in the category after the documented overlap allocation; not legally available land",
            )
    central_by_area = {
        (str(row.get("plan_id")), str(row.get("area_id"))): row
        for row in capacity_rows
        if row.get("capacity_scenario_id") == "central"
    }
    scenario_by_area = {
        (
            str(row.get("capacity_scenario_id")),
            (str(row.get("plan_id")), str(row.get("area_id"))),
        ): row
        for row in capacity_rows
    }
    candidate_areas = sorted(
        [
            row
            for row in inventory_rows
            if row.get("capacity_relevant")
        ],
        key=lambda row: (str(row.get("plan_id")), str(row.get("area_id"))),
    )
    for index, area in enumerate(candidate_areas, start=1):
        key = (str(area.get("plan_id")), str(area.get("area_id")))
        capacity_row = central_by_area.get(key, {})
        row_status = str(capacity_row.get("capacity_status") or "")
        if row_status.startswith("conditional_capacity"):
            status = STATUS_LIMITED
        elif row_status.startswith("unavailable"):
            status = STATUS_UNAVAILABLE
        else:
            status = STATUS_LIMITED
        source_ids = [
            area.get("source_id"),
            "spatial_planning_run",
            "spatial_8a_run",
        ]
        row_key = f"{key[0]}::{key[1]}"
        spatial_ref = f"plan_area:{row_key}"
        area_reference = str(area.get("effective_date") or "") or reference_date
        for suffix, field, value, unit, definition in (
            (
                "OPPORTUNITY-TYPE",
                "residential_opportunity_type",
                area.get("residential_opportunity_type"),
                "classification",
                "Residential opportunity classification of the modelled plan area (designated development, redevelopment/transformation or another capacity-relevant designation).",
            ),
            (
                "FUNCTIONAL-USE",
                "functional_use",
                area.get("functional_use"),
                "classification",
                "Functional use name of the plan area as declared by the effective plan.",
            ),
            (
                "FUNCTIONAL-USE-CODE",
                "functional_use_code",
                area.get("functional_use_code"),
                "classification",
                "Functional use code of the plan area as declared by the effective plan.",
            ),
            (
                "AREA-SPECIFIC-REGULATION-STATUS",
                "area_specific_regulation_coverage_status",
                area.get("area_specific_regulation_coverage_status")
                or area.get("area_specific_regulation_status"),
                "status",
                "Coverage status of area-specific rules for the plan area; a verified rule is not evidence that its condition has been satisfied.",
            ),
            (
                "GROSS-DESIGNATED-AREA",
                "gross_area_m2",
                _number(area.get("gross_area_m2")),
                "m2",
                "Gross designated plan-area geometry within the municipality before overlap allocation; not available land.",
            ),
            (
                "UNIQUE-ALLOCATED-AREA",
                "unique_allocated_area_m2",
                _number(area.get("unique_allocated_area_m2")),
                "m2",
                "Plan-area geometry allocated uniquely to this capacity area after the documented overlap allocation; not available land.",
            ),
        ):
            add_finding(
                f"RES-AREA-{index:05d}-{suffix}",
                "area_capacity",
                STATUS_UNAVAILABLE if value in (None, "") else STATUS_LIMITED,
                None if value in (None, "") else value,
                "residential_area_inventory.csv",
                row_key,
                field,
                unit,
                source_ids,
                definition,
                spatial_reference=spatial_ref,
                reference=area_reference,
            )
        for scenario_name in ("low", "high"):
            scenario_row = scenario_by_area.get((scenario_name, key), {})
            scenario_status_text = str(scenario_row.get("capacity_status") or "")
            scenario_value = _number(scenario_row.get("gross_new_stock_capacity_dwellings"))
            add_finding(
                f"RES-AREA-{index:05d}-GROSS-NEW-STOCK-{scenario_name.upper()}",
                "area_capacity",
                (
                    STATUS_UNAVAILABLE
                    if scenario_value is None
                    or scenario_status_text.startswith("unavailable")
                    else STATUS_LIMITED
                ),
                None
                if scenario_value is None or scenario_status_text.startswith("unavailable")
                else scenario_value,
                "area_capacity.csv",
                f"{row_key}::{scenario_name}",
                "gross_new_stock_capacity_dwellings",
                "dwellings",
                source_ids,
                f"Conditional gross new-build capacity of the plan area under the {scenario_name} capacity scenario; an analytical sensitivity, not deliverable supply.",
                reason=str(scenario_row.get("limitations") or "") or None,
                spatial_reference=spatial_ref,
                reference=area_reference,
            )
        for suffix, field, unit, definition in (
            (
                "GROSS-THEORETICAL-DWELLINGS",
                "gross_theoretical_capacity_dwellings",
                "dwellings",
                "Gross theoretical capacity at scenario density on allocated plan geometry, before physical/legal/assumption deductions; not available land or construction capacity.",
            ),
            (
                "CONDITIONAL-NET-RESIDENTIAL-AREA",
                "conditional_net_residential_area_m2",
                "m2",
                "Conditional net residential area after mapped occupation, explicit constraint overlay deduction assumption, residential share and public-space/infrastructure deduction; not legally available land.",
            ),
            (
                "CONDITIONAL-GROSS-CAPACITY",
                "conditional_gross_capacity_dwellings",
                "dwellings",
                "Conditional gross dwelling capacity before replacing existing dwellings; includes replacement/redevelopment potential.",
            ),
            (
                "REPLACEMENT-OR-REDEVELOPMENT",
                "replacement_or_redevelopment_capacity_dwellings",
                "dwellings",
                "Separate replacement/redevelopment potential from existing dwellings in redevelopment/transformation areas.",
            ),
            (
                "ADDITIONAL-DWELLINGS",
                "potential_additional_dwellings",
                "dwellings",
                "Conditional additional dwellings after excluding existing registered dwellings on unique geometry; not market demand or construction readiness.",
            ),
            (
                "POTENTIAL-RESIDENTS",
                "potential_resident_capacity",
                "residents",
                "Conditional additional resident capacity = additional dwellings x explicit scenario residents per dwelling; not a demographic forecast.",
            ),
            (
                "EXISTING-STOCK-AFFECTED",
                "existing_stock_affected_dwellings",
                "dwellings",
                "Existing dwellings affected under the explicit full-replacement redevelopment scenario; not a demolition prediction.",
            ),
            (
                "REMOVED-STOCK",
                "removed_stock_dwellings",
                "dwellings",
                "Existing stock removed under the explicit full-replacement redevelopment scenario; not a demolition prediction.",
            ),
            (
                "GROSS-NEW-STOCK",
                "gross_new_stock_capacity_dwellings",
                "dwellings",
                "Conditional gross new-build stock capacity before netting existing stock removed in redevelopment areas.",
            ),
            (
                "POSITIVE-ADDITIONAL",
                "positive_additional_dwellings",
                "dwellings",
                "Positive additions = max(0, gross new-build capacity - existing stock removed); never negative.",
            ),
            (
                "UNREPLACED-LOSS",
                "unreplaced_stock_loss_dwellings",
                "dwellings",
                "Unreplaced stock loss = max(0, existing stock removed - gross new-build capacity); not netted away.",
            ),
            (
                "SIGNED-NET-STOCK",
                "signed_net_stock_change_dwellings",
                "dwellings",
                "Signed net stock change = gross new-build capacity - existing stock removed = positive additions - unreplaced loss.",
            ),
            (
                "ADDITIONAL-LOWER-BOUND",
                "additional_capacity_lower_bound",
                "dwellings",
                "Justified lower bound for additional dwellings when existing stock is partial and exact replacement/additional metrics are withheld.",
            ),
            (
                "ADDITIONAL-UPPER-BOUND",
                "additional_capacity_upper_bound",
                "dwellings",
                "Justified upper bound for additional dwellings when existing stock is partial and exact replacement/additional metrics are withheld.",
            ),
            (
                "REPLACEMENT-LOWER-BOUND",
                "replacement_capacity_lower_bound",
                "dwellings",
                "Justified lower bound for replacement units when existing stock is partial.",
            ),
            (
                "REPLACEMENT-UPPER-BOUND",
                "replacement_capacity_upper_bound",
                "dwellings",
                "Justified upper bound for replacement units when existing stock is partial.",
            ),
            (
                "SIGNED-NET-LOWER-BOUND",
                "signed_net_stock_change_lower_bound",
                "dwellings",
                "Justified lower bound for signed net stock change when existing stock is partial; unavailable when unbounded below.",
            ),
            (
                "SIGNED-NET-UPPER-BOUND",
                "signed_net_stock_change_upper_bound",
                "dwellings",
                "Justified upper bound for signed net stock change when existing stock is partial.",
            ),
            (
                "RULE-CONDITIONALITY",
                "rule_conditionality_status",
                "status",
                "Verified general functional eligibility may remain explicitly conditional on unresolved, limited, unmodelled or not-supplied area-specific rules; never numeric compliance or satisfaction.",
            ),
        ):
            value = capacity_row.get(field)
            if value is None:
                finding_status = STATUS_UNAVAILABLE if status == STATUS_UNAVAILABLE else STATUS_UNAVAILABLE
            else:
                finding_status = status
            add_finding(
                f"RES-AREA-{index:05d}-{suffix}",
                "area_capacity",
                finding_status,
                value,
                "area_capacity.csv",
                row_key,
                field,
                unit,
                source_ids,
                definition,
                reason=str(capacity_row.get("limitations") or "") or None,
                spatial_reference=spatial_ref,
                reference=str(area.get("effective_date") or "") or reference_date,
            )
    for summary in summary_rows:
        scenario_name = str(summary.get("capacity_scenario_id"))
        for suffix, field, unit, definition in (
            (
                "EVALUATED-COUNT",
                "capacity_evaluated_area_count",
                "plan areas",
                "Number of capacity candidates with evaluated conditional capacity in this scenario",
            ),
            (
                "UNAVAILABLE-COUNT",
                "capacity_unavailable_area_count",
                "plan areas",
                "Number of capacity candidates without evaluable capacity due to missing/rejected inputs",
            ),
            (
                "GROSS-THEORETICAL",
                "gross_theoretical_capacity_dwellings",
                "dwellings",
                "Municipality sum of gross theoretical dwellings under explicit scenario assumptions; not capacity to build",
            ),
            (
                "CONDITIONAL-NET-AREA",
                "conditional_net_residential_area_m2",
                "m2",
                "Municipality sum of conditional net residential area; not legally available land",
            ),
            (
                "ADDITIONAL-DWELLINGS",
                "potential_additional_dwellings",
                "dwellings",
                "Municipality sum of conditional additional dwellings after existing dwelling and deduction handling",
            ),
            (
                "REPLACEMENT-POTENTIAL",
                "replacement_or_redevelopment_capacity_dwellings",
                "dwellings",
                "Municipality sum of separate replacement/redevelopment capacity",
            ),
            (
                "RESIDENT-CAPACITY",
                "potential_resident_capacity",
                "residents",
                "Municipality sum of conditional additional resident capacity",
            ),
            (
                "GROSS-NEW-STOCK",
                "gross_new_stock_capacity_dwellings",
                "dwellings",
                "Municipality sum of conditional gross new-build stock capacity before netting existing stock removed",
            ),
            (
                "SIGNED-NET-STOCK",
                "signed_net_stock_change_dwellings",
                "dwellings",
                "Municipality sum of signed net stock change = gross new build - existing removed; unavailable when partial existing stock bounds do not support an exact total",
            ),
            (
                "POSITIVE-ADDITIONAL",
                "positive_additional_dwellings",
                "dwellings",
                "Municipality sum of positive additions net of unreplaced loss; never negative",
            ),
            (
                "UNREPLACED-LOSS",
                "unreplaced_stock_loss_dwellings",
                "dwellings",
                "Municipality sum of unreplaced stock loss; not hidden by gross capacity",
            ),
            (
                "EXISTING-STOCK-AFFECTED",
                "existing_stock_affected_dwellings",
                "dwellings",
                "Municipality sum of existing stock affected under full-replacement redevelopment scenario",
            ),
            (
                "REMOVED-STOCK",
                "removed_stock_dwellings",
                "dwellings",
                "Municipality sum of existing stock removed under full-replacement redevelopment scenario",
            ),
            (
                "ADDITIONAL-LOWER-BOUND",
                "additional_capacity_lower_bound",
                "dwellings",
                "Municipality lower bound for additional dwellings under partial existing stock",
            ),
            (
                "ADDITIONAL-UPPER-BOUND",
                "additional_capacity_upper_bound",
                "dwellings",
                "Municipality upper bound for additional dwellings under partial existing stock",
            ),
            (
                "REPLACEMENT-LOWER-BOUND",
                "replacement_capacity_lower_bound",
                "dwellings",
                "Municipality lower bound for replacement units under partial existing stock",
            ),
            (
                "REPLACEMENT-UPPER-BOUND",
                "replacement_capacity_upper_bound",
                "dwellings",
                "Municipality upper bound for replacement units under partial existing stock",
            ),
            (
                "SIGNED-NET-LOWER-BOUND",
                "signed_net_stock_change_lower_bound",
                "dwellings",
                "Municipality lower bound for signed net stock change under partial existing stock",
            ),
            (
                "SIGNED-NET-UPPER-BOUND",
                "signed_net_stock_change_upper_bound",
                "dwellings",
                "Municipality upper bound for signed net stock change under partial existing stock",
            ),
        ):
            value = summary.get(field)
            if suffix in {"EVALUATED-COUNT", "UNAVAILABLE-COUNT"}:
                status = STATUS_LIMITED if summary.get("status") != STATUS_UNAVAILABLE else STATUS_UNAVAILABLE
            elif field == "rule_conditionality_status":
                status = STATUS_LIMITED
            else:
                status = STATUS_LIMITED if value is not None else STATUS_UNAVAILABLE
            add_finding(
                f"CAP-SUMMARY-{scenario_name.upper()}-{suffix}",
                "capacity_summary",
                status,
                value,
                "capacity_summary.csv",
                f"scenario:{scenario_name}",
                field,
                unit,
                ["spatial_planning_run", "spatial_8a_run"],
                definition,
                reason=str(summary.get("limitations") or "") or None,
                spatial_reference=f"municipality:{code}",
            )
    # K2/K4: global existing-dwelling assignment and partial stock disclosure.
    if existing_assignment_summary is not None:
        assignment_ok = bool(existing_assignment_summary.get("assignment_reconciled"))
        add_finding(
            "EXISTING-ASSIGNMENT-RECONCILIATION",
            "existing_dwellings",
            STATUS_LIMITED
            if existing_assignment_summary.get("point_data_status") != "unavailable"
            else STATUS_UNAVAILABLE,
            existing_assignment_summary.get("assigned_dwelling_count"),
            "residential_area_inventory.csv",
            "existing_assignment",
            "assigned_dwelling_count",
            "dwellings",
            ["spatial_8a_run"],
            "Each registered building ID assigned once globally to an effective eligible area using deterministic strict-interior then lexicographic boundary tie-break; observed partial point coverage yields lower bounds, not complete stock",
            reason=(
                "assignment_reconciled"
                if assignment_ok
                else "assignment_not_reconciled_or_point_data_unavailable"
            ),
            spatial_reference=f"municipality:{code}",
        )
        add_finding(
            "EXISTING-ASSIGNED-BUILDING-COUNT",
            "existing_dwellings",
            STATUS_LIMITED
            if existing_assignment_summary.get("point_data_status") != "unavailable"
            else STATUS_UNAVAILABLE,
            existing_assignment_summary.get("assigned_building_count"),
            "residential_area_inventory.csv",
            "existing_assignment",
            "assigned_building_count",
            "buildings",
            ["spatial_8a_run"],
            "Union of registered building IDs assigned once across all effective plan areas (global reconciliation); missing dwelling attributes and missing point geometry are counted separately and never converted to zero",
            spatial_reference=f"municipality:{code}",
        )
        add_finding(
            "EXISTING-CAPACITY-ASSIGNED-BUILDINGS",
            "existing_dwellings",
            STATUS_LIMITED
            if existing_assignment_summary.get("point_data_status") != "unavailable"
            else STATUS_UNAVAILABLE,
            existing_assignment_summary.get("capacity_relevant_assigned_building_count"),
            "residential_area_inventory.csv",
            "existing_assignment",
            "capacity_relevant_assigned_building_count",
            "buildings",
            ["spatial_8a_run"],
            "Registered residential building IDs uniquely assigned to capacity-relevant unique areas; reconciled independently to capacity-relevant observed stock",
            spatial_reference=f"municipality:{code}",
        )
        add_finding(
            "EXISTING-CAPACITY-ASSIGNED-DWELLINGS",
            "existing_dwellings",
            STATUS_LIMITED
            if existing_assignment_summary.get("point_data_status") != "unavailable"
            else STATUS_UNAVAILABLE,
            existing_assignment_summary.get("capacity_relevant_assigned_dwelling_count"),
            "residential_area_inventory.csv",
            "existing_assignment",
            "capacity_relevant_assigned_dwelling_count",
            "dwellings",
            ["spatial_8a_run"],
            "Observed registered dwellings uniquely assigned to capacity-relevant unique areas, reconciled to inventory lower bounds; available-only point coverage remains partial and never complete stock",
            spatial_reference=f"municipality:{code}",
        )
    for summary in summary_rows:
        scenario_name = str(summary.get("capacity_scenario_id"))
        for suffix, field, unit, definition in (
            (
                "MODELED-OPPORTUNITY-COUNT",
                "modeled_opportunity_area_count",
                "plan areas",
                "Count of capacity-relevant effective plan areas in modeled opportunity scope; non-modelled candidates are excluded from capacity subtotal and disclosed separately",
            ),
            (
                "NON-MODELED-OPPORTUNITY-COUNT",
                "non_modelled_opportunity_count",
                "plan areas",
                "Count of effective opportunities outside the capacity model (stabilized, reserves, unknown eligibility, conditional exceptional restrictions, other designations or unknown-stage mixed-use); never zero opportunity",
            ),
            (
                "NON-MODELED-OPPORTUNITY-GROSS-AREA",
                "non_modelled_opportunity_gross_area_m2",
                "m2",
                "Gross area of non-modelled opportunities; missing geometry is not zero and is counted separately",
            ),
            (
                "NON-MODELED-OPPORTUNITY-UNKNOWN-GEOMETRY-COUNT",
                "non_modelled_opportunity_unknown_geometry_count",
                "plan areas",
                "Non-modelled opportunities whose geometry is unavailable rather than fully overlap-allocated away",
            ),
            (
                "EXISTING-DATA-COMPLETE",
                "existing_dwelling_data_complete",
                "boolean",
                "True only when point data coverage is complete and no building geometry/attribute/duplicate limitation applies; available-only coverage remains partial lower bounds",
            ),
            (
                "EXISTING-COUNT-LOWER-BOUND",
                "existing_dwelling_count_lower_bound",
                "dwellings",
                "Sum of observed assigned registered dwellings as a lower bound on existing stock",
            ),
            (
                "EXISTING-COUNT-UPPER-BOUND",
                "existing_dwelling_count_upper_bound",
                "dwellings",
                "Exact existing stock upper bound only when existing data are complete; unavailable otherwise",
            ),
            (
                "EXISTING-MISSING-ATTRIBUTES",
                "existing_dwelling_missing_attribute_count",
                "buildings",
                "Residential buildings assigned in scope lacking valid dwelling count attributes; not zero",
            ),
            (
                "EXISTING-MISSING-GEOMETRY",
                "existing_dwelling_missing_geometry_count",
                "points",
                "Registered residential building points with missing/invalid geometry; not zero",
            ),
            (
                "AREA-SPECIFIC-RULE-VERIFIED",
                "area_specific_rule_verified_area_count",
                "plan areas",
                "Effective areas with verified area-specific planning conditions; conditions are carried as text but not translated into numeric capacity or compliance",
            ),
            (
                "AREA-SPECIFIC-RULE-NOT-SUPPLIED",
                "area_specific_rule_not_supplied_area_count",
                "plan areas",
                "Effective areas with no supplied area-specific rule coverage; missing coverage is not verified absence",
            ),
            (
                "AREA-SPECIFIC-RULE-CONFLICT",
                "area_specific_rule_conflict_area_count",
                "plan areas",
                "Effective areas with unresolved area-specific identifier/rule discrepancies quarantined from definitive eligibility",
            ),
            (
                "ELIGIBILITY-COVERAGE-STATUS",
                "eligibility_coverage_status",
                "status",
                "Explicit municipal eligibility coverage status distinguishing complete, unknown/missing geometry and non-modelled opportunities",
            ),
            (
                "STOCK-FLOW-ACCOUNTING-STATUS",
                "stock_flow_accounting_status",
                "status",
                "Exact stock-flow accounting only with complete existing stock; otherwise partial bounds are published and exact replacement/additional/net metrics withheld",
            ),
        ):
            value = summary.get(field)
            if isinstance(value, str):
                finding_status = STATUS_LIMITED
            elif value is None:
                finding_status = STATUS_UNAVAILABLE
            elif field == "existing_dwelling_data_complete" and not value:
                finding_status = STATUS_LIMITED
            else:
                finding_status = STATUS_LIMITED
            add_finding(
                f"CAP-SUMMARY-{scenario_name.upper()}-{suffix}",
                "capacity_coverage_and_stock",
                finding_status,
                value,
                "capacity_summary.csv",
                f"scenario:{scenario_name}",
                field,
                unit,
                ["spatial_planning_run", "spatial_8a_run"],
                definition,
                reason=str(summary.get("limitations") or "") or None,
                spatial_reference=f"municipality:{code}",
            )
    # K4: opportunity coverage breakdown (modeled/non-modelled by area type,
    # functional code, eligibility reason, usable/unknown geometry).
    for index, coverage_row in enumerate(opportunity_coverage_rows or [], start=1):
        group_label = (
            f"{coverage_row.get('opportunity_type')}|{coverage_row.get('area_type')}|"
            f"{coverage_row.get('functional_use_code')}|{coverage_row.get('eligibility_reason')}|"
            f"{coverage_row.get('capacity_geometry_status')}"
        )
        add_finding(
            f"OPP-COVERAGE-{index:05d}",
            "opportunity_coverage",
            STATUS_LIMITED,
            _int_or_none(coverage_row.get("count")),
            "opportunity_coverage.csv",
            group_label,
            "count",
            "plan areas",
            ["spatial_planning_run", "spatial_8a_run"],
            (
                "Grouped opportunity coverage disclosure by plan status, opportunity type, area type, functional code/class, eligibility, geometry and area-specific rule status; "
                f"gross_area_m2={coverage_row.get('gross_area_m2')}, known_gross_count={coverage_row.get('gross_area_known_count')}, "
                f"unique_allocated_area_m2={coverage_row.get('unique_allocated_area_m2')}, capacity_relevant={coverage_row.get('capacity_relevant')}, "
                f"included_in_capacity={coverage_row.get('included_in_capacity')}, geometry_status={coverage_row.get('geometry_status')}, "
                f"area_specific_regulation_status={coverage_row.get('area_specific_regulation_status')}"
            ),
            spatial_reference=f"municipality:{code}",
        )
    # K6: carry verified area-specific condition texts into evidence with scope,
    # document and identifier; never assert satisfaction or numeric compliance.
    area_specific_conditions = [
        row
        for row in condition_rows
        if str(row.get("condition_scope") or "") == "area_specific"
    ]
    for index, condition in enumerate(area_specific_conditions, start=1):
        add_finding(
            f"CONDITION-AREA-SPECIFIC-{index:04d}",
            "development_conditions",
            STATUS_LIMITED,
            str(condition.get("condition_text") or ""),
            "development_conditions.csv",
            f"{condition.get('plan_id')}::{condition.get('area_id')}::{condition.get('condition_identifier') or condition.get('condition_type')}",
            str(condition.get("condition_type") or "area_specific_condition"),
            "regulatory_text_condition",
            [condition.get("source_id"), "spatial_planning_run"],
            (
                f"Verified area-specific planning condition text from {condition.get('source_document') or condition.get('source_reference')} "
                f"(id={condition.get('condition_identifier')}); scope={condition.get('condition_scope')}; "
                "carried as machine-readable condition evidence, not translated into dwelling capacity, numeric compliance or satisfaction"
            ),
            reason=str(condition.get("limitations") or "") or None,
            spatial_reference=f"plan_area:{condition.get('plan_id')}::{condition.get('area_id')}",
        )
    compatible_comparisons = [
        row
        for row in comparison_rows
        if str(row.get("comparison_status") or "").startswith(
            "conditional_demand_comparison"
        )
    ]
    add_finding(
        "CONDITIONS-COUNT",
        "development_conditions",
        STATUS_LIMITED,
        len(condition_rows),
        "development_conditions.csv",
        "conditions",
        "condition_row_count",
        "conditions",
        ["spatial_planning_run", "spatial_8a_run"],
        "Verified regulatory-text and constraint-overlay conditions and contextual registered-land-category rows; fulfilment, ownership, infrastructure capacity, viability and readiness are not inferred",
        reason=None if condition_rows else "no_conditions_extracted",
    )
    for index, comparison in enumerate(comparison_rows, start=1):
        scenario_name = str(comparison.get("capacity_scenario_id") or "")
        status_value = str(comparison.get("comparison_status") or "")
        compatible_row = status_value.startswith("conditional_demand_comparison")
        comparison_status = STATUS_LIMITED if compatible_row else STATUS_UNAVAILABLE
        demand_row_key = (
            f"scenario:{scenario_name}|demand:{comparison.get('demand_scenario_id')}"
        )
        for suffix, field, unit, definition in (
            (
                "REMAINING-OVERLAP-YEARS",
                "remaining_overlap_years",
                "years",
                "Exact remaining overlap in years after max(planning as-of date, effective plan date) using validated annual housing-demand output and linear proration of partial calendar years",
            ),
            (
                "REMAINING-GROSS-REQUIREMENT",
                "remaining_gross_new_construction_requirement",
                "dwellings",
                "Remaining gross new-construction requirement in the overlapping future period; whole-horizon demand is not equated with the remaining period",
            ),
            (
                "REMAINING-ADDITIONAL-OCCUPIED-REQUIREMENT",
                "remaining_additional_occupied_requirement",
                "dwellings",
                "Signed remaining additional occupied-dwelling requirement; negative decline is legitimate and distinct from gross construction",
            ),
            (
                "GROSS-NEW-BUILD-CAPACITY",
                "conditional_gross_new_build_capacity_dwellings",
                "dwellings",
                "Conditional gross new-build stock capacity under explicit full-replacement redevelopment scenario; compared only with gross construction requirement and not with net occupancy requirement",
            ),
            (
                "LINEAR-ANNUAL-REALIZATION-FRACTION",
                "linear_annual_realization_fraction",
                "fraction",
                "min(1, remaining overlap years / scenario delivery period) under explicit conditional linear realization schedule; prorates 1-year and 15-year horizons rather than equating them",
            ),
            (
                "DELIVERABLE-GROSS-WITHIN-REMAINING-OVERLAP",
                "conditional_deliverable_gross_dwellings_within_remaining_overlap",
                "dwellings",
                "Conditional deliverable gross capacity = gross new-build capacity x realization rate x linear remaining-overlap fraction; planning assumption, not delivery forecast",
            ),
            (
                "GROSS-DIFFERENCE",
                "gross_capacity_minus_gross_new_construction_requirement_dwellings",
                "dwellings",
                "Conditional signed gross capacity minus remaining gross new-construction requirement under explicit redevelopment/removal accounting; positive surplus is not demand satisfaction",
            ),
            (
                "NET-SIGNED-DIFFERENCE",
                "net_stock_change_minus_additional_occupied_requirement_dwellings",
                "dwellings",
                "Contextual signed difference between net stock change capacity and signed additional occupied requirement; occupancy/reserve/reuse assumptions not equated; withheld when exact net capacity unavailable",
            ),
            (
                "REPLACEMENT-DIFFERENCE",
                "replacement_units_minus_exogenous_losses_requirement_dwellings",
                "dwellings",
                "Separate replacement units minus remaining modeled exogenous losses requirement; redevelopment replacement is not added again to gross new-build capacity and not double-counted against modeled losses",
            ),
            (
                "GROSS-ANNUAL-EQUIVALENT-COMPARISON",
                "gross_annual_equivalent_minus_historical_mean_annual_completions",
                "dwellings_per_year",
                "Conditional gross annual-equivalent construction under the same linear delivery schedule minus historical mean gross completions; contextual, not a forecast",
            ),
        ):
            value = comparison.get(field)
            add_finding(
                f"DEMAND-COMPARISON-{index:04d}-{suffix}",
                "capacity_demand_comparison",
                comparison_status
                if value is not None
                else (
                    STATUS_UNAVAILABLE
                    if not compatible_row
                    else STATUS_UNAVAILABLE
                ),
                value,
                "capacity_demand_comparison.csv",
                demand_row_key,
                field,
                unit,
                ["housing_demand_run"],
                definition,
                reason=str(comparison.get("comparison_reason") or comparison.get("limitations") or "") or None,
            )
    add_finding(
        "DEMAND-COMPARISON-ROWS",
        "capacity_demand_comparison",
        STATUS_LIMITED if compatible_comparisons else STATUS_UNAVAILABLE,
        len(compatible_comparisons) if compatible_comparisons else None,
        "capacity_demand_comparison.csv",
        "demand_comparison",
        "compatible_comparison_row_count",
        "rows",
        ["housing_demand_run"] if demand_info is not None else ["housing_demand_run"],
        "Count of compatible dwelling-unit comparison rows between conditional planning capacity and validated conditional housing-demand scenarios; excess theoretical capacity is not proof of satisfied demand",
        reason=None if compatible_comparisons else "no_compatible_demand_comparison_rows",
    )
    definitions = {
        "conditional_net_residential_area_m2": "Conditional analytically screened residential land after physical mapped occupation, explicit constraint overlay deduction assumption, residential share and public-space/infrastructure deduction; not legally available land.",
        "gross_theoretical_capacity_dwellings": "Gross theoretical dwelling capacity at scenario density on allocated gross designated geometry; theoretical only, not construction capacity.",
        "conditional_gross_capacity_dwellings": "Conditional gross new-build dwelling capacity on conditional net residential area; includes redevelopment replacement under an explicit full-replacement scenario, not a demolition prediction.",
        "replacement_or_redevelopment_capacity_dwellings": "Replacement units in redevelopment/transformation areas under the explicit full-replacement scenario = min(gross new-build capacity, existing stock affected); exact only when existing stock is complete, otherwise withheld with justified bounds.",
        "potential_additional_dwellings": "Positive additional dwellings = max(0, gross new-build capacity - existing stock removed) for redevelopment or gross new-build capacity for designated/mixed areas; never portfolio net stock change; not market demand or permit readiness.",
        "positive_additional_dwellings": "Nonnegative positive additions net of replaced existing stock; portfolio signed net stock change is reported separately including unreplaced stock loss.",
        "unreplaced_stock_loss_dwellings": "max(0, existing stock removed - gross new-build capacity); redevelopment stock loss not hidden by gross capacity and reported separately from positive additions.",
        "signed_net_stock_change_dwellings": "Gross new-build capacity - existing stock removed = positive additions - unreplaced stock loss; signed and distinct from nonnegative positive additions.",
        "gross_new_stock_capacity_dwellings": "Conditional gross new-build stock capacity before netting removed existing stock; preserved even when existing stock is partial, while exact net/replacement metrics are withheld.",
        "existing_stock_affected_dwellings": "Existing stock affected under the explicit full-replacement redevelopment scenario; not an observed or predicted demolition quantity.",
        "removed_stock_dwellings": "Existing stock removed under the explicit full-replacement redevelopment scenario; not a demolition forecast.",
        "potential_resident_capacity": "Conditional resident capacity attached to the exact additional-dwelling metric where available; withheld when exact additional capacity is unavailable; not a demographic forecast.",
        "conditional_deliverable_gross_dwellings_within_remaining_overlap": "Explicit conditional gross new-build capacity x realization rate x min(1, remaining overlap years / delivery period); planning assumption, not a deliverable-supply forecast.",
        "capacity_overlay_deduction": "Constraint overlay deduction share is an explicit conditional assumption applied only to applicable legally binding/potentially limiting descriptors with numeric coverage; advisory-only coverage cannot establish zero deduction; overlay intersections are not standalone legal prohibitions.",
        "existing_dwelling_count": "Observed registered residential dwellings from validated phase 8A building points assigned once globally to unique eligible geometry using strict interior then lexicographic boundary tie-break; partial point coverage yields lower bounds, never complete stock; missing attributes/geometry are not zero.",
        "existing_dwelling_bounds": "Complete existing stock requires complete point-data coverage without missing geometry, attributes or duplicate building IDs; otherwise observed count is a lower bound, upper bound is unavailable and exact replacement/additional/net capacities are withheld with justified bounds where derivable.",
        "rule_conditionality": "Capacity based on verified general functional permission remains explicitly conditional on unresolved, limited-evidence, unmodelled or not-supplied area-specific rules; upstream conflicts/rejections are preserved and never promoted; condition text is not compliance or numeric capacity translation.",
        "area_specific_rule_coverage": "Verified area-specific conditions are distinguished from limited evidence, unresolved identifier discrepancies and missing/not-supplied coverage; missing coverage is not verified absence and does not establish compliance.",
        "density_calibration": "Default densities 12/20/30 dwellings per net residential hectare are illustrative conditional assumptions, not statutory limits; observed phase 8A gross-grid/footprint density context uses different denominators and is not calibration of the same net-area denominator.",
        "demand_comparison": "Comparisons use the remaining annual housing-demand slice after the exact max(planning as-of, effective plan date) cutoff with linear partial-year proration and a conditional linear delivery schedule; gross new-build capacity is compared with gross construction requirement under explicit redevelopment/removal accounting, signed net stock change with signed occupied requirement contextually, replacement units with modeled exogenous losses separately, and historical gross completions with gross annual equivalent; excess capacity does not prove demand satisfaction and no realization fraction/rate is a forecast.",
        "readiness": "Ownership availability, infrastructure capacity, economic viability, developer interest and construction readiness are unknown_not_assessed and are not inferred from geometry.",
    }
    assumptions = [
        "Only effective, analysis-included plan areas from a validated phase 8B spatial-planning run are eligible for residential development capacity; draft, superseded, rejected, excluded and unknown-status areas never contribute capacity.",
        "Upstream resolved and original declared eligibility statuses/values are preserved; upstream conflicts/rejections and limited-only evidence are never promoted; verified eligibility is required for development/redevelopment designation including mixed-use; unknown-stage mixed-use is not modeled as development.",
        "Plan area identifiers, functional regulations and area-specific rules are linked by exact plan/area identity; unresolved PDF/GIS identifier discrepancies quarantine area-specific rules and are never reassigned by suffix or fuzzy matching; capacity based on general permission is explicitly conditioned on unresolved/unmodelled/not-supplied area-specific coverage.",
        "Each registered building ID is allocated globally once to unique eligible area geometry; shared edge/vertex boundary ties use deterministic lexicographic order; partial point coverage/attributes/geometry never imply complete stock and cannot be exact inputs to replacement or net capacity.",
        "Capacity scenarios are explicit versioned low/central/high analytical assumptions for density, residential share, public-space/infrastructure deduction, constraint overlay deduction, realization rate, delivery period and residents per dwelling; none is a statutory density/height/floor-area/plot-size limit.",
        "Default densities 12/20/30 are illustrative assumptions; observed phase 8A density context has gross-grid/footprint denominators and is not denominator-compatible calibration or a legal limit.",
        "Under the explicit full-replacement redevelopment scenario, gross new-build capacity - removed existing stock = signed net stock change = positive additions - unreplaced stock loss; demolition/retention is not predicted; unknown retention/removal remains conditional/bounded.",
        "Gross theoretical capacity, conditional gross new-build capacity, replacement units, positive additional dwellings, unreplaced stock loss and signed net stock change are distinct; overlapping capacity areas are allocated to unique geometry before calculation; constraints use dissolved applicable overlays without layer double counting; existing dwellings are counted once.",
        "Applicable constraint coverage uses legally binding and potentially limiting descriptors with valid numeric/absence status and temporal/source limitations; advisory-only coverage cannot establish zero deduction; missing geometry is distinguished from full overlap; missing/partial data remain unavailable or explicitly bounded.",
        "Non-modelled opportunities (stabilized residential, reserves, unknown eligibility, conditional exceptional restrictions, other or unknown-stage designations) are excluded from capacity subtotal and disclosed with counts, gross area, geometry status and eligibility reasons.",
        "Parcels without mapped buildings are not treated as automatically available land; registered land categories are not physical land cover or legal constraints.",
        "Verified area-specific conditions are carried with exact identifiers, document/page references and scope but are not translated into numeric dwelling capacity or compliance; missing coverage is not verified absence.",
        "Conditional demand comparison uses validated housing-demand dwelling-unit requirements only with compatible municipality, horizon, status allowlist and units; exact planning cutoff and remaining annual slice determine overlap; linear realization schedule and partial-year proration are explicit conditional assumptions, not a delivery forecast or proof that demand will be satisfied.",
        "Gross new-build capacity compares with gross new-construction requirement only under explicit compatible redevelopment/removal accounting; net stock change and occupied requirement are contextual signed differences without occupancy/reserve/reuse satisfaction claims; replacement units and modeled exogenous losses stay separate; historical gross completions compare with gross annual equivalent under the same schedule.",
        "No residential capacity guarantee, legally available land determination, ownership availability, infrastructure capacity, economic viability, developer interest, construction readiness, strategic recommendation, composition integration or web publication is produced.",
    ]
    contract = consumption_contract or {
        "authoritative_statuses": [STATUS_VALIDATED, STATUS_LIMITED],
        "rule": "Consumers must ignore rejected/unavailable findings and values; limited values stay limited and conditional; unavailable capacity or demand is never zero.",
    }
    return {
        "municipality": municipality,
        "status": validation_status,
        "findings": findings,
        "definitions": definitions,
        "consumption_contract": contract,
        "assumptions": assumptions,
        "limitations": sorted(
            {
                "conditional_capacity_scenarios_not_statutory",
                "capacity_not_legally_available_land_or_construction_readiness",
                "demand_comparison_conditional_not_demand_satisfaction",
                *(
                    ["housing_demand_dependency_unavailable"]
                    if demand_info is None
                    else []
                ),
            }
        ),
    }


def _validate_evidence_source_references(evidence, valid_source_ids, municipality_code, as_of):
    referenced = {
        str(source_id)
        for finding in evidence.get("findings", [])
        for source_id in finding.get("source_ids", [])
    }
    missing = sorted(referenced - set(valid_source_ids))
    return _check_row(
        municipality_code,
        layer_or_source="evidence",
        feature_class="evidence",
        check="evidence_source_reference_integrity",
        status=STATUS_VALIDATED if not missing else STATUS_REJECTED,
        observed_value=len(referenced),
        expected_or_threshold="every evidence source_id resolves to an actual normalized source or dependency entry",
        unit="source IDs",
        affected_count=len(missing),
        detail=f"unknown={', '.join(missing)}" if missing else "All evidence source references resolve",
        source_id="evidence",
        reference_date=as_of,
    )


def _apply_terminal_failure_gating(tables, evidence, hard_failures, scenario_version):
    reason = "terminal validation failure: " + "; ".join(
        sorted({str(item.get("check")) for item in hard_failures})
    )
    for row in tables.get("area_capacity.csv", []):
        row["capacity_status"] = "validation_failed"
        row["status"] = STATUS_REJECTED
        row["conditionality"] = reason
        for field in TERMINAL_CLEAR_FIELDS:
            if field in row:
                row[field] = None
        row["limitations"] = f"{row.get('limitations', '')}; {reason}".strip("; ")
    for row in tables.get("residential_area_inventory.csv", []):
        row["status"] = STATUS_REJECTED
        row["limitations"] = f"{row.get('limitations', '')}; {reason}".strip("; ")
    for row in tables.get("development_conditions.csv", []):
        row["status"] = STATUS_REJECTED
        row["condition_status"] = "terminal_validation_failed"
        row["verification_note"] = f"{row.get('verification_note', '')}; {reason}".strip("; ")
    for row in tables.get("capacity_summary.csv", []):
        row["status"] = STATUS_REJECTED
        row["capacity_status"] = "validation_failed"
        row["limitations"] = f"{row.get('limitations', '')}; {reason}".strip("; ")
        for field in list(row):
            if field.endswith(
                ("_m2", "_dwellings", "_residents", "_count")
            ) and field not in {"capacity_scenario_id"}:
                if field not in {
                    "capacity_candidate_area_count",
                    "capacity_evaluated_area_count",
                    "capacity_conditional_area_count",
                    "capacity_unavailable_area_count",
                }:
                    row[field] = None
    for row in tables.get("capacity_demand_comparison.csv", []):
        row["comparison_status"] = "validation_failed"
        row["comparison_reason"] = reason
        row["conditionality"] = reason
        for field in TERMINAL_CLEAR_FIELDS:
            if field in row:
                row[field] = None
        for field in list(row):
            if "ratio" in field or "minus" in field:
                if field in row and field != "capacity_scenario_version":
                    row[field] = None
    for row in tables.get("capacity_assumptions.csv", []):
        if row.get("status") not in {"analytical_assumption_not_legal_determination"}:
            row["status"] = "terminal_validation_failed"
    evidence["status"] = "validation_failed"
    evidence["consumption_contract"] = {
        "authoritative_statuses": [],
        "rule": "Terminal validation failure: every finding is rejected and unusable.",
    }
    evidence["limitations"] = sorted(
        {*evidence.get("limitations", []), "terminal_validation_failure"}
    )
    for finding in evidence.get("findings", []):
        finding["status"] = STATUS_REJECTED
        finding["value"] = None
        finding["reason"] = reason
    return tables, evidence


def _polygonal(geometry):
    if geometry is None or geometry.is_empty:
        return None
    if not geometry.is_valid:
        geometry = shapely.make_valid(geometry)
    if geometry.geom_type in {"Polygon", "MultiPolygon"}:
        return geometry
    parts = [
        part
        for part in shapely.get_parts(geometry)
        if part.geom_type in {"Polygon", "MultiPolygon"}
    ]
    if not parts:
        return None
    result = shapely.union_all(parts)
    return result if result is not None and not result.is_empty else None


def _geospatial_rows(inventory_rows, capacity_rows, scenario_version):
    central_by_area = {
        (str(row.get("plan_id")), str(row.get("area_id"))): row
        for row in capacity_rows
        if row.get("capacity_scenario_id") == "central"
    }
    residential_rows = []
    for row in inventory_rows:
        geometry = _polygonal(row.get("_geometry"))
        if geometry is None or geometry.is_empty:
            continue
        residential_rows.append(
            {
                "residential_area_uid": f"{row.get('plan_id')}::{row.get('area_id')}",
                "municipality_code": row.get("municipality_code"),
                "plan_id": row.get("plan_id"),
                "area_id": row.get("area_id"),
                "area_name": row.get("area_name"),
                "area_type": row.get("area_type"),
                "functional_use_code": row.get("functional_use_code"),
                "functional_use_class": row.get("functional_use_class"),
                "residential_eligible": row.get("residential_eligible"),
                "residential_opportunity_type": row.get("residential_opportunity_type"),
                "capacity_relevant": row.get("capacity_relevant"),
                "gross_area_m2": _number(row.get("gross_area_m2")),
                "unique_allocated_area_m2": row.get("unique_allocated_area_m2"),
                "existing_dwelling_count": row.get("existing_dwelling_count"),
                "occupied_footprint_area_m2": _number(row.get("occupied_footprint_area_m2")),
                "combined_constraint_area_m2": _number(row.get("combined_constraint_area_m2")),
                "combined_constraint_coverage_status": row.get(
                    "combined_constraint_coverage_status"
                ),
                "status": row.get("status"),
                "geometry": geometry,
            }
        )
    capacity_geo = []
    for row in inventory_rows:
        if not row.get("capacity_relevant"):
            continue
        geometry = _polygonal(row.get("_unique_geometry"))
        if geometry is None or geometry.is_empty:
            continue
        key = (str(row.get("plan_id")), str(row.get("area_id")))
        central = central_by_area.get(key, {})
        capacity_geo.append(
            {
                "capacity_area_uid": f"{key[0]}::{key[1]}",
                "municipality_code": row.get("municipality_code"),
                "plan_id": key[0],
                "area_id": key[1],
                "area_name": row.get("area_name"),
                "area_type": row.get("area_type"),
                "functional_use_code": row.get("functional_use_code"),
                "functional_use_class": row.get("functional_use_class"),
                "residential_opportunity_type": row.get("residential_opportunity_type"),
                "capacity_status": central.get("capacity_status"),
                "scenario_version": scenario_version,
                "gross_designated_area_m2": _number(central.get("gross_designated_area_m2")),
                "unique_allocated_area_m2": _number(central.get("unique_allocated_area_m2")),
                "existing_dwelling_count": row.get("existing_dwelling_count"),
                "central_conditional_net_residential_area_m2": _number(
                    central.get("conditional_net_residential_area_m2")
                ),
                "central_theoretical_gross_capacity_dwellings": _number(
                    central.get("gross_theoretical_capacity_dwellings")
                ),
                "central_conditional_gross_capacity_dwellings": _number(
                    central.get("conditional_gross_capacity_dwellings")
                ),
                "central_replacement_or_redevelopment_capacity_dwellings": _number(
                    central.get("replacement_or_redevelopment_capacity_dwellings")
                ),
                "central_potential_additional_dwellings": _number(
                    central.get("potential_additional_dwellings")
                ),
                "central_potential_resident_capacity": _number(
                    central.get("potential_resident_capacity")
                ),
                "status": central.get("status"),
                "geometry": geometry,
            }
        )
    residential_rows.sort(key=lambda row: str(row["residential_area_uid"]))
    capacity_geo.sort(key=lambda row: str(row["capacity_area_uid"]))
    return residential_rows, capacity_geo


def _write_geospatial(destination, name, rows):
    spec = GEOSPATIAL_LAYERS[name]
    properties = spec["properties"]
    key = spec["key"]
    if rows:
        frame = gpd.GeoDataFrame(rows, geometry="geometry", crs=METRIC_CRS)
        frame = frame.sort_values(key).reset_index(drop=True)
        validate_layer(
            frame,
            f"capacity_{name}",
            METRIC_CRS,
            {"Polygon", "MultiPolygon"},
            key,
        )
        coordinate_extent(frame, f"capacity_{name}")
    else:
        frame = gpd.GeoDataFrame(
            {column: pd.Series(dtype=object) for column in properties},
            geometry=gpd.GeoSeries([], crs=METRIC_CRS),
            crs=METRIC_CRS,
        )
        validate_layer(
            frame,
            f"capacity_{name}",
            METRIC_CRS,
            {"Polygon", "MultiPolygon"},
            key,
            allow_empty=True,
        )
    out = gpd.GeoDataFrame(frame, geometry="geometry", crs=METRIC_CRS)
    for column in properties:
        if column not in out:
            out[column] = None
    out.to_parquet(
        destination / f"{name}.parquet",
        index=False,
        schema_version=GEOPARQUET_SCHEMA_VERSION,
    )
    geojson = _canonical_geojson(out, key, properties)
    (destination / f"{name}.geojson").write_text(
        json.dumps(
            geojson,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        + "\n",
        encoding="utf-8",
    )


def _normalised_source_state(sources_payload):
    result = {}
    if not isinstance(sources_payload, dict):
        return result
    state = sources_payload.get("source_state")
    if isinstance(state, dict):
        for source_id, entry in sorted(state.items()):
            if not isinstance(entry, dict):
                continue
            result[str(source_id)] = {
                key: entry.get(key)
                for key in (
                    "source_id",
                    "family",
                    "status",
                    "provider",
                    "url",
                    "metadata_url",
                    "sha256",
                    "dataset_reference_date",
                    "reference_date_status",
                    "version",
                    "crs",
                    "license",
                    "limitations",
                    "failure_class",
                    "coverage_note",
                    "legal_status",
                    "designation_status",
                    "construction_effect",
                    "coverage_status",
                )
                if entry.get(key) is not None
            }
    for bucket in ("verified_objects", "rejected_or_unavailable"):
        entries = sources_payload.get(bucket)
        if not isinstance(entries, dict):
            continue
        for source_id, entry in sorted(entries.items()):
            if str(source_id) in result or not isinstance(entry, dict):
                continue
            result[str(source_id)] = {
                key: entry.get(key)
                for key in (
                    "source_id",
                    "family",
                    "status",
                    "provider",
                    "url",
                    "sha256",
                    "dataset_reference_date",
                    "reference_date_status",
                    "version",
                    "license",
                    "limitations",
                    "failure_class",
                    "coverage_note",
                    "legal_status",
                    "coverage_status",
                )
                if entry.get(key) is not None
            }
    return result


def _build_source_index(planning_info, demand_info):
    dependency_entries = {
        "spatial_8a_run": {
            "source_id": "spatial_8a_run",
            "family": "analytical_dependency",
            "status": "available",
            "provider": "validated phase 8A spatial run",
            "analytical_fingerprint": None,
            "contract_version": None,
        },
        "spatial_planning_run": {
            "source_id": "spatial_planning_run",
            "family": "analytical_dependency",
            "status": "available",
            "provider": "validated phase 8B spatial-planning run",
            "analytical_fingerprint": planning_info.get("analytical_fingerprint"),
            "contract_version": planning_info.get("contract_version"),
        },
        "housing_demand_run": {
            "source_id": "housing_demand_run",
            "family": "analytical_dependency",
            "status": "available" if demand_info is not None else "unavailable",
            "provider": "validated housing-demand run",
            "analytical_fingerprint": (
                demand_info.get("analytical_fingerprint") if demand_info is not None else None
            ),
            "contract_version": (
                demand_info.get("contract_version") if demand_info is not None else None
            ),
        },
    }
    inherited = _normalised_source_state(planning_info.get("sources") or {})
    if demand_info is not None:
        demand_sources = demand_info.get("sources") or {}
        for source_id, entry in _normalised_source_state(demand_sources).items():
            inherited.setdefault(f"housing_demand:{source_id}", entry)
    for source_id, entry in inherited.items():
        dependency_entries[source_id] = entry
    return dependency_entries


def _write_report(
    destination,
    municipality,
    planning_info,
    spatial_info,
    demand_info,
    scenario_version,
    scenarios,
    inventory_rows,
    capacity_rows,
    summary_rows,
    condition_rows,
    comparison_rows,
    checks,
    limitations,
    validation_status,
    opportunity_coverage_rows=None,
    regulation_review=None,
):
    lines = [
        f"# Rezidenční rozvojová kapacita a srovnání s podmíněnou poptávkou – {municipality.get('name')}",
        "",
        f"Rozhodné datum plánování (as-of): `{planning_info.get('as_of')}`. Kód obce: `{municipality.get('code')}`. "
        f"Scénáře kapacity verze `{scenario_version}`.",
        "",
        "Tento výstup odhaduje podmíněnou rezidenční rozvojovou kapacitu z ověřených účinných "
        "územních plánů a porovnává ji s podmíněnými scénáři potřeby bydlení. Není určením "
        "právně dostupných pozemků, stavební připravenosti, ekonomické proveditelnosti, "
        "developerského zájmu, vlastnických vztahů ani závazného výhledu výstavby. "
        "Přebytek teoretické kapacity neprokazuje uspokojení poptávky po bydlení.",
        "",
        "## Metodika, scénáře a hranice výkladu",
        "",
        "Kapacita se počítá pouze z účinných ploch územního plánu s ověřenou použitelnou "
        "regulací. Původní deklarovaná i upstream vyřešená způsobilost se uchovávají; konflikt "
        "nebo zamítnutí z fáze 8B se nikdy nepovyšuje na způsobilost. Vývojové a přestavbové "
        "plochy musí mít ověřené označení fáze; smíšené plochy bez ověřené fáze vývoje nebo "
        "přestavby jsou evidovány jako nemodelované (`mixed_use_unknown_stage`) a nikoli jako "
        "rozvojová kapacita. Stabilizované obytné plochy se evidují jako stávající stav, nikoli "
        "jako dodatečná rozvojová kapacita.",
        "",
        "Vymezení ploch, funkční regulace a plošně specifická pravidla se párují výhradně podle "
        "přesné identity plánu a plochy. Nevyřešené nesrovnalosti identifikátorů PDF/GIS se "
        "karanténují a nikdy se nepřiřazují podle přípony nebo podobnosti. Kapacita založená "
        "pouze na obecném funkčním povolení je výslovně podmíněna nevyřešenými, omezeně "
        "doloženými, nemodelovanými nebo nedodanými plošně specifickými pravidly. Ověřené "
        "plošně specifické podmínky (např. plánovací smlouva, územní studie, etapizace, "
        "výškové nebo prostorové omezení) jsou přenášeny jako textové podmínky s dokumentem, "
        "stranou a identifikátorem, ale nejsou překládány na číselnou kapacitu a nezakládají "
        "tvrzení o splnění, právní shodě ani stavebním povolení. Chybějící pokrytí plošně "
        "specifických pravidel není potvrzenou nepřítomností podmínek.",
        "",
        "| Scénář | Hustota (bytů/ha čisté rezidenční plochy) | Rezidenční podíl | Veřejná prostranství a infrastruktura | Srážka překryvem omezení | Realizační podíl | Doba dodání (roky) | Osoby na dodatečný byt |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name in ("low", "central", "high"):
        s = scenarios[name]
        lines.append(
            f"| {name} | {s['dwelling_density_per_net_residential_ha']} | "
            f"{s['residential_share_of_available_land']} | "
            f"{s['public_space_infrastructure_deduction_share']} | "
            f"{s['constraint_overlay_deduction_share']} | "
            f"{s['realization_rate_within_horizon']} | {s['delivery_period_years']} | "
            f"{s['residents_per_additional_dwelling']} |"
        )
    lines += [
        "",
        "Hustoty 12/20/30 bytů/ha čisté rezidenční plochy jsou ilustrativní podmíněné "
        "předpoklady, nikoli zákonné limity. Srážky jsou výslovné podmíněné předpoklady; "
        "srážka překryvem omezení se aplikuje jen na použitelné descriptorové vrstvy "
        "(právně závazné nebo potenciálně limitující) s ověřeným číselným nebo absenčním "
        "stavem. Pouze poradenské překryvy nemohou prokázat nulovou srážku. Stávající místní "
        "hustota z fáze 8A je uvedena pouze jako kontext v `capacity_assumptions.csv`; její "
        "hrubé mřížkové a footprintové jmenovatele nejsou shodné s čistou rezidenční plochou, "
        "a proto nejde o kalibraci stejného jmenovatele ani o zákonný limit.",
        "",
        "## Inventář ploch a pokrytí příležitostí",
        "",
        f"Celkem řádků inventáře: {len(inventory_rows)}; kapacitně relevantních ploch: "
        f"{sum(1 for row in inventory_rows if _bool(row.get('capacity_relevant')))}.",
        "",
    ]
    categories = Counter(
        str(row.get("residential_opportunity_type") or "") for row in inventory_rows
    )
    lines += [
        "| Kategorie | Počet |",
        "| --- | ---: |",
    ]
    for category, count in sorted(categories.items()):
        lines.append(f"| {category} | {count} |")
    coverage_rows = opportunity_coverage_rows or []
    if coverage_rows:
        lines += [
            "",
            "Členění modelovaných a nemodelovaných příležitostí podle typu plochy, funkčního "
            "kódu, důvodu způsobilosti, geometrie a plošně specifických pravidel "
            "(`opportunity_coverage.csv`):",
            "",
            "| Stav plánu | Zahrnuto | Typ příležitosti | Typ plochy | Funkční kód | Způsobilost | Důvod | Geometrie | Plošná pravidla | Počet | Hrubá plocha známá (m²) | Jedinečná přidělená plocha (m²) | Modelováno |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- | ---: | ---: | ---: | --- |",
        ]
        for row in coverage_rows:
            lines.append(
                f"| {row.get('plan_status')} | {row.get('analysis_included')} | "
                f"{row.get('opportunity_type')} | {row.get('area_type')} | "
                f"{row.get('functional_use_code')} | {row.get('residential_eligible')} | "
                f"{row.get('eligibility_reason')} | {row.get('capacity_geometry_status') or row.get('geometry_status')} | "
                f"{row.get('area_specific_regulation_status')} | {row.get('count')} | "
                f"{_plain(row.get('gross_area_m2'))} | {_plain(row.get('unique_allocated_area_m2'))} | "
                f"{row.get('included_in_capacity')} |"
            )
        lines += [
            "",
            "Chybějící geometrie je odlišena od plochy skutečně plně překryté a přidělené jiné "
            "kapacitní ploše. Nemodelované příležitosti nejsou nulovou příležitostí, nejsou "
            "zahrnuty do kapacitního součtu a jejich chybějící geometrie se nepočítá jako nula.",
        ]
    lines += [
        "",
        "## Jedinečné přidělení stávajících budov a částečná evidence",
        "",
        "Každý registrovaný identifikátor budovy se globálně přiřadí právě jednou jedinečné "
        "geometrii způsobilé plochy: nejprve přísným vnitřkem (`contains`), při sdílené hraně "
        "nebo vrcholu deterministickým lexikografickým pravidlem podle `plan_id` a `area_id`. "
        "Součet přiřazených identifikátorů a bytů se nezávisle odsouhlasí proti globálnímu "
        "souhrnu. Pouhá dostupnost bodové vrstvy (`point_data_status=available`) nezakládá "
        "úplnou zásobu: pozorované počty jsou dolní mezí, horní mez je nedostupná a chybějící "
        "atributy bytů, chybějící geometrie bodů nebo duplicitní identifikátory budov se "
        "vykazují odděleně a nikdy se nemění na nulu. Přesné nahrazovací, dodatečné a čisté "
        "kapacity se při neúplné stávající zásobě zadržují a publikují se odůvodněné meze, "
        "pokud jsou odvoditelné.",
        "",
        "## Souhrn kapacity a tok zásoby",
        "",
        "| Scénář | Stav | Kandidáti | Hodnocené plochy | Hrubá teoretická kapacita (byty) | Podmíněná čistá plocha (m²) | Hrubá nová kapacita zásoby (byty) | Pozitivní dodatečné byty | Nahrazovací kapacita (byty) | Nerealizovaná ztráta zásoby (byty) | Podepsaná čistá změna zásoby (byty) | Rezidenční kapacita (osoby) | Meze dodatečných bytů | Meze nahrazovací kapacity | Meze čisté změny | Stav toku zásoby |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | --- | --- |",
    ]
    for row in summary_rows:
        lines.append(
            f"| {row.get('capacity_scenario_id')} | {row.get('capacity_status')} | "
            f"{row.get('capacity_candidate_area_count')} | {row.get('capacity_evaluated_area_count')} | "
            f"{_plain(row.get('gross_theoretical_capacity_dwellings'))} | "
            f"{_plain(row.get('conditional_net_residential_area_m2'))} | "
            f"{_plain(row.get('gross_new_stock_capacity_dwellings'))} | "
            f"{_plain(row.get('positive_additional_dwellings'))} | "
            f"{_plain(row.get('replacement_or_redevelopment_capacity_dwellings'))} | "
            f"{_plain(row.get('unreplaced_stock_loss_dwellings'))} | "
            f"{_plain(row.get('signed_net_stock_change_dwellings'))} | "
            f"{_plain(row.get('potential_resident_capacity'))} | "
            f"{_plain(row.get('additional_capacity_lower_bound'))} až {_plain(row.get('additional_capacity_upper_bound'))} | "
            f"{_plain(row.get('replacement_capacity_lower_bound'))} až {_plain(row.get('replacement_capacity_upper_bound'))} | "
            f"{_plain(row.get('signed_net_stock_change_lower_bound'))} až {_plain(row.get('signed_net_stock_change_upper_bound'))} | "
            f"{row.get('stock_flow_accounting_status')} |"
        )
    lines += [
        "",
        "Pro přestavbové a transformační plochy se výslovně modeluje scénář plného nahrazení: "
        "stávající zásoba je ovlivněna a odstraněna, hrubá nová kapacita se s ní porovná jako "
        "nahrazovací kapacita (min(hrubá, stávající)) a kladné dodatečné byty jsou max(0, hrubá "
        "- stávající). Nerealizovaná ztráta zásoby je max(0, stávající - hrubá). Odsouhlasují se "
        "identity: hrubá nová kapacita - odstraněná zásoba = podepsaná čistá změna zásoby = "
        "pozitivní dodatečné byty - nerealizovaná ztráta. Nejde o predikci demolice ani "
        "zachování; při nejistém zachování nebo odstranění zůstává tok zásoby podmíněný nebo "
        "vymezený mezemi. Pozitivní dodatečné byty zůstávají nezápornou metrikou a nejsou "
        "zaměňovány s podepsanou čistou změnou zásoby portfolia. Hrubá nová stavební kapacita "
        "a čisté nebo dodatečné byty jsou v souhrnech i srovnání oddělené pojmy. Kapacitní "
        "hodnoty `null`/`unavailable` nejsou nulou. Vlastnictví, kapacita infrastruktury, "
        "ekonomická proveditelnost, zájem developera a stavební připravenost jsou "
        "`unknown_not_assessed` a z geometrie se neodvozují.",
        "",
        "## Podmínky a plošně specifická pravidla",
        "",
        f"Zaznamenané podmínky/kontextové řádky: {len(condition_rows)} "
        f"(`development_conditions.csv`). Podmínky jsou ověřené textové odkazy nebo "
        "prostorové průniky; jejich splnění není ověřeno. Zemědělské kategorie pozemků jsou "
        "kontext, nikoli fyzický pokryv nebo dostupný rozvojový pozemek.",
        "",
    ]
    area_specific_conditions = [
        row
        for row in condition_rows
        if str(row.get("condition_scope") or "") == "area_specific"
    ]
    if area_specific_conditions:
        lines += [
            "Ověřené plošně specifické podmínky přenášené do strojově čitelných výstupů "
            "(identifikátor, dokument/strana, rozsah; text není překladem na číselnou kapacitu "
            "ani tvrzením o splnění nebo číselné shodě):",
            "",
            "| Plán | Plocha | Typ | Identifikátor | Dokument/odkaz | Text podmínky | Stav |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        seen_conditions = set()
        for row in area_specific_conditions:
            key = (
                row.get("plan_id"),
                row.get("area_id"),
                row.get("condition_type"),
                row.get("condition_identifier"),
                str(row.get("condition_text") or "")[:120],
            )
            if key in seen_conditions:
                continue
            seen_conditions.add(key)
            text = re.sub(r"\s+", " ", str(row.get("condition_text") or "")).strip()
            if len(text) > 300:
                text = text[:297] + "..."
            lines.append(
                f"| {row.get('plan_id')} | {row.get('area_id')} | {row.get('condition_type')} | "
                f"{row.get('condition_identifier')} | {row.get('source_document') or row.get('source_reference')} | "
                f"{text.replace('|', '/')} | {row.get('condition_status')} |"
            )
        lines.append("")
    rule_counts = Counter(
        str(
            row.get("area_specific_regulation_coverage_status")
            or row.get("area_specific_regulation_status")
            or "not_supplied_unverified"
        )
        for row in inventory_rows
        if _bool(row.get("capacity_relevant"))
    )
    all_rule_counts = Counter(
        str(
            row.get("area_specific_regulation_coverage_status")
            or row.get("area_specific_regulation_status")
            or "not_supplied_unverified"
        )
        for row in inventory_rows
        if str(row.get("plan_status") or "") == "effective"
        and _bool(row.get("analysis_included"))
    )
    not_supplied_capacity_ids = sorted(
        str(row.get("area_id") or "")
        for row in inventory_rows
        if _bool(row.get("capacity_relevant"))
        and str(
            row.get("area_specific_regulation_coverage_status")
            or row.get("area_specific_regulation_status")
            or "not_supplied_unverified"
        )
        == "not_supplied_unverified"
    )
    unresolved_capacity_ids = sorted(
        str(row.get("area_id") or "")
        for row in inventory_rows
        if _bool(row.get("capacity_relevant"))
        and str(
            row.get("area_specific_regulation_coverage_status")
            or row.get("area_specific_regulation_status")
            or ""
        )
        in {"unresolved_identifier_discrepancy", "limited_rule_evidence_not_definitive"}
    )
    lines += [
        "Celkové pokrytí plošně specifických pravidel mezi kapacitně relevantními plochami: "
        + ", ".join(f"{key}={value}" for key, value in sorted(rule_counts.items()))
        + ". Mezi všemi účinnými plochami inventáře: "
        + ", ".join(f"{key}={value}" for key, value in sorted(all_rule_counts.items()))
        + ". Kapacitně relevantní plochy bez dodaného plošně specifického pravidla "
        "(`not_supplied_unverified`): "
        + (", ".join(not_supplied_capacity_ids) if not_supplied_capacity_ids else "žádné")
        + ". Nevyřešené nebo omezeně doložené: "
        + (", ".join(unresolved_capacity_ids) if unresolved_capacity_ids else "žádné")
        + ". Nevyřešené identifikátory, omezeně doložená pravidla a nedodané pokrytí jsou "
        "uvedeny v `residential_area_inventory.csv` a `development_conditions.csv`; chybějící "
        "pokrytí není ověřenou nepřítomností podmínek. Ověřené podmínky nezakládají tvrzení "
        "o splnění ani číselném souladu; další oficiální články nad rámec ověřeného adaptéru "
        "nejsou v tomto běhu ověřené. Kapacity z obecného povolení nesou příznak podmíněnosti "
        "a neobsahují tvrzení o číselném souladu s podmínkami.",
        "",
        "## Srovnání s podmíněnou poptávkou",
        "",
    ]
    if demand_info is None:
        lines.append(
            "Validovaný výstup `housing-demand` nebyl k dispozici; srovnání je "
            "`unavailable_housing_demand` a nikoli nulové. Kapacita je nadále podmíněně "
            "vykazována bez srovnání."
        )
    else:
        compatible = [
            row
            for row in comparison_rows
            if str(row.get("comparison_status") or "").startswith(
                "conditional_demand_comparison"
            )
        ]
        incompatible = len(comparison_rows) - len(compatible)
        lines += [
            f"Využit výstup `housing-demand` s analytickým otiskem "
            f"`{demand_info.get('analytical_fingerprint')}` (otvírací rok "
            f"{demand_info.get('opening_year')}, horizont {demand_info.get('horizon_year')}). "
            f"Kompatibilních řádků srovnání: {len(compatible)}; nekompatibilních/nedostupných: "
            f"{incompatible}.",
            "",
            "Srovnání používá výslovné referenční období a plánovací časový řez: přesné maximum "
            "z data as-of plánování a data nabytí účinnosti plánu vymezuje zbývající překryv s "
            "horizontem poptávky. Ze standardního ročního výstupu `construction_requirements.csv` "
            "se použije validovaný zbytek poptávky po tomto řezu; částečný kalendářní rok se "
            "lineárně poměří. Pokud by plánovací snímek ležel mimo horizont poptávky, je srovnání "
            "nekompatibilní. Scénář lineárního plnění se poměří skutečnou zbývající délkou "
            "překryvu (`min(1, zbývající roky / doba dodání)`), takže jednoletý a patnáctiletý "
            "horizont nejsou zaměňovány. Jde o podmíněný plánovací předpoklad, nikoli předpověď "
            "dodávky.",
            "",
            "Srovnávají se pouze jednotky bytů a rozlišují se pojmy: podmíněná hrubá nová "
            "stavební kapacita vůči zbývající hrubé potřebě nové výstavby pouze za výslovného "
            "předpokladu kompatibilního plného nahrazení a odstraňování bez dvojího započtení "
            "náhrady; podepsaná čistá změna zásoby vůči podepsané potřebě obydlených bytů je "
            "kontextový rozdíl bez tvrzení o uspokojení, obsazenosti, rezervě nebo opětovném "
            "využití; nahrazovací jednotky se porovnávají odděleně s modelovanými exogenními "
            "ztrátami a nepřičítají se znovu k hrubé kapacitě; historické hrubé dokončené byty "
            "se porovnávají s hrubým ročním ekvivalentem při stejném scénáři plnění. Záporná "
            "potřeba obydlených bytů je přípustná; poměry s nulovým nebo záporným jmenovatelem "
            "se nevykazují. Při neúplné stávající zásobě jsou přesné dodatečné, nahrazovací a "
            "čisté hodnoty zadrženy a publikují se meze; hrubé srovnání zůstává podmíněné. "
            "Přebytek teoretické kapacity není důkazem uspokojení poptávky ani dodavatelnou "
            "nabídkou.",
            "",
            "| Kapacitní scénář | Stav srovnání | Zbývající překryv (roky) | Zbývající hrubá potřeba (byty) | Zbývající dodatečná potřeba (byty) | Hrubá nová kapacita (byty) | Podepsaná čistá změna zásoby (byty) | Lineární podíl plnění | Hrubý rozdíl (byty) | Čistý rozdíl (byty) | Nahrazovací rozdíl (byty) | Roční ekvivalentní rozdíl (byty/rok) |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for row in comparison_rows[:24]:
            lines.append(
                f"| {row.get('capacity_scenario_id')} | {row.get('comparison_status')} | "
                f"{_plain(row.get('remaining_overlap_years'))} | "
                f"{_plain(row.get('remaining_gross_new_construction_requirement'))} | "
                f"{_plain(row.get('remaining_additional_occupied_requirement'))} | "
                f"{_plain(row.get('conditional_gross_new_build_capacity_dwellings'))} | "
                f"{_plain(row.get('conditional_net_stock_change_capacity_dwellings'))} | "
                f"{_plain(row.get('linear_annual_realization_fraction'))} | "
                f"{_plain(row.get('gross_capacity_minus_gross_new_construction_requirement_dwellings'))} | "
                f"{_plain(row.get('net_stock_change_minus_additional_occupied_requirement_dwellings'))} | "
                f"{_plain(row.get('replacement_units_minus_exogenous_losses_requirement_dwellings'))} | "
                f"{_plain(row.get('gross_annual_equivalent_minus_historical_mean_annual_completions'))} |"
            )
        lines.append("")
    lines += [
        "## Omezení a kontrola",
        "",
        f"- Stav validace: `{validation_status}`; kontrolní souhrn: "
        + ", ".join(
            f"{key}={value}"
            for key, value in sorted(Counter(row.get("status") for row in checks).items())
        )
        + ".",
        "- Omezení: " + (", ".join(limitations) if limitations else "žádná zaznamenaná"),
        "- Analytické výstupy jsou oddělené od `execution.json`; cesty a časy běhu nejsou v analytické identitě.",
        "- Nejsou implementovány odhady stavební proveditelnosti, strategická doporučení, kompoziční integrace fáze 8D ani webová publikace.",
    ]
    if regulation_review and regulation_review["assertions"]:
        lines.extend([
            "",
            "## Použití citovaných regulativů v odhadu",
            "",
            f"Otázky pro odborníka: {len(regulation_review['expert_review_queue'])}. "
            f"Chybějící vstupy modelu: {len(regulation_review['model_input_queue'])}. "
            f"Zdrojové podklady k ověření: {len(regulation_review['source_input_queue'])}. "
            "Dotčené plochy, důvody a odkazy na zdroje uvádí "
            "[kontrolní záznam ve validaci](validation.json).",
        ])
    (destination / "report.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )


def _geospatial_contract_payload(municipality):
    return {
        "contract_version": OUTPUT_CONTRACT_VERSION,
        "analytical_contract_version": ANALYTICAL_CONTRACT_VERSION,
        "municipality": municipality,
        "crs": {
            "analysis": "EPSG:5514",
            "web_geojson": "OGC:CRS84 (EPSG:4326 longitude, latitude)",
        },
        "layers": {
            name: {
                "crs": spec["crs"],
                "web_crs": spec["web_crs"],
                "geometry_types": spec["geometry_types"],
                "key": spec["key"],
                "properties": spec["properties"],
                "files": {"metric": f"{name}.parquet", "web": f"{name}.geojson"},
            }
            for name, spec in sorted(GEOSPATIAL_LAYERS.items())
        },
        "datasets": {
            name: {"file": name, "fields": fields}
            for name, fields in sorted(CSV_FIELDS.items())
        },
        "consumption_contract": {
            "authoritative_statuses": [STATUS_VALIDATED, STATUS_LIMITED],
            "rule": "Conditional capacity and demand comparisons are limited/conditional; unavailable/rejected values are null and unusable; terminal validation failure rejects every finding and clears values.",
            "forbidden_interpretations": [
                "designated development area as legally available or buildable land",
                "conditional capacity as guaranteed construction, permit eligibility or feasible capacity",
                "unregulated density, height, floor-area or plot-size limit",
                "parcel without mapped building as automatically available land",
                "registered land category as physical land cover or legal constraint",
                "constraint overlay intersection as standalone legal prohibition",
                "excess theoretical capacity as proof of satisfied housing demand or deliverable supply",
                "realization rate or delivery period as a forecast schedule",
                "partial observed existing stock as complete stock or exact replacement/net capacity",
                "advisory-only constraint coverage as established zero deduction",
                "gross new-build capacity as net portfolio stock change without removed-stock and unreplaced-loss accounting",
                "whole-horizon demand equated with remaining overlap after planning reference cutoff",
                "verified condition text as satisfaction, legal compliance or numeric capacity translation",
                "missing area-specific rule coverage as verified absence or density calibration against incompatible gross-grid denominators as statutory limit",
                "readiness, ownership, infrastructure capacity, economic viability or developer interest inferred from geometry",
            ],
        },
        "scope_restrictions": [
            "no_phase_8d_composition_integration",
            "no_web_publication",
            "no_strategic_recommendations",
            "no_investment_feasibility_model",
            "no_legal_land_availability_determination",
            "no_construction_readiness_determination",
        ],
    }


def _load_assumption_config(assumptions_path):
    if assumptions_path is None:
        version, scenarios = spatial_capacity.validate_capacity_scenarios()
        return version, scenarios, None, []
    path = Path(assumptions_path)
    if not path.is_file():
        raise ValueError(f"Capacity assumptions file not found: {path}")
    try:
        payload = _read_json(path)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        raise ValueError(f"Invalid capacity assumptions JSON: {error}") from error
    digest = _sha256(path)
    if not isinstance(payload, dict):
        raise ValueError("Capacity assumptions JSON must be an object")
    if "scenarios" in payload:
        raw_scenarios = payload.get("scenarios")
        version = payload.get("scenario_version") or payload.get("version")
    else:
        raw_scenarios = payload
        version = payload.get("scenario_version") or payload.get("version")
        if "scenario_version" in raw_scenarios:
            raw_scenarios = {
                key: value
                for key, value in raw_scenarios.items()
                if key not in {"scenario_version", "version"}
            }
    version, scenarios = spatial_capacity.validate_capacity_scenarios(
        raw_scenarios, version=version or spatial_capacity.CAPACITY_SCENARIO_VERSION
    )
    source_basis = f"assumptions_adapter_sha256:{digest}"
    local_inputs = [
        {"role": "capacity_assumptions", "sha256": digest, "suffix": path.suffix.casefold()}
    ]
    return version, scenarios, source_basis, local_inputs


def _dependency_identity(spatial_info, planning_info, demand_info):
    spatial_checkpoint = spatial_info.get("checkpoint") or {}
    spatial_files = spatial_checkpoint.get("analytical_files") or {
        name: digest
        for name, digest in (spatial_checkpoint.get("files") or {}).items()
        if name != (spatial_checkpoint.get("execution_metadata_file") or EXECUTION_METADATA_FILE)
    }
    demand_identity = None
    if demand_info is not None:
        demand_identity = {
            "analytical_fingerprint": demand_info.get("analytical_fingerprint"),
            "contract_version": demand_info.get("contract_version"),
            "analytical_files": demand_info.get("analytical_files") or {},
            "domain_scope": demand_info.get("domain_scope") or {},
            "state": demand_info.get("state"),
        }
    return {
        "spatial_8a": {
            "analytical_fingerprint": spatial_info.get("analytical_fingerprint"),
            "contract_version": str(
                (spatial_info.get("geospatial_contract") or {}).get("contract_version")
                or ""
            ),
            "analytical_files": spatial_files,
            "state": spatial_checkpoint.get("state"),
        },
        "spatial_planning": {
            "analytical_fingerprint": planning_info.get("analytical_fingerprint"),
            "contract_version": planning_info.get("contract_version"),
            "analytical_contract_version": planning_info.get("analytical_contract_version"),
            "analytical_files": planning_info.get("analytical_files") or {},
            "upstream_spatial_fingerprint": planning_info.get(
                "upstream_spatial_fingerprint"
            ),
            "as_of": planning_info.get("as_of"),
            "state": planning_info.get("state"),
        },
        "housing_demand": demand_identity,
    }


def _execution_dependency_paths(spatial_path, planning_path, demand_path):
    return {
        "spatial_8a": str(Path(spatial_path).resolve()),
        "spatial_planning": str(Path(planning_path).resolve()),
        "housing_demand": str(Path(demand_path).resolve()) if demand_path else None,
    }


def run(
    query,
    *,
    district=None,
    runs_root=Path("runs"),
    out=DEFAULT_OUT,
    spatial_run=None,
    planning_run=None,
    housing_demand_run=None,
    assumptions=None,
    offline=False,
    discover_housing_demand=True,
):
    """Run autonomous phase 8C capacity analysis and conditional demand comparison."""
    runs_root = Path(runs_root)
    out = Path(out)
    scenario_version, scenarios, assumptions_source_basis, assumption_inputs = (
        _load_assumption_config(assumptions)
    )
    if assumptions_source_basis is None:
        assumptions_source_basis = (
            f"built_in_default_scenario_version:{scenario_version}"
        )
    if planning_run is not None:
        planning_info = validate_spatial_planning_run(
            Path(planning_run), query=query, district=district
        )
    else:
        planning_info = _discover_spatial_planning_run(query, district, runs_root)
    resolved_spatial_run = _resolve_spatial_run(
        planning_info,
        spatial_run=spatial_run,
        query=query,
        district=district,
        runs_root=runs_root,
    )
    spatial_info = _load_spatial_geometry(
        resolved_spatial_run,
        query=query,
        district=district,
        runs_root=runs_root,
    )
    if str(spatial_info.get("analytical_fingerprint")) != str(
        planning_info.get("upstream_spatial_fingerprint")
    ):
        raise ValueError("Spatial dependency fingerprint mismatch with spatial-planning run")
    demand_info = None
    demand_run_path = None
    if housing_demand_run is not None:
        demand_info = validate_housing_demand_run(
            Path(housing_demand_run), query=query, district=district
        )
        demand_run_path = Path(housing_demand_run)
    elif discover_housing_demand:
        demand_info = _discover_housing_demand_run(query, district, runs_root)
        if demand_info is not None:
            demand_run_path = Path(demand_info["path"])
    else:
        demand_info = None
    municipality = planning_info["municipality"]
    code = str(municipality["code"])
    issues = []
    planning_data = _load_planning_data(planning_info, spatial_info, issues)
    inventory_rows = _prepare_inventory(
        planning_info, spatial_info, planning_data, issues
    )
    condition_rows = _build_development_conditions(
        inventory_rows, planning_data, issues
    )
    capacity_rows = _prepare_capacity(
        inventory_rows,
        planning_data,
        spatial_info,
        scenarios,
        scenario_version,
        issues,
    )
    regulation_review = _regulation_review_outcome(inventory_rows)
    opportunity_coverage_rows = _build_opportunity_coverage(
        inventory_rows, capacity_rows
    )
    summary_rows = _prepare_summary(
        municipality,
        planning_info,
        demand_info,
        inventory_rows,
        capacity_rows,
        scenarios,
        scenario_version,
        {},
    )
    comparison_rows, demand_summary_map = _prepare_demand_comparison(
        municipality,
        planning_info,
        demand_info,
        inventory_rows,
        summary_rows,
        scenarios,
        scenario_version,
        issues,
    )
    for summary in summary_rows:
        scenario_name = str(summary.get("capacity_scenario_id"))
        summary["demand_comparison_status"] = demand_summary_map.get(
            scenario_name, "not_evaluated"
        )
        summary["compatible_demand_scenario_count"] = demand_summary_map.get(
            f"{scenario_name}_compatible", 0
        )
        summary["incompatible_demand_scenario_count"] = demand_summary_map.get(
            f"{scenario_name}_incompatible", 0
        )
    assumptions_rows = _scenario_assumption_rows(
        code,
        scenario_version,
        scenarios,
        planning_data["density_context"],
        assumptions_source_basis,
    )
    source_index = _build_source_index(planning_info, demand_info)
    source_index["spatial_8a_run"].update(
        {
            "analytical_fingerprint": spatial_info.get("analytical_fingerprint"),
            "contract_version": (spatial_info.get("geospatial_contract") or {}).get(
                "contract_version"
            ),
        }
    )
    valid_source_ids = set(source_index)
    limitations = []
    if any(regulation_review[key] for key in (
        "expert_review_queue", "model_input_queue", "source_input_queue",
    )):
        limitations.append("material_regulation_review_or_model_input_unresolved")
    if planning_info["validation"].get("limitations"):
        limitations.extend(
            [f"spatial_planning:{item}" for item in planning_info["validation"]["limitations"]]
        )
    if not inventory_rows:
        limitations.append(
            "no_effective_machine_readable_plan_geometry_capacity_unavailable"
        )
    if any(
        row.get("residential_opportunity_type") == "existing_stabilized_residential"
        for row in inventory_rows
    ):
        limitations.append("existing_stabilized_residential_areas_excluded_from_additional_capacity")
    if any(
        row.get("capacity_relevant")
        and str(row.get("capacity_status") or "").startswith("unavailable")
        for row in capacity_rows
    ):
        limitations.append("some_capacity_candidates_unavailable_missing_inputs")
    if any(
        str(row.get("capacity_status") or "").startswith("conditional_capacity")
        and "partial_inputs" in str(row.get("capacity_status") or "")
        for row in capacity_rows
    ):
        limitations.append("conditional_capacity_partial_inputs")
    if any(
        "partial_non_modelled_opportunities" in str(row.get("capacity_status") or "")
        for row in summary_rows
    ):
        limitations.append("non_modelled_opportunities_excluded_from_capacity_subtotal")
    if any(
        str(row.get("area_specific_regulation_coverage_status") or "")
        == "not_supplied_unverified"
        for row in inventory_rows
        if row.get("capacity_relevant")
    ):
        limitations.append(
            "area_specific_rule_coverage_not_supplied_not_verified_absence"
        )
    if any(
        "unresolved_area_rules" in str(row.get("capacity_status") or "")
        or row.get("rule_conditionality_status")
        == "conditional_on_unresolved_area_specific_rules"
        for row in capacity_rows
    ):
        limitations.append("unresolved_area_specific_rules_quarantined")
    if any(
        _bool(row.get("regulation_limited_evidence_present"))
        for row in inventory_rows
        if row.get("capacity_relevant")
    ):
        limitations.append("limited_regulation_evidence_conditional_not_definitive")
    if demand_info is None:
        limitations.append("housing_demand_dependency_unavailable")
    elif any(
        not str(row.get("comparison_status") or "").startswith(
            "conditional_demand_comparison"
        )
        for row in comparison_rows
    ):
        limitations.append("demand_comparison_contains_unavailable_or_incompatible_rows")
    limitations.append("conditional_capacity_scenarios_not_statutory_assumptions")
    checks = _build_checks(
        municipality,
        planning_info,
        spatial_info,
        demand_info,
        inventory_rows,
        capacity_rows,
        summary_rows,
        condition_rows,
        comparison_rows,
        scenario_version,
        scenarios,
        issues,
        demand_summary_map,
        opportunity_coverage_rows=opportunity_coverage_rows,
        existing_assignment_summary=planning_data.get("existing_assignment_summary"),
    )
    hard_failures = [
        row
        for row in checks
        if row.get("status") == "rejected" and row.get("check") in HARD_FAILURE_CHECKS
    ]
    if hard_failures:
        validation_status = "validation_failed"
        for row in hard_failures:
            limitation = f"hard_validation_failure:{row.get('check')}"
            if limitation not in limitations:
                limitations.append(limitation)
    else:
        validation_status = (
            "complete"
            if all(row.get("status") == "passed" for row in checks)
            and not limitations
            else "complete_with_limitations"
        )
    if validation_status == "validation_failed":
        consumption_contract = {
            "authoritative_statuses": [],
            "rule": "Terminal validation failure: every finding is rejected and unusable.",
        }
    else:
        consumption_contract = {
            "authoritative_statuses": [STATUS_VALIDATED, STATUS_LIMITED],
            "rule": "Consumers must ignore rejected/unavailable findings and values; limited values stay limited and conditional; unavailable capacity or demand is never zero.",
        }
    evidence = _build_evidence(
        municipality,
        validation_status,
        planning_info,
        spatial_info,
        demand_info,
        inventory_rows,
        capacity_rows,
        summary_rows,
        condition_rows,
        comparison_rows,
        scenario_version,
        valid_source_ids,
        consumption_contract=consumption_contract,
        opportunity_coverage_rows=opportunity_coverage_rows,
        existing_assignment_summary=planning_data.get("existing_assignment_summary"),
    )
    evidence_reference_check = _validate_evidence_source_references(
        evidence,
        valid_source_ids,
        code,
        planning_info.get("as_of") or date.today().isoformat(),
    )
    checks.append(evidence_reference_check)
    checks.sort(
        key=lambda row: (
            str(row.get("layer_or_source") or ""),
            str(row.get("check") or ""),
            str(row.get("feature_class") or ""),
            str(row.get("detail") or ""),
        )
    )
    for index, row in enumerate(checks, start=1):
        row["check_id"] = f"SCP-{index:04d}"
    if evidence_reference_check.get("status") == "rejected":
        validation_status = "validation_failed"
        evidence["status"] = "validation_failed"
        hard_failures.append(evidence_reference_check)
        limitation = "hard_validation_failure:evidence_source_reference_integrity"
        if limitation not in limitations:
            limitations.append(limitation)
        consumption_contract = {
            "authoritative_statuses": [],
            "rule": "Terminal validation failure: every finding is rejected and unusable.",
        }
        evidence["consumption_contract"] = consumption_contract
    limitations = sorted(set(limitations))
    inventory_output = [_strip_internal_fields(row) for row in inventory_rows]
    area_output = [
        {
            key: value
            for key, value in row.items()
            if key in CSV_FIELDS["area_capacity.csv"]
        }
        for row in capacity_rows
    ]
    tables = {
        "residential_area_inventory.csv": inventory_output,
        "area_capacity.csv": area_output,
        "capacity_assumptions.csv": assumptions_rows,
        "development_conditions.csv": condition_rows,
        "capacity_summary.csv": summary_rows,
        "opportunity_coverage.csv": opportunity_coverage_rows,
        "capacity_demand_comparison.csv": comparison_rows,
        "planning_summary.csv": summary_rows,
        "capacity_validation.csv": checks,
    }
    # Remove accidental planning_summary alias; only declared outputs are written.
    tables.pop("planning_summary.csv", None)
    if validation_status == "validation_failed":
        tables, evidence = _apply_terminal_failure_gating(
            tables, evidence, hard_failures, scenario_version
        )
        summary_rows = tables["capacity_summary.csv"]
        inventory_output = tables["residential_area_inventory.csv"]
        area_output = tables["area_capacity.csv"]
        condition_rows = tables["development_conditions.csv"]
        comparison_rows = tables["capacity_demand_comparison.csv"]
        checks = tables["capacity_validation.csv"]
        residential_geo_rows = []
        capacity_geo_rows = []
    else:
        residential_geo_rows, capacity_geo_rows = _geospatial_rows(
            inventory_rows, capacity_rows, scenario_version
        )
    # Build analytical identity without execution paths/timestamps.
    dependency_identity = _dependency_identity(spatial_info, planning_info, demand_info)
    parameters_identity = {
        "municipality": {
            key: municipality.get(key)
            for key in ("code", "name", "district", "orp_name")
        },
        "planning_as_of": planning_info.get("as_of"),
        "scenario_version": scenario_version,
        "scenarios": scenarios,
        "settings": {
            "mixed_use_residential_codes": sorted(MIXED_USE_RESIDENTIAL_CODES),
            "constraint_overlay_scope": [
                "legally_binding",
                "potentially_limiting",
            ],
            "functional_use_classification": "descriptive_functional_name_pattern",
            "output_contract_version": OUTPUT_CONTRACT_VERSION,
            "analytical_contract_version": ANALYTICAL_CONTRACT_VERSION,
        },
        "dependencies": dependency_identity,
        "local_inputs": sorted(
            assumption_inputs,
            key=lambda item: (item["role"], item["sha256"] or "", item["suffix"] or ""),
        ),
    }
    identity_inputs = {
        "parameters": parameters_identity,
        "code": _code_hashes(),
        "runtime": _runtime_versions_full(),
        "contract": {
            "analytical_contract_version": ANALYTICAL_CONTRACT_VERSION,
            "capacity_output_contract_version": OUTPUT_CONTRACT_VERSION,
        },
    }
    digest = hashlib.sha256(
        json.dumps(_json_ready(identity_inputs), sort_keys=True).encode("utf-8")
    ).hexdigest()
    destination = out / OUTPUT_DIRECTORY / digest
    checkpoint_path = out / "checkpoint.json"
    execution_dependencies = _execution_dependency_paths(
        resolved_spatial_run,
        planning_info["run_dir"],
        demand_run_path,
    )
    execution = {
        "analytical_fingerprint": digest,
        "executed_at": datetime.now(UTC).isoformat(),
        "invocation": {
            "query": str(query),
            "district": district,
            "runs_root": str(runs_root),
            "out": str(out),
            "spatial_run": str(spatial_run) if spatial_run is not None else None,
            "planning_run": str(planning_run) if planning_run is not None else None,
            "housing_demand_run": (
                str(housing_demand_run) if housing_demand_run is not None else None
            ),
            "assumptions": str(assumptions) if assumptions is not None else None,
            "offline": bool(offline),
        },
        "dependencies": execution_dependencies,
        "assumptions_path": str(Path(assumptions).resolve()) if assumptions else None,
        "status": validation_status,
    }
    if checkpoint_path.exists():
        try:
            checkpoint = _read_json(checkpoint_path)
        except (OSError, ValueError, json.JSONDecodeError):
            checkpoint = {}
        validation_path = destination / "validation.json"
        analytical = checkpoint.get("analytical_files") or {}
        expected_files = ANALYTICAL_OUTPUT_FILES | {EXECUTION_METADATA_FILE}
        actual_files = (
            {path.name for path in destination.iterdir() if path.is_file()}
            if destination.is_dir()
            else set()
        )
        if (
            checkpoint.get("state")
            in {"complete", "complete_with_limitations"}
            and checkpoint.get("validation_status") == checkpoint.get("state")
            and checkpoint.get("fingerprint") == digest
            and set(analytical) == ANALYTICAL_OUTPUT_FILES
            and actual_files == expected_files
            and validation_path.is_file()
            and _read_json(validation_path).get("status") == checkpoint.get("state")
            and all(
                (destination / name).is_file()
                and _sha256(destination / name) == expected
                for name, expected in analytical.items()
            )
        ):
            _write_json(destination / EXECUTION_METADATA_FILE, execution)
            files = {
                path.name: _sha256(path)
                for path in sorted(destination.iterdir())
                if path.is_file()
            }
            checkpoint["files"] = files
            checkpoint["artifact_fingerprint"] = dependencies.artifact_fingerprint(files)
            _write_json(checkpoint_path, checkpoint)
            return checkpoint, True
    if destination.is_dir():
        allowed = ANALYTICAL_OUTPUT_FILES | {EXECUTION_METADATA_FILE}
        for existing in destination.iterdir():
            if existing.is_file() and existing.name not in allowed:
                existing.unlink()
    # Build final analytical JSON payloads.
    checks_summary = Counter(row.get("status") for row in checks)
    validation = {
        "status": validation_status,
        "municipality": municipality,
        "planning_as_of": planning_info.get("as_of"),
        "scenario_version": scenario_version,
        "dependencies": dependency_identity,
        "issues": issues,
        "limitations": limitations,
        "checks_summary": dict(sorted(checks_summary.items())),
        "consumption_contract": consumption_contract,
        "hard_failure_checks": [
            {
                "check_id": row.get("check_id"),
                "check": row.get("check"),
                "detail": row.get("detail"),
            }
            for row in hard_failures
        ],
        "publication_approval": "pending",
        "web_publication": "not_implemented",
    }
    if validation_status != "validation_failed" and regulation_review["assertions"]:
        validation["regulation_review"] = regulation_review
    parameters = {
        "municipality": parameters_identity["municipality"],
        "planning_as_of": planning_info.get("as_of"),
        "scenario_version": scenario_version,
        "scenarios": scenarios,
        "settings": parameters_identity["settings"],
        "dependencies": dependency_identity,
        "local_inputs": parameters_identity["local_inputs"],
        "limitations": limitations,
        "assumptions": evidence.get("assumptions") or [],
        "output_contract_version": OUTPUT_CONTRACT_VERSION,
        "analytical_contract_version": ANALYTICAL_CONTRACT_VERSION,
        "scope_restrictions": _geospatial_contract_payload(municipality)[
            "scope_restrictions"
        ],
    }
    sources_payload = {
        "dependencies": dependency_identity,
        "source_state": source_index,
        "local_inputs": parameters_identity["local_inputs"],
        "retrieval_timestamp_location": "execution.json",
    }
    destination.mkdir(parents=True, exist_ok=True)
    for name, rows in tables.items():
        _write_csv(destination / name, rows, CSV_FIELDS[name])
    _write_json(destination / "validation.json", validation)
    _write_json(destination / "evidence.json", evidence)
    _write_json(destination / "parameters.json", parameters)
    _write_json(destination / "sources.json", sources_payload)
    _write_json(
        destination / "run_identity.json",
        {**identity_inputs, "analytical_fingerprint": digest},
    )
    _write_json(
        destination / "geospatial_contract.json",
        _geospatial_contract_payload(municipality),
    )
    _write_geospatial(destination, "residential_areas", residential_geo_rows)
    _write_geospatial(destination, "capacity_areas", capacity_geo_rows)
    _write_report(
        destination,
        municipality,
        planning_info,
        spatial_info,
        demand_info,
        scenario_version,
        scenarios,
        inventory_output,
        area_output,
        summary_rows,
        condition_rows,
        comparison_rows,
        checks,
        limitations,
        validation_status,
        opportunity_coverage_rows=opportunity_coverage_rows,
        regulation_review=regulation_review if validation_status != "validation_failed" else None,
    )
    _write_json(destination / EXECUTION_METADATA_FILE, execution)
    files = {
        path.name: _sha256(path)
        for path in sorted(destination.iterdir())
        if path.is_file()
    }
    expected = ANALYTICAL_OUTPUT_FILES | {EXECUTION_METADATA_FILE}
    if set(files) != expected:
        raise ValueError(
            "Spatial capacity output inventory mismatch: "
            f"missing={sorted(expected - set(files))}; "
            f"unexpected={sorted(set(files) - expected)}"
        )
    analytical_files = {
        name: files[name] for name in sorted(ANALYTICAL_OUTPUT_FILES)
    }
    checkpoint = {
        "state": validation_status,
        "fingerprint": digest,
        "validation_status": validation_status,
        "analytical_fingerprint": digest,
        "artifact_fingerprint": dependencies.artifact_fingerprint(files),
        "result_directory": f"{OUTPUT_DIRECTORY}/{digest}",
        "analytical_files": analytical_files,
        "execution_metadata_file": EXECUTION_METADATA_FILE,
        "files": files,
    }
    _write_json(checkpoint_path, checkpoint)
    return checkpoint, False
