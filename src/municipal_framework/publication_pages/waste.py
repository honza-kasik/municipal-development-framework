"""The waste page of a composed website; its text is in ``templates/waste.html``."""

from __future__ import annotations

from markupsafe import Markup

from municipal_framework import (
    chart_components,
    waste,
    waste_publication,
)
from municipal_framework.publication_common import (
    PublicationContext,
    _number,
    _peer_member_table,
    _territory_text,
    waste_publication_data,
)
from municipal_framework.publication_parts import domain_page
from municipal_framework.publication_render import cz_number
from municipal_framework.publication_values import band_limits, claim_cell
from municipal_framework.status_rules import Coverage

AMOUNTS_SECTION = "Množství odpadu"
SORTED_SECTION = "Co se vytřídí"
COST_SECTION = "Kolik to stojí"
NOTES_SECTION = "Na co dát pozor"
PEERS_LABEL = "Podobně velké obce (medián)"
PER_RESIDENT_KG = "kg na obyvatele"


def _waste_number(value, digits, unit):
    """Small quantities keep a decimal, so that they are not read as an observed zero."""
    if unit.startswith("kg") and digits == 0 and 0 < abs(value) < 10:
        return cz_number(value, 1) if abs(value) >= 0.05 else "méně než 0,1"
    return cz_number(value, digits)


def _waste_value(context, section, label, cell, digits, unit):
    """Formatted value with its claim, or ``None`` when it is unavailable."""
    if cell["value"] is None:
        return None
    claim_cell(context, waste_publication.PAGE_SLUG, section, label, cell, unit)
    return _waste_number(cell["value"], digits, unit)


def _metric_tables(context, section, data, metrics, unit, digits, what):
    """Exact yearly values of the municipality and the medians of similar municipalities."""
    years = data["years"]
    tables = []
    for field, caption in (
        ("focus_value", f"{what} – {context.town}"),
        ("peer_median", f"{what} – medián podobně velkých obcí"),
    ):
        rows = []
        for metric, label in metrics:
            cells = [waste_publication.cell(data, metric, year, field) for year in years]
            if any(cell["value"] is not None for cell in cells):
                rows.append([label] + [
                    _waste_value(context, section, f"{caption}: {label} ({year})", cell, digits,
                                 unit) or "—"
                    for year, cell in zip(years, cells, strict=True)
                ])
        if rows:
            tables.append({"caption": caption, "rows": rows})
    return tables


def _pair_chart(context, data, caption, items, year, unit):
    """The municipality next to the median of similar municipalities in one year."""
    return Markup(chart_components.comparison_chart(
        caption,
        context.town,
        [
            (label, *(waste_publication.cell(data, metric, year, field)["value"]
                      for field in ("focus_value", "peer_median")))
            for metric, label in items
        ],
        lambda value: f"{_waste_number(value, 0, unit)} {unit}",
    ))


def _trend_charts(context, data):
    """Yearly line charts of mixed and of all municipal waste."""
    charts = []
    for metric, caption in (
        ("mixed_waste_kg", "Směsný odpad (kg na obyvatele)"),
        ("municipal_waste_kg", "Komunální odpad celkem (kg na obyvatele)"),
    ):
        series = [
            (label, values)
            for label, field in ((context.town, "focus_value"), (PEERS_LABEL, "peer_median"))
            if (values := {
                year: value for year in data["years"]
                if (value := waste_publication.cell(data, metric, year, field)["value"]) is not None
            })
        ]
        if any(label == context.town for label, _values in series):
            charts.append(Markup(
                chart_components.line_chart(caption, series, zero=True, context=(PEERS_LABEL,))
            ))
    return charts


def _peers(data):
    """The compared group, or the reason why there is no usual value."""
    selection, count = data["selection"], data["count"]["value"]
    radius = _number(selection.get("effective_radius_km"))
    peers = {"radius": None if radius is None else cz_number(radius, 0)}
    if count is None:
        return {**peers, "state": "unavailable"}
    if count == 0:
        return {**peers, "state": "none"}
    peers["count"] = cz_number(count, 0)
    if not waste_publication.has_medians(data):
        known = max((entry["peers"] or 0 for entry in data["comparison"].values()), default=0)
        return {**peers, "state": "few_values" if known < count else "few", "known": known}
    band = band_limits(selection)
    return {
        **peers, "state": "compared", "baseline_year": selection.get("baseline_year"),
        "band": [cz_number(limit, 0) for limit in band] if band else None,
    }


