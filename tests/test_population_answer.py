"""The answer at the top of the population page and its scenario table (issue #122)."""

import re
from types import SimpleNamespace

import pytest

from municipal_framework import age_composition_publication as age
from municipal_framework import migration_publication as migration
from municipal_framework.publication_pages import demography_scenarios as scenarios
from municipal_framework.publication_pages import population_answer as page
from municipal_framework.publication_pages import population_peers


def _plain(html):
    text = re.sub(r"<[^>]+>", " ", html).replace("\xa0", " ")
    return re.sub(r"\s+([.,])", r"\1", re.sub(r"\s+", " ", text)).strip()


def _shown(years, *, breaks=None, outlook=None, missing=()):
    """Text for 1,000 residents in 2020 and ``{year: (natural, migration, residual)}``."""
    change = sum(value for causes in years.values() for value in causes if value is not None)
    values = {
        "observed_start_population": 1000, "observed_end_population": 1000 + change,
        "observed_population_change": change,
    }
    rows = [{"municipality_code": "1", "year": "2020"}] + [
        {"municipality_code": "1", "year": str(year),
         **dict(zip(page.CAUSES, causes, strict=True))}
        for year, causes in years.items()
    ]
    claims = []

    def claim(_page, _section, label, **fields):
        claims.append((label, fields["value"]))

    context = SimpleNamespace(
        code="1", all_findings={}, add_claim=claim, defer_claim=claim,
        historical_rows=lambda *_args: rows, first_finding=lambda *_args, **_fields: {"id": "x"},
        highlight_gate=lambda _domain, metric, **_format: {
            "value": None if metric in missing else values[metric],
            "usable": metric not in missing, "display": "", "status": "observed",
        },
    )
    highlights = {
        "observed_start_year": 2020, "observed_end_year": max(years), "breaks": breaks or {},
    }
    return _plain(page.build_answer(context, "obyvatelstvo", highlights, outlook or {})), claims


def test_the_past_change_is_explained_by_births_deaths_and_moves():
    text, claims = _shown({2021: (-5, -7, -3), 2022: (-2, 1, 0)}, breaks={"census": [2021]})
    assert "Proč lidí ubylo? Od konce roku 2020 zemřelo o 7 lidí víc, než se narodilo" in text
    assert "odstěhovalo se o 6 lidí víc, než přistěhovalo" in text
    assert "O 3 lidi počet snížila oprava, kterou statistici udělali podle sčítání lidu" in text
    assert ("Saldo stěhování (2021–2022)", -6) in claims


@pytest.mark.parametrize(("years", "breaks", "phrase"), [
    ({2021: (4, 1, 0)}, {}, "Proč lidí přibylo? Od konce roku 2020 se narodilo o 4 lidi víc, než"),
    ({2021: (4, 1, 0)}, {}, "přistěhovalo se o 1 člověka víc, než odstěhovalo"),
    ({2021: (0, -5, 0)}, {}, "se narodilo stejně lidí, jako zemřelo"),
    # A residual outside a census, or in a year with a change of the territory, has no known cause.
    ({2022: (0, 0, 9), 2021: (0, 0, 0)}, {"census": [2021]}, "roční data nevysvětlují"),
    ({2021: (0, 0, 9)}, {"census": [2021], "territorial": [2021]}, "roční data nevysvětlují"),
])
def test_the_explanation_follows_the_data(years, breaks, phrase):
    assert phrase in _shown(years, breaks=breaks)[0]


def test_no_cause_is_named_when_a_year_is_missing():
    text, _claims = _shown({2021: (-5, None, 0), 2022: (-1, -1, 0)})
    assert "Proč lidí" not in text and "−7 lidí" in text


def test_a_missing_number_is_stated():
    text, _claims = _shown({2021: (-5, 0, 0)}, missing=("observed_population_change",))
    assert "Údaj není v ověřených datech k dispozici" in text and "Proč lidí" not in text
    assert "Kolik lidí tu může žít v budoucnu, tento výpočet neobsahuje" in text


def _scenario(population, year=2040):
    return {"closing_population": population, "year": year, "usable": True}


def test_the_outlook_gives_the_main_scenario_and_the_range_of_the_others():
    outlook = {
        "recent": _scenario(904), "zero": _scenario(951), "stress": _scenario(702),
        # Another last year cannot be compared.
        "long": _scenario(100, 2035),
    }
    text, claims = _shown({2021: (0, 0, 0)}, outlook=outlook)
    assert "v roce 2040 asi 900 lidí" in text
    assert "Podle ostatních scénářů 700 až 950" in text
    assert len([label for label, _value in claims if label.startswith("Obyvatelé ve")]) == 3


def test_another_scenario_is_used_when_the_usual_main_one_is_missing():
    text, _claims = _shown({2021: (0, 0, 0)}, outlook={"zero": _scenario(951)})
    assert "asi 950 lidí Ve scénáři „Bez přistěhování a vystěhování“" in text
    assert "tento výpočet neobsahuje" not in text and "ostatních" not in text


