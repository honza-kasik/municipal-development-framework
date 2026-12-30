"""Population development compared with similar-sized municipalities nearby (issue #41)."""

import csv
import json
import zipfile

import pytest

from municipal_framework import population_peers as pp
from municipal_framework import run_store

FOCUS = "100001"
OPTIONS = dict(pp.DEFAULT_OPTIONS, min_peers=3, distribution_threshold=3)


def _territories(codes, first, last, *, missing=()):
    result = {}
    for code in codes:
        for year in range(first, last + 1):
            if (code, year) not in missing:
                result[code, year] = (f"Obec {code}", "Okres", "ORP")
    return result


def _values(codes, first, last, *, population=1000, overrides=None):
    values = {}
    for code in codes:
        for year in range(first, last + 1):
            values[code, year] = {
                "population": population + (year - first) * 10,
                "population_midyear": population,
                "births": 10,
                "deaths": 12,
                "immigration": 30,
                "emigration": 20,
                "area": 1000.0,
            }
    for (code, year), changes in (overrides or {}).items():
        values[code, year].update(changes)
    return values


def _points(distances_km):
    focus = (-550_000.0, -1_100_000.0)
    points = {FOCUS: focus}
    for code, distance in distances_km.items():
        points[code] = (focus[0] + distance * 1000, focus[1])
    return points


def test_radius_grows_until_enough_peers_and_membership_stays_fixed():
    codes = [FOCUS, "200001", "200002", "200003", "200004", "200005"]
    points = _points({"200001": 5, "200002": 25, "200003": 42, "200004": 55, "200005": 140})
    territories = _territories(codes, 2020, 2022)
    values = _values(codes, 2020, 2022)
    selection, candidates = pp.select_peers(FOCUS, territories, values, points, 2020, 2022, OPTIONS)
    assert selection["status"] == "ok"
    assert selection["effective_radius_km"] == 50.0
    assert selection["peer_codes"] == ["200001", "200002", "200003"]
    assert selection["population_band"] == [500, 1500]
    by_code = {row["municipality_code"]: row for row in candidates}
    assert by_code["200004"]["reason"] == "outside_effective_radius"
    assert "200005" not in by_code  # beyond the maximum radius
    assert FOCUS not in by_code


def test_band_territorial_change_and_missing_years_exclude_peers_with_reasons():
    codes = [FOCUS, "200001", "200002", "200003", "200004", "200005", "200006"]
    points = _points({code: 10 for code in codes[1:]})
    points["200006"] = None
    territories = _territories(codes, 2020, 2022, missing={("200003", 2022)})
    values = _values(
        codes,
        2020,
        2022,
        overrides={
            ("200001", 2021): {"area": 1005.0},  # 0.5 % cadastral revision: kept
            ("200002", 2021): {"area": 1200.0},  # 20 % territorial change: excluded
            ("200004", 2020): {"population": 3000},  # outside the population band
        },
    )
    del values["200003", 2022]
    selection, candidates = pp.select_peers(FOCUS, territories, values, points, 2020, 2022, OPTIONS)
    by_code = {row["municipality_code"]: row for row in candidates}
    assert by_code["200001"]["membership"] == "member"
    assert by_code["200001"]["max_area_revision_pct"] == 0.5
    assert by_code["200002"]["reason"] == "territorial_change_in_window"
    assert by_code["200002"]["territorial_change_year"] == 2021
    assert by_code["200003"]["reason"] == "missing_from_territory_register_in_window"
    assert by_code["200006"]["reason"] == "no_valid_definition_point"
    assert "200004" not in by_code
    assert selection["status"] == "below_minimum_peers"
    assert selection["effective_radius_km"] == OPTIONS["max_radius_km"]


def test_territorial_change_across_a_year_without_area_is_not_missed():
    codes = [FOCUS, "200001"]
    territories = _territories(codes, 2020, 2022)
    values = _values(codes, 2020, 2022, overrides={("200001", 2022): {"area": 600.0}})
    values["200001", 2021]["area"] = None
    reason, year, _revision, _admin = pp.territory_history(
        "200001", territories, values, 2020, 2022, 1.0
    )
    assert (reason, year) == ("area_unavailable_in_window", 2021)


