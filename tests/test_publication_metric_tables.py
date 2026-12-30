"""Every chart metric has exact values without JavaScript (issue #35)."""

import html
import json
import re

import pytest

from municipal_framework.publication_common import _dataset_exact_tables, _explorer_scope_note
from municipal_framework.publication_composition import publish_composition
from municipal_framework.publication_pages import index as page_index
from municipal_framework.publication_pages.finance import FINANCE_METRIC_GROUPS
from municipal_framework.publication_render import cz_number


def _dataset(values, digits=1, unit="%"):
    return {
        "years": [2020, 2021, 2022],
        "entities": {"1": "Testov"},
        "featured": ["1"],
        "highlight": "1",
        "indicators": {
            key: {
                "label": f"Ukazatel {key}",
                "variants": {"abs": {"unit": unit, "digits": digits, "values": {"1": series}}},
            }
            for key, series in values.items()
        },
    }


def test_exact_tables_cover_every_indicator_and_keep_zero_and_unavailable():
    data = _dataset({"a": [1.25, None, 0.0], "b": [3.0, 4.0, 5.0]})
    rendered = _dataset_exact_tables(
        data, [("Tabulka A", ["a"], "kotva-a"), ("Tabulka B", ["b"])], "Zobrazit přesné hodnoty"
    )
    assert rendered.count('<details class="exact-values"') == 2
    assert 'id="kotva-a"' in rendered
    assert "Zobrazit přesné hodnoty: tabulka A (1 ukazatel)" in rendered
    assert "Ukazatel a (%)" in rendered and "Ukazatel b (%)" in rendered
    cells = re.findall(r"<td[^>]*>(.*?)</td>", rendered)
    assert "—" in cells  # unavailable stays a dash
    assert cz_number(0.0, 1) in cells  # observed zero stays zero


def test_exact_tables_refuse_a_chart_metric_without_a_table():
    data = _dataset({"a": [1.0, 2.0, 3.0], "b": [1.0, 2.0, 3.0]})
    with pytest.raises(ValueError, match="without an exact table"):
        _dataset_exact_tables(data, [("Jen A", ["a"])], "Zobrazit")
    with pytest.raises(ValueError, match="more than one table"):
        _dataset_exact_tables(data, [("A", ["a", "b"]), ("B", ["b"])], "Zobrazit")


def test_scope_note_counts_indicators_and_shown_scenarios():
    data = _dataset({"a": [1.0] * 3, "b": [1.0] * 3})
    note = _explorer_scope_note(data, ["a", "b"], "Graf")
    assert "nabízí 2 ukazatele" in note and "první ukazatel" in note
    data["entities"] = {str(i): f"Scénář {i}" for i in range(6)}
    data["featured"] = ["0", "1", "2"]
    note = _explorer_scope_note(data, ["a"], "Graf", ("scénář", "scénáře", "scénářů"))
    assert "1 ukazatel a 6 scénářů" in note and "3 z 6 scénářů" in note
    data["featured"] = list(data["entities"])
    note = _explorer_scope_note(data, ["a"], "Graf", ("scénář", "scénáře", "scénářů"))
    assert "všech 6 scénářů" in note


def test_finance_guide_names_each_metric_once():
    fields = [field for group in FINANCE_METRIC_GROUPS for field in group["fields"]]
    assert len(fields) == len(set(fields)) == 16


def test_every_single_municipality_chart_value_is_in_an_exact_table(tmp_path):
    from tests.test_publication_composition import _compose

    out, _runs, _checkpoint = _compose(tmp_path, ["demography", "finance", "housing"])
    site = tmp_path / "site"
    publish_composition(out, site)
    checked = 0
    for page in site.glob("*.html"):
        text = page.read_text(encoding="utf-8")
        headers = {html.unescape(h) for h in re.findall(r"<th[^>]*>(.*?)</th>", text, re.S)}
        cells = {html.unescape(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", text, re.S)}
        for raw in re.findall(r'class="lvd-explorer"[^>]*data-config="([^"]+)"', text):
            config = json.loads(html.unescape(raw))
            data = json.loads((site / "assets/data" / f"{config['dataset']}.json").read_text())
            if len(data["entities"]) != 1:
                continue
            code = next(iter(data["entities"]))
            for key in config["indicators"]:
                indicator = data["indicators"][key]
                assert any(h.startswith(indicator["label"]) for h in headers), (page.name, key)
                variant = indicator["variants"]["abs"]
                for value in variant["values"][code]:
                    if value is not None:
                        assert cz_number(value, variant["digits"]) in cells, (page.name, key, value)
                checked += 1
    assert checked >= 2
    index = (site / "index.html").read_text(encoding="utf-8")
    population = (site / "obyvatelstvo.html").read_text(encoding="utf-8")
    if 'href="obyvatelstvo.html#stehovani"' in index:
        assert 'id="stehovani"' in population
    finance = (site / "finance.html").read_text(encoding="utf-8")
    for group in FINANCE_METRIC_GROUPS:
        if f'href="#{group["anchor"]}"' in finance:
            assert f'id="{group["anchor"]}"' in finance


@pytest.mark.parametrize(
    ("domains", "data", "linked"),
    [
        ({"demography"}, {"status": "present", "coverage": [{"year": 2024}]}, True),
        ({"demography"}, {"status": "present", "coverage": []}, False),
        ({"demography"}, {"status": "upstream_unavailable"}, False),
        ({"demography"}, {"status": "absent"}, False),
        ({"finance"}, {"status": "present", "coverage": [{"year": 2024}]}, False),
    ],
)
def test_overview_links_migration_by_municipality_only_with_data(
    monkeypatch, domains, data, linked
):
    from types import SimpleNamespace


    monkeypatch.setattr(page_index, "demography_migration_data", lambda _context: data)
    route = page_index._overview_migration_route(SimpleNamespace(domains=domains))
    assert ('href="obyvatelstvo.html#stehovani"' in route) is linked
