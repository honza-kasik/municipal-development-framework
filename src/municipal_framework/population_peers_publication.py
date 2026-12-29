"""Population comparison with similar-sized municipalities nearby for the website (#41).

Pure data layer: it arranges the gated ``population-peers`` composition highlight into
per-metric yearly rows (municipality, quartiles and median of the peers) and, where too
few peers have a value for a distribution, the named peer values.  Every value comes from
one usable finding; a value without evidence is unavailable, never zero.
"""

from __future__ import annotations

import math

SECTION_ANCHOR = "srovnani-s-obcemi"
DATASET = "srovnani_obci"
CSV_PATH = "data/srovnani-s-podobne-velkymi-obcemi.csv"
GROUP = "peers"
METRICS = (
    ("population_index", "Index počtu obyvatel (první rok = 100)", "index", 1),
    ("births_per_1000", "Narození na 1 000 obyvatel", "na 1 000 obyvatel", 1),
    ("deaths_per_1000", "Zemřelí na 1 000 obyvatel", "na 1 000 obyvatel", 1),
    ("natural_change_per_1000", "Přirozená měna na 1 000 obyvatel", "na 1 000 obyvatel", 1),
    ("immigration_per_1000", "Přistěhovalí na 1 000 obyvatel", "na 1 000 obyvatel", 1),
    ("emigration_per_1000", "Vystěhovalí na 1 000 obyvatel", "na 1 000 obyvatel", 1),
    ("net_migration_per_1000", "Saldo stěhování na 1 000 obyvatel", "na 1 000 obyvatel", 1),
)
STAT_FIELDS = ("focus_value", "peer_p25", "peer_median", "peer_p75")
CSV_FIELDS = (
    "record_type",
    "metric",
    "year",
    "municipality_code",
    "municipality_name",
    "district",
    "distance_km",
    "baseline_population",
    "value",
    "peer_p25",
    "peer_median",
    "peer_p75",
    "peer_members",
    "statistics",
)


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _int(value):
    number = _number(value)
    return int(number) if number is not None else None


def _empty():
    return {"value": None, "ids": [], "status": None}


def _cell(row, field):
    """One gated value with its evidence; unusable or unevidenced values are unavailable."""
    if row is None:
        return _empty()
    entry = (row.get("metric_status") or {}).get(field) or {}
    value = _number(row.get(field))
    evidence_id = entry.get("evidence_id")
    if value is None or entry.get("usable") is False or not evidence_id:
        return _empty()
    return {
        "value": value,
        "ids": [evidence_id],
        "status": entry.get("consumption_status") or entry.get("status"),
    }


def peer_members(highlight):
    """Compared municipalities of a gated highlight, the nearest first."""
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
    return members


def peers_data(highlight):
    """Arrange the gated highlight; ``status`` is ``available`` only with usable values."""
    highlight = highlight or {}
    selection = highlight.get("selection") or {}
    count = _cell(selection, "peer_count")
    window = highlight.get("window") or {}
    first, last = _int(window.get("first")), _int(window.get("last"))
    if count["value"] is None or first is None or last is None:
        return {"status": "unavailable"}
    years = list(range(first, last + 1))
    members = peer_members(highlight)
    names = {item["code"]: item["name"] for item in members}
    comparison = {}
    for row in highlight.get("comparison") or []:
        year = _int(row.get("year"))
        if year is None:
            continue
        comparison[(row.get("metric"), year)] = {
            "cells": {field: _cell(row, field) for field in STAT_FIELDS},
            "peer_members": _int(row.get("peer_members")),
            "statistics": row.get("statistics") or "unavailable",
        }
    named = {}
    for row in highlight.get("peer_series") or []:
        year = _int(row.get("year"))
        code = str(row.get("municipality_code") or "")
        if year is None or code not in names:
            continue
        named[(row.get("metric"), year, code)] = _cell(row, "value")
    metrics = []
    for key, label, unit, digits in METRICS:
        rows = []
        for year in years:
            entry = comparison.get((key, year)) or {
                "cells": {field: _empty() for field in STAT_FIELDS},
                "peer_members": None,
                "statistics": "unavailable",
            }
            distribution = entry["statistics"] == "distribution"
            cells = dict(entry["cells"])
            if not distribution:
                # Quartiles are shown only for a distribution of enough peers.
                for field in ("peer_p25", "peer_median", "peer_p75"):
                    cells[field] = _empty()
            peer_values = (
                {
                    member["code"]: named.get((key, year, member["code"])) or _empty()
                    for member in members
                }
                if entry["statistics"] == "named_peers_only"
                else {}
            )
            rows.append(
                {
                    "year": year,
                    "cells": cells,
                    "peer_members": entry["peer_members"],
                    "statistics": entry["statistics"],
                    "peer_values": peer_values,
                }
            )
        if not any(
            cell["value"] is not None
            for row in rows
            for cell in (*row["cells"].values(), *row["peer_values"].values())
        ):
            continue
        metrics.append({"key": key, "label": label, "unit": unit, "digits": digits, "rows": rows})
    if not metrics:
        return {"status": "unavailable"}
    return {
        "status": "available",
        "years": years,
        "count": count,
        "selection": selection,
        "members": members,
        "exclusion_counts": highlight.get("exclusion_counts") or {},
        "focus_territorial_change_year": _int(highlight.get("focus_territorial_change_year")),
        "focus_territorial_change_reason": highlight.get("focus_territorial_change_reason"),
        "metrics": metrics,
        "named_peers": any(row["peer_values"] for metric in metrics for row in metric["rows"]),
    }


def csv_rows(data, code, name):
    """Horizon-safe export: the gated comparison, named peer values and the peer list."""
    rows = []
    for member in data["members"]:
        rows.append(
            {
                "record_type": "peer_member",
                "municipality_code": member["code"],
                "municipality_name": member["name"],
                "district": member["district"],
                "distance_km": member["distance_km"],
                "baseline_population": member["baseline_population"],
            }
        )
    names = {member["code"]: member for member in data["members"]}
    for metric in data["metrics"]:
        for row in metric["rows"]:
            cells = row["cells"]
            rows.append(
                {
                    "record_type": "comparison",
                    "metric": metric["key"],
                    "year": row["year"],
                    "municipality_code": code,
                    "municipality_name": name,
                    "value": cells["focus_value"]["value"],
                    "peer_p25": cells["peer_p25"]["value"],
                    "peer_median": cells["peer_median"]["value"],
                    "peer_p75": cells["peer_p75"]["value"],
                    "peer_members": row["peer_members"],
                    "statistics": row["statistics"],
                }
            )
            for peer_code, cell in row["peer_values"].items():
                if cell["value"] is None:
                    continue
                rows.append(
                    {
                        "record_type": "peer_value",
                        "metric": metric["key"],
                        "year": row["year"],
                        "municipality_code": peer_code,
                        "municipality_name": names[peer_code]["name"],
                        "district": names[peer_code]["district"],
                        "value": cell["value"],
                        "statistics": row["statistics"],
                    }
                )
    return [{field: row.get(field, "") for field in CSV_FIELDS} for row in rows]
