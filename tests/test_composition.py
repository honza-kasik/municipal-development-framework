import csv
import hashlib
import json
import shutil
from pathlib import Path

import pytest

from municipal_framework import (
    composition,
    dependencies,
    finance,
    fiscal_scenarios,
    fiscal_summary,
    housing_demand,
    housing_summary,
    run_values,
)

CODE = "111111"
NAME = "Testov"
DISTRICT = "Okres Test"
ORP = "ORP Test"
MUNICIPALITY = {"code": CODE, "name": NAME, "district": DISTRICT, "orp_name": ORP}


def _write_csv(path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(fields), extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _hashes(result_dir):
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(result_dir.iterdir())
        if path.is_file()
    }


def _build_run(root, name, result_name, files, fingerprint, state, extra=None):
    run_dir = Path(root) / name
    result = run_dir / "results" / result_name
    result.mkdir(parents=True, exist_ok=True)
    for filename, content in files.items():
        path = result / filename
        if isinstance(content, (dict, list)):
            _write_json(path, content)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(str(content), encoding="utf-8")
    checkpoint = {
        "state": state,
        "fingerprint": fingerprint,
        "validation_status": state,
        "analytical_fingerprint": fingerprint,
        "result_directory": f"results/{result_name}",
        "files": _hashes(result),
    }
    if extra:
        checkpoint.update(extra)
    _write_json(run_dir / "checkpoint.json", checkpoint)
    return run_dir, result


def _projection_population(scenario, year, opening_year=2025, opening=1000.0):
    delta_years = year - opening_year
    if delta_years <= 0:
        return opening
    if scenario in {"recent", "long"}:
        return opening + 10.0 * delta_years
    if scenario in {"stress", "zero"}:
        return opening - 10.0 * delta_years
    return opening + 5.0 * delta_years


def _projection_rows(scenarios, opening_year=2025, end_year=2030):
    rows = []
    for scenario in scenarios:
        for year in range(opening_year + 1, end_year + 1):
            rows.append(
                {
                    "municipality_code": CODE,
                    "scenario": scenario,
                    "reference_date": f"{year}-12-31",
                    "baseline_method": "synthetic",
                    "opening_population": _projection_population(
                        scenario, year - 1, opening_year
                    ),
                    "closing_population": _projection_population(
                        scenario, year, opening_year
                    ),
                    "unit": "people_or_events",
                    "status": "conditional_scenario",
                }
            )
    return rows


def make_demography(
    workspace,
    name="demography",
    *,
    fingerprint="d" * 64,
    opening_year=2025,
    end_year=2030,
    scenarios=("recent", "stress"),
    findings=None,
    sources=None,
    execution_metadata=None,
    state="complete_with_projection_limitations",
    municipality=None,
    population_by_year=None,
    extra_files=None,
):
    municipality = municipality or MUNICIPALITY
    code = municipality["code"]
    population_by_year = population_by_year or {}
    if findings is None:
        findings = [
            {
                "id": "POP-END",
                "kind": "observed",
                "year": opening_year,
                "value": 1000.0,
                "source_ids": ["mos_2025"],
            }
        ]
    scenarios = list(scenarios)
    annual_fields = [
        "municipality_code",
        "year",
        "population",
        "territorial_break",
        "census_break",
        "rate_population",
        "denominator_basis",
    ]
    annual_rows = []
    for year in range(2021, opening_year + 1):
        annual_rows.append(
            {
                "municipality_code": code,
                "year": year,
                "population": population_by_year.get(year, 1000.0),
                "territorial_break": "False",
                "census_break": "False",
                "rate_population": population_by_year.get(year, 1000.0),
                "denominator_basis": "published_midyear",
            }
        )
    files = {
        "annual.csv": "\n".join(
            [
                ",".join(annual_fields),
                *[
                    ",".join(str(row.get(field, "")) for field in annual_fields)
                    for row in annual_rows
                ],
            ]
        )
        + "\n",
        "projection.csv": (
            "municipality_code,scenario,reference_date,opening_population,"
            "closing_population,unit,status\n"
            + "\n".join(
                f"{row['municipality_code']},{row['scenario']},{row['reference_date']},"
                f"{row['opening_population']},{row['closing_population']},people_or_events,"
                "conditional_scenario"
                for row in _projection_rows(scenarios, opening_year, end_year)
            )
            + "\n"
        ),
        "projection_groups.csv": (
            "municipality_code,scenario_or_method,reference_date,resolution,"
            "age_group,sex,population,unit,status\n"
        ),
        "opening_stock.csv": "sex,age,population\nmale,0,1000\n",
        "scenario_parameters.json": {
            "opening_year": opening_year,
            "end_year": end_year,
            "scenarios": {name: {} for name in scenarios},
            "limitations": [],
        },
        "validation.json": {
            "status": state,
            "municipality": municipality,
            "issues": [],
            "unavailable_sources": {},
            "limitations": [],
        },
        "evidence.json": {
            "municipality": municipality,
            "findings": findings or [],
            "status": state,
        },
        "sources.json": {
            "verified_objects": sources
            if sources is not None
            else {
                "mos_territories": {
                    "url": "https://example.test/mos_uzemi.csv",
                    "sha256": "a" * 64,
                    "reference_period": "test",
                },
                "mos_2025": {
                    "url": "https://example.test/mos_2025.csv",
                    "sha256": "b" * 64,
                    "reference_period": "test",
                },
            },
            "unavailable": {},
        },
        "run_identity.json": {
            "request": {
                "municipality": municipality,
                "first": 2021,
                "last": opening_year,
                "horizon": end_year,
                "backtest": False,
            }
        },
        "report.md": "# demografie\n",
    }
    if extra_files:
        files.update(extra_files)
    if execution_metadata is not None:
        files["execution.json"] = execution_metadata
    return _build_run(
        workspace / "runs",
        name,
        fingerprint,
        files,
        fingerprint,
        state,
        extra={"execution_metadata_file": "execution.json"}
        if execution_metadata is not None
        else None,
    )


def make_finance(
    workspace,
    name="finance",
    *,
    fingerprint="f" * 64,
    last_year=2025,
    findings=None,
    sources=None,
    exposure=1000.0,
    state="complete_with_limitations",
):
    annual_fields = [
        "municipality_code",
        "year",
        "budget_stage",
        "population_exposure",
        "tax_revenue_czk_nominal",
        "total_revenue_czk_nominal",
        "total_expenditure_czk_nominal",
        "operating_balance_czk_nominal",
        "debt_balance_czk_nominal",
    ]
    files = {
        "annual.csv": "\n".join(
            [
                ",".join(annual_fields),
                f"{CODE},{last_year},actual,{int(exposure)},2000000,3000000,2800000,500000,400000",
            ]
        )
        + "\n",
        "parameters.json": {
            "municipality": MUNICIPALITY,
            "population_exposure_by_year": {str(last_year): exposure},
            "accounting_entities": [],
        },
        "validation.json": {
            "status": state,
            "municipality": MUNICIPALITY,
            "price_index": {"name": "ČSÚ CPI", "base_year": last_year},
            "population_exposure": {
                "source_id": "csu_population",
                "reference_date": "31 December (closing stock)",
                "by_year": {str(last_year): exposure},
            },
            "classification": {"version": "1.0.0"},
            "issues": [],
            "limitations": [],
        },
        "evidence.json": {
            "municipality": MUNICIPALITY,
            "status": state,
            "findings": findings
            if findings is not None
            else [
                {
                    "id": f"FIN-REVENUE-{last_year}",
                    "kind": "observed",
                    "year": last_year,
                    "value": 3000000,
                    "source_id": "monitor_finm_2025",
                    "field": "total_revenue_czk_nominal",
                }
            ],
        },
        "sources.json": {
            "verified_objects": sources
            if sources is not None
            else {
                "monitor_finm_2025": {
                    "url": "https://example.test/monitor_2025.csv",
                    "sha256": "c" * 64,
                    "reference_period": "test",
                }
            },
            "unavailable": {},
        },
        "run_identity.json": {
            "request": {
                "municipality": MUNICIPALITY,
                "first": 2010,
                "last": last_year,
                "price_base_year": last_year,
                "classification": {"version": "1.0.0"},
            }
        },
        "report.md": "# finance\n",
    }
    return _build_run(
        workspace / "runs",
        name,
        fingerprint,
        files,
        fingerprint,
        state,
    )


def make_rud(
    workspace,
    name="rud",
    *,
    fingerprint="r" * 64,
    reference_year=2026,
    state="complete_with_limitations",
    findings=None,
):
    period_id = f"rud-145-2026:{reference_year}-01-01..{reference_year}-12-15"
    period_fields = [
        "municipality_code",
        "period_id",
        "regime_id",
        "allocation_year",
        "period_start",
        "period_end",
        "decree_number",
        "population",
        "published_share_main_pct",
        "recomputed_share_main_pct",
        "modelled_total_shared_tax_revenue_czk",
        "modelled_total_shared_tax_revenue_status",
    ]
    files = {
        "periods.csv": "\n".join(
            [
                ",".join(period_fields),
                f"{CODE},{period_id},rud-145-2026,{reference_year},{reference_year}-01-01,"
                f"{reference_year}-12-15,145/2026 Sb.,1000,0.071230,0.071230,100000000,modelled",
            ]
        )
        + "\n",
        "model_basis.csv": "period_id,year,status\n",
        "observed_annual.csv": "municipality_code,year\n",
        "marginals.csv": "municipality_code,period_id\n",
        "observed_tax_items.csv": "municipality_code,year\n",
        "tax_base_comparison.csv": "year\n",
        "parameters.json": {
            "municipality": MUNICIPALITY,
            "legal_framework": {"title": "Zákon č. 243/2000 Sb."},
            "regimes": [
                {
                    "id": "rud-145-2026",
                    "allocation_year": reference_year,
                    "calculation_enabled": True,
                    "reference_dates": {"population": f"{reference_year}-01-01"},
                }
            ],
        },
        "validation.json": {
            "status": state,
            "municipality": MUNICIPALITY,
            "issues": [],
            "limitations": [],
            "periods_processed": [period_id],
            "model_tax_base": {
                "source_id": "fa_statutory_gross_revenue",
                "source_verification": {
                    "status": "resolved_documented_scope_differences"
                },
                "comparison_covers_model_years": True,
            },
        },
        "evidence.json": {
            "municipality": MUNICIPALITY,
            "status": state,
            "findings": findings
            if findings is not None
            else [
                {
                    "id": f"RUD-STATUTORY-SHARE-{period_id}",
                    "kind": "statutory_share",
                    "status": "validated",
                    "value": 0.07123,
                    "source_ids": ["rud_decree_145_2026", "act_243_2000_2026_09"],
                }
            ],
        },
        "sources.json": {
            "verified_objects": {
                "rud_decree_145_2026": {
                    "url": "https://example.test/decree.html",
                    "sha256": "d" * 64,
                    "reference_period": "test",
                },
                "act_243_2000_2026_09": {
                    "url": "https://example.test/act.html",
                    "sha256": "e" * 64,
                    "reference_period": "test",
                },
                "fa_statutory_gross_revenue": {
                    "url": "https://example.test/fa.xlsx",
                    "sha256": "f" * 63 + "0",
                    "reference_period": "test",
                },
            },
            "unavailable": {},
        },
        "run_identity.json": {
            "request": {
                "municipality": MUNICIPALITY,
                "first": reference_year,
                "last": reference_year,
                "as_of_date": f"{reference_year}-12-15",
                "periods": [{"period_id": period_id, "regime_id": "rud-145-2026"}],
            }
        },
        "report.md": "# RUD\n",
    }
    return _build_run(
        workspace / "runs",
        name,
        fingerprint,
        files,
        fingerprint,
        state,
    )