def _summary_value(context, data, metric, year, field="focus_value"):
    unit = "Kč na obyvatele" if metric.endswith("_czk") else PER_RESIDENT_KG
    cell = waste_publication.cell(data, metric, year, field)
    return _waste_value(context, AMOUNTS_SECTION, f"{metric} {field} {year}", cell, 0, unit)


def _latest_amounts(context, data):
    """Municipal and mixed waste in the latest year with either of them."""
    year = waste_publication.latest_year(data, "municipal_waste_kg", "mixed_waste_kg")
    if not year:
        return None
    total, mixed = (
        _summary_value(context, data, metric, year)
        for metric in ("municipal_waste_kg", "mixed_waste_kg")
    )
    usual = [
        _summary_value(context, data, metric, year, "peer_median")
        for metric, own in (("municipal_waste_kg", total), ("mixed_waste_kg", mixed))
        if own is not None
    ]
    return {
        "year": year, "total": total, "mixed": mixed, "usual": None if None in usual else usual,
    }


def _latest_contribution(context, data):
    """Net contribution in the latest known year; ``value`` is ``None`` when it is negative."""
    metric = "net_contribution_czk"
    year = waste_publication.latest_year(data, metric)
    if not year:
        return None
    if waste_publication.cell(data, metric, year)["value"] < 0:
        return {"year": year, "value": None}
    return {
        "year": year, "value": _summary_value(context, data, metric, year),
        "usual": _summary_value(context, data, metric, year, "peer_median"),
    }


def _amounts(context, data):
    totals = [
        (key, waste.QUANTITIES[key.removesuffix("_kg")][0])
        for key in ("municipal_waste_kg", "mixed_waste_kg", "bulky_waste_kg")
    ]
    return {
        "latest": _latest_amounts(context, data),
        "contribution": _latest_contribution(context, data),
        "charts": _trend_charts(context, data),
        "tables": _metric_tables(
            context, AMOUNTS_SECTION, data, totals, PER_RESIDENT_KG, 1,
            "Množství odpadu (kg na obyvatele)",
        ),
    }


def _sorting_rate(context, data):
    year = waste_publication.latest_year(data, "sorting_rate")
    if not year:
        return None
    value, usual = (
        _waste_value(
            context, SORTED_SECTION, f"Oficiální míra třídění {field} ({year})",
            waste_publication.cell(data, "sorting_rate", year, field), 0, "%",
        )
        for field in ("focus_value", "peer_median")
    )
    return {"year": year, "value": value, "usual": usual}


def _sorted_waste(context, data):
    materials = [(f"{key}_kg", waste.QUANTITIES[key][0]) for key in waste_publication.MATERIALS]
    year = waste_publication.latest_year(data, *(metric for metric, _label in materials))
    return {
        "rate": _sorting_rate(context, data),
        "chart": _pair_chart(
            context, data, f"Vytříděný odpad v roce {year}", materials, year, "kg"
        ) if year else None,
        "tables": _metric_tables(
            context, SORTED_SECTION, data, materials, PER_RESIDENT_KG, 1,
            "Vytříděný odpad (kg na obyvatele)",
        ) + _metric_tables(
            context, SORTED_SECTION, data, [("sorting_rate", "Oficiální míra třídění")], "%", 1,
            "Míra třídění (%)",
        ),
    }


def _cost(context, data):
    """Budget amounts per resident and in total, or ``None`` when no year is known."""
    money = [(f"{key}_czk", waste_publication.MONEY_LABELS[key]) for key in waste_publication.MONEY]
    year = waste_publication.latest_year(data, *(metric for metric, _label in money))
    if not year:
        return None
    unknown = {"value": None}
    chart = _pair_chart(context, data, f"Na jednoho obyvatele v roce {year}", money, year, "Kč")
    share = (data["finance"].get(year) or {}).get("purchased_services_share_pct") or unknown
    return {
        "chart": chart,
        "purchased_share": _waste_value(
            context, COST_SECTION, f"Podíl nakoupených služeb ({year})", share, 0, "%"
        ),
        "totals": [
            [label] + [
                _waste_value(
                    context, COST_SECTION, f"{label} celkem ({item})",
                    (data["finance"].get(item) or {}).get(key) or unknown, 0, "Kč",
                ) or "—"
                for item in data["years"]
            ]
            for key, label in waste_publication.MONEY_LABELS.items()
        ],
        "tables": _metric_tables(
            context, COST_SECTION, data, money, "Kč na obyvatele", 0,
            "Výdaje a příjmy (Kč na obyvatele)",
        ),
    }


