"""Template rendering for the Czech publication.

Templates are Markdown with three placeholder kinds:

* ``{{IND-ID}}`` or ``{{IND-ID|fmt}}`` – an indicator value from ``indicators.json``;
* ``{{table:name}}`` – a table generated from audit tables or registries;
* ``{{figure:name|caption}}`` – an SVG figure with a link to its CSV data.

An unknown placeholder fails the build, so no number can silently go stale.
"""

from __future__ import annotations

import html
import re

PLACEHOLDER = re.compile(r"\{\{\s*([^{}|]+?)\s*(?:\|\s*([^{}]*?)\s*)?\}\}")
NBSP = " "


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


class Renderer:
    def __init__(self, indicators: dict, tables: dict, figures: dict):
        self.indicators = indicators
        self.tables = tables
        self.figures = figures
        self.used: set[str] = set()

    def render(self, text: str, prefix: str = "") -> str:
        def replace(match):
            key, option = match.group(1), match.group(2)
            if key.startswith("table:"):
                name = key[6:]
                if name not in self.tables:
                    raise KeyError(f"Unknown table {name}")
                return self.tables[name]()
            if key.startswith("figure:"):
                name = key[7:]
                if name not in self.figures:
                    raise KeyError(f"Unknown figure {name}")
                folder = self.figures[name]
                caption = option or name
                data = f"{folder}/data/{name}.csv"
                return (
                    f"![{caption}]({prefix}{folder}/{name}.svg)\n\n"
                    f"*Data k obrázku: [{data}]({prefix}{data})*"
                )
            if key not in self.indicators:
                raise KeyError(f"Unknown indicator {key}")
            self.used.add(key)
            item = self.indicators[key]
            return fmt(item["value"], option or item["format"])

        return PLACEHOLDER.sub(replace, text)


def md_table(header: list[str], rows: list[list], align: str | None = None) -> str:
    align = align or "l" + "r" * (len(header) - 1)
    marks = {"l": "---", "r": "---:", "c": ":---:"}
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join(marks[a] for a in align) + " |"]
    for row in rows:
        lines.append("| " + " | ".join(str(cell) for cell in row) + " |")
    return "\n".join(lines)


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


def markdown_to_html(markdown: str, title: str) -> str:
    """Convert the restricted Markdown used by the publication to standalone HTML."""
    body = markdown_body(markdown)
    return f"""<!DOCTYPE html>
<html lang="cs">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<style>
:root {{ color-scheme: light; --text:#191919; --muted:#666; --rule:#e5e5e5; --accent:#257de0; }}
body {{ font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  color: var(--text);
  max-width: 52rem;
  margin: 2rem auto;
  padding: 0 1.25rem;
  line-height: 1.55;
  }}
h1 {{ font-size: 1.9rem;
  line-height: 1.2;
  }}
h2 {{ margin-top: 2.6rem;
  border-top: 1px solid var(--rule);
  padding-top: 1.2rem;
  }}
h3 {{ margin-top: 1.8rem; }} a {{ color: var(--accent); }}
table {{ border-collapse: collapse;
  width: 100%;
  font-size: .9rem;
  margin: 1rem 0;
  font-variant-numeric: tabular-nums;
  }}
th, td {{ border-bottom: 1px solid var(--rule); padding: .35rem .5rem; vertical-align: top; }}
th {{ color: var(--muted); font-weight: 600; }}
figure {{ margin: 1.5rem 0;
  }}
figure img {{ max-width: 100%;
  height: auto;
  }}
figcaption {{ display: none;
  }}
blockquote {{ border-left: 3px solid var(--accent);
  margin: 1rem 0;
  padding: .2rem 1rem;
  color: var(--muted);
  }}
code {{ font-size: .85em; }}
@media print {{ body {{ max-width: none; }} h2 {{ break-before: page; }} }}
</style>
</head>
<body>
{body}
</body>
</html>
"""
