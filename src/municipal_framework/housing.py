# ruff: noqa: E501
"""Autonomous historical housing and residential development analysis."""

import csv
import hashlib
import json
import logging
import platform
import re
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from importlib.metadata import version
from pathlib import Path
from zipfile import BadZipFile

import duckdb

from municipal_framework import demography, finance, finance_peers, housing_quality
from municipal_framework.analyze import make_panel
from municipal_framework.cz import housing_sources, normalize
from municipal_framework.cz.demography_sources import acquire, identify, write_json
from municipal_framework.profile import sha256

LOG = logging.getLogger(__name__)
EXECUTION_METADATA_FILE = "execution.json"
ANALYTICAL_OUTPUT_FILES = {
    "annual_construction.csv",
    "construction_periods.csv",
    "construction_migration_associations.csv",
    "census_dwellings.csv",
    "census_buildings.csv",
    "census_households.csv",
    "census_building_age.csv",
    "census_housing_characteristics.csv",
    "historical_census.csv",
    "historical_comparisons.csv",
    "peer_membership.csv",
    "census_peer_membership.csv",
    "peer_comparison.csv",
    "peer_validation.csv",
    "evidence.json",
    "validation.json",
    "parameters.json",
    "sources.json",
    "run_identity.json",
    "report.md",
}
REQUIRED_OUTPUT_FILES = ANALYTICAL_OUTPUT_FILES | {EXECUTION_METADATA_FILE}


def _dec(value):
    if value in (None, ""):
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError) as error:
        raise ValueError(f"Invalid numeric value: {value!r}") from error
    if not number.is_finite():
        raise ValueError(f"Non-finite numeric value: {value!r}")
    return number


