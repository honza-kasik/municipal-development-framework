"""Municipal waste: quantities, separation, net contribution and peers (issue #74).

* **Quantities.** Annual municipal indicators of the Ministry of the Environment (VISOH2),
  republished for all municipalities by Odpady v datech (INCIEN, CC BY 4.0) as an adjusted
  panel and a list of every adjustment.  Reported quantities are the adjusted ones plus the
  listed differences.  Both are kept: adjusted values serve comparison, reported values
  show what the municipality declared.
* **Money.** MONITOR FIN 2-12 M, actual amounts: current expenditure on paragraphs 372x,
  waste fees (items 1337, 1340, 1345) and other non-tax revenue on 372x.  The net operating
  contribution is expenditure minus both revenues; capital expenditure stays separate.
* **Population.** One denominator for kilograms and crowns: residents on 1 January of the
  year, as used by the ministry.
* **Peers.** Similar-sized municipalities selected as in the population-peers domain, but the
  radius may grow across the whole country so that large cities have peers too.

A missing or unusable report is unavailable, never zero.  Costs of a municipality that funds
a contributory organisation for municipal services may be incomplete and are flagged.
"""

from __future__ import annotations

import csv
import io
import json
import math
import platform
import re
import shutil
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path
from xml.etree import ElementTree

import duckdb

from municipal_framework import dependencies
from municipal_framework import population_peers as peers
from municipal_framework.cz import finance_ingest, finance_sources, normalize
from municipal_framework.cz.demography_sources import acquire, catalogue, identify
from municipal_framework.services import _acquire_dated, _month_end_candidates

KIND = "waste"
CONTRACT_VERSION = "1.0.0"
EXECUTION_METADATA_FILE = "execution.json"
DEFAULT_OUT = Path("runs/waste")
DEFAULT_CACHE = Path(".municipal-cache/cz-waste")
DEFAULT_DEMOGRAPHY_CACHE = Path(".municipal-cache/cz-demography")
DEFAULT_FINANCE_CACHE = Path(".municipal-cache/cz-finance")
STATUS_VALIDATED = peers.STATUS_VALIDATED
STATUS_LIMITED = peers.STATUS_LIMITED
STATUS_UNAVAILABLE = peers.STATUS_UNAVAILABLE

# Years covered by the pinned edition below.
FIRST_YEAR, LAST_YEAR = 2021, 2024
EDITION = "2026-11-21"
_BASE_URL = f"https://odpadyvdatech.cz/data-ke-stazeni/vydani-2024/{EDITION}"
_COMMON_SPEC = {
    "provider": "Odpady v datech (INCIEN); original data: Ministry of the Environment, VISOH2",
    "documentation": "https://odpadyvdatech.cz/metodika.html#korekce-dat",
    "reference_period": "2021-2024",
    "revision_status": f"Republished edition {EDITION}; exact bytes pinned on retrieval",
    "license": "CC BY 4.0, Odpady v datech (INCIEN)",
}
SOURCES = {
    "waste_panel": {
        **_COMMON_SPEC,
        "url": f"{_BASE_URL}/panel.zip",
        "limitations": "Adjusted annual quantities; adjustments are listed separately.",
    },
    "waste_corrections": {
        **_COMMON_SPEC,
        "url": f"{_BASE_URL}/korekce_2024.csv",
        "limitations": "Reported and used quantity of every adjusted waste code.",
    },
}

# metric: (label, panel column, waste catalogue codes whose adjustment changes the column)
_PAPER, _PLASTIC = {"200101", "150101"}, {"200139", "150102"}
_GLASS, _METAL = {"200102", "150107"}, {"200140", "150104"}
QUANTITIES = {
    "municipal_waste": ("Komunální odpad celkem", "prodT_komunalni", None),
    "mixed_waste": ("Směsný komunální odpad", "prodT_smesny", {"200301"}),
    "bulky_waste": ("Objemný odpad", "prodT_objemny", {"200307"}),
    "separated_materials": (
        "Vytříděný papír, plast, sklo a kov",
        "sepT_ppsk",
        _PAPER | _PLASTIC | _GLASS | _METAL,
    ),
    "paper": ("Vytříděný papír", "sepT_papir", _PAPER),
    "plastic": ("Vytříděný plast", "sepT_plast", _PLASTIC),
    "glass": ("Vytříděné sklo", "sepT_sklo", _GLASS),
    "metal": ("Vytříděný kov", "sepT_kov", _METAL),
    "bio_waste": ("Vytříděný bioodpad", "sepT_bio", {"200108", "200201", "200125"}),
    "textile": ("Vytříděný textil", "sepT_textil", {"200110", "200111"}),
}
MONEY = {
    "current_expenditure": "Běžné výdaje na odpady",
    "fees": "Vybrané poplatky za odpady",
    "other_revenue": "Ostatní příjmy z odpadů",
    "net_contribution": "Čistý provozní doplatek obce",
}
FEE_ITEMS = ("1337", "1340", "1345")
# Municipal services under which a municipality may fund its own organisation: roads, housing,
# lighting, cemeteries, other municipal services and public greenery.
SERVICE_PARAGRAPHS = (
    "2212", "2219", "3612", "3613", "3631", "3632", "3633", "3635", "3636", "3639", "3745",
)
SERVICE_ITEM = "5331"
# Below this share of the waste revenue the budget evidently does not show the waste costs.
MIN_COST_COVERAGE = 0.5
# Size matters more than distance for waste, so the search may reach across the country.
MAX_RADIUS_KM = 500.0
# Adjustments that replace a value by an estimate; the others only remove waste.
ESTIMATING = {"nepravdepodobna_hodnota", "chybejici_slozky", "vykyv_smesneho"}
REMOVING = {"povodnovy_odpad", "nezapocteno_mzp", "elektro_baterie"}

