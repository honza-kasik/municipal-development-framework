"""Population development compared with similar-sized municipalities nearby (issue #41).

The workflow selects comparison municipalities that are similar in size and close to the
focus municipality, and compares annual demographic rates and a population index.

* **Size.** The same adaptive 50–150 % population band as the finance and housing peer
  selectors, applied to the population on 31 December of the first observation year.
* **Distance.** Straight-line distance between the official RÚIAN municipality definition
  points in EPSG:5514 (S-JTSK / Krovak East North), read from the nationwide RÚIAN
  exchange file ``ST_UZSZ`` with the standard library only.  The radius starts at a
  configurable value and grows in fixed steps until enough peers are found or the
  maximum radius is reached.
* **Fixed membership.** Peers stay the same for the whole window.  A municipality is
  excluded when it is missing from the ČSÚ territory register in any year of the window
  or when its registered area changes by at least ``area_break_pct`` per cent in one
  year (a territorial change).  Smaller area changes are cadastral revisions; they are
  recorded but do not exclude a peer.
* **Comparison.** Births, deaths, natural change, immigration, emigration and net
  migration per 1 000 residents use the published mid-year population (ČSÚ MOS) as the
  denominator for every municipality.  The population index is 100 in the first year.
  Absolute counts are never compared.  The median and quartiles are published only when
  at least ``distribution_threshold`` peers have a value in that year; otherwise only the
  named peer values are given.  Missing values stay unavailable, never zero.

The comparison is descriptive context, not a causal explanation.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import platform
import shutil
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path
from statistics import quantiles
from xml.etree import ElementTree

from municipal_framework import dependencies, finance_peers
from municipal_framework.cz import normalize
from municipal_framework.cz.demography_sources import acquire, catalogue, identify
from municipal_framework.demography import INDICATORS, MOS_UNITS
from municipal_framework.services import _acquire_dated, _month_end_candidates

KIND = "population-peers"
CONTRACT_VERSION = "1.0.0"
EXECUTION_METADATA_FILE = "execution.json"
DEFAULT_OUT = Path("runs/population-peers")
DEFAULT_CACHE = Path(".municipal-cache/cz-demography")
STATUS_VALIDATED = "validated"
STATUS_LIMITED = "validated_with_limitations"
STATUS_UNAVAILABLE = "unavailable"

DEFAULT_OPTIONS = {
    "radius_km": 30.0,
    "radius_step_km": 10.0,
    "max_radius_km": 100.0,
    "min_peers": 10,
    "distribution_threshold": 8,
    "area_break_pct": 1.0,
}
RUIAN_STATE_URL = "https://vdp.cuzk.gov.cz/vymenny_format/soucasna/{day}_ST_UZSZ.xml.zip"
RUIAN_PREFIX = "ruian_state_basic_"
# Plausible EPSG:5514 extent of Czechia (metres); points outside are rejected.
X_RANGE = (-910_000.0, -420_000.0)
Y_RANGE = (-1_250_000.0, -930_000.0)

MOS_FIELDS = (
    "population",
    "population_midyear",
    "births",
    "deaths",
    "immigration",
    "emigration",
    "area",
)
RATE_METRICS = {
    "births_per_1000": ("Narození na 1 000 obyvatel", ("births",)),
    "deaths_per_1000": ("Zemřelí na 1 000 obyvatel", ("deaths",)),
    "natural_change_per_1000": ("Přirozená měna na 1 000 obyvatel", ("births", "deaths")),
    "immigration_per_1000": ("Přistěhovalí na 1 000 obyvatel", ("immigration",)),
    "emigration_per_1000": ("Vystěhovalí na 1 000 obyvatel", ("emigration",)),
    "net_migration_per_1000": ("Saldo stěhování na 1 000 obyvatel", ("immigration", "emigration")),
}
METRICS = {
    "population_index": "Index počtu obyvatel (první rok = 100)",
    **{key: label for key, (label, _fields) in RATE_METRICS.items()},
}
METRIC_UNITS = {
    "population_index": "index",
    **{key: "per_1000_midyear" for key in RATE_METRICS},
}

ANALYTICAL_OUTPUT_FILES = (
    "parameters.json",
    "run_identity.json",
    "sources.json",
    "validation.json",
    "evidence.json",
    "peer_membership.csv",
    "peer_series.csv",
    "peer_comparison.csv",
    "report.md",
)
CSV_FIELDS = {
    "peer_membership.csv": (
        "municipality_code",
        "municipality_name",
        "district",
        "distance_km",
        "baseline_population",
        "membership",
        "reason",
        "territorial_change_year",
        "max_area_revision_pct",
        "administrative_change_years",
    ),
    "peer_series.csv": (
        "municipality_code",
        "municipality_name",
        "role",
        "year",
        "metric",
        "value",
        "status",
    ),
    "peer_comparison.csv": (
        "metric",
        "metric_label",
        "year",
        "focus_value",
        "peer_count",
        "peer_members",
        "peer_p25",
        "peer_median",
        "peer_p75",
        "statistics",
        "status",
    ),
}
LIMITATIONS = (
    "descriptive_comparison_not_causal_explanation",
    "straight_line_distance_between_definition_points_not_travel_distance",
    "fixed_membership_selected_by_first_year_population",
    "census_rebasing_2001_2011_2021_affects_population_index_of_all_municipalities",
    "rates_use_published_midyear_population_denominators",
    "cadastral_area_revisions_below_threshold_not_treated_as_territorial_change",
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
            writer.writerow(
                {field: "" if row.get(field) is None else row[field] for field in fields}
            )


def _code_hashes():
    root = Path(__file__).resolve().parent
    names = (
        "population_peers.py",
        "finance_peers.py",
        "dependencies.py",
        "cz/normalize.py",
        "cz/demography_sources.py",
    )
    return {name: _sha256(root / name) for name in names if (root / name).is_file()}


def _framework_version():
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("municipal-development-framework")
    except PackageNotFoundError:  # pragma: no cover
        return None


def _round(value, digits=6):
    return None if value is None else round(float(value), digits)


def ruian_state_spec(day):
    return {
        "provider": "Český úřad zeměměřický a katastrální",
        "url": RUIAN_STATE_URL.format(day=day),
        "format": "ZIP of RÚIAN exchange format XML (VFR), state-level basic data",
        "reference_period": f"RÚIAN state-level basic data valid on {day}",
        "revision_status": "Official public register snapshot; exact bytes pinned on retrieval",
        "limitations": (
            "Municipality definition points only; a definition point is not a centre of "
            "population or the town hall."
        ),
        "license": "CC BY 4.0, Český úřad zeměměřický a katastrální",
    }


# --------------------------------------------------------------------------- parsing

_VF = "{urn:cz:isvs:ruian:schemas:VymennyFormatTypy:v1}"
_OBI = "{urn:cz:isvs:ruian:schemas:ObecIntTypy:v1}"
_GML = "{http://www.opengis.net/gml/3.2}"
_COM = "{urn:cz:isvs:ruian:schemas:CommonTypy:v1}"


def load_definition_points(path):
    """Municipality definition points (EPSG:5514) and the file validity date."""
    points, header = {}, {}
    with zipfile.ZipFile(path) as archive:
        members = [name for name in archive.namelist() if name.lower().endswith(".xml")]
        if len(members) != 1:
            raise ValueError("RÚIAN state archive must contain exactly one XML file")
        with archive.open(members[0]) as stream:
            for _event, element in ElementTree.iterparse(stream):
                tag = element.tag
                if tag in (
                    _VF + "Datum",
                    _VF + "VerzeVFR",
                    _VF + "TypSouboru",
                    _VF + "TypZaznamu",
                    _VF + "TypDavky",
                ):
                    header[tag[len(_VF) :]] = (element.text or "").strip()
                elif tag == _VF + "PlatnostDatK":
                    header["PlatnostDatK"] = (element.findtext(_COM + "ISUI") or "").strip()
                elif tag == _VF + "Obec":
                    code = (element.findtext(_OBI + "Kod") or "").strip()
                    positions = element.findall(f"{_OBI}Geometrie/{_OBI}DefinicniBod//{_GML}pos")
                    if not normalize.valid_code(code):
                        raise ValueError(f"Invalid RÚIAN municipality code {code!r}")
                    if code in points:
                        raise ValueError(f"Duplicate RÚIAN municipality {code}")
                    if len(positions) == 1:
                        try:
                            x, y = (float(part) for part in positions[0].text.split())
                        except (AttributeError, ValueError):
                            x = y = math.nan
                        valid = (
                            math.isfinite(x)
                            and math.isfinite(y)
                            and X_RANGE[0] <= x <= X_RANGE[1]
                            and Y_RANGE[0] <= y <= Y_RANGE[1]
                        )
                        points[code] = (x, y) if valid else None
                    else:
                        points[code] = None
                    element.clear()
                elif tag.startswith(_VF) and tag not in (
                    _VF + "Obce",
                    _VF + "Data",
                    _VF + "VymennyFormat",
                    _VF + "Hlavicka",
                ):
                    element.clear()
    expected = {"TypSouboru": "ST_UZSZ", "TypZaznamu": "Platne", "TypDavky": "Plna"}
    for field, value in expected.items():
        if header.get(field) != value:
            raise ValueError(f"RÚIAN state archive {field} is {header.get(field)!r}, not {value}")
    if header.get("VerzeVFR", "").split(".")[0] != "3":
        raise ValueError(f"Unsupported RÚIAN exchange format version {header.get('VerzeVFR')!r}")
    if not points:
        raise ValueError("RÚIAN state archive contains no municipalities")
    return points, header


def load_mos(paths, territories, first, last):
    """Nationwide annual MOS values for the peer comparison fields."""
    config = {
        "mos": {
            name: {
                "code": INDICATORS[name],
                "unit": MOS_UNITS.get(name, "people"),
                "years": [first, last],
                "signed": False,
            }
            for name in MOS_FIELDS
        },
        "units": {"people": ["osoba"], "hectares": ["ha"]},
    }
    issues = []
    mapping = normalize.indicator_mapping(paths["mos_indicators"], config, first, last, issues)
    values = {}
    unavailable_years = []
    for year in range(first, last + 1):
        name = f"mos_{year}"
        if name not in paths:
            unavailable_years.append(year)
            continue
        for code, period, indicator, value, *_rest in normalize.mos_observations(
            paths[name], year, territories, mapping
        ):
            key = code, period
            if indicator in values.setdefault(key, {}):
                raise ValueError(f"Duplicate MOS value {code} {period} {indicator}")
            values[key][indicator] = value
    return values, issues, unavailable_years


# --------------------------------------------------------------------------- selection


def _number(value):
    return None if value is None else float(value)


def territory_history(code, territories, values, first, last, area_break_pct):
    """Territorial change over the window.

    Returns ``(reason, change_year, max_revision_pct, administrative_years)``.  The reason
    is ``None`` unless the municipality is missing from the territory register in a year,
    its registered area is unavailable in a year (the territory cannot be verified) or
    the area changes by at least ``area_break_pct`` per cent against the previous year.
    ``max_revision_pct`` is the largest smaller annual change (cadastral revision).
    """
    for year in range(first, last + 1):
        if (code, year) not in territories:
            return "missing_from_territory_register_in_window", year, None, []
    for year in range(first, last + 1):
        if _number(values.get((code, year), {}).get("area")) is None:
            return "area_unavailable_in_window", year, None, []
    largest, administrative = 0.0, []
    for year in range(first + 1, last + 1):
        before = _number(values[code, year - 1]["area"])
        after = _number(values[code, year]["area"])
        if before != after:
            change = math.inf if before <= 0 else abs(after - before) / before * 100
            if change >= area_break_pct:
                return "territorial_change_in_window", year, None, []
            largest = max(largest, change)
        if territories[code, year][1:] != territories[code, year - 1][1:]:
            administrative.append(year)
    return None, None, round(largest, 4), administrative


def select_peers(focus, territories, values, points, first, last, options):
    """Fixed peer membership by population band and adaptive straight-line radius."""
    baseline = _number(values.get((focus, first), {}).get("population"))
    base = {
        "baseline_year": first,
        "baseline_reference_date": f"{first}-12-31",
        "focus_baseline_population": None if baseline is None else int(baseline),
        "requested_radius_km": options["radius_km"],
        "radius_step_km": options["radius_step_km"],
        "max_radius_km": options["max_radius_km"],
        "min_peers": options["min_peers"],
        "area_break_pct": options["area_break_pct"],
        "distance_method": "euclidean_epsg_5514_definition_points",
    }
    if baseline is None:
        return {**base, "status": "unavailable_missing_focus_population"}, []
    if points.get(focus) is None:
        return {**base, "status": "unavailable_missing_focus_definition_point"}, []
    band = finance_peers.adaptive_population_band(int(baseline))
    if band is None:
        return {**base, "status": "unavailable_population_band"}, []
    (low, high), rule = band
    focus_point = points[focus]
    last_names = {code: record for (code, year), record in territories.items() if year == last}
    first_names = {code: record for (code, year), record in territories.items() if year == first}
    candidates = []
    for (code, year), _record in sorted(territories.items()):
        if year != first or code == focus:
            continue
        population = _number(values.get((code, first), {}).get("population"))
        if population is None or not low <= population <= high:
            continue
        record = last_names.get(code) or first_names[code]
        row = {
            "municipality_code": code,
            "municipality_name": record[0],
            "district": record[1],
            "baseline_population": int(population),
            "distance_km": None,
            "membership": "excluded",
            "reason": None,
            "territorial_change_year": None,
            "max_area_revision_pct": None,
            "administrative_change_years": "",
        }
        point = points.get(code)
        if point is None:
            row["reason"] = "no_valid_definition_point"
            candidates.append(row)
            continue
        distance = math.dist(point, focus_point) / 1000
        if distance > options["max_radius_km"]:
            continue
        row["distance_km"] = round(distance, 3)
        reason, change_year, revision, administrative = territory_history(
            code, territories, values, first, last, options["area_break_pct"]
        )
        row["reason"] = reason
        row["territorial_change_year"] = change_year
        row["max_area_revision_pct"] = revision
        row["administrative_change_years"] = ";".join(str(year) for year in administrative)
        candidates.append(row)
    eligible = sorted(
        (row for row in candidates if row["reason"] is None),
        key=lambda row: (row["distance_km"], row["municipality_code"]),
    )
    radius = options["radius_km"]
    while (
        sum(row["distance_km"] <= radius for row in eligible) < options["min_peers"]
        and radius < options["max_radius_km"]
    ):
        radius = min(radius + options["radius_step_km"], options["max_radius_km"])
    for row in eligible:
        if row["distance_km"] <= radius:
            row["membership"] = "member"
        else:
            row["membership"] = "excluded"
            row["reason"] = "outside_effective_radius"
    members = [row for row in eligible if row["membership"] == "member"]
    selection = {
        **base,
        "status": "ok" if len(members) >= options["min_peers"] else "below_minimum_peers",
        "population_band": [low, high],
        "band_rule": rule,
        "effective_radius_km": radius,
        "peer_count": len(members),
        "peer_codes": [row["municipality_code"] for row in members],
        "candidate_count": len(candidates),
        "exclusion_counts": {
            reason: sum(row["reason"] == reason for row in candidates)
            for reason in sorted({row["reason"] for row in candidates if row["reason"]})
        },
    }
    order = {"member": 0, "excluded": 1}
    candidates.sort(
        key=lambda row: (
            order[row["membership"]],
            math.inf if row["distance_km"] is None else row["distance_km"],
            row["municipality_code"],
        )
    )
    return selection, candidates


# --------------------------------------------------------------------------- comparison


def municipality_series(code, values, first, last):
    """Annual comparison metrics for one municipality; unavailable stays None."""
    opening = _number(values.get((code, first), {}).get("population"))
    series = {}
    for year in range(first, last + 1):
        row = values.get((code, year), {})
        population = _number(row.get("population"))
        series[("population_index", year)] = (
            100 * population / opening if population is not None and opening else None
        )
        midyear = _number(row.get("population_midyear"))
        for metric, (_label, fields) in RATE_METRICS.items():
            parts = [_number(row.get(field)) for field in fields]
            if midyear is None or midyear <= 0 or any(part is None for part in parts):
                series[(metric, year)] = None
                continue
            numerator = parts[0] - parts[1] if len(parts) == 2 else parts[0]
            series[(metric, year)] = 1000 * numerator / midyear
    return series


def _distribution(numbers):
    numbers = sorted(numbers)
    if len(numbers) == 1:
        return numbers[0], numbers[0], numbers[0]
    lower, median, upper = quantiles(numbers, n=4, method="inclusive")
    return lower, median, upper


def comparison(focus, members, values, first, last, options):
    focus_series = municipality_series(focus, values, first, last)
    peer_series = {
        row["municipality_code"]: municipality_series(row["municipality_code"], values, first, last)
        for row in members
    }
    rows = []
    for metric, label in METRICS.items():
        for year in range(first, last + 1):
            available = {
                code: series[(metric, year)]
                for code, series in peer_series.items()
                if series[(metric, year)] is not None
            }
            focus_value = focus_series[(metric, year)]
            lower = median = upper = None
            if len(available) >= options["distribution_threshold"]:
                lower, median, upper = _distribution(available.values())
                statistics = "distribution"
            elif available:
                statistics = "named_peers_only"
            else:
                statistics = "unavailable"
            if focus_value is None and not available:
                status = STATUS_UNAVAILABLE
            elif focus_value is None or len(available) < len(members):
                status = STATUS_LIMITED
            else:
                status = STATUS_VALIDATED
            rows.append(
                {
                    "metric": metric,
                    "metric_label": label,
                    "year": year,
                    "focus_value": _round(focus_value),
                    "peer_count": len(available),
                    "peer_members": len(members),
                    "peer_p25": _round(lower),
                    "peer_median": _round(median),
                    "peer_p75": _round(upper),
                    "statistics": statistics,
                    "status": status,
                }
            )
    return rows, focus_series, peer_series


def series_rows(focus, focus_name, focus_series, members, peer_series):
    rows = []
    entries = [(focus, focus_name, "focus", focus_series)] + [
        (
            row["municipality_code"],
            row["municipality_name"],
            "peer",
            peer_series[row["municipality_code"]],
        )
        for row in members
    ]
    for code, name, role, series in entries:
        for (metric, year), value in sorted(
            series.items(), key=lambda item: (item[0][0], item[0][1])
        ):
            rows.append(
                {
                    "municipality_code": code,
                    "municipality_name": name,
                    "role": role,
                    "year": year,
                    "metric": metric,
                    "value": _round(value),
                    "status": STATUS_UNAVAILABLE if value is None else STATUS_VALIDATED,
                }
            )
    return rows


def build_evidence(municipality, selection, rows, series, source_ids, state):
    findings = [
        {
            "id": "POPULATION-PEERS-SELECTION",
            "dataset": "peer_membership.csv",
            "row_key": "selection",
            "field": "peer_count",
            "value": selection.get("peer_count"),
            "unit": "municipalities",
            "status": STATUS_VALIDATED if selection.get("status") == "ok" else STATUS_LIMITED,
            "source_ids": sorted(source_ids),
            "kind": "derived",
            "definition": (
                "Podobně velké obce v okolí: pásmo "
                f"{selection.get('population_band')}, okruh "
                f"{selection.get('effective_radius_km')} km"
            ),
            "reference_date": selection.get("baseline_reference_date"),
        }
    ]
    for row in rows:
        for field in ("focus_value", "peer_median", "peer_p25", "peer_p75"):
            if row[field] is None:
                continue
            findings.append(
                {
                    "id": (
                        f"POPULATION-PEERS-{row['metric'].upper().replace('_', '-')}-"
                        f"{row['year']}-{field.upper().replace('_', '-')}"
                    ),
                    "dataset": "peer_comparison.csv",
                    "row_key": f"{row['metric']}:{row['year']}",
                    "field": field,
                    "value": row[field],
                    "unit": METRIC_UNITS[row["metric"]],
                    "status": row["status"],
                    "source_ids": sorted(source_ids),
                    "kind": "derived",
                    "definition": f"{row['metric_label']} ({row['year']}, {field})",
                    "reference_date": f"{row['year']}-12-31",
                    "year": row["year"],
                }
            )
    for row in series:
        if row["role"] != "peer" or row["value"] is None:
            continue
        findings.append(
            {
                "id": (
                    f"POPULATION-PEERS-{row['municipality_code']}-"
                    f"{row['metric'].upper().replace('_', '-')}-{row['year']}"
                ),
                "dataset": "peer_series.csv",
                "row_key": f"{row['municipality_code']}:{row['metric']}:{row['year']}",
                "field": "value",
                "value": row["value"],
                "unit": METRIC_UNITS[row["metric"]],
                "status": row["status"],
                "source_ids": sorted(source_ids),
                "kind": "derived",
                "definition": (
                    f"{METRICS[row['metric']]} – {row['municipality_name']} ({row['year']})"
                ),
                "reference_date": f"{row['year']}-12-31",
                "year": row["year"],
            }
        )
    identifiers = [item["id"] for item in findings]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("Duplicate population peer evidence identifiers")
    return {
        "municipality": municipality,
        "status": state,
        "findings": findings,
        "limitations": list(LIMITATIONS),
    }


def _report(municipality, selection, members, rows, last):
    lines = [
        f"# Vývoj obyvatel ve srovnání s podobně velkými obcemi v okolí: "
        f"{municipality['name']} ({municipality['code']})",
        "",
    ]
    if not members:
        lines += [f"Srovnávací obce nejsou k dispozici ({selection.get('status')}).", ""]
        return "\n".join(lines)
    low, high = selection["population_band"]
    lines += [
        f"Podobně velké obce ({low}–{high} obyvatel k {selection['baseline_reference_date']}) "
        f"do {selection['effective_radius_km']:g} km: {len(members)} obcí.",
        "",
        "| Obec | Vzdálenost (km) | Obyvatel na začátku |",
        "| --- | ---: | ---: |",
    ]
    for row in members:
        lines.append(
            f"| {row['municipality_name']} | {row['distance_km']:.1f} | "
            f"{row['baseline_population']} |"
        )
    lines += [
        "",
        f"## Rok {last}",
        "",
        "| Ukazatel | Obec | Medián srovnání |",
        "| --- | ---: | ---: |",
    ]
    for row in rows:
        if row["year"] != last:
            continue

        def cell(value):
            return "—" if value is None else f"{value:.2f}"

        lines.append(
            f"| {row['metric_label']} | {cell(row['focus_value'])} | {cell(row['peer_median'])} |"
        )
    lines += ["", "Omezení: " + ", ".join(LIMITATIONS), ""]
    return "\n".join(lines)


# --------------------------------------------------------------------------- run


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


def _options(**overrides):
    options = dict(DEFAULT_OPTIONS)
    for key, value in overrides.items():
        if value is not None:
            options[key] = value
    for key in ("radius_km", "radius_step_km", "max_radius_km", "area_break_pct"):
        options[key] = float(options[key])
        if not math.isfinite(options[key]) or options[key] <= 0:
            raise ValueError(f"{key} must be a positive number")
    for key in ("min_peers", "distribution_threshold"):
        options[key] = int(options[key])
        if options[key] < 1:
            raise ValueError(f"{key} must be at least 1")
    if options["radius_km"] > options["max_radius_km"]:
        raise ValueError("The starting radius cannot exceed the maximum radius")
    return options


def run(
    query,
    *,
    district=None,
    first=2000,
    last=None,
    out=DEFAULT_OUT,
    cache=DEFAULT_CACHE,
    offline=False,
    refresh=False,
    radius_km=None,
    radius_step_km=None,
    max_radius_km=None,
    min_peers=None,
    distribution_threshold=None,
    area_break_pct=None,
    today=None,
):
    """Select nearby similar-sized municipalities and write a verified comparison run."""
    if offline and refresh:
        raise ValueError("--offline and --refresh are mutually exclusive")
    today = today or date.today()
    last = today.year - 1 if last is None else int(last)
    first = int(first)
    if not 2000 <= first < last < today.year:
        raise ValueError("The window must cover at least two complete calendar years from 2000")
    options = _options(
        radius_km=radius_km,
        radius_step_km=radius_step_km,
        max_radius_km=max_radius_km,
        min_peers=min_peers,
        distribution_threshold=distribution_threshold,
        area_break_pct=area_break_pct,
    )
    out, cache = Path(out), Path(cache)
    config = catalogue(first, last)
    names = [
        "mos_territories",
        "mos_indicators",
        *(f"mos_{year}" for year in range(first, last + 1)),
    ]
    paths, records, missing = acquire(
        {name: config[name] for name in names}, cache, offline=offline, refresh=refresh
    )
    for required in ("mos_territories", "mos_indicators", f"mos_{first}"):
        if required not in paths:
            raise ValueError(f"ČSÚ MOS source {required} is unavailable: {missing.get(required)}")
    territories = normalize.territory_years(paths["mos_territories"], first, last)
    municipality = identify(territories, query, district, last)
    code = str(municipality["code"])
    ruian_name, ruian_spec, ruian_record, ruian_path, ruian_failures = _acquire_dated(
        cache,
        RUIAN_PREFIX,
        _month_end_candidates(today),
        ruian_state_spec,
        offline=offline,
        refresh=refresh,
    )
    if ruian_path is None:
        raise ValueError(
            "RÚIAN municipality definition points are unavailable: "
            + json.dumps(ruian_failures, ensure_ascii=False)
        )
    points, ruian_header = load_definition_points(ruian_path)
    values, mapping_issues, unavailable_years = load_mos(paths, territories, first, last)
    if (code, first) not in values:
        raise ValueError(f"Municipality {code} has no MOS values in {first}")
    selection, candidates = select_peers(code, territories, values, points, first, last, options)
    members = [row for row in candidates if row["membership"] == "member"]
    rows, focus_series, peer_series = comparison(code, members, values, first, last, options)
    series = series_rows(code, municipality["name"], focus_series, members, peer_series)

    issues = [
        {"check": "mos_indicator_mapping", "status": STATUS_LIMITED, "detail": issue}
        for issue in mapping_issues
    ]
    if unavailable_years:
        issues.append(
            {
                "check": "mos_years",
                "status": STATUS_LIMITED,
                "detail": f"MOS unavailable for {unavailable_years}",
            }
        )
    if selection["status"] != "ok":
        issues.append(
            {"check": "peer_selection", "status": STATUS_LIMITED, "detail": selection["status"]}
        )
    focus_reason, focus_year, _revision, _administrative = territory_history(
        code, territories, values, first, last, options["area_break_pct"]
    )
    if focus_reason:
        issues.append(
            {
                "check": "focus_territory",
                "status": STATUS_LIMITED,
                "detail": f"{focus_reason} ({focus_year})",
                "year": focus_year,
            }
        )
    if issues:
        for row in (*rows, *series):
            if row["status"] == STATUS_VALIDATED:
                row["status"] = STATUS_LIMITED

    all_records = {**records, ruian_name: ruian_record}
    specs = {**{name: config[name] for name in records}, ruian_name: ruian_spec}
    source_ids = sorted(all_records)
    state = "complete" if not issues else "complete_with_limitations"
    evidence = build_evidence(municipality, selection, rows, series, source_ids, state)
    validation = {
        "municipality": municipality,
        "status": state,
        "issues": issues,
        "peer_selection": selection,
        "limitations": list(LIMITATIONS),
        "unavailable_sources": sorted(missing),
        "definition_points": {
            "valid_from": ruian_header.get("PlatnostDatK"),
            "created": ruian_header.get("Datum"),
            "format_version": ruian_header.get("VerzeVFR"),
            "municipalities": len(points),
            "invalid_points": sum(point is None for point in points.values()),
        },
        "window": {"first": first, "last": last},
        "counts": {
            "candidates": len(candidates),
            "members": len(members),
            "comparison_rows": len(rows),
        },
        "web_publication": "not_implemented",
        "publication_approval": "pending",
    }
    parameters = {
        "analytical_contract_version": CONTRACT_VERSION,
        "municipality": municipality,
        "first": first,
        "last": last,
        "options": options,
        "metrics": METRICS,
    }
    identity = {
        "kind": KIND,
        "contract_version": CONTRACT_VERSION,
        "municipality": municipality,
        "parameters": parameters,
        "sources": {name: record["sha256"] for name, record in sorted(all_records.items())},
        "unavailable_sources": sorted(missing),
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
                    "license": specs[name].get("license", ""),
                    "reference_period": specs[name]["reference_period"],
                    "status": "available",
                }
                for name, record in sorted(all_records.items())
            },
            "rejected_or_unavailable": {name: str(missing[name]) for name in sorted(missing)},
        },
    )
    _write_json(result_dir / "validation.json", validation)
    _write_json(result_dir / "evidence.json", evidence)
    _write_csv(result_dir / "peer_membership.csv", CSV_FIELDS["peer_membership.csv"], candidates)
    _write_csv(result_dir / "peer_series.csv", CSV_FIELDS["peer_series.csv"], series)
    _write_csv(result_dir / "peer_comparison.csv", CSV_FIELDS["peer_comparison.csv"], rows)
    (result_dir / "report.md").write_text(
        _report(municipality, selection, members, rows, last), encoding="utf-8"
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
            },
            "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "source_acquisition": {
                "records": all_records,
                "failures": {**{k: str(v) for k, v in missing.items()}, **ruian_failures},
            },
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
