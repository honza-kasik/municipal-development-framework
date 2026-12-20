"""Registered buildings and dwellings by municipality part for the Czech web (issue #34).

Pure data layer: it reads the gated spatial highlight rows of the composition
(``registered_building_statistics`` for the municipality and
``registered_building_statistics_by_part`` for its official parts) and arranges them into
one reader table. Every value carries the evidence IDs of the admitted findings it comes
from; a value without a usable finding stays unavailable and is never replaced by zero.

Only one territorial level is used: official municipality parts (``části obce``) as the
building register assigns them. Buildings the register does not assign to any part are a
separate row and are never distributed between parts. Cadastral districts and basic
settlement units are distinct geographies without verified building statistics here.

Registered dwellings are administrative register entries, not occupied dwellings,
households or residents.
"""

# ruff: noqa: E501
from __future__ import annotations

import math

SECTION_ANCHOR = "budovy-podle-casti-obce"
CSV_PATH = "data/budovy-a-byty-podle-casti-obce.csv"
UNASSIGNED_CODE = ""

BUILDING_TYPES = (
    # key, label, residential
    ("family", "Rodinné domy", True),
    ("apartment", "Bytové domy", True),
    ("residential_other", "Jiné obytné budovy", True),
    ("non_residential", "Nebytové budovy", False),
    ("unknown_use", "Neznámé užití", False),
)
RESIDENTIAL_TYPES = tuple(key for key, _label, residential in BUILDING_TYPES if residential)

