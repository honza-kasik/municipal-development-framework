"""Household and dwelling composition from Census 2021 for the Czech web (issue #32).

Pure data layer: it reads only admitted composition findings of the housing domain
(``kind == "census_observation"``) and arranges them into reader blocks. Every block is a
complete partition of one validated total, including the census "nezjištěno" category,
and is withheld as unavailable when a required finding is missing, gated or when the
categories do not add up to their total. Totals are never added to their subtotals:
household types use one non-overlapping partition (persons living alone, couples and
lone parents with and without dependent children, several families and other
multi-person households) and the finer official hierarchy is checked, not summed twice.

Census 2011 values are a separate limited view: detailed 2011 tables use the original
2011 territory and different census definitions, so no change is calculated here.
"""

# ruff: noqa: E501
from __future__ import annotations

import math
import re

from municipal_framework.status_rules import Consumption, Coverage, Value, finding_usable

REFERENCE_DATE_2021 = "2021-03-26"
REFERENCE_DATE_2011 = "2011-03-26"
SECTION_ANCHOR = "domacnosti-a-byty"
CSV_PATH = "data/domacnosti-a-byty-scitani-2021.csv"

FIELD_TYPE_SIZE = "household_type_by_size"
FIELD_TYPE_CHILDREN = "household_type_by_dependent_children"
FIELD_MEMBERS = "household_members_or_mean_members"
FIELD_TENURE = "dwelling_legal_reason_of_use"
FIELD_FLOOR = "dwelling_floor_area_category"
FIELD_ROOMS = "dwelling_habitable_rooms_category"
FIELD_ROOMS_MEAN = "dwelling_habitable_rooms_category_mean"
FIELD_HOUSEHOLDS_2011_TOTAL = "household_count_2011"
FIELD_HOUSEHOLDS_2011 = "household_type_2011"
FIELD_TENURE_2011 = "dwelling_tenure_2011"
FIELD_ROOMS_2011 = "dwelling_rooms_2011"

# Official ČSÚ household-type codes used by the 2021 tables.
TYPE_TOTAL = ""
TYPE_FAMILY = "12"
TYPE_NONFAMILY = "11"
TYPE_ONE_FAMILY = "13"
TYPE_COMPLETE = "14"
TYPE_INCOMPLETE = "15"
TYPE_SEVERAL_FAMILIES = "10"
TYPE_SINGLE = "1100"
TYPE_MULTI_NONFAMILY = "20"
CHILDREN_NONE = "0"
CHILDREN_SOME = ("1", "2", "00039999")

