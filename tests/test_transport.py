import csv
import io
import json
import zipfile
from datetime import date
from pathlib import Path

import pytest

from municipal_framework import (
    dependencies,
    publication_common,
    publication_exports,
    run_store,
    transport,
)
from municipal_framework.publication_pages import overview_cards
from municipal_framework.publication_pages import transport as page_transport

CODE = "500001"
REGISTER = {
    (CODE, 2026): ("Testov", "Olomouc", "TESTOV"),
    ("500002", 2026): ("Olomouc", "Olomouc", "OLOMOUC"),
    ("500003", 2026): ("Týn nad Vltavou", "Olomouc", "OLOMOUC"),
    ("500004", 2026): ("Lhota", "Olomouc", "OLOMOUC"),
    ("500005", 2026): ("Lhota", "Olomouc", "OLOMOUC"),
}


class ZipFile(zipfile.ZipFile):
    """Members get a fixed time, so archives made a moment apart are identical."""

    def writestr(self, name, data):
        super().writestr(zipfile.ZipInfo(name), data)


def test_name_matching_rules():
    assert transport.name_matches("Týn n.Vlt.", "Týn nad Vltavou")
    assert transport.name_matches("Litovel", "litovel")
    assert not transport.name_matches("Týn", "Týn nad Vltavou")
    assert not transport.name_matches("Olomoucký", "Olomouc")
    register = transport.Register(REGISTER)
    assert register.resolve("Týn n.Vlt.", "Olomouc") == ("500003", "abbreviation_rule")
    assert register.resolve("Lhota", "Olomouc") == (None, "ambiguous_name_in_district")
    assert register.resolve("Testov", "Praha-západ") == (None, "no_municipality_in_district")


def test_bus_stop_mapping_needs_a_known_district_code():
    register = transport.Register(REGISTER)
    stop = {
        "municipality": "Testov",
        "part": "",
        "place": "nám.",
        "district_code": "OL",
        "country": "CZ",
    }
    assert transport.map_bus_stop(stop, register) == (CODE, "exact")
    assert transport.map_bus_stop(dict(stop, district_code=""), register) == (
        None,
        "unknown_district_code",
    )
    assert transport.map_bus_stop(dict(stop, country="PL"), register) == (None, "outside_czechia")


def test_part_mapping_uses_the_naming_convention_only_when_unique():
    parts = {"1": "Testov", "2": "Horní Ves"}
    stop = {"part": ""}
    assert transport.map_part(stop, "Testov", parts) == ("1", "same_name_as_municipality")
    assert transport.map_part({"part": "Horní V."}, "Testov", parts) == ("2", "abbreviation_rule")
    assert transport.map_part({"part": "nám."}, "Testov", parts) == (None, "part_name_not_in_ruian")
    assert transport.map_part(stop, "Jinde", parts) == (None, "part_not_stated")


def test_representative_days_avoid_holidays_and_christmas():
    days = transport.representative_days(date(2026, 12, 18))
    assert days == {"working": date(2027, 1, 7), "sunday": date(2027, 1, 10)}
    days = transport.representative_days(date(2027, 3, 24))
    # Thursday 25 March is the first Tue–Thu; Easter 2027 is 28 March (Monday 29 is a holiday).
    assert days["working"] == date(2027, 3, 25) and days["sunday"] == date(2027, 3, 28)
    assert transport._easter(2027) == date(2027, 3, 28)


def test_connections_are_pareto_with_one_transfer():
    origin, destination = {"o"}, {"d"}
    municipality = {"o": "A", "x": "B", "y": "B", "d": "C"}
    trips = [
        [("o", 480, 480), ("d", 540, 540)],  # direct 08:00 → 09:00
        [("o", 485, 485), ("x", 500, 500)],  # to x, transfer to the next trip at y (10 min)
        [("y", 512, 512), ("d", 530, 530)],  # 08:32 → 08:50: dominates the direct one
        [("o", 600, 600), ("x", 610, 610)],  # no onward connection
        [("o", 700, 700), ("x", 710, 710)],
        [("x", 713, 713), ("d", 730, 730)],  # same stop, 3 min transfer → 12:10
    ]
    journeys = transport.connections(trips, origin, destination, municipality)
    assert journeys == [(485, 530, "transfer"), (700, 730, "transfer")]
    summary = transport.summarise(journeys)
    assert summary == {
        "connections": 2,
        "direct": 0,
        "with_transfer": 2,
        "first_departure": 485,
        "last_departure": 700,
        "shortest_minutes": 30,
        "near_fastest": 1,
        "slower": 1,
        "much_slower": 0,
    }
    assert transport.summarise([])["first_departure"] is None
    # A too-short transfer is not taken.
    trips[2] = [("y", 505, 505), ("d", 520, 520)]
    journeys = transport.connections(trips, origin, destination, municipality)
    assert (480, 540, "direct") in journeys


NETEX = """<PublicationDelivery xmlns="http://www.netex.org.uk/netex"><dataObjects>
<UicOperatingPeriod id="P1"><FromDate>2027-01-04T00:00:00</FromDate>
<ToDate>2027-01-10T00:00:00</ToDate><ValidDayBits>0011000</ValidDayBits></UicOperatingPeriod>
<DayTypeAssignment id="A1"><OperatingPeriodRef ref="P1"/><DayTypeRef ref="D1"/></DayTypeAssignment>
<StopPlace id="S:1"><Name>Testov,,nám.</Name></StopPlace>
<StopPlace id="S:2"><Name>Olomouc,,hl.n.</Name></StopPlace>
<PassengerStopAssignment id="PA1"><ScheduledStopPointRef ref="SSP1"/><StopPlaceRef ref="S:1"/></PassengerStopAssignment>
<PassengerStopAssignment id="PA2"><ScheduledStopPointRef ref="SSP2"/><StopPlaceRef ref="S:2"/></PassengerStopAssignment>
<ServiceJourneyPattern id="J1"><pointsInSequence>
<StopPointInJourneyPattern id="SP1"><ScheduledStopPointRef ref="SSP1"/></StopPointInJourneyPattern>
<StopPointInJourneyPattern id="SP2"><ScheduledStopPointRef ref="SSP2"/></StopPointInJourneyPattern>
<StopPointInJourneyPattern id="SP3"><ScheduledStopPointRef ref="SSP2"/><StopUse>noBoardingOrAlighting</StopUse></StopPointInJourneyPattern>
</pointsInSequence></ServiceJourneyPattern>
<ServiceJourney id="SJ1"><dayTypes><DayTypeRef ref="D1"/></dayTypes><ServiceJourneyPatternRef ref="J1"/>
<passingTimes>
<TimetabledPassingTime><StopPointInJourneyPatternRef ref="SP1"/><DepartureTime>23:50:00</DepartureTime></TimetabledPassingTime>
<TimetabledPassingTime><StopPointInJourneyPatternRef ref="SP2"/><ArrivalTime>00:10:00</ArrivalTime><ArrivalDayOffset>1</ArrivalDayOffset></TimetabledPassingTime>
<TimetabledPassingTime><StopPointInJourneyPatternRef ref="SP3"/><ArrivalTime>00:20:00</ArrivalTime><ArrivalDayOffset>1</ArrivalDayOffset></TimetabledPassingTime>
</passingTimes></ServiceJourney>
</dataObjects></PublicationDelivery>"""  # noqa: E501


