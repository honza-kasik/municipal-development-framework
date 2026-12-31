"""Housing in the outlook of the overview: dwellings needed and dwellings that could be built."""

from __future__ import annotations

from functools import partial

from markupsafe import Markup

from municipal_framework import household_pace
from municipal_framework import publication_outlook as outlook
from municipal_framework.capacity_coverage_publication import (
    SECTION_ANCHOR as CAPACITY_COVERAGE_ANCHOR,
)
from municipal_framework.census_composition_publication import SECTION_ANCHOR as CENSUS_ANCHOR
from municipal_framework.publication_common import (
    HOUSING_PROFILE_SHORT_CS,
    _capacity_static_requirement,
    _housing_stock_loss_rate,
    _number,
    _year_from_value,
    capacity_coverage_publication_data,
    census_household_dwelling_data,
    scenario_label,
)
from municipal_framework.publication_parts import render_body
from municipal_framework.publication_render import about, cz_period, half_up
from municipal_framework.publication_values import defer_derived, matches_findings

SECTION = "Kolik bytů může být potřeba a proč"
CAPACITY_SECTION = "Kolik bytů by se mohlo postavit"
OCCUPANCY = "modelled_household_persons_per_occupied_dwelling"
GROSS = "cumulative_gross_new_construction"
STOCK_SHORT = {
    "reference": "",
    "replacement_maintenance": "+ úbytek fondu",
    "replacement_and_partial_activation": "+ úbytek a využití neobydlených",
    "partial_vacancy_activation": "+ využití neobydlených",
    "released_units_reuse_0_5": "+ poloviční znovuvyužití",
    "conversion_additions_0_001": "+ konverze 0,1 %",
}
# Title of the annual chart, title of the values at the horizon, unit and decimal places.
CHARTS = {
    "occupancy": (
        OCCUPANCY, "Modelový počet osob z domácností na obydlený byt v čase",
        "Modelový počet osob z domácností na obydlený byt", "osob/byt", 2, 2,
    ),
    "occupied": (
        "occupied_dwellings", "Počet obydlených bytů v čase",
        "Počet obydlených bytů na konci období", "bytů", 0, 0,
    ),
    "gross": (
        GROSS, "Hrubá nová výstavba v součtu v čase",
        "Hrubá nová výstavba v součtu za modelované období", "bytů", 1, 0,
    ),
}
COMPARED = (
    (
        "deliverable", "conditional_deliverable_gross_dwellings",
        "Uvažované tempo výstavby ve zbývajícím období (hrubé byty)",
    ),
    (
        "requirement", "remaining_gross_new_construction_requirement",
        "Modelová potřeba nové výstavby v hlavní variantě bydlení (hrubé byty)",
    ),
)


def _variant(context, name):
    """Names of the household profile and of the dwelling stock in a housing scenario."""
    _demographic, profile, stock = name.split("|")
    short = HOUSING_PROFILE_SHORT_CS.get(profile) or scenario_label(profile, "profile")
    stock_short = STOCK_SHORT.get(stock, scenario_label(stock, "stock"))
    loss = _housing_stock_loss_rate(context, stock)
    return {
        "short": f"{short} {stock_short}".strip(),
        "profile": scenario_label(profile, "profile"),
        "stock": scenario_label(stock, "stock"),
        "loss": loss * 100 if loss is not None and loss > 0 else None,
    }


def _census_occupancy(context):
    """Residents per occupied dwelling observed by the census."""
    finding = context.first_finding(
        "housing-demand", field="census_mean_residents_per_occupied_dwelling"
    )
    year, value = (_year_from_value(finding.get("year")), _number(finding.get("value"))) if (
        finding
    ) else (None, None)
    if not year or value is None:
        return None
    context.add_claim(
        "index", SECTION, "Osoby na obydlený byt při sčítání", value=value,
        evidence_ids=[finding["id"]], unit="osob/byt", status="observed",
    )
    return {"year": year, "value": value}


def _chart(context, name, scenarios, variants):
    metric, title, end_title, unit, digits, tick_digits = CHARTS[name]
    labels = {scenario: variants[scenario]["short"] for scenario in scenarios}
    chart = outlook.scenario_chart(
        context, scenarios, "housing-demand", metric, title,
        unit=unit, digits=digits, tick_digits=tick_digits, labels=labels,
    )
    if not chart:
        rows = outlook.endpoints(context, "housing-demand", metric)
        shown = [(labels[name], rows[name]) for name in scenarios if name in rows]
        chart = outlook.endpoint_chart(context, end_title, shown, digits)
    return Markup(chart)


def _difference(claim, unchanged, main):
    """How many more occupied dwellings the main variant needs than unchanged households."""
    if not unchanged or not main or None in (unchanged["value"], main["value"]):
        return None
    change = main["value"] - unchanged["value"]
    claim(
        "Rozdíl v počtu obydlených bytů kvůli změně velikosti domácností", change, "bytů",
        f"{main['source_reference']} minus {unchanged['source_reference']}",
    )
    direction = 0 if abs(change) <= 0.5 else 1 if change > 0 else -1
    return {"direction": direction, "dwellings": about(change, tens_from=10)}


def _construction_period(context, scenarios):
    horizon = _year_from_value(context.effective_horizon)
    years = {
        row["year"]
        for row in outlook.scenario_rows(context, "housing-demand", GROSS)
        if row["scenario"] in scenarios and row["year"] <= horizon
    }
    return cz_period(min(years), max(years))