def make_housing(
    workspace,
    name="housing",
    *,
    fingerprint="h" * 64,
    opening_year=2025,
    first_year=2011,
    last_year=None,
    demography_fingerprint="d" * 64,
    findings=None,
    sources=None,
    state="complete_with_limitations",
    population_by_year=None,
):
    last_year = last_year or opening_year
    population_by_year = population_by_year or {}
    annual_fields = [
        "municipality_code",
        "year",
        "population",
        "population_status",
        "completed_dwellings",
        "completion_status",
        "status",
        "housing_method_break",
        "territorial_break",
    ]
    rows = []
    for year in range(2021, opening_year + 1):
        rows.append(
            {
                "municipality_code": CODE,
                "year": year,
                "population": population_by_year.get(year, 1000.0),
                "population_status": "verified",
                "completed_dwellings": 5.0,
                "completion_status": "verified",
                "status": "verified",
                "housing_method_break": "False",
                "territorial_break": "False",
            }
        )
    files = {
        "annual_construction.csv": "\n".join(
            [
                ",".join(annual_fields),
                *[
                    ",".join(str(row.get(field, "")) for field in annual_fields)
                    for row in rows
                ],
            ]
        )
        + "\n",
        "census_dwellings.csv": "\n".join(
            [
                "municipality_code,metric,dimension_codes,value,status",
                f'{CODE},dwelling_occupancy,"{{""category"": ""}}",100,observed',
                f'{CODE},dwelling_occupancy,"{{""category"": ""1""}}",90,observed',
                f'{CODE},dwelling_occupancy,"{{""category"": ""52""}}",10,observed',
            ]
        )
        + "\n",
        "census_households.csv": "municipality_code,metric,value,status\n",
        "census_housing_characteristics.csv": "municipality_code,metric,value,status\n",
        "census_building_age.csv": "municipality_code,metric,value,status\n",
        "historical_census.csv": (
            "municipality_code,census_year,indicator,definition,value,status,reference_date\n"
            f"{CODE},2021,population,usual_residence,9104,observed,C20210326\n"
        ),
        "parameters.json": {
            "municipality": MUNICIPALITY,
            "first_year": first_year,
            "last_year": last_year,
            "dependencies": {
                "demography": {
                    "fingerprint": demography_fingerprint,
                    "state": "complete_with_projection_limitations",
                }
            },
        },
        "validation.json": {
            "status": state,
            "municipality": MUNICIPALITY,
            "issues": [],
            "limitations": [],
        },
        "evidence.json": {
            "municipality": MUNICIPALITY,
            "status": state,
            "findings": findings or [],
        },
        "sources.json": {
            "verified_objects": sources
            if sources is not None
            else {
                "sldb21_byty_obydlenost": {
                    "url": "https://example.test/sldb21_dwellings.csv",
                    "sha256": "1" * 64,
                    "reference_period": "2021",
                }
            },
            "source_state": {},
            "demography": {
                "fingerprint": demography_fingerprint,
                "state": "complete_with_projection_limitations",
            },
        },
        "run_identity.json": {
            "parameters": {
                "municipality": MUNICIPALITY,
                "first_year": first_year,
                "last_year": last_year,
            },
            "dependency": {
                "demography": {
                    "fingerprint": demography_fingerprint,
                    "state": "complete_with_projection_limitations",
                }
            },
        },
        "report.md": "# housing\n",
    }
    return _build_run(
        workspace / "runs",
        name,
        fingerprint,
        files,
        fingerprint,
        state,
    )


def make_fiscal(
    workspace,
    name="fiscal",
    *,
    fingerprint="u" * 64,
    demography_fingerprint="d" * 64,
    finance_fingerprint="f" * 64,
    rud_fingerprint="r" * 64,
    first_year=2026,
    last_year=2030,
    tax_base_year=2025,
    scenarios=("recent", "stress"),
    population_overrides=None,
    horizon_overrides=None,
    regime_id="rud-145-2026",
    findings=None,
    state="complete_with_limitations",
    extra_files=None,
):
    scenarios = list(scenarios)
    population_overrides = population_overrides or {}
    horizon_overrides = horizon_overrides or {}
    annual_fields = [
        "scenario",
        "year",
        "status",
        "population_input",
        "population_reference_date",
        "tax_base_year",
        "legislative_assumption_status",
        "cumulative_difference_vs_constant_population_czk",
    ]
    annual_rows = []
    for scenario in scenarios:
        for year in range(first_year, last_year + 1):
            if year == first_year:
                projected = _projection_population(scenario, year - 1)
            else:
                projected = _projection_population(scenario, year - 1)
            projected = population_overrides.get((scenario, year), projected)
            annual_rows.append(
                {
                    "scenario": scenario,
                    "year": year,
                    "status": "exact",
                    "population_input": projected,
                    "population_reference_date": f"{year}-01-01",
                    "tax_base_year": tax_base_year,
                    "legislative_assumption_status": "hypothetical_not_guaranteed_future_law",
                    "cumulative_difference_vs_constant_population_czk": 1000000.0,
                }
            )
    horizon_fields = [
        "scenario",
        "first_year",
        "last_year",
        "baseline_population",
        "final_population_input",
        "cumulative_revenue_czk",
        "cumulative_constant_population_baseline_revenue_czk",
        "cumulative_demographic_effect_czk",
        "cumulative_demographic_effect_lower_czk",
        "cumulative_demographic_effect_upper_czk",
        "status",
        "legislative_assumption_status",
    ]
    horizon_rows = []
    for scenario in [*scenarios, "constant_population_baseline"]:
        horizon_rows.append(
            {
                "scenario": scenario,
                "first_year": first_year,
                "last_year": last_year,
                "baseline_population": 1000.0,
                "final_population_input": horizon_overrides.get(
                    scenario, _projection_population(scenario, last_year - 1)
                ),
                "cumulative_revenue_czk": 5000000.0,
                "cumulative_constant_population_baseline_revenue_czk": 5000000.0,
                "cumulative_demographic_effect_czk": 100000.0,
                "cumulative_demographic_effect_lower_czk": 100000.0,
                "cumulative_demographic_effect_upper_czk": 100000.0,
                "status": "exact",
                "legislative_assumption_status": "hypothetical_not_guaranteed_future_law",
            }
        )
    default_findings = [
        {
            "id": f"FISCAL-DEMOGRAPHIC-CUMULATIVE-{scenario}",
            "kind": "conditional_scenario",
            "status": "exact",
            "scenario": scenario,
            "field": "cumulative_difference_vs_constant_population_czk",
            "value": 100000.0,
            "source_ids": [
                f"demography:{demography_fingerprint}",
                f"finance:{finance_fingerprint}",
                f"rud:{rud_fingerprint}",
                "fa_statutory_gross_revenue",
                "rud_decree_145_2026",
            ],
        }
        for scenario in scenarios
    ]
    files = {
        "annual.csv": "\n".join(
            [
                ",".join(annual_fields),
                *[
                    ",".join(str(row.get(field, "")) for field in annual_fields)
                    for row in annual_rows
                ],
            ]
        )
        + "\n",
        "constant_population_baseline.csv": "year,population_input,status,cumulative_revenue_czk\n"
        + "".join(
            f"{year},1000.0,exact,{1000000.0 * (year - first_year + 1)}\n"
            for year in range(first_year, last_year + 1)
        ),
        "sensitivity.csv": "sensitivity_type,scenario\n",
        "horizon_summary.csv": "\n".join(
            [
                ",".join(horizon_fields),
                *[
                    ",".join(str(row.get(field, "")) for field in horizon_fields)
                    for row in horizon_rows
                ],
            ]
        )
        + "\n",
        "effects_summary.csv": "scenario,effect_type\n",
        "tax_base_comparison.csv": "year\n",
        "parameters.json": {
            "municipality": MUNICIPALITY,
            "analytical_contract_version": fiscal_summary.CONTRACT_VERSION,
            "first_fiscal_year": first_year,
            "last_fiscal_year": last_year,
            "tax_base_year": tax_base_year,
            "requested_to": None,
            "horizon_clipped_to_requested_to": False,
            "baseline_population": 1000.0,
            "dependencies": {
                dependency: {
                    "selected": {
                        "fingerprint": fp,
                        "state": "complete_with_limitations",
                    }
                }
                for dependency, fp in (
                    ("demography", demography_fingerprint),
                    ("finance", finance_fingerprint),
                    ("rud", rud_fingerprint),
                )
            },
            "limitations": [],
        },
        "validation.json": {
            "status": state,
            "municipality": MUNICIPALITY,
            "years": {
                "first_fiscal_year": first_year,
                "last_fiscal_year": last_year,
                "tax_base_year": tax_base_year,
            },
            "legislation": {
                "selected_regime_id": regime_id,
                "decree_number": "145/2026 Sb.",
                "assumption": "conditional future legislation",
            },
            "finance_baseline": {
                "price_index": {"name": "ČSÚ CPI", "base_year": tax_base_year}
            },
            "issues": [],
            "limitations": [],
        },
        "evidence.json": {
            "municipality": MUNICIPALITY,
            "status": state,
            "findings": findings if findings is not None else default_findings,
        },
        "sources.json": {
            "dependency_fingerprints": {
                "demography": {"fingerprint": demography_fingerprint},
                "finance": {"fingerprint": finance_fingerprint},
                "rud": {"fingerprint": rud_fingerprint},
            },
            "source_objects_used": {
                "fa_statutory_gross_revenue": "f" * 63 + "0",
                "rud_decree_145_2026": "d" * 64,
            },
            "municipality": MUNICIPALITY,
        },
        "run_identity.json": {
            "parameters": {"municipality": MUNICIPALITY},
            "dependencies": {
                "demography": {"fingerprint": demography_fingerprint},
                "finance": {"fingerprint": finance_fingerprint},
                "rud": {"fingerprint": rud_fingerprint},
            },
        },
        "report.md": "# fiscal\n",
    }
    if extra_files:
        files.update(extra_files)
    return _build_run(
        workspace / "runs",
        name,
        fingerprint,
        files,
        fingerprint,
        state,
    )


