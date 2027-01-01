"""The answer at the top of the population page.

How many people live in the municipality, why their number changed and how many there can be
at the horizon.  The text is in ``templates/population_answer.html``.
"""

from __future__ import annotations

from markupsafe import Markup

from municipal_framework import publication_outlook
from municipal_framework.publication_common import (
    _cz_count,
    _evidence_note,
    _number,
    scenario_label,
)
from municipal_framework.publication_key_figures import gated_figure
from municipal_framework.publication_parts import render_body
from municipal_framework.publication_values import defer_derived
from municipal_framework.status_rules import Value

SECTION = "Kolik lidí tu žije a jak se to může změnit?"
CAUSES = {
    "natural_change": "Přirozená měna",
    "net_migration": "Saldo stěhování",
    "statistical_residual": "Statistické reziduum",
}


def main_scenario(scenarios):
    """The first scenario with a known population; they come in the usual order."""
    return next(
        (name for name, info in scenarios.items() if info.get("closing_population") is not None),
        None,
    )


def people(count):
    """A positive number of people after the preposition ``o``."""
    return Markup(_cz_count(round(abs(count)), "člověka", "lidi", "lidí"))


def _sums(context, first, last):
    """Sums of the causes after the year ``first``, or ``None`` when a year is not known."""
    rows = publication_outlook.annual_rows(context)
    sums = {}
    for field in CAUSES:
        if context.first_finding("demography", field=field, kind="calculated") is None:
            return None
        values = [_number(rows.get(year, {}).get(field)) for year in range(first + 1, last + 1)]
        if None in values:
            return None
        sums[field] = sum(values)
    return sums


def _residual_is_census(context, first, last, breaks):
    """Whether every year with a statistical residual is a census year."""
    rows = publication_outlook.annual_rows(context)
    years = {
        year for year in range(first + 1, last + 1)
        if _number(rows[year].get("statistical_residual"))
    }
    other = {int(year) for kind, known in breaks.items() if kind != "census" for year in known}
    return years <= {int(year) for year in breaks.get("census") or ()} and not years & other


def _causes(context, slug, change, first, last, breaks):
    """Births, deaths and moves behind the change; ``None`` unless they add up to it."""
    if change is None or first is None or last is None or first >= last:
        return None
    sums = _sums(context, int(first), int(last))
    if sums is None or abs(sum(sums.values()) - change) >= 0.5:
        return None
    for field, label in CAUSES.items():
        if round(sums[field]):
            defer_derived(
                context, slug, SECTION, f"{label} ({first + 1}–{last})", sums[field], "osob",
                f"upstream:demography:annual.csv:year={first + 1}-{last}:field={field}",
                status=Value.DERIVED,
            )
    return {
        "change": change,
        "natural": round(sums["natural_change"]),
        "migration": round(sums["net_migration"]),
        "residual": round(sums["statistical_residual"]),
        "census": _residual_is_census(context, int(first), int(last), breaks),
    }


def _outlook(context, slug, scenarios):
    """Residents of the main scenario and the range of the others in its last year."""
    known = {
        name: info for name, info in scenarios.items() if info.get("closing_population") is not None
    }
    main_name = main_scenario(scenarios)
    if main_name is None:
        return None
    main = known[main_name]
    others = sorted(
        (info["closing_population"], name) for name, info in known.items()
        if name != main_name and info.get("year") == main.get("year")
    )
    shown = [(main["closing_population"], main_name)]
    if others:
        shown += [others[0], others[-1]] if len(others) > 1 else others
    for value, name in shown:
        defer_derived(
            context, slug, SECTION,
            f"Obyvatelé ve scénáři {scenario_label(name)} ({main['year']})", value, "osob",
            f"composition:manifest.highlights:demography:scenarios:{name}",
            status=Value.CONDITIONAL,
        )
    return {
        "year": main["year"],
        "population": main["closing_population"],
        "scenario": scenario_label(main_name),
        "others": (others[0][0], others[-1][0]) if others else None,
    }


def build_answer(context, slug, highlights, scenarios):
    """Cards with the present, the past change and the outlook; a missing one is stated."""
    first, last = (highlights.get(f"observed_{end}_year") for end in ("start", "end"))
    start, end, change = (
        gated_figure(context, slug, SECTION, "demography", metric, label, "osob")
        for metric, label in (
            ("observed_start_population", f"Obyvatelé {first}"),
            ("observed_end_population", f"Obyvatelé {last}"),
            ("observed_population_change", f"Změna {first}–{last}"),
        )
    )
    return render_body(
        "population_answer.html",
        first=first, last=last, start=start, end=end, change=change,
        causes=_causes(
            context, slug, change["value"], first, last, highlights.get("breaks") or {}
        ),
        outlook=_outlook(context, slug, scenarios),
        people=people,
        source=Markup(_evidence_note([item["evidence_id"] for item in (start, end, change)])),
    )
