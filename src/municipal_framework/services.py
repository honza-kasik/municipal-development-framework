"""Registered basic services and their straight-line accessibility by municipality part.

The workflow combines three official registers, all pinned in the shared content-addressed
cache:

* the MŠMT school register (Rejstřík škol a školských zařízení, whole-country JSON-LD) for
  nursery and basic schools, their places of education and registered capacities;
* the ÚZIS national register of health-service providers (NRPZS, monthly CSV) for general
  practitioners, paediatricians, dentists, gynaecologists and pharmacies;
* the ČÚZK RÚIAN address points (whole-country CSV) to locate every service by its official
  address-point code.

A validated phase 8A spatial run supplies the registered building points with dwelling
counts that define each municipality part's dwelling-weighted residential centroid.

Every service is located only through the address-point code recorded in its register;
records without a code or with a code that RÚIAN does not know are reported as unmatched
and are never geocoded from text.  Registration is not proof of operation, a registered
capacity is not the number of free places and a straight-line distance is not a travel
time.  Capacity belongs to a school or facility (IZO) and is counted once, never per place
of education.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import platform
import re
import shutil
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zipfile import ZipFile

from municipal_framework import dependencies
from municipal_framework.cz import spatial_sources

KIND = "services"
CONTRACT_VERSION = "1.0.0"
EXECUTION_METADATA_FILE = "execution.json"
DEFAULT_OUT = Path("runs/services")
DEFAULT_CACHE = Path(".municipal-cache/cz-services")
STATUS_VALIDATED = "validated"
STATUS_LIMITED = "validated_with_limitations"
STATUS_UNAVAILABLE = "unavailable"
STATUS_REJECTED = "rejected"
SUPPORTED_SPATIAL_CONTRACTS = {"1.2.0"}

SCHOOL_REGISTER_URL = (
    "https://lkod-ftp.msmt.gov.cz/00022985/88a7c12b-6084-4e47-8b50-46097c6e683f/RSSZ-cela-CR.jsonld"
)
NRPZS_URL = "https://nrpzs.uzis.cz/res/file/export/export-{month}.csv"
ADDRESS_URL = "https://vdp.cuzk.gov.cz/vymenny_format/csv/{day}_OB_ADR_csv.zip"

# Service types.  School types use the MŠMT codebook AKDT (druh) and capacity units BBJK;
# health types use the exact NRPZS field-of-care value or facility kind.
SERVICE_TYPES = {
    "kindergarten": {
        "label": "Mateřská škola",
        "family": "school",
        "school_kind": "A00",
        "capacity_unit": "04",
        "capacity_unit_label": "dítě",
    },
    "basic_school": {
        "label": "Základní škola",
        "family": "school",
        "school_kind": "B00",
        "capacity_unit": "01",
        "capacity_unit_label": "žák",
    },
    "gp_adult": {
        "label": "Praktický lékař pro dospělé",
        "family": "health",
        "care_field": "všeobecné praktické lékařství",
    },
    "gp_child": {
        "label": "Praktický lékař pro děti a dorost",
        "family": "health",
        "care_field": "praktické lékařství pro děti a dorost",
    },
    "dentist": {
        "label": "Zubní lékař",
        "family": "health",
        "care_field": "zubní lékařství",
    },
    "gynaecology": {
        "label": "Gynekolog",
        "family": "health",
        "care_field": "gynekologie a porodnictví",
    },
    "pharmacy": {
        "label": "Lékárna",
        "family": "health",
        "facility_kind": "Lékárna",
    },
}
SERVICE_ORDER = tuple(SERVICE_TYPES)

ANALYTICAL_OUTPUT_FILES = (
    "parameters.json",
    "run_identity.json",
    "sources.json",
    "validation.json",
    "evidence.json",
    "service_locations.csv",
    "service_counts_by_part.csv",
    "service_accessibility.csv",
    "school_capacity.csv",
    "part_centroids.csv",
    "source_coverage.csv",
    "service_points.geojson",
    "report.md",
)

CSV_FIELDS = {
    "service_locations.csv": (
        "service_id",
        "service_type",
        "service_label",
        "source_id",
        "register_id",
        "facility_id",
        "name",
        "address_code",
        "address_matched",
        "municipality_code",
        "in_municipality",
        "municipality_part_code",
        "municipality_part_name",
        "x_5514",
        "y_5514",
        "status",
        "limitations",
    ),
    "service_counts_by_part.csv": (
        "geography_level",
        "geography_code",
        "geography_name",
        "service_type",
        "service_label",
        "registered_places",
        "unique_addresses",
        "status",
    ),
    "service_accessibility.csv": (
        "municipality_part_code",
        "municipality_part_name",
        "service_type",
        "service_label",
        "centroid_status",
        "nearest_service_id",
        "nearest_in_municipality",
        "nearest_municipality_code",
        "nearest_part_code",
        "distance_m",
        "services_within_part",
        "search_scope",
        "status",
        "limitations",
    ),
    "school_capacity.csv": (
        "facility_id",
        "service_type",
        "service_label",
        "name",
        "capacity",
        "capacity_unit",
        "capacity_unit_label",
        "places_in_municipality",
        "places_outside_municipality",
        "municipality_part_codes",
        "part_allocation",
        "status",
        "limitations",
    ),
    "part_centroids.csv": (
        "municipality_part_code",
        "municipality_part_name",
        "residential_buildings",
        "dwellings_weight",
        "x_5514",
        "y_5514",
        "method",
        "status",
        "limitations",
    ),
    "source_coverage.csv": (
        "source_id",
        "service_family",
        "records_in_scope",
        "records_with_address_code",
        "records_matched",
        "records_unmatched",
        "records_without_code",
        "unlocated_records_naming_municipality",
        "status",
    ),
}

LIMITATIONS = (
    "registration_is_not_proof_of_operation_or_opening_hours",
    "registered_capacity_is_not_free_places_or_demand",
    "straight_line_distance_is_not_travel_time_or_route_distance",
    "registered_places_are_not_physicians_or_full_time_equivalents",
    "dwelling_weighted_centroid_is_not_population_weighted",
    "catchment_areas_and_cross_municipality_attendance_not_modelled",
    "unmatched_address_codes_reported_never_text_geocoded",
)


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
            writer.writerow({field: _cell(row.get(field)) for field in fields})


def _cell(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return f"{value:.2f}"
    return value


def _code_hashes():
    root = Path(__file__).resolve().parent
    names = ("services.py", "dependencies.py", "cz/spatial_sources.py", "ingest.py")
    return {name: _sha256(root / name) for name in names if (root / name).is_file()}


def _framework_version():
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("municipal-development-framework")
    except PackageNotFoundError:  # pragma: no cover - editable checkouts always install
        return None


def _source_spec(provider, url, *, reference_period, fmt, license_text, limitations):
    return {
        "provider": provider,
        "url": url,
        "format": fmt,
        "reference_period": reference_period,
        "revision_status": "Official public register snapshot; exact bytes pinned on retrieval",
        "limitations": limitations,
        "license": license_text,
    }


def school_register_spec():
    return _source_spec(
        "Ministerstvo školství, mládeže a tělovýchovy",
        SCHOOL_REGISTER_URL,
        reference_period="current snapshot; register output date recorded from datumVystupu",
        fmt="JSON-LD",
        license_text=(
            "Otevřená data MŠMT; podmínky užití: neobsahuje osobní údaje ani autorská díla "
            "(data.gov.cz podmínky užití)"
        ),
        limitations=(
            "Registered schools, places of education and highest permitted capacities; "
            "registration is not proof of operation and capacity is not free places."
        ),
    )


def nrpzs_spec(month):
    return _source_spec(
        "Ústav zdravotnických informací a statistiky ČR",
        NRPZS_URL.format(month=month),
        reference_period=f"monthly export {month}",
        fmt="CSV (windows-1250, semicolon)",
        license_text="Otevřená data NRPZS, ÚZIS ČR",
        limitations=(
            "Registered places of provision of health services; a place is not a physician, "
            "a full-time equivalent, opening hours or available appointments."
        ),
    )


def address_spec(day):
    return _source_spec(
        "Český úřad zeměměřický a katastrální",
        ADDRESS_URL.format(day=day),
        reference_period=f"RÚIAN address points valid on {day}",
        fmt="ZIP of CSV (windows-1250, semicolon), coordinates S-JTSK",
        license_text="CC BY 4.0, Český úřad zeměměřický a katastrální",
        limitations="Address points only; an address point is not a building entrance.",
    )


def _month_candidates(today, count=3):
    first = today.replace(day=1)
    months = []
    for _ in range(count):
        months.append(first.strftime("%Y-%m"))
        first = (first - timedelta(days=1)).replace(day=1)
    return months


def _month_end_candidates(today, count=3):
    first = today.replace(day=1)
    days = []
    for _ in range(count):
        last = first - timedelta(days=1)
        days.append(last.strftime("%Y%m%d"))
        first = last.replace(day=1)
    return days


def _pinned(cache, prefix):
    pins = Path(cache) / "pins"
    if not pins.is_dir():
        return []
    return sorted((path.stem[len(prefix) :] for path in pins.glob(f"{prefix}*.json")), reverse=True)


def _acquire_dated(cache, prefix, candidates, spec_for, *, offline, refresh):
    """Acquire the newest available dated snapshot; offline uses the newest pinned one."""
    failures = {}
    if offline:
        candidates = _pinned(cache, prefix)
    for stamp in candidates:
        name = f"{prefix}{stamp}"
        spec = spec_for(stamp)
        record, path, failure = spatial_sources.acquire_one(
            name, spec, cache, offline=offline, refresh=refresh
        )
        if failure is None:
            return name, spec, record, path, failures
        failures[name] = failure
    return None, None, None, None, failures


# --------------------------------------------------------------------------- parsing


def _address_entry(row):
    try:
        y = float(row["Souřadnice Y"])
        x = float(row["Souřadnice X"])
    except (KeyError, ValueError):
        return None
    if not (math.isfinite(x) and math.isfinite(y)) or x <= 0 or y <= 0:
        return None
    return {
        "municipality_code": (row.get("Kód obce") or "").strip(),
        "municipality_name": (row.get("Název obce") or "").strip(),
        "part_code": (row.get("Kód části obce") or "").strip(),
        "part_name": (row.get("Název části obce") or "").strip(),
        # EPSG:5514 (Krovak East North) is the negated S-JTSK Y/X pair.
        "x": -y,
        "y": -x,
    }


def load_addresses(path, codes, municipality_code):
    """Address points for the requested codes plus every point of the municipality."""
    wanted = {str(code) for code in codes}
    found = {}
    parts = {}
    invalid = 0
    with ZipFile(path) as archive:
        for member in sorted(archive.namelist()):
            if not member.lower().endswith(".csv"):
                continue
            is_target = f"_OB_{municipality_code}_" in member
            with archive.open(member) as raw:
                reader = csv.DictReader(io.TextIOWrapper(raw, encoding="cp1250"), delimiter=";")
                for row in reader:
                    code = (row.get("Kód ADM") or "").strip()
                    if code not in wanted and not is_target:
                        continue
                    entry = _address_entry(row)
                    if entry is None:
                        invalid += 1
                        continue
                    if code in wanted:
                        found[code] = entry
                    if is_target and entry["municipality_code"] == str(municipality_code):
                        parts.setdefault(entry["part_code"], entry["part_name"])
    return found, parts, invalid


def count_part_addresses(path, municipality_code):
    """Number of address points in each part of the municipality."""
    counts = {}
    with ZipFile(path) as archive:
        for member in sorted(archive.namelist()):
            if f"_OB_{municipality_code}_" not in member or not member.lower().endswith(".csv"):
                continue
            with archive.open(member) as raw:
                reader = csv.DictReader(io.TextIOWrapper(raw, encoding="cp1250"), delimiter=";")
                for row in reader:
                    part = (row.get("Kód části obce") or "").strip()
                    if part and (row.get("Kód obce") or "").strip() == str(municipality_code):
                        counts[part] = counts.get(part, 0) + 1
    return counts


def parse_school_register(path):
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    output_date = payload.get("datumVystupu")
    facilities = []
    for subject in payload.get("list") or []:
        for facility in subject.get("skolyAZarizeni") or []:
            kind = facility.get("druh")
            service_type = next(
                (name for name, spec in SERVICE_TYPES.items() if spec.get("school_kind") == kind),
                None,
            )
            if service_type is None:
                continue
            unit = SERVICE_TYPES[service_type]["capacity_unit"]
            capacities = [
                item.get("nejvyssiPovolenyPocet")
                for item in facility.get("kapacity") or []
                if item.get("mernaJednotka") == unit
            ]
            capacity = None
            if len(capacities) == 1 and isinstance(capacities[0], int) and capacities[0] >= 0:
                capacity = capacities[0]
            places = []
            for place in facility.get("mistaVyuky") or []:
                address = place.get("adresa") or {}
                code = address.get("kodRUIAN")
                places.append(
                    {
                        "place_id": str(place.get("IDmista") or ""),
                        "address_code": str(code) if code else None,
                        "town": address.get("obec"),
                    }
                )
            facilities.append(
                {
                    "service_type": service_type,
                    "facility_id": str(facility.get("izo") or ""),
                    "name": (subject.get("uplnyNazev") or facility.get("uplnyNazev") or "").strip(),
                    "capacity": capacity,
                    "capacity_entries": len(capacities),
                    "places": places,
                }
            )
    return _iso_date(output_date), facilities


def _iso_date(value):
    """Return the YYYY-MM-DD date of a register output, or None when it is not one."""
    match = re.match(r"^\s*(\d{4}-\d{2}-\d{2})(?:$|[T ])", str(value or ""))
    if not match:
        return None
    try:
        return date.fromisoformat(match.group(1)).isoformat()
    except ValueError:
        return None


def _health_types(row):
    fields = {item.strip() for item in (row.get("OborPece") or "").split(",") if item.strip()}
    kind = (row.get("DruhZarizeni") or "").strip()
    types = []
    for name, spec in SERVICE_TYPES.items():
        if spec["family"] != "health":
            continue
        if spec.get("care_field") and spec["care_field"] in fields:
            types.append(name)
        elif spec.get("facility_kind") and spec["facility_kind"] == kind:
            types.append(name)
    return types


def parse_nrpzs(path):
    text = Path(path).read_bytes().decode("cp1250")
    reader = csv.DictReader(io.StringIO(text), delimiter=";")
    required = {"MistoPoskytovaniId", "DruhZarizeni", "OborPece", "RUIANKod"}
    if not required <= set(reader.fieldnames or ()):
        raise ValueError("NRPZS export lacks required columns")
    places = []
    for row in reader:
        for service_type in _health_types(row):
            code = (row.get("RUIANKod") or "").strip()
            places.append(
                {
                    "service_type": service_type,
                    "register_id": (row.get("MistoPoskytovaniId") or "").strip(),
                    "facility_id": (row.get("ZdravotnickeZarizeniKod") or "").strip(),
                    "address_code": code or None,
                    "town": (row.get("Obec") or "").strip() or None,
                }
            )
    return places


# --------------------------------------------------------------------------- spatial


def _resolve_spatial(query, district, spatial_run, runs_root):
    if spatial_run is not None:
        candidate = dependencies.validate_candidate(Path(spatial_run), runs_root)
        if candidate["kind"] != "spatial":
            raise ValueError(f"--spatial-run is not a spatial run: {spatial_run}")
        if not dependencies.municipality_matches(candidate["municipality"], query, district):
            raise ValueError("--spatial-run belongs to a different municipality")
        return candidate
    matches = []
    for run_dir in dependencies.discover_run_directories(runs_root):
        try:
            candidate = dependencies.validate_candidate(run_dir, runs_root)
        except (ValueError, KeyError, OSError):
            continue
        if candidate["kind"] == "spatial" and dependencies.municipality_matches(
            candidate["municipality"], query, district
        ):
            matches.append(candidate)
    if not matches:
        raise ValueError(
            "No validated spatial run found for this municipality; run "
            "`municipal-framework spatial` first or pass --spatial-run"
        )
    matches.sort(key=lambda item: (str(item.get("path")), item["fingerprint"]))
    return matches[-1]


def _spatial_result_dir(candidate):
    run_dir = Path(candidate["path"])
    checkpoint = json.loads((run_dir / "checkpoint.json").read_text(encoding="utf-8"))
    return run_dir / checkpoint["result_directory"]


def part_centroids(building_points_path, parts):
    """Dwelling-weighted centroid of registered residential building points per part."""
    import geopandas

    frame = geopandas.read_parquet(building_points_path)
    if frame.crs is None or frame.crs.to_epsg() != 5514:
        raise ValueError("Spatial building points are not in EPSG:5514")
    totals = {}
    for row in frame.itertuples(index=False):
        part = getattr(row, "building_part_code", None)
        dwellings = getattr(row, "dwelling_count", None)
        geometry = row.geometry
        if (
            part is None
            or (isinstance(part, float) and math.isnan(part))
            or dwellings is None
            or (isinstance(dwellings, float) and math.isnan(dwellings))
            or dwellings <= 0
            or geometry is None
            or geometry.is_empty
        ):
            continue
        key = str(int(part)) if isinstance(part, float) else str(part)
        entry = totals.setdefault(key, [0.0, 0.0, 0.0, 0])
        entry[0] += geometry.x * dwellings
        entry[1] += geometry.y * dwellings
        entry[2] += dwellings
        entry[3] += 1
    rows = []
    for code, name in sorted(parts.items()):
        entry = totals.get(code)
        if not entry or entry[2] <= 0:
            rows.append(
                {
                    "municipality_part_code": code,
                    "municipality_part_name": name,
                    "residential_buildings": 0,
                    "dwellings_weight": None,
                    "method": "dwelling_weighted_building_points",
                    "status": STATUS_UNAVAILABLE,
                    "limitations": "no_registered_dwellings_in_part",
                }
            )
            continue
        rows.append(
            {
                "municipality_part_code": code,
                "municipality_part_name": name,
                "residential_buildings": entry[3],
                "dwellings_weight": int(entry[2]),
                "x_5514": entry[0] / entry[2],
                "y_5514": entry[1] / entry[2],
                "method": "dwelling_weighted_building_points",
                "status": STATUS_LIMITED,
                "limitations": "dwelling_weighted_centroid_is_not_population_weighted",
            }
        )
    return rows


# --------------------------------------------------------------------------- analysis


def _locate(rows, addresses, municipality_code, parts):
    for row in rows:
        entry = addresses.get(row["address_code"]) if row["address_code"] else None
        row["address_matched"] = entry is not None
        if entry is None:
            row["status"] = STATUS_REJECTED
            row["limitations"] = (
                "no_address_code_in_register"
                if not row["address_code"]
                else "address_code_not_in_ruian"
            )
            row["in_municipality"] = None
            continue
        row["municipality_code"] = entry["municipality_code"]
        row["in_municipality"] = entry["municipality_code"] == str(municipality_code)
        row["x_5514"], row["y_5514"] = entry["x"], entry["y"]
        if row["in_municipality"]:
            row["municipality_part_code"] = entry["part_code"]
            row["municipality_part_name"] = parts.get(entry["part_code"], entry["part_name"])
        row["status"] = STATUS_VALIDATED
        row["limitations"] = "registration_is_not_proof_of_operation"
    return rows


def _nearest(centroid, candidates):
    best = None
    for row in candidates:
        distance = math.hypot(
            row["x_5514"] - centroid["x_5514"], row["y_5514"] - centroid["y_5514"]
        )
        key = (distance, row["service_id"])
        if best is None or key < best[0]:
            best = (key, row)
    return best


def analyse(municipality, parts, centroids, school_facilities, health_places, addresses):
    code = str(municipality["code"])
    locations = []
    for facility in school_facilities:
        for place in facility["places"]:
            locations.append(
                {
                    "service_id": f"{facility['service_type']}:{facility['facility_id']}:"
                    f"{place['place_id'] or place['address_code']}",
                    "service_type": facility["service_type"],
                    "service_label": SERVICE_TYPES[facility["service_type"]]["label"],
                    "source_id": "msmt_school_register",
                    "register_id": place["place_id"],
                    "facility_id": facility["facility_id"],
                    "name": facility["name"],
                    "address_code": place["address_code"],
                    "register_town": place.get("town"),
                }
            )
    for place in health_places:
        locations.append(
            {
                "service_id": f"{place['service_type']}:{place['register_id']}",
                "service_type": place["service_type"],
                "service_label": SERVICE_TYPES[place["service_type"]]["label"],
                "source_id": "nrpzs",
                "register_id": place["register_id"],
                "facility_id": place["facility_id"],
                # Health-provider names can identify individual physicians: never exported.
                "name": None,
                "address_code": place["address_code"],
                "register_town": place.get("town"),
            }
        )
    seen = set()
    unique = []
    for row in sorted(locations, key=lambda item: item["service_id"]):
        if row["service_id"] in seen:
            continue
        seen.add(row["service_id"])
        unique.append(row)
    locations = _locate(unique, addresses, code, parts)
    located = [row for row in locations if row["address_matched"]]

    counts = []
    for service_type in SERVICE_ORDER:
        label = SERVICE_TYPES[service_type]["label"]
        inside = [
            row for row in located if row["in_municipality"] and row["service_type"] == service_type
        ]
        counts.append(
            {
                "geography_level": "municipality",
                "geography_code": code,
                "geography_name": municipality.get("name"),
                "service_type": service_type,
                "service_label": label,
                "registered_places": len(inside),
                "unique_addresses": len({row["address_code"] for row in inside}),
                "status": STATUS_VALIDATED,
            }
        )
        for part_code, part_name in sorted(parts.items()):
            in_part = [row for row in inside if row.get("municipality_part_code") == part_code]
            counts.append(
                {
                    "geography_level": "municipality_part",
                    "geography_code": part_code,
                    "geography_name": part_name,
                    "service_type": service_type,
                    "service_label": label,
                    "registered_places": len(in_part),
                    "unique_addresses": len({row["address_code"] for row in in_part}),
                    "status": STATUS_VALIDATED,
                }
            )

    accessibility = []
    for centroid in centroids:
        for service_type in SERVICE_ORDER:
            label = SERVICE_TYPES[service_type]["label"]
            base = {
                "municipality_part_code": centroid["municipality_part_code"],
                "municipality_part_name": centroid["municipality_part_name"],
                "service_type": service_type,
                "service_label": label,
                "centroid_status": centroid["status"],
                "search_scope": "national_register_located_points",
                "services_within_part": sum(
                    1
                    for row in located
                    if row["in_municipality"]
                    and row["service_type"] == service_type
                    and row.get("municipality_part_code") == centroid["municipality_part_code"]
                ),
            }
            if centroid["status"] == STATUS_UNAVAILABLE:
                accessibility.append(
                    {**base, "status": STATUS_UNAVAILABLE, "limitations": "no_part_centroid"}
                )
                continue
            candidates = [row for row in located if row["service_type"] == service_type]
            nearest = _nearest(centroid, candidates)
            if nearest is None:
                accessibility.append(
                    {**base, "status": STATUS_UNAVAILABLE, "limitations": "no_located_service"}
                )
                continue
            (distance, _), row = nearest
            accessibility.append(
                {
                    **base,
                    "nearest_service_id": row["service_id"],
                    "nearest_in_municipality": row["in_municipality"],
                    "nearest_municipality_code": row["municipality_code"],
                    "nearest_part_code": row.get("municipality_part_code"),
                    "distance_m": round(distance, 1),
                    "status": STATUS_LIMITED,
                    "limitations": (
                        "straight_line_distance_is_not_travel_time;"
                        "dwelling_weighted_centroid_is_not_population_weighted"
                    ),
                }
            )

    capacity = []
    by_id = {}
    for row in locations:
        if row["source_id"] == "msmt_school_register":
            by_id.setdefault((row["service_type"], row["facility_id"]), []).append(row)
    for facility in school_facilities:
        places = by_id.get((facility["service_type"], facility["facility_id"]), [])
        inside = [row for row in places if row.get("in_municipality")]
        if not inside:
            continue
        outside = [row for row in places if row.get("in_municipality") is False]
        unknown = [row for row in places if row.get("in_municipality") is None]
        part_codes = sorted({row["municipality_part_code"] for row in inside})
        spec = SERVICE_TYPES[facility["service_type"]]
        limitations = ["registered_capacity_is_not_free_places_or_demand"]
        if facility["capacity"] is None:
            status = STATUS_UNAVAILABLE
            limitations.append(
                "capacity_missing" if facility["capacity_entries"] == 0 else "capacity_ambiguous"
            )
        elif outside or unknown:
            status = STATUS_LIMITED
            limitations.append("facility_has_places_outside_municipality_or_unlocated")
        else:
            status = STATUS_VALIDATED
        capacity.append(
            {
                "facility_id": facility["facility_id"],
                "service_type": facility["service_type"],
                "service_label": spec["label"],
                "name": facility["name"],
                "capacity": facility["capacity"],
                "capacity_unit": spec["capacity_unit"],
                "capacity_unit_label": spec["capacity_unit_label"],
                "places_in_municipality": len(inside),
                "places_outside_municipality": len(outside) + len(unknown),
                "municipality_part_codes": ";".join(part_codes),
                # Capacity is registered per facility, never split between places or parts.
                "part_allocation": (
                    "single_part"
                    if len(part_codes) == 1 and not (outside or unknown)
                    else "not_allocatable_between_places"
                ),
                "status": status,
                "limitations": ";".join(limitations),
            }
        )
    capacity.sort(key=lambda item: (SERVICE_ORDER.index(item["service_type"]), item["facility_id"]))
    return locations, counts, accessibility, capacity


def _coverage(locations, source_id, family, municipality_name):
    rows = [row for row in locations if row["source_id"] == source_id]
    with_code = [row for row in rows if row["address_code"]]
    matched = [row for row in with_code if row["address_matched"]]
    unmatched = [row for row in with_code if not row["address_matched"]]
    # Diagnostic only: register text names the municipality, but the record cannot be located.
    named_here = [
        row
        for row in rows
        if not row["address_matched"]
        and dependencies.normalized(row.get("register_town"))
        == dependencies.normalized(municipality_name)
    ]
    return {
        "source_id": source_id,
        "service_family": family,
        "records_in_scope": len(rows),
        "records_with_address_code": len(with_code),
        "records_matched": len(matched),
        "records_unmatched": len(unmatched),
        "records_without_code": len(rows) - len(with_code),
        "unlocated_records_naming_municipality": len(named_here),
        "status": STATUS_VALIDATED if len(matched) == len(rows) else STATUS_LIMITED,
    }


# --------------------------------------------------------------------------- evidence


def _finding(
    identifier,
    dataset,
    row_key,
    field,
    value,
    unit,
    status,
    source_ids,
    kind,
    definition,
    reference_date=None,
):
    return {
        "id": identifier,
        "dataset": dataset,
        "row_key": row_key,
        "field": field,
        "value": value,
        "unit": unit,
        "status": status,
        "source_ids": sorted(source_ids),
        "kind": kind,
        "definition": definition,
        "reference_date": reference_date,
    }


def build_evidence(municipality, counts, accessibility, capacity, centroids, source_ids, dates):
    findings = []
    for row in counts:
        family = SERVICE_TYPES[row["service_type"]]["family"]
        source = source_ids["school" if family == "school" else "health"]
        findings.append(
            _finding(
                f"SERVICES-COUNT-{row['geography_level']}-{row['geography_code']}-{row['service_type']}".upper(),
                "service_counts_by_part.csv",
                f"{row['geography_level']}:{row['geography_code']}:{row['service_type']}",
                "registered_places",
                row["registered_places"],
                "registered_places",
                row["status"],
                [source, source_ids["address"]],
                "observed_registered",
                "Registered places located by official RÚIAN address code; "
                "not physicians or opening hours",
                dates["school" if family == "school" else "health"],
            )
        )
    for row in accessibility:
        if row.get("distance_m") is None:
            continue
        family = SERVICE_TYPES[row["service_type"]]["family"]
        findings.append(
            _finding(
                f"SERVICES-DISTANCE-{row['municipality_part_code']}-{row['service_type']}".upper(),
                "service_accessibility.csv",
                f"municipality_part:{row['municipality_part_code']}:{row['service_type']}",
                "distance_m",
                row["distance_m"],
                "metres_straight_line_epsg5514",
                row["status"],
                [
                    source_ids["school" if family == "school" else "health"],
                    source_ids["address"],
                ],
                "derived",
                "Straight-line distance from the dwelling-weighted part centroid to the "
                "nearest located registered service",
                dates["school" if family == "school" else "health"],
            )
        )
    for row in capacity:
        findings.append(
            _finding(
                f"SERVICES-CAPACITY-{row['service_type']}-{row['facility_id']}".upper(),
                "school_capacity.csv",
                f"facility:{row['service_type']}:{row['facility_id']}",
                "capacity",
                row["capacity"],
                row["capacity_unit_label"],
                row["status"],
                [source_ids["school"], source_ids["address"]],
                "observed_registered",
                "Highest permitted number registered for the whole school or facility; "
                "not free places",
                dates["school"],
            )
        )
    identifiers = [item["id"] for item in findings]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("Service evidence identifiers are not unique")
    return {
        "municipality": municipality,
        "status": "complete_with_limitations",
        "definitions": {
            "registered_places": (
                "Number of registered places of provision or education located in the area."
            ),
            "distance_m": (
                "Straight-line distance in EPSG:5514 metres; not a route or a travel time."
            ),
            "capacity": (
                "Highest permitted number of children or pupils for the whole facility (IZO)."
            ),
        },
        "limitations": list(LIMITATIONS),
        "consumption_contract": {
            "consumable_statuses": [STATUS_VALIDATED, STATUS_LIMITED],
            "excluded_statuses": [STATUS_UNAVAILABLE, STATUS_REJECTED],
            "missing_values_are_not_zero": True,
        },
        "findings": findings,
    }


# --------------------------------------------------------------------------- outputs


def _geojson(locations):
    from pyproj import Transformer

    transformer = Transformer.from_crs(5514, 4326, always_xy=True)
    features = []
    for row in locations:
        if not row.get("in_municipality"):
            continue
        lon, lat = transformer.transform(row["x_5514"], row["y_5514"])
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [round(lon, 7), round(lat, 7)]},
                "properties": {
                    "service_id": row["service_id"],
                    "service_type": row["service_type"],
                    "service_label": row["service_label"],
                    "name": row["name"],
                    "municipality_part_code": row.get("municipality_part_code"),
                    "source_id": row["source_id"],
                },
            }
        )
    return {"type": "FeatureCollection", "crs_note": "EPSG:4326", "features": features}


def _report(municipality, counts, accessibility, capacity, dates):
    lines = [
        f"# Služby v obci {municipality.get('name')} ({municipality['code']})",
        "",
        f"Rejstřík škol k {dates['school']}, NRPZS {dates['health']}, "
        f"adresy RÚIAN k {dates['address']}.",
        "",
        "Registrace neznamená provoz, kapacita neznamená volná místa a vzdálenost vzdušnou čarou",
        "není doba cesty.",
        "",
        "| Služba | Místa v obci |",
        "| --- | ---: |",
    ]
    for row in counts:
        if row["geography_level"] == "municipality":
            lines.append(f"| {row['service_label']} | {row['registered_places']} |")
    lines += ["", "## Nejbližší služba z částí obce (vzdušnou čarou)", ""]
    for row in accessibility:
        if row.get("distance_m") is not None:
            lines.append(
                f"- {row['municipality_part_name']}: {row['service_label']} "
                f"{row['distance_m'] / 1000:.1f} km"
            )
    lines += ["", f"Školy a školky s kapacitou v obci: {len(capacity)}.", ""]
    return "\n".join(lines)


def _analytical_fingerprint(identity):
    payload = json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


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


def run(
    query,
    *,
    district=None,
    spatial_run=None,
    runs_root=Path("runs"),
    out=DEFAULT_OUT,
    cache=DEFAULT_CACHE,
    offline=False,
    refresh=False,
    today=None,
):
    """Acquire the registers, locate services and write a verified services run."""
    if offline and refresh:
        raise ValueError("--offline and --refresh are mutually exclusive")
    out, cache, runs_root = Path(out), Path(cache), Path(runs_root)
    today = today or date.today()
    spatial = _resolve_spatial(query, district, spatial_run, runs_root)
    if spatial.get("contract_version") not in SUPPORTED_SPATIAL_CONTRACTS:
        raise ValueError(f"Unsupported spatial contract {spatial.get('contract_version')}")
    municipality = dict(spatial["municipality"])
    code = str(municipality["code"])
    spatial_dir = _spatial_result_dir(spatial)

    failures = {}
    school_name = "msmt_school_register"
    school_spec = school_register_spec()
    school_record, school_path, failure = spatial_sources.acquire_one(
        school_name, school_spec, cache, offline=offline, refresh=refresh
    )
    if failure:
        failures[school_name] = failure
    health_name, health_spec, health_record, health_path, health_failures = _acquire_dated(
        cache,
        "nrpzs_places_",
        _month_candidates(today),
        nrpzs_spec,
        offline=offline,
        refresh=refresh,
    )
    address_name, address_spec_, address_record, address_path, address_failures = _acquire_dated(
        cache,
        "ruian_addresses_",
        _month_end_candidates(today),
        address_spec,
        offline=offline,
        refresh=refresh,
    )
    if address_path is None:
        failures.update(address_failures)
        raise ValueError(
            "RÚIAN address points are unavailable; services cannot be located: "
            + json.dumps(failures, ensure_ascii=False)
        )
    if health_path is None:
        failures.update(health_failures)
    if school_path is None and health_path is None:
        raise ValueError(
            "Neither the school register nor NRPZS is available: "
            + json.dumps(failures, ensure_ascii=False)
        )

    school_date, school_facilities = (None, [])
    if school_path is not None:
        school_date, school_facilities = parse_school_register(school_path)
    health_places = parse_nrpzs(health_path) if health_path is not None else []
    health_date = health_name.removeprefix("nrpzs_places_") if health_name else None
    address_day = address_name.removeprefix("ruian_addresses_")
    address_date = f"{address_day[:4]}-{address_day[4:6]}-{address_day[6:]}"

    codes = {p["address_code"] for f in school_facilities for p in f["places"] if p["address_code"]}
    codes |= {p["address_code"] for p in health_places if p["address_code"]}
    addresses, parts, invalid_addresses = load_addresses(address_path, codes, code)
    if not parts:
        raise ValueError(f"RÚIAN address file has no address points for municipality {code}")
    centroids = part_centroids(spatial_dir / "building_points.parquet", parts)
    locations, counts, accessibility, capacity = analyse(
        municipality, parts, centroids, school_facilities, health_places, addresses
    )
    coverage = []
    if school_path is not None:
        coverage.append(
            _coverage(locations, "msmt_school_register", "school", municipality.get("name"))
        )
    if health_path is not None:
        coverage.append(_coverage(locations, "nrpzs", "health", municipality.get("name")))
    # Register records that name the municipality but cannot be located make the counts of
    # that family a lower bound: never publish them as observed complete counts or zeros.
    incomplete_families = {
        row["service_family"]
        for row in coverage
        if row["unlocated_records_naming_municipality"] > 0
    }
    for row in counts:
        if SERVICE_TYPES[row["service_type"]]["family"] in incomplete_families:
            row["status"] = STATUS_LIMITED

    source_records = {
        name: record
        for name, record in (
            (school_name, school_record),
            (health_name, health_record),
            (address_name, address_record),
        )
        if record is not None
    }
    specs = {school_name: school_spec, address_name: address_spec_}
    if health_name:
        specs[health_name] = health_spec
    source_ids = {
        "school": school_name,
        "health": health_name or "nrpzs_unavailable",
        "address": address_name,
    }
    dates = {"school": school_date, "health": health_date, "address": address_date}
    unavailable = sorted(failures)
    families_available = {
        "school": school_path is not None,
        "health": health_path is not None,
    }
    for row in counts + accessibility:
        family = SERVICE_TYPES[row["service_type"]]["family"]
        if not families_available[family]:
            row.update(
                {
                    "status": STATUS_UNAVAILABLE,
                    "registered_places": None,
                    "unique_addresses": None,
                    "distance_m": None,
                    "limitations": "source_unavailable",
                }
            )
    evidence = build_evidence(
        municipality, counts, accessibility, capacity, centroids, source_ids, dates
    )
    evidence["findings"] = [
        f
        for f in evidence["findings"]
        if f["value"] is not None or f["dataset"] == "school_capacity.csv"
    ]

    issues = []
    for row in coverage:
        if row["records_unmatched"] or row["records_without_code"]:
            issues.append(
                {
                    "check": "address_match",
                    "source_id": row["source_id"],
                    "status": STATUS_LIMITED,
                    "detail": (
                        f"{row['records_unmatched']} unmatched, "
                        f"{row['records_without_code']} without code"
                    ),
                }
            )
    for name in unavailable:
        issues.append(
            {
                "check": "source_available",
                "source_id": name,
                "status": STATUS_UNAVAILABLE,
                "detail": failures[name]["reason_class"],
            }
        )
    if invalid_addresses:
        issues.append(
            {
                "check": "address_coordinates",
                "source_id": address_name,
                "status": STATUS_LIMITED,
                "detail": f"{invalid_addresses} address points without valid coordinates",
            }
        )
    in_scope_parts = {row["municipality_part_code"] for row in centroids}
    spatial_parts = {
        str(row.get("geography_code"))
        for row in dependencies.read_csv(spatial_dir / "registered_building_statistics.csv")
        if row.get("geography_level") == "municipality_part"
    }
    if spatial_parts - in_scope_parts:
        issues.append(
            {
                "check": "part_inventory",
                "source_id": address_name,
                "status": STATUS_LIMITED,
                "detail": (
                    "spatial parts without RÚIAN address points: "
                    f"{sorted(spatial_parts - in_scope_parts)}"
                ),
            }
        )
    state = "complete_with_limitations"
    validation = {
        "municipality": municipality,
        "status": state,
        "issues": issues,
        "limitations": list(LIMITATIONS),
        "source_coverage": coverage,
        "unavailable_sources": unavailable,
        "reference_dates": dates,
        "web_publication": "not_implemented",
        "publication_approval": "pending",
    }
    parameters = {
        "analytical_contract_version": CONTRACT_VERSION,
        "municipality": municipality,
        "service_types": SERVICE_TYPES,
        "centroid_method": "dwelling_weighted_registered_building_points",
        "distance": "straight_line_epsg5514",
        "search_scope": "national_register_located_points",
    }
    identity = {
        "kind": KIND,
        "contract_version": CONTRACT_VERSION,
        "municipality": municipality,
        "parameters": parameters,
        "sources": {name: record["sha256"] for name, record in sorted(source_records.items())},
        "unavailable_sources": {name: failures[name]["reason_class"] for name in unavailable},
        "dependencies": {
            "spatial": {
                "fingerprint": spatial["fingerprint"],
                "analytical_files": dict(sorted(spatial["analytical_files"].items())),
            }
        },
        "code": _code_hashes(),
        "framework_version": _framework_version(),
    }
    fingerprint = _analytical_fingerprint(identity)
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
                for name, record in sorted(source_records.items())
            },
            "rejected_or_unavailable": {name: failures[name] for name in unavailable},
            "dependency_fingerprints": {
                "spatial": {
                    "fingerprint": spatial["fingerprint"],
                    "contract_version": spatial["contract_version"],
                }
            },
        },
    )
    _write_json(result_dir / "validation.json", validation)
    _write_json(result_dir / "evidence.json", evidence)
    _write_csv(result_dir / "service_locations.csv", CSV_FIELDS["service_locations.csv"], locations)
    _write_csv(
        result_dir / "service_counts_by_part.csv", CSV_FIELDS["service_counts_by_part.csv"], counts
    )
    _write_csv(
        result_dir / "service_accessibility.csv",
        CSV_FIELDS["service_accessibility.csv"],
        accessibility,
    )
    _write_csv(result_dir / "school_capacity.csv", CSV_FIELDS["school_capacity.csv"], capacity)
    _write_csv(result_dir / "part_centroids.csv", CSV_FIELDS["part_centroids.csv"], centroids)
    _write_csv(result_dir / "source_coverage.csv", CSV_FIELDS["source_coverage.csv"], coverage)
    _write_json(result_dir / "service_points.geojson", _geojson(locations))
    (result_dir / "report.md").write_text(
        _report(municipality, counts, accessibility, capacity, dates), encoding="utf-8"
    )
    analytical_files = {name: _sha256(result_dir / name) for name in ANALYTICAL_OUTPUT_FILES}
    _write_json(
        result_dir / EXECUTION_METADATA_FILE,
        {
            "invocation": {
                "query": query,
                "district": district,
                "offline": bool(offline),
                "refresh": bool(refresh),
                "spatial_run": str(spatial_run) if spatial_run else None,
            },
            "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "source_acquisition": {"records": source_records, "failures": failures},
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


__all__ = ["run", "SERVICE_TYPES", "parse_school_register", "parse_nrpzs", "load_addresses"]
