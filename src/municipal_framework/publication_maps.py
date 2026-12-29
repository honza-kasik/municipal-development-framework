"""Map layers of a composed website."""

# ruff: noqa: E501

from __future__ import annotations

import json
import math
import re
from collections import Counter

from municipal_framework import (
    services_publication,
)
from municipal_framework.cz.spatial_planning_sources import _bpej_epoch_date
from municipal_framework.profile import sha256
from municipal_framework.publication_common import (
    RESIDENTIAL_ACCEPTED_STATUSES,
    SOIL_PROTECTION_CLASSES,
    PublicationContext,
    _load_json,
    _number,
    _spatial_dates_text,
    _upstream_csv,
    services_publication_data,
)
from municipal_framework.publication_pages.maps import (
    _base_map_style,
    _constraint_catalog_status,
    _map_style,
)
from municipal_framework.publication_pages.services import (
    _services_dates_text,
)
from municipal_framework.publication_pages.spatial_planning import (
    CONSTRAINT_LAYER_LABELS_CS,
    CONSTRAINT_STATUS_LABELS_CS,
)

SAFE_LAYER_PROPERTIES = {
    "municipality_boundary": (
        "municipality_name",
        "municipality_code",
        "district",
        "reference_date",
        "status",
    ),
    "cadastral_districts": (
        "cadastral_code",
        "cadastral_name",
        "ruian_reference_date",
        "reference_date",
        "status",
        "temporal_compatibility",
    ),
    "settlement_units": (
        "zsj_code",
        "zsj_name",
        "cadastral_code",
        "cadastral_name",
        "related_municipality_part_codes_inferred",
        "spatial_inference_basis",
        "reference_date",
        "status",
        "temporal_compatibility",
    ),
    "parcels": (
        "parcel_id",
        "cadastral_code",
        "land_category_code",
        "category_status",
        "reference_date",
        "status",
        "temporal_compatibility",
    ),
    "building_points": (
        "building_id",
        "building_use",
        "residential_type",
        "completion_year",
        "dwelling_count",
        "geometry_status",
        "reference_date",
        "status",
        "temporal_compatibility",
    ),
    "development_areas": (
        "area_id",
        "area_name",
        "area_type",
        "plan_id",
        "plan_name",
        "plan_status",
        "applicable_as_of",
        "effective_date",
        "functional_use",
        "residential_eligible",
        "residential_eligibility_status",
        "capacity_eligibility_status",
        "capacity_eligibility_reason",
        "applicable_constraint_coverage_status",
        "rule_conditionality_status",
        "area_specific_regulation_status",
        "regulation_status",
        "status",
        "temporal_compatibility",
    ),
    "constraint_layers": (
        "constraint_descriptor_id",
        "constraint_family",
        "constraint_layer_id",
        "constraint_layer_name",
        "constraint_source_id",
        "constraint_feature_uid",
        "source_feature_id",
        "legal_status",
        "legal_basis",
        "designation_status",
        "construction_effect",
        "coverage_semantics",
        "source_reference_date",
        "source_date_status",
        "status",
    ),
    "combined_constraints": (
        "combined_constraint_uid",
        "constraint_layer_count",
        "legal_status",
        "coverage_status",
        "status",
    ),
    "capacity_areas": (
        "capacity_area_uid",
        "area_id",
        "area_name",
        "area_type",
        "plan_id",
        "functional_use_class",
        "functional_use_code",
        "residential_opportunity_type",
        "residential_eligibility_status",
        "capacity_status",
        "capacity_eligibility_status",
        "capacity_eligibility_reason",
        "rule_conditionality_status",
        "area_specific_regulation_status",
        "applicable_constraint_coverage_status",
        "existing_dwelling_count",
        "scenario_version",
        "status",
    ),
    "residential_areas": (
        "residential_area_uid",
        "area_id",
        "area_name",
        "area_type",
        "plan_id",
        "functional_use_class",
        "functional_use_code",
        "residential_eligible",
        "residential_eligibility_status",
        "residential_eligibility_conditions",
        "residential_opportunity_type",
        "capacity_relevant",
        "capacity_eligibility_status",
        "capacity_eligibility_reason",
        "rule_conditionality_status",
        "area_specific_regulation_status",
        "applicable_constraint_coverage_status",
        "status",
    ),
}

MAP_LAYER_SPECS = {
    "spatial": (
        ("municipality_boundary", "Hranice obce", "polygon", True, "#1b64be"),
        ("cadastral_districts", "Katastrální území", "polygon", True, "#486581"),
        ("settlement_units", "Sídelní jednotky (ZSJ)", "polygon", False, "#7a5ea7"),
        ("parcels", "Parcely", "polygon", False, "#be8a2f"),
        ("building_points", "Registrované budovy", "point", False, "#a34964"),
    ),
    "spatial-planning": (
        ("development_areas", "Územní plán", "polygon", True, "#007a68"),
        ("constraint_layers", "Vrstvy omezení", "polygon", False, "#d06b2c"),
        ("combined_constraints", "Kombinované překryvy omezení", "polygon", False, "#8a4b00"),
    ),
    "spatial-capacity": (
        ("capacity_areas", "Plochy posuzované pro výstavbu", "polygon", False, "#c43c86"),
        ("residential_areas", "Plochy s přípustným bydlením", "polygon", False, "#2a7f62"),
    ),
}
SOIL_PROTECTION_TITLE = "Ochrana zemědělské půdy – BPEJ (třídy ochrany půdy I–V)"
FLOOD_ACTIVE_TITLE = "Aktivní zóna záplavového území"
FLOOD_Q100_TITLE = "Záplavové území Q100"
MAP_PATTERN_LABELS_CS = {
    "hatch_dense": "husté šikmé čáry",
    "hatch": "husté šikmé čáry",
    "diagonal": "šikmé čáry",
    "diagonal_reverse": "šikmé čáry opačným směrem",
    "crosshatch": "křížová mřížka",
    "dots": "tečky",
    "horizontal": "vodorovné čáry",
    "vertical": "svislé čáry",
}
MAP_DASH_LABELS_CS = {
    "": "plný obrys",
    "10 4": "dlouze přerušovaný obrys",
    "12 4": "dlouze přerušovaný obrys",
    "8 4": "přerušovaný obrys",
    "7 4": "přerušovaný obrys",
    "7 3": "přerušovaný obrys",
    "6 3": "přerušovaný obrys",
    "6 3 2 3": "čárka a tečka",
    "4 3": "krátce přerušovaný obrys",
    "3 3": "tečkovaný obrys",
    "2 5": "řídký tečkovaný obrys",
    "1 3": "jemný tečkovaný obrys",
}
SOIL_CLASS_STYLES = {
    "I": {
        "fill": "#8b1e1e",
        "fill_opacity": 0.16,
        "stroke": "#8b1e1e",
        "stroke_width": 3.2,
        "stroke_dasharray": "",
        "pattern": "hatch_dense",
    },
    "II": {
        "fill": "#b45309",
        "fill_opacity": 0.16,
        "stroke": "#b45309",
        "stroke_width": 3.0,
        "stroke_dasharray": "12 4",
        "pattern": "crosshatch",
    },
    "III": {
        "fill": "#5f7f1f",
        "fill_opacity": 0.14,
        "stroke": "#5f7f1f",
        "stroke_width": 2.0,
        "stroke_dasharray": "8 4",
        "pattern": "diagonal",
    },
    "IV": {
        "fill": "#1f7a6b",
        "fill_opacity": 0.14,
        "stroke": "#1f7a6b",
        "stroke_width": 2.0,
        "stroke_dasharray": "3 3",
        "pattern": "dots",
    },
    "V": {
        "fill": "#4d648d",
        "fill_opacity": 0.14,
        "stroke": "#4d648d",
        "stroke_width": 2.0,
        "stroke_dasharray": "2 5",
        "pattern": "diagonal_reverse",
    },
    "neuvedena": {
        "fill": "#6b7280",
        "fill_opacity": 0.12,
        "stroke": "#6b7280",
        "stroke_width": 1.6,
        "stroke_dasharray": "1 3",
        "pattern": "dots",
    },
}
FLOOD_LAYER_STYLES = {
    "flood_active_zone": {
        "fill": "#b3261e",
        "fill_opacity": 0.16,
        "stroke": "#b3261e",
        "stroke_width": 3.0,
        "stroke_dasharray": "",
        "pattern": "horizontal",
    },
    "flood_q100": {
        "fill": "#1f5fa8",
        "fill_opacity": 0.16,
        "stroke": "#1f5fa8",
        "stroke_width": 2.6,
        "stroke_dasharray": "10 4",
        "pattern": "vertical",
    },
    "flood_q20": {
        "fill": "#6d4aa3",
        "fill_opacity": 0.14,
        "stroke": "#6d4aa3",
        "stroke_width": 2.0,
        "stroke_dasharray": "6 3 2 3",
        "pattern": "crosshatch",
    },
    "flood_q5": {
        "fill": "#0f766e",
        "fill_opacity": 0.14,
        "stroke": "#0f766e",
        "stroke_width": 1.8,
        "stroke_dasharray": "3 3",
        "pattern": "vertical",
    },
    "flood_q500": {
        "fill": "#64748b",
        "fill_opacity": 0.12,
        "stroke": "#64748b",
        "stroke_width": 1.6,
        "stroke_dasharray": "1 3",
        "pattern": "horizontal",
    },
}
PLAN_LAYER_TITLE = "Územní plán"
CAPACITY_LAYER_TITLE = "Plochy posuzované pro výstavbu"
RESIDENTIAL_PERMITTED_TITLE = "Plochy s přípustným bydlením"
RESIDENTIAL_CONDITIONAL_TITLE = "Plochy s podmíněnou přípustností bydlení"
OVERLAP_ASSESSMENT_NOTE = (
    "Vizuální překryv v mapě ukazuje pouze vzájemnou polohu zobrazených vrstev; není "
    "právním závěrem ani rozhodnutím o způsobilosti k výstavbě. Právní závěry a "
    "způsobilost k výstavbě vycházejí z příslušných ověřených podkladů."
)
RESIDENTIAL_CLASS_LABELS = {
    "existing_stabilized_residential": "stávající obytné plochy",
    "designated_development": "rozvojové plochy bydlení",
    "redevelopment_transformation": "přestavbové plochy bydlení",
    "other": "ostatní plochy s přípustným bydlením",
}
RESIDENTIAL_CLASS_STYLES = {
    "existing_stabilized_residential": {
        "fill": "#2a7f62",
        "fill_opacity": 0.13,
        "stroke": "#2a7f62",
        "stroke_width": 2.3,
        "stroke_dasharray": "",
        "pattern": "diagonal",
    },
    "designated_development": {
        "fill": "#a16207",
        "fill_opacity": 0.13,
        "stroke": "#a16207",
        "stroke_width": 2.3,
        "stroke_dasharray": "8 4",
        "pattern": "hatch_dense",
    },
    "redevelopment_transformation": {
        "fill": "#9d174d",
        "fill_opacity": 0.13,
        "stroke": "#9d174d",
        "stroke_width": 2.3,
        "stroke_dasharray": "6 3 2 3",
        "pattern": "crosshatch",
    },
    "other": {
        "fill": "#0e7490",
        "fill_opacity": 0.12,
        "stroke": "#0e7490",
        "stroke_width": 2.0,
        "stroke_dasharray": "4 3",
        "pattern": "dots",
    },
}
RESIDENTIAL_CONDITIONAL_STYLE = {
    "fill": "#92400e",
    "fill_opacity": 0.10,
    "stroke": "#92400e",
    "stroke_width": 2.0,
    "stroke_dasharray": "3 3",
    "pattern": "dots",
}

OTHER_CONSTRAINT_STYLE_PALETTE = (
    ("#2f7d32", "diagonal", "8 4"),
    ("#0e7490", "dots", "3 3"),
    ("#7c3aed", "crosshatch", "10 4"),
    ("#9a5b13", "horizontal", "6 3"),
    ("#1f4e79", "vertical", "4 3"),
    ("#6b21a8", "diagonal_reverse", "2 5"),
    ("#0f766e", "hatch_dense", ""),
    ("#7f1d1d", "diagonal", "12 4"),
)


