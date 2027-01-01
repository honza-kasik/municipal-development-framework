"""Load cadastral and registry vectors and calculate area intersections."""

from pathlib import Path

import geopandas as gpd
import pandas as pd
import shapely
from pyproj import CRS

from municipal_framework.status_rules import Coverage, Value

METRIC_CRS = CRS.from_epsg(5514)
WEB_CRS = CRS.from_epsg(4326)
HECTARE = 10_000
SLIVER_M2 = 1.0


def _append_issue(issues, check, layer, status, count, detail, **extra):
    if issues is not None and count:
        issues.append(
            {
                "check": check,
                "layer": layer,
                "status": status,
                "affected_count": int(count),
                "detail": detail,
                **extra,
            }
        )


def _area_or_zero(geometry):
    try:
        return float(shapely.area(geometry))
    except Exception:
        return 0.0


def validate_layer(
    frame,
    name,
    crs,
    geometry_types,
    key=None,
    allow_empty=False,
    *,
    repair=False,
    quarantine=False,
    issues=None,
):
    if frame.crs is None or not CRS(frame.crs).equals(crs):
        raise ValueError(f"{name}: expected {crs}, found {frame.crs}")
    if frame.empty and not allow_empty:
        raise ValueError(f"{name}: empty layer")
    if repair or quarantine:
        work = frame.reset_index(drop=True).copy()
        if work.empty:
            return work
        reject = pd.Series(False, index=work.index, dtype=bool)
        # Identity conflicts are decided on the complete source inventory before any
        # geometry row can disappear; a malformed duplicate cannot revive its sibling.
        if key is not None:
            key_values = work[key]
            missing_keys = key_values.isna() | (
                key_values.astype(str).str.strip() == ""
            )
            if missing_keys.any():
                if not quarantine:
                    raise ValueError(f"{name}: missing or duplicate key {key}")
                _append_issue(
                    issues,
                    "missing_key_excluded",
                    name,
                    Value.REJECTED,
                    int(missing_keys.sum()),
                    f"Records with missing {key} excluded from analysis",
                )
                reject |= missing_keys
            duplicated = key_values.duplicated(keep=False) & ~missing_keys
            if duplicated.any():
                if not quarantine:
                    raise ValueError(f"{name}: missing or duplicate key {key}")
                _append_issue(
                    issues,
                    "duplicate_key_quarantined",
                    name,
                    Value.REJECTED,
                    int(duplicated.sum()),
                    f"All records with duplicate {key} quarantined",
                    distinct_keys=int(key_values.loc[duplicated].nunique()),
                )
                reject |= duplicated
        active = ~reject
        geometry = work.loc[active, "geometry"]
        missing_geom = geometry.isna() | geometry.is_empty
        invalid_geom = ~missing_geom & ~geometry.is_valid
        missing_count = int(missing_geom.sum())
        unrepairable_count = 0
        repaired_count = 0
        repaired_original_area = 0.0
        repaired_after_area = 0.0
        if missing_geom.any():
            reject |= active & missing_geom
        if invalid_geom.any():
            if not repair:
                raise ValueError(f"{name}: missing, empty or invalid geometries")
            from shapely import make_valid

            for position in work.index[active & invalid_geom]:
                original = work.at[position, "geometry"]
                candidate = make_valid(original)
                if (
                    candidate is not None
                    and not candidate.is_empty
                    and candidate.is_valid
                    and candidate.geom_type in geometry_types
                ):
                    work.at[position, "geometry"] = candidate
                    repaired_count += 1
                    repaired_original_area += _area_or_zero(original)
                    repaired_after_area += _area_or_zero(candidate)
                else:
                    unrepairable_count += 1
                    reject.at[position] = True
        excluded_geometry_count = missing_count + unrepairable_count
        if excluded_geometry_count:
            _append_issue(
                issues,
                "geometry_excluded",
                name,
                Value.REJECTED,
                excluded_geometry_count,
                "Missing, empty or unrepairable geometries excluded from analysis",
                missing_or_empty_count=missing_count,
                unrepairable_invalid_count=unrepairable_count,
            )
        if repaired_count:
            _append_issue(
                issues,
                "geometry_repaired",
                name,
                Value.LIMITED,
                repaired_count,
                "Invalid geometry repaired with shapely.make_valid and documented",
                original_area_m2=repaired_original_area,
                repaired_area_m2=repaired_after_area,
                area_diagnostic="original_invalid_geometry_area_is_diagnostic_not_authoritative",
            )
        active = ~reject
        wrong_type = active & ~work["geometry"].geom_type.isin(geometry_types)
        if wrong_type.any():
            if not quarantine:
                raise ValueError(f"{name}: unexpected geometry type")
            count = int(wrong_type.sum())
            _append_issue(
                issues,
                "geometry_type_excluded",
                name,
                Value.REJECTED,
                count,
                "Unsupported geometry type excluded from analysis",
            )
            reject |= wrong_type
        result = work.loc[~reject].reset_index(drop=True)
        if result.empty:
            if allow_empty:
                return result
            raise ValueError(f"{name}: no valid geometries remain")
        # Strict final postconditions: no rejected or partially repaired record can
        # pass into downstream calculations or exports.
        if result.geometry.isna().any() or result.geometry.is_empty.any():
            raise ValueError(f"{name}: geometry postcondition failed (missing/empty)")
        if not result.geometry.is_valid.all():
            raise ValueError(f"{name}: geometry postcondition failed (invalid)")
        if not result.geometry.geom_type.isin(geometry_types).all():
            raise ValueError(f"{name}: geometry postcondition failed (type)")
        if key is not None:
            if result[key].isna().any() or not result[key].is_unique:
                raise ValueError(f"{name}: key postcondition failed for {key}")
        return result
    if key is not None and (frame[key].isna().any() or not frame[key].is_unique):
        raise ValueError(f"{name}: missing or duplicate key {key}")
    geometry = frame.geometry
    if geometry.isna().any() or geometry.is_empty.any() or not geometry.is_valid.all():
        raise ValueError(f"{name}: missing, empty or invalid geometries")
    if not geometry.geom_type.isin(geometry_types).all():
        raise ValueError(f"{name}: unexpected geometry type")
    return frame


