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
import math

from municipal_framework.publication_render import cz_number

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


def comparison_chart(caption, town, pairs, text, *, own_scale=False):
    """The municipality above the median of similar municipalities.

    ``pairs`` are ``(label, own, median)`` and ``text(value)`` formats a value.  ``own_scale``
    gives every pair its own axis, for pairs in different units.
    """
    pairs = [pair for pair in pairs if pair[1] is not None or pair[2] is not None]
    if not pairs:
        return ""

    def known(group):
        return [value for _label, *values in group for value in values if value is not None]

    rows = []
    for pair in pairs:
        label, own, median = pair
        domain = bar_domain(known([pair] if own_scale else pairs))
        lines = [
            bar_line([(0, value, kind)], text(value), domain)
            for value, kind in (
                (own, "second" if own is not None and own < 0 else "main"), (median, "context")
            )
            if value is not None
        ]
        note = "údaj obce není k dispozici" if own is None else ""
        rows.append(bar_row(label, lines, note, muted=own is None))
    compared = any(median is not None for _label, _own, median in pairs)
    return bar_chart(
        html.escape(caption),
        rows,
        value_chars=max(len(text(value)) for value in known(pairs)) + 1,
        legend=(("main", town), ("context", "podobně velké obce (medián)")) if compared else (),
    )


def _ticks(numbers, digits):
    """Round axis values covering ``numbers`` in about four steps."""
    target = max((max(numbers) - min(numbers)) / 4, 10**-digits)
    magnitude = 10 ** math.floor(math.log10(target))
    step = next(size * magnitude for size in (1, 2, 5, 10) if size * magnitude >= target)
    lower = math.floor(min(numbers) / step)
    upper = max(lower + 1, math.ceil(max(numbers) / step))
    return [index * step for index in range(lower, upper + 1)]


def _year_ticks(years, limit):
    first, last = years[0], years[-1]
    inner = [year for year in range(first + 2, last - 1) if year % 5 == 0]
    return [first, *inner[:: max(1, math.ceil(len(inner) / (limit - 2)))], last]


def _spread(positions, lowest, gap=14):
    """Move sorted label positions apart and keep the last one above the axis labels."""
    places = []
    for position in positions:
        places.append(max(position, places[-1] + gap) if places else position)
    limit = lowest
    for index in range(len(places) - 1, -1, -1):
        places[index] = min(places[index], limit)
        limit = places[index] - gap
    return places


