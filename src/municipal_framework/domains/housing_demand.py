"""Housing demand by scenario; `housing_demand.py` in the package calculates it."""

import copy
from pathlib import Path

from municipal_framework.domains import demand_highlights
from municipal_framework.domains.demand_assumptions import assumptions_match, requested_assumptions
from municipal_framework.domains.scenarios import ScenarioDomain, is_usable_row
from municipal_framework.run_candidates import read_csv, read_csv_optional
from municipal_framework.run_values import as_float, as_int, display_path, is_close, run_directory

# Every run from before the household pace came from censuses has this file.
RETIRED_FILE = "migration_turnover.csv"


def _present_endpoints(candidate, horizon, longer):
    """Scenarios of the baseline variant with a usable value in the target year."""
    folder, variant = candidate["result_dir"], demand_highlights.baseline_variant(candidate)

    def usable(name, year_column):
        return [
            row
            for row in read_csv_optional(folder / name)
            if demand_highlights.is_variant(row, variant)
            and as_int(row.get(year_column)) == horizon
            and is_usable_row(row)
        ]

    present = {row.get("scenario_id") for row in usable("horizon_summary.csv", "horizon_year")}
    if longer:
        rows = usable("annual.csv", "year")
        present |= {demand_highlights.scenario_id(row, variant) for row in rows}
    return sorted(str(scenario) for scenario in present if scenario)


def _population_by_scenario(rows):
    """Population by scenario and year; rows that disagree about it are listed apart."""
    population, conflicts = {}, []
    for row in rows:
        scenario, year = row.get("demographic_scenario"), as_int(row.get("year"))
        value = as_float(row.get("population"))
        if row.get("status") != "conditional_scenario" or None in (scenario, year, value):
            continue
        first = population.setdefault((scenario, year), value)
        if not is_close(first, value):
            conflict = {"scenario": scenario, "year": year, "first": first, "conflicting": value}
            conflicts.append(conflict)
        else:
            population[(scenario, year)] = value
    return population, conflicts


