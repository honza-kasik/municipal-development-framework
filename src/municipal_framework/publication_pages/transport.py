"""The transport page of a composed website."""

# ruff: noqa: E501

from __future__ import annotations

import html
from datetime import date

from municipal_framework import (
    chart_components,
    transport_publication,
)
from municipal_framework.publication_common import (
    DOMAIN_PAGES,
    PublicationContext,
    _caveat_box,
    _exact_values,
    _method_note,
    _scope_box,
    _section,
    _unavailable_note,
    table_html,
    transport_publication_data,
)
from municipal_framework.publication_render import cz_number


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


def _transport_value(context, slug, section, label, cell, metric):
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
            slug, section, label, evidence_ids=cell["ids"], value=cell["value"], unit=unit,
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
                "; ".join(part for part in (f"nejrychleji {fastest}", ", ".join(words), note) if part),
            )
        )
    legend = [(kind, text) for _metric, kind, text, _short in TRANSPORT_BANDS]
    return chart_components.bar_legend(legend) + chart_components.bar_list(rows, 10)


def _transport_day_label(label, day):
    text = _cz_day(day)
    return text if text.startswith(label) else f"{label} {text}"


def _transport_table(context, slug, section, data, caption, first_column, items):
    """items: (row label, connection row or None)."""
    columns = [(first_column, "text")] + [
        (label, "text" if metric in {"first_departure", "last_departure", "shortest_minutes"}
         else "num")
        for metric, label in TRANSPORT_COLUMNS
    ]
    rows = []
    for label, row in items:
        note = transport_publication.row_note(row)
        cells = [f"{label} – {note}" if note else label]
        for metric, column in TRANSPORT_COLUMNS:
            cell = row["cells"][metric] if row else {"value": None, "ids": []}
            cells.append(
                _transport_value(context, slug, section, f"{label} – {column.lower()}", cell,
                                 metric)
            )
        rows.append(cells)
    return table_html(caption, columns, rows)


