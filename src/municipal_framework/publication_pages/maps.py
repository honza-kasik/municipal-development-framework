"""The maps page of a composed website."""

# ruff: noqa: E501

from __future__ import annotations

import html
import json
import re

from municipal_framework.publication_common import (
    MAP_PAGE,
    PublicationContext,
    _caveat_box,
    _domain_label,
    _exact_values,
    _method_note,
    _section,
    _spatial_dates_text,
    _status_label,
    _unavailable_note,
    table_html,
)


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


def _pattern_svg_markup(prefix, style):
    """Return inline SVG swatch markup matching the interactive map patterns."""
    color = html.escape(str((style or {}).get("fill") or "#1b64be"))
    stroke = html.escape(str((style or {}).get("stroke") or color))
    fill_opacity = (style or {}).get("fill_opacity", 0.16)
    stroke_width = (style or {}).get("stroke_width", 1.6)
    dash = html.escape(str((style or {}).get("stroke_dasharray") or ""))
    pattern = str((style or {}).get("pattern") or "")
    pid = re.sub(r"[^A-Za-z0-9_-]", "-", str(prefix))
    dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
    defs = ""
    fill_attr = f"{color}" if not pattern else f"url(#{pid})"
    fill_opacity_attr = "" if pattern else f' fill-opacity="{fill_opacity}"'
    if pattern:
        pattern_body = _pattern_source_markup(pattern, color, stroke, fill_opacity)
        defs = (
            f'<defs><pattern id="{pid}" patternUnits="userSpaceOnUse" '
            f'width="8" height="8">{pattern_body}</pattern></defs>'
        )
    return (
        f'<svg class="geo-swatch" viewBox="0 0 36 20" width="36" height="20" '
        f'role="img" aria-hidden="true" focusable="false">{defs}'
        f'<rect x="1" y="1" width="34" height="18" rx="2" fill="{fill_attr}"'
        f'{fill_opacity_attr} stroke="{stroke}" stroke-width="{stroke_width}"{dash_attr}/></svg>'
    )


def _pattern_source_markup(pattern, color, stroke, fill_opacity):
    background = (
        f'<rect width="8" height="8" fill="{color}" '
        f'fill-opacity="{max(0.04, float(fill_opacity or 0.16) * 0.55):.3f}"/>'
    )
    line = f'stroke="{stroke}" stroke-opacity="0.85" stroke-width="1.15" fill="none"'
    if pattern == "hatch_dense":
        return background + f'<path d="M-2,6 L2,2 M0,8 L8,0 M6,10 L10,6" {line}/>'
    if pattern == "diagonal":
        return background + f'<path d="M-2,8 L8,-2 M-1,9 L9,-1 M-2,2 L2,-2 M6,10 L10,6" {line}/>'
    if pattern == "diagonal_reverse":
        return background + f'<path d="M-2,2 L8,10 M-1,1 L9,9 M-2,8 L2,10 M6,-2 L10,2" {line}/>'
    if pattern == "crosshatch":
        return (
            background
            + f'<path d="M-2,8 L8,-2 M-2,2 L8,10 M-1,9 L9,-1 M-1,1 L9,9" {line}/>'
        )
    if pattern == "dots":
        return (
            background
            + f'<circle cx="2" cy="2" r="1.1" fill="{stroke}" fill-opacity="0.9"/>'
            + f'<circle cx="6" cy="6" r="1.1" fill="{stroke}" fill-opacity="0.9"/>'
        )
    if pattern == "horizontal":
        return background + f'<path d="M0,2.5 L8,2.5 M0,6.5 L8,6.5" {line}/>'
    if pattern == "vertical":
        return background + f'<path d="M2.5,0 L2.5,8 M6.5,0 L6.5,8" {line}/>'
    if pattern in {"hatch", ""}:
        if pattern == "hatch":
            return background + f'<path d="M-2,6 L2,2 M0,8 L8,0 M6,10 L10,6" {line}/>'
        return background
    return background + f'<path d="M-2,8 L8,-2 M-2,2 L8,10" {line}/>'


