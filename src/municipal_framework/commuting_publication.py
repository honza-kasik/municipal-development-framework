"""Census 2021 commuting for the composed website (issue #46).

Pure data layer: it arranges the gated ``commuting`` composition highlight into the
outbound categories, the inter-municipal balance and the named flows.  Every value comes
from one usable finding; a value without evidence is unavailable, never zero.
"""

from __future__ import annotations

from municipal_framework.publication_values import gated_cell, sum_cells
from municipal_framework.status_rules import Coverage

PAGE_SLUG = "dojizdka"
SECTION_ANCHOR = "dojizdka-do-prace-a-skol"
CSV_PATH = "data/dojizdka-do-prace-a-skol-2021.csv"
TOP_FLOWS = 10
PURPOSES = ("work", "school", "total", "daily")
CATEGORIES = (
    ("at_home", "Na adrese bydliště"),
    ("within_municipality", "Jinde v obci"),
    ("other_municipality", "V jiné obci"),
    ("abroad", "V zahraničí"),
    ("no_fixed_place", "Bez stálého pracoviště"),
    ("unknown", "Nezjištěno"),
    ("all", "Celkem"),
)
CSV_FIELDS = (
    "record_type",
    "category",
    "municipality_code",
    "municipality_name",
    "district",
    "work",
    "school",
    "total",
    "daily",
    "census_date",
)


def commuting_data(highlight):
    """Arrange gated commuting rows for the page, the overview card and the CSV."""
    highlight = highlight or {}
    rows = {
        (str(row.get("direction")), str(row.get("category"))): row
        for row in highlight.get("summary") or []
    }
    outbound = {
        key: {purpose: gated_cell(rows.get(("outbound", key)), purpose) for purpose in PURPOSES}
        for key, _label in CATEGORIES
    }
    inbound = {
        purpose: gated_cell(rows.get(("inbound", "other_municipality")), purpose)
        for purpose in PURPOSES
    }
    net = {
        purpose: gated_cell(rows.get(("net", "other_municipality")), purpose)
        for purpose in PURPOSES
    }

    flows = {"outbound": [], "inbound": []}
    for row in highlight.get("flows") or []:
        direction = row.get("direction")
        if direction not in flows:
            continue
        cells = {purpose: gated_cell(row, purpose) for purpose in PURPOSES}
        flows[direction].append(
            {
                "code": str(row.get("municipality_code") or ""),
                "name": str(row.get("municipality_name") or "").strip()
                or f"Obec {row.get('municipality_code')}",
                "district": str(row.get("district") or "").strip(),
                "cells": cells,
            }
        )
    for direction in flows:
        flows[direction].sort(
            key=lambda item: (-(item["cells"]["total"]["value"] or -1), item["name"], item["code"])
        )
    rest = {}
    for direction, items in flows.items():
        remaining = items[TOP_FLOWS:]
        rest[direction] = {
            "count": len(remaining),
            "cells": {
                purpose: sum_cells([item["cells"][purpose] for item in remaining])
                for purpose in PURPOSES
            },
        }
    available = outbound["all"]["total"]["value"] is not None
    return {
        "status": Coverage.AVAILABLE if available else Coverage.UNAVAILABLE,
        "census_date": (highlight.get("reference_dates") or {}).get("census"),
        "reconciled": highlight.get("census_totals_reconciled") is True,
        "outbound": outbound,
        "inbound": inbound,
        "net": net,
        "flows": flows,
        "rest": rest,
    }


def csv_rows(data):
    out = []

    def values(cells):
        return {purpose: cells[purpose]["value"] for purpose in PURPOSES}

    for key, _label in CATEGORIES:
        out.append(
            {"record_type": "residents_by_place", "category": key, **values(data["outbound"][key])}
        )
    out.append({"record_type": "inbound_from_other_municipalities", **values(data["inbound"])})
    out.append({"record_type": "net_inter_municipal", **values(data["net"])})
    for direction, record in (("outbound", "flow_to"), ("inbound", "flow_from")):
        for item in data["flows"][direction]:
            out.append(
                {
                    "record_type": record,
                    "municipality_code": item["code"],
                    "municipality_name": item["name"],
                    "district": item["district"],
                    **values(item["cells"]),
                }
            )
    for row in out:
        row["census_date"] = data["census_date"]
        for field in CSV_FIELDS:
            row.setdefault(field, None)
    return out
