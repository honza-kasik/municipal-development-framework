import csv
import hashlib
import json
import shutil

import pytest

from municipal_framework import housing_demand
from municipal_framework.housing_assumptions import SHARE_OF_2021_AFTER_CENSUS

CODE = "111111"
NAME = "Testov"
DISTRICT = "Okres Test"
ORP = "ORP Test"


def _write_csv(path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return path


def _write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _hashes(directory):
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(directory.iterdir())
        if path.is_file()
    }


def _finish_run(run_dir, result, state, fingerprint, **extra):
    files = _hashes(result)
    checkpoint = {
        "state": state,
        "fingerprint": fingerprint,
        "validation_status": state,
        "result_directory": f"results/{fingerprint}",
        "files": files,
        "analytical_fingerprint": fingerprint,
    }
    checkpoint.update(extra)
    _write_json(run_dir / "checkpoint.json", checkpoint)
    return checkpoint


def _make_housing(workspace, *, missing_field=None, last_year=2025, code=CODE):
    run_dir = workspace / "runs" / "housing"
    result = run_dir / "results" / "housing-fp"
    result.mkdir(parents=True, exist_ok=True)
    municipality = {"code": code, "name": NAME, "district": DISTRICT, "orp_name": ORP}
    census_fields = [
        "municipality_code",
        "source_id",
        "indicator_code",
        "metric",
        "dimension_codes",
        "dimensions",
        "value",
        "status",
        "rejection_reason",
        "reference_date",
        "source_record",
        "raw_value",
    ]
    dwellings = []
    for category, label, value in [
        ("", "total", 100),
        ("1", "obvykle obydlen", 90),
        ("52", "obvykle neobydlen", 10),
    ]:
        dwellings.append(
            {
                "municipality_code": code,
                "source_id": "sldb21_byty_obydlenost",
                "indicator_code": "2607",
                "metric": "dwelling_occupancy",
                "dimension_codes": json.dumps({"category": category}),
                "dimensions": json.dumps({"category": label}),
                "value": "" if missing_field == "dwellings_occupied" and category == "1" else value,
                "status": "unavailable"
                if missing_field == "dwellings_occupied" and category == "1"
                else "observed",
                "rejection_reason": "",
                "reference_date": "2021-03-26",
                "source_record": f"D{category}",
                "raw_value": value,
            }
        )
    _write_csv(result / "census_dwellings.csv", census_fields, dwellings)
    household_rows = []
    specs = [
        (
            "sldb21_domacnosti_clenu_typ",
            "2423",
            {"household_type": "", "household_size": ""},
            96,
            "total",
        ),
        (
            "sldb21_domacnosti_clenu_typ",
            "2423",
            {"household_type": "1100", "household_size": ""},
            35,
            "single",
        ),
        (
            "sldb21_pocty_clenu_typ",
            "3337",
            {"household_type": "", "household_size": ""},
            230,
            "members",
        ),
        (
            "sldb21_pocty_clenu_typ",
            "2426",
            {"household_type": "", "household_size": ""},
            2.4,
            "mean_size",
        ),
    ]
    for idx, (source, indicator, dims, value, record) in enumerate(specs):
        if missing_field == "households_total" and record == "total":
            value, status = "", "unavailable"
        else:
            status = "observed"
        household_rows.append(
            {
                "municipality_code": code,
                "source_id": source,
                "indicator_code": indicator,
                "metric": "m" + indicator,
                "dimension_codes": json.dumps(dims),
                "dimensions": json.dumps(dims),
                "value": value,
                "status": status,
                "rejection_reason": "",
                "reference_date": "2021-03-26",
                "source_record": record,
                "raw_value": value,
            }
        )
    for typ, value, label in [
        ("1100", 35, "Domácnost jednotlivce"),
        ("14", 50, "Domácnost - 1 úplná rodina"),
    ]:
        household_rows.append(
            {
                "municipality_code": code,
                "source_id": "sldb21_domacnosti_clenu_typ",
                "indicator_code": "2423",
                "metric": "household_type_by_size",
                "dimension_codes": json.dumps({"household_type": typ, "household_size": ""}),
                "dimensions": json.dumps({"household_type": label, "household_size": ""}),
                "value": value,
                "status": "observed",
                "rejection_reason": "",
                "reference_date": "2021-03-26",
                "source_record": typ,
                "raw_value": value,
            }
        )
    _write_csv(result / "census_households.csv", census_fields, household_rows)
    char_rows = []
    for indicator, value, record in [("2419", 2.4, "meanres"), ("4152", 216, "resdwell")]:
        char_rows.append(
            {
                "municipality_code": code,
                "source_id": "sldb21_byty_osoby",
                "indicator_code": indicator,
                "metric": "mean_residents"
                if indicator == "2419"
                else "residents_living_in_dwellings",
                "dimension_codes": json.dumps({"category": ""}),
                "dimensions": json.dumps({"category": "total"}),
                "value": value,
                "status": "observed",
                "rejection_reason": "",
                "reference_date": "2021-03-26",
                "source_record": record,
                "raw_value": value,
            }
        )
    _write_csv(result / "census_housing_characteristics.csv", census_fields, char_rows)
    age_rows = [
        {
            "municipality_code": code,
            "source_id": "sldb21_obydomy_druh_obdobi",
            "indicator_code": "2409",
            "metric": "construction_or_reconstruction_period",
            "dimension_codes": json.dumps({"building_type": "", "period": "10", "category": "10"}),
            "dimensions": json.dumps(
                {"building_type": "total", "period": "1919 a dříve", "category": "1919 a dříve"}
            ),
            "category": "1919 a dříve",
            "value": 20,
            "denominator": 50,
            "status": "observed",
            "rejection_reason": "",
            "reference_date": "2021-03-26",
            "source_record": "A10",
            "raw_value": 20,
        },
        {
            "municipality_code": code,
            "source_id": "sldb21_obydomy_druh_obdobi",
            "indicator_code": "2409",
            "metric": "construction_or_reconstruction_period",
            "dimension_codes": json.dumps({"building_type": "", "period": "3", "category": "3"}),
            "dimensions": json.dumps(
                {"building_type": "total", "period": "1920-1945", "category": "1920-1945"}
            ),
            "category": "1920-1945",
            "value": 30,
            "denominator": 50,
            "status": "observed",
            "rejection_reason": "",
            "reference_date": "2021-03-26",
            "source_record": "A3",
            "raw_value": 30,
        },
        {
            "municipality_code": code,
            "source_id": "sldb21_obydomy_stari",
            "indicator_code": "2411",
            "metric": "mean_house_age",
            "dimension_codes": json.dumps({}),
            "dimensions": json.dumps({"category": "total"}),
            "category": "total",
            "value": 55,
            "denominator": "",
            "status": "observed",
            "rejection_reason": "",
            "reference_date": "2021-03-26",
            "source_record": "AGE",
            "raw_value": 55,
        },
    ]
    _write_csv(
        result / "census_building_age.csv", census_fields + ["category", "denominator"], age_rows
    )
    historical = [
        {
            "municipality_code": code,
            "census_year": 2021,
            "reference_date": "C20210326",
            "source_id": "csu_census_history_rso06",
            "indicator": "population",
            "definition": "census",
            "value": 240,
            "raw_value": 240,
            "status": "observed",
            "evidence_status": "validated",
            "unit": "people",
            "source_record": "P2021",
            "territory_validity": "1. 1. 2026",
            "territory_basis": "RSO06_current_territory_harmonized_series",
            "rejection_reason": "",
        }
    ]
    _write_csv(
        result / "historical_census.csv",
        [
            "municipality_code",
            "census_year",
            "reference_date",
            "source_id",
            "indicator",
            "definition",
            "value",
            "raw_value",
            "status",
            "evidence_status",
            "unit",
            "source_record",
            "territory_validity",
            "territory_basis",
            "rejection_reason",
        ],
        historical,
    )
    annual_rows = []
    for year in range(2011, last_year + 1):
        method_break = year >= 2025
        completed = 3 if year == 2025 else 2
        annual_rows.append(
            {
                "municipality_code": code,
                "year": year,
                "population": 240,
                "population_midyear": 240,
                "population_exposure": 240,
                "population_exposure_status": "verified",
                "denominator_basis": "published_midyear",
                "completed_dwellings": completed,
                "completed_dwellings_family": 1,
                "completed_dwellings_apartment": 1,
                "completed_dwellings_other": completed - 2,
                "dwellings_per_1000": completed * 1000 / 240,
                "completion_status": "limited" if method_break else "verified",
                "intensity_status": "derived_with_limitations" if method_break else "derived",
                "population_status": "verified",
                "migration_status": "verified",
                "status": "limited" if method_break else "verified",
                "reason": "housing_method_break_2025_ruian" if method_break else "",
                "housing_method_break": method_break,
                "census_break": False,
                "territorial_break": False,
                "source_id": "csu_bvz_completions_2025" if method_break else f"mos_{year}",
                "source_record": f"S{year}",
            }
        )
    _write_csv(
        result / "annual_construction.csv",
        [
            "municipality_code",
            "year",
            "population",
            "population_midyear",
            "population_exposure",
            "population_exposure_status",
            "denominator_basis",
            "completed_dwellings",
            "completed_dwellings_family",
            "completed_dwellings_apartment",
            "completed_dwellings_other",
            "dwellings_per_1000",
            "completion_status",
            "intensity_status",
            "population_status",
            "migration_status",
            "status",
            "reason",
            "housing_method_break",
            "census_break",
            "territorial_break",
            "source_id",
            "source_record",
        ],
        annual_rows,
    )
    source_ids = {
        "sldb21_byty_obydlenost",
        "sldb21_domacnosti_clenu_typ",
        "sldb21_pocty_clenu_typ",
        "sldb21_byty_osoby",
        "csu_census_history_rso06",
        "sldb21_obydomy_druh_obdobi",
        "sldb21_obydomy_stari",
        "csu_bvz_completions_2025",
    } | {f"mos_{year}" for year in range(2011, last_year + 1)}
    current_housing_sources = source_ids | {f"mos_{year}" for year in range(2011, 2026)}
    _write_json(
        result / "sources.json",
        {
            "verified_objects": {
                source_id: {
                    "url": f"https://example.test/{source_id}",
                    "sha256": "a" * 64,
                    "reference_period": "test",
                }
                for source_id in sorted(current_housing_sources)
            },
            "source_state": {},
        },
    )
    _write_json(
        result / "parameters.json",
        {
            "municipality": municipality,
            "first_year": 2011,
            "last_year": last_year,
            "periods": [{"start": 2011, "end": last_year}],
        },
    )
    validation = {"status": "complete", "municipality": municipality, "issues": []}
    _write_json(result / "validation.json", validation)
    _write_json(
        result / "evidence.json",
        {"municipality": municipality, "status": "complete", "findings": []},
    )
    _write_json(
        result / "run_identity.json",
        {"parameters": {"municipality": municipality}, "identity": "housing-fp"},
    )
    (result / "report.md").write_text("# Housing fixture\n", encoding="utf-8")
    _finish_run(run_dir, result, "complete", "housing-fp")
    return run_dir, result


