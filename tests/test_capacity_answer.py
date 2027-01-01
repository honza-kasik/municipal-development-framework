"""The answer of the capacity page: what fits on the land, what is needed and at what pace."""

import re
from types import SimpleNamespace

import pytest

from municipal_framework.publication_pages import capacity_answer as page
from municipal_framework.publication_pages import spatial_capacity
from municipal_framework.publication_parts import render_body


def text(html):
    spaced = re.sub(r"</?(?:p|li|ul|h\d|div|span)\b[^>]*>", " ", str(html))
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", spaced).replace("\xa0", " ")).strip()


def need(least, most, *, population=None, households=None):
    def row(value, loss):
        return {"dwellings": value, "loss": loss, "evidence_ids": [], "source": "upstream:x"}

    return {
        "least": row(least, 0), "most": row(most, 0.01), "period": "roky 2026–2040", "years": 15,
        "text": page.cz_about_range(least, most), "scenario": "Hlavní",
        "population": population and {
            "dwellings": population, "loss": 0.005, "scenario": "Vyšší", "source": "upstream:y",
        },
        "households": households and {"dwellings": households, "evidence_ids": []},
    }


def variant(gross, net=(None, None), replaced=(None, None)):
    return {"gross": gross, "net": net, "replaced": replaced, "evidence_id": None}


def answer(central, need_, *, low=100, high=900):
    found = {
        "low": variant(low), "central": central, "high": variant(high),
        "span": None if None in (low, high) else page.cz_about_range(low, high), "need": need_,
        "need_calculated": bool(need_),
        "verdict": need_ and page.verdict(central, need_),
    }
    return {**found, "doubts": page.doubts(found)}


def context(assumptions=(), highlights=None, findings=None):
    claims = []
    findings = findings or {}
    return SimpleNamespace(
        claims=claims, highlights={"spatial-capacity": highlights or {}},
        upstream_rows=lambda _domain, _name: list(assumptions),
        first_finding=lambda _domain, field: {"id": field, "value": findings[field]}
        if field in findings else None,
        usable_evidence_ids=lambda ids: [name for name in ids if name],
        defer_claim=lambda _page, _section, label, **fields: claims.append(
            (label, fields["value"])
        ),
    )


def enough(data, **inputs):
    return text(page.build_enough(context(**inputs), "kapacita", "Bude to stačit?", "a", data))


@pytest.mark.parametrize(("central", "range_", "expected", "phrase"), [
    (500, (10, 480), "covers", "vešlo i nejvíc bytů"),
    (480, (10, 480), "covers", "vešlo i nejvíc bytů"),
    (300, (10, 480), "partly", "Záleží na tom, kolik bytů zanikne"),
    (300, (350, 480), "short", "plochy nestačily"),
    (300, (0, 0.2), "none", "není potřeba stavět žádné nové byty"),
])
def test_land_is_enough_only_as_far_as_the_numbers_say(central, range_, expected, phrase):
    data = answer(variant(central, net=(central, central)), need(*range_), low=central)
    assert data["verdict"] == expected
    shown = enough(data)
    assert phrase in shown
    assert "Jisté to ale není" not in shown


@pytest.mark.parametrize(("central", "low", "range_", "expected"), [
    (348, 348, (352, 480), "partly"),
    (477, 477, (1, 481), "covers"),
    (500, 476, (1, 480), "covers"),
])
def test_numbers_that_look_the_same_are_not_a_difference(central, low, range_, expected):
    data = answer(variant(central, net=(central, central)), need(*range_), low=low)
    assert data["verdict"] == expected
    assert "low" not in data["doubts"]


def test_dwellings_that_only_replace_existing_ones_make_the_answer_uncertain():
    known = enough(answer(variant(538, (None, 510), (7, 177)), need(1, 480)))
    assert "Jisté to ale není: Až 180 z nových bytů by jen nahradilo" in known
    for replaced in ((None, None), (0, 180)):
        unknown = enough(answer(variant(538, replaced=replaced), need(1, 480)))
        assert "Nevíme přesně, kolik bytů na plochách už stojí" in unknown
        assert "nahradilo ty, které na plochách už stojí" not in unknown
        assert "None" not in known + unknown
    lost = answer(variant(500, (-500, -500), (0, 0)), need(1, 480))
    assert "unknown" in lost["doubts"]


def test_other_needs_are_named_only_when_the_land_does_not_cover_them():
    central = variant(538, (530, 530))
    tight = enough(answer(central, need(1, 480, population=690, households=700)))
    assert "V nízké variantě by se vešlo jen asi 100 bytů" in tight
    assert "víc bytů: ve scénáři „Vyšší“ a při zániku 0,5 % bytů ročně asi 690" in tight
    assert "Při jiné velikosti domácností může být potřeba až 700 bytů" in tight
    roomy = enough(
        answer(variant(800, (800, 800)), need(1, 480, population=690, households=700), low=500)
    )
    assert "Jisté to ale není" not in roomy
    assert "Potřeba ve scénáři „Vyšší“" in roomy  # the chart still shows it


