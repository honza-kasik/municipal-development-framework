"""Municipal waste for the website (issue #74).

Pure data layer: it arranges the gated ``waste`` composition highlight by metric and year and
prepares the notes that apply to the municipality.  Every value comes from one usable finding;
a value without evidence is unavailable, never zero.  Values of single peers are not published,
neither on the page nor in the public evidence.
"""

from __future__ import annotations

from municipal_framework import waste
from municipal_framework.population_peers_publication import _cell, _empty, _int, _number

PAGE_SLUG = "odpady"
SECTION_ANCHOR = "kolik-odpadu"
SORTED_ANCHOR = "co-se-vytridi"
COST_ANCHOR = "kolik-to-stoji"
NOTES_ANCHOR = "jak-cisla-cist"
CSV_PATH = "data/odpady.csv"
MATERIALS = ("paper", "plastic", "glass", "metal", "bio_waste", "textile")
MONEY = tuple(waste.MONEY)
MONEY_LABELS = {
    "current_expenditure": "Výdaje na odpady",
    "fees": "Poplatky od obyvatel",
    "other_revenue": "Ostatní příjmy z odpadů",
    "net_contribution": "Doplatek obce",
}
STAT_FIELDS = ("focus_value", "peer_p25", "peer_median", "peer_p75")
CORRECTIONS = {
    "povodnovy_odpad": "odpad z povodní",
    "nezapocteno_mzp": "odpad, který ministerstvo nezapočítává",
    "elektro_baterie": "elektroodpad a baterie",
    "nepravdepodobna_hodnota": "nepravděpodobná hodnota nahrazená odhadem",
    "chybejici_slozky": "chybějící složky doplněné odhadem",
    "vykyv_smesneho": "výkyv směsného odpadu nahrazený odhadem",
}
CSV_FIELDS = (
    "record_type", "metric", "label", "unit", "year", "value", "peer_p25", "peer_median",
    "peer_p75", "peers_with_value", "reported_t", "adjusted_t", "municipality_code",
    "municipality_name", "district", "distance_km", "baseline_population", "note",
)
# A material that changed at least this much looks like a change in reporting.
JUMP_RATIO, JUMP_KG = 3.0, 10.0


def waste_data(highlight):
    """Arrange the gated highlight; ``status`` is ``available`` only with usable values."""
    highlight = highlight or {}
    window = highlight.get("window") or {}
    first, last = _int(window.get("first")), _int(window.get("last"))
    if first is None or last is None:
        return {"status": "unavailable"}
    comparison = {}
    for row in highlight.get("comparison") or []:
        cells = {field: _cell(row, field) for field in STAT_FIELDS}
        if row.get("statistics") != "distribution":
            for field in STAT_FIELDS[1:]:
                cells[field] = _empty()
        comparison[row.get("metric"), _int(row.get("year"))] = {
            "cells": cells,
            "peers": _int(row.get("peer_count")),
            "incomplete_peers": _int(row.get("peers_with_possibly_incomplete_costs")) or 0,
        }
    if not any(entry["cells"]["focus_value"]["value"] is not None for entry in comparison.values()):
        return {"status": "unavailable"}
    quantities = {
        (row.get("metric"), _int(row.get("year"))): {
            "label": row.get("metric_label") or "",
            "adjustment": row.get("adjustment") or "",
            "reported_t": _cell(row, "reported_t"),
            "adjusted_t": _cell(row, "adjusted_t"),
            "reported_kg": _cell(row, "reported_kg_per_resident"),
            "adjusted_kg": _cell(row, "adjusted_kg_per_resident"),
        }
        for row in highlight.get("quantities") or []
    }
    finance = {
        _int(row.get("year")): {
            **{key: _cell(row, f"{key}_czk") for key in MONEY},
            "purchased_services_share_pct": _cell(row, "purchased_services_share_pct"),
            "limitations": [code for code in str(row.get("limitations") or "").split(";") if code],
        }
        for row in highlight.get("finance") or []
    }
    members = [
        {
            "code": str(item.get("municipality_code") or ""),
            "name": item.get("municipality_name") or "",
            "district": item.get("district") or "",
            "distance_km": _number(item.get("distance_km")),
            "baseline_population": _int(item.get("baseline_population")),
        }
        for item in highlight.get("members") or []
    ]
    members.sort(key=lambda item: (item["distance_km"] is None, item["distance_km"] or 0))
    return {
        "status": "available",
        "years": list(range(first, last + 1)),
        "comparison": comparison,
        "quantities": quantities,
        "finance": finance,
        "corrections": highlight.get("corrections") or [],
        "count": _cell(highlight.get("selection") or {}, "peer_count"),
        "selection": highlight.get("selection") or {},
        "members": members,
        "focus_territorial_change_year": _int(highlight.get("focus_territorial_change_year")),
        "focus_territorial_change_reason": highlight.get("focus_territorial_change_reason"),
    }


