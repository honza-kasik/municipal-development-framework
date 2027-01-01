"""Observed and scenario values over time, drawn as a chart with its exact table."""

from __future__ import annotations

from markupsafe import Markup

from municipal_framework import chart_components
from municipal_framework.page_templates import part
from municipal_framework.publication_common import (
    _format_cell,
    _number,
    _year_from_value,
    scenario_label,
    table_html,
)
from municipal_framework.publication_render import cz_number

# Few enough for one chart. They differ in what decides about an outlook: migration and births.
CONTRASTING_SCENARIOS = ("recent", "recent_fertility3", "zero", "stress")


def annual_rows(context):
    """``{year: row}`` of the demographic history of the municipality."""
    return {
        year: row
        for row in context.historical_rows("demography", "annual.csv") or []
        if str(row.get("municipality_code")) == context.code
        and (year := _year_from_value(row.get("year"))) is not None
    }


def observed_rows(context):
    """``({year: row}, first, last)`` of the history within the observed window."""
    highlights = context.highlights.get("demography") or {}
    rows = annual_rows(context)
    first = _year_from_value(highlights.get("observed_start_year"))
    last = _year_from_value(highlights.get("observed_end_year"))
    if last is None:
        last = _year_from_value(highlights.get("opening_year"))
    if first is None:
        first = min(rows, default=None)
    if first is None or last is None:
        return {}, first, last
    return {year: rows[year] for year in range(first, last + 1) if year in rows}, first, last


def observed_values(rows, field):
    """``{year: value}`` of a count; a missing or negative value is a gap."""
    values = {year: _number(row.get(field)) for year, row in rows.items()}
    return {year: value for year, value in values.items() if value is not None and value >= 0}


def drop_unusable_ends(context, population, first, last):
    """Leave out an end of the population history that is not usable on its own."""
    for year, metric in ((first, "observed_start_population"), (last, "observed_end_population")):
        if year in population and not context.highlight_gate("demography", metric)["usable"]:
            del population[year]
    return population


def scenario_rows(context, domain, metric=None):
    """Published scenario values of a domain, of one metric or of all."""
    return [
        row
        for row in context.scenario_series
        if row["domain"] == domain and metric in (None, row["metric"])
    ]


def scenario_points(context, domain, metric, scenarios):
    """``{scenario: {year: row}}`` with known values, in the order of ``scenarios``."""
    points = {name: {} for name in scenarios}
    for row in scenario_rows(context, domain, metric):
        if row["scenario"] in points and row["value"] is not None:
            points[row["scenario"]][row["year"]] = row
    return {name: dict(sorted(years.items())) for name, years in points.items() if years}


def has_outlook(context):
    """Whether the overview has an outlook: a scenario value at the horizon."""
    horizon = _year_from_value(context.effective_horizon)
    return any(row["year"] == horizon for row in context.scenario_series)


def annual_level(values):
    """Usual annual number: the constant, or the mean when the years differ."""
    known = [value for value in values if value is not None]
    if not known:
        return {"value": None, "constant": False}
    constant = max(known) - min(known) <= 1e-6
    return {"value": known[0] if constant else sum(known) / len(known), "constant": constant}


def endpoints(context, domain, metric):
    """``{scenario: row}`` at the effective horizon."""
    horizon = _year_from_value(context.effective_horizon)
    return {
        row["scenario"]: row
        for row in scenario_rows(context, domain, metric)
        if row["year"] == horizon
    }


def claim_points(context, page, title, points, labels):
    """Register every shown scenario value; return the lines ``(label, {year: value})``."""
    lines = []
    for name, rows in points.items():
        label = labels.get(name) or scenario_label(name)
        lines.append((label, {year: row["value"] for year, row in rows.items()}))
        for year, row in rows.items():
            context.add_claim(
                page, title, f"{label} ({year})", value=row["value"], unit=row["unit"],
                status=row["status"], source_reference=row["source_reference"],
            )
    return lines


def annual_table(caption, lines, years, digits=0):
    """Exact values of a line chart, one column per line; a dash marks a missing year."""
    columns = [("Rok", "num"), *((label, "num") for label, _values in lines)]
    rows = [
        [year, *(_format_cell(values.get(year), digits) for _label, values in lines)]
        for year in years
    ]
    return table_html(caption, columns, rows)


def chart_with_values(chart, table, summary="Přesné roční hodnoty"):
    """A chart with its exact table, which starts collapsed."""
    return part("chart_values", Markup(chart), summary, content=table)


def scenario_chart(
    context, scenarios, domain, metric, title, *, unit, divisor=1, digits=2,
    labels=None, tick_digits=0, page="index",
):
    """Annual course of scenarios, or an empty text when there are fewer than two years."""
    points = scenario_points(context, domain, metric, scenarios)
    known = {year for rows in points.values() for year in rows}
    if not known or len(years := range(min(known), max(known) + 1)) < 2:
        return ""
    lines = claim_points(context, page, title, points, labels or {})
    first_row = next(iter(next(iter(points.values())).values()))
    scaled = [
        (label, {year: value / divisor for year, value in values.items()})
        for label, values in lines
    ]
    return chart_with_values(
        chart_components.line_chart(f"{title} ({unit})", scaled, digits=tick_digits),
        annual_table(f"{title} ({first_row['unit']})", lines, years, digits),
    )


def _endpoint_bar(label, row, digits):
    """Label, mark and text of one scenario; unknown values are drawn as their bounds."""
    value, lower, upper = (row[key] for key in ("value", "value_lower", "value_upper"))
    if value is None:
        text = f"{cz_number(lower, digits)} až {cz_number(upper, digits)}"
        return label, (lower, upper, "range"), text
    return label, (0, value, "second" if value < 0 else "main"), cz_number(value, digits)


def endpoint_chart(context, title, rows, digits):
    """Values at the horizon as bars; ``rows`` are ``(label, row)``."""
    if not rows:
        return ""
    for label, row in rows:
        for key in ("value", "value_lower", "value_upper"):
            if row[key] is not None:
                context.add_claim(
                    "index", title, label, value=row[key], unit=row["unit"], status=row["status"],
                    evidence_ids=[row["evidence_id"]] if row["evidence_id"] else [],
                    source_reference=f"{row['source_reference']}:{key}",
                )
    bars = [_endpoint_bar(label, row, digits) for label, row in rows]
    domain = chart_components.bar_domain([edge for _, mark, _ in bars for edge in mark[:2]])
    caption = f"{title} ({rows[0][1]['unit']})"
    chart = chart_components.bar_chart(
        caption,
        [
            chart_components.bar_row(label, chart_components.bar_line([mark], text, domain))
            for label, mark, text in bars
        ],
        value_chars=max(len(text) for _, _, text in bars) + 1,
    )
    columns = [("Scénář", "text"), ("Hodnota", "num")]
    table = table_html(caption, columns, [[label, text] for label, _, text in bars])
    return part("figure", content=chart_with_values(chart, table, "Přesné hodnoty"))
