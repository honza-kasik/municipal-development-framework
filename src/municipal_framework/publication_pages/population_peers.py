"""Comparison with similar municipalities nearby on the population page.

Its text is in ``templates/population_peers.html``.
"""

from __future__ import annotations

from markupsafe import Markup

from municipal_framework import publication_outlook, publication_series
from municipal_framework.peer_migration import peer_migration_comparison
from municipal_framework.population_peers_publication import DATASET, GROUP, SECTION_ANCHOR
from municipal_framework.publication_common import (
    _cz_count,
    _explorer_block,
    _format_cell,
    _peer_member_table,
    _territory_text,
    population_peers_publication_data,
)
from municipal_framework.publication_parts import render_body
from municipal_framework.publication_values import band_limits, claim_cell, empty_cell, number
from municipal_framework.status_rules import Coverage

SECTION = "Jak si obec vede proti podobně velkým obcím v okolí?"
UNVERIFIED = ("area_unavailable_in_window", "missing_from_territory_register_in_window")


def _index(metrics):
    """Population index of the municipality and of the typical peer in the last year."""
    index = next((metric for metric in metrics if metric["key"] == "population_index"), None)
    if index is None:
        return None
    cells = index["rows"][-1]["cells"]
    town, median = cells["focus_value"]["value"], cells["peer_median"]["value"]
    return None if town is None or median is None else {"town": town, "median": median}


def _band(rows):
    """Median and quartiles for the band of the chart; ``n`` is 0 without a distribution."""
    quartiles = {"median": "peer_median", "q1": "peer_p25", "q3": "peer_p75"}
    return {
        **{
            name: [row["cells"][field]["value"] for row in rows]
            for name, field in quartiles.items()
        },
        "n": [
            row["peer_members"] or 0 if row["statistics"] == "distribution" else 0 for row in rows
        ],
    }


def _dataset(context, data, named, has_band):
    """Chart of the municipality with the band of its peers or with the named peers."""
    indicators = {}
    for metric in data["metrics"]:
        rows = metric["rows"]
        values = {context.code: [row["cells"]["focus_value"]["value"] for row in rows]}
        for code in named:
            values[code] = [(row["peer_values"].get(code) or {}).get("value") for row in rows]
        indicators[metric["key"]] = publication_series.indicator(
            metric["label"], values, data["years"], metric["unit"], metric["digits"],
            zero=metric["key"] != "population_index",
        )
        if has_band:
            indicators[metric["key"]]["variants"]["abs"]["bands"] = {GROUP: _band(rows)}
    group = {"label": "Podobně velké obce v okolí", "short": "podobné obce"}
    return publication_series.dataset(
        data["years"],
        {context.code: context.town, **named},
        indicators,
        "Ověřený běh srovnání s podobně velkými obcemi; ČSÚ, ČÚZK",
        groups={GROUP: group} if has_band else None,
    )


def _metric_rows(context, slug, metric, named):
    """Exact values of one metric; every value is registered as a claim."""
    shown = (
        ("focus_value", context.town),
        ("peer_p25", "25. percentil srovnávacích obcí"),
        ("peer_median", "Medián srovnávacích obcí"),
        ("peer_p75", "75. percentil srovnávacích obcí"),
    )

    def text(label, cell, year):
        label = f"{metric['label']} – {label} ({year})"
        value = claim_cell(context, slug, SECTION, label, cell, metric["unit"])
        return _format_cell(value, metric["digits"])

    return [
        [
            row["year"],
            *(text(label, row["cells"][field], row["year"]) for field, label in shown),
            _format_cell(row["peer_members"], 0),
            *(
                text(name, row["peer_values"].get(code) or empty_cell(), row["year"])
                for code, name in named.items()
            ),
        ]
        for row in metric["rows"]
    ]


def _has_country_comparison(context):
    """Whether the overview compares migration with similar municipalities anywhere."""
    if "housing" not in context.domains or not publication_outlook.has_outlook(context):
        return False
    data = getattr(context, "peer_migration", None) or peer_migration_comparison(context)
    return bool(data and data.get("available"))


def population_peers(context, slug) -> dict | None:
    """Values for the template, or ``None`` when the run has no comparison."""
    data = population_peers_publication_data(context)
    if data.get("status") != Coverage.AVAILABLE:
        return None
    selection, count, years = data["selection"], data["count"], data["years"]
    names = {member["code"]: member["name"] for member in data["members"]}
    named = names if data["named_peers"] else {}
    has_band = any(
        row["statistics"] == "distribution" for metric in data["metrics"] for row in metric["rows"]
    )
    baseline_year = selection.get("baseline_year") or years[0]
    claim_cell(context, slug, SECTION, "Počet srovnávacích obcí", count, "obcí")
    dataset = _dataset(context, data, named, has_band)
    context.page_datasets.setdefault(slug, {})[DATASET] = dataset
    explorer = _explorer_block(
        context,
        slug,
        DATASET,
        dataset,
        "Obec a podobně velké obce v okolí",
        "Obec",
        evidence_ids=count["ids"],
        source_reference="upstream:population-peers:peer_comparison.csv",
        band=GROUP if has_band else None,
        scope=False,
    )
    exclusions, change = data["exclusion_counts"], data["focus_territorial_change_year"]
    members = data["members"]
    return {
        "section": SECTION,
        "anchor": SECTION_ANCHOR,
        "town": context.town,
        "country": _has_country_comparison(context),
        "count": count["value"],
        "baseline_year": baseline_year,
        "band": band_limits(selection),
        "radius": number(selection.get("effective_radius_km")),
        "first_year": years[0],
        "last_year": years[-1],
        "index": _index(data["metrics"]),
        "explorer": Markup(explorer),
        "has_band": has_band,
        "metric_count": _cz_count(len(data["metrics"]), "ukazatel", "ukazatele", "ukazatelů"),
        "named_columns": [(name, "num") for name in named.values()],
        "metrics": [
            {"label": metric["label"], "rows": _metric_rows(context, slug, metric, named)}
            for metric in data["metrics"]
        ],
        "territory": _territory_text(data, change) if change else None,
        "excluded": {
            "changed": exclusions.get("territorial_change_in_window"),
            "unverified": sum(exclusions.get(reason) or 0 for reason in UNVERIFIED),
        },
        "members": Markup(_peer_member_table("Srovnávací obce", members, baseline_year))
        if members
        else "",
    }


def build_population_peers_section(context, slug):
    page = population_peers(context, slug)
    return render_body("population_peers.html", **page) if page else ""