def test_parse_netex_calendar_offsets_and_stop_use():
    journeys, places = transport.parse_netex(NETEX.encode())
    assert places == {"S:1": "Testov,,nám.", "S:2": "Olomouc,,hl.n."}
    (journey,) = journeys
    assert journey["calls"] == [("S:1", 1430, 1430), ("S:2", 1450, 1450)]
    assert transport._active(journey["calendar"], date(2027, 1, 6))
    assert not transport._active(journey["calendar"], date(2027, 1, 4))
    assert not transport._active(journey["calendar"], date(2027, 1, 20))


def test_times_after_midnight_without_offset_are_rolled_over_or_rejected():
    calls = [("a", 1230, 1230), ("b", 90, 150), ("c", 200, 200)]
    assert transport.normalise_times(calls) == (
        [("a", 1230, 1230), ("b", 1530, 1590), ("c", 1640, 1640)],
        "midnight_offset_inferred",
    )
    assert transport.normalise_times([("a", 1666, 1634)]) == ([], "inconsistent")
    assert transport.normalise_times([("a", None, 10), ("b", 20, None)])[1] == "ordered"


def test_discovery_of_rail_files_and_sr70_list():
    listing = (
        "12-15-26 08:15AM 57167656 NeTEx_GVD2027.zip\r\n"
        "12-18-26 08:55PM 8779166 NeTEx_GVD2027_updates_2026-12.zip\r\n"
        "12-18-26 08:55PM 76604023 NeTEx_DrahyMestske.zip\r\n"
    )
    assert transport.discover_rail_files(2027, listing) == (
        "NeTEx_GVD2027.zip",
        ["NeTEx_GVD2027_updates_2026-12.zip"],
    )
    page = (
        '<a href="Show.aspx?oid=11">Číselník SR70 (číselník DVM) od 13. prosince 2026 do '
        '15. ledna 2027</a><a href="Show.aspx?oid=12">Číselník DVM (dříve číselník SR70) od '
        '15. ledna 2027</a><a href="Show.aspx?oid=13">Výpis změn k 15.01.2027</a>'
    )
    assert transport.discover_sr70(date(2027, 1, 7), page)[0] == "11"
    assert transport.discover_sr70(date(2027, 2, 1), page)[0] == "12"


def _xlsx(path, rows):
    sheet = "".join(
        "<row>"
        + "".join(
            f'<c r="{col}{i + 1}" t="inlineStr"><is><t>{value}</t></is></c>'
            for col, value in row.items()
        )
        + "</row>"
        for i, row in enumerate(rows)
    )
    with ZipFile(path, "w") as archive:
        archive.writestr(
            "xl/worksheets/sheet1.xml",
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f"<sheetData>{sheet}</sheetData></worksheet>",
        )


def test_sr70_and_station_assignment(tmp_path):
    header = dict(transport.SR70_COLUMNS)
    rows = [
        header,
        {
            "A": "340828",
            "B": "Testov",
            "M": "Železniční stanice",
            "O": "Aktivní",
            "V": "-1000",
            "W": "-2000",
        },
        {
            "A": "340927",
            "B": "Hraniční",
            "M": "Zastávka",
            "O": "Aktivní",
            "V": "-5000",
            "W": "-2000",
        },
        {
            "A": "341000",
            "B": "Opuštěná",
            "M": "Zastávka",
            "O": "Aktivní",
            "V": "-90000",
            "W": "-90000",
        },
    ]
    _xlsx(tmp_path / "sr70.xlsx", rows)
    stations = transport.read_sr70(tmp_path / "sr70.xlsx")
    assert stations["34082"][0]["name"] == "Testov"
    _xlsx(tmp_path / "bad.xlsx", [dict(header, V="X")])
    with pytest.raises(ValueError, match="SR70 column"):
        transport.read_sr70(tmp_path / "bad.xlsx")
    addresses = tmp_path / "adr.zip"
    _addresses(
        addresses,
        [
            # EPSG:5514 x = -Y, y = -X.
            (CODE, "1", "Testov", 1000, 2050),
            (CODE, "1", "Testov", 1100, 2000),
            (CODE, "1", "Testov", 5000, 2100),
            ("500002", "9", "Olomouc", 5060, 2000),
        ],
    )
    boundaries = tmp_path / "ku.zip"
    _boundaries(
        boundaries,
        [
            (CODE, "Testov", (-5000, -3000, 0, 0)),
            ("500002", "Olomouc", (-9000, -3000, -5000, 0)),
        ],
    )
    positions = {n: (s[0]["x"], s[0]["y"]) for n, s in stations.items()}
    result = transport.assign_stations(positions, boundaries, addresses)
    assert result["34082"][:3] == (CODE, "1", "Testov")
    assert result["34092"][3] == "at_a_municipal_boundary"
    assert result["34092"][4] == {(CODE, "1"), ("500002", "9")}
    assert result["34100"][3] == "outside_czech_cadastral_areas"


def _boundaries(path, areas):
    """Rectangular cadastral areas (municipality, name, (west, south, east, north))."""
    items = "".join(
        f"<v:KatastralniUzemi><k:Kod>{index}</k:Kod><k:Nazev>{name}</k:Nazev>"
        f"<k:Obec><o:Kod>{muni}</o:Kod></k:Obec><k:Geometrie><k:GeneralizovaneHranice2>"
        f"<g:posList>{w} {s} {e} {s} {e} {n} {w} {n} {w} {s}</g:posList>"
        "</k:GeneralizovaneHranice2></k:Geometrie></v:KatastralniUzemi>"
        for index, (muni, name, (w, s, e, n)) in enumerate(areas)
    )
    with ZipFile(path, "w") as archive:
        archive.writestr(
            "20261130_ST_UKSG.xml",
            '<v:VymennyFormat xmlns:v="v" xmlns:k="k" xmlns:o="o" xmlns:g="g"><v:Data>'
            f"<v:KatastralniUzemi>{items}</v:KatastralniUzemi></v:Data></v:VymennyFormat>",
        )


