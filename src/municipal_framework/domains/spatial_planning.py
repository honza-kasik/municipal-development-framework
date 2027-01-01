"""The land-use plan; `spatial_planning.py` in the package calculates it."""

from datetime import date
from pathlib import Path

from municipal_framework.domains import (
    local_inputs,
    planning_highlights,
    source_rows,
    spatial_runs,
)
from municipal_framework.domains.base import Scope
from municipal_framework.domains.spatial_sources import SpatialDomain
from municipal_framework.evidence_policy import has_usable_status
from municipal_framework.run_candidates import read_csv, read_csv_optional
from municipal_framework.run_store import artifact_fingerprint
from municipal_framework.run_values import as_int, display_path, run_directory
from municipal_framework.status_rules import ACCEPTED_RUN_STATES, Check, Coverage, RunState

INVENTORY = "development_area_inventory.csv"
NO_GEOMETRY = "no_effective_machine_readable_plan_geometry"
# Values of the summary that the scope repeats when the summary can be used.
SCOPE_METRICS = (
    "plan_document_count",
    "effective_plan_document_count",
    "draft_plan_document_count",
    "superseded_plan_document_count",
    "effective_plan_area_count",
    "effective_plan_gross_area_sum_m2",
    "constraint_layer_count",
    "constraint_unavailable_layer_count",
    "constraint_partial_layer_count",
    "constraint_verified_absent_layer_count",
)


def _upstream_fingerprint(record):
    upstream = record.get("upstream_spatial")
    return upstream.get("analytical_fingerprint") if isinstance(upstream, dict) else None


def _differs_in_date(candidate, request):
    wanted = request.options.get("planning_as_of")
    return wanted is not None and str(wanted) != str(candidate.get("as_of") or "")


def _different_inputs(candidate, request):
    wanted = request.options.get("requested_local_inputs") or []
    return local_inputs.differences(wanted, candidate.get("local_inputs") or [])


def _dependency_minimum(candidate, spatial):
    actual = candidate.get("upstream_spatial_fingerprint")
    required = spatial.get("fingerprint") if spatial is not None else None
    satisfied = spatial is not None and actual == required
    return {
        "required_upstream_spatial_fingerprint": required,
        "actual_upstream_spatial_fingerprint": actual,
        "purpose": "spatial_geometry_base_dependency",
        "status": Check.SATISFIED if satisfied else Check.NOT_SATISFIED,
    }


