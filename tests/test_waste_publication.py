"""The waste page of a published composition (issue #74)."""

import csv
import html
import json
import re

import pytest

from municipal_framework import publication_composition as pc
from municipal_framework import waste, waste_publication
from municipal_framework.publication_pages import overview_cards
from municipal_framework.publication_pages import waste as page_waste
from tests.test_waste import FOCUS
from tests.test_waste_composition import _compose, waste_run  # noqa: F401


def _row(metric, year, value, median=None, *, peers=10, status="validated", incomplete=0):
    cells = {"focus_value": value, "peer_p25": median, "peer_median": median, "peer_p75": median}
    return {
        "metric": metric, "year": str(year), **cells, "peer_count": str(peers),
        "peers_with_possibly_incomplete_costs": str(incomplete),
        "statistics": "distribution" if median is not None else "named_peers_only",
        "metric_status": {
            field: {
                "evidence_id": f"waste:{metric}-{year}-{field}", "status": status,
                "consumption_status": status, "usable": item is not None,
            }
            for field, item in cells.items()
        },
    }


def _highlight(comparison, *, limitations="", corrections=(), peers=10, **more):
    count = {"evidence_id": "waste:S", "status": "validated", "consumption_status": "validated",
             "usable": True}
    return {
        "window": {"first": 2021, "last": 2022}, "comparison": comparison, "members": [],
        "selection": {
            "peer_count": peers, "effective_radius_km": 50.0, "population_band": [500, 1500],
            "baseline_year": 2021, "metric_status": {"peer_count": count},
        },
        "finance": [{"year": "2022", "limitations": limitations}],
        "corrections": list(corrections), "quantities": [], **more,
    }


class Context:
    town, code, domains = "Testov", FOCUS, ["waste"]
    effective_horizon = 2040

    def __init__(self, highlight):
        self.highlights = {"waste": highlight}
        self.claims = []

    def scope_note(self, _domain):
        return {"status": "complete", "requested": {}, "actual": {}, "issues": [],
                "limitations": [], "unavailable_areas": []}

    def add_claim(self, _page, _section, label, **kwargs):
        self.claims.append((label, kwargs))


def _text(page):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page))).replace("\xa0", " ")


def _page(highlight):
    context = Context(highlight)
    return _text(page_waste.build_waste_page(context)["body"]), context


BASE = [
    _row("municipal_waste_kg", 2022, 400.0, 350.0), _row("mixed_waste_kg", 2022, 200.0, 180.0),
    _row("net_contribution_czk", 2022, 500.0, 600.0, incomplete=2),
]


def test_summary_compares_with_the_median_and_every_number_has_a_claim():
    text, context = _page(_highlight(BASE))
    assert "400 kg komunálního odpadu, z toho 200 kg směsného" in text
    assert "obvykle 350 a 180 kg" in text and "Obvyklý doplatek je 600 Kč" in text
    assert "Počet takových obcí v roce 2022: 2." in text
    assert {kwargs["value"] for _label, kwargs in context.claims} >= {400, 200, 350, 180, 500, 600}
    for absent in ("vlastní organizaci. Pokud", "záporný", "zdarma", "opravil", "Území obce se"):
        assert absent not in text


@pytest.mark.parametrize(
    ("limitation", "expected"),
    [
        (waste.COSTS_INCOMPLETE, "je skutečný doplatek vyšší (2022)"),
        (waste.COSTS_NOT_VISIBLE, "doplatek proto neuvádíme (2022)"),
        (waste.REVENUE_HIGHER, "Příjmy z odpadů byly vyšší než výdaje (2022)"),
        (waste.NO_FEE, "Neznamená to, že je svoz zdarma"),
    ],
    ids=["hidden", "not_visible", "revenue_higher", "no_fee"],
)
def test_note_appears_only_with_its_limitation(limitation, expected):
    assert expected in _page(_highlight(BASE, limitations=limitation))[0]
    assert expected not in _page(_highlight(BASE))[0]


def test_hidden_costs_are_not_repeated_when_the_costs_are_not_visible():
    both = f"{waste.COSTS_INCOMPLETE};{waste.COSTS_NOT_VISIBLE}"
    text = _page(_highlight(BASE[:2], limitations=both))[0]
    assert "neuvádíme (2022)" in text and "je skutečný doplatek vyšší" not in text


@pytest.mark.parametrize(
    ("peers", "expected"),
    [(0, "není žádná podobně velká obec"), (3, "je do 50 km jen 3")],
    ids=["none", "few"],
)
def test_municipality_without_comparison_says_why(peers, expected):
    rows = [_row("mixed_waste_kg", 2022, 200.0, peers=peers)]
    text, _ = _page(_highlight(rows, peers=peers))
    assert expected in text
    assert "200 kg směsného odpadu" in text
    assert "medián" not in text and "obvykle" not in text
    assert "Kolik obec na odpady doplatila, z dostupných údajů nejde určit" in text


