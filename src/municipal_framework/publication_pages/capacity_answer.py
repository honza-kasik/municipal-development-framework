"""How many dwellings fit on the land of the plan, and whether that is enough.

The capacity page and the overview show the same numbers, so both read them here.  The need is
the one of the housing need page; nothing is calculated twice.  The text is in
``templates/capacity_answer.html`` and ``templates/capacity_enough.html``.
"""

from __future__ import annotations

from markupsafe import Markup

from municipal_framework import chart_components
from municipal_framework.publication_common import scenario_label
from municipal_framework.publication_pages.housing_construction import construction_range
from municipal_framework.publication_pages.housing_influences import other_needs
from municipal_framework.publication_parts import render_body
from municipal_framework.publication_render import (
    about,
    cz_about,
    cz_about_range,
    cz_exact,
    cz_percent,
)
from municipal_framework.publication_values import defer_derived, number, usable_number
from municipal_framework.status_rules import Value

VARIANTS = ("low", "central", "high")
GROSS = "gross_new_stock_capacity_dwellings"
SUMMARY = "composition:manifest.highlights:spatial-capacity:scenario_summary:"
ASSUMPTIONS_FILE = "capacity_assumptions.csv"
PERIOD, REALISED = "delivery_period_years", "realization_rate_within_horizon"
REAL_PACE, REAL_TOTAL = (
    "historical_mean_annual_completions", "historical_total_completed_in_window",
)
# What makes the variants differ, in words of the reader; a share is shown as a percentage.
DIFFERENCES = (
    ("dwelling_density_per_net_residential_ha", "Bytů na hektar pro bydlení", False),
    ("residential_share_of_available_land", "Podíl bydlení na volné ploše", True),
    ("public_space_infrastructure_deduction_share", "Ubude na ulice, zeleň a sítě", True),
    ("constraint_overlay_deduction_share", "Ubude v místech s omezením", True),
)


def _variant(highlights, name):
    """Usable numbers of one variant.

    ``replaced`` are bounds of new dwellings that only replace existing ones and ``net`` bounds
    of the change in the number of dwellings, also after those that disappear for good.
    """
    values = (highlights.get("scenario_summary") or {}).get(name) or {}
    statuses = (highlights.get("metric_status") or {}).get(name) or {}

    def usable(field):
        return usable_number(values, statuses, field)

    def bounds(metric):
        return tuple(usable(f"{metric}_{side}_bound") for side in ("lower", "upper"))

    return {
        "gross": usable(GROSS),
        "replaced": bounds("replacement_capacity"),
        "net": bounds("signed_net_stock_change"),
        "evidence_id": (statuses.get(GROSS) or {}).get("evidence_id"),
    }


def _need(context):
    """The need for new dwellings in the main scenario and a higher one, or ``None``."""
    found = construction_range(context)
    if found is None:
        return None
    least, most = found["rows"][0], found["rows"][-1]
    return {
        "least": least, "most": most, "period": found["period"], "years": found["years"],
        "text": cz_about_range(least["dwellings"], most["dwellings"]),
        "scenario": scenario_label(found["scenario"], "demography"),
        **other_needs(context, found["rows"]),
    }


def verdict(central, need):
    """Whether the central variant covers the need of the main scenario.

    ``none`` when nothing has to be built, ``covers`` when even the highest need fits,
    ``partly`` when only a part of the range does and ``short`` when not even the lowest.
    The numbers are compared as the reader sees them, rounded.
    """
    gross = about(central["gross"])
    least, most = (about(need[end]["dwellings"]) for end in ("least", "most"))
    if not most:
        return "none"
    if gross >= most:
        return "covers"
    return "partly" if gross >= least else "short"


