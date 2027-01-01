"""Checks of the selected runs as a whole: who they describe and what they were made from."""

import re

from municipal_framework import dependencies
from municipal_framework.composition_checks.base import check, verdict
from municipal_framework.status_rules import Check, RunState, Value

# Housing is not here: it is compared with demography by population, not by the run.
MADE_FROM_SELECTED_RUNS = ("fiscal", "housing-demand", "spatial-planning", "spatial-capacity")
ISOLATED = {
    "rejected": {Value.REJECTED, Value.INVALID},
    "unavailable": {Value.UNAVAILABLE, Value.UNSUPPORTED},
    "limited": {Value.LIMITED, Value.VALIDATED_WITH_LIMITATIONS},
}


def municipality_identity(inputs):
    municipalities = {kind: run["municipality"] for kind, run in inputs.selected.items()}
    places = list(municipalities.values())
    codes = {str(place.get("code")) for place in places}
    names = {dependencies.normalized(place.get("name")) for place in places}
    districts = {
        dependencies.normalized(place.get("district")) for place in places if place.get("district")
    }
    same = len(codes) == 1 and len(names - {""}) <= 1 and len(districts) <= 1
    valid = all(re.fullmatch(r"[0-9]{6}", code or "") for code in codes)
    status = Value.UNAVAILABLE
    if inputs.selected:
        status = Check.CONSISTENT if same and valid else Check.MISMATCH
    return check(
        "municipality_identity",
        sorted(inputs.selected),
        "official municipality code, name and district consistency across selected domains",
        status,
        is_contradiction=status == Check.MISMATCH,
        mismatch_count=0 if status == Check.CONSISTENT else 1,
        policy="all domains must identify the same official municipality before evidence is "
        "combined",
        detail={
            "codes": sorted(codes),
            "names": sorted(names),
            "districts": sorted(districts),
            "municipalities": municipalities,
        },
    )


def dependency_graph_and_contracts(inputs):
    graph = dependencies.validate_dependency_graph()
    versions = {kind: dependencies.contract_version(run) for kind, run in inputs.selected.items()}
    supported = {
        kind: dependencies.DOMAIN_CONTRACTS[kind]["analytical_contract_version"]
        for kind in inputs.selected
    }
    passed = graph["status"] == Check.PASSED and versions == supported
    return check(
        "dependency_graph_and_contracts",
        sorted(inputs.selected),
        "acyclic dependency graph, requested dependency closure and supported analytical contract "
        "versions",
        Check.CONSISTENT if passed else Check.MISMATCH,
        is_contradiction=not passed,
        mismatch_count=0 if passed else 1,
        policy="required dependencies are included automatically; unsupported or cyclic contracts "
        "are rejected",
        detail={
            "closure": list(inputs.closure),
            "contract_versions": versions,
            "supported_versions": supported,
            "graph_errors": graph["errors"],
        },
    )


def domain_scope_completeness(inputs):
    return check(
        "domain_scope_completeness",
        inputs.requested,
        "requested domains and their recursive analytical dependencies are available",
        Check.CONSISTENT if inputs.has(*inputs.closure) else "unavailable",
        policy="missing or failed domains remain explicit unavailable areas; successful "
        "independent domains are preserved without substituting zero",
        detail={
            "requested_domains": list(inputs.requested),
            "required_domains": list(inputs.closure),
            "selected_domains": sorted(inputs.selected),
            "failed_domains": inputs.failures,
        },
    )


def _selected_inputs(inputs, kind, recorded):
    """Fingerprints of the selected runs that the domain should have been made from."""
    contract = dependencies.DOMAIN_CONTRACTS[kind]
    optional = [name for name in contract.get("optional_dependencies", ()) if recorded.get(name)]
    names = inputs.present(*contract["dependencies"], *optional)
    return {name: inputs.selected[name]["fingerprint"] for name in names}


def dependency_identity(inputs):
    mismatches, detail = [], {}
    for kind in inputs.present(*MADE_FROM_SELECTED_RUNS):
        recorded = dependencies.recorded_runs(inputs.selected[kind])
        expected = _selected_inputs(inputs, kind, recorded)
        detail[kind] = {"recorded": recorded, "selected": expected}
        mismatches += [
            {
                "domain": kind,
                "dependency": name,
                "recorded": recorded.get(name),
                "selected": fingerprint,
            }
            for name, fingerprint in expected.items()
            if recorded.get(name) != fingerprint
        ]
    if inputs.has("housing", "demography"):
        recorded = dependencies.recorded_runs(inputs.selected["housing"])
        detail["housing"] = {
            "recorded_demography_dependency": recorded.get("demography"),
            "selected_demography": inputs.selected["demography"]["fingerprint"],
            "relation": "reconciled_by_same_date_population_overlap_not_identical_run",
        }
    if not detail:
        return None
    return check(
        "dependency_identity_compatibility",
        sorted(inputs.selected),
        "composite domains record the selected upstream analytical fingerprints; housing's "
        "internal demography is reconciled by same-date population overlap",
        **verdict(mismatches),
        policy="exact upstream analytical identities are required for fiscal and housing-demand; "
        "housing does not require its internal observation-only demography run to be "
        "byte-identical to a projection run when same-date accepted population overlaps agree",
        detail={**detail, "mismatches": mismatches},
    )


def _count_findings(run, statuses):
    findings = (run.get("evidence") or {}).get("findings") or []
    return sum(
        str(finding.get("status") or "").casefold() in statuses
        for finding in findings
        if isinstance(finding, dict)
    )


def _failed_validation(run):
    states = ((run.get("validation") or {}).get("status"), run.get("state"))
    return RunState.VALIDATION_FAILED in states


def isolated_observations(inputs):
    runs = inputs.selected.items()
    counts = {
        name: {kind: _count_findings(run, statuses) for kind, run in runs}
        for name, statuses in ISOLATED.items()
    }
    errors = [
        {"domain": kind, "reason": "validation_failed"}
        for kind, run in runs
        if _failed_validation(run)
    ]
    isolated = any(counts["rejected"].values()) or any(counts["unavailable"].values())
    return check(
        "missing_rejected_limited_observations",
        sorted(inputs.selected),
        "upstream missing, rejected and limited observation statuses remain isolated and are not "
        "converted to observed zeros",
        **verdict(errors, limited=isolated),
        policy="rejected and unavailable observations never become usable evidence through "
        "composition; zero is never substituted for an unknown value",
        detail={
            **{f"{name}_findings_by_domain": by_domain for name, by_domain in counts.items()},
            "propagation_errors": errors,
        },
    )
