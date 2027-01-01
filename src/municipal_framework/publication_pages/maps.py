"""The maps page of a composed website; its text is in ``templates/maps.html``."""

from __future__ import annotations

import json
import re

from municipal_framework.domain_statuses import LayerCoverage
from municipal_framework.publication_common import (
    MAP_PAGE,
    PublicationContext,
    _domain_label,
    _spatial_dates_text,
    _status_label,
)
from municipal_framework.publication_parts import render_body
from municipal_framework.status_rules import Value

DEFAULT_COLOR = "#1b64be"
CROSS_LINES = "M-2,8 L8,-2 M-2,2 L8,10"
# Lines of the fill patterns inside a tile of 8 × 8; the interactive map draws the same ones.
PATTERN_LINES = {
    "hatch": "M-2,6 L2,2 M0,8 L8,0 M6,10 L10,6",
    "hatch_dense": "M-2,6 L2,2 M0,8 L8,0 M6,10 L10,6",
    "diagonal": "M-2,8 L8,-2 M-1,9 L9,-1 M-2,2 L2,-2 M6,10 L10,6",
    "diagonal_reverse": "M-2,2 L8,10 M-1,1 L9,9 M-2,8 L2,10 M6,-2 L10,2",
    "crosshatch": "M-2,8 L8,-2 M-2,2 L8,10 M-1,9 L9,-1 M-1,1 L9,9",
    "horizontal": "M0,2.5 L8,2.5 M0,6.5 L8,6.5",
    "vertical": "M2.5,0 L2.5,8 M6.5,0 L6.5,8",
}


def _map_style(
    color,
    *,
    pattern="",
    dash="",
    width=1.6,
    opacity=0.16,
    fill=None,
    stroke=None,
):
    return {
        "fill": fill or color,
        "fill_opacity": opacity,
        "stroke": stroke or color,
        "stroke_width": width,
        "stroke_dasharray": dash,
        "pattern": pattern,
    }


def _base_map_style(layer_name, color):
    if layer_name == "development_areas":
        return _map_style(color, width=1.8, opacity=0.082)
    if layer_name == "combined_constraints":
        return _map_style(color, pattern="hatch", dash="6 3", width=1.6, opacity=0.09)
    if layer_name == "capacity_areas":
        return _map_style(color, dash="10 4", width=2.0, opacity=0.11)
    if layer_name == "residential_areas":
        return _map_style(color, dash="7 3", width=2.0, opacity=0.10)
    if layer_name == "parcels":
        return _map_style(color, width=0.8, opacity=0.04)
    return _map_style(color, width=1.6, opacity=0.12)


def _shape(style, ident, *, color=DEFAULT_COLOR, width=1.6):
    """How an area is drawn, in the same way as in the interactive map."""
    fill = str(style.get("fill") or color)
    opacity = style.get("fill_opacity", 0.16)
    name = str(style.get("pattern") or "")
    pattern = {
        "dots": name == "dots",
        "lines": PATTERN_LINES.get(name, CROSS_LINES),
        "background": f"{max(0.04, float(opacity or 0.16) * 0.55):.3f}",
    }
    return {
        "id": re.sub(r"[^A-Za-z0-9_-]", "-", ident),
        "fill": fill,
        "stroke": str(style.get("stroke") or fill),
        "opacity": opacity,
        "width": style.get("stroke_width", width),
        "dash": str(style.get("stroke_dasharray") or ""),
        "pattern": pattern if name else None,
    }


