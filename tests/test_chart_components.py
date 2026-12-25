"""Shared chart look (issue #66): one bar markup, one palette."""

import re
from pathlib import Path

import pytest

from municipal_framework import chart_components as cc
from municipal_framework import publication_composition as pc

PACKAGE = Path(cc.__file__).parent
HEX = re.compile(r"#[0-9a-fA-F]{6}\b")


def test_every_mark_kind_has_a_style_and_unknown_kinds_fail():
    css = (PACKAGE / "assets/styles.css").read_text()
    for kind in cc.MARK_KINDS:
        assert re.search(rf"\.bar-{kind}\b[^{{]*\{{ background: ", css), kind
    with pytest.raises(ValueError):
        cc.bar_mark(0, 1, (0, 1), "purple")


def test_chart_renderers_define_no_colours_of_their_own():
    for name in (
        "chart_components.py",
        "age_composition_publication.py",
        "fiscal_sensitivity_publication.py",
        "migration_publication.py",
        "publication_demography.py",
        "assets/age-composition.js",
        "assets/fiscal-sensitivity.js",
    ):
        assert HEX.findall((PACKAGE / name).read_text()) == [], name


def test_labels_and_values_are_escaped():
    chart = cc.amount_chart("Graf", [("<b>x</b>", 1, "<1", "a & b", "main")])
    assert "<b>" not in chart and "&lt;1" in chart and "a &amp; b" in chart


def test_value_bars_keep_bounds_apart_from_values_and_scale_each_pair():
    chart = pc._value_bars(
        "T",
        "bytů",
        [
            ("A", 100, None, None, "", ""),
            ("A medián", 50, None, None, "", ""),
            ("B", 2, None, None, "", ""),
            ("B medián", None, None, None, "", ""),
            ("C", None, 1, 4, "bounded", ""),
        ],
        kinds={1: "context"},
        own_scale=2,
    )
    assert re.findall(r"bar-mark bar-(\w+)\" style=\"left:([\d.]+)%;width:([\d.]+)%", chart) == [
        ("main", "0.00", "100.00"),
        ("context", "0.00", "50.00"),
        ("main", "0.00", "100.00"),
        ("range", "25.00", "75.00"),
    ]


def test_negative_values_look_the_same_in_every_bar_chart():
    values = pc._value_bars("T", "bytů", [("A", -5, None, None, "", "")])
    signed = pc._signed_bars_html("T", [("A", -5)], 5)
    assert "bar-second" in values and "bar-second" in signed


def test_zero_draws_no_bar():
    assert "bar-mark" not in cc.amount_chart("T", [("A", 0, "0", "", "main")])
    assert "bar-mark" in cc.bar_line([(2, 2, "range")], "2–2", (0, 4))


def test_line_end_labels_do_not_overlap():
    svg = cc.line_end_labels([(10, 50, "a", "s1"), (10, 52, "b", "s2"), (10, 53, "c", "s3")])
    heights = [float(y) for y in re.findall(r'<text[^>]* y="([\d.]+)"', svg)]
    assert all(b - a >= 14 for a, b in zip(heights, heights[1:]))


def test_observed_migration_chart_labels_the_last_value_of_each_line():
    from types import SimpleNamespace

    rows = [
        {"municipality_code": "1", "year": str(year), "immigration": str(a), "emigration": str(b)}
        for year, a, b in ((2021, 10, 30), (2022, 20, 20), (2023, 41, 17))
    ]
    context = SimpleNamespace(
        code="1",
        effective_horizon=2040,
        highlights={"demography": {"observed_start_year": 2021, "observed_end_year": 2023}},
        historical_rows=lambda domain, name: rows,
        findings_for=lambda domain, **query: [{"kind": "observed"}],
        add_claim=lambda *args, **kwargs: None,
    )
    chart = pc._outlook_migration_history_chart(context)
    ends = re.findall(r'class="chart-end-value"[^>]*>(\d+)<', chart)
    assert ends == ["41", "17"]
