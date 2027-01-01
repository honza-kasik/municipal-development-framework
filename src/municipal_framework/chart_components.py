"""Shared chart components of the published pages (issue #66).

This module computes the positions; the markup is in ``templates/charts.html`` and its look
in the ``.bar-*`` and ``.line-*`` rules of ``assets/styles.css``.
Colours live only in the ``--chart-*`` custom properties.  Bars are drawn from
precomputed values, are hidden from screen readers and always carry their value as text.

Mark kinds: ``main`` (the municipality, first series), ``second`` (opposite or negative
part, hatched), ``third`` (another part of the same total, hatched), ``context`` (similar
municipalities), ``other`` (scenarios next to the emphasised one), ``unknown`` (not
determined or not counted), ``range`` (bounds, never an exact value) and
``near``/``slower``/``much`` (ordered steps from good to bad).
"""

from __future__ import annotations

import math
from functools import partial

from municipal_framework.page_templates import part
from municipal_framework.publication_render import cz_change, cz_number

_chart = partial(part, source="charts.html")

MARK_KINDS = frozenset(
    {"main", "second", "third", "context", "other", "unknown", "range", "near", "slower", "much"}
)


def bar_domain(numbers, symmetric=False):
    """Value range of an axis that always contains zero."""
    lower, upper = min([0.0, *numbers]), max([0.0, *numbers])
    if symmetric:
        upper = max(-lower, upper)
        lower = -upper
    return (lower, upper) if upper > lower else (0.0, 1.0)


def _bar_mark(start, end, domain, kind):
    """Kind, left edge and width of a mark in per cent of the axis."""
    if kind not in MARK_KINDS:
        raise ValueError(f"unknown chart mark: {kind}")
    lower, upper = domain
    start, end = sorted((float(start), float(end)))
    left = 100 * (start - lower) / (upper - lower)
    return kind, f"{left:.2f}", f"{100 * (end - start) / (upper - lower):.2f}"


def bar_line(marks, value, domain=(0.0, 1.0), label=None):
    """One track with its value; ``marks`` are ``(start, end, kind)`` on the domain."""
    lower, upper = domain
    zero = 100 * (0.0 - lower) / (upper - lower)
    # A zero stays empty; equal bounds are still a mark at their position.
    drawn = [
        _bar_mark(start, end, domain, kind)
        for start, end, kind in marks
        if start != end or kind == "range"
    ]
    return _chart("bar_line", drawn, value, f"{zero:.2f}", label)


def bar_row(label, lines, note="", *, muted=False, title=""):
    lines = lines if isinstance(lines, str) else "".join(lines)
    return _chart("bar_row", label, note, muted, title, content=lines)


def bar_list(rows, value_chars=6):
    """Rows of one chart; the value column is as wide as the longest value text."""
    return _chart("bar_list", max(4, min(18, value_chars)), content="".join(rows))


def bar_legend(entries):
    return _chart("bar_legend", entries)


