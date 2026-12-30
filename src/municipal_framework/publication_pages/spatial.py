"""The spatial page of a composed website."""

# ruff: noqa: E501

from __future__ import annotations

import html

from municipal_framework import (
    chart_components,
    publication_release,
)
from municipal_framework.publication_common import (
    DOMAIN_PAGES,
    MAP_PAGE,
    PublicationContext,
    _caveat_box,
    _evidence_note,
    _exact_values,
    _format_cell,
    _kpis,
    _method_note,
    _number,
    _scope_box,
    _section,
    _spatial_dates_text,
    _value_bars,
    cz_number_or_dash,
    status_cs,
    table_html,
    territorial_stock_publication_data,
    unit_cs,
)
from municipal_framework.publication_render import cz_number
from municipal_framework.territorial_stock_publication import (
    BUILDING_TYPES as TERRITORIAL_BUILDING_TYPES,
)
from municipal_framework.territorial_stock_publication import (
    CSV_PATH as TERRITORIAL_STOCK_EXPORT,
)
from municipal_framework.territorial_stock_publication import (
    SECTION_ANCHOR as TERRITORIAL_STOCK_ANCHOR,
)

SPATIAL_BUILDING_TYPE_CS = {
    "all": "Všechny typy",
    "apartment": "Bytové domy",
    "family": "Rodinné domy",
    "non_residential": "Nebytové objekty",
    "residential_other": "Ostatní rezidenční objekty",
    "unknown_use": "Neznámé využití",
}
SPATIAL_GROUP_CS = {
    "all_eligible_cells": "všechny způsobilé buňky",
    "morphological_core": "morfologické jádro",
    "morphological_peripheral": "morfologické okraje",
    "municipality": "obec",
}
SPATIAL_COMPOSITION_CS = {
    "all": "vše",
    "family_dominant": "rodinné domy",
    "mixed_or_apartment": "smíšené a bytové domy",
    "all_residential": "všechny rezidenční objekty",
    "apartment": "bytové domy",
    "family": "rodinné domy",
    "residential_other": "ostatní rezidenční objekty",
}
SPATIAL_DENSITY_METRIC_CS = {
    "gross_grid_recorded_dwellings_per_gross_ha": "evidované byty na hektar hrubé mřížky",
    "mapped_residential_footprint_area_m2": "plocha mapovaných rezidenčních stop (m²)",
    "mapped_residential_footprint_coverage_pct": "pokrytí mapovaných rezidenčních stop (%)",
    "mapped_residential_footprint_cross_class_overlap_m2": "překryv stop mezi třídami (m²)",
    "gross_grid_edge_cell_share_pct": "podíl hraničních buněk mřížky (%)",
    "gross_grid_mean_cell_boundary_area_share_pct": "průměrný podíl hranice buňky (%)",
}


def _stock_share_cs(value):
    """Share for the part table: never rounds a non-zero share to 0 or a partial one to 100."""
    if value is None:
        return "—"
    if value == 0 or value == 100:
        return cz_number(value, 0) + "\u00a0%"
    if value < 0.05:
        return "méně než 0,1\u00a0%"
    if value >= 99.95:
        return "více než 99,9\u00a0%"
    digits = 1 if value < 9.95 or value >= 99.5 else 0
    return cz_number(value, digits) + "\u00a0%"


def _stock_claim(context, slug, section, label, cell, unit):
    if cell["value"] is None or not cell["ids"]:
        return
    aggregate = len(cell["ids"]) > 1
    context.add_claim(
        slug, section, label, evidence_ids=cell["ids"], value=cell["value"], unit=unit,
        status=cell["status"],
        kind="spatial_aggregate" if aggregate else "finding_value",
        numeric_check=not aggregate,
    )