METRICS = {
    **{f"{key}_kg": f"{label} (kg na obyvatele)" for key, (label, _c, _k) in QUANTITIES.items()},
    "sorting_rate": "Oficiální míra třídění (%)",
    **{f"{key}_czk": f"{label} (Kč na obyvatele)" for key, label in MONEY.items()},
}


def metric_unit(metric):
    if metric == "sorting_rate":
        return "percent"
    return "kg_per_resident" if metric.endswith("_kg") else "CZK_per_resident"


ANALYTICAL_OUTPUT_FILES = (
    "parameters.json",
    "run_identity.json",
    "sources.json",
    "validation.json",
    "evidence.json",
    "peer_membership.csv",
    "waste_quantities.csv",
    "waste_corrections.csv",
    "waste_finance.csv",
    "waste_comparison.csv",
    "report.md",
)
_WHO = ("municipality_code", "municipality_name", "role", "year")
CSV_FIELDS = {
    "peer_membership.csv": peers.CSV_FIELDS["peer_membership.csv"],
    "waste_quantities.csv": (
        *_WHO,
        "population",
        "metric",
        "metric_label",
        "reported_t",
        "adjusted_t",
        "reported_kg_per_resident",
        "adjusted_kg_per_resident",
        "adjustment",
        "status",
        "reason",
    ),
    "waste_corrections.csv": (
        *_WHO,
        "waste_code",
        "waste_name",
        "correction",
        "effect",
        "reported_t",
        "used_t",
    ),
    "waste_finance.csv": (
        *_WHO,
        "population",
        *(f"{key}_czk" for key in MONEY),
        *(f"{key}_czk_per_resident" for key in MONEY),
        "purchased_services_czk",
        "purchased_services_share_pct",
        "capital_expenditure_czk",
        "service_organisation_contribution_czk",
        "status",
        "limitations",
    ),
    "waste_comparison.csv": (
        *peers.CSV_FIELDS["peer_comparison.csv"],
        "peers_with_possibly_incomplete_costs",
    ),
}
COSTS_INCOMPLETE = "costs_may_be_hidden_in_service_organisation"
COSTS_NOT_VISIBLE = "costs_not_visible_in_waste_paragraphs"
REVENUE_HIGHER = "revenue_higher_than_expenditure"
NO_FEE = "no_fee_recorded"
LIMITATIONS = (
    "descriptive_comparison_not_causal_explanation",
    "change_in_reported_quantity_is_not_a_change_in_household_behaviour",
    "reported_quantities_may_include_waste_of_businesses_and_one_off_events",
    "adjusted_quantities_follow_the_publisher_method",
    "official_sorting_rate_is_not_adjusted",
    "costs_cover_budget_paragraphs_372x_only",
    "no_cost_per_tonne_and_no_efficiency_of_collection",
)


# --------------------------------------------------------------------------- quantities


def _amount(text, field):
    text = (text or "").strip()
    if not text:
        return None
    value = float(text)
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"Invalid waste value {text!r} in {field}")
    return value


def _require(reader, columns, name):
    if reader.fieldnames is None or not set(columns) <= set(reader.fieldnames):
        raise ValueError(f"Unexpected schema of {name}")


def load_panel(path):
    """(municipality, year) → population, official sorting rate and adjusted tonnes."""
    columns = {metric: column for metric, (_l, column, _k) in QUANTITIES.items()}
    result = {}
    with zipfile.ZipFile(path) as archive:
        members = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        if len(members) != 1:
            raise ValueError("The waste panel must contain exactly one CSV file")
        with archive.open(members[0]) as raw:
            reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig", newline=""))
            _require(
                reader,
                ("kod_obec", "rok", "population", "mira_oficialni", "dira", *columns.values()),
                "the waste panel",
            )
            for row in reader:
                key = row["kod_obec"].strip(), int(row["rok"])
                if not normalize.valid_code(key[0]):
                    raise ValueError(f"Invalid municipality code {key[0]!r} in the waste panel")
                if key in result:
                    raise ValueError(f"Duplicate waste panel record {key}")
                rejected = row["dira"].strip() == "True"
                tonnes = {
                    metric: None if rejected else _amount(row[column], column)
                    for metric, column in columns.items()
                }
                # The rate of an implausible zero report (100 %) is as unusable as its tonnes.
                rated = tonnes["municipal_waste"] and tonnes["mixed_waste"]
                result[key] = {
                    "population": _amount(row["population"], "population"),
                    "sorting_rate": _amount(row["mira_oficialni"], "mira_oficialni")
                    if rated
                    else None,
                    "rejected": rejected,
                    "tonnes": tonnes,
                }
    if not result:
        raise ValueError("The waste panel is empty")
    return result