def _style_pattern_label(style):
    style = style or {}
    pattern = style.get("pattern") or ""
    if pattern:
        label = "vzor: " + MAP_PATTERN_LABELS_CS.get(pattern, pattern)
    else:
        label = "jednolitá průsvitná výplň"
    dash = str(style.get("stroke_dasharray") or "")
    if dash and dash not in MAP_DASH_LABELS_CS:
        dash_label = f"přerušovaný obrys ({dash})"
    else:
        dash_label = MAP_DASH_LABELS_CS.get(dash, "přerušovaný obrys")
    return label + "; " + dash_label


def _other_constraint_style(index):
    color, pattern, dash = OTHER_CONSTRAINT_STYLE_PALETTE[
        index % len(OTHER_CONSTRAINT_STYLE_PALETTE)
    ]
    return _map_style(color, pattern=pattern, dash=dash, width=1.8, opacity=0.14)


def _map_layer_description(layer_name):
    descriptions = {
        "municipality_boundary": "Hranice obce podle ověřených územních dat.",
        "cadastral_districts": "Katastrální území podle ověřených územních dat.",
        "settlement_units": "Sídelní jednotky (ZSJ) podle ověřených územních dat.",
        "parcels": "Parcely podle ověřených katastrálních dat. Registrovaná kategorie pozemku není fyzickým pokryvem ani skutečným využitím území a volný rozvojový pozemek z ní nelze odvodit.",
        "building_points": "Registrované budovy podle ověřených územních dat; bod nevyjadřuje, zda je budova obydlená.",
        "development_areas": "Územní plán – všechny ověřené použitelné plochy účinného územního plánu bez ohledu na to, zda připouštějí bydlení. Plocha územního plánu není automaticky volný stavební pozemek. Pro bydlení použijte samostatný přepínač Plochy s přípustným bydlením. " + OVERLAP_ASSESSMENT_NOTE,
        "combined_constraints": "Kombinované překryvy ověřených vrstev omezení. " + OVERLAP_ASSESSMENT_NOTE,
        "capacity_areas": "Plochy posuzované pro výstavbu z ověřené vrstvy kapacitního modelu. U vybrané plochy se zobrazí ověřený důvod zařazení do modelu, pokud je v datech doložen. Nejde o potvrzení stavební připravenosti ani zaručené výstavby. " + OVERLAP_ASSESSMENT_NOTE,
        "residential_areas": "Plochy s ověřenou přípustností bydlení podle ověřených plánovacích a kapacitních podkladů. " + OVERLAP_ASSESSMENT_NOTE,
    }
    return descriptions.get(layer_name, "Ověřená geoprostorová vrstva převzatá z ověřeného běhu.")


def _map_layer_validity_note(domain, layer_name, dates, snapshot):
    if domain == "spatial-planning" and layer_name != "constraint_layers":
        text = _spatial_dates_text(dates or {})
        return (
            "Referenční data plánovací vrstvy: " + text + "."
            if text
            else "Plánovací vrstva nemá v ověřených datech uvedené referenční datum."
        )
    if domain == "spatial-capacity":
        text = _spatial_dates_text(dates or {})
        return (
            "Referenční data kapacitní vrstvy: " + text + "."
            if text
            else "Kapacitní vrstva nemá v ověřených datech uvedené referenční datum."
        )
    text = _spatial_dates_text(dates or {}) if dates else ""
    if text:
        return "Referenční data vrstvy: " + text + "."
    if snapshot:
        return "Referenční datum vrstvy: " + str(snapshot) + "."
    return "Vrstva nemá v ověřených datech uvedené datum platnosti."


def _map_layer_coverage_note(layer_name, base_note):
    if layer_name in {
        "residential_areas",
        "residential_permitted",
        "residential_conditional",
        "development_areas",
        "capacity_areas",
        "combined_constraints",
    }:
        return base_note + " " + OVERLAP_ASSESSMENT_NOTE
    return base_note


def _safe_text(value):
    if value is None:
        return ""
    return str(value)


def _upstream_geojson(upstream: dict, domain: str, name: str):
    item = upstream.get(domain)
    if not item:
        return None
    path = item["result_dir"] / name
    if not path.is_file():
        return None
    files = item["candidate"].get("analytical_files") or {}
    if name not in files or sha256(path) != files[name]:
        raise ValueError(f"Upstream {domain} geospatial file hash differs: {name}")
    payload = _load_json(path)
    if not isinstance(payload, dict) or payload.get("type") != "FeatureCollection":
        raise ValueError(f"Upstream {domain} geospatial layer {name} is not a FeatureCollection")
    if not isinstance(payload.get("features"), list):
        raise ValueError(f"Upstream {domain} geospatial layer {name} lacks features list")
    return payload


# ---------------------------------------------------------------------- maps


def _iter_points(geometry):
    if not isinstance(geometry, dict):
        return
    gtype = geometry.get("type")
    coords = geometry.get("coordinates")
    if gtype == "Point":
        yield coords
    elif gtype == "MultiPoint":
        yield from (coords or [])
    elif gtype in {"LineString", "MultiLineString"}:
        seq = coords or []
        if gtype == "LineString":
            seq = [seq]
        for line in seq:
            yield from (line or [])
    elif gtype in {"Polygon", "MultiPolygon"}:
        polys = coords or []
        if gtype == "Polygon":
            polys = [polys]
        for poly in polys:
            for ring in poly or []:
                yield from (ring or [])
    elif gtype == "GeometryCollection":
        for part in geometry.get("geometries") or []:
            yield from _iter_points(part)


def _validate_coordinate(point, source):
    if not isinstance(point, (list, tuple)) or len(point) < 2:
        raise ValueError(f"Invalid coordinate in {source}")
    lon, lat = _number(point[0]), _number(point[1])
    if lon is None or lat is None or not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise ValueError(f"Invalid geospatial coordinate in {source}")
    return lon, lat


def _rdp(points, tolerance):
    if len(points) <= 2:
        return points
    start, end = points[0], points[-1]
    dx, dy = end[0] - start[0], end[1] - start[1]
    denom = dx * dx + dy * dy
    max_dist = -1.0
    index = 0
    for i in range(1, len(points) - 1):
        px, py = points[i]
        if denom == 0:
            dist = math.hypot(px - start[0], py - start[1])
        else:
            t = max(0.0, min(1.0, ((px - start[0]) * dx + (py - start[1]) * dy) / denom))
            dist = math.hypot(px - (start[0] + t * dx), py - (start[1] + t * dy))
        if dist > max_dist:
            max_dist = dist
            index = i
    if max_dist <= tolerance:
        return [start, end]
    left = _rdp(points[: index + 1], tolerance)
    right = _rdp(points[index:], tolerance)
    return left[:-1] + right


def _project_coords(points, bounds, width=1000, height=650):
    min_lon, min_lat, max_lon, max_lat = bounds
    mid_lat = math.radians((min_lat + max_lat) / 2.0)
    coslat = max(0.05, math.cos(mid_lat))
    span_x = max(1e-9, (max_lon - min_lon) * coslat)
    span_y = max(1e-9, max_lat - min_lat)
    scale = min((width - 24) / span_x, (height - 24) / span_y)
    offset_x = (width - span_x * scale) / 2.0
    offset_y = (height - span_y * scale) / 2.0
    projected = [
        (offset_x + (lon - min_lon) * coslat * scale, offset_y + (max_lat - lat) * scale)
        for lon, lat in points
    ]
    return projected


def _ring_path(ring, bounds, tolerance, width, height):
    projected = _project_coords(ring, bounds, width, height)
    # Deterministic presentation-only simplification; never used to recompute areas.
    simplified = _rdp(projected, tolerance)
    if len(simplified) < 4:
        simplified = projected
    if simplified[0] != simplified[-1] and len(simplified) > 1:
        simplified.append(simplified[0])
    coords = [f"{round(x, 1):.1f} {round(y, 1):.1f}" for x, y in simplified]
    return "M" + "L".join(coords) + "Z"


def _geometry_to_paths(geometry, bounds, tolerance, width, height):
    if not isinstance(geometry, dict):
        return None, None, None
    gtype = geometry.get("type")
    coords = geometry.get("coordinates")
    if gtype == "Polygon":
        rings = []
        for ring in coords or []:
            if not ring:
                continue
            clean = [_validate_coordinate(pt, "polygon") for pt in ring]
            if clean:
                rings.append(_ring_path(clean, bounds, tolerance, width, height))
        return "polygon", "".join(rings), None
    if gtype == "MultiPolygon":
        rings = []
        for poly in coords or []:
            for ring in poly or []:
                if not ring:
                    continue
                clean = [_validate_coordinate(pt, "multipolygon") for pt in ring]
                if clean:
                    rings.append(_ring_path(clean, bounds, tolerance, width, height))
        return "polygon", "".join(rings), None
    if gtype == "Point":
        lon, lat = _validate_coordinate(coords, "point")
        x, y = _project_coords([(lon, lat)], bounds, width, height)[0]
        return "point", None, (round(x, 1), round(y, 1))
    if gtype == "MultiPoint":
        points = []
        for pt in coords or []:
            lon, lat = _validate_coordinate(pt, "multipoint")
            x, y = _project_coords([(lon, lat)], bounds, width, height)[0]
            points.append((round(x, 1), round(y, 1)))
        return "points", None, points
    if gtype == "GeometryCollection":
        paths = []
        points = []
        for part in geometry.get("geometries") or []:
            kind, path, point = _geometry_to_paths(part, bounds, tolerance, width, height)
            if path:
                paths.append(path)
            if kind == "point" and point:
                points.append(point)
            elif kind == "points" and point:
                points.extend(point)
        if paths:
            return "polygon", "".join(paths), None
        if points:
            return "points", None, points
        return None, None, None
    return None, None, None


def _constraint_group_identity(props):
    props = props or {}
    source_id = str(props.get("constraint_source_id") or props.get("source_id") or "").strip()
    layer_id = str(props.get("constraint_layer_id") or "").strip()
    descriptor = str(props.get("constraint_descriptor_id") or "").strip()
    layer_name = str(props.get("constraint_layer_name") or "").strip()
    family = str(props.get("constraint_family") or "").strip().lower()
    if (
        family == "soil"
        or source_id == "bpej"
        or layer_id.startswith("soil_bpej")
        or descriptor.startswith("bpej:")
        or "bpej" in layer_name.lower()
    ):
        protection_class = "neuvedena"
        for value in (layer_id, descriptor, layer_name):
            match = re.search(r"soil_bpej_class_([IVX]+)", value, re.I) or re.search(
                r"třída ochrany\s+([IVX]+)", value, re.I
            )
            if match:
                candidate = match.group(1).upper()
                if candidate in SOIL_PROTECTION_CLASSES:
                    protection_class = candidate
                    break
        catalog_key = (
            "soil_class:" + protection_class
            if protection_class in SOIL_PROTECTION_CLASSES
            else "soil_class:neuvedena"
        )
        return {
            "kind": "soil",
            "key": "soil_protection",
            "class": protection_class,
            "period": None,
            "title": SOIL_PROTECTION_TITLE,
            "ui_group": "soil_protection",
            "catalog_key": catalog_key,
            "family": "soil",
            "source_id": source_id or "bpej",
        }
    if (
        family == "flood"
        or source_id.startswith("flood_")
        or layer_id.startswith("flood_")
        or descriptor.startswith("flood_")
    ):
        combined = " ".join((source_id, layer_id, descriptor, layer_name)).lower()
        if "active_zone" in combined or "aktivní zóna" in combined:
            return {
                "kind": "flood_active",
                "key": "flood_active_zone",
                "class": None,
                "period": None,
                "title": FLOOD_ACTIVE_TITLE,
                "ui_group": "flood_primary",
                "catalog_key": "flood_active_zone",
                "family": "flood",
                "source_id": source_id or "flood_active_zone",
            }
        period = None
        match = re.search(r"flood_q(\d+)", combined) or re.search(
            r"periodicitou\s+(\d+)\s+let", combined
        )
        if match:
            period = int(match.group(1))
        elif "q100" in combined or "100 let" in combined:
            period = 100
        if period == 100:
            return {
                "kind": "flood_return",
                "key": "flood_q100",
                "class": None,
                "period": 100,
                "title": FLOOD_Q100_TITLE,
                "ui_group": "flood_primary",
                "catalog_key": "flood_q100",
                "family": "flood",
                "source_id": source_id or "flood_q100",
            }
        if period is not None:
            key = f"flood_q{period}"
            return {
                "kind": "flood_return",
                "key": key,
                "class": None,
                "period": period,
                "title": f"Záplavové území Q{period}",
                "ui_group": "flood_secondary",
                "catalog_key": key,
                "family": "flood",
                "source_id": source_id or key,
            }
        return {
            "kind": "flood_return",
            "key": "flood_other",
            "class": None,
            "period": None,
            "title": layer_name or "Záplavové území",
            "ui_group": "flood_secondary",
            "catalog_key": "flood_other",
            "family": "flood",
            "source_id": source_id or "flood_other",
        }
    base_key = (
        layer_id
        or descriptor.split(":", 1)[0]
        or source_id
        or layer_name
        or "constraint"
    )
    base_key = re.sub(r"[^A-Za-z0-9_-]+", "_", base_key).strip("_") or "constraint"
    key = "other:" + base_key
    title = (
        layer_name
        or CONSTRAINT_LAYER_LABELS_CS.get(source_id)
        or CONSTRAINT_LAYER_LABELS_CS.get(layer_id)
        or source_id
        or "Ověřené omezení"
    )
    return {
        "kind": "other",
        "key": key,
        "class": None,
        "period": None,
        "title": title,
        "ui_group": "other_constraints",
        "catalog_key": key,
        "family": family or "other",
        "source_id": source_id or base_key,
    }


