"""Financial reconciliation and descriptive municipal indicators."""

import math
from collections import defaultdict
from decimal import Decimal
from functools import reduce
from math import gcd
from statistics import mean, pstdev

from municipal_framework.cz.finance_ingest import AMOUNTS
from municipal_framework.domain_statuses import Reconciliation
from municipal_framework.status_rules import Coverage, Value
from municipal_framework.validate import records

ZERO = Decimal(0)
PENNY = Decimal("0.01")
SUMMARY_LINES = {
    "tax_revenue": "4010",
    "non_tax_revenue": "4020",
    "capital_revenue": "4030",
    "total_transfers_gross": "4040",
    "total_revenue_gross": "4050",
    "revenue_consolidation": "4060",
    "total_revenue": "4200",
    "current_expenditure_gross": "4210",
    "capital_expenditure": "4220",
    "total_expenditure_gross": "4240",
    "expenditure_consolidation": "4250",
    "total_expenditure": "4430",
    "budget_balance": "4440",
    "financing_operations": "4450",
    "financing_consolidation": "4460",
    "financing_operations_after_consolidation": "4470",
}
DETAIL_FILTERS = {
    "tax_revenue": "item LIKE '1%'",
    "non_tax_revenue": "item LIKE '2%'",
    "capital_revenue": "item LIKE '3%'",
    "total_transfers_gross": "item LIKE '4%'",
    "current_transfers_gross": "item LIKE '41%'",
    "capital_transfers": "item LIKE '42%'",
    "current_expenditure_gross": "item LIKE '5%'",
    "capital_expenditure": "item LIKE '6%'",
    "interest": "item = '5141' AND part = '000200'",
    "land_purchases": "item = '6130' AND part = '000200'",
    "buildings_and_structures_acquisition": "item = '6121' AND part = '000200'",
    "land_sale_revenue": "item = '3111' AND part = '000100'",
    "other_real_estate_sale_revenue": "item = '3112' AND part = '000100'",
    "property_rental_revenue": "item IN ('2131', '2132') AND part = '000100'",
    "housing_rental_revenue": "item = '2132' AND paragraph = '3612' AND part = '000100'",
    "capital_internal_warning": "item LIKE '425%' OR item LIKE '636%'",
}
PRINCIPAL = ("8112", "8114", "8122", "8124", "8212", "8214", "8222", "8224")
DEBT_INCOMPLETE = "incomplete"  # Some of the debt accounts are missing.
DEBT_ACCOUNTS = ("281", "282", "283", "289", "322", "326", "362", "451", "452", "453", "456", "457")
CASH_ACCOUNTS = ("068", "231", "236", "241", "244", "261")
NON_MONEY_BUDGET_FIELDS = {
    "debt_accounts_observed",
    "debt_accounts_missing",
    "debt_accounts_null",
    "debt_balance_status",
}
REAL_KEYS = (
    "total_revenue",
    "total_expenditure",
    "current_revenue",
    "current_expenditure",
    "operating_balance",
    "operating_balance_excluding_tagged_events",
    "capital_expenditure",
    "capital_transfers",
    "debt_balance",
    "debt_selected_accounts_partial",
    "debt_service",
    "bank_reserves",
    "operating_balance_after_principal",
)
PER_CAPITA_KEYS = (
    "total_revenue",
    "total_expenditure",
    "current_revenue",
    "current_expenditure",
    "operating_balance",
    "operating_balance_after_principal",
    "capital_expenditure",
    "debt_balance",
)
SUMMARY_CHECK_TERMS = {
    "revenue_after_consolidation": 3,
    "expenditure_after_consolidation": 3,
    "budget_balance": 3,
    "financing_line_8000": 2,
    "financing_minus_cash_balance": 3,
}


def add_if_known(*values):
    return sum(values) if all(value is not None for value in values) else None


def subtract(value, *deductions):
    if value is None or any(cost is None for cost in deductions):
        return None
    return value - sum(deductions)


def per(value, base, scale=1):
    if value is None or base is None or base <= 0:
        return None
    return round(scale * float(value) / float(base), 6)


def by_municipality(rows):
    grouped = defaultdict(dict)
    for row in rows:
        code = row.pop("municipality_code")
        item = row.pop("item")
        if item in grouped[code]:
            raise ValueError(f"Duplicate return line {code}/{item}")
        grouped[code][item] = row
    return grouped


def selected_flows(db, table, column, filters, codes, *, actual_only=False):
    """Distinguish a known zero on a valid report from an incomplete record group."""
    stages = ("actual",) if actual_only else AMOUNTS
    columns = [
        f"CASE WHEN count(*) FILTER (WHERE ({condition}) AND {stage} IS NULL) = 0 "
        f"THEN coalesce(sum({stage}) FILTER (WHERE {condition}),0) END AS {key}_{stage}"
        for key, condition in filters.items()
        for stage in stages
    ]
    return {
        row["municipality_code"]: row
        for row in records(
            db.execute(
                f"SELECT {column}, {', '.join(columns)} FROM {table} "
                f"WHERE {column} IN (SELECT unnest(?)) GROUP BY {column}",
                [list(codes)],
            )
        )
    }