@pytest.mark.parametrize(("constant", "value", "expected"), [
    (True, 5, "same"), (False, 5, "vary"), (False, None, None),
])
def test_unknown_migration_is_not_called_changing(constant, value, expected):
    levels = {"recent": {"arrivals": {"value": value, "constant": constant}}}
    assert scenarios._migration_years(levels) == expected


def _level(value):
    return {"value": value, "constant": True}


def _levels(**balances):
    return {
        name: {"arrivals": _level(10), "departures": _level(10 - value),
               "net_migration": _level(value)}
        for name, value in balances.items()
    }


def test_the_scenario_table_starts_with_the_most_residents():
    known = {"recent": _scenario(904), "stress": _scenario(702), "zero": _scenario(951)}
    table = scenarios._outcomes(known, _levels(recent=-7, stress=-20, zero=0))
    assert [row[-1] for row in table["rows"]] == ["950", "900", "700"]
    assert [row[3] for row in table["rows"]] == ["0", "−7", "−20"]
    assert table["last_column"] == "Lidí v roce 2040"


def test_scenarios_with_different_last_years_name_them():
    known = {"recent": _scenario(904), "stress": _scenario(None, 2035)}
    table = scenarios._outcomes(known, {})
    assert table["last_column"] == "Lidí na konci scénáře"
    assert [row[1:] for row in table["rows"]] == [["—", "—", "—", "900 (2040)"], ["—"] * 4]


@pytest.mark.parametrize(("births", "decides"), [(890, True), (500, False)])
def test_migration_decides_only_when_other_assumptions_change_less(births, decides):
    known = {
        "recent": _scenario(904), "recent_fertility3": _scenario(births), "stress": _scenario(702),
    }
    levels = _levels(recent=-7, recent_fertility3=-7, stress=-20)
    assert scenarios._migration_decides(known, levels) is decides


def _flow(year, origin, destination, moves, name="Nová Ves"):
    return {
        "year": year, "origin_code": origin, "destination_code": destination, "moves": moves,
        "origin_name": name, "destination_name": name, "status": "observed", "source_id": "s",
    }


def _table(flows, years=(2024, 2025)):
    coverage = [
        {"year": year, "direction": direction, "status": "observed", "source_id": "s"}
        for year in years for direction in ("in", "out")
    ]
    html, claims = migration.migration_table(
        flows, coverage, "1", "Obec", {"s"}, {}, page="p", section="s", flow_href="f.csv",
    )
    return _plain(html), claims


def test_municipalities_with_the_same_name_keep_their_code():
    text, _claims = _table([_flow(2024, "2", "1", 5), _flow(2024, "3", "1", 4)])
    assert "Nová Ves (2)" in text and "Nová Ves (3)" in text
    assert "(2)" not in _table([_flow(2024, "2", "1", 5)])[0]


def test_sums_over_different_years_are_not_subtracted():
    flows = [_flow(2024, "2", "1", 5), _flow(2025, "2", "1", 5), _flow(2024, "1", "2", 3)]
    text, claims = _table(flows)
    assert "Nová Ves 10 3 —" in text and "odstěhovalí: doloženo 1 z 2 let (2024)" in text
    assert not [claim for claim in claims if claim["kind"] == "migration_balance"]
    text, claims = _table([*flows, _flow(2025, "1", "2", 9)])
    assert "Nová Ves 10 12 −2" in text and "Pokrytí:" in text and "Za které roky" not in text
    assert [c["value"] for c in claims if c["kind"] == "migration_balance"] == [-2]


@pytest.mark.parametrize(("start", "end", "shown"), [
    (2158.9, 2213.2, (2160, 2210, 50)), (105.1, 114.9, (105, 115, 10)), (104, 96, (104, 96, -8)),
])
def test_an_age_card_is_the_difference_of_its_displayed_numbers(start, end, shown):
    group = {"start": start, "end": end, "change": end - start}
    cards = age._cards({"age_65_plus": group, "children_0_14": {**group, "change": None}})
    assert [(c["label"], c["start"], c["end"], c["change"]) for c in cards] == [
        ("Senioři 65+", *shown)
    ]


def test_a_difference_of_incomplete_numbers_is_registered_as_limited():
    flows = [_flow(2024, "2", "1", 5), _flow(2024, "1", "2", 3)]
    statuses = {claim["status"] for claim in _table(flows)[1] if claim["kind"] in {
        "migration_balance", "migration_aggregate",
    }}
    assert statuses == {"reproduced_with_limitations"}


@pytest.mark.parametrize(("years", "linked"), [([2040], True), ([2030], False), ([], False)])
def test_the_link_to_the_overview_needs_its_outlook(years, linked):
    context = SimpleNamespace(
        domains=["housing"], effective_horizon=2040, peer_migration={"available": True},
        scenario_series=[{"year": year} for year in years],
    )
    assert population_peers._has_country_comparison(context) is linked
