"""Population in the outlook of the overview: its course and the reasons of its change."""

from __future__ import annotations

from markupsafe import Markup

from municipal_framework import chart_components
from municipal_framework import publication_outlook as outlook
from municipal_framework.page_templates import part
from municipal_framework.publication_common import (
    _reference_scenario_name,
    _year_from_value,
    projection_opening_population,
    scenario_label,
    table_html,
)
from municipal_framework.publication_parts import render_body
from municipal_framework.publication_render import about, cz_number, cz_period
from municipal_framework.publication_values import defer_derived, finding_or_reference
from municipal_framework.status_rules import Value

CHART_TITLE = "Počet obyvatel: skutečný vývoj a podmíněné scénáře"
CHANGE_SECTION = "Proč se počet obyvatel mění"
PREFERRED_SCENARIOS = ("recent", "zero", "stress")
FLOWS = ("births", "deaths", "net_migration")


def shown_scenarios(context, population):
    """Up to three scenarios of the overview, always with the reference one."""
    selected = [name for name in PREFERRED_SCENARIOS if name in population]
    selected = selected or list(population)[:3]
    reference = _reference_scenario_name(context)
    if reference in population and reference not in selected:
        selected = [reference, *selected][:3]
    return selected


def _history(context, horizon):
    """Observed population up to the horizon; both ends must be usable on their own."""
    rows, first, last = outlook.observed_rows(context)
    history = outlook.drop_unusable_ends(
        context, outlook.observed_values(rows, "population"), first, last
    )
    return {year: value for year, value in history.items() if year <= horizon}


def _claim_history(context, history):
    for year, value in history.items():
        finding = context.first_finding(
            "demography", field="population", kind="observed", year=year
        )
        evidence_ids = context.usable_evidence_ids([finding.get("id")]) if finding else []
        reference = f"upstream:demography:annual.csv:year={year}:field=population"
        context.add_claim(
            "index", CHART_TITLE, f"Skutečný počet obyvatel ({year})", value=value, unit="osob",
            status=Value.OBSERVED, **finding_or_reference(context, evidence_ids, value, reference),
        )


def _tables(history, lines, years):
    """Exact values: the observed history and the scenarios stay in separate tables."""
    return part(
        "population_tables",
        Markup(table_html(
            "Počet obyvatel k 31. 12. – skutečný vývoj (osoby)",
            [("Rok", "num"), ("Počet obyvatel", "num")],
            [[year, cz_number(value)] for year, value in history.items()],
        )) if history else None,
        Markup(outlook.annual_table(
            "Počet obyvatel k 31. 12. – podmíněné scénáře (osoby)", lines, years
        )),
        source="population_tables.html",
    )


def population_chart(context, scenarios):
    """Observed history first, then every scenario as its own line."""
    horizon = _year_from_value(context.effective_horizon)
    points = outlook.scenario_points(context, "demography", "closing_population", scenarios)
    history = _history(context, horizon)
    years = sorted({year for rows in points.values() for year in rows})
    if not years or len({*history, *years}) < 2:
        return ""
    lines = outlook.claim_points(context, "index", CHART_TITLE, points, {})
    _claim_history(context, history)
    until = f" do roku {max(history)}" if history else ""
    chart = chart_components.line_chart(
        f"{CHART_TITLE} (osoby)",
        ([("Skutečný vývoj (pozorováno)", history)] if history else []) + lines,
        split=years[0] if history else None,
        description=f"Skutečný vývoj počtu obyvatel{until}; "
        f"podmíněné scénáře od roku {years[0]} do roku {horizon}.",
    )
    return outlook.chart_with_values(chart, _tables(history, lines, years))


def _part(value):
    """Displayed size of a change and its direction; under half a person there is none."""
    direction = 0 if abs(value) <= 0.5 else 1 if value > 0 else -1
    return {"value": value, "people": about(value, tens_from=200), "direction": direction}


def _balance(context, scenario, closing):
    """Parts of the change over the scenario years; an incomplete part is left out."""
    first, last = min(closing), max(closing)
    opening = projection_opening_population(context, first - 1, scenario)
    if opening is None or closing[last]["value"] is None:
        return {"total": None}
    total = closing[last]["value"] - opening
    sums = {}
    for metric in FLOWS:
        points = outlook.scenario_points(context, "demography", metric, [scenario])
        values = points.get(scenario, {})
        years = range(first, last + 1)
        if all(year in closing and year in values for year in years):
            sums[metric] = sum(values[year]["value"] for year in years)
    balance = {"total": _part(total), "natural": None, "migration": None, "residual": None}
    if len(sums) == len(FLOWS):
        natural, migration = sums["births"] - sums["deaths"], sums["net_migration"]
        residual = total - natural - migration
        balance |= {"natural": _part(natural), "migration": _part(migration)}
        if abs(residual) > 1.0:
            balance["residual"] = about(residual, tens_from=200)
    return balance


def _claim_balance(context, balance, source):
    def claim(label, value, name):
        defer_derived(
            context, "index", CHANGE_SECTION, label, value, "osob", f"{source}:{name}",
            status=Value.CONDITIONAL,
        )

    total, natural, migration = (balance[key] for key in ("total", "natural", "migration"))
    names = {1: "Celkový nárůst", -1: "Celkový úbytek", 0: "Celková změna"}
    shown = total["people"] if total["direction"] else 0
    claim(f"{names[total['direction']]} podle referenčního scénáře", shown, "total_change")
    if not natural:
        return
    if natural["direction"]:
        births = natural["direction"] > 0
        label = "Převaha narození nad úmrtími" if births else "Převaha úmrtí nad narozeními"
        claim(label, natural["people"], "births_minus_deaths")
    if migration["direction"]:
        claim("Rozdíl mezi příchody a odchody", migration["people"], "net_migration")
    claim("Další složka bilance (reziduum)", balance["residual"], "residual")


def build_population_change(context, scenario):
    """Text on births, deaths and migration behind the change of the reference scenario."""
    horizon = _year_from_value(context.effective_horizon)
    closing = {
        row["year"]: row
        for row in outlook.scenario_rows(context, "demography", "closing_population")
        if row["scenario"] == scenario and horizon is not None and row["year"] <= horizon
    }
    if not scenario or not closing:
        return ""
    first, last = min(closing), max(closing)
    balance = _balance(context, scenario, closing)
    if balance["total"]:
        _claim_balance(
            context, balance,
            f"upstream:demography:projection.csv:scenario={scenario}:years={first}-{last}",
        )
    return render_body(
        "outlook_population_change.html",
        scenario=scenario_label(scenario),
        period=cz_period(first, last),
        horizon=horizon,
        missing_years=[year for year in range(first, horizon + 1) if year not in closing],
        **balance,
    )


def build_outlook_population(context):
    population = outlook.endpoints(context, "demography", "closing_population")
    if not population:
        return ""
    scenarios = shown_scenarios(context, population)
    chart = population_chart(context, scenarios) or outlook.endpoint_chart(
        context, "Počet obyvatel ve vybraných scénářích",
        [(scenario_label(name), population[name]) for name in scenarios], 0,
    )
    return render_body(
        "outlook_population.html",
        chart=Markup(chart),
        change=Markup(build_population_change(context, _reference_scenario_name(context))),
        first_scenario_year=min(
            row["year"]
            for row in outlook.scenario_rows(context, "demography", "closing_population")
        ),
    )