def load_corrections(path):
    """(municipality, year) → adjustments of single waste codes."""
    result = {}
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        _require(
            reader,
            ("kod_obec", "rok", "druh", "kat", "slozka", "vykazano_t", "pouzito_t"),
            "the list of waste corrections",
        )
        for row in reader:
            if row["druh"] not in ESTIMATING | REMOVING:
                raise ValueError(f"Unknown waste correction {row['druh']!r}")
            result.setdefault((row["kod_obec"].strip(), int(row["rok"])), []).append(
                {
                    "correction": row["druh"],
                    "effect": "estimated" if row["druh"] in ESTIMATING else "removed",
                    "waste_code": row["kat"].strip(),
                    "waste_name": row["slozka"].strip(),
                    "reported_t": _amount(row["vykazano_t"], "vykazano_t"),
                    "used_t": _amount(row["pouzito_t"], "pouzito_t"),
                }
            )
    return result


def quantity_rows(who, record, corrections, year):
    """Reported and adjusted quantities of one municipality and year."""
    rows = []
    for metric, (label, _column, codes) in QUANTITIES.items():
        adjusted = record["tonnes"][metric] if record else None
        reported, adjustment, reason = adjusted, "", None
        if record is None:
            reason = "municipality_not_in_source"
        elif record["rejected"]:
            reason = "report_incomplete_according_to_publisher"
        elif adjusted is None:
            reason = "value_missing_in_source"
        else:
            relevant = [c for c in corrections if codes is None or c["waste_code"] in codes]
            reported = adjusted + sum(c["reported_t"] - c["used_t"] for c in relevant)
            if reported < -1e-6:
                raise ValueError(f"Negative reported {metric} for {who[0]} in {year}")
            reported = max(reported, 0.0)
            adjustment = ";".join(sorted({c["effect"] for c in relevant}))
            if metric in ("municipal_waste", "mixed_waste") and adjusted == 0:
                adjusted = reported = None
                reason = "zero_report_is_not_plausible"
        population = record["population"] if record else None
        if adjusted is not None and not population:
            reason = "population_missing"
        usable = adjusted is not None and bool(population)
        rows.append(
            {
                **dict(zip(_WHO, (*who, year), strict=True)),
                "population": None if population is None else int(population),
                "metric": metric,
                "metric_label": label,
                "reported_t": peers._round(reported),
                "adjusted_t": peers._round(adjusted),
                "reported_kg_per_resident": peers._round(1000 * reported / population)
                if usable
                else None,
                "adjusted_kg_per_resident": peers._round(1000 * adjusted / population)
                if usable
                else None,
                "adjustment": adjustment,
                "status": STATUS_UNAVAILABLE
                if not usable
                else STATUS_LIMITED
                if adjustment
                else STATUS_VALIDATED,
                "reason": reason,
            }
        )
    return rows


# --------------------------------------------------------------------------- money


def waste_accounts(db):
    """Actual waste revenue and expenditure by municipality from the loaded FINM201 table.

    Returns the accounts and the municipalities rejected for duplicate budget lines.  A
    measure with a blank amount in one of its lines is None, never a partial sum.
    """
    fees = ", ".join(f"'{item}'" for item in FEE_ITEMS)
    services = ", ".join(f"'{paragraph}'" for paragraph in SERVICE_PARAGRAPHS)
    revenue, spending = "part='000100'", "part='000200'"
    waste = "paragraph LIKE '372_'"
    rejected = {
        code
        for (code,) in db.execute(
            "SELECT DISTINCT municipality_code FROM (SELECT municipality_code FROM FINM201 "
            "GROUP BY municipality_code, part, item_type, paragraph, item HAVING count(*) > 1)"
        ).fetchall()
    }
    measures = {
        "current_expenditure": f"{spending} AND {waste} AND item LIKE '5%'",
        "fees": f"{revenue} AND item IN ({fees})",
        "other_revenue": f"{revenue} AND {waste} AND item LIKE '2%'",
        "capital_expenditure": f"{spending} AND {waste} AND item LIKE '6%'",
        "service_organisation_contribution": f"{spending} AND paragraph IN ({services}) "
        f"AND item='{SERVICE_ITEM}'",
        "purchased_services": f"{spending} AND {waste} AND item LIKE '516%'",
    }
    columns = ", ".join(
        f"CASE WHEN count(*) FILTER ({rule} AND actual IS NULL) = 0 "
        f"THEN coalesce(sum(actual) FILTER ({rule}), 0) END"
        for rule in measures.values()
    )
    result = {}
    for code, *values in db.execute(
        f"SELECT municipality_code, {columns} FROM FINM201 GROUP BY 1"
    ).fetchall():
        if code in rejected:
            continue
        account = {
            key: None if value is None else float(value)
            for key, value in zip(measures, values, strict=True)
        }
        parts = [account[key] for key in ("current_expenditure", "fees", "other_revenue")]
        account["net_contribution"] = (
            None if None in parts else parts[0] - parts[1] - parts[2]
        )
        result[code] = account
    return result, rejected