def _constraint_catalog_status(row):
    status = str((row or {}).get("coverage_status") or "").strip()
    if status == "verified_absent":
        absence_auth = str((row or {}).get("absence_authoritative") or "").strip().lower()
        explicitly_incomplete = any(
            str((row or {}).get(key) or "").strip().lower() == "false"
            for key in ("inventory_complete", "spatial_coverage_complete")
        )
        if explicitly_incomplete or absence_auth in {"false", "0", "no"}:
            return (
                "no_overlap_not_verified_absence",
                "bez překryvu, ale ověřená úplnost pokrytí není potvrzena; není to ověřená nepřítomnost jevu",
            )
        return "verified_absence", "ověřená nepřítomnost jevu v ověřeném pokrytí"
    if status == "available_no_overlap_in_declared_layer":
        return (
            "no_overlap_not_verified_absence",
            "bez překryvu ve vyhlášené vrstvě; není to ověřená nepřítomnost jevu",
        )
    if status == "available_no_overlap_not_verified_absence":
        return (
            "no_overlap_not_verified_absence",
            "bez překryvu, ale úplnost pokrytí není ověřena; není to ověřená nepřítomnost jevu",
        )
    if status in {
        "unavailable",
        "source_features_rejected",
        "source_geometry_rejected",
        "historical_coverage_unavailable_current_snapshot_only",
    } or status.startswith("partial") or status == "rejected_local_adapter_inventory":
        return (
            "unavailable",
            "chybějící nebo neúplné ověřené pokrytí; není to ověřená nepřítomnost jevu",
        )
    if status in {"available_with_overlap", "unverified_coverage_with_overlap"}:
        return "available", "ověřené pokrytí s překryvem v obci"
    return "unavailable", "pokrytí není v ověřených datech jednoznačně dostupné"


def _map_layer_legend_entries_html(layer, prefix):
    entries = layer.get("legend") or []
    if not entries:
        style = layer.get("style") or _base_map_style(layer.get("id"), layer.get("color") or "#1b64be")
        entries = [{"label": layer.get("title") or layer.get("id"), "style": style}]
    multiple = len(entries) > 1
    parts = []
    for index, entry in enumerate(entries):
        style = entry.get("style") or layer.get("style") or {}
        swatch = _pattern_svg_markup(f"{prefix}-{index}", style)
        label = html.escape(str(entry.get("label") or layer.get("title") or layer.get("id")))
        pattern_label = html.escape(str(entry.get("pattern_label") or ""))
        title_attr = f' title="{pattern_label}"' if pattern_label else ""
        style_note = (
            f' <span class="geo-legend-style">{pattern_label}</span>'
            if multiple and pattern_label
            else ""
        )
        parts.append(
            f'<span class="map-legend-item"{title_attr}>{swatch}'
            f'<span class="map-legend-label">{label}</span>{style_note}</span>'
        )
    return "".join(parts)