def build_territorial_stock_section(context, slug):
    data = territorial_stock_publication_data(context)
    if data.get("status") != "available":
        return ""
    section = "Kolik budov a bytů je v jednotlivých částech obce?"
    parts = data["parts"]
    unofficial = data.get("unofficial") or []
    unassigned = data["unassigned"]
    total = data["total"]
    reconciliation = data["reconciliation"]
    dates = data["reference_dates"]
    date_text = (
        "k " + " a ".join(publication_release.cz_date(value) for value in dates)
        if dates
        else "k neuvedenému datu"
    )
    body = []
    biggest = parts[0] if parts and parts[0]["dwelling_share"] is not None else None
    count = len(parts)
    noun = "část" if count == 1 else ("části" if 2 <= count <= 4 else "částí")
    intro = (
        f"<p>Obec má <strong>{cz_number(count, 0)} {noun} obce</strong>. Tabulka ukazuje, "
        "kolik budov a bytů v nich eviduje registr budov (RÚIAN, stav "
        f"{date_text}). "
    )
    if biggest is not None:
        intro += (
            f"Nejvíc bytů je v části <strong>{html.escape(biggest['name'])}</strong>: "
            f"{cz_number(biggest['dwellings']['value'], 0)}, tedy "
            f"{_stock_share_cs(biggest['dwelling_share'])} všech registrovaných bytů v obci. "
        )
    intro += (
        "Jde o byty zapsané v registru, ne o obydlené byty, domácnosti ani počet "
        "obyvatel.</p>"
    )
    body.append(intro)
    # Chart: registered dwellings per named part.
    charted = [part for part in parts if part["dwellings"]["value"] is not None]
    bars = []
    for part in charted:
        share = (
            f"{_stock_share_cs(part['dwelling_share'])} bytů obce · "
            if part["dwelling_share"] is not None
            else ""
        )
        bars.append(
            (
                part["name"],
                part["dwellings"]["value"],
                cz_number(part["dwellings"]["value"], 0),
                f"{share}{cz_number_or_dash(part['buildings']['value'])} budov",
                "main",
            )
        )
    if bars:
        body.append(
            chart_components.amount_chart(
                "Registrované byty podle částí obce "
                + (
                    "(počet bytů; podíl na všech registrovaných bytech v obci)"
                    if data["shares_available"]
                    else "(počet bytů)"
                ),
                bars,
            )
        )
    # Main table: one row per part, the unassigned buildings and the municipal total.
    show_missing = data["missing_by_part_available"]
    columns = [
        ("Část obce", "text"),
        ("Budovy celkem", "num"),
        ("Obytné budovy", "num"),
        ("Registrované byty", "num"),
    ]
    shares = data["shares_available"]
    if shares:
        columns.append(("Podíl na bytech obce", "num"))
    if show_missing:
        columns.append(("Budovy bez údaje o počtu bytů", "num"))
    rows = []
    units = list(parts) + list(unofficial) + ([unassigned] if unassigned else [])
    for unit in units:
        row = [
            unit["name"],
            cz_number_or_dash(unit["buildings"]["value"]),
            cz_number_or_dash(unit["residential_buildings"]["value"]),
            cz_number_or_dash(unit["dwellings"]["value"]),
        ]
        if shares:
            row.append(_stock_share_cs(unit["dwelling_share"]))
            if unit["dwelling_share"] is not None:
                context.add_claim(
                    slug, section, f"{unit['name']} – podíl na registrovaných bytech obce",
                    evidence_ids=[*unit["dwellings"]["ids"], *total["dwellings"]["ids"]],
                    value=round(unit["dwelling_share"], 4), unit="%",
                    status=unit["dwellings"]["status"], kind="spatial_share",
                    note="podíl z registrovaných bytů obce; součet částí odpovídá celku",
                    numeric_check=False,
                )
        if show_missing:
            row.append(cz_number_or_dash(unit["dwellings_missing"]["value"]))
        rows.append(row)
        name = unit["name"]
        _stock_claim(context, slug, section, f"{name} – budovy celkem", unit["buildings"], "budov")
        _stock_claim(context, slug, section, f"{name} – obytné budovy", unit["residential_buildings"], "budov")
        _stock_claim(context, slug, section, f"{name} – registrované byty", unit["dwellings"], "bytů")
        _stock_claim(context, slug, section, f"{name} – budovy bez údaje o počtu bytů", unit["dwellings_missing"], "budov")
    if total is not None:
        row = [
            "Obec celkem",
            cz_number_or_dash(total["buildings"]["value"]),
            cz_number_or_dash(total["residential_buildings"]["value"]),
            cz_number_or_dash(total["dwellings"]["value"]),
        ]
        if shares:
            row.append(_stock_share_cs(100.0))
        if show_missing:
            row.append(cz_number_or_dash(total["dwellings_missing"]["value"]))
        rows.append(row)
        _stock_claim(context, slug, section, "Obec celkem – budovy", total["buildings"], "budov")
        _stock_claim(context, slug, section, "Obec celkem – obytné budovy", total["residential_buildings"], "budov")
        _stock_claim(context, slug, section, "Obec celkem – registrované byty", total["dwellings"], "bytů")
        _stock_claim(context, slug, section, "Obec celkem – budovy bez údaje o počtu bytů", total["dwellings_missing"], "budov")
    body.append(table_html("Registrované budovy a byty podle částí obce", columns, rows))
    # Reconciliation and coverage notes.
    notes = []
    building_check = reconciliation["buildings"]
    dwelling_check = reconciliation["dwellings"]
    if building_check["status"] == "consistent" and dwelling_check["status"] == "consistent":
        notes.append(
            "Součet všech částí obce včetně budov bez uvedené části přesně odpovídá celku obce "
            f"({cz_number(building_check['total'], 0)} budov, "
            f"{cz_number(dwelling_check['total'], 0)} bytů)."
        )
    else:
        for label, check in (("budov", building_check), ("bytů", dwelling_check)):
            if check["status"] == "inconsistent":
                notes.append(
                    f"Součet částí obce ({cz_number(check['parts_sum'], 0)} {label}) se liší od "
                    f"celku obce ({cz_number(check['total'], 0)} {label}); části proto "
                    "nepokrývají celou obec přesně."
                )
            elif check["status"] == "unavailable":
                notes.append(
                    f"Součet {label} za části obce nelze ověřit proti celku obce, protože "
                    "některý údaj chybí."
                )
    if unassigned and unassigned["buildings"]["value"]:
        non_residential = unassigned["types"]["non_residential"]["value"]
        residential = unassigned["residential_buildings"]["value"]
        text = (
            f"Řádek „Bez uvedené části obce“ tvoří {cz_number(unassigned['buildings']['value'], 0)} "
            "budov, které registr nepřiřazuje k žádné části obce"
        )
        if non_residential is not None and residential is not None:
            text += (
                f"; {cz_number(non_residential, 0)} z nich jsou nebytové budovy a "
                f"{cz_number(residential, 0)} obytné"
            )
        text += ". Mezi části je nerozpočítáváme."
        notes.append(text)
    if unofficial:
        notes.append(
            f"{cz_number(len(unofficial), 0)} "
            + ("řádek" if len(unofficial) == 1 else "řádky" if len(unofficial) <= 4 else "řádků")
            + " „mimo seznam částí obce“ patří budovám, u kterých registr budov uvádí kód části "
            "obce, jenž v aktuálním seznamu částí obce chybí (registry mají různé datum). Mezi "
            "části obce je nepočítáme."
        )
    if not data["shares_available"]:
        notes.append(
            "Podíly částí na bytech obce neuvádíme, protože součet částí nelze ověřit proti "
            "celku obce."
        )
    if not show_missing:
        coverage = data["attribute_coverage"]
        all_cov = coverage.get("all_buildings")
        res_cov = coverage.get("residential_buildings")
        text = (
            "Počet bytů je součet za budovy, které ho mají v registru uvedený. Kolik budov "
            "údaj nemá, evidence po částech obce neuvádí"
        )
        if all_cov and res_cov:
            text += (
                f"; za celou obec ho má uvedený {_stock_share_cs(all_cov['value'])} všech budov a "
                f"{_stock_share_cs(res_cov['value'])} obytných budov"
            )
            evidence_cells = [all_cov, res_cov]
            for key, cell in (("všechny budovy", all_cov), ("obytné budovy", res_cov)):
                _stock_claim(
                    context, slug, section,
                    f"Budovy s uvedeným počtem bytů – {key}", cell, "%",
                )
        else:
            evidence_cells = []
        text += "."
        notes.append(text)
    else:
        evidence_cells = []
    body.append(_method_note(" ".join(notes)))
    # Exact building types per part, collapsed.
    type_columns = [("Část obce", "text")] + [
        (label, "num") for _key, label, _res in TERRITORIAL_BUILDING_TYPES
    ] + [("Budovy celkem", "num"), ("Kód části obce", "text")]
    type_rows = []
    for unit in units + ([total] if total else []):
        type_rows.append(
            [unit["name"]]
            + [
                cz_number_or_dash(unit["types"][key]["value"])
                for key, _label, _res in TERRITORIAL_BUILDING_TYPES
            ]
            + [cz_number_or_dash(unit["buildings"]["value"]), unit["code"] or "—"]
        )
        for key, label, _res in TERRITORIAL_BUILDING_TYPES:
            _stock_claim(
                context, slug, section, f"{unit['name']} – {label.lower()}",
                unit["types"][key], "budov",
            )
    body.append(
        _exact_values(
            table_html("Registrované budovy podle druhu a části obce", type_columns, type_rows),
            "Zobrazit budovy podle druhu",
        )
    )
    incomplete = [unit["name"] for unit in units if not unit["types_complete"]]
    if incomplete:
        body.append(
            _method_note(
                "U částí " + ", ".join(html.escape(name) for name in incomplete)
                + " nedávají druhy budov dohromady celkový počet, protože některý údaj chybí."
            )
        )
    body.append(
        _caveat_box(
            "Registr budov eviduje budovy a byty podle správních údajů. Registrovaný byt není "
            "obydlený byt, domácnost ani počet obyvatel a počty obyvatel podle částí obce zde "
            "neodvozujeme. Části obce nejsou totéž co katastrální území ani základní sídelní "
            "jednotky; pro ty registr budov v ověřených datech počty nečlení."
        )
    )
    ids = []
    for unit in units + ([total] if total else []):
        ids.extend(unit["buildings"]["ids"] + unit["dwellings"]["ids"])
    for cell in evidence_cells:
        ids.extend(cell["ids"])
    body.append(_evidence_note(sorted(set(ids))))
    map_link = (
        ' · <a href="mapy.html">Budovy a sídelní jednotky na mapě</a>'
        if (getattr(context, "map_data", None) or {}).get("available")
        else ""
    )
    body.append(
        f'<p class="method-note"><a href="{TERRITORIAL_STOCK_EXPORT}">Data (CSV)</a>'
        f"{map_link}</p>"
    )
    return _section(section, "".join(body), TERRITORIAL_STOCK_ANCHOR)


