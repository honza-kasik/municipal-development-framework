"""Calibrate the existing cohort engine using Czech public population series."""

from math import fsum
from statistics import mean, median

from polars.exceptions import PolarsError

from municipal_framework import cohort_calibration as calibration
from municipal_framework.cohort_model import BAND_CELLS, DIRECTIONS, Schedule, profile_weights
from municipal_framework.cohort_projection import schedule_record, stock_rows
from municipal_framework.cz import projection_inputs
from municipal_framework.cz.demographic_sources import count, select, unique_map
from municipal_framework.cz.demography_diagnostics import (
    age_diagnostics,
    jump_off,
    migration_context,
)
from municipal_framework.projection import CELLS, SEXES, within_margins
from municipal_framework.status_rules import Value
from municipal_framework.workflow import project


def mortality_reference(paths, orp, years):
    period = f"{years[0]}-{years[-1]}"
    regional = {}
    errors = []
    if "OBY04BOR" in paths:
        try:
            regional = projection_inputs.life_tables(paths["OBY04BOR"], [orp], [period])
        except (PolarsError, ValueError) as error:
            errors.append(f"ORP table rejected: {error}")
    national = {}
    if "OBY04BCR" in paths:
        try:
            national = unique_map(
                (year, sex, int(age), float(raw))
                for _, year, sex, age, raw in select(
                    paths["OBY04BCR"],
                    "Uz0A",
                    ["CZ"],
                    ["CasRC", "POHZM", "Věk (roky)", "Hodnota"],
                    IndicatorType=["5500UT"],
                    CasRC=list(map(str, years)),
                )
                if age.isdecimal() and raw is not None
            )
        except (PolarsError, ValueError) as error:
            errors.append(f"National table rejected: {error}")
    rates, fallback = {}, []
    for sex, age in CELLS:
        age_key = min(age, 99)  # Existing proxy for the 100+ open age group.
        value = regional.get((orp, period, sex, age_key))
        if value is None or (age == 0 and not value):
            tag = "1" if sex == "male" else "2"
            values = [national.get((str(year), tag, age_key)) for year in years]
            if None not in values:
                value = mean(values)
                fallback.append(f"{sex}/{age}")
        if value is None or not 0 <= value <= 1:
            raise ValueError(f"Missing or invalid mortality probability for {sex}/{age}")
        rates[sex, age] = value
    return rates, {
        "orp": orp,
        "period": period,
        "national_substitute_cells": fallback,
        "table_diagnostics": errors,
    }


def national_fertility(path, years):
    data = {}
    for _, year, age, raw in select(
        path,
        "Uz012",
        ["CZ"],
        ["CasR", "Věk (jednoleté skupiny)", "Hodnota"],
        IndicatorType=["5406"],
        CasR=list(map(str, years)),
    ):
        if age.isdecimal() and int(age) in range(15, 50) and raw is not None:
            key = int(year), int(age)
            if key in data:
                raise ValueError(f"Duplicate fertility rate {key}")
            data[key] = float(raw) / 1000
    if set(data) != {(year, age) for year in years for age in range(15, 50)}:
        raise ValueError("National fertility rate series is incomplete")
    return {age: mean(data[year, age] for year in years) for age in range(15, 50)}


def national_birth_sex(path, years):
    observed = {}
    for _, year, indicator, raw in select(
        path,
        "UZ01234B",
        ["CZ"],
        ["CasR", "IndicatorType", "Hodnota"],
        IndicatorType=["4355WZNZ2", "4355WZNM2"],
        CasR=list(map(str, years)),
    ):
        key = (year, indicator)
        if key in observed:
            raise ValueError(f"Duplicate national birth count {key}")
        observed[key] = count(raw)
    female = [observed.get((str(year), "4355WZNZ2")) for year in years]
    male = [observed.get((str(year), "4355WZNM2")) for year in years]
    if None in (*female, *male) or not sum(female + male):
        raise ValueError("National live births by sex are incomplete")
    return sum(female) / sum(female + male)


