"""Peer selection, comparative statistics and evidence for municipal finance."""

import csv
from math import fsum
from statistics import quantiles

from municipal_framework.domain_statuses import PeerSelection
from municipal_framework.periods import peer_members

PEER_MEMBER_FIELDS = (
    "start_year",
    "end_year",
    "selection_mode",
    "cohort",
    "year",
    "municipality_code",
    "municipality",
    "district",
    "orp_name",
    "baseline_population",
    "population",
)
COMPARISON_FIELDS = (
    "year",
    "cohort",
    "metric",
    "label_cs",
    "unit",
    "definition",
    "focus_value",
    "peer_count_eligible",
    "peer_count_observed",
    "peer_count_missing",
    "peer_count_invalid",
    "peer_count_no_financial_record",
    "peer_count_metric_missing",
    "peer_min",
    "peer_p25",
    "peer_median",
    "peer_p75",
    "peer_max",
    "focus_percentile_rank",
    "base_year",
)
PERIOD_SUMMARY_FIELDS = (
    "requested_start_year",
    "requested_end_year",
    "start_year",
    "end_year",
    "years_included",
    "years_contiguous",
    "years_required",
    "cohort",
    "metric",
    "label_cs",
    "unit",
    "definition",
    "focus_value",
    "focus_years_observed",
    "peer_count_eligible",
    "peer_count_observed",
    "peer_count_missing",
    "peer_count_invalid",
    "peer_count_incomplete_years",
    "peer_count_no_value",
    "peer_min",
    "peer_p25",
    "peer_median",
    "peer_p75",
    "peer_max",
    "focus_percentile_rank",
    "base_year",
)
PEER_VALIDATION_FIELDS = (
    "year",
    "municipality_code",
    "municipality",
    "cohorts",
    "population_exposure",
    "population_reference_date",
    "monitor_entity_id",
    "ico",
    "financial_year_processed",
    "financial_year_status",
    "financial_year_reason",
    "validation_status",
    "validation_reason",
    "audit_checked",
    "audit_passed",
    "audit_skipped",
    "audit_failed",
    "audit_possible_rounding",
    "audit_skipped_reasons",
)


