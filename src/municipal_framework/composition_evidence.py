"""Collects the findings of the selected runs and decides which of them can be used."""

import re
from collections import Counter
from dataclasses import dataclass, field

from municipal_framework import status_rules
from municipal_framework.composition_sources import in_order
from municipal_framework.domains import DOMAINS
from municipal_framework.status_rules import Consumption

SOURCE_FIELDS = (
    "source_id",
    "source_ids",
    "direct_source_ids",
    "opening_source_ids",
    "closing_source_ids",
    "denominator_source_ids",
    "selection_source_ids",
    "demography_dependency_ids",
)
USAGE_SCOPES = {
    Consumption.REJECTED: "none_not_usable",
    Consumption.UNAVAILABLE: "none_not_usable",
    Consumption.CONDITIONAL: "conditional_scenario_assumptions_only_not_observed_statistic",
    Consumption.BOUNDED: "bounded_conditional_not_exact",
    Consumption.CONTEXTUAL: "contextual_context_only",
    Consumption.LIMITED: "validated_with_documented_limitations",
}
CONDITIONAL_KINDS = {"conditional_scenario", "conditional_assumption", "modelled"}


@dataclass
class Evidence:
    findings: list = field(default_factory=list)
    unresolved: list = field(default_factory=list)
    duplicates: list = field(default_factory=list)
    # How many findings of each domain have each consumption status.
    counts: dict = field(default_factory=dict)


def usage_scope(consumption):
    """What a finding with the status can be used for."""
    return USAGE_SCOPES.get(consumption, "observed_or_calculated_evidence")


def _stated_statuses(finding):
    """The statuses that the finding has, by the field that states them."""
    fields = {name: finding.get(name) for name in ("status", "numeric_status")}
    return {
        name: value for name, value in fields.items() if value is not None and str(value).strip()
    }


def classify(domain, finding, state):
    """The consumption status of a finding and the problem with its own status, if any."""
    if state == "validation_failed":
        return Consumption.REJECTED, "validation_failed"
    stated, consumptions = _stated_statuses(finding), []
    for name, value in stated.items():
        known = status_rules.VALUE_STATUSES.get(str(value).strip().casefold())
        if known is None:
            return Consumption.UNAVAILABLE, f"unrecognized_{name}:{value}"
        if not status_rules.is_usable(known.consumption):
            return known.consumption, None
        consumptions.append(known.consumption)
    if "status" not in stated and domain.findings_need_status:
        return Consumption.UNAVAILABLE, "missing_contract_evidence_status"
    consumption = consumptions[0] if consumptions else Consumption.VALIDATED
    kind = str(finding.get("kind") or "").strip().casefold()
    conditional = kind in CONDITIONAL_KINDS or "conditional" in kind
    if conditional and consumption != Consumption.BOUNDED:
        return Consumption.CONDITIONAL, None
    if consumption == Consumption.VALIDATED and "context" in kind:
        return Consumption.CONTEXTUAL, None
    return consumption, None


def _source_names(finding):
    """The names of sources that the finding gives in any of its fields."""
    names = set()
    for column in SOURCE_FIELDS:
        value = finding.get(column)
        items = re.split(r"[;,]", value) if isinstance(value, str) else value
        if isinstance(items, list):
            names |= {item.strip() for item in items if isinstance(item, str) and item.strip()}
    return sorted(names)


def _refused_row(status):
    """Why the table row behind a finding cannot be used, with the problem of its status."""
    if not status:
        return None, None
    consumption, _display, problem = status_rules.classify_metric(
        status, default_consumption=Consumption.LIMITED
    )
    if not problem and status_rules.is_usable(consumption):
        return None, None
    refused = {
        "source_row_status": status,
        "consumption_status": consumption if consumption == Consumption.REJECTED
        else Consumption.UNAVAILABLE,
        "reason": "source_csv_row_status_not_usable",
    }
    return refused, problem