CSV_FIELDS = (
    "record_type",
    "municipality_part_code",
    "municipality_part_name",
    "building_type",
    "building_count",
    "dwelling_count_sum",
    "dwelling_count_missing_count",
    "reference_date",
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


def _cell(row, field, *, require_evidence=True):
    """One gated value with its evidence; unusable or unevidenced values are unavailable."""
    if row is None:
        return {"value": None, "ids": [], "status": None}
    entry = (row.get("metric_status") or {}).get(field) or {}
    value = _number(row.get(field))
    evidence_id = entry.get("evidence_id")
    usable = entry.get("usable") is not False
    if value is None or not usable or (require_evidence and not evidence_id):
        return {"value": None, "ids": [], "status": entry.get("consumption_status")}
    return {
        "value": value,
        "ids": [evidence_id] if evidence_id else [],
        "status": entry.get("consumption_status") or entry.get("status"),
    }


def _sum_cells(cells):
    if not cells or any(cell["value"] is None for cell in cells):
        return {"value": None, "ids": [], "status": None}
    ids = []
    for cell in cells:
        ids.extend(cell["ids"])
    statuses = {cell["status"] for cell in cells}
    return {
        "value": sum(cell["value"] for cell in cells),
        "ids": ids,
        "status": statuses.pop() if len(statuses) == 1 else "limited",
    }


def _group_rows(rows):
    groups = {}
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        code = str(row.get("geography_code") or UNASSIGNED_CODE)
        group = str(row.get("residential_type") or "")
        groups.setdefault(code, {})[group] = row
    return groups


def _unit(code, by_type, *, unassigned):
    total_row = by_type.get("all")
    any_row = total_row or next(iter(by_type.values()), {})
    types = {key: _cell(by_type.get(key), "building_count") for key, _label, _res in BUILDING_TYPES}
    official_name = str(any_row.get("geography_name") or "").strip()
    if unassigned:
        name = "Bez uvedené části obce"
    elif official_name:
        name = official_name
    else:
        name = f"Kód {code} mimo seznam částí obce"
    unit = {
        "code": code,
        "name": name,
        "unassigned": unassigned,
        # A part code the register uses but the current RÚIAN part inventory does not
        # name is kept as its own row, never counted or presented as an official part.
        "official": not unassigned and bool(official_name),
        "buildings": _cell(total_row, "building_count"),
        "types": types,
        "residential_buildings": _sum_cells([types[key] for key in RESIDENTIAL_TYPES]),
        "dwellings": _cell(total_row, "dwelling_count_sum"),
        "dwellings_missing": _cell(total_row, "dwelling_count_missing_count"),
        "reference_date": str(any_row.get("reference_date") or "") or None,
        "status": any_row.get("upstream_row_status") or any_row.get("status"),
    }
    type_values = [types[key]["value"] for key, _label, _res in BUILDING_TYPES]
    unit["types_complete"] = (
        unit["buildings"]["value"] is not None
        and None not in type_values
        and abs(sum(type_values) - unit["buildings"]["value"]) < 0.5
    )
    return unit


def territorial_stock_data(municipal_rows, part_rows, attribute_coverage=None):
    """Arrange gated building statistics into one municipality-part comparison."""
    parts_by_code = _group_rows(part_rows)
    municipal = _group_rows(municipal_rows).get(UNASSIGNED_CODE, {})
    named = []
    unofficial = []
    unassigned = None
    for code, by_type in parts_by_code.items():
        if code == UNASSIGNED_CODE:
            unassigned = _unit(code, by_type, unassigned=True)
        else:
            unit = _unit(code, by_type, unassigned=False)
            (named if unit["official"] else unofficial).append(unit)
    usable_named = [part for part in named if part["buildings"]["value"] is not None]
    if not usable_named:
        return {"status": "unavailable", "reason": "no_usable_municipality_part"}

    def order(part):
        return (
            -(part["dwellings"]["value"] if part["dwellings"]["value"] is not None else -1),
            part["name"],
        )

    named.sort(key=order)
    unofficial.sort(key=lambda part: part["code"])
    total = _unit(UNASSIGNED_CODE, municipal, unassigned=False) if municipal else None
    if total is not None:
        total["name"] = "Obec celkem"
    units = named + unofficial + ([unassigned] if unassigned else [])

    def reconcile(key):
        cells = [unit[key] for unit in units]
        expected = total[key]["value"] if total else None
        if expected is None or any(cell["value"] is None for cell in cells):
            return {"status": "unavailable", "parts_sum": None, "total": expected}
        parts_sum = sum(cell["value"] for cell in cells)
        return {
            "status": "consistent" if abs(parts_sum - expected) < 0.5 else "inconsistent",
            "parts_sum": parts_sum,
            "total": expected,
        }

    reconciliation = {"buildings": reconcile("buildings"), "dwellings": reconcile("dwellings")}
    # Shares are only meaningful when the parts add up to the municipal total.
    dwellings_total = (
        total["dwellings"]["value"]
        if total and reconciliation["dwellings"]["status"] == "consistent"
        else None
    )
    for unit in units:
        value = unit["dwellings"]["value"]
        unit["dwelling_share"] = (
            100 * value / dwellings_total if value is not None and dwellings_total else None
        )
    reference_dates = sorted({unit["reference_date"] for unit in units if unit["reference_date"]})
    return {
        "status": "available",
        "parts": named,
        "unofficial": unofficial,
        "unassigned": unassigned,
        "total": total,
        "reconciliation": reconciliation,
        "shares_available": dwellings_total is not None,
        "missing_by_part_available": any(
            unit["dwellings_missing"]["value"] is not None for unit in units
        ),
        "attribute_coverage": attribute_coverage or {},
        "reference_dates": reference_dates,
    }


def attribute_coverage_cells(findings):
    """Municipal coverage of the dwelling-count attribute from admitted spatial findings."""
    wanted = {
        "all_registered_buildings:all:dwelling_count": "all_buildings",
        "residential_buildings:all:dwelling_count": "residential_buildings",
    }
    result = {}
    for finding in findings or []:
        if finding.get("dataset") != "building_attribute_coverage.csv":
            continue
        if finding.get("field") != "coverage_pct":
            continue
        key = wanted.get(str(finding.get("row_key")))
        value = _number(finding.get("value"))
        if key is None or value is None or not finding.get("id"):
            continue
        result[key] = {
            "value": value,
            "ids": [finding["id"]],
            "status": finding.get("consumption_status"),
        }
    return result


def csv_rows(data):
    rows = []
    units = (
        list(data["parts"])
        + list(data.get("unofficial") or [])
        + ([data["unassigned"]] if data["unassigned"] else [])
    )
    if data["total"]:
        units.append(data["total"])

    def fmt(cell):
        value = cell["value"]
        return "" if value is None else int(value) if float(value).is_integer() else value

    for unit in units:
        if unit is data["total"]:
            record = "municipality"
        elif unit["unassigned"]:
            record = "unassigned_buildings"
        elif not unit["official"]:
            record = "part_code_not_in_inventory"
        else:
            record = "municipality_part"
        base = {
            "record_type": record,
            "municipality_part_code": unit["code"],
            "municipality_part_name": unit["name"],
            "reference_date": unit["reference_date"] or "",
            "status": unit["status"] or "",
        }
        ids = unit["buildings"]["ids"] + unit["dwellings"]["ids"] + unit["dwellings_missing"]["ids"]
        rows.append(
            {
                **base,
                "building_type": "all",
                "building_count": fmt(unit["buildings"]),
                "dwelling_count_sum": fmt(unit["dwellings"]),
                "dwelling_count_missing_count": fmt(unit["dwellings_missing"]),
                "evidence_ids": ";".join(ids),
            }
        )
        for key, _label, _res in BUILDING_TYPES:
            cell = unit["types"][key]
            rows.append(
                {
                    **base,
                    "building_type": key,
                    "building_count": fmt(cell),
                    "dwelling_count_sum": "",
                    "dwelling_count_missing_count": "",
                    "evidence_ids": ";".join(cell["ids"]),
                }
            )
    return rows
