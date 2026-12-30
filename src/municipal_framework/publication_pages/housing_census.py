"""Households and dwellings of the census on the housing page.

Its text is in ``templates/housing_census.html``.
"""

from __future__ import annotations

from municipal_framework.census_composition_publication import (
    CSV_PATH,
    REFERENCE_DATE_2011,
    REFERENCE_DATE_2021,
    SECTION_ANCHOR,
)
from municipal_framework.publication_common import census_household_dwelling_data
from municipal_framework.publication_parts import render_body
from municipal_framework.publication_release import cz_date
from municipal_framework.publication_render import cz_number

CLAIM_SECTION = "Domácnosti a byty (sčítání 2021)"
DWELLING_BLOCKS = ("building_type", "tenure", "floor", "rooms")
# Kinds of house in the tables of 2011, in the order of their columns.
BUILDING_LABELS = {
    "all": "Všechny domy",
    "51": "Rodinné domy",
    "4": "Bytové domy",
    "55": "Ostatní budovy",
}
CHILDREN_CODES = ("0", "1", "2", "00039999")
INDENT = "\u00a0\u00a0"


def census_day(reference_date=REFERENCE_DATE_2021):
    """Census day and year as the page writes them."""
    return {"day": cz_date(reference_date), "year": reference_date[:4]}


def _share_cs(value):
    """Share for reader text: whole percent from 10 %, one decimal below."""
    if value is None:
        return "—"
    return cz_number(value, 0 if value >= 9.95 else 1) + "\u00a0%"


def _count(cell):
    return cz_number(cell["value"], 0) if cell else "—"


class _Claims:
    """Registers displayed census values and collects the evidence behind them."""

    def __init__(self, context, slug):
        self.context, self.slug, self.evidence_ids = context, slug, []

    def add(self, label, cell, unit, **options):
        self.evidence_ids += cell["ids"]
        self.context.add_claim(
            self.slug,
            CLAIM_SECTION,
            label,
            **{
                "evidence_ids": cell["ids"],
                "value": cell["value"],
                "unit": unit,
                "status": cell["status"],
                **options,
            },
        )

    def add_partition(self, block):
        """The total, every category and its share of the total."""
        title, unit, total = block["title"], block["unit"], block["total"]
        self.add(f"{title} – celkem", total, unit)
        for row in block["rows"]:
            aggregate = len(row["ids"]) > 1
            self.add(
                f"{title} – {row['label']}", row, unit,
                kind="census_aggregate" if aggregate else "finding_value",
                numeric_check=not aggregate,
            )
            if row.get("share") is not None:
                self.add(
                    f"{title} – {row['label']} (podíl)", row, "%",
                    evidence_ids=[*row["ids"], *total["ids"]],
                    value=round(row["share"], 4),
                    kind="census_share",
                    source_reference=f"housing:census:{block['key']}:share",
                    note="podíl z celku včetně kategorie nezjištěno",
                    numeric_check=False,
                )


def _partition(claims, block, counted, extra=None):
    """Bars and table rows of one complete partition.

    ``extra`` holds the cells of one more column: one for every category and one for the total.
    """
    claims.add_partition(block)
    rows = [
        [row["label"], _count(row), cz_number(row["share"], 1)] for row in block["rows"]
    ]
    rows.append(["Celkem", _count(block["total"]), cz_number(100, 1)])
    if extra:
        rows = [[*row, cell] for row, cell in zip(rows, extra, strict=True)]
    return {
        "key": block["key"],
        "title": block["title"],
        "unit": block["unit"],
        "total": _count(block["total"]),
        "bars": [
            (
                row["label"],
                row["value"],
                _share_cs(row["share"]),
                f"{_count(row)} {counted}",
                "unknown" if row.get("unknown") else "main",
            )
            for row in block["rows"]
        ],
        "rows": rows,
        "mean": None,
    }


def _available(block):
    return block["status"] == "available"


def _households(claims, block):
    if not _available(block):
        return {"households": None, "largest": []}
    ordered = sorted(block["rows"], key=lambda row: -row["value"])
    return {
        "households": _partition(
            claims, block, "domácností", [*(row["explanation"] for row in block["rows"]), ""]
        ),
        "largest": [
            {"label": row["label"].lower(), "share": _share_cs(row["share"])}
            for row in ordered[:2]
        ],
    }


def _sizes(claims, block):
    if not _available(block):
        return None
    persons = [row.get("persons") for row in block["rows"]]
    total = block.get("persons_total")
    sizes = _partition(claims, block, "domácností", [_count(cell) for cell in [*persons, total]])
    for row, cell in zip([*block["rows"], {"label": "celkem"}], [*persons, total], strict=True):
        if cell:
            claims.add(f"Osoby v domácnostech – {row['label']}", cell, "osob")
    return sizes


def _hierarchy(claims, data):
    """Nested household types as the census publishes them."""
    rows = []
    for row in data["hierarchy"]:
        rows.append([
            INDENT * row["level"] + row["label"],
            _count(row["households"]),
            _count(row["persons"]),
            cz_number(row["mean"]["value"], 2) if row["mean"] else "—",
        ])
        for key, unit in (
            ("households", "domácností"), ("persons", "osob"), ("mean", "osob na domácnost")
        ):
            if row[key]:
                claims.add(f"Typ domácnosti: {row['label']} – {unit}", row[key], unit)
    return rows


