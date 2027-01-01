"""Cards of the overview that lead to the other pages.

The texts are in ``templates/overview_card.html``.
"""

from __future__ import annotations

from markupsafe import Markup

from municipal_framework import (
    commuting_publication,
    services_publication,
    transport_publication,
    waste_publication,
)
from municipal_framework.age_composition_publication import build_age_overview_card
from municipal_framework.census_composition_publication import SECTION_ANCHOR as CENSUS_ANCHOR
from municipal_framework.fiscal_sensitivity_publication import (
    build_fiscal_sensitivity_overview_card,
)
from municipal_framework.publication_common import (
    DOMAIN_PAGES,
    MAP_PAGE,
    _area_cs,
    _money_cs,
    _number,
    _year_from_value,
    census_household_dwelling_data,
    commuting_publication_data,
    functional_expenditure_data,
    scenario_label,
    services_publication_data,
    territorial_stock_publication_data,
    transport_publication_data,
    waste_publication_data,
)
from municipal_framework.publication_parts import render_body
from municipal_framework.publication_values import finding_or_reference, usable_rows
from municipal_framework.status_rules import Coverage
from municipal_framework.territorial_stock_publication import SECTION_ANCHOR as STOCK_ANCHOR

SECTION = "Přehled podle domén"
FISCAL_EFFECT = "cumulative_demographic_effect_czk"
REQUIREMENT = "additional_occupied_requirement"
MAP_GROUPS = (
    (("plan", "housing", "capacity"), "územní plán"),
    (("soil_protection",), "ochrana půdy"),
    (("flood_primary", "flood_secondary"), "záplavová území"),
    (("services",), "školy, lékaři a lékárny"),
    (("other_constraints",), "ochrana přírody a další omezení"),
)


def _card(topic, page, anchor="", **data):
    href = f"{page}.html" + (f"#{anchor}" if anchor else "")
    return render_body("overview_card.html", topic=topic, href=href, **data)


def _domain_card(domain, **data):
    return _card(domain, DOMAIN_PAGES[domain][0], **data)


def _claim(context, label, reference, value, unit, evidence_id=None):
    if value is None:
        return
    origin = finding_or_reference(
        context, context.usable_evidence_ids([evidence_id]), value,
        f"composition:manifest.highlights:{reference}", kind="manifest_highlight",
    )
    context.add_claim("index", SECTION, label, value=value, unit=unit, **origin)


def _claimed_gates(context, domain, fields):
    """Highlights that one card shows together, or ``None`` unless all of them are usable.

    ``fields`` maps a metric to its label and unit.
    """
    gates = [context.highlight_gate(domain, metric) for metric in fields]
    if not all(gate["usable"] for gate in gates):
        return None
    for gate, (metric, (label, unit)) in zip(gates, fields.items(), strict=True):
        value = _number(gate["value"])
        _claim(context, label, f"{domain}:{metric}", value, unit, gate.get("evidence_id"))
    return gates


def _population(context):
    gates = _claimed_gates(context, "demography", {
        "observed_start_population": ("Počet obyvatel na počátku okna", "osob"),
        "observed_end_population": ("Počet obyvatel na konci okna", "osob"),
    })
    if not gates:
        return ""
    highlights = context.highlights["demography"]
    return _domain_card(
        "demography",
        start=gates[0]["display"],
        start_year=highlights.get("observed_start_year"),
        end=gates[1]["display"],
        end_year=highlights.get("observed_end_year"),
    )


def _finance(context):
    year = (context.highlights.get("finance") or {}).get("latest_actual_year")
    gates = _claimed_gates(context, "finance", {
        "latest_actual_total_revenue_czk_nominal": (f"Celkové příjmy {year}", "CZK"),
        "latest_actual_total_expenditure_czk_nominal": (f"Celkové výdaje {year}", "CZK"),
    })
    if not gates:
        return ""
    revenue, expenditure = (_money_cs(gate["value"]) for gate in gates)
    return _domain_card("finance", year=year, revenue=revenue, expenditure=expenditure)


