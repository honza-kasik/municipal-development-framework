"""Run a municipal finance study from a place name and public Czech data."""

import hashlib
import json
import logging
import platform
import re
import zipfile
from collections import defaultdict
from datetime import date
from decimal import Decimal
from importlib.metadata import version
from importlib.resources import files
from pathlib import Path

import duckdb
import yaml

from municipal_framework import finance_metrics as metrics
from municipal_framework import finance_peers as peer_analysis
from municipal_framework.cz import finance_ingest
from municipal_framework.cz.demography_sources import acquire, write_json
from municipal_framework.cz.finance_sources import (
    FIRST_MONITOR_YEAR,
    POPULATION_INDICATOR,
    POPULATION_REFERENCE_DATE,
    catalogue,
    identify_municipality,
    load_cpi,
    load_population_table,
    municipality_directory,
)
from municipal_framework.diagnostics import write_csv
from municipal_framework.finance_metrics import (
    add_five_year_indicators,
    annual_record,
    cpi_factors,
    fiscal_metrics,
)
from municipal_framework.profile import sha256

STAGES = finance_ingest.AMOUNTS
LOG = logging.getLogger(__name__)
ACCEPTED_STATES = {"complete", "complete_with_limitations"}
REQUIRED_OUTPUT_FILES = {
    "annual.csv",
    "evidence.json",
    "validation.json",
    "sources.json",
    "run_identity.json",
    "parameters.json",
    "report.md",
}
REQUIRED_PEER_FILES = {
    "peer_members.csv",
    "peer_annual.csv",
    "peer_comparison.csv",
    "peer_period_summary.csv",
    "peer_validation.csv",
}
CORE_SUMMARY_ITEMS = ("4200", "4430")
CLASSIFICATION_PATH = files("municipal_framework").joinpath(
    "config/finance_classification.yaml"
)
EVIDENCE_FIELDS = (
    ("REVENUE", "total_revenue_czk_nominal", "observed", "CZK", "monitor_finm_{year}",
     "MONITOR FINM203 item 4200 actual (consolidated total revenue)"),
    ("EXPENDITURE", "total_expenditure_czk_nominal", "observed", "CZK",
     "monitor_finm_{year}", "MONITOR FINM203 item 4430 actual (consolidated total expenditure)"),
    ("BUDGET-BALANCE", "budget_balance_czk_nominal", "observed", "CZK", "monitor_finm_{year}",
     "MONITOR FINM203 item 4440 actual"),
    ("CURRENT-REVENUE", "current_revenue_czk_nominal", "calculated", "CZK",
     "monitor_finm_{year}", "total revenue less capital revenue and capital transfers"),
    ("CURRENT-EXPENDITURE", "current_expenditure_czk_nominal", "calculated", "CZK",
     "monitor_finm_{year}", "total expenditure less capital expenditure"),
    ("OPERATING-BALANCE", "operating_balance_czk_nominal", "calculated", "CZK",
     "monitor_finm_{year}", "current revenue less current expenditure"),
    ("OPERATING-BALANCE-AFTER-PRINCIPAL", "operating_balance_after_principal_czk_nominal",
     "calculated", "CZK", "monitor_finm_{year}",
     "operating balance less principal repayments (financing item 8xxx)"),
    ("CAPITAL-EXPENDITURE", "capital_expenditure_czk_nominal", "observed", "CZK",
     "monitor_finm_{year}", "MONITOR FINM203 item 4220 actual"),
    ("DEBT", "debt_balance_czk_nominal", "observed", "CZK", "monitor_rozv_{year}",
     "selected-account debt: sum of balance-sheet accounts "
     "(281, 282, 283, 289, 322, 326, 362, 451, 452, 453, 456, 457) only when "
     "all selected accounts are observed and non-null; not statutory fiscal-rule "
     "debt and account 459 is not included"),
    ("DEBT-SERVICE", "debt_service_czk_nominal", "calculated", "CZK",
     "monitor_finm_{year}", "interest item 5141 part 000200 plus principal repayments"),
    ("BANK-RESERVES", "bank_reserves_czk_nominal", "observed", "CZK", "monitor_finm_{year}",
     "MONITOR FINM204 account 6030 closing balance"),
    ("CAPEX-PER-CAPITA", "capital_expenditure_per_capita_nominal", "calculated",
     "CZK per person", "monitor_finm_{year}",
     "capital expenditure divided by the ČSÚ municipal population closing stock "
     "at 31 December"),
    ("DEBT-PCT-REVENUE", "debt_pct_current_revenue", "calculated", "percent",
     "monitor_rozv_{year}",
     "100 * selected-account debt balance / current revenue; only when complete"),
    ("OPERATING-MARGIN", "operating_margin_pct", "calculated", "percent",
     "monitor_finm_{year}", "100 * operating balance / current revenue"),
)