def make_housing_demand(
    workspace,
    name="housing-demand",
    *,
    fingerprint="q" * 64,
    demography_fingerprint="d" * 64,
    housing_fingerprint="h" * 64,
    opening_year=2025,
    horizon_year=2030,
    scenarios=("recent", "stress"),
    population_overrides=None,
    findings=None,
    state="complete_with_limitations",
):
    scenarios = list(scenarios)
    population_overrides = population_overrides or {}
    if findings is None:
        findings = [
            {
                "id": f"HDB-SCENARIO-{scenarios[0]}_reference_reference-HORIZON-GROSS-CONSTRUCTION",
                "kind": "conditional_scenario",
                "scenario": scenarios[0],
                "status": "validated_with_limitations",
                "value": 25.0,
            }
        ]
    annual_fields = [
        "scenario_id",
        "demographic_scenario",
        "assumption_profile",
        "stock_scenario",
        "year",
        "status",
        "population",
        "households",
        "occupied_dwellings",
        "cumulative_gross_new_construction",
    ]
    annual_rows = []
    horizon_fields = [
        "scenario_id",
        "demographic_scenario",
        "assumption_profile",
        "stock_scenario",
        "opening_year",
        "horizon_year",
        "status",
        "opening_population",
        "horizon_population",
        "horizon_households",
        "horizon_occupied_dwellings",
        "additional_occupied_requirement",
        "cumulative_gross_new_construction",
        "required_average_annual_construction",
        "required_average_annual_construction_per_1000_population",
        "historical_mean_annual_completions",
        "historical_mean_intensity_per_1000",
    ]
    horizon_rows = []
    for scenario in scenarios:
        for year in range(opening_year + 1, horizon_year + 1):
            population = population_overrides.get(
                (scenario, year), _projection_population(scenario, year)
            )
            annual_rows.append(
                {
                    "scenario_id": f"{scenario}|reference|reference",
                    "demographic_scenario": scenario,
                    "assumption_profile": "reference",
                    "stock_scenario": "reference",
                    "year": year,
                    "status": "conditional_scenario",
                    "population": population,
                    "households": population / 2.0,
                    "occupied_dwellings": population / 2.2,
                    "cumulative_gross_new_construction": 10.0,
                }
            )
        horizon_rows.append(
            {
                "scenario_id": f"{scenario}|reference|reference",
                "demographic_scenario": scenario,
                "assumption_profile": "reference",
                "stock_scenario": "reference",
                "analytical_contract_version": housing_summary.CONTRACT_VERSION,
                "opening_year": opening_year,
                "horizon_year": horizon_year,
                "status": "conditional_scenario",
                "opening_population": 1000.0,
                "horizon_population": _projection_population(scenario, horizon_year),
                "horizon_households": 550.0,
                "horizon_occupied_dwellings": 500.0,
                "additional_occupied_requirement": 20.0,
                "cumulative_gross_new_construction": 25.0,
                "required_average_annual_construction": 5.0,
                "required_average_annual_construction_per_1000_population": 4.0,
                "historical_mean_annual_completions": 4.0,
                "historical_mean_intensity_per_1000": 4.0,
            }
        )
    files = {}
    required_extra = {
        "baseline_stock.csv": ["field", "value"],
        "baseline_assumptions.csv": ["field", "value"],
        "household_structure.csv": ["field", "value"],
        "building_age_structure.csv": ["field", "value"],
        "historical_construction_intensity.csv": ["field", "value"],
        "constant_population_baseline.csv": ["field", "value"],
        "constant_occupancy_density_baseline.csv": ["field", "value"],
        "construction_requirements.csv": ["field", "value"],
        "housing_stock_development.csv": ["field", "value"],
        "replacement_activation_scenarios.csv": ["field", "value"],
        "construction_comparison.csv": ["field", "value"],
        "construction_supply_annual.csv": ["field", "value"],
        "migration_scenario_comparison.csv": ["field", "value"],
        "population_target_scenarios.csv": ["field", "value"],
        "sensitivity.csv": ["field", "value"],
        "sensitivity_definitions.csv": ["field", "value"],
        "scenario_definitions.csv": ["field", "value"],
        "historical_intensity_comparison.csv": ["field", "value"],
    }
    for filename, fields in required_extra.items():
        files[filename] = ",".join(fields) + "\n"
    files["demand_scenarios_annual.csv"] = "\n".join(
        [
            ",".join(annual_fields),
            *[
                ",".join(str(row.get(field, "")) for field in annual_fields)
                for row in annual_rows
            ],
        ]
    ) + "\n"
    files["horizon_summary.csv"] = "\n".join(
        [
            ",".join(horizon_fields),
            *[
                ",".join(str(row.get(field, "")) for field in horizon_fields)
                for row in horizon_rows
            ],
        ]
    ) + "\n"
    demographic_scenarios = {
        scenario: {"status": "available"} for scenario in scenarios
    }
    demographic_scenarios["constant_population"] = {
        "status": "available_constant_population_baseline"
    }
    files.update(
        {
            "parameters.json": {
                "municipality": MUNICIPALITY,
                "analytical_contract_version": housing_summary.CONTRACT_VERSION,
                "opening_year": opening_year,
                "horizon_year": horizon_year,
                "requested_to": None,
                "horizon_clipped": False,
                "dependencies": {
                    "demography": {
                        "fingerprint": demography_fingerprint,
                        "state": "complete_with_projection_limitations",
                        "validation_status": "complete_with_projection_limitations",
                    },
                    "housing": {
                        "fingerprint": housing_fingerprint,
                        "state": "complete_with_limitations",
                        "validation_status": "complete_with_limitations",
                    },
                },
                "normalized_assumptions": {},
                "demographic_scenarios": demographic_scenarios,
                "household_pace": {},
                "baseline_profile": "reference",
                "baseline_stock_scenario": "reference",
                "preferred_demographic_scenario": scenarios[0],
                "baseline_observed": {
                    "dwellings_total": 100,
                    "dwellings_occupied": 90,
                    "dwellings_unoccupied": 10,
                    "households_total": 80,
                    "households_single_person": 20,
                    "household_members": 180,
                    "residents_in_dwellings": 190,
                    "population_2021": 2000,
                },
                "opening_stock_bridge": {"census_stock": 100},
                "historical_construction_intensity": {
                    "completion_status": "limited",
                    "excluded_years": [2025],
                },
            },
            "validation.json": {
                "status": state,
                "municipality": MUNICIPALITY,
                "issues": [],
                "limitations": [],
                "baseline": {
                    "units": {
                        "population": "persons",
                        "households": "households",
                        "dwellings": "dwellings",
                        "household_size": "members per household",
                        "residents_per_occupied_dwelling": "persons per occupied dwelling",
                    },
                    "cross_domain_population_reconciliation": {
                        "status": "consistent"
                    },
                    "opening_stock_bridge_breaks": {
                        "method_break_years": [2025],
                    },
                },
                "stock_flow_identities": {"status": "passed"},
            },
            "evidence.json": {
                "municipality": MUNICIPALITY,
                "status": state,
                "findings": findings or [],
            },
            "sources.json": {
                "municipality": MUNICIPALITY,
                "dependencies": {
                    "demography": {
                        "fingerprint": demography_fingerprint,
                        "analytical_files": {},
                    },
                    "housing": {
                        "fingerprint": housing_fingerprint,
                        "analytical_files": {},
                    },
                },
                "dependency_references": [
                    f"demography:{demography_fingerprint}",
                    f"housing:{housing_fingerprint}",
                ],
                "source_hashes": {"demography": {}, "housing": {}},
            },
            "run_identity.json": {
                "parameters": {"municipality": MUNICIPALITY},
                "dependencies": {
                    "demography": {"fingerprint": demography_fingerprint},
                    "housing": {"fingerprint": housing_fingerprint},
                },
            },
            "report.md": "# housing demand\n",
        }
    )
    assert set(files) == housing_demand.ANALYTICAL_OUTPUT_FILES
    return _build_run(
        workspace / "runs",
        name,
        fingerprint,
        files,
        fingerprint,
        state,
    )


def _composition_result(out):
    result = list((Path(out) / "results").iterdir())[0]
    return result, json.loads((result / "manifest.json").read_text())


def test_dependency_graph_closure_topological_order_and_cycle_detection():
    assert dependencies.dependency_closure(["fiscal"]) == (
        "demography",
        "finance",
        "rud",
        "fiscal",
    )
    assert dependencies.dependency_closure(["housing-demand"]) == (
        "demography",
        "housing",
        "housing-demand",
    )
    assert dependencies.dependency_closure(["finance"]) == ("finance",)
    assert dependencies.topological_order(
        dependencies.dependency_closure(["fiscal"])
    ) == ["demography", "finance", "rud", "fiscal"]
    assert dependencies.normalize_domains("housing_demand, demography") == (
        "demography",
        "housing-demand",
    )
    assert dependencies.normalize_domains(["spatial", "spatial_planning", "spatial_capacity"]) == (
        "spatial",
        "spatial-planning",
        "spatial-capacity",
    )
    assert dependencies.dependency_closure(["spatial-capacity"]) == (
        "spatial",
        "spatial-planning",
        "spatial-capacity",
    )
    assert dependencies.dependency_closure(["spatial-capacity", "housing-demand"]) == (
        "demography",
        "housing",
        "housing-demand",
        "spatial",
        "spatial-planning",
        "spatial-capacity",
    )
    with pytest.raises(ValueError, match="Unsupported analytical domain"):
        dependencies.normalize_domains(["unknown-domain"])
    graph = {
        "a": {"dependencies": ("b",)},
        "b": {"dependencies": ("a",)},
    }
    check = dependencies.validate_dependency_graph(graph)
    assert check["status"] == "failed"
    assert check["cycle"] == ["a", "b", "a"]
    with pytest.raises(ValueError, match="Dependency graph is invalid"):
        dependencies.dependency_closure(["a"], contracts=graph)
    with pytest.raises(ValueError, match="Dependency graph is invalid"):
        dependencies.topological_order(["a"], contracts=graph)


def test_arbitrary_subsets_composition_manifest_consistency_and_reused_runs(tmp_path):
    denv = tmp_path / "workspace"
    make_demography(denv)
    make_finance(denv)
    make_rud(denv)
    make_fiscal(denv)
    make_housing(denv)
    make_housing_demand(denv)
    # A separate workspace would also work; this composition uses only selected subsets.
    finance_only, reused = composition.run(
        NAME,
        district=DISTRICT,
        domains=["finance"],
        runs_root=denv / "runs",
        out=tmp_path / "finance-only",
        offline=True,
    )
    assert reused is False
    result, manifest = _composition_result(tmp_path / "finance-only")
    assert manifest["request"]["selected_domains"] == ["finance"]
    assert manifest["request"]["roles"] == {"finance": "requested"}
    assert manifest["status"] == "complete_with_limitations"
    assert manifest["publication_approval"] == "pending"
    assert "finance" in manifest["domains"]
    # The same selected analytical input yields identical analytical outputs across
    # execution modes and workspace paths; only execution.json changes.
    copied = tmp_path / "other-workspace"
    shutil.copytree(denv / "runs", copied / "runtime" / "runs")
    other, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["finance"],
        runs_root=copied / "runtime" / "runs",
        out=tmp_path / "finance-only-other",
        offline=False,
        execute_missing=False,
    )
    other_result, other_manifest = _composition_result(tmp_path / "finance-only-other")
    assert other["analytical_fingerprint"] == finance_only["analytical_fingerprint"]
    assert other_manifest["domains"]["finance"]["analytical_fingerprint"] == (
        manifest["domains"]["finance"]["analytical_fingerprint"]
    )
    for name in composition.ANALYTICAL_OUTPUT_FILES:
        assert (result / name).read_bytes() == (other_result / name).read_bytes()
    assert json.loads((result / "execution.json").read_text()) != json.loads(
        (other_result / "execution.json").read_text()
    )
    # Checkpoint reuse and tamper/extra-file recovery.
    reused_cp, reused_flag = composition.run(
        NAME,
        district=DISTRICT,
        domains=["finance"],
        runs_root=denv / "runs",
        out=tmp_path / "finance-only",
        offline=True,
    )
    assert reused_flag is True
    (result / "manifest.json").write_text("tampered\n", encoding="utf-8")
    recovered_cp, recovered_flag = composition.run(
        NAME,
        district=DISTRICT,
        domains=["finance"],
        runs_root=denv / "runs",
        out=tmp_path / "finance-only",
        offline=True,
    )
    assert recovered_flag is False
    assert recovered_cp["fingerprint"] == finance_only["fingerprint"]
    extra = result / "unexpected.txt"
    extra.write_text("extra\n", encoding="utf-8")
    _, extra_flag = composition.run(
        NAME,
        district=DISTRICT,
        domains=["finance"],
        runs_root=denv / "runs",
        out=tmp_path / "finance-only",
        offline=True,
    )
    assert extra_flag is False
    assert not extra.exists()


