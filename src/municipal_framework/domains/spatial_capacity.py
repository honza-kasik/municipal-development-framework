"""Residential capacity; `spatial_capacity_workflow.py` in the package calculates it."""

import json
from pathlib import Path

from municipal_framework.domains import (
    capacity_comparison,
    capacity_gaps,
    capacity_highlights,
    capacity_linkage,
    capacity_report,
    capacity_values,
    local_inputs,
    source_rows,
    spatial_runs,
)
from municipal_framework.domains.base import Scope
from municipal_framework.domains.spatial_sources import SpatialDomain
from municipal_framework.evidence_policy import has_usable_status
from municipal_framework.run_candidates import read_csv, read_csv_optional, same_inventory
from municipal_framework.run_store import artifact_fingerprint
from municipal_framework.run_values import as_float, as_int, display_path, is_true, run_directory
from municipal_framework.status_rules import ACCEPTED_RUN_STATES, Check, RunState

NO_GEOMETRY = "unavailable_no_effective_plan_geometry"
# What the capacity run says about each run it was calculated from.
INPUT_RUN_FIELDS = (
    "analytical_fingerprint",
    "contract_version",
    "analytical_contract_version",
    "as_of",
    "upstream_spatial_fingerprint",
    "domain_scope",
    "state",
    "analytical_files",
)

def _as_written(value):
    return value


# Values of the central scenario that the scope repeats when they can be used.
SCOPE_VALUES = {
    "capacity_status": _as_written,
    "capacity_candidate_area_count": as_int,
    "capacity_evaluated_area_count": as_int,
    "capacity_unavailable_area_count": as_int,
    "existing_dwelling_data_complete": is_true,
    "existing_dwelling_count_lower_bound": as_float,
    "existing_dwelling_count_upper_bound": as_float,
    "stock_flow_accounting_status": _as_written,
    "non_modelled_opportunity_count": as_int,
    "non_modelled_opportunity_gross_area_m2": as_float,
    "non_modelled_opportunity_unknown_geometry_count": as_int,
    "area_specific_rule_verified_area_count": as_int,
    "area_specific_rule_not_supplied_area_count": as_int,
    "area_specific_rule_conflict_area_count": as_int,
    "eligibility_coverage_status": _as_written,
}


def _input_runs(parameters, identity):
    """The records about the input runs under the names of their domains."""
    recorded = parameters.get("dependencies")
    if not isinstance(recorded, dict) or not recorded:
        recorded = spatial_runs.identity_parameters(identity).get("dependencies") or {}
    return {
        spatial_runs.DEPENDENCY_NAMES.get(str(name), str(name)): {
            key: item[key] for key in INPUT_RUN_FIELDS if item.get(key) is not None
        }
        for name, item in recorded.items()
        if isinstance(item, dict)
    }


def _recorded(candidate):
    return spatial_runs.recorded_inputs(candidate.get("parameters") or {}, candidate["result_dir"])


def _differs_in_assumptions(candidate, request):
    wanted = request.options.get("requested_capacity_assumptions")
    if wanted is None:
        return False
    version = str(candidate.get("scenario_version") or "")
    scenarios = json.dumps(candidate.get("scenarios") or {}, sort_keys=True)
    return version != str(wanted.get("scenario_version") or "") or scenarios != json.dumps(
        wanted.get("scenarios") or {}, sort_keys=True
    )


def _has_no_geometry(summary):
    """Whether the plan has no area in force for which capacity could be calculated."""
    areas = ("capacity_evaluated_area_count", "capacity_candidate_area_count")
    stated = str(summary.get("capacity_status") or "").startswith(NO_GEOMETRY)
    return stated or all(as_int(summary.get(key)) == 0 for key in areas)


def _scope_values(summary, usable):
    values = {
        key: read(summary.get(key)) if usable else None for key, read in SCOPE_VALUES.items()
    }
    return {**values, "capacity_summary_status": summary.get("status") if usable else None}


def _scenario_statuses(rows):
    return {
        capacity_values.scenario_id(row): {
            "row_status": row.get("status"),
            "row_usable": has_usable_status(row),
            "capacity_status": row.get("capacity_status") if has_usable_status(row) else None,
        }
        for row in rows
    }


def _comparison_scope(candidate, request, central, problem):
    """How much of the comparison with demand can be used."""
    horizon, rows = request.effective_horizon, candidate["capacity_demand_comparison_rows"]
    context = capacity_comparison.comparison_context(request.selected, candidate, horizon)
    reason, usable = capacity_comparison.obstacle(context, central, problem), []
    if reason is None:
        refusals = [capacity_comparison.refusal(context, row) for row in rows]
        usable = [row for row, refusal in zip(rows, refusals, strict=True) if refusal is None]
        reason = None if usable else next(iter(refusals), None)
    return {
        "demand_comparison_present": bool(usable),
        "demand_comparison_statuses": [capacity_comparison.CONDITIONAL] if usable else [],
        "demand_comparison_consumable_row_count": len(usable),
        "demand_comparison_recorded_row_count": len(rows),
        "demand_comparison_withheld_reason": reason,
        "demand_comparison_effective_horizon": horizon,
        "selected_housing_demand_horizon_year": context["horizon_year"],
    }