HOUSEHOLD_GROUPS = (
    # key, label, explanation, 2011 category
    (
        "single",
        "Lidé žijící sami",
        "domácnost jednoho člověka",
        "single_person_households",
    ),
    (
        "couple_no_children",
        "Páry bez závislých dětí",
        "manželé nebo partneři; případné děti jsou už samostatné",
        "couple_without_dependent_children",
    ),
    (
        "couple_children",
        "Páry se závislými dětmi",
        "manželé nebo partneři s alespoň jedním závislým dítětem",
        "couple_with_dependent_children",
    ),
    (
        "lone_parent_no_children",
        "Jeden rodič bez závislých dětí",
        "rodič žijící s dítětem, které už je samostatné",
        "single_parent_without_dependent_children",
    ),
    (
        "lone_parent_children",
        "Jeden rodič se závislými dětmi",
        "osamělý rodič s alespoň jedním závislým dítětem",
        "single_parent_with_dependent_children",
    ),
    (
        "several_families",
        "Více rodin v jedné domácnosti",
        "například rodiče s rodinou dospělého dítěte",
        "two_or_more_families",
    ),
    (
        "multi_nonfamily",
        "Více lidí, kteří netvoří rodinu",
        "například spolubydlící nebo sourozenci",
        "multi_person_nonfamily_households",
    ),
)
CHILDREN_LABELS = {
    "0": "bez závislých dětí",
    "1": "s 1 závislým dítětem",
    "2": "se 2 závislými dětmi",
    "00039999": "se 3 a více závislými dětmi",
}
SIZE_LABELS = {
    "1": "1 osoba",
    "2": "2 osoby",
    "3": "3 osoby",
    "4": "4 osoby",
    "5": "5 osob",
    "6": "6 osob",
    "00079999": "7 a více osob",
}
TYPE_LABELS = {
    TYPE_TOTAL: "Všechny domácnosti",
    TYPE_FAMILY: "Rodinné domácnosti",
    TYPE_ONE_FAMILY: "Domácnosti tvořené jednou rodinou",
    TYPE_COMPLETE: "Páry (úplné rodiny)",
    "4": "Manželské páry",
    "5": "Nesezdané páry muže a ženy",
    "6": "Registrovaná partnerství",
    "7": "Nesezdané páry stejného pohlaví",
    TYPE_INCOMPLETE: "Jeden rodič (neúplné rodiny)",
    "8": "Otec s dětmi",
    "9": "Matka s dětmi",
    TYPE_SEVERAL_FAMILIES: "Více rodin v jedné domácnosti",
    TYPE_NONFAMILY: "Nerodinné domácnosti",
    TYPE_SINGLE: "Lidé žijící sami",
    TYPE_MULTI_NONFAMILY: "Více lidí, kteří netvoří rodinu",
}
TYPE_LEVEL = {
    TYPE_TOTAL: 0,
    TYPE_FAMILY: 1,
    TYPE_NONFAMILY: 1,
    TYPE_ONE_FAMILY: 2,
    TYPE_SEVERAL_FAMILIES: 2,
    TYPE_SINGLE: 2,
    TYPE_MULTI_NONFAMILY: 2,
    TYPE_COMPLETE: 3,
    TYPE_INCOMPLETE: 3,
    "4": 4,
    "5": 4,
    "6": 4,
    "7": 4,
    "8": 4,
    "9": 4,
}
TYPE_ORDER = (
    TYPE_TOTAL,
    TYPE_FAMILY,
    TYPE_ONE_FAMILY,
    TYPE_COMPLETE,
    "4",
    "5",
    "6",
    "7",
    TYPE_INCOMPLETE,
    "8",
    "9",
    TYPE_SEVERAL_FAMILIES,
    TYPE_NONFAMILY,
    TYPE_SINGLE,
    TYPE_MULTI_NONFAMILY,
)
TENURE_ORDER = (
    ("1", "Byt ve vlastním domě", "owner_of_building"),
    ("2", "Byt v osobním vlastnictví", "owner_of_dwelling"),
    ("9", "Družstevní byt", "cooperative"),
    ("4", "Nájemní byt", "rental"),
    ("3", "Jiné bezplatné užívání", None),
    ("8", "Jiný důvod užívání", None),
)
ROOM_LABELS = {
    "1": "1 obytná místnost",
    "2": "2 obytné místnosti",
    "3": "3 obytné místnosti",
    "4": "4 obytné místnosti",
    "00059999": "5 a více obytných místností",
}
ROOM_LABELS_2011 = {"1": "1", "2": "2", "3": "3", "4": "4", "5+": "00059999"}
UNKNOWN_LABEL = "Nezjištěno"
FIELD_BUILDING_TYPE = "dwelling_occupancy_by_building_type"
FIELD_OCCUPANCY_2011 = "dwelling_occupancy_2011"
OCCUPIED_CODE = "1"
BUILDING_TYPES = (
    ("51", "Rodinné domy", "Rodinné domy"),
    ("4", "Bytové domy", "Bytové domy"),
    ("55", "Ostatní budovy", "Ostatní budovy (bez rodinných a bytových domů)"),
)
CHILDREN_MATRIX_TYPES = (TYPE_ONE_FAMILY, TYPE_COMPLETE, "4", "5", "6", "7", TYPE_INCOMPLETE, "8", "9")


def _number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and math.isfinite(float(value)):
        return float(value)
    return None


def _code(finding, key="category"):
    return str((finding.get("dimension_codes") or {}).get(key, "") or "")


def _usable(finding):
    return finding_usable(finding) and _number(finding.get("value")) is not None


def _close(left, right):
    return math.isclose(left, right, rel_tol=0, abs_tol=0.5)