def _constraint_soil_enrichment(props, protection_class):
    extra = {"soil_protection_class": protection_class}
    code = str(props.get("bpej_code") or "").strip()
    raw_props = None
    raw_json = props.get("source_properties_json")
    if isinstance(raw_json, dict):
        raw_props = raw_json
    elif isinstance(raw_json, str) and raw_json.strip():
        try:
            parsed = json.loads(raw_json)
        except (TypeError, ValueError):
            parsed = None
        if isinstance(parsed, dict):
            raw_props = parsed
    if raw_props is not None:
        if not code:
            raw_code = raw_props.get("nazev")
            if isinstance(raw_code, str):
                code = raw_code.strip()
        valid_from, from_status = _bpej_epoch_date(raw_props.get("platiod"))
        valid_to, to_status = _bpej_epoch_date(raw_props.get("platido"))
        if valid_from is not None and from_status == "valid":
            extra["bpej_valid_from"] = valid_from.isoformat()
        if valid_to is not None and to_status == "valid":
            extra["bpej_valid_to"] = valid_to.isoformat()
    if re.fullmatch(r"\d{5}", code):
        extra["bpej_code"] = code
    return extra


def _constraint_legal_label(values):
    labels = []
    for value in sorted({str(item) for item in values if str(item)}):
        labels.append(CONSTRAINT_STATUS_LABELS_CS.get(value, value))
    return ", ".join(labels) if labels else "neuvedeno"


def _constraint_coverage_note_text(
    identity,
    *,
    coverage_statuses,
    coverage_semantics_values,
    row=None,
):
    kind = identity["kind"]
    legal = _constraint_legal_label(
        [row.get("legal_status")] if row and row.get("legal_status") else []
    )
    if kind == "soil":
        text = (
            "BPEJ pokrývá zemědělské půdní jednotky; chybějící polygon neznamená právní "
            "přípustnost využití ani nepřítomnost půdní hodnoty. Třídy I a II jsou vysoce "
            "chráněné, nejsou však automaticky nezastavitelné. Chybějící nebo neúplné "
            "pokrytí není ověřenou nepřítomností jevu. Vizuální překryv v mapě je orientační "
            "a není rozhodnutím o povolení stavby; právní závěry a způsobilost k výstavbě "
            "vycházejí z ověřených podkladů."
        )
        if legal and legal != "neuvedeno":
            text += " Právní stav podle ověřených dat: " + legal + "."
    elif kind == "flood_active":
        text = (
            "Vrstva zobrazuje ověřené vymezení aktivní zóny záplavového území; obsahuje "
            "pouze vyhlášená vymezení, nejde o úplnou hydrologickou mapu rizika. "
            "Vodní toky bez zmapovaného záplavového území v ní nejsou. Chybějící nebo "
            "částečná data nejsou ověřenou nepřítomností jevu. Vizuální překryv v mapě je "
            "orientační screening, není samostatným zákazem výstavby ani rozhodnutím o "
            "povolení; právní závěry a způsobilost k výstavbě vycházejí z ověřených "
            "podkladů a ověřte konkrétní rozhodnutí vodoprávního úřadu."
        )
        if legal and legal != "neuvedeno":
            text += " Právní stav podle ověřených dat: " + legal + "."
    elif kind == "flood_return":
        text = (
            "Vrstva zobrazuje ověřenou vrstvu záplavového území pro zvolenou návratovou "
            "dobu. Obsahuje pouze vyhlášená vymezení, nejde o úplnou hydrologickou mapu "
            "rizika; vodní toky bez zmapovaného záplavového území v ní nejsou. "
            "Chybějící nebo částečná data nejsou ověřenou nepřítomností jevu. Vizuální "
            "překryv v mapě je orientační a není samostatným zákazem výstavby ani "
            "rozhodnutím o povolení; právní závěry a způsobilost k výstavbě vycházejí z "
            "ověřených podkladů."
        )
        if legal and legal != "neuvedeno":
            text += " Právní stav podle ověřených dat: " + legal + "."
    else:
        semantics = []
        for value in sorted(str(item) for item in coverage_semantics_values if str(item)):
            semantics.append(
                {
                    "complete_registry": "úplný registr",
                    "complete_cadastral_inventory": "úplný katastrální inventář",
                    "declared_designations_only": "pouze vyhlášená vymezení",
                    "complete_national_agricultural_mapping": "úplné národní mapování",
                    "not_publicly_available": "veřejně nedostupné",
                }.get(value, value)
            )
        text = "Ověřená vrstva omezení převzatá z ověřeného běhu."
        if semantics:
            text += " Význam pokrytí: " + ", ".join(semantics) + "."
        text += (
            " Chybějící nebo částečná vrstva není ověřenou nepřítomností omezení. "
            "Vizuální překryv v mapě je orientační a není rozhodnutím o stavebním povolení; "
            "právní závěry a způsobilost k výstavbě vycházejí z ověřených podkladů."
        )
        if legal and legal != "neuvedeno":
            text += " Právní stav podle ověřených dat: " + legal + "."
    statuses = [str(item) for item in coverage_statuses if str(item)]
    if statuses and any(item != "available_with_overlap" for item in statuses):
        text += " Stav ověřeného pokrytí: " + "; ".join(
            sorted({_constraint_catalog_status({"coverage_status": item})[1] for item in statuses})
        ) + "."
    return text


def _constraint_validity_note_text(identity, *, statuses, known_values):
    if identity["kind"] in {"flood_active", "flood_return"}:
        if "service_metadata_undated" in statuses or not any(known_values):
            return (
                "Zdroj této záplavové vrstvy nemá v ověřených datech uvedeno datum platnosti "
                "(jde o nedatovaný stav služby). Datum sestavení webu ani datum územního "
                "plánu nejsou datem platnosti vrstvy."
            )
        return (
            "Datum platnosti vrstvy není v ověřených datech doloženo jako souhrnné datum; "
            "datum sestavení webu ani datum územního plánu nejsou datem platnosti vrstvy."
        )
    if identity["kind"] == "soil":
        return (
            "Platnost jednotlivých BPEJ prvků je podle jejich zdrojových atributů; "
            "souhrnné datum platnosti vrstvy není v datech doloženo. Datum sestavení webu "
            "ani datum územního plánu nejsou datem platnosti vrstvy."
        )
    if "service_metadata_undated" in statuses or not any(known_values):
        return (
            "Zdroj vrstvy nemá v ověřených datech uvedeno datum platnosti; datum "
            "sestavení webu ani datum územního plánu nejsou datem platnosti vrstvy."
        )
    if "phase8a_field_level_reference_dates" in statuses:
        return (
            "Referenční data jsou u jednotlivých prvků převzata z ověřené fáze 8A "
            "(katastrální data); souhrnné datum platnosti vrstvy není použito."
        )
    return (
        "Platnost nebo referenční data jsou uvedena u jednotlivých prvků podle ověřeného "
        "zdroje; datum sestavení webu ani datum územního plánu nejsou datem platnosti vrstvy."
    )


def _constraint_layer_description(identity, *, legal_statuses, designation_statuses):
    legal = _constraint_legal_label(legal_statuses)
    if identity["kind"] == "flood_active":
        text = (
            "Aktivní zóna záplavového území. Zobrazuje ověřené vymezení aktivní zóny "
            "záplavového území. Vizuální překryv v mapě pouze ukazuje vzájemnou polohu "
            "vrstev; právní závěry a způsobilost k výstavbě vycházejí z příslušných "
            "ověřených podkladů."
        )
    elif identity["kind"] == "flood_return":
        period = identity.get("period")
        if period == 100:
            text = (
                "Záplavové území Q100. Zobrazuje ověřenou vrstvu záplavového území "
                "s periodicitou 100 let (tzv. stoletá voda)."
            )
        elif period:
            text = (
                f"Záplavové území Q{period}. Zobrazuje ověřenou vrstvu záplavového území "
                f"s periodicitou {period} let."
            )
        else:
            text = (
                "Záplavové území podle návratové doby. Zobrazuje ověřenou vrstvu "
                "záplavového území."
            )
        if "descriptive_return_period_layer" in designation_statuses:
            text += (
                " V ověřených datech je vedena jako popisná vrstva návratové doby, "
                "nikoli jako samostatně ověřené právní vymezení."
            )
        text += (
            " Aktivní zóna záplavového území je samostatný přepínač. Vizuální překryv v mapě "
            "pouze ukazuje vzájemnou polohu vrstev; právní závěry a způsobilost k výstavbě "
            "vycházejí z příslušných ověřených podkladů."
        )
    elif identity["kind"] == "soil":
        text = (
            "Ochrana zemědělské půdy – BPEJ. Zobrazuje ověřené polygony bonitovaných "
            "půdně ekologických jednotek zařazené do tříd ochrany půdy I–V. Třídy "
            "ochrany půdy I a II jsou v mapě i legendě výrazně odlišeny vzorem a "
            "obrysem; jsou vysoce chráněné, nejsou však automaticky nezastavitelné. "
            "U vybraného prvku se zobrazí třída ochrany půdy a kód BPEJ pouze tehdy, "
            "je-li v datech prvku doložen. Vizuální překryv v mapě pouze ukazuje vzájemnou "
            "polohu vrstev; právní závěry a způsobilost k výstavbě vycházejí z příslušných "
            "ověřených podkladů."
        )
    else:
        text = (
            f"{identity['title']}. Ověřená vrstva omezení převzatá z ověřeného běhu. "
            "Vizuální překryv v mapě pouze ukazuje vzájemnou polohu vrstev; právní závěry "
            "a způsobilost k výstavbě vycházejí z příslušných ověřených podkladů."
        )
    if legal and legal != "neuvedeno":
        text += " Právní stav podle ověřených dat: " + legal + "."
    return text


