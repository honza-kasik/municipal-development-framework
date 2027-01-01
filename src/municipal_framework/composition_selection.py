"""Which finished runs the composition uses, and the calculation of the missing ones."""

import json
import logging
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from municipal_framework import dependencies
from municipal_framework.composition_scope import domain_scope
from municipal_framework.domains import DOMAINS
from municipal_framework.run_values import display_path
from municipal_framework.status_rules import Check, Value

LOG = logging.getLogger(__name__)
UNREADABLE = (ValueError, KeyError, OSError, json.JSONDecodeError)
REUSED = (
    "validated reusable run matching municipality, requested horizon, requested coverage/peer "
    "scope and selected analytical dependency identities; complete requested coverage preferred, "
    "then deterministic domain ranking; shorter validated fallback retained with explicit "
    "limitation"
)
EXECUTED = (
    "standard domain workflow executed because no compatible reusable run was available; shared "
    "verified source caches reused"
)


@dataclass
class Selection:
    """The chosen runs by domain and how each of them was found."""

    selected: dict = field(default_factory=dict)
    decisions: dict = field(default_factory=dict)
    failures: dict = field(default_factory=dict)
    executed: dict = field(default_factory=dict)
    rejected: list = field(default_factory=list)
    # Runs inside other runs; they are never chosen.
    nested: list = field(default_factory=list)

    def failure_outcomes(self):
        return {
            kind: {
                "code": failure["code"],
                "reason": failure["reason"],
                "missing_dependencies": failure.get("missing_dependencies", []),
            }
            for kind, failure in sorted(self.failures.items())
        }


def mismatches(kind, candidate, request):
    """Why the run cannot answer the request; empty when it can."""
    if candidate["kind"] != kind:
        return [f"detected kind {candidate['kind']} differs from requested {kind}"]
    return DOMAINS[kind].mismatches(candidate, request)


def _is_of(candidate, arguments):
    municipality = candidate["municipality"]
    return dependencies.municipality_matches(municipality, arguments.query, arguments.district)


# Finding the runs


def _named_run(kind, path):
    """The run that the caller named, or ValueError with the reason why it cannot be used."""
    if not path.is_dir():
        raise ValueError(f"Explicit {kind} run directory does not exist: {path}")
    try:
        candidate = dependencies.validate_candidate(path)
    except UNREADABLE as error:
        raise ValueError(
            f"Explicit {kind} run is not a valid reusable dependency: {error}"
        ) from error
    if candidate["kind"] != kind:
        raise ValueError(f"Explicit {kind} override is a {candidate['kind']} run: {path}")
    return candidate


def _named_runs(request):
    named = {}
    for kind, path in request.overrides.items():
        if kind not in request.closure:
            raise ValueError(
                f"Explicit {kind} override was supplied but {kind} is not required by "
                f"requested domains {list(request.domains)}"
            )
        named[kind] = _named_run(kind, path)
    if len({candidate["municipality"]["code"] for candidate in named.values()}) > 1:
        raise ValueError("Explicit overrides belong to different municipalities")
    for kind, candidate in named.items():
        if not _is_of(candidate, request.arguments):
            raise ValueError(
                f"Explicit {kind} run belongs to another municipality: {candidate['municipality']}"
            )
    return named


def _refuse_ambiguous_name(candidates, arguments):
    """Two places with the requested name need a district before anything is calculated."""
    places = {str(run["municipality"]["code"]): run["municipality"] for run in reversed(candidates)}
    is_code = re.fullmatch(r"[0-9]{6}", str(arguments.query).strip())
    if len(places) < 2 or arguments.district is not None or is_code:
        return
    details = ", ".join(
        f"{place.get('name')} ({place.get('district')}, {place.get('code')})"
        for _code, place in sorted(places.items())[:10]
    )
    raise ValueError(
        f"Municipality {arguments.query!r} matches multiple places: {details}; "
        "specify district or code"
    )


def _refusal(run_dir, preview, error):
    message = str(error)
    for text in {str(run_dir), str(run_dir.resolve())}:
        message = message.replace(text, run_dir.as_posix())
    return {"path": display_path(run_dir), "kind": preview, "reason": message}