class HousingDemand(ScenarioDomain):
    kind = "housing-demand"
    in_report = True
    result_limitations = (
        "conditional_housing_requirements_not_market_demand_financial_feasibility_or_legal_capacity",
    )
    contract = {
        "analytical_contract_version": "1.0.0",
        "dependencies": ("demography", "housing"),
        "accepted_states": {"complete", "complete_with_limitations"},
        "description": (
            "Conditional household, occupied-dwelling and construction requirement scenarios."
        ),
    }
    workflow_module = "housing_demand"
    distinct_files = frozenset({"demand_scenarios_annual.csv", "baseline_stock.csv"})
    needed_runs = "demography and housing"
    last_year_key = last_year_column = "horizon_year"
    last_year_label = "horizon"
    tables_by_year = ("population",)
    summaries_by_scenario = ("horizon_by_id",)

    def validate(self, run_dir, checkpoint, result_dir, files):
        if RETIRED_FILE in files:
            raise ValueError(
                "Housing-demand run comes from an older version with other assumptions; calculate "
                "it, the capacity that compares with it and their composition again: "
                f"{display_path(run_dir)}"
            )
        candidate = self.checked_run(run_dir, checkpoint, result_dir, files)
        parameters = candidate["parameters"]
        try:
            opening, horizon = int(parameters["opening_year"]), int(parameters["horizon_year"])
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(
                f"Housing-demand run lacks supported horizon/contract fields: {run_dir}"
            ) from error
        if opening >= horizon:
            raise ValueError(f"Housing-demand run has invalid opening/horizon years: {run_dir}")
        candidate.update(
            opening_year=opening,
            horizon_year=horizon,
            requested_to=parameters.get("requested_to"),
            horizon_clipped=bool(parameters.get("horizon_clipped")),
        )
        return candidate

    def recorded_dependencies(self, parameters):
        recorded = {}
        for name, item in (parameters.get("dependencies") or {}).items():
            fingerprint = item.get("fingerprint") if isinstance(item, dict) else item
            if fingerprint:
                recorded[name] = fingerprint
        return recorded

    def summary(self, candidate):
        keys = ("opening_year", "horizon_year", "requested_to", "horizon_clipped")
        return {key: candidate.get(key) for key in keys}

    def period(self, summary):
        return summary.get("opening_year"), summary.get("horizon_year")

    def requested_scope(self, request):
        return {
            **super().requested_scope(request),
            "population_targets": request.options.get("normalized_population_targets"),
            "assumptions": copy.deepcopy(request.options.get("assumptions") or {}),
        }

    def scope(self, candidate, request):
        scope = super().scope(candidate, request)
        parameters, horizon = candidate.get("parameters") or {}, request.effective_horizon
        scope.requested["population_targets"] = requested_assumptions(request.options)[1]
        for name in ("population_targets", "normalized_assumptions"):
            scope.actual[name] = parameters.get(name)
        present = []
        if candidate.get("result_dir") is not None:
            longer = scope.actual["clipped_to_requested_horizon"]
            present = _present_endpoints(candidate, horizon, longer)
            scope.actual["present_housing_demand_endpoints"] = present
        if horizon is not None and not present:
            scope.issues.append("missing_or_unavailable_requested_housing_demand_endpoints")
        if not assumptions_match(parameters, request.options):
            scope.issues.append("requested_assumptions_or_population_targets_differ")
        return scope

    def mismatches(self, candidate, request):
        reasons = super().mismatches(candidate, request)
        available = all(name in request.selected for name in self.contract["dependencies"])
        parameters = candidate.get("parameters") or {}
        if available and not assumptions_match(parameters, request.options):
            reasons.append(
                "housing-demand assumptions or population targets differ from requested options"
            )
        return reasons

    def opening_mismatches(self, candidate, demography):
        opening, expected = candidate["opening_year"], demography["opening_year"]
        if opening == expected:
            return []
        return [
            f"housing-demand opening year {opening} differs from "
            f"demography opening year {expected}"
        ]

    def calculate(self, query, district, request, runs_root):
        paths = {name: request.selected[name]["path"] for name in self.contract["dependencies"]}
        assumptions = request.options.get("assumptions")
        targets = request.options.get("population_targets")
        out = run_directory(runs_root, self.kind, f"to-{request.requested_to or 'full'}")
        self.workflow.run(
            query,
            district=district,
            runs_root=Path(runs_root),
            out=out,
            to=request.requested_to,
            assumptions=assumptions,
            population_targets=targets,
            offline=False,
            **{f"{name}_run": path for name, path in paths.items()},
        )
        return out, {
            "to": request.requested_to,
            "assumptions": copy.deepcopy(assumptions or {}),
            "population_targets": targets,
            "dependencies": {name: display_path(path) for name, path in paths.items()},
        }

    def load(self, candidate):
        annual = read_csv(candidate["result_dir"] / "demand_scenarios_annual.csv")
        horizon = read_csv(candidate["result_dir"] / "horizon_summary.csv")
        population, conflicts = _population_by_scenario(annual)
        return {
            "annual": annual,
            "horizon": horizon,
            "population": population,
            "population_conflicts": conflicts,
            "horizon_by_id": {row.get("scenario_id"): row for row in horizon},
        }

    def highlights(self, policy, candidate, data, horizon, scope, selected):
        return demand_highlights.highlights(policy, candidate, data, horizon)

    def scenario_columns(self, policy, candidate, data, horizon, selected):
        return demand_highlights.scenario_columns(policy, candidate, data, horizon)

    def is_beyond_horizon(self, finding):
        kind = str(finding.get("kind") or "").casefold()
        return "conditional" in kind or "-HORIZON-" in str(finding.get("id") or "")

    def indicators(self, highlights):
        return demand_highlights.indicators(highlights)
