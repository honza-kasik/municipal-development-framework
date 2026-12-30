"""Shared components extracted from edition."""

# ruff: noqa: E501

from __future__ import annotations

import html
import json
import re

from markupsafe import Markup

from municipal_framework.page_templates import TEMPLATES, part
from municipal_framework.publication_render import _inline

TERM = re.compile(r"\[\[([a-z0-9-]+)(?:\|([^\]]+))?\]\]")

GLOSSARY_PAGE = "zdroje-metodika-a-omezeni.html"


def term_class(html_text: str) -> str:
    return html_text.replace(
        f'<a href="{GLOSSARY_PAGE}#pojem-', f'<a class="term" href="{GLOSSARY_PAGE}#pojem-'
    )


def paragraphs(markdown: str) -> list[str]:
    return [
        # Collapse ASCII whitespace only: str.split() would turn no-break spaces in numbers
        # ("7 906") into ordinary spaces that wrap inside a number.
        " ".join(re.split(r"[ \t\r\n]+", block.strip()))
        for block in re.split(r"\n\s*\n", markdown.strip())
        if block.strip()
    ]


def inline(text: str) -> str:
    text = TERM.sub(
        lambda m: f"[{m.group(2) or m.group(1)}]({GLOSSARY_PAGE}#pojem-{m.group(1)})", text
    )
    return term_class(_inline(" ".join(re.split(r"[ \t\r\n]+", text.strip()))))


def table_html(caption: str, columns: list, rows: list, ident: str = "") -> str:
    """Render a data table; every row has one cell per column."""
    cells = [
        [Markup(_inline(str(cell))) for cell, _column in zip(row, columns, strict=True)]
        for row in rows
    ]
    return part("data_table", caption, columns, cells, ident)


def page(
    nav: list,
    current: str,
    title: str,
    body: str,
    identity: str,
    scripts: tuple = (),
    *,
    publication_title: str,
    subtitle: str,
    edition_label: str | None,
    municipality: str,
    method_label: str = "oddíl 10",
    body_class: str = "",
    compact_navigation: bool = False,
    footer_note: str | None = None,
    print_link: bool = True,
    navigation_html: str | None = None,
    body_end_html: str = "",
) -> str:
    """Render one page with ``templates/base.html``.

    ``body``, ``identity``, ``footer_note``, ``navigation_html`` and ``body_end_html`` are
    trusted HTML; everything else is escaped. ``footer_note`` replaces the draft notice.
    """
    return TEMPLATES.get_template("base.html").render(
        nav=nav,
        current=current,
        title=title,
        body=Markup(body),
        identity=Markup(identity),
        scripts=scripts,
        publication_title=publication_title,
        subtitle=subtitle,
        edition_label=edition_label,
        municipality=municipality,
        method_label=method_label,
        body_class=body_class,
        compact_navigation=compact_navigation,
        footer_note=None if footer_note is None else Markup(footer_note),
        print_link=print_link,
        navigation=None if navigation_html is None else Markup(navigation_html),
        body_end=Markup(body_end_html),
    )


def explorer_html(spec: dict, datasets: dict) -> str:
    data = datasets[spec["dataset"]]
    for key in spec["indicators"]:
        if key not in data["indicators"]:
            raise KeyError(f"{spec['id']}: unknown indicator {key}")
    config = {
        "dataset": spec["dataset"],
        "indicators": spec["indicators"],
        "defaults": spec["defaults"],
    }
    if spec.get("entity_label"):
        config["entityLabel"] = spec["entity_label"]
    if spec.get("max_extra"):
        config["maxExtra"] = spec["max_extra"]
    payload = html.escape(json.dumps(config, ensure_ascii=False, separators=(",", ":")))
    return (
        f'<section class="lvd-explorer" id="{spec["id"]}" data-config="{payload}" '
        f'aria-labelledby="{spec["id"]}-h">'
        f'<h3 id="{spec["id"]}-h">{html.escape(spec["title"])}</h3>'
        f'<p class="lvd-intro">{inline(spec["intro"])}</p>'
        '<p class="lvd-nojs">Interaktivní graf potřebuje JavaScript. Zjištění výše jsou úplná '
        "i bez "
        f'něj; data grafu si můžete stáhnout jako <a href="assets/data/{spec["dataset"]}.json">'
        "JSON</a>.</p></section>"
    )
