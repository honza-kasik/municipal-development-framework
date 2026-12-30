"""Shared components extracted from housing scenarios."""

from math import fsum, isclose

from municipal_framework.cohort_model import DIRECTIONS
from municipal_framework.housing_history import (
    value as census_value,
)
from municipal_framework.housing_model import (
    dwelling_year,
    formation,
    household_anchor,
    opening_dwelling_stock,
    turnover_equivalents,
)


def opening_stock_parameters(code, census, panel, opening_year):
    observed = census_value(census, code, 2021, "dwellings_total")
    vacancies = census_value(census, code, 2021, "dwellings_unoccupied")
    complete = [
        panel.get((code, y), {}).get("completed_dwellings") for y in range(2022, opening_year + 1)
    ]
    partial = panel.get((code, 2021), {}).get("completed_dwellings")
    if None in [observed, vacancies, partial, *complete]:
        raise ValueError("Missing complete stock bridge inputs")
    return dict(
        census_stock=observed,
        census_vacancies=vacancies,
        entire_calendar_additions=fsum(complete),
        boundary_year_completions=float(partial),
        includes_2025_method_change=bool(panel[code, opening_year]["housing_method_break"]),
    )


def build_household_anchors(codes, ages, census, rates):
    results = {}
    for code in codes:
        if code not in ages:
            continue
        required = [
            census_value(census, code, 2021, k)
            for k in (
                "households_housekeeping_members",
                "households_housekeeping_total",
                "households_housekeeping_one_person",
                "dwellings_occupied",
            )
        ]
        if None in required:
            continue
        results[code] = household_anchor(ages[code], fsum(ages[code].values()), *required, rates)
    return results


def annual_path(
    code, scenario, label, options, config, anchor, base_age, ages, events, rates, opening
):
    year, horizon = config["opening_year"], config["end_year"]
    modelled = formation(base_age, rates, anchor, options, 0)
    physical = (
        opening["census_stock"]
        + opening["entire_calendar_additions"]
        + opening["boundary_year_completions"] * options["opening_2021_completions_fraction"]
        + (year - 2021) * options["opening_net_other_per_year"]
    )
    stock = opening_dwelling_stock(
        physical,
        modelled["occupied_dwellings"],
        opening["census_vacancies"],
        options["census_vacancy_activation_share"],
    )
    totals = dict.fromkeys(
        ("gross_new_construction", "reuse", "conversion_additions", "losses"), 0.0
    )
    opening_occupied = stock.occupied
    for y in range(year + 1, horizon + 1):
        key = code, scenario, y
        people = ages[key]
        cohort = events[key]
        hh = formation(people, rates, anchor, options, (y - year) / (horizon - year))
        if not isclose(hh["population"], cohort["closing_population"], rel_tol=0, abs_tol=1e-5):
            raise ValueError(f"Household model input population does not reconcile for {key}")
        stock, quantities = dwelling_year(
            stock,
            hh["occupied_dwellings"],
            options["annual_stock_loss_rate"],
            options["annual_conversion_rate"] * opening["census_stock"],
            options["released_units_reusable_share"],
            options["market_reserve_per_occupied"] * hh["occupied_dwellings"],
        )
        for field in totals:
            totals[field] += quantities[field]
        yield dict(
            municipality_code=code,
            scenario=scenario,
            assumption=label,
            year=y,
            reference_date=f"{y}-12-31",
            status="conditional",
            **hh,
            **quantities,
            opening_2025_occupied=opening_occupied,
            occupied_change_from_2025=stock.occupied - opening_occupied,
            **{f"cumulative_{k}": v for k, v in totals.items()},
            **{
                k: cohort[k]
                for k in (*DIRECTIONS, "births", "deaths", "net_migration", "natural_change",
                          "arrivals", "departures", "opening_population")
                if k in cohort
            },
        )


def turnover_rows(code, scenario, components, config):
    for year in range(config["opening_year"] + 1, config["end_year"] + 1):
        annual = components[code, scenario, year]
        for label, assumptions in config["turnover"].items():
            for scope in ("domestic", "international"):
                arrivals, departures = (
                    annual[f"{scope}_{name}"] for name in ("arrivals", "departures")
                )
                placed, released = turnover_equivalents(arrivals, departures, assumptions)
                yield dict(
                    municipality_code=code,
                    scenario=scenario,
                    year=year,
                    assumption=label,
                    scope=scope,
                    arrivals=arrivals,
                    departures=departures,
                    assumed_independent_dwelling_takeup_equivalents=placed,
                    assumed_dwelling_release_equivalents=released,
                    internal_moves=None,
                    local_formation_events=None,
                    household_dissolutions=None,
                    additive_to_stock_requirement=False,
                    status="illustrative_turnover_not_linked_households",
                )
