"""The files of the composition."""

import csv
import json
from dataclasses import dataclass, field
from functools import cached_property
from importlib.metadata import version

from municipal_framework import composition_contract as contract
from municipal_framework import composition_summary, dependencies, run_store, status_rules
from municipal_framework.composition_evaluation import Evaluation
from municipal_framework.composition_report import render_report
from municipal_framework.composition_request import CompositionRequest
from municipal_framework.composition_scenarios import LINKAGE_FIELDS
from municipal_framework.composition_selection import Selection
from municipal_framework.composition_sources import in_order
from municipal_framework.domains.spatial_runs import SPATIAL_DOMAINS, map_outputs
from municipal_framework.evidence_policy import BEYOND_HORIZON
from municipal_framework.run_values import json_ready
from municipal_framework.status_rules import Check, Consumption, RunState

# Parts of the scope that the manifest repeats for each domain.
SCOPE_PARTS = ("requested_scope", "actual_scope", "coverage", "dependency_minimum_scope")
NOT_VALIDATED = (Consumption.CONDITIONAL, Consumption.REJECTED, Consumption.UNAVAILABLE)
NESTED_RUNS = (
    "internal nested workflow runs are excluded from independent analytical dependency discovery "
    "and diagnostics; actual excluded paths are recorded only in execution.json"
)
NORMALIZATION = (
    "Source metadata is normalized without download timestamps, resolved URLs or cache paths; "
    "identical physical source objects are stored once with aliases and used_by domains."
)


@dataclass
class Composition:
    """The evaluated composition, from which every file is written."""

    request: CompositionRequest
    selection: Selection
    municipality: dict
    plans: dict
    horizon: int | None
    fingerprint: str
    evaluation: Evaluation
    limitations_by_domain: dict = field(init=False)
    unavailable_by_domain: dict = field(init=False)

    def __post_init__(self):
        runs = {kind: self.selected[kind] for kind in in_order(self.selected)}
        self.limitations_by_domain = {
            kind: composition_summary.limitations_of(run) for kind, run in runs.items()
        }
        self.unavailable_by_domain = {
            kind: composition_summary.unavailable_in(kind, run) for kind, run in runs.items()
        }

    @property
    def selected(self):
        return self.selection.selected

    @cached_property
    def limitations(self):
        return composition_summary.all_limitations(
            self.selection, self.plans, self.limitations_by_domain
        )

    @cached_property
    def unavailable_areas(self):
        return composition_summary.unavailable_areas(
            self.selection, self.plans, self.evaluation.data, self.unavailable_by_domain
        )

    @cached_property
    def maps(self):
        """The map outputs of the spatial domains."""
        return {
            kind: map_outputs(self.selected[kind])
            for kind in SPATIAL_DOMAINS
            if kind in self.selected
        }

    def projection(self, name):
        """A fact about the demographic projection; None without demography."""
        return self.selected.get("demography", {}).get(name)

    def heading(self):
        return {"contract": contract.COMPOSITION_CONTRACT, "municipality": self.municipality}

    def requested_domains(self):
        return {
            "requested_domains": list(self.request.domains),
            "required_domains": list(self.request.closure),
            "selected_domains": sorted(self.selected),
        }

    def run_identity(self, kind):
        run = self.selected[kind]
        return {
            "validation_status": run["validation_status"],
            "analytical_fingerprint": run["fingerprint"],
            "analytical_inventory_sha256": run_store.artifact_fingerprint(run["analytical_files"]),
            "contract_version": dependencies.contract_version(run),
            "municipality": run["municipality"],
            "selection": "selected",
            "role": self.request.role(kind),
            "geospatial_artifacts": self.maps.get(kind),
        }


def _issues_count(run):
    return len((run.get("validation") or {}).get("issues") or [])


# validation.json