class _Lookup:
    """Admitted census findings addressed by field, unit and official codes."""

    def __init__(self, findings):
        self.rows = [
            item
            for item in findings
            if item.get("kind") == "census_observation" and item.get("domain", "housing") == "housing"
        ]
        self.missing = []

    def find(self, field, *, unit=None, **codes):
        matches = [
            item
            for item in self.rows
            if item.get("field") == field
            and (unit is None or item.get("unit") == unit)
            and all(_code(item, key) == value for key, value in codes.items())
            and set((item.get("dimension_codes") or {})) >= set(codes)
        ]
        if len(matches) != 1:
            self.missing.append((field, codes, "missing" if not matches else "ambiguous"))
            return None
        item = matches[0]
        if not _usable(item):
            self.missing.append((field, codes, "gated"))
            return None
        return item

    def all(self, field, *, unit=None):
        return [
            item
            for item in self.rows
            if item.get("field") == field and (unit is None or item.get("unit") == unit)
        ]


def _cell(finding):
    return {
        "value": _number(finding.get("value")),
        "ids": [finding.get("id")],
        "status": finding.get("consumption_status") or finding.get("status") or Consumption.VALIDATED,
        "unknown": finding.get("category_status") == "unknown_or_unspecified",
    }


def _sum_cell(findings):
    statuses = {item.get("consumption_status") for item in findings}
    return {
        "value": sum(_number(item.get("value")) for item in findings),
        "ids": [item.get("id") for item in findings],
        "status": Consumption.VALIDATED if statuses <= {None, "", Consumption.VALIDATED}
        else Consumption.LIMITED,
        "unknown": False,
    }


def _unavailable(key, title, reason):
    return {"key": key, "title": title, "status": Value.UNAVAILABLE, "reason": reason, "rows": []}


def _with_shares(rows, total):
    for row in rows:
        row["share"] = 100.0 * row["value"] / total if total else None
    return rows


def _household_types(lookup):
    title = "Složení domácností"
    total = lookup.find(FIELD_TYPE_SIZE, household_type=TYPE_TOTAL, household_size="")
    by_type = {
        code: lookup.find(FIELD_TYPE_SIZE, household_type=code, household_size="")
        for code in (
            TYPE_FAMILY,
            TYPE_NONFAMILY,
            TYPE_ONE_FAMILY,
            TYPE_COMPLETE,
            TYPE_INCOMPLETE,
            TYPE_SEVERAL_FAMILIES,
            TYPE_SINGLE,
            TYPE_MULTI_NONFAMILY,
        )
    }
    children = {
        (family, code): lookup.find(FIELD_TYPE_CHILDREN, household_type=family, dependent_children=code)
        for family in (TYPE_COMPLETE, TYPE_INCOMPLETE)
        for code in (CHILDREN_NONE, *CHILDREN_SOME)
    }
    if total is None or any(item is None for item in (*by_type.values(), *children.values())):
        return _unavailable("households", title, "chybí nebo je vyřazen některý potřebný údaj o typech domácností")
    value = {code: _number(item["value"]) for code, item in by_type.items()}
    for family in (TYPE_COMPLETE, TYPE_INCOMPLETE):
        parts = sum(_number(children[(family, code)]["value"]) for code in (CHILDREN_NONE, *CHILDREN_SOME))
        if not _close(parts, value[family]):
            return _unavailable("households", title, "rozpad rodin podle závislých dětí nedává jejich celkový počet")
    checks = (
        (value[TYPE_ONE_FAMILY], value[TYPE_COMPLETE] + value[TYPE_INCOMPLETE]),
        (value[TYPE_FAMILY], value[TYPE_ONE_FAMILY] + value[TYPE_SEVERAL_FAMILIES]),
        (value[TYPE_NONFAMILY], value[TYPE_SINGLE] + value[TYPE_MULTI_NONFAMILY]),
        (_number(total["value"]), value[TYPE_FAMILY] + value[TYPE_NONFAMILY]),
    )
    if not all(_close(left, right) for left, right in checks):
        return _unavailable("households", title, "typy domácností nedávají celkový počet domácností")
    cells = {
        "single": _cell(by_type[TYPE_SINGLE]),
        "couple_no_children": _cell(children[(TYPE_COMPLETE, CHILDREN_NONE)]),
        "couple_children": _sum_cell([children[(TYPE_COMPLETE, code)] for code in CHILDREN_SOME]),
        "lone_parent_no_children": _cell(children[(TYPE_INCOMPLETE, CHILDREN_NONE)]),
        "lone_parent_children": _sum_cell([children[(TYPE_INCOMPLETE, code)] for code in CHILDREN_SOME]),
        "several_families": _cell(by_type[TYPE_SEVERAL_FAMILIES]),
        "multi_nonfamily": _cell(by_type[TYPE_MULTI_NONFAMILY]),
    }
    rows = []
    for key, label, explanation, _ in HOUSEHOLD_GROUPS:
        rows.append({"key": key, "label": label, "explanation": explanation, **cells[key]})
    total_value = _number(total["value"])
    if not _close(sum(row["value"] for row in rows), total_value):
        return _unavailable("households", title, "skupiny domácností nedávají celkový počet domácností")
    return {
        "key": "households",
        "title": title,
        "status": Coverage.AVAILABLE,
        "unit": "domácností",
        "reference_date": total.get("reference_period") or REFERENCE_DATE_2021,
        "total": _cell(total),
        "rows": _with_shares(rows, total_value),
    }