def finance_row(who, year, population, account, failure):
    """Costs of one municipality and year; no recorded expenditure is not a zero cost.

    The budget does not show the costs when they are below half of the waste revenue, or below
    the revenue in a municipality that funds a service organisation.  Expenditure and the net
    contribution are then unavailable, while the revenue stays usable.
    """
    limitations = []
    known = account is not None
    account = account or {}
    spent = account.get("current_expenditure")
    if not known:
        limitations.append(failure or "budget_not_available")
    elif None in account.values():
        limitations.append("budget_amount_missing")
    if known and spent is not None and spent <= 0:
        limitations.append("no_current_expenditure_on_waste_paragraphs")
    if (account.get("service_organisation_contribution") or 0) > 0:
        limitations.append(COSTS_INCOMPLETE)
    costs_known = bool(spent and spent > 0)
    net = account.get("net_contribution")
    if costs_known and net is not None and net < 0:
        if COSTS_INCOMPLETE in limitations or spent < MIN_COST_COVERAGE * (spent - net):
            limitations.append(COSTS_NOT_VISIBLE)
            costs_known = False
        else:
            limitations.append(REVENUE_HIGHER)
    if account.get("fees") == 0:
        limitations.append(NO_FEE)
    if known and not population:
        limitations.append("population_missing")
    row = {
        **dict(zip(_WHO, (*who, year), strict=True)),
        "population": None if population is None else int(population),
        **{
            f"{key}_czk": None if account.get(key) is None else round(account[key], 2)
            for key in ("capital_expenditure", "service_organisation_contribution")
        },
        "limitations": ";".join(limitations),
    }
    for key in MONEY:
        value = account.get(key) if key in ("fees", "other_revenue") or costs_known else None
        row[f"{key}_czk"] = None if value is None else round(value, 2)
        row[f"{key}_czk_per_resident"] = (
            None if value is None or not population else peers._round(value / population)
        )
    # How the visible costs are booked: mostly invoices, or paid in another way.
    purchased = account["purchased_services"] if costs_known else None
    row["purchased_services_czk"] = None if purchased is None else round(purchased, 2)
    row["purchased_services_share_pct"] = (
        None
        if purchased is None
        else peers._round(100 * purchased / account["current_expenditure"])
    )
    row["status"] = (
        STATUS_UNAVAILABLE
        if not known or not population
        else STATUS_LIMITED
        if limitations
        else STATUS_VALIDATED
    )
    return row


def _registry(path, codes, years):
    """Accounting entities; a municipality with an invalid record is left out, not the rest."""
    usable, rejected = set(codes), set()
    while usable:
        try:
            return finance_ingest.accounting_map(path, usable, years)[0], rejected
        except ValueError as error:
            named = usable & set(re.findall(r"\b\d{6}\b", str(error)))
            if len(named) != 1:
                break
            usable -= named
            rejected |= named
        except (OSError, ElementTree.ParseError):
            break
    return None, set(codes)


def load_accounts(paths, codes, years):
    """Budget accounts by (municipality, year) and the reasons for what is unavailable.

    A reason is keyed by the year when the source fails, or by (municipality, year) when only
    the record of one municipality is unusable.
    """
    accounts, failures = {}, {}
    if "monitor_ucjed" not in paths:
        return accounts, dict.fromkeys(years, "accounting_registry_unavailable")
    registry, rejected = _registry(paths["monitor_ucjed"], codes, years)
    if registry is None:
        return accounts, dict.fromkeys(years, "accounting_registry_rejected")
    for code in rejected:
        failures.update({(code, year): "accounting_record_rejected" for year in years})
    with duckdb.connect() as db:
        finance_ingest.prepare_connection(db)
        for year in years:
            source = paths.get(f"monitor_finm_{year}")
            if source is None:
                failures[year] = "budget_source_unavailable"
                continue
            entities = [
                [code, *entity] for (when, code), entity in sorted(registry.items()) if when == year
            ]
            if not entities:
                failures[year] = "accounting_entity_missing"
                continue
            db.execute("DELETE FROM entity")
            db.executemany("INSERT INTO entity VALUES (?, ?, ?)", entities)
            try:
                finance_ingest.load_archive(db, source, "FINM", year)
                found, duplicated = waste_accounts(db)
                accounts.update({(code, year): account for code, account in found.items()})
                failures.update(
                    {(code, year): "duplicate_budget_lines" for code in duplicated}
                )
            except (ValueError, OSError, KeyError, zipfile.BadZipFile, duckdb.Error):
                failures[year] = "budget_source_rejected"
    return accounts, failures


# --------------------------------------------------------------------------- comparison


def metric_values(quantities, finance, panel):
    """metric → year → municipality → (value, status) from the detailed rows."""
    values = {metric: {} for metric in METRICS}

    def put(metric, row, value, status):
        values[metric].setdefault(row["year"], {})[row["municipality_code"]] = (value, status)

    for row in quantities:
        put(f"{row['metric']}_kg", row, row["adjusted_kg_per_resident"], row["status"])
    for row in finance:
        for key in MONEY:
            put(f"{key}_czk", row, row[f"{key}_czk_per_resident"], row["status"])
        record = panel.get((row["municipality_code"], row["year"]))
        rate = record["sorting_rate"] if record else None
        status = STATUS_UNAVAILABLE if rate is None else STATUS_VALIDATED
        put("sorting_rate", row, peers._round(rate), status)
    return values


