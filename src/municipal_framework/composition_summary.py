"""What the composition states about its domains together: indicators, limits and gaps."""

import json
from collections import Counter

from municipal_framework import dependencies, run_store, status_rules
from municipal_framework.composition_contract import DEFAULT_LIMITATIONS
from municipal_framework.composition_sources import in_order
from municipal_framework.domains import DOMAINS
from municipal_framework.domains.spatial_runs import map_outputs
from municipal_framework.status_rules import Consumption, RunState, Value

# Where a run states its limitations.
LIMITATIONS = (
    ("validation", ("limitations", "projection_limitations")),
    ("parameters", ("limitations", "declared_limitations")),
    ("evidence", ("limitations",)),
)
DIFFERENT_DATES = "census_march_and_annual_december_reference_dates_not_equated"
PARTIAL_FINANCE = frozenset(
    {
        "limited_historical_finance_fallback",
        "limited_financial_baseline_for_fiscal_dependency",
    }
)
OBSERVED = frozenset({Value.VALIDATED, Value.OBSERVED})
INDICATOR = (
    "metric",
    "value",
    "unit",
    "year",
    "scenario",
    "reference_file",
    "original_id",
    "status",
    "consumption_status",
    "usable",
    "metric_status_key",
    "evidence_id",
)


# Indicators


def _follow_finding(row, finding):
    """The finding decides, unless the domain already did."""
    if row["usable"] is None:
        row["usable"] = finding.get("usable")
    if row["consumption_status"] is None:
        row["consumption_status"] = finding.get("consumption_status")
    if not finding.get("usable"):
        row["value"] = None
        row["status"] = finding.get("consumption_status") or Consumption.UNAVAILABLE


def _follow_status(row, entry):
    """The status of the main value that the indicator repeats."""
    if entry.get("usable") is False:
        status = entry.get("status") or row["status"] or Value.UNAVAILABLE
        consumption = entry.get("consumption_status") or row["consumption_status"] or status
        row.update(value=None, usable=False, status=status, consumption_status=consumption)
        return
    if row["usable"] is None:
        row["usable"] = True
    if row["status"] is None or row["status"] in OBSERVED:
        row["status"] = entry.get("status") or row["status"]
    if row["consumption_status"] is None:
        row["consumption_status"] = entry.get("consumption_status")


def _indicator(kind, indicator, highlight, by_original, fingerprint):
    """One row of the table; None when the run has neither the value nor a reason."""
    row = {**dict.fromkeys(INDICATOR), **indicator}
    entry = (highlight.get("metric_status") or {}).get(row["metric_status_key"] or row["metric"])
    finding = by_original.get((kind, row["original_id"])) if row["original_id"] else None
    evidence_id = (entry or {}).get("evidence_id") or row["evidence_id"]
    if finding is not None:
        _follow_finding(row, finding)
        evidence_id = finding.get("id")
    if entry:
        _follow_status(row, entry)
    unexplained = row["status"] is None or (
        row["status"] in OBSERVED and row["usable"] is not False
    )
    if row["value"] is None and unexplained:
        return None
    consumption, usable = status_rules.settle(
        row["status"], row["consumption_status"], row["usable"]
    )
    name = f"{kind}:{row['metric']}:{row['year'] or ''}:{row['scenario'] or ''}"
    return {
        **row,
        "indicator_id": name.strip(":"),
        "domain": kind,
        "value": row["value"] if usable else None,
        "status": row["status"] or consumption,
        "consumption_status": consumption,
        "usable": usable,
        "evidence_id": evidence_id,
        "reference_run_fingerprint": fingerprint,
    }


def integrated_indicators(selected, highlights, findings):
    """The main values of all domains in one table."""
    by_original = {(finding["domain"], finding.get("original_id")): finding for finding in findings}
    rows = [
        _indicator(kind, item, highlights[kind], by_original, selected[kind].get("fingerprint"))
        for kind, domain in DOMAINS.items()
        if kind in highlights
        for item in domain.indicators(highlights[kind])
    ]
    return [row for row in rows if row is not None]


# Limitations


def _stated(value):
    items = [value] if isinstance(value, str) else value if isinstance(value, list) else []
    for item in items:
        if isinstance(item, dict):
            yield json.dumps(item, ensure_ascii=False, sort_keys=True)
        elif isinstance(item, str) and item:
            yield item


def limitations_of(candidate):
    """What the run says that it does not cover."""
    stated = {
        item
        for record, names in LIMITATIONS
        for name in names
        for item in _stated((candidate.get(record) or {}).get(name))
    }
    if candidate.get("state") not in (None, RunState.COMPLETE):
        stated.add(str(candidate["state"]))
    return sorted(stated)


def all_limitations(selection, plans, by_domain):
    selected = selection.selected
    limits = {*DEFAULT_LIMITATIONS}
    limits.update(f"{kind}:{item}" for kind, items in by_domain.items() for item in items)
    limits.update(item for kind in selected for item in DOMAINS[kind].result_limitations)
    if {"housing-demand", "demography"} <= selected.keys():
        limits.add(DIFFERENT_DATES)
    for kind, failure in selection.failures.items():
        limits.add(f"unavailable_domain:{kind}:{failure['code']}")
    for kind, plan in plans.items():
        limits.update(f"scope:{kind}:{issue}" for issue in plan["coverage"].get("issues") or [])
        if plan.get("financial_scope_kind") in PARTIAL_FINANCE:
            limits.add(f"finance:{plan['financial_scope_kind']}")
    return sorted(limits)


