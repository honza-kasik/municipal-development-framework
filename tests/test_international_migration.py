"""Moves across the state border: all moves of a municipality without the domestic ones."""

import csv
import json

import pytest

from municipal_framework import composition, demography, run_store
from municipal_framework.cz.international_migration import (
    FIELDS,
    acquire_district,
    build_international_findings,
    build_international_migration,
)
from municipal_framework.domain_statuses import MissingForeignMoves
from municipal_framework.publication_composition import (
    publish_composition,
    verify_composition_publication,
)
from municipal_framework.status_rules import Value
from tests import test_composition as ct
from tests.test_demography_migration import _payload
from tests.test_publication_composition import _csv_text, _make_migration_demography

TOWN, NEIGHBOUR = "111111", "222222"
# All moves of the town: 10 in and 6 out; of its neighbour: 5 in and 9 out.
ALL_MOVES = {(TOWN, "110400"): 10, (TOWN, "110500"): 6,
             (NEIGHBOUR, "110400"): 5, (NEIGHBOUR, "110500"): 9}
# Within Czechia: the town 7 in and 6 out, the neighbour 4 in and 7 out.
DOMESTIC = {TOWN: [(NEIGHBOUR, 7, 6)], NEIGHBOUR: [(TOWN, 4, 7)]}
# Across the border: the town 3 in and 0 out, the neighbour 1 in and 2 out.
DISTRICT = {"5403WZCI": {"1": 3, "2": 1}, "5404WCIZ": {"1": 2}}


def write_sources(folder, *, everything=ALL_MOVES, domestic=DOMESTIC, district=DISTRICT,
                  code="7105"):
    """Files of one district with two municipalities for the year 2025."""
    files = {
        "csu_municipality_orp": "kodcis1,chodnota1,kodcis2,chodnota2\n" + "".join(
            f"65,{number},43,{place}\n"
            for number, place in ((code, TOWN), (code, NEIGHBOUR), ("9999", "333333"))
        ),
        "OBY06": "IndicatorType,POHL2,CasR,UZ01234B,Hodnota\n" + "".join(
            f"{indicator},{sex},2025,{'CZ01' if code == '1000' else code},{value}\n"
            for indicator, values in district.items() for sex, value in values.items()
        ),
        # The published file has a space after the name of the last column.
        "mos_2025": "rok,kodukaz,koduzemi,hodnota \n2025,110900,111111,100\n" + "".join(
            f"2025,{indicator},{place},{value}\n"
            for (place, indicator), value in everything.items()
        ),
    }
    for place, pairs in domestic.items():
        files[f"mobility_{place}_2025"] = json.dumps(_payload(place, pairs, totals=[
            sum(pair[position] or 0 for pair in pairs) for position in (1, 2)
        ]) if None not in pairs[0] else {
            "kodUzemi": place, "celkemDojizdejicich": 4, "celkemVyjizdejich": 7,
            "celkovyRozdil": -3,
            "proudList": [{"kodUzemi": pairs[0][0], "dojizdejiciPocet": pairs[0][1],
                           "vyjizdejiciPocet": pairs[0][2], "rozdil": -3}],
        })
    paths = {}
    for name, text in files.items():
        paths[name] = folder / name
        paths[name].write_text(text, encoding="utf-8")
    return paths


OWN_MOVES = {(2025, "in"): 7, (2025, "out"): 6}


def build(paths, years=(2025,), available=(2025,), own=OWN_MOVES):
    rows, issues = build_international_migration(paths, TOWN, list(years), list(available), own)
    return {(row["year"], row["direction"]): row for row in rows}, issues


def test_moves_abroad_are_all_moves_without_the_domestic_ones(tmp_path):
    rows, issues = build(write_sources(tmp_path))
    arrivals, departures = rows[2025, "in"], rows[2025, "out"]
    assert (arrivals["all_moves"], arrivals["domestic_moves"]) == (10, 7)
    assert arrivals["international_moves"] == 3
    assert (arrivals["district_calculated"], arrivals["district_published"]) == (4, 4)
    assert arrivals["status"] == Value.CALCULATED
    assert arrivals["source_ids"].split(";") == [
        "mos_2025", "mobility_111111_2025", "OBY06", "csu_municipality_orp",
        "mobility_222222_2025",
    ]
    # Nobody left abroad: a calculated zero is a known number.
    assert departures["international_moves"] == 0
    assert departures["status"] == Value.CALCULATED
    assert issues == []


