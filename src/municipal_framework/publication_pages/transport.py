"""The transport page of a composed website; its text is in ``templates/transport.html``."""

from __future__ import annotations

from datetime import date
from functools import partial

from markupsafe import Markup

from municipal_framework import (
    chart_components,
    transport_publication,
)
from municipal_framework.publication_common import (
    DOMAIN_PAGES,
    PublicationContext,
    transport_publication_data,
)
from municipal_framework.publication_parts import domain_page
from municipal_framework.publication_render import cz_number

SECTION = "Spojení veřejnou dopravou podle jízdních řádů"
DAY_TYPES = ("working", "sunday")


def _cz_day(text):
    try:
        day = date.fromisoformat(str(text))
    except ValueError:
        return str(text or "")
    weekdays = ("pondělí", "úterý", "středa", "čtvrtek", "pátek", "sobota", "neděle")
    return f"{weekdays[day.weekday()]} {day.day}. {day.month}. {day.year}"


def _cz_date(text):
    try:
        day = date.fromisoformat(str(text))
    except ValueError:
        return str(text or "")
    return f"{day.day}. {day.month}. {day.year}"


def _transport_value(context, label, cell, metric):
    """Text of a cell; its value is registered as a claim of the page."""
    if cell["value"] is None:
        return "—"
    if metric in {"first_departure", "last_departure"}:
        shown, unit = transport_publication.hhmm(cell["value"]), "minut od půlnoci"
    elif metric == "shortest_minutes":
        shown, unit = transport_publication.duration(cell["value"]), "minut"
    else:
        shown, unit = cz_number(cell["value"], 0), "spojení"
    if cell["ids"]:
        context.add_claim(
            DOMAIN_PAGES["transport"][0],
            SECTION,
            label,
            evidence_ids=cell["ids"],
            value=cell["value"],
            unit=unit,
            status=cell["status"],
        )
    return shown


TRANSPORT_COLUMNS = (
    ("connections", "Kolikrát denně"),
    ("direct", "Bez přestupu"),
    ("shortest_minutes", "Nejrychleji"),
    ("near_fastest", "Nejvýš o 10 min déle"),
    ("slower", "O 10–30 min déle"),
    ("much_slower", "O víc než 30 min déle"),
    ("first_departure", "První odjezd"),
    ("last_departure", "Poslední odjezd"),
)
TRANSPORT_BANDS = (
    ("near_fastest", "near", "podobně rychle jako nejrychlejší (nejvýš o 10 minut déle)",
     "podobně rychle"),
    ("slower", "slower", "o 10 až 30 minut déle", "o 10–30 min déle"),
    ("much_slower", "much", "o víc než 30 minut déle", "o víc než 30 min déle"),
)


def _transport_bars(items):
    """One bar per row: its length is the number of journeys, its parts their duration.

    Every number is also in the exact table; the bar itself is hidden from screen readers.
    """
    totals = [row["cells"]["connections"]["value"] or 0 for _label, row in items if row]
    if not max(totals, default=0):
        return ""
    domain = chart_components.bar_domain(totals)
    rows = []
    for label, row in items:
        note = transport_publication.row_note(row)
        cells = row["cells"] if row else {}
        total = cells["connections"]["value"] if cells else None
        if not total:
            rows.append(
                chart_components.bar_row(label, "", note or "údaj není k dispozici", muted=True)
            )
            continue
        marks, words, start = [], [], 0
        for metric, kind, _text, short in TRANSPORT_BANDS:
            value = cells[metric]["value"]
            if value:
                marks.append((start, start + value, kind))
                words.append(f"{cz_number(value, 0)}× {short}")
                start += value
        fastest = transport_publication.duration(cells["shortest_minutes"]["value"])
        rows.append(
            chart_components.bar_row(
                label,
                chart_components.bar_line(marks, f"{cz_number(total, 0)}× denně", domain),
                "; ".join(
                    text for text in (f"nejrychleji {fastest}", ", ".join(words), note) if text
                ),
            )
        )
    legend = [(kind, text) for _metric, kind, text, _short in TRANSPORT_BANDS]
    return Markup(chart_components.bar_legend(legend) + chart_components.bar_list(rows, 10))


def _transport_day_label(day_type, day):
    label, text = transport_publication.DAY_LABELS[day_type], _cz_day(day)
    return text if text.startswith(label) else f"{label} {text}"


def _transport_rows(context, items):
    """Table rows of ``(row label, connection row or None)`` items."""
    rows = []
    for label, row in items:
        note = transport_publication.row_note(row)
        cells = [f"{label} – {note}" if note else label]
        for metric, column in TRANSPORT_COLUMNS:
            cell = row["cells"][metric] if row else {"value": None, "ids": []}
            cells.append(_transport_value(context, f"{label} – {column.lower()}", cell, metric))
        rows.append(cells)
    return rows


