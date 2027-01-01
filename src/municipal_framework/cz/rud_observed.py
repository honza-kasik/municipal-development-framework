"""Validated observed MONITOR tax receipts for RUD using shared finance ingestion."""

import csv
import zipfile
from io import TextIOWrapper

import duckdb

from municipal_framework import finance_metrics
from municipal_framework.cz import finance_ingest
from municipal_framework.status_rules import Value

SHARED_ITEMS = ("1111", "1112", "1113", "1121", "1211")


def empty_observed(status=Value.UNAVAILABLE, reason=None):
    return {
        "shared_items_czk": {item: None for item in SHARED_ITEMS},
        "item_statuses": {item: "missing_row" for item in SHARED_ITEMS},
        "item_details": {
            item: {
                "status": "missing_row",
                "amount_czk": None,
                "row_count": 0,
                "observed_row_count": 0,
                "null_row_count": 0,
            }
            for item in SHARED_ITEMS
        },
        "missing_shared_items": list(SHARED_ITEMS),
        "null_shared_items": [],
        "partial_shared_receipts_czk": None,
        "shared_receipts_czk": None,
        "shared_status": status,
        "tax_revenue_item": "4010",
        "tax_revenue_czk": None,
        "tax_revenue_status": status,
        "tax_revenue_detail": {
            "status": status,
            "amount_czk": None,
            "row_count": 0,
            "observed_row_count": 0,
            "null_row_count": 0,
        },
        "source_ids": [],
        "reason": reason,
        "shared_reason": reason,
        "tax_revenue_reason": reason,
        "errors": [],
        "validation_status": status,
    }


def diagnose_finm_archive(path, year, entity_id, ico):
    """Inspect raw rows only when the validated entity join returned no usable rows."""
    expected_period = f"{year}012"
    reasons = set()
    found_any = False
    found_target_ico = False
    found_target_entity = False
    with zipfile.ZipFile(path) as archive:
        for member in archive.namelist():
            if not member.upper().endswith(".CSV"):
                continue
            if not any(token in member.upper() for token in ("FINM201", "FINM203")):
                continue
            with archive.open(member) as binary, TextIOWrapper(
                binary, encoding="utf-8-sig"
            ) as stream:
                reader = csv.reader(stream, delimiter=";")
                header = next(reader, None)
                if not header:
                    continue
                fields = {name.rsplit(":", 1)[-1]: i for i, name in enumerate(header)}
                for row in reader:
                    if not row:
                        continue
                    found_any = True
                    period = row[fields["0FISCPER"]] if "0FISCPER" in fields else None
                    report = row[fields["ZC_VYKAZ"]] if "ZC_VYKAZ" in fields else None
                    row_entity = row[fields["ZC_UCJED"]] if "ZC_UCJED" in fields else None
                    row_ico = row[fields["ZC_ICO"]] if "ZC_ICO" in fields else None
                    if period != expected_period or report != "051":
                        reasons.add(
                            f"unexpected_reporting_period_or_type in {member}: "
                            f"period={period!r}, report={report!r}"
                        )
                    ico_match = bool(row_ico and row_ico[-8:] == ico and len(row_ico) in (8, 10))
                    entity_match = row_entity == entity_id
                    if ico_match:
                        found_target_ico = True
                    if entity_match:
                        found_target_entity = True
                    if ico_match != entity_match:
                        reasons.add(
                            "entity_identity_mismatch: matching ICO requires matching "
                            f"UCJED id ({row_entity!r} vs {entity_id!r}, {row_ico!r} vs {ico!r})"
                        )
    if not found_any:
        reasons.add("empty_finm_archive")
    elif not found_target_ico and not found_target_entity:
        reasons.add("no_rows_for_validated_municipality_entity_or_ico")
    return sorted(reasons)


def _empty_reason(status, reason, result):
    result["shared_status"] = status
    result["tax_revenue_status"] = status
    result["reason"] = reason
    result["shared_reason"] = reason
    result["tax_revenue_reason"] = reason
    result["validation_status"] = status
    return result