def test_prague_has_another_code_in_the_district_figures(tmp_path):
    rows, _issues = build(write_sources(tmp_path, code="1000"))
    assert rows[2025, "in"]["international_moves"] == 3


@pytest.mark.parametrize("change,direction,status,reason", [
    ({"everything": ALL_MOVES | {(NEIGHBOUR, "110400"): 6}}, "in",
     Value.REJECTED, MissingForeignMoves.MISMATCH),
    ({"everything": ALL_MOVES | {(TOWN, "110400"): 6}}, "in",
     Value.REJECTED, MissingForeignMoves.NEGATIVE),
    ({"domestic": {TOWN: DOMESTIC[TOWN], NEIGHBOUR: [(TOWN, None, 7)]}}, "in",
     Value.UNAVAILABLE, MissingForeignMoves.INCOMPLETE),
    ({"district": {"5404WCIZ": {"1": 2}}}, "in",
     Value.UNAVAILABLE, MissingForeignMoves.NO_DISTRICT_TOTAL),
])
def test_one_direction_stays_usable_when_the_other_fails(
    tmp_path, change, direction, status, reason
):
    rows, issues = build(write_sources(tmp_path, **change))
    failed = rows[2025, direction]
    assert (failed["status"], failed["reason"]) == (status, reason)
    assert failed["international_moves"] is None
    assert rows[2025, "out"]["international_moves"] == 0
    assert [(issue["year"], issue["direction"], issue["reason"]) for issue in issues] == [
        (2025, direction, reason)
    ]


@pytest.mark.parametrize("missing,reason", [
    ("OBY06", MissingForeignMoves.NO_DISTRICT_TOTAL),
    ("csu_municipality_orp", MissingForeignMoves.NO_DISTRICT_TOTAL),
    ("mos_2025", MissingForeignMoves.INCOMPLETE),
    ("mobility_222222_2025", MissingForeignMoves.INCOMPLETE),
])
def test_a_missing_source_gives_no_number(tmp_path, missing, reason):
    paths = write_sources(tmp_path)
    del paths[missing]
    rows, _issues = build(paths)
    assert {row["reason"] for row in rows.values()} == {reason}
    assert {row["international_moves"] for row in rows.values()} == {None}


def test_a_broken_source_is_reported_and_does_not_stop_the_run(tmp_path):
    paths = write_sources(tmp_path, everything=ALL_MOVES | {(TOWN, "110400"): "x"})
    rows, issues = build(paths)
    assert rows[2025, "in"]["status"] == Value.UNAVAILABLE
    assert issues[0]["check"] == "international_migration_source_rejected"
    assert issues[0]["source"] == "mos_2025"


def test_a_year_without_domestic_moves_is_not_a_zero_nor_an_error(tmp_path):
    rows, issues = build(write_sources(tmp_path), years=(2024, 2025))
    assert rows[2024, "in"]["reason"] == MissingForeignMoves.NO_DOMESTIC_DATA
    assert rows[2024, "in"]["international_moves"] is None
    assert rows[2025, "in"]["international_moves"] == 3
    assert issues == []


def test_domestic_moves_that_were_not_accepted_give_no_number(tmp_path):
    rows, _issues = build(write_sources(tmp_path), own={(2025, "out"): 6})
    assert rows[2025, "in"]["reason"] == MissingForeignMoves.INCOMPLETE
    assert rows[2025, "out"]["international_moves"] == 0


def test_an_unreadable_list_of_years_is_not_a_year_without_data(tmp_path):
    rows, issues = build_international_migration(write_sources(tmp_path), TOWN, [2025], None, {})
    assert {row["reason"] for row in rows} == {MissingForeignMoves.UNKNOWN_YEARS}
    assert issues == []


