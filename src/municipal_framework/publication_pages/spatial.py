"""The territory page of a composed website.

Its text is in ``templates/spatial.html`` and ``templates/territorial_stock.html``.
"""

from __future__ import annotations

from markupsafe import Markup

from municipal_framework.publication_common import (
    DOMAIN_PAGES,
    MAP_PAGE,
    PublicationContext,
    _format_cell,
    _kpis,
    _number,
    _spatial_dates_text,
    cz_number_or_dash,
    status_cs,
    territorial_stock_publication_data,
    unit_cs,
)
from municipal_framework.publication_parts import domain_page, render_body
from municipal_framework.publication_release import cz_date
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

LAND_SECTION = "Registrované kategorie pozemků"
STOCK_SECTION = "Kolik budov a bytů je v jednotlivých částech obce?"
DENSITY_SECTION = "Objektivní hustota bydlení"
KEY_FIGURES = (
    ("municipality_area_m2", "Plocha obce", "m2", 0),
    ("cadastral_district_count", "Katastrální území", "ks", 0),
    ("municipality_part_count", "Části obce", "ks", 0),
    ("parcel_geometry_count", "Parcelní geometrie", "parcel", 0),
    ("registered_building_object_records", "Registrované stavební objekty", "budov", 0),
    ("vfr_registered_dwelling_count", "Registrované byty (VFR)", "bytů", 0),
    ("mapped_residential_footprint_coverage_pct", "Pokrytí mapovaných stop (%)", "%", 2),
)
BUILDING_FIELDS = (
    ("building_count", "Budovy", 0, "počet"),
    ("dwelling_count_sum", "Byty", 0, "počet"),
    ("completion_year_median", "Medián roku dokončení", 0, "rok"),
    ("footprint_coverage_pct", "Pokrytí stop (%)", 2, "%"),
)
# (key of the count, column, name in the claim register, unit)
STOCK_COUNTS = (
    ("buildings", "Budovy celkem", "budovy celkem", "budov"),
    ("residential_buildings", "Obytné budovy", "obytné budovy", "budov"),
    ("dwellings", "Registrované byty", "registrované byty", "bytů"),
    ("dwellings_missing", "Budovy bez údaje o počtu bytů", "budovy bez údaje o počtu bytů",
     "budov"),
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


def _stock_claim(context, slug, label, cell, unit):
    if cell["value"] is None or not cell["ids"]:
        return
    aggregate = len(cell["ids"]) > 1
    context.add_claim(
        slug, STOCK_SECTION, label, evidence_ids=cell["ids"], value=cell["value"], unit=unit,
        status=cell["status"],
        kind="spatial_aggregate" if aggregate else "finding_value",
        numeric_check=not aggregate,
    )


def _share_claim(context, slug, unit, total):
    context.add_claim(
        slug, STOCK_SECTION, f"{unit['name']} – podíl na registrovaných bytech obce",
        evidence_ids=[*unit["dwellings"]["ids"], *total["dwellings"]["ids"]],
        value=round(unit["dwelling_share"], 4), unit="%",
        status=unit["dwellings"]["status"], kind="spatial_share",
        note="podíl z registrovaných bytů obce; součet částí odpovídá celku",
        numeric_check=False,
    )


def _stock_bars(parts):
    """Registered dwellings of every part with a known count."""
    bars = []
    for part in parts:
        dwellings = part["dwellings"]["value"]
        if dwellings is None:
            continue
        share = part["dwelling_share"]
        note = "" if share is None else f"{_stock_share_cs(share)} bytů obce · "
        note += f"{cz_number_or_dash(part['buildings']['value'])} budov"
        bars.append((part["name"], dwellings, cz_number(dwellings, 0), note, "main"))
    return bars


def _stock_columns(shares, show_missing):
    columns = [("Část obce", "text")] + [(column, "num") for _k, column, *_r in STOCK_COUNTS]
    missing = columns.pop()
    if shares:
        columns.append(("Podíl na bytech obce", "num"))
    return [*columns, missing] if show_missing else columns


def _stock_row(unit, name, share, show_missing):
    """One table row; ``share`` is ``None`` when the table has no column for it."""
    row = [name] + [
        cz_number_or_dash(unit[key]["value"])
        for key in ("buildings", "residential_buildings", "dwellings")
    ]
    if share is not None:
        row.append(share)
    if show_missing:
        row.append(cz_number_or_dash(unit["dwellings_missing"]["value"]))
    return row


def _stock_rows(context, slug, data, units):
    """A row for every part, the unassigned buildings and the municipal total."""
    total, shares = data["total"], data["shares_available"]
    show_missing = data["missing_by_part_available"]
    rows = []
    for unit in units:
        if shares and unit["dwelling_share"] is not None:
            _share_claim(context, slug, unit, total)
        share = _stock_share_cs(unit["dwelling_share"]) if shares else None
        rows.append(_stock_row(unit, unit["name"], share, show_missing))
        for key, _column, name, noun in STOCK_COUNTS:
            _stock_claim(context, slug, f"{unit['name']} – {name}", unit[key], noun)
    if total is not None:
        share = _stock_share_cs(100.0) if shares else None
        rows.append(_stock_row(total, "Obec celkem", share, show_missing))
        for key, _column, name, noun in STOCK_COUNTS:
            name = "budovy" if key == "buildings" else name
            _stock_claim(context, slug, f"Obec celkem – {name}", total[key], noun)
    return rows


def _stock_checks(reconciliation):
    """Whether the parts add up to the municipality, and what does not."""
    buildings, dwellings = reconciliation["buildings"], reconciliation["dwellings"]
    if buildings["status"] == dwellings["status"] == "consistent":
        return {
            "consistent": True, "problems": [],
            "buildings": cz_number(buildings["total"], 0),
            "dwellings": cz_number(dwellings["total"], 0),
        }
    problems = []
    for what, check in (("budov", buildings), ("bytů", dwellings)):
        if check["status"] == "inconsistent":
            problems.append({
                "what": what, "parts_sum": cz_number(check["parts_sum"], 0),
                "total": cz_number(check["total"], 0),
            })
        elif check["status"] == "unavailable":
            problems.append({"what": what, "parts_sum": None})
    return {"consistent": False, "problems": problems}


def _unassigned_buildings(unassigned):
    if not unassigned or not unassigned["buildings"]["value"]:
        return None
    non_residential = unassigned["types"]["non_residential"]["value"]
    residential = unassigned["residential_buildings"]["value"]
    return {
        "buildings": cz_number(unassigned["buildings"]["value"], 0),
        "known_types": non_residential is not None and residential is not None,
        "non_residential": cz_number_or_dash(non_residential),
        "residential": cz_number_or_dash(residential),
    }


def _stock_coverage(context, slug, data):
    """Share of buildings with a stated number of dwellings, when parts do not state it."""
    coverage = data["attribute_coverage"]
    cells = [coverage.get("all_buildings"), coverage.get("residential_buildings")]
    if data["missing_by_part_available"] or not all(cells):
        return None, []
    for name, cell in zip(("všechny budovy", "obytné budovy"), cells, strict=True):
        _stock_claim(context, slug, f"Budovy s uvedeným počtem bytů – {name}", cell, "%")
    shown = [_stock_share_cs(cell["value"]) for cell in cells]
    return {"all": shown[0], "residential": shown[1]}, cells


def _stock_type_rows(context, slug, units):
    rows = []
    for unit in units:
        rows.append(
            [unit["name"]]
            + [
                cz_number_or_dash(unit["types"][key]["value"])
                for key, _label, _res in TERRITORIAL_BUILDING_TYPES
            ]
            + [cz_number_or_dash(unit["buildings"]["value"]), unit["code"] or "—"]
        )
        for key, label, _res in TERRITORIAL_BUILDING_TYPES:
            _stock_claim(
                context, slug, f"{unit['name']} – {label.lower()}", unit["types"][key], "budov"
            )
    return rows


def _biggest_part(parts):
    if not parts or parts[0]["dwelling_share"] is None:
        return None
    return {
        "name": parts[0]["name"],
        "dwellings": cz_number(parts[0]["dwellings"]["value"], 0),
        "share": _stock_share_cs(parts[0]["dwelling_share"]),
    }


def territorial_stock_page(context, slug, data) -> dict:
    """Values for the section on parts; every published value is registered as a claim."""
    parts, unofficial = data["parts"], data.get("unofficial") or []
    unassigned, total = data["unassigned"], data["total"]
    units = [*parts, *unofficial, *([unassigned] if unassigned else [])]
    with_total = [*units, *([total] if total else [])]
    shares, show_missing = data["shares_available"], data["missing_by_part_available"]
    rows = _stock_rows(context, slug, data, units)
    coverage, coverage_cells = _stock_coverage(context, slug, data)
    type_rows = _stock_type_rows(context, slug, with_total)
    counted = [cell for unit in with_total for cell in (unit["buildings"], unit["dwellings"])]
    has_map = (getattr(context, "map_data", None) or {}).get("available")
    return {
        "section": STOCK_SECTION,
        "anchor": TERRITORIAL_STOCK_ANCHOR,
        "part_count": cz_number(len(parts), 0),
        "dates": [cz_date(value) for value in data["reference_dates"] or []],
        "biggest": _biggest_part(parts),
        "bars": _stock_bars(parts),
        "shares": shares,
        "show_missing": show_missing,
        "columns": _stock_columns(shares, show_missing),
        "rows": rows,
        "checks": _stock_checks(data["reconciliation"]),
        "unassigned": _unassigned_buildings(unassigned),
        "unofficial_count": len(unofficial),
        "coverage": coverage,
        "type_columns": [
            ("Část obce", "text"),
            *((label, "num") for _key, label, _res in TERRITORIAL_BUILDING_TYPES),
            ("Budovy celkem", "num"),
            ("Kód části obce", "text"),
        ],
        "type_rows": type_rows,
        "incomplete": [unit["name"] for unit in units if not unit["types_complete"]],
        "evidence_ids": [item for cell in (*counted, *coverage_cells) for item in cell["ids"]],
        "export": TERRITORIAL_STOCK_EXPORT,
        "map_page": MAP_PAGE if has_map else None,
    }


def build_territorial_stock_section(context, slug):
    data = territorial_stock_publication_data(context)
    if data.get("status") != "available":
        return ""
    return render_body("territorial_stock.html", **territorial_stock_page(context, slug, data))


def _land(context, slug, categories):
    """Registered area of every usable land category."""
    rows, bars, evidence_ids, excluded = [], [], [], 0
    for category in categories:
        entry = (category.get("metric_status") or {}).get("registered_area_m2") or {}
        area = _number(category.get("registered_area_m2"))
        if entry.get("usable") is False or area is None:
            excluded += 1
            continue
        name = str(category.get("category_name") or category.get("category_code") or "—")
        code = str(category.get("category_code") or "—")
        missing = _number(category.get("registered_area_missing_count"))
        rows.append([
            code, name, cz_number(area, 0), cz_number_or_dash(missing),
            status_cs(entry.get("status") or category.get("status")),
        ])
        bars.append((f"{code} {name}", area, None, None, entry.get("status"), ""))
        if entry.get("evidence_id"):
            evidence_ids.append(entry["evidence_id"])
            context.add_claim(
                slug, LAND_SECTION, f"Registrovaná výměra kategorie {code} {name}",
                evidence_ids=[entry["evidence_id"]], value=area, unit="m²",
                status=entry.get("consumption_status"),
            )
    bars.sort(key=lambda item: item[0])
    return {"rows": rows, "bars": bars, "evidence_ids": evidence_ids, "excluded": excluded}


def _buildings(context, slug, statistics):
    """Registered buildings and dwellings by the type of building."""
    rows, evidence_ids = [], []
    for item in statistics:
        group = SPATIAL_BUILDING_TYPE_CS.get(
            str(item.get("residential_type") or "all"), "Jiný typ objektů"
        )
        entries = item.get("metric_status") or {}
        row = [group]
        for field, label, digits, unit in BUILDING_FIELDS:
            entry = entries.get(field) or {}
            usable = entry.get("usable") is not False
            value = _number(item.get(field)) if usable else None
            row.append(_format_cell(value, digits))
            if usable and entry.get("evidence_id"):
                evidence_ids.append(entry["evidence_id"])
            if value is not None and entry.get("evidence_id"):
                context.add_claim(
                    slug, "Registrované budovy", f"{label} – typ {group}",
                    evidence_ids=[entry["evidence_id"]], value=value, unit=unit,
                    status=entry.get("consumption_status"),
                )
        rows.append(row)
    return {"rows": rows, "evidence_ids": evidence_ids}


def _density(context, slug, density_rows):
    """Usable density figures with the group of cells or units that they describe."""
    rows, evidence_ids = [], []
    for item in density_rows:
        entries = item.get("metric_status") or {}
        entry = entries.get("median") or entries.get("value") or {}
        value = _number(item.get("median"))
        if value is None:
            value = _number(item.get("value"))
        if entry.get("usable") is False or value is None:
            continue
        metric = SPATIAL_DENSITY_METRIC_CS.get(
            str(item.get("metric") or ""), "další ukazatel hustoty"
        )
        group = SPATIAL_GROUP_CS.get(str(item.get("geographic_group") or ""), "další seskupení")
        composition = SPATIAL_COMPOSITION_CS.get(
            str(item.get("composition") or ""), "další složení"
        )
        rows.append([
            group, composition, metric, cz_number(value, 2), unit_cs(item.get("unit") or ""),
            status_cs(entry.get("status") or item.get("status")),
        ])
        if entry.get("evidence_id"):
            evidence_ids.append(entry["evidence_id"])
            context.add_claim(
                slug, DENSITY_SECTION, f"{metric} – {group}, {composition}",
                evidence_ids=[entry["evidence_id"]], value=value, unit=item.get("unit") or "",
                status=entry.get("consumption_status"),
            )
    return {"rows": rows[:40], "evidence_ids": evidence_ids}


def _source_dates(highlights):
    for key in ("spatial_reference_dates", "resolved_source_dates"):
        dates = highlights.get(key)
        if isinstance(dates, dict) and dates:
            return _spatial_dates_text(dates)
    return None


def spatial_page(context: PublicationContext) -> dict:
    """Values for the territory template; every published value is registered as a claim."""
    slug = DOMAIN_PAGES["spatial"][0]
    highlights = context.highlights.get("spatial") or {}
    return {
        "sections": {"land": LAND_SECTION, "density": DENSITY_SECTION},
        "key_figures": Markup(_kpis(context, slug, "spatial", KEY_FIGURES)),
        "land": _land(context, slug, highlights.get("land_categories") or []),
        "buildings": _buildings(
            context, slug, highlights.get("registered_building_statistics") or []
        ),
        "territorial_stock": Markup(build_territorial_stock_section(context, slug)),
        "density": _density(context, slug, highlights.get("residential_density_context") or []),
        "dates": _source_dates(highlights),
        "map_page": MAP_PAGE if context.map_data.get("available") else None,
    }


def build_spatial_page(context: PublicationContext):
    return domain_page(
        context, "spatial", "spatial.html",
        "Územní, katastrální a sídelní struktura, registrované kategorie a hustota bydlení.",
        **spatial_page(context),
    )