def _static_map_svg(map_data):
    if not map_data.get("available"):
        return _unavailable_note(
            "Žádná ověřená geoprostorová vrstva není v této publikaci k dispozici. "
            "Mapy se nevytvářejí z neověřených nebo dopočtených geometrií."
        )
    width, height = map_data.get("width", 1000), map_data.get("height", 650)
    defs = []
    drawn = []
    visible = [layer for layer in map_data.get("layers", []) if layer.get("default_visible")]
    if not visible:
        visible = map_data.get("layers", [])[:3]
    for layer_index, layer in enumerate(visible):
        color = layer.get("color") or "#1b64be"
        style = layer.get("style") or _base_map_style(layer.get("id"), color)
        if layer.get("kind") in {"point", "points"}:
            for feature in layer["features"]:
                point = feature.get("point")
                if isinstance(point, dict):
                    x, y = point.get("x"), point.get("y")
                elif isinstance(point, list) and len(point) == 2:
                    x, y = point
                else:
                    continue
                if x is None or y is None:
                    continue
                drawn.append(
                    f'<circle cx="{x}" cy="{y}" r="1.8" fill="{html.escape(str(color))}" fill-opacity="0.7"/>'
                )
        else:
            fill = html.escape(str(style.get("fill") or color))
            stroke = html.escape(str(style.get("stroke") or color))
            opacity = style.get("fill_opacity", 0.16)
            dash = str(style.get("stroke_dasharray") or "")
            dash_attr = f' stroke-dasharray="{html.escape(dash)}"' if dash else ""
            stroke_width = style.get("stroke_width", 1.2)
            pattern = str(style.get("pattern") or "")
            fill_attr = fill
            fill_opacity_attr = f' fill-opacity="{opacity}"'
            if pattern:
                pattern_id = f"static-geo-pat-{layer_index}"
                pattern_body = _pattern_source_markup(
                    pattern,
                    str(style.get("fill") or color),
                    str(style.get("stroke") or color),
                    opacity,
                )
                defs.append(
                    f'<pattern id="{pattern_id}" patternUnits="userSpaceOnUse" '
                    f'width="8" height="8">{pattern_body}</pattern>'
                )
                fill_attr = f"url(#{pattern_id})"
                fill_opacity_attr = ""
            for feature in layer["features"]:
                d = feature.get("path")
                if not d:
                    continue
                drawn.append(
                    f'<path d="{d}" fill="{fill_attr}"{fill_opacity_attr} stroke="{stroke}" '
                    f'stroke-width="{stroke_width}"{dash_attr} vector-effect="non-scaling-stroke"/>'
                )
    parts = [
        f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" '
        'aria-label="Statický přehled ověřených geoprostorových vrstev; podrobná interaktivní mapa je níže" '
        'class="static-map" font-size="12">',
    ]
    if defs:
        parts.append("<defs>" + "".join(defs) + "</defs>")
    parts.extend(drawn)
    parts.append("</svg>")
    legend_items = []
    for layer_index, layer in enumerate(visible):
        sub = _map_layer_legend_entries_html(layer, f"static-map-{layer_index}")
        legend_items.append(
            f"<li><strong>{html.escape(str(layer.get('title') or layer.get('id')))}</strong> "
            f"({layer.get('feature_count', 0)} prvků; {html.escape(str(layer.get('domain')))})"
            f'<div class="map-legend-sublist">{sub}</div></li>'
        )
    legend = (
        '<ul class="map-legend" aria-label="Legenda statického přehledu">'
        + "".join(legend_items)
        + "</ul>"
        '<p class="geo-note">Statický přehled bez JavaScriptu zobrazuje pouze výchozí '
        "ověřené vrstvy a tato legenda odpovídá jim. Přepínání jednotlivých vrstev, jejich "
        "vizuální překryv a legendu aktuálně zapnutých vrstev nabízí interaktivní mapa. "
        "Přehled dostupnosti, popis každé vrstvy, její platnost a omezení pokrytí jsou "
        "uvedeny pod mapou.</p>"
    )
    return (
        '<figure class="geo-static"><figcaption>Statický přehled výchozích ověřených vrstev '
        "(bez JavaScriptu). Interaktivní mapa s přepínáním vrstev je níže.</figcaption>"
        + "".join(parts)
        + legend
        + "</figure>"
    )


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
    return _status_label("validated_with_limitations")


# General statements that apply to every map layer; on reader pages they are stated
# once above the layer cards instead of in each card (the interactive map data keeps
# the full per-layer texts).
MAP_GENERAL_SENTENCE_PATTERNS = (
    r"Vizuální překryv v mapě[^.]*\.",
    r"Právní závěry a způsobilost k výstavbě vycházejí z (?:příslušných )?ověřených podkladů\.",
    r"Chybějící nebo (?:částečná|neúplná|neúplné)[^.]*?ověřenou nepřítomností (?:omezení|jevu)\.",
    r"[Dd]atum sestavení webu ani datum územního plánu nejsou datem platnosti vrstvy(?: omezení)?\.",
    r"Ověřená vrstva omezení převzatá z ověřeného běhu\.",
)
MAP_SHARED_NOTES = (
    "Vizuální překryv v mapě je orientační: ukazuje jen vzájemnou polohu vrstev, "
    "není právním závěrem ani rozhodnutím o povolení stavby. Právní závěry a způsobilost "
    "k výstavbě vycházejí z příslušných ověřených podkladů; u záplavových území ověřte "
    "konkrétní rozhodnutí vodoprávního úřadu.",
    "Chybějící nebo neúplná vrstva neznamená, že omezení v území neexistuje.",
    "Datum sestavení webu ani datum územního plánu nejsou datem platnosti vrstvy; "
    "platnost je u každé vrstvy uvedena zvlášť.",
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
        r";\s*datum sestavení webu ani datum územního plánu nejsou datem platnosti vrstvy(?: omezení)?\.",
        ".",
        raw,
    )
    for pattern in MAP_GENERAL_SENTENCE_PATTERNS:
        raw = re.sub(pattern, "", raw)
    raw = re.sub(r"\s{2,}", " ", raw).strip()
    return raw or None, legal