def _constraint_catalog_status(row):
    status = str((row or {}).get("coverage_status") or "").strip()
    if status == LayerCoverage.VERIFIED_ABSENT:
        absence_auth = str((row or {}).get("absence_authoritative") or "").strip().lower()
        explicitly_incomplete = any(
            str((row or {}).get(key) or "").strip().lower() == "false"
            for key in ("inventory_complete", "spatial_coverage_complete")
        )
        if explicitly_incomplete or absence_auth in {"false", "0", "no"}:
            return (
                "no_overlap_not_verified_absence",
                "bez překryvu, ale ověřená úplnost pokrytí není potvrzena; "
                "není to ověřená nepřítomnost jevu",
            )
        return "verified_absence", "ověřená nepřítomnost jevu v ověřeném pokrytí"
    if status == LayerCoverage.NO_DECLARED_OVERLAP:
        return (
            "no_overlap_not_verified_absence",
            "bez překryvu ve vyhlášené vrstvě; není to ověřená nepřítomnost jevu",
        )
    if status == LayerCoverage.NO_OVERLAP_UNVERIFIED:
        return (
            "no_overlap_not_verified_absence",
            "bez překryvu, ale úplnost pokrytí není ověřena; "
            "není to ověřená nepřítomnost jevu",
        )
    if status in {
        Value.UNAVAILABLE,
        LayerCoverage.FEATURES_REJECTED,
        LayerCoverage.GEOMETRY_REJECTED,
        LayerCoverage.ONLY_CURRENT,
    } or status.startswith("partial") or status == LayerCoverage.INVENTORY_REJECTED:
        return (
            "unavailable",
            "chybějící nebo neúplné ověřené pokrytí; není to ověřená nepřítomnost jevu",
        )
    if status in {LayerCoverage.OVERLAP, LayerCoverage.OVERLAP_UNVERIFIED}:
        return "available", "ověřené pokrytí s překryvem v obci"
    return "unavailable", "pokrytí není v ověřených datech jednoznačně dostupné"


def _layer_title(layer):
    return str(layer.get("title") or layer.get("id"))


def _layer_style(layer):
    return layer.get("style") or _base_map_style(
        layer.get("id"), layer.get("color") or DEFAULT_COLOR
    )


def _legend(layer, prefix):
    """Legend entries of a layer; one without its own legend is a single entry."""
    entries = layer.get("legend") or [{"label": _layer_title(layer), "style": _layer_style(layer)}]
    return [
        {
            "shape": _shape(entry.get("style") or layer.get("style") or {}, f"{prefix}-{index}"),
            "label": str(entry.get("label") or _layer_title(layer)),
            "pattern_label": str(entry.get("pattern_label") or ""),
        }
        for index, entry in enumerate(entries)
    ]


def _points(features):
    """Coordinates of the point features that have both of them."""
    points = []
    for feature in features:
        point = feature.get("point")
        if isinstance(point, dict):
            point = [point.get("x"), point.get("y")]
        if isinstance(point, list) and len(point) == 2 and None not in point:
            points.append(point)
    return points


def _static_layer(layer, index):
    color = layer.get("color") or DEFAULT_COLOR
    is_point = layer.get("kind") in {"point", "points"}
    features = layer["features"]
    return {
        "title": _layer_title(layer),
        "feature_count": layer.get("feature_count", 0),
        "domain": str(layer.get("domain")),
        "legend": _legend(layer, f"static-map-{index}"),
        "color": color,
        "points": _points(features) if is_point else [],
        "paths": [] if is_point else [item["path"] for item in features if item.get("path")],
        "shape": None if is_point else _shape(
            _layer_style(layer), f"static-geo-pat-{index}", color=color, width=1.2
        ),
    }


def _static_map(map_data):
    """The layers that a reader without JavaScript sees."""
    layers = map_data.get("layers", [])
    visible = [layer for layer in layers if layer.get("default_visible")] or layers[:3]
    return {
        "width": map_data.get("width", 1000),
        "height": map_data.get("height", 650),
        "layers": [_static_layer(layer, index) for index, layer in enumerate(visible)],
    }


