"""One analysis of a municipality from the finished runs of its domains.

The composition calculates nothing again. It chooses a run for every required domain, or calculates
a missing one with the workflow of the domain, compares the runs and writes the results together
with their evidence. This module holds the order of the steps; each step has its own module.
"""

from municipal_framework import dependencies, run_store, status_rules
from municipal_framework.composition_contract import (
    ANALYTICAL_OUTPUT_FILES,
    COMPOSITION_CONTRACT,
    IDENTITY_CONTRACT,
)
from municipal_framework.composition_evaluation import evaluate
from municipal_framework.composition_outputs import Composition, write_outputs
from municipal_framework.composition_request import Arguments, read_request
from municipal_framework.composition_scope import scope_plans
from municipal_framework.composition_selection import select_runs
from municipal_framework.composition_sources import in_order
from municipal_framework.domains.base import effective_horizon
from municipal_framework.run_values import display_path, json_ready
from municipal_framework.status_rules import RunState

PACKAGES = (
    "duckdb",
    "polars",
    "PyYAML",
    "jsonschema",
    "xlrd",
    "pypdf",
    "municipal-development-framework",
)
EXECUTION_POLICY = (
    "Missing compatible domain runs are acquired by the standard domain workflow using shared "
    "verified source caches. Offline mode reuses existing validated runs only."
)
SCOPE_POLICY = (
    "Requested scope is not silently reduced; failed domains remain explicit unavailable areas."
)


def _municipality(request, selected):
    if not selected:
        arguments = request.arguments
        return {"code": None, "name": str(arguments.query), "district": arguments.district}
    return selected[in_order(selected)[0]]["municipality"]


def _identity(request, selection, municipality, plans, horizon):
    """Everything that decides the result, for its fingerprint."""
    domains = {
        kind: {
            "contract_version": dependencies.contract_version(run),
            "analytical_fingerprint": run["fingerprint"],
            "analytical_files": run["analytical_files"],
            "state": run["state"],
            "validation_status": run["validation_status"],
        }
        for kind, run in selection.selected.items()
    }
    parameters = {
        "municipality": municipality,
        "requested_domains": list(request.domains),
        "required_domains": list(request.closure),
        "selected_domains": sorted(selection.selected),
        "effective_horizon": horizon,
        "requested_options": request.identity(),
        "scope_coverage": plans,
        "failure_outcomes": selection.failure_outcomes(),
    }
    return json_ready(
        {
            "contract": COMPOSITION_CONTRACT,
            "parameters": parameters,
            "domains": domains,
            "code": run_store.package_code(
                "schemas/*.json", "config/*.yaml", "templates/report/*.md"
            ),
            "runtime": run_store.runtime_versions(*PACKAGES),
        }
    )


def _execution(request, selection, fingerprint):
    """How this execution found its inputs; it can differ for the same result."""

    def order(item):
        return tuple(str(item.get(name) or "") for name in ("path", "reason", "fingerprint"))

    return json_ready(
        {
            "analytical_fingerprint": fingerprint,
            "identity_contract": IDENTITY_CONTRACT,
            "invocation": request.invocation(),
            "dependency_resolution": selection.decisions,
            "executed_domains": selection.executed,
            "nested_internal_runs_excluded": [display_path(path) for path in selection.nested],
            "rejected_candidates": sorted(selection.rejected, key=order),
            "absolute_selected_paths": {
                kind: display_path(run["path"]) for kind, run in selection.selected.items()
            },
            "selected_dependency_artifacts": {
                kind: {
                    "full_artifact_files": run["files"],
                    "artifact_fingerprint": run.get("artifact_fingerprint"),
                    "analytical_files_contract": run["analytical_files_contract"],
                    "execution_metadata_file": run["execution_metadata_file"],
                }
                for kind, run in selection.selected.items()
            },
            "automatic_execution_policy": EXECUTION_POLICY,
            "scope_policy": SCOPE_POLICY,
        }
    )


def _refuse_broken(evaluation):
    """The result is kept for diagnosis, but the caller must not take it for a finished one."""
    if evaluation.status == RunState.VALIDATION_FAILED:
        problems = [check["check_id"] for check in evaluation.contradictions]
        if evaluation.evidence.unresolved:
            problems.append("unresolved_source_references")
        if evaluation.evidence.duplicates:
            problems.append("duplicate_evidence_ids")
        raise ValueError(f"Cross-domain composition validation failed: {'; '.join(problems)}")


def run(query, **options):
    """Compose the analysis; return its checkpoint and whether an earlier result was reused.

    The options are the fields of ``composition_request.Arguments``.
    """
    request = read_request(Arguments(query, **options))
    selection = select_runs(request)
    municipality = _municipality(request, selection.selected)
    plans = scope_plans(request, selection)
    horizon = effective_horizon(selection.selected, request.target_year)
    identity = _identity(request, selection, municipality, plans, horizon)
    fingerprint = run_store.analytical_fingerprint(identity)
    execution = _execution(request, selection, fingerprint)
    reused = run_store.reuse_recorded(
        request.out,
        fingerprint,
        states=status_rules.ACCEPTED_COMPOSITION_STATES,
        execution=execution,
        analytical_files=ANALYTICAL_OUTPUT_FILES,
    )
    if reused is not None:
        return reused, True
    evaluation = evaluate(request, selection, plans, horizon)
    composition = Composition(
        request, selection, municipality, plans, horizon, fingerprint, evaluation
    )
    directory = run_store.start(request.out)
    write_outputs(composition, identity, directory)
    checkpoint = run_store.record(
        directory,
        fingerprint,
        state=evaluation.status,
        execution=execution,
        analytical_files=ANALYTICAL_OUTPUT_FILES,
        identity_contract=IDENTITY_CONTRACT,
        contract_version=COMPOSITION_CONTRACT["version"],
    )
    _refuse_broken(evaluation)
    return checkpoint, False