def test_missing_responses_of_the_district_are_reported_once_a_year(tmp_path):
    def acquire(sources, _cache, **_options):
        return {}, {}, {name: "Timed out" for name in sources if name.endswith("2025")}

    paths = write_sources(tmp_path)
    paths |= {"mos_2024": paths["mos_2025"], f"mobility_{TOWN}_2024": paths["OBY06"]}
    _paths, _manifest, missing = acquire_district(
        paths, TOWN, [2024, 2025], tmp_path, offline=True, refresh=False,
        acquire_func=acquire,
    )
    assert list(missing) == ["mobility_district_2025"]
    assert "mobility_222222_2025" in missing["mobility_district_2025"]


def test_only_the_other_municipalities_of_the_district_are_acquired(tmp_path):
    asked = []

    def acquire(sources, _cache, **_options):
        asked.extend(sources)
        return {}, {}, {}

    options = {"offline": True, "refresh": False, "acquire_func": acquire}
    # The town itself has no sources for 2024, so its neighbours are not needed either.
    acquire_district(write_sources(tmp_path), TOWN, [2024, 2025], tmp_path, **options)
    assert asked == ["mobility_222222_2025"]
    assert acquire_district({}, TOWN, [2025], tmp_path, **options) == ({}, {}, {})


def test_the_demography_run_writes_the_numbers_and_replays_them(tmp_path, monkeypatch):
    available = write_sources(tmp_path)
    for name, text in {
        "mos_territories": "koduzemi,obec,platiod,platido,okres,soorp\n"
        "111111,Testov,2000,9999,Okres,ORP\n222222,Soused,2000,9999,Okres,ORP\n",
        "mos_indicators": "kodukaz,nazev,mj,platiod,platido,okruh,zdroj,verifikace_csu,metodika\n"
        "110900,Stav,osoba,2000,9999,,,ano,\n110400,Pristehovali,osoba,2000,9999,,,ano,\n"
        "110500,Vystehovali,osoba,2000,9999,,,ano,\n",
        "mobility_timeinfo_111111": "[2025]",
    }.items():
        available[name] = tmp_path / name
        available[name].write_text(text, encoding="utf-8")

    requested = []

    def acquire(inputs, *_args, **_options):
        requested.extend(inputs)
        paths = {key: available[key] for key in inputs if key in available}
        manifest = {key: {"sha256": run_store.file_sha256(path)} for key, path in paths.items()}
        return paths, manifest, {key: "Unavailable" for key in inputs if key not in available}

    monkeypatch.setattr(demography, "acquire", acquire)
    requested.clear()
    result, _reused = demography.run(
        TOWN, district=None, first=2025, last=2025, horizon=None, out=tmp_path / "without",
        cache=tmp_path / "cache", offline=True, abroad=False,
    )
    folder = tmp_path / "without" / result["result_directory"]
    written = (folder / "international_migration.csv").read_text("utf-8").splitlines()
    assert written == [",".join(FIELDS)]
    assert not {"OBY06", "mobility_222222_2025"} & set(requested)
    results = []
    for name in ("first", "second"):
        result, _reused = demography.run(
            TOWN, district=None, first=2025, last=2025, horizon=None, out=tmp_path / name,
            cache=tmp_path / "cache", offline=True,
        )
        folder = tmp_path / name / result["result_directory"]
        results.append((folder / "international_migration.csv").read_bytes())
    assert results[0] == results[1]
    rows = list(csv.DictReader(results[0].decode().splitlines()))
    assert [row["international_moves"] for row in rows] == ["3", "0"]
    findings = json.loads((folder / "evidence.json").read_text(encoding="utf-8"))["findings"]
    assert {"MIG-ABROAD-2025-IN": 3, "MIG-ABROAD-2025-OUT": 0}.items() <= {
        finding["id"]: finding.get("value") for finding in findings
    }.items()


def published_rows():
    """All and domestic moves that fit the coverage of ``_make_migration_demography``."""
    return [
        dict.fromkeys(FIELDS, "") | {
            "year": year, "direction": direction, "all_moves": domestic + abroad,
            "domestic_moves": domestic, "international_moves": abroad,
            "status": "calculated",
            "source_ids": f"mos_2025;mobility_111111_{year};mobility_222222_{year}",
        }
        for year, direction, domestic, abroad in (
            (2024, "in", 54, 9), (2024, "out", 40, 2), (2025, "in", 134, 4), (2025, "out", 192, 1),
        )
    ]