def flow_profiles(panel, opening, bands, code, years):
    """Use combined age-group migration; the cohort kernel has four equivalent flow slots."""
    residents = profile_weights(
        {i: fsum(opening[k] for k in cells) for i, cells in enumerate(BAND_CELLS)}
    )
    area = ("0_14", "15_64", "65_plus")
    profiles, evidence = {}, {}
    for column, indicator in (("immigration", "5403"), ("emigration", "5404")):
        eligible = [
            (year, panel[code, year][column])
            for year in years
            if panel.get((code, year), {}).get(column) is not None
        ]
        if len(eligible) < 3:
            raise ValueError(f"Fewer than three observed years for {column}")
        matched = []
        for year, total in eligible:
            values = [bands.get((code, year, band, indicator)) for band in area]
            if None not in values and sum(values) == total:
                matched.append((year, values))
        pooled = [fsum(values[i] for _, values in matched) for i in range(len(area))]
        mass = fsum(pooled)
        shares = [value / mass for value in pooled] if mass else list(residents.values())
        counts = [total for _, total in eligible]
        profiles[column] = {
            "recent": [median(counts) * share for share in shares],
            "stress": [
                (min if column == "immigration" else max)(counts) * share for share in shares
            ],
        }
        evidence[column] = {
            "years": [year for year, _ in eligible],
            "age_profile_years": [year for year, _ in matched],
            "age_profile": "observed_combined_migration" if mass else "resident_age_proxy",
            "broad_age_shares": shares,
        }
    return profiles, evidence