def _make_demography(workspace, *, code=CODE, end_year=2030):
    run_dir = workspace / "runs" / "demography"
    result = run_dir / "results" / "demo-fp"
    result.mkdir(parents=True, exist_ok=True)
    municipality = {"code": code, "name": NAME, "district": DISTRICT, "orp_name": ORP}
    opening_year = 2025
    _write_csv(
        result / "annual.csv",
        ["year", "population"],
        [{"year": year, "population": 240} for year in range(2010, opening_year + 1)],
    )
    opening_rows = []
    for sex in ("male", "female"):
        for age, value in [(10, 20), (35, 80), (70, 20)]:
            opening_rows.append({"sex": sex, "age": age, "population": value})
    _write_csv(result / "opening_stock.csv", ["sex", "age", "population"], opening_rows)
    scenarios = {"reference": {}, "declining": {}, "unavailable_scenario": {}}
    paths = {
        "reference": [244.0, 248.0, 252.0, 256.0, 260.0],
        "declining": [232.0, 224.0, 216.0, 208.0, 200.0],
    }
    projection_fields = [
        "municipality_code",
        "scenario",
        "reference_date",
        "baseline_method",
        "opening_population",
        "births",
        "deaths",
        "natural_change",
        "net_migration",
        "closing_population",
        "accounting_adjustment",
        "unit",
        "status",
        "arrivals",
        "departures",
    ]
    projection_rows = []
    group_rows = []
    for scenario, path in paths.items():
        opening = 240.0
        for index, closing in enumerate(path, start=1):
            year = opening_year + index
            delta = closing - opening
            if delta >= 0:
                births, deaths = 3.0, 2.0
                natural = 1.0
                net = delta - natural
                arrivals, departures = net + 3.0, 3.0
            else:
                births, deaths = 2.0, 4.0
                natural = -2.0
                net = delta - natural
                arrivals, departures = 2.0, 2.0 - net
            projection_rows.append(
                {
                    "municipality_code": code,
                    "scenario": scenario,
                    "reference_date": f"{year}-12-31",
                    "baseline_method": "current_orp_reference",
                    "opening_population": opening,
                    "births": births,
                    "deaths": deaths,
                    "natural_change": natural,
                    "net_migration": net,
                    "closing_population": closing,
                    "accounting_adjustment": 0,
                    "unit": "people_or_events",
                    "status": "conditional_scenario",
                    "arrivals": arrivals,
                    "departures": departures,
                }
            )
            for sex in ("male", "female"):
                for band, share in [("10_14", 1 / 6), ("35_39", 2 / 3), ("70_74", 1 / 6)]:
                    group_rows.append(
                        {
                            "municipality_code": code,
                            "scenario_or_method": scenario,
                            "reference_date": f"{year}-12-31",
                            "resolution": "five_year",
                            "age_group": band,
                            "sex": sex,
                            "population": closing * share / 2,
                            "unit": "people",
                            "status": "conditional_scenario",
                        }
                    )
            opening = closing
    _write_csv(result / "projection.csv", projection_fields, projection_rows)
    _write_csv(
        result / "projection_groups.csv",
        [
            "municipality_code",
            "scenario_or_method",
            "reference_date",
            "resolution",
            "age_group",
            "sex",
            "population",
            "unit",
            "status",
        ],
        group_rows,
    )
    _write_json(
        result / "scenario_parameters.json",
        {
            "opening_year": opening_year,
            "end_year": end_year,
            "scenarios": scenarios,
            "limitations": [],
        },
    )
    _write_json(
        result / "validation.json",
        {
            "status": "complete",
            "municipality": municipality,
            "issues": [],
            "unavailable_sources": {},
        },
    )
    _write_json(result / "evidence.json", {"municipality": municipality, "findings": []})
    _write_json(
        result / "run_identity.json",
        {
            "request": {
                "municipality": municipality,
                "first": 2010,
                "last": opening_year,
                "horizon": end_year,
                "backtest": False,
            }
        },
    )
    _write_json(
        result / "sources.json",
        {
            "verified_objects": {
                name: {
                    "url": f"https://example.test/{name}",
                    "sha256": "b" * 64,
                    "reference_period": "test",
                }
                for name in [f"mos_{year}" for year in range(2010, 2026)] + ["OBY02E"]
            },
            "unavailable": {},
        },
    )
    _finish_run(run_dir, result, "complete", "demo-fp")
    return run_dir, result


def _setup(workspace, **kwargs):
    housing_dir, housing_result = _make_housing(workspace, **kwargs.pop("housing", {}))
    demo_dir, demo_result = _make_demography(workspace, **kwargs.pop("demography", {}))
    return {
        "workspace": workspace,
        "runs_root": workspace / "runs",
        "housing_dir": housing_dir,
        "housing_result": housing_result,
        "demo_dir": demo_dir,
        "demo_result": demo_result,
    }


def _run(env, name="out", **kwargs):
    options = dict(
        district=DISTRICT,
        runs_root=env["runs_root"],
        out=env["workspace"] / name,
        demography_run=env["demo_dir"],
        housing_run=env["housing_dir"],
        offline=True,
    )
    options.update(kwargs)
    return housing_demand.run(NAME, **options)


def test_housing_demand_smoke_baseline_and_scenarios(tmp_path):
    env = _setup(tmp_path)
    cp, reused = _run(env)
    assert reused is False
    result = env["workspace"] / "out" / cp["result_directory"]
    assert cp["validation_status"] in {"complete", "complete_with_limitations"}
    for name in housing_demand.ANALYTICAL_OUTPUT_FILES:
        assert (result / name).is_file(), name
    baseline = {row["field"]: row for row in csv.DictReader((result / "baseline_stock.csv").open())}
    assert float(baseline["census_dwellings_total"]["value"]) == 100
    assert float(baseline["census_households_total"]["value"]) == 96
    assert float(baseline["census_dwellings_occupied"]["value"]) == 90
    assert "reconstructed_model_input" == baseline["opening_modelled_physical_stock"]["kind"]
    assert baseline["opening_modelled_physical_stock"]["status"] == "modelled"
    horizon = list(csv.DictReader((result / "horizon_summary.csv").open()))
    reference = next(
        row
        for row in horizon
        if row["demographic_scenario"] == "reference"
        and row["assumption_profile"] == "households_as_in_2021"
        and row["stock_scenario"] == "reference"
    )
    assert float(reference["horizon_population"]) == 260
    assert float(reference["horizon_households"]) > 96
    assert float(reference["horizon_occupied_dwellings"]) > 90
    assert float(reference["cumulative_gross_new_construction"]) > 0
    constant = next(
        row
        for row in horizon
        if row["demographic_scenario"] == "constant_population"
        and row["assumption_profile"] == "households_as_in_2021"
        and row["stock_scenario"] == "reference"
    )
    assert float(constant["horizon_population"]) == 240
    assert float(constant["horizon_occupied_dwellings"]) == pytest.approx(90)
    assert float(constant["cumulative_gross_new_construction"]) == pytest.approx(0.0)
    validation = json.loads((result / "validation.json").read_text())
    assert validation["stock_flow_identities"]["status"] == "passed"
    evidence = json.loads((result / "evidence.json").read_text())
    ids = [item["id"] for item in evidence["findings"]]
    assert len(ids) == len(set(ids))
    sources = json.loads((result / "sources.json").read_text())
    allowed = (
        set(sources["dependencies"]["demography"]["sources"])
        | set(sources["dependencies"]["housing"]["sources"])
        | set(sources["dependency_references"])
    )
    for finding in evidence["findings"]:
        assert set(finding.get("source_ids") or []) <= allowed


