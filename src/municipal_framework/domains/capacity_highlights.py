"""The main values of residential capacity by scenario and the comparison with demand."""

from collections import Counter

from municipal_framework.domains import capacity_comparison, spatial_runs
from municipal_framework.domains.base import indicator_status
from municipal_framework.domains.capacity_values import (
    FINDINGS,
    SUMMARY,
    TEXTS,
    central_row,
    finding_id,
    scenario_id,
    summary_value,
)
from municipal_framework.evidence_policy import has_usable_status, status_entry
from municipal_framework.run_candidates import result_checksums
from municipal_framework.run_values import as_float, as_int

SCENARIOS = ("low", "central", "high")
# Values that are listed even when the summary lacks them.
VALUES = {
    *FINDINGS,
    "gross_designated_area_m2",
    "unique_allocated_area_m2",
    "overlap_excluded_area_m2",
    "existing_mapped_footprint_area_m2",
    "conditional_gross_resident_capacity",
    "theoretical_gross_resident_capacity",
}
# Values of the central scenario that the highlight repeats on its own.
CENTRAL = (
    "gross_designated_area_m2",
    "unique_allocated_area_m2",
    "conditional_net_residential_area_m2",
    "gross_theoretical_capacity_dwellings",
    "conditional_gross_capacity_dwellings",
    "gross_new_stock_capacity_dwellings",
    "potential_additional_dwellings",
    "positive_additional_dwellings",
    "replacement_or_redevelopment_capacity_dwellings",
    "unreplaced_stock_loss_dwellings",
    "signed_net_stock_change_dwellings",
    "potential_resident_capacity",
    "additional_capacity_lower_bound",
    "additional_capacity_upper_bound",
    "replacement_capacity_lower_bound",
    "replacement_capacity_upper_bound",
    "signed_net_stock_change_lower_bound",
    "signed_net_stock_change_upper_bound",
    "existing_dwelling_count_lower_bound",
    "existing_dwelling_count_upper_bound",
    "existing_dwelling_data_complete",
    "stock_flow_accounting_status",
    "non_modelled_opportunity_count",
    "area_specific_rule_verified_area_count",
    "area_specific_rule_not_supplied_area_count",
    "area_specific_rule_conflict_area_count",
)
INDICATOR_UNITS = {
    "capacity_evaluated_area_count": "plan areas",
    "capacity_unavailable_area_count": "plan areas",
    "gross_designated_area_m2": "m2",
    "unique_allocated_area_m2": "m2",
    "conditional_net_residential_area_m2": "m2",
    "gross_theoretical_capacity_dwellings": "dwellings",
    "gross_new_stock_capacity_dwellings": "dwellings",
    "conditional_gross_capacity_dwellings": "dwellings",
    "potential_additional_dwellings": "dwellings",
    "positive_additional_dwellings": "dwellings",
    "replacement_or_redevelopment_capacity_dwellings": "dwellings",
    "unreplaced_stock_loss_dwellings": "dwellings",
    "signed_net_stock_change_dwellings": "dwellings",
    "potential_resident_capacity": "residents",
    "additional_capacity_lower_bound": "dwellings",
    "additional_capacity_upper_bound": "dwellings",
    "replacement_capacity_lower_bound": "dwellings",
    "replacement_capacity_upper_bound": "dwellings",
    "signed_net_stock_change_lower_bound": "dwellings",
    "signed_net_stock_change_upper_bound": "dwellings",
    "unreplaced_stock_loss_lower_bound": "dwellings",
    "unreplaced_stock_loss_upper_bound": "dwellings",
    "existing_stock_affected_lower_bound": "dwellings",
    "existing_stock_affected_upper_bound": "dwellings",
    "removed_stock_lower_bound": "dwellings",
    "removed_stock_upper_bound": "dwellings",
    "resident_capacity_lower_bound": "residents",
    "resident_capacity_upper_bound": "residents",
    "existing_dwelling_count_lower_bound": "dwellings",
    "existing_dwelling_count_upper_bound": "dwellings",
    "non_modelled_opportunity_count": "plan areas",
    "non_modelled_opportunity_gross_area_m2": "m2",
    "non_modelled_opportunity_unknown_geometry_count": "plan areas",
    "area_specific_rule_verified_area_count": "plan areas",
    "area_specific_rule_not_supplied_area_count": "plan areas",
    "area_specific_rule_conflict_area_count": "plan areas",
}
# Bounds that the table of indicators takes without looking for their finding again.
WITHOUT_FINDING = ("unreplaced_", "existing_stock_affected_", "removed_", "resident_")
REVIEW_QUEUES = ("expert_review_queue", "source_input_queue", "model_input_queue")
REVIEW_FIELDS = (
    "review_id",
    "plan_id",
    "area_id",
    "regulation_id",
    "question",
    "capacity_effect",
    "capacity_outcome",
    "citation_status",
    "page_reference",
    "page_url",
    "pdf_sha256",
    "scope_status",
)
INTERPRETATION_BOUNDARY = (
    "conditional planning capacity and conditional housing-demand comparison — not legally "
    "available land, construction readiness, market demand, satisfied demand, guaranteed "
    "delivery or fiscal revenue; gross new-build, exact additional/replacement/signed net, "
    "conditional bounds and unavailable values remain distinct"
)