def _addresses(path, points):
    fields = [
        "Kód ADM",
        "Kód obce",
        "Název obce",
        "Kód části obce",
        "Název části obce",
        "Souřadnice Y",
        "Souřadnice X",
    ]
    with ZipFile(path, "w") as archive:
        stream = io.StringIO()
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(fields)
        for index, (code, part, part_name, y, x) in enumerate(points):
            writer.writerow([str(index), code, "x", part, part_name, y, x])
        archive.writestr(f"20261130_OB_{CODE}_ADR.csv", stream.getvalue().encode("cp1250"))


# --------------------------------------------------------------------------- full run


def _jdf_archive(path, lines):
    with ZipFile(path, "w") as outer:
        for index, (number, stops, valid_to) in lines.items():
            inner = io.BytesIO()
            with ZipFile(inner, "w") as archive:
                archive.writestr(
                    "Linky.txt",
                    (
                        f'"{number}","Linka","1","A","0","0","0","0","","","","","01012027",'
                        f'"{valid_to}","1","1";\r\n'
                    ).encode("cp1250"),
                )
                archive.writestr(
                    "Zastavky.txt",
                    "".join(
                        f'"{i}","{stop[0]}","{stop[1]}","{stop[2]}",'
                        f'"{stop[3] if len(stop) > 3 else "OL"}","CZ","","","","","","";\r\n'
                        for i, stop in stops.items()
                    ).encode("cp1250"),
                )
            outer.writestr(f"{index}.zip", inner.getvalue())


def _bus_journey(stops, times, bits="1" * 31):
    places = "".join(
        f'<StopPlace id="CZ:cisjr_jdf:StopPlace:{i}"><Name>{name}</Name></StopPlace>'
        f'<PassengerStopAssignment id="A{i}"><ScheduledStopPointRef ref="P{i}"/>'
        f'<StopPlaceRef ref="CZ:cisjr_jdf:StopPlace:{i}"/></PassengerStopAssignment>'
        for i, name in stops.items()
    )
    points = "".join(
        f'<StopPointInJourneyPattern id="SP{i}"><ScheduledStopPointRef ref="P{i}"/>'
        "</StopPointInJourneyPattern>"
        for i in stops
    )
    journeys = "".join(
        f'<ServiceJourney id="J{n}"><dayTypes><DayTypeRef ref="D"/></dayTypes>'
        '<ServiceJourneyPatternRef ref="JP"/><passingTimes>'
        + "".join(
            f'<TimetabledPassingTime><StopPointInJourneyPatternRef ref="SP{i}"/>'
            f"<ArrivalTime>{t}:00</ArrivalTime><DepartureTime>{t}:00</DepartureTime>"
            "</TimetabledPassingTime>"
            for i, t in pairs
        )
        + "</passingTimes></ServiceJourney>"
        for n, pairs in enumerate(times)
    )
    return (
        '<PublicationDelivery xmlns="http://www.netex.org.uk/netex"><dataObjects>'
        '<UicOperatingPeriod id="OP"><FromDate>2027-01-01T00:00:00</FromDate>'
        f"<ValidDayBits>{bits}</ValidDayBits></UicOperatingPeriod>"
        '<DayTypeAssignment id="DA"><OperatingPeriodRef ref="OP"/><DayTypeRef ref="D"/>'
        f'</DayTypeAssignment>{places}<ServiceJourneyPattern id="JP"><pointsInSequence>'
        f"{points}</pointsInSequence></ServiceJourneyPattern>{journeys}"
        "</dataObjects></PublicationDelivery>"
    )


def make_sources(tmp_path):
    territories = tmp_path / "territories.csv"
    with territories.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["koduzemi", "uzemi", "platiod", "platido", "okres", "soorp"])
        writer.writerow([CODE, "Testov", "2000", "9999", "Olomouc", "TESTOV"])
        writer.writerow(["500002", "Olomouc", "2000", "9999", "Olomouc", "OLOMOUC"])
        writer.writerow(["500496", "Jinov", "2000", "9999", "Olomouc", "OLOMOUC"])
    jdf = tmp_path / "jdf.zip"
    _jdf_archive(
        jdf,
        {
            "1": (
                "100001",
                {
                    "1": ("Testov", "", "nám."),
                    "2": ("Testov", "Horní Ves", "náves"),
                    "3": ("Olomouc", "", "hl.n."),
                    "4": ("Neznámov", "", "x"),
                    "5": ("Olomouc", "", "Nová", "XX"),
                    "6": ("Testov", "", "škola"),
                },
                "31122027",
            ),
            "2": (
                "100002",
                {"1": ("Testov", "", "nám."), "2": ("Olomouc", "", "hl.n.")},
                "05012027",
            ),
        },
    )
    bus = tmp_path / "bus.zip"
    with ZipFile(bus, "w") as archive:
        archive.writestr(
            "NX_LINE-1_20261218.xml",
            _bus_journey(
                {
                    "1": "Testov,,nám.",
                    "2": "Testov,Horní Ves,náves",
                    "3": "Olomouc,,hl.n.",
                    "4": "Neznámov,,x",
                    "6": "Testov,,Škola Nová",
                },
                [
                    [("2", "06:00"), ("6", "06:05"), ("1", "06:10"), ("3", "06:40")],
                    [("3", "15:00"), ("1", "15:30"), ("2", "15:40")],
                ],
            ),
        )
        archive.writestr(
            "NX_LINE-2_20261218.xml",
            _bus_journey(
                {"1": "Testov,,nám.", "2": "Olomouc,,hl.n."}, [[("1", "07:00"), ("2", "07:30")]]
            ),
        )
    addresses = tmp_path / "adr.zip"
    _addresses(addresses, [(CODE, "1", "Testov", 1000, 2000), (CODE, "2", "Horní Ves", 9000, 9000)])
    return {
        "territories": territories,
        "cisjr_jdf": jdf,
        "cisjr_netex_bus": bus,
        "ruian_addresses_20261130": addresses,
    }