def _found_runs(request, named, result):
    """Finished runs of the municipality by domain, with those that the caller named."""
    directories, result.nested = dependencies.discover_run_directories(request.runs_root)
    known, found = {run["path"].resolve() for run in named.values()}, []
    for run_dir in map(Path, directories):
        if run_dir.resolve() in known:
            continue
        preview = dependencies.preview_kind(run_dir)
        if preview == "composition":
            continue
        try:
            candidate = dependencies.validate_candidate(run_dir)
        except UNREADABLE as error:
            result.rejected.append(_refusal(run_dir, preview, error))
            continue
        if _is_of(candidate, request.arguments):
            found.append(candidate)
    found.extend(named.values())
    _refuse_ambiguous_name(found, request.arguments)
    by_kind = defaultdict(list)
    for candidate in found:
        by_kind[candidate["kind"]].append(candidate)
    return by_kind


# Choosing one run for each domain


def _coverage_order(scope):
    """The more of the request a run covers, the higher; the first difference decides."""
    coverage, minimum = scope["coverage"], scope["dependency_minimum_scope"]
    missing = (
        "omitted_requested_years",
        "unsupported_requested_years",
        "issues",
        "unavailable_inputs",
    )
    return (
        coverage["status"] == Check.CONSISTENT,
        minimum.get("status") in {Check.SATISFIED, Check.NOT_APPLICABLE},
        bool((coverage.get("peers") or {}).get("satisfied", True)),
        *(-len(coverage.get(name) or []) for name in missing),
    )


