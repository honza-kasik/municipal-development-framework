"""Municipal budget and debt; `finance.py` in the package calculates them."""

from datetime import date
from pathlib import Path

from municipal_framework.domains.base import calculation
from municipal_framework.domains.finance_peers import (
    OMITTED,
    actual_peers,
    peer_coverage,
    peer_summary,
    requested_peers,
)
from municipal_framework.domains.observed_years import HistoricalDomain
from municipal_framework.evidence_policy import gate_value, set_gated
from municipal_framework.run_candidates import header_line, read_csv, read_csv_optional
from municipal_framework.run_values import as_float, as_int, run_directory
from municipal_framework.status_rules import ACCEPTED_RUN_STATES, Check

FIRST_YEAR = 2010
REVENUE_COLUMNS = ("tax_revenue_czk_nominal", "total_revenue_czk_nominal")
# Main values of the latest year: the column and the start of the identifier of its finding.
LATEST_VALUES = {
    "total_revenue_czk_nominal": "FIN-REVENUE",
    "total_expenditure_czk_nominal": "FIN-EXPENDITURE",
    "operating_balance_czk_nominal": "FIN-OPERATING-BALANCE",
    "debt_balance_czk_nominal": "FIN-DEBT",
}
SAME_YEAR_POPULATION = "same_year_year_end_closing_population"
DEPENDENCY_NOTE = (
    "Dependency-only finance is required as a fiscal baseline covering the "
    "demographic closing year; it is not a requested full historical finance analysis."
)


def _actual_rows(rows):
    """Years with the row of the actual budget, when it has some revenue."""
    for row in rows:
        year = as_int(row.get("year"))
        has_revenue = any(row.get(name) not in (None, "") for name in REVENUE_COLUMNS)
        if row.get("budget_stage") == "actual" and year is not None and has_revenue:
            yield year, row


def _revenue_is_numeric(row):
    try:
        for name in REVENUE_COLUMNS:
            if row.get(name) not in (None, ""):
                float(row[name])
    except ValueError:
        return False
    return True


def _numbers_by_year(items):
    pairs = ((as_int(year), as_float(value)) for year, value in items)
    return {year: value for year, value in pairs if year is not None and value is not None}


def _population_exposure(parameters, validation):
    """The population that values per resident are divided by, and its basis."""
    recorded = validation.get("population_exposure") or {}
    by_year = parameters.get("population_exposure_by_year")
    if isinstance(by_year, dict) and by_year:
        return _numbers_by_year(by_year.items()), SAME_YEAR_POPULATION
    if isinstance(recorded.get("by_year"), dict):
        return _numbers_by_year(recorded["by_year"].items()), SAME_YEAR_POPULATION
    entities = parameters.get("accounting_entities", []) or []
    exposure = _numbers_by_year(
        (entity.get("year"), entity.get("population_exposure")) for entity in entities
    )
    basis = "legacy_undated_exposure_compared_to_prior_year_end" if exposure else None
    return exposure, basis