def is_single_peer_value(finding, focus):
    """Whether a finding is a waste value of one compared municipality."""
    if finding.get("domain") != "waste" or finding.get("dataset") not in (
        "waste_quantities.csv", "waste_finance.csv"
    ):
        return False
    return str(finding.get("row_key") or "").split(":")[0] != focus


def cell(data, metric, year, field="focus_value"):
    entry = data["comparison"].get((metric, year))
    return entry["cells"][field] if entry else _empty()


def latest_year(data, *metrics):
    """The newest year in which the municipality has a value of any of the metrics."""
    return next(
        (
            year
            for year in reversed(data["years"])
            if any(cell(data, metric, year)["value"] is not None for metric in metrics)
        ),
        None,
    )


def has_medians(data):
    return any(
        entry["cells"]["peer_median"]["value"] is not None for entry in data["comparison"].values()
    )


def years_with(data, limitation):
    return [
        year
        for year in data["years"]
        if limitation in (data["finance"].get(year) or {}).get("limitations", ())
    ]


def jumps(data):
    """Materials whose quantity changed so much that the reporting may have changed."""
    found = []
    for material in MATERIALS:
        known = [
            (year, cell(data, f"{material}_kg", year))
            for year in data["years"]
            if cell(data, f"{material}_kg", year)["value"] is not None
        ]
        if len(known) < 2:
            continue
        (first, start), (last, end) = known[0], known[-1]
        low, high = sorted((start["value"], end["value"]))
        if high - low >= JUMP_KG and high >= JUMP_RATIO * low:
            found.append((material, first, start, last, end))
    return found


def corrections_of(data):
    """Corrected years and the distinct reasons with the waste they concern."""
    years, reasons = set(), {}
    for row in data["corrections"]:
        years.add(_int(row.get("year")))
        names = reasons.setdefault(CORRECTIONS.get(row.get("correction"), "jiná oprava"), [])
        if row.get("waste_name") and row["waste_name"] not in names:
            names.append(row["waste_name"])
    return {"years": sorted(years - {None}), "reasons": reasons}


def csv_rows(data):
    rows = []
    for (metric, year), entry in sorted(data["comparison"].items()):
        cells = entry["cells"]
        rows.append(
            {
                "record_type": "comparison", "metric": metric, "label": waste.METRICS.get(metric),
                "unit": waste.metric_unit(metric), "year": year,
                "value": cells["focus_value"]["value"],
                **{field: cells[field]["value"] for field in STAT_FIELDS[1:]},
                "peers_with_value": entry["peers"],
            }
        )
    for (metric, year), row in sorted(data["quantities"].items()):
        rows.append(
            {
                "record_type": "quantity", "metric": metric, "label": row["label"], "unit": "t",
                "year": year, "reported_t": row["reported_t"]["value"],
                "adjusted_t": row["adjusted_t"]["value"], "note": row["adjustment"],
            }
        )
    for year, row in sorted(data["finance"].items()):
        for key, unit in (
            *((key, "CZK") for key in MONEY), ("purchased_services_share_pct", "percent"),
        ):
            rows.append(
                {
                    "record_type": "budget", "metric": key,
                    "label": waste.MONEY.get(key, "Podíl nakoupených služeb na výdajích"),
                    "unit": unit, "year": year, "value": row[key]["value"],
                    "note": ";".join(row["limitations"]),
                }
            )
    for member in data["members"]:
        rows.append(
            {
                "record_type": "peer_member", "municipality_code": member["code"],
                "municipality_name": member["name"], "district": member["district"],
                "distance_km": member["distance_km"],
                "baseline_population": member["baseline_population"],
            }
        )
    return [
        {field: "" if row.get(field) is None else row[field] for field in CSV_FIELDS}
        for row in rows
    ]