def _finding_integrity(composition):
    evaluation = composition.evaluation
    findings, evidence = evaluation.findings, evaluation.evidence
    is_traceable = not evidence.unresolved and not evidence.duplicates
    about_age = [
        finding
        for finding in findings
        if finding.get("domain") == "demography"
        and str(finding.get("original_id") or "").startswith("AGE-")
    ]
    return {
        "status": Check.PASSED if is_traceable else Check.FAILED,
        "findings_count": len(findings),
        "unique_ids": len({finding.get("id") for finding in findings}),
        "duplicate_ids": sorted(set(evidence.duplicates)),
        "unresolved_source_references": evidence.unresolved,
        "rejected_findings_not_usable": not any(
            finding.get("usable")
            for finding in findings
            if not status_rules.is_usable(finding.get("consumption_status"))
        ),
        "namespaces": sorted({finding.get("domain") for finding in findings}),
        "per_domain_status_counts": evidence.counts,
        "unclassified_evidence_statuses": evaluation.policy["unclassified"],
        "age_composition_provenance": {
            "status": Check.FAILED if evaluation.age_problems else Check.PASSED,
            "checked_findings": len(about_age),
            "problems": evaluation.age_problems,
        },
        "fiscal_sensitivity_aggregation": {
            "status": Check.FAILED if evaluation.sensitivity_problems else Check.PASSED,
            "problems": evaluation.sensitivity_problems,
        },
        "out_of_composition_scope_findings": sorted(
            finding["id"]
            for finding in findings
            if finding.get("composition_scope_status") == BEYOND_HORIZON
        ),
        "all_findings_rejected_on_validation_failure": (
            evaluation.status == RunState.VALIDATION_FAILED
        ),
    }


def _source_integrity(evaluation):
    sources, unresolved = evaluation.sources, evaluation.evidence.unresolved
    problems = [*unresolved, *evaluation.age_problems, *evaluation.sensitivity_problems]
    return {
        "status": Check.FAILED if problems else Check.PASSED,
        "consolidated_source_objects": len(sources.objects),
        "dependency_references": len(sources.references),
        "source_aliases": len(sources.aliases),
        "embedded_dependency_references": sources.embedded,
        "checked_findings": len(evaluation.findings),
        "unresolved_source_references": len(unresolved),
        "age_composition_provenance_problems": len(evaluation.age_problems),
        "fiscal_sensitivity_aggregation_problems": len(evaluation.sensitivity_problems),
    }


def _domain_validation(composition, kind):
    maps = composition.maps.get(kind) or {}
    has_projection = composition.projection("projection_available")
    return {
        **composition.run_identity(kind),
        "state": composition.selected[kind]["state"],
        "inventory_exact": True,
        "analytical_inventory_verified": True,
        "scope_coverage_status": composition.plans[kind]["coverage"].get("status"),
        "projection_available": has_projection if kind == "demography" else None,
        "geospatial_contract_version": maps.get("contract_version"),
    }


def _checks_payload(checks):
    summary = ("status", "is_contradiction", "domains")
    return {
        "cross_domain_consistency": {
            check["check_id"]: {name: check[name] for name in check if name != "check_id"}
            for check in checks
        },
        "consistency_checks": checks,
        "checks": [
            {"check": check["check_id"], **{name: check[name] for name in summary}}
            for check in checks
        ],
    }


def _dependencies_of(closure):
    return {kind: list(dependencies.DOMAIN_CONTRACTS[kind]["dependencies"]) for kind in closure}


def validation_payload(composition):
    request, selected, plans = composition.request, composition.selected, composition.plans
    evaluation, selection = composition.evaluation, composition.selection
    kinds = {kind: plan.get("financial_scope_kind") for kind, plan in plans.items()}
    return {
        **composition.heading(),
        **composition.requested_domains(),
        **_checks_payload(evaluation.checks),
        "status": evaluation.status,
        "analytical_fingerprint": composition.fingerprint,
        "failed_domains": selection.failures,
        "failure_outcomes": selection.failure_outcomes(),
        "effective_horizon": composition.horizon,
        "scope_coverage": plans,
        "financial_scope_kinds": {kind: value for kind, value in kinds.items() if value},
        "dependency_graph": {
            "status": dependencies.validate_dependency_graph()["status"],
            "nodes": list(request.closure),
            "edges": [
                {"domain": kind, "depends_on": needed}
                for kind, needed in _dependencies_of(request.closure).items()
            ],
            "topological_order": request.order,
        },
        "domain_validation": {kind: _domain_validation(composition, kind) for kind in selected},
        "dependency_identity": {
            kind: entry["recorded_dependency_fingerprints"]
            for kind, entry in evaluation.sources.lineage.items()
        },
        "nested_internal_runs_discovery_policy": NESTED_RUNS,
        "evidence_integrity": _finding_integrity(composition),
        "source_integrity": _source_integrity(evaluation),
        "geospatial_artifacts": composition.maps,
        "spatial_scope": {
            kind: {name: plans[kind][name] for name in SCOPE_PARTS[:3]} for kind in composition.maps
        },
        "scenario_horizon": {
            "requested_to": request.target_year,
            "effective_horizon": composition.horizon,
            "demography_projection_available": composition.projection("projection_available"),
            "upstream_demography_projection_end_year": composition.projection("end_year"),
        },
        "limitations": composition.limitations,
        "limitations_by_domain": composition.limitations_by_domain,
        "unavailable_areas": composition.unavailable_areas,
        "historical_domain_validation": {
            kind: {"status": run["validation_status"], "issues_count": _issues_count(run)}
            for kind, run in selected.items()
        },
        "identity_contract": contract.IDENTITY_CONTRACT,
        "checkpoint_inventory_exact": True,
        "offline_reproduction_supported": True,
        **contract.PUBLICATION,
    }


