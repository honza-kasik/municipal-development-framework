"""The main values of the territory: its structure, land, buildings and density."""

import re
from functools import partial

from municipal_framework.domains.spatial_runs import map_outputs
from municipal_framework.evidence_policy import gate_value, status_entry
from municipal_framework.run_values import as_float

KIND = "spatial"
TERRITORY = "territorial_structure.csv"
DENSITY_MEDIAN = "gross_grid_density_median_recorded_dwellings_per_ha"
# Values of the municipality as a whole, with their units.
TERRITORY_METRICS = {
    "municipality_area_m2": "m2",
    "cadastral_district_count": "cadastral districts",
    "municipality_part_count": "municipality parts",
    "basic_settlement_unit_count": "settlement units",
    "address_point_count": "address points",
    "registered_building_object_records": "registered buildings",
    "vfr_residential_building_count": "residential buildings",
    "vfr_registered_dwelling_count": "registered dwellings",
    "parcel_geometry_count": "parcels",
    "parcel_declared_area_m2": "m2",
    "parcel_geometry_area_m2": "m2",
    "mapped_residential_footprint_coverage_pct": "percent",
    "net_residential_density_recorded_dwellings_per_ha": "recorded_dwellings_per_ha",
}
# Shown only when the run has them.
OPTIONAL_TERRITORY_METRICS = (
    "parcel_attribute_count",
    "parcel_geometry_area_dissolved_m2",
    "territory_component_count",
)
LAND_FIELDS = (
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
    "uhdp_parcel_count",
    "uhdp_area_m2",
    "parcel_count_delta",
    "area_m2_delta",
    "required_cadastral_district_count",
    "registered_count_observed_district_count",
    "registered_area_observed_district_count",
    "geometry_count_observed_district_count",
    "geometry_area_observed_district_count",
    "registered_count_coverage_pct",
    "registered_area_coverage_pct",
    "geometry_count_coverage_pct",
    "geometry_area_coverage_pct",
    "inventory_complete_district_count",
    "raw_geometry_record_count",
    "accepted_geometry_record_count",
    "raw_attribute_record_count",
    "accepted_attribute_record_count",
)
DENSITY_FIELDS = (
    "value",
    "q25",
    "median",
    "q75",
    "cell_count",
    "denominator_m2",
    "edge_cell_count",
    "edge_cell_share_pct",
    "mean_cell_boundary_area_share_pct",
)
BUILDING_FIELDS = (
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
)
INTERPRETATION_BOUNDARY = (
    "registered cadastral land categories are not physical land cover or actual land "
    "use; registered building/dwelling counts are not occupied dwellings or population; "
    "mapped building occupation is not available development land"
)


def slug(value):
    """The value as a part of a finding identifier."""
    text = re.sub(r"[^0-9A-Za-z_.-]+", "_", str(value if value is not None else "unknown"))
    return text.strip("_") or "unknown"


def _status(row):
    return str(row.get("status") or "").strip() or "unavailable"


def _gate(policy, row, value, *, default_consumption="limited", **evidence):
    status = _status(row)
    return gate_value(
        policy,
        KIND,
        value,
        raw_status=status,
        default_consumption=default_consumption,
        default_status=status,
        **evidence,
    )


def _gated_row(policy, row, *, dataset, fields, row_key, finding_id, evidence_field=None):
    """The row with each number checked against its evidence."""
    gated = {key: raw for key, raw in row.items() if key not in {*fields, "metric_status"}}
    statuses = {}
    for field in fields:
        if field not in row:
            continue
        gate = _gate(
            policy,
            row,
            as_float(row[field]),
            original_id=finding_id(row, field),
            dataset=dataset,
            field=evidence_field(row, field) if evidence_field else field,
            row_key=row_key(row),
        )
        gated[field], statuses[field] = gate["value"], status_entry(gate)
    return {
        **gated,
        "metric_status": statuses,
        "upstream_row_status": row.get("status"),
        "row_consumable": any(entry["usable"] for entry in statuses.values()),
    }


def _land_category(row):
    return slug(row.get("_category_key") or row.get("category_code") or "missing")


def land_row_key(row):
    district = row.get("cadastral_code") or "municipality"
    return f"{row.get('geography_level')}:{district}:{_land_category(row)}"


def _land_finding_id(row, field):
    district = slug(row.get("cadastral_code") or "municipality")
    level = slug(row.get("geography_level"))
    return f"SPATIAL-LAND-{level}-{district}-{_land_category(row)}-{field.upper()}"


def building_row_key(row):
    code = row.get("geography_code") or "municipality"
    return f"{row.get('geography_level')}:{code}:{row.get('residential_type')}"


def _building_finding_id(row, field):
    code = slug(row.get("geography_code") or "municipality")
    level, group = slug(row.get("geography_level")), slug(row.get("residential_type"))
    return f"SPATIAL-BUILDING-{level}-{code}-{group}-{field.upper()}"


def density_row_key(row):
    return f"{row.get('geographic_group')}:{row.get('composition')}:{row.get('metric')}"


def _density_finding_id(row, _field=None):
    names = ("geographic_group", "composition", "metric")
    return "SPATIAL-DENSITY-" + "-".join(slug(row.get(name)) for name in names)


