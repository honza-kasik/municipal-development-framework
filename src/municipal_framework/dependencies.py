"""Shared analytical dependency contracts, validation and discovery.

The autonomous domain workflows keep their own calculations and command-line
entry points.  This module centralises the reusable pieces they need when
one analytical domain consumes another: contract metadata, checkpoint and
analytical-inventory validation, domain detection, safe run discovery and
dependency-graph helpers.  It does not acquire sources or calculate domain
results.
"""
# ruff: noqa: E501

import json
import re
from pathlib import Path

from municipal_framework import run_store
from municipal_framework.domains import DOMAINS, find_domain, spatial_runs
from municipal_framework.run_candidates import (
    fallback_dependencies,
    municipality_identity,
    normalized,
    read_csv,
    read_json,
)

ANALYTICAL_CONTRACT_VERSION = "1.0.0"
DOMAIN_ORDER = (
    "demography",
    "finance",
    "rud",
    "housing",
    "fiscal",
    "housing-demand",
    "spatial",
    "spatial-planning",
    "spatial-capacity",
    "services",
    "commuting",
    "transport",
    "population-peers",
    "waste",
)
DOMAIN_CONTRACTS = {
    "demography": find_domain("demography").contract,
    "finance": find_domain("finance").contract,
    "rud": find_domain("rud").contract,
    "housing": find_domain("housing").contract,
    "fiscal": find_domain("fiscal").contract,
    "housing-demand": find_domain("housing-demand").contract,
    "spatial": find_domain("spatial").contract,
    "spatial-planning": {
        "analytical_contract_version": "1.1.0",
        "dependencies": ("spatial",),
        "optional_dependencies": (),
        "accepted_states": {"complete", "complete_with_limitations"},
        "description": "Effective land-use plan inventory, plan/regulation adapters and verified spatial constraint overlay analysis.",
    },
    "spatial-capacity": {
        "analytical_contract_version": "1.1.0",
        "dependencies": ("spatial", "spatial-planning"),
        "optional_dependencies": ("housing-demand",),
        "accepted_states": {"complete", "complete_with_limitations"},
        "description": "Conditional residential development capacity stock-flow, coverage and optional housing-demand comparison.",
    },
    "services": find_domain("services").contract,
    "commuting": find_domain("commuting").contract,
    "transport": find_domain("transport").contract,
    "population-peers": find_domain("population-peers").contract,
    "waste": find_domain("waste").contract,
}
DOMAIN_ALIASES = {
    "housing_demand": "housing-demand",
    "housingdemand": "housing-demand",
    "spatial_planning": "spatial-planning",
    "spatialplanning": "spatial-planning",
    "spatialplans": "spatial-planning",
    "spatial_constraints": "spatial-planning",
    "spatial_capacity": "spatial-capacity",
    "spatialcapacity": "spatial-capacity",
    "population_peers": "population-peers",
    "populationpeers": "population-peers",
    "cross-domain": "composition",
}


def normalize_domain_name(value):
    text = str(value).strip().casefold().replace("_", "-")
    return DOMAIN_ALIASES.get(text, DOMAIN_ALIASES.get(text.replace("-", ""), text))


def normalize_domains(values, *, default="all"):
    """Return a canonical tuple of requested domains.

    ``values`` may be None, a comma/space separated string or an iterable.
    Duplicates are removed without silently dropping unsupported names.
    """
    if values is None:
        values = default
    if isinstance(values, str):
        values = [values]
    raw = [
        item
        for value in values
        for item in re.split(r"[,\s]+", str(value))
        if item
    ]
    if not raw:
        raise ValueError("At least one analytical domain must be requested")
    selected = set()
    for item in raw:
        name = normalize_domain_name(item)
        if name == "all":
            selected.update(DOMAIN_ORDER)
            continue
        if name not in DOMAIN_CONTRACTS:
            supported = ", ".join(DOMAIN_ORDER)
            raise ValueError(f"Unsupported analytical domain {item!r}; supported: {supported}")
        selected.add(name)
    return tuple(domain for domain in DOMAIN_ORDER if domain in selected)