def _horizon(rows, scenario_id):
    return next(row for row in rows if row["scenario_id"] == scenario_id)


def test_declining_population_can_increase_housing_demand_with_declining_occupancy_density(
    tmp_path,
):
    env = _setup(tmp_path)
    assumptions = {
        "baseline_demographic_scenario": "declining",
        "profiles": {"own_pace": {"household_size_change_per_year": -0.045}},
    }
    cp, _ = _run(env, "declining", assumptions=assumptions)
    result = env["workspace"] / "declining" / cp["result_directory"]
    horizon = list(csv.DictReader((result / "horizon_summary.csv").open()))
    base_density = _horizon(horizon, "declining|households_as_in_2021|reference")
    declining_size = _horizon(horizon, "declining|own_pace|reference")
    assert float(declining_size["horizon_population"]) == pytest.approx(200.0)
    assert float(declining_size["opening_population"]) == 240.0
    assert float(declining_size["horizon_occupied_dwellings"]) > 90.0
    assert float(declining_size["additional_occupied_requirement"]) > 0.0
    assert float(base_density["horizon_occupied_dwellings"]) < 90.0


def test_constant_population_and_constant_occupancy_density_baselines(tmp_path):
    env = _setup(tmp_path)
    cp, _ = _run(
        env, "baselines", assumptions={"baseline_profile": "households_as_in_2021"}
    )
    result = env["workspace"] / "baselines" / cp["result_directory"]
    constant_population = list(csv.DictReader((result / "constant_population_baseline.csv").open()))
    assert constant_population
    assert {float(row["population"]) for row in constant_population} == {240.0}
    assert {round(float(row["occupied_dwellings"]), 8) for row in constant_population} == {90.0}
    assert all(
        abs(float(row["cumulative_gross_new_construction"])) < 1e-8 for row in constant_population
    )
    constant_density = list(
        csv.DictReader((result / "constant_occupancy_density_baseline.csv").open())
    )
    assert constant_density
    ratios = {round(float(row["households_per_population"]), 10) for row in constant_density}
    assert len(ratios) == 1
    populations = [float(row["population"]) for row in constant_density]
    assert populations[0] < populations[-1]
    occupied_ratios = {
        round(float(row["occupied_dwellings"]) / float(row["population"]), 10)
        for row in constant_density
    }
    assert len(occupied_ratios) == 1


def test_list_of_assumptions_gives_the_pace_of_the_main_variant(tmp_path):
    cp, _ = _run(_setup(tmp_path), "listed")
    path = tmp_path / "listed" / cp["result_directory"] / "baseline_assumptions.csv"
    rows = {row["assumption_id"]: row["value"] for row in csv.DictReader(path.open())}
    assert float(rows["household_size_change_per_year"]) == pytest.approx(-0.0059, abs=1e-4)


def test_nearly_full_dwellings_do_not_lose_the_result(tmp_path):
    env = _setup(tmp_path)
    cp, _ = _run(env, "full", to=2026, assumptions={"opening_net_other_per_year": -5})
    result = tmp_path / "full" / cp["result_directory"]
    validation = json.loads((result / "validation.json").read_text())
    issue = next(
        item for item in validation["issues"]
        if item["check"] == "opening_need_above_dwelling_stock"
    )
    assert issue["profiles"] == ["long_term_pace", "recent_pace"]
    horizon = list(csv.DictReader((result / "horizon_summary.csv").open()))
    row = _horizon(horizon, "constant_population|long_term_pace|reference")
    assert row["status"] == "conditional_scenario"
    assert float(row["cumulative_gross_new_construction"]) > 0


def test_a_year_has_the_same_values_whatever_the_last_year_is(tmp_path):
    env, rows = _setup(tmp_path), {}
    for last_year in (2028, 2030):
        cp, _ = _run(env, f"to-{last_year}", to=last_year)
        path = tmp_path / f"to-{last_year}" / cp["result_directory"] / "demand_scenarios_annual.csv"
        rows[last_year] = {
            (row["scenario_id"], row["year"]): row["occupied_dwellings"]
            for row in csv.DictReader(path.open())
        }
    assert rows[2028]
    assert rows[2028].items() <= rows[2030].items()


def test_population_growth_and_construction_comparison(tmp_path):
    env = _setup(tmp_path)
    cp, _ = _run(env, "growth")
    result = env["workspace"] / "growth" / cp["result_directory"]
    horizon = list(csv.DictReader((result / "horizon_summary.csv").open()))
    reference = _horizon(horizon, "reference|households_as_in_2021|reference")
    assert float(reference["horizon_population"]) == 260.0
    assert float(reference["horizon_households"]) > 96.0
    assert float(reference["horizon_occupied_dwellings"]) > 90.0
    assert float(reference["cumulative_gross_new_construction"]) > 0.0
    assert float(reference["required_average_annual_construction_per_1000_population"]) > 0.0
    assert float(reference["historical_mean_annual_completions"]) == pytest.approx(2.0)
    assert reference["historical_comparison_status"] == "observed"
    comparison = list(csv.DictReader((result / "construction_comparison.csv").open()))
    zero = next(
        row
        for row in comparison
        if row["construction_scenario"] == "zero_new_construction"
        and row["assumption_profile"] == "households_as_in_2021"
    )
    required = float(zero["required_cumulative_gross_new_construction"])
    assert float(zero["specified_cumulative_gross_new_construction"]) == 0.0
    assert float(zero["construction_surplus_deficit_units"]) == pytest.approx(-required)
    historical = next(
        row
        for row in comparison
        if row["construction_scenario"] == "historical_continuation"
        and row["assumption_profile"] == "households_as_in_2021"
    )
    assert float(historical["specified_cumulative_gross_new_construction"]) == pytest.approx(10.0)
    assert float(historical["construction_surplus_deficit_units"]) == pytest.approx(10.0 - required)
    assert historical["status"] == "conditional_scenario"
    supply = list(csv.DictReader((result / "construction_supply_annual.csv").open()))
    assert supply
    assert all(row["status"] == "conditional_scenario" for row in supply)


def test_multiple_households_sharing_one_dwelling_are_preserved(tmp_path):
    env = _setup(tmp_path)
    cp, _ = _run(env, "sharing")
    result = env["workspace"] / "sharing" / cp["result_directory"]
    baseline = {row["field"]: row for row in csv.DictReader((result / "baseline_stock.csv").open())}
    assert float(baseline["census_households_total"]["value"]) == 96.0
    assert float(baseline["census_dwellings_occupied"]["value"]) == 90.0
    assert float(baseline["census_households_per_occupied_dwelling"]["value"]) == pytest.approx(
        96 / 90
    )
    annual = list(csv.DictReader((result / "demand_scenarios_annual.csv").open()))
    row = next(
        row
        for row in annual
        if row["scenario_id"] == "constant_population|households_as_in_2021|reference"
        and row["year"] == "2026"
    )
    assert float(row["households"]) == pytest.approx(96.0)
    assert float(row["occupied_dwellings"]) == pytest.approx(90.0)
    assert float(row["effective_households_per_occupied_dwelling"]) == pytest.approx(96 / 90)
    assert float(row["households"]) != float(row["occupied_dwellings"])


