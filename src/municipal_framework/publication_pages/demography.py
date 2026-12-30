"""The demography page of a composed website; its text is in ``templates/demography.html``."""

from __future__ import annotations

from markupsafe import Markup

from municipal_framework import chart_components, publication_series
from municipal_framework.age_composition_publication import (
    age_composition_data,
    age_public_payload,
    build_age_composition_section,
)
from municipal_framework.publication_common import (
    DOMAIN_PAGES,
    PublicationContext,
    _dataset_exact_tables,
    _explorer_block,
    _kpis,
    _number,
)
from municipal_framework.publication_pages.demography_migration import (
    build_demography_migration_section,
)
from municipal_framework.publication_pages.demography_scenarios import build_demography_scenarios
from municipal_framework.publication_pages.population_peers import build_population_peers_section
from municipal_framework.publication_parts import domain_page
from municipal_framework.publication_render import cz_number
from municipal_framework.publication_values import defer_derived

# Label, unit and decimal places of every annual metric, by the exact table that lists it.
MOVEMENT_FIELDS = {
    "population": ("Počet obyvatel k 31. 12.", "osob", 0),
    "births": ("Narození", "osob", 0),
    "deaths": ("Zemřelí", "osob", 0),
    "natural_change": ("Přirozená měna", "osob", 0),
    "immigration": ("Přistěhovalí", "osob", 0),
    "emigration": ("Vystěhovalí", "osob", 0),
    "net_migration": ("Saldo stěhování", "osob", 0),
    "statistical_residual": ("Statistické reziduum", "osob", 0),
}
STRUCTURE_FIELDS = {
    "age_0_14_pct": ("Věk 0–14", "%", 1),
    "age_15_64_pct": ("Věk 15–64", "%", 1),
    "age_65_plus_pct": ("Věk 65+", "%", 1),
    "average_age": ("Průměrný věk", "let", 2),
    "completed_dwellings": ("Dokončené byty", "bytů", 0),
}
# The chart offers the metrics in this order.
HISTORY_ORDER = (
    "population", "births", "deaths", "immigration", "emigration", "natural_change",
    "net_migration", "statistical_residual", *STRUCTURE_FIELDS,
)
HISTORY_FIELDS = {
    field: (MOVEMENT_FIELDS | STRUCTURE_FIELDS)[field] for field in HISTORY_ORDER
}
OBSERVED_FIELDS = {"population", "births", "deaths"}
BREAK_LABELS = {
    "census": "sčítání lidu",
    "territorial": "územní změna",
    "methodology": "metodická změna",
    "administrative": "správní změna",
}
AGES = range(101)


def _key_figures(context, slug, start_year, end_year):
    return Markup(_kpis(context, slug, "demography", [
        ("observed_start_population", f"Obyvatelé {start_year}", "osob", 0),
        ("observed_end_population", f"Obyvatelé {end_year}", "osob", 0),
        ("observed_population_change", f"Změna {start_year}–{end_year}", "osob", 0),
    ]))


def _history_values(context, by_year, years, endpoints):
    """``{metric: values by year}``; a value whose finding is not usable is missing."""
    values = {
        field: [_number(by_year.get(year, {}).get(field)) for year in years]
        for field in HISTORY_FIELDS
    }
    for year, metric in endpoints.items():
        if year in years and not context.highlight_gate("demography", metric)["usable"]:
            values["population"][years.index(year)] = None
    for field in MOVEMENT_FIELDS:
        if field != "population" and (
            context.first_finding("demography", field=field, kind="calculated") is None
        ):
            values[field] = [None] * len(years)
    return {field: known for field, known in values.items() if any(v is not None for v in known)}


def _claim_history(context, slug, values, years):
    for index, year in enumerate(years):
        for field, by_year in values.items():
            label, unit, _digits = HISTORY_FIELDS[field]
            defer_derived(
                context, slug, "Historický vývoj obce", f"{label} ({year})", by_year[index], unit,
                f"upstream:demography:annual.csv:year={year}:field={field}",
                status="observed" if field in OBSERVED_FIELDS else "derived",
            )