def _map_layer_status_text(layer):
    statuses = layer.get("coverage_statuses") or []
    if statuses:
        labels = []
        for item in statuses:
            label = _constraint_catalog_status({"coverage_status": item})[1]
            if label not in labels:
                labels.append(label)
        return "; ".join(labels)
    statuses = sorted(
        {
            str((feature.get("properties") or {}).get("status") or "")
            for feature in layer.get("features") or []
            if (feature.get("properties") or {}).get("status")
        }
    )
    if statuses:
        return "; ".join(_status_label(status) for status in statuses)
    return _status_label(Value.VALIDATED_WITH_LIMITATIONS)


# General statements that apply to every map layer; on reader pages they are stated
# once above the layer cards instead of in each card (the interactive map data keeps
# the full per-layer texts).
MAP_GENERAL_SENTENCE_PATTERNS = (
    r"Vizuální překryv v mapě[^.]*\.",
    r"Právní závěry a způsobilost k výstavbě vycházejí z (?:příslušných )?ověřených podkladů\.",
    r"Chybějící nebo (?:částečná|neúplná|neúplné)[^.]*?ověřenou nepřítomností "
    r"(?:omezení|jevu)\.",
    r"[Dd]atum sestavení webu ani datum územního plánu nejsou datem platnosti vrstvy"
    r"(?: omezení)?\.",
    r"Ověřená vrstva omezení převzatá z ověřeného běhu\.",
)
LEGAL_STATUS_SENTENCE = re.compile(r"\s*Právní stav podle ověřených dat:\s*([^.]+)\.")


def _map_card_text(text):
    """Return (card text without general statements, legal status label or None)."""
    raw = str(text or "")
    legal = None
    match = LEGAL_STATUS_SENTENCE.search(raw)
    if match:
        legal = match.group(1).strip()
        raw = LEGAL_STATUS_SENTENCE.sub("", raw)
    raw = re.sub(
        r";\s*datum sestavení webu ani datum územního plánu nejsou datem platnosti vrstvy"
        r"(?: omezení)?\.",
        ".",
        raw,
    )
    for pattern in MAP_GENERAL_SENTENCE_PATTERNS:
        raw = re.sub(pattern, "", raw)
    raw = re.sub(r"\s{2,}", " ", raw).strip()
    return raw or None, legal


def _layer_card(layer, index):
    """What a layer means, how complete it is and since when it is valid."""
    description, legal = _map_card_text(layer.get("description"))
    coverage, coverage_legal = _map_card_text(layer.get("coverage_note"))
    validity, _legal = _map_card_text(layer.get("validity_note") or layer.get("validity_short"))
    return {
        "id": str(layer.get("id") or ""),
        "title": _layer_title(layer),
        "feature_count": layer.get("feature_count", 0),
        "domain": _domain_label(str(layer.get("domain") or "")),
        "legend": _legend(layer, f"desc-swatch-{index}"),
        "description": description,
        "coverage": coverage,
        "legal": legal or coverage_legal,
        "validity": validity,
        "status": _map_layer_status_text(layer),
    }


def _constraint_card(entry):
    coverage, legal = _map_card_text(entry.get("coverage_note"))
    return {
        "category": entry.get("category"),
        "offered": entry.get("offered_as_layer"),
        "title": str(entry.get("title") or entry.get("key") or "—"),
        "status": str(entry.get("status_label") or entry.get("status") or "—"),
        "legal": legal,
        "coverage": coverage,
        "validity": _map_card_text(entry.get("validity_note"))[0],
    }


def _is_primary(entry):
    """Flood zones and soil protection are shown first; other constraints stay collapsed."""
    key = entry.get("key", "")
    return entry.get("category") in {"flood", "soil"} and (
        key in {"flood_active_zone", "soil_protection"}
        or key.startswith(("flood_q", "soil_class:"))
    )


