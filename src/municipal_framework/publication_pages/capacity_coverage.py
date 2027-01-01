"""Plan areas behind the residential capacity: which of them count and under what rules.

The text of the section is in ``templates/capacity_coverage.html``.
"""

from __future__ import annotations

import urllib.parse

from municipal_framework.capacity_coverage_publication import (
    AREA_TABLE_ID,
    AREA_TYPE_LABELS,
    CONDITIONS_ANCHOR,
    CSV_PATH,
    REGULATION_STATUS_LABELS,
    RULE_CONDITIONALITY_EXPLANATIONS,
    RULE_CONDITIONALITY_LABELS,
    SECTION_ANCHOR,
)
from municipal_framework.publication_common import (
    MAP_PAGE,
    _area_cs,
    _range_cs,
    capacity_coverage_publication_data,
    cz_number_or_dash,
)
from municipal_framework.publication_parts import render_body
from municipal_framework.publication_render import cz_number
from municipal_framework.publication_values import claim_cell
from municipal_framework.status_rules import Coverage, Value

SECTION = "Které plochy se do kapacity počítají?"
CATEGORY_CLAIMS = (
    ("count", "počet ploch", "ploch"),
    ("gross_area", "hrubá výměra", "m²"),
    ("unique_area", "výměra bez překryvů", "m²"),
)
AREA_CLAIMS = (
    ("unique_area_m2", "výměra bez překryvů", "m²"),
    ("gross_new_central", "hrubá nová kapacita, střední varianta", "bytů"),
    ("gross_new_low", "hrubá nová kapacita, nízká varianta", "bytů"),
    ("gross_new_high", "hrubá nová kapacita, vysoká varianta", "bytů"),
    ("additional_exact", "dodatečné byty", "bytů"),
    ("additional_lower", "dodatečné byty – dolní mez", "bytů"),
    ("additional_upper", "dodatečné byty – horní mez", "bytů"),
)


def _hectares(square_metres, digits=1):
    return cz_number_or_dash(
        None if square_metres is None else square_metres / 10_000, digits
    )


def _total(values):
    """Sum of the values, or ``None`` when there is none or one of them is missing."""
    return sum(values) if values and None not in values else None


def _is_partial(cell):
    return cell["status"] not in (Value.VALIDATED, None)


def _claim_cells(context, slug, name, cells, fields):
    """Register the cells of one category or area and return the evidence of their values."""
    evidence_ids = []
    for field, label, unit in fields:
        claim_cell(context, slug, SECTION, f"{name} – {label}", cells[field], unit)
        evidence_ids.extend(cells[field]["ids"])
    return evidence_ids


def _counted(present):
    """Number and area without overlaps of the plan areas that count towards the capacity."""
    counted = [entry for entry in present if entry["counted"]]
    square_metres = _total([entry["unique_area"]["value"] for entry in counted])
    return {
        "count": sum(entry["count"]["value"] for entry in counted),
        "square_metres": square_metres,
        "area": None if square_metres is None else _area_cs(square_metres),
        "partial": any(_is_partial(entry["unique_area"]) for entry in counted),
    }


def _category_bars(present):
    return [
        (
            entry["label"],
            entry["count"]["value"],
            cz_number(entry["count"]["value"], 0),
            ("počítá se" if entry["counted"] else "nepočítá se")
            + f" · {_area_cs(entry['gross_area']['value'])} hrubé výměry",
            "main" if entry["counted"] else "unknown",
        )
        for entry in present
    ]


def _category_rows(shown, total, counted):
    """Table of the categories; the total row needs the number of areas in all of them."""
    def area(square_metres, partial):
        partial = partial and square_metres is not None
        return _hectares(square_metres) + (" (část)" if partial else "")

    rows = [
        [
            entry["label"],
            entry["explanation"],
            cz_number_or_dash(entry["count"]["value"]),
            area(entry["gross_area"]["value"], entry["gross_partial"]),
            _hectares(entry["unique_area"]["value"]),
            "ano" if entry["counted"] else "ne",
        ]
        for entry in shown
    ]
    if total is not None:
        gross = _total([entry["gross_area"]["value"] for entry in shown])
        gross_partial = any(
            entry["gross_partial"] or _is_partial(entry["gross_area"]) for entry in shown
        )
        rows.append([
            "Celkem", "", cz_number(total, 0), area(gross, gross_partial),
            area(counted["square_metres"], counted["partial"]), "",
        ])
    return rows


def _categories(context, slug, data, evidence_ids):
    """Values about the categories of plan areas."""
    by_key = {entry["key"]: entry for entry in data["categories"]}
    excluded = by_key.pop("excluded_not_effective_plan", None)
    entries = list(by_key.values())
    present = [entry for entry in entries if (entry["count"]["value"] or 0) > 0]
    unavailable = [entry for entry in entries if entry["count"]["value"] is None]
    for entry in present + unavailable:
        evidence_ids += _claim_cells(context, slug, entry["label"], entry, CATEGORY_CLAIMS)
    if excluded and excluded["count"]["value"]:
        claim_cell(
            context, slug, SECTION, "Plochy mimo účinný územní plán – počet ploch",
            excluded["count"], "ploch",
        )
    counted = _counted(present)
    return {
        "total": data["category_total"],
        "counted": counted,
        "plan_total_differs": not data["totals_consistent"],
        "plan_total": data["total_plan_areas"],
        "bars": _category_bars(present),
        "categories": _category_rows(present + unavailable, data["category_total"], counted),
        "empty": [entry for entry in entries if entry["count"]["value"] == 0],
        "excluded": excluded["count"]["value"] if excluded else None,
        "unavailable": unavailable,
    }


