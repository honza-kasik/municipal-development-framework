"""Comparison of the budget with other municipalities: what was asked for and what a run has."""

import re

from municipal_framework.domain_statuses import PeerSelection
from municipal_framework.domains.base import calculation
from municipal_framework.evidence_policy import gate_value
from municipal_framework.run_candidates import read_csv_optional
from municipal_framework.run_values import as_float, as_int
from municipal_framework.status_rules import Check

UNUSABLE_SELECTIONS = {PeerSelection.DISABLED, PeerSelection.FAILED}
OMITTED = "omitted_requested_peer_coverage"
NOT_REQUIRED = "not_required_for_dependency_role"
DISABLED = "satisfied_disabled_by_requested_scope"
BENCHMARK_METRICS = {
    "total_revenue_per_capita_real",
    "operating_balance_per_capita_real",
    "debt_pct_current_revenue",
    "capital_expenditure_per_capita_real",
}


def requested_peers(options):
    """The request for a comparison in its normal form."""
    normalized = calculation("finance").normalize_peer_request(
        options.get("peers", "auto"), options.get("peer_min"), options.get("peer_max")
    )
    if normalized.get("mode") == "explicit":
        tokens = sorted(normalized.get("tokens", []), key=str.casefold)
        normalized = {**normalized, "tokens": tokens}
    return normalized


def _recorded_request(candidate, parameters):
    request = parameters.get("request")
    if isinstance(request, dict) and request.get("peers") is not None:
        try:
            return requested_peers(request)
        except ValueError:
            pass
    identity = ((candidate.get("identity") or {}).get("request") or {}).get("peer_comparison")
    if isinstance(identity, dict) and identity.get("mode"):
        return {"mode": identity.get("mode")}
    return None


def _first_dict(*values):
    return next((value for value in values if isinstance(value, dict)), {})


def actual_peers(candidate):
    """The comparison that the run contains."""
    parameters = candidate.get("parameters") or {}
    meta = _first_dict(
        parameters.get("peer_comparison"),
        (candidate.get("validation") or {}).get("peer_comparison"),
        (candidate.get("evidence") or {}).get("peer_comparison"),
    )
    request = _recorded_request(candidate, parameters)
    recorded_mode = (request or {}).get("mode")
    selection = _first_dict(parameters.get("peer_selection"))
    code_lists = (meta.get("selected_peer_codes"), selection.get("selected_peer_codes"))
    codes = next((codes for codes in code_lists if isinstance(codes, list) and codes), [])
    peer_files = sorted(
        name
        for name in candidate.get("files", {})
        if name.startswith("peer_") and name.endswith(".csv")
    )
    status = (
        meta.get("selection_status")
        or selection.get("selection_status")
        or (PeerSelection.DISABLED if recorded_mode == "none" else None)
    )
    mode = recorded_mode or ("unknown" if peer_files else "none")
    return {
        "mode": mode,
        "request": request,
        "selection_status": status,
        "selected_peer_codes": sorted(str(code) for code in codes),
        "peer_files": peer_files,
        "peer_outputs_available": bool(peer_files)
        and mode != "none"
        and status not in UNUSABLE_SELECTIONS,
        "metadata_available": bool(meta) or request is not None,
    }


def _automatic_reason(requested, actual):
    """Why the run lacks the requested automatic comparison, or None when it has it."""
    if actual["mode"] != "auto" or not actual["peer_outputs_available"]:
        return "requested_automatic_peer_comparison_unavailable_in_selected_run"
    recorded = actual["request"] or {}
    if any(requested.get(key) != recorded.get(key) for key in ("peer_min", "peer_max")):
        return "requested_peer_band_differs_from_actual_run"
    return None


def _tokens(request):
    stripped = (str(token).strip() for token in request.get("tokens", []))
    return sorted((token for token in stripped if token), key=str.casefold)


def _explicit_reason(requested, actual):
    """Why the run lacks the listed municipalities, or None when it has them."""
    wanted, recorded = _tokens(requested), _tokens(actual["request"] or {})
    same = False
    if actual["mode"] == "explicit" and actual["peer_outputs_available"]:
        if recorded:
            same = [item.casefold() for item in recorded] == [item.casefold() for item in wanted]
        elif wanted and all(re.fullmatch(r"[0-9]{6}", item) for item in wanted):
            same = sorted(wanted) == actual["selected_peer_codes"]
    return None if same else "requested_explicit_peers_unavailable_or_different_in_selected_run"