def build_transport_page(context: PublicationContext):
    slug, title = DOMAIN_PAGES["transport"]
    data = transport_publication_data(context)
    body = [f"<h1>{html.escape(title)}</h1>", _scope_box(context, "transport")]
    if data.get("status") != "available" or not data["destinations"]:
        body.append(
            _unavailable_note("Ověřená data o spojích veřejné dopravy nejsou v této edici k dispozici.")
        )
        return {"slug": slug, "title": title, "body": "".join(body), "summary": title}
    section = "Spojení veřejnou dopravou podle jízdních řádů"
    days = data["days"]
    content = []
    first = data["destinations"][0]
    part = data["main_part"]
    origin = f"z části {part['name']}" if part else "z obce"
    sentences = []
    for day_type, opening in (
        ("working", f"Ve všední den ({_cz_day(days.get('working'))})"),
        ("sunday", f"V neděli {_cz_date(days.get('sunday'))}"),
    ):
        head = transport_publication.find_leading(data, day_type, "to", first["code"])
        if not head or head["cells"]["connections"]["value"] is None:
            if part:
                note = transport_publication.row_note(head) or "údaj není k dispozici"
                sentences.append(
                    f"{opening}: počet cest {html.escape(origin)} do obce "
                    f"{html.escape(first['name'])} neuvádíme ({note})."
                )
            continue
        cells = head["cells"]
        label = (
            (f"{origin} " if part else "")
            + f"do {first['name']} – {transport_publication.DAY_LABELS[day_type]}"
        )
        total = _transport_value(
            context, slug, section, f"Cesty {label}", cells["connections"], "connections"
        )
        sentence = (
            f"{opening} je to <strong>{total}krát</strong>."
            if any("můžete vyrazit" in item for item in sentences)
            else f"{opening} můžete vyrazit autobusem nebo vlakem {html.escape(origin)} do obce "
            f"{html.escape(first['name'])} <strong>{total}krát</strong>."
        )
        if cells["shortest_minutes"]["value"] is not None:
            fastest = _transport_value(
                context, slug, section, f"Nejrychlejší cesta {label}",
                cells["shortest_minutes"], "shortest_minutes",
            )
            near = _transport_value(
                context, slug, section, f"Podobně rychlé cesty {label}",
                cells["near_fastest"], "near_fastest",
            )
            sentence += (
                f" Nejrychlejší cesta trvá {fastest}, podobně rychlých (nejvýš o 10 minut "
                f"delších) je včetně ní {near}."
            )
        sentence += transport_publication.incomplete_sentence(head)
        sentences.append(sentence)
    if sentences:
        content.append(f"<p>{' '.join(sentences)}</p>")
    if part and any("krát</strong>" in item for item in sentences):
        content.append(
            f"<p>Tato čísla platí pro největší část obce ({html.escape(part['name'])}). "
            "Srovnání všech částí je níže na stránce.</p>"
        )
    content.append(
        "<p>Počítáme, kolikrát za den můžete vyrazit a dojet do cíle přímo nebo s jedním "
        "přestupem. Ne každá cesta je ale stejně dobrá. Čím delší je pruh, tím víckrát se dá "
        "vyrazit. Barvy ukazují, o kolik déle cesta trvá než ta nejrychlejší toho dne, i s "
        "čekáním na přestup.</p>"
    )
    for day_type in ("working", "sunday"):
        label = transport_publication.DAY_LABELS[day_type]
        for direction, heading, first_column in (
            ("to", f"{origin[0].upper()}{origin[1:]} do okolních měst", "Cíl"),
            ("from", "Z okolních měst zpět do "
             + (f"části {part['name']}" if part else "obce"), "Odkud"),
        ):
            items = []
            for destination in data["destinations"]:
                role = transport_publication.ROLE_LABELS.get(destination["role"], "")
                items.append((
                    f"{destination['name']} ({role})" if role else destination["name"],
                    transport_publication.find_leading(
                        data, day_type, direction, destination["code"]
                    ),
                ))
            caption = f"{heading} – {_transport_day_label(label, days.get(day_type))}"
            block = _transport_table(context, slug, section, data, caption, first_column, items)
            if direction == "to":
                content.append(f"<h3>{html.escape(heading)} ({label})</h3>")
                content.append(_transport_bars(items))
                content.append(_exact_values(block, "Zobrazit přesné údaje a odjezdy"))
            else:
                content.append(_exact_values(block, f"{html.escape(heading)} ({label})"))
    # Municipality parts.
    parts = sorted(
        {(row["origin_code"], row["origin_name"]) for row in data["rows"]
         if row["origin_type"] == "part"},
        key=lambda item: item[1],
    )
    if parts:
        content.append(f"<h3>Z jednotlivých částí obce do obce {html.escape(first['name'])}</h3>")
        content.append(
            "<p>Počítáme jen zastávky a stanice, které leží přímo v dané části obce. "
            "Poznámku „neúplné údaje“ má část, u které některou stanici nebo zastávku nejde "
            "přiřadit a počet by se s ní změnil.</p>"
        )
        if not part and transport_publication.part_exceeds_municipality(data):
            content.append(
                "<p>Část obce může mít víc cest než celá obec. Není to chyba: když z jedné "
                "zastávky jede autobus v 8:00 a z jiné v 8:10 a oba dojedou ve stejnou dobu, za "
                "celou obec počítáme jen ten pozdější.</p>"
            )
        for day_type in ("working", "sunday"):
            label = transport_publication.DAY_LABELS[day_type]
            caption = f"Z částí obce do obce {first['name']} – {_transport_day_label(label, days.get(day_type))}"
            items = [
                (name, transport_publication.find(data, day_type, "to", "part", code, first["code"]))
                for code, name in parts
            ]
            block = _transport_table(context, slug, section, data, caption, "Část obce", items)
            content.append(f"<h4>{html.escape(_transport_day_label(label, days.get(day_type)))}</h4>")
            content.append(_transport_bars(items))
            content.append(_exact_values(block, "Zobrazit přesné údaje a odjezdy"))
        others = data["destinations"][1:]
        for destination in others:
            for day_type in ("working", "sunday"):
                label = transport_publication.DAY_LABELS[day_type]
                caption = (
                    f"Z částí obce do obce {destination['name']} – "
                    f"{_transport_day_label(label, days.get(day_type))}"
                )
                items = [
                    (name, transport_publication.find(
                        data, day_type, "to", "part", code, destination["code"]))
                    for code, name in parts
                ]
                content.append(_exact_values(
                    _transport_table(context, slug, section, data, caption, "Část obce", items),
                    f"Z částí obce do obce {html.escape(destination['name'])} ({label})",
                ))
    notes = []
    coverage = data["coverage"]
    invalid = sorted({line for item in coverage.values()
                      for line in item.get("bus_lines_not_valid_on_day") or []})
    if invalid:
        notes.append(
            f"{len(invalid)} autobusových linek, které obcí nebo cíli projíždějí, v daný den "
            "nemá platný jízdní řád. Jejich spoje nejsou započítané, počty jsou proto nejmenší "
            "možné."
        )
    if data.get("excluded_journeys"):
        notes.append(
            f"{data['excluded_journeys']} spojů má v jízdním řádu nesouvislé časy a nejsou "
            "započítané."
        )
    if data["rail_status"] != "available":
        notes.append("Jízdní řád železnice nebo seznam stanic nebyl k dispozici, vlaky chybí.")
    if data["stations_with_unmatched_names"]:
        notes.append(
            "Některá zastavení vlaků chybí, protože se název stanice v jízdním řádu neshoduje "
            "s úředním seznamem stanic."
        )
    if data["stations_not_assigned"]:
        notes.append(
            "Tyto stanice s vlaky leží na hranici obcí nebo jejich částí a nejde je "
            "jednoznačně přiřadit: "
            + ", ".join(html.escape(name) for name in data["stations_not_assigned"])
            + ". Údaje, které by se s nimi změnily, označujeme jako neúplné."
        )
    if data["stops_without_part"]:
        notes.append(
            f"{data['stops_without_part']} zastávek v obci nejde přiřadit k části obce. "
            + (
                "Do spojení z jednotlivých částí se nepočítají."
                if part
                else "Do spojení z obce se počítají, do spojení z jednotlivých částí ne."
            )
        )
    content.append(
        _caveat_box(
            "Čísla ukazují, co jede podle jízdního řádu v jeden vybraný všední den a jednu "
            "neděli. Neříkají nic o zpoždění, obsazenosti, ceně jízdenky ani o tom, jak daleko "
            "je to na zastávku. Přestup počítáme nejméně 3 minuty na stejné zastávce a 10 minut "
            "mezi zastávkami a stanicemi jedné obce, bez ohledu na skutečnou docházkovou "
            "vzdálenost. Omezení nástupu a výstupu u dálkových autobusů nejsou zohledněna."
            + (" " + " ".join(notes) if notes else "")
        )
    )
    content.append(
        _method_note(
            "Zdroj: Ministerstvo dopravy, Celostátní informační systém o jízdních řádech (CIS "
            f"JŘ), export ze dne {_cz_date(data.get('export_date'))}: autobusové linky (JDF a NeTEx) a "
            "celostátní jízdní řád železnice (NeTEx) včetně změn. Polohy železničních stanic "
            "z číselníku SR70 Správy železnic. Obec stanice určujeme podle katastrálního "
            "území, části obce podle katastrálních území a adresních míst RÚIAN. Cestu "
            "nepočítáme, když se dá vyrazit později a dojet stejně brzy nebo dřív. Zastávky, "
            "které nejde jednoznačně přiřadit k obci, se nepoužívají."
            + (
                " Data ke stažení obsahují i počty za celou obec. Ty vybírají nejvýhodnější "
                "odjezd z kterékoli zastávky v obci, takže nemusí platit pro žádnou z jejích "
                "částí."
                if part
                else ""
            )
        )
    )
    body.append(_section(section, "".join(content), transport_publication.SECTION_ANCHOR))
    return {
        "slug": slug,
        "title": title,
        "body": "".join(body),
        "summary": "Kolik spojů autobusem a vlakem jede z obce a jejích částí do okolních měst.",
    }
