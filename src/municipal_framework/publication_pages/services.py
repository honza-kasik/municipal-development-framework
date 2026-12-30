"""The services page of a composed website; its text is in ``templates/services.html``."""

from __future__ import annotations

import re

from municipal_framework import (
    publication_release,
    services_publication,
)
from municipal_framework.age_composition_publication import (
    _finding_for as _age_finding_for,
)
from municipal_framework.age_composition_publication import (
    _value_at as _age_value_at,
)
from municipal_framework.age_composition_publication import (
    age_composition_data,
)
from municipal_framework.cz.demography_labels import SCENARIOS_CS
from municipal_framework.publication_common import (
    DOMAIN_PAGES,
    MAP_PAGE,
    PublicationContext,
    _year_from_value,
    cz_number_or_dash,
    services_publication_data,
)
from municipal_framework.publication_parts import domain_page
from municipal_framework.publication_render import cz_number

SECTION = "Školy, ordinace a lékárny podle částí obce"
FULL_LABELS = {key: label for key, _column, label, _family in services_publication.SERVICE_TYPES}
CHILD_UNITS = {"dítě": "dětí", "žák": "žáků"}

SERVICES_SOURCE_LABELS = {
    "school": "Rejstřík škol a školských zařízení (MŠMT)",
    "health": "Národní registr poskytovatelů zdravotních služeb (ÚZIS ČR)",
    "address": "adresní místa RÚIAN (ČÚZK)",
}
SERVICES_COUNT_NOUNS = {
    "kindergarten": ("místo mateřské školy", "místa mateřských škol", "míst mateřských škol"),
    "basic_school": ("místo základní školy", "místa základních škol", "míst základních škol"),
    "gp_adult": (
        "ordinaci praktického lékaře pro dospělé",
        "ordinace praktických lékařů pro dospělé",
        "ordinací praktických lékařů pro dospělé",
    ),
    "gp_child": (
        "ordinaci praktického lékaře pro děti",
        "ordinace praktických lékařů pro děti",
        "ordinací praktických lékařů pro děti",
    ),
    "dentist": ("zubní ordinaci", "zubní ordinace", "zubních ordinací"),
    "gynaecology": (
        "gynekologickou ordinaci",
        "gynekologické ordinace",
        "gynekologických ordinací",
    ),
    "pharmacy": ("lékárnu", "lékárny", "lékáren"),
}
SERVICES_CHILD_GROUPS = {
    "kindergarten": ("preschool_3_5", "dětí ve věku 3–5 let"),
    "basic_school": ("school_6_14", "dětí ve věku 6–14 let"),
}


def _km_cs(metres):
    if metres is None:
        return "—"
    return cz_number(metres / 1000, 1) + "\u00a0km"


def _claim(context, label, cell, unit):
    if cell["value"] is None or not cell["ids"]:
        return
    aggregate = len(cell["ids"]) > 1
    context.add_claim(
        DOMAIN_PAGES["services"][0], SECTION, label,
        evidence_ids=cell["ids"], value=cell["value"], unit=unit,
        status=cell["status"], kind="services_aggregate" if aggregate else "finding_value",
        numeric_check=not aggregate,
    )


def _services_dates_text(dates):
    bits = []
    if dates.get("school"):
        bits.append("rejstřík škol " + publication_release.cz_date(dates["school"]))
    if dates.get("health"):
        health = dates["health"]
        if len(health) == 7:
            year, month = health.split("-")
            health = f"{int(month)}/{year}"
        else:
            health = publication_release.cz_date(health)
        bits.append("registr zdravotních služeb " + health)
    if dates.get("address"):
        bits.append("adresní místa " + publication_release.cz_date(dates["address"]))
    return "; ".join(bits)


def _child_counts(context, presentation, group_id, noun, years):
    """Children of one age group in the first and the last year, or ``None`` when unknown."""
    scenario = presentation.get("reference_scenario")
    values = []
    for year in years:
        value = _age_value_at(presentation, group_id, scenario, year)
        finding = _age_finding_for(context, group_id, scenario, year)
        if value is None or finding is None:
            values.append(None)
            continue
        values.append(value)
        context.add_claim(
            DOMAIN_PAGES["services"][0], SECTION,
            f"{noun} v roce {year} (scénář {SCENARIOS_CS.get(scenario, scenario)})",
            evidence_ids=[finding["id"]], value=value, unit="osob",
            status=finding.get("consumption_status"), kind="finding_value",
            numeric_check=False,
        )
    return values


def _children(context, data):
    """School capacity next to scenario children counts: context, never unmet need."""
    presentation = age_composition_data(context)
    years = presentation.get("years") or []
    if presentation.get("status") != "available" or not years:
        return None
    scenario = presentation.get("reference_scenario")
    horizon = _year_from_value(context.effective_horizon) or years[-1]
    shown_years = (years[0], horizon if horizon in years else years[-1])
    rows = []
    for key, (group_id, noun) in SERVICES_CHILD_GROUPS.items():
        total = data["capacity_totals"].get(key) or {}
        if total.get("value") is None:
            continue
        values = _child_counts(context, presentation, group_id, noun, shown_years)
        if any(value is not None for value in values):
            label = FULL_LABELS[key]
            rows.append(
                [label[0].upper() + label[1:], cz_number(total["value"], 0)]
                + [cz_number_or_dash(value) for value in values]
            )
    if not rows:
        return None
    return {
        "scenario": SCENARIOS_CS.get(scenario, scenario),
        "first_year": shown_years[0], "last_year": shown_years[1], "rows": rows,
    }


