"""Shared chart look (issue #66): one bar markup, one palette."""

import re
from pathlib import Path

import pytest

from municipal_framework import chart_components as cc
from municipal_framework import publication_common
from municipal_framework.publication_pages import outlook_migration

PACKAGE = Path(cc.__file__).parent
HEX = re.compile(r"#[0-9a-fA-F]{6}\b")


def test_every_mark_kind_has_a_style_and_unknown_kinds_fail():
    css = (PACKAGE / "assets/styles.css").read_text()
    for kind in cc.MARK_KINDS:
        assert re.search(rf"\.bar-{kind}\b[^{{]*\{{ background: ", css), kind
    with pytest.raises(ValueError):
        cc.bar_line([(0, 1, "purple")], "1")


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


MARKS = re.compile(r"bar-mark bar-(\w+)\" style=\"left:([\d.]+)%;width:([\d.]+)%")


def test_value_bars_keep_bounds_apart_from_values():
    chart = publication_common._value_bars(
        "T", "bytů", [("A", 4, None, None, "", ""), ("C", None, 1, 4, "bounded", "")]
    )
    assert MARKS.findall(chart) == [("main", "0.00", "100.00"), ("range", "25.00", "75.00")]


def test_comparison_chart_scales_pairs_together_or_each_on_its_own():
    pairs = [("A", 100, 50), ("B", 2, None), ("C", None, 25), ("D", None, None)]
    together = cc.comparison_chart("<T>", "Obec", pairs, str)
    assert MARKS.findall(together) == [
        ("main", "0.00", "100.00"), ("context", "0.00", "50.00"), ("main", "0.00", "2.00"),
        ("context", "0.00", "25.00"),
    ]
    assert together.count("<li class=\"is-muted\">") == 1 and "údaj obce není" in together
    assert "&lt;T&gt;" in together and "medián" in together
    alone = cc.comparison_chart("T", "Obec", pairs, str, own_scale=True)
    assert [width for _kind, _left, width in MARKS.findall(alone)] == [
        "100.00", "50.00", "100.00", "100.00"
    ]
    assert "medián" not in cc.comparison_chart("T", "Obec", [("A", 1, None)], str)
    assert "bar-second" in cc.comparison_chart("T", "Obec", [("A", -1, 2)], str)
    assert cc.comparison_chart("T", "Obec", [("D", None, None)], str) == ""


def test_negative_values_look_the_same_in_every_bar_chart():
    values = publication_common._value_bars("T", "bytů", [("A", -5, None, None, "", "")])
    signed = cc.change_chart("T", [("A", -5)], 5)
    assert "bar-second" in values and "bar-second" in signed


def test_zero_draws_no_bar():
    assert "bar-mark" not in cc.amount_chart("T", [("A", 0, "0", "", "main")])
    assert "bar-mark" in cc.bar_line([(2, 2, "range")], "2–2", (0, 4))


def test_line_chart_labels_do_not_overlap_and_gaps_stay_open():
    chart = cc.line_chart("T", [("A", {2020: 10, 2021: 11, 2023: 100}), ("B", {2020: 0, 2023: 99})])
    heights = [float(y) for y in re.findall(r'"chart-end-value" x="[^"]+" y="([^"]+)"', chart)]
    assert len(heights) == 2 and heights[1] - heights[0] >= 14
    first = re.search(r'class="line-curve" d="([^"]+)"', chart)[1]
    assert first.count("M") == 2 and first.count("L") == 1


def test_static_lines_differ_without_colour():
    css = (PACKAGE / "assets/styles.css").read_text().splitlines()
    patterns = set()
    for name in ("line-series-2", "line-series-3", "line-series-4"):
        rules = [line for line in css if re.search(rf"\.{name}\b", line)]
        (curve,) = (line for line in rules if ".line-curve" in line)
        patterns.add(curve.split("stroke-dasharray:")[1])
        assert any(".line-legend" in line for line in rules), name
    assert len(patterns) == 3


def test_line_chart_separates_history_from_scenarios():
    chart = cc.line_chart("T", [("H", {2024: 5, 2025: 6}), ("S", {2026: 7, 2027: 8})], split=2026)
    assert "line-series-observed" in chart and "scénáře od 2026" in chart
    assert re.findall(r'class="chart-end ([^"]+)"', chart) == ["line-series-1"]


def test_bars_and_pyramids_have_one_drawing():
    fiscal = (PACKAGE / "assets/fiscal-sensitivity.js").read_text(encoding="utf-8")
    assert "LVD.barRow(" in fiscal and "bar-track" not in fiscal
    for name in ("publication_composition.py", "publication_demography.py"):
        source = (PACKAGE / name).read_text(encoding="utf-8")
        assert "chart-fill-" not in source and "outlook-track" not in source


def test_scripts_share_one_line_drawing():
    age = (PACKAGE / "assets/age-composition.js").read_text(encoding="utf-8")
    assert "LVD.lines.draw(" in age and "polyline" not in age and "--chart-" not in age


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
    chart = outlook_migration.migration_history_chart(context)
    ends = re.findall(r'class="chart-end-value"[^>]*>(\d+)<', chart)
    assert ends == ["41", "17"]


def test_end_labels_at_the_bottom_stay_apart_and_above_the_axis_labels():
    series = [
        ("A", {2026: 0, 2040: 0}),
        ("B", {2026: 3, 2040: 6}),
        ("C", {2026: 20, 2040: 216}),
    ]
    chart = cc.line_chart("Výstavba", series)
    ends = sorted(
        float(y) for y in re.findall(r'class="chart-end-value" x="[\d.]+" y="([\d.]+)"', chart)
    )
    years = re.findall(r'<text x="[\d.]+" y="([\d.]+)" text-anchor="middle">2040', chart)
    assert ends[-1] <= float(years[0]) - 14
    assert min(b - a for a, b in zip(ends, ends[1:])) >= 14


def test_every_chart_escapes_its_texts():
    bad = "<i>&"
    charts = [
        cc.line_chart(bad, [(bad, {2020: 1, 2021: 2})], description=bad),
        cc.pyramid(bad, [(bad, 1, 2)]),
        cc.bar_row(bad, cc.bar_line([(0, 1, "main")], bad, label=bad), bad, title=bad),
        cc.bar_legend([("main", bad)]),
    ]
    for chart in charts:
        assert "<i>" not in chart and "&lt;i&gt;&amp;" in chart
        assert "&amp;lt;" not in chart
