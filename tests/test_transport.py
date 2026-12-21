import csv
import io
import json
from datetime import date
from pathlib import Path
from zipfile import ZipFile

import pytest

from municipal_framework import dependencies, transport

CODE = "500001"
REGISTER = {
    (CODE, 2026): ("Testov", "Olomouc", "TESTOV"),
    ("500002", 2026): ("Olomouc", "Olomouc", "OLOMOUC"),
    ("500003", 2026): ("Týn nad Vltavou", "Olomouc", "OLOMOUC"),
    ("500004", 2026): ("Lhota", "Olomouc", "OLOMOUC"),
    ("500005", 2026): ("Lhota", "Olomouc", "OLOMOUC"),
}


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
            ("500002", "9", "Olomouc", 5050, 2000),
        ],
    )
    positions = {n: (s[0]["x"], s[0]["y"]) for n, s in stations.items()}
    result = transport.assign_stations(positions, addresses)
    assert result["34082"] == (CODE, "1", "Testov", "all_address_points_nearby")
    assert result["34092"][3] == "address_points_of_several_municipalities"
    assert result["34100"][3] == "no_address_point_nearby"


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
        return {"sha256": transport._sha256(sources[name]), "url": spec["url"]}, sources[name], None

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
    monkeypatch.setattr(pc, "_scope_box", lambda *_args: "")
    body = pc.build_transport_page(context)["body"]
    assert f'id="{transport_publication.SECTION_ANCHOR}"' in body
    assert "<script" not in body
    assert "čtvrtek 7. 1. 2027" in body
    assert "6:10" in body
    assert "Horní Ves" in body
    for label, kwargs in context.claims:
        values = [context.all_findings[item]["value"] for item in kwargs["evidence_ids"]]
        assert values == [kwargs["value"]], label
    reader = pc._dedupe_keyed_blocks(pc._dedupe_identical_paragraphs(pc._dedupe_table_hints(body)))
    page = f"<html><body><main><h1>Spojení</h1>{reader}</main></body></html>"
    assert internal_identifier_problems("spojeni.html", page) == []
    assert page_readability_problems("spojeni.html", page) == []
    card = pc.build_transport_overview_card(context)
    assert card.count(f'href="spojeni.html#{transport_publication.SECTION_ANCHOR}"') == 1
    fields, rows = pc.transport_csv_export(context)
    assert fields == list(transport_publication.CSV_FIELDS) and rows
    context.domains = []
    context._transport_cache = None
    assert "nejsou v této edici k dispozici" in pc.build_transport_page(context)["body"]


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
            ({"sha256": transport._sha256(sources[name]), "url": spec["url"]}, sources[name], None)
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
