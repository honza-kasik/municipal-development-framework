"""Residents and occupied dwellings in one chart, for the overview.

The text is in ``templates/outlook_people_homes.html``.
"""

from __future__ import annotations

from markupsafe import Markup

from municipal_framework import chart_components
from municipal_framework import publication_outlook as outlook
from municipal_framework.publication_common import _number, _year_from_value, scenario_label
from municipal_framework.publication_parts import render_body
from municipal_framework.publication_values import defer_derived
from municipal_framework.status_rules import Value

LINKAGE = "composition:scenario_linkage:"
PEOPLE, DWELLINGS = "Obyvatelé", "Obydlené byty"


def _ends(context, demographic, housing):
    """Both numbers in the opening and in the last year, or ``None`` when one is missing."""
    row = next(
        (row for row in context.scenario_linkage
         if row.get("scenario") == demographic
         and row.get("housing_demand_baseline_scenario_id") == housing
         and _year_from_value(row.get("horizon_year"))
         == _year_from_value(context.effective_horizon)), {},
    )
    if not (row.get("demography_usable") is row.get("housing_demand_usable") is True):
        return None
    people, later, occupied, change = (_number(row.get(column)) for column in (
        "demography_opening_population", "demography_horizon_population",
        "housing_demand_horizon_occupied_dwellings",
        "housing_demand_additional_occupied_requirement",
    ))
    year = _year_from_value(row.get("opening_year"))
    if None in (year, later, change) or not people or not occupied or occupied - change <= 0:
        return None
    return {"year": year, PEOPLE: (people, later), DWELLINGS: (occupied - change, occupied)}


def _counts(context, section, demographic, housing, ends):
    """Both numbers by year from the opening one, or ``None`` when the last year is missing."""
    horizon, found = _year_from_value(context.effective_horizon), []
    for label, domain, metric, scenario, unit in (
        (PEOPLE, "demography", "closing_population", demographic, "osob"),
        (DWELLINGS, "housing-demand", "occupied_dwellings", housing, "bytů"),
    ):
        points = outlook.scenario_points(context, domain, metric, [scenario])
        if horizon not in points.get(scenario, {}):
            return None
        [(_label, values)] = outlook.claim_points(
            context, "index", section, points, {scenario: label}
        )
        opening = ends[label][0]
        defer_derived(
            context, "index", section, f"{label} ({ends['year']})", opening, unit,
            f"{LINKAGE}{demographic}:{domain}", status=Value.CALCULATED,
        )
        found.append((label, {ends["year"]: opening, **values}))
    return found


def build_people_homes(context, section, demographic, housing):
    """Why dwellings change differently from residents; empty without both numbers."""
    ends = _ends(context, demographic, housing)
    counts = ends and _counts(context, section, demographic, housing, ends)
    if not counts:
        return ""
    lines = [
        (label, {year: (value / ends[label][0] - 1) * 100 for year, value in values.items()})
        for label, values in counts
    ]
    people, homes = ((ends[label][1] / ends[label][0] - 1) * 100 for label in (PEOPLE, DWELLINGS))
    before, after = (ends[PEOPLE][end] / ends[DWELLINGS][end] for end in (0, 1))
    for label, value, unit in (
        ("Změna počtu obyvatel", people, "%"), ("Změna počtu obydlených bytů", homes, "%"),
        ("Obyvatel na obydlený byt na začátku", before, "osob na byt"),
        ("Obyvatel na obydlený byt na konci", after, "osob na byt"),
    ):
        defer_derived(
            context, "index", section, label, value, unit, f"{LINKAGE}{demographic}",
            status=Value.CONDITIONAL,
        )
    name = scenario_label(demographic)
    years = sorted(set.union(*(set(values) for _label, values in counts)))
    chart = chart_components.line_chart(
        f"Obyvatelé a obydlené byty ve scénáři „{name}“: změna proti roku {ends['year']} v %",
        lines,
        digits=0 if max(abs(people), abs(homes)) >= 4 else 1, zero=True,
    )
    return render_body(
        "outlook_people_homes.html", scenario=name,
        people=people, homes=homes, before=before, after=after, opening_year=ends["year"],
        horizon=_year_from_value(context.effective_horizon),
        chart=Markup(outlook.chart_with_values(chart, outlook.annual_table(
            "Počet obyvatel a obydlených bytů na konci roku", counts, years,
        ))),
    )
