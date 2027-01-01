"""The answer at the top of the housing need page and the charts of occupied dwellings.

The values come from the scenarios that the rest of the page shows; nothing is calculated
twice.  The text is in ``templates/housing_answer.html`` and ``templates/housing_demand.html``.
"""

from __future__ import annotations

import math

from markupsafe import Markup

from municipal_framework import chart_components
from municipal_framework.publication_common import scenario_label
from municipal_framework.publication_pages.housing_construction import construction_range
from municipal_framework.publication_parts import render_body
from municipal_framework.publication_render import about, cz_period
from municipal_framework.publication_values import defer_derived
from municipal_framework.status_rules import Value

SECTION = "Kolik bytů může obec potřebovat?"
OTHERS = "ostatní scénáře vývoje obyvatel"
SUMMARY = "composition:manifest.housing-demand:reference_profile_horizon_summary:"


def main_result(results, main):
    """The main population scenario with its occupied dwellings, or ``None``."""
    return next(
        (row for row in results if row["name"] == main and row["occupied"] is not None), None
    )


def _claim(context, slug, label, value, reference):
    defer_derived(context, slug, SECTION, label, value, "bytů", reference, status=Value.CONDITIONAL)


def _span(context, slug, results, year):
    """The lowest and the highest change of that year, or ``None`` when they look the same."""
    known = [row for row in results if row["change"] is not None and row["year"] == year]
    if not known:
        return None
    low, high = (pick(known, key=lambda row: row["change"]) for pick in (min, max))
    if len({math.copysign(about(row["change"]), row["change"]) for row in (low, high)}) == 1:
        return None
    for name, row in (("Nejnižší", low), ("Nejvyšší", high)):
        _claim(
            context, slug, f"{name} změna podle scénářů", row["change"], SUMMARY + row["scenario"]
        )
    return low["change"], high["change"]


def _occupied(context, slug, results, main, opening_year):
    """The main result, its change when it is known, and the span of all scenarios."""
    change = main["change"]
    opening = None if change is None else main["occupied"] - change
    source = SUMMARY + main["scenario"]
    _claim(context, slug, f"Obydlené byty ({main['year']})", main["occupied"], source)
    _claim(context, slug, f"Obydlené byty ({opening_year})", opening, source)
    _claim(context, slug, "Změna počtu obydlených bytů", change, source)
    return {**main, "opening": opening, "span": _span(context, slug, results, main["year"])}


def _construction(context, slug):
    """The lowest and the highest need for new dwellings, or ``None`` without a range."""
    found = construction_range(context)
    if found is None:
        return None
    least, most = found["rows"][0], found["rows"][-1]
    for name, row in (("nejméně", least), ("nejvíce", most)):
        _claim(context, slug, f"Nové byty – {name}", row["dwellings"], row["source"])
    return {
        "period": found["period"], "least": least, "most": most,
        "name": found["scenario"], "scenario": scenario_label(found["scenario"], "demography"),
    }


def build_answer(context, slug, results, main_name, opening_year):
    """Both answers, occupied dwellings and dwellings to build; a missing one is stated."""
    main = main_result(results, main_name)
    return render_body(
        "housing_answer.html",
        occupied=main and _occupied(context, slug, results, main, opening_year),
        construction=_construction(context, slug),
        opening_year=opening_year or "výchozím roce",
    )


def _lines(results, series, opening_year, main):
    """Occupied dwellings of every scenario by year, starting in the opening year."""
    lines = []
    for row in sorted(results, key=lambda row: -(row["change"] or 0)):
        values = {
            year: fields["occupied_dwellings"]
            for year, fields in series.get(row["id"], {}).items()
            if fields["occupied_dwellings"] is not None
        }
        if not values:
            continue
        if opening_year and None not in (row["occupied"], row["change"]):
            values.setdefault(opening_year, row["occupied"] - row["change"])
        lines.append((row["scenario"], values))
    # In the order of the bars; the main scenario is first and has their colour.
    return sorted(lines, key=lambda line: line[0] != main)


def occupied_charts(results, series, main_name, opening_year, horizon):
    """The course of all scenarios and their change; the main one is emphasised in both."""
    main = main_result(results, main_name)
    label = main and main["scenario"]
    bars = [(row["scenario"], row["change"]) for row in results if row["change"] is not None]
    bars.sort(key=lambda bar: -bar[1])
    lines = _lines(results, series, opening_year, label)
    emphasis = {"main": label, "others": OTHERS} if label else {}
    period = cz_period(opening_year, horizon) if opening_year and horizon else ""
    return {
        "course": Markup(chart_components.line_chart(
            f"Počet obydlených bytů podle scénářů vývoje obyvatel, {period}".rstrip(", "),
            lines,
            main=label,
        )) if lines else None,
        "changes": Markup(chart_components.change_chart(
            f"O kolik obydlených bytů víc (+) nebo méně (−) v roce {horizon}"
            f" než v roce {opening_year or 'výchozím'}",
            bars,
            max(abs(value) for _label, value in bars),
            **emphasis,
        )) if bars else None,
    }
