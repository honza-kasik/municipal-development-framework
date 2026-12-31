"""The main values of housing demand: the 2021 census and the scenarios in the target year."""

import re

from municipal_framework.evidence_policy import (
    gate_scenario_value,
    gate_value,
    scoped_finding_id,
    set_gated,
    status_entry,
)
from municipal_framework.run_candidates import read_csv_optional
from municipal_framework.run_values import as_float, as_int

KIND = "housing-demand"
CENSUS_FINDING = "HDB-BASELINE-census_2021-census_"
CENSUS_FIELDS = (
    "dwellings_occupied",
    "dwellings_total",
    "dwellings_unoccupied",
    "household_members",
    "households_single_person",
    "households_total",
    "mean_household_size",
    "mean_residents_per_occupied_dwelling",
    "population_2021",
    "residents_in_dwellings",
)
# Values of the target year and the end of the identifier of the finding that backs them.
HORIZON_FIELDS = {
    "horizon_population": "POPULATION",
    "horizon_households": "POPULATION",
    "horizon_occupied_dwellings": "OCCUPIED-DWELLINGS",
    "additional_occupied_requirement": "OCCUPIED-DWELLINGS",
    "cumulative_gross_new_construction": "GROSS-CONSTRUCTION",
    "required_average_annual_construction": "GROSS-CONSTRUCTION",
    "required_average_annual_intensity_per_1000_population": "GROSS-CONSTRUCTION",
}
# Construction before the scenarios, which no finding backs.
HISTORICAL_FIELDS = ("historical_mean_annual_completions", "historical_mean_intensity_per_1000")
INTERPRETATION_BOUNDARY = (
    "conditional housing requirements are not market demand, financially feasible "
    "construction, legal development capacity or unoccupied-dwelling availability"
)


def baseline_variant(candidate):
    """The assumption profile and the stock scenario that the main values use."""
    parameters = candidate.get("parameters") or {}
    return (
        parameters.get("baseline_profile", "reference"),
        parameters.get("baseline_stock_scenario", "reference"),
    )


def is_variant(row, variant):
    return (row.get("assumption_profile"), row.get("stock_scenario")) == variant


def scenario_id(row, variant):
    return row.get("scenario_id") or "|".join((str(row.get("demographic_scenario")), *variant))


def horizon_finding_id(scenario, suffix):
    return f"HDB-SCENARIO-{re.sub(r'[^A-Za-z0-9_]+', '_', scenario)}-HORIZON-{suffix}"


def rows_at_horizon(data, candidate, horizon):
    """The baseline variant in the target year, one row for each demographic scenario.

    The summary has only the last year of the run.  For an earlier target year the rows are
    put together from the annual table.
    """
    variant, upstream = baseline_variant(candidate), as_int(candidate.get("horizon_year"))
    if upstream is not None and upstream <= (horizon or -1):
        return [
            row
            for row in data["horizon"]
            if is_variant(row, variant) and as_int(row.get("horizon_year")) == horizon
        ]
    by_scenario = {}
    for row in data["annual"]:
        if is_variant(row, variant):
            by_scenario.setdefault(scenario_id(row, variant), []).append(row)
    opening_occupied = _opening_occupied(candidate)
    rows = []
    for scenario, annual in sorted(by_scenario.items()):
        last = next((row for row in annual if as_int(row.get("year")) == horizon), None)
        if last is not None:
            values = _earlier_values(annual, last, candidate, horizon, opening_occupied)
            rows.append({"scenario_id": scenario, **values})
    return rows


def _opening_occupied(candidate):
    """Occupied dwellings at the start of the scenarios."""
    if candidate.get("result_dir") is None:
        return None
    for row in read_csv_optional(candidate["result_dir"] / "baseline_stock.csv"):
        if (row.get("section"), row.get("field")) == (
            "opening_reconstructed_model",
            "opening_modelled_occupied_dwellings",
        ):
            return as_float(row.get("value"))
    return None