def _municipality_counts(context, municipality):
    """Counts of places in the municipality with their nouns, for the opening sentence."""
    counts = []
    for key, full in FULL_LABELS.items():
        value = municipality[key]["value"]
        if value is None:
            continue
        _claim(context, f"Obec – {full} (registrovaná místa)", municipality[key], "míst")
        one, few, many = SERVICES_COUNT_NOUNS[key]
        noun = one if value == 1 else few if 2 <= value <= 4 else many
        counts.append(f"{cz_number(value, 0)}\u00a0{noun}")
    return counts


def _doctor_distances(parts):
    """Bars of the distance to the nearest general practitioner, the farthest part first."""
    chart_key = services_publication.CHART_SERVICE
    known = sorted(
        (unit for unit in parts if unit["distances"][chart_key]["value"] is not None),
        key=lambda unit: -unit["distances"][chart_key]["value"],
    )
    return [
        (
            unit["name"],
            unit["distances"][chart_key]["value"],
            _km_cs(unit["distances"][chart_key]["value"]),
            "nejbližší je mimo obec" if unit["outside"][chart_key] else "nejbližší je v obci",
            "main",
        )
        for unit in known
    ]


def _distance_rows(context, parts):
    """Distances of every part; an asterisk marks a nearest place outside the municipality."""
    rows, any_outside = [], False
    for unit in parts:
        row = [unit["name"]]
        for key, full in FULL_LABELS.items():
            cell = unit["distances"][key]
            text = _km_cs(cell["value"]).replace("\u00a0km", "")
            if cell["value"] is not None and unit["outside"][key]:
                text += "*"
                any_outside = True
            row.append(text)
            _claim(context, f"{unit['name']} – vzdálenost: {full}", cell, "m")
        rows.append(row)
    return rows, any_outside


def _count_rows(context, parts, municipality):
    """Counts of places in every part and in the municipality; observed zeros stay zero."""
    rows = []
    for unit in [*parts, {"name": "Obec celkem", "counts": municipality}]:
        row = [unit["name"]]
        for key, full in FULL_LABELS.items():
            cell = unit["counts"][key]
            row.append(cz_number_or_dash(cell["value"]))
            if unit.get("code"):
                _claim(context, f"{unit['name']} – {full} (registrovaná místa)", cell, "míst")
        rows.append(row)
    return rows


def _without_legal_form(name):
    return re.sub(r",\s*příspěvková organizace$", "", name)


def _schools(context, data):
    """Registered capacity of every school; ``None`` when the register has no school here."""
    facilities = data["facilities"]
    if not facilities:
        return None
    rows = []
    for item in facilities:
        cell = item["capacity"]
        unit = CHILD_UNITS.get(item["unit"], item["unit"])
        shown = "—" if cell["value"] is None else f"{cz_number(cell['value'], 0)}\u00a0{unit}"
        name = _without_legal_form(re.sub(r",\s*okres\s+[^,]+$", "", item["name"]))
        rows.append([name, shown, ", ".join(item["part_names"]) or "—"])
        _claim(
            context, f"{item['name']} – kapacita ({FULL_LABELS[item['service_type']]})", cell, unit
        )
    for key, total in data["capacity_totals"].items():
        _claim(context, f"Obec – kapacita: {FULL_LABELS[key]}", total, "míst")
    return {
        "rows": rows,
        "shared": [
            _without_legal_form(item["name"]) for item in facilities if len(item["part_names"]) > 1
        ],
        "beyond": [
            _without_legal_form(item["name"]) for item in facilities if item["places_outside"] != 0
        ],
    }


def _has_map(context):
    return bool(context.map_data.get("available")) and any(
        layer.get("domain") == "services" for layer in context.map_data.get("layers") or []
    )


def services_page(context: PublicationContext) -> dict:
    """Values for the services template; every published value is registered as a claim."""
    data = services_publication_data(context)
    if data.get("status") != "available":
        return {"available": False}
    parts, municipality = data["parts"], data["municipality"]
    counts = _municipality_counts(context, municipality)
    bars = _doctor_distances(parts)
    distance_rows, any_outside = _distance_rows(context, parts)
    count_rows = _count_rows(context, parts, municipality)
    schools = _schools(context, data)
    return {
        "available": True,
        "section": SECTION,
        "anchor": services_publication.SECTION_ANCHOR,
        "counts": counts,
        "farthest": {"name": bars[0][0], "distance": bars[0][2]} if bars else None,
        "counts_lower_bound": data.get("counts_lower_bound"),
        "bars": bars,
        "columns": [("Část obce", "text")]
        + [(column, "num") for _key, column, _f, _fam in services_publication.SERVICE_TYPES],
        "distance_rows": distance_rows,
        "any_outside": any_outside,
        "count_rows": count_rows,
        "schools": schools,
        "children": _children(context, data) if schools else None,
        "sources": list(SERVICES_SOURCE_LABELS.values()),
        "dates": _services_dates_text(data["reference_dates"]),
        "source_missing": bool(data["unavailable_sources"]),
        "map_page": MAP_PAGE if _has_map(context) else None,
    }


def build_services_page(context: PublicationContext):
    data = services_page(context)
    summary = "Registrované školy, ordinace a lékárny a vzdálenost k nim z částí obce."
    if not data["available"]:
        summary = DOMAIN_PAGES["services"][1]
    return domain_page(context, "services", "services.html", summary, **data)