def _constraint_validity_short(identity, *, statuses, known_values):
    if identity["kind"] in {"flood_active", "flood_return"}:
        if "service_metadata_undated" in statuses or not any(known_values):
            return "neuvedeno (zdroj bez data platnosti)"
        return "souhrnné datum platnosti není doloženo"
    if identity["kind"] == "soil":
        return "platnost jednotlivých prvků podle zdrojových atributů"
    if "service_metadata_undated" in statuses or not any(known_values):
        return "neuvedeno (zdroj bez data platnosti)"
    if "phase8a_field_level_reference_dates" in statuses:
        return "referenční data jednotlivých prvků podle fáze 8A"
    return "uvedeno u jednotlivých prvků podle zdroje"


def _filter_sources_for_constraint(all_sources, source_ids):
    if not all_sources:
        return []
    wanted = {str(item) for item in source_ids if item}
    filtered = [
        item
        for item in all_sources
        if isinstance(item, dict) and str(item.get("source_id") or "") in wanted
    ]
    return filtered or list(all_sources)


def _build_constraint_derived_layers(
    context,
    *,
    domain,
    artifact,
    features,
    source_meta_all,
    upstream_meta,
    coverage_rows,
):
    coverage_by_descriptor = {}
    coverage_by_layer = {}
    for row in coverage_rows or []:
        descriptor = str(row.get("constraint_descriptor_id") or "")
        if descriptor:
            coverage_by_descriptor[descriptor] = row
        layer_id = str(row.get("constraint_layer_id") or "")
        if layer_id:
            coverage_by_layer[layer_id] = row
    properties_allowed = SAFE_LAYER_PROPERTIES["constraint_layers"]
    groups = {}
    skipped = []
    for index, feature in enumerate(features):
        if not isinstance(feature, dict):
            continue
        geometry = feature.get("geometry")
        props = feature.get("properties") or {}
        points = list(_iter_points(geometry))
        if not points:
            continue
        clean_points = [_validate_coordinate(pt, f"{domain}/constraint_layers") for pt in points]
        if not clean_points:
            continue
        identity = _constraint_group_identity(props)
        safe_props = {
            key: _safe_text(props.get(key))
            for key in properties_allowed
            if props.get(key) not in (None, "")
        }
        if identity["kind"] == "soil":
            safe_props.update(_constraint_soil_enrichment(props, identity["class"]))
        row = (
            coverage_by_descriptor.get(str(props.get("constraint_descriptor_id") or ""))
            or coverage_by_layer.get(str(props.get("constraint_layer_id") or ""))
        )
        if row:
            safe_props["coverage_status"] = _safe_text(row.get("coverage_status"))
        feature_id = (
            props.get("constraint_feature_uid")
            or props.get("source_feature_id")
            or f"constraint_layers-{index + 1}"
        )
        cleaned = {
            "id": _safe_text(feature_id),
            "geometry": geometry,
            "points": clean_points,
            "properties": safe_props,
            "_identity": identity,
            "_row": row,
            "_raw_props": props,
        }
        group = groups.setdefault(
            identity["key"],
            {
                "identity": identity,
                "features": [],
                "source_ids": set(),
                "legal_statuses": set(),
                "designation_statuses": set(),
                "coverage_statuses": set(),
                "coverage_semantics": set(),
                "source_date_statuses": set(),
                "known_dates": [],
                "rows": [],
                "layer_names": set(),
            },
        )
        group["features"].append(cleaned)
        source_id = identity.get("source_id") or str(props.get("constraint_source_id") or "")
        if source_id:
            group["source_ids"].add(source_id)
        for key, target in (
            ("legal_status", "legal_statuses"),
            ("designation_status", "designation_statuses"),
            ("coverage_semantics", "coverage_semantics"),
            ("source_date_status", "source_date_statuses"),
        ):
            if props.get(key):
                group[target].add(str(props.get(key)))
        if row:
            if row.get("coverage_status"):
                group["coverage_statuses"].add(str(row.get("coverage_status")))
            if row.get("legal_status"):
                group["legal_statuses"].add(str(row.get("legal_status")))
            if row.get("coverage_semantics"):
                group["coverage_semantics"].add(str(row.get("coverage_semantics")))
            if row.get("reference_date_status"):
                group["source_date_statuses"].add(str(row.get("reference_date_status")))
            group["rows"].append(row)
            known = str(row.get("source_date_known") or "").strip().lower() == "true"
            group["known_dates"].append(known)
        if props.get("source_reference_date"):
            group["known_dates"].append(True)
        if props.get("constraint_layer_name"):
            group["layer_names"].add(str(props.get("constraint_layer_name")))
    if not groups:
        return [], skipped
    all_sources = source_meta_all or []
    derived = []
    soil_group = groups.pop("soil_protection", None)
    if soil_group:
        classes_present = sorted(
            {
                feature["_identity"]["class"]
                for feature in soil_group["features"]
                if feature["_identity"]["class"] in SOIL_PROTECTION_CLASSES
            },
            key=lambda value: SOIL_PROTECTION_CLASSES.index(value),
        )
        unknown_present = any(
            feature["_identity"]["class"] not in SOIL_PROTECTION_CLASSES
            for feature in soil_group["features"]
        )
        class_order = {value: index for index, value in enumerate(SOIL_PROTECTION_CLASSES)}
        ordered_features = sorted(
            soil_group["features"],
            key=lambda item: (
                1 if item["_identity"]["class"] not in class_order else 0,
                -class_order.get(item["_identity"]["class"], 0),
                item["id"],
            ),
        )
        for feature in ordered_features:
            feature.pop("_identity", None)
            feature.pop("_row", None)
            feature.pop("_raw_props", None)
        class_styles = {
            value: dict(SOIL_CLASS_STYLES[value])
            for value in classes_present
        }
        if unknown_present:
            class_styles["neuvedena"] = dict(SOIL_CLASS_STYLES["neuvedena"])
        legend = []
        for value in classes_present:
            style = class_styles[value]
            legend.append(
                {
                    "key": value,
                    "label": f"třída ochrany půdy {value}",
                    "style": style,
                    "pattern_label": _style_pattern_label(style),
                }
            )
        if unknown_present:
            style = class_styles["neuvedena"]
            legend.append(
                {
                    "key": "neuvedena",
                    "label": "třída ochrany půdy neuvedena",
                    "style": style,
                    "pattern_label": _style_pattern_label(style),
                }
            )
        identity = soil_group["identity"]
        validity_statuses = soil_group["source_date_statuses"]
        known_values = soil_group["known_dates"]
        primary_style = class_styles.get(classes_present[0] if classes_present else "neuvedena")
        derived.append(
            {
                "id": "constraint_soil_protection",
                "domain": domain,
                "title": SOIL_PROTECTION_TITLE,
                "kind": "polygon",
                "default_visible": False,
                "color": primary_style["fill"],
                "style": primary_style,
                "class_styles": class_styles,
                "class_property": "soil_protection_class",
                "legend": legend,
                "description": _constraint_layer_description(
                    identity,
                    legal_statuses=soil_group["legal_statuses"],
                    designation_statuses=soil_group["designation_statuses"],
                ),
                "coverage_note": _constraint_coverage_note_text(
                    identity,
                    coverage_statuses=soil_group["coverage_statuses"],
                    coverage_semantics_values=soil_group["coverage_semantics"],
                    row=soil_group["rows"][0] if soil_group["rows"] else None,
                ),
                "validity_note": _constraint_validity_note_text(
                    identity,
                    statuses=validity_statuses,
                    known_values=known_values,
                ),
                "validity_short": _constraint_validity_short(
                    identity,
                    statuses=validity_statuses,
                    known_values=known_values,
                ),
                "source": _filter_sources_for_constraint(
                    all_sources, soil_group["source_ids"]
                ),
                "source_reference_dates": {},
                "snapshot_or_as_of": None,
                "parent_layer": "constraint_layers",
                "ui_group": "soil_protection",
                "coverage_statuses": sorted(soil_group["coverage_statuses"]),
                "legal_statuses": sorted(soil_group["legal_statuses"]),
                "source_ids": sorted(soil_group["source_ids"]),
                "catalog_key": "soil_protection",
                "features": ordered_features,
            }
        )
    other_index = 0
    family_order = {"flood": 0, "soil": 1, "nature": 2, "water_protection": 3, "forest": 4}
    ordered_groups = sorted(
        groups.values(),
        key=lambda group: (
            0 if group["identity"]["ui_group"] == "flood_primary" else 1,
            family_order.get(group["identity"]["family"], 9),
            group["identity"]["title"],
            group["identity"]["key"],
        ),
    )
    for group in ordered_groups:
        identity = group["identity"]
        kind = identity["kind"]
        if kind == "flood_active":
            style = dict(FLOOD_LAYER_STYLES["flood_active_zone"])
        elif identity["key"] == "flood_q100":
            style = dict(FLOOD_LAYER_STYLES["flood_q100"])
        elif kind == "flood_return" and identity["key"] in FLOOD_LAYER_STYLES:
            style = dict(FLOOD_LAYER_STYLES[identity["key"]])
        elif kind == "flood_return":
            style = _map_style(
                "#475569",
                pattern="horizontal",
                dash="4 3",
                width=1.6,
                opacity=0.12,
            )
        elif kind == "other":
            style = _other_constraint_style(other_index)
            other_index += 1
        else:
            style = _other_constraint_style(other_index)
            other_index += 1
        layer_id = (
            identity["key"]
            if identity["key"] in {
                "flood_active_zone",
                "flood_q100",
                "flood_q5",
                "flood_q20",
                "flood_q500",
            }
            else "constraint_" + re.sub(r"[^A-Za-z0-9_]+", "_", identity["key"])
        )
        if kind == "other":
            layer_id = "constraint_" + re.sub(
                r"[^A-Za-z0-9_]+", "_", identity["key"].split(":", 1)[-1]
            )
        for feature in group["features"]:
            feature.pop("_identity", None)
            feature.pop("_row", None)
            feature.pop("_raw_props", None)
        validity_statuses = group["source_date_statuses"]
        known_values = group["known_dates"]
        title = identity["title"]
        derived.append(
            {
                "id": layer_id,
                "domain": domain,
                "title": title,
                "kind": "polygon",
                "default_visible": False,
                "color": style["fill"],
                "style": style,
                "legend": [
                    {
                        "key": "layer",
                        "label": title,
                        "style": style,
                        "pattern_label": _style_pattern_label(style),
                    }
                ],
                "description": _constraint_layer_description(
                    identity,
                    legal_statuses=group["legal_statuses"],
                    designation_statuses=group["designation_statuses"],
                ),
                "coverage_note": _constraint_coverage_note_text(
                    identity,
                    coverage_statuses=group["coverage_statuses"],
                    coverage_semantics_values=group["coverage_semantics"],
                    row=group["rows"][0] if group["rows"] else None,
                ),
                "validity_note": _constraint_validity_note_text(
                    identity,
                    statuses=validity_statuses,
                    known_values=known_values,
                ),
                "validity_short": _constraint_validity_short(
                    identity,
                    statuses=validity_statuses,
                    known_values=known_values,
                ),
                "source": _filter_sources_for_constraint(all_sources, group["source_ids"]),
                "source_reference_dates": {},
                "snapshot_or_as_of": None,
                "parent_layer": "constraint_layers",
                "ui_group": identity["ui_group"],
                "coverage_statuses": sorted(group["coverage_statuses"]),
                "legal_statuses": sorted(group["legal_statuses"]),
                "source_ids": sorted(group["source_ids"]),
                "catalog_key": identity["catalog_key"],
                "features": group["features"],
            }
        )
    return derived, skipped


