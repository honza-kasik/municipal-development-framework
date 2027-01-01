"""Whether the selected runs agree and which of their values the composition may use."""

from dataclasses import dataclass, field

from municipal_framework import status_rules
from municipal_framework.composition_checks import run_checks
from municipal_framework.composition_checks.base import Inputs, check
from municipal_framework.composition_checks.withheld import withhold_details
from municipal_framework.composition_evidence import assemble_evidence, usage_scope
from municipal_framework.composition_findings import cross_domain_findings
from municipal_framework.composition_scenarios import link_scenarios
from municipal_framework.composition_scope import overall_status
from municipal_framework.composition_sources import assemble_sources, in_order
from municipal_framework.composition_summary import integrated_indicators
from municipal_framework.domains import DOMAINS, demography_findings
from municipal_framework.evidence_policy import build_policy
from municipal_framework.fiscal_sensitivity import fiscal_sensitivity_integrity_problems
from municipal_framework.status_rules import Consumption, RunState, Value

LIMITING = frozenset({"limited", "legitimate_methodological_difference"})
WITHOUT_LIMITS = frozenset(
    {Consumption.VALIDATED, Consumption.CONDITIONAL, Consumption.CONTEXTUAL}
)


@dataclass
class Evaluation:
    """Everything known about the results after they were compared."""

    data: dict
    sources: object
    evidence: object
    policy: dict
    checks: list
    age_problems: list
    sensitivity_problems: list
    linkage: list = field(default_factory=list)
    highlights: dict = field(default_factory=dict)
    indicators: list = field(default_factory=list)
    status: str = ""

    @property
    def findings(self):
        return self.evidence.findings

    @property
    def contradictions(self):
        return [item for item in self.checks if item["is_contradiction"]]

    @property
    def is_broken(self):
        """Whether the runs contradict each other or a finding cannot be traced."""
        return bool(
            self.contradictions
            or self.evidence.unresolved
            or self.evidence.duplicates
            or self.age_problems
            or self.sensitivity_problems
            or any(
                finding.get("domain_validation_status") == RunState.VALIDATION_FAILED
                for finding in self.findings
            )
        )


def _load(selected, horizon):
    data = {
        kind: domain.load(selected[kind]) for kind, domain in DOMAINS.items() if kind in selected
    }
    if horizon is None:
        return data
    return {kind: DOMAINS[kind].clip(tables, horizon) for kind, tables in data.items()}


def _state_scope(checks, plans, status):
    """Say in the checks what the runs do not cover."""
    issues = {kind: plan["coverage"].get("issues") or [] for kind, plan in sorted(plans.items())}
    for item in checks:
        if item["check_id"] == "domain_scope_completeness":
            item["status"] = Value.LIMITED if status == Value.LIMITED else item["status"]
            item["detail"].update(scope_coverage_status=status, coverage_issues_by_domain=issues)
    kinds = {kind: plan.get("financial_scope_kind") for kind, plan in plans.items()}
    checks.append(
        check(
            "domain_scope_coverage",
            sorted(plans),
            "requested observation windows, peer/as-of/population-target/horizon options and "
            "dependency minimum scope versus actual usable coverage",
            status,
            policy=(
                "explicit semantic options and effective requested windows are honored; "
                "shorter validated fallbacks and domain-specific earliest-regime limits are "
                "reported as explicit coverage limitations, never as full scope or contradictions"
            ),
            detail={
                "domains": plans,
                "financial_scope_kinds": {kind: value for kind, value in kinds.items() if value},
            },
        )
    )


def _state_unclassified(checks, selected, policy):
    if policy["unclassified"]:
        checks.append(
            check(
                "evidence_status_classification",
                sorted(selected),
                "contract-aware classification of upstream evidence statuses",
                "limited",
                policy=(
                    "recognized upstream statuses are mapped contract-aware; unrecognized "
                    "statuses fail closed as unavailable with values cleared"
                ),
                detail={"unclassified": policy["unclassified"]},
            )
        )


def _repeated(findings):
    seen, repeated = set(), set()
    for finding in findings:
        (repeated if finding.get("id") in seen else seen).add(finding.get("id"))
    return sorted(repeated)


