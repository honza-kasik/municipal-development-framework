# ruff: noqa: E501
"""Autonomous land-use plan and spatial-development constraint analysis (phase 8B).

This workflow consumes a validated phase 8A spatial run and adds official NGÚP
plan document discovery, documented local plan/regulation adapters, official
flood/soil/nature/water/forest constraint layers and intersections with the
validated 8A parcels, buildings and municipal boundary.  It reports gross
areas, occupied footprints, individual constraint intersections and dissolved
combined constraint coverage without double-counting overlapping overlays.

It does not calculate residential capacity, compare housing demand, make
strategic recommendations, compose other domains or publish a website.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import UTC, date, datetime
from importlib.metadata import version
from pathlib import Path

import geopandas as gpd
import pandas as pd
import shapely
from shapely import STRtree
from shapely.geometry import shape

from municipal_framework import run_store
from municipal_framework.cz import spatial_planning_sources as planning_sources
from municipal_framework.dependencies import municipality_matches
from municipal_framework.domain_statuses import DateMatch, LayerCoverage, PlanStatus
from municipal_framework.ingest import checksum
from municipal_framework.regulation_review import (
    load_review_inputs,
    review_input_identity,
    review_planning_assertions,
)
from municipal_framework.spatial import (
    _canonical_geojson,
    _json_ready,
    _plain,
    _runtime_versions,
    _temporal_summary,
    _write_csv,
    _write_json,
)
from municipal_framework.spatial_layers import (
    HECTARE,
    METRIC_CRS,
    SLIVER_M2,
    coordinate_extent,
    validate_layer,
)
from municipal_framework.status_rules import ACCEPTED_RUN_STATES, Check, Coverage, RunState, Value

SUPPORTED_UPSTREAM_SPATIAL_CONTRACTS = {"1.2.0"}
CHECK_STATUS_MAP = {
    Value.VALIDATED: Check.PASSED,
    Value.VALIDATED_WITH_LIMITATIONS: Value.LIMITED,
    Value.REJECTED: Value.REJECTED,
    Value.UNAVAILABLE: Value.UNAVAILABLE,
    Check.PASSED: Check.PASSED,
    Value.LIMITED: Value.LIMITED,
}

OUTPUT_CONTRACT_VERSION = "1.1.0"
ANALYTICAL_CONTRACT_VERSION = "1.1.0"
GEOPARQUET_SCHEMA_VERSION = "1.1.0"
EXECUTION_METADATA_FILE = "execution.json"
SPATIAL_PLANNING_DEFAULT_OUT = Path("runs/spatial-planning")
SPATIAL_PLANNING_DEFAULT_CACHE = Path(".municipal-cache/cz-spatial")
SPATIAL_PLANNING_DEFAULT_RUNS_ROOT = Path("runs")

LEGAL_STATUSES = {
    "legally_binding",
    "advisory",
    "analytical",
    "potentially_limiting",
    "unknown",
}
COVERAGE_COMPLETE_SEMANTICS = {
    "complete_registry",
    "complete_national_agricultural_mapping",
    "complete_cadastral_inventory",
    "local_adapter_verified_complete_layer",
}
PLAN_STATUS_ALIASES = {
    "effective": PlanStatus.EFFECTIVE,
    "valid": PlanStatus.EFFECTIVE,
    "platny": PlanStatus.EFFECTIVE,
    "ucinny": PlanStatus.EFFECTIVE,
    "draft": PlanStatus.DRAFT,
    "proposal": PlanStatus.DRAFT,
    "navrh": PlanStatus.DRAFT,
    "projednavany": PlanStatus.DRAFT,
    "superseded": PlanStatus.SUPERSEDED,
    "replaced": PlanStatus.SUPERSEDED,
    "neplatny": PlanStatus.SUPERSEDED,
    "prekonany": PlanStatus.SUPERSEDED,
    "repealed": PlanStatus.REPEALED,
    "zruseny": PlanStatus.REPEALED,
    "study": PlanStatus.STUDY,
    "studie": PlanStatus.STUDY,
}
AREA_TYPE_ALIASES = {
    "development": "development",
    "rozvoj": "development",
    "rozvojove": "development",
    "zastavitelne": "development",
    "zastavitelna": "development",
    "zastavitelne_plochy": "development",
    "redevelopment": "redevelopment",
    "prestavba": "redevelopment",
    "prestavbove": "redevelopment",
    "prestavbova": "redevelopment",
    "stabilized": "stabilized",
    "stav": "stabilized",
    "stabilizovane": "stabilized",
    "stabilizovana": "stabilized",
    "reserve": "reserve",
    "rezerva": "reserve",
    "uzemni_rezerva": "reserve",
    "other": "other",
}
RESIDENTIAL_ELIGIBILITY_ALIASES = {
    "yes": "yes",
    "true": "yes",
    "1": "yes",
    "ano": "yes",
    "eligible": "yes",
    "no": "no",
    "false": "no",
    "0": "no",
    "ne": "no",
    "conditional": "conditional",
    "podminene": "conditional",
    "podminky": "conditional",
    "unknown": "unknown",
    "": "unknown",
}
LEGAL_STATUS_ALIASES = {
    "legally_binding": "legally_binding",
    "binding": "legally_binding",
    "legal": "legally_binding",
    "zavazne": "legally_binding",
    "advisory": "advisory",
    "doporucujici": "advisory",
    "analytical": "analytical",
    "analyticke": "analytical",
    "potentially_limiting": "potentially_limiting",
    "omezujici": "potentially_limiting",
    "unknown": "unknown",
}

CSV_FIELDS = {
    "plan_documents.csv": [
        "municipality_code",
        "municipality_name",
        "plan_document_id",
        "plan_id",
        "plan_family",
        "plan_name",
        "document_name",
        "document_type",
        "listing_section",
        "is_land_use_plan",
        "is_amendment",
        "amendment_number",
        "issued_or_proposed",
        "plan_status",
        "applicable_as_of",
        "effective_date",
        "valid_from",
        "valid_to",
        "supersedes_plan_id",
        "territorial_coverage_code",
        "territorial_coverage_name",
        "geometry_availability",
        "machine_readable_dataset",
        "regulations_status",
        "source_id",
        "source_reference",
        "source_url",
        "document_url",
        "source_reference_date",
        "temporal_compatibility",
        "status",
        "limitations",
        "source_ids",
        "document_completeness",
        "resolution_status",
        "official_plan_status",
        "official_effective_date",
        "superseded_by",
        "raw_feature_count",
        "accepted_feature_count",
        "local_inventory_status",
        "consolidated_plan_complete",
    ],
    "plan_regulations.csv": [
        "municipality_code",
        "plan_id",
        "plan_name",
        "plan_status",
        "applicable_as_of",
        "area_id",
        "regulation_id",
        "regulation_name",
        "regulation_text",
        "regulation_type",
        "residential_eligible",
        "residential_eligibility_status",
        "residential_eligibility_conditions",
        "regulation_reference",
        "page_reference",
        "source_reference",
        "source_url",
        "effective_date",
        "source_reference_date",
        "status",
        "limitations",
        "valid_to",
        "effective_date_raw",
        "valid_to_raw",
        "regulation_date_status",
        "applicability_status",
    ],
    "development_area_inventory.csv": [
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
        "functional_use_status",
        "residential_eligible",
        "residential_eligibility_status",
        "regulation_count",
        "regulation_status",
        "regulation_ids",
        "regulation_reference",
        "source_id",
        "source_reference",
        "source_url",
        "source_properties_json",
        "geometry_status",
        "geometry_area_validation",
        "gross_area_m2",
        "gross_area_ha",
        "overlap_with_other_effective_plan_areas_m2",
        "parcel_intersection_area_m2",
        "parcel_intersection_coverage_pct",
        "intersecting_parcel_count",
        "forest_parcel_intersection_area_m2",
        "forest_parcel_count",
        "occupied_footprint_area_m2",
        "occupied_footprint_building_count",
        "occupied_footprint_coverage_pct",
        "registered_building_point_count",
        "building_intersection_status",
        "footprint_data_status",
        "parcel_data_status",
        "constraint_layers_required_count",
        "constraint_layers_available_count",
        "constraint_layers_unavailable_count",
        "constraint_layers_partial_count",
        "constraint_layers_verified_absent_count",
        "constraint_layers_with_overlap_count",
        "constraint_coverage_status",
        "constraint_individual_intersection_sum_m2",
        "combined_constraint_area_m2",
        "combined_constraint_area_ha",
        "combined_constraint_coverage_pct",
        "combined_legally_binding_area_m2",
        "combined_legally_binding_coverage_pct",
        "combined_advisory_area_m2",
        "combined_potentially_limiting_area_m2",
        "combined_analytical_area_m2",
        "combined_unknown_area_m2",
        "constraint_overlap_double_count_m2",
        "source_reference_dates",
        "temporal_compatibility",
        "status",
        "limitations",
        "source_geometry_area_m2",
        "boundary_clipped",
        "declared_residential_eligible",
        "declared_residential_eligibility_status",
        "applicable_regulation_count",
        "point_data_status",
        "upstream_parcel_inventory_status",
        "upstream_building_status",
        "combined_legally_binding_coverage_status",
        "combined_advisory_coverage_status",
        "combined_potentially_limiting_coverage_status",
        "combined_analytical_coverage_status",
        "combined_unknown_coverage_status",
    ],
    "plan_parcel_intersections.csv": [
        "municipality_code",
        "plan_id",
        "area_id",
        "area_name",
        "parcel_id",
        "cadastral_code",
        "category_code",
        "category_name",
        "category_status",
        "parcel_declared_area_m2",
        "parcel_geometry_area_m2",
        "intersection_area_m2",
        "share_of_area_pct",
        "share_of_parcel_pct",
        "parcel_inventory_status",
        "source_reference_date",
        "source_reference_dates",
        "temporal_compatibility",
        "status",
    ],
    "plan_building_intersections.csv": [
        "municipality_code",
        "plan_id",
        "area_id",
        "area_name",
        "building_id",
        "building_part_code",
        "residential_type",
        "building_use",
        "building_point_inside",
        "footprint_intersection_area_m2",
        "registered_footprint_area_m2",
        "occupancy_status",
        "source_reference_date",
        "source_reference_dates",
        "temporal_compatibility",
        "status",
        "point_data_status",
        "footprint_data_status",
    ],
    "constraint_intersections.csv": [
        "municipality_code",
        "plan_id",
        "area_id",
        "area_name",
        "analysis_included",
        "constraint_source_id",
        "constraint_layer_id",
        "constraint_family",
        "constraint_layer_name",
        "legal_status",
        "legal_basis",
        "coverage_semantics",
        "constraint_coverage_status",
        "constraint_source_status",
        "constraint_accepted_feature_count",
        "intersection_area_m2",
        "intersection_area_ha",
        "area_pct",
        "constraint_covered_area_m2",
        "intersecting_feature_count",
        "source_reference_date",
        "source_reference_dates",
        "temporal_compatibility",
        "comparison_status",
        "status",
        "limitations",
        "constraint_descriptor_id",
        "designation_status",
        "construction_effect",
    ],
    "constraint_coverage.csv": [
        "municipality_code",
        "constraint_source_id",
        "constraint_layer_id",
        "constraint_family",
        "constraint_layer_name",
        "provider",
        "legal_status",
        "legal_basis",
        "coverage_semantics",
        "coverage_scope",
        "coverage_status",
        "source_status",
        "source_id",
        "source_reference",
        "source_reference_date",
        "reference_date_status",
        "crs",
        "raw_feature_count",
        "accepted_feature_count",
        "excluded_feature_count",
        "duplicate_quarantined_count",
        "date_filtered_count",
        "repaired_geometry_count",
        "municipality_feature_count",
        "municipality_covered_area_m2",
        "absence_semantics",
        "failure_class",
        "license",
        "limitations",
        "constraint_descriptor_id",
        "designation_status",
        "construction_effect",
        "inventory_complete",
        "spatial_coverage_complete",
        "spatial_coverage_status",
        "temporal_basis",
        "source_date_known",
        "classification_status",
        "classification_effective_from",
        "absence_authoritative",
        "numeric_known",
    ],
    "source_coverage.csv": [
        "municipality_code",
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
        "license_url",
        "limitations",
        "failure_class",
        "coverage_note",
        "legal_status",
        "coverage_status",
        "local_path_in_execution_only",
        "designation_status",
        "construction_effect",
    ],
    "planning_summary.csv": [
        "municipality_code",
        "municipality_name",
        "as_of_date",
        "upstream_spatial_analytical_fingerprint",
        "plan_document_count",
        "effective_plan_document_count",
        "draft_plan_document_count",
        "superseded_plan_document_count",
        "local_plan_feature_count",
        "accepted_local_plan_feature_count",
        "effective_plan_area_count",
        "draft_plan_area_count",
        "superseded_plan_area_count",
        "excluded_plan_area_count",
        "effective_plan_gross_area_sum_m2",
        "effective_plan_dissolved_area_m2",
        "effective_plan_overlap_area_m2",
        "effective_plan_parcel_intersection_area_m2",
        "effective_plan_occupied_footprint_area_m2",
        "effective_plan_occupied_footprint_building_count",
        "effective_plan_combined_constraint_area_m2",
        "effective_plan_combined_legally_binding_area_m2",
        "effective_plan_individual_constraint_sum_m2",
        "effective_plan_constraint_overlap_double_count_m2",
        "constraint_layer_count",
        "constraint_available_layer_count",
        "constraint_unavailable_layer_count",
        "constraint_partial_layer_count",
        "constraint_verified_absent_layer_count",
        "constraint_overlap_layer_count",
        "parcel_data_status",
        "building_data_status",
        "regulations_status",
        "status",
        "limitations",
        "local_plan_inventory_status",
        "upstream_parcel_inventory_status",
        "upstream_building_data_status",
    ],
    "planning_validation.csv": [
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
    "development_areas": {
        "crs": "EPSG:5514",
        "web_crs": "EPSG:4326",
        "geometry_types": ["Polygon", "MultiPolygon"],
        "key": "plan_area_uid",
        "properties": [
            "plan_area_uid",
            "municipality_code",
            "plan_id",
            "plan_document_id",
            "plan_name",
            "plan_status",
            "applicable_as_of",
            "analysis_included",
            "effective_date",
            "area_id",
            "area_name",
            "area_type",
            "functional_use",
            "residential_eligible",
            "regulation_status",
            "gross_area_m2",
            "source_geometry_area_m2",
            "boundary_clipped",
            "source_id",
            "source_reference_date",
            "temporal_compatibility",
            "source_properties_json",
            "status",
        ],
    },
    "constraint_layers": {
        "crs": "EPSG:5514",
        "web_crs": "EPSG:4326",
        "geometry_types": ["Polygon", "MultiPolygon"],
        "key": "constraint_feature_uid",
        "properties": [
            "constraint_feature_uid",
            "constraint_descriptor_id",
            "municipality_code",
            "constraint_source_id",
            "constraint_layer_id",
            "constraint_family",
            "constraint_layer_name",
            "legal_status",
            "designation_status",
            "construction_effect",
            "legal_basis",
            "coverage_semantics",
            "source_id",
            "source_reference_date",
            "source_date_status",
            "source_feature_id",
            "source_properties_json",
            "source_feature_area_m2",
            "clipped_area_m2",
            "boundary_clipped",
            "status",
            "limitations",
        ],
    },
    "combined_constraints": {
        "crs": "EPSG:5514",
        "web_crs": "EPSG:4326",
        "geometry_types": ["Polygon", "MultiPolygon"],
        "key": "combined_constraint_uid",
        "properties": [
            "combined_constraint_uid",
            "municipality_code",
            "legal_status",
            "covered_area_m2",
            "covered_area_ha",
            "constraint_layer_count",
            "source_ids",
            "coverage_status",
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


def _parse_date(value):
    if value is None:
        return None
    try:
        if bool(pd.isna(value)) and not isinstance(value, (list, tuple, dict)):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, (pd.Timestamp, datetime)):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    if not text:
        return None
    match = re.fullmatch(r"(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})", text)
    if match:
        day, month, year = map(int, match.groups())
        try:
            return date(year, month, day).isoformat()
        except ValueError:
            return None
    try:
        return date.fromisoformat(text[:10]).isoformat()
    except ValueError:
        return None


def _prop(props, *names):
    lower = {str(key).casefold(): value for key, value in props.items()}
    for name in names:
        value = lower.get(str(name).casefold())
        if value is None:
            continue
        try:
            if bool(pd.isna(value)) and not isinstance(value, (list, tuple, dict)):
                continue
        except (TypeError, ValueError):
            pass
        if isinstance(value, str) and not value.strip():
            continue
        return value
    return None


def _json_props(props):
    return json.dumps(
        _plain({str(key): value for key, value in props.items()}),
        ensure_ascii=False,
        sort_keys=True,
        default=str,
    )


def _issue(municipality_code, issues, check, *, layer, source_id, status, detail,
           affected_count=None, **extra):
    issues.append(
        {
            "municipality_code": municipality_code,
            "check": check,
            "layer": layer,
            "source_id": source_id,
            "feature_class": extra.pop("feature_class", None),
            "status": status,
            "detail": detail,
            "affected_count": affected_count,
            **extra,
        }
    )


def _adapt_layer_issues(municipality_code, issues, layer_issues, source_id):
    for item in layer_issues:
        issues.append(
            {
                "municipality_code": municipality_code,
                "check": item.get("check"),
                "layer": item.get("layer") or source_id,
                "source_id": source_id,
                "feature_class": None,
                "status": item.get("status", Value.VALIDATED_WITH_LIMITATIONS),
                "detail": item.get("detail"),
                "affected_count": item.get("affected_count"),
                **{
                    key: value
                    for key, value in item.items()
                    if key
                    not in {
                        "check",
                        "layer",
                        "status",
                        "detail",
                        "affected_count",
                    }
                },
            }
        )


def _local_source_id(prefix, digest):
    return f"{prefix}_{digest[:12]}"


def _read_vector_layers(path, label):
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"{label}: local adapter file not found: {path}")
    digest = checksum(path)
    suffix = path.suffix.casefold()
    layers = []
    try:
        if suffix == ".gpkg":
            from pyogrio import list_layers

            listed = list_layers(path)
            if not len(listed):
                raise ValueError(f"{label}: GeoPackage contains no vector layer")
            for row in listed:
                layer_name = str(row[0])
                frame = gpd.read_file(path, layer=layer_name)
                layers.append((layer_name, frame))
        elif suffix in {".geojson", ".json", ".shp"}:
            frame = gpd.read_file(path)
            layers.append((path.stem, frame))
        else:
            raise ValueError(
                f"{label}: unsupported local adapter format {suffix!r}; use GeoJSON or GeoPackage"
            )
    except ValueError:
        raise
    except Exception as error:
        raise ValueError(
            f"{label}: cannot read local vector adapter ({error.__class__.__name__})"
        ) from error
    return layers, digest, suffix


def _validate_local_geometry(frame, name, key, issues, municipality_code, source_id):
    if frame.crs is None:
        raise ValueError(f"{name}: local layer has no CRS")
    work = frame.copy()
    if not work.crs.equals(METRIC_CRS):
        work = work.to_crs(METRIC_CRS)
    work = work.reset_index(drop=True)
    if "geometry" not in work:
        raise ValueError(f"{name}: local layer has no geometry column")
    layer_issues = []
    if work.empty:
        empty = gpd.GeoDataFrame(
            {column: pd.Series(dtype=object) for column in work.columns if column != "geometry"},
            geometry=gpd.GeoSeries([], crs=METRIC_CRS),
            crs=METRIC_CRS,
        )
        if key not in empty:
            empty[key] = pd.Series(dtype=object)
        return empty, layer_issues
    coordinate_extent(work, name)
    validated = validate_layer(
        work,
        name,
        METRIC_CRS,
        {"Polygon", "MultiPolygon"},
        key,
        allow_empty=True,
        repair=True,
        quarantine=True,
        issues=layer_issues,
    )
    if not validated.empty:
        coordinate_extent(validated, name)
    _adapt_layer_issues(municipality_code, issues, layer_issues, source_id)
    return validated, layer_issues


def _resolve_run_dir(path):
    candidate = Path(path)
    if candidate.is_file() and candidate.name == "checkpoint.json":
        return candidate.parent
    for current in [candidate, *candidate.parents]:
        if (current / "checkpoint.json").is_file():
            return current
        if current == current.parent or len(current.parts) < 2:
            break
    raise ValueError(f"No spatial checkpoint.json found under {path}")


def _read_csv_rows(path):
    with Path(path).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def _validate_spatial_run(run_dir, *, query=None, district=None, require_identity=True):
    run_dir = Path(run_dir)
    checkpoint_path = run_dir / "checkpoint.json"
    if not checkpoint_path.is_file():
        raise ValueError(f"Validated phase 8A spatial checkpoint missing: {checkpoint_path}")
    checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
    state = checkpoint.get("state")
    if state not in ACCEPTED_RUN_STATES:
        raise ValueError(f"Phase 8A spatial run state is not accepted: {state!r}")
    if checkpoint.get("validation_status") not in (None, state):
        raise ValueError("Phase 8A spatial checkpoint validation status mismatch")
    relative = checkpoint.get("result_directory")
    if not relative:
        raise ValueError("Phase 8A checkpoint lacks result_directory")
    destination = (run_dir / relative).resolve()
    try:
        destination.relative_to(run_dir.resolve())
    except ValueError as error:
        raise ValueError("Phase 8A result directory escapes run workspace") from error
    if not destination.is_dir():
        raise ValueError(f"Phase 8A result directory missing: {destination}")
    analytical = checkpoint.get("analytical_files") or {}
    if not isinstance(analytical, dict) or not analytical:
        raise ValueError("Phase 8A checkpoint lacks analytical file inventory")
    required = {
        "municipality_boundary.parquet",
        "parcels.parquet",
        "building_points.parquet",
        "building_footprints.parquet",
        "territorial_structure.csv",
        "parcel_statistics.csv",
        "land_categories.csv",
        "registered_building_statistics.csv",
        "validation.json",
        "parameters.json",
        "sources.json",
        "run_identity.json",
        "geospatial_contract.json",
    }
    missing = required - set(analytical)
    if missing:
        raise ValueError(f"Phase 8A analytical inventory lacks files: {sorted(missing)}")
    actual_files = run_store.result_file_names(destination)
    expected_files = set(analytical) | {checkpoint.get("execution_metadata_file") or EXECUTION_METADATA_FILE}
    if actual_files != expected_files:
        raise ValueError(
            "Phase 8A result file inventory mismatch: "
            f"missing={sorted(expected_files - actual_files)}; "
            f"unexpected={sorted(actual_files - expected_files)}"
        )
    for name, digest in sorted(analytical.items()):
        path = destination / name
        if not path.is_file() or checksum(path) != digest:
            raise ValueError(f"Phase 8A analytical file hash mismatch: {name}")
    files = checkpoint.get("files") or {}
    if files and actual_files <= set(files):
        for name, digest in sorted(files.items()):
            path = destination / name
            if path.is_file() and checksum(path) != digest:
                raise ValueError(f"Phase 8A file hash mismatch: {name}")
    if checkpoint.get("artifact_fingerprint") and files:
        if run_store.artifact_fingerprint(files) != checkpoint["artifact_fingerprint"]:
            raise ValueError("Phase 8A artifact fingerprint mismatch")
    validation = json.loads((destination / "validation.json").read_text(encoding="utf-8"))
    if validation.get("status") != state:
        raise ValueError("Phase 8A validation.json status differs from checkpoint")
    parameters = json.loads((destination / "parameters.json").read_text(encoding="utf-8"))
    municipality = parameters.get("municipality") or {}
    code = str(municipality.get("code") or "")
    name = municipality.get("name")
    if not re.fullmatch(r"\d{6}", code) or not name:
        raise ValueError("Phase 8A parameters lack municipality identity")
    if query is not None and not municipality_matches(municipality, query, district):
        raise ValueError(
            f"Phase 8A run municipality {municipality.get('name')!r} ({code}) "
            f"does not match requested query {query!r} / district {district!r}"
        )
    identity = json.loads((destination / "run_identity.json").read_text(encoding="utf-8"))
    fingerprint = checkpoint.get("analytical_fingerprint") or checkpoint.get("fingerprint")
    contract = json.loads(
        (destination / "geospatial_contract.json").read_text(encoding="utf-8")
    )
    contract_version = str(contract.get("contract_version") or "")
    if contract_version not in SUPPORTED_UPSTREAM_SPATIAL_CONTRACTS:
        raise ValueError(
            f"Unsupported phase 8A spatial output contract {contract_version!r}; "
            f"supported: {sorted(SUPPORTED_UPSTREAM_SPATIAL_CONTRACTS)}"
        )
    identity_contract = identity.get("contract") or {}
    identity_spatial = str(identity_contract.get("spatial_output_contract_version") or "")
    if identity_spatial not in SUPPORTED_UPSTREAM_SPATIAL_CONTRACTS:
        raise ValueError(
            f"Unsupported phase 8A spatial identity contract {identity_spatial!r}; "
            f"supported: {sorted(SUPPORTED_UPSTREAM_SPATIAL_CONTRACTS)}"
        )
    if require_identity:
        if not fingerprint or identity.get("analytical_fingerprint") != fingerprint:
            raise ValueError("Phase 8A analytical fingerprint mismatch")
        identity_municipality = (
            (identity.get("parameters") or {}).get("municipality")
            if isinstance(identity.get("parameters"), dict)
            else None
        ) or identity.get("municipality") or {}
        if str(identity_municipality.get("code")) != code:
            raise ValueError("Phase 8A identity municipality mismatch")
    return {
        "run_dir": run_dir,
        "destination": destination,
        "checkpoint": checkpoint,
        "validation": validation,
        "parameters": parameters,
        "municipality": municipality,
        "analytical_fingerprint": fingerprint,
        "analytical_files": analytical,
        "geospatial_contract": contract,
        "sources": json.loads((destination / "sources.json").read_text(encoding="utf-8")),
    }


def _discover_spatial_run(runs_root, query, district):
    runs_root = Path(runs_root)
    candidates = []
    if runs_root.is_dir():
        for checkpoint_path in sorted(runs_root.rglob("checkpoint.json")):
            if ".municipal-cache" in checkpoint_path.parts:
                continue
            try:
                checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
                analytical = checkpoint.get("analytical_files") or {}
                if "municipality_boundary.parquet" not in analytical:
                    continue
                info = _validate_spatial_run(
                    checkpoint_path.parent,
                    query=query,
                    district=district,
                )
                candidates.append(info)
            except (OSError, ValueError, KeyError, json.JSONDecodeError):
                continue
    if len(candidates) > 1:
        raise ValueError(
            "Multiple validated phase 8A spatial runs match; pass --spatial-run explicitly"
        )
    return candidates[0] if candidates else None


def _load_spatial_dependencies(
    query,
    *,
    district,
    spatial_run,
    runs_root,
    cache,
    offline,
    refresh,
):
    if spatial_run is not None:
        info = _validate_spatial_run(
            _resolve_run_dir(spatial_run), query=query, district=district
        )
    else:
        info = _discover_spatial_run(runs_root, query, district)
        if info is None:
            if offline:
                raise ValueError(
                    "No validated phase 8A spatial run found; pass --spatial-run "
                    "or acquire the spatial run online first"
                )
            from municipal_framework import spatial as spatial_module

            spatial_out = Path(runs_root) / "spatial"
            spatial_module.run(
                query,
                district=district,
                out=spatial_out,
                cache=cache,
                offline=False,
                refresh=refresh,
            )
            info = _validate_spatial_run(
                spatial_out, query=query, district=district
            )
    destination = info["destination"]
    boundary = gpd.read_parquet(destination / "municipality_boundary.parquet")
    if boundary.empty or "geometry" not in boundary:
        raise ValueError("Phase 8A municipality boundary layer is empty")
    validate_layer(
        boundary,
        "phase8a municipality_boundary",
        METRIC_CRS,
        {"Polygon", "MultiPolygon"},
    )
    coordinate_extent(boundary, "phase8a municipality_boundary")
    parcels = gpd.read_parquet(destination / "parcels.parquet")
    building_points = gpd.read_parquet(destination / "building_points.parquet")
    building_footprints = gpd.read_parquet(destination / "building_footprints.parquet")
    for name, frame, geom_types in (
        ("phase8a parcels", parcels, {"Polygon", "MultiPolygon"}),
        ("phase8a building_points", building_points, {"Point", "MultiPoint"}),
        (
            "phase8a building_footprints",
            building_footprints,
            {"Polygon", "MultiPolygon"},
        ),
    ):
        if frame.crs is None or not frame.crs.equals(METRIC_CRS):
            raise ValueError(f"{name}: unexpected CRS {frame.crs}")
        if not frame.empty:
            validate_layer(frame, name, METRIC_CRS, geom_types)
            coordinate_extent(frame, name)
    parcel_stats = _read_csv_rows(destination / "parcel_statistics.csv")
    municipality_parcel_row = next(
        (
            row
            for row in parcel_stats
            if row.get("geography_level") == "municipality"
        ),
        {},
    )
    inventory_status = municipality_parcel_row.get("inventory_status")
    if not inventory_status:
        status_raw = municipality_parcel_row.get("status")
        inventory_status = (
            Coverage.COMPLETE
            if status_raw == Value.VALIDATED
            else Coverage.PARTIAL
            if status_raw == Value.VALIDATED_WITH_LIMITATIONS
            else Coverage.UNAVAILABLE
        )
    if parcels.empty and inventory_status == Coverage.COMPLETE:
        inventory_status = "verified_empty_incomplete_status_check"
    if parcels.empty:
        parcel_data_status = Coverage.UNAVAILABLE
    elif inventory_status == Coverage.COMPLETE:
        parcel_data_status = Coverage.COMPLETE
    else:
        parcel_data_status = Coverage.PARTIAL
    land_categories = _read_csv_rows(destination / "land_categories.csv")
    land_municipality = [
        row
        for row in land_categories
        if row.get("geography_level") == "municipality"
    ]
    if not land_municipality:
        land_category_data_status = Coverage.UNAVAILABLE
    else:
        incomplete_rows = 0
        for row in land_municipality:
            category_status = row.get("category_status")
            if category_status not in {Value.OBSERVED, "observed_absent", ""}:
                incomplete_rows += 1
                continue
            if category_status == "":
                incomplete_rows += 1
                continue
            if row.get("registered_area_missing_count") not in {"", "0", "0.0"}:
                incomplete_rows += 1
            if row.get("registered_denominator_status") not in {"", Coverage.COMPLETE}:
                incomplete_rows += 1
            if row.get("geometry_denominator_status") not in {"", Coverage.COMPLETE}:
                incomplete_rows += 1
            if row.get("inventory_status") not in {"", Coverage.COMPLETE}:
                incomplete_rows += 1
        land_category_data_status = (
            Coverage.COMPLETE if incomplete_rows == 0 else Coverage.PARTIAL
        )
    if (
        parcel_data_status == Coverage.COMPLETE
        and (
            municipality_parcel_row.get("raw_attribute_record_count")
            not in {"", None}
            and municipality_parcel_row.get("accepted_attribute_record_count")
            not in {"", None}
            and str(municipality_parcel_row.get("raw_attribute_record_count"))
            != str(municipality_parcel_row.get("accepted_attribute_record_count"))
        )
    ):
        parcel_data_status = Coverage.PARTIAL
    if land_category_data_status == Coverage.PARTIAL and parcel_data_status == Coverage.COMPLETE:
        parcel_attribute_classification_status = Coverage.PARTIAL
    elif parcel_data_status == Coverage.UNAVAILABLE:
        parcel_attribute_classification_status = Coverage.UNAVAILABLE
    else:
        parcel_attribute_classification_status = Coverage.COMPLETE
    building_stats = _read_csv_rows(
        destination / "registered_building_statistics.csv"
    )
    building_row = next(
        (
            row
            for row in building_stats
            if row.get("geography_level") == "municipality"
            and row.get("residential_type") == "all"
        ),
        {},
    )
    vfr_available = False
    for entry in (info["sources"].get("verified_objects") or {}).values():
        if entry.get("family") == "building_register" and entry.get("status") == Coverage.AVAILABLE:
            vfr_available = True
    if not vfr_available and not building_points.empty:
        vfr_available = True
    try:
        total_buildings = int(building_row.get("building_count") or 0)
        missing_footprints = int(
            building_row.get("mapped_footprint_missing_count") or 0
        )
        mapped_footprints = int(building_row.get("mapped_footprint_count") or 0)
    except (TypeError, ValueError):
        total_buildings = missing_footprints = mapped_footprints = 0
    if not vfr_available:
        point_data_status = Coverage.UNAVAILABLE
        footprint_data_status = Coverage.UNAVAILABLE
        building_data_status = Coverage.UNAVAILABLE
    else:
        if total_buildings == 0 and building_points.empty:
            point_data_status = Coverage.COMPLETE
        elif building_points.empty:
            point_data_status = Coverage.UNAVAILABLE
        else:
            point_data_status = Coverage.AVAILABLE
        if total_buildings == 0 and building_footprints.empty:
            footprint_data_status = Coverage.COMPLETE
        elif mapped_footprints == 0 and missing_footprints > 0:
            footprint_data_status = Coverage.UNAVAILABLE
        elif missing_footprints > 0:
            footprint_data_status = Coverage.PARTIAL
        elif building_footprints.empty and total_buildings > 0:
            footprint_data_status = Coverage.UNAVAILABLE
        else:
            footprint_data_status = Coverage.COMPLETE
        statuses_for_building = {point_data_status, footprint_data_status}
        if all(value in {Coverage.COMPLETE, Coverage.AVAILABLE} for value in statuses_for_building):
            building_data_status = Coverage.COMPLETE
        elif all(value == Coverage.UNAVAILABLE for value in statuses_for_building):
            building_data_status = Coverage.UNAVAILABLE
        else:
            building_data_status = Coverage.PARTIAL
    territory_rows = _read_csv_rows(destination / "territorial_structure.csv")
    territory = next(
        (
            row
            for row in territory_rows
            if row.get("geography_level") == "municipality"
        ),
        territory_rows[0] if territory_rows else {},
    )
    info.update(
        {
            "boundary": boundary,
            "boundary_union": boundary.geometry.union_all(),
            "parcels": parcels,
            "building_points": building_points,
            "building_footprints": building_footprints,
            "parcel_data_status": parcel_data_status,
            "parcel_inventory_status": inventory_status,
            "parcel_attribute_classification_status": parcel_attribute_classification_status,
            "land_category_data_status": land_category_data_status,
            "building_data_status": building_data_status,
            "point_data_status": point_data_status,
            "footprint_data_status": footprint_data_status,
            "building_quarantine_flags": {
                "mapped_footprint_missing_count": missing_footprints,
                "mapped_footprint_count": mapped_footprints,
                "building_count": total_buildings,
            },
            "upstream_issues_count": len(info["validation"].get("issues") or []),
            "upstream_limitations": list(info["validation"].get("limitations") or []),
            "parcel_row": municipality_parcel_row,
            "building_row": building_row,
            "territory_row": territory,
            "sources": info.get("sources") or {},
        }
    )
    return info


def _normalise_plan_status(value):
    return PLAN_STATUS_ALIASES.get(_normalise_text(value), None)


def _normalise_area_type(value):
    if value is None or str(value).strip() == "":
        return "unknown"
    key = _normalise_text(value)
    return AREA_TYPE_ALIASES.get(key, "unknown")


def _normalise_eligibility(value):
    if value is None or str(value).strip() == "":
        return "unknown", "missing"
    text = str(value).strip()
    mapped = RESIDENTIAL_ELIGIBILITY_ALIASES.get(_normalise_text(text))
    if mapped is None:
        return "unknown", "unrecognised_preserved"
    if mapped == "unknown":
        return "unknown", "explicit_unknown"
    return mapped, "explicit"


def _normalise_legal_status(value):
    if value is None or str(value).strip() == "":
        return "unknown", "missing"
    mapped = LEGAL_STATUS_ALIASES.get(_normalise_text(value))
    if mapped is None:
        return "unknown", "unrecognised"
    return mapped, "explicit"


def _extract_local_plan_features(
    frame, source_id, sha, issues, municipality_code, as_of, *, source_layer=None
):
    rows = []
    for index, row in frame.iterrows():
        props = {
            key: value
            for key, value in row.items()
            if key != "geometry" and key != frame.geometry.name
        }
        plan_id = _prop(props, "plan_id", "document_id", "plan_identifier")
        plan_name = _prop(props, "plan_name", "document_name", "nazev_planu")
        if not plan_id:
            if plan_name:
                plan_id = f"local_plan:{_normalise_text(plan_name)}"
            else:
                plan_id = f"local_plan:{source_id}"
            _issue(
                municipality_code,
                issues,
                "identifier_missing_generated",
                layer="local_plan_adapter",
                source_id=source_id,
                status=Value.VALIDATED_WITH_LIMITATIONS,
                detail="Local plan feature lacked plan_id; deterministic identifier generated",
                affected_count=1,
            )
        if not plan_name:
            plan_name = str(plan_id)
        raw_status = _prop(props, "plan_status", "status", "stav")
        plan_status_raw = raw_status
        plan_status = _normalise_plan_status(raw_status)
        if plan_status is None:
            plan_status = "unknown"
            _issue(
                municipality_code,
                issues,
                "plan_status_unknown",
                layer="local_plan_adapter",
                source_id=source_id,
                status=Value.VALIDATED_WITH_LIMITATIONS,
                detail=f"Unrecognised or missing plan_status {raw_status!r}",
                affected_count=1,
            )
        effective_date = _parse_date(
            _prop(props, "effective_date", "effective_from", "nabyti_ucinnosti")
        )
        valid_to = _parse_date(_prop(props, "valid_to", "valid_until", "platnost_do"))
        amendment = _prop(props, "amendment", "amendment_number", "zmena")
        is_amendment = bool(
            _prop(props, "is_amendment") in {True, "true", "True", 1, "1"}
            or (amendment is not None and str(amendment).strip() != "")
        )
        area_id = _prop(props, "area_id", "area_identifier", "identifikator", "id")
        original_area_id = area_id
        if not area_id:
            area_id = f"area_{index + 1}"
            _issue(
                municipality_code,
                issues,
                "area_identifier_missing_generated",
                layer="local_plan_adapter",
                source_id=source_id,
                status=Value.VALIDATED_WITH_LIMITATIONS,
                detail="Local plan feature lacked area_id; deterministic row identifier generated",
                affected_count=1,
            )
        area_id = str(area_id)
        area_type_raw = _prop(props, "area_type", "change_type", "type", "typ")
        area_type = _normalise_area_type(area_type_raw)
        functional_use = _prop(
            props, "functional_use", "land_use", "functional_use_code", "funkcni_vyuziti"
        )
        functional_code = _prop(props, "functional_use_code", "land_use_code")
        functional_status = (
            Value.OBSERVED
            if functional_use not in (None, "")
            else "missing_functional_use"
        )
        eligibility_raw = _prop(
            props, "residential_eligible", "residential_eligibility", "bydleni"
        )
        eligibility, eligibility_status = _normalise_eligibility(eligibility_raw)
        source_url = _prop(props, "source_url", "plan_source_url", "url")
        source_reference = _prop(props, "source_reference", "source_ref", "reference")
        territorial_code = _prop(
            props, "territorial_coverage_code", "territorial_coverage", "cadastral_codes"
        )
        territorial_name = _prop(props, "territorial_coverage_name", "territorial_name")
        document_id = _prop(props, "plan_document_id", "ngup_document_id", "document_id")
        if plan_status == PlanStatus.EFFECTIVE:
            if effective_date is None:
                applicability_status = "effective_date_unknown"
            elif effective_date > as_of.isoformat():
                applicability_status = PlanStatus.NOT_YET_EFFECTIVE
            elif valid_to is not None and valid_to < as_of.isoformat():
                applicability_status = "expired_validity"
            else:
                applicability_status = PlanStatus.EFFECTIVE
        elif plan_status in {PlanStatus.DRAFT, PlanStatus.SUPERSEDED, PlanStatus.REPEALED, PlanStatus.STUDY}:
            applicability_status = plan_status
        else:
            applicability_status = "status_unknown"
        analysis_included = applicability_status == PlanStatus.EFFECTIVE
        if plan_status == PlanStatus.EFFECTIVE and not analysis_included and applicability_status == "effective_date_unknown":
            _issue(
                municipality_code,
                issues,
                "plan_effective_date_missing",
                layer="local_plan_adapter",
                source_id=source_id,
                status=Value.VALIDATED_WITH_LIMITATIONS,
                detail="Effective local plan feature lacks a verifiable effective_date",
                affected_count=1,
                plan_id=str(plan_id),
                area_id=area_id,
            )
        if area_type == "unknown":
            _issue(
                municipality_code,
                issues,
                "plan_area_type_unknown",
                layer="local_plan_adapter",
                source_id=source_id,
                status=Value.VALIDATED_WITH_LIMITATIONS,
                detail=f"Unrecognised or missing area_type {area_type_raw!r}; preserved original value",
                affected_count=1,
                plan_id=str(plan_id),
                area_id=area_id,
            )
        regulation_id = _prop(props, "regulation_id")
        regulation_text = _prop(props, "regulation_text", "regulation")
        regulation_reference = _prop(
            props, "regulation_reference", "regulation_ref", "page_reference"
        )
        regulation_page = _prop(props, "page_reference", "page")
        regulation_name = _prop(props, "regulation_name")
        regulation_type = _prop(props, "regulation_type")
        conditions = _prop(
            props, "residential_eligibility_conditions", "residential_conditions"
        )
        plan_feature_key = f"{plan_id}::{area_id}"
        rows.append(
            {
                "plan_feature_key": plan_feature_key,
                "plan_id": str(plan_id),
                "plan_name": str(plan_name),
                "local_document_key": str(document_id) if document_id else str(plan_id),
                "source_layer_name": str(source_layer or ""),
                "municipality_code_local": str(
                    _prop(props, "municipality_code", "obec_kod") or ""
                ),
                "plan_status_raw": plan_status_raw,
                "plan_status": plan_status,
                "claimed_plan_status": plan_status,
                "applicability_status": applicability_status,
                "analysis_included": bool(analysis_included),
                "effective_date": effective_date,
                "valid_to": valid_to,
                "supersedes_plan_id": _prop(props, "supersedes_plan_id"),
                "amendment_number": str(amendment) if amendment is not None else "",
                "is_amendment": is_amendment,
                "plan_document_id": str(document_id) if document_id else "",
                "area_id": area_id,
                "area_original_id": str(original_area_id) if original_area_id else "",
                "area_name": _prop(props, "area_name", "name", "nazev") or "",
                "area_type": area_type,
                "area_type_original": str(area_type_raw) if area_type_raw is not None else "",
                "functional_use": str(functional_use) if functional_use is not None else None,
                "functional_use_code": str(functional_code) if functional_code is not None else None,
                "functional_use_status": functional_status,
                "residential_eligible": eligibility,
                "residential_eligibility_status": eligibility_status,
                "residential_eligibility_conditions": str(conditions) if conditions else "",
                "regulation_id": str(regulation_id) if regulation_id else "",
                "regulation_name": str(regulation_name) if regulation_name else "",
                "regulation_text": str(regulation_text) if regulation_text else "",
                "regulation_type": str(regulation_type) if regulation_type else "",
                "regulation_reference": str(regulation_reference) if regulation_reference else "",
                "page_reference": str(regulation_page) if regulation_page else "",
                "source_url": str(source_url) if source_url else "",
                "source_reference": str(source_reference) if source_reference else f"local-adapter:sha256:{sha}",
                "territorial_coverage_code": str(territorial_code)
                if territorial_code
                else str(municipality_code),
                "territorial_coverage_name": str(territorial_name)
                if territorial_name
                else "",
                "source_properties_json": _json_props(props),
                "geometry": row.geometry,
            }
        )
    return gpd.GeoDataFrame(rows, geometry="geometry", crs=METRIC_CRS)


def applicable(plan_status, effective_date, valid_to, as_of):
    return bool(
        plan_status == PlanStatus.EFFECTIVE
        and effective_date is not None
        and effective_date <= as_of.isoformat()
        and (valid_to is None or valid_to >= as_of.isoformat())
    )


def _process_local_plan_data(
    path,
    issues,
    municipality_code,
    municipality_name,
    as_of,
    boundary_union=None,
):
    layers, digest, suffix = _read_vector_layers(path, "local plan adapter")
    source_id = _local_source_id("local_plan", digest)
    raw_frames = []
    raw_count = 0
    for layer_name, frame in layers:
        if frame.empty:
            continue
        normalized = _extract_local_plan_features(
            frame,
            source_id,
            digest,
            issues,
            municipality_code,
            as_of,
            source_layer=layer_name,
        )
        raw_count += len(normalized)
        raw_frames.append(normalized)
    if raw_frames:
        raw_combined = gpd.GeoDataFrame(
            pd.concat(raw_frames, ignore_index=True), geometry="geometry", crs=METRIC_CRS
        )
        validated, _ = _validate_local_geometry(
            raw_combined,
            f"{source_id}:combined_local_plan_inventory",
            "plan_feature_key",
            issues,
            municipality_code,
            source_id,
        )
    else:
        raw_combined = gpd.GeoDataFrame(
            columns=["plan_feature_key", "plan_id", "area_id", "geometry"],
            geometry="geometry",
            crs=METRIC_CRS,
        )
        validated = raw_combined.copy()
    document_conflicts = _local_document_conflicts_by_key(raw_combined)
    if document_conflicts:
        for doc_key, conflicts in sorted(document_conflicts.items()):
            affected = int(
                (raw_combined["local_document_key"].astype(str) == doc_key).sum()
            )
            conflict_text = "; ".join(
                f"{field}={values}" for field, values in sorted(conflicts.items())
            )
            _issue(
                municipality_code,
                issues,
                "plan_document_feature_metadata_conflict",
                layer="local_plan_adapter",
                source_id=source_id,
                status=Value.REJECTED,
                detail=(
                    f"Associated plan features for document {doc_key!r} disagree on "
                    f"document metadata ({conflict_text}); all associated records quarantined"
                ),
                affected_count=affected,
            )
    accepted_rows, rejected_rows = [], []
    rejected_reasons = {}
    outside_count = 0
    mismatch_count = 0
    clipped_count = 0
    conflict_rejected_count = 0
    if not validated.empty:
        for _, row in validated.iterrows():
            doc_key = str(row.get("local_document_key") or "")
            if doc_key in document_conflicts:
                key = str(row["plan_feature_key"])
                conflict_rejected_count += 1
                rejected_reasons[key] = "document_metadata_conflict"
                try:
                    original_area = (
                        float(row.geometry.area)
                        if row.geometry is not None and not row.geometry.is_empty
                        else None
                    )
                except Exception:
                    original_area = None
                rejected_rows.append(
                    {
                        **row.drop(labels="geometry").to_dict(),
                        "rejection_reason": "document_metadata_conflict",
                        "source_original_area_m2": original_area,
                    }
                )
                continue
            local_code = str(row.get("municipality_code_local") or "").strip()
            if local_code and local_code != str(municipality_code):
                rejected_reasons[str(row["plan_feature_key"])] = (
                    "municipality_identifier_mismatch"
                )
                mismatch_count += 1
                rejected_rows.append(
                    {
                        **row.drop(labels="geometry").to_dict(),
                        "rejection_reason": "municipality_identifier_mismatch",
                        "source_original_area_m2": float(row.geometry.area)
                        if row.geometry is not None and not row.geometry.is_empty
                        else None,
                    }
                )
                continue
            original_geometry = row.geometry
            original_area = float(original_geometry.area)
            clipped_geometry = (
                original_geometry.intersection(boundary_union)
                if boundary_union is not None
                else original_geometry
            )
            if clipped_geometry is None or clipped_geometry.is_empty:
                clipped_area_value = 0.0
            else:
                clipped_area_value = float(clipped_geometry.area)
            if clipped_geometry is None or clipped_area_value <= SLIVER_M2:
                rejected_reasons[str(row["plan_feature_key"])] = (
                    "outside_selected_municipality"
                )
                outside_count += 1
                rejected_rows.append(
                    {
                        **row.drop(labels="geometry").to_dict(),
                        "rejection_reason": "outside_selected_municipality",
                        "source_original_area_m2": original_area,
                    }
                )
                continue
            if not clipped_geometry.is_valid:
                clipped_geometry = shapely.make_valid(clipped_geometry)
            if clipped_geometry.geom_type not in {"Polygon", "MultiPolygon"}:
                parts = [
                    part
                    for part in shapely.get_parts(clipped_geometry)
                    if part.geom_type in {"Polygon", "MultiPolygon"}
                ]
                clipped_geometry = shapely.union_all(parts) if parts else None
            if (
                clipped_geometry is None
                or clipped_geometry.is_empty
                or clipped_geometry.geom_type not in {"Polygon", "MultiPolygon"}
                or float(clipped_geometry.area) <= SLIVER_M2
            ):
                rejected_reasons[str(row["plan_feature_key"])] = (
                    "outside_selected_municipality"
                )
                outside_count += 1
                rejected_rows.append(
                    {
                        **row.drop(labels="geometry").to_dict(),
                        "rejection_reason": "outside_selected_municipality",
                        "source_original_area_m2": original_area,
                    }
                )
                continue
            boundary_clipped = (original_area - clipped_area_value) > SLIVER_M2
            if boundary_clipped:
                clipped_count += 1
            accepted_row = row.drop(labels="geometry").to_dict()
            accepted_row.update(
                {
                    "source_geometry_area_m2": original_area,
                    "clipped_area_m2": clipped_area_value,
                    "boundary_clipped": boundary_clipped,
                    "geometry": clipped_geometry,
                    "source_inventory_status": "pending",
                }
            )
            accepted_rows.append(accepted_row)
    accepted = (
        gpd.GeoDataFrame(accepted_rows, geometry="geometry", crs=METRIC_CRS)
        if accepted_rows
        else gpd.GeoDataFrame(
            columns=[
                "plan_feature_key",
                "plan_id",
                "area_id",
                "area_name",
                "area_type",
                "plan_status",
                "claimed_plan_status",
                "applicability_status",
                "analysis_included",
                "local_document_key",
                "source_geometry_area_m2",
                "clipped_area_m2",
                "boundary_clipped",
                "source_inventory_status",
                "geometry",
            ],
            geometry="geometry",
            crs=METRIC_CRS,
        )
    )
    accepted_count = len(accepted)
    accepted_keys = (
        set(accepted["plan_feature_key"].astype(str)) if not accepted.empty else set()
    )
    key_counts = Counter(raw_combined["plan_feature_key"].astype(str)) if len(raw_combined) else Counter()
    rejected_keys = {str(item.get("plan_feature_key")) for item in rejected_rows}
    for _, row in raw_combined.iterrows():
        key = str(row.get("plan_feature_key") or "")
        doc_key = str(row.get("local_document_key") or "")
        if key in accepted_keys:
            continue
        if key in rejected_keys:
            continue
        if doc_key in document_conflicts:
            reason = "document_metadata_conflict"
            conflict_rejected_count += 1
        elif not key or key.endswith("::"):
            reason = "missing_identifier"
        elif key_counts.get(key, 0) > 1:
            reason = "duplicate_key_quarantined"
        else:
            reason = "geometry_or_identifier_excluded"
        rejected_reasons[key] = reason
        try:
            original_area = float(row.geometry.area) if row.geometry is not None and not row.geometry.is_empty else None
        except Exception:
            original_area = None
        rejected_rows.append(
            {
                **row.drop(labels="geometry").to_dict(),
                "rejection_reason": reason,
                "source_original_area_m2": original_area,
            }
        )
        rejected_keys.add(key)
    if mismatch_count:
        _issue(
            municipality_code,
            issues,
            "plan_area_municipality_identifier_mismatch",
            layer="local_plan_adapter",
            source_id=source_id,
            status=Value.REJECTED,
            detail="Local plan areas whose territorial municipality identifier differs from the selected municipality were rejected",
            affected_count=mismatch_count,
        )
    if outside_count:
        _issue(
            municipality_code,
            issues,
            "plan_area_outside_selected_municipality",
            layer="local_plan_adapter",
            source_id=source_id,
            status=Value.REJECTED,
            detail="Local plan areas entirely outside the validated selected municipality boundary were rejected",
            affected_count=outside_count,
        )
    if clipped_count:
        _issue(
            municipality_code,
            issues,
            "plan_area_clipped_to_municipal_boundary",
            layer="local_plan_adapter",
            source_id=source_id,
            status=Value.VALIDATED_WITH_LIMITATIONS,
            detail="Local plan areas extending beyond the validated municipal boundary were clipped; original and clipped areas are documented",
            affected_count=clipped_count,
        )
    inventory_status = (
        Coverage.COMPLETE if raw_count == accepted_count and accepted_count > 0 else
        "empty" if raw_count == 0 else
        "rejected" if accepted_count == 0 else
        Coverage.PARTIAL
    )
    if not accepted.empty:
        accepted["source_inventory_status"] = inventory_status
    if accepted_count == 0 and raw_count > 0:
        source_status = "rejected"
        failure_class = "source_invalid"
        coverage_status = LayerCoverage.INVENTORY_REJECTED
    elif accepted_count < raw_count:
        source_status = Coverage.AVAILABLE
        failure_class = None
        coverage_status = "partial_local_adapter_inventory"
    else:
        source_status = Coverage.AVAILABLE
        failure_class = None
        coverage_status = "available_local_adapter"
    accepted = accepted.sort_values(
        ["plan_id", "area_id", "local_document_key"]
    ).reset_index(drop=True) if not accepted.empty else accepted
    limitations = [
        "Documented local GeoJSON/GeoPackage plan adapter; only explicit polygon geometry "
        "and attributes are accepted; no geometry is fabricated from PDFs or raster plans.",
        f"Raw inventory features: {raw_count}; accepted after validation, identifier checks and municipal boundary clipping: {accepted_count}; rejected: {len(rejected_rows)}.",
    ]
    if clipped_count:
        limitations.append(f"Boundary-clipped plan areas: {clipped_count}.")
    if document_conflicts:
        limitations.append(
            "Document feature metadata conflicts quarantined "
            f"{conflict_rejected_count} records across {len(document_conflicts)} document(s)."
        )
    source_record = {
        "source_id": source_id,
        "provider": "local documented planning adapter",
        "family": "plan_geometry_local_adapter",
        "url": f"local-adapter+sha256:{digest}",
        "metadata_url": None,
        "sha256": digest,
        "dataset_reference_date": None,
        "reference_date_status": "local_adapter_document_dates_preserved_per_feature",
        "version": f"local-adapter:{suffix}",
        "crs": "EPSG:5514",
        "license": "local workspace adapter; retain original source rights",
        "license_url": "",
        "limitations": " ".join(limitations),
        "status": source_status,
        "failure_class": failure_class,
        "coverage_note": f"raw_features={raw_count}; accepted_features={accepted_count}",
        "legal_status": None,
        "coverage_status": coverage_status,
        "raw_feature_count": raw_count,
        "accepted_feature_count": accepted_count,
        "local_inventory_status": inventory_status,
    }
    return {
        "accepted": accepted,
        "source_record": source_record,
        "raw_count": raw_count,
        "accepted_count": accepted_count,
        "layers": layers,
        "raw_normalized": raw_combined,
        "rejected_rows": rejected_rows,
    }


def _regulation_date_fields(effective_raw, valid_to_raw):
    def _is_blank(value):
        if value is None:
            return True
        try:
            if bool(pd.isna(value)) and not isinstance(value, (list, tuple, dict)):
                return True
        except (TypeError, ValueError):
            pass
        return str(value).strip() == ""

    effective_text = None if _is_blank(effective_raw) else str(effective_raw).strip()
    valid_to_text = None if _is_blank(valid_to_raw) else str(valid_to_raw).strip()
    effective = _parse_date(effective_text) if effective_text is not None else None
    valid_to = _parse_date(valid_to_text) if valid_to_text is not None else None
    if effective_text is None:
        status = (
            "unknown_start_date"
            if valid_to_text is not None
            else "unknown_date_missing"
        )
        if valid_to_text is not None and valid_to is None:
            status = "malformed_date"
    elif effective is None:
        status = "malformed_date"
    elif valid_to_text is not None and valid_to is None:
        status = "malformed_date"
    elif valid_to is not None and valid_to < effective:
        status = "inverted_interval"
    elif valid_to is not None:
        status = "bounded_interval"
    else:
        status = "open_ended_interval"
    return {
        "effective_date": effective,
        "valid_to": valid_to,
        "effective_date_raw": effective_text,
        "valid_to_raw": valid_to_text,
        "regulation_date_status": status,
    }


def _regulation_applicability(item, as_of):
    date_status = item.get("regulation_date_status")
    effective = item.get("effective_date")
    valid_to = item.get("valid_to")
    if date_status in {"open_ended_interval", "bounded_interval"}:
        if effective and effective > as_of.isoformat():
            return "future_not_applicable"
        if valid_to and as_of.isoformat() > valid_to:
            return "expired_not_applicable"
        return "applicable"
    return date_status or "unknown_date_missing"


def _read_regulations_adapter(path, content, payload, digest, issues, municipality_code, municipality_name, as_of):
    source_id = _local_source_id("local_regulations", digest)
    suffix = path.suffix.casefold()
    if suffix == ".json":
        if isinstance(payload, dict):
            records = payload.get("regulations") or payload.get("items") or []
        elif isinstance(payload, list):
            records = payload
        else:
            raise ValueError("Regulations JSON must be a list or object with regulations")
        if not all(isinstance(item, dict) for item in records):
            raise ValueError("Regulations JSON records must be objects")
    elif suffix == ".csv":
        records = list(csv.DictReader(io.StringIO(content.decode("utf-8"), newline="")))
    else:
        raise ValueError(f"Unsupported regulations adapter format {suffix!r}; use JSON or CSV")
    normalized = []
    for index, props in enumerate(records):
        plan_id = _prop(props, "plan_id", "document_id", "plan_identifier")
        area_id = _prop(props, "area_id", "area_identifier")
        regulation_id = _prop(props, "regulation_id", "regulation_identifier", "id")
        if not regulation_id:
            _issue(
                municipality_code,
                issues,
                "missing_key_excluded",
                layer="local_regulations_adapter",
                source_id=source_id,
                status=Value.REJECTED,
                detail="Regulation missing original regulation_id excluded",
                affected_count=1,
            )
            continue
        key = f"{plan_id or ''}::{area_id or ''}::{regulation_id}"
        eligibility, eligibility_status = _normalise_eligibility(
            _prop(props, "residential_eligible", "residential_eligibility")
        )
        text = _prop(props, "regulation_text", "regulation", "text", "popis")
        date_fields = _regulation_date_fields(
            _prop(props, "effective_date", "effective_from", "valid_from"),
            _prop(props, "valid_to", "valid_until", "effective_to"),
        )
        normalized.append(
            {
                "regulation_key": f"{source_id}::{key}",
                "plan_id": str(plan_id) if plan_id else "",
                "area_id": str(area_id) if area_id else "",
                "regulation_id": str(regulation_id),
                "regulation_name": str(_prop(props, "regulation_name", "name") or ""),
                "regulation_text": str(text) if text is not None else "",
                "regulation_type": str(_prop(props, "regulation_type", "type") or ""),
                "residential_eligible": eligibility,
                "residential_eligibility_status": eligibility_status,
                "residential_eligibility_conditions": str(
                    _prop(props, "residential_eligibility_conditions", "conditions") or ""
                ),
                "regulation_reference": str(
                    _prop(props, "regulation_reference", "reference", "source_reference") or ""
                ),
                "page_reference": str(_prop(props, "page_reference", "page") or ""),
                "source_reference": str(
                    _prop(props, "source_reference", "reference") or f"local-adapter:sha256:{digest}"
                ),
                "source_url": str(_prop(props, "source_url", "url") or ""),
                **date_fields,
                "source_reference_date": _parse_date(
                    _prop(props, "source_reference_date", "effective_date")
                )
                or date_fields["effective_date"],
                "source_properties_json": _json_props(props),
                "source_id": source_id,
            }
        )
    if normalized:
        duplicates = pd.Series(
            [item["regulation_key"] for item in normalized], dtype=object
        ).duplicated(keep=False).to_list()
        kept = []
        duplicate_count = 0
        for item, duplicated in zip(normalized, duplicates, strict=True):
            if duplicated:
                duplicate_count += 1
                continue
            kept.append(item)
        if duplicate_count:
            _issue(
                municipality_code,
                issues,
                "duplicate_key_quarantined",
                layer="local_regulations_adapter",
                source_id=source_id,
                status=Value.REJECTED,
                detail="All regulation records with duplicate (plan_id, area_id, regulation_id) quarantined",
                affected_count=duplicate_count,
                distinct_keys=duplicate_count,
            )
        normalized = kept
    source_record = {
        "source_id": source_id,
        "provider": "local documented regulations adapter",
        "family": "plan_regulations_local_adapter",
        "url": f"local-adapter+sha256:{digest}",
        "sha256": digest,
        "dataset_reference_date": None,
        "reference_date_status": "local_adapter_per_regulation_date",
        "version": f"local-adapter:{suffix}",
        "crs": "not_applicable",
        "license": "local workspace adapter; retain original source rights",
        "license_url": "",
        "limitations": "Documented local regulations adapter; missing regulations are reported, never fabricated from ambiguous documents.",
        "status": Coverage.AVAILABLE,
        "failure_class": None,
        "coverage_note": f"raw={len(records)}; accepted={len(normalized)}",
        "legal_status": None,
        "coverage_status": "available_local_adapter",
    }
    return normalized, source_record, len(records)


def _feature_identifier(props, fallback=None):
    for key in ("OBJECTID", "objectid", "objectId", "id", "ID", "KOD", "kod", "SITECODE"):
        value = _prop(props, key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return str(fallback) if fallback is not None else ""


def _issue_totals(issues, layer, check):
    return sum(
        int(item.get("affected_count") or 0)
        for item in issues
        if item.get("layer") == layer and item.get("check") == check
    )


def _descriptor_coverage_status(
    *, raw_count, accepted_count, clipped_count, repaired, date_filtered,
    coverage_semantics, total_excluded, source_date_known=True, historical_mode=False,
):
    if historical_mode and not source_date_known:
        return LayerCoverage.ONLY_CURRENT
    if raw_count == 0:
        # raw-zero classification is decided by the caller with full policy context
        return LayerCoverage.NO_OVERLAP_UNVERIFIED
    if total_excluded > 0 or date_filtered > 0:
        return LayerCoverage.PARTIAL_INVENTORY if accepted_count > 0 else LayerCoverage.FEATURES_REJECTED
    if coverage_semantics == "declared_designations_only":
        if clipped_count == 0:
            return LayerCoverage.NO_DECLARED_OVERLAP
        return LayerCoverage.OVERLAP
    if coverage_semantics not in COVERAGE_COMPLETE_SEMANTICS:
        if clipped_count == 0:
            return LayerCoverage.NO_OVERLAP_UNVERIFIED
        return LayerCoverage.OVERLAP_UNVERIFIED
    if clipped_count == 0:
        if not source_date_known:
            return LayerCoverage.NO_OVERLAP_UNVERIFIED
        return LayerCoverage.VERIFIED_ABSENT
    return LayerCoverage.OVERLAP


def _absence_semantics(coverage_status, coverage_semantics):
    if coverage_status == LayerCoverage.VERIFIED_ABSENT:
        return (
            "no accepted feature intersects the municipality in a layer declared complete "
            "for the territory"
        )
    if coverage_status == LayerCoverage.NO_DECLARED_OVERLAP:
        return (
            "no declared designation intersects the boundary in the official declared layer; "
            "this does not verify absence of hazard or of unmapped designations"
        )
    if coverage_status == LayerCoverage.NO_OVERLAP_UNVERIFIED:
        return (
            "no feature intersects the boundary in the provided layer, but complete "
            "spatial/thematic coverage of the territory is not verified"
        )
    if coverage_status == LayerCoverage.PARTIAL_INVENTORY:
        return "partial source geometry; absence is not verified because source records were excluded or filtered"
    if coverage_status == LayerCoverage.FEATURES_REJECTED:
        return "no accepted geometry; absence is not verified"
    if coverage_status == LayerCoverage.ONLY_CURRENT:
        return "present-day undated service snapshot is not historical coverage; historical absence is not verified"
    if coverage_status == Coverage.UNAVAILABLE:
        return "source unavailable; absence is not verified"
    return "not_applicable"


def _descriptor_policy(descriptor):
    """Single fail-closed policy for individual, combined and evidence use."""
    numeric_known = bool(descriptor.get("numeric_known", False))
    coverage_status = descriptor.get("coverage_status")
    absence_authoritative = bool(descriptor.get("absence_authoritative", False))
    complete = bool(descriptor.get("complete", False))
    source_status = descriptor.get("source_status")
    if coverage_status in {
        Coverage.UNAVAILABLE,
        LayerCoverage.ONLY_CURRENT,
    } or source_status == Coverage.UNAVAILABLE:
        mode = "unavailable"
        numeric_known = False
    elif coverage_status in {LayerCoverage.FEATURES_REJECTED, LayerCoverage.GEOMETRY_REJECTED}:
        mode = "rejected_geometry"
        numeric_known = False
    elif coverage_status == LayerCoverage.PARTIAL_INVENTORY:
        if int(descriptor.get("accepted_feature_count") or 0) > 0:
            mode = "partial_lower_bound"
        else:
            mode = "partial_no_accepted_geometry"
            numeric_known = False
    elif coverage_status == LayerCoverage.VERIFIED_ABSENT and absence_authoritative:
        mode = "verified_absent"
    elif coverage_status == LayerCoverage.NO_DECLARED_OVERLAP:
        mode = "declared_no_overlap"
    elif coverage_status == LayerCoverage.NO_OVERLAP_UNVERIFIED:
        mode = "unverified_no_overlap_lower_bound"
    elif coverage_status == LayerCoverage.OVERLAP:
        mode = "observed_overlap"
    elif coverage_status == LayerCoverage.OVERLAP_UNVERIFIED:
        mode = "unverified_overlap_lower_bound"
    else:
        mode = "unavailable"
        numeric_known = False
    return {
        "mode": mode,
        "numeric_known": numeric_known,
        "absence_authoritative": bool(absence_authoritative and mode == LayerCoverage.VERIFIED_ABSENT),
        "complete": bool(complete and numeric_known),
    }


def _build_constraint_descriptor(
    *,
    municipality_code,
    boundary_union,
    boundary_area,
    source_id,
    constraint_source_id,
    constraint_layer_id,
    constraint_family,
    constraint_layer_name,
    provider,
    legal_status,
    legal_basis,
    coverage_semantics,
    coverage_scope,
    license_text,
    limitations,
    source_reference,
    source_url,
    source_reference_date,
    reference_date_status,
    raw_count,
    date_filtered,
    records,
    geometries,
    issues,
    designation_status=None,
    construction_effect="not_determined_by_overlay",
    classification_status=None,
    classification_effective_from=None,
    temporal_basis=None,
    source_date_known=None,
    historical_mode=False,
    layer_issues=None,
    repair_status=True,
):
    if source_date_known is None:
        if source_reference_date:
            source_date_known = True
        elif reference_date_status and "feature" in str(reference_date_status):
            source_date_known = True
        elif reference_date_status in {"single_source_reference_date"}:
            source_date_known = True
        else:
            source_date_known = False
    if temporal_basis is None:
        temporal_basis = (
            "feature_validity_dates"
            if reference_date_status and "feature" in str(reference_date_status)
            else "undated_current_service_snapshot"
        )
    key_column = "constraint_feature_key"
    base = {
        "municipality_code": str(municipality_code),
        "constraint_source_id": constraint_source_id,
        "constraint_layer_id": constraint_layer_id,
        "constraint_family": constraint_family,
        "constraint_layer_name": constraint_layer_name,
        "provider": provider,
        "legal_status": legal_status,
        "designation_status": designation_status or "not_classified",
        "construction_effect": construction_effect or "not_determined_by_overlay",
        "legal_basis": legal_basis,
        "coverage_semantics": coverage_semantics,
        "coverage_scope": coverage_scope,
        "spatial_coverage_complete": coverage_semantics in COVERAGE_COMPLETE_SEMANTICS,
        "inventory_complete": False,
        "spatial_coverage_status": "unclassified",
        "source_id": source_id,
        "source_reference": source_reference,
        "source_url": source_url,
        "source_reference_date": source_reference_date,
        "reference_date_status": reference_date_status,
        "temporal_basis": temporal_basis,
        "source_date_known": bool(source_date_known),
        "classification_status": classification_status,
        "classification_effective_from": classification_effective_from,
        "crs": "EPSG:5514",
        "raw_feature_count": raw_count,
        "date_filtered_count": int(date_filtered or 0),
        "license": license_text,
        "limitations": limitations,
        "features": gpd.GeoDataFrame(
            columns=["geometry"], geometry="geometry", crs=METRIC_CRS
        ),
        "accepted_feature_count": 0,
        "excluded_feature_count": None,
        "duplicate_quarantined_count": 0,
        "repaired_geometry_count": 0,
        "municipality_feature_count": 0,
        "municipality_covered_area_m2": None,
        "coverage_status": Coverage.UNAVAILABLE,
        "absence_semantics": "",
        "absence_authoritative": False,
        "numeric_known": False,
        "complete": False,
        "source_status": Coverage.UNAVAILABLE,
        "failure_class": None,
        "status": Value.UNAVAILABLE,
    }
    if raw_count == 0 and not records:
        if historical_mode and not source_date_known:
            coverage_status = LayerCoverage.ONLY_CURRENT
            numeric_known = False
            absence_authoritative = False
            complete = False
            source_status = Coverage.AVAILABLE
            status = Value.VALIDATED_WITH_LIMITATIONS
        elif coverage_semantics == "declared_designations_only":
            coverage_status = LayerCoverage.NO_DECLARED_OVERLAP
            numeric_known = True
            absence_authoritative = False
            complete = False
            source_status = Coverage.AVAILABLE
            status = Value.VALIDATED_WITH_LIMITATIONS
        elif coverage_semantics in COVERAGE_COMPLETE_SEMANTICS and source_date_known:
            coverage_status = LayerCoverage.VERIFIED_ABSENT
            numeric_known = True
            absence_authoritative = True
            complete = True
            source_status = Coverage.AVAILABLE
            status = Value.VALIDATED
        else:
            coverage_status = LayerCoverage.NO_OVERLAP_UNVERIFIED
            numeric_known = True
            absence_authoritative = False
            complete = False
            source_status = Coverage.AVAILABLE
            status = Value.VALIDATED_WITH_LIMITATIONS
        if coverage_status in {
            LayerCoverage.VERIFIED_ABSENT,
            LayerCoverage.NO_DECLARED_OVERLAP,
            LayerCoverage.NO_OVERLAP_UNVERIFIED,
        }:
            covered = 0.0
            spatial_status = (
                "verified_absent_in_complete_layer"
                if coverage_status == LayerCoverage.VERIFIED_ABSENT
                else "declared_designations_only"
                if coverage_status == LayerCoverage.NO_DECLARED_OVERLAP
                else "unverified_local_or_unknown_coverage"
            )
        else:
            covered = None
            spatial_status = "historical_snapshot_only_not_historical_coverage"
        base.update(
            {
                "accepted_feature_count": 0,
                "excluded_feature_count": 0,
                "municipality_feature_count": 0,
                "municipality_covered_area_m2": covered,
                "coverage_status": coverage_status,
                "absence_semantics": _absence_semantics(
                    coverage_status, coverage_semantics
                ),
                "absence_authoritative": absence_authoritative,
                "numeric_known": numeric_known,
                "complete": complete,
                "inventory_complete": True
                if raw_count == 0 and not historical_mode
                else False,
                "spatial_coverage_status": spatial_status,
                "source_status": source_status,
                "status": status,
            }
        )
        return base
    frame = gpd.GeoDataFrame(
        records,
        geometry=geometries,
        crs=METRIC_CRS,
    )
    layer_name = f"constraint:{constraint_source_id}:{constraint_layer_id}:{legal_status}"
    layer_issues = [] if layer_issues is None else layer_issues
    try:
        validated = validate_layer(
            frame,
            layer_name,
            METRIC_CRS,
            {"Polygon", "MultiPolygon"},
            key_column,
            allow_empty=True,
            repair=repair_status,
            quarantine=True,
            issues=layer_issues,
        )
        if not validated.empty:
            coordinate_extent(validated, layer_name)
    except (ValueError, TypeError) as error:
        _issue(
            municipality_code,
            issues,
            "constraint_layer_rejected",
            layer=layer_name,
            source_id=source_id,
            status=Value.VALIDATED_WITH_LIMITATIONS,
            detail=f"{error.__class__.__name__}: coordinate or geometry postcondition failed",
            affected_count=raw_count,
        )
        base.update(
            {
                "coverage_status": LayerCoverage.GEOMETRY_REJECTED,
                "absence_semantics": _absence_semantics(
                    LayerCoverage.GEOMETRY_REJECTED, coverage_semantics
                ),
                "absence_authoritative": False,
                "numeric_known": False,
                "complete": False,
                "inventory_complete": False,
                "spatial_coverage_status": "rejected_geometry",
                "source_status": "rejected",
                "failure_class": "source_invalid",
                "excluded_feature_count": raw_count,
                "status": Value.REJECTED,
            }
        )
        return base
    _adapt_layer_issues(municipality_code, issues, layer_issues, source_id)
    accepted_count = len(validated)
    excluded = int(raw_count or 0) - accepted_count
    duplicate_count = sum(
        int(item.get("affected_count") or 0)
        for item in layer_issues
        if item.get("check") == "duplicate_key_quarantined"
    )
    repaired = sum(
        int(item.get("affected_count") or 0)
        for item in layer_issues
        if item.get("check") == "geometry_repaired"
    )
    clipped = validated.copy()
    covered_area = 0.0
    if not validated.empty:
        original_areas = shapely.area(validated.geometry.to_numpy())
        clipped_geometries = shapely.intersection(
            validated.geometry.to_numpy(), boundary_union
        )
        clipped_areas = shapely.area(clipped_geometries)
        keep = clipped_areas > SLIVER_M2
        clipped = validated.loc[keep].copy()
        if not clipped.empty:
            clipped["geometry"] = [
                shapely.make_valid(geometry) for geometry in clipped_geometries[keep]
            ]
            clipped["source_feature_area_m2"] = original_areas[keep]
            clipped["clipped_area_m2"] = clipped_areas[keep]
            clipped["boundary_clipped"] = (
                clipped["source_feature_area_m2"] - clipped["clipped_area_m2"]
            ) > SLIVER_M2
            clipped = clipped.loc[
                clipped.geometry.notna() & ~clipped.geometry.is_empty
            ].reset_index(drop=True)
        if not clipped.empty:
            covered_area = float(
                shapely.union_all(clipped.geometry.to_numpy()).area
            )
    clipped_count = len(clipped)
    total_excluded = max(0, excluded)
    inventory_complete = (
        total_excluded == 0
        and int(date_filtered or 0) == 0
        and duplicate_count == 0
        and accepted_count == int(raw_count or 0)
    )
    coverage_status = _descriptor_coverage_status(
        raw_count=int(raw_count or 0),
        accepted_count=accepted_count,
        clipped_count=clipped_count,
        repaired=repaired,
        date_filtered=int(date_filtered or 0),
        coverage_semantics=coverage_semantics,
        total_excluded=total_excluded,
        source_date_known=bool(source_date_known),
        historical_mode=historical_mode,
    )
    if coverage_status == LayerCoverage.ONLY_CURRENT:
        numeric_known = False
        absence_authoritative = False
        complete = False
        spatial_status = "historical_snapshot_only_not_historical_coverage"
        source_status = Coverage.AVAILABLE
        status = Value.VALIDATED_WITH_LIMITATIONS
    elif not inventory_complete:
        if accepted_count > 0:
            coverage_status = LayerCoverage.PARTIAL_INVENTORY
            numeric_known = True
            spatial_status = "partial_inventory"
            source_status = Coverage.PARTIAL
            status = Value.VALIDATED_WITH_LIMITATIONS
        else:
            coverage_status = LayerCoverage.FEATURES_REJECTED
            numeric_known = False
            spatial_status = "rejected_geometry"
            source_status = "rejected"
            status = Value.REJECTED
        absence_authoritative = False
        complete = False
    elif coverage_status == LayerCoverage.OVERLAP_UNVERIFIED:
        numeric_known = True
        absence_authoritative = False
        complete = False
        spatial_status = "unverified_local_or_unknown_coverage"
        source_status = Coverage.AVAILABLE
        status = Value.VALIDATED_WITH_LIMITATIONS
    elif coverage_status == LayerCoverage.NO_OVERLAP_UNVERIFIED:
        numeric_known = True
        absence_authoritative = False
        complete = False
        spatial_status = "unverified_local_or_unknown_coverage"
        source_status = Coverage.AVAILABLE
        status = Value.VALIDATED_WITH_LIMITATIONS
    elif coverage_status == LayerCoverage.NO_DECLARED_OVERLAP:
        numeric_known = True
        absence_authoritative = False
        complete = False
        spatial_status = "declared_designations_only"
        source_status = Coverage.AVAILABLE
        status = Value.VALIDATED_WITH_LIMITATIONS
    elif coverage_status == LayerCoverage.VERIFIED_ABSENT:
        numeric_known = True
        absence_authoritative = bool(source_date_known)
        complete = bool(source_date_known)
        spatial_status = "verified_absent_in_complete_layer"
        source_status = "available_with_limitations" if repaired else Coverage.AVAILABLE
        status = Value.VALIDATED if complete and repaired == 0 else Value.VALIDATED_WITH_LIMITATIONS
    else:
        numeric_known = True
        absence_authoritative = False
        if coverage_semantics in COVERAGE_COMPLETE_SEMANTICS:
            complete = bool(source_date_known)
            spatial_status = "complete_layer_coverage"
        else:
            complete = False
            spatial_status = (
                "declared_designations_only"
                if coverage_semantics == "declared_designations_only"
                else "unverified_local_or_unknown_coverage"
            )
        if repaired:
            source_status = "available_with_limitations"
            status = Value.VALIDATED_WITH_LIMITATIONS
        else:
            source_status = Coverage.AVAILABLE
            status = Value.VALIDATED if complete else Value.VALIDATED_WITH_LIMITATIONS
    base.update(
        {
            "features": clipped,
            "accepted_feature_count": accepted_count,
            "excluded_feature_count": total_excluded,
            "duplicate_quarantined_count": duplicate_count,
            "repaired_geometry_count": repaired,
            "municipality_feature_count": clipped_count,
            "municipality_covered_area_m2": covered_area
            if coverage_status != LayerCoverage.ONLY_CURRENT
            else None,
            "coverage_status": coverage_status,
            "absence_semantics": _absence_semantics(coverage_status, coverage_semantics),
            "absence_authoritative": absence_authoritative,
            "numeric_known": numeric_known,
            "complete": complete,
            "inventory_complete": inventory_complete,
            "spatial_coverage_status": spatial_status,
            "source_status": source_status,
            "status": status,
        }
    )
    return base


def _official_result_descriptors(
    kind,
    result,
    *,
    municipality_code,
    boundary_union,
    boundary_area,
    as_of,
    issues,
):
    spec = planning_sources.source_spec(kind)
    source_id = kind
    analytical = result["analytical"]
    historical_mode = as_of < date.today()
    if result["status"] != Coverage.AVAILABLE:
        return [
            {
                "municipality_code": str(municipality_code),
                "constraint_source_id": source_id,
                "constraint_layer_id": kind,
                "constraint_family": spec["family"],
                "constraint_layer_name": spec["constraint_name"],
                "provider": spec["provider"],
                "legal_status": spec.get("legal_status", "unknown")
                if spec.get("legal_status") in LEGAL_STATUSES
                else "unknown",
                "designation_status": spec.get("designation_status"),
                "construction_effect": spec.get(
                    "construction_effect", "not_determined_by_overlay"
                ),
                "legal_basis": spec.get("legal_basis"),
                "coverage_semantics": spec.get("coverage_semantics"),
                "coverage_scope": spec.get("coverage_scope"),
                "spatial_coverage_complete": bool(
                    spec.get("coverage_semantics") in COVERAGE_COMPLETE_SEMANTICS
                ),
                "inventory_complete": False,
                "spatial_coverage_status": Coverage.UNAVAILABLE,
                "source_id": source_id,
                "source_reference": spec.get("query_url"),
                "source_url": spec.get("query_url"),
                "source_reference_date": None,
                "reference_date_status": analytical.get("reference_date_status"),
                "temporal_basis": spec.get("service_date_basis")
                or "undated_current_service_snapshot",
                "source_date_known": False,
                "classification_status": None,
                "classification_effective_from": None,
                "crs": "EPSG:5514",
                "raw_feature_count": None,
                "accepted_feature_count": 0,
                "excluded_feature_count": None,
                "duplicate_quarantined_count": 0,
                "date_filtered_count": 0,
                "repaired_geometry_count": 0,
                "municipality_feature_count": 0,
                "municipality_covered_area_m2": None,
                "coverage_status": Coverage.UNAVAILABLE,
                "absence_semantics": _absence_semantics(
                    "unavailable", spec.get("coverage_semantics")
                ),
                "absence_authoritative": False,
                "numeric_known": False,
                "complete": False,
                "source_status": Coverage.UNAVAILABLE,
                "failure_class": (result.get("failure") or {}).get("reason_class"),
                "status": Value.UNAVAILABLE,
                "license": spec.get("license"),
                "limitations": spec.get("limitations"),
                "features": gpd.GeoDataFrame(
                    columns=["geometry"], geometry="geometry", crs=METRIC_CRS
                ),
            }
        ]
    features = result["features"]
    if kind == "bpej":
        classification = planning_sources.bpej_classification_for_date(as_of)
        mapping = classification["mapping"]
        classification_status = classification["status"]
        classification_effective_from = classification["legal_effective_from"]
        if not mapping:
            _issue(
                municipality_code,
                issues,
                "bpej_classification_unavailable_for_as_of",
                layer="constraint:bpej",
                source_id="bpej",
                status=Value.VALIDATED_WITH_LIMITATIONS,
                detail=(
                    "Official BPEJ protection-class table is not applicable on the requested "
                    f"as-of date ({classification_status}); legal classes are left unavailable"
                ),
                affected_count=len(features),
            )
        groups = {
            str(level): {"raw": 0, "valid": [], "filtered": 0}
            for level in ("1", "2", "3", "4", "5")
        }
        unclassified = {"raw": 0, "valid": [], "filtered": 0}
        validity_issue_counts = Counter()
        for feature in features:
            info = planning_sources.bpej_feature_class(feature, mapping, as_of)
            if info["protection_class"] is not None:
                group = groups.get(info["protection_class"])
            elif mapping:
                group = unclassified
            else:
                group = unclassified
            group["raw"] += 1
            if info["valid_as_of"]:
                # Valid geometry remains observable; the class can still be unavailable
                # when the official classification table does not apply to the date.
                group["valid"].append((feature, info))
            else:
                group["filtered"] += 1
                validity_issue_counts[info["validity_status"]] += 1
        if validity_issue_counts:
            _issue(
                municipality_code,
                issues,
                "bpej_validity_date_invalid_or_not_applicable",
                layer="constraint:bpej",
                source_id="bpej",
                status=Value.VALIDATED_WITH_LIMITATIONS,
                detail=(
                    "BPEJ features with malformed, missing or non-applicable validity dates "
                    "excluded from as-of classification: "
                    + ";".join(
                        f"{key}={value}" for key, value in sorted(validity_issue_counts.items())
                    )
                ),
                affected_count=sum(validity_issue_counts.values()),
            )
        if unclassified["raw"] and mapping:
            _issue(
                municipality_code,
                issues,
                "bpej_code_without_official_class",
                layer="constraint:bpej",
                source_id="bpej",
                status=Value.VALIDATED_WITH_LIMITATIONS,
                detail="BPEJ code absent from official protection-class table; preserved unclassified",
                affected_count=unclassified["raw"],
            )
        descriptors = []
        roman = {"1": "I", "2": "II", "3": "III", "4": "IV", "5": "V"}
        group_names = (
            ("1", "2", "3", "4", "5", "unclassified_unmapped")
            if mapping
            else ("historical_class_unavailable",)
        )
        for level in group_names:
            if level == "unclassified_unmapped":
                group = unclassified
            elif level == "historical_class_unavailable":
                group = unclassified
            else:
                group = groups.get(level, {"raw": 0, "valid": [], "filtered": 0})
            if level == "unclassified_unmapped" and group["raw"] == 0:
                continue
            records, geometries = [], []
            for index, (feature, info) in enumerate(group["valid"]):
                props = feature.get("properties") or {}
                geom = feature.get("geometry")
                records.append(
                    {
                        "constraint_feature_key": _feature_identifier(
                            props, feature.get("id", index)
                        ),
                        "source_feature_id": _feature_identifier(
                            props, feature.get("id", index)
                        ),
                        "source_properties_json": _json_props(props),
                        "bpej_code": info["bpej_code"],
                        "bpej_protection_class": info["protection_class"],
                        "bpej_valid_from": info["valid_from"],
                        "bpej_valid_to": info["valid_to"],
                        "bpej_validity_status": info["validity_status"],
                        "bpej_classification_status": classification_status,
                        "source_reference_date": info["valid_from"],
                    }
                )
                try:
                    geometries.append(shape(geom) if geom else None)
                except (ValueError, TypeError):
                    geometries.append(None)
            if not mapping or level == "historical_class_unavailable":
                layer_key = "soil_bpej_historical_geometry_class_unavailable"
                legal_status = "unknown"
                layer_name = "BPEJ – historická geometrie bez dostupné klasifikace pro zvolené datum"
                designation_status = "historical_bpej_geometry_only"
            elif level == "unclassified_unmapped":
                layer_key = "soil_bpej_unclassified"
                legal_status = "unknown"
                layer_name = "BPEJ – kód bez zařazení do třídy ochrany"
                designation_status = "official_protection_classification_unmapped"
            else:
                layer_key = f"soil_bpej_class_{roman[level]}"
                legal_status = (
                    "legally_binding"
                    if level in {"1", "2"}
                    else "potentially_limiting"
                )
                layer_name = f"BPEJ – třída ochrany {roman[level]}"
                designation_status = "official_protection_classification"
            descriptor = _build_constraint_descriptor(
                municipality_code=municipality_code,
                boundary_union=boundary_union,
                boundary_area=boundary_area,
                source_id="bpej",
                constraint_source_id="bpej",
                constraint_layer_id=layer_key,
                constraint_family="soil",
                constraint_layer_name=layer_name,
                provider=spec["provider"],
                legal_status=legal_status,
                designation_status=designation_status,
                construction_effect=spec.get("construction_effect"),
                legal_basis=spec["legal_basis"],
                coverage_semantics=spec["coverage_semantics"],
                coverage_scope=spec["coverage_scope"],
                license_text=spec["license"],
                limitations=spec["limitations"],
                source_reference=spec["query_url"],
                source_url=spec["query_url"],
                source_reference_date=None,
                reference_date_status="feature_validity_attributes_per_feature",
                raw_count=group["raw"],
                date_filtered=group["filtered"],
                records=records,
                geometries=geometries,
                issues=issues,
                classification_status=classification_status,
                classification_effective_from=classification_effective_from,
                temporal_basis="feature_validity_dates",
                source_date_known=bool(group["valid"]) or group["raw"] == 0,
                historical_mode=historical_mode,
            )
            descriptor["classification_status"] = classification_status
            descriptor["classification_effective_from"] = classification_effective_from
            if historical_mode:
                descriptor["complete"] = False
                descriptor["absence_authoritative"] = False
                if descriptor.get("source_status") == Coverage.AVAILABLE:
                    descriptor["source_status"] = "available_with_limitations"
                if descriptor.get("coverage_status") == LayerCoverage.VERIFIED_ABSENT:
                    descriptor["coverage_status"] = (
                        LayerCoverage.ONLY_CURRENT
                    )
                    descriptor["numeric_known"] = False
                    descriptor["municipality_covered_area_m2"] = None
                    descriptor["spatial_coverage_status"] = (
                        "historical_snapshot_only_not_historical_coverage"
                    )
                    descriptor["absence_semantics"] = _absence_semantics(
                        descriptor["coverage_status"], spec["coverage_semantics"]
                    )
                    descriptor["status"] = Value.VALIDATED_WITH_LIMITATIONS
                else:
                    descriptor["status"] = Value.VALIDATED_WITH_LIMITATIONS
            descriptors.append(descriptor)
        return descriptors
    records, geometries = [], []
    for index, feature in enumerate(features):
        props = feature.get("properties") or {}
        fid = _feature_identifier(props, feature.get("id", index))
        records.append(
            {
                "constraint_feature_key": fid,
                "source_feature_id": fid,
                "source_properties_json": _json_props(props),
                "source_reference_date": None,
            }
        )
        geom = feature.get("geometry")
        try:
            geometries.append(shape(geom) if geom else None)
        except (ValueError, TypeError):
            geometries.append(None)
    legal_status = spec.get("legal_status")
    if legal_status not in LEGAL_STATUSES:
        legal_status = "unknown"
    descriptor = _build_constraint_descriptor(
        municipality_code=municipality_code,
        boundary_union=boundary_union,
        boundary_area=boundary_area,
        source_id=source_id,
        constraint_source_id=source_id,
        constraint_layer_id=kind,
        constraint_family=spec["family"],
        constraint_layer_name=spec["constraint_name"],
        provider=spec["provider"],
        legal_status=legal_status,
        designation_status=spec.get("designation_status"),
        construction_effect=spec.get("construction_effect"),
        legal_basis=spec.get("legal_basis"),
        coverage_semantics=spec.get("coverage_semantics"),
        coverage_scope=spec.get("coverage_scope"),
        license_text=spec.get("license"),
        limitations=spec.get("limitations"),
        source_reference=spec.get("query_url"),
        source_url=spec.get("query_url"),
        source_reference_date=analytical.get("dataset_reference_date"),
        reference_date_status=analytical.get("reference_date_status"),
        raw_count=len(features),
        date_filtered=0,
        records=records,
        geometries=geometries,
        issues=issues,
        temporal_basis=spec.get("service_date_basis")
        or "undated_current_service_snapshot",
        source_date_known=bool(analytical.get("dataset_reference_date")),
        historical_mode=historical_mode,
    )
    return [descriptor]


def _local_constraint_descriptors(
    path,
    *,
    municipality_code,
    boundary_union,
    boundary_area,
    issues,
):
    layers, digest, suffix = _read_vector_layers(path, "local constraint adapter")
    descriptors = []
    source_records = []
    for layer_index, (layer_name, frame) in enumerate(layers):
        layer_source_id = _local_source_id(
            "local_constraint", f"{digest}:{layer_index}:{layer_name}"
        )
        if frame.crs is None:
            raise ValueError(f"{layer_source_id}: local constraint layer has no CRS")
        work = frame.copy()
        if not work.crs.equals(METRIC_CRS):
            work = work.to_crs(METRIC_CRS)
        work = work.reset_index(drop=True)
        coordinate_extent(work, f"{layer_source_id}:{layer_name}")
        raw_count = len(work)
        normalized_rows = []
        for index, row in work.iterrows():
            props = {
                key: value
                for key, value in row.items()
                if key != "geometry" and key != work.geometry.name
            }
            fid = _prop(
                props,
                "constraint_id",
                "feature_id",
                "OBJECTID",
                "objectid",
                "id",
            )
            if fid is None:
                fid = f"{layer_source_id}:{index + 1}"
                _issue(
                    municipality_code,
                    issues,
                    "constraint_identifier_missing_generated",
                    layer=f"{layer_source_id}:{layer_name}",
                    source_id=layer_source_id,
                    status=Value.VALIDATED_WITH_LIMITATIONS,
                    detail="Local constraint feature lacked identifier; deterministic identifier generated",
                    affected_count=1,
                )
            family = _prop(props, "constraint_family", "family", "topic")
            family = str(family).strip() if family else "other"
            layer_key = _prop(
                props,
                "constraint_layer_id",
                "constraint_layer",
                "layer_id",
            )
            layer_key = str(layer_key).strip() if layer_key else f"{family}:{layer_name}"
            layer_title = str(
                _prop(props, "constraint_layer_name", "constraint_name", "name")
                or layer_name
            )
            legal_raw = _prop(props, "legal_status", "legality", "binding_status")
            legal_status, legal_kind = _normalise_legal_status(legal_raw)
            if legal_kind != "explicit":
                _issue(
                    municipality_code,
                    issues,
                    "constraint_legal_status_unknown",
                    layer=f"{layer_source_id}:{layer_name}",
                    source_id=layer_source_id,
                    status=Value.VALIDATED_WITH_LIMITATIONS,
                    detail="Constraint legal_status missing or unrecognised; kept as unknown",
                    affected_count=1,
                )
            raw_semantics = _prop(props, "coverage_semantics")
            raw_scope = _prop(props, "coverage_scope")
            if raw_semantics:
                candidate_semantics = str(raw_semantics).strip()
                if candidate_semantics == "local_adapter_provided_layer":
                    coverage_semantics = "local_adapter_unverified_coverage"
                elif candidate_semantics in COVERAGE_COMPLETE_SEMANTICS:
                    if raw_scope and str(raw_scope).strip():
                        coverage_semantics = candidate_semantics
                    else:
                        coverage_semantics = "local_adapter_unverified_coverage"
                        _issue(
                            municipality_code,
                            issues,
                            "constraint_coverage_scope_missing",
                            layer=f"{layer_source_id}:{layer_name}",
                            source_id=layer_source_id,
                            status=Value.VALIDATED_WITH_LIMITATIONS,
                            detail=(
                                "Explicit complete coverage_semantics requires a documented "
                                "coverage_scope; downgraded to unverified coverage"
                            ),
                            affected_count=1,
                        )
                elif candidate_semantics == "declared_designations_only":
                    coverage_semantics = candidate_semantics
                else:
                    coverage_semantics = "local_adapter_unverified_coverage"
                    _issue(
                        municipality_code,
                        issues,
                        "constraint_coverage_semantics_unverified",
                        layer=f"{layer_source_id}:{layer_name}",
                        source_id=layer_source_id,
                        status=Value.VALIDATED_WITH_LIMITATIONS,
                        detail=(
                            "Unrecognised local coverage_semantics; downgraded to unverified coverage"
                        ),
                        affected_count=1,
                    )
            else:
                coverage_semantics = "local_adapter_unverified_coverage"
            coverage_scope = (
                str(raw_scope).strip()
                if raw_scope and str(raw_scope).strip()
                else f"local adapter provided layer {layer_name}; coverage not independently verified"
            )
            designation_status = str(
                _prop(props, "designation_status") or "local_adapter_layer"
            )
            construction_effect = str(
                _prop(props, "construction_effect") or "not_determined_by_overlay"
            )
            source_reference_date = _parse_date(
                _prop(props, "source_reference_date", "source_date", "reference_date")
            )
            normalized_rows.append(
                {
                    "constraint_feature_key": str(fid),
                    "source_feature_id": str(fid),
                    "constraint_source_id": layer_source_id,
                    "constraint_layer_id": layer_key,
                    "constraint_family": family,
                    "constraint_layer_name": layer_title,
                    "legal_status": legal_status,
                    "designation_status": designation_status,
                    "construction_effect": construction_effect,
                    "legal_basis": str(_prop(props, "legal_basis", "legal_reference") or ""),
                    "coverage_semantics": coverage_semantics,
                    "coverage_scope": coverage_scope,
                    "provider": str(
                        _prop(props, "provider", "source_provider")
                        or "local documented constraint adapter"
                    ),
                    "original_source_id": str(
                        _prop(props, "source_id", "original_source_id") or ""
                    ),
                    "source_reference": str(
                        _prop(props, "source_reference", "reference")
                        or f"local-adapter:sha256:{digest}"
                    ),
                    "source_url": str(_prop(props, "source_url", "url") or ""),
                    "source_reference_date": source_reference_date,
                    "limitations": str(
                        _prop(props, "limitations", "notes")
                        or "Local documented constraint adapter; verify source rights and completeness."
                    ),
                    "source_properties_json": _json_props(props),
                    "geometry": row.geometry,
                }
            )
        if not normalized_rows:
            source_records.append(
                {
                    "source_id": layer_source_id,
                    "provider": "local documented constraint adapter",
                    "family": "constraint_local_adapter",
                    "url": f"local-adapter+sha256:{digest}",
                    "sha256": digest,
                    "dataset_reference_date": None,
                    "reference_date_status": "local_adapter_per_feature_date",
                    "version": f"local-adapter:{suffix}",
                    "crs": "EPSG:5514",
                    "license": "local workspace adapter; retain original source rights",
                    "license_url": "",
                    "limitations": "Documented local constraint adapter; empty layer; coverage depends on adapter declaration.",
                    "status": Coverage.AVAILABLE,
                    "failure_class": None,
                    "coverage_note": "raw_features=0; accepted_features=0",
                    "legal_status": None,
                    "coverage_status": "empty_local_adapter",
                    "local_path_in_execution_only": str(path),
                }
            )
            continue
        groups = defaultdict(list)
        for item in normalized_rows:
            key = (
                item["constraint_layer_id"],
                item["constraint_family"],
                item["legal_status"],
                item["coverage_semantics"],
            )
            groups[key].append(item)
        total_accepted_layer = 0
        for key, items in sorted(groups.items()):
            layer_key, family, legal_status, coverage_semantics = key
            frame_group = gpd.GeoDataFrame(items, geometry="geometry", crs=METRIC_CRS)
            records = [
                {
                    column: item.get(column)
                    for column in (
                        "constraint_feature_key",
                        "source_feature_id",
                        "source_properties_json",
                        "source_reference_date",
                    )
                }
                for item in frame_group.drop(columns="geometry").to_dict("records")
            ]
            geometries = list(frame_group.geometry)
            dates = sorted(
                {
                    item["source_reference_date"]
                    for item in records
                    if item.get("source_reference_date")
                }
            )
            reference_date = dates[0] if len(dates) == 1 else None
            reference_date_status = (
                "single_source_reference_date"
                if len(dates) == 1
                else "mixed_or_missing_feature_dates_preserved"
                if dates
                else DateMatch.UNKNOWN_DATE
            )
            descriptor = _build_constraint_descriptor(
                municipality_code=municipality_code,
                boundary_union=boundary_union,
                boundary_area=boundary_area,
                source_id=layer_source_id,
                constraint_source_id=layer_source_id,
                constraint_layer_id=layer_key,
                constraint_family=family,
                constraint_layer_name=items[0]["constraint_layer_name"],
                provider=items[0]["provider"],
                legal_status=legal_status,
                designation_status=items[0].get("designation_status"),
                construction_effect=items[0].get("construction_effect"),
                legal_basis=items[0]["legal_basis"],
                coverage_semantics=coverage_semantics,
                coverage_scope=items[0]["coverage_scope"],
                license_text="local workspace adapter; retain original source rights",
                limitations=items[0]["limitations"],
                source_reference=items[0]["source_reference"],
                source_url=items[0]["source_url"],
                source_reference_date=reference_date,
                reference_date_status=reference_date_status,
                raw_count=len(items),
                date_filtered=0,
                records=records,
                geometries=geometries,
                issues=issues,
                temporal_basis="local_adapter_feature_dates",
                source_date_known=bool(dates)
                and all(item.get("source_reference_date") for item in records),
            )
            descriptors.append(descriptor)
            total_accepted_layer += int(descriptor.get("accepted_feature_count") or 0)
        source_records.append(
            {
                "source_id": layer_source_id,
                "provider": "local documented constraint adapter",
                "family": "constraint_local_adapter",
                "url": f"local-adapter+sha256:{digest}",
                "metadata_url": None,
                "sha256": digest,
                "dataset_reference_date": None,
                "reference_date_status": "local_adapter_per_feature_date",
                "version": f"local-adapter:{suffix}",
                "crs": "EPSG:5514",
                "license": "local workspace adapter; retain original source rights",
                "license_url": "",
                "limitations": "Documented local constraint adapter; no official acquisition or PDF geometry inference.",
                "status": Coverage.AVAILABLE if total_accepted_layer or raw_count == 0 else Value.VALIDATED_WITH_LIMITATIONS,
                "failure_class": None,
                "coverage_note": f"raw_features={raw_count}; accepted_features={total_accepted_layer}",
                "legal_status": None,
                "coverage_status": "available_local_adapter",
                "local_path_in_execution_only": str(path),
            }
        )
    return descriptors, source_records


def _forest_land_descriptor(
    upstream,
    *,
    municipality_code,
    boundary_union,
    boundary_area,
    issues,
):
    spec = planning_sources.source_spec("forest_land_8a")
    forest_layer_name = spec.get("constraint_name") or "Lesní pozemky (registrovaná kategorie 10)"
    parcels = upstream["parcels"]
    parcel_status = upstream["parcel_data_status"]
    attribute_status = upstream.get("parcel_attribute_classification_status", Coverage.UNAVAILABLE)
    land_category_status = upstream.get("land_category_data_status", Coverage.UNAVAILABLE)
    inventory_complete = (
        parcel_status == Coverage.COMPLETE
        and attribute_status == Coverage.COMPLETE
        and land_category_status == Coverage.COMPLETE
    )
    coverage_semantics = (
        "complete_cadastral_inventory"
        if inventory_complete
        else "upstream_cadastral_inventory_partial"
    )
    source_reference_date = None
    reference_date_status = "phase8a_field_level_reference_dates"
    base = {
        "municipality_code": str(municipality_code),
        "constraint_source_id": "forest_land_8a",
        "constraint_layer_id": "forest_land",
        "constraint_family": "forest",
        "constraint_layer_name": forest_layer_name,
        "provider": spec["provider"],
        "legal_status": spec["legal_status"],
        "designation_status": spec.get("designation_status"),
        "construction_effect": spec.get(
            "construction_effect", "not_determined_by_overlay"
        ),
        "legal_basis": spec["legal_basis"],
        "coverage_semantics": coverage_semantics,
        "spatial_coverage_complete": inventory_complete,
        "inventory_complete": False,
        "spatial_coverage_status": Coverage.UNAVAILABLE,
        "coverage_scope": spec["coverage_scope"],
        "source_id": "forest_land_8a",
        "source_reference": "phase8a://parcels.parquet?land_category_code=10",
        "source_url": "phase8a://parcels.parquet?land_category_code=10",
        "source_reference_date": source_reference_date,
        "reference_date_status": reference_date_status,
        "temporal_basis": "phase8a_parcel_reference_dates",
        "source_date_known": False,
        "classification_status": None,
        "classification_effective_from": None,
        "crs": "EPSG:5514",
        "raw_feature_count": None,
        "accepted_feature_count": 0,
        "excluded_feature_count": None,
        "duplicate_quarantined_count": 0,
        "date_filtered_count": 0,
        "repaired_geometry_count": 0,
        "municipality_feature_count": 0,
        "municipality_covered_area_m2": None,
        "coverage_status": Coverage.UNAVAILABLE,
        "absence_semantics": _absence_semantics("unavailable", coverage_semantics),
        "absence_authoritative": False,
        "numeric_known": False,
        "source_status": Coverage.UNAVAILABLE,
        "failure_class": None,
        "status": Value.UNAVAILABLE,
        "complete": False,
        "license": spec["license"],
        "limitations": spec["limitations"],
        "features": gpd.GeoDataFrame(
            columns=["geometry"], geometry="geometry", crs=METRIC_CRS
        ),
    }
    if parcel_status == Coverage.UNAVAILABLE:
        return base
    if parcels.empty or "land_category_code" not in parcels:
        forest = parcels.iloc[0:0].copy()
    else:
        categories = parcels["land_category_code"].astype(str)
        forest = parcels.loc[categories == "10"].copy()
    records, geometries, forest_dates = [], [], set()
    for index, row in forest.iterrows():
        parcel_id = str(row.get("parcel_id") or "")
        props = {
            "parcel_id": parcel_id,
            "land_category_code": str(row.get("land_category_code") or ""),
            "cadastral_code": str(row.get("cadastral_code") or ""),
            "category_status": row.get("category_status"),
        }
        reference_date = _plain(row.get("reference_date"))
        if reference_date:
            forest_dates.add(str(reference_date))
        records.append(
            {
                "constraint_feature_key": parcel_id or f"forest_parcel_{index}",
                "source_feature_id": parcel_id,
                "source_properties_json": _json_props(props),
                "source_reference_date": reference_date,
            }
        )
        geometries.append(row.geometry)
    territory_dates = str((upstream.get("territory_row") or {}).get("source_reference_dates") or "")
    source_date_known = bool(forest_dates) or (
        parcel_status == Coverage.COMPLETE and territory_dates and "unknown" not in territory_dates.lower()
    )
    descriptor = _build_constraint_descriptor(
        municipality_code=municipality_code,
        boundary_union=boundary_union,
        boundary_area=boundary_area,
        source_id="forest_land_8a",
        constraint_source_id="forest_land_8a",
        constraint_layer_id="forest_land",
        constraint_family="forest",
        constraint_layer_name=forest_layer_name,
        provider=spec["provider"],
        legal_status=spec["legal_status"],
        designation_status=spec.get("designation_status"),
        construction_effect=spec.get("construction_effect"),
        legal_basis=spec["legal_basis"],
        coverage_semantics=coverage_semantics,
        coverage_scope=spec["coverage_scope"],
        license_text=spec["license"],
        limitations=spec["limitations"],
        source_reference=base["source_reference"],
        source_url=base["source_url"],
        source_reference_date=None,
        reference_date_status="phase8a_field_level_reference_dates",
        raw_count=len(forest),
        date_filtered=0,
        records=records,
        geometries=geometries,
        issues=issues,
        temporal_basis="phase8a_parcel_reference_dates",
        source_date_known=source_date_known,
    )
    if not inventory_complete:
        descriptor["inventory_complete"] = False
        descriptor["complete"] = False
        descriptor["absence_authoritative"] = False
        descriptor["coverage_status"] = LayerCoverage.PARTIAL_INVENTORY
        descriptor["absence_semantics"] = _absence_semantics(
            LayerCoverage.PARTIAL_INVENTORY, "upstream_cadastral_inventory_partial"
        )
        descriptor["source_status"] = Coverage.PARTIAL
        descriptor["status"] = Value.VALIDATED_WITH_LIMITATIONS
        descriptor["spatial_coverage_status"] = "partial_inventory"
        descriptor["limitations"] = (
            f"{spec['limitations']} Upstream parcel inventory/attribute completeness: "
            f"geometry={parcel_status}; attributes={attribute_status}; "
            f"land_categories={land_category_status}."
        )
        if descriptor.get("accepted_feature_count", 0) == 0:
            descriptor["numeric_known"] = False
            descriptor["municipality_covered_area_m2"] = None
            descriptor["municipality_feature_count"] = 0
    return descriptor


def _unavailable_placeholder_descriptor(
    kind,
    *,
    municipality_code,
    failure_class,
    detail,
    issues,
):
    spec = planning_sources.source_spec(kind)
    descriptor = {
        "municipality_code": str(municipality_code),
        "constraint_source_id": kind,
        "constraint_layer_id": kind,
        "constraint_family": spec["family"],
        "constraint_layer_name": spec["constraint_name"]
        if "constraint_name" in spec
        else spec.get("layer_name") or kind,
        "provider": spec["provider"],
        "legal_status": spec.get("legal_status", "unknown")
        if spec.get("legal_status") in LEGAL_STATUSES
        else "unknown",
        "designation_status": spec.get("designation_status"),
        "construction_effect": spec.get(
            "construction_effect", "not_determined_by_overlay"
        ),
        "legal_basis": spec.get("legal_basis"),
        "coverage_semantics": spec.get("coverage_semantics"),
        "spatial_coverage_complete": False,
        "inventory_complete": False,
        "spatial_coverage_status": Coverage.UNAVAILABLE,
        "coverage_scope": spec.get("coverage_scope"),
        "source_id": kind,
        "source_reference": spec.get("url"),
        "source_url": spec.get("url"),
        "source_reference_date": None,
        "reference_date_status": "not_available",
        "temporal_basis": "not_available",
        "source_date_known": False,
        "classification_status": None,
        "classification_effective_from": None,
        "crs": "EPSG:5514",
        "raw_feature_count": None,
        "accepted_feature_count": 0,
        "excluded_feature_count": None,
        "duplicate_quarantined_count": 0,
        "date_filtered_count": 0,
        "repaired_geometry_count": 0,
        "municipality_feature_count": 0,
        "municipality_covered_area_m2": None,
        "coverage_status": Coverage.UNAVAILABLE,
        "absence_semantics": _absence_semantics(
            "unavailable", spec.get("coverage_semantics")
        ),
        "absence_authoritative": False,
        "numeric_known": False,
        "source_status": Coverage.UNAVAILABLE,
        "failure_class": failure_class,
        "status": Value.UNAVAILABLE,
        "complete": False,
        "license": spec.get("license"),
        "limitations": spec.get("limitations"),
        "features": gpd.GeoDataFrame(
            columns=["geometry"], geometry="geometry", crs=METRIC_CRS
        ),
    }
    _issue(
        municipality_code,
        issues,
        "constraint_source_unavailable",
        layer=f"constraint:{kind}",
        source_id=kind,
        status=Value.VALIDATED_WITH_LIMITATIONS,
        detail=detail,
    )
    return descriptor


def _plan_family_key(value):
    text = _normalise_text(value)
    text = re.sub(r"^uzemni_plan_", "", text)
    return text.strip("_")


def _document_completeness(row):
    if not row.get("is_land_use_plan"):
        return "non_plan_document"
    if row.get("is_amendment"):
        return "amendment_fragment"
    return "full_plan"


def _metadata_compare_value(value):
    if value is None:
        return ""
    try:
        if bool(pd.isna(value)) and not isinstance(value, (list, tuple, dict)):
            return ""
    except (TypeError, ValueError):
        pass
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, bool):
        return "true" if value else "false"
    text = str(value).strip()
    if text.lower() in {"nan", "none", "<na>"}:
        return ""
    return text


def _local_document_metadata_conflicts(group):
    """Return document-level metadata fields whose values differ across features."""
    specs = (
        ("plan_id", lambda row: row.get("plan_id")),
        ("plan_name", lambda row: row.get("plan_name")),
        (
            "claimed_plan_status",
            lambda row: row.get("claimed_plan_status") or row.get("plan_status"),
        ),
        ("effective_date", lambda row: row.get("effective_date")),
        ("valid_to", lambda row: row.get("valid_to")),
        ("is_amendment", lambda row: row.get("is_amendment")),
        ("amendment_number", lambda row: row.get("amendment_number")),
        ("supersedes_plan_id", lambda row: row.get("supersedes_plan_id")),
        (
            "territorial_coverage_code",
            lambda row: row.get("territorial_coverage_code"),
        ),
    )
    conflicts = {}
    for field, getter in specs:
        values = sorted(
            {
                _metadata_compare_value(getter(row))
                for _, row in group.iterrows()
            }
        )
        if len(values) > 1:
            conflicts[field] = values
    return conflicts


def _local_document_conflicts_by_key(raw_frame):
    conflicts = {}
    if raw_frame is None or raw_frame.empty:
        return conflicts
    for document_key, group in raw_frame.groupby("local_document_key", dropna=False):
        doc_conflicts = _local_document_metadata_conflicts(group)
        if doc_conflicts:
            conflicts[str(document_key)] = doc_conflicts
    return conflicts


def _document_superseder_invalid_reason(row, as_of):
    """Reason a resolved document may not supersede another plan, or None if valid."""
    if not row.get("is_land_use_plan"):
        return "not_land_use_plan"
    resolution_status = str(row.get("resolution_status") or "")
    plan_status = str(row.get("plan_status") or "")
    if resolution_status == "conflict_unresolved_excluded" or plan_status in {
        "conflict_unresolved_excluded",
        "effective_conflict_unresolved",
    }:
        return "conflict_unresolved"
    if str(row.get("local_inventory_status") or "") == "rejected":
        return "rejected_local_inventory"
    if row.get("status") == Value.REJECTED:
        return "rejected_document"
    claimed_raw = (
        row.get("official_plan_status")
        or row.get("_claimed_status")
        or row.get("plan_status")
        or ""
    )
    claimed = _normalise_plan_status(claimed_raw)
    if claimed is None:
        claimed_text = _normalise_text(claimed_raw)
        if claimed_text in {
            "date_unknown",
            "effective_date_unknown",
            PlanStatus.NOT_YET_EFFECTIVE,
            "expired_validity",
            "status_unknown",
            "issued_study",
            "proposal",
        }:
            return claimed_text
        return f"status_not_effective:{claimed_raw}"
    if claimed != PlanStatus.EFFECTIVE:
        return f"status_{claimed}"
    effective_date = row.get("effective_date")
    if effective_date is None:
        return "effective_date_missing"
    if str(effective_date) > as_of.isoformat():
        return PlanStatus.NOT_YET_EFFECTIVE
    valid_to = row.get("valid_to")
    if valid_to is not None and str(valid_to) != "" and str(valid_to) < as_of.isoformat():
        return "expired_validity"
    return None


def _local_plan_document_rows(
    raw_normalized,
    accepted,
    source_record,
    *,
    raw_count,
    accepted_count,
    as_of,
    municipality,
    issues,
):
    if raw_normalized is None or raw_normalized.empty:
        return []
    accepted_doc_counts = Counter(
        str(value)
        for value in accepted.get("local_document_key", pd.Series(dtype=object)).tolist()
    ) if not accepted.empty else Counter()
    rows = []
    groups = raw_normalized.groupby("local_document_key", dropna=False)
    for document_key, group in groups:
        doc_key = str(document_key)
        first = group.iloc[0]
        raw_doc_count = len(group)
        accepted_doc_count = int(accepted_doc_counts.get(doc_key, 0))
        metadata_conflicts = _local_document_metadata_conflicts(group)
        claimed_status = _normalise_plan_status(first.get("claimed_plan_status")) or "unknown"
        effective_date = _metadata_compare_value(first.get("effective_date")) or None
        valid_to = _metadata_compare_value(first.get("valid_to")) or None
        if metadata_conflicts:
            claimed_lifecycle = "conflict_unresolved_excluded"
        elif claimed_status == PlanStatus.EFFECTIVE:
            if effective_date is None:
                claimed_lifecycle = "effective_date_unknown"
            elif effective_date > as_of.isoformat():
                claimed_lifecycle = PlanStatus.NOT_YET_EFFECTIVE
            elif valid_to is not None and valid_to < as_of.isoformat():
                claimed_lifecycle = "expired_validity"
            else:
                claimed_lifecycle = PlanStatus.EFFECTIVE
        elif claimed_status in {PlanStatus.DRAFT, PlanStatus.SUPERSEDED, PlanStatus.REPEALED, PlanStatus.STUDY}:
            claimed_lifecycle = claimed_status
        else:
            claimed_lifecycle = "status_unknown"
        is_amendment = bool(group["is_amendment"].any())
        document_completeness = (
            "amendment_fragment" if is_amendment else "full_plan"
        )
        if metadata_conflicts:
            geometry_availability = "conflict_unresolved_excluded"
            local_inventory_status = (
                "rejected" if accepted_doc_count == 0 else Coverage.PARTIAL
            )
        elif accepted_doc_count == 0 and raw_doc_count > 0:
            geometry_availability = "rejected_or_unavailable_local_adapter"
            local_inventory_status = "rejected"
        elif accepted_doc_count < raw_doc_count:
            geometry_availability = "available_local_adapter_partial"
            local_inventory_status = Coverage.PARTIAL
        else:
            geometry_availability = "available_local_adapter"
            local_inventory_status = Coverage.COMPLETE
        source_reference = str(first.get("source_reference") or source_record["url"])
        source_url = str(first.get("source_url") or "")
        limitations = (
            "Local documented planning adapter geometry; explicit plan status and "
            "effective date required; draft/superseded/non-effective features are "
            "retained in the inventory but excluded from effective spatial analysis."
        )
        if local_inventory_status != Coverage.COMPLETE:
            limitations += (
                f" Local adapter inventory is {local_inventory_status}: "
                f"raw_features={raw_doc_count}; accepted_features={accepted_doc_count}."
            )
        if metadata_conflicts:
            conflict_text = "; ".join(
                f"{field}={values}" for field, values in sorted(metadata_conflicts.items())
            )
            limitations += (
                " Associated plan features disagree on document metadata "
                f"({conflict_text}); conflicting records were quarantined and the "
                "document is excluded from effective resolution."
            )
        if group["boundary_clipped"].astype(bool).any() if "boundary_clipped" in group else False:
            limitations += " One or more areas were clipped to the validated municipality boundary."
        rows.append(
            {
                "municipality_code": str(municipality["code"]),
                "municipality_name": municipality.get("name"),
                "plan_document_id": doc_key,
                "plan_id": str(first.get("plan_id") or doc_key),
                "plan_family": _plan_family_key(first.get("plan_name") or doc_key),
                "plan_name": str(first.get("plan_name") or doc_key),
                "document_name": str(first.get("plan_name") or doc_key),
                "document_type": "local_plan_adapter",
                "listing_section": "local_adapter",
                "is_land_use_plan": True,
                "is_amendment": is_amendment,
                "amendment_number": str(first.get("amendment_number") or ""),
                "issued_or_proposed": "proposed"
                if claimed_status in {PlanStatus.DRAFT, "proposal"}
                else "issued",
                "plan_status": claimed_lifecycle,
                "applicable_as_of": False,
                "effective_date": effective_date,
                "valid_from": effective_date,
                "valid_to": valid_to,
                "supersedes_plan_id": str(first.get("supersedes_plan_id") or ""),
                "territorial_coverage_code": first.get("territorial_coverage_code")
                or str(municipality["code"]),
                "territorial_coverage_name": first.get("territorial_coverage_name")
                or municipality.get("name"),
                "geometry_availability": geometry_availability,
                "machine_readable_dataset": source_record["version"],
                "regulations_status": "pending_regulation_linkage",
                "source_id": source_record["source_id"],
                "source_ids": source_record["source_id"],
                "source_reference": source_reference,
                "source_url": source_url,
                "document_url": source_url or source_reference,
                "source_reference_date": effective_date,
                "temporal_compatibility": "not_applicable_document_effective_date",
                "status": Value.VALIDATED_WITH_LIMITATIONS,
                "limitations": limitations,
                "document_completeness": document_completeness,
                "resolution_status": "conflict_unresolved_excluded"
                if metadata_conflicts
                else "local_adapter_pending_resolution",
                "official_plan_status": "",
                "official_effective_date": None,
                "superseded_by": "",
                "raw_feature_count": raw_doc_count,
                "accepted_feature_count": accepted_doc_count,
                "local_inventory_status": local_inventory_status,
                "_claimed_status": claimed_lifecycle,
                "_claimed_effective_date": effective_date,
                "_source_layer": str(first.get("source_layer_name") or ""),
            }
        )
    return rows


def _resolve_plan_documents(
    ngup_documents,
    local_documents,
    *,
    as_of,
    municipality,
    issues,
):
    code = str(municipality["code"])
    resolved = []
    local_by_id = {}
    for index, row in enumerate(local_documents):
        doc_id = str(row.get("plan_document_id") or "")
        if doc_id:
            local_by_id.setdefault(doc_id, []).append((index, row))
    used_local = set()
    ngup_rows = []
    for raw in ngup_documents:
        row = dict(raw)
        row["source_ids"] = "ngup_document_search"
        row["document_completeness"] = _document_completeness(row)
        row["resolution_status"] = "official_metadata"
        row["official_plan_status"] = row.get("plan_status")
        row["official_effective_date"] = row.get("effective_date")
        row["superseded_by"] = ""
        row["raw_feature_count"] = None
        row["accepted_feature_count"] = None
        row["local_inventory_status"] = "not_applicable"
        row["plan_family"] = _plan_family_key(row.get("plan_name") or row.get("plan_id"))
        row["_claimed_status"] = row.get("plan_status")
        row["_claimed_effective_date"] = row.get("effective_date")
        ngup_rows.append(row)
    for row in ngup_rows:
        doc_id = str(row.get("plan_document_id") or "")
        matches = local_by_id.get(doc_id) if doc_id else None
        if matches:
            local_index, local = matches[0]
            used_local.add(local_index)
            official_status = str(row.get("plan_status") or "")
            official_date = row.get("effective_date")
            local_claimed = str(local.get("_claimed_status") or "")
            local_date = local.get("effective_date")
            conflict_reasons = []
            if local_claimed and official_status and local_claimed != official_status:
                conflict_reasons.append(
                    f"status official={official_status} vs local={local_claimed}"
                )
            if local_date and official_date and local_date != official_date:
                conflict_reasons.append(
                    f"effective_date official={official_date} vs local={local_date}"
                )
            row["source_ids"] = ";".join(
                sorted({"ngup_document_search", local.get("source_id")})
            )
            if conflict_reasons:
                detail = "; ".join(conflict_reasons)
                _issue(
                    code,
                    issues,
                    "plan_document_conflict",
                    layer="plan_documents",
                    source_id="plan_documents",
                    status=Value.VALIDATED_WITH_LIMITATIONS,
                    detail=(
                        "Official NGÚP document metadata conflicts with local adapter claim; "
                        f"version excluded from effective analysis ({detail})"
                    ),
                    affected_count=1,
                    plan_document_id=doc_id,
                    plan_id=row.get("plan_id"),
                )
                row["resolution_status"] = "conflict_unresolved_excluded"
                row["applicable_as_of"] = False
                row["geometry_availability"] = "conflict_unresolved_excluded"
                row["machine_readable_dataset"] = local.get("machine_readable_dataset")
                row["raw_feature_count"] = local.get("raw_feature_count")
                row["accepted_feature_count"] = local.get("accepted_feature_count")
                row["local_inventory_status"] = local.get("local_inventory_status")
                row["limitations"] = (
                    f"{row.get('limitations', '')} Conflict with local adapter: {detail}. "
                    "The version is excluded rather than silently promoting the local claim."
                ).strip()
                row["status"] = Value.VALIDATED_WITH_LIMITATIONS
            else:
                row["resolution_status"] = "matched_official_and_local"
                row["geometry_availability"] = local.get("geometry_availability")
                row["machine_readable_dataset"] = local.get("machine_readable_dataset")
                row["raw_feature_count"] = local.get("raw_feature_count")
                row["accepted_feature_count"] = local.get("accepted_feature_count")
                row["local_inventory_status"] = local.get("local_inventory_status")
                if row.get("effective_date") is None and local_date:
                    row["effective_date"] = local_date
                    row["valid_from"] = local_date
                    row["_claimed_effective_date"] = local_date
                row["limitations"] = (
                    f"{row.get('limitations', '')} Geometry supplied by verified local "
                    f"adapter source {local.get('source_id')}."
                ).strip()
        resolved.append(row)
    for index, local in enumerate(local_documents):
        if index in used_local:
            continue
        row = dict(local)
        resolved.append(row)
    # Resolve explicit supersedes relations and detect cycles/inversion.
    by_document = {
        str(row.get("plan_document_id")): row
        for row in resolved
        if row.get("plan_document_id")
    }
    by_plan = defaultdict(list)
    for row in resolved:
        if row.get("plan_id"):
            by_plan[str(row["plan_id"])].append(row)
    superseded_by_map = {}
    supersedes_exclusions = set()
    for row in resolved:
        target_id = str(row.get("supersedes_plan_id") or "").strip()
        if not target_id:
            continue
        target = by_document.get(target_id)
        if target is None and len(by_plan.get(target_id, [])) == 1:
            target = by_plan[target_id][0]
        if target is None:
            _issue(
                code,
                issues,
                "plan_supersedes_target_missing",
                layer="plan_documents",
                source_id=row.get("source_id") or "plan_documents",
                status=Value.VALIDATED_WITH_LIMITATIONS,
                detail=f"supersedes_plan_id {target_id!r} does not resolve to a discovered document",
                affected_count=1,
                plan_document_id=row.get("plan_document_id"),
            )
            continue
        if target is row:
            _issue(
                code,
                issues,
                "plan_supersedes_relation_invalid",
                layer="plan_documents",
                source_id="plan_documents",
                status=Value.VALIDATED_WITH_LIMITATIONS,
                detail="Document supersedes itself",
                affected_count=1,
                plan_document_id=row.get("plan_document_id"),
            )
            supersedes_exclusions.add(str(row.get("plan_document_id")))
            continue
        superseder_invalid_reason = _document_superseder_invalid_reason(row, as_of)
        if superseder_invalid_reason is not None:
            _issue(
                code,
                issues,
                "plan_supersedes_source_not_effective",
                layer="plan_documents",
                source_id=row.get("source_id") or "plan_documents",
                status=Value.VALIDATED_WITH_LIMITATIONS,
                detail=(
                    f"Document {row.get('plan_document_id')!r} cannot supersede "
                    f"{target_id!r}: {superseder_invalid_reason}; target preservation "
                    "applied and relation ignored"
                ),
                affected_count=1,
                plan_document_id=row.get("plan_document_id"),
                supersedes_plan_id=target_id,
            )
            continue
        source_date = row.get("effective_date")
        target_date = target.get("effective_date")
        if source_date is None or (target_date and source_date < target_date):
            _issue(
                code,
                issues,
                "plan_supersedes_relation_invalid",
                layer="plan_documents",
                source_id="plan_documents",
                status=Value.VALIDATED_WITH_LIMITATIONS,
                detail=(
                    "Superseding document lacks a valid later effective date than its target; "
                    "version excluded from effective analysis"
                ),
                affected_count=1,
                plan_document_id=row.get("plan_document_id"),
                supersedes_plan_id=target_id,
            )
            supersedes_exclusions.add(str(row.get("plan_document_id")))
            continue
        superseded_by_map[str(target.get("plan_document_id"))] = str(
            row.get("plan_document_id")
        )
    for row in resolved:
        doc_id = str(row.get("plan_document_id") or "")
        if doc_id in supersedes_exclusions:
            row["resolution_status"] = "conflict_unresolved_excluded"
            row["applicable_as_of"] = False
            row["status"] = Value.VALIDATED_WITH_LIMITATIONS
            row["limitations"] = (
                f"{row.get('limitations', '')} Invalid supersedes relation; version excluded."
            ).strip()
        elif doc_id in superseded_by_map:
            source_doc = by_document.get(superseded_by_map[doc_id])
            source_date = source_doc.get("effective_date") if source_doc else None
            if row.get("plan_status") in {PlanStatus.EFFECTIVE, "effective_date_unknown"} and (
                source_date is None or source_date <= as_of.isoformat()
            ):
                row["plan_status"] = PlanStatus.SUPERSEDED
                row["applicable_as_of"] = False
                row["superseded_by"] = superseded_by_map[doc_id]
                row["resolution_status"] = "superseded_by_explicit_relation"
                row["limitations"] = (
                    f"{row.get('limitations', '')} Superseded by {superseded_by_map[doc_id]}."
                ).strip()
    # Family-level effective full plan and amendment resolution.
    families = defaultdict(list)
    for row in resolved:
        if row.get("is_land_use_plan"):
            families[str(row.get("plan_family") or _plan_family_key(row.get("plan_name") or row.get("plan_id")))].append(row)
    for family, rows in families.items():
        current_full = None
        candidates = []
        for row in rows:
            if row.get("is_amendment"):
                continue
            if row.get("resolution_status") == "conflict_unresolved_excluded":
                continue
            if row.get("superseded_by"):
                continue
            if _document_superseder_invalid_reason(row, as_of) is not None:
                continue
            candidates.append(row)
        if candidates:
            max_date = max(str(row.get("effective_date")) for row in candidates)
            top = [row for row in candidates if str(row.get("effective_date")) == max_date]
            if len(top) > 1:
                _issue(
                    code,
                    issues,
                    "plan_family_effective_version_conflict",
                    layer="plan_documents",
                    source_id="plan_documents",
                    status=Value.VALIDATED_WITH_LIMITATIONS,
                    detail=(
                        f"Multiple full plans in family {family!r} claim effectiveness on {max_date}; "
                        "conflicting versions excluded"
                    ),
                    affected_count=len(top),
                )
                for row in top:
                    row["resolution_status"] = "conflict_unresolved_excluded"
                    row["applicable_as_of"] = False
                    row["plan_status"] = "effective_conflict_unresolved"
                    row["status"] = Value.VALIDATED_WITH_LIMITATIONS
                    row["limitations"] = (
                        f"{row.get('limitations', '')} Same-family effective-date conflict; excluded."
                    ).strip()
            else:
                current_full = top[0]
        for row in rows:
            if row.get("resolution_status") == "conflict_unresolved_excluded":
                row["applicable_as_of"] = False
                continue
            is_amendment = bool(row.get("is_amendment"))
            claimed_status = str(
                row.get("official_plan_status")
                or row.get("_claimed_status")
                or row.get("plan_status")
                or ""
            )
            eff_date = row.get("effective_date")
            if not is_amendment:
                row_invalid_reason = _document_superseder_invalid_reason(row, as_of)
                if row is current_full:
                    row["plan_status"] = PlanStatus.EFFECTIVE
                    row["applicable_as_of"] = True
                    if row.get("resolution_status") in {
                        "official_metadata",
                        "local_adapter_pending_resolution",
                    }:
                        row["resolution_status"] = "resolved_effective_full_plan"
                    row["status"] = Value.VALIDATED_WITH_LIMITATIONS
                elif claimed_status == PlanStatus.EFFECTIVE:
                    if row_invalid_reason in {
                        "rejected_local_inventory",
                        "conflict_unresolved",
                        "rejected_document",
                    }:
                        row["plan_status"] = (
                            "conflict_unresolved_excluded"
                            if row_invalid_reason == "conflict_unresolved"
                            else "rejected_local_inventory_unresolved"
                        )
                        row["resolution_status"] = (
                            "conflict_unresolved_excluded"
                            if row_invalid_reason == "conflict_unresolved"
                            else "rejected_local_inventory_unresolved"
                        )
                        row["applicable_as_of"] = False
                    elif row_invalid_reason == "expired_validity":
                        row["plan_status"] = "expired_validity"
                        row["applicable_as_of"] = False
                    elif eff_date is None or row_invalid_reason == "effective_date_missing":
                        row["plan_status"] = "effective_date_unknown"
                        row["applicable_as_of"] = False
                    elif eff_date > as_of.isoformat() or row_invalid_reason == PlanStatus.NOT_YET_EFFECTIVE:
                        row["plan_status"] = PlanStatus.NOT_YET_EFFECTIVE
                        row["applicable_as_of"] = False
                    elif current_full is not None:
                        row["plan_status"] = PlanStatus.SUPERSEDED
                        row["applicable_as_of"] = False
                        row["superseded_by"] = str(current_full.get("plan_document_id"))
                        if row.get("resolution_status") != "superseded_by_explicit_relation":
                            row["resolution_status"] = "superseded_by_newer_full_plan"
                    else:
                        row["plan_status"] = claimed_status
                        row["applicable_as_of"] = False
                else:
                    row["applicable_as_of"] = False
            else:
                if claimed_status != PlanStatus.EFFECTIVE:
                    row["applicable_as_of"] = False
                    continue
                if row.get("superseded_by"):
                    row["plan_status"] = PlanStatus.SUPERSEDED
                    row["applicable_as_of"] = False
                    continue
                amendment_invalid_reason = _document_superseder_invalid_reason(
                    row, as_of
                )
                if amendment_invalid_reason in {
                    "rejected_local_inventory",
                    "conflict_unresolved",
                    "rejected_document",
                }:
                    row["plan_status"] = (
                        "conflict_unresolved_excluded"
                        if amendment_invalid_reason == "conflict_unresolved"
                        else "rejected_local_inventory_unresolved"
                    )
                    row["resolution_status"] = (
                        "conflict_unresolved_excluded"
                        if amendment_invalid_reason == "conflict_unresolved"
                        else "rejected_local_inventory_unresolved"
                    )
                    row["applicable_as_of"] = False
                    continue
                if eff_date is None or amendment_invalid_reason == "effective_date_missing":
                    row["plan_status"] = "effective_date_unknown"
                    row["applicable_as_of"] = False
                    continue
                if eff_date > as_of.isoformat() or amendment_invalid_reason == PlanStatus.NOT_YET_EFFECTIVE:
                    row["plan_status"] = PlanStatus.NOT_YET_EFFECTIVE
                    row["applicable_as_of"] = False
                    continue
                if amendment_invalid_reason == "expired_validity":
                    row["plan_status"] = "expired_validity"
                    row["applicable_as_of"] = False
                    continue
                if current_full is not None and eff_date < str(
                    current_full.get("effective_date")
                ):
                    row["plan_status"] = PlanStatus.SUPERSEDED
                    row["applicable_as_of"] = False
                    row["superseded_by"] = str(current_full.get("plan_document_id"))
                    if row.get("resolution_status") != "superseded_by_explicit_relation":
                        row["resolution_status"] = "superseded_by_newer_full_plan"
                    continue
                row["plan_status"] = PlanStatus.EFFECTIVE
                row["applicable_as_of"] = True
                row["resolution_status"] = (
                    "resolved_effective_amendment_fragment"
                )
                row["limitations"] = (
                    f"{row.get('limitations', '')} Unmerged amendment fragment; "
                    "it is not by itself a complete consolidated plan."
                ).strip()
                if current_full is None:
                    _issue(
                        code,
                        issues,
                        "effective_amendment_base_plan_missing",
                        layer="plan_documents",
                        source_id=row.get("source_id") or "plan_documents",
                        status=Value.VALIDATED_WITH_LIMITATIONS,
                        detail="Effective amendment fragment has no discovered effective full base plan in its family",
                        affected_count=1,
                        plan_document_id=row.get("plan_document_id"),
                    )
    # Disclose official registry metadata lag when a distinct local issued document
    # is resolved as effective while NGÚP still lists only a draft in the same family.
    for row in resolved:
        if (
            row.get("document_type") != "local_plan_adapter"
            or row.get("plan_status") != PlanStatus.EFFECTIVE
            or not row.get("applicable_as_of")
            or not row.get("is_land_use_plan")
        ):
            continue
        family = str(
            row.get("plan_family")
            or _plan_family_key(row.get("plan_name") or row.get("plan_id"))
        )
        draft_siblings = [
            other
            for other in resolved
            if other is not row
            and str(
                other.get("plan_family")
                or _plan_family_key(other.get("plan_name") or other.get("plan_id"))
            )
            == family
            and other.get("official_plan_status")
            and str(other.get("plan_status") or "").startswith(PlanStatus.DRAFT)
        ]
        if draft_siblings:
            row["limitations"] = (
                f"{row.get('limitations', '')} Official NGÚP public metadata lists a "
                "draft/proposed version in the same plan family while this distinct "
                "local documented issued document is resolved effective; identities "
                "are preserved separately and neither claim is silently promoted."
            ).strip()
            _issue(
                code,
                issues,
                "plan_family_draft_registry_metadata_lag",
                layer="plan_documents",
                source_id=row.get("source_id") or "plan_documents",
                status=Value.VALIDATED_WITH_LIMITATIONS,
                detail=(
                    "Official NGÚP public metadata lists draft/proposed version in the same "
                    "plan family; distinct local documented issued document kept separately "
                    f"with effective_date={row.get('effective_date')}"
                ),
                affected_count=len(draft_siblings),
                plan_document_id=row.get("plan_document_id"),
                plan_id=row.get("plan_id"),
            )
    # Final status and completeness fields.
    for row in resolved:
        row["plan_family"] = str(
            row.get("plan_family")
            or _plan_family_key(row.get("plan_name") or row.get("plan_id"))
        )
        row["document_completeness"] = _document_completeness(row)
        geometry_available = row.get("geometry_availability") == "available_local_adapter"
        local_complete = row.get("local_inventory_status") == Coverage.COMPLETE
        if (
            row.get("plan_status") == PlanStatus.EFFECTIVE
            and row.get("applicable_as_of")
            and geometry_available
            and local_complete
        ):
            row["status"] = Value.VALIDATED
        else:
            row["status"] = Value.VALIDATED_WITH_LIMITATIONS
        row["consolidated_plan_complete"] = bool(
            row.get("document_completeness") == "full_plan"
            and row.get("plan_status") == PlanStatus.EFFECTIVE
            and row.get("applicable_as_of")
            and geometry_available
            and local_complete
        )
    resolved.sort(
        key=lambda row: (
            str(row.get("plan_family") or ""),
            str(row.get("effective_date") or ""),
            str(row.get("plan_status") or ""),
            str(row.get("document_name") or ""),
            str(row.get("plan_document_id") or ""),
        )
    )
    return resolved


def _apply_plan_resolution(accepted, rejected_rows, plan_documents, as_of):
    documents = {
        str(row.get("plan_document_id")): row
        for row in plan_documents
        if row.get("plan_document_id")
    }
    if not accepted.empty:
        statuses, applicable, included, resolved_ids, doc_ids = [], [], [], [], []
        plan_statuses = []
        for _, row in accepted.iterrows():
            doc = documents.get(str(row.get("local_document_key") or ""))
            if doc is None:
                statuses.append("unresolved_missing_document")
                applicable.append(False)
                included.append(False)
                resolved_ids.append("")
                doc_ids.append(row.get("local_document_key"))
                plan_statuses.append(row.get("plan_status"))
                continue
            feature_claimed_raw = row.get("claimed_plan_status") or row.get("plan_status")
            feature_claimed = _normalise_plan_status(feature_claimed_raw)
            feature_date = _metadata_compare_value(row.get("effective_date")) or None
            valid_to = _metadata_compare_value(row.get("valid_to")) or None
            doc_date = _metadata_compare_value(doc.get("effective_date")) or None
            doc_valid_to = _metadata_compare_value(doc.get("valid_to")) or None
            feature_metadata_status = None
            if feature_claimed != PlanStatus.EFFECTIVE:
                feature_metadata_status = "feature_status_not_effective"
            elif (
                feature_date is not None
                and doc_date is not None
                and feature_date != doc_date
            ):
                feature_metadata_status = "feature_effective_date_conflict"
            elif (
                valid_to is not None
                and doc_valid_to is not None
                and str(valid_to) != str(doc_valid_to)
            ):
                feature_metadata_status = "feature_valid_to_conflict"
            feature_metadata_ok = feature_metadata_status is None
            resolved_ok = bool(
                feature_metadata_ok
                and doc.get("plan_status") == PlanStatus.EFFECTIVE
                and doc.get("applicable_as_of")
                and doc.get("resolution_status") != "conflict_unresolved_excluded"
                and doc.get("effective_date") is not None
                and (feature_date is None or feature_date == doc_date)
                and (valid_to is None or str(valid_to) >= as_of.isoformat())
                and (doc_valid_to is None or str(doc_valid_to) >= as_of.isoformat())
            )
            if feature_metadata_ok:
                statuses.append(doc.get("resolution_status"))
                plan_statuses.append(doc.get("plan_status"))
            else:
                statuses.append(feature_metadata_status)
                if feature_claimed not in {None, PlanStatus.EFFECTIVE}:
                    plan_statuses.append(feature_claimed)
                else:
                    plan_statuses.append("feature_metadata_conflict_unresolved")
            applicable.append(resolved_ok)
            included.append(resolved_ok)
            resolved_ids.append(statuses[-1])
            doc_ids.append(doc.get("plan_document_id"))
        accepted["plan_status"] = plan_statuses
        accepted["applicability_status"] = plan_statuses
        accepted["applicable_as_of"] = applicable
        accepted["analysis_included"] = included
        accepted["resolution_status"] = statuses
        accepted["plan_document_id"] = doc_ids
    for row in rejected_rows:
        doc = documents.get(str(row.get("local_document_key") or ""))
        row["plan_status"] = doc.get("plan_status") if doc else row.get("plan_status")
        row["applicable_as_of"] = False
        row["analysis_included"] = False
        row["resolution_status"] = (
            doc.get("resolution_status") if doc else "rejected_missing_document"
        )
        row["plan_document_id"] = (
            doc.get("plan_document_id") if doc else row.get("local_document_key")
        )
    return accepted, rejected_rows


def _citation_plan_areas(accepted, plan_documents):
    """Resolve the PDF pin from the plan inventory independently of the citation adapter."""
    documents = {row["plan_document_id"]: row for row in plan_documents}
    pins = defaultdict(set)
    areas = {}
    for _, row in accepted.iterrows():
        if not row["analysis_included"]:
            continue
        doc_id = row["plan_document_id"]
        document = documents[doc_id]
        props = json.loads(row["source_properties_json"] or "{}")
        pin = props.get("regulation_pdf_sha256")
        url = props.get("regulation_pdf_url")
        pins[doc_id].add((
            pin if isinstance(pin, str) else "",
            url if isinstance(url, str) else "",
        ))
        areas[(str(row["plan_id"]), str(row["area_id"]))] = {
            "plan_document_id": doc_id,
            "effective_date": _parse_date(document["effective_date"]),
        }
    for area in areas.values():
        candidates = pins[area["plan_document_id"]]
        if len(candidates) == 1:
            area["pdf_sha256"], area["source_url"] = next(iter(candidates))
    return areas


def _external_regulations_rows(
    regulation_records,
    source_record,
    accepted,
    plan_documents,
    as_of,
    municipality,
    issues,
):
    rows = []
    plan_lookup = {
        str(row.get("plan_id")): row
        for row in plan_documents
        if row.get("plan_id") and row.get("is_land_use_plan")
    }
    area_lookup = {
        (str(row["plan_id"]), str(row["area_id"]))
        for _, row in accepted.iterrows()
    }
    for item in regulation_records:
        plan_id = str(item.get("plan_id") or "")
        area_id = str(item.get("area_id") or "")
        regulation_id = str(item.get("regulation_id") or "")
        if not regulation_id:
            _issue(
                municipality["code"],
                issues,
                "missing_key_excluded",
                layer="local_regulations_adapter",
                source_id=source_record["source_id"],
                status=Value.REJECTED,
                detail="Regulation missing regulation_id excluded",
                affected_count=1,
            )
            continue
        limitations = []
        applicability_reasons = []
        plan = plan_lookup.get(plan_id)
        plan_effective = bool(
            plan is not None
            and plan.get("plan_status") == PlanStatus.EFFECTIVE
            and plan.get("applicable_as_of")
            and plan.get("resolution_status") != "conflict_unresolved_excluded"
        )
        orphan = False
        if not plan_id:
            applicability_reasons.append("missing_plan_scope")
            _issue(
                municipality["code"],
                issues,
                "plan_regulation_missing_plan_scope",
                layer="local_regulations_adapter",
                source_id=source_record["source_id"],
                status=Value.VALIDATED_WITH_LIMITATIONS,
                detail="Regulation has no plan_id and cannot be safely scoped to an applicable document",
                affected_count=1,
                area_id=area_id,
                regulation_id=regulation_id,
            )
            limitations.append("missing plan_id; unscoped regulation is not linked")
        elif plan is None:
            orphan = True
            applicability_reasons.append("orphan_plan_not_found")
            _issue(
                municipality["code"],
                issues,
                "plan_regulation_orphan",
                layer="local_regulations_adapter",
                source_id=source_record["source_id"],
                status=Value.VALIDATED_WITH_LIMITATIONS,
                detail="Regulation plan_id not found among resolved planning documents",
                affected_count=1,
                plan_id=plan_id,
                regulation_id=regulation_id,
            )
            limitations.append("orphan regulation: plan not found")
        elif not plan_effective:
            applicability_reasons.append(
                f"plan_not_effective_as_of:{plan.get('plan_status')}"
            )
            _issue(
                municipality["code"],
                issues,
                "plan_regulation_plan_not_effective",
                layer="local_regulations_adapter",
                source_id=source_record["source_id"],
                status=Value.VALIDATED_WITH_LIMITATIONS,
                detail="Regulation belongs to a plan version that is not effective as of the requested date",
                affected_count=1,
                plan_id=plan_id,
                regulation_id=regulation_id,
            )
            limitations.append(
                f"plan version status {plan.get('plan_status')} is not effective as of {as_of.isoformat()}"
            )
        if area_id and plan_id and (plan_id, area_id) not in area_lookup:
            orphan = True
            applicability_reasons.append("orphan_area_not_found")
            _issue(
                municipality["code"],
                issues,
                "plan_regulation_orphan",
                layer="local_regulations_adapter",
                source_id=source_record["source_id"],
                status=Value.VALIDATED_WITH_LIMITATIONS,
                detail="Regulation area_id not found among accepted plan features for the exact plan",
                affected_count=1,
                plan_id=plan_id,
                area_id=area_id,
                regulation_id=regulation_id,
            )
            limitations.append("orphan regulation: area not found in exact plan")
        date_applicability = _regulation_applicability(item, as_of)
        if date_applicability != "applicable":
            applicability_reasons.append(date_applicability)
            limitations.append(f"regulation date interval {date_applicability}")
            _issue(
                municipality["code"],
                issues,
                "plan_regulation_date_not_applicable",
                layer="local_regulations_adapter",
                source_id=source_record["source_id"],
                status=Value.VALIDATED_WITH_LIMITATIONS,
                detail=(
                    f"Regulation excluded from eligibility: {date_applicability}; "
                    f"date_status={item.get('regulation_date_status')}"
                ),
                affected_count=1,
                plan_id=plan_id,
                area_id=area_id,
                regulation_id=regulation_id,
            )
        applicable = bool(
            plan_effective
            and not orphan
            and plan_id
            and date_applicability == "applicable"
        )
        if applicable and not item.get("regulation_text"):
            limitations.append("regulation_text missing; text not fabricated")
            _issue(
                municipality["code"],
                issues,
                "plan_regulation_text_missing",
                layer="local_regulations_adapter",
                source_id=source_record["source_id"],
                status=Value.VALIDATED_WITH_LIMITATIONS,
                detail="Regulation record lacks regulation_text; preserved with limitation",
                affected_count=1,
                plan_id=plan_id,
                area_id=area_id,
                regulation_id=regulation_id,
            )
        status = Value.VALIDATED
        if (
            not applicable
            or not item.get("regulation_text")
            or item.get("residential_eligibility_status")
            not in {"explicit", "explicit_unknown"}
        ):
            status = Value.VALIDATED_WITH_LIMITATIONS
        if item.get("residential_eligibility_status") not in {
            "explicit",
            "explicit_unknown",
        }:
            limitations.append("residential eligibility unknown or unrecognised")
        rows.append(
            {
                "municipality_code": str(municipality["code"]),
                "plan_id": plan_id,
                "plan_name": plan.get("plan_name") if plan else "",
                "plan_status": plan.get("plan_status") if plan else "",
                "applicable_as_of": applicable,
                "area_id": area_id,
                "regulation_id": regulation_id,
                "regulation_name": item.get("regulation_name") or "",
                "regulation_text": item.get("regulation_text") or "",
                "regulation_type": item.get("regulation_type") or "",
                "residential_eligible": item.get("residential_eligible", "unknown"),
                "residential_eligibility_status": item.get(
                    "residential_eligibility_status", "unknown"
                ),
                "residential_eligibility_conditions": item.get(
                    "residential_eligibility_conditions", ""
                ),
                "regulation_reference": item.get("regulation_reference") or "",
                "page_reference": item.get("page_reference") or "",
                "source_reference": item.get("source_reference")
                or source_record["url"],
                "source_url": item.get("source_url") or "",
                "effective_date": item.get("effective_date"),
                "valid_to": item.get("valid_to"),
                "effective_date_raw": item.get("effective_date_raw"),
                "valid_to_raw": item.get("valid_to_raw"),
                "regulation_date_status": item.get("regulation_date_status"),
                "source_reference_date": item.get("source_reference_date"),
                "applicability_status": ";".join(applicability_reasons)
                if applicability_reasons
                or not applicable
                else "applicable",
                "status": status,
                "limitations": "; ".join(dict.fromkeys(limitations)),
            }
        )
    return rows


def _inline_regulations_rows(
    accepted, source_record, plan_documents, municipality, as_of, issues
):
    rows = []
    plan_lookup = {
        str(row.get("plan_id")): row
        for row in plan_documents
        if row.get("plan_id") and row.get("is_land_use_plan")
    }
    for _, row in accepted.iterrows():
        text = str(row.get("regulation_text") or "")
        regulation_id = str(row.get("regulation_id") or "")
        if not text and not regulation_id:
            continue
        generated = False
        if not regulation_id:
            regulation_id = f"{row['plan_id']}:{row['area_id']}:inline"
            generated = True
            _issue(
                municipality["code"],
                issues,
                "regulation_identifier_missing_generated",
                layer="local_plan_adapter",
                source_id=source_record["source_id"],
                status=Value.VALIDATED_WITH_LIMITATIONS,
                detail="Inline regulation lacked regulation_id; deterministic identifier generated",
                affected_count=1,
                plan_id=str(row["plan_id"]),
                area_id=str(row["area_id"]),
            )
        plan = plan_lookup.get(str(row["plan_id"]), {})
        plan_effective = bool(
            plan
            and plan.get("plan_status") == PlanStatus.EFFECTIVE
            and plan.get("applicable_as_of")
            and plan.get("resolution_status") != "conflict_unresolved_excluded"
        )
        valid_to = row.get("valid_to")
        date_fields = _regulation_date_fields(
            row.get("effective_date"), valid_to
        )
        item = {**row.to_dict(), **date_fields}
        date_applicability = _regulation_applicability(item, as_of)
        applicable = bool(plan_effective and date_applicability == "applicable")
        limitations = []
        if not plan_effective:
            limitations.append(
                f"plan version status {plan.get('plan_status') if plan else 'not_effective'} is not effective as of {as_of.isoformat()}"
            )
        if date_applicability != "applicable":
            limitations.append(f"regulation date interval {date_applicability}")
        if applicable and not text:
            limitations.append("regulation_text missing; text not fabricated")
            _issue(
                municipality["code"],
                issues,
                "plan_regulation_text_missing",
                layer="local_plan_adapter",
                source_id=source_record["source_id"],
                status=Value.VALIDATED_WITH_LIMITATIONS,
                detail="Inline regulation lacks regulation_text; preserved with limitation",
                affected_count=1,
                plan_id=str(row["plan_id"]),
                area_id=str(row["area_id"]),
            )
        if generated:
            limitations.append(
                "original regulation_id missing; deterministic identifier generated"
            )
        if row.get("residential_eligibility_status") not in {
            "explicit",
            "explicit_unknown",
        }:
            limitations.append("residential eligibility unknown or unrecognised")
        status = Value.VALIDATED
        if (
            not applicable
            or not text
            or generated
            or row.get("residential_eligibility_status")
            not in {"explicit", "explicit_unknown"}
        ):
            status = Value.VALIDATED_WITH_LIMITATIONS
        rows.append(
            {
                "municipality_code": str(municipality["code"]),
                "plan_id": str(row["plan_id"]),
                "plan_name": row.get("plan_name") or "",
                "plan_status": plan.get("plan_status", row.get("plan_status")),
                "applicable_as_of": applicable,
                "area_id": str(row["area_id"]),
                "regulation_id": regulation_id,
                "regulation_name": row.get("regulation_name") or "",
                "regulation_text": text,
                "regulation_type": row.get("regulation_type") or "",
                "residential_eligible": row.get("residential_eligible", "unknown"),
                "residential_eligibility_status": row.get(
                    "residential_eligibility_status", "unknown"
                ),
                "residential_eligibility_conditions": row.get(
                    "residential_eligibility_conditions", ""
                ),
                "regulation_reference": row.get("regulation_reference") or "",
                "page_reference": row.get("page_reference") or "",
                "source_reference": row.get("source_reference")
                or source_record["url"],
                "source_url": row.get("source_url") or "",
                "effective_date": date_fields["effective_date"],
                "valid_to": date_fields["valid_to"],
                "effective_date_raw": date_fields["effective_date_raw"],
                "valid_to_raw": date_fields["valid_to_raw"],
                "regulation_date_status": date_fields["regulation_date_status"],
                "source_reference_date": row.get("effective_date"),
                "applicability_status": "applicable"
                if applicable
                else ";".join(limitations or [date_applicability]),
                "status": status,
                "limitations": "; ".join(dict.fromkeys(limitations)),
            }
        )
    return rows


def _combine_regulations(external_rows, inline_rows, issues, municipality_code):
    combined = [*external_rows, *inline_rows]
    seen = Counter(
        (row["plan_id"], row["area_id"], row["regulation_id"])
        for row in combined
    )
    duplicates = {key for key, count in seen.items() if count > 1}
    if duplicates:
        count = sum(
            1
            for row in combined
            if (row["plan_id"], row["area_id"], row["regulation_id"]) in duplicates
        )
        _issue(
            municipality_code,
            issues,
            "duplicate_key_quarantined",
            layer="plan_regulations",
            source_id="plan_regulations",
            status=Value.REJECTED,
            detail="All regulations with duplicate (plan_id, area_id, regulation_id) quarantined",
            affected_count=count,
            distinct_keys=len(duplicates),
        )
    rows = [
        row
        for row in combined
        if (row["plan_id"], row["area_id"], row["regulation_id"]) not in duplicates
    ]
    rows.sort(
        key=lambda row: (
            str(row.get("plan_id") or ""),
            str(row.get("area_id") or ""),
            str(row.get("regulation_id") or ""),
        )
    )
    return rows


def _link_regulations(accepted, regulation_rows, plan_documents, municipality, issues):
    by_area = defaultdict(list)
    by_plan = defaultdict(list)
    for regulation in regulation_rows:
        plan_id = str(regulation.get("plan_id") or "")
        area_id = str(regulation.get("area_id") or "")
        if not plan_id:
            continue
        if area_id:
            by_area[(plan_id, area_id)].append(regulation)
        else:
            by_plan[plan_id].append(regulation)
    linkage = {}
    if accepted is None or accepted.empty:
        return linkage
    for _, row in accepted.iterrows():
        plan_id = str(row["plan_id"])
        area_id = str(row["area_id"])
        linkage[(plan_id, area_id)] = list(by_plan.get(plan_id, [])) + list(
            by_area.get((plan_id, area_id), [])
        )
    return linkage


def _area_regulation_fields(row, matches, accepted_row, municipality, issues):
    limitations = []
    declared_eligible = accepted_row.get("residential_eligible", "unknown")
    declared_status = accepted_row.get("residential_eligibility_status", "unknown")
    matches = list(matches or [])
    if not matches:
        regulation_status = "missing"
        _issue(
            municipality["code"],
            issues,
            "plan_regulation_missing",
            layer="local_plan_adapter",
            source_id=accepted_row.get("source_id") or "local_plan_adapter",
            status=Value.VALIDATED_WITH_LIMITATIONS,
            detail="Plan area has no regulations linked to its exact effective plan and area identifier",
            affected_count=1,
            plan_id=str(row["plan_id"]),
            area_id=str(row["area_id"]),
        )
        limitations.append("regulation missing; residential eligibility not fabricated")
        return {
            "regulation_count": 0,
            "applicable_regulation_count": 0,
            "regulation_status": regulation_status,
            "regulation_ids": "",
            "regulation_reference": "",
            "residential_eligible": "unknown",
            "residential_eligibility_status": "unverified_no_applicable_regulation",
            "declared_residential_eligible": declared_eligible,
            "declared_residential_eligibility_status": declared_status,
            "regulation_limitations": limitations,
        }
    applicable_valid = [
        regulation
        for regulation in matches
        if regulation.get("applicable_as_of")
        and regulation.get("status") == Value.VALIDATED
    ]
    any_applicable = any(regulation.get("applicable_as_of") for regulation in matches)
    if not applicable_valid:
        regulation_status = (
            "applicable_with_limitations"
            if any_applicable
            else "linked_not_applicable"
        )
        limitations.append(
            "no applicable validated regulation as of the requested date; residential eligibility left unknown"
        )
        _issue(
            municipality["code"],
            issues,
            "plan_regulation_not_applicable_as_of",
            layer="plan_regulations",
            source_id="plan_regulations",
            status=Value.VALIDATED_WITH_LIMITATIONS,
            detail="Linked regulation records are future, expired, malformed, orphan or otherwise not verified applicable",
            affected_count=1,
            plan_id=str(row["plan_id"]),
            area_id=str(row["area_id"]),
        )
        return {
            "regulation_count": len(matches),
            "applicable_regulation_count": 0,
            "regulation_status": regulation_status,
            "regulation_ids": ";".join(
                sorted({str(reg.get("regulation_id")) for reg in matches})
            ),
            "regulation_reference": ";".join(
                sorted(
                    {
                        str(reg.get("regulation_reference"))
                        for reg in matches
                        if reg.get("regulation_reference")
                    }
                )
            ),
            "residential_eligible": "unknown",
            "residential_eligibility_status": "unverified_no_applicable_regulation",
            "declared_residential_eligible": declared_eligible,
            "declared_residential_eligibility_status": declared_status,
            "regulation_limitations": limitations,
        }
    rule_values = {
        regulation.get("residential_eligible")
        for regulation in applicable_valid
        if regulation.get("residential_eligibility_status") == "explicit"
        and regulation.get("residential_eligible") in {"yes", "no", "conditional"}
    }
    eligibility = "unknown"
    eligibility_status = "regulation_eligibility_not_explicit"
    if len(rule_values) > 1:
        eligibility_status = "conflicting_regulations"
        limitations.append("conflicting residential eligibility in applicable linked regulations")
        _issue(
            municipality["code"],
            issues,
            "plan_regulation_residential_conflict",
            layer="plan_regulations",
            source_id="plan_regulations",
            status=Value.VALIDATED_WITH_LIMITATIONS,
            detail="Applicable linked regulations give conflicting residential eligibility values",
            affected_count=1,
            plan_id=str(row["plan_id"]),
            area_id=str(row["area_id"]),
        )
    elif len(rule_values) == 1:
        rule_value = next(iter(rule_values))
        declared_explicit = (
            declared_status == "explicit"
            and declared_eligible in {"yes", "no", "conditional"}
        )
        if declared_explicit and declared_eligible != rule_value:
            eligibility_status = "conflicting_area_and_regulation"
            limitations.append(
                f"area declaration {declared_eligible!r} conflicts with applicable regulation {rule_value!r}"
            )
            _issue(
                municipality["code"],
                issues,
                "plan_regulation_area_eligibility_conflict",
                layer="plan_regulations",
                source_id="plan_regulations",
                status=Value.VALIDATED_WITH_LIMITATIONS,
                detail="Area-level declared residential eligibility conflicts with applicable linked regulation",
                affected_count=1,
                plan_id=str(row["plan_id"]),
                area_id=str(row["area_id"]),
            )
        else:
            eligibility = rule_value
            eligibility_status = "explicit_from_regulation"
    else:
        limitations.append(
            "applicable regulation does not explicitly determine residential eligibility; area declaration not exposed as definitive"
        )
    regulation_limited = any(
        regulation.get("status") != Value.VALIDATED for regulation in matches
    ) or len(applicable_valid) < len(matches)
    if regulation_limited:
        limitations.append("one or more linked regulations are not verified applicable/validated")
    return {
        "regulation_count": len(matches),
        "applicable_regulation_count": len(applicable_valid),
        "regulation_status": "present_with_limitations"
        if regulation_limited
        else "present",
        "regulation_ids": ";".join(
            sorted({str(reg.get("regulation_id")) for reg in applicable_valid})
        ),
        "regulation_reference": ";".join(
            sorted(
                {
                    str(reg.get("regulation_reference"))
                    for reg in applicable_valid
                    if reg.get("regulation_reference")
                }
            )
        ),
        "residential_eligible": eligibility,
        "residential_eligibility_status": eligibility_status,
        "declared_residential_eligible": declared_eligible,
        "declared_residential_eligibility_status": declared_status,
        "regulation_limitations": limitations,
    }


def _prepare_upstream_indexes(upstream):
    for label, key in (
        ("parcels", "parcels"),
        ("building_points", "building_points"),
        ("building_footprints", "building_footprints"),
    ):
        frame = upstream.get(key)
        if frame is None or frame.empty:
            upstream[f"_{label}_geoms"] = None
            upstream[f"_{label}_tree"] = None
        else:
            geometries = frame.geometry.to_numpy()
            upstream[f"_{label}_geoms"] = geometries
            upstream[f"_{label}_tree"] = STRtree(geometries)
    return upstream


def _descriptor_union_geometry(descriptor):
    if "_union_geometry" in descriptor:
        return descriptor["_union_geometry"]
    features = descriptor.get("features")
    if features is None or features.empty:
        descriptor["_union_geometry"] = None
        descriptor["_feature_tree"] = None
        return None
    geometries = features.geometry.to_numpy()
    descriptor["_union_geometry"] = shapely.union_all(geometries)
    descriptor["_feature_tree"] = STRtree(geometries)
    return descriptor["_union_geometry"]


def _combined_for_descriptors(area_geom, selected):
    if not selected:
        return None
    cache = selected[0].setdefault("_combined_union_cache", {})
    key = tuple(sorted(id(descriptor) for descriptor in selected))
    if key not in cache:
        geometries = []
        for descriptor in selected:
            union = _descriptor_union_geometry(descriptor)
            if union is not None and not union.is_empty:
                geometries.append(union)
        cache[key] = shapely.union_all(geometries) if geometries else None
    combined_union = cache[key]
    if combined_union is None or combined_union.is_empty:
        return 0.0
    return float(area_geom.intersection(combined_union).area)


def _category_coverage_status(all_descriptors, numeric_descriptors):
    if not all_descriptors:
        return "not_configured"
    if not numeric_descriptors:
        return Coverage.UNAVAILABLE
    if len(numeric_descriptors) < len(all_descriptors):
        return Coverage.PARTIAL
    if all(_descriptor_policy(item)["complete"] for item in numeric_descriptors):
        return Coverage.COMPLETE
    return Coverage.PARTIAL


def _finish_constraint_intersections(
    area_geom,
    *,
    area_row,
    descriptors,
    effective_date,
    municipality_code,
):
    total_area = float(area_geom.area)
    rows = []
    numeric = []
    for descriptor in sorted(
        descriptors,
        key=lambda item: (
            str(item.get("constraint_source_id") or ""),
            str(item.get("constraint_layer_id") or ""),
            str(item.get("legal_status") or ""),
            str(item.get("constraint_descriptor_id") or ""),
        ),
    ):
        temporal = _temporal_summary(
            {
                "plan": effective_date,
                "constraint": descriptor.get("source_reference_date"),
            }
        )
        policy = _descriptor_policy(descriptor)
        base_row = {
            "municipality_code": str(municipality_code),
            "plan_id": area_row.get("plan_id"),
            "area_id": area_row.get("area_id"),
            "area_name": area_row.get("area_name"),
            "analysis_included": True,
            "constraint_descriptor_id": descriptor.get("constraint_descriptor_id"),
            "constraint_source_id": descriptor.get("constraint_source_id"),
            "constraint_layer_id": descriptor.get("constraint_layer_id"),
            "constraint_family": descriptor.get("constraint_family"),
            "constraint_layer_name": descriptor.get("constraint_layer_name"),
            "legal_status": descriptor.get("legal_status"),
            "designation_status": descriptor.get("designation_status"),
            "construction_effect": descriptor.get("construction_effect"),
            "legal_basis": descriptor.get("legal_basis"),
            "coverage_semantics": descriptor.get("coverage_semantics"),
            "constraint_coverage_status": descriptor.get("coverage_status"),
            "constraint_source_status": descriptor.get("source_status"),
            "constraint_accepted_feature_count": descriptor.get(
                "accepted_feature_count"
            ),
            "intersection_area_m2": None,
            "intersection_area_ha": None,
            "area_pct": None,
            "constraint_covered_area_m2": descriptor.get(
                "municipality_covered_area_m2"
            ),
            "intersecting_feature_count": None,
            "source_reference_date": descriptor.get("source_reference_date"),
            "source_reference_dates": temporal["text"],
            "temporal_compatibility": temporal["status"],
            "comparison_status": "constraint_source_unavailable",
            "status": Value.UNAVAILABLE,
            "limitations": descriptor.get("limitations"),
        }
        if not policy["numeric_known"]:
            if policy["mode"] == "rejected_geometry":
                base_row["comparison_status"] = "constraint_source_geometry_rejected"
                base_row["status"] = Value.REJECTED
            elif policy["mode"] == "partial_no_accepted_geometry":
                base_row["comparison_status"] = (
                    "constraint_source_partial_no_accepted_geometry"
                )
                base_row["status"] = Value.UNAVAILABLE
            else:
                base_row["comparison_status"] = "constraint_source_unavailable"
                base_row["status"] = Value.UNAVAILABLE
            rows.append(base_row)
            continue
        features = descriptor.get("features")
        layer_union = _descriptor_union_geometry(descriptor)
        if features is None or features.empty or layer_union is None or layer_union.is_empty:
            intersection_area = 0.0
            intersecting_count = 0
        else:
            intersection_area = float(area_geom.intersection(layer_union).area)
            if intersection_area < 0:
                intersection_area = 0.0
            intersecting_count = 0
            tree = descriptor.get("_feature_tree")
            geometries = list(features.geometry)
            indices = (
                tree.query(area_geom, predicate="intersects")
                if tree is not None
                else range(len(geometries))
            )
            for feature_index in indices:
                geometry = geometries[int(feature_index)]
                if geometry is None or geometry.is_empty:
                    continue
                if float(geometry.intersection(area_geom).area) > SLIVER_M2:
                    intersecting_count += 1
        mode = policy["mode"]
        if mode == "verified_absent":
            comparison_status = "verified_absent_in_source"
        elif mode == "declared_no_overlap":
            comparison_status = "no_overlap_in_declared_layer_not_verified_absence"
        elif mode == "unverified_no_overlap_lower_bound":
            comparison_status = "no_overlap_in_unverified_local_coverage"
        elif mode in {"partial_lower_bound", "unverified_overlap_lower_bound"}:
            comparison_status = (
                "partial_observed_lower_bound_overlap"
                if intersection_area > 0
                else "partial_observed_lower_bound_no_overlap"
            )
        elif intersection_area > 0:
            comparison_status = "constraint_overlap"
        else:
            comparison_status = "no_overlap_in_available_source"
        temporal_ok = temporal["status"] == DateMatch.SAME_DATE
        if not policy["complete"] or not temporal_ok or descriptor.get(
            "repaired_geometry_count"
        ):
            status = Value.VALIDATED_WITH_LIMITATIONS
        elif mode in {"verified_absent", "observed_overlap"}:
            status = Value.VALIDATED
        else:
            status = Value.VALIDATED_WITH_LIMITATIONS
        base_row.update(
            {
                "intersection_area_m2": intersection_area,
                "intersection_area_ha": intersection_area / HECTARE,
                "area_pct": 100.0 * intersection_area / total_area if total_area else None,
                "intersecting_feature_count": intersecting_count,
                "comparison_status": comparison_status,
                "status": status,
            }
        )
        rows.append(base_row)
        numeric.append((intersection_area, descriptor))
    numeric_descriptors = [
        descriptor
        for descriptor in descriptors
        if _descriptor_policy(descriptor)["numeric_known"]
    ]
    unavailable_count = len(descriptors) - len(numeric_descriptors)
    partial_count = sum(
        1
        for descriptor in numeric_descriptors
        if not _descriptor_policy(descriptor)["complete"]
    )
    available_count = len(numeric_descriptors)
    verified_absent_count = sum(
        1
        for descriptor in descriptors
        if descriptor.get("coverage_status") == LayerCoverage.VERIFIED_ABSENT
        and _descriptor_policy(descriptor)["absence_authoritative"]
    )
    overlap_count = sum(1 for area, _ in numeric if area is not None and area > 0)
    combined_area = (
        _combined_for_descriptors(area_geom, numeric_descriptors)
        if numeric_descriptors
        else None
    )
    category_areas = {}
    category_statuses = {}
    for category in (
        "legally_binding",
        "advisory",
        "potentially_limiting",
        "analytical",
        "unknown",
    ):
        all_category = [
            descriptor
            for descriptor in descriptors
            if descriptor.get("legal_status") == category
        ]
        numeric_category = [
            descriptor
            for descriptor in numeric_descriptors
            if descriptor.get("legal_status") == category
        ]
        category_areas[category] = _combined_for_descriptors(
            area_geom, numeric_category
        )
        category_statuses[category] = _category_coverage_status(
            all_category, numeric_category
        )
    numeric_areas = [value for value, _ in numeric if value is not None]
    individual_sum = float(sum(numeric_areas)) if numeric_areas else None
    double_count = (
        max(0.0, individual_sum - combined_area)
        if individual_sum is not None and combined_area is not None
        else None
    )
    if not descriptors or available_count == 0:
        coverage_status = Coverage.UNAVAILABLE
    elif unavailable_count > 0 or partial_count > 0:
        coverage_status = "partial_sources_unavailable_or_limited"
    else:
        coverage_status = Coverage.COMPLETE
    return rows, {
        "required_count": len(descriptors),
        "available_count": available_count,
        "unavailable_count": unavailable_count,
        "partial_count": partial_count,
        "verified_absent_count": verified_absent_count,
        "overlap_count": overlap_count,
        "coverage_status": coverage_status,
        "individual_sum": individual_sum,
        "combined_area": combined_area,
        "combined_legally_binding": category_areas["legally_binding"],
        "combined_advisory": category_areas["advisory"],
        "combined_potentially_limiting": category_areas["potentially_limiting"],
        "combined_analytical": category_areas["analytical"],
        "combined_unknown": category_areas["unknown"],
        "category_statuses": category_statuses,
        "double_count": double_count,
    }


def _parcel_metrics_for_area(
    area_geom,
    area_row,
    parcels,
    upstream,
    municipality_code,
):
    rows = []
    status = upstream["parcel_data_status"]
    if status == Value.UNAVAILABLE:
        return rows, {
            "parcel_intersection_area_m2": None,
            "parcel_intersection_coverage_pct": None,
            "intersecting_parcel_count": None,
            "forest_parcel_intersection_area_m2": None,
            "forest_parcel_count": None,
            "parcel_temporal_status": DateMatch.UNKNOWN_DATE,
            "parcel_limitations": ["phase 8A parcel geometry unavailable"],
        }
    if parcels is None or parcels.empty:
        return rows, {
            "parcel_intersection_area_m2": 0.0,
            "parcel_intersection_coverage_pct": 0.0,
            "intersecting_parcel_count": 0,
            "forest_parcel_intersection_area_m2": 0.0,
            "forest_parcel_count": 0,
            "parcel_temporal_status": DateMatch.UNKNOWN_DATE,
            "parcel_limitations": ["phase 8A parcel geometry layer is empty"],
        }
    total_area = float(area_geom.area)
    intersections = []
    forest_intersections = []
    parcel_dates = set()
    parcel_map = {}
    tree = upstream.get("_parcels_tree")
    if tree is not None:
        candidate_positions = sorted(int(value) for value in tree.query(area_geom, predicate="intersects"))
    else:
        candidate_positions = list(range(len(parcels)))
    for position in candidate_positions:
        row = parcels.iloc[position]
        parcel_geom = row.geometry
        if parcel_geom is None or parcel_geom.is_empty:
            continue
        if not area_geom.intersects(parcel_geom):
            continue
        intersection = area_geom.intersection(parcel_geom)
        intersection_area = float(intersection.area)
        if intersection_area <= SLIVER_M2:
            continue
        parcel_id = str(row.get("parcel_id") or "")
        category_code = str(row.get("land_category_code") or "")
        parcel_geom_area = float(row.get("geometry_area_m2") or parcel_geom.area)
        reference_date = _plain(row.get("reference_date"))
        if reference_date:
            parcel_dates.add(str(reference_date))
        temporal = _temporal_summary(
            {"plan": area_row.get("effective_date"), "parcel": reference_date}
        )
        row_status = Value.VALIDATED
        if status != Coverage.COMPLETE or temporal["status"] != DateMatch.SAME_DATE:
            row_status = Value.VALIDATED_WITH_LIMITATIONS
        parcel_map[parcel_id] = {
            "parcel_id": parcel_id,
            "cadastral_code": str(row.get("cadastral_code") or ""),
            "category_code": category_code,
            "category_name": row.get("land_category_name")
            or row.get("category_name")
            or "",
            "category_status": row.get("category_status"),
            "parcel_declared_area_m2": row.get("declared_area_m2"),
            "parcel_geometry_area_m2": parcel_geom_area,
            "intersection_area_m2": intersection_area,
            "share_of_area_pct": 100.0 * intersection_area / total_area
            if total_area
            else None,
            "share_of_parcel_pct": 100.0 * intersection_area / parcel_geom_area
            if parcel_geom_area
            else None,
            "parcel_inventory_status": status,
            "source_reference_date": reference_date,
            "source_reference_dates": temporal["text"],
            "temporal_compatibility": temporal["status"],
            "status": row_status,
        }
        intersections.append(intersection)
        if category_code == "10":
            forest_intersections.append(intersection)
    for parcel_id, row in sorted(parcel_map.items()):
        rows.append(
            {
                "municipality_code": str(municipality_code),
                "plan_id": area_row.get("plan_id"),
                "area_id": area_row.get("area_id"),
                "area_name": area_row.get("area_name"),
                **row,
            }
        )
    dissolved = (
        float(shapely.union_all(intersections).area) if intersections else 0.0
    )
    forest_area = (
        float(shapely.union_all(forest_intersections).area)
        if forest_intersections
        else 0.0
    )
    temporal_status = _temporal_summary(
        {
            "plan": area_row.get("effective_date"),
            **{f"parcel_{value}": value for value in sorted(parcel_dates)},
        }
    )["status"]
    return rows, {
        "parcel_intersection_area_m2": dissolved,
        "parcel_intersection_coverage_pct": 100.0 * dissolved / total_area
        if total_area
        else None,
        "intersecting_parcel_count": len(intersections),
        "forest_parcel_intersection_area_m2": forest_area,
        "forest_parcel_count": len(forest_intersections),
        "parcel_temporal_status": temporal_status,
        "parcel_limitations": (
            [] if status == Coverage.COMPLETE else ["phase 8A parcel inventory is partial"]
        ),
    }


def _building_metrics_for_area(
    area_geom,
    area_row,
    building_points,
    building_footprints,
    upstream,
    municipality_code,
):
    rows = []
    point_status = upstream.get("point_data_status", Coverage.UNAVAILABLE)
    footprint_status = upstream.get("footprint_data_status", Coverage.UNAVAILABLE)
    if point_status == Coverage.UNAVAILABLE and footprint_status == Coverage.UNAVAILABLE:
        return rows, {
            "occupied_footprint_area_m2": None,
            "occupied_footprint_building_count": None,
            "occupied_footprint_coverage_pct": None,
            "registered_building_point_count": None,
            "point_data_status": point_status,
            "building_intersection_status": Coverage.UNAVAILABLE,
            "footprint_data_status": footprint_status,
            "building_limitations": [
                "phase 8A VFR building points and mapped footprints are unavailable"
            ],
        }
    total_area = float(area_geom.area)
    point_ids = {}
    if (
        point_status != Coverage.UNAVAILABLE
        and building_points is not None
        and not building_points.empty
    ):
        point_tree = upstream.get("_building_points_tree")
        positions = (
            sorted(int(value) for value in point_tree.query(area_geom, predicate="intersects"))
            if point_tree is not None
            else list(range(len(building_points)))
        )
        for position in positions:
            row = building_points.iloc[position]
            point = row.geometry
            if point is None or point.is_empty:
                continue
            if area_geom.intersects(point):
                building_id = str(row.get("building_id") or "")
                point_ids[building_id] = row
    footprint_ids = {}
    footprint_intersections = []
    if (
        footprint_status != Coverage.UNAVAILABLE
        and building_footprints is not None
        and not building_footprints.empty
    ):
        footprint_tree = upstream.get("_building_footprints_tree")
        positions = (
            sorted(
                int(value)
                for value in footprint_tree.query(area_geom, predicate="intersects")
            )
            if footprint_tree is not None
            else list(range(len(building_footprints)))
        )
        for position in positions:
            row = building_footprints.iloc[position]
            footprint = row.geometry
            if footprint is None or footprint.is_empty:
                continue
            if not area_geom.intersects(footprint):
                continue
            intersection = area_geom.intersection(footprint)
            intersection_area = float(intersection.area)
            if intersection_area <= SLIVER_M2:
                continue
            building_id = str(row.get("building_id") or "")
            footprint_ids[building_id] = (row, intersection_area)
            footprint_intersections.append(intersection)
    if footprint_status == Coverage.UNAVAILABLE:
        occupied_area = None
        occupied_count = None
    else:
        occupied_area = (
            float(shapely.union_all(footprint_intersections).area)
            if footprint_intersections
            else 0.0
        )
        occupied_count = len(footprint_ids)
    for building_id in sorted(set(point_ids) | set(footprint_ids)):
        point_row = point_ids.get(building_id)
        footprint_info = footprint_ids.get(building_id)
        base_row = point_row if point_row is not None else footprint_info[0]
        point_inside = point_row is not None
        footprint_area = footprint_info[1] if footprint_info else None
        registered_footprint = _plain(base_row.get("registered_footprint_area_m2"))
        if point_inside and footprint_info:
            occupancy_status = "point_inside_and_footprint_overlap"
        elif footprint_info:
            occupancy_status = "footprint_overlap"
        elif footprint_status == Coverage.UNAVAILABLE:
            occupancy_status = "point_inside_footprint_unavailable"
        else:
            occupancy_status = "point_inside_footprint_missing"
        reference_date = _plain(base_row.get("reference_date"))
        temporal = _temporal_summary(
            {"plan": area_row.get("effective_date"), "building": reference_date}
        )
        row_status = Value.VALIDATED
        if (
            footprint_status != Coverage.COMPLETE
            or point_status not in {Coverage.AVAILABLE, Coverage.COMPLETE}
            or not footprint_info
            or temporal["status"] != DateMatch.SAME_DATE
        ):
            row_status = Value.VALIDATED_WITH_LIMITATIONS
        rows.append(
            {
                "municipality_code": str(municipality_code),
                "plan_id": area_row.get("plan_id"),
                "area_id": area_row.get("area_id"),
                "area_name": area_row.get("area_name"),
                "building_id": building_id,
                "building_part_code": base_row.get("building_part_code"),
                "residential_type": base_row.get("residential_type"),
                "building_use": base_row.get("building_use"),
                "building_point_inside": point_inside,
                "footprint_intersection_area_m2": footprint_area,
                "registered_footprint_area_m2": registered_footprint,
                "occupancy_status": occupancy_status,
                "source_reference_date": reference_date,
                "source_reference_dates": temporal["text"],
                "temporal_compatibility": temporal["status"],
                "status": row_status,
            }
        )
    limitations = []
    if point_status not in {Coverage.AVAILABLE, Coverage.COMPLETE}:
        limitations.append("phase 8A VFR registered building points are unavailable")
    if footprint_status != Coverage.COMPLETE:
        limitations.append(
            "phase 8A mapped footprint coverage is partial"
            if footprint_status == Coverage.PARTIAL
            else "phase 8A mapped footprints are unavailable; occupied footprint area is unknown, not zero"
        )
    if any(row["footprint_intersection_area_m2"] is None for row in rows):
        limitations.append(
            "building rows without mapped footprint retain null footprint area, not zero"
        )
    quarantine = upstream.get("building_quarantine_flags") or {}
    if quarantine.get("mapped_footprint_missing_count"):
        limitations.append(
            f"phase 8A mapped_footprint_missing_count={quarantine['mapped_footprint_missing_count']}"
        )
    if point_status == Coverage.UNAVAILABLE and footprint_status == Coverage.UNAVAILABLE:
        intersection_status = Coverage.UNAVAILABLE
    elif footprint_status == Coverage.UNAVAILABLE:
        intersection_status = "registered_points_only_footprints_unavailable"
    elif point_status == Coverage.UNAVAILABLE:
        intersection_status = "footprints_only_points_unavailable"
    elif footprint_status != Coverage.COMPLETE or point_status != Coverage.AVAILABLE:
        intersection_status = Coverage.PARTIAL
    else:
        intersection_status = Coverage.AVAILABLE
    return rows, {
        "occupied_footprint_area_m2": occupied_area,
        "occupied_footprint_building_count": occupied_count,
        "occupied_footprint_coverage_pct": 100.0 * occupied_area / total_area
        if occupied_area is not None and total_area
        else None,
        "registered_building_point_count": len(point_ids)
        if point_status != Coverage.UNAVAILABLE
        else None,
        "point_data_status": point_status,
        "building_intersection_status": intersection_status,
        "footprint_data_status": footprint_status,
        "building_limitations": limitations,
    }

def _inventory_temporal(upstream, accepted_row):
    dates = {"plan": accepted_row.get("effective_date")}
    if "_inventory_parcel_dates" not in upstream:
        parcels = upstream["parcels"]
        parcel_dates = []
        if parcels is not None and not parcels.empty and "reference_date" in parcels:
            parcel_dates = sorted(
                {
                    str(_plain(item))
                    for item in parcels["reference_date"].tolist()
                    if _plain(item)
                }
            )
        businesses = upstream["building_points"]
        building_dates = []
        if businesses is not None and not businesses.empty and "reference_date" in businesses:
            building_dates = sorted(
                {
                    str(_plain(item))
                    for item in businesses["reference_date"].tolist()
                    if _plain(item)
                }
            )
        upstream["_inventory_parcel_dates"] = parcel_dates
        upstream["_inventory_building_dates"] = building_dates
    for index, value in enumerate(upstream["_inventory_parcel_dates"]):
        dates[f"parcels_{index + 1}"] = value
    for index, value in enumerate(upstream["_inventory_building_dates"]):
        dates[f"buildings_{index + 1}"] = value
    summary = _temporal_summary(dates)
    return summary["status"], summary["text"]


def _build_inventory_rows(
    accepted,
    regulation_linkage,
    plan_documents,
    descriptors,
    upstream,
    municipality,
    as_of,
    issues,
    rejected_plan_rows=None,
):
    rejected_plan_rows = list(rejected_plan_rows or [])
    if (accepted is None or accepted.empty) and not rejected_plan_rows:
        return [], [], [], [], []
    municipality_code = str(municipality["code"])
    document_by_plan = {
        str(row.get("plan_id")): row
        for row in plan_documents
        if row.get("plan_id")
    }
    effective = accepted.loc[accepted["analysis_included"].astype(bool)].copy()
    effective_keys = [
        (str(row["plan_id"]), str(row["area_id"]))
        for _, row in effective.iterrows()
    ]
    effective_geometry_list = [row.geometry for _, row in effective.iterrows()]
    effective_tree = (
        STRtree(effective_geometry_list) if effective_geometry_list else None
    )
    rows, parcel_rows, building_rows, intersection_rows = [], [], [], []
    geospatial_rows = []
    for _, accepted_row in accepted.iterrows():
        plan_id = str(accepted_row["plan_id"])
        area_id = str(accepted_row["area_id"])
        key = (plan_id, area_id)
        lifecycle = str(accepted_row["applicability_status"])
        included = bool(accepted_row["analysis_included"])
        area_geom = accepted_row.geometry
        gross_area = float(area_geom.area)
        regulation_fields = _area_regulation_fields(
            accepted_row,
            regulation_linkage.get(key, []),
            accepted_row,
            municipality,
            issues,
        )
        document = document_by_plan.get(plan_id, {})
        base = {
            "municipality_code": municipality_code,
            "municipality_name": municipality.get("name"),
            "plan_id": plan_id,
            "plan_document_id": accepted_row.get("plan_document_id")
            or document.get("plan_document_id")
            or plan_id,
            "plan_name": accepted_row.get("plan_name"),
            "plan_status": lifecycle,
            "applicable_as_of": included,
            "analysis_included": included,
            "effective_date": accepted_row.get("effective_date"),
            "area_id": area_id,
            "area_original_id": accepted_row.get("area_original_id") or area_id,
            "area_name": accepted_row.get("area_name") or "",
            "area_type": accepted_row.get("area_type"),
            "area_type_original": accepted_row.get("area_type_original"),
            "functional_use": accepted_row.get("functional_use"),
            "functional_use_code": accepted_row.get("functional_use_code"),
            "functional_use_status": accepted_row.get("functional_use_status"),
            "residential_eligible": regulation_fields["residential_eligible"],
            "residential_eligibility_status": regulation_fields[
                "residential_eligibility_status"
            ],
            "declared_residential_eligible": regulation_fields.get(
                "declared_residential_eligible", "unknown"
            ),
            "declared_residential_eligibility_status": regulation_fields.get(
                "declared_residential_eligibility_status", "unknown"
            ),
            "regulation_count": regulation_fields["regulation_count"],
            "applicable_regulation_count": regulation_fields.get(
                "applicable_regulation_count", 0
            ),
            "regulation_status": regulation_fields["regulation_status"],
            "regulation_ids": regulation_fields["regulation_ids"],
            "regulation_reference": regulation_fields["regulation_reference"],
            "source_id": accepted_row.get("source_id")
            or document.get("source_id"),
            "source_reference": accepted_row.get("source_reference")
            or document.get("source_reference"),
            "source_url": accepted_row.get("source_url") or document.get("source_url"),
            "source_properties_json": accepted_row.get("source_properties_json"),
            "geometry_status": "accepted_local_adapter_polygon",
            "geometry_area_validation": "valid_epsg5514_polygon_area",
            "source_geometry_area_m2": float(
                accepted_row.get("source_geometry_area_m2") or gross_area
            ),
            "boundary_clipped": bool(accepted_row.get("boundary_clipped", False)),
            "gross_area_m2": gross_area,
            "gross_area_ha": gross_area / HECTARE,
        }
        limitations = []
        if not included:
            limitations.append(
                f"plan applicability status {lifecycle}; excluded from effective spatial analysis"
            )
            row = {
                **base,
                "overlap_with_other_effective_plan_areas_m2": None,
                "parcel_intersection_area_m2": None,
                "parcel_intersection_coverage_pct": None,
                "intersecting_parcel_count": None,
                "forest_parcel_intersection_area_m2": None,
                "forest_parcel_count": None,
                "occupied_footprint_area_m2": None,
                "occupied_footprint_building_count": None,
                "occupied_footprint_coverage_pct": None,
                "registered_building_point_count": None,
                "building_intersection_status": "not_analyzed_plan_not_effective",
                "point_data_status": upstream.get("point_data_status", Coverage.UNAVAILABLE),
                "footprint_data_status": upstream.get("footprint_data_status", Coverage.UNAVAILABLE),
                "parcel_data_status": upstream["parcel_data_status"],
                "upstream_parcel_inventory_status": upstream.get(
                    "parcel_inventory_status"
                ),
                "upstream_building_status": upstream.get("building_data_status"),
                "constraint_layers_required_count": len(descriptors),
                "constraint_layers_available_count": None,
                "constraint_layers_unavailable_count": None,
                "constraint_layers_partial_count": None,
                "constraint_layers_verified_absent_count": None,
                "constraint_layers_with_overlap_count": None,
                "constraint_coverage_status": "not_analyzed_plan_not_effective",
                "constraint_individual_intersection_sum_m2": None,
                "combined_constraint_area_m2": None,
                "combined_constraint_area_ha": None,
                "combined_constraint_coverage_pct": None,
                "combined_legally_binding_area_m2": None,
                "combined_legally_binding_coverage_pct": None,
                "combined_advisory_area_m2": None,
                "combined_potentially_limiting_area_m2": None,
                "combined_analytical_area_m2": None,
                "combined_unknown_area_m2": None,
                "combined_legally_binding_coverage_status": "not_analyzed_plan_not_effective",
                "combined_advisory_coverage_status": "not_analyzed_plan_not_effective",
                "combined_potentially_limiting_coverage_status": "not_analyzed_plan_not_effective",
                "combined_analytical_coverage_status": "not_analyzed_plan_not_effective",
                "combined_unknown_coverage_status": "not_analyzed_plan_not_effective",
                "constraint_overlap_double_count_m2": None,
                "source_reference_dates": f"plan={accepted_row.get('effective_date') or 'unknown'}",
                "temporal_compatibility": "not_applicable_document_effective_date",
                "status": Value.VALIDATED_WITH_LIMITATIONS,
                "limitations": "; ".join(limitations),
            }
            rows.append(row)
            geospatial_rows.append(
                {
                    "plan_area_uid": f"{plan_id}::{area_id}",
                    "municipality_code": municipality_code,
                    "plan_id": plan_id,
                    "plan_document_id": base["plan_document_id"],
                    "plan_name": base["plan_name"],
                    "plan_status": lifecycle,
                    "applicable_as_of": False,
                    "analysis_included": False,
                    "effective_date": base["effective_date"],
                    "area_id": area_id,
                    "area_name": base["area_name"],
                    "area_type": base["area_type"],
                    "functional_use": base["functional_use"],
                    "residential_eligible": base["residential_eligible"],
                    "regulation_status": base["regulation_status"],
                    "gross_area_m2": gross_area,
                    "source_geometry_area_m2": base["source_geometry_area_m2"],
                    "boundary_clipped": base["boundary_clipped"],
                    "source_id": base["source_id"],
                    "source_reference_date": base["effective_date"],
                    "temporal_compatibility": "not_applicable_document_effective_date",
                    "source_properties_json": base["source_properties_json"],
                    "status": Value.VALIDATED_WITH_LIMITATIONS,
                    "geometry": area_geom,
                }
            )
            continue
        other_geoms = []
        if effective_tree is not None:
            for position in effective_tree.query(area_geom, predicate="intersects"):
                position = int(position)
                if effective_keys[position] != key:
                    other_geoms.append(effective_geometry_list[position])
        overlap_area = (
            float(area_geom.intersection(shapely.union_all(other_geoms)).area)
            if other_geoms
            else 0.0
        )
        if overlap_area <= SLIVER_M2:
            overlap_area = 0.0
        area_parcel_rows, parcel_metrics = _parcel_metrics_for_area(
            area_geom, accepted_row, upstream["parcels"], upstream, municipality_code
        )
        parcel_rows.extend(area_parcel_rows)
        area_building_rows, building_metrics = _building_metrics_for_area(
            area_geom,
            accepted_row,
            upstream["building_points"],
            upstream["building_footprints"],
            upstream,
            municipality_code,
        )
        building_rows.extend(area_building_rows)
        area_constraint_rows, constraint_metrics = _finish_constraint_intersections(
            area_geom,
            area_row=accepted_row,
            descriptors=descriptors,
            effective_date=accepted_row.get("effective_date"),
            municipality_code=municipality_code,
        )
        intersection_rows.extend(area_constraint_rows)
        limitations.extend(regulation_fields.get("regulation_limitations", []))
        limitations.extend(parcel_metrics.get("parcel_limitations", []))
        limitations.extend(building_metrics.get("building_limitations", []))
        if str(accepted_row.get("source_inventory_status") or Coverage.COMPLETE) != Coverage.COMPLETE:
            limitations.append(
                "local plan adapter inventory is partial; accepted geometry is an observed lower bound"
            )
        if bool(accepted_row.get("boundary_clipped", False)):
            limitations.append(
                f"plan area clipped to municipality boundary; original area={base['source_geometry_area_m2']} m2"
            )
        source_doc = document_by_plan.get(plan_id, {})
        if source_doc.get("document_completeness") == "amendment_fragment":
            limitations.append(
                "effective plan geometry is an unmerged amendment fragment, not a complete consolidated plan"
            )
        if constraint_metrics["coverage_status"] != Coverage.COMPLETE:
            limitations.append(
                "constraint coverage is partial or unavailable for one or more configured sources"
            )
        if any(
            descriptor.get("repaired_geometry_count")
            for descriptor in descriptors
            if _descriptor_policy(descriptor)["numeric_known"]
        ):
            limitations.append("constraint geometry repair applied in at least one layer")
        if overlap_area > 0:
            limitations.append("effective plan area overlaps another effective plan area")
        temporal_status, temporal_text = _inventory_temporal(upstream, accepted_row)
        if temporal_status != DateMatch.SAME_DATE:
            limitations.append("mixed or unknown reference dates across plan, parcels and buildings")
        combined = constraint_metrics["combined_area"]
        status = (
            Value.VALIDATED
            if not limitations
            and constraint_metrics["coverage_status"] == Coverage.COMPLETE
            and temporal_status == DateMatch.SAME_DATE
            else Value.VALIDATED_WITH_LIMITATIONS
        )
        row = {
            **base,
            "overlap_with_other_effective_plan_areas_m2": overlap_area,
            "parcel_intersection_area_m2": parcel_metrics["parcel_intersection_area_m2"],
            "parcel_intersection_coverage_pct": parcel_metrics[
                "parcel_intersection_coverage_pct"
            ],
            "intersecting_parcel_count": parcel_metrics["intersecting_parcel_count"],
            "forest_parcel_intersection_area_m2": parcel_metrics[
                "forest_parcel_intersection_area_m2"
            ],
            "forest_parcel_count": parcel_metrics["forest_parcel_count"],
            "occupied_footprint_area_m2": building_metrics[
                "occupied_footprint_area_m2"
            ],
            "occupied_footprint_building_count": building_metrics[
                "occupied_footprint_building_count"
            ],
            "occupied_footprint_coverage_pct": building_metrics[
                "occupied_footprint_coverage_pct"
            ],
            "registered_building_point_count": building_metrics[
                "registered_building_point_count"
            ],
            "building_intersection_status": building_metrics[
                "building_intersection_status"
            ],
            "point_data_status": building_metrics.get(
                "point_data_status", upstream.get("point_data_status", Coverage.UNAVAILABLE)
            ),
            "footprint_data_status": building_metrics["footprint_data_status"],
            "parcel_data_status": upstream["parcel_data_status"],
            "upstream_parcel_inventory_status": upstream.get(
                "parcel_inventory_status"
            ),
            "upstream_building_status": upstream.get("building_data_status"),
            "constraint_layers_required_count": constraint_metrics["required_count"],
            "constraint_layers_available_count": constraint_metrics["available_count"],
            "constraint_layers_unavailable_count": constraint_metrics[
                "unavailable_count"
            ],
            "constraint_layers_partial_count": constraint_metrics["partial_count"],
            "constraint_layers_verified_absent_count": constraint_metrics[
                "verified_absent_count"
            ],
            "constraint_layers_with_overlap_count": constraint_metrics[
                "overlap_count"
            ],
            "constraint_coverage_status": constraint_metrics["coverage_status"],
            "constraint_individual_intersection_sum_m2": constraint_metrics[
                "individual_sum"
            ],
            "combined_constraint_area_m2": combined,
            "combined_constraint_area_ha": combined / HECTARE
            if combined is not None
            else None,
            "combined_constraint_coverage_pct": 100.0 * combined / gross_area
            if combined is not None and gross_area
            else None,
            "combined_legally_binding_area_m2": constraint_metrics[
                "combined_legally_binding"
            ],
            "combined_legally_binding_coverage_pct": 100.0
            * constraint_metrics["combined_legally_binding"]
            / gross_area
            if constraint_metrics["combined_legally_binding"] is not None and gross_area
            else None,
            "combined_advisory_area_m2": constraint_metrics["combined_advisory"],
            "combined_potentially_limiting_area_m2": constraint_metrics[
                "combined_potentially_limiting"
            ],
            "combined_analytical_area_m2": constraint_metrics["combined_analytical"],
            "combined_unknown_area_m2": constraint_metrics["combined_unknown"],
            "combined_legally_binding_coverage_status": constraint_metrics[
                "category_statuses"
            ].get("legally_binding"),
            "combined_advisory_coverage_status": constraint_metrics[
                "category_statuses"
            ].get("advisory"),
            "combined_potentially_limiting_coverage_status": constraint_metrics[
                "category_statuses"
            ].get("potentially_limiting"),
            "combined_analytical_coverage_status": constraint_metrics[
                "category_statuses"
            ].get("analytical"),
            "combined_unknown_coverage_status": constraint_metrics[
                "category_statuses"
            ].get("unknown"),
            "constraint_overlap_double_count_m2": constraint_metrics["double_count"],
            "source_reference_dates": temporal_text,
            "temporal_compatibility": temporal_status,
            "status": status,
            "limitations": "; ".join(dict.fromkeys(limitations)),
        }
        rows.append(row)
        geospatial_rows.append(
            {
                "plan_area_uid": f"{plan_id}::{area_id}",
                "municipality_code": municipality_code,
                "plan_id": plan_id,
                "plan_document_id": base["plan_document_id"],
                "plan_name": base["plan_name"],
                "plan_status": lifecycle,
                "applicable_as_of": True,
                "analysis_included": True,
                "effective_date": base["effective_date"],
                "area_id": area_id,
                "area_name": base["area_name"],
                "area_type": base["area_type"],
                "functional_use": base["functional_use"],
                "residential_eligible": base["residential_eligible"],
                "regulation_status": base["regulation_status"],
                "gross_area_m2": gross_area,
                "source_geometry_area_m2": base["source_geometry_area_m2"],
                "boundary_clipped": base["boundary_clipped"],
                "source_id": base["source_id"],
                "source_reference_date": base["effective_date"],
                "temporal_compatibility": temporal_status,
                "source_properties_json": base["source_properties_json"],
                "status": status,
                "geometry": area_geom,
            }
        )
    for rejected in rejected_plan_rows:
        plan_id = str(rejected.get("plan_id") or "")
        document = document_by_plan.get(plan_id, {})
        plan_document_id = str(
            rejected.get("plan_document_id") or document.get("plan_document_id") or plan_id
        )
        area_id = str(rejected.get("area_id") or "")
        reason = str(rejected.get("rejection_reason") or "rejected_geometry_or_identifier")
        limitations = [f"rejected from accepted plan geometry: {reason}"]
        row = {
            "municipality_code": municipality_code,
            "municipality_name": municipality.get("name"),
            "plan_id": plan_id,
            "plan_document_id": plan_document_id,
            "plan_name": rejected.get("plan_name") or document.get("plan_name"),
            "plan_status": rejected.get("plan_status")
            or document.get("plan_status")
            or Value.REJECTED,
            "applicable_as_of": False,
            "analysis_included": False,
            "effective_date": rejected.get("effective_date"),
            "area_id": area_id,
            "area_original_id": rejected.get("area_original_id") or area_id,
            "area_name": rejected.get("area_name") or "",
            "area_type": rejected.get("area_type"),
            "area_type_original": rejected.get("area_type_original"),
            "functional_use": rejected.get("functional_use"),
            "functional_use_code": rejected.get("functional_use_code"),
            "functional_use_status": rejected.get("functional_use_status"),
            "residential_eligible": "unknown",
            "residential_eligibility_status": "rejected_geometry",
            "declared_residential_eligible": rejected.get(
                "residential_eligible", "unknown"
            ),
            "declared_residential_eligibility_status": rejected.get(
                "residential_eligibility_status", "unknown"
            ),
            "regulation_count": 0,
            "applicable_regulation_count": 0,
            "regulation_status": "not_evaluated_rejected_geometry",
            "regulation_ids": "",
            "regulation_reference": "",
            "source_id": rejected.get("source_id") or document.get("source_id"),
            "source_reference": rejected.get("source_reference"),
            "source_url": rejected.get("source_url"),
            "source_properties_json": rejected.get("source_properties_json"),
            "geometry_status": reason,
            "geometry_area_validation": "rejected_not_analyzed",
            "source_geometry_area_m2": rejected.get("source_original_area_m2"),
            "boundary_clipped": None,
            "gross_area_m2": None,
            "gross_area_ha": None,
            "overlap_with_other_effective_plan_areas_m2": None,
            "parcel_intersection_area_m2": None,
            "parcel_intersection_coverage_pct": None,
            "intersecting_parcel_count": None,
            "forest_parcel_intersection_area_m2": None,
            "forest_parcel_count": None,
            "occupied_footprint_area_m2": None,
            "occupied_footprint_building_count": None,
            "occupied_footprint_coverage_pct": None,
            "registered_building_point_count": None,
            "building_intersection_status": "not_analyzed_rejected_plan_geometry",
            "point_data_status": upstream.get("point_data_status", Coverage.UNAVAILABLE),
            "footprint_data_status": upstream.get("footprint_data_status", Coverage.UNAVAILABLE),
            "parcel_data_status": upstream["parcel_data_status"],
            "upstream_parcel_inventory_status": upstream.get("parcel_inventory_status"),
            "upstream_building_status": upstream.get("building_data_status"),
            "constraint_layers_required_count": len(descriptors),
            "constraint_layers_available_count": None,
            "constraint_layers_unavailable_count": None,
            "constraint_layers_partial_count": None,
            "constraint_layers_verified_absent_count": None,
            "constraint_layers_with_overlap_count": None,
            "constraint_coverage_status": "not_analyzed_rejected_plan_geometry",
            "constraint_individual_intersection_sum_m2": None,
            "combined_constraint_area_m2": None,
            "combined_constraint_area_ha": None,
            "combined_constraint_coverage_pct": None,
            "combined_legally_binding_area_m2": None,
            "combined_legally_binding_coverage_pct": None,
            "combined_advisory_area_m2": None,
            "combined_potentially_limiting_area_m2": None,
            "combined_analytical_area_m2": None,
            "combined_unknown_area_m2": None,
            "combined_legally_binding_coverage_status": "not_analyzed_rejected_plan_geometry",
            "combined_advisory_coverage_status": "not_analyzed_rejected_plan_geometry",
            "combined_potentially_limiting_coverage_status": "not_analyzed_rejected_plan_geometry",
            "combined_analytical_coverage_status": "not_analyzed_rejected_plan_geometry",
            "combined_unknown_coverage_status": "not_analyzed_rejected_plan_geometry",
            "constraint_overlap_double_count_m2": None,
            "source_reference_dates": f"plan={rejected.get('effective_date') or 'unknown'}",
            "temporal_compatibility": "not_applicable_document_effective_date",
            "status": Value.REJECTED,
            "limitations": "; ".join(limitations),
        }
        rows.append(row)
    rows.sort(key=lambda row: (str(row["plan_id"]), str(row["area_id"])))
    return rows, parcel_rows, building_rows, intersection_rows, geospatial_rows


def _constraint_coverage_rows(descriptors, municipality_code):
    rows = []
    for descriptor in sorted(
        descriptors,
        key=lambda item: (
            str(item.get("constraint_source_id") or ""),
            str(item.get("constraint_layer_id") or ""),
            str(item.get("legal_status") or ""),
        ),
    ):
        rows.append(
            {
                "municipality_code": str(municipality_code),
                "constraint_descriptor_id": descriptor.get("constraint_descriptor_id"),
                "constraint_source_id": descriptor.get("constraint_source_id"),
                "constraint_layer_id": descriptor.get("constraint_layer_id"),
                "constraint_family": descriptor.get("constraint_family"),
                "constraint_layer_name": descriptor.get("constraint_layer_name"),
                "provider": descriptor.get("provider"),
                "legal_status": descriptor.get("legal_status"),
                "designation_status": descriptor.get("designation_status"),
                "construction_effect": descriptor.get("construction_effect"),
                "legal_basis": descriptor.get("legal_basis"),
                "coverage_semantics": descriptor.get("coverage_semantics"),
                "inventory_complete": descriptor.get("inventory_complete"),
                "spatial_coverage_complete": descriptor.get(
                    "spatial_coverage_complete"
                ),
                "spatial_coverage_status": descriptor.get("spatial_coverage_status"),
                "temporal_basis": descriptor.get("temporal_basis"),
                "source_date_known": descriptor.get("source_date_known"),
                "classification_status": descriptor.get("classification_status"),
                "classification_effective_from": descriptor.get(
                    "classification_effective_from"
                ),
                "absence_authoritative": _descriptor_policy(descriptor)[
                    "absence_authoritative"
                ],
                "numeric_known": _descriptor_policy(descriptor)["numeric_known"],
                "coverage_scope": descriptor.get("coverage_scope"),
                "coverage_status": descriptor.get("coverage_status"),
                "source_status": descriptor.get("source_status"),
                "source_id": descriptor.get("source_id"),
                "source_reference": descriptor.get("source_reference"),
                "source_reference_date": descriptor.get("source_reference_date"),
                "reference_date_status": descriptor.get("reference_date_status"),
                "crs": "EPSG:5514",
                "raw_feature_count": descriptor.get("raw_feature_count"),
                "accepted_feature_count": descriptor.get("accepted_feature_count"),
                "excluded_feature_count": descriptor.get("excluded_feature_count"),
                "duplicate_quarantined_count": descriptor.get(
                    "duplicate_quarantined_count", 0
                ),
                "date_filtered_count": descriptor.get("date_filtered_count", 0),
                "repaired_geometry_count": descriptor.get("repaired_geometry_count", 0),
                "municipality_feature_count": descriptor.get(
                    "municipality_feature_count", 0
                ),
                "municipality_covered_area_m2": descriptor.get(
                    "municipality_covered_area_m2"
                ),
                "absence_semantics": descriptor.get("absence_semantics"),
                "failure_class": descriptor.get("failure_class"),
                "license": descriptor.get("license"),
                "limitations": descriptor.get("limitations"),
            }
        )
    return rows


def _constraint_geospatial_rows(descriptors, municipality_code):
    rows = []
    for descriptor in sorted(
        descriptors,
        key=lambda item: (
            str(item.get("constraint_source_id") or ""),
            str(item.get("constraint_layer_id") or ""),
            str(item.get("legal_status") or ""),
        ),
    ):
        features = descriptor.get("features")
        if features is None or features.empty:
            continue
        for index, row in features.reset_index(drop=True).iterrows():
            source_feature_id = str(row.get("source_feature_id") or "")
            rows.append(
                {
                    "constraint_feature_uid": (
                        f"{descriptor.get('constraint_descriptor_id')}:"
                        f"{source_feature_id}:{index}"
                    ),
                    "constraint_descriptor_id": descriptor.get(
                        "constraint_descriptor_id"
                    ),
                    "municipality_code": municipality_code,
                    "constraint_source_id": descriptor["constraint_source_id"],
                    "constraint_layer_id": descriptor["constraint_layer_id"],
                    "constraint_family": descriptor["constraint_family"],
                    "constraint_layer_name": descriptor.get("constraint_layer_name"),
                    "legal_status": descriptor.get("legal_status"),
                    "designation_status": descriptor.get("designation_status"),
                    "construction_effect": descriptor.get("construction_effect"),
                    "legal_basis": descriptor.get("legal_basis"),
                    "coverage_semantics": descriptor.get("coverage_semantics"),
                    "source_id": descriptor.get("source_id"),
                    "source_reference_date": descriptor.get("source_reference_date"),
                    "source_date_status": descriptor.get("reference_date_status"),
                    "source_feature_id": source_feature_id,
                    "source_properties_json": row.get("source_properties_json"),
                    "source_feature_area_m2": float(row.get("source_feature_area_m2") or 0.0),
                    "clipped_area_m2": float(row.get("clipped_area_m2") or row.geometry.area),
                    "boundary_clipped": bool(row.get("boundary_clipped", False)),
                    "status": descriptor.get("status", Value.VALIDATED_WITH_LIMITATIONS),
                    "limitations": descriptor.get("limitations"),
                    "geometry": row.geometry,
                }
            )
    rows.sort(key=lambda row: row["constraint_feature_uid"])
    return rows


def _combined_constraint_rows(descriptors, municipality_code):
    rows = []
    for legal_status in sorted(
        {
            str(descriptor.get("legal_status") or "unknown")
            for descriptor in descriptors
        }
    ):
        all_selected = [
            descriptor
            for descriptor in descriptors
            if str(descriptor.get("legal_status") or "unknown") == legal_status
        ]
        selected = [
            descriptor
            for descriptor in all_selected
            if _descriptor_policy(descriptor)["numeric_known"]
        ]
        if not selected:
            continue
        geometries = [
            geometry
            for descriptor in selected
            if descriptor.get("features") is not None
            and not descriptor["features"].empty
            for geometry in descriptor["features"].geometry
        ]
        if not geometries:
            continue
        union = shapely.union_all(geometries)
        if union is None or union.is_empty:
            continue
        complete = len(selected) == len(all_selected) and all(
            _descriptor_policy(descriptor)["complete"] for descriptor in selected
        )
        rows.append(
            {
                "combined_constraint_uid": f"combined:{legal_status}",
                "municipality_code": municipality_code,
                "legal_status": legal_status,
                "covered_area_m2": float(union.area),
                "covered_area_ha": float(union.area) / HECTARE,
                "constraint_layer_count": len(selected),
                "source_ids": ";".join(
                    sorted(
                        {
                            str(descriptor.get("constraint_source_id"))
                            for descriptor in selected
                        }
                    )
                ),
                "coverage_status": Coverage.COMPLETE if complete else Coverage.PARTIAL,
                "status": Value.VALIDATED if complete else Value.VALIDATED_WITH_LIMITATIONS,
                "geometry": union,
            }
        )
    rows.sort(key=lambda row: row["combined_constraint_uid"])
    return rows


def _code_hashes():
    return run_store.code_hashes(
        "spatial_planning.py",
        "dependencies.py",
        "regulation_review.py",
        "cz/spatial_planning_sources.py",
        "spatial_layers.py",
        "spatial.py",
        "cz/spatial_sources.py",
        "schemas/cz-spatial-planning-sources.json",
        "schemas/cz-bpej-protection-classes.json",
    )


def _write_geospatial(destination, name, rows):
    spec = GEOSPATIAL_LAYERS[name]
    properties = spec["properties"]
    key = spec["key"]
    if rows:
        frame = gpd.GeoDataFrame(rows, geometry="geometry", crs=METRIC_CRS)
        frame = frame.sort_values(key).reset_index(drop=True)
    else:
        frame = gpd.GeoDataFrame(
            {column: pd.Series(dtype=object) for column in properties},
            geometry=gpd.GeoSeries([], crs=METRIC_CRS),
            crs=METRIC_CRS,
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
    geojson_text = json.dumps(
        geojson,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    (destination / f"{name}.geojson").write_text(
        geojson_text + "\n", encoding="utf-8"
    )


def _source_coverage_row(municipality_code, entry):
    return {
        "municipality_code": str(municipality_code),
        "source_id": entry.get("source_id"),
        "family": entry.get("family"),
        "status": entry.get("status"),
        "provider": entry.get("provider"),
        "url": entry.get("url"),
        "metadata_url": entry.get("metadata_url"),
        "sha256": entry.get("sha256"),
        "dataset_reference_date": entry.get("dataset_reference_date"),
        "reference_date_status": entry.get("reference_date_status"),
        "version": entry.get("version"),
        "crs": entry.get("crs"),
        "license": entry.get("license"),
        "license_url": entry.get("license_url"),
        "limitations": entry.get("limitations"),
        "failure_class": entry.get("failure_class"),
        "coverage_note": entry.get("coverage_note"),
        "legal_status": entry.get("legal_status"),
        "designation_status": entry.get("designation_status"),
        "construction_effect": entry.get("construction_effect"),
        "coverage_status": entry.get("coverage_status"),
        "local_path_in_execution_only": None,
    }


def _normalised_source_state(sources):
    state = {}
    for source_id, entry in sorted(sources.items()):
        state[source_id] = {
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
                "license_url",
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
    return state


def _check_row(
    municipality_code,
    *,
    layer_or_source,
    feature_class,
    check,
    status,
    observed_value=None,
    expected_or_threshold=None,
    unit=None,
    affected_count=None,
    detail=None,
    source_id=None,
    reference_date=None,
):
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


def _build_checks(
    municipality,
    upstream,
    ngup_result,
    plan_documents,
    inventory_rows,
    regulation_rows,
    descriptors,
    constraint_intersection_rows,
    issues,
    as_of,
):
    code = str(municipality["code"])
    checks = []
    for issue in issues:
        checks.append(
            {
                "municipality_code": code,
                "check_id": "",
                "layer_or_source": issue.get("layer") or issue.get("source_id") or "planning",
                "feature_class": issue.get("feature_class"),
                "check": issue.get("check"),
                "status": CHECK_STATUS_MAP.get(issue.get("status", Value.VALIDATED_WITH_LIMITATIONS), issue.get("status")),
                "observed_value": issue.get("observed_value"),
                "expected_or_threshold": issue.get("expected_or_threshold"),
                "unit": issue.get("unit"),
                "affected_count": issue.get("affected_count"),
                "detail": issue.get("detail"),
                "source_id": issue.get("source_id"),
                "reference_date": issue.get("reference_date"),
            }
        )
    checks.append(
        _check_row(
            code,
            layer_or_source="upstream_spatial_run",
            feature_class="dependency",
            check="upstream_spatial_run_validated",
            status=Value.VALIDATED,
            observed_value=upstream["analytical_fingerprint"],
            expected_or_threshold="validated phase 8A spatial run with verified analytical file hashes",
            unit="analytical fingerprint",
            affected_count=0,
            detail=(
                f"upstream_state={upstream['validation'].get('status')}; "
                f"contract={upstream['geospatial_contract'].get('contract_version')}"
            ),
            source_id="upstream_spatial_run",
            reference_date=as_of.isoformat(),
        )
    )
    ngup_available = ngup_result.get("status") == Coverage.AVAILABLE
    checks.append(
        _check_row(
            code,
            layer_or_source="ngup_document_search",
            feature_class="plan_document",
            check="ngup_plan_registry",
            status=Value.VALIDATED
            if ngup_available and ngup_result.get("documents")
            else Value.VALIDATED_WITH_LIMITATIONS
            if ngup_available
            else Value.UNAVAILABLE,
            observed_value=len(ngup_result.get("documents") or []),
            expected_or_threshold="official NGÚP document registry listing available",
            unit="documents",
            affected_count=0 if ngup_available else 1,
            detail=(
                f"documents={len(ngup_result.get('documents') or [])}; "
                f"status={ngup_result.get('status')}"
            ),
            source_id="ngup_document_search",
            reference_date=as_of.isoformat(),
        )
    )
    effective_docs = [
        row
        for row in plan_documents
        if row.get("is_land_use_plan") and row.get("plan_status") == PlanStatus.EFFECTIVE
    ]
    geometry_docs = [
        row
        for row in effective_docs
        if row.get("geometry_availability")
        in {"available_local_adapter", "available_local_adapter_partial"}
        and int(row.get("accepted_feature_count") or 0) > 0
    ]
    effective_areas = [row for row in inventory_rows if row.get("analysis_included")]
    if not effective_areas:
        plan_geometry_status = Value.UNAVAILABLE
    elif (
        len(geometry_docs) < len(effective_docs)
        or any(not row.get("consolidated_plan_complete", False) for row in effective_docs)
        or any(row.get("status") != Value.VALIDATED for row in effective_areas)
    ):
        plan_geometry_status = Value.VALIDATED_WITH_LIMITATIONS
    else:
        plan_geometry_status = Value.VALIDATED
    checks.append(
        _check_row(
            code,
            layer_or_source="local_plan_adapter",
            feature_class="development_area",
            check="plan_geometry_availability",
            status=plan_geometry_status,
            observed_value=len(effective_areas),
            expected_or_threshold="machine-readable geometry for effective plan areas; PDFs never converted into geometry",
            unit="effective plan areas",
            affected_count=0 if plan_geometry_status == Value.VALIDATED else 1,
            detail=(
                f"effective_documents={len(effective_docs)}; "
                f"documents_with_geometry={len(geometry_docs)}; "
                f"effective_areas_with_geometry={len(effective_areas)}"
            ),
            source_id="local_plan_adapter",
            reference_date=as_of.isoformat(),
        )
    )
    unresolved_dates = [
        row
        for row in plan_documents
        if row.get("plan_status")
        in {
            PlanStatus.UNDATED,
            "effective_date_unknown",
            "status_unknown",
            "conflict_unresolved_excluded",
            "effective_conflict_unresolved",
        }
    ]
    checks.append(
        _check_row(
            code,
            layer_or_source="plan_documents",
            feature_class="plan_document",
            check="plan_effective_status_classification",
            status=Value.VALIDATED_WITH_LIMITATIONS if unresolved_dates else Value.VALIDATED,
            observed_value=len(unresolved_dates),
            expected_or_threshold="effective/draft/superseded versions distinguished with dated applicability",
            unit="documents",
            affected_count=len(unresolved_dates),
            detail=(
                f"effective={sum(1 for row in plan_documents if row.get('plan_status') == PlanStatus.EFFECTIVE)}; "
                f"draft={sum(1 for row in plan_documents if str(row.get('plan_status')).startswith(PlanStatus.DRAFT))}; "
                f"superseded={sum(1 for row in plan_documents if row.get('plan_status') == PlanStatus.SUPERSEDED)}; "
                f"unresolved_dates={len(unresolved_dates)}"
            ),
            source_id="ngup_document_search",
            reference_date=as_of.isoformat(),
        )
    )
    missing_regulations = [
        row for row in effective_areas if row.get("regulation_status") != "present"
    ]
    if not effective_areas:
        regulation_status = Value.UNAVAILABLE
    elif missing_regulations:
        regulation_status = Value.VALIDATED_WITH_LIMITATIONS
    else:
        regulation_status = Value.VALIDATED
    checks.append(
        _check_row(
            code,
            layer_or_source="plan_regulations",
            feature_class="regulation",
            check="plan_regulations_completeness",
            status=regulation_status,
            observed_value=len(effective_areas) - len(missing_regulations),
            expected_or_threshold="linked regulations for every effective plan area; missing regulations reported, never fabricated",
            unit="plan areas",
            affected_count=len(missing_regulations),
            detail=(
                f"effective_areas={len(effective_areas)}; "
                f"missing_regulations={len(missing_regulations)}; "
                f"regulation_rows={len(regulation_rows)}"
            ),
            source_id="plan_regulations",
            reference_date=as_of.isoformat(),
        )
    )
    overlap_area = sum(
        float(row.get("overlap_with_other_effective_plan_areas_m2") or 0.0)
        for row in effective_areas
    ) / 2.0
    checks.append(
        _check_row(
            code,
            layer_or_source="development_areas",
            feature_class="development_area",
            check="plan_geometry_overlap",
            status=Value.VALIDATED if overlap_area <= SLIVER_M2 else Value.VALIDATED_WITH_LIMITATIONS,
            observed_value=overlap_area,
            expected_or_threshold=f"<= {SLIVER_M2} m2 pairwise effective plan-area overlap (diagnostic; dissolved summaries avoid double counting)",
            unit="m2",
            affected_count=0 if overlap_area <= SLIVER_M2 else 1,
            detail="Overlapping effective plan areas are reported and dissolved summaries avoid double counting",
            source_id="local_plan_adapter",
            reference_date=as_of.isoformat(),
        )
    )
    parcel_status = upstream["parcel_data_status"]
    checks.append(
        _check_row(
            code,
            layer_or_source="parcels",
            feature_class="parcel",
            check="parcel_intersection_coverage",
            status=Value.VALIDATED
            if parcel_status == Coverage.COMPLETE
            else Value.VALIDATED_WITH_LIMITATIONS
            if parcel_status == Coverage.PARTIAL
            else Value.UNAVAILABLE,
            observed_value=len(upstream["parcels"]),
            expected_or_threshold="complete validated phase 8A parcel inventory",
            unit="parcels",
            affected_count=0 if parcel_status == Coverage.COMPLETE else 1,
            detail=f"phase8a_parcel_data_status={parcel_status}; inventory={upstream['parcel_inventory_status']}",
            source_id="upstream_spatial_run",
            reference_date=as_of.isoformat(),
        )
    )
    point_status = upstream.get("point_data_status", Coverage.UNAVAILABLE)
    footprint_status = upstream.get("footprint_data_status", Coverage.UNAVAILABLE)
    if point_status == Coverage.UNAVAILABLE and footprint_status == Coverage.UNAVAILABLE:
        building_check_status = Value.UNAVAILABLE
    elif point_status not in {Coverage.AVAILABLE, Coverage.COMPLETE} or footprint_status != Coverage.COMPLETE:
        building_check_status = Value.VALIDATED_WITH_LIMITATIONS
    else:
        building_check_status = Value.VALIDATED
    checks.append(
        _check_row(
            code,
            layer_or_source="building_footprints",
            feature_class="building",
            check="building_intersection_coverage",
            status=building_check_status,
            observed_value=len(upstream["building_footprints"]),
            expected_or_threshold="complete validated phase 8A mapped footprint coverage and separately valid building points",
            unit="buildings",
            affected_count=0 if building_check_status == Value.VALIDATED else 1,
            detail=(
                f"phase8a_point_data_status={point_status}; "
                f"phase8a_footprint_data_status={footprint_status}; "
                f"points={len(upstream['building_points'])}; "
                f"footprints={len(upstream['building_footprints'])}"
            ),
            source_id="upstream_spatial_run",
            reference_date=as_of.isoformat(),
        )
    )
    unavailable_descriptors = [
        descriptor
        for descriptor in descriptors
        if not _descriptor_policy(descriptor)["numeric_known"]
    ]
    partial_descriptors = [
        descriptor
        for descriptor in descriptors
        if _descriptor_policy(descriptor)["numeric_known"]
        and not _descriptor_policy(descriptor)["complete"]
    ]
    checks.append(
        _check_row(
            code,
            layer_or_source="constraint_sources",
            feature_class="constraint",
            check="constraint_source_coverage",
            status=Value.VALIDATED
            if not unavailable_descriptors and not partial_descriptors
            else Value.VALIDATED_WITH_LIMITATIONS,
            observed_value=len(descriptors) - len(unavailable_descriptors),
            expected_or_threshold="all configured constraint layers available with complete accepted inventories",
            unit="constraint layers",
            affected_count=len(unavailable_descriptors) + len(partial_descriptors),
            detail=(
                f"configured={len(descriptors)}; "
                f"available={len(descriptors) - len(unavailable_descriptors)}; "
                f"unavailable={len(unavailable_descriptors)}; "
                f"partial={len(partial_descriptors)}"
            ),
            source_id="constraint_sources",
            reference_date=as_of.isoformat(),
        )
    )
    unavailable_ids = {
        descriptor.get("constraint_descriptor_id")
        for descriptor in unavailable_descriptors
    }
    bad_unavailable = [
        row
        for row in constraint_intersection_rows
        if row.get("constraint_descriptor_id") in unavailable_ids
        and row.get("intersection_area_m2") is not None
    ]
    bad_absent = [
        row
        for row in constraint_intersection_rows
        if row.get("comparison_status") == "verified_absent_in_source"
        and float(row.get("intersection_area_m2") or 0.0) != 0.0
    ]
    checks.append(
        _check_row(
            code,
            layer_or_source="constraint_sources",
            feature_class="constraint",
            check="constraint_unavailable_vs_absence",
            status=Value.VALIDATED
            if not bad_unavailable and not bad_absent
            else Value.REJECTED,
            observed_value=len(unavailable_descriptors),
            expected_or_threshold="unavailable sources have null intersections; verified absence has explicit zero status",
            unit="constraint layers",
            affected_count=len(bad_unavailable) + len(bad_absent),
            detail=(
                "Unavailable constraint coverage is never substituted with zero and verified "
                "absence is reported separately with absence semantics."
            ),
            source_id="constraint_sources",
            reference_date=as_of.isoformat(),
        )
    )
    violations = []
    for row in effective_areas:
        combined = row.get("combined_constraint_area_m2")
        individual = row.get("constraint_individual_intersection_sum_m2")
        double = row.get("constraint_overlap_double_count_m2")
        if combined is not None and combined < -1e-9:
            violations.append(row)
        if individual is not None and combined is not None:
            if combined > individual + 1e-6:
                violations.append(row)
            if double is not None and double < -1e-6:
                violations.append(row)
    checks.append(
        _check_row(
            code,
            layer_or_source="constraint_layers",
            feature_class="constraint",
            check="constraint_overlap_dissolution",
            status=Value.VALIDATED if not violations else Value.REJECTED,
            observed_value=sum(
                float(row.get("combined_constraint_area_m2") or 0.0)
                for row in effective_areas
            )
            if effective_areas
            else None,
            expected_or_threshold="dissolved combined constraint coverage <= sum of individual layer intersections; no double counting",
            unit="m2",
            affected_count=len(violations),
            detail=(
                "Combined constraint area is the union/dissolved intersection; individual "
                "layer intersections remain separate and overlapping layers are not added."
            ),
            source_id="constraint_sources",
            reference_date=as_of.isoformat(),
        )
    )
    checks.append(
        _check_row(
            code,
            layer_or_source="multi_layer",
            feature_class="geometry",
            check="coordinate_plausibility",
            status=Value.VALIDATED,
            observed_value=None,
            expected_or_threshold="finite EPSG:5514 coordinates within plausible Czech projected bounds and transformed EPSG:4326 bounds",
            unit="coordinates",
            affected_count=0,
            detail="Accepted plan and constraint geometries checked with spatial_layers.coordinate_extent before analysis/export",
            source_id="multi_layer",
            reference_date=as_of.isoformat(),
        )
    )
    checks.append(
        _check_row(
            code,
            layer_or_source="geospatial_output",
            feature_class="geojson",
            check="geojson_output_crs",
            status=Value.VALIDATED,
            observed_value=4326,
            expected_or_threshold="EPSG:4326 longitude/latitude; analytical Parquet EPSG:5514",
            unit="EPSG",
            affected_count=0,
            detail="Web GeoJSON layers are serialized in EPSG:4326; GeoParquet layers remain EPSG:5514",
            source_id="geospatial_output",
            reference_date=as_of.isoformat(),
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
        row["check_id"] = f"SPP-{index:04d}"
    return checks


HARD_FAILURE_CHECKS = {
    "constraint_layer_union_reconciliation",
    "constraint_combined_union_reconciliation",
    "constraint_descriptor_id_integrity",
    "constraint_overlap_dissolution",
    "constraint_unavailable_vs_absence",
    "evidence_source_reference_integrity",
}


def _split_source_ids(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        tokens = [str(item) for item in value]
    else:
        tokens = str(value).split(";")
    return sorted({token.strip() for token in tokens if token and token.strip()})


def _build_evidence(
    municipality,
    validation_status,
    inventory_rows,
    plan_documents,
    regulation_rows,
    descriptors,
    sources,
    limitations,
    as_of,
    *,
    constraint_intersection_rows=None,
    consumption_contract=None,
):
    code = str(municipality["code"])
    constraint_intersection_rows = list(constraint_intersection_rows or [])
    findings = []
    effective_areas = [
        row
        for row in inventory_rows
        if row.get("analysis_included") and row.get("status") != Value.REJECTED
    ]
    effective_docs = [
        row
        for row in plan_documents
        if row.get("is_land_use_plan") and row.get("plan_status") == PlanStatus.EFFECTIVE
    ]
    document_source_ids = sorted(
        {
            token
            for row in plan_documents
            for token in _split_source_ids(row.get("source_ids") or row.get("source_id"))
        }
    )
    registry_status = (
        Value.UNAVAILABLE
        if not plan_documents
        else Value.VALIDATED
        if any(
            entry.get("status") == Coverage.AVAILABLE
            for entry in sources.values()
            if entry.get("family") == "plan_metadata"
        )
        else Value.VALIDATED_WITH_LIMITATIONS
    )
    findings.append(
        {
            "id": "PLAN-REGISTRY-COUNT",
            "kind": "plan_registry_summary",
            "status": registry_status,
            "value": len(plan_documents) if plan_documents else None,
            "dataset": "plan_documents.csv",
            "row_key": "municipality",
            "field": "plan_document_count",
            "unit": "documents",
            "denominator": None,
            "source_ids": document_source_ids
            or ["ngup_document_search"],
            "reference_date": as_of.isoformat(),
            "spatial_reference": f"municipality:{code}",
            "definition": "Resolved official NGÚP and local-adapter planning document metadata rows, including drafts, amendments, conflicts and superseded versions",
            "reason": None
            if plan_documents
            else "No planning documents discovered or supplied",
        }
    )
    all_effective_validated = bool(effective_areas) and all(
        row.get("status") == Value.VALIDATED for row in effective_areas
    )
    all_docs_complete = bool(effective_docs) and all(
        row.get("consolidated_plan_complete", False) for row in effective_docs
    )
    all_adapter_complete = all(
        row.get("local_inventory_status") in {Coverage.COMPLETE, "not_applicable"}
        for row in effective_docs
    )
    geometry_finding_status = (
        Value.UNAVAILABLE
        if not effective_areas
        else Value.VALIDATED
        if all_effective_validated and all_docs_complete and all_adapter_complete
        else Value.VALIDATED_WITH_LIMITATIONS
    )
    geometry_source_ids = sorted(
        {
            "upstream_spatial_run",
            *[
                token
                for row in effective_areas
                for token in _split_source_ids(row.get("source_id"))
            ],
        }
    )
    findings.append(
        {
            "id": "PLAN-EFFECTIVE-GEOMETRY-COUNT",
            "kind": "development_area_inventory",
            "status": geometry_finding_status,
            "value": len(effective_areas) if effective_areas else None,
            "dataset": "development_area_inventory.csv",
            "row_key": "effective_areas",
            "field": "effective_plan_area_count",
            "unit": "plan areas",
            "denominator": None,
            "source_ids": geometry_source_ids,
            "reference_date": as_of.isoformat(),
            "spatial_reference": f"municipality:{code}",
            "definition": "Effective plan areas with validated machine-readable geometry restricted to the selected municipality; partial adapter inventories are labelled limited counts",
            "reason": None
            if effective_areas
            else "No machine-readable effective plan geometry resolved; PDF/raster documents were not converted into geometry",
        }
    )
    constraint_sources_by_area = defaultdict(set)
    for intersection in constraint_intersection_rows:
        if intersection.get("intersection_area_m2") is not None and intersection.get(
            "constraint_source_id"
        ):
            constraint_sources_by_area[
                (str(intersection.get("plan_id")), str(intersection.get("area_id")))
            ].add(str(intersection.get("constraint_source_id")))
    for index, row in enumerate(
        sorted(
            effective_areas,
            key=lambda item: (str(item["plan_id"]), str(item["area_id"])),
        ),
        start=1,
    ):
        area_source_ids = _split_source_ids(row.get("source_id"))
        constraint_sources_for_area = sorted(
            constraint_sources_by_area.get(
                (str(row.get("plan_id")), str(row.get("area_id"))), set()
            )
        )
        values = [
            (
                "GROSS-AREA",
                "gross_area_m2",
                row.get("gross_area_m2"),
                "m2",
                "Validated plan-area polygon area clipped to the selected municipality (gross, not available construction land)",
                sorted({*area_source_ids}),
            ),
            (
                "PARCEL-INTERSECTION",
                "parcel_intersection_area_m2",
                row.get("parcel_intersection_area_m2"),
                "m2",
                "Dissolved intersection of plan area with validated phase 8A cadastral parcels",
                sorted({*area_source_ids, "upstream_spatial_run"}),
            ),
            (
                "OCCUPIED-FOOTPRINT",
                "occupied_footprint_area_m2",
                row.get("occupied_footprint_area_m2"),
                "m2",
                "Dissolved mapped building footprint area intersecting the plan area; occupied footprints, not dwelling or capacity count",
                sorted({*area_source_ids, "upstream_spatial_run"}),
            ),
            (
                "COMBINED-CONSTRAINT",
                "combined_constraint_area_m2",
                row.get("combined_constraint_area_m2"),
                "m2",
                "Dissolved union of numerically eligible available constraint layers intersecting the plan area; partial lower bound when sources are limited; not a legal prohibition or capacity estimate",
                sorted({*area_source_ids, *constraint_sources_for_area}),
            ),
        ]
        for suffix, field, value, unit, definition, source_ids in values:
            finding_status = (
                row.get("status")
                if value is not None and row.get("status") in {Value.VALIDATED, Value.VALIDATED_WITH_LIMITATIONS}
                else Value.UNAVAILABLE
                if value is None
                else Value.VALIDATED_WITH_LIMITATIONS
            )
            if finding_status == Value.VALIDATED_WITH_LIMITATIONS and value is not None:
                pass
            findings.append(
                {
                    "id": f"PLAN-AREA-{index:03d}-{suffix}",
                    "kind": "development_area_metric",
                    "status": finding_status,
                    "value": value,
                    "dataset": "development_area_inventory.csv",
                    "row_key": f"{row['plan_id']}::{row['area_id']}",
                    "field": field,
                    "unit": unit,
                    "denominator": row.get("gross_area_m2")
                    if suffix != "GROSS-AREA"
                    else None,
                    "source_ids": source_ids,
                    "reference_date": row.get("effective_date"),
                    "spatial_reference": f"plan_area:{row['plan_id']}::{row['area_id']}",
                    "definition": definition,
                    "reason": row.get("limitations") if value is None else None,
                }
            )
    for index, descriptor in enumerate(
        sorted(descriptors, key=lambda item: str(item.get("constraint_descriptor_id") or "")),
        start=1,
    ):
        policy = _descriptor_policy(descriptor)
        coverage_status = descriptor.get("coverage_status")
        if not policy["numeric_known"]:
            value = None
            status = (
                Value.REJECTED
                if policy["mode"] == "rejected_geometry"
                else Value.UNAVAILABLE
            )
        else:
            value = descriptor.get("municipality_covered_area_m2")
            status = (
                Value.VALIDATED
                if policy["complete"]
                and coverage_status in {LayerCoverage.OVERLAP, LayerCoverage.VERIFIED_ABSENT}
                else Value.VALIDATED_WITH_LIMITATIONS
            )
        findings.append(
            {
                "id": f"CONSTRAINT-{index:03d}-COVERAGE",
                "kind": "constraint_coverage",
                "status": status,
                "value": value,
                "dataset": "constraint_coverage.csv",
                "row_key": str(descriptor.get("constraint_descriptor_id")),
                "field": "municipality_covered_area_m2",
                "unit": "m2",
                "denominator": None,
                "source_ids": [descriptor.get("constraint_source_id")],
                "reference_date": descriptor.get("source_reference_date"),
                "spatial_reference": f"municipality:{code}",
                "definition": (
                    f"Constraint descriptor {descriptor.get('constraint_descriptor_id')}; "
                    f"legal_status={descriptor.get('legal_status')}; "
                    f"designation_status={descriptor.get('designation_status')}; "
                    f"construction_effect={descriptor.get('construction_effect')}; "
                    f"coverage_status={coverage_status}; "
                    f"spatial_coverage_status={descriptor.get('spatial_coverage_status')}; "
                    f"temporal_basis={descriptor.get('temporal_basis')}; "
                    f"classification_status={descriptor.get('classification_status')}; "
                    f"absence_semantics={descriptor.get('absence_semantics')}"
                ),
                "reason": (
                    descriptor.get("failure_class")
                    if status in {Value.UNAVAILABLE, Value.REJECTED}
                    else descriptor.get("limitations")
                    if status == Value.VALIDATED_WITH_LIMITATIONS
                    else None
                ),
            }
        )
    numeric_descriptors = [
        descriptor
        for descriptor in descriptors
        if _descriptor_policy(descriptor)["numeric_known"]
    ]
    combined_status = (
        Value.UNAVAILABLE
        if not effective_areas
        else Value.VALIDATED
        if all(
            row.get("status") == Value.VALIDATED
            and row.get("constraint_coverage_status") == Coverage.COMPLETE
            for row in effective_areas
        )
        else Value.VALIDATED_WITH_LIMITATIONS
    )
    findings.append(
        {
            "id": "CONSTRAINT-OVERLAP-DIAGNOSTIC",
            "kind": "constraint_overlap",
            "status": combined_status,
            "value": sum(
                float(row.get("combined_constraint_area_m2") or 0.0)
                for row in effective_areas
                if row.get("combined_constraint_area_m2") is not None
            )
            if effective_areas
            and any(row.get("combined_constraint_area_m2") is not None for row in effective_areas)
            else None,
            "dataset": "planning_summary.csv",
            "row_key": "municipality",
            "field": "effective_plan_combined_constraint_area_m2",
            "unit": "m2",
            "denominator": sum(
                float(row.get("gross_area_m2") or 0.0) for row in effective_areas
            )
            if effective_areas
            else None,
            "source_ids": sorted(
                {
                    str(descriptor.get("constraint_source_id"))
                    for descriptor in numeric_descriptors
                    if descriptor.get("constraint_source_id") in sources
                }
            ),
            "reference_date": as_of.isoformat(),
            "spatial_reference": f"municipality:{code}",
            "definition": "Dissolved combined constraint coverage of effective plan areas; overlapping constraints are never added together; partial lower bound when sources are unavailable or limited",
            "reason": None
            if effective_areas
            else "No effective plan geometry to intersect",
        }
    )
    definitions = {
        "gross_area_m2": "Validated polygon area clipped to the selected municipality; gross designated land is not legally available or feasible construction capacity. Original and clipped areas are both documented.",
        "occupied_footprint_area_m2": "Dissolved mapped VFR building footprints intersecting the plan area; occupied mapped footprint is not total floor area, dwelling count, capacity or construction readiness. Unknown when mapped footprints are unavailable, never zero.",
        "parcel_intersection_area_m2": "Dissolved intersection with validated phase 8A cadastral parcels; registered land categories do not establish physical land cover or available development land.",
        "constraint_intersection_area_m2": "Area of intersection with the dissolved accepted geometry of one uniquely identified constraint descriptor; an overlay intersection is not itself a legal prohibition.",
        "combined_constraint_area_m2": "Dissolved union of numerically eligible constraint descriptors intersecting the plan area; partial lower bound where sources are unavailable/partial; avoids double counting overlapping layers.",
        LayerCoverage.VERIFIED_ABSENT: "A complete official/adapter layer with verified date/coverage returned no feature intersecting the municipality; absence semantics state the scope and limitations.",
        "unavailable": "The constraint or plan source could not be verified; unavailable, rejected or all-unknown geometry is never substituted with zero.",
        "legal_status": "legally_binding, advisory, analytical, potentially_limiting or unknown; designation_status and construction_effect are separate; intersection does not decide permit eligibility.",
    }
    assumptions = [
        "Effective spatial analysis includes only plan features resolved to an effective document as of the as-of date; drafts, superseded, conflicting and unresolved versions are retained in metadata/inventory with analysis_included=false.",
        "Only explicit accepted polygon geometry from official machine-readable layers or documented local GeoJSON/GeoPackage adapters is used; PDF/raster plans are never converted into geometry; local polygons are clipped to the validated municipality boundary and rejected when entirely outside.",
        "Constraint descriptors use a single fail-closed policy: numeric intersections are null for unavailable/rejected/all-unknown descriptors; partial/unverified lower bounds are labelled limited and never authoritative absence.",
        "Constraint layers are clipped and dissolved within each unique descriptor before intersection; combined coverage is the dissolved union of numerically eligible accepted layers and is reported partial when configured sources are unavailable or incomplete.",
        "All metric areas are in EPSG:5514; web GeoJSON is transformed to EPSG:4326.",
        "No residential capacity estimate, housing-demand comparison, ownership/title analysis, development readiness or strategic recommendation is produced.",
    ]
    contract = consumption_contract or {
        "authoritative_statuses": [Value.VALIDATED, Value.VALIDATED_WITH_LIMITATIONS],
        "rule": "Consumers must ignore rejected/unavailable findings and values; bounded/limited values must stay limited and unavailable coverage is never zero.",
    }
    return {
        "municipality": municipality,
        "status": validation_status,
        "findings": findings,
        "definitions": definitions,
        "consumption_contract": contract,
        "assumptions": assumptions,
        "limitations": limitations,
    }


def _constraint_arithmetic_checks(
    effective_geospatial_rows,
    descriptors,
    inventory_rows,
    constraint_intersection_rows,
    municipality_code,
    as_of,
):
    policies = {id(descriptor): _descriptor_policy(descriptor) for descriptor in descriptors}
    numeric_descriptors = [
        descriptor
        for descriptor in descriptors
        if policies[id(descriptor)]["numeric_known"]
    ]
    descriptor_ids = [str(descriptor.get("constraint_descriptor_id")) for descriptor in descriptors]
    id_violations = []
    if any(not value or value == "None" for value in descriptor_ids):
        id_violations.append("missing constraint_descriptor_id")
    if len(descriptor_ids) != len(set(descriptor_ids)):
        id_violations.append("duplicate constraint_descriptor_id")
    id_check = _check_row(
        municipality_code,
        layer_or_source="constraint_layers",
        feature_class="constraint",
        check="constraint_descriptor_id_integrity",
        status=Value.VALIDATED if not id_violations else Value.REJECTED,
        observed_value=len(set(descriptor_ids)),
        expected_or_threshold="unique non-empty descriptor ID for every source/layer/legal group",
        unit="constraint descriptors",
        affected_count=len(id_violations),
        detail="; ".join(id_violations) or "All constraint descriptors have unique deterministic identities",
        source_id="constraint_sources",
        reference_date=as_of.isoformat(),
    )
    intersections_by_key = {}
    for row in constraint_intersection_rows:
        key = (
            str(row.get("plan_id")),
            str(row.get("area_id")),
            str(row.get("constraint_descriptor_id")),
        )
        intersections_by_key[key] = row
    inventory_by_key = {
        (str(row.get("plan_id")), str(row.get("area_id"))): row
        for row in inventory_rows
        if row.get("analysis_included")
    }
    layer_violations = []
    combined_violations = []
    tolerance = 1e-3
    descriptor_unions = {}
    for descriptor in numeric_descriptors:
        union = _descriptor_union_geometry(descriptor)
        descriptor_unions[id(descriptor)] = union
    numeric_union_geoms = [
        descriptor_unions[id(descriptor)]
        for descriptor in numeric_descriptors
        if descriptor_unions[id(descriptor)] is not None
    ]
    all_numeric_union = (
        shapely.union_all(numeric_union_geoms) if numeric_union_geoms else None
    )
    category_unions = {}
    for category in (
        "legally_binding",
        "advisory",
        "potentially_limiting",
        "analytical",
        "unknown",
    ):
        geoms = [
            descriptor_unions[id(descriptor)]
            for descriptor in numeric_descriptors
            if descriptor.get("legal_status") == category
            and descriptor_unions[id(descriptor)] is not None
        ]
        category_unions[category] = shapely.union_all(geoms) if geoms else None
    for area_row in effective_geospatial_rows:
        plan_id = str(area_row.get("plan_id"))
        area_id = str(area_row.get("area_id"))
        geometry = area_row.get("geometry")
        if geometry is None or geometry.is_empty:
            continue
        inventory = inventory_by_key.get((plan_id, area_id), {})
        numeric_areas = []
        for descriptor in numeric_descriptors:
            descriptor_id = str(descriptor.get("constraint_descriptor_id"))
            layer_union = descriptor_unions[id(descriptor)]
            if layer_union is not None and not layer_union.is_empty:
                expected = float(geometry.intersection(layer_union).area)
            else:
                expected = 0.0
            row = intersections_by_key.get((plan_id, area_id, descriptor_id))
            stored = None if row is None or row.get("intersection_area_m2") is None else float(row["intersection_area_m2"])
            if row is None or stored is None or abs(stored - expected) > tolerance:
                layer_violations.append(
                    f"{plan_id}::{area_id}::{descriptor_id}: stored={stored} expected={expected}"
                )
            if row is not None and stored is not None:
                numeric_areas.append((descriptor, stored))
        if numeric_descriptors:
            expected_combined = (
                float(geometry.intersection(all_numeric_union).area)
                if all_numeric_union is not None and not all_numeric_union.is_empty
                else 0.0
            )
        else:
            expected_combined = None
        stored_combined = inventory.get("combined_constraint_area_m2")
        if expected_combined is None and stored_combined is not None:
            combined_violations.append(
                f"{plan_id}::{area_id}: expected null combined, stored={stored_combined}"
            )
        elif expected_combined is not None and (
            stored_combined is None
            or abs(float(stored_combined) - expected_combined) > tolerance
        ):
            combined_violations.append(
                f"{plan_id}::{area_id}: stored_combined={stored_combined} expected={expected_combined}"
            )
        expected_sum = sum(value for _, value in numeric_areas) if numeric_areas else None
        stored_sum = inventory.get("constraint_individual_intersection_sum_m2")
        if expected_sum is None and stored_sum is not None:
            combined_violations.append(
                f"{plan_id}::{area_id}: expected null individual sum, stored={stored_sum}"
            )
        elif expected_sum is not None and (
            stored_sum is None or abs(float(stored_sum) - expected_sum) > tolerance
        ):
            combined_violations.append(
                f"{plan_id}::{area_id}: stored_sum={stored_sum} expected={expected_sum}"
            )
        expected_double = (
            max(0.0, expected_sum - expected_combined)
            if expected_sum is not None and expected_combined is not None
            else None
        )
        stored_double = inventory.get("constraint_overlap_double_count_m2")
        if expected_double is None and stored_double is not None:
            combined_violations.append(
                f"{plan_id}::{area_id}: expected null double count, stored={stored_double}"
            )
        elif expected_double is not None and (
            stored_double is None or abs(float(stored_double) - expected_double) > tolerance
        ):
            combined_violations.append(
                f"{plan_id}::{area_id}: stored_double={stored_double} expected={expected_double}"
            )
        for category, field in (
            ("legally_binding", "combined_legally_binding_area_m2"),
            ("advisory", "combined_advisory_area_m2"),
            ("potentially_limiting", "combined_potentially_limiting_area_m2"),
            ("analytical", "combined_analytical_area_m2"),
            ("unknown", "combined_unknown_area_m2"),
        ):
            selected = [
                descriptor
                for descriptor in numeric_descriptors
                if descriptor.get("legal_status") == category
            ]
            category_union = category_unions[category]
            if selected:
                expected_category = (
                    float(geometry.intersection(category_union).area)
                    if category_union is not None and not category_union.is_empty
                    else 0.0
                )
            else:
                expected_category = None
            stored_category = inventory.get(field)
            if expected_category is None and stored_category is not None:
                combined_violations.append(
                    f"{plan_id}::{area_id}: {category} expected null, stored={stored_category}"
                )
            elif expected_category is not None and (
                stored_category is None
                or abs(float(stored_category) - expected_category) > tolerance
            ):
                combined_violations.append(
                    f"{plan_id}::{area_id}: {category} stored={stored_category} expected={expected_category}"
                )
    layer_check = _check_row(
        municipality_code,
        layer_or_source="constraint_layers",
        feature_class="constraint",
        check="constraint_layer_union_reconciliation",
        status=Value.VALIDATED if not layer_violations else Value.REJECTED,
        observed_value=len(effective_geospatial_rows),
        expected_or_threshold="each descriptor intersection independently equals its own dissolved geometry union",
        unit="plan areas",
        affected_count=len(layer_violations),
        detail="; ".join(layer_violations[:10])
        or "All per-descriptor intersections match independent recomputation",
        source_id="constraint_sources",
        reference_date=as_of.isoformat(),
    )
    combined_check = _check_row(
        municipality_code,
        layer_or_source="constraint_layers",
        feature_class="constraint",
        check="constraint_combined_union_reconciliation",
        status=Value.VALIDATED if not combined_violations else Value.REJECTED,
        observed_value=len(effective_geospatial_rows),
        expected_or_threshold="combined all/category unions, individual sum and overlap diagnostic independently match stored values",
        unit="plan areas",
        affected_count=len(combined_violations),
        detail="; ".join(combined_violations[:10])
        or "All combined and category constraint coverage values match independent recomputation",
        source_id="constraint_sources",
        reference_date=as_of.isoformat(),
    )
    return [id_check, layer_check, combined_check]


def _validate_evidence_source_references(evidence, sources, municipality_code, as_of):
    referenced = {
        str(source_id)
        for finding in evidence.get("findings", [])
        for source_id in finding.get("source_ids", [])
    }
    missing = sorted(referenced - set(sources))
    return _check_row(
        municipality_code,
        layer_or_source="evidence",
        feature_class="evidence",
        check="evidence_source_reference_integrity",
        status=Value.VALIDATED if not missing else Value.REJECTED,
        observed_value=len(referenced),
        expected_or_threshold="every evidence source_id resolves to an actual normalized source key",
        unit="source IDs",
        affected_count=len(missing),
        detail="; ".join(f"unknown={', '.join(missing)}" for _ in [0])
        if missing
        else "All evidence source references resolve to source entries",
        source_id="evidence",
        reference_date=as_of.isoformat(),
    )


TERMINAL_CLEAR_FIELDS = (
    "gross_area_m2",
    "gross_area_ha",
    "parcel_intersection_area_m2",
    "parcel_intersection_coverage_pct",
    "intersecting_parcel_count",
    "forest_parcel_intersection_area_m2",
    "forest_parcel_count",
    "occupied_footprint_area_m2",
    "occupied_footprint_building_count",
    "occupied_footprint_coverage_pct",
    "registered_building_point_count",
    "constraint_individual_intersection_sum_m2",
    "combined_constraint_area_m2",
    "combined_constraint_area_ha",
    "combined_constraint_coverage_pct",
    "combined_legally_binding_area_m2",
    "combined_legally_binding_coverage_pct",
    "combined_advisory_area_m2",
    "combined_potentially_limiting_area_m2",
    "combined_analytical_area_m2",
    "combined_unknown_area_m2",
    "constraint_overlap_double_count_m2",
    "intersection_area_m2",
    "intersection_area_ha",
    "area_pct",
    "constraint_covered_area_m2",
    "intersecting_feature_count",
    "parcel_count_delta",
    "area_m2_delta",
)


def _apply_terminal_failure_gating(tables, evidence, hard_failures):
    reason = "terminal validation failure: " + "; ".join(
        sorted({str(item.get("check")) for item in hard_failures})
    )
    for name in ("development_area_inventory.csv",):
        for row in tables.get(name, []):
            row["analysis_included"] = False
            row["applicable_as_of"] = False
            row["status"] = Value.REJECTED
            for field in TERMINAL_CLEAR_FIELDS:
                if field in row:
                    row[field] = None
            row["limitations"] = (
                f"{row.get('limitations', '')}; {reason}".strip("; ")
            )
    for name in ("plan_parcel_intersections.csv", "plan_building_intersections.csv"):
        for row in tables.get(name, []):
            row["status"] = Value.REJECTED
            for field in TERMINAL_CLEAR_FIELDS:
                if field in row:
                    row[field] = None
    for row in tables.get("constraint_intersections.csv", []):
        row["status"] = Value.REJECTED
        row["comparison_status"] = RunState.VALIDATION_FAILED
        for field in TERMINAL_CLEAR_FIELDS:
            if field in row:
                row[field] = None
    for row in tables.get("constraint_coverage.csv", []):
        row["coverage_status"] = RunState.VALIDATION_FAILED
        row["source_status"] = "rejected"
        row["numeric_known"] = False
        row["absence_authoritative"] = False
        row["municipality_covered_area_m2"] = None
    for row in tables.get("plan_documents.csv", []):
        row["applicable_as_of"] = False
        row["status"] = Value.REJECTED
    for row in tables.get("plan_regulations.csv", []):
        row["applicable_as_of"] = False
        row["status"] = Value.REJECTED
    for row in tables.get("planning_summary.csv", []):
        row["status"] = Value.REJECTED
        row["limitations"] = (
            f"{row.get('limitations', '')}; {reason}".strip("; ")
        )
        for field in list(row):
            if field.startswith("effective_plan_") and field.endswith(
                ("_m2", "_pct", "_count")
            ):
                row[field] = None
    evidence["status"] = RunState.VALIDATION_FAILED
    evidence["consumption_contract"] = {
        "authoritative_statuses": [],
        "rule": "Terminal validation failure: every finding is rejected and unusable.",
    }
    evidence["limitations"] = sorted(
        {*evidence.get("limitations", []), "terminal_validation_failure"}
    )
    for finding in evidence.get("findings", []):
        finding["status"] = Value.REJECTED
        finding["value"] = None
        finding["reason"] = reason
    return tables, evidence


def _geospatial_contract_payload(municipality):
    return {
        "contract_version": OUTPUT_CONTRACT_VERSION,
        "analytical_contract_version": ANALYTICAL_CONTRACT_VERSION,
        "municipality": municipality,
        "crs": {
            "analysis": "EPSG:5514",
            "web_geojson": "OGC:CRS84 (EPSG:4326 longitude, latitude)",
            "transformation": "pyproj via GeoPandas to_crs; canonical normalized GeoJSON",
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
        "statuses": {
            "authoritative": [Value.VALIDATED, Value.VALIDATED_WITH_LIMITATIONS],
            "non_authoritative": [Value.REJECTED, Value.UNAVAILABLE],
        },
        "upstream_spatial_contract": {
            "supported_contract_versions": sorted(SUPPORTED_UPSTREAM_SPATIAL_CONTRACTS),
            "rule": "Unsupported or unknown phase 8A spatial contracts fail closed; building points and mapped footprints are validated/counted independently; missing footprints leave occupied footprint area null, not zero.",
        },
        "plan_document_resolution_contract": {
            "official_metadata_priority": "Official NGÚP document metadata identity/status/effective date is preferred; explicit status or effective-date conflicts with a local adapter flag plan_document_conflict and exclude the unresolved version.",
            "supersession": "Explicit supersedes_plan_id relations and same-plan-family effective full plans resolve older full plans/amendments as superseded; unmerged amendment fragments are labelled amendment_fragment and consolidated_plan_complete=false.",
            "territorial_scope": "Accepted local plan geometry is clipped to the validated phase 8A municipality boundary; source_geometry_area_m2, clipped_area_m2 and boundary_clipped are recorded; polygons outside or belonging to another municipality are rejected.",
            "inventory_completeness": "Cross-layer duplicate (plan_id, area_id) is detected before quarantine; partial local adapter inventories are labelled available_local_adapter_partial and never validated as complete.",
            "excluded_statuses": [PlanStatus.DRAFT, PlanStatus.SUPERSEDED, PlanStatus.REPEALED, PlanStatus.NOT_YET_EFFECTIVE, "effective_date_unknown", "conflict_unresolved_excluded", "effective_conflict_unresolved"],
        },
        "regulation_contract": {
            "matching": "Regulations match exact plan_id and optional area_id only; area-ID-only matching across a different plan/document/version is forbidden; unscoped inputs without a verified plan scope remain unresolved.",
            "dates": "effective_date/valid_to are validated; regulation_date_status distinguishes open_ended_interval, bounded_interval, unknown_date_missing, unknown_start_date, malformed_date and inverted_interval; future, expired, malformed, orphan and rejected rules are excluded from eligibility.",
            "eligibility": "Area-level declared eligibility is preserved as declared_* fields but is not definitive; definitive residential eligibility requires applicable validated linked regulation(s); conflicts between area declaration and rules or among rules leave eligibility unknown with explicit conflict status.",
            "statuses": ["present", "present_with_limitations", "linked_not_applicable", Value.MISSING],
        },
        "constraint_fail_closed_policy": {
            "coverage_semantics_complete": sorted(COVERAGE_COMPLETE_SEMANTICS),
            "local_default": "local_adapter_unverified_coverage is unverified and cannot establish verified absence; complete local absence requires explicit complete semantics and documented coverage_scope.",
            "descriptor_identity": "Every constraint descriptor has a unique constraint_descriptor_id combining source, layer, legal group and subgroup; per-layer intersections and unions use the full descriptor identity.",
            "numeric_known": "Only descriptors with known accepted geometry may produce numeric intersections; unavailable, rejected, historical-coverage-unavailable and all-unknown descriptors yield null and are not counted available.",
            "partial_sources": "Partial inventories produce labelled lower-bound intersections and absence_authoritative=false; they never produce authoritative absence. Individual layers remain independently usable.",
            "coverage_statuses": [LayerCoverage.VERIFIED_ABSENT, LayerCoverage.OVERLAP, LayerCoverage.NO_DECLARED_OVERLAP, LayerCoverage.NO_OVERLAP_UNVERIFIED, LayerCoverage.OVERLAP_UNVERIFIED, LayerCoverage.PARTIAL_INVENTORY, LayerCoverage.FEATURES_REJECTED, LayerCoverage.GEOMETRY_REJECTED, LayerCoverage.ONLY_CURRENT, Coverage.UNAVAILABLE],
            "pagination": "Official ArcGIS pagination reconciles feature counts and unique feature IDs across pages; duplicate IDs, missing IDs or truncated/contradictory pages are incomplete source inventories, not evidence of absence.",
            "hard_failures": "Descriptor identity, layer-union, combined/category-union, overlap-dissolution, unavailable-vs-absence and evidence-source-reference checks are hard failures: validation_failed, all consumer findings/values gated, CLI nonzero, never reused.",
        },
        "legal_classification_contract": {
            "separate_axes": "legal_status, designation_status and construction_effect are separate; overlay intersection never determines permit eligibility or a standalone legal prohibition.",
            "bpej": "BPEJ feature validity intervals are parsed per feature; malformed/missing/inverted dates are not unbounded validity; protection classes require an official classification table effective on the requested date, otherwise classification_status=no_applicable_classification_table_for_date and legal_status/class are unavailable while dated geometry observation may remain.",
            "historical_mode": "Present-day undated service snapshots in historical mode carry historical_coverage_unavailable_current_snapshot_only and are not historical coverage or verified absence.",
            "flood": "Active flood zone is an official declared active zone (legally_binding); Q5/Q20/Q100/Q500 layers are descriptive return-period layers marked potentially_limiting, not automatically verified statutory prohibitions.",
        },
        "evidence_contract": {
            "source_references": "Direct and derived source_ids are exact; merged semicolon source references are split and every evidence source_id must resolve to a normalized source entry (hard failure otherwise).",
            "partial_counts": "Partial adapter/source inventories label observed counts as limited; unavailable/rejected values are null and unusable.",
            "terminal_gate": "Terminal validation_failed sets evidence status validation_failed and rejects every finding with value=null.",
        },
        "consumption_contract": {
            "authoritative_statuses": [Value.VALIDATED, Value.VALIDATED_WITH_LIMITATIONS],
            "rule": "Unavailable/rejected constraint or plan coverage is never zero; partial/unverified acceptance logs remain limited; rejected/unavailable values are unusable; terminal validation_failed rejects every finding and clears values.",
            "forbidden_interpretations": [
                "designated development land as legally available, buildable or feasible construction capacity",
                "unbuilt, agricultural, garden or forest land as available development land",
                "constraint intersection as a standalone legal prohibition or permit decision",
                "descriptive flood return-period layer as a verified statutory prohibition or construction ban",
                "occupied mapped building footprint as total floor area, dwelling count or housing capacity",
                "morphological or analytical overlay as a statutory designation",
                "missing regulation or document as validated permission",
                "declared area-level residential eligibility as definitive without an applicable validated linked regulation",
            ],
        },
        "date_semantics": {
            "rule": "Plan effective/validity dates, regulation date intervals, per-feature BPEJ validity, phase 8A parcel/building source dates and constraint source dates remain distinct; mixed/unknown dates are conditional or limited and never presented as same-date matches.",
            "as_of": "as_of date selects effective plan versions, regulation applicability and BPEJ feature validity/classification table; it is not a substitute for source dates.",
            "regulation_date_statuses": ["open_ended_interval", "bounded_interval", "unknown_date_missing", "unknown_start_date", "malformed_date", "inverted_interval"],
            "historical_source_rule": "Current-service snapshots in historical mode with undated metadata are marked current_snapshot_only and unavailable as historical coverage.",
        },
        "units_and_definitions": {
            "gross_area_m2": "validated plan polygon area; gross designated land is not construction capacity",
            "parcel_intersection_area_m2": "dissolved intersection with validated phase 8A parcels; registered categories are not physical land cover or available land",
            "occupied_footprint_area_m2": "dissolved intersection of mapped VFR building footprints with the plan area; not total floor area or capacity",
            "constraint_individual_intersection_sum_m2": "sum of per-layer dissolved intersections; may double count overlapping constraints and is diagnostic only",
            "combined_constraint_area_m2": "dissolved union of accepted available constraint layers intersecting the plan area; partial when sources are unavailable/limited; no double counting",
            LayerCoverage.VERIFIED_ABSENT: "no accepted feature intersects the municipality in a source declared complete for that territory; absence semantics are explicit",
            "unavailable": "source not verified; no zero substitution",
            "legal_status": "legally_binding, advisory, analytical, potentially_limiting, unknown",
        },
        "temporal_contract": {
            "row_fields": [
                "source_reference_date",
                "source_reference_dates",
                "temporal_compatibility",
                "effective_date",
            ],
            "statuses": [
                DateMatch.SAME_DATE,
                DateMatch.MIXED_DATES,
                DateMatch.UNKNOWN_DATE,
                "not_applicable_document_effective_date",
            ],
            "rules": "Every derived metric identifies its plan/parcel/building/constraint dates; unknown dates are not verified matches; BPEJ feature validity is evaluated as of the requested date.",
        },
        "layer_usability_contract": {
            "required_metadata_per_layer": [
                "source_id",
                "source_reference_date",
                "status",
                "legal_status",
            ],
            "missing_layer_semantics": "Unavailable constraint coverage is reported as unavailable/null, never zero; verified absence is a separate explicit status.",
            "repair_and_quarantine": "Local and official layers pass EPSG:5514/plausible-coordinate/valid-geometry/unique-ID postconditions with documented make_valid repairs and quarantine; rejected geometry is not exported.",
        },
        "scope_restrictions": [
            "no_residential_capacity_estimate",
            "no_housing_demand_comparison",
            "no_ownership_or_title_analysis",
            "no_development_readiness_or_feasibility_determination",
            "no_strategic_recommendations",
            "no_cross_domain_composition",
            "no_web_publication",
        ],
    }


def _write_report(
    destination,
    municipality,
    as_of,
    upstream,
    plan_documents,
    regulation_rows,
    inventory_rows,
    constraint_coverage_rows,
    summary_row,
    checks,
    limitations,
):
    lines = [
        f"# Územní plánování a prostorová omezení – {municipality.get('name')}",
        "",
        f"Období rozhodného data: {as_of.isoformat()}. Kód obce: {municipality.get('code')}. "
        f"Navázáno na validovaný výstup fáze 8A s analytickým otiskem "
        f"`{upstream['analytical_fingerprint']}`.",
        "",
        "Tento výstup popisuje stávající územně plánovací dokumentaci, její dostupnou "
        "strojově čitelnou geometrii, místní regulace a průniky s ověřenými parcelami, "
        "stavbami a prostorovými omezeními. Není odhadem rezidenční kapacity, "
        "srovnáním s poptávkou po bydlení, právním rozhodnutím ani strategickým "
        "doporučením. Navrhované plochy, nezastavěné pozemky ani průnik s omezením "
        "nejsou automaticky volným nebo realizovatelným stavebním pozemkem.",
        "",
        "## Územně plánovací dokumentace",
        "",
    ]
    if plan_documents:
        lines += [
            "| Dokument | Typ | Stav (úřední/vyřešený) | Datum účinnosti | Vyřešení/úplnost | Geometrie (přijaté/z původních) | Regulace | Zdroj |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        for row in plan_documents[:80]:
            official_status = row.get("official_plan_status") or ""
            resolved_status = row.get("plan_status") or ""
            status_text = (
                f"{official_status}/{resolved_status}"
                if official_status and official_status != resolved_status
                else resolved_status
            )
            raw_count = row.get("raw_feature_count")
            accepted_count = row.get("accepted_feature_count")
            geometry_text = row.get("geometry_availability") or ""
            if raw_count not in (None, "") or accepted_count not in (None, ""):
                geometry_text = f"{geometry_text} ({accepted_count}/{raw_count})"
            lines.append(
                f"| {row.get('document_name') or ''} | {row.get('document_type') or ''} | "
                f"{status_text} | {row.get('effective_date') or 'neuvedeno'} | "
                f"{row.get('resolution_status') or ''} / "
                f"{row.get('document_completeness') or ''} | "
                f"{geometry_text} | "
                f"{row.get('regulations_status') or ''} | "
                f"{row.get('source_ids') or row.get('source_id') or ''} |"
            )
    else:
        lines.append(
            "Nebyly nalezeny ani zadány žádné dokumenty územního plánování. Toto "
            "neznamená, že obec nemá platný územní plán; zdrojová metadata nejsou k dispozici."
        )
    lines += [
        "",
        "Veřejný NGÚP poskytuje metadata a data nabytí účinnosti; strojově čitelné "
        "geometrické datasety a regulace nejsou v jeho veřejném seznamu jednotně "
        "publikovány. PDF ani rastrové výkresy nejsou převáděny na geometrii. "
        "Pro místní dokumentovaný adaptér GeoJSON/GeoPackage se přijímá pouze "
        "explicitní geometrie, identifikátory, stav a datum účinnosti.",
        "",
        "Úřední metadata NGÚP jsou upřednostněna pro identitu, stav a datum účinnosti; "
        "při výslovném rozporu mezi úředním a místním adaptérem je verze označena jako "
        "`conflict_unresolved_excluded` a do účinných metrik nevstupuje. Vztahy "
        "`supersedes_plan_id` a novější účinné úplné plány v rodině dokumentů nahrazují "
        "starší plány/změny; neúplné změnové fragmenty nejsou považovány za konsolidovaný "
        "plán. Návrhy, překonané verze a rozpory zůstávají v inventáři bez vstupu do "
        "účinných metrik. Místní geometrie ploch se ořezává na ověřenou hranici obce, "
        "původní i oříznutá plocha a příznak ořezu jsou zaznamenány; plochy zcela mimo "
        "obec nebo s jiným kódem obce jsou odmítnuty. Částečný inventář adaptéru zůstává "
        "označen jako částečný a nikdy není vydáván za ověřený úplný.",
        "",
        "Regulace se párují pouze přes přesný `plan_id` a volitelně `area_id`; "
        "náhradní párování podle samotného `area_id` napříč jiným plánem/verzí se "
        "nepoužívá. Budoucí, prošlé, chybně datované, osiřelé a odmítnuté regulace se "
        "do rezidenční způsobilosti nezapočítávají. Výslovně deklarovaná způsobilost "
        "plochy se uchovává jako `declared_residential_eligible`, ale definitivní "
        "způsobilost je uvedena jen při ověřené použitelné regulaci; rozpor mezi plochou "
        "a regulací nebo mezi regulacemi vede k `conflict_*` a stavu `unknown`.",
        "",
        "## Plochy a regulace",
        "",
    ]
    if inventory_rows:
        lines += [
            "| Plán | Plocha | Typ | Stav | Zahrnuto | Hrubá plocha (m²) | Parcely (m²) | Zastavěná stopa (m²) | Body staveb / stav stop | Kombinovaná omezení (m²) | Regulace / způsobilost |",
            "| --- | --- | --- | --- | --- | ---: | ---: | ---: | --- | ---: | --- |",
        ]
        for row in inventory_rows[:120]:
            footprint_text = (
                f"{_plain(row.get('occupied_footprint_area_m2'))}"
                if row.get("occupied_footprint_area_m2") is not None
                else ""
            )
            point_text = (
                f"{row.get('registered_building_point_count')}/"
                f"{row.get('footprint_data_status') or ''}"
                if row.get("registered_building_point_count") is not None
                else f"/{row.get('footprint_data_status') or ''}"
            )
            regulation_text = (
                f"{row.get('regulation_status') or ''} / "
                f"{row.get('residential_eligible') or ''} "
                f"({row.get('residential_eligibility_status') or ''})"
            )
            lines.append(
                f"| {row.get('plan_id') or ''} | {row.get('area_name') or row.get('area_id') or ''} | "
                f"{row.get('area_type') or ''} | {row.get('plan_status') or ''} | "
                f"{'ano' if row.get('analysis_included') else 'ne'} | "
                f"{_plain(row.get('gross_area_m2')) if row.get('gross_area_m2') is not None else ''} | "
                f"{_plain(row.get('parcel_intersection_area_m2')) if row.get('parcel_intersection_area_m2') is not None else ''} | "
                f"{footprint_text} | {point_text} | "
                f"{_plain(row.get('combined_constraint_area_m2')) if row.get('combined_constraint_area_m2') is not None else ''} | "
                f"{regulation_text} |"
            )
        lines += [
            "",
            "Návrhové, projednávané a překonané verze zůstávají v inventáři označené "
            "a do účinných prostorových průniků nevstupují. Chybějící regulace nejsou "
            "doplňovány; rezidenční způsobilost se bez výslovného pravidla neodvozuje.",
            "",
        ]
    else:
        lines += [
            "Nebyla získána žádná strojově čitelná geometrie ploch; inventář ploch je "
            "prázdný a průniky s parcelami, stavbami a omezeními nejsou vypočteny.",
            "",
        ]
    lines += [
        "## Prostorová omezení",
        "",
        "| Vrstva | Rodina | Právní stav | Stav pokrytí | Zdroj |",
        "| --- | --- | --- | --- | --- |",
    ]
    for row in constraint_coverage_rows:
        lines.append(
            f"| {row.get('constraint_layer_name') or ''} | {row.get('constraint_family') or ''} | "
            f"{row.get('legal_status') or ''} | {row.get('coverage_status') or ''} | "
            f"{row.get('constraint_source_id') or ''} |"
        )
    lines += [
        "",
        "Právně závazná omezení jsou vedena odděleně od poradních, analytických a "
        "potenciálně omezujících vrstev. `designation_status`, `construction_effect` "
        "a `legal_status` jsou samostatné osy; průnik s vrstvou není sám o sobě právním "
        "zákazem ani rozhodnutím o povolení. Aktivní záplavová zóna je úředně vyhlášená "
        "vrstva; vrstvy Q5/Q20/Q100/Q500 jsou popisné návratové periody vedené jako "
        "`potentially_limiting`, nikoli automaticky ověřený zákonný zákaz. Třídy ochrany "
        "BPEJ I–II nejsou automaticky nezastavitelné a jejich zařazení vyžaduje úřední "
        "tabulku účinnou k rozhodnému datu; chybějící BPEJ neznamená nezemědělskou půdu. "
        "Lesní pozemky jsou převzaty jako registrovaná kategorie 10 z ověřeného výstupu "
        "8A; ochranné pásmo lesa a celostátní vrstva technické infrastruktury nejsou "
        "veřejně dostupné jako jednotný strojově čitelný zdroj a jsou hlášeny jako "
        "nedostupné, není-li dodán místní adaptér.",
        "",
        "Chybějící, odmítnuté nebo všechny neznámé pokrytí zdroje je vždy `unavailable` "
        "s nulovou hodnotou průniku vyjádřenou jako `null`, nikdy jako nula, a takový "
        "zdroj se nepočítá mezi dostupné vrstvy. Výchozí místní adaptér bez doloženého "
        "ověřeného rozsahu je `local_adapter_unverified_coverage` a nezakládá ověřenou "
        "absenci. Ověřená absence je uvedena jen tam, kde to deklaruje sémantika pokrytí "
        "dané vrstvy. Částečný inventář poskytuje označený spodní odhad průniku, nikoli "
        "autoritativní absenci. Jednotlivé průniky se nesčítají do společného součtu bez "
        "rozpuštění: kombinované pokrytí je sjednocení numericky použitelných přijatých "
        "vrstev podle jedinečné identity deskriptoru, překryvy mezi vrstvami se "
        "nepočítají dvakrát. Kontrolní nesoulad identit, sjednocení nebo absencí je "
        "závažná chyba validace (`validation_failed`), která zneplatní všechny výstupy "
        "a znemožní jejich opětovné použití.",
        "",
        "## Souhrn a omezení",
        "",
        f"- Vrstvy omezení: celkem {summary_row.get('constraint_layer_count')}, "
        f"dostupné {summary_row.get('constraint_available_layer_count')}, "
        f"nedostupné {summary_row.get('constraint_unavailable_layer_count')}, "
        f"částečné {summary_row.get('constraint_partial_layer_count')}, "
        f"ověřená absence {summary_row.get('constraint_verified_absent_layer_count')}, "
        f"s překryvem {summary_row.get('constraint_overlap_layer_count')}.",
        f"- Účinné plochy: {summary_row.get('effective_plan_area_count')}; hrubý součet "
        f"{summary_row.get('effective_plan_gross_area_sum_m2')} m²; sjednocená plocha "
        f"{summary_row.get('effective_plan_dissolved_area_m2')} m²; překryv ploch "
        f"{summary_row.get('effective_plan_overlap_area_m2')} m².",
        f"- Stav: `{summary_row.get('status')}`. Omezení: "
        + (", ".join(limitations) if limitations else "žádná zaznamenaná omezení")
        + ".",
        f"- Místní inventář plánu: `{summary_row.get('local_plan_inventory_status') or 'neuvedeno'}`; "
        f"regulace: `{summary_row.get('regulations_status') or 'neuvedeno'}`; "
        f"body staveb: `{summary_row.get('upstream_building_status') or 'neuvedeno'}`.",
        "",
        "Hodnoty `unavailable`/`rejected` nejsou použitelné; hodnoty "
        "`validated_with_limitations` zůstávají omezené. Analytické výstupy jsou "
        "oddělené od `execution.json`, který uchovává časy a technické údaje o stažení.",
    ]
    (destination / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _summary_payload(
    *,
    municipality,
    as_of,
    upstream,
    plan_documents,
    local_plan_raw_count,
    accepted_plan_count,
    local_plan_inventory_status=Coverage.UNAVAILABLE,
    inventory_rows,
    descriptors,
    constraint_coverage_rows,
):
    code = str(municipality["code"])
    effective = [row for row in inventory_rows if row.get("analysis_included")]
    gross_sum = sum(float(row.get("gross_area_m2") or 0.0) for row in effective)
    # Placeholder values; caller fills dissolved geometric quantities using frames.
    policies = {id(descriptor): _descriptor_policy(descriptor) for descriptor in descriptors}
    numeric_descriptors = [
        descriptor
        for descriptor in descriptors
        if policies[id(descriptor)]["numeric_known"]
    ]
    summary = {
        "municipality_code": code,
        "municipality_name": municipality.get("name"),
        "as_of_date": as_of.isoformat(),
        "upstream_spatial_analytical_fingerprint": upstream.get("analytical_fingerprint"),
        "plan_document_count": len(plan_documents),
        "effective_plan_document_count": sum(
            1
            for row in plan_documents
            if row.get("is_land_use_plan") and row.get("plan_status") == PlanStatus.EFFECTIVE
        ),
        "draft_plan_document_count": sum(
            1
            for row in plan_documents
            if str(row.get("plan_status") or "").startswith(PlanStatus.DRAFT)
        ),
        "superseded_plan_document_count": sum(
            1
            for row in plan_documents
            if row.get("plan_status") == PlanStatus.SUPERSEDED
        ),
        "local_plan_feature_count": local_plan_raw_count,
        "accepted_local_plan_feature_count": accepted_plan_count,
        "effective_plan_area_count": len(effective),
        "draft_plan_area_count": sum(
            1 for row in inventory_rows if row.get("plan_status") == PlanStatus.DRAFT
        ),
        "superseded_plan_area_count": sum(
            1 for row in inventory_rows if row.get("plan_status") == PlanStatus.SUPERSEDED
        ),
        "excluded_plan_area_count": sum(
            1 for row in inventory_rows if not row.get("analysis_included")
        ),
        "effective_plan_gross_area_sum_m2": gross_sum if effective else None,
        "effective_plan_dissolved_area_m2": None,
        "effective_plan_overlap_area_m2": None,
        "effective_plan_parcel_intersection_area_m2": None,
        "effective_plan_occupied_footprint_area_m2": None,
        "effective_plan_occupied_footprint_building_count": None,
        "effective_plan_combined_constraint_area_m2": None,
        "effective_plan_combined_legally_binding_area_m2": None,
        "effective_plan_individual_constraint_sum_m2": None,
        "effective_plan_constraint_overlap_double_count_m2": None,
        "constraint_layer_count": len(descriptors),
        "constraint_available_layer_count": len(numeric_descriptors),
        "constraint_unavailable_layer_count": len(descriptors)
        - len(numeric_descriptors),
        "constraint_partial_layer_count": sum(
            1
            for descriptor in numeric_descriptors
            if not policies[id(descriptor)]["complete"]
        ),
        "constraint_verified_absent_layer_count": sum(
            1
            for descriptor in descriptors
            if policies[id(descriptor)]["absence_authoritative"]
        ),
        "constraint_overlap_layer_count": sum(
            1
            for descriptor in numeric_descriptors
            if descriptor.get("coverage_status")
            in {LayerCoverage.OVERLAP, LayerCoverage.OVERLAP_UNVERIFIED}
        ),
        "parcel_data_status": upstream["parcel_data_status"],
        "building_data_status": upstream["building_data_status"],
        "upstream_parcel_inventory_status": upstream.get("parcel_inventory_status"),
        "upstream_building_data_status": upstream.get("building_data_status"),
        "local_plan_inventory_status": local_plan_inventory_status,
        "regulations_status": None,
        "status": Value.VALIDATED_WITH_LIMITATIONS,
        "limitations": "",
    }
    return summary


def _fill_summary_geometry(
    summary,
    *,
    effective_geospatial_rows,
    upstream,
    descriptors,
    municipality_code,
):
    if not effective_geospatial_rows:
        summary["regulations_status"] = "unavailable_no_effective_plan_geometry"
        return summary
    geoms = [row["geometry"] for row in effective_geospatial_rows]
    union = shapely.union_all(geoms)
    gross_sum = float(summary.get("effective_plan_gross_area_sum_m2") or 0.0)
    summary["effective_plan_dissolved_area_m2"] = float(union.area)
    summary["effective_plan_overlap_area_m2"] = max(0.0, gross_sum - float(union.area))
    parcel_status = upstream["parcel_data_status"]
    if parcel_status == Coverage.UNAVAILABLE:
        summary["effective_plan_parcel_intersection_area_m2"] = None
    elif upstream["parcels"].empty:
        summary["effective_plan_parcel_intersection_area_m2"] = 0.0
    else:
        parcel_union = shapely.union_all(upstream["parcels"].geometry.to_numpy())
        summary["effective_plan_parcel_intersection_area_m2"] = float(
            union.intersection(parcel_union).area
        )
    footprint_status = upstream.get(
        "footprint_data_status", upstream["building_data_status"]
    )
    if footprint_status == Coverage.UNAVAILABLE:
        summary["effective_plan_occupied_footprint_area_m2"] = None
        summary["effective_plan_occupied_footprint_building_count"] = None
    elif upstream["building_footprints"].empty:
        summary["effective_plan_occupied_footprint_area_m2"] = (
            0.0 if footprint_status in {Coverage.COMPLETE, Coverage.AVAILABLE} else None
        )
        summary["effective_plan_occupied_footprint_building_count"] = (
            0 if footprint_status in {Coverage.COMPLETE, Coverage.AVAILABLE} else None
        )
    else:
        footprint_union = shapely.union_all(
            upstream["building_footprints"].geometry.to_numpy()
        )
        occupied = union.intersection(footprint_union)
        summary["effective_plan_occupied_footprint_area_m2"] = float(occupied.area)
        building_ids = set()
        if not upstream["building_footprints"].empty:
            for _, row in upstream["building_footprints"].iterrows():
                if row.geometry is not None and not row.geometry.is_empty:
                    if row.geometry.intersects(union) and float(
                        row.geometry.intersection(union).area
                    ) > SLIVER_M2:
                        building_ids.add(str(row.get("building_id") or ""))
        summary["effective_plan_occupied_footprint_building_count"] = len(building_ids)
    numeric_descriptors = [
        descriptor
        for descriptor in descriptors
        if _descriptor_policy(descriptor)["numeric_known"]
    ]

    def _combined(selected):
        if not selected:
            return None
        geometries = [
            geometry
            for descriptor in selected
            if descriptor.get("features") is not None
            and not descriptor["features"].empty
            for geometry in descriptor["features"].geometry
        ]
        if not geometries:
            return 0.0
        return float(union.intersection(shapely.union_all(geometries)).area)

    summary["effective_plan_combined_constraint_area_m2"] = _combined(
        numeric_descriptors
    )
    summary["effective_plan_combined_legally_binding_area_m2"] = _combined(
        [
            descriptor
            for descriptor in numeric_descriptors
            if descriptor.get("legal_status") == "legally_binding"
        ]
    )
    return summary


def _normalise_source_entry(
    entry,
    *,
    source_id=None,
    status=None,
    failure_class=None,
    coverage_note=None,
    coverage_status=None,
    legal_status=None,
):
    keys = [
        "provider",
        "family",
        "url",
        "metadata_url",
        "sha256",
        "dataset_reference_date",
        "reference_date_status",
        "version",
        "crs",
        "license",
        "license_url",
        "limitations",
        "failure_class",
        "coverage_note",
        "legal_status",
        "coverage_status",
        "designation_status",
        "construction_effect",
        "service_layer_name",
        "service_date_basis",
        "raw_feature_count",
        "accepted_feature_count",
        "local_inventory_status",
    ]
    record = {key: entry.get(key) for key in keys if key in entry}
    record["source_id"] = source_id or entry.get("source_id")
    record["status"] = status or entry.get("status")
    if failure_class is not None:
        record["failure_class"] = failure_class
    if coverage_note is not None:
        record["coverage_note"] = coverage_note
    if coverage_status is not None:
        record["coverage_status"] = coverage_status
    if legal_status is not None:
        record["legal_status"] = legal_status
    record.pop("local_path_in_execution_only", None)
    return record


def _assign_descriptor_ids(descriptors):
    occurrence = Counter()
    for descriptor in descriptors:
        base = (
            f"{descriptor.get('constraint_source_id')}:"
            f"{descriptor.get('constraint_layer_id')}:"
            f"{descriptor.get('legal_status')}:"
            f"{descriptor.get('constraint_family')}"
        )
        occurrence[base] += 1
        suffix = "" if occurrence[base] == 1 else f"#{occurrence[base]}"
        descriptor["constraint_descriptor_id"] = f"{base}{suffix}"
    ids = [descriptor["constraint_descriptor_id"] for descriptor in descriptors]
    if len(ids) != len(set(ids)):
        raise ValueError("Constraint descriptor identities are not unique")
    return descriptors


def _unavailable_local_constraint_descriptor(
    source_id,
    layer_id,
    municipality_code,
    failure_detail,
    issues,
):
    descriptor = {
        "municipality_code": str(municipality_code),
        "constraint_source_id": source_id,
        "constraint_layer_id": layer_id,
        "constraint_family": "other",
        "constraint_layer_name": f"Local constraint adapter layer {layer_id} (rejected)",
        "provider": "local documented constraint adapter",
        "legal_status": "unknown",
        "designation_status": "local_adapter_layer",
        "construction_effect": "not_determined_by_overlay",
        "legal_basis": None,
        "coverage_semantics": "local_adapter_unverified_coverage",
        "spatial_coverage_complete": False,
        "inventory_complete": False,
        "spatial_coverage_status": "rejected_geometry",
        "coverage_scope": "local adapter layer rejected before analysis",
        "source_id": source_id,
        "source_reference": failure_detail,
        "source_url": None,
        "source_reference_date": None,
        "reference_date_status": "not_available",
        "temporal_basis": "not_available",
        "source_date_known": False,
        "classification_status": None,
        "classification_effective_from": None,
        "crs": "EPSG:5514",
        "raw_feature_count": None,
        "accepted_feature_count": 0,
        "excluded_feature_count": None,
        "duplicate_quarantined_count": 0,
        "date_filtered_count": 0,
        "repaired_geometry_count": 0,
        "municipality_feature_count": 0,
        "municipality_covered_area_m2": None,
        "coverage_status": Coverage.UNAVAILABLE,
        "absence_semantics": _absence_semantics("unavailable", "local_adapter_unverified_coverage"),
        "absence_authoritative": False,
        "numeric_known": False,
        "source_status": Coverage.UNAVAILABLE,
        "failure_class": "source_invalid",
        "status": Value.UNAVAILABLE,
        "complete": False,
        "license": "local workspace adapter",
        "limitations": "Local adapter source failed validation; missing coverage is not verified absence.",
        "features": gpd.GeoDataFrame(
            columns=["geometry"], geometry="geometry", crs=METRIC_CRS
        ),
    }
    _issue(
        municipality_code,
        issues,
        "constraint_source_unavailable",
        layer=f"constraint:{source_id}",
        source_id=source_id,
        status=Value.VALIDATED_WITH_LIMITATIONS,
        detail=failure_detail,
    )
    return descriptor


def run(
    query,
    *,
    district=None,
    as_of=None,
    spatial_run=None,
    runs_root=SPATIAL_PLANNING_DEFAULT_RUNS_ROOT,
    out=SPATIAL_PLANNING_DEFAULT_OUT,
    cache=SPATIAL_PLANNING_DEFAULT_CACHE,
    plan_data=None,
    regulations=None,
    constraint_data=None,
    offline=False,
    refresh=False,
):
    if offline and refresh:
        raise ValueError("--offline and --refresh are mutually exclusive")
    as_of_date = (
        as_of if isinstance(as_of, date) else date.fromisoformat(str(as_of))
        if as_of is not None
        else date.today()
    )
    out, cache = Path(out), Path(cache)
    constraint_paths = []
    if constraint_data is not None:
        if isinstance(constraint_data, (str, Path)):
            constraint_paths = [Path(constraint_data)]
        else:
            constraint_paths = [Path(item) for item in constraint_data]
    invocation = {
        "query": query,
        "district": district,
        "as_of": as_of_date.isoformat(),
        "out": str(out),
        "cache": str(cache),
        "spatial_run": str(spatial_run) if spatial_run is not None else None,
        "runs_root": str(runs_root),
        "plan_data": str(plan_data) if plan_data is not None else None,
        "regulations": str(regulations) if regulations is not None else None,
        "constraint_data": [str(path) for path in constraint_paths],
        "offline": bool(offline),
        "refresh": bool(refresh),
    }
    issues = []
    execution_records = []
    execution_failures = {}
    local_inputs = []
    local_paths = []

    upstream = _load_spatial_dependencies(
        query,
        district=district,
        spatial_run=spatial_run,
        runs_root=runs_root,
        cache=cache,
        offline=offline,
        refresh=refresh,
    )
    _prepare_upstream_indexes(upstream)
    municipality = upstream["municipality"]
    code = str(municipality["code"])
    municipality_name = str(municipality.get("name") or "")
    boundary_union = upstream["boundary_union"]
    boundary_area = float(boundary_union.area)
    sources = {}

    def add_local_input(role, path):
        p = Path(path)
        digest = checksum(p) if p.is_file() else None
        entry = {
            "role": role,
            "sha256": digest,
            "suffix": p.suffix.casefold() if p.is_file() else None,
        }
        local_inputs.append(entry)
        local_paths.append({"role": role, "path": str(p), "sha256": digest})
        return digest

    sources["upstream_spatial_run"] = _normalise_source_entry(
        {
            "source_id": "upstream_spatial_run",
            "provider": "municipal_framework spatial (phase 8A)",
            "family": "spatial_8a_upstream",
            "url": "phase8a://validated-spatial-run",
            "metadata_url": None,
            "sha256": upstream["analytical_fingerprint"],
            "dataset_reference_date": None,
            "reference_date_status": "field_level_in_phase8a_outputs",
            "version": (
                "spatial_contract:"
                + str(upstream["geospatial_contract"].get("contract_version"))
            ),
            "crs": "EPSG:5514/EPSG:4326",
            "license": "derived from phase 8A pinned public sources",
            "license_url": "",
            "limitations": (
                "Validated phase 8A output reused as upstream dependency; its source "
                "dates and limitations remain applicable."
            ),
            "status": Coverage.AVAILABLE,
            "failure_class": None,
            "coverage_note": "validated_phase8a_upstream",
            "legal_status": None,
            "coverage_status": "validated_upstream",
        }
    )

    # 1. Official NGÚP planning document registry metadata.
    ngup_result = planning_sources.discover_ngup(
        code,
        municipality_name,
        cache,
        as_of=as_of_date,
        offline=offline,
        refresh=refresh,
    )
    execution_records.extend(ngup_result.get("records") or [])
    if ngup_result.get("failure"):
        execution_failures["ngup_document_search"] = ngup_result["failure"]
        _issue(
            code,
            issues,
            "ngup_plan_registry_unavailable",
            layer="ngup_document_search",
            source_id="ngup_document_search",
            status=Value.VALIDATED_WITH_LIMITATIONS,
            detail=(
                "NGÚP public document registry unavailable: "
                f"{ngup_result['failure'].get('reason_class')}"
            ),
        )
    ngup_entry = dict(ngup_result["analytical"])
    sources["ngup_document_search"] = _normalise_source_entry(
        ngup_entry,
        source_id="ngup_document_search",
        status=ngup_result["status"],
        failure_class=(ngup_result.get("failure") or {}).get("reason_class"),
        coverage_note=(
            f"documents={len(ngup_result.get('documents') or [])}; "
            f"raw={ngup_result.get('analytical', {}).get('raw_document_count')}"
        ),
        coverage_status="available_metadata_only"
        if ngup_result["status"] == Coverage.AVAILABLE
        else Coverage.UNAVAILABLE,
        legal_status=None,
    )

    # 2. Documented local plan and regulations adapters.
    accepted_plan = gpd.GeoDataFrame(
        columns=[
            "plan_id",
            "area_id",
            "area_name",
            "area_type",
            "plan_status",
            "applicability_status",
            "analysis_included",
            "geometry",
        ],
        geometry="geometry",
        crs=METRIC_CRS,
    )
    local_plan_source = None
    local_plan_raw_count = 0
    local_plan_accepted_count = 0
    local_plan_raw_normalized = gpd.GeoDataFrame(
        columns=["plan_feature_key", "plan_id", "area_id", "geometry"],
        geometry="geometry",
        crs=METRIC_CRS,
    )
    rejected_plan_rows = []
    if plan_data is not None:
        add_local_input("plan_data", plan_data)
        try:
            processed = _process_local_plan_data(
                Path(plan_data),
                issues,
                code,
                municipality_name,
                as_of_date,
                boundary_union=boundary_union,
            )
            accepted_plan = processed["accepted"]
            local_plan_source = processed["source_record"]
            local_plan_raw_count = processed["raw_count"]
            local_plan_accepted_count = processed["accepted_count"]
            local_plan_raw_normalized = processed["raw_normalized"]
            rejected_plan_rows = processed["rejected_rows"]
            sources[local_plan_source["source_id"]] = _normalise_source_entry(
                local_plan_source
            )
        except (ValueError, OSError, KeyError, json.JSONDecodeError) as error:
            p = Path(plan_data)
            digest = checksum(p) if p.is_file() else None
            source_id = _local_source_id(
                "local_plan", digest or hashlib.sha256(b"local-plan-failure").hexdigest()
            )
            local_plan_source = _normalise_source_entry(
                {
                    "source_id": source_id,
                    "provider": "local documented planning adapter",
                    "family": "plan_geometry_local_adapter",
                    "url": f"local-adapter+sha256:{digest}" if digest else "local-adapter:invalid",
                    "metadata_url": None,
                    "sha256": digest,
                    "dataset_reference_date": None,
                    "reference_date_status": "not_available",
                    "version": "local-adapter:invalid",
                    "crs": "EPSG:5514",
                    "license": "local workspace adapter",
                    "license_url": "",
                    "limitations": "Local plan adapter failed validation; no geometry accepted.",
                    "status": Value.REJECTED,
                    "failure_class": "source_invalid",
                    "coverage_note": error.__class__.__name__,
                    "legal_status": None,
                    "coverage_status": "rejected",
                }
            )
            sources[source_id] = local_plan_source
            _issue(
                code,
                issues,
                "local_plan_adapter_rejected",
                layer="local_plan_adapter",
                source_id=source_id,
                status=Value.VALIDATED_WITH_LIMITATIONS,
                detail=f"Local plan adapter rejected: {error.__class__.__name__}",
            )
            execution_failures[source_id] = {
                "reason_class": "source_invalid",
                "message": str(error),
            }
    external_regulation_records = []
    regulations_source = None
    citation_config, citation_inputs, citation_issues = None, {}, []
    if regulations is not None:
        p = Path(regulations)
        digest = None
        try:
            if not p.is_file():
                raise ValueError("Regulations adapter must be a readable file")
            content = p.read_bytes()
            identity = review_input_identity("regulations", p, content)
            digest = identity["sha256"]
            payload = json.loads(content.decode("utf-8")) if p.suffix.casefold() == ".json" else None
            citation_config, citation_inputs, citation_issues = load_review_inputs(p, payload)
            (
                external_regulation_records,
                regulations_source,
                _reg_raw,
            ) = _read_regulations_adapter(
                p, content, payload, digest, issues, code, municipality_name, as_of_date
            )
            sources[regulations_source["source_id"]] = _normalise_source_entry(
                regulations_source
            )
        except (ValueError, OSError, KeyError) as error:
            source_id = _local_source_id(
                "local_regulations",
                digest or hashlib.sha256(b"regulations-failure").hexdigest(),
            )
            regulations_source = _normalise_source_entry(
                {
                    "source_id": source_id,
                    "provider": "local documented regulations adapter",
                    "family": "plan_regulations_local_adapter",
                    "url": f"local-adapter+sha256:{digest}" if digest else "local-adapter:invalid",
                    "metadata_url": None,
                    "sha256": digest,
                    "dataset_reference_date": None,
                    "reference_date_status": "not_available",
                    "version": "local-adapter:invalid",
                    "crs": "not_applicable",
                    "license": "local workspace adapter",
                    "license_url": "",
                    "limitations": "Local regulations adapter failed validation.",
                    "status": Value.REJECTED,
                    "failure_class": "source_invalid",
                    "coverage_note": error.__class__.__name__,
                    "legal_status": None,
                    "coverage_status": "rejected",
                }
            )
            sources[source_id] = regulations_source
            _issue(
                code,
                issues,
                "local_regulations_adapter_rejected",
                layer="local_regulations_adapter",
                source_id=source_id,
                status=Value.VALIDATED_WITH_LIMITATIONS,
                detail=f"Local regulations adapter rejected: {error.__class__.__name__}",
            )
            execution_failures[source_id] = {
                "reason_class": "source_invalid",
                "message": str(error),
            }
        identity = {"role": "regulations", "sha256": digest, "suffix": p.suffix.casefold() if digest else None}
        local_inputs.append(identity)
        local_paths.append({**identity, "path": str(p)})
        for role, (path, content) in citation_inputs.items():
            identity = review_input_identity(role, path, content)
            local_inputs.append(identity)
            local_paths.append({**identity, "path": str(path)})
    local_plan_documents = (
        _local_plan_document_rows(
            local_plan_raw_normalized,
            accepted_plan,
            local_plan_source,
            raw_count=local_plan_raw_count,
            accepted_count=local_plan_accepted_count,
            as_of=as_of_date,
            municipality=municipality,
            issues=issues,
        )
        if local_plan_source is not None and not local_plan_raw_normalized.empty
        else []
    )
    plan_documents = _resolve_plan_documents(
        ngup_result.get("documents") or [],
        local_plan_documents,
        as_of=as_of_date,
        municipality=municipality,
        issues=issues,
    )
    accepted_plan, rejected_plan_rows = _apply_plan_resolution(
        accepted_plan, rejected_plan_rows, plan_documents, as_of_date
    )
    citation_review = None
    if citation_config is not None:
        effective_areas = _citation_plan_areas(accepted_plan, plan_documents)
        citation_review = review_planning_assertions(
            citation_config, citation_inputs, citation_issues, effective_areas, code
        )
        for issue in citation_review["configuration_issues"]:
            _issue(
                code, issues, "citation_review_configuration_invalid",
                layer="local_regulations_adapter", source_id="plan_regulations",
                status=Value.VALIDATED_WITH_LIMITATIONS, detail=issue,
            )
    external_regulation_rows = (
        _external_regulations_rows(
            external_regulation_records,
            regulations_source,
            accepted_plan,
            plan_documents,
            as_of_date,
            municipality,
            issues,
        )
        if regulations_source is not None and regulations_source.get("status") == Coverage.AVAILABLE
        else []
    )
    inline_regulation_rows = (
        _inline_regulations_rows(
            accepted_plan,
            local_plan_source,
            plan_documents,
            municipality,
            as_of_date,
            issues,
        )
        if local_plan_source is not None and local_plan_source.get("status") == Coverage.AVAILABLE
        else []
    )
    regulation_rows = _combine_regulations(
        external_regulation_rows,
        inline_regulation_rows,
        issues,
        code,
    )
    regulation_linkage = _link_regulations(
        accepted_plan, regulation_rows, plan_documents, municipality, issues
    )

    # 3. Official and local spatial constraint layers.
    descriptors = []
    margin = 25.0
    minx, miny, maxx, maxy = boundary_union.bounds
    query_bbox = (minx - margin, miny - margin, maxx + margin, maxy + margin)
    for kind in planning_sources.CONSTRAINT_LAYER_ORDER:
        result = planning_sources.acquire_arcgis_layer(
            kind,
            code,
            query_bbox,
            cache,
            offline=offline,
            refresh=refresh,
        )
        execution_records.extend(result.get("records") or [])
        if result.get("failure"):
            execution_failures[kind] = result["failure"]
            _issue(
                code,
                issues,
                "constraint_source_unavailable",
                layer=f"constraint:{kind}",
                source_id=kind,
                status=Value.VALIDATED_WITH_LIMITATIONS,
                detail=(
                    "Official constraint layer unavailable: "
                    f"{result['failure'].get('reason_class')}"
                ),
            )
        layer_descriptors = _official_result_descriptors(
            kind,
            result,
            municipality_code=code,
            boundary_union=boundary_union,
            boundary_area=boundary_area,
            as_of=as_of_date,
            issues=issues,
        )
        descriptors.extend(layer_descriptors)
        analytical = dict(result["analytical"])
        coverage_statuses = sorted(
            {item.get("coverage_status") for item in layer_descriptors if item.get("coverage_status")}
        )
        source_entry = _normalise_source_entry(
            analytical,
            source_id=kind,
            status=result["status"],
            failure_class=(result.get("failure") or {}).get("reason_class"),
            coverage_note=(
                f"raw_features={analytical.get('raw_feature_count')}; "
                f"pages={analytical.get('page_count')}; "
                f"layer_statuses={';'.join(coverage_statuses)}"
            ),
            coverage_status=";".join(coverage_statuses) or Coverage.UNAVAILABLE,
            legal_status=analytical.get("legal_status"),
        )
        sources[kind] = source_entry
    for path_index, path in enumerate(constraint_paths):
        add_local_input("constraint_data", path)
        try:
            local_descriptors, local_source_records = _local_constraint_descriptors(
                path,
                municipality_code=code,
                boundary_union=boundary_union,
                boundary_area=boundary_area,
                issues=issues,
            )
            descriptors.extend(local_descriptors)
            for record in local_source_records:
                normalized = _normalise_source_entry(record)
                sources[normalized["source_id"]] = normalized
        except (ValueError, OSError, KeyError, json.JSONDecodeError) as error:
            digest = checksum(path) if Path(path).is_file() else None
            source_id = _local_source_id(
                "local_constraint",
                digest or hashlib.sha256(f"constraint-failure-{path_index}".encode()).hexdigest(),
            )
            sources[source_id] = _normalise_source_entry(
                {
                    "source_id": source_id,
                    "provider": "local documented constraint adapter",
                    "family": "constraint_local_adapter",
                    "url": f"local-adapter+sha256:{digest}" if digest else "local-adapter:invalid",
                    "metadata_url": None,
                    "sha256": digest,
                    "dataset_reference_date": None,
                    "reference_date_status": "not_available",
                    "version": "local-adapter:invalid",
                    "crs": "EPSG:5514",
                    "license": "local workspace adapter",
                    "license_url": "",
                    "limitations": "Local constraint adapter failed validation; coverage unavailable.",
                    "status": Value.UNAVAILABLE,
                    "failure_class": "source_invalid",
                    "coverage_note": error.__class__.__name__,
                    "legal_status": "unknown",
                    "coverage_status": Coverage.UNAVAILABLE,
                }
            )
            descriptors.append(
                _unavailable_local_constraint_descriptor(
                    source_id,
                    f"local_constraint_failed_{path_index + 1}",
                    code,
                    f"Local constraint adapter rejected: {error.__class__.__name__}",
                    issues,
                )
            )
            execution_failures[source_id] = {
                "reason_class": "source_invalid",
                "message": str(error),
            }
    forest_descriptor = _forest_land_descriptor(
        upstream,
        municipality_code=code,
        boundary_union=boundary_union,
        boundary_area=boundary_area,
        issues=issues,
    )
    descriptors.append(forest_descriptor)
    forest_spec = planning_sources.source_spec("forest_land_8a")
    parcels_hash = (upstream.get("analytical_files") or {}).get("parcels.parquet")
    sources["forest_land_8a"] = _normalise_source_entry(
        {
            "source_id": "forest_land_8a",
            "provider": forest_spec["provider"],
            "family": "forest",
            "url": forest_spec["url"],
            "metadata_url": None,
            "sha256": parcels_hash,
            "dataset_reference_date": None,
            "reference_date_status": "phase8a_field_level_reference_dates",
            "version": f"phase8a:{upstream['analytical_fingerprint'][:12]}",
            "crs": "EPSG:5514",
            "license": forest_spec["license"],
            "license_url": forest_spec["license_url"],
            "limitations": forest_spec["limitations"],
            "status": Coverage.AVAILABLE
            if forest_descriptor.get("source_status") in {Coverage.AVAILABLE, "available_with_limitations"}
            else Value.PARTIAL
            if forest_descriptor.get("source_status") == Coverage.PARTIAL
            else Value.UNAVAILABLE,
            "failure_class": forest_descriptor.get("failure_class"),
            "coverage_note": (
                f"raw_features={forest_descriptor.get('raw_feature_count')}; "
                f"accepted_features={forest_descriptor.get('accepted_feature_count')}"
            ),
            "legal_status": forest_descriptor.get("legal_status"),
            "coverage_status": forest_descriptor.get("coverage_status"),
        }
    )
    for kind, failure_class, detail in (
        (
            "forest_protection_zone",
            "public_access_restricted",
            "Official 30 m forest protection zone dataset is not publicly available as a downloadable machine-readable layer",
        ),
        (
            "infrastructure_national",
            "no_public_dataset",
            "No unified official public national infrastructure protection-zone layer discovered",
        ),
    ):
        descriptor = _unavailable_placeholder_descriptor(
            kind,
            municipality_code=code,
            failure_class=failure_class,
            detail=detail,
            issues=issues,
        )
        descriptors.append(descriptor)
        spec = planning_sources.source_spec(kind)
        sources[kind] = _normalise_source_entry(
            {
                "source_id": kind,
                "provider": spec["provider"],
                "family": spec["family"],
                "url": spec.get("url"),
                "metadata_url": None,
                "sha256": None,
                "dataset_reference_date": None,
                "reference_date_status": "not_available",
                "version": "unavailable_public_source",
                "crs": spec.get("crs"),
                "license": spec.get("license"),
                "license_url": spec.get("license_url"),
                "limitations": spec.get("limitations"),
                "status": Value.UNAVAILABLE,
                "failure_class": failure_class,
                "coverage_note": detail,
                "legal_status": spec.get("legal_status"),
                "coverage_status": Coverage.UNAVAILABLE,
            }
        )
    _assign_descriptor_ids(descriptors)
    constraint_coverage_rows = _constraint_coverage_rows(descriptors, code)
    (
        inventory_rows,
        parcel_intersection_rows,
        building_intersection_rows,
        constraint_intersection_rows,
        geospatial_plan_rows,
    ) = _build_inventory_rows(
        accepted_plan,
        regulation_linkage,
        plan_documents,
        descriptors,
        upstream,
        municipality,
        as_of_date,
        issues,
        rejected_plan_rows=rejected_plan_rows,
    )

    # Update plan-document regulation status where local geometry is present.
    regulation_status_by_plan = {}
    included_inventory_rows = [
        row for row in inventory_rows if row.get("analysis_included")
    ]
    for plan_id, group in pd.DataFrame(included_inventory_rows).groupby("plan_id") if included_inventory_rows else []:
        statuses = set(group["regulation_status"].astype(str))
        if statuses <= {"present"}:
            regulation_status_by_plan[str(plan_id)] = "present"
        elif Value.MISSING in statuses:
            regulation_status_by_plan[str(plan_id)] = "partial_or_missing"
        else:
            regulation_status_by_plan[str(plan_id)] = "present_with_limitations"
    for document in plan_documents:
        if document.get("geometry_availability") in {
            "available_local_adapter",
            "available_local_adapter_partial",
        }:
            status_value = regulation_status_by_plan.get(str(document.get("plan_id")))
            if status_value:
                document["regulations_status"] = status_value
                if status_value != "present" and document.get("status") == Value.VALIDATED:
                    document["status"] = Value.VALIDATED_WITH_LIMITATIONS

    constraint_geospatial_rows = _constraint_geospatial_rows(descriptors, code)
    combined_geospatial_rows = _combined_constraint_rows(descriptors, code)

    summary = _summary_payload(
        municipality=municipality,
        as_of=as_of_date,
        upstream=upstream,
        plan_documents=plan_documents,
        local_plan_raw_count=local_plan_raw_count,
        accepted_plan_count=local_plan_accepted_count,
        local_plan_inventory_status=(
            local_plan_source.get("local_inventory_status", Coverage.UNAVAILABLE)
            if local_plan_source is not None
            else Coverage.UNAVAILABLE
        ),
        inventory_rows=inventory_rows,
        descriptors=descriptors,
        constraint_coverage_rows=constraint_coverage_rows,
    )
    effective_geospatial = [
        row for row in geospatial_plan_rows if row.get("analysis_included")
    ]
    _fill_summary_geometry(
        summary,
        effective_geospatial_rows=effective_geospatial,
        upstream=upstream,
        descriptors=descriptors,
        municipality_code=code,
    )
    effective_inventory = [row for row in inventory_rows if row.get("analysis_included")]
    individual_values = [
        float(row["constraint_individual_intersection_sum_m2"])
        for row in effective_inventory
        if row.get("constraint_individual_intersection_sum_m2") is not None
    ]
    summary["effective_plan_individual_constraint_sum_m2"] = (
        float(sum(individual_values)) if individual_values else None
    )
    combined_summary = summary.get("effective_plan_combined_constraint_area_m2")
    summary["effective_plan_constraint_overlap_double_count_m2"] = (
        max(0.0, sum(individual_values) - combined_summary)
        if individual_values and combined_summary is not None
        else None
    )
    if not effective_inventory:
        summary["regulations_status"] = "unavailable_no_effective_plan_geometry"
    elif any(row.get("regulation_status") == "missing" for row in effective_inventory):
        summary["regulations_status"] = "partial_or_missing"
    elif any(
        row.get("regulation_status") == "present_with_limitations"
        for row in effective_inventory
    ):
        summary["regulations_status"] = "present_with_limitations"
    else:
        summary["regulations_status"] = "present"

    limitations = []
    if ngup_result["status"] != Coverage.AVAILABLE:
        limitations.append("ngup_plan_registry_unavailable")
    if not effective_inventory:
        limitations.append(
            "no_effective_machine_readable_plan_geometry; PDF/raster plans not converted"
        )
    elif any(
        row.get("geometry_availability") != "available_local_adapter"
        for row in plan_documents
        if row.get("is_land_use_plan") and row.get("plan_status") == PlanStatus.EFFECTIVE
    ):
        limitations.append("some_effective_plan_documents_lack_machine_readable_geometry")
    if any(
        row.get("plan_status")
        in {PlanStatus.UNDATED, "effective_date_unknown", "status_unknown"}
        for row in plan_documents
    ):
        limitations.append("plan_documents_with_missing_or_unknown_effective_dates")
    if any(row.get("regulation_status") == "missing" for row in effective_inventory):
        limitations.append("plan_regulations_missing_for_some_effective_areas")
    if upstream["parcel_data_status"] != Coverage.COMPLETE:
        limitations.append(
            "phase8a_parcel_inventory_partial_or_unavailable"
            if upstream["parcel_data_status"] == Coverage.PARTIAL
            else "phase8a_parcel_inventory_unavailable"
        )
    if upstream["building_data_status"] != Coverage.COMPLETE:
        limitations.append(
            "phase8a_building_footprint_coverage_partial"
            if upstream["building_data_status"] == Coverage.PARTIAL
            else "phase8a_vfr_building_geometry_unavailable"
        )
    unavailable_layers = [
        descriptor
        for descriptor in descriptors
        if not _descriptor_policy(descriptor)["numeric_known"]
    ]
    partial_layers = [
        descriptor
        for descriptor in descriptors
        if _descriptor_policy(descriptor)["numeric_known"]
        and not _descriptor_policy(descriptor)["complete"]
    ]
    if unavailable_layers:
        limitations.append("constraint_sources_unavailable_or_restricted")
    if partial_layers:
        limitations.append("constraint_sources_partial_coverage")
    if any(row.get("overlap_with_other_effective_plan_areas_m2") for row in effective_inventory):
        limitations.append("overlapping_effective_plan_areas_dissolved_in_summaries")
    if any(
        row.get("temporal_compatibility")
        not in {DateMatch.SAME_DATE, "not_applicable_document_effective_date"}
        for row in effective_inventory
    ):
        limitations.append(DateMatch.MIXED_DATES)
    if any(
        issue.get("check")
        in {
            "duplicate_key_quarantined",
            "geometry_excluded",
            "geometry_type_excluded",
            "geometry_repaired",
            "missing_key_excluded",
            "plan_document_feature_metadata_conflict",
        }
        for issue in issues
    ):
        limitations.append("local_or_constraint_geometry_repair_or_quarantine_applied")
    if any(
        issue.get("check") == "plan_document_feature_metadata_conflict"
        for issue in issues
    ):
        limitations.append("plan_feature_document_metadata_conflict_quarantined")
    if any(row.get("status") == Value.VALIDATED_WITH_LIMITATIONS for row in plan_documents):
        if "plan_documents_include_limited_metadata_only_rows" not in limitations:
            limitations.append("plan_documents_include_limited_metadata_only_rows")
    limitations = sorted(set(limitations))
    checks = _build_checks(
        municipality,
        upstream,
        ngup_result,
        plan_documents,
        inventory_rows,
        regulation_rows,
        descriptors,
        constraint_intersection_rows,
        issues,
        as_of_date,
    )
    effective_geospatial_rows = [
        row for row in geospatial_plan_rows if row.get("analysis_included")
    ]
    checks.extend(
        _constraint_arithmetic_checks(
            effective_geospatial_rows,
            descriptors,
            inventory_rows,
            constraint_intersection_rows,
            code,
            as_of_date,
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
    for index, checklist in enumerate(checks, start=1):
        checklist["check_id"] = f"SPP-{index:04d}"
    hard_failures = [
        row
        for row in checks
        if row.get("status") == Value.REJECTED
        and row.get("check") in HARD_FAILURE_CHECKS
    ]
    if hard_failures:
        validation_status = RunState.VALIDATION_FAILED
        for row in hard_failures:
            limitation = f"hard_validation_failure:{row.get('check')}"
            if limitation not in limitations:
                limitations.append(limitation)
        limitations = sorted(set(limitations))
    else:
        validation_status = (
            RunState.COMPLETE
            if not limitations
            and all(row.get("status") == Check.PASSED for row in checks)
            else RunState.COMPLETE_WITH_LIMITATIONS
        )
    if validation_status == RunState.VALIDATION_FAILED:
        consumption_contract = {
            "authoritative_statuses": [],
            "rule": "Terminal validation failure: every finding is rejected and unusable.",
        }
    else:
        consumption_contract = {
            "authoritative_statuses": [Value.VALIDATED, Value.VALIDATED_WITH_LIMITATIONS],
            "rule": "Consumers must ignore rejected/unavailable findings and values; limited values stay limited; unavailable coverage is never zero.",
        }
    summary["status"] = (
        Value.VALIDATED
        if validation_status == RunState.COMPLETE
        else Value.REJECTED
        if validation_status == RunState.VALIDATION_FAILED
        else Value.VALIDATED_WITH_LIMITATIONS
    )
    summary["limitations"] = "; ".join(limitations)
    summary_row = [summary]
    evidence = _build_evidence(
        municipality,
        validation_status,
        inventory_rows,
        plan_documents,
        regulation_rows,
        descriptors,
        sources,
        limitations,
        as_of_date,
        constraint_intersection_rows=constraint_intersection_rows,
        consumption_contract=consumption_contract,
    )
    evidence_reference_check = _validate_evidence_source_references(
        evidence, sources, code, as_of_date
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
    for index, checklist in enumerate(checks, start=1):
        checklist["check_id"] = f"SPP-{index:04d}"
    if evidence_reference_check.get("status") == Value.REJECTED:
        validation_status = RunState.VALIDATION_FAILED
        evidence["status"] = RunState.VALIDATION_FAILED
        if "hard_validation_failure:evidence_source_reference_integrity" not in limitations:
            limitations.append("hard_validation_failure:evidence_source_reference_integrity")
            limitations = sorted(set(limitations))
        hard_failures.append(evidence_reference_check)
    if validation_status == RunState.VALIDATION_FAILED:
        consumption_contract = {
            "authoritative_statuses": [],
            "rule": "Terminal validation failure: every finding is rejected and unusable.",
        }
        summary["status"] = Value.REJECTED
    # Rebuild evidence with final status and append reference check to validation issues.
    source_coverage_rows = [
        _source_coverage_row(code, entry)
        for _, entry in sorted(sources.items())
    ]
    sources_output = {
        "verified_objects": {
            source_id: entry
            for source_id, entry in sorted(sources.items())
            if entry.get("status") == Coverage.AVAILABLE
        },
        "rejected_or_unavailable": {
            source_id: entry
            for source_id, entry in sorted(sources.items())
            if entry.get("status") != Coverage.AVAILABLE
        },
        "source_state": _normalised_source_state(sources),
        "local_inputs": [
            {"role": item["role"], "sha256": item["sha256"], "suffix": item["suffix"]}
            for item in local_inputs
        ],
        "retrieval_timestamp_location": "execution.json: source_acquisition.records.*.downloaded_at",
    }
    source_state = _normalised_source_state(sources)
    parameters_identity = {
        "municipality": {
            key: municipality.get(key)
            for key in ("code", "name", "district", "orp_name")
        },
        "as_of": as_of_date.isoformat(),
        "settings": {
            "sliver_m2": SLIVER_M2,
            "bpej_classification": planning_sources.bpej_classification()[0],
        },
        "upstream_spatial": {
            "analytical_fingerprint": upstream["analytical_fingerprint"],
            "contract_version": upstream["geospatial_contract"].get("contract_version"),
            "analytical_files": upstream["analytical_files"],
        },
        "local_inputs": sorted(
            [
                {
                    "role": item["role"],
                    "sha256": item["sha256"],
                    "suffix": item["suffix"],
                }
                for item in local_inputs
            ],
            key=lambda item: (item["role"], item["sha256"] or "", item["suffix"] or ""),
        ),
        "source_state": source_state,
    }
    identity_inputs = {
        "parameters": parameters_identity,
        "code": _code_hashes(),
        "runtime": _runtime_versions() | (
            {"pypdf": version("pypdf")} if citation_review is not None else {}
        ),
        "contract": {
            "analytical_contract_version": ANALYTICAL_CONTRACT_VERSION,
            "planning_output_contract_version": OUTPUT_CONTRACT_VERSION,
        },
    }
    digest = run_store.analytical_fingerprint(_json_ready(identity_inputs))
    execution = {
        "analytical_fingerprint": digest,
        "executed_at": datetime.now(UTC).isoformat(),
        "invocation": invocation,
        "source_acquisition": {
            "records": execution_records,
            "failures": execution_failures,
            "local_inputs": local_paths,
            "raw_error_location": "source_acquisition.failures.*.message",
        },
        "status": validation_status,
    }
    execution = _json_ready(execution)
    reused = run_store.reuse_recorded(
        out,
        digest,
        states=ACCEPTED_RUN_STATES,
        execution=execution,
        analytical_files=ANALYTICAL_OUTPUT_FILES,
    )
    if reused is not None:
        return reused, True

    tables = {
        "plan_documents.csv": sorted(
            plan_documents,
            key=lambda row: (
                str(row.get("plan_id") or ""),
                str(row.get("plan_status") or ""),
                str(row.get("effective_date") or ""),
                str(row.get("document_name") or ""),
            ),
        ),
        "plan_regulations.csv": regulation_rows,
        "development_area_inventory.csv": inventory_rows,
        "plan_parcel_intersections.csv": sorted(
            parcel_intersection_rows,
            key=lambda row: (
                str(row.get("plan_id") or ""),
                str(row.get("area_id") or ""),
                str(row.get("parcel_id") or ""),
            ),
        ),
        "plan_building_intersections.csv": sorted(
            building_intersection_rows,
            key=lambda row: (
                str(row.get("plan_id") or ""),
                str(row.get("area_id") or ""),
                str(row.get("building_id") or ""),
            ),
        ),
        "constraint_intersections.csv": sorted(
            constraint_intersection_rows,
            key=lambda row: (
                str(row.get("plan_id") or ""),
                str(row.get("area_id") or ""),
                str(row.get("constraint_source_id") or ""),
                str(row.get("constraint_layer_id") or ""),
                str(row.get("legal_status") or ""),
            ),
        ),
        "constraint_coverage.csv": constraint_coverage_rows,
        "source_coverage.csv": source_coverage_rows,
        "planning_summary.csv": summary_row,
        "planning_validation.csv": checks,
    }
    if validation_status == RunState.VALIDATION_FAILED:
        tables, evidence = _apply_terminal_failure_gating(
            tables, evidence, hard_failures
        )
        summary = tables["planning_summary.csv"][0]
        summary_row = [summary]
        inventory_rows = tables["development_area_inventory.csv"]
        plan_documents = tables["plan_documents.csv"]
        regulation_rows = tables["plan_regulations.csv"]
        constraint_coverage_rows = tables["constraint_coverage.csv"]
        constraints_geo_rows = []
        plan_geo_rows = []
        combined_geo_rows = []
    else:
        constraints_geo_rows = constraint_geospatial_rows
        plan_geo_rows = geospatial_plan_rows
        combined_geo_rows = combined_geospatial_rows
    checks = tables["planning_validation.csv"]
    checks_summary = Counter(row.get("status") for row in checks)
    validation = {
        "status": validation_status,
        "municipality": municipality,
        "as_of": as_of_date.isoformat(),
        "upstream_spatial": {
            "analytical_fingerprint": upstream["analytical_fingerprint"],
            "validation_status": upstream["validation"].get("status"),
            "contract_version": upstream["geospatial_contract"].get("contract_version"),
        },
        "issues": issues,
        "limitations": limitations,
        "checks_summary": dict(sorted(checks_summary.items())),
        "source_coverage": {
            "available": sum(
                1 for entry in sources.values() if entry.get("status") == Coverage.AVAILABLE
            ),
            "unavailable_or_rejected": sum(
                1 for entry in sources.values() if entry.get("status") != Coverage.AVAILABLE
            ),
            "entries": source_coverage_rows,
        },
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
    if citation_review is not None:
        validation["regulation_citation_review"] = {
            **citation_review, "consumable": validation_status != RunState.VALIDATION_FAILED,
        }
    destination = run_store.start(out)
    for name, rows in tables.items():
        _write_csv(destination / name, rows, CSV_FIELDS[name])
    _write_json(destination / "validation.json", validation)
    _write_json(destination / "evidence.json", evidence)
    parameters = {
        "municipality": parameters_identity["municipality"],
        "as_of": as_of_date.isoformat(),
        "settings": parameters_identity["settings"],
        "source_state": source_state,
        "upstream_spatial": parameters_identity["upstream_spatial"],
        "local_inputs": parameters_identity["local_inputs"],
        "limitations": limitations,
        "assumptions": evidence["assumptions"],
        "output_contract_version": OUTPUT_CONTRACT_VERSION,
        "analytical_contract_version": ANALYTICAL_CONTRACT_VERSION,
        "scope_restrictions": _geospatial_contract_payload(municipality)[
            "scope_restrictions"
        ],
    }
    _write_json(destination / "parameters.json", parameters)
    _write_json(destination / "sources.json", sources_output)
    identity_payload = {**identity_inputs, "analytical_fingerprint": digest}
    _write_json(destination / "run_identity.json", identity_payload)
    _write_json(
        destination / "geospatial_contract.json",
        _geospatial_contract_payload(municipality),
    )
    _write_geospatial(destination, "development_areas", plan_geo_rows)
    _write_geospatial(destination, "constraint_layers", constraints_geo_rows)
    _write_geospatial(destination, "combined_constraints", combined_geo_rows)
    _write_report(
        destination,
        municipality,
        as_of_date,
        upstream,
        plan_documents,
        regulation_rows,
        inventory_rows,
        constraint_coverage_rows,
        summary,
        checks,
        limitations,
    )
    checkpoint = run_store.record(
        destination,
        digest,
        state=validation_status,
        execution=execution,
        analytical_files=ANALYTICAL_OUTPUT_FILES,
    )
    return checkpoint, False