def json_ready(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {str(key): json_ready(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [json_ready(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def focus_audit_view(audit, code):
    bucket = (
        audit.get("check_summary", {})
        .get("by_municipality", {})
        .get(code)
    )
    if bucket is None:
        bucket = metrics.empty_audit_bucket()
    discrepancies = [
        item
        for item in audit.get("discrepancies", [])
        if item.get("municipality_code") == code
    ]
    copied = {}
    for table, groups in audit.get("copied_rows", {}).items():
        if code in groups:
            copied[table] = {code: groups[code]}
    return {
        "checks": bucket.get("checked", 0),
        "check_summary": bucket,
        "discrepancies": discrepancies,
        "copied_rows": copied,
        "balance_sheet_status": bucket.get("balance_sheet_status"),
        "balance_sheet_error": bucket.get("balance_sheet_error"),
        "local_errors": audit.get("local_errors", {}).get(code),
    }


def peer_audit_info(bucket):
    return {
        "audit_checked": bucket.get("checked", 0),
        "audit_passed": bucket.get("passed", 0),
        "audit_skipped": bucket.get("skipped", 0),
        "audit_failed": bucket.get("failed", 0),
        "audit_possible_rounding": bucket.get("possible_rounding", 0),
        "audit_skipped_reasons": ";".join(
            f"{reason}:{count}"
            for reason, count in sorted(bucket.get("skipped_reasons", {}).items())
        )
        or None,
    }


def peer_status_record(
    status,
    reason=None,
    validation_status="not_available",
    validation_reason=None,
    audit_info=None,
):
    return {
        "status": status,
        "reason": reason,
        "validation_status": validation_status,
        "validation_reason": validation_reason,
        "audit": audit_info or peer_audit_info({}),
    }


def load_classification(path=None):
    if path is None:
        content = CLASSIFICATION_PATH.read_text(encoding="utf-8")
        source = "packaged:src/municipal_framework/config/finance_classification.yaml"
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    else:
        path = Path(path)
        content = path.read_text(encoding="utf-8")
        source = str(path)
        digest = sha256(path)
    config = yaml.safe_load(content)
    if not isinstance(config, dict):
        raise ValueError("Finance classification configuration must be a mapping")
    classification_version = config.get("version")
    if not isinstance(classification_version, str) or not classification_version.strip():
        raise ValueError("Finance classification configuration needs a version")
    functions = config.get("functions")
    if not isinstance(functions, dict) or not functions:
        raise ValueError("Finance classification configuration needs functions")
    for name, rule in functions.items():
        if not isinstance(rule, dict):
            raise ValueError(f"Finance classification rule {name!r} must be a mapping")
        for key in ("codes", "prefixes", "exclude"):
            values = rule.get(key, [])
            if not isinstance(values, list) or any(
                not isinstance(value, str) for value in values
            ):
                raise ValueError(f"Finance classification {name}.{key} must be a string list")
        if not rule.get("codes") and not rule.get("prefixes"):
            raise ValueError(f"Finance classification rule {name!r} has no codes or prefixes")
        if any(not value.isdigit() for value in rule.get("codes", [])):
            raise ValueError(f"Finance classification rule {name!r} has non-numeric codes")
        if any(
            not value.isdigit() or not 1 <= len(value) <= 4
            for value in rule.get("prefixes", [])
        ):
            raise ValueError(f"Finance classification rule {name!r} has invalid prefixes")
    excluded = config.get("excluded_paragraphs", [])
    if not isinstance(excluded, list) or any(
        not isinstance(value, str) or not value.isdigit() for value in excluded
    ):
        raise ValueError("Finance classification excluded_paragraphs must be numeric strings")
    legal_basis = config.get("legal_basis")
    if not isinstance(legal_basis, list) or not legal_basis:
        raise ValueError("Finance classification configuration needs legal_basis regimes")
    for regime in legal_basis:
        if not isinstance(regime, dict):
            raise ValueError("Finance classification legal_basis entries must be mappings")
        for field in ("decree", "title", "valid_from", "valid_to"):
            if field not in regime:
                raise ValueError(f"Finance classification legal_basis entry lacks {field}")
        date.fromisoformat(regime["valid_from"])
        if regime["valid_to"] is not None:
            date.fromisoformat(regime["valid_to"])
    if not isinstance(config.get("mapping_note"), str) or not config["mapping_note"].strip():
        raise ValueError("Finance classification configuration needs mapping_note")
    return config, {"source": source, "sha256": digest, "version": classification_version}


def fingerprint(parameters, manifest, missing):
    package = Path(__file__).parent
    code = {
        source.relative_to(package).as_posix(): sha256(source)
        for source in sorted(
            [
                *package.rglob("*.py"),
                package / "schemas/cz-finance-sources.json",
                package / "config/finance_classification.yaml",
            ]
        )
    }
    inputs = {
        "request": parameters,
        "source_hashes": {key: val["sha256"] for key, val in manifest.items()},
        "source_failures": missing,
        "code": code,
        "runtime": {
            "python": platform.python_version(),
            **{
                name: version(name)
                for name in (
                    "duckdb",
                    "polars",
                    "PyYAML",
                    "jsonschema",
                    "municipal-development-framework",
                )
            },
        },
    }
    digest = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()
    return digest, inputs


def annual_coverage(rows):
    actual = [row for row in rows if row["budget_stage"] == "actual"]
    metadata = {
        "municipality_code",
        "year",
        "budget_stage",
        "monitor_entity_id",
        "ico",
        "population_reference_date",
        "debt_accounts_observed",
        "debt_accounts_missing",
        "debt_accounts_null",
        "debt_balance_status",
    }
    derived = {
        "current_revenue_czk_nominal": "Requires the statutory split of total revenue",
        "current_expenditure_czk_nominal": "Requires the statutory split of total expenditure",
        "operating_balance_czk_nominal": "Requires current revenue and current expenditure",
        "operating_balance_after_principal_czk_nominal": (
            "Requires operating balance and principal repayment lines"
        ),
        "operating_balance_excluding_tagged_events_czk_nominal": (
            "Requires operating balance and FINM210/FINM211 event detail for the year"
        ),
        "debt_service_czk_nominal": "Requires interest and principal repayment lines",
        "debt_balance_czk_nominal": (
            "Requires all selected MONITOR debt accounts to be observed and non-null "
            "in the actual balance sheet"
        ),
        "debt_selected_accounts_partial_czk_nominal": (
            "Labelled partial sum of observed debt accounts"
        ),
        "population_exposure": (
            "Requires the ČSÚ municipal closing population stock at 31 December for the year"
        ),
        "bank_reserves_czk_nominal": "Requires a matching MONITOR FINM204 bank-account row",
        "debt_pct_current_revenue": "Requires debt balance and positive current revenue",
        "debt_service_pct_current_revenue": "Requires debt service and positive current revenue",
        "operating_margin_pct": "Requires operating balance and positive current revenue",
    }
    result = {}
    if not actual:
        return result
    for column in actual[0]:
        if column in metadata or column.startswith("five_year_"):
            continue
        missing = [row["year"] for row in actual if row.get(column) is None]
        if not missing:
            continue
        reason = derived.get(
            column,
            "No accepted value for this field in the loaded MONITOR distribution",
        )
        result[column] = {
            "status": "unavailable" if len(missing) == len(actual) else "partial",
            "missing_years": missing,
            "reason": reason,
        }
    return result


def _evidence_source_ids(suffix, field, year, base_year):
    primary = f"monitor_finm_{year}"
    if suffix == "DEBT":
        return [f"monitor_rozv_{year}"]
    if suffix == "DEBT-PCT-REVENUE":
        return [f"monitor_rozv_{year}", f"monitor_finm_{year}"]
    if suffix == "CAPEX-PER-CAPITA":
        return [f"monitor_finm_{year}", "csu_population"]
    if suffix == "OPERATING-BALANCE-AFTER-PRINCIPAL":
        return [f"monitor_finm_{year}"]
    return [primary]


FUNCTION_EXPENDITURE_TYPES = ("current", "capital")


def _function_slug(function):
    return str(function).upper().replace("_", "-")


def functional_evidence(functional_rows, reconciliations, rows, base_year, labels=None):
    """Findings for actual expenditure by service function (issue #30).

    A year contributes function findings only when its actual current, capital and total
    reconciliations are each ``reconciled`` with no unmapped lines; financing operations
    stay excluded by the packaged classification. Missing values (incomplete statements)
    produce no finding, observed zeros do. Totals are sums of the verified current and capital rows.
    """
    findings = []
    labels = labels or {}
    totals = {
        row["year"]: row.get("total_expenditure_czk_nominal")
        for row in rows
        if row["budget_stage"] == "actual"
    }
    by_type = defaultdict(dict)
    for item in reconciliations:
        if item.get("budget_stage") != "actual":
            continue
        by_type[item["year"]][item.get("expenditure_type")] = item
    reconciled_years = {}
    for year, items in by_type.items():
        # Current, capital and total must each reconcile, so both columns are complete.
        ok = all(
            items.get(kind, {}).get("status") == "reconciled"
            and not items.get(kind, {}).get("unmapped_source_lines")
            for kind in ("current", "capital", "total")
        )
        reconciled_years[year] = (ok, items.get("total"))
    actual = [row for row in functional_rows if row["budget_stage"] == "actual"]
    by_key = {(row["year"], row["function"], row["expenditure_type"]): row for row in actual}
    per_capita_field = f"czk_{base_year}_per_capita"
    for year in sorted({row["year"] for row in actual}):
        ok, item = reconciled_years.get(year, (False, None))
        if not ok:
            continue
        source_ids = [f"monitor_finm_{year}"]
        year_total = Decimal("0")
        complete = True
        for function in sorted({row["function"] for row in actual if row["year"] == year}):
            slug = _function_slug(function)
            type_ids = []
            values = []
            per_capita = []
            for spending in FUNCTION_EXPENDITURE_TYPES:
                row = by_key.get((year, function, spending))
                value = None if row is None else row.get("czk_nominal")
                if value is None:
                    values.append(None)
                    complete = False
                    continue
                finding_id = f"FIN-FUNCTION-{slug}-{spending.upper()}-{year}"
                type_ids.append(finding_id)
                values.append(Decimal(str(value)))
                per_capita.append(row.get(per_capita_field))
                findings.append(
                    {
                        "id": finding_id,
                        "kind": "calculated",
                        "year": year,
                        "budget_stage": "actual",
                        "value": json_ready(value),
                        "file": "functional_expenditure.csv",
                        "field": "czk_nominal",
                        "row_key": f"{year}:{function}:{spending}:actual",
                        "function": function,
                        "function_label_cs": labels.get(function),
                        "expenditure_type": spending,
                        "recorded_source_lines": row.get("recorded_source_lines"),
                        "unit": "CZK",
                        "source_id": source_ids[0],
                        "source_ids": source_ids,
                        "classification_version": row.get("classification_version"),
                        "definition": (
                            f"Actual {spending} expenditure classified to the service "
                            "function by budget paragraph (packaged classification); "
                            "financing operations excluded; zero means no recorded line "
                            "in a complete statement"
                        ),
                    }
                )
            if any(value is None for value in values):
                continue
            total = sum(values, Decimal("0"))
            year_total += total
            findings.append(
                {
                    "id": f"FIN-FUNCTION-{slug}-TOTAL-{year}",
                    "kind": "calculated",
                    "year": year,
                    "budget_stage": "actual",
                    "value": json_ready(total),
                    "file": "functional_expenditure.csv",
                    "field": "czk_nominal",
                    "row_key": f"{year}:{function}:total:actual",
                    "aggregation": "sum_of_current_and_capital_rows",
                    "derived_from": type_ids,
                    "function": function,
                        "function_label_cs": labels.get(function),
                    "expenditure_type": "total",
                    "unit": "CZK",
                    "source_id": source_ids[0],
                    "source_ids": source_ids,
                    "definition": "Actual current plus capital expenditure of the service function",
                }
            )
            if all(value is not None for value in per_capita) and per_capita:
                findings.append(
                    {
                        "id": f"FIN-FUNCTION-{slug}-TOTAL-PER-CAPITA-REAL-{year}",
                        "kind": "calculated",
                        "year": year,
                        "budget_stage": "actual",
                        "value": json_ready(
                            sum((Decimal(str(value)) for value in per_capita), Decimal("0"))
                        ),
                        "file": "functional_expenditure.csv",
                        "field": per_capita_field,
                        "row_key": f"{year}:{function}:total:actual",
                        "aggregation": "sum_of_current_and_capital_rows",
                        "derived_from": type_ids,
                        "function": function,
                        "function_label_cs": labels.get(function),
                        "expenditure_type": "total",
                        "unit": f"CZK {base_year} per person",
                        "price_base_year": base_year,
                        "source_id": source_ids[0],
                        "source_ids": [*source_ids, "csu_cpi", "csu_population"],
                        "definition": (
                            f"Actual function expenditure in constant {base_year} prices "
                            "per resident (ČSÚ closing population at 31 December)"
                        ),
                    }
                )
        published_total = totals.get(year)
        difference = (
            None
            if published_total is None or not complete
            else json_ready(year_total - Decimal(str(published_total)))
        )
        findings.append(
            {
                "id": f"FIN-FUNCTION-RECONCILIATION-{year}",
                "kind": "calculated",
                "year": year,
                "budget_stage": "actual",
                "value": json_ready(item.get("mapped_total_czk")),
                "file": "validation.json",
                "field": "functional_reconciliation.mapped_total_czk",
                "row_key": f"{year}:actual:total",
                "unit": "CZK",
                "reconciliation_status": item.get("status"),
                "excluded_financing_czk": json_ready(item.get("excluded_total_czk")),
                "unmapped_czk": json_ready(item.get("unmapped_total_czk")),
                "excluded_paragraphs": item.get("excluded_paragraphs") or [],
                "excluded_items": item.get("excluded_items") or [],
                "difference_vs_total_expenditure_czk": difference,
                "source_id": source_ids[0],
                "source_ids": source_ids,
                "definition": (
                    "Sum of actual expenditure mapped to service functions, reconciled to "
                    "the detailed MONITOR statement; difference to consolidated total "
                    "expenditure recorded"
                ),
            }
        )
    return findings


def summary(rows, municipality, entities, classification, base_year):
    findings = []
    actual = [row for row in rows if row["budget_stage"] == "actual"]
    for row in actual:
        year = row["year"]
        for suffix, field, kind, unit, source_template, definition in EVIDENCE_FIELDS:
            value = row.get(field)
            if value is None:
                continue
            source_ids = _evidence_source_ids(suffix, field, year, base_year)
            findings.append(
                {
                    "id": f"FIN-{suffix}-{year}",
                    "kind": kind,
                    "year": year,
                    "budget_stage": "actual",
                    "value": json_ready(value),
                    "file": "annual.csv",
                    "field": field,
                    "unit": unit,
                    "source_id": source_template.format(year=year),
                    "source_ids": source_ids,
                    "definition": definition,
                }
            )
        if row.get("debt_balance_czk_nominal") is None and row.get(
            "debt_selected_accounts_partial_czk_nominal"
        ) is not None:
            findings.append(
                {
                    "id": f"FIN-DEBT-PARTIAL-{year}",
                    "kind": "calculated",
                    "year": year,
                    "budget_stage": "actual",
                    "value": json_ready(row["debt_selected_accounts_partial_czk_nominal"]),
                    "file": "annual.csv",
                    "field": "debt_selected_accounts_partial_czk_nominal",
                    "unit": "CZK",
                    "source_id": f"monitor_rozv_{year}",
                    "source_ids": [f"monitor_rozv_{year}"],
                    "definition": (
                        "Labelled partial sum of observed selected-account debt values; "
                        "not a total debt measure because some selected accounts are "
                        "missing or null"
                    ),
                }
            )
        capacity_field = f"five_year_operating_capacity_czk_{base_year}"
        if row.get(capacity_field) is not None:
            findings.append(
                {
                    "id": f"FIN-FIVE-YEAR-OPERATING-CAPACITY-{year}",
                    "kind": "calculated",
                    "year": year,
                    "budget_stage": "actual",
                    "value": json_ready(row[capacity_field]),
                    "file": "annual.csv",
                    "field": capacity_field,
                    "unit": "CZK",
                    "source_id": f"monitor_finm_{year}",
                    "source_ids": [
                        *(f"monitor_finm_{item}" for item in range(year - 4, year + 1)),
                        "csu_cpi",
                    ],
                    "definition": (
                        "Sum of operating balance after principal over five consecutive "
                        "actual years in the price basis of the latest requested year"
                    ),
                }
            )
        volatility_field = "five_year_capex_volatility_cv_pct"
        if row.get(volatility_field) is not None:
            findings.append(
                {
                    "id": f"FIN-FIVE-YEAR-CAPEX-VOLATILITY-{year}",
                    "kind": "calculated",
                    "year": year,
                    "budget_stage": "actual",
                    "value": json_ready(row[volatility_field]),
                    "file": "annual.csv",
                    "field": volatility_field,
                    "unit": "percent",
                    "source_id": f"monitor_finm_{year}",
                    "source_ids": [
                        *(f"monitor_finm_{item}" for item in range(year - 4, year + 1)),
                        "csu_cpi",
                        "csu_population",
                    ],
                    "definition": (
                        "Coefficient of variation of real capital expenditure per capita "
                        "over five consecutive actual years"
                    ),
                }
            )
    return {
        "municipality": municipality,
        "accounting_entities": entities,
        "classification": classification,
        "population_exposure": {
            "source_id": "csu_population",
            "indicator": POPULATION_INDICATOR,
            "sex_total_code": "0",
            "reference_date": "31 December (closing stock)",
            "definition": (
                "ČSÚ municipal population closing stock at 31 December, total sex; "
                "missing values leave per-capita indicators missing"
            ),
        },
        "findings": findings,
        "budget_stages": list(STAGES),
        "value_semantics": "null means missing or unavailable; zero means an observed zero",
        "source_registry": "sources.json",
        "validation": "validation.json",
        "framework_version": version("municipal-development-framework"),
        "publication_approval": "pending",
        "analysis_origin": "deterministic",
    }


def format_number(value, digits=0):
    if value is None:
        return "—"
    if isinstance(value, Decimal):
        value = float(value)
    return f"{value:,.{digits}f}".replace(",", " ")


def report(
    destination,
    evidence,
    validation,
    parameters,
    rows,
    functional_rows,
    classification,
    peer_context=None,
):
    muni = evidence["municipality"]
    base_year = validation["price_index"]["base_year"]
    latest_entity = evidence["accounting_entities"][-1] if evidence["accounting_entities"] else None
    lines = [
        f"# {muni['name']} · Hospodaření obce",
        "",
        f"Obec ČSÚ {muni['code']}, okres {muni['district']}. "
        f"Výpočty mají stav `{validation['status']}`.",
        "",
    ]
    if latest_entity:
        lines.append(
            f"Účetní jednotka MONITOR {latest_entity['monitor_entity_id']}, "
            f"IČO {latest_entity['ico']} ({latest_entity['name'] or 'bez názvu'}). "
            "Skutečné, schválené a upravené rozpočty jsou v [annual.csv](annual.csv) "
            "vedeny odděleně."
        )
        lines.append("")
    actual = [row for row in rows if row["budget_stage"] == "actual"]
    if actual:
        lines += [
            "## Vybrané ukazatele (skutečnost)",
            "",
            "| Rok | Příjmy celkem | Výdaje celkem | Provozní saldo | Kapitálové výdaje | "
            "Dluh (vybrané účty) | Dluhová služba |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for row in actual:
            lines.append(
                "| "
                + " | ".join(
                    [
                        str(row["year"]),
                        format_number(row.get("total_revenue_czk_nominal")),
                        format_number(row.get("total_expenditure_czk_nominal")),
                        format_number(row.get("operating_balance_czk_nominal")),
                        format_number(row.get("capital_expenditure_czk_nominal")),
                        format_number(row.get("debt_balance_czk_nominal")),
                        format_number(row.get("debt_service_czk_nominal")),
                    ]
                )
                + " |"
            )
        first = actual[0]["year"]
        last = actual[-1]["year"]
        lines += [
            "",
            "Částky jsou v nominálních Kč. Pomlčka označuje chybějící nebo nedostupnou "
            "hodnotu, nikoli nulu. Hodnoty odpovídají [annual.csv](annual.csv) a nálezům "
            f"`FIN-REVENUE-{first}` až `FIN-REVENUE-{last}` a "
            f"`FIN-OPERATING-BALANCE-{first}` až `FIN-OPERATING-BALANCE-{last}` v "
            "[evidence.json](evidence.json); dluhové nálezy `FIN-DEBT-YEAR` nebo označené "
            "částečné součty `FIN-DEBT-PARTIAL-YEAR` existují jen pro roky s dostupnými "
            "vybranými účty.",
            "",
        ]
        latest = actual[-1]
        lines += ["## Dluh a investice", ""]
        if latest.get("debt_balance_czk_nominal") is not None:
            debt_text = (
                f"Vybraný dluhový součet k 31. 12. {latest['year']} činí "
                f"{format_number(latest['debt_balance_czk_nominal'])} Kč."
            )
        elif latest.get("debt_selected_accounts_partial_czk_nominal") is not None:
            debt_text = (
                f"Úplný vybraný dluhový součet k 31. 12. {latest['year']} není doložen; "
                "částečný součet doložených účtů je "
                f"{format_number(latest['debt_selected_accounts_partial_czk_nominal'])} Kč."
            )
        else:
            debt_text = (
                f"Vybraný dluhový součet k 31. 12. {latest['year']} není v dostupných "
                "zdrojích doložen."
            )
        lines.append(
            debt_text
            + (
                f" Poměr dluhu k běžným příjmům je "
                f"{format_number(latest.get('debt_pct_current_revenue'), 1)} %."
                if latest.get("debt_pct_current_revenue") is not None
                else ""
            )
        )
        lines.append(
            f"Kapitálové výdaje v roce {latest['year']} činí "
            f"{format_number(latest.get('capital_expenditure_czk_nominal'))} Kč "
            f"({format_number(latest.get('capital_expenditure_per_capita_nominal'), 0)} Kč "
            f"na obyvatele při expozici k 31. 12. {latest['year']})."
        )
        capacity_key = f"five_year_operating_capacity_czk_{base_year}"
        if latest.get(capacity_key) is not None:
            lines.append(
                f"Pětiletý ukazatel provozní kapacity po splátkách jistiny za roky "
                f"{latest['year'] - 4}–{latest['year']} činí "
                f"{format_number(latest[capacity_key])} Kč. Jde o historický údaj, nikoli "
                "o prognózu budoucí investiční kapacity."
            )
        else:
            lines.append(
                "Pětiletý ukazatel provozní kapacity vyžaduje pět po sobě jdoucích "
                "skutečných let; pro dostupné roky není úplný."
            )
        incomplete_debt_years = [
            row["year"]
            for row in actual
            if row.get("debt_balance_status") == "incomplete"
        ]
        if incomplete_debt_years:
            years_text = ", ".join(map(str, incomplete_debt_years))
            lines.append(
                f"Vybraný dluhový součet není úplný pro roky {years_text}; částečné součty "
                "jsou označeny ve sloupci `debt_selected_accounts_partial_czk_nominal` "
                "a v evidenci."
            )
        if validation["price_index"]["available"]:
            price_note = (
                "Nominální hodnoty jsou přepočteny do cen roku "
                f"{base_year} průměrnou roční mírou inflace ČSÚ (indikátor 6134J06). "
            )
        else:
            price_note = (
                "Nominální hodnoty jsou uvedeny bez přepočtu; "
                "míra inflace ČSÚ nebyla dostupná (viz validace). "
            )
        lines += [
            "",
            price_note
            + "Dluh je součtem vybraných rozvahových účtů (281, 282, 283, 289, 322, 326, "
            "362, 451, 452, 453, 456, 457), nikoli zákonným ukazatelem fiskálních pravidel; "
            "účet 459 není zahrnut. Uvádí se pouze při úplném pozorování všech vybraných "
            "účtů, jinak je prázdný a případný částečný součet je označen zvlášť. Dluh a "
            "peněžní prostředky jsou dostupné jen pro skutečnost z rozvahy. Finanční operace "
            "(úvěry, splátky a změny zůstatků) nejsou součástí příjmů ani výdajů.",
            "",
        ]
    functional_actual = [
        row
        for row in functional_rows
        if row["budget_stage"] == "actual"
        and row["year"] == (actual[-1]["year"] if actual else None)
    ]
    lines += ["## Funkční výdaje", ""]
    if functional_actual:
        labels = {
            name: rule.get("label", name)
            for name, rule in classification["functions"].items()
        }
        grouped = {}
        for row in functional_actual:
            function = row["function"]
            grouped.setdefault(function, {"current": None, "capital": None})
            grouped[function][row["expenditure_type"]] = row.get("czk_nominal")
        lines += [
            f"Skutečné výdaje v roce {actual[-1]['year']} podle odvětvového třídění "
            f"(verze mapování {classification['version']}):",
            "",
            "| Funkce | Běžné výdaje | Kapitálové výdaje |",
            "| --- | ---: | ---: |",
        ]
        for function in sorted(grouped):
            lines.append(
                f"| {labels.get(function, function)} | "
                f"{format_number(grouped[function]['current'])} | "
                f"{format_number(grouped[function]['capital'])} |"
            )
        lines += [
            "",
            "Řádky vycházejí z [functional_expenditure.csv](functional_expenditure.csv). "
            "Mapování odpovídá paragrafové skladbě platné v daném roce; částky nezobrazují "
            "plné náklady služeb poskytovaných prostřednictvím obchodních společností "
            "nebo příspěvkových organizací. Mapované, vyloučené (položky 534/636) a "
            "nepřiřazené částky a kódy jsou po letech a stupních rozpočtu uvedeny v "
            "[functional_reconciliation.csv](functional_reconciliation.csv) a ve validaci; "
            "součet se musí přesně rovnat zdrojovému hrubému výdaji a rozdíl proti "
            "konsolidovanému výdaji musí odpovídat položce konsolidace 4250.",
            "",
        ]
    else:
        lines += [
            "Funkční členění výdajů není dostupné; důvod je uveden ve "
            "[validaci](validation.json).",
            "",
        ]
    if peer_context:
        selection = peer_context["selection"]
        comparison = peer_context["comparison_rows"]
        latest_year = peer_context["latest_year"]
        processed_years = peer_context["processed_years"]
        peer_validation = peer_context.get("validation") or {}
        primary = selection["primary_cohort"]
        lines += ["## Srovnání s vybranými obcemi", ""]
        if selection["mode"] == "auto":
            if selection["selection_status"] == "unavailable_missing_focus_population":
                lines.append(
                    "**Srovnávací soubor není dostupný:** chybí počet obyvatel zaměřené "
                    f"obce k 31. 12. {selection['focus_reference_date']}; náhradní "
                    "velikostní pásmo nebylo použito a žádné srovnávací obce nebyly "
                    "vybrány."
                )
            else:
                low, high = selection["population_band"]
                if selection["band_source"] == "adaptive":
                    rule = selection["band_rule"]["id"]
                    lines.append(
                        "Automatický adaptivní výběr podle počtu obyvatel zaměřené obce "
                        f"k referenčnímu datu {selection['focus_reference_date']} "
                        f"({format_number(selection['focus_population'])} obyvatel), "
                        f"pravidlo `{rule}`: 50–150 % tohoto počtu dává pásmo "
                        f"{format_number(low)}–{format_number(high)} obyvatel. "
                        f"Pevná sestava vychází z počtu obyvatel k 31. 12. "
                        f"{selection['baseline_year']}; dynamická varianta zařazuje obec "
                        "podle ročního počtu obyvatel v témže pásmu. Zaměřená obec je "
                        "vyloučena. Jde o popisné srovnání, nikoli o kauzální kontrolní "
                        "skupinu; velikost sama nezaručuje shodné služby ani odpovědnost."
                    )
                else:
                    lines.append(
                        "Automatický výběr v uživatelem zadaném velikostním pásmu "
                        f"{format_number(low)}–{format_number(high)} obyvatel. "
                        f"Pevná sestava vychází z počtu obyvatel k 31. 12. "
                        f"{selection['baseline_year']}; dynamická varianta zařazuje obec "
                        "podle ročního počtu obyvatel v témže pásmu. Zaměřená obec je "
                        "vyloučena. Jde o popisné srovnání, nikoli o kauzální kontrolní "
                        "skupinu."
                    )
        elif selection["mode"] == "explicit":
            lines.append(
                "Srovnání s explicitně zadanými obcemi. Zaměřená obec je z výběru "
                "vyloučena; jde o popisné srovnání, nikoli o kauzální kontrolní skupinu."
            )
        else:
            lines.append("Srovnávací obce nebyly vybrány.")
        cohort_counts = selection["cohort_counts_by_year"]
        if primary and primary in cohort_counts:
            primary_count = cohort_counts[primary].get(str(latest_year), 0)
            lines.append(
                f"V roce {latest_year} má primární sestava `{primary}` "
                f"{format_number(primary_count)} zařazených obcí. Společné období "
                f"srovnání: {processed_years[0]}–{processed_years[-1]} ({len(processed_years)} "
                "let) se stejnými definicemi ukazatelů, společnou expozicí obyvatel "
                f"k 31. 12. z ČSÚ a přepočtem reálných hodnot do cen roku {base_year}."
            )
        coverage_status = peer_validation.get("coverage_status")
        coverage_text = {
            "unavailable": (
                "**Srovnávací soubor není dostupný:** žádné použitelné srovnávací "
                "pozorování; výsledek nelze prezentovat jako úplné srovnání."
            ),
            "limited_coverage": (
                "**Krytí srovnání je omezené:** některé srovnávací roky nebo hodnoty "
                "chybí, jsou nevalidní nebo mají omezenou validaci; počty jsou uvedeny "
                "v tabulkách a validaci."
            ),
            "full_coverage": (
                "Krytí srovnání je úplné pro zařazené obce, společné roky a ukazatele."
            ),
        }.get(coverage_status)
        if coverage_text:
            lines.append(coverage_text)
        invalid_years = peer_validation.get("invalid_peer_years") or []
        if invalid_years:
            codes = sorted({item["municipality_code"] for item in invalid_years})
            lines.append(
                f"Do srovnání nebylo zařazeno {len(invalid_years)} nevalidních "
                "peer-ročních pozorování ("
                f"{len(codes)} obcí) kvůli nesrovnalostem v účetní validaci nebo "
                "místním datům; podrobnosti jsou v [peer_validation.csv](peer_validation.csv)."
            )
        gaps = peer_validation.get("comparable_year_gaps") or []
        if gaps:
            lines.append(
                "Pozor: požadované období není souvislé; chybějící roky "
                + ", ".join(map(str, gaps))
                + ". Srovnání a souhrn používají pouze roky "
                + ", ".join(map(str, processed_years))
                + "; sloupec `years_included` v [peer_period_summary.csv]"
                "(peer_period_summary.csv) uvádí skutečný soubor let."
            )
        lines += ["", f"Srovnání za rok {latest_year} (primární sestava `{primary}`):", ""]
        if primary and comparison:
            latest_rows = [
                row for row in comparison
                if row["year"] == latest_year and row["cohort"] == primary
            ]
            lines += [
                "| Ukazatel | Obec | Medián peers | 25. percentil | 75. percentil | "
                "Percentil obce | Dostupné / zařazené |",
                "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
            for row in latest_rows:
                cell = f"{row['peer_count_observed']} / {row['peer_count_eligible']}"
                if row.get("peer_count_invalid", 0):
                    cell += f" ({row['peer_count_invalid']} nevalidní)"
                lines.append(
                    f"| {row['label_cs']} | {format_number(row['focus_value'], 2)} | "
                    f"{format_number(row['peer_median'], 2)} | "
                    f"{format_number(row['peer_p25'], 2)} | "
                    f"{format_number(row['peer_p75'], 2)} | "
                    f"{format_number(row['focus_percentile_rank'], 1)} | {cell} |"
                )
        else:
            lines.append("Pro zvolený rok nejsou dostupné žádné srovnávací obecné hodnoty.")
        lines += [
            "",
            "Chybějící hodnoty se nezahrnují a nevydávají se za nulu; sloupec "
            "dostupných/zařazených uvádí skutečný počet pozorování. Percentil je "
            "`100 × (počet nižších + 0,5 × počet stejných) / n`. Tabulka se stejným "
            "obsahovým vymezením za jednotlivé roky a souhrn za společné období "
            "(aritmetický průměr pouze přes úplné roky) jsou v "
            "[peer_comparison.csv](peer_comparison.csv), "
            "[peer_period_summary.csv](peer_period_summary.csv), "
            "[peer_members.csv](peer_members.csv), [peer_annual.csv](peer_annual.csv) "
            "a [peer_validation.csv](peer_validation.csv); výběr, krytí a stav validace "
            "jsou v [validation.json](validation.json).",
            "",
        ]
    lines += [
        "## Ověření a omezení",
        "",
        "- [Vstupy a zdrojové odkazy](sources.json), "
        "[evidence a výběrové klíče](evidence.json), "
        "[roční řady](annual.csv) a [validace](validation.json).",
        f"- Kontroly souladu: {validation['audit_checks']} provedených kontrol, "
        f"počet nesrovnalostí: {len(validation['discrepancies'])}.",
        "- Roční závěrky používají platný kalendářní rok a úplné prosincové období; "
        "nezveřejněné nebo odmítnuté roky jsou uvedeny ve validaci.",
        "- Expozice obyvatel pro ukazatele na obyvatele pochází z ročních údajů ČSÚ "
        "(OBY02A, ukazatel 2406K2, celkem za obě pohlaví) jako stav k 31. 12.; chybějící "
        "hodnota vytváří chybějící ukazatel a registry MONITOR se k ní nepoužívají.",
        "- Výpočet neprovádí fiskální projekce ani odhad RUD a neuděluje schválení "
        "k veřejné publikaci.",
    ]
    for discrepancy in validation["discrepancies"]:
        classification_text = {
            "possible_rounding_not_proven": "možné zaokrouhlení, neprokázáno",
            "unexplained": "nevysvětleno",
        }.get(discrepancy.get("classification"), str(discrepancy.get("classification")))
        bound = discrepancy.get("rounding_error_bound_czk")
        bound_text = (
            f"; pozorovaná kvantizace {format_number(discrepancy.get('quantization_unit_czk'), 2)} "
            f"Kč, mez {format_number(bound, 2)} Kč"
            if bound is not None
            else ""
        )
        lines.append(
            f"- Nesoulad {discrepancy['year']} · {discrepancy['check']} · rozdíl "
            f"{format_number(discrepancy['difference_czk'], 2)} Kč · {classification_text}"
            f"{bound_text}."
        )
    reconciliation = validation.get("functional_reconciliation", [])
    if reconciliation:
        statuses = sorted({item["status"] for item in reconciliation})
        lines.append(
            "- Funkční členění: stav kontroly " + ", ".join(statuses) + "."
        )
        for item in reconciliation:
            if item["status"] == "not_reconciled":
                lines.append(
                    f"- Neshoda funkčního členění {item['year']} · {item['budget_stage']} · "
                    f"{item['expenditure_type']} · rozdíl "
                    f"{format_number(item.get('reconciliation_difference_czk'), 2)} Kč."
                )
    if validation["issues"] or validation["unavailable_sources"] or validation["discrepancies"]:
        lines.append(
            "- Nedostupné zdroje, odmítnutá data a validační nálezy jsou vyčísleny ve "
            "souboru [validation.json](validation.json)."
        )
    (destination / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def normalize_peer_request(peers_argument, peer_min, peer_max):
    if (peer_min is None) != (peer_max is None):
        raise ValueError("Specify both peer population band limits or neither")
    if peer_min is not None:
        if not isinstance(peer_min, int) or not isinstance(peer_max, int):
            raise ValueError("Peer population band limits must be integers")
        if peer_min <= 0 or peer_max <= 0 or peer_min >= peer_max:
            raise ValueError("Peer population band requires positive minimum below maximum")
    if peers_argument is None:
        peers_argument = "auto"
    if isinstance(peers_argument, str):
        text = peers_argument.strip()
        if text.lower() == "auto":
            return {"mode": "auto", "peer_min": peer_min, "peer_max": peer_max}
        if text.lower() in {"none", "off", "false", ""}:
            return {"mode": "none"}
        tokens = [token.strip() for token in text.split(",") if token.strip()]
    elif isinstance(peers_argument, (list, tuple, set)):
        tokens = [str(token).strip() for token in peers_argument if str(token).strip()]
    else:
        raise ValueError("Peers must be 'auto', 'none' or a list of municipality codes/names")
    if not tokens:
        return {"mode": "none"}
    return {"mode": "explicit", "tokens": tokens}

def resolve_explicit_peers(tokens, directory, focus_code, territories_path, year):
    codes = []
    for token in tokens:
        if re.fullmatch(r"[0-9]{6}", token):
            code = token
            if code not in directory:
                raise ValueError(f"Unknown peer municipality code: {code}")
        else:
            code = identify_municipality(territories_path, token, None, year)["code"]
        if code == focus_code:
            raise ValueError("Explicit peer list must not include the focus municipality")
        codes.append(code)
    if not codes:
        raise ValueError("Explicit peer list is empty")
    return sorted(set(codes))


def reusable_checkpoint(checkpoint, digest, destination):
    if checkpoint.get("fingerprint") != digest:
        return False
    if checkpoint.get("state") not in ACCEPTED_STATES:
        return False
    if not checkpoint.get("usable_actual_years"):
        return False
    files = checkpoint.get("files") or {}
    required = set(REQUIRED_OUTPUT_FILES)
    if checkpoint.get("peer_comparison_enabled"):
        required |= REQUIRED_PEER_FILES
    if not required <= files.keys():
        return False
    return all(
        (destination / name).is_file() and sha256(destination / name) == expected
        for name, expected in files.items()
    )


def run(
    query,
    *,
    district,
    first,
    last,
    out,
    cache,
    offline=False,
    refresh=False,
    classification=None,
    peers="auto",
    peer_min=None,
    peer_max=None,
):
    if not FIRST_MONITOR_YEAR <= first <= last < date.today().year:
        raise ValueError(
            "Historical window must cover complete calendar years from "
            f"{FIRST_MONITOR_YEAR} through the last complete calendar year"
        )
    peer_option = normalize_peer_request(peers, peer_min, peer_max)
    out, cache = Path(out), Path(cache)
    config = catalogue(first, last)
    checkpoint_path = out / "checkpoint.json"
    territory_key = "municipal_territories"
    paths, manifest, missing = acquire(
        {territory_key: config.pop(territory_key)},
        cache,
        offline=offline,
        refresh=refresh,
    )
    if territory_key not in paths:
        write_json(
            checkpoint_path,
            {"state": "municipality_identification_blocked", "missing": missing},
        )
        raise ValueError(f"Cannot identify municipality: {missing[territory_key]}")
    municipality = identify_municipality(paths[territory_key], query, district, last)
    LOG.info("Obec %s (%s)", municipality["name"], municipality["code"])
    rest, other_manifest, other_missing = acquire(
        config, cache, offline=offline, refresh=refresh
    )
    paths.update(rest)
    manifest.update(other_manifest)
    missing.update(other_missing)
    config_classification, classification_meta = load_classification(classification)
    directory = municipality_directory(paths[territory_key], first - 1, last)
    code = municipality["code"]
    explicit_codes = None
    if peer_option["mode"] == "explicit":
        explicit_codes = resolve_explicit_peers(
            peer_option["tokens"],
            directory,
            code,
            paths[territory_key],
            last,
        )
    population_table = {}
    population_source_available = False
    population_source_error = None
    if "csu_population" in paths:
        try:
            population_table = load_population_table(
                paths["csu_population"], range(first - 1, last + 1)
            )
            population_source_available = True
        except (ValueError, OSError) as error:
            population_source_error = str(error)
    else:
        population_source_error = missing.get("csu_population", "unavailable")
    if peer_option["mode"] == "none":
        selection = peer_analysis.select_peers(
            population_table, directory, code, first, last, mode="none"
        )
    elif peer_option["mode"] == "explicit":
        selection = peer_analysis.select_peers(
            population_table,
            directory,
            code,
            first,
            last,
            mode="explicit",
            explicit_codes=explicit_codes,
        )
    else:
        selection = peer_analysis.select_peers(
            population_table,
            directory,
            code,
            first,
            last,
            mode="auto",
            low=peer_option["peer_min"],
            high=peer_option["peer_max"],
        )
    peer_enabled = peer_option["mode"] != "none"
    if peer_enabled:
        peer_identity = {
            "mode": selection["mode"],
            "method": selection["method"],
            "primary_cohort": selection["primary_cohort"],
            "population_band": selection["population_band"],
            "band_source": selection["band_source"],
            "band_rule": selection["band_rule"],
            "focus_population": selection["focus_population"],
            "focus_reference_date": selection["focus_reference_date"],
            "baseline_year": selection["baseline_year"],
            "selection_status": selection["selection_status"],
            "exclusions": selection["exclusions"],
            "fallback": selection["fallback"],
            "selected_peer_codes": selection["peer_codes"],
            "cohorts": {
                cohort: {
                    str(year): sorted(codes)
                    for year, codes in sorted(by_year.items())
                }
                for cohort, by_year in selection["cohorts"].items()
            },
        }
    else:
        peer_identity = {"mode": "none"}
    classification_identity = {
        "version": classification_meta["version"],
        "sha256": classification_meta["sha256"],
    }
    parameters = {
        "municipality": municipality,
        "first": first,
        "last": last,
        "price_base_year": last,
        "classification": classification_identity,
        "peer_comparison": peer_identity,
    }
    digest, identity = fingerprint(parameters, manifest, missing)
    destination = out / "results" / digest
    if checkpoint_path.exists():
        checkpoint = json.loads(checkpoint_path.read_bytes())
        if reusable_checkpoint(checkpoint, digest, destination):
            LOG.info("Používám ověřený checkpoint")
            return checkpoint, True
    destination.mkdir(parents=True, exist_ok=True)
    write_json(
        destination / "sources.json",
        {"verified_objects": manifest, "unavailable": missing},
    )
    checkpoint = {
        "state": "sources_pinned",
        "fingerprint": digest,
        "result_directory": f"results/{digest}",
    }
    write_json(checkpoint_path, checkpoint)
    issues = []
    limitations = set()
    if not population_source_available:
        if "csu_population" not in paths:
            issues.append(
                {
                    "check": "source_unavailable",
                    "source": "csu_population",
                    "reason": population_source_error,
                }
            )
        else:
            issues.append(
                {"check": "population_source_rejected", "reason": population_source_error}
            )
        limitations.add("population_exposure_unavailable")
    population_by_year = {}
    if population_source_available:
        for year in range(first, last + 1):
            value = population_table.get(code, {}).get(year)
            if value is None:
                issues.append(
                    {
                        "check": "population_exposure_missing",
                        "year": year,
                        "source": "csu_population",
                    }
                )
                limitations.add("population_exposure_missing")
            elif value <= 0:
                issues.append(
                    {
                        "check": "population_exposure_not_positive",
                        "year": year,
                        "value": value,
                    }
                )
                limitations.add("population_exposure_missing")
            else:
                population_by_year[year] = value
    if peer_enabled and selection["selection_status"] != "ok":
        issues.append(
            {
                "check": f"peer_selection_{selection['selection_status']}",
                "focus_population": selection["focus_population"],
                "focus_reference_date": selection["focus_reference_date"],
                "band_rule": selection["band_rule"],
                "fallback": selection["fallback"],
                "notes": selection["notes"],
            }
        )
        limitations.add("peer_comparison_unavailable")
    peer_codes = selection["peer_codes"]
    all_codes = [code] + [item for item in peer_codes if item != code]
    try:
        registry, _ = finance_ingest.accounting_records(
            paths["monitor_ucjed"],
            set(all_codes),
            range(first, last + 1),
        )
    except (ValueError, OSError) as error:
        checkpoint.update(state="accounting_registry_rejected", error=str(error))
        write_json(checkpoint_path, checkpoint)
        raise ValueError(f"MONITOR accounting registry rejected: {error}") from error
    entities = []
    identity_by_year = {}
    for year in range(first, last + 1):
        record = registry.get((year, code))
        if record is None:
            issues.append(
                {
                    "check": "accounting_entity_missing",
                    "year": year,
                    "municipality_code": code,
                }
            )
            continue
        identity_by_year[year] = {**record, "year": year}
        entities.append(
            {
                "year": year,
                "monitor_entity_id": record["entity"],
                "ico": record["ico"],
                "name": record["name"],
            }
        )
    if not identity_by_year:
        raise ValueError("No MONITOR accounting entity matched this municipality and window")
    mapped_by_year = {}
    if "monitor_paragraf" in paths:
        for year in range(first, last + 1):
            try:
                mapped, _labels = finance_ingest.functional_mapping(
                    paths["monitor_paragraf"], config_classification, [year]
                )
                mapped_by_year[year] = mapped.get(year, {})
            except (ValueError, OSError) as error:
                issues.append(
                    {
                        "check": "functional_classification_rejected",
                        "year": year,
                        "reason": str(error),
                    }
                )
                limitations.add("functional_expenditure_unavailable")
                mapped_by_year[year] = None
        classification_meta["mapped_paragraphs_by_year"] = {
            str(year): len(mapped)
            for year, mapped in sorted(mapped_by_year.items())
            if mapped is not None
        }
    else:
        issues.append(
            {
                "check": "source_unavailable",
                "source": "monitor_paragraf",
                "reason": missing.get("monitor_paragraf", "unavailable"),
            }
        )
        limitations.add("functional_expenditure_unavailable")
        mapped_by_year = {year: None for year in range(first, last + 1)}
    factors = {}
    if "csu_cpi" in paths:
        try:
            annual_cpi = load_cpi(paths["csu_cpi"], range(first, last + 1))
            factors = cpi_factors(annual_cpi, base_year=last)
        except ValueError as error:
            issues.append({"check": "cpi_rejected", "reason": str(error)})
            limitations.add("real_values_unavailable")
            factors = {}
    else:
        issues.append(
            {
                "check": "source_unavailable",
                "source": "csu_cpi",
                "reason": missing.get("csu_cpi", "unavailable"),
            }
        )
        limitations.add("real_values_unavailable")
    db = duckdb.connect()
    finance_ingest.prepare_connection(db)
    rows, peer_rows, functional_rows, functional_reconciliation_rows = [], [], [], []
    functional_reconciliations = []
    audits = {}
    rejected_years, processed_years, copied_lines = [], [], {}
    tagged_available_years = []
    peer_year_status = {}
    invalid_peer_years = set()
    year_skip_reason = {}
    if "monitor_ucjed" not in paths:
        checkpoint.update(
            state="accounting_registry_unavailable",
            missing_entity_source=missing.get("monitor_ucjed"),
        )
        write_json(checkpoint_path, checkpoint)
        raise ValueError(
            "MONITOR accounting registry unavailable: "
            f"{missing.get('monitor_ucjed', 'not verified')}"
        )
    code = municipality["code"]
    population_table = {}
    population_source_available = False
    if "csu_population" in paths:
        try:
            population_table = load_population_table(
                paths["csu_population"], range(first - 1, last + 1)
            )
            population_source_available = True
        except (ValueError, OSError) as error:
            issues.append({"check": "population_source_rejected", "reason": str(error)})
            limitations.add("population_exposure_unavailable")
    else:
        issues.append(
            {
                "check": "source_unavailable",
                "source": "csu_population",
                "reason": missing.get("csu_population", "unavailable"),
            }
        )
        limitations.add("population_exposure_unavailable")
    population_by_year = {}
    if population_source_available:
        for year in range(first, last + 1):
            value = population_table.get(code, {}).get(year)
            if value is None:
                issues.append(
                    {
                        "check": "population_exposure_missing",
                        "year": year,
                        "source": "csu_population",
                    }
                )
                limitations.add("population_exposure_missing")
            elif value <= 0:
                issues.append(
                    {
                        "check": "population_exposure_not_positive",
                        "year": year,
                        "value": value,
                    }
                )
                limitations.add("population_exposure_missing")
            else:
                population_by_year[year] = value
    if peer_option["mode"] == "none":
        selection = peer_analysis.select_peers(
            population_table, directory, code, first, last, mode="none"
        )
    elif peer_option["mode"] == "explicit":
        selection = peer_analysis.select_peers(
            population_table,
            directory,
            code,
            first,
            last,
            mode="explicit",
            explicit_codes=explicit_codes,
        )
    else:
        selection = peer_analysis.select_peers(
            population_table,
            directory,
            code,
            first,
            last,
            mode="auto",
            low=peer_option["peer_min"],
            high=peer_option["peer_max"],
        )
        if not population_source_available:
            issues.append(
                {
                    "check": "peer_selection_population_unavailable",
                    "reason": "Automatic peer selection requires the ČSÚ population series",
                }
            )
            limitations.add("peer_comparison_unavailable")
    peer_enabled = peer_option["mode"] != "none"
    peer_codes = selection["peer_codes"]
    all_codes = [code] + [item for item in peer_codes if item != code]
    try:
        registry, _ = finance_ingest.accounting_records(
            paths["monitor_ucjed"],
            set(all_codes),
            range(first, last + 1),
        )
    except (ValueError, OSError) as error:
        checkpoint.update(state="accounting_registry_rejected", error=str(error))
        write_json(checkpoint_path, checkpoint)
        raise ValueError(f"MONITOR accounting registry rejected: {error}") from error
    entities = []
    identity_by_year = {}
    for year in range(first, last + 1):
        record = registry.get((year, code))
        if record is None:
            issues.append(
                {
                    "check": "accounting_entity_missing",
                    "year": year,
                    "municipality_code": code,
                }
            )
            continue
        identity_by_year[year] = {**record, "year": year}
        entities.append(
            {
                "year": year,
                "monitor_entity_id": record["entity"],
                "ico": record["ico"],
                "name": record["name"],
            }
        )
    if not identity_by_year:
        raise ValueError("No MONITOR accounting entity matched this municipality and window")
    mapped_by_year = {}
    if "monitor_paragraf" in paths:
        for year in range(first, last + 1):
            try:
                mapped, _labels = finance_ingest.functional_mapping(
                    paths["monitor_paragraf"], config_classification, [year]
                )
                mapped_by_year[year] = mapped.get(year, {})
            except (ValueError, OSError) as error:
                issues.append(
                    {
                        "check": "functional_classification_rejected",
                        "year": year,
                        "reason": str(error),
                    }
                )
                limitations.add("functional_expenditure_unavailable")
                mapped_by_year[year] = None
        classification_meta["mapped_paragraphs_by_year"] = {
            str(year): len(mapped)
            for year, mapped in sorted(mapped_by_year.items())
            if mapped is not None
        }
    else:
        issues.append(
            {
                "check": "source_unavailable",
                "source": "monitor_paragraf",
                "reason": missing.get("monitor_paragraf", "unavailable"),
            }
        )
        limitations.add("functional_expenditure_unavailable")
        mapped_by_year = {year: None for year in range(first, last + 1)}
    factors = {}
    if "csu_cpi" in paths:
        try:
            annual_cpi = load_cpi(paths["csu_cpi"], range(first, last + 1))
            factors = cpi_factors(annual_cpi, base_year=last)
        except ValueError as error:
            issues.append({"check": "cpi_rejected", "reason": str(error)})
            limitations.add("real_values_unavailable")
            factors = {}
    else:
        issues.append(
            {
                "check": "source_unavailable",
                "source": "csu_cpi",
                "reason": missing.get("csu_cpi", "unavailable"),
            }
        )
        limitations.add("real_values_unavailable")
    db = duckdb.connect()
    finance_ingest.prepare_connection(db)
    rows, peer_rows, functional_rows, functional_reconciliation_rows = [], [], [], []
    functional_reconciliations = []
    audits = {}
    rejected_years, processed_years, copied_lines = [], [], {}
    tagged_available_years = []
    peer_year_status = {}
    year_skip_reason = {}
    for year in range(first, last + 1):
        fin_key, roz_key = f"monitor_finm_{year}", f"monitor_rozv_{year}"
        if fin_key not in paths:
            issues.append(
                {
                    "check": "year_source_unavailable",
                    "year": year,
                    "sources": {fin_key: missing.get(fin_key, "not acquired")},
                }
            )
            year_skip_reason[year] = "financial_source_unavailable"
            continue
        entity = identity_by_year.get(year)
        if entity is None:
            year_skip_reason[year] = "focus_accounting_entity_missing"
            continue
        peer_entities = {
            peer_code: registry[(year, peer_code)]
            for peer_code in peer_codes
            if (year, peer_code) in registry and peer_code != code
        }
        active_codes = [code] + sorted(peer_entities)
        db.execute("DELETE FROM entity")
        db.executemany(
            "INSERT INTO entity VALUES (?, ?, ?)",
            [
                [code, entity["entity"], entity["ico"]],
                *[
                    [peer_code, record["entity"], record["ico"]]
                    for peer_code, record in sorted(peer_entities.items())
                ],
            ],
        )
        try:
            _, fin_loaded = finance_ingest.load_archive(db, paths[fin_key], "FINM", year)
        except (ValueError, OSError, KeyError, zipfile.BadZipFile, duckdb.Error) as error:
            issues.append(
                {"check": "financial_source_rejected", "year": year, "reason": str(error)}
            )
            rejected_years.append(year)
            year_skip_reason[year] = "financial_source_rejected"
            continue
        balance_sheet_available = False
        if roz_key not in paths:
            issues.append(
                {
                    "check": "balance_sheet_source_unavailable",
                    "year": year,
                    "reason": missing.get(roz_key, "not acquired"),
                }
            )
            limitations.add("balance_sheet_unavailable")
        else:
            try:
                finance_ingest.load_archive(db, paths[roz_key], "ROZV", year)
                balance_sheet_available = True
            except (ValueError, OSError, KeyError, zipfile.BadZipFile, duckdb.Error) as error:
                issues.append(
                    {"check": "balance_sheet_rejected", "year": year, "reason": str(error)}
                )
                limitations.add("balance_sheet_unavailable")
        event_available = {"FINM210", "FINM211"} <= fin_loaded
        try:
            year_data, audit = metrics.data_for_year(
                db,
                year,
                active_codes,
                event_available,
                balance_sheet_available=balance_sheet_available,
            )
        except (ValueError, KeyError, duckdb.Error) as error:
            issues.append(
                {"check": "year_validation_rejected", "year": year, "reason": str(error)}
            )
            rejected_years.append(year)
            year_skip_reason[year] = "year_validation_rejected"
            continue
        focus_audit = focus_audit_view(audit, code)
        local_errors = audit.get("local_errors", {})
        focus_errors = local_errors.get(code, {})
        if focus_errors.get("financial"):
            reason = "; ".join(focus_errors["financial"])
            issues.append(
                {"check": "year_validation_rejected", "year": year, "reason": reason}
            )
            rejected_years.append(year)
            year_skip_reason[year] = "focus_financial_validation_rejected"
            continue
        if code not in year_data:
            issues.append(
                {
                    "check": "year_validation_rejected",
                    "year": year,
                    "reason": "Focus municipality data was not accepted",
                }
            )
            rejected_years.append(year)
            year_skip_reason[year] = "focus_data_not_accepted"
            continue
        if focus_audit.get("balance_sheet_status") == "rejected":
            issues.append(
                {
                    "check": "balance_sheet_content_rejected",
                    "year": year,
                    "reason": focus_audit.get("balance_sheet_error"),
                }
            )
            limitations.add("balance_sheet_unavailable")
        recap = year_data[code]["recap"]
        missing_core = [
            item
            for item in CORE_SUMMARY_ITEMS
            if recap.get(item, {}).get("actual") is None
        ]
        if not recap or missing_core:
            issues.append(
                {
                    "check": "core_statement_missing",
                    "year": year,
                    "missing_summary_items": missing_core if recap else ["FINM203:empty"],
                }
            )
            rejected_years.append(year)
            year_skip_reason[year] = "focus_core_statement_missing"
            continue
        population = population_by_year.get(year)
        base = {
            "municipality_code": code,
            "year": year,
            "monitor_entity_id": entity["entity"],
            "ico": entity["ico"],
            "population_exposure": population,
            "population_reference_date": (
                f"{year}-{POPULATION_REFERENCE_DATE}" if population is not None else None
            ),
        }
        factor = factors.get(year)
        budgets = {}
        for stage in STAGES:
            budget = fiscal_metrics(year_data[code], stage)
            budgets[stage] = budget
            rows.append(annual_record(base, budget, stage, factor, base_year=last))
        year_map = mapped_by_year.get(year)
        if year_map is not None:
            try:
                year_functional = metrics.functional_expenditure(
                    db,
                    year_map,
                    [code],
                    year,
                    {code: population},
                    factor,
                    last,
                    config_classification["version"],
                )
                reconciliation_rows, reconciliation_summaries = (
                    metrics.functional_reconciliation(
                        db,
                        year_map,
                        [code],
                        year,
                        config_classification["version"],
                        published={(code, stage): budgets[stage] for stage in STAGES},
                    )
                )
            except (ValueError, KeyError, duckdb.Error) as error:
                issues.append(
                    {
                        "check": "functional_expenditure_rejected",
                        "year": year,
                        "reason": str(error),
                    }
                )
                limitations.add("functional_expenditure_unavailable")
            else:
                functional_rows.extend(year_functional)
                functional_reconciliation_rows.extend(reconciliation_rows)
                functional_reconciliations.extend(reconciliation_summaries)
                for summary_item in reconciliation_summaries:
                    if summary_item["expenditure_type"] == "total" and summary_item.get(
                        "unmapped_source_lines", 0
                    ) > 0:
                        issues.append(
                            {
                                "check": "functional_unmapped_expenditure",
                                "year": year,
                                "budget_stage": summary_item["budget_stage"],
                                "unmapped_source_lines": summary_item[
                                    "unmapped_source_lines"
                                ],
                                "unmapped_total_czk": summary_item["unmapped_total_czk"],
                                "unmapped_paragraphs": summary_item["unmapped_paragraphs"],
                                "unmapped_items": summary_item["unmapped_items"],
                            }
                        )
                        limitations.add("functional_unmapped_expenditure")
                    if summary_item["status"] == "not_reconciled":
                        issues.append(
                            {
                                "check": "functional_reconciliation_mismatch",
                                "year": year,
                                "budget_stage": summary_item["budget_stage"],
                                "expenditure_type": summary_item["expenditure_type"],
                                "internal_reconstruction_status": summary_item[
                                    "internal_reconstruction_status"
                                ],
                                "published_comparison_status": summary_item[
                                    "published_comparison_status"
                                ],
                                "reconciliation_difference_czk": summary_item[
                                    "reconciliation_difference_czk"
                                ],
                                "per_type_status": summary_item.get("per_type_status"),
                                "gross_reconciled": summary_item["gross_reconciled"],
                                "consolidation_explained": summary_item.get(
                                    "consolidation_explained"
                                ),
                            }
                        )
                        limitations.add("functional_reconciliation_failed")
                    elif summary_item["status"] == "not_checked":
                        issues.append(
                            {
                                "check": "functional_reconciliation_not_checked",
                                "year": year,
                                "budget_stage": summary_item["budget_stage"],
                                "expenditure_type": summary_item["expenditure_type"],
                                "published_comparison_status": summary_item[
                                    "published_comparison_status"
                                ],
                                "published_gross_expenditure_czk": summary_item.get(
                                    "published_gross_expenditure_czk"
                                ),
                                "published_consolidation_czk": summary_item.get(
                                    "published_consolidation_czk"
                                ),
                                "published_consolidated_expenditure_czk": summary_item.get(
                                    "published_consolidated_expenditure_czk"
                                ),
                            }
                        )
                        limitations.add("functional_reconciliation_not_checked")
                    elif summary_item["status"] == "incomplete":
                        issues.append(
                            {
                                "check": "functional_reconciliation_incomplete",
                                "year": year,
                                "budget_stage": summary_item["budget_stage"],
                                "expenditure_type": summary_item["expenditure_type"],
                            }
                        )
                        limitations.add("functional_reconciliation_incomplete")
        if peer_enabled:
            by_municipality_audit = audit.get("check_summary", {}).get(
                "by_municipality", {}
            )
            for peer_code in peer_codes:
                peer_bucket = by_municipality_audit.get(peer_code, {})
                audit_info = peer_audit_info(peer_bucket)
                if peer_code not in peer_entities:
                    peer_year_status[(peer_code, year)] = peer_status_record(
                        "missing_accounting_entity",
                        "No MONITOR accounting entity valid for the year",
                        audit_info=audit_info,
                    )
                    continue
                peer_errors = local_errors.get(peer_code, {})
                if peer_errors.get("financial"):
                    reason = "; ".join(peer_errors["financial"])
                    invalid_peer_years.add((peer_code, year))
                    peer_year_status[(peer_code, year)] = peer_status_record(
                        "invalid_financial_record",
                        reason,
                        validation_status="invalid",
                        validation_reason=reason,
                        audit_info=audit_info,
                    )
                    continue
                peer_data = year_data.get(peer_code)
                if peer_data is None:
                    peer_year_status[(peer_code, year)] = peer_status_record(
                        "year_not_processed",
                        "Peer data absent from validated year batch",
                        audit_info=audit_info,
                    )
                    continue
                peer_recap = peer_data["recap"]
                peer_missing_core = [
                    item
                    for item in CORE_SUMMARY_ITEMS
                    if peer_recap.get(item, {}).get("actual") is None
                ]
                if not peer_recap or peer_missing_core:
                    reason = (
                        f"missing summary items: {', '.join(peer_missing_core)}"
                        if peer_recap
                        else "FINM203 empty"
                    )
                    peer_year_status[(peer_code, year)] = peer_status_record(
                        "core_statement_missing", reason, audit_info=audit_info
                    )
                    continue
                peer_discrepancies = [
                    item
                    for item in audit.get("discrepancies", [])
                    if item.get("municipality_code") == peer_code
                ]
                actual_failed = [
                    item
                    for item in peer_discrepancies
                    if item.get("stage") == "actual"
                    and item.get("classification") == "unexplained"
                ]
                if actual_failed:
                    reason = "; ".join(
                        f"{item['stage']}/{item['check']}:{item.get('difference_czk')}"
                        for item in actual_failed
                    )
                    invalid_peer_years.add((peer_code, year))
                    peer_year_status[(peer_code, year)] = peer_status_record(
                        "accounting_validation_failed",
                        reason,
                        validation_status="invalid",
                        validation_reason=reason,
                        audit_info=audit_info,
                    )
                    continue
                limitation_reasons = []
                actual_possible = [
                    item
                    for item in peer_discrepancies
                    if item.get("stage") == "actual"
                    and item.get("classification") == "possible_rounding_not_proven"
                ]
                if actual_possible:
                    limitation_reasons.append(
                        "possible_rounding_not_proven: "
                        + ";".join(item["check"] for item in actual_possible)
                    )
                non_actual_failed = [
                    item
                    for item in peer_discrepancies
                    if item.get("stage") != "actual"
                    and item.get("classification") == "unexplained"
                ]
                if non_actual_failed:
                    limitation_reasons.append(
                        "non_actual_discrepancies: "
                        + ";".join(
                            f"{item['stage']}/{item['check']}"
                            for item in non_actual_failed
                        )
                    )
                if peer_bucket.get("skipped", 0) > 0:
                    limitation_reasons.append(
                        "skipped_checks: "
                        + ", ".join(
                            f"{reason_name}={count}"
                            for reason_name, count in sorted(
                                peer_bucket.get("skipped_reasons", {}).items()
                            )
                        )
                    )
                if peer_errors.get("balance_sheet"):
                    limitation_reasons.append(
                        "balance_sheet_rejected: "
                        + "; ".join(peer_errors["balance_sheet"])
                    )
                validation_status = (
                    "validated_with_limitations"
                    if limitation_reasons
                    else "validated"
                )
                validation_reason = (
                    "; ".join(limitation_reasons) if limitation_reasons else None
                )
                peer_population = population_table.get(peer_code, {}).get(year)
                if peer_population is not None and peer_population <= 0:
                    peer_population = None
                peer_base = {
                    "municipality_code": peer_code,
                    "year": year,
                    "monitor_entity_id": peer_entities[peer_code]["entity"],
                    "ico": peer_entities[peer_code]["ico"],
                    "population_exposure": peer_population,
                    "population_reference_date": (
                        f"{year}-{POPULATION_REFERENCE_DATE}"
                        if peer_population is not None
                        else None
                    ),
                }
                for stage in STAGES:
                    peer_budget = fiscal_metrics(peer_data, stage)
                    peer_rows.append(
                        annual_record(
                            peer_base, peer_budget, stage, factor, base_year=last
                        )
                    )
                peer_year_status[(peer_code, year)] = peer_status_record(
                    "processed",
                    validation_status=validation_status,
                    validation_reason=validation_reason,
                    audit_info=audit_info,
                )
        if event_available:
            tagged_available_years.append(year)
        if year_data[code]["has_copied_lines"]:
            copied_lines[str(year)] = True
        audits[str(year)] = json_ready(focus_audit)
        processed_years.append(year)
    if not rows or not processed_years:
        validation = json_ready(
            {
                "status": "no_usable_financial_year",
                "unavailable_sources": missing,
                "issues": issues,
                "years_requested": list(range(first, last + 1)),
                "years_processed": [],
                "years_rejected": rejected_years,
                "limitations": sorted(limitations),
                "publication_approval": "pending",
            }
        )
        write_json(destination / "validation.json", validation)
        checkpoint.update(
            state="no_usable_financial_year",
            files={
                file.name: sha256(file)
                for file in sorted(destination.iterdir())
                if file.is_file()
            },
        )
        write_json(checkpoint_path, checkpoint)
        raise ValueError("No usable MONITOR financial year for the requested window")
    add_five_year_indicators(rows, base_year=last)
    if peer_rows:
        add_five_year_indicators(peer_rows, base_year=last)
    coverage = annual_coverage(rows)
    discrepancies = []
    for year in sorted(audits):
        discrepancies.extend(audits[year]["discrepancies"])
    check_keys = ("checked", "passed", "skipped", "possible_rounding", "failed")
    audit_summary = {
        key: sum(audit["check_summary"][key] for audit in audits.values())
        for key in check_keys
    }
    audit_summary["skipped_reasons"] = {}
    for audit in audits.values():
        for reason, count in audit["check_summary"].get("skipped_reasons", {}).items():
            audit_summary["skipped_reasons"][reason] = (
                audit_summary["skipped_reasons"].get(reason, 0) + count
            )
    audit_summary["by_year"] = {
        year: audit["check_summary"] for year, audit in audits.items()
    }
    reconciliation_coverage = {
        "entries": len(functional_reconciliations),
        "status_counts": {},
        "internal_reconstruction_status_counts": {},
        "published_comparison_status_counts": {},
    }
    for item in functional_reconciliations:
        for field, key in (
            ("status", "status_counts"),
            (
                "internal_reconstruction_status",
                "internal_reconstruction_status_counts",
            ),
            ("published_comparison_status", "published_comparison_status_counts"),
        ):
            value = item[field]
            reconciliation_coverage[key][value] = (
                reconciliation_coverage[key].get(value, 0) + 1
            )
    possible_rounding = sum(
        1
        for item in discrepancies
        if item.get("classification") == "possible_rounding_not_proven"
    )
    unexplained = sum(
        1 for item in discrepancies if item.get("classification") == "unexplained"
    )
    if possible_rounding:
        limitations.add("possible_rounding_discrepancies_not_proven")
    if unexplained:
        limitations.add("unexplained_validation_discrepancies")
    if coverage:
        limitations.add("annual_coverage_missing")
    latest_year = max(processed_years)
    comparison_rows, period_rows, member_rows, peer_validation_rows = [], [], [], []
    peer_validation_summary = None
    if peer_enabled:
        comparison_rows = peer_analysis.comparison_rows(
            code,
            rows,
            peer_rows,
            selection,
            processed_years,
            last,
            invalid_peer_years=invalid_peer_years,
        )
        period_rows = peer_analysis.period_summary_rows(
            code,
            rows,
            peer_rows,
            selection,
            processed_years,
            last,
            invalid_peer_years=invalid_peer_years,
            requested_first=first,
            requested_last=last,
        )
        member_rows = peer_analysis.peer_member_rows(
            selection, population_table, directory, code, first, last
        )
        for peer_code in peer_codes:
            for year in range(first, last + 1):
                record = peer_year_status.get((peer_code, year))
                if record is None:
                    record = peer_status_record(
                        "comparable_year_unavailable",
                        year_skip_reason.get(year, "Focus year was not processed"),
                    )
                cohorts_for_year = sorted(
                    cohort
                    for cohort, by_year in selection["cohorts"].items()
                    if peer_code in by_year.get(year, set())
                )
                registry_record = registry.get((year, peer_code))
                peer_population = population_table.get(peer_code, {}).get(year)
                if peer_population is not None and peer_population <= 0:
                    peer_population = None
                row = {
                    "year": year,
                    "municipality_code": peer_code,
                    "municipality": directory.get(peer_code, {}).get("name"),
                    "cohorts": ";".join(cohorts_for_year) or None,
                    "population_exposure": peer_population,
                    "population_reference_date": (
                        f"{year}-{POPULATION_REFERENCE_DATE}"
                        if peer_population is not None
                        else None
                    ),
                    "monitor_entity_id": (
                        registry_record["entity"] if registry_record else None
                    ),
                    "ico": registry_record["ico"] if registry_record else None,
                    "financial_year_processed": record["status"] == "processed",
                    "financial_year_status": record["status"],
                    "financial_year_reason": record["reason"],
                    "validation_status": record["validation_status"],
                    "validation_reason": record["validation_reason"],
                    **record["audit"],
                }
                peer_validation_rows.append(row)
        status_counts = {}
        validation_status_counts = {}
        audit_totals = {
            "audit_checked": 0,
            "audit_passed": 0,
            "audit_skipped": 0,
            "audit_failed": 0,
            "audit_possible_rounding": 0,
        }
        for row in peer_validation_rows:
            status = row["financial_year_status"]
            status_counts[status] = status_counts.get(status, 0) + 1
            validation_status = row["validation_status"]
            validation_status_counts[validation_status] = (
                validation_status_counts.get(validation_status, 0) + 1
            )
            for key in audit_totals:
                audit_totals[key] += row[key]
        latest_coverage = [
            {
                key: row[key]
                for key in (
                    "year",
                    "cohort",
                    "metric",
                    "focus_value",
                    "peer_count_eligible",
                    "peer_count_observed",
                    "peer_count_missing",
                    "peer_count_invalid",
                    "peer_count_no_financial_record",
                    "peer_count_metric_missing",
                    "peer_median",
                    "focus_percentile_rank",
                )
            }
            for row in comparison_rows
            if row["year"] == latest_year
        ]
        requested_years = list(range(first, last + 1))
        comparable_year_gaps = [
            year for year in requested_years if year not in processed_years
        ]
        observed_peer_values = any(
            row["peer_count_observed"] > 0 for row in comparison_rows
        )
        if not peer_codes or not observed_peer_values:
            coverage_status = "unavailable"
        else:
            limited = bool(comparable_year_gaps) or any(
                row["financial_year_status"] != "processed"
                or row["validation_status"] != "validated"
                for row in peer_validation_rows
            ) or any(
                row["peer_count_observed"] < row["peer_count_eligible"]
                or row["peer_count_invalid"] > 0
                or row["peer_count_no_financial_record"] > 0
                or row["peer_count_metric_missing"] > 0
                for row in comparison_rows
            ) or any(
                row["peer_count_missing"] > 0 or not row["years_contiguous"]
                for row in period_rows
            )
            coverage_status = "limited_coverage" if limited else "full_coverage"
        coverage_policy = (
            "Descriptive peer statistics are reported for every available valid "
            "observation; no minimum sample-size threshold is asserted. Coverage is "
            "full_coverage when every eligible peer-year is validated and observed for "
            "every metric over a contiguous year set, limited_coverage when missing, "
            "invalid, limited-validation or incomplete-year data reduce coverage, and "
            "unavailable when no eligible peers or no comparable observations remain."
        )
        peer_validation_summary = json_ready(
            {
                "mode": selection["mode"],
                "method": selection["method"],
                "primary_cohort": selection["primary_cohort"],
                "population_band": selection["population_band"],
                "band_source": selection["band_source"],
                "band_rule": selection["band_rule"],
                "focus_population": selection["focus_population"],
                "focus_reference_date": selection["focus_reference_date"],
                "baseline_year": selection["baseline_year"],
                "baseline_reference_date": (
                    f"{selection['baseline_year']}-{POPULATION_REFERENCE_DATE}"
                    if selection["baseline_year"] is not None
                    else None
                ),
                "selection_status": selection["selection_status"],
                "exclusions": selection["exclusions"],
                "fallback": selection["fallback"],
                "notes": selection["notes"],
                "cohorts": list(selection["cohorts"]),
                "cohort_counts_by_year": selection["cohort_counts_by_year"],
                "selected_peer_codes": peer_codes,
                "selected_peer_count": len(peer_codes),
                "requested_years": requested_years,
                "comparable_years": processed_years,
                "comparable_year_gaps": comparable_year_gaps,
                "years_contiguous": not comparable_year_gaps,
                "coverage_status": coverage_status,
                "coverage_policy": coverage_policy,
                "selection_bias": (
                    "Size-band peers describe municipalities with similar population; "
                    "they are not a causal control group. Service responsibilities, "
                    "administrative role, subsidies and one-off investments can differ. "
                    "The focus municipality is excluded."
                ),
                "rationale": (
                    "Without a user band, automatic selection uses the adaptive rule "
                    "multiplicative_50_150_v1: lower = floor(0.5 * focus population) and "
                    "upper = ceil(1.5 * focus population) from 31 December before the "
                    "first requested year. Fixed cohort: baseline population in the "
                    "resolved band. Dynamic cohort: annual population in the same band. "
                    "Explicit mode uses the declared peer list. Peer period summaries "
                    "require cohort membership in every included year and complete "
                    "annual values for all included years; annual comparisons use the "
                    "same indicator definitions, population exposure and CPI base year."
                ),
                "peer_years_requested": len(peer_codes) * len(requested_years),
                "peer_year_status_counts": status_counts,
                "peer_validation_status_counts": validation_status_counts,
                "peer_audit_summary": audit_totals,
                "invalid_peer_years": [
                    {"year": year, "municipality_code": peer_code}
                    for peer_code, year in sorted(invalid_peer_years)
                ],
                "peer_years_processed": status_counts.get("processed", 0),
                "peer_population_missing_processed_years": sum(
                    1
                    for row in peer_validation_rows
                    if row["financial_year_status"] == "processed"
                    and row["population_exposure"] is None
                ),
                "latest_year_metric_coverage": latest_coverage,
                "files": {
                    "members": "peer_members.csv",
                    "annual": "peer_annual.csv",
                    "comparison": "peer_comparison.csv",
                    "period_summary": "peer_period_summary.csv",
                    "validation": "peer_validation.csv",
                },
            }
        )
        if invalid_peer_years:
            issues.append(
                {
                    "check": "peer_accounting_validation_failed",
                    "count": len(invalid_peer_years),
                    "years": sorted({year for _, year in invalid_peer_years}),
                    "municipality_codes": sorted(
                        {peer_code for peer_code, _ in invalid_peer_years}
                    ),
                }
            )
            limitations.add("peer_validation_failed_years")
        if coverage_status == "unavailable":
            issues.append(
                {
                    "check": "peer_comparison_unavailable",
                    "reason": (
                        "No eligible peers were selected"
                        if not peer_codes
                        else "No comparable peer observations remain"
                    ),
                }
            )
            limitations.add("peer_comparison_unavailable")
        elif coverage_status == "limited_coverage":
            issues.append(
                {
                    "check": "peer_comparison_limited_coverage",
                    "selected_peer_count": len(peer_codes),
                    "peer_year_status_counts": status_counts,
                    "peer_validation_status_counts": validation_status_counts,
                }
            )
            limitations.add("peer_comparison_limited_coverage")
        if comparable_year_gaps:
            issues.append(
                {
                    "check": "peer_comparable_year_gaps",
                    "missing_years": comparable_year_gaps,
                    "included_years": processed_years,
                }
            )
            limitations.add("peer_comparable_year_gaps")
    material_failure = unexplained > 0 or "functional_reconciliation_failed" in limitations
    if material_failure:
        status = "validation_failed"
    elif issues or rejected_years or missing or limitations:
        status = "complete_with_limitations"
    else:
        status = "complete"
    evidence = summary(rows, municipality, entities, classification_meta, last)
    evidence["findings"].extend(
        functional_evidence(
            functional_rows,
            functional_reconciliations,
            rows,
            last,
            {
                name: rule.get("label")
                for name, rule in (config_classification.get("functions") or {}).items()
            },
        )
    )
    if peer_enabled:
        coverage_status = peer_validation_summary["coverage_status"]
        evidence["findings"].extend(
            peer_analysis.comparison_evidence(
                comparison_rows,
                period_rows,
                selection,
                last,
                latest_year,
                coverage_status=coverage_status,
            )
        )
        evidence["peer_comparison"] = {
            key: peer_validation_summary[key]
            for key in (
                "mode",
                "method",
                "primary_cohort",
                "population_band",
                "band_source",
                "band_rule",
                "focus_population",
                "focus_reference_date",
                "baseline_year",
                "baseline_reference_date",
                "selection_status",
                "exclusions",
                "fallback",
                "notes",
                "cohorts",
                "cohort_counts_by_year",
                "selected_peer_codes",
                "selected_peer_count",
                "requested_years",
                "comparable_years",
                "comparable_year_gaps",
                "years_contiguous",
                "coverage_status",
                "coverage_policy",
                "selection_bias",
                "rationale",
                "files",
            )
        }
        evidence["peer_comparison"]["selection_dependencies"] = {
            "direct_metric_sources": "listed per finding in direct_source_ids",
            "automatic_selection_sources": [
                "municipal_territories",
                "csu_population",
                "monitor_ucjed",
            ],
            "explicit_selection_sources": ["municipal_territories", "monitor_ucjed"],
            "membership_file": "peer_members.csv",
            "selection_metadata": {
                "file": "validation.json",
                "field": "peer_comparison",
            },
        }
    validation = json_ready(
        {
            "status": status,
            "unavailable_sources": missing,
            "issues": issues,
            "years_requested": list(range(first, last + 1)),
            "years_processed": processed_years,
            "years_rejected": rejected_years,
            "annual_coverage": coverage,
            "audits": audits,
            "audit_checks": audit_summary["checked"],
            "audit_summary": audit_summary,
            "discrepancies": discrepancies,
            "copied_lines_reported": copied_lines,
            "tagged_events_available_years": tagged_available_years,
            "classification": classification_meta,
            "population_exposure": {
                "source_id": "csu_population",
                "indicator": POPULATION_INDICATOR,
                "sex_total_code": "0",
                "reference_date": "31 December (closing stock)",
                "by_year": {
                    str(year): population_by_year.get(year)
                    for year in range(first, last + 1)
                },
            },
            "functional_reconciliation": functional_reconciliations,
            "functional_reconciliation_coverage": reconciliation_coverage,
            "debt_metric_definition": (
                "Selected-account debt sum over balance-sheet accounts "
                "281, 282, 283, 289, 322, 326, 362, 451, 452, 453, 456, 457. "
                "Published only when all selected accounts are observed and non-null. "
                "This is not the statutory fiscal-rule debt definition and excludes account 459."
            ),
            "price_index": {
                "name": "ČSÚ CEN0101H annual average consumer price inflation (6134J06)",
                "base_year": last,
                "available": bool(factors),
            },
            "limitations": sorted(limitations),
            "multi_year_rule": (
                "Fields with the five_year_ prefix require five consecutive actual years; "
                "earlier years are null by design"
            ),
            "value_semantics": (
                "null denotes missing or unavailable data; zero denotes an observed zero"
            ),
            "publication_approval": "pending",
            **({"peer_comparison": peer_validation_summary} if peer_enabled else {}),
        }
    )
    write_json(destination / "validation.json", validation)
    write_json(destination / "evidence.json", evidence)
    write_json(destination / "run_identity.json", identity)
    selection_parameter_summary = {
        "mode": selection["mode"],
        "method": selection["method"],
        "primary_cohort": selection["primary_cohort"],
        "population_band": selection["population_band"],
        "band_source": selection["band_source"],
        "band_rule": selection["band_rule"],
        "focus_population": selection["focus_population"],
        "focus_reference_date": selection["focus_reference_date"],
        "baseline_year": selection["baseline_year"],
        "selection_status": selection["selection_status"],
        "exclusions": selection["exclusions"],
        "fallback": selection["fallback"],
        "notes": selection["notes"],
        "cohort_counts_by_year": selection["cohort_counts_by_year"],
        "selected_peer_codes": peer_codes,
    }
    write_json(
        destination / "parameters.json",
        json_ready(
            {
                "request": {
                    "query": query,
                    "district": district,
                    "first": first,
                    "last": last,
                    "peers": peer_option["mode"],
                    "peer_min": peer_min,
                    "peer_max": peer_max,
                },
                **parameters,
                "classification": classification_meta,
                "budget_stages": list(STAGES),
                "accounting_entities": entities,
                "population_exposure_by_year": {
                    str(year): population_by_year.get(year)
                    for year in range(first, last + 1)
                },
                "peer_selection": selection_parameter_summary,
            }
        ),
    )
    write_csv(destination / "annual.csv", rows)
    if functional_rows:
        write_csv(destination / "functional_expenditure.csv", functional_rows)
    if functional_reconciliation_rows:
        write_csv(
            destination / "functional_reconciliation.csv", functional_reconciliation_rows
        )
    if peer_enabled:
        peer_fields = list(peer_rows[0]) if peer_rows else list(rows[0])
        peer_analysis.write_table(destination / "peer_annual.csv", peer_fields, peer_rows)
        peer_analysis.write_table(
            destination / "peer_members.csv", peer_analysis.PEER_MEMBER_FIELDS, member_rows
        )
        peer_analysis.write_table(
            destination / "peer_comparison.csv",
            peer_analysis.COMPARISON_FIELDS,
            comparison_rows,
        )
        peer_analysis.write_table(
            destination / "peer_period_summary.csv",
            peer_analysis.PERIOD_SUMMARY_FIELDS,
            period_rows,
        )
        peer_analysis.write_table(
            destination / "peer_validation.csv",
            peer_analysis.PEER_VALIDATION_FIELDS,
            peer_validation_rows,
        )
    peer_context = None
    if peer_enabled:
        peer_context = {
            "selection": selection,
            "comparison_rows": comparison_rows,
            "period_rows": period_rows,
            "latest_year": latest_year,
            "processed_years": processed_years,
            "validation": peer_validation_summary,
        }
    report(
        destination,
        evidence,
        validation,
        parameters,
        rows,
        functional_rows,
        config_classification,
        peer_context=peer_context,
    )
    checkpoint.update(
        state=status,
        usable_actual_years=processed_years,
        peer_comparison_enabled=peer_enabled,
        files={
            file.name: sha256(file)
            for file in sorted(destination.iterdir())
            if file.is_file()
        },
    )
    write_json(checkpoint_path, checkpoint)
    if status == "validation_failed":
        raise ValueError(
            "Finance validation failed: unexplained audit discrepancies or unreconciled "
            "functional expenditure; see validation.json"
        )
    return checkpoint, False