class SpatialPlanning(SpatialDomain):
    kind = "spatial-planning"
    in_report = True
    result_limitations = (
        "spatial_effective_plans_only_not_draft_or_superseded",
        "spatial_verified_constraints_are_not_standalone_prohibitions_or_analytical_assumptions",
        "spatial_missing_area_specific_rule_coverage_is_not_verified_absence",
    )
    contract = {
        "analytical_contract_version": "1.1.0",
        "dependencies": ("spatial",),
        "optional_dependencies": (),
        "accepted_states": ACCEPTED_RUN_STATES,
        "description": (
            "Effective land-use plan inventory, plan/regulation adapters and verified "
            "spatial constraint overlay analysis."
        ),
    }
    workflow_module = "spatial_planning"
    distinct_files = frozenset(
        {INVENTORY, "plan_regulations.csv", "plan_documents.csv", "planning_summary.csv"}
    )

    def validate(self, run_dir, checkpoint, result_dir, files):
        candidate = spatial_runs.checked_run(
            self.kind,
            self.contract,
            run_dir,
            checkpoint,
            result_dir,
            files,
            review_key="regulation_citation_review",
        )
        parameters, validation = candidate["parameters"], candidate["validation"]
        identified = spatial_runs.identity_parameters(candidate["identity"])
        records = (parameters, validation, identified)
        as_of = next((record["as_of"] for record in records if record.get("as_of")), None)
        if not as_of:
            raise ValueError(f"{self.kind} run lacks as_of effective-date context: {run_dir}")
        fingerprint = _upstream_fingerprint(parameters) or _upstream_fingerprint(validation)
        if not fingerprint:
            raise ValueError(f"{self.kind} run lacks upstream spatial fingerprint: {run_dir}")
        inputs = (record.get("local_inputs") for record in (parameters, identified))
        inputs = next((value for value in inputs if isinstance(value, list)), None)
        inputs = candidate["sources"].get("local_inputs") if inputs is None else inputs
        rows = read_csv(result_dir / "planning_summary.csv")
        candidate.update(
            as_of=str(as_of),
            upstream_spatial_fingerprint=str(fingerprint),
            local_inputs=local_inputs.recorded(inputs),
            planning_summary=rows[0] if rows else {},
        )
        return candidate

    def recorded_dependencies(self, parameters):
        fingerprint = _upstream_fingerprint(parameters)
        return {"spatial": fingerprint} if fingerprint else {}

    def recorded_in_files(self, result_dir):
        identified = spatial_runs.identity_parameters(spatial_runs.run_identity(result_dir))
        recorded = self.recorded_dependencies(identified)
        return recorded or spatial_runs.dependencies_in_sources(result_dir)

    def summary(self, candidate):
        summary = candidate.get("planning_summary") or {}
        copied = (
            "plan_document_count",
            "effective_plan_document_count",
            "draft_plan_document_count",
            "effective_plan_area_count",
            "effective_plan_gross_area_sum_m2",
        )
        return {
            "as_of": candidate.get("as_of"),
            "upstream_spatial_fingerprint": candidate.get("upstream_spatial_fingerprint"),
            "local_inputs": candidate.get("local_inputs") or [],
            **{key: summary.get(key) for key in copied},
        }

    def period(self, summary):
        return summary.get("as_of"), summary.get("as_of")

    def rank(self, candidate, request):
        summary = candidate.get("planning_summary") or {}
        areas = as_int(summary.get("effective_plan_area_count")) or 0
        return (
            1 if candidate["state"] == RunState.COMPLETE else 0,
            1 if areas > 0 else 0,
            str(candidate.get("as_of") or ""),
            str(candidate.get("analytical_fingerprint")),
        )

    def requested_scope(self, request):
        return {
            "as_of": request.options.get("planning_as_of"),
            "local_inputs": list(request.options.get("requested_local_inputs") or []),
        }

    def scope(self, candidate, request):
        requested, summary = self.requested_scope(request), candidate.get("planning_summary") or {}
        inputs, usable = candidate.get("local_inputs") or [], has_usable_status(summary)
        number = planning_highlights.metric_number
        values = {key: number(summary, key) if usable else None for key in SCOPE_METRICS}
        limitations = " ".join((candidate.get("validation") or {}).get("limitations") or [])
        mapped = (values["effective_plan_area_count"] or 0) > 0 and NO_GEOMETRY not in limitations
        unmapped = "unavailable" if usable else "unavailable_rejected_or_unknown_status"
        asked_roles = local_inputs.roles(requested["local_inputs"])
        inventory = read_csv_optional(candidate["result_dir"] / INVENTORY)
        actual = {
            "as_of": candidate.get("as_of"),
            "effective_plan_date_max": planning_highlights.latest_effective_date(inventory),
            "local_inputs": inputs,
            "specified_adapter_roles": sorted(asked_roles),
            "unspecified_adapter_roles_disclosed_through_local_inputs": sorted(
                local_inputs.roles(inputs) - asked_roles
            ),
            "upstream_spatial_fingerprint": candidate.get("upstream_spatial_fingerprint"),
            **values,
            "effective_plan_gross_area_m2": values["effective_plan_gross_area_sum_m2"],
            "effective_plan_geometry_status": Coverage.AVAILABLE if mapped else unmapped,
            "planning_summary_row_status": summary.get("status"),
            "planning_summary_row_usable": usable,
        }
        if different := _different_inputs(candidate, request):
            actual["requested_adapter_mismatches"] = different
        if not mapped:
            actual["unavailable_fields"] = {"effective_plan_geometry": True}
        incomplete = ("constraint_unavailable_layer_count", "constraint_partial_layer_count")
        issues = {
            "planning_as_of_differs_from_requested": _differs_in_date(candidate, request),
            "requested_planning_adapter_identity_differs": different,
            NO_GEOMETRY: not mapped,
            "planning_domain_partial_or_limited": (
                candidate.get("validation_status") != RunState.COMPLETE
            ),
            "constraint_coverage_partial_or_unavailable": any(
                (as_int(summary.get(key)) or 0) > 0 for key in incomplete
            ),
        }
        return Scope(
            requested=requested,
            actual=actual,
            issues=[issue for issue, applies in issues.items() if applies],
            dependency_minimum=_dependency_minimum(candidate, request.selected.get("spatial")),
        )

    def mismatches(self, candidate, request):
        reasons, spatial = [], request.selected.get("spatial")
        upstream = candidate.get("upstream_spatial_fingerprint")
        if spatial is None:
            reasons.append(f"{self.kind} requires a selected spatial run")
        elif upstream != spatial.get("fingerprint"):
            reasons.append(
                f"{self.kind} upstream spatial fingerprint {upstream!r} differs from selected "
                f"spatial {spatial.get('fingerprint')!r}"
            )
        if _differs_in_date(candidate, request):
            reasons.append(
                f"{self.kind} as_of {candidate.get('as_of')!r} differs from requested "
                f"planning as-of {request.options['planning_as_of']!r}"
            )
        if _different_inputs(candidate, request):
            reasons.append(
                f"{self.kind} local plan/regulation/constraint adapter identities differ "
                "from requested adapter inputs"
            )
        return reasons

    def calculate(self, query, district, request, runs_root):
        options, spatial = request.options, request.selected.get("spatial")
        if spatial is None:
            raise ValueError(f"{self.kind} execution requires a selected spatial run")
        as_of = options.get("planning_as_of") or date.today().isoformat()
        inputs = {
            "plan_data": options.get("requested_local_inputs"),
            "as_of": as_of,
            "upstream_spatial": spatial.get("fingerprint"),
        }
        suffix = f"asof-{as_of}-adapters-{artifact_fingerprint(inputs)[:12]}"
        out, cache = run_directory(runs_root, self.kind, suffix), Path(options["spatial_cache"])
        constraints = options.get("constraint_data") or []
        if isinstance(constraints, (str, Path)):
            constraints = [constraints]
        single = {
            key: Path(options[key]) if options.get(key) is not None else None
            for key in ("plan_data", "regulations")
        }
        self.workflow.run(
            query,
            district=district,
            as_of=as_of,
            spatial_run=spatial["path"],
            runs_root=Path(runs_root),
            out=out,
            cache=cache,
            **single,
            constraint_data=[Path(path) for path in constraints] or None,
            offline=False,
            refresh=bool(options.get("refresh")),
        )
        return out, {
            "as_of": as_of,
            "spatial_run": display_path(spatial["path"]),
            **{key: display_path(path) if path else None for key, path in single.items()},
            "constraint_data": [display_path(path) for path in constraints],
            "cache": display_path(cache),
        }

    def load(self, candidate):
        folder = candidate["result_dir"]
        summary = read_csv_optional(folder / "planning_summary.csv")
        return {
            "summary": summary[0] if summary else {},
            "inventory": read_csv_optional(folder / INVENTORY),
        }

    def highlights(self, policy, candidate, data, horizon, scope, selected):
        return planning_highlights.highlights(policy, candidate, data)

    def unavailable_areas(self, data, scope):
        summary = data.get("summary") or {}
        if not has_usable_status(summary):
            reason = f"summary_row_status_not_usable:{summary.get('status')}"
            return [("planning_summary", reason)]
        areas = as_int(summary.get("effective_plan_area_count"))
        return [] if areas else [("effective_plan_geometry", NO_GEOMETRY)]

    def indicators(self, highlights):
        return planning_highlights.indicators(highlights)

    def source_row_status(self, candidate):
        return source_rows.of_plan(candidate)