def _map_shared_notes_html():
    return (
        '<aside class="map-layers-shared" role="note" data-text-key="map-shared-notes">'
        "<p><strong>Platí pro všechny vrstvy</strong></p><ul>"
        + "".join(f"<li>{html.escape(note)}</li>" for note in MAP_SHARED_NOTES)
        + "</ul></aside>"
    )


def _map_layer_descriptions_html(map_data):
    layers = map_data.get("layers") or []
    if not layers:
        return ""
    cards = []
    for index, layer in enumerate(layers):
        title = html.escape(str(layer.get("title") or layer.get("id")))
        layer_id = html.escape(str(layer.get("id") or ""))
        legend = _map_layer_legend_entries_html(layer, f"desc-swatch-{index}")
        description, legal = _map_card_text(layer.get("description"))
        coverage, coverage_legal = _map_card_text(layer.get("coverage_note"))
        validity, _validity_legal = _map_card_text(
            layer.get("validity_note") or layer.get("validity_short")
        )
        legal = legal or coverage_legal
        status = html.escape(str(_map_layer_status_text(layer) or "—"))
        rows = [("Pokrytí a omezení", coverage)]
        if legal:
            rows.append(("Právní stav", legal))
        rows.append(("Datum a platnost", validity))
        cards.append(
            f'<article class="map-layer-card" id="map-layer-{layer_id}">'
            f"<h3>{title}</h3>"
            f'<p class="map-layer-meta">{layer.get("feature_count", 0)} prvků · '
            f"{html.escape(_domain_label(str(layer.get('domain') or '')))}</p>"
            f'<div class="map-layer-card-legend">{legend}</div>'
            f'<p class="map-layer-meaning">{html.escape(description or "—")}</p>'
            '<details class="layer-details"><summary>Pokrytí, platnost a stav ověření</summary>'
            "<dl>"
            + "".join(
                f"<dt>{html.escape(label)}</dt><dd>{html.escape(value or '—')}</dd>"
                for label, value in rows
            )
            + f"<dt>Stav ověření</dt><dd>{status}</dd></dl></details></article>"
        )
    return _section(
        "Co která vrstva znamená",
        _map_shared_notes_html()
        + '<div class="map-layer-cards">'
        + "".join(cards)
        + "</div>"
        + _method_note(
            "Legenda u každé vrstvy odpovídá jejímu skutečnému zobrazení v interaktivní mapě; "
            "vzory výplní a typy obrysů rozlišují vrstvy i bez spoléhání na barvu."
        ),
        anchor="popis-mapovych-vrstev",
    )


def _map_catalog_cards_html(entries):
    cards = []
    for entry in entries:
        category_label = {
            "flood": "Záplavové území",
            "soil": "Ochrana zemědělské půdy",
            "other": "Další omezení",
        }.get(entry.get("category"), "Omezení")
        offered = (
            "Ano – samostatný přepínač v interaktivní mapě"
            if entry.get("offered_as_layer")
            else "Ne – v této edici bez přepínače vrstvy"
        )
        title = html.escape(str(entry.get("title") or entry.get("key") or "—"))
        status = html.escape(str(entry.get("status_label") or entry.get("status") or "—"))
        coverage, legal = _map_card_text(entry.get("coverage_note"))
        validity, _validity_legal = _map_card_text(entry.get("validity_note"))
        legal_html = (
            f"<p><strong>Právní stav:</strong> {html.escape(legal)}</p>" if legal else ""
        )
        cards.append(
            '<article class="map-catalog-card">'
            f'<p class="map-catalog-meta">{html.escape(category_label)} · '
            f"{html.escape(offered)}</p>"
            f"<h3>{title}</h3>"
            f"<p><strong>Stav ověřeného pokrytí:</strong> {status}</p>"
            + legal_html
            + '<details class="layer-details"><summary>Pokrytí a platnost</summary>'
            f"<p><strong>Pokrytí a omezení:</strong> {html.escape(coverage or '—')}</p>"
            f"<p><strong>Datum a platnost:</strong> {html.escape(validity or '—')}</p>"
            "</details></article>"
        )
    return '<div class="map-catalog-grid">' + "".join(cards) + "</div>"


