"""Checks that every domain works with the same population."""

from municipal_framework.composition_checks.base import YearlyComparison, check, verdict
from municipal_framework.domains.base import calculation
from municipal_framework.domains.fiscal import BASELINE
from municipal_framework.run_values import as_float, is_close
from municipal_framework.status_rules import Value

MISSING_PROJECTION = "demography_projection_row_unavailable"


def demography_and_housing(inputs):
    if not inputs.has("demography", "housing"):
        return None
    demography = inputs.selected["demography"]
    result = calculation("housing_demand")._housing_demography_compatibility(
        inputs.selected["housing"],
        demography,
        demography["municipality"]["code"],
        demography["opening_year"],
    )
    skipped = result.get("skipped_years", [])
    return check(
        "population_demography_housing_same_date",
        ["demography", "housing"],
        "same-date year-end annual population accepted by demography and housing",
        **verdict(result["mismatches"], limited=skipped or result["status"] == Value.UNAVAILABLE),
        reference_dates="31 December annual population in both domains; March census is not "
        "compared to year-end annual stock",
        comparable_years=result["comparable_years"],
        skipped_years=skipped,
        policy="same-date accepted population values must agree; territorial-break years are "
        "skipped rather than forced equal",
        detail=result,
    )


def _exposure_detail(finance, annual, mismatches):
    exposure = finance["exposure"]
    return {
        "mismatches": mismatches,
        "exposure_series": exposure,
        "exposure_basis": finance.get("exposure_basis"),
        "exposure_reference_date": finance.get("exposure_reference_date"),
        "demography_rate_population_basis": {
            year: {name: item.get(name) for name in ("rate_population", "denominator_basis")}
            for year, item in sorted(annual.items())
            if year in exposure
        },
    }


def finance_and_demography(inputs):
    """The population that finance divides by belongs to a date that demography knows."""
    if not inputs.has("finance", "demography"):
        return None
    annual, finance = inputs.data["demography"]["annual"], inputs.data["finance"]
    same_year = finance.get("exposure_basis") == "same_year_year_end_closing_population"
    result = YearlyComparison("finance_population_exposure", "demography_population")
    for year, value in sorted(finance["exposure"].items()):
        reference = year if same_year else year - 1
        source, place = annual.get(reference), {"year": year, "reference_year": reference}
        if source is None:
            result.skip("demography_population_unavailable", **place)
        elif source["territorial_break"]:
            result.skip("territorial_break_reference_not_comparable", **place)
        else:
            years = {"finance_year": year, "demography_reference_year": reference}
            result.compare(year, value, source["population"], **years)
    return check(
        "population_finance_exposure_same_reference_date",
        ["finance", "demography"],
        "finance dated population exposure versus demography annual population at the same "
        "reference date",
        **result.result(),
        reference_dates="finance dated year-end population exposure at 31 December Y versus "
        "demography year-end population at 31 December Y"
        if same_year
        else "legacy finance accounting-entity exposure for finance year Y compared to demography "
        "year-end population at 31 December Y-1 (1 January Y reference)",
        checked_years=[item["year"] for item in result.skipped] + result.comparable,
        policy="official dated population exposure is distinct from mid-year rate denominators; "
        "same reference-date values are reconciled and territorial breaks skipped",
        detail=_exposure_detail(finance, annual, result.mismatches),
    )


def _projected_on_first_january(demography, scenario, year):
    """The projected population at the start of the year, and the year whose end it is."""
    if year == demography["opening_year"] + 1:
        row, field = demography["projection"].get((scenario, year)), "opening_population"
    else:
        row, field = demography["projection"].get((scenario, year - 1)), "closing_population"
    return row[field] if row else None


def fiscal_and_demography(inputs):
    if not inputs.has("fiscal", "demography"):
        return None
    demography, rows = inputs.data["demography"], inputs.data["fiscal"]["by_scenario_year"]
    result = YearlyComparison("fiscal_population_input", "demography_population")
    for (scenario, year), row in sorted(rows.items()):
        if scenario == BASELINE:
            continue
        value, place = as_float(row.get("population_input")), {"scenario": scenario, "year": year}
        if value is None:
            result.skip("fiscal_population_input_unavailable", **place)
            continue
        expected = _projected_on_first_january(demography, scenario, year)
        if expected is None:
            result.skip(MISSING_PROJECTION, **place)
            continue
        years = {"fiscal_year": year, "demography_reference_year": year - 1}
        result.compare(year, value, expected, scenario=scenario, **years)
    return check(
        "population_fiscal_demography_scenarios",
        ["fiscal", "demography"],
        "fiscal scenario population_input versus demography projection opening/closing population "
        "at the same 1 January reference instant",
        **result.result(),
        reference_dates="fiscal year Y population_input dated Y-01-01 equals demography projection "
        "closing population for Y-1 (or opening population for first fiscal year)",
        checked_years={row["year"] for row in rows.values()},
        policy="fiscal scenario populations must trace to the selected demographic scenario "
        "projection, not an independent population assumption",
        detail={"mismatches": result.mismatches},
    )


def _demand_comparison(demography, demand):
    """The population of housing demand against the projection, and the last compared year."""
    opening_year, source_years = demography["opening_year"], []
    result = YearlyComparison("housing_demand_population", "demography_population")
    for (scenario, year), value in sorted(demand["population"].items()):
        if scenario == "constant_population":
            source_years = [opening_year]
            expected = demography["annual"].get(opening_year, {}).get("population")
        else:
            source_years = [year]
            row = demography["projection"].get((scenario, year))
            expected = row["closing_population"] if row else None
        if expected is None:
            result.skip(MISSING_PROJECTION, scenario=scenario, year=year)
        else:
            result.compare(year, value, expected, scenario=scenario, year=year)
    result.mismatches += [
        {
            "scenario": item["scenario"],
            "year": item["year"],
            "reason": "housing_demand_combination_population_conflict",
            "detail": item,
        }
        for item in demand["population_conflicts"]
    ]
    return result, source_years