def _day_opening(value, data, day_type):
    """Numbers of the opening sentence for one day; ``None`` leaves the day out."""
    destination, part = data["destinations"][0], data["main_part"]
    row = transport_publication.find_leading(data, day_type, "to", destination["code"])
    day = data["days"].get(day_type)
    item = {
        "day_type": day_type,
        "day": _cz_day(day) if day_type == "working" else _cz_date(day),
        "total": None,
        "fastest": None,
    }
    if not row or row["cells"]["connections"]["value"] is None:
        if not part:
            return None
        reason = transport_publication.row_note(row) or "údaj není k dispozici"
        return {**item, "reason": reason}
    label = (
        (f"z části {part['name']} " if part else "")
        + f"do {destination['name']} – {transport_publication.DAY_LABELS[day_type]}"
    )
    cells = row["cells"]
    item["total"] = value(f"Cesty {label}", cells["connections"], "connections")
    if cells["shortest_minutes"]["value"] is not None:
        item["fastest"] = value(
            f"Nejrychlejší cesta {label}", cells["shortest_minutes"], "shortest_minutes"
        )
        item["near"] = value(
            f"Podobně rychlé cesty {label}", cells["near_fastest"], "near_fastest"
        )
    return {**item, "incomplete": transport_publication.incomplete_sentence(row)}


def _opening(context, data):
    value = partial(_transport_value, context)
    items = [_day_opening(value, data, day_type) for day_type in DAY_TYPES]
    shown, repeated = [], False
    for item in items:
        if item:
            shown.append({**item, "repeated": repeated})
            repeated = repeated or item["total"] is not None
    return shown


def _day_block(context, data, day_type, items, *, bars):
    return {
        "label": transport_publication.DAY_LABELS[day_type],
        "day": _transport_day_label(day_type, data["days"].get(day_type)),
        "rows": _transport_rows(context, items),
        "bars": _transport_bars(items) if bars else None,
    }


def _towns(context, data):
    """Journeys to and from the surrounding towns by day and direction."""
    blocks = []
    for day_type in DAY_TYPES:
        for direction in ("to", "from"):
            items = []
            for destination in data["destinations"]:
                role = transport_publication.ROLE_LABELS.get(destination["role"], "")
                name = f"{destination['name']} ({role})" if role else destination["name"]
                row = transport_publication.find_leading(
                    data, day_type, direction, destination["code"]
                )
                items.append((name, row))
            block = _day_block(context, data, day_type, items, bars=direction == "to")
            blocks.append({**block, "direction": direction})
    return blocks


def _parts(context, data):
    """Journeys from each municipality part; bars only for the first destination."""
    parts = sorted(
        {
            (row["origin_code"], row["origin_name"])
            for row in data["rows"]
            if row["origin_type"] == "part"
        },
        key=lambda item: item[1],
    )
    blocks = []
    for index, destination in enumerate(data["destinations"] if parts else []):
        for day_type in DAY_TYPES:
            items = [
                (
                    name,
                    transport_publication.find(
                        data, day_type, "to", "part", code, destination["code"]
                    ),
                )
                for code, name in parts
            ]
            block = _day_block(context, data, day_type, items, bars=index == 0)
            blocks.append({**block, "destination": destination["name"]})
    return blocks


def _gaps(data):
    """What the counts leave out."""
    invalid = {
        line
        for item in data["coverage"].values()
        for line in item.get("bus_lines_not_valid_on_day") or []
    }
    return {
        "invalid_lines": len(invalid),
        "excluded_journeys": data.get("excluded_journeys"),
        "rail_missing": data["rail_status"] != "available",
        "unmatched_names": data["stations_with_unmatched_names"],
        "stations": data["stations_not_assigned"],
        "stops_without_part": data["stops_without_part"],
    }


def transport_page(context: PublicationContext) -> dict:
    """Values of the page and the variants of its statements, without HTML."""
    data = transport_publication_data(context)
    if data.get("status") != "available" or not data["destinations"]:
        return {"available": False}
    part = data["main_part"]
    times = {"first_departure", "last_departure", "shortest_minutes"}
    return {
        "available": True,
        "section": SECTION,
        "anchor": transport_publication.SECTION_ANCHOR,
        "main_part": part["name"] if part else None,
        "destination": data["destinations"][0]["name"],
        "columns": [
            (label, "text" if metric in times else "num") for metric, label in TRANSPORT_COLUMNS
        ],
        "opening": _opening(context, data),
        "towns": _towns(context, data),
        "parts": _parts(context, data),
        "explain_part_counts": not part and transport_publication.part_exceeds_municipality(data),
        "gaps": _gaps(data),
        "export_date": _cz_date(data.get("export_date")),
    }


def build_transport_page(context: PublicationContext):
    data = transport_page(context)
    summary = "Kolik spojů autobusem a vlakem jede z obce a jejích částí do okolních měst."
    if not data["available"]:
        summary = DOMAIN_PAGES["transport"][1]
    return domain_page(context, "transport", "transport.html", summary, **data)
