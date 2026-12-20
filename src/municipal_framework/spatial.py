# ruff: noqa: E501
"""Autonomous spatial analysis of existing municipal land and settlement structure."""

from __future__ import annotations

import csv
import hashlib
import json
import logging
import platform
import re
from collections import Counter, defaultdict
from datetime import UTC, date, datetime
from importlib.metadata import version
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

from municipal_framework import housing_quality, spatial_capacity
from municipal_framework.cz import normalize, spatial_sources
from municipal_framework.cz.demography_sources import identify, write_json
from municipal_framework.dependencies import artifact_fingerprint
from municipal_framework.profile import sha256
from municipal_framework.spatial_layers import (
    HECTARE,
    METRIC_CRS,
    SLIVER_M2,
    WEB_CRS,
    coordinate_extent,
    overlap_statistics,
    parcel_attribute_inventory,
    parcel_attributes,
    parcel_layers,
    ruian_layers,
    settlement_context,
)

LOG = logging.getLogger(__name__)
EXECUTION_METADATA_FILE = "execution.json"
SPATIAL_OUTPUT_CONTRACT_VERSION = "1.2.0"
ANALYTICAL_CONTRACT_VERSION = "1.2.0"
GEOPARQUET_SCHEMA_VERSION = "1.1.0"
OUTPUT_DIRECTORY = "results"
BOUNDARY_TOLERANCE_M2 = 5.0
GRID_SIZE_M = 200
GRID_MIN_BUILDINGS = 4
GRID_MIN_DWELLING_COVERAGE = 0.9
GRID_FAMILY_THRESHOLD = 0.8
CORE_DENSITY_THRESHOLD = 10.0
DOMINANT_SETTLEMENT_SHARE = 0.6
MIN_PLAUSIBLE_COMPLETION_YEAR = 1000
MAX_PLAUSIBLE_COMPLETION_YEAR = 2100
_UNSPECIFIED = object()
DEFAULT_DENSITY_SETTINGS = {
    "grid_size_m": 200,
    "grid_min_buildings": 4,
    "grid_min_dwelling_coverage": 0.9,
    "grid_family_threshold": 0.8,
    "core_density_threshold": 10.0,
    "dominant_settlement_share": 0.6,
}
PARCEL_SIZE_BANDS = [
    ("parcels_under_500_m2", 0.0, 500.0),
    ("parcels_500_1000_m2", 500.0, 1000.0),
    ("parcels_1000_5000_m2", 1000.0, 5000.0),
    ("parcels_5000_10000_m2", 5000.0, 10000.0),
    ("parcels_10000_plus_m2", 10000.0, float("inf")),
]
LAND_GROUPS = {
    "2": "agricultural",
    "3": "agricultural",
    "4": "agricultural",
    "5": "agricultural",
    "6": "agricultural",
    "7": "agricultural",
    "10": "forest",
    "11": "water",
    "13": "built_up",
    "14": "other",
}
LAND_GROUP_LABELS = {
    "agricultural": "zemědělská půda",
    "forest": "lesní pozemek",
    "water": "vodní plocha",
    "built_up": "zastavěná plocha a nádvoří",
    "other": "ostatní plocha",
    "missing": "neuvedená kategorie",
    "unmapped": "nepřiřazený kód",
}
STATUS_VALIDATED = "validated"
STATUS_LIMITED = "validated_with_limitations"
STATUS_UNAVAILABLE = "unavailable"
STATUS_REJECTED = "rejected"
ACCEPTED_STATUSES = {STATUS_VALIDATED, STATUS_LIMITED}
RESOLUTION_STATUSES = {"complete", "complete_with_limitations"}

CSV_FIELDS = {
    "territorial_structure.csv": [
        "municipality_code",
        "municipality_name",
        "district",
        "orp_name",
        "ruian_source_id",
        "ruian_reference_date",
        "municipality_area_m2",
        "municipality_area_ha",
        "territory_component_count",
        "cadastral_district_count",
        "cadastral_district_area_sum_m2",
        "cadastral_coverage_pct",
        "basic_settlement_unit_count",
        "municipality_part_count",
        "address_point_count",
        "address_points_outside_boundary",
        "registered_building_object_records",
        "registered_building_object_unique_codes",
        "registered_building_object_outside_boundary",
        "vfr_building_count",
        "vfr_residential_building_count",
        "vfr_family_building_count",
        "vfr_apartment_building_count",
        "vfr_other_residential_building_count",
        "vfr_non_residential_building_count",
        "vfr_unknown_use_building_count",
        "vfr_registered_dwelling_count",
        "vfr_completion_year_observed_count",
        "vfr_registered_footprint_area_m2",
        "vfr_mapped_residential_footprint_area_m2",
        "parcel_geometry_count",
        "parcel_attribute_count",
        "parcel_match_count",
        "parcel_declared_area_m2",
        "parcel_geometry_area_m2",
        "parcel_coverage_of_municipality_pct",
        "land_category_count",
        "residential_building_distribution_type",
        "dominant_municipality_part_code",
        "dominant_municipality_part_name",
        "dominant_municipality_part_share_pct",
        "morphological_core_cell_count",
        "morphological_peripheral_cell_count",
        "morphological_core_recorded_dwellings",
        "morphological_core_share_of_eligible_dwellings_pct",
        "gross_grid_density_median_recorded_dwellings_per_ha",
        "mapped_residential_footprint_coverage_pct",
        "net_residential_density_recorded_dwellings_per_ha",
        "net_residential_area_proxy_m2",
        "vfr_reference_date",
        "source_reference_dates",
        "temporal_compatibility",
        "vfr_mapped_residential_footprint_dissolved_area_m2",
        "vfr_mapped_residential_footprint_object_sum_m2",
        "vfr_mapped_residential_footprint_original_object_sum_m2",
        "vfr_mapped_residential_footprint_overlap_area_m2",
        "vfr_mapped_residential_footprint_outside_boundary_area_m2",
        "vfr_mapped_residential_footprint_cross_class_overlap_m2",
        "boundary_clipped_footprint_count",
        "parcel_geometry_area_raw_sum_m2",
        "parcel_geometry_area_dissolved_m2",
        "status",
        "limitations",
    ],
    "cadastral_districts.csv": [
        "municipality_code",
        "geography_level",
        "cadastral_code",
        "cadastral_name",
        "source_id",
        "source_status",
        "source_reference_date",
        "ruian_reference_date",
        "source_reference_dates",
        "temporal_compatibility",
        "ruian_area_m2",
        "ruian_area_ha",
        "geometry_parcel_count",
        "attribute_parcel_count",
        "matched_parcel_count",
        "geometry_only_count",
        "attribute_only_count",
        "geometry_area_m2",
        "geometry_area_raw_sum_m2",
        "geometry_area_dissolved_m2",
        "declared_area_m2",
        "declared_minus_geometry_area_m2",
        "source_reference_dates",
        "temporal_compatibility",
        "coverage_of_ruian_district_pct",
        "gap_to_ruian_district_m2",
        "outside_ruian_district_m2",
        "overlapping_parcel_above_sliver_m2",
        "overlapping_pair_count_above_sliver",
        "repaired_geometry_count",
        "excluded_geometry_count",
        "quarantined_duplicate_geometry_count",
        "quarantined_duplicate_attribute_count",
        "missing_attribute_count",
        "invalid_area_count",
        "zsj_count",
        "address_point_count",
        "building_object_count",
        "vfr_building_count",
        "vfr_residential_building_count",
        "uhdp_reference_date",
        "uhdp_total_parcel_count",
        "uhdp_total_area_m2",
        "uhdp_comparison_status",
        "land_category_registered_area_m2",
        "land_category_geometry_area_m2",
        "geometry_area_raw_sum_m2",
        "geometry_area_dissolved_m2",
        "records_raw",
        "removed_cross_district_duplicates",
        "status",
    ],
    "settlement_structure.csv": [
        "municipality_code",
        "geography_level",
        "geography_code",
        "geography_name",
        "cadastral_code",
        "cadastral_name",
        "area_m2",
        "area_ha",
        "geometry_component_count",
        "official_cadastral_relation",
        "related_municipality_part_codes_inferred",
        "related_municipality_parts_inferred",
        "related_zsj_codes_inferred",
        "related_cadastral_codes_inferred",
        "spatial_inference_basis",
        "address_point_count",
        "building_object_count",
        "address_point_count_basis",
        "building_object_count_basis",
        "vfr_building_count",
        "vfr_residential_building_count",
        "vfr_count_basis",
        "representative_point_x",
        "representative_point_y",
        "source_id",
        "reference_date",
        "source_reference_dates",
        "temporal_compatibility",
        "status",
    ],
    "land_categories.csv": [
        "municipality_code",
        "geography_level",
        "cadastral_code",
        "cadastral_name",
        "cadastral_reference_date",
        "category_code",
        "category_name",
        "category_group",
        "category_status",
        "registered_parcel_count",
        "registered_area_observed_count",
        "registered_area_m2",
        "registered_area_missing_count",
        "mapped_parcel_count",
        "geometry_area_m2",
        "denominator_registered_area_m2",
        "share_registered_area_pct",
        "denominator_geometry_area_m2",
        "share_geometry_area_pct",
        "uhdp_reference_date",
        "uhdp_parcel_count",
        "uhdp_area_m2",
        "comparison_status",
        "parcel_count_delta",
        "area_m2_delta",
        "registered_denominator_status",
        "geometry_denominator_status",
        "required_cadastral_district_count",
        "registered_count_observed_district_count",
        "registered_area_observed_district_count",
        "geometry_count_observed_district_count",
        "geometry_area_observed_district_count",
        "registered_count_coverage_pct",
        "registered_area_coverage_pct",
        "geometry_count_coverage_pct",
        "geometry_area_coverage_pct",
        "source_reference_dates",
        "temporal_compatibility",
        "source_id",
        "status",
    ],
    "parcel_statistics.csv": [
        "municipality_code",
        "geography_level",
        "cadastral_code",
        "cadastral_name",
        "source_id",
        "reference_date",
        "status",
        "ruian_district_area_m2",
        "geometry_parcel_count",
        "attribute_parcel_count",
        "matched_parcel_count",
        "geometry_only_count",
        "attribute_only_count",
        "geometry_area_m2",
        "geometry_area_raw_sum_m2",
        "geometry_area_dissolved_m2",
        "declared_area_m2",
        "declared_minus_geometry_area_m2",
        "source_reference_dates",
        "temporal_compatibility",
        "coverage_of_ruian_district_pct",
        "gap_to_ruian_district_m2",
        "outside_ruian_district_m2",
        "overlap_area_raw_m2",
        "overlap_area_above_sliver_m2",
        "overlapping_pair_count_above_sliver",
        "repaired_geometry_count",
        "excluded_geometry_count",
        "quarantined_duplicate_geometry_count",
        "quarantined_duplicate_attribute_count",
        "missing_attribute_count",
        "invalid_area_count",
        "categorized_geometry_coverage_pct",
        "parcel_area_mean_m2",
        "parcel_area_median_m2",
        "parcel_area_q25_m2",
        "parcel_area_q75_m2",
        "parcel_area_min_m2",
        "parcel_area_max_m2",
        "parcels_under_500_m2",
        "parcels_500_1000_m2",
        "parcels_1000_5000_m2",
        "parcels_5000_10000_m2",
        "parcels_10000_plus_m2",
        "cross_district_overlap_area_m2",
        "cross_district_overlap_pair_count",
        "available_cadastral_district_count",
        "requested_cadastral_district_count",
        "attribute_available_cadastral_district_count",
        "records_raw",
        "records_pre_cross_district_quarantine",
        "removed_cross_district_duplicates",
        "membership_excluded_count",
        "attribute_records_raw",
    ],
    "registered_building_statistics.csv": [
        "municipality_code",
        "geography_level",
        "geography_code",
        "geography_name",
        "residential_type",
        "building_count",
        "completion_year_observed_count",
        "completion_year_missing_count",
        "completion_year_median",
        "completion_year_min",
        "completion_year_max",
        "dwelling_count_observed_count",
        "dwelling_count_missing_count",
        "dwelling_count_sum",
        "dwelling_count_median",
        "dwelling_count_max",
        "dwelling_count_0_buildings",
        "dwelling_count_1_buildings",
        "dwelling_count_2_4_buildings",
        "dwelling_count_5_9_buildings",
        "dwelling_count_10_plus_buildings",
        "floor_count_observed_count",
        "floor_count_missing_count",
        "floor_count_sum",
        "floor_count_median",
        "registered_footprint_area_observed_count",
        "registered_footprint_area_missing_count",
        "registered_footprint_area_sum_m2",
        "registered_footprint_area_median_m2",
        "mapped_footprint_count",
        "mapped_footprint_missing_count",
        "mapped_footprint_sum_m2",
        "mapped_footprint_dissolved_area_m2",
        "mapped_footprint_object_sum_m2",
        "mapped_footprint_original_object_sum_m2",
        "mapped_footprint_overlap_area_m2",
        "mapped_footprint_outside_boundary_area_m2",
        "boundary_clipped_footprint_count",
        "footprint_coverage_pct",
        "geometry_status_verified_polygon_count",
        "geometry_status_repaired_footprint_count",
        "geometry_status_footprint_missing_count",
        "geometry_status_curved_footprint_excluded_count",
        "geometry_status_invalid_footprint_excluded_count",
        "geometry_status_unsupported_footprint_excluded_count",
        "geometry_status_outside_boundary_excluded_count",
        "source_reference_dates",
        "temporal_compatibility",
        "source_id",
        "reference_date",
        "status",
    ],
    "building_attribute_coverage.csv": [
        "municipality_code",
        "geography_level",
        "geography_code",
        "geography_name",
        "building_scope",
        "building_type",
        "attribute",
        "record_type",
        "category",
        "observed_count",
        "missing_count",
        "denominator",
        "coverage_pct",
        "category_count",
        "share_of_denominator_pct",
        "source_id",
        "reference_date",
        "source_reference_dates",
        "temporal_compatibility",
        "status",
    ],
    "residential_density.csv": [
        "municipality_code",
        "geographic_group",
        "composition",
        "metric",
        "value",
        "unit",
        "q25",
        "median",
        "q75",
        "cell_count",
        "denominator_m2",
        "denominator_definition",
        "sample_rule",
        "parameters",
        "edge_cell_count",
        "edge_cell_share_pct",
        "mean_cell_boundary_area_share_pct",
        "temporal_compatibility",
        "source_reference_dates",
        "status",
        "reference_date",
    ],
    "spatial_layer_validation.csv": [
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
    "source_coverage.csv": [
        "municipality_code",
        "source_id",
        "family",
        "status",
        "url",
        "metadata_url",
        "sha256",
        "dataset_reference_date",
        "version",
        "crs",
        "license",
        "license_url",
        "limitations",
        "failure_class",
        "coverage_note",
    ],
}
for _inventory_csv in (
    "land_categories.csv",
    "parcel_statistics.csv",
    "cadastral_districts.csv",
):
    CSV_FIELDS[_inventory_csv].extend(
        [
            "inventory_status",
            "inventory_complete_district_count",
            "raw_geometry_record_count",
            "accepted_geometry_record_count",
            "raw_attribute_record_count",
            "accepted_attribute_record_count",
        ]
    )
CSV_FIELDS = {name: list(dict.fromkeys(fields)) for name, fields in CSV_FIELDS.items()}
GEOSPATIAL_LAYERS = {
    "municipality_boundary": {
        "crs": "EPSG:5514",
        "web_crs": "EPSG:4326",
        "geometry_types": ["Polygon", "MultiPolygon"],
        "key": "municipality_code",
        "description": "Validated municipal boundary polygon/multipolygon.",
    },
    "cadastral_districts": {
        "crs": "EPSG:5514",
        "web_crs": "EPSG:4326",
        "geometry_types": ["Polygon", "MultiPolygon"],
        "key": "cadastral_code",
        "description": "RÚIAN cadastral district polygons with parcel coverage audit.",
    },
    "settlement_units": {
        "crs": "EPSG:5514",
        "web_crs": "EPSG:4326",
        "geometry_types": ["Polygon", "MultiPolygon"],
        "key": "zsj_code",
        "description": "Basic settlement unit (ZSJ) polygons with official and inferred relations.",
    },
    "parcels": {
        "crs": "EPSG:5514",
        "web_crs": "EPSG:4326",
        "geometry_types": ["Polygon", "MultiPolygon"],
        "key": "parcel_id",
        "description": "Accepted cadastral parcel geometries joined to declared parcel attributes.",
    },
    "building_points": {
        "crs": "EPSG:5514",
        "web_crs": "EPSG:4326",
        "geometry_types": ["Point"],
        "key": "building_id",
        "description": "VFR building definition points with registered attributes.",
    },
    "building_footprints": {
        "crs": "EPSG:5514",
        "web_crs": "EPSG:4326",
        "geometry_types": ["Polygon", "MultiPolygon"],
        "key": "building_id",
        "description": "VFR mapped building footprints; one feature per registered building.",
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

MUNICIPALITY_FIELDS = [
    "code",
    "name",
    "district",
    "orp_name",
]


def _json_ready(value):
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, (pd.Timestamp, datetime)):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _json_ready(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_ready(item) for item in value]
    if isinstance(value, Path):
        return value.as_posix()
    return value


def _plain(value):
    if value is None:
        return None
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float):
        if not np.isfinite(value):
            return None
        return value
    if isinstance(value, (pd.Timestamp, datetime)):
        return value.isoformat()
    if value is pd.NA or value is pd.NaT:
        return None
    try:
        if bool(pd.isna(value)) and not isinstance(value, (list, tuple, dict)):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    return value


def _write_csv(path, rows, fields):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(fields), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            output = {}
            for key in fields:
                value = _plain(row.get(key))
                if isinstance(value, (dict, list)):
                    value = json.dumps(value, ensure_ascii=False, sort_keys=True)
                output[key] = value
            writer.writerow(output)


def _write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(_json_ready(value), ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
    path.write_text(text + "\n", encoding="utf-8")


def _sort_key(row, keys):
    values = []
    for key in keys:
        value = row.get(key)
        values.append("" if value is None else str(value))
    return tuple(values)


def _canonical_geojson(frame, key, fields):
    ordered = frame.sort_values(key).reset_index(drop=True)
    web = ordered.to_crs(WEB_CRS)
    features = []
    for _, row in web.iterrows():
        geometry = row.geometry
        if geometry is None or geometry.is_empty:
            continue
        normalized = shapely.normalize(geometry)
        geometry_payload = json.loads(shapely.to_geojson(normalized))
        properties = {field: _plain(row.get(field)) for field in fields}
        features.append(
            {
                "type": "Feature",
                "id": _plain(row.get(key)),
                "properties": {k: properties[k] for k in sorted(properties)},
                "geometry": geometry_payload,
            }
        )
    return {
        "type": "FeatureCollection",
        "name": Path(key).name,
        "features": features,
    }


def _write_geospatial(destination, name, frame, properties):
    spec = GEOSPATIAL_LAYERS[name]
    target = destination / f"{name}.parquet"
    out = frame.sort_values(spec["key"]).reset_index(drop=True)
    if frame.empty:
        out = gpd.GeoDataFrame(
            {column: pd.Series(dtype=object) for column in properties},
            geometry=gpd.GeoSeries([], crs=METRIC_CRS),
            crs=METRIC_CRS,
        )
        out[spec["key"]] = pd.Series(dtype=object)
    out = gpd.GeoDataFrame(out, geometry="geometry", crs=METRIC_CRS)
    out.to_parquet(target, index=False, schema_version=GEOPARQUET_SCHEMA_VERSION)
    geojson = _canonical_geojson(out, spec["key"], properties)
    geojson_text = json.dumps(
        geojson, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    destination.joinpath(f"{name}.geojson").write_text(
        geojson_text + "\n", encoding="utf-8"
    )


def _mean_or_none(values):
    return float(np.mean(values)) if values else None


def _median_or_none(values):
    return float(np.median(values)) if values else None


def _quantile(values, q):
    return float(np.quantile(values, q)) if values else None


def _sum_or_none(values):
    return float(sum(values)) if values else None


def _safe_ratio(numerator, denominator):
    if numerator is None or denominator in (None, 0):
        return None
    return float(numerator) / float(denominator)


def _temporal_summary(dates):
    normalized = {
        str(key): (str(value) if value not in (None, "") else None)
        for key, value in dates.items()
    }
    if any(value is None for value in normalized.values()):
        status = "unknown_reference_date"
    elif len(set(normalized.values())) == 1:
        status = "same_reference_date"
    else:
        status = "mixed_reference_dates_conditional_cross_vintage"
    return {
        "status": status,
        "dates": normalized,
        "text": ";".join(
            f"{key}={value if value is not None else 'unknown'}"
            for key, value in sorted(normalized.items())
        ),
    }


def _density_settings(overrides=None):
    values = dict(DEFAULT_DENSITY_SETTINGS)
    if overrides:
        values.update(
            {key: value for key, value in overrides.items() if value is not None}
        )
    try:
        grid_size = float(values["grid_size_m"])
        min_buildings = int(values["grid_min_buildings"])
        min_coverage = float(values["grid_min_dwelling_coverage"])
        family_threshold = float(values["grid_family_threshold"])
        core_threshold = float(values["core_density_threshold"])
        dominant_share = float(values["dominant_settlement_share"])
    except (TypeError, ValueError) as error:
        raise ValueError(f"Invalid density settings: {values}") from error
    if not np.isfinite(grid_size) or grid_size <= 0:
        raise ValueError("grid_size_m must be positive and finite")
    if min_buildings != values["grid_min_buildings"] or min_buildings < 1:
        raise ValueError("grid_min_buildings must be an integer >= 1")
    if not np.isfinite(min_coverage) or not 0 < min_coverage <= 1:
        raise ValueError("grid_min_dwelling_coverage must be in (0, 1]")
    if not np.isfinite(family_threshold) or not 0 < family_threshold <= 1:
        raise ValueError("grid_family_threshold must be in (0, 1]")
    if not np.isfinite(core_threshold) or core_threshold <= 0:
        raise ValueError("core_density_threshold must be positive and finite")
    if not np.isfinite(dominant_share) or not 0 < dominant_share <= 1:
        raise ValueError("dominant_settlement_share must be in (0, 1]")
    return {
        "grid_size_m": grid_size if not grid_size.is_integer() else int(grid_size),
        "grid_min_buildings": min_buildings,
        "grid_min_dwelling_coverage": min_coverage,
        "grid_family_threshold": family_threshold,
        "core_density_threshold": core_threshold,
        "dominant_settlement_share": dominant_share,
    }


def _polygonal_only(geometry):
    if geometry is None or geometry.is_empty:
        return None
    if geometry.geom_type in {"Polygon", "MultiPolygon"} and geometry.is_valid:
        return geometry
    if geometry.geom_type == "GeometryCollection":
        parts = [
            part
            for part in geometry.geoms
            if part.geom_type in {"Polygon", "MultiPolygon"} and not part.is_empty
        ]
        if parts:
            merged = shapely.union_all(parts)
            if merged.geom_type in {"Polygon", "MultiPolygon"} and merged.is_valid:
                return merged
    return None


def _add_issue(issues, municipality_code, check, *, layer=None, source_id=None, status=STATUS_LIMITED, affected_count=None, detail="", **extra):
    item = {
        "municipality_code": municipality_code,
        "check": check,
        "layer": layer,
        "source_id": source_id or layer,
        "status": status,
        "affected_count": affected_count,
        "detail": detail,
    }
    item.update(extra)
    issues.append({key: value for key, value in item.items() if value is not None})


def _normalise_issue(issue, municipality_code):
    normalized = {
        "municipality_code": issue.get("municipality_code") or municipality_code,
        "check": issue.get("check"),
        "layer": issue.get("layer"),
        "source_id": issue.get("source_id") or issue.get("layer"),
        "status": issue.get("status", STATUS_LIMITED),
        "affected_count": issue.get("affected_count"),
        "detail": issue.get("detail"),
    }
    for key, value in issue.items():
        if key not in normalized and value is not None:
            normalized[key] = value
    return normalized


def _issue_totals(issues, layer, check=None):
    total = 0
    for issue in issues:
        if issue.get("layer") != layer:
            continue
        if check is not None and issue.get("check") != check:
            continue
        total += int(issue.get("affected_count") or 0)
    return total


def _resolve_municipality(query, district, cache, offline, refresh):
    spec = spatial_sources.source_spec("territories")
    paths, records, failures = spatial_sources.acquire_sources(
        {"territories": spec}, cache, offline=offline, refresh=refresh
    )
    failure = failures.get("territories")
    if "territories" in paths:
        try:
            territories = normalize.territory_years(paths["territories"], 2000, max(date.today().year, 2026))
            if not territories:
                raise ValueError("Territory reference contains no municipalities")
            year = max(year for _, year in territories)
            municipality = identify(territories, query, district, year)
            return municipality, records["territories"], paths["territories"], None
        except (ValueError, KeyError, OSError) as error:
            if not (str(query).isdigit() and len(str(query)) == 6):
                raise ValueError(f"Cannot identify municipality {query!r}: {error}") from error
            failure = {"reason_class": "source_invalid", "message": str(error)}
    if str(query).isdigit() and len(str(query)) == 6:
        municipality = {
            "code": str(query),
            "name": None,
            "district": district,
            "orp_name": None,
        }
        return municipality, None, None, failure
    raise ValueError(f"Cannot identify municipality {query!r} without territory reference")


def _atom_checks(metadata, expected_url, actual_path, issues, code, layer, source_id, reference_date=None):
    if metadata.get("entry_href") and metadata["entry_href"] != expected_url:
        _add_issue(
            issues,
            code,
            "atom_metadata_link_mismatch",
            layer=layer,
            source_id=source_id,
            status=STATUS_LIMITED,
            detail="Atom entry link differs from selected archive URL",
            reference_date=reference_date,
        )
    crs_term = str(metadata.get("crs_term") or "")
    if crs_term and not crs_term.rstrip("/").endswith("5514"):
        _add_issue(
            issues,
            code,
            "atom_metadata_crs_mismatch",
            layer=layer,
            source_id=source_id,
            status=STATUS_REJECTED,
            detail="Atom metadata CRS term is not EPSG:5514",
            reference_date=reference_date,
        )
    length = metadata.get("entry_length")
    if length is not None and actual_path is not None and length != Path(actual_path).stat().st_size:
        _add_issue(
            issues,
            code,
            "atom_content_length_mismatch",
            layer=layer,
            source_id=source_id,
            status=STATUS_LIMITED,
            detail="Atom entry length differs from cached object size",
            affected_count=1,
            reference_date=reference_date,
        )
    return metadata.get("updated_date")


def _source_record(name, spec, record, extra=None):
    entry = {
        "source_id": name,
        "family": spec.get("family"),
        "provider": spec.get("provider"),
        "url": spec.get("url"),
        "metadata_url": spec.get("metadata_url"),
        "documentation": spec.get("documentation"),
        "format": spec.get("format"),
        "reference_period": spec.get("reference_period"),
        "revision_status": spec.get("revision_status"),
        "limitations": spec.get("limitations"),
        "license": spec.get("license"),
        "license_url": spec.get("license_url"),
        "crs": spec.get("crs"),
        "sha256": record.get("sha256") if record else None,
        "status": "available" if record else "unavailable",
    }
    if extra:
        entry.update(extra)
    return entry


def _source_state_entry(name, record, failure):
    if record is not None:
        return {"status": "available", "sha256": record.get("sha256")}
    reason = (failure or {}).get("reason_class", "source_unavailable")
    status = "rejected" if reason in {"source_invalid", "source_validation_failed"} else "unavailable"
    return {"status": status, "failure_class": reason}


def _load_ruian(code, cache, offline, refresh, issues):
    specs = {
        f"ruian_{code}": spatial_sources.source_spec("ruian_zip", municipality_code=code),
        f"ruian_metadata_{code}": spatial_sources.source_spec(
            "ruian_metadata", municipality_code=code
        ),
    }
    paths, records, failures = spatial_sources.acquire_sources(
        specs, cache, offline=offline, refresh=refresh
    )
    zip_name = f"ruian_{code}"
    meta_name = f"ruian_metadata_{code}"
    if zip_name not in paths:
        return None, specs, records, failures
    metadata = None
    metadata_path = paths.get(meta_name)
    reference_date = None
    if metadata_path is not None:
        try:
            metadata = spatial_sources.atom_metadata(metadata_path)
            reference_date = _atom_checks(
                metadata,
                specs[zip_name]["url"],
                paths[zip_name],
                issues,
                code,
                "ruian_metadata",
                meta_name,
            )
        except (ValueError, OSError, ParseError) as error:
            _add_issue(
                issues,
                code,
                "atom_metadata_invalid",
                layer="ruian_metadata",
                source_id=meta_name,
                status=STATUS_LIMITED,
                detail=error.__class__.__name__,
            )
    try:
        boundary, cadastral, settlements, points = ruian_layers(
            paths[zip_name],
            code,
            repair=True,
            quarantine=True,
            issues=issues,
        )
    except (ValueError, OSError, KeyError) as error:
        failures[zip_name] = {
            "reason_class": "source_invalid",
            "message": str(error),
        }
        return None, specs, records, failures
    return (
        {
            "boundary": boundary,
            "cadastral": cadastral,
            "settlements": settlements,
            "points": points,
            "metadata": metadata,
            "reference_date": reference_date,
            "source_id": zip_name,
        },
        specs,
        records,
        failures,
    )


def _load_cadastres(code, cadastral_layer, cache, offline, refresh, issues):
    specs, paths, records, failures = {}, {}, {}, {}
    codes = sorted(str(value) for value in cadastral_layer["KOD"].tolist())
    for cadastral_code in codes:
        district_specs = {
            f"cadastre_{cadastral_code}": spatial_sources.source_spec(
                "cadastre_zip", cadastral_code=cadastral_code
            ),
            f"cadastre_metadata_{cadastral_code}": spatial_sources.source_spec(
                "cadastre_metadata", cadastral_code=cadastral_code
            ),
        }
        specs.update(district_specs)
        district_paths, district_records, district_failures = spatial_sources.acquire_sources(
            district_specs, cache, offline=offline, refresh=refresh
        )
        paths.update(district_paths)
        records.update(district_records)
        failures.update(district_failures)
        zip_name = f"cadastre_{cadastral_code}"
        meta_name = f"cadastre_metadata_{cadastral_code}"
        if zip_name not in district_paths:
            failure = district_failures.get(zip_name, {})
            _add_issue(
                issues,
                code,
                "cadastre_source_unavailable",
                layer=zip_name,
                source_id=zip_name,
                status=STATUS_UNAVAILABLE,
                detail=failure.get("reason_class", "source_unavailable"),
                cadastral_code=cadastral_code,
            )
        elif meta_name in district_paths:
            try:
                metadata = spatial_sources.atom_metadata(district_paths[meta_name])
                _atom_checks(
                    metadata,
                    district_specs[zip_name]["url"],
                    district_paths[zip_name],
                    issues,
                    code,
                    "cadastre_metadata",
                    meta_name,
                )
            except (ValueError, OSError, ParseError) as error:
                _add_issue(
                    issues,
                    code,
                    "atom_metadata_invalid",
                    layer="cadastre_metadata",
                    source_id=meta_name,
                    status=STATUS_LIMITED,
                    affected_count=1,
                    detail=error.__class__.__name__,
                    cadastral_code=cadastral_code,
                )
        else:
            failure = district_failures.get(meta_name, {})
            _add_issue(
                issues,
                code,
                "cadastre_metadata_unavailable",
                layer=meta_name,
                source_id=meta_name,
                status=STATUS_LIMITED if zip_name in district_paths else STATUS_UNAVAILABLE,
                detail=failure.get("reason_class", "source_unavailable"),
                cadastral_code=cadastral_code,
            )
    return specs, paths, records, failures


def _cadastre_metadata_map(cadastral_codes, paths):
    result = {}
    for cadastral_code in cadastral_codes:
        meta_name = f"cadastre_metadata_{cadastral_code}"
        if meta_name not in paths:
            continue
        try:
            result[cadastral_code] = spatial_sources.atom_metadata(paths[meta_name])
        except (ValueError, OSError, ParseError):
            result[cadastral_code] = None
    return result


def _parse_parcel_attributes(frame, cadastral_code, codelist, issues, municipality_code):
    rows = []
    counters = Counter()
    attrs = frame.copy()
    for record in attrs.itertuples(index=False):
        raw_category = getattr(record, "DRUPOZ_KOD", None)
        if raw_category is None or (isinstance(raw_category, float) and np.isnan(raw_category)):
            category_code = ""
            category_key = "__missing__"
            category_name = "Neuvedená kategorie"
            category_group = "missing"
            category_status = "missing_category"
        else:
            try:
                numeric = float(raw_category)
                if not np.isfinite(numeric) or not numeric.is_integer():
                    raise ValueError
                category_code = str(int(numeric))
            except (TypeError, ValueError):
                category_code = ""
                category_key = "__invalid__"
                category_name = "Neplatná kategorie"
                category_group = "unmapped"
                category_status = "invalid_category"
                counters["invalid_category"] += 1
            else:
                if category_code not in {"2", "3", "4", "5", "6", "7", "10", "11", "13", "14"}:
                    category_key = category_code
                    category_name = f"Unmapped code {category_code}"
                    category_group = "unmapped"
                    category_status = "unmapped_category"
                elif codelist is None or category_code not in codelist["items"]:
                    category_key = category_code
                    category_name = None
                    category_group = None
                    category_status = "codelist_unavailable"
                else:
                    category_key = category_code
                    category_name = codelist["items"][category_code]["name"]
                    category_group = LAND_GROUPS.get(category_code, "other")
                    category_status = "observed"
        raw_area = getattr(record, "PAR_VYMERA", None)
        declared = None
        if raw_area is None or (isinstance(raw_area, float) and np.isnan(raw_area)):
            area_status = "missing_area"
        else:
            try:
                numeric = float(raw_area)
                if not np.isfinite(numeric) or numeric < 0:
                    raise ValueError
                declared = numeric
                area_status = "observed"
            except (TypeError, ValueError):
                area_status = "invalid_area"
                counters["invalid_area"] += 1
        rows.append(
            {
                "ID_2": str(record.ID_2),
                "KATUZE_KOD": str(record.KATUZE_KOD),
                "declared_area_m2": declared,
                "area_status": area_status,
                "category_code": category_code,
                "category_key": category_key,
                "category_name": category_name,
                "category_group": category_group,
                "category_status": category_status,
            }
        )
    if counters["invalid_category"]:
        _add_issue(
            issues,
            municipality_code,
            "parcel_invalid_land_category",
            layer=f"cadastre_{cadastral_code}_attributes",
            source_id=f"cadastre_{cadastral_code}",
            status=STATUS_LIMITED,
            affected_count=counters["invalid_category"],
            detail="Non-numeric or non-integer land-category code preserved as invalid without imputation",
            cadastral_code=cadastral_code,
        )
    if counters["invalid_area"]:
        _add_issue(
            issues,
            municipality_code,
            "parcel_invalid_declared_area",
            layer=f"cadastre_{cadastral_code}_attributes",
            source_id=f"cadastre_{cadastral_code}",
            status=STATUS_LIMITED,
            affected_count=counters["invalid_area"],
            detail="Missing, non-finite or negative declared parcel area excluded from area denominators",
            cadastral_code=cadastral_code,
        )
    columns = [
        "ID_2",
        "KATUZE_KOD",
        "declared_area_m2",
        "area_status",
        "category_code",
        "category_key",
        "category_name",
        "category_group",
        "category_status",
    ]
    return pd.DataFrame(rows, columns=columns)


def _process_cadastres(
    code,
    cadastral,
    paths,
    codelist,
    metadata_by_district,
    issues,
    *,
    validate_coordinates=False,
):
    parcels, audits = parcel_layers(
        paths,
        cadastral,
        code,
        repair=True,
        quarantine=True,
        issues=issues,
        validate_coordinates=validate_coordinates,
    )
    audit_map = {str(item["cadastral_code"]): item for item in audits}
    cadastral_codes = sorted(str(value) for value in cadastral["KOD"].tolist())
    raw_attr_frames = {}
    raw_attr_read_errors = {}
    attrs_by_district = {}
    attrs_status = {}
    attrs_raw_counts = {}
    attr_cross_removed_counts = {}
    # Phase A: original attribute source inventories, before local validation,
    # membership or duplicate quarantine.
    for cadastral_code in cadastral_codes:
        zip_name = f"cadastre_{cadastral_code}"
        if zip_name not in paths:
            attrs_by_district[cadastral_code] = None
            attrs_status[cadastral_code] = "unavailable"
            attrs_raw_counts[cadastral_code] = None
            continue
        try:
            raw = parcel_attribute_inventory(paths[zip_name], cadastral_code)
            raw_attr_frames[cadastral_code] = raw
            attrs_raw_counts[cadastral_code] = len(raw)
        except (ValueError, OSError, KeyError, pd.errors.ParserError) as error:
            raw_attr_read_errors[cadastral_code] = error
            attrs_raw_counts[cadastral_code] = None
    attr_id_districts = {}
    for district_code, raw in raw_attr_frames.items():
        if "ID_2" not in raw:
            continue
        identifiers = raw["ID_2"].dropna().astype(str).str.strip()
        for identifier in sorted(set(identifiers)):
            if identifier and identifier.lower() != "nan":
                attr_id_districts.setdefault(identifier, set()).add(district_code)
    cross_attr_ids = {
        identifier
        for identifier, codes in attr_id_districts.items()
        if len(codes) > 1
    }
    for cadastral_code in cadastral_codes:
        zip_name = f"cadastre_{cadastral_code}"
        if zip_name not in paths:
            continue
        if cadastral_code in raw_attr_read_errors:
            error = raw_attr_read_errors[cadastral_code]
            _add_issue(
                issues,
                code,
                "parcel_attributes_rejected",
                layer=f"cadastre_{cadastral_code}_attributes",
                source_id=f"cadastre_{cadastral_code}",
                status=STATUS_LIMITED,
                detail=error.__class__.__name__,
                cadastral_code=cadastral_code,
            )
            attrs_by_district[cadastral_code] = None
            attrs_status[cadastral_code] = "rejected"
            continue
        raw = raw_attr_frames[cadastral_code]
        raw_count = attrs_raw_counts[cadastral_code]
        if cross_attr_ids and "ID_2" in raw:
            identifiers = raw["ID_2"].dropna().astype(str).str.strip()
            cross_mask = raw["ID_2"].astype(str).str.strip().isin(cross_attr_ids)
        else:
            identifiers = (
                raw["ID_2"].dropna().astype(str).str.strip()
                if "ID_2" in raw
                else pd.Series([], dtype=object)
            )
            cross_mask = pd.Series(False, index=raw.index, dtype=bool)
        cross_count = int(cross_mask.sum())
        if cross_count:
            attr_cross_removed_counts[cadastral_code] = cross_count
            _add_issue(
                issues,
                code,
                "duplicate_key_quarantined",
                layer=f"cadastre_{cadastral_code}_attributes",
                source_id=f"cadastre_{cadastral_code}",
                status=STATUS_REJECTED,
                affected_count=cross_count,
                detail=(
                    "Attribute ID_2 conflicts detected in original source inventories "
                    "across cadastral districts; conflicting records quarantined before "
                    "local validation"
                ),
                distinct_keys=int(
                    raw.loc[cross_mask, "ID_2"].astype(str).str.strip().nunique()
                ),
                cadastral_code=cadastral_code,
                cross_district=True,
                original_source_inventory=True,
                raw_record_count=raw_count,
            )
        try:
            accepted_raw = parcel_attributes(
                paths[zip_name],
                cadastral_code,
                code,
                repair=True,
                quarantine=True,
                issues=issues,
                validate_coordinates=validate_coordinates,
                raw_frame=raw,
                exclude_ids=cross_attr_ids,
            )
        except (ValueError, OSError, KeyError) as error:
            _add_issue(
                issues,
                code,
                "coordinate_extent_invalid"
                if "implausible" in str(error)
                or "non-finite" in str(error)
                or "transformed extent" in str(error)
                else "parcel_attributes_rejected",
                layer=f"cadastre_{cadastral_code}_attributes",
                source_id=f"cadastre_{cadastral_code}",
                status=STATUS_LIMITED,
                detail=error.__class__.__name__,
                cadastral_code=cadastral_code,
            )
            attrs_by_district[cadastral_code] = None
            attrs_status[cadastral_code] = "rejected"
            continue
        parsed = _parse_parcel_attributes(
            accepted_raw, cadastral_code, codelist, issues, code
        )
        parsed["cadastral_code"] = cadastral_code
        attrs_by_district[cadastral_code] = parsed
        attrs_status[cadastral_code] = "available"
    # Global attribute identity reconciliation fallback across accepted inventories.
    available_attr_frames = [
        frame
        for frame in attrs_by_district.values()
        if frame is not None and not frame.empty
    ]
    if available_attr_frames:
        combined = pd.concat(available_attr_frames, ignore_index=True)
        duplicate_ids = combined["ID_2"].duplicated(keep=False)
        if duplicate_ids.any():
            duplicated = combined.loc[duplicate_ids]
            for district_code in sorted(
                duplicated["cadastral_code"].astype(str).unique()
            ):
                district_mask = duplicated["cadastral_code"].astype(str) == district_code
                removed_count = int(district_mask.sum())
                _add_issue(
                    issues,
                    code,
                    "duplicate_key_quarantined",
                    layer=f"cadastre_{district_code}_attributes",
                    source_id=f"cadastre_{district_code}",
                    status=STATUS_REJECTED,
                    affected_count=removed_count,
                    detail="Attribute records with ID_2 duplicated across cadastral districts quarantined",
                    distinct_keys=int(duplicated.loc[district_mask, "ID_2"].nunique()),
                    cadastral_code=district_code,
                    cross_district=True,
                )
                current = attrs_by_district.get(district_code)
                if current is not None:
                    filtered = current.loc[
                        ~current["ID_2"].astype(str).isin(
                            set(duplicated.loc[district_mask, "ID_2"].astype(str))
                        )
                    ].reset_index(drop=True)
                    attrs_by_district[district_code] = filtered
            available_attr_frames = [
                frame
                for frame in attrs_by_district.values()
                if frame is not None and not frame.empty
            ]
    attr_columns = [
        "ID_2",
        "cadastral_code",
        "declared_area_m2",
        "area_status",
        "category_code",
        "category_key",
        "category_name",
        "category_group",
        "category_status",
    ]
    attrs_global = (
        pd.concat(available_attr_frames, ignore_index=True)[attr_columns]
        if available_attr_frames
        else pd.DataFrame(columns=attr_columns)
    )
    if attrs_global.duplicated(["cadastral_code", "ID_2"]).any():
        raise ValueError("Attribute join key (cadastral_code, ID_2) is not unique")
    # Update audit entries with raw/accepted attribute inventories and combined
    # parcel-inventory completeness (availability is tracked separately).
    for district_code, audit in audit_map.items():
        frame = attrs_by_district.get(district_code)
        raw_attribute_count = attrs_raw_counts.get(district_code)
        accepted_attribute_count = (
            len(frame)
            if frame is not None
            else (0 if raw_attribute_count is not None else None)
        )
        audit["attribute_records_raw"] = raw_attribute_count
        audit["raw_attribute_record_count"] = raw_attribute_count
        audit["accepted_attribute_record_count"] = accepted_attribute_count
        audit["attribute_records"] = len(frame) if frame is not None else None
        audit["attribute_cross_district_quarantined_records"] = (
            attr_cross_removed_counts.get(district_code, 0)
        )
        category_valid = bool(
            frame is not None
            and (frame.empty or (frame["category_status"].astype(str) == "observed").all())
        )
        attribute_inventory_complete = bool(
            frame is not None
            and raw_attribute_count is not None
            and accepted_attribute_count == raw_attribute_count
        )
        audit["attribute_category_inventory_valid"] = category_valid
        audit["attribute_inventory_complete"] = attribute_inventory_complete
        geometry_subset = (
            parcels[parcels["KATUZE_KOD"].astype(str) == district_code]
            if not parcels.empty
            else parcels
        )
        geometry_available = bool(
            geometry_subset is not None
            and not geometry_subset.empty
            and audit.get("status") == "available"
        )
        geometry_ids = (
            set(geometry_subset["ID_2"].astype(str).str.strip())
            if geometry_available
            else set()
        )
        attribute_ids = (
            set(frame["ID_2"].astype(str).str.strip())
            if frame is not None and not frame.empty
            else set()
        )
        ids_aligned = bool(
            geometry_available
            and frame is not None
            and geometry_ids == attribute_ids
        )
        parcel_complete = bool(
            audit.get("geometry_inventory_complete")
            and attribute_inventory_complete
            and ids_aligned
        )
        audit["parcel_inventory_complete"] = parcel_complete
        audit["inventory_status"] = (
            "complete"
            if parcel_complete
            else "unavailable"
            if raw_attribute_count is None
            and audit.get("raw_geometry_record_count") is None
            else "partial"
        )
    empty_columns = [
        "ID_2",
        "KATUZE_KOD",
        "OBEC_KOD",
        "cadastral_code",
        "declared_area_m2",
        "area_status",
        "category_code",
        "category_key",
        "category_name",
        "category_group",
        "category_status",
        "geometry_area_m2",
        "geometry",
    ]
    if parcels.empty:
        return (
            gpd.GeoDataFrame(columns=empty_columns, geometry="geometry", crs=METRIC_CRS),
            audit_map,
            attrs_by_district,
            attrs_status,
        )
    parcels = parcels.copy()
    parcels["cadastral_code"] = parcels["KATUZE_KOD"].astype(str)
    parcels["ID_2"] = parcels["ID_2"].astype(str)
    if parcels.duplicated(["cadastral_code", "ID_2"]).any():
        raise ValueError("Geometry join key (cadastral_code, ID_2) is not unique")
    if attrs_global.empty:
        joined = parcels.copy()
        for column in (
            "declared_area_m2",
            "area_status",
            "category_code",
            "category_key",
            "category_name",
            "category_group",
            "category_status",
        ):
            joined[column] = None
    else:
        joined = parcels.merge(
            attrs_global,
            how="left",
            on=["cadastral_code", "ID_2"],
            suffixes=("", "_attr"),
            validate="many_to_one",
        )
        if len(joined) != len(parcels):
            raise ValueError("Parcel attribute join changed geometry row cardinality")
    if joined["ID_2"].duplicated().any():
        raise ValueError("Final joined parcel inventory has duplicate ID_2")
    for column in (
        "declared_area_m2",
        "area_status",
        "category_code",
        "category_key",
        "category_name",
        "category_group",
        "category_status",
    ):
        joined[column] = joined[column].astype(object)
    missing_mask = joined["category_key"].isna()
    joined.loc[missing_mask, "category_code"] = ""
    joined.loc[missing_mask, "category_key"] = "__missing__"
    joined.loc[missing_mask, "category_name"] = "Neuvedená kategorie"
    joined.loc[missing_mask, "category_group"] = "missing"
    joined.loc[missing_mask, "category_status"] = "missing_attribute_record"
    joined.loc[joined["area_status"].isna(), "area_status"] = "missing_attribute_record"
    joined["geometry_area_m2"] = joined.geometry.area.astype(float)
    joined = joined.sort_values(["cadastral_code", "ID_2"]).reset_index(drop=True)
    return joined, audit_map, attrs_by_district, attrs_status

def _label_for_category(key, attrs_frame, codelist, geometry_only=False):
    if key == "__missing__":
        return "", "Neuvedená kategorie", "missing", "missing_attribute_record" if geometry_only else "missing_category"
    if key == "__invalid__":
        return "", "Neplatná kategorie", "unmapped", "invalid_category"
    if "__unavailable__" == key:
        return "", "", "", "unavailable"
    if attrs_frame is not None and not attrs_frame.empty:
        matches = attrs_frame[attrs_frame["category_key"] == key]
        if not matches.empty:
            row = matches.iloc[0]
            name = row["category_name"]
            group = row["category_group"]
            status = row["category_status"]
            code_value = row["category_code"]
            if code_value:
                return str(code_value), name, group, status
    if codelist is not None and key in codelist["items"]:
        return key, codelist["items"][key]["name"], LAND_GROUPS.get(key, "other"), "observed"
    if codelist is None and key not in {"__missing__", "__invalid__", "__unavailable__"}:
        return key, None, None, "codelist_unavailable"
    return key, f"Unmapped code {key}", "unmapped", "unmapped_category"


def _expected_category_keys(codelist):
    if codelist is None:
        return []
    return list(codelist["items"].keys())


def _group_land_categories(
    attrs_frame, geometry_frame, codelist, *, inventory_complete=True
):
    attrs_available = attrs_frame is not None
    geometry_available = geometry_frame is not None and not geometry_frame.empty
    registered_inventory_complete = bool(attrs_available and inventory_complete)
    geometry_inventory_complete = bool(geometry_available and inventory_complete)
    registered = {}
    if attrs_available and not attrs_frame.empty:
        for key, group in attrs_frame.groupby("category_key", dropna=False):
            key = str(key)
            statuses = sorted(set(group["category_status"].dropna().astype(str)))
            status = statuses[0] if len(statuses) == 1 else ";".join(statuses)
            code, name, category_group, _ = _label_for_category(key, attrs_frame, codelist)
            areas = [float(value) for value in group["declared_area_m2"].dropna().tolist()]
            observed = int(group["declared_area_m2"].notna().sum())
            missing = int(len(group) - observed)
            registered[key] = {
                "category_code": code,
                "category_name": name,
                "category_group": category_group,
                "category_status": status,
                "registered_parcel_count": int(len(group)),
                "registered_area_observed_count": observed,
                "registered_area_m2": float(sum(areas)) if observed else None,
                "registered_area_missing_count": missing,
                "_registered_area_fully_observed": missing == 0 and bool(observed or len(group) == 0),
            }
    mapped = {}
    if geometry_available:
        for key, group in geometry_frame.groupby("category_key", dropna=False):
            key = str(key)
            statuses = sorted(set(group["category_status"].dropna().astype(str)))
            status = statuses[0] if len(statuses) == 1 else ";".join(statuses)
            code, name, category_group, _ = _label_for_category(
                key,
                attrs_frame if attrs_available else None,
                codelist,
                geometry_only=bool(
                    (group["category_status"] == "missing_attribute_record").all()
                ),
            )
            mapped[key] = {
                "category_code": code,
                "category_name": name,
                "category_group": category_group,
                "category_status": status,
                "mapped_parcel_count": int(len(group)),
                "geometry_area_m2": float(group["geometry_area_m2"].sum()),
                "_geometry_area_observed": True,
            }
    expected = (
        _expected_category_keys(codelist)
        if registered_inventory_complete or geometry_inventory_complete
        else []
    )
    keys = sorted(set(registered) | set(mapped) | set(expected))
    rows = []
    for key in keys:
        reg = registered.get(key)
        geo = mapped.get(key)
        code = name = category_group = category_status = None
        if reg is not None:
            code = reg["category_code"]
            name = reg["category_name"]
            category_group = reg["category_group"]
            category_status = reg["category_status"]
        elif geo is not None:
            code = geo["category_code"]
            name = geo["category_name"]
            category_group = geo["category_group"]
            category_status = geo["category_status"]
        elif codelist is not None and key in codelist["items"]:
            code = key
            name = codelist["items"][key]["name"]
            category_group = LAND_GROUPS.get(key, "other")
            category_status = "observed_absent"
        if attrs_available:
            if reg is None:
                if registered_inventory_complete:
                    # An absent category in a complete attribute inventory is an observed
                    # zero, not a missing district or a missing value.
                    registered_count = 0
                    registered_observed = 0
                    registered_area = 0.0
                    registered_missing = 0
                    registered_area_fully = True
                    if category_status is None:
                        category_status = "observed_absent"
                else:
                    # Partial accepted inventory: absence is unknown, never zero.
                    registered_count = None
                    registered_observed = None
                    registered_area = None
                    registered_missing = None
                    registered_area_fully = False
                    if category_status is None:
                        category_status = "inventory_incomplete"
            else:
                registered_count = reg["registered_parcel_count"]
                registered_observed = reg["registered_area_observed_count"]
                registered_area = reg["registered_area_m2"]
                registered_missing = reg["registered_area_missing_count"]
                registered_area_fully = reg["_registered_area_fully_observed"]
        else:
            registered_count = None
            registered_observed = None
            registered_area = None
            registered_missing = None
            registered_area_fully = False
        if geometry_available:
            if geo is None:
                if geometry_inventory_complete:
                    mapped_count = 0
                    geometry_area = 0.0
                    geometry_area_observed = True
                    if category_status is None:
                        category_status = "observed_absent"
                else:
                    mapped_count = None
                    geometry_area = None
                    geometry_area_observed = False
                    if category_status is None:
                        category_status = "inventory_incomplete"
            else:
                mapped_count = geo["mapped_parcel_count"]
                geometry_area = geo["geometry_area_m2"]
                geometry_area_observed = geo["_geometry_area_observed"]
        else:
            mapped_count = None
            geometry_area = None
            geometry_area_observed = False
        rows.append(
            {
                "category_key": key,
                "category_code": code or "",
                "category_name": name,
                "category_group": category_group,
                "category_status": category_status or "unavailable",
                "registered_parcel_count": registered_count,
                "registered_area_observed_count": registered_observed,
                "registered_area_m2": registered_area,
                "registered_area_missing_count": registered_missing,
                "mapped_parcel_count": mapped_count,
                "geometry_area_m2": geometry_area,
                "_registered_available": attrs_available,
                "_registered_area_fully_observed": registered_area_fully,
                "_registered_count_observed": registered_inventory_complete,
                "_geometry_available": geometry_available,
                "_geometry_area_observed": geometry_area_observed,
            }
        )
    registered_values = [
        row["registered_area_m2"]
        for row in rows
        if row.get("registered_area_m2") is not None
    ]
    registered_complete = bool(rows) and registered_inventory_complete and all(
        row["_registered_available"]
        and row["_registered_area_fully_observed"]
        and row["registered_area_m2"] is not None
        for row in rows
    )
    geometry_complete = bool(rows) and geometry_inventory_complete and all(
        row["_geometry_available"]
        and row["_geometry_area_observed"]
        and row["geometry_area_m2"] is not None
        for row in rows
    )
    registered_denominator = sum(registered_values) if registered_values else None
    geometry_values = [
        row["geometry_area_m2"]
        for row in rows
        if row.get("geometry_area_m2") is not None
    ]
    geometry_denominator = sum(geometry_values) if geometry_values else None
    for row in rows:
        row["denominator_registered_area_m2"] = registered_denominator
        row["registered_denominator_status"] = (
            "unavailable"
            if registered_denominator is None
            else "complete"
            if registered_complete
            else "partial"
        )
        row["share_registered_area_pct"] = (
            100.0 * row["registered_area_m2"] / registered_denominator
            if registered_complete
            and registered_denominator is not None
            and registered_denominator > 0
            and row.get("registered_area_m2") is not None
            else None
        )
        row["denominator_geometry_area_m2"] = geometry_denominator
        row["geometry_denominator_status"] = (
            "unavailable"
            if geometry_denominator is None
            else "complete"
            if geometry_complete
            else "partial"
        )
        row["share_geometry_area_pct"] = (
            100.0 * row["geometry_area_m2"] / geometry_denominator
            if geometry_complete
            and geometry_denominator is not None
            and geometry_denominator > 0
            and row.get("geometry_area_m2") is not None
            else None
        )
    return rows


def _sum_optional_counts(values):
    observed = [int(value) for value in values if value is not None]
    return sum(observed) if observed else None


def _uhdp_comparison(
    rows,
    *,
    district_code,
    cadastral_reference_date,
    uhdp_date,
    uhdp_rows,
    uhdp_available,
    issues,
    municipality_code,
    inventory_complete=True,
    inventory_status=None,
):
    uhdp_row = uhdp_rows.get(district_code) if uhdp_available else None
    for row in rows:
        row["uhdp_reference_date"] = uhdp_date if uhdp_available else None
        row["uhdp_parcel_count"] = None
        row["uhdp_area_m2"] = None
        row["parcel_count_delta"] = None
        row["area_m2_delta"] = None
        if inventory_status is not None:
            row["inventory_status"] = inventory_status
        key = row.pop("category_key")
        row["category_key_internal"] = key
        if row.get("category_status") == "unavailable":
            row["comparison_status"] = "cadastre_unavailable"
            continue
        if not uhdp_available:
            row["comparison_status"] = "uhdp_unavailable"
            continue
        if not inventory_complete:
            row["comparison_status"] = "inventory_incomplete_not_comparable"
            continue
        if uhdp_row is None:
            row["comparison_status"] = "uhdp_cadastral_row_missing"
            continue
        if cadastral_reference_date is None or uhdp_date is None:
            row["comparison_status"] = "reference_date_unknown_not_comparable"
            continue
        if uhdp_date != cadastral_reference_date:
            row["comparison_status"] = "vintage_mismatch_not_comparable"
            continue
        if key not in {"2", "3", "4", "5", "6", "7", "10", "11", "13", "14"}:
            row["comparison_status"] = "category_not_in_uhdp"
            continue
        official = uhdp_row["categories"].get(key)
        if official is None:
            row["comparison_status"] = "uhdp_category_missing"
            continue
        if row.get("registered_parcel_count") is None or row.get(
            "registered_area_m2"
        ) is None or not row.get("_registered_area_fully_observed", False):
            row["comparison_status"] = "measured_value_unavailable"
            continue
        row["uhdp_parcel_count"] = official["count"]
        row["uhdp_area_m2"] = official["area_m2"]
        row["parcel_count_delta"] = int(row["registered_parcel_count"]) - int(
            official["count"]
        )
        row["area_m2_delta"] = float(row["registered_area_m2"]) - float(official["area_m2"])
        if row["parcel_count_delta"] == 0 and abs(row["area_m2_delta"]) <= 0.01:
            row["comparison_status"] = "matched"
        else:
            row["comparison_status"] = "discrepancy"
            _add_issue(
                issues,
                municipality_code,
                "land_category_uhdp_discrepancy",
                layer=f"cadastral_{district_code}",
                source_id=f"cadastre_{district_code}",
                status=STATUS_LIMITED,
                affected_count=1,
                detail="Cadastral parcel attributes differ from same-date official ÚHDP aggregate",
                cadastral_code=district_code,
                category_code=key,
            )
    return rows


def _district_land_row_status(
    row,
    *,
    attrs_available,
    geometry_available,
    attrs_status_value,
    inventory_complete=True,
):
    if not attrs_available and not geometry_available:
        return STATUS_UNAVAILABLE
    if not attrs_available or not geometry_available or not inventory_complete:
        return STATUS_LIMITED
    if attrs_status_value in {"rejected"}:
        return STATUS_LIMITED
    if row.get("category_status") not in {"observed", "observed_absent"}:
        return STATUS_LIMITED
    if row.get("registered_area_missing_count") not in (0, None):
        return STATUS_LIMITED
    if row.get("registered_area_m2") is None and row.get("registered_parcel_count"):
        return STATUS_LIMITED
    if row.get("denominator_registered_area_m2") is None or row.get(
        "registered_denominator_status"
    ) in {"partial", "unavailable"}:
        return STATUS_LIMITED
    if row.get("denominator_geometry_area_m2") is None or row.get(
        "geometry_denominator_status"
    ) in {"partial", "unavailable"}:
        return STATUS_LIMITED
    return STATUS_VALIDATED


def _build_land_category_rows(
    code,
    cadastral_codes,
    cadastral_names,
    attrs_by_district,
    attrs_status,
    parcels,
    codelist,
    metadata_by_district,
    uhdp_rows,
    uhdp_date,
    uhdp_available,
    issues,
    audit_map=None,
):
    audit_map = audit_map or {}
    detail_rows = []
    by_district_rows = {}
    district_availability = {}
    for district_code in cadastral_codes:
        audit = audit_map.get(str(district_code), {})
        inventory_complete = bool(
            audit.get("parcel_inventory_complete", True) if audit else True
        )
        inventory_status = audit.get(
            "inventory_status",
            "complete" if inventory_complete else "partial",
        )
        attrs = attrs_by_district.get(district_code)
        geometry_frame = (
            parcels[parcels["cadastral_code"].astype(str) == str(district_code)]
            if not parcels.empty
            else parcels
        )
        attrs_available = attrs is not None
        geometry_available = geometry_frame is not None and not geometry_frame.empty
        district_availability[district_code] = {
            "attrs": attrs_available,
            "geometry": geometry_available,
            "inventory_complete": inventory_complete,
            "inventory_status": inventory_status,
        }
        if not attrs_available and not geometry_available:
            rows = [
                {
                    "category_code": "",
                    "category_name": "",
                    "category_group": "",
                    "category_status": "unavailable",
                    "registered_parcel_count": None,
                    "registered_area_observed_count": None,
                    "registered_area_m2": None,
                    "registered_area_missing_count": None,
                    "mapped_parcel_count": None,
                    "geometry_area_m2": None,
                    "denominator_registered_area_m2": None,
                    "share_registered_area_pct": None,
                    "denominator_geometry_area_m2": None,
                    "share_geometry_area_pct": None,
                    "registered_denominator_status": "unavailable",
                    "geometry_denominator_status": "unavailable",
                    "category_key": "__unavailable__",
                }
            ]
        else:
            rows = _group_land_categories(
                attrs,
                geometry_frame,
                codelist,
                inventory_complete=inventory_complete,
            )
            if not rows:
                rows = [
                    {
                        "category_code": "",
                        "category_name": "",
                        "category_group": "",
                        "category_status": "inventory_incomplete"
                        if not inventory_complete
                        else "unavailable",
                        "registered_parcel_count": None,
                        "registered_area_observed_count": None,
                        "registered_area_m2": None,
                        "registered_area_missing_count": None,
                        "mapped_parcel_count": None,
                        "geometry_area_m2": None,
                        "denominator_registered_area_m2": None,
                        "share_registered_area_pct": None,
                        "denominator_geometry_area_m2": None,
                        "share_geometry_area_pct": None,
                        "registered_denominator_status": "partial"
                        if attrs_available and not inventory_complete
                        else "unavailable",
                        "geometry_denominator_status": "partial"
                        if geometry_available and not inventory_complete
                        else "unavailable",
                        "category_key": "__incomplete__"
                        if not inventory_complete
                        else "__unavailable__",
                    }
                ]
        metadata = metadata_by_district.get(district_code) or {}
        reference_date = metadata.get("updated_date")
        rows = _uhdp_comparison(
            rows,
            district_code=district_code,
            cadastral_reference_date=reference_date,
            uhdp_date=uhdp_date,
            uhdp_rows=uhdp_rows,
            uhdp_available=uhdp_available,
            issues=issues,
            municipality_code=code,
            inventory_complete=inventory_complete,
            inventory_status=inventory_status,
        )
        # Per-district coverage accounting for registered and geometric areas.
        required = 1
        for row in rows:
            if row.get("category_status") == "unavailable":
                row["registered_count_observed_district_count"] = 0
                row["registered_area_observed_district_count"] = 0
                row["geometry_count_observed_district_count"] = 0
                row["geometry_area_observed_district_count"] = 0
            else:
                row["registered_count_observed_district_count"] = (
                    1 if attrs_available and inventory_complete else 0
                )
                row["registered_area_observed_district_count"] = (
                    1
                    if attrs_available
                    and inventory_complete
                    and row.get("_registered_area_fully_observed", False)
                    and row.get("registered_area_m2") is not None
                    else 0
                )
                row["geometry_count_observed_district_count"] = (
                    1 if geometry_available and inventory_complete else 0
                )
                row["geometry_area_observed_district_count"] = (
                    1
                    if geometry_available
                    and inventory_complete
                    and row.get("geometry_area_m2") is not None
                    else 0
                )
            row["inventory_status"] = inventory_status
            row["inventory_complete_district_count"] = 1 if inventory_complete else 0
            row["required_cadastral_district_count"] = required
            for prefix in ("registered_count", "registered_area", "geometry_count", "geometry_area"):
                observed = row.get(f"{prefix}_observed_district_count")
                row[f"{prefix}_coverage_pct"] = (
                    100.0 * observed / required if observed is not None and required else None
                )
        row_status_unavailable = not attrs_available and not geometry_available
        by_district_rows[district_code] = rows
        for row in rows:
            internal_key = row.pop("category_key_internal", None)
            row["_category_key"] = internal_key
            row_status = (
                STATUS_UNAVAILABLE
                if row_status_unavailable
                else _district_land_row_status(
                    row,
                    attrs_available=attrs_available,
                    geometry_available=geometry_available,
                    attrs_status_value=attrs_status.get(district_code),
                    inventory_complete=inventory_complete,
                )
            )
            if row.get("comparison_status") == "discrepancy":
                row_status = STATUS_LIMITED
            detail_rows.append(
                {
                    "municipality_code": code,
                    "geography_level": "cadastral_district",
                    "cadastral_code": district_code,
                    "cadastral_name": cadastral_names.get(district_code),
                    "cadastral_reference_date": reference_date,
                    "category_code": row.get("category_code"),
                    "category_name": row.get("category_name"),
                    "category_group": row.get("category_group"),
                    "category_status": row.get("category_status"),
                    "registered_parcel_count": _plain(row.get("registered_parcel_count")),
                    "registered_area_observed_count": _plain(
                        row.get("registered_area_observed_count")
                    ),
                    "registered_area_m2": _plain(row.get("registered_area_m2")),
                    "registered_area_missing_count": _plain(
                        row.get("registered_area_missing_count")
                    ),
                    "mapped_parcel_count": _plain(row.get("mapped_parcel_count")),
                    "geometry_area_m2": _plain(row.get("geometry_area_m2")),
                    "denominator_registered_area_m2": _plain(
                        row.get("denominator_registered_area_m2")
                    ),
                    "share_registered_area_pct": _plain(
                        row.get("share_registered_area_pct")
                    ),
                    "denominator_geometry_area_m2": _plain(
                        row.get("denominator_geometry_area_m2")
                    ),
                    "share_geometry_area_pct": _plain(row.get("share_geometry_area_pct")),
                    "registered_denominator_status": row.get(
                        "registered_denominator_status"
                    ),
                    "geometry_denominator_status": row.get(
                        "geometry_denominator_status"
                    ),
                    "required_cadastral_district_count": required,
                    "registered_count_observed_district_count": row.get(
                        "registered_count_observed_district_count"
                    ),
                    "registered_area_observed_district_count": row.get(
                        "registered_area_observed_district_count"
                    ),
                    "geometry_count_observed_district_count": row.get(
                        "geometry_count_observed_district_count"
                    ),
                    "geometry_area_observed_district_count": row.get(
                        "geometry_area_observed_district_count"
                    ),
                    "registered_count_coverage_pct": _plain(
                        row.get("registered_count_coverage_pct")
                    ),
                    "registered_area_coverage_pct": _plain(
                        row.get("registered_area_coverage_pct")
                    ),
                    "geometry_count_coverage_pct": _plain(
                        row.get("geometry_count_coverage_pct")
                    ),
                    "geometry_area_coverage_pct": _plain(
                        row.get("geometry_area_coverage_pct")
                    ),
                    "uhdp_reference_date": row.get("uhdp_reference_date"),
                    "uhdp_parcel_count": _plain(row.get("uhdp_parcel_count")),
                    "uhdp_area_m2": _plain(row.get("uhdp_area_m2")),
                    "comparison_status": row.get("comparison_status"),
                    "parcel_count_delta": _plain(row.get("parcel_count_delta")),
                    "area_m2_delta": _plain(row.get("area_m2_delta")),
                    "inventory_status": row.get("inventory_status", inventory_status),
                    "raw_geometry_record_count": audit.get(
                        "raw_geometry_record_count"
                    ),
                    "accepted_geometry_record_count": audit.get(
                        "accepted_geometry_record_count"
                    ),
                    "raw_attribute_record_count": audit.get(
                        "raw_attribute_record_count"
                    ),
                    "accepted_attribute_record_count": audit.get(
                        "accepted_attribute_record_count"
                    ),
                    "inventory_complete_district_count": row.get(
                        "inventory_complete_district_count"
                    ),
                    "source_id": f"cadastre_{district_code}",
                    "source_reference_dates": _temporal_summary(
                        {
                            "cadastre": reference_date,
                            **(
                                {"uhdp": uhdp_date}
                                if uhdp_available or uhdp_date
                                else {}
                            ),
                        }
                    )["text"],
                    "temporal_compatibility": _temporal_summary(
                        {
                            "cadastre": reference_date,
                            **(
                                {"uhdp": uhdp_date}
                                if uhdp_available or uhdp_date
                                else {}
                            ),
                        }
                    )["status"],
                    "status": row_status,
                    "_category_key": internal_key,
                }
            )
    # Municipality aggregate: explicit expected/observed district coverage and
    # field-specific denominators; partial subtotals never become full shares or matches.
    required_districts = len(cadastral_codes)
    attrs_codes = [
        value for value in cadastral_codes if district_availability[value]["attrs"]
    ]
    geometry_codes = [
        value for value in cadastral_codes if district_availability[value]["geometry"]
    ]
    complete_district_count = sum(
        1
        for value in cadastral_codes
        if district_availability[value]["inventory_complete"]
    )
    all_inventories_complete = (
        required_districts > 0 and complete_district_count == required_districts
    )
    district_inventory_statuses = [
        district_availability[value]["inventory_status"]
        for value in cadastral_codes
    ]
    municipality_inventory_status = (
        "complete"
        if all_inventories_complete
        else "unavailable"
        if district_inventory_statuses
        and all(value == "unavailable" for value in district_inventory_statuses)
        else "partial"
    )

    def inventory_count(field):
        return _sum_optional_counts(
            (audit_map.get(str(value)) or {}).get(field)
            for value in cadastral_codes
        )

    raw_geometry_total = inventory_count("raw_geometry_record_count")
    accepted_geometry_total = inventory_count("accepted_geometry_record_count")
    raw_attribute_total = inventory_count("raw_attribute_record_count")
    accepted_attribute_total = inventory_count("accepted_attribute_record_count")
    all_keys = sorted(
        {
            row.get("_category_key")
            for value in cadastral_codes
            for row in by_district_rows[value]
            if row.get("_category_key") not in {"__unavailable__", "__incomplete__"}
        }
    )
    district_metadata_ok = all(
        (metadata_by_district.get(value) or {}).get("updated_date") is not None
        for value in cadastral_codes
    )
    metadata_dates = {
        value: (metadata_by_district.get(value) or {}).get("updated_date")
        for value in cadastral_codes
    }
    same_uhdp_date = (
        uhdp_available
        and uhdp_date is not None
        and district_metadata_ok
        and all(value == uhdp_date for value in metadata_dates.values())
    )
    inventory_columns = {
        "inventory_status": municipality_inventory_status,
        "inventory_complete_district_count": complete_district_count,
        "raw_geometry_record_count": raw_geometry_total,
        "accepted_geometry_record_count": accepted_geometry_total,
        "raw_attribute_record_count": raw_attribute_total,
        "accepted_attribute_record_count": accepted_attribute_total,
    }
    aggregate_rows = []
    if not all_keys:
        available_any = bool(attrs_codes or geometry_codes)
        aggregate_rows = [
            {
                "category_code": "",
                "category_name": "",
                "category_group": "",
                "category_status": "inventory_incomplete"
                if available_any and not all_inventories_complete
                else "unavailable",
                "registered_parcel_count": None,
                "registered_area_observed_count": None,
                "registered_area_m2": None,
                "registered_area_missing_count": None,
                "mapped_parcel_count": None,
                "geometry_area_m2": None,
                "denominator_registered_area_m2": None,
                "share_registered_area_pct": None,
                "denominator_geometry_area_m2": None,
                "share_geometry_area_pct": None,
                "registered_denominator_status": "partial"
                if attrs_codes and not all_inventories_complete
                else "unavailable",
                "geometry_denominator_status": "partial"
                if geometry_codes and not all_inventories_complete
                else "unavailable",
                "required_cadastral_district_count": required_districts,
                "registered_count_observed_district_count": 0,
                "registered_area_observed_district_count": 0,
                "geometry_count_observed_district_count": 0,
                "geometry_area_observed_district_count": 0,
                "uhdp_reference_date": uhdp_date if uhdp_available else None,
                "uhdp_parcel_count": None,
                "uhdp_area_m2": None,
                "comparison_status": "uhdp_unavailable"
                if not uhdp_available
                else "inventory_incomplete_not_comparable"
                if available_any and not all_inventories_complete
                else "no_available_cadastral_district",
                "parcel_count_delta": None,
                "area_m2_delta": None,
                **inventory_columns,
                "_category_key": "__unavailable__",
            }
        ]
    else:
        # Build per-category contributions per expected district; absent categories
        # in a complete available district are observed zero.
        category_data = {key: {} for key in all_keys}
        for key in all_keys:
            for district_code in cadastral_codes:
                row = next(
                    (
                        item
                        for item in by_district_rows[district_code]
                        if item.get("_category_key") == key
                    ),
                    None,
                )
                category_data[key][district_code] = row
        for key in all_keys:
            rows_for_key = category_data[key]
            any_row = next(row for row in rows_for_key.values() if row is not None)
            attrs_district_count = 0
            attrs_complete_district_count = 0
            attrs_count_observed = 0
            attrs_area_observed = 0
            ours_count_sum = 0
            ours_area_sum = 0.0
            ours_area_any = False
            missing_area_records = 0
            registered_area_complete_for_category = True
            geometry_district_count = 0
            geometry_complete_district_count = 0
            geometry_count_observed = 0
            geometry_area_observed = 0
            geom_count_sum = 0
            geom_area_sum = 0.0
            geom_area_any = False
            geometry_complete_for_category = True
            statuses = set()
            uhdp_official_count_sum = 0
            uhdp_official_area_sum = 0.0
            uhdp_rows_complete = (
                uhdp_available
                and uhdp_date is not None
                and district_metadata_ok
                and same_uhdp_date
                and all_inventories_complete
            )
            for district_code in cadastral_codes:
                availability = district_availability[district_code]
                row = rows_for_key[district_code]
                if availability["attrs"]:
                    attrs_district_count += 1
                    if availability["inventory_complete"]:
                        attrs_complete_district_count += 1
                        attrs_count_observed += 1
                        if row is None:
                            # Absent category in a complete inventory is observed zero.
                            pass
                        else:
                            statuses.add(str(row.get("category_status")))
                            ours_count_sum += int(
                                row.get("registered_parcel_count") or 0
                            )
                            if row.get("_registered_area_fully_observed", False):
                                attrs_area_observed += 1
                                ours_area_sum += float(
                                    row.get("registered_area_m2") or 0.0
                                )
                                ours_area_any = True
                            else:
                                missing_area_records += int(
                                    row.get("registered_area_missing_count") or 0
                                )
                                registered_area_complete_for_category = False
                                if row.get("registered_area_m2") is not None:
                                    ours_area_sum += float(
                                        row.get("registered_area_m2") or 0.0
                                    )
                                    ours_area_any = True
                    else:
                        # Partial accepted inventory: preserve accepted subtotals,
                        # but absence is unknown and the category is never complete.
                        registered_area_complete_for_category = False
                        if row is None:
                            statuses.add("inventory_incomplete")
                        else:
                            statuses.add(str(row.get("category_status")))
                            ours_count_sum += int(
                                row.get("registered_parcel_count") or 0
                            )
                            missing_area_records += int(
                                row.get("registered_area_missing_count") or 0
                            )
                            if row.get("registered_area_m2") is not None:
                                ours_area_sum += float(
                                    row.get("registered_area_m2") or 0.0
                                )
                                ours_area_any = True
                else:
                    registered_area_complete_for_category = False
                if availability["geometry"]:
                    geometry_district_count += 1
                    if availability["inventory_complete"]:
                        geometry_complete_district_count += 1
                        geometry_count_observed += 1
                        if row is None:
                            pass
                        else:
                            statuses.add(str(row.get("category_status")))
                            geom_count_sum += int(
                                row.get("mapped_parcel_count") or 0
                            )
                            if row.get("geometry_area_m2") is not None:
                                geometry_area_observed += 1
                                geom_area_sum += float(
                                    row.get("geometry_area_m2") or 0.0
                                )
                                geom_area_any = True
                            else:
                                geometry_complete_for_category = False
                    else:
                        geometry_complete_for_category = False
                        if row is None:
                            statuses.add("inventory_incomplete")
                        else:
                            statuses.add(str(row.get("category_status")))
                            geom_count_sum += int(
                                row.get("mapped_parcel_count") or 0
                            )
                            if row.get("geometry_area_m2") is not None:
                                geom_area_sum += float(
                                    row.get("geometry_area_m2") or 0.0
                                )
                                geom_area_any = True
                else:
                    geometry_complete_for_category = False
                if uhdp_rows_complete:
                    uhdp_row = uhdp_rows.get(district_code)
                    official = (
                        uhdp_row.get("categories", {}).get(key)
                        if uhdp_row is not None
                        else None
                    )
                    if official is None:
                        uhdp_rows_complete = False
                    else:
                        uhdp_official_count_sum += int(official["count"])
                        uhdp_official_area_sum += float(official["area_m2"])
            registered_area_observed_districts = attrs_area_observed
            registered_count_observed_districts = attrs_count_observed
            geometry_area_observed_districts = geometry_area_observed
            geometry_count_observed_districts = geometry_count_observed
            registered_available = attrs_district_count > 0
            geometry_available = geometry_district_count > 0
            registered_count = ours_count_sum if registered_available else None
            registered_area = ours_area_sum if ours_area_any else None
            mapped_count = geom_count_sum if geometry_available else None
            geometry_area = geom_area_sum if geom_area_any else None
            registered_complete = (
                registered_available
                and attrs_district_count == required_districts
                and attrs_complete_district_count == required_districts
                and registered_area_complete_for_category
                and attrs_area_observed == required_districts
            )
            geometry_complete = (
                geometry_available
                and geometry_district_count == required_districts
                and geometry_complete_district_count == required_districts
                and geometry_complete_for_category
                and geometry_area_observed == required_districts
            )
            statuses_list = sorted(status for status in statuses if status)
            observed_like = {"observed", "observed_absent"}
            if "inventory_incomplete" in statuses:
                special = sorted(
                    (set(statuses_list) - observed_like) | {"inventory_incomplete"}
                )
                category_status = ";".join(special)
            elif statuses_list and set(statuses_list) <= observed_like:
                category_status = (
                    "observed_absent"
                    if set(statuses_list) == {"observed_absent"}
                    else "observed"
                )
            else:
                special = [
                    value for value in statuses_list if value not in observed_like
                ]
                category_status = (
                    ";".join(special)
                    if special
                    else statuses_list[0]
                    if len(statuses_list) == 1
                    else ";".join(statuses_list)
                )
            if not category_status and any_row is not None:
                category_status = str(any_row.get("category_status"))
            row = {
                "category_code": any_row.get("category_code"),
                "category_name": any_row.get("category_name"),
                "category_group": any_row.get("category_group"),
                "category_status": category_status or "unavailable",
                "registered_parcel_count": registered_count,
                "registered_area_observed_count": sum(
                    int(item.get("registered_area_observed_count") or 0)
                    for value in cadastral_codes
                    for item in [rows_for_key[value]]
                    if item is not None
                    and item.get("registered_area_observed_count") is not None
                )
                if registered_available
                else None,
                "registered_area_m2": registered_area,
                "registered_area_missing_count": missing_area_records
                if registered_available
                else None,
                "mapped_parcel_count": mapped_count,
                "geometry_area_m2": geometry_area,
                "registered_denominator_status": "unavailable"
                if registered_area is None
                else "complete"
                if registered_complete
                else "partial",
                "geometry_denominator_status": "unavailable"
                if geometry_area is None
                else "complete"
                if geometry_complete
                else "partial",
                "required_cadastral_district_count": required_districts,
                "registered_count_observed_district_count": registered_count_observed_districts,
                "registered_area_observed_district_count": registered_area_observed_districts,
                "geometry_count_observed_district_count": geometry_count_observed_districts,
                "geometry_area_observed_district_count": geometry_area_observed_districts,
                "registered_count_coverage_pct": 100.0
                * registered_count_observed_districts
                / required_districts
                if required_districts
                else None,
                "registered_area_coverage_pct": 100.0
                * registered_area_observed_districts
                / required_districts
                if required_districts
                else None,
                "geometry_count_coverage_pct": 100.0
                * geometry_count_observed_districts
                / required_districts
                if required_districts
                else None,
                "geometry_area_coverage_pct": 100.0
                * geometry_area_observed_districts
                / required_districts
                if required_districts
                else None,
                "uhdp_reference_date": uhdp_date if uhdp_available else None,
                "uhdp_parcel_count": None,
                "uhdp_area_m2": None,
                "comparison_status": "uhdp_unavailable"
                if not uhdp_available
                else "not_comparable_across_cadastral_dates",
                "parcel_count_delta": None,
                "area_m2_delta": None,
                **inventory_columns,
                "_category_key": key,
                "_registered_area_complete": registered_complete,
                "_geometry_area_complete": geometry_complete,
                "_registered_available": registered_available,
                "_geometry_available": geometry_available,
                "_uhdp_compatible": False,
                "_uhdp_count_sum": uhdp_official_count_sum,
                "_uhdp_area_sum": uhdp_official_area_sum,
            }
            if uhdp_available:
                if not all_inventories_complete:
                    row["comparison_status"] = "inventory_incomplete_not_comparable"
                elif not district_metadata_ok:
                    row["comparison_status"] = "reference_date_unknown_not_comparable"
                elif not same_uhdp_date:
                    row["comparison_status"] = "vintage_mismatch_or_partial_not_comparable"
                elif (
                    uhdp_rows_complete
                    and registered_available
                    and attrs_complete_district_count == required_districts
                    and registered_area_complete_for_category
                    and attrs_area_observed == required_districts
                    and ours_area_any
                ):
                    row["uhdp_parcel_count"] = uhdp_official_count_sum
                    row["uhdp_area_m2"] = uhdp_official_area_sum
                    row["parcel_count_delta"] = ours_count_sum - uhdp_official_count_sum
                    row["area_m2_delta"] = ours_area_sum - uhdp_official_area_sum
                    row["comparison_status"] = (
                        "matched"
                        if row["parcel_count_delta"] == 0
                        and abs(row["area_m2_delta"]) <= 0.01
                        else "discrepancy"
                    )
                    row["_uhdp_compatible"] = True
                else:
                    row["comparison_status"] = "partial_domain_not_comparable"
            aggregate_rows.append(row)
        # Denominators and strict share gating.
        registered_values = [
            row["registered_area_m2"]
            for row in aggregate_rows
            if row.get("registered_area_m2") is not None
        ]
        geometry_values = [
            row["geometry_area_m2"]
            for row in aggregate_rows
            if row.get("geometry_area_m2") is not None
        ]
        registered_denominator = sum(registered_values) if registered_values else None
        geometry_denominator = sum(geometry_values) if geometry_values else None
        registered_total_complete = (
            bool(aggregate_rows)
            and all_inventories_complete
            and all(
                row.get("_registered_area_complete", False)
                for row in aggregate_rows
            )
        )
        geometry_total_complete = (
            bool(aggregate_rows)
            and all_inventories_complete
            and all(
                row.get("_geometry_area_complete", False) for row in aggregate_rows
            )
        )
        for row in aggregate_rows:
            row["denominator_registered_area_m2"] = registered_denominator
            row["denominator_geometry_area_m2"] = geometry_denominator
            row["registered_denominator_status"] = (
                "unavailable"
                if registered_denominator is None
                else "complete"
                if registered_total_complete
                else "partial"
            )
            row["geometry_denominator_status"] = (
                "unavailable"
                if geometry_denominator is None
                else "complete"
                if geometry_total_complete
                else "partial"
            )
            row["share_registered_area_pct"] = (
                100.0 * row["registered_area_m2"] / registered_denominator
                if registered_total_complete
                and registered_denominator is not None
                and registered_denominator > 0
                and row.get("registered_area_m2") is not None
                else None
            )
            row["share_geometry_area_pct"] = (
                100.0 * row["geometry_area_m2"] / geometry_denominator
                if geometry_total_complete
                and geometry_denominator is not None
                and geometry_denominator > 0
                and row.get("geometry_area_m2") is not None
                else None
            )
    for row in aggregate_rows:
        internal_key = row.pop("_category_key", None)
        registered_complete = row.pop("_registered_area_complete", False)
        geometry_complete = row.pop("_geometry_area_complete", False)
        registered_available = row.pop("_registered_available", False)
        geometry_available = row.pop("_geometry_available", False)
        row.pop("_uhdp_compatible", False)
        row.pop("_uhdp_count_sum", None)
        row.pop("_uhdp_area_sum", None)
        if internal_key == "__unavailable__":
            row_status = STATUS_UNAVAILABLE
        else:
            row_status = (
                STATUS_VALIDATED
                if registered_complete
                and geometry_complete
                and all_inventories_complete
                and row.get("category_status") in {"observed", "observed_absent"}
                and row.get("registered_denominator_status") == "complete"
                and row.get("geometry_denominator_status") == "complete"
                and row.get("comparison_status") in {"matched", None}
                else STATUS_LIMITED
            )
            if row.get("comparison_status") == "discrepancy":
                row_status = STATUS_LIMITED
        municipality_temporal = _temporal_summary(
            {
                **{
                    f"cadastre_{value}": metadata_dates.get(value)
                    for value in cadastral_codes
                },
                **({"uhdp": uhdp_date} if uhdp_available or uhdp_date else {}),
            }
        )
        detail_rows.append(
            {
                "municipality_code": code,
                "geography_level": "municipality",
                "cadastral_code": "",
                "cadastral_name": "",
                "cadastral_reference_date": "",
                **row,
                "source_reference_dates": municipality_temporal["text"],
                "temporal_compatibility": municipality_temporal["status"],
                "source_id": "cadastral_union",
                "status": row_status,
                "_category_key": internal_key,
            }
        )
    return detail_rows, by_district_rows

def _parcel_size_summary(geometry_frame):
    result = {}
    if geometry_frame is None or geometry_frame.empty:
        for key in (
            "parcel_area_mean_m2",
            "parcel_area_median_m2",
            "parcel_area_q25_m2",
            "parcel_area_q75_m2",
            "parcel_area_min_m2",
            "parcel_area_max_m2",
        ):
            result[key] = None
        for key, _, _ in PARCEL_SIZE_BANDS:
            result[key] = None
        return result
    values = [float(value) for value in geometry_frame["geometry_area_m2"].tolist()]
    result.update(
        {
            "parcel_area_mean_m2": _mean_or_none(values),
            "parcel_area_median_m2": _median_or_none(values),
            "parcel_area_q25_m2": _quantile(values, 0.25),
            "parcel_area_q75_m2": _quantile(values, 0.75),
            "parcel_area_min_m2": min(values) if values else None,
            "parcel_area_max_m2": max(values) if values else None,
        }
    )
    for field, low, high in PARCEL_SIZE_BANDS:
        result[field] = int(sum(low <= value < high for value in values))
    return result


def _cross_district_overlap(frame):
    if frame is None or frame.empty or len(frame) < 2:
        return {"area_m2": 0.0, "pairs": 0}
    values = frame.geometry.to_numpy()
    groups = frame["cadastral_code"].astype(str).to_numpy()
    tree = shapely.STRtree(values)
    candidates = tree.query(values, predicate="intersects")
    pairs = set()
    if len(candidates):
        for left, right in zip(candidates[0], candidates[1], strict=True):
            if int(left) < int(right):
                pairs.add((int(left), int(right)))
    area = 0.0
    count = 0
    for left, right in sorted(pairs):
        if groups[left] == groups[right]:
            continue
        overlap = float(values[left].intersection(values[right]).area)
        if overlap > SLIVER_M2:
            area += overlap
            count += 1
    return {"area_m2": area, "pairs": count}


def _build_parcel_statistics_rows(
    code,
    cadastral,
    cadastral_codes,
    cadastral_names,
    audit_map,
    attrs_by_district,
    attrs_status,
    parcels,
    metadata_by_district,
    issues,
    *,
    ruian_reference_date=_UNSPECIFIED,
):
    rows = []
    geography_rows = []
    requested = len(cadastral_codes)
    for row in cadastral.sort_values("KOD").itertuples(index=False):
        district_code = str(row.KOD)
        audit = audit_map.get(district_code, {})
        attrs = attrs_by_district.get(district_code)
        geo = (
            parcels[parcels["cadastral_code"].astype(str) == district_code]
            if not parcels.empty and "cadastral_code" in parcels
            else parcels
        )
        geometry_available = not geo.empty and audit.get("status") == "available"
        attribute_available = attrs is not None
        metadata = metadata_by_district.get(district_code) or {}
        reference_date = metadata.get("updated_date")
        if ruian_reference_date is _UNSPECIFIED:
            boundary_temporal = {"status": "not_applicable", "text": ""}
        else:
            boundary_temporal = _temporal_summary(
                {"cadastral": reference_date, "ruian": ruian_reference_date}
            )
        boundary_derived_allowed = boundary_temporal["status"] != "unknown_reference_date"
        geometry_area = float(geo["geometry_area_m2"].sum()) if geometry_available else None
        if geometry_available:
            dissolved_area = float(geo.geometry.union_all().area)
        else:
            dissolved_area = None
        geo_ids = set(geo["ID_2"].astype(str)) if geometry_available else set()
        attr_ids = set(attrs["ID_2"].astype(str)) if attribute_available else set()
        matched = len(geo_ids & attr_ids) if geometry_available and attribute_available else None
        geometry_only = (
            len(geo_ids - attr_ids) if geometry_available and attribute_available else None
        )
        attribute_only = (
            len(attr_ids - geo_ids) if geometry_available and attribute_available else None
        )
        declared_values = (
            [float(value) for value in attrs["declared_area_m2"].dropna().tolist()]
            if attribute_available
            else []
        )
        declared_area = sum(declared_values) if declared_values else None
        invalid_area_count = (
            int((attrs["area_status"] == "invalid_area").sum())
            if attribute_available
            else None
        )
        categorized_area = (
            float(
                geo.loc[
                    ~geo["category_key"].isin(["__missing__", "__invalid__"]),
                    "geometry_area_m2",
                ].sum()
            )
            if geometry_available
            else None
        )
        categorized_coverage = (
            100.0 * categorized_area / geometry_area
            if geometry_available and geometry_area and categorized_area is not None
            else None
        )
        repaired = sum(
            _issue_totals(issues, name, check)
            for name in (f"cadastre_{district_code}", f"cadastre_{district_code}_attributes")
            for check in ("geometry_repaired",)
        )
        excluded = sum(
            _issue_totals(issues, name, check)
            for name in (f"cadastre_{district_code}", f"cadastre_{district_code}_attributes")
            for check in ("geometry_excluded", "geometry_type_excluded")
        )
        duplicate_geo = _issue_totals(
            issues, f"cadastre_{district_code}", "duplicate_key_quarantined"
        )
        duplicate_attr = _issue_totals(
            issues,
            f"cadastre_{district_code}_attributes",
            "duplicate_key_quarantined",
        )
        coverage_value = audit.get("coverage_of_ruian_district_pct")
        gap = audit.get("gap_to_ruian_district_m2")
        outside = audit.get("outside_ruian_district_m2")
        if not boundary_derived_allowed:
            coverage_value = None
            gap = None
            outside = None
        if geometry_available and audit.get("gap_to_ruian_district_m2") is not None:
            if (
                audit.get("gap_to_ruian_district_m2", 0) > BOUNDARY_TOLERANCE_M2
                or audit.get("outside_ruian_district_m2", 0) > BOUNDARY_TOLERANCE_M2
            ):
                _add_issue(
                    issues,
                    code,
                    "parcel_boundary_coverage_difference",
                    layer=f"cadastre_{district_code}",
                    source_id=f"cadastre_{district_code}",
                    status=STATUS_LIMITED,
                    affected_count=1,
                    detail="Parcel geometry coverage differs from RÚIAN district boundary above tolerance",
                    cadastral_code=district_code,
                )
        audit_overlap = audit.get("overlapping_parcel_above_sliver_m2") or 0.0
        audit_overlap_pairs = audit.get("overlapping_pair_count_above_sliver") or 0
        if audit_overlap > 0:
            _add_issue(
                issues,
                code,
                "parcel_overlap_above_sliver",
                layer=f"cadastre_{district_code}",
                source_id=f"cadastre_{district_code}",
                status=STATUS_LIMITED,
                affected_count=int(audit_overlap_pairs),
                detail="Parcel geometries overlap above the documented sliver tolerance",
                cadastral_code=district_code,
            )
        metrics = _parcel_size_summary(geo if geometry_available else None)
        status = (
            STATUS_UNAVAILABLE
            if not geometry_available and not attribute_available
            else STATUS_LIMITED
            if (
                not geometry_available
                or not attribute_available
                or not audit.get("parcel_inventory_complete", False)
                or (audit.get("status") not in (None, "available"))
                or repaired
                or excluded
                or duplicate_geo
                or duplicate_attr
                or (geometry_only or 0) > 0
                or (attribute_only or 0) > 0
                or (invalid_area_count or 0) > 0
                or audit_overlap > 0
                or (audit.get("gap_to_ruian_district_m2") or 0) > BOUNDARY_TOLERANCE_M2
                or (audit.get("outside_ruian_district_m2") or 0) > BOUNDARY_TOLERANCE_M2
                or boundary_temporal["status"]
                in {"mixed_reference_dates_conditional_cross_vintage", "unknown_reference_date"}
                or (audit.get("removed_cross_district_duplicates") or 0) > 0
                or (audit.get("membership_excluded_count") or 0) > 0
            )
            else STATUS_VALIDATED
        )
        record = {
            "municipality_code": code,
            "geography_level": "cadastral_district",
            "cadastral_code": district_code,
            "cadastral_name": cadastral_names.get(district_code),
            "source_id": f"cadastre_{district_code}",
            "reference_date": reference_date,
            "source_reference_dates": boundary_temporal["text"]
            if boundary_temporal["status"] != "not_applicable"
            else f"cadastral={reference_date}",
            "temporal_compatibility": boundary_temporal["status"]
            if boundary_temporal["status"] != "not_applicable"
            else "same_reference_date"
            if reference_date
            else "unknown_reference_date",
            "status": status,
            "ruian_district_area_m2": float(row.geometry.area),
            **metrics,
            "geometry_parcel_count": len(geo) if geometry_available else None,
            "attribute_parcel_count": len(attrs) if attribute_available else None,
            "matched_parcel_count": matched,
            "geometry_only_count": geometry_only,
            "attribute_only_count": attribute_only,
            "geometry_area_m2": geometry_area,
            "geometry_area_raw_sum_m2": geometry_area,
            "geometry_area_dissolved_m2": dissolved_area,
            "declared_area_m2": declared_area,
            "declared_minus_geometry_area_m2": declared_area - geometry_area
            if declared_area is not None and geometry_area is not None
            else None,
            "coverage_of_ruian_district_pct": coverage_value,
            "gap_to_ruian_district_m2": gap,
            "outside_ruian_district_m2": outside,
            "overlap_area_raw_m2": audit.get("overlapping_parcel_m2"),
            "overlap_area_above_sliver_m2": audit.get("overlapping_parcel_above_sliver_m2"),
            "overlapping_pair_count_above_sliver": audit_overlap_pairs
            if geometry_available
            else None,
            "repaired_geometry_count": repaired
            if geometry_available or attribute_available
            else None,
            "excluded_geometry_count": excluded
            if geometry_available or attribute_available
            else None,
            "quarantined_duplicate_geometry_count": duplicate_geo
            if geometry_available or audit
            else None,
            "quarantined_duplicate_attribute_count": duplicate_attr
            if attribute_available or attrs_status.get(district_code) == "rejected"
            else None,
            "missing_attribute_count": geometry_only,
            "invalid_area_count": invalid_area_count,
            "categorized_geometry_coverage_pct": categorized_coverage,
            "available_cadastral_district_count": None,
            "requested_cadastral_district_count": None,
            "records_raw": audit.get("records_raw"),
            "records_pre_cross_district_quarantine": audit.get(
                "records_pre_cross_district_quarantine"
            ),
            "removed_cross_district_duplicates": audit.get(
                "removed_cross_district_duplicates", 0
            ),
            "membership_excluded_count": audit.get("membership_excluded_count", 0),
            "attribute_records_raw": audit.get("attribute_records_raw"),
            "inventory_status": audit.get("inventory_status", "unavailable"),
            "inventory_complete_district_count": 1
            if audit.get("parcel_inventory_complete")
            else 0,
            "raw_geometry_record_count": audit.get("raw_geometry_record_count"),
            "accepted_geometry_record_count": audit.get(
                "accepted_geometry_record_count"
            ),
            "raw_attribute_record_count": audit.get(
                "raw_attribute_record_count"
            ),
            "accepted_attribute_record_count": audit.get(
                "accepted_attribute_record_count"
            ),
        }
        geography_rows.append(record)
        rows.append(record)
    global_available = [
        item for item in geography_rows if item["status"] != STATUS_UNAVAILABLE
    ]
    geometry_rows = [
        item for item in geography_rows if item["geometry_parcel_count"] is not None
    ]
    attr_rows = [
        item for item in geography_rows if item["attribute_parcel_count"] is not None
    ]
    geometry_union = parcels.geometry.union_all() if not parcels.empty else None
    boundary = None
    for item in cadastral.sort_values("KOD").itertuples(index=False):
        boundary = item.geometry if boundary is None else boundary.union(item.geometry)
    if geometry_union is not None and boundary is not None and not geometry_union.is_empty:
        municipal_geometry_area = float(geometry_union.area)
        coverage = 100.0 * geometry_union.intersection(boundary).area / boundary.area
        gap = float(boundary.difference(geometry_union).area)
        outside = float(geometry_union.difference(boundary).area)
        overlap = overlap_statistics(parcels)
    else:
        municipal_geometry_area = None
        coverage = gap = outside = None
        overlap = {
            "raw_overlap_m2": None,
            "above_sliver_m2": None,
            "above_sliver_pairs": None,
        }
    if ruian_reference_date is not _UNSPECIFIED:
        municipal_boundary_temporal = _temporal_summary(
            {
                "ruian": ruian_reference_date,
                **{
                    f"cadastre_{code_value}": (
                        metadata_by_district.get(code_value) or {}
                    ).get("updated_date")
                    for code_value in cadastral_codes
                },
            }
        )
    else:
        municipal_boundary_temporal = {"status": "not_applicable", "text": ""}
    boundary_known = municipal_boundary_temporal["status"] != "unknown_reference_date"
    if not boundary_known:
        coverage = gap = outside = None
    metrics = _parcel_size_summary(parcels if not parcels.empty else None)
    cross_district = _cross_district_overlap(parcels) if not parcels.empty else {
        "area_m2": 0.0,
        "pairs": 0,
    }
    raw_geometry_sum = sum(
        float(item["geometry_area_m2"])
        for item in geometry_rows
        if item["geometry_area_m2"] is not None
    ) if geometry_rows else None
    aggregate = {
        "municipality_code": code,
        "geography_level": "municipality",
        "cadastral_code": "",
        "cadastral_name": "",
        "source_id": "cadastral_union",
        "reference_date": "",
        "source_reference_dates": municipal_boundary_temporal["text"]
        if municipal_boundary_temporal["status"] != "not_applicable"
        else "",
        "temporal_compatibility": municipal_boundary_temporal["status"]
        if municipal_boundary_temporal["status"] != "not_applicable"
        else "same_reference_date",
        "status": STATUS_UNAVAILABLE
        if not global_available
        else STATUS_LIMITED
        if len(geometry_rows) < requested
        or len(attr_rows) < requested
        or any(item["status"] == STATUS_LIMITED for item in global_available)
        or municipal_boundary_temporal["status"]
        in {"mixed_reference_dates_conditional_cross_vintage", "unknown_reference_date"}
        else STATUS_VALIDATED,
        "ruian_district_area_m2": float(boundary.area) if boundary is not None else None,
        **metrics,
        "geometry_parcel_count": sum(
            int(item["geometry_parcel_count"]) for item in geometry_rows
        )
        if geometry_rows
        else None,
        "attribute_parcel_count": sum(
            int(item["attribute_parcel_count"]) for item in attr_rows
        )
        if attr_rows
        else None,
        "matched_parcel_count": sum(
            int(item["matched_parcel_count"])
            for item in geography_rows
            if item["matched_parcel_count"] is not None
        )
        if geometry_rows and attr_rows
        else None,
        "geometry_only_count": sum(
            int(item["geometry_only_count"])
            for item in geography_rows
            if item["geometry_only_count"] is not None
        )
        if geometry_rows and attr_rows
        else None,
        "attribute_only_count": sum(
            int(item["attribute_only_count"])
            for item in geography_rows
            if item["attribute_only_count"] is not None
        )
        if geometry_rows and attr_rows
        else None,
        "geometry_area_m2": raw_geometry_sum,
        "geometry_area_raw_sum_m2": raw_geometry_sum,
        "geometry_area_dissolved_m2": municipal_geometry_area,
        "declared_area_m2": sum(
            float(item["declared_area_m2"])
            for item in attr_rows
            if item["declared_area_m2"] is not None
        )
        if any(item["declared_area_m2"] is not None for item in attr_rows)
        else None,
        "declared_minus_geometry_area_m2": None,
        "coverage_of_ruian_district_pct": coverage,
        "gap_to_ruian_district_m2": gap,
        "outside_ruian_district_m2": outside,
        "overlap_area_raw_m2": float(overlap["raw_overlap_m2"])
        if overlap["raw_overlap_m2"] is not None
        else None,
        "overlap_area_above_sliver_m2": float(overlap["above_sliver_m2"])
        if overlap["above_sliver_m2"] is not None
        else None,
        "overlapping_pair_count_above_sliver": overlap["above_sliver_pairs"],
        "cross_district_overlap_area_m2": cross_district["area_m2"]
        if geometry_rows
        else None,
        "cross_district_overlap_pair_count": cross_district["pairs"]
        if geometry_rows
        else None,
        "repaired_geometry_count": sum(
            int(item["repaired_geometry_count"] or 0) for item in geography_rows
        )
        if geometry_rows or attr_rows
        else None,
        "excluded_geometry_count": sum(
            int(item["excluded_geometry_count"] or 0) for item in geography_rows
        )
        if geometry_rows or attr_rows
        else None,
        "quarantined_duplicate_geometry_count": sum(
            int(item["quarantined_duplicate_geometry_count"] or 0)
            for item in geography_rows
        )
        if geometry_rows
        else None,
        "quarantined_duplicate_attribute_count": sum(
            int(item["quarantined_duplicate_attribute_count"] or 0)
            for item in geography_rows
        )
        if attr_rows
        else None,
        "missing_attribute_count": sum(
            int(item["geometry_only_count"] or 0) for item in geography_rows
        )
        if geometry_rows and attr_rows
        else None,
        "invalid_area_count": sum(
            int(item["invalid_area_count"] or 0) for item in attr_rows
        )
        if attr_rows
        else None,
        "categorized_geometry_coverage_pct": 100.0
        * float(
            parcels.loc[
                ~parcels["category_key"].isin(["__missing__", "__invalid__"]),
                "geometry_area_m2",
            ].sum()
        )
        / raw_geometry_sum
        if raw_geometry_sum and not parcels.empty
        else None,
        "available_cadastral_district_count": len(geometry_rows),
        "requested_cadastral_district_count": requested,
        "records_raw": sum(
            int(item["records_raw"] or 0) for item in geography_rows
        ),
        "records_pre_cross_district_quarantine": sum(
            int(item["records_pre_cross_district_quarantine"] or 0)
            for item in geography_rows
        ),
        "removed_cross_district_duplicates": sum(
            int(item["removed_cross_district_duplicates"] or 0)
            for item in geography_rows
        ),
        "attribute_available_cadastral_district_count": len(attr_rows),
        "attribute_records_raw": sum(
            int(item["attribute_records_raw"] or 0) for item in geography_rows
        ),
        "raw_geometry_record_count": _sum_optional_counts(
            item["raw_geometry_record_count"] for item in geography_rows
        ),
        "accepted_geometry_record_count": _sum_optional_counts(
            item["accepted_geometry_record_count"] for item in geography_rows
        ),
        "raw_attribute_record_count": _sum_optional_counts(
            item["raw_attribute_record_count"] for item in geography_rows
        ),
        "accepted_attribute_record_count": _sum_optional_counts(
            item["accepted_attribute_record_count"] for item in geography_rows
        ),
        "inventory_complete_district_count": sum(
            1
            for item in geography_rows
            if item.get("inventory_status") == "complete"
        ),
        "inventory_status": (
            "complete"
            if geography_rows
            and all(item.get("inventory_status") == "complete" for item in geography_rows)
            else "unavailable"
            if not geography_rows
            or all(
                item.get("inventory_status") == "unavailable"
                for item in geography_rows
            )
            else "partial"
        ),
    }
    if (
        aggregate["declared_area_m2"] is not None
        and aggregate["geometry_area_m2"] is not None
    ):
        aggregate["declared_minus_geometry_area_m2"] = (
            aggregate["declared_area_m2"] - aggregate["geometry_area_m2"]
        )
    rows.append(aggregate)
    return rows

def _building_group(row):
    if row.get("residential_type") is not None:
        return row["residential_type"]
    if row.get("ZpusobVyuzitiKod") is None:
        return "unknown_use"
    return "non_residential"


def _numeric_summary(values):
    observed = [float(value) for value in values if value is not None]
    return {
        "observed_count": len(observed),
        "missing_count": len(values) - len(observed),
        "sum": float(sum(observed)) if observed else None,
        "median": _median_or_none(observed),
        "min": min(observed) if observed else None,
        "max": max(observed) if observed else None,
    }


def _footprint_stats(items):
    mapped_items = []
    for item in items:
        footprint = item.get("footprint")
        if (
            footprint is not None
            and not item.get("footprint_excluded")
            and not footprint.is_empty
        ):
            mapped_items.append(item)
    statuses = Counter(item.get("geometry_status") for item in items)
    clipped_count = sum(
        bool(item.get("footprint_boundary_clipped")) for item in mapped_items
    )
    outside_geometries = [
        item["outside_footprint_geometry"]
        for item in items
        if item.get("outside_footprint_geometry") is not None
        and not item["outside_footprint_geometry"].is_empty
    ]
    if outside_geometries:
        outside_area = float(shapely.union_all(outside_geometries).area)
    elif mapped_items:
        outside_area = float(
            sum(item.get("footprint_outside_area_m2") or 0.0 for item in items)
        )
    else:
        outside_area = None
    if mapped_items:
        object_sum = float(sum(item["footprint"].area for item in mapped_items))
        union = shapely.union_all([item["footprint"] for item in mapped_items])
        dissolved = float(union.area) if union is not None and not union.is_empty else None
        overlap = (
            max(0.0, object_sum - dissolved) if dissolved is not None else None
        )
        raw_geometries = []
        for item in mapped_items:
            raw = item.get("raw_footprint")
            raw_geometries.append(raw if raw is not None else item["footprint"])
        original_sum = float(sum(geometry.area for geometry in raw_geometries))
    else:
        object_sum = dissolved = overlap = original_sum = None
    return {
        "mapped_footprint_count": len(mapped_items),
        "mapped_footprint_missing_count": len(items) - len(mapped_items),
        "mapped_footprint_sum_m2": dissolved,
        "mapped_footprint_dissolved_area_m2": dissolved,
        "mapped_footprint_object_sum_m2": object_sum,
        "mapped_footprint_original_object_sum_m2": original_sum,
        "mapped_footprint_overlap_area_m2": overlap,
        "mapped_footprint_outside_boundary_area_m2": outside_area,
        "boundary_clipped_footprint_count": clipped_count,
        "footprint_coverage_pct": 100.0 * len(mapped_items) / len(items)
        if items and mapped_items
        else None,
        "statuses": statuses,
    }


def _building_metrics(items, source_id, reference_date, status):
    completion = _numeric_summary([item.get("completion_year") for item in items])
    dwellings = _numeric_summary([item.get("dwelling_count") for item in items])
    floors = _numeric_summary([item.get("floor_count") for item in items])
    registered_footprint = _numeric_summary(
        [item.get("footprint_area_m2") for item in items]
    )
    footprint = _footprint_stats(items)
    statuses = footprint["statuses"]
    observed_dwellings = [
        int(item["dwelling_count"])
        for item in items
        if item.get("dwelling_count") is not None
    ]
    distribution = {
        "dwelling_count_0_buildings": sum(value == 0 for value in observed_dwellings),
        "dwelling_count_1_buildings": sum(value == 1 for value in observed_dwellings),
        "dwelling_count_2_4_buildings": sum(2 <= value <= 4 for value in observed_dwellings),
        "dwelling_count_5_9_buildings": sum(5 <= value <= 9 for value in observed_dwellings),
        "dwelling_count_10_plus_buildings": sum(value >= 10 for value in observed_dwellings),
    }
    return {
        "building_count": len(items),
        "completion_year_observed_count": completion["observed_count"],
        "completion_year_missing_count": completion["missing_count"],
        "completion_year_median": completion["median"],
        "completion_year_min": completion["min"],
        "completion_year_max": completion["max"],
        "dwelling_count_observed_count": dwellings["observed_count"],
        "dwelling_count_missing_count": dwellings["missing_count"],
        "dwelling_count_sum": dwellings["sum"],
        "dwelling_count_median": dwellings["median"],
        "dwelling_count_max": dwellings["max"],
        **distribution,
        "floor_count_observed_count": floors["observed_count"],
        "floor_count_missing_count": floors["missing_count"],
        "floor_count_sum": floors["sum"],
        "floor_count_median": floors["median"],
        "registered_footprint_area_observed_count": registered_footprint["observed_count"],
        "registered_footprint_area_missing_count": registered_footprint["missing_count"],
        "registered_footprint_area_sum_m2": registered_footprint["sum"],
        "registered_footprint_area_median_m2": registered_footprint["median"],
        "mapped_footprint_count": footprint["mapped_footprint_count"],
        "mapped_footprint_missing_count": footprint["mapped_footprint_missing_count"],
        "mapped_footprint_sum_m2": footprint["mapped_footprint_sum_m2"],
        "mapped_footprint_dissolved_area_m2": footprint[
            "mapped_footprint_dissolved_area_m2"
        ],
        "mapped_footprint_object_sum_m2": footprint["mapped_footprint_object_sum_m2"],
        "mapped_footprint_original_object_sum_m2": footprint[
            "mapped_footprint_original_object_sum_m2"
        ],
        "mapped_footprint_overlap_area_m2": footprint[
            "mapped_footprint_overlap_area_m2"
        ],
        "mapped_footprint_outside_boundary_area_m2": footprint[
            "mapped_footprint_outside_boundary_area_m2"
        ],
        "footprint_coverage_pct": footprint["footprint_coverage_pct"],
        "geometry_status_verified_polygon_count": statuses.get("verified_polygon", 0),
        "geometry_status_repaired_footprint_count": statuses.get("repaired_footprint", 0),
        "geometry_status_footprint_missing_count": statuses.get("footprint_missing", 0),
        "geometry_status_curved_footprint_excluded_count": statuses.get(
            "curved_footprint_excluded", 0
        ),
        "geometry_status_invalid_footprint_excluded_count": statuses.get(
            "invalid_footprint_excluded", 0
        ),
        "geometry_status_unsupported_footprint_excluded_count": statuses.get(
            "unsupported_footprint_excluded", 0
        ),
        "geometry_status_outside_boundary_excluded_count": statuses.get(
            "outside_boundary_excluded", 0
        ),
        "boundary_clipped_footprint_count": footprint[
            "boundary_clipped_footprint_count"
        ],
        "source_id": source_id,
        "reference_date": reference_date,
        "status": status,
    }


def _prepare_vfr(
    code,
    vfr_items,
    boundary,
    points,
    issues,
    source_id=None,
    *,
    ruian_reference_date=_UNSPECIFIED,
    vfr_reference_date=_UNSPECIFIED,
    validate_coordinates=False,
):
    source_id = source_id or f"vfr_{code}"
    temporal_specified = not (
        ruian_reference_date is _UNSPECIFIED and vfr_reference_date is _UNSPECIFIED
    )
    if temporal_specified:
        temporal = _temporal_summary(
            {
                "ruian": None if ruian_reference_date is _UNSPECIFIED else ruian_reference_date,
                "vfr": None if vfr_reference_date is _UNSPECIFIED else vfr_reference_date,
            }
        )
    else:
        temporal = {"status": "not_applicable", "dates": {}, "text": ""}
    if validate_coordinates:
        geometries = []
        for item in vfr_items:
            if item.get("point") is not None:
                geometries.append(item["point"])
            if item.get("footprint") is not None:
                geometries.append(item["footprint"])
        if geometries:
            coordinate_frame = gpd.GeoDataFrame(
                geometry=geometries, crs=METRIC_CRS
            )
            coordinate_extent(coordinate_frame, f"vfr_buildings_{code}")
    allowed_parts = set(points["CO_B"]["KOD"].astype(str))
    part_names = {
        str(row.KOD): row.NAZEV for row in points["CO_B"].itertuples(index=False)
    }
    missing_part = 0
    unknown_part = 0
    point_missing = 0
    point_outside = 0
    footprint_outside = 0
    footprint_clipped = 0
    footprint_excluded_outside = 0
    footprint_outside_area = 0.0
    invalid_numeric_count = 0
    invalid_field_counts = Counter()
    accepted = []
    for item in vfr_items:
        part = str(item.get("part")) if item.get("part") not in (None, "") else None
        part_known = part is not None and part in allowed_parts
        if part is None:
            missing_part += 1
        elif not part_known:
            unknown_part += 1
        point = item.get("point")
        if point is None:
            point_missing += 1
            point_inside = None
            point_usable = False
        else:
            point_inside = bool(boundary.covers(point))
            point_usable = point_inside
            if not point_inside:
                point_outside += 1
        original_footprint = item.get("footprint")
        footprint = None
        raw_footprint = None
        outside_footprint_geometry = None
        footprint_outside_area = 0.0
        boundary_clipped = False
        footprint_excluded = False
        geometry_status = item.get("geometry_status")
        if original_footprint is not None:
            raw_footprint = original_footprint
            try:
                outside_piece = original_footprint.difference(boundary)
            except Exception:
                outside_piece = None
            outside_area = (
                float(outside_piece.area)
                if outside_piece is not None and not outside_piece.is_empty
                else 0.0
            )
            clipped = _polygonal_only(original_footprint.intersection(boundary))
            if clipped is None or clipped.area <= SLIVER_M2:
                footprint_outside += 1
                footprint_excluded_outside += 1
                footprint_excluded = True
                footprint_outside_area = outside_area
                footprint = None
                geometry_status = "outside_boundary_excluded"
                outside_footprint_geometry = _polygonal_only(outside_piece)
            else:
                footprint = clipped
                footprint_outside_area = outside_area
                if outside_area > SLIVER_M2:
                    footprint_outside += 1
                    footprint_clipped += 1
                    footprint_outside_area = outside_area
                    boundary_clipped = True
                    outside_footprint_geometry = _polygonal_only(outside_piece)
                else:
                    footprint_outside_area = 0.0
        cleaned = {
            **item,
            "part": part,
            "part_known_current": part_known,
            "point_inside_boundary": point_inside,
            "spatial_location_usable": point_usable,
            "raw_footprint": raw_footprint,
            "footprint": footprint,
            "footprint_excluded": footprint_excluded,
            "footprint_boundary_clipped": boundary_clipped,
            "footprint_outside_area_m2": footprint_outside_area,
            "outside_footprint_geometry": outside_footprint_geometry,
            "geometry_status": geometry_status,
        }
        invalid_fields = []
        year = cleaned.get("completion_year")
        if year is not None and (
            not isinstance(year, (int, float))
            or not np.isfinite(year)
            or year < MIN_PLAUSIBLE_COMPLETION_YEAR
            or year > MAX_PLAUSIBLE_COMPLETION_YEAR
        ):
            cleaned["completion_year"] = None
            invalid_fields.append("completion_year")
        for field, maximum in (
            ("dwelling_count", 10000),
            ("floor_count", 300),
            ("footprint_area_m2", 10_000_000),
        ):
            value = cleaned.get(field)
            if value is not None and (
                not isinstance(value, (int, float))
                or not np.isfinite(value)
                or value < 0
                or value > maximum
            ):
                cleaned[field] = None
                invalid_fields.append(field)
        if invalid_fields:
            invalid_numeric_count += 1
            for field_name in invalid_fields:
                invalid_field_counts[field_name] += 1
        accepted.append(cleaned)
    footprint_outside_area = sum(
        float(item.get("footprint_outside_area_m2") or 0.0) for item in accepted
    )
    all_outside = bool(vfr_items and point_outside == len(vfr_items))
    reject_family = bool(all_outside and temporal["status"] == "same_reference_date")
    if point_outside:
        _add_issue(
            issues,
            code,
            "vfr_coordinates_outside_boundary",
            layer="vfr_buildings",
            source_id=source_id,
            status=STATUS_REJECTED if reject_family else STATUS_LIMITED,
            affected_count=point_outside,
            detail=(
                "VFR building points outside the validated municipality boundary"
                + (" (all points)" if all_outside else "")
            ),
            source_reference_dates=temporal["text"],
            temporal_compatibility=temporal["status"],
        )
    if missing_part or unknown_part:
        _add_issue(
            issues,
            code,
            "vfr_missing_or_unknown_part",
            layer="vfr_buildings",
            source_id=source_id,
            status=STATUS_LIMITED,
            affected_count=missing_part + unknown_part,
            detail=(
                "VFR building part code missing or not present in current municipality parts"
                + (
                    " (mixed-vintage conditional mapping)"
                    if temporal["status"]
                    == "mixed_reference_dates_conditional_cross_vintage"
                    else ""
                )
            ),
            source_reference_dates=temporal["text"],
            temporal_compatibility=temporal["status"],
        )
    if point_missing:
        _add_issue(
            issues,
            code,
            "vfr_point_missing",
            layer="vfr_buildings",
            source_id=source_id,
            status=STATUS_LIMITED,
            affected_count=point_missing,
            detail="VFR building definition point missing; building retained in register counts",
        )
    if footprint_outside:
        _add_issue(
            issues,
            code,
            "vfr_footprint_outside_boundary",
            layer="vfr_buildings",
            source_id=source_id,
            status=STATUS_LIMITED,
            affected_count=footprint_outside,
            detail=(
                "VFR footprint outside the municipal boundary clipped or excluded"
            ),
            clipped_count=footprint_clipped,
            excluded_count=footprint_excluded_outside,
            outside_area_m2=footprint_outside_area,
            source_reference_dates=temporal["text"],
            temporal_compatibility=temporal["status"],
        )
    if invalid_numeric_count:
        _add_issue(
            issues,
            code,
            "vfr_impossible_numeric_attribute",
            layer="vfr_buildings",
            source_id=source_id,
            status=STATUS_LIMITED,
            affected_count=invalid_numeric_count,
            detail=(
                "Impossible or non-finite VFR attributes excluded from summaries "
                "(not replaced by zero): "
                + ",".join(sorted(invalid_field_counts))
            ),
            field_counts=dict(sorted(invalid_field_counts.items())),
        )
    statuses = Counter(item.get("geometry_status") for item in accepted)
    if statuses.get("footprint_missing"):
        _add_issue(
            issues,
            code,
            "vfr_footprint_missing",
            layer="vfr_buildings",
            source_id=source_id,
            status=STATUS_LIMITED,
            affected_count=statuses["footprint_missing"],
            detail="VFR building footprint geometry not available in the register",
        )
    for field, check, status, text in (
        (
            "repaired_footprint",
            "vfr_footprint_repaired",
            STATUS_LIMITED,
            "VFR footprint repaired with make_valid",
        ),
        (
            "curved_footprint_excluded",
            "vfr_curved_footprint_excluded",
            STATUS_LIMITED,
            "VFR curved footprint excluded as unsupported",
        ),
        (
            "invalid_footprint_excluded",
            "vfr_invalid_footprint_excluded",
            STATUS_LIMITED,
            "VFR invalid footprint excluded",
        ),
        (
            "unsupported_footprint_excluded",
            "vfr_unsupported_footprint_excluded",
            STATUS_LIMITED,
            "VFR footprint with unsupported rings excluded",
        ),
    ):
        if statuses.get(field):
            _add_issue(
                issues,
                code,
                check,
                layer="vfr_buildings",
                source_id=source_id,
                status=status,
                affected_count=statuses[field],
                detail=text,
            )
    limited = bool(
        point_outside
        or missing_part
        or unknown_part
        or point_missing
        or footprint_outside
        or invalid_numeric_count
        or any(
            statuses.get(name)
            for name in (
                "repaired_footprint",
                "footprint_missing",
                "curved_footprint_excluded",
                "invalid_footprint_excluded",
                "unsupported_footprint_excluded",
                "outside_boundary_excluded",
            )
        )
        or temporal["status"]
        in {"mixed_reference_dates_conditional_cross_vintage", "unknown_reference_date"}
    )
    return {
        "accepted": accepted,
        "rejected_outside_ids": [],
        "part_names": part_names,
        "missing_part": missing_part,
        "unknown_part": unknown_part,
        "point_missing": point_missing,
        "point_outside": point_outside,
        "footprint_outside": footprint_outside,
        "footprint_clipped": footprint_clipped,
        "footprint_excluded_outside": footprint_excluded_outside,
        "footprint_outside_area_m2": footprint_outside_area,
        "invalid_numeric_count": invalid_numeric_count,
        "statuses": statuses,
        "limited": limited,
        "reject_family": reject_family,
        "temporal": temporal,
    }


def _build_building_statistics(
    code,
    prepared,
    points,
    vfr_source_id,
    reference_date,
    vfr_available,
    *,
    ruian_reference_date=_UNSPECIFIED,
):
    rows = []
    if not vfr_available or prepared is None:
        base = {
            "municipality_code": code,
            "geography_level": "municipality",
            "geography_code": "",
            "geography_name": "",
            "residential_type": "all",
            "building_count": None,
            "source_id": vfr_source_id,
            "reference_date": reference_date,
            "status": STATUS_UNAVAILABLE,
        }
        for field in CSV_FIELDS["registered_building_statistics.csv"]:
            base.setdefault(field, None)
        rows.append(base)
        return rows
    accepted = prepared["accepted"]
    base_limited = prepared["limited"]
    groups = [
        "all",
        "family",
        "apartment",
        "residential_other",
        "non_residential",
        "unknown_use",
    ]
    temporal_municipality = _temporal_summary({"vfr": reference_date})
    if ruian_reference_date is _UNSPECIFIED:
        temporal_part = temporal_municipality
    else:
        temporal_part = _temporal_summary(
            {"ruian": ruian_reference_date, "vfr": reference_date}
        )
    geographies = [
        ("municipality", "", "", accepted, temporal_municipality, STATUS_VALIDATED),
    ]
    official_part_codes = set(
        points["CO_B"]["KOD"].astype(str).tolist()
    )
    for row in points["CO_B"].sort_values("KOD").itertuples(index=False):
        part_code = str(row.KOD)
        geographies.append(
            (
                "municipality_part",
                part_code,
                row.NAZEV,
                [
                    item
                    for item in accepted
                    if item.get("part") is not None
                    and str(item.get("part")) == part_code
                ],
                temporal_part,
                STATUS_VALIDATED,
            )
        )
    for part_code in sorted(
        {
            str(item.get("part"))
            for item in accepted
            if item.get("part") is not None
            and str(item.get("part")) not in official_part_codes
        }
    ):
        geographies.append(
            (
                "municipality_part",
                part_code,
                None,
                [
                    item
                    for item in accepted
                    if item.get("part") is not None
                    and str(item.get("part")) == part_code
                ],
                temporal_part,
                STATUS_LIMITED,
            )
        )
    missing_items = [item for item in accepted if item.get("part") is None]
    if missing_items:
        geographies.append(
            (
                "municipality_part",
                "",
                "Neuvedená část obce",
                missing_items,
                temporal_part,
                STATUS_LIMITED,
            )
        )
    for geography_level, geography_code, geography_name, items, temporal, row_base_status in geographies:
        for group in groups:
            if group == "all":
                selected = items
            else:
                selected = [item for item in items if _building_group(item) == group]
            missing_attributes = any(
                item.get(field) is None
                for item in selected
                for field in (
                    "completion_year",
                    "dwelling_count",
                    "floor_count",
                    "footprint_area_m2",
                )
            )
            temporal_status = temporal["status"]
            status = row_base_status
            if base_limited or missing_attributes or temporal_status != "same_reference_date":
                status = STATUS_LIMITED
            row = {
                "municipality_code": code,
                "geography_level": geography_level,
                "geography_code": geography_code,
                "geography_name": geography_name,
                "residential_type": group,
                "source_reference_dates": temporal["text"],
                "temporal_compatibility": temporal_status,
                **_building_metrics(
                    selected,
                    vfr_source_id,
                    reference_date,
                    status,
                ),
            }
            rows.append(row)
    return rows

def _attribute_coverage_rows(code, prepared, vfr_items, source_id, reference_date, vfr_available):
    rows = []
    temporal = _temporal_summary({"vfr": reference_date})
    if not vfr_available or prepared is None:
        rows.append(
            {
                "municipality_code": code,
                "geography_level": "municipality",
                "geography_code": "",
                "geography_name": "",
                "building_scope": "all_registered_buildings",
                "building_type": "all",
                "attribute": "all",
                "record_type": "coverage",
                "category": "",
                "observed_count": None,
                "missing_count": None,
                "denominator": None,
                "coverage_pct": None,
                "category_count": None,
                "share_of_denominator_pct": None,
                "source_id": source_id,
                "reference_date": reference_date,
                "source_reference_dates": temporal["text"],
                "temporal_compatibility": temporal["status"],
                "status": STATUS_UNAVAILABLE,
            }
        )
        return rows
    accepted = prepared["accepted"]
    # Reuse the extracted registry summary for residential building attributes.
    for item in housing_quality.registry_summary(code, accepted, parts=False):
        denominator = item.get("denominator")
        value = item.get("value")
        if item.get("category") == "coverage":
            coverage = 100.0 * value / denominator if denominator and value is not None else None
            rows.append(
                {
                    "municipality_code": code,
                    "geography_level": "municipality",
                    "geography_code": "",
                    "geography_name": "",
                    "building_scope": "residential_buildings",
                    "building_type": item.get("building_type", "all"),
                    "attribute": item.get("indicator"),
                    "record_type": "coverage",
                    "category": "",
                    "observed_count": value,
                    "missing_count": (denominator - value)
                    if denominator is not None and value is not None
                    else None,
                    "denominator": denominator,
                    "coverage_pct": coverage,
                    "category_count": None,
                    "share_of_denominator_pct": None,
                    "source_id": source_id,
                    "reference_date": reference_date,
                    "source_reference_dates": temporal["text"],
                    "temporal_compatibility": temporal["status"],
                    "status": STATUS_LIMITED
                    if prepared["limited"]
                    or temporal["status"]
                    in {
                        "mixed_reference_dates_conditional_cross_vintage",
                        "unknown_reference_date",
                    }
                    or value != denominator
                    else STATUS_VALIDATED,
                }
            )
        else:
            category = item.get("category")
            rows.append(
                {
                    "municipality_code": code,
                    "geography_level": "municipality",
                    "geography_code": "",
                    "geography_name": "",
                    "building_scope": "residential_buildings",
                    "building_type": item.get("building_type", "all"),
                    "attribute": item.get("indicator"),
                    "record_type": "category_count",
                    "category": "missing_or_unknown"
                    if category == "unknown"
                    else str(category),
                    "observed_count": None,
                    "missing_count": None,
                    "denominator": denominator,
                    "coverage_pct": None,
                    "category_count": value,
                    "share_of_denominator_pct": 100.0 * value / denominator
                    if denominator and value is not None
                    else None,
                    "source_id": source_id,
                    "reference_date": reference_date,
                    "source_reference_dates": temporal["text"],
                    "temporal_compatibility": temporal["status"],
                    "status": STATUS_LIMITED
                    if prepared["limited"]
                    or temporal["status"]
                    in {
                        "mixed_reference_dates_conditional_cross_vintage",
                        "unknown_reference_date",
                    }
                    or category == "missing_or_unknown"
                    else STATUS_VALIDATED,
                }
            )
    # All registered buildings (including non-residential) for use and attribute coverage.
    attributes = [
        *housing_quality.CODELISTS.keys(),
        "completion_year",
        "dwelling_count",
        "floor_count",
        "footprint_area_m2",
        "geometry_status",
    ]
    for attribute in attributes:
        values = [
            (item.get(attribute) if item.get(attribute) is not None else None)
            for item in accepted
        ]
        observed = sum(value is not None for value in values)
        denominator = len(values)
        rows.append(
            {
                "municipality_code": code,
                "geography_level": "municipality",
                "geography_code": "",
                "geography_name": "",
                "building_scope": "all_registered_buildings",
                "building_type": "all",
                "attribute": attribute,
                "record_type": "coverage",
                "category": "",
                "observed_count": observed,
                "missing_count": denominator - observed,
                "denominator": denominator,
                "coverage_pct": 100.0 * observed / denominator if denominator else None,
                "category_count": None,
                "share_of_denominator_pct": None,
                "source_id": source_id,
                "reference_date": reference_date,
                "source_reference_dates": temporal["text"],
                "temporal_compatibility": temporal["status"],
                "status": STATUS_LIMITED
                if prepared["limited"]
                or temporal["status"]
                in {
                    "mixed_reference_dates_conditional_cross_vintage",
                    "unknown_reference_date",
                }
                or observed != denominator
                else STATUS_VALIDATED,
            }
        )
        counts = Counter(
            "missing_or_unknown" if value is None else str(value) for value in values
        )
        for category, count in sorted(counts.items()):
            rows.append(
                {
                    "municipality_code": code,
                    "geography_level": "municipality",
                    "geography_code": "",
                    "geography_name": "",
                    "building_scope": "all_registered_buildings",
                    "building_type": "all",
                    "attribute": attribute,
                    "record_type": "category_count",
                    "category": category,
                    "observed_count": None,
                    "missing_count": None,
                    "denominator": denominator,
                    "coverage_pct": None,
                    "category_count": count,
                    "share_of_denominator_pct": 100.0 * count / denominator
                    if denominator
                    else None,
                    "source_id": source_id,
                    "reference_date": reference_date,
                    "source_reference_dates": temporal["text"],
                    "temporal_compatibility": temporal["status"],
                    "status": STATUS_LIMITED
                    if prepared["limited"]
                    or temporal["status"]
                    in {
                        "mixed_reference_dates_conditional_cross_vintage",
                        "unknown_reference_date",
                    }
                    or category == "missing_or_unknown"
                    else STATUS_VALIDATED,
                }
            )
    return rows


def _density_metric_row(
    code,
    group,
    composition,
    metric,
    *,
    value=None,
    unit=None,
    q25=None,
    median_value=None,
    q75=None,
    cell_count=None,
    denominator_m2=None,
    denominator_definition,
    sample_rule,
    parameters,
    status,
    reference_date,
    edge_cell_count=None,
    edge_cell_share_pct=None,
    mean_cell_boundary_area_share_pct=None,
    temporal=None,
):
    temporal = temporal or {"status": "not_applicable", "text": ""}
    return {
        "municipality_code": code,
        "geographic_group": group,
        "composition": composition,
        "metric": metric,
        "value": value,
        "unit": unit,
        "q25": q25,
        "median": median_value,
        "q75": q75,
        "cell_count": cell_count,
        "denominator_m2": denominator_m2,
        "denominator_definition": denominator_definition,
        "sample_rule": sample_rule,
        "parameters": parameters,
        "edge_cell_count": edge_cell_count,
        "edge_cell_share_pct": edge_cell_share_pct,
        "mean_cell_boundary_area_share_pct": mean_cell_boundary_area_share_pct,
        "temporal_compatibility": temporal["status"],
        "source_reference_dates": temporal["text"],
        "status": status,
        "reference_date": reference_date,
    }


def _net_residential_proxy(
    code,
    prepared,
    parcels,
    issues,
    *,
    temporal=None,
):
    if prepared is None or prepared["accepted"] is None or parcels is None or parcels.empty:
        return None
    residential = [
        item
        for item in prepared["accepted"]
        if item.get("residential_type") is not None
    ]
    total_recorded = sum(
        int(item["dwelling_count"])
        for item in residential
        if item.get("dwelling_count") is not None
    )
    missing_dwelling_buildings = sum(
        1 for item in residential if item.get("dwelling_count") is None
    )
    if not residential:
        return {
            "proxy_area_m2": None,
            "matched_building_count": 0,
            "ambiguous_building_count": 0,
            "unmatched_building_count": 0,
            "spatial_unusable_building_count": 0,
            "missing_dwelling_building_count": 0,
            "matched_dwelling_count": 0,
            "recorded_dwelling_count": 0,
            "proxy_dwelling_coverage_pct": None,
            "proxy_building_coverage_pct": None,
            "net_density": None,
            "status": STATUS_UNAVAILABLE,
        }
    locations = []
    spatial_unusable = 0
    for item in residential:
        usable = item.get("spatial_location_usable", True)
        if not usable:
            spatial_unusable += 1
            continue
        point = item.get("point")
        if point is None and item.get("footprint") is not None:
            point = item["footprint"].representative_point()
        if point is not None and not point.is_empty:
            locations.append(
                {
                    "building_id": item["id"],
                    "dwelling_count": item.get("dwelling_count"),
                    "geometry": point,
                }
            )
    if not locations:
        return {
            "proxy_area_m2": None,
            "matched_building_count": 0,
            "ambiguous_building_count": 0,
            "unmatched_building_count": 0,
            "spatial_unusable_building_count": spatial_unusable,
            "missing_dwelling_building_count": missing_dwelling_buildings,
            "matched_missing_dwelling_building_count": None,
            "matched_dwelling_count": 0,
            "recorded_dwelling_count": total_recorded,
            "proxy_dwelling_coverage_pct": None,
            "proxy_building_coverage_pct": None,
            "net_density": None,
            "status": STATUS_UNAVAILABLE,
        }
    built_up = parcels[parcels["category_key"] == "13"].copy()
    if built_up.empty:
        return {
            "proxy_area_m2": None,
            "matched_building_count": None,
            "ambiguous_building_count": None,
            "unmatched_building_count": None,
            "spatial_unusable_building_count": spatial_unusable,
            "missing_dwelling_building_count": missing_dwelling_buildings,
            "matched_missing_dwelling_building_count": None,
            "matched_dwelling_count": None,
            "recorded_dwelling_count": total_recorded,
            "proxy_dwelling_coverage_pct": None,
            "proxy_building_coverage_pct": None,
            "net_density": None,
            "status": STATUS_UNAVAILABLE,
        }
    locations_frame = gpd.GeoDataFrame(locations, geometry="geometry", crs=METRIC_CRS)
    joined = gpd.sjoin(
        locations_frame,
        built_up[["ID_2", "geometry"]],
        how="left",
        predicate="within",
    )
    matches = joined.groupby("building_id")["ID_2"].agg(
        lambda values: sorted({str(value) for value in values.dropna()})
    )
    building_lookup = {row["building_id"]: row for row in locations}
    matched_rows = []
    ambiguous = 0
    unmatched = 0
    for building_id, ids in matches.items():
        if len(ids) > 1:
            ambiguous += 1
        elif len(ids) == 1:
            matched_rows.append((building_id, ids[0]))
        else:
            unmatched += 1
    # Buildings omitted from the join result have no matching parcel.
    unmatched += len(locations) - len(matches)
    if ambiguous:
        _add_issue(
            issues,
            code,
            "net_proxy_ambiguous_point_parcel_join",
            layer="parcel_proxy",
            source_id="cadastral_union",
            status=STATUS_LIMITED,
            affected_count=ambiguous,
            detail="Residential building locations matching multiple built-up parcels excluded from proxy density",
        )
    matched_ids = {parcel_id for _, parcel_id in matched_rows}
    matched_dwellings = sum(
        int(building_lookup[building_id]["dwelling_count"])
        for building_id, _ in matched_rows
        if building_lookup[building_id].get("dwelling_count") is not None
        and not pd.isna(building_lookup[building_id]["dwelling_count"])
    )
    matched_dwelling_missing = sum(
        1
        for building_id, _ in matched_rows
        if building_lookup[building_id].get("dwelling_count") is None
        or pd.isna(building_lookup[building_id]["dwelling_count"])
    )
    matched_dwelling_observed = len(matched_rows) - matched_dwelling_missing
    if not matched_ids:
        return {
            "proxy_area_m2": None,
            "matched_building_count": 0,
            "ambiguous_building_count": ambiguous,
            "unmatched_building_count": unmatched,
            "spatial_unusable_building_count": spatial_unusable,
            "missing_dwelling_building_count": missing_dwelling_buildings,
            "matched_missing_dwelling_building_count": None,
            "matched_dwelling_count": 0,
            "recorded_dwelling_count": total_recorded,
            "proxy_dwelling_coverage_pct": None,
            "proxy_building_coverage_pct": 0.0 if residential else None,
            "net_density": None,
            "status": STATUS_UNAVAILABLE,
        }
    selected = built_up[built_up["ID_2"].astype(str).isin(matched_ids)]
    proxy_area = float(selected.geometry.union_all().area)
    coverage = 100.0 * matched_dwellings / total_recorded if total_recorded > 0 else None
    building_coverage = 100.0 * len(matched_rows) / len(residential)
    net_density = (
        matched_dwellings / (proxy_area / HECTARE)
        if proxy_area > 0 and matched_dwelling_observed > 0
        else None
    )
    temporal_status = (temporal or {}).get("status")
    if temporal_status == "unknown_reference_date":
        return {
            "proxy_area_m2": None,
            "matched_building_count": None,
            "ambiguous_building_count": ambiguous,
            "unmatched_building_count": unmatched,
            "spatial_unusable_building_count": spatial_unusable,
            "missing_dwelling_building_count": missing_dwelling_buildings,
            "matched_missing_dwelling_building_count": None,
            "matched_dwelling_count": None,
            "recorded_dwelling_count": total_recorded,
            "proxy_dwelling_coverage_pct": None,
            "proxy_building_coverage_pct": None,
            "net_density": None,
            "status": STATUS_UNAVAILABLE,
        }
    status = (
        STATUS_LIMITED
        if ambiguous
        or unmatched
        or spatial_unusable
        or missing_dwelling_buildings
        or matched_dwelling_missing
        or total_recorded == 0
        or len(matched_rows) < len(residential)
        or temporal_status == "mixed_reference_dates_conditional_cross_vintage"
        else STATUS_VALIDATED
    )
    return {
        "proxy_area_m2": proxy_area,
        "matched_building_count": len(matched_rows),
        "ambiguous_building_count": ambiguous,
        "unmatched_building_count": unmatched,
        "spatial_unusable_building_count": spatial_unusable,
        "missing_dwelling_building_count": missing_dwelling_buildings,
        "matched_missing_dwelling_building_count": matched_dwelling_missing,
        "matched_dwelling_count": matched_dwellings,
        "recorded_dwelling_count": total_recorded,
        "proxy_dwelling_coverage_pct": coverage,
        "proxy_building_coverage_pct": building_coverage,
        "net_density": net_density,
        "status": status,
    }


def _cell_boundary_stats(cell_keys, boundary, cell_size):
    if not cell_keys:
        return {
            "cell_count": 0,
            "edge_cell_count": None,
            "edge_cell_share_pct": None,
            "mean_cell_boundary_area_share_pct": None,
            "gross_cell_area_m2": cell_size * cell_size,
        }
    cell_area = cell_size * cell_size
    shares = []
    edge_count = 0
    for cx, cy in cell_keys:
        cell = shapely.box(
            cx * cell_size, cy * cell_size, (cx + 1) * cell_size, (cy + 1) * cell_size
        )
        share = float(cell.intersection(boundary).area) / cell_area
        share = max(0.0, min(1.0, share))
        shares.append(share)
        if share < 1 - 1e-9:
            edge_count += 1
    return {
        "cell_count": len(cell_keys),
        "edge_cell_count": edge_count,
        "edge_cell_share_pct": 100.0 * edge_count / len(cell_keys),
        "mean_cell_boundary_area_share_pct": 100.0 * sum(shares) / len(shares),
        "gross_cell_area_m2": cell_area,
    }


def _safe_coverage_pct(area, boundary_area, issues, code, context):
    if area is None or boundary_area is None or boundary_area <= 0:
        return None, STATUS_UNAVAILABLE
    value = 100.0 * float(area) / float(boundary_area)
    if not np.isfinite(value) or value < -1e-9 or value > 100.0 + 1e-9:
        _add_issue(
            issues,
            code,
            "footprint_coverage_out_of_range",
            layer="vfr_buildings",
            source_id="vfr_buildings",
            status=STATUS_REJECTED,
            affected_count=1,
            detail=f"Dissolved clipped footprint coverage outside [0,100] for {context}",
        )
        return None, STATUS_REJECTED
    return max(0.0, min(100.0, value)), STATUS_VALIDATED


def _build_density_rows(
    code,
    prepared,
    boundary,
    parcels,
    vfr_available,
    reference_date,
    issues,
    *,
    density_settings=None,
    ruian_reference_date=_UNSPECIFIED,
    cadastral_reference_dates=_UNSPECIFIED,
):
    rows = []
    settings = _density_settings(density_settings)
    cell_size = settings["grid_size_m"]
    min_buildings = settings["grid_min_buildings"]
    min_coverage = settings["grid_min_dwelling_coverage"]
    family_threshold = settings["grid_family_threshold"]
    core_threshold = settings["core_density_threshold"]
    parameter_text = (
        f"cell_size_m={cell_size};min_buildings={min_buildings};"
        f"min_dwelling_coverage={min_coverage};"
        f"family_threshold={family_threshold};"
        f"core_threshold_dwelling_per_ha={core_threshold}"
    )
    sample_rule = (
        f"eligible cell: >= {min_buildings} residential buildings and >= "
        f"{min_coverage:.0%} observed dwelling counts; core: >= "
        f"{core_threshold} recorded dwellings per gross grid hectare"
    )
    gross_definition = (
        f"gross {cell_size:g} m grid cell area including all land uses "
        f"({cell_size * cell_size / HECTARE:g} ha per cell)"
    )
    vfr_temporal = _temporal_summary({"vfr": reference_date})
    if ruian_reference_date is _UNSPECIFIED:
        boundary_temporal = {"status": "not_applicable", "dates": {}, "text": ""}
    else:
        boundary_temporal = _temporal_summary(
            {"ruian": ruian_reference_date, "vfr": reference_date}
        )
    if cadastral_reference_dates is _UNSPECIFIED:
        cadastral_temporal = {"status": "not_applicable", "dates": {}, "text": ""}
    else:
        cadastral_dates = cadastral_reference_dates or {}
        cadastral_temporal = _temporal_summary(
            {
                **{
                    f"cadastre_{key}": value
                    for key, value in cadastral_dates.items()
                },
                "vfr": reference_date,
            }
        )
    boundary_area = float(boundary.area)
    if not vfr_available or prepared is None:
        for metric, group, comp, unit in (
            (
                "gross_grid_recorded_dwellings_per_gross_ha",
                "municipality",
                "all",
                "recorded_dwellings_per_gross_grid_hectare",
            ),
            (
                "mapped_residential_footprint_coverage_pct",
                "municipality",
                "all_residential",
                "percent",
            ),
            (
                "net_residential_density_recorded_dwellings_per_ha",
                "municipality",
                "all_residential",
                "recorded_dwellings_per_ha_proxy",
            ),
        ):
            rows.append(
                _density_metric_row(
                    code,
                    group,
                    comp,
                    metric,
                    unit=unit,
                    denominator_m2=boundary_area
                    if metric == "mapped_residential_footprint_coverage_pct"
                    else None,
                    denominator_definition=gross_definition
                    if metric == "gross_grid_recorded_dwellings_per_gross_ha"
                    else "municipal boundary area in EPSG:5514"
                    if metric == "mapped_residential_footprint_coverage_pct"
                    else "union of built-up cadastral parcels (category 13) containing a residential building location",
                    sample_rule=sample_rule,
                    parameters=parameter_text,
                    status=STATUS_UNAVAILABLE,
                    reference_date=reference_date,
                    temporal=vfr_temporal,
                )
            )
        return rows
    accepted = prepared["accepted"]
    base_status = STATUS_LIMITED if prepared["limited"] else STATUS_VALIDATED
    if vfr_temporal["status"] == "unknown_reference_date":
        grid_status = STATUS_UNAVAILABLE
        grid_values_allowed = False
    elif boundary_temporal["status"] == "unknown_reference_date":
        grid_status = STATUS_UNAVAILABLE
        grid_values_allowed = False
    elif boundary_temporal["status"] == "mixed_reference_dates_conditional_cross_vintage":
        grid_status = STATUS_LIMITED
        grid_values_allowed = True
    else:
        grid_status = base_status
        grid_values_allowed = True
    cells = spatial_capacity.density_cells(
        accepted,
        cell_size=cell_size,
        min_buildings=min_buildings,
        min_coverage=min_coverage,
        family_threshold=family_threshold,
    )
    zones = {
        (code, cx, cy): "morphological_core"
        if cell["recorded_dwellings_per_gross_grid_ha"] >= core_threshold
        else "morphological_peripheral"
        for (cx, cy), cell in cells.items()
    }
    all_zones = {(code, cx, cy): "all_eligible_cells" for cx, cy in cells}
    density_rows = spatial_capacity.density_context(
        {code: accepted},
        code,
        None,
        cell_zones=zones,
        cell_size=cell_size,
        min_buildings=min_buildings,
        min_coverage=min_coverage,
        family_threshold=family_threshold,
    )
    density_rows += spatial_capacity.density_context(
        {code: accepted},
        code,
        None,
        cell_zones=all_zones,
        cell_size=cell_size,
        min_buildings=min_buildings,
        min_coverage=min_coverage,
        family_threshold=family_threshold,
    )
    for item in density_rows:
        zone = item["geographic_group"]
        composition = item["composition"]
        if zone == "morphological_core":
            selected_keys = [
                key for key, cell in cells.items() if zones.get((code, *key)) == "morphological_core" and cell["composition"] == composition
            ]
        elif zone == "morphological_peripheral":
            selected_keys = [
                key for key, cell in cells.items() if zones.get((code, *key)) == "morphological_peripheral" and cell["composition"] == composition
            ]
        else:
            selected_keys = [
                key for key, cell in cells.items() if cell["composition"] == composition
            ]
        edge_stats = _cell_boundary_stats(selected_keys, boundary, cell_size)
        rows.append(
            _density_metric_row(
                code,
                zone,
                composition,
                "gross_grid_recorded_dwellings_per_gross_ha",
                unit=item["unit"],
                q25=item["q25"] if grid_values_allowed else None,
                median_value=item["median"] if grid_values_allowed else None,
                q75=item["q75"] if grid_values_allowed else None,
                cell_count=item["cell_count"],
                denominator_definition=gross_definition,
                sample_rule=sample_rule,
                parameters=parameter_text,
                edge_cell_count=edge_stats["edge_cell_count"],
                edge_cell_share_pct=edge_stats["edge_cell_share_pct"],
                mean_cell_boundary_area_share_pct=edge_stats[
                    "mean_cell_boundary_area_share_pct"
                ],
                status=grid_status,
                reference_date=reference_date,
                temporal=boundary_temporal
                if boundary_temporal["status"] != "not_applicable"
                else vfr_temporal,
            )
        )
    for zone in sorted({item["geographic_group"] for item in density_rows}):
        if zone == "morphological_core":
            selected_keys = [
                key
                for key, cell in cells.items()
                if zones.get((code, *key)) == "morphological_core"
            ]
        elif zone == "morphological_peripheral":
            selected_keys = [
                key
                for key, cell in cells.items()
                if zones.get((code, *key)) == "morphological_peripheral"
            ]
        else:
            selected_keys = list(cells.keys())
        if not selected_keys:
            continue
        values = [cells[key]["recorded_dwellings_per_gross_grid_ha"] for key in selected_keys]
        edge_stats = _cell_boundary_stats(selected_keys, boundary, cell_size)
        rows.append(
            _density_metric_row(
                code,
                zone,
                "all",
                "gross_grid_recorded_dwellings_per_gross_ha",
                unit="recorded_dwellings_per_gross_grid_hectare",
                q25=_quantile(values, 0.25) if grid_values_allowed else None,
                median_value=_median_or_none(values) if grid_values_allowed else None,
                q75=_quantile(values, 0.75) if grid_values_allowed else None,
                cell_count=len(values),
                denominator_definition=gross_definition,
                sample_rule=sample_rule,
                parameters=parameter_text,
                edge_cell_count=edge_stats["edge_cell_count"],
                edge_cell_share_pct=edge_stats["edge_cell_share_pct"],
                mean_cell_boundary_area_share_pct=edge_stats[
                    "mean_cell_boundary_area_share_pct"
                ],
                status=grid_status,
                reference_date=reference_date,
                temporal=boundary_temporal,
            )
        )
    # Explicit gross-cell boundary edge diagnostics without changing the gross denominator.
    all_cell_stats = _cell_boundary_stats(list(cells.keys()), boundary, cell_size)
    edge_temporal = boundary_temporal
    if edge_temporal["status"] == "not_applicable":
        edge_temporal = vfr_temporal
    edge_status = (
        STATUS_UNAVAILABLE
        if edge_temporal["status"] == "unknown_reference_date"
        else STATUS_LIMITED
        if edge_temporal["status"]
        == "mixed_reference_dates_conditional_cross_vintage"
        else base_status
    )
    for metric, value, unit in (
        (
            "gross_grid_edge_cell_share_pct",
            all_cell_stats["edge_cell_share_pct"],
            "percent",
        ),
        (
            "gross_grid_mean_cell_boundary_area_share_pct",
            all_cell_stats["mean_cell_boundary_area_share_pct"],
            "percent",
        ),
    ):
        rows.append(
            _density_metric_row(
                code,
                "all_eligible_cells",
                "all",
                metric,
                value=value
                if edge_status != STATUS_UNAVAILABLE
                else None,
                unit=unit,
                cell_count=all_cell_stats["cell_count"],
                denominator_definition=(
                    f"eligible {cell_size:g} m gross grid cells intersecting municipal boundary; "
                    f"gross cell area {all_cell_stats['gross_cell_area_m2']:g} m2"
                ),
                sample_rule=sample_rule,
                parameters=parameter_text,
                edge_cell_count=all_cell_stats["edge_cell_count"],
                edge_cell_share_pct=all_cell_stats["edge_cell_share_pct"],
                mean_cell_boundary_area_share_pct=all_cell_stats[
                    "mean_cell_boundary_area_share_pct"
                ],
                status=edge_status,
                reference_date=reference_date,
                temporal=edge_temporal,
            )
        )
    residential = [
        item for item in accepted if item.get("residential_type") is not None
    ]
    footprint_temporal = boundary_temporal
    if footprint_temporal["status"] == "not_applicable":
        footprint_temporal = vfr_temporal
    footprint_unknown = footprint_temporal["status"] == "unknown_reference_date"
    footprint_mixed = (
        footprint_temporal["status"]
        == "mixed_reference_dates_conditional_cross_vintage"
    )
    footprint_rows_by_class = {}
    for composition, subset in [
        ("all_residential", residential),
        ("family", [item for item in residential if item.get("residential_type") == "family"]),
        ("apartment", [item for item in residential if item.get("residential_type") == "apartment"]),
        (
            "residential_other",
            [item for item in residential if item.get("residential_type") == "residential_other"],
        ),
    ]:
        stats = _footprint_stats(subset)
        footprint_rows_by_class[composition] = stats
        dissolved = stats["mapped_footprint_sum_m2"]
        coverage_value, coverage_status = _safe_coverage_pct(
            dissolved, boundary_area, issues, code, f"{composition} residential footprint"
        )
        if footprint_unknown:
            coverage_value = None
            coverage_status = STATUS_UNAVAILABLE
            presented_dissolved = None
            presented_object = None
            presented_original = None
            presented_overlap = None
            presented_outside = None
        else:
            presented_dissolved = dissolved
            presented_object = stats["mapped_footprint_object_sum_m2"]
            presented_original = stats["mapped_footprint_original_object_sum_m2"]
            presented_overlap = stats["mapped_footprint_overlap_area_m2"]
            presented_outside = stats["mapped_footprint_outside_boundary_area_m2"]
        if composition == "all_residential" and not subset:
            coverage_status = STATUS_UNAVAILABLE
        elif composition != "all_residential" and not subset:
            coverage_status = STATUS_UNAVAILABLE
            coverage_value = None
        row_status = coverage_status
        if row_status == STATUS_VALIDATED and (
            base_status == STATUS_LIMITED
            or footprint_mixed
            or stats["mapped_footprint_missing_count"]
            or stats["mapped_footprint_count"] < len(subset)
        ):
            row_status = STATUS_LIMITED
        if footprint_missing_all := bool(subset and stats["mapped_footprint_count"] == 0):
            row_status = STATUS_UNAVAILABLE
        for metric, value, unit, definition, rule in (
            (
                "mapped_residential_footprint_area_m2",
                presented_dissolved,
                "m2",
                "dissolved union of accepted residential VFR footprints clipped to the municipal boundary",
                "accepted residential VFR buildings; overlaps counted once in dissolved area",
            ),
            (
                "mapped_residential_footprint_coverage_pct",
                coverage_value,
                "percent",
                "dissolved union area of clipped accepted residential VFR footprints / municipal boundary area",
                "accepted residential VFR buildings; overlaps counted once; covered land cannot exceed boundary",
            ),
            (
                "mapped_residential_footprint_object_sum_m2",
                presented_object,
                "m2",
                "raw sum of per-object clipped residential footprint areas (diagnostic; overlaps double counted)",
                "accepted residential VFR buildings with mapped footprint",
            ),
            (
                "mapped_residential_footprint_original_object_sum_m2",
                presented_original,
                "m2",
                "raw sum of pre-clip original residential footprint areas (diagnostic)",
                "accepted residential VFR buildings with original mapped footprint",
            ),
            (
                "mapped_residential_footprint_overlap_area_m2",
                presented_overlap,
                "m2",
                "per-object clipped footprint sum minus dissolved clipped union area",
                "accepted residential VFR buildings with mapped footprint",
            ),
            (
                "mapped_residential_footprint_outside_boundary_area_m2",
                presented_outside,
                "m2",
                "dissolved area of original residential footprints outside municipal boundary",
                "clipped/excluded boundary-straddling footprints reported separately",
            ),
        ):
            rows.append(
                _density_metric_row(
                    code,
                    "municipality",
                    composition,
                    metric,
                    value=value,
                    unit=unit,
                    denominator_m2=boundary_area
                    if metric == "mapped_residential_footprint_coverage_pct"
                    else None,
                    denominator_definition=definition,
                    sample_rule=f"{rule}; mapped={stats['mapped_footprint_count']}; "
                    f"missing={stats['mapped_footprint_missing_count']}",
                    parameters=parameter_text,
                    status=row_status if not footprint_missing_all else STATUS_UNAVAILABLE,
                    reference_date=reference_date,
                    temporal=footprint_temporal,
                )
            )
    # Cross-class overlap among residential footprint classes.
    class_unions = []
    for composition in ("family", "apartment", "residential_other"):
        subset = [
            item
            for item in residential
            if item.get("residential_type") == composition
            and item.get("footprint") is not None
            and not item.get("footprint_excluded")
        ]
        if subset:
            class_unions.append(shapely.union_all([item["footprint"] for item in subset]))
    all_stats = footprint_rows_by_class.get("all_residential", {})
    if footprint_unknown:
        cross_overlap = None
        cross_status = STATUS_UNAVAILABLE
    elif class_unions:
        class_sum = sum(geometry.area for geometry in class_unions)
        dissolved_all = all_stats.get("mapped_footprint_sum_m2")
        cross_overlap = (
            max(0.0, float(class_sum - dissolved_all))
            if dissolved_all is not None
            else None
        )
        cross_status = STATUS_LIMITED if footprint_mixed else base_status
    else:
        cross_overlap = None
        cross_status = STATUS_UNAVAILABLE
    rows.append(
        _density_metric_row(
            code,
            "municipality",
            "all_residential",
            "mapped_residential_footprint_cross_class_overlap_m2",
            value=cross_overlap,
            unit="m2",
            denominator_definition="sum of class-wise dissolved clipped footprint areas minus all-residential dissolved clipped footprint area",
            sample_rule="class-wise family/apartment/other residential overlap reported separately from total covered land",
            parameters=parameter_text,
            status=cross_status,
            reference_date=reference_date,
            temporal=footprint_temporal,
        )
    )
    matched = [
        item
        for item in residential
        if item.get("footprint") is not None
        and not item.get("footprint_excluded")
        and item.get("footprint_area_m2") is not None
    ]
    registered_values = [float(item["footprint_area_m2"]) for item in matched]
    mapped_values = [float(item["footprint"].area) for item in matched]
    registered_sum = sum(registered_values) if registered_values else None
    mapped_sum = sum(mapped_values) if mapped_values else None
    comparison_status = STATUS_UNAVAILABLE
    comparison_value = None
    if (
        not footprint_unknown
        and matched
        and registered_sum is not None
        and registered_sum > 0
    ):
        comparison_value = 100.0 * mapped_sum / registered_sum
        comparison_status = (
            STATUS_LIMITED
            if footprint_mixed
            or base_status == STATUS_LIMITED
            or len(matched) < len(residential)
            else STATUS_VALIDATED
        )
    rows.append(
        _density_metric_row(
            code,
            "municipality",
            "all_residential",
            "mapped_vs_registered_footprint_area_pct",
            value=comparison_value,
            unit="percent",
            denominator_m2=registered_sum,
            denominator_definition="sum of observed registered VFR footprint_area_m2 on the same matched residential building records",
            sample_rule=(
                f"matched records with both clipped mapped and observed registered footprint="
                f"{len(matched)}/{len(residential)}; mapped object sum / registered sum on matched records"
            ),
            parameters=parameter_text,
            status=comparison_status,
            reference_date=reference_date,
            temporal=footprint_temporal,
        )
    )
    proxy_temporal = cadastral_temporal
    if proxy_temporal["status"] == "not_applicable":
        proxy_temporal = vfr_temporal
    proxy = _net_residential_proxy(
        code, prepared, parcels, issues, temporal=proxy_temporal
    )
    if proxy is None:
        proxy = {
            "proxy_area_m2": None,
            "matched_building_count": None,
            "ambiguous_building_count": None,
            "unmatched_building_count": None,
            "spatial_unusable_building_count": None,
            "missing_dwelling_building_count": None,
            "matched_dwelling_count": None,
            "recorded_dwelling_count": None,
            "proxy_dwelling_coverage_pct": None,
            "proxy_building_coverage_pct": None,
            "net_density": None,
            "status": STATUS_UNAVAILABLE,
        }
    proxy_status = proxy["status"]
    if proxy_temporal["status"] == "mixed_reference_dates_conditional_cross_vintage" and proxy_status == STATUS_VALIDATED:
        proxy_status = STATUS_LIMITED
    rows.append(
        _density_metric_row(
            code,
            "municipality",
            "all_residential",
            "net_residential_area_proxy_m2",
            value=proxy["proxy_area_m2"],
            unit="m2",
            denominator_definition="union of built-up cadastral parcels (category 13) containing a residential building location",
            sample_rule="parcel proxy only; not a planning residential zone or available land; dissolvest parcels",
            parameters=parameter_text,
            status=proxy_status,
            reference_date=reference_date,
            temporal=proxy_temporal,
        )
    )
    rows.append(
        _density_metric_row(
            code,
            "municipality",
            "all_residential",
            "net_residential_density_recorded_dwellings_per_ha",
            value=proxy["net_density"],
            unit="recorded_dwellings_per_ha_proxy",
            denominator_m2=proxy["proxy_area_m2"],
            denominator_definition="union of built-up cadastral parcels (category 13) containing a residential building location",
            sample_rule=(
                f"matched residential buildings={proxy.get('matched_building_count')}; "
                f"ambiguous parcel joins={proxy.get('ambiguous_building_count')}; "
                f"unmatched buildings={proxy.get('unmatched_building_count')}; "
                f"missing dwelling counts={proxy.get('missing_dwelling_building_count')}; "
                f"matched missing dwelling counts={proxy.get('matched_missing_dwelling_building_count')}; "
                f"building coverage={proxy.get('proxy_building_coverage_pct')}; "
                f"dwelling coverage={proxy.get('proxy_dwelling_coverage_pct')}"
            ),
            parameters=parameter_text,
            status=proxy_status,
            reference_date=reference_date,
            temporal=proxy_temporal,
        )
    )
    for metric, key, unit in (
        ("net_residential_proxy_building_coverage_pct", "proxy_building_coverage_pct", "percent"),
        ("net_residential_proxy_dwelling_coverage_pct", "proxy_dwelling_coverage_pct", "percent"),
        ("net_residential_proxy_ambiguous_building_count", "ambiguous_building_count", "buildings"),
        ("net_residential_proxy_unmatched_building_count", "unmatched_building_count", "buildings"),
        ("net_residential_proxy_missing_dwelling_building_count", "missing_dwelling_building_count", "buildings"),
    ):
        rows.append(
            _density_metric_row(
                code,
                "municipality",
                "all_residential",
                metric,
                value=proxy.get(key),
                unit=unit,
                denominator_definition="accepted residential VFR buildings located within built-up cadastral parcels",
                sample_rule="proxy diagnostics distinguish missing dwelling counts and ambiguous or unmatched point-to-parcel joins",
                parameters=parameter_text,
                status=proxy_status,
                reference_date=reference_date,
                temporal=proxy_temporal,
            )
        )
    return rows

def _component_count(geometry):
    if geometry is None or geometry.is_empty:
        return 0
    if geometry.geom_type == "MultiPolygon":
        return len(geometry.geoms)
    return 1


def _filter_points_to_boundary(boundary, points, issues, code):
    filtered = {}
    outside = {}
    for layer, frame in points.items():
        if frame.empty:
            filtered[layer] = frame
            outside[layer] = 0
            continue
        inside = frame.geometry.apply(lambda geom: bool(boundary.covers(geom)))
        outside_count = int((~inside).sum())
        outside[layer] = outside_count
        if outside_count:
            _add_issue(
                issues,
                code,
                "points_outside_boundary",
                layer=layer,
                source_id=f"ruian_{code}",
                status=STATUS_LIMITED,
                affected_count=outside_count,
                detail="RÚIAN point records outside validated municipal boundary excluded",
            )
        filtered[layer] = frame.loc[inside].reset_index(drop=True)
    return filtered, outside


def _spatial_point_counts(points_frame, polygons, key="KOD"):
    if points_frame is None or points_frame.empty or polygons is None or polygons.empty:
        return {}
    join = gpd.sjoin(
        points_frame[["geometry"]],
        polygons[[key, "geometry"]],
        how="inner",
        predicate="within",
    )
    result = join.groupby(key).size().to_dict()
    return {str(k): int(v) for k, v in result.items()}


def _polygon_context_counts(points_frame, polygons, key):
    if points_frame is None or points_frame.empty or polygons is None or polygons.empty:
        return defaultdict(int)
    join = gpd.sjoin(
        points_frame[["geometry"]],
        polygons[[key, "geometry"]],
        how="inner",
        predicate="within",
    )
    return defaultdict(int, {str(k): int(v) for k, v in join.groupby(key).size().items()})


def _build_cadastral_rows(
    code,
    municipality_name,
    boundary,
    cadastral,
    settlements,
    cadastral_codes,
    audit_map,
    attrs_by_district,
    attrs_status,
    parcels,
    metadata_by_district,
    uhdp_rows,
    uhdp_date,
    uhdp_available,
    points,
    vfr_prepared,
    vfr_available,
    land_rows,
    issues,
    *,
    ruian_reference_date=_UNSPECIFIED,
    vfr_reference_date=_UNSPECIFIED,
):
    cadastral_names = {
        str(row.KOD): row.NAZEV for row in cadastral.itertuples(index=False)
    }
    zsj_by_cadastre = Counter(
        str(value) for value in settlements["KATUZE_KOD"].tolist()
    )
    address_counts = _spatial_point_counts(
        points.get("ADRM_B"), cadastral, key="KOD"
    )
    building_counts = _spatial_point_counts(
        points.get("SO_B"), cadastral, key="KOD"
    )
    vfr_points = None
    residential_points = None
    if vfr_available and vfr_prepared is not None:
        accepted = vfr_prepared["accepted"]
        rows = [
            {"building_id": item["id"], "geometry": item["point"]}
            for item in accepted
            if item.get("point") is not None
        ]
        if rows:
            vfr_points = gpd.GeoDataFrame(rows, geometry="geometry", crs=METRIC_CRS)
        res_rows = [
            {"building_id": item["id"], "geometry": item["point"]}
            for item in accepted
            if item.get("point") is not None and item.get("residential_type") is not None
        ]
        if res_rows:
            residential_points = gpd.GeoDataFrame(
                res_rows, geometry="geometry", crs=METRIC_CRS
            )
    vfr_counts = _polygon_context_counts(vfr_points, cadastral, "KOD")
    residential_counts = _polygon_context_counts(residential_points, cadastral, "KOD")
    land_by_district = defaultdict(list)
    for item in land_rows:
        if item.get("geography_level") == "cadastral_district":
            land_by_district[item["cadastral_code"]].append(item)
    rows = []
    for row in cadastral.sort_values("KOD").itertuples(index=False):
        district_code = str(row.KOD)
        audit = audit_map.get(district_code, {})
        attrs = attrs_by_district.get(district_code)
        geo = parcels[parcels["cadastral_code"] == district_code] if not parcels.empty else parcels
        geometry_available = not geo.empty and audit.get("status") == "available"
        attribute_available = attrs is not None
        metadata = metadata_by_district.get(district_code) or {}
        cad_reference_date = metadata.get("updated_date")
        temporal_dates = {"cadastre": cad_reference_date}
        if ruian_reference_date is not _UNSPECIFIED:
            temporal_dates["ruian"] = ruian_reference_date
        if vfr_reference_date is not _UNSPECIFIED:
            temporal_dates["vfr"] = vfr_reference_date
        row_temporal = _temporal_summary(temporal_dates)
        boundary_temporal_known = not (
            cad_reference_date is None
            or (
                ruian_reference_date is not _UNSPECIFIED
                and ruian_reference_date is None
            )
        )
        repaired = sum(
            _issue_totals(issues, name, check)
            for name in (f"cadastre_{district_code}", f"cadastre_{district_code}_attributes")
            for check in ("geometry_repaired",)
        )
        excluded = sum(
            _issue_totals(issues, name, check)
            for name in (f"cadastre_{district_code}", f"cadastre_{district_code}_attributes")
            for check in ("geometry_excluded", "geometry_type_excluded")
        )
        duplicate_geo = _issue_totals(
            issues, f"cadastre_{district_code}", "duplicate_key_quarantined"
        )
        duplicate_attr = _issue_totals(
            issues, f"cadastre_{district_code}_attributes", "duplicate_key_quarantined"
        )
        geometry_area = float(geo["geometry_area_m2"].sum()) if geometry_available else None
        dissolved_geometry_area = (
            float(geo.geometry.union_all().area) if geometry_available else None
        )
        declared_values = (
            [float(value) for value in attrs["declared_area_m2"].dropna().tolist()]
            if attribute_available
            else []
        )
        declared_area = sum(declared_values) if declared_values else None
        geo_ids = set(geo["ID_2"].astype(str)) if geometry_available else set()
        attr_ids = set(attrs["ID_2"].astype(str)) if attribute_available else set()
        matched = len(geo_ids & attr_ids) if geometry_available and attribute_available else None
        geometry_only = (
            len(geo_ids - attr_ids) if geometry_available and attribute_available else None
        )
        attribute_only = (
            len(attr_ids - geo_ids) if geometry_available and attribute_available else None
        )
        invalid_area_count = (
            int((attrs["area_status"] == "invalid_area").sum())
            if attribute_available
            else None
        )
        if not uhdp_available:
            uhdp_status = "uhdp_unavailable"
        elif district_code not in uhdp_rows:
            uhdp_status = "uhdp_cadastral_row_missing"
        elif not audit.get("parcel_inventory_complete", False):
            uhdp_status = "inventory_incomplete_not_comparable"
        elif cad_reference_date is None:
            uhdp_status = "cadastre_reference_date_unavailable"
        elif uhdp_date != cad_reference_date:
            uhdp_status = "vintage_mismatch_not_comparable"
        else:
            district_comparisons = {
                item.get("comparison_status") for item in land_by_district[district_code]
            }
            comparable = {"matched", "discrepancy"}
            if district_comparisons and district_comparisons <= comparable:
                uhdp_status = (
                    "discrepancy"
                    if "discrepancy" in district_comparisons
                    else "matched"
                )
            elif not district_comparisons:
                uhdp_status = "not_comparable_missing_category"
            else:
                uhdp_status = "partial_category_comparison"
        land_registered = [
            item["registered_area_m2"]
            for item in land_by_district[district_code]
            if item.get("registered_area_m2") is not None
            and item.get("category_status") != "unavailable"
        ]
        land_geometry = [
            item["geometry_area_m2"]
            for item in land_by_district[district_code]
            if item.get("geometry_area_m2") is not None
            and item.get("category_status") != "unavailable"
        ]
        status = (
            STATUS_UNAVAILABLE
            if not geometry_available and not attribute_available
            else STATUS_LIMITED
            if (
                not geometry_available
                or not attribute_available
                or not audit.get("parcel_inventory_complete", False)
                or repaired
                or excluded
                or duplicate_geo
                or duplicate_attr
                or (geometry_only or 0) > 0
                or (attribute_only or 0) > 0
                or (invalid_area_count or 0) > 0
                or (audit.get("overlapping_parcel_above_sliver_m2") or 0) > 0
                or (audit.get("gap_to_ruian_district_m2") or 0) > BOUNDARY_TOLERANCE_M2
                or (audit.get("outside_ruian_district_m2") or 0) > BOUNDARY_TOLERANCE_M2
                or row_temporal["status"]
                in {"mixed_reference_dates_conditional_cross_vintage", "unknown_reference_date"}
                or any(
                    item.get("status") not in {STATUS_VALIDATED, None}
                    for item in land_by_district[district_code]
                )
            )
            else STATUS_VALIDATED
        )
        rows.append(
            {
                "municipality_code": code,
                "geography_level": "cadastral_district",
                "cadastral_code": district_code,
                "cadastral_name": cadastral_names.get(district_code),
                "source_id": f"cadastre_{district_code}",
                "source_status": audit.get("status", attrs_status.get(district_code, "unavailable")),
                "source_reference_date": cad_reference_date,
                "ruian_reference_date": (
                    None
                    if ruian_reference_date is _UNSPECIFIED
                    else ruian_reference_date
                ),
                "vfr_reference_date": (
                    None
                    if vfr_reference_date is _UNSPECIFIED
                    else vfr_reference_date
                ),
                "source_reference_dates": row_temporal["text"],
                "temporal_compatibility": row_temporal["status"],
                "ruian_area_m2": float(row.geometry.area),
                "ruian_area_ha": float(row.geometry.area) / HECTARE,
                "geometry_parcel_count": len(geo) if geometry_available else None,
                "attribute_parcel_count": len(attrs) if attribute_available else None,
                "matched_parcel_count": matched,
                "geometry_only_count": geometry_only,
                "attribute_only_count": attribute_only,
                "geometry_area_m2": geometry_area,
                "geometry_area_raw_sum_m2": geometry_area,
                "geometry_area_dissolved_m2": dissolved_geometry_area,
                "declared_area_m2": declared_area,
                "declared_minus_geometry_area_m2": declared_area - geometry_area
                if declared_area is not None and geometry_area is not None
                else None,
                "coverage_of_ruian_district_pct": audit.get("coverage_of_ruian_district_pct")
                if boundary_temporal_known
                else None,
                "gap_to_ruian_district_m2": audit.get("gap_to_ruian_district_m2")
                if boundary_temporal_known
                else None,
                "outside_ruian_district_m2": audit.get("outside_ruian_district_m2")
                if boundary_temporal_known
                else None,
                "overlapping_parcel_above_sliver_m2": audit.get(
                    "overlapping_parcel_above_sliver_m2"
                ),
                "overlapping_pair_count_above_sliver": audit.get(
                    "overlapping_pair_count_above_sliver"
                ),
                "repaired_geometry_count": repaired
                if geometry_available or attribute_available
                else None,
                "excluded_geometry_count": excluded
                if geometry_available or attribute_available
                else None,
                "quarantined_duplicate_geometry_count": duplicate_geo
                if geometry_available or audit
                else None,
                "quarantined_duplicate_attribute_count": duplicate_attr
                if attribute_available
                else None,
                "missing_attribute_count": geometry_only,
                "invalid_area_count": invalid_area_count,
                "zsj_count": zsj_by_cadastre.get(district_code, 0),
                "address_point_count": address_counts.get(district_code, 0),
                "building_object_count": building_counts.get(district_code, 0),
                "vfr_building_count": vfr_counts.get(district_code, 0)
                if vfr_available
                else None,
                "vfr_residential_building_count": residential_counts.get(district_code, 0)
                if vfr_available
                else None,
                "uhdp_reference_date": uhdp_date if uhdp_available else None,
                "uhdp_total_parcel_count": uhdp_rows.get(district_code, {}).get(
                    "total_parcel_count"
                )
                if uhdp_available and uhdp_status in {"matched", "discrepancy"}
                else None,
                "uhdp_total_area_m2": uhdp_rows.get(district_code, {}).get("total_area_m2")
                if uhdp_available and uhdp_status in {"matched", "discrepancy"}
                else None,
                "uhdp_comparison_status": uhdp_status,
                "land_category_registered_area_m2": sum(land_registered)
                if land_registered
                else None,
                "land_category_geometry_area_m2": sum(land_geometry)
                if land_geometry
                else None,
                "records_raw": audit.get("records_raw"),
                "removed_cross_district_duplicates": audit.get(
                    "removed_cross_district_duplicates", 0
                ),
                "inventory_status": audit.get("inventory_status", "unavailable"),
                "inventory_complete_district_count": 1
                if audit.get("parcel_inventory_complete")
                else 0,
                "raw_geometry_record_count": audit.get(
                    "raw_geometry_record_count"
                ),
                "accepted_geometry_record_count": audit.get(
                    "accepted_geometry_record_count"
                ),
                "raw_attribute_record_count": audit.get(
                    "raw_attribute_record_count"
                ),
                "accepted_attribute_record_count": audit.get(
                    "accepted_attribute_record_count"
                ),
                "status": status,
            }
        )
    available_rows = [item for item in rows if item["status"] != STATUS_UNAVAILABLE]
    geometry_rows = [
        item for item in rows if item["geometry_parcel_count"] is not None
    ]
    attr_rows = [item for item in rows if item["attribute_parcel_count"] is not None]
    municipality_row = {
        "municipality_code": code,
        "geography_level": "municipality",
        "cadastral_code": "",
        "cadastral_name": municipality_name,
        "source_id": "cadastral_union",
        "source_status": "available" if available_rows else "unavailable",
        "source_reference_date": "",
        "ruian_reference_date": (
            None if ruian_reference_date is _UNSPECIFIED else ruian_reference_date
        ),
        "vfr_reference_date": (
            None if vfr_reference_date is _UNSPECIFIED else vfr_reference_date
        ),
        "source_reference_dates": "",
        "temporal_compatibility": "same_reference_date",
        "ruian_area_m2": float(boundary.area),
        "ruian_area_ha": float(boundary.area) / HECTARE,
        "geometry_parcel_count": sum(
            int(item["geometry_parcel_count"]) for item in geometry_rows
        )
        if geometry_rows
        else None,
        "attribute_parcel_count": sum(
            int(item["attribute_parcel_count"]) for item in attr_rows
        )
        if attr_rows
        else None,
        "matched_parcel_count": sum(
            int(item["matched_parcel_count"])
            for item in rows
            if item["matched_parcel_count"] is not None
        )
        if geometry_rows and attr_rows
        else None,
        "geometry_only_count": sum(
            int(item["geometry_only_count"])
            for item in rows
            if item["geometry_only_count"] is not None
        )
        if geometry_rows and attr_rows
        else None,
        "attribute_only_count": sum(
            int(item["attribute_only_count"])
            for item in rows
            if item["attribute_only_count"] is not None
        )
        if geometry_rows and attr_rows
        else None,
        "geometry_area_m2": sum(
            float(item["geometry_area_m2"])
            for item in geometry_rows
            if item["geometry_area_m2"] is not None
        )
        if geometry_rows
        else None,
        "declared_area_m2": sum(
            float(item["declared_area_m2"])
            for item in attr_rows
            if item["declared_area_m2"] is not None
        )
        if any(item["declared_area_m2"] is not None for item in attr_rows)
        else None,
        "declared_minus_geometry_area_m2": None,
        "coverage_of_ruian_district_pct": None,
        "gap_to_ruian_district_m2": None,
        "outside_ruian_district_m2": None,
        "overlapping_parcel_above_sliver_m2": None,
        "overlapping_pair_count_above_sliver": None,
        "repaired_geometry_count": sum(
            int(item["repaired_geometry_count"] or 0) for item in rows
        )
        if geometry_rows or attr_rows
        else None,
        "excluded_geometry_count": sum(
            int(item["excluded_geometry_count"] or 0) for item in rows
        )
        if geometry_rows or attr_rows
        else None,
        "quarantined_duplicate_geometry_count": sum(
            int(item["quarantined_duplicate_geometry_count"] or 0) for item in rows
        )
        if geometry_rows
        else None,
        "quarantined_duplicate_attribute_count": sum(
            int(item["quarantined_duplicate_attribute_count"] or 0) for item in rows
        )
        if attr_rows
        else None,
        "missing_attribute_count": sum(
            int(item["geometry_only_count"] or 0) for item in rows
        )
        if geometry_rows and attr_rows
        else None,
        "invalid_area_count": sum(
            int(item["invalid_area_count"] or 0) for item in attr_rows
        )
        if attr_rows
        else None,
        "zsj_count": sum(int(item["zsj_count"] or 0) for item in rows)
        if rows
        else None,
        "address_point_count": sum(int(item["address_point_count"] or 0) for item in rows)
        if rows
        else None,
        "building_object_count": sum(int(item["building_object_count"] or 0) for item in rows)
        if rows and points.get("SO_B") is not None
        else None,
        "vfr_building_count": sum(
            int(item["vfr_building_count"] or 0) for item in rows
        )
        if vfr_available
        else None,
        "vfr_residential_building_count": sum(
            int(item["vfr_residential_building_count"] or 0) for item in rows
        )
        if vfr_available
        else None,
        "uhdp_reference_date": uhdp_date if uhdp_available else None,
        "uhdp_total_parcel_count": None,
        "uhdp_total_area_m2": None,
        "uhdp_comparison_status": "not_applicable_municipality_aggregate"
        if uhdp_available
        else "uhdp_unavailable",
        "land_category_registered_area_m2": sum(
            float(item["land_category_registered_area_m2"])
            for item in rows
            if item["land_category_registered_area_m2"] is not None
        )
        if any(item["land_category_registered_area_m2"] is not None for item in rows)
        else None,
        "land_category_geometry_area_m2": sum(
            float(item["land_category_geometry_area_m2"])
            for item in rows
            if item["land_category_geometry_area_m2"] is not None
        )
        if any(item["land_category_geometry_area_m2"] is not None for item in rows)
        else None,
        "raw_geometry_record_count": _sum_optional_counts(
            item.get("raw_geometry_record_count") for item in rows
        ),
        "accepted_geometry_record_count": _sum_optional_counts(
            item.get("accepted_geometry_record_count") for item in rows
        ),
        "raw_attribute_record_count": _sum_optional_counts(
            item.get("raw_attribute_record_count") for item in rows
        ),
        "accepted_attribute_record_count": _sum_optional_counts(
            item.get("accepted_attribute_record_count") for item in rows
        ),
        "inventory_complete_district_count": sum(
            1 for item in rows if item.get("inventory_status") == "complete"
        ),
        "inventory_status": (
            "complete"
            if rows
            and all(item.get("inventory_status") == "complete" for item in rows)
            else "unavailable"
            if not rows
            or all(item.get("inventory_status") == "unavailable" for item in rows)
            else "partial"
        ),
        "status": STATUS_UNAVAILABLE
        if not available_rows
        else STATUS_LIMITED
        if len(available_rows) < len(cadastral_codes)
        or any(item["status"] == STATUS_LIMITED for item in available_rows)
        else STATUS_VALIDATED,
    }
    municipality_temporal = _temporal_summary(
        {
            **(
                {"ruian": ruian_reference_date}
                if ruian_reference_date is not _UNSPECIFIED
                else {}
            ),
            **{
                f"cadastre_{value}": (
                    metadata_by_district.get(value) or {}
                ).get("updated_date")
                for value in cadastral_codes
            },
            **(
                {"uhdp": uhdp_date}
                if uhdp_available or uhdp_date
                else {}
            ),
            **(
                {"vfr": vfr_reference_date}
                if vfr_available and vfr_reference_date is not _UNSPECIFIED
                else {}
            ),
        }
    )
    municipality_row["source_reference_dates"] = municipality_temporal["text"]
    municipality_row["temporal_compatibility"] = municipality_temporal["status"]
    if (
        municipality_row["declared_area_m2"] is not None
        and municipality_row["geometry_area_m2"] is not None
    ):
        municipality_row["declared_minus_geometry_area_m2"] = (
            municipality_row["declared_area_m2"] - municipality_row["geometry_area_m2"]
        )
    rows.append(municipality_row)
    return rows, cadastral_names


def _build_settlement_rows(
    code,
    boundary,
    cadastral,
    settlements,
    points,
    cadastral_names,
    vfr_prepared,
    vfr_available,
    ruian_reference_date,
    vfr_source_id,
    vfr_reference_date,
):
    result, parts = settlement_context(settlements, points)
    settlements = result
    settlement_temporal_dates = {"ruian": ruian_reference_date}
    if vfr_available:
        settlement_temporal_dates["vfr"] = vfr_reference_date
    settlement_temporal = _temporal_summary(settlement_temporal_dates)
    address_counts = _spatial_point_counts(points.get("ADRM_B"), settlements, key="KOD")
    building_counts = _spatial_point_counts(points.get("SO_B"), settlements, key="KOD")
    vfr_counts = defaultdict(int)
    vfr_res_counts = defaultdict(int)
    if vfr_available and vfr_prepared is not None:
        accepted_points = [
            {"building_id": item["id"], "residential": item.get("residential_type") is not None,
             "geometry": item["point"]}
            for item in vfr_prepared["accepted"]
            if item.get("point") is not None
        ]
        if accepted_points:
            vfr_frame = gpd.GeoDataFrame(
                accepted_points, geometry="geometry", crs=METRIC_CRS
            )
            join = gpd.sjoin(
                vfr_frame,
                settlements[["KOD", "geometry"]],
                how="inner",
                predicate="within",
            )
            for zsj_code, group in join.groupby("KOD"):
                vfr_counts[str(zsj_code)] = int(len(group))
                vfr_res_counts[str(zsj_code)] = int(group["residential"].sum())
    rows = []
    part_names = {
        str(row.KOD): row.NAZEV for row in points["CO_B"].itertuples(index=False)
    }
    for row in settlements.sort_values("KOD").itertuples(index=False):
        zsj_code = str(row.KOD)
        cadastral_code = str(row.KATUZE_KOD)
        part_codes = list(row.part_codes or [])
        basis = row.part_basis
        status = (
            STATUS_LIMITED
            if basis != "address_points_in_zsj"
            or not vfr_available
            or settlement_temporal["status"]
            in {"mixed_reference_dates_conditional_cross_vintage", "unknown_reference_date"}
            else STATUS_VALIDATED
        )
        rows.append(
            {
                "municipality_code": code,
                "geography_level": "zsj",
                "geography_code": zsj_code,
                "geography_name": row.NAZEV,
                "cadastral_code": cadastral_code,
                "cadastral_name": cadastral_names.get(cadastral_code),
                "area_m2": float(row.geometry.area),
                "area_ha": float(row.geometry.area) / HECTARE,
                "geometry_component_count": _component_count(row.geometry),
                "official_cadastral_relation": f"ZSJ KATUZE_KOD={cadastral_code}",
                "related_municipality_part_codes_inferred": ";".join(
                    sorted(part_codes)
                )
                if part_codes
                else None,
                "related_municipality_parts_inferred": ";".join(
                    sorted(part_names.get(item, item) for item in part_codes)
                )
                if part_codes
                else None,
                "related_zsj_codes_inferred": None,
                "related_cadastral_codes_inferred": None,
                "spatial_inference_basis": basis,
                "address_point_count": address_counts.get(zsj_code, 0),
                "building_object_count": building_counts.get(zsj_code, 0),
                "address_point_count_basis": "spatial_within_zsj",
                "building_object_count_basis": "spatial_within_zsj",
                "vfr_building_count": vfr_counts.get(zsj_code, 0)
                if vfr_available
                else None,
                "vfr_residential_building_count": vfr_res_counts.get(zsj_code, 0)
                if vfr_available
                else None,
                "vfr_count_basis": "spatial_within_zsj",
                "representative_point_x": None,
                "representative_point_y": None,
                "source_id": f"ruian_{code}",
                "reference_date": ruian_reference_date,
                "vfr_reference_date": vfr_reference_date if vfr_available else None,
                "source_reference_dates": settlement_temporal["text"],
                "temporal_compatibility": settlement_temporal["status"],
                "status": status,
            }
        )
    address_part_counts = Counter(
        str(value) for value in points.get("ADRM_B", {}).get("COBCE_KOD", []).dropna()
    )
    building_part_counts = Counter(
        str(value) for value in points.get("SO_B", {}).get("COBCE_KOD", []).dropna()
    )
    vfr_part_counts = Counter()
    vfr_part_res_counts = Counter()
    if vfr_available and vfr_prepared is not None:
        for item in vfr_prepared["accepted"]:
            if item.get("part"):
                vfr_part_counts[str(item["part"])] += 1
                if item.get("residential_type") is not None:
                    vfr_part_res_counts[str(item["part"])] += 1
    for row in points["CO_B"].sort_values("KOD").itertuples(index=False):
        part_code = str(row.KOD)
        point = row.geometry
        part_addresses = points.get("ADRM_B", gpd.GeoDataFrame())
        if not part_addresses.empty:
            this_part = part_addresses[
                part_addresses["COBCE_KOD"].astype(str) == part_code
            ]
        else:
            this_part = part_addresses
        zsj_codes = sorted(
            set(_spatial_point_counts(this_part, settlements, key="KOD").keys())
        )
        cadastral_codes_inferred = sorted(
            set(_spatial_point_counts(this_part, cadastral, key="KOD").keys())
        )
        rows.append(
            {
                "municipality_code": code,
                "geography_level": "municipality_part",
                "geography_code": part_code,
                "geography_name": row.NAZEV,
                "cadastral_code": None,
                "cadastral_name": None,
                "area_m2": None,
                "area_ha": None,
                "geometry_component_count": None,
                "official_cadastral_relation": None,
                "related_municipality_part_codes_inferred": None,
                "related_municipality_parts_inferred": None,
                "related_zsj_codes_inferred": ";".join(zsj_codes) if zsj_codes else None,
                "related_cadastral_codes_inferred": ";".join(cadastral_codes_inferred)
                if cadastral_codes_inferred
                else None,
                "spatial_inference_basis": "address_points_in_zsj"
                if zsj_codes
                else "unavailable",
                "address_point_count": address_part_counts.get(part_code, 0),
                "building_object_count": building_part_counts.get(part_code, 0),
                "address_point_count_basis": "official_COBCE_KOD",
                "building_object_count_basis": "official_COBCE_KOD",
                "vfr_building_count": vfr_part_counts.get(part_code, 0)
                if vfr_available
                else None,
                "vfr_residential_building_count": vfr_part_res_counts.get(part_code, 0)
                if vfr_available
                else None,
                "vfr_count_basis": "official_vfr_part",
                "representative_point_x": float(point.x),
                "representative_point_y": float(point.y),
                "source_id": f"ruian_{code}",
                "reference_date": ruian_reference_date,
                "vfr_reference_date": vfr_reference_date if vfr_available else None,
                "source_reference_dates": settlement_temporal["text"],
                "temporal_compatibility": settlement_temporal["status"],
                "status": STATUS_LIMITED
                if not vfr_available
                or settlement_temporal["status"]
                in {
                    "mixed_reference_dates_conditional_cross_vintage",
                    "unknown_reference_date",
                }
                else STATUS_VALIDATED,
            }
        )
    # Preserve VFR part codes not present in the current part inventory and records
    # with missing part codes; they are not dropped because of a mixed-vintage inventory.
    official_codes = {
        str(row.KOD) for row in points["CO_B"].itertuples(index=False)
    }
    extra_part_codes = sorted(
        code_value
        for code_value in set(vfr_part_counts) | set(vfr_part_res_counts)
        if code_value not in official_codes
    )
    for part_code in extra_part_codes:
        rows.append(
            {
                "municipality_code": code,
                "geography_level": "municipality_part",
                "geography_code": part_code,
                "geography_name": None,
                "cadastral_code": None,
                "cadastral_name": None,
                "area_m2": None,
                "area_ha": None,
                "geometry_component_count": None,
                "official_cadastral_relation": None,
                "related_municipality_part_codes_inferred": None,
                "related_municipality_parts_inferred": None,
                "related_zsj_codes_inferred": None,
                "related_cadastral_codes_inferred": None,
                "spatial_inference_basis": "unavailable",
                "address_point_count": None,
                "building_object_count": None,
                "address_point_count_basis": "unavailable",
                "building_object_count_basis": "unavailable",
                "vfr_building_count": vfr_part_counts.get(part_code, 0),
                "vfr_residential_building_count": vfr_part_res_counts.get(part_code, 0),
                "vfr_count_basis": "official_vfr_part_code_not_in_current_ruian_parts",
                "representative_point_x": None,
                "representative_point_y": None,
                "source_id": f"vfr_{code}",
                "reference_date": vfr_reference_date,
                "vfr_reference_date": vfr_reference_date if vfr_available else None,
                "source_reference_dates": settlement_temporal["text"],
                "temporal_compatibility": settlement_temporal["status"],
                "status": STATUS_LIMITED,
            }
        )
    missing_part_vfr = (
        []
        if not vfr_available or vfr_prepared is None
        else [
            item
            for item in vfr_prepared.get("accepted") or []
            if item.get("part") is None
        ]
    )
    if missing_part_vfr:
        rows.append(
            {
                "municipality_code": code,
                "geography_level": "municipality_part",
                "geography_code": "",
                "geography_name": "Neuvedená část obce (VFR)",
                "cadastral_code": None,
                "cadastral_name": None,
                "area_m2": None,
                "area_ha": None,
                "geometry_component_count": None,
                "official_cadastral_relation": None,
                "related_municipality_part_codes_inferred": None,
                "related_municipality_parts_inferred": None,
                "related_zsj_codes_inferred": None,
                "related_cadastral_codes_inferred": None,
                "spatial_inference_basis": "unavailable",
                "address_point_count": None,
                "building_object_count": None,
                "address_point_count_basis": "unavailable",
                "building_object_count_basis": "unavailable",
                "vfr_building_count": len(missing_part_vfr),
                "vfr_residential_building_count": sum(
                    item.get("residential_type") is not None
                    for item in missing_part_vfr
                ),
                "vfr_count_basis": "official_vfr_part_missing",
                "representative_point_x": None,
                "representative_point_y": None,
                "source_id": f"vfr_{code}",
                "reference_date": vfr_reference_date,
                "vfr_reference_date": vfr_reference_date if vfr_available else None,
                "source_reference_dates": settlement_temporal["text"],
                "temporal_compatibility": settlement_temporal["status"],
                "status": STATUS_LIMITED,
            }
        )
    return rows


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


def _check_row(
    code,
    *,
    layer_or_source,
    feature_class=None,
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
        "municipality_code": code,
        "layer_or_source": layer_or_source,
        "feature_class": feature_class,
        "check": check,
        "status": CHECK_STATUS_MAP.get(status, status),
        "observed_value": _plain(observed_value),
        "expected_or_threshold": expected_or_threshold,
        "unit": unit,
        "affected_count": affected_count,
        "detail": detail,
        "source_id": source_id or layer_or_source,
        "reference_date": reference_date,
    }


def _issue_layer_status(issues, layer, checks):
    selected = [
        issue
        for issue in issues
        if issue.get("layer") == layer and issue.get("check") in set(checks)
    ]
    counts = sum(int(issue.get("affected_count") or 0) for issue in selected)
    if any(issue.get("status") == STATUS_REJECTED for issue in selected):
        status = STATUS_REJECTED
    elif any(issue.get("status") == STATUS_LIMITED for issue in selected):
        status = STATUS_LIMITED
    else:
        status = STATUS_VALIDATED
    return status, counts


def _build_validation_checks(ctx):
    code = ctx["code"]
    issues = ctx["issues"]
    reference_map = {
        "ruian": ctx.get("ruian_reference_date"),
        "vfr_buildings": ctx.get("vfr_reference_date"),
        "uhdp": ctx.get("uhdp_date"),
    }
    rows = []
    for issue in issues:
        layer = issue.get("layer") or issue.get("source_id") or "municipality"
        reference_date = issue.get("reference_date")
        if reference_date is None:
            if layer.startswith("ruian") or layer in {"OBEC_P", "KATUZE_P", "ZSJ_P", "CO_B", "ADRM_B", "SO_B"}:
                reference_date = reference_map["ruian"]
            elif layer.startswith("vfr"):
                reference_date = reference_map["vfr_buildings"]
            elif layer.startswith("uhdp"):
                reference_date = reference_map["uhdp"]
        rows.append(
            _check_row(
                code,
                layer_or_source=layer,
                feature_class=issue.get("feature_class"),
                check=issue.get("check"),
                status=issue.get("status", STATUS_LIMITED),
                observed_value=issue.get("observed_value"),
                expected_or_threshold=issue.get("expected_or_threshold"),
                unit=issue.get("unit"),
                affected_count=issue.get("affected_count"),
                detail=issue.get("detail"),
                source_id=issue.get("source_id") or layer,
                reference_date=reference_date,
            )
        )
    ruian_loaded = ctx.get("ruian_loaded", False)
    if ruian_loaded:
        for layer in ("OBEC_P", "KATUZE_P", "ZSJ_P", "CO_B", "ADRM_B", "SO_B"):
            geometry_status, geometry_count = _issue_layer_status(
                issues,
                layer,
                {
                    "geometry_repaired",
                    "geometry_excluded",
                    "geometry_type_excluded",
                },
            )
            uniqueness_status, uniqueness_count = _issue_layer_status(
                issues, layer, {"duplicate_key_quarantined", "missing_key_excluded"}
            )
            rows.append(
                _check_row(
                    code,
                    layer_or_source=layer,
                    feature_class="ruian_layer",
                    check="crs_epsg_5514",
                    status=STATUS_VALIDATED,
                    observed_value=5514,
                    expected_or_threshold="EPSG:5514",
                    unit="EPSG",
                    detail="Layer CRS verified as EPSG:5514 by spatial_layers.ruian_layers",
                    source_id=f"ruian_{code}",
                    reference_date=reference_map["ruian"],
                )
            )
            rows.append(
                _check_row(
                    code,
                    layer_or_source=layer,
                    feature_class="ruian_layer",
                    check="geometry_validity_nonempty",
                    status=geometry_status,
                    affected_count=geometry_count,
                    detail="Valid non-empty geometries checked after documented repair/exclusion",
                    source_id=f"ruian_{code}",
                    reference_date=reference_map["ruian"],
                )
            )
            rows.append(
                _check_row(
                    code,
                    layer_or_source=layer,
                    feature_class="ruian_layer",
                    check="unique_identifiers",
                    status=uniqueness_status,
                    affected_count=uniqueness_count,
                    detail="Unique identifier check; SO_B permits distinct KNRUIAN_ID components",
                    source_id=f"ruian_{code}",
                    reference_date=reference_map["ruian"],
                )
            )
    cadastral_codes = ctx.get("cadastral_codes", [])
    audit_map = ctx.get("audit_map", {})
    parcel_rows_by_code = {
        item["cadastral_code"]: item
        for item in ctx.get("parcel_rows", [])
        if item.get("geography_level") == "cadastral_district"
    }
    for district_code in cadastral_codes:
        audit = audit_map.get(district_code, {})
        layers = [
            f"cadastre_{district_code}",
            f"cadastre_{district_code}_attributes",
        ]
        source_available = audit.get("status") == "available"
        for layer in layers:
            rows.append(
                _check_row(
                    code,
                    layer_or_source=layer,
                    feature_class="cadastral_layer",
                    check="crs_epsg_5514",
                    status=STATUS_VALIDATED if source_available else STATUS_UNAVAILABLE,
                    observed_value=5514 if source_available else None,
                    expected_or_threshold="EPSG:5514",
                    unit="EPSG",
                    detail=(
                        "Layer CRS verified as EPSG:5514 by spatial_layers validation"
                        if source_available
                        else "Cadastral source unavailable or rejected"
                    ),
                    source_id=f"cadastre_{district_code}",
                    reference_date=(ctx.get("metadata_by_district", {}).get(district_code) or {}).get("updated_date"),
                )
            )
            geometry_status, geometry_count = _issue_layer_status(
                issues, layer, {"geometry_repaired", "geometry_excluded", "geometry_type_excluded"}
            )
            rows.append(
                _check_row(
                    code,
                    layer_or_source=layer,
                    feature_class="cadastral_layer",
                    check="geometry_validity_nonempty",
                    status=STATUS_UNAVAILABLE
                    if not source_available
                    else geometry_status,
                    affected_count=geometry_count if source_available else None,
                    detail="Valid non-empty geometries checked after documented repair/exclusion",
                    source_id=f"cadastre_{district_code}",
                    reference_date=(ctx.get("metadata_by_district", {}).get(district_code) or {}).get("updated_date"),
                )
            )
            uniqueness_status, uniqueness_count = _issue_layer_status(
                issues, layer, {"duplicate_key_quarantined", "missing_key_excluded"}
            )
            rows.append(
                _check_row(
                    code,
                    layer_or_source=layer,
                    feature_class="cadastral_layer",
                    check="unique_identifiers",
                    status=STATUS_UNAVAILABLE
                    if not source_available and layer.endswith(f"cadastre_{district_code}")
                    else uniqueness_status,
                    affected_count=uniqueness_count,
                    detail="Unique ID_2 identifier check; duplicate IDs quarantined",
                    source_id=f"cadastre_{district_code}",
                    reference_date=(ctx.get("metadata_by_district", {}).get(district_code) or {}).get("updated_date"),
                )
            )
        raw_geometry = audit.get("raw_geometry_record_count")
        accepted_geometry = audit.get("accepted_geometry_record_count")
        raw_attribute = audit.get("raw_attribute_record_count")
        accepted_attribute = audit.get("accepted_attribute_record_count")
        excluded_records = (
            max(0, int(raw_geometry or 0) - int(accepted_geometry or 0))
            + max(0, int(raw_attribute or 0) - int(accepted_attribute or 0))
            if raw_geometry is not None
            or accepted_geometry is not None
            or raw_attribute is not None
            or accepted_attribute is not None
            else None
        )
        inventory_available = bool(
            source_available
            or raw_geometry is not None
            or raw_attribute is not None
            or accepted_geometry is not None
            or accepted_attribute is not None
        )
        inventory_complete = bool(audit.get("parcel_inventory_complete"))
        rows.append(
            _check_row(
                code,
                layer_or_source=f"cadastre_{district_code}_inventory",
                feature_class="parcel",
                check="parcel_inventory_completeness",
                status=STATUS_UNAVAILABLE
                if not inventory_available
                else STATUS_VALIDATED
                if inventory_complete
                else STATUS_LIMITED,
                observed_value=excluded_records if inventory_available else None,
                expected_or_threshold="0 raw-minus-accepted geometry or attribute records for complete inventory",
                unit="records",
                affected_count=excluded_records if inventory_available else None,
                detail=(
                    f"raw_geometry={raw_geometry}; accepted_geometry={accepted_geometry}; "
                    f"raw_attributes={raw_attribute}; accepted_attributes={accepted_attribute}; "
                    f"inventory_status={audit.get('inventory_status', 'unavailable')}; "
                    "quarantined/excluded records make denominators partial and withhold shares, "
                    "observed-absent zeros and verified ÚHDP matches"
                ),
                source_id=f"cadastre_{district_code}",
                reference_date=(ctx.get("metadata_by_district", {}).get(district_code) or {}).get("updated_date"),
            )
        )
        if source_available:
            observed = audit.get("overlapping_parcel_above_sliver_m2") or 0.0
            rows.append(
                _check_row(
                    code,
                    layer_or_source=layers[0],
                    feature_class="parcel",
                    check="parcel_overlap_above_sliver",
                    status=STATUS_VALIDATED if observed <= 0 else STATUS_LIMITED,
                    observed_value=observed,
                    expected_or_threshold=f"0 m2 above {SLIVER_M2} m2 sliver threshold",
                    unit="m2",
                    affected_count=audit.get("overlapping_pair_count_above_sliver") or 0,
                    detail="Pairwise parcel overlaps measured above documented sliver threshold",
                    source_id=f"cadastre_{district_code}",
                    reference_date=(ctx.get("metadata_by_district", {}).get(district_code) or {}).get("updated_date"),
                )
            )
            gap = audit.get("gap_to_ruian_district_m2")
            outside = audit.get("outside_ruian_district_m2")
            district_boundary_temporal = _temporal_summary(
                {
                    "cadastral": (
                        ctx.get("metadata_by_district", {}).get(district_code) or {}
                    ).get("updated_date"),
                    "ruian": ctx.get("ruian_reference_date"),
                }
            )
            if district_boundary_temporal["status"] == "unknown_reference_date":
                boundary_status = STATUS_UNAVAILABLE
                coverage_value = None
            else:
                within = (gap or 0.0) <= BOUNDARY_TOLERANCE_M2 and (
                    outside or 0.0
                ) <= BOUNDARY_TOLERANCE_M2
                if district_boundary_temporal["status"] == (
                    "mixed_reference_dates_conditional_cross_vintage"
                ):
                    boundary_status = STATUS_LIMITED
                else:
                    boundary_status = STATUS_VALIDATED if within else STATUS_LIMITED
                coverage_value = audit.get("coverage_of_ruian_district_pct")
            rows.append(
                _check_row(
                    code,
                    layer_or_source=layers[0],
                    feature_class="parcel",
                    check="parcel_boundary_coverage",
                    status=boundary_status,
                    observed_value=coverage_value
                    if district_boundary_temporal["status"] != "unknown_reference_date"
                    else None,
                    expected_or_threshold=f"100 % within {BOUNDARY_TOLERANCE_M2} m2 gap/outside tolerance",
                    unit="percent",
                    affected_count=1
                    if boundary_status != STATUS_VALIDATED
                    else 0,
                    detail=(
                        f"gap_to_ruian_district_m2={gap}; outside_ruian_district_m2={outside}; "
                        f"temporal={district_boundary_temporal['status']}; "
                        f"dates={district_boundary_temporal['text']}"
                    ),
                    source_id=f"cadastre_{district_code}",
                    reference_date=district_boundary_temporal["text"],
                )
            )
            parcel_row = parcel_rows_by_code.get(district_code, {})
            if (
                parcel_row.get("declared_area_m2") is not None
                and parcel_row.get("geometry_area_m2") is not None
            ):
                delta = parcel_row["declared_area_m2"] - parcel_row["geometry_area_m2"]
                tolerance = max(1.0, 0.01 * abs(parcel_row["geometry_area_m2"]))
                rows.append(
                    _check_row(
                        code,
                        layer_or_source=layers[0],
                        feature_class="parcel",
                        check="declared_vs_geometry_area_reconciliation",
                        status=STATUS_VALIDATED if abs(delta) <= tolerance else STATUS_LIMITED,
                        observed_value=delta,
                        expected_or_threshold=f"abs(delta) <= max(1 m2, 1% geometry area) = {tolerance}",
                        unit="m2",
                        affected_count=0 if abs(delta) <= tolerance else 1,
                        detail="Declared PAR_VYMERA sum minus geometric area; differences preserved, not forced to zero",
                        source_id=f"cadastre_{district_code}",
                        reference_date=(ctx.get("metadata_by_district", {}).get(district_code) or {}).get("updated_date"),
                    )
                )
    if ruian_loaded:
        boundary = ctx["boundary"]
        cadastral = ctx["cadastral"]
        settlements = ctx["settlements"]
        cadastral_union = cadastral.geometry.union_all()
        cadastral_diff = float(boundary.symmetric_difference(cadastral_union).area)
        rows.append(
            _check_row(
                code,
                layer_or_source="KATUZE_P",
                feature_class="boundary",
                check="cadastral_boundary_coverage",
                status=STATUS_VALIDATED
                if cadastral_diff <= BOUNDARY_TOLERANCE_M2
                else STATUS_LIMITED,
                observed_value=cadastral_diff,
                expected_or_threshold=f"<= {BOUNDARY_TOLERANCE_M2} m2 symmetric difference",
                unit="m2",
                affected_count=0 if cadastral_diff <= BOUNDARY_TOLERANCE_M2 else 1,
                detail="Cadastral district union symmetric difference against municipal boundary",
                source_id=f"ruian_{code}",
                reference_date=reference_map["ruian"],
            )
        )
        zsj_union = settlements.geometry.union_all()
        zsj_diff = float(boundary.symmetric_difference(zsj_union).area)
        rows.append(
            _check_row(
                code,
                layer_or_source="ZSJ_P",
                feature_class="boundary",
                check="zsj_boundary_coverage",
                status=STATUS_VALIDATED
                if zsj_diff <= BOUNDARY_TOLERANCE_M2
                else STATUS_LIMITED,
                observed_value=zsj_diff,
                expected_or_threshold=f"<= {BOUNDARY_TOLERANCE_M2} m2 symmetric difference",
                unit="m2",
                affected_count=0 if zsj_diff <= BOUNDARY_TOLERANCE_M2 else 1,
                detail="Basic settlement unit union symmetric difference against municipal boundary",
                source_id=f"ruian_{code}",
                reference_date=reference_map["ruian"],
            )
        )
        outside = ctx.get("outside_points", {})
        for layer in ("CO_B", "ADRM_B", "SO_B"):
            count = outside.get(layer, 0)
            rows.append(
                _check_row(
                    code,
                    layer_or_source=layer,
                    feature_class="point",
                    check="point_boundary_containment",
                    status=STATUS_VALIDATED if count == 0 else STATUS_LIMITED,
                    observed_value=count,
                    expected_or_threshold="0 points outside boundary",
                    unit="records",
                    affected_count=count,
                    detail="RÚIAN points checked against validated municipal boundary",
                    source_id=f"ruian_{code}",
                    reference_date=reference_map["ruian"],
                )
            )
        vfr_outside = (ctx.get("vfr_prepared") or {}).get("point_outside", 0) if ctx else 0
        rows.append(
            _check_row(
                code,
                layer_or_source="vfr_buildings",
                feature_class="point",
                check="point_boundary_containment",
                status=STATUS_UNAVAILABLE
                if not ctx.get("vfr_available")
                else STATUS_VALIDATED
                if vfr_outside == 0
                else STATUS_LIMITED,
                observed_value=vfr_outside if ctx.get("vfr_available") else None,
                expected_or_threshold="0 points outside boundary",
                unit="records",
                affected_count=vfr_outside if ctx.get("vfr_available") else None,
                detail="VFR building definition points checked against validated municipal boundary",
                source_id=ctx.get("vfr_source_id"),
                reference_date=ctx.get("vfr_reference_date"),
            )
        )
    prepared = ctx.get("vfr_prepared")
    if ctx.get("vfr_available") and prepared is not None:
        rows.append(
            _check_row(
                code,
                layer_or_source="vfr_buildings",
                feature_class="building",
                check="crs_epsg_5514",
                status=STATUS_VALIDATED,
                observed_value=5514,
                expected_or_threshold="EPSG:5514",
                unit="EPSG",
                detail="VFR GML srsName verified as urn:ogc:def:crs:EPSG::5514 by housing_quality.vfr_geometry",
                source_id=ctx.get("vfr_source_id"),
                reference_date=reference_map["vfr_buildings"],
            )
        )
        status, count = _issue_layer_status(
            issues,
            "vfr_buildings",
            {
                "duplicate_building_id_quarantined",
                "missing_building_id_excluded",
            },
        )
        rows.append(
            _check_row(
                code,
                layer_or_source="vfr_buildings",
                feature_class="building",
                check="unique_identifiers",
                status=status,
                affected_count=count,
                detail="VFR Kod uniqueness enforced; duplicate IDs quarantined",
                source_id=ctx.get("vfr_source_id"),
                reference_date=reference_map["vfr_buildings"],
            )
        )
        multipart = sum(
            item["footprint"].geom_type == "MultiPolygon"
            for item in prepared["accepted"]
            if item.get("footprint") is not None
        )
        rows.append(
            _check_row(
                code,
                layer_or_source="vfr_buildings",
                feature_class="building",
                check="multipart_building_not_double_counted",
                status=STATUS_VALIDATED,
                observed_value=multipart,
                expected_or_threshold="one feature per building Kod",
                unit="multipart buildings",
                detail="Multipart footprints retain one building feature and are not counted as multiple buildings",
                source_id=ctx.get("vfr_source_id"),
                reference_date=reference_map["vfr_buildings"],
            )
        )
        statuses = prepared["statuses"]
        excluded = sum(
            statuses.get(name, 0)
            for name in (
                "curved_footprint_excluded",
                "invalid_footprint_excluded",
                "unsupported_footprint_excluded",
                "outside_boundary_excluded",
            )
        )
        missing = statuses.get("footprint_missing", 0)
        repaired = statuses.get("repaired_footprint", 0)
        footprint_outside = prepared.get("footprint_outside", 0)
        status = (
            STATUS_LIMITED
            if excluded or missing or repaired or footprint_outside
            else STATUS_VALIDATED
        )
        rows.append(
            _check_row(
                code,
                layer_or_source="vfr_buildings",
                feature_class="building",
                check="building_footprint_geometry_coverage",
                status=status,
                observed_value=statuses.get("verified_polygon", 0)
                + statuses.get("repaired_footprint", 0),
                expected_or_threshold=f"{len(prepared['accepted'])} accepted buildings",
                unit="buildings",
                affected_count=excluded + missing + repaired + footprint_outside,
                detail=(
                    f"verified={statuses.get('verified_polygon', 0)}; "
                    f"repaired={repaired}; missing={missing}; excluded={excluded}; "
                    f"boundary_clipped={prepared.get('footprint_clipped', 0)}; "
                    f"outside_area_m2={prepared.get('footprint_outside_area_m2', 0.0)}"
                ),
                source_id=ctx.get("vfr_source_id"),
                reference_date=reference_map["vfr_buildings"],
            )
        )
        density_rows = ctx.get("density_rows", [])
        coverage_row = next(
            (
                item
                for item in density_rows
                if item.get("geographic_group") == "municipality"
                and item.get("composition") == "all_residential"
                and item.get("metric") == "mapped_residential_footprint_coverage_pct"
            ),
            None,
        )
        coverage_value = coverage_row.get("value") if coverage_row else None
        coverage_status = coverage_row.get("status") if coverage_row else STATUS_UNAVAILABLE
        if coverage_value is not None and (
            not np.isfinite(coverage_value)
            or coverage_value < -1e-9
            or coverage_value > 100.0 + 1e-9
        ):
            coverage_status = STATUS_REJECTED
        rows.append(
            _check_row(
                code,
                layer_or_source="vfr_buildings",
                feature_class="footprint",
                check="dissolved_clipped_footprint_coverage",
                status=coverage_status,
                observed_value=coverage_value,
                expected_or_threshold="0..100 percent of municipal boundary area using dissolved clipped footprints",
                unit="percent",
                affected_count=0 if coverage_status == STATUS_VALIDATED else 1,
                detail=(
                    f"temporal={coverage_row.get('temporal_compatibility') if coverage_row else 'unavailable'}; "
                    f"dates={coverage_row.get('source_reference_dates') if coverage_row else ''}; "
                    f"raw object sums and overlaps are diagnostics, not covered land"
                ),
                source_id=ctx.get("vfr_source_id"),
                reference_date=coverage_row.get("source_reference_dates")
                if coverage_row
                else reference_map["vfr_buildings"],
            )
        )
        for attribute, field_name in (
            ("completion_year", "completion_year"),
            ("dwelling_count", "dwelling_count"),
            ("floor_count", "floor_count"),
            ("registered_footprint_area_m2", "footprint_area_m2"),
        ):
            missing_count = sum(
                item.get(field_name) is None for item in prepared["accepted"]
            )
            rows.append(
                _check_row(
                    code,
                    layer_or_source="vfr_buildings",
                    feature_class=attribute,
                    check="building_attribute_missingness",
                    status=STATUS_VALIDATED if missing_count == 0 else STATUS_LIMITED,
                    observed_value=missing_count,
                    expected_or_threshold="0 missing attributes",
                    unit="buildings",
                    affected_count=missing_count,
                    detail="Missing attribute remains missing; never substituted with zero",
                    source_id=ctx.get("vfr_source_id"),
                    reference_date=reference_map["vfr_buildings"],
                )
            )
        statuses = prepared["statuses"]
        if any(
            statuses.get(name)
            for name in (
                "footprint_missing",
                "curved_footprint_excluded",
                "invalid_footprint_excluded",
                "unsupported_footprint_excluded",
                "outside_boundary_excluded",
                "repaired_footprint",
            )
        ):
            rows.append(
                _check_row(
                    code,
                    layer_or_source="vfr_buildings",
                    feature_class="geometry",
                    check="building_geometry_status_summary",
                    status=STATUS_LIMITED,
                    observed_value=sum(
                        statuses.get(name, 0)
                        for name in (
                            "footprint_missing",
                            "curved_footprint_excluded",
                            "invalid_footprint_excluded",
                            "unsupported_footprint_excluded",
                            "outside_boundary_excluded",
                            "repaired_footprint",
                        )
                    ),
                    expected_or_threshold="0 non-verified footprints",
                    unit="buildings",
                    affected_count=sum(
                        statuses.get(name, 0)
                        for name in (
                            "footprint_missing",
                            "curved_footprint_excluded",
                            "invalid_footprint_excluded",
                            "unsupported_footprint_excluded",
                            "outside_boundary_excluded",
                            "repaired_footprint",
                        )
                    ),
                    detail="; ".join(
                        f"{key}={value}"
                        for key, value in sorted(statuses.items())
                        if key != "verified_polygon"
                    ),
                    source_id=ctx.get("vfr_source_id"),
                    reference_date=reference_map["vfr_buildings"],
                )
            )
        match = ctx.get("vfr_ruian_match")
        if match is not None:
            vfr_ruian_temporal = _temporal_summary(
                {
                    "vfr": reference_map["vfr_buildings"],
                    "ruian": ctx.get("ruian_reference_date"),
                }
            )
            if vfr_ruian_temporal["status"] == "unknown_reference_date":
                match_status = STATUS_UNAVAILABLE
            elif vfr_ruian_temporal["status"] == (
                "mixed_reference_dates_conditional_cross_vintage"
            ):
                match_status = STATUS_LIMITED
            elif match["unmatched_vfr"] == 0 and match["unmatched_ruian"] == 0:
                match_status = STATUS_VALIDATED
            else:
                match_status = STATUS_LIMITED
            rows.append(
                _check_row(
                    code,
                    layer_or_source="vfr_buildings",
                    feature_class="cross_layer",
                    check="vfr_ruian_identifier_match",
                    status=match_status,
                    observed_value=match["matched"],
                    expected_or_threshold=f"VFR={match['vfr_total']}; RÚIAN={match['ruian_total']}",
                    unit="buildings",
                    affected_count=match["unmatched_vfr"] + match["unmatched_ruian"],
                    detail=(
                        f"VFR-only={match['unmatched_vfr']}; RÚIAN-only={match['unmatched_ruian']}; "
                        f"temporal={vfr_ruian_temporal['status']}; dates={vfr_ruian_temporal['text']}; "
                        "register snapshots can differ in time and scope"
                    ),
                    source_id=ctx.get("vfr_source_id"),
                    reference_date=vfr_ruian_temporal["text"],
                )
            )
    else:
        rows.append(
            _check_row(
                code,
                layer_or_source="vfr_buildings",
                feature_class="building",
                check="vfr_source_available",
                status=STATUS_UNAVAILABLE,
                detail=f"VFR building register unavailable: {ctx.get('vfr_failure_class')}",
                source_id=ctx.get("vfr_source_id") or "vfr_buildings",
                reference_date=reference_map["vfr_buildings"],
            )
        )
    # Land category denominators and UHDP comparison summary.
    land_rows = ctx.get("land_rows", [])
    municipality_land = [
        row
        for row in land_rows
        if row.get("geography_level") == "municipality"
        and row.get("status") != STATUS_UNAVAILABLE
    ]
    if not municipality_land and ctx.get("cadastral_codes"):
        rows.append(
            _check_row(
                code,
                layer_or_source="PARCELY_KN_DEF",
                feature_class="land_category",
                check="land_category_denominator_sum",
                status=STATUS_UNAVAILABLE,
                detail="No cadastral land-category source available",
                source_id="cadastral_union",
                reference_date="",
            )
        )
    if municipality_land:
        registered_shares = [
            row.get("share_registered_area_pct")
            for row in municipality_land
            if row.get("share_registered_area_pct") is not None
        ]
        sum_shares = sum(registered_shares) if registered_shares else None
        denominator_statuses = {
            row.get("registered_denominator_status") for row in municipality_land
        }
        if not registered_shares or denominator_statuses != {"complete"}:
            share_status = (
                STATUS_UNAVAILABLE
                if not registered_shares and denominator_statuses <= {"unavailable"}
                else STATUS_LIMITED
            )
            ok = False
        else:
            ok = abs(sum_shares - 100.0) <= 1e-6
            share_status = STATUS_VALIDATED if ok else STATUS_REJECTED
        rows.append(
            _check_row(
                code,
                layer_or_source="PARCELY_KN_DEF",
                feature_class="land_category",
                check="land_category_denominator_sum",
                status=share_status,
                observed_value=sum_shares,
                expected_or_threshold="100 percent of complete registered-area denominator",
                unit="percent",
                affected_count=0 if share_status == STATUS_VALIDATED else 1,
                detail=(
                    f"registered_denominator_statuses={sorted(str(item) for item in denominator_statuses)}; "
                    "shares are withheld when denominators are partial or missing"
                ),
                source_id="cadastral_union",
                reference_date="",
            )
        )
        denominator = next(
            (
                row.get("denominator_registered_area_m2")
                for row in municipality_land
                if row.get("denominator_registered_area_m2") is not None
            ),
            None,
        )
        measured = sum(
            row.get("registered_area_m2") or 0.0 for row in municipality_land
        )
        complete_areas = all(
            row.get("registered_denominator_status") == "complete"
            for row in municipality_land
        )
        if denominator is None:
            reconciliation_status = STATUS_UNAVAILABLE
            delta = None
            ok = False
        else:
            delta = denominator - measured
            ok = abs(delta) <= 0.01
            reconciliation_status = (
                STATUS_VALIDATED if ok and complete_areas else STATUS_LIMITED
            )
        rows.append(
            _check_row(
                code,
                layer_or_source="PARCELY_KN_DEF",
                feature_class="land_category",
                check="land_category_area_denominator_reconciliation",
                status=reconciliation_status,
                observed_value=delta,
                expected_or_threshold="0 m2 denominator minus sum of observed category areas; complete denominator for validated status",
                unit="m2",
                affected_count=0 if reconciliation_status == STATUS_VALIDATED else 1,
                detail="Observed-area subtotals are separated from complete area denominators and missing-area counts",
                source_id="cadastral_union",
                reference_date="",
            )
        )
        coverage_values = [
            row.get("registered_area_coverage_pct") for row in municipality_land
        ]
        required_values = [
            row.get("required_cadastral_district_count") for row in municipality_land
        ]
        coverage_ok = all(
            value is not None and -1e-9 <= value <= 100.0 + 1e-9
            for value in coverage_values
        ) and all(
            (row.get("registered_area_observed_district_count") or 0)
            <= (row.get("required_cadastral_district_count") or 0)
            for row in municipality_land
        )
        all_complete_coverage = all(
            row.get("registered_area_coverage_pct") is not None
            and abs(row["registered_area_coverage_pct"] - 100.0) <= 1e-6
            for row in municipality_land
        ) and all(
            row.get("geometry_area_coverage_pct") is not None
            and abs(row["geometry_area_coverage_pct"] - 100.0) <= 1e-6
            for row in municipality_land
        )
        rows.append(
            _check_row(
                code,
                layer_or_source="PARCELY_KN_DEF",
                feature_class="land_category",
                check="land_category_district_coverage",
                status=STATUS_VALIDATED
                if coverage_ok and all_complete_coverage
                else STATUS_LIMITED
                if coverage_ok
                else STATUS_REJECTED,
                observed_value=max(
                    (value for value in coverage_values if value is not None),
                    default=None,
                ),
                expected_or_threshold="0..100 percent coverage across all required cadastral districts",
                unit="percent",
                affected_count=0
                if coverage_ok and all_complete_coverage
                else 1,
                detail=(
                    f"required_districts={max((value for value in required_values if value is not None), default=None)}; "
                    "partial subtotals are limited and never full-municipality shares"
                ),
                source_id="cadastral_union",
                reference_date="",
            )
        )
    comparison_statuses = Counter(
        row.get("comparison_status")
        for row in land_rows
        if row.get("geography_level") == "cadastral_district"
    )
    if not ctx.get("uhdp_available"):
        rows.append(
            _check_row(
                code,
                layer_or_source="uhdp",
                feature_class="land_category",
                check="uhdp_same_date_reconciliation",
                status=STATUS_UNAVAILABLE,
                detail="Official ÚHDP aggregate unavailable",
                source_id="uhdp",
                reference_date=ctx.get("uhdp_date"),
            )
        )
    else:
        matched = comparison_statuses.get("matched", 0)
        discrepancy = comparison_statuses.get("discrepancy", 0)
        comparable = matched + discrepancy
        only_matched_or_discrepancy = bool(comparison_statuses) and set(
            comparison_statuses
        ) <= {"matched", "discrepancy"}
        if discrepancy > 0:
            uhdp_check_status = STATUS_LIMITED
        elif matched > 0 and only_matched_or_discrepancy:
            uhdp_check_status = STATUS_VALIDATED
        else:
            uhdp_check_status = STATUS_LIMITED
        rows.append(
            _check_row(
                code,
                layer_or_source="uhdp",
                feature_class="land_category",
                check="uhdp_same_date_reconciliation",
                status=uhdp_check_status,
                observed_value=comparable,
                expected_or_threshold="only same cadastral reference date and complete compatible category domain are comparable",
                unit="category rows",
                affected_count=discrepancy,
                detail="; ".join(
                    f"{key}={value}"
                    for key, value in sorted(comparison_statuses.items())
                    if key
                ),
                source_id="uhdp",
                reference_date=ctx.get("uhdp_date"),
            )
        )
    # Source dates and presentation checks.
    source_date_map = ctx.get("source_reference_dates", {})
    source_dates = sorted(
        {
            str(value)
            for value in source_date_map.values()
            if value
        }
    )
    unknown_date_keys = sorted(
        key for key, value in source_date_map.items() if not value
    )
    snapshot_status = (
        STATUS_LIMITED
        if len(source_dates) > 1 or unknown_date_keys
        else STATUS_VALIDATED
    )
    rows.append(
        _check_row(
            code,
            layer_or_source="multi_source",
            feature_class="snapshot",
            check="snapshot_vintage_compatibility",
            status=snapshot_status,
            observed_value=len(source_dates),
            expected_or_threshold="known identical reference dates for exact same-date claims; mixed/unknown dates must stay conditional or unavailable",
            unit="distinct dates",
            affected_count=max(0, len(source_dates) - 1) + len(unknown_date_keys),
            detail=(
                "dates="
                + (",".join(source_dates) if source_dates else "unavailable")
                + "; unknown="
                + (",".join(unknown_date_keys) if unknown_date_keys else "none")
            ),
            source_id="multi_source",
            reference_date="",
        )
    )
    rows.append(
        _check_row(
            code,
            layer_or_source="geospatial_output",
            feature_class="geojson",
            check="geojson_output_crs",
            status=STATUS_VALIDATED,
            observed_value=4326,
            expected_or_threshold="EPSG:4326 longitude/latitude",
            unit="EPSG",
            detail="Analytical layers are EPSG:5514; web GeoJSON layers are exported in EPSG:4326 longitude/latitude",
            source_id="geospatial_output",
            reference_date="",
        )
    )
    coordinate_check = ctx.get(
        "coordinate_checks",
        {"finite": True, "plausible": True, "max_abs": None, "errors": []},
    )
    coordinate_ok = bool(
        coordinate_check.get("finite") and coordinate_check.get("plausible", True)
    )
    rows.append(
        _check_row(
            code,
            layer_or_source="multi_layer",
            feature_class="geometry",
            check="coordinate_plausibility",
            status=STATUS_VALIDATED if coordinate_ok else STATUS_REJECTED,
            observed_value=coordinate_check.get("max_abs"),
            expected_or_threshold="finite EPSG:5514 coordinates within plausible Czech projected bounds and transformed EPSG:4326 Czech geographic bounds",
            unit="absolute coordinate",
            affected_count=0 if coordinate_ok else 1,
            detail="; ".join(coordinate_check.get("errors") or [])
            or "Boundary, parcel, settlement and building coordinate extents checked before consumption/export",
            source_id="multi_layer",
            reference_date="",
        )
    )
    rows.sort(
        key=lambda row: (
            str(row.get("layer_or_source") or ""),
            str(row.get("check") or ""),
            str(row.get("feature_class") or ""),
            str(row.get("source_id") or ""),
            str(row.get("detail") or ""),
        )
    )
    for index, row in enumerate(rows, start=1):
        row["check_id"] = f"SPV-{index:04d}"
    return rows


GEOSPATIAL_PROPERTIES = {
    "municipality_boundary": [
        "municipality_code",
        "municipality_name",
        "district",
        "orp_name",
        "area_m2",
        "area_ha",
        "component_count",
        "source_id",
        "reference_date",
        "status",
    ],
    "cadastral_districts": [
        "municipality_code",
        "cadastral_code",
        "cadastral_name",
        "area_m2",
        "area_ha",
        "geometry_parcel_count",
        "attribute_parcel_count",
        "declared_area_m2",
        "geometry_area_m2",
        "geometry_area_raw_sum_m2",
        "geometry_area_dissolved_m2",
        "coverage_of_ruian_district_pct",
        "source_reference_date",
        "ruian_reference_date",
        "source_reference_dates",
        "temporal_compatibility",
        "records_raw",
        "removed_cross_district_duplicates",
        "source_id",
        "status",
    ],
    "settlement_units": [
        "municipality_code",
        "zsj_code",
        "zsj_name",
        "cadastral_code",
        "cadastral_name",
        "area_m2",
        "area_ha",
        "related_municipality_part_codes_inferred",
        "spatial_inference_basis",
        "source_reference_dates",
        "temporal_compatibility",
        "source_id",
        "reference_date",
        "status",
    ],
    "parcels": [
        "municipality_code",
        "cadastral_code",
        "parcel_id",
        "land_category_code",
        "category_status",
        "declared_area_m2",
        "geometry_area_m2",
        "source_id",
        "reference_date",
        "source_reference_dates",
        "temporal_compatibility",
        "status",
    ],
    "building_points": [
        "municipality_code",
        "building_id",
        "building_part_code",
        "residential_type",
        "building_use",
        "completion_year",
        "dwelling_count",
        "floor_count",
        "registered_footprint_area_m2",
        "point_inside_boundary",
        "geometry_status",
        "source_id",
        "reference_date",
        "source_reference_dates",
        "temporal_compatibility",
        "status",
    ],
    "building_footprints": [
        "municipality_code",
        "building_id",
        "building_part_code",
        "residential_type",
        "building_use",
        "completion_year",
        "dwelling_count",
        "floor_count",
        "registered_footprint_area_m2",
        "mapped_footprint_area_m2",
        "raw_footprint_area_m2",
        "outside_footprint_area_m2",
        "boundary_clipped",
        "geometry_status",
        "source_id",
        "reference_date",
        "source_reference_dates",
        "temporal_compatibility",
        "status",
    ],
}


def _build_sources_outputs(
    code,
    all_specs,
    records,
    failures,
    status_overrides,
    extras,
):
    entries = {}
    for name, spec in sorted(all_specs.items()):
        record = records.get(name)
        failure = failures.get(name)
        override = (status_overrides or {}).get(name)
        if record is not None:
            entry = _source_record(name, spec, record)
            entry.update((extras or {}).get(name, {}))
            if override is not None:
                entry["status"] = "rejected"
                entry["failure_class"] = override.get("reason_class", "source_invalid")
                entry["coverage_note"] = "source_bytes_verified_but_content_rejected"
            else:
                entry["status"] = "available"
                entry["failure_class"] = None
                entry["coverage_note"] = "sha256_verified"
        else:
            reason = (failure or {}).get("reason_class", "source_unavailable")
            entry = _source_record(name, spec, None)
            entry["status"] = (
                "rejected"
                if reason in {"source_invalid", "source_validation_failed"}
                else "unavailable"
            )
            entry["failure_class"] = reason
            entry["coverage_note"] = "source_unavailable"
        entries[name] = entry
    source_state = {}
    for name, entry in sorted(entries.items()):
        if entry.get("sha256"):
            item = {"status": entry["status"], "sha256": entry["sha256"]}
            if entry.get("failure_class"):
                item["failure_class"] = entry["failure_class"]
        else:
            item = {"status": entry["status"], "failure_class": entry.get("failure_class")}
        source_state[name] = item
    coverage_rows = []
    for name, entry in sorted(entries.items()):
        coverage_rows.append(
            {
                "municipality_code": code,
                "source_id": name,
                "family": entry.get("family"),
                "status": entry.get("status"),
                "url": entry.get("url"),
                "metadata_url": entry.get("metadata_url"),
                "sha256": entry.get("sha256"),
                "dataset_reference_date": entry.get("dataset_reference_date"),
                "version": entry.get("version"),
                "crs": entry.get("crs"),
                "license": entry.get("license"),
                "license_url": entry.get("license_url"),
                "limitations": entry.get("limitations"),
                "failure_class": entry.get("failure_class"),
                "coverage_note": entry.get("coverage_note"),
            }
        )
    return entries, source_state, coverage_rows


def _empty_frame(properties):
    return gpd.GeoDataFrame(
        {column: pd.Series(dtype=object) for column in properties if column != "geometry"},
        geometry=gpd.GeoSeries([], crs=METRIC_CRS),
        crs=METRIC_CRS,
    )


def _build_geospatial_frames(
    code,
    municipality,
    boundary,
    cadastral,
    settlements,
    parcels,
    cadastral_rows,
    settlement_rows,
    prepared,
    vfr_available,
    vfr_source_id,
    vfr_reference_date,
    ruian_reference_date,
):
    cadastral_by_code = {
        item["cadastral_code"]: item
        for item in cadastral_rows
        if item.get("geography_level") == "cadastral_district"
    }
    zsj_by_code = {
        item["geography_code"]: item
        for item in settlement_rows
        if item.get("geography_level") == "zsj"
    }
    frames = {}
    boundary_row = gpd.GeoDataFrame(
        [
            {
                "municipality_code": code,
                "municipality_name": municipality.get("name"),
                "district": municipality.get("district"),
                "orp_name": municipality.get("orp_name"),
                "area_m2": float(boundary.area),
                "area_ha": float(boundary.area) / HECTARE,
                "component_count": _component_count(boundary),
                "source_id": f"ruian_{code}",
                "reference_date": ruian_reference_date,
                "status": STATUS_VALIDATED,
            }
        ],
        geometry=[boundary],
        crs=METRIC_CRS,
    )
    frames["municipality_boundary"] = boundary_row
    cadastral_frame = cadastral.copy().reset_index(drop=True)
    cadastral_frame["municipality_code"] = code
    cadastral_frame["cadastral_code"] = cadastral_frame["KOD"].astype(str)
    cadastral_frame["cadastral_name"] = cadastral_frame["NAZEV"]
    cadastral_frame["area_m2"] = cadastral_frame.geometry.area
    cadastral_frame["area_ha"] = cadastral_frame["area_m2"] / HECTARE
    for field in (
        "geometry_parcel_count",
        "attribute_parcel_count",
        "declared_area_m2",
        "geometry_area_m2",
        "coverage_of_ruian_district_pct",
        "source_reference_date",
        "ruian_reference_date",
        "source_reference_dates",
        "temporal_compatibility",
        "records_raw",
        "removed_cross_district_duplicates",
        "geometry_area_raw_sum_m2",
        "geometry_area_dissolved_m2",
        "source_id",
        "status",
    ):
        cadastral_frame[field] = cadastral_frame["cadastral_code"].map(
            lambda value, f=field: cadastral_by_code.get(value, {}).get(f)
        )
    frames["cadastral_districts"] = cadastral_frame[
        GEOSPATIAL_PROPERTIES["cadastral_districts"] + ["geometry"]
    ]
    settlement_frame = settlements.copy().reset_index(drop=True)
    settlement_frame["municipality_code"] = code
    settlement_frame["zsj_code"] = settlement_frame["KOD"].astype(str)
    settlement_frame["zsj_name"] = settlement_frame["NAZEV"]
    settlement_frame["cadastral_code"] = settlement_frame["KATUZE_KOD"].astype(str)
    settlement_frame["cadastral_name"] = settlement_frame["cadastral_code"].map(
        lambda value: cadastral_by_code.get(value, {}).get("cadastral_name")
    )
    settlement_frame["area_m2"] = settlement_frame.geometry.area
    settlement_frame["area_ha"] = settlement_frame["area_m2"] / HECTARE
    for field in (
        "related_municipality_part_codes_inferred",
        "spatial_inference_basis",
        "source_reference_dates",
        "temporal_compatibility",
        "source_id",
        "reference_date",
        "status",
    ):
        settlement_frame[field] = settlement_frame["zsj_code"].map(
            lambda value, f=field: zsj_by_code.get(value, {}).get(f)
        )
    frames["settlement_units"] = settlement_frame[
        GEOSPATIAL_PROPERTIES["settlement_units"] + ["geometry"]
    ]
    if parcels.empty:
        parcel_frame = _empty_frame(GEOSPATIAL_PROPERTIES["parcels"])
    else:
        parcel_frame = gpd.GeoDataFrame(
            {
                "municipality_code": code,
                "cadastral_code": parcels["cadastral_code"].astype(str),
                "parcel_id": parcels["ID_2"].astype(str),
                "land_category_code": parcels["category_code"],
                "category_status": parcels["category_status"],
                "declared_area_m2": parcels["declared_area_m2"],
                "geometry_area_m2": parcels["geometry_area_m2"],
                "source_id": "cadastre_" + parcels["cadastral_code"].astype(str),
                "reference_date": parcels["cadastral_code"].map(
                    lambda value: (
                        cadastral_by_code.get(str(value), {}).get("source_reference_date")
                    )
                ),
                "source_reference_dates": parcels["cadastral_code"].map(
                    lambda value: (
                        cadastral_by_code.get(str(value), {}).get("source_reference_dates")
                    )
                ),
                "temporal_compatibility": parcels["cadastral_code"].map(
                    lambda value: (
                        cadastral_by_code.get(str(value), {}).get("temporal_compatibility")
                    )
                ),
                "status": parcels["category_status"].map(
                    lambda value: STATUS_LIMITED
                    if value not in {"observed", "observed_absent"}
                    else STATUS_VALIDATED
                ),
                "geometry": parcels.geometry,
            },
            geometry="geometry",
            crs=METRIC_CRS,
        )
    frames["parcels"] = parcel_frame
    if vfr_available and prepared is not None:
        accepted = prepared["accepted"]
        point_rows = []
        footprint_rows = []
        vfr_temporal = prepared.get(
            "temporal", {"status": "not_applicable", "text": ""}
        )
        for item in accepted:
            temporal_compatible = vfr_temporal["status"] in {
                "same_reference_date",
                "not_applicable",
            }
            base = {
                "municipality_code": code,
                "building_id": item["id"],
                "building_part_code": item.get("part"),
                "residential_type": item.get("residential_type"),
                "building_use": item.get("ZpusobVyuzitiKod"),
                "completion_year": item.get("completion_year"),
                "dwelling_count": item.get("dwelling_count"),
                "floor_count": item.get("floor_count"),
                "registered_footprint_area_m2": item.get("footprint_area_m2"),
                "geometry_status": item.get("geometry_status"),
                "source_id": vfr_source_id,
                "reference_date": vfr_reference_date,
                "source_reference_dates": vfr_temporal["text"],
                "temporal_compatibility": vfr_temporal["status"],
            }
            if item.get("point") is not None:
                point_status = (
                    STATUS_LIMITED
                    if not temporal_compatible
                    or prepared.get("limited")
                    or item.get("geometry_status")
                    not in {"verified_polygon", "repaired_footprint"}
                    or item.get("point_inside_boundary") is False
                    else STATUS_VALIDATED
                )
                point_rows.append(
                    {
                        **base,
                        "point_inside_boundary": item.get("point_inside_boundary"),
                        "status": point_status,
                        "geometry": item["point"],
                    }
                )
            if item.get("footprint") is not None and not item.get("footprint_excluded"):
                footprint_status = (
                    STATUS_LIMITED
                    if not temporal_compatible
                    or prepared.get("limited")
                    or item.get("geometry_status")
                    not in {"verified_polygon", "repaired_footprint"}
                    or item.get("footprint_boundary_clipped")
                    else STATUS_VALIDATED
                )
                footprint_rows.append(
                    {
                        **base,
                        "mapped_footprint_area_m2": float(item["footprint"].area),
                        "raw_footprint_area_m2": float(
                            item["raw_footprint"].area
                            if item.get("raw_footprint") is not None
                            else item["footprint"].area
                        ),
                        "outside_footprint_area_m2": float(
                            item.get("footprint_outside_area_m2") or 0.0
                        ),
                        "boundary_clipped": bool(
                            item.get("footprint_boundary_clipped")
                        ),
                        "status": footprint_status,
                        "geometry": item["footprint"],
                    }
                )
        frames["building_points"] = (
            gpd.GeoDataFrame(point_rows, geometry="geometry", crs=METRIC_CRS)
            if point_rows
            else _empty_frame(GEOSPATIAL_PROPERTIES["building_points"])
        )
        frames["building_footprints"] = (
            gpd.GeoDataFrame(footprint_rows, geometry="geometry", crs=METRIC_CRS)
            if footprint_rows
            else _empty_frame(GEOSPATIAL_PROPERTIES["building_footprints"])
        )
    else:
        frames["building_points"] = _empty_frame(GEOSPATIAL_PROPERTIES["building_points"])
        frames["building_footprints"] = _empty_frame(
            GEOSPATIAL_PROPERTIES["building_footprints"]
        )
    return frames


def _category_sort_key(value):
    text = str(value or "")
    return (0, int(text)) if text.isdigit() else (1, text)


def _slug(value):
    text = re.sub(r"[^0-9A-Za-z_.-]+", "_", str(value if value is not None else "unknown"))
    return text.strip("_") or "unknown"


def _finding_status(status):
    mapping = {
        STATUS_VALIDATED: STATUS_VALIDATED,
        STATUS_LIMITED: STATUS_LIMITED,
        STATUS_UNAVAILABLE: STATUS_UNAVAILABLE,
        STATUS_REJECTED: STATUS_REJECTED,
        "complete": STATUS_VALIDATED,
        "complete_with_limitations": STATUS_LIMITED,
        "validation_failed": STATUS_REJECTED,
        "passed": STATUS_VALIDATED,
        "limited": STATUS_LIMITED,
        "unavailable": STATUS_UNAVAILABLE,
        "rejected": STATUS_REJECTED,
    }
    return mapping.get(status, STATUS_LIMITED)


def _build_evidence(
    municipality,
    code,
    validation_status,
    tables,
    checks,
    limitations,
    available_sources,
    municipality_limitations,
    all_source_names=None,
):
    findings = []
    used = set()
    known_sources = set(all_source_names or available_sources)
    cadastral_sources = sorted(
        name
        for name in known_sources
        if name.startswith("cadastre_") and not name.startswith("cadastre_metadata_")
    )
    vfr_sources = sorted(
        name for name in known_sources if name.startswith("vfr_buildings")
    )
    ruian_sources = sorted(
        name
        for name in known_sources
        if name.startswith("ruian_") and not name.startswith("ruian_metadata_")
    )
    uhdp_sources = sorted(name for name in known_sources if name.startswith("uhdp"))

    def normalize_sources(values):
        result = set()
        for value in values or []:
            text = str(value)
            if not text:
                continue
            if text in known_sources:
                result.add(text)
            elif text == "cadastral_union":
                result.update(cadastral_sources)
            elif text in {"vfr_buildings", "vfr"}:
                result.update(
                    name for name in known_sources if name.startswith("vfr_buildings")
                )
            elif text in {"vfr_codelists", "vfr_codelist"}:
                result.update(
                    name for name in known_sources if name.startswith("vfr_codelists")
                )
            elif text == "uhdp":
                result.update(name for name in known_sources if name.startswith("uhdp"))
        return sorted(result)
    def add(
        identifier,
        *,
        kind,
        dataset,
        row_key,
        field,
        value,
        status,
        unit=None,
        denominator=None,
        source_ids=None,
        reference_date=None,
        spatial_reference=None,
        definition=None,
        reason=None,
        basis=None,
        extra=None,
    ):
        finding_state = _finding_status(status)
        if validation_status == "validation_failed":
            finding_state = STATUS_REJECTED
        if finding_state in {STATUS_REJECTED, STATUS_UNAVAILABLE}:
            value = None
        base_id = identifier
        suffix = 2
        while identifier in used:
            identifier = f"{base_id}-{suffix}"
            suffix += 1
        used.add(identifier)
        item = {
            "id": identifier,
            "kind": kind,
            "dataset": dataset,
            "row_key": row_key,
            "field": field,
            "value": _plain(value),
            "status": finding_state,
            "unit": unit,
            "denominator": _plain(denominator),
            "source_ids": normalize_sources(source_ids),
            "reference_date": reference_date,
            "spatial_reference": spatial_reference,
            "definition": definition,
            "reason": reason,
            "basis": basis,
        }
        if extra:
            item.update(extra)
        findings.append(item)

    territorial = tables.get("territorial_structure.csv", [])
    if territorial:
        row = territorial[0]
        row_key = f"municipality:{code}"
        cadastral_date_text = row.get("cadastral_reference_dates") or row.get(
            "source_reference_dates"
        )
        for field, kind, unit, source_group in (
            ("municipality_area_m2", "calculated_spatial", "m2", "ruian"),
            ("territory_component_count", "calculated_spatial", "components", "ruian"),
            ("cadastral_district_count", "observed_registered", "districts", "ruian"),
            ("basic_settlement_unit_count", "observed_registered", "zsj", "ruian"),
            ("municipality_part_count", "observed_registered", "parts", "ruian"),
            ("address_point_count", "observed_registered", "records", "ruian"),
            ("registered_building_object_records", "observed_registered", "records", "ruian"),
            ("vfr_residential_building_count", "observed_registered", "buildings", "vfr"),
            ("vfr_registered_dwelling_count", "observed_registered", "registered_dwellings", "vfr"),
            ("parcel_geometry_count", "observed_spatial_geometry", "parcels", "cadastre"),
            ("parcel_attribute_count", "observed_registered", "parcels", "cadastre"),
            ("parcel_declared_area_m2", "observed_registered", "m2", "cadastre"),
            ("parcel_geometry_area_m2", "calculated_spatial", "m2", "cadastre"),
            ("parcel_geometry_area_dissolved_m2", "calculated_spatial", "m2", "cadastre"),
            ("mapped_residential_footprint_coverage_pct", "calculated_spatial", "percent", "footprint"),
            ("net_residential_density_recorded_dwellings_per_ha", "calculated_spatial", "recorded_dwellings_per_ha_proxy", "net"),
        ):
            if row.get(field) is None:
                continue
            if source_group == "ruian":
                field_sources = ruian_sources or [f"ruian_{code}"]
                field_reference = row.get("ruian_reference_date")
                field_dates = f"ruian={row.get('ruian_reference_date')}"
            elif source_group == "vfr":
                field_sources = vfr_sources or ["vfr_buildings"]
                field_reference = row.get("vfr_reference_date")
                field_dates = f"vfr={row.get('vfr_reference_date')}"
            elif source_group == "cadastre":
                field_sources = cadastral_sources or ["cadastral_union"]
                field_reference = cadastral_date_text
                field_dates = cadastral_date_text or ""
            elif source_group == "footprint":
                field_sources = vfr_sources + ruian_sources
                field_reference = row.get("source_reference_dates")
                field_dates = row.get("source_reference_dates")
            else:
                field_sources = vfr_sources + cadastral_sources
                field_reference = row.get("source_reference_dates")
                field_dates = row.get("source_reference_dates")
            add(
                f"SPATIAL-TERRITORY-{field.upper()}",
                kind=kind,
                dataset="territorial_structure.csv",
                row_key=row_key,
                field=field,
                value=row.get(field),
                status=row.get("status", STATUS_LIMITED),
                unit=unit,
                source_ids=field_sources,
                reference_date=field_reference,
                spatial_reference=f"municipality:{code}",
                definition="See geospatial_contract.json field definitions and parameters.json",
                extra={"source_reference_dates": field_dates},
            )
    for row in tables.get("cadastral_districts.csv", []):
        level = row.get("geography_level")
        district = row.get("cadastral_code") or "municipality"
        row_key = f"{level}:{district}"
        cadastre_source = [row.get("source_id") or "cadastral_union"]
        for field, kind, unit in (
            ("ruian_area_m2", "calculated_spatial", "m2"),
            ("geometry_parcel_count", "observed_spatial_geometry", "parcels"),
            ("attribute_parcel_count", "observed_registered", "parcels"),
            ("declared_area_m2", "observed_registered", "m2"),
            ("geometry_area_m2", "calculated_spatial", "m2"),
            ("geometry_area_dissolved_m2", "calculated_spatial", "m2"),
            ("coverage_of_ruian_district_pct", "calculated_spatial", "percent"),
            ("overlapping_parcel_above_sliver_m2", "calculated_spatial", "m2"),
            ("vfr_residential_building_count", "observed_spatial_geometry", "buildings"),
        ):
            if row.get(field) is None:
                continue
            if field == "ruian_area_m2":
                field_sources = ruian_sources or [f"ruian_{code}"]
                field_reference = row.get("ruian_reference_date")
            elif field == "vfr_residential_building_count":
                field_sources = vfr_sources or ["vfr_buildings"]
                field_reference = row.get("vfr_reference_date")
            elif field in {"coverage_of_ruian_district_pct"}:
                field_sources = cadastre_source + ruian_sources
                field_reference = row.get("source_reference_dates")
                if level == "municipality":
                    field_sources = cadastral_sources + ruian_sources
            else:
                field_sources = cadastre_source if level != "municipality" else cadastral_sources or ["cadastral_union"]
                field_reference = row.get(
                    "source_reference_date"
                ) or row.get("source_reference_dates")
            add(
                f"SPATIAL-CADASTRAL-{_slug(level)}-{_slug(district)}-{field.upper()}",
                kind=kind,
                dataset="cadastral_districts.csv",
                row_key=row_key,
                field=field,
                value=row.get(field),
                status=row.get("status", STATUS_LIMITED),
                unit=unit,
                source_ids=field_sources,
                reference_date=field_reference,
                spatial_reference=f"municipality:{code}"
                if level == "municipality"
                else f"cadastral:{district}",
                extra={"source_reference_dates": row.get("source_reference_dates")},
            )
    for row in tables.get("settlement_structure.csv", []):
        level = row.get("geography_level")
        geocode = row.get("geography_code") or "missing"
        row_key = f"{level}:{geocode}"
        for field, kind, unit in (
            ("area_m2", "calculated_spatial", "m2"),
            (
                "address_point_count",
                "observed_spatial_geometry" if level == "zsj" else "observed_registered",
                "records",
            ),
            (
                "building_object_count",
                "observed_spatial_geometry" if level == "zsj" else "observed_registered",
                "records",
            ),
            ("vfr_residential_building_count", "observed_registered", "buildings"),
        ):
            if row.get(field) is None:
                continue
            if field.startswith("vfr_"):
                field_sources = vfr_sources or [row.get("source_id")]
                field_reference = row.get("vfr_reference_date")
            else:
                field_sources = ruian_sources or [row.get("source_id")]
                field_reference = row.get("reference_date")
            add(
                f"SPATIAL-SETTLEMENT-{_slug(level)}-{_slug(geocode)}-{field.upper()}",
                kind=kind,
                dataset="settlement_structure.csv",
                row_key=row_key,
                field=field,
                value=row.get(field),
                status=row.get("status", STATUS_LIMITED),
                unit=unit,
                source_ids=field_sources,
                reference_date=field_reference,
                spatial_reference=f"zsj:{geocode}"
                if level == "zsj"
                else f"municipality_part:{geocode}",
                extra={"source_reference_dates": row.get("source_reference_dates")},
            )
        inferred = row.get("related_municipality_part_codes_inferred")
        if level == "zsj":
            if inferred is not None:
                add(
                    f"SPATIAL-SETTLEMENT-INFERRED-PARTS-{_slug(geocode)}",
                    kind="inferred_relationship",
                    dataset="settlement_structure.csv",
                    row_key=row_key,
                    field="related_municipality_part_codes_inferred",
                    value=inferred,
                    status=row.get("status", STATUS_LIMITED),
                    unit="part_codes",
                    source_ids=ruian_sources or [row.get("source_id")],
                    reference_date=row.get("reference_date"),
                    spatial_reference=f"zsj:{geocode}",
                    basis=row.get("spatial_inference_basis"),
                    definition="Spatially inferred from official address-point part codes within ZSJ; not an official ZSJ-to-part code relationship",
                    extra={"source_reference_dates": row.get("source_reference_dates")},
                )
        else:
            inferred = row.get("related_zsj_codes_inferred")
            if inferred is not None:
                add(
                    f"SPATIAL-SETTLEMENT-INFERRED-ZSJ-{_slug(geocode)}",
                    kind="inferred_relationship",
                    dataset="settlement_structure.csv",
                    row_key=row_key,
                    field="related_zsj_codes_inferred",
                    value=inferred,
                    status=row.get("status", STATUS_LIMITED),
                    unit="zsj_codes",
                    source_ids=ruian_sources or [row.get("source_id")],
                    reference_date=row.get("reference_date"),
                    spatial_reference=f"municipality_part:{geocode}",
                    basis=row.get("spatial_inference_basis"),
                    definition="Spatially inferred from address points; municipality part has a representative point, not a boundary polygon",
                    extra={"source_reference_dates": row.get("source_reference_dates")},
                )
    for row in tables.get("land_categories.csv", []):
        level = row.get("geography_level")
        district = row.get("cadastral_code") or "municipality"
        category = _slug(row.get("_category_key") or row.get("category_code") or "missing")
        row_key = f"{level}:{district}:{category}"
        for field, kind, unit in (
            ("registered_parcel_count", "observed_registered", "parcels"),
            ("registered_area_m2", "observed_registered", "m2"),
            ("share_registered_area_pct", "calculated_spatial", "percent"),
            ("mapped_parcel_count", "observed_spatial_geometry", "parcels"),
            ("geometry_area_m2", "calculated_spatial", "m2"),
            ("share_geometry_area_pct", "calculated_spatial", "percent"),
            ("parcel_count_delta", "calculated_spatial", "parcels"),
            ("area_m2_delta", "calculated_spatial", "m2"),
        ):
            if row.get(field) is None:
                continue
            field_sources = [row.get("source_id")]
            field_reference = row.get("cadastral_reference_date") or row.get(
                "source_reference_dates"
            )
            if field in {"parcel_count_delta", "area_m2_delta"}:
                field_sources = (
                    ([row.get("source_id")] if row.get("source_id") != "cadastral_union" else cadastral_sources)
                    + uhdp_sources
                )
                field_reference = row.get("source_reference_dates")
            elif level == "municipality" and field in {
                "registered_parcel_count",
                "registered_area_m2",
                "mapped_parcel_count",
                "geometry_area_m2",
                "share_registered_area_pct",
                "share_geometry_area_pct",
            }:
                field_sources = cadastral_sources or [row.get("source_id")]
                field_reference = row.get("source_reference_dates")
            add(
                f"SPATIAL-LAND-{_slug(level)}-{_slug(district)}-{category}-{field.upper()}",
                kind=kind,
                dataset="land_categories.csv",
                row_key=row_key,
                field=field,
                value=row.get(field),
                status=row.get("status", STATUS_LIMITED)
                if row.get("comparison_status") in (None, "matched")
                else STATUS_LIMITED,
                unit=unit,
                denominator=row.get("denominator_registered_area_m2")
                if field == "share_registered_area_pct"
                else row.get("denominator_geometry_area_m2")
                if field == "share_geometry_area_pct"
                else None,
                source_ids=field_sources,
                reference_date=field_reference,
                spatial_reference=f"municipality:{code}"
                if level == "municipality"
                else f"cadastral:{district}",
                definition="Registered cadastral land category; not physical land cover, actual land use or available development land",
                extra={
                    "source_reference_dates": row.get("source_reference_dates"),
                    "registered_denominator_status": row.get("registered_denominator_status"),
                    "geometry_denominator_status": row.get("geometry_denominator_status"),
                },
            )
    for row in tables.get("parcel_statistics.csv", []):
        level = row.get("geography_level")
        district = row.get("cadastral_code") or "municipality"
        row_key = f"{level}:{district}"
        for field, unit in (
            ("geometry_parcel_count", "parcels"),
            ("attribute_parcel_count", "parcels"),
            ("geometry_area_m2", "m2"),
            ("geometry_area_dissolved_m2", "m2"),
            ("declared_area_m2", "m2"),
            ("coverage_of_ruian_district_pct", "percent"),
            ("overlap_area_above_sliver_m2", "m2"),
            ("parcel_area_median_m2", "m2"),
        ):
            if row.get(field) is None:
                continue
            if field in {
                "coverage_of_ruian_district_pct",
                "cross_district_overlap_area_m2",
            }:
                field_sources = (
                    ([row.get("source_id")] if level != "municipality" else cadastral_sources)
                    + ruian_sources
                )
                field_reference = row.get("source_reference_dates")
            else:
                field_sources = (
                    [row.get("source_id")]
                    if level != "municipality"
                    else cadastral_sources or ["cadastral_union"]
                )
                field_reference = row.get("reference_date") or row.get(
                    "source_reference_dates"
                )
            add(
                f"SPATIAL-PARCELSTAT-{_slug(level)}-{_slug(district)}-{field.upper()}",
                kind="calculated_spatial"
                if field
                in {
                    "geometry_area_m2",
                    "geometry_area_dissolved_m2",
                    "coverage_of_ruian_district_pct",
                    "overlap_area_above_sliver_m2",
                    "parcel_area_median_m2",
                }
                else "observed_registered",
                dataset="parcel_statistics.csv",
                row_key=row_key,
                field=field,
                value=row.get(field),
                status=row.get("status", STATUS_LIMITED),
                unit=unit,
                source_ids=field_sources,
                reference_date=field_reference,
                spatial_reference=f"municipality:{code}"
                if level == "municipality"
                else f"cadastral:{district}",
                extra={"source_reference_dates": row.get("source_reference_dates")},
            )
    for row in tables.get("registered_building_statistics.csv", []):
        level = row.get("geography_level")
        geocode = row.get("geography_code") or "municipality"
        group = row.get("residential_type")
        row_key = f"{level}:{geocode}:{group}"
        for field, unit in (
            ("building_count", "buildings"),
            ("dwelling_count_sum", "registered_dwellings"),
            ("dwelling_count_observed_count", "buildings"),
            ("dwelling_count_missing_count", "buildings"),
            ("completion_year_median", "year"),
            ("registered_footprint_area_sum_m2", "m2"),
            ("mapped_footprint_sum_m2", "m2"),
            ("footprint_coverage_pct", "percent"),
        ):
            if row.get(field) is None:
                continue
            add(
                f"SPATIAL-BUILDING-{_slug(level)}-{_slug(geocode)}-{_slug(group)}-{field.upper()}",
                kind="observed_registered"
                if field
                in {
                    "building_count",
                    "dwelling_count_sum",
                    "dwelling_count_observed_count",
                    "dwelling_count_missing_count",
                }
                else "calculated_spatial",
                dataset="registered_building_statistics.csv",
                row_key=row_key,
                field=field,
                value=row.get(field),
                status=row.get("status", STATUS_LIMITED),
                unit=unit,
                source_ids=[row.get("source_id")],
                reference_date=row.get("reference_date"),
                spatial_reference=f"municipality_part:{geocode}"
                if level == "municipality_part"
                else f"municipality:{code}",
                definition="Registered administrative building/dwelling values; missing attributes are not zero",
                extra={"source_reference_dates": row.get("source_reference_dates")},
            )
    for row in tables.get("building_attribute_coverage.csv", []):
        if row.get("record_type") != "coverage":
            continue
        if row.get("observed_count") is None:
            continue
        scope = row.get("building_scope")
        btype = row.get("building_type")
        attribute = row.get("attribute")
        row_key = f"{scope}:{btype}:{attribute}"
        add(
            f"SPATIAL-BUILDINGATTR-{_slug(scope)}-{_slug(btype)}-{_slug(attribute)}",
            kind="calculated_spatial",
            dataset="building_attribute_coverage.csv",
            row_key=row_key,
            field="coverage_pct",
            value=row.get("coverage_pct"),
            status=row.get("status", STATUS_LIMITED),
            unit="percent",
            denominator=row.get("denominator"),
            source_ids=[row.get("source_id")],
            reference_date=row.get("reference_date"),
            spatial_reference=f"municipality:{code}",
            definition="Coverage denominator is the accepted building count in that scope; missing attributes remain missing",
            extra={"source_reference_dates": row.get("source_reference_dates")},
        )
    for row in tables.get("residential_density.csv", []):
        group = row.get("geographic_group")
        composition = row.get("composition")
        metric = row.get("metric")
        row_key = f"{group}:{composition}:{metric}"
        value = row.get("value")
        if value is None and metric == "gross_grid_recorded_dwellings_per_gross_ha":
            value = row.get("median")
        if value is None:
            continue
        if metric.startswith("net_residential"):
            density_sources = vfr_sources + cadastral_sources
        elif metric.startswith("mapped_residential") or metric.startswith("mapped_vs"):
            density_sources = vfr_sources + ruian_sources
        else:
            density_sources = vfr_sources
        add(
            f"SPATIAL-DENSITY-{_slug(group)}-{_slug(composition)}-{_slug(metric)}",
            kind="calculated_spatial",
            dataset="residential_density.csv",
            row_key=row_key,
            field=metric,
            value=value,
            status=row.get("status", STATUS_LIMITED),
            unit=row.get("unit"),
            denominator=row.get("denominator_m2"),
            source_ids=density_sources or ["vfr_buildings"],
            reference_date=row.get("source_reference_dates")
            or row.get("reference_date"),
            spatial_reference=f"municipality:{code}",
            definition=row.get("denominator_definition"),
            extra={"source_reference_dates": row.get("source_reference_dates")},
        )
    for check in checks:
        add(
            f"SPATIAL-CHECK-{check['check_id']}",
            kind="validation_check",
            dataset="spatial_layer_validation.csv",
            row_key=check["check_id"],
            field=check.get("check"),
            value=check.get("observed_value"),
            status=check.get("status"),
            unit=check.get("unit"),
            source_ids=[check.get("source_id")] if check.get("source_id") else [],
            reference_date=check.get("reference_date"),
            spatial_reference=check.get("layer_or_source"),
            definition=check.get("detail"),
        )
    findings.sort(key=lambda item: item["id"])
    evidence = {
        "municipality": municipality,
        "status": validation_status,
        "findings": findings,
        "definitions": {
            "observed_registered": "Value directly reported by an official register or cadastral attribute dataset.",
            "observed_spatial_geometry": "Count or area measured directly from validated geometry.",
            "calculated_spatial": "Spatial indicator calculated from validated geometry or coverage denominators.",
            "inferred_relationship": "Spatial attribution inferred from points and polygons; not an official administrative relation.",
            "land_categories": "Registered cadastral land category (DRUPOZ_KOD); not physical land cover or actual land use and not available development land.",
            "dwellings": "Registered dwelling counts in VFR; not occupied dwellings and not population.",
            "density": "Gross configured grid density, dissolved clipped mapped footprint coverage and net residential parcel-proxy density use distinct denominators and are not interchangeable; gross cells are not clipped and edge-cell boundary shares are reported separately.",
            "mapped_footprint": "Dissolved union of accepted footprints clipped to the municipal boundary; raw per-object sums, overlap, outside-boundary area and missing/excluded footprints are separate diagnostics; coverage is validated in [0,100] and unavailable when no mapped footprint is known.",
            "net_residential_density": "Reported dwellings per hectare of union of built-up cadastral parcels (category 13) containing a residential building location; ambiguous/unmatched point joins and missing dwelling counts are counted separately; a parcel proxy, not a planning residential zone or available land.",
            "land_category_coverage": "Municipality shares require complete registered-area denominators and all expected cadastral districts; partial observed-area subtotals withhold shares and ÚHDP matching requires matching cadastral/ÚHDP dates and a complete compatible category domain; absent categories in complete inventories are observed zero.",
            "temporal_compatibility": "Each field cites its own source date(s); mixed-reference-date cross-source metrics are explicitly conditional and unknown dates are not verified matches.",
        },
        "consumption_contract": {
            "authoritative_statuses": [STATUS_VALIDATED, STATUS_LIMITED],
            "rule": (
                "Ignore rejected and unavailable findings and values. Never interpret missing attributes as zero, "
                "registered cadastral categories as actual land use or available development land, registered "
                "dwellings as occupied dwellings or population, or the morphological grid classification as an "
                "administrative centre or planning designation. Preserve field-level source dates and treat mixed "
                "reference dates as conditional cross-vintage; treat missing/unavailable layers as non-empty "
                "unknowns rather than empty zero layers, and never treat parcel proxy area as development capacity."
            ),
        },
        "assumptions": [
            "RÚIAN, cadastral, VFR and ÚHDP sources are official public snapshots with their actual dates recorded; differing dates are not presented as exact same-date observations.",
            "Only registered cadastral land categories from parcel attributes and official codelists are used; physical land cover and actual land use are outside this workflow.",
            "VFR footprints are clipped to the municipal boundary for coverage; missing, curved or unrepairable footprints remain excluded and documented; raw object sums and dissolved clipped union are distinct.",
            "Grid density eligibility and core threshold are configurable documented assumptions; default cells require at least 4 residential buildings and at least 90% dwelling-attribute coverage and core at 10 recorded dwellings/gross ha; morphological classes are not legal/administrative centres.",
            "Mixed-vintage cross-source derived metrics are explicitly conditional and unknown dates are not treated as verified same-date matches; VFR-only register metrics remain usable with their own date.",
            "No ownership, title, easement, planning permission, land-use plan, flood/soil constraint, available-land or capacity claim is produced.",
        ],
        "limitations": limitations,
        "municipality_limitations": municipality_limitations,
    }
    return evidence


def _build_territorial_row(
    code,
    municipality,
    boundary,
    cadastral,
    settlements,
    points,
    outside_points,
    parcels,
    attrs_by_district,
    parcel_rows,
    land_rows,
    density_rows,
    prepared,
    vfr_available,
    ruian_reference_date,
    vfr_source_id,
    validation_status,
    limitations,
    *,
    density_settings=None,
    vfr_reference_date=None,
    cadastral_reference_dates=None,
):
    settings = _density_settings(density_settings)
    parcel_municipality = next(
        (
            item
            for item in parcel_rows
            if item.get("geography_level") == "municipality"
        ),
        {},
    )
    cadastral_union = cadastral.geometry.union_all()
    cadastral_coverage = (
        100.0 * cadastral_union.intersection(boundary).area / boundary.area
        if boundary.area > 0
        else None
    )
    address_count = len(points.get("ADRM_B", [])) if points.get("ADRM_B") is not None else None
    so_b = points.get("SO_B")
    building_records = len(so_b) if so_b is not None and not so_b.empty else (0 if so_b is not None else None)
    building_unique = (
        int(so_b["KOD"].astype(str).nunique()) if so_b is not None and not so_b.empty else (0 if so_b is not None else None)
    )
    land_category_count = None
    if land_rows:
        known = [
            item
            for item in land_rows
            if item.get("geography_level") == "municipality"
            and item.get("status") != STATUS_UNAVAILABLE
            and item.get("category_status") == "observed"
            and item.get("category_code")
        ]
        if known:
            land_category_count = len(known)
    vfr_fields = {
        "vfr_building_count": None,
        "vfr_residential_building_count": None,
        "vfr_family_building_count": None,
        "vfr_apartment_building_count": None,
        "vfr_other_residential_building_count": None,
        "vfr_non_residential_building_count": None,
        "vfr_unknown_use_building_count": None,
        "vfr_registered_dwelling_count": None,
        "vfr_completion_year_observed_count": None,
        "vfr_registered_footprint_area_m2": None,
        "vfr_mapped_residential_footprint_area_m2": None,
        "vfr_mapped_residential_footprint_dissolved_area_m2": None,
        "vfr_mapped_residential_footprint_object_sum_m2": None,
        "vfr_mapped_residential_footprint_original_object_sum_m2": None,
        "vfr_mapped_residential_footprint_overlap_area_m2": None,
        "vfr_mapped_residential_footprint_outside_boundary_area_m2": None,
        "vfr_mapped_residential_footprint_cross_class_overlap_m2": None,
        "boundary_clipped_footprint_count": None,
    }
    distribution_type = STATUS_UNAVAILABLE
    dominant_code = None
    dominant_name = None
    dominant_share = None
    core_cells = peripheral_cells = None
    core_dwellings = None
    core_share = None
    median_gross = None
    mapped_coverage = None
    net_density = None
    net_proxy = None
    if vfr_available and prepared is not None:
        accepted = prepared["accepted"]
        residential = [
            item for item in accepted if item.get("residential_type") is not None
        ]
        by_group = Counter(_building_group(item) for item in accepted)
        vfr_fields = {
            "vfr_building_count": len(accepted),
            "vfr_residential_building_count": len(residential),
            "vfr_family_building_count": by_group.get("family", 0),
            "vfr_apartment_building_count": by_group.get("apartment", 0),
            "vfr_other_residential_building_count": by_group.get("residential_other", 0),
            "vfr_non_residential_building_count": by_group.get("non_residential", 0),
            "vfr_unknown_use_building_count": by_group.get("unknown_use", 0),
            "vfr_registered_dwelling_count": sum(
                int(item["dwelling_count"])
                for item in residential
                if item.get("dwelling_count") is not None
            ),
            "vfr_completion_year_observed_count": sum(
                item.get("completion_year") is not None for item in accepted
            ),
            "vfr_registered_footprint_area_m2": sum(
                float(item["footprint_area_m2"])
                for item in accepted
                if item.get("footprint_area_m2") is not None
            )
            if any(item.get("footprint_area_m2") is not None for item in accepted)
            else None,
            "vfr_mapped_residential_footprint_area_m2": None,
            "vfr_mapped_residential_footprint_dissolved_area_m2": None,
            "vfr_mapped_residential_footprint_object_sum_m2": None,
            "vfr_mapped_residential_footprint_original_object_sum_m2": None,
            "vfr_mapped_residential_footprint_overlap_area_m2": None,
            "vfr_mapped_residential_footprint_outside_boundary_area_m2": None,
            "vfr_mapped_residential_footprint_cross_class_overlap_m2": None,
            "boundary_clipped_footprint_count": None,
        }
        footprint_summary = _footprint_stats(residential)
        vfr_fields["vfr_mapped_residential_footprint_area_m2"] = footprint_summary[
            "mapped_footprint_sum_m2"
        ]
        vfr_fields["vfr_mapped_residential_footprint_dissolved_area_m2"] = (
            footprint_summary["mapped_footprint_sum_m2"]
        )
        vfr_fields["vfr_mapped_residential_footprint_object_sum_m2"] = (
            footprint_summary["mapped_footprint_object_sum_m2"]
        )
        vfr_fields["vfr_mapped_residential_footprint_original_object_sum_m2"] = (
            footprint_summary["mapped_footprint_original_object_sum_m2"]
        )
        vfr_fields["vfr_mapped_residential_footprint_overlap_area_m2"] = (
            footprint_summary["mapped_footprint_overlap_area_m2"]
        )
        vfr_fields["vfr_mapped_residential_footprint_outside_boundary_area_m2"] = (
            footprint_summary["mapped_footprint_outside_boundary_area_m2"]
        )
        vfr_fields["boundary_clipped_footprint_count"] = footprint_summary[
            "boundary_clipped_footprint_count"
        ]
        class_unions = []
        for class_name in ("family", "apartment", "residential_other"):
            subset = [
                item
                for item in residential
                if item.get("residential_type") == class_name
                and item.get("footprint") is not None
                and not item.get("footprint_excluded")
            ]
            if subset:
                class_unions.append(
                    shapely.union_all([item["footprint"] for item in subset])
                )
        if class_unions and footprint_summary["mapped_footprint_sum_m2"] is not None:
            vfr_fields["vfr_mapped_residential_footprint_cross_class_overlap_m2"] = max(
                0.0,
                float(sum(geometry.area for geometry in class_unions))
                - footprint_summary["mapped_footprint_sum_m2"],
            )
        parts = Counter(
            item.get("part")
            for item in residential
            if item.get("part") is not None
        )
        if not residential:
            distribution_type = "no_residential_buildings"
        elif not parts:
            distribution_type = "unavailable_part_assignment"
        else:
            total_parts = sum(parts.values())
            code_value, count_value = parts.most_common(1)[0]
            share = count_value / total_parts
            dominant_code = code_value
            dominant_name = prepared["part_names"].get(code_value)
            dominant_share = 100.0 * share
            if len(parts) == 1:
                distribution_type = "single_part"
            elif share >= settings["dominant_settlement_share"]:
                distribution_type = "dominant_part"
            else:
                distribution_type = "multiple_parts"
        cells = spatial_capacity.density_cells(
            accepted,
            cell_size=settings["grid_size_m"],
            min_buildings=settings["grid_min_buildings"],
            min_coverage=settings["grid_min_dwelling_coverage"],
            family_threshold=settings["grid_family_threshold"],
        )
        core_cells = sum(
            cell["recorded_dwellings_per_gross_grid_ha"]
            >= settings["core_density_threshold"]
            for cell in cells.values()
        )
        peripheral_cells = len(cells) - core_cells
        core_dwellings = sum(
            cell["recorded_dwellings"]
            for cell in cells.values()
            if cell["recorded_dwellings_per_gross_grid_ha"]
            >= settings["core_density_threshold"]
        )
        total_eligible_dwellings = sum(
            cell["recorded_dwellings"] for cell in cells.values()
        )
        core_share = (
            100.0 * core_dwellings / total_eligible_dwellings
            if total_eligible_dwellings > 0
            else None
        )
        for item in density_rows:
            if (
                item.get("metric") == "gross_grid_recorded_dwellings_per_gross_ha"
                and item.get("geographic_group") == "all_eligible_cells"
                and item.get("composition") == "all"
            ):
                median_gross = item.get("median")
            if (
                item.get("metric") == "mapped_residential_footprint_coverage_pct"
                and item.get("geographic_group") == "municipality"
                and item.get("composition") == "all_residential"
            ):
                mapped_coverage = item.get("value")
            if (
                item.get("metric") == "net_residential_density_recorded_dwellings_per_ha"
                and item.get("geographic_group") == "municipality"
            ):
                net_density = item.get("value")
            if (
                item.get("metric") == "net_residential_area_proxy_m2"
                and item.get("geographic_group") == "municipality"
            ):
                net_proxy = item.get("value")
    attr_frames = [
        frame
        for frame in attrs_by_district.values()
        if frame is not None
    ] if attrs_by_district else []
    attr_count = sum(len(frame) for frame in attr_frames) if attr_frames else None
    row_status = (
        STATUS_LIMITED if validation_status == "complete_with_limitations" else STATUS_VALIDATED
    )
    if validation_status == "validation_failed":
        row_status = STATUS_REJECTED
    territorial_dates = {"ruian": ruian_reference_date}
    if vfr_reference_date is not None:
        territorial_dates["vfr"] = vfr_reference_date
    for district_code, value in sorted((cadastral_reference_dates or {}).items()):
        territorial_dates[f"cadastre_{district_code}"] = value
    territorial_temporal = _temporal_summary(territorial_dates)
    return {
        "municipality_code": code,
        "municipality_name": municipality.get("name") or "",
        "district": municipality.get("district") or "",
        "orp_name": municipality.get("orp_name") or "",
        "ruian_source_id": f"ruian_{code}",
        "ruian_reference_date": ruian_reference_date,
        "municipality_area_m2": float(boundary.area),
        "municipality_area_ha": float(boundary.area) / HECTARE,
        "territory_component_count": _component_count(boundary),
        "cadastral_district_count": len(cadastral),
        "cadastral_district_area_sum_m2": float(cadastral.geometry.area.sum()),
        "cadastral_coverage_pct": cadastral_coverage,
        "basic_settlement_unit_count": len(settlements),
        "municipality_part_count": len(points.get("CO_B", [])),
        "address_point_count": address_count,
        "address_points_outside_boundary": outside_points.get("ADRM_B"),
        "registered_building_object_records": building_records,
        "registered_building_object_unique_codes": building_unique,
        "registered_building_object_outside_boundary": outside_points.get("SO_B"),
        "vfr_building_count": vfr_fields["vfr_building_count"],
        "vfr_residential_building_count": vfr_fields["vfr_residential_building_count"],
        "vfr_family_building_count": vfr_fields["vfr_family_building_count"],
        "vfr_apartment_building_count": vfr_fields["vfr_apartment_building_count"],
        "vfr_other_residential_building_count": vfr_fields[
            "vfr_other_residential_building_count"
        ],
        "vfr_non_residential_building_count": vfr_fields["vfr_non_residential_building_count"],
        "vfr_unknown_use_building_count": vfr_fields["vfr_unknown_use_building_count"],
        "vfr_registered_dwelling_count": vfr_fields["vfr_registered_dwelling_count"],
        "vfr_completion_year_observed_count": vfr_fields[
            "vfr_completion_year_observed_count"
        ],
        "vfr_registered_footprint_area_m2": vfr_fields["vfr_registered_footprint_area_m2"],
        "vfr_mapped_residential_footprint_area_m2": vfr_fields[
            "vfr_mapped_residential_footprint_area_m2"
        ],
        "vfr_reference_date": vfr_reference_date,
        "cadastral_reference_dates": ";".join(
            f"{key}={value}"
            for key, value in sorted((cadastral_reference_dates or {}).items())
            if value
        ),
        "source_reference_dates": territorial_temporal["text"],
        "temporal_compatibility": territorial_temporal["status"],
        "vfr_mapped_residential_footprint_dissolved_area_m2": vfr_fields[
            "vfr_mapped_residential_footprint_dissolved_area_m2"
        ],
        "vfr_mapped_residential_footprint_object_sum_m2": vfr_fields[
            "vfr_mapped_residential_footprint_object_sum_m2"
        ],
        "vfr_mapped_residential_footprint_original_object_sum_m2": vfr_fields[
            "vfr_mapped_residential_footprint_original_object_sum_m2"
        ],
        "vfr_mapped_residential_footprint_overlap_area_m2": vfr_fields[
            "vfr_mapped_residential_footprint_overlap_area_m2"
        ],
        "vfr_mapped_residential_footprint_outside_boundary_area_m2": vfr_fields[
            "vfr_mapped_residential_footprint_outside_boundary_area_m2"
        ],
        "vfr_mapped_residential_footprint_cross_class_overlap_m2": vfr_fields[
            "vfr_mapped_residential_footprint_cross_class_overlap_m2"
        ],
        "boundary_clipped_footprint_count": vfr_fields[
            "boundary_clipped_footprint_count"
        ],
        "parcel_geometry_count": parcel_municipality.get("geometry_parcel_count"),
        "parcel_attribute_count": attr_count,
        "parcel_match_count": parcel_municipality.get("matched_parcel_count"),
        "parcel_declared_area_m2": parcel_municipality.get("declared_area_m2"),
        "parcel_geometry_area_m2": parcel_municipality.get("geometry_area_m2"),
        "parcel_geometry_area_raw_sum_m2": parcel_municipality.get(
            "geometry_area_raw_sum_m2"
        ),
        "parcel_geometry_area_dissolved_m2": parcel_municipality.get(
            "geometry_area_dissolved_m2"
        ),
        "parcel_coverage_of_municipality_pct": parcel_municipality.get(
            "coverage_of_ruian_district_pct"
        ),
        "land_category_count": land_category_count,
        "residential_building_distribution_type": distribution_type,
        "dominant_municipality_part_code": dominant_code,
        "dominant_municipality_part_name": dominant_name,
        "dominant_municipality_part_share_pct": dominant_share,
        "morphological_core_cell_count": core_cells,
        "morphological_peripheral_cell_count": peripheral_cells,
        "morphological_core_recorded_dwellings": core_dwellings,
        "morphological_core_share_of_eligible_dwellings_pct": core_share,
        "gross_grid_density_median_recorded_dwellings_per_ha": median_gross,
        "mapped_residential_footprint_coverage_pct": mapped_coverage,
        "net_residential_density_recorded_dwellings_per_ha": net_density,
        "net_residential_area_proxy_m2": net_proxy,
        "status": row_status,
        "limitations": ";".join(limitations),
    }


def _fmt(value, digits=2):
    if value is None:
        return "neuvedeno"
    if isinstance(value, bool):
        return "ano" if value else "ne"
    if isinstance(value, (int, np.integer)):
        return f"{int(value):,}".replace(",", " ")
    if isinstance(value, (float, np.floating)):
        if not np.isfinite(value):
            return "neuvedeno"
        return f"{value:,.{digits}f}".replace(",", " ").replace(".", ",")
    return str(value)


def _write_report(
    destination,
    municipality,
    code,
    validation_status,
    tables,
    checks,
    validation,
    source_entries,
    *,
    density_settings=None,
):
    name = municipality.get("name") or code
    lines = [
        f"# Stávající územní a sídelní struktura – {name} ({code})",
        "",
        f"Stav validace: `{validation_status}`. Analytické CRS: EPSG:5514; webové GeoJSON vrstvy: "
        "EPSG:4326 (zeměpisná délka, šířka).",
        "",
    ]
    territorial = tables.get("territorial_structure.csv", [])
    if territorial:
        row = territorial[0]
        lines += [
            "## Územní přehled",
            "",
            f"- Plocha území obce: {_fmt(row.get('municipality_area_ha'))} ha "
            f"({_fmt(row.get('municipality_area_m2'))} m²), souvislých polygónových částí: "
            f"{_fmt(row.get('territory_component_count'), 0)}.",
            f"- Katastrální území: {_fmt(row.get('cadastral_district_count'), 0)}; ZSJ: "
            f"{_fmt(row.get('basic_settlement_unit_count'), 0)}; části obce (bodové): "
            f"{_fmt(row.get('municipality_part_count'), 0)}; adresní body: "
            f"{_fmt(row.get('address_point_count'), 0)}.",
            f"- Stavby v RÚIAN (záznamy / unikátní kódy): "
            f"{_fmt(row.get('registered_building_object_records'), 0)} / "
            f"{_fmt(row.get('registered_building_object_unique_codes'), 0)}; VFR stavby: "
            f"{_fmt(row.get('vfr_building_count'), 0)}, z toho obytné: "
            f"{_fmt(row.get('vfr_residential_building_count'), 0)}; registrované byty ve VFR: "
            f"{_fmt(row.get('vfr_registered_dwelling_count'), 0)}.",
            f"- Parcely (geometrie / atributy): {_fmt(row.get('parcel_geometry_count'), 0)} / "
            f"{_fmt(row.get('parcel_attribute_count'), 2)}; deklarovaná výměra: "
            f"{_fmt(row.get('parcel_declared_area_m2'))} m²; součet geometrických ploch: "
            f"{_fmt(row.get('parcel_geometry_area_m2'))} m²; sjednocená (dissolved) plocha: "
            f"{_fmt(row.get('parcel_geometry_area_dissolved_m2'))} m²; časová kompatibilita: "
            f"`{row.get('temporal_compatibility')}` ({row.get('source_reference_dates') or 'neuvedeno'}).",
            f"- Rozložení obytných staveb podle části obce: "
            f"`{row.get('residential_building_distribution_type')}`; největší podíl části obce: "
            f"{_fmt(row.get('dominant_municipality_part_share_pct'))} % "
            f"({row.get('dominant_municipality_part_name') or 'neuvedeno'}).",
            "",
        ]
    lines += [
        "## Registrované kategorie pozemků",
        "",
        "Kategorie jsou registrované katastrální druhy pozemků (`DRUPOZ_KOD`), nikoli fyzický "
        "land cover, skutečné využití ani volné rozvojové pozemky. Nezastavěné, zahradní nebo "
        "zemědělské pozemky nejsou považovány za volné stavební pozemky. Kategorie nepřítomné "
        "v kompletním dostupném katastrálním inventáři jsou označeny `observed_absent` jako "
        "skutečně pozorované nuly; chybějící okres, chybějící výměra nebo částečný jmenovatel "
        "zůstávají `unavailable`/`partial` a podíly se nezveřejňují jako podíly celé obce. "
        "Surové původní inventáře a přijaté inventáře po karanténě se vykazují odděleně: "
        "karanténní nebo vyloučené záznamy (včetně mezidistriktních konfliktů ID_2 "
        "rozhodnutých nad původními inventáři před lokální validací) činí inventář částečným, "
        "zachovávají přijaté počty a plošné součty s částečnými jmenovateli, ale ruší "
        "autoritativní podíly, nulové kategorie `observed_absent` i ověřené shody ÚHDP.",
        "",
        "| Kategorie | Kód | Skupina | Parcely (atributy) | Výměra (m²) | Podíl (%) | Jmenovatel | Stav |",
        "| --- | --- | --- | ---: | ---: | ---: | --- | --- |",
    ]
    land_muni = [
        row
        for row in tables.get("land_categories.csv", [])
        if row.get("geography_level") == "municipality"
    ]
    for row in sorted(
        land_muni,
        key=lambda item: (
            str(item.get("_category_key") or item.get("category_code") or ""),
            str(item.get("category_status") or ""),
        ),
    ):
        lines.append(
            f"| {row.get('category_name') or 'neuvedeno'} | {row.get('category_code') or ''} | "
            f"{row.get('category_group') or ''} | {_fmt(row.get('registered_parcel_count'), 0)} | "
            f"{_fmt(row.get('registered_area_m2'))} | "
            f"{_fmt(row.get('share_registered_area_pct'))} | "
            f"{row.get('registered_denominator_status') or 'neuvedeno'} "
            f"({row.get('registered_area_observed_district_count') or 0}/"
            f"{row.get('required_cadastral_district_count') or 0} okresů) | "
            f"{row.get('category_status') or ''} / {row.get('status') or ''} |"
        )
    uhdp_statuses = sorted(
        {
            row.get("comparison_status")
            for row in tables.get("land_categories.csv", [])
            if row.get("geography_level") == "cadastral_district"
            and row.get("comparison_status")
        }
    )
    lines += [
        "",
        "Porovnání s oficiálními agregáty ÚHDP se provádí pouze při shodném datu katastrálního "
        "snímku a úplné kompatibilní doméně kategorií; částečné nebo různodatové snímky se "
        f"neporovnávají. Zjištěné stavy porovnání: {', '.join(uhdp_statuses) or 'neuvedeno'}.",
        "",
        "## Geometrie parcel a pokrytí",
        "",
    ]
    municipality_parcel = next(
        (
            item
            for item in tables.get("parcel_statistics.csv", [])
            if item.get("geography_level") == "municipality"
        ),
        {},
    )
    lines += [
        f"- Pokrytí území parcelními geometriemi (sjednocení vůči hranici): "
        f"{_fmt(municipality_parcel.get('coverage_of_ruian_district_pct'))} %; mezera vůči "
        f"hranici: {_fmt(municipality_parcel.get('gap_to_ruian_district_m2'))} m²; přesah mimo "
        f"hranici: {_fmt(municipality_parcel.get('outside_ruian_district_m2'))} m²; časová "
        f"kompatibilita: `{municipality_parcel.get('temporal_compatibility')}` "
        f"({municipality_parcel.get('source_reference_dates') or 'neuvedeno'}).",
        f"- Součet ploch parcel (raw): {_fmt(municipality_parcel.get('geometry_area_raw_sum_m2'))} m²; "
        f"sjednocená plocha: {_fmt(municipality_parcel.get('geometry_area_dissolved_m2'))} m²; "
        f"překryv nad prahem {SLIVER_M2} m²: "
        f"{_fmt(municipality_parcel.get('overlap_area_above_sliver_m2'))} m² v "
        f"{_fmt(municipality_parcel.get('overlapping_pair_count_above_sliver'), 0)} párech; "
        f"překryv mezi katastrálními okrsky: "
        f"{_fmt(municipality_parcel.get('cross_district_overlap_area_m2'))} m²; "
        f"opravené geometrie: {_fmt(municipality_parcel.get('repaired_geometry_count'), 0)}; "
        f"vyloučené: {_fmt(municipality_parcel.get('excluded_geometry_count'), 0)}; "
        f"karanténa duplicitních geometrií: {_fmt(municipality_parcel.get('quarantined_duplicate_geometry_count'), 0)}; "
        f"karanténa duplicitních atributů: {_fmt(municipality_parcel.get('quarantined_duplicate_attribute_count'), 0)}; "
        f"vstupní záznamy: {_fmt(municipality_parcel.get('records_raw'), 0)}; "
        f"odebrané mezidistriktní duplicity: {_fmt(municipality_parcel.get('removed_cross_district_duplicates'), 0)}; "
        f"surové/přijaté geometrie: {_fmt(municipality_parcel.get('raw_geometry_record_count'), 0)}/"
        f"{_fmt(municipality_parcel.get('accepted_geometry_record_count'), 0)}; "
        f"surové/přijaté atributy: {_fmt(municipality_parcel.get('raw_attribute_record_count'), 0)}/"
        f"{_fmt(municipality_parcel.get('accepted_attribute_record_count'), 0)}; "
        f"úplnost inventáře: `{municipality_parcel.get('inventory_status') or 'neuvedeno'}`.",
        "",
        "## Stavby a hustota",
        "",
        "Registrované byty ve VFR nejsou sčítací obydlené byty ani obyvatelstvo. Chybějící "
        "atributy nejsou nahrazeny nulou. Dokončení stavby nevypovídá o technickém stavu.",
        "",
        "| Skupina | Počet staveb | Byty (součet) | Medián roku | Sjednocené mapované stopy (m²) | Surový součet objektů (m²) | Překryv (m²) | Mimo hranici (m²) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in tables.get("registered_building_statistics.csv", []):
        if row.get("geography_level") != "municipality":
            continue
        lines.append(
            f"| {row.get('residential_type')} | {_fmt(row.get('building_count'), 0)} | "
            f"{_fmt(row.get('dwelling_count_sum'), 0)} | "
            f"{_fmt(row.get('completion_year_median'), 0)} | "
            f"{_fmt(row.get('mapped_footprint_dissolved_area_m2'))} | "
            f"{_fmt(row.get('mapped_footprint_object_sum_m2'))} | "
            f"{_fmt(row.get('mapped_footprint_overlap_area_m2'))} | "
            f"{_fmt(row.get('mapped_footprint_outside_boundary_area_m2'))} |"
        )
    density = tables.get("residential_density.csv", [])
    settings = _density_settings(density_settings)
    lines.append("")
    lines += [
        f"Hustota je počítána v hrubé síti {settings['grid_size_m']} m: způsobilá buňka "
        f"vyžaduje alespoň {settings['grid_min_buildings']} obytné stavby a alespoň "
        f"{settings['grid_min_dwelling_coverage']:.0%} doložených počtů bytů; jádro je "
        f"objektivní morfologický práh {settings['core_density_threshold']} registrovaných bytů "
        "na hrubý hektar buňky. Nejde o správní centrum, územní plán ani předpoklad jediného "
        "centra. Hranové buňky a jejich podíl uvnitř hranice jsou uvedeny bez změny hrubého "
        "jmenovatele.",
        "",
        "| Skupina | Složení | Metrika | Hodnota | Medián | Počet buněk | Stav |",
        "| --- | --- | --- | ---: | ---: | ---: | --- |",
    ]
    for row in density:
        value = row.get("value") if row.get("value") is not None else row.get("median")
        lines.append(
            f"| {row.get('geographic_group')} | {row.get('composition')} | "
            f"{row.get('metric')} | {_fmt(value)} | {_fmt(row.get('median'))} | "
            f"{_fmt(row.get('cell_count'), 0)} | {row.get('status')} |"
        )
    lines += [
        "",
        "Hrubá síťová hustota, pokrytí mapovanou stopou a čistá hustota na parcelním proxy "
        "území mají odlišné jmenovatele a nejsou zaměnitelné. Pokrytí mapovanou stopou je "
        "sjednocení přijatých stop oříznutých hranicí obce (dissolved), ověřené v rozsahu "
        "0–100 %; surové součty objektů, překryvy, Plochy mimo hranici, chybějící a vyloučené "
        "stopy jsou vedeny odděleně a žádné známé mapované stopy znamenají nedostupnou hodnotu, "
        "nikoli nulu. Srovnání registrované a mapované stopy používá shodnou množinu "
        "odpovídajících záznamů. Proxy tvoří sjednocení zastavěných ploch a nádvoří (kategorie "
        "13), na kterých leží obytná stavba; nejde o plánovanou obytnou zónu, dostupný pozemek "
        "ani kapacitu. Nejednoznačné a nepřiřazené body a chybějící počty bytů jsou uvedeny "
        "samostatně. Hustota obyvatel se z registrovaných bytů neodvozuje.",
        "",
        "## Validace a omezení",
        "",
        f"- Stav validace: `{validation_status}`.",
    ]
    status_counts = Counter(item.get("status") for item in checks)
    lines.append(
        "- Kontroly: " + ", ".join(f"{key}={value}" for key, value in sorted(status_counts.items()))
    )
    lines.append(
        f"- Počet záznamů problémů: {len(validation.get('issues', []))}; zdroje: "
        f"{sum(1 for entry in source_entries.values() if entry.get('status') == 'available')} "
        f"dostupné, "
        f"{sum(1 for entry in source_entries.values() if entry.get('status') != 'available')} "
        "nedostupné či odmítnuté."
    )
    dates = validation.get("spatial_reference_dates", {})
    lines.append(
        "- Data zdrojů: "
        + "; ".join(
            f"{key}={value if value else 'neuvedeno'}"
            for key, value in sorted(dates.items())
        )
    )
    lines.append(
        "- Časová kompatibilita: rozdílná data zdrojů jsou ponechána jako podmíněná "
        "cross-vintage; neznámé datum není ověřená shoda a odvozené metrické ukazatele "
        "nejsou označeny jako same-date validované."
    )
    for limitation in validation.get("limitations", []):
        lines.append(f"- Omezení: `{limitation}`.")
    for issue in validation.get("issues", [])[:40]:
        lines.append(
            f"- Problém `{issue.get('check')}` ({issue.get('layer') or issue.get('source_id')}): "
            f"{issue.get('status')}; ovlivněno={issue.get('affected_count')}; "
            f"{issue.get('detail') or ''}"
        )
    if len(validation.get("issues", [])) > 40:
        lines.append("- Další problémy jsou v `validation.json` a `spatial_layer_validation.csv`.")
    lines += [
        "",
        "## Rozsah",
        "",
        "Výstup popisuje existující registrovanou a geometrickou strukturu. Neobsahuje územní "
        "plán, vymezené rozvojové plochy, záplavové nebo jiné překážkové vrstvy, odhad volných "
        "rozvojových pozemků, kapacitní modelování, srovnání poptávky s kapacitou, strategická "
        "doporučení ani webovou publikaci. Neobsahuje osobní údaje vlastníků.",
        "",
    ]
    (destination / "report.md").write_text("\n".join(lines), encoding="utf-8")


def _code_hashes():
    package = Path(__file__).parent
    files = [
        *package.rglob("*.py"),
        package / "schemas/cz-spatial-sources.json",
    ]
    return {
        path.relative_to(package).as_posix(): sha256(path)
        for path in sorted(set(files))
    }


def _runtime_versions():
    modules = [
        "municipal-development-framework",
        "duckdb",
        "polars",
        "PyYAML",
        "jsonschema",
        "pandas",
        "numpy",
        "geopandas",
        "shapely",
        "pyproj",
        "pyogrio",
        "pyarrow",
    ]
    result = {"python": platform.python_version()}
    for name in modules:
        try:
            result[name] = version(name)
        except Exception:  # pragma: no cover - runtime metadata fallback
            result[name] = None
    return result


def _coordinate_check(frames):
    entries = (
        list(frames.items())
        if isinstance(frames, dict)
        else [
            (item[0], item[1]) if isinstance(item, tuple) and len(item) == 2 else ("layer", item)
            for item in frames
        ]
    )
    finite = True
    plausible = True
    max_abs = 0.0
    layers = []
    errors = []
    for name, frame in entries:
        if frame is None or frame.empty:
            layers.append({"layer": name, "empty": True, "finite": True, "plausible": True})
            continue
        try:
            coords = shapely.get_coordinates(frame.geometry.to_numpy())
        except Exception as error:
            finite = False
            plausible = False
            message = f"{name}: coordinate extraction failed ({error.__class__.__name__})"
            errors.append(message)
            layers.append({"layer": name, "finite": False, "plausible": False})
            continue
        if coords.size == 0:
            finite = False
            plausible = False
            message = f"{name}: no coordinates available"
            errors.append(message)
            layers.append({"layer": name, "finite": False, "plausible": False})
            continue
        layer_finite = bool(np.isfinite(coords).all())
        if not layer_finite:
            finite = False
            plausible = False
            errors.append(f"{name}: non-finite coordinates")
            layers.append({"layer": name, "finite": False, "plausible": False})
            continue
        layer_max = float(np.max(np.abs(coords)))
        max_abs = max(max_abs, layer_max)
        try:
            summary = coordinate_extent(frame, name)
        except ValueError as error:
            plausible = False
            errors.append(str(error))
            layers.append(
                {
                    "layer": name,
                    "finite": True,
                    "plausible": False,
                    "max_abs": layer_max,
                    "error": str(error),
                }
            )
            continue
        layers.append(
            {
                "layer": name,
                "finite": True,
                "plausible": True,
                **summary,
            }
        )
    return {
        "finite": finite,
        "plausible": plausible,
        "max_abs": max_abs if max_abs else None,
        "layers": layers,
        "errors": errors,
    }


SPATIAL_LIMITATIONS = [
    "cadastral_land_category_is_registered_category_not_physical_land_cover_or_actual_land_use",
    "registered_category_does_not_establish_available_development_land",
    "no_ownership_title_or_easement_verification_no_private_owner_attributes",
    "registered_dwellings_are_not_occupied_dwellings_or_population",
    "missing_attributes_not_zero",
    "completion_year_not_technical_condition_or_renovation",
    "gross_grid_density_not_population_density",
    "morphological_core_peripheral_not_administrative_or_legal_centre",
    "net_residential_parcel_proxy_not_planning_land_or_available_land",
    "no_land_use_plan_no_constraint_overlays_no_capacity_no_web_publication",
]


def _geospatial_contract_payload(code, municipality):
    return {
        "contract_version": SPATIAL_OUTPUT_CONTRACT_VERSION,
        "analytical_contract_version": ANALYTICAL_CONTRACT_VERSION,
        "municipality": municipality,
        "crs": {
            "analysis": "EPSG:5514",
            "web_geojson": "OGC:CRS84 (EPSG:4326 longitude, latitude)",
            "transformation": "pyproj via GeoPandas to_crs; GeoJSON serialized canonically with normalized geometry",
        },
        "layers": {
            name: {
                **spec,
                "properties": GEOSPATIAL_PROPERTIES[name],
                "files": {"metric": f"{name}.parquet", "web": f"{name}.geojson"},
            }
            for name, spec in sorted(GEOSPATIAL_LAYERS.items())
        },
        "datasets": {
            name: {"file": name, "fields": fields} for name, fields in sorted(CSV_FIELDS.items())
        },
        "statuses": {
            "accepted": [STATUS_VALIDATED, STATUS_LIMITED],
            "non_authoritative": [STATUS_REJECTED, STATUS_UNAVAILABLE],
            "validation_status": {
                "complete": "All configured sources and checks passed without limitations.",
                "complete_with_limitations": "Usable results with explicit preserved issues, missing attributes, repairs, differing dates or partial source coverage.",
                "validation_failed": "Terminal identity failure; all findings rejected and unusable.",
            },
        },
        "consumption_contract": {
            "authoritative_statuses": [STATUS_VALIDATED, STATUS_LIMITED],
            "rule": "Consumers must ignore rejected/unavailable findings and values; bounded/limited values must stay limited.",
            "forbidden_interpretations": [
                "registered cadastral category as physical land cover or actual land use",
                "unbuilt, garden or agricultural parcel as available development land",
                "registered dwelling count as occupied dwellings or population",
                "missing attribute as zero",
                "morphological grid classification as legal/administrative centre or planning designation",
                "net residential parcel proxy as planning residential zone or available land",
            ],
        },
        "date_semantics": {
            "rule": "Each source retains its own validity/reference date; differing dates are documented and never presented as exact same-date observations. Aggregate ÚHDP comparison is computed only at the same cadastral reference date.",
            "required_metadata_fields": [
                "source_id",
                "url",
                "sha256",
                "dataset_reference_date",
                "version",
                "crs",
                "license",
            ],
        },
        "units_and_denominators": {
            "gross_grid_density": "recorded dwellings / gross configurable grid cell area; default 200 m cells (4 ha) are not clipped, eligible cells require configured minimum residential buildings and observed dwelling-count coverage",
            "grid_edge_cells": "edge_cell_share_pct and mean_cell_boundary_area_share_pct report gross cells partially outside the municipal boundary; gross denominator is not silently changed; clipped-area density is not substituted",
            "mapped_footprint_coverage": "dissolved union of accepted VFR footprints clipped to the municipal boundary / municipal boundary area, validated in [0,100]; distinct from raw per-object clipped/original sums, overlap, outside-boundary area and missing/excluded footprints",
            "registered_vs_mapped_footprint": "matched-record comparison only (same residential buildings with observed registered footprint and mapped clipped footprint); raw mapped object sum / registered sum is labelled non-comparable if unmatched or partial",
            "net_residential_density": "recorded dwellings / union area of built-up cadastral parcels (category 13) containing a residential building location; ambiguous or unmatched point-to-parcel joins and missing dwelling counts are counted separately; parcel proxy is not development capacity or planning land",
            "parcel_geometry_areas": "geometry_area_m2 and geometry_area_raw_sum_m2 are raw sums of parcel polygon areas (overlaps double counted); geometry_area_dissolved_m2 is the dissolved union area; boundary coverage uses dissolved footprint intersection; cross-district overlap is reported separately",
            "land_category_shares": "category registered area / complete municipality registered-area denominator; partial observed-area subtotals withhold shares and are labelled partial; geometry shares use mapped geometry denominator",
            "registered_area_coverage": "field-specific expected/observed cadastral district counts and coverage percentages; absent categories in a complete available inventory are observed zero, never used when a district/attribute layer is unavailable",
            "parcel_inventory_completeness": "raw original-inventory counts versus accepted post-quarantine counts are reported separately (raw_geometry_record_count, accepted_geometry_record_count, raw_attribute_record_count, accepted_attribute_record_count, inventory_status). Cross-district parcel geometry and attribute ID conflicts are decided on original source inventories before local geometry/membership/duplicate quarantine. Any quarantined/excluded record makes inventory_status partial: accepted counts/area subtotals are preserved with partial denominators, municipal shares are withheld, absent categories are not observed_absent, and ÚHDP matches are not verified.",
        },
        "temporal_contract": {
            "reference_date_semantics": "VFR validity date comes from header PlatnostDatK/ISUI and must match the selected archive date; Datum is a separate distribution timestamp; RÚIAN/cadastral dates come from Atom feeds; ÚHDP date comes from archive selection.",
            "row_fields": [
                "source_reference_dates",
                "temporal_compatibility",
                "reference_date",
            ],
            "statuses": [
                "same_reference_date",
                "mixed_reference_dates_conditional_cross_vintage",
                "unknown_reference_date",
                "not_applicable",
            ],
            "rules": "Differing dates must be explicitly labelled conditional cross-vintage and never presented as same-date validated claims; unknown dates are not verified matches; ÚHDP comparison requires identical cadastral/ÚHDP reference dates and complete compatible category domain; VFR-only register counts stay independently usable when historical VFR differs from current boundary/parcels.",
            "evidence_rules": "Each finding cites the source dependency and date(s) for its field, not a substitute RÚIAN date for VFR or parcel fields.",
        },
        "layer_usability_contract": {
            "required_metadata_per_layer": [
                "source_id",
                "reference_date",
                "source_reference_dates",
                "temporal_compatibility",
                "status",
            ],
            "missing_layer_semantics": "A missing/unavailable family or layer is never equivalent to an empty layer or zero observations; consumers must check source_coverage.csv, validation.json and layer status/reference metadata before overlays.",
            "geometry_statuses": [
                "verified_polygon",
                "repaired_footprint",
                "footprint_missing",
                "curved_footprint_excluded",
                "invalid_footprint_excluded",
                "unsupported_footprint_excluded",
                "outside_boundary_excluded",
            ],
            "repair_and_quarantine": "Repairs use documented make_valid with original/repaired areas as diagnostics only; rejected/unrepairable/duplicate records are excluded before analysis and never published as validated geometry; final geometry/ID postconditions are enforced.",
            "temporal_metadata_required": "Downstream overlays must preserve source_reference_dates/temporal_compatibility and may not treat mixed/unknown dates as exact same-date observations.",
        },
        "density_configuration": {
            "defaults": dict(DEFAULT_DENSITY_SETTINGS),
            "validation": "grid_size_m > 0; grid_min_buildings integer >= 1; coverage/family/dominant-share thresholds in (0,1]; core density threshold > 0; effective settings are recorded in parameters.json and analytical identity.",
            "morphological_core": "Objective configurable density threshold screening class, not administrative/legal centre; multiple or no core cells are allowed.",
        },
        "source_contract": {
            "VFR": {
                "supported_versions": ["3.1"],
                "supported_record_type": ["Platne"],
                "supported_batch_type": ["Plna"],
                "required_validity_field": "PlatnostDatK/ISUI",
                "file_type": {"OB_UKSH": "building register", "ST_UCIS": "code lists"},
                "distribution_timestamp_field": "Datum",
            },
            "land_type_codebook": "SC_D_POZEMKU active rows with validity dates and expired-code preservation",
            "UHDP": "same-date comparison only when cadastral and archive dates match",
        },
        "composition_integration": {
            "status": "designed_not_enabled",
            "target_phase": "8D",
            "note": "Layers, normalized tables, field/layer-level status, provenance, coverage and temporal metadata are versioned for future planning/constraint/capacity composition; spatial domain composition is not implemented in phase 8A.",
        },
        "scope_restrictions": [
            "no_land_use_plan_acquisition_or_interpretation",
            "no_development_area_inventory",
            "no_flood_soil_or_other_constraint_overlay",
            "no_available_development_land_estimate",
            "no_future_residential_capacity_or_housing_demand_comparison",
            "no_web_publication",
        ],
    }


def _terminal_failure_outputs(
    *,
    out,
    code,
    municipality,
    snapshot_date,
    all_specs,
    records,
    failures,
    status_overrides,
    extras,
    invocation,
    issue,
    density_settings=None,
):
    settings = _density_settings(density_settings)
    entries, source_state, coverage_rows = _build_sources_outputs(
        code, all_specs, records, failures, status_overrides, extras
    )
    parameters_identity = {
        "municipality": {
            key: municipality.get(key) for key in MUNICIPALITY_FIELDS
        },
        "requested_snapshot": snapshot_date.isoformat() if snapshot_date else None,
        "terminal_failure": issue.get("detail") or "ruian_source_unavailable",
        "settings": {
            **settings,
            "sliver_m2": SLIVER_M2,
            "boundary_tolerance_m2": BOUNDARY_TOLERANCE_M2,
            "min_plausible_completion_year": MIN_PLAUSIBLE_COMPLETION_YEAR,
            "max_plausible_completion_year": MAX_PLAUSIBLE_COMPLETION_YEAR,
        },
        "source_state": source_state,
    }
    identity_inputs = {
        "parameters": parameters_identity,
        "code": _code_hashes(),
        "runtime": _runtime_versions(),
        "contract": {
            "analytical_contract_version": ANALYTICAL_CONTRACT_VERSION,
            "spatial_output_contract_version": SPATIAL_OUTPUT_CONTRACT_VERSION,
        },
    }
    digest = hashlib.sha256(
        json.dumps(_json_ready(identity_inputs), sort_keys=True).encode("utf-8")
    ).hexdigest()
    destination = Path(out) / OUTPUT_DIRECTORY / digest
    destination.mkdir(parents=True, exist_ok=True)
    for name, fields in CSV_FIELDS.items():
        _write_csv(destination / name, [], fields)
    for layer_name, properties in GEOSPATIAL_PROPERTIES.items():
        frame = gpd.GeoDataFrame(
            {column: pd.Series(dtype=object) for column in properties},
            geometry=gpd.GeoSeries([], crs=METRIC_CRS),
            crs=METRIC_CRS,
        )
        _write_geospatial(destination, layer_name, frame, properties)
    limitations = sorted(set([*SPATIAL_LIMITATIONS, "terminal_validation_failure"]))
    issue_norm = _normalise_issue(issue, code)
    validation = {
        "status": "validation_failed",
        "municipality": municipality,
        "spatial_reference_dates": {},
        "vintage_compatibility": {
            "status": "unavailable_terminal_failure",
            "distinct_dates": [],
        },
        "issues": [issue_norm],
        "limitations": limitations,
        "checks_summary": {"rejected": 1},
        "source_coverage": {
            "available": sum(entry.get("status") == "available" for entry in entries.values()),
            "unavailable_or_rejected": sum(
                entry.get("status") != "available" for entry in entries.values()
            ),
            "entries": coverage_rows,
        },
        "consumption_contract": {
            "authoritative_statuses": [STATUS_VALIDATED, STATUS_LIMITED],
            "rule": "Terminal validation failure: every finding is rejected and unusable.",
        },
        "publication_approval": "pending",
        "web_publication": "not_implemented",
    }
    evidence = {
        "municipality": municipality,
        "status": "validation_failed",
        "findings": [
            {
                "id": "SPATIAL-TERRITORY-STATUS",
                "kind": "validation_check",
                "status": STATUS_REJECTED,
                "value": None,
                "dataset": "validation.json",
                "row_key": "terminal_failure",
                "field": "territorial_identity",
                "unit": None,
                "denominator": None,
                "source_ids": sorted(
                    name for name, entry in entries.items() if entry.get("status") == "available"
                ),
                "reference_date": None,
                "spatial_reference": f"municipality:{code}",
                "definition": "Terminal validation failure",
                "reason": issue.get("detail"),
            }
        ],
        "definitions": {},
        "consumption_contract": validation["consumption_contract"],
        "assumptions": [],
        "limitations": limitations,
    }
    parameters = {
        "municipality": municipality,
        "requested_snapshot": snapshot_date.isoformat() if snapshot_date else None,
        "terminal_failure": issue_norm,
        "settings": parameters_identity["settings"],
        "source_state": source_state,
        "limitations": limitations,
        "output_contract_version": SPATIAL_OUTPUT_CONTRACT_VERSION,
    }
    _write_json(
        destination / "sources.json",
        {
            "verified_objects": {
                name: entry
                for name, entry in entries.items()
                if entry.get("status") == "available"
            },
            "rejected_or_unavailable": {
                name: entry
                for name, entry in entries.items()
                if entry.get("status") != "available"
            },
            "source_state": source_state,
        },
    )
    _write_json(destination / "validation.json", validation)
    _write_json(destination / "evidence.json", evidence)
    _write_json(destination / "parameters.json", parameters)
    identity = {**identity_inputs, "analytical_fingerprint": digest}
    _write_json(destination / "run_identity.json", identity)
    _write_json(
        destination / "geospatial_contract.json",
        _geospatial_contract_payload(code, municipality),
    )
    (destination / "report.md").write_text(
        f"# Stávající územní a sídelní struktura – {municipality.get('name') or code} ({code})\n\n"
        "Stav validace: `validation_failed`. Územní identitu nebylo možné ověřit z RÚIAN; "
        "všechny výsledky jsou odmítnuty a nepoužitelné. Podrobnosti jsou ve `validation.json` "
        "a `sources.json`.\n",
        encoding="utf-8",
    )
    execution = {
        "analytical_fingerprint": digest,
        "executed_at": datetime.now(UTC).isoformat(),
        "invocation": invocation,
        "source_acquisition": {
            "records": records,
            "failures": failures,
            "status_overrides": status_overrides,
        },
    }
    _write_json(destination / EXECUTION_METADATA_FILE, execution)
    checkpoint_path = Path(out) / "checkpoint.json"
    files = {path.name: sha256(path) for path in sorted(destination.iterdir()) if path.is_file()}
    checkpoint = {
        "state": "validation_failed",
        "fingerprint": digest,
        "validation_status": "validation_failed",
        "analytical_fingerprint": digest,
        "artifact_fingerprint": artifact_fingerprint(files),
        "result_directory": f"{OUTPUT_DIRECTORY}/{digest}",
        "analytical_files": {
            name: files[name] for name in sorted(ANALYTICAL_OUTPUT_FILES) if name in files
        },
        "execution_metadata_file": EXECUTION_METADATA_FILE,
        "files": files,
    }
    write_json(checkpoint_path, checkpoint)
    return checkpoint


def _logical_vfr_failure_specs():
    specs = {}
    for name, key, url in (
        ("vfr_buildings", "vfr_buildings", "https://services.cuzk.gov.cz/vfr/"),
        ("vfr_codelists", "vfr_codelists", "https://services.cuzk.gov.cz/vfr/"),
        ("uhdp", "uhdp", "https://services.cuzk.cz/sestavy/UHDP/"),
    ):
        spec = json.loads(json.dumps(spatial_sources.catalogue()[key]))
        spec["url"] = url
        spec["reference_period"] = "unavailable"
        specs[name] = spec
    return specs


def _extras_for_atom(metadata, version_label):
    if not metadata:
        return {}
    return {
        "dataset_reference_date": metadata.get("updated_date"),
        "release_timestamp": metadata.get("updated"),
        "version": version_label,
        "metadata_title": metadata.get("title"),
        "metadata_rights": metadata.get("rights"),
        "metadata_crs_term": metadata.get("crs_term"),
        "metadata_entry_length": metadata.get("entry_length"),
    }


def run(
    query,
    *,
    district=None,
    snapshot=None,
    out=Path("runs/spatial"),
    cache=Path(".municipal-cache/cz-spatial"),
    offline=False,
    refresh=False,
    grid_size_m=None,
    grid_min_buildings=None,
    grid_min_dwelling_coverage=None,
    grid_family_threshold=None,
    core_density_threshold=None,
    dominant_settlement_share=None,
):
    if offline and refresh:
        raise ValueError("--offline and --refresh are mutually exclusive")
    density_settings = _density_settings(
        {
            "grid_size_m": grid_size_m,
            "grid_min_buildings": grid_min_buildings,
            "grid_min_dwelling_coverage": grid_min_dwelling_coverage,
            "grid_family_threshold": grid_family_threshold,
            "core_density_threshold": core_density_threshold,
            "dominant_settlement_share": dominant_settlement_share,
        }
    )
    snapshot_date = None
    if snapshot is not None:
        snapshot_date = snapshot if isinstance(snapshot, date) else date.fromisoformat(str(snapshot))
    out, cache = Path(out), Path(cache)
    invocation = {
        "query": query,
        "district": district,
        "snapshot": snapshot_date.isoformat() if snapshot_date else None,
        "out": str(out),
        "cache": str(cache),
        "offline": bool(offline),
        "refresh": bool(refresh),
        "density_settings": density_settings,
    }
    issues = []
    all_specs = {}
    records = {}
    failures = {}
    status_overrides = {}
    extras = {}

    # 1. Official municipality resolution reference.
    territory_spec = spatial_sources.source_spec("territories")
    all_specs["territories"] = territory_spec
    try:
        municipality, territory_record, territory_path, territory_failure = (
            _resolve_municipality(query, district, cache, offline, refresh)
        )
    except ValueError as error:
        write_json(
            out / "checkpoint.json",
            {"state": "municipality_identification_blocked", "error": str(error)},
        )
        raise
    code = str(municipality["code"])
    if territory_record is not None:
        records["territories"] = territory_record
    else:
        failures["territories"] = territory_failure or {
            "reason_class": "source_unavailable",
            "message": "territory reference unavailable",
        }
        _add_issue(
            issues,
            code,
            "territory_reference_unavailable",
            layer="territories",
            source_id="territories",
            status=STATUS_LIMITED,
            detail=failures["territories"].get("reason_class"),
        )

    # 2. RÚIAN municipality archive: required territorial identity.
    ruian_info, ruian_specs, ruian_records, ruian_failures = _load_ruian(
        code, cache, offline, refresh, issues
    )
    all_specs.update(ruian_specs)
    records.update(ruian_records)
    failures.update(ruian_failures)
    if ruian_info is None:
        reason = ruian_failures.get(f"ruian_{code}", {}).get("reason_class", "source_unavailable")
        issue = {
            "municipality_code": code,
            "check": "ruian_source_rejected",
            "layer": f"ruian_{code}",
            "source_id": f"ruian_{code}",
            "status": STATUS_REJECTED,
            "detail": reason,
        }
        _add_issue(
            issues,
            code,
            "ruian_source_rejected",
            layer=f"ruian_{code}",
            source_id=f"ruian_{code}",
            status=STATUS_REJECTED,
            detail=reason,
        )
        _terminal_failure_outputs(
            out=out,
            code=code,
            municipality=municipality,
            snapshot_date=snapshot_date,
            all_specs=all_specs,
            records=records,
            failures=failures,
            status_overrides=status_overrides,
            extras=extras,
            invocation=invocation,
            issue=issue,
            density_settings=density_settings,
        )
        raise ValueError(
            "Spatial analysis validation failed: RÚIAN municipality archive unavailable or invalid"
        )
    boundary = ruian_info["boundary"]
    cadastral = ruian_info["cadastral"]
    settlements = ruian_info["settlements"]
    points_raw = ruian_info["points"]
    metadata_ruian = ruian_info["metadata"]
    ruian_reference_date = ruian_info["reference_date"]
    ruian_coordinate_check = _coordinate_check(
        {
            "OBEC_P": gpd.GeoDataFrame(geometry=[boundary], crs=METRIC_CRS),
            "KATUZE_P": cadastral,
            "ZSJ_P": settlements,
            "CO_B": points_raw["CO_B"],
            "ADRM_B": points_raw["ADRM_B"],
            "SO_B": points_raw["SO_B"],
        }
    )
    if not ruian_coordinate_check["finite"] or not ruian_coordinate_check["plausible"]:
        issue = {
            "municipality_code": code,
            "check": "ruian_coordinates_implausible",
            "layer": f"ruian_{code}",
            "source_id": f"ruian_{code}",
            "status": STATUS_REJECTED,
            "affected_count": len(ruian_coordinate_check["errors"]),
            "detail": "coordinate_extent_invalid",
            "layers": [
                item.get("layer")
                for item in ruian_coordinate_check["layers"]
                if not item.get("plausible", True) or not item.get("finite", True)
            ],
        }
        _add_issue(
            issues,
            code,
            issue["check"],
            layer=issue["layer"],
            source_id=issue["source_id"],
            status=STATUS_REJECTED,
            affected_count=issue["affected_count"],
            detail=issue["detail"],
            layers=issue["layers"],
        )
        _terminal_failure_outputs(
            out=out,
            code=code,
            municipality=municipality,
            snapshot_date=snapshot_date,
            all_specs=all_specs,
            records=records,
            failures=failures,
            status_overrides=status_overrides,
            extras=extras,
            invocation=invocation,
            issue=issue,
            density_settings=density_settings,
        )
        raise ValueError(
            "Spatial analysis validation failed: RÚIAN coordinates implausible or non-finite"
        )
    if metadata_ruian is None:
        reason = failures.get(f"ruian_metadata_{code}", {}).get("reason_class", "source_unavailable")
        _add_issue(
            issues,
            code,
            "ruian_metadata_unavailable",
            layer=f"ruian_metadata_{code}",
            source_id=f"ruian_metadata_{code}",
            status=STATUS_LIMITED,
            detail=reason,
        )
    if not municipality.get("name"):
        try:
            from municipal_framework.spatial_layers import shp_member

            ruian_path = cache / "sha256" / records[f"ruian_{code}"]["sha256"]
            names = shp_member(ruian_path, code, "OBEC_P", ["KOD", "NAZEV"])
            if not names.empty:
                municipality = {**municipality, "name": str(names["NAZEV"].iloc[0])}
        except (KeyError, OSError, ValueError):
            pass
    points, outside_points = _filter_points_to_boundary(boundary, points_raw, issues, code)

    # 3. Official land-type code list.
    land_spec = spatial_sources.source_spec("land_type_codelist")
    all_specs["land_type_codelist"] = land_spec
    lpaths, lrecords, lfails = spatial_sources.acquire_sources(
        {"land_type_codelist": land_spec}, cache, offline=offline, refresh=refresh
    )
    records.update(lrecords)
    failures.update(lfails)
    codelist = None
    if "land_type_codelist" in lpaths:
        try:
            codelist = spatial_sources.land_type_codelist(lpaths["land_type_codelist"])
        except (ValueError, OSError, KeyError) as error:
            status_overrides["land_type_codelist"] = {"reason_class": "source_invalid"}
            _add_issue(
                issues,
                code,
                "land_type_codelist_rejected",
                layer="land_type_codelist",
                source_id="land_type_codelist",
                status=STATUS_LIMITED,
                detail=error.__class__.__name__,
            )
    else:
        _add_issue(
            issues,
            code,
            "land_type_codelist_unavailable",
            layer="land_type_codelist",
            source_id="land_type_codelist",
            status=STATUS_LIMITED,
            detail=lfails.get("land_type_codelist", {}).get("reason_class", "source_unavailable"),
        )

    # 4. Cadastral district archives from RÚIAN enumeration.
    cadastral_codes = sorted(str(value) for value in cadastral["KOD"].tolist())
    cad_specs, cad_paths, cad_records, cad_failures = _load_cadastres(
        code, cadastral, cache, offline, refresh, issues
    )
    all_specs.update(cad_specs)
    records.update(cad_records)
    failures.update(cad_failures)
    metadata_by_district = _cadastre_metadata_map(cadastral_codes, cad_paths)

    # 5. VFR discovery and acquisition.
    vfr_selected = None
    vfr_buildings_name = None
    vfr_codelist_name = None
    vfr_reference_date = None
    vfr_codelist_reference_date = None
    vfr_building_header = None
    vfr_codelist_header = None
    vfr_building_contract = None
    vfr_codelist_contract = None
    vfr_prepared = None
    vfr_available = False
    try:
        vfr_selected = spatial_sources.discover_vfr(
            code, cache=cache, snapshot=snapshot_date, offline=offline, refresh=refresh
        )
        vfr_specs = spatial_sources.vfr_sources(code, vfr_selected)
        all_specs.update(vfr_specs)
        vpaths, vrecords, vfails = spatial_sources.acquire_sources(
            vfr_specs, cache, offline=offline, refresh=refresh
        )
        records.update(vrecords)
        failures.update(vfails)
        bstamp = vfr_selected["building_date"]
        cstamp = vfr_selected["codelist_date"]
        vfr_buildings_name = f"vfr_buildings_{code}_{bstamp}"
        vfr_codelist_name = f"vfr_codelists_{cstamp}"
        vfr_reference_date = f"{bstamp[:4]}-{bstamp[4:6]}-{bstamp[6:]}"
        vfr_codelist_reference_date = f"{cstamp[:4]}-{cstamp[4:6]}-{cstamp[6:]}"
        if vfr_buildings_name not in vpaths:
            _add_issue(
                issues,
                code,
                "vfr_source_unavailable",
                layer="vfr_buildings",
                source_id=vfr_buildings_name,
                status=STATUS_UNAVAILABLE,
                detail=vfails.get(vfr_buildings_name, {}).get("reason_class", "source_unavailable"),
            )
        if vfr_codelist_name not in vpaths:
            _add_issue(
                issues,
                code,
                "vfr_codelist_unavailable",
                layer="vfr_codelist",
                source_id=vfr_codelist_name,
                status=STATUS_UNAVAILABLE,
                detail=vfails.get(vfr_codelist_name, {}).get("reason_class", "source_unavailable"),
            )
        if vfr_buildings_name in vpaths and vfr_codelist_name in vpaths:
            building_ok = True
            try:
                vfr_building_header = spatial_sources.vfr_header(vpaths[vfr_buildings_name])
                vfr_building_contract = spatial_sources.validate_vfr_header_contract(
                    vfr_building_header,
                    expected_type="OB_UKSH",
                    expected_date=vfr_reference_date,
                    code=code,
                )
                vfr_reference_date = vfr_building_contract["validity_date"]
            except (
                ValueError,
                OSError,
                KeyError,
                BadZipFile,
                ParseError,
                AttributeError,
            ) as error:
                building_ok = False
                vfr_reference_date = None
                status_overrides[vfr_buildings_name] = {"reason_class": "source_invalid"}
                _add_issue(
                    issues,
                    code,
                    "vfr_header_rejected",
                    layer="vfr_buildings",
                    source_id=vfr_buildings_name,
                    status=STATUS_REJECTED,
                    detail=error.__class__.__name__,
                )
            codes_ok = True
            vfr_code_map = None
            if building_ok:
                try:
                    vfr_codelist_header = spatial_sources.vfr_header(
                        vpaths[vfr_codelist_name]
                    )
                    vfr_codelist_contract = (
                        spatial_sources.validate_vfr_header_contract(
                            vfr_codelist_header,
                            expected_type="ST_UCIS",
                            expected_date=vfr_codelist_reference_date,
                        )
                    )
                    vfr_codelist_reference_date = vfr_codelist_contract["validity_date"]
                    if (
                        vfr_reference_date
                        and vfr_codelist_reference_date
                        and vfr_codelist_reference_date > vfr_reference_date
                    ):
                        raise ValueError(
                            "VFR codelist validity date follows building snapshot date"
                        )
                    vfr_code_map = housing_quality.vfr_codes(vpaths[vfr_codelist_name])
                    spatial_sources.validate_vfr_codes(vfr_code_map)
                except (
                    ValueError,
                    OSError,
                    KeyError,
                    BadZipFile,
                    ParseError,
                    AttributeError,
                ) as error:
                    codes_ok = False
                    vfr_codelist_reference_date = None
                    status_overrides[vfr_codelist_name] = {
                        "reason_class": "source_invalid"
                    }
                    _add_issue(
                        issues,
                        code,
                        "vfr_codelist_rejected",
                        layer="vfr_codelist",
                        source_id=vfr_codelist_name,
                        status=STATUS_REJECTED,
                        detail=error.__class__.__name__,
                    )
            if building_ok and codes_ok:
                try:
                    vfr_raw_buildings = housing_quality.vfr_buildings(
                        vpaths[vfr_buildings_name],
                        vfr_code_map,
                        geometry=True,
                        repair=True,
                        quarantine=True,
                        issues=issues,
                    )
                    vfr_prepared = _prepare_vfr(
                        code,
                        vfr_raw_buildings,
                        boundary,
                        points,
                        issues,
                        source_id=vfr_buildings_name,
                        ruian_reference_date=ruian_reference_date,
                        vfr_reference_date=vfr_reference_date,
                        validate_coordinates=True,
                    )
                    if vfr_prepared["reject_family"]:
                        status_overrides[vfr_buildings_name] = {
                            "reason_class": "source_invalid"
                        }
                        _add_issue(
                            issues,
                            code,
                            "vfr_source_rejected",
                            layer="vfr_buildings",
                            source_id=vfr_buildings_name,
                            status=STATUS_REJECTED,
                            detail="all_building_points_outside_boundary",
                        )
                        vfr_prepared = None
                        vfr_available = False
                    else:
                        vfr_available = True
                except (
                    ValueError,
                    OSError,
                    KeyError,
                    BadZipFile,
                    ParseError,
                    AttributeError,
                ) as error:
                    status_overrides[vfr_buildings_name] = {"reason_class": "source_invalid"}
                    message = str(error)
                    _add_issue(
                        issues,
                        code,
                        "vfr_source_rejected",
                        layer="vfr_buildings",
                        source_id=vfr_buildings_name,
                        status=STATUS_REJECTED,
                        detail="coordinate_extent_invalid"
                        if any(
                            token in message
                            for token in (
                                "implausible",
                                "non-finite",
                                "transformed extent",
                                "coordinate",
                            )
                        )
                        else error.__class__.__name__,
                    )
                    vfr_prepared = None
                    vfr_available = False
    except (spatial_sources.DiscoveryError, ValueError, OSError, ParseError) as error:
        logical = _logical_vfr_failure_specs()
        for name in ("vfr_buildings", "vfr_codelists"):
            all_specs[name] = logical[name]
            failures[name] = {"reason_class": "discovery_failed", "message": str(error)}
        _add_issue(
            issues,
            code,
            "vfr_discovery_failed",
            layer="vfr_buildings",
            source_id="vfr_buildings",
            status=STATUS_UNAVAILABLE,
            detail="discovery_failed",
        )

    # 6. ÚHDP discovery and acquisition.
    uhdp_selected = None
    uhdp_date = None
    uhdp_rows = {}
    uhdp_available = False
    try:
        uhdp_selected = spatial_sources.discover_uhdp(
            cache=cache, snapshot=snapshot_date, offline=offline, refresh=refresh
        )
        uhdp_specs = spatial_sources.uhdp_sources(uhdp_selected)
        all_specs.update(uhdp_specs)
        upaths, urecords, ufails = spatial_sources.acquire_sources(
            uhdp_specs, cache, offline=offline, refresh=refresh
        )
        records.update(urecords)
        failures.update(ufails)
        ustamp = uhdp_selected["date"]
        uhdp_date = f"{ustamp[:4]}-{ustamp[4:6]}-{ustamp[6:]}"
        uhdp_name = f"uhdp_{ustamp}"
        if uhdp_name not in upaths:
            _add_issue(
                issues,
                code,
                "uhdp_source_unavailable",
                layer="uhdp",
                source_id=uhdp_name,
                status=STATUS_UNAVAILABLE,
                detail=ufails.get(uhdp_name, {}).get("reason_class", "source_unavailable"),
            )
        else:
            try:
                parsed_uhdp = spatial_sources.uhdp_archive(
                    upaths[uhdp_name], cadastral_codes
                )
                uhdp_rows = parsed_uhdp["rows"]
                uhdp_available = True
                for item in parsed_uhdp["issues"]:
                    _add_issue(
                        issues,
                        code,
                        item.get("check", "uhdp_validation_issue"),
                        layer="uhdp",
                        source_id=uhdp_name,
                        status=STATUS_REJECTED
                        if item.get("status") == "rejected"
                        else STATUS_LIMITED,
                        affected_count=1,
                        detail=item.get("reason"),
                        cadastral_code=item.get("cadastral_code"),
                    )
            except (
                ValueError,
                OSError,
                KeyError,
                BadZipFile,
                csv.Error,
                ParseError,
                AttributeError,
            ) as error:
                status_overrides[uhdp_name] = {"reason_class": "source_invalid"}
                _add_issue(
                    issues,
                    code,
                    "uhdp_source_rejected",
                    layer="uhdp",
                    source_id=uhdp_name,
                    status=STATUS_REJECTED,
                    detail=error.__class__.__name__,
                )
                uhdp_available = False
                uhdp_rows = {}
    except (spatial_sources.DiscoveryError, ValueError, OSError, ParseError) as error:
        logical = _logical_vfr_failure_specs()
        all_specs["uhdp"] = logical["uhdp"]
        failures["uhdp"] = {"reason_class": "discovery_failed", "message": str(error)}
        _add_issue(
            issues,
            code,
            "uhdp_discovery_failed",
            layer="uhdp",
            source_id="uhdp",
            status=STATUS_UNAVAILABLE,
            detail="discovery_failed",
        )

    # 7. Parse cadastral geometry and attributes (preserving per-district isolation).
    cadastral_reference_dates = {
        district_code: (metadata_by_district.get(district_code) or {}).get(
            "updated_date"
        )
        for district_code in cadastral_codes
    }
    parcels, audit_map, attrs_by_district, attrs_status = _process_cadastres(
        code,
        cadastral,
        cad_paths,
        codelist,
        metadata_by_district,
        issues,
        validate_coordinates=True,
    )
    for district_code, audit in sorted(audit_map.items()):
        zip_name = f"cadastre_{district_code}"
        if zip_name in records and (
            audit.get("status") == "rejected"
            or attrs_status.get(district_code) == "rejected"
        ):
            status_overrides[zip_name] = {"reason_class": "source_invalid"}

    # 8. Normalized source metadata and analytical identity.
    if metadata_ruian:
        for name in (f"ruian_{code}", f"ruian_metadata_{code}"):
            extras[name] = _extras_for_atom(metadata_ruian, "RÚIAN municipal SHP / Atom feed")
    for district_code, metadata in metadata_by_district.items():
        if metadata:
            for name in (
                f"cadastre_{district_code}",
                f"cadastre_metadata_{district_code}",
            ):
                extras[name] = _extras_for_atom(
                    metadata, "cadastral SHP / Atom feed"
                )
    if vfr_buildings_name:
        if vfr_building_header:
            extras[vfr_buildings_name] = {
                "dataset_reference_date": (
                    vfr_building_contract["validity_date"]
                    if vfr_building_contract
                    else None
                ),
                "archive_selection_date": vfr_reference_date,
                "distribution_timestamp": (
                    vfr_building_contract["distribution_timestamp"]
                    if vfr_building_contract
                    else vfr_building_header.get("Datum")
                ),
                "validity_timestamp": vfr_building_header.get("ISUI"),
                "version": (
                    f"VFR {vfr_building_header.get('VerzeVFR')} "
                    f"{vfr_building_header.get('TypZaznamu')}/"
                    f"{vfr_building_header.get('TypDavky')}/"
                    f"{vfr_building_header.get('TypSouboru')}"
                ),
            }
        elif vfr_selected:
            extras[vfr_buildings_name] = {
                "dataset_reference_date": None,
                "archive_selection_date": vfr_reference_date,
                "version": "VFR monthly archive (header or contract unavailable)",
            }
    if vfr_codelist_name:
        if vfr_codelist_header:
            extras[vfr_codelist_name] = {
                "dataset_reference_date": (
                    vfr_codelist_contract["validity_date"]
                    if vfr_codelist_contract
                    else None
                ),
                "archive_selection_date": vfr_codelist_reference_date,
                "distribution_timestamp": (
                    vfr_codelist_contract["distribution_timestamp"]
                    if vfr_codelist_contract
                    else vfr_codelist_header.get("Datum")
                ),
                "validity_timestamp": vfr_codelist_header.get("ISUI"),
                "version": (
                    f"VFR codelists {vfr_codelist_header.get('VerzeVFR')} "
                    f"{vfr_codelist_header.get('TypZaznamu')}/"
                    f"{vfr_codelist_header.get('TypDavky')}/"
                    f"{vfr_codelist_header.get('TypSouboru')}"
                ),
            }
        elif vfr_selected:
            extras[vfr_codelist_name] = {
                "dataset_reference_date": None,
                "archive_selection_date": vfr_codelist_reference_date,
                "version": "VFR codelist monthly archive (header or contract unavailable)",
            }
    if uhdp_selected and uhdp_date:
        stamp = uhdp_selected["date"]
        extras[f"uhdp_{stamp}"] = {
            "dataset_reference_date": uhdp_date,
            "version": f"UHDP-{stamp}",
        }
    if codelist is not None:
        active_valid_from = sorted(
            item.get("valid_from")
            for item in codelist["items"].values()
            if item.get("valid_from")
        )
        extras["land_type_codelist"] = {
            "dataset_reference_date": None,
            "validity_from": active_valid_from[0] if active_valid_from else None,
            "validity_to": None,
            "version": f"{codelist.get('id')} status={codelist.get('status')}",
            "codelist_codes": {
                code_value: item["name"]
                for code_value, item in codelist["items"].items()
            },
            "codelist_code_versions": codelist.get("code_versions"),
        }
    entries, source_state, coverage_rows = _build_sources_outputs(
        code, all_specs, records, failures, status_overrides, extras
    )
    source_reference_dates = {"ruian": ruian_reference_date}
    for district_code in cadastral_codes:
        metadata = metadata_by_district.get(district_code) or {}
        source_reference_dates[f"cadastre_{district_code}"] = metadata.get("updated_date")
    source_reference_dates["vfr"] = vfr_reference_date
    source_reference_dates["uhdp"] = uhdp_date
    parameters_identity = {
        "municipality": {key: municipality.get(key) for key in MUNICIPALITY_FIELDS},
        "requested_snapshot": snapshot_date.isoformat() if snapshot_date else None,
        "settings": {
            **density_settings,
            "sliver_m2": SLIVER_M2,
            "boundary_tolerance_m2": BOUNDARY_TOLERANCE_M2,
            "min_plausible_completion_year": MIN_PLAUSIBLE_COMPLETION_YEAR,
            "max_plausible_completion_year": MAX_PLAUSIBLE_COMPLETION_YEAR,
            "parcel_size_bands": [
                {"field": field, "lower_m2": low, "upper_m2": None if high == float("inf") else high}
                for field, low, high in PARCEL_SIZE_BANDS
            ],
            "land_groups": LAND_GROUPS,
        },
        "source_state": source_state,
    }
    identity_inputs = {
        "parameters": parameters_identity,
        "code": _code_hashes(),
        "runtime": _runtime_versions(),
        "contract": {
            "analytical_contract_version": ANALYTICAL_CONTRACT_VERSION,
            "spatial_output_contract_version": SPATIAL_OUTPUT_CONTRACT_VERSION,
        },
    }
    digest = hashlib.sha256(
        json.dumps(_json_ready(identity_inputs), sort_keys=True).encode("utf-8")
    ).hexdigest()
    destination = out / OUTPUT_DIRECTORY / digest
    checkpoint_path = out / "checkpoint.json"
    execution = {
        "analytical_fingerprint": digest,
        "executed_at": datetime.now(UTC).isoformat(),
        "invocation": invocation,
        "source_acquisition": {
            "records": records,
            "failures": failures,
            "parse_rejections": status_overrides,
            "vfr_discovery": {
                "selected": vfr_selected,
                "raw_error": failures.get("vfr_buildings", {}).get("message"),
            },
            "uhdp_discovery": {
                "selected": uhdp_selected,
                "raw_error": failures.get("uhdp", {}).get("message"),
            },
        },
    }
    if checkpoint_path.exists():
        try:
            checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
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
            checkpoint.get("state") in RESOLUTION_STATUSES
            and checkpoint.get("validation_status") == checkpoint.get("state")
            and checkpoint.get("fingerprint") == digest
            and set(analytical) == ANALYTICAL_OUTPUT_FILES
            and actual_files == expected_files
            and validation_path.is_file()
            and json.loads(validation_path.read_text(encoding="utf-8")).get("status")
            == checkpoint.get("state")
            and all(
                (destination / name).is_file()
                and sha256(destination / name) == expected
                for name, expected in analytical.items()
            )
        ):
            _write_json(destination / EXECUTION_METADATA_FILE, execution)
            files = {
                path.name: sha256(path)
                for path in sorted(destination.iterdir())
                if path.is_file()
            }
            checkpoint["files"] = files
            checkpoint["artifact_fingerprint"] = artifact_fingerprint(files)
            write_json(checkpoint_path, checkpoint)
            return checkpoint, True
    if destination.is_dir():
        allowed = ANALYTICAL_OUTPUT_FILES | {EXECUTION_METADATA_FILE}
        for existing in destination.iterdir():
            if existing.is_file() and existing.name not in allowed:
                existing.unlink()

    # 9. Spatial calculations.
    parcel_rows = _build_parcel_statistics_rows(
        code,
        cadastral,
        cadastral_codes,
        {
            str(row.KOD): row.NAZEV for row in cadastral.itertuples(index=False)
        },
        audit_map,
        attrs_by_district,
        attrs_status,
        parcels,
        metadata_by_district,
        issues,
        ruian_reference_date=ruian_reference_date,
    )
    land_rows, _by_district_rows = _build_land_category_rows(
        code,
        cadastral_codes,
        {str(row.KOD): row.NAZEV for row in cadastral.itertuples(index=False)},
        attrs_by_district,
        attrs_status,
        parcels,
        codelist,
        metadata_by_district,
        uhdp_rows,
        uhdp_date,
        uhdp_available,
        issues,
        audit_map=audit_map,
    )
    cadastral_rows, cadastral_names = _build_cadastral_rows(
        code,
        municipality.get("name") or "",
        boundary,
        cadastral,
        settlements,
        cadastral_codes,
        audit_map,
        attrs_by_district,
        attrs_status,
        parcels,
        metadata_by_district,
        uhdp_rows,
        uhdp_date,
        uhdp_available,
        points,
        vfr_prepared,
        vfr_available,
        land_rows,
        issues,
        ruian_reference_date=ruian_reference_date,
        vfr_reference_date=vfr_reference_date,
    )
    settlement_rows = _build_settlement_rows(
        code,
        boundary,
        cadastral,
        settlements,
        points,
        cadastral_names,
        vfr_prepared,
        vfr_available,
        ruian_reference_date,
        vfr_buildings_name,
        vfr_reference_date,
    )
    building_rows = _build_building_statistics(
        code,
        vfr_prepared,
        points,
        vfr_buildings_name or "vfr_buildings",
        vfr_reference_date,
        vfr_available,
        ruian_reference_date=ruian_reference_date,
    )
    coverage_attribute_rows = _attribute_coverage_rows(
        code,
        vfr_prepared,
        None,
        vfr_buildings_name or "vfr_buildings",
        vfr_reference_date,
        vfr_available,
    )
    density_rows = _build_density_rows(
        code,
        vfr_prepared,
        boundary,
        parcels,
        vfr_available,
        vfr_reference_date,
        issues,
        density_settings=density_settings,
        ruian_reference_date=ruian_reference_date,
        cadastral_reference_dates=cadastral_reference_dates,
    )
    vfr_ruian_match = None
    if vfr_available and vfr_prepared is not None:
        vfr_ids = {str(item["id"]) for item in vfr_prepared["accepted"]}
        so_b = points.get("SO_B")
        ruian_ids = (
            set(so_b["KOD"].astype(str).tolist()) if so_b is not None and not so_b.empty else set()
        )
        vfr_ruian_match = {
            "matched": len(vfr_ids & ruian_ids),
            "vfr_total": len(vfr_ids),
            "ruian_total": len(ruian_ids),
            "unmatched_vfr": len(vfr_ids - ruian_ids),
            "unmatched_ruian": len(ruian_ids - vfr_ids),
        }
    coordinate_frames = [
        gpd.GeoDataFrame(geometry=[boundary], crs=METRIC_CRS),
        cadastral,
        settlements,
    ]
    if not parcels.empty:
        coordinate_frames.append(parcels)
    if vfr_available and vfr_prepared is not None:
        point_geoms = [
            item["point"]
            for item in vfr_prepared["accepted"]
            if item.get("point") is not None
        ]
        if point_geoms:
            coordinate_frames.append(gpd.GeoDataFrame(geometry=point_geoms, crs=METRIC_CRS))
        footprint_geoms = [
            item["footprint"]
            for item in vfr_prepared["accepted"]
            if item.get("footprint") is not None and not item.get("footprint_excluded")
        ]
        if footprint_geoms:
            coordinate_frames.append(
                gpd.GeoDataFrame(geometry=footprint_geoms, crs=METRIC_CRS)
            )
    coordinate_checks = _coordinate_check(coordinate_frames)
    checks_context = {
        "code": code,
        "issues": issues,
        "ruian_loaded": True,
        "ruian_reference_date": ruian_reference_date,
        "vfr_reference_date": vfr_reference_date,
        "uhdp_date": uhdp_date,
        "boundary": boundary,
        "cadastral": cadastral,
        "settlements": settlements,
        "points": points,
        "outside_points": outside_points,
        "cadastral_codes": cadastral_codes,
        "audit_map": audit_map,
        "parcel_rows": parcel_rows,
        "metadata_by_district": metadata_by_district,
        "vfr_available": vfr_available,
        "vfr_prepared": vfr_prepared,
        "vfr_source_id": vfr_buildings_name,
        "vfr_failure_class": (
            status_overrides.get(vfr_buildings_name or "", {}).get("reason_class")
            or status_overrides.get(vfr_codelist_name or "", {}).get("reason_class")
            or failures.get(vfr_buildings_name or "", {}).get("reason_class")
            or failures.get(vfr_codelist_name or "", {}).get("reason_class")
            or ("discovery_failed" if vfr_selected is None else None)
        ),
        "uhdp_available": uhdp_available,
        "land_rows": land_rows,
        "density_rows": density_rows,
        "density_settings": density_settings,
        "vfr_ruian_match": vfr_ruian_match,
        "source_reference_dates": source_reference_dates,
        "coordinate_checks": coordinate_checks,
    }
    checks = _build_validation_checks(checks_context)
    bad_check = any(
        check.get("status") in {"limited", "rejected", "unavailable"} for check in checks
    )
    validation_status = (
        "complete_with_limitations"
        if issues or failures or status_overrides or bad_check
        else "complete"
    )
    limitations = list(SPATIAL_LIMITATIONS)
    distinct_dates = sorted(
        {str(value) for value in source_reference_dates.values() if value}
    )
    if len(distinct_dates) > 1:
        limitations.append("mixed_reference_dates_retained_explicitly")
    if failures or status_overrides:
        limitations.append("source_failures_isolated")
    if not vfr_available:
        limitations.append("vfr_building_register_unavailable")
    if any(
        audit_map.get(district_code, {}).get("status") != "available"
        for district_code in cadastral_codes
    ):
        limitations.append("cadastral_coverage_partial")
    if codelist is None:
        limitations.append("land_type_codelist_unavailable_codes_not_named")
    if not uhdp_available:
        limitations.append("uhdp_unavailable")
    if any(
        issue.get("check")
        in {
            "geometry_repaired",
            "geometry_excluded",
            "geometry_type_excluded",
            "duplicate_key_quarantined",
            "duplicate_building_id_quarantined",
        }
        for issue in issues
    ):
        limitations.append("geometry_repairs_or_quarantine_recorded")
    if any(
        row.get("comparison_status") == "vintage_mismatch_not_comparable"
        for row in land_rows
    ):
        limitations.append("uhdp_vintage_mismatch_not_compared")
    if len(distinct_dates) > 1:
        limitations.append(
            "mixed_vintage_cross_source_metrics_conditionally_labelled"
        )
    if any(
        row.get("registered_denominator_status") != "complete"
        or row.get("geometry_denominator_status") != "complete"
        for row in land_rows
        if row.get("geography_level") == "municipality"
    ):
        limitations.append("land_category_partial_or_missing_area_denominator")
    if vfr_available and vfr_prepared is not None and (
        vfr_prepared.get("footprint_outside")
        or vfr_prepared.get("statuses", {}).get("footprint_missing")
    ):
        limitations.append("footprint_boundary_clipping_or_missing_geometry")
    if any(
        str(row.get("metric", "")).startswith("net_residential")
        and (
            (row.get("sample_rule") or "").find("ambiguous parcel joins=0") == -1
            or (row.get("sample_rule") or "").find("unmatched buildings=0") == -1
            or (row.get("sample_rule") or "").find("missing dwelling counts=0") == -1
        )
        for row in density_rows
        if row.get("metric")
        == "net_residential_density_recorded_dwellings_per_ha"
    ):
        limitations.append("net_residential_proxy_partial_join_or_missing_dwellings")
    issues_normalized = []
    seen_issues = set()
    for issue in sorted(
        (_normalise_issue(item, code) for item in issues),
        key=lambda item: tuple(
            str(item.get(key) or "")
            for key in (
                "check",
                "layer",
                "source_id",
                "cadastral_code",
                "category_code",
                "detail",
            )
        ),
    ):
        fingerprint = json.dumps(issue, sort_keys=True, default=str)
        if fingerprint in seen_issues:
            continue
        seen_issues.add(fingerprint)
        issues_normalized.append(issue)
    check_summary = dict(sorted(Counter(item["status"] for item in checks).items()))
    validation = {
        "status": validation_status,
        "municipality": municipality,
        "spatial_reference_dates": source_reference_dates,
        "vintage_compatibility": {
            "distinct_dates": distinct_dates,
            "status": "single_reference_date"
            if len(distinct_dates) <= 1
            else "mixed_reference_dates_retained_explicitly",
            "rule": "Each source keeps its actual date; differing dates are disclosed and never presented as exact same-date observations.",
        },
        "issues": issues_normalized,
        "limitations": limitations,
        "checks_summary": check_summary,
        "source_coverage": {
            "available": sum(entry.get("status") == "available" for entry in entries.values()),
            "unavailable_or_rejected": sum(
                entry.get("status") != "available" for entry in entries.values()
            ),
            "entries": coverage_rows,
        },
        "repairs": {
            "geometry_repaired": sum(
                int(issue.get("affected_count") or 0)
                for issue in issues_normalized
                if issue.get("check") == "geometry_repaired"
            ),
            "geometry_excluded": sum(
                int(issue.get("affected_count") or 0)
                for issue in issues_normalized
                if issue.get("check")
                in {"geometry_excluded", "geometry_type_excluded"}
            ),
            "quarantined_records": sum(
                int(issue.get("affected_count") or 0)
                for issue in issues_normalized
                if "quarantined" in str(issue.get("check"))
            ),
        },
        "consumption_contract": {
            "authoritative_statuses": [STATUS_VALIDATED, STATUS_LIMITED],
            "rule": (
                "Ignore rejected and unavailable findings and values. Missing attributes are not zero; "
                "registered cadastral categories are not physical land cover, actual use or available development land; "
                "registered dwellings are not occupied dwellings or population; morphological grid classes are not administrative centres."
            ),
        },
        "scope": {
            "included": [
                "official spatial source acquisition and snapshot metadata",
                "municipal territory, cadastral districts, basic settlement units, municipality parts",
                "cadastral parcels, registered land categories and official aggregate comparison where compatible",
                "registered building stock, residential type, completion, dwelling, floor and footprint attributes",
                "objective gross-grid density, footprint coverage and net residential parcel proxy",
                "geometry/layer validation and source-linked evidence",
            ],
            "excluded": [
                "municipal land-use plan acquisition or interpretation",
                "legally designated development-area inventory",
                "flood, soil or other constraint overlays",
                "available development land estimate",
                "future residential capacity or housing-demand comparison",
                "strategic recommendations",
                "web publication",
                "spatial domain composition (deferred to phase 8D)",
            ],
        },
        "publication_approval": "pending",
        "web_publication": "not_implemented",
        "status_definitions": {
            STATUS_VALIDATED: "Directly validated observation or calculation without preserved data limitation.",
            STATUS_LIMITED: "Usable result with explicit limitation, missingness, repair, vintage difference or partial coverage.",
            STATUS_UNAVAILABLE: "Source or value unavailable; null, never zero.",
            STATUS_REJECTED: "Observation rejected or quarantined; excluded from authoritative use.",
        },
    }
    territorial_row = _build_territorial_row(
        code,
        municipality,
        boundary,
        cadastral,
        settlements,
        points,
        outside_points,
        parcels,
        attrs_by_district,
        parcel_rows,
        land_rows,
        density_rows,
        vfr_prepared,
        vfr_available,
        ruian_reference_date,
        vfr_buildings_name,
        validation_status,
        limitations,
        density_settings=density_settings,
        vfr_reference_date=vfr_reference_date,
        cadastral_reference_dates=cadastral_reference_dates,
    )
    tables = {
        "territorial_structure.csv": [territorial_row],
        "cadastral_districts.csv": sorted(
            cadastral_rows,
            key=lambda row: (
                str(row.get("geography_level") or ""),
                str(row.get("cadastral_code") or ""),
            ),
        ),
        "settlement_structure.csv": sorted(
            settlement_rows,
            key=lambda row: (
                str(row.get("geography_level") or ""),
                str(row.get("geography_code") or ""),
            ),
        ),
        "land_categories.csv": sorted(
            land_rows,
            key=lambda row: (
                str(row.get("geography_level") or ""),
                str(row.get("cadastral_code") or ""),
                _category_sort_key(row.get("_category_key") or row.get("category_code") or ""),
                str(row.get("category_status") or ""),
            ),
        ),
        "parcel_statistics.csv": sorted(
            parcel_rows,
            key=lambda row: (
                str(row.get("geography_level") or ""),
                str(row.get("cadastral_code") or ""),
            ),
        ),
        "registered_building_statistics.csv": sorted(
            building_rows,
            key=lambda row: (
                str(row.get("geography_level") or ""),
                str(row.get("geography_code") or ""),
                str(row.get("residential_type") or ""),
            ),
        ),
        "building_attribute_coverage.csv": sorted(
            coverage_attribute_rows,
            key=lambda row: (
                str(row.get("geography_level") or ""),
                str(row.get("building_scope") or ""),
                str(row.get("building_type") or ""),
                str(row.get("attribute") or ""),
                str(row.get("record_type") or ""),
                str(row.get("category") or ""),
            ),
        ),
        "residential_density.csv": sorted(
            density_rows,
            key=lambda row: (
                str(row.get("geographic_group") or ""),
                str(row.get("composition") or ""),
                str(row.get("metric") or ""),
            ),
        ),
        "spatial_layer_validation.csv": checks,
        "source_coverage.csv": sorted(coverage_rows, key=lambda row: str(row.get("source_id") or "")),
    }
    available_sources = [
        name for name, entry in sorted(entries.items()) if entry.get("status") == "available"
    ]
    evidence = _build_evidence(
        municipality,
        code,
        validation_status,
        tables,
        checks,
        limitations,
        available_sources,
        [],
        all_source_names=sorted(entries),
    )
    destination.mkdir(parents=True, exist_ok=True)
    for name, rows in tables.items():
        _write_csv(destination / name, rows, CSV_FIELDS[name])
    _write_json(destination / "validation.json", validation)
    _write_json(destination / "evidence.json", evidence)
    _write_json(
        destination / "parameters.json",
        {
            "municipality": municipality,
            "requested_snapshot": snapshot_date.isoformat() if snapshot_date else None,
            "settings": parameters_identity["settings"],
            "land_type_codelist": codelist,
            "source_state": source_state,
            "resolved_source_dates": source_reference_dates,
            "spatial_reference_dates": source_reference_dates,
            "limitations": limitations,
            "assumptions": evidence["assumptions"],
            "output_contract_version": SPATIAL_OUTPUT_CONTRACT_VERSION,
            "analytical_contract_version": ANALYTICAL_CONTRACT_VERSION,
            "status_definitions": validation["status_definitions"],
            "scope_restrictions": _geospatial_contract_payload(code, municipality)[
                "scope_restrictions"
            ],
        },
    )
    _write_json(
        destination / "sources.json",
        {
            "verified_objects": {
                name: entry
                for name, entry in sorted(entries.items())
                if entry.get("status") == "available"
            },
            "rejected_or_unavailable": {
                name: entry
                for name, entry in sorted(entries.items())
                if entry.get("status") != "available"
            },
            "source_state": source_state,
            "retrieval_timestamp_location": "execution.json: source_acquisition.records.*.downloaded_at",
        },
    )
    identity = {**identity_inputs, "analytical_fingerprint": digest}
    _write_json(destination / "run_identity.json", identity)
    _write_json(
        destination / "geospatial_contract.json",
        _geospatial_contract_payload(code, municipality),
    )
    geospatial_frames = _build_geospatial_frames(
        code,
        municipality,
        boundary,
        cadastral,
        settlements,
        parcels,
        cadastral_rows,
        settlement_rows,
        vfr_prepared,
        vfr_available,
        vfr_buildings_name,
        vfr_reference_date,
        ruian_reference_date,
    )
    for layer_name, frame in sorted(geospatial_frames.items()):
        _write_geospatial(
            destination, layer_name, frame, GEOSPATIAL_PROPERTIES[layer_name]
        )
    _write_report(
        destination,
        municipality,
        code,
        validation_status,
        tables,
        checks,
        validation,
        entries,
        density_settings=density_settings,
    )
    execution["status"] = validation_status
    _write_json(destination / EXECUTION_METADATA_FILE, execution)
    files = {
        path.name: sha256(path) for path in sorted(destination.iterdir()) if path.is_file()
    }
    expected = ANALYTICAL_OUTPUT_FILES | {EXECUTION_METADATA_FILE}
    if set(files) != expected:
        raise ValueError(
            f"Spatial output inventory mismatch: missing={sorted(expected - set(files))}; "
            f"unexpected={sorted(set(files) - expected)}"
        )
    checkpoint = {
        "state": validation_status,
        "fingerprint": digest,
        "validation_status": validation_status,
        "analytical_fingerprint": digest,
        "artifact_fingerprint": artifact_fingerprint(files),
        "result_directory": f"{OUTPUT_DIRECTORY}/{digest}",
        "analytical_files": {
            name: files[name] for name in sorted(ANALYTICAL_OUTPUT_FILES)
        },
        "execution_metadata_file": EXECUTION_METADATA_FILE,
        "files": files,
    }
    write_json(checkpoint_path, checkpoint)
    return checkpoint, False