def calculate(paths, municipality, panel, closing, horizon, broad_age):
    code = municipality["code"]
    orp = projection_inputs.municipalities(paths).get(code)
    if not orp:
        raise ValueError("The municipality has no official ORP crosswalk match")
    needed = ("OBY02E", "OBY02B", "OBY03DHVD")
    if missing := [key for key in needed if key not in paths]:
        raise ValueError(f"Projection inputs unavailable: {', '.join(missing)}")
    if not closing < horizon <= closing + 50:
        raise ValueError("Projection horizon must be within one to fifty years from the last stock")
    years = list(range(closing - 4, closing + 1))
    # Reuse the ORP age reader; the verified municipal margins were already read for history.
    _, ages = projection_inputs.age_inputs(paths, [], [orp], range(closing - 5, closing + 1))
    margins = {
        (sex, band): broad_age.get((code, closing, sex, band))
        for sex in SEXES
        for band in ("0_14", "15_64", "65_plus")
    }
    donor = {key: ages.get((orp, closing, *key)) for key in CELLS}
    if None in (*margins.values(), *donor.values()):
        raise ValueError("Incomplete municipal margins or ORP age distribution")
    if sum(margins.values()) != panel[code, closing]["population"]:
        raise ValueError("Municipal age/sex margins do not reconcile with MOS closing population")
    opening = within_margins(margins, donor)
    qx, mortality_origin = mortality_reference(paths, orp, years)
    exposure = {
        year: values
        for year, values in calibration.exposures(code, years, orp, broad_age, ages).items()
        if all(
            panel.get((code, candidate), {}).get("orp") == municipality["orp_name"]
            and not panel.get((code, candidate), {}).get("territorial_break")
            for candidate in (year - 1, year)
        )
    }
    schedule = national_fertility(paths["OBY03DHVD"], years)
    birth_rates, fertility_info = calibration.fertility(
        code, years, exposure, {}, panel, "CZ", 100, reference_schedule=schedule
    )
    death_rates, mortality_info = calibration.mortality(code, years, exposure, {}, panel, qx, 100)
    limitations = []
    try:
        newborn_share = national_birth_sex(paths["OBY03"], years)
        birth_sex_basis = "observed_national_births"
    except (KeyError, ValueError, PolarsError) as error:
        newborn_share = 0.488
        birth_sex_basis = "explicit_fallback_assumption"
        limitations.append(f"National birth sex split unavailable ({error}); assumed 48.8% female")

    method = "current_orp_reference"
    zero = dict.fromkeys(DIRECTIONS, [0.0] * len(BAND_CELLS))
    schedules = {"zero": Schedule(birth_rates, death_rates, newborn_share, zero, donor)}
    shorter = years[-3:]
    alternative_fit = {}
    alternatives = {}
    for component in ("fertility", "mortality"):
        try:
            if component == "fertility":
                annual_rates = national_fertility(paths["OBY03DHVD"], shorter)
                rates, fit = calibration.fertility(
                    code, shorter, exposure, {}, panel, "CZ", 100, reference_schedule=annual_rates
                )
            else:
                rates, fit = calibration.mortality(code, shorter, exposure, {}, panel, qx, 100)
            alternatives[component] = rates
            alternative_fit[component] = {
                **fit,
                "reference_or_local_years": shorter,
                "excluded_from_local_fit": years[:-3],
            }
        except ValueError as error:
            limitations.append(f"Shorter {component} window unavailable: {error}")
    try:
        age_info, alternate_opening = age_diagnostics(
            paths.get("ql_csu_population_age"), code, orp, donor, margins, closing
        )
    except (ValueError, KeyError, PolarsError) as error:
        age_info = {"validation_status": "census_adapter_rejected", "reason": str(error)}
        alternate_opening = None
    observed_flows, break_signals = migration_context(panel, code, closing)
    net = {year: a - d for year, (a, d) in observed_flows.items()}
    observed_range = [min(net.values()), max(net.values())] if net else None
    migration_cases = {"zero": {"arrivals_years": [], "departures_years": []}}
    opening_variants = {}

    bands = {}
    if "OBY06A" in paths:
        try:
            bands = projection_inputs.migration(paths["OBY06A"], [code], years)
        except (PolarsError, ValueError) as error:
            limitations.append(f"Migration age distribution rejected: {error}")
    try:
        profiles, flow_evidence = flow_profiles(panel, opening, bands, code, years)
        for direction, details in flow_evidence.items():
            if details["age_profile"] == "resident_age_proxy":
                limitations.append(f"{direction}: age shares use the opening resident structure")
    except ValueError as error:
        limitations.append(str(error))
        flow_evidence = {}
    else:
        weights = {
            k: donor[k] if fsum(donor[j] for j in cells) else 1.0
            for cells in BAND_CELLS
            for k in cells
        }

        def put(name, arrivals, departures, in_years, out_years):
            flow = {**zero, "domestic_arrivals": arrivals, "domestic_departures": departures}
            schedules[name] = Schedule(birth_rates, death_rates, newborn_share, flow, weights)
            migration_cases[name] = {"arrivals_years": in_years, "departures_years": out_years}

        arrivals, departures = "immigration", "emigration"
        incoming_years, outgoing_years = (
            flow_evidence[field]["years"] for field in (arrivals, departures)
        )
        put(
            "recent",
            profiles[arrivals]["recent"],
            profiles[departures]["recent"],
            incoming_years,
            outgoing_years,
        )
        recent_totals = {y: observed_flows[y] for y in years if y in observed_flows}
        in_min = min(panel[code, y][arrivals] for y in incoming_years)
        out_max = max(panel[code, y][departures] for y in outgoing_years)
        put(
            "stress",
            profiles[arrivals]["stress"],
            profiles[departures]["stress"],
            [y for y in incoming_years if panel[code, y][arrivals] == in_min],
            [y for y in outgoing_years if panel[code, y][departures] == out_max],
        )
        shares_in, shares_out = (
            flow_evidence[field]["broad_age_shares"] for field in (arrivals, departures)
        )
        if recent_totals:
            low = min(recent_totals, key=lambda y: (net[y], y))
            a, d = recent_totals[low]
            put(
                "joint_stress",
                [a * s for s in shares_in],
                [d * s for s in shares_out],
                [low],
                [low],
            )
        long = [y for y in observed_flows if closing - 19 <= y <= closing]
        if len(long) >= 10:
            a = median(observed_flows[y][0] for y in long)
            d = median(observed_flows[y][1] for y in long)
            put("long", [a * s for s in shares_in], [d * s for s in shares_out], long, long)
        else:
            limitations.append("Long migration variant requires at least ten paired years")

        reference = schedules["recent"]
        for component, rates in alternatives.items():
            name = f"recent_{component}3"
            schedules[name] = Schedule(
                rates if component == "fertility" else birth_rates,
                rates if component == "mortality" else death_rates,
                newborn_share,
                reference.flows,
                reference.arrival_shape,
            )
            migration_cases[name] = migration_cases["recent"]
        if alternate_opening is not None:
            schedules["recent_census_shape"] = reference
            migration_cases["recent_census_shape"] = migration_cases["recent"]
            opening_variants["recent_census_shape"] = alternate_opening

    rows, groups, parameters = [], [], {}
    for ident, value in schedules.items():
        record = schedule_record(value)
        try:
            scenario_method = (
                age_info["alternative_opening_method"] if ident in opening_variants else method
            )
            scenario = list(
                project(
                    code,
                    opening_variants.get(ident, opening),
                    {ident: record},
                    closing,
                    horizon,
                    scenario_method,
                )
            )
        except ValueError as error:
            limitations.append(f"Scenario {ident} infeasible: {error}")
            continue
        for period, stock in scenario:
            year = int(period["reference_date"][:4])
            period["arrivals"] = sum(
                period.pop(f"{scope}_arrivals") for scope in ("domestic", "international")
            )
            period["departures"] = sum(
                period.pop(f"{scope}_departures") for scope in ("domestic", "international")
            )
            rows.append(period)
            groups.extend(stock_rows(code, ident, year, stock, Value.CONDITIONAL_SCENARIO))
        parameters[ident] = {
            **{key: val for key, val in record.items() if key != "flows"},
            "combined_arrivals_by_age": value.flows["domestic_arrivals"],
            "combined_departures_by_age": value.flows["domestic_departures"],
            "opening_method": scenario_method,
            "migration_origins": migration_cases[ident],
        }
    diagnostics, flags = jump_off(panel, rows, code, closing)
    limitations.extend(flags)
    for name, items in parameters.items():
        balance = round(
            fsum(items["combined_arrivals_by_age"]) - fsum(items["combined_departures_by_age"]), 8
        )
        items["migration_balance"] = balance
        items["outside_observed_migration_range"] = bool(
            observed_range and not observed_range[0] <= balance <= observed_range[1]
        )
    endpoints = {
        r["scenario"]: r["closing_population"]
        for r in rows
        if r["reference_date"] == f"{horizon}-12-31"
    }
    if "recent_census_shape" in endpoints and "recent" in endpoints:
        age_info["horizon_population_difference"] = (
            endpoints["recent_census_shape"] - endpoints["recent"]
        )
        age_info["horizon_age_group_differences"] = {
            band: (
                next(
                    r["population"]
                    for r in groups
                    if r["scenario_or_method"] == "recent_census_shape"
                    and r["age_group"] == band
                    and r["sex"] == "all"
                    and r["reference_date"] == f"{horizon}-12-31"
                )
                - next(
                    r["population"]
                    for r in groups
                    if r["scenario_or_method"] == "recent"
                    and r["age_group"] == band
                    and r["sex"] == "all"
                    and r["reference_date"] == f"{horizon}-12-31"
                )
            )
            for band in ("school_6_14", "working_age_15_64", "age_65_plus", "age_85_plus")
        }
    return (
        rows,
        groups,
        {
            "opening_year": closing,
            "end_year": horizon,
            "opening_method": method,
            "mortality": {**mortality_origin, **mortality_info},
            "fertility": fertility_info,
            "alternative_calibrations": alternative_fit,
            "jump_off": diagnostics,
            "age_structure": age_info,
            "migration_observed_range": observed_range,
            "migration_screening_signals": break_signals,
            "female_birth_share": newborn_share,
            "female_birth_share_basis": birth_sex_basis,
            "migration": flow_evidence,
            "scenarios": parameters,
            "limitations": limitations,
        },
        opening,
    )
