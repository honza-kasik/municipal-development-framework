"""Migration in the outlook of the overview: history, similar municipalities, scenarios."""

from __future__ import annotations

from markupsafe import Markup

from municipal_framework import chart_components
from municipal_framework import publication_outlook as outlook
from municipal_framework.peer_migration import RATES, peer_migration_comparison
from municipal_framework.publication_common import scenario_label
from municipal_framework.publication_pages.demography_migration import has_domestic_migration
from municipal_framework.publication_pages.outlook_population import (
    PREFERRED_SCENARIOS,
    shown_scenarios,
)
from municipal_framework.publication_parts import render_body
from municipal_framework.publication_render import cz_number, cz_period
from municipal_framework.publication_values import band_limits, defer_derived

HISTORY_TITLE = "Stěhování: skutečný vývoj"
HISTORY_FIELDS = {
    "immigration": "Přistěhovalí (přišli do obce)",
    "emigration": "Vystěhovalí (odešli z obce)",
}
RATE_LABELS = dict(zip(RATES, ("Přistěhovalí", "Vystěhovalí", "Saldo stěhování"), strict=True))
SCENARIO_FIELDS = {
    "arrivals": "Přistěhovalí ročně",
    "departures": "Vystěhovalí ročně",
    "net_migration": "Saldo stěhování ročně",
}


def migration_history_chart(context):
    """Observed annual arrivals and departures with their exact table."""
    rows, _first, _last = outlook.observed_rows(context)
    series = {}
    for field in HISTORY_FIELDS:
        findings = context.findings_for("demography", field=field, usable=True)
        if any(finding.get("kind") in {"calculated", "observed"} for finding in findings):
            series[field] = outlook.observed_values(rows, field)
    series = {field: values for field, values in series.items() if values}
    years = sorted({year for values in series.values() for year in values})
    if len(years) < 2:
        return ""
    for field, values in series.items():
        for year, value in values.items():
            context.add_claim(
                "index", HISTORY_TITLE, f"{HISTORY_FIELDS[field]} ({year})", value=value,
                unit="osob/rok", status="observed", kind="derived_scenario_linkage",
                source_reference=f"upstream:demography:annual.csv:year={year}:field={field}",
                numeric_check=False,
            )
    lines = [(HISTORY_FIELDS[field], values) for field, values in series.items()]
    return outlook.chart_with_values(
        chart_components.line_chart(f"{HISTORY_TITLE} (osob/rok)", lines, zero=True),
        outlook.annual_table(
            "Přistěhovalí a vystěhovalí – skutečný vývoj (osob/rok)", lines, years
        ),
    )


def _compared(town, usual):
    """1 when the municipality is above the usual rate, -1 below and 0 about the same."""
    return 0 if abs(town - usual) <= 0.05 else 1 if town > usual else -1


def _claim_peers(context, section, data, differences, band):
    def claim(label, value, unit, reference, status="derived_observed"):
        defer_derived(context, "index", section, label, value, unit, reference, status=status)

    source, totals = data["source_reference"], data["focus_totals"]
    for label, name in (
        ("Čistá změna stěhováním za sledované roky", "net_migration_total"),
        ("Přirozená změna za sledované roky", "natural_change_total"),
    ):
        if totals[name] is not None:
            claim(label, round(totals[name], 3), "osob", f"{source}:focus_{name}", "observed")
    for rate, label in RATE_LABELS.items():
        for key, value in (
            ("focus", data["focus_rates"][rate]),
            ("peer_median", data["peer_median_rates"][rate]),
            ("difference", differences[rate]),
        ):
            claim(
                f"{label} – {key} (na 1 000 obyvatel ročně)", round(value, 4),
                "osob na 1 000 obyvatel a rok", f"{source}:{rate}:{key}",
            )
    for label, key in (
        ("Počet zařazených srovnávaných obcí", "included_municipalities"),
        ("Počet obcí v pevné skupině", "fixed_cohort_municipalities"),
        ("Počet vyřazených obcí", "excluded_municipalities"),
    ):
        claim(label, data[key], "obcí", f"{source}:cohort_counts")
    for label, limit in zip(("Dolní", "Horní"), band or (), strict=False):
        claim(
            f"{label} hranice pásma srovnávaných obcí", int(limit), "osob",
            "upstream:housing:peer_selection:population_band",
        )


