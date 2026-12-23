"""Shared components extracted from edition."""

# ruff: noqa: E501

from __future__ import annotations

import csv
import html
import json
import re
from pathlib import Path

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


def md_html(markdown: str) -> str:
    text = TERM.sub(
        lambda m: f"[{m.group(2) or m.group(1)}]({GLOSSARY_PAGE}#pojem-{m.group(1)})", markdown
    )
    return term_class("\n".join(f"<p>{_inline(p)}</p>" for p in paragraphs(text)))


def inline(text: str) -> str:
    text = TERM.sub(
        lambda m: f"[{m.group(2) or m.group(1)}]({GLOSSARY_PAGE}#pojem-{m.group(1)})", text
    )
    return term_class(_inline(" ".join(re.split(r"[ \t\r\n]+", text.strip()))))


def table_html(caption: str, columns: list, rows: list, ident: str = "") -> str:
    """Render an accessible data table with a locally scrollable wrapper.

    Numeric cells stay on one line; numeric headers may wrap at word boundaries. The
    wrapper is keyboard-focusable and named for assistive technology, and a visible
    hint explains horizontal scrolling without relying on JavaScript.
    """
    head = "".join(
        f'<th scope="col"{" class=\"num-head\"" if kind == "num" else ""}'
        f">{html.escape(name)}</th>"
        for name, kind in columns
    )
    body = []
    for row in rows:
        cells = []
        for i, (cell, (_, kind)) in enumerate(zip(row, columns, strict=True)):
            if kind == "num":
                cls = ' class="num"'
                text = _inline(str(cell))
            else:
                cls = ' class="text-cell"'
                text = f'<span class="cell-text">{_inline(str(cell))}</span>'
            cells.append(f'<th scope="row"{cls}>{text}</th>' if i == 0 else f"<td{cls}>{text}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    attr = f' id="{ident}"' if ident else ""
    wide = len(columns) >= 6
    wrap_class = "table-wrap wide-wrap" if wide else "table-wrap"
    return (
        '<p class="table-hint">Širší tabulku lze posouvat vodorovně (klávesy ← →).</p>'
        f'<div class="{wrap_class}" tabindex="0" role="region" '
        f'aria-label="{html.escape(caption)} – posuvná tabulka">'
        f"<table{attr}><caption>{html.escape(caption)}</caption>"
        f"<thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table></div>"
    )


def table_md(caption: str, columns: list, rows: list) -> str:
    marks = ["---:" if kind == "num" else "---" for _, kind in columns]
    lines = [
        f"*{caption}*",
        "",
        "| " + " | ".join(n for n, _ in columns) + " |",
        "| " + " | ".join(marks) + " |",
    ]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


def write_table_csv(out: Path, name: str, columns: list, rows: list) -> str:
    path = out / "data" / f"{name}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow([n for n, _ in columns])
        writer.writerows(rows)
    return f"data/{name}.csv"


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
    """Render one edition page; ``footer_note`` is trusted HTML replacing the draft notice."""
    items = []
    if footer_note is None:
        footer_note = (
            "Toto je pracovní verze k připomínkám, nikoli oficiální dokument obce "
            f"{html.escape(municipality)}."
        )
    brand_subtitle = html.escape(subtitle)
    if edition_label:
        brand_subtitle += f" · {html.escape(edition_label)}"
    for slug, number, label, proposal in nav:
        cur = ' aria-current="page"' if slug == current else ""
        cls = ' class="proposal"' if proposal else ""
        prefix = f"{number}. " if number is not None else ""
        items.append(f'<li{cls}><a href="{slug}.html"{cur}>{prefix}{html.escape(label)}</a></li>')
    tags = "".join(f'\n<script src="{src}" defer></script>' for src in scripts)
    body_attr = f' class="{html.escape(body_class)}"' if body_class else ""
    print_navigation = (
        '<p class="links"><a class="print-link" href="tisk.html">Verze k tisku</a></p>'
        if print_link else ""
    )
    sections = f'<nav class="sections" aria-label="Oddíly vydání"><ol>{"".join(items)}</ol></nav>'
    if navigation_html is not None:
        sections = navigation_html
    if compact_navigation:
        sections = (
            '<details class="site-navigation"><summary>Všechny oddíly</summary>'
            + sections + "</details>"
        )
    return f"""<!DOCTYPE html>
<html lang="cs">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)} – {html.escape(publication_title)}</title>
<link rel="stylesheet" href="styles.css">{tags}
</head>
<body{body_attr}>
<a class="skip" href="#obsah">Přeskočit na obsah</a>
<header class="site"><div class="site-inner">
<a class="name" href="index.html"><span class="brand-mark" aria-hidden="true"><svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/></svg></span><span class="brand-text"><span class="brand-title">{html.escape(publication_title)}</span><span class="brand-sub">{brand_subtitle}</span></span></a>
{print_navigation}
</div></header>
{sections}
<main id="obsah">
{body}
</main>
<footer><div class="footer-inner"><p>{identity}</p><p>Zdroje, podmínky užití a postup ověření:
<a href="zdroje-metodika-a-omezeni.html">{html.escape(method_label)}</a>.
{footer_note}</p></div></footer>{body_end_html}
</body>
</html>
"""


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
