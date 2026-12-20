"""Commuting to work and school between municipalities from the 2021 Census (issue #46).

The workflow reads the ČSÚ open dataset ``dojizdka_obce.csv`` (Sčítání 2021), which gives,
for every municipality of usual residence, the number of employed persons and pupils or
students by where they work or study:

* ``0_na_adrese_OP`` at the address of usual residence;
* ``3_v_ramci_obce`` at another address in the same municipality;
* ``1_meziobecni`` in another named Czech municipality (one row per destination);
* ``2_zahranici`` abroad;
* ``4_bez_staleho_mista`` without a fixed workplace;
* ``99_nezjisteno`` unknown.

Outbound commuting is read from the rows of the focus municipality, inbound commuting from
the ``1_meziobecni`` rows of all other municipalities that name it as their destination.
Inbound commuters living abroad are not in the census and are never estimated.  The
per-municipality totals are reconciled against the independent census table
``sldb2021_vyjizdka_pracoviste_skola_pohlavi.csv``.  Values refer to the census day
26 March 2021 and are never extrapolated to other years.
"""

from __future__ import annotations

import csv
import hashlib
import json
import platform
import shutil
from datetime import UTC, datetime
from pathlib import Path

from municipal_framework import dependencies
from municipal_framework.cz import normalize, spatial_sources
from municipal_framework.cz.demography_sources import identify

KIND = "commuting"
CONTRACT_VERSION = "1.0.0"
EXECUTION_METADATA_FILE = "execution.json"
DEFAULT_OUT = Path("runs/commuting")
DEFAULT_CACHE = Path(".municipal-cache/cz-commuting")
STATUS_VALIDATED = "validated"
STATUS_LIMITED = "validated_with_limitations"
STATUS_UNAVAILABLE = "unavailable"
CENSUS_DATE = "2021-03-26"
CENSUS_YEAR = 2021

FLOWS_URL = (
    "https://csu.gov.cz/docs/107508/4dbdab3b-905c-deff-4cfa-e4828a6fa2de/dojizdka_obce.csv"
    "?version=1.0"
)
FLOWS_SCHEMA_URL = (
    "https://csu.gov.cz/docs/107508/88ea7bb8-82f0-1ec0-7a82-20c1b9e07444/"
    "dojizdka_obce-metadata.json?version=1.0"
)
TOTALS_URL = (
    "https://csu.gov.cz/docs/107508/e55c8733-aa42-fb36-6003-cdf3aee36cdc/"
    "sldb2021_vyjizdka_pracoviste_skola_pohlavi.csv?version=1.0"
)
DOCUMENTATION = "https://csu.gov.cz/produkty/vysledky-scitani-2021-otevrena-data"

FLOW_COLUMNS = (
    "lokalizace",
    "op_lau1_kod",
    "op_okres",
    "op_orp_kod",
    "op_orp",
    "op_obec_kod",
    "op_obec",
    "doj_lau1_kod",
    "doj_okres",
    "doj_orp_kod",
    "doj_orp",
    "doj_obec_kod",
    "doj_obec",
    "dojizdka_prace",
    "dojizdka_skola",
    "dojizdka_celkova",
    "dojizdka_celkova_denni",
)
# Census location categories, in reading order.
CATEGORIES = {
    "0_na_adrese_OP": ("at_home", "Na adrese bydliště"),
    "3_v_ramci_obce": ("within_municipality", "Jinde v obci"),
    "1_meziobecni": ("other_municipality", "Do jiné obce"),
    "2_zahranici": ("abroad", "Do zahraničí"),
    "4_bez_staleho_mista": ("no_fixed_place", "Bez stálého pracoviště"),
    "99_nezjisteno": ("unknown", "Nezjištěno"),
}
CATEGORY_ORDER = tuple(key for key, _label in CATEGORIES.values())
CATEGORY_LABELS = dict(CATEGORIES.values())
# Independent census table: place-of-work/school codes per category (all active, 58).
TOTALS_CATEGORY_CODES = {
    "at_home": ("11",),
    "within_municipality": ("57",),
    "other_municipality": ("2", "51", "55"),
    "abroad": ("54",),
    "no_fixed_place": ("8",),
    "unknown": ("99",),
}
TOTALS_ACTIVITY_ALL = "58"
PURPOSES = ("work", "school", "total", "daily")
# The census reports daily commuting only for people who leave their home address to a
# known place; for these categories the published zero is "not defined", not observed.
DAILY_UNDEFINED = {"at_home", "no_fixed_place", "unknown"}
PURPOSE_COLUMNS = {
    "work": "dojizdka_prace",
    "school": "dojizdka_skola",
    "total": "dojizdka_celkova",
    "daily": "dojizdka_celkova_denni",
}