def validate_dependency_graph(contracts=None):
    """Validate that domain dependency edges exist and contain no cycle."""
    contracts = contracts or DOMAIN_CONTRACTS
    errors = []
    for kind, spec in contracts.items():
        for dependency in (
            *spec.get("dependencies", ()),
            *spec.get("optional_dependencies", ()),
        ):
            if dependency not in contracts:
                errors.append(
                    {
                        "check": "dependency_graph_unknown_node",
                        "domain": kind,
                        "dependency": dependency,
                    }
                )
    cycle = None
    visiting, visited = [], set()

    def visit(node):
        nonlocal cycle
        if cycle is not None:
            return
        if node in visiting:
            start = visiting.index(node)
            cycle = [*visiting[start:], node]
            return
        if node in visited:
            return
        visiting.append(node)
        for dependency in contracts.get(node, {}).get("dependencies", ()):
            if dependency in contracts:
                visit(dependency)
        visiting.pop()
        visited.add(node)

    for node in contracts:
        visit(node)
    if cycle is not None:
        errors.append({"check": "dependency_graph_cycle", "cycle": cycle})
    return {"status": "passed" if not errors else "failed", "errors": errors, "cycle": cycle}


def dependency_closure(requested, *, contracts=None):
    """Expand requested domains with all recursive analytical dependencies."""
    contracts = contracts or DOMAIN_CONTRACTS
    requested = normalize_domains(requested) if contracts is DOMAIN_CONTRACTS else tuple(requested)
    graph_check = validate_dependency_graph(contracts)
    if graph_check["status"] != "passed":
        raise ValueError(f"Dependency graph is invalid: {graph_check['errors']}")
    selected = set()

    def add(node):
        if node in selected:
            return
        if node not in contracts:
            raise ValueError(f"Unsupported analytical domain: {node}")
        selected.add(node)
        for dependency in contracts[node].get("dependencies", ()):
            add(dependency)

    for kind in requested:
        add(kind)
    ordered = tuple(kind for kind in DOMAIN_ORDER if kind in selected)
    for kind in requested:
        if kind not in ordered:
            ordered = (*ordered, kind)
    return ordered


def topological_order(domains, *, contracts=None):
    """Return dependencies before dependents with deterministic tie-breaking."""
    contracts = contracts or DOMAIN_CONTRACTS
    graph_check = validate_dependency_graph(contracts)
    if graph_check["status"] != "passed":
        raise ValueError(f"Dependency graph is invalid: {graph_check['errors']}")
    remaining = set(domains)
    ordered = []
    order_index = {kind: index for index, kind in enumerate(DOMAIN_ORDER)}

    def sort_key(node):
        return (order_index.get(node, len(order_index)), node)

    while remaining:
        ready = [
            node
            for node in remaining
            if all(
                dependency in ordered or dependency not in remaining
                for dependency in contracts.get(node, {}).get("dependencies", ())
            )
        ]
        if not ready:
            # validate_dependency_graph already reports cycles; this remains a guard
            # for callers that supply a dynamically modified contract mapping.
            raise ValueError(f"Dependency cycle detected among: {sorted(remaining)}")
        chosen = min(ready, key=sort_key)
        ordered.append(chosen)
        remaining.remove(chosen)
    return ordered


def municipality_matches(municipality, query, district=None):
    if not isinstance(municipality, dict) or not municipality.get("code"):
        return False
    if re.fullmatch(r"[0-9]{6}", str(query).strip()):
        if str(municipality.get("code")) != str(query).strip():
            return False
    elif normalized(municipality.get("name")) != normalized(query):
        return False
    if district and normalized(municipality.get("district")) != normalized(district):
        return False
    return True


def _domain_from_distinct_files(names, result_dir):
    """Recognise the domains that their files identify."""
    if {"manifest.json", "cross_domain_consistency.csv"} <= names:
        return "composition"
    for kind, domain in DOMAINS.items():
        if domain.identifies(names, result_dir):
            return kind
    if {
        "residential_area_inventory.csv",
        "area_capacity.csv",
        "capacity_summary.csv",
        "capacity_demand_comparison.csv",
    } <= names:
        return "spatial-capacity"
    if {
        "development_area_inventory.csv",
        "plan_regulations.csv",
        "plan_documents.csv",
        "planning_summary.csv",
    } <= names:
        return "spatial-planning"
    return None


def detect_domain(result_dir, files=None):
    """Detect an autonomous analytical run contract from its output files."""
    result_dir = Path(result_dir)
    names = (
        set(files)
        if files is not None
        else {
            path.name
            for path in result_dir.iterdir()
            if path.is_file()
        }
        if result_dir.is_dir()
        else set()
    )
    return _domain_from_distinct_files(names, result_dir)


