"""The land-use plan page of a composed website; see ``templates/spatial_planning.html``."""

from __future__ import annotations

from markupsafe import Markup

from municipal_framework.publication_common import (
    DOMAIN_PAGES,
    MAP_PAGE,
    PublicationContext,
    _number,
    _status_label,
    unit_cs,
)
from municipal_framework.publication_key_figures import key_figures
from municipal_framework.publication_parts import domain_page
from municipal_framework.publication_render import cz_number

CONSTRAINT_LAYER_LABELS_CS = {
    "flood_active_zone": "aktivní záplavová zóna",
    "flood_q5": "záplavová zóna Q5",
    "flood_q20": "záplavová zóna Q20",
    "flood_q100": "záplavová zóna Q100",
    "flood_q500": "záplavová zóna Q500",
    "water_protection": "ochranné pásmo vodního zdroje",
    "water_chopav": "ochranné pásmo vodárenské nádrže Chrlice/Chopav",
    "water_nitrate_vulnerable": "zranitelná oblast dusičnany",
    "water_source_protection_sources": "ochrana zdrojů vody",
    "nature_mzchu": "maloplošné zvláště chráněné území",
    "nature_mzchu_protection_zone": "ochranné pásmo maloplošného chráněného území",
    "nature_vzchu": "velkoplošné zvláště chráněné území",
    "nature_vzchu_zonation": "zonace velkoplošného chráněného území",
    "nature_natura_evl": "evropsky významná lokalita Natura 2000",
    "nature_natura_po": "ptačí oblast Natura 2000",
    "nature_uses": "územní systém ekologické stability",
    "forest_land": "lesní pozemek",
    "forest_land_8a": "lesní pozemek (vrstva z fáze 8A)",
    "forest_protection_zone": "ochranné pásmo lesa",
    "infrastructure_national": "celostátní dopravní a technická infrastruktura",
}
CONSTRAINT_STATUS_LABELS_CS = {
    "legally_binding": "právně závazné",
    "potentially_limiting": "potenciálně omezující",
    "designation_status": "stav vymezení",
    "advisory": "informativní",
    "analytical": "analytický překryv",
}

SUMMARY_METRICS = (
    ("plan_document_count", "Plánovací dokumenty", "dokumentů"),
    ("effective_plan_document_count", "Účinné dokumenty", "dokumentů"),
    ("draft_plan_document_count", "Návrhy dokumentů", "dokumentů"),
    ("superseded_plan_document_count", "Překonané dokumenty", "dokumentů"),
    ("effective_plan_area_count", "Účinné plánovací plochy", "ploch"),
    ("effective_plan_gross_area_sum_m2", "Hrubá výměra účinných ploch", "m²"),
    ("effective_plan_dissolved_area_m2", "Rozpuštěná výměra účinných ploch", "m²"),
    ("effective_plan_occupied_footprint_area_m2", "Zastavěné stopy v účinných plochách", "m²"),
    ("constraint_layer_count", "Vrstvy omezení", "vrstev"),
    ("constraint_available_layer_count", "Dostupné vrstvy omezení", "vrstev"),
    ("constraint_unavailable_layer_count", "Nedostupné vrstvy omezení", "vrstev"),
    ("constraint_partial_layer_count", "Částečné vrstvy omezení", "vrstev"),
    ("constraint_verified_absent_layer_count", "Ověřeně nepřítomné vrstvy", "vrstev"),
)


def _constraint_descriptor_cs(descriptor):
    text = str(descriptor or "").strip()
    if not text:
        return "ověřený deskriptor omezení"
    parts = [part for part in text.split(":") if part]
    source_parts = []
    status_parts = []
    for part in parts:
        if part in CONSTRAINT_STATUS_LABELS_CS:
            status_parts.append(CONSTRAINT_STATUS_LABELS_CS[part])
        elif part.startswith("soil_bpej_class_"):
            source_parts.append("BPEJ třída " + part.rsplit("_", 1)[-1])
        elif part in CONSTRAINT_LAYER_LABELS_CS:
            source_parts.append(CONSTRAINT_LAYER_LABELS_CS[part])
        elif part in {"soil", "flood", "water", "nature", "forest"}:
            source_parts.append(
                {
                    "soil": "bonitovaná půdně ekologická jednotka",
                    "flood": "záplavové území",
                    "water": "ochrana vody",
                    "nature": "ochrana přírody",
                    "forest": "lesní pozemek",
                }[part]
            )
        elif part.startswith("bpej"):
            source_parts.append("bonitovaná půdně ekologická jednotka")
        else:
            source_parts.append(
                "omezení " + part.replace("_", " ")
                if len(part) < 40
                else "další ověřené omezení"
            )
    source_text = " – ".join(dict.fromkeys(source_parts)) or "ověřené omezení"
    status_text = ", ".join(dict.fromkeys(status_parts))
    return source_text + (f" ({status_text})" if status_text else "")