def _shared_taxes(context):
    latest = (context.highlights.get("rud") or {}).get("latest_period") or {}
    share, year = latest.get("recomputed_share_main_pct"), latest.get("allocation_year")
    if share is None:
        return ""
    _claim(
        context, f"Přepočtený hlavní podíl RUD ({year})",
        "rud:latest_period.recomputed_share_main_pct", _number(share), "%",
    )
    return _domain_card("rud", share=share, year=year)


def _fiscal(context):
    rows = [
        row
        for row in usable_rows((context.highlights.get("fiscal") or {}).get("horizon_summary"))
        if _number(row.get(FISCAL_EFFECT)) is not None
    ]
    if not rows:
        return ""
    amounts = {}
    for name, what, choose in (("low", "Nejnižší", min), ("high", "Nejvyšší", max)):
        row = choose(rows, key=lambda row: _number(row[FISCAL_EFFECT]))
        scenario = scenario_label(str(row.get("scenario") or ""), "demography")
        value = _number(row[FISCAL_EFFECT])
        _claim(
            context, f"{what} podmíněný fiskální rozdíl – {scenario}",
            f"fiscal:horizon_summary.{FISCAL_EFFECT}", value, "CZK", row.get("evidence_id"),
        )
        amounts[name] = _money_cs(value)
    return _domain_card("fiscal", horizon=context.effective_horizon, **amounts)


def _housing(context):
    gates = _claimed_gates(context, "housing", {
        "census_2021_dwellings_total": ("Byty celkem (Census 2021)", "bytů"),
        "census_2021_dwellings_occupied": ("Obydlené byty (Census 2021)", "bytů"),
    })
    if not gates:
        return ""
    return _domain_card("housing", total=gates[0]["display"], occupied=gates[1]["display"])


def _scenario_name(row):
    return str(row.get("demographic_scenario") or row.get("scenario_id") or "")


def _housing_demand(context):
    """Range of the change over the scenarios, without the constant population if possible."""
    highlights = context.highlights.get("housing-demand") or {}
    usable = usable_rows(highlights.get("reference_profile_horizon_summary"))
    rows = [row for row in usable if _scenario_name(row) != "constant_population"] or usable
    changes = [
        {
            "scenario": scenario_label(_scenario_name(row).split("|")[0], "demography"),
            "value": value,
        }
        for row in rows
        if (value := _number(row.get(REQUIREMENT))) is not None
    ]
    if not changes:
        return ""
    low = min(changes, key=lambda change: change["value"])
    high = max(changes, key=lambda change: change["value"])
    for change, what in ((low, "největší"), (high, "nejmenší")):
        _claim(
            context,
            f"Změna potřeby obydlených bytů proti výchozímu stavu – {what} pokles "
            f"({context.effective_horizon})",
            f"housing-demand:reference_profile_horizon_summary.{REQUIREMENT}",
            change["value"], "bytů",
        )
    return _domain_card(
        "housing-demand",
        low=low,
        high=high,
        horizon=context.effective_horizon,
        opening_year=_year_from_value(highlights.get("opening_year")),
    )


def _territory(context):
    gates = _claimed_gates(context, "spatial", {
        "municipality_area_m2": ("Plocha obce", "m²"),
        "parcel_geometry_count": ("Parcelní geometrie", "parcel"),
    })
    if not gates:
        return ""
    return _domain_card(
        "spatial", area=_area_cs(gates[0]["value"]), parcels=gates[1]["display"]
    )


def _planning(context):
    metric = "effective_plan_area_count"
    gate = context.highlight_gate("spatial-planning", metric)
    has_areas = gate["usable"] and _number(gate["value"]) not in (None, 0)
    if has_areas:
        _claimed_gates(context, "spatial-planning", {metric: ("Účinné plánovací plochy", "ploch")})
    return _domain_card("spatial-planning", areas=gate["display"] if has_areas else None)


def _capacity(_context):
    return _domain_card("spatial-capacity")