def _json_ready(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {key: _json_ready(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_ready(item) for item in value]
    if isinstance(value, Path):
        return value.as_posix()
    return value


def _read_csv(path):
    with Path(path).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def _write_csv(path, rows, fields=None):
    ordered = list(fields or [])
    for row in rows:
        for key in row:
            if key not in ordered:
                ordered.append(key)
    if fields is None and rows and not ordered:
        ordered = list(rows[0])
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=ordered, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            output = {}
            for key in ordered:
                value = _json_ready(row.get(key))
                if isinstance(value, (dict, list)):
                    value = json.dumps(value, ensure_ascii=False, sort_keys=True)
                output[key] = value
            writer.writerow(output)


def _parse_period(text):
    try:
        first, last = text.split("-", 1)
        first, last = int(first), int(last)
    except ValueError as error:
        raise ValueError(f"Period must be START-END: {text!r}") from error
    if first > last:
        raise ValueError(f"Period starts after it ends: {text!r}")
    return first, last


def _panel_paths(demography_result, cache):
    manifest = json.loads((demography_result / "sources.json").read_text(encoding="utf-8"))[
        "verified_objects"
    ]
    paths = {}
    for name, entry in manifest.items():
        path = cache / "sha256" / entry["sha256"]
        if not path.is_file() or sha256(path) != entry["sha256"]:
            raise ValueError(f"Verified demography source object missing or corrupt: {name}")
        paths[name] = path
    return paths


def _mos_records(paths, first, last, territory, mapping, selected_codes=None):
    issues, records, seen, quarantined = [], [], {}, set()
    for year in range(first, last + 1):
        path = paths.get(f"mos_{year}")
        if path is None:
            issues.append(
                {
                    "check": "missing_mos_year",
                    "year": year,
                    "status": "unavailable",
                    "reason": "questionnaire year not cached",
                }
            )
            continue
        per_year = {code: entry for (code, period), entry in mapping.items() if period == year}
        if not per_year:
            issues.append({"check": "unmapped_mos_year", "year": year, "status": "unavailable"})
            continue
        codes = sorted(per_year)
        placeholders = ",".join("?" for _ in codes)
        try:
            with duckdb.connect() as db:
                cursor = db.execute(
                    "SELECT rok, koduzak, koduzemi, hodnota FROM read_csv(?, header=true, "
                    "columns={'rok':'VARCHAR','koduzak':'VARCHAR','koduzemi':'VARCHAR',"
                    "'hodnota':'VARCHAR'}) WHERE rok = ? AND koduzak IN (" + placeholders + ")",
                    [str(path), str(year), *codes],
                )
                fetched = cursor.fetchall()
        except duckdb.Error as error:
            issues.append(
                {
                    "check": "mos_source_rejected",
                    "year": year,
                    "reason": error.__class__.__name__,
                    "status": "rejected",
                }
            )
            continue
        for row_year, indicator_code, code, raw in fetched:
            if selected_codes is not None and code not in selected_codes:
                continue
            indicator, spec, metadata = per_year[indicator_code]
            key = (code, year, indicator)
            if not re.fullmatch(r"[0-9]{6}", str(code)) or (code, year) not in territory:
                issues.append(
                    {
                        "check": "mos_invalid_territory",
                        "year": year,
                        "municipality_code": code,
                        "indicator": indicator,
                        "status": "rejected",
                    }
                )
                quarantined.add(key)
                continue
            try:
                value, status = normalize.numeric(
                    raw or "",
                    spec.get("signed", False),
                    spec["unit"] in {"hectares", "years"},
                )
            except ValueError as error:
                issues.append(
                    {
                        "check": "mos_invalid_value",
                        "year": year,
                        "municipality_code": code,
                        "indicator": indicator,
                        "reason": error.__class__.__name__,
                        "status": "rejected",
                    }
                )
                quarantined.add(key)
                continue
            identity = (value, status, raw)
            if key in seen:
                if seen[key] != identity:
                    issues.append(
                        {
                            "check": "mos_conflicting_duplicate",
                            "year": year,
                            "municipality_code": code,
                            "indicator": indicator,
                            "status": "rejected",
                        }
                    )
                    quarantined.add(key)
                else:
                    issues.append(
                        {
                            "check": "mos_duplicate_alias",
                            "year": year,
                            "municipality_code": code,
                            "indicator": indicator,
                        }
                    )
                continue
            seen[key] = identity
            records.append(
                (
                    code,
                    year,
                    indicator,
                    value,
                    spec["unit"],
                    status,
                    f"mos_{year}",
                    indicator_code,
                    metadata["nazev"],
                    metadata["mj"],
                    raw or "",
                    str(code),
                )
            )
    records = [record for record in records if (record[0], record[1], record[2]) not in quarantined]
    return records, issues, quarantined


def _population_table(paths, first, last, territories):
    issues = []
    config = {
        "mos": {
            "population": {
                "code": demography.INDICATORS["population"],
                "unit": "people",
                "years": [first, last],
            }
        },
        "units": {"people": ["osoba"]},
    }
    mapping = normalize.indicator_mapping(paths["mos_indicators"], config, first, last, issues)
    records, record_issues, quarantined = _mos_records(paths, first, last, territories, mapping)
    issues.extend(record_issues)
    table = {}
    for code, y, _indicator, value, *_ in records:
        if value is not None and (code, y, "population") not in quarantined:
            table.setdefault(code, {})[y] = float(value)
    return table, issues


def _build_panel(paths, first, last, territories, selected_codes):
    issues = []
    config = {
        "mos": {
            name: {
                "code": demography.INDICATORS[name],
                "unit": demography.MOS_UNITS.get(name, "people"),
                "years": [max(first, 2001) if name == "average_age" else first, last],
                "signed": name.endswith("_reported"),
            }
            for name in demography.INDICATORS
        },
        "units": {
            "people": ["osoba"],
            "hectares": ["ha"],
            "years": ["roky"],
            "dwellings": ["počet"],
        },
    }
    mapping = normalize.indicator_mapping(paths["mos_indicators"], config, first, last, issues)
    records, record_issues, quarantined = _mos_records(
        paths, first, last, territories, mapping, selected_codes=selected_codes
    )
    issues.extend(record_issues)
    observations = [
        (code, y, indicator, float(value) if value is not None else None)
        for code, y, indicator, value, *_ in records
        if (code, y, indicator) not in quarantined
    ]
    with duckdb.connect() as db:
        db.execute(
            "CREATE TABLE observations (municipality_code VARCHAR, year INTEGER, "
            "indicator VARCHAR, value DOUBLE)"
        )
        if observations:
            db.executemany("INSERT INTO observations VALUES (?, ?, ?, ?)", observations)
        db.execute(
            "CREATE TABLE territories (municipality_code VARCHAR, year INTEGER, "
            "municipality VARCHAR, district VARCHAR, orp VARCHAR)"
        )
        territory_rows = [
            (code, year, name, district, orp)
            for (code, year), (name, district, orp) in sorted(territories.items())
            if code in selected_codes
        ]
        if territory_rows:
            db.executemany("INSERT INTO territories VALUES (?, ?, ?, ?, ?)", territory_rows)
        make_panel(
            db,
            first,
            [
                *demography.INDICATORS,
                "age_0_14",
                "age_15_64",
                "age_65_plus",
                "housing_stock_2011",
                "housing_stock_2021",
            ],
        )
        cursor = db.execute("SELECT * FROM panel ORDER BY municipality_code, year")
        keys = [item[0] for item in cursor.description]
        rows = [dict(zip(keys, row, strict=True)) for row in cursor.fetchall()]
    result = {(row["municipality_code"], row["year"]): row for row in rows}
    for (code_value, year_value), row in result.items():
        previous = result.get((code_value, year_value - 1), {}).get("population")
        current = row.get("population")
        row["population_change"] = (
            current - previous if current is not None and previous is not None else None
        )
        exposure = row.get("rate_population")
        if exposure is not None and exposure <= 0:
            row["rate_population"] = None
            issues.append(
                {
                    "check": "nonpositive_population_exposure",
                    "municipality_code": code_value,
                    "year": year_value,
                    "status": "rejected",
                }
            )
    return result, issues


def _annual_row(row):
    rejections = set(row.get("_reconciliation_rejections") or ())
    completion_rejected = "completion" in rejections
    population_rejected = "population" in rejections
    exposure_rejected = "exposure" in rejections
    migration_rejected = "migration" in rejections
    intensity_rejected = "intensity" in rejections or completion_rejected or exposure_rejected
    total = row.get("completed_dwellings")
    family = row.get("completed_dwellings_family_mos")
    apartment = row.get("completed_dwellings_apartment_mos")
    other = None
    reason_parts = []
    completion_status = "verified"
    if completion_rejected:
        total = family = apartment = None
        completion_status = "rejected"
        reason_parts.append("demography_panel_reconciliation_mismatch")
    elif total is None:
        completion_status = "unavailable"
        reason_parts.append("completed_dwellings_not_observed")
    elif None in (family, apartment):
        completion_status = "limited"
        reason_parts.append("building_type_components_unavailable")
    else:
        other = total - family - apartment
        if other < 0:
            other = None
            total = family = apartment = None
            completion_status = "rejected"
            reason_parts.append("building_type_components_exceed_total")
    if completion_status == "verified" and row.get("housing_method_break"):
        completion_status = "limited"
        reason_parts.append("housing_method_break_2025_ruian")
    if completion_status == "verified" and row.get("territorial_break"):
        completion_status = "limited"
        reason_parts.append("territorial_break")
    exposure = None if exposure_rejected else row.get("rate_population")
    if exposure_rejected:
        reason_parts.append("population_exposure_reconciliation_mismatch")
    intensity = None
    if intensity_rejected or completion_status == "rejected":
        intensity_status = "rejected"
    elif total is None:
        intensity_status = "unavailable"
    elif exposure is None or exposure <= 0:
        intensity_status = "unavailable"
        reason_parts.append("population_exposure_unavailable")
    else:
        intensity = total * 1000 / exposure
        intensity_status = "derived"
        if completion_status == "limited":
            intensity_status = "derived_with_limitations"
    if exposure_rejected:
        exposure_status = "rejected"
    elif exposure is None or exposure <= 0:
        exposure_status = "unavailable"
    else:
        exposure_status = "limited" if row.get("territorial_break") else "verified"
    if population_rejected:
        population_value = None
        population_change = None
        population_growth_pct = None
        population_status = "rejected"
        reason_parts.append("population_reconciliation_mismatch")
    else:
        population_value = row.get("population")
        population_change = row.get("population_change")
        population_growth_pct = row.get("population_growth_pct")
        population_status = "verified" if population_value is not None else "unavailable"
    if row.get("territorial_break") and population_status == "verified":
        population_status = "limited"
    if migration_rejected:
        net_migration = immigration = emigration = migration_per_1000 = None
        migration_status = "rejected"
        migration_per_1000_status = "rejected"
        reason_parts.append("migration_reconciliation_mismatch")
    else:
        net_migration = row.get("net_migration")
        immigration = row.get("immigration")
        emigration = row.get("emigration")
        migration_status = "verified" if net_migration is not None else "unavailable"
        if net_migration is None:
            migration_per_1000 = None
            migration_per_1000_status = "unavailable"
        elif exposure is None or exposure <= 0:
            migration_per_1000 = None
            migration_per_1000_status = "rejected" if exposure_rejected else "unavailable"
            reason_parts.append("population_exposure_unavailable")
        else:
            migration_per_1000 = net_migration * 1000 / exposure
            migration_per_1000_status = "limited" if migration_status == "limited" else "verified"
    statuses = [
        completion_status,
        intensity_status,
        population_status,
        exposure_status,
        migration_status,
        migration_per_1000_status,
    ]
    if "rejected" in statuses:
        overall = "rejected"
    elif all(item == "unavailable" for item in statuses):
        overall = "unavailable"
    elif any(item in {"limited", "unavailable", "derived_with_limitations"} for item in statuses):
        overall = "limited"
    else:
        overall = "verified"
    return {
        "municipality_code": row["municipality_code"],
        "year": row["year"],
        "population": population_value,
        "population_midyear": None if exposure_rejected else row.get("population_midyear"),
        "population_exposure": exposure,
        "population_exposure_status": exposure_status,
        "denominator_basis": row.get("denominator_basis"),
        "population_change": population_change,
        "population_growth_pct": population_growth_pct,
        "natural_change": row.get("natural_change"),
        "net_migration": net_migration,
        "migration_per_1000": migration_per_1000,
        "migration_per_1000_status": migration_per_1000_status,
        "immigration": immigration,
        "emigration": emigration,
        "completed_dwellings": total,
        "completed_dwellings_family": family,
        "completed_dwellings_apartment": apartment,
        "completed_dwellings_other": other,
        "dwellings_per_1000": intensity,
        "completion_status": completion_status,
        "intensity_status": intensity_status,
        "population_status": population_status,
        "migration_status": migration_status,
        "status": overall,
        "reason": ";".join(dict.fromkeys(reason_parts)),
        "housing_method_break": row.get("housing_method_break"),
        "census_break": row.get("census_break"),
        "territorial_break": row.get("territorial_break"),
        "rate_population": exposure,
        "source_id": f"mos_{row['year']}" if total is not None else "",
    }


def _distribution(rows):
    return finance_peers._distribution(rows)


def _comparison_rows(level, year, cohort, members, values, metric, unit, definition, focus_code):
    def unpack(item):
        if isinstance(item, dict):
            return item.get("value"), item.get("status", "verified"), item.get("reason")
        return item, ("verified" if item is not None else "unavailable"), None

    focus_raw = values.get(focus_code)
    focus_value, focus_status, focus_reason = unpack(focus_raw)
    if focus_status in {"rejected", "unavailable"}:
        focus_value = None
    peer_values, missing, invalid, limited = [], 0, 0, 0
    for code in members:
        if code == focus_code:
            continue
        value, status, _reason = unpack(values.get(code))
        if status == "rejected":
            invalid += 1
        elif status == "unavailable" or value is None:
            missing += 1
        else:
            if status in {"limited", "derived_with_limitations"}:
                limited += 1
            peer_values.append(value)
    dist = _distribution(peer_values)
    eligible = len([c for c in members if c != focus_code])
    return {
        "level": level,
        "year": year,
        "cohort": cohort,
        "metric": metric,
        "unit": unit,
        "definition": definition,
        "focus_value": focus_value,
        "focus_status": focus_status,
        "focus_reason": focus_reason,
        "peer_count_eligible": eligible,
        "peer_count_observed": len(peer_values),
        "peer_count_missing": missing,
        "peer_count_invalid": invalid,
        "peer_count_limited": limited,
        "cohort_status": "zero_eligible_peers" if eligible == 0 else "reported",
        **dist,
        "focus_percentile_rank": finance_peers.percentile_rank(focus_value, peer_values),
    }


def _fingerprint(parameters, dependency, source_state):
    package = Path(__file__).parent
    code = {
        path.relative_to(package).as_posix(): sha256(path)
        for path in sorted(
            [
                *package.rglob("*.py"),
                package / "schemas/cz-housing-sources.json",
                package / "schemas/cz-demography-sources.json",
            ]
        )
    }
    inputs = _json_ready(
        {
            "parameters": parameters,
            "dependency": dependency,
            "source_state": source_state,
            "code": code,
            "runtime": {
                "python": platform.python_version(),
                **{name: version(name) for name in ("duckdb", "polars", "PyYAML", "jsonschema")},
            },
        }
    )
    digest = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()
    return digest, inputs


def _normalise_manifest(sources, manifest, missing):
    clean, state = {}, {}
    for name, spec in sorted(sources.items()):
        if name in manifest:
            entry = manifest[name]
            digest = entry.get("sha256")
            clean[name] = {
                key: entry.get(key)
                for key in ("url", "reference_period", "revision_status", "limitations", "sha256")
                if key in entry
            }
            state[name] = {"status": "available", "sha256": digest}
        else:
            clean[name] = {"status": "unavailable", "url": spec.get("url")}
            state[name] = {"status": "unavailable", "reason_class": "source_unavailable"}
    return clean, state


def _row_accepted(row):
    return row.get("status") not in {"rejected", "unavailable"} and row.get("value") is not None


def _row_limited(row):
    return row.get("status") in {"limited", "calculated_with_limitations"}


def _write_report(
    destination,
    municipality,
    code,
    first,
    last,
    validation,
    annual_rows,
    period_rows,
    association_rows,
    census_tables,
    metric_values,
    peer_comparisons,
    historical_rows,
    comparisons,
):
    lines = [
        f"# Bytová výstavba a bydlení – {municipality['name']} ({code})",
        "",
        f"Stav validace: `{validation['status']}`. Historické období {first}–{last}; "
        "sčítací referenční data 2011-03-26 a 2021-03-26.",
        "",
        "## Rozsah a výklad",
        "",
        "Roční dokončené byty vycházejí z MOS (do roku 2024) a oficiální tabulky BVZ "
        "pro rok 2025, která je vedena odděleně kvůli změně metodiky RÚIAN. Intenzita "
        "výstavby používá demografický populační jmenovatel. Statisticky neobydlené byty "
        "nejsou považovány za okamžitě dostupné bydlení. Období výstavby nebo rekonstrukce "
        "není přesným datem původní výstavby a stáří domu není technickým stavem. Sčítací "
        "technická vybavenost není aktuální kapacitou. Asociace výstavby a stěhování jsou "
        "pouze popisné, nikoli kauzální.",
        "",
        "## Roční bytová výstavba (fokus)",
        "",
        "| Rok | Zdroje | Dokončené byty | RD | BD | Ostatní | Na 1 000 obyv. | Čistá migrace | Stav | Poznámka |",
        "| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |",
    ]

    def fmt(value, decimals=0):
        if value is None:
            return "—"
        return f"{value:,.{decimals}f}".replace(",", " ").replace(".", ",")

    for row in annual_rows:
        if row["municipality_code"] != code:
            continue
        lines.append(
            f"| {row['year']} | `{row.get('source_id') or 'MOS'}` | "
            f"{fmt(row.get('completed_dwellings'))} | "
            f"{fmt(row.get('completed_dwellings_family'))} | "
            f"{fmt(row.get('completed_dwellings_apartment'))} | "
            f"{fmt(row.get('completed_dwellings_other'))} | "
            f"{fmt(row.get('dwellings_per_1000'), 2)} | "
            f"{fmt(row.get('migration_per_1000'), 2)} | `{row.get('status')}` | "
            f"{row.get('reason') or ''} |"
        )
    lines += [
        "",
        "## Víceletá období a kumulativní výstavba (fokus)",
        "",
        "| Období | Roky | Dokončené byty | RD | BD | Na 1 000 obyv. | Změna populace | Čistá migrace | Stav | Poznámka |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |",
    ]
    for row in period_rows:
        if row["municipality_code"] != code:
            continue
        lines.append(
            f"| {row['period_start']}–{row['period_end']} | {row['years']} | "
            f"{fmt(row.get('completed_dwellings'))} | "
            f"{fmt(row.get('completed_dwellings_family'))} | "
            f"{fmt(row.get('completed_dwellings_apartment'))} | "
            f"{fmt(row.get('dwellings_per_1000'), 2)} | "
            f"{fmt(row.get('population_change'))} | {fmt(row.get('net_migration'))} | "
            f"`{row.get('status')}` | {row.get('reason') or ''} |"
        )
    lines += [
        "",
        "## Popisné asociace výstavby a stěhování",
        "",
        "| Rozsah | Výsledek | Posun | N | Pearson | Stav | Roky výstavby |",
        "| --- | --- | ---: | ---: | ---: | --- | --- |",
    ]
    for row in association_rows:
        if row["municipality_code"] != code or row["scope"] != "combined":
            continue
        lines.append(
            f"| `{row.get('period_first_year')}–{row.get('period_last_year')}` | "
            f"`{row['outcome']}` | {row['migration_lag']} | {row['n']} | "
            f"{fmt(row.get('pearson'), 3)} | `{row['status']}` | "
            f"{row.get('construction_years') or '—'} |"
        )
    # Focus census metrics table
    focus_metrics = metric_values.get(code, {})
    lines += [
        "",
        "## Sčítání 2021 – bydlení, domy a domácnosti",
        "",
        "| Ukazatel | Hodnota | Jednotka | Stav | Definice |",
        "| --- | ---: | --- | --- | --- |",
    ]
    for key in sorted(focus_metrics):
        item = focus_metrics[key]
        if item.get("value") is None and item.get("status") == "unavailable":
            continue
        lines.append(
            f"| `{key}` | {fmt(item.get('value'), 2)} | {item.get('unit', '')} | "
            f"`{item.get('status')}` | {item.get('definition', '')} |"
        )
    # Age distribution table
    lines += [
        "",
        "## Sčítání 2021 – období výstavby/rekonstrukce obydlených domů (fokus)",
        "",
        "| Období | Počet domů | Podíl (%) | Stav |",
        "| --- | ---: | ---: | --- |",
    ]
    age_rows = [
        r
        for r in census_tables["census_building_age"]
        if r.get("municipality_code") == code
        and r.get("source_id") == "sldb21_obydomy_druh_obdobi"
        and (r.get("dimension_codes") or {}).get("building_type", "") in {"", "total"}
        and (r.get("dimensions") or {}).get("building_type") in {"total", "all", ""}
    ]
    period_order = {
        code: index
        for index, code in enumerate(["10", "3", "55", "6", "7", "11", "23", "24", "25", "99"])
    }
    for row in sorted(
        age_rows,
        key=lambda r: period_order.get(str((r.get("dimension_codes") or {}).get("period")), 99),
    ):
        denominator = row.get("denominator")
        value = None if row.get("status") == "rejected" else row.get("value")
        share = value * 100 / denominator if value is not None and denominator else None
        lines.append(
            f"| {row.get('category')} | {fmt(value)} | {fmt(share, 2)} | `{row.get('status')}` |"
        )
    # 2011 vs 2021 compatible comparisons
    lines += [
        "",
        "## Historické sčítací srovnání",
        "",
        "| Ukazatel | Počáteční sčítání | Koncové sčítání | Počáteční hodnota | Koncová hodnota | Změna | Stav kompatibility |",
        "| --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for row in comparisons:
        if row["municipality_code"] != code:
            continue
        lines.append(
            f"| {row.get('indicator')} {row.get('dimension') or ''} | "
            f"{row['opening_census_year']} | {row['closing_census_year']} | "
            f"{fmt(row.get('opening_value'), 1)} | {fmt(row.get('closing_value'), 1)} | "
            f"{fmt(row.get('change'), 1)} | `{row.get('compatibility_status')}` |"
        )
    lines += [
        "",
        "Historická změna populace 2001→2011 není vypočtena jako srovnatelná, "
        "protože rok 2001 používá trvalý/registrovaný pobyt a roky 2011 a 2021 obvyklý "
        "pobyt. Srovnatelné změny 2011→2021 jsou vypočteny pouze pro ověřené shodné "
        "definice; změny počtu domů nesou omezení metodiky sčítání.",
        "",
    ]
    # Peer comparison table for census normalized metrics
    lines += [
        "## Srovnání s obcemi – sčítací ukazatele (2021)",
        "",
        "| Ukazatel | Fokus | Medián peers | P25–P75 | Percentil | Pozorováno / způsobilé | Stav fokusu |",
        "| --- | ---: | ---: | --- | ---: | ---: | --- |",
    ]
    census_metrics_seen = set()
    for row in peer_comparisons:
        if row["level"] != "census_2021" or row["metric"] in census_metrics_seen:
            continue
        census_metrics_seen.add(row["metric"])
        lines.append(
            f"| `{row['metric']}` | {fmt(row.get('focus_value'), 2)} | "
            f"{fmt(row.get('peer_median'), 2)} | "
            f"{fmt(row.get('peer_p25'), 2)}–{fmt(row.get('peer_p75'), 2)} | "
            f"{fmt(row.get('focus_percentile_rank'), 1)} | "
            f"{row.get('peer_count_observed')} / {row.get('peer_count_eligible')} | "
            f"`{row.get('focus_status')}` |"
        )
    lines += [
        "",
        "Srovnání používá stejné definice ukazatelů a jmenovatele; chybějící, "
        "omezené a odmítnuté záznamy jsou počítány odděleně a nejsou nahrazovány nulou. "
        "Peers jsou popisný kontext, nikoli kauzální kontrola.",
        "",
    ]
    lines += ["## Kontrola a omezení", ""]
    issues = validation.get("issues") or []
    lines.append(
        f"- Počet validačních záznamů: {len(issues)}; chybějící zdroje: "
        f"{', '.join(validation.get('missing_sources') or {}) or 'žádné'}."
    )
    issue_counts = {}
    for issue in issues:
        key = (issue.get("check"), issue.get("source_id") or issue.get("municipality_code") or "")
        issue_counts[key] = issue_counts.get(key, 0) + 1
    for (check, detail), count in sorted(issue_counts.items())[:30]:
        lines.append(f"- `{check}` ({detail or 'souhrn'}): {count}×")
    historical_sources = validation.get("historical_sources") or {}
    lines.append(
        "- Historické zdroje: 2011 domy/byty="
        f"{historical_sources.get('2011_houses_dwellings')}, 2011 domácnosti="
        f"{historical_sources.get('2011_households')}, 2025 BVZ="
        f"{historical_sources.get('2025_completions')}."
    )
    for limitation in validation.get("limitations", []):
        lines.append(f"- Omezení: `{limitation}`.")
    lines += [
        "- Statisticky neobydlený byt není okamžitě dostupné bydlení; období výstavby není "
        "technický stav; sčítací vybavenost není aktuální kapacita; korelace nejsou kauzalita.",
        "- Výstup neobsahuje budoucí poptávku po bydlení, prognózu domácností, náhradové "
        "scénáře, dostupnost, ceny, územní kapacitu ani webovou publikaci.",
    ]
    (destination / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run(
    query,
    *,
    district=None,
    first=2010,
    through=None,
    out=Path("runs/housing"),
    cache=Path(".municipal-cache/cz-housing"),
    demography_cache=Path(".municipal-cache/cz-demography"),
    peers="auto",
    peer_min=None,
    peer_max=None,
    periods=None,
    offline=False,
    refresh=False,
):
    today = date.today()
    last = through if through is not None else min(today.year - 1, 2025)
    if not 2000 <= first <= last < today.year:
        raise ValueError("Observation window must cover complete calendar years from 2000")
    out, cache, demography_cache = Path(out), Path(cache), Path(demography_cache)
    periods = [_parse_period(text) for text in (periods or [])] or [(first, last)]
    for start, end in periods:
        if not first <= start <= end <= last:
            raise ValueError(f"Configured period {start}-{end} lies outside {first}-{last}")
    peer_option = finance.normalize_peer_request(peers, peer_min, peer_max)
    LOG.info("Spouštím demografickou část a ověřuji obec")
    demo_first = max(2000, first - 1)
    demo_checkpoint, _ = demography.run(
        query,
        district=district,
        first=demo_first,
        last=last,
        horizon=None,
        out=out / "demography",
        cache=demography_cache,
        offline=offline,
        refresh=refresh,
    )
    demo_result = out / "demography" / demo_checkpoint["result_directory"]
    demo_validation = json.loads((demo_result / "validation.json").read_text(encoding="utf-8"))
    demo_state = demo_checkpoint.get("state")
    if (
        demo_state not in {"complete", "complete_with_limitations"}
        or demo_validation.get("status") not in {"complete", "complete_with_limitations"}
        or demo_state != demo_validation.get("status")
    ):
        raise ValueError(f"Demography dependency is not a validated reusable run: {demo_state}")
    demo_identity = json.loads((demo_result / "run_identity.json").read_text(encoding="utf-8"))
    demo_evidence = json.loads((demo_result / "evidence.json").read_text(encoding="utf-8"))
    municipality = demo_evidence["municipality"]
    if demo_identity.get("request", {}).get("municipality", {}).get("code") != municipality.get(
        "code"
    ):
        raise ValueError("Demography dependency municipality identity mismatch")
    code = municipality["code"]
    LOG.info("Obec %s (%s)", municipality["name"], code)
    paths = _panel_paths(demo_result, demography_cache)
    territories = normalize.territory_years(paths["mos_territories"], demo_first, last)
    directory = {
        muni_code: {"name": name, "district": area, "orp_name": orp}
        for (muni_code, year), (name, area, orp) in territories.items()
        if year == last
    }
    sources = housing_sources.catalogue()
    housing_paths, manifest, missing_sources = acquire(
        sources, cache, offline=offline, refresh=refresh
    )
    issues = []
    population_table, population_issues = _population_table(paths, demo_first, last, territories)
    issues.extend(population_issues)
    explicit_codes = None
    if peer_option["mode"] == "explicit":
        explicit_codes = []
        for token in peer_option["tokens"]:
            if token.isdigit() and len(token) == 6:
                if token not in directory:
                    raise ValueError(f"Unknown peer municipality code: {token}")
                peer_code = token
            else:
                peer_code = identify(territories, token, None, last)["code"]
            if peer_code == code:
                raise ValueError("Explicit peer list must not include focus municipality")
            explicit_codes.append(peer_code)
    selection = finance_peers.select_peers(
        population_table,
        directory,
        code,
        first,
        last,
        mode=peer_option["mode"],
        explicit_codes=explicit_codes,
        low=peer_option.get("peer_min"),
        high=peer_option.get("peer_max"),
    )
    peer_codes = sorted(selection["peer_codes"])
    annual_codes = [code, *peer_codes]
    panel, panel_issues = _build_panel(paths, demo_first, last, territories, set(annual_codes))
    issues.extend(panel_issues)
    # Reconcile focus panel with validated demographic annual output.
    demo_annual = {}
    for row in (
        _read_csv(demo_result / "annual.csv") if (demo_result / "annual.csv").is_file() else []
    ):
        if str(row.get("year", "")).isdigit():
            demo_annual[int(row["year"])] = row
    # Each validated demographic field maps to the housing dependency chain it feeds.
    reconcile_field_groups = {
        "population": {"population", "exposure"},
        "population_midyear": {"exposure"},
        "rate_population": {"exposure"},
        "population_change": {"population"},
        "population_growth_pct": {"population"},
        "natural_change": {"population"},
        "dwellings_per_1000": {"intensity"},
        "completed_dwellings": {"completion"},
        "completed_dwellings_family_mos": {"completion"},
        "completed_dwellings_apartment_mos": {"completion"},
        "net_migration": {"migration"},
        "immigration": {"migration"},
        "emigration": {"migration"},
        "migration_per_1000": {"migration"},
    }
    for year_value in range(demo_first, last + 1):
        if year_value not in demo_annual:
            continue
        row = panel.get((code, year_value))
        if row is None:
            continue
        mismatched_groups = set()
        for field, groups in reconcile_field_groups.items():
            if field not in demo_annual[year_value]:
                continue
            source_raw = demo_annual[year_value].get(field)
            source_value = float(source_raw) if source_raw not in (None, "") else None
            panel_value = row.get(field)
            if source_value != panel_value and (
                source_value is not None or panel_value is not None
            ):
                mismatched_groups.update(groups)
                issues.append(
                    {
                        "check": "demography_panel_reconciliation_mismatch",
                        "year": year_value,
                        "municipality_code": code,
                        "field": field,
                        "demography_value": source_value,
                        "rebuilt_value": panel_value,
                        "dependent_groups": sorted(groups),
                        "status": "rejected",
                        "reason": "conflicting_validated_demographic_panels_isolated",
                    }
                )
        if mismatched_groups:
            combined = set(row.get("_reconciliation_rejections") or ()) | mismatched_groups
            row["_reconciliation_rejections"] = sorted(combined)
            # Clear only the affected dependency chains; never mix panels or revive values.
            if "completion" in combined:
                row["completed_dwellings"] = None
                row["completed_dwellings_family_mos"] = None
                row["completed_dwellings_apartment_mos"] = None
            if "population" in combined:
                row["population"] = None
                row["population_change"] = None
                row["population_growth_pct"] = None
                row["natural_change"] = None
            if "exposure" in combined:
                row["rate_population"] = None
                row["population_midyear"] = None
            if "intensity" in combined:
                row["dwellings_per_1000"] = None
            if "migration" in combined:
                row["net_migration"] = None
                row["immigration"] = None
                row["emigration"] = None
                row["migration_per_1000"] = None
    # Early parse of small historical census source for cohort selection/fingerprint.
    historical_rows, history_issues = [], []
    if "csu_census_history_rso06" in housing_paths:
        try:
            historical_rows, history_issues = housing_sources.load_census_history(
                housing_paths["csu_census_history_rso06"], set(directory)
            )
        except (ValueError, OSError) as error:
            issues.append(
                {
                    "check": "census_history_source_failed",
                    "status": "rejected",
                    "reason": error.__class__.__name__,
                }
            )
            history_issues = []
    issues.extend(history_issues)
    history_note = (
        "Population 2001 uses registered residence; 2011 and 2021 use usual residence. "
        "RSO06 is a current-territory harmonized series, not original census boundaries. "
        "House counts come from official historical census series with census-definition limitations."
    )
    valid_history = [
        r
        for r in historical_rows
        if r.get("status") not in {"rejected", "unavailable"} and r.get("value") is not None
    ]
    pop2021 = {
        r["municipality_code"]: r["value"]
        for r in valid_history
        if r["census_year"] == 2021 and r["indicator"] == "population"
    }
    census_selection = {"mode": peer_option["mode"], "cohort": "census_2021", "peer_codes": []}
    if peer_option["mode"] == "explicit":
        census_members = [code, *explicit_codes]
        census_selection["peer_codes"] = sorted(explicit_codes)
    elif peer_option["mode"] == "auto":
        if peer_option.get("peer_min") is not None:
            low, high = peer_option["peer_min"], peer_option["peer_max"]
            census_selection["band_source"] = "user"
        else:
            band = finance_peers.adaptive_population_band(pop2021.get(code))
            low, high = band[0] if band is not None else (None, None)
            census_selection["band_source"] = "adaptive_census_2021"
        if low is not None:
            census_members = [code] + sorted(
                c
                for c, value in pop2021.items()
                if c != code and c in directory and low <= value <= high
            )
            census_selection["peer_codes"] = census_members[1:]
            census_selection["band"] = [low, high]
            census_selection["population_reference_date"] = "2021-03-26"
            census_selection["selection_status"] = "ok"
        else:
            census_members = [code]
            census_selection["selection_status"] = "unavailable_missing_census_population_or_band"
    else:
        census_members = [code]
    census_codes = sorted(set(annual_codes) | set(census_members))
    clean_manifest, source_state = _normalise_manifest(sources, manifest, missing_sources)
    missing_clean = {name: "source_unavailable" for name in sorted(missing_sources)}
    parameters_identity = {
        "municipality": municipality,
        "first_year": first,
        "last_year": last,
        "periods": [{"start": a, "end": b} for a, b in periods],
        "peer_option": peer_option,
        "selected_peer_codes": peer_codes,
        "census_peer_codes": census_selection.get("peer_codes", []),
        "census_peer_band": census_selection.get("band"),
    }
    dependency = {
        "demography": {"fingerprint": demo_checkpoint.get("fingerprint"), "state": demo_state},
    }
    digest, identity = _fingerprint(parameters_identity, dependency, source_state)
    destination = out / "results" / digest
    checkpoint_path = out / "checkpoint.json"
    execution = {
        "analytical_fingerprint": digest,
        "identity_contract": "Analytical fingerprint identifies normalized analytical inputs and artifacts; execution metadata is separate and included only in artifact fingerprint.",
        "invocation": {
            "query": query,
            "district": district,
            "first": first,
            "through": last,
            "out": str(out),
            "cache": str(cache),
            "demography_cache": str(demography_cache),
            "peers": peers,
            "peer_min": peer_min,
            "peer_max": peer_max,
            "periods": periods,
            "offline": bool(offline),
        },
        "demography_result": demo_checkpoint.get("result_directory"),
        "source_acquisition": {
            "manifest": manifest,
            "missing": missing_sources,
        },
        "source_state": source_state,
    }
    if checkpoint_path.exists():
        cp = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        validation_path = destination / "validation.json"
        af = cp.get("analytical_files") or {}
        expected_files = set(ANALYTICAL_OUTPUT_FILES)
        actual_files = (
            {f.name for f in destination.iterdir() if f.is_file()}
            if destination.is_dir()
            else set()
        )
        cp_state = cp.get("state")
        if (
            cp_state in {"complete", "complete_with_limitations"}
            and cp.get("validation_status") == cp_state
            and cp.get("fingerprint") == digest
            and set(af) == expected_files
            and actual_files == expected_files | {EXECUTION_METADATA_FILE}
            and validation_path.is_file()
            and json.loads(validation_path.read_text(encoding="utf-8")).get("status") == cp_state
            and all(
                (destination / n).is_file() and sha256(destination / n) == h for n, h in af.items()
            )
        ):
            write_json(destination / EXECUTION_METADATA_FILE, _json_ready(execution))
            files = {p.name: sha256(p) for p in sorted(destination.iterdir()) if p.is_file()}
            cp["files"] = files
            cp["artifact_fingerprint"] = hashlib.sha256(
                json.dumps(files, sort_keys=True).encode()
            ).hexdigest()
            write_json(checkpoint_path, cp)
            return cp, True
    if destination.is_dir():
        allowed = ANALYTICAL_OUTPUT_FILES | {EXECUTION_METADATA_FILE}
        for existing in destination.iterdir():
            if existing.is_file() and existing.name not in allowed:
                existing.unlink()
    destination.mkdir(parents=True, exist_ok=True)
    # ===== Census 2021 parsers =====
    census_tables = {
        name: []
        for name in (
            "census_dwellings",
            "census_buildings",
            "census_households",
            "census_building_age",
            "census_housing_characteristics",
        )
    }

    def add_rows(family, rows, found=None):
        if found:
            issues.extend(found)
        for row in rows:
            if "evidence_status" not in row:
                row["evidence_status"] = {
                    "observed": "validated",
                    "limited": "validated_with_limitations",
                    "unavailable": "unavailable",
                    "rejected": "rejected",
                }.get(row.get("status", "observed"), "unavailable")
            if row.get("status") == "observed":
                row["evidence_status"] = "validated"
            elif row.get("status") == "limited":
                row["evidence_status"] = "validated_with_limitations"
            elif row.get("status") == "rejected":
                row["evidence_status"] = "rejected"
            census_tables[family].append(row)

    # single-dimensional main occupancy and characteristics
    single_specs = [
        (
            "sldb21_byty_obydlenost",
            "census_dwellings",
            "obydlenost",
            "dwelling_occupancy",
            "dwelling",
            "dwelling",
            "2607",
            {"1", "52"},
            None,
            "value",
        ),
        (
            "sldb21_byty_plocha",
            "census_housing_characteristics",
            "plocha",
            "dwelling_floor_area_category",
            "occupied_dwelling",
            "occupied_dwelling",
            "2607",
            None,
            None,
            "value",
        ),
        (
            "sldb21_byty_mistnosti",
            "census_housing_characteristics",
            "mistnosti",
            "dwelling_habitable_rooms_category",
            "occupied_dwelling",
            "occupied_dwelling",
            "2607",
            None,
            "2416",
            "habitable_rooms_per_dwelling",
        ),
        (
            "sldb21_byty_uzivani",
            "census_housing_characteristics",
            "uzivani",
            "dwelling_legal_reason_of_use",
            "occupied_dwelling",
            "occupied_dwelling",
            "2607",
            None,
            None,
            "value",
        ),
        (
            "sldb21_byty_vodovod",
            "census_housing_characteristics",
            "vodovod",
            "dwelling_water_supply",
            "occupied_dwelling",
            "occupied_dwelling",
            "2607",
            None,
            None,
            "value",
        ),
        (
            "sldb21_byty_plyn",
            "census_housing_characteristics",
            "plyn",
            "dwelling_gas_supply",
            "occupied_dwelling",
            "occupied_dwelling",
            "2607",
            None,
            None,
            "value",
        ),
        (
            "sldb21_byty_vytapeni",
            "census_housing_characteristics",
            "vytapeni",
            "dwelling_heating_method",
            "occupied_dwelling",
            "occupied_dwelling",
            "2607",
            None,
            None,
            "value",
        ),
        (
            "sldb21_byty_energie",
            "census_housing_characteristics",
            "energie",
            "dwelling_primary_energy",
            "occupied_dwelling",
            "occupied_dwelling",
            "2607",
            None,
            None,
            "value",
        ),
    ]
    for (
        source_id,
        family,
        field,
        metric,
        unit,
        level,
        indicator,
        expected,
        mean_ind,
        mean_unit,
    ) in single_specs:
        path = housing_paths.get(source_id)
        if path is None:
            continue
        try:
            rows, found = housing_sources.parse_single_dimensional(
                path,
                source_id,
                indicator,
                indicator,
                set(census_codes),
                field,
                metric,
                unit,
                level,
                expected_codes=expected,
                mean_indicator=mean_ind,
                mean_unit=mean_unit,
            )
            add_rows(family, rows, found)
        except (ValueError, OSError) as error:
            issues.append(
                {
                    "check": "census_dataset_rejected",
                    "source_id": source_id,
                    "reason": error.__class__.__name__,
                    "status": "rejected",
                }
            )
    # simple indicators
    for source_id, indicator, metric, unit, fractional, level, family in [
        (
            "sldb21_obydomy_stari",
            "2411",
            "mean_house_age",
            "years",
            True,
            "occupied_building",
            "census_building_age",
        ),
        (
            "sldb21_byty_osoby",
            "2419",
            "mean_residents_per_occupied_dwelling",
            "persons_per_occupied_dwelling",
            True,
            "occupied_dwelling",
            "census_housing_characteristics",
        ),
        (
            "sldb21_byty_osoby",
            "4152",
            "residents_living_in_dwellings",
            "persons",
            False,
            "occupied_dwelling",
            "census_housing_characteristics",
        ),
        (
            "sldb21_byty_osoby",
            "2607",
            "occupied_dwelling_count_residents_table",
            "count",
            False,
            "occupied_dwelling",
            "census_housing_characteristics",
        ),
    ]:
        path = housing_paths.get(source_id)
        if path is None:
            continue
        try:
            rows, found = housing_sources.parse_simple_indicator(
                path,
                source_id,
                indicator,
                metric,
                set(census_codes),
                unit="value" if fractional else "count",
                fractional=fractional,
                geography_level=level,
                unit_value=unit,
            )
            add_rows(family, rows, found)
        except (ValueError, OSError) as error:
            issues.append(
                {
                    "check": "census_dataset_rejected",
                    "source_id": source_id,
                    "reason": error.__class__.__name__,
                    "status": "rejected",
                }
            )
    # coded multidimensional datasets
    family_map = {
        "sldb21_byty_obydlenost_druhdomu": "census_dwellings",
        "sldb21_domy_obydlen_druh": "census_buildings",
        "sldb21_obydomy_druh_obdobi": "census_building_age",
        "sldb21_obydomy_druh_vodovod": "census_housing_characteristics",
        "sldb21_obydomy_druh_plyn": "census_housing_characteristics",
        "sldb21_obydomy_druh_vytapeni": "census_housing_characteristics",
        "sldb21_obydomy_druh_zdi": "census_housing_characteristics",
        "sldb21_obydomy_druh_byty": "census_housing_characteristics",
        "sldb21_obydomy_podlazi_druh": "census_housing_characteristics",
        "sldb21_obydomy_druh_vytah": "census_housing_characteristics",
        "sldb21_obydomy_druh_odpad": "census_housing_characteristics",
        "sldb21_obydomy_druh_vlastnik": "census_buildings",
        "sldb21_obybyty_odpad_druhdomu": "census_housing_characteristics",
        "sldb21_domacnosti_typ_deti": "census_households",
        "sldb21_pocty_clenu_typ": "census_households",
        "sldb21_domacnosti_clenu_typ": "census_households",
    }
    for source_id, family in family_map.items():
        if source_id == "sldb21_obydomy_druh_obdobi":
            continue  # handled by canonical age parser
        path = housing_paths.get(source_id)
        if path is None:
            continue
        try:
            rows, found = housing_sources.parse_coded_dataset(path, source_id, set(census_codes))
            add_rows(family, rows, found)
        except (ValueError, OSError) as error:
            issues.append(
                {
                    "check": "census_dataset_rejected",
                    "source_id": source_id,
                    "reason": error.__class__.__name__,
                    "status": "rejected",
                }
            )
    # age datasets canonical
    for source_id, buildings in [
        ("sldb21_obydomy_druh_obdobi", True),
        ("sldb21_obybyty_obdobi_druhdomu", False),
    ]:
        path = housing_paths.get(source_id)
        if path is None:
            continue
        try:
            rows, found = housing_sources.parse_age_dataset(
                path, source_id, set(census_codes), buildings=buildings
            )
            add_rows("census_building_age", rows, found)
        except (ValueError, OSError) as error:
            issues.append(
                {
                    "check": "census_dataset_rejected",
                    "source_id": source_id,
                    "reason": error.__class__.__name__,
                    "status": "rejected",
                }
            )
    # 2011 census houses/dwellings via existing parser
    path2011 = housing_paths.get("csu_sldb_2011_domybyty")
    if path2011 is not None:
        try:
            characteristics, ages = housing_quality.census_houses_2011(
                path2011, set(census_codes), issues
            )
            for row in characteristics:
                if row.get("municipality_code") not in census_codes:
                    continue
                category = row.get("category")
                indicator = row.get("indicator")
                metric = {
                    "occupancy": "dwelling_occupancy_2011",
                    "tenure": "dwelling_tenure_2011",
                    "habitable_rooms_2011": "dwelling_rooms_2011",
                }.get(indicator, indicator + "_2011")
                family = (
                    "census_dwellings"
                    if indicator == "occupancy"
                    else "census_housing_characteristics"
                )
                canonical = {
                    "municipality_code": row["municipality_code"],
                    "census_year": 2011,
                    "reference_date": "2011-03-26",
                    "source_id": "csu_sldb_2011_domybyty",
                    "geography_level": "municipality",
                    "level": row.get("unit"),
                    "unit": row.get("unit"),
                    "unit_value": row.get("unit"),
                    "indicator_code": indicator,
                    "indicator": indicator,
                    "indicator_label": indicator,
                    "metric": metric,
                    "dimensions": {
                        "building_type": row.get("building_type", "all"),
                        "category": category,
                    },
                    "dimension_codes": {
                        "building_type": row.get("building_type", "all"),
                        "category": category,
                    },
                    "category": category,
                    "building_type": row.get("building_type", "all"),
                    "denominator": row.get("denominator"),
                    "value": row.get("value"),
                    "raw_value": row.get("value"),
                    "status": row.get("evidence_status", "observed"),
                    "evidence_status": row.get("evidence_status", "observed"),
                    "category_status": "unknown_or_unspecified"
                    if "Nezjištěno" in str(category)
                    else "reported",
                    "source_record": f"SLDB2011:{row['municipality_code']}:{indicator}:{row.get('building_type')}:{category}",
                    "rejection_reason": None,
                }
                if canonical["status"] == "calculated":
                    canonical["status"] = "calculated_with_limitations"
                    canonical["evidence_status"] = "validated_with_limitations"
                add_rows(family, [canonical])
            for row in ages:
                if row.get("municipality_code") not in census_codes:
                    continue
                canonical = {
                    "municipality_code": row["municipality_code"],
                    "census_year": 2011,
                    "reference_date": "2011-03-26",
                    "source_id": "csu_sldb_2011_domybyty",
                    "geography_level": "municipality",
                    "level": row.get("unit"),
                    "unit": row.get("unit"),
                    "unit_value": row.get("unit"),
                    "indicator_code": "age_2011",
                    "indicator": "occupied_building_age_2011",
                    "indicator_label": "Construction or reconstruction period 2011",
                    "metric": "construction_or_reconstruction_period_2011",
                    "dimensions": {
                        "building_type": row.get("building_type", "all"),
                        "category": row.get("category"),
                    },
                    "dimension_codes": {
                        "building_type": row.get("building_type", "all"),
                        "category": row.get("category"),
                    },
                    "category": row.get("category"),
                    "building_type": row.get("building_type", "all"),
                    "denominator": row.get("denominator"),
                    "value": row.get("value"),
                    "raw_value": row.get("value"),
                    "status": row.get("evidence_status", "observed"),
                    "evidence_status": row.get("evidence_status", "observed"),
                    "category_status": "unknown_or_unspecified"
                    if "Nezjištěno" in str(row.get("category"))
                    else "reported",
                    "source_record": f"SLDB2011:{row['municipality_code']}:age:{row.get('building_type')}:{row.get('category')}",
                    "rejection_reason": None,
                }
                if canonical["status"] == "calculated":
                    canonical["status"] = "calculated_with_limitations"
                    canonical["evidence_status"] = "validated_with_limitations"
                add_rows("census_building_age", [canonical])
        except (ValueError, OSError, KeyError, BadZipFile) as error:
            issues.append(
                {
                    "check": "census_2011_source_failed",
                    "source_id": "csu_sldb_2011_domybyty",
                    "reason": error.__class__.__name__,
                    "status": "rejected",
                }
            )
    # 2011 households
    path2011h = housing_paths.get("csu_sldb_2011_domacnosti")
    if path2011h is not None:
        try:
            rows, found = housing_sources.parse_households_2011(path2011h, set(census_codes))
            add_rows("census_households", rows, found)
        except (ValueError, OSError, KeyError, BadZipFile) as error:
            issues.append(
                {
                    "check": "census_2011_source_failed",
                    "source_id": "csu_sldb_2011_domacnosti",
                    "reason": error.__class__.__name__,
                    "status": "rejected",
                }
            )

    # cross-source reconciliation
    def usable_rows(source_id, mind=None, btype=None):
        result = {}
        for row in sum(census_tables.values(), []):
            if row.get("source_id") != source_id:
                continue
            if (
                btype is not None
                and (row.get("dimension_codes") or {}).get("building_type") != btype
            ):
                continue
            result[
                (
                    row["municipality_code"],
                    (row.get("dimension_codes") or {}).get("category", ""),
                    (row.get("dimension_codes") or {}).get("building_type", ""),
                    (row.get("dimension_codes") or {}).get("occupancy", ""),
                )
            ] = row
        return result

    # Reject if occupied buildings > total buildings or occupied > total dwellings.
    for source_id, total_codes, occ_code, family in [
        ("sldb21_domy_obydlen_druh", ("",), "1", "census_buildings"),
    ]:
        rows = [r for r in census_tables[family] if r.get("source_id") == source_id]
        by_key = {
            (
                r["municipality_code"],
                (r.get("dimension_codes") or {}).get("building_type", ""),
                (r.get("dimension_codes") or {}).get("occupancy", ""),
            ): r
            for r in rows
        }
        for muni in census_codes:
            total = by_key.get((muni, "", ""))
            occupied = by_key.get((muni, "", "1"))
            unoccupied = by_key.get((muni, "", "52"))
            if (
                total
                and occupied
                and unoccupied
                and all(r["value"] is not None for r in (total, occupied, unoccupied))
            ):
                if (
                    occupied["value"] > total["value"]
                    or unoccupied["value"] > total["value"]
                    or occupied["value"] + unoccupied["value"] != total["value"]
                ):
                    issues.append(
                        {
                            "check": "census_building_occupancy_relation_failed",
                            "source_id": source_id,
                            "municipality_code": muni,
                            "status": "rejected",
                        }
                    )
                    for r in (total, occupied, unoccupied):
                        r["status"], r["evidence_status"] = "rejected", "rejected"
                        r["rejection_reason"] = "occupancy_relation_failed"
    # cross-check byty occupied types vs total occupied
    byty_total = {}
    for row in census_tables["census_dwellings"]:
        if (
            row.get("source_id") == "sldb21_byty_obydlenost"
            and (row.get("dimension_codes") or {}).get("category") == "1"
        ):
            byty_total[row["municipality_code"]] = row
    byty_type_totals = {}
    for row in census_tables["census_dwellings"]:
        if (
            row.get("source_id") == "sldb21_byty_obydlenost_druhdomu"
            and (row.get("dimension_codes") or {}).get("building_type") == ""
        ):
            occupancy = (row.get("dimension_codes") or {}).get("occupancy", "")
            byty_type_totals[(row["municipality_code"], occupancy)] = row
    byty_all_totals = {
        (row["municipality_code"], (row.get("dimension_codes") or {}).get("category", "")): row
        for row in census_tables["census_dwellings"]
        if row.get("source_id") == "sldb21_byty_obydlenost"
    }
    for (muni, occ), row in byty_type_totals.items():
        expected_key = "1" if occ == "1" else ""
        expected = byty_all_totals.get((muni, expected_key))
        if expected is None:
            continue
        if (
            expected.get("value") is not None
            and row.get("value") is not None
            and row["value"] != expected["value"]
        ):
            issues.append(
                {
                    "check": "census_dwelling_type_total_mismatch",
                    "municipality_code": muni,
                    "total": expected["value"],
                    "type_sum": row["value"],
                    "status": "rejected",
                }
            )
            row["status"], row["evidence_status"] = "rejected", "rejected"
            row["rejection_reason"] = "cross_source_total_mismatch"
    # characteristic category sums vs independent denominators
    building_denominators = {}
    for row in census_tables["census_buildings"]:
        if (
            row.get("source_id") == "sldb21_domy_obydlen_druh"
            and (row.get("dimension_codes") or {}).get("occupancy") == "1"
        ):
            building_denominators[
                (
                    row["municipality_code"],
                    (row.get("dimension_codes") or {}).get("building_type", ""),
                )
            ] = row
    dwelling_denominators = {}
    for row in census_tables["census_dwellings"]:
        if (
            row.get("source_id") == "sldb21_byty_obydlenost_druhdomu"
            and (row.get("dimension_codes") or {}).get("occupancy") == "1"
        ):
            dwelling_denominators[
                (
                    row["municipality_code"],
                    (row.get("dimension_codes") or {}).get("building_type", ""),
                )
            ] = row
    for source_id in (
        "sldb21_obydomy_druh_vodovod",
        "sldb21_obydomy_druh_plyn",
        "sldb21_obydomy_druh_vytapeni",
        "sldb21_obydomy_druh_zdi",
        "sldb21_obydomy_druh_byty",
        "sldb21_obydomy_podlazi_druh",
        "sldb21_obydomy_druh_vytah",
        "sldb21_obydomy_druh_odpad",
        "sldb21_obydomy_druh_vlastnik",
    ):
        rows = [
            r
            for r in census_tables["census_housing_characteristics"]
            if r.get("source_id") == source_id
        ]
        groups = defaultdict(list)
        for row in rows:
            groups[
                (
                    row["municipality_code"],
                    (row.get("dimension_codes") or {}).get("building_type", ""),
                )
            ].append(row)
        for (muni, bt), group in groups.items():
            denominator = building_denominators.get((muni, bt))
            if denominator is None or not _row_accepted(denominator):
                continue
            overlap_codes = (
                {"51"}
                if source_id in {"sldb21_obydomy_druh_vodovod", "sldb21_obydomy_druh_plyn"}
                else set()
            )
            cats = [
                r
                for r in group
                if (r.get("dimension_codes") or {}).get("category", "")
                and (r.get("dimension_codes") or {}).get("category") not in overlap_codes
            ]
            if not cats:
                continue
            if any(r.get("status") == "rejected" for r in cats):
                continue
            if any(not _row_accepted(r) for r in cats):
                issues.append(
                    {
                        "check": "census_characteristic_incomplete",
                        "source_id": source_id,
                        "municipality_code": muni,
                        "building_type": bt,
                        "status": "limited",
                    }
                )
                for r in cats:
                    if r.get("status") != "rejected":
                        r["status"], r["evidence_status"] = "limited", "validated_with_limitations"
                continue
            total = sum(r["value"] for r in cats)
            if total != denominator["value"]:
                non_exhaustive = source_id in {
                    "sldb21_obydomy_druh_zdi",
                    "sldb21_obydomy_druh_byty",
                }
                issues.append(
                    {
                        "check": (
                            "census_characteristic_categories_not_exhaustive"
                            if non_exhaustive
                            else "census_characteristic_total_mismatch"
                        ),
                        "source_id": source_id,
                        "municipality_code": muni,
                        "building_type": bt,
                        "category_sum": total,
                        "denominator": denominator["value"],
                        "status": "limited" if non_exhaustive else "rejected",
                    }
                )
                for r in group:
                    r["status"], r["evidence_status"] = (
                        ("limited", "validated_with_limitations")
                        if non_exhaustive
                        else ("rejected", "rejected")
                    )
                    r["rejection_reason"] = (
                        "category_sum_does_not_cover_all_occupied_houses_in_source"
                        if non_exhaustive
                        else "category_sum_vs_occupied_denominator_mismatch"
                    )
    # cross-check age denominators against occupied stock totals
    for source_id, denominator_map, family in [
        ("sldb21_obydomy_druh_obdobi", building_denominators, "census_building_age"),
        ("sldb21_obybyty_obdobi_druhdomu", dwelling_denominators, "census_building_age"),
    ]:
        rows = [r for r in census_tables[family] if r.get("source_id") == source_id]
        for row in rows:
            if not _row_accepted(row):
                continue
            bt = (row.get("dimension_codes") or {}).get("building_type", "")
            denominator = denominator_map.get((row["municipality_code"], bt))
            if denominator is None or not _row_accepted(denominator):
                continue
            if row.get("denominator") is not None and row["denominator"] != denominator["value"]:
                issues.append(
                    {
                        "check": "census_age_denominator_mismatch",
                        "source_id": source_id,
                        "municipality_code": row["municipality_code"],
                        "building_type": bt,
                        "age_denominator": row["denominator"],
                        "occupied_denominator": denominator["value"],
                        "status": "rejected",
                    }
                )
                for r in rows:
                    if (
                        r["municipality_code"] == row["municipality_code"]
                        and (r.get("dimension_codes") or {}).get("building_type", "") == bt
                    ):
                        r["status"], r["evidence_status"] = "rejected", "rejected"
                        r["rejection_reason"] = "age_denominator_mismatch"

    # Build census metric values
    def find_row(family, source_id, muni, *, metric=None, indicator=None, dims=None):
        for row in census_tables[family]:
            if row.get("source_id") != source_id or row["municipality_code"] != muni:
                continue
            if metric is not None and row.get("metric") != metric:
                continue
            if indicator is not None and row.get("indicator") != indicator:
                continue
            if dims is not None:
                codes = row.get("dimension_codes") or {}
                if any(codes.get(k) != v for k, v in dims.items()):
                    continue
            return row
        return None

    def val(row):
        if row is None:
            return None, "unavailable", "missing"
        if not _row_accepted(row):
            return (
                None,
                row.get("status", "rejected"),
                row.get("rejection_reason") or row.get("status"),
            )
        status = "limited" if _row_limited(row) else "verified"
        return row.get("value"), status, row.get("rejection_reason")

    def add_metric(target, key, value, status, unit, definition, source_ids, denominator=None):
        target[key] = {
            "value": value,
            "status": status,
            "unit": unit,
            "definition": definition,
            "source_ids": source_ids,
            "denominator": denominator,
            "reference_date": "2021-03-26",
        }

    metric_values = {}
    for muni in census_codes:
        mv = {}
        dw_total = val(
            find_row("census_dwellings", "sldb21_byty_obydlenost", muni, dims={"category": ""})
        )
        dw_occ = val(
            find_row("census_dwellings", "sldb21_byty_obydlenost", muni, dims={"category": "1"})
        )
        dw_unocc = val(
            find_row("census_dwellings", "sldb21_byty_obydlenost", muni, dims={"category": "52"})
        )
        add_metric(
            mv,
            "dwellings_total",
            dw_total[0],
            dw_total[1],
            "dwellings",
            "Total dwellings at 2021-03-26",
            ["sldb21_byty_obydlenost"],
        )
        add_metric(
            mv,
            "dwellings_occupied",
            dw_occ[0],
            dw_occ[1],
            "dwellings",
            "Usually occupied dwellings at 2021-03-26",
            ["sldb21_byty_obydlenost"],
        )
        add_metric(
            mv,
            "dwellings_unoccupied",
            dw_unocc[0],
            dw_unocc[1],
            "dwellings",
            "Usually unoccupied dwellings at 2021-03-26; not immediately available housing",
            ["sldb21_byty_obydlenost"],
        )
        if dw_total[0] is not None and dw_occ[0] is not None and dw_total[0] > 0:
            status = "verified" if dw_total[1] == dw_occ[1] == "verified" else "limited"
            add_metric(
                mv,
                "occupancy_rate_pct",
                dw_occ[0] * 100 / dw_total[0],
                status,
                "percent",
                "100 * usually occupied / total dwellings",
                ["sldb21_byty_obydlenost"],
            )
            add_metric(
                mv,
                "unoccupied_share_pct",
                dw_unocc[0] * 100 / dw_total[0] if dw_unocc[0] is not None else None,
                status,
                "percent",
                "100 * usually unoccupied / total dwellings",
                ["sldb21_byty_obydlenost"],
            )
        pop_census = pop2021.get(muni)
        if pop_census:
            if dw_total[0] is not None:
                add_metric(
                    mv,
                    "dwellings_per_1000_census",
                    dw_total[0] * 1000 / pop_census,
                    "verified" if dw_total[1] == "verified" else "limited",
                    "dwellings per 1,000 inhabitants",
                    "Total Census 2021 dwellings per 1,000 usual-residence population at 2021-03-26",
                    ["sldb21_byty_obydlenost", "csu_census_history_rso06"],
                )
            if dw_occ[0] is not None:
                add_metric(
                    mv,
                    "occupied_dwellings_per_1000_census",
                    dw_occ[0] * 1000 / pop_census,
                    "verified" if dw_occ[1] == "verified" else "limited",
                    "occupied dwellings per 1,000 inhabitants",
                    "Usually occupied Census 2021 dwellings per 1,000 usual-residence population",
                    ["sldb21_byty_obydlenost", "csu_census_history_rso06"],
                )
        h_total = val(
            find_row(
                "census_buildings",
                "sldb21_domy_obydlen_druh",
                muni,
                dims={"occupancy": "", "building_type": ""},
            )
        )
        h_occ = val(
            find_row(
                "census_buildings",
                "sldb21_domy_obydlen_druh",
                muni,
                dims={"occupancy": "1", "building_type": ""},
            )
        )
        h_unocc = val(
            find_row(
                "census_buildings",
                "sldb21_domy_obydlen_druh",
                muni,
                dims={"occupancy": "52", "building_type": ""},
            )
        )
        add_metric(
            mv,
            "houses_total",
            h_total[0],
            h_total[1],
            "houses",
            "Total houses at 2021-03-26",
            ["sldb21_domy_obydlen_druh"],
        )
        add_metric(
            mv,
            "houses_occupied",
            h_occ[0],
            h_occ[1],
            "houses",
            "Usually occupied houses at 2021-03-26",
            ["sldb21_domy_obydlen_druh"],
        )
        add_metric(
            mv,
            "houses_unoccupied",
            h_unocc[0],
            h_unocc[1],
            "houses",
            "Usually unoccupied houses at 2021-03-26",
            ["sldb21_domy_obydlen_druh"],
        )
        if h_total[0] is not None and h_occ[0] is not None and h_total[0] > 0:
            add_metric(
                mv,
                "house_occupancy_rate_pct",
                h_occ[0] * 100 / h_total[0],
                "verified" if h_total[1] == h_occ[1] == "verified" else "limited",
                "percent",
                "100 * usually occupied houses / total houses",
                ["sldb21_domy_obydlen_druh"],
            )
        age = val(
            find_row("census_building_age", "sldb21_obydomy_stari", muni, metric="mean_house_age")
        )
        add_metric(
            mv,
            "mean_house_age_years",
            age[0],
            age[1],
            "years",
            "Mean age of houses at 2021-03-26; not technical condition",
            ["sldb21_obydomy_stari"],
        )
        hh_total = val(
            find_row(
                "census_households",
                "sldb21_domacnosti_clenu_typ",
                muni,
                dims={"household_type": "", "household_size": ""},
            )
        )
        add_metric(
            mv,
            "households_total",
            hh_total[0],
            hh_total[1],
            "households",
            "Housekeeping households at 2021-03-26",
            ["sldb21_domacnosti_clenu_typ"],
        )
        # mean row has indicator mean_household_members
        hh_mean_row = find_row(
            "census_households",
            "sldb21_pocty_clenu_typ",
            muni,
            indicator="mean_household_members",
            dims={"household_type": "", "household_size": ""},
        )
        hh_mean_val = val(hh_mean_row)
        if hh_mean_val[0] is None:
            # find any mean row total fallback
            for row in census_tables["census_households"]:
                if (
                    row.get("source_id") == "sldb21_pocty_clenu_typ"
                    and row["municipality_code"] == muni
                    and row.get("indicator") == "mean_household_members"
                ):
                    hh_mean_val = val(row)
                    if hh_mean_val[0] is not None:
                        break
        add_metric(
            mv,
            "mean_household_size",
            hh_mean_val[0],
            hh_mean_val[1],
            "members per household",
            "Mean members per housekeeping household at 2021-03-26",
            ["sldb21_pocty_clenu_typ"],
        )
        if hh_total[0] is not None and dw_occ[0] is not None and dw_occ[0] > 0:
            add_metric(
                mv,
                "households_per_occupied_dwelling",
                hh_total[0] / dw_occ[0],
                "derived",
                "households per occupied dwelling",
                "Housekeeping households / usually occupied dwellings at 2021-03-26",
                ["sldb21_domacnosti_clenu_typ", "sldb21_byty_obydlenost"],
            )
        hh_type14_0 = val(
            find_row(
                "census_households",
                "sldb21_domacnosti_typ_deti",
                muni,
                dims={"household_type": "14", "dependent_children": "0"},
            )
        )
        if hh_total[0] is not None and hh_total[0] > 0 and hh_type14_0[0] is not None:
            add_metric(
                mv,
                "household_one_complete_family_no_dependent_children_share_pct",
                hh_type14_0[0] * 100 / hh_total[0],
                "verified"
                if hh_total[1] == "verified" and hh_type14_0[1] == "verified"
                else "limited",
                "percent of households",
                "One complete family household without dependent children / all housekeeping households at 2021-03-26",
                ["sldb21_domacnosti_typ_deti", "sldb21_domacnosti_clenu_typ"],
                denominator=hh_total[0],
            )
        residents_mean = val(
            find_row(
                "census_housing_characteristics",
                "sldb21_byty_osoby",
                muni,
                metric="mean_residents_per_occupied_dwelling",
            )
        )
        add_metric(
            mv,
            "mean_residents_per_occupied_dwelling",
            residents_mean[0],
            residents_mean[1] if residents_mean[0] is not None else "unavailable",
            "persons per occupied dwelling",
            "Mean residents per occupied dwelling at 2021-03-26",
            ["sldb21_byty_osoby"],
        )
        # age period shares for occupied buildings (total)
        age_total_rows = [
            r
            for r in census_tables["census_building_age"]
            if r.get("source_id") == "sldb21_obydomy_druh_obdobi"
            and r["municipality_code"] == muni
            and (r.get("dimension_codes") or {}).get("building_type") == ""
        ]
        denominator = next(
            (r.get("denominator") for r in age_total_rows if r.get("denominator")), None
        )
        for period_code, label in housing_sources.CENSUS_2021_PERIODS.items():
            if period_code == "99":
                continue
            row = next(
                (
                    r
                    for r in age_total_rows
                    if (r.get("dimension_codes") or {}).get("period") == period_code
                ),
                None,
            )
            value, status, _ = val(row)
            age_keys = {
                "1919 a dříve": "age_pre_1919_share_pct",
                "1920-1945": "age_1920_1945_share_pct",
                "1946-1970": "age_1946_1970_share_pct",
                "1971-1980": "age_1971_1980_share_pct",
                "1981-1990": "age_1981_1990_share_pct",
                "1991-2000": "age_1991_2000_share_pct",
                "2001-2010": "age_2001_2010_share_pct",
                "2011-2015": "age_2011_2015_share_pct",
                "2016 a později": "age_2016_plus_share_pct",
            }
            key = age_keys[label]
            if value is not None and denominator:
                add_metric(
                    mv,
                    key,
                    value * 100 / denominator,
                    "verified" if status == "verified" else "limited",
                    "percent",
                    f"Share of occupied houses by construction/reconstruction period {label} at 2021-03-26",
                    ["sldb21_obydomy_druh_obdobi"],
                    denominator=denominator,
                )

        # technical / tenure / ownership / building character shares
        def share_from(
            source_id,
            family,
            target_key,
            categories,
            denominator_row,
            unit,
            definition,
            *,
            metric_filter=None,
            btype="",
        ):
            rows = [
                r
                for r in census_tables[family]
                if r.get("source_id") == source_id
                and r["municipality_code"] == muni
                and (r.get("dimension_codes") or {}).get("building_type", "") == btype
                and (metric_filter is None or r.get("metric") == metric_filter)
            ]
            if not rows:
                return
            selected = []
            for r in rows:
                label = str((r.get("dimensions") or {}).get("category", ""))
                if label in categories:
                    selected.append(r)
            if not selected:
                return
            if denominator_row is None or not _row_accepted(denominator_row):
                denominator_row = (
                    building_denominators.get((muni, btype))
                    if family in {"census_buildings", "census_housing_characteristics"}
                    and source_id.startswith("sldb21_obydomy")
                    else denominator_row
                )
            denom_val, denom_status, _ = val(denominator_row)
            if denom_val is None or denom_val <= 0:
                return
            source_ids = [source_id]
            if denominator_row is not None:
                denom_source = denominator_row.get("source_id")
                if denom_source and denom_source not in source_ids:
                    source_ids.append(denom_source)
            vals = [val(r) for r in selected]
            if any(v[0] is None for v in vals):
                add_metric(
                    mv,
                    target_key,
                    None,
                    "limited" if any(v[1] == "rejected" for v in vals) else "unavailable",
                    unit,
                    definition,
                    source_ids,
                    denominator=denom_val,
                )
                return
            status = (
                "verified"
                if denom_status == "verified" and all(v[1] == "verified" for v in vals)
                else "limited"
            )
            add_metric(
                mv,
                target_key,
                sum(v[0] for v in vals) * 100 / denom_val,
                status,
                unit,
                definition,
                source_ids,
                denominator=denom_val,
            )

        share_from(
            "sldb21_byty_uzivani",
            "census_housing_characteristics",
            "dwelling_owner_house_share_pct",
            {"ve vlastním domě"},
            find_row(
                "census_housing_characteristics", "sldb21_byty_uzivani", muni, dims={"category": ""}
            ),
            "percent of occupied dwellings",
            "Occupied dwellings in own house / all occupied dwellings",
            metric_filter="dwelling_legal_reason_of_use",
        )
        share_from(
            "sldb21_byty_uzivani",
            "census_housing_characteristics",
            "dwelling_personal_ownership_share_pct",
            {"v osobním vlastnictví"},
            find_row(
                "census_housing_characteristics", "sldb21_byty_uzivani", muni, dims={"category": ""}
            ),
            "percent of occupied dwellings",
            "Occupied dwellings in personal ownership / all occupied dwellings",
            metric_filter="dwelling_legal_reason_of_use",
        )
        share_from(
            "sldb21_byty_uzivani",
            "census_housing_characteristics",
            "dwelling_rental_share_pct",
            {"nájemní/pronajatý"},
            find_row(
                "census_housing_characteristics", "sldb21_byty_uzivani", muni, dims={"category": ""}
            ),
            "percent of occupied dwellings",
            "Rented occupied dwellings / all occupied dwellings",
            metric_filter="dwelling_legal_reason_of_use",
        )
        share_from(
            "sldb21_obydomy_druh_vlastnik",
            "census_buildings",
            "building_private_owner_share_pct",
            {"Fyzická osoba"},
            find_row(
                "census_buildings",
                "sldb21_obydomy_druh_vlastnik",
                muni,
                dims={"building_type": "", "category": ""},
            )
            or find_row(
                "census_buildings", "sldb21_obydomy_druh_vlastnik", muni, dims={"category": ""}
            ),
            "percent of occupied buildings",
            "Occupied houses owned by natural persons / all occupied houses",
            metric_filter="building_ownership",
        )
        share_from(
            "sldb21_byty_vodovod",
            "census_housing_characteristics",
            "dwelling_public_water_share_pct",
            {"V bytě - pouze z veřejné sítě"},
            find_row(
                "census_housing_characteristics", "sldb21_byty_vodovod", muni, dims={"category": ""}
            ),
            "percent of occupied dwellings",
            "Dwellings with water supply only from public network / all occupied dwellings",
            metric_filter="dwelling_water_supply",
        )
        share_from(
            "sldb21_byty_plyn",
            "census_housing_characteristics",
            "dwelling_public_gas_share_pct",
            {"Z veřejné sítě"},
            find_row(
                "census_housing_characteristics", "sldb21_byty_plyn", muni, dims={"category": ""}
            ),
            "percent of occupied dwellings",
            "Dwellings with gas from public network / all occupied dwellings",
            metric_filter="dwelling_gas_supply",
        )
        share_from(
            "sldb21_byty_vytapeni",
            "census_housing_characteristics",
            "dwelling_central_heating_share_pct",
            {"Ústřední dálkové", "Ústřední domovní"},
            find_row(
                "census_housing_characteristics",
                "sldb21_byty_vytapeni",
                muni,
                dims={"category": ""},
            ),
            "percent of occupied dwellings",
            "Dwellings with central heating (district or building) / all occupied dwellings",
            metric_filter="dwelling_heating_method",
        )
        share_from(
            "sldb21_byty_energie",
            "census_housing_characteristics",
            "dwelling_natural_gas_energy_share_pct",
            {"Zemní plyn"},
            find_row(
                "census_housing_characteristics", "sldb21_byty_energie", muni, dims={"category": ""}
            ),
            "percent of occupied dwellings",
            "Dwellings with natural gas as primary heating energy / all occupied dwellings",
            metric_filter="dwelling_primary_energy",
        )
        share_from(
            "sldb21_obydomy_druh_zdi",
            "census_housing_characteristics",
            "building_brick_wall_share_pct",
            {"Kámen, cihly, tvárnice"},
            find_row(
                "census_housing_characteristics",
                "sldb21_obydomy_druh_zdi",
                muni,
                dims={"building_type": "", "category": ""},
            )
            or find_row(
                "census_housing_characteristics",
                "sldb21_obydomy_druh_zdi",
                muni,
                dims={"category": ""},
            ),
            "percent of occupied buildings",
            "Occupied buildings with stone/bricks/blocks walls / all occupied buildings",
            metric_filter="building_wall_material",
        )
        share_from(
            "sldb21_obydomy_druh_vytah",
            "census_housing_characteristics",
            "apartment_building_elevator_share_pct",
            {"s výtahem"},
            find_row(
                "census_housing_characteristics",
                "sldb21_obydomy_druh_vytah",
                muni,
                dims={"building_type": "4", "category": ""},
            ),
            "percent of occupied apartment buildings",
            "Occupied apartment buildings with elevator / all occupied apartment buildings",
            metric_filter="building_elevator",
        )
        share_from(
            "sldb21_obydomy_druh_odpad",
            "census_housing_characteristics",
            "building_sewer_network_share_pct",
            {"Kanalizační síť"},
            find_row(
                "census_housing_characteristics",
                "sldb21_obydomy_druh_odpad",
                muni,
                dims={"building_type": "", "category": ""},
            )
            or find_row(
                "census_housing_characteristics",
                "sldb21_obydomy_druh_odpad",
                muni,
                dims={"category": ""},
            ),
            "percent of occupied buildings",
            "Occupied buildings connected to sewer network / all occupied buildings",
            metric_filter="building_wastewater_connection",
        )
        share_from(
            "sldb21_obybyty_odpad_druhdomu",
            "census_housing_characteristics",
            "dwelling_sewer_network_share_pct",
            {"Kanalizační síť"},
            find_row(
                "census_housing_characteristics",
                "sldb21_obybyty_odpad_druhdomu",
                muni,
                dims={"building_type": "", "category": ""},
            ),
            "percent of occupied dwellings",
            "Occupied dwellings connected to sewer network / all occupied dwellings",
            metric_filter="dwelling_sewerage_connection",
        )
        metric_values[muni] = mv
    # 2025 BVZ completions and overlap check
    bvz_by_code = {}
    path2025 = housing_paths.get("csu_bvz_completions_2025")
    if path2025 is not None:
        try:
            bvz_rows, found = housing_sources.load_2025_completions(path2025, set(annual_codes))
            issues.extend(found)
            for row in bvz_rows:
                bvz_by_code.setdefault(row["municipality_code"], {})[row["year"]] = row
            for muni in annual_codes:
                mismatches = []
                for year_value in range(2010, min(2024, last) + 1):
                    bvz = bvz_by_code.get(muni, {}).get(year_value)
                    mos = panel.get((muni, year_value), {})
                    if (
                        bvz
                        and bvz.get("status") not in {"rejected", "unavailable"}
                        and bvz.get("completed_dwellings") is not None
                        and mos.get("completed_dwellings") is not None
                        and bvz["completed_dwellings"] != mos["completed_dwellings"]
                    ):
                        mismatches.append(
                            {
                                "year": year_value,
                                "bvz": bvz["completed_dwellings"],
                                "mos": mos["completed_dwellings"],
                            }
                        )
                if mismatches:
                    issues.append(
                        {
                            "check": "completions_2025_overlap_mismatch",
                            "municipality_code": muni,
                            "mismatches": mismatches,
                            "status": "limited",
                            "reason": "historical_overlap_discrepancy_disclosed_2025_held_separately",
                        }
                    )
                    if 2025 in bvz_by_code.get(muni, {}):
                        bvz_by_code[muni][2025]["status"] = "limited"
                        bvz_by_code[muni][2025]["rejection_reason"] = (
                            "source_overlap_mismatch_with_mos_disclosed"
                        )
        except (ValueError, OSError) as error:
            issues.append(
                {
                    "check": "completions_2025_source_failed",
                    "status": "rejected",
                    "reason": error.__class__.__name__,
                }
            )
    # annual construction rows
    annual_rows, annual_by_code = [], {c: {} for c in annual_codes}
    for year in range(first, last + 1):
        for muni in annual_codes:
            row = panel.get((muni, year))
            if row is not None:
                item = _annual_row(row)
                item["source_id"] = (
                    f"mos_{year}"
                    if item["completed_dwellings"] is not None
                    or not (item["completion_status"] == "unavailable")
                    else ""
                )
            else:
                item = {
                    "municipality_code": muni,
                    "year": year,
                    "status": "unavailable",
                    "completion_status": "unavailable",
                    "intensity_status": "unavailable",
                    "population_status": "unavailable",
                    "migration_status": "unavailable",
                    "reason": "demographic_panel_row_missing",
                    "source_id": "",
                }
            if year == 2025 and muni in bvz_by_code and 2025 in bvz_by_code[muni]:
                bvz = bvz_by_code[muni][2025]
                if (
                    bvz.get("status") not in {"rejected", "unavailable"}
                    and bvz.get("completed_dwellings") is not None
                ):
                    exposure = item.get("population_exposure")
                    total_2025 = bvz["completed_dwellings"]
                    intensity = total_2025 * 1000 / exposure if exposure and exposure > 0 else None
                    item.update(
                        {
                            "completed_dwellings": total_2025,
                            "completed_dwellings_family": None,
                            "completed_dwellings_apartment": None,
                            "completed_dwellings_other": None,
                            "dwellings_per_1000": intensity,
                            "completion_status": "limited",
                            "intensity_status": "derived_with_limitations"
                            if intensity is not None
                            else "unavailable",
                            "status": "limited",
                            "housing_method_break": True,
                            "reason": "methodology_break_2025_bvz_ruian",
                            "source_id": "csu_bvz_completions_2025",
                        }
                    )
                elif bvz.get("status") == "rejected":
                    item["completed_dwellings"] = None
                    item["dwellings_per_1000"] = None
                    item["completion_status"] = "rejected"
                    item["intensity_status"] = "rejected"
                    item["status"] = "rejected"
                    item["reason"] = bvz.get("rejection_reason") or "completions_2025_rejected"
                    item["source_id"] = "csu_bvz_completions_2025"
            annual_rows.append(item)
            annual_by_code[muni][year] = item
    # construction periods
    period_rows = []
    for start, end in periods:
        for muni in annual_codes:
            period_annual = [annual_by_code[muni].get(y) for y in range(start, end + 1)]
            missing_years = [y for y, r in zip(range(start, end + 1), period_annual) if r is None]
            completion_statuses = [
                r.get("completion_status", "unavailable") for r in period_annual if r
            ]
            exposure_statuses = [
                r.get("population_exposure_status", "unavailable") for r in period_annual if r
            ]
            population_statuses = [
                r.get("population_status", "unavailable") for r in period_annual if r
            ]
            migration_statuses = [
                r.get("migration_status", "unavailable") for r in period_annual if r
            ]
            method_break = any(r.get("housing_method_break") for r in period_annual if r)
            territorial_break = any(r.get("territorial_break") for r in period_annual if r)
            reason_parts = []
            if missing_years:
                completion_component_status = "unavailable"
                reason_parts.append("period_rows_missing")
            elif any(s == "rejected" for s in completion_statuses):
                completion_component_status = "rejected"
                reason_parts.append("rejected_year")
            elif method_break:
                completion_component_status = "incomparable_method_break"
                reason_parts.append("housing_method_break_in_period")
            elif any(s == "unavailable" for s in completion_statuses):
                completion_component_status = "unavailable"
                reason_parts.append("completion_unavailable_year")
            elif any(s == "limited" for s in completion_statuses) or territorial_break:
                completion_component_status = "limited"
            else:
                completion_component_status = "verified"
            rejected_chains = []
            if any(s == "rejected" for s in population_statuses):
                rejected_chains.append("population")
            if any(s == "rejected" for s in exposure_statuses):
                rejected_chains.append("population_exposure")
            if any(s == "rejected" for s in migration_statuses):
                rejected_chains.append("migration")
            if missing_years:
                status = "unavailable"
            elif completion_component_status == "rejected":
                status = "rejected"
            elif rejected_chains:
                status = "rejected"
                reason_parts.extend(f"{chain}_rejected" for chain in rejected_chains)
            elif completion_component_status == "incomparable_method_break":
                status = "incomparable_method_break"
            elif completion_component_status == "unavailable":
                status = "unavailable"
            elif completion_component_status == "limited":
                status = "limited"
            else:
                status = "verified"
            totals = [r.get("completed_dwellings") for r in period_annual if r]
            completion_usable = completion_component_status in {"verified", "limited"}
            components_ok = (
                all(
                    r.get("completed_dwellings_family") is not None
                    and r.get("completed_dwellings_apartment") is not None
                    for r in period_annual
                    if r
                )
                and not missing_years
            )
            components_available = (
                components_ok
                and completion_usable
                and not method_break
                and not any(s in {"rejected", "unavailable"} for s in completion_statuses)
            )
            total = (
                float(sum(totals))
                if completion_usable and not missing_years and all(v is not None for v in totals)
                else None
            )
            family = (
                float(sum(r["completed_dwellings_family"] for r in period_annual if r))
                if components_available
                else None
            )
            apartment = (
                float(sum(r["completed_dwellings_apartment"] for r in period_annual if r))
                if components_available
                else None
            )
            if total is not None and not components_available:
                if completion_component_status == "verified":
                    completion_component_status = "limited"
                    reason_parts.append("building_type_components_unavailable")
                if status == "verified":
                    status = "limited"
            exposures = [r.get("population_exposure") for r in period_annual if r]
            if any(s == "rejected" for s in exposure_statuses):
                period_exposure_status = "rejected"
                reason_parts.append("population_exposure_rejected")
            elif (
                missing_years
                or len(period_annual) != end - start + 1
                or any(s == "unavailable" for s in exposure_statuses)
                or None in exposures
                or any(not (value and value > 0) for value in exposures)
            ):
                period_exposure_status = "unavailable"
                reason_parts.append("population_exposure_unavailable")
            elif territorial_break or any(s == "limited" for s in exposure_statuses):
                period_exposure_status = "limited"
            else:
                period_exposure_status = "verified"
            exposure = (
                float(sum(exposures)) if period_exposure_status in {"verified", "limited"} else None
            )
            if period_exposure_status == "rejected":
                status = "rejected"
            elif (
                period_exposure_status == "unavailable"
                and total is not None
                and status == "verified"
            ):
                status = "limited"
            if territorial_break and status == "verified":
                status = "limited"
                reason_parts.append("territorial_break_in_period")
            if (
                completion_component_status in {"verified", "limited"}
                and total is not None
                and exposure is not None
                and exposure > 0
            ):
                intensity = total * 1000 / exposure
                intensity_status = (
                    "limited"
                    if completion_component_status == "limited"
                    or period_exposure_status == "limited"
                    else "verified"
                )
            else:
                intensity = None
                if (
                    completion_component_status == "rejected"
                    or period_exposure_status == "rejected"
                    or status == "rejected"
                ):
                    intensity_status = "rejected"
                else:
                    intensity_status = "unavailable"
            opening_row = panel.get((muni, start - 1), {})
            closing_row = panel.get((muni, end), {})
            opening_rejected = "population" in set(
                opening_row.get("_reconciliation_rejections") or ()
            )
            closing_rejected = "population" in set(
                closing_row.get("_reconciliation_rejections") or ()
            )
            opening = None if opening_rejected else opening_row.get("population")
            closing = None if closing_rejected else closing_row.get("population")
            if opening_rejected or closing_rejected:
                pop_change = None
                population_change_status = "rejected"
                reason_parts.append("population_change_rejected")
            elif closing is None or opening is None:
                pop_change = None
                population_change_status = "unavailable"
                reason_parts.append("opening_or_closing_population_unavailable")
            else:
                pop_change = closing - opening
                population_change_status = (
                    "limited"
                    if opening_row.get("territorial_break") or closing_row.get("territorial_break")
                    else "verified"
                )
            if any(s == "rejected" for s in migration_statuses):
                net_mig = None
                period_migration_status = "rejected"
                reason_parts.append("migration_rejected")
            elif (
                missing_years
                or len(period_annual) != end - start + 1
                or any(s == "unavailable" for s in migration_statuses)
                or any(r.get("net_migration") is None for r in period_annual if r)
            ):
                net_mig = None
                period_migration_status = "unavailable"
            else:
                net_mig = float(sum(r["net_migration"] for r in period_annual if r))
                period_migration_status = (
                    "limited"
                    if territorial_break or any(s == "limited" for s in migration_statuses)
                    else "verified"
                )
            period_rows.append(
                {
                    "municipality_code": muni,
                    "period_start": start,
                    "period_end": end,
                    "years": end - start + 1,
                    "completed_dwellings": total,
                    "completed_dwellings_family": family,
                    "completed_dwellings_apartment": apartment,
                    "population_exposure": exposure,
                    "dwellings_per_1000": intensity,
                    "population_change": pop_change,
                    "net_migration": net_mig,
                    "status": status,
                    "completion_status": completion_component_status,
                    "population_exposure_status": period_exposure_status,
                    "intensity_status": intensity_status,
                    "population_change_status": population_change_status,
                    "migration_status": period_migration_status,
                    "reason": ";".join(dict.fromkeys(reason_parts)),
                    "housing_method_break": method_break,
                    "territorial_break": territorial_break,
                    "missing_years": ";".join(str(y) for y in missing_years),
                }
            )
    # associations restricted to requested valid range
    assoc_rows = []
    panel_for_lag = {}
    for year_value in range(first, last + 1):
        item = annual_by_code.get(code, {}).get(year_value)
        if (
            not item
            or item.get("completion_status") not in {"verified", "limited"}
            or item.get("completed_dwellings") is None
        ):
            continue
        if item.get("population_status") not in {"verified", "limited"} or item.get(
            "population_exposure_status"
        ) not in {"verified", "limited"}:
            continue
        if item.get("housing_method_break") or not item.get("population_midyear"):
            continue
        panel_for_lag[(code, year_value)] = {
            "population_midyear": item.get("population_midyear"),
            "completed_dwellings": item.get("completed_dwellings"),
            "territorial_break": bool(item.get("territorial_break")),
            "housing_method_break": bool(item.get("housing_method_break")),
        }
    moves = {}
    for year_value in range(first, last + 1):
        row = annual_by_code.get(code, {}).get(year_value, {})
        if (
            row.get("migration_status") in {"verified", "limited"}
            and row.get("immigration") is not None
            and row.get("emigration") is not None
        ):
            moves[(code, year_value, "total", "combined")] = {
                "arrivals": row["immigration"],
                "departures": row["emigration"],
                "net": row["immigration"] - row["emigration"],
            }
    if moves and panel_for_lag:
        from municipal_framework.housing_history import lag_associations

        assoc_rows = [
            item
            for item in lag_associations(
                [code], panel_for_lag, moves, first_year=first, last_year=last
            )
            if item["scope"] == "combined"
        ]
    # peer membership & zero cohort handling
    membership_rows = finance_peers.peer_member_rows(
        selection, population_table, directory, code, first, last
    )
    census_peer_rows = [
        {
            "cohort": "census_2021",
            "municipality_code": peer_code,
            "municipality": directory.get(peer_code, {}).get("name"),
            "district": directory.get(peer_code, {}).get("district"),
            "orp_name": directory.get(peer_code, {}).get("orp_name"),
            "population_2021": pop2021.get(peer_code),
            "selection_mode": census_selection["mode"],
            "band_source": census_selection.get("band_source"),
        }
        for peer_code in census_selection.get("peer_codes", [])
    ]
    # peer comparisons annual
    peer_comparison = []
    cohorts = selection["cohorts"] or {
        "none": {year_value: set() for year_value in range(first, last + 1)}
    }
    annual_metrics = [
        (
            "completed_dwellings",
            "dwellings per year",
            "completion_status",
            "Published annual completed dwellings (MOS through 2024; BVZ 2025 separately)",
        ),
        (
            "dwellings_per_1000",
            "dwellings per 1,000 inhabitants per year",
            "intensity_status",
            "1000 * completed dwellings / population exposure; derived indicator",
        ),
        (
            "migration_per_1000",
            "net migration per 1,000 inhabitants",
            "migration_per_1000_status",
            "Net migration per 1,000 inhabitants using demographic exposure",
        ),
        (
            "population_change",
            "persons",
            "population_status",
            "Closing population difference against previous year",
        ),
        (
            "population_growth_pct",
            "percent",
            "population_status",
            "100 * population change / opening population",
        ),
    ]
    for year_value in range(first, last + 1):
        for cohort, by_year in cohorts.items():
            members = sorted(by_year.get(year_value, set())) if cohort != "none" else []
            for metric, unit, status_field, definition in annual_metrics:
                values = {}
                for c in [code, *members]:
                    row = annual_by_code.get(c, {}).get(year_value, {})
                    metric_status = row.get(status_field, "unavailable")
                    if metric_status in {"derived_with_limitations", "derived"}:
                        metric_status = (
                            "limited" if metric_status == "derived_with_limitations" else "derived"
                        )
                    val_raw = row.get(metric)
                    if metric_status == "rejected":
                        values[c] = {
                            "value": None,
                            "status": "rejected",
                            "reason": row.get("reason"),
                        }
                    elif val_raw is None:
                        values[c] = {
                            "value": None,
                            "status": "unavailable",
                            "reason": row.get("reason"),
                        }
                    else:
                        values[c] = {
                            "value": val_raw,
                            "status": metric_status,
                            "reason": row.get("reason"),
                        }
                peer_comparison.append(
                    _comparison_rows(
                        "annual",
                        year_value,
                        cohort,
                        members,
                        values,
                        metric,
                        unit,
                        definition,
                        code,
                    )
                )
    # peer comparisons census normalized metrics
    all_metrics = sorted({key for mv in metric_values.values() for key in mv})
    for metric in all_metrics:
        values = {}
        unit = definition = None
        for c in census_codes:
            item = metric_values.get(c, {}).get(metric)
            if item is None:
                values[c] = {
                    "value": None,
                    "status": "unavailable",
                    "reason": "metric_not_available",
                }
            else:
                unit = item["unit"]
                definition = item["definition"]
                values[c] = {
                    "value": item["value"],
                    "status": item["status"],
                    "reason": "validation_failed"
                    if item["status"] in {"rejected", "limited"}
                    else None,
                }
        if any(values[c]["value"] is not None for c in census_members):
            peer_comparison.append(
                _comparison_rows(
                    "census_2021",
                    2021,
                    "census_2021",
                    census_members,
                    values,
                    metric,
                    unit or "",
                    definition or "",
                    code,
                )
            )
    # peer validation including annual and census rejection rows
    peer_validation = []
    for year_value in range(first, last + 1):
        for muni in annual_codes:
            row = annual_by_code.get(muni, {}).get(year_value, {})
            peer_validation.append(
                {
                    "level": "annual",
                    "year": year_value,
                    "municipality_code": muni,
                    "population_exposure": row.get("population_exposure"),
                    "population_reference_date": f"{year_value}-12-31",
                    "status": row.get("status"),
                    "reason": row.get("reason"),
                    "focus": muni == code,
                    "cohorts": ";".join(
                        cohort
                        for cohort, by_year in cohorts.items()
                        if muni in by_year.get(year_value, set())
                    ),
                }
            )
    for muni in census_members:
        rejected = [
            r
            for r in sum(census_tables.values(), [])
            if r["municipality_code"] == muni and r.get("status") == "rejected"
        ]
        limited = [
            r
            for r in sum(census_tables.values(), [])
            if r["municipality_code"] == muni and r.get("status") == "limited"
        ]
        peer_validation.append(
            {
                "level": "census_2021",
                "year": 2021,
                "municipality_code": muni,
                "population_exposure": pop2021.get(muni),
                "population_reference_date": "2021-03-26",
                "status": "validated"
                if not rejected and not limited
                else ("rejected" if rejected else "validated_with_limitations"),
                "reason": f"rejected_records={len(rejected)};limited_records={len(limited)}",
                "focus": muni == code,
                "cohorts": "census_2021",
            }
        )
        for record in rejected:
            peer_validation.append(
                {
                    "level": "census_2021",
                    "year": record.get("census_year", 2021),
                    "municipality_code": muni,
                    "population_exposure": pop2021.get(muni),
                    "population_reference_date": record.get("reference_date"),
                    "status": "rejected",
                    "reason": record.get("rejection_reason") or "census_observation_rejected",
                    "source_id": record.get("source_id"),
                    "source_record": record.get("source_record"),
                    "metric": record.get("metric"),
                    "focus": muni == code,
                    "cohorts": "census_2021",
                }
            )
    # Historical comparisons including compatible 2011-2021 and limited detailed 2011/2021.
    comparisons = []
    for muni in census_codes:
        for indicator in ("population", "houses"):
            vals = {
                row["census_year"]: row
                for row in historical_rows
                if row["municipality_code"] == muni
                and row["indicator"] == indicator
                and row["status"] not in {"rejected", "unavailable"}
            }
            for a, b in ((2001, 2011), (2011, 2021)):
                va, vb = vals.get(a), vals.get(b)
                compatible = a == 2011 and b == 2021
                if indicator == "houses" and (a, b) == (2001, 2011):
                    compatible = False  # boundary/concept not fully verified
                missing = va is None or vb is None
                change = (vb["value"] - va["value"]) if compatible and not missing else None
                if missing:
                    compatibility_status = "missing_observation"
                elif not compatible:
                    compatibility_status = (
                        "incompatible_registered_vs_usual_residence_or_unverified_definition"
                    )
                elif indicator == "population":
                    compatibility_status = "compatible_usual_residence_2011_2021"
                else:
                    compatibility_status = "compatible_with_census_house_definition_limitation"
                source_ids = ["csu_census_history_rso06"]
                comparisons.append(
                    {
                        "municipality_code": muni,
                        "indicator": indicator,
                        "opening_census_year": a,
                        "closing_census_year": b,
                        "opening_value": va["value"] if va else None,
                        "closing_value": vb["value"] if vb else None,
                        "change": change,
                        "calculated": change is not None,
                        "compatibility_status": compatibility_status,
                        "methodology_note": history_note,
                        "source_ids": source_ids,
                        "opening_source_ids": source_ids,
                        "closing_source_ids": source_ids,
                        "denominator_source_ids": [],
                    }
                )
    # Harmonized detailed 2011 vs 2021 comparisons (limited original-territory interpretation)
    for muni in census_codes:

        def get2021(source_id, metric, category_code):
            for row in census_tables["census_housing_characteristics"]:
                if (
                    row.get("source_id") == source_id
                    and row["municipality_code"] == muni
                    and row.get("metric") == metric
                    and (row.get("dimension_codes") or {}).get("category") == category_code
                ):
                    return val(row), row
            return (None, "unavailable", "missing"), None

        limited_note = (
            "Detailed 2011 census tables use the original 2011 territorial structure and "
            "differ in census definitions from 2021; boundary harmonization is not verified, "
            "so the change is a limited indicative comparison, not like-for-like housing stock."
        )
        # Tenure comparisons harmonized by official category concepts
        for label_2011, code_2021, key in [
            ("owner_of_building", "1", "tenure_owner_of_building_share_pct"),
            ("rental", "4", "tenure_rental_share_pct"),
            ("cooperative", "9", "tenure_cooperative_share_pct"),
        ]:
            row11 = find_row(
                "census_housing_characteristics",
                "csu_sldb_2011_domybyty",
                muni,
                metric="dwelling_tenure_2011",
                dims={"building_type": "all", "category": label_2011},
            )
            v11 = val(row11)
            v21, row21 = get2021("sldb21_byty_uzivani", "dwelling_legal_reason_of_use", code_2021)
            d11 = row11.get("denominator") if row11 else None
            d21 = row21.get("denominator") if row21 else None
            s11 = v11[0] * 100 / d11 if v11[0] is not None and d11 is not None and d11 > 0 else None
            s21 = v21[0] * 100 / d21 if v21[0] is not None and d21 is not None and d21 > 0 else None
            rejected = v11[1] == "rejected" or v21[1] == "rejected"
            if (
                s11 is not None
                or s21 is not None
                or rejected
                or row11 is not None
                or row21 is not None
            ):
                if rejected:
                    compatibility_status = "rejected_observation"
                elif s11 is not None and s21 is not None:
                    compatibility_status = (
                        "limited_interpretation_original_2011_territory_not_harmonized"
                    )
                else:
                    compatibility_status = "missing_observation"
                opening_sources = ["csu_sldb_2011_domybyty"]
                closing_sources = ["sldb21_byty_uzivani"]
                denominator_sources = ["csu_sldb_2011_domybyty", "sldb21_byty_uzivani"]
                comparisons.append(
                    {
                        "municipality_code": muni,
                        "indicator": "dwelling_tenure_share_pct",
                        "dimension": key,
                        "opening_census_year": 2011,
                        "closing_census_year": 2021,
                        "opening_value": s11,
                        "closing_value": s21,
                        "change": (s21 - s11) if s11 is not None and s21 is not None else None,
                        "calculated": s11 is not None and s21 is not None,
                        "compatibility_status": compatibility_status,
                        "methodology_note": limited_note,
                        "source_ids": sorted(
                            set(opening_sources + closing_sources + denominator_sources)
                        ),
                        "opening_source_ids": opening_sources,
                        "closing_source_ids": closing_sources,
                        "denominator_source_ids": denominator_sources,
                    }
                )
        # Harmonized household composition share 2011 vs 2021
        row_hh11 = find_row(
            "census_households",
            "csu_sldb_2011_domacnosti",
            muni,
            metric="household_type_2011",
            dims={"category": "couple_without_dependent_children"},
        )
        v_hh11 = val(row_hh11)
        d_hh11 = row_hh11.get("denominator") if row_hh11 else None
        share_hh11 = (
            v_hh11[0] * 100 / d_hh11
            if v_hh11[0] is not None and d_hh11 is not None and d_hh11 > 0
            else None
        )
        hh21_metric = metric_values.get(muni, {}).get(
            "household_one_complete_family_no_dependent_children_share_pct"
        )
        share_hh21 = hh21_metric.get("value") if hh21_metric else None
        hh21_status = hh21_metric.get("status") if hh21_metric else "unavailable"
        rejected_hh = v_hh11[1] == "rejected" or hh21_status == "rejected"
        if (
            share_hh11 is not None
            or share_hh21 is not None
            or rejected_hh
            or row_hh11 is not None
            or hh21_metric is not None
        ):
            if rejected_hh:
                compatibility_status = "rejected_observation"
            elif share_hh11 is not None and share_hh21 is not None:
                compatibility_status = (
                    "limited_interpretation_original_2011_territory_not_harmonized"
                )
            else:
                compatibility_status = "missing_observation"
            opening_sources = ["csu_sldb_2011_domacnosti"]
            closing_sources = ["sldb21_domacnosti_typ_deti"]
            denominator_sources = ["csu_sldb_2011_domacnosti", "sldb21_domacnosti_clenu_typ"]
            comparisons.append(
                {
                    "municipality_code": muni,
                    "indicator": "household_composition_share_pct",
                    "dimension": "household_one_complete_family_no_dependent_children_share_pct",
                    "opening_census_year": 2011,
                    "closing_census_year": 2021,
                    "opening_value": share_hh11,
                    "closing_value": share_hh21,
                    "change": (share_hh21 - share_hh11)
                    if share_hh11 is not None and share_hh21 is not None
                    else None,
                    "calculated": share_hh11 is not None and share_hh21 is not None,
                    "compatibility_status": compatibility_status,
                    "methodology_note": limited_note
                    + " Household categories are harmonized but 2011 and 2021 household definitions differ.",
                    "source_ids": sorted(
                        set(opening_sources + closing_sources + denominator_sources)
                    ),
                    "opening_source_ids": opening_sources,
                    "closing_source_ids": closing_sources,
                    "denominator_source_ids": denominator_sources,
                }
            )
        # Age period shares compatible bands with per-component validation
        age_2011_rows = [
            r
            for r in census_tables["census_building_age"]
            if r.get("source_id") == "csu_sldb_2011_domybyty"
            and r["municipality_code"] == muni
            and r.get("building_type") == "all"
        ]
        age_2021_rows = [
            r
            for r in census_tables["census_building_age"]
            if r.get("source_id") == "sldb21_obydomy_druh_obdobi"
            and r["municipality_code"] == muni
            and (r.get("dimension_codes") or {}).get("building_type") == ""
        ]
        age_map_2021 = {r.get("category"): (val(r), r) for r in age_2021_rows}
        for band11, components21, key in [
            ("1919 a dříve", {"1919 a dříve"}, "age_pre_1919_share_pct"),
            ("1920-1970", {"1920-1945", "1946-1970"}, "age_1920_1970_share_pct"),
            ("1971-1980", {"1971-1980"}, "age_1971_1980_share_pct"),
            ("1981-1990", {"1981-1990"}, "age_1981_1990_share_pct"),
            ("1991-2000", {"1991-2000"}, "age_1991_2000_share_pct"),
        ]:
            row11 = next((r for r in age_2011_rows if r.get("category") == band11), None)
            v11c, status11, _ = val(row11)
            d11 = row11.get("denominator") if row11 else None
            v11 = v11c * 100 / d11 if v11c is not None and d11 is not None and d11 > 0 else None
            component_values = []
            component_denominators = []
            component_ok = True
            component_rejected = False
            for component in components21:
                item = age_map_2021.get(component)
                if item is None:
                    component_ok = False
                    continue
                value_tuple, component_row = item
                if value_tuple[1] == "rejected":
                    component_rejected = True
                    component_ok = False
                    continue
                if value_tuple[0] is None or value_tuple[1] == "unavailable":
                    component_ok = False
                    continue
                component_values.append(value_tuple[0])
                component_denominators.append(component_row.get("denominator"))
            denom21 = None
            if (
                component_ok
                and len(component_denominators) == len(components21)
                and component_denominators
                and all(
                    d is not None and d > 0 and d == component_denominators[0]
                    for d in component_denominators
                )
            ):
                denom21 = component_denominators[0]
            v21 = (
                sum(component_values) * 100 / denom21
                if component_ok and denom21 is not None
                else None
            )
            rejected_age = status11 == "rejected" or component_rejected
            if age_2011_rows or age_2021_rows or v11 is not None or v21 is not None or rejected_age:
                if rejected_age:
                    compatibility_status = "rejected_observation"
                elif v11 is not None and v21 is not None:
                    compatibility_status = (
                        "limited_interpretation_original_2011_territory_not_harmonized"
                    )
                elif (component_ok and denom21 is None) or (
                    v11c is not None and (d11 is None or d11 <= 0)
                ):
                    compatibility_status = "missing_compatible_denominator"
                else:
                    compatibility_status = "missing_observation"
                opening_sources = ["csu_sldb_2011_domybyty"]
                closing_sources = ["sldb21_obydomy_druh_obdobi"]
                denominator_sources = ["csu_sldb_2011_domybyty", "sldb21_obydomy_druh_obdobi"]
                comparisons.append(
                    {
                        "municipality_code": muni,
                        "indicator": "building_age_share_pct",
                        "dimension": key,
                        "opening_census_year": 2011,
                        "closing_census_year": 2021,
                        "opening_value": v11,
                        "closing_value": v21,
                        "change": (v21 - v11) if v11 is not None and v21 is not None else None,
                        "calculated": v11 is not None and v21 is not None,
                        "compatibility_status": compatibility_status,
                        "methodology_note": limited_note
                        + " 2011 2001-2011 age band is not directly comparable to 2021 2001-2010/2011-2015; building age is not technical condition.",
                        "source_ids": sorted(
                            set(opening_sources + closing_sources + denominator_sources)
                        ),
                        "opening_source_ids": opening_sources,
                        "closing_source_ids": closing_sources,
                        "denominator_source_ids": denominator_sources,
                    }
                )
    # Validation status and core usability
    focus_annual_usable = [
        row
        for row in annual_rows
        if row["municipality_code"] == code
        and row.get("completion_status") in {"verified", "limited"}
        and row.get("completed_dwellings") is not None
    ]
    focus_census_usable = [
        row
        for row in sum(census_tables.values(), [])
        if row.get("municipality_code") == code and _row_accepted(row)
    ]
    if not focus_annual_usable and not focus_census_usable:
        validation_status = "validation_failed"
        issues.append({"check": "no_usable_core_focus_observations", "status": "rejected"})
    else:
        if missing_sources:
            issues.extend(
                {
                    "check": "source_unavailable",
                    "source": name,
                    "reason": "source_unavailable",
                    "status": "unavailable",
                }
                for name in sorted(missing_sources)
            )
        has_rejected = any(row.get("status") == "rejected" for row in annual_rows) or any(
            row.get("status") == "rejected" for row in sum(census_tables.values(), [])
        )
        has_limited = any(row.get("status") == "limited" for row in annual_rows) or any(
            row.get("status") == "limited" for row in sum(census_tables.values(), [])
        )
        validation_status = (
            "complete_with_limitations"
            if (issues or missing_sources or has_rejected or has_limited)
            else "complete"
        )
    limitations = [
        "housing_method_break_2025_ruian",
        "census_reference_date_2021_03_26",
        "census_reference_date_2011_03_26",
        "census_definitions_change_2001_2011_2021",
        "census_2011_original_territorial_structure",
        "statistically_unoccupied_not_immediately_available_housing",
        "building_age_not_technical_condition",
        "census_infrastructure_not_current_capacity",
        "construction_migration_associations_descriptive_only",
        "no_future_housing_demand_projection",
        "no_web_publication",
    ]
    if missing_sources:
        limitations.append("missing_sources_isolated")
    if not census_selection.get("selection_status") and peer_option["mode"] == "auto":
        limitations.append("census_peer_selection_unavailable")
    # Evidence
    evidence_findings = []

    def finding_status(status):
        if status in {"rejected"}:
            return "rejected"
        if status in {"unavailable", None}:
            return "unavailable"
        if status in {"limited", "derived_with_limitations", "calculated_with_limitations"}:
            return "validated_with_limitations"
        return "validated"

    demo_ref = f"demography:{demo_checkpoint.get('fingerprint')}"
    for row in annual_rows:
        if row["municipality_code"] != code:
            continue
        for field, status_field, kind in [
            ("population", "population_status", "observed_annual"),
            ("population_exposure", "population_exposure_status", "derived_indicator"),
            ("completed_dwellings", "completion_status", "observed_annual"),
            ("dwellings_per_1000", "intensity_status", "derived_indicator"),
            ("migration_per_1000", "migration_per_1000_status", "derived_indicator"),
            ("population_change", "population_status", "derived_indicator"),
        ]:
            value = row.get(field)
            status = row.get(status_field, "unavailable")
            if status in {"rejected", "unavailable"}:
                value = None
            elif value is None:
                status = "unavailable"
            if (
                value is None
                and status == "unavailable"
                and field not in {"completed_dwellings", "dwellings_per_1000"}
            ):
                continue
            if field in {"completed_dwellings", "dwellings_per_1000"}:
                completion_source = row.get("source_id") or f"mos_{row['year']}"
                source_ids = sorted({demo_ref, completion_source})
            else:
                source_ids = [demo_ref]
            evidence_findings.append(
                {
                    "id": f"HOUSING-ANNUAL-{field.upper()}-{row['year']}",
                    "kind": kind,
                    "year": row["year"],
                    "field": field,
                    "value": value,
                    "status": finding_status(status),
                    "source_ids": source_ids,
                    "reference_period": str(row["year"]),
                    "reason": row.get("reason"),
                }
            )
    for row in period_rows:
        if row["municipality_code"] != code:
            continue
        period_sources = {demo_ref}
        for year_value in range(row["period_start"], row["period_end"] + 1):
            annual_item = annual_by_code.get(code, {}).get(year_value)
            if annual_item and annual_item.get("source_id"):
                period_sources.add(annual_item["source_id"])
        finding_state = (
            "validated_with_limitations"
            if row["status"] == "incomparable_method_break"
            else finding_status(row["status"])
        )
        value = None if finding_state == "rejected" else row.get("completed_dwellings")
        evidence_findings.append(
            {
                "id": f"HOUSING-PERIOD-{row['period_start']}-{row['period_end']}-{row['status']}",
                "kind": "period_summary",
                "year": row["period_end"],
                "field": "completed_dwellings",
                "value": value,
                "status": finding_state,
                "source_ids": sorted(period_sources),
                "reference_period": f"{row['period_start']}-{row['period_end']}",
                "completion_status": row.get("completion_status"),
                "population_exposure_status": row.get("population_exposure_status"),
                "intensity_status": row.get("intensity_status"),
                "population_change_status": row.get("population_change_status"),
                "migration_status": row.get("migration_status"),
                "reason": row.get("reason"),
            }
        )
    for row in assoc_rows:
        evidence_findings.append(
            {
                "id": f"HOUSING-ASSOCIATION-{row['scope']}-{row['outcome']}-LAG-{row['migration_lag']}",
                "kind": "descriptive_association",
                "year": row.get("period_last_year"),
                "field": "pearson",
                "value": row.get("pearson"),
                "status": "validated_with_limitations"
                if row["status"] == "descriptive"
                else "unavailable",
                "source_ids": [demo_ref],
                "reference_period": f"{row.get('period_first_year')}-{row.get('period_last_year')}",
                "n": row["n"],
                "construction_years": row.get("construction_years"),
                "reason": "descriptive_correlation_not_causal",
            }
        )
    focus_census_rows = [
        row for row in sum(census_tables.values(), []) if row.get("municipality_code") == code
    ]
    for idx, row in enumerate(focus_census_rows):
        record = row.get("source_record") or f"row{idx}"
        row_id = f"HOUSING-CENSUS-{row.get('census_year')}-{row.get('source_id')}-{row.get('indicator_code')}-{record}"
        # Ensure deterministic uniqueness.
        existing = {f["id"] for f in evidence_findings}
        if row_id in existing:
            row_id += f"-{idx}"
        evidence_findings.append(
            {
                "id": row_id,
                "kind": "census_observation",
                "year": row.get("census_year"),
                "field": row.get("metric"),
                "value": None if row.get("status") == "rejected" else row.get("value"),
                "status": finding_status(row.get("status")),
                "source_ids": [row.get("source_id")],
                "reference_period": row.get("reference_date"),
                "unit": row.get("unit_value"),
                "dimensions": row.get("dimensions"),
                "dimension_codes": row.get("dimension_codes"),
                "denominator": row.get("denominator"),
                "category_status": row.get("category_status"),
                "reason": row.get("rejection_reason"),
            }
        )
    for metric, item in sorted(metric_values.get(code, {}).items()):
        evidence_findings.append(
            {
                "id": f"HOUSING-CENSUS-METRIC-{metric}",
                "kind": "derived_indicator",
                "year": 2021,
                "field": metric,
                "value": item.get("value"),
                "status": finding_status(item.get("status")),
                "source_ids": item.get("source_ids", []),
                "reference_period": "2021-03-26",
                "unit": item.get("unit"),
                "definition": item.get("definition"),
                "denominator": item.get("denominator"),
            }
        )
    for row in peer_comparison:
        if (
            row.get("focus_value") is None
            and row.get("focus_status") in {"rejected", "unavailable"}
            and row.get("peer_count_eligible", 0) > 0
            and row.get("level") == "annual"
            and row.get("metric") not in {"completed_dwellings", "dwellings_per_1000"}
        ):
            continue
        selection_sources = []
        demography_dependencies = []
        reason = None
        if row["level"] == "census_2021":
            direct_sources = set()
            for candidate_code in census_codes:
                item = metric_values.get(candidate_code, {}).get(row["metric"])
                if item:
                    direct_sources.update(item.get("source_ids", []))
            if peer_option["mode"] == "auto":
                selection_sources = ["csu_census_history_rso06"]
            source_ids = sorted(direct_sources | set(selection_sources))
            finding_state = finding_status(row.get("focus_status"))
            if finding_state == "validated" and any(
                source_state.get(source, {}).get("status") == "unavailable"
                for source in direct_sources
            ):
                finding_state = "unavailable"
            elif (
                finding_state == "validated"
                and peer_option["mode"] == "auto"
                and census_selection.get("selection_status") != "ok"
            ):
                finding_state = "validated_with_limitations"
                reason = "census_peer_selection_unavailable"
        else:
            direct_sources = set()
            if row["metric"] in {"completed_dwellings", "dwellings_per_1000"}:
                for candidate_code in annual_codes:
                    year_item = annual_by_code.get(candidate_code, {}).get(row["year"], {})
                    if year_item.get("source_id"):
                        direct_sources.add(year_item["source_id"])
                if not direct_sources:
                    direct_sources.add(f"mos_{row['year']}")
            demography_dependencies = [demo_ref]
            source_ids = sorted(direct_sources | set(demography_dependencies))
            finding_state = finding_status(row.get("focus_status"))
        evidence_findings.append(
            {
                "id": f"HOUSING-PEER-{row['level']}-{row['year']}-{row['cohort']}-{row['metric']}",
                "kind": "peer_comparison",
                "year": row["year"],
                "field": row["metric"],
                "value": row.get("focus_value"),
                "status": finding_state,
                "source_ids": source_ids,
                "selection_source_ids": sorted(selection_sources),
                "demography_dependency_ids": demography_dependencies,
                "reference_period": "2021-03-26"
                if row["level"] == "census_2021"
                else str(row["year"]),
                "unit": row.get("unit"),
                "peer_median": row.get("peer_median"),
                "peer_p25": row.get("peer_p25"),
                "peer_p75": row.get("peer_p75"),
                "focus_percentile_rank": row.get("focus_percentile_rank"),
                "peer_count_eligible": row.get("peer_count_eligible"),
                "peer_count_observed": row.get("peer_count_observed"),
                "peer_count_missing": row.get("peer_count_missing"),
                "peer_count_invalid": row.get("peer_count_invalid"),
                "peer_count_limited": row.get("peer_count_limited"),
                "cohort_status": row.get("cohort_status"),
                "definition": row.get("definition"),
                "reason": reason,
            }
        )
    for row in comparisons:
        if row["municipality_code"] != code:
            continue
        if row.get("calculated"):
            finding_state = "validated_with_limitations"
        elif "rejected" in str(row.get("compatibility_status")) or "incompatible" in str(
            row.get("compatibility_status")
        ):
            finding_state = "rejected"
        else:
            finding_state = "unavailable"
        source_ids = row.get("source_ids")
        if source_ids is None:
            source_ids = (
                ["csu_census_history_rso06"]
                if row["indicator"] in {"population", "houses"} and row.get("dimension") is None
                else []
            )
        evidence_findings.append(
            {
                "id": f"HOUSING-HISTORY-{row['indicator']}-{row.get('dimension') or 'total'}-{row['opening_census_year']}-{row['closing_census_year']}",
                "kind": "historical_comparison",
                "year": row["closing_census_year"],
                "field": row["indicator"],
                "value": row.get("change") if finding_state != "rejected" else None,
                "status": finding_state,
                "source_ids": source_ids,
                "opening_source_ids": row.get("opening_source_ids") or source_ids,
                "closing_source_ids": row.get("closing_source_ids") or source_ids,
                "denominator_source_ids": row.get("denominator_source_ids") or [],
                "reference_period": f"{row['opening_census_year']}-{row['closing_census_year']}",
                "opening_value": row.get("opening_value"),
                "closing_value": row.get("closing_value"),
                "compatibility_status": row.get("compatibility_status"),
                "definition": row.get("methodology_note")
                if row.get("methodology_note") != history_note
                else "Official Census/RSO06 historical series; compatibility validated before change calculation",
            }
        )
    # Ensure unique evidence IDs deterministically.
    used_ids = set()
    for item in evidence_findings:
        base_id = item["id"]
        suffix = 2
        while item["id"] in used_ids:
            item["id"] = f"{base_id}-{suffix}"
            suffix += 1
        used_ids.add(item["id"])
    if validation_status == "validation_failed":
        for item in evidence_findings:
            item["numeric_status"] = item.get("status")
            item["status"] = "rejected"
    evidence = {
        "municipality": municipality,
        "status": validation_status,
        "findings": evidence_findings,
        "definitions": {
            "completed_dwellings": "Published annual completed dwellings from MOS (2010-2024); BVZ table 14 2025 held separately with method break.",
            "dwellings_per_1000": "1000 * completed dwellings / demographic population exposure; status derived_with_limitations when inputs limited.",
            "occupancy": "Census usually occupied and usually unoccupied are distinct; statistically unoccupied is not immediately available housing.",
            "age": "Construction or reconstruction period and building age are not exact original construction dates or technical condition.",
            "peers": "Descriptive context using identical definitions and denominators; peers are not causal controls.",
        },
        "consumption_contract": {
            "authoritative_statuses": ["validated", "validated_with_limitations"],
            "rule": "Ignore rejected and unavailable findings. Never treat construction-migration correlations as causal; never treat census infrastructure as current capacity; never treat unoccupied dwellings as immediately available.",
        },
        "assumptions": [
            "Demography provides validated population, migration and MOS completed-dwelling inputs.",
            "Census 2021 and 2011 reference dates are 2021-03-26 and 2011-03-26; 2011 territorial structure is original census territory.",
            "Only harmonized 2011-to-2021 categories and compatible census changes are calculated.",
            "Peer comparisons use identical indicator definitions and denominators; missing, limited and rejected records are counted separately.",
        ],
        "limitations": limitations,
    }
    validation = {
        "status": validation_status,
        "municipality": municipality,
        "issues": issues,
        "limitations": limitations,
        "missing_sources": missing_clean,
        "peer_selection": {
            "mode": selection["mode"],
            "selection_status": selection["selection_status"],
            "peer_codes": peer_codes,
            "population_band": selection["population_band"],
            "focus_population": selection["focus_population"],
            "cohorts": {
                k: {str(y): len(v) for y, v in by_year.items()}
                for k, by_year in selection["cohorts"].items()
            },
        },
        "census_peer_selection": census_selection,
        "historical_compatibility": {
            "calculated_pairs": [[2011, 2021]],
            "excluded_pairs": [[2001, 2011]],
            "reason": "Population 2001 uses registered residence; 2011/2021 use usual residence. RSO06 is a current-territory harmonized series, not original census boundaries. House 2011-2021 comparisons carry methodology limitations; gross completions are not used to infer net stock change.",
        },
        "historical_sources": {
            "2011_houses_dwellings": "csu_sldb_2011_domybyty" in housing_paths,
            "2011_households": "csu_sldb_2011_domacnosti" in housing_paths,
            "2025_completions": "csu_bvz_completions_2025" in housing_paths,
        },
        "source_validation": "source objects verified by SHA-256 during acquisition; analytical sources.json is normalized without download timestamps or resolved URLs.",
        "publication_approval": "pending",
        "web_publication": "not_implemented",
    }
    # Outputs
    output_tables = {
        "annual_construction.csv": annual_rows,
        "construction_periods.csv": period_rows,
        "construction_migration_associations.csv": assoc_rows,
        "census_dwellings.csv": census_tables["census_dwellings"],
        "census_buildings.csv": census_tables["census_buildings"],
        "census_households.csv": census_tables["census_households"],
        "census_building_age.csv": census_tables["census_building_age"],
        "census_housing_characteristics.csv": census_tables["census_housing_characteristics"],
        "historical_census.csv": historical_rows,
        "historical_comparisons.csv": comparisons,
        "peer_membership.csv": membership_rows,
        "census_peer_membership.csv": census_peer_rows,
        "peer_comparison.csv": peer_comparison,
        "peer_validation.csv": peer_validation,
    }
    for name, rows in output_tables.items():
        _write_csv(destination / name, rows)
    _write_report(
        destination,
        municipality,
        code,
        first,
        last,
        validation,
        annual_rows,
        period_rows,
        assoc_rows,
        census_tables,
        metric_values,
        peer_comparison,
        historical_rows,
        comparisons,
    )
    write_json(destination / "validation.json", _json_ready(validation))
    write_json(destination / "evidence.json", _json_ready(evidence))
    write_json(
        destination / "parameters.json",
        _json_ready(
            {
                "municipality": municipality,
                "first_year": first,
                "last_year": last,
                "periods": [{"start": a, "end": b} for a, b in periods],
                "peer_option": peer_option,
                "selected_peer_codes": peer_codes,
                "census_peer_selection": census_selection,
                "dependencies": dependency,
                "source_state": source_state,
                "assumptions": evidence["assumptions"],
                "limitations": limitations,
            }
        ),
    )
    write_json(
        destination / "sources.json",
        _json_ready(
            {
                "verified_objects": clean_manifest,
                "source_state": source_state,
                "demography": dependency["demography"],
            }
        ),
    )
    write_json(destination / "run_identity.json", identity)
    write_json(destination / EXECUTION_METADATA_FILE, _json_ready(execution))
    expected_analytical = ANALYTICAL_OUTPUT_FILES
    files = {p.name: sha256(p) for p in sorted(destination.iterdir()) if p.is_file()}
    if set(files) != expected_analytical | {EXECUTION_METADATA_FILE}:
        raise ValueError(f"Housing output inventory mismatch: {sorted(set(files))}")
    checkpoint = {
        "state": validation_status,
        "fingerprint": digest,
        "validation_status": validation_status,
        "analytical_fingerprint": digest,
        "artifact_fingerprint": hashlib.sha256(
            json.dumps(files, sort_keys=True).encode()
        ).hexdigest(),
        "result_directory": f"results/{digest}",
        "analytical_files": {n: files[n] for n in sorted(expected_analytical)},
        "execution_metadata_file": EXECUTION_METADATA_FILE,
        "files": files,
    }
    write_json(checkpoint_path, checkpoint)
    if validation_status == "validation_failed":
        raise ValueError(
            "Housing validation failed: no usable core focus observations; see validation.json"
        )
    return checkpoint, False
