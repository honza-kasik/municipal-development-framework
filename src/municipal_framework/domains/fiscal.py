"""Fiscal scenarios as a part of the composition; `fiscal_scenarios.py` calculates them."""

from pathlib import Path

from municipal_framework.domains.base import own_references
from municipal_framework.domains.scenarios import ScenarioDomain, is_usable_row
from municipal_framework.evidence_policy import gate_scenario_value, scoped_finding_id, set_gated
from municipal_framework.fiscal_sensitivity import (
    DEFAULT_PRICE_BASIS,
    derive_horizon_sensitivity_findings,
    sensitive_group_id,
)
from municipal_framework.run_candidates import read_csv, read_csv_optional
from municipal_framework.run_values import as_float, as_int, display_path, run_directory

BASELINE = "constant_population_baseline"
SENSITIVITY_PREFIX = "FISCAL-SENSITIVITY-"
YEAR_FIELDS = ("first_fiscal_year", "last_fiscal_year", "tax_base_year")
REFERENCE_FIELDS = (
    "derived_from",
    "input_finding_ids",
    "lineage_finding_ids",
    "component_finding_ids",
)
# Values of the target year, with the column of the annual table that also carries them.
HORIZON_FIELDS = {
    "final_population_input": "population_input",
    "cumulative_revenue_czk": "cumulative_scenario_revenue_czk",
    "cumulative_constant_population_baseline_revenue_czk": (
        "cumulative_constant_population_baseline_revenue_czk"
    ),
    "cumulative_demographic_effect_czk": "cumulative_difference_vs_constant_population_czk",
    "cumulative_demographic_effect_lower_czk": (
        "cumulative_difference_vs_constant_population_lower_czk"
    ),
    "cumulative_demographic_effect_upper_czk": (
        "cumulative_difference_vs_constant_population_upper_czk"
    ),
}
# Columns next to a demographic scenario; the last one says how all of them can be used.
SCENARIO_COLUMNS = {
    "fiscal_population_input": "final_population_input",
    "fiscal_cumulative_effect_lower_czk": "cumulative_demographic_effect_lower_czk",
    "fiscal_cumulative_effect_upper_czk": "cumulative_demographic_effect_upper_czk",
    "fiscal_cumulative_demographic_effect_czk": "cumulative_demographic_effect_czk",
}
INTERPRETATION_BOUNDARY = (
    "conditional RUD revenue implications only; not net municipal fiscal benefit, "
    "budget forecast, legal entitlement or guaranteed future legislation"
)


def _years(parameters, validation, run_dir):
    """The first, last and tax base year, which both files must give the same."""
    try:
        years = {key: int(parameters[key]) for key in YEAR_FIELDS}
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(
            f"Fiscal run lacks supported horizon/contract fields: {run_dir}"
        ) from error
    if years["first_fiscal_year"] > years["last_fiscal_year"]:
        raise ValueError(f"Fiscal run has invalid fiscal years: {run_dir}")
    recorded = validation.get("years")
    for key in YEAR_FIELDS if isinstance(recorded, dict) else ():
        if recorded.get(key) is not None and int(recorded[key]) != years[key]:
            raise ValueError(f"Fiscal validation {key} differs from parameters: {run_dir}")
    return years


def rows_at_horizon(data, candidate, horizon):
    """One row per scenario for the target year; a missing one says why it is missing.

    A run calculated to a later year has the target year only in its annual table.
    """
    upstream = as_int(candidate.get("last_fiscal_year"))
    clipped = upstream is None or upstream > (horizon or -1)
    common = {
        "first_year": candidate.get("first_fiscal_year"),
        "last_year": horizon,
        "baseline_population": (candidate.get("parameters") or {}).get("baseline_population"),
    }
    exact = {}
    for row in data.get("horizon") or []:
        if as_int(row.get("last_year")) == horizon:
            exact.setdefault(row.get("scenario"), row)

    def unavailable(scenario, reason):
        return {
            "scenario": scenario,
            **common,
            **dict.fromkeys(HORIZON_FIELDS),
            "status": "unavailable",
            "legislative_assumption_status": "hypothetical_not_guaranteed_future_law",
            "clipped_from_upstream_horizon": upstream if clipped else None,
            "reason": reason,
        }

    def row_for(scenario):
        if scenario in exact:
            return exact[scenario]
        if not clipped:
            return unavailable(scenario, "missing_horizon_summary_endpoint_at_effective_horizon")
        if scenario == BASELINE:
            return unavailable(
                scenario, f"{BASELINE}_annual_row_unavailable_at_requested_horizon"
            )
        annual = (data.get("by_scenario_year") or {}).get((scenario, horizon))
        if annual is None:
            return unavailable(scenario, "fiscal_annual_row_unavailable_at_requested_horizon")
        return {
            "scenario": scenario,
            **common,
            **{field: annual.get(column) for field, column in HORIZON_FIELDS.items()},
            "status": annual.get("status"),
            "legislative_assumption_status": annual.get("legislative_assumption_status"),
            "clipped_from_upstream_horizon": upstream,
        }

    return [row_for(scenario) for scenario in sorted(data.get("scenarios") or [])]