def test_pace_shows_the_real_average_next_to_the_assumption():
    assumed = [
        {"row_type": "scenario_parameter", "scenario_id": "central", "parameter": name, "value": v}
        for name, v in ((page.REALISED, "0.5"), (page.PERIOD, "15.0"))
    ]
    shown = enough(
        answer(variant(538), need(1, 480)), assumptions=assumed,
        findings={page.REAL_PACE: 24.0, page.REAL_TOTAL: 240.0},
    )
    assert "Za posledních 10 let, za která máme údaje, se v celé obci dokončilo" in shown
    assert "průměrně 24 bytů ročně" in shown
    assert "za roky 2026–2040 přibylo asi 360" in shown
    assert "za 15 let zastaví 50 %" in shown
    assert "18 bytů ročně" in shown


def test_missing_inputs_are_stated_and_never_zero():
    shown = enough(answer(variant(538), None, low=None))
    assert "kapacitu nemáme s čím porovnat" in shown
    assert "Kolik bytů se v obci ročně dokončuje, tento výpočet neobsahuje" in shown
    assert "předpokládá, že se za" not in shown
    top = text(page.build_answer(context(), "kapacita", answer(variant(538), None, low=None)))
    assert "nejde říct, jestli plochy stačí" in top
    assert "Podle toho, jak hustě" not in top
    assert "None" not in shown + top


def test_real_average_of_zero_is_a_value():
    found = {page.REAL_PACE: 0.0, page.REAL_TOTAL: 0.0}
    shown = enough(answer(variant(538), need(1, 480)), findings=found)
    assert "V minulosti se v celé obci dokončilo průměrně 0,0 bytů ročně" in shown
    assert "přibylo asi 0" in shown


def test_every_number_of_the_answer_is_registered_in_reading_order():
    records = context()
    page.claim_answer(records, "kapacita", "S", answer(variant(538), need(1, 480, population=690)))
    assert [value for _label, value in records.claims] == [538, 100, 900, 1, 480, 690]


@pytest.mark.parametrize("gross, expected", [(538, [538, 100, 900, 480]), (30, [30, 100, 900, 50])])
def test_overview_registers_only_the_numbers_it_shows(gross, expected):
    records = context()
    least = 1 if gross > 50 else 50
    data = answer(variant(gross), need(least, 480, population=690, households=700))
    page.claim_answer(records, "index", "S", data, brief=True)
    assert [value for _label, value in records.claims] == expected


def test_rejected_capacity_gives_no_answer():
    summary = {"central": {page.GROSS: 538}}
    rejected = {"central": {page.GROSS: {"usable": False}}}
    highlights = {"scenario_summary": summary, "metric_status": rejected}
    assert page.capacity_answer(context(highlights=highlights)) is None


def test_differences_skip_an_assumption_that_some_variant_lacks():
    density, share = page.DIFFERENCES[0][0], page.DIFFERENCES[1][0]
    rows = [
        {"row_type": "scenario_parameter", "scenario_id": name, "parameter": parameter, "value": v}
        for parameter, values in ((density, "12.5 20 30"), (share, "0.65 0.8"))
        for name, v in zip(page.VARIANTS, values.split(), strict=False)
    ]
    found = page.differences(context(assumptions=rows), answer(variant(538), None, high=None))
    assert found == [
        ["Bytů na hektar pro bydlení", "12,5", "20", "30"],
        ["Vešlo by se asi bytů", "100", "540", "—"],
    ]


def test_overview_gives_the_same_result_without_the_reasons():
    def overview(data):
        return text(render_body(
            "outlook_capacity.html", answer=data, section="Kolik", coverage_anchor=None,
            has_map=False,
        ))

    tight = overview(answer(variant(538, (None, 510), (7, 177)), need(1, 480, population=690)))
    assert "asi 540 nových bytů (podle varianty 100 až 900). Ve střední variantě" in tight
    assert "Jisté to ale není, tady je proč" in tight
    assert "690" not in tight and "180" not in tight
    assert "Jisté" not in overview(answer(variant(800, (800, 800)), need(1, 480), low=500))
    assert "Co víme o možnostech výstavby" in overview(None)


@pytest.mark.parametrize("calculated, phrase", [
    (True, "Rozpětí potřeby podle toho, kolik bytů zanikne, z podkladů určit nejde"),
    (False, "Kolik bytů bude potřeba, tento výpočet neobsahuje"),
])
def test_a_need_without_a_range_is_not_called_missing(calculated, phrase):
    data = answer(variant(500), None) | {"need_calculated": calculated}
    shown = [enough(data), text(page.build_answer(context(), "kapacita", data))]
    assert all(phrase in part for part in shown)


def test_a_variant_without_known_gross_capacity_has_no_bar_for_it():
    known = {"label": "A", "values": {spatial_capacity.GROSS: 10, spatial_capacity.EXACT: 4}}
    unknown = {"label": "B", "values": {spatial_capacity.GROSS: None, spatial_capacity.EXACT: 3}}
    for order in ([known, unknown], [unknown, known]):
        bars = {bar[0]: bar[1] for bar in spatial_capacity._bars(order)}
        assert bars == {
            "A: hrubá nová kapacita": 10, "A: přesné dodatečné": 4, "B: přesné dodatečné": 3,
        }