class Finance(HistoricalDomain):
    kind = "finance"
    in_report = True
    result_limitations = (
        "finance:peers_descriptive_context_not_causal_controls",
    )
    findings_need_status = False
    contract = {
        "analytical_contract_version": "1.0.0",
        "dependencies": (),
        "accepted_states": ACCEPTED_RUN_STATES,
        "description": "Historical municipal budget indicators, peer comparisons and validation.",
    }
    workflow_module = "finance"
    distinct_files = frozenset({"annual.csv", "parameters.json", "validation.json"})

    def identifies(self, names, result_dir):
        """Other domains have files of the same names, so the header of the table decides.

        The table is not verified yet, so a damaged one must not stop the search for runs.
        """
        if not super().identifies(names, result_dir):
            return False
        return "budget_stage" in header_line(Path(result_dir) / "annual.csv")

    def summary(self, candidate):
        fields = ("request_first", "request_last", "price_base_year", "latest_actual_year")
        return {key: candidate.get(key) for key in fields}

    def period(self, summary):
        return summary.get("request_first"), summary.get("latest_actual_year")

    def declared_window(self, candidate):
        return as_int(candidate.get("request_first")), as_int(candidate.get("request_last"))

    def rank(self, candidate, request):
        return calculation("fiscal_scenarios")._finance_rank(candidate)

    def default_window(self):
        return FIRST_YEAR, date.today().year - 1

    def earliest_year(self, candidate):
        return FIRST_YEAR

    def observed_years(self, candidate):
        rows = read_csv_optional(candidate["result_dir"] / "annual.csv")
        return sorted({year for year, row in _actual_rows(rows) if _revenue_is_numeric(row)})

    def requested_scope(self, request):
        return {**super().requested_scope(request), "peers": requested_peers(request.options)}

    def scope(self, candidate, request):
        scope = super().scope(candidate, request)
        is_requested = request.is_requested(self.kind)
        peers = actual_peers(candidate)
        coverage = peer_coverage(scope.requested["peers"], peers, is_requested)
        scope.actual["peers"] = peers
        scope.coverage["peers"] = coverage
        if not coverage["satisfied"]:
            scope.issues.append(OMITTED)
        if "fiscal" in request.options["closure"] and "demography" in request.selected:
            required = request.selected["demography"]["closing_year"]
            years = (candidate.get("latest_actual_year"), candidate.get("request_last"))
            satisfied = all((year or -1) >= required for year in years)
            scope.dependency_minimum = {
                "required_closing_year": required,
                "required_latest_actual_year": required,
                "actual_latest_actual_year": candidate.get("latest_actual_year"),
                "purpose": "fiscal_scenario_baseline",
                "status": Check.SATISFIED if satisfied else Check.NOT_SATISFIED,
            }
        scope.notes = self._scope_notes(is_requested, complete=not scope.every_issue())
        return scope

    def _scope_notes(self, is_requested, complete):
        if is_requested:
            kind = (
                "complete_historical_finance_for_requested_scope"
                if complete
                else "limited_historical_finance_fallback"
            )
            return {"financial_scope_kind": kind}
        kind = (
            "complete_historical_finance_dependency_context"
            if complete
            else "limited_financial_baseline_for_fiscal_dependency"
        )
        return {"financial_scope_kind": kind, "financial_scope_kind_note": DEPENDENCY_NOTE}

    def mismatches(self, candidate, request):
        needed = "fiscal" in request.options["closure"] or request.is_requested(self.kind)
        if "demography" not in request.selected or not needed:
            return []
        required = request.selected["demography"]["closing_year"]
        reasons = []
        if candidate["request_last"] < required:
            reasons.append(
                f"finance requested last year {candidate['request_last']} precedes "
                f"required baseline year {required}"
            )
        if candidate["latest_actual_year"] < required:
            reasons.append(
                f"finance latest usable actual year {candidate['latest_actual_year']} "
                f"precedes required baseline year {required}"
            )
        return reasons

    def _requested_years(self, request):
        first, through = request.options.get("first"), request.options.get("through")
        first = int(first) if first is not None else FIRST_YEAR
        if "demography" in request.selected:
            last = request.selected["demography"]["closing_year"]
            if through is not None and request.is_requested(self.kind):
                last = max(last, int(through))
            return first, last
        if through is not None:
            return first, int(through)
        cache = Path(request.options["finance_cache"])
        return first, self.workflow.published_years.last_budget_year(cache)

    def calculate(self, query, district, request, runs_root):
        first, last = self._requested_years(request)
        options = request.options
        cache = Path(options["finance_cache"])
        out = run_directory(runs_root, self.kind, f"from-{first}-through-{last}")
        self.workflow.run(
            query,
            district=district,
            first=first,
            last=last,
            out=out,
            cache=cache,
            offline=False,
            refresh=bool(options.get("refresh")),
            peers=options.get("peers", "auto"),
            peer_min=options.get("peer_min"),
            peer_max=options.get("peer_max"),
        )
        return out, {"first": first, "last": last, "cache": cache}

    def load(self, candidate):
        validation = candidate.get("validation") or {}
        recorded = validation.get("population_exposure")
        exposure, basis = _population_exposure(candidate.get("parameters") or {}, validation)
        actual = dict(_actual_rows(read_csv(candidate["result_dir"] / "annual.csv")))
        return {
            "actual": actual,
            "exposure": exposure,
            "exposure_basis": basis,
            "exposure_reference_date": (
                recorded.get("reference_date") if isinstance(recorded, dict) else None
            ),
            "annual_exposure": _numbers_by_year(
                (year, row.get("population_exposure")) for year, row in actual.items()
            ),
        }

    def highlights(self, policy, candidate, data, horizon, scope, selected):
        validation = candidate.get("validation") or {}
        year = max(data["actual"], default=None)
        latest = data["actual"].get(year, {})
        highlight, statuses = {"latest_actual_year": year}, {}
        findings = {"population_exposure": None}
        findings |= {field: f"{start}-{year}" for field, start in LATEST_VALUES.items()}
        for field, finding in findings.items():
            gate = gate_value(policy, self.kind, as_float(latest.get(field)), original_id=finding)
            set_gated(highlight, statuses, f"latest_actual_{field}", gate)
        return {
            **highlight,
            "price_index": validation.get("price_index"),
            "classification": validation.get("classification"),
            "peer_comparison": peer_summary(policy, candidate, scope),
            "functional_reconciliation": validation.get("functional_reconciliation_coverage")
            or validation.get("functional_reconciliation"),
            "financial_scope_kind": scope.get("financial_scope_kind"),
            "metric_status": statuses,
        }

    def report_facts(self, highlight, scope):
        coverage, statuses = scope.get("coverage") or {}, highlight.get("metric_status") or {}
        entries = {name: statuses.get(f"latest_actual_{name}") or {} for name in LATEST_VALUES}
        peers = coverage.get("peers") or {}
        kind = scope.get("financial_scope_kind") or coverage.get("status")
        return {
            "has_values": any(
                highlight.get(f"latest_actual_{name}") is not None for name in entries
            ),
            "unusable": sorted(name for name in entries if entries[name].get("usable") is False),
            "scope_kind": str(kind) if scope else None,
            "scope_note": scope.get("financial_scope_kind_note"),
            "omitted_years": coverage.get("omitted_requested_years"),
            "missing_peers": None if peers.get("satisfied", True) else str(peers.get("status")),
        }

    def indicators(self, highlights):
        year = highlights.get("latest_actual_year")
        return [
            {
                "metric": field,
                "value": highlights.get(f"latest_actual_{field}"),
                "unit": "CZK",
                "year": year,
                "reference_file": "annual.csv",
                "original_id": f"{start}-{year}",
                "metric_status_key": f"latest_actual_{field}",
            }
            for field, start in LATEST_VALUES.items()
        ]