def _household_sizes(lookup):
    title = "Domácnosti podle počtu členů"
    total = lookup.find(FIELD_TYPE_SIZE, household_type=TYPE_TOTAL, household_size="")
    cells = {code: lookup.find(FIELD_TYPE_SIZE, household_type=TYPE_TOTAL, household_size=code) for code in SIZE_LABELS}
    if total is None or any(item is None for item in cells.values()):
        return _unavailable("sizes", title, "chybí nebo je vyřazen některý údaj o velikosti domácností")
    total_value = _number(total["value"])
    if not _close(sum(_number(item["value"]) for item in cells.values()), total_value):
        return _unavailable("sizes", title, "domácnosti podle počtu členů nedávají celkový počet domácností")
    persons = {}
    for code in ("", *SIZE_LABELS):
        matches = [
            item
            for item in lookup.all(FIELD_MEMBERS, unit="household_member")
            if _code(item, "household_type") == TYPE_TOTAL and _code(item, "household_size") == code and _usable(item)
        ]
        if len(matches) == 1:
            persons[code] = _cell(matches[0])
    rows = []
    for code, label in SIZE_LABELS.items():
        row = {"key": code, "label": label, **_cell(cells[code])}
        row["persons"] = persons.get(code)
        rows.append(row)
    return {
        "key": "sizes",
        "title": title,
        "status": Coverage.AVAILABLE,
        "unit": "domácností",
        "reference_date": total.get("reference_period") or REFERENCE_DATE_2021,
        "total": _cell(total),
        "persons_total": persons.get(""),
        "rows": _with_shares(rows, total_value),
    }


def _type_hierarchy(lookup):
    """Every admitted household-type row for the exact table (households, persons, mean size)."""
    rows = []
    for code in TYPE_ORDER:
        count = [
            item
            for item in lookup.all(FIELD_TYPE_SIZE)
            if _code(item, "household_type") == code and _code(item, "household_size") == "" and _usable(item)
        ]
        if len(count) != 1:
            continue
        persons = [
            item
            for item in lookup.all(FIELD_MEMBERS, unit="household_member")
            if _code(item, "household_type") == code and _code(item, "household_size") == "" and _usable(item)
        ]
        mean = [
            item
            for item in lookup.all(FIELD_MEMBERS, unit="members_per_household")
            if _code(item, "household_type") == code and _code(item, "household_size") == "" and _usable(item)
        ]
        rows.append(
            {
                "code": code,
                "label": TYPE_LABELS.get(code, code),
                "level": TYPE_LEVEL.get(code, 4),
                "households": _cell(count[0]),
                "persons": _cell(persons[0]) if len(persons) == 1 else None,
                "mean": _cell(mean[0]) if len(mean) == 1 else None,
            }
        )
    return rows


