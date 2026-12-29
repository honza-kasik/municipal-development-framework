"""The commuting page of a composed website."""

# ruff: noqa: E501

from __future__ import annotations

import html

from municipal_framework import (
    chart_components,
    commuting_publication,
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
    commuting_publication_data,
    table_html,
)
from municipal_framework.publication_render import cz_number

COMMUTING_PURPOSE_COLUMNS = (
    ("work", "Do zaměstnání"),
    ("school", "Do školy"),
    ("total", "Celkem"),
    ("daily", "Z toho denně"),
)


def _commuting_claim(context, slug, section, label, cell):
    if cell["value"] is None or not cell["ids"]:
        return
    aggregate = len(cell["ids"]) > 1
    context.add_claim(
        slug, section, label, evidence_ids=cell["ids"], value=cell["value"], unit="osob",
        status=cell["status"], kind="commuting_aggregate" if aggregate else "finding_value",
        numeric_check=not aggregate,
    )


def _commuting_row(context, slug, section, label, cells, *, signed=False):
    row = [label]
    for purpose, column in COMMUTING_PURPOSE_COLUMNS:
        cell = cells[purpose]
        if cell["value"] is None:
            row.append("—")
            continue
        row.append(cz_number(cell["value"], 0, signed=signed))
        _commuting_claim(context, slug, section, f"{label} – {column.lower()}", cell)
    return row


def _commuting_flow_block(context, slug, section, data, direction):
    items = data["flows"][direction]
    if not items:
        return ""
    top = items[: commuting_publication.TOP_FLOWS]
    if direction == "outbound":
        heading = "Kam obyvatelé nejčastěji vyjíždějí"
        caption = "Obyvatelé obce pracující nebo studující v jiné obci, nejčastější cíle"
        first = "Obec, kam vyjíždějí"
    else:
        heading = "Odkud lidé do obce nejčastěji přijíždějí"
        caption = "Lidé z jiných obcí pracující nebo studující v obci, nejčastější obce bydliště"
        first = "Obec bydliště"
    bars, rows = [], []
    for item in top:
        total = item["cells"]["total"]["value"]
        label = item["name"] + (f" ({item['district']})" if item["district"] and item["district"] != item["name"] else "")
        if total is not None:
            bars.append((label, total, cz_number(total, 0), "", "main"))
        rows.append(_commuting_row(context, slug, section, label, item["cells"]))
    rest = data["rest"][direction]
    if rest["count"]:
        rows.append(
            _commuting_row(
                context, slug, section, f"Ostatní obce ({cz_number(rest['count'], 0)})", rest["cells"]
            )
        )
    columns = [(first, "text")] + [(column, "num") for _purpose, column in COMMUTING_PURPOSE_COLUMNS]
    return (
        f"<h3>{heading}</h3>"
        + chart_components.amount_chart(
            f"{html.escape(caption)} (zaměstnaní, žáci a studenti celkem)", bars
        )
        + _exact_values(table_html(caption, columns, rows), "Zobrazit přesné počty")
    )