CZECH_PROJECTED_BOUNDS = (-1_000_000.0, -1_420_000.0, -100_000.0, -800_000.0)
CZECH_WEB_BOUNDS = (11.5, 47.0, 23.5, 52.0)


def coordinate_extent(frame, name=None, *, crs=METRIC_CRS):
    """Check finite, plausible Czech projected coordinates and transformed extent."""
    import math

    import numpy as np
    from pyproj import Transformer

    label = name or "layer"
    if frame.crs is None or not CRS(frame.crs).equals(crs):
        raise ValueError(f"{label}: expected {crs}, found {frame.crs}")
    if frame.empty:
        return {
            "finite": True,
            "plausible": True,
            "max_abs": None,
            "projected_bounds": None,
            "web_bounds": None,
            "coordinate_count": 0,
        }
    try:
        coordinates = shapely.get_coordinates(frame.geometry.to_numpy())
    except Exception as error:
        raise ValueError(
            f"{label}: coordinate inspection failed ({error.__class__.__name__})"
        ) from error
    if coordinates.size == 0:
        raise ValueError(f"{label}: no finite coordinates available")
    finite = bool(np.isfinite(coordinates).all())
    if not finite:
        raise ValueError(f"{label}: non-finite coordinates")
    max_abs = float(np.max(np.abs(coordinates)))
    min_x, min_y = (float(value) for value in coordinates.min(axis=0))
    max_x, max_y = (float(value) for value in coordinates.max(axis=0))
    if (
        min_x < CZECH_PROJECTED_BOUNDS[0]
        or min_y < CZECH_PROJECTED_BOUNDS[1]
        or max_x > CZECH_PROJECTED_BOUNDS[2]
        or max_y > CZECH_PROJECTED_BOUNDS[3]
    ):
        raise ValueError(
            f"{label}: implausible EPSG:5514 coordinate extent "
            f"[{min_x:.3f}, {min_y:.3f}, {max_x:.3f}, {max_y:.3f}]"
        )
    transformer = Transformer.from_crs(METRIC_CRS, WEB_CRS, always_xy=True)
    midpoint_x = (min_x + max_x) / 2
    midpoint_y = (min_y + max_y) / 2
    corners = [
        (min_x, min_y),
        (min_x, max_y),
        (max_x, min_y),
        (max_x, max_y),
        (midpoint_x, min_y),
        (midpoint_x, max_y),
        (min_x, midpoint_y),
        (max_x, midpoint_y),
        (midpoint_x, midpoint_y),
    ]
    try:
        transformed = [transformer.transform(x, y) for x, y in corners]
    except Exception as error:
        raise ValueError(
            f"{label}: coordinate transformation failed ({error.__class__.__name__})"
        ) from error
    if not all(
        math.isfinite(lon) and math.isfinite(lat) for lon, lat in transformed
    ):
        raise ValueError(f"{label}: non-finite transformed coordinates")
    lons = [item[0] for item in transformed]
    lats = [item[1] for item in transformed]
    if (
        min(lons) < CZECH_WEB_BOUNDS[0]
        or max(lons) > CZECH_WEB_BOUNDS[2]
        or min(lats) < CZECH_WEB_BOUNDS[1]
        or max(lats) > CZECH_WEB_BOUNDS[3]
    ):
        raise ValueError(
            f"{label}: transformed extent outside plausible Czech geographic bounds "
            f"[{min(lons):.4f}, {min(lats):.4f}, {max(lons):.4f}, {max(lats):.4f}]"
        )
    return {
        "finite": True,
        "plausible": True,
        "max_abs": max_abs,
        "projected_bounds": [min_x, min_y, max_x, max_y],
        "web_bounds": [min(lons), min(lats), max(lons), max(lats)],
        "coordinate_count": int(len(coordinates)),
    }