def publish(folder, monkeypatch, rows):
    """Website of a run that has the given rows next to the domestic moves."""
    make = ct.make_demography

    def with_abroad(workspace, **options):
        options["extra_files"]["international_migration.csv"] = _csv_text(FIELDS, rows)
        options["sources"] |= {
            f"mobility_222222_{year}": {
                "url": f"https://example.test/neighbour?TimeExtent={year}",
                "sha256": str(year) * 16,
            } for year in (2024, 2025)
        }
        options["findings"] += build_international_findings(rows)
        return make(workspace, **options)

    monkeypatch.setattr(ct, "make_demography", with_abroad)
    _make_migration_demography(folder)
    composition.run(
        ct.NAME, district=ct.DISTRICT, domains=["demography"], runs_root=folder / "runs",
        out=folder / "composition", to=2030, offline=True,
    )
    publish_composition(folder / "composition", folder / "site")
    assert verify_composition_publication(folder / "site") == []
    page = (folder / "site" / "obyvatelstvo.html").read_text(encoding="utf-8")
    _before, found, rest = page.partition('id="stehovani-cizina"')
    return page, rest.partition("</section>")[0] if found else None


def test_the_page_shows_moves_abroad_next_to_the_domestic_ones(tmp_path, monkeypatch):
    page, section = publish(tmp_path, monkeypatch, published_rows())
    assert "celkem <strong>13</strong>" in section
    assert "vystěhovalých do ciziny <strong>3</strong>" in section
    assert "přes hranice tak obec získala 10 lidí" in section
    assert "v rámci Česka ztratila 44 lidí" in section
    assert "<svg" in section and "<table" in section
    assert "Starší roky tu nejsou" not in section
    assert 'href="#stehovani-cizina">v samostatné části' in page
    with (tmp_path / "site/data/international-migration.csv").open(encoding="utf-8") as stream:
        assert [row["international_moves"] for row in csv.DictReader(stream)] == [
            "9", "2", "4", "1",
        ]
    with (tmp_path / "site/claim-register.csv").open(encoding="utf-8") as stream:
        claims = {row["label"]: row for row in csv.DictReader(stream)}
    total = claims["Přistěhovalí z ciziny (celkem)"]
    assert total["value"] == "13"
    assert "demography:MIG-ABROAD-2024-IN" in json.dumps(total)
    # Sources of the neighbours are in the register, but do not fill the table for readers.
    register = (tmp_path / "site/data/sources-public.json").read_text("utf-8")
    method = (tmp_path / "site/zdroje-metodika-a-omezeni.html").read_text("utf-8")
    assert "example.test/neighbour?TimeExtent=2025" in register
    assert "example.test/neighbour" not in method
    inventory = json.loads((tmp_path / "site/distribution-inventory.json").read_text("utf-8"))
    component = next(
        item for item in inventory["components"]
        if "data/international-migration.csv" in item["paths"]
    )
    assert "Český statistický úřad" in component["attribution"]
    assert component["rights_status"] == "source_terms_verification_pending_owner_release"


def test_a_year_with_an_unusable_number_is_left_out_of_the_sums(tmp_path, monkeypatch):
    rows = published_rows()
    rows[0] |= {"international_moves": "", "status": "rejected",
                "reason": MissingForeignMoves.MISMATCH}
    _page, section = publish(tmp_path, monkeypatch, rows)
    assert "Za rok 2025 bylo přistěhovalých z ciziny celkem <strong>4</strong>" in section
    assert "<svg" not in section and "<table" in section
    assert "Chybí rok 2024:" in section


def test_years_that_are_not_published_give_no_section(tmp_path, monkeypatch):
    rows = [row | {"international_moves": "", "status": "unavailable",
                   "reason": MissingForeignMoves.NO_DOMESTIC_DATA} for row in published_rows()]
    page, section = publish(tmp_path, monkeypatch, rows)
    assert section is None
    assert "stehovani-cizina" not in page
    assert "Stěhování do ciziny a z ciziny tu není." in page


def test_the_page_says_when_no_year_can_be_used(tmp_path, monkeypatch):
    rows = [row | {"international_moves": "", "status": "unavailable"}
            for row in published_rows()]
    _page, section = publish(tmp_path, monkeypatch, rows)
    assert "Nedostupné" in section and "<table" not in section