def doubts(answer):
    """Why land that covers the need may still not be enough, as ``{reason: its number}``."""
    need, central, low = answer["need"], answer["central"], answer["low"]["gross"]
    if answer["verdict"] not in ("covers", "none"):
        return {}
    gross, most, found = about(central["gross"]), about(need["most"]["dwellings"]), {}
    if answer["verdict"] == "covers":
        net = central["net"][0]
        if net is None or net < 0 or about(net) < most:
            # Dwellings stand there for sure only when the lower bound says so.
            least, upper = central["replaced"]
            known = None not in (least, upper) and about(least) > 0
            found["replaced" if known else "unknown"] = upper
        if low is not None and about(low) < most:
            found["low"] = low
    for name in ("population", "households"):
        if need[name] and about(need[name]["dwellings"]) > gross:
            found[name] = need[name]
    return found


def capacity_answer(context):
    """Everything both pages say about the capacity; ``None`` without the central variant."""
    highlights = context.highlights.get("spatial-capacity") or {}
    variants = {name: _variant(highlights, name) for name in VARIANTS}
    central = variants["central"]
    if central["gross"] is None:
        return None
    ends = [variants[name]["gross"] for name in ("low", "high")]
    need = _need(context)
    answer = {
        **variants,
        "span": None if None in ends else cz_about_range(*ends),
        "need": need,
        "need_calculated": bool(context.highlights.get("housing-demand")),
        "verdict": need and verdict(central, need),
    }
    return {**answer, "doubts": doubts(answer)}


def claim_answer(context, page, section, answer, *, brief=False):
    """Register the numbers of the answer in the order in which the page shows them.

    The brief text of the overview names one end of the need and no higher needs.
    """
    for name in ("central", "low", "high"):
        row = answer[name]
        defer_derived(
            context, page, section, f"Nové byty na plochách – {scenario_label(name, 'capacity')}",
            row["gross"], "bytů", f"{SUMMARY}{name}:{GROSS}", status=Value.CONDITIONAL,
            evidence_ids=context.usable_evidence_ids([row["evidence_id"]]),
        )
    need = answer["need"]
    if not need:
        return
    ends = [("nejméně", need["least"]), ("nejvíce", need["most"])]
    if brief:
        ends = ends[:1] if answer["verdict"] == "short" else ends[1:]
    for label, row in ends:
        defer_derived(
            context, page, section, f"Potřeba nových bytů – {label}", row["dwellings"], "bytů",
            row["source"], status=Value.CONDITIONAL, evidence_ids=row["evidence_ids"],
        )
    if brief:
        return
    if other := need["population"]:
        defer_derived(
            context, page, section, "Potřeba nových bytů při jiném vývoji obyvatel",
            other["dwellings"], "bytů", other["source"], status=Value.CONDITIONAL,
        )
    if "households" in answer["doubts"]:
        defer_derived(
            context, page, section, "Potřeba nových bytů při jiné velikosti domácností",
            need["households"]["dwellings"], "bytů", "upstream:housing-demand:horizon_summary.csv",
            status=Value.CONDITIONAL, evidence_ids=need["households"]["evidence_ids"],
        )


def _assumptions(context):
    """Assumed values as ``{parameter: {variant: number}}``."""
    found = {}
    for row in context.upstream_rows("spatial-capacity", ASSUMPTIONS_FILE):
        if row.get("row_type") == "scenario_parameter":
            found.setdefault(row.get("parameter"), {})[row.get("scenario_id")] = number(
                row.get("value")
            )
    return found


def differences(context, answer):
    """Table rows that explain the variants, with the resulting dwellings in the last one."""
    assumed, rows = _assumptions(context), []
    for parameter, label, share in DIFFERENCES:
        values = [assumed.get(parameter, {}).get(name) for name in VARIANTS]
        if None not in values:
            rows.append([label, *(cz_percent(v) if share else cz_exact(v) for v in values)])
    if rows:
        grosses = [answer[name]["gross"] for name in VARIANTS]
        rows.append(["Vešlo by se asi bytů", *(
            "—" if gross is None else cz_about(gross) for gross in grosses
        )])
    return rows