def metric_specs(base_year):
    """Return comparison indicators using the same annual definitions for all municipalities."""
    return (
        {
            "key": "total_revenue_per_capita_real",
            "field": f"total_revenue_per_capita_{base_year}",
            "unit": "CZK per person",
            "label_cs": f"Celkové příjmy na obyvatele (reálné, ceny {base_year})",
            "definition": (
                "Consolidated total revenue divided by ČSÚ 31 December population, "
                f"deflated to prices of {base_year} by annual CPI"
            ),
            "source_templates": ("monitor_finm_{year}", "csu_population", "csu_cpi"),
        },
        {
            "key": "total_expenditure_per_capita_real",
            "field": f"total_expenditure_per_capita_{base_year}",
            "unit": "CZK per person",
            "label_cs": f"Celkové výdaje na obyvatele (reálné, ceny {base_year})",
            "definition": (
                "Consolidated total expenditure divided by ČSÚ 31 December population, "
                f"deflated to prices of {base_year} by annual CPI"
            ),
            "source_templates": ("monitor_finm_{year}", "csu_population", "csu_cpi"),
        },
        {
            "key": "current_revenue_per_capita_real",
            "field": f"current_revenue_per_capita_{base_year}",
            "unit": "CZK per person",
            "label_cs": f"Běžné příjmy na obyvatele (reálné, ceny {base_year})",
            "definition": (
                "Current revenue divided by ČSÚ 31 December population, "
                f"deflated to prices of {base_year} by annual CPI"
            ),
            "source_templates": ("monitor_finm_{year}", "csu_population", "csu_cpi"),
        },
        {
            "key": "current_expenditure_per_capita_real",
            "field": f"current_expenditure_per_capita_{base_year}",
            "unit": "CZK per person",
            "label_cs": f"Běžné výdaje na obyvatele (reálné, ceny {base_year})",
            "definition": (
                "Current expenditure divided by ČSÚ 31 December population, "
                f"deflated to prices of {base_year} by annual CPI"
            ),
            "source_templates": ("monitor_finm_{year}", "csu_population", "csu_cpi"),
        },
        {
            "key": "operating_balance_per_capita_real",
            "field": f"operating_balance_per_capita_{base_year}",
            "unit": "CZK per person",
            "label_cs": f"Provozní saldo na obyvatele (reálné, ceny {base_year})",
            "definition": (
                "Operating balance divided by ČSÚ 31 December population, "
                f"deflated to prices of {base_year} by annual CPI"
            ),
            "source_templates": ("monitor_finm_{year}", "csu_population", "csu_cpi"),
        },
        {
            "key": "operating_balance_after_principal_per_capita_real",
            "field": f"operating_balance_after_principal_per_capita_{base_year}",
            "unit": "CZK per person",
            "label_cs": (
                f"Provozní saldo po splátkách jistiny na obyvatele (reálné, ceny {base_year})"
            ),
            "definition": (
                "Operating balance after principal repayments divided by ČSÚ 31 December "
                f"population, deflated to prices of {base_year} by annual CPI"
            ),
            "source_templates": ("monitor_finm_{year}", "csu_population", "csu_cpi"),
        },
        {
            "key": "capital_expenditure_per_capita_real",
            "field": f"capital_expenditure_per_capita_{base_year}",
            "unit": "CZK per person",
            "label_cs": f"Kapitálové výdaje na obyvatele (reálné, ceny {base_year})",
            "definition": (
                "Capital expenditure divided by ČSÚ 31 December population, "
                f"deflated to prices of {base_year} by annual CPI"
            ),
            "source_templates": ("monitor_finm_{year}", "csu_population", "csu_cpi"),
        },
        {
            "key": "operating_margin_pct",
            "field": "operating_margin_pct",
            "unit": "percent",
            "label_cs": "Provozní marže (provozní saldo / běžné příjmy)",
            "definition": "100 * operating balance / current revenue",
            "source_templates": ("monitor_finm_{year}",),
        },
        {
            "key": "debt_pct_current_revenue",
            "field": "debt_pct_current_revenue",
            "unit": "percent",
            "label_cs": "Vybraný dluh / běžné příjmy",
            "definition": (
                "100 * selected-account debt balance / current revenue; only when all "
                "selected debt accounts are observed and non-null"
            ),
            "source_templates": ("monitor_rozv_{year}", "monitor_finm_{year}"),
        },
        {
            "key": "debt_service_pct_current_revenue",
            "field": "debt_service_pct_current_revenue",
            "unit": "percent",
            "label_cs": "Dluhová služba / běžné příjmy",
            "definition": "100 * debt service / current revenue",
            "source_templates": ("monitor_finm_{year}",),
        },
        {
            "key": "debt_balance_per_capita_real",
            "field": f"debt_balance_per_capita_{base_year}",
            "unit": "CZK per person",
            "label_cs": f"Vybraný dluh na obyvatele (reálné, ceny {base_year})",
            "definition": (
                "Selected-account debt balance divided by ČSÚ 31 December population, "
                f"deflated to prices of {base_year} by annual CPI; only when debt is complete"
            ),
            "source_templates": ("monitor_rozv_{year}", "csu_population", "csu_cpi"),
        },
    )