def test_rates_use_midyear_denominator_and_keep_unavailable_distinct_from_zero():
    values = _values([FOCUS], 2020, 2021, overrides={(FOCUS, 2021): {"births": 0}})
    values[FOCUS, 2020]["population_midyear"] = None
    series = pp.municipality_series(FOCUS, values, 2020, 2021)
    assert series[("births_per_1000", 2020)] is None
    assert series[("births_per_1000", 2021)] == 0
    assert series[("net_migration_per_1000", 2021)] == pytest.approx(10.0)
    assert series[("natural_change_per_1000", 2021)] == pytest.approx(-12.0)
    assert series[("population_index", 2020)] == 100
    assert series[("population_index", 2021)] == pytest.approx(101.0)


def test_distribution_needs_the_threshold_otherwise_named_peers_only():
    codes = [FOCUS, "200001", "200002", "200003"]
    members = [{"municipality_code": code} for code in codes[1:]]
    values = _values(codes, 2020, 2021)
    values["200003", 2021]["births"] = None
    rows, _focus, _peers = pp.comparison(FOCUS, members, values, 2020, 2021, OPTIONS)
    births = {row["year"]: row for row in rows if row["metric"] == "births_per_1000"}
    assert births[2020]["statistics"] == "distribution"
    assert births[2020]["peer_median"] == pytest.approx(10.0)
    assert births[2021]["statistics"] == "named_peers_only"
    assert births[2021]["peer_median"] is None
    assert births[2021]["peer_count"] == 2
    assert births[2021]["status"] == pp.STATUS_LIMITED


