"""How many new dwellings are needed, as a range by the share of dwellings lost every year.

No source gives a reliable yearly loss of dwellings, so one number would hide the assumption.
The same range is on the page of the housing need and in the outlook of the overview.
"""

from __future__ import annotations

from markupsafe import Markup

from municipal_framework import chart_components
from municipal_framework.publication_common import _housing_stock_loss_rate, _year_from_value
from municipal_framework.publication_outlook import endpoints
from municipal_framework.publication_pages.housing_influences import construction_influences
from municipal_framework.publication_pages.housing_profile import housing_profile_data
from municipal_framework.publication_pages.housing_sensitivity import housing_sensitivity_data
from municipal_framework.publication_parts import render_body
from municipal_framework.publication_render import cz_about, cz_percent, cz_period
from municipal_framework.publication_values import defer_derived
from municipal_framework.status_rules import Value

ANCHOR = "potreba-vystavby"
SECTION = "Kolik bytů by bylo potřeba postavit?"
LOSS = "annual_stock_loss_rate"
GROSS = "cumulative_gross_new_construction"
REPLACEMENT = "replacement_maintenance"


def _from_sensitivities(context):
    """Scenario and ``{loss: (dwellings, evidence IDs, reference)}`` at the last year of the run."""
    data = housing_sensitivity_data(context)
    losses = [row for row in data["rows"] if row["parameter"] == LOSS and "gross" in row]
    if not losses or "gross" not in data["baseline"] or losses[0]["base"] is None:
        return None, {}
    base, base_id = data["baseline"]["gross"]
    source = f"upstream:housing-demand:sensitivity.csv:{LOSS}="
    found = {losses[0]["base"]: (base, [base_id], f"{source}{losses[0]['base']}")}
    for row in losses:
        if row["value"] is not None:
            value, evidence_ids = base + row["gross"], [base_id, row["ids"]["gross"]]
            found.setdefault(row["value"], (value, evidence_ids, f"{source}{row['value']}"))
    return losses[0]["scenario"], found


def _from_scenarios(context):
    """The same from annual scenarios, which also cover a year before the end of the run."""
    data = housing_profile_data(context)
    values = endpoints(context, "housing-demand", GROSS)
    demographic = data["preferred"]
    found = {}
    for stock in (data["stock"], REPLACEMENT):
        row = values.get(f"{demographic}|{data['published']}|{stock}") or {}
        loss = _housing_stock_loss_rate(context, stock)
        if loss is not None and row.get("value") is not None:
            found.setdefault(loss, (row["value"], [], row["source_reference"]))
    return demographic, found


def construction_range(context):
    """New dwellings by the yearly loss, from the lowest; ``None`` without at least two values."""
    scenario, found = _from_sensitivities(context)
    if len(found) < 2:
        scenario, found = _from_scenarios(context)
    if len(found) < 2:
        return None
    opening = _year_from_value((context.highlights["housing-demand"]).get("opening_year"))
    return {
        "scenario": scenario,
        "period": cz_period(opening + 1, _year_from_value(context.effective_horizon))
        if opening
        else None,
        "years": _year_from_value(context.effective_horizon) - opening if opening else None,
        "rows": [
            {"loss": loss, "dwellings": value, "evidence_ids": evidence_ids, "source": source}
            for loss, (value, evidence_ids, source) in sorted(found.items())
        ],
    }


def _loss_label(loss):
    return "Žádný byt nezanikne" if loss == 0 else f"Každý rok zanikne {cz_percent(loss)} bytů"


def _chart(found):
    period = found["period"] or "celé období"
    return chart_components.amount_chart(
        f"Kolik bytů by bylo potřeba postavit za {period} podle toho, kolik jich zanikne",
        [
            (_loss_label(row["loss"]), row["dwellings"], cz_about(row["dwellings"]), "", "main")
            for row in found["rows"]
        ],
    )


def _fewer_occupied(context, scenario):
    """Whether the scenario of the range ends with fewer occupied dwellings than today."""
    data = housing_profile_data(context)
    cell = data["cells"].get((scenario, data["published"])) or {}
    return (cell.get("additional") or 0) < -0.5


def build_construction_range(context, page, section=SECTION, *, heading=True):
    """The range in words and in a table; empty when the results do not contain it."""
    found = construction_range(context)
    if found is None:
        return ""
    for row in found["rows"]:
        defer_derived(
            context,
            page,
            section,
            f"Nové byty, když každý rok zanikne {cz_percent(row['loss'])} bytů",
            row["dwellings"],
            "bytů",
            row["source"],
            status=Value.CONDITIONAL,
            evidence_ids=row["evidence_ids"],
        )
    return render_body(
        "housing_construction.html",
        section=section if heading else None,
        anchor=ANCHOR,
        period=found["period"],
        rows=found["rows"],
        chart=Markup(_chart(found)) if heading else None,
        fewer_occupied=_fewer_occupied(context, found["scenario"]),
        influences=construction_influences(context, page, section, found["rows"])
        if heading else None,
        evidence_ids=sorted({name for row in found["rows"] for name in row["evidence_ids"]}),
    )


def assumes_no_loss(context):
    """Whether the main variant of the housing need counts with no lost dwelling."""
    highlights = context.highlights.get("housing-demand") or {}
    stock = highlights.get("baseline_stock_scenario") or "reference"
    return _housing_stock_loss_rate(context, stock) == 0