def _jumps(context, data):
    """Materials whose reported quantity changed so much that the reporting may have changed."""
    jumps = []
    for material, first, start, last, end in waste_publication.jumps(data):
        label = waste.QUANTITIES[material][0]
        shown = [
            _waste_value(context, NOTES_SECTION, f"{label} {year}", item, 0, PER_RESIDENT_KG)
            or "—"
            for year, item in ((first, start), (last, end))
        ]
        jumps.append(
            {"label": label, "first": first, "start": shown[0], "last": last, "end": shown[1]}
        )
    return jumps


def _corrected_totals(context, data):
    """Years in which a correction changed the shown quantity of municipal waste."""
    changed = []
    for year in data["years"]:
        total = data["quantities"].get(("municipal_waste", year))
        if not total or not total["adjustment"]:
            continue
        reported, adjusted = (
            _waste_value(
                context, NOTES_SECTION, f"Komunální odpad {kind} ({year})", total[key], 0,
                PER_RESIDENT_KG,
            )
            for kind, key in (("hlášený", "reported_kg"), ("započtený", "adjusted_kg"))
        )
        if None not in (reported, adjusted) and reported != adjusted:
            changed.append({"year": year, "reported": reported, "adjusted": adjusted})
    return changed


def _years_without(data, metric):
    return [
        year for year in data["years"]
        if waste_publication.cell(data, metric, year)["value"] is None
    ]


def _incomplete_peers(data):
    """Compared municipalities whose contribution may be higher than their budget shows."""
    year = waste_publication.latest_year(data, "net_contribution_czk")
    count = data["comparison"].get(("net_contribution_czk", year), {}).get("incomplete_peers")
    return {"year": year, "count": count} if count and waste_publication.has_medians(data) else None


def _notes(context, data):
    """What applies to this municipality; the template says it only when it is not empty."""
    corrected = waste_publication.corrections_of(data)
    hidden = waste_publication.years_with(data, waste.COSTS_NOT_VISIBLE)
    unstated = _years_without(data, "net_contribution_czk")
    change = data["focus_territorial_change_year"]
    return {
        "jumps": _jumps(context, data),
        "corrected_years": corrected["years"],
        "reasons": list(corrected["reasons"].items()),
        "changed": _corrected_totals(context, data),
        "missing_years": _years_without(data, "municipal_waste_kg"),
        "incomplete_years": [
            year for year in waste_publication.years_with(data, waste.COSTS_INCOMPLETE)
            if year not in unstated
        ],
        "hidden_years": hidden,
        "unstated_years": [year for year in unstated if year not in hidden],
        "negative_years": waste_publication.years_with(data, waste.REVENUE_HIGHER),
        "no_fee_years": waste_publication.years_with(data, waste.NO_FEE),
        "incomplete_peers": _incomplete_peers(data),
        "territory": _territory_text(data, change) if change else None,
    }


def waste_page(context: PublicationContext) -> dict:
    """Values for the waste template; every published value is registered as a claim."""
    data = waste_publication_data(context)
    if data.get("status") != Coverage.AVAILABLE:
        return {"available": False}
    return {
        "available": True,
        "town": context.town,
        "years": data["years"],
        "year_columns": [("Ukazatel", "text")] + [(str(year), "num") for year in data["years"]],
        "anchors": {
            "amounts": waste_publication.SECTION_ANCHOR, "sorted": waste_publication.SORTED_ANCHOR,
            "cost": waste_publication.COST_ANCHOR, "notes": waste_publication.NOTES_ANCHOR,
        },
        "peers": _peers(data),
        "amounts": _amounts(context, data),
        "sorted": _sorted_waste(context, data),
        "cost": _cost(context, data),
        "notes": _notes(context, data),
        "members": Markup(_peer_member_table(
            "Srovnávané obce", data["members"], data["selection"].get("baseline_year")
        )) if data["members"] else None,
    }


def build_waste_page(context: PublicationContext):
    return domain_page(
        context, "waste", "waste.html",
        "Kolik odpadu obec vyprodukuje, kolik se vytřídí a kolik na něj obec doplácí.",
        **waste_page(context),
    )