def _construction(context, claim, main, replacement):
    """New dwellings in the main variant, without and with an annual loss of dwellings."""
    gross = outlook.endpoints(context, "housing-demand", GROSS)
    rows = [gross.get(name) or {} for name in (main, replacement)]
    if any(row.get("value") is None for row in rows):
        return None
    loss = _housing_stock_loss_rate(context, replacement.split("|")[2])
    if loss is not None:
        claim(
            "Modelový roční úbytek fondu v hypotetickém scénáři", round(loss * 100, 3),
            "% ročně",
            "upstream:housing-demand:parameters.json:stock_scenarios:"
            "replacement_maintenance:annual_stock_loss_rate",
        )
    dwellings = [half_up(row["value"]) for row in rows]
    for row, value, what in zip(rows, dwellings, (
        "bez ztrát fondu", "s ročním úbytkem fondu"
    ), strict=True):
        claim(
            f"Nové byty v hlavní variantě {what}", value, "bytů", row["source_reference"]
        )
    return {
        "period": _construction_period(context, (main, replacement)),
        "loss": None if loss is None else loss * 100,
        "main": dwellings[0],
        "replacement": dwellings[1],
    }


def _comparison(context, static):
    """Pace of construction and requirement in the remaining years, when both are proven."""
    if not static.get("comparison_available"):
        return None
    figures = {}
    for key, field, label in COMPARED:
        value, evidence_ids = static[field], static[f"{key}_evidence_ids"]
        if value is not None and evidence_ids and matches_findings(context, evidence_ids, value):
            figures[key] = value
            context.add_claim(
                "index", CAPACITY_SECTION, label, value=value, unit="bytů",
                status="conditional", evidence_ids=evidence_ids,
            )
    return figures if len(figures) == len(COMPARED) else None


def build_outlook_capacity(context, demographic_scenario):
    if "spatial-capacity" not in context.domains:
        return ""
    static = _capacity_static_requirement(context)
    if not static.get("available"):
        return render_body("outlook_capacity.html", available=False)
    capacity, status = static["central_gross_new_stock"], static["central_status"]
    context.add_claim(
        "index", CAPACITY_SECTION,
        "Celkový hrubý potenciál posuzovaných ploch (statická kapacita)",
        value=capacity, unit="bytů", status=status["consumption_status"],
        evidence_ids=context.usable_evidence_ids([status.get("evidence_id")]),
        source_reference=(
            "composition:manifest.highlights:spatial-capacity:scenario_summary:central:"
            "gross_new_stock_capacity_dwellings"
        ),
    )
    coverage = capacity_coverage_publication_data(context).get("status") == "available"
    return render_body(
        "outlook_capacity.html",
        available=True,
        section=CAPACITY_SECTION,
        capacity=capacity,
        comparison=_comparison(context, static),
        scenario=scenario_label(str(static.get("reference_scenario") or demographic_scenario)),
        horizon=_year_from_value(context.effective_horizon),
        coverage_anchor=CAPACITY_COVERAGE_ANCHOR if coverage else None,
        has_map=context.map_data.get("available"),
    )


def reference_demography(context):
    """Demographic scenario that the published housing requirement uses."""
    highlights = context.highlights.get("housing-demand") or {}
    return (
        highlights.get("preferred_demographic_scenario")
        or highlights.get("baseline_demographic_scenario")
        or "recent"
    )


def build_outlook_housing(context):
    highlights = context.highlights.get("housing-demand") or {}
    demographic = reference_demography(context)
    profile = highlights.get("baseline_profile") or "reference"
    stock = highlights.get("baseline_stock_scenario") or "reference"
    base = f"{demographic}|{profile}|{stock}"
    unchanged = f"{demographic}|{household_pace.AS_IN_CENSUS}|{stock}"
    faster = f"{demographic}|{household_pace.RECENT}|{stock}"
    replacement = f"{demographic}|{profile}|replacement_maintenance"
    occupied = outlook.endpoints(context, "housing-demand", "occupied_dwellings")
    if base not in occupied:
        return ""
    claim = partial(_claim_derived, context)
    # Both lists stay in the order of the charts, without repeating a scenario.
    compared = [
        name for name in dict.fromkeys((unchanged, base, faster)) if name in occupied
    ]
    built = [*compared, replacement]
    variants = {name: _variant(context, name) for name in built}
    census = _census_occupancy(context)
    census_data = census_household_dwelling_data(context)
    return render_body(
        "outlook_housing.html",
        section=SECTION,
        horizon=_year_from_value(context.effective_horizon),
        scenario=scenario_label(demographic),
        census=census,
        charts={
            name: _chart(context, name, built if name == "gross" else compared, variants)
            for name in CHARTS
        },
        difference=_difference(
            claim, occupied.get(unchanged), occupied[base] if unchanged != base else None
        ),
        variants=list(variants.values()),
        construction=_construction(context, claim, base, replacement),
        census_anchor=CENSUS_ANCHOR if census_data["status"] == "available" else None,
        capacity=Markup(build_outlook_capacity(context, demographic)),
    )


def _claim_derived(context, label, value, unit, reference):
    defer_derived(
        context, "index", SECTION, label, value, unit, reference, status="conditional"
    )