def comparison_rows(focus, members, values, finance, years, options):
    codes = [row["municipality_code"] for row in members]
    flagged = {
        (row["municipality_code"], row["year"])
        for row in finance
        if COSTS_INCOMPLETE in row["limitations"]
    }
    rows = []
    for metric, label in METRICS.items():
        for year in years:
            of_year = values[metric].get(year, {})
            focus_value, focus_status = of_year.get(focus, (None, STATUS_UNAVAILABLE))
            available = {
                code: of_year[code]
                for code in codes
                if of_year.get(code, (None, None))[0] is not None
            }
            lower = median = upper = None
            if len(available) >= options["distribution_threshold"]:
                lower, median, upper = peers._distribution([v for v, _s in available.values()])
                statistics = "distribution"
            else:
                statistics = "named_peers_only" if available else "unavailable"
            incomplete = (
                sum((code, year) in flagged for code in available)
                if metric_unit(metric) == "CZK_per_resident"
                else 0
            )
            if focus_value is None and not available:
                status = STATUS_UNAVAILABLE
            elif (
                focus_status != STATUS_VALIDATED
                or len(available) < len(codes)
                or any(s != STATUS_VALIDATED for _v, s in available.values())
            ):
                status = STATUS_LIMITED
            else:
                status = STATUS_VALIDATED
            rows.append(
                {
                    "metric": metric,
                    "metric_label": label,
                    "year": year,
                    "focus_value": focus_value,
                    "peer_count": len(available),
                    "peer_members": len(codes),
                    "peer_p25": peers._round(lower),
                    "peer_median": peers._round(median),
                    "peer_p75": peers._round(upper),
                    "statistics": statistics,
                    "status": status,
                    "peers_with_possibly_incomplete_costs": incomplete,
                }
            )
    return rows


def build_evidence(municipality, selection, quantities, finance, comparison, sources, state):
    """One finding for every published value, with the sources it depends on."""
    waste_ids, money_ids, peer_ids = sources
    findings = []

    def add(identifier, dataset, key, field, value, unit, status, ids, definition, year, day):
        if value is None:
            return
        findings.append(
            {
                "id": f"WASTE-{identifier}".upper().replace("_", "-"),
                "dataset": dataset,
                "row_key": key,
                "field": field,
                "value": value,
                "unit": unit,
                "status": status,
                "source_ids": sorted(set(ids)),
                "kind": "derived",
                "definition": definition,
                "reference_date": f"{year}-{day}",
                "year": year,
            }
        )

    add(
        "SELECTION", "peer_membership.csv", "selection", "peer_count",
        selection.get("peer_count"), "municipalities",
        STATUS_VALIDATED if selection.get("status") == "ok" else STATUS_LIMITED,
        peer_ids, "Počet podobně velkých obcí ve srovnání", selection["baseline_year"], "12-31",
    )
    for row in quantities:
        code, year = row["municipality_code"], row["year"]
        for field, unit in (
            ("reported_t", "t"),
            ("adjusted_t", "t"),
            ("reported_kg_per_resident", "kg_per_resident"),
            ("adjusted_kg_per_resident", "kg_per_resident"),
        ):
            if row["status"] != STATUS_UNAVAILABLE:
                add(
                    f"{code}-{row['metric']}-{year}-{field}", "waste_quantities.csv",
                    f"{code}:{year}:{row['metric']}", field, row[field], unit, row["status"],
                    waste_ids, f"{row['metric_label']} – {row['municipality_name']} ({year})",
                    year, "12-31",
                )
    for row in finance:
        code, year = row["municipality_code"], row["year"]
        for key, label in MONEY.items():
            for field, unit in (
                (f"{key}_czk", "CZK"),
                (f"{key}_czk_per_resident", "CZK_per_resident"),
            ):
                if row["status"] != STATUS_UNAVAILABLE:
                    ids = [*money_ids[year], *(waste_ids if "per" in unit else ())]
                    add(
                        f"{code}-{year}-{field}", "waste_finance.csv", f"{code}:{year}", field,
                        row[field], unit, row["status"], ids,
                        f"{label} – {row['municipality_name']} ({year})", year, "12-31",
                    )
        for field, unit, label in (
            ("purchased_services_czk", "CZK", "Nakoupené služby v oblasti odpadů"),
            ("purchased_services_share_pct", "percent", "Podíl nakoupených služeb na výdajích"),
        ):
            if row["status"] != STATUS_UNAVAILABLE:
                add(
                    f"{code}-{year}-{field}", "waste_finance.csv", f"{code}:{year}", field,
                    row[field], unit, row["status"], money_ids[year],
                    f"{label} – {row['municipality_name']} ({year})", year, "12-31",
                )
    for row in comparison:
        year, money = row["year"], metric_unit(row["metric"]) == "CZK_per_resident"
        for field in ("focus_value", "peer_p25", "peer_median", "peer_p75"):
            ids = [*waste_ids, *(money_ids[year] if money else ())]
            add(
                f"COMPARISON-{row['metric']}-{year}-{field}", "waste_comparison.csv",
                f"{row['metric']}:{year}", field, row[field], metric_unit(row["metric"]),
                row["status"], ids if field == "focus_value" else [*ids, *peer_ids],
                f"{row['metric_label']} ({year}, {field})", year, "12-31",
            )
    identifiers = [item["id"] for item in findings]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("Duplicate waste evidence identifiers")
    return {
        "municipality": municipality,
        "status": state,
        "findings": findings,
        "limitations": list(LIMITATIONS),
    }


