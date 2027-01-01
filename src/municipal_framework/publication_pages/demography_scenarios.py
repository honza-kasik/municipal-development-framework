"""Conditional scenarios on the population page.

Their text is in ``templates/demography_scenarios.html``.
"""

from __future__ import annotations

from collections import defaultdict

from markupsafe import Markup

from municipal_framework import publication_outlook, publication_series
from municipal_framework.publication_common import (
    DEMOGRAPHIC_SCENARIO_ORDER,
    _explorer_block,
    _number,
    _year_from_value,
    demographic_scenario_catalogue,
    scenario_label,
)
from municipal_framework.publication_pages.population_answer import main_scenario
from municipal_framework.publication_parts import render_body
from municipal_framework.publication_render import cz_about, cz_number
from municipal_framework.publication_values import defer_derived
from municipal_framework.status_rules import Value

DATASET = "demograficke_scenare"
PROJECTION_FILE = "upstream:demography:projection.csv"
# Label, unit and decimal places of the annual values.
FIELDS = {
    "closing_population": ("Počet obyvatel k 31. 12.", "osob", 0),
    "births": ("Narození", "osob", 0),
    "deaths": ("Zemřelí", "osob", 0),
    "arrivals": ("Přistěhovalí", "osob", 0),
    "departures": ("Vystěhovalí", "osob", 0),
    "net_migration": ("Saldo stěhování", "osob", 0),
}

MIGRATION_FIELDS = ("arrivals", "departures", "net_migration")

# Population limit, name of the group and errors of projected births in per cent: of three
# years in total, of single years, and of three years after the turn in 2022. How they were
# measured is in docs/autonomous-demography.md#accuracy-of-projected-births.
BIRTH_ERRORS = (
    (500, "do 500 obyvatel", 32, 51, 38),
    (2_000, "od 500 do 2 tisíc obyvatel", 18, 28, 27),
    (5_000, "od 2 do 5 tisíc obyvatel", 13, 18, 25),
    (20_000, "od 5 do 20 tisíc obyvatel", 10, 12, 25),
    (float("inf"), "nad 20 tisíc obyvatel", 8, 9, 25),
)


def birth_errors(population):
    """Errors measured on municipalities of a similar size, or ``None`` without a population."""
    if population is None:
        return None
    _limit, group, total, single, turn = next(
        row for row in BIRTH_ERRORS if population < row[0]
    )
    return {"group": group, "total": total, "single": single, "turn": turn}


def usable_scenarios(context, scenarios):
    """Usable scenarios that end within the horizon, by their name in the usual order."""
    horizon = _year_from_value(context.effective_horizon)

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


def _claim_results(context, slug, section, scenarios):
    """Register the population of every scenario in its last year."""
    for name, info in scenarios.items():
        if info.get("closing_population") is None:
            continue
        evidence_ids = [info["evidence_id"]] if info.get("evidence_id") else []
        year = info.get("year")
        context.add_claim(
            slug,
            section,
            f"Koncový stav obyvatel scénáře {scenario_label(name)} ({year})",
            evidence_ids=evidence_ids,
            value=float(info["closing_population"]),
            unit="osob",
            status=info.get("consumption_status"),
            source_reference=(
                "" if evidence_ids else f"{PROJECTION_FILE}:scenario={name}:year={year}"
            ),
        )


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


def _annual(context, slug, section, scenarios, projection):
    """The chart of annual values and its exact table; both are empty without a projection."""
    names = {name: scenario_label(name, "demography") for name in projection}
    shown_horizon = context.effective_horizon
    dataset = publication_series.scenario_dataset(
        names, projection, FIELDS, zero=FIELDS.keys() - {"closing_population"},
        source=(
            "Podmíněné kohortní scénáře z ověřeného demografického běhu; "
            f"zobrazeno do efektivního horizontu {shown_horizon}"
        ),
    )
    if dataset is None:
        return {"explorer": "", "rows": []}
    context.page_datasets.setdefault(slug, {})[DATASET] = dataset
    rows = publication_series.scenario_rows(
        context, slug, section, names, projection, FIELDS,
        dataset["years"], file=PROJECTION_FILE,
    )
    explorer = _explorer_block(
        context,
        slug,
        DATASET,
        dataset,
        "Počet obyvatel podle scénářů",
        "Scénář",
        scope=False,
        evidence_ids=[
            scenarios[name]["evidence_id"]
            for name in projection
            if scenarios[name].get("evidence_id")
        ],
        source_reference=PROJECTION_FILE,
        note=(
            "Zobrazeny jsou pouze ověřené scénáře a roky do efektivního horizontu "
            f"{shown_horizon}; hodnoty za horizontem nejsou publikovány."
        ),
    )
    return {"explorer": Markup(explorer), "rows": rows}


