"""Which parts of the capacity cannot be used and why."""

from municipal_framework.domains.capacity_values import central_row
from municipal_framework.evidence_policy import has_usable_status
from municipal_framework.run_values import as_int

NO_GEOMETRY = "no_effective_machine_readable_plan_geometry"
# Counts of the summary that name a gap when they are above zero.
COUNTED = (
    (
        "capacity_unavailable_area_count",
        "capacity_candidates_missing_inputs",
        "count={count}",
    ),
    (
        "non_modelled_opportunity_count",
        "non_modelled_opportunities_excluded_from_capacity",
        "count={count};gross_area_m2={area}",
    ),
    (
        "area_specific_rule_not_supplied_area_count",
        "area_specific_regulation_coverage_not_supplied",
        "count={count}; not verified absence",
    ),
)


def _in_summary(rows):
    central, problem = central_row(rows)
    if central is None:
        return [("capacity_summary", problem)]
    if not has_usable_status(central):
        status = central.get("status")
        return [("capacity_summary", f"central_capacity_summary_status_not_usable:{status}")]
    gaps, status = [], str(central.get("capacity_status") or "")
    if status.startswith("unavailable_no_effective_plan_geometry"):
        gaps.append(("effective_plan_geometry", NO_GEOMETRY))
    gross_area = central.get("non_modelled_opportunity_gross_area_m2")
    for field, area, reason in COUNTED:
        if (as_int(central.get(field)) or 0) > 0:
            gaps.append((area, reason.format(count=central[field], area=gross_area)))
    return gaps


def unavailable_areas(data, scope):
    gaps, actual = _in_summary(data.get("summary_rows")), scope.get("actual_scope") or {}
    recorded = actual.get("demand_comparison_recorded_row_count") or 0
    if recorded > 0 and not actual.get("demand_comparison_present"):
        withheld = actual.get("demand_comparison_withheld_reason")
        gaps.append(
            ("capacity_demand_comparison", withheld or "capacity_demand_comparison_withheld")
        )
    return gaps
