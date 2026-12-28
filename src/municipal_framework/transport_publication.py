"""Scheduled public-transport connections for the composed website (issue #55).

Pure data layer: it arranges the gated ``transport`` composition highlight into one
table per day type and destination.  Every value comes from one usable finding; a value
without evidence is unavailable, never zero.
"""

from __future__ import annotations

import math
import re

PAGE_SLUG = "spojeni"
SECTION_ANCHOR = "spojeni-verejnou-dopravou"
CSV_PATH = "data/spojeni-verejnou-dopravou.csv"
METRICS = (
    "connections",
    "direct",
    "with_transfer",
    "first_departure",
    "last_departure",
    "shortest_minutes",
    "near_fastest",
    "slower",
    "much_slower",
)
DAY_LABELS = {"working": "pracovní den", "sunday": "neděle"}
ROLE_LABELS = {
    "regional_capital": "krajské město",
    "district_town": "okresní město",
    "top_commuting_destination": "častý cíl dojížďky",
    "requested": "zvolený cíl",
}
CSV_FIELDS = (
    "day_type",
    "day",
    "direction",
    "origin_type",
    "origin_code",
    "origin_name",
    "destination_code",
    "destination_name",
    "destination_role",
    *METRICS,
    "status",
    "limitations",
)


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _cell(row, field):
    entry = (row.get("metric_status") or {}).get(field) or {}
    value = _number(row.get(field))
    evidence_id = entry.get("evidence_id")
    if value is None or entry.get("usable") is False or not evidence_id:
        return {"value": None, "ids": [], "status": entry.get("consumption_status")}
    return {
        "value": value,
        "ids": [evidence_id],
        "status": entry.get("consumption_status") or entry.get("status"),
    }


def hhmm(minutes):
    if minutes is None:
        return None
    hours, rest = divmod(int(minutes), 60)
    suffix = " (+1 den)" if hours >= 24 else ""
    return f"{hours % 24}:{rest:02d}{suffix}"


def duration(minutes):
    if minutes is None:
        return None
    hours, rest = divmod(int(minutes), 60)
    return f"{hours} h {rest:02d} min" if hours else f"{rest} min"


def transport_data(highlight):
    """Arrange gated connection rows for the page, the overview card and the CSV."""
    highlight = highlight or {}
    rows = []
    for row in highlight.get("connections") or []:
        rows.append(
            {
                "day_type": str(row.get("day_type") or ""),
                "day": str(row.get("day") or ""),
                "direction": str(row.get("direction") or ""),
                "origin_type": str(row.get("origin_type") or ""),
                "origin_code": str(row.get("origin_code") or ""),
                "origin_name": str(row.get("origin_name") or ""),
                "destination_code": str(row.get("destination_code") or ""),
                "destination_name": str(row.get("destination_name") or ""),
                "destination_role": str(row.get("destination_role") or ""),
                "status": str(row.get("status") or ""),
                "limitations": [
                    item for item in str(row.get("limitations") or "").split(";") if item
                ],
                "cells": {metric: _cell(row, metric) for metric in METRICS},
            }
        )
    available = any(
        row["cells"]["connections"]["value"] is not None
        for row in rows
        if row["origin_type"] == "municipality"
    )
    destinations = []
    for item in highlight.get("destinations") or []:
        destinations.append(
            {
                "code": str(item.get("code") or ""),
                "name": str(item.get("name") or ""),
                "role": str(item.get("role") or ""),
            }
        )
    return {
        "status": "available" if available else "unavailable",
        "days": highlight.get("representative_days") or {},
        "export_date": highlight.get("export_date"),
        "destinations": destinations,
        "rail_status": highlight.get("rail_status"),
        "stations_with_unmatched_names": int(highlight.get("stations_with_unmatched_names") or 0),
        "stations_not_assigned": [
            re.sub(r"\s*\[SR70 \d+\]$", "", str(item.get("station") or ""))
            for item in highlight.get("stations_not_assigned") or []
        ],
        "coverage": highlight.get("coverage") or {},
        "transfer_rule": highlight.get("transfer_rule") or {},
        "unmapped_stops": highlight.get("unmapped_stops"),
        "stops_without_part": highlight.get("stops_without_part"),
        "main_part": highlight.get("main_part") or None,
        "excluded_journeys": sum(
            int((counts or {}).get("inconsistent") or 0)
            for counts in (highlight.get("journey_times") or {}).values()
        ),
        "rows": rows,
    }


def incomplete(row):
    """A station or stop that could not be assigned would change this row."""
    return bool(row) and bool(
        {"some_nearby_stations_not_assigned", "stops_without_part_would_change_the_count"}
        & set(row["limitations"])
    )


def incomplete_sentence(row):
    if not incomplete(row):
        return ""
    if "some_nearby_stations_not_assigned" in row["limitations"]:
        return " Údaj není úplný, chybí v něm některé vlaky."
    return " Údaj není úplný, některé zastávky nejde přiřadit k části obce."


def row_note(row):
    """Words for a row whose numbers alone would mislead."""
    if not row:
        return ""
    without_stop = "no_mapped_stop_in_origin" in row["limitations"]
    if "stops_without_part_would_change_the_count" in row["limitations"]:
        return "neúplné údaje"
    if without_stop and row["origin_type"] == "part":
        return "bez vlastní zastávky"
    if incomplete(row):
        return "neúplné údaje"
    if row["cells"]["connections"]["value"] == 0:
        return "ten den žádné spojení"
    return ""


def find(data, day_type, direction, origin_type, origin_code, destination_code):
    for row in data["rows"]:
        if (
            row["day_type"] == day_type
            and row["direction"] == direction
            and row["origin_type"] == origin_type
            and (origin_code is None or row["origin_code"] == origin_code)
            and row["destination_code"] == destination_code
        ):
            return row
    return None


def find_leading(data, day_type, direction, destination_code):
    """Row of the main part, or of the whole municipality when there is no main part.

    A missing row of the main part is never replaced by the whole municipality.
    """
    part = data["main_part"]
    if part:
        return find(data, day_type, direction, "part", str(part["code"]), destination_code)
    return find(data, day_type, direction, "municipality", None, destination_code)


def part_exceeds_municipality(data, direction="to"):
    """A part has more journeys than the whole municipality for one destination and day.

    This is correct: journeys from all stops of the municipality are compared with each
    other, so more of them are dropped than for one part. It also holds for incomplete rows,
    because both published counts leave out the same unassigned stations.
    """
    for row in data["rows"]:
        if row["origin_type"] != "part" or row["direction"] != direction:
            continue
        whole = find(
            data, row["day_type"], direction, "municipality", None, row["destination_code"]
        )
        if not whole:
            continue
        part_count = row["cells"]["connections"]["value"]
        whole_count = whole["cells"]["connections"]["value"]
        if part_count is not None and whole_count is not None and part_count > whole_count:
            return True
    return False


def csv_rows(data):
    out = []
    for row in data["rows"]:
        record = {field: row.get(field) for field in CSV_FIELDS}
        for metric in METRICS:
            record[metric] = row["cells"][metric]["value"]
        record["limitations"] = ";".join(row["limitations"])
        out.append(record)
    return out