def _build_constraint_catalog(
    context,
    *,
    domain,
    artifact,
    coverage_rows,
    derived_layers,
    constraint_layer_rendered,
    spatial_planning_included,
):
    entries = []
    if not spatial_planning_included:
        return {
            "included": False,
            "entries": [],
            "note": "Vrstvy omezení nejsou součástí této publikované sestavy domén.",
        }
    by_key = {}
    soil_layer = next(
        (layer for layer in derived_layers if layer.get("id") == "constraint_soil_protection"),
        None,
    )
    if soil_layer:
        class_counts = Counter(
            feature["properties"].get("soil_protection_class")
            for feature in soil_layer.get("features", [])
        )
        for value in SOIL_PROTECTION_CLASSES:
            if class_counts.get(value):
                style = (soil_layer.get("class_styles") or {}).get(value, {})
                by_key["soil_class:" + value] = {
                    "key": "soil_class:" + value,
                    "category": "soil",
                    "title": f"třída ochrany půdy {value}",
                    "family": "soil",
                    "source_id": "bpej",
                    "descriptor_id": "",
                    "offered_as_layer": True,
                    "layer_id": soil_layer["id"],
                    "feature_count": class_counts[value],
                    "status": "verified_features",
                    "status_label": "ověřené prvky zobrazeny v mapě",
                    "coverage_note": soil_layer.get("coverage_note") or "",
                    "validity_note": soil_layer.get("validity_note") or "",
                    "legal_status": ", ".join(soil_layer.get("legal_statuses") or []),
                    "pattern_label": _style_pattern_label(style),
                }
        if any(
            feature["properties"].get("soil_protection_class") == "neuvedena"
            for feature in soil_layer.get("features", [])
        ):
            count = sum(
                1
                for feature in soil_layer.get("features", [])
                if feature["properties"].get("soil_protection_class") == "neuvedena"
            )
            by_key["soil_class:neuvedena"] = {
                "key": "soil_class:neuvedena",
                "category": "soil",
                "title": "třída ochrany půdy neuvedena",
                "family": "soil",
                "source_id": "bpej",
                "descriptor_id": "",
                "offered_as_layer": True,
                "layer_id": soil_layer["id"],
                "feature_count": count,
                "status": "verified_features",
                "status_label": "ověřené prvky zobrazeny v mapě",
                "coverage_note": soil_layer.get("coverage_note") or "",
                "validity_note": soil_layer.get("validity_note") or "",
                "legal_status": ", ".join(soil_layer.get("legal_statuses") or []),
                "pattern_label": _style_pattern_label(
                    (soil_layer.get("class_styles") or {}).get("neuvedena", {})
                ),
            }
    for layer in derived_layers:
        if layer.get("id") == "constraint_soil_protection":
            continue
        key = layer.get("catalog_key") or layer["id"]
        first_props = (
            layer["features"][0]["properties"] if layer.get("features") else {}
        )
        by_key[key] = {
            "key": key,
            "category": (
                "flood"
                if layer.get("ui_group") in {"flood_primary", "flood_secondary"}
                else "other"
            ),
            "title": layer["title"],
            "family": str(first_props.get("constraint_family") or ""),
            "source_id": str(first_props.get("constraint_source_id") or ""),
            "descriptor_id": str(first_props.get("constraint_descriptor_id") or ""),
            "offered_as_layer": True,
            "layer_id": layer["id"],
            "feature_count": len(layer.get("features") or []),
            "status": "verified_features",
            "status_label": "ověřené prvky zobrazeny v mapě",
            "coverage_note": layer.get("coverage_note") or "",
            "validity_note": layer.get("validity_note") or "",
            "legal_status": ", ".join(layer.get("legal_statuses") or []),
            "pattern_label": _style_pattern_label(layer.get("style") or {}),
        }
    for row in coverage_rows or []:
        row_identity = _constraint_group_identity(row)
        catalog_key = row_identity["catalog_key"]
        if row_identity["kind"] == "soil":
            if catalog_key not in by_key:
                status, status_label = _constraint_catalog_status(row)
                class_name = row_identity["class"]
                by_key[catalog_key] = {
                    "key": catalog_key,
                    "category": "soil",
                    "title": f"třída ochrany půdy {class_name}",
                    "family": "soil",
                    "source_id": "bpej",
                    "descriptor_id": str(row.get("constraint_descriptor_id") or ""),
                    "offered_as_layer": False,
                    "layer_id": None,
                    "feature_count": 0,
                    "status": status,
                    "status_label": status_label,
                    "coverage_note": _constraint_coverage_note_text(
                        row_identity,
                        coverage_statuses=[row.get("coverage_status") or ""],
                        coverage_semantics_values=[row.get("coverage_semantics") or ""],
                        row=row,
                    ),
                    "validity_note": _constraint_validity_note_text(
                        row_identity,
                        statuses=[row.get("reference_date_status") or ""],
                        known_values=[str(row.get("source_date_known") or "").lower() == "true"],
                    ),
                    "legal_status": str(row.get("legal_status") or ""),
                    "pattern_label": _style_pattern_label(SOIL_CLASS_STYLES.get(row_identity["class"], {})),
                }
            continue
        if catalog_key in by_key:
            continue
        if row_identity["kind"] == "flood_active":
            title = FLOOD_ACTIVE_TITLE
        elif row_identity["kind"] == "flood_return" and row_identity.get("period") == 100:
            title = FLOOD_Q100_TITLE
        elif row_identity["kind"] == "flood_return" and row_identity.get("period"):
            title = f"Záplavové území Q{row_identity['period']}"
        else:
            title = str(row.get("constraint_layer_name") or row_identity["title"])
        status, status_label = _constraint_catalog_status(row)
        if not constraint_layer_rendered:
            status_label += "; geometrie v této edici není k dispozici"
        by_key[catalog_key] = {
            "key": catalog_key,
            "category": (
                "flood"
                if row_identity["kind"] in {"flood_active", "flood_return"}
                else "soil"
                if row_identity["kind"] == "soil"
                else "other"
            ),
            "title": title,
            "family": row_identity["family"],
            "source_id": row_identity["source_id"],
            "descriptor_id": str(row.get("constraint_descriptor_id") or ""),
            "offered_as_layer": False,
            "layer_id": None,
            "feature_count": 0,
            "status": status,
            "status_label": status_label,
            "coverage_note": _constraint_coverage_note_text(
                row_identity,
                coverage_statuses=[row.get("coverage_status") or ""],
                coverage_semantics_values=[row.get("coverage_semantics") or ""],
                row=row,
            ),
            "validity_note": _constraint_validity_note_text(
                row_identity,
                statuses=[row.get("reference_date_status") or ""],
                known_values=[str(row.get("source_date_known") or "").lower() == "true"],
            ),
            "legal_status": str(row.get("legal_status") or ""),
            "pattern_label": "",
        }
    if not by_key.get("flood_active_zone"):
        by_key["flood_active_zone"] = {
            "key": "flood_active_zone",
            "category": "flood",
            "title": FLOOD_ACTIVE_TITLE,
            "family": "flood",
            "source_id": "flood_active_zone",
            "descriptor_id": "",
            "offered_as_layer": False,
            "layer_id": None,
            "feature_count": 0,
            "status": "missing_layer",
            "status_label": "v ověřených datech této edice není vrstva k dispozici; chybějící vrstva není ověřenou nepřítomností",
            "coverage_note": "Vrstva není v ověřených datech této edice k dispozici. Chybějící nebo neúplné pokrytí není ověřenou nepřítomností jevu.",
            "validity_note": "Bez dostupných ověřených dat nelze datum platnosti určit; datum sestavení webu ani datum územního plánu nejsou datem platnosti vrstvy.",
            "legal_status": "",
            "pattern_label": "",
        }
    if not by_key.get("flood_q100"):
        by_key["flood_q100"] = {
            "key": "flood_q100",
            "category": "flood",
            "title": FLOOD_Q100_TITLE,
            "family": "flood",
            "source_id": "flood_q100",
            "descriptor_id": "",
            "offered_as_layer": False,
            "layer_id": None,
            "feature_count": 0,
            "status": "missing_layer",
            "status_label": "v ověřených datech této edice není vrstva k dispozici; chybějící vrstva není ověřenou nepřítomností",
            "coverage_note": "Vrstva není v ověřených datech této edice k dispozici. Chybějící nebo neúplné pokrytí není ověřenou nepřítomností jevu.",
            "validity_note": "Bez dostupných ověřených dat nelze datum platnosti určit; datum sestavení webu ani datum územního plánu nejsou datem platnosti vrstvy.",
            "legal_status": "",
            "pattern_label": "",
        }
    for soil_class in SOIL_PROTECTION_CLASSES:
        soil_key = "soil_class:" + soil_class
        if soil_key in by_key:
            continue
        by_key[soil_key] = {
            "key": soil_key,
            "category": "soil",
            "title": f"třída ochrany půdy {soil_class}",
            "family": "soil",
            "source_id": "bpej",
            "descriptor_id": "",
            "offered_as_layer": False,
            "layer_id": None,
            "feature_count": 0,
            "status": "missing_layer",
            "status_label": "v ověřených datech této edice není třída k dispozici; chybějící vrstva není ověřenou nepřítomností",
            "coverage_note": "Třída ochrany půdy BPEJ není v ověřených datech této edice k dispozici. Chybějící nebo neúplné pokrytí není ověřenou nepřítomností jevu.",
            "validity_note": "Bez dostupných ověřených dat nelze datum platnosti určit; datum sestavení webu ani datum územního plánu nejsou datem platnosti vrstvy.",
            "legal_status": "",
            "pattern_label": "",
        }
    category_order = {"flood": 0, "soil": 1, "other": 2}
    entries = sorted(
        by_key.values(),
        key=lambda entry: (
            category_order.get(entry["category"], 9),
            0 if entry["offered_as_layer"] else 1,
            entry["category"] == "soil" and entry["key"].startswith("soil_class:")
            and SOIL_PROTECTION_CLASSES.index(entry["key"].split(":", 1)[1])
            if entry["category"] == "soil" and entry["key"].split(":", 1)[-1] in SOIL_PROTECTION_CLASSES
            else 99,
            entry["title"],
            entry["key"],
        ),
    )
    return {
        "included": True,
        "entries": entries,
        "note": "Nabídka vrstev odpovídá ověřeným datům této edice. Chybějící nebo neúplné pokrytí není ověřenou nepřítomností jevu.",
    }


INVENTORY_MAP_FIELDS = (
    "residential_eligibility_status",
    "residential_eligibility_conditions",
    "residential_opportunity_type",
    "capacity_eligibility_status",
    "capacity_eligibility_reason",
    "rule_conditionality_status",
    "area_specific_regulation_status",
    "applicable_constraint_coverage_status",
    "capacity_relevant",
)


def _map_area_inventory(context):
    rows = []
    if "spatial-capacity" in context.domains and (context.upstream or {}).get("spatial-capacity"):
        rows = (
            _upstream_csv(context.upstream, "spatial-capacity", "residential_area_inventory.csv")
            or []
        )
    by_key = {}
    for row in rows:
        plan_id = str(row.get("plan_id") or "")
        area_id = str(row.get("area_id") or "")
        if area_id:
            by_key[(plan_id, area_id)] = row
            by_key.setdefault(("", area_id), row)
    return by_key


def _enrich_from_inventory(props, inventory):
    if not inventory:
        return
    plan_id = str(props.get("plan_id") or "")
    area_id = str(props.get("area_id") or "")
    row = inventory.get((plan_id, area_id)) or inventory.get(("", area_id))
    if not row:
        return
    for key in INVENTORY_MAP_FIELDS:
        if key in props and str(props.get(key) or "").strip():
            continue
        value = row.get(key)
        if value not in (None, ""):
            props[key] = _safe_text(value)


def _map_coverage_statuses(features):
    statuses = []
    for feature in features:
        props = feature.get("properties") or {}
        for key in (
            "coverage_status",
            "applicable_constraint_coverage_status",
            "combined_constraint_coverage_status",
        ):
            value = str(props.get(key) or "").strip()
            if value and value not in statuses:
                statuses.append(value)
    return statuses


def _map_coverage_statuses_text(statuses):
    labels = []
    for value in statuses:
        label = _constraint_catalog_status({"coverage_status": value})[1]
        if label not in labels:
            labels.append(label)
    return "; ".join(labels)


def _map_area_coverage_note(layer_name, base_note, features):
    note = _map_layer_coverage_note(layer_name, base_note)
    statuses = _map_coverage_statuses(features)
    if statuses:
        note += " Stav ověřeného pokrytí: " + _map_coverage_statuses_text(statuses) + "."
    return note