def shp_member(archive, directory, layer, columns):
    return gpd.read_file(
        f"/vsizip/{{{Path(archive).resolve()}}}/{directory}/{layer}.shp", columns=columns
    )


def polygon_layer(frame, name, key=None, **kwargs):
    return validate_layer(
        frame, name, METRIC_CRS, {"Polygon", "MultiPolygon"}, key, **kwargs
    )


def ruian_layers(path, code, *, repair=False, quarantine=False, issues=None):
    options = {"repair": repair, "quarantine": quarantine, "issues": issues}
    boundary = polygon_layer(
        shp_member(path, code, "OBEC_P", ["KOD", "NAZEV"]), "OBEC_P", "KOD", **options
    )
    if boundary["KOD"].astype(str).tolist() != [str(code)]:
        raise ValueError(f"RÚIAN municipality does not match source code {code}")
    cadastral = polygon_layer(
        shp_member(path, code, "KATUZE_P", ["KOD", "OBEC_KOD", "NAZEV"]),
        "KATUZE_P",
        "KOD",
        **options,
    )
    settlements = polygon_layer(
        shp_member(path, code, "ZSJ_P", ["KOD", "NAZEV", "KATUZE_KOD", "OBEC_KOD"]),
        "ZSJ_P",
        "KOD",
        **options,
    )
    points = {}
    for layer, columns in (
        ("CO_B", ["KOD", "NAZEV", "OBEC_KOD"]),
        ("ADRM_B", ["KOD", "COBCE_KOD", "OBEC_KOD"]),
    ):
        points[layer] = validate_layer(
            shp_member(path, code, layer, columns),
            layer,
            METRIC_CRS,
            {"Point"},
            "KOD",
            **options,
        )
    raw_buildings = shp_member(
        path, code, "SO_B", ["KOD", "COBCE_KOD", "KNRUIAN_ID"]
    )
    raw_buildings = raw_buildings.reset_index(drop=True)
    bad_buildings = pd.Series(False, index=raw_buildings.index, dtype=bool)
    if "KOD" in raw_buildings and "KNRUIAN_ID" in raw_buildings:
        missing_kod = raw_buildings["KOD"].isna() | (
            raw_buildings["KOD"].astype(str).str.strip() == ""
        )
        # KNRUIAN_ID is a secondary component identifier. Missing secondary IDs are
        # kept as missing attributes; only missing KOD or repeated complete pairs
        # (KOD, KNRUIAN_ID) are identity conflicts.
        duplicate_identity = raw_buildings.duplicated(
            ["KOD", "KNRUIAN_ID"], keep=False
        ) & ~missing_kod & raw_buildings["KNRUIAN_ID"].notna() & (
            raw_buildings["KNRUIAN_ID"].astype(str).str.strip() != ""
        )
        bad_buildings = missing_kod | duplicate_identity
    if quarantine and bad_buildings.any():
        # Decide identity before geometry filtering so a malformed duplicate cannot
        # revive its sibling.
        _append_issue(
            issues,
            "duplicate_key_quarantined",
            "SO_B",
            Value.REJECTED,
            int(bad_buildings.sum()),
            "RÚIAN building records with missing KOD/KNRUIAN_ID or duplicate pair quarantined",
            distinct_keys=int(raw_buildings.loc[bad_buildings, "KOD"].nunique(dropna=True)),
        )
        raw_buildings = raw_buildings.loc[~bad_buildings].reset_index(drop=True)
    points["SO_B"] = validate_layer(
        raw_buildings,
        "SO_B",
        METRIC_CRS,
        {"Point"},
        None,
        allow_empty=quarantine,
        **options,
    )
    buildings = points["SO_B"]
    if not quarantine:
        missing_kod_after = buildings["KOD"].isna() | (
            buildings["KOD"].astype(str).str.strip() == ""
        )
        pair_duplicates = buildings.duplicated(
            ["KOD", "KNRUIAN_ID"], keep=False
        ) & buildings["KNRUIAN_ID"].notna() & (
            buildings["KNRUIAN_ID"].astype(str).str.strip() != ""
        )
        if (missing_kod_after | pair_duplicates).any():
            raise ValueError(f"RÚIAN building object and part identifiers conflict for {code}")
    for layer in (cadastral, settlements, points["CO_B"], points["ADRM_B"]):
        if not layer["OBEC_KOD"].astype(str).eq(str(code)).all():
            raise ValueError(f"RÚIAN layer contains records outside municipality {code}")
    for layer in (points["ADRM_B"], points["SO_B"]):
        observed_parts = set(layer["COBCE_KOD"].dropna().astype(str)) - {""}
        if not observed_parts <= set(points["CO_B"]["KOD"].astype(str)):
            raise ValueError(f"RÚIAN layer has unknown settlement part codes for {code}")
    return boundary.geometry.iat[0], cadastral, settlements, points


