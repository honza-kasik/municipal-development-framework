"""Official Czech spatial source discovery, acquisition and validation.

The module discovers published ČÚZK archives (RÚIAN, cadastral districts, VFR and
ÚHDP) and verifies their download contract and metadata.  Source objects are kept in
the shared content-addressed cache used by the autonomous workflows.  No personal
owner data are requested or parsed.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import re
from copy import deepcopy
from datetime import UTC, date, datetime
from html import unescape
from importlib.resources import files
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from municipal_framework.ingest import checksum, download, restore
from municipal_framework.status_rules import Value

LOG = logging.getLogger(__name__)
USER_AGENT = "MunicipalDevelopmentFramework/0.2"
VFR_ROOT = "https://services.cuzk.gov.cz/vfr/"
UHDP_ROOT = "https://services.cuzk.cz/sestavy/UHDP/"
EXPECTED_LAND_CODES = ("2", "3", "4", "5", "6", "7", "10", "11", "13", "14")
CATEGORY_COLUMN = re.compile(r"^(.*)\((\d+)\)-(počet parcel|výměra)$")
VFR_OB_FILE = re.compile(r"^(\d{8})_OB_(\d{6})_UKSH\.xml\.zip$")
VFR_ST_FILE = re.compile(r"^(\d{8})_ST_UCIS\.xml\.zip$")


class DiscoveryError(RuntimeError):
    """The official archive index could not provide a requested snapshot."""


def catalogue():
    return json.loads(
        files("municipal_framework")
        .joinpath("schemas/cz-spatial-sources.json")
        .read_text(encoding="utf-8")
    )["sources"]


def _copy_spec(kind, **values):
    spec = deepcopy(catalogue()[kind])
    for key in ("url", "metadata_url"):
        if key in spec:
            spec[key] = spec[key].format_map(values)
    return spec


def source_spec(kind, **values):
    """Build a concrete source specification from the packaged catalogue."""
    if kind == "ruian_zip":
        return _copy_spec(kind, municipality_code=values["municipality_code"])
    if kind == "ruian_metadata":
        return _copy_spec(kind, municipality_code=values["municipality_code"])
    if kind == "cadastre_zip":
        return _copy_spec(kind, cadastral_code=values["cadastral_code"])
    if kind == "cadastre_metadata":
        return _copy_spec(kind, cadastral_code=values["cadastral_code"])
    if kind in {"territories", "land_type_codelist"}:
        return _copy_spec(kind)
    raise ValueError(f"Unsupported source kind: {kind}")


def _failure(reason_class, message):
    return {"reason_class": reason_class, "message": str(message)}


def _status_for_exception(error):
    if isinstance(error, (RuntimeError, OSError, URLError, TimeoutError)):
        return "download_failed"
    if isinstance(error, (ValueError, KeyError, BadZipFile, csv.Error)):
        return "source_invalid"
    return "source_validation_failed"


def acquire_one(name, spec, cache, *, offline=False, refresh=False):
    """Acquire one source via a verified pin, returning record, path and failure."""
    cache = Path(cache)
    config = {"sources": {name: spec}}
    pin = cache / "pins" / f"{name}.json"
    if pin.is_file() and not refresh:
        try:
            record, paths = restore(config, cache, pin)
            return record[name], paths[name], None
        except (ValueError, KeyError, OSError) as error:
            if offline:
                return None, None, _failure("cache_missing", error)
    if offline:
        return None, None, _failure("offline_unavailable", "Source has no verified cached object")
    try:
        LOG.info("Stahuji %s", name)
        manifest_path = download(config, cache)
        record, paths = restore(config, cache, manifest_path)
        pin.parent.mkdir(parents=True, exist_ok=True)
        from municipal_framework.cz.demography_sources import write_json

        write_json(pin, record)
        return record[name], paths[name], None
    except (RuntimeError, ValueError, OSError, URLError, TimeoutError, BadZipFile) as error:
        return None, None, _failure(_status_for_exception(error), error)


def acquire_sources(items, cache, *, offline=False, refresh=False):
    """Acquire independent sources; failures stay isolated by source name."""
    paths, records, failures = {}, {}, {}
    for name, spec in sorted(items.items()):
        record, path, failure = acquire_one(
            name, spec, cache, offline=offline, refresh=refresh
        )
        if failure is None:
            paths[name] = path
            records[name] = record
        else:
            failures[name] = failure
    return paths, records, failures


def _fetch_text(url, timeout=30):
    request = Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urlopen(request, timeout=timeout) as response:
            content_type = response.headers.get_content_type()
            if content_type not in {"text/html", "application/xml", "text/xml", "text/plain"}:
                raise ValueError(f"Unexpected directory response type {content_type}")
            return response.read().decode("utf-8", errors="replace")
    except HTTPError as error:
        raise DiscoveryError(f"{url}: HTTP {error.code}") from error
    except (URLError, TimeoutError, ValueError) as error:
        if isinstance(error, ValueError):
            raise
        raise DiscoveryError(f"{url}: {error.__class__.__name__}") from error


def _hrefs(text):
    return [unescape(item) for item in re.findall(r'href=["\']([^"\']+)["\']', text)]


def _month_dirs(text):
    values = []
    for href in _hrefs(text):
        parsed = urlparse(href)
        path = parsed.path.rstrip("/")
        match = re.search(r"/vfr/(\d{6})$", path)
        if match:
            values.append((match.group(1), urljoin(VFR_ROOT, f"{match.group(1)}/")))
    return sorted(dict(values).items())


def _directory(files_text):
    return sorted(
        {
            href.rstrip("/").rsplit("/", 1)[-1]
            for href in _hrefs(files_text)
            if urlparse(href).path.rstrip("/").rsplit("/", 1)[-1]
        }
    )


def _discovery_cache(cache, name):
    path = Path(cache) / "discovery" / name
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
    return {}


def _write_discovery_cache(cache, name, value):
    from municipal_framework.cz.demography_sources import write_json

    write_json(Path(cache) / "discovery" / name, value)


def _parse_iso_date(text):
    try:
        return date.fromisoformat(str(text))
    except ValueError as error:
        raise ValueError(f"Invalid snapshot date {text!r}") from error


def _vfr_pin_sources(cache, code, ceiling):
    """Recover selectable VFR snapshot pairs from cached pins when offline."""
    pins = Path(cache) / "pins"
    buildings, codelists = {}, {}
    if not pins.is_dir():
        return None
    for path in sorted(pins.glob("*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for name, entry in record.items():
            if name.startswith(f"vfr_buildings_{code}_"):
                match = re.search(r"_(\d{8})$", name)
                if match:
                    buildings[match.group(1)] = entry.get("url")
            elif name.startswith("vfr_codelists_"):
                match = re.search(r"_(\d{8})$", name)
                if match:
                    codelists[match.group(1)] = entry.get("url")
    candidates = [
        (stamp, url)
        for stamp, url in buildings.items()
        if url and _parse_iso_date(f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:]}") <= ceiling
    ]
    if not candidates:
        return None
    stamp, url = max(candidates)
    building_date = _parse_iso_date(f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:]}")
    codelist_candidates = [
        (cdate, curl)
        for cdate, curl in codelists.items()
        if curl and cdate <= stamp
    ]
    if not codelist_candidates:
        codelist_candidates = [
            (cdate, curl)
            for cdate, curl in codelists.items()
            if curl and _parse_iso_date(f"{cdate[:4]}-{cdate[4:6]}-{cdate[6:]}") <= building_date
        ]
    if not codelist_candidates:
        return None
    cstamp, curl = max(codelist_candidates)
    return {
        "building_date": stamp,
        "building_url": url,
        "codelist_date": cstamp,
        "codelist_url": curl,
    }


def _select_vfr_from_index(entries, code, ceiling):
    building_candidates = []
    codelist_candidates = []
    for directory, payload in entries.items():
        files = payload.get("files", [])
        for filename in files:
            match = VFR_OB_FILE.match(filename)
            if match and match.group(2) == code:
                stamp = match.group(1)
                value = _parse_iso_date(f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:]}")
                if value <= ceiling:
                    building_candidates.append((stamp, urljoin(directory, filename)))
            match = VFR_ST_FILE.match(filename)
            if match:
                stamp = match.group(1)
                value = _parse_iso_date(f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:]}")
                if value <= ceiling:
                    codelist_candidates.append((stamp, urljoin(directory, filename)))
    if not building_candidates:
        return None
    bstamp, burl = max(building_candidates)
    admissible = [item for item in codelist_candidates if item[0] <= bstamp]
    if not admissible:
        return None
    cstamp, curl = max(admissible)
    return {
        "building_date": bstamp,
        "building_url": burl,
        "codelist_date": cstamp,
        "codelist_url": curl,
    }


def discover_vfr(code, *, cache, snapshot=None, offline=False, refresh=False):
    """Select a monthly VFR building/codelist archive pair.

    Archived monthly directories are inspected directly.  Offline mode reuses the
    cached directory index or verified cached pins and never pretends that a current
    archive is historical.
    """
    ceiling = snapshot or date.today()
    cache = Path(cache)
    index_name = f"vfr_{code}.json"
    cached = _discovery_cache(cache, index_name)
    entries = cached.get("directories", {})
    if offline:
        selected = _select_vfr_from_index(entries, code, ceiling)
        if selected is not None:
            return selected
        fallback = _vfr_pin_sources(cache, code, ceiling)
        if fallback is None:
            raise DiscoveryError("No verified cached VFR snapshot is available offline")
        return fallback
    try:
        root_text = _fetch_text(VFR_ROOT)
    except (DiscoveryError, ValueError) as error:
        if not refresh and entries:
            selected = _select_vfr_from_index(entries, code, ceiling)
            if selected is not None:
                return selected
        raise DiscoveryError(f"Cannot inspect VFR archive root: {error}") from error
    directories = [
        (month, url)
        for month, url in _month_dirs(root_text)
        if month <= ceiling.strftime("%Y%m")
    ]
    if not directories:
        raise DiscoveryError("VFR archive root lists no selectable monthly directory")
    selected = None
    for month, directory in sorted(directories, reverse=True):
        payload = entries.get(directory)
        if payload is None or refresh:
            try:
                files = _directory(_fetch_text(directory))
            except (DiscoveryError, ValueError) as error:
                LOG.warning("VFR directory %s unavailable: %s", directory, error)
                continue
            payload = {
                "files": files,
                "retrieved_at": datetime.now(UTC).isoformat(),
            }
            entries[directory] = payload
        candidate = _select_vfr_from_index({directory: payload}, code, ceiling)
        if candidate is not None:
            # Locate a compatible code list, preferring the same monthly directory.
            if candidate["codelist_url"].startswith(directory):
                selected = candidate
                break
            older = _select_vfr_from_index(entries, code, ceiling)
            if older is not None:
                selected = older
                break
            selected = candidate
            break
    if selected is None:
        raise DiscoveryError(f"No VFR archive at or before {ceiling.isoformat()} for {code}")
    cached = {
        "code": code,
        "directories": entries,
        "retrieved_at": datetime.now(UTC).isoformat(),
    }
    _write_discovery_cache(cache, index_name, cached)
    return selected


def vfr_sources(code, selected):
    building_date = selected["building_date"]
    codelist_date = selected["codelist_date"]
    b_spec = _copy_spec(
        "vfr_buildings",
        yyyymm=building_date[:6],
        yyyymmdd=building_date,
        municipality_code=code,
    )
    b_spec["url"] = selected["building_url"]
    b_spec["reference_period"] = [
        f"{building_date[:4]}-{building_date[4:6]}-{building_date[6:]}",
        f"{building_date[:4]}-{building_date[4:6]}-{building_date[6:]}",
    ]
    c_spec = _copy_spec("vfr_codelists", yyyymm=codelist_date[:6], yyyymmdd=codelist_date)
    c_spec["url"] = selected["codelist_url"]
    c_spec["reference_period"] = [
        f"{codelist_date[:4]}-{codelist_date[4:6]}-{codelist_date[6:]}",
        f"{codelist_date[:4]}-{codelist_date[4:6]}-{codelist_date[6:]}",
    ]
    return {
        f"vfr_buildings_{code}_{building_date}": b_spec,
        f"vfr_codelists_{codelist_date}": c_spec,
    }


def _quarter_candidates(ceiling, earliest=date(2015, 1, 1)):
    candidates = []
    year = ceiling.year
    while year >= earliest.year:
        for month, day in ((10, 1), (7, 1), (4, 1), (1, 1)):
            value = date(year, month, day)
            if earliest <= value <= ceiling:
                candidates.append(value)
        year -= 1
    return sorted(candidates, reverse=True)


def _probe_zip(url, timeout=20):
    request = Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.status == 200 and response.headers.get_content_type() in {
                "application/zip",
                "application/octet-stream",
            }
    except HTTPError as error:
        if error.code not in {405, 501}:
            return False
    except (URLError, TimeoutError, OSError):
        return False
    request = Request(
        url,
        headers={"User-Agent": USER_AGENT, "Range": "bytes=0-3"},
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.read(4) == b"PK\x03\x04"
    except (HTTPError, URLError, TimeoutError, OSError):
        return False


def discover_uhdp(*, cache, snapshot=None, offline=False, refresh=False):
    ceiling = snapshot or date.today()
    cache = Path(cache)
    index_name = "uhdp.json"
    cached = _discovery_cache(cache, index_name)
    known = cached.get("archive_dates", {})
    if offline:
        candidates = [
            (stamp, url)
            for stamp, url in known.items()
            if _parse_iso_date(f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:]}") <= ceiling
        ]
        if not candidates:
            for path in sorted((cache / "pins").glob("uhdp_*.json")):
                stamp = path.stem.removeprefix("uhdp_")
                if not re.fullmatch(r"\d{8}", stamp):
                    continue
                try:
                    record = json.loads(path.read_text(encoding="utf-8"))
                    entry = record.get(f"uhdp_{stamp}", {})
                except (OSError, ValueError, KeyError):
                    continue
                value = _parse_iso_date(f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:]}")
                if value <= ceiling and entry.get("url"):
                    candidates.append((stamp, entry["url"]))
        if not candidates:
            raise DiscoveryError("No verified cached ÚHDP archive is available offline")
        stamp, url = max(candidates)
        return {"date": stamp, "url": url}
    for candidate in _quarter_candidates(ceiling):
        stamp = candidate.strftime("%Y%m%d")
        url = f"{UHDP_ROOT}UHDP-{stamp}.zip"
        if not refresh and stamp in known:
            return {"date": stamp, "url": known[stamp]}
        if _probe_zip(url):
            known[stamp] = url
            _write_discovery_cache(
                cache,
                index_name,
                {
                    "archive_dates": known,
                    "retrieved_at": datetime.now(UTC).isoformat(),
                },
            )
            return {"date": stamp, "url": url}
    raise DiscoveryError(f"No official ÚHDP archive at or before {ceiling.isoformat()} found")


def uhdp_sources(selected):
    stamp = selected["date"]
    spec = _copy_spec("uhdp", yyyymmdd=stamp)
    spec["url"] = selected["url"]
    iso = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:]}"
    spec["reference_period"] = [iso, iso]
    return {f"uhdp_{stamp}": spec}


def atom_metadata(path):
    root = ElementTree.parse(path).getroot()
    entries = root.findall("{*}entry")
    if not entries:
        raise ValueError("Atom feed has no entries")
    entry = entries[0]
    link = None
    for item in entry.findall("{*}link"):
        if item.get("rel") in {None, "alternate"} and item.get("href"):
            link = item
            break
    if link is None:
        raise ValueError("Atom feed entry has no alternate link")
    updated_text = entry.findtext("{*}updated") or root.findtext("{*}updated")
    if not updated_text:
        raise ValueError("Atom feed has no updated timestamp")
    updated = datetime.fromisoformat(updated_text)
    category = entry.find("{*}category")
    metadata = {
        "feed_id": root.findtext("{*}id"),
        "title": entry.findtext("{*}title") or root.findtext("{*}title"),
        "updated": updated.isoformat(),
        "updated_date": updated.date().isoformat(),
        "rights": root.findtext("{*}rights"),
        "entry_href": link.get("href"),
        "entry_length": int(link.get("length")) if link.get("length") else None,
        "entry_type": link.get("type"),
        "crs_term": category.get("term") if category is not None else None,
    }
    return metadata


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def vfr_header(path):
    """Read and validate the structural VFR header without loading all buildings."""
    with ZipFile(path) as archive:
        names = [name for name in archive.namelist() if name.lower().endswith(".xml")]
        if len(names) != 1:
            raise ValueError(f"Unexpected VFR archive members: {names}")
        member_name = names[0]
        header = {}
        with archive.open(member_name) as stream:
            for _, element in ElementTree.iterparse(stream, events=("end",)):
                if _local(element.tag) == "Hlavicka":
                    for child in element:
                        name = _local(child.tag)
                        if name == "PlatnostDatK":
                            for item in child.iter():
                                if _local(item.tag) == "ISUI":
                                    header["ISUI"] = (item.text or "").strip()
                        elif len(child) == 0:
                            header[name] = (child.text or "").strip()
                    break
    required = {"VerzeVFR", "TypZaznamu", "TypDavky", "TypSouboru", "Datum"}
    if not required <= header.keys():
        raise ValueError(f"VFR header missing fields: {sorted(required - header.keys())}")
    if header["TypSouboru"] not in {"OB_UKSH", "ST_UCIS"}:
        raise ValueError(f"Unexpected VFR file type {header['TypSouboru']!r}")
    try:
        header["distribution_timestamp_parsed"] = datetime.fromisoformat(
            header["Datum"]
        ).isoformat()
    except ValueError as error:
        raise ValueError("Invalid VFR header Datum timestamp") from error
    if header.get("ISUI"):
        try:
            header["validity_timestamp_parsed"] = datetime.fromisoformat(
                header["ISUI"]
            ).isoformat()
        except ValueError as error:
            raise ValueError("Invalid VFR header ISUI validity timestamp") from error
    header["member_name"] = member_name
    return header


SUPPORTED_VFR_VERSIONS = {"3.1"}
SUPPORTED_VFR_RECORD_TYPES = {"Platne"}
SUPPORTED_VFR_BATCH_TYPES = {"Plna"}


def validate_vfr_header_contract(
    header,
    *,
    expected_type,
    expected_date,
    code=None,
):
    """Enforce supported VFR contract and distinguish validity from distribution date."""
    if str(header.get("VerzeVFR")) not in SUPPORTED_VFR_VERSIONS:
        raise ValueError(f"Unsupported VFR version {header.get('VerzeVFR')!r}")
    if str(header.get("TypZaznamu")) not in SUPPORTED_VFR_RECORD_TYPES:
        raise ValueError(f"Unsupported VFR record type {header.get('TypZaznamu')!r}")
    if str(header.get("TypDavky")) not in SUPPORTED_VFR_BATCH_TYPES:
        raise ValueError(f"Unsupported VFR batch type {header.get('TypDavky')!r}")
    if header.get("TypSouboru") != expected_type:
        raise ValueError(
            f"VFR file type {header.get('TypSouboru')!r} does not match {expected_type!r}"
        )
    if "distribution_timestamp_parsed" not in header:
        raise ValueError("VFR distribution timestamp unavailable")
    if "validity_timestamp_parsed" not in header:
        raise ValueError("VFR validity timestamp (PlatnostDatK/ISUI) unavailable")
    try:
        distribution = datetime.fromisoformat(header["distribution_timestamp_parsed"])
        validity = datetime.fromisoformat(header["validity_timestamp_parsed"])
    except ValueError as error:
        raise ValueError("Invalid VFR timestamp") from error
    archive_date = expected_date
    validity_date = validity.date().isoformat()
    if validity_date != archive_date:
        raise ValueError(
            f"VFR validity date {validity_date} differs from archive date {archive_date}"
        )
    if distribution < validity:
        raise ValueError("VFR distribution timestamp precedes dataset validity timestamp")
    member = str(header.get("member_name") or "")
    if expected_type == "OB_UKSH":
        if code is None or not re.fullmatch(
            rf"{archive_date.replace('-', '')}_OB_{re.escape(str(code))}_UKSH\.xml", member
        ):
            raise ValueError(f"VFR building archive member {member!r} does not match selection")
    elif expected_type == "ST_UCIS":
        if not re.fullmatch(
            rf"{archive_date.replace('-', '')}_ST_UCIS\.xml", member
        ):
            raise ValueError(f"VFR codelist archive member {member!r} does not match selection")
    return {
        "version": (
            f"{header.get('VerzeVFR')} {header.get('TypZaznamu')}/"
            f"{header.get('TypDavky')}/{header.get('TypSouboru')}"
        ),
        "validity_date": validity_date,
        "validity_timestamp": header["validity_timestamp_parsed"],
        "distribution_timestamp": header["distribution_timestamp_parsed"],
        "archive_date": archive_date,
        "member_name": member,
    }

def validate_vfr_codes(codes):
    use = codes.get("ZpusobVyuzitiKod", {})
    missing = {"3", "6", "7"} - use.keys()
    if missing:
        raise ValueError(f"VFR use codelist missing residential codes {sorted(missing)}")
    for field, values in codes.items():
        if not values or any(str(key).strip() == "" for key in values):
            raise ValueError(f"Invalid VFR codelist {field}")
    return codes


def _codebook_date(text):
    value = str(text or "").strip()
    if not value:
        return None
    match = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", value)
    if not match:
        raise ValueError(f"Invalid codebook date {value!r}")
    day, month, year = map(int, match.groups())
    return date(year, month, day).isoformat()


def land_type_codelist(path):
    """Parse the official SC_D_POZEMKU codebook CSV archive."""
    with ZipFile(path) as archive:
        names = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        if len(names) != 1:
            raise ValueError(f"Unexpected land-type codebook members: {names}")
        payload = archive.read(names[0])
    text = None
    for encoding in ("cp1250", "utf-8-sig"):
        try:
            text = payload.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "KOD" in (text.splitlines()[0] if text else ""):
            break
    if text is None:
        raise ValueError("Cannot decode land-type codebook CSV")
    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=";")
    fields = reader.fieldnames or []
    required = {"KOD", "NAZEV", "ZEMEDELSKA_KULTURA", "PLATNOST_OD", "PLATNOST_DO"}
    if not required <= set(fields):
        raise ValueError("Land-type codebook lacks required columns")
    items = {}
    expired = 0
    versions = {}
    for row in reader:
        code = str(row.get("KOD") or "").strip()
        name = str(row.get("NAZEV") or "").strip()
        if not re.fullmatch(r"\d+", code) or not name:
            raise ValueError(f"Invalid land-type codebook row: {row}")
        valid_from = _codebook_date(row.get("PLATNOST_OD"))
        valid_to = _codebook_date(row.get("PLATNOST_DO"))
        versions.setdefault(code, []).append(
            {"valid_from": valid_from, "valid_to": valid_to, "name": name}
        )
        if valid_to is not None:
            expired += 1
            continue
        if code in items:
            raise ValueError(f"Duplicate active land-type code {code}")
        items[code] = {
            "name": name,
            "status": "VALID",
            "valid_from": valid_from,
            "valid_to": valid_to,
            "agricultural_culture": str(row.get("ZEMEDELSKA_KULTURA") or "").strip(),
            "uri": None,
        }
    if not items:
        raise ValueError("Land-type codebook contains no active rows")
    if not set(EXPECTED_LAND_CODES) <= items.keys():
        missing = sorted(set(EXPECTED_LAND_CODES) - items.keys())
        raise ValueError(f"Land-type codebook missing expected active codes {missing}")
    return {
        "id": "SC_D_POZEMKU",
        "label": "Druh pozemku",
        "status": "VALID",
        "items": {code: items[code] for code in sorted(items, key=int)},
        "extra_codes": sorted(set(items) - set(EXPECTED_LAND_CODES), key=int),
        "expired_row_count": expired,
        "code_versions": {
            code: sorted(values, key=lambda item: str(item.get("valid_from")))
            for code, values in sorted(versions.items(), key=lambda item: int(item[0]))
        },
    }

def _decode_uhdp(payload):
    for encoding in ("utf-8-sig", "cp1250"):
        try:
            text = payload.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "KU_KOD" in text.splitlines()[0]:
            return text
    raise ValueError("Cannot decode ÚHDP CSV header")


def _nonnegative_number(raw, *, integer=False):
    if raw is None:
        raise ValueError("missing number")
    text = str(raw).strip().replace(" ", "").replace(" ", "")
    if not text:
        raise ValueError("blank number")
    value = float(text)
    if not value == value or value in {float("inf"), float("-inf")} or value < 0:
        raise ValueError(f"invalid number {raw!r}")
    if integer and not value.is_integer():
        raise ValueError(f"expected integer {raw!r}")
    return int(value) if integer else value


def uhdp_archive(path, cadastral_codes):
    """Parse and validate official aggregate land-category statistics."""
    with ZipFile(path) as archive:
        names = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        if len(names) != 1:
            raise ValueError(f"Unexpected ÚHDP archive members: {names}")
        payload = archive.read(names[0])
    text = _decode_uhdp(payload)
    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=";")
    fields = reader.fieldnames or []
    required = {"KU_KOD", "KU_NAZEV", "CELKOVY_POCET_PARCEL", "CELKOVA_VYMERA"}
    if not required <= set(fields):
        raise ValueError("ÚHDP header lacks required total fields")
    categories = {}
    for field in fields:
        match = CATEGORY_COLUMN.match(field)
        if match:
            name, code, measure = match.groups()
            categories.setdefault(code, {"name": name})[measure] = field
    if not set(EXPECTED_LAND_CODES) <= categories.keys():
        raise ValueError("ÚHDP header lacks expected land categories")
    for code, columns in categories.items():
        if "počet parcel" not in columns or "výměra" not in columns:
            raise ValueError(f"ÚHDP category {code} lacks count or area column")
    selected = {str(code) for code in cadastral_codes}
    rows, issues = {}, []
    for row in reader:
        code = str(row.get("KU_KOD") or "").strip()
        if code not in selected:
            continue
        if not re.fullmatch(r"\d{6}", code):
            issues.append({"check": "uhdp_invalid_cadastral_code", "status": Value.REJECTED})
            continue
        if code in rows:
            issues.append(
                {
                    "check": "uhdp_duplicate_cadastral_code",
                    "cadastral_code": code,
                    "status": Value.REJECTED,
                }
            )
            rows.pop(code, None)
            continue
        try:
            total_count = _nonnegative_number(row["CELKOVY_POCET_PARCEL"], integer=True)
            total_area = _nonnegative_number(row["CELKOVA_VYMERA"])
            values = {}
            for category, columns in categories.items():
                count = _nonnegative_number(row[columns["počet parcel"]], integer=True)
                area = _nonnegative_number(row[columns["výměra"]])
                values[category] = {"count": count, "area_m2": area}
        except (ValueError, KeyError) as error:
            issues.append(
                {
                    "check": "uhdp_invalid_value",
                    "cadastral_code": code,
                    "reason": error.__class__.__name__,
                    "status": Value.REJECTED,
                }
            )
            continue
        count_sum = sum(item["count"] for item in values.values())
        area_sum = sum(item["area_m2"] for item in values.values())
        if count_sum != total_count or abs(area_sum - total_area) > 0.01:
            issues.append(
                {
                    "check": "uhdp_total_reconciliation_failed",
                    "cadastral_code": code,
                    "status": Value.REJECTED,
                    "count_total": total_count,
                    "count_sum": count_sum,
                    "area_total_m2": total_area,
                    "area_sum_m2": area_sum,
                }
            )
            continue
        rows[code] = {
            "cadastral_name": (row.get("KU_NAZEV") or "").strip(),
            "total_parcel_count": total_count,
            "total_area_m2": total_area,
            "categories": values,
        }
    return {
        "rows": rows,
        "issues": issues,
        "categories": {
            code: columns["name"]
            for code, columns in sorted(categories.items(), key=lambda item: int(item[0]))
        },
    }


def file_sha256(path):
    return checksum(path)