def _category_block(lookup, key, title, field, ordered):
    """Partition of occupied dwellings by one census category, unknown kept last."""
    total = lookup.find(field, unit="occupied_dwelling", category="")
    if total is None:
        return _unavailable(key, title, "chybí nebo je vyřazen celkový počet obydlených bytů")
    candidates = [
        item
        for item in lookup.all(field, unit="occupied_dwelling")
        if _code(item) != ""
    ]
    if any(not _usable(item) for item in candidates):
        return _unavailable(key, title, "některá kategorie je vyřazena nebo nemá hodnotu")
    by_code = {}
    for item in candidates:
        if _code(item) in by_code:
            return _unavailable(key, title, "kategorie se v evidenci opakuje")
        by_code[_code(item)] = item
    unknown = [code for code, item in by_code.items() if item.get("category_status") == "unknown_or_unspecified"]
    known = [code for code in by_code if code not in unknown]
    order = [code for code, _ in ordered if code in by_code] if ordered else sorted(known)
    if set(order) != set(known):
        return _unavailable(key, title, "evidence obsahuje kategorii, kterou web neumí pojmenovat")
    labels = dict(ordered or [])
    rows = []
    for code in [*order, *sorted(unknown)]:
        item = by_code[code]
        label = labels.get(code) or (
            UNKNOWN_LABEL if code in unknown else str((item.get("dimensions") or {}).get("category", code))
        )
        label = re.sub(r"(?<=\d)-(?=\d)", "–", label.replace(" m2", " m²"))
        rows.append({"key": code, "label": label, **_cell(item)})
    total_value = _number(total["value"])
    if not _close(sum(row["value"] for row in rows), total_value):
        return _unavailable(key, title, "kategorie nedávají celkový počet obydlených bytů")
    return {
        "key": key,
        "title": title,
        "status": Coverage.AVAILABLE,
        "unit": "obydlených bytů",
        "reference_date": total.get("reference_period") or REFERENCE_DATE_2021,
        "total": _cell(total),
        "rows": _with_shares(rows, total_value),
    }


def _rooms_block(lookup):
    block = _category_block(
        lookup, "rooms", "Obydlené byty podle počtu obytných místností", FIELD_ROOMS, list(ROOM_LABELS.items())
    )
    if block["status"] == Coverage.AVAILABLE:
        mean = lookup.find(FIELD_ROOMS_MEAN, category="")
        block["mean"] = _cell(mean) if mean is not None else None
    return block


def _floor_block(lookup):
    block = _category_block(lookup, "floor", "Obydlené byty podle plochy", FIELD_FLOOR, None)
    return block


def _tenure_block(lookup):
    return _category_block(
        lookup,
        "tenure",
        "Obydlené byty podle právního důvodu užívání",
        FIELD_TENURE,
        [(code, label) for code, label, _ in TENURE_ORDER],
    )


def _building_type_block(lookup):
    """Occupied dwellings by kind of house; all dwellings (incl. unoccupied) kept beside."""
    title = "Obydlené byty podle druhu domu"
    total = lookup.find(FIELD_BUILDING_TYPE, building_type="", occupancy=OCCUPIED_CODE)
    cells = {code: lookup.find(FIELD_BUILDING_TYPE, building_type=code, occupancy=OCCUPIED_CODE) for code, _, _ in BUILDING_TYPES}
    if total is None or any(item is None for item in cells.values()):
        return _unavailable("building_type", title, "chybí nebo je vyřazen některý údaj o bytech podle druhu domu")
    total_value = _number(total["value"])
    if not _close(sum(_number(item["value"]) for item in cells.values()), total_value):
        return _unavailable("building_type", title, "byty podle druhu domu nedávají celkový počet obydlených bytů")
    rows = []
    for code, label, _ in BUILDING_TYPES:
        row = {"key": code, "label": label, **_cell(cells[code])}
        everything = [
            item
            for item in lookup.all(FIELD_BUILDING_TYPE)
            if _code(item, "building_type") == code and _code(item, "occupancy") == "" and _usable(item)
        ]
        row["all_dwellings"] = _cell(everything[0]) if len(everything) == 1 else None
        rows.append(row)
    everything = [
        item
        for item in lookup.all(FIELD_BUILDING_TYPE)
        if _code(item, "building_type") == "" and _code(item, "occupancy") == "" and _usable(item)
    ]
    return {
        "key": "building_type",
        "title": title,
        "status": Coverage.AVAILABLE,
        "unit": "obydlených bytů",
        "reference_date": total.get("reference_period") or REFERENCE_DATE_2021,
        "total": _cell(total),
        "all_dwellings_total": _cell(everything[0]) if len(everything) == 1 else None,
        "rows": _with_shares(rows, total_value),
    }


