"""What changes the number of dwellings to build: residents, household size and lost dwellings.

Each influence changes alone, from the main result.  The results cannot be added: dwellings
that a falling population leaves empty replace the lost ones first.  The text is in
``templates/housing_construction.html``.
"""

from __future__ import annotations

from markupsafe import Markup

from municipal_framework import chart_components
from municipal_framework.publication_common import (
    _housing_stock_loss_rate,
    _number,
    scenario_label,
)
from municipal_framework.publication_outlook import endpoints
from municipal_framework.publication_pages.housing_profile import housing_profile_data
from municipal_framework.publication_render import cz_about, cz_about_range, cz_percent
from municipal_framework.publication_values import defer_derived
from municipal_framework.status_rules import Value

GROSS = "cumulative_gross_new_construction"
REPLACEMENT = "replacement_maintenance"
REPLACEMENT_WITH_REUSE = "replacement_and_partial_activation"


def _span(cells):
    """The lowest and the highest need among the cells, or ``None`` without two values."""
    known = [cell for cell in cells if cell.get("gross") is not None]
    if len(known) < 2:
        return None
    low, high = (pick(known, key=lambda cell: cell["gross"]) for pick in (min, max))
    return [(cell["gross"], [cell["ids"]["gross"]]) for cell in (low, high)]


def _household_cells(data):
    """Results of the main population scenario for every household size."""
    cells, main = data["cells"], data["main"]
    return [cells[main, name] for name in data["profiles"] if (main, name) in cells]


def _influences(data, rows):
    """``(label, (low, high))`` of every influence that has a range, each changed alone."""
    cells = data["cells"]
    population = [
        cells[name, data["published"]]
        for name in data["scenarios"] if (name, data["published"]) in cells
    ]
    found = [
        ("Jiný vývoj počtu obyvatel", _span(population)),
        ("Jiná velikost domácností", _span(_household_cells(data))),
        (
            f"Zánik bytů od {cz_percent(rows[0]['loss'])} do {cz_percent(rows[-1]['loss'])} ročně",
            [(row["dwellings"], row["evidence_ids"]) for row in (rows[0], rows[-1])],
        ),
    ]
    return [(label, ends) for label, ends in found if ends]


def _together(context, data, highest):
    """An example of two influences at once: the population with most need and lost dwellings."""
    loss = _housing_stock_loss_rate(context, REPLACEMENT)
    values = endpoints(context, "housing-demand", GROSS)
    found = [
        (row["value"], name, row["source_reference"])
        for name in data["scenarios"]
        if (row := values.get(f"{name}|{data['published']}|{REPLACEMENT}"))
        and row.get("value") is not None
    ]
    if not found or not loss:
        return None
    value, name, source = max(found, key=lambda item: item[0])
    if name == data["main"] or value <= highest:
        return None
    return {
        "dwellings": value, "loss": loss, "source": source,
        "scenario": scenario_label(name, "demography"),
    }


def other_needs(context, rows):
    """Needs above the range ``rows`` of the main scenario, for a page that shows only the range.

    ``population`` is the example of another population with lost dwellings and ``households``
    the highest need with another household size; each is ``None`` when it is not higher.
    """
    data = housing_profile_data(context)
    most = max(row["dwellings"] for row in rows)
    span = _span(_household_cells(data))
    value, evidence_ids = span[1] if span else (None, [])
    return {
        "population": _together(context, data, most),
        "households": {"dwellings": value, "evidence_ids": evidence_ids}
        if value is not None and value > most else None,
    }


def _reused_share(context, stock):
    """Share of the dwellings empty at the census that a stock scenario uses, or ``None``."""
    parameters = context.upstream_object("housing-demand", "parameters.json") or {}
    scenario = (parameters.get("stock_scenarios") or {}).get(stock) or {}
    return _number((scenario.get("effective_options") or {}).get("census_vacancy_activation_share"))


def _empty_dwellings(context, page, section, data):
    """The need with and without today's empty dwellings at the same loss.

    ``None`` unless the main numbers leave them unused and both results are known.
    """
    share, loss = _reused_share(context, REPLACEMENT_WITH_REUSE), None
    if _reused_share(context, data["stock"]) == 0 and share:
        loss = _housing_stock_loss_rate(context, REPLACEMENT)
    if not loss or loss != _housing_stock_loss_rate(context, REPLACEMENT_WITH_REUSE):
        return None
    values = endpoints(context, "housing-demand", GROSS)
    rows = [
        values.get(f"{data['main']}|{data['published']}|{stock}") or {}
        for stock in (REPLACEMENT, REPLACEMENT_WITH_REUSE)
    ]
    unused, used = (row.get("value") for row in rows)
    if unused is None or used is None or cz_about(unused) == cz_about(used):
        return None
    for label, row in zip(("bez využití", "s využitím"), rows, strict=True):
        defer_derived(
            context, page, section, f"Nové byty {label} dnes prázdných bytů", row["value"],
            "bytů", row["source_reference"], status=Value.CONDITIONAL,
        )
    return {"share": share, "loss": loss, "unused": unused, "used": used}


def _chart(influences):
    ends = [value for _label, pair in influences for value, _ids in pair]
    domain = chart_components.bar_domain(ends)
    texts = [cz_about_range(low[0], high[0]) for _label, (low, high) in influences]
    return Markup(chart_components.bar_chart(
        "Kolik bytů by bylo potřeba postavit, když se změní jen jedna věc",
        [
            chart_components.bar_row(
                label, chart_components.bar_line([(low[0], high[0], "range")], text, domain)
            )
            for (label, (low, high)), text in zip(influences, texts, strict=True)
        ],
        value_chars=max(map(len, texts)) + 1,
    ))


def construction_influences(context, page, section, rows):
    """Chart and example for the template; ``None`` when only the loss of dwellings is known."""
    data = housing_profile_data(context)
    influences = _influences(data, rows)
    if len(influences) < 2 or (data["main"], data["published"]) not in data["cells"]:
        return None
    for label, ends in influences:
        for name, (value, evidence_ids) in zip(("nejméně", "nejvíce"), ends, strict=True):
            defer_derived(
                context, page, section, f"{label} – {name}", value, "bytů",
                f"upstream:housing-demand:horizon_summary.csv:{GROSS}",
                status=Value.CONDITIONAL, evidence_ids=evidence_ids,
            )
    highest = max(value for _label, ends in influences for value, _ids in ends)
    together = _together(context, data, highest)
    if together:
        defer_derived(
            context, page, section, "Nové byty při dvou změnách najednou",
            together["dwellings"], "bytů", together["source"], status=Value.CONDITIONAL,
        )
    return {
        "chart": _chart(influences),
        "scenario": scenario_label(data["main"], "demography"),
        "together": together,
        "empty": _empty_dwellings(context, page, section, data),
    }