def overlap_statistics(frame, threshold_m2=SLIVER_M2):
    """Measure raw parcel overlap and pairwise overlaps above the sliver tolerance."""
    if frame.empty:
        return {"raw_overlap_m2": 0.0, "above_sliver_m2": 0.0, "above_sliver_pairs": 0}
    geometry = frame.geometry
    footprint = geometry.union_all()
    raw = max(0.0, float(geometry.area.sum() - footprint.area))
    from shapely import STRtree

    values = geometry.to_numpy()
    tree = STRtree(values)
    candidates = tree.query(values, predicate="intersects")
    pairs = set()
    if len(candidates):
        for left, right in zip(candidates[0], candidates[1], strict=True):
            if int(left) < int(right):
                pairs.add((int(left), int(right)))
    overlap = 0.0
    count = 0
    for left, right in sorted(pairs):
        area = float(values[left].intersection(values[right]).area)
        if area > threshold_m2:
            overlap += area
            count += 1
    return {
        "raw_overlap_m2": raw,
        "above_sliver_m2": overlap,
        "above_sliver_pairs": count,
    }


def _pairwise_overlaps(frame, threshold_m2=SLIVER_M2, *, different_group=None):
    if frame.empty:
        return {
            "above_sliver_m2": 0.0,
            "above_sliver_pairs": 0,
            "cross_group_m2": 0.0,
            "cross_group_pairs": 0,
        }
    from shapely import STRtree

    values = frame.geometry.to_numpy()
    tree = STRtree(values)
    candidates = tree.query(values, predicate="intersects")
    pairs = set()
    if len(candidates):
        for left, right in zip(candidates[0], candidates[1], strict=True):
            if int(left) < int(right):
                pairs.add((int(left), int(right)))
    overlap = 0.0
    count = 0
    cross_area = 0.0
    cross_count = 0
    for left, right in sorted(pairs):
        area = float(values[left].intersection(values[right]).area)
        if area <= threshold_m2:
            continue
        overlap += area
        count += 1
        if different_group is not None:
            if different_group.iloc[left] != different_group.iloc[right]:
                cross_area += area
                cross_count += 1
    return {
        "above_sliver_m2": overlap,
        "above_sliver_pairs": count,
        "cross_group_m2": cross_area,
        "cross_group_pairs": cross_count,
    }


