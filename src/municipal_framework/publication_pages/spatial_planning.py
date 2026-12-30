"""The spatial planning page of a composed website."""

# ruff: noqa: E501

from __future__ import annotations

import html

from municipal_framework.publication_common import (
    DOMAIN_PAGES,
    MAP_PAGE,
    PublicationContext,
    _caveat_box,
    _evidence_note,
    _kpis,
    _number,
    _scope_box,
    _section,
    _status_label,
    _unavailable_note,
    table_html,
    unit_cs,
)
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


def build_spatial_planning_page(context: PublicationContext):
    slug, title = DOMAIN_PAGES["spatial-planning"]
    h = context.highlights.get("spatial-planning") or {}
    body = [
        f"<h1>{html.escape(title)}</h1>",
        '<p class="lead">Účinné územně plánovací dokumenty, plochy změn, podmínky '
        "a překryvy ověřených omezení.</p>",
        _scope_box(context, "spatial-planning"),
    ]
    effective = h.get("effective_plan_area_count")
    if effective in (None, 0):
        body.append(
            _unavailable_note(
                "Pro tento ověřený běh není k dispozici účinná strojově čitelná geometrie "
                "územního plánu. Plochy ani odvozené kapacitní mapy se nevytvářejí; "
                "ostatní domény zůstávají použitelné podle svého rozsahu."
            )
        )
    body.append(
        _kpis(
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
    )
    summary_rows = []
    summary_ids = []
    for metric, label, unit in (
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
    ):
        if metric not in h and metric not in (h.get("metric_status") or {}):
            continue
        gate = context.highlight_gate("spatial-planning", metric, digits=0)
        if gate.get("value") is None or gate.get("usable") is False:
            continue
        summary_rows.append(
            [
                label,
                cz_number(_number(gate.get("value")), 0),
                unit,
                _status_label(gate.get("status"), gate.get("consumption_status")),
            ]
        )
        if gate.get("evidence_id"):
            summary_ids.append(gate["evidence_id"])
            context.add_claim(
                slug,
                "Souhrn územního plánu",
                label,
                evidence_ids=[gate["evidence_id"]],
                value=_number(gate.get("value")),
                unit=unit,
                status=gate.get("consumption_status"),
            )
    if summary_rows:
        body.append(
            _section(
                "Souhrn plánovacích dokumentů a omezení",
                table_html(
                    "Souhrnné ukazatele územního plánu",
                    [
                        ("Ukazatel", "text"),
                        ("Hodnota", "num"),
                        ("Jednotka", "text"),
                        ("Stav", "text"),
                    ],
                    summary_rows,
                )
                + _evidence_note(summary_ids)
                + _caveat_box(
                    "Do kapacity mohou vstupovat pouze účinné a ověřené plochy; návrhy, "
                    "překonané ani neznámé dokumenty se nezapočítávají. Ověřená omezení "
                    "nejsou sama o sobě právním zákazem ani automatickou analytickou srážkou."
                ),
            )
        )
    # constraint coverage evidence
    constraints = [
        finding
        for finding in context.findings_for(
            "spatial-planning", kind="constraint_coverage", usable=True
        )
        if finding.get("value") is not None
    ]
    if constraints:
        rows = []
        ids = []
        for finding in constraints[:30]:
            definition = str(finding.get("definition") or "")
            descriptor = (
                definition.split("Constraint descriptor ", 1)[-1].split(";", 1)[0]
                if "Constraint descriptor " in definition
                else ""
            )
            descriptor_cs = _constraint_descriptor_cs(descriptor)
            rows.append(
                [
                    descriptor_cs,
                    cz_number(_number(finding.get("value")), 0),
                    unit_cs(finding.get("unit")),
                    _status_label(finding.get("status"), finding.get("consumption_status")),
                ]
            )
            ids.append(finding.get("id"))
            context.add_claim(
                slug,
                "Pokrytí ověřených omezení",
                f"Pokrytí omezení: {descriptor_cs}",
                evidence_ids=[finding.get("id")],
                value=_number(finding.get("value")),
                unit=finding.get("unit") or "",
                status=finding.get("consumption_status"),
            )
        body.append(
            _section(
                "Ověřená prostorová omezení",
                table_html(
                    "Pokrytí území obce jednotlivými deskriptory omezení",
                    [
                        ("Deskriptor", "text"),
                        ("Plocha pokrytí (m²)", "num"),
                        ("Jednotka", "text"),
                        ("Stav", "text"),
                    ],
                    rows,
                )
                + _evidence_note(ids)
                + _caveat_box(
                    "Vrstvy omezení mají různé právní statusy a účinky; chybějící nebo "
                    "částečná vrstva není ověřenou nepřítomností omezení. Překryv není "
                    "rozhodnutím o stavebním povolení."
                ),
            )
        )
    if any(
        layer.get("domain") == "spatial-planning"
        for layer in (context.map_data.get("layers") or [])
    ):
        body.append(
            f'<p><a href="{MAP_PAGE}.html">Zobrazit ověřené plochy a překryvy omezení</a></p>'
        )
    return {
        "slug": slug,
        "title": title,
        "body": "".join(body),
        "summary": "Účinné plánovací dokumenty, plochy a ověřená omezení s explicitními limity.",
    }