def test_missing_baseline_observation_fails_without_zero_substitution(tmp_path):
    env = _setup(tmp_path, housing={"missing_field": "households_total"})
    with pytest.raises(ValueError, match="Housing demand validation failed"):
        _run(env, "missing")
    out = env["workspace"] / "missing"
    checkpoint = json.loads((out / "checkpoint.json").read_text())
    assert checkpoint["state"] == "validation_failed"
    result = out / checkpoint["result_directory"]
    validation = json.loads((result / "validation.json").read_text())
    assert validation["status"] == "validation_failed"
    assert any(issue["check"] == "baseline_missing_observation" for issue in validation["issues"])
    baseline = {row["field"]: row for row in csv.DictReader((result / "baseline_stock.csv").open())}
    assert baseline["census_households_total"]["status"] == "unavailable"
    assert baseline["census_households_total"]["value"] == ""
    evidence = json.loads((result / "evidence.json").read_text())
    assert evidence["status"] == "validation_failed"
    assert evidence["findings"]
    assert all(finding["status"] == "rejected" for finding in evidence["findings"])
    assert all(finding["value"] is None for finding in evidence["findings"])


def test_replacement_construction_and_partial_vacancy_activation(tmp_path):
    env = _setup(tmp_path)
    cp, _ = _run(env, "stock")
    result = env["workspace"] / "stock" / cp["result_directory"]
    horizon = list(csv.DictReader((result / "horizon_summary.csv").open()))
    base = _horizon(horizon, "reference|households_as_in_2021|reference")
    replacement = _horizon(horizon, "reference|households_as_in_2021|replacement_maintenance")
    activation = _horizon(horizon, "reference|households_as_in_2021|partial_vacancy_activation")
    assert float(replacement["cumulative_losses"]) > 0.0
    assert float(replacement["cumulative_gross_new_construction"]) > float(
        base["cumulative_gross_new_construction"]
    )
    assert float(replacement["required_average_annual_construction"]) > float(
        base["required_average_annual_construction"]
    )
    annual = list(csv.DictReader((result / "demand_scenarios_annual.csv").open()))
    replacement_rows = [
        row
        for row in annual
        if row["scenario_id"] == "reference|households_as_in_2021|replacement_maintenance"
    ]
    assert any(float(row["replacement_need_within_occupied_gap"]) > 0 for row in replacement_rows)
    assert any(float(row["losses"]) > 0 for row in replacement_rows)
    assert float(activation["cumulative_reuse"]) > 0.0
    assert float(activation["cumulative_reuse"]) <= 10.0 * 0.25 + 1e-6
    assert float(activation["cumulative_gross_new_construction"]) < float(
        base["cumulative_gross_new_construction"]
    )
    assert float(base["cumulative_gross_new_construction"]) - float(
        activation["cumulative_gross_new_construction"]
    ) == pytest.approx(float(activation["cumulative_reuse"]))
    baseline_assumptions = {
        row["assumption_id"]: row
        for row in csv.DictReader((result / "baseline_assumptions.csv").open())
    }
    assert (
        baseline_assumptions["annual_stock_loss_rate"]["status"]
        == "explicit_zero_assumption_not_observed"
    )
    assert (
        baseline_assumptions["census_vacancy_activation_share"]["status"]
        == "explicit_zero_assumption_not_observed"
    )
    replacement_file = list(
        csv.DictReader((result / "replacement_activation_scenarios.csv").open())
    )
    assert {row["stock_scenario"] for row in replacement_file} >= {
        "reference",
        "replacement_maintenance",
        "partial_vacancy_activation",
    }


def test_stock_flow_identities_and_cumulative_reconciliation(tmp_path):
    env = _setup(tmp_path)
    cp, _ = _run(env, "identities")
    result = env["workspace"] / "identities" / cp["result_directory"]
    validation = json.loads((result / "validation.json").read_text())
    assert validation["stock_flow_identities"]["status"] == "passed"
    assert validation["stock_flow_identities"]["failed_rows"] == 0
    annual = list(csv.DictReader((result / "demand_scenarios_annual.csv").open()))
    assert annual
    by_scenario = {}
    for row in annual:
        if row["status"] != "conditional_scenario":
            continue
        opening = float(row["opening_total_stock"])
        closing = float(row["total_stock_if_requirements_met"])
        constructed = float(row["gross_new_construction"])
        conversions = float(row["conversion_additions"])
        losses = float(row["losses"])
        assert closing == pytest.approx(opening + constructed + conversions - losses, abs=1e-5)
        assert abs(float(row["stock_flow_identity_residual"])) < 1e-5
        by_scenario.setdefault(row["scenario_id"], []).append(row)
    for rows in by_scenario.values():
        rows.sort(key=lambda item: int(item["year"]))
        for field in ("gross_new_construction", "reuse", "conversion_additions", "losses"):
            total = sum(float(row[field]) for row in rows)
            assert float(rows[-1][f"cumulative_{field}"]) == pytest.approx(total, abs=1e-5)
    requirements = list(csv.DictReader((result / "construction_requirements.csv").open()))
    assert len(requirements) == len(
        [row for row in annual if row["status"] == "conditional_scenario"]
    )


def test_unavailable_and_malformed_demographic_scenarios_are_isolated(tmp_path):
    env = _setup(tmp_path)
    cp, _ = _run(env, "unavailable")
    result = env["workspace"] / "unavailable" / cp["result_directory"]
    validation = json.loads((result / "validation.json").read_text())
    assert any(
        issue.get("check") == "demographic_scenario_unavailable"
        and issue.get("demographic_scenario") == "unavailable_scenario"
        for issue in validation["issues"]
    )
    horizon = list(csv.DictReader((result / "horizon_summary.csv").open()))
    unavailable = _horizon(horizon, "unavailable_scenario|long_term_pace|reference")
    assert unavailable["status"] == "unavailable"
    assert "reference|households_as_in_2021|reference" in {row["scenario_id"] for row in horizon}
    available = _horizon(horizon, "reference|households_as_in_2021|reference")
    assert available["status"] == "conditional_scenario"
    # Missing age groups for one scenario must reject that scenario, preserving others.
    env2 = _setup(tmp_path / "second")
    groups_path = env2["demo_result"] / "projection_groups.csv"
    rows = [
        row
        for row in csv.DictReader(groups_path.open())
        if row["scenario_or_method"] != "declining"
    ]
    fields = list(rows[0])
    _write_csv(groups_path, fields, rows)
    checkpoint = json.loads((env2["demo_dir"] / "checkpoint.json").read_text())
    checkpoint["files"]["projection_groups.csv"] = hashlib.sha256(
        groups_path.read_bytes()
    ).hexdigest()
    _write_json(env2["demo_dir"] / "checkpoint.json", checkpoint)
    cp2, _ = _run(env2, "malformed")
    result2 = env2["workspace"] / "malformed" / cp2["result_directory"]
    validation2 = json.loads((result2 / "validation.json").read_text())
    assert any(
        issue.get("check") == "demographic_scenario_unavailable"
        and issue.get("demographic_scenario") == "declining"
        for issue in validation2["issues"]
    )
    horizon2 = list(csv.DictReader((result2 / "horizon_summary.csv").open()))
    assert _horizon(horizon2, "declining|long_term_pace|reference")["status"] in {
        "rejected",
        "unavailable",
    }
    available = _horizon(horizon2, "reference|households_as_in_2021|reference")
    assert available["status"] == "conditional_scenario"


def test_migration_turnover_is_aggregate_non_additive_and_no_double_counting(tmp_path):
    env = _setup(tmp_path)
    cp, _ = _run(env, "migration")
    result = env["workspace"] / "migration" / cp["result_directory"]
    turnover = list(csv.DictReader((result / "migration_turnover.csv").open()))
    assert turnover
    for row in turnover:
        assert row["scope"] == "aggregate_combined"
        assert row["additive_to_stock_requirement"] == "False"
        assert row["already_included_in_demographic_scenario"] == "True"
        assert row["domestic_international_split_available"] == "False"
        assert row["double_counting_prevented"] == "True"
        assert row["status"] in {"illustrative_conditional_turnover_not_additive", "unavailable"}
    fields = set(turnover[0])
    assert not any(
        "domestic" in field and field != "domestic_international_split_available"
        for field in fields
    )
    assert not any(
        "international" in field and field != "domestic_international_split_available"
        for field in fields
    )
    reference = next(
        row
        for row in turnover
        if row["demographic_scenario"] == "reference" and row["year"] == "2026"
    )
    assert float(reference["arrivals"]) == pytest.approx(6.0)
    assert float(reference["departures"]) == pytest.approx(3.0)
    comparison = list(csv.DictReader((result / "migration_scenario_comparison.csv").open()))
    assert comparison
    assert all(row["additive_to_other_scenarios"] == "False" for row in comparison)
    assert all(row["double_counting_prevented"] == "True" for row in comparison)
    reference_comparison = next(
        row
        for row in comparison
        if row["demographic_scenario"] == "reference" and row["year"] == "2030"
    )
    assert float(
        reference_comparison["additional_occupied_dwellings_vs_reference"]
    ) == pytest.approx(0.0)
    annual_fields = set(csv.DictReader((result / "demand_scenarios_annual.csv").open()).fieldnames)
    assert not any("turnover" in field for field in annual_fields)