def preview_kind(run_dir):
    """Best-effort contract kind preview from checkpoint inventory."""
    run_dir = Path(run_dir)
    checkpoint_path = run_dir / "checkpoint.json"
    if not checkpoint_path.is_file():
        return None
    try:
        checkpoint = read_json(checkpoint_path)
    except (OSError, ValueError, json.JSONDecodeError):
        return None
    files = checkpoint.get("files")
    result_dir = run_dir / str(checkpoint.get("result_directory") or "")
    if not isinstance(files, dict):
        return detect_domain(result_dir) if result_dir.is_dir() else None
    names = set(files)
    domain = _domain_from_distinct_files(names, result_dir)
    if domain is not None:
        return domain
    return detect_domain(result_dir) if result_dir.is_dir() else None


def discover_run_directories(runs_root, explicit=()):
    """Discover independently consumable checkpoints below ``runs_root``.

    Internal nested workflow runs (for example a housing run's private
    ``demography`` child created under the housing output directory) are not
    independent analytical dependencies.  They are excluded from automatic
    discovery.  An explicitly supplied path is always included so callers can
    still validate or reject it deliberately.
    """
    runs_root = Path(runs_root)
    explicit_paths = {
        Path(path).resolve() for path in explicit if path is not None
    }
    found = set()
    if runs_root.is_dir():
        found.update(path.parent.resolve() for path in runs_root.rglob("checkpoint.json"))
    for path in explicit:
        if path is not None:
            candidate = Path(path).resolve()
            if (candidate / "checkpoint.json").is_file():
                found.add(candidate)
            elif (candidate.parent / "checkpoint.json").is_file():
                found.add(candidate.parent)

    independent, nested = [], []
    stop_parent = runs_root.resolve().parent
    for run_dir in sorted(found, key=lambda item: item.as_posix()):
        nested_inside = False
        ancestor = run_dir.parent
        while ancestor != stop_parent and ancestor != ancestor.parent:
            if (ancestor / "checkpoint.json").is_file():
                nested_inside = True
                break
            if runs_root.is_absolute() and ancestor == runs_root.resolve().parent:
                break
            ancestor = ancestor.parent
        if nested_inside and run_dir not in explicit_paths:
            nested.append(run_dir)
            continue
        independent.append(run_dir)
    return independent, nested


DEPENDENCY_KEY_ALIASES = {
    "spatial": "spatial",
    "spatial_8a": "spatial",
    "spatial_planning": "spatial-planning",
    "spatial-planning": "spatial-planning",
    "housing_demand": "housing-demand",
    "housing-demand": "housing-demand",
}


def _normalize_spatial_local_inputs(value):
    entries = []
    if not isinstance(value, list):
        return entries
    for item in value:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or "").strip()
        if not role:
            continue
        entries.append(
            {
                "role": role,
                "sha256": item.get("sha256"),
                "suffix": item.get("suffix"),
            }
        )
    return sorted(
        entries,
        key=lambda item: (
            item["role"],
            str(item.get("sha256") or ""),
            str(item.get("suffix") or ""),
        ),
    )


REVIEW_KEYS = {
    "spatial-planning": "regulation_citation_review",
    "spatial-capacity": "regulation_review",
}