# sources.json and evidence.json


def sources_payload(composition):
    sources = composition.evaluation.sources
    index = {name: {"type": "source", "id": source} for name, source in sources.aliases.items()}
    index |= {name: {"type": "dependency_reference", "id": name} for name in sources.references}
    return {
        **composition.heading(),
        "sources": sources.objects,
        "dependency_references": sources.references,
        "source_aliases": sources.aliases,
        "reference_index": index,
        "domain_lineage": sources.lineage,
        "geospatial_artifacts": composition.maps,
        "normalization": NORMALIZATION,
    }


def evidence_payload(composition):
    return {
        **composition.heading(),
        "status": composition.evaluation.status,
        "analytical_fingerprint": composition.fingerprint,
        "findings": composition.evaluation.findings,
        "definitions": contract.DEFINITIONS,
        "consumption_contract": contract.CONSUMPTION_CONTRACT,
        "assumptions": contract.EVIDENCE_ASSUMPTIONS,
        "limitations": composition.limitations,
        "source_registry": "sources.json",
        "validation": "validation.json",
        "framework_version": version("municipal-development-framework"),
        "publication_approval": "pending",
        "analysis_origin": "deterministic",
    }


# manifest.json and parameters.json


def _request_payload(composition):
    """The request as both files state it."""
    options = composition.request.identity()
    return {
        **composition.requested_domains(),
        "requested_to": options["to"],
        "first_year": options["first"],
        "through_year": options["through"],
        "requested_as_of": options["as_of"],
        "requested_peers": options["peers"],
        "requested_population_targets": options["population_targets"],
        "requested_snapshot": options["snapshot"],
        "planning_as_of": options["planning_as_of"],
        "requested_planning_local_inputs": options["planning_local_inputs"],
        "requested_capacity_assumptions": options["capacity_assumptions"],
        "capacity_demand_comparison": options["capacity_demand_comparison"],
        "global_requested_options": options,
        "failure_outcomes": composition.selection.failure_outcomes(),
    }


def _horizon_basis(composition):
    if composition.request.target_year is not None:
        return "requested_horizon"
    has_horizon = composition.horizon is not None
    return "upstream_projection_horizon" if has_horizon else "history_only_no_projection"


def _manifest_domain(composition, kind):
    run, plan = composition.selected[kind], composition.plans[kind]
    limitations, scope = composition.limitations_by_domain[kind], run.get("domain_scope") or {}
    return {
        **composition.run_identity(kind),
        **{name: plan.get(name, {}) for name in (*SCOPE_PARTS, "composition_scope")},
        "status": run["state"],
        "result_directory": run["checkpoint"].get("result_directory"),
        "analytical_files": run["analytical_files"],
        "analytical_files_contract": run["analytical_files_contract"],
        "execution_metadata_file": run["execution_metadata_file"],
        "dependency_fingerprints": dependencies.recorded_runs(run),
        "scope": scope,
        "upstream_source_scope": scope,
        "financial_scope_kind": plan.get("financial_scope_kind"),
        "financial_scope_kind_note": plan.get("financial_scope_kind_note"),
        "highlights": composition.evaluation.highlights[kind],
        "limitations": limitations,
        "unavailable_areas": composition.unavailable_by_domain[kind],
        "validation_summary": {
            "status": run["validation_status"],
            "issues_count": _issues_count(run),
            "limitations_count": len(limitations),
        },
    }


def _evidence_summary(findings):
    def count(status):
        return sum(finding.get("consumption_status") == status for finding in findings)

    return {
        "findings_count": len(findings),
        "usable_findings_count": sum(bool(finding.get("usable")) for finding in findings),
        **{f"{name}_findings_count": count(name) for name in NOT_VALIDATED},
        "cross_domain_findings": [
            finding["id"] for finding in findings if finding.get("domain") == "cross-domain"
        ],
        "file": "evidence.json",
    }


