"""Shared chart components of the published pages (issue #66).

Every horizontal bar chart uses the markup produced here and the ``.bar-*`` rules in
``assets/styles.css``; ``lvd.js`` and ``fiscal-sensitivity.js`` emit the same markup.
Colours live only in the ``--chart-*`` custom properties.  Bars are drawn from
precomputed values, are hidden from screen readers and always carry their value as text.

Mark kinds: ``main`` (the municipality, first series), ``second`` (opposite or negative
part, hatched), ``third`` (another part of the same total, hatched), ``context`` (similar
municipalities), ``unknown`` (not determined or not counted), ``range`` (bounds, never an
exact value) and ``near``/``slower``/``much`` (ordered steps from good to bad).
"""

from __future__ import annotations

import html

MARK_KINDS = frozenset(
    {"main", "second", "third", "context", "unknown", "range", "near", "slower", "much"}
)


def bar_domain(numbers, symmetric=False):
    """Value range of an axis that always contains zero."""
    lower, upper = min([0.0, *numbers]), max([0.0, *numbers])
    if symmetric:
        upper = max(-lower, upper)
        lower = -upper
    return (lower, upper) if upper > lower else (0.0, 1.0)


def bar_mark(start, end, domain, kind="main"):
    if kind not in MARK_KINDS:
        raise ValueError(f"unknown chart mark: {kind}")
    lower, upper = domain
    start, end = sorted((float(start), float(end)))
    left = 100 * (start - lower) / (upper - lower)
    width = 100 * (end - start) / (upper - lower)
    return (
        f'<span class="bar-mark bar-{kind}" style="left:{left:.2f}%;width:{width:.2f}%"></span>'
    )


def bar_line(marks, value, domain=(0.0, 1.0), label=None):
    """One track with its value; ``marks`` are ``(start, end, kind)`` on the domain."""
    lower, upper = domain
    zero = 100 * (0.0 - lower) / (upper - lower)
    # A zero stays empty; equal bounds are still a mark at their position.
    drawn = "".join(
        bar_mark(start, end, domain, kind)
        for start, end, kind in marks
        if start != end or kind == "range"
    )
    series = f'<span class="bar-series">{html.escape(label)}</span>' if label else ""
    return (
        f'<span class="bar-line{" has-series" if label else ""}">{series}'
        f'<span class="bar-track" style="--bar-zero:{zero:.2f}%" aria-hidden="true">'
        f"{drawn}</span>"
        f'<span class="bar-value">{html.escape(str(value))}</span></span>'
    )


def bar_row(label, lines, note="", *, muted=False, title=""):
    lines = lines if isinstance(lines, str) else "".join(lines)
    return (
        f'<li{" class=" + chr(34) + "is-muted" + chr(34) if muted else ""}'
        f'{" title=" + chr(34) + html.escape(title) + chr(34) if title else ""}>'
        f'<span class="bar-label">{html.escape(str(label))}</span>'
        f'<span class="bar-body">{lines}'
        + (f'<span class="bar-note">{html.escape(note)}</span>' if note else "")
        + "</span></li>"
    )


def bar_list(rows, value_chars=6):
    """Rows of one chart; the value column is as wide as the longest value text."""
    width = max(4, min(18, value_chars))
    return f'<ol class="bar-rows" style="--bar-value:{width}ch">{"".join(rows)}</ol>'


def bar_legend(entries):
    return (
        '<ul class="bar-legend">'
        + "".join(
            f'<li><span class="bar-key bar-{kind}" aria-hidden="true"></span>'
            f"{html.escape(text)}</li>"
            for kind, text in entries
        )
        + "</ul>"
    )


def bar_chart(caption, rows, *, value_chars=6, legend=(), label=""):
    """Complete chart frame: caption, legend and rows. ``caption`` is trusted HTML."""
    aria = f' aria-label="{html.escape(label)}"' if label else ""
    return (
        f'<figure class="bar-chart"{aria}><figcaption>{caption}</figcaption>'
        + (bar_legend(legend) if legend else "")
        + bar_list(rows, value_chars)
        + "</figure>"
    )


def amount_chart(caption, rows, *, legend=()):
    """Single-series chart from ``(label, value, text, note, kind)`` tuples."""
    domain = bar_domain([row[1] for row in rows])
    return bar_chart(
        caption,
        [
            bar_row(
                label, bar_line([(0, value, kind)], text, domain), note, muted=kind == "unknown"
            )
            for label, value, text, note, kind in rows
        ],
        value_chars=max((len(row[2]) for row in rows), default=0) + 1,
        legend=legend,
    )


def line_end_labels(ends, spacing=14):
    """Marker and value at the last point of each line; labels never overlap."""
    parts, previous = [], None
    for x, y, text, css in sorted(ends, key=lambda end: end[1]):
        at = y if previous is None else max(y, previous + spacing)
        previous = at
        parts.append(
            f'<circle class="chart-end {css}" cx="{x:.2f}" cy="{y:.2f}" r="4"/>'
            f'<text class="chart-end-value" x="{x + 8:.2f}" y="{at + 4:.2f}">'
            f"{html.escape(text)}</text>"
        )
    return "".join(parts)
