"""The main values of demography: the observed change and the scenarios in the target year."""

from municipal_framework.evidence_policy import (
    gate_scenario_value,
    gate_value,
    scoped_finding_id,
    set_gated,
    status_entry,
)
from municipal_framework.run_values import as_int
from municipal_framework.status_rules import Value


def population_summary_matches_period(finding, year, baseline_year=None):
    """Match a population summary item to the exact observation period it describes."""
    return (
        year is not None
        and as_int(finding.get("year")) == year
        and as_int(finding.get("baseline_year")) == baseline_year
    )


def _observed_ends(data, window):
    """The first and the last year with a population within the requested window."""
    first, through = window.get("first"), window.get("through")
    years = [
        year
        for year in sorted(data["annual"])
        if year <= (data["opening_year"] or year)
        and (first is None or year >= first)
        and (through is None or year <= through)
    ]
    return (years[0], years[-1]) if years else (None, None)


def _observed_change(policy, data, start, end):
    """Gated population at both ends and the change between them."""

    def gated(original_id, value, year, baseline_year=None, **status):
        finding = policy.get("by_key", {}).get(("demography", original_id), {})
        matches = population_summary_matches_period(finding, year, baseline_year)
        evidence = original_id if matches else None
        return gate_value(policy, "demography", value, original_id=evidence, **status)

    def population(year):
        return data["annual"].get(year, {}).get("population")

    first = gated("POP-START", population(start), start)
    last = gated("POP-END", population(end), end)
    known = all(gate["usable"] and gate["value"] is not None for gate in (first, last))
    change = last["value"] - first["value"] if known else None
    return {
        "observed_start_population": first,
        "observed_end_population": last,
        "observed_population_change": gated(
            "POP-CHANGE", change, end, start, raw_status=None if known else Value.UNAVAILABLE
        ),
    }


def _scenario_gate(policy, data, scenario, horizon):
    endpoint = data["projection"].get((scenario, horizon))
    finding_id = scoped_finding_id(policy, "demography", f"SCENARIO-{scenario.upper()}", horizon)
    if endpoint is not None:
        status = endpoint.get("status") or Value.CONDITIONAL_SCENARIO
        value = endpoint.get("closing_population")
        return gate_scenario_value(policy, "demography", value, status, finding_id)
    gate = gate_scenario_value(policy, "demography", None, Value.UNAVAILABLE, finding_id)
    gate["reason"] = gate.get("reason") or "missing_requested_projection_endpoint"
    return gate


def scenario_columns(policy, data, horizon):
    """A function that returns the population of a scenario at both ends of the projection."""
    opening = data["annual"].get(data["opening_year"], {}).get("population")
    first = gate_value(policy, "demography", opening, original_id="POP-END")

    def columns(scenario):
        last = _scenario_gate(policy, data, scenario, horizon)
        return {
            "demography_opening_population": first["value"],
            "demography_horizon_population": last["value"],
            "demography_horizon_status": last["status"],
            "demography_consumption_status": last["consumption_status"],
            "demography_usable": last["usable"],
            "demography_evidence_id": last["evidence_id"],
        }

    return columns


def _projection(policy, data, horizon, statuses):
    if not data.get("projection_available", True):
        return {
            "scenarios": {},
            "projection_status": "history_only_not_available",
            "missing_scenarios_at_horizon": [],
        }
    fields = ("status", "consumption_status", "usable", "evidence_id")
    scenarios = {}
    for scenario in data["scenarios"]:
        gate = _scenario_gate(policy, data, scenario, horizon)
        scenarios[scenario] = {
            "year": horizon,
            "closing_population": gate["value"],
            **{field: gate[field] for field in fields},
        }
        statuses[f"scenario:{scenario}"] = status_entry(gate)
    missing = [name for name in data["scenarios"] if (name, horizon) not in data["projection"]]
    return {
        "scenarios": scenarios,
        "projection_status": "missing_requested_endpoint_scenarios"
        if missing
        else "complete_at_effective_horizon",
        "missing_scenarios_at_horizon": missing,
    }


def highlights(policy, data, horizon, window):
    start, end = _observed_ends(data, window)
    result = {
        "observed_start_year": start,
        "observed_end_year": end,
        "opening_year": data["opening_year"],
        "breaks": data["breaks"],
        "projection_available": bool(data.get("projection_available", True)),
        "upstream_projection_end_year": data.get("end_year"),
        "horizon_year": horizon,
    }
    statuses = {}
    for name, gate in _observed_change(policy, data, start, end).items():
        set_gated(result, statuses, name, gate)
    result.update(_projection(policy, data, horizon, statuses))
    result["metric_status"] = statuses
    return result


def indicators(highlight):
    """Rows of the table of integrated indicators."""
    observed = [
        {
            "metric": "population",
            "value": highlight.get(f"observed_{end}_population"),
            "unit": "people",
            "year": highlight.get(f"observed_{end}_year"),
            "reference_file": "annual.csv",
            "metric_status_key": f"observed_{end}_population",
        }
        for end in ("start", "end")
    ]
    projected = [
        {
            "metric": "projected_population",
            "value": info.get("closing_population"),
            "unit": "people",
            "year": info.get("year"),
            "scenario": scenario,
            "reference_file": "projection.csv",
            "original_id": f"SCENARIO-{scenario.upper()}",
            "status": info.get("status") or Value.CONDITIONAL_SCENARIO,
            "consumption_status": info.get("consumption_status"),
            "usable": info.get("usable"),
            "metric_status_key": f"scenario:{scenario}",
        }
        for scenario, info in sorted((highlight.get("scenarios") or {}).items())
    ]
    return [*observed, *projected]
