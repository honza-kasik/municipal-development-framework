"""Building blocks for displayed values: read a gated value, add up, register and export it.

A *cell* is ``{"value", "ids", "status"}``: a number with the findings behind it. A value that
is unusable or has no finding is ``None``, never zero.
"""

from __future__ import annotations

import math

from municipal_framework.status_rules import Coverage, Value


def number(value, *, decimal_comma=False):
    """Finite number, or ``None``. A decimal comma is read only where the source writes it."""
    if isinstance(value, bool):
        return None
    if decimal_comma:
        value = str(value).replace(",", ".")
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def whole_number(value):
    result = number(value)
    return None if result is None else int(result)


def usable_rows(rows):
    """Rows of a highlight that the composition lets the website use."""
    return [
        row for row in rows or [] if isinstance(row, dict) and row.get("usable") is not False
    ]


def usable_number(values, statuses, field):
    """The number of ``field``, or ``None`` when it is missing or its status forbids it."""
    if ((statuses or {}).get(field) or {}).get("usable") is False:
        return None
    return number((values or {}).get(field), decimal_comma=True)


def band_limits(selection, key="population_band"):
    """Recorded lower and upper limit of a peer selection, or ``None`` when one is unknown."""
    limits = [number(limit) for limit in selection.get(key) or []]
    return tuple(limits) if len(limits) == 2 and None not in limits else None


def empty_cell(status=None):
    return {"value": None, "ids": [], "status": status}


def gated_cell(row, field):
    """The value of a composition row that its ``metric_status`` lets the website use."""
    entry = ((row or {}).get("metric_status") or {}).get(field) or {}
    value, evidence_id = number((row or {}).get(field)), entry.get("evidence_id")
    if value is None or entry.get("usable") is False or not evidence_id:
        return empty_cell(entry.get("consumption_status"))
    return {
        "value": value,
        "ids": [evidence_id],
        "status": entry.get("consumption_status") or entry.get("status"),
    }


def sum_cells(cells):
    """Sum of cells, only when every one is available (never a partial total)."""
    if not cells or any(cell["value"] is None for cell in cells):
        return empty_cell()
    statuses = {cell["status"] for cell in cells}
    return {
        "value": sum(cell["value"] for cell in cells),
        "ids": [evidence_id for cell in cells for evidence_id in cell["ids"]],
        "status": statuses.pop() if len(statuses) == 1 else Value.LIMITED,
    }


def claim_cell(context, page, section, label, cell, unit, *, aggregate_kind=None):
    """Register a displayed cell as a claim of the page and return its value.

    ``aggregate_kind`` names a value added up from several findings. Such a value equals none
    of them, so it is not compared with each one.
    """
    if cell["value"] is not None and cell["ids"]:
        aggregate = aggregate_kind is not None and len(cell["ids"]) > 1
        context.add_claim(
            page, section, label, evidence_ids=cell["ids"], value=cell["value"], unit=unit,
            status=cell["status"], kind=aggregate_kind if aggregate else "finding_value",
            numeric_check=not aggregate,
        )
    return cell["value"]


def matches_findings(context, evidence_ids, value) -> bool:
    """Whether no numeric finding among the evidence states a different value."""
    known = [(context.all_findings.get(item) or {}).get("value") for item in evidence_ids]
    return not isinstance(value, (int, float)) or all(
        math.isclose(float(value), float(other), rel_tol=1e-9, abs_tol=1e-6)
        for other in known
        if isinstance(other, (int, float))
    )


def finding_or_reference(
    context, evidence_ids, value, reference, *, kind="derived_scenario_linkage"
) -> dict:
    """Arguments of a claim that say where its value comes from.

    The value belongs to its findings when they state it. Otherwise ``reference`` names the
    file and the place in it, and ``kind`` the kind of the claim.
    """
    found = bool(evidence_ids) and matches_findings(context, evidence_ids, value)
    return {
        "evidence_ids": evidence_ids,
        "kind": "finding_value" if found else kind,
        "source_reference": "" if found else reference,
        "numeric_check": found,
    }


def defer_derived(
    context, page, section, label, value, unit, reference, *, status, evidence_ids=()
):
    """Register a displayed number that comes from a result file rather than from a finding.

    ``reference`` names the file and the place in it. A missing number is not registered.
    """
    if value is None:
        return
    context.defer_claim(
        page, section, label, evidence_ids=evidence_ids, value=value, unit=unit, status=status,
        kind="derived_scenario_linkage", source_reference=reference, numeric_check=False,
    )


def csv_export(data, fields, rows):
    """Columns and rows of a public CSV file, or ``None`` when there is nothing to export.

    ``rows`` arranges the rows from ``data``.
    """
    exported = rows(data) if data.get("status") == Coverage.AVAILABLE else None
    return (list(fields), exported) if exported else None