def _residential_class_from_props(props):
    opportunity = str(props.get("residential_opportunity_type") or "").strip()
    if opportunity in RESIDENTIAL_CLASS_STYLES:
        return opportunity
    area_type = str(props.get("area_type") or "").strip()
    return {
        "stabilized": "existing_stabilized_residential",
        "development": "designated_development",
        "redevelopment": "redevelopment_transformation",
    }.get(area_type, "other")


def _residential_derived_layers(
    context,
    *,
    domain,
    artifact,
    features,
    source_meta,
    dates,
    snapshot,
):
    flag_counts = {"yes": 0, "conditional": 0, "no": 0, "other": 0}
    excluded_by_status = 0
    permitted = []
    conditional = []
    for feature in features:
        props = feature.get("properties") or {}
        eligible = str(props.get("residential_eligible") or "").strip().lower()
        if eligible in {"yes", "conditional", "no"}:
            flag_counts[eligible] += 1
        else:
            flag_counts["other"] += 1
        status = str(props.get("status") or "").strip()
        if status not in RESIDENTIAL_ACCEPTED_STATUSES:
            excluded_by_status += 1
            continue
        if eligible == "yes":
            cls = _residential_class_from_props(props)
            props["residential_class"] = cls
            permitted.append(feature)
        elif eligible == "conditional":
            props["residential_class"] = "conditional"
            conditional.append(feature)
    audit = {
        "source_layer": "residential_areas",
        "source_feature_count": len(features),
        "flag_counts": flag_counts,
        "excluded_by_status_count": excluded_by_status,
        "permitted_count": len(permitted),
        "conditional_count": len(conditional),
        "excluded_without_verified_eligibility_count": flag_counts["no"] + flag_counts["other"],
    }
    base_coverage_note = (
        "Vrstva je převzata z ověřeného webového EPSG:4326 GeoJSON; "
        "prezentace používá pouze zjednodušenou geometrii pro zobrazení."
    )
    validity_note = _map_layer_validity_note(domain, "residential_areas", dates, snapshot)
    validity_short = _spatial_dates_text(dates) if dates else ("—" if not snapshot else str(snapshot))
    derived = []
    if permitted:
        classes_present = [
            cls
            for cls in RESIDENTIAL_CLASS_LABELS
            if any(
                feature["properties"].get("residential_class") == cls
                for feature in permitted
            )
        ]
        class_styles = {
            cls: dict(RESIDENTIAL_CLASS_STYLES[cls]) for cls in classes_present
        }
        legend = []
        for cls in classes_present:
            style = class_styles[cls]
            legend.append(
                {
                    "key": cls,
                    "label": RESIDENTIAL_CLASS_LABELS[cls],
                    "style": style,
                    "pattern_label": _style_pattern_label(style),
                }
            )
        primary_style = class_styles[classes_present[0]]
        description = (
            "Plochy s přípustným bydlením – pouze prvky s ověřenou přípustností bydlení "
            "(příznak yes a ověřený stav podkladů). V této ověřené edici je takto "
            f"ověřeno {len(permitted)} ploch; podmíněná přípustnost je označena "
            f"samostatně ({flag_counts['conditional']} ploch) a plochy bez ověřené "
            f"přípustnosti ({flag_counts['no']} ploch) zůstávají pouze ve vrstvě "
            "Územní plán. " + OVERLAP_ASSESSMENT_NOTE
        )
        derived.append(
            {
                "id": "residential_permitted",
                "domain": domain,
                "title": RESIDENTIAL_PERMITTED_TITLE,
                "kind": "polygon",
                "default_visible": False,
                "color": primary_style["fill"],
                "style": primary_style,
                "class_styles": class_styles,
                "class_property": "residential_class",
                "legend": legend,
                "description": description,
                "coverage_note": _map_area_coverage_note(
                    "residential_permitted", base_coverage_note, permitted
                ),
                "validity_note": validity_note,
                "validity_short": validity_short,
                "source": source_meta,
                "source_reference_dates": dates,
                "snapshot_or_as_of": snapshot,
                "parent_layer": "residential_areas",
                "derived_from": "residential_areas",
                "ui_group": "housing",
                "ui_order": 2,
                "filter_audit": audit,
                "features": permitted,
            }
        )
    if conditional:
        conditional_style = dict(RESIDENTIAL_CONDITIONAL_STYLE)
        legend = [
            {
                "key": "conditional",
                "label": "podmíněná přípustnost bydlení – vyžaduje ověření podmínek",
                "style": conditional_style,
                "pattern_label": _style_pattern_label(conditional_style),
            }
        ]
        description = (
            "Plochy s podmíněnou přípustností bydlení – přípustnost bydlení je podmíněná "
            "a vyžaduje ověření podmínek podle ověřených podkladů; nejsou zahrnuty do "
            f"ploch s přípustným bydlením ({len(conditional)} ploch v této edici). "
            + OVERLAP_ASSESSMENT_NOTE
        )
        derived.append(
            {
                "id": "residential_conditional",
                "domain": domain,
                "title": RESIDENTIAL_CONDITIONAL_TITLE,
                "kind": "polygon",
                "default_visible": False,
                "color": conditional_style["fill"],
                "style": conditional_style,
                "legend": legend,
                "description": description,
                "coverage_note": _map_area_coverage_note(
                    "residential_conditional", base_coverage_note, conditional
                ),
                "validity_note": validity_note,
                "validity_short": validity_short,
                "source": source_meta,
                "source_reference_dates": dates,
                "snapshot_or_as_of": snapshot,
                "parent_layer": "residential_areas",
                "derived_from": "residential_areas",
                "ui_group": "housing",
                "ui_order": 3,
                "filter_audit": audit,
                "features": conditional,
            }
        )
    return derived


def _map_search_index(out_layers):
    by_id = {layer["id"]: layer for layer in out_layers}
    specs = (
        ("municipality_boundary", "Obec", "municipality_name", "municipality_code"),
        ("cadastral_districts", "Katastrální území", "cadastral_name", "cadastral_code"),
        ("settlement_units", "Sídelní jednotka (ZSJ)", "zsj_name", "zsj_code"),
        ("development_areas", "Plocha územního plánu", "area_name", "area_id"),
    )
    entries = []
    for layer_id, type_label, name_key, code_key in specs:
        layer = by_id.get(layer_id)
        if not layer:
            continue
        for feature in layer.get("features") or []:
            props = feature.get("properties") or {}
            name = str(props.get(name_key) or "").strip()
            code = str(props.get(code_key) or "").strip()
            if not name and not code:
                continue
            detail_parts = []
            if layer_id == "municipality_boundary":
                if props.get("district"):
                    detail_parts.append("okres " + str(props.get("district")))
            elif layer_id == "cadastral_districts":
                if code:
                    detail_parts.append("kód " + code)
            elif layer_id == "settlement_units":
                if props.get("cadastral_name"):
                    detail_parts.append("katastr " + str(props.get("cadastral_name")))
                if code:
                    detail_parts.append("kód " + code)
            elif layer_id == "development_areas":
                if props.get("functional_use"):
                    detail_parts.append(str(props.get("functional_use")))
                if code:
                    detail_parts.append("kód " + code)
            entries.append(
                {
                    "id": f"{layer_id}:{feature.get('id')}",
                    "layer_id": layer_id,
                    "feature_id": str(feature.get("id")),
                    "type": type_label,
                    "label": name or code,
                    "code": code,
                    "detail": " · ".join(detail_parts),
                }
            )
    return entries


def _map_ui_config(layers, catalog, search_index):
    layer_by_id = {layer["id"]: layer for layer in layers}
    present_groups = {str(layer.get("ui_group") or "") for layer in layers}
    section_defs = (
        {
            "key": "plan_housing",
            "title": "Bydlení a výstavba",
            "primary": True,
            "groups": ["plan", "housing", "capacity"],
        },
        {
            "key": "services",
            "title": "Školy, lékaři a lékárny",
            "primary": True,
            "groups": ["services"],
        },
        {
            "key": "flood_primary",
            "title": "Záplavová území",
            "primary": True,
            "groups": ["flood_primary"],
        },
        {
            "key": "soil_protection",
            "title": "Ochrana zemědělské půdy",
            "primary": True,
            "groups": ["soil_protection"],
        },
        {
            "key": "flood_secondary",
            "title": "Další návratové doby záplav",
            "primary": False,
            "groups": ["flood_secondary"],
        },
        {
            "key": "other_constraints",
            "title": "Další ověřená omezení",
            "primary": False,
            "groups": ["other_constraints"],
        },
        {
            "key": "base",
            "title": "Území, parcely a budovy",
            "primary": False,
            "groups": ["base"],
        },
        {
            "key": "other_layers",
            "title": "Ostatní vrstvy",
            "primary": False,
            "groups": ["other_layers"],
        },
    )
    sections = []
    covered_groups = set()
    for section in section_defs:
        groups = [group for group in section["groups"] if group in present_groups]
        if groups:
            sections.append({**section, "groups": groups})
            covered_groups.update(groups)
    leftover = sorted(present_groups - covered_groups)
    if leftover:
        sections.append(
            {
                "key": "additional_layers",
                "title": "Další vrstvy",
                "primary": False,
                "groups": leftover,
            }
        )
    availability_notes = []
    if "development_areas" not in layer_by_id:
        availability_notes.append(
            "V této ověřené edici není k dispozici vrstva ploch územního plánu."
        )
    if not any(layer.get("ui_group") == "housing" for layer in layers):
        availability_notes.append(
            "V této ověřené edici není k dispozici ověřená vrstva přípustnosti bydlení."
        )
    if "capacity_areas" not in layer_by_id:
        availability_notes.append(
            "V této ověřené edici není k dispozici vrstva ploch posuzovaných pro výstavbu."
        )
    if (catalog or {}).get("included"):
        entries = {entry["key"]: entry for entry in catalog.get("entries") or []}
        for key, title in (
            ("flood_active_zone", FLOOD_ACTIVE_TITLE),
            ("flood_q100", FLOOD_Q100_TITLE),
        ):
            entry = entries.get(key)
            if entry and not entry.get("offered_as_layer"):
                availability_notes.append(f"{title}: {entry.get('status_label') or 'není k dispozici'}.")
        if not any(layer.get("ui_group") == "soil_protection" for layer in layers):
            soil_entries = [
                entry
                for entry in catalog.get("entries") or []
                if entry.get("category") == "soil" and not entry.get("offered_as_layer")
            ]
            if soil_entries:
                labels = []
                for entry in soil_entries:
                    label = str(entry.get("status_label") or "není k dispozici")
                    if label not in labels:
                        labels.append(label)
                availability_notes.append(
                    "Ochrana zemědělské půdy (BPEJ): " + "; ".join(labels) + "."
                )
    search_types = sorted({str(entry.get("type") or "") for entry in search_index if entry.get("type")})
    return {
        "sections": sections,
        "advanced_title": "Další vrstvy a omezení",
        "legend_title": "Legenda zapnutých vrstev",
        "overlap_note": OVERLAP_ASSESSMENT_NOTE,
        "map_hint": (
            "Tažením mapu posunete; tlačítka +/−, klávesy +/− a dvojklik používají stejný krok "
            "přiblížení (měřítko se zvětší přibližně o 17,6 %). Kolečko myši a trackpad přibližují "
            "místo pod kurzorem plynule podle velikosti pohybu, kdykoli je ukazatel nad mapou; "
            "mimo mapu kolečko normálně posouvá stránku. Dvěma prsty na displeji přibližujete "
            "a posouváte se středem gesta. Klávesnicí: šipky posunují mapu, +/− přibližují, "
            "0 zobrazí celou mapu a Enter vybere prvky uprostřed zobrazené oblasti."
        ),
        "availability_notes": availability_notes,
        "search": {
            "label": "Najít místo nebo plochu",
            "placeholder": "Najít místo nebo plochu – obec, katastr, sídelní jednotka, plocha nebo kód plochy",
            "available_types": search_types,
            "address_search_available": False,
            "parcel_search_available": False,
            "note": (
                "Hledání podle adres nebo parcelních čísel není v této edici dostupné, protože "
                "pro něj není ověřený index. Hledá se pouze v ověřených názvech územních "
                "jednotek a v názvech a kódech ploch územního plánu."
            ),
        },
    }