def _history(context, slug, annual_rows, endpoints):
    """The chart of annual values and its exact tables, or ``None`` without a year."""
    by_year = {
        int(year): row
        for row in annual_rows
        if str(row.get("municipality_code")) == context.code
        and (year := _number(row.get("year"))) is not None
    }
    if not by_year:
        return None
    years = list(range(min(by_year), max(by_year) + 1))
    values = _history_values(context, by_year, years, endpoints)
    _claim_history(context, slug, values, years)
    indicators = {}
    for field, known in values.items():
        label, unit, digits = HISTORY_FIELDS[field]
        indicators[field] = publication_series.indicator(
            label, {context.code: known}, years, unit, digits,
            zero=field not in {"population", "average_age"},
        )
    dataset = publication_series.dataset(
        years, {context.code: context.town}, indicators,
        "Ověřený autonomní demografický běh; ČSÚ",
    )
    context.page_datasets.setdefault(slug, {})["demografie"] = dataset
    explorer = _explorer_block(
        context, slug, "demografie", dataset, "Obyvatelstvo, pohyb a věková struktura", "Obec",
        source_reference="upstream:demography:annual.csv",
    )
    tables = _dataset_exact_tables(
        dataset,
        [
            ("Historické roční údaje obce – obyvatelé a pohyb", list(MOVEMENT_FIELDS)),
            ("Historické roční údaje obce – věk a dokončené byty", list(STRUCTURE_FIELDS)),
        ],
        "Zobrazit přesné hodnoty",
    )
    return {"explorer": Markup(explorer), "tables": Markup(tables)}


def _breaks(breaks):
    """Years of the breaks of the series by their kind."""
    return [
        f"{BREAK_LABELS.get(str(kind), 'jiný metodický nebo územní zlom')}: "
        + ", ".join(map(str, years))
        for kind, years in sorted(breaks.items())
        if years
    ]


def _opening_ages(rows):
    """``{sex: population by age}``, or ``None`` unless every age occurs exactly once."""
    people = {"male": {}, "female": {}}
    for row in rows:
        by_age = people.get(str(row.get("sex") or ""))
        age, value = _number(row.get("age")), _number(row.get("population"))
        if by_age is None or age is None or not 0 <= age <= 100 or value is None or value < 0:
            return None
        if int(age) in by_age:
            return None
        by_age[int(age)] = value
    return people if all(len(by_age) == len(AGES) for by_age in people.values()) else None


def _opening_structure(context, slug):
    """Pyramid and table of the opening population in five-year groups, or ``None``."""
    people = _opening_ages(context.upstream_rows("demography", "opening_stock.csv") or [])
    if people is None:
        return None
    groups = [
        (
            "100+" if start == 100 else f"{start}–{start + 4}",
            *(
                sum((people[sex].get(age, 0.0) for age in range(start, start + 5)), 0.0)
                for sex in ("male", "female")
            ),
        )
        for start in reversed(AGES[::5])
    ]
    title = "Rekonstruovaná výchozí věková struktura podle pohlaví"
    finding = context.first_finding("demography", kind="reconstructed")
    context.add_claim(
        slug,
        "Věková struktura",
        title,
        kind="figure",
        evidence_ids=[finding.get("id")] if finding else [],
        source_reference="upstream:demography:opening_stock.csv",
    )
    return {
        "pyramid": Markup(chart_components.pyramid(title, groups)),
        "rows": [
            [label, cz_number(male, 0), cz_number(female, 0)] for label, male, female in groups
        ],
    }


def _age_composition(context, slug):
    section = build_age_composition_section(context, slug)
    if age_composition_data(context).get("status") == "available":
        context.page_datasets.setdefault(slug, {})["vekove_slozeni"] = age_public_payload(context)
    return Markup(section)


def demography_page(context: PublicationContext) -> dict:
    """Values for the demography template. Claims are registered in the order of the page."""
    slug = DOMAIN_PAGES["demography"][0]
    highlights = context.highlights.get("demography") or {}
    start_year, end_year = (highlights.get(f"observed_{end}_year") for end in ("start", "end"))
    key_figures = _key_figures(context, slug, start_year, end_year)
    annual_rows = context.historical_rows("demography", "annual.csv")
    endpoints = {end_year: "observed_end_population", start_year: "observed_start_population"}
    return {
        "key_figures": key_figures,
        "has_annual_rows": bool(annual_rows),
        "history": _history(context, slug, annual_rows or [], endpoints),
        "breaks": _breaks(highlights.get("breaks") or {}),
        "peers": Markup(build_population_peers_section(context, slug)),
        "migration": Markup(build_demography_migration_section(context, slug)),
        "age_composition": _age_composition(context, slug),
        "opening": _opening_structure(context, slug),
        "scenarios": Markup(
            build_demography_scenarios(context, slug, highlights.get("scenarios") or {})
        ),
        "missing_scenarios": highlights.get("missing_scenarios_at_horizon") or [],
        "horizon_year": highlights.get("horizon_year"),
    }


def build_demography_page(context: PublicationContext):
    highlights = context.highlights.get("demography") or {}
    return domain_page(
        context,
        "demography",
        "demography.html",
        f"Vývoj obyvatel {highlights.get('observed_start_year')}–"
        f"{highlights.get('observed_end_year')} a podmíněné scénáře. Scénáře nejsou předpověďmi.",
        **demography_page(context),
    )