def test_all_domain_composition_links_scenarios_and_checks_consistency(tmp_path):
    make_demography(tmp_path)
    make_finance(tmp_path)
    make_rud(tmp_path)
    make_fiscal(tmp_path)
    make_housing(tmp_path)
    make_housing_demand(tmp_path)
    checkpoint, reused = composition.run(
        NAME,
        district=DISTRICT,
        domains=("demography", "finance", "rud", "housing", "fiscal", "housing-demand"),
        runs_root=tmp_path / "runs",
        out=tmp_path / "composed",
        offline=True,
    )
    assert reused is False
    assert checkpoint["state"] == "complete_with_limitations"
    result, manifest = _composition_result(tmp_path / "composed")
    assert set(manifest["request"]["selected_domains"]) == {
        "demography",
        "finance",
        "rud",
        "housing",
        "fiscal",
        "housing-demand",
    }
    assert manifest["failed_domains"] == {}
    assert manifest["cross_domain_consistency"]["contradictions"] == []
    statuses = {
        check["check_id"]: check["status"]
        for check in manifest["cross_domain_consistency"]["checks"]
    }
    assert statuses["municipality_identity"] == "consistent"
    assert statuses["population_fiscal_demography_scenarios"] == "consistent"
    assert statuses["population_housing_demand_demography_scenarios"] == "consistent"
    assert statuses["population_fiscal_housing_demand_scenario_inputs"] == "consistent"
    assert statuses["scenario_horizons"] == "consistent"
    assert statuses["statistical_units_and_denominators"] == "consistent"
    assert statuses["census_vs_annual_reference_dates"] == (
        "legitimate_methodological_difference"
    )
    assert statuses["legislative_and_future_law_assumptions"] == "consistent"
    assert len(manifest["scenario_linkage"]) == 2
    link = next(row for row in manifest["scenario_linkage"] if row["scenario"] == "recent")
    assert link["fiscal_cumulative_demographic_effect_czk"] == "100000.0"
    assert link["housing_demand_additional_occupied_requirement"] == "20.0"
    validation = json.loads((result / "validation.json").read_text())
    assert validation["status"] == "complete_with_limitations"
    assert validation["evidence_integrity"]["status"] == "passed"
    assert validation["evidence_integrity"]["unresolved_source_references"] == []
    assert validation["source_integrity"]["status"] == "passed"
    assert validation["web_publication"] == "not_implemented"
    sources = json.loads((result / "sources.json").read_text())
    assert {
        entry["domain"]
        for entry in sources["domain_lineage"]["fiscal"]["complete_source_dependency_chain"]
    } == {"demography", "finance", "rud", "fiscal"}
    assert {
        entry["domain"]
        for entry in sources["domain_lineage"]["housing-demand"][
            "complete_source_dependency_chain"
        ]
    } == {"demography", "housing", "housing-demand"}
    evidence = json.loads((result / "evidence.json").read_text())
    ids = [finding["id"] for finding in evidence["findings"]]
    assert len(ids) == len(set(ids))
    assert any(item.startswith("demography:") for item in ids if item)
    assert any(item.startswith("housing-demand:") for item in ids if item)
    assert any(item.startswith("cross-domain:XD-LINK-RECENT") for item in ids if item)
    boundary = {
        finding["id"]: finding
        for finding in evidence["findings"]
        if finding.get("kind") == "cross_domain_interpretation_boundary"
    }
    assert "cross-domain:XD-RUD-REVENUE-NOT-NET-FISCAL-BENEFIT" in boundary
    assert "cross-domain:XD-HOUSING-CONDITIONAL-NOT-MARKET-DEMAND" in boundary
    report = (result / "report.md").read_text(encoding="utf-8")
    assert NAME in report
    assert "není čistým přínosem" in report or "nejsou čistým přínosem" in report
    assert "tržní" in report
    assert "Nejnovější použitý skutečný" in report


def test_nested_internal_runs_are_not_independent_dependencies(tmp_path):
    make_demography(tmp_path, name="demography", fingerprint="d" * 64)
    housing_dir, _ = make_housing(
        tmp_path,
        name="housing",
        fingerprint="h" * 64,
        demography_fingerprint="i" * 64,
    )
    # The housing workflow writes its private observation-only demography here.
    make_demography(housing_dir, name="demography", fingerprint="i" * 64)
    nested_created = housing_dir / "runs" / "demography"
    shutil.move(str(nested_created), str(housing_dir / "demography"))
    shutil.rmtree(housing_dir / "runs")
    independent, nested = dependencies.discover_run_directories(tmp_path / "runs")
    independent_paths = {path.as_posix() for path in independent}
    nested_paths = {path.as_posix() for path in nested}
    assert (tmp_path / "runs" / "housing").resolve().as_posix() in independent_paths
    assert (tmp_path / "runs" / "demography").resolve().as_posix() in independent_paths
    assert (housing_dir / "demography").resolve().as_posix() in nested_paths
    selected, resolution = housing_demand.resolve_dependencies(
        NAME,
        district=DISTRICT,
        runs_root=tmp_path / "runs",
    )
    assert selected["demography"]["fingerprint"] == "d" * 64
    assert selected["housing"]["fingerprint"] == "h" * 64
    assert all(
        "housing/demography" not in item.get("path", "")
        for item in resolution["rejected_candidates"]
    )
    _, manifest = _composition_result_after_run(
        composition.run(
            NAME,
            district=DISTRICT,
            domains=["demography"],
            runs_root=tmp_path / "runs",
            out=tmp_path / "out",
            offline=True,
        ),
        tmp_path / "out",
    )
    execution = json.loads(
        (
            Path(tmp_path / "out")
            / "results"
            / manifest["analytical_fingerprint"]
            / "execution.json"
        ).read_text()
    )
    assert execution["nested_internal_runs_excluded"]
    assert all(
        "housing/demography" not in item.get("path", "")
        for item in execution["rejected_candidates"]
    )
    # Fiscal dependency resolution saw only the standalone demography/finance/RUD
    # contracts and did not treat fiscal or housing outputs as malformed dependencies.
    make_finance(tmp_path)
    make_rud(tmp_path)
    make_fiscal(tmp_path)
    selected_fiscal, resolution_fiscal = fiscal_scenarios.resolve_dependencies(
        NAME, district=DISTRICT, runs_root=tmp_path / "runs"
    )
    assert selected_fiscal["demography"]["fingerprint"] == "d" * 64
    assert all(
        "housing/demography" not in item.get("path", "")
        and "fiscal" not in item.get("path", "")
        for item in resolution_fiscal["rejected_candidates"]
    )


def _composition_result_after_run(outcome, out):
    checkpoint, _ = outcome
    result = Path(out) / "results" / checkpoint["fingerprint"]
    return result, json.loads((result / "manifest.json").read_text())


def test_missing_dependencies_partial_failure_and_automatic_execution(tmp_path, monkeypatch):
    denv = tmp_path / "incomplete"
    make_demography(denv)
    make_rud(denv)  # finance missing; fiscal requested cannot be built offline
    checkpoint, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["fiscal"],
        runs_root=denv / "runs",
        out=tmp_path / "partial",
        offline=True,
    )
    assert checkpoint["state"] == "partial_failure"
    result, manifest = _composition_result(tmp_path / "partial")
    assert manifest["request"]["requested_domains"] == ["fiscal"]
    assert manifest["request"]["required_domains"] == [
        "demography",
        "finance",
        "rud",
        "fiscal",
    ]
    assert manifest["request"]["selected_domains"] == ["demography", "rud"]
    assert set(manifest["failed_domains"]) == {"finance", "fiscal"}
    assert "required analytical dependency unavailable" in (
        manifest["failed_domains"]["fiscal"]["reason"]
    )
    validation = json.loads((result / "validation.json").read_text())
    scope_check = next(
        item for item in validation["checks"] if item["check"] == "domain_scope_completeness"
    )
    assert scope_check["status"] == "unavailable"
    assert any(
        item["domain"] == "finance" and item["area"] == "domain_run"
        for item in validation["unavailable_areas"]
    )
    # Successful independent domains and their evidence remain non-usable only if
    # rejected; they are preserved with explicit partial scope.
    evidence = json.loads((result / "evidence.json").read_text())
    assert all(finding["domain"] != "fiscal" for finding in evidence["findings"])
    assert all(finding["usable"] for finding in evidence["findings"])

    # Online composition calls the standard domain workflow for the missing run.
    called = {}

    def fake_finance_run(query, **kwargs):
        called.update(kwargs)
        make_finance(denv, name="finance-auto", fingerprint="9" * 64)
        return {"state": "complete_with_limitations", "fingerprint": "9" * 64}, False

    def fake_fiscal_run(query, **kwargs):
        called["fiscal"] = kwargs
        make_fiscal(
            denv,
            name="fiscal-auto",
            fingerprint="8" * 64,
            finance_fingerprint="9" * 64,
        )
        return {"state": "complete_with_limitations", "fingerprint": "8" * 64}, False

    monkeypatch.setattr("municipal_framework.finance.run", fake_finance_run)
    monkeypatch.setattr("municipal_framework.fiscal_scenarios.run", fake_fiscal_run)
    # Register the fake runs under the composition auto-run output paths expected
    # by the standard runners: build those paths through the same helper.
    missing_finance_out = run_values.run_directory(
        denv / "runs", "finance", "from-2010-through-2025"
    )
    for module in ("domains.finance", "domains.scenarios"):
        monkeypatch.setattr(
            f"municipal_framework.{module}.run_directory",
            lambda runs_root, kind, suffix: denv / "runs" / f"{kind}-auto",
        )
    del missing_finance_out
    checkpoint2, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["fiscal"],
        runs_root=denv / "runs",
        out=tmp_path / "online",
        offline=False,
        execute_missing=True,
    )
    assert checkpoint2["state"] == "complete_with_limitations"
    assert called["first"] == 2010
    assert called["last"] == 2025
    assert "fiscal" in called
    result2, manifest2 = _composition_result(tmp_path / "online")
    assert manifest2["failed_domains"] == {}