def _state_archive(path, municipalities, *, file_type="ST_UZSZ"):
    obce = "".join(
        f'<vf:Obec gml:id="OB.{code}"><obi:Kod>{code}</obi:Kod><obi:Nazev>Obec</obi:Nazev>'
        + (
            "<obi:Geometrie><obi:DefinicniBod><gml:MultiPoint><gml:pointMembers><gml:Point>"
            f"<gml:pos>{point}</gml:pos></gml:Point></gml:pointMembers></gml:MultiPoint>"
            "</obi:DefinicniBod></obi:Geometrie>"
            if point
            else ""
        )
        + "</vf:Obec>"
        for code, point in municipalities.items()
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<vf:VymennyFormat xmlns:vf="urn:cz:isvs:ruian:schemas:VymennyFormatTypy:v1" '
        'xmlns:obi="urn:cz:isvs:ruian:schemas:ObecIntTypy:v1" '
        'xmlns:com="urn:cz:isvs:ruian:schemas:CommonTypy:v1" '
        'xmlns:gml="http://www.opengis.net/gml/3.2">'
        f"<vf:Hlavicka><vf:VerzeVFR>3.1</vf:VerzeVFR><vf:TypZaznamu>Platne</vf:TypZaznamu>"
        f"<vf:TypDavky>Plna</vf:TypDavky><vf:TypSouboru>{file_type}</vf:TypSouboru>"
        "<vf:Datum>2026-12-01T00:00:00</vf:Datum><vf:PlatnostDatK><com:ISUI>"
        "2026-11-30T23:00:00</com:ISUI></vf:PlatnostDatK></vf:Hlavicka>"
        f"<vf:Data><vf:Obce>{obce}</vf:Obce></vf:Data></vf:VymennyFormat>"
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(zipfile.ZipInfo("20261130_ST_UZSZ.xml"), xml)
    return path


def test_definition_points_are_validated(tmp_path):
    archive = _state_archive(
        tmp_path / "ok.zip",
        {FOCUS: "-550000.00 -1100000.00", "200001": "10.0 20.0", "200002": None},
    )
    points, header = pp.load_definition_points(archive)
    assert points[FOCUS] == (-550000.0, -1100000.0)
    assert points["200001"] is None  # outside Czechia
    assert points["200002"] is None
    assert header["PlatnostDatK"] == "2026-11-30T23:00:00"
    wrong = _state_archive(tmp_path / "wrong.zip", {FOCUS: None}, file_type="ST_UKSH")
    with pytest.raises(ValueError, match="TypSouboru"):
        pp.load_definition_points(wrong)


def _csv(path, header, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(header)
        writer.writerows(rows)
    return path


def test_run_writes_verified_comparison_and_reuses_checkpoint(tmp_path, monkeypatch):
    first, last = 2020, 2022
    codes = [FOCUS, "200001", "200002", "200003"]
    source = tmp_path / "source"
    source.mkdir()
    available = {
        "mos_territories": _csv(
            source / "territories.csv",
            ["koduzemi", "obec", "platiod", "platido", "okres", "soorp"],
            [
                [code, "Testov" if code == FOCUS else f"Obec {code}", 2000, 9999, "Okres", "ORP"]
                for code in codes
            ],
        ),
        "mos_indicators": _csv(
            source / "indicators.csv",
            [
                "kodukaz",
                "nazev",
                "mj",
                "platiod",
                "platido",
                "okruh",
                "zdroj",
                "verifikace_csu",
                "metodika",
            ],
            [
                [
                    pp.INDICATORS[name],
                    name,
                    "ha" if name == "area" else "osoba",
                    2000,
                    9999,
                    "",
                    "",
                    "ano",
                    "",
                ]
                for name in pp.MOS_FIELDS
            ],
        ),
    }
    values = _values(codes, first, last)
    for year in range(first, last + 1):
        available[f"mos_{year}"] = _csv(
            source / f"mos_{year}.csv",
            ["rok", "kodukaz", "koduzemi", "hodnota"],
            [
                [year, pp.INDICATORS[name], code, str(values[code, year][name]).replace(".", ",")]
                for code in codes
                for name in pp.MOS_FIELDS
            ],
        )
    archive = _state_archive(
        source / "state.zip",
        {
            FOCUS: "-550000 -1100000",
            "200001": "-545000 -1100000",
            "200002": "-540000 -1100000",
            "200003": "-530000 -1100000",
        },
    )

    def acquire_local(inputs, *_args, **_kwargs):
        paths = {key: available[key] for key in inputs if key in available}
        records = {
            key: {"sha256": run_store.file_sha256(path), "url": f"https://example.test/{key}"}
            for key, path in paths.items()
        }
        return paths, records, {key: "Unavailable" for key in inputs if key not in available}

    def acquire_dated(*_args, **_kwargs):
        name = "ruian_state_basic_20261130"
        record = {"sha256": run_store.file_sha256(archive), "url": "https://example.test/state.zip"}
        return name, pp.ruian_state_spec("20261130"), record, archive, {}

    monkeypatch.setattr(pp, "acquire", acquire_local)
    monkeypatch.setattr(pp, "_acquire_dated", acquire_dated)
    kwargs = dict(
        first=first,
        last=last,
        out=tmp_path / "run",
        cache=tmp_path / "cache",
        min_peers=3,
        distribution_threshold=3,
    )
    result, reused = pp.run("Testov", **kwargs)
    assert not reused and result["state"] == "complete"
    folder = kwargs["out"] / result["result_directory"]
    validation = json.loads((folder / "validation.json").read_text())
    assert validation["peer_selection"]["peer_codes"] == ["200001", "200002", "200003"]
    assert validation["peer_selection"]["effective_radius_km"] == 30.0
    evidence = json.loads((folder / "evidence.json").read_text())
    ids = [finding["id"] for finding in evidence["findings"]]
    assert len(ids) == len(set(ids)) and "POPULATION-PEERS-SELECTION" in ids
    assert "POPULATION-PEERS-200001-BIRTHS-PER-1000-2021" in ids
    assert evidence["status"] == "complete"
    rows = list(csv.DictReader((folder / "peer_comparison.csv").open()))
    assert {row["statistics"] for row in rows} == {"distribution"}
    assert pp.run("Testov", **kwargs)[1]
    (folder / "peer_comparison.csv").write_text("tampered")
    assert not pp.run("Testov", **kwargs)[1]