def make_run(tmp_path, monkeypatch, *, out=None, destinations=("500002",), **options):
    sources = make_sources(tmp_path)

    def acquire(name, spec, cache, *, offline=False, refresh=False):
        if name not in sources:
            return None, None, {"reason_class": "unreachable", "message": name}
        return (
            {"sha256": run_store.file_sha256(sources[name]), "url": spec["url"]},
            sources[name],
            None,
        )

    monkeypatch.setattr(transport.spatial_sources, "acquire_one", acquire)
    monkeypatch.setattr(transport.services.spatial_sources, "acquire_one", acquire)
    monkeypatch.setattr(transport.services, "_month_end_candidates", lambda today: ["20261130"])
    monkeypatch.setattr(transport, "_fetch", lambda url, **_kw: b"")
    monkeypatch.setattr(transport, "discover_rail_files", lambda year, listing=None: (None, []))
    monkeypatch.setattr(transport, "discover_sr70", lambda day: None)
    out = out or tmp_path / "runs" / "transport"
    return out, *transport.run(
        CODE,
        destinations=list(destinations),
        out=out,
        cache=tmp_path / "cache",
        runs_root=tmp_path / "runs",
        **options,
    )


def _rows(out, result, name):
    with open(Path(out) / result["result_directory"] / name, encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def test_full_run_counts_connections_and_reports_coverage(tmp_path, monkeypatch):
    out, result, reused = make_run(tmp_path, monkeypatch)
    assert not reused
    rows = {
        (r["day_type"], r["direction"], r["origin_type"], r["origin_code"]): r
        for r in _rows(out, result, "transport_connections.csv")
    }
    to_city = rows[("working", "to", "municipality", CODE)]
    assert to_city["day"] == "2027-01-07"
    # Line 2 is not valid on 7 January: only line 1 counts, and the row says so.
    assert to_city["connections"] == "1" and to_city["first_departure"] == str(6 * 60 + 10)
    assert "some_relevant_bus_lines_not_counted_on_day" in to_city["limitations"]
    part = rows[("working", "to", "part", "2")]
    assert part["connections"] == "1" and part["shortest_minutes"] == "40"
    back = rows[("working", "from", "part", "2")]
    assert back["connections"] == "1" and back["first_departure"] == str(15 * 60)
    # Rail is unavailable in this fixture: every row is limited, never silently complete.
    assert all(
        "rail_timetable_or_station_list_unavailable" in r["limitations"] for r in rows.values()
    )
    validation = json.loads(
        (Path(out) / result["result_directory"] / "validation.json").read_text()
    )
    assert validation["coverage"]["working"]["bus_lines_not_valid_on_day"] == ["100002"]
    # A stop named like a destination but with an unknown district is reported, not guessed.
    assert validation["unmapped_stops_named_like_a_relevant_municipality"] == 1
    # A NeTEx stop name that differs from its JDF stop is counted and makes rows lower bounds.
    assert validation["coverage"]["working"]["bus_lines_with_unmatched_stop_names"] == ["100001"]
    evidence = json.loads((Path(out) / result["result_directory"] / "evidence.json").read_text())
    ids = [f["id"] for f in evidence["findings"]]
    assert len(ids) == len(set(ids))
    assert f"TRANSPORT-WORKING-TO-M{CODE}-500002-CONNECTIONS" in ids
    # A part without any mapped stop is unavailable, not zero.
    stops = _rows(out, result, "transport_stops.csv")
    assert [s["stop"] for s in stops if s["mapping"] == "unmapped"] == ["Olomouc,,Nová [XX]"]


def test_run_is_reused_validated_and_tamper_detected(tmp_path, monkeypatch):
    out, first, _ = make_run(tmp_path, monkeypatch)
    _, again, reused = make_run(tmp_path, monkeypatch, out=out)
    assert reused and again["fingerprint"] == first["fingerprint"]
    candidate = dependencies.validate_candidate(out)
    assert candidate["kind"] == "transport"
    assert candidate["representative_days"]["working"] == "2027-01-07"
    (Path(out) / first["result_directory"] / "transport_connections.csv").write_text("x")
    with pytest.raises(ValueError):
        dependencies.validate_candidate(out)


def test_unknown_destination_is_rejected(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="not a current municipality"):
        make_run(tmp_path, monkeypatch, destinations=("999999",))


def test_default_destinations():
    register = transport.Register(
        {
            (CODE, 2026): ("Testov", "Olomouc", "X"),
            ("500496", 2026): ("Olomouc", "Olomouc", "X"),
            ("500003", 2026): ("Uničov", "Olomouc", "X"),
        }
    )
    municipality = {"code": CODE, "district": "Olomouc"}
    chosen = transport.default_destinations(municipality, register, ["500496", "500003", CODE])
    assert chosen == [("500496", "regional_capital"), ("500003", "top_commuting_destination")]
    more = transport.Register(
        {
            (CODE, 2026): ("Testov", "Olomouc", "X"),
            ("500496", 2026): ("Olomouc", "Olomouc", "X"),
            ("500003", 2026): ("Uničov", "Olomouc", "X"),
            ("500004", 2026): ("Červenka", "Olomouc", "X"),
            ("500005", 2026): ("Mohelnice", "Šumperk", "X"),
            ("500006", 2026): ("Mladeč", "Olomouc", "X"),
        }
    )
    # Destinations already chosen do not use up a commuting slot.
    chosen = transport.default_destinations(
        municipality, more, ["500496", "500004", "500003", "500005", "500006"]
    )
    assert [c for c, _r in chosen] == ["500496", "500004", "500003", "500005"]


# --------------------------------------------------------------------------- composition


def _compose(tmp_path, monkeypatch):
    from municipal_framework import composition

    runs = tmp_path / "runs"
    make_run(tmp_path, monkeypatch, out=runs / "transport", destinations=("500002",))
    out = tmp_path / "composition"
    checkpoint, _ = composition.run(
        CODE, domains="transport", runs_root=runs, out=out, offline=True
    )
    result = out / "results" / checkpoint["fingerprint"]
    return (
        checkpoint,
        json.loads((result / "manifest.json").read_text()),
        json.loads((result / "evidence.json").read_text()),
    )


class FakeContext:
    def __init__(self, highlight, findings, domains=("transport",)):
        self.domains = list(domains)
        self.highlights = {"transport": highlight}
        self.all_findings = {item["id"]: item for item in findings}
        self.claims = []

    def add_claim(self, page, section, label, **kwargs):
        self.claims.append((label, kwargs))


def test_composed_page_claims_and_readability(tmp_path, monkeypatch):
    from municipal_framework import publication_composition as pc
    from municipal_framework import transport_publication
    from municipal_framework.publication_readability import (
        internal_identifier_problems,
        page_readability_problems,
    )

    checkpoint, manifest, evidence = _compose(tmp_path, monkeypatch)
    assert not manifest.get("failed_domains")
    highlight = manifest["domains"]["transport"]["highlights"]
    context = FakeContext(highlight, evidence["findings"])
    monkeypatch.setattr(publication_common, "_scope_box", lambda *_args: "")
    body = page_transport.build_transport_page(context)["body"]
    assert f'id="{transport_publication.SECTION_ANCHOR}"' in body
    assert "<script" not in body
    assert "čtvrtek 7. 1. 2027" in body
    assert "neděle neděle" not in body
    assert "6:10" in body
    for column in ("Bez přestupu", "Nejrychleji", "O víc než 30 min déle", "bar-near"):
        assert column in body
    assert "Horní Ves" in body
    for label, kwargs in context.claims:
        values = [context.all_findings[item]["value"] for item in kwargs["evidence_ids"]]
        assert values == [kwargs["value"]], label
    reader = pc._dedupe_keyed_blocks(pc._dedupe_identical_paragraphs(pc._dedupe_table_hints(body)))
    page = f"<html><body><main><h1>Spojení</h1>{reader}</main></body></html>"
    assert internal_identifier_problems("spojeni.html", page) == []
    assert page_readability_problems("spojeni.html", page) == []
    card = overview_cards.build_transport_overview_card(context)
    assert card.count(f'href="spojeni.html#{transport_publication.SECTION_ANCHOR}"') == 1
    fields, rows = publication_exports.domain_export(context, transport_publication)
    assert fields == list(transport_publication.CSV_FIELDS) and rows
    # Missing dates of the timetable leave out the date, not the page.
    highlight["representative_days"], context._transport_cache = {}, None
    body = page_transport.build_transport_page(context)["body"]
    assert "7. 1. 2027" not in body and "6:10" in body
    context.domains = []
    context._transport_cache = None
    assert "nejsou v této edici k dispozici" in page_transport.build_transport_page(context)["body"]


@pytest.mark.parametrize("day", [None, "", "neznámé datum"])
def test_page_is_built_without_a_valid_date(day):
    assert page_transport._weekday(day) == page_transport.cz_day(day) == (day or "")
    assert page_transport.cz_day("2026-03-08") == "8. 3. 2026"
    assert page_transport._weekday("2026-03-08") == "neděle 8. 3. 2026"


def test_timetable_year_follows_the_december_change():
    assert transport.timetable_change_day(2026) == date(2026, 12, 13)
    assert transport.timetable_change_day(2029) == date(2029, 12, 9)
    assert transport.timetable_year(date(2026, 12, 12)) == 2026
    assert transport.timetable_year(date(2026, 12, 13)) == 2027
    assert transport.timetable_year(date(2029, 12, 11)) == 2030


def test_rail_timetables_cover_every_representative_day(tmp_path, monkeypatch):
    years = []

    def discover(year, listing=None):
        years.append(year)
        return None, []

    sources = make_sources(tmp_path)
    monkeypatch.setattr(
        transport.spatial_sources,
        "acquire_one",
        lambda name, spec, cache, **_kw: (
            (
                {"sha256": run_store.file_sha256(sources[name]), "url": spec["url"]},
                sources[name],
                None,
            )
            if name in sources
            else (None, None, {"reason_class": "unreachable", "message": name})
        ),
    )
    monkeypatch.setattr(
        transport.services.spatial_sources, "acquire_one", transport.spatial_sources.acquire_one
    )
    monkeypatch.setattr(transport.services, "_month_end_candidates", lambda today: ["20261130"])
    monkeypatch.setattr(transport, "_fetch", lambda url, **_kw: b"")
    monkeypatch.setattr(transport, "discover_rail_files", discover)
    monkeypatch.setattr(transport, "discover_sr70", lambda day: None)
    transport.run(
        CODE,
        destinations=["500002"],
        out=tmp_path / "runs" / "transport",
        cache=tmp_path / "cache",
        runs_root=tmp_path / "runs",
        working_day="2026-12-09",
        sunday="2026-12-13",
    )
    assert years == [2026, 2027]


def test_latest_rail_update_is_chosen_by_archive_then_export_date():
    older = transport._update_order("cisjr_netex_rail_gvd2027_updates_2026-12", "Z_20261210.xml")
    newer = transport._update_order("cisjr_netex_rail_gvd2027_updates_2027-01", "A_20270105.xml")
    same_archive = transport._update_order(
        "cisjr_netex_rail_gvd2027_updates_2026-12", "A_20261215.xml"
    )
    assert newer > older and same_archive > older


def test_sr70_coverage_is_shared_by_online_and_offline_selection():
    label = "Číselník SR70 platný od 14. prosince 2026 do 12. prosince 2027"
    assert transport.sr70_covers(label, date(2027, 1, 7))
    assert not transport.sr70_covers(label, date(2026, 12, 1))
    assert not transport.sr70_covers("bez období", date(2027, 1, 7))


def test_stop_names_compare_without_spacing_around_commas():
    assert transport._stop_name("Litovel , nám. ") == transport._stop_name("Litovel,nám.")
    assert transport._stop_name("Litovel,,nám.") != transport._stop_name("Litovel,nám.")


def test_requested_destinations_are_deduplicated_and_never_the_municipality(tmp_path, monkeypatch):
    out, result, _ = make_run(tmp_path, monkeypatch, destinations=("500002", "500002"))
    validation = json.loads(
        (Path(out) / result["result_directory"] / "validation.json").read_text()
    )
    assert [d["code"] for d in validation["destinations"]] == ["500002"]
    with pytest.raises(ValueError, match="itself"):
        make_run(tmp_path, monkeypatch, out=tmp_path / "other", destinations=(CODE,))


def test_station_belongs_to_its_cadastral_area_not_to_nearby_addresses(tmp_path):
    # Myslechovice (SR70 34152): address points of the next municipality are 264 m away.
    addresses, boundaries = tmp_path / "adr.zip", tmp_path / "ku.zip"
    points = [(CODE, "1", "Myslechovice", 1072, 2000), ("500002", "9", "Haňovice", 1264, 2000)]
    station = {"34152": (-1000.0, -2000.0)}

    def assign(border, name="Myslechovice", extra=()):
        _addresses(addresses, points + list(extra))
        _boundaries(
            boundaries,
            [
                (CODE, name, (border, -3000, 0, 0)),
                ("500002", "Haňovice", (-9000, -3000, border, 0)),
            ],
        )
        return transport.assign_stations(station, boundaries, addresses)["34152"]

    by_addresses = "cadastral_area_part_by_address_points"
    assert assign(-1200) == (CODE, "1", "Myslechovice", by_addresses, {(CODE, "1")})
    # 9 m from the boundary the generalised geometry cannot decide; 11 m is enough.
    assert assign(-1009)[3] == "at_a_municipal_boundary"
    assert assign(-1011)[0] == CODE
    # The position decides even if the nearest address point is in the other municipality.
    assert assign(-950)[:2] == ("500002", "9")
    # No part named like the cadastral area: the only part with address points nearby.
    result = assign(-1200, name="Jiné")
    assert result[1] == "1" and result[3] == "cadastral_area_part_by_address_points"
    other = (CODE, "2", "Horní Ves", 1100, 2000)
    result = assign(-1200, name="Jiné", extra=[other])
    assert result[:2] == (CODE, None) and result[4] == {(CODE, "1"), (CODE, "2")}
    # Of several parts nearby, the one named like the cadastral area.
    result = assign(-1200, name="Horní Ves", extra=[other])
    assert result[:2] == (CODE, "2") and result[3] == "cadastral_area_part_by_area_name"
    # The cadastral area is named like another part (Březové lies in the area Unčovice):
    # a part is defined by its buildings, so the address points nearby decide.
    far = (CODE, "3", "Unčovice", 9000, 9000)
    assert assign(-1200, name="Unčovice", extra=[far])[:2] == (CODE, "1")
    # No address points of the municipality nearby: the name of the cadastral area.
    points[0] = (CODE, "1", "Myslechovice", 9000, 9000)
    assert assign(-1200)[:2] == (CODE, "1")


def _rail_run(
    tmp_path, monkeypatch, border, *, train_bits="1" * 31, out=None, olomouc="Olomouc hl. n.",
    remote=False,
):
    """A border station of part Horní Ves with one train to Olomouc at 09:00."""
    sources = make_sources(tmp_path)
    _addresses(
        sources["ruian_addresses_20261130"],
        [
            (CODE, "1", "Testov", 1000, 2000),
            (CODE, "2", "Horní Ves", 5000 if remote else 9072, 9000),
            ("500496", "8", "Jinov", 9264, 9000),
            ("500002", "9", "Olomouc", 50000, 50000),
        ],
    )
    _boundaries(
        tmp_path / "ku.zip",
        [
            (CODE, "Pole" if remote else "Horní Ves", (border, -10000, -5000, 0)),
            ("500496", "Jinov", (-20000, -10000, border, 0)),
            ("500002", "Olomouc", (-60000, -60000, -40000, -40000)),
        ],
    )
    station = {"M": "Zastávka", "O": "Aktivní"}
    _xlsx(
        tmp_path / "sr70.xlsx",
        [
            dict(transport.SR70_COLUMNS),
            {"A": "341521", "B": "Horní Ves", "V": "-9000", "W": "-9000", **station},
            {"A": "343921", "B": "Olomouc hlavní nádraží", "V": "-50000", "W": "-50000", **station},
        ],
    )
    train = _bus_journey(
        {"34152": "Horní Ves", "34392": olomouc},
        [[("34152", "09:00"), ("34392", "09:37")]],
        train_bits,
    ).replace("CZ:cisjr_jdf:StopPlace:", "CZ:StopPlace:CZ")
    with ZipFile(tmp_path / "rail.zip", "w") as archive:
        archive.writestr("train.xml", train)

    def acquire(name, spec, cache, **_kw):
        other = "sr70.xlsx" if "sr70" in name else "ku.zip" if "bound" in name else "rail.zip"
        path = sources.get(name) or tmp_path / other
        return {"sha256": run_store.file_sha256(path), "url": spec["url"]}, path, None

    monkeypatch.setattr(transport.spatial_sources, "acquire_one", acquire)
    monkeypatch.setattr(transport.services, "_month_end_candidates", lambda today: ["20261130"])
    monkeypatch.setattr(transport, "_fetch", lambda url, **_kw: b"")
    monkeypatch.setattr(
        transport, "discover_rail_files", lambda year, listing=None: (f"NeTEx_GVD{year}.zip", [])
    )
    monkeypatch.setattr(transport, "discover_sr70", lambda day: ("1", "SR70"))
    out = out or tmp_path / "runs" / "transport"
    result, _ = transport.run(
        CODE,
        destinations=["500002"],
        out=out,
        cache=tmp_path / "cache",
        runs_root=tmp_path / "runs",
    )
    rows = {
        (r["day_type"], r["direction"], r["origin_code"]): r
        for r in _rows(out, result, "transport_connections.csv")
    }
    folder = Path(out) / result["result_directory"]
    return rows, json.loads((folder / "validation.json").read_text()), folder


def test_trains_of_an_assigned_border_station_are_counted(tmp_path, monkeypatch):
    rows, validation, _ = _rail_run(tmp_path, monkeypatch, -9100)
    row = rows[("sunday", "to", "2")]
    assert row["connections"] == "2" and row["last_departure"] == str(9 * 60)
    assert transport.STATION_NOT_ASSIGNED not in row["limitations"]
    assert validation["rail"]["stations_not_assigned"] == []


def test_unassigned_station_makes_counts_incomplete_and_zero_unavailable(tmp_path, monkeypatch):
    rows, validation, folder = _rail_run(tmp_path, monkeypatch, -9005)
    row = rows[("sunday", "to", "2")]
    assert row["connections"] == "1" and row["status"] == transport.STATUS_LIMITED
    assert transport.STATION_NOT_ASSIGNED in row["limitations"]
    assert [s["station"] for s in validation["rail"]["stations_not_assigned"]] == [
        "Horní Ves [SR70 34152]"
    ]
    stops = list(csv.DictReader((folder / "transport_stops.csv").open(encoding="utf-8")))
    (stop,) = [s for s in stops if s["used_for"] == "not_assigned"]
    assert stop["mapping"] == "unmapped" and not stop["municipality_code"]
    # A part that the station cannot belong to keeps its count unmarked.
    assert transport.STATION_NOT_ASSIGNED not in rows[("sunday", "to", "1")]["limitations"]

    # Without any bus on the day the count would be a false zero.
    read = transport.read_jdf

    def no_buses(path):
        lines = read(path)
        for line in lines.values():
            line["valid_to"] = date(2027, 1, 1)
        return lines

    monkeypatch.setattr(transport, "read_jdf", no_buses)
    rows, _, folder = _rail_run(tmp_path, monkeypatch, -9005, out=tmp_path / "zero")
    row = rows[("sunday", "to", "2")]
    assert row["connections"] == "" and row["status"] == transport.STATUS_UNAVAILABLE
    findings = json.loads((folder / "evidence.json").read_text())["findings"]
    assert not any("-SUNDAY-TO-P2-" in f["id"] for f in findings)
    # A zero that the station would not change stays an observed zero.
    assert rows[("sunday", "to", "1")]["connections"] == "0"
    rows, validation, _ = _rail_run(
        tmp_path, monkeypatch, -9005, train_bits="0" * 31, out=tmp_path / "no_train"
    )
    assert rows[("sunday", "to", "2")]["connections"] == "0"
    assert validation["rail"]["stations_not_assigned"] == []


def test_page_marks_rows_an_unassigned_station_would_change(tmp_path, monkeypatch):
    from municipal_framework import composition

    _rail_run(tmp_path, monkeypatch, -9005)
    out = tmp_path / "composition"
    checkpoint, _ = composition.run(
        CODE, domains="transport", runs_root=tmp_path / "runs", out=out, offline=True
    )
    result = out / "results" / checkpoint["fingerprint"]
    manifest = json.loads((result / "manifest.json").read_text())
    evidence = json.loads((result / "evidence.json").read_text())
    highlight = manifest["domains"]["transport"]["highlights"]
    highlight["main_part"] = None  # the whole municipality leads the page
    context = FakeContext(highlight, evidence["findings"])
    monkeypatch.setattr(publication_common, "_scope_box", lambda *_args: "")
    body = page_transport.build_transport_page(context)["body"]
    assert "Horní Ves – neúplné údaje" in body
    assert "nejde je jednoznačně přiřadit: Horní Ves." in body
    assert "SR70 34152" not in body
    assert "Údaj není úplný" in overview_cards.build_transport_overview_card(context)


def test_page_explains_a_part_with_more_journeys_than_the_municipality(tmp_path, monkeypatch):

    _checkpoint, manifest, evidence = _compose(tmp_path, monkeypatch)
    highlight = manifest["domains"]["transport"]["highlights"]
    highlight["main_part"] = None
    monkeypatch.setattr(publication_common, "_scope_box", lambda *_args: "")
    explanation = "Část obce může mít víc cest než celá obec."

    def page():
        context = FakeContext(highlight, evidence["findings"])
        return page_transport.build_transport_page(context)["body"]

    assert explanation not in page()

    def row(origin_type, direction):
        return next(
            item for item in highlight["connections"]
            if item["origin_type"] == origin_type and item["direction"] == direction
            and item["day_type"] == "working" and item["connections"] not in (None, "")
        )

    whole, part = row("municipality", "to"), row("part", "to")
    original = part["connections"]
    part["connections"] = whole["connections"]
    assert explanation not in page()
    part["connections"] = str(int(float(whole["connections"])) + 1)
    body = page()
    assert body.count(explanation) == 1
    assert body.index("Z jednotlivých částí obce") < body.index(explanation)
    # Both counts leave out an unassigned station, so the explanation still applies.
    for incomplete_row in (part, whole):
        limitations = incomplete_row["limitations"]
        incomplete_row["limitations"] = transport.STATION_NOT_ASSIGNED
        assert page().count(explanation) == 1
        incomplete_row["limitations"] = limitations
    # Parts are shown only in the direction from the municipality.
    part["connections"] = original
    back = row("part", "from")
    back["connections"] = "999"
    assert explanation not in page()


def test_main_part_has_the_municipality_name_and_half_of_the_addresses(tmp_path):
    parts = {"1": "Testov", "2": "Horní Ves"}
    assert transport.main_part("Testov", parts, {"1": 5, "2": 5}) == {
        "code": "1", "name": "Testov", "address_points": 5, "municipality_address_points": 10,
    }
    assert transport.main_part("Testov", parts, {"1": 4, "2": 5}) is None
    assert transport.main_part("Testov", {"1": "Testov-Město", "2": "Horní Ves"}, {"1": 9}) is None
    assert transport.main_part("Testov", {"1": "Testov", "2": "Testov"}, {"1": 9, "2": 1}) is None
    assert transport.main_part("Testov", parts, {}) is None
    # A single part has nothing to be compared with.
    assert transport.main_part("Testov", {"1": "Testov"}, {"1": 9}) is None
    _addresses(tmp_path / "a.zip", [(CODE, "1", "Testov", 1, 1), (CODE, "1", "Testov", 2, 2),
                                    (CODE, "2", "Horní Ves", "", "")])
    assert transport.services.count_part_addresses(tmp_path / "a.zip", CODE) == {"1": 2, "2": 1}


def test_place_recorded_in_the_part_field_is_recognised_only_with_its_twin():
    def stop(part, place, district="OL"):
        return {"municipality": "Testov", "part": part, "place": place, "district_code": district}

    parts = {"1": "Testov", "2": "Horní Ves"}
    places = transport.stops_without_part_field(
        [{"stops": {"1": stop("", "aut.nádr."), "2": stop("Horní Ves", "náves")}}]
    )
    find = transport.map_part
    assert find(stop("aut.nádr.", ""), "Testov", parts, places) == ("1", "place_recorded_as_part")
    unknown = (None, "part_name_not_in_ruian")
    assert find(stop("náves", ""), "Testov", parts, places) == unknown
    assert find(stop("aut.nádr.", "", "PR"), "Testov", parts, places) == unknown
    assert find(stop("aut.nádr.", "rozc."), "Testov", parts, places) == unknown


def test_cadastral_area_names_a_part_only_when_all_its_addresses_are_in_it(tmp_path):
    _boundaries(
        tmp_path / "ku.zip",
        [
            (CODE, "Lhotka", (-1000, -1000, 0, 0)),
            (CODE, "Pole", (-3000, -1000, -2000, 0)),
            (CODE, "Prázdné", (-5000, -1000, -4000, 0)),
            ("500496", "Cizí", (-7000, -1000, -6000, 0)),
        ],
    )
    _addresses(
        tmp_path / "a.zip",
        [
            (CODE, "1", "Testov", 500, 500),
            (CODE, "1", "Testov", 600, 500),
            (CODE, "1", "Testov", 2500, 500),
            (CODE, "2", "Horní Ves", 2600, 500),
            (CODE, "2", "Horní Ves", 6500, 500),
        ],
    )
    found = transport.parts_of_cadastral_areas(tmp_path / "ku.zip", tmp_path / "a.zip", CODE)
    assert found == {transport._norm("Lhotka"): "1"}


def test_station_without_a_part_makes_the_main_part_incomplete(tmp_path, monkeypatch):
    from municipal_framework import transport_publication as tp

    rows, validation, _ = _rail_run(tmp_path, monkeypatch, -9100, remote=True)
    assert validation["main_part"]["name"] == "Testov"
    town, village = rows[("working", "to", "1")], rows[("working", "to", "2")]
    assert transport.STOPS_WITHOUT_PART_DECISIVE in town["limitations"]
    assert transport.STOPS_WITHOUT_PART_DECISIVE not in village["limitations"]
    assert int(rows[("working", "to", CODE)]["connections"]) > int(town["connections"])
    row = {"origin_type": "part", "limitations": town["limitations"].split(";"),
           "cells": {"connections": {"value": 1}}}
    assert tp.row_note(row) == "neúplné údaje"
    assert "nejde přiřadit k části obce" in tp.incomplete_sentence(row)
    # A town whose only stop has no known part is not a town without a stop.
    row["limitations"].append("no_mapped_stop_in_origin")
    assert tp.row_note(row) == "neúplné údaje"


def test_page_and_card_lead_with_the_main_part(tmp_path, monkeypatch):

    _checkpoint, manifest, evidence = _compose(tmp_path, monkeypatch)
    highlight = manifest["domains"]["transport"]["highlights"]
    assert highlight["main_part"]["name"] == "Testov"
    monkeypatch.setattr(publication_common, "_scope_box", lambda *_args: "")
    for item in highlight["connections"]:
        if item["origin_type"] == "municipality" and item["connections"] not in (None, ""):
            item["connections"] = "777"
    main = next(
        item for item in highlight["connections"]
        if item["origin_type"] == "part" and item["origin_name"] == "Testov"
        and item["direction"] == "to" and item["day_type"] == "working"
    )
    main["connections"] = "42"

    def render():
        context = FakeContext(highlight, evidence["findings"])
        return (
            page_transport.build_transport_page(context)["body"],
            overview_cards.build_transport_overview_card(context),
        )

    body, card = render()
    assert "vlakem z části Testov do obce Olomouc <strong>42krát</strong>" in body
    assert "Z části Testov do okolních měst" in body and "zpět do části Testov" in body
    assert "z části Testov do obce Olomouc 42 spojení" in card
    assert "777" not in body + card
    # Incomplete and missing data of the main part are said, never replaced.
    main["limitations"] = transport.STATION_NOT_ASSIGNED
    body, card = render()
    assert "Údaj není úplný" in body and "Údaj není úplný" in card
    for item in highlight["connections"]:
        if item["origin_name"] == "Testov" and item["origin_type"] == "part":
            item["connections"] = None
    body, card = render()
    assert "počet cest z části Testov do obce Olomouc neuvádíme (neúplné údaje)" in body
    assert "Tato čísla platí" not in body
    assert "777" not in body + card
    # A run made before the main part was recorded shows the whole municipality.
    del highlight["main_part"]
    body, card = render()
    assert "vlakem z obce do obce Olomouc <strong>777krát</strong>" in body and "777" in card


def test_station_stop_under_another_name_is_reported_not_counted(tmp_path, monkeypatch):
    # The abbreviated name of the timetable is accepted (see the test of assigned stations).
    rows, validation, _ = _rail_run(tmp_path, monkeypatch, -9100, olomouc="Jiná stanice")
    row = rows[("sunday", "to", "2")]
    assert row["connections"] == "1"
    assert "some_station_stops_with_unmatched_names_not_counted" in row["limitations"]
    assert validation["rail"]["stations_with_unmatched_names"] == {
        "Olomouc hlavní nádraží [SR70 34392]": "Jiná stanice"
    }


def test_row_notes_say_in_words_what_a_dash_or_zero_would_hide():
    from municipal_framework import transport_publication as tp

    def note(connections, *limitations, origin="part"):
        return tp.row_note(
            {
                "origin_type": origin,
                "limitations": list(limitations),
                "cells": {"connections": {"value": connections}},
            }
        )

    assert note(None, "no_mapped_stop_in_origin") == "bez vlastní zastávky"
    assert note(None, transport.STATION_NOT_ASSIGNED) == "neúplné údaje"
    assert note(3, transport.STATION_NOT_ASSIGNED) == "neúplné údaje"
    assert note(0) == "ten den žádné spojení"
    assert note(None) == note(3) == tp.row_note(None) == ""


def test_travel_time_bands_are_relative_to_the_fastest_journey():
    durations = (15, 25, 26, 45, 46)
    journeys = [(480 + 60 * i, 480 + 60 * i + d, "direct") for i, d in enumerate(durations)]
    summary = transport.summarise(journeys)
    assert [summary[m] for m in ("near_fastest", "slower", "much_slower")] == [2, 2, 1]
    empty = transport.summarise([])
    assert [empty[m] for m in ("near_fastest", "slower", "much_slower")] == [0, 0, 0]


def test_page_escapes_the_name_of_the_main_part_once(tmp_path, monkeypatch):
    _checkpoint, manifest, evidence = _compose(tmp_path, monkeypatch)
    highlight = manifest["domains"]["transport"]["highlights"]
    part = next(row for row in highlight["connections"] if row["origin_type"] == "part")
    highlight["main_part"] = {"code": part["origin_code"], "name": "Horní & <i>"}
    monkeypatch.setattr(publication_common, "_scope_box", lambda *_args: "")
    context = FakeContext(highlight, evidence["findings"])
    data = page_transport.transport_page(context)
    assert data["main_part"] == "Horní & <i>" and data["opening"][0]["total"]
    assert not data["explain_part_counts"]
    body = page_transport.build_transport_page(context)["body"]
    assert "zpět do části Horní &amp; &lt;i&gt; (" in body
    assert "<i>" not in body and "&amp;lt;" not in body
