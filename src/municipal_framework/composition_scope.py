"""How much of the request each selected run covers."""

import copy

from municipal_framework.composition_sources import in_order
from municipal_framework.domains import DOMAINS
from municipal_framework.status_rules import Check, Value


def domain_scope(kind, candidate, role, request):
    """The requested and the actual scope of one run and whether they agree."""
    domain = DOMAINS[kind]
    first, through = domain.declared_window(candidate)
    answer = domain.scope(candidate, request)
    issues, actual = answer.every_issue(), answer.actual
    if missing := answer.coverage.get("omitted_requested_years"):
        actual.setdefault("unavailable_fields", {})["requested_observation_years"] = missing
    scope = {
        "domain": kind,
        "role": role,
        "declared_run_window": {"first": first, "through": through},
        "actual_years": answer.actual_years,
        "requested_scope": answer.requested,
        "actual_scope": actual,
        "dependency_minimum_scope": answer.dependency_minimum,
        "coverage": {
            **answer.coverage,
            "issues": issues,
            "status": Value.LIMITED if issues else Check.CONSISTENT,
        },
    }
    if answer.composition is not None:
        scope["composition_scope"] = answer.composition
    return {**scope, **answer.notes}


def _unavailable_scope(kind, failure, role, request):
    return {
        "domain": kind,
        "role": role,
        "status": Value.UNAVAILABLE,
        "requested_scope": copy.deepcopy(DOMAINS[kind].requested_scope(request)),
        "actual_scope": {},
        "dependency_minimum_scope": {},
        "coverage": {
            "status": Value.UNAVAILABLE,
            "issues": [failure["code"]],
            "failure_code": failure["code"],
            "failure_reason": failure["reason"],
            "omitted_requested_years": [],
            "unsupported_requested_years": [],
        },
    }


def scope_plans(request, selection):
    """The scope of every selected and every failed domain."""
    selected, failures, plans = selection.selected, selection.failures, {}
    answer = request.to_domains(selected)
    for kind in in_order({**selected, **failures}):
        role = request.role(kind)
        if kind in selected:
            plans[kind] = domain_scope(kind, selected[kind], role, answer)
        else:
            plans[kind] = _unavailable_scope(kind, failures[kind], role, answer)
    return plans


def overall_status(plans, selection):
    if selection.failures:
        return "unavailable"
    limited = any(plan["coverage"]["status"] == Value.LIMITED for plan in plans.values())
    return "limited" if limited else Check.CONSISTENT