def build_functional_expenditure_overview_card(context):
    """Route to the expenditure by function (issue #30)."""
    data = functional_expenditure_data(context)
    if data["status"] != Coverage.AVAILABLE:
        return ""
    years = sorted(data["years"])
    rows = data["years"][years[-1]]["rows"]
    largest = next((row["label"].lower() for row in rows if (row.get("total") or 0) > 0), None)
    return _card(
        "expenditure", "finance", "vydaje-podle-oblasti",
        first=years[0], last=years[-1], largest=largest,
    )


def build_census_overview_card(context):
    """Route to the households and dwellings of the census (issue #32)."""
    if census_household_dwelling_data(context)["status"] != Coverage.AVAILABLE:
        return ""
    return _card("census", "bydleni", CENSUS_ANCHOR)


def build_territorial_stock_overview_card(context):
    """Route to the comparison of municipality parts (issue #34)."""
    if territorial_stock_publication_data(context).get("status") != Coverage.AVAILABLE:
        return ""
    return _card("stock", "uzemi", STOCK_ANCHOR)


def build_services_overview_card(context):
    if services_publication_data(context).get("status") != Coverage.AVAILABLE:
        return ""
    return _card("services", DOMAIN_PAGES["services"][0], services_publication.SECTION_ANCHOR)


def build_commuting_overview_card(context):
    data = commuting_publication_data(context)
    if data.get("status") != Coverage.AVAILABLE:
        return ""
    return _card(
        "commuting", commuting_publication.PAGE_SLUG, commuting_publication.SECTION_ANCHOR,
        net=data["net"]["total"]["value"], year=_year_from_value(data["census_date"]),
    )


def build_transport_overview_card(context):
    data = transport_publication_data(context)
    if data.get("status") != Coverage.AVAILABLE or not data["destinations"]:
        return ""
    first, part = data["destinations"][0], data["main_part"]
    row = transport_publication.find_leading(data, "working", "to", first["code"])
    return _card(
        "transport", transport_publication.PAGE_SLUG, transport_publication.SECTION_ANCHOR,
        destination=first["name"],
        part=part["name"] if part else None,
        journeys=row["cells"]["connections"]["value"] if row else None,
        incomplete=transport_publication.incomplete_sentence(row) if row else "",
    )


def build_waste_overview_card(context):
    data = waste_publication_data(context)
    if data.get("status") != Coverage.AVAILABLE:
        return ""

    def latest(metric):
        year = waste_publication.latest_year(data, metric)
        value = waste_publication.cell(data, metric, year)["value"] if year else None
        return {"year": year, "value": value} if year else None

    return _card(
        "waste", waste_publication.PAGE_SLUG,
        mixed=latest("mixed_waste_kg"), paid=latest("net_contribution_czk"),
    )


def build_map_overview_card(context):
    """Card that names what the interactive map really shows."""
    map_data = getattr(context, "map_data", None) or {}
    if not map_data.get("available"):
        return ""
    groups = {layer.get("ui_group") for layer in map_data.get("layers") or []}
    layers = [label for keys, label in MAP_GROUPS if groups.intersection(keys)]
    return _card("map", MAP_PAGE, "geo-map", layers=layers)


# The domain that a card needs, in the order of the overview.
CARDS = (
    ("demography", _population),
    ("finance", _finance),
    ("rud", _shared_taxes),
    ("fiscal", _fiscal),
    ("housing", _housing),
    ("housing-demand", _housing_demand),
    ("spatial", _territory),
    ("spatial-planning", _planning),
    ("spatial-capacity", _capacity),
    ("demography", lambda context: build_age_overview_card(context, "index")),
    ("fiscal", lambda context: build_fiscal_sensitivity_overview_card(context, "index")),
    ("finance", build_functional_expenditure_overview_card),
    ("housing", build_census_overview_card),
    (None, build_territorial_stock_overview_card),
    (None, build_services_overview_card),
    (None, build_commuting_overview_card),
    (None, build_transport_overview_card),
    (None, build_waste_overview_card),
    (None, build_map_overview_card),
)


def overview_cards(context):
    """Cards of the selected domains that have something to show."""
    cards = [
        build(context) for domain, build in CARDS if domain is None or domain in context.domains
    ]
    return [Markup(card) for card in cards if card]