class _Selector:
    """Chooses the domains one after another, because each depends on the chosen ones before."""

    def __init__(self, request, named, found, result):
        self.request, self.named, self.found, self.result = request, named, found, result
        self.answer = request.to_domains(result.selected)

    def choose(self, kind):
        needed = dependencies.DOMAIN_CONTRACTS[kind]["dependencies"]
        missing = [name for name in needed if name not in self.result.selected]
        if missing:
            reason = f"required analytical dependency unavailable: {', '.join(missing)}"
            self._fail(kind, "dependency_unavailable", reason, missing=missing)
        elif kind in self.named:
            self._use_named(kind)
        else:
            self._use_found_or_calculate(kind)

    def _fail(self, kind, code, reason, *, missing=(), diagnostic=None):
        failure = {"status": Value.UNAVAILABLE, "code": code, "reason": reason}
        if missing:
            failure["missing_dependencies"] = sorted(missing)
        decision = {
            "selection": "failed",
            "code": code,
            "reason": reason,
            "selected": None,
            "alternatives_considered": [],
        }
        if diagnostic is not None:
            decision["diagnostic"] = diagnostic
        self.result.failures[kind], self.result.decisions[kind] = failure, decision

    def _select(self, kind, candidate, selection, rule, **details):
        self.result.selected[kind] = candidate
        self.result.decisions[kind] = {
            "selection": selection,
            "selected": dependencies.candidate_summary(candidate),
            "alternatives_considered": [],
            "selection_rule": rule,
            **details,
        }

    def _prepared(self, kind, candidate, refusal):
        """The run ready for use; ValueError with the refusal when it does not fit."""
        if reasons := mismatches(kind, candidate, self.answer):
            raise ValueError(f"{refusal}: {'; '.join(reasons)}")
        return DOMAINS[kind].prepared(candidate, self.answer)

    def _use_named(self, kind):
        refusal = f"Explicit {kind} run is incompatible with dependency/horizon scope"
        rule = "explicit validated override checked for identity and compatibility"
        candidate = self._prepared(kind, self.named[kind], refusal)
        self._select(kind, candidate, "explicit", rule)

    def _use_found_or_calculate(self, kind):
        fitting, incompatible = self._sorted_out(kind)
        if not fitting and (reason := DOMAINS[kind].obstacle(self.answer)):
            raise ValueError(reason)
        if fitting:
            self._use_best(kind, fitting, incompatible)
        elif self.request.options["execute_missing"]:
            self._calculate(kind)
        else:
            self._fail_without_run(kind, incompatible)

    def _sorted_out(self, kind):
        fitting, incompatible = [], []
        for candidate in self.found.get(kind, []):
            reasons = mismatches(kind, candidate, self.answer)
            if not reasons:
                fitting.append(DOMAINS[kind].prepared(candidate, self.answer))
                continue
            incompatible.append({"fingerprint": candidate["fingerprint"], "reasons": reasons})
            self.result.rejected.append(
                {
                    "path": display_path(candidate["path"]),
                    "kind": kind,
                    "fingerprint": candidate["fingerprint"],
                    "reason": f"incompatible with composition scope: {'; '.join(reasons)}",
                }
            )
        return fitting, incompatible

    def _scope(self, kind, candidate):
        return domain_scope(kind, candidate, self.request.role(kind), self.answer)

    def _use_best(self, kind, fitting, incompatible):
        scored = [(candidate, self._scope(kind, candidate)) for candidate in fitting]

        def order(entry):
            return _coverage_order(entry[1]), DOMAINS[kind].rank(entry[0], self.answer)

        best, scope = max(scored, key=order)
        alternatives = [
            {
                "fingerprint": candidate["fingerprint"],
                "state": candidate["state"],
                "scope_coverage_status": other["coverage"]["status"],
                "selected": candidate is best,
            }
            for candidate, other in sorted(scored, key=lambda entry: str(entry[0]["fingerprint"]))
        ]
        self._select(
            kind,
            best,
            "reused",
            REUSED,
            alternatives_considered=alternatives,
            incompatible_candidates=incompatible,
        )
        issues = scope["coverage"]["issues"]
        permanent = DOMAINS[kind].permanent_issues.issuperset(issues)
        if self.request.options["execute_missing"] and issues and not permanent:
            self._try_to_cover_more(kind, scope)

    def _executed(self, kind):
        """Calculate the domain with its own workflow; the run and how it was started."""
        arguments = self.request.arguments
        out, invocation = DOMAINS[kind].calculate(
            arguments.query, arguments.district, self.answer, self.request.runs_root
        )
        candidate = dependencies.validate_candidate(out)
        if not _is_of(candidate, arguments):
            raise ValueError(f"Executed {kind} run belongs to another municipality")
        refusal = "executed run is incompatible with composition scope"
        candidate = self._prepared(kind, candidate, refusal)
        return candidate, {"out": display_path(out), "invocation": invocation}

    def _diagnostic(self, error):
        """The message without the place of the runs on this computer."""
        text, root = str(error), self.request.runs_root
        for value in {str(root), str(root.resolve())} - {"", "."}:
            text = text.replace(value, "runs")
        return text

    def _try_to_cover_more(self, kind, scope):
        """Calculate the whole requested scope and keep the found run unless this one is better."""
        LOG.info("Composing domain %s: requesting complete coverage for requested scope", kind)
        decision = self.result.decisions[kind]
        try:
            candidate, execution = self._executed(kind)
            is_better = _coverage_order(self._scope(kind, candidate)) > _coverage_order(scope)
        except Exception as error:
            decision["acquisition_attempt"] = {
                "code": "execution_failed",
                "diagnostic": self._diagnostic(error),
            }
            return
        if not is_better:
            decision["acquisition_execution"] = execution
            decision["acquisition_attempt"] = (
                "completed_run_did_not_improve_requested_scope; validated fallback retained"
            )
            return
        self.result.selected[kind], self.result.executed[kind] = candidate, execution
        decision.update(
            selection="executed",
            selected=dependencies.candidate_summary(candidate),
            execution=execution,
            acquisition_attempt="completed_requested_scope_preferred_over_partial_fallback",
        )

    def _calculate(self, kind):
        LOG.info("Composing domain %s: executing missing/incompatible run", kind)
        try:
            candidate, execution = self._executed(kind)
            self._select(kind, candidate, "executed", EXECUTED, execution=execution)
            self.result.executed[kind] = execution
        except Exception as error:
            reason = "standard domain workflow execution failed; see execution metadata"
            self._fail(kind, "execution_failed", reason, diagnostic=self._diagnostic(error))

    def _fail_without_run(self, kind, incompatible):
        mode = "offline mode" if self.request.options["offline"] else "disabled"
        reasons = sorted({reason for run in incompatible for reason in run["reasons"]})
        reason = "no validated compatible run available for requested scope"
        if reasons:
            reason += f": {'; '.join(reasons[:5])}"
        diagnostic = f"automatic dependency execution is disabled ({mode})"
        self._fail(kind, "no_compatible_run", reason, diagnostic=diagnostic)


def select_runs(request):
    """Choose a run for every required domain; calculate what is missing when it is allowed."""
    result, named = Selection(), _named_runs(request)
    selector = _Selector(request, named, _found_runs(request, named, result), result)
    for kind in request.order:
        selector.choose(kind)
    try:
        nested = dependencies.discover_run_directories(request.runs_root)[1]
    except OSError:
        nested = []
    result.nested = sorted({path.resolve() for path in [*result.nested, *nested]})
    return result
