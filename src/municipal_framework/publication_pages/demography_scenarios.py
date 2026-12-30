"""Conditional scenarios on the population page.

Their text is in ``templates/demography_scenarios.html``.
"""

from __future__ import annotations

from collections import defaultdict

from markupsafe import Markup

from municipal_framework import publication_series
from municipal_framework.publication_common import (
    DEMOGRAPHIC_SCENARIO_ORDER,
    _explorer_block,
    _format_cell,
    _number,
    _outlook_line_chart,
    _scenario_cards,
    _scenario_glossary_link,
    _status_label,
    _year_from_value,
    demographic_scenario_catalogue,
    scenario_label,
)
from municipal_framework.publication_parts import render_body
from municipal_framework.publication_values import defer_derived

DATASET = "demograficke_scenare"
# Label, unit and decimal places of the annual values.
FIELDS = {
    "closing_population": ("Počet obyvatel k 31. 12.", "osob", 0),
    "births": ("Narození", "osob", 0),
    "deaths": ("Zemřelí", "osob", 0),
    "arrivals": ("Přistěhovalí", "osob", 0),
    "departures": ("Vystěhovalí", "osob", 0),
    "net_migration": ("Saldo stěhování", "osob", 0),
}


def _usable_scenarios(scenarios, horizon):
    """Usable scenarios that end within the horizon, by their name in the usual order."""
    def within(info):
        year = _year_from_value(info.get("year"))
        return horizon is not None and year is not None and year <= horizon

    order = {name: place for place, name in enumerate(DEMOGRAPHIC_SCENARIO_ORDER)}
    return {
        name: info
        for name, info in sorted(
            scenarios.items(), key=lambda item: (order.get(item[0], len(order)), item[0])
        )
        if isinstance(info, dict) and info.get("usable") and within(info)
    }


def _results(context, slug, scenarios):
    """Table rows with the population of every scenario in its last year."""
    rows = []
    for name, info in scenarios.items():
        label, year, population = (
            scenario_label(name, "demography"), info.get("year"), info.get("closing_population")
        )
        rows.append([
            label,
            _format_cell(year, 0),
            _format_cell(population, 1),
            _status_label(info.get("status"), info.get("consumption_status")),
        ])
        if population is None:
            continue
        evidence_ids = [info["evidence_id"]] if info.get("evidence_id") else []
        reference = f"upstream:demography:projection.csv:scenario={name}:year={year}"
        context.add_claim(
            slug,
            "Podmíněné scénáře",
            f"Koncový stav obyvatel scénáře {label} ({year})",
            evidence_ids=evidence_ids,
            value=float(population),
            unit="osob",
            status=info.get("consumption_status"),
            source_reference="" if evidence_ids else reference,
        )
    return rows


def _catalogue(context):
    catalogue = demographic_scenario_catalogue(context)
    entries = catalogue.get("entries")
    if not entries:
        return None
    return {
        "count": len(entries),
        "common": catalogue["common_cs"],
        "cards": Markup(_scenario_cards(entries)),
    }


def _projection(context, scenarios, horizon):
    """``{scenario: {year: {field: value}}}`` up to the horizon, in the order of scenarios."""
    projection = defaultdict(dict)
    for row in context.upstream_rows("demography", "projection.csv") or []:
        year = _number(str(row.get("reference_date") or "")[:4])
        if (
            str(row.get("municipality_code")) == context.code
            and year is not None
            and int(year) <= horizon
        ):
            projection[str(row.get("scenario") or "")][int(year)] = {
                field: _number(row.get(field)) for field in FIELDS
            }
    return {name: projection[name] for name in scenarios if name in projection}


def _annual_rows(context, slug, projection, years):
    """Exact annual values; every number is registered as a conditional claim."""
    rows = []
    for name, by_year in projection.items():
        label = scenario_label(name, "demography")
        for year in years:
            values = by_year.get(year) or dict.fromkeys(FIELDS)
            rows.append([
                label, year,
                *(_format_cell(values[field], FIELDS[field][2]) for field in FIELDS),
            ])
            for field, (field_label, unit, _digits) in FIELDS.items():
                defer_derived(
                    context, slug, "Roční průběh demografických scénářů",
                    f"{field_label} – {label} ({year})", values[field], unit,
                    f"upstream:demography:projection.csv:scenario={name}:year={year}:field={field}",
                    status="conditional",
                )
    return rows


def _annual(context, slug, scenarios, horizon):
    """The chart of annual values and its exact table; both are empty without a projection."""
    projection = _projection(context, scenarios, horizon)
    if not projection:
        return {"explorer": "", "rows": []}
    years = sorted({year for by_year in projection.values() for year in by_year})
    shown_horizon = context.effective_horizon
    dataset = publication_series.dataset(
        years,
        {name: scenario_label(name, "demography") for name in projection},
        {
            field: publication_series.indicator(
                label,
                {
                    name: [(by_year.get(year) or {}).get(field) for year in years]
                    for name, by_year in projection.items()
                },
                years, unit, digits,
                zero=field != "closing_population",
            )
            for field, (label, unit, digits) in FIELDS.items()
        },
        "Podmíněné kohortní scénáře z ověřeného demografického běhu; "
        f"zobrazeno do efektivního horizontu {shown_horizon}",
    )
    context.page_datasets.setdefault(slug, {})[DATASET] = dataset
    rows = _annual_rows(context, slug, projection, years)
    explorer = _explorer_block(
        context,
        slug,
        DATASET,
        dataset,
        f"Vývoj podle podmíněných scénářů do horizontu {shown_horizon}",
        "Scénář",
        entity_forms=("scénář", "scénáře", "scénářů"),
        evidence_ids=[
            scenarios[name]["evidence_id"]
            for name in projection
            if scenarios[name].get("evidence_id")
        ],
        source_reference="upstream:demography:projection.csv",
        note=(
            "Zobrazeny jsou pouze ověřené scénáře a roky do efektivního horizontu "
            f"{shown_horizon}; hodnoty za horizontem nejsou publikovány."
        ),
    )
    return {"explorer": Markup(explorer), "rows": rows}


def _migration_charts(context, slug, scenarios):
    """Annual arrivals and departures of the scenarios that differ in migration."""
    shown = [name for name in ("recent", "zero", "stress") if name in scenarios]
    shown = shown or list(scenarios)[:3]
    return Markup("".join(
        _outlook_line_chart(
            context, shown, "demography", field, f"{label} ročně podle scénářů",
            unit="osob/rok", digits=0, page=slug,
        )
        for field, label in (("arrivals", "Přistěhovalí"), ("departures", "Vystěhovalí"))
    ))


def build_demography_scenarios(context, slug, scenarios):
    """Sections with the scenarios of the ``scenarios`` highlight."""
    horizon = _year_from_value(context.effective_horizon)
    usable = _usable_scenarios(scenarios, horizon)
    page = {"results": _results(context, slug, usable)}
    if usable:
        page |= {
            "horizon": context.effective_horizon,
            "glossary": Markup(_scenario_glossary_link("scenare-demografie")),
            "catalogue": _catalogue(context),
            "annual": _annual(context, slug, usable, horizon),
        }
    charts = _migration_charts(context, slug, usable) if usable else ""
    return render_body("demography_scenarios.html", migration_charts=charts, **page)