def _report(municipality, selection, comparison, corrections, finance, years, territory):
    def cell(value):
        return "—" if value is None else f"{value:,.1f}".replace(",", " ").replace(".", ",")

    last = years[-1]
    count = selection.get("peer_count", 0)
    compared = (
        f"Podobně velké obce do {selection['effective_radius_km']:g} km: {count}."
        if count
        else f"Do {selection['effective_radius_km']:g} km není žádná podobně velká obec."
        if selection.get("status") == "below_minimum_peers"
        else "Srovnávací obce nejsou k dispozici."
    )
    lines = [
        f"# Odpady: {municipality['name']} ({municipality['code']})",
        "",
        f"{compared} Množství jsou po opravách vydavatele dat, míra třídění je oficiální.",
        "",
        f"| Ukazatel | {' | '.join(str(year) for year in years)} | Medián obcí {last} |",
        "| --- |" + " ---: |" * (len(years) + 1),
    ]
    for metric, label in METRICS.items():
        rows = {row["year"]: row for row in comparison if row["metric"] == metric}
        cells = " | ".join(cell(rows[year]["focus_value"]) for year in years)
        lines.append(f"| {label} | {cells} | {cell(rows[last]['peer_median'])} |")
    own_costs = {row["year"]: row["limitations"] for row in finance if row["role"] == "focus"}
    hidden = [str(year) for year in years if COSTS_INCOMPLETE in own_costs[year]]
    unseen = [str(year) for year in years if COSTS_NOT_VISIBLE in own_costs[year]]
    notes = []
    if territory:
        notes.append(f"Území obce se v období změnilo nebo ho nejde ověřit ({territory}).")
    if hidden:
        notes.append(
            f"Doplatek obce může být vyšší ({', '.join(hidden)}): obec platí příspěvek vlastní "
            "organizaci na komunální služby a rozpočet neuvádí, jestli z něj hradí i odpady."
        )
    if unseen:
        notes.append(
            f"Výdaje na odpady nejsou v odpadových položkách rozpočtu vidět "
            f"({', '.join(unseen)}), "
            "doplatek proto neuvádíme."
        )
    if higher := [str(year) for year in years if REVENUE_HIGHER in own_costs[year]]:
        notes.append(
            f"Příjmy z odpadů byly vyšší než výdaje ({', '.join(higher)}), doplatek je proto "
            "záporný. Důvod rozpočet neuvádí, může jít i o platby za jiný rok."
        )
    if no_fee := [str(year) for year in years if NO_FEE in own_costs[year]]:
        notes.append(
            f"Rozpočet neuvádí žádný poplatek za odpady ({', '.join(no_fee)}). Neznamená to, že "
            "je svoz zdarma: obyvatelé mohou platit jinak, například za službu."
        )
    flagged = next(
        row["peers_with_possibly_incomplete_costs"]
        for row in comparison
        if row["metric"] == "net_contribution_czk" and row["year"] == last
    )
    if flagged:
        notes.append(
            "Některé obce platí příspěvek vlastní organizaci, ze kterého může jít i část nákladů "
            f"na odpady. Počet srovnávaných obcí, u kterých proto může být doplatek vyšší "
            f"({last}): {flagged}."
        )
    if notes:
        lines += ["", "## Na co pozor", "", *(f"- {note}" for note in notes)]
    own = [row for row in corrections if row["role"] == "focus"]
    if own:
        lines += ["", "## Opravy hlášených množství", ""]
        lines += [
            f"- {row['year']}: {row['waste_name']} ({row['waste_code']}), hlášeno "
            f"{cell(row['reported_t'])} t, započteno {cell(row['used_t'])} t "
            f"({row['correction']})"
            for row in own
        ]
    lines += ["", "Omezení: " + ", ".join(LIMITATIONS), ""]
    return "\n".join(lines)


# --------------------------------------------------------------------------- run


def peer_options(**overrides):
    """Peer selection settings; waste may search for peers across the whole country."""
    if overrides.get("max_radius_km") is None:
        overrides["max_radius_km"] = MAX_RADIUS_KM
    return peers._options(**overrides)


def _code_hashes():
    root = Path(__file__).resolve().parent
    names = (
        "waste.py",
        "population_peers.py",
        "finance_peers.py",
        "dependencies.py",
        "cz/normalize.py",
        "cz/demography_sources.py",
        "cz/finance_ingest.py",
        "cz/finance_sources.py",
    )
    return {name: peers._sha256(root / name) for name in names if (root / name).is_file()}