def _comparison_issues(candidate, actual, requested):
    rows = actual["demand_comparison_recorded_row_count"]
    reason = actual["demand_comparison_withheld_reason"]
    linked = actual["demand_dependency_recorded"]
    statuses = candidate.get("demand_comparison_statuses") or []
    partial = any(status != capacity_comparison.CONDITIONAL for status in statuses)
    withheld = bool(rows) and not actual["demand_comparison_present"]
    beyond = reason == capacity_comparison.BEYOND_TARGET_YEAR
    name = "capacity_demand_comparison"
    return {
        f"{name}_requested_but_not_linked": requested and not linked,
        f"{name}_rows_unavailable": requested and linked and not rows,
        f"{name}_withheld_for_effective_horizon": withheld and beyond,
        f"{name}_partial_or_incompatible": partial
        and (not beyond if withheld else requested),
        f"{name}_withheld:{reason or 'no_consumable_rows'}": withheld
        and not beyond
        and not partial,
    }


def _summary_issues(summary):
    def some(key):
        return (as_int(summary.get(key)) or 0) > 0

    complete = is_true(summary.get("existing_dwelling_data_complete"))
    return {
        "no_effective_machine_readable_plan_geometry": _has_no_geometry(summary),
        "non_modelled_opportunities_excluded_from_capacity": some("non_modelled_opportunity_count"),
        "partial_area_specific_regulation_coverage": some(
            "area_specific_rule_not_supplied_area_count"
        )
        or some("area_specific_rule_conflict_area_count"),
        "capacity_existing_stock_bounds_partial": not complete
        and some("capacity_evaluated_area_count"),
    }


def _dependency_minimum(contract, recorded, request):
    selected = request.selected
    required = {name: (selected.get(name) or {}).get("fingerprint") for name in contract}
    satisfied = all(value and recorded.get(name) == value for name, value in required.items())
    demand, compared = selected.get("housing-demand"), recorded.get("housing-demand")
    if "housing-demand" in request.options["closure"] and demand is not None and compared:
        satisfied = satisfied and compared == demand.get("fingerprint")
    return {
        "required_dependency_fingerprints": required,
        "actual_dependency_fingerprints": recorded,
        "purpose": "spatial_planning_capacity_dependency",
        "status": Check.SATISFIED if satisfied else Check.NOT_SATISFIED,
    }