def adaptive_population_band(focus_population):
    """Deterministic 50%-150% multiplicative band around the focus reference population."""
    if focus_population is None or focus_population <= 0:
        return None
    lower = max(1, focus_population // 2)
    upper = (3 * focus_population + 1) // 2
    if lower >= upper:
        return None
    return [lower, upper], {
        "id": "multiplicative_50_150_v1",
        "version": "1",
        "lower_factor": 0.5,
        "upper_factor": 1.5,
        "rounding": "floor_lower_ceil_upper",
    }


def select_peers(
    population_table,
    directory,
    focus_code,
    first,
    last,
    *,
    mode,
    explicit_codes=None,
    low=None,
    high=None,
):
    years = range(first, last + 1)
    years_list = list(years)
    baseline_year = first - 1
    reference_date = f"{baseline_year}-12-31"
    if mode == "none":
        return {
            "mode": "none",
            "method": None,
            "primary_cohort": None,
            "cohorts": {},
            "peer_codes": [],
            "population_band": None,
            "band_source": None,
            "band_rule": None,
            "focus_population": None,
            "focus_reference_date": None,
            "baseline_year": None,
            "baseline_reference_date": None,
            "selection_status": PeerSelection.DISABLED,
            "exclusions": {"focus_municipality_excluded": True},
            "fallback": None,
            "notes": [],
            "cohort_counts_by_year": {},
        }
    if mode == "explicit":
        codes = sorted(set(explicit_codes or []))
        memberships = {"explicit": {year: set(codes) for year in years_list}}
        return {
            "mode": "explicit",
            "method": "explicit_list",
            "primary_cohort": "explicit",
            "cohorts": memberships,
            "peer_codes": codes,
            "population_band": None,
            "band_source": None,
            "band_rule": None,
            "focus_population": population_table.get(focus_code, {}).get(baseline_year),
            "focus_reference_date": reference_date,
            "baseline_year": None,
            "baseline_reference_date": None,
            "selection_status": PeerSelection.OK,
            "exclusions": {"focus_municipality_excluded": True},
            "fallback": None,
            "notes": ["Explicit peer list; population band not applied."],
            "cohort_counts_by_year": {
                "explicit": {str(year): len(codes) for year in years_list}
            },
        }
    if mode != "auto":
        raise ValueError("Peer selection mode must be auto, explicit or none")
    user_band = low is not None or high is not None
    if user_band and (low is None or high is None):
        raise ValueError("Specify both peer population band limits or neither")
    if user_band:
        if not isinstance(low, int) or not isinstance(high, int) or low <= 0 or high <= 0:
            raise ValueError("Peer population band limits must be positive integers")
        if low >= high:
            raise ValueError("Peer population band minimum must be below maximum")
        resolved_band = [low, high]
        band_source = "user"
        band_rule = {"id": "user_supplied", "version": "1"}
        method = "user_size_band"
        focus_population = population_table.get(focus_code, {}).get(baseline_year)
        selection_status = PeerSelection.OK
        notes = []
    else:
        focus_population = population_table.get(focus_code, {}).get(baseline_year)
        if focus_population is not None and focus_population <= 0:
            focus_population = None
        adaptive = adaptive_population_band(focus_population)
        band_source = "adaptive"
        method = "adaptive_size_band"
        if adaptive is None:
            resolved_band = None
            band_rule = {
                "id": "multiplicative_50_150_v1",
                "version": "1",
                "lower_factor": 0.5,
                "upper_factor": 1.5,
                "rounding": "floor_lower_ceil_upper",
            }
            selection_status = PeerSelection.MISSING_POPULATION
            notes = [
                "Focus baseline population is unavailable; no fallback band was substituted."
            ]
        else:
            resolved_band, band_rule = adaptive
            selection_status = PeerSelection.OK
            notes = []
    if selection_status != PeerSelection.OK:
        return {
            "mode": "auto",
            "method": method,
            "primary_cohort": "fixed",
            "cohorts": {"fixed": {year: set() for year in years_list},
                        "dynamic": {year: set() for year in years_list}},
            "peer_codes": [],
            "population_band": None,
            "band_source": band_source,
            "band_rule": band_rule,
            "focus_population": focus_population,
            "focus_reference_date": reference_date,
            "baseline_year": baseline_year,
            "baseline_reference_date": reference_date,
            "selection_status": selection_status,
            "exclusions": {"focus_municipality_excluded": True},
            "fallback": None,
            "notes": notes,
            "cohort_counts_by_year": {
                "fixed": {str(year): 0 for year in years_list},
                "dynamic": {str(year): 0 for year in years_list},
            },
        }
    needed_years = range(first - 1, last + 1)
    annual = {}
    for code in sorted(directory):
        if code == focus_code:
            continue
        by_year = population_table.get(code, {})
        observations = {
            year: {"population": by_year[year]}
            for year in needed_years
            if year in by_year and by_year[year] is not None and by_year[year] > 0
        }
        if observations:
            annual[code] = observations
    dynamic, fixed = peer_members(annual, focus_code, resolved_band[0], resolved_band[1], years)
    memberships = {
        "fixed": {year: set(fixed[year]) for year in years_list},
        "dynamic": {year: set(dynamic[year]) for year in years_list},
    }
    peer_codes = sorted(set().union(*(memberships["fixed"].values()),
                                    *(memberships["dynamic"].values())))
    return {
        "mode": "auto",
        "method": method,
        "primary_cohort": "fixed",
        "cohorts": memberships,
        "peer_codes": peer_codes,
        "population_band": resolved_band,
        "band_source": band_source,
        "band_rule": band_rule,
        "focus_population": focus_population,
        "focus_reference_date": reference_date,
        "baseline_year": baseline_year,
        "baseline_reference_date": reference_date,
        "selection_status": selection_status,
        "exclusions": {"focus_municipality_excluded": True},
        "fallback": None,
        "notes": notes,
        "cohort_counts_by_year": {
            cohort: {str(year): len(codes) for year, codes in sorted(by_year.items())}
            for cohort, by_year in memberships.items()
        },
    }

def peer_member_rows(
    selection,
    population_table,
    directory,
    focus_code,
    first,
    last,
):
    rows = []
    for cohort, by_year in selection["cohorts"].items():
        for year in sorted(by_year):
            for code in sorted(by_year[year]):
                if code == focus_code:
                    continue
                place = directory.get(code, {})
                rows.append(
                    {
                        "start_year": first,
                        "end_year": last,
                        "selection_mode": selection["mode"],
                        "cohort": cohort,
                        "year": year,
                        "municipality_code": code,
                        "municipality": place.get("name"),
                        "district": place.get("district"),
                        "orp_name": place.get("orp_name"),
                        "baseline_population": population_table.get(code, {}).get(first - 1),
                        "population": population_table.get(code, {}).get(year),
                    }
                )
    return rows


def actual_index(rows):
    index = {}
    for row in rows:
        if row["budget_stage"] != "actual":
            continue
        index.setdefault(row["municipality_code"], {})[int(row["year"])] = row
    return index


def _number(value):
    if value is None:
        return None
    return round(float(value), 6)


def _distribution(values):
    numbers = sorted(float(value) for value in values)
    if not numbers:
        return {
            "peer_min": None,
            "peer_p25": None,
            "peer_median": None,
            "peer_p75": None,
            "peer_max": None,
        }
    if len(numbers) == 1:
        quartiles = [numbers[0]] * 3
    else:
        quartiles = quantiles(numbers, n=4, method="inclusive")
    return {
        "peer_min": _number(numbers[0]),
        "peer_p25": _number(quartiles[0]),
        "peer_median": _number(quartiles[1]),
        "peer_p75": _number(quartiles[2]),
        "peer_max": _number(numbers[-1]),
    }


def percentile_rank(focus_value, peer_values):
    if focus_value is None or not peer_values:
        return None
    numeric = [float(value) for value in peer_values]
    focus = float(focus_value)
    lower = sum(value < focus for value in numeric)
    equal = sum(value == focus for value in numeric)
    return round(100 * (lower + 0.5 * equal) / len(numeric), 6)


def comparison_rows(
    focus_code,
    focus_rows,
    peer_rows,
    selection,
    years,
    base_year,
    invalid_peer_years=None,
):
    invalid = set(invalid_peer_years or ())
    focus_index = actual_index(focus_rows).get(focus_code, {})
    peer_index = actual_index(peer_rows)
    specs = metric_specs(base_year)
    rows = []
    for year in sorted(years):
        focus_row = focus_index.get(year)
        for cohort, by_year in selection["cohorts"].items():
            members = sorted(by_year.get(year, set()))
            for spec in specs:
                focus_value = focus_row.get(spec["field"]) if focus_row else None
                peer_values = []
                invalid_count = 0
                no_record = 0
                metric_missing = 0
                for code in members:
                    if (code, year) in invalid:
                        invalid_count += 1
                        continue
                    peer_row = peer_index.get(code, {}).get(year)
                    if peer_row is None:
                        no_record += 1
                        continue
                    value = peer_row.get(spec["field"])
                    if value is None:
                        metric_missing += 1
                        continue
                    peer_values.append(value)
                distribution = _distribution(peer_values)
                eligible = len(members)
                observed = len(peer_values)
                rows.append(
                    {
                        "year": year,
                        "cohort": cohort,
                        "metric": spec["key"],
                        "label_cs": spec["label_cs"],
                        "unit": spec["unit"],
                        "definition": spec["definition"],
                        "focus_value": _number(focus_value),
                        "peer_count_eligible": eligible,
                        "peer_count_observed": observed,
                        "peer_count_missing": eligible - observed,
                        "peer_count_invalid": invalid_count,
                        "peer_count_no_financial_record": no_record,
                        "peer_count_metric_missing": metric_missing,
                        **distribution,
                        "focus_percentile_rank": percentile_rank(focus_value, peer_values),
                        "base_year": base_year,
                    }
                )
    return rows


def period_summary_rows(
    focus_code,
    focus_rows,
    peer_rows,
    selection,
    years,
    base_year,
    invalid_peer_years=None,
    requested_first=None,
    requested_last=None,
):
    years = sorted(years)
    if not years:
        return []
    invalid = set(invalid_peer_years or ())
    requested_first = years[0] if requested_first is None else requested_first
    requested_last = years[-1] if requested_last is None else requested_last
    years_included = ";".join(map(str, years))
    years_contiguous = years == list(range(years[0], years[-1] + 1))
    focus_index = actual_index(focus_rows).get(focus_code, {})
    peer_index = actual_index(peer_rows)
    specs = metric_specs(base_year)
    rows = []
    for cohort, by_year in selection["cohorts"].items():
        if not all(year in by_year for year in years):
            continue
        members = sorted(set.intersection(*(set(by_year[year]) for year in years)))
        for spec in specs:
            focus_values = [
                focus_index.get(year, {}).get(spec["field"]) for year in years
            ]
            focus_observed = sum(value is not None for value in focus_values)
            focus_value = (
                fsum(float(value) for value in focus_values) / len(years)
                if focus_observed == len(years)
                else None
            )
            peer_values = []
            invalid_count = 0
            incomplete = 0
            no_value = 0
            for code in members:
                if any((code, year) in invalid for year in years):
                    invalid_count += 1
                    continue
                values = [
                    peer_index.get(code, {}).get(year, {}).get(spec["field"])
                    for year in years
                ]
                if all(value is not None for value in values):
                    peer_values.append(fsum(float(value) for value in values) / len(years))
                elif any(value is not None for value in values):
                    incomplete += 1
                else:
                    no_value += 1
            distribution = _distribution(peer_values)
            eligible = len(members)
            observed = len(peer_values)
            rows.append(
                {
                    "requested_start_year": requested_first,
                    "requested_end_year": requested_last,
                    "start_year": years[0],
                    "end_year": years[-1],
                    "years_included": years_included,
                    "years_contiguous": years_contiguous,
                    "years_required": len(years),
                    "cohort": cohort,
                    "metric": spec["key"],
                    "label_cs": spec["label_cs"],
                    "unit": spec["unit"],
                    "definition": (
                        "Mean of annual values over the identical complete included years "
                        f"({years_included}); municipality included only when every included "
                        "year is observed. " + spec["definition"]
                    ),
                    "focus_value": _number(focus_value),
                    "focus_years_observed": focus_observed,
                    "peer_count_eligible": eligible,
                    "peer_count_observed": observed,
                    "peer_count_missing": eligible - observed,
                    "peer_count_invalid": invalid_count,
                    "peer_count_incomplete_years": incomplete,
                    "peer_count_no_value": no_value,
                    **distribution,
                    "focus_percentile_rank": percentile_rank(focus_value, peer_values),
                    "base_year": base_year,
                }
            )
    return rows


def _selection_source_ids(selection):
    if selection.get("mode") == "auto":
        return ["municipal_territories", "csu_population", "monitor_ucjed"]
    if selection.get("mode") == "explicit":
        return ["municipal_territories", "monitor_ucjed"]
    return []


def comparison_evidence(
    comparison_rows,
    period_rows,
    selection,
    base_year,
    latest_year,
    coverage_status=None,
):
    specs = {spec["key"]: spec for spec in metric_specs(base_year)}
    selection_sources = _selection_source_ids(selection)
    findings = []
    for row in comparison_rows:
        if row["year"] != latest_year:
            continue
        spec = specs[row["metric"]]
        cohort = row["cohort"].upper()
        metric = row["metric"].upper().replace("_", "-")
        direct_sources = [
            template.format(year=row["year"]) for template in spec["source_templates"]
        ]
        combined_sources = list(dict.fromkeys([*direct_sources, *selection_sources]))
        provenance = {
            "direct_source_ids": direct_sources,
            "selection_source_ids": selection_sources,
            "source_ids": combined_sources,
            "selection_mode": selection.get("mode"),
            "membership_file": "peer_members.csv",
            "membership_reference": {
                "file": "peer_members.csv",
                "cohort": row["cohort"],
                "year": row["year"],
            },
            "selection_reference": {
                "file": "validation.json",
                "field": "peer_comparison",
            },
            "coverage_status": coverage_status,
        }
        if row["peer_median"] is not None:
            findings.append(
                {
                    "id": f"FIN-PEER-MEDIAN-{cohort}-{metric}-{row['year']}",
                    "kind": "calculated",
                    "year": row["year"],
                    "cohort": row["cohort"],
                    "metric": row["metric"],
                    "value": row["peer_median"],
                    "file": "peer_comparison.csv",
                    "field": "peer_median",
                    "unit": row["unit"],
                    "peer_count_eligible": row["peer_count_eligible"],
                    "peer_count_observed": row["peer_count_observed"],
                    "peer_count_invalid": row["peer_count_invalid"],
                    "focus_value": row["focus_value"],
                    "definition": (
                        "Median of peer values for the same year and identical indicator "
                        f"definition; {row['definition']}"
                    ),
                    **provenance,
                }
            )
        if row["focus_percentile_rank"] is not None:
            findings.append(
                {
                    "id": f"FIN-PEER-RANK-{cohort}-{metric}-{row['year']}",
                    "kind": "calculated",
                    "year": row["year"],
                    "cohort": row["cohort"],
                    "metric": row["metric"],
                    "value": row["focus_percentile_rank"],
                    "file": "peer_comparison.csv",
                    "field": "focus_percentile_rank",
                    "unit": "percentile_rank_0_100",
                    "peer_count_observed": row["peer_count_observed"],
                    "peer_count_invalid": row["peer_count_invalid"],
                    "focus_value": row["focus_value"],
                    "formula": "100 * (count lower + 0.5 * count equal) / n",
                    **provenance,
                }
            )
    primary = selection.get("primary_cohort")
    for row in period_rows:
        if row["cohort"] != primary:
            continue
        metric = row["metric"].upper().replace("_", "-")
        spec = specs[row["metric"]]
        direct_sources = []
        for template in spec["source_templates"]:
            if "{year}" in template:
                direct_sources.extend(
                    template.format(year=year)
                    for year in range(row["start_year"], row["end_year"] + 1)
                )
            else:
                direct_sources.append(template)
        combined_sources = list(dict.fromkeys([*direct_sources, *selection_sources]))
        provenance = {
            "direct_source_ids": direct_sources,
            "selection_source_ids": selection_sources,
            "source_ids": combined_sources,
            "selection_mode": selection.get("mode"),
            "membership_file": "peer_members.csv",
            "membership_reference": {
                "file": "peer_members.csv",
                "cohort": row["cohort"],
                "requested_start_year": row["requested_start_year"],
                "requested_end_year": row["requested_end_year"],
                "years_included": row["years_included"],
            },
            "selection_reference": {
                "file": "validation.json",
                "field": "peer_comparison",
            },
            "coverage_status": coverage_status,
        }
        if row["peer_median"] is not None:
            findings.append(
                {
                    "id": (
                        f"FIN-PEER-PERIOD-MEDIAN-{row['start_year']}-{row['end_year']}-"
                        f"{metric}"
                    ),
                    "kind": "calculated",
                    "start_year": row["start_year"],
                    "end_year": row["end_year"],
                    "years_included": row["years_included"],
                    "requested_start_year": row["requested_start_year"],
                    "requested_end_year": row["requested_end_year"],
                    "cohort": row["cohort"],
                    "metric": row["metric"],
                    "value": row["peer_median"],
                    "file": "peer_period_summary.csv",
                    "field": "peer_median",
                    "unit": row["unit"],
                    "peer_count_eligible": row["peer_count_eligible"],
                    "peer_count_observed": row["peer_count_observed"],
                    "peer_count_invalid": row["peer_count_invalid"],
                    "focus_value": row["focus_value"],
                    **provenance,
                }
            )
        if row["focus_percentile_rank"] is not None:
            findings.append(
                {
                    "id": (
                        f"FIN-PEER-PERIOD-RANK-{row['start_year']}-{row['end_year']}-"
                        f"{metric}"
                    ),
                    "kind": "calculated",
                    "start_year": row["start_year"],
                    "end_year": row["end_year"],
                    "years_included": row["years_included"],
                    "requested_start_year": row["requested_start_year"],
                    "requested_end_year": row["requested_end_year"],
                    "cohort": row["cohort"],
                    "metric": row["metric"],
                    "value": row["focus_percentile_rank"],
                    "file": "peer_period_summary.csv",
                    "field": "focus_percentile_rank",
                    "unit": "percentile_rank_0_100",
                    "peer_count_observed": row["peer_count_observed"],
                    "peer_count_invalid": row["peer_count_invalid"],
                    "focus_value": row["focus_value"],
                    "formula": "100 * (count lower + 0.5 * count equal) / n",
                    **provenance,
                }
            )
    return findings


def write_table(path, fields, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(fields))
        writer.writeheader()
        writer.writerows(rows)
