"""Registered schools, doctors and pharmacies by municipality part for the Czech web (#47).

Pure data layer: it reads the gated ``services`` highlight rows of the composition
(``counts``, ``accessibility`` and ``capacity``) and arranges them into reader tables.
Every value carries the evidence ID of the admitted finding it comes from; a value
without a usable finding stays unavailable and is never replaced by zero. Observed
zero counts stay zero.

Registered places are register entries, not physicians, opening hours or free places.
Distances are straight-line distances from the dwelling-weighted centroid of a
municipality part, not routes or travel times. School capacity belongs to the whole
school (IZO) and is never split between its places of education or parts.
"""

# ruff: noqa: E501
from __future__ import annotations

import math

SECTION_ANCHOR = "skoly-lekari-lekarny"
CSV_PATH = "data/skoly-lekari-lekarny-podle-casti-obce.csv"

SERVICE_TYPES = (
    # key, column label, full label, family
    ("kindergarten", "Mateřská škola", "mateřská škola", "school"),
    ("basic_school", "Základní škola", "základní škola", "school"),
    ("gp_adult", "Praktik pro dospělé", "praktický lékař pro dospělé", "health"),
    ("gp_child", "Praktik pro děti", "praktický lékař pro děti a dorost", "health"),
    ("dentist", "Zubař", "zubní lékař", "health"),
    ("gynaecology", "Gynekolog", "gynekolog", "health"),
    ("pharmacy", "Lékárna", "lékárna", "health"),
)
SERVICE_KEYS = tuple(key for key, *_rest in SERVICE_TYPES)
CHART_SERVICE = "gp_adult"
CAPACITY_SERVICES = ("kindergarten", "basic_school")

CSV_FIELDS = (
    "record_type",
    "municipality_part_code",
    "municipality_part_name",
    "service_type",
    "registered_places",
    "distance_m",
    "nearest_in_municipality",
    "facility_id",
    "facility_name",
    "capacity",
    "capacity_unit",
    "status",
    "evidence_ids",
)


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _cell(row, field):
    """One gated value with its evidence; unusable or unevidenced values are unavailable."""
    if row is None:
        return {"value": None, "ids": [], "status": None}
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


def _true(value):
    return str(value).strip().casefold() in {"true", "1", "yes"}