def test_negative_contribution_is_described_not_shown_as_a_payment():
    rows = [_row("net_contribution_czk", 2022, -50.0, 600.0)]
    text, context = _page(_highlight(rows, limitations=waste.REVENUE_HIGHER))
    assert "byly v roce 2022 vyšší než výdaje, obec tedy nedoplácela" in text
    assert "doplatila" not in text
    assert "vyšší než výdaje" in overview_cards.build_waste_overview_card(context)


def test_unusable_value_is_a_dash_and_does_not_reach_the_csv():
    rows = [*BASE, _row("paper_kg", 2022, 20.0, 25.0)]
    rows[-1]["metric_status"]["focus_value"]["usable"] = False
    data = waste_publication.waste_data(_highlight(rows))
    assert waste_publication.cell(data, "paper_kg", 2022)["value"] is None
    (paper,) = [row for row in waste_publication.csv_rows(data) if row["metric"] == "paper_kg"]
    assert paper["value"] == "" and paper["peer_median"] == 25


def test_years_without_a_contribution_do_not_claim_a_higher_one():
    limitations = f"no_current_expenditure_on_waste_paragraphs;{waste.COSTS_INCOMPLETE}"
    text, _ = _page(_highlight([_row("mixed_waste_kg", 2022, 200.0)], limitations=limitations))
    assert "je skutečný doplatek vyšší" not in text
    assert "Doplatek neuvádíme za roky 2021, 2022" in text


def test_selected_municipalities_without_data_are_not_called_too_few():
    text, _ = _page(_highlight([_row("mixed_waste_kg", 2022, 200.0, peers=4)], peers=8))
    assert "do 50 km 8, ale použitelné údaje má nejvýš 4 z nich" in text


@pytest.mark.parametrize("reason", ["territorial_change_in_window", "area_unavailable_in_window"])
def test_territory_change_is_stated_only_when_proven(reason):
    text, _ = _page(_highlight(BASE, focus_territorial_change_year=2022,
                               focus_territorial_change_reason=reason))
    assert "Území obce se v roce 2022 změnilo" in text
    assert ("nejde ověřit" in text) == (reason != "territorial_change_in_window")


def test_small_quantity_is_not_shown_as_zero():
    rows = [*BASE, _row("textile_kg", 2022, 0.3, 0.02), _row("metal_kg", 2022, 0.0, 1.0)]
    text, _ = _page(_highlight(rows))
    assert "0,3 kg" in text and "méně než 0,1 kg" in text and " 0 kg" in text


def test_large_change_of_a_material_is_not_read_as_behaviour():
    rows = [*BASE, _row("metal_kg", 2021, 0.2), _row("metal_kg", 2022, 32.0),
            _row("glass_kg", 2021, 10.0), _row("glass_kg", 2022, 15.0)]
    text, _ = _page(_highlight(rows))
    assert "Vytříděný kov: 0,2 kg na obyvatele v roce 2021 a 32 kg v roce 2022" in text
    assert "Vytříděné sklo:" not in text


def test_no_usable_value_leaves_no_numbers_and_no_card():
    context = Context(_highlight([_row("mixed_waste_kg", 2022, None)]))
    assert "nejsou v této edici k dispozici" in page_waste.build_waste_page(context)["body"]
    assert overview_cards.build_waste_overview_card(context) == ""


def test_published_site_has_the_page_card_notes_and_csv(tmp_path, waste_run):  # noqa: F811
    _compose(tmp_path, waste_run[0])
    site = tmp_path / "site"
    pc.publish_composition(tmp_path / "out", site)
    text = _text((site / "odpady.html").read_text(encoding="utf-8"))
    assert "2022: hlášeno 450 kg, započteno 400 kg" in text
    assert "CC BY 4.0" in text and "odpad z povodní (jine)" in text
    assert "Obec 200001" in text
    index = (site / "index.html").read_text(encoding="utf-8")
    assert "Kolik odpadu vyprodukujeme?" in index
    with (site / waste_publication.CSV_PATH).open(encoding="utf-8-sig") as stream:
        rows = list(csv.DictReader(stream))
    assert {row["record_type"] for row in rows} == {
        "comparison", "quantity", "budget", "peer_member"
    }
    assert not any(row["value"] for row in rows if row["record_type"] == "peer_member")
    evidence = json.loads((site / "evidence-public.json").read_text(encoding="utf-8"))
    assert evidence["withheld_peer_finding_count"] > 0
    assert not [f["id"] for f in evidence["findings"] if "Obec 20000" in str(f.get("definition"))]
    assert any(f["id"].startswith(f"waste:WASTE-{FOCUS}-") for f in evidence["findings"])
    with (site / "finding-register.csv").open(encoding="utf-8-sig") as stream:
        reasons = [row["exclusion_reason"] for row in csv.DictReader(stream)]
    assert reasons.count("single_value_of_compared_municipality") == (
        evidence["withheld_peer_finding_count"]
    )