def _district_audit(row, code, source_id, parcels):
    area = float(row.geometry.area)
    footprint = parcels.geometry.union_all()
    total_raw = float(parcels.geometry.area.sum())
    dissolved = float(footprint.area)
    overlap = overlap_statistics(parcels)
    return {
        "source_id": source_id,
        "cadastral_code": code,
        "status": Coverage.AVAILABLE,
        "records": len(parcels),
        "coverage_of_ruian_district_pct": 100
        * footprint.intersection(row.geometry).area
        / area,
        "gap_to_ruian_district_m2": float(row.geometry.difference(footprint).area),
        "outside_ruian_district_m2": float(footprint.difference(row.geometry).area),
        "overlapping_parcel_m2": overlap["raw_overlap_m2"],
        "overlapping_parcel_above_sliver_m2": overlap["above_sliver_m2"],
        "overlapping_pair_count_above_sliver": overlap["above_sliver_pairs"],
        "geometry_area_m2": total_raw,
        "geometry_area_raw_sum_m2": total_raw,
        "dissolved_geometry_area_m2": dissolved,
    }


PARCEL_ATTRIBUTE_COLUMNS = [
    "ID_2",
    "KATUZE_KOD",
    "PAR_VYMERA",
    "DRUPOZ_KOD",
    "ZPVYPA_KOD",
]


def parcel_attribute_inventory(path, district_code):
    """Read the original attribute source inventory without local quarantine."""
    return shp_member(
        path,
        str(district_code),
        "PARCELY_KN_DEF",
        PARCEL_ATTRIBUTE_COLUMNS,
    ).reset_index(drop=True)


def _normalised_ids(series):
    return series.astype(str).str.strip()


def _rejected_geometry_audit(
    code,
    source_id,
    raw_count,
    accepted_count,
    cross_count,
    error=None,
    reason=None,
):
    return {
        "source_id": source_id,
        "cadastral_code": code,
        "status": Value.REJECTED,
        "failure_class": reason
        or (
            "coordinate_extent_invalid"
            if error is not None and "coordinate extent invalid" in str(error)
            else "source_invalid"
            if isinstance(error, ValueError)
            else "source_read_failed"
        ),
        "records": None,
        "records_raw": raw_count,
        "raw_geometry_record_count": raw_count,
        "accepted_geometry_record_count": accepted_count,
        "cross_district_quarantined_records": cross_count,
        "membership_excluded_count": 0,
        "geometry_inventory_complete": False,
        "coverage_of_ruian_district_pct": None,
        "outside_ruian_district_m2": None,
        "overlapping_parcel_m2": None,
    }


