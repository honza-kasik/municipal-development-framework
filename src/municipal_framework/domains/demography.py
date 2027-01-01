"""What demography answers to the composition: the observed population and its projection.

A run has either only the observed history, or also a projection by scenario.
"""

from datetime import date
from pathlib import Path

from municipal_framework.age_composition import build_age_composition_findings
from municipal_framework.domains import (
    demography_findings,
    demography_highlights,
    demography_runs,
)
from municipal_framework.domains.base import NOT_A_DEPENDENCY, calculation, effective_horizon
from municipal_framework.domains.observed_years import HistoricalDomain
from municipal_framework.run_candidates import read_csv, read_csv_optional, read_json
from municipal_framework.run_values import as_float, as_int, is_true, run_directory
from municipal_framework.status_rules import Check, Coverage, Value

FIRST_YEAR = 2000


def _has_projection(candidate):
    return bool(candidate.get("projection_available", True))


def _needs_projection(request):
    """Whether another domain in the composition calculates from the scenarios."""
    return bool({"fiscal", "housing-demand"} & set(request.options["closure"]))


def _own_horizon(candidate, request):
    """The last projected year that the request uses."""
    return effective_horizon({"demography": candidate}, request.requested_to)


def _endpoint_coverage(candidate, horizon):
    """Which scenarios have a value in the target year."""
    if not _has_projection(candidate):
        return {
            "projection_available": False,
            "projection_status": "history_only",
            "effective_horizon": None,
            "scenarios": {},
            "missing_scenarios": [],
        }
    scenarios, endpoints = set(), {}
    for row in read_csv_optional(candidate["result_dir"] / "projection.csv"):
        if not (scenario := row.get("scenario")):
            continue
        scenarios.add(scenario)
        if as_int(str(row.get("reference_date") or "")[:4]) == horizon:
            endpoints[scenario] = {
                "value": as_float(row.get("closing_population")),
                "status": row.get("status") or Value.CONDITIONAL_SCENARIO,
            }
    missing = sorted(scenarios - set(endpoints))
    return {
        "projection_available": True,
        "projection_status": "incomplete_at_effective_horizon" if missing else Coverage.AVAILABLE,
        "upstream_projection_end_year": candidate.get("end_year"),
        "effective_horizon": horizon,
        "scenarios": endpoints,
        "missing_scenarios": missing,
    }


def _observed(rows):
    """Population by year, and the years in which the series is not comparable."""
    annual, breaks = {}, {"territorial": set(), "census": set()}
    for row in rows:
        year, population = as_int(row.get("year")), as_float(row.get("population"))
        if year is None:
            continue
        broken = {name: is_true(row.get(f"{name}_break")) for name in breaks}
        if population is not None:
            annual[year] = {
                "population": population,
                "territorial_break": broken["territorial"],
                "census_break": broken["census"],
                "rate_population": as_float(row.get("rate_population")),
                "denominator_basis": row.get("denominator_basis"),
            }
        for name in breaks:
            if broken[name]:
                breaks[name].add(year)
    return annual, {name: sorted(years) for name, years in breaks.items()}


def _projected(rows):
    """Population by scenario and year, and the names of all scenarios."""
    projection, scenarios = {}, set()
    for row in rows:
        scenario, reference = row.get("scenario"), str(row.get("reference_date") or "")
        year = as_int(reference[:4])
        if not scenario or year is None:
            continue
        scenarios.add(scenario)
        opening = as_float(row.get("opening_population"))
        closing = as_float(row.get("closing_population"))
        if opening is not None and closing is not None:
            projection[(scenario, year)] = {
                "opening_population": opening,
                "closing_population": closing,
                "reference_date": reference,
                "status": row.get("status"),
            }
    return projection, sorted(scenarios)


def _read_json_optional(path):
    try:
        return read_json(path)
    except (OSError, ValueError):
        return None


def _verified_sources(candidate, folder):
    recorded = (candidate.get("sources") or {}).get("verified_objects")
    if recorded:
        return recorded
    return (_read_json_optional(folder / "sources.json") or {}).get("verified_objects") or {}