def _map_availability_entries(layers, catalog):
    by_id = {layer["id"]: layer for layer in layers}
    entries = []

    def add_available(key, title, layer_id, missing_label):
        layer = by_id.get(layer_id)
        if layer:
            entries.append(
                {
                    "key": key,
                    "title": title,
                    "available": True,
                    "status_label": f"k dispozici ({layer.get('feature_count', 0)} prvků)",
                    "layer_id": layer_id,
                }
            )
        else:
            entries.append(
                {
                    "key": key,
                    "title": title,
                    "available": False,
                    "status_label": missing_label,
                    "layer_id": None,
                }
            )

    add_available(
        "plan",
        PLAN_LAYER_TITLE,
        "development_areas",
        "v této ověřené edici není k dispozici (chybějící vrstva není ověřenou nepřítomností)",
    )
    add_available(
        "housing_permitted",
        RESIDENTIAL_PERMITTED_TITLE,
        "residential_permitted",
        "v této ověřené edici není k dispozici ověřená vrstva přípustnosti bydlení",
    )
    add_available(
        "housing_conditional",
        RESIDENTIAL_CONDITIONAL_TITLE,
        "residential_conditional",
        "v této ověřené edici nejsou k dispozici podmíněně přípustné plochy",
    )
    add_available(
        "capacity",
        CAPACITY_LAYER_TITLE,
        "capacity_areas",
        "v této ověřené edici není k dispozici vrstva ploch posuzovaných pro výstavbu",
    )
    catalog_entries = {
        entry.get("key"): entry
        for entry in ((catalog or {}).get("entries") or [])
    }
    for key, title in (
        ("flood_active_zone", FLOOD_ACTIVE_TITLE),
        ("flood_q100", FLOOD_Q100_TITLE),
    ):
        layer = by_id.get(key)
        if layer:
            entries.append(
                {
                    "key": key,
                    "title": title,
                    "available": True,
                    "status_label": f"k dispozici ({layer.get('feature_count', 0)} prvků)",
                    "layer_id": key,
                }
            )
        else:
            entry = catalog_entries.get(key)
            entries.append(
                {
                    "key": key,
                    "title": title,
                    "available": False,
                    "status_label": str(
                        (entry or {}).get("status_label")
                        or "v této ověřené edici není k dispozici; chybějící vrstva není ověřenou nepřítomností"
                    ),
                    "layer_id": None,
                }
            )
    soil_layer = by_id.get("constraint_soil_protection")
    if soil_layer:
        entries.append(
            {
                "key": "soil_protection",
                "title": "Ochrana zemědělské půdy (BPEJ, třídy ochrany půdy I–V)",
                "available": True,
                "status_label": f"k dispozici ({soil_layer.get('feature_count', 0)} prvků; třídy ochrany půdy I–V)",
                "layer_id": "constraint_soil_protection",
            }
        )
    else:
        soil_entries = [
            entry
            for entry in ((catalog or {}).get("entries") or [])
            if entry.get("category") == "soil"
        ]
        labels = []
        for entry in soil_entries:
            label = str(entry.get("status_label") or "není k dispozici")
            if label not in labels:
                labels.append(label)
        entries.append(
            {
                "key": "soil_protection",
                "title": "Ochrana zemědělské půdy (BPEJ, třídy ochrany půdy I–V)",
                "available": False,
                "status_label": "; ".join(labels)
                or "v této ověřené edici není k dispozici; chybějící vrstva není ověřenou nepřítomností",
                "layer_id": None,
            }
        )
    other_layers = [layer for layer in layers if layer.get("ui_group") == "other_constraints"]
    entries.append(
        {
            "key": "other_constraints",
            "title": "Další ověřená omezení",
            "available": bool(other_layers),
            "status_label": (
                f"k dispozici ({len(other_layers)} vrstev)"
                if other_layers
                else "v této ověřené edici nejsou k dispozici další vrstvy omezení"
            ),
            "layer_id": "other_constraints" if other_layers else None,
        }
    )
    return entries


def _layer_source_meta(context, domain, layer_name, artifact):
    source_ids = set()
    source_meta = []
    for source_id, info in sorted((context.sources.get("sources") or {}).items()):
        if str(info.get("family") or "") in {
            "plan_geometry_local_adapter",
            "plan_regulations_local_adapter",
        }:
            continue
        used_by = info.get("used_by") or []
        if domain in used_by:
            source_ids.add(source_id)
    for source_id in sorted(source_ids):
        info = (context.sources.get("sources") or {}).get(source_id) or {}
        if not isinstance(info, dict):
            continue
        source_meta.append(
            {
                "source_id": source_id,
                "provider": info.get("provider"),
                "title": info.get("title") or info.get("metadata_title"),
                "url": info.get("url"),
                "license": info.get("license"),
                "license_url": info.get("license_url"),
            }
        )
    return source_meta


SERVICE_MAP_COLORS = {
    "kindergarten": "#d1495b",
    "basic_school": "#8f2d56",
    "gp_adult": "#1b64be",
    "gp_child": "#3a86c8",
    "dentist": "#007a68",
    "gynaecology": "#6a4c93",
    "pharmacy": "#c05a1b",
}


def _service_map_layers(context, payload, skipped):
    """One point layer per service type from the verified services GeoJSON (#47)."""
    if payload is None:
        skipped.append({"domain": "services", "layer": "service_points", "reason": "web_layer_file_missing"})
        return []
    data = services_publication_data(context)
    if data.get("status") != "available":
        # The map follows the same gate as the page: no usable services data, no points.
        skipped.append({"domain": "services", "layer": "service_points", "reason": "domain_values_not_consumable"})
        return []
    dates = data.get("reference_dates") or {}
    dates_text = _services_dates_text(dates)
    source_meta = _layer_source_meta(context, "services", "service_points", {})
    by_type = {}
    for index, feature in enumerate(payload.get("features") or []):
        if not isinstance(feature, dict):
            continue
        props = feature.get("properties") or {}
        key = props.get("service_type")
        if key not in services_publication.SERVICE_KEYS:
            continue
        geometry = feature.get("geometry")
        points = [_validate_coordinate(pt, "services/service_points") for pt in _iter_points(geometry)]
        if not points:
            continue
        family = dict((k, fam) for k, _c, _l, fam in services_publication.SERVICE_TYPES)[key]
        safe_props = {"service_label": _safe_text(props.get("service_label"))}
        # Health-provider names can identify physicians and are never published.
        if family == "school" and props.get("name"):
            safe_props["name"] = _safe_text(props.get("name"))
        by_type.setdefault(key, []).append(
            {
                "id": _safe_text(props.get("service_id") or f"service-{index + 1}"),
                "geometry": geometry,
                "points": points,
                "properties": safe_props,
            }
        )
    layers = []
    for order, (key, column, label, _family) in enumerate(services_publication.SERVICE_TYPES):
        features = by_type.get(key)
        if not features:
            continue
        color = SERVICE_MAP_COLORS[key]
        style = {**_map_style(color, width=1.6, opacity=0.85), "point_radius": 5}
        layers.append(
            {
                "id": f"service_{key}",
                "domain": "services",
                "title": column,
                "kind": "point",
                "default_visible": key in {"basic_school", "gp_adult", "pharmacy"},
                "color": color,
                "style": style,
                "legend": [
                    {
                        "key": "layer",
                        "label": column,
                        "style": style,
                        "pattern_label": _style_pattern_label(style),
                    }
                ],
                "description": (
                    f"Registrovaná místa – {label} – v obci, umístěná podle kódu adresního "
                    f"místa RÚIAN. V této ověřené edici je zobrazeno {len(features)} míst."
                ),
                "validity_note": (
                    "Stav registrů: " + dates_text + "." if dates_text
                    else "Vrstva nemá v ověřených datech uvedené datum."
                ),
                "validity_short": dates_text or "—",
                "features": features,
                "source": source_meta,
                "source_reference_dates": dates,
                "snapshot_or_as_of": None,
                "coverage_note": (
                    "Zobrazena jsou jen místa v obci; nejbližší služba za hranicí obce se "
                    "počítá ve vzdálenostech, ale v mapě není."
                ),
                "ui_group": "services",
                "ui_order": 20 + order,
            }
        )
    return layers


