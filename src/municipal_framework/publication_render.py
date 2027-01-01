"""Template rendering for the Czech publication.

Templates are Markdown with three placeholder kinds:

* ``{{IND-ID}}`` or ``{{IND-ID|fmt}}`` – an indicator value from ``indicators.json``;
* ``{{table:name}}`` – a table generated from audit tables or registries;
* ``{{figure:name|caption}}`` – an SVG figure with a link to its CSV data.

An unknown placeholder fails the build, so no number can silently go stale.
"""

from __future__ import annotations

import html
import math
import re
from datetime import date

PLACEHOLDER = re.compile(r"\{\{\s*([^{}|]+?)\s*(?:\|\s*([^{}]*?)\s*)?\}\}")
NBSP = " "


def cz_day(value):
    """ISO date as readers write it; a missing or other value stays as it is."""
    try:
        day = date.fromisoformat(value)
    except (TypeError, ValueError):
        return "" if value is None else str(value)
    return f"{day.day}. {day.month}. {day.year}"


def cz_number(value, digits=0, signed=False):
    if value is None:
        return "—"
    number = float(value)
    text = f"{abs(number):,.{digits}f}".replace(",", NBSP).replace(".", ",")
    if number < 0 and round(abs(number), digits) != 0:
        return "−" + text
    if signed and round(number, digits) > 0:
        return "+" + text
    return text


def cz_share(value):
    """Percentage for a sentence or a chart: whole from 10 %, one decimal place below.

    A share that is not zero is never written as 0 %, nor a partial one as 100 %.
    """
    if value is None:
        return "—"
    if value in (0, 100):
        return f"{cz_number(value)}{NBSP}%"
    if value < 0.05:
        return f"méně než 0,1{NBSP}%"
    if value >= 99.95:
        return f"více než 99,9{NBSP}%"
    return f"{cz_number(value, 1 if value < 9.95 or value >= 99.5 else 0)}{NBSP}%"


def half_up(value):
    """Whole number nearest to the value; a half goes away from zero."""
    return int(math.copysign(math.floor(abs(value) + 0.5), value))


def cz_change(value):
    """Whole number of units with its sign; less than half a unit is ``0``."""
    return cz_number(half_up(value), signed=True)


def about(value, tens_from=100):
    """Rounded magnitude for prose: tens from ``tens_from`` up, whole units below."""
    magnitude = abs(value)
    return int(round(magnitude, -1)) if magnitude >= tens_from else half_up(magnitude)


def cz_about(value):
    return cz_number(about(value))


def cz_about_change(value):
    """Rounded change with its sign; a change that rounds to nothing is ``0``."""
    return cz_number(about(value) * (-1 if value < 0 else 1), signed=True)


def cz_about_range(low, high):
    """Two rounded ends of a range; one number when they look the same."""
    low, high = cz_about(low), cz_about(high)
    return low if low == high else f"{low} až {high}"


def cz_period(first, last):
    return f"roky {first}–{last}" if first != last else f"rok {first}"


def cz_exact(value):
    """A number with as few of two decimal places as it needs."""
    digits = next((n for n in (0, 1) if abs(value - round(value, n)) < 1e-9), 2)
    return cz_number(value, digits)


def cz_percent(share):
    """A share of one as a percentage with as few of two decimal places as it needs."""
    return f"{cz_exact(share * 100)} %"


COMPACT_SCALES = ((1e9, "mld."), (1e6, "mil."), (1e3, "tis."))


def cz_compact(value, *, money=False, signed=False):
    """Rounded reader-facing number with a Czech scale word (exact values stay in tables).

    Money is compacted from thousands, other quantities from millions, so counts such
    as ``9 448`` obyvatel stay exact. Three significant digits; the sign is preserved and
    zero stays ``0``.
    """
    if value is None:
        return "—"
    number = float(value)
    magnitude = abs(number)
    threshold = 1e4 if money else 1e6
    for index, (scale, word) in enumerate(COMPACT_SCALES):
        if magnitude < scale or magnitude < threshold:
            continue
        scaled = number / scale
        digits = 0 if abs(scaled) >= 100 else (1 if abs(scaled) >= 10 else 2)
        if round(abs(scaled), digits) >= 1000 and index > 0:
            scale, word = COMPACT_SCALES[index - 1]
            scaled, digits = number / scale, 2
        text = cz_number(scaled, digits, signed=signed)
        if "," in text:
            text = text.rstrip("0").rstrip(",")
        return f"{text}{NBSP}{word}"
    return cz_number(number, 0, signed=signed)