def _children_matrix(lookup):
    """Every admitted family type by number of dependent children (rows add to the type)."""
    rows = []
    for family in CHILDREN_MATRIX_TYPES:
        cells = {}
        for code in (CHILDREN_NONE, *CHILDREN_SOME):
            matches = [
                item
                for item in lookup.all(FIELD_TYPE_CHILDREN)
                if _code(item, "household_type") == family and _code(item, "dependent_children") == code and _usable(item)
            ]
            if len(matches) == 1:
                cells[code] = _cell(matches[0])
        if cells:
            rows.append({"code": family, "label": TYPE_LABELS.get(family, family), "level": TYPE_LEVEL.get(family, 4), "cells": cells})
    return rows


def _by_building_type_2011(lookup, field, pairs, labels):
    """2011 categories by kind of house, as published (original 2011 territory)."""
    rows = []
    for old_code, new_code in pairs:
        cells = {}
        for building_code, _, old_building in (("all", "Všechny domy", "all"), *BUILDING_TYPES):
            item = lookup.find(field, building_type=old_building, category=old_code)
            if item is not None:
                cells[building_code] = _cell(item)
        if cells:
            rows.append({"label": labels.get(new_code, new_code), "cells": cells})
    return rows


def _comparison_2011(lookup, households, tenure, rooms, building_type):
    """Limited 2011 view on the original 2011 territory; values side by side, no change."""
    blocks = []
    total = lookup.find(FIELD_HOUSEHOLDS_2011_TOTAL, category="total")
    if total is not None and households.get("status") == Coverage.AVAILABLE:
        rows = []
        for row in households["rows"]:
            category = next(item[3] for item in HOUSEHOLD_GROUPS if item[0] == row["key"])
            item = lookup.find(FIELD_HOUSEHOLDS_2011, category=category)
            if item is None:
                rows = []
                break
            rows.append({"label": row["label"], "old": _cell(item), "new": row})
        old_total = _number(total["value"])
        if rows and _close(sum(entry["old"]["value"] for entry in rows), old_total):
            for entry in rows:
                entry["old"]["share"] = 100.0 * entry["old"]["value"] / old_total
            blocks.append(
                {
                    "key": "households",
                    "title": "Složení domácností",
                    "unit": "domácností",
                    "old_total": _cell(total),
                    "new_total": households["total"],
                    "rows": rows,
                    "complete": True,
                    "subtotals": [
                        {"label": "Domácnosti tvořené jednou rodinou (mezisoučet)", "cell": _cell(item)}
                        for item in [lookup.find(FIELD_HOUSEHOLDS_2011, category="one_family_total")]
                        if item is not None
                    ],
                }
            )
    for key, title, block, field, pairs in (
        (
            "tenure",
            "Obydlené byty podle právního důvodu užívání",
            tenure,
            FIELD_TENURE_2011,
            [(old, code) for code, _, old in TENURE_ORDER if old],
        ),
        (
            "rooms",
            "Obydlené byty podle počtu obytných místností",
            rooms,
            FIELD_ROOMS_2011,
            list(ROOM_LABELS_2011.items()),
        ),
    ):
        if block.get("status") != Coverage.AVAILABLE:
            continue
        new_rows = {row["key"]: row for row in block["rows"]}
        rows = []
        denominator = None
        for old_code, new_code in pairs:
            item = lookup.find(field, building_type="all", category=old_code)
            if item is None or new_code not in new_rows:
                rows = []
                break
            item_denominator = _number(item.get("denominator"))
            if item_denominator is None or (denominator is not None and not _close(item_denominator, denominator)):
                rows = []
                break
            denominator = item_denominator
            cell = _cell(item)
            cell["share"] = 100.0 * cell["value"] / denominator if denominator else None
            rows.append({"label": new_rows[new_code]["label"], "old": cell, "new": new_rows[new_code]})
        occupied_2011 = lookup.find(FIELD_OCCUPANCY_2011, building_type="all", category="occupied")
        if rows and denominator:
            # A published total needs its own admitted finding; otherwise it stays "—".
            old_total = (
                _cell(occupied_2011)
                if occupied_2011 is not None and _close(_number(occupied_2011["value"]), denominator)
                else {"value": None, "ids": [], "status": Value.UNAVAILABLE}
            )
            shown = {new_code for _, new_code in pairs}
            labels = {row["key"]: row["label"] for row in block["rows"]}
            blocks.append(
                {
                    "key": key,
                    "title": title,
                    "unit": "obydlených bytů",
                    "old_total": old_total,
                    "new_total": block["total"],
                    "rows": rows,
                    "by_building_type": _by_building_type_2011(lookup, field, pairs, labels),
                    "new_missing": [row["label"] for row in block["rows"] if row["key"] not in shown],
                    # 2011 tables list only these categories; the rest of the denominator
                    # (other or unknown) is not published separately.
                    "complete": _close(sum(entry["old"]["value"] for entry in rows), denominator),
                }
            )
    if building_type.get("status") == Coverage.AVAILABLE:
        total = lookup.find(FIELD_OCCUPANCY_2011, building_type="all", category="occupied")
        rows = []
        new_rows = {row["key"]: row for row in building_type["rows"]}
        for code, label, old_label in BUILDING_TYPES:
            item = lookup.find(FIELD_OCCUPANCY_2011, building_type=old_label, category="occupied")
            if item is None or total is None:
                rows = []
                break
            rows.append({"label": label, "old": _cell(item), "new": new_rows[code]})
        if rows and _close(sum(entry["old"]["value"] for entry in rows), _number(total["value"])):
            for entry in rows:
                entry["old"]["share"] = 100.0 * entry["old"]["value"] / _number(total["value"])
            blocks.insert(
                1 if blocks and blocks[0]["key"] == "households" else 0,
                {
                    "key": "building_type",
                    "title": building_type["title"],
                    "unit": "obydlených bytů",
                    "old_total": _cell(total),
                    "new_total": building_type["total"],
                    "rows": rows,
                    "complete": True,
                },
            )
    return blocks