def _constraints(map_data):
    """The catalogue of constraints, or ``None`` when the run does not have one."""
    catalog = map_data.get("constraint_catalog") or {}
    if catalog and catalog.get("included") is False:
        return {"included": False, "note": catalog.get("note")}
    entries = catalog.get("entries") or []
    if not entries:
        return None
    return {
        "included": True,
        "note": _map_card_text(catalog.get("note"))[0],
        "primary": [_constraint_card(entry) for entry in entries if _is_primary(entry)],
        "other": [_constraint_card(item) for item in entries if item.get("category") == "other"],
    }


def _availability(map_data):
    return [
        {
            "available": entry.get("available"),
            "title": str(entry.get("title") or entry.get("key") or ""),
            "status": str(entry.get("status_label") or "—"),
        }
        for entry in map_data.get("availability") or []
    ]


def _layer_sources(layer):
    """Up to three providers of a layer with their licences."""
    sources = [
        (item.get("provider") or "zdroj podle registru zdrojů")
        + (f" ({item.get('license')})" if item.get("license") else "")
        for item in layer.get("source") or []
    ]
    return "; ".join(list(dict.fromkeys(sources))[:3]) or "ověřený zdroj"


def _layer_dates(layer):
    derived = layer.get("parent_layer") in {"constraint_layers", "residential_areas"}
    if derived or layer.get("derived_from"):
        return layer.get("validity_short") or layer.get("validity_note") or "—"
    dates = layer.get("source_reference_dates") or {}
    return (_spatial_dates_text(dates) if dates else "") or "—"


def _layer_rows(context, layers):
    """Sources, licences and dates of every layer; each layer is registered as a claim."""
    rows = []
    for layer in layers:
        rows.append([
            layer.get("title") or layer.get("id"),
            _domain_label(str(layer.get("domain") or "")),
            str(layer.get("feature_count") or 0),
            _map_layer_status_text(layer),
            _layer_sources(layer),
            _layer_dates(layer),
        ])
        context.add_claim(
            MAP_PAGE, "Mapová vrstva",
            f"Vrstva {layer.get('title') or layer.get('id')} ({layer.get('feature_count')} prvků)",
            kind="map_layer", evidence_ids=(),
            source_reference=f"geospatial:{layer.get('domain')}:{layer.get('id')}",
            note=layer.get("coverage_note") or "",
        )
    return rows


def _interactive_config(map_data):
    """Settings that the interactive map reads from the page."""
    keys = ("id", "title", "color", "default_visible", "feature_count", "kind")
    layers = [
        {**{key: layer[key] for key in keys}, "ui_group": layer.get("ui_group")}
        for layer in map_data["layers"]
    ]
    return json.dumps(
        {"dataset": "geoMap", "layers": layers}, ensure_ascii=False, separators=(",", ":")
    )


def maps_page(context: PublicationContext) -> dict:
    """Values for the maps template."""
    map_data = context.map_data or {}
    page = {
        "title": "Mapy",
        "available": bool(map_data.get("available")),
        "availability": _availability(map_data),
        "limitations": [str(item) for item in map_data.get("limitations") or []],
        "constraints": _constraints(map_data),
        "cards": [],
    }
    if not page["available"]:
        return page
    layers = map_data.get("layers") or []
    return {
        **page,
        "static": _static_map(map_data),
        "config": _interactive_config(map_data),
        "cards": [_layer_card(layer, index) for index, layer in enumerate(layers)],
        "layer_rows": _layer_rows(context, layers),
        "skipped": [
            f"{item.get('domain')}/{item.get('layer')}: {item.get('reason')}"
            for item in map_data.get("skipped") or []
        ],
    }


def build_maps_page(context: PublicationContext):
    data = maps_page(context)
    return {
        "slug": MAP_PAGE,
        "title": data["title"],
        "body": render_body("maps.html", **data),
        "summary": (
            "Ověřené mapové vrstvy území, plánování, bydlení, kapacity, záplavových území a "
            "ochrany půdy s vyhledáváním a popisy."
            if data["available"]
            else "Mapy nejsou v tomto běhu k dispozici."
        ),
    }