def _scenario(policy, row):
    """Every value of one scenario and the status of each."""
    names = VALUES | {name for name in TEXTS if name in row}
    gates = {name: summary_value(policy, row, name) for name in sorted(names)}
    values = {name: gate["value"] for name, gate in gates.items()}
    values["capacity_scenario_id"] = row.get("capacity_scenario_id")
    values["upstream_row_status"] = row.get("status")
    return values, {name: status_entry(gate) for name, gate in gates.items()}


def _comparison(policy, context, central, problem, rows):
    """How many rows of the comparison can be used and why the others cannot."""
    reason, usable = capacity_comparison.obstacle(context, central, problem), 0
    if reason is None:
        compared = [row for row in rows if scenario_id(row) == "central"]
        gated = [capacity_comparison.gated_row(policy, context, row) for row in compared]
        refused = Counter(row["reason"] for row in gated if not row["usable"])
        usable = len(gated) - refused.total()
        if not usable:
            missing = "no_matching_central_comparison_rows" if rows else "no_comparison_rows"
            reason = min(refused, key=lambda name: (-refused[name], name), default=missing)
    counts = {capacity_comparison.CONDITIONAL: usable} if usable else {}
    return {
        "comparison_row_count": usable,
        "comparison_status_counts": counts,
        "comparison_statuses": sorted(counts),
        "comparison_withheld_reason": reason,
        "comparison_withheld_row_count": len(rows) - usable if usable else None,
    }


def _coverage(rows, usable):
    def total(column, number):
        return sum(number(row.get(column)) or number(0) for row in rows) if usable else None

    return {
        "rows": len(rows) if usable else None,
        "total_count": total("count", as_int),
        "total_gross_area_m2": total("gross_area_m2", as_float),
        "total_unique_allocated_area_m2": total("unique_allocated_area_m2", as_float),
    }


def _regulation_review(candidate, policy):
    review = (candidate.get("validation") or {}).get("regulation_review")
    if not review or policy.get("terminal"):
        return {}
    queues = {
        name: [{field: item.get(field) for field in REVIEW_FIELDS} for item in review.get(name, [])]
        for name in REVIEW_QUEUES
    }
    digest = result_checksums(candidate).get("validation.json")
    return {"regulation_review": {"validation_artifact_sha256": digest, **queues}}


def highlights(policy, candidate, data, horizon, selected):
    rows = data.get("summary_rows") or []
    compared, coverage = data.get("comparison_rows") or [], data.get("opportunity_coverage") or []
    scenarios, statuses = {}, {}
    for row in rows:
        values, entries = _scenario(policy, row)
        if name := scenario_id(row):
            scenarios[name], statuses[name] = values, entries
    central, problem = central_row(rows)
    usable = not policy.get("terminal") and central is not None and has_usable_status(central)
    main = {} if central is None else scenarios["central"]
    context = capacity_comparison.comparison_context(selected, candidate, horizon)
    parameters = candidate.get("parameters") or {}
    recorded = spatial_runs.recorded_inputs(parameters, candidate["result_dir"])
    return {
        "planning_as_of": candidate.get("planning_as_of"),
        "scenario_version": candidate.get("scenario_version"),
        "effective_horizon": horizon,
        "scenario_summary": scenarios,
        "summary_by_scenario": scenarios,
        **{name: scenarios.get(name, {}) for name in SCENARIOS},
        "central": main,
        "capacity_status": main.get("capacity_status"),
        "capacity_summary_status": main.get("status"),
        **_comparison(policy, context, central, problem, compared),
        "opportunity_coverage_summary": _coverage(coverage, usable),
        "geospatial_artifacts": spatial_runs.map_outputs(candidate),
        "diagnostic_provenance": {
            "consumable": False,
            "provenance_only": True,
            "scenario_parameters": candidate.get("scenarios") or {},
            "local_inputs": candidate.get("local_inputs") or [],
            "dependency_fingerprints": recorded,
            "raw_comparison_row_count": len(compared),
            "raw_comparison_status_counts": dict(
                Counter(str(row.get("comparison_status") or "") for row in compared)
            ),
            "raw_coverage_row_count": len(coverage),
        },
        "metric_status": statuses,
        "interpretation_boundary": INTERPRETATION_BOUNDARY,
        **_regulation_review(candidate, policy),
        **{f"central_{field}": main.get(field) for field in CENTRAL},
    }


def _indicator(highlight, scenario, field, unit):
    entry = ((highlight.get("metric_status") or {}).get(scenario) or {}).get(field) or {}
    has_finding = not (field.endswith("_bound") and field.startswith(WITHOUT_FINDING))
    return {
        "metric": field,
        "value": ((highlight.get("scenario_summary") or {}).get(scenario) or {}).get(field),
        "unit": unit,
        "scenario": scenario,
        "reference_file": SUMMARY,
        "original_id": finding_id(scenario, field) if has_finding else None,
        "evidence_id": entry.get("evidence_id"),
        **indicator_status(entry),
    }


def indicators(highlight):
    """Rows of the table of integrated indicators."""
    return [
        _indicator(highlight, scenario, field, unit)
        for scenario in SCENARIOS
        for field, unit in INDICATOR_UNITS.items()
    ]
