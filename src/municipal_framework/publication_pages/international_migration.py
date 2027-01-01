"""Moves across the state border on the population page, next to the moves within Czechia.

The text is in ``templates/international_migration.html``.
"""

from __future__ import annotations

from markupsafe import Markup

from municipal_framework import chart_components
from municipal_framework.cz.international_migration import DATASET, FIELDS, finding_id
from municipal_framework.domain_statuses import MissingForeignMoves
from municipal_framework.migration_evidence import (
    coverage_finding_id,
    finding_is_usable,
    verify_migration_aggregate,
)
from municipal_framework.publication_common import _evidence_note, _migration_year_allowed
from municipal_framework.publication_outlook import annual_table, chart_with_values
from municipal_framework.publication_pages.population_answer import people
from municipal_framework.publication_parts import render_body
from municipal_framework.publication_render import cz_period
from municipal_framework.run_values import as_int
from municipal_framework.status_rules import Coverage, Value

CSV_PATH = "data/international-migration.csv"
CSV_FIELDS = FIELDS
ANCHOR = "stehovani-cizina"
SECTION = "Kolik lidí přichází z ciziny a kolik do ní odchází?"
PREFIX = "demography:"
# Shown number: its column, direction and the finding that proves it.
NUMBERS = {
    "Přistěhovalí z ciziny": ("international_moves", "in", finding_id),
    "Vystěhovalí do ciziny": ("international_moves", "out", finding_id),
    "Přistěhovalí z jiných obcí Česka": ("domestic_moves", "in", coverage_finding_id),
    "Vystěhovalí do jiných obcí Česka": ("domestic_moves", "out", coverage_finding_id),
}


def international_migration_data(context):
    """Rows of the verified run in the scope of the website; older runs do not have them."""
    domain = (context.manifest.get("domains") or {}).get("demography") or {}
    if DATASET not in (domain.get("analytical_files") or {}):
        return {"status": Coverage.UNAVAILABLE}
    if not context.upstream_available("demography"):
        return {"status": Coverage.UNAVAILABLE}
    rows = [
        row for row in context.upstream_rows("demography", DATASET)
        if _migration_year_allowed(context, row.get("year"))
    ]
    return {"status": Coverage.AVAILABLE if rows else Coverage.UNAVAILABLE, "rows": rows}


def international_sources(context):
    """Every source of the published rows, with those of the whole district."""
    rows = international_migration_data(context).get("rows") or []
    return {name for row in rows for name in str(row.get("source_ids") or "").split(";") if name}


def csv_rows(data):
    return [{field: row.get(field, "") for field in CSV_FIELDS} for row in data["rows"]]


def _series(context, rows):
    """``{label: {year: moves}}`` for the years in which every number is known."""
    series = {label: {} for label in NUMBERS}
    by_key = {(as_int(row["year"]), row["direction"]): row for row in rows}
    for year in sorted({year for year, _direction in by_key}):
        known = {}
        for label, (column, direction, finding) in NUMBERS.items():
            row = by_key.get((year, direction), {})
            evidence = context.all_findings.get(PREFIX + finding(year, direction))
            if row.get("status") == Value.CALCULATED and finding_is_usable(evidence):
                known[label] = as_int(row.get(column))
        if len(known) == len(NUMBERS) and None not in known.values():
            for label, value in known.items():
                series[label][year] = value
    return series


def _claim(context, slug, series):
    """Register the yearly numbers and their sums; return the evidence of the section."""
    evidence = []
    for label, values in series.items():
        column, direction, finding = NUMBERS[label]
        reference = f"upstream:demography:{DATASET}:{column}:{direction}"
        ids = [finding(year, direction) for year in values]
        for year, name in zip(values, ids, strict=True):
            context.add_claim(
                slug, SECTION, f"{label} ({year})", evidence_ids=[PREFIX + name],
                value=values[year], unit="osob/rok", status=Value.CALCULATED,
                source_reference=reference,
            )
        total = sum(values.values())
        verify_migration_aggregate(ids, total, context.all_findings, prefix=PREFIX)
        evidence += [PREFIX + name for name in ids]
        context.add_claim(
            slug, SECTION, f"{label} (celkem)", kind="migration_aggregate",
            evidence_ids=[PREFIX + name for name in ids], value=total, unit="osob",
            status=Value.CALCULATED, source_reference=reference, numeric_check=False,
        )
    return evidence


def _balance(series, arrivals, departures):
    return {year: value - series[departures][year] for year, value in series[arrivals].items()}


def _chart(series, balances, years):
    table = annual_table("Stěhování přes hranice a v rámci Česka", list(series.items()), years)
    if len(years) < 2:
        return table
    chart = chart_components.line_chart(
        "O kolik víc lidí se přistěhovalo, než odstěhovalo (za rok)",
        list(balances.items()), zero=True,
        description="Číslo pod nulou znamená, že víc lidí odešlo.",
    )
    return chart_with_values(chart, table, "Přesné počty po letech")


def build_international_migration_section(context, slug):
    data = international_migration_data(context)
    if data["status"] != Coverage.AVAILABLE:
        return ""
    series = _series(context, data["rows"])
    abroad_in, abroad_out, home_in, home_out = NUMBERS
    years = list(series[abroad_in])
    expected = {
        as_int(row["year"]) for row in data["rows"]
        if row.get("reason") != MissingForeignMoves.NO_DOMESTIC_DATA
    }
    if not expected:
        return ""
    if not years:
        return render_body(
            "international_migration.html", section=SECTION, anchor=ANCHOR, years=years,
            csv_href=CSV_PATH,
        )
    evidence = _claim(context, slug, series)
    balances = {
        "Cizina": _balance(series, abroad_in, abroad_out),
        "Ostatní obce v Česku": _balance(series, home_in, home_out),
    }
    abroad, home = (sum(values.values()) for values in balances.values())
    return render_body(
        "international_migration.html",
        section=SECTION,
        anchor=ANCHOR,
        years=years,
        period=cz_period(years[0], years[-1]),
        gaps=sorted(expected - set(years)),
        older_missing=any(
            as_int(row["year"]) < years[0]
            and row.get("reason") == MissingForeignMoves.NO_DOMESTIC_DATA for row in data["rows"]
        ),
        arrivals=sum(series[abroad_in].values()),
        departures=sum(series[abroad_out].values()),
        abroad=abroad,
        home=home,
        people=people,
        chart=Markup(_chart(series, balances, years)),
        source=Markup(_evidence_note(evidence)),
        csv_href=CSV_PATH,
    )
