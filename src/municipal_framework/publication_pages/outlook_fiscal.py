"""Shared taxes in the outlook of the overview."""

from __future__ import annotations

from markupsafe import Markup

from municipal_framework import publication_outlook as outlook
from municipal_framework.publication_common import _year_from_value, scenario_label
from municipal_framework.publication_pages.outlook_housing import reference_demography
from municipal_framework.publication_parts import render_body
from municipal_framework.publication_render import cz_number

ANNUAL = "annual_difference_vs_constant_population_czk"
CUMULATIVE = "cumulative_difference_vs_constant_population_czk"
MILLION = 1_000_000


def _total(context, title, label, row):
    """Displayed millions of one total; unknown values are shown as their bounds."""
    if row["value"] is not None:
        context.add_claim(
            "index", title, label, value=row["value"], unit=row["unit"], status=row["status"],
            evidence_ids=[row["evidence_id"]] if row["evidence_id"] else [],
            source_reference=row["source_reference"],
        )
        return cz_number(row["value"] / MILLION, 1)
    bounds = ("value_lower", "value_upper")
    for key in bounds:
        context.add_claim(
            "index", title, label, value=row[key], unit=row["unit"], status=row["status"],
            source_reference=f"{row['source_reference']}:{key}",
        )
    return " až ".join(cz_number(row[key] / MILLION, 1) for key in bounds)


def build_outlook_fiscal(context):
    annual = outlook.endpoints(context, "fiscal", ANNUAL)
    cumulative = outlook.endpoints(context, "fiscal", CUMULATIVE)
    known = annual.keys() | cumulative.keys()
    scenario = next(
        (name for name in (reference_demography(context), "recent", *sorted(known))
         if name in known), None,
    )
    if scenario is None:
        return ""
    horizon = _year_from_value(context.effective_horizon)
    first_year = min(
        row["year"]
        for row in outlook.scenario_rows(context, "fiscal")
        if row["scenario"] == scenario
    )
    rows = {"annual": annual.get(scenario), "cumulative": cumulative.get(scenario)}
    price_year = (
        (rows["annual"] or rows["cumulative"]).get("price_base_year")
        or (context.highlights.get("fiscal") or {}).get("tax_base_year")
        or "—"
    )
    title = (
        "Roční rozdíl příjmů ze sdílených daní proti stálému počtu obyvatel "
        f"(ceny {price_year})"
    )
    chart = outlook.scenario_chart(
        context, [scenario], "fiscal", ANNUAL, title, unit="mil. Kč", divisor=MILLION, digits=1
    )
    labels = {
        "annual": f"V roce {horizon}",
        "cumulative": f"V součtu za roky {first_year}–{horizon}",
    }
    return render_body(
        "outlook_fiscal.html",
        scenario=scenario_label(scenario),
        horizon=horizon,
        first_year=first_year,
        price_year=price_year,
        chart=Markup(chart),
        totals=[
            (labels[key], _total(context, title, labels[key], row))
            for key, row in rows.items() if row
        ],
        **{key: row["value"] if row else None for key, row in rows.items()},
    )