def peer_coverage(requested, actual, is_requested):
    """Whether the run has the requested comparison and whether the composition may show it."""
    detail = {
        "requested": requested,
        "actual_mode": actual["mode"],
        "actual_request": actual["request"],
        "actual_selection_status": actual["selection_status"],
        "actual_selected_peer_codes": actual["selected_peer_codes"],
        "actual_peer_outputs_available": actual["peer_outputs_available"],
    }
    mode = requested.get("mode", "auto")
    if not is_requested or mode == "none":
        status = DISABLED if is_requested else NOT_REQUIRED
        return {
            **detail,
            "status": status,
            "satisfied": True,
            "peer_outputs_in_composition_scope": False,
        }
    find_reason = _automatic_reason if mode == "auto" else _explicit_reason
    reason = find_reason(requested, actual)
    return {
        **detail,
        **({"reason": reason} if reason else {}),
        "status": OMITTED if reason else Check.SATISFIED,
        "satisfied": reason is None,
        "peer_outputs_in_composition_scope": reason is None,
    }


def _benchmark(policy, row, cohort):
    metric, year = row.get("metric") or "", as_int(row.get("year"))
    finding = f"FIN-PEER-MEDIAN-{cohort.upper()}-{metric.upper().replace('_', '-')}-{year}"
    median, focus = (
        gate_value(policy, "finance", as_float(row.get(column)), original_id=finding)
        for column in ("peer_median", "focus_value")
    )
    return {
        "year": year,
        "cohort": cohort,
        "metric": metric,
        "label_cs": row.get("label_cs"),
        "unit": row.get("unit"),
        "focus_value": focus["value"],
        "focus_status": focus["status"],
        "peer_median": median["value"],
        "peer_median_status": median["status"],
        "usable": bool(focus["usable"] and median["usable"]),
        "evidence_id": median["evidence_id"],
        "peer_count_observed": as_int(row.get("peer_count_observed")),
        "peer_count_eligible": as_int(row.get("peer_count_eligible")),
    }


def _benchmarks(policy, rows, primary_cohort):
    """The latest compared year and its main metrics in the primary group."""
    years = [year for row in rows if (year := as_int(row.get("year"))) is not None]
    if not years:
        return {"benchmarks": []}
    primary = primary_cohort or "fixed"
    chosen = [
        row
        for row in rows
        if as_int(row.get("year")) == max(years)
        and (row.get("cohort") or primary) == primary
        and row.get("metric") in BENCHMARK_METRICS
    ]
    return {
        "latest_year": max(years),
        "benchmarks": [_benchmark(policy, row, primary) for row in chosen],
    }


def peer_summary(policy, candidate, scope):
    """The comparison that the composition shows, or why it does not show any."""
    coverage = (scope.get("coverage") or {}).get("peers") or {}
    meta = (
        (candidate.get("evidence") or {}).get("peer_comparison")
        or (candidate.get("validation") or {}).get("peer_comparison")
        or {}
    )
    requested = (scope.get("requested_scope") or {}).get("peers") or {}
    summary = {
        "available": False,
        "requested_mode": requested.get("mode"),
        "actual_mode": coverage.get("actual_mode"),
        "scope_status": coverage.get("status"),
        "selection_status": meta.get("selection_status"),
        "method": meta.get("method"),
        "primary_cohort": meta.get("primary_cohort"),
        "focus_population": meta.get("focus_population"),
        "band_source": meta.get("band_source"),
        "interpretation": "descriptive_peer_context_not_causal_controls",
        "benchmarks": [],
    }
    table = candidate["result_dir"] / "peer_comparison.csv"
    if coverage.get("peer_outputs_in_composition_scope") and table.is_file():
        rows = read_csv_optional(table)
        summary.update(available=True, rows=len(rows))
        summary.update(_benchmarks(policy, rows, meta.get("primary_cohort")))
    elif coverage.get("status") not in {NOT_REQUIRED, DISABLED}:
        summary.update(status=OMITTED, reason=coverage.get("reason"))
    return summary