def _summary(context, slug, highlights):
    """Rows of the usable plan and constraint totals and the evidence behind them."""
    rows, ids = [], []
    for metric, label, unit in SUMMARY_METRICS:
        if metric not in highlights and metric not in (highlights.get("metric_status") or {}):
            continue
        gate = context.highlight_gate("spatial-planning", metric, digits=0)
        if gate.get("value") is None or gate.get("usable") is False:
            continue
        value = _number(gate.get("value"))
        status = _status_label(gate.get("status"), gate.get("consumption_status"))
        rows.append([label, cz_number(value, 0), unit, status])
        if gate.get("evidence_id"):
            ids.append(gate["evidence_id"])
            context.add_claim(
                slug,
                "Souhrn územního plánu",
                label,
                evidence_ids=[gate["evidence_id"]],
                value=value,
                unit=unit,
                status=gate.get("consumption_status"),
            )
    return rows, ids


def _constraints(context, slug):
    """Rows of the first 30 usable constraint overlaps and the evidence behind them."""
    findings = context.findings_for("spatial-planning", kind="constraint_coverage", usable=True)
    rows, ids = [], []
    for finding in [item for item in findings if item.get("value") is not None][:30]:
        _before, found, after = str(finding.get("definition") or "").partition(
            "Constraint descriptor "
        )
        descriptor = _constraint_descriptor_cs(after.split(";", 1)[0] if found else "")
        value = _number(finding.get("value"))
        rows.append(
            [
                descriptor,
                cz_number(value, 0),
                unit_cs(finding.get("unit")),
                _status_label(finding.get("status"), finding.get("consumption_status")),
            ]
        )
        ids.append(finding.get("id"))
        context.add_claim(
            slug,
            "Pokrytí ověřených omezení",
            f"Pokrytí omezení: {descriptor}",
            evidence_ids=[finding.get("id")],
            value=value,
            unit=finding.get("unit") or "",
            status=finding.get("consumption_status"),
        )
    return rows, ids


def build_spatial_planning_page(context: PublicationContext):
    slug = DOMAIN_PAGES["spatial-planning"][0]
    highlights = context.highlights.get("spatial-planning") or {}
    indicators = key_figures(
        context,
        slug,
        "spatial-planning",
        [
            ("plan_document_count", "Plánovací dokumenty", "dokumentů", 0),
            ("effective_plan_area_count", "Účinné plochy", "ploch", 0),
            ("effective_plan_gross_area_sum_m2", "Hrubá výměra účinných ploch", "m2", 0),
            ("constraint_layer_count", "Vrstvy omezení", "vrstev", 0),
            ("constraint_unavailable_layer_count", "Nedostupné vrstvy omezení", "vrstev", 0),
        ],
    )
    summary_rows, summary_ids = _summary(context, slug, highlights)
    constraint_rows, constraint_ids = _constraints(context, slug)
    has_map = any(
        layer.get("domain") == "spatial-planning"
        for layer in (context.map_data.get("layers") or [])
    )
    return domain_page(
        context,
        "spatial-planning",
        "spatial_planning.html",
        "Účinné plánovací dokumenty, plochy a ověřená omezení s explicitními limity.",
        has_effective_areas=highlights.get("effective_plan_area_count") not in (None, 0),
        indicators=Markup(indicators),
        summary_rows=summary_rows,
        summary_ids=summary_ids,
        constraint_rows=constraint_rows,
        constraint_ids=constraint_ids,
        map_page=MAP_PAGE if has_map else None,
    )