def _children(claims, data):
    """Families by the number of dependent children; shown only with the household types."""
    rows = []
    for row in (data.get("children_matrix") or []) if data["hierarchy"] else []:
        cells = [row["cells"].get(code) for code in CHILDREN_CODES]
        rows.append([INDENT * max(0, row["level"] - 2) + row["label"], *map(_count, cells)])
        for code, cell in zip(CHILDREN_CODES, cells, strict=True):
            if cell:
                claims.add(
                    f"Rodiny podle závislých dětí: {row['label']} ({code})", cell, "domácností"
                )
    return rows


def _tenure_sentence(blocks):
    """Shares of the main legal reasons of use, and of occupied dwellings by kind of house."""
    tenure, building = blocks["tenure"], blocks["building_type"]
    if not _available(tenure):
        return None
    share = {row["key"]: row["share"] for row in tenure["rows"]}
    shares = [
        {"code": code, "share": _share_cs(share[code])} for code in ("1", "2", "4") if code in share
    ]
    if not shares:
        return None
    houses = {row["key"]: row["share"] for row in building["rows"]} if _available(building) else {}
    return {
        "total": _count(tenure["total"]),
        "shares": shares,
        "houses": {"family": _share_cs(houses["51"]), "flats": _share_cs(houses["4"])}
        if {"51", "4"} <= set(houses)
        else None,
    }


def _dwellings(claims, block):
    """One partition of occupied dwellings; houses also state all their dwellings."""
    if block["key"] != "building_type":
        view = _partition(claims, block, "bytů")
    else:
        cells = [*(row.get("all_dwellings") for row in block["rows"])]
        cells.append(block.get("all_dwellings_total"))
        view = _partition(claims, block, "bytů", [_count(cell) for cell in cells])
        labels = [*(row["label"] for row in block["rows"]), "celkem"]
        for label, cell in zip(labels, cells, strict=True):
            if cell:
                claims.add(f"Všechny byty podle druhu domu – {label}", cell, "bytů")
    mean = block.get("mean")
    if mean:
        claims.add(
            "Průměrný počet obytných místností na obydlený byt", mean, "obytných místností na byt"
        )
        view["mean"] = cz_number(mean["value"], 2)
    return view


def _comparison(block):
    """Values of both censuses side by side, without a calculated change."""
    old_total = block["old_total"]["value"]
    split = block.get("by_building_type") or []
    present = [code for code in BUILDING_LABELS if any(code in item["cells"] for item in split)]
    return {
        "key": block["key"],
        "title": block["title"],
        "unit": block["unit"],
        "complete": block["complete"],
        "rows": [
            [
                entry["label"],
                *(
                    text
                    for cell in (entry["old"], entry["new"])
                    for text in (_count(cell), cz_number(cell["share"], 1))
                ),
            ]
            for entry in block["rows"]
        ] + [[
            "Celkem",
            *(("—", "—") if old_total is None else (cz_number(old_total, 0), cz_number(100, 1))),
            _count(block["new_total"]),
            cz_number(100, 1),
        ]],
        "split": {
            "columns": [(f"{BUILDING_LABELS[code]} (bytů)", "num") for code in present],
            "rows": [
                [item["label"], *(_count(item["cells"].get(code)) for code in present)]
                for item in split
            ],
        } if split else None,
        "new_missing": [label.lower() for label in block.get("new_missing") or []],
    }


def _claim_comparison(claims, blocks):
    old = f"Sčítání {REFERENCE_DATE_2011[:4]}"
    for block in blocks:
        for entry in block.get("by_building_type") or []:
            for building, cell in entry["cells"].items():
                claims.add(
                    f"{old}: {block['title']} – {entry['label']} ({building})", cell, block["unit"]
                )
        if block["old_total"]["ids"]:
            claims.add(f"{old}: {block['title']} – celkem", block["old_total"], block["unit"])
    for block in blocks:
        for entry in block["rows"]:
            claims.add(f"{old}: {block['title']} – {entry['label']}", entry["old"], block["unit"])


def census_composition(context, slug) -> dict | None:
    """Values for the template, or ``None`` when the run has no usable census block.

    Claims are registered in the order in which the page shows the values.
    """
    data = census_household_dwelling_data(context)
    if data["status"] != "available":
        return None
    blocks, claims = data["blocks"], _Claims(context, slug)
    available = [block for block in blocks.values() if _available(block)]
    page = {
        "anchor": SECTION_ANCHOR,
        "export": CSV_PATH,
        "census": census_day(available[0]["reference_date"]),
        "old_year": REFERENCE_DATE_2011[:4],
        **_households(claims, blocks["households"]),
        "sizes": _sizes(claims, blocks["sizes"]),
        "hierarchy": _hierarchy(claims, data),
        "children": _children(claims, data),
        "tenure": _tenure_sentence(blocks),
        "dwellings": [
            _dwellings(claims, blocks[key]) for key in DWELLING_BLOCKS if _available(blocks[key])
        ],
        "comparison": [_comparison(block) for block in data["comparison_2011"]],
        "withheld": [
            {"title": block["title"], "reason": block["reason"]}
            for block in blocks.values()
            if not _available(block)
        ],
    }
    _claim_comparison(claims, data["comparison_2011"])
    return {**page, "evidence_ids": claims.evidence_ids}


def build_census_composition_section(context, slug):
    page = census_composition(context, slug)
    return render_body("housing_census.html", **page) if page else ""