def run(
    query,
    *,
    district=None,
    first=FIRST_YEAR,
    last=None,
    out=DEFAULT_OUT,
    cache=DEFAULT_CACHE,
    demography_cache=DEFAULT_DEMOGRAPHY_CACHE,
    finance_cache=DEFAULT_FINANCE_CACHE,
    offline=False,
    refresh=False,
    radius_km=None,
    max_radius_km=None,
    min_peers=None,
    distribution_threshold=None,
    today=None,
):
    """Write a verified waste run for one municipality and its peers."""
    if offline and refresh:
        raise ValueError("--offline and --refresh are mutually exclusive")
    today = today or date.today()
    options = peer_options(
        radius_km=radius_km,
        max_radius_km=max_radius_km,
        min_peers=min_peers,
        distribution_threshold=distribution_threshold,
    )
    out, mode = Path(out), {"offline": offline, "refresh": refresh}
    paths, records, missing = acquire(SOURCES, Path(cache), **mode)
    if missing:
        raise ValueError(f"Waste data are unavailable: {missing}")
    panel = load_panel(paths["waste_panel"])
    corrections = load_corrections(paths["waste_corrections"])
    covered = sorted({year for _code, year in panel})
    first, last = int(first), covered[-1] if last is None else int(last)
    if not covered[0] <= first < last <= covered[-1]:
        raise ValueError(
            f"Waste data cover {covered[0]}-{covered[-1]}; request at least two of these years"
        )
    years = list(range(first, last + 1))

    config = catalogue(first, last)
    names = ["mos_territories", "mos_indicators", *(f"mos_{year}" for year in years)]
    mos_specs = {name: config[name] for name in names}
    mos_paths, mos_records, mos_missing = acquire(mos_specs, Path(demography_cache), **mode)
    for required in ("mos_territories", "mos_indicators", f"mos_{first}"):
        if required not in mos_paths:
            raise ValueError(f"ČSÚ MOS source {required} is unavailable: {mos_missing[required]}")
    territories = normalize.territory_years(mos_paths["mos_territories"], first, last)
    municipality = identify(territories, query, district, last)
    code = str(municipality["code"])
    ruian_name, ruian_spec, ruian_record, ruian_path, ruian_failures = _acquire_dated(
        Path(demography_cache), peers.RUIAN_PREFIX, _month_end_candidates(today),
        peers.ruian_state_spec, **mode,
    )
    if ruian_path is None:
        raise ValueError(f"RÚIAN definition points are unavailable: {ruian_failures}")
    points, _header = peers.load_definition_points(ruian_path)
    values, mapping_issues, _unavailable = peers.load_mos(mos_paths, territories, first, last)
    selection, candidates = peers.select_peers(
        code, territories, values, points, first, last, options
    )
    members = [row for row in candidates if row["membership"] == "member"]
    everyone = [(code, municipality["name"], "focus")] + [
        (row["municipality_code"], row["municipality_name"], "peer") for row in members
    ]

    finance_config = finance_sources.catalogue(first, last)
    money_specs = {
        name: finance_config[name]
        for name in ("monitor_ucjed", *(f"monitor_finm_{year}" for year in years))
    }
    money_paths, money_records, money_missing = acquire(money_specs, Path(finance_cache), **mode)
    accounts, account_failures = load_accounts(
        money_paths, [who[0] for who in everyone], years
    )

    quantities, finance, correction_rows = [], [], []
    for who in everyone:
        for year in years:
            key = who[0], year
            record, changes = panel.get(key), corrections.get(key, [])
            quantities += quantity_rows(who, record, changes, year)
            finance.append(
                finance_row(
                    who, year, record["population"] if record else None, accounts.get(key),
                    account_failures.get(key, account_failures.get(year)),
                )
            )
            correction_rows += [
                {**dict(zip(_WHO, (*who, year), strict=True)), **change} for change in changes
            ]
    focus_reason, focus_year, _revision, _administrative = peers.territory_history(
        code, territories, values, first, last, options["area_break_pct"]
    )
    if focus_reason:
        for row in (*quantities, *finance):
            if row["role"] == "focus" and row["status"] == STATUS_VALIDATED:
                row["status"] = STATUS_LIMITED
    comparison = comparison_rows(
        code, members, metric_values(quantities, finance, panel), finance, years, options
    )

    if focus_reason:
        for row in comparison:
            if row["status"] == STATUS_VALIDATED:
                row["status"] = STATUS_LIMITED

    issues = [
        {"check": "mos_indicator_mapping", "status": STATUS_LIMITED, "detail": issue}
        for issue in mapping_issues
    ]
    issues += [
        {"check": "source", "status": STATUS_LIMITED, "detail": f"{name}: {reason}"}
        for name, reason in sorted({**mos_missing, **money_missing}.items())
    ]
    issues += [
        {"check": "budget_year", "status": STATUS_UNAVAILABLE, "year": year, "detail": reason}
        for year, reason in sorted((k, v) for k, v in account_failures.items() if k in years)
    ]
    issues += [
        {
            "check": "budget_record",
            "status": STATUS_LIMITED,
            "year": key[1],
            "municipality_code": key[0],
            "detail": reason,
        }
        for key, reason in sorted((k, v) for k, v in account_failures.items() if k not in years)
    ]
    if selection["status"] != "ok":
        issues.append(
            {"check": "peer_selection", "status": STATUS_LIMITED, "detail": selection["status"]}
        )
    if focus_reason:
        issues.append(
            {
                "check": "focus_territory",
                "status": STATUS_LIMITED,
                "year": focus_year,
                "detail": f"{focus_reason} ({focus_year})",
            }
        )
    for row in (*quantities, *finance):
        reason = row.get("reason") or row.get("limitations") or row.get("adjustment")
        if row["role"] == "focus" and reason:
            issues.append(
                {
                    "check": row.get("metric", "waste_costs"),
                    "status": row["status"],
                    "year": row["year"],
                    "detail": reason,
                }
            )
    # Independent check of the denominator against the ČSÚ stock one day earlier.
    for year in years[1:]:
        record = panel.get((code, year))
        stock = peers._number(values.get((code, year - 1), {}).get("population"))
        if record and record["population"] and stock:
            difference = abs(record["population"] - stock) / stock * 100
            if difference > 0.5:
                issues.append(
                    {
                        "check": "population_denominator",
                        "status": STATUS_LIMITED,
                        "year": year,
                        "detail": f"differs from the ČSÚ stock by {difference:.2f} %",
                    }
                )

    all_records = {**records, **mos_records, ruian_name: ruian_record, **money_records}
    specs = {**SOURCES, **mos_specs, ruian_name: ruian_spec, **money_specs}
    unavailable = {**mos_missing, **money_missing}
    state = "complete_with_limitations" if issues else "complete"
    evidence = build_evidence(
        municipality, selection, quantities, finance, comparison,
        (
            sorted(records),
            {
                year: [n for n in ("monitor_ucjed", f"monitor_finm_{year}") if n in money_records]
                for year in years
            },
            [*sorted(mos_records), ruian_name],
        ),
        state,
    )
    parameters = {
        "analytical_contract_version": CONTRACT_VERSION,
        "municipality": municipality,
        "first": first,
        "last": last,
        "options": options,
        "metrics": METRICS,
        "waste_edition": EDITION,
        "population_reference": "1 January of the year",
        "fee_items": list(FEE_ITEMS),
    }
    identity = {
        "kind": KIND,
        "contract_version": CONTRACT_VERSION,
        "municipality": municipality,
        "parameters": parameters,
        "sources": {name: record["sha256"] for name, record in sorted(all_records.items())},
        "unavailable_sources": sorted(unavailable),
        "code": _code_hashes(),
        "framework_version": peers._framework_version(),
    }
    fingerprint = peers._analytical_fingerprint(identity)
    existing = peers._verify_existing(out, fingerprint)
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
    documents = {
        "parameters.json": parameters,
        "run_identity.json": {**identity, "analytical_fingerprint": fingerprint},
        "sources.json": {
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
            "rejected_or_unavailable": {k: str(v) for k, v in sorted(unavailable.items())},
        },
        "validation.json": {
            "municipality": municipality,
            "status": state,
            "issues": issues,
            "peer_selection": selection,
            "unavailable_sources": sorted(unavailable),
            "limitations": list(LIMITATIONS),
            "window": {"first": first, "last": last},
            "counts": {
                "members": len(members),
                "focus_corrections": sum(r["role"] == "focus" for r in correction_rows),
                "peer_corrections": sum(r["role"] == "peer" for r in correction_rows),
            },
            "web_publication": "not_implemented",
            "publication_approval": "pending",
        },
        "evidence.json": evidence,
    }
    for name, value in documents.items():
        peers._write_json(result_dir / name, value)
    tables = {
        "peer_membership.csv": candidates,
        "waste_quantities.csv": quantities,
        "waste_corrections.csv": correction_rows,
        "waste_finance.csv": finance,
        "waste_comparison.csv": comparison,
    }
    for name, rows in tables.items():
        peers._write_csv(result_dir / name, CSV_FIELDS[name], rows)
    (result_dir / "report.md").write_text(
        _report(
            municipality, selection, comparison, correction_rows, finance, years, focus_year
        ),
        encoding="utf-8",
    )
    analytical_files = {name: peers._sha256(result_dir / name) for name in ANALYTICAL_OUTPUT_FILES}
    peers._write_json(
        result_dir / EXECUTION_METADATA_FILE,
        {
            "invocation": {"query": query, "district": district, **mode},
            "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "source_acquisition": {
                "records": all_records,
                "failures": json.loads(json.dumps({**unavailable, **ruian_failures}, default=str)),
            },
            "runtime": {"python": platform.python_version()},
        },
    )
    files = {
        **analytical_files,
        EXECUTION_METADATA_FILE: peers._sha256(result_dir / EXECUTION_METADATA_FILE),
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
    peers._write_json(out / "checkpoint.json", checkpoint)
    return {
        "state": state,
        "fingerprint": fingerprint,
        "result_directory": checkpoint["result_directory"],
    }, False