def services_data(highlight):
    """Arrange gated service rows into per-part counts, distances and school capacity."""
    highlight = highlight or {}
    parts = {}
    order = []

    def part(code, name):
        if code not in parts:
            parts[code] = {
                "code": code,
                "name": name or f"Část obce {code}",
                "counts": {key: {"value": None, "ids": [], "status": None} for key in SERVICE_KEYS},
                "distances": {
                    key: {"value": None, "ids": [], "status": None} for key in SERVICE_KEYS
                },
                "outside": {key: None for key in SERVICE_KEYS},
            }
            order.append(code)
        elif name and parts[code]["name"].startswith("Část obce "):
            parts[code]["name"] = name
        return parts[code]

    municipality = {key: {"value": None, "ids": [], "status": None} for key in SERVICE_KEYS}
    for row in highlight.get("accessibility") or []:
        key = row.get("service_type")
        code = str(row.get("municipality_part_code") or "")
        if key not in SERVICE_KEYS or not code:
            continue
        unit = part(code, str(row.get("municipality_part_name") or "").strip())
        cell = _cell(row, "distance_m")
        unit["distances"][key] = cell
        if cell["value"] is not None:
            unit["outside"][key] = not _true(row.get("nearest_in_municipality"))
    for row in highlight.get("counts") or []:
        key = row.get("service_type")
        if key not in SERVICE_KEYS:
            continue
        level = row.get("geography_level")
        cell = _cell(row, "registered_places")
        if level == "municipality":
            municipality[key] = cell
        elif level == "municipality_part":
            code = str(row.get("geography_code") or "")
            if code:
                part(code, str(row.get("geography_name") or "").strip())["counts"][key] = cell
    part_names = {code: parts[code]["name"] for code in order}
    facilities = []
    for row in highlight.get("capacity") or []:
        key = row.get("service_type")
        if key not in CAPACITY_SERVICES:
            continue
        codes = [code for code in str(row.get("municipality_part_codes") or "").split(";") if code]
        facilities.append(
            {
                "service_type": key,
                "facility_id": str(row.get("facility_id") or ""),
                "name": str(row.get("name") or "").strip() or "Škola bez uvedeného názvu",
                "capacity": _cell(row, "capacity"),
                "unit": str(row.get("capacity_unit_label") or "").strip(),
                "part_names": [part_names.get(code, f"část obce {code}") for code in codes],
                "places_outside": _number(row.get("places_outside_municipality")),
            }
        )
    facilities.sort(
        key=lambda item: (
            CAPACITY_SERVICES.index(item["service_type"]),
            -(item["capacity"]["value"] or 0),
            item["name"],
        )
    )
    # Register records naming the municipality that could not be located make every
    # school total incomplete: those schools are missing from the capacity rows.
    unlocated = {
        str(row.get("service_family") or ""): _number(row.get("unlocated_records_naming_municipality"))
        for row in highlight.get("source_coverage") or []
    }
    schools_incomplete = (unlocated.get("school") or 0) > 0
    capacity_totals = {}
    for key in CAPACITY_SERVICES:
        members = [item for item in facilities if item["service_type"] == key]
        cells = [item["capacity"] for item in members]
        # A school with places outside the municipality (or unlocated places) carries its
        # whole capacity, which is not capacity "in the municipality": withhold the total.
        complete = (
            bool(cells)
            and not schools_incomplete
            and all(cell["value"] is not None for cell in cells)
            and all(item["places_outside"] == 0 for item in members)
        )
        capacity_totals[key] = {
            "value": sum(cell["value"] for cell in cells) if complete else None,
            "ids": [evidence for cell in cells for evidence in cell["ids"]] if complete else [],
            "status": "validated" if complete else None,
            "facility_count": len(cells),
        }
    units = [parts[code] for code in order]
    available = any(
        cell["value"] is not None
        for unit in units
        for cell in (*unit["counts"].values(), *unit["distances"].values())
    ) or any(cell["value"] is not None for cell in municipality.values())
    dates = highlight.get("reference_dates") or {}
    counts_lower_bound = sorted(
        {
            family
            for key, _column, _label, family in SERVICE_TYPES
            for cell in (
                municipality[key],
                *(unit["counts"][key] for unit in units),
            )
            if cell["value"] is not None and cell["status"] not in (None, "validated")
        }
    )
    return {
        "counts_lower_bound": counts_lower_bound,
        "status": "available" if available else "unavailable",
        "parts": units,
        "municipality": municipality,
        "facilities": facilities,
        "capacity_totals": capacity_totals,
        "reference_dates": {key: str(value) for key, value in dates.items() if value},
        "unavailable_sources": list(highlight.get("unavailable_sources") or []),
    }


def csv_rows(data):
    rows = []
    for key in SERVICE_KEYS:
        cell = data["municipality"][key]
        rows.append(
            {
                "record_type": "municipality_count",
                "service_type": key,
                "registered_places": cell["value"],
                "status": cell["status"] or "unavailable",
                "evidence_ids": ";".join(cell["ids"]),
            }
        )
    for unit in data["parts"]:
        for key in SERVICE_KEYS:
            count = unit["counts"][key]
            distance = unit["distances"][key]
            rows.append(
                {
                    "record_type": "municipality_part",
                    "municipality_part_code": unit["code"],
                    "municipality_part_name": unit["name"],
                    "service_type": key,
                    "registered_places": count["value"],
                    "distance_m": distance["value"],
                    "nearest_in_municipality": (
                        None if unit["outside"][key] is None else not unit["outside"][key]
                    ),
                    "status": distance["status"] or count["status"] or "unavailable",
                    "evidence_ids": ";".join([*count["ids"], *distance["ids"]]),
                }
            )
    for item in data["facilities"]:
        rows.append(
            {
                "record_type": "school_capacity",
                "municipality_part_name": ";".join(item["part_names"]),
                "service_type": item["service_type"],
                "facility_id": item["facility_id"],
                "facility_name": item["name"],
                "capacity": item["capacity"]["value"],
                "capacity_unit": item["unit"],
                "status": item["capacity"]["status"] or "unavailable",
                "evidence_ids": ";".join(item["capacity"]["ids"]),
            }
        )
    return [{field: row.get(field) for field in CSV_FIELDS} for row in rows]