def demand_and_demography(inputs):
    if not inputs.has("housing-demand", "demography"):
        return None
    demand = inputs.data["housing-demand"]
    result, source_years = _demand_comparison(inputs.data["demography"], demand)
    return check(
        "population_housing_demand_demography_scenarios",
        ["housing-demand", "demography"],
        "housing-demand scenario population versus demography projection closing population for "
        "the same calendar year",
        **result.result(),
        reference_dates="housing-demand year Y population uses demography projection 31 December Y "
        "closing population; constant_population baseline equals observed opening population",
        checked_years={year for _scenario, year in demand["population"]},
        policy="conditional household/dwelling scenarios must use the validated demographic "
        "population path without fabricating or double-counting migration",
        detail={
            "mismatches": result.mismatches[:50],
            "mismatch_count": len(result.mismatches),
            "source_years": source_years,
        },
    )


def fiscal_and_demand(inputs):
    if not inputs.has("fiscal", "housing-demand"):
        return None
    rows = inputs.data["fiscal"]["by_scenario_year"]
    population = inputs.data["housing-demand"]["population"]
    first = inputs.selected["fiscal"]["first_fiscal_year"]
    result = YearlyComparison("fiscal_population_input", "housing_demand_population")
    for (scenario, year), row in sorted(rows.items()):
        value = as_float(row.get("population_input"))
        if scenario == BASELINE or value is None or year <= first:
            continue
        place = {
            "scenario": scenario,
            "fiscal_year": year,
            "housing_demand_reference_year": year - 1,
        }
        expected = population.get((scenario, year - 1))
        if expected is None:
            result.skip("housing_demand_previous_year_population_unavailable", **place)
        else:
            result.compare(year, value, expected, **place)
    return check(
        "population_fiscal_housing_demand_scenario_inputs",
        ["fiscal", "housing-demand"],
        "fiscal year Y population_input versus housing-demand year Y-1 population for the same "
        "demographic scenario",
        **result.result(),
        reference_dates="fiscal year Y input is dated Y-01-01; housing-demand year Y-1 population "
        "is the 31 December Y-1 closing stock",
        checked_years={year for _scenario, year in rows},
        policy="both conditional domains must use the same validated demographic scenario "
        "population path at matching dates",
        detail={"mismatches": result.mismatches},
    )


def _fiscal_start_mismatches(rows, first_year, observed):
    values = [
        (row.get("scenario"), as_float(row.get("population_input")))
        for (_scenario, year), row in rows.items()
        if year == first_year
    ]
    return [
        {
            "field": "first_fiscal_year_population_input",
            "scenario": scenario,
            "expected": observed,
            "observed": value,
        }
        for scenario, value in values
        if None not in (value, observed) and not is_close(value, observed)
    ]


def _projection_start_mismatches(demography, observed):
    first = demography["opening_year"] + 1
    rows = {name: demography["projection"].get((name, first)) for name in demography["scenarios"]}
    return [
        {
            "field": "projection_opening_population",
            "scenario": name,
            "expected": observed,
            "observed": row["opening_population"],
        }
        for name, row in sorted(rows.items())
        if row and observed is not None and not is_close(row["opening_population"], observed)
    ]


def common_baseline(inputs):
    """Every scenario starts from the last observed population."""
    if not inputs.has("demography", "fiscal"):
        return None
    demography = inputs.data["demography"]
    observed = demography["annual"].get(demography["opening_year"], {}).get("population")
    baseline = as_float(inputs.part("fiscal", "parameters").get("baseline_population"))
    values = {
        "demography_opening_population": observed,
        "fiscal_baseline_population": baseline,
    }
    mismatches = []
    if None in (observed, baseline) or not is_close(observed, baseline):
        mismatches.append({"field": "fiscal_baseline_population", **values})
    mismatches += _fiscal_start_mismatches(
        inputs.data["fiscal"]["by_scenario_year"],
        inputs.selected["fiscal"]["first_fiscal_year"],
        observed,
    )
    mismatches += _projection_start_mismatches(demography, observed)
    return check(
        "scenario_population_baseline",
        ["demography", "fiscal"],
        "observed opening population, projected scenario opening populations and fiscal baseline "
        "population agree",
        **verdict(mismatches),
        policy="all conditional scenarios start from the same validated observed opening "
        "population",
        detail={"values": values, "mismatches": mismatches},
    )


def census_and_annual(inputs):
    """The census and the year-end population differ by definition, so they are only shown."""
    if not inputs.has("housing-demand", "demography"):
        return None
    baseline = inputs.part("housing-demand", "parameters").get("baseline_observed") or {}
    census = as_float(baseline.get("population_2021"))
    annual = inputs.data["demography"]["annual"].get(2021, {}).get("population")
    known = None not in (census, annual)
    return check(
        "census_vs_annual_reference_dates",
        ["housing-demand", "demography"],
        "Census 2021 usual-residence stock at 26 March 2021 versus annual year-end population at "
        "31 December 2021",
        "legitimate_methodological_difference" if known else "unavailable",
        reference_dates="census 2021-03-26; annual population 2021-12-31",
        policy="different reference dates and census definitions are legitimate methodological "
        "differences and are never forced to agree",
        detail={
            "census_population_2021": census,
            "census_reference_date": "2021-03-26",
            "demography_annual_2021_population": annual,
            "demography_annual_reference_date": "2021-12-31",
            "difference": census - annual if known else None,
            "equality_not_required": True,
        },
    )