def _validate_spatial_candidate(kind, run_dir, checkpoint, result_dir, files):
    contract, review_key = DOMAIN_CONTRACTS[kind], REVIEW_KEYS.get(kind)
    candidate = spatial_runs.checked_run(
        kind, contract, run_dir, checkpoint, result_dir, files, review_key
    )
    parameters, identity = candidate["parameters"], candidate["identity"]
    validation, sources = candidate["validation"], candidate["sources"]
    if kind == "spatial-planning":
        as_of = (
            parameters.get("as_of")
            or validation.get("as_of")
            or ((identity.get("parameters") or {}).get("as_of") if isinstance(identity.get("parameters"), dict) else None)
        )
        if not as_of:
            raise ValueError(f"spatial-planning run lacks as_of effective-date context: {run_dir}")
        upstream = parameters.get("upstream_spatial") if isinstance(parameters.get("upstream_spatial"), dict) else {}
        upstream_fp = upstream.get("analytical_fingerprint") or (
            validation.get("upstream_spatial") or {}
        ).get("analytical_fingerprint")
        if not upstream_fp:
            raise ValueError(f"spatial-planning run lacks upstream spatial fingerprint: {run_dir}")
        local_inputs = parameters.get("local_inputs")
        if not isinstance(local_inputs, list):
            local_inputs = (identity.get("parameters") or {}).get("local_inputs") if isinstance(identity.get("parameters"), dict) else []
        if not isinstance(local_inputs, list):
            local_inputs = sources.get("local_inputs") if isinstance(sources, dict) else []
        summary_rows = read_csv(result_dir / "planning_summary.csv")
        candidate["as_of"] = str(as_of)
        candidate["upstream_spatial_fingerprint"] = str(upstream_fp)
        candidate["upstream_spatial_contract_version"] = str(
            upstream.get("contract_version") or (validation.get("upstream_spatial") or {}).get("contract_version") or ""
        )
        candidate["local_inputs"] = _normalize_spatial_local_inputs(local_inputs)
        candidate["planning_summary"] = summary_rows[0] if summary_rows else {}
    else:
        planning_as_of = (
            parameters.get("planning_as_of")
            or validation.get("planning_as_of")
            or ((identity.get("parameters") or {}).get("planning_as_of") if isinstance(identity.get("parameters"), dict) else None)
        )
        scenario_version = parameters.get("scenario_version") or validation.get("scenario_version")
        if not planning_as_of:
            raise ValueError(f"spatial-capacity run lacks planning_as_of context: {run_dir}")
        if not scenario_version:
            raise ValueError(f"spatial-capacity run lacks scenario_version: {run_dir}")
        dependencies_payload = parameters.get("dependencies") if isinstance(parameters.get("dependencies"), dict) else {}
        if not dependencies_payload and isinstance(identity.get("parameters"), dict):
            dependencies_payload = identity["parameters"].get("dependencies") or {}
        upstream_metadata = {}
        for raw_name, item in dependencies_payload.items():
            if not isinstance(item, dict):
                continue
            canonical = DEPENDENCY_KEY_ALIASES.get(str(raw_name), str(raw_name))
            upstream_metadata[canonical] = {
                key: item.get(key)
                for key in (
                    "analytical_fingerprint",
                    "contract_version",
                    "analytical_contract_version",
                    "as_of",
                    "upstream_spatial_fingerprint",
                    "domain_scope",
                    "state",
                    "analytical_files",
                )
                if item.get(key) is not None
            }
        summary_rows = read_csv(result_dir / "capacity_summary.csv")
        comparison_rows = read_csv(result_dir / "capacity_demand_comparison.csv")
        candidate["planning_as_of"] = str(planning_as_of)
        candidate["scenario_version"] = str(scenario_version)
        candidate["scenarios"] = parameters.get("scenarios") if isinstance(parameters.get("scenarios"), dict) else {}
        candidate["local_inputs"] = _normalize_spatial_local_inputs(parameters.get("local_inputs"))
        candidate["upstream_dependency_metadata"] = upstream_metadata
        candidate["capacity_summary"] = next(
            (
                row
                for row in summary_rows
                if str(row.get("capacity_scenario_id") or "") == "central"
            ),
            {},
        )
        candidate["capacity_summary_rows"] = summary_rows
        candidate["capacity_demand_comparison_rows"] = comparison_rows
        candidate["demand_comparison_present"] = bool(comparison_rows)
        candidate["demand_comparison_statuses"] = sorted(
            {str(row.get("comparison_status") or "") for row in comparison_rows}
        )
    return candidate