def fmt(value, style: str) -> str:
    styles = {
        "int": (0, False),
        "ints": (0, True),
        "d1": (1, False),
        "d1s": (1, True),
        "d2": (2, False),
        "d2s": (2, True),
    }
    if style == "abs":
        return cz_number(abs(float(value)), 0)
    if style == "abs1":
        return cz_number(abs(float(value)), 1)
    if style not in styles:
        raise ValueError(f"Unknown format {style!r}")
    digits, signed = styles[style]
    return cz_number(value, digits, signed)


# ------------------------------------------------------------------ html


INLINE = (
    (
        re.compile(r"!\[([^\]]*)\]\(([^)]+)\)"),
        r'<figure><img src="\2" alt="\1"><figcaption>\1</figcaption></figure>',
    ),
    (re.compile(r"\[([^\]]+)\]\(([^)]+)\)"), r'<a href="\2">\1</a>'),
    (re.compile(r"\*\*([^*]+)\*\*"), r"<strong>\1</strong>"),
    (re.compile(r"(?<![*\w])\*([^*\n]+)\*(?![*\w])"), r"<em>\1</em>"),
    (re.compile(r"`([^`]+)`"), r"<code>\1</code>"),
)


def _inline(text: str) -> str:
    text = html.escape(text, quote=False)
    for pattern, repl in INLINE:
        text = pattern.sub(repl, text)
    return text


def _slug(text: str) -> str:
    import unicodedata

    base = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", base).strip("-")


def markdown_body(markdown: str, inline_renderer=_inline) -> str:
    """Render restricted Markdown using the supplied inline renderer."""
    out: list[str] = []
    lines = markdown.splitlines()
    i = 0
    paragraph: list[str] = []

    def flush():
        if paragraph:
            out.append(f"<p>{inline_renderer(' '.join(paragraph))}</p>")
            paragraph.clear()

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            flush()
            i += 1
            continue
        heading = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if heading:
            flush()
            level = len(heading.group(1))
            text = heading.group(2)
            out.append(f'<h{level} id="{_slug(text)}">{inline_renderer(text)}</h{level}>')
            i += 1
            continue
        if (
            stripped.startswith("|")
            and i + 1 < len(lines)
            and re.match(r"^\|\s*:?-{3}", lines[i + 1].strip())
        ):
            flush()
            header = [c.strip() for c in stripped.strip("|").split("|")]
            aligns = [
                "right" if c.strip().endswith(":") else "left"
                for c in lines[i + 1].strip().strip("|").split("|")
            ]
            i += 2
            body = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                body.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            parts = ["<table><thead><tr>"]
            parts += [
                f'<th style="text-align:{a}">{inline_renderer(h)}</th>'
                for h, a in zip(header, aligns)
            ]
            parts.append("</tr></thead><tbody>")
            for row in body:
                parts.append(
                    "<tr>"
                    + "".join(
                        f'<td style="text-align:{a}">{inline_renderer(c)}</td>'
                        for c, a in zip(row, aligns)
                    )
                    + "</tr>"
                )
            parts.append("</tbody></table>")
            out.append("".join(parts))
            continue
        if re.match(r"^[-*]\s+", stripped) or re.match(r"^\d+\.\s+", stripped):
            flush()
            ordered = bool(re.match(r"^\d+\.\s+", stripped))
            tag = "ol" if ordered else "ul"
            items = []
            while i < len(lines) and (re.match(r"^\s*([-*]|\d+\.)\s+", lines[i])):
                items.append(re.sub(r"^\s*([-*]|\d+\.)\s+", "", lines[i]))
                i += 1
            out.append(
                f"<{tag}>" + "".join(f"<li>{inline_renderer(x)}</li>" for x in items) + f"</{tag}>"
            )
            continue
        if stripped.startswith(">"):
            flush()
            quote = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote.append(lines[i].strip()[1:].strip())
                i += 1
            out.append(f"<blockquote><p>{inline_renderer(' '.join(quote))}</p></blockquote>")
            continue
        if stripped.startswith("!["):
            flush()
            out.append(inline_renderer(stripped))
            i += 1
            continue
        paragraph.append(stripped)
        i += 1
    flush()
    return "\n".join(out)


def wrap_tables(rendered: str) -> str:
    """Let the tables of rendered Markdown scroll on their own on a narrow screen."""
    return rendered.replace("<table>", '<div class="table-wrap"><table>').replace(
        "</table>", "</table></div>"
    )
