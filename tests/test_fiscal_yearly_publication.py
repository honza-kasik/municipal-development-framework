"""The difference in shared taxes by year on the fiscal page, and the links to it."""

import re
from types import SimpleNamespace

from municipal_framework.publication_pages import cross_domain, fiscal_yearly
from municipal_framework.publication_parts import render_body

MILLION = 1_000_000


def _context(scenarios, **values):
    """``scenarios`` are ``{name: {year: millions, or a pair of bounds}}``."""
    claims, series = [], []
    for name, years in scenarios.items():
        for year, value in years.items():
            bounds = value if isinstance(value, tuple) else (None, None)
            series.append(
                {
                    "domain": "fiscal",
                    "metric": fiscal_yearly.METRIC,
                    "scenario": name,
                    "year": year,
                    "value": None if isinstance(value, tuple) else value * MILLION,
                    "value_lower": bounds[0] and bounds[0] * MILLION,
                    "value_upper": bounds[1] and bounds[1] * MILLION,
                    "unit": "CZK",
                    "status": "exact",
                    "source_reference": f"annual.csv:{name}:{year}",
                }
            )
    return SimpleNamespace(
        scenario_series=series,
        highlights={"fiscal": {"tax_base_year": 2025}},
        claims=claims,
        add_claim=lambda *args, **kwargs: claims.append(kwargs),
        **values,
    )


def _lines(page):
    return len(re.findall(r'class="line-curve"', page))


def test_the_chart_contrasts_scenarios_and_the_table_has_all():
    names = ("joint_stress", "long", "recent", "recent_fertility3", "stress", "zero")
    context = _context(
        {name: {2026: 0, 2027: -index, 2028: -3 * index} for index, name in enumerate(names, 1)}
    )
    page = fiscal_yearly.build_fiscal_course(context)
    assert _lines(page) == 4
    assert "od −18,0 do −3,0 mil. Kč" in page and "v cenách roku 2025" in page
    assert "V roce 2026 je rozdíl nulový" in page and "jen část scénářů" in page
    # Every year of every scenario is in the table and has its source.
    assert len(context.claims) == 18
    assert {claim["value"] for claim in context.claims} >= {0, -18 * MILLION}
    assert "annual.csv:long:2027" in {claim["source_reference"] for claim in context.claims}


def test_a_year_known_only_by_bounds_is_in_the_table_and_a_missing_one_is_a_dash():
    context = _context({"recent": {2026: 1, 2028: (-3, -2)}, "zero": {2026: 1, 2027: 2, 2028: -1}})
    page = fiscal_yearly.build_fiscal_course(context)
    assert "−3,0 až −2,0" in page and "—" in page
    assert "od −3,0 do −1,0 mil. Kč" in page
    assert "rozdíl nulový" not in page and "jen část scénářů" not in page
    references = {claim["source_reference"] for claim in context.claims}
    assert "annual.csv:recent:2028:value_lower" in references


def test_other_scenarios_are_drawn_when_the_usual_ones_are_missing():
    page = fiscal_yearly.build_fiscal_course(_context({"a": {2026: 0, 2027: 1}, "b": {2026: 0}}))
    assert _lines(page) == 2
    only = fiscal_yearly.build_fiscal_course(_context({"zero": {2026: 0, 2027: 1}}))
    assert "jen jeden scénář" in only


def test_a_small_municipality_gets_more_decimals():
    small = {"recent": {2026: 0, 2027: -0.3}, "stress": {2026: 0, 2027: -0.42}}
    page = fiscal_yearly.build_fiscal_course(_context(small))
    assert page.count("−0,42") == 3 and "od −0,42 do −0,30 mil. Kč" in page


def test_a_scenario_that_ends_earlier_is_not_counted_as_agreeing():
    years = {"recent": {2026: 0, 2027: -1, 2028: -3}, "zero": {2026: 0, 2027: -2}}
    page = fiscal_yearly.build_fiscal_course(_context(years))
    assert "podle dostupných scénářů byl −3,0 mil. Kč" in page
    assert "Některé scénáře pro tento rok hodnotu nemají" in page
    assert "podle všech scénářů" not in page


def test_one_year_has_no_course():
    context = _context({"recent": {2026: 1}, "zero": {2026: 2}})
    assert fiscal_yearly.build_fiscal_course(context) == ""


def test_connections_link_only_to_charts_that_exist():
    series = {"recent": {2026: 0, 2027: 1}}
    datasets = {"obyvatelstvo": {"demograficke_scenare": {}}}
    context = _context(series, domains={"fiscal": {}}, page_datasets=datasets)
    courses = cross_domain._courses(context)
    assert [label for label, _href in courses["scenarios"]] == ["počet obyvatel", "rozdíl příjmů"]
    assert courses["housing"] == []
    linkage = {"scenarios": {"columns": [("Rok", "num")], "rows": [[2027]]}, "evidence_ids": []}
    page = render_body("cross_domain.html", linkage=linkage | {
        "housing": None, "capacity": None, "comparison": None, "comparison_withheld": False,
    }, courses=courses, title="", checks=None, boundaries=None, unavailable_areas="")
    assert 'href="obyvatelstvo.html#explorer-demograficke_scenare"' in page
    assert 'href="fiskalni-scenare.html#rozdil-po-letech"' in page
    context = _context({"recent": {2026: 0}}, domains={"fiscal": {}}, page_datasets={})
    assert cross_domain._courses(context) == {"scenarios": [], "housing": []}