def test_explicit_overrides_reject_tampered_wrong_municipality_and_incompatible(tmp_path):
    make_demography(tmp_path)
    make_finance(tmp_path)
    make_rud(tmp_path)
    make_fiscal(tmp_path, demography_fingerprint="x" * 64)
    with pytest.raises(ValueError, match="incompatible"):
        composition.run(
            NAME,
            district=DISTRICT,
            domains=["fiscal"],
            runs_root=tmp_path / "runs",
            out=tmp_path / "out",
            overrides={"fiscal": tmp_path / "runs" / "fiscal"},
            offline=True,
        )
    # Tampered analytical file rejected for an explicit override.
    make_fiscal(tmp_path, name="fiscal-ok")
    result = next((tmp_path / "runs" / "fiscal-ok").glob("results/*"))
    (result / "annual.csv").write_text(
        (result / "annual.csv").read_text() + "\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="not a valid reusable dependency"):
        composition.run(
            NAME,
            district=DISTRICT,
            domains=["fiscal"],
            runs_root=tmp_path / "runs",
            out=tmp_path / "out2",
            overrides={"fiscal": tmp_path / "runs" / "fiscal-ok"},
            offline=True,
        )
    # Wrong municipality identity rejected explicitly.
    other = tmp_path / "other"
    make_demography(
        other,
        fingerprint="d" * 64,
        municipality={
            "code": "222222",
            "name": "Jiná",
            "district": "Okres Jiný",
            "orp_name": "ORP Jiný",
        },
    )
    with pytest.raises(ValueError, match="another municipality"):
        composition.run(
            NAME,
            district=DISTRICT,
            domains=["demography"],
            runs_root=tmp_path / "runs",
            out=tmp_path / "out3",
            overrides={"demography": other / "runs" / "demography"},
            offline=True,
        )
    # Unsupported override not in requested closure rejected rather than ignored.
    with pytest.raises(ValueError, match="not required"):
        composition.run(
            NAME,
            district=DISTRICT,
            domains=["demography"],
            runs_root=tmp_path / "runs",
            out=tmp_path / "out4",
            overrides={"rud": tmp_path / "runs" / "rud"},
            offline=True,
        )


def test_cross_domain_population_mismatch_invalidates_evidence_and_raises(tmp_path):
    make_demography(tmp_path)
    make_finance(tmp_path)
    make_rud(tmp_path)
    mismatch_rows = {
        ("recent", 2026): 1001.0,
        ("stress", 2027): 979.0,
    }
    make_fiscal(tmp_path, population_overrides=mismatch_rows)
    with pytest.raises(ValueError, match="Cross-domain composition validation failed"):
        composition.run(
            NAME,
            district=DISTRICT,
            domains=["fiscal"],
            runs_root=tmp_path / "runs",
            out=tmp_path / "out",
            offline=True,
        )
    result = list((tmp_path / "out" / "results").iterdir())[0]
    validation = json.loads((result / "validation.json").read_text())
    assert validation["status"] == "validation_failed"
    checks = {
        item["check_id"]: item for item in validation["consistency_checks"]
    }
    mismatch = checks["population_fiscal_demography_scenarios"]
    assert mismatch["status"] == "mismatch"
    assert mismatch["is_contradiction"] is True
    assert mismatch["mismatch_count"] == 2
    evidence = json.loads((result / "evidence.json").read_text())
    assert evidence["status"] == "validation_failed"
    assert all(not finding["usable"] for finding in evidence["findings"])
    assert all(finding["consumption_status"] == "rejected" for finding in evidence["findings"])
    assert all(finding.get("value") is None for finding in evidence["findings"])
    assert validation["evidence_integrity"]["all_findings_rejected_on_validation_failure"] is True


def test_housing_demand_population_mismatch_and_horizon_mismatch(tmp_path):
    make_demography(tmp_path, end_year=2030)
    make_housing(tmp_path)
    make_housing_demand(
        tmp_path,
        horizon_year=2029,
    )
    with pytest.raises(ValueError, match="incompatible"):
        composition.run(
            NAME,
            district=DISTRICT,
            domains=["housing-demand"],
            runs_root=tmp_path / "runs",
            out=tmp_path / "horizon",
            overrides={"housing-demand": tmp_path / "runs" / "housing-demand"},
            offline=True,
        )
    make_housing_demand(
        tmp_path,
        name="housing-demand-bad-pop",
        fingerprint="7" * 64,
        population_overrides={("recent", 2026): 1015.0},
    )
    with pytest.raises(ValueError, match="Cross-domain composition validation failed"):
        composition.run(
            NAME,
            district=DISTRICT,
            domains=["housing-demand"],
            runs_root=tmp_path / "runs",
            out=tmp_path / "population",
            overrides={"housing-demand": tmp_path / "runs" / "housing-demand-bad-pop"},
            offline=True,
        )
    result = list((tmp_path / "population" / "results").iterdir())[0]
    validation = json.loads((result / "validation.json").read_text())
    check = next(
        item
        for item in validation["consistency_checks"]
        if item["check_id"] == "population_housing_demand_demography_scenarios"
    )
    assert check["status"] == "mismatch"
    assert check["is_contradiction"] is True


def test_evidence_namespaces_source_dedup_and_rejected_findings_never_usable(tmp_path):
    shared_source = {
        "url": "https://example.test/mos_uzemi.csv",
        "sha256": "a" * 64,
        "reference_period": "test",
    }
    make_demography(
        tmp_path,
        findings=[
            {
                "id": "POP-END",
                "kind": "observed",
                "year": 2025,
                "value": 1000.0,
                "status": "rejected",
                "numeric_status": "rejected",
                "source_ids": ["mos_territories"],
            }
        ],
        sources={"mos_territories": shared_source, "mos_2025": shared_source},
    )
    make_finance(
        tmp_path,
        findings=[
            {
                "id": "FIN-REVENUE-2025",
                "kind": "observed",
                "year": 2025,
                "value": 3000000.0,
                "source_id": "shared_alias",
            }
        ],
        sources={"shared_alias": shared_source},
    )
    checkpoint, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["demography", "finance"],
        runs_root=tmp_path / "runs",
        out=tmp_path / "out",
        offline=True,
    )
    result, manifest = _composition_result(tmp_path / "out")
    sources = json.loads((result / "sources.json").read_text())
    assert len(sources["sources"]) == 1
    source_id = next(iter(sources["sources"]))
    obj = sources["sources"][source_id]
    assert set(obj["source_ids"]) >= {"mos_territories", "mos_2025", "shared_alias"}
    assert obj["used_by"] == ["demography", "finance"]
    assert sources["source_aliases"]["shared_alias"] == source_id
    evidence = json.loads((result / "evidence.json").read_text())
    rejected = next(item for item in evidence["findings"] if item["id"] == "demography:POP-END")
    assert rejected["original_status"] == "rejected"
    assert rejected["consumption_status"] == "rejected"
    assert rejected["usable"] is False
    assert rejected["value"] is None
    assert rejected["source_ids"] == [source_id]
    finance_finding = next(
        item for item in evidence["findings"] if item["id"] == "finance:FIN-REVENUE-2025"
    )
    assert finance_finding["source_ids"] == [source_id]
    assert finance_finding["usable"] is True
    validation = json.loads((result / "validation.json").read_text())
    assert validation["evidence_integrity"]["unresolved_source_references"] == []
    # An unresolved source id is a terminal composition integrity failure and all
    # emitted findings become rejected before raising.
    env2 = tmp_path / "badref"
    make_demography(
        env2,
        findings=[
            {
                "id": "POP-BAD",
                "kind": "observed",
                "value": 1000.0,
                "source_ids": ["missing_source"],
            }
        ],
    )
    with pytest.raises(ValueError, match="unresolved_source_references"):
        composition.run(
            NAME,
            district=DISTRICT,
            domains=["demography"],
            runs_root=env2 / "runs",
            out=tmp_path / "badref-out",
            offline=True,
        )
    bad_result = list((tmp_path / "badref-out" / "results").iterdir())[0]
    bad_validation = json.loads((bad_result / "validation.json").read_text())
    assert bad_validation["status"] == "validation_failed"
    assert bad_validation["evidence_integrity"]["unresolved_source_references"]
    bad_evidence = json.loads((bad_result / "evidence.json").read_text())
    assert all(not item["usable"] for item in bad_evidence["findings"])


def test_analytical_identity_ignores_upstream_execution_metadata_and_paths(tmp_path):
    denv = tmp_path / "a"
    make_demography(denv, execution_metadata={"invocation": {"mode": "online"}})
    make_finance(denv)
    first, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["demography", "finance"],
        runs_root=denv / "runs",
        out=tmp_path / "first",
        offline=True,
    )
    first_result, first_manifest = _composition_result(tmp_path / "first")
    # Change only upstream execution metadata in a copied workspace.
    oenv = tmp_path / "b"
    shutil.copytree(denv / "runs", oenv / "deep" / "runs")
    demo_run = oenv / "deep" / "runs" / "demography"
    cp = json.loads((demo_run / "checkpoint.json").read_text())
    demo_result = demo_run / cp["result_directory"]
    _write_json(demo_result / "execution.json", {"invocation": {"mode": "offline"}})
    cp["files"] = _hashes(demo_result)
    _write_json(demo_run / "checkpoint.json", cp)
    second, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["demography", "finance"],
        runs_root=oenv / "deep" / "runs",
        out=tmp_path / "second",
        offline=False,
        execute_missing=False,
    )
    second_result, second_manifest = _composition_result(tmp_path / "second")
    assert second["analytical_fingerprint"] == first["analytical_fingerprint"]
    assert (
        second_manifest["domains"]["demography"]["analytical_fingerprint"]
        == first_manifest["domains"]["demography"]["analytical_fingerprint"]
    )
    for name in composition.ANALYTICAL_OUTPUT_FILES:
        assert (first_result / name).read_bytes() == (second_result / name).read_bytes()
    assert (first_result / "execution.json").read_bytes() != (
        second_result / "execution.json"
    ).read_bytes()
    # Upstream checkpoint output hash tampering is rejected rather than silently reused.
    make_demography(oenv, name="tampered", fingerprint="z" * 64)
    t_result = next((oenv / "runs" / "tampered").glob("results/*"))
    (t_result / "annual.csv").write_text(
        (t_result / "annual.csv").read_text() + "\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="not a valid reusable dependency"):
        composition.run(
            NAME,
            district=DISTRICT,
            domains=["demography"],
            runs_root=oenv / "runs",
            out=tmp_path / "tampered-out",
            overrides={"demography": oenv / "runs" / "tampered"},
            offline=True,
        )


def test_failed_dependency_checkpoint_is_rejected_and_not_reused(tmp_path):
    make_demography(tmp_path)
    make_finance(tmp_path)
    failed_run = tmp_path / "runs" / "demography-failed"
    shutil.copytree(tmp_path / "runs" / "demography", failed_run)
    cp = json.loads((failed_run / "checkpoint.json").read_text())
    result = failed_run / cp["result_directory"]
    validation = json.loads((result / "validation.json").read_text())
    validation["status"] = "validation_failed"
    _write_json(result / "validation.json", validation)
    cp["state"] = "validation_failed"
    cp["validation_status"] = "validation_failed"
    cp["files"] = _hashes(result)
    _write_json(failed_run / "checkpoint.json", cp)
    with pytest.raises(ValueError, match="not a valid reusable dependency"):
        composition.run(
            NAME,
            district=DISTRICT,
            domains=["demography"],
            runs_root=tmp_path / "runs",
            out=tmp_path / "explicit",
            overrides={"demography": failed_run},
            offline=True,
        )
    shutil.rmtree(tmp_path / "runs" / "demography")
    checkpoint, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["demography", "finance"],
        runs_root=tmp_path / "runs",
        out=tmp_path / "partial",
        offline=True,
    )
    assert checkpoint["state"] == "partial_failure"
    result_dir, manifest = _composition_result(tmp_path / "partial")
    assert manifest["request"]["selected_domains"] == ["finance"]
    assert "demography" in manifest["failed_domains"]
    execution = json.loads((result_dir / "execution.json").read_text())
    assert any(
        item.get("kind") == "demography" and "state" in item.get("reason", "")
        for item in execution["rejected_candidates"]
    )
    evidence = json.loads((result_dir / "evidence.json").read_text())
    assert all(finding["domain"] != "demography" for finding in evidence["findings"])


def test_executed_and_reused_selection_modes_keep_identical_analytical_files(
    tmp_path, monkeypatch
):
    workspace = tmp_path / "executed-workspace"

    def fake_demography_run(query, **kwargs):
        run_dir, _ = make_demography(
            workspace, name="demography", fingerprint="e" * 64, end_year=2030
        )
        return json.loads((run_dir / "checkpoint.json").read_text()), False

    monkeypatch.setattr(
        "municipal_framework.demography.run", fake_demography_run
    )
    online, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["demography"],
        runs_root=workspace / "runs",
        out=tmp_path / "online",
        to=2030,
        offline=False,
        execute_missing=True,
    )
    online_result, online_manifest = _composition_result(tmp_path / "online")
    offline, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["demography"],
        runs_root=workspace / "runs",
        out=tmp_path / "offline",
        to=2030,
        offline=True,
    )
    offline_result, offline_manifest = _composition_result(tmp_path / "offline")
    assert online["analytical_fingerprint"] == offline["analytical_fingerprint"]
    assert online_manifest["domains"]["demography"]["selection"] == "selected"
    assert offline_manifest["domains"]["demography"]["selection"] == "selected"
    online_execution = json.loads((online_result / "execution.json").read_text())
    offline_execution = json.loads((offline_result / "execution.json").read_text())
    assert online_execution["dependency_resolution"]["demography"]["selection"] == "executed"
    assert offline_execution["dependency_resolution"]["demography"]["selection"] == "reused"
    for name in composition.ANALYTICAL_OUTPUT_FILES:
        assert (online_result / name).read_bytes() == (offline_result / name).read_bytes()


def test_unsupported_declared_contract_version_is_rejected(tmp_path):
    run_dir, result = make_demography(tmp_path)
    identity = json.loads((result / "run_identity.json").read_text())
    identity["contract_version"] = "99.0.0"
    _write_json(result / "run_identity.json", identity)
    cp = json.loads((run_dir / "checkpoint.json").read_text())
    cp["files"] = _hashes(result)
    _write_json(run_dir / "checkpoint.json", cp)
    with pytest.raises(ValueError, match="unsupported analytical contract version"):
        composition.run(
            NAME,
            district=DISTRICT,
            domains=["demography"],
            runs_root=tmp_path / "runs",
            out=tmp_path / "out",
            overrides={"demography": run_dir},
            offline=True,
        )