def manifest_payload(composition):
    request, evaluation = composition.request, composition.evaluation
    selected, sources, checks = composition.selected, evaluation.sources, evaluation.checks

    def checks_with(status):
        return [check["check_id"] for check in checks if check["status"] == status]

    return {
        **composition.heading(),
        "status": evaluation.status,
        "analytical_fingerprint": composition.fingerprint,
        "request": {
            **_request_payload(composition),
            "roles": {kind: request.role(kind) for kind in selected},
            "horizon": composition.horizon,
            "scope_coverage": composition.plans,
            "upstream_source_scope": {
                "demography_projection_available": composition.projection("projection_available"),
                "demography_projection_end_year": composition.projection("end_year"),
                "composition_effective_horizon": composition.horizon,
                "basis": _horizon_basis(composition),
            },
        },
        "dependency_graph": {
            "nodes": list(request.closure),
            "edges": _dependencies_of(request.closure),
            "topological_order": request.order,
        },
        "domains": {kind: _manifest_domain(composition, kind) for kind in selected},
        "failed_domains": composition.selection.failures,
        "failure_outcomes": composition.selection.failure_outcomes(),
        "cross_domain_consistency": {
            "checks": checks,
            "contradictions": [check["check_id"] for check in evaluation.contradictions],
            "legitimate_methodological_differences": checks_with(
                Check.METHOD_DIFFERENCE
            ),
            "limited_checks": checks_with("limited"),
        },
        "scenario_linkage": evaluation.linkage,
        "geospatial_artifacts": composition.maps,
        "evidence_summary": _evidence_summary(evaluation.findings),
        "sources_summary": {
            "source_objects": len(sources.objects),
            "dependency_references": len(sources.references),
            "source_aliases": len(sources.aliases),
            "registry_file": "sources.json",
        },
        "limitations": composition.limitations,
        "unavailable_areas": composition.unavailable_areas,
        **contract.PUBLICATION,
    }


def parameters_payload(composition):
    decisions = composition.selection.decisions
    return {
        **composition.heading(),
        "request": {**_request_payload(composition), "effective_horizon": composition.horizon},
        "scope_coverage": composition.plans,
        "domain_contracts": {
            kind: dependencies.DOMAIN_CONTRACTS[kind] for kind in composition.selected
        },
        "dependency_resolution": {
            kind: {"selection": "selected", "selected": decision["selected"]}
            for kind, decision in decisions.items()
        },
        "assumptions": contract.PARAMETER_ASSUMPTIONS,
        "limitations": composition.limitations,
        "source_registry": "sources.json",
        "execution_metadata_file": contract.EXECUTION_METADATA_FILE,
    }


# Writing


def _json_text(value):
    return json.dumps(json_ready(value), ensure_ascii=False, sort_keys=True)


def _cell(value):
    return _json_text(value) if isinstance(value, (dict, list, tuple, set)) else value


def _write_table(path, fields, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows({name: _cell(row.get(name)) for name in fields} for row in rows)


def _domain_rows(composition):
    evaluation = composition.evaluation
    return [
        composition_summary.domain_row(
            kind,
            composition.request.role(kind),
            composition.selected[kind],
            composition.plans[kind],
            evaluation.highlights[kind],
            evaluation.findings,
            composition.limitations_by_domain[kind],
            composition.unavailable_by_domain[kind],
        )
        for kind in in_order(composition.selected)
    ]


def _check_row(check):
    """The check with lists of plain items as text and the rest as JSON, also when empty."""
    listed = ("domains", "checked_years", "comparable_years")
    return {**check, **{name: ",".join(map(str, check[name])) for name in listed}}


def write_outputs(composition, identity, directory):
    """Write every analytical file into the directory of the new result."""
    evaluation, selection = composition.evaluation, composition.selection
    validation, sources = validation_payload(composition), sources_payload(composition)
    payloads = {
        "manifest.json": manifest_payload(composition),
        "sources.json": sources,
        "evidence.json": evidence_payload(composition),
        "validation.json": validation,
        "parameters.json": parameters_payload(composition),
        "run_identity.json": identity,
    }
    for name, payload in payloads.items():
        run_store.write_json(directory / name, json_ready(payload))
    checks = map(_check_row, evaluation.checks)
    tables = {
        "domain_summary.csv": (contract.DOMAIN_SUMMARY_FIELDS, _domain_rows(composition)),
        "cross_domain_consistency.csv": (contract.CONSISTENCY_FIELDS, checks),
        "scenario_linkage.csv": (LINKAGE_FIELDS, evaluation.linkage),
        "integrated_indicators.csv": (contract.INDICATOR_FIELDS, evaluation.indicators),
    }
    for name, (fields, rows) in tables.items():
        _write_table(directory / name, fields, rows)
    report = render_report(
        validation,
        sources,
        evaluation.findings,
        composition.selected,
        selection.decisions,
        evaluation.highlights,
        evaluation.checks,
        evaluation.linkage,
    )
    (directory / "report.md").write_text(report, encoding="utf-8")