def _scenario_endpoints(folder, horizon, clipped):
    """The scenarios without a value in the target year and those with an unusable one."""
    annual = read_csv_optional(folder / "annual.csv")
    endpoints = [
        row
        for row in read_csv_optional(folder / "horizon_summary.csv")
        if row.get("scenario") and as_int(row.get("last_year")) == horizon
    ]
    present = {row["scenario"] for row in endpoints if is_usable_row(row)}
    unavailable = {row["scenario"] for row in endpoints if not is_usable_row(row)}
    if clipped:
        at_horizon = {
            row["scenario"]: row
            for row in annual
            if row.get("scenario") and as_int(row.get("year")) == horizon
        }
        for scenario in at_horizon.keys() - present:
            (present if is_usable_row(at_horizon[scenario]) else unavailable).add(scenario)
    expected = {row["scenario"] for row in annual if row.get("scenario")} - {BASELINE}
    return sorted(expected - present), sorted(unavailable)


def _horizon_finding_id(scenario):
    if scenario == BASELINE:
        return "FISCAL-CONSTANT-POPULATION-BASELINE-HORIZON"
    return f"FISCAL-DEMOGRAPHIC-CUMULATIVE-{scenario}"


def _gated_row(policy, row, horizon):
    scenario = row.get("scenario")
    year = as_int(row.get("last_year"))
    at_horizon = year == horizon
    finding_id = scoped_finding_id(policy, "fiscal", _horizon_finding_id(scenario), horizon)
    gated = {
        "scenario": scenario,
        "first_year": as_int(row.get("first_year")),
        "last_year": year,
        "legislative_assumption_status": row.get("legislative_assumption_status"),
    }
    statuses = {}
    for key in ("baseline_population", *HORIZON_FIELDS):
        value = as_float(row.get(key)) if at_horizon else None
        status = row.get("status") if at_horizon else "unavailable"
        gate = gate_scenario_value(policy, "fiscal", value, status, finding_id)
        set_gated(gated, statuses, key, gate)
    main = statuses["cumulative_demographic_effect_czk"]
    for key in ("status", "consumption_status", "usable", "evidence_id"):
        gated[key] = main[key]
    gated["metric_status"] = statuses
    return gated