ANALYTICAL_OUTPUT_FILES = (
    "parameters.json",
    "run_identity.json",
    "sources.json",
    "validation.json",
    "evidence.json",
    "commuting_summary.csv",
    "commuting_flows.csv",
    "report.md",
)
CSV_FIELDS = {
    "commuting_summary.csv": (
        "direction",
        "category",
        "category_label",
        "work",
        "school",
        "total",
        "daily",
        "status",
        "limitations",
    ),
    "commuting_flows.csv": (
        "direction",
        "municipality_code",
        "municipality_name",
        "district",
        "orp",
        "work",
        "school",
        "total",
        "daily",
        "name_source",
        "status",
    ),
}
LIMITATIONS = (
    "census_day_2021_03_26_not_extrapolated",
    "pandemic_period_effects_possible",
    "inbound_commuters_living_abroad_not_in_census",
    "daily_commuting_defined_only_for_commuters_leaving_home_address",
    "commuting_flows_are_not_causal_evidence_for_migration",
    "employed_and_pupils_by_usual_residence_not_jobs_or_school_places",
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
    names = ("commuting.py", "dependencies.py", "cz/spatial_sources.py", "ingest.py")
    return {name: _sha256(root / name) for name in names if (root / name).is_file()}


def _framework_version():
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("municipal-development-framework")
    except PackageNotFoundError:  # pragma: no cover
        return None


def _spec(url, *, fmt, limitations):
    return {
        "provider": "Český statistický úřad",
        "url": url,
        "documentation": DOCUMENTATION,
        "format": fmt,
        "reference_period": f"Sčítání lidu, domů a bytů 2021, rozhodný okamžik {CENSUS_DATE}",
        "revision_status": "Official census open data; exact bytes pinned on retrieval",
        "limitations": limitations,
        "license": "Otevřená data ČSÚ, podmínky užití ČSÚ",
    }


def flows_spec():
    return _spec(
        FLOWS_URL,
        fmt="CSV (UTF-8, comma) with CSVW schema",
        limitations=(
            "Employed persons and pupils or students by municipality of usual residence and "
            "place of work or school; inbound commuters living abroad are not covered."
        ),
    )


def flows_schema_spec():
    return _spec(FLOWS_SCHEMA_URL, fmt="CSVW JSON", limitations="Column schema of the flows table.")


def totals_spec():
    return _spec(
        TOTALS_URL,
        fmt="CSV (UTF-8, comma), long format",
        limitations="Census totals by place of work or school, used only for reconciliation.",
    )


def _int(value):
    text = str(value if value is not None else "").strip()
    if not text:
        return None
    try:
        number = int(text)
    except ValueError:
        return None
    return number if number >= 0 else None


# --------------------------------------------------------------------------- parsing


def verify_schema(path):
    """The flows table must carry exactly the published column schema."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    columns = tuple(
        column.get("name") for column in (payload.get("tableSchema") or {}).get("columns") or []
    )
    if columns != FLOW_COLUMNS:
        raise ValueError(f"Unexpected commuting schema columns: {columns}")
    return columns


def read_flows(path, code):
    """Rows of the focus municipality (outbound) and inbound rows naming it as destination."""
    outbound, inbound = [], []
    invalid = 0
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if tuple(reader.fieldnames or ()) != FLOW_COLUMNS:
            raise ValueError(f"Unexpected commuting columns: {reader.fieldnames}")
        for row in reader:
            origin = str(row["op_obec_kod"]).strip()
            destination = str(row["doj_obec_kod"]).strip()
            if origin != code and not (row["lokalizace"] == "1_meziobecni" and destination == code):
                continue
            values = {purpose: _int(row[column]) for purpose, column in PURPOSE_COLUMNS.items()}
            if (
                any(value is None for value in values.values())
                or row["lokalizace"] not in CATEGORIES
            ):
                invalid += 1
                continue
            if (
                values["work"] + values["school"] != values["total"]
                or values["daily"] > values["total"]
            ):
                invalid += 1
                continue
            entry = {**row, **values}
            if origin == code:
                outbound.append(entry)
            else:
                inbound.append(entry)
    return outbound, inbound, invalid


def read_census_totals(path, code):
    """Totals for all active persons (employed and pupils) by place-of-work category."""
    totals = {}
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            if str(row.get("uzemi_kod")) != code or row.get("uzemi_typ") != "obec":
                continue
            if str(row.get("aktivita_kod")) != TOTALS_ACTIVITY_ALL or row.get("pohlavi_kod"):
                continue
            value = _int(row.get("hodnota"))
            totals[str(row.get("pracoviste_skola_kod") or "")] = value
    return totals


# --------------------------------------------------------------------------- analysis


def _confirmed_zero(key, census_totals):
    """An absent category is an observed zero only when the totals table says so."""
    if not census_totals:
        return False
    values = [census_totals.get(code) for code in TOTALS_CATEGORY_CODES[key]]
    return all(value is not None for value in values) and sum(values) == 0


def analyse(code, outbound, inbound, names, census_totals=None):
    """Outbound categories, inbound total, net balance and named flows.

    The flows table has no row for a category nobody falls into. Such a category is an
    observed zero only when the independent census totals table confirms it; otherwise
    it stays unavailable and gets no finding.
    """
    summary = []
    by_category = {key: {purpose: 0 for purpose in PURPOSES} for key in CATEGORY_ORDER}
    present = set()
    for row in outbound:
        key = CATEGORIES[row["lokalizace"]][0]
        present.add(key)
        for purpose in PURPOSES:
            by_category[key][purpose] += row[purpose]
    for key in CATEGORY_ORDER:
        limitations = []
        if key in DAILY_UNDEFINED:
            limitations.append("daily_not_defined_for_category")
        status = STATUS_VALIDATED
        if key not in present:
            if _confirmed_zero(key, census_totals):
                limitations.append("absent_from_flows_zero_confirmed_by_census_totals")
            else:
                by_category[key] = {purpose: None for purpose in PURPOSES}
                limitations.append("category_absent_from_census_flows")
                status = STATUS_UNAVAILABLE
        values = by_category[key]
        summary.append(
            {
                "direction": "outbound",
                "category": key,
                "category_label": CATEGORY_LABELS[key],
                **{purpose: values[purpose] for purpose in PURPOSES},
                "status": status,
                "limitations": ";".join(limitations),
            }
        )
    complete = all(by_category[key]["total"] is not None for key in CATEGORY_ORDER)
    total = {
        purpose: (sum(by_category[key][purpose] for key in CATEGORY_ORDER) if complete else None)
        for purpose in PURPOSES
    }
    summary.append(
        {
            "direction": "outbound",
            "category": "all",
            "category_label": "Zaměstnaní, žáci a studenti celkem",
            **total,
            "status": STATUS_VALIDATED if complete else STATUS_UNAVAILABLE,
            "limitations": "" if complete else "a_category_is_unavailable",
        }
    )
    inbound_total = {purpose: sum(row[purpose] for row in inbound) for purpose in PURPOSES}
    summary.append(
        {
            "direction": "inbound",
            "category": "other_municipality",
            "category_label": "Z jiných obcí Česka",
            **inbound_total,
            "status": STATUS_LIMITED,
            "limitations": "inbound_commuters_living_abroad_not_in_census",
        }
    )
    leaving = by_category["other_municipality"]
    known = leaving["total"] is not None
    summary.append(
        {
            "direction": "net",
            "category": "other_municipality",
            "category_label": "Saldo dojížďky mezi obcemi (příjezdy minus odjezdy)",
            **{
                purpose: inbound_total[purpose] - leaving[purpose] if known else None
                for purpose in PURPOSES
            },
            "status": STATUS_LIMITED if known else STATUS_UNAVAILABLE,
            "limitations": "inbound_commuters_living_abroad_not_in_census",
        }
    )

    flows = []
    for direction, rows, prefix in (("outbound", outbound, "doj"), ("inbound", inbound, "op")):
        for row in rows:
            if direction == "outbound" and row["lokalizace"] != "1_meziobecni":
                continue
            other = str(row[f"{prefix}_obec_kod"]).strip()
            official = names.get(other)
            flows.append(
                {
                    "direction": direction,
                    "municipality_code": other,
                    "municipality_name": official["name"] if official else row[f"{prefix}_obec"],
                    "district": official["district"] if official else row[f"{prefix}_okres"],
                    "orp": official["orp_name"] if official else row[f"{prefix}_orp"],
                    **{purpose: row[purpose] for purpose in PURPOSES},
                    "name_source": "territory_register" if official else "census_uppercase",
                    "status": STATUS_VALIDATED,
                }
            )
    flows.sort(
        key=lambda row: (row["direction"] != "outbound", -row["total"], row["municipality_code"])
    )
    return summary, flows


def reconcile(summary, census_totals):
    """Compare outbound categories (all purposes) with the independent census table."""
    issues = []
    if not census_totals:
        return [
            {
                "check": "census_totals_reconciliation",
                "status": STATUS_UNAVAILABLE,
                "detail": "municipality not present in the census totals table",
            }
        ]
    by_category = {row["category"]: row for row in summary if row["direction"] == "outbound"}
    for key, codes in TOTALS_CATEGORY_CODES.items():
        values = [census_totals.get(code) for code in codes]
        expected = sum(values) if all(value is not None for value in values) else None
        actual = by_category[key]["total"]
        if actual is None and all(value is None for value in values):
            continue  # absent from both tables: nothing to compare
        if expected != actual:
            issues.append(
                {
                    "check": "census_totals_reconciliation",
                    "category": key,
                    "status": STATUS_LIMITED,
                    "detail": f"flows {actual}, census table {expected}",
                }
            )
    total = census_totals.get("")
    if total != by_category["all"]["total"]:
        issues.append(
            {
                "check": "census_totals_reconciliation",
                "category": "all",
                "status": STATUS_LIMITED,
                "detail": f"flows {by_category['all']['total']}, census table {total}",
            }
        )
    return issues


# --------------------------------------------------------------------------- evidence


def build_evidence(municipality, summary, flows, source_ids):
    findings = []
    for row in summary:
        for purpose in PURPOSES:
            value = row[purpose]
            if value is None:
                continue
            if purpose == "daily" and "daily_not_defined_for_category" in row["limitations"]:
                continue
            findings.append(
                {
                    "id": (
                        f"COMMUTING-{row['direction'].upper()}-{row['category'].upper()}-"
                        f"{purpose.upper()}"
                    ),
                    "dataset": "commuting_summary.csv",
                    "row_key": f"{row['direction']}:{row['category']}",
                    "field": purpose,
                    "value": value,
                    "unit": "persons",
                    "status": row["status"],
                    "source_ids": sorted(source_ids),
                    "kind": "derived" if row["direction"] == "net" else "observed_census",
                    "definition": (
                        f"{row['category_label']} – "
                        + {
                            "work": "do zaměstnání",
                            "school": "do školy",
                            "total": "do zaměstnání a do školy",
                            "daily": "denně dojíždějící",
                        }[purpose]
                    ),
                    "reference_date": CENSUS_DATE,
                }
            )
    for row in flows:
        for purpose in PURPOSES:
            findings.append(
                {
                    "id": (
                        f"COMMUTING-FLOW-{row['direction'].upper()}-{row['municipality_code']}-"
                        f"{purpose.upper()}"
                    ),
                    "dataset": "commuting_flows.csv",
                    "row_key": f"{row['direction']}:{row['municipality_code']}",
                    "field": purpose,
                    "value": row[purpose],
                    "unit": "persons",
                    "status": row["status"],
                    "source_ids": sorted(source_ids),
                    "kind": "observed_census",
                    "definition": (
                        f"{'Z obce do' if row['direction'] == 'outbound' else 'Do obce z'} "
                        f"{row['municipality_name']} ({purpose})"
                    ),
                    "reference_date": CENSUS_DATE,
                }
            )
    identifiers = [item["id"] for item in findings]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("Duplicate commuting evidence identifiers")
    return {
        "municipality": municipality,
        "status": "complete_with_limitations",
        "findings": findings,
        "limitations": list(LIMITATIONS),
    }


def _report(municipality, summary, flows):
    by = {(row["direction"], row["category"]): row for row in summary}
    lines = [
        f"# Dojížďka do zaměstnání a škol: {municipality.get('name')} ({municipality['code']})",
        "",
        f"Sčítání 2021, stav k {CENSUS_DATE}.",
        "",
        "| Kategorie | Do zaměstnání | Do školy | Celkem |",
        "| --- | ---: | ---: | ---: |",
    ]

    def cell(value):
        return "—" if value is None else str(value)

    for key in (*CATEGORY_ORDER, "all"):
        row = by[("outbound", key)]
        lines.append(
            f"| {row['category_label']} | {cell(row['work'])} | {cell(row['school'])} "
            f"| {cell(row['total'])} |"
        )
    inbound = by[("inbound", "other_municipality")]
    net = by[("net", "other_municipality")]
    lines += [
        "",
        f"Do obce dojíždí z jiných obcí Česka {inbound['total']} osob; saldo "
        + ("není k dispozici." if net["total"] is None else f"{net['total']:+d}."),
        "",
        "## Nejčastější cíle",
        "",
    ]
    for row in [item for item in flows if item["direction"] == "outbound"][:10]:
        lines.append(f"- {row['municipality_name']}: {row['total']}")
    lines += ["", "Omezení: " + ", ".join(LIMITATIONS), ""]
    return "\n".join(lines)


# --------------------------------------------------------------------------- run


def _resolve_municipality(query, district, cache, offline, refresh):
    spec = spatial_sources.source_spec("territories")
    record, path, failure = spatial_sources.acquire_one(
        "territories", spec, cache, offline=offline, refresh=refresh
    )
    if path is None:
        raise ValueError(f"Territory register unavailable: {failure}")
    territories = normalize.territory_years(path, CENSUS_YEAR, 2030)
    current = max(period for _code, period in territories)
    try:
        found = identify(territories, query, district, CENSUS_YEAR)
    except ValueError:
        found = identify(territories, query, district, current)
    code = found["code"]
    census_record = territories.get((code, CENSUS_YEAR))
    if census_record is None:
        raise ValueError(
            f"Municipality {found['name']} ({code}) did not exist on the census day {CENSUS_DATE}"
        )
    current_record = territories.get((code, current))
    record_of = {
        "code": code,
        "name": (current_record or census_record)[0],
        "district": (current_record or census_record)[1],
        "orp_name": (current_record or census_record)[2],
    }
    # Name and district changes are visible in the register; boundary changes are not.
    change = None
    if current_record is None:
        change = "municipality_no_longer_in_the_current_territory_register"
    elif current_record[:2] != census_record[:2]:
        change = "name_or_district_changed_since_census"
    names = {}
    for year in (CENSUS_YEAR, current):
        for (other, period), (name, area, orp) in territories.items():
            if period == year:
                names[other] = {"name": name, "district": area, "orp_name": orp}
    return record_of, names, ("territories", spec, record), change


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
    out=DEFAULT_OUT,
    cache=DEFAULT_CACHE,
    offline=False,
    refresh=False,
):
    """Acquire the census commuting tables and write a verified commuting run."""
    if offline and refresh:
        raise ValueError("--offline and --refresh are mutually exclusive")
    out, cache = Path(out), Path(cache)
    municipality, names, territory, territory_change = _resolve_municipality(
        query, district, cache, offline, refresh
    )
    code = str(municipality["code"])

    specs = {
        "csu_commuting_flows_2021": flows_spec(),
        "csu_commuting_flows_2021_schema": flows_schema_spec(),
        "csu_commuting_totals_2021": totals_spec(),
    }
    records, paths, failures = {}, {}, {}
    for name, spec in specs.items():
        record, path, failure = spatial_sources.acquire_one(
            name, spec, cache, offline=offline, refresh=refresh
        )
        if failure:
            failures[name] = failure
        else:
            records[name], paths[name] = record, path
    for required in ("csu_commuting_flows_2021", "csu_commuting_flows_2021_schema"):
        if required not in paths:
            raise ValueError(
                "Census commuting flows are unavailable: "
                + json.dumps(failures, ensure_ascii=False)
            )
    verify_schema(paths["csu_commuting_flows_2021_schema"])
    outbound, inbound, invalid = read_flows(paths["csu_commuting_flows_2021"], code)
    if not outbound:
        raise ValueError(f"Municipality {code} has no rows in the census commuting table")
    census_totals = (
        read_census_totals(paths["csu_commuting_totals_2021"], code)
        if "csu_commuting_totals_2021" in paths
        else None
    )
    summary, flows = analyse(code, outbound, inbound, names, census_totals)

    issues = []
    if territory_change:
        issues.append(
            {
                "check": "territory_since_census",
                "status": STATUS_LIMITED,
                "detail": territory_change,
            }
        )
    if invalid:
        issues.append(
            {
                "check": "row_validity",
                "status": STATUS_LIMITED,
                "detail": f"{invalid} rows with missing, negative or inconsistent values excluded",
            }
        )
    if "csu_commuting_totals_2021" in paths:
        issues += reconcile(summary, census_totals)
    else:
        issues.append(
            {
                "check": "census_totals_reconciliation",
                "status": STATUS_UNAVAILABLE,
                "detail": failures["csu_commuting_totals_2021"]["reason_class"],
            }
        )
    reconciled = not any(issue["check"] == "census_totals_reconciliation" for issue in issues)
    if not reconciled or invalid or territory_change:
        for row in summary:
            if row["status"] != STATUS_UNAVAILABLE:
                row["status"] = STATUS_LIMITED
    unnamed = sorted(
        {row["municipality_code"] for row in flows if row["name_source"] != "territory_register"}
    )
    if unnamed:
        issues.append(
            {
                "check": "official_names",
                "status": STATUS_LIMITED,
                "detail": f"{len(unnamed)} municipalities not in the current territory register",
            }
        )

    territory_name, territory_spec, territory_record = territory
    records[territory_name] = territory_record
    specs[territory_name] = territory_spec
    source_ids = [name for name in records if name != "csu_commuting_flows_2021_schema"]
    evidence = build_evidence(municipality, summary, flows, source_ids)
    state = "complete_with_limitations"
    validation = {
        "municipality": municipality,
        "status": state,
        "issues": issues,
        "census_totals_reconciled": reconciled,
        "limitations": list(LIMITATIONS),
        "unavailable_sources": sorted(failures),
        "reference_dates": {"census": CENSUS_DATE},
        "territory_since_census": territory_change or "unchanged_name_and_district",
        "counts": {
            "outbound_destinations": sum(1 for row in flows if row["direction"] == "outbound"),
            "inbound_origins": sum(1 for row in flows if row["direction"] == "inbound"),
            "invalid_rows": invalid,
        },
        "web_publication": "not_implemented",
        "publication_approval": "pending",
    }
    parameters = {
        "analytical_contract_version": CONTRACT_VERSION,
        "municipality": municipality,
        "census_date": CENSUS_DATE,
        "categories": CATEGORIES,
        "totals_category_codes": TOTALS_CATEGORY_CODES,
    }
    identity = {
        "kind": KIND,
        "contract_version": CONTRACT_VERSION,
        "municipality": municipality,
        "parameters": parameters,
        "sources": {name: record["sha256"] for name, record in sorted(records.items())},
        "unavailable_sources": {name: failures[name]["reason_class"] for name in sorted(failures)},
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
                for name, record in sorted(records.items())
            },
            "rejected_or_unavailable": {name: failures[name] for name in sorted(failures)},
        },
    )
    _write_json(result_dir / "validation.json", validation)
    _write_json(result_dir / "evidence.json", evidence)
    _write_csv(result_dir / "commuting_summary.csv", CSV_FIELDS["commuting_summary.csv"], summary)
    _write_csv(result_dir / "commuting_flows.csv", CSV_FIELDS["commuting_flows.csv"], flows)
    (result_dir / "report.md").write_text(_report(municipality, summary, flows), encoding="utf-8")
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