def build_map_presentation(context: PublicationContext):
    """Build presentation-only map paths from verified upstream EPSG:4326 web layers."""
    layers = []
    limitations = []
    skipped = []
    spatial_planning_included = "spatial-planning" in context.domains
    coverage_rows = []
    if spatial_planning_included and (context.upstream or {}).get("spatial-planning"):
        coverage_rows = (
            _upstream_csv(context.upstream, "spatial-planning", "constraint_coverage.csv") or []
        )
    constraint_layer_rendered = False
    inventory = _map_area_inventory(context)
    for domain in ("spatial", "spatial-planning", "spatial-capacity"):
        if domain not in context.domains:
            continue
        artifact = context.geospatial_artifacts.get(domain) or {}
        upstream_meta = (context.manifest.get("domains", {}).get(domain) or {}).get(
            "geospatial_artifacts"
        ) or {}
        if not artifact:
            limitations.append(
                f"Doména {domain} nemá v ověřeném běhu metadata geoprostorových vrstev."
            )
            continue
        planning_areas_unavailable = False
        if domain == "spatial-planning":
            summary = context.highlights.get("spatial-planning") or {}
            effective = summary.get("effective_plan_area_count")
            if effective in (None, 0):
                planning_areas_unavailable = True
                limitations.append(
                    "Účinná geometrie územního plánu není v ověřeném běhu k dispozici; "
                    "plochy územního plánu ani odvozená kapacitní mapa se nezobrazují. "
                    "Ověřené vrstvy omezení se zobrazují, pokud jsou v běhu dostupné."
                )
        if domain == "spatial-capacity":
            summary = context.highlights.get("spatial-capacity") or {}
            central = summary.get("central") or {}
            if (
                central.get("capacity_status") in (None, "")
                and central.get("gross_new_stock_capacity_dwellings") is None
            ):
                limitations.append(
                    "Kapacitní vrstvy nejsou v ověřeném běhu použité: kapacitní scénáře jsou "
                    "nedostupné (často chybí účinná geometrie plánu). Kapacitní mapa se nevytváří."
                )
                continue
        if not context.upstream_available(domain):
            limitations.append(
                f"Ověřený upstream běh domény {domain} nebyl v této pracovní kopii nalezen; "
                "geoprostorové vrstvy nejsou v mapě k dispozici."
            )
            continue
        for layer_name, title, kind_hint, default_visible, color in MAP_LAYER_SPECS[domain]:
            if domain == "spatial-planning" and planning_areas_unavailable and layer_name == "development_areas":
                skipped.append(
                    {
                        "domain": domain,
                        "layer": layer_name,
                        "reason": "effective_plan_geometry_unavailable",
                    }
                )
                continue
            layer_meta = (artifact.get("layers") or {}).get(layer_name)
            if not layer_meta or not isinstance(layer_meta, dict):
                continue
            web_file = (layer_meta.get("web") or {}).get("file")
            if not web_file:
                continue
            try:
                payload = _upstream_geojson(context.upstream, domain, str(web_file))
            except (ValueError, KeyError, json.JSONDecodeError, OSError) as error:
                raise ValueError(
                    f"Invalid geospatial asset for {domain}/{layer_name}: {error}"
                ) from error
            if payload is None:
                skipped.append(
                    {
                        "domain": domain,
                        "layer": layer_name,
                        "reason": "web_layer_file_missing",
                    }
                )
                continue
            features = payload.get("features") or []
            if not features:
                skipped.append(
                    {
                        "domain": domain,
                        "layer": layer_name,
                        "reason": "no_verified_features_available",
                    }
                )
                continue
            if layer_name == "constraint_layers":
                all_sources = _layer_source_meta(context, domain, layer_name, artifact)
                derived_layers, derived_skipped = _build_constraint_derived_layers(
                    context,
                    domain=domain,
                    artifact=artifact,
                    features=features,
                    source_meta_all=all_sources,
                    upstream_meta=upstream_meta,
                    coverage_rows=coverage_rows,
                )
                skipped.extend(derived_skipped)
                if derived_layers:
                    layers.extend(derived_layers)
                    constraint_layer_rendered = True
                continue
            properties_allowed = SAFE_LAYER_PROPERTIES.get(layer_name, ())
            cleaned_features = []
            for index, feature in enumerate(features):
                if not isinstance(feature, dict):
                    continue
                geometry = feature.get("geometry")
                props = feature.get("properties") or {}
                points = list(_iter_points(geometry))
                if not points:
                    continue
                clean_points = [_validate_coordinate(pt, f"{domain}/{layer_name}") for pt in points]
                if not clean_points:
                    continue
                safe_props = {
                    key: _safe_text(props.get(key))
                    for key in properties_allowed
                    if props.get(key) not in (None, "")
                }
                feature_id = (
                    props.get("area_id")
                    or props.get("capacity_area_uid")
                    or props.get("parcel_id")
                    or props.get("building_id")
                    or props.get("cadastral_code")
                    or props.get("zsj_code")
                    or f"{layer_name}-{index + 1}"
                )
                if layer_name in {
                    "development_areas",
                    "capacity_areas",
                    "residential_areas",
                }:
                    _enrich_from_inventory(safe_props, inventory)
                cleaned_features.append(
                    {
                        "id": _safe_text(feature_id),
                        "geometry": geometry,
                        "points": clean_points,
                        "properties": safe_props,
                    }
                )
            if not cleaned_features:
                skipped.append(
                    {
                        "domain": domain,
                        "layer": layer_name,
                        "reason": "no_valid_geometries",
                    }
                )
                continue
            dates = artifact.get("source_reference_dates") or {}
            snapshot = artifact.get("snapshot_or_as_of") or upstream_meta.get(
                "snapshot_or_as_of"
            )
            if layer_name == "residential_areas":
                source_meta = _layer_source_meta(context, domain, layer_name, artifact)
                layers.extend(
                    _residential_derived_layers(
                        context,
                        domain=domain,
                        artifact=artifact,
                        features=cleaned_features,
                        source_meta=source_meta,
                        dates=dates,
                        snapshot=snapshot,
                    )
                )
                continue
            style = _base_map_style(layer_name, color)
            if layer_name == "development_areas":
                ui_group = "plan"
                ui_order = 1
            elif layer_name == "capacity_areas":
                ui_group = "capacity"
                ui_order = 4
            elif layer_name == "combined_constraints":
                ui_group = "other_layers"
                ui_order = 80
            elif layer_name in {
                "municipality_boundary",
                "cadastral_districts",
                "settlement_units",
                "parcels",
                "building_points",
            }:
                ui_group = "base"
                ui_order = 90
            else:
                ui_group = "other_layers"
                ui_order = 85
            base_coverage_note = (
                "Vrstva je převzata z ověřeného webového EPSG:4326 GeoJSON; "
                "prezentace používá pouze zjednodušenou geometrii pro zobrazení."
            )
            description = _map_layer_description(layer_name)
            if layer_name == "development_areas":
                description += f" V této ověřené edici je zobrazeno {len(cleaned_features)} ploch územního plánu."
            elif layer_name == "capacity_areas":
                description += f" V této ověřené edici je posuzováno {len(cleaned_features)} ploch."
            legend_label = title
            if layer_name == "development_areas":
                legend_label = "Územní plán – všechny použitelné plochy"
            layers.append(
                {
                    "id": layer_name,
                    "domain": domain,
                    "title": title,
                    "kind": kind_hint,
                    "default_visible": bool(default_visible),
                    "color": color,
                    "style": style,
                    "legend": [
                        {
                            "key": "layer",
                            "label": legend_label,
                            "style": style,
                            "pattern_label": _style_pattern_label(style),
                        }
                    ],
                    "description": description,
                    "validity_note": _map_layer_validity_note(
                        domain, layer_name, dates, snapshot
                    ),
                    "validity_short": (
                        _spatial_dates_text(dates)
                        if dates
                        else ("—" if not snapshot else str(snapshot))
                    ),
                    "features": cleaned_features,
                    "source": _layer_source_meta(context, domain, layer_name, artifact),
                    "source_reference_dates": dates,
                    "snapshot_or_as_of": snapshot,
                    "coverage_note": _map_area_coverage_note(
                        layer_name, base_coverage_note, cleaned_features
                    ),
                    "ui_group": ui_group,
                    "ui_order": ui_order,
                }
            )
    if "services" in context.domains and context.upstream_available("services"):
        try:
            service_payload = _upstream_geojson(
                context.upstream, "services", "service_points.geojson"
            )
        except (ValueError, KeyError, json.JSONDecodeError, OSError) as error:
            raise ValueError(f"Invalid geospatial asset for services: {error}") from error
        layers.extend(_service_map_layers(context, service_payload, skipped))
    if spatial_planning_included and not constraint_layer_rendered:
        limitations.append(
            "Vrstvy omezení nejsou v tomto ověřeném běhu k dispozici; záplavová území ani "
            "ochrana zemědělské půdy se proto v mapě nenabízejí. Chybějící vrstva není "
            "ověřenou nepřítomností jevů."
        )
    if not layers:
        catalog = _build_constraint_catalog(
            context,
            domain="spatial-planning",
            artifact=(context.geospatial_artifacts.get("spatial-planning") or {}),
            coverage_rows=coverage_rows,
            derived_layers=[],
            constraint_layer_rendered=False,
            spatial_planning_included=spatial_planning_included,
        )
        search_index = []
        ui_config = _map_ui_config([], catalog, search_index)
        availability = _map_availability_entries([], catalog)
        return {
            "available": False,
            "layers": [],
            "skipped": skipped,
            "limitations": limitations,
            "constraint_catalog": catalog,
            "search_index": search_index,
            "ui": ui_config,
            "availability": availability,
            "documented": {
                "crs_analytical": "EPSG:5514 (authoritative upstream geometry is preserved)",
                "crs_web": "EPSG:4326 / OGC:CRS84 (presentation inputs)",
                "presentation_only_simplification": "Douglas-Peucker in display coordinates; tolerance 0.6 SVG units; coordinates rounded to 0.1 SVG units",
                "geometry_areas_not_recomputed": True,
            },
        }
    all_features = [
        feature for layer in layers for feature in layer.get("features") or []
    ]
    all_points = [pt for feat in all_features for pt in feat["points"]]
    lons = [p[0] for p in all_points]
    lats = [p[1] for p in all_points]
    bounds = (min(lons), min(lats), max(lons), max(lats))
    width, height = 1000, 650
    tolerance = 0.6
    out_layers = []
    for layer in layers:
        features_out = []
        for feature in layer["features"]:
            ftype, path, point = _geometry_to_paths(
                feature["geometry"], bounds, tolerance, width, height
            )
            if ftype == "polygon" and path:
                item = {"id": feature["id"], "properties": feature["properties"], "path": path}
            elif ftype in {"point", "points"} and point:
                item = {
                    "id": feature["id"],
                    "properties": feature["properties"],
                    "point": point,
                }
            else:
                continue
            features_out.append(item)
        if not features_out:
            skipped.append(
                {
                    "domain": layer["domain"],
                    "layer": layer["id"],
                    "reason": "no_renderable_geometries",
                }
            )
            continue
        out_layer = {
            "id": layer["id"],
            "domain": layer["domain"],
            "title": layer["title"],
            "kind": layer["features"][0].get("kind")
            or ("point" if layer["id"] == "building_points" else "polygon"),
            "default_visible": layer["default_visible"],
            "color": layer["color"],
            "style": layer.get("style") or _base_map_style(layer["id"], layer["color"]),
            "legend": layer.get("legend") or [],
            "description": layer.get("description") or "",
            "validity_note": layer.get("validity_note") or "",
            "validity_short": layer.get("validity_short") or "",
            "feature_count": len(features_out),
            "features": features_out,
            "source": layer["source"],
            "source_reference_dates": layer["source_reference_dates"],
            "snapshot_or_as_of": layer["snapshot_or_as_of"],
            "coverage_note": layer["coverage_note"],
            "ui_group": layer.get("ui_group") or "other_layers",
        }
        for key in (
            "class_styles",
            "class_property",
            "parent_layer",
            "derived_from",
            "ui_order",
            "filter_audit",
            "coverage_statuses",
            "legal_statuses",
            "source_ids",
            "catalog_key",
        ):
            if key in layer:
                out_layer[key] = layer[key]
        out_layers.append(out_layer)
    # Constraint overlays are drawn above plan, capacity and residential areas; their
    # translucent patterned fills keep the underlying plan areas readable.
    non_constraint = [
        layer for layer in out_layers if layer.get("parent_layer") != "constraint_layers"
    ]
    constraint_out = [
        layer for layer in out_layers if layer.get("parent_layer") == "constraint_layers"
    ]
    out_layers = non_constraint + constraint_out
    # Fix layer kind from actual rendered geometry and assign deterministic UI order.
    for index, layer in enumerate(out_layers):
        kinds = {"point" if "point" in feature else "polygon" for feature in layer["features"]}
        layer["kind"] = "mixed" if len(kinds) > 1 else next(iter(kinds))
        if layer.get("ui_order") is None:
            group = layer.get("ui_group") or ""
            layer_id = str(layer.get("id") or "")
            if group == "flood_primary":
                layer["ui_order"] = 10 if layer_id == "flood_active_zone" else 11
            elif group == "soil_protection":
                layer["ui_order"] = 20
            elif group == "flood_secondary":
                layer["ui_order"] = 30 + index
            elif group == "other_constraints":
                layer["ui_order"] = 40 + index
            elif group == "base":
                layer["ui_order"] = 90 + index
            elif group == "other_layers":
                layer["ui_order"] = 80
            else:
                layer["ui_order"] = 60 + index
    catalog = _build_constraint_catalog(
        context,
        domain="spatial-planning",
        artifact=(context.geospatial_artifacts.get("spatial-planning") or {}),
        coverage_rows=coverage_rows,
        derived_layers=[
            layer for layer in out_layers if layer.get("parent_layer") == "constraint_layers"
        ],
        constraint_layer_rendered=constraint_layer_rendered,
        spatial_planning_included=spatial_planning_included,
    )
    search_index = _map_search_index(out_layers)
    ui_config = _map_ui_config(out_layers, catalog, search_index)
    availability = _map_availability_entries(out_layers, catalog)
    return {
        "available": bool(out_layers),
        "width": width,
        "height": height,
        "bounds_wgs84": [round(v, 8) for v in bounds],
        "layers": out_layers,
        "skipped": skipped,
        "limitations": limitations,
        "constraint_catalog": catalog,
        "search_index": search_index,
        "ui": ui_config,
        "availability": availability,
        "documented": {
            "crs_analytical": "EPSG:5514 (authoritative upstream geometry is preserved outside presentation)",
            "crs_web": "EPSG:4326 / OGC:CRS84 (validated web GeoJSON inputs)",
            "presentation_only_simplification": "Douglas-Peucker in display SVG coordinates; tolerance 0.6 SVG units; coordinates rounded to 0.1 SVG units",
            "geometry_areas_not_recomputed": True,
            "no_external_tiles_or_network": True,
            "constraint_layer_grouping": "Derived from verified constraint source/layer identifiers at build time; unavailable or empty categories are not offered as map layers.",
            "residential_layer_grouping": "Residential eligibility layers are derived from verified residential flags and usable status at build time; non-eligible areas remain only in the all-plan layer.",
            "search_index_scope": "Offline verified territorial unit names and plan-area names/codes only; no address or parcel search index is available.",
        },
    }