def test_population_target_scenarios_are_conditional_scaled_requirements(tmp_path):
    env = _setup(tmp_path)
    cp, _ = _run(
        env,
        "targets",
        assumptions={"population_targets": [{"label": "grow270", "population": 270}]},
    )
    result = env["workspace"] / "targets" / cp["result_directory"]
    target_rows = list(csv.DictReader((result / "population_target_scenarios.csv").open()))
    horizon = next(row for row in target_rows if row["year"] == "2030")
    assert horizon["status"] == "conditional_scenario"
    assert float(horizon["target_population"]) == 270.0
    assert float(horizon["population"]) == pytest.approx(270.0, abs=1e-4)
    assert float(horizon["occupied_dwellings"]) > 97.5
    assert float(horizon["cumulative_gross_new_construction"]) > 7.5
    assert "scale_reference_age_structure" in horizon["method"]
    assert horizon["conditionality"] == "conditional_scaled_population_target_not_forecast"
    scenario_defs = list(csv.DictReader((result / "scenario_definitions.csv").open()))
    assert any(
        row["kind"] == "population_target" and row["key"] == "grow270" for row in scenario_defs
    )


def test_sensitivity_inputs_are_traceable_and_recomputable(tmp_path):
    env = _setup(tmp_path)
    cp, _ = _run(env, "sens")
    result = env["workspace"] / "sens" / cp["result_directory"]
    parameters = json.loads((result / "parameters.json").read_text())
    definitions = list(csv.DictReader((result / "sensitivity_definitions.csv").open()))
    rows = list(csv.DictReader((result / "sensitivity.csv").open()))
    dimensions = {row["sensitivity_dimension"] for row in definitions}
    assert dimensions == {
        "dwelling_stock_replacement_rates",
        "activation_of_unoccupied_dwellings",
        "future_construction_intensity",
        "baseline_housing_stock_uncertainty",
    }
    definition = next(
        row
        for row in definitions
        if row["sensitivity_dimension"] == "dwelling_stock_replacement_rates"
        and row["sensitivity_label"] == "loss_rate_0_005"
    )
    base_options = parameters["profiles"]["long_term_pace"]["effective_options"]
    overrides = json.loads(definition["overrides_json"])
    expected_options = {**base_options, **overrides}
    assert overrides == {"annual_stock_loss_rate": 0.005}
    assert json.loads(definition["effective_options_json"]) == expected_options
    assert json.loads(definition["parameter_value"]) == overrides
    assert (
        float(json.loads(definition["base_parameter_value"])["annual_stock_loss_rate"])
        == 0.0
    )
    variant = next(
        row
        for row in rows
        if row["sensitivity_dimension"] == "dwelling_stock_replacement_rates"
        and row["sensitivity_label"] == "loss_rate_0_005"
        and row["year"] == "2030"
    )
    assert json.loads(variant["input_options_json"]) == expected_options
    assert json.loads(variant["input_overrides_json"]) == overrides
    assert variant["status"] == "conditional_scenario"
    annual = list(csv.DictReader((result / "demand_scenarios_annual.csv").open()))
    base = next(
        row
        for row in annual
        if row["scenario_id"] == "reference|long_term_pace|reference" and row["year"] == "2030"
    )
    base_gross = float(base["cumulative_gross_new_construction"])
    variant_gross = float(variant["cumulative_gross_new_construction"])
    assert variant_gross > base_gross
    assert float(variant["cumulative_gross_new_construction_delta"]) == pytest.approx(
        variant_gross - base_gross
    )
    assert float(variant["baseline_cumulative_gross_new_construction"]) == pytest.approx(base_gross)
    construction = next(
        row
        for row in rows
        if row["sensitivity_dimension"] == "future_construction_intensity"
        and row["sensitivity_label"] == "historical_factor_1_5"
        and row["year"] == "2030"
    )
    assert float(construction["parameter_value"]) == 1.5
    assert float(construction["specified_cumulative_gross_new_construction"]) == pytest.approx(
        2.0 * 1.5 * 5
    )
    assert float(construction["accommodated_population_capacity"]) > 0.0
    stock_uncertainty = next(
        row
        for row in definitions
        if row["sensitivity_dimension"] == "baseline_housing_stock_uncertainty"
        and row["sensitivity_label"] == "opening_other_net_minus"
    )
    assert (
        json.loads(stock_uncertainty["effective_options_json"])["opening_net_other_per_year"]
        == -0.05
    )
    assert {
        "dwelling_stock_replacement_rates",
        "activation_of_unoccupied_dwellings",
        "baseline_housing_stock_uncertainty",
    } <= {row["sensitivity_dimension"] for row in rows}