def census_composition_data(findings):
    """Reader blocks from admitted housing census findings; never fills gaps with zero."""
    lookup = _Lookup(findings)
    households = _household_types(lookup)
    sizes = _household_sizes(lookup)
    tenure = _tenure_block(lookup)
    floor = _floor_block(lookup)
    rooms = _rooms_block(lookup)
    building_type = _building_type_block(lookup)
    blocks = {
        "households": households,
        "sizes": sizes,
        "building_type": building_type,
        "tenure": tenure,
        "floor": floor,
        "rooms": rooms,
    }
    available = [block for block in blocks.values() if block["status"] == Coverage.AVAILABLE]
    return {
        "status": Coverage.AVAILABLE if available else Coverage.UNAVAILABLE,
        "blocks": blocks,
        "hierarchy": _type_hierarchy(lookup) if households["status"] == Coverage.AVAILABLE else [],
        "children_matrix": _children_matrix(lookup) if households["status"] == Coverage.AVAILABLE else [],
        "comparison_2011": _comparison_2011(lookup, households, tenure, rooms, building_type),
    }


CSV_FIELDS = (
    "census_year",
    "reference_date",
    "topic",
    "category",
    "value",
    "unit",
    "share_pct",
    "denominator",
    "comparability",
    "status",
    "evidence_ids",
)


