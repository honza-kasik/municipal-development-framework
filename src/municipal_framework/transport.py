"""Scheduled public-transport connections from a municipality and its parts (issue #55).

The domain reads the official national timetable exports of CIS JŘ (bus lines in JDF and
NeTEx, the national rail timetable in NeTEx with its monthly updates) for one
representative working day and one Sunday. It counts the scheduled connections, direct
or with one transfer, from the municipality and from each of its parts to a small set of
destinations and back, with the first and last departure and the shortest scheduled
travel time.

Timetables carry no stop coordinates. Bus stops are matched to municipalities through
the municipality name and district code of each JDF stop and the ČSÚ territory register;
municipality parts come from the part name of the stop and the RÚIAN part inventory.
Railway stations are located with the Správa železnic SR70 code list (S-JTSK
coordinates) and assigned to the municipality of the RÚIAN cadastral area they lie in.
Stops that cannot be matched are reported and never guessed, and a count that an
unassigned station would change is incomplete, never an observed zero.

Scheduled supply on one day is not service quality, punctuality, ridership or fares.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import math
import platform
import re
import shutil
import unicodedata
import xml.etree.ElementTree as ET
from bisect import bisect_left
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.request import Request, urlopen
from zipfile import ZipFile

from municipal_framework import dependencies, services
from municipal_framework.cz import normalize, spatial_sources
from municipal_framework.cz.demography_sources import identify

LOGGER = logging.getLogger(__name__)
KIND = "transport"
CONTRACT_VERSION = "1.1.0"
EXECUTION_METADATA_FILE = "execution.json"
DEFAULT_OUT = Path("runs/transport")
DEFAULT_CACHE = Path(".municipal-cache/cz-transport")
STATUS_LIMITED = "validated_with_limitations"
STATUS_UNAVAILABLE = "unavailable"

CISJR_FTP = "ftp://ftp.cisjr.cz"
JDF_URL = f"{CISJR_FTP}/JDF/JDF.zip"
BUS_NETEX_URL = f"{CISJR_FTP}/netex/NeTEx_VerejnaLinkovaDoprava.zip"
NETEX_DIRECTORY_URL = f"{CISJR_FTP}/netex/"
CISJR_DOCUMENTATION = "https://portal.cisjr.cz/pub/"
BOUNDARY_URL = "https://vdp.cuzk.gov.cz/vymenny_format/soucasna/{day}_ST_UKSG.xml.zip"
SR70_PAGE_URL = "https://provoz.spravazeleznic.cz/Portal/ViewArticle.aspx?oid=34462"
SR70_FILE_URL = "https://provoz.spravazeleznic.cz/Portal/Show.aspx?oid={oid}"

# Transfer rule: the same stop or station, or two stops or stations of one municipality.
TRANSFER_SAME_NODE_MINUTES = 3
TRANSFER_SAME_MUNICIPALITY_MINUTES = 10
# How much longer than the fastest journey of the same day, direction, origin and
# destination: up to the first limit, up to the second one, or more.
NEAR_FASTEST_MINUTES = 10
SLOWER_MINUTES = 30
# The municipality of a station is that of the cadastral area it lies in. The national
# boundaries are generalised: at the 430 SR70 points within 60 m of a municipal boundary
# they differ from the exact ones by at most 4.4 m, so a station closer than this to
# another municipality is not assigned.
STATION_BOUNDARY_TOLERANCE_M = 10.0
# Address points of the municipality this close to a station help to decide its part.
STATION_ADDRESS_RADIUS_M = 300.0
STATION_NOT_ASSIGNED = "some_nearby_stations_not_assigned"
# Stops of the municipality without a known part would change the count of the main part.
STOPS_WITHOUT_PART_DECISIVE = "stops_without_part_would_change_the_count"
DEFAULT_COMMUTING_DESTINATIONS = 3
MAX_DESTINATIONS = 8

# JDF district codes (field "okres" of Zastavky.txt) to ČSÚ territory-register district
# names. Verified against the December 2026 export: every code resolves >90 % of its
# stop municipalities to exactly this district. An empty or unknown code is unmapped.
JDF_DISTRICTS = {
    "AB": "Hlavní město Praha",
    "BE": "Beroun",
    "BK": "Blansko",
    "BM": "Brno-město",
    "BN": "Benešov",
    "BO": "Brno-venkov",
    "BR": "Bruntál",
    "BV": "Břeclav",
    "CB": "České Budějovice",
    "CH": "Cheb",
    "CK": "Český Krumlov",
    "CL": "Česká Lípa",
    "CR": "Chrudim",
    "CV": "Chomutov",
    "DC": "Děčín",
    "DO": "Domažlice",
    "FM": "Frýdek-Místek",
    "HB": "Havlíčkův Brod",
    "HK": "Hradec Králové",
    "HO": "Hodonín",
    "JC": "Jičín",
    "JE": "Jeseník",
    "JH": "Jindřichův Hradec",
    "JI": "Jihlava",
    "JN": "Jablonec n.Nisou",
    "KA": "Karviná",
    "KD": "Kladno",
    "KH": "Kutná Hora",
    "KM": "Kroměříž",
    "KO": "Kolín",
    "KT": "Klatovy",
    "KV": "Karlovy Vary",
    "LI": "Liberec",
    "LN": "Louny",
    "LT": "Litoměřice",
    "MB": "Mladá Boleslav",
    "ME": "Mělník",
    "MO": "Most",
    "NA": "Náchod",
    "NB": "Nymburk",
    "NJ": "Nový Jičín",
    "OL": "Olomouc",
    "OP": "Opava",
    "OV": "Ostrava",
    "PA": "Pardubice",
    "PB": "Příbram",
    "PE": "Pelhřimov",
    "PH": "Praha-východ",
    "PI": "Písek",
    "PJ": "Plzeň-jih",
    "PM": "Plzeň-město",
    "PR": "Přerov",
    "PS": "Plzeň-sever",
    "PT": "Prachatice",
    "PV": "Prostějov",
    "PZ": "Praha-západ",
    "RA": "Rakovník",
    "RK": "Rychnov nad Kněžnou",
    "RO": "Rokycany",
    "SM": "Semily",
    "SO": "Sokolov",
    "ST": "Strakonice",
    "SU": "Šumperk",
    "SY": "Svitavy",
    "TA": "Tábor",
    "TC": "Tachov",
    "TP": "Teplice",
    "TR": "Třebíč",
    "TU": "Trutnov",
    "UH": "Uherské Hradiště",
    "UL": "Ústí nad Labem",
    "UO": "Ústí nad Orlicí",
    "VS": "Vsetín",
    "VY": "Vyškov",
    "ZL": "Zlín",
    "ZN": "Znojmo",
    "ZR": "Žďár nad Sázavou",
}
# Regional capital (municipality name, register district) by register district.
_REGIONS = {
    ("Praha", "Hlavní město Praha"): (
        "Hlavní město Praha Benešov Beroun Kladno Kolín Kutná Hora Mělník Mladá Boleslav "
        "Nymburk Praha-východ Praha-západ Příbram Rakovník"
    ),
    ("České Budějovice", "České Budějovice"): (
        "České Budějovice|Český Krumlov|Jindřichův Hradec|Písek|Prachatice|Strakonice|Tábor"
    ),
    ("Plzeň", "Plzeň-město"): "Domažlice|Klatovy|Plzeň-město|Plzeň-jih|Plzeň-sever|Rokycany|Tachov",
    ("Karlovy Vary", "Karlovy Vary"): "Cheb|Karlovy Vary|Sokolov",
    ("Ústí nad Labem", "Ústí nad Labem"): (
        "Děčín|Chomutov|Litoměřice|Louny|Most|Teplice|Ústí nad Labem"
    ),
    ("Liberec", "Liberec"): "Česká Lípa|Jablonec n.Nisou|Liberec|Semily",
    ("Hradec Králové", "Hradec Králové"): (
        "Hradec Králové|Jičín|Náchod|Rychnov nad Kněžnou|Trutnov"
    ),
    ("Pardubice", "Pardubice"): "Chrudim|Pardubice|Svitavy|Ústí nad Orlicí",
    ("Jihlava", "Jihlava"): "Havlíčkův Brod|Jihlava|Pelhřimov|Třebíč|Žďár nad Sázavou",
    ("Brno", "Brno-město"): "Blansko|Brno-město|Brno-venkov|Břeclav|Hodonín|Vyškov|Znojmo",
    ("Olomouc", "Olomouc"): "Jeseník|Olomouc|Prostějov|Přerov|Šumperk",
    ("Zlín", "Zlín"): "Kroměříž|Uherské Hradiště|Vsetín|Zlín",
    ("Ostrava", "Ostrava"): "Bruntál|Frýdek-Místek|Karviná|Nový Jičín|Opava|Ostrava",
}
_CENTRAL_BOHEMIA = (
    "Hlavní město Praha",
    "Benešov",
    "Beroun",
    "Kladno",
    "Kolín",
    "Kutná Hora",
    "Mělník",
    "Mladá Boleslav",
    "Nymburk",
    "Praha-východ",
    "Praha-západ",
    "Příbram",
    "Rakovník",
)
REGIONAL_CAPITAL = {}
for _capital, _districts in _REGIONS.items():
    _names = _CENTRAL_BOHEMIA if _capital[0] == "Praha" else tuple(_districts.split("|"))
    for _district in _names:
        REGIONAL_CAPITAL[_district] = _capital
# District town (municipality name) where it differs from the district name; districts
# whose seat lies outside the district have none.
DISTRICT_TOWN = {
    "Hlavní město Praha": "Praha",
    "Plzeň-město": "Plzeň",
    "Brno-město": "Brno",
    "Jablonec n.Nisou": "Jablonec nad Nisou",
    "Praha-východ": None,
    "Praha-západ": None,
    "Plzeň-jih": None,
    "Plzeň-sever": None,
    "Brno-venkov": None,
}

DAY_TYPES = ("working", "sunday")
DIRECTIONS = ("to", "from")
METRICS = (
    "connections",
    "direct",
    "with_transfer",
    "first_departure",
    "last_departure",
    "shortest_minutes",
    "near_fastest",
    "slower",
    "much_slower",
)
TIME_METRICS = {"first_departure", "last_departure"}

ANALYTICAL_OUTPUT_FILES = (
    "parameters.json",
    "run_identity.json",
    "sources.json",
    "validation.json",
    "evidence.json",
    "transport_connections.csv",
    "transport_stops.csv",
    "report.md",
)
CSV_FIELDS = {
    "transport_connections.csv": (
        "day_type",
        "day",
        "direction",
        "origin_type",
        "origin_code",
        "origin_name",
        "destination_code",
        "destination_name",
        "destination_role",
        *METRICS,
        "origin_stops",
        "destination_stops",
        "status",
        "limitations",
    ),
    "transport_stops.csv": (
        "mode",
        "stop",
        "municipality_code",
        "municipality_name",
        "part_code",
        "part_name",
        "mapping",
        "reason",
        "used_for",
    ),
}
LIMITATIONS = (
    "scheduled_supply_on_one_representative_day_not_service_quality_or_ridership",
    "connections_are_pareto_optimal_journeys_with_at_most_one_transfer",
    "transfer_rule_same_stop_3_min_same_municipality_10_min_walk_not_modelled",
    "bus_boarding_and_alighting_restrictions_not_modelled",
    "stops_without_exact_official_match_are_reported_not_guessed",
    "lines_not_valid_on_the_day_are_reported_not_counted",
    "no_fares_punctuality_or_travel_by_car",
)
CZECH_MONTHS = {
    "ledna": 1,
    "února": 2,
    "března": 3,
    "dubna": 4,
    "května": 5,
    "června": 6,
    "července": 7,
    "srpna": 8,
    "září": 9,
    "října": 10,
    "listopadu": 11,
    "prosince": 12,
}


# --------------------------------------------------------------------------- helpers


def _sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _write_json(path, value):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def _write_csv(path, fields, rows):
    with Path(path).open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {field: "" if row.get(field) is None else row[field] for field in fields}
            )


def _code_hashes():
    root = Path(__file__).resolve().parent
    names = ("transport.py", "services.py", "dependencies.py", "cz/spatial_sources.py", "ingest.py")
    return {name: _sha256(root / name) for name in names if (root / name).is_file()}


def _framework_version():
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("municipal-development-framework")
    except PackageNotFoundError:  # pragma: no cover
        return None


def _spec(provider, url, *, reference_period, fmt, license_text, limitations, docs):
    return {
        "provider": provider,
        "url": url,
        "documentation": docs,
        "format": fmt,
        "reference_period": reference_period,
        "revision_status": "Official export; exact bytes pinned on retrieval",
        "limitations": limitations,
        "license": license_text,
    }


def jdf_spec():
    return _spec(
        "Ministerstvo dopravy, CIS JŘ",
        JDF_URL,
        reference_period="current national bus timetable export",
        fmt="ZIP of JDF line archives (windows-1250)",
        license_text="Otevřená data CIS JŘ, Ministerstvo dopravy",
        limitations="Used for stop municipality, part and district fields and line validity.",
        docs=CISJR_DOCUMENTATION,
    )


def bus_netex_spec():
    return _spec(
        "Ministerstvo dopravy, CIS JŘ",
        BUS_NETEX_URL,
        reference_period="current national bus timetable export",
        fmt="ZIP of NeTEx line files",
        license_text="Otevřená data CIS JŘ, Ministerstvo dopravy",
        limitations="Journeys, stop times and operating-day calendars; no stop coordinates.",
        docs=CISJR_DOCUMENTATION,
    )


def rail_netex_spec(file_name):
    return _spec(
        "Ministerstvo dopravy, CIS JŘ",
        f"{NETEX_DIRECTORY_URL}{file_name}",
        reference_period=f"national rail timetable {file_name}",
        fmt="ZIP of NeTEx train files",
        license_text="Otevřená data CIS JŘ, Ministerstvo dopravy",
        limitations="Trains, stop times and operating-day calendars; no station coordinates.",
        docs=CISJR_DOCUMENTATION,
    )


def boundary_spec(day):
    return _spec(
        "Český úřad zeměměřický a katastrální",
        BOUNDARY_URL.format(day=day),
        reference_period=f"RÚIAN cadastral areas valid on {day}",
        fmt="ZIP of RÚIAN exchange format XML (state file with generalised boundaries)",
        license_text="CC BY 4.0, Český úřad zeměměřický a katastrální",
        limitations="Generalised boundaries; used only to locate railway stations.",
        docs="https://vdp.cuzk.gov.cz/",
    )


def sr70_spec(oid, label):
    return _spec(
        "Správa železnic, státní organizace",
        SR70_FILE_URL.format(oid=oid),
        reference_period=label,
        fmt="XLSX",
        license_text="Veřejně zveřejněný číselník Správy železnic",
        limitations="Station codes, names, status and S-JTSK coordinates; no municipality.",
        docs=SR70_PAGE_URL,
    )


def _stop_name(text):
    """Stop label for comparing NeTEx and JDF names: case, spacing around commas."""
    return re.sub(r"\s*,\s*", ",", _norm(text))


def _norm(text):
    text = unicodedata.normalize("NFC", str(text or ""))
    return re.sub(r"\s+", " ", text).strip().casefold()


def _tokens(text):
    return [token for token in re.split(r"[\s.\-]+", _norm(text)) if token]


def name_matches(abbreviated, official):
    """Exact match, or the CIS JŘ abbreviation rule: token by token prefixes."""
    if _norm(abbreviated) == _norm(official):
        return True
    left, right = _tokens(abbreviated), _tokens(official)
    return (
        bool(left)
        and len(left) == len(right)
        and all(full.startswith(short) for short, full in zip(left, right, strict=True))
    )


def _hhmm(minutes):
    if minutes is None:
        return ""
    hours, rest = divmod(int(minutes), 60)
    return f"{hours:02d}:{rest:02d}"


# --------------------------------------------------------------------------- calendar


def _easter(year):
    a, b, c = year % 19, year // 100, year % 100
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month, day = divmod(h + m - 7 * n + 114, 31)
    return date(year, month, day + 1)


def public_holidays(year):
    fixed = {
        (1, 1),
        (5, 1),
        (5, 8),
        (7, 5),
        (7, 6),
        (9, 28),
        (10, 28),
        (11, 17),
        (12, 24),
        (12, 25),
        (12, 26),
    }
    easter = _easter(year)
    return {date(year, m, d) for m, d in fixed} | {
        easter - timedelta(days=2),
        easter + timedelta(days=1),
    }


def _excluded_period(day):
    """Christmas and summer holidays, when school-day services are reduced."""
    return (
        (day.month == 12 and day.day >= 20)
        or (day.month == 1 and day.day <= 6)
        or day.month in (7, 8)
    )


def representative_days(export_date):
    """First regular Tuesday–Thursday after the export, and the following Sunday."""
    day = export_date + timedelta(days=1)
    while (
        day.weekday() not in (1, 2, 3) or day in public_holidays(day.year) or _excluded_period(day)
    ):
        day += timedelta(days=1)
    sunday = day + timedelta(days=(6 - day.weekday()))
    while sunday in public_holidays(sunday.year) or _excluded_period(sunday):
        sunday += timedelta(days=7)
    return {"working": day, "sunday": sunday}


# --------------------------------------------------------------------------- territory


class Register:
    """Current municipalities by register district, for exact or abbreviated names."""

    def __init__(self, territories):
        current = max(period for _code, period in territories)
        self.year = current
        self.by_district = defaultdict(list)
        self.exact = defaultdict(lambda: defaultdict(list))
        self.names = {}
        self._resolved = {}
        for (code, period), (name, district, orp) in territories.items():
            if period != current:
                continue
            self.by_district[district].append((_tokens(name), code))
            self.exact[district][_norm(name)].append(code)
            self.names[code] = {"name": name, "district": district, "orp_name": orp}

    def resolve(self, name, district):
        key = (name, district)
        if key not in self._resolved:
            self._resolved[key] = self._resolve(name, district)
        return self._resolved[key]

    def _resolve(self, name, district):
        exact = self.exact.get(district, {}).get(_norm(name)) or []
        if len(exact) == 1:
            return exact[0], "exact"
        if len(exact) > 1:
            return None, "ambiguous_name_in_district"
        short = _tokens(name)
        found = [
            code
            for full, code in self.by_district.get(district) or []
            if short
            and len(short) == len(full)
            and all(f.startswith(t) for t, f in zip(short, full, strict=True))
        ]
        if len(found) == 1:
            return found[0], "abbreviation_rule"
        return None, "ambiguous_name_in_district" if found else "no_municipality_in_district"

    def find(self, name, district):
        code, _how = self.resolve(name, district)
        return code


def default_destinations(municipality, register, commuting_flows):
    """Regional capital, district town and the top commuting destinations."""
    district = municipality["district"]
    chosen = []

    def add(code, role):
        if code and code != municipality["code"] and code not in {c for c, _r in chosen}:
            chosen.append((code, role))

    capital = REGIONAL_CAPITAL.get(district)
    if capital:
        add(register.find(*capital), "regional_capital")
    town = DISTRICT_TOWN.get(district, district)
    if town:
        add(register.find(town, district), "district_town")
    added = 0
    for flow in commuting_flows:
        if added == DEFAULT_COMMUTING_DESTINATIONS:
            break
        before = len(chosen)
        add(flow, "top_commuting_destination")
        added += len(chosen) > before
    return chosen[:MAX_DESTINATIONS]


# --------------------------------------------------------------------------- JDF


def _jdf_rows(archive, member):
    try:
        raw = archive.read(member).decode("cp1250")
    except KeyError:
        return []
    raw = re.sub(r";\r?\n", "\n", raw)
    return [row for row in csv.reader(io.StringIO(raw)) if row]


def _jdf_date(text):
    text = str(text or "").strip().rstrip(";")
    if not re.fullmatch(r"\d{8}", text):
        return None
    try:
        return date(int(text[4:]), int(text[2:4]), int(text[:2]))
    except ValueError:
        return None


def read_jdf(path):
    """Per line archive: line number, version, validity and stops."""
    lines = {}
    with ZipFile(path) as outer:
        for member in outer.namelist():
            match = re.fullmatch(r"(\d+)\.zip", member)
            if not match:
                continue
            with ZipFile(io.BytesIO(outer.read(member))) as inner:
                line_rows = _jdf_rows(inner, "Linky.txt")
                stops = {}
                for row in _jdf_rows(inner, "Zastavky.txt"):
                    if len(row) < 6:
                        continue
                    stops[row[0]] = {
                        "municipality": row[1].strip(),
                        "part": row[2].strip(),
                        "place": row[3].strip(),
                        "district_code": row[4].strip(),
                        "country": row[5].strip(),
                    }
            if not line_rows:
                continue
            first = line_rows[0]
            valid_from, valid_to = _jdf_date(first[-4]), _jdf_date(first[-3])
            lines[match.group(1)] = {
                "line": first[0],
                "name": first[1],
                "version": first[-2].rstrip(";"),
                "valid_from": valid_from,
                "valid_to": valid_to,
                "stops": stops,
            }
    return lines


def stop_label(stop):
    parts = [stop["municipality"]]
    if stop["part"] or stop["place"]:
        parts.append(stop["part"])
    if stop["place"]:
        parts.append(stop["place"])
    return ",".join(parts)


def bus_stop_key(stop):
    return "bus:" + "|".join(
        (stop["municipality"], stop["part"], stop["place"], stop["district_code"])
    )


def map_bus_stop(stop, register):
    if stop["country"] not in ("", "CZ"):
        return None, "outside_czechia"
    district = JDF_DISTRICTS.get(stop["district_code"])
    if district is None:
        return None, "unknown_district_code"
    code, how = register.resolve(stop["municipality"], district)
    return code, how


def stops_without_part_field(lines):
    """Stops recorded with an empty part field: (municipality, district, place)."""
    return {
        (_norm(stop["municipality"]), stop["district_code"], _norm(stop["place"]))
        for line in lines
        for stop in line["stops"].values()
        if not stop["part"] and stop["place"]
    }


def map_part(stop, municipality_name, parts, places=frozenset()):
    """RÚIAN part of a stop of the municipality, by part name or the naming convention."""
    name = stop["part"]
    if not name:
        # CIS JŘ naming rules omit the part when it is named like the municipality.
        same = [code for code, part in parts.items() if _norm(part) == _norm(municipality_name)]
        return (
            (same[0], "same_name_as_municipality") if len(same) == 1 else (None, "part_not_stated")
        )
    exact = [code for code, part in parts.items() if _norm(part) == _norm(name)]
    if len(exact) == 1:
        return exact[0], "exact"
    found = [code for code, part in parts.items() if name_matches(name, part)]
    if len(found) == 1:
        return found[0], "abbreviation_rule"
    if (
        places
        and not stop["place"]
        and (_norm(stop["municipality"]), stop["district_code"], _norm(name)) in places
    ):
        # The place of a stop with an empty part field, recorded in the part field.
        part, reason = map_part({**stop, "part": "", "place": name}, municipality_name, parts)
        return part, "place_recorded_as_part" if part else reason
    return None, "part_name_not_in_ruian"


def main_part(municipality_name, parts, address_counts):
    """The part named like the municipality, if it has at least half of its address points.

    A municipality with a single part has no main part: there is nothing to compare.
    """
    same = [code for code, part in parts.items() if _norm(part) == _norm(municipality_name)]
    total = sum(address_counts.values())
    if len(parts) < 2 or len(same) != 1 or not total or 2 * address_counts.get(same[0], 0) < total:
        return None
    return {
        "code": same[0],
        "name": parts[same[0]],
        "address_points": address_counts[same[0]],
        "municipality_address_points": total,
    }


# --------------------------------------------------------------------------- SR70


def _xlsx_rows(path):
    with ZipFile(path) as archive:
        strings = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            for item in root:
                strings.append(
                    "".join(node.text or "" for node in item.iter() if node.tag.endswith("}t"))
                )
        sheet = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))
    for row in sheet.iter():
        if not row.tag.endswith("}row"):
            continue
        cells = {}
        for cell in row:
            reference = re.match(r"[A-Z]+", cell.get("r", ""))
            value = next((node.text for node in cell if node.tag.endswith("}v")), None)
            if value is not None and cell.get("t") == "s":
                value = strings[int(value)]
            if value is None:
                value = "".join(node.text or "" for node in cell.iter() if node.tag.endswith("}t"))
            if reference:
                cells[reference.group(0)] = value
        yield cells


SR70_COLUMNS = {
    "A": "Evidenční číslo",
    "B": "Název",
    "M": "Kvalifikátor - popis",
    "O": "Stav - popis",
    "V": "X [S-JTSK (-Y)]",
    "W": "Y [S-JTSK (-X)]",
}


def read_sr70(path):
    """Station number (5 digits, without the check digit) → name, status and position."""
    rows = _xlsx_rows(path)
    header = next(rows, {})
    for column, label in SR70_COLUMNS.items():
        if (header.get(column) or "").strip() != label:
            raise ValueError(f"Unexpected SR70 column {column}: {header.get(column)!r}")
    stations = {}
    for row in rows:
        number = (row.get("A") or "").strip()
        if not re.fullmatch(r"\d{6}", number):
            continue
        try:
            x, y = float(row["V"]), float(row["W"])
        except (KeyError, ValueError):
            x = y = None
        if x is not None and not (math.isfinite(x) and math.isfinite(y) and x < 0 and y < 0):
            x = y = None
        stations.setdefault(number[:5], []).append(
            {
                "number": number,
                "name": (row.get("B") or "").strip(),
                "kind": (row.get("M") or "").strip(),
                "state": (row.get("O") or "").strip(),
                "x": x,
                "y": y,
            }
        )
    return stations


def _boundary_distance(x, y, rings):
    """Distance in metres from a point to an area given by its rings; 0 inside."""
    inside, best = False, math.inf
    for ring in rings:
        for (ax, ay), (bx, by) in zip(ring, ring[1:], strict=False):
            if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
                inside = not inside
            dx, dy = bx - ax, by - ay
            length = dx * dx + dy * dy
            share = ((x - ax) * dx + (y - ay) * dy) / length if length else 0.0
            share = max(0.0, min(1.0, share))
            best = min(best, (ax + share * dx - x) ** 2 + (ay + share * dy - y) ** 2)
    return 0.0 if inside else math.sqrt(best)


def _cadastral_areas(path):
    """Municipality code, name and boundary rings of every cadastral area of the VFR file."""
    with ZipFile(path) as archive:
        members = [name for name in archive.namelist() if name.lower().endswith(".xml")]
        if len(members) != 1:
            raise ValueError("RÚIAN boundary archive must contain one XML file")
        with archive.open(members[0]) as stream:
            depth = 0
            for event, element in ET.iterparse(stream, events=("start", "end")):
                if event == "start":
                    depth += 1
                    continue
                depth -= 1
                # Items of the lists of the exchange format: root, data, list, item.
                if depth != 3:
                    continue
                owner, geometry = _child(element, "Obec"), _child(element, "Geometrie")
                if (
                    _local(element.tag) == "KatastralniUzemi"
                    and owner is not None
                    and geometry is not None
                ):
                    rings = []
                    for node in geometry.iter():
                        if _local(node.tag) == "posList":
                            values = [float(value) for value in node.text.split()]
                            rings.append(list(zip(values[::2], values[1::2], strict=True)))
                    if rings:
                        yield _text(owner, "Kod"), _text(element, "Nazev"), rings
                element.clear()


def locate_stations(stations, boundary_path):
    """Station → {municipality: names of its cadastral areas at the station}."""
    cell = 2000.0
    grid = defaultdict(list)
    for code, (x, y) in stations.items():
        grid[(int(x // cell), int(y // cell))].append(code)
    found = {code: defaultdict(set) for code in stations}
    margin = STATION_BOUNDARY_TOLERANCE_M
    areas = 0
    for municipality, name, rings in _cadastral_areas(boundary_path):
        areas += 1
        xs = [x for ring in rings for x, _y in ring]
        ys = [y for ring in rings for _x, y in ring]
        west, east = min(xs) - margin, max(xs) + margin
        south, north = min(ys) - margin, max(ys) + margin
        for column in range(int(west // cell), int(east // cell) + 1):
            for line in range(int(south // cell), int(north // cell) + 1):
                for code in grid.get((column, line), ()):
                    x, y = stations[code]
                    if west <= x <= east and south <= y <= north:
                        if _boundary_distance(x, y, rings) <= margin:
                            found[code][municipality].add(name)
    if not areas:
        raise ValueError("RÚIAN boundary file has no cadastral areas")
    return found


def parts_of_cadastral_areas(boundary_path, address_path, municipality_code):
    """Cadastral area name → part, for areas whose address points all belong to one part."""
    points, part_of = {}, {}
    with ZipFile(address_path) as archive:
        for member in sorted(archive.namelist()):
            if f"_OB_{municipality_code}_" not in member or not member.lower().endswith(".csv"):
                continue
            with archive.open(member) as raw:
                reader = csv.DictReader(io.TextIOWrapper(raw, encoding="cp1250"), delimiter=";")
                for index, row in enumerate(reader):
                    entry = services._address_entry(row)
                    if entry and entry["municipality_code"] == str(municipality_code):
                        points[(member, index)] = (entry["x"], entry["y"])
                        part_of[(member, index)] = entry["part_code"]
    found = defaultdict(set)
    for point, areas in locate_stations(points, boundary_path).items():
        for name in areas.get(str(municipality_code), ()):
            found[_norm(name)].add(part_of[point])
    return {name: next(iter(parts)) for name, parts in found.items() if len(parts) == 1}


def assign_stations(stations, boundary_path, address_path, radius=STATION_ADDRESS_RADIUS_M):
    """Municipality of each station by cadastral area, and its part.

    Returns station → (municipality, part, part name, reason, candidates), where the
    candidates are the (municipality, part) pairs the station may belong to; the part is
    None when no address point of that municipality is near.
    """
    areas = locate_stations(stations, boundary_path)
    cell = radius
    grid = defaultdict(list)
    for code, (x, y) in stations.items():
        grid[(int(x // cell), int(y // cell))].append(code)
    nearby = {code: set() for code in stations}
    parts_of = defaultdict(set)
    limit = radius * radius
    with ZipFile(address_path) as archive:
        for member in sorted(archive.namelist()):
            if not member.lower().endswith(".csv"):
                continue
            with archive.open(member) as raw:
                reader = csv.DictReader(io.TextIOWrapper(raw, encoding="cp1250"), delimiter=";")
                for row in reader:
                    entry = services._address_entry(row)
                    if entry is None:
                        continue
                    muni = entry["municipality_code"]
                    part = (entry["part_code"], entry["part_name"])
                    parts_of[muni].add(part)
                    gx, gy = int(entry["x"] // cell), int(entry["y"] // cell)
                    for dx in (-1, 0, 1):
                        for dy in (-1, 0, 1):
                            for code in grid.get((gx + dx, gy + dy), ()):
                                sx, sy = stations[code]
                                if (entry["x"] - sx) ** 2 + (entry["y"] - sy) ** 2 <= limit:
                                    nearby[code].add((muni, *part))
    result = {}
    for code, found in areas.items():
        candidates, named = set(), {}
        for muni, area_names in found.items():
            near = {(owner, part) for owner, part, _name in nearby[code] if owner == muni}
            wanted = {_norm(name) for name in area_names}
            same = [part for part, name in parts_of[muni] if _norm(name) in wanted]
            if len(same) == 1:
                named[muni] = same[0]
                near.add((muni, same[0]))
            candidates |= near or {(muni, None)}
        if len(found) != 1:
            reason = "at_a_municipal_boundary" if found else "outside_czech_cadastral_areas"
            result[code] = (None, None, None, reason, frozenset(candidates))
            continue
        (muni,) = found
        near = {part for owner, part, _name in nearby[code] if owner == muni}
        part, reason = None, "part_not_unique"
        # A part is defined by its buildings, so unanimous address points decide; the name
        # of the cadastral area helps only when they are missing or belong to more parts.
        if len(near) == 1:
            (part,), reason = near, "cadastral_area_part_by_address_points"
        elif muni in named and (not near or named[muni] in near):
            part, reason = named[muni], "cadastral_area_part_by_area_name"
        elif not near:
            reason = "no_address_point_nearby_for_the_part"
        name = dict(parts_of[muni]).get(part)
        result[code] = (muni, part, name, reason, frozenset(candidates))
    return result


# --------------------------------------------------------------------------- NeTEx


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _child(element, name):
    for node in element:
        if _local(node.tag) == name:
            return node
    return None


def _text(element, name):
    node = _child(element, name)
    return (node.text or "").strip() if node is not None and node.text else ""


def _minutes(time_text, offset_text):
    if not time_text:
        return None
    hours, minutes, *seconds = (int(part) for part in time_text.split(":"))
    offset = int(offset_text) if offset_text else 0
    return offset * 1440 + hours * 60 + minutes + (1 if seconds and seconds[0] >= 30 else 0)


def _update_order(archive, member):
    """Order of rail updates: the update archive's period, then the member's export date."""
    stamp = re.search(r"_(\d{8})\.xml$", member)
    return (archive, stamp.group(1) if stamp else "", member)


def _active(periods, day):
    for start, bits in periods:
        index = (day - start).days
        if 0 <= index < len(bits) and bits[index] == "1":
            return True
    return False


def parse_netex(payload):
    """Journeys of one NeTEx file: stop place refs, times and operating calendars."""
    root = ET.fromstring(payload)
    periods, assignments, patterns, stop_places, assigned, names = (
        {},
        defaultdict(list),
        {},
        {},
        {},
        {},
    )
    journeys = []
    for element in root.iter():
        tag = _local(element.tag)
        if tag == "UicOperatingPeriod":
            start = _text(element, "FromDate")[:10]
            periods[element.get("id")] = (date.fromisoformat(start), _text(element, "ValidDayBits"))
        elif tag == "DayTypeAssignment":
            period = _child(element, "OperatingPeriodRef")
            day_type = _child(element, "DayTypeRef")
            if period is not None and day_type is not None:
                assignments[day_type.get("ref")].append(period.get("ref"))
        elif tag == "StopPlace":
            names[element.get("id")] = _text(element, "Name")
        elif tag == "PassengerStopAssignment":
            point = _child(element, "ScheduledStopPointRef")
            place = _child(element, "StopPlaceRef")
            if point is not None and place is not None:
                assigned[point.get("ref")] = place.get("ref")
        elif tag == "ServiceJourneyPattern":
            points = {}
            for point in element.iter():
                if _local(point.tag) != "StopPointInJourneyPattern":
                    continue
                ref = _child(point, "ScheduledStopPointRef")
                points[point.get("id")] = (
                    ref.get("ref") if ref is not None else None,
                    _text(point, "StopUse"),
                )
            patterns[element.get("id")] = points
        elif tag == "ServiceJourney":
            journeys.append(element)
    stop_places = names
    result = []
    for element in journeys:
        pattern_ref = _child(element, "ServiceJourneyPatternRef")
        points = patterns.get(pattern_ref.get("ref") if pattern_ref is not None else None) or {}
        day_types = _child(element, "dayTypes")
        calendar = []
        for ref in day_types if day_types is not None else ():
            for period in assignments.get(ref.get("ref"), ()):
                if period in periods:
                    calendar.append(periods[period])
        identifiers = []
        key_list = _child(element, "keyList")
        for pair in key_list if key_list is not None else ():
            key, value = _text(pair, "Key"), _text(pair, "Value")
            if key == "PlannedTransportIdentifiers" and value.startswith("TR/"):
                identifiers.append(value)
        calls = []
        passing = _child(element, "passingTimes")
        for time in passing if passing is not None else ():
            ref = _child(time, "StopPointInJourneyPatternRef")
            point, use = points.get(ref.get("ref") if ref is not None else None, (None, ""))
            if point is None or use == "noBoardingOrAlighting":
                continue
            place = assigned.get(point)
            arrival = _minutes(_text(time, "ArrivalTime"), _text(time, "ArrivalDayOffset"))
            departure = _minutes(_text(time, "DepartureTime"), _text(time, "DepartureDayOffset"))
            calls.append(
                (
                    place,
                    arrival if arrival is not None else departure,
                    departure if departure is not None else arrival,
                )
            )
        calls, times = normalise_times(calls)
        result.append(
            {
                "id": element.get("id"),
                "calendar": calendar,
                "calls": calls,
                "times": times,
                "train": identifiers[0] if identifiers else None,
            }
        )
    return result, stop_places


MIDNIGHT_ROLLOVER_MINUTES = 720


def normalise_times(calls):
    """Make stop times non-decreasing along a journey.

    Some exports omit the day offset after midnight (20:30 followed by 01:30). A drop of
    more than 12 hours is read as passing midnight; any smaller drop is an inconsistent
    journey, which is excluded and reported rather than repaired.
    """
    out, previous, extra, status = [], None, 0, "ordered"
    for place, arrival, departure in calls:
        values = []
        for value in (arrival, departure):
            if value is None:
                values.append(None)
                continue
            value += extra
            if previous is not None and value < previous:
                if previous - value > MIDNIGHT_ROLLOVER_MINUTES:
                    extra += 1440
                    value += 1440
                    status = "midnight_offset_inferred"
                else:
                    return [], "inconsistent"
            previous = value
            values.append(value)
        out.append((place, values[0], values[1]))
    return out, status


# --------------------------------------------------------------------------- journeys


def _pareto(journeys):
    """Keep journeys not dominated by a later departure arriving no later."""
    best = []
    for dep, arr, kind in sorted(journeys, key=lambda j: (-j[0], j[1], j[2] != "direct")):
        if best and arr >= best[-1][1]:
            continue
        best.append((dep, arr, kind))
    return sorted(best)


def _boarding_table(items):
    """Departures sorted, with the earliest destination arrival from each one onwards."""
    items.sort()
    suffix = [math.inf] * (len(items) + 1)
    for index in range(len(items) - 1, -1, -1):
        suffix[index] = min(items[index][1], suffix[index + 1])
    return [dep for dep, _arr in items], suffix


def _earliest(table, ready):
    if table is None:
        return math.inf
    departures, suffix = table
    return suffix[bisect_left(departures, ready)]


def connections(trips, origin, destination, node_municipality, second_trips=None):
    """Pareto-optimal journeys from origin nodes to destination nodes, ≤ one transfer.

    ``trips`` are the trips that may start a journey; ``second_trips`` (default: the same)
    the trips that may finish one after a transfer.
    """
    journeys = []
    # Second legs: per boarding node and per municipality, (departure, arrival at target).
    by_node, by_municipality = defaultdict(list), defaultdict(list)
    for calls in trips if second_trips is None else second_trips:
        best = math.inf
        for index in range(len(calls) - 1, -1, -1):
            node, arrival, departure = calls[index]
            if node in destination:
                best = min(best, arrival)
            elif best < math.inf and departure is not None and node is not None:
                by_node[node].append((departure, best))
                municipality = node_municipality.get(node)
                if municipality is not None:
                    by_municipality[municipality].append((departure, best))
    node_table = {node: _boarding_table(items) for node, items in by_node.items()}
    municipality_table = {m: _boarding_table(items) for m, items in by_municipality.items()}

    for calls in trips:
        for index, (node, _arrival, departure) in enumerate(calls):
            if node not in origin or departure is None or departure >= 1440:
                continue
            direct = math.inf
            transfer = math.inf
            for stop, arrival, _dep in calls[index + 1 :]:
                if stop is None or arrival is None:
                    continue
                if stop in destination:
                    direct = min(direct, arrival)
                    continue
                if stop in origin:
                    continue
                transfer = min(
                    transfer,
                    _earliest(node_table.get(stop), arrival + TRANSFER_SAME_NODE_MINUTES),
                )
                municipality = node_municipality.get(stop)
                if municipality is not None:
                    transfer = min(
                        transfer,
                        _earliest(
                            municipality_table.get(municipality),
                            arrival + TRANSFER_SAME_MUNICIPALITY_MINUTES,
                        ),
                    )
            if direct < math.inf:
                journeys.append((departure, direct, "direct"))
            if transfer < direct:
                journeys.append((departure, transfer, "transfer"))
    return _pareto(journeys)


def summarise(journeys):
    if not journeys:
        return {
            "connections": 0,
            "direct": 0,
            "with_transfer": 0,
            "first_departure": None,
            "last_departure": None,
            "shortest_minutes": None,
            "near_fastest": 0,
            "slower": 0,
            "much_slower": 0,
        }
    fastest = min(j[1] - j[0] for j in journeys)
    extras = [j[1] - j[0] - fastest for j in journeys]
    return {
        "connections": len(journeys),
        "direct": sum(1 for j in journeys if j[2] == "direct"),
        "with_transfer": sum(1 for j in journeys if j[2] == "transfer"),
        "first_departure": min(j[0] for j in journeys),
        "last_departure": max(j[0] for j in journeys),
        "shortest_minutes": min(j[1] - j[0] for j in journeys),
        "near_fastest": sum(extra <= NEAR_FASTEST_MINUTES for extra in extras),
        "slower": sum(NEAR_FASTEST_MINUTES < extra <= SLOWER_MINUTES for extra in extras),
        "much_slower": sum(extra > SLOWER_MINUTES for extra in extras),
    }


# --------------------------------------------------------------------------- discovery


def _fetch(url, timeout=60):
    request = Request(url, headers={"User-Agent": "MunicipalDevelopmentFramework/0.1"})
    with urlopen(request, timeout=timeout) as response:
        return response.read()


def timetable_change_day(year):
    """First day of the national timetable that starts in December of the year.

    The European timetable changes at midnight after the second Saturday of December.
    """
    first = date(year, 12, 1)
    second_saturday = first + timedelta(days=(5 - first.weekday()) % 7 + 7)
    return second_saturday + timedelta(days=1)


def timetable_year(day):
    """The GVD year (named after the year it mostly covers) in force on the day."""
    return day.year + 1 if day >= timetable_change_day(day.year) else day.year


def discover_rail_files(year, listing=None):
    text = listing if listing is not None else _fetch(NETEX_DIRECTORY_URL).decode("latin-1")
    names = re.findall(r"(NeTEx_GVD\d{4}(?:_updates_[\d-]+)?\.zip)", text)
    base = f"NeTEx_GVD{year}.zip"
    updates = sorted({n for n in names if n.startswith(f"NeTEx_GVD{year}_updates_")})
    return (base if base in names else None), updates


def _czech_date(day, month, year):
    return date(int(year), CZECH_MONTHS[month], int(day))


def discover_sr70(day, page=None):
    """The SR70 code list (XLSX) whose validity covers the day."""
    html = page if page is not None else _fetch(SR70_PAGE_URL).decode("cp1250", "replace")
    best = None
    for match in re.finditer(r'Show\.aspx\?oid=(\d+)"[^>]*>([^<]*)</a>', html):
        oid, label = match.group(1), re.sub(r"\s+", " ", match.group(2)).strip()
        if not re.search(r"Číselník (SR70|DVM)", label):
            continue
        if sr70_covers(label, day):
            best = (oid, label)
    return best


def sr70_covers(label, day):
    """Whether an SR70 list label ('… od D. měsíce RRRR [do …]') covers the day."""
    period = re.search(r"od (\d+)\. (\w+) (\d{4})(?: do (\d+)\. (\w+) (\d{4}))?", label or "")
    if not period:
        return False
    try:
        start = _czech_date(*period.group(1, 2, 3))
        end = _czech_date(*period.group(4, 5, 6)) if period.group(4) else None
    except (KeyError, ValueError):
        return False
    return start <= day and (end is None or day < end)


# --------------------------------------------------------------------------- run


def _resolve_municipality(query, district, cache, offline, refresh):
    spec = spatial_sources.source_spec("territories")
    record, path, failure = spatial_sources.acquire_one(
        "territories", spec, cache, offline=offline, refresh=refresh
    )
    if path is None:
        raise ValueError(f"Territory register unavailable: {failure}")
    territories = normalize.territory_years(path, 2021, 2030)
    register = Register(territories)
    municipality = identify(territories, query, district, register.year)
    return municipality, register, ("territories", spec, record)


def _commuting_destinations(municipality, commuting_run, runs_root):
    """Top outbound destinations from a validated commuting run, when one exists."""
    candidate = None
    if commuting_run:
        candidate = dependencies.validate_candidate(commuting_run)
    else:
        for path in sorted(Path(runs_root).glob("*")) if Path(runs_root).is_dir() else ():
            try:
                found = dependencies.validate_candidate(path)
            except (ValueError, OSError):
                continue
            if found.get("kind") == "commuting" and str(
                (found.get("municipality") or {}).get("code")
            ) == str(municipality["code"]):
                candidate = found
    if not candidate:
        return [], None
    if str((candidate.get("municipality") or {}).get("code")) != str(municipality["code"]):
        raise ValueError("Commuting run belongs to another municipality")
    result_dir = Path(candidate["result_dir"])
    with (result_dir / "commuting_flows.csv").open(encoding="utf-8") as stream:
        rows = [row for row in csv.DictReader(stream) if row["direction"] == "outbound"]
    rows.sort(key=lambda row: (-int(row["total"] or 0), row["municipality_code"]))
    return [row["municipality_code"] for row in rows], candidate["fingerprint"]


def _acquire(name, spec, cache, offline, refresh, records, paths, failures, specs):
    record, path, failure = spatial_sources.acquire_one(
        name, spec, cache, offline=offline, refresh=refresh
    )
    specs[name] = spec
    if failure:
        failures[name] = failure
        return None
    records[name], paths[name] = record, path
    return path


SPEC_KEYS = (
    "provider",
    "url",
    "documentation",
    "format",
    "reference_period",
    "revision_status",
    "limitations",
    "license",
)


def _spec_from_pin(cache, name):
    """The exact source specification recorded when a pinned object was acquired."""
    record = json.loads((Path(cache) / "pins" / f"{name}.json").read_text(encoding="utf-8"))
    entry = record.get(name, record)
    return {key: entry[key] for key in SPEC_KEYS if key in entry}


def _pinned_names(cache, prefix):
    pins = Path(cache) / "pins"
    return sorted(p.stem for p in pins.glob(f"{prefix}*.json")) if pins.is_dir() else []


def _export_date(bus_path):
    with ZipFile(bus_path) as archive:
        stamps = {
            m.group(1) for name in archive.namelist() if (m := re.search(r"_(\d{8})\.xml$", name))
        }
    if not stamps:
        raise ValueError("Bus NeTEx export has no dated files")
    stamp = max(stamps)
    return date(int(stamp[:4]), int(stamp[4:6]), int(stamp[6:]))


def run(
    query,
    *,
    district=None,
    destinations=None,
    commuting_run=None,
    runs_root="runs",
    working_day=None,
    sunday=None,
    out=DEFAULT_OUT,
    cache=DEFAULT_CACHE,
    offline=False,
    refresh=False,
):
    """Acquire the national timetables and write a verified transport run."""
    if offline and refresh:
        raise ValueError("--offline and --refresh are mutually exclusive")
    out, cache = Path(out), Path(cache)
    municipality, register, territory = _resolve_municipality(
        query, district, cache, offline, refresh
    )
    code = str(municipality["code"])
    records, paths, failures, specs = {}, {}, {}, {}
    for name, spec in (("cisjr_jdf", jdf_spec()), ("cisjr_netex_bus", bus_netex_spec())):
        _acquire(name, spec, cache, offline, refresh, records, paths, failures, specs)
    if "cisjr_jdf" not in paths or "cisjr_netex_bus" not in paths:
        raise ValueError(
            "National bus timetables are unavailable: " + json.dumps(failures, ensure_ascii=False)
        )
    export = _export_date(paths["cisjr_netex_bus"])
    days = representative_days(export)
    if working_day:
        days["working"] = date.fromisoformat(working_day)
    if sunday:
        days["sunday"] = date.fromisoformat(sunday)

    # Rail timetable of every timetable year a representative day falls in, with updates.
    rail_years = sorted({timetable_year(day) for day in days.values()})
    rail_names = []
    listing = None
    for year in rail_years:
        if offline:
            rail_names += _pinned_names(cache, f"cisjr_netex_rail_gvd{year}")
            continue
        try:
            if listing is None:
                listing = _fetch(NETEX_DIRECTORY_URL).decode("latin-1")
            base, updates = discover_rail_files(year, listing)
        except OSError as error:
            base, updates = None, []
            failures["cisjr_netex_rail_listing"] = {
                "reason_class": "unreachable",
                "message": str(error),
            }
        for file_name in ([base] if base else []) + updates:
            stem = file_name.removeprefix("NeTEx_").removesuffix(".zip").lower()
            rail_names.append(f"cisjr_netex_rail_{stem}")
            specs[rail_names[-1]] = rail_netex_spec(file_name)
    for name in rail_names:
        spec = specs.get(name) or _spec_from_pin(cache, name)
        _acquire(name, spec, cache, offline, refresh, records, paths, failures, specs)
    rail_bases = [
        f"cisjr_netex_rail_gvd{year}"
        for year in rail_years
        if f"cisjr_netex_rail_gvd{year}" in paths
    ]
    rail_base = rail_bases if len(rail_bases) == len(rail_years) else None

    # SR70 station list covering the working day.
    sr70_path = None
    if offline:
        pinned = [
            name
            for name in _pinned_names(cache, "sz_sr70_")
            if sr70_covers(_spec_from_pin(cache, name).get("reference_period"), days["working"])
        ]
        if not pinned:
            failures["sz_sr70"] = {
                "reason_class": "unavailable_offline",
                "message": "no pinned SR70 list covers the working day",
            }
        else:
            sr70_path = _acquire(
                pinned[-1],
                _spec_from_pin(cache, pinned[-1]),
                cache,
                True,
                False,
                records,
                paths,
                failures,
                specs,
            )
    else:
        try:
            found = discover_sr70(days["working"])
        except OSError as error:
            found = None
            failures["sz_sr70_listing"] = {"reason_class": "unreachable", "message": str(error)}
        if found:
            sr70_path = _acquire(
                f"sz_sr70_{found[0]}",
                sr70_spec(*found),
                cache,
                offline,
                refresh,
                records,
                paths,
                failures,
                specs,
            )
    today = datetime.now(UTC).date()
    address_name, address_spec_, address_record, address_path, address_failures = (
        services._acquire_dated(
            cache,
            "ruian_addresses_",
            services._month_end_candidates(today),
            services.address_spec,
            offline=offline,
            refresh=refresh,
        )
    )
    if address_path is None:
        failures.update(address_failures)
        raise ValueError("RÚIAN address points are unavailable: municipality parts unknown")
    records[address_name], paths[address_name], specs[address_name] = (
        address_record,
        address_path,
        address_spec_,
    )
    _found, parts, _invalid = services.load_addresses(address_path, set(), code)
    leading_part = main_part(
        municipality["name"], parts, services.count_part_addresses(address_path, code)
    )

    # Cadastral areas locate the railway stations.
    boundary_name, boundary_spec_, boundary_record, boundary_path, boundary_failures = (
        services._acquire_dated(
            cache,
            "ruian_boundaries_",
            services._month_end_candidates(today),
            boundary_spec,
            offline=offline,
            refresh=refresh,
        )
    )
    if boundary_path is None:
        failures.update(
            boundary_failures
            or {
                "ruian_boundaries": {
                    "reason_class": "unavailable_offline" if offline else "unreachable",
                    "message": "no RÚIAN boundary file",
                }
            }
        )
    else:
        records[boundary_name], paths[boundary_name], specs[boundary_name] = (
            boundary_record,
            boundary_path,
            boundary_spec_,
        )

    flow_codes, commuting_fingerprint = _commuting_destinations(
        municipality, commuting_run, runs_root
    )
    requested = list(dict.fromkeys(str(c) for c in (destinations or [])))
    if str(code) in requested:
        raise ValueError("The municipality itself cannot be a destination")
    if len(requested) > MAX_DESTINATIONS:
        raise ValueError(f"At most {MAX_DESTINATIONS} destinations are supported")
    chosen = [(c, "requested") for c in requested] or default_destinations(
        municipality, register, flow_codes
    )
    for dest, _role in chosen:
        if dest not in register.names:
            raise ValueError(f"Destination {dest} is not a current municipality")
    if not chosen:
        raise ValueError("No destination could be determined; pass --destination CODE")
    destination_codes = {dest for dest, _role in chosen}
    relevant = destination_codes | {code}

    # Bus stops and the lines that serve the municipality or a destination.
    LOGGER.info("transport: reading JDF stop lists")
    jdf = read_jdf(paths["cisjr_jdf"])
    node_municipality, node_part, stop_rows = {}, {}, {}
    relevant_lines = {}
    places_without_part = stops_without_part_field(jdf.values())
    for index, line in jdf.items():
        touches = False
        for number, stop in line["stops"].items():
            key = bus_stop_key(stop)
            if key not in stop_rows:
                muni, how = map_bus_stop(stop, register)
                part, part_how = (None, None)
                if muni == code:
                    part, part_how = map_part(
                        stop, municipality["name"], parts, places_without_part
                    )
                stop_rows[key] = {
                    "jdf_municipality": stop["municipality"],
                    "jdf_part": stop["part"],
                    "mode": "bus",
                    "stop": stop_label(stop) + f" [{stop['district_code']}]",
                    "municipality_code": muni,
                    "municipality_name": (register.names.get(muni) or {}).get("name"),
                    "part_code": part,
                    "part_name": parts.get(part) if part else None,
                    "mapping": "mapped" if muni else "unmapped",
                    "reason": how if muni is None or muni != code else (part_how or how),
                    "used_for": "",
                }
                node_municipality[key] = muni
                if part:
                    node_part[key] = part
            if node_municipality.get(key) in relevant:
                touches = True
        if touches:
            relevant_lines[index] = line

    # A part field may name a cadastral area that is not a part. If all address points of the
    # area belong to one part, the stop belongs to that part.
    named_areas = {
        key: _norm(row["jdf_part"])
        for key, row in stop_rows.items()
        if row["municipality_code"] == code and not row["part_code"] and row["jdf_part"]
    }
    if named_areas and boundary_path:
        area_parts = parts_of_cadastral_areas(boundary_path, address_path, code)
        for key, area in named_areas.items():
            part = area_parts.get(area)
            if part:
                node_part[key] = part
                stop_rows[key].update(
                    part_code=part, part_name=parts.get(part),
                    reason="cadastral_area_within_one_part",
                )

    def valid_on(line, day):
        return bool(
            line["valid_from"]
            and line["valid_to"]
            and line["valid_from"] <= day <= line["valid_to"]
        )

    numbers = sorted({line["line"] for line in relevant_lines.values()})
    coverage = {}
    for day_type, day in days.items():
        # A line is uncovered only if none of its timetable versions is valid on the day.
        covered = {line["line"] for line in relevant_lines.values() if valid_on(line, day)}
        coverage[day_type] = {
            "day": day.isoformat(),
            "relevant_bus_lines": len(numbers),
            "bus_lines_not_valid_on_day": [n for n in numbers if n not in covered],
        }

    LOGGER.info("transport: reading %d relevant bus lines", len(relevant_lines))
    time_quality = {"bus": Counter(), "rail": Counter()}
    trips = {day_type: [] for day_type in days}
    mismatched_calls = Counter()
    with ZipFile(paths["cisjr_netex_bus"]) as archive:
        members = {
            m.group(1): name
            for name in archive.namelist()
            if (m := re.search(r"_LINE-(\d+)_\d{8}\.xml$", name))
        }
        missing_netex = []
        for index, line in sorted(relevant_lines.items()):
            member = members.get(index)
            if member is None:
                if any(valid_on(line, day) for day in days.values()):
                    missing_netex.append(line["line"])
                continue
            journeys, places = parse_netex(archive.read(member))
            for journey in journeys:
                time_quality["bus"][journey["times"]] += 1
                calls = []
                for place, arrival, departure in journey["calls"]:
                    number = (place or "").rsplit(":", 1)[-1]
                    stop = line["stops"].get(number)
                    if stop is None or _stop_name(places.get(place, "")) != _stop_name(
                        stop_label(stop)
                    ):
                        if (
                            stop is not None
                            and node_municipality.get(bus_stop_key(stop)) in relevant
                        ):
                            mismatched_calls[line["line"]] += 1
                        calls.append((None, arrival, departure))
                        continue
                    calls.append((bus_stop_key(stop), arrival, departure))
                for day_type, day in days.items():
                    # A journey of a timetable version not valid on the day is never
                    # counted, whatever its calendar says.
                    if not valid_on(line, day):
                        continue
                    if _active(journey["calendar"], day):
                        trips[day_type].append(calls)

    # Rail: stations located through SR70 and the RÚIAN cadastral areas.
    for item in coverage.values():
        item["bus_lines_without_netex"] = sorted(set(missing_netex))
        item["bus_lines_with_unmatched_stop_names"] = sorted(mismatched_calls)
    rail_status = "available" if rail_base and sr70_path and boundary_path else "unavailable"
    station_count = 0
    # Stations that may belong to a relevant municipality, or to a part of this one, but
    # cannot be assigned: never counted, only used to find the counts they would change.
    possible_nodes = defaultdict(set)
    possible_municipality = {}
    # Stops at a relevant station under a name that is not its SR70 name are not counted.
    mismatched_stations = {}
    if rail_status == "available":
        sr70 = read_sr70(sr70_path)
        train_files = []
        station_names = {}
        for name in rail_base + [n for n in rail_names if "updates" in n and n in paths]:
            with ZipFile(paths[name]) as archive:
                for member in sorted(archive.namelist()):
                    train_files.append((name, member))
        positions = {}
        for number, entries in sr70.items():
            active = [e for e in entries if e["state"] == "Aktivní" and e["x"] is not None]
            if len(active) == 1:
                positions[number] = (active[0]["x"], active[0]["y"])
                station_names[number] = active[0]["name"]
        LOGGER.info("transport: locating %d stations by cadastral area", len(positions))
        assignment = assign_stations(positions, boundary_path, address_path)
        relevant_stations = set()
        for number, (muni, part, part_name, reason, candidates) in assignment.items():
            key = f"rail:{number}"
            node_municipality[key] = muni
            if muni == code and part:
                node_part[key] = part
            possible = {owner for owner, _part in candidates} & relevant if muni is None else set()
            if possible:
                # Preferring the municipality itself matters only for transfers on foot.
                possible_municipality[key] = code if code in possible else min(possible)
                for owner in possible:
                    possible_nodes[("municipality", owner)].add(key)
            if muni is None or (muni == code and not part):
                for owner, candidate_part in candidates:
                    if owner == code:
                        possible_nodes[("part", candidate_part)].add(key)
            if muni in relevant or possible:
                relevant_stations.add(number)
                stop_rows[key] = {
                    "mode": "rail",
                    "stop": f"{station_names[number]} [SR70 {number}]",
                    "municipality_code": muni,
                    "municipality_name": (register.names.get(muni) or {}).get("name"),
                    "part_code": part if muni == code else None,
                    "part_name": part_name if muni == code else None,
                    "mapping": "mapped" if muni else "unmapped",
                    "reason": reason,
                    "used_for": "",
                }
        station_count = len(relevant_stations - {k.split(":")[1] for k in possible_municipality})
        LOGGER.info("transport: reading trains through %d stations", len(relevant_stations))
        needles = [f'StopPlace:CZ{n}"'.encode() for n in relevant_stations]
        base_by_train, update_by_train = defaultdict(list), defaultdict(list)
        archives = {
            name: ZipFile(paths[name]) for name in dict.fromkeys(n for n, _m in train_files)
        }
        try:
            payloads = ((name, member, archives[name].read(member)) for name, member in train_files)
            matching = [
                (name, member, payload)
                for name, member, payload in payloads
                if any(needle in payload for needle in needles)
            ]
        finally:
            for archive in archives.values():
                archive.close()
        for name, member, payload in matching:
            journeys, places = parse_netex(payload)
            for journey in journeys:
                time_quality["rail"][journey["times"]] += 1
                calls = []
                for place, arrival, departure in journey["calls"]:
                    number = (place or "").rsplit(":CZ", 1)[-1]
                    expected = station_names.get(number)
                    if expected is None or not name_matches(places.get(place, ""), expected):
                        if number in relevant_stations:
                            mismatched_stations[f"{expected} [SR70 {number}]"] = places.get(place)
                        calls.append((None, arrival, departure))
                    else:
                        calls.append((f"rail:{number}", arrival, departure))
                item = (journey, calls, _update_order(name, member))
                target = update_by_train if "updates" in name else base_by_train
                target[journey["train"] or member].append(item)
        for day_type, day in days.items():
            for train, items in base_by_train.items():
                updates = [
                    u for u in update_by_train.get(train, ()) if _active(u[0]["calendar"], day)
                ]
                if updates:
                    trips[day_type].append(max(updates, key=lambda u: u[2])[1])
                    continue
                for journey, calls, _member in items:
                    if _active(journey["calendar"], day):
                        trips[day_type].append(calls)
            for train, items in update_by_train.items():
                if train in base_by_train:
                    continue
                active = [u for u in items if _active(u[0]["calendar"], day)]
                if active:
                    trips[day_type].append(max(active, key=lambda u: u[2])[1])

    # Origins: the municipality and each RÚIAN part; destinations: whole municipalities.
    nodes_of = defaultdict(set)
    for node, muni in node_municipality.items():
        if muni in relevant:
            nodes_of[muni].add(node)
    part_nodes = defaultdict(set)
    for node, part in node_part.items():
        part_nodes[part].add(node)
    unresolved_parts = sum(
        1
        for key, row in stop_rows.items()
        if row["municipality_code"] == code and not row["part_code"]
    )
    partless_nodes = {
        node
        for node, muni in node_municipality.items()
        if muni == code and node not in node_part
    }
    unassigned_nodes = set().union(*possible_nodes.values()) if possible_nodes else set()
    served_unassigned, decisive_unassigned = set(), False
    origins = [("municipality", code, municipality["name"], nodes_of[code])] + [
        ("part", part, name, part_nodes.get(part, set()))
        for part, name in sorted(parts.items(), key=lambda item: item[1])
    ]
    for key, row in stop_rows.items():
        uses = []
        if row["municipality_code"] == code:
            uses.append("origin")
        if row["municipality_code"] in destination_codes:
            uses.append("destination")
        if key in possible_municipality:
            uses.append("not_assigned")
        row["used_for"] = ";".join(uses)

    rows = []
    for day_type, day in days.items():
        day_trips = trips[day_type]
        trips_at = defaultdict(set)
        for position, calls in enumerate(day_trips):
            for node, _arrival, _departure in calls:
                if node is not None:
                    trips_at[node].add(position)

        served_unassigned |= {node for node in unassigned_nodes if trips_at.get(node)}

        def through(nodes, day_trips=day_trips, trips_at=trips_at):
            selected = set()
            for node in nodes:
                selected |= trips_at.get(node, set())
            return [day_trips[position] for position in sorted(selected)]

        LOGGER.info("transport: %s %s, %d trips", day_type, day, len(day_trips))
        lower_bound = bool(
            coverage[day_type]["bus_lines_not_valid_on_day"]
            or coverage[day_type]["bus_lines_without_netex"]
            or coverage[day_type]["bus_lines_with_unmatched_stop_names"]
        )
        for dest, role in chosen:
            dest_nodes = nodes_of.get(dest, set())
            possible_dest = dest_nodes | possible_nodes.get(("municipality", dest), set())
            for origin_type, origin_code, origin_name, origin_nodes in origins:
                possible_origin = origin_nodes | possible_nodes.get(
                    (origin_type, origin_code), set()
                )
                for direction in DIRECTIONS:
                    source, target = (
                        (origin_nodes, dest_nodes)
                        if direction == "to"
                        else (dest_nodes, origin_nodes)
                    )
                    journeys = (
                        connections(
                            through(source),
                            source,
                            target,
                            node_municipality,
                            second_trips=through(target),
                        )
                        if source and target
                        else []
                    )
                    incomplete = False
                    if served_unassigned:
                        # Would the count change if the unassigned stations belonged here?
                        wide_source, wide_target = (
                            (possible_origin, possible_dest)
                            if direction == "to"
                            else (possible_dest, possible_origin)
                        )
                        incomplete = journeys != connections(
                            through(wide_source),
                            wide_source,
                            wide_target,
                            {**node_municipality, **possible_municipality},
                            second_trips=through(wide_target),
                        )
                        decisive_unassigned |= incomplete
                    partless_decisive = False
                    if (
                        partless_nodes
                        and dest_nodes
                        and leading_part
                        and (origin_type, origin_code) == ("part", leading_part["code"])
                    ):
                        # Would the count of the main part change with these stops?
                        wide_nodes = origin_nodes | partless_nodes
                        wide_source, wide_target = (
                            (wide_nodes, dest_nodes)
                            if direction == "to"
                            else (dest_nodes, wide_nodes)
                        )
                        partless_decisive = summarise(journeys) != summarise(
                            connections(
                                through(wide_source),
                                wide_source,
                                wide_target,
                                node_municipality,
                                second_trips=through(wide_target),
                            )
                        )
                    limitations = []
                    if rail_status != "available":
                        limitations.append("rail_timetable_or_station_list_unavailable")
                    if lower_bound:
                        limitations.append("some_relevant_bus_lines_not_counted_on_day")
                    if mismatched_stations:
                        limitations.append("some_station_stops_with_unmatched_names_not_counted")
                    if origin_type == "part" and unresolved_parts:
                        limitations.append("some_stops_of_the_municipality_without_part")
                    if incomplete:
                        limitations.append(STATION_NOT_ASSIGNED)
                    if partless_decisive:
                        limitations.append(STOPS_WITHOUT_PART_DECISIVE)
                    if not origin_nodes or not dest_nodes:
                        values = dict.fromkeys(METRICS)
                        status = STATUS_UNAVAILABLE
                        limitations.append(
                            "no_mapped_stop_in_origin"
                            if not origin_nodes
                            else "no_mapped_stop_in_destination"
                        )
                    elif (incomplete or partless_decisive) and not journeys:
                        # Not an observed zero: an unassigned station or stop has connections.
                        values = dict.fromkeys(METRICS)
                        status = STATUS_UNAVAILABLE
                    else:
                        values = summarise(journeys)
                        status = STATUS_LIMITED
                    rows.append(
                        {
                            "day_type": day_type,
                            "day": day.isoformat(),
                            "direction": direction,
                            "origin_type": origin_type,
                            "origin_code": origin_code,
                            "origin_name": origin_name,
                            "destination_code": dest,
                            "destination_name": register.names[dest]["name"],
                            "destination_role": role,
                            **values,
                            "origin_stops": len(origin_nodes),
                            "destination_stops": len(dest_nodes),
                            "status": status,
                            "limitations": ";".join(limitations),
                        }
                    )

    territory_name, territory_spec, territory_record = territory
    records[territory_name], specs[territory_name] = territory_record, territory_spec
    source_ids = sorted(records)
    evidence = build_evidence(municipality, rows, source_ids)
    stop_list = sorted(
        (
            row
            for row in stop_rows.values()
            if row["used_for"]
            or (
                row["mapping"] == "unmapped"
                and any(
                    name_matches(row.get("jdf_municipality"), register.names[c]["name"])
                    for c in relevant
                )
            )
        ),
        key=lambda row: (row["mode"], row["stop"]),
    )
    unmapped_named = [
        row for row in stop_list if row["mapping"] == "unmapped" and row["mode"] == "bus"
    ]
    stations_not_assigned = [
        {"station": stop_rows[key]["stop"], "reason": stop_rows[key]["reason"]}
        for key in sorted(served_unassigned)
    ]
    state = "complete_with_limitations"
    validation = {
        "municipality": municipality,
        "status": state,
        "export_date": export.isoformat(),
        "representative_days": {k: v.isoformat() for k, v in days.items()},
        "day_selection_rule": (
            "first Tuesday–Thursday after the export date that is not a public holiday and "
            "not in 20 Dec–6 Jan or July–August; the following Sunday under the same rule"
            if not (working_day or sunday)
            else "requested explicitly"
        ),
        "coverage": coverage,
        "rail": {
            "status": rail_status,
            "relevant_stations": station_count,
            "stations_not_assigned": stations_not_assigned,
            "stations_with_unmatched_names": dict(sorted(mismatched_stations.items())),
            "stations_not_assigned_change_counts": decisive_unassigned,
            "timetable_files": [n for n in rail_names if n in paths],
        },
        "unmapped_stops_named_like_a_relevant_municipality": len(unmapped_named),
        "journey_times": {mode: dict(sorted(c.items())) for mode, c in time_quality.items()},
        "stops_of_the_municipality_without_part": unresolved_parts,
        "main_part": leading_part,
        "destinations": [
            {"code": c, "role": r, "name": register.names[c]["name"]} for c, r in chosen
        ],
        "commuting_run_fingerprint": commuting_fingerprint,
        "transfer_rule": {
            "same_stop_minutes": TRANSFER_SAME_NODE_MINUTES,
            "same_municipality_minutes": TRANSFER_SAME_MUNICIPALITY_MINUTES,
        },
        "travel_time_bands": {
            "near_fastest_up_to_extra_minutes": NEAR_FASTEST_MINUTES,
            "slower_up_to_extra_minutes": SLOWER_MINUTES,
        },
        "station_address_radius_m": STATION_ADDRESS_RADIUS_M,
        "station_boundary_tolerance_m": STATION_BOUNDARY_TOLERANCE_M,
        "limitations": list(LIMITATIONS),
        "unavailable_sources": sorted(failures),
        "reference_dates": {
            "timetable_export": export.isoformat(),
            **{k: v.isoformat() for k, v in days.items()},
        },
        "web_publication": "not_implemented",
        "publication_approval": "pending",
    }
    parameters = {
        "analytical_contract_version": CONTRACT_VERSION,
        "municipality": municipality,
        "destinations": [{"code": c, "role": r} for c, r in chosen],
        "representative_days": {k: v.isoformat() for k, v in days.items()},
        "transfer_rule": validation["transfer_rule"],
        "travel_time_bands": validation["travel_time_bands"],
        "station_address_radius_m": STATION_ADDRESS_RADIUS_M,
        "station_boundary_tolerance_m": STATION_BOUNDARY_TOLERANCE_M,
        "jdf_districts": JDF_DISTRICTS,
    }
    identity = {
        "kind": KIND,
        "contract_version": CONTRACT_VERSION,
        "municipality": municipality,
        "parameters": parameters,
        "sources": {name: record["sha256"] for name, record in sorted(records.items())},
        "unavailable_sources": {name: failures[name]["reason_class"] for name in sorted(failures)},
        "commuting_run_fingerprint": commuting_fingerprint,
        "code": _code_hashes(),
        "framework_version": _framework_version(),
    }
    fingerprint = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":"), default=str).encode()
    ).hexdigest()
    existing = _verify_existing(out, fingerprint)
    if existing is not None:
        return {
            "state": existing["state"],
            "fingerprint": fingerprint,
            "result_directory": existing["result_directory"],
        }, True

    result_dir = out / "results" / fingerprint
    if result_dir.exists():
        shutil.rmtree(result_dir)
    result_dir.mkdir(parents=True)
    _write_json(result_dir / "parameters.json", parameters)
    _write_json(
        result_dir / "run_identity.json", {**identity, "analytical_fingerprint": fingerprint}
    )
    _write_json(
        result_dir / "sources.json",
        {
            "verified_objects": {
                name: {
                    "sha256": record["sha256"],
                    "url": record["url"],
                    "provider": specs[name]["provider"],
                    "license": specs[name]["license"],
                    "reference_period": specs[name]["reference_period"],
                    "status": "available",
                }
                for name, record in sorted(records.items())
            },
            "rejected_or_unavailable": {name: failures[name] for name in sorted(failures)},
        },
    )
    _write_json(result_dir / "validation.json", validation)
    _write_json(result_dir / "evidence.json", evidence)
    _write_csv(
        result_dir / "transport_connections.csv", CSV_FIELDS["transport_connections.csv"], rows
    )
    _write_csv(result_dir / "transport_stops.csv", CSV_FIELDS["transport_stops.csv"], stop_list)
    (result_dir / "report.md").write_text(_report(municipality, rows, validation), encoding="utf-8")
    analytical_files = {name: _sha256(result_dir / name) for name in ANALYTICAL_OUTPUT_FILES}
    _write_json(
        result_dir / EXECUTION_METADATA_FILE,
        {
            "invocation": {
                "query": query,
                "district": district,
                "offline": bool(offline),
                "refresh": bool(refresh),
                "destinations": destinations,
                "commuting_run": str(commuting_run) if commuting_run else None,
            },
            "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "source_acquisition": {"records": records, "failures": failures},
            "runtime": {"python": platform.python_version()},
        },
    )
    files = {
        **analytical_files,
        EXECUTION_METADATA_FILE: _sha256(result_dir / EXECUTION_METADATA_FILE),
    }
    checkpoint = {
        "state": state,
        "validation_status": state,
        "contract_version": CONTRACT_VERSION,
        "fingerprint": fingerprint,
        "analytical_fingerprint": fingerprint,
        "artifact_fingerprint": dependencies.artifact_fingerprint(files),
        "result_directory": f"results/{fingerprint}",
        "analytical_files": analytical_files,
        "execution_metadata_file": EXECUTION_METADATA_FILE,
        "files": files,
    }
    _write_json(out / "checkpoint.json", checkpoint)
    return {
        "state": state,
        "fingerprint": fingerprint,
        "result_directory": checkpoint["result_directory"],
    }, False


def _verify_existing(out, fingerprint):
    checkpoint_path = out / "checkpoint.json"
    if not checkpoint_path.is_file():
        return None
    try:
        checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        if checkpoint.get("analytical_fingerprint") != fingerprint:
            return None
        result_dir = out / checkpoint["result_directory"]
        files = checkpoint["files"]
        actual = {path.name for path in result_dir.iterdir() if path.is_file()}
        if actual != set(files):
            return None
        for name, digest in files.items():
            if _sha256(result_dir / name) != digest:
                return None
        return checkpoint
    except (OSError, ValueError, KeyError):
        return None


def build_evidence(municipality, rows, source_ids):
    findings = []
    for row in rows:
        origin = ("M" if row["origin_type"] == "municipality" else "P") + str(row["origin_code"])
        for metric in METRICS:
            value = row[metric]
            if value is None or row["status"] == STATUS_UNAVAILABLE:
                continue
            findings.append(
                {
                    "id": (
                        f"TRANSPORT-{row['day_type'].upper()}-{row['direction'].upper()}-"
                        f"{origin}-{row['destination_code']}-{metric.upper()}"
                    ),
                    "dataset": "transport_connections.csv",
                    "row_key": (
                        f"{row['day_type']}:{row['direction']}:{row['origin_type']}:"
                        f"{row['origin_code']}:{row['destination_code']}"
                    ),
                    "field": metric,
                    "value": value,
                    "unit": "minutes_after_midnight"
                    if metric in TIME_METRICS
                    else ("minutes" if metric == "shortest_minutes" else "connections"),
                    "status": row["status"],
                    "source_ids": source_ids,
                    "kind": "derived",
                    "definition": (
                        f"{row['origin_name']} {'→' if row['direction'] == 'to' else '←'} "
                        f"{row['destination_name']}, {row['day']} ({metric})"
                    ),
                    "reference_date": row["day"],
                    "limitations": row["limitations"],
                }
            )
    identifiers = [item["id"] for item in findings]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("Duplicate transport evidence identifiers")
    return {
        "municipality": municipality,
        "status": "complete_with_limitations",
        "findings": findings,
        "limitations": list(LIMITATIONS),
    }


def _report(municipality, rows, validation):
    lines = [
        f"# Spojení veřejnou dopravou: {municipality['name']} ({municipality['code']})",
        "",
        f"Jízdní řády CIS JŘ, export {validation['export_date']}; pracovní den "
        f"{validation['representative_days']['working']}, neděle "
        f"{validation['representative_days']['sunday']}.",
        "",
        "| Den | Směr | Cíl | Spojení | Přímá | S přestupem | První | Poslední "
        "| Nejkratší | Nejvýš o 10 min déle | O 10–30 min déle | O víc než 30 min déle |",
        "| --- | --- | --- | ---: | ---: | ---: | --- | --- | ---: | ---: | ---: | ---: |",
    ]
    for row in rows:
        if row["origin_type"] != "municipality":
            continue
        lines.append(
            f"| {row['day_type']} | {row['direction']} | {row['destination_name']}"
            f"{' (neúplné údaje)' if STATION_NOT_ASSIGNED in row['limitations'] else ''} | "
            f"{row['connections'] if row['connections'] is not None else '—'} | "
            f"{row['direct'] if row['direct'] is not None else '—'} | "
            f"{row['with_transfer'] if row['with_transfer'] is not None else '—'} | "
            f"{_hhmm(row['first_departure'])} | {_hhmm(row['last_departure'])} | "
            f"{row['shortest_minutes'] if row['shortest_minutes'] is not None else '—'} | "
            + " | ".join(
                str(row[metric]) if row[metric] is not None else "—"
                for metric in ("near_fastest", "slower", "much_slower")
            )
            + " |"
        )
    stations = validation["rail"]["stations_not_assigned"]
    if stations:
        lines += ["", "Nepřiřazené stanice s vlaky: " + ", ".join(s["station"] for s in stations)]
    lines += ["", "Omezení: " + ", ".join(LIMITATIONS), ""]
    return "\n".join(lines)