class Demography(HistoricalDomain):
    kind = "demography"
    in_report = True
    findings_need_status = False
    contract = demography_runs.CONTRACT
    workflow_module = "demography"
    distinct_files = demography_runs.PROJECTION_FILES

    # The finished run

    def identifies(self, names, result_dir):
        return demography_runs.identifies(names, result_dir)

    def validate(self, run_dir, checkpoint, result_dir, files):
        return demography_runs.validate(run_dir, checkpoint, result_dir, files)

    def summary(self, candidate):
        fields = ("request_first", "request_last", "opening_year", "closing_year", "end_year")
        return {
            "projection_available": _has_projection(candidate),
            **{name: candidate.get(name) for name in fields},
            "observed_years": sorted(candidate.get("observed_years") or []),
        }

    def period(self, summary):
        return summary.get("opening_year"), summary.get("end_year")

    def declared_window(self, candidate):
        return demography_runs.requested_years(candidate)

    def rank(self, candidate, request):
        return calculation("fiscal_scenarios")._demography_rank(candidate, request.requested_to)

    def default_window(self):
        return FIRST_YEAR, date.today().year - 1

    def earliest_year(self, candidate):
        return FIRST_YEAR

    def observed_years(self, candidate):
        observed = candidate.get("observed_years")
        if observed is not None:
            return sorted(int(year) for year in observed)
        return demography_runs.years_with_population(candidate["result_dir"])

    # The run against the request

    def requested_scope(self, request):
        return {**super().requested_scope(request), "projection_horizon": request.requested_to}

    def scope(self, candidate, request):
        scope = super().scope(candidate, request)
        horizon = _own_horizon(candidate, request)
        endpoints = _endpoint_coverage(candidate, horizon)
        available, end_year = _has_projection(candidate), candidate.get("end_year")
        requested_to = request.requested_to
        scope.requested["projection_required"] = requested_to is not None or _needs_projection(
            request
        )
        scope.actual.update(
            projection_available=available,
            upstream_projection_end_year=end_year,
            projection_endpoint_coverage=endpoints,
        )
        if requested_to is not None and not available:
            scope.issues.append("requested_projection_horizon_unavailable_history_only")
        if missing := endpoints["missing_scenarios"]:
            scope.issues.append("missing_requested_projection_scenario_endpoints")
            scope.actual["unavailable_fields"] = {"projection_scenarios": missing}
        scope.dependency_minimum = self._dependency_minimum(candidate, request)
        if requested_to is not None:
            basis = "requested_horizon"
        else:
            basis = (
                "upstream_projection_horizon"
                if available
                else "history_only_no_projection_requested"
            )
        scope.composition = {
            "requested_to": requested_to,
            "effective_horizon": horizon,
            "projection_available": available,
            "upstream_projection_end_year": end_year,
            "scope_basis": basis,
        }
        return scope

    def _dependency_minimum(self, candidate, request):
        """What the domains calculated from the population need from this run."""
        available, end_year = _has_projection(candidate), candidate.get("end_year")
        target = request.requested_to
        if _needs_projection(request):
            enough = available and end_year is not None and (target is None or end_year >= target)
            return {
                "required_projection_available": True,
                "required_effective_horizon": end_year if target is None else int(target),
                "actual_projection_available": available,
                "purpose": "scenario_projection_dependency",
                "status": Check.SATISFIED if enough else Check.NOT_SATISFIED,
            }
        if "housing" in request.options["closure"]:
            opening = candidate.get("opening_year")
            return {
                "required_observation_through": opening,
                "purpose": "historical_housing_population_overlap",
                "status": Check.NOT_SATISFIED if opening is None else Check.SATISFIED,
            }
        return dict(NOT_A_DEPENDENCY)

    def mismatches(self, candidate, request):
        target = request.requested_to
        if _has_projection(candidate):
            if target is not None and candidate["end_year"] < target:
                return [
                    f"demography projection ends in {candidate['end_year']}, "
                    f"before requested horizon {target}"
                ]
            return []
        reasons = []
        if _needs_projection(request):
            reasons.append(
                "history-only demography lacks the cohort projection required by "
                "fiscal/housing-demand dependencies"
            )
        if target is not None:
            reasons.append(
                f"history-only demography cannot satisfy requested projection horizon {target}"
            )
        return reasons

    def obstacle(self, request):
        if request.requested_to is not None or not _needs_projection(request):
            return None
        return (
            "Scenario-dependent composition (fiscal/housing-demand) requires --to YEAR "
            "when no validated demography projection run is available; history-only "
            "demography is not sufficient. Provide --to YEAR or acquire a projection "
            "run with municipal-framework demography <municipality> --to YEAR first."
        )

    def calculate(self, query, district, request, runs_root):
        window = super().requested_scope(request)["observation_window"]
        horizon, cache = request.requested_to, Path(request.options["demography_cache"])
        first, last = int(window["first"]), request.options.get("through")
        if last is None:
            last = self.workflow.published_years.last_demographic_year(cache)
        last = int(last)
        suffix = f"from-{first}-through-{last}-to-{horizon or 'history'}"
        out = run_directory(runs_root, self.kind, suffix)
        used = {"first": first, "last": last, "horizon": horizon, "cache": cache}
        refresh = bool(request.options.get("refresh"))
        self.workflow.run(query, district=district, **used, out=out, offline=False, refresh=refresh)
        return out, used

    # The content

    def load(self, candidate):
        folder, opening = candidate["result_dir"], candidate.get("opening_year")
        annual, breaks = _observed(read_csv(folder / "annual.csv"))
        projection, scenarios = _projected(read_csv_optional(folder / "projection.csv"))
        available = _has_projection(candidate)
        observed = [year for year in sorted(annual) if opening is None or year <= opening]
        return {
            "annual": annual,
            "projection": projection,
            "scenarios": scenarios if available else [],
            "opening_year": opening,
            "end_year": candidate.get("end_year"),
            "projection_available": available,
            "request_first": candidate.get("request_first"),
            "request_last": candidate.get("request_last"),
            "breaks": breaks,
            "observed_years": observed,
        }

    def highlights(self, policy, candidate, data, horizon, scope, selected):
        window = scope.get("requested_scope", {}).get("observation_window", {})
        return demography_highlights.highlights(policy, data, horizon, window)

    def scenario_columns(self, policy, candidate, data, horizon, selected):
        return demography_highlights.scenario_columns(policy, data, horizon)

    def findings(self, candidate, findings, horizon, default_source_ids):
        """Add the age composition, which the run has only as a table."""
        if candidate.get("result_dir") is None:
            return findings
        folder = Path(candidate["result_dir"])
        if not (groups := read_csv_optional(folder / "projection_groups.csv")):
            return findings
        return [
            *findings,
            *build_age_composition_findings(
                groups,
                projection_rows=read_csv_optional(folder / "projection.csv"),
                municipality_code=(candidate.get("municipality") or {}).get("code"),
                effective_horizon=horizon,
                verified_sources=_verified_sources(candidate, folder),
                scenario_parameters=_read_json_optional(folder / "scenario_parameters.json"),
            ),
        ]

    def complete_finding(self, finding, candidate):
        demography_findings.complete(self.kind, finding)

    def is_beyond_horizon(self, finding):
        kind = str(finding.get("kind") or "").casefold()
        return finding.get("scenario") is not None and "conditional" in kind

    def indicators(self, highlights):
        return demography_highlights.indicators(highlights)