def test_dependency_tampering_and_incompatible_years_are_rejected(tmp_path):
    env = _setup(tmp_path)
    tampered = env["housing_result"] / "annual_construction.csv"
    tampered.write_text(tampered.read_text() + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Explicit housing run is not a valid reusable dependency"):
        _run(env, "tampered")
    other = tmp_path / "other"
    housing_dir, _ = _make_housing(other, last_year=2024)
    demo_dir, _ = _make_demography(other)
    with pytest.raises(ValueError, match="incompatible"):
        housing_demand.run(
            NAME,
            district=DISTRICT,
            runs_root=other / "runs",
            out=other / "out",
            demography_run=demo_dir,
            housing_run=housing_dir,
            offline=True,
        )


def test_sensitivity_impossible_assumptions_are_rejected(tmp_path):
    env = _setup(tmp_path)
    with pytest.raises(ValueError, match="between 0 and 1"):
        _run(env, "badfrac", assumptions={"annual_stock_loss_rate": 1.5})
    with pytest.raises(ValueError, match="flat_singleton_rate must be true"):
        _run(env, "badrate", assumptions={"flat_singleton_rate": False})
    with pytest.raises(ValueError, match="must be positive"):
        _run(env, "badtarget", assumptions={"population_targets": [0]})


def test_analytical_identity_checkpoint_reuse_and_tamper_detection(tmp_path):
    env = _setup(tmp_path)
    cp, reused = _run(env, "a")
    assert reused is False
    destination = env["workspace"] / "a" / cp["result_directory"]
    again, reused_again = _run(env, "a")
    assert reused_again is True
    assert again["fingerprint"] == cp["fingerprint"]
    cp_b, reused_b = _run(env, "b", offline=False)
    assert reused_b is False
    assert cp_b["analytical_fingerprint"] == cp["analytical_fingerprint"]
    assert cp_b["analytical_files"] == cp["analytical_files"]
    assert cp_b["artifact_fingerprint"] != cp["artifact_fingerprint"]
    destination_b = env["workspace"] / "b" / cp_b["result_directory"]
    assert (destination / "parameters.json").read_bytes() == (
        destination_b / "parameters.json"
    ).read_bytes()
    assert (destination / "run_identity.json").read_bytes() == (
        destination_b / "run_identity.json"
    ).read_bytes()
    execution_a = json.loads((destination / "execution.json").read_text())
    execution_b = json.loads((destination_b / "execution.json").read_text())
    assert execution_a["invocation"]["offline"] is True
    assert execution_b["invocation"]["offline"] is False
    assert execution_a != execution_b
    # Tampering an analytical output invalidates reuse and restores the verified output.
    before = (destination / "evidence.json").read_bytes()
    (destination / "evidence.json").write_text("tampered\n", encoding="utf-8")
    fresh, fresh_reused = _run(env, "a")
    assert fresh_reused is False
    assert (destination / "evidence.json").read_bytes() == before
    assert fresh["fingerprint"] == cp["fingerprint"]
    # Unexpected extra file invalidates reuse and is removed on fresh recompute.
    extra = destination / "unexpected.txt"
    extra.write_text("extra\n", encoding="utf-8")
    fresh2, fresh2_reused = _run(env, "a")
    assert fresh2_reused is False
    assert not extra.exists()
    # A second fresh offline workspace run reproduces identical analytical files.
    cp_c, _ = _run(env, "c", offline=True)
    assert cp_c["analytical_fingerprint"] == cp["analytical_fingerprint"]
    assert cp_c["analytical_files"] == cp["analytical_files"]


def test_auto_discovery_records_rejected_candidates_and_stale_failed_checkpoint(tmp_path):
    env = _setup(tmp_path)
    bad = env["runs_root"] / "bad-housing"
    shutil.copytree(env["housing_dir"], bad)
    bad_result = bad / "results" / "housing-fp"
    annual = bad_result / "annual_construction.csv"
    annual.write_text(annual.read_text() + "\n", encoding="utf-8")
    cp, reused = housing_demand.run(
        NAME,
        district=DISTRICT,
        runs_root=env["runs_root"],
        out=env["workspace"] / "auto",
        offline=True,
    )
    assert reused is False
    result = env["workspace"] / "auto" / cp["result_directory"]
    execution = json.loads((result / "execution.json").read_text())
    assert any(
        item.get("kind") == "housing" and "hash" in item.get("reason", "").lower()
        for item in execution["dependency_resolution"]["rejected_candidates"]
    )
    assert execution["dependency_resolution"]["housing"]["selected"]["fingerprint"] == "housing-fp"
    assert execution["dependency_resolution"]["demography"]["selected"]["fingerprint"] == "demo-fp"
    # A stale validation_failed checkpoint is not reused; the run is recomputed.
    checkpoint_path = env["workspace"] / "auto" / "checkpoint.json"
    stale = json.loads(checkpoint_path.read_text())
    stale["state"] = "validation_failed"
    stale["validation_status"] = "validation_failed"
    checkpoint_path.write_text(json.dumps(stale), encoding="utf-8")
    cp2, reused2 = housing_demand.run(
        NAME,
        district=DISTRICT,
        runs_root=env["runs_root"],
        out=env["workspace"] / "auto",
        offline=True,
    )
    assert reused2 is False
    assert cp2["fingerprint"] == cp["fingerprint"]
    assert cp2["state"] in {"complete", "complete_with_limitations"}


def _edit_csv(path, mutate):
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    fields = list(rows[0]) if rows else []
    mutate(rows)
    _write_csv(path, fields, rows)


def _refresh_checkpoint(run_dir):
    checkpoint_path = run_dir / "checkpoint.json"
    checkpoint = json.loads(checkpoint_path.read_text())
    result = run_dir / checkpoint["result_directory"]
    files = _hashes(result)
    checkpoint["files"] = files
    if checkpoint.get("analytical_files") is not None:
        execution_name = checkpoint.get("execution_metadata_file") or "execution.json"
        checkpoint["analytical_files"] = {
            name: digest for name, digest in files.items() if name != execution_name
        }
    checkpoint_path.write_text(
        json.dumps(checkpoint, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def test_horizon_opening_households_use_model_opening_not_first_projection_year(tmp_path):
    env = _setup(tmp_path)
    cp, _ = _run(env, "d1")
    result = env["workspace"] / "d1" / cp["result_directory"]
    horizon = list(csv.DictReader((result / "horizon_summary.csv").open()))
    growth = _horizon(horizon, "reference|households_as_in_2021|reference")
    assert float(growth["opening_households"]) == pytest.approx(96.0)
    assert float(growth["horizon_households"]) == pytest.approx(104.0)
    assert float(growth["households_change"]) == pytest.approx(8.0)
    assert float(growth["opening_population"]) == pytest.approx(240.0)
    assert float(growth["population_change"]) == pytest.approx(20.0)
    decline = _horizon(horizon, "declining|households_as_in_2021|reference")
    assert float(decline["opening_households"]) == pytest.approx(96.0)
    assert float(decline["horizon_households"]) == pytest.approx(80.0)
    assert float(decline["households_change"]) == pytest.approx(-16.0)
    cp1, _ = _run(env, "d1-one", to=2026)
    result1 = env["workspace"] / "d1-one" / cp1["result_directory"]
    horizon1 = list(csv.DictReader((result1 / "horizon_summary.csv").open()))
    one_year = _horizon(horizon1, "reference|households_as_in_2021|reference")
    assert int(one_year["years_projected"]) == 1
    assert float(one_year["opening_households"]) == pytest.approx(96.0)
    assert float(one_year["horizon_households"]) == pytest.approx(97.6)
    assert float(one_year["households_change"]) == pytest.approx(1.6)
    annual = list(csv.DictReader((result1 / "demand_scenarios_annual.csv").open()))
    annual_row = next(
        row
        for row in annual
        if row["scenario_id"] == "reference|households_as_in_2021|reference"
        and row["year"] == "2026"
    )
    assert float(annual_row["model_opening_households"]) == pytest.approx(96.0)


def test_construction_supply_preserves_released_dwelling_policy_nonmonotone(tmp_path):
    from municipal_framework import housing_model

    ages = {("male", "30_34"): 100.0, ("female", "30_34"): 100.0}
    rates = {key: 0.2 for key in ages}
    anchor = housing_model.household_anchor(ages, 200.0, 200.0, 100.0, 40.0, 100.0, rates)
    base_age = dict(ages)
    scenario_info = {
        "ages": {
            2026: {("male", "30_34"): 50.0, ("female", "30_34"): 50.0},
            2027: {("male", "30_34"): 100.0, ("female", "30_34"): 100.0},
        },
        "events": {
            2026: {"opening_population": 200.0, "closing_population": 100.0},
            2027: {"opening_population": 100.0, "closing_population": 200.0},
        },
        "status": "available",
    }
    opening = {
        "census_stock": 100.0,
        "census_vacancies": 0.0,
        "entire_calendar_additions": 0.0,
        "boundary_year_completions": 0.0,
        "includes_2025_method_change": False,
    }
    base_options = {
        "opening_2021_completions_fraction": 0.0,
        "opening_net_other_per_year": 0.0,
        "census_vacancy_activation_share": 0.0,
        "annual_stock_loss_rate": 0.0,
        "annual_conversion_rate": 0.0,
        "released_units_reusable_share": 0.0,
        "market_reserve_per_occupied": 0.0,
        "household_size_change_per_year": 0.0,
        "flat_singleton_rate": True,
    }
    for share, expected_unmet, expected_capacity in [
        (0.0, 50.0, 50.0),
        (0.5, 25.0, 75.0),
        (1.0, 0.0, 100.0),
    ]:
        options = {**base_options, "released_units_reusable_share": share}
        requirement = housing_demand._simulate_path(
            CODE,
            "nonmonotone",
            scenario_info,
            "reference",
            options,
            opening,
            anchor,
            base_age,
            rates,
            2025,
            2027,
        )
        year2_requirement = requirement[-1]
        assert year2_requirement["gross_new_construction"] == pytest.approx(
            expected_unmet, abs=1e-6
        )
        supply = housing_demand._simulate_construction_supply(
            CODE,
            "nonmonotone",
            scenario_info,
            "reference",
            options,
            options,
            opening,
            anchor,
            base_age,
            rates,
            2025,
            2027,
            lambda year_value: 0.0,
        )
        year1, year2 = supply
        assert year1["occupied_dwellings_supported_at_close"] == pytest.approx(50.0)
        assert year1["released_units_to_reusable"] == pytest.approx(50.0 * share)
        assert year1["released_units_to_other_unoccupied"] == pytest.approx(50.0 * (1 - share))
        assert year2["unmet_occupied_requirement_units"] == pytest.approx(expected_unmet)
        assert year2["housing_surplus_deficit_units"] == pytest.approx(expected_capacity - 100.0)
        assert year2["available_occupied_dwelling_capacity"] == pytest.approx(expected_capacity)
        assert year2["occupied_dwellings_supported_at_close"] == pytest.approx(expected_capacity)
        assert year2["closing_total_stock"] == pytest.approx(100.0)
    # Stock losses and gap-limited conversions preserve physical reconciliation and release policy.
    options = {
        **base_options,
        "released_units_reusable_share": 0.5,
        "annual_stock_loss_rate": 0.01,
        "annual_conversion_rate": 0.02,
    }
    supply = housing_demand._simulate_construction_supply(
        CODE,
        "nonmonotone",
        scenario_info,
        "reference",
        options,
        options,
        opening,
        anchor,
        base_age,
        rates,
        2025,
        2027,
        lambda year_value: 0.0,
    )
    for row in supply:
        assert row["closing_total_stock"] == pytest.approx(
            row["opening_total_stock"] - row["losses"] + row["conversion_additions_for_occupancy"],
            abs=1e-6,
        )
        assert row["conversion_additions_for_occupancy"] <= 2.0 + 1e-6
        assert row["other_unoccupied_at_close"] >= 0.0
    # No gap means no conversion addition.
    constant_info = {
        "ages": {
            2026: {("male", "30_34"): 100.0, ("female", "30_34"): 100.0},
            2027: {("male", "30_34"): 100.0, ("female", "30_34"): 100.0},
        },
        "events": {
            2026: {"opening_population": 200.0, "closing_population": 200.0},
            2027: {"opening_population": 200.0, "closing_population": 200.0},
        },
        "status": "available",
    }
    constant_supply = housing_demand._simulate_construction_supply(
        CODE,
        "constant",
        constant_info,
        "reference",
        {**base_options, "annual_conversion_rate": 0.02},
        {**base_options, "annual_conversion_rate": 0.02},
        opening,
        anchor,
        base_age,
        rates,
        2025,
        2027,
        lambda year_value: 0.0,
    )
    assert all(row["conversion_additions_for_occupancy"] == 0.0 for row in constant_supply)


def test_cross_domain_population_mismatch_rejected_and_alternate_candidate_selected(tmp_path):
    env = _setup(tmp_path)
    alternative = env["runs_root"] / "housing-alternative"
    shutil.copytree(env["housing_dir"], alternative)

    def mutate(rows):
        for row in rows:
            if row["municipality_code"] == CODE and row["year"] == "2025":
                row["population"] = "999"

    _edit_csv(env["housing_result"] / "annual_construction.csv", mutate)
    _refresh_checkpoint(env["housing_dir"])
    with pytest.raises(ValueError, match="annual population differs"):
        _run(env, "mismatch")
    cp, _ = housing_demand.run(
        NAME,
        district=DISTRICT,
        runs_root=env["runs_root"],
        out=env["workspace"] / "mismatch-auto",
        offline=True,
    )
    result = env["workspace"] / "mismatch-auto" / cp["result_directory"]
    execution = json.loads((result / "execution.json").read_text())
    harness_rejections = [
        item
        for item in execution["dependency_resolution"]["rejected_candidates"]
        if item.get("kind") == "housing" and "annual population differs" in item.get("reason", "")
    ]
    assert harness_rejections
    validation = json.loads((result / "validation.json").read_text())
    reconciliation = validation["baseline"]["cross_domain_population_reconciliation"]
    assert reconciliation["status"] == "consistent"
    assert 2025 in reconciliation["comparable_years"]
    assert validation["baseline"]["population_reference_check"]["comparison_role"] == (
        "contextual_only_different_reference_dates_not_an_equality_test"
    )


def test_cross_domain_bridge_missing_years_rejected_and_population_overlap_unavailable(tmp_path):
    env = _setup(tmp_path)
    alternative = env["runs_root"] / "housing-alternative"
    shutil.copytree(env["housing_dir"], alternative)

    def reject_bridge(rows):
        for row in rows:
            if row["municipality_code"] == CODE and row["year"] == "2024":
                row["completion_status"] = "rejected"
                row["status"] = "rejected"
                row["completed_dwellings"] = ""

    _edit_csv(env["housing_result"] / "annual_construction.csv", reject_bridge)
    _refresh_checkpoint(env["housing_dir"])
    with pytest.raises(ValueError, match="required opening-bridge completion years: 2024"):
        _run(env, "bridge-missing")
    cp, _ = housing_demand.run(
        NAME,
        district=DISTRICT,
        runs_root=env["runs_root"],
        out=env["workspace"] / "bridge-auto",
        offline=True,
    )
    assert cp["state"] in {"complete", "complete_with_limitations"}
    # Housing with rejected population overlap remains usable with explicit limitation and
    # preserves independent construction counts.
    env2 = _setup(tmp_path / "unavailable-overlap")

    def reject_population(rows):
        for row in rows:
            if row["municipality_code"] == CODE:
                row["population"] = ""
                row["population_status"] = "unavailable"

    _edit_csv(env2["housing_result"] / "annual_construction.csv", reject_population)
    _refresh_checkpoint(env2["housing_dir"])
    cp2, _ = _run(env2, "overlap-missing")
    result2 = env2["workspace"] / "overlap-missing" / cp2["result_directory"]
    validation2 = json.loads((result2 / "validation.json").read_text())
    assert any(
        issue.get("check") == "cross_domain_population_overlap_unavailable"
        for issue in validation2["issues"]
    )
    horizon2 = list(csv.DictReader((result2 / "horizon_summary.csv").open()))
    reference = _horizon(horizon2, "reference|households_as_in_2021|reference")
    assert float(reference["cumulative_gross_new_construction"]) > 0.0


def test_census_march_and_annual_december_population_are_not_forced_equal(tmp_path):
    env = _setup(tmp_path)
    _edit_csv(
        env["demo_result"] / "annual.csv",
        lambda rows: [row.update({"population": "200"}) for row in rows if row["year"] == "2021"],
    )
    _refresh_checkpoint(env["demo_dir"])
    _edit_csv(
        env["housing_result"] / "annual_construction.csv",
        lambda rows: [row.update({"population": "200"}) for row in rows if row["year"] == "2021"],
    )
    _refresh_checkpoint(env["housing_dir"])
    cp, _ = _run(env, "census-context")
    result = env["workspace"] / "census-context" / cp["result_directory"]
    validation = json.loads((result / "validation.json").read_text())
    baseline = {row["field"]: row for row in csv.DictReader((result / "baseline_stock.csv").open())}
    assert float(baseline["census_population_2021"]["value"]) == 240.0
    check = validation["baseline"]["population_reference_check"]
    assert (
        check["comparison_role"] == "contextual_only_different_reference_dates_not_an_equality_test"
    )
    assert not any(
        issue.get("check") == "census_demography_population_reference_difference"
        for issue in validation["issues"]
    )
    assert (
        validation["baseline"]["cross_domain_population_reconciliation"]["status"] == "consistent"
    )


def test_housing_identity_manifest_mismatch_rejected(tmp_path):
    env = _setup(tmp_path)
    evidence_path = env["housing_result"] / "evidence.json"
    evidence = json.loads(evidence_path.read_text())
    evidence["municipality"]["code"] = "999999"
    evidence_path.write_text(json.dumps(evidence), encoding="utf-8")
    _refresh_checkpoint(env["housing_dir"])
    with pytest.raises(ValueError, match="evidence municipality differs"):
        _run(env, "bad-identity")


def test_downstream_analytical_identity_ignores_dependency_execution_metadata(tmp_path):
    env = _setup(tmp_path)
    cp1, _ = _run(env, "d4-a")
    result1 = env["workspace"] / "d4-a" / cp1["result_directory"]
    # Add dependency execution metadata to housing and demography outputs without changing
    # their normalized analytical files.
    for run_dir, result in [
        (env["housing_dir"], env["housing_result"]),
        (env["demo_dir"], env["demo_result"]),
    ]:
        execution_path = result / "execution.json"
        execution_path.write_text(json.dumps({"offline": True}), encoding="utf-8")
        _refresh_checkpoint(run_dir)
    cp2, _ = _run(env, "d4-b")
    result2 = env["workspace"] / "d4-b" / cp2["result_directory"]
    assert cp2["analytical_fingerprint"] == cp1["analytical_fingerprint"]
    assert cp2["analytical_files"] == cp1["analytical_files"]
    assert cp2["artifact_fingerprint"] != cp1["artifact_fingerprint"]
    execution1 = json.loads((result1 / "execution.json").read_text())
    execution2 = json.loads((result2 / "execution.json").read_text())
    assert execution2["dependency_artifacts"]["housing"]["execution_metadata_file"] == (
        "execution.json"
    )
    assert "execution.json" in execution2["dependency_artifacts"]["housing"]["full_artifact_files"]
    assert (
        "execution.json"
        not in execution2["dependency_artifacts"]["housing"]["analytical_files_verified"]
    )
    assert (
        execution1["dependency_artifacts"]["housing"]["full_artifact_files"]
        != (execution2["dependency_artifacts"]["housing"]["full_artifact_files"])
    )
    parameters1 = json.loads((result1 / "parameters.json").read_text())
    parameters2 = json.loads((result2 / "parameters.json").read_text())
    assert "execution.json" not in parameters2["dependencies"]["housing"]["analytical_files"]
    assert parameters1 == parameters2
    sources = json.loads((result2 / "sources.json").read_text())
    assert "files" not in sources["dependencies"]["demography"]
    assert "execution.json" not in sources["dependencies"]["demography"]["analytical_files"]
    # Toggle dependency execution metadata content; analytical identity stays equal.
    for run_dir, result in [
        (env["housing_dir"], env["housing_result"]),
        (env["demo_dir"], env["demo_result"]),
    ]:
        (result / "execution.json").write_text(json.dumps({"offline": False}), encoding="utf-8")
        _refresh_checkpoint(run_dir)
    cp3, _ = _run(env, "d4-c")
    assert cp3["analytical_fingerprint"] == cp1["analytical_fingerprint"]
    assert cp3["analytical_files"] == cp1["analytical_files"]
    # Changing an actual analytical dependency input changes downstream identity even when the
    # upstream checkpoint fingerprint is unchanged and only file hashes are refreshed.
    _edit_csv(
        env["demo_result"] / "annual.csv",
        lambda rows: [row.update({"population": "241"}) for row in rows if row["year"] == "2010"],
    )
    _refresh_checkpoint(env["demo_dir"])
    cp4, _ = _run(env, "d4-d")
    assert cp4["analytical_fingerprint"] != cp1["analytical_fingerprint"]
    assert cp4["analytical_files"] != cp1["analytical_files"]
    # A housing checkpoint using the explicit analytical_files contract is supported too.
    housing_checkpoint_path = env["housing_dir"] / "checkpoint.json"
    housing_checkpoint = json.loads(housing_checkpoint_path.read_text())
    housing_checkpoint["analytical_files"] = {
        name: digest
        for name, digest in housing_checkpoint["files"].items()
        if name != "execution.json"
    }
    housing_checkpoint["execution_metadata_file"] = "execution.json"
    housing_checkpoint_path.write_text(json.dumps(housing_checkpoint), encoding="utf-8")
    cp5, _ = _run(env, "d4-e")
    assert cp5["analytical_fingerprint"] == cp4["analytical_fingerprint"]


def test_historical_exposure_status_and_contiguous_window(tmp_path):
    env = _setup(tmp_path)

    def reject_exposure(rows):
        for row in rows:
            if row["municipality_code"] == CODE and row["year"] == "2020":
                row["population_exposure_status"] = "rejected"

    _edit_csv(env["housing_result"] / "annual_construction.csv", reject_exposure)
    _refresh_checkpoint(env["housing_dir"])
    cp, _ = _run(env, "exposure")
    result = env["workspace"] / "exposure" / cp["result_directory"]
    validation = json.loads((result / "validation.json").read_text())
    assert any(
        issue.get("check") == "historical_construction_exposure_unavailable"
        for issue in validation["issues"]
    )
    baseline = {row["field"]: row for row in csv.DictReader((result / "baseline_stock.csv").open())}
    assert float(baseline["historical_mean_annual_completions"]["value"]) == pytest.approx(2.0)
    assert baseline["historical_mean_intensity_per_1000"]["value"] == ""
    assert baseline["historical_mean_intensity_per_1000"]["status"] == "unavailable"
    source_ids = json.loads(baseline["historical_mean_annual_completions"]["source_ids"])
    assert "demography:demo-fp" in source_ids
    horizon = list(csv.DictReader((result / "horizon_summary.csv").open()))
    reference = _horizon(horizon, "reference|households_as_in_2021|reference")
    assert reference["historical_intensity_status"] == "unavailable"
    assert float(reference["historical_mean_annual_completions"]) == pytest.approx(2.0)
    comparison = list(csv.DictReader((result / "construction_comparison.csv").open()))
    continuation = next(
        row
        for row in comparison
        if row["construction_scenario"] == "historical_continuation"
        and row["assumption_profile"] == "households_as_in_2021"
    )
    assert float(continuation["specified_cumulative_gross_new_construction"]) == pytest.approx(10.0)
    # Rejecting a middle completion year stops the contiguous window instead of skipping it.
    env2 = _setup(tmp_path / "gaps")

    def reject_middle_completion(rows):
        for row in rows:
            if row["municipality_code"] == CODE and row["year"] == "2020":
                row["completion_status"] = "rejected"
                row["status"] = "rejected"
                row["completed_dwellings"] = ""

    _edit_csv(env2["housing_result"] / "annual_construction.csv", reject_middle_completion)
    _refresh_checkpoint(env2["housing_dir"])
    cp2, _ = _run(env2, "gap-window")
    result2 = env2["workspace"] / "gap-window" / cp2["result_directory"]
    validation2 = json.loads((result2 / "validation.json").read_text())
    coverage = validation2["baseline"]["historical_coverage"]
    assert coverage["window_start"] == 2021
    assert coverage["window_end"] == 2024
    assert coverage["window_contiguous"] is True
    assert coverage["years_used"] == [2021, 2022, 2023, 2024]
    assert coverage["mean_annual_completions"] == pytest.approx(2.0)
    historical_rows = list(
        csv.DictReader((result2 / "historical_construction_intensity.csv").open())
    )
    assert not any(
        row["year"] == "2019" and row["included_in_historical_completion_window"] == "True"
        for row in historical_rows
    )


def test_opening_bridge_territorial_break_bounds_and_report_semantics(tmp_path):
    env = _setup(tmp_path)

    def territory_break(rows):
        for row in rows:
            if row["municipality_code"] == CODE and row["year"] == "2022":
                row["territorial_break"] = "True"

    _edit_csv(env["housing_result"] / "annual_construction.csv", territory_break)
    _refresh_checkpoint(env["housing_dir"])
    cp, _ = _run(env, "bridge-break")
    result = env["workspace"] / "bridge-break" / cp["result_directory"]
    validation = json.loads((result / "validation.json").read_text())
    assert any(
        issue.get("check") == "opening_stock_bridge_crosses_territorial_break"
        and issue.get("years") == [2022]
        for issue in validation["issues"]
    )
    bridge = validation["baseline"]["opening_stock_bridge_breaks"]
    assert bridge["territorial_break_years"] == [2022]
    assert bridge["method_break_years"] == [2025]
    bounds = bridge["bounds"]
    assert bounds["status"] == "conditional_bounds_not_harmonized"
    assert bounds["reference_including_accepted_break_year_completions"] == pytest.approx(
        bounds["lower_excluding_break_year_completions"] + 5.0
    )
    baseline = {row["field"]: row for row in csv.DictReader((result / "baseline_stock.csv").open())}
    assert float(
        baseline["opening_modelled_physical_stock_lower_bound_excluding_break_year_completions"][
            "value"
        ]
    ) == pytest.approx(
        109 + 2 * SHARE_OF_2021_AFTER_CENSUS - 5.0
    )
    assert baseline["opening_modelled_physical_stock"]["status"] in {
        "modelled",
        "modelled_conditional_bound",
    }
    report = (result / "report.md").read_text()
    assert "2015–2024" in report
    assert "Podmíněná potřeba" in report
    assert "100,0" in report or "100.0" in report
    horizon = list(csv.DictReader((result / "horizon_summary.csv").open()))
    reference = _horizon(horizon, "reference|households_as_in_2021|reference")
    assert reference["required_intensity_denominator_basis"] == (
        "mean_projected_closing_population"
    )
    assert reference["historical_intensity_denominator_basis"] == (
        "sum_published_population_exposure"
    )
    assert float(
        reference["required_gross_construction_vs_historical_annual_ratio"]
    ) == pytest.approx(
        float(reference["required_average_annual_construction"])
        / float(reference["historical_mean_annual_completions"])
    )


def test_every_household_profile_and_sensitivity_is_admitted_to_evidence(tmp_path):
    """Issues #39 and #31: profile rows and sensitivities are published from evidence."""
    env = _setup(tmp_path)
    cp, _ = _run(env, "profiles")
    result = env["workspace"] / "profiles" / cp["result_directory"]
    evidence = {
        item["id"]: item
        for item in json.loads((result / "evidence.json").read_text())["findings"]
    }
    horizon = [
        row
        for row in csv.DictReader((result / "horizon_summary.csv").open())
        if row["status"] == "conditional_scenario"
    ]
    assert {row["assumption_profile"] for row in horizon} >= {
        "households_as_in_2021",
        "long_term_pace",
        "recent_pace",
    }
    for row in horizon:
        prefix = "HDB-SCENARIO-" + housing_demand._stable_slug(row["scenario_id"]) + "-HORIZON-"
        additional = evidence[prefix + "ADDITIONAL-OCCUPIED"]
        assert additional["value"] == pytest.approx(float(row["additional_occupied_requirement"]))
        assert additional["assumption_profile"] == row["assumption_profile"]
        assert additional["stock_scenario"] == row["stock_scenario"]
        assert additional["demographic_scenario"] == row["demographic_scenario"]
        assert additional["row_key"] == row["scenario_id"]
        households = evidence[prefix + "HOUSEHOLDS"]
        assert households["value"] == pytest.approx(float(row["horizon_households"]))
        assert households["unit"] == "households"
        size = evidence[prefix + "PERSONS-PER-HOUSEHOLD"]
        assert size["value"] == pytest.approx(
            float(row["horizon_population"]) / float(row["horizon_households"])
        )
        assert size["derived_from"] == [prefix + "POPULATION", prefix + "HOUSEHOLDS"]
        losses = evidence[prefix + "CUMULATIVE-LOSSES"]
        assert losses["value"] == pytest.approx(float(row["cumulative_losses"]))
    sensitivity = [
        row
        for row in csv.DictReader((result / "sensitivity.csv").open())
        if row["is_horizon"] in {"True", "true", "1"} and row["status"] == "conditional_scenario"
    ]
    assert sensitivity
    for row in sensitivity:
        stem = (
            "HDB-SENSITIVITY-"
            + housing_demand._stable_slug(row["sensitivity_dimension"])
            + "-"
            + housing_demand._stable_slug(row["sensitivity_label"])
        )
        occupied = evidence[stem + "-OCCUPIED-DELTA"]
        gross = evidence[stem + "-DELTA"]
        for finding in (occupied, gross):
            assert finding["sensitivity_dimension"] == row["sensitivity_dimension"]
            assert finding["parameter"] == row["parameter"]
            assert finding["demographic_scenario"] == row["demographic_scenario"]
        assert occupied["value"] == pytest.approx(float(row["occupied_dwellings_delta"]))
        if row["cumulative_gross_new_construction_delta"] == "":
            # Unavailable stays null, never zero.
            assert gross["value"] is None
