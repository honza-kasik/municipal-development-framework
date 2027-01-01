"""Public-source discovery and resumable download for Czech municipal demography."""

import json
import logging
import os
import tempfile
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from difflib import get_close_matches
from importlib.resources import files
from pathlib import Path

from municipal_framework.ingest import download, restore
from municipal_framework.status_rules import Value

LOG = logging.getLogger(__name__)
NOT_CACHED = "Source has no verified cached object"


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, delete=False, mode="w", encoding="utf-8"
    ) as f:
        try:
            json.dump(value, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write("\n")
        except BaseException:
            Path(f.name).unlink()
            raise
    os.replace(f.name, path)


def catalogue(first, last):
    raw = json.loads(
        files("municipal_framework")
        .joinpath("schemas/cz-demography-sources.json")
        .read_text(encoding="utf-8")
    )
    sources = raw["sources"]
    annual = sources.pop("mos_{year}")
    sources.update(
        {
            f"mos_{year}": {
                **annual,
                "url": annual["url"].format(year=year),
                "reference_period": [year, year],
            }
            for year in range(first, last + 1)
        }
    )
    return sources


def acquire(sources, cache, *, offline=False, refresh=False):
    """Checkpoint each source independently, with content hashes checked on cache reuse."""

    def one(item):
        name, spec = item
        config = {"sources": {name: spec}}
        pin = cache / "pins" / f"{name}.json"
        try:
            if pin.is_file() and not refresh:
                try:
                    record, paths = restore(config, cache, pin)
                    return name, record[name], paths[name], None
                except (ValueError, KeyError) as error:
                    if offline:
                        return name, None, None, str(error)
            if offline:
                return name, None, None, NOT_CACHED
            LOG.info("Stahuji %s", name)
            manifest_path = download(config, cache)
            record, paths = restore(config, cache, manifest_path)
            write_json(pin, record)
            LOG.info("Ověřen a uložen %s", name)
            return name, record[name], paths[name], None
        except (RuntimeError, ValueError, OSError) as error:
            return name, None, None, str(error)

    LOG.info("Ověřuji místní cache pro %d zdrojů", len(sources))
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(one, sources.items()))
    return (
        {name: path for name, _, path, error in results if error is None},
        {name: record for name, record, _, error in results if error is None},
        {name: error for name, _, _, error in results if error is not None},
    )


def normalized(text):
    return "".join(
        char
        for char in unicodedata.normalize("NFKD", text.casefold())
        if not unicodedata.combining(char)
    ).strip()


def identify(territories, query, district, year):
    places = [
        {"code": code, "name": name, "district": area, "orp_name": orp}
        for (code, period), (name, area, orp) in territories.items()
        if period == year and (not district or normalized(district) == normalized(area))
    ]
    requested = normalized(query)
    matches = [p for p in places if requested in (normalized(p["name"]), p["code"])]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        names = {normalized(p["name"]) for p in places}
        prefix = {name for name in names if requested.startswith(name + " ")}
        if prefix:
            closest = {name for name in prefix if len(name) == max(map(len, prefix))}
        else:
            closest = get_close_matches(requested, sorted(names), n=4, cutoff=0.65)
        matches = [p for p in places if normalized(p["name"]) in closest]
    choices = ", ".join(f"{r['name']} ({r['district']}, {r['code']})" for r in matches[:12])
    raise ValueError(f"Municipality {query!r}: {choices or 'no match'}; specify district or code")


MOBILITY_API = "https://geodata.csu.gov.cz/as/gpdojizdkaapi/api/DojizdkovyProud"
MOBILITY_DOCUMENTATION = "https://csu.gov.cz/produkty/statisticky-geoportal-obohatily-nove-vystupy"
MOBILITY_LIMITATIONS = (
    "Annual registered internal migration between Czech municipalities from the CSU "
    "Mobilita API (DojizdkovyProud, matrix migrace, indicator POCET). Counts are "
    "registered moving events; one person can be counted more than once. Only pairs "
    "explicitly returned by the API are exported; an omitted pair is never filled as "
    "zero. The payload carries no separate year field, so the year is verified by the "
    "pinned TimeExtent request and the /TimeInfo coverage list."
)


def _mobility_spec(url, reference_period):
    return {
        "provider": "Czech Statistical Office",
        "url": url,
        "documentation": MOBILITY_DOCUMENTATION,
        "reference_period": reference_period,
        "revision_status": "Public API response; exact bytes pinned on retrieval",
        "limitations": MOBILITY_LIMITATIONS,
    }


def mobility_timeinfo_source(code):
    """Source specification for the CSU Mobilita available-year list."""

    url = (
        f"{MOBILITY_API}/TimeInfo?KodCisUzemi=43&KodUzemi={code}"
        "&NazevTabulkyMatice=migrace&UkazatelNazev=POCET"
    )
    return _mobility_spec(url, "provider coverage")


def mobility_year_source(code, year):
    """Source specification for one annual municipal migration flow payload."""

    url = (
        f"{MOBILITY_API}?KodCisUzemi=43&KodUzemi={code}"
        f"&NazevTabulkyMatice=migrace&UkazatelNazev=POCET&TimeExtent={year}"
    )
    return _mobility_spec(url, [year, year])


def parse_mobility_years(path):
    """Read and validate the annual coverage reported by Mobilita /TimeInfo."""

    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, list) or any(
        type(year) is not int or not 2000 <= year <= 2100 for year in value
    ):
        raise ValueError("Mobilita TimeInfo is not a list of valid years")
    return sorted(set(value))


def acquire_mobility(code, years, cache, *, offline=False, refresh=False, acquire_func=None):
    """Acquire TimeInfo and requested annual payloads with the shared source cache.

    The TimeInfo response determines which requested years exist. Missing or failed
    sources are reported in ``missing`` so the caller can keep other demography outputs
    usable and record affected years instead of treating them as observed zeros.
    """

    acquire_one = acquire if acquire_func is None else acquire_func
    timeinfo_name = f"mobility_timeinfo_{code}"
    paths, manifest, missing = acquire_one(
        {timeinfo_name: mobility_timeinfo_source(code)},
        cache,
        offline=offline,
        refresh=refresh,
    )
    available = []
    if timeinfo_name in paths:
        try:
            available = parse_mobility_years(paths[timeinfo_name])
        except (ValueError, OSError, json.JSONDecodeError) as error:
            reason = f"Invalid Mobilita TimeInfo: {error}"
            missing[timeinfo_name] = reason
            entry = dict(manifest.get(timeinfo_name) or {})
            entry["validation_status"] = Value.REJECTED
            entry["rejection_reason"] = reason
            manifest[timeinfo_name] = entry
    requested = sorted(set(years))
    covered = [year for year in requested if year in available]
    if covered:
        specs = {f"mobility_{code}_{year}": mobility_year_source(code, year) for year in covered}
        year_paths, year_manifest, year_missing = acquire_one(
            specs, cache, offline=offline, refresh=refresh
        )
        paths.update(year_paths)
        manifest.update(year_manifest)
        missing.update(year_missing)
    return paths, manifest, missing, available, timeinfo_name