def _average_construction(annual, gross, opening_year, horizon):
    """Dwellings a year since the opening year, also per 1,000 residents."""
    if gross is None or opening_year is None or horizon <= opening_year:
        return None, None
    average = gross / (horizon - opening_year)
    residents = [
        population
        for row in annual
        if (year := as_int(row.get("year"))) is not None
        and opening_year < year <= horizon
        and (population := as_float(row.get("population"))) is not None
    ]
    mean = sum(residents) / len(residents) if residents else None
    return average, average / mean * 1000.0 if mean else None


def _earlier_values(annual, last, candidate, horizon, opening_occupied):
    """The summary values for a target year before the last year of the run."""
    history = (candidate.get("parameters") or {}).get("historical_construction_intensity") or {}
    opening_year = as_int(candidate.get("opening_year"))
    occupied = as_float(last.get("occupied_dwellings"))
    gross = as_float(last.get("cumulative_gross_new_construction"))
    average, intensity = _average_construction(annual, gross, opening_year, horizon)
    known = occupied is not None and opening_occupied is not None
    return {
        "demographic_scenario": last.get("demographic_scenario"),
        "assumption_profile": last.get("assumption_profile"),
        "stock_scenario": last.get("stock_scenario"),
        "opening_year": opening_year,
        "horizon_year": horizon,
        "status": last.get("status"),
        "horizon_population": as_float(last.get("population")),
        "horizon_households": as_float(last.get("households")),
        "horizon_occupied_dwellings": occupied,
        "additional_occupied_requirement": occupied - opening_occupied
        if known
        else as_float(last.get("additional_occupied_requirement")),
        "cumulative_gross_new_construction": gross,
        "required_average_annual_construction": average,
        "required_average_annual_intensity_per_1000_population": intensity,
        "historical_mean_annual_completions": history.get(
            "mean_annual_completions", history.get("mean_annual_completed_dwellings")
        ),
        "historical_mean_intensity_per_1000": history.get(
            "mean_intensity_per_1000", history.get("mean_intensity_per_1000_population")
        ),
        "clipped_from_upstream_horizon": as_int(candidate.get("horizon_year")),
        "source_file": "demand_scenarios_annual.csv",
    }


def _gated_row(policy, row, horizon):
    scenario, year = str(row.get("scenario_id") or ""), as_int(row.get("horizon_year"))
    gated = {
        "scenario_id": scenario,
        "demographic_scenario": row.get("demographic_scenario"),
        "horizon_year": year,
    }
    statuses = {}
    for field, suffix in HORIZON_FIELDS.items():
        value = as_float(row.get(field)) if year == horizon else None
        status = row.get("status") if year == horizon else "unavailable"
        name = scoped_finding_id(policy, KIND, horizon_finding_id(scenario, suffix), horizon)
        gate = gate_scenario_value(policy, KIND, value, status, name)
        set_gated(gated, statuses, field, gate)
    gross = statuses["cumulative_gross_new_construction"]
    occupied = statuses["horizon_occupied_dwellings"]
    main = gross if gross["usable"] else occupied
    return {
        **gated,
        "status": main["status"],
        "consumption_status": main["consumption_status"],
        "usable": bool(gross["usable"] and occupied["usable"]),
        "metric_status": statuses,
    }


def scenario_columns(policy, candidate, data, horizon):
    """A function that returns the demand of a demographic scenario in the baseline variant."""
    variant = baseline_variant(candidate)
    rows = {
        str(row.get("scenario_id")): row
        for row in (rows_at_horizon(data, candidate, horizon) if data else ())
    }

    def columns(scenario):
        name = "|".join((scenario, *map(str, variant)))
        if name not in rows:
            return {}
        row, gates = rows[name], {}
        for field, suffix in {**HORIZON_FIELDS, **dict.fromkeys(HISTORICAL_FIELDS)}.items():
            finding = horizon_finding_id(name, suffix) if suffix else None
            evidence = scoped_finding_id(policy, KIND, finding, horizon)
            gates[field] = gate_scenario_value(
                policy, KIND, row.get(field), row.get("status"), evidence
            )
        gross = gates["cumulative_gross_new_construction"]
        main = (gates["horizon_population"], gates["horizon_occupied_dwellings"], gross)
        values = {f"housing_demand_{field}": gate["value"] for field, gate in gates.items()}
        if not gross["usable"]:
            values["housing_demand_additional_occupied_requirement"] = None
        return {
            **values,
            "housing_demand_baseline_scenario_id": name,
            "housing_demand_summary_status": gross["status"],
            "housing_demand_consumption_status": gross["consumption_status"],
            "housing_demand_usable": all(gate["usable"] for gate in main),
            "housing_demand_finding_id": (
                f"{KIND}:{horizon_finding_id(name, 'GROSS-CONSTRUCTION')}"
            ),
        }

    return columns