class Fiscal(ScenarioDomain):
    kind = "fiscal"
    in_report = True
    result_limitations = (
        "additional_rud_revenue_is_not_net_municipal_fiscal_benefit",
        "future_legislation_is_conditional_assumption_not_guaranteed_law",
    )
    contract = {
        "analytical_contract_version": "1.0.0",
        "dependencies": ("demography", "finance", "rud"),
        "accepted_states": {"complete", "complete_with_limitations"},
        "description": "Conditional RUD revenue implications of demographic scenarios.",
    }
    workflow_module = "fiscal_scenarios"
    distinct_files = frozenset(
        {"effects_summary.csv", "sensitivity.csv", "tax_base_comparison.csv"}
    )

    needed_runs = "demography, finance and RUD"
    last_year_key = "last_fiscal_year"
    last_year_label = "last year"
    last_year_column = "last_year"
    tables_by_year = ("by_scenario_year",)
    summaries_by_scenario = ("horizon_by_scenario",)

    def validate(self, run_dir, checkpoint, result_dir, files):
        candidate = self.checked_run(run_dir, checkpoint, result_dir, files)
        parameters = candidate["parameters"]
        candidate.update(
            _years(parameters, candidate["validation"], run_dir),
            requested_to=parameters.get("requested_to"),
            horizon_clipped=bool(parameters.get("horizon_clipped_to_requested_to")),
        )
        return candidate

    def recorded_dependencies(self, parameters):
        recorded = {}
        for name, item in (parameters.get("dependencies") or {}).items():
            if not isinstance(item, dict):
                continue
            selected = item.get("selected") if isinstance(item.get("selected"), dict) else item
            if selected.get("fingerprint"):
                recorded[name] = selected["fingerprint"]
        return recorded

    def summary(self, candidate):
        keys = (*YEAR_FIELDS, "requested_to", "horizon_clipped")
        return {key: candidate.get(key) for key in keys}

    def period(self, summary):
        return summary.get("first_fiscal_year"), summary.get("last_fiscal_year")

    def scope(self, candidate, request):
        scope = super().scope(candidate, request)
        if candidate.get("result_dir") is None:
            return scope
        longer = scope.actual["clipped_to_requested_horizon"]
        missing, unavailable = _scenario_endpoints(
            candidate["result_dir"], request.effective_horizon, longer
        )
        scope.actual["missing_fiscal_scenario_endpoints"] = missing
        scope.actual["unavailable_fiscal_scenario_endpoints"] = unavailable
        if missing or unavailable:
            scope.issues.append("missing_or_unavailable_requested_fiscal_scenario_endpoints")
            scope.actual["unavailable_fields"] = {"fiscal_scenarios": [*missing, *unavailable]}
        return scope

    def opening_mismatches(self, candidate, demography):
        first, expected = candidate["first_fiscal_year"], demography["opening_year"] + 1
        if first == expected:
            return []
        return [
            f"fiscal first year {first} differs from demography opening year + 1 ({expected})"
        ]

    def calculate(self, query, district, request, runs_root):
        paths = {name: request.selected[name]["path"] for name in self.contract["dependencies"]}
        cache = Path(request.options["finance_cache"])
        out = run_directory(runs_root, self.kind, f"to-{request.requested_to or 'full'}")
        self.workflow.run(
            query,
            district=district,
            runs_root=Path(runs_root),
            out=out,
            cache=cache,
            to=request.requested_to,
            offline=False,
            **{f"{name}_run": path for name, path in paths.items()},
        )
        return out, {
            "to": request.requested_to,
            "cache": cache,
            "dependencies": {name: display_path(path) for name, path in paths.items()},
        }

    def load(self, candidate):
        annual = read_csv(candidate["result_dir"] / "annual.csv")
        horizon = read_csv(candidate["result_dir"] / "horizon_summary.csv")
        by_scenario_year = {
            (row["scenario"], as_int(row.get("year"))): row
            for row in annual
            if row.get("scenario") is not None and as_int(row.get("year")) is not None
        }
        return {
            "annual": annual,
            "horizon": horizon,
            "by_scenario_year": by_scenario_year,
            "horizon_by_scenario": {row.get("scenario"): row for row in horizon},
            "scenarios": sorted({scenario for scenario, _year in by_scenario_year}),
        }

    def highlights(self, policy, candidate, data, horizon, scope, selected):
        validation = candidate.get("validation") or {}
        parameters = candidate.get("parameters") or {}
        last = candidate["last_fiscal_year"]
        return {
            "first_fiscal_year": candidate["first_fiscal_year"],
            "last_fiscal_year": last,
            "upstream_source_horizon": last,
            "clipped_to_effective_horizon": last != horizon,
            "tax_base_year": candidate["tax_base_year"],
            "effective_horizon": horizon,
            "baseline_population": as_float(parameters.get("baseline_population")),
            "legislation": validation.get("legislation"),
            "finance_baseline": validation.get("finance_baseline"),
            "horizon_summary": [
                _gated_row(policy, row, horizon)
                for row in rows_at_horizon(data, candidate, horizon)
            ],
            "interpretation_boundary": INTERPRETATION_BOUNDARY,
        }

    def scenario_columns(self, policy, candidate, data, horizon, selected):
        annual = data.get("annual")
        tax_base = as_float(annual[0].get("tax_base_year")) if annual else None
        rows = {
            row["scenario"]: row
            for row in rows_at_horizon(data, candidate, horizon)
            if row["scenario"] != BASELINE
        }

        def columns(scenario):
            if scenario not in rows:
                return {}
            row, values = rows[scenario], {}
            name = _horizon_finding_id(scenario)
            finding_id = scoped_finding_id(policy, self.kind, name, horizon)
            for column, field in SCENARIO_COLUMNS.items():
                gate = gate_scenario_value(
                    policy, self.kind, row.get(field), row.get("status"), finding_id
                )
                values[column] = gate["value"]
            return {
                **values,
                "fiscal_tax_base_year": tax_base,
                "fiscal_summary_status": gate["status"],
                "fiscal_consumption_status": gate["consumption_status"],
                "fiscal_usable": gate["usable"],
                "fiscal_evidence_id": gate["evidence_id"],
            }

        return columns

    def source_objects(self, candidate):
        used = (candidate.get("sources") or {}).get("source_objects_used")
        return used if isinstance(used, dict) else {}

    def findings(self, candidate, findings, horizon, default_source_ids):
        """Add the sensitivity of the target year when the run has it only year by year."""
        year = as_int(horizon)
        last = candidate.get("last_fiscal_year")
        sensitivity = [
            finding
            for finding in findings
            if isinstance(finding, dict) and finding.get("kind") == "conditional_sensitivity"
        ]
        if (
            candidate.get("result_dir") is None
            or year is None
            or any(as_int(finding.get("year")) == year for finding in sensitivity)
            or (last is not None and year > int(last))
        ):
            return findings
        rows = read_csv_optional(Path(candidate["result_dir"]) / "sensitivity.csv")
        if not rows:
            return findings
        used = {
            str(item)
            for finding in sensitivity
            for item in finding.get("source_ids") or []
            if item
        }
        annual, at_horizon = derive_horizon_sensitivity_findings(
            rows,
            findings,
            effective_horizon=year,
            first_fiscal_year=candidate.get("first_fiscal_year"),
            tax_base_year=candidate.get("tax_base_year"),
            default_source_ids=sorted(used) or default_source_ids,
        )
        return [*findings, *annual, *at_horizon]

    def complete_finding(self, finding, candidate):
        kind = finding.get("kind")
        if kind in {"conditional_sensitivity", "conditional_sensitivity_annual"}:
            finding.setdefault("unit", "CZK")
            if candidate.get("tax_base_year") is not None:
                finding.setdefault("price_base_year", candidate["tax_base_year"])
            finding.setdefault("price_basis", DEFAULT_PRICE_BASIS)
            finding.setdefault("comparison_basis", "core_fiscal_scenario_same_demographic_scenario")
            group = sensitive_group_id(
                finding.get("effect_type"), finding.get("sensitivity_dimension")
            )
            finding.setdefault("sensitivity_group", group)
        if kind == "conditional_sensitivity":
            finding.setdefault("comparison_basis_scenario", str(finding.get("scenario") or ""))
        if str(finding.get("id") or "").startswith(SENSITIVITY_PREFIX):
            for field in REFERENCE_FIELDS:
                if isinstance(finding.get(field), list):
                    finding[field] = own_references(
                        self.kind, SENSITIVITY_PREFIX, finding[field]
                    )

    def is_beyond_horizon(self, finding):
        kind = str(finding.get("kind") or "").casefold()
        return finding.get("scenario") is not None and "conditional" in kind

    def indicators(self, highlights):
        return [
            {
                "metric": metric,
                "value": row.get(metric),
                "unit": "CZK",
                "year": row.get("last_year"),
                "scenario": row.get("scenario"),
                "reference_file": "horizon_summary.csv",
                "original_id": _horizon_finding_id(row.get("scenario")),
                "status": row.get("status") or "conditional_scenario",
                "consumption_status": row.get("consumption_status"),
                "usable": row.get("usable"),
                "metric_status_key": metric,
            }
            for row in highlights.get("horizon_summary") or []
            for metric in ("cumulative_demographic_effect_czk", "cumulative_revenue_czk")
        ]