def make_history_demography(
    workspace,
    name="demography",
    *,
    fingerprint="j" * 64,
    first_year=2021,
    opening_year=2025,
    findings=None,
    state="complete_with_limitations",
):
    annual_fields = [
        "municipality_code",
        "year",
        "population",
        "territorial_break",
        "census_break",
        "rate_population",
        "denominator_basis",
    ]
    annual_rows = [
        {
            "municipality_code": CODE,
            "year": year,
            "population": 1000.0,
            "territorial_break": "False",
            "census_break": "False",
            "rate_population": 1000.0,
            "denominator_basis": "published_midyear",
        }
        for year in range(first_year, opening_year + 1)
    ]
    files = {
        "annual.csv": "\n".join(
            [
                ",".join(annual_fields),
                *[
                    ",".join(str(row.get(field, "")) for field in annual_fields)
                    for row in annual_rows
                ],
            ]
        )
        + "\n",
        "validation.json": {
            "status": state,
            "municipality": MUNICIPALITY,
            "issues": [],
            "unavailable_sources": {},
            "limitations": [],
        },
        "evidence.json": {
            "municipality": MUNICIPALITY,
            "status": state,
            "findings": findings
            if findings is not None
            else [
                {
                    "id": "POP-END",
                    "kind": "observed",
                    "year": opening_year,
                    "value": 1000.0,
                    "source_ids": ["mos_2025"],
                }
            ],
        },
        "sources.json": {
            "verified_objects": {
                "mos_2025": {
                    "url": "https://example.test/mos_2025.csv",
                    "sha256": "b" * 64,
                    "reference_period": "test",
                }
            },
            "unavailable": {},
        },
        "run_identity.json": {
            "request": {
                "municipality": MUNICIPALITY,
                "first": first_year,
                "last": opening_year,
                "horizon": None,
                "backtest": False,
            }
        },
        "mos_observations.csv": "year,indicator,value\n",
        "report.md": "# history demography\n",
    }
    return _build_run(
        workspace / "runs",
        name,
        fingerprint,
        files,
        fingerprint,
        state,
    )


def _refresh_run_checkpoint(run_dir):
    checkpoint_path = run_dir / "checkpoint.json"
    checkpoint = json.loads(checkpoint_path.read_text())
    result = run_dir / checkpoint["result_directory"]
    checkpoint["files"] = _hashes(result)
    checkpoint_path.write_text(
        json.dumps(checkpoint, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def test_requested_finance_scope_peer_options_and_actual_coverage_identity(tmp_path):
    make_finance(tmp_path)

    def run(name, **kwargs):
        checkpoint, _ = composition.run(
            NAME,
            district=DISTRICT,
            domains=["finance"],
            runs_root=tmp_path / "runs",
            out=tmp_path / name,
            offline=True,
            **kwargs,
        )
        result = tmp_path / name / "results" / checkpoint["fingerprint"]
        return (
            checkpoint,
            json.loads((result / "manifest.json").read_text()),
            json.loads((result / "validation.json").read_text()),
        )

    none_cp, none_manifest, none_validation = run("none")
    old_cp, old_manifest, old_validation = run(
        "old", first=2000, through=2025, peers="none"
    )
    auto_cp, auto_manifest, auto_validation = run(
        "auto", first=2010, through=2025, peers="auto"
    )
    exact_cp, exact_manifest, exact_validation = run(
        "exact", first=2025, through=2025, peers="none"
    )
    fingerprints = {
        none_cp["fingerprint"],
        old_cp["fingerprint"],
        auto_cp["fingerprint"],
        exact_cp["fingerprint"],
    }
    assert len(fingerprints) == 4
    none_scope = none_manifest["request"]["scope_coverage"]["finance"]
    assert none_scope["coverage"]["status"] == "limited"
    assert none_scope["coverage"]["omitted_requested_years"] == list(range(2010, 2025))
    assert "omitted_requested_observation_years" in none_scope["coverage"]["issues"]
    assert none_scope["financial_scope_kind"] == "limited_historical_finance_fallback"
    assert none_scope["coverage"]["peers"]["status"] == "omitted_requested_peer_coverage"
    assert none_scope["requested_scope"]["observation_window"]["basis"] == (
        "selected_run_declared_request"
    )
    old_scope = old_manifest["request"]["scope_coverage"]["finance"]
    assert old_scope["requested_scope"]["observation_window"]["first"] == 2000
    assert old_scope["coverage"]["unsupported_requested_years"] == list(range(2000, 2010))
    assert old_scope["coverage"]["omitted_requested_years"] == list(range(2010, 2025))
    assert old_scope["coverage"]["peers"]["status"] == "satisfied_disabled_by_requested_scope"
    auto_scope = auto_manifest["request"]["scope_coverage"]["finance"]
    assert auto_scope["requested_scope"]["observation_window"]["first"] == 2010
    assert auto_scope["coverage"]["peers"]["status"] == "omitted_requested_peer_coverage"
    exact_scope = exact_manifest["request"]["scope_coverage"]["finance"]
    assert exact_scope["coverage"]["status"] == "consistent"
    assert exact_scope["financial_scope_kind"] == (
        "complete_historical_finance_for_requested_scope"
    )
    assert exact_scope["coverage"]["peers"]["satisfied"] is True
    checks = {
        item["check_id"]: item for item in exact_validation["consistency_checks"]
    }
    assert checks["domain_scope_coverage"]["status"] == "consistent"
    assert any(
        item["check_id"] == "domain_scope_coverage"
        and item["status"] == "limited"
        for item in none_validation["consistency_checks"]
    )
    none_checks = {
        item["check_id"]: item for item in none_validation["consistency_checks"]
    }
    assert none_checks["domain_scope_completeness"]["status"] == "limited"
    assert none_manifest["domains"]["finance"]["highlights"][
        "latest_actual_total_revenue_czk_nominal"
    ] == 3000000.0


def test_requested_rud_as_of_and_unsupported_requested_years(tmp_path):
    make_rud(tmp_path)
    jan_cp, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["rud"],
        runs_root=tmp_path / "runs",
        out=tmp_path / "jan",
        offline=True,
        as_of="2026-01-01",
    )
    dec_cp, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["rud"],
        runs_root=tmp_path / "runs",
        out=tmp_path / "dec",
        offline=True,
        as_of="2026-12-15",
    )
    assert jan_cp["state"] == "partial_failure"
    assert dec_cp["state"] == "complete_with_limitations"
    assert jan_cp["fingerprint"] != dec_cp["fingerprint"]
    jan_manifest = json.loads(
        (
            tmp_path / "jan" / "results" / jan_cp["fingerprint"] / "manifest.json"
        ).read_text()
    )
    assert jan_manifest["failed_domains"]["rud"]["code"] == "no_compatible_run"
    assert "as_of" in jan_manifest["failed_domains"]["rud"]["reason"]
    dec_manifest = json.loads(
        (
            tmp_path / "dec" / "results" / dec_cp["fingerprint"] / "manifest.json"
        ).read_text()
    )
    dec_scope = dec_manifest["request"]["scope_coverage"]["rud"]
    assert dec_scope["requested_scope"]["as_of"] == "2026-12-15"
    assert dec_scope["actual_scope"]["as_of"] == "2026-12-15"
    assert dec_scope["coverage"]["status"] == "consistent"
    with pytest.raises(ValueError, match="as_of_date"):
        composition.run(
            NAME,
            district=DISTRICT,
            domains=["rud"],
            runs_root=tmp_path / "runs",
            out=tmp_path / "explicit-jan",
            overrides={"rud": tmp_path / "runs" / "rud"},
            offline=True,
            as_of="2026-01-01",
        )
    early_cp, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["rud"],
        runs_root=tmp_path / "runs",
        out=tmp_path / "early",
        offline=True,
        as_of="2026-12-15",
        first=2010,
        through=2025,
    )
    early_manifest = json.loads(
        (
            tmp_path / "early" / "results" / early_cp["fingerprint"] / "manifest.json"
        ).read_text()
    )
    early_scope = early_manifest["request"]["scope_coverage"]["rud"]
    assert early_scope["coverage"]["status"] == "limited"
    assert early_scope["coverage"]["unsupported_requested_years"] == list(
        range(2010, 2026)
    )
    assert "unsupported_requested_years_before_domain_coverage" in (
        early_scope["coverage"]["issues"]
    )


def test_finance_dependency_baseline_distinct_from_requested_history(tmp_path):
    make_demography(tmp_path)
    make_finance(tmp_path)
    make_rud(tmp_path)
    make_fiscal(tmp_path)
    requested_cp, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["finance"],
        runs_root=tmp_path / "runs",
        out=tmp_path / "requested-finance",
        offline=True,
    )
    requested_manifest = json.loads(
        (
            tmp_path
            / "requested-finance"
            / "results"
            / requested_cp["fingerprint"]
            / "manifest.json"
        ).read_text()
    )
    requested_scope = requested_manifest["request"]["scope_coverage"]["finance"]
    assert requested_scope["role"] == "requested"
    assert requested_scope["financial_scope_kind"] == (
        "limited_historical_finance_fallback"
    )
    fiscal_cp, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["fiscal"],
        runs_root=tmp_path / "runs",
        out=tmp_path / "fiscal-only",
        offline=True,
    )
    fiscal_manifest = json.loads(
        (
            tmp_path / "fiscal-only" / "results" / fiscal_cp["fingerprint"] / "manifest.json"
        ).read_text()
    )
    fiscal_scope = fiscal_manifest["request"]["scope_coverage"]["finance"]
    assert fiscal_manifest["domains"]["finance"]["role"] == "dependency"
    assert fiscal_scope["financial_scope_kind"] == (
        "limited_financial_baseline_for_fiscal_dependency"
    )
    assert fiscal_scope["dependency_minimum_scope"]["status"] == "satisfied"
    assert "fiscal_scenario_baseline" == (
        fiscal_scope["dependency_minimum_scope"]["purpose"]
    )
    assert fiscal_scope["financial_scope_kind_note"]


def test_population_targets_are_part_of_compatibility_and_identity(tmp_path):
    make_demography(tmp_path)
    make_housing(tmp_path)
    make_housing_demand(tmp_path)
    base_cp, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["housing-demand"],
        runs_root=tmp_path / "runs",
        out=tmp_path / "base",
        offline=True,
    )
    target_cp, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["housing-demand"],
        runs_root=tmp_path / "runs",
        out=tmp_path / "target",
        offline=True,
        population_targets=[1500],
    )
    assert base_cp["fingerprint"] != target_cp["fingerprint"]
    assert target_cp["state"] == "partial_failure"
    target_manifest = json.loads(
        (
            tmp_path / "target" / "results" / target_cp["fingerprint"] / "manifest.json"
        ).read_text()
    )
    assert target_manifest["failed_domains"]["housing-demand"]["code"] == (
        "no_compatible_run"
    )
    assert "population targets" in target_manifest["failed_domains"][
        "housing-demand"
    ]["reason"]
    assert target_manifest["request"]["global_requested_options"][
        "population_targets"
    ] == [{"label": "target_1", "population": 1500.0}]
    with pytest.raises(ValueError, match="population targets"):
        composition.run(
            NAME,
            district=DISTRICT,
            domains=["housing-demand"],
            runs_root=tmp_path / "runs",
            out=tmp_path / "explicit-target",
            overrides={"housing-demand": tmp_path / "runs" / "housing-demand"},
            offline=True,
            population_targets=[1500],
        )


def test_rejected_evidence_is_gated_across_indicators_and_report(tmp_path):
    make_finance(
        tmp_path,
        findings=[
            {
                "id": "FIN-REVENUE-2025",
                "kind": "observed",
                "year": 2025,
                "value": 3000000,
                "status": "rejected",
                "source_id": "monitor_finm_2025",
            },
            {
                "id": "FIN-EXPENDITURE-2025",
                "kind": "observed",
                "year": 2025,
                "value": 2800000,
                "status": "unavailable",
                "source_id": "monitor_finm_2025",
            },
        ],
    )
    checkpoint, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["finance"],
        runs_root=tmp_path / "runs",
        out=tmp_path / "out",
        offline=True,
    )
    result = tmp_path / "out" / "results" / checkpoint["fingerprint"]
    manifest = json.loads((result / "manifest.json").read_text())
    highlights = manifest["domains"]["finance"]["highlights"]
    assert highlights["latest_actual_total_revenue_czk_nominal"] is None
    assert highlights["latest_actual_total_expenditure_czk_nominal"] is None
    assert highlights["metric_status"]["latest_actual_total_revenue_czk_nominal"][
        "consumption_status"
    ] == "rejected"
    assert highlights["metric_status"]["latest_actual_total_expenditure_czk_nominal"][
        "consumption_status"
    ] == "unavailable"
    indicators = {
        row["metric"]: row
        for row in csv.DictReader((result / "integrated_indicators.csv").open())
    }
    for metric, expected in (
        ("total_revenue_czk_nominal", "rejected"),
        ("total_expenditure_czk_nominal", "unavailable"),
    ):
        row = indicators[metric]
        assert row["value"] == ""
        assert row["status"] == expected
        assert row["consumption_status"] == expected
        assert row["usable"] == "False"
        assert row["evidence_id"].startswith("finance:")
    report = (result / "report.md").read_text(encoding="utf-8")
    assert "3 000 000" not in report
    assert "3000000" not in report
    assert "2 800 000" not in report
    assert "Nepoužitelné/odmítnuté finanční ukazatele" in report


