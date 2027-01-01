"""The services page of a composed website; its text is in ``templates/services.html``."""

from __future__ import annotations

import re

from markupsafe import Markup

from municipal_framework import (
    chart_components,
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
from municipal_framework.publication_outlook import CONTRASTING_SCENARIOS
from municipal_framework.publication_parts import domain_page
from municipal_framework.publication_render import cz_number
from municipal_framework.publication_values import claim_cell
from municipal_framework.status_rules import Coverage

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
# Age group of a school type, its lowest age and its name inside and at the start of a sentence.
SERVICES_CHILD_GROUPS = {
    "kindergarten": ("preschool_3_5", 3, "dětí ve věku 3–5 let", "Děti ve věku 3–5 let"),
    "basic_school": ("school_6_14", 6, "dětí ve věku 6–14 let", "Děti ve věku 6–14 let"),
}
# One scenario would look like a forecast. Births and migration both decide about the children.
CHILD_SCENARIOS = {name: SCENARIOS_CS[name] for name in CONTRASTING_SCENARIOS} | {
    "recent_fertility3": "Nedávná migrace a porodnost posledních 3 let",
}


def _km_cs(metres):
    if metres is None:
        return "—"
    return cz_number(metres / 1000, 1) + "\u00a0km"


def _claim(context, label, cell, unit):
    claim_cell(
        context, DOMAIN_PAGES["services"][0], SECTION, label, cell, unit,
        aggregate_kind="services_aggregate",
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


def _child_counts(context, presentation, group_id, noun, scenario, years):
    """Children of one age group by year; a year without a value or its evidence is left out."""
    counts = {}
    for year in years:
        value = _age_value_at(presentation, group_id, scenario, year)
        finding = _age_finding_for(context, group_id, scenario, year)
        if value is None or finding is None:
            continue
        counts[year] = value
        context.add_claim(
            DOMAIN_PAGES["services"][0], SECTION,
            f"{noun} v roce {year} (scénář {CHILD_SCENARIOS[scenario]})",
            evidence_ids=[finding["id"]], value=value, unit="osob",
            status=finding.get("consumption_status"), kind="finding_value",
            numeric_check=False,
        )
    return counts


def _child_group(context, presentation, group, years):
    """Chart and table of one age group in all scenarios; ``None`` without any value."""
    group_id, lowest_age, noun, title = group
    every_scenario = [
        (name, _child_counts(context, presentation, group_id, noun, scenario, years))
        for scenario, name in CHILD_SCENARIOS.items()
    ]
    series = [(name, counts) for name, counts in every_scenario if counts]
    if not series:
        return None
    # The scenarios start from the population one year before their first year.
    born_until = years[0] - 1 + lowest_age
    return {
        "title": title,
        "noun": noun,
        "scenarios": [name for name, _counts in series],
        "born_until": born_until if born_until < years[-1] else None,
        "chart": Markup(chart_components.line_chart(title, every_scenario, zero=True)),
        "columns": [("Rok", "text"), *((name, "num") for name, _counts in series)],
        "rows": [
            [str(year), *(cz_number_or_dash(counts.get(year)) for _name, counts in series)]
            for year in years
        ],
    }


def _children(context, data):
    """School capacity and the course of scenario children counts: context, never unmet need."""
    presentation = age_composition_data(context)
    horizon = _year_from_value(context.effective_horizon)
    years = [
        year for year in presentation.get("years") or [] if horizon is None or year <= horizon
    ]
    if presentation.get("status") != Coverage.AVAILABLE or not years:
        return None
    capacities, groups = [], []
    for key, group in SERVICES_CHILD_GROUPS.items():
        total = (data["capacity_totals"].get(key) or {}).get("value")
        shown = None if total is None else _child_group(context, presentation, group, years)
        if shown:
            capacities.append((FULL_LABELS[key], cz_number(total, 0)))
            groups.append(shown)
    if not groups:
        return None
    shown_everywhere = set.intersection(*(set(group["scenarios"]) for group in groups))
    shown_names = {name for group in groups for name in group["scenarios"]}
    return {
        "only_scenario": shown_names.pop() if len(shown_names) == 1 else None,
        "missing_scenarios": [
            name for name in CHILD_SCENARIOS.values() if name not in shown_everywhere
        ],
        "capacities": capacities,
        "groups": groups,
        "first_year": years[0],
        "last_year": years[-1],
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
    if data.get("status") != Coverage.AVAILABLE:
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