def line_chart(
    caption, series, *, digits=0, zero=False, split=None, description="", context=()
):
    """Static line chart from ``(label, {year: value})`` pairs; a missing year is a gap.

    ``split`` names the first scenario year: the first series is then the observed history.
    Series whose label is in ``context`` describe similar municipalities.
    """
    years = sorted({year for _label, values in series for year in values})
    numbers = [value for _label, values in series for value in values.values()]
    ticks = _ticks(numbers + [0] * zero, digits)
    left, right, top = 66, 382, 38 if split else 24
    bottom = top + 166

    def x(year):
        return left + (year - years[0]) * (right - left) / max(1, years[-1] - years[0])

    def y(value):
        return bottom - (value - ticks[0]) * (bottom - top) / (ticks[-1] - ticks[0])

    parts = []
    if split:
        middle = (x(max(series[0][1])) + x(split)) / 2
        parts.append(
            f'<rect class="line-observed-band" x="{left}" y="{top}" '
            f'width="{middle - left:.2f}" height="{bottom - top}"/>'
            f'<line class="line-divider" x1="{middle:.2f}" x2="{middle:.2f}" '
            f'y1="{top - 8}" y2="{bottom}"/>'
            f'<text class="line-phase-label" x="{(left + middle) / 2:.2f}" y="{top - 18}" '
            'text-anchor="middle">skutečný vývoj</text>'
            f'<text class="line-phase-label" x="{(middle + right) / 2:.2f}" y="{top - 18}" '
            f'text-anchor="middle">scénáře od {split}</text>'
        )
    for tick in ticks:
        parts.append(
            f'<path class="chart-grid" d="M {left} {y(tick):.2f} H {right}"/>'
            f'<text x="{left - 9}" y="{y(tick) + 4:.2f}" text-anchor="end">'
            f"{cz_number(tick, digits)}</text>"
        )
    for year in _year_ticks(years, 7 if split else 5):
        parts.append(
            f'<text x="{x(year):.2f}" y="{bottom + 21}" text-anchor="middle">{year}</text>'
        )
    legend, ends = [], []
    for index, (label, values) in enumerate(series):
        observed = split and index == 0
        css = "line-series-" + (
            "observed" if observed else "context" if label in context
            else str(index + (0 if split else 1))
        )
        path = " ".join(
            f"{'L' if year - 1 in values else 'M'} {x(year):.2f} {y(values[year]):.2f}"
            for year in sorted(values)
        )
        lone = "".join(
            f'<circle cx="{x(year):.2f}" cy="{y(values[year]):.2f}" r="2.5"/>'
            for year in values if year - 1 not in values and year + 1 not in values
        )
        parts.append(f'<g class="{css}"><path class="line-curve" d="{path}"/>{lone}</g>')
        legend.append(
            f'<li><span class="{css}" aria-hidden="true"></span>{html.escape(label)}</li>'
        )
        if not observed:
            last = max(values)
            ends.append((x(last), y(values[last]), cz_number(values[last], digits), css))
    ends.sort(key=lambda end: end[1])
    places = _spread([end[1] for end in ends], bottom)
    for (px, py, text, css), place in zip(ends, places):
        parts.append(
            f'<circle class="chart-end {css}" cx="{px:.2f}" cy="{py:.2f}" r="4"/>'
            f'<text class="chart-end-value" x="{px + 8:.2f}" y="{place + 4:.2f}">{text}</text>'
        )
    return (
        f'<figure class="line-chart static-figure"><figcaption>{html.escape(caption)}</figcaption>'
        f'<svg viewBox="0 0 440 {bottom + 32}" aria-hidden="true">'
        + (f"<desc>{html.escape(description)}</desc>" if description else "")
        + "".join(parts)
        + '</svg><ul class="line-legend">' + "".join(legend) + "</ul></figure>"
    )


def pyramid(title, rows):
    """rows: (age_label, male, female) with shared scale and the ages in a middle gutter."""
    maximum = max([1.0] + [max(abs(m), abs(f)) for _, m, f in rows])
    width, top, row_h, reach, gutter = 560, 26, 18, 236, 30
    left_base, right_base = width / 2 - gutter, width / 2 + gutter
    bottom = top + len(rows) * row_h
    parts = [
        f'<svg viewBox="0 0 {width} {bottom + 22}" width="100%" role="img" '
        f'aria-label="{html.escape(title)}; přesné hodnoty jsou v tabulce" '
        'font-size="12" class="static-chart age-pyramid">',
        f'<text x="{left_base}" y="16" text-anchor="end" font-weight="600">Muži</text>',
        f'<text x="{right_base}" y="16" font-weight="600">Ženy</text>',
    ]
    for i, (label, male, female) in enumerate(rows):
        y = top + i * row_h
        left = reach * abs(float(male)) / maximum
        right = reach * abs(float(female)) / maximum
        parts.append(
            f'<rect x="{left_base - left:.1f}" y="{y}" width="{left:.1f}" height="14" '
            'class="chart-fill-1"/>'
            f'<rect x="{right_base}" y="{y}" width="{right:.1f}" height="14" '
            'class="chart-fill-2"/>'
            f'<text x="{width / 2}" y="{y + 11}" text-anchor="middle">{html.escape(label)}</text>'
        )
    parts.append(
        f'<text x="0" y="{bottom + 16}">Osoby; společná stupnice obou stran. '
        "Věk 100+ je souhrnný.</text>"
    )
    parts.append("</svg>")
    return "".join(parts)