def _breakdown(data, evidence_ids):
    for item in data["breakdown"]:
        evidence_ids += item["ids"]
    return {
        "breakdown": [
            [
                item["category_label"],
                f"{item['name']} ({item['code']})" if item["name"] else item["code"] or "—",
                cz_number(item["value"], 0),
            ]
            for item in data["breakdown"]
        ],
        "breakdown_complete": data["breakdown_complete"],
    }


def _rules(data, evidence_ids):
    """Verified rules by identifier and text; each names every area that it applies to."""
    modelled = {area["area_id"] for area in data["areas"]}
    rules = {}
    for area in data["areas"] + data["other_conditions"]:
        for item in area["conditions"]:
            rule = rules.setdefault((item["identifier"], item["text"]), {"types": {}, "areas": {}})
            rule["types"].update(dict.fromkeys(item["types"]))
            rule["areas"][area["area_id"]] = area["area_id"] in modelled
            evidence_ids += item["ids"]
    ordered = sorted(rules, key=lambda key: (key[0] or "~", key[1]))
    return {
        (identifier, text): {
            "anchor": f"{CONDITIONS_ANCHOR}-{place}",
            "name": identifier or f"podmínka {place}",
            "text": text,
            "types": list(rules[identifier, text]["types"]),
            "areas": list(rules[identifier, text]["areas"].items()),
        }
        for place, (identifier, text) in enumerate(ordered, start=1)
    }


def _rule_text(area):
    """What is known about the rules that the plan sets for this area."""
    rule = area["rule_conditionality"]["value"]
    if rule:
        return RULE_CONDITIONALITY_LABELS.get(rule, "jiný stav")
    return REGULATION_STATUS_LABELS.get(area["regulation_status"]["value"], "neuvedeno")


def _single_use(areas):
    """Name and code of the functional use when all areas share one, otherwise ``None``."""
    uses = {
        tuple(area[field]["value"] or "" for field in ("functional_use", "functional_use_code"))
        for area in areas
    }
    use = next(iter(uses))
    return use if len(uses) == 1 and use[0] else None


def _area_row(area, rules, *, on_map, single_use):
    def shown(field):
        return cz_number_or_dash(area[field]["value"])

    area_id, opportunity = area["area_id"], area["opportunity_type"]["value"] or ""
    link = f"[{area_id}]({MAP_PAGE}.html?plocha={urllib.parse.quote(area_id)})"
    area_rules = [rules[item["identifier"], item["text"]] for item in area["conditions"]]
    return [
        link if on_map else area_id,
        AREA_TYPE_LABELS.get(opportunity, opportunity or "—"),
        *([] if single_use else [area["functional_use"]["value"] or "—"]),
        _hectares(area["unique_area_m2"]["value"], 2),
        shown("gross_new_central"),
        _range_cs(shown("gross_new_low"), shown("gross_new_high")),
        shown("additional_exact")
        if area["additional_exact"]["value"] is not None
        else _range_cs(shown("additional_lower"), shown("additional_upper")),
        _rule_text(area),
        ", ".join(f"[{rule['name']}](#{rule['anchor']})" for rule in area_rules) or "—",
    ]


def _areas(context, slug, data, rules, evidence_ids):
    """Values about the areas with a modelled capacity, or ``None`` without any."""
    areas = data["areas"]
    if not areas:
        return None
    for area in areas:
        evidence_ids += _claim_cells(
            context, slug, f"Plocha {area['area_id']}", area, AREA_CLAIMS
        )
    on_map = bool((context.map_data or {}).get("available"))
    single_use = _single_use(areas)
    rows = [_area_row(area, rules, on_map=on_map, single_use=single_use) for area in areas]
    if data["central_total"] is not None:
        rows.append([
            "Celkem", "", *([] if single_use else [""]), "", cz_number(data["central_total"], 0),
            "", "", "", "",
        ])
    context.capacity_area_script = True
    return {
        "count": len(areas),
        "on_map": on_map,
        "single_use": single_use,
        "explained": [
            (label, RULE_CONDITIONALITY_EXPLANATIONS[label])
            for label in sorted({_rule_text(area) for area in areas})
            if label in RULE_CONDITIONALITY_EXPLANATIONS
        ],
        "rows": rows,
        "table_id": AREA_TABLE_ID,
    }


def build_capacity_coverage_section(context, slug):
    data = capacity_coverage_publication_data(context)
    if data.get("status") != Coverage.AVAILABLE:
        return ""
    evidence_ids = []
    categories = _categories(context, slug, data, evidence_ids)
    rules = _rules(data, evidence_ids)
    return render_body(
        "capacity_coverage.html",
        section=SECTION,
        anchor=SECTION_ANCHOR,
        **categories,
        **_breakdown(data, evidence_ids),
        areas=_areas(context, slug, data, rules, evidence_ids),
        rules=list(rules.values()),
        rules_anchor=CONDITIONS_ANCHOR,
        export=CSV_PATH,
        evidence_ids=evidence_ids,
    )
