"""The commuting page of a composed website; its text is in ``templates/commuting.html``."""

from __future__ import annotations

from datetime import date
from functools import partial

from markupsafe import Markup

from municipal_framework import commuting_publication
from municipal_framework.publication_common import (
    DOMAIN_PAGES,
    PublicationContext,
    _scope_box,
    commuting_publication_data,
)
from municipal_framework.publication_parts import render_body
from municipal_framework.publication_release import cz_date
from municipal_framework.publication_render import cz_number

PURPOSES = (
    ("work", "do zaměstnání"),
    ("school", "do školy"),
    ("total", "celkem"),
    ("daily", "z toho denně"),
)


def _value(context, section, label, cell):
    """Return the value of a cell and register it as a claim of the page."""
    if cell["value"] is not None and cell["ids"]:
        aggregate = len(cell["ids"]) > 1
        context.add_claim(
            DOMAIN_PAGES["commuting"][0],
            section,
            label,
            evidence_ids=cell["ids"],
            value=cell["value"],
            unit="osob",
            status=cell["status"],
            kind="commuting_aggregate" if aggregate else "finding_value",
            numeric_check=not aggregate,
        )
    return cell["value"]


def _row(value, label, cells, *, signed=False):
    values = [value(f"{label} – {name}", cells[key]) for key, name in PURPOSES]
    return [label] + ["—" if v is None else cz_number(v, 0, signed=signed) for v in values]


def _pair(value, first, second):
    """Two values that a sentence states together, or neither."""
    if any(cell["value"] is None for _label, cell in (first, second)):
        return None, None
    return value(*first), value(*second)


def _balance_kind(balance):
    if not balance:
        return "even"
    return "more_arrive" if balance > 0 else "more_leave"


def _flow(value, items, rest):
    """Bars and table rows of the most frequent municipalities in one direction."""
    bars, rows = [], []
    for item in items[: commuting_publication.TOP_FLOWS]:
        name, district = item["name"], item["district"]
        label = f"{name} ({district})" if district and district != name else name
        total = item["cells"]["total"]["value"]
        if total is not None:
            bars.append((label, total, cz_number(total, 0), "", "main"))
        rows.append(_row(value, label, item["cells"]))
    if rest["count"]:
        label = f"Ostatní obce ({cz_number(rest['count'], 0)})"
        rows.append(_row(value, label, rest["cells"]))
    return {"bars": bars, "rows": rows}


def commuting_page(context: PublicationContext) -> dict:
    """Values of the page and the variants of its statements, without HTML."""
    data = commuting_publication_data(context)
    if data.get("status") != "available":
        return {"available": False}
    day = date.fromisoformat(data["census_date"])
    section = f"Dojížďka do práce a do školy při sčítání {day.year}"
    value = partial(_value, context, section)
    outbound, inbound, net = data["outbound"], data["inbound"], data["net"]
    leaving = outbound["other_municipality"]
    in_town = commuting_publication._sum(
        [outbound["at_home"]["total"], outbound["within_municipality"]["total"]]
    )
    residents = value("Zaměstnaní, žáci a studenti s bydlištěm v obci", outbound["all"]["total"])
    local, leaving_total = _pair(
        value,
        ("Pracující nebo studující přímo v obci", in_town),
        ("Vyjíždějící do jiných obcí", leaving["total"]),
    )
    arriving, balance = _pair(
        value,
        ("Přijíždějící z jiných obcí", inbound["total"]),
        ("Saldo dojížďky mezi obcemi", net["total"]),
    )
    return {
        "available": True,
        "section": section,
        "census_day": cz_date(data["census_date"]),
        "census_year": day.year,
        "residents": residents,
        "local": local,
        "leaving": leaving_total,
        "arriving": arriving,
        "balance": balance,
        "balance_kind": _balance_kind(balance),
        "places": [
            _row(value, label, outbound[key]) for key, label in commuting_publication.CATEGORIES
        ],
        "directions": [
            _row(value, "Odjíždějí do jiných obcí", leaving),
            _row(value, "Přijíždějí z jiných obcí", inbound),
            _row(value, "Saldo (příjezdy minus odjezdy)", net, signed=True),
        ],
        "outbound": _flow(value, data["flows"]["outbound"], data["rest"]["outbound"]),
        "inbound": _flow(value, data["flows"]["inbound"], data["rest"]["inbound"]),
        "reconciled": data["reconciled"],
    }


def build_commuting_page(context: PublicationContext):
    slug, title = DOMAIN_PAGES["commuting"]
    data = commuting_page(context)
    body = render_body(
        "commuting.html",
        title=title,
        scope=Markup(_scope_box(context, "commuting")),
        anchor=commuting_publication.SECTION_ANCHOR,
        **data,
    )
    summary = "Kam obyvatelé dojíždějí do práce a do školy a kolik lidí do obce přijíždí."
    return {
        "slug": slug,
        "title": title,
        "body": body,
        "summary": summary if data["available"] else title,
    }