def _levels(context, slug, section, projection):
    """Annual arrivals, departures and balance that every scenario assumes."""
    levels = {}
    for name, years in projection.items():
        levels[name] = {}
        for field in MIGRATION_FIELDS:
            level = publication_outlook.annual_level([row[field] for row in years.values()])
            levels[name][field] = level
            defer_derived(
                context, slug, section, f"{FIELDS[field][0]} ročně – {scenario_label(name)}",
                level["value"], "osob/rok", f"{PROJECTION_FILE}:scenario={name}:field={field}",
                status=Value.CONDITIONAL,
            )
    return levels


def _migration_years(levels):
    """Whether the known annual numbers are the ``same`` every year or ``vary``."""
    known = [
        level["constant"] for fields in levels.values() for level in fields.values()
        if level["value"] is not None
    ]
    return ("same" if all(known) else "vary") if known else None


def _migration_decides(scenarios, levels):
    """Whether scenarios with the migration of the main one differ much less than all."""
    known = {
        name: info["closing_population"] for name, info in scenarios.items()
        if info.get("closing_population") is not None and name in levels
    }
    main = main_scenario(scenarios)
    balance = (levels.get(main) or {}).get("net_migration", {}).get("value")
    if main not in known or balance is None:
        return False
    alike = [
        value for name, value in known.items()
        if (other := levels[name]["net_migration"]["value"]) is not None
        and abs(other - balance) < 0.5
    ]

    def spread(values):
        return max(values) - min(values)

    return 1 < len(alike) < len(known) and spread(alike) < spread(known.values()) / 2


def _outcomes(scenarios, levels):
    """Migration and the last population of every scenario, from the most residents."""
    years = {info.get("year") for info in scenarios.values()}
    shared = next(iter(years)) if len(years) == 1 else None

    def residents(info):
        value = info.get("closing_population")
        if value is None:
            return "—"
        return cz_about(value) if shared else f"{cz_about(value)} ({info.get('year')})"

    def people(name, field):
        value = (levels.get(name) or {}).get(field, {}).get("value")
        return "—" if value is None else cz_number(value, 0, signed=field == "net_migration")

    ranked = sorted(
        scenarios.items(), key=lambda item: -(item[1].get("closing_population") or 0)
    )
    return {
        "caption": "S jakým stěhováním scénáře počítají a co z toho vychází",
        "last_column": f"Lidí v roce {shared}" if shared else "Lidí na konci scénáře",
        "rows": [
            [
                scenario_label(name),
                *(people(name, field) for field in MIGRATION_FIELDS),
                residents(info),
            ]
            for name, info in ranked
        ],
    }


def build_demography_scenarios(context, slug, scenarios, *, missing=(), horizon_year=None):
    """Section with the usable scenarios and what they assume about migration."""
    horizon = _year_from_value(context.effective_horizon)
    title = f"Kolik lidí tu může žít v roce {horizon}?" if horizon else (
        "Kolik lidí tu může žít v budoucnu?"
    )
    page = {"title": title, "missing_scenarios": missing, "horizon_year": horizon_year}
    if not scenarios:
        return render_body("demography_scenarios.html", outcomes=None, **page)
    projection = _projection(context, scenarios, horizon)
    annual = _annual(context, slug, title, scenarios, projection)
    levels = _levels(context, slug, title, projection)
    _claim_results(context, slug, title, scenarios)
    return render_body(
        "demography_scenarios.html",
        horizon=horizon,
        annual=annual,
        outcomes=_outcomes(scenarios, levels),
        migration_years=_migration_years(levels),
        migration_decides=_migration_decides(scenarios, levels),
        has_catalogue=bool(demographic_scenario_catalogue(context).get("entries")),
        birth_errors=birth_errors(
            _number(context.highlight_gate("demography", "observed_end_population")["value"])
        ),
        **page,
    )