def parcel_layers(
    paths,
    districts,
    municipality_code,
    *,
    repair=False,
    quarantine=False,
    issues=None,
    validate_coordinates=False,
):
    frames, local_frames, audit_by_code = [], {}, {}
    raw_counts = {}
    raw_frames = {}
    membership_excluded_counts = {}
    cross_removed_counts = {}
    columns = ["ID_2", "KATUZE_KOD", "OBEC_KOD"]
    district_codes = [str(row.KOD) for row in districts.itertuples(index=False)]
    # Phase 1: read every original geometry inventory before any local geometry,
    # membership or duplicate quarantine.  Cross-district conflicts are decided on
    # this complete original ID inventory.
    for row in districts.itertuples(index=False):
        code = str(row.KOD)
        source_id = f"cadastre_{code}"
        if source_id not in paths:
            if issues is None:
                raise KeyError(source_id)
            audit_by_code[code] = {
                "source_id": source_id,
                "cadastral_code": code,
                "status": Value.UNAVAILABLE,
                "records": None,
                "records_raw": None,
                "raw_geometry_record_count": None,
                "accepted_geometry_record_count": None,
                "geometry_inventory_complete": False,
                "coverage_of_ruian_district_pct": None,
                "outside_ruian_district_m2": None,
                "overlapping_parcel_m2": None,
            }
            continue
        path = paths[source_id]
        try:
            raw = shp_member(path, code, "PARCELY_KN_P", columns).reset_index(drop=True)
            raw_frames[code] = raw
            raw_counts[code] = len(raw)
        except (ValueError, OSError, KeyError, pd.errors.ParserError) as error:
            if issues is None:
                raise
            audit_by_code[code] = _rejected_geometry_audit(
                code, source_id, None, None, 0, error=error
            )
            issues.append(
                {
                    "check": "cadastre_source_rejected",
                    "layer": source_id,
                    "status": Value.REJECTED,
                    "detail": error.__class__.__name__,
                }
            )
    id_districts = {}
    for code, raw in raw_frames.items():
        if "ID_2" not in raw:
            continue
        for identifier in sorted(set(_normalised_ids(raw["ID_2"].dropna()))):
            if identifier and identifier.lower() != "nan":
                id_districts.setdefault(identifier, set()).add(code)
    cross_district_ids = {
        identifier for identifier, codes in id_districts.items() if len(codes) > 1
    }
    # Phase 2: apply original-inventory conflicts first, then local validation and
    # membership filtering per cadastral district.
    for row in districts.itertuples(index=False):
        if str(row.KOD) not in raw_frames:
            continue
        code = str(row.KOD)
        source_id = f"cadastre_{code}"
        raw = raw_frames[code]
        raw_count = raw_counts[code]
        if cross_district_ids and "ID_2" in raw:
            raw_id_series = _normalised_ids(raw["ID_2"])
            cross_mask = raw_id_series.isin(cross_district_ids)
        else:
            raw_id_series = _normalised_ids(raw["ID_2"]) if "ID_2" in raw else pd.Series(
                [], index=raw.index
            )
            cross_mask = pd.Series(False, index=raw.index, dtype=bool)
        cross_count = int(cross_mask.sum())
        if cross_count:
            cross_removed_counts[code] = cross_count
            conflicting = raw_id_series.loc[cross_mask]
            _append_issue(
                issues,
                "duplicate_key_quarantined",
                source_id,
                Value.REJECTED,
                cross_count,
                "Parcel ID_2 conflicts detected in original source inventories "
                "across cadastral districts; all conflicting records quarantined "
                "before local validation",
                distinct_keys=int(conflicting.nunique()),
                cadastral_code=code,
                cross_district=True,
                original_source_inventory=True,
                raw_record_count=raw_count,
            )
            raw_remaining = raw.loc[~cross_mask].reset_index(drop=True)
        else:
            raw_remaining = raw
        if raw_remaining.empty:
            audit_by_code[code] = _rejected_geometry_audit(
                code,
                source_id,
                raw_count,
                0,
                cross_count,
                reason="all_records_cross_district_quarantined"
                if cross_count
                else "empty_source_inventory",
            )
            continue
        try:
            parcels = polygon_layer(
                raw_remaining,
                source_id,
                "ID_2",
                repair=repair,
                quarantine=quarantine,
                issues=issues,
            )
            if validate_coordinates:
                try:
                    coordinate_extent(parcels, source_id)
                except ValueError as coordinate_error:
                    raise ValueError(
                        f"{source_id}: coordinate extent invalid"
                    ) from coordinate_error
            membership = parcels["KATUZE_KOD"].astype(str).eq(code) & parcels[
                "OBEC_KOD"
            ].astype(str).eq(str(municipality_code))
            membership_excluded = int((~membership).sum())
            if membership_excluded:
                if not quarantine:
                    raise ValueError(
                        f"{source_id}: inconsistent municipality or cadastral membership"
                    )
                _append_issue(
                    issues,
                    "parcel_membership_excluded",
                    source_id,
                    Value.REJECTED,
                    membership_excluded,
                    "Parcels outside declared municipality/cadastre excluded",
                )
                parcels = parcels.loc[membership].reset_index(drop=True)
            if parcels.empty:
                audit_by_code[code] = _rejected_geometry_audit(
                    code,
                    source_id,
                    raw_count,
                    0,
                    cross_count,
                    reason="all_records_excluded",
                )
                audit_by_code[code]["membership_excluded_count"] = membership_excluded
                continue
            local_frames[code] = parcels.copy()
            membership_excluded_counts[code] = membership_excluded
            frames.append(parcels)
        except (ValueError, OSError, KeyError, pd.errors.ParserError) as error:
            if issues is None:
                raise
            audit_by_code[code] = _rejected_geometry_audit(
                code, source_id, raw_count, 0, cross_count, error=error
            )
            audit_by_code[code]["membership_excluded_count"] = membership_excluded_counts.get(
                code, 0
            )
            issues.append(
                {
                    "check": "coordinate_extent_invalid"
                    if "coordinate extent invalid" in str(error)
                    else "cadastre_source_rejected",
                    "layer": source_id,
                    "status": Value.REJECTED,
                    "detail": error.__class__.__name__,
                }
            )
    if not frames:
        result = gpd.GeoDataFrame(
            {"ID_2": [], "KATUZE_KOD": [], "OBEC_KOD": []},
            geometry=[],
            crs=METRIC_CRS,
        )
        audit = [audit_by_code[code] for code in district_codes]
        return result, audit
    raw_result = gpd.GeoDataFrame(
        pd.concat(frames, ignore_index=True), geometry="geometry", crs=METRIC_CRS
    )
    # Sanity guard: original-inventory conflict detection should have removed any
    # cross-district duplicate already.  Never allow a residual duplicate to survive.
    bad = raw_result["ID_2"].duplicated(keep=False)
    if bad.any():
        if not quarantine:
            raise ValueError("Duplicate parcel ID_2 across cadastral districts")
        removed = raw_result.loc[bad]
        for district_code in sorted(removed["KATUZE_KOD"].astype(str).unique()):
            count = int((removed["KATUZE_KOD"].astype(str) == district_code).sum())
            cross_removed_counts[district_code] = (
                cross_removed_counts.get(district_code, 0) + count
            )
            _append_issue(
                issues,
                "duplicate_key_quarantined",
                f"cadastre_{district_code}",
                Value.REJECTED,
                count,
                "Residual parcels with ID_2 duplicated across cadastral districts quarantined",
                distinct_keys=int(
                    removed.loc[
                        removed["KATUZE_KOD"].astype(str) == district_code, "ID_2"
                    ].nunique()
                ),
                cadastral_code=district_code,
                cross_district=True,
            )
        raw_result = raw_result.loc[~bad].reset_index(drop=True)
        if raw_result.empty:
            result = raw_result
        else:
            result = polygon_layer(
                raw_result, municipality_code + " parcels", "ID_2", allow_empty=True
            )
    else:
        result = polygon_layer(
            raw_result, municipality_code + " parcels", "ID_2", allow_empty=True
        )
    overlap_matrix = _pairwise_overlaps(
        result, SLIVER_M2, different_group=result["KATUZE_KOD"].astype(str)
    )
    if overlap_matrix["cross_group_pairs"] > 0:
        _append_issue(
            issues,
            "parcel_cross_district_overlap",
            "PARCELY_KN_P",
            Value.LIMITED,
            overlap_matrix["cross_group_pairs"],
            "Parcels in different cadastral districts overlap above sliver threshold",
            overlap_area_m2=overlap_matrix["cross_group_m2"],
        )
    audit = []
    for code in district_codes:
        if code in local_frames:
            row = next(
                (item for item in districts.itertuples(index=False) if str(item.KOD) == code),
                None,
            )
            local = local_frames[code]
            pre = _district_audit(row, code, f"cadastre_{code}", local)
            accepted = (
                result[result["KATUZE_KOD"].astype(str) == code]
                if not result.empty
                else result
            )
            if accepted is not None and not accepted.empty:
                final = _district_audit(row, code, f"cadastre_{code}", accepted)
                final["records_raw"] = raw_counts.get(code)
                final["raw_geometry_record_count"] = raw_counts.get(code)
                final["accepted_geometry_record_count"] = len(accepted)
                final["geometry_inventory_complete"] = bool(
                    raw_counts.get(code) == len(accepted)
                )
                final["records_pre_cross_district_quarantine"] = pre["records"]
                final["pre_quarantine_coverage_of_ruian_district_pct"] = pre[
                    "coverage_of_ruian_district_pct"
                ]
                final["pre_quarantine_outside_ruian_district_m2"] = pre[
                    "outside_ruian_district_m2"
                ]
                final["pre_quarantine_overlapping_parcel_m2"] = pre[
                    "overlapping_parcel_m2"
                ]
                final["removed_cross_district_duplicates"] = cross_removed_counts.get(code, 0)
                final["cross_district_quarantined_records"] = cross_removed_counts.get(code, 0)
                final["membership_excluded_count"] = membership_excluded_counts.get(code, 0)
                entry = final
            else:
                entry = _rejected_geometry_audit(
                    code,
                    f"cadastre_{code}",
                    raw_counts.get(code),
                    0,
                    cross_removed_counts.get(code, 0),
                    reason="all_records_excluded",
                )
                entry["records_pre_cross_district_quarantine"] = pre["records"]
                entry["pre_quarantine_coverage_of_ruian_district_pct"] = pre[
                    "coverage_of_ruian_district_pct"
                ]
                entry["membership_excluded_count"] = membership_excluded_counts.get(code, 0)
        elif code in audit_by_code:
            entry = dict(audit_by_code[code])
            if entry.get("raw_geometry_record_count") is None and raw_counts.get(code) is not None:
                entry["raw_geometry_record_count"] = raw_counts.get(code)
                entry["records_raw"] = raw_counts.get(code)
        else:
            entry = audit_by_code.get(
                code,
                {
                    "source_id": f"cadastre_{code}",
                    "cadastral_code": code,
                    "status": Value.UNAVAILABLE,
                    "records": None,
                    "raw_geometry_record_count": None,
                    "accepted_geometry_record_count": None,
                    "geometry_inventory_complete": False,
                },
            )
        audit.append(entry)
    return result, audit