def _density_median(policy, rows):
    """The median density of all grid cells; None when the run has no such row."""
    wanted = ("gross_grid_recorded_dwellings_per_gross_ha", "all_eligible_cells", "all")
    names = ("metric", "geographic_group", "composition")
    row = next((row for row in rows if tuple(map(row.get, names)) == wanted), None)
    if row is None:
        return None
    raw = row.get("median")
    return _gate(
        policy,
        row,
        as_float(row.get("value") if raw in (None, "") else raw),
        default_consumption="contextual",
        original_id=_density_finding_id(row),
        dataset="residential_density.csv",
        field=row["metric"],
        row_key=density_row_key(row),
    )


def _gated_tables(policy, data):
    """Land, density and buildings, row by row."""
    land = partial(
        _gated_row,
        policy,
        dataset="land_categories.csv",
        fields=LAND_FIELDS,
        row_key=land_row_key,
        finding_id=_land_finding_id,
    )
    density = partial(
        _gated_row,
        policy,
        dataset="residential_density.csv",
        fields=DENSITY_FIELDS,
        row_key=density_row_key,
        finding_id=_density_finding_id,
        evidence_field=lambda row, field: str(row.get("metric") or field),
    )
    building = partial(
        _gated_row,
        policy,
        dataset="registered_building_statistics.csv",
        fields=BUILDING_FIELDS,
        row_key=building_row_key,
        finding_id=_building_finding_id,
    )

    def at_level(name, level):
        return [row for row in data.get(name) or [] if row.get("geography_level") == level]

    buildings = "registered_building_statistics"
    return {
        "land_categories": [land(row) for row in at_level("land_categories", "municipality")],
        "residential_density_context": [
            density(row) for row in data.get("residential_density") or []
        ],
        buildings: [building(row) for row in at_level(buildings, "municipality")],
        f"{buildings}_by_part": [
            building(row) for row in at_level(buildings, "municipality_part")
        ],
    }


def highlights(policy, candidate, data):
    territory = data.get("territorial_structure") or {}
    code = territory.get("municipality_code") or (candidate.get("municipality") or {}).get("code")
    evidence = {"dataset": TERRITORY, "row_key": f"municipality:{code or ''}"}
    values, statuses = {}, {}

    def add(metric):
        gate = _gate(
            policy,
            territory,
            as_float(territory.get(metric)),
            original_id=f"SPATIAL-TERRITORY-{metric.upper()}",
            field=metric,
            **evidence,
        )
        values[metric], statuses[metric] = gate["value"], status_entry(gate)

    for metric in TERRITORY_METRICS:
        add(metric)
    main_values = dict(values)
    if median := _density_median(policy, data.get("residential_density") or []):
        main_values[DENSITY_MEDIAN] = median["value"]
        statuses[DENSITY_MEDIAN] = status_entry(median)
    tables = _gated_tables(policy, data)
    for metric in OPTIONAL_TERRITORY_METRICS:
        if metric in territory:
            add(metric)
    status = _gate(policy, territory, territory.get("status") or None, field="status", **evidence)
    return {
        **main_values,
        "requested_snapshot": candidate.get("snapshot"),
        "spatial_reference_dates": data.get("source_dates") or {},
        "resolved_source_dates": data.get("resolved_source_dates") or {},
        "source_reference_dates": territory.get("source_reference_dates"),
        "temporal_compatibility": territory.get("temporal_compatibility"),
        "territorial_structure": {
            **territory,
            **values,
            "metric_status": {metric: statuses[metric] for metric in values},
            "upstream_row_status": territory.get("status"),
            "status": status["value"],
            "row_consumable": any(entry["usable"] for entry in statuses.values()),
        },
        **tables,
        "geospatial_artifacts": map_outputs(candidate),
        "metric_status": statuses,
        "interpretation_boundary": INTERPRETATION_BOUNDARY,
    }


def _status_fields(entry):
    return {name: entry.get(name) for name in ("status", "consumption_status", "usable")}


def _land_indicator(category):
    entry = (category.get("metric_status") or {}).get("registered_area_m2") or {}
    value = as_float(category.get("registered_area_m2"))
    usable = bool(entry.get("usable")) and value is not None
    return {
        "metric": "registered_land_category_area_m2",
        "value": value if usable else None,
        "unit": "m2",
        "scenario": f"{category.get('category_code')}:{category.get('category_name')}",
        "reference_file": "land_categories.csv",
        "status": entry.get("status") or "unavailable",
        "consumption_status": entry.get("consumption_status") or "unavailable",
        "usable": usable,
        "evidence_id": entry.get("evidence_id"),
    }


def indicators(highlight):
    """Rows of the table of integrated indicators."""
    statuses = highlight.get("metric_status") or {}
    metrics = [(metric, unit, TERRITORY) for metric, unit in TERRITORY_METRICS.items()]
    density_unit = "recorded_dwellings_per_gross_grid_ha"
    metrics.append((DENSITY_MEDIAN, density_unit, "residential_density.csv"))
    rows = [
        {
            "metric": metric,
            "value": highlight.get(metric),
            "unit": unit,
            "reference_file": file,
            **_status_fields(statuses.get(metric) or {}),
        }
        for metric, unit, file in metrics
    ]
    return rows + [_land_indicator(row) for row in highlight.get("land_categories") or []]