def _constraint_catalog_html(map_data):
    catalog = map_data.get("constraint_catalog") or {}
    if not catalog:
        return ""
    if catalog.get("included") is False:
        return _section(
            "Záplavová území, ochrana zemědělské půdy a další omezení",
            _caveat_box(
                catalog.get("note")
                or "Vrstvy omezení nejsou součástí této publikované sestavy."
            ),
            anchor="omezeni-a-puda",
        )
    entries = catalog.get("entries") or []
    if not entries:
        return ""
    primary_keys = {
        "flood_active_zone",
        "flood_q100",
        "soil_protection",
    }
    primary = [
        entry
        for entry in entries
        if entry.get("category") in {"flood", "soil"}
        and (
            entry.get("key") in primary_keys
            or entry.get("key", "").startswith("flood_q")
            or entry.get("key", "").startswith("soil_class:")
        )
    ]
    secondary = [
        entry
        for entry in entries
        if entry.get("category") == "other"
    ]
    parts = [
        _method_note(
            _map_card_text(catalog.get("note"))[0]
            or "Nabídka vrstev odpovídá ověřeným datům této edice."
        ),
        _map_shared_notes_html(),
    ]
    if primary:
        parts.append(_map_catalog_cards_html(primary))
    if secondary:
        parts.append(
            '<details class="verification-details"><summary>Další ověřená omezení, chybějící a ověřeně nepřítomné vrstvy ('
            + str(len(secondary))
            + ")</summary>"
            + _map_catalog_cards_html(secondary)
            + "</details>"
        )
    return _section(
        "Záplavová území, ochrana zemědělské půdy a další omezení",
        "".join(parts),
        anchor="omezeni-a-puda",
    )


def _map_availability_html(map_data):
    availability = map_data.get("availability") or []
    limitations = map_data.get("limitations") or []
    parts = []
    if availability:
        items = []
        for entry in availability:
            status_class = "is-available" if entry.get("available") else "is-unavailable"
            items.append(
                f'<li class="geo-availability-item {status_class}">'
                f'<strong>{html.escape(str(entry.get("title") or entry.get("key") or ""))}</strong>: '
                f'{html.escape(str(entry.get("status_label") or "—"))}</li>'
            )
        parts.append(
            '<ul class="geo-availability-list">' + "".join(items) + "</ul>"
            '<p class="geo-note">Chybějící nebo neúplné pokrytí není ověřenou nepřítomností '
            "jevu. Statický přehled bez JavaScriptu zobrazuje výchozí ověřené vrstvy a jeho "
            "legenda odpovídá jim; úplný katalog omezení je níže.</p>"
        )
    if limitations:
        parts.append(
            _caveat_box(" ".join(html.escape(str(item)) for item in limitations))
        )
    if not parts:
        return ""
    return _section(
        "Dostupnost vrstev a omezení",
        "".join(parts),
        anchor="dostupnost-vrstev",
    )