def test_unknown_evidence_status_fails_closed_and_is_flagged(tmp_path):
    make_finance(
        tmp_path,
        findings=[
            {
                "id": "FIN-REVENUE-2025",
                "kind": "observed",
                "year": 2025,
                "value": 3000000,
                "status": "mystery_state",
                "source_id": "monitor_finm_2025",
            }
        ],
    )
    checkpoint, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["finance"],
        runs_root=tmp_path / "runs",
        out=tmp_path / "out",
        offline=True,
    )
    result = tmp_path / "out" / "results" / checkpoint["fingerprint"]
    evidence = json.loads((result / "evidence.json").read_text())
    finding = next(row for row in evidence["findings"] if row["id"] == "finance:FIN-REVENUE-2025")
    assert finding["usable"] is False
    assert finding["value"] is None
    assert finding["consumption_status"] == "unavailable"
    assert "unrecognized" in finding["classification_error"]
    manifest = json.loads((result / "manifest.json").read_text())
    assert manifest["domains"]["finance"]["highlights"][
        "latest_actual_total_revenue_czk_nominal"
    ] is None
    validation = json.loads((result / "validation.json").read_text())
    assert validation["evidence_integrity"]["unclassified_evidence_statuses"]
    checks = {item["check_id"]: item for item in validation["consistency_checks"]}
    assert checks["evidence_status_classification"]["status"] == "limited"
    indicators = {
        row["metric"]: row
        for row in csv.DictReader((result / "integrated_indicators.csv").open())
    }
    row = indicators["total_revenue_czk_nominal"]
    assert row["value"] == ""
    assert row["status"] == "unavailable"
    assert row["usable"] == "False"
    assert "3 000 000" not in (result / "report.md").read_text(encoding="utf-8")


def test_bounded_conditional_finding_preserves_bounded_status(tmp_path):
    make_demography(tmp_path)
    make_finance(tmp_path)
    make_rud(tmp_path)
    make_fiscal(
        tmp_path,
        findings=[
            {
                "id": "FISCAL-DEMOGRAPHIC-CUMULATIVE-recent",
                "kind": "conditional_scenario",
                "status": "bounded",
                "scenario": "recent",
                "field": "cumulative_difference_vs_constant_population_czk",
                "value": 100000.0,
                "source_ids": [
                    f"demography:{'d' * 64}",
                    f"finance:{'f' * 64}",
                    f"rud:{'r' * 64}",
                    "fa_statutory_gross_revenue",
                    "rud_decree_145_2026",
                ],
            }
        ],
    )
    checkpoint, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["fiscal"],
        runs_root=tmp_path / "runs",
        out=tmp_path / "out",
        offline=True,
    )
    result = tmp_path / "out" / "results" / checkpoint["fingerprint"]
    manifest = json.loads((result / "manifest.json").read_text())
    recent = next(
        row
        for row in manifest["domains"]["fiscal"]["highlights"]["horizon_summary"]
        if row["scenario"] == "recent"
    )
    assert recent["status"] == "bounded"
    assert recent["consumption_status"] == "bounded"
    assert recent["usable"] is True
    indicators = list(csv.DictReader((result / "integrated_indicators.csv").open()))
    fiscal_recent = next(
        row
        for row in indicators
        if row["domain"] == "fiscal"
        and row["metric"] == "cumulative_demographic_effect_czk"
        and row["scenario"] == "recent"
    )
    assert fiscal_recent["status"] == "bounded"
    assert fiscal_recent["consumption_status"] == "bounded"
    assert fiscal_recent["usable"] == "True"


def test_effective_horizon_controls_highlights_indicators_and_report(tmp_path):
    make_demography(tmp_path, end_year=2030)
    checkpoint, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["demography"],
        runs_root=tmp_path / "runs",
        out=tmp_path / "out",
        to=2028,
        offline=True,
    )
    result = tmp_path / "out" / "results" / checkpoint["fingerprint"]
    manifest = json.loads((result / "manifest.json").read_text())
    demography = manifest["domains"]["demography"]
    assert demography["highlights"]["horizon_year"] == 2028
    assert demography["highlights"]["upstream_projection_end_year"] == 2030
    assert manifest["request"]["horizon"] == 2028
    assert manifest["request"]["upstream_source_scope"][
        "demography_projection_end_year"
    ] == 2030
    for scenario, info in demography["highlights"]["scenarios"].items():
        assert info["year"] == 2028
        assert info["closing_population"] == (
            1030.0 if scenario == "recent" else 970.0
        )
    indicators = [
        row
        for row in csv.DictReader((result / "integrated_indicators.csv").open())
        if row["metric"] == "projected_population"
    ]
    assert {row["year"] for row in indicators} == {"2028"}
    report = (result / "report.md").read_text(encoding="utf-8")
    assert "| recent | 2028 |" in report
    assert "| recent | 2030 |" not in report
    assert "2030" in report  # upstream source scope disclosed separately


def test_missing_scenario_endpoint_is_not_replaced_by_later_year(tmp_path):
    run_dir, result = make_demography(tmp_path, end_year=2030)
    projection_path = result / "projection.csv"
    rows = list(csv.DictReader(projection_path.open()))
    fields = list(rows[0])
    filtered = [
        row
        for row in rows
        if not (row["scenario"] == "recent" and row["reference_date"] == "2028-12-31")
    ]
    _write_csv(projection_path, fields, filtered)
    _refresh_run_checkpoint(run_dir)
    checkpoint, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["demography"],
        runs_root=tmp_path / "runs",
        out=tmp_path / "out",
        to=2028,
        offline=True,
    )
    result_out = tmp_path / "out" / "results" / checkpoint["fingerprint"]
    manifest = json.loads((result_out / "manifest.json").read_text())
    highlights = manifest["domains"]["demography"]["highlights"]
    assert highlights["scenarios"]["recent"]["closing_population"] is None
    assert highlights["scenarios"]["recent"]["usable"] is False
    assert highlights["scenarios"]["recent"]["status"] == "unavailable"
    assert highlights["scenarios"]["stress"]["closing_population"] == 970.0
    assert highlights["missing_scenarios_at_horizon"] == ["recent"]
    validation = json.loads((result_out / "validation.json").read_text())
    scope_check = next(
        item
        for item in validation["consistency_checks"]
        if item["check_id"] == "domain_scope_coverage"
    )
    assert scope_check["status"] == "limited"
    assert "missing_requested_projection_scenario_endpoints" in (
        scope_check["detail"]["domains"]["demography"]["coverage"]["issues"]
    )
    indicators = [
        row
        for row in csv.DictReader((result_out / "integrated_indicators.csv").open())
        if row["metric"] == "projected_population"
    ]
    recent = next(row for row in indicators if row["scenario"] == "recent")
    assert recent["value"] == ""
    assert recent["usable"] == "False"


def test_one_year_horizon_is_consistent_across_composed_outputs(tmp_path):
    make_demography(tmp_path, end_year=2026)
    make_finance(tmp_path)
    make_rud(tmp_path)
    make_fiscal(tmp_path, first_year=2026, last_year=2026)
    make_housing(tmp_path)
    make_housing_demand(tmp_path, horizon_year=2026)
    checkpoint, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=("demography", "finance", "rud", "housing", "fiscal", "housing-demand"),
        runs_root=tmp_path / "runs",
        out=tmp_path / "out",
        to=2026,
        offline=True,
    )
    result = tmp_path / "out" / "results" / checkpoint["fingerprint"]
    manifest = json.loads((result / "manifest.json").read_text())
    assert manifest["request"]["horizon"] == 2026
    for scenario, info in manifest["domains"]["demography"]["highlights"][
        "scenarios"
    ].items():
        assert info["year"] == 2026
    assert all(row["horizon_year"] == 2026 for row in manifest["scenario_linkage"])
    checks = {
        item["check_id"]: item
        for item in manifest["cross_domain_consistency"]["checks"]
    }
    assert checks["scenario_horizons"]["status"] == "consistent"
    assert checks["domain_scope_coverage"]["status"] != "unavailable"


def test_partial_failure_identity_and_recovery(tmp_path, monkeypatch):
    make_demography(tmp_path)
    offline_cp, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["demography", "finance"],
        runs_root=tmp_path / "runs",
        out=tmp_path / "partial",
        offline=True,
    )
    original_run = finance.run
    monkeypatch.setattr(
        finance,
        "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            ValueError("synthetic source failure")
        ),
    )
    online_cp, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["demography", "finance"],
        runs_root=tmp_path / "runs",
        out=tmp_path / "partial",
        offline=False,
    )
    fresh_cp, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["demography", "finance"],
        runs_root=tmp_path / "runs",
        out=tmp_path / "fresh",
        offline=False,
    )
    monkeypatch.setattr(
        finance,
        "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            ValueError("different /tmp/path synthetic error text")
        ),
    )
    fresh2_cp, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["demography", "finance"],
        runs_root=tmp_path / "runs",
        out=tmp_path / "fresh2",
        offline=False,
    )
    monkeypatch.setattr(finance, "run", original_run)
    assert offline_cp["fingerprint"] != online_cp["fingerprint"]
    assert online_cp["fingerprint"] == fresh_cp["fingerprint"] == fresh2_cp["fingerprint"]
    online_result = (
        tmp_path / "partial" / "results" / online_cp["fingerprint"]
    )
    fresh_result = tmp_path / "fresh" / "results" / fresh_cp["fingerprint"]
    fresh2_result = tmp_path / "fresh2" / "results" / fresh2_cp["fingerprint"]
    manifests = [
        json.loads((path / "manifest.json").read_text())
        for path in (online_result, fresh_result, fresh2_result)
    ]
    assert manifests[0]["failed_domains"]["finance"]["code"] == "execution_failed"
    assert manifests[0]["failed_domains"] == manifests[1]["failed_domains"]
    assert manifests[1] == manifests[2]
    for name in composition.ANALYTICAL_OUTPUT_FILES:
        assert (online_result / name).read_bytes() == (fresh_result / name).read_bytes()
        assert (fresh_result / name).read_bytes() == (fresh2_result / name).read_bytes()
    execution = json.loads((online_result / "execution.json").read_text())
    assert "synthetic source failure" in (
        execution["dependency_resolution"]["finance"].get("diagnostic") or ""
    )
    offline_result = (
        tmp_path / "partial" / "results" / offline_cp["fingerprint"]
    )
    offline_manifest = json.loads((offline_result / "manifest.json").read_text())
    assert offline_manifest["failed_domains"]["finance"]["code"] == "no_compatible_run"
    # Recovery after the dependency becomes available changes analytical identity.
    make_finance(tmp_path)
    recovered_cp, reused = composition.run(
        NAME,
        district=DISTRICT,
        domains=["demography", "finance"],
        runs_root=tmp_path / "runs",
        out=tmp_path / "partial",
        offline=True,
    )
    assert reused is False
    assert recovered_cp["fingerprint"] not in {
        offline_cp["fingerprint"],
        online_cp["fingerprint"],
    }
    recovered_manifest = json.loads(
        (
            tmp_path / "partial" / "results" / recovered_cp["fingerprint"] / "manifest.json"
        ).read_text()
    )
    assert recovered_manifest["failed_domains"] == {}
    assert "finance" in recovered_manifest["request"]["selected_domains"]