def csv_rows(data):
    rows = []
    for block in data["blocks"].values():
        if block["status"] != Coverage.AVAILABLE:
            continue
        total = block["total"]["value"]
        for row in block["rows"]:
            rows.append(
                {
                    "census_year": 2021,
                    "reference_date": block["reference_date"],
                    "topic": block["title"],
                    "category": row["label"],
                    "value": _int_text(row["value"]),
                    "unit": block["unit"],
                    "share_pct": f"{row['share']:.2f}" if row.get("share") is not None else "",
                    "denominator": _int_text(total),
                    "comparability": "",
                    "status": row["status"],
                    "evidence_ids": ";".join(row["ids"]),
                }
            )
    for block in data["blocks"].values():
        if block["status"] == Coverage.AVAILABLE:
            rows.append({**_plain_row(block["title"], "Celkem", block["total"], block["unit"], block["reference_date"]), "share_pct": "100.00"})
    sizes = data["blocks"]["sizes"]
    if sizes["status"] == Coverage.AVAILABLE:
        for row in sizes["rows"]:
            if row.get("persons"):
                rows.append(_plain_row("Osoby v domácnostech podle počtu členů", row["label"], row["persons"], "osob", sizes["reference_date"]))
    for row in data["hierarchy"]:
        for key, unit in (("households", "domácností"), ("persons", "osob"), ("mean", "osob na domácnost")):
            if row[key]:
                rows.append(_plain_row("Domácnosti podle typu (členění sčítání)", row["label"], row[key], unit, REFERENCE_DATE_2021))
    for row in data.get("children_matrix") or []:
        for code, cell in row["cells"].items():
            rows.append(_plain_row("Rodinné domácnosti podle počtu závislých dětí", f"{row['label']} {CHILDREN_LABELS[code]}", cell, "domácností", REFERENCE_DATE_2021))
    building = data["blocks"]["building_type"]
    if building["status"] == Coverage.AVAILABLE:
        for row in [*building["rows"], None]:
            cell = building.get("all_dwellings_total") if row is None else row.get("all_dwellings")
            if cell:
                rows.append(_plain_row("Všechny byty (obydlené i neobydlené) podle druhu domu", "Celkem" if row is None else row["label"], cell, "bytů", building["reference_date"]))
    rooms = data["blocks"]["rooms"]
    if rooms["status"] == Coverage.AVAILABLE and rooms.get("mean"):
        rows.append(_plain_row(rooms["title"], "Průměr na obydlený byt", rooms["mean"], "obytných místností na byt", rooms["reference_date"]))
    for block in data["comparison_2011"]:
        for entry in block["rows"]:
            old = entry["old"]
            rows.append(
                {
                    "census_year": 2011,
                    "reference_date": REFERENCE_DATE_2011,
                    "topic": block["title"],
                    "category": entry["label"],
                    "value": _int_text(old["value"]),
                    "unit": block["unit"],
                    "share_pct": f"{old['share']:.2f}" if old.get("share") is not None else "",
                    "denominator": _int_text(block["old_total"]["value"]),
                    "comparability": "limited_original_2011_territory_and_definitions",
                    "status": old["status"],
                    "evidence_ids": ";".join(old["ids"]),
                }
            )
        if block["old_total"]["ids"]:
            rows.append(
                {
                    **_plain_row(block["title"], "Celkem", block["old_total"], block["unit"], REFERENCE_DATE_2011),
                    "census_year": 2011,
                    "share_pct": "100.00",
                    "comparability": "limited_original_2011_territory_and_definitions",
                }
            )
        for subtotal in block.get("subtotals") or []:
            rows.append(
                {
                    **_plain_row(block["title"], subtotal["label"], subtotal["cell"], block["unit"], REFERENCE_DATE_2011),
                    "census_year": 2011,
                    "comparability": "limited_original_2011_territory_and_definitions",
                }
            )
        for entry in block.get("by_building_type") or []:
            for building, cell in entry["cells"].items():
                rows.append(
                    {
                        **_plain_row(f"{block['title']} podle druhu domu", f"{entry['label']} – {BUILDING_LABELS_2011[building]}", cell, block["unit"], REFERENCE_DATE_2011),
                        "census_year": 2011,
                        "comparability": "limited_original_2011_territory_and_definitions",
                    }
                )
    return rows


BUILDING_LABELS_2011 = {"all": "všechny domy", **{code: label.lower() for code, label, _ in BUILDING_TYPES}}


def _plain_row(topic, category, cell, unit, reference_date):
    value = cell["value"]
    return {
        "census_year": 2021,
        "reference_date": reference_date,
        "topic": topic,
        "category": category,
        "value": _int_text(value) if float(value).is_integer() else f"{value:g}",
        "unit": unit,
        "share_pct": "",
        "denominator": "",
        "comparability": "",
        "status": cell["status"],
        "evidence_ids": ";".join(cell["ids"]),
    }


def _int_text(value):
    if value is None:
        return ""
    return str(int(value)) if float(value).is_integer() else f"{value}"