# What is not available


def _named(value):
    return list(value) if isinstance(value, (dict, list)) else []


def _is_gap(issue):
    status = str(issue.get("status") or issue.get("check") or "")
    is_refused = Value.REJECTED in status or Value.UNAVAILABLE in status
    return is_refused or issue.get("check") == "observed_series_missing"


def unavailable_in(kind, candidate):
    """Sources that the run lacks and checks in which it found no usable value."""
    validation, sources = candidate.get("validation") or {}, candidate.get("sources") or {}
    names = [*_named(validation.get("unavailable_sources")), *_named(sources.get("unavailable"))]
    names += _named(validation.get("missing_sources"))
    refused = sources.get("rejected_or_unavailable")
    if DOMAINS[kind].lists_refused_sources and isinstance(refused, dict):
        names += refused
    issues = [item for item in validation.get("issues") or [] if isinstance(item, dict)]
    gaps = {
        str(issue.get("check") or issue.get("reason") or "validation_issue")
        for issue in issues
        if _is_gap(issue)
    }
    return sorted(gaps | {f"source:{name}" for name in names})


def _gaps_in_scope(plan):
    coverage, actual = plan["coverage"], plan.get("actual_scope") or {}
    years = {
        "omitted_requested_years": "requested_observation_years",
        "unsupported_requested_years": "requested_observation_years_before_domain_support",
    }
    for name, area in years.items():
        if coverage.get(name):
            yield area, f"{name}:{','.join(map(str, coverage[name]))}"
    peers = coverage.get("peers") or {}
    if not peers.get("satisfied", True):
        yield "peer_comparison", peers.get("status") or "omitted_requested_peer_coverage"
    endpoints = actual.get("projection_endpoint_coverage") or {}
    if missing := endpoints.get("missing_scenarios"):
        reason = f"missing_requested_scenarios:{','.join(missing)}"
        yield "projection_scenario_endpoints", reason


def unavailable_areas(selection, plans, data, by_domain):
    """Everything that is missing, from the domains, the failed runs and the scope."""

    def entry(kind, area, reason, **facts):
        return {"domain": kind, "area": area, "reason": reason, **facts}

    reported = "reported_by_domain_validation"
    areas = [entry(kind, item, reported) for kind, items in by_domain.items() for item in items]
    areas += [
        entry(kind, "domain_run", failure["reason"], code=failure["code"])
        for kind, failure in sorted(selection.failures.items())
    ]
    areas += [
        entry(kind, *gap) for kind, plan in sorted(plans.items()) for gap in _gaps_in_scope(plan)
    ]
    areas += [
        entry(kind, *gap)
        for kind in in_order(selection.selected)
        for gap in DOMAINS[kind].unavailable_areas(data[kind], plans[kind])
    ]
    return areas


# The table of domains


def domain_row(kind, role, candidate, plan, highlight, findings, limits, unavailable):
    """One row of the summary table."""
    own = [finding for finding in findings if finding.get("domain") == kind]
    consumption = Counter(finding.get("consumption_status") for finding in own)
    start, end = DOMAINS[kind].period(candidate.get("domain_scope") or {})
    coverage, maps = plan["coverage"], map_outputs(candidate) or {}
    window = (plan.get("requested_scope") or {}).get("observation_window") or {}
    return {
        "domain": kind,
        "role": role,
        "selection": "selected",
        "status": candidate.get("state"),
        "contract_version": dependencies.contract_version(candidate),
        "analytical_fingerprint": candidate["fingerprint"],
        "analytical_inventory_sha256": run_store.artifact_fingerprint(
            candidate["analytical_files"]
        ),
        "horizon_start": start,
        "horizon_end": end,
        "scope_coverage_status": coverage.get("status"),
        "financial_scope_kind": plan.get("financial_scope_kind"),
        "requested_first": window.get("first"),
        "requested_through": window.get("through"),
        "actual_years": plan.get("actual_years"),
        "omitted_requested_years": coverage.get("omitted_requested_years"),
        "unsupported_requested_years": coverage.get("unsupported_requested_years"),
        "peer_scope_status": (coverage.get("peers") or {}).get("status"),
        "dependency_fingerprints": dependencies.recorded_runs(candidate),
        "findings_count": len(own),
        "usable_findings_count": sum(bool(finding.get("usable")) for finding in own),
        "rejected_findings_count": consumption[Consumption.REJECTED],
        "unavailable_findings_count": consumption[Consumption.UNAVAILABLE],
        "issues_count": len((candidate.get("validation") or {}).get("issues") or []),
        "limitations_count": len(limits),
        "unavailable_areas": unavailable,
        "geospatial_contract_version": maps.get("contract_version"),
        "geospatial_analytical_contract_version": maps.get("analytical_contract_version"),
        "geospatial_crs": (maps.get("crs") or {}).get("analysis"),
        "source_snapshot_or_as_of": maps.get("snapshot_or_as_of"),
        **DOMAINS[kind].summary_columns(candidate, highlight),
    }