def build_peer_migration(context, data):
    """The municipality next to the median of the similar ones."""
    if not data or not data.get("available"):
        return render_body("outlook_peer_migration.html", available=False)
    adaptive = data["cohort_rule"] == "adaptive_population_band"
    section = (
        "Srovnání stěhování s podobně velkými obcemi"
        if adaptive
        else "Srovnání stěhování mezi obcemi"
    )
    rates, medians = data["focus_rates"], data["peer_median_rates"]
    differences = {rate: rates[rate] - medians[rate] for rate in RATES}
    band = band_limits(data)
    _claim_peers(context, section, data, differences, band)
    first, last = data["period_start"], data["period_end"]
    return render_body(
        "outlook_peer_migration.html",
        available=True,
        town=context.town,
        section=section,
        adaptive=adaptive,
        explicit=data["cohort"] == "explicit",
        first=first,
        last=last,
        period=cz_period(first, last),
        arrivals=_compared(rates["immigration_per_1000"], medians["immigration_per_1000"]),
        departures=_compared(rates["emigration_per_1000"], medians["emigration_per_1000"]),
        net=data["focus_totals"]["net_migration_total"],
        natural=data["focus_totals"]["natural_change_total"],
        rates=rates,
        medians=medians,
        rows=[
            [
                label,
                *(cz_number(value[rate], 1, rate == RATES[-1]) for value in (rates, medians)),
                cz_number(differences[rate], 1, signed=True),
            ]
            for rate, label in RATE_LABELS.items()
        ],
        band=band,
        cohort=data["fixed_cohort_municipalities"],
        included=data["included_municipalities"],
        excluded=data["excluded_municipalities"],
    )


def _annual_level(points):
    """Usual annual number of a scenario: its constant, or the mean when it changes."""
    if not points:
        return {"value": None, "constant": False}
    values = [row["value"] for row in points.values()]
    constant = max(values) - min(values) <= 1e-6
    return {
        "value": values[0] if constant else sum(values) / len(values),
        "constant": constant,
        "reference": next(iter(points.values()))["source_reference"],
    }


def _scenario_levels(context, scenarios):
    """``{scenario: {metric: level}}`` of the scenarios with at least one known number."""
    points = {
        metric: outlook.scenario_points(context, "demography", metric, scenarios)
        for metric in SCENARIO_FIELDS
    }
    return {
        name: {metric: _annual_level(rows.get(name)) for metric, rows in points.items()}
        for name in scenarios
        if any(name in rows for rows in points.values())
    }


def _shown_number(value, signed):
    whole = value is None or abs(value - round(value)) < 1e-6
    return cz_number(value, 0 if whole else 1, signed)


def _worst(values):
    """The other scenario with the lowest balance, when it is below the reference one."""
    others = {
        name: item["net_migration"]
        for name, item in values.items()
        if name != "recent" and item["net_migration"] is not None
    }
    reference = (values.get("recent") or {}).get("net_migration")
    if not others or reference is None:
        return None
    worst = min(others, key=others.get)
    return worst if others[worst] < reference else None


def _scenario_migration(context, scenarios):
    """Annual arrivals and departures that the scenarios assume."""
    levels = _scenario_levels(context, scenarios)
    if not levels:
        return None
    values = {
        name: {metric: level["value"] for metric, level in metrics.items()}
        for name, metrics in levels.items()
    }
    for name, metrics in levels.items():
        for metric, level in metrics.items():
            if level["value"] is not None:
                defer_derived(
                    context, "index", "Stěhování podle scénářů",
                    f"{SCENARIO_FIELDS[metric]} – {scenario_label(name)}",
                    round(level["value"], 4), "osob/rok", level["reference"],
                    status="conditional",
                )

    def complete(name):
        item = values.get(name)
        if not item or None in item.values():
            return None
        return {"label": scenario_label(name), **item}

    return {
        "reference": complete("recent"),
        "worst": complete(_worst(values)),
        "constant": all(
            level["constant"] for metrics in levels.values() for level in metrics.values()
        ),
        "rows": [
            [
                scenario_label(name),
                *(_shown_number(value, metric == "net_migration")
                  for metric, value in item.items()),
            ]
            for name, item in values.items()
        ],
    }


def build_outlook_migration(context):
    history = migration_history_chart(context)
    peers = ""
    if "housing" in context.domains:
        data = getattr(context, "peer_migration", None) or peer_migration_comparison(context)
        peers = build_peer_migration(context, data)
    scenarios = None
    population = outlook.endpoints(context, "demography", "closing_population")
    if population:
        with_arrivals = {
            row["scenario"]
            for row in outlook.scenario_rows(context, "demography", "arrivals")
        }
        names = [name for name in PREFERRED_SCENARIOS if name in with_arrivals]
        scenarios = _scenario_migration(context, names or shown_scenarios(context, population))
    if not (history or peers or scenarios):
        return ""
    return render_body(
        "outlook_migration.html",
        history=Markup(history),
        peers=Markup(peers),
        scenarios=scenarios,
        by_municipality=has_domestic_migration(context),
    )