def build_commuting_page(context: PublicationContext):
    slug, title = DOMAIN_PAGES["commuting"]
    data = commuting_publication_data(context)
    body = [f"<h1>{html.escape(title)}</h1>", _scope_box(context, "commuting")]
    if data.get("status") != "available":
        body.append(
            _unavailable_note("Ověřená data o dojížďce nejsou v této edici k dispozici.")
        )
        return {"slug": slug, "title": title, "body": "".join(body), "summary": title}
    section = "Dojížďka do práce a do školy při sčítání 2021"
    outbound, inbound, net = data["outbound"], data["inbound"], data["net"]
    content = []
    total = outbound["all"]["total"]
    local = commuting_publication._sum(
        [outbound["at_home"]["total"], outbound["within_municipality"]["total"]]
    )
    leaving = outbound["other_municipality"]["total"]
    arriving = inbound["total"]
    balance = net["total"]
    intro = []
    if total["value"] is not None:
        _commuting_claim(context, slug, section, "Zaměstnaní, žáci a studenti s bydlištěm v obci", total)
        intro.append(
            f"Při sčítání 26. 3. 2021 bydlelo v obci <strong>{cz_number(total['value'], 0)}</strong> "
            "zaměstnaných, žáků a studentů."
        )
    if local["value"] is not None and leaving["value"] is not None:
        _commuting_claim(context, slug, section, "Pracující nebo studující přímo v obci", local)
        _commuting_claim(context, slug, section, "Vyjíždějící do jiných obcí", leaving)
        intro.append(
            f"{cz_number(local['value'], 0)} z nich pracovalo nebo studovalo přímo v obci "
            f"a {cz_number(leaving['value'], 0)} vyjíždělo do jiné obce v Česku."
        )
    if arriving["value"] is not None and balance["value"] is not None:
        _commuting_claim(context, slug, section, "Přijíždějící z jiných obcí", arriving)
        _commuting_claim(context, slug, section, "Saldo dojížďky mezi obcemi", balance)
        if balance["value"] > 0:
            verdict = (
                "Do obce tedy přijíždělo víc lidí, než z ní odjíždělo: obec je pro okolí "
                "spíš místem práce a škol."
            )
        elif balance["value"] < 0:
            verdict = (
                "Z obce tedy odjíždělo víc lidí, než do ní přijíždělo: část obyvatel "
                "pracuje nebo studuje jinde."
            )
        else:
            verdict = "Příjezdy a odjezdy byly vyrovnané."
        intro.append(
            f"Naopak <strong>{cz_number(arriving['value'], 0)}</strong> lidí z jiných obcí do obce "
            f"dojíždělo (saldo {cz_number(balance['value'], 0, signed=True)}). {verdict}"
        )
    if intro:
        content.append("<p>" + " ".join(intro) + "</p>")
    # Where residents work or study.
    columns = [("Kde pracují nebo studují", "text")] + [
        (column, "num") for _purpose, column in COMMUTING_PURPOSE_COLUMNS
    ]
    rows = [
        _commuting_row(context, slug, section, label, outbound[key])
        for key, label in commuting_publication.CATEGORIES
    ]
    content.append("<h3>Kde obyvatelé pracují a studují</h3>")
    content.append(
        table_html(
            "Zaměstnaní, žáci a studenti s bydlištěm v obci podle místa práce nebo školy",
            columns,
            rows,
        )
    )
    content.append(
        _method_note(
            "„Z toho denně“ jsou lidé, kteří uvedli, že do práce nebo školy jezdí denně. "
            "U práce z domova, bez stálého pracoviště a u nezjištěného místa sčítání denní "
            "dojížďku neuvádí, proto je tam pomlčka."
        )
    )
    # Balance.
    content.append("<h3>Příjezdy a odjezdy</h3>")
    content.append(
        table_html(
            "Dojížďka mezi obcí a jinými obcemi v Česku",
            [("Směr", "text")] + [(column, "num") for _purpose, column in COMMUTING_PURPOSE_COLUMNS],
            [
                _commuting_row(context, slug, section, "Odjíždějí do jiných obcí", outbound["other_municipality"]),
                _commuting_row(context, slug, section, "Přijíždějí z jiných obcí", inbound),
                _commuting_row(context, slug, section, "Saldo (příjezdy minus odjezdy)", net, signed=True),
            ],
        )
    )
    content.append(_commuting_flow_block(context, slug, section, data, "outbound"))
    content.append(_commuting_flow_block(context, slug, section, data, "inbound"))
    content.append(
        _caveat_box(
            "Údaje platí k 26. 3. 2021 a mohly je ovlivnit pandemická opatření. Počítají lidi "
            "podle bydliště, ne pracovní místa ani místa ve školách. Lidé, kteří bydlí v "
            "zahraničí a do obce dojíždějí, ve sčítání nejsou. Dojížďka sama nevysvětluje, "
            "proč se lidé stěhují."
        )
    )
    note = (
        "Zdroj: Český statistický úřad, Sčítání lidu, domů a bytů 2021, otevřená data "
        "„Dojížďka mezi obcemi“."
    )
    if data["reconciled"]:
        note += " Součty souhlasí s tabulkou sčítání podle místa pracoviště a školy."
    else:
        note += " Součty se nepodařilo ověřit proti tabulce sčítání podle místa pracoviště a školy."
    content.append(_method_note(note))
    body.append(_section(section, "".join(content), commuting_publication.SECTION_ANCHOR))
    return {
        "slug": slug,
        "title": title,
        "body": "".join(body),
        "summary": "Kam obyvatelé dojíždějí do práce a do školy a kolik lidí do obce přijíždí.",
    }