def parcel_attributes(
    path,
    district_code,
    municipality_code,
    *,
    repair=False,
    quarantine=False,
    issues=None,
    validate_coordinates=False,
    raw_frame=None,
    exclude_ids=None,
):
    """Read and validate cadastral parcel attributes without owner fields."""
    columns = list(PARCEL_ATTRIBUTE_COLUMNS)
    if raw_frame is None:
        raw_frame = parcel_attribute_inventory(path, district_code)
    else:
        raw_frame = raw_frame.copy()
    if exclude_ids:
        identifier = _normalised_ids(raw_frame["ID_2"]) if "ID_2" in raw_frame else pd.Series(
            [], index=raw_frame.index
        )
        raw_frame = raw_frame.loc[~identifier.isin(set(exclude_ids))].reset_index(drop=True)
    if raw_frame.empty:
        return pd.DataFrame(columns=columns)
    frame = validate_layer(
        raw_frame,
        f"cadastre_{district_code}_attributes",
        METRIC_CRS,
        {"Point"},
        "ID_2",
        allow_empty=quarantine,
        repair=repair,
        quarantine=quarantine,
        issues=issues,
    )
    if validate_coordinates:
        coordinate_extent(frame, f"cadastre_{district_code}_attributes")
    membership = frame["KATUZE_KOD"].astype(str).eq(str(district_code))
    if not membership.all():
        if not quarantine:
            raise ValueError(
                f"cadastre_{district_code}: attribute records outside declared cadastral district"
            )
        _append_issue(
            issues,
            "attribute_membership_excluded",
            f"cadastre_{district_code}_attributes",
            Value.REJECTED,
            int((~membership).sum()),
            "Attribute records outside declared cadastral district excluded",
        )
        frame = frame.loc[membership].reset_index(drop=True)
    return frame[columns].copy()

def settlement_context(settlements, points):
    parts = points["CO_B"].set_index("KOD")["NAZEV"]
    joined = gpd.sjoin(
        points["ADRM_B"][["COBCE_KOD", "geometry"]],
        settlements[["KOD", "KATUZE_KOD", "geometry"]],
        predicate="within",
    )
    joined = joined[joined["COBCE_KOD"].isin(parts.index)]
    by_zsj = joined.groupby("KOD")["COBCE_KOD"].agg(set)
    by_district = joined.groupby("KATUZE_KOD")["COBCE_KOD"].agg(set)
    result = settlements.copy()
    result["part_codes"] = [
        sorted(by_zsj.get(row.KOD, by_district.get(row.KATUZE_KOD, set())))
        for row in result.itertuples()
    ]
    result["part_basis"] = [
        "address_points_in_zsj"
        if row.KOD in by_zsj
        else "address_points_in_same_cadastre"
        if row.KATUZE_KOD in by_district
        else "unavailable"
        for row in result.itertuples()
    ]
    return result, parts