def build_maps_page(context: PublicationContext):
    slug = MAP_PAGE
    title = "Mapy"
    map_data = context.map_data or {}
    body = [
        f"<h1>{html.escape(title)}</h1>",
        '<p class="lead geo-page-lead">Najděte místo nebo plochu, zapněte vrstvy a přečtěte '
        "si, co o něm říkají ověřené podklady.</p>",
    ]
    if not map_data.get("available"):
        body.append(
            _unavailable_note(
                "Žádná ověřená geoprostorová vrstva není pro tuto publikaci k dispozici; "
                "mapy se nevytvářejí z neověřených ani dopočtených geometrií."
            )
        )
        availability_html = _map_availability_html(map_data)
        if availability_html:
            body.append(availability_html)
        catalog_html = _constraint_catalog_html(map_data)
        if catalog_html:
            body.append(catalog_html)
        return {
            "slug": slug,
            "title": title,
            "body": "".join(body),
            "summary": "Mapy nejsou v tomto běhu k dispozici.",
        }
    static_svg = _static_map_svg(map_data)
    layer_rows = []
    for layer in map_data.get("layers") or []:
        source_bits = []
        for item in layer.get("source") or []:
            provider = item.get("provider") or "zdroj podle registru zdrojů"
            bit = provider + (f" ({item.get('license')})" if item.get("license") else "")
            if bit not in source_bits:
                source_bits.append(bit)
        source_attr = "; ".join(source_bits[:3])
        dates = layer.get("source_reference_dates") or {}
        date_text = _spatial_dates_text(dates) if dates else ""
        if layer.get("parent_layer") in {"constraint_layers", "residential_areas"} or layer.get("derived_from"):
            date_text = layer.get("validity_short") or layer.get("validity_note") or "—"
        layer_rows.append(
            [
                layer.get("title") or layer.get("id"),
                _domain_label(str(layer.get("domain") or "")),
                str(layer.get("feature_count") or 0),
                _map_layer_status_text(layer),
                source_attr or "ověřený zdroj",
                date_text or "—",
            ]
        )
        context.add_claim(
            slug,
            "Mapová vrstva",
            f"Vrstva {layer.get('title') or layer.get('id')} ({layer.get('feature_count')} prvků)",
            kind="map_layer",
            evidence_ids=(),
            source_reference=f"geospatial:{layer.get('domain')}:{layer.get('id')}",
            note=layer.get("coverage_note") or "",
        )
    config = html.escape(
        json.dumps(
            {
                "dataset": "geoMap",
                "layers": [
                    {
                        "id": layer["id"],
                        "title": layer["title"],
                        "color": layer["color"],
                        "default_visible": layer["default_visible"],
                        "feature_count": layer["feature_count"],
                        "kind": layer["kind"],
                        "ui_group": layer.get("ui_group"),
                    }
                    for layer in map_data["layers"]
                ],
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
    )
    map_html = (
        '<div class="geo-container">'
        f'<div class="geo-static-fallback">{static_svg}</div>'
        f'<section class="geo-map" id="geo-map" data-config="{config}" '
        'aria-labelledby="geo-map-h">'
        '<h2 id="geo-map-h" class="geo-sr">Interaktivní mapa ověřených vrstev</h2>'
        '<p class="geo-nojs">Interaktivní mapa potřebuje JavaScript. Statická mapa s legendou '
        "a přehled dostupnosti vrstev pod mapou zůstávají dostupné i bez něj.</p>"
        "</section></div>"
    )
    body.append(map_html)
    body.append("<!--geo-map-after-->")
    availability_html = _map_availability_html(map_data)
    descriptions_html = _map_layer_descriptions_html(map_data)
    catalog_html = _constraint_catalog_html(map_data)
    skipped = map_data.get("skipped") or []
    source_table = _exact_values(table_html(
        "Přehled mapových vrstev",
        [
            ("Vrstva", "text"),
            ("Doména", "text"),
            ("Prvků", "num"),
            ("Stav", "text"),
            ("Zdroj a licence", "text"),
            ("Platnost / referenční data", "text"),
        ],
        layer_rows,
    ), "Zobrazit tabulku všech vrstev se zdroji, licencemi a daty")
    source_details = (
        '<section id="zdroje-mapovych-vrstev"><h2>Zdroje, licence a referenční data mapových vrstev</h2>'
        + source_table
        + _method_note(
            "Mapa je pouze prezentační. Autoritativní analytická geometrie zůstává "
            "v ověřených upstream bězích v EPSG:5514; webové vrstvy jsou EPSG:4326/CRS84. "
            "Geometrie v mapě je deterministicky zjednodušená pouze pro zobrazení "
            "(Douglas-Peucker v zobrazovacích souřadnicích, tolerance 0,6 jednotky SVG); "
            "analytické plochy se z ní nepřepočítávají. Mapa nepoužívá externí podkladové "
            "dlaždice, CDN ani síťové služby."
        )
        + (
            _caveat_box(
                "Některé vrstvy nebyly do mapy zařazeny: "
                + "; ".join(
                    f"{item.get('domain')}/{item.get('layer')}: {item.get('reason')}"
                    for item in skipped
                )
                + ". Prázdná nebo nedostupná vrstva není považována za nulový výskyt ani "
                "za ověřenou nepřítomnost jevu."
            )
            if skipped
            else ""
        )
        + '<p><a href="assets/data/geoMap.json">Stáhnout data mapových vrstev (JSON, '
        "prezentační výřezy se zjednodušenou geometrií)</a></p>"
        + _method_note(
            "Sídelní hustota je v ověřených výstupech agregovaná tabulková metrika bez "
            "geometrických buněk v exportovaných mapových vrstvách; proto se v mapě "
            "nezobrazuje jako plošná vrstva a je popsána v sekci Území a parcely."
        )
        + "</section>"
    )
    below_parts = [availability_html, descriptions_html, catalog_html, source_details]
    body.extend(part for part in below_parts if part)
    return {
        "slug": slug,
        "title": title,
        "body": "".join(body),
        "summary": "Ověřené mapové vrstvy území, plánování, bydlení, kapacity, záplavových území a ochrany půdy s vyhledáváním a popisy.",
    }