def test_terminal_contradiction_gates_all_consumer_artifacts(tmp_path):
    make_demography(tmp_path)
    make_finance(tmp_path)
    make_rud(tmp_path)
    make_fiscal(tmp_path, population_overrides={("recent", 2026): 1001.0})
    with pytest.raises(ValueError, match="Cross-domain composition validation failed"):
        composition.run(
            NAME,
            district=DISTRICT,
            domains=["fiscal"],
            runs_root=tmp_path / "runs",
            out=tmp_path / "out",
            offline=True,
        )
    result = list((tmp_path / "out" / "results").iterdir())[0]
    manifest = json.loads((result / "manifest.json").read_text())
    validation = json.loads((result / "validation.json").read_text())
    evidence = json.loads((result / "evidence.json").read_text())
    assert validation["status"] == "validation_failed"
    assert all(not finding["usable"] for finding in evidence["findings"])
    assert all(finding["consumption_status"] == "rejected" for finding in evidence["findings"])
    for domain in manifest["domains"].values():
        highlights = domain.get("highlights") or {}
        if domain["role"] == "dependency" or domain.get("role") == "requested":
            for key, value in highlights.items():
                if key.startswith("latest_actual_") and key.endswith(
                    (
                        "_czk_nominal",
                        "_czk_nominal",
                    )
                ):
                    assert value is None
    for row in manifest["scenario_linkage"]:
        for key in (
            "demography_horizon_population",
            "fiscal_population_input",
            "fiscal_cumulative_demographic_effect_czk",
        ):
            assert row.get(key) is None
    for row in manifest["domains"]["fiscal"]["highlights"]["horizon_summary"]:
        for key in (
            "cumulative_demographic_effect_czk",
            "cumulative_revenue_czk",
            "final_population_input",
        ):
            assert row.get(key) is None
    indicators = list(csv.DictReader((result / "integrated_indicators.csv").open()))
    for row in indicators:
        assert row["value"] == ""
        assert row["usable"] == "False"
        assert row["status"] in {"rejected", "unavailable", "validation_failed"}
    report = (result / "report.md").read_text(encoding="utf-8")
    assert "Validace složení selhala" in report
    assert "3 000 000" not in report
    assert "100 000" not in report


def test_history_only_demography_composes_for_historical_subsets(tmp_path):
    make_history_demography(tmp_path)
    validated = dependencies.validate_candidate(tmp_path / "runs" / "demography")
    assert validated["kind"] == "demography"
    assert validated["projection_available"] is False
    checkpoint, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["demography"],
        runs_root=tmp_path / "runs",
        out=tmp_path / "history-out",
        offline=True,
    )
    result = tmp_path / "history-out" / "results" / checkpoint["fingerprint"]
    manifest = json.loads((result / "manifest.json").read_text())
    demography = manifest["domains"]["demography"]
    assert demography["highlights"]["projection_available"] is False
    assert demography["highlights"]["scenarios"] == {}
    assert demography["highlights"]["projection_status"] == "history_only_not_available"
    assert manifest["request"]["upstream_source_scope"]["basis"] == (
        "history_only_no_projection"
    )
    indicators = list(csv.DictReader((result / "integrated_indicators.csv").open()))
    assert all(row["metric"] != "projected_population" for row in indicators)
    report = (result / "report.md").read_text(encoding="utf-8")
    assert "history-only" in report
    assert "Projekce jsou podmíněné" not in report


def test_history_only_demography_rejected_for_scenario_dependencies(tmp_path):
    make_history_demography(tmp_path)
    make_finance(tmp_path)
    make_rud(tmp_path)
    with pytest.raises(ValueError, match="requires --to YEAR"):
        composition.run(
            NAME,
            district=DISTRICT,
            domains=["fiscal"],
            runs_root=tmp_path / "runs",
            out=tmp_path / "no-horizon",
            offline=False,
        )
    assert not (tmp_path / "no-horizon").exists()
    checkpoint, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["fiscal"],
        runs_root=tmp_path / "runs",
        out=tmp_path / "with-horizon",
        to=2030,
        offline=True,
    )
    assert checkpoint["state"] == "partial_failure"
    manifest = json.loads(
        (
            tmp_path
            / "with-horizon"
            / "results"
            / checkpoint["fingerprint"]
            / "manifest.json"
        ).read_text()
    )
    assert "demography" in manifest["failed_domains"]
    assert "history-only" in manifest["failed_domains"]["demography"]["reason"]
    assert "fiscal" not in manifest["request"]["selected_domains"]
    with pytest.raises(ValueError, match="history-only"):
        composition.run(
            NAME,
            district=DISTRICT,
            domains=["housing-demand"],
            runs_root=tmp_path / "runs",
            out=tmp_path / "hd-history",
            overrides={"demography": tmp_path / "runs" / "demography"},
            to=2030,
            offline=True,
        )


def test_missing_fiscal_scenario_endpoint_is_disclosed_without_fallback(tmp_path):
    make_demography(tmp_path)
    make_finance(tmp_path)
    make_rud(tmp_path)
    run_dir, result = make_fiscal(tmp_path)
    horizon_path = result / "horizon_summary.csv"
    rows = list(csv.DictReader(horizon_path.open()))
    fields = list(rows[0])
    for row in rows:
        if row["scenario"] == "recent":
            row["last_year"] = "2029"
    _write_csv(horizon_path, fields, rows)
    _refresh_run_checkpoint(run_dir)
    checkpoint, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["fiscal"],
        runs_root=tmp_path / "runs",
        out=tmp_path / "out",
        offline=True,
    )
    result_out = tmp_path / "out" / "results" / checkpoint["fingerprint"]
    manifest = json.loads((result_out / "manifest.json").read_text())
    recent = next(
        row
        for row in manifest["domains"]["fiscal"]["highlights"]["horizon_summary"]
        if row["scenario"] == "recent"
    )
    assert recent["cumulative_demographic_effect_czk"] is None
    assert recent["status"] == "unavailable"
    scope = manifest["request"]["scope_coverage"]["fiscal"]
    assert "missing_or_unavailable_requested_fiscal_scenario_endpoints" in (
        scope["coverage"]["issues"]
    )
    assert "recent" in scope["actual_scope"]["missing_fiscal_scenario_endpoints"]
    indicators = [
        row
        for row in csv.DictReader((result_out / "integrated_indicators.csv").open())
        if row["domain"] == "fiscal"
        and row["scenario"] == "recent"
        and row["metric"] == "cumulative_demographic_effect_czk"
    ]
    assert indicators[0]["value"] == ""
    assert indicators[0]["usable"] == "False"


def test_clean_no_horizon_demography_auto_executes_history_only_contract(
    tmp_path, monkeypatch
):
    called = {}

    def fake_demography_run(query, **kwargs):
        called.update(kwargs)
        out = Path(kwargs["out"])
        run_dir, _ = make_history_demography(tmp_path, name=out.name)
        return json.loads((run_dir / "checkpoint.json").read_text()), False

    monkeypatch.setattr(
        "municipal_framework.demography.run", fake_demography_run
    )
    checkpoint, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["demography"],
        runs_root=tmp_path / "runs",
        out=tmp_path / "out",
        offline=False,
    )
    assert called["horizon"] is None
    assert checkpoint["state"] == "complete_with_limitations"
    result = tmp_path / "out" / "results" / checkpoint["fingerprint"]
    manifest = json.loads((result / "manifest.json").read_text())
    assert manifest["domains"]["demography"]["highlights"][
        "projection_available"
    ] is False
    assert manifest["request"]["upstream_source_scope"]["basis"] == (
        "history_only_no_projection"
    )


def test_history_only_demography_supports_historical_housing(tmp_path):
    make_history_demography(tmp_path)
    make_housing(tmp_path)
    checkpoint, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=["demography", "housing"],
        runs_root=tmp_path / "runs",
        out=tmp_path / "out",
        offline=True,
    )
    assert checkpoint["state"] == "complete_with_limitations"
    result = tmp_path / "out" / "results" / checkpoint["fingerprint"]
    manifest = json.loads((result / "manifest.json").read_text())
    assert manifest["domains"]["demography"]["highlights"][
        "projection_available"
    ] is False
    assert manifest["scenario_linkage"] == []
    assert manifest["failed_domains"] == {}


def test_shorter_requested_horizon_clips_multidomain_scenario_outputs(tmp_path):
    make_demography(tmp_path, end_year=2030)
    make_finance(tmp_path)
    make_rud(tmp_path)
    make_fiscal(
        tmp_path,
        last_year=2030,
        findings=[
            {
                "id": f"FISCAL-DEMOGRAPHIC-CUMULATIVE-{scenario}",
                "kind": "conditional_scenario",
                "status": "exact",
                "scenario": scenario,
                "year": 2030,
                "field": "cumulative_difference_vs_constant_population_czk",
                "value": 100000.0,
                "source_ids": [
                    f"demography:{'d' * 64}",
                    f"finance:{'f' * 64}",
                    f"rud:{'r' * 64}",
                    "fa_statutory_gross_revenue",
                    "rud_decree_145_2026",
                ],
            }
            for scenario in ("recent", "stress")
        ],
    )
    make_housing(tmp_path)
    make_housing_demand(tmp_path, horizon_year=2030)
    checkpoint, _ = composition.run(
        NAME,
        district=DISTRICT,
        domains=("demography", "finance", "rud", "housing", "fiscal", "housing-demand"),
        runs_root=tmp_path / "runs",
        out=tmp_path / "out",
        to=2028,
        offline=True,
    )
    assert checkpoint["state"] == "complete_with_limitations"
    result = tmp_path / "out" / "results" / checkpoint["fingerprint"]
    manifest = json.loads((result / "manifest.json").read_text())
    evidence = json.loads((result / "evidence.json").read_text())
    validation = json.loads((result / "validation.json").read_text())
    assert manifest["request"]["horizon"] == 2028
    for scenario, info in manifest["domains"]["demography"]["highlights"][
        "scenarios"
    ].items():
        assert info["year"] == 2028
    fiscal_highlights = manifest["domains"]["fiscal"]["highlights"]
    assert fiscal_highlights["effective_horizon"] == 2028
    assert fiscal_highlights["upstream_source_horizon"] == 2030
    assert fiscal_highlights["clipped_to_effective_horizon"] is True
    assert {
        row["last_year"] for row in fiscal_highlights["horizon_summary"]
    } == {2028}
    recent_fiscal = next(
        row
        for row in fiscal_highlights["horizon_summary"]
        if row["scenario"] == "recent"
    )
    assert recent_fiscal["cumulative_demographic_effect_czk"] == 1000000.0
    hd_highlights = manifest["domains"]["housing-demand"]["highlights"]
    assert hd_highlights["effective_horizon"] == 2028
    assert hd_highlights["upstream_source_horizon"] == 2030
    assert hd_highlights["clipped_to_effective_horizon"] is True
    assert {
        row["horizon_year"]
        for row in hd_highlights["reference_profile_horizon_summary"]
    } == {2028}
    assert all(row["horizon_year"] == 2028 for row in manifest["scenario_linkage"])
    assert "2030" not in {str(row.get("year")) for row in manifest["scenario_linkage"]}
    out_of_scope = [
        finding
        for finding in evidence["findings"]
        if finding.get("composition_scope_status")
        == "excluded_upstream_beyond_effective_horizon"
    ]
    assert out_of_scope
    assert all(not finding["usable"] and finding.get("value") is None for finding in out_of_scope)
    checks = {
        item["check_id"]: item for item in validation["consistency_checks"]
    }
    assert checks["scenario_horizons"]["status"] == "consistent"
    assert checks["scenario_horizons"]["detail"]["clipped_upstream_horizons"]
    assert checks["domain_scope_coverage"]["status"] in {"consistent", "limited"}
    assert checks["domain_scope_coverage"]["is_contradiction"] is False
    indicators = list(csv.DictReader((result / "integrated_indicators.csv").open()))
    assert not any(
        row["domain"] in {"demography", "fiscal", "housing-demand"}
        and row["year"]
        and int(row["year"]) > 2028
        for row in indicators
    )
    report = (result / "report.md").read_text(encoding="utf-8")
    assert "| recent | 2028 |" in report
    assert "| recent | 2030 |" not in report