def _recorded_dependencies(kind, parameters, result_dir):
    """Normalize recorded upstream dependency fingerprints for composite runs."""
    recorded = {}
    if kind == "spatial-planning":
        upstream = parameters.get("upstream_spatial") if isinstance(parameters, dict) else None
        if isinstance(upstream, dict) and upstream.get("analytical_fingerprint"):
            recorded["spatial"] = upstream["analytical_fingerprint"]
        if not recorded:
            identity_path = result_dir / "run_identity.json"
            if identity_path.is_file():
                identity = read_json(identity_path)
                upstream = (
                    (identity.get("parameters") or {}).get("upstream_spatial")
                    if isinstance(identity, dict) and isinstance(identity.get("parameters"), dict)
                    else None
                )
                if isinstance(upstream, dict) and upstream.get("analytical_fingerprint"):
                    recorded["spatial"] = upstream["analytical_fingerprint"]
        if not recorded:
            sources_path = result_dir / "sources.json"
            if sources_path.is_file():
                sources = read_json(sources_path)
                for key, item in (
                    (sources.get("dependency_fingerprints") or {}).items()
                    if isinstance(sources, dict) else []
                ):
                    canonical = DEPENDENCY_KEY_ALIASES.get(str(key))
                    if canonical and isinstance(item, dict) and item.get("fingerprint"):
                        recorded[canonical] = item["fingerprint"]
        return recorded
    if kind == "spatial-capacity":
        payloads = [parameters] if isinstance(parameters, dict) else []
        identity_path = result_dir / "run_identity.json"
        if identity_path.is_file():
            identity = read_json(identity_path)
            if isinstance(identity, dict) and isinstance(identity.get("parameters"), dict):
                payloads.append(identity["parameters"])
        for payload in payloads:
            dependencies_payload = payload.get("dependencies") if isinstance(payload, dict) else None
            if not isinstance(dependencies_payload, dict):
                continue
            for raw_name, item in dependencies_payload.items():
                canonical = DEPENDENCY_KEY_ALIASES.get(str(raw_name), str(raw_name))
                if canonical not in DOMAIN_CONTRACTS:
                    continue
                fingerprint = item.get("analytical_fingerprint") if isinstance(item, dict) else item if isinstance(item, str) else None
                if fingerprint:
                    recorded.setdefault(canonical, fingerprint)
        if not recorded:
            sources_path = result_dir / "sources.json"
            if sources_path.is_file():
                sources = read_json(sources_path)
                for raw_name, item in (
                    (sources.get("dependency_fingerprints") or {}).items()
                    if isinstance(sources, dict) else []
                ):
                    canonical = DEPENDENCY_KEY_ALIASES.get(str(raw_name))
                    if canonical and isinstance(item, dict) and item.get("fingerprint"):
                        recorded[canonical] = item["fingerprint"]
        return recorded
    domain = find_domain(kind)
    if domain is not None:
        recorded = domain.recorded_dependencies(parameters)
    return recorded or fallback_dependencies(result_dir)


def _scope_for(kind, candidate, parameters, validation, identity):
    domain = find_domain(kind)
    if domain is not None:
        return domain.summary(candidate)
    scope = {}
    if kind == "spatial-planning":
        summary = candidate.get("planning_summary") or {}
        scope.update(
            as_of=candidate.get("as_of"),
            upstream_spatial_fingerprint=candidate.get("upstream_spatial_fingerprint"),
            local_inputs=candidate.get("local_inputs") or [],
            plan_document_count=summary.get("plan_document_count"),
            effective_plan_document_count=summary.get("effective_plan_document_count"),
            draft_plan_document_count=summary.get("draft_plan_document_count"),
            effective_plan_area_count=summary.get("effective_plan_area_count"),
            effective_plan_gross_area_sum_m2=summary.get("effective_plan_gross_area_sum_m2"),
        )
    elif kind == "spatial-capacity":
        summary = candidate.get("capacity_summary") or {}
        scope.update(
            planning_as_of=candidate.get("planning_as_of"),
            scenario_version=candidate.get("scenario_version"),
            scenarios=candidate.get("scenarios") or {},
            local_inputs=candidate.get("local_inputs") or [],
            capacity_status=summary.get("capacity_status"),
            capacity_scenario_id=summary.get("capacity_scenario_id"),
            capacity_candidate_area_count=summary.get("capacity_candidate_area_count"),
            capacity_evaluated_area_count=summary.get("capacity_evaluated_area_count"),
            demand_comparison_present=bool(candidate.get("demand_comparison_present")),
            demand_comparison_statuses=candidate.get("demand_comparison_statuses") or [],
        )
    return scope