def _link(evaluation, selected, horizon):
    """Link the scenarios and state what follows from several domains together."""
    data, policy, sources = evaluation.data, evaluation.policy, evaluation.sources
    evaluation.linkage = link_scenarios(selected, data, policy, horizon)
    findings = cross_domain_findings(selected, evaluation.checks, evaluation.linkage, sources)
    evaluation.evidence.unresolved.extend(
        {"evidence_id": finding["id"], "source_id": name}
        for finding in findings
        for name in finding.get("source_ids", [])
        if name not in sources.objects and name not in sources.references
    )
    return findings


def _add_linked_findings(evaluation, selected, horizon):
    evaluation.policy["terminal"] = evaluation.is_broken
    findings = _link(evaluation, selected, horizon)
    evaluation.evidence.duplicates.extend(_repeated([*evaluation.findings, *findings]))
    if evaluation.is_broken and not evaluation.policy["terminal"]:
        # The new findings cannot be traced, so the values they were made from are refused too.
        evaluation.policy["terminal"] = True
        findings = _link(evaluation, selected, horizon)
    evaluation.findings.extend(findings)


def _refuse(finding):
    finding.update(
        prior_consumption_status=finding.get("consumption_status"),
        status=Value.REJECTED,
        consumption_status=Consumption.REJECTED,
        usable=False,
        usage_scope=usage_scope(Consumption.REJECTED),
        value=None,
        rejection_reason="composition_validation_failed",
    )
    if finding.get("domain") == "cross-domain" and isinstance(finding.get("fields"), dict):
        finding.update(fields=dict.fromkeys(finding["fields"]), diagnostic_only=True)


def _withhold(evaluation):
    """No refused value may stay in the findings; after a failure none may stay at all."""
    for finding in evaluation.findings:
        if not status_rules.is_usable(finding.get("consumption_status")):
            finding.update(usable=False, value=None)
    if evaluation.is_broken:
        for finding in evaluation.findings:
            _refuse(finding)
        for item in evaluation.checks:
            withhold_details(item)


def _status(evaluation, selection, scope_status):
    if evaluation.is_broken:
        return RunState.VALIDATION_FAILED
    if selection.failures:
        return RunState.PARTIAL_FAILURE
    has_limits = (
        scope_status == Value.LIMITED
        or evaluation.policy["unclassified"]
        or any(run.get("state") != RunState.COMPLETE for run in selection.selected.values())
        or any(item["status"] in LIMITING for item in evaluation.checks)
        or any(
            finding.get("consumption_status") not in WITHOUT_LIMITS
            for finding in evaluation.findings
        )
    )
    return RunState.COMPLETE_WITH_LIMITATIONS if has_limits else RunState.COMPLETE


def evaluate(request, selection, plans, horizon):
    """Load the results, compare them and settle what can be used.

    One policy decides about every value, so the evidence, the main values, the linked scenarios,
    the indicators and the report cannot disagree.
    """
    selected, options = selection.selected, request.options
    data, sources = _load(selected, horizon), assemble_sources(selected)
    evidence = assemble_evidence(selected, sources, horizon)
    policy = build_policy(evidence.findings)
    checks = run_checks(
        Inputs(
            selected,
            data,
            request.target_year,
            request.closure,
            request.domains,
            selection.failures,
            options,
            policy,
        )
    )
    scope_status = overall_status(plans, selection)
    _state_scope(checks, plans, scope_status)
    _state_unclassified(checks, selected, policy)
    evaluation = Evaluation(
        data,
        sources,
        evidence,
        policy,
        checks,
        demography_findings.integrity_problems(evidence.findings, sources.objects),
        fiscal_sensitivity_integrity_problems(evidence.findings),
    )
    _add_linked_findings(evaluation, selected, horizon)
    _withhold(evaluation)
    evaluation.status = _status(evaluation, selection, scope_status)
    evaluation.highlights = {
        kind: DOMAINS[kind].highlights(
            policy, selected[kind], data[kind], horizon, plans.get(kind, {}), selected
        )
        for kind in in_order(selected)
    }
    evaluation.indicators = integrated_indicators(
        selected, evaluation.highlights, evidence.findings
    )
    policy["unclassified"].extend(status_rules.unrecognized(evaluation.indicators))
    if policy["unclassified"] and evaluation.status == RunState.COMPLETE:
        evaluation.status = RunState.COMPLETE_WITH_LIMITATIONS
    return evaluation