def observed_tax_revenue(path, year, municipality_code, entity_id, ico):
    """Extract shared items and total tax via validated finance ingestion rules."""
    result = empty_observed()
    result["missing_shared_items"] = []
    result["null_shared_items"] = []
    result["source_ids"] = [f"monitor_finm_{year}"]
    db = None
    try:
        db = duckdb.connect()
        finance_ingest.prepare_connection(db)
        db.execute(
            "INSERT INTO entity VALUES (?, ?, ?)",
            [municipality_code, entity_id, ico],
        )
        counts, _loaded = finance_ingest.load_archive(db, str(path), "FINM", year)
        if sum(counts.values()) == 0:
            reasons = diagnose_finm_archive(path, year, entity_id, ico)
            reason_text = "; ".join(reasons)
            status = (
                Value.REJECTED
                if any(
                    key in reason_text
                    for key in (
                        "unexpected_reporting_period_or_type",
                        "entity_identity_mismatch",
                    )
                )
                else Value.UNAVAILABLE
            )
            result["errors"] = reasons
            result["validation_status"] = status
            return _empty_reason(status, reason_text or "no_validated_finm_rows", result)
        local_errors = finance_metrics.financial_local_errors(
            db, year, [municipality_code]
        )[municipality_code]["financial"]
        result["errors"] = local_errors
        errors_201 = [
            error
            for error in local_errors
            if "FINM201" in error or "Unexpected flow codes" in error
        ]
        errors_203 = [error for error in local_errors if "FINM203" in error]
        other_errors = [
            error
            for error in local_errors
            if error not in errors_201 and error not in errors_203
        ]
        if other_errors:
            result["other_table_errors"] = other_errors

        if errors_201:
            result["shared_status"] = Value.REJECTED
            result["shared_reason"] = "; ".join(errors_201)
        else:
            rows = db.execute(
                """
                SELECT item, count(*) AS row_count, count(actual) AS observed_count,
                       sum(actual) AS total_actual
                FROM FINM201
                WHERE municipality_code = ? AND item IN (SELECT unnest(?))
                GROUP BY item ORDER BY item
                """,
                [municipality_code, list(SHARED_ITEMS)],
            ).fetchall()
            by_item = {row[0]: row[1:] for row in rows}
            partial_values = []
            observed_items = []
            any_usable = False
            for item in SHARED_ITEMS:
                data = by_item.get(item)
                if data is None:
                    result["item_statuses"][item] = "missing_row"
                    result["missing_shared_items"].append(item)
                    continue
                row_count, observed_count, total_actual = data
                row_count, observed_count = int(row_count), int(observed_count)
                null_count = row_count - observed_count
                detail = {
                    "amount_czk": total_actual if null_count == 0 else None,
                    "row_count": row_count,
                    "observed_row_count": observed_count,
                    "null_row_count": null_count,
                }
                if null_count:
                    detail["status"] = "incomplete_null_contributing_lines"
                    result["item_statuses"][item] = "incomplete_null_contributing_lines"
                    result["null_shared_items"].append(item)
                    if observed_count:
                        any_usable = True
                        partial_values.append(total_actual)
                else:
                    detail["status"] = Value.OBSERVED
                    result["item_statuses"][item] = Value.OBSERVED
                    result["shared_items_czk"][item] = total_actual
                    partial_values.append(total_actual)
                    observed_items.append(item)
                    any_usable = True
                result["item_details"][item] = detail
            result["missing_shared_items"] = sorted(result["missing_shared_items"])
            result["null_shared_items"] = sorted(result["null_shared_items"])
            if len(observed_items) == len(SHARED_ITEMS):
                result["shared_receipts_czk"] = sum(
                    result["shared_items_czk"][item] for item in SHARED_ITEMS
                )
                result["partial_shared_receipts_czk"] = result["shared_receipts_czk"]
                result["shared_status"] = Value.OBSERVED
            elif any_usable:
                result["partial_shared_receipts_czk"] = sum(partial_values)
                result["shared_status"] = Value.PARTIAL
                result["shared_reason"] = (
                    "missing_or_null_shared_items:"
                    + ",".join(
                        sorted(
                            set(result["missing_shared_items"])
                            | set(result["null_shared_items"])
                        )
                    )
                )
            else:
                result["shared_status"] = Value.UNAVAILABLE
                if result["null_shared_items"]:
                    result["shared_reason"] = "null_contributing_lines"
                elif result["missing_shared_items"]:
                    result["shared_reason"] = "missing_shared_tax_items"
                else:
                    result["shared_reason"] = "no_shared_tax_rows_for_entity"

        if errors_203:
            result["tax_revenue_status"] = Value.REJECTED
            result["tax_revenue_reason"] = "; ".join(errors_203)
        else:
            rows = db.execute(
                """
                SELECT count(*) AS row_count, count(actual) AS observed_count,
                       sum(actual) AS total_actual
                FROM FINM203
                WHERE municipality_code = ? AND item = '4010'
                """,
                [municipality_code],
            ).fetchone()
            row_count, observed_count, total_actual = rows
            row_count, observed_count = int(row_count), int(observed_count)
            null_count = row_count - observed_count
            result["tax_revenue_detail"] = {
                "amount_czk": total_actual if null_count == 0 and row_count else None,
                "row_count": row_count,
                "observed_row_count": observed_count,
                "null_row_count": null_count,
            }
            if row_count == 0:
                result["tax_revenue_status"] = Value.UNAVAILABLE
                result["tax_revenue_reason"] = "missing_4010"
                result["tax_revenue_detail"]["status"] = Value.UNAVAILABLE
            elif null_count:
                result["tax_revenue_status"] = "incomplete_null_contributing_lines"
                result["tax_revenue_reason"] = "null_contributing_lines"
                result["tax_revenue_detail"]["status"] = (
                    "incomplete_null_contributing_lines"
                )
            else:
                result["tax_revenue_czk"] = total_actual
                result["tax_revenue_status"] = Value.OBSERVED
                result["tax_revenue_detail"]["status"] = Value.OBSERVED
        statuses = {result["shared_status"], result["tax_revenue_status"]}
        if Value.REJECTED in statuses:
            result["validation_status"] = Value.REJECTED
        elif statuses == {Value.OBSERVED}:
            result["validation_status"] = Value.VALIDATED
        else:
            result["validation_status"] = Value.VALIDATED_WITH_LIMITATIONS
        result["reason"] = result.get("shared_reason") or result.get("tax_revenue_reason")
        return result
    except (ValueError, OSError, zipfile.BadZipFile, duckdb.Error) as error:
        result["errors"] = [str(error)]
        result["validation_status"] = Value.REJECTED
        return _empty_reason(Value.REJECTED, str(error), result)
    finally:
        if db is not None:
            db.close()
