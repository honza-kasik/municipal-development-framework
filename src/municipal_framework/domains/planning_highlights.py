"""The main values of the land-use plan: documents, designated areas and constraints."""

from functools import partial

from municipal_framework.domain_statuses import PlanStatus
from municipal_framework.domains.base import indicator_status
from municipal_framework.domains.spatial_runs import map_outputs
from municipal_framework.evidence_policy import gate_row_value, status_entry
from municipal_framework.run_values import as_float, as_int, is_true
from municipal_framework.status_rules import Consumption

SUMMARY = "planning_summary.csv"
# Values that have a finding of their own, with its identifier, file and row.
FINDINGS = {
    "plan_document_count": ("PLAN-REGISTRY-COUNT", "plan_documents.csv", "municipality"),
    "effective_plan_area_count": (
        "PLAN-EFFECTIVE-GEOMETRY-COUNT",
        "development_area_inventory.csv",
        "effective_areas",
    ),
}
METRICS = (
    "plan_document_count",
    "effective_plan_document_count",
    "draft_plan_document_count",
    "superseded_plan_document_count",
    "local_plan_feature_count",
    "accepted_local_plan_feature_count",
    "effective_plan_area_count",
    "draft_plan_area_count",
    "superseded_plan_area_count",
    "excluded_plan_area_count",
    "effective_plan_gross_area_sum_m2",
    "effective_plan_dissolved_area_m2",
    "effective_plan_overlap_area_m2",
    "effective_plan_parcel_intersection_area_m2",
    "effective_plan_occupied_footprint_area_m2",
    "effective_plan_occupied_footprint_building_count",
    "effective_plan_combined_constraint_area_m2",
    "effective_plan_combined_legally_binding_area_m2",
    "effective_plan_individual_constraint_sum_m2",
    "effective_plan_constraint_overlap_double_count_m2",
    "constraint_layer_count",
    "constraint_available_layer_count",
    "constraint_unavailable_layer_count",
    "constraint_partial_layer_count",
    "constraint_verified_absent_layer_count",
    "constraint_overlap_layer_count",
)
INDICATOR_UNITS = {
    "plan_document_count": "documents",
    "effective_plan_area_count": "plan areas",
    "effective_plan_document_count": "documents",
    "draft_plan_document_count": "documents",
    "superseded_plan_document_count": "documents",
    "effective_plan_gross_area_sum_m2": "m2",
    "effective_plan_dissolved_area_m2": "m2",
    "effective_plan_occupied_footprint_area_m2": "m2",
    "constraint_layer_count": "constraint layers",
    "constraint_available_layer_count": "constraint layers",
    "constraint_unavailable_layer_count": "constraint layers",
    "constraint_partial_layer_count": "constraint layers",
    "constraint_verified_absent_layer_count": "constraint layers",
}
INTERPRETATION_BOUNDARY = (
    "only effective plan areas contribute capacity; draft, superseded, rejected and "
    "unknown-status documents are excluded; verified constraints are not standalone "
    "legal prohibitions or analytical assumption deductions"
)


def metric_number(summary, metric):
    """Areas are decimal numbers, everything else is a count."""
    return (as_float if metric.endswith("_m2") else as_int)(summary.get(metric))


def latest_effective_date(inventory):
    """The newest date from which any designated area of a plan in force applies."""
    dates = [
        str(row["effective_date"])
        for row in inventory
        if row.get("plan_status") == PlanStatus.EFFECTIVE
        and is_true(row.get("applicable_as_of"))
        and row.get("effective_date")
    ]
    return max(dates, default=None)


def _geometry_status(gate):
    if gate is None:
        return "unavailable"
    if gate["usable"]:
        return "available" if gate["value"] > 0 else "unavailable"
    rejected = gate["consumption_status"] == Consumption.REJECTED
    return "unavailable_rejected" if rejected else "unavailable"


def highlights(policy, candidate, data):
    summary = data.get("summary") or {}
    gated = partial(gate_row_value, policy, "spatial-planning", summary)
    gates = {}
    for metric in METRICS:
        if metric in summary:
            original_id, dataset, key = FINDINGS.get(metric, (None, SUMMARY, "municipality"))
            gates[metric] = gated(
                metric_number(summary, metric),
                original_id=original_id,
                dataset=dataset,
                field=metric,
                row_key=key,
            )
    values = {metric: gate["value"] for metric, gate in gates.items()}
    statuses = {metric: status_entry(gate) for metric, gate in gates.items()}
    row = {**summary, **values}
    if "status" in summary:
        evidence = {"dataset": SUMMARY, "field": "status", "row_key": "municipality"}
        row["status"] = gated(summary["status"] or None, **evidence)["value"]
    return {
        **values,
        "as_of": candidate.get("as_of"),
        "effective_plan_date_max": latest_effective_date(data.get("inventory") or []),
        "upstream_spatial_fingerprint": candidate.get("upstream_spatial_fingerprint"),
        "local_inputs": candidate.get("local_inputs") or [],
        "planning_summary": {
            **row,
            "upstream_row_status": summary.get("status"),
            "metric_status": statuses,
        },
        "effective_plan_geometry_status": _geometry_status(gates.get("effective_plan_area_count")),
        "geospatial_artifacts": map_outputs(candidate),
        "metric_status": statuses,
        "interpretation_boundary": INTERPRETATION_BOUNDARY,
    }


def indicators(highlight):
    """Rows of the table of integrated indicators."""
    statuses = highlight.get("metric_status") or {}
    return [
        {
            "metric": metric,
            "value": highlight.get(metric),
            "unit": unit,
            "reference_file": SUMMARY,
            "original_id": FINDINGS.get(metric, (None,))[0],
            **indicator_status(statuses.get(metric)),
        }
        for metric, unit in INDICATOR_UNITS.items()
    ]