class _DomainEvidence:
    """Adds what the composition knows to the findings of one domain."""

    def __init__(self, kind, selected, sources, horizon):
        self.kind, self.domain, self.run = kind, DOMAINS[kind], selected[kind]
        self.state = self.run.get("validation_status") or self.run.get("state")
        self.references = sources.references
        self.chain = sources.lineage[kind]["complete_source_dependency_chain"]
        self.names = dict(sources.by_domain.get(kind, {}))
        for entry in self.chain:
            self.names.update(sources.by_domain.get(entry["domain"], {}))
        self.exclusion = self.domain.exclusion(self.run, selected, horizon)
        self.row_status = self.domain.source_row_status(self.run)
        found = (self.run.get("evidence") or {}).get("findings")
        self.findings = self.domain.findings(
            self.run,
            list(found) if isinstance(found, list) else [],
            horizon,
            sorted(self.references),
        )

    def _resolved(self, names):
        """The kept names of the sources, the replaced input runs and the unknown names."""
        resolved, embedded, unknown = set(), [], []
        for name in names:
            selected_run = self.references.get(name, {}).get("resolved_to")
            if name in self.names:
                resolved.add(self.names[name])
            elif name not in self.references:
                unknown.append(name)
            else:
                resolved.add(selected_run or name)
                embedded += [name] if selected_run else []
        return sorted(resolved), embedded, unknown

    def _usability(self, finding):
        """The consumption status with everything that explains it."""
        consumption, problem = classify(self.domain, finding, self.state)
        explanation = {}
        refused, row_problem = _refused_row(self.row_status(finding))
        if refused:
            explanation["source_row_status_gate"] = refused
            problem = row_problem
            if consumption != Consumption.REJECTED:
                consumption = refused["consumption_status"]
        if excluded := self.exclusion(finding):
            consumption, problem = Consumption.UNAVAILABLE, None
            explanation["composition_scope_status"], explanation["scope_exclusion_reason"] = (
                excluded
            )
        if problem:
            explanation["classification_error"] = problem
        return consumption, explanation

    def complete(self, finding, original_id):
        """The finding as the composition publishes it, and its unknown source names."""
        names = _source_names(finding)
        resolved, embedded, unknown = self._resolved(names)
        consumption, explanation = self._usability(finding)
        usable = status_rules.is_usable(consumption)
        output = {**finding, "source_ids": resolved}
        self.domain.complete_finding(output, self.run)
        output |= {
            **explanation,
            "id": f"{self.kind}:{original_id}",
            "original_id": original_id,
            "domain": self.kind,
            "original_status": finding.get("status"),
            "domain_validation_status": self.state,
            "consumption_status": consumption,
            "usable": usable,
            "usage_scope": usage_scope(consumption),
            "original_source_ids": names,
            "resolved_source_ids": resolved,
            "source_run_fingerprint": self.run["fingerprint"],
            "source_lineage_domains": [
                {name: entry[name] for name in ("domain", "analytical_fingerprint")}
                for entry in self.chain
            ],
        }
        if embedded:
            output["embedded_dependency_references"] = embedded
        if not usable:
            output["value"] = None
        return output, unknown


def assemble_evidence(selected, sources, horizon=None):
    """The findings of all selected runs under names that are unique in the composition."""
    evidence, seen = Evidence(), set()
    for kind in in_order(selected):
        own, counts = _DomainEvidence(kind, selected, sources, horizon), Counter()
        for number, finding in enumerate(own.findings, start=1):
            if not isinstance(finding, dict):
                continue
            original_id = finding.get("id") or f"unnamed-{number}"
            name = f"{kind}:{original_id}"
            if name in seen:
                evidence.duplicates.append(name)
                continue
            seen.add(name)
            output, unknown = own.complete(finding, original_id)
            evidence.unresolved += [
                {"evidence_id": name, "source_id": source} for source in unknown
            ]
            evidence.findings.append(output)
            counts[output["consumption_status"]] += 1
        evidence.counts[kind] = dict(counts)
    return evidence