class SpatialCapacity(SpatialDomain):
    kind = "spatial-capacity"
    in_report = True
    result_limitations = (
        "spatial_capacity_gross_new_build_additional_replacement_signed_net_and_bounds_remain_distinct",
        "spatial_capacity_exact_values_not_promoted_from_bounds_or_zero_for_unavailable",
        "spatial_capacity_theoretical_and_conditional_delivery_not_guaranteed_supply",
        "spatial_resident_capacity_not_demographic_forecast_or_fiscal_revenue_basis",
        "spatial_capacity_requirements_not_market_demand_or_legal_entitlement",
    )
    contract = {
        "analytical_contract_version": "1.1.0",
        "dependencies": ("spatial", "spatial-planning"),
        "optional_dependencies": ("housing-demand",),
        "accepted_states": ACCEPTED_RUN_STATES,
        "description": (
            "Conditional residential development capacity stock-flow, coverage and optional "
            "housing-demand comparison."
        ),
    }
    workflow_module = "spatial_capacity_workflow"
    distinct_files = frozenset(
        {
            "residential_area_inventory.csv",
            "area_capacity.csv",
            capacity_values.SUMMARY,
            capacity_comparison.COMPARISON,
        }
    )

    def validate(self, run_dir, checkpoint, result_dir, files):
        candidate = spatial_runs.checked_run(
            self.kind,
            self.contract,
            run_dir,
            checkpoint,
            result_dir,
            files,
            review_key="regulation_review",
        )
        parameters, validation = candidate["parameters"], candidate["validation"]
        identified = spatial_runs.identity_parameters(candidate["identity"])
        as_of = (
            parameters.get("planning_as_of")
            or validation.get("planning_as_of")
            or identified.get("planning_as_of")
        )
        version = parameters.get("scenario_version") or validation.get("scenario_version")
        if not as_of:
            raise ValueError(f"{self.kind} run lacks planning_as_of context: {run_dir}")
        if not version:
            raise ValueError(f"{self.kind} run lacks scenario_version: {run_dir}")
        scenarios = parameters.get("scenarios")
        rows = read_csv(result_dir / capacity_values.SUMMARY)
        compared = read_csv(result_dir / capacity_comparison.COMPARISON)
        central = (row for row in rows if capacity_values.scenario_id(row) == "central")
        candidate.update(
            planning_as_of=str(as_of),
            scenario_version=str(version),
            scenarios=scenarios if isinstance(scenarios, dict) else {},
            local_inputs=local_inputs.recorded(parameters.get("local_inputs")),
            upstream_dependency_metadata=_input_runs(parameters, candidate["identity"]),
            capacity_summary=next(central, {}),
            capacity_summary_rows=rows,
            capacity_demand_comparison_rows=compared,
            demand_comparison_present=bool(compared),
            demand_comparison_statuses=sorted(
                {str(row.get("comparison_status") or "") for row in compared}
            ),
        )
        return candidate

    def input_runs(self, parameters, result_dir):
        return spatial_runs.recorded_inputs(parameters, result_dir)

    def summary(self, candidate):
        summary = candidate.get("capacity_summary") or {}
        copied = (
            "capacity_status",
            "capacity_scenario_id",
            "capacity_candidate_area_count",
            "capacity_evaluated_area_count",
        )
        return {
            "planning_as_of": candidate.get("planning_as_of"),
            "scenario_version": candidate.get("scenario_version"),
            "scenarios": candidate.get("scenarios") or {},
            "local_inputs": candidate.get("local_inputs") or [],
            **{key: summary.get(key) for key in copied},
            "demand_comparison_present": bool(candidate.get("demand_comparison_present")),
            "demand_comparison_statuses": candidate.get("demand_comparison_statuses") or [],
        }

    def period(self, summary):
        return summary.get("planning_as_of"), summary.get("planning_as_of")

    def rank(self, candidate, request):
        return (
            1 if candidate["state"] == RunState.COMPLETE else 0,
            1 if _recorded(candidate).get("housing-demand") else 0,
            str(candidate.get("planning_as_of") or ""),
            str(candidate.get("analytical_fingerprint")),
        )

    def requested_scope(self, request):
        return {
            "capacity_assumptions": request.options.get("requested_capacity_assumptions"),
            "capacity_demand_comparison": bool(
                request.options.get("capacity_demand_comparison_requested")
            ),
        }

    def scope(self, candidate, request):
        requested, recorded = self.requested_scope(request), _recorded(candidate)
        rows = candidate["capacity_summary_rows"]
        planning = request.selected.get("spatial-planning")
        central, problem = capacity_values.central_row(rows)
        summary, usable = central or {}, central is not None and has_usable_status(central)
        actual = {
            "planning_as_of": candidate.get("planning_as_of"),
            "scenario_version": candidate.get("scenario_version"),
            "scenarios": candidate.get("scenarios") or {},
            "local_inputs": candidate.get("local_inputs") or [],
            "dependency_fingerprints": recorded,
            **_scope_values(summary, usable),
            "capacity_summary_row_usable": usable,
            "capacity_summary_row_status": summary.get("status"),
            "capacity_scenario_ids_and_coverage_status": _scenario_statuses(rows),
            **_comparison_scope(candidate, request, central, problem),
            "demand_dependency_recorded": bool(recorded.get("housing-demand")),
            "plan_geometry_coverage": (
                NO_GEOMETRY if _has_no_geometry(summary) else "available_or_partial"
            ),
        }
        if _has_no_geometry(summary):
            actual["unavailable_fields"] = {"effective_plan_geometry": True}
        issues = {
            "requested_capacity_assumptions_or_scenario_version_differ": _differs_in_assumptions(
                candidate, request
            ),
            "capacity_planning_as_of_differs_from_selected_planning": planning is not None
            and str(candidate.get("planning_as_of") or "") != str(planning.get("as_of") or ""),
            "capacity_domain_partial_or_limited": (
                candidate.get("validation_status") != RunState.COMPLETE
            ),
            **_comparison_issues(candidate, actual, requested["capacity_demand_comparison"]),
            **_summary_issues(summary),
        }
        needed = self.contract["dependencies"]
        return Scope(
            requested=requested,
            actual=actual,
            issues=[issue for issue, applies in issues.items() if applies],
            dependency_minimum=_dependency_minimum(needed, recorded, request),
        )

    def mismatches(self, candidate, request):
        """A comparison with another demand run is not a reason: capacity is valid without it."""
        selected = {name: request.selected.get(name) for name in self.contract["dependencies"]}
        if None in selected.values():
            return [f"{self.kind} requires selected spatial and spatial-planning runs"]
        recorded, files = _recorded(candidate), spatial_runs.recorded_inventories(candidate)
        reasons = [
            f"{self.kind} recorded {name} dependency fingerprint {recorded.get(name)!r} differs "
            f"from selected {run.get('fingerprint')!r}"
            for name, run in selected.items()
            if recorded.get(name) != run.get("fingerprint")
        ]
        reasons += [
            f"{self.kind} recorded {name} analytical file inventory differs from selected "
            "analytical files"
            for name, run in selected.items()
            if files.get(name) and not same_inventory(files[name], run)
        ]
        reasons += self._different_plan(candidate, *selected.values())
        wanted, as_of = request.options.get("planning_as_of"), candidate.get("planning_as_of")
        if wanted is not None and str(as_of or "") != str(wanted):
            reasons.append(
                f"{self.kind} planning_as_of {as_of!r} differs from requested planning as-of "
                f"{wanted!r}"
            )
        if _differs_in_assumptions(candidate, request):
            reasons.append(
                f"{self.kind} scenario version or assumptions differ from requested capacity "
                "assumptions"
            )
        return reasons

    def _different_plan(self, candidate, spatial, planning):
        recorded = (candidate.get("upstream_dependency_metadata") or {}).get("spatial-planning")
        recorded, reasons = recorded or {}, []
        date, as_of = planning.get("as_of"), candidate.get("planning_as_of")
        if recorded.get("as_of") is not None and str(recorded["as_of"]) != str(date or ""):
            reasons.append(
                f"{self.kind} recorded planning effective date {recorded['as_of']!r} differs from "
                f"selected spatial-planning as_of {date!r}"
            )
        upstream = recorded.get("upstream_spatial_fingerprint")
        if upstream not in (None, "") and upstream != spatial.get("fingerprint"):
            reasons.append(
                f"{self.kind} recorded planning upstream spatial fingerprint differs from "
                "selected spatial run"
            )
        if str(as_of or "") != str(date or ""):
            reasons.append(
                f"{self.kind} planning_as_of {as_of!r} differs from selected spatial-planning "
                f"as_of {date!r}"
            )
        return reasons

    def calculate(self, query, district, request, runs_root):
        options, selected = request.options, request.selected
        spatial, planning = selected.get("spatial"), selected.get("spatial-planning")
        if spatial is None or planning is None:
            raise ValueError(
                f"{self.kind} execution requires selected spatial and spatial-planning runs"
            )
        demand = selected.get("housing-demand")
        assumptions = options.get("capacity_assumptions_path")
        basis = {
            "planning": planning.get("fingerprint"),
            "spatial": spatial.get("fingerprint"),
            "assumptions": options.get("capacity_assumptions_identity"),
            "housing_demand": demand.get("fingerprint") if demand else None,
        }
        out = run_directory(runs_root, self.kind, artifact_fingerprint(basis)[:12])
        inputs = {
            "spatial_run": spatial["path"],
            "planning_run": planning["path"],
            "housing_demand_run": demand["path"] if demand is not None else None,
            "assumptions": Path(assumptions) if assumptions is not None else None,
        }
        self.workflow.run(
            query,
            district=district,
            runs_root=Path(runs_root),
            out=out,
            **inputs,
            discover_housing_demand=False,
            offline=False,
        )
        return out, {name: display_path(path) for name, path in inputs.items()}

    def load(self, candidate):
        folder = candidate["result_dir"]
        return {
            "summary_rows": read_csv_optional(folder / capacity_values.SUMMARY),
            "comparison_rows": read_csv_optional(folder / capacity_comparison.COMPARISON),
            "opportunity_coverage": read_csv_optional(folder / "opportunity_coverage.csv"),
        }

    def highlights(self, policy, candidate, data, horizon, scope, selected):
        return capacity_highlights.highlights(policy, candidate, data, horizon, selected)

    def unavailable_areas(self, data, scope):
        return capacity_gaps.unavailable_areas(data, scope)

    def summary_columns(self, candidate, highlight):
        usable = has_usable_status(candidate.get("capacity_summary") or {})
        central = highlight.get("central") or {}
        return {
            "capacity_scenario_version": candidate.get("scenario_version"),
            "capacity_bounds_status": central.get("stock_flow_accounting_status")
            if usable
            else None,
        }

    def report_facts(self, highlight, scope):
        return capacity_report.facts(highlight)

    def indicators(self, highlights):
        return capacity_highlights.indicators(highlights)

    def scenario_columns(self, policy, candidate, data, horizon, selected):
        return capacity_linkage.scenario_columns(policy, candidate, data, horizon, selected)

    def source_row_status(self, candidate):
        return source_rows.of_capacity(candidate)

    def exclusion(self, candidate, selected, horizon):
        return capacity_comparison.exclusion(candidate, selected, horizon)