def build_spatial_page(context: PublicationContext):
    slug, title = DOMAIN_PAGES["spatial"]
    h = context.highlights.get("spatial") or {}
    body = [
        f"<h1>{html.escape(title)}</h1>",
        '<p class="lead">Stávající územní struktura, katastrální členění, registrované '
        "kategorie pozemků, budovy a objektivní hustota bydlení.</p>",
        _scope_box(context, "spatial"),
    ]
    body.append(
        _kpis(
            context,
            slug,
            "spatial",
            [
                ("municipality_area_m2", "Plocha obce", "m2", 0),
                ("cadastral_district_count", "Katastrální území", "ks", 0),
                ("municipality_part_count", "Části obce", "ks", 0),
                ("parcel_geometry_count", "Parcelní geometrie", "parcel", 0),
                ("registered_building_object_records", "Registrované stavební objekty", "budov", 0),
                ("vfr_registered_dwelling_count", "Registrované byty (VFR)", "bytů", 0),
                (
                    "mapped_residential_footprint_coverage_pct",
                    "Pokrytí mapovaných stop (%)",
                    "%",
                    2,
                ),
            ],
        )
    )
    body.append(
        _caveat_box(
            "Registrované katastrální kategorie pozemků nejsou fyzickým pokryvem ani skutečným "
            "využitím území. Registrované byty ve VFR nejsou obydlené byty ani počet obyvatel. "
            "Mapované stopy budov nejsou volným rozvojovým pozemkem. Zdrojová data mají různé "
            "referenční datumy; časová srovnatelnost je uvedena u vrstev."
        )
    )
    # land categories
    land_rows = []
    land_bars = []
    land_ids = []
    excluded_categories = 0
    for category in h.get("land_categories") or []:
        entries = category.get("metric_status") or {}
        area_entry = entries.get("registered_area_m2") or {}
        area = _number(category.get("registered_area_m2"))
        if area_entry.get("usable") is False or area is None:
            excluded_categories += 1
            continue
        name = str(category.get("category_name") or category.get("category_code") or "—")
        code = str(category.get("category_code") or "—")
        missing = _number(category.get("registered_area_missing_count"))
        land_rows.append(
            [
                code,
                name,
                cz_number(area, 0),
                "—" if missing is None else cz_number(missing, 0),
                status_cs(area_entry.get("status") or category.get("status")),
            ]
        )
        land_bars.append((f"{code} {name}", area, None, None, area_entry.get("status"), ""))
        if area_entry.get("evidence_id"):
            land_ids.append(area_entry["evidence_id"])
            context.add_claim(
                slug,
                "Registrované kategorie pozemků",
                f"Registrovaná výměra kategorie {code} {name}",
                evidence_ids=[area_entry["evidence_id"]],
                value=area,
                unit="m²",
                status=area_entry.get("consumption_status"),
            )
    if land_rows:
        # chart only derived from accepted values, sorted by category code for stability
        chart_rows = sorted(land_bars, key=lambda item: item[0])
        body.append(
            _section(
                "Registrované kategorie pozemků",
                _value_bars(
                "Registrovaná výměra podle kategorií "
                "pozemků v obci (m²). Kategorie jsou správní evidence, nikoli fyzický pokryv.",
                    "m²",
                    chart_rows,
                )
                + table_html(
                    "Registrované kategorie pozemků – obec",
                    [
                        ("Kód", "text"),
                        ("Kategorie", "text"),
                        ("Registrovaná výměra (m²)", "num"),
                        ("Chybějící výměra (počet)", "num"),
                        ("Stav", "text"),
                    ],
                    land_rows,
                )
                + _evidence_note(land_ids)
                + (
                    _caveat_box(
                        f"{excluded_categories} kategor(ií) nebylo možné použít kvůli "
                        "odmítnutému nebo nedostupnému stavu; jejich hodnoty nejsou zobrazeny "
                        "a nejsou nahrazeny nulou."
                    )
                    if excluded_categories
                    else ""
                )
                + _method_note(
                    "Nulová registrovaná výměra znamená pozorovanou nulu v evidenci, nikoli "
                    "nedostupný údaj; chybějící hodnoty jsou označeny pomlčkou."
                ),
            )
        )
    # building statistics
    building_rows = []
    building_ids = []
    building_fields = {
        "building_count": ("Budovy", 0),
        "dwelling_count_sum": ("Byty", 0),
        "completion_year_median": ("Medián roku dokončení", 0),
        "footprint_coverage_pct": ("Pokrytí stop (%)", 2),
    }
    for row in h.get("registered_building_statistics") or []:
        raw_group = str(row.get("residential_type") or "all")
        group = SPATIAL_BUILDING_TYPE_CS.get(raw_group, "Jiný typ objektů")
        entries = row.get("metric_status") or {}
        values = {}
        ids = []
        for field, _ in building_fields.items():
            entry = entries.get(field) or {}
            value = _number(row.get(field))
            values[field] = value if entry.get("usable") is not False else None
            if entry.get("usable") is not False and entry.get("evidence_id"):
                ids.append(entry["evidence_id"])
        building_rows.append(
            [group]
            + [
                _format_cell(values[field], digits)
                for field, (_, digits) in building_fields.items()
            ]
        )
        building_ids.extend(ids)
        for field, (label, digits) in building_fields.items():
            value = values[field]
            entry = entries.get(field) or {}
            if value is not None and entry.get("evidence_id"):
                context.add_claim(
                    slug,
                    "Registrované budovy",
                    f"{label} – typ {group}",
                    evidence_ids=[entry["evidence_id"]],
                    value=value,
                    unit="rok"
                    if field == "completion_year_median"
                    else ("%" if field.endswith("_pct") else "počet"),
                    status=entry.get("consumption_status"),
                )
    if building_rows:
        body.append(
            _section(
                "Registrované budovy a byty",
                table_html(
                    "Registrované budovy podle typu (obec)",
                    [
                        ("Typ", "text"),
                        ("Budovy", "num"),
                        ("Byty", "num"),
                        ("Medián roku dokončení", "num"),
                        ("Pokrytí stop (%)", "num"),
                    ],
                    building_rows,
                )
                + _evidence_note(sorted(set(building_ids)))
                + _caveat_box(
                    "Registry evidují budovy a byty podle správních údajů; nejde o skutečně "
                    "obydlené byty, domácnosti ani počet obyvatel. Medián roku dokončení "
                    "nevypovídá o technickém stavu."
                ),
            )
        )
    territorial_section = build_territorial_stock_section(context, slug)
    if territorial_section:
        body.append(territorial_section)
    # residential density rows
    density_rows = []
    density_ids = []
    for row in h.get("residential_density_context") or []:
        entries = row.get("metric_status") or {}
        raw_metric = str(row.get("metric") or "")
        metric = SPATIAL_DENSITY_METRIC_CS.get(raw_metric, "další ukazatel hustoty")
        raw_group = str(row.get("geographic_group") or "")
        raw_composition = str(row.get("composition") or "")
        group = SPATIAL_GROUP_CS.get(raw_group, "další seskupení")
        composition = SPATIAL_COMPOSITION_CS.get(raw_composition, "další složení")
        value_entry = entries.get("median") or entries.get("value") or {}
        if value_entry.get("usable") is False:
            continue
        value = _number(row.get("median"))
        if value is None:
            value = _number(row.get("value"))
        if value is None:
            continue
        evidence_id = value_entry.get("evidence_id")
        density_rows.append(
            [
                group,
                composition,
                metric,
                cz_number(value, 2),
                unit_cs(row.get("unit") or ""),
                status_cs(value_entry.get("status") or row.get("status")),
            ]
        )
        if evidence_id:
            density_ids.append(evidence_id)
            context.add_claim(
                slug,
                "Objektivní hustota bydlení",
                f"{metric} – {group}, {composition}",
                evidence_ids=[evidence_id],
                value=value,
                unit=row.get("unit") or "",
                status=value_entry.get("consumption_status"),
            )
    if density_rows:
        body.append(
            _section(
                "Objektivní hustota bydlení",
                table_html(
                    "Hustota bydlení podle metrik a seskupení",
                    [
                        ("Seskupení", "text"),
                        ("Složení", "text"),
                        ("Metrika", "text"),
                        ("Hodnota", "num"),
                        ("Jednotka", "text"),
                        ("Stav", "text"),
                    ],
                    density_rows[:40],
                )
                + _evidence_note(sorted(set(density_ids)))
                + _caveat_box(
                    "Hustota je vypočtená z mixu mřížkových buněk nebo sídelních jednotek; "
                    "různé denominátory (hrubá buňka versus stopa budov) nejsou zaměňovány. "
                    "Hraniční buňky mají uvedený podíl na hranici území. Hustota není "
                    "normativním limitem ani kapacitou rozvoje."
                ),
            )
        )
    dates = {}
    for candidate in (
        h.get("spatial_reference_dates"),
        h.get("resolved_source_dates"),
    ):
        if isinstance(candidate, dict) and candidate:
            dates = candidate
            break
    if dates:
        body.append(
            _method_note(
                "Referenční data zdrojů: " + html.escape(_spatial_dates_text(dates)) + "."
            )
        )
    if context.map_data.get("available"):
        body.append(f'<p><a href="{MAP_PAGE}.html">Zobrazit ověřené mapové vrstvy území</a></p>')
    return {
        "slug": slug,
        "title": title,
        "body": "".join(body),
        "summary": "Územní, katastrální a sídelní struktura, registrované kategorie a hustota bydlení.",
    }