def _gated_census(policy, parameters):
    observed = parameters.get("baseline_observed") or {}
    raw_statuses = parameters.get("baseline_statuses") or {}
    values, statuses = {}, {}
    for field in CENSUS_FIELDS:
        gate = gate_value(
            policy,
            KIND,
            as_float(observed.get(field)),
            original_id=CENSUS_FINDING + field,
            raw_status=raw_statuses.get(field),
        )
        values[field], statuses[field] = gate["value"], status_entry(gate)
    return values, statuses


def _reference_row(rows, preferred, variant, data):
    """The row of the preferred demographic scenario."""
    if not preferred:
        return None
    wanted = "|".join((str(preferred), *variant))
    known = wanted in data["horizon_by_id"]
    exact = [row for row in rows if known and row["scenario_id"] == wanted]
    similar = [row for row in rows if row["demographic_scenario"] == preferred]
    return next(iter([*exact, *similar]), None)


def highlights(policy, candidate, data, horizon):
    parameters, validation = candidate.get("parameters") or {}, candidate.get("validation") or {}
    variant = baseline_variant(candidate)
    preferred = parameters.get("preferred_demographic_scenario")
    census, census_statuses = _gated_census(policy, parameters)
    rows = [_gated_row(policy, row, horizon) for row in rows_at_horizon(data, candidate, horizon)]
    return {
        "opening_year": candidate["opening_year"],
        "horizon_year": candidate["horizon_year"],
        "upstream_source_horizon": candidate["horizon_year"],
        "clipped_to_effective_horizon": candidate["horizon_year"] != horizon,
        "effective_horizon": horizon,
        "preferred_demographic_scenario": preferred,
        "baseline_profile": variant[0],
        "baseline_stock_scenario": variant[1],
        "baseline_observed": census,
        "baseline_observed_status": census_statuses,
        "opening_stock_bridge": parameters.get("opening_stock_bridge"),
        "historical_construction_intensity": parameters.get("historical_construction_intensity"),
        "baseline_reference_horizon": _reference_row(rows, preferred, variant, data),
        "reference_profile_horizon_summary": rows,
        "cross_domain_population_reconciliation": (validation.get("baseline") or {}).get(
            "cross_domain_population_reconciliation"
        ),
        "stock_flow_identities": validation.get("stock_flow_identities"),
        "metric_status": census_statuses,
        "interpretation_boundary": INTERPRETATION_BOUNDARY,
    }


def indicators(highlight):
    """Rows of the table of integrated indicators."""
    census = highlight.get("baseline_observed") or {}
    rows = [
        {
            "metric": f"census_{field}",
            "value": census.get(field),
            "unit": unit,
            "year": 2021,
            "reference_file": "baseline_stock.csv",
            "original_id": CENSUS_FINDING + field,
            "metric_status_key": field,
        }
        for field, unit in (("households_total", "households"), ("dwellings_occupied", "dwellings"))
    ]
    for row in highlight.get("reference_profile_horizon_summary") or []:
        for field in ("additional_occupied_requirement", "cumulative_gross_new_construction"):
            rows.append(
                {
                    "metric": field,
                    "value": row.get(field),
                    "unit": "dwellings",
                    "year": row.get("horizon_year"),
                    "scenario": row.get("demographic_scenario"),
                    "reference_file": "horizon_summary.csv",
                    "original_id": horizon_finding_id(
                        row.get("scenario_id") or "", HORIZON_FIELDS[field]
                    ),
                    "status": row.get("status") or "conditional_scenario",
                    "consumption_status": row.get("consumption_status"),
                    "usable": row.get("usable"),
                    "metric_status_key": field,
                }
            )
    return rows