def capacity_chart(answer):
    """Dwellings that fit on the land in each variant."""
    return Markup(chart_components.amount_chart(
        "Kolik nových bytů by se na plochy vešlo",
        [
            (
                scenario_label(name, "capacity"), answer[name]["gross"],
                cz_about(answer[name]["gross"]), "", "main",
            )
            for name in VARIANTS if answer[name]["gross"] is not None
        ],
    ))


def _enough_chart(answer):
    """The central capacity above the range of the need and above the higher need."""
    need, gross = answer["need"], answer["central"]["gross"]
    least, most = need["least"]["dwellings"], need["most"]["dwellings"]
    rows = [
        ("Vešlo by se na plochy, střední varianta", [(0, gross, "main")], cz_about(gross)),
        (
            f"Potřeba ve scénáři „{need['scenario']}“", [(least, most, "range")], need["text"],
        ),
    ]
    if higher := need["population"]:
        value = higher["dwellings"]
        rows.append((
            f"Potřeba ve scénáři „{higher['scenario']}“, když každý rok zanikne "
            f"{cz_percent(higher['loss'])} bytů",
            [(0, value, "second")], cz_about(value),
        ))
    domain = chart_components.bar_domain(
        [end for _label, marks, _text in rows for mark in marks for end in mark[:2]]
    )
    return Markup(chart_components.bar_chart(
        "Kolik bytů by se vešlo a kolik jich může být potřeba",
        [
            chart_components.bar_row(label, chart_components.bar_line(marks, text, domain))
            for label, marks, text in rows
        ],
        value_chars=max(len(text) for _label, _marks, text in rows) + 1,
    ))


def _real_pace(context):
    """Average of completed dwellings a year and the number of its years, as approved."""
    mean, total = (
        context.first_finding("housing-demand", field=field) or {}
        for field in (REAL_PACE, REAL_TOTAL)
    )
    value, completed = number(mean.get("value")), number(total.get("value"))
    return {
        "real": value,
        "real_years": round(completed / value) if value and completed else None,
        "evidence_ids": [mean["id"]] if value is not None else [],
    }


def _pace(context, page, section, answer):
    """Dwellings a year that the calculation assumes and that were really completed."""
    assumed = _assumptions(context)
    share = assumed.get(REALISED, {}).get("central")
    model_years = assumed.get(PERIOD, {}).get("central")
    model = answer["central"]["gross"] * share / model_years if share and model_years else None
    real, years = _real_pace(context), (answer["need"] or {}).get("years")
    total = real["real"] * years if real["real"] is not None and years else None
    completions = f"composition:housing-demand:{REAL_PACE}"
    for label, value, unit, source, evidence_ids in (
        ("Skutečný průměr dokončených bytů", real["real"], "bytů ročně", completions,
         real["evidence_ids"]),
        ("Nové byty při dosavadním tempu", total, "bytů", f"{completions} × počet let", []),
        ("Předpokládané tempo výstavby", model, "bytů ročně",
         f"{SUMMARY}central:{GROSS} × {REALISED} / {PERIOD}", []),
    ):
        defer_derived(
            context, page, section, label, value, unit, source, status=Value.CONDITIONAL,
            evidence_ids=evidence_ids,
        )
    return {**real, "model": model, "total": total, "share": share, "model_years": model_years}


def build_answer(context, page, answer):
    """The answer above the contents of the capacity page."""
    section = "Kolik bytů by se mohlo postavit?"
    claim_answer(context, page, section, answer)
    return render_body("capacity_answer.html", answer=answer)


def build_enough(context, page, section, anchor, answer):
    """Capacity next to the need and next to the pace of construction."""
    return render_body(
        "capacity_enough.html", section=section, anchor=anchor, answer=answer,
        chart=_enough_chart(answer) if answer["need"] else None,
        pace=_pace(context, page, section, answer),
    )