def numeric_values(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from numeric_values(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from numeric_values(item)
    elif isinstance(value, Decimal):
        yield value
    elif isinstance(value, int) and not isinstance(value, bool):
        yield Decimal(value)
    elif isinstance(value, float) and math.isfinite(value):
        yield Decimal(str(value))


def observed_quantization(values):
    """Return the observed common quantum in CZK when at least 1 CZK is observable."""
    cents = []
    for value in values:
        if value is None:
            continue
        amount = Decimal(str(value)) if not isinstance(value, Decimal) else value
        if not amount.is_finite() or amount == 0:
            continue
        scaled = abs(amount) * 100
        if scaled != scaled.to_integral_value():
            return None
        cents.append(int(scaled))
    if not cents:
        return None
    unit = reduce(gcd, cents)
    return Decimal(unit) / Decimal(100) if unit >= 100 else None


def classify_discrepancy(item, quantization_unit, terms):
    """Attach only a justified, conservative quantization bound; never assert proof."""
    if quantization_unit is not None and quantization_unit > PENNY and terms:
        bound = Decimal(terms) * Decimal(quantization_unit) / Decimal(2)
        item["rounding_terms"] = terms
        item["quantization_unit_czk"] = quantization_unit
        item["rounding_error_bound_czk"] = bound
        item["rounding_basis"] = (
            "observed common source quantization; independent rounding to nearest "
            "quantum gives absolute bound terms * quantum / 2"
        )
        if abs(item["difference_czk"]) <= bound:
            item["classification"] = "possible_rounding_not_proven"
            return item
    item["classification"] = "unexplained"
    return item


def empty_audit_bucket():
    return {
        "checked": 0,
        "passed": 0,
        "skipped": 0,
        "possible_rounding": 0,
        "failed": 0,
        "skipped_reasons": {},
        "skipped_checks": [],
    }


def audit_checks(db, year, recap, financing, detail, codes=None, quantization_by_code=None):
    mismatches = []
    quantization_by_code = quantization_by_code or {}
    summary = empty_audit_bucket()
    by_municipality = {}
    summary["by_municipality"] = by_municipality

    def code_summary(code):
        return by_municipality.setdefault(code, empty_audit_bucket())

    def skip(code, stage, field, reason, missing):
        record = {
            "municipality_code": code,
            "year": year,
            "stage": stage,
            "check": field,
            "reason": reason,
            "missing_operands": missing,
        }
        for target in (summary, code_summary(code)):
            target["skipped"] += 1
            target["skipped_reasons"][reason] = (
                target["skipped_reasons"].get(reason, 0) + 1
            )
            target["skipped_checks"].append(record)

    def check(
        code,
        stage,
        field,
        observed,
        expected,
        terms,
        observed_reason=None,
        expected_reason=None,
    ):
        if observed is None or expected is None:
            reasons, missing = [], []
            if observed is None:
                reason = observed_reason or "missing_observed_operand"
                reasons.append(reason)
                missing.append(reason.removesuffix("_absent").removesuffix("_missing"))
            if expected is None:
                reason = expected_reason or "missing_expected_operand"
                reasons.append(reason)
                missing.append(reason.removesuffix("_absent").removesuffix("_missing"))
            skip(code, stage, field, "+".join(reasons), missing)
            return
        code_bucket = code_summary(code)
        for target in (summary, code_bucket):
            target["checked"] += 1
        delta = observed - expected
        if abs(delta) <= PENNY:
            for target in (summary, code_bucket):
                target["passed"] += 1
            return
        item = {
            "municipality_code": code,
            "year": year,
            "stage": stage,
            "check": field,
            "calculated": observed,
            "published": expected,
            "difference_czk": delta,
        }
        classify_discrepancy(item, quantization_by_code.get(code), terms)
        mismatches.append(item)
        key = (
            "possible_rounding"
            if item["classification"] == "possible_rounding_not_proven"
            else "failed"
        )
        for target in (summary, code_bucket):
            target[key] += 1

    count = dict(
        db.execute("SELECT municipality_code, count(*) FROM FINM201 GROUP BY 1").fetchall()
    )
    if codes is None:
        expected_codes = sorted(set(recap) | set(financing) | set(detail))
    else:
        expected_codes = sorted(set(codes))
    for code in expected_codes:
        code_summary(code)
    for code in expected_codes:
        recap_code = recap.get(code, {})
        financing_code = financing.get(code)
        detail_code = detail.get(code)
        terms_detail = count.get(code, 0) + 1
        for stage in AMOUNTS:
            summary_values = {
                key: recap_code.get(item, {}).get(stage) for key, item in SUMMARY_LINES.items()
            }
            for field in sorted(DETAIL_FILTERS.keys() & SUMMARY_LINES.keys()):
                if detail_code is None:
                    observed = None
                    observed_reason = "detail_group_absent"
                else:
                    observed = detail_code.get(f"{field}_{stage}")
                    observed_reason = "detail_value_missing" if observed is None else None
                expected = summary_values[field]
                check(
                    code,
                    stage,
                    field,
                    observed,
                    expected,
                    terms_detail,
                    observed_reason=observed_reason,
                    expected_reason="summary_value_missing" if expected is None else None,
                )
            for field, first, second, terms in (
                (
                    "revenue_after_consolidation",
                    "total_revenue_gross",
                    "revenue_consolidation",
                    SUMMARY_CHECK_TERMS["revenue_after_consolidation"],
                ),
                (
                    "expenditure_after_consolidation",
                    "total_expenditure_gross",
                    "expenditure_consolidation",
                    SUMMARY_CHECK_TERMS["expenditure_after_consolidation"],
                ),
            ):
                observed = subtract(summary_values[first], summary_values[second])
                expected = summary_values[
                    "total_revenue"
                    if field == "revenue_after_consolidation"
                    else "total_expenditure"
                ]
                check(
                    code,
                    stage,
                    field,
                    observed,
                    expected,
                    terms,
                    observed_reason="summary_operand_missing" if observed is None else None,
                    expected_reason="summary_value_missing" if expected is None else None,
                )
            observed = subtract(
                summary_values["total_revenue"], summary_values["total_expenditure"]
            )
            expected = summary_values["budget_balance"]
            check(
                code,
                stage,
                "budget_balance",
                observed,
                expected,
                SUMMARY_CHECK_TERMS["budget_balance"],
                observed_reason="summary_operand_missing" if observed is None else None,
                expected_reason="summary_value_missing" if expected is None else None,
            )
            if financing_code is None:
                observed = None
                observed_reason = "financing_group_absent"
            else:
                observed = financing_code.get("8000", {}).get(stage)
                observed_reason = "financing_value_missing" if observed is None else None
            expected = summary_values["financing_operations"]
            check(
                code,
                stage,
                "financing_line_8000",
                observed,
                expected,
                SUMMARY_CHECK_TERMS["financing_line_8000"],
                observed_reason=observed_reason,
                expected_reason="summary_value_missing" if expected is None else None,
            )
            observed = subtract(ZERO, summary_values["budget_balance"])
            expected = summary_values["financing_operations_after_consolidation"]
            check(
                code,
                stage,
                "financing_minus_cash_balance",
                observed,
                expected,
                SUMMARY_CHECK_TERMS["financing_minus_cash_balance"],
                observed_reason="summary_operand_missing" if observed is None else None,
                expected_reason="summary_value_missing" if expected is None else None,
            )
    return summary, mismatches


def financial_local_errors(db, year, codes):
    codes = sorted(set(codes))
    local_errors = {code: {"financial": [], "balance_sheet": []} for code in codes}
    duplicate_keys = {
        "FINM201": "municipality_code, part, item_type, paragraph, item",
        "FINM202": "municipality_code, item",
        "FINM203": "municipality_code, item",
        "FINM204": "municipality_code, item",
    }
    for table, fields in duplicate_keys.items():
        duplicates = db.execute(
            f"SELECT {fields} FROM {table} GROUP BY {fields} HAVING count(*) > 1"
        ).fetchall()
        grouped = defaultdict(list)
        for row in duplicates:
            grouped[row[0]].append(tuple(row[1:]))
        for code, rows in grouped.items():
            if code in local_errors:
                local_errors[code]["financial"].append(
                    f"Conflicting rows in {year} {table}: {rows[:5]}"
                )
    invalid = records(
        db.execute(
            """
        SELECT municipality_code, part, item_type, paragraph, item FROM FINM201
        WHERE NOT regexp_full_match(item, '[1-6][0-9]{3}')
           OR (part = '000100' AND (item_type <> '2' OR left(item,1) > '4'))
           OR (part = '000200' AND (item_type <> '3' OR left(item,1) < '5'))
           OR part NOT IN ('000100','000200')
        """
        )
    )
    invalid_by_code = defaultdict(list)
    for row in invalid:
        code = row.pop("municipality_code")
        invalid_by_code[code].append(row)
    for code, rows in invalid_by_code.items():
        if code in local_errors:
            local_errors[code]["financial"].append(
                f"Unexpected flow codes for {year}: {rows[:5]}"
            )
    return local_errors


def data_for_year(
    db, year, codes, event_available, *, balance_sheet_available=True, audit_codes=None
):
    codes = sorted(set(codes))
    local_errors = financial_local_errors(db, year, codes)
    valid_codes = [code for code in codes if not local_errors[code]["financial"]]
    if valid_codes:
        recap = by_municipality(
            records(
                db.execute(
                    "SELECT * FROM FINM203 WHERE municipality_code IN (SELECT unnest(?)) "
                    "ORDER BY 1,7",
                    [valid_codes],
                )
            )
        )
        bank = by_municipality(
            records(
                db.execute(
                    "SELECT * FROM FINM204 WHERE municipality_code IN (SELECT unnest(?)) "
                    "ORDER BY 1,7",
                    [valid_codes],
                )
            )
        )
        financing = by_municipality(
            records(
                db.execute(
                    "SELECT * FROM FINM202 WHERE municipality_code IN (SELECT unnest(?)) "
                    "ORDER BY 1,7",
                    [valid_codes],
                )
            )
        )
        detail = selected_flows(
            db, "FINM201", "municipality_code", DETAIL_FILTERS, valid_codes
        )
    else:
        recap, bank, financing, detail = {}, {}, {}, {}
    stocks = defaultdict(dict)
    if balance_sheet_available:
        duplicates = db.execute(
            "SELECT municipality_code, item, account FROM ROZV "
            "GROUP BY municipality_code, item, account HAVING count(*) > 1"
        ).fetchall()
        grouped = defaultdict(list)
        for row in duplicates:
            grouped[row[0]].append(tuple(row[1:]))
        for code, rows in grouped.items():
            if code in local_errors:
                local_errors[code]["balance_sheet"].append(
                    f"Conflicting rows in {year} ROZV: {rows[:5]}"
                )
        rejected_stock = {
            code for code, errors in local_errors.items() if errors["balance_sheet"]
        }
        if valid_codes:
            for row in records(
                db.execute(
                    "SELECT municipality_code, item, account, closing FROM ROZV "
                    "WHERE municipality_code IN (SELECT unnest(?)) ORDER BY 1,2,3",
                    [valid_codes],
                )
            ):
                code = row["municipality_code"]
                if code in rejected_stock:
                    continue
                try:
                    if row["account"] in CASH_ACCOUNTS or (
                        row["account"] in DEBT_ACCOUNTS and row["item"].startswith("D.")
                    ):
                        if row["account"] in stocks[code]:
                            raise ValueError(
                                f"Ambiguous synthetic account {year} "
                                f"{code}/{row['account']}"
                            )
                        stocks[code][row["account"]] = row["closing"]
                    if row["item"] in ("AKTIVA", "PASIVA"):
                        stocks[code][row["item"]] = row["closing"]
                except ValueError as error:
                    local_errors[code]["balance_sheet"].append(str(error))
                    stocks[code].clear()
                    rejected_stock.add(code)
    audit_expected = sorted(
        set(codes if audit_codes is None else audit_codes) & set(valid_codes)
    )
    quantization_by_code = {}
    for code in audit_expected:
        values = []
        for group in (
            recap.get(code, {}),
            financing.get(code, {}),
            detail.get(code, {}),
            bank.get(code, {}),
            stocks[code],
        ):
            values.extend(numeric_values(group))
        quantization_by_code[code] = observed_quantization(values)
    audit_summary, audit = audit_checks(
        db, year, recap, financing, detail, audit_expected, quantization_by_code
    )
    events = {}
    if event_available and valid_codes:
        for kind, table, condition in (
            ("revenue", "FINM210", "left(item,1) in ('1','2') OR item LIKE '41%'"),
            ("expenditure", "FINM211", "item LIKE '5%'"),
        ):
            events[kind] = selected_flows(
                db,
                table,
                "municipality_code",
                {"current": condition},
                valid_codes,
                actual_only=True,
            )
    copied = {
        table: {
            code: count
            for code, count in db.execute(
                f"SELECT municipality_code,count(*) FROM {table} WHERE coalesce(copied,'')<>'' "
                "GROUP BY 1 ORDER BY 1"
            ).fetchall()
        }
        for table in ("FINM201", "FINM202", "FINM203", "FINM204")
    }
    data = {}
    for code in valid_codes:
        data[code] = {
            "recap": recap.get(code, {}),
            "detail": detail.get(code, {}),
            "stock": stocks[code],
            "financing": financing.get(code, {}),
            "bank": bank.get(code, {}),
            "events": {
                kind: group.get(code, {}).get("current_actual", ZERO)
                for kind, group in events.items()
            }
            if recap.get(code, {}).get("4200", {}).get("actual") is not None
            else {},
            "has_copied_lines": any(code in groups for groups in copied.values()),
        }
    for code in audit_expected:
        code_bucket = audit_summary["by_municipality"].setdefault(
            code, empty_audit_bucket()
        )
        balance_sheet_errors = local_errors.get(code, {}).get("balance_sheet", [])
        if not balance_sheet_available:
            balance_sheet_status = Value.UNAVAILABLE
            skip_reason = "balance_sheet_unavailable"
        elif balance_sheet_errors:
            balance_sheet_status = Value.REJECTED
            skip_reason = "balance_sheet_rejected"
        else:
            balance_sheet_status = "used"
            assets, liabilities = (
                stocks[code].get(item) for item in ("AKTIVA", "PASIVA")
            )
            if assets is None or liabilities is None:
                skip_reason = "missing_assets_or_liabilities"
            else:
                skip_reason = None
        code_bucket["balance_sheet_status"] = balance_sheet_status
        if balance_sheet_errors:
            code_bucket["balance_sheet_error"] = "; ".join(balance_sheet_errors)
        if skip_reason is not None:
            record = {
                "municipality_code": code,
                "year": year,
                "stage": "actual",
                "check": "balance_sheet_assets_liabilities",
                "reason": skip_reason,
                "missing_operands": ["balance_sheet"],
            }
            for target in (audit_summary, code_bucket):
                target["skipped"] += 1
                target["skipped_reasons"][skip_reason] = (
                    target["skipped_reasons"].get(skip_reason, 0) + 1
                )
                target["skipped_checks"].append(record)
        else:
            assets, liabilities = (
                stocks[code].get(item) for item in ("AKTIVA", "PASIVA")
            )
            for target in (audit_summary, code_bucket):
                target["checked"] += 1
            if abs(assets - liabilities) <= PENNY:
                for target in (audit_summary, code_bucket):
                    target["passed"] += 1
            else:
                item = {
                    "municipality_code": code,
                    "year": year,
                    "stage": "actual",
                    "check": "balance_sheet_assets_liabilities",
                    "calculated": assets,
                    "published": liabilities,
                    "difference_czk": assets - liabilities,
                }
                classify_discrepancy(item, quantization_by_code.get(code), 2)
                audit.append(item)
                key = (
                    "possible_rounding"
                    if item["classification"] == "possible_rounding_not_proven"
                    else "failed"
                )
                for target in (audit_summary, code_bucket):
                    target[key] += 1
    audit_summary["observed_quantization_unit_czk"] = quantization_by_code
    return data, {
        "checks": audit_summary["checked"],
        "check_summary": audit_summary,
        "discrepancies": audit,
        "copied_rows": copied,
        "local_errors": {
            code: errors
            for code, errors in local_errors.items()
            if errors["financial"] or errors["balance_sheet"]
        },
    }

def fiscal_metrics(data, stage):
    summary = {key: data["recap"].get(item, {}).get(stage) for key, item in SUMMARY_LINES.items()}
    mapping = {key: data["detail"].get(f"{key}_{stage}") for key in DETAIL_FILTERS}
    summary.update({key: value for key, value in mapping.items() if key not in summary})
    capital_internal = summary.pop("capital_internal_warning")
    # Keep economic capital totals if internal statutory city/borough capital rows are absent.
    allow_split = capital_internal == 0
    summary["current_revenue"] = (
        subtract(summary["total_revenue"], summary["capital_revenue"], summary["capital_transfers"])
        if allow_split
        else None
    )
    summary["current_expenditure"] = (
        subtract(summary["total_expenditure"], summary["capital_expenditure"])
        if allow_split
        else None
    )
    summary["current_transfers_net_of_local_consolidation"] = subtract(
        summary["current_revenue"], summary["tax_revenue"], summary["non_tax_revenue"]
    )
    summary["operating_balance"] = subtract(
        summary["current_revenue"], summary["current_expenditure"]
    )
    finance = data["financing"]
    summary["principal_repayments"] = (
        subtract(ZERO, *(finance.get(line, {}).get(stage) for line in PRINCIPAL))
        if finance
        else None
    )
    summary["debt_service"] = add_if_known(summary["interest"], summary["principal_repayments"])
    summary["operating_balance_after_principal"] = subtract(
        summary["operating_balance"], summary["principal_repayments"]
    )
    tagged = data["events"] if stage == "actual" else {}
    summary["tagged_current_revenue"] = tagged.get("revenue")
    summary["tagged_current_expenditure"] = tagged.get("expenditure")
    summary["operating_balance_excluding_tagged_events"] = add_if_known(
        subtract(summary["operating_balance"], tagged.get("revenue")),
        tagged.get("expenditure"),
    )
    stock = data["stock"] if stage == "actual" else {}
    cash = [stock.get(account) for account in CASH_ACCOUNTS]
    bank = data["bank"] if stage == "actual" else {}
    summary["bank_reserves"] = bank.get("6030", {}).get("closing")
    if summary["bank_reserves"] is None:
        summary["bank_reserves"] = add_if_known(
            bank.get("6010", {}).get("closing"), bank.get("6020", {}).get("closing")
        )
    summary["bank_fund_balances"] = bank.get("6020", {}).get("closing")
    if stage != "actual":
        observed, missing, null_accounts = [], list(DEBT_ACCOUNTS), []
        partial = None
        summary["debt_balance"] = None
        summary["debt_balance_status"] = "not_applicable"
    elif not stock:
        observed, missing, null_accounts = [], list(DEBT_ACCOUNTS), []
        partial = None
        summary["debt_balance"] = None
        summary["debt_balance_status"] = Value.UNAVAILABLE
    else:
        observed = sorted(account for account in DEBT_ACCOUNTS if account in stock)
        missing = [account for account in DEBT_ACCOUNTS if account not in stock]
        null_accounts = [account for account in observed if stock[account] is None]
        known = [stock[account] for account in observed if stock[account] is not None]
        partial = sum(known) if known else None
        if not missing and not null_accounts:
            total = sum(stock[account] for account in DEBT_ACCOUNTS)
            summary["debt_balance"] = total
            summary["debt_balance_status"] = (
                "complete_zero_debt" if total == ZERO else Coverage.COMPLETE
            )
        else:
            summary["debt_balance"] = None
            summary["debt_balance_status"] = DEBT_INCOMPLETE
    summary["debt_selected_accounts_partial"] = partial
    summary["debt_accounts_observed"] = ";".join(observed) or None
    summary["debt_accounts_missing"] = ";".join(missing) or None
    summary["debt_accounts_null"] = ";".join(null_accounts) or None
    summary["cash_and_bank_deposits"] = add_if_known(*cash) if stock else None
    return summary


def annual_record(base, budget, stage, factor, base_year):
    if base_year is None:
        raise ValueError("base_year must be explicit")
    row = {**base, "budget_stage": stage}
    for name, value in budget.items():
        if name in NON_MONEY_BUDGET_FIELDS:
            row[name] = value
        else:
            row[name + "_czk_nominal"] = value
    for key in REAL_KEYS:
        value = budget[key]
        row[f"{key}_czk_{base_year}"] = real_value(value, factor)
    for key in PER_CAPITA_KEYS:
        row[f"{key}_per_capita_nominal"] = per(budget[key], row["population_exposure"])
        row[f"{key}_per_capita_{base_year}"] = per(
            row[f"{key}_czk_{base_year}"], row["population_exposure"]
        )
    row["received_transfers_pct_revenue"] = per(
        add_if_known(
            budget["current_transfers_net_of_local_consolidation"], budget["capital_transfers"]
        ),
        budget["total_revenue"],
        100,
    )
    row["capital_transfers_pct_capital_expenditure"] = per(
        budget["capital_transfers"], budget["capital_expenditure"], 100
    )
    for metric, numerator in (
        ("debt_pct_current_revenue", "debt_balance"),
        ("debt_service_pct_current_revenue", "debt_service"),
        ("operating_margin_pct", "operating_balance"),
    ):
        row[metric] = per(budget[numerator], budget["current_revenue"], 100)
    return row


def real_value(value, factor):
    return round(float(value) * factor, 2) if value is not None and factor is not None else None


def cpi_factors(annual, base_year=None):
    if not annual:
        raise ValueError("Invalid CPI coverage for finance years")
    for value in annual.values():
        if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
            raise ValueError("Invalid CPI coverage for finance years")
        try:
            numeric = float(value)
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError("Invalid CPI coverage for finance years") from error
        if not math.isfinite(numeric) or numeric <= -100:
            raise ValueError("Invalid CPI coverage for finance years")
    base_year = max(annual) if base_year is None else base_year
    expected = set(range(min(annual), base_year + 1))
    if base_year != max(annual) or set(annual) != expected:
        raise ValueError("Invalid CPI coverage for finance years")
    factors = {base_year: 1.0}
    for year in range(base_year - 1, min(annual) - 1, -1):
        factor = factors[year + 1] * (1 + float(annual[year + 1]) / 100)
        if not math.isfinite(factor) or factor <= 0:
            raise ValueError("Invalid CPI coverage for finance years")
        factors[year] = factor
    return factors


def add_five_year_indicators(rows, base_year):
    if base_year is None:
        raise ValueError("base_year must be explicit")
    actual = {
        (row["municipality_code"], row["year"]): row
        for row in rows
        if row["budget_stage"] == "actual"
    }
    for row in rows:
        history = (
            []
            if row["budget_stage"] != "actual"
            else [
                actual.get((row["municipality_code"], year), {})
                for year in range(row["year"] - 4, row["year"] + 1)
            ]
        )
        for key, target in (
            (
                f"operating_balance_after_principal_czk_{base_year}",
                f"five_year_operating_capacity_czk_{base_year}",
            ),
            (
                f"capital_expenditure_per_capita_{base_year}",
                "five_year_capex_volatility_cv_pct",
            ),
        ):
            values = [element.get(key) for element in history]
            margin = sum(values) if values and None not in values else None
            if target.endswith("pct"):
                margin = per(pstdev(values), mean(values), 100) if margin is not None else None
            row[target] = margin


def _functional_bucket_rows(db, mapped, profiles):
    db.execute("CREATE OR REPLACE TEMP TABLE finance_map (paragraph VARCHAR, category VARCHAR)")
    db.executemany("INSERT INTO finance_map VALUES (?,?)", sorted(mapped.items()))
    grouped = records(
        db.execute(
            """
            WITH classified AS (
                SELECT d.municipality_code,
                       CASE WHEN left(d.item,1)='5' THEN 'current' ELSE 'capital' END
                           AS spending,
                       CASE
                           WHEN starts_with(d.item, '534') OR starts_with(d.item, '636')
                               THEN 'excluded_534_636'
                           WHEN m.category IS NOT NULL THEN 'mapped'
                           ELSE 'unmapped'
                       END AS mapping_status,
                       m.category AS function,
                       d.paragraph, d.item, d.approved, d.amended, d.actual
                FROM FINM201 d
                LEFT JOIN finance_map m ON d.paragraph=m.paragraph
                WHERE d.part='000200'
                  AND d.municipality_code IN (SELECT unnest(?))
            )
            SELECT municipality_code, spending, mapping_status, function,
                   string_agg(DISTINCT paragraph, ';' ORDER BY paragraph) AS paragraphs,
                   string_agg(DISTINCT item, ';' ORDER BY item) AS items,
                   count(*) AS source_lines,
                   count(approved) AS approved_lines,
                   count(amended) AS amended_lines,
                   count(actual) AS actual_lines,
                   CASE WHEN count(*)=count(approved) THEN sum(approved) END AS approved,
                   CASE WHEN count(*)=count(amended) THEN sum(amended) END AS amended,
                   CASE WHEN count(*)=count(actual) THEN sum(actual) END AS actual
            FROM classified
            GROUP BY 1,2,3,4
            ORDER BY 1,2,3,4
            """,
            [list(profiles)],
        )
    )
    statement = {
        row["municipality_code"]: row
        for row in records(
            db.execute("""
                SELECT municipality_code, count(*) AS lines,
                       count(approved) AS approved_lines,
                       count(amended) AS amended_lines,
                       count(actual) AS actual_lines
                FROM FINM201 WHERE part='000200' GROUP BY municipality_code
            """)
        )
    }
    rows = []
    for group in grouped:
        code = group["municipality_code"]
        stated = statement.get(code)
        for stage in AMOUNTS:
            statement_complete = bool(
                stated
                and stated["lines"] > 0
                and stated["lines"] == stated[f"{stage}_lines"]
            )
            amount = group[stage] if statement_complete else None
            rows.append(
                {
                    "municipality_code": code,
                    "spending": group["spending"],
                    "mapping_status": group["mapping_status"],
                    "function": group["function"],
                    "paragraphs": group["paragraphs"],
                    "items": group["items"],
                    "source_lines": group["source_lines"],
                    "observed_lines": group[f"{stage}_lines"],
                    "budget_stage": stage,
                    "statement_complete": statement_complete,
                    "czk_nominal": amount,
                }
            )
    return rows, statement


def functional_expenditure(
    db, mapped, profiles, year, population, factor, base_year, classification_version
):
    if base_year is None:
        raise ValueError("base_year must be explicit")
    bucket_rows, statement = _functional_bucket_rows(db, mapped, profiles)
    grouped = {}
    for row in bucket_rows:
        if row["mapping_status"] != "mapped":
            continue
        key = (row["municipality_code"], row["function"], row["spending"])
        grouped.setdefault(key, {})[row["budget_stage"]] = row
    results = []
    for code in profiles:
        stated = statement.get(code)
        for category in sorted(set(mapped.values())):
            for spending in ("current", "capital"):
                group = grouped.get((code, category, spending), {})
                for stage in AMOUNTS:
                    statement_complete = bool(
                        stated
                        and stated["lines"] > 0
                        and stated["lines"] == stated[f"{stage}_lines"]
                    )
                    if group:
                        row = group[stage]
                        value = row["czk_nominal"]
                        recorded = row["source_lines"]
                    else:
                        value = ZERO if statement_complete else None
                        recorded = 0 if stated else None
                    real = real_value(value, factor)
                    results.append(
                        {
                            "municipality_code": code,
                            "year": year,
                            "function": category,
                            "expenditure_type": spending,
                            "budget_stage": stage,
                            "recorded_source_lines": recorded,
                            "czk_nominal": value,
                            f"czk_{base_year}": real,
                            f"czk_{base_year}_per_capita": per(real, population.get(code)),
                            "source_id": f"monitor_finm_{year}",
                            "classification_version": classification_version,
                        }
                    )
    return results


def _codes_for_stage(bucket_rows, status):
    paragraphs, items = set(), set()
    for row in bucket_rows:
        if row["mapping_status"] != status:
            continue
        paragraphs.update(filter(None, (row["paragraphs"] or "").split(";")))
        items.update(filter(None, (row["items"] or "").split(";")))
    return sorted(paragraphs), sorted(items)


def _combined_reconciliation_status(internal_status, published_status, child_statuses=()):
    statuses = [internal_status, published_status, *child_statuses]
    if Reconciliation.NOT_RECONCILED in statuses:
        return Reconciliation.NOT_RECONCILED
    if Reconciliation.INCOMPLETE in statuses:
        return Reconciliation.INCOMPLETE
    if Reconciliation.NOT_CHECKED in statuses:
        return Reconciliation.NOT_CHECKED
    return Reconciliation.RECONCILED


def functional_reconciliation(
    db, mapped, profiles, year, classification_version, published=None
):
    bucket_rows, statement = _functional_bucket_rows(db, mapped, profiles)
    rows = [
        {
            "municipality_code": code,
            "year": year,
            "budget_stage": stage,
            "expenditure_type": spending,
            "mapping_status": row["mapping_status"],
            "function": row["function"],
            "paragraphs": row["paragraphs"],
            "items": row["items"],
            "source_lines": row["source_lines"],
            "observed_lines": row["observed_lines"],
            "czk_nominal": row["czk_nominal"],
            "source_id": f"monitor_finm_{year}",
            "classification_version": classification_version,
        }
        for code in profiles
        for spending in ("current", "capital")
        for stage in AMOUNTS
        for row in bucket_rows
        if row["municipality_code"] == code
        and row["spending"] == spending
        and row["budget_stage"] == stage
    ]
    summaries = []
    for code in profiles:
        stated = statement.get(code)
        for stage in AMOUNTS:
            stage_rows = [
                row for row in bucket_rows if row["municipality_code"] == code
                and row["budget_stage"] == stage
            ]
            statement_complete = bool(
                stated
                and stated["lines"] > 0
                and stated["lines"] == stated[f"{stage}_lines"]
            )
            published_stage = (published or {}).get((code, stage), {})
            per_type_totals = {}
            for spending in ("current", "capital"):
                subset = [row for row in stage_rows if row["spending"] == spending]
                source_lines = sum(row["source_lines"] for row in subset)
                observed_lines = sum(row["observed_lines"] for row in subset)
                unmapped_source_lines = sum(
                    row["source_lines"]
                    for row in subset
                    if row["mapping_status"] == "unmapped"
                )
                amount = (
                    sum((row["czk_nominal"] for row in subset), ZERO)
                    if statement_complete
                    else None
                )
                mapped_amount = (
                    sum(
                        (
                            row["czk_nominal"]
                            for row in subset
                            if row["mapping_status"] == "mapped"
                        ),
                        ZERO,
                    )
                    if statement_complete
                    else None
                )
                excluded_amount = (
                    sum(
                        (
                            row["czk_nominal"]
                            for row in subset
                            if row["mapping_status"] == "excluded_534_636"
                        ),
                        ZERO,
                    )
                    if statement_complete
                    else None
                )
                unmapped_amount = (
                    sum(
                        (
                            row["czk_nominal"]
                            for row in subset
                            if row["mapping_status"] == "unmapped"
                        ),
                        ZERO,
                    )
                    if statement_complete
                    else None
                )
                reconstructed = (
                    mapped_amount + excluded_amount + unmapped_amount
                    if statement_complete
                    else None
                )
                difference = (
                    reconstructed - amount
                    if statement_complete and reconstructed is not None and amount is not None
                    else None
                )
                internal_status = (
                    Reconciliation.INCOMPLETE
                    if not statement_complete
                    else Reconciliation.RECONCILED
                    if difference == ZERO
                    else Reconciliation.NOT_RECONCILED
                )
                unmapped_paragraphs, unmapped_items = _codes_for_stage(subset, "unmapped")
                excluded_paragraphs, excluded_items = _codes_for_stage(
                    subset, "excluded_534_636"
                )
                gross_key = (
                    "current_expenditure_gross" if spending == "current" else "capital_expenditure"
                )
                published_gross = published_stage.get(gross_key)
                gross_difference = (
                    amount - published_gross
                    if amount is not None and published_gross is not None
                    else None
                )
                gross_reconciled = (
                    gross_difference == ZERO if gross_difference is not None else None
                )
                published_status = (
                    Reconciliation.INCOMPLETE
                    if not statement_complete
                    else Reconciliation.NOT_CHECKED
                    if published_gross is None
                    else Reconciliation.RECONCILED
                    if gross_difference == ZERO
                    else Reconciliation.NOT_RECONCILED
                )
                status = _combined_reconciliation_status(internal_status, published_status)
                summary = {
                    "municipality_code": code,
                    "year": year,
                    "budget_stage": stage,
                    "expenditure_type": spending,
                    "source_lines": source_lines,
                    "observed_lines": observed_lines,
                    "unmapped_source_lines": unmapped_source_lines,
                    "source_status": Coverage.COMPLETE if statement_complete else "incomplete",
                    "detailed_source_total_czk": amount,
                    "mapped_total_czk": mapped_amount,
                    "excluded_total_czk": excluded_amount,
                    "unmapped_total_czk": unmapped_amount,
                    "reconstructed_total_czk": reconstructed,
                    "reconciliation_difference_czk": difference,
                    "internal_reconstruction_status": internal_status,
                    "published_comparison_status": published_status,
                    "status": status,
                    "unmapped_paragraphs": unmapped_paragraphs,
                    "unmapped_items": unmapped_items,
                    "excluded_paragraphs": excluded_paragraphs,
                    "excluded_items": excluded_items,
                    "published_gross_field": gross_key,
                    "published_gross_expenditure_czk": published_gross,
                    "difference_vs_published_gross_czk": gross_difference,
                    "gross_reconciled": gross_reconciled,
                    "source_id": f"monitor_finm_{year}",
                    "classification_version": classification_version,
                }
                summaries.append(summary)
                per_type_totals[spending] = summary
            total_source = (
                per_type_totals["current"]["detailed_source_total_czk"]
                + per_type_totals["capital"]["detailed_source_total_czk"]
                if statement_complete
                else None
            )
            mapped_total = (
                per_type_totals["current"]["mapped_total_czk"]
                + per_type_totals["capital"]["mapped_total_czk"]
                if statement_complete
                else None
            )
            excluded_total = (
                per_type_totals["current"]["excluded_total_czk"]
                + per_type_totals["capital"]["excluded_total_czk"]
                if statement_complete
                else None
            )
            unmapped_total = (
                per_type_totals["current"]["unmapped_total_czk"]
                + per_type_totals["capital"]["unmapped_total_czk"]
                if statement_complete
                else None
            )
            reconstructed_total = (
                mapped_total + excluded_total + unmapped_total
                if statement_complete
                else None
            )
            reconstruction_difference = (
                reconstructed_total - total_source if statement_complete else None
            )
            internal_status = (
                Reconciliation.INCOMPLETE
                if not statement_complete
                else Reconciliation.RECONCILED
                if reconstruction_difference == ZERO
                else Reconciliation.NOT_RECONCILED
            )
            published_gross = published_stage.get("total_expenditure_gross")
            published_consolidation = published_stage.get("expenditure_consolidation")
            published_consolidated = published_stage.get("total_expenditure")
            gross_difference = (
                total_source - published_gross
                if total_source is not None and published_gross is not None
                else None
            )
            consolidation_difference = (
                total_source - published_consolidated
                if total_source is not None and published_consolidated is not None
                else None
            )
            gross_reconciled = (
                gross_difference == ZERO if gross_difference is not None else None
            )
            consolidation_explained = (
                consolidation_difference == published_consolidation
                if consolidation_difference is not None
                and published_consolidation is not None
                else None
            )
            published_status = (
                Reconciliation.INCOMPLETE
                if not statement_complete
                else Reconciliation.NOT_CHECKED
                if (
                    published_gross is None
                    or published_consolidation is None
                    or published_consolidated is None
                )
                else Reconciliation.RECONCILED
                if (
                    gross_difference == ZERO
                    and consolidation_difference == published_consolidation
                )
                else Reconciliation.NOT_RECONCILED
            )
            child_statuses = [
                per_type_totals["current"]["status"],
                per_type_totals["capital"]["status"],
            ]
            status = _combined_reconciliation_status(
                internal_status, published_status, child_statuses
            )
            total_summary = {
                "municipality_code": code,
                "year": year,
                "budget_stage": stage,
                "expenditure_type": "total",
                "source_lines": sum(row["source_lines"] for row in stage_rows),
                "observed_lines": sum(row["observed_lines"] for row in stage_rows),
                "unmapped_source_lines": sum(
                    per_type_totals[spending]["unmapped_source_lines"]
                    for spending in ("current", "capital")
                ),
                "source_status": Coverage.COMPLETE if statement_complete else "incomplete",
                "detailed_source_total_czk": total_source,
                "mapped_total_czk": mapped_total,
                "excluded_total_czk": excluded_total,
                "unmapped_total_czk": unmapped_total,
                "reconstructed_total_czk": reconstructed_total,
                "reconciliation_difference_czk": reconstruction_difference,
                "internal_reconstruction_status": internal_status,
                "published_comparison_status": published_status,
                "per_type_status": {
                    "current": per_type_totals["current"]["status"],
                    "capital": per_type_totals["capital"]["status"],
                },
                "status": status,
                "unmapped_paragraphs": sorted(
                    set(per_type_totals["current"]["unmapped_paragraphs"])
                    | set(per_type_totals["capital"]["unmapped_paragraphs"])
                ),
                "unmapped_items": sorted(
                    set(per_type_totals["current"]["unmapped_items"])
                    | set(per_type_totals["capital"]["unmapped_items"])
                ),
                "excluded_paragraphs": sorted(
                    set(per_type_totals["current"]["excluded_paragraphs"])
                    | set(per_type_totals["capital"]["excluded_paragraphs"])
                ),
                "excluded_items": sorted(
                    set(per_type_totals["current"]["excluded_items"])
                    | set(per_type_totals["capital"]["excluded_items"])
                ),
                "published_gross_expenditure_czk": published_gross,
                "difference_vs_published_gross_czk": gross_difference,
                "gross_reconciled": gross_reconciled,
                "published_consolidation_czk": published_consolidation,
                "published_consolidated_expenditure_czk": published_consolidated,
                "consolidation_difference_czk": consolidation_difference,
                "consolidation_explained": consolidation_explained,
                "source_id": f"monitor_finm_{year}",
                "classification_version": classification_version,
            }
            summaries.append(total_summary)
    return rows, summaries