def validate_candidate(run_dir):
    """Validate a run checkpoint and normalize its analytical contract."""
    run_dir = Path(run_dir).resolve()
    run_dir = Path(run_dir)
    kind = preview_kind(run_dir)
    if kind is None:
        checkpoint, result_dir, files, analytical_files, execution_name = run_store.verify_checkpoint(
            run_dir
        )
        kind = detect_domain(result_dir, files)
        if kind is None:
            raise ValueError(f"Run is not a supported analytical dependency: {run_dir}")
    else:
        checkpoint, result_dir, files, analytical_files, execution_name = run_store.verify_checkpoint(
            run_dir
        )
    if kind == "composition":
        raise ValueError(f"Composition output is not an independent analytical dependency: {run_dir}")
    if kind not in DOMAIN_CONTRACTS:
        raise ValueError(f"Run is not a supported analytical dependency: {run_dir}")
    domain = find_domain(kind)
    if domain is not None:
        candidate = domain.validate(run_dir, checkpoint, result_dir, files)
    else:
        candidate = _validate_spatial_candidate(
            kind, run_dir, checkpoint, result_dir, files
        )
    # Verify common analytical identity / inventory fields irrespective of domain validator.
    if candidate.get("analytical_files") is not None and candidate["analytical_files"] != analytical_files:
        raise ValueError(
            f"{kind} analytical inventory differs from verified checkpoint inventory: {run_dir}"
        )
    if checkpoint.get("analytical_files") is not None and checkpoint["analytical_files"] != analytical_files:
        raise ValueError(f"{kind} checkpoint analytical_files inventory is invalid: {run_dir}")
    analytical_fp = checkpoint.get("analytical_fingerprint") or checkpoint.get("fingerprint")
    if not analytical_fp:
        raise ValueError(f"{kind} checkpoint lacks analytical identity: {run_dir}")
    if candidate.get("fingerprint") and candidate["fingerprint"] != analytical_fp:
        raise ValueError(
            f"{kind} candidate fingerprint differs from checkpoint analytical identity: {run_dir}"
        )
    candidate.setdefault("analytical_fingerprint", analytical_fp)
    candidate["analytical_files"] = analytical_files
    candidate["analytical_files_contract"] = (
        "checkpoint_analytical_files_excluding_execution_metadata"
        if checkpoint.get("analytical_files") is not None
        else "legacy_checkpoint_files_excluding_execution_metadata"
    )
    candidate["artifact_files"] = files
    candidate["execution_metadata_file"] = execution_name
    candidate["files"] = files
    candidate["fingerprint"] = analytical_fp
    candidate["artifact_fingerprint"] = checkpoint.get("artifact_fingerprint") or run_store.artifact_fingerprint(
        files
    )
    supported_version = DOMAIN_CONTRACTS[kind]["analytical_contract_version"]
    declared_versions = []
    for payload in (
        checkpoint,
        candidate.get("identity") or {},
        candidate.get("parameters") or {},
    ):
        if isinstance(payload, dict):
            for key in ("contract_version", "analytical_contract_version"):
                if payload.get(key) is not None:
                    declared_versions.append(str(payload[key]))
    unsupported = sorted({value for value in declared_versions if value != supported_version})
    if unsupported:
        raise ValueError(
            f"{kind} run declares unsupported analytical contract version {unsupported}: {run_dir}"
        )
    candidate["contract_version"] = supported_version
    candidate["contract_dependencies"] = tuple(DOMAIN_CONTRACTS[kind]["dependencies"])
    if not isinstance(candidate.get("sources"), dict):
        sources_path = result_dir / "sources.json"
        candidate["sources"] = read_json(sources_path) if sources_path.is_file() else {}
    if "parameters" not in candidate:
        parameters_path = result_dir / "parameters.json"
        candidate["parameters"] = read_json(parameters_path) if parameters_path.is_file() else {}
    if "evidence" not in candidate:
        evidence_path = result_dir / "evidence.json"
        candidate["evidence"] = read_json(evidence_path) if evidence_path.is_file() else {}
    if "identity" not in candidate:
        identity_path = result_dir / "run_identity.json"
        candidate["identity"] = read_json(identity_path) if identity_path.is_file() else {}
    if "validation" not in candidate:
        candidate["validation"] = read_json(result_dir / "validation.json")
    if not isinstance(candidate.get("municipality"), dict) or not candidate["municipality"].get("code"):
        candidate["municipality"] = municipality_identity(kind, result_dir)
    candidate["domain_scope"] = _scope_for(
        kind,
        candidate,
        candidate["parameters"],
        candidate["validation"],
        candidate["identity"],
    )
    return candidate


def candidate_summary(candidate):
    summary = {
        "kind": candidate["kind"],
        "contract_version": candidate.get("contract_version"),
        "result_directory": candidate["checkpoint"].get("result_directory"),
        "analytical_fingerprint": candidate.get("analytical_fingerprint")
        or candidate.get("fingerprint"),
        "state": candidate.get("state"),
        "validation_status": candidate.get("validation_status"),
        "municipality": candidate.get("municipality"),
    }
    summary.update(candidate.get("domain_scope") or _scope_for(
        candidate["kind"],
        candidate,
        candidate.get("parameters") or {},
        candidate.get("validation") or {},
        candidate.get("identity") or {},
    ))
    return summary