def bar_chart(caption, rows, *, value_chars=6, legend=(), label=""):
    """Complete chart frame: caption, legend and rows."""
    return _chart(
        "bar_chart", caption, legend, label, content=bar_list(rows, value_chars)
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


def change_chart(caption, rows, scale, *, main=None, others=""):
    """Changes from a baseline as ``(label, value)``; a missing change is named, not drawn.

    Charts with the same ``scale`` can be compared.  ``main`` names the emphasised row and
    ``others`` the rest in the legend; the side of the axis then shows the sign.
    """
    def kind(label, value):
        if main is not None:
            return "main" if label == main else "other"
        return "second" if value < 0 else "main"

    texts = ["nelze určit" if value is None else cz_change(value) for _label, value in rows]
    domain = bar_domain([scale], symmetric=True)
    return bar_chart(
        caption,
        [
            bar_row(label, bar_line(
                [(0, value, kind(label, value))] if value else [], text, domain
            ))
            for (label, value), text in zip(rows, texts, strict=True)
        ],
        value_chars=max(map(len, texts), default=0) + 1,
        legend=() if main is None else (("main", main), ("other", others)),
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
        caption,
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


def _phases(area, x, observed_year, first_year):
    """Position of the boundary between the observed years and the scenarios."""
    middle = (x(observed_year) + x(first_year)) / 2
    return {
        "width": f"{middle - area['left']:.2f}",
        "middle": f"{middle:.2f}",
        "observed_x": f"{(area['left'] + middle) / 2:.2f}",
        "scenario_x": f"{(middle + area['right']) / 2:.2f}",
        "first_year": first_year,
    }


def _line(label, values, css, x, y):
    """Path of one series; a year without neighbours is a separate point."""
    path = " ".join(
        f"{'L' if year - 1 in values else 'M'} {x(year):.2f} {y(values[year]):.2f}"
        for year in sorted(values)
    )
    lone = [
        (f"{x(year):.2f}", f"{y(values[year]):.2f}")
        for year in values
        if year - 1 not in values and year + 1 not in values
    ]
    return {"label": label, "css": css, "path": path, "lone": lone}


def _line_ends(lines, x, y, bottom, digits):
    """Last point and value of each ``(css, values)`` line, with labels moved apart."""
    ends = []
    for css, values in lines:
        last = max(values)
        ends.append((x(last), y(values[last]), cz_number(values[last], digits), css))
    ends.sort(key=lambda end: end[1])
    places = _spread([end[1] for end in ends], bottom)
    return [
        {
            "css": css,
            "x": f"{px:.2f}",
            "y": f"{py:.2f}",
            "text": text,
            "text_x": f"{px + 8:.2f}",
            "text_y": f"{place + 4:.2f}",
        }
        for (px, py, text, css), place in zip(ends, places, strict=True)
    ]


def line_chart(
    caption, series, *, digits=0, zero=False, split=None, description="", context=(),
    main=None,
):
    """Static line chart from ``(label, {year: value})`` pairs; a missing year is a gap.

    ``split`` names the first scenario year: the first series is then the observed history.
    Series whose label is in ``context`` describe similar municipalities.
    A series without values is not drawn, but keeps its style free, so that the same series
    looks the same in charts next to each other.
    ``main`` names a line drawn thicker and over the others.  In a chart of more than four
    lines only the main one has its value at the end, because the values would overlap.
    """
    years = sorted({year for _label, values in series for year in values})
    numbers = [value for _label, values in series for value in values.values()]
    ticks = _ticks(numbers + [0] * zero, digits)
    left, right, top = 66, 382, 38 if split else 24
    crowded = main is not None and len(series) > 4
    bottom = top + (250 if crowded else 166)
    area = {"left": left, "right": right, "top": top, "bottom": bottom, "height": bottom + 32}

    def x(year):
        return left + (year - years[0]) * (right - left) / max(1, years[-1] - years[0])

    def y(value):
        return bottom - (value - ticks[0]) * (bottom - top) / (ticks[-1] - ticks[0])

    def css(index, label):
        if split and index == 0:
            return "line-series-observed"
        name = "context" if label in context else index + (0 if split else 1)
        return f"line-series-{name}" + (" line-main" if label == main else "")

    styled = [
        (css(index, label), label, values)
        for index, (label, values) in enumerate(series) if values
    ]
    legend = [(name, label) for name, label, _values in styled]
    ends = styled[1 if split else 0 :]
    if crowded:
        ends = [line for line in styled if line[1] == main]
    styled.sort(key=lambda line: line[1] == main)
    return _chart(
        "line_chart",
        caption,
        description,
        area,
        _phases(area, x, max(series[0][1]), split) if split else None,
        [(f"{y(tick):.2f}", f"{y(tick) + 4:.2f}", cz_number(tick, digits)) for tick in ticks],
        [(f"{x(year):.2f}", year) for year in _year_ticks(years, 7 if split else 5)],
        [_line(label, values, name, x, y) for name, label, values in styled],
        _line_ends(
            [(name, values) for name, _label, values in ends], x, y, bottom, digits,
        ),
        legend,
    )


def pyramid(title, rows):
    """rows: (age_label, male, female) with shared scale and the ages in a middle gutter."""
    maximum = max([1.0] + [max(abs(m), abs(f)) for _, m, f in rows])
    width, top, row_h, reach, gutter = 560, 26, 18, 236, 30
    left_base, right_base = width / 2 - gutter, width / 2 + gutter
    drawn = []
    for index, (label, male, female) in enumerate(rows):
        left = reach * abs(float(male)) / maximum
        drawn.append(
            {
                "label": label,
                "y": top + index * row_h,
                "left_x": f"{left_base - left:.1f}",
                "left": f"{left:.1f}",
                "right": f"{reach * abs(float(female)) / maximum:.1f}",
            }
        )
    height = top + len(rows) * row_h + 22
    return _chart("pyramid", title, width, height, left_base, right_base, drawn)
