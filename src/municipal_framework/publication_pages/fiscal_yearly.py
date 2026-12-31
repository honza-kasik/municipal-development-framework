"""The difference in shared taxes by year; its text is in ``templates/fiscal_yearly.html``."""

from __future__ import annotations

from markupsafe import Markup

from municipal_framework import chart_components
from municipal_framework import publication_outlook as outlook
from municipal_framework.publication_common import DOMAIN_PAGES, scenario_label
from municipal_framework.publication_parts import render_body
from municipal_framework.publication_render import cz_number

METRIC = "annual_difference_vs_constant_population_czk"
MILLION = 1_000_000
ANCHOR = "rozdil-po-letech"
TITLE = "Rozdíl příjmů ze sdílených daní proti stálému počtu obyvatel"


def _by_scenario(context):
    """``{scenario: {year: row}}``; a row without an exact value has its bounds."""
    rows = {}
    for row in outlook.scenario_rows(context, "fiscal", METRIC):
        rows.setdefault(row["scenario"], {})[row["year"]] = row
    names = [name for name in outlook.CONTRASTING_SCENARIOS if name in rows]
    return {name: rows[name] for name in [*names, *sorted(rows.keys() - set(names))]}


def has_course(context):
    """Whether the fiscal page shows the difference year by year."""
    years = {row["year"] for row in outlook.scenario_rows(context, "fiscal", METRIC)}
    return len(years) > 1


def _edges(row):
    """The value, or its bounds when the exact value is not known."""
    if row["value"] is not None:
        return [("", row["value"])]
    return [(f":{key}", row[key]) for key in ("value_lower", "value_upper")]


def _decimals(scenarios):
    """Decimals of the table and of the chart; a small municipality needs more of them."""
    peak = max(
        abs(value) / MILLION
        for rows in scenarios.values() for row in rows.values() for _suffix, value in _edges(row)
    )
    return (1, 0) if peak >= 10 else (1, 1) if peak >= 1 else (2, 2)


def _cell(context, label, row, digits):
    """Displayed millions of one year; every shown number is registered as a claim."""
    if row is None:
        return "—"
    for suffix, value in _edges(row):
        context.add_claim(
            DOMAIN_PAGES["fiscal"][0], TITLE, f"{label} ({row['year']})", value=value,
            unit=row["unit"], status=row["status"],
            source_reference=row["source_reference"] + suffix,
        )
    return " až ".join(cz_number(value / MILLION, digits) for _suffix, value in _edges(row))


def _lines(scenarios):
    """Lines of the chart; a scenario known only by its bounds has none."""
    lines = {}
    for name, rows in scenarios.items():
        values = {
            year: row["value"] / MILLION
            for year, row in sorted(rows.items()) if row["value"] is not None
        }
        if values:
            lines[name] = (scenario_label(name), values)
    contrasting = [name for name in outlook.CONTRASTING_SCENARIOS if name in lines]
    drawn = contrasting if len(contrasting) > 1 else list(lines)
    return [lines[name] for name in drawn[: len(outlook.CONTRASTING_SCENARIOS)]]


def build_fiscal_course(context):
    """The section with the chart and the table, or an empty text for less than two years."""
    if not has_course(context):
        return ""
    scenarios = _by_scenario(context)
    known = {year for rows in scenarios.values() for year in rows}
    years = range(min(known), max(known) + 1)
    lines = _lines(scenarios)
    digits, chart_digits = _decimals(scenarios)
    chart = ""
    caption = f"{TITLE} (mil. Kč za rok)"
    if lines:
        chart = chart_components.line_chart(caption, lines, digits=chart_digits, zero=True)
    labels = {name: scenario_label(name) for name in scenarios}
    first, last = ([rows[year] for rows in scenarios.values() if year in rows]
                   for year in (years[0], years[-1]))
    at_end = [value / MILLION for row in last for _suffix, value in _edges(row)]
    return render_body(
        "fiscal_yearly.html",
        anchor=ANCHOR,
        caption=caption,
        first_year=years[0],
        last_year=years[-1],
        price_year=(context.highlights.get("fiscal") or {}).get("tax_base_year"),
        starts_at_zero=all(row["value"] == 0 for row in first),
        lowest=cz_number(min(at_end), digits),
        highest=cz_number(max(at_end), digits),
        scenario_count=len(scenarios),
        some_end_earlier=len(last) < len(scenarios),
        chart=Markup(chart),
        some_only_in_table=len(lines) < len(scenarios),
        columns=[("Rok", "text"), *((label, "num") for label in labels.values())],
        rows=[
            [str(year), *(_cell(context, labels[name], rows.get(year), digits)
                          for name, rows in scenarios.items())]
            for year in years
        ],
    )
