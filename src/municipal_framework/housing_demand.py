# ruff: noqa: E501
"""Conditional housing demand and residential development scenarios.

Reuses the validated autonomous demography and housing runs, the shared Litovel
household/dwelling accounting model, and the framework's dependency, evidence,
validation and analytical-identity contracts.
"""

import copy
import csv
import hashlib
import json
import logging
import math
import platform
import re
import unicodedata
from collections import defaultdict
from importlib.metadata import version
from math import fsum, isclose, isfinite
from pathlib import Path

from municipal_framework import fiscal_scenarios, housing_history, housing_model, housing_scenarios
from municipal_framework.profile import sha256

LOG = logging.getLogger(__name__)
EXECUTION_METADATA_FILE = "execution.json"
ANALYTICAL_OUTPUT_FILES = {
    "baseline_stock.csv",
    "baseline_assumptions.csv",
    "household_structure.csv",
    "building_age_structure.csv",
    "historical_construction_intensity.csv",
    "demand_scenarios_annual.csv",
    "constant_population_baseline.csv",
    "constant_occupancy_density_baseline.csv",
    "construction_requirements.csv",
    "housing_stock_development.csv",
    "replacement_activation_scenarios.csv",
    "construction_comparison.csv",
    "construction_supply_annual.csv",
    "migration_turnover.csv",
    "migration_scenario_comparison.csv",
    "population_target_scenarios.csv",
    "sensitivity.csv",
    "sensitivity_definitions.csv",
    "scenario_definitions.csv",
    "horizon_summary.csv",
    "historical_intensity_comparison.csv",
    "evidence.json",
    "validation.json",
    "parameters.json",
    "sources.json",
    "run_identity.json",
    "report.md",
}
ACCEPTED_DEMOGRAPHY_STATES = {
    "complete",
    "complete_with_limitations",
    "complete_with_projection_limitations",
}
ACCEPTED_HOUSING_STATES = {"complete", "complete_with_limitations"}
ACCEPTED_DEMOGRAPHY_VALIDATION = ACCEPTED_DEMOGRAPHY_STATES | {
    "complete_with_projection_limitations"
}
ACCEPTED_HOUSING_VALIDATION = ACCEPTED_HOUSING_STATES
FACTOR_KEYS = {
    "private_population_share_delta_2040",
    "singleton_factor_2040",
    "multi_person_size_factor_2040",
    "households_per_dwelling_factor_2040",
}
STOCK_OPTION_KEYS = {
    "opening_2021_completions_fraction",
    "opening_net_other_per_year",
    "census_vacancy_activation_share",
    "annual_stock_loss_rate",
    "annual_conversion_rate",
    "released_units_reusable_share",
    "market_reserve_per_occupied",
}
MODEL_OPTION_KEYS = FACTOR_KEYS | STOCK_OPTION_KEYS | {"flat_singleton_rate"}
FRACTION_OPTIONS = {
    "opening_2021_completions_fraction",
    "census_vacancy_activation_share",
    "annual_stock_loss_rate",
    "released_units_reusable_share",
}
NONNEGATIVE_OPTIONS = {
    "annual_conversion_rate",
    "market_reserve_per_occupied",
}
DEFAULT_LIMITATIONS = [
    "unverified_demolition_conversion_occupancy_change_flows",
    "unsupported_age_specific_household_formation_rates_not_applied",
    "unoccupied_dwellings_not_assumed_available",
    "building_age_not_technical_condition_or_replacement_forecast",
    "conditional_requirements_not_market_demand_or_financial_feasibility",
    "no_spatial_capacity_land_availability_affordability_prices_or_web_publication",
    "construction_scenarios_fixed_demography_no_induced_population",
]
DEFAULT_ASSUMPTIONS = {
    "opening_2021_completions_fraction": 0.75,
    "opening_net_other_per_year": 0.0,
    "census_vacancy_activation_share": 0.0,
    "annual_stock_loss_rate": 0.0,
    "annual_conversion_rate": 0.0,
    "released_units_reusable_share": 1.0,
    "market_reserve_per_occupied": 0.0,
    "private_population_share_delta_2040": 0.0,
    "singleton_factor_2040": 1.0,
    "multi_person_size_factor_2040": 1.0,
    "households_per_dwelling_factor_2040": 1.0,
    "flat_singleton_rate": True,
    "historical_window_years": 10,
    "baseline_profile": "reference",
    "baseline_demographic_scenario": "auto",
    "baseline_stock_scenario": "reference",
    "construction_stock_scenario": "reference",
    "profiles": {
        "reference": {},
        "constant_occupancy_density": {},
        "declining_household_size": {
            "multi_person_size_factor_2040": 0.90,
            "singleton_factor_2040": 1.15,
        },
        "higher_formation": {
            "private_population_share_delta_2040": 0.0,
            "singleton_factor_2040": 1.12,
            "multi_person_size_factor_2040": 0.92,
            "households_per_dwelling_factor_2040": 0.98,
        },
        "shared_occupancy": {
            "households_per_dwelling_factor_2040": 1.08,
            "multi_person_size_factor_2040": 1.03,
            "singleton_factor_2040": 0.97,
        },
    },
    "stock_scenarios": {
        "reference": {},
        "replacement_maintenance": {"annual_stock_loss_rate": 0.005},
        "partial_vacancy_activation": {"census_vacancy_activation_share": 0.25},
        "replacement_and_partial_activation": {
            "annual_stock_loss_rate": 0.005,
            "census_vacancy_activation_share": 0.25,
        },
        "conversion_additions_0_001": {"annual_conversion_rate": 0.001},
        "released_units_reuse_0_5": {"released_units_reusable_share": 0.5},
    },
    "sensitivities": {
        "household_size_and_occupancy_density": [
            {
                "label": "multi_person_size_0_95",
                "overrides": {"multi_person_size_factor_2040": 0.95},
            },
            {
                "label": "multi_person_size_1_05",
                "overrides": {"multi_person_size_factor_2040": 1.05},
            },
            {
                "label": "singleton_factor_1_05",
                "overrides": {"singleton_factor_2040": 1.05},
            },
            {
                "label": "households_per_dwelling_0_97",
                "overrides": {"households_per_dwelling_factor_2040": 0.97},
            },
            {
                "label": "households_per_dwelling_1_03",
                "overrides": {"households_per_dwelling_factor_2040": 1.03},
            },
        ],
        "dwelling_stock_replacement_rates": [
            {"label": "loss_rate_0_0025", "overrides": {"annual_stock_loss_rate": 0.0025}},
            {"label": "loss_rate_0_005", "overrides": {"annual_stock_loss_rate": 0.005}},
            {"label": "loss_rate_0_01", "overrides": {"annual_stock_loss_rate": 0.01}},
        ],
        "activation_of_unoccupied_dwellings": [
            {
                "label": "activation_share_0_0",
                "overrides": {"census_vacancy_activation_share": 0.0},
            },
            {
                "label": "activation_share_0_10",
                "overrides": {"census_vacancy_activation_share": 0.10},
            },
            {
                "label": "activation_share_0_25",
                "overrides": {"census_vacancy_activation_share": 0.25},
            },
            {
                "label": "activation_share_0_50",
                "overrides": {"census_vacancy_activation_share": 0.50},
            },
        ],
        "future_construction_intensity": [
            {"label": "historical_factor_0_5", "historical_factor": 0.5},
            {"label": "historical_factor_1_0", "historical_factor": 1.0},
            {"label": "historical_factor_1_5", "historical_factor": 1.5},
        ],
        "baseline_housing_stock_uncertainty": [
            {
                "label": "opening_2021_fraction_0_25",
                "overrides": {"opening_2021_completions_fraction": 0.25},
            },
            {
                "label": "opening_2021_fraction_1_0",
                "overrides": {"opening_2021_completions_fraction": 1.0},
            },
            {
                "label": "opening_other_net_minus_2",
                "overrides": {"opening_net_other_per_year": -2.0},
            },
            {
                "label": "opening_other_net_plus_2",
                "overrides": {"opening_net_other_per_year": 2.0},
            },
        ],
    },
    "turnover_assumptions": {
        "reference": {
            "persons_per_arrival_group": 1.5,
            "persons_per_departure_group": 1.5,
            "arrival_independent_share": 0.5,
            "departure_release_share": 0.5,
        }
    },
    "construction_scenarios": {
        "zero_new_construction": {"annual_units": 0.0},
        "historical_continuation": {"historical_factor": 1.0},
        "half_historical_intensity": {"historical_factor": 0.5},
        "one_and_half_historical_intensity": {"historical_factor": 1.5},
    },
    "population_targets": [],
}


def _normalized(text):
    return "".join(
        char
        for char in unicodedata.normalize("NFKD", str(text).casefold())
        if not unicodedata.combining(char)
    ).strip()


def _stable_slug(value):
    text = str(value).replace("+", "_plus_").replace("-", "_minus_")
    text = re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_")
    return text or "value"


def _numeric(value):
    if value is None or str(value).strip() == "":
        return None
    try:
        number = float(str(value).replace(" ", "").replace(",", "."))
    except (TypeError, ValueError) as error:
        raise ValueError(f"Invalid numeric value: {value!r}") from error
    if not isfinite(number):
        raise ValueError(f"Non-finite numeric value: {value!r}")
    return number


def _is_true(value):
    if isinstance(value, bool):
        return value
    return str(value).strip().casefold() in {"true", "1", "yes"}


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _read_csv(path):
    with Path(path).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def _json_ready(value):
    if isinstance(value, dict):
        return {str(key): _json_ready(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_ready(item) for item in value]
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Non-finite value cannot be serialized")
        return value
    if isinstance(value, Path):
        return value.as_posix()
    return value


def _write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(_json_ready(value), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _write_csv(path, rows, fields=None):
    ordered = list(fields or [])
    for row in rows:
        for key in row:
            if key not in ordered:
                ordered.append(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=ordered, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            output = {}
            for key in ordered:
                value = row.get(key)
                if isinstance(value, (dict, list, tuple, set)):
                    value = json.dumps(_json_ready(value), ensure_ascii=False, sort_keys=True)
                elif value is None:
                    value = ""
                output[key] = value
            writer.writerow(output)


def _parse_json_field(value):
    if value in (None, ""):
        return {}
    if isinstance(value, dict):
        return value
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _row_accepted(row):
    if not row:
        return False
    status = row.get("status")
    value = row.get("value")
    return status not in {"rejected", "unavailable"} and value not in (None, "")


def _row_status(row):
    if not row:
        return "unavailable"
    status = row.get("status")
    if status in {"rejected", "unavailable"}:
        return status
    if row.get("value") in (None, ""):
        return "unavailable"
    if status in {"limited", "calculated", "calculated_with_limitations"}:
        return "limited"
    return "observed"


def _clean_sources(manifest):
    clean = {}
    for name, entry in sorted((manifest or {}).items()):
        if not isinstance(entry, dict):
            continue
        clean[name] = {
            key: entry[key]
            for key in ("url", "reference_period", "revision_status", "limitations", "sha256")
            if key in entry and entry[key] is not None
        }
        if entry.get("status") == "unavailable":
            clean[name]["status"] = "unavailable"
    return clean


def _fingerprint(parameters, dependency_fingerprints, source_hashes):
    package = Path(__file__).parent
    code = {
        source.relative_to(package).as_posix(): sha256(source)
        for source in sorted(
            [
                *package.rglob("*.py"),
                *package.glob("schemas/*.json"),
            ]
        )
    }
    inputs = _json_ready(
        {
            "parameters": parameters,
            "dependencies": dependency_fingerprints,
            "source_hashes": source_hashes,
            "code": code,
            "runtime": {
                "python": platform.python_version(),
                **{
                    name: version(name)
                    for name in (
                        "duckdb",
                        "polars",
                        "PyYAML",
                        "jsonschema",
                        "xlrd",
                        "pypdf",
                    )
                },
            },
        }
    )
    digest = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()
    return digest, inputs


def _artifact_fingerprint(files):
    return hashlib.sha256(
        json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _identity_contract():
    return {
        "analytical_fingerprint": (
            "Stable identity of normalized municipality/horizon, dependency fingerprints "
            "and normalized dependency source hashes, model assumptions and effective "
            "scenario definitions, code and runtime."
        ),
        "artifact_fingerprint": ("Hash of every emitted result file including execution metadata."),
        "execution_metadata_file": EXECUTION_METADATA_FILE,
        "rule": (
            "Invocation paths, offline mode, explicit dependency paths and discovery "
            "records belong only to execution.json; analytical files are byte-identical "
            "across offline/online and workspace paths with the same validated inputs."
        ),
    }


def _run_label(run_dir, runs_root):
    run_path = Path(run_dir).resolve()
    try:
        return f"runs/{run_path.relative_to(Path(runs_root).resolve()).as_posix()}"
    except ValueError:
        return run_path.as_posix()


def _clean_reason(message, run_dir, label):
    text = str(message)
    for value in {str(run_dir), str(Path(run_dir).resolve())}:
        text = text.replace(value, label)
    return text


def _reject_record(run_dir, runs_root, reason, *, fingerprint=None, kind=None):
    record = {"path": _run_label(run_dir, runs_root), "reason": reason}
    if fingerprint is not None:
        record["fingerprint"] = fingerprint
    if kind is not None:
        record["kind"] = kind
    return record


def _municipality_matches(municipality, query, district):
    if re.fullmatch(r"[0-9]{6}", str(query).strip()):
        if municipality.get("code") != str(query).strip():
            return False
    elif _normalized(municipality.get("name")) != _normalized(query):
        return False
    if district and _normalized(municipality.get("district")) != _normalized(district):
        return False
    return True


def _municipality_from_identity(identity):
    if not isinstance(identity, dict):
        return None
    for container in (identity.get("parameters"), identity.get("request"), identity):
        if isinstance(container, dict):
            municipality = container.get("municipality")
            if isinstance(municipality, dict) and municipality.get("code"):
                return municipality
    return None


def _same_municipality(left, right):
    if not isinstance(left, dict) or not isinstance(right, dict):
        return False
    if str(left.get("code")) != str(right.get("code")):
        return False
    for field in ("name", "district"):
        if (
            left.get(field)
            and right.get(field)
            and _normalized(left[field]) != _normalized(right[field])
        ):
            return False
    return True


def _dependency_analytical_inventory(checkpoint, files, *, kind):
    execution_name = checkpoint.get("execution_metadata_file") or "execution.json"
    if kind == "housing" and checkpoint.get("analytical_files") is not None:
        analytical = checkpoint["analytical_files"]
        if not isinstance(analytical, dict) or not analytical:
            raise ValueError("Housing checkpoint analytical_files is invalid")
        expected = {name: digest for name, digest in files.items() if name != execution_name}
        if analytical != expected:
            raise ValueError(
                "Housing analytical_files inventory differs from checkpoint files "
                "excluding execution metadata"
            )
        contract = "checkpoint_analytical_files_excluding_execution_metadata"
    else:
        # Explicit legacy contract: every checkpoint artifact except execution metadata is
        # analytical; no dependency artifact is silently omitted from identity.
        analytical = {
            name: digest
            for name, digest in files.items()
            if name not in {"execution.json", execution_name}
        }
        contract = (
            "legacy_demography_checkpoint_files_excluding_execution_json"
            if kind == "demography"
            else "legacy_housing_checkpoint_files_excluding_execution_json"
        )
    if not analytical:
        raise ValueError(f"{kind} dependency has no analytical artifacts")
    return analytical, contract, execution_name


def _validate_housing_candidate(run_dir, runs_root=None):
    run_dir = Path(run_dir)
    checkpoint_path = run_dir / "checkpoint.json"
    if not checkpoint_path.is_file():
        raise ValueError(f"Run directory lacks checkpoint.json: {run_dir}")
    checkpoint = _read_json(checkpoint_path)
    result_dir = run_dir / str(checkpoint.get("result_directory", ""))
    if not checkpoint.get("result_directory") or not result_dir.is_dir():
        raise ValueError(f"Checkpoint result directory is missing: {run_dir}")
    files = checkpoint.get("files") or {}
    if not files:
        raise ValueError(f"Checkpoint has no verified output inventory: {run_dir}")
    for name, expected in files.items():
        path = result_dir / name
        if not path.is_file():
            raise ValueError(f"Checkpoint output is missing: {path}")
        if sha256(path) != expected:
            raise ValueError(f"Checkpoint output hash differs: {path}")
    actual_files = {path.name for path in result_dir.iterdir() if path.is_file()}
    if actual_files != set(files):
        raise ValueError(
            "Run checkpoint inventory differs from result directory "
            f"(unlisted={sorted(actual_files - set(files))}, missing={sorted(set(files) - actual_files)}): {run_dir}"
        )
    required = {
        "annual_construction.csv",
        "census_dwellings.csv",
        "census_households.csv",
        "census_housing_characteristics.csv",
        "census_building_age.csv",
        "historical_census.csv",
        "validation.json",
        "parameters.json",
        "sources.json",
        "run_identity.json",
        "evidence.json",
        "report.md",
    }
    missing = required - files.keys()
    if missing:
        raise ValueError(
            f"Housing run checkpoint lacks required outputs {sorted(missing)}: {run_dir}"
        )
    state = checkpoint.get("state")
    if state not in ACCEPTED_HOUSING_STATES:
        raise ValueError(f"Housing run state {state!r} is not reusable: {run_dir}")
    validation = _read_json(result_dir / "validation.json")
    if validation.get("status") not in ACCEPTED_HOUSING_VALIDATION:
        raise ValueError(
            f"Housing run validation status {validation.get('status')!r} is not accepted: {run_dir}"
        )
    if validation.get("status") != state:
        raise ValueError(
            f"Housing checkpoint state {state!r} conflicts with validation status: {run_dir}"
        )
    parameters = _read_json(result_dir / "parameters.json")
    municipality = parameters.get("municipality")
    if not isinstance(municipality, dict) or not municipality.get("code"):
        raise ValueError(f"Housing run parameters lack municipality: {run_dir}")
    validation_muni = validation.get("municipality")
    if not _same_municipality(validation_muni, municipality):
        raise ValueError(f"Housing validation municipality differs from parameters: {run_dir}")
    evidence = _read_json(result_dir / "evidence.json")
    evidence_muni = evidence.get("municipality") if isinstance(evidence, dict) else None
    if not _same_municipality(evidence_muni, municipality):
        raise ValueError(f"Housing evidence municipality differs from parameters: {run_dir}")
    try:
        first_year = int(parameters["first_year"])
        last_year = int(parameters["last_year"])
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(f"Housing run lacks supported year contract: {run_dir}") from error
    if first_year > last_year:
        raise ValueError(f"Housing run has invalid year window: {run_dir}")
    if first_year > 2021:
        raise ValueError(f"Housing run does not cover census reference year 2021: {run_dir}")
    identity = _read_json(result_dir / "run_identity.json")
    if not isinstance(identity, dict):
        raise ValueError(f"Housing run run_identity.json is invalid: {run_dir}")
    identity_muni = _municipality_from_identity(identity)
    if not _same_municipality(identity_muni, municipality):
        raise ValueError(f"Housing run_identity municipality differs from parameters: {run_dir}")
    sources = _read_json(result_dir / "sources.json")
    if not isinstance(sources.get("verified_objects"), dict):
        raise ValueError(f"Housing run sources.json lacks verified_objects: {run_dir}")
    analytical_files, analytical_contract, execution_name = _dependency_analytical_inventory(
        checkpoint, files, kind="housing"
    )
    return {
        "kind": "housing",
        "path": run_dir,
        "result_dir": result_dir,
        "checkpoint": checkpoint,
        "validation": validation,
        "identity": identity,
        "parameters": parameters,
        "municipality": municipality,
        "fingerprint": checkpoint.get("analytical_fingerprint") or checkpoint.get("fingerprint"),
        "state": state,
        "validation_status": validation.get("status"),
        "files": files,
        "artifact_files": files,
        "analytical_files": analytical_files,
        "analytical_files_contract": analytical_contract,
        "execution_metadata_file": execution_name,
        "first_year": first_year,
        "last_year": last_year,
        "sources": sources,
    }


def _validate_demography_candidate(run_dir, runs_root=None):
    candidate = fiscal_scenarios._validate_candidate(Path(run_dir), runs_root)
    if candidate["kind"] != "demography":
        raise ValueError(f"Run is not a demography run: {run_dir}")
    result_dir = candidate["result_dir"]
    # Validate opening stock identity and projection age-group contract before selection.
    opening_rows = _read_csv(result_dir / "opening_stock.csv")
    opening_total = 0.0
    seen = set()
    for row in opening_rows:
        sex = row.get("sex")
        if sex not in {"male", "female"}:
            continue
        age_raw = row.get("age")
        value = _numeric(row.get("population"))
        if age_raw is None or value is None or value < 0:
            raise ValueError(f"Invalid demography opening stock row: {row}")
        key = (sex, int(float(age_raw)))
        if key in seen:
            raise ValueError(f"Duplicate demography opening stock row: {key}")
        seen.add(key)
        opening_total += value
    if opening_total <= 0:
        raise ValueError("Demography opening_stock.csv has no usable population")
    annual = _read_csv(result_dir / "annual.csv")
    opening_year = candidate["opening_year"]
    observed = {
        int(row["year"]): _numeric(row.get("population"))
        for row in annual
        if str(row.get("year", "")).isdigit() and row.get("population") not in (None, "")
    }
    observed_territorial_break = {
        int(row["year"]): _is_true(row.get("territorial_break"))
        for row in annual
        if str(row.get("year", "")).isdigit()
    }
    observed_population = observed.get(opening_year)
    if observed_population is None:
        raise ValueError("Demography annual.csv lacks population at opening year")
    if not isclose(opening_total, observed_population, rel_tol=0, abs_tol=1e-4):
        raise ValueError("Demography opening stock total differs from annual opening population")
    group_header = (
        set(_read_csv(result_dir / "projection_groups.csv")[0])
        if _read_csv(result_dir / "projection_groups.csv")
        else set()
    )
    required_group_fields = {
        "municipality_code",
        "scenario_or_method",
        "reference_date",
        "resolution",
        "age_group",
        "sex",
        "population",
    }
    if group_header and not required_group_fields <= group_header:
        raise ValueError("Demography projection_groups.csv uses an unsupported contract")
    candidate["opening_total"] = opening_total
    candidate["observed_population_by_year"] = observed
    candidate["observed_population_territorial_break"] = observed_territorial_break
    analytical_files, analytical_contract, execution_name = _dependency_analytical_inventory(
        candidate["checkpoint"], candidate["files"], kind="demography"
    )
    candidate["artifact_files"] = candidate["files"]
    candidate["analytical_files"] = analytical_files
    candidate["analytical_files_contract"] = analytical_contract
    candidate["execution_metadata_file"] = execution_name
    return candidate


def _housing_demography_compatibility(candidate, demography, code, opening_year):
    annual = _read_csv(candidate["result_dir"] / "annual_construction.csv")
    by_year = {}
    for row in annual:
        if str(row.get("municipality_code")) == str(code) and str(row.get("year", "")).isdigit():
            by_year[int(row["year"])] = row
    bridge_years = list(range(2021, opening_year + 1))
    bridge_missing, territorial_breaks, method_breaks = [], [], []
    housing_population = {}
    housing_population_breaks = {}
    for year_value, row in sorted(by_year.items()):
        completed_status = row.get("completion_status") or row.get("status", "unavailable")
        completed = None
        try:
            completed = _numeric(row.get("completed_dwellings"))
        except ValueError:
            completed = None
        accepted_completion = (
            completed_status in {"verified", "limited"}
            and completed is not None
            and row.get("status") != "rejected"
        )
        if year_value in bridge_years and not accepted_completion:
            bridge_missing.append(year_value)
        if year_value in bridge_years:
            if _is_true(row.get("territorial_break")):
                territorial_breaks.append(year_value)
            if _is_true(row.get("housing_method_break")):
                method_breaks.append(year_value)
        raw = row.get("population")
        population_status = row.get("population_status") or row.get("status", "unavailable")
        if (
            raw not in (None, "")
            and population_status in {"verified", "limited"}
            and row.get("status") != "rejected"
        ):
            try:
                value = _numeric(raw)
            except ValueError:
                value = None
            if value is not None:
                housing_population[year_value] = value
                housing_population_breaks[year_value] = _is_true(row.get("territorial_break"))
    demography_population = demography.get("observed_population_by_year") or {}
    demography_breaks = demography.get("observed_population_territorial_break") or {}
    comparable, skipped, mismatches = [], [], []
    for year_value in sorted(set(housing_population) & set(demography_population)):
        if housing_population_breaks.get(year_value) or demography_breaks.get(year_value):
            skipped.append(
                {
                    "year": year_value,
                    "reason": "territorial_break_reference_not_comparable",
                }
            )
            continue
        left = housing_population[year_value]
        right = demography_population[year_value]
        if right is None:
            continue
        if isclose(left, right, rel_tol=1e-9, abs_tol=1e-6):
            comparable.append(year_value)
        else:
            mismatches.append(
                {
                    "year": year_value,
                    "housing_population": left,
                    "demography_population": right,
                    "difference": left - right,
                }
            )
    if mismatches:
        status = "mismatch"
    elif comparable:
        status = "consistent"
    else:
        status = "unavailable"
    return {
        "status": status,
        "comparable_years": comparable,
        "mismatches": mismatches,
        "skipped_years": skipped,
        "bridge_missing_years": sorted(bridge_missing),
        "bridge_territorial_break_years": sorted(set(territorial_breaks)),
        "bridge_method_break_years": sorted(set(method_breaks)),
        "comparison_definition": "same-date year-end annual population (December) accepted in both dependency outputs; March census is not compared to annual stock",
    }


def resolve_dependencies(
    query,
    *,
    district=None,
    runs_root,
    demography_run=None,
    housing_run=None,
    requested_to=None,
):
    runs_root = Path(runs_root)
    explicit = {"demography": demography_run, "housing": housing_run}
    scanned, _nested = fiscal_scenarios.dependencies.discover_run_directories(
        runs_root, [path for path in explicit.values() if path is not None]
    )
    candidates, rejected = [], []
    relevant_kinds = {"demography", "housing", None}
    for run_dir in sorted(scanned, key=lambda item: item.as_posix()):
        label = _run_label(run_dir, runs_root)
        try:
            preview_kind = fiscal_scenarios.dependencies.preview_kind(run_dir)
        except (ValueError, KeyError, OSError, json.JSONDecodeError):
            preview_kind = None
        if preview_kind not in relevant_kinds:
            continue
        try:
            files_preview = _read_json(run_dir / "checkpoint.json").get("files") or {}
            preview_checkpoint = _read_json(run_dir / "checkpoint.json")
            preview_result = run_dir / str(preview_checkpoint.get("result_directory") or "")
            if (
                preview_kind == "demography"
                and preview_result.is_dir()
                and fiscal_scenarios.dependencies.demography_contract_mode(preview_result)
                == "history_only"
            ):
                rejected.append(
                    _reject_record(
                        run_dir,
                        runs_root,
                        "history-only demography run lacks cohort projection required by housing-demand scenarios",
                        fingerprint=preview_checkpoint.get("fingerprint"),
                        kind="demography",
                    )
                )
                continue
        except (ValueError, KeyError, OSError, json.JSONDecodeError):
            files_preview = {}
        candidate = None
        kind = None
        try:
            if present_kind := preview_kind:
                kind = present_kind
            elif "annual_construction.csv" in files_preview:
                kind = "housing"
            else:
                kind = "demography"
            if kind == "housing":
                candidate = _validate_housing_candidate(run_dir, runs_root)
            elif kind == "demography":
                candidate = _validate_demography_candidate(run_dir, runs_root)
            else:
                candidate = fiscal_scenarios.dependencies.validate_candidate(run_dir, runs_root)
        except (ValueError, KeyError, json.JSONDecodeError, OSError) as error:
            rejected.append(
                _reject_record(
                    run_dir,
                    runs_root,
                    _clean_reason(error, run_dir, label),
                    kind=kind,
                )
            )
            continue
        if not _municipality_matches(candidate["municipality"], query, district):
            continue
        candidates.append(candidate)
    if candidates:
        codes = {candidate["municipality"]["code"] for candidate in candidates}
        if len(codes) > 1 and not district and not re.fullmatch(r"[0-9]{6}", str(query)):
            details = ", ".join(
                f"{item['municipality']['name']} ({item['municipality'].get('district')}, {item['municipality']['code']})"
                for item in candidates[:10]
            )
            raise ValueError(
                f"Municipality {query!r} matches multiple places: {details}; specify district or code"
            )
    selected = {}
    decisions = {}

    def explicit_candidate(kind):
        path = Path(explicit[kind]).resolve()
        matches = [
            item for item in candidates if item["kind"] == kind and item["path"].resolve() == path
        ]
        if matches:
            if not _municipality_matches(matches[0]["municipality"], query, district):
                raise ValueError(
                    f"Explicit {kind} run belongs to another municipality: {matches[0]['municipality']}"
                )
            return matches[0]
        errors = [
            item for item in rejected if item["path"] == _run_label(explicit[kind], runs_root)
        ]
        if errors:
            raise ValueError(
                f"Explicit {kind} run is not a valid reusable dependency: {errors[0]['reason']}"
            )
        raise ValueError(
            f"Explicit {kind} run does not match municipality/dependency kind: {explicit[kind]}"
        )

    demography_candidates = [item for item in candidates if item["kind"] == "demography"]
    if explicit["demography"] is not None:
        selected_demography = explicit_candidate("demography")
        if requested_to is not None and selected_demography["end_year"] < requested_to:
            raise ValueError(
                f"Explicit demography run ends in {selected_demography['end_year']}, "
                f"before requested horizon {requested_to}"
            )
    else:
        if not demography_candidates:
            detail = f"; rejected: {rejected[:3]}" if rejected else ""
            raise ValueError(
                f"No validated reusable demography projection run found for {query!r} under "
                f"{runs_root}{detail}. Create one with municipal-framework demography "
                f"<municipality> --to YEAR --out runs/demography."
            )
        eligible = []
        for candidate in demography_candidates:
            if requested_to is not None and candidate["end_year"] < requested_to:
                rejected.append(
                    _reject_record(
                        candidate["path"],
                        runs_root,
                        f"demography projection ends in {candidate['end_year']}, before requested horizon {requested_to}",
                        fingerprint=candidate["fingerprint"],
                        kind="demography",
                    )
                )
                continue
            eligible.append(candidate)
        if not eligible:
            raise ValueError(
                f"No validated demography run extends to requested horizon {requested_to} for {query!r} under {runs_root}"
            )
        selected_demography = max(
            eligible, key=lambda item: fiscal_scenarios._demography_rank(item, requested_to)
        )
    first_projected_year = selected_demography["opening_year"] + 1
    if requested_to is not None and requested_to < first_projected_year:
        raise ValueError(
            f"Requested horizon {requested_to} precedes first projected year {first_projected_year}"
        )
    latest_opening_year = max(
        (item["opening_year"] for item in demography_candidates),
        default=selected_demography["opening_year"],
    )
    stale_opening = selected_demography["opening_year"] < latest_opening_year
    if stale_opening:
        rejected.append(
            _reject_record(
                selected_demography["path"],
                runs_root,
                f"selected demography opening year {selected_demography['opening_year']} is older than latest available opening year {latest_opening_year}; retained with explicit limitation",
                fingerprint=selected_demography["fingerprint"],
                kind="demography",
            )
        )
    selected["demography"] = selected_demography
    decisions["demography"] = {
        "selection_rule": (
            "validated projection compatible with requested horizon; latest opening year, "
            "then smallest horizon covering requested --to (or largest horizon when --to is "
            "absent), closing year, validation completeness and deterministic identity"
        ),
        "requested_to": requested_to,
        "selected_opening_year": selected_demography["opening_year"],
        "selected_end_year": selected_demography["end_year"],
        "latest_available_opening_year": latest_opening_year,
        "stale_opening_year": stale_opening,
        "alternatives_considered": [
            {
                "fingerprint": item["fingerprint"],
                "opening_year": item["opening_year"],
                "end_year": item["end_year"],
                "state": item["state"],
                "selected": item is selected_demography,
            }
            for item in sorted(demography_candidates, key=lambda item: str(item["fingerprint"]))
        ],
    }
    # Housing dependency must cover census 2021 through the selected opening year,
    # have accepted required opening-bridge years and reconcile same-date annual
    # population observations with the selected demography run.
    opening_year = selected_demography["opening_year"]
    housing_candidates = [item for item in candidates if item["kind"] == "housing"]
    compatible_housing = []
    incompatible_housing = {}
    for candidate in housing_candidates:
        reasons = []
        if candidate["first_year"] > 2021:
            reasons.append(
                f"requested window starts in {candidate['first_year']} after census 2021"
            )
        if candidate["last_year"] < opening_year:
            reasons.append(
                f"available years end in {candidate['last_year']} before opening year {opening_year}"
            )
        compatibility = _housing_demography_compatibility(
            candidate,
            selected_demography,
            selected_demography["municipality"]["code"],
            opening_year,
        )
        candidate["coverage_compatibility"] = compatibility
        if compatibility["bridge_missing_years"]:
            reasons.append(
                "missing or rejected required opening-bridge completion years: "
                + ",".join(map(str, compatibility["bridge_missing_years"]))
            )
        if compatibility["status"] == "mismatch":
            reasons.append(
                "same-date annual population differs from selected demography run: "
                + "; ".join(
                    f"{item['year']}:{item['housing_population']}!={item['demography_population']}"
                    for item in compatibility["mismatches"][:5]
                )
            )
        if reasons:
            message = "; ".join(reasons)
            incompatible_housing[str(candidate["path"].resolve())] = message
            if not (
                explicit["housing"] is not None
                and candidate["path"].resolve() == Path(explicit["housing"]).resolve()
            ):
                rejected.append(
                    _reject_record(
                        candidate["path"],
                        runs_root,
                        "housing run incompatible with census/opening bridge or demography population: "
                        + message,
                        fingerprint=candidate["fingerprint"],
                        kind="housing",
                    )
                )
            continue
        compatible_housing.append(candidate)
    if explicit["housing"] is not None:
        selected_housing = explicit_candidate("housing")
        if selected_housing not in compatible_housing:
            reason = incompatible_housing.get(
                str(Path(explicit["housing"]).resolve()), "unknown compatibility reason"
            )
            raise ValueError(
                f"Explicit housing run is incompatible with opening year {opening_year}, census 2021 and demography population: {reason}: {explicit['housing']}"
            )
    else:
        if not compatible_housing:
            detail = "; ".join(
                f"{_run_label(Path(path), runs_root)}: {reason}"
                for path, reason in sorted(incompatible_housing.items())
            )
            raise ValueError(
                f"No validated compatible housing run covers census 2021 through opening year {opening_year} "
                f"for {query!r} under {runs_root}"
                + (f" (incompatible: {detail})" if detail else "")
                + f". Create one with municipal-framework housing <municipality> --from 2011 --through {opening_year} --out runs/housing."
            )

        def housing_rank(item):
            compatibility = item["coverage_compatibility"]
            breaks = len(compatibility["bridge_territorial_break_years"]) + len(
                compatibility["bridge_method_break_years"]
            )
            return (
                1 if compatibility["status"] == "consistent" else 0,
                1 if item["state"] == "complete" else 0,
                -breaks,
                item["last_year"],
                str(item["fingerprint"]),
                item["path"].as_posix(),
            )

        selected_housing = max(compatible_housing, key=housing_rank)
    selected["housing"] = selected_housing
    decisions["housing"] = {
        "selection_rule": (
            "validated housing run matching municipality, covering census 2021 through "
            "demography opening year with accepted required bridge completion years and "
            "reconciled same-date annual population; then consistent population overlap, "
            "validation completeness, fewer bridge breaks, latest available year and "
            "deterministic identity"
        ),
        "selected_population_overlap": selected_housing.get("coverage_compatibility"),
        "selected_bridge_break_years": selected_housing.get("coverage_compatibility", {}).get(
            "bridge_territorial_break_years", []
        ),
        "required_first_year_max": 2021,
        "required_last_year_min": opening_year,
        "selected_first_year": selected_housing["first_year"],
        "selected_last_year": selected_housing["last_year"],
        "alternatives_considered": [
            {
                "fingerprint": item["fingerprint"],
                "first_year": item["first_year"],
                "last_year": item["last_year"],
                "state": item["state"],
                "population_overlap_status": item.get("coverage_compatibility", {}).get("status"),
                "bridge_missing_years": item.get("coverage_compatibility", {}).get(
                    "bridge_missing_years"
                ),
                "selected": item is selected_housing,
            }
            for item in sorted(housing_candidates, key=lambda item: str(item["fingerprint"]))
        ],
    }
    resolution = {
        "demography": {
            "selected": _candidate_summary(selected["demography"]),
            "candidate_count": len(demography_candidates),
        },
        "housing": {
            "selected": _candidate_summary(selected["housing"]),
            "candidate_count": len(housing_candidates),
        },
        "decisions": decisions,
        "rejected_candidates": sorted(
            rejected,
            key=lambda item: (
                item.get("path", ""),
                item.get("reason", ""),
                str(item.get("fingerprint", "")),
            ),
        ),
    }
    return selected, resolution


def _candidate_summary(candidate):
    summary = {
        "kind": candidate["kind"],
        "result_directory": candidate["checkpoint"].get("result_directory"),
        "fingerprint": candidate["fingerprint"],
        "state": candidate["state"],
        "validation_status": candidate["validation_status"],
        "municipality": candidate["municipality"],
    }
    if candidate["kind"] == "demography":
        summary.update(
            opening_year=candidate["opening_year"],
            closing_year=candidate["closing_year"],
            end_year=candidate["end_year"],
        )
    else:
        summary.update(
            first_year=candidate["first_year"],
            last_year=candidate["last_year"],
        )
    return summary


def _deep_merge(base, override):
    result = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _validate_model_options(options, *, anchor=None, label="options"):
    if not isinstance(options, dict):
        raise ValueError(f"{label} must be an object")
    flat = options.get("flat_singleton_rate", True)
    if not isinstance(flat, bool) or flat is not True:
        raise ValueError(
            f"{label}: age-specific household formation rates are unsupported; "
            "flat_singleton_rate must be true"
        )
    for key in (
        "opening_2021_completions_fraction",
        "census_vacancy_activation_share",
        "annual_stock_loss_rate",
        "released_units_reusable_share",
    ):
        value = options.get(key)
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not isfinite(value):
            raise ValueError(f"{label}: {key} must be a finite fraction")
        if not 0 <= value <= 1:
            raise ValueError(f"{label}: {key} must be between 0 and 1")
    for key in ("annual_conversion_rate", "market_reserve_per_occupied"):
        value = options.get(key)
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not isfinite(value):
            raise ValueError(f"{label}: {key} must be finite")
        if value < 0:
            raise ValueError(f"{label}: {key} must be nonnegative")
    value = options.get("opening_net_other_per_year")
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not isfinite(value):
        raise ValueError(f"{label}: opening_net_other_per_year must be finite")
    for key in (
        "singleton_factor_2040",
        "multi_person_size_factor_2040",
        "households_per_dwelling_factor_2040",
    ):
        value = options.get(key)
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not isfinite(value):
            raise ValueError(f"{label}: {key} must be finite")
        if value <= 0:
            raise ValueError(f"{label}: {key} must be positive")
    delta = options.get("private_population_share_delta_2040")
    if not isinstance(delta, (int, float)) or isinstance(delta, bool) or not isfinite(delta):
        raise ValueError(f"{label}: private_population_share_delta_2040 must be finite")
    if anchor is not None:
        if not 0 <= anchor.private_share + delta <= 1:
            raise ValueError(f"{label}: final private population share is outside 0..1")
        if anchor.multi_person_size * options["multi_person_size_factor_2040"] < 2:
            raise ValueError(f"{label}: multi-person household size would fall below two")
        if anchor.households_per_occupied * options["households_per_dwelling_factor_2040"] <= 0:
            raise ValueError(
                f"{label}: effective households per occupied dwelling must be positive"
            )


def _normalize_assumptions(user_assumptions, *, anchor=None):
    merged = _deep_merge(DEFAULT_ASSUMPTIONS, user_assumptions or {})
    base_options = {key: merged.get(key) for key in MODEL_OPTION_KEYS}
    _validate_model_options(base_options, anchor=anchor, label="base assumptions")
    profiles = merged.get("profiles")
    if not isinstance(profiles, dict) or not profiles:
        raise ValueError("profiles must be a non-empty object")
    normalized_profiles = {}
    for name, overrides in sorted(profiles.items()):
        if not isinstance(overrides, dict):
            raise ValueError(f"Profile {name!r} must be an object")
        unknown = set(overrides) - MODEL_OPTION_KEYS
        if unknown:
            raise ValueError(f"Profile {name!r} has unknown options: {sorted(unknown)}")
        options = {**base_options, **overrides}
        _validate_model_options(options, anchor=anchor, label=f"profile {name}")
        normalized_profiles[name] = {"overrides": dict(overrides), "options": options}
    stock_scenarios = merged.get("stock_scenarios")
    if not isinstance(stock_scenarios, dict) or not stock_scenarios:
        raise ValueError("stock_scenarios must be a non-empty object")
    normalized_stock = {}
    for name, overrides in sorted(stock_scenarios.items()):
        if not isinstance(overrides, dict):
            raise ValueError(f"Stock scenario {name!r} must be an object")
        unknown = set(overrides) - STOCK_OPTION_KEYS
        if unknown:
            raise ValueError(f"Stock scenario {name!r} has unknown options: {sorted(unknown)}")
        options = {**base_options, **overrides}
        _validate_model_options(options, anchor=anchor, label=f"stock scenario {name}")
        normalized_stock[name] = {"overrides": dict(overrides), "options": options}
    baseline_profile = merged.get("baseline_profile", "reference")
    if baseline_profile not in normalized_profiles:
        raise ValueError(f"baseline_profile {baseline_profile!r} is not defined")
    baseline_stock_scenario = merged.get("baseline_stock_scenario", "reference")
    if baseline_stock_scenario not in normalized_stock:
        raise ValueError(f"baseline_stock_scenario {baseline_stock_scenario!r} is not defined")
    construction_stock_scenario = merged.get("construction_stock_scenario", "reference")
    if construction_stock_scenario not in normalized_stock:
        raise ValueError(
            f"construction_stock_scenario {construction_stock_scenario!r} is not defined"
        )
    historical_window = merged.get("historical_window_years")
    if (
        not isinstance(historical_window, int)
        or isinstance(historical_window, bool)
        or historical_window < 1
    ):
        raise ValueError("historical_window_years must be a positive integer")
    sensitivities = merged.get("sensitivities")
    if not isinstance(sensitivities, dict):
        raise ValueError("sensitivities must be an object")
    normalized_sensitivities = {}
    for dimension, variants in sorted(sensitivities.items()):
        if not isinstance(variants, list) or not variants:
            raise ValueError(f"Sensitivity dimension {dimension!r} must be a non-empty list")
        normalized = []
        for entry in variants:
            if not isinstance(entry, dict) or not entry.get("label"):
                raise ValueError(f"Sensitivity {dimension!r} variant lacks label")
            label = str(entry["label"])
            if "overrides" in entry:
                overrides = entry.get("overrides")
                if not isinstance(overrides, dict):
                    raise ValueError(f"Sensitivity {dimension}/{label} overrides must be an object")
                unknown = set(overrides) - MODEL_OPTION_KEYS
                if unknown:
                    raise ValueError(
                        f"Sensitivity {dimension}/{label} has unknown options: {sorted(unknown)}"
                    )
                options = {**base_options, **overrides}
                _validate_model_options(
                    options, anchor=anchor, label=f"sensitivity {dimension}/{label}"
                )
                normalized.append(
                    {
                        "label": label,
                        "kind": "model_options",
                        "overrides": dict(overrides),
                        "options": options,
                    }
                )
            elif "historical_factor" in entry:
                factor = entry.get("historical_factor")
                if (
                    not isinstance(factor, (int, float))
                    or isinstance(factor, bool)
                    or not isfinite(factor)
                    or factor < 0
                ):
                    raise ValueError(
                        f"Sensitivity {dimension}/{label} historical_factor must be nonnegative"
                    )
                normalized.append(
                    {
                        "label": label,
                        "kind": "construction_historical_factor",
                        "historical_factor": float(factor),
                    }
                )
            elif "annual_units" in entry:
                units = entry.get("annual_units")
                if (
                    not isinstance(units, (int, float))
                    or isinstance(units, bool)
                    or not isfinite(units)
                    or units < 0
                ):
                    raise ValueError(
                        f"Sensitivity {dimension}/{label} annual_units must be nonnegative"
                    )
                normalized.append(
                    {
                        "label": label,
                        "kind": "construction_annual_units",
                        "annual_units": float(units),
                    }
                )
            else:
                raise ValueError(
                    f"Sensitivity {dimension}/{label} requires overrides, historical_factor or annual_units"
                )
        normalized_sensitivities[dimension] = normalized
    turnover = merged.get("turnover_assumptions")
    if not isinstance(turnover, dict) or not turnover:
        raise ValueError("turnover_assumptions must be a non-empty object")
    normalized_turnover = {}
    for label, options in sorted(turnover.items()):
        if not isinstance(options, dict):
            raise ValueError(f"Turnover assumption {label!r} must be an object")
        for key in (
            "persons_per_arrival_group",
            "persons_per_departure_group",
            "arrival_independent_share",
            "departure_release_share",
        ):
            value = options.get(key)
            if (
                not isinstance(value, (int, float))
                or isinstance(value, bool)
                or not isfinite(value)
            ):
                raise ValueError(f"Turnover assumption {label!r} has invalid {key}")
            if key in {"persons_per_arrival_group", "persons_per_departure_group"}:
                if value < 1:
                    raise ValueError(f"Turnover assumption {label!r} {key} must be at least 1")
            elif not 0 <= value <= 1:
                raise ValueError(f"Turnover assumption {label!r} {key} must be a fraction")
        normalized_turnover[label] = dict(options)
    construction = merged.get("construction_scenarios")
    if not isinstance(construction, dict) or not construction:
        raise ValueError("construction_scenarios must be a non-empty object")
    normalized_construction = {}
    for label, spec in sorted(construction.items()):
        if not isinstance(spec, dict):
            raise ValueError(f"Construction scenario {label!r} must be an object")
        allowed = {"annual_units", "historical_factor", "total_units"}
        unknown = set(spec) - allowed
        if unknown:
            raise ValueError(f"Construction scenario {label!r} has unknown keys {sorted(unknown)}")
        active = [key for key in allowed if key in spec]
        if len(active) != 1:
            raise ValueError(
                f"Construction scenario {label!r} requires exactly one of annual_units, historical_factor or total_units"
            )
        key = active[0]
        value = spec[key]
        if (
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not isfinite(value)
            or value < 0
        ):
            raise ValueError(f"Construction scenario {label!r} {key} must be nonnegative")
        normalized_construction[label] = {key: float(value)}
    targets_raw = merged.get("population_targets") or []
    if not isinstance(targets_raw, list):
        raise ValueError("population_targets must be a list")
    normalized_targets = []
    for index, entry in enumerate(targets_raw):
        if isinstance(entry, dict):
            target = entry.get("population", entry.get("target"))
            label = entry.get("label", f"target_{index + 1}")
        else:
            target = entry
            label = f"target_{index + 1}"
        if (
            not isinstance(target, (int, float))
            or isinstance(target, bool)
            or not isfinite(target)
            or target <= 0
        ):
            raise ValueError(f"Population target {label!r} must be positive")
        normalized_targets.append({"label": str(label), "population": float(target)})
    scenario = merged.get("baseline_demographic_scenario", "auto")
    return {
        "raw": merged,
        "base_options": base_options,
        "profiles": normalized_profiles,
        "stock_scenarios": normalized_stock,
        "baseline_profile": baseline_profile,
        "baseline_demographic_scenario": scenario,
        "baseline_stock_scenario": baseline_stock_scenario,
        "construction_stock_scenario": construction_stock_scenario,
        "historical_window_years": historical_window,
        "sensitivities": normalized_sensitivities,
        "turnover_assumptions": normalized_turnover,
        "construction_scenarios": normalized_construction,
        "population_targets": normalized_targets,
    }


def _find_housing_row(rows, code, *, source_id=None, indicator_code=None, metric=None, dims=None):
    for row in rows:
        if str(row.get("municipality_code")) != str(code):
            continue
        if source_id is not None and row.get("source_id") != source_id:
            continue
        if indicator_code is not None and str(row.get("indicator_code")) != str(indicator_code):
            continue
        if metric is not None and row.get("metric") != metric:
            continue
        if dims is not None:
            codes = _parse_json_field(row.get("dimension_codes"))
            if any(codes.get(key) != value for key, value in dims.items()):
                continue
        return row
    return None


def _baseline_number(row):
    if not _row_accepted(row):
        return None
    try:
        return _numeric(row.get("value"))
    except ValueError:
        return None


def _extract_baseline(
    housing_candidate, code, opening_year, assumptions, demography_reference=None
):
    result_dir = housing_candidate["result_dir"]
    issues = []
    census_dwellings = _read_csv(result_dir / "census_dwellings.csv")
    census_households = _read_csv(result_dir / "census_households.csv")
    census_characteristics = _read_csv(result_dir / "census_housing_characteristics.csv")
    census_age = _read_csv(result_dir / "census_building_age.csv")
    historical = _read_csv(result_dir / "historical_census.csv")
    annual = _read_csv(result_dir / "annual_construction.csv")
    baseline_rows = []

    def add_baseline(
        section,
        field,
        value,
        unit,
        kind,
        status,
        source_ids,
        definition,
        reference_date=None,
    ):
        baseline_rows.append(
            {
                "section": section,
                "field": field,
                "value": value,
                "unit": unit,
                "kind": kind,
                "status": status,
                "reference_date": reference_date or "2021-03-26",
                "source_ids": sorted(set(filter(None, source_ids))),
                "definition": definition,
            }
        )

    def lookup(rows, field, *, source_id, indicator_code=None, metric=None, dims=None, year=None):
        row = _find_housing_row(
            rows,
            code,
            source_id=source_id,
            indicator_code=indicator_code,
            metric=metric,
            dims=dims,
        )
        value = _baseline_number(row)
        status = _row_status(row)
        if row is None:
            status = "unavailable"
            issues.append(
                {
                    "check": "baseline_missing_observation",
                    "field": field,
                    "source_id": source_id,
                    "status": "rejected",
                    "reason": "required baseline observation absent",
                }
            )
        elif status == "rejected":
            issues.append(
                {
                    "check": "baseline_rejected_observation",
                    "field": field,
                    "source_id": source_id,
                    "status": "rejected",
                    "reason": row.get("rejection_reason") or "baseline observation rejected",
                }
            )
        elif value is None:
            status = "unavailable"
            issues.append(
                {
                    "check": "baseline_missing_observation",
                    "field": field,
                    "source_id": source_id,
                    "status": "rejected",
                    "reason": "required baseline observation unavailable",
                }
            )
        if row is not None:
            reference = row.get("reference_date")
            census_year = row.get("census_year")
            if (reference not in (None, "", "2021-03-26")) or (
                census_year not in (None, "", "2021", 2021)
            ):
                issues.append(
                    {
                        "check": "baseline_reference_date_mismatch",
                        "field": field,
                        "source_id": source_id,
                        "reference_date": reference,
                        "census_year": census_year,
                        "status": "rejected",
                        "reason": "not a 2021-03-26 Census 2021 reference observation",
                    }
                )
                return None, "rejected", row
        return value, status, row

    dwellings_total, s_total, r_total = lookup(
        census_dwellings,
        "census_dwellings_total",
        source_id="sldb21_byty_obydlenost",
        indicator_code="2607",
        dims={"category": ""},
    )
    dwellings_occupied, s_occ, r_occ = lookup(
        census_dwellings,
        "census_dwellings_occupied",
        source_id="sldb21_byty_obydlenost",
        indicator_code="2607",
        dims={"category": "1"},
    )
    dwellings_unoccupied, s_unocc, r_unocc = lookup(
        census_dwellings,
        "census_dwellings_unoccupied",
        source_id="sldb21_byty_obydlenost",
        indicator_code="2607",
        dims={"category": "52"},
    )
    households, s_hh, r_hh = lookup(
        census_households,
        "census_households_total",
        source_id="sldb21_domacnosti_clenu_typ",
        indicator_code="2423",
        dims={"household_type": "", "household_size": ""},
    )
    singles, s_single, r_single = lookup(
        census_households,
        "census_households_single_person",
        source_id="sldb21_domacnosti_clenu_typ",
        indicator_code="2423",
        dims={"household_type": "1100", "household_size": ""},
    )
    members, s_members, r_members = lookup(
        census_households,
        "census_household_members",
        source_id="sldb21_pocty_clenu_typ",
        indicator_code="3337",
        dims={"household_type": "", "household_size": ""},
    )
    mean_hh_size, s_mean_hh, r_mean_hh = lookup(
        census_households,
        "census_mean_household_size",
        source_id="sldb21_pocty_clenu_typ",
        indicator_code="2426",
        dims={"household_type": "", "household_size": ""},
    )
    mean_residents, s_mean_res, r_mean_res = lookup(
        census_characteristics,
        "census_mean_residents_per_occupied_dwelling",
        source_id="sldb21_byty_osoby",
        indicator_code="2419",
    )
    residents_in_dwellings, s_res_dwell, r_res_dwell = lookup(
        census_characteristics,
        "census_residents_in_dwellings",
        source_id="sldb21_byty_osoby",
        indicator_code="4152",
    )
    r_pop = next(
        (
            row
            for row in historical
            if str(row.get("municipality_code")) == str(code)
            and row.get("source_id") == "csu_census_history_rso06"
            and row.get("indicator") == "population"
            and str(row.get("census_year")) == "2021"
        ),
        None,
    )
    if r_pop is not None and (
        str(r_pop.get("census_year")) != "2021"
        or r_pop.get("reference_date") not in (None, "", "C20210326", "2021-03-26")
    ):
        issues.append(
            {
                "check": "baseline_reference_date_mismatch",
                "field": "census_population_2021",
                "source_id": "csu_census_history_rso06",
                "reference_date": r_pop.get("reference_date"),
                "census_year": r_pop.get("census_year"),
                "status": "rejected",
                "reason": "not a Census 2021 population reference observation",
            }
        )
        r_pop = None
    census_population = _baseline_number(r_pop)
    s_pop = _row_status(r_pop)
    if r_pop is None:
        issues.append(
            {
                "check": "baseline_missing_observation",
                "field": "census_population_2021",
                "source_id": "csu_census_history_rso06",
                "status": "rejected",
                "reason": "required census population observation unavailable",
            }
        )
        s_pop = "unavailable"
    elif s_pop == "rejected":
        issues.append(
            {
                "check": "baseline_rejected_observation",
                "field": "census_population_2021",
                "source_id": "csu_census_history_rso06",
                "status": "rejected",
                "reason": r_pop.get("rejection_reason") or "baseline observation rejected",
            }
        )
    elif census_population is None:
        s_pop = "unavailable"
        issues.append(
            {
                "check": "baseline_missing_observation",
                "field": "census_population_2021",
                "source_id": "csu_census_history_rso06",
                "status": "rejected",
                "reason": "required census population observation unavailable",
            }
        )

    baseline_statuses = {
        "dwellings_total": s_total,
        "dwellings_occupied": s_occ,
        "dwellings_unoccupied": s_unocc,
        "households_total": s_hh,
        "households_single_person": s_single,
        "household_members": s_members,
        "mean_household_size": s_mean_hh,
        "mean_residents_per_occupied_dwelling": s_mean_res,
        "residents_in_dwellings": s_res_dwell,
        "population_2021": s_pop,
    }
    # Consistent census baseline checks.
    baseline_problems = []
    if None in (
        dwellings_total,
        dwellings_occupied,
        dwellings_unoccupied,
        households,
        singles,
        members,
        census_population,
    ):
        baseline_problems.append("required_census_baseline_value_missing")
    else:
        if not isclose(
            dwellings_total, dwellings_occupied + dwellings_unoccupied, rel_tol=0, abs_tol=1e-6
        ):
            baseline_problems.append("census_dwelling_occupancy_total_mismatch")
        if not (0 < dwellings_occupied <= households):
            baseline_problems.append("households_less_than_occupied_dwellings")
        if not (0 < singles <= households < members <= census_population):
            baseline_problems.append("household_count_order_invalid")
        if (
            None not in (residents_in_dwellings, census_population)
            and residents_in_dwellings > census_population
        ):
            baseline_problems.append("residents_in_dwellings_exceed_population")
    if mean_hh_size is not None and members is not None and households:
        if not isclose(mean_hh_size, members / households, rel_tol=0, abs_tol=0.11):
            baseline_problems.append("mean_household_size_inconsistent_with_counts")
    if baseline_problems:
        issues.append(
            {
                "check": "baseline_reconciliation_failed",
                "status": "rejected",
                "problems": baseline_problems,
            }
        )

    # Baseline stock rows (observed census values).
    for field, value, unit, status, source_ids, definition in [
        (
            "census_dwellings_total",
            dwellings_total,
            "dwellings",
            s_total,
            ["sldb21_byty_obydlenost"],
            "Census 2021 total dwelling stock (not current-year stock)",
        ),
        (
            "census_dwellings_occupied",
            dwellings_occupied,
            "dwellings",
            s_occ,
            ["sldb21_byty_obydlenost"],
            "Census 2021 usually occupied dwellings",
        ),
        (
            "census_dwellings_unoccupied",
            dwellings_unoccupied,
            "dwellings",
            s_unocc,
            ["sldb21_byty_obydlenost"],
            "Census 2021 usually unoccupied dwellings; not immediately available housing",
        ),
        (
            "census_households_total",
            households,
            "households",
            s_hh,
            ["sldb21_domacnosti_clenu_typ"],
            "Census 2021 housekeeping households; distinct from occupied dwellings",
        ),
        (
            "census_households_single_person",
            singles,
            "households",
            s_single,
            ["sldb21_domacnosti_clenu_typ"],
            "Census 2021 single-person households",
        ),
        (
            "census_household_members",
            members,
            "persons",
            s_members,
            ["sldb21_pocty_clenu_typ"],
            "Persons in housekeeping households",
        ),
        (
            "census_population_2021",
            census_population,
            "persons",
            s_pop,
            ["csu_census_history_rso06"],
            "Census 2021 usual-residence population",
        ),
        (
            "census_residents_in_dwellings",
            residents_in_dwellings,
            "persons",
            s_res_dwell,
            ["sldb21_byty_osoby"],
            "Census 2021 residents living in dwellings (distinct from total census population)",
        ),
        (
            "census_mean_residents_per_occupied_dwelling",
            mean_residents,
            "persons per occupied dwelling",
            s_mean_res,
            ["sldb21_byty_osoby"],
            "Census 2021 mean residents per occupied dwelling",
        ),
        (
            "census_mean_household_size",
            mean_hh_size,
            "members per household",
            s_mean_hh,
            ["sldb21_pocty_clenu_typ"],
            "Census 2021 mean members per housekeeping household",
        ),
    ]:
        add_baseline(
            "census_2021",
            field,
            value,
            unit,
            "observed_census",
            status if value is not None else "unavailable",
            source_ids,
            definition,
        )
    if households is not None and dwellings_occupied:
        add_baseline(
            "census_2021",
            "census_households_per_occupied_dwelling",
            households / dwellings_occupied,
            "households per occupied dwelling",
            "derived_from_observed_census",
            "observed" if None not in (households, dwellings_occupied) else "unavailable",
            ["sldb21_domacnosti_clenu_typ", "sldb21_byty_obydlenost"],
            "Households divided by usually occupied dwellings; households are not equated with dwellings",
        )
    if members is not None and households:
        add_baseline(
            "census_2021",
            "census_household_members_per_household",
            members / households,
            "members per household",
            "derived_from_observed_census",
            "observed",
            ["sldb21_pocty_clenu_typ", "sldb21_domacnosti_clenu_typ"],
            "Census household members divided by households",
        )
    if None not in (census_population, members, households):
        add_baseline(
            "census_2021",
            "census_population_outside_households",
            census_population - members,
            "persons",
            "derived_from_observed_census",
            "observed",
            ["csu_census_history_rso06", "sldb21_pocty_clenu_typ"],
            "Census usual-residence population minus household members",
        )
        add_baseline(
            "census_2021",
            "census_household_population_share",
            members / census_population,
            "fraction",
            "derived_from_observed_census",
            "observed",
            ["sldb21_pocty_clenu_typ", "csu_census_history_rso06"],
            "Household members divided by census population",
        )
    if None not in (mean_residents, dwellings_occupied, residents_in_dwellings):
        add_baseline(
            "census_2021",
            "census_residents_in_dwellings_per_occupied_dwelling",
            residents_in_dwellings / dwellings_occupied,
            "persons per occupied dwelling",
            "derived_from_observed_census",
            "observed",
            ["sldb21_byty_osoby", "sldb21_byty_obydlenost"],
            "Residents living in dwellings divided by occupied dwellings",
        )

    # Household structure.
    household_structure = []
    household_type_labels = {
        "12": "Rodinné domácnosti",
        "13": "Domácnost - 1 rodina",
        "14": "Domácnost - 1 úplná rodina",
        "15": "Domácnost - 1 neúplná rodina",
        "10": "Domácnost - 2 a více rodin",
        "11": "Nerodinné domácnosti",
        "1100": "Domácnost jednotlivce",
        "20": "Vícečlenná nerodinná domácnost",
    }
    for row in census_households:
        if (
            str(row.get("municipality_code")) != str(code)
            or row.get("source_id") != "sldb21_domacnosti_clenu_typ"
            or str(row.get("indicator_code")) != "2423"
        ):
            continue
        codes = _parse_json_field(row.get("dimension_codes"))
        if codes.get("household_size", "") != "":
            continue
        type_code = codes.get("household_type", "")
        if type_code == "":
            continue
        value = _baseline_number(row)
        if value is None:
            continue
        household_structure.append(
            {
                "municipality_code": code,
                "census_year": 2021,
                "reference_date": row.get("reference_date"),
                "household_type_code": type_code,
                "household_type": household_type_labels.get(
                    type_code,
                    _parse_json_field(row.get("dimensions")).get("household_type", type_code),
                ),
                "households": value,
                "denominator_households": households,
                "share_pct": value * 100 / households if households else None,
                "status": _row_status(row),
                "source_id": row.get("source_id"),
                "source_record": row.get("source_record"),
                "definition": "Housekeeping households by household type from Census 2021",
            }
        )

    # Building age structure (contextual only; never a deterministic replacement forecast).
    building_age_structure = []
    age_rows = []
    for row in census_age:
        if (
            str(row.get("municipality_code")) != str(code)
            or row.get("source_id") != "sldb21_obydomy_druh_obdobi"
        ):
            continue
        codes = _parse_json_field(row.get("dimension_codes"))
        if codes.get("building_type", "") != "":
            continue
        value = _baseline_number(row)
        denominator = (
            _numeric(row.get("denominator")) if row.get("denominator") not in (None, "") else None
        )
        if value is None:
            continue
        age_rows.append((row, value, denominator))
        building_age_structure.append(
            {
                "municipality_code": code,
                "census_year": 2021,
                "reference_date": row.get("reference_date"),
                "period_code": codes.get("period", ""),
                "period_label": row.get("category"),
                "occupied_houses": value,
                "denominator_occupied_houses": denominator,
                "share_pct": value * 100 / denominator if denominator else None,
                "status": _row_status(row),
                "contextual_use": "contextual_building_age_structure_not_replacement_forecast",
                "source_id": row.get("source_id"),
                "source_record": row.get("source_record"),
            }
        )
    mean_age_row = _find_housing_row(
        census_age,
        code,
        source_id="sldb21_obydomy_stari",
        metric="mean_house_age",
    )
    mean_age = _baseline_number(mean_age_row)
    if mean_age is not None:
        add_baseline(
            "building_age_context",
            "mean_house_age_years",
            mean_age,
            "years",
            "observed_census_context",
            _row_status(mean_age_row),
            ["sldb21_obydomy_stari"],
            "Mean age of houses at Census 2021; contextual only, not technical condition or replacement forecast",
        )
        building_age_structure.append(
            {
                "municipality_code": code,
                "census_year": 2021,
                "reference_date": mean_age_row.get("reference_date"),
                "period_code": "mean",
                "period_label": "mean_house_age",
                "occupied_houses": None,
                "denominator_occupied_houses": None,
                "share_pct": None,
                "mean_house_age_years": mean_age,
                "status": _row_status(mean_age_row),
                "contextual_use": "contextual_building_age_structure_not_replacement_forecast",
                "source_id": mean_age_row.get("source_id"),
                "source_record": mean_age_row.get("source_record"),
            }
        )
    else:
        issues.append(
            {
                "check": "contextual_building_age_unavailable",
                "status": "limited",
                "reason": "mean house age or age distribution unavailable; not used for replacement forecasting",
            }
        )
    if not age_rows:
        issues.append(
            {
                "check": "contextual_building_age_structure_unavailable",
                "status": "limited",
                "reason": "building age structure unavailable; retained only as contextual evidence",
            }
        )

    # Historical annual construction and exposure coverage.
    annual_focus = []
    for row in annual:
        if str(row.get("municipality_code")) != str(code):
            continue
        if not str(row.get("year", "")).isdigit():
            continue
        try:
            year_value = int(row["year"])
            completed = _numeric(row.get("completed_dwellings"))
            exposure = _numeric(row.get("population_exposure"))
            family = _numeric(row.get("completed_dwellings_family"))
            apartment = _numeric(row.get("completed_dwellings_apartment"))
        except ValueError:
            completed = exposure = family = apartment = None
        completion_status = row.get("completion_status", row.get("status", "unavailable"))
        exposure_status = row.get("population_exposure_status", "unavailable") or "unavailable"
        method_break = _is_true(row.get("housing_method_break"))
        territorial_break = _is_true(row.get("territorial_break"))
        accepted_completion = (
            completion_status in {"verified", "limited"}
            and completed is not None
            and row.get("status") != "rejected"
            and completed >= 0
        )
        accepted_exposure = (
            exposure is not None
            and exposure > 0
            and exposure_status in {"verified", "limited"}
            and row.get("status") != "rejected"
        )
        if completion_status == "rejected":
            status = "rejected"
            completion_exclusion = "rejected_observation"
        elif not accepted_completion:
            status = "unavailable"
            completion_exclusion = (
                "invalid_negative_completion"
                if completed is not None and completed < 0
                else "unavailable_or_missing"
            )
        elif method_break:
            status = "limited"
            completion_exclusion = "housing_method_break_ruian"
        elif territorial_break:
            status = "limited"
            completion_exclusion = ""
        elif completion_status == "limited":
            status = "limited"
            completion_exclusion = ""
        else:
            status = "observed"
            completion_exclusion = ""
        if exposure_status == "rejected":
            exposure_exclusion = "exposure_status_rejected"
        elif exposure_status not in {"verified", "limited"}:
            exposure_exclusion = f"exposure_status_{exposure_status}"
        elif exposure is None or exposure <= 0:
            exposure_exclusion = "exposure_missing_or_nonpositive"
        else:
            exposure_exclusion = ""
        annual_focus.append(
            {
                "municipality_code": code,
                "year": year_value,
                "reference_date": f"{year_value}-12-31",
                "completed_dwellings": completed,
                "completed_dwellings_family": family,
                "completed_dwellings_apartment": apartment,
                "population_exposure": exposure,
                "population_exposure_status": exposure_status,
                "exposure_accepted": accepted_exposure,
                "exposure_exclusion_reason": exposure_exclusion,
                "dwellings_per_1000": _numeric(row.get("dwellings_per_1000"))
                if row.get("dwellings_per_1000") not in (None, "")
                else None,
                "completion_status": completion_status,
                "status": status,
                "accepted_completion": accepted_completion,
                "completion_exclusion_reason": completion_exclusion,
                "housing_method_break": method_break,
                "territorial_break": territorial_break,
                "source_id": row.get("source_id"),
                "source_record": row.get("source_record"),
                "excluded_reason": (
                    completion_exclusion if completion_exclusion else exposure_exclusion
                ),
            }
        )
    annual_focus.sort(key=lambda item: item["year"])
    window_years = assumptions["historical_window_years"]
    pre_opening_rows = [
        item for item in annual_focus if item["year"] < opening_year and item["accepted_completion"]
    ]
    # Select one contiguous calendar window ending at the latest accepted completion year
    # before opening. Missing/rejected/method-break years stop the window rather than being
    # skipped.
    completion_window = []
    window_end_year = None
    if pre_opening_rows:
        by_year_focus = {item["year"]: item for item in annual_focus}
        latest = max(item["year"] for item in pre_opening_rows)
        year_cursor = latest
        collected = []
        while len(collected) < window_years:
            item = by_year_focus.get(year_cursor)
            if item is None or not item["accepted_completion"] or item["housing_method_break"]:
                break
            collected.append(item)
            year_cursor -= 1
        completion_window = sorted(collected, key=lambda item: item["year"])
        window_end_year = latest
    completion_window_years = {item["year"] for item in completion_window}
    exposure_coverage = {
        item["year"]: {
            "status": item["population_exposure_status"],
            "accepted": item["exposure_accepted"],
            "value": item["population_exposure"],
            "reason": item["exposure_exclusion_reason"] or None,
        }
        for item in annual_focus
        if item["year"] < opening_year
    }
    exposure_gap_years = [
        item["year"] for item in completion_window if not item["exposure_accepted"]
    ]
    territorial_break_years = [
        item["year"] for item in completion_window if item["territorial_break"]
    ]
    method_break_years = [item["year"] for item in annual_focus if item["housing_method_break"]]
    rejected_or_missing_years = [
        item["year"] for item in annual_focus if not item["accepted_completion"]
    ]
    intensity_computed = bool(completion_window) and not exposure_gap_years
    historical_construction_rows = []
    for item in annual_focus:
        if item["year"] >= opening_year:
            historical_exclusion = "not_before_opening_year"
        elif not item["accepted_completion"]:
            historical_exclusion = item["completion_exclusion_reason"]
        elif item["housing_method_break"]:
            historical_exclusion = "housing_method_break_ruian"
        elif item["year"] not in completion_window_years:
            historical_exclusion = "outside_selected_historical_window"
        else:
            historical_exclusion = ""
        row = dict(item)
        row["included_in_historical_completion_window"] = item["year"] in completion_window_years
        row["included_in_historical_intensity"] = (
            item["year"] in completion_window_years and intensity_computed
        )
        row["historical_exclusion_reason"] = historical_exclusion
        if item["year"] in completion_window_years and exposure_gap_years:
            row["historical_intensity_exclusion_reason"] = (
                "historical_intensity_unavailable_exposure_gap"
            )
        elif item["year"] in completion_window_years and item["exposure_exclusion_reason"]:
            row["historical_intensity_exclusion_reason"] = item["exposure_exclusion_reason"]
        else:
            row["historical_intensity_exclusion_reason"] = ""
        historical_construction_rows.append(row)
    excluded_years = [
        item["year"]
        for item in historical_construction_rows
        if not item["included_in_historical_completion_window"]
    ]
    historical_source_ids = sorted(
        {item["source_id"] for item in completion_window if item.get("source_id")}
        | ({demography_reference} if demography_reference and completion_window else set())
    )
    historical_stats = {
        "status": "unavailable",
        "years_used": [item["year"] for item in completion_window],
        "window_start": completion_window[0]["year"] if completion_window else None,
        "window_end": window_end_year,
        "window_contiguous": True,
        "excluded_years": excluded_years,
        "years": len(completion_window),
        "total_completed": None,
        "mean_annual_completions": None,
        "mean_intensity_per_1000": None,
        "total_population_exposure": None,
        "exposure_status_by_year": {
            str(year): value for year, value in sorted(exposure_coverage.items())
        },
        "exposure_unavailable_years": exposure_gap_years,
        "territorial_break_years": territorial_break_years,
        "method_break_years": sorted(set(method_break_years)),
        "rejected_or_missing_years": rejected_or_missing_years,
        "intensity_denominator_basis": "sum_published_population_exposure",
        "completion_denominator_basis": "mean_annual_completed_dwellings_over_contiguous_window",
        "source_ids": historical_source_ids,
        "limitations": [],
    }
    if completion_window:
        total_completed = fsum(item["completed_dwellings"] for item in completion_window)
        any_limited = any(item["status"] == "limited" for item in completion_window)
        any_territorial = bool(territorial_break_years)
        completion_status_value = "limited" if any_limited or any_territorial else "observed"
        if any_territorial:
            historical_stats["limitations"].append("territorial_break_in_historical_window")
        if any_limited:
            historical_stats["limitations"].append("limited_completion_status_in_historical_window")
        total_exposure = None
        intensity = None
        intensity_status = "unavailable"
        if not exposure_gap_years:
            exposures = [item["population_exposure"] for item in completion_window]
            total_exposure = (
                fsum(exposures)
                if all(value is not None and value > 0 for value in exposures)
                else None
            )
            intensity = total_completed * 1000 / total_exposure if total_exposure else None
            if intensity is not None:
                exposure_limited = any(
                    item["population_exposure_status"] == "limited" for item in completion_window
                )
                intensity_status = (
                    "limited" if any_limited or any_territorial or exposure_limited else "observed"
                )
        else:
            historical_stats["limitations"].append("population_exposure_unavailable_for_intensity")
            issues.append(
                {
                    "check": "historical_construction_exposure_unavailable",
                    "status": "limited",
                    "years": exposure_gap_years,
                    "reason": "population exposure status/value unavailable in selected contiguous historical window; absolute completion counts retained and combined intensity withheld",
                }
            )
        historical_stats.update(
            {
                "status": (
                    "limited"
                    if historical_stats["limitations"]
                    or completion_status_value == "limited"
                    or intensity_status == "limited"
                    else "observed"
                ),
                "completion_status": completion_status_value,
                "total_completed": total_completed,
                "mean_annual_completions": total_completed / len(completion_window),
                "total_population_exposure": total_exposure,
                "mean_intensity_per_1000": intensity,
                "intensity_status": intensity_status,
            }
        )
    else:
        issues.append(
            {
                "check": "historical_construction_intensity_unavailable",
                "status": "limited",
                "reason": "no contiguous accepted historical completion year before opening year after exclusions",
            }
        )
        historical_stats["limitations"].append("no_accepted_complete_year")
    if historical_stats["mean_annual_completions"] is not None:
        add_baseline(
            "historical_construction",
            "historical_mean_annual_completions",
            historical_stats["mean_annual_completions"],
            "dwellings per year",
            "observed_history",
            historical_stats["completion_status"],
            historical_stats["source_ids"],
            f"Mean annual completed dwellings over contiguous window {historical_stats['window_start']}–{historical_stats['window_end']}; missing/method-break years stop the window; independent of exposure availability",
        )
        add_baseline(
            "historical_construction",
            "historical_total_completed_in_window",
            historical_stats["total_completed"],
            "dwellings",
            "observed_history",
            historical_stats["completion_status"],
            historical_stats["source_ids"],
            "Total accepted completed dwellings in the selected contiguous historical window",
        )
    add_baseline(
        "historical_construction",
        "historical_mean_intensity_per_1000",
        historical_stats["mean_intensity_per_1000"],
        "dwellings per 1,000 inhabitants per year",
        "observed_history"
        if historical_stats["mean_intensity_per_1000"] is not None
        else "unavailable_input",
        historical_stats.get("intensity_status", "unavailable"),
        historical_stats["source_ids"],
        "Total completed dwellings times 1,000 divided by summed published population exposure over the contiguous window where all exposure statuses are accepted",
    )
    for item in historical_construction_rows:
        if item["included_in_historical_completion_window"]:
            add_baseline(
                "historical_construction",
                f"completed_dwellings_{item['year']}",
                item["completed_dwellings"],
                "dwellings",
                "observed_history",
                item["status"],
                [item.get("source_id")],
                "Annual completed dwellings from MOS/BVZ with method-break/missing-year window exclusions",
            )

    # Opening stock bridge from census 2021 and accepted completions through opening year.
    annual_by_year = {item["year"]: item for item in annual_focus}
    census_adapter = {
        (code, 2021, "dwellings_total"): {"value": dwellings_total},
        (code, 2021, "dwellings_unoccupied"): {"value": dwellings_unoccupied},
    }
    panel_adapter = {}
    bridge_source_ids = ["sldb21_byty_obydlenost"]
    for year_value in range(2021, opening_year + 1):
        item = annual_by_year.get(year_value)
        if item is not None:
            accepted = (
                item["completion_status"] in {"verified", "limited"}
                and item["completed_dwellings"] is not None
                and item["status"] != "rejected"
            )
            completed_value = item["completed_dwellings"] if accepted else None
            if item.get("source_id") and completed_value is not None:
                bridge_source_ids.append(item["source_id"])
            panel_adapter[(code, year_value)] = {
                "completed_dwellings": completed_value,
                "housing_method_break": bool(item["housing_method_break"]),
                "status": item["status"],
            }
        else:
            panel_adapter[(code, year_value)] = {
                "completed_dwellings": None,
                "housing_method_break": False,
                "status": "unavailable",
            }
    bridge_years = list(range(2021, opening_year + 1))
    bridge_rows = {item["year"]: item for item in annual_focus if item["year"] in bridge_years}
    bridge_territorial_breaks = sorted(
        year for year, item in bridge_rows.items() if item["territorial_break"]
    )
    bridge_method_breaks = sorted(
        year for year, item in bridge_rows.items() if item["housing_method_break"]
    )
    bridge_limited_completions = sorted(
        year for year, item in bridge_rows.items() if item["completion_status"] == "limited"
    )
    opening_bridge_info = {
        "bridge_years": bridge_years,
        "territorial_break_years": bridge_territorial_breaks,
        "method_break_years": bridge_method_breaks,
        "limited_completion_years": bridge_limited_completions,
        "complete_additions_by_year": {
            year: item["completed_dwellings"]
            for year, item in sorted(bridge_rows.items())
            if year >= 2022 and item["accepted_completion"]
        },
        "boundary_year": 2021,
        "boundary_territorial_break": bool(bridge_rows.get(2021, {}).get("territorial_break")),
        "boundary_method_break": bool(bridge_rows.get(2021, {}).get("housing_method_break")),
        "territorial_break_policy": "conditional_bounds_not_harmonized",
    }
    opening = None
    try:
        if 2021 > opening_year:
            raise ValueError("opening year precedes census 2021")
        opening = housing_scenarios.opening_stock_parameters(
            code, census_adapter, panel_adapter, opening_year
        )
    except ValueError as error:
        issues.append(
            {
                "check": "opening_stock_bridge_unavailable",
                "status": "rejected",
                "reason": str(error),
            }
        )
    if opening is not None:
        for key, unit, definition in [
            ("census_stock", "dwellings", "Census 2021 total dwelling stock"),
            ("census_vacancies", "dwellings", "Census 2021 usually unoccupied dwellings"),
            (
                "entire_calendar_additions",
                "dwellings",
                "Accepted completions in complete calendar years 2022 through opening year",
            ),
            (
                "boundary_year_completions",
                "dwellings",
                "Accepted 2021 completions used only through the documented post-census fraction assumption",
            ),
        ]:
            add_baseline(
                "opening_stock_bridge",
                key,
                opening[key],
                unit,
                "reconstructed_model_input",
                "modelled",
                bridge_source_ids,
                definition,
            )
        add_baseline(
            "opening_stock_bridge",
            "includes_2025_method_change",
            bool(opening["includes_2025_method_change"]),
            "boolean",
            "reconstructed_model_input",
            "modelled",
            bridge_source_ids,
            "True when the accepted opening-year bridge includes the 2025 BVZ/RÚIAN method break",
        )
        add_baseline(
            "opening_stock_bridge",
            "territorial_break_years",
            ";".join(map(str, bridge_territorial_breaks)),
            "years",
            "reconstructed_model_input",
            "modelled_conditional" if bridge_territorial_breaks else "modelled",
            bridge_source_ids,
            "Years inside Census 2021-to-opening bridge affected by territorial/reporting break; bridge is conditional bounded, not harmonized",
        )
        add_baseline(
            "opening_stock_bridge",
            "method_break_years",
            ";".join(map(str, bridge_method_breaks)),
            "years",
            "reconstructed_model_input",
            "modelled_conditional" if bridge_method_breaks else "modelled",
            bridge_source_ids,
            "Years inside opening bridge with explicit housing method break (for example 2025 BVZ/RÚIAN)",
        )
        add_baseline(
            "opening_stock_bridge",
            "limited_completion_years",
            ";".join(map(str, bridge_limited_completions)),
            "years",
            "reconstructed_model_input",
            "modelled_conditional" if bridge_limited_completions else "modelled",
            bridge_source_ids,
            "Years inside opening bridge accepted only with limited completion status",
        )
        if bridge_territorial_breaks:
            issues.append(
                {
                    "check": "opening_stock_bridge_crosses_territorial_break",
                    "status": "limited",
                    "years": bridge_territorial_breaks,
                    "reason": "opening stock bridge crosses a territorial/reporting break; reference sum retained with explicit conditional lower/upper bounds rather than harmonized territory",
                }
            )
            add_baseline(
                "opening_stock_bridge",
                "opening_bridge_conditionality",
                "conditional_bounds_not_harmonized",
                "text",
                "reconstructed_model_input",
                "modelled_conditional",
                bridge_source_ids,
                "Bridge crosses territorial/reporting break; reference includes accepted additions and lower bound excludes break-year complete additions",
            )

    # Store values in a stable dictionary for model construction.
    baseline = {
        "rows": baseline_rows,
        "issues": issues,
        "dwellings_total": dwellings_total,
        "dwellings_occupied": dwellings_occupied,
        "dwellings_unoccupied": dwellings_unoccupied,
        "households_total": households,
        "households_single_person": singles,
        "household_members": members,
        "mean_household_size": mean_hh_size,
        "mean_residents_per_occupied_dwelling": mean_residents,
        "residents_in_dwellings": residents_in_dwellings,
        "population_2021": census_population,
        "household_structure": household_structure,
        "building_age_structure": building_age_structure,
        "mean_house_age": mean_age,
        "historical_construction_rows": historical_construction_rows,
        "historical_stats": historical_stats,
        "opening": opening,
        "opening_bridge": opening_bridge_info,
        "bridge_source_ids": sorted(set(bridge_source_ids)),
        "statuses": baseline_statuses,
        "reconciliation_problems": baseline_problems,
        "core_usable": opening is not None
        and not baseline_problems
        and None
        not in (
            dwellings_total,
            dwellings_occupied,
            dwellings_unoccupied,
            households,
            singles,
            members,
            census_population,
        ),
    }
    return baseline


def _load_demography_data(candidate, code, requested_to=None):
    result_dir = candidate["result_dir"]
    params = _read_json(result_dir / "scenario_parameters.json")
    opening_year = int(params["opening_year"])
    original_end = int(params["end_year"])
    end_year = int(requested_to) if requested_to is not None else original_end
    if end_year > original_end:
        raise ValueError(f"Requested horizon {end_year} exceeds demography end year {original_end}")
    if end_year <= opening_year:
        raise ValueError(
            f"Requested horizon {end_year} precedes first projected year {opening_year + 1}"
        )
    opening_rows = _read_csv(result_dir / "opening_stock.csv")
    base_age = defaultdict(float)
    seen_opening = set()
    for row in opening_rows:
        sex = row.get("sex")
        if sex not in {"male", "female"}:
            continue
        age = int(float(row["age"]))
        value = _numeric(row.get("population"))
        if value is None or value < 0:
            raise ValueError("Invalid demographic opening stock value")
        key = (sex, _band(age))
        if (sex, age) in seen_opening:
            raise ValueError("Duplicate demographic opening stock cell")
        seen_opening.add((sex, age))
        base_age[sex, key[1]] += value
    base_age = dict(base_age)
    opening_total = fsum(base_age.values())
    if opening_total <= 0:
        raise ValueError("Demographic opening age structure is empty")
    if not isclose(opening_total, candidate["opening_total"], rel_tol=0, abs_tol=1e-3):
        raise ValueError("Demographic opening age structure does not reconcile to opening stock")

    projection_rows = _read_csv(result_dir / "projection.csv")
    scenarios_from_params = set(params.get("scenarios") or {})
    scenario_names = set(scenarios_from_params)
    projection = defaultdict(dict)
    projection_errors = {}
    for row in projection_rows:
        name = row.get("scenario")
        ref = str(row.get("reference_date") or "")
        if not name or not ref[:4].isdigit():
            continue
        scenario_names.add(name)
        year_value = int(ref[:4])
        if year_value < opening_year + 1 or year_value > end_year:
            continue
        if year_value in projection[name]:
            projection_errors.setdefault(name, []).append("duplicate_projection_year")
            continue
        try:
            values = {
                "opening_population": _numeric(row.get("opening_population")),
                "closing_population": _numeric(row.get("closing_population")),
                "births": _numeric(row.get("births")),
                "deaths": _numeric(row.get("deaths")),
                "net_migration": _numeric(row.get("net_migration")),
                "arrivals": _numeric(row.get("arrivals")),
                "departures": _numeric(row.get("departures")),
            }
            if (
                values["opening_population"] is None
                or values["closing_population"] is None
                or values["opening_population"] < 0
                or values["closing_population"] < 0
            ):
                raise ValueError("missing or negative population")
            if values["births"] is not None and values["deaths"] is not None:
                values["natural_change"] = values["births"] - values["deaths"]
            else:
                values["natural_change"] = _numeric(row.get("natural_change"))
            if (
                values["net_migration"] is None
                and values["arrivals"] is not None
                and values["departures"] is not None
            ):
                values["net_migration"] = values["arrivals"] - values["departures"]
            if (
                values["natural_change"] is not None
                and values["net_migration"] is not None
                and not isclose(
                    values["opening_population"]
                    + values["natural_change"]
                    + values["net_migration"],
                    values["closing_population"],
                    rel_tol=0,
                    abs_tol=1e-3,
                )
            ):
                raise ValueError("projection population accounting does not reconcile")
            projection[name][year_value] = values
        except (ValueError, TypeError) as error:
            projection_errors.setdefault(name, []).append(
                f"invalid_projection_row:{year_value}:{error}"
            )

    group_values = defaultdict(dict)
    group_errors = {}
    seen_groups = set()
    for row in _read_csv(result_dir / "projection_groups.csv"):
        name = row.get("scenario_or_method")
        if (
            row.get("resolution") != "five_year"
            or row.get("sex") not in {"male", "female"}
            or name not in scenario_names
        ):
            continue
        ref = str(row.get("reference_date") or "")
        if not ref[:4].isdigit():
            continue
        year_value = int(ref[:4])
        if year_value < opening_year + 1 or year_value > end_year:
            continue
        raw_band = str(row.get("age_group") or "")
        if raw_band in {"80_plus", "100_plus"}:
            age_start = 100 if raw_band == "100_plus" else 80
        elif re.fullmatch(r"\d+_\d+", raw_band):
            age_start = int(raw_band.split("_")[0])
        else:
            group_errors.setdefault(name, []).append(f"invalid_age_group:{raw_band}")
            continue
        band = _band(age_start)
        key = (year_value, row.get("sex"), raw_band)
        if (name, *key) in seen_groups:
            group_errors.setdefault(name, []).append(f"duplicate_group_row:{key}")
            continue
        seen_groups.add((name, *key))
        try:
            value = _numeric(row.get("population"))
            if value is None or value < 0:
                raise ValueError("invalid population")
        except ValueError as error:
            group_errors.setdefault(name, []).append(f"invalid_group_value:{key}:{error}")
            continue
        group_values[name].setdefault(year_value, {}).setdefault((row.get("sex"), band), 0.0)
        group_values[name][year_value][row.get("sex"), band] += value

    scenarios = {}
    unavailable = {}
    years = list(range(opening_year + 1, end_year + 1))
    for name in sorted(scenario_names):
        if name in projection_errors or name in group_errors:
            errors = (projection_errors.get(name) or []) + (group_errors.get(name) or [])
            unavailable[name] = {
                "status": "rejected",
                "reason": ";".join(sorted(set(errors))[:5]),
            }
            continue
        rows_for = projection.get(name, {})
        missing_years = [year_value for year_value in years if year_value not in rows_for]
        if missing_years:
            unavailable[name] = {
                "status": "unavailable",
                "reason": f"missing_projection_years:{','.join(map(str, missing_years[:8]))}",
            }
            continue
        if not isclose(
            rows_for[years[0]]["opening_population"],
            candidate["opening_total"],
            rel_tol=0,
            abs_tol=1e-3,
        ):
            unavailable[name] = {
                "status": "rejected",
                "reason": "first_projection_opening_population_differs_from_opening_stock",
            }
            continue
        age_by_year = {}
        event_by_year = {}
        scenario_reason = None
        previous_closing = candidate["opening_total"]
        for year_value in years:
            row = rows_for[year_value]
            if not isclose(row["opening_population"], previous_closing, rel_tol=0, abs_tol=1e-3):
                scenario_reason = f"projection_population_discontinuity:{year_value}"
                break
            ages = group_values.get(name, {}).get(year_value)
            if not ages:
                scenario_reason = f"missing_projection_age_groups:{year_value}"
                break
            sexes = {sex for sex, _ in ages}
            if sexes != {"male", "female"}:
                scenario_reason = f"incomplete_projection_age_group_sexes:{year_value}"
                break
            age_total = fsum(ages.values())
            if not isclose(age_total, row["closing_population"], rel_tol=0, abs_tol=1e-3):
                scenario_reason = f"projection_age_groups_do_not_reconcile:{year_value}"
                break
            age_by_year[year_value] = dict(ages)
            event_by_year[year_value] = {
                "opening_population": row["opening_population"],
                "closing_population": row["closing_population"],
                "births": row["births"],
                "deaths": row["deaths"],
                "natural_change": row["natural_change"],
                "net_migration": row["net_migration"],
                "arrivals": row["arrivals"],
                "departures": row["departures"],
            }
            previous_closing = row["closing_population"]
        if scenario_reason is not None:
            unavailable[name] = {"status": "rejected", "reason": scenario_reason}
            continue
        scenarios[name] = {
            "ages": age_by_year,
            "events": event_by_year,
            "projection": rows_for,
            "status": "available",
        }
    # Constant-population baseline is a transparent synthetic counterfactual.
    constant_events = {}
    constant_ages = {}
    for year_value in years:
        constant_ages[year_value] = dict(base_age)
        constant_events[year_value] = {
            "opening_population": opening_total,
            "closing_population": opening_total,
            "births": 0.0,
            "deaths": 0.0,
            "natural_change": 0.0,
            "net_migration": 0.0,
            "arrivals": 0.0,
            "departures": 0.0,
            "synthetic_constant_population_baseline": True,
        }
    scenarios["constant_population"] = {
        "ages": constant_ages,
        "events": constant_events,
        "projection": {},
        "status": "available_constant_population_baseline",
    }
    return {
        "opening_year": opening_year,
        "end_year": end_year,
        "original_end_year": original_end,
        "horizon_clipped": end_year < original_end,
        "opening_total": opening_total,
        "base_age": base_age,
        "years": years,
        "scenarios": scenarios,
        "unavailable_scenarios": unavailable,
        "observed_population_by_year": candidate["observed_population_by_year"],
        "parameters": params,
        "requested_to": requested_to,
    }


def _band(age):
    return housing_history.band_of(int(age))


def _scenario_info_with_name(scenario_name, info):
    return {
        "ages": info["ages"],
        "events": info["events"],
        "status": info["status"],
    }


def _simulate_path(
    code,
    scenario_name,
    scenario_info,
    profile_name,
    profile_options,
    opening,
    anchor,
    base_age,
    rates,
    opening_year,
    horizon,
):
    ages_map = {
        (code, scenario_name, year_value): values
        for year_value, values in scenario_info["ages"].items()
    }
    events_map = {
        (code, scenario_name, year_value): values
        for year_value, values in scenario_info["events"].items()
    }
    config = {"opening_year": opening_year, "end_year": horizon}
    rows = list(
        housing_scenarios.annual_path(
            code,
            scenario_name,
            profile_name,
            profile_options,
            config,
            anchor,
            base_age,
            ages_map,
            events_map,
            rates,
            opening,
        )
    )
    opening_model = housing_model.formation(base_age, rates, anchor, profile_options, 0)
    for row in rows:
        for key, value in row.items():
            if isinstance(value, float) and not isfinite(value):
                raise ValueError(
                    f"Non-finite scenario result {key} for {scenario_name}/{profile_name}"
                )
        row["model_opening_population"] = opening_model["population"]
        row["model_opening_households"] = opening_model["households"]
        row["model_opening_occupied_dwellings"] = opening_model["occupied_dwellings"]
        row["model_opening_household_population"] = opening_model["household_population"]
        row["model_opening_outside_household_population"] = opening_model[
            "outside_household_population"
        ]
        row["model_opening_one_person_households"] = opening_model["one_person_households"]
        row["model_opening_other_households"] = opening_model["other_households"]
        row["model_opening_multi_person_household_size"] = opening_model[
            "multi_person_household_size"
        ]
        row["model_opening_effective_households_per_occupied_dwelling"] = opening_model[
            "effective_households_per_occupied_dwelling"
        ]
    return rows


def _opening_model_state(base_age, rates, anchor, options, opening, opening_year):
    modelled = housing_model.formation(base_age, rates, anchor, options, 0)
    physical = (
        opening["census_stock"]
        + opening["entire_calendar_additions"]
        + opening["boundary_year_completions"] * options["opening_2021_completions_fraction"]
        + (opening_year - 2021) * options["opening_net_other_per_year"]
    )
    stock = housing_model.opening_dwelling_stock(
        physical,
        modelled["occupied_dwellings"],
        opening["census_vacancies"],
        options["census_vacancy_activation_share"],
    )
    return modelled, physical, stock


def _scale_scenario_to_target(
    code, reference, target_label, target_population, opening_year, horizon
):
    years = list(range(opening_year + 1, horizon + 1))
    if not years:
        return None
    base_horizon = reference["events"][years[-1]]["closing_population"]
    if base_horizon <= 0:
        return None
    ratio = target_population / base_horizon
    ages = {}
    events = {}
    previous_total = reference["events"][years[0]]["opening_population"]
    for index, year_value in enumerate(years):
        progress = (year_value - opening_year) / (horizon - opening_year)
        scale = 1 + (ratio - 1) * progress
        source_ages = reference["ages"][year_value]
        scaled_ages = {key: value * scale for key, value in source_ages.items()}
        total = fsum(scaled_ages.values())
        ages[year_value] = scaled_ages
        events[year_value] = {
            "opening_population": previous_total,
            "closing_population": total,
            "births": None,
            "deaths": None,
            "natural_change": None,
            "net_migration": None,
            "arrivals": None,
            "departures": None,
            "synthetic_scaled_population_target": True,
            "target_population": target_population,
        }
        previous_total = total
    return {
        "ages": ages,
        "events": events,
        "projection": {},
        "status": "available_scaled_population_target",
        "target_population": target_population,
        "target_label": target_label,
        "method": "scale_reference_age_structure_linear_to_target_at_horizon",
    }


def _simulate_construction_supply(
    code,
    scenario_name,
    scenario_info,
    profile_name,
    profile_options,
    stock_options,
    opening,
    anchor,
    base_age,
    rates,
    opening_year,
    horizon,
    annual_units,
):
    """Simulate fixed construction supply on explicit occupied/reusable/other stock.

    Released occupied dwellings follow the same released_units_reusable_share policy as
    housing_model.dwelling_year; released units not reusable are booked to other unoccupied
    stock and are not treated as available. Conversions are gap-limited up to the same
    annual conversion cap as dwelling_year. Newly constructed units not needed for the
    current occupancy requirement enter reusable newly built stock; unmet occupancy
    requirements remain explicit and are never hidden as occupied stock.
    """
    opening_model, _, opening_stock = _opening_model_state(
        base_age, rates, anchor, profile_options, opening, opening_year
    )
    occupied = opening_stock.occupied
    reusable = opening_stock.reusable
    other = opening_stock.other_unoccupied
    rows = []
    cumulative_supply = 0.0
    cumulative_losses = 0.0
    cumulative_conversions = 0.0
    cumulative_construction_used = 0.0
    cumulative_unmet = 0.0
    previous_population = opening_model["population"]
    for year_value in range(opening_year + 1, horizon + 1):
        progress = (year_value - opening_year) / (horizon - opening_year)
        hh = housing_model.formation(
            scenario_info["ages"][year_value], rates, anchor, profile_options, progress
        )
        event = scenario_info["events"][year_value]
        if not isclose(hh["population"], event["closing_population"], rel_tol=0, abs_tol=1e-5):
            raise ValueError(
                f"Household model population does not reconcile for {scenario_name}/{year_value}"
            )
        event_opening_population = event.get("opening_population", previous_population)
        loss_rate = stock_options["annual_stock_loss_rate"]
        survival = 1 - loss_rate
        total_before = occupied + reusable + other
        losses = total_before * loss_rate
        occupied_surviving = occupied * survival
        reusable_surviving = reusable * survival
        other_surviving = other * survival
        required_occupied = hh["occupied_dwellings"]
        released = max(0.0, occupied_surviving - required_occupied)
        return_share = stock_options["released_units_reusable_share"]
        released_reusable = released * return_share
        released_other = released - released_reusable
        reusable_pool = reusable_surviving + released_reusable
        other_pool = other_surviving + released_other
        gap = max(0.0, required_occupied - occupied_surviving)
        reused = min(reusable_pool, gap)
        reusable_pool -= reused
        gap_after_reuse = gap - reused
        conversion_cap = stock_options["annual_conversion_rate"] * opening["census_stock"]
        conversions = min(conversion_cap, gap_after_reuse)
        gap_after_conversion = gap_after_reuse - conversions
        construction = annual_units(year_value)
        if construction is None:
            return None
        construction_used = min(construction, gap_after_conversion)
        unmet_requirement = max(0.0, gap_after_conversion - construction_used)
        construction_surplus = construction - construction_used
        closing_occupied = occupied_surviving - released + reused + conversions + construction_used
        closing_reusable = reusable_pool + construction_surplus
        closing_other = other_pool
        closing_total = closing_occupied + closing_reusable + closing_other
        expected_total = total_before - losses + conversions + construction
        if not isclose(closing_total, expected_total, rel_tol=0, abs_tol=1e-7):
            raise ArithmeticError("Construction supply stock accounting did not reconcile")
        if closing_occupied < -1e-9 or closing_reusable < -1e-9 or closing_other < -1e-9:
            raise ArithmeticError("Negative dwelling stock category in supply simulation")
        capacity_units = closing_occupied + closing_reusable
        surplus = capacity_units - required_occupied
        per_occupied = hh["effective_households_per_occupied_dwelling"]
        if hh["population"] > 0 and required_occupied > 0:
            capacity_population = hh["population"] * capacity_units / required_occupied
        else:
            capacity_population = None
        cumulative_supply += construction
        cumulative_losses += losses
        cumulative_conversions += conversions
        cumulative_construction_used += construction_used
        cumulative_unmet += unmet_requirement
        occupied = closing_occupied
        reusable = closing_reusable
        other = closing_other
        previous_population = event["closing_population"]
        rows.append(
            {
                "municipality_code": code,
                "scenario": scenario_name,
                "demographic_scenario": scenario_name,
                "assumption_profile": profile_name,
                "year": year_value,
                "reference_date": f"{year_value}-12-31",
                "status": "conditional_scenario",
                "conditionality": "conditional_accommodation_capacity_not_predicted_migration",
                "opening_population": event_opening_population,
                "closing_population": hh["population"],
                "required_households": hh["households"],
                "required_occupied_dwellings": required_occupied,
                "effective_households_per_occupied_dwelling": per_occupied,
                "specified_annual_gross_new_construction": construction,
                "specified_cumulative_gross_new_construction": cumulative_supply,
                "constructed_dwellings_for_occupancy": construction_used,
                "cumulative_constructed_dwellings_for_occupancy": cumulative_construction_used,
                "construction_surplus_to_reusable_new_vacancies": construction_surplus,
                "conversion_additions_for_occupancy": conversions,
                "cumulative_conversion_additions": cumulative_conversions,
                "losses": losses,
                "cumulative_losses": cumulative_losses,
                "released_occupied_dwellings": released,
                "released_units_to_reusable": released_reusable,
                "released_units_to_other_unoccupied": released_other,
                "reused_released_or_reusable_dwellings": reused,
                "unmet_occupied_requirement_units": unmet_requirement,
                "cumulative_unmet_occupied_requirement_units": cumulative_unmet,
                "opening_total_stock": total_before,
                "occupied_dwellings_supported_at_close": closing_occupied,
                "reusable_unoccupied_at_close": closing_reusable,
                "other_unoccupied_at_close": closing_other,
                "closing_total_stock": closing_total,
                "available_occupied_dwelling_capacity": capacity_units,
                "housing_surplus_deficit_units": surplus,
                "accommodated_population_capacity": capacity_population,
                "population_capacity_surplus_deficit": (
                    capacity_population - hh["population"]
                    if capacity_population is not None
                    else None
                ),
                "annual_stock_loss_rate": loss_rate,
                "annual_conversion_rate": stock_options["annual_conversion_rate"],
                "released_units_reusable_share": return_share,
                "census_vacancy_activation_share": stock_options["census_vacancy_activation_share"],
                "construction_supply_policy": (
                    "released_units_follow_return_share; conversions_gap_limited; "
                    "surplus_new_construction_to_reusable_new_vacancies; "
                    "unmet_requirement_explicit"
                ),
            }
        )
    return rows


def _combo_options(config, profile_name, stock_name):
    options = dict(config["base_options"])
    options.update(config["profiles"][profile_name]["overrides"])
    options.update(config["stock_scenarios"][stock_name]["overrides"])
    return options


def _build_anchor_and_rates(code, baseline, base_age):
    residents = baseline["population_2021"]
    members = baseline["household_members"]
    households = baseline["households_total"]
    singles = baseline["households_single_person"]
    occupied = baseline["dwellings_occupied"]
    if None in (residents, members, households, singles, occupied) or not residents:
        raise ValueError("Missing census household/occupied dwelling anchor values")
    if not 0 < singles < members:
        raise ValueError("Invalid census singleton or household member count")
    opening_age_total = fsum(base_age.values())
    if opening_age_total <= 0:
        raise ValueError("Empty demographic opening age structure")
    scale = residents / opening_age_total
    anchor_ages = {key: value * scale for key, value in sorted(base_age.items())}
    flat_rate = singles / members
    rates = {key: flat_rate for key in anchor_ages}
    census_adapter = {
        (code, 2021, "households_housekeeping_members"): {"value": members},
        (code, 2021, "households_housekeeping_total"): {"value": households},
        (code, 2021, "households_housekeeping_one_person"): {"value": singles},
        (code, 2021, "dwellings_occupied"): {"value": occupied},
    }
    anchors = housing_scenarios.build_household_anchors(
        {code}, {code: anchor_ages}, census_adapter, rates
    )
    anchor = anchors.get(code)
    if anchor is None:
        raise ValueError("Household anchor could not be constructed")
    return anchor, rates, anchor_ages


def _choose_preferred_scenario(config, demo_data):
    requested = config["baseline_demographic_scenario"]
    if requested != "auto":
        if requested in demo_data["scenarios"]:
            return requested
        return None
    valid = [name for name in demo_data["scenarios"] if name != "constant_population"]
    for candidate in ("recent", "reference", "baseline", "long", "stress", "joint_stress", "zero"):
        if candidate in valid:
            return candidate
    return sorted(valid)[0] if valid else None


def _historical_comparison_fields(historical_stats):
    mean = historical_stats.get("mean_annual_completions")
    intensity = historical_stats.get("mean_intensity_per_1000")
    return {
        "historical_mean_annual_completions": mean,
        "historical_mean_intensity_per_1000": intensity,
        "historical_window_start": historical_stats.get("window_start"),
        "historical_window_end": historical_stats.get("window_end"),
        "historical_window_years": historical_stats.get("years"),
        "historical_window_contiguous": historical_stats.get("window_contiguous", True),
        "historical_excluded_years": ";".join(
            str(item) for item in historical_stats.get("excluded_years", [])
        ),
        "historical_exposure_unavailable_years": ";".join(
            str(item) for item in historical_stats.get("exposure_unavailable_years", [])
        ),
        "historical_territorial_break_years": ";".join(
            str(item) for item in historical_stats.get("territorial_break_years", [])
        ),
        "historical_method_break_years": ";".join(
            str(item) for item in historical_stats.get("method_break_years", [])
        ),
        "historical_completion_status": historical_stats.get("completion_status", "unavailable"),
        "historical_intensity_status": historical_stats.get("intensity_status", "unavailable"),
        "historical_intensity_denominator_basis": "sum_published_population_exposure",
        "historical_status": historical_stats.get("status", "unavailable"),
    }


def _enrich_annual_row(
    row,
    *,
    scenario_id,
    demographic_scenario,
    profile_name,
    stock_name,
    options,
    opening_year,
    horizon,
    baseline,
    preferred,
):
    row = dict(row)
    row["model_status"] = row.get("status")
    row["status"] = "conditional_scenario"
    row["scenario_id"] = scenario_id
    row["assumption_profile"] = profile_name
    row["stock_scenario"] = stock_name
    row["demographic_scenario"] = demographic_scenario
    row["opening_year"] = opening_year
    row["horizon_year"] = horizon
    row["opening_modelled_occupied_dwellings"] = row.get(
        "model_opening_occupied_dwellings",
        row.get("opening_2025_occupied", row.get("opening_model_year_occupied")),
    )
    row["annual_additional_occupied_requirement"] = row.get("net_additional_occupied")
    row["cumulative_additional_occupied_requirement"] = row.get("occupied_change_from_2025")
    row["additional_occupied_dwellings"] = row.get("occupied_change_from_2025")
    years_elapsed = int(row["year"]) - opening_year
    row["required_average_annual_construction_to_year"] = (
        row.get("cumulative_gross_new_construction", 0.0) / years_elapsed
        if years_elapsed > 0 and row.get("cumulative_gross_new_construction") is not None
        else None
    )
    row["gross_construction_requirement"] = row.get("gross_new_construction")
    row["stock_assumption_annual_stock_loss_rate"] = options["annual_stock_loss_rate"]
    row["stock_assumption_annual_conversion_rate"] = options["annual_conversion_rate"]
    row["stock_assumption_census_vacancy_activation_share"] = options[
        "census_vacancy_activation_share"
    ]
    row["stock_assumption_opening_2021_completions_fraction"] = options[
        "opening_2021_completions_fraction"
    ]
    row["stock_assumption_opening_net_other_per_year"] = options["opening_net_other_per_year"]
    row["assumption_singleton_factor_2040"] = options["singleton_factor_2040"]
    row["assumption_multi_person_size_factor_2040"] = options["multi_person_size_factor_2040"]
    row["assumption_households_per_dwelling_factor_2040"] = options[
        "households_per_dwelling_factor_2040"
    ]
    row["assumption_private_population_share_delta_2040"] = options[
        "private_population_share_delta_2040"
    ]
    row["is_preferred_demographic_scenario"] = demographic_scenario == preferred
    row["conditionality"] = (
        "conditional_scenario_not_market_demand"
        if demographic_scenario != "constant_population"
        else "conditional_constant_population_counterfactual"
    )
    # Explicit evidence of stock-flow reconciliation for the row.
    closing_total = row.get("total_stock_if_requirements_met")
    opening_total = row.get("opening_total_stock")
    check = (
        opening_total
        + row.get("gross_new_construction", 0.0)
        + row.get("conversion_additions", 0.0)
        - row.get("losses", 0.0)
        if None not in (opening_total, closing_total)
        else None
    )
    row["stock_flow_identity_residual"] = (
        closing_total - check if check is not None and closing_total is not None else None
    )
    return row


def _horizon_row(rows, *, baseline, historical_stats, preferred, opening_year, horizon):
    if not rows:
        return None
    last = rows[-1]
    first = rows[0]
    years_projected = horizon - opening_year
    opening_occupied = first.get(
        "model_opening_occupied_dwellings", first.get("opening_modelled_occupied_dwellings")
    )
    opening_population = first.get("model_opening_population", first.get("opening_population"))
    opening_households = first.get("model_opening_households")
    cumulative_gross = last.get("cumulative_gross_new_construction")
    required_avg = (
        cumulative_gross / years_projected
        if cumulative_gross is not None and years_projected
        else None
    )
    mean_population = (
        fsum(row["population"] for row in rows if row.get("population") is not None) / len(rows)
        if rows and all(row.get("population") is not None for row in rows)
        else None
    )
    required_intensity = (
        required_avg * 1000 / mean_population
        if required_avg is not None and mean_population and mean_population > 0
        else None
    )
    historical = _historical_comparison_fields(historical_stats)
    hist_mean = historical["historical_mean_annual_completions"]
    hist_intensity = historical["historical_mean_intensity_per_1000"]
    required_avg_additional = (
        (last.get("occupied_dwellings") - opening_occupied)
        if last.get("occupied_dwellings") is not None and opening_occupied is not None
        else None
    )
    result = {
        "municipality_code": last["municipality_code"],
        "scenario_id": last["scenario_id"],
        "demographic_scenario": last["demographic_scenario"],
        "assumption_profile": last["assumption_profile"],
        "stock_scenario": last["stock_scenario"],
        "opening_year": opening_year,
        "horizon_year": horizon,
        "years_projected": years_projected,
        "status": last.get("status", "conditional_scenario"),
        "opening_population": opening_population,
        "horizon_population": last.get("population"),
        "population_change": (
            last.get("population") - opening_population
            if last.get("population") is not None and opening_population is not None
            else None
        ),
        "opening_households": opening_households,
        "horizon_households": last.get("households"),
        "households_change": (
            last.get("households") - opening_households
            if last.get("households") is not None and opening_households is not None
            else None
        ),
        "opening_occupied_dwellings": opening_occupied,
        "horizon_occupied_dwellings": last.get("occupied_dwellings"),
        "additional_occupied_dwellings": required_avg_additional,
        "additional_occupied_requirement": required_avg_additional,
        "opening_total_stock_reconstructed": first.get("opening_total_stock"),
        "horizon_total_stock_if_requirements_met": last.get("total_stock_if_requirements_met"),
        "cumulative_gross_new_construction": cumulative_gross,
        "cumulative_built_for_occupancy": last.get("cumulative_built_for_occupancy"),
        "cumulative_built_for_market_reserve": last.get("cumulative_built_for_market_reserve"),
        "cumulative_reuse": last.get("cumulative_reuse"),
        "cumulative_conversion_additions": last.get("cumulative_conversion_additions"),
        "cumulative_losses": last.get("cumulative_losses"),
        "required_average_annual_construction": required_avg,
        "mean_projected_population": mean_population,
        "required_average_annual_construction_per_1000_population": required_intensity,
        "required_intensity_denominator_basis": "mean_projected_closing_population",
        "historical_intensity_denominator_basis": "sum_published_population_exposure",
        "required_gross_construction_vs_historical_annual_ratio": (
            required_avg / hist_mean if required_avg is not None and hist_mean else None
        ),
        "required_intensity_vs_historical_ratio": (
            required_intensity / hist_intensity
            if required_intensity is not None and hist_intensity
            else None
        ),
        "required_minus_historical_average_annual_construction": (
            required_avg - hist_mean if required_avg is not None and hist_mean is not None else None
        ),
        "required_minus_historical_intensity_per_1000": (
            required_intensity - hist_intensity
            if required_intensity is not None and hist_intensity is not None
            else None
        ),
        "historical_comparison_status": (
            historical["historical_status"] if hist_mean is not None else "unavailable"
        ),
        "is_preferred_demographic_scenario": last.get("demographic_scenario") == preferred,
        "conditionality": last.get("conditionality"),
        **historical,
    }
    return result


def _construction_units_resolver(spec, historical_stats, years_projected):
    if "annual_units" in spec:
        value = float(spec["annual_units"])
        return {
            "kind": "constant_annual_units",
            "annual_units": value,
            "resolver": lambda year_value, value=value: value,
            "status": "available",
            "reason": "",
        }
    if "total_units" in spec:
        if years_projected <= 0:
            return {
                "kind": "total_units",
                "total_units": float(spec["total_units"]),
                "resolver": None,
                "status": "unavailable",
                "reason": "zero_projection_years",
            }
        value = float(spec["total_units"]) / years_projected
        return {
            "kind": "total_units_spread_evenly",
            "total_units": float(spec["total_units"]),
            "annual_units": value,
            "resolver": lambda year_value, value=value: value,
            "status": "available",
            "reason": "",
        }
    factor = float(spec["historical_factor"])
    mean = historical_stats.get("mean_annual_completions")
    if mean is None:
        return {
            "kind": "historical_factor",
            "historical_factor": factor,
            "resolver": None,
            "status": "unavailable",
            "reason": "historical_construction_intensity_unavailable",
        }
    value = mean * factor
    return {
        "kind": "historical_factor",
        "historical_factor": factor,
        "annual_units": value,
        "resolver": lambda year_value, value=value: value,
        "status": "available",
        "reason": "",
    }


def _construction_rows_for_combo(
    code,
    demographic_scenario,
    scenario_info,
    profile_name,
    profile_options,
    stock_name,
    stock_options,
    opening,
    anchor,
    base_age,
    rates,
    opening_year,
    horizon,
    construction_specs,
    historical_stats,
    requirement_rows_by_year,
):
    years_projected = horizon - opening_year
    comparison_rows = []
    annual_rows = []
    for scenario_name, spec in sorted(construction_specs.items()):
        resolved = _construction_units_resolver(spec, historical_stats, years_projected)
        row_base = {
            "municipality_code": code,
            "construction_scenario": scenario_name,
            "demographic_scenario": demographic_scenario,
            "assumption_profile": profile_name,
            "stock_scenario": stock_name,
            "opening_year": opening_year,
            "horizon_year": horizon,
            "years_projected": years_projected,
            "construction_spec_kind": resolved["kind"],
            "construction_spec_annual_units": resolved.get("annual_units"),
            "construction_spec_historical_factor": resolved.get("historical_factor"),
            "construction_spec_total_units": resolved.get("total_units"),
            "additive_to_population_projection": False,
            "construction_affects_population": False,
        }
        if resolved["resolver"] is None:
            comparison_rows.append(
                {
                    **row_base,
                    "status": resolved["status"],
                    "reason": resolved["reason"],
                }
            )
            for year_value in range(opening_year + 1, horizon + 1):
                annual_rows.append(
                    {
                        "municipality_code": code,
                        "construction_scenario": scenario_name,
                        "demographic_scenario": demographic_scenario,
                        "assumption_profile": profile_name,
                        "stock_scenario": stock_name,
                        "year": year_value,
                        "status": resolved["status"],
                        "reason": resolved["reason"],
                    }
                )
            continue
        try:
            supply_rows = _simulate_construction_supply(
                code,
                demographic_scenario,
                scenario_info,
                profile_name,
                profile_options,
                stock_options,
                opening,
                anchor,
                base_age,
                rates,
                opening_year,
                horizon,
                resolved["resolver"],
            )
        except (ValueError, ArithmeticError, KeyError) as error:
            comparison_rows.append(
                {
                    **row_base,
                    "status": "rejected",
                    "reason": f"simulation_error:{error.__class__.__name__}",
                }
            )
            continue
        if not supply_rows:
            comparison_rows.append(
                {**row_base, "status": "unavailable", "reason": "empty_supply_path"}
            )
            continue
        required_last = requirement_rows_by_year.get(horizon)
        required_gross = (
            required_last.get("cumulative_gross_new_construction") if required_last else None
        )
        supplied = supply_rows[-1]["specified_cumulative_gross_new_construction"]
        required_occupied = supply_rows[-1]["required_occupied_dwellings"]
        capacity = supply_rows[-1]["available_occupied_dwelling_capacity"]
        surplus_units = supply_rows[-1]["housing_surplus_deficit_units"]
        capacity_pop = supply_rows[-1]["accommodated_population_capacity"]
        required_pop = supply_rows[-1]["closing_population"]
        required_avg_construction = (
            required_gross / years_projected if required_gross is not None else None
        )
        specified_avg = supplied / years_projected if supplied is not None else None
        comparison_rows.append(
            {
                **row_base,
                "status": "conditional_scenario",
                "reason": "",
                "required_cumulative_gross_new_construction": required_gross,
                "specified_cumulative_gross_new_construction": supplied,
                "construction_surplus_deficit_units": (
                    supplied - required_gross if required_gross is not None else None
                ),
                "required_occupied_dwellings_horizon": required_occupied,
                "available_occupied_dwelling_capacity_horizon": capacity,
                "housing_surplus_deficit_units": surplus_units,
                "unmet_occupied_requirement_units_horizon": supply_rows[-1].get(
                    "unmet_occupied_requirement_units"
                ),
                "constructed_dwellings_for_occupancy_horizon": supply_rows[-1].get(
                    "constructed_dwellings_for_occupancy"
                ),
                "reusable_unoccupied_at_close_horizon": supply_rows[-1].get(
                    "reusable_unoccupied_at_close"
                ),
                "other_unoccupied_at_close_horizon": supply_rows[-1].get(
                    "other_unoccupied_at_close"
                ),
                "required_population_horizon": required_pop,
                "accommodated_population_capacity_horizon": capacity_pop,
                "population_capacity_surplus_deficit": (
                    capacity_pop - required_pop if capacity_pop is not None else None
                ),
                "required_average_annual_construction": required_avg_construction,
                "specified_average_annual_construction": specified_avg,
                "conditionality": "conditional_accommodation_capacity_not_predicted_migration",
            }
        )
        for supply in supply_rows:
            year_value = supply["year"]
            req = requirement_rows_by_year.get(year_value, {})
            annual_rows.append(
                {
                    **supply,
                    "construction_scenario": scenario_name,
                    "stock_scenario": stock_name,
                    "construction_spec_kind": resolved["kind"],
                    "construction_spec_historical_factor": resolved.get("historical_factor"),
                    "construction_spec_annual_units": resolved.get("annual_units"),
                    "required_cumulative_gross_new_construction": req.get(
                        "cumulative_gross_new_construction"
                    ),
                    "required_occupied_dwellings": supply["required_occupied_dwellings"],
                    "required_households": supply["required_households"],
                    "required_population": supply["closing_population"],
                    "construction_surplus_deficit_units_vs_requirement": (
                        supply["specified_cumulative_gross_new_construction"]
                        - req["cumulative_gross_new_construction"]
                        if req.get("cumulative_gross_new_construction") is not None
                        else None
                    ),
                }
            )
    return comparison_rows, annual_rows


def _turnover_rows(
    code,
    demo_data,
    opening_year,
    horizon,
    turnover_assumptions,
    demography_reference,
):
    rows = []
    for scenario_name in sorted(demo_data["scenarios"]):
        info = demo_data["scenarios"][scenario_name]
        if scenario_name == "constant_population":
            continue
        for year_value in range(opening_year + 1, horizon + 1):
            event = info["events"][year_value]
            arrivals = event.get("arrivals")
            departures = event.get("departures")
            for label, options in sorted(turnover_assumptions.items()):
                if arrivals is None or departures is None:
                    rows.append(
                        {
                            "municipality_code": code,
                            "demographic_scenario": scenario_name,
                            "year": year_value,
                            "assumption": label,
                            "scope": "aggregate_combined",
                            "arrivals": arrivals,
                            "departures": departures,
                            "assumed_independent_dwelling_takeup_equivalents": None,
                            "assumed_dwelling_release_equivalents": None,
                            "internal_moves": None,
                            "local_formation_events": None,
                            "household_dissolutions": None,
                            "domestic_international_split_available": False,
                            "additive_to_stock_requirement": False,
                            "already_included_in_demographic_scenario": True,
                            "double_counting_prevented": True,
                            "status": "unavailable",
                            "reason": "aggregate_arrivals_or_departures_unavailable",
                            "source_ids": [demography_reference],
                        }
                    )
                    continue
                placed, released = housing_model.turnover_equivalents(arrivals, departures, options)
                rows.append(
                    {
                        "municipality_code": code,
                        "demographic_scenario": scenario_name,
                        "year": year_value,
                        "assumption": label,
                        "scope": "aggregate_combined",
                        "arrivals": arrivals,
                        "departures": departures,
                        "assumed_independent_dwelling_takeup_equivalents": placed,
                        "assumed_dwelling_release_equivalents": released,
                        "internal_moves": None,
                        "local_formation_events": None,
                        "household_dissolutions": None,
                        "domestic_international_split_available": False,
                        "additive_to_stock_requirement": False,
                        "already_included_in_demographic_scenario": True,
                        "double_counting_prevented": True,
                        "status": "illustrative_conditional_turnover_not_additive",
                        "reason": "aggregate_migration_only_no_fabricated_split",
                        "source_ids": [demography_reference],
                    }
                )
    return rows


def _migration_comparison_rows(
    annual_rows,
    preferred,
    baseline_profile,
    baseline_stock,
    opening_year,
    horizon,
    demography_reference,
):
    lookup = {
        row["year"]: row
        for row in annual_rows
        if row.get("demographic_scenario") == preferred
        and row.get("assumption_profile") == baseline_profile
        and row.get("stock_scenario") == baseline_stock
        and row.get("status") == "conditional_scenario"
    }
    rows = []
    for scenario_name in sorted(
        {
            row.get("demographic_scenario")
            for row in annual_rows
            if row.get("assumption_profile") == baseline_profile
            and row.get("stock_scenario") == baseline_stock
            and row.get("status") == "conditional_scenario"
        }
    ):
        for year_value in range(opening_year + 1, horizon + 1):
            source = next(
                (
                    row
                    for row in annual_rows
                    if row.get("year") == year_value
                    and row.get("demographic_scenario") == scenario_name
                    and row.get("assumption_profile") == baseline_profile
                    and row.get("stock_scenario") == baseline_stock
                    and row.get("status") == "conditional_scenario"
                ),
                None,
            )
            reference = lookup.get(year_value)
            if source is None:
                rows.append(
                    {
                        "municipality_code": reference.get("municipality_code")
                        if reference
                        else "",
                        "demographic_scenario": scenario_name,
                        "reference_demographic_scenario": preferred,
                        "year": year_value,
                        "status": "unavailable",
                        "reason": "scenario_not_available",
                        "additive_to_other_scenarios": False,
                    }
                )
                continue
            rows.append(
                {
                    "municipality_code": source.get("municipality_code"),
                    "demographic_scenario": scenario_name,
                    "reference_demographic_scenario": preferred,
                    "year": year_value,
                    "status": "conditional_scenario",
                    "population": source.get("population"),
                    "reference_population": reference.get("population") if reference else None,
                    "population_difference_vs_reference": (
                        source.get("population") - reference.get("population")
                        if reference
                        and source.get("population") is not None
                        and reference.get("population") is not None
                        else None
                    ),
                    "households": source.get("households"),
                    "reference_households": reference.get("households") if reference else None,
                    "households_difference_vs_reference": (
                        source.get("households") - reference.get("households")
                        if reference
                        and source.get("households") is not None
                        and reference.get("households") is not None
                        else None
                    ),
                    "occupied_dwellings": source.get("occupied_dwellings"),
                    "reference_occupied_dwellings": reference.get("occupied_dwellings")
                    if reference
                    else None,
                    "additional_occupied_dwellings_vs_reference": (
                        source.get("occupied_dwellings") - reference.get("occupied_dwellings")
                        if reference
                        and source.get("occupied_dwellings") is not None
                        and reference.get("occupied_dwellings") is not None
                        else None
                    ),
                    "cumulative_gross_new_construction": source.get(
                        "cumulative_gross_new_construction"
                    ),
                    "net_migration": source.get("net_migration"),
                    "arrivals": source.get("arrivals"),
                    "departures": source.get("departures"),
                    "already_included_in_scenario": True,
                    "additive_to_other_scenarios": False,
                    "double_counting_prevented": True,
                    "reason": "alternative_demographic_scenario_comparison_not_additional_requirement",
                    "source_ids": [demography_reference],
                }
            )
    return rows


def _population_target_rows(
    code,
    preferred,
    reference_info,
    config,
    opening,
    anchor,
    base_age,
    rates,
    opening_year,
    horizon,
    demography_reference,
    baseline_sources,
):
    rows = []
    profile_name = config["baseline_profile"]
    stock_name = config["baseline_stock_scenario"]
    options = _combo_options(config, profile_name, stock_name)
    for target in config["population_targets"]:
        label = target["label"]
        population = target["population"]
        scenario_name = f"population_target_{_stable_slug(label)}"
        scaled = _scale_scenario_to_target(
            code, reference_info, label, population, opening_year, horizon
        )
        if scaled is None:
            for year_value in range(opening_year + 1, horizon + 1):
                rows.append(
                    {
                        "municipality_code": code,
                        "target_label": label,
                        "target_population": population,
                        "reference_demographic_scenario": preferred,
                        "year": year_value,
                        "status": "unavailable",
                        "reason": "target_scaling_unavailable",
                    }
                )
            continue
        try:
            simulated = _simulate_path(
                code,
                scenario_name,
                scaled,
                profile_name,
                options,
                opening,
                anchor,
                base_age,
                rates,
                opening_year,
                horizon,
            )
        except (ValueError, ArithmeticError, KeyError) as error:
            for year_value in range(opening_year + 1, horizon + 1):
                rows.append(
                    {
                        "municipality_code": code,
                        "target_label": label,
                        "target_population": population,
                        "reference_demographic_scenario": preferred,
                        "year": year_value,
                        "status": "rejected",
                        "reason": error.__class__.__name__,
                    }
                )
            continue
        for item in simulated:
            year_value = item["year"]
            rows.append(
                {
                    "municipality_code": code,
                    "target_label": label,
                    "target_population": population,
                    "reference_demographic_scenario": preferred,
                    "method": scaled["method"],
                    "year": year_value,
                    "reference_date": item.get("reference_date"),
                    "status": "conditional_scenario",
                    "population": item.get("population"),
                    "households": item.get("households"),
                    "occupied_dwellings": item.get("occupied_dwellings"),
                    "annual_additional_occupied_requirement": item.get("net_additional_occupied"),
                    "cumulative_additional_occupied_requirement": item.get(
                        "occupied_change_from_2025"
                    ),
                    "gross_new_construction": item.get("gross_new_construction"),
                    "cumulative_gross_new_construction": item.get(
                        "cumulative_gross_new_construction"
                    ),
                    "cumulative_losses": item.get("cumulative_losses"),
                    "cumulative_reuse": item.get("cumulative_reuse"),
                    "population_target_residual_at_year": (
                        item.get("population") - population
                        if year_value == horizon and item.get("population") is not None
                        else None
                    ),
                    "is_horizon": year_value == horizon,
                    "conditionality": "conditional_scaled_population_target_not_forecast",
                    "source_ids": sorted(set([demography_reference, *baseline_sources])),
                }
            )
    return rows


def _finding_status_from_baseline(kind, status):
    if status in {"rejected"}:
        return "rejected"
    if status in {"unavailable"}:
        return "unavailable"
    if kind in {"observed_census", "observed_history", "contextual_observed"}:
        return "validated"
    return "validated_with_limitations"


def _build_evidence_findings(
    *,
    code,
    baseline,
    horizon_rows,
    construction_rows,
    migration_rows,
    target_rows,
    sensitivity_rows,
    scenario_definitions,
    demography_reference,
    housing_reference,
    baseline_source_ids,
    validation_status,
):
    findings = []

    def add(finding):
        finding = dict(finding)
        finding["source_ids"] = sorted(set(filter(None, finding.get("source_ids") or [])))
        if "source_ids" in finding and not finding["source_ids"]:
            finding["source_ids"] = [housing_reference]
        findings.append(finding)

    demo_base_sources = sorted(set(baseline_source_ids + [demography_reference]))
    for row in baseline["rows"]:
        status = _finding_status_from_baseline(row.get("kind"), row.get("status"))
        add(
            {
                "id": f"HDB-BASELINE-{_stable_slug(row['section'])}-{_stable_slug(row['field'])}",
                "kind": row.get("kind", "baseline"),
                "field": row.get("field"),
                "year": row.get("reference_date"),
                "value": row.get("value"),
                "unit": row.get("unit"),
                "status": status,
                "source_ids": row.get("source_ids") or [],
                "definition": row.get("definition"),
                "section": row.get("section"),
            }
        )
    for row in baseline.get("assumption_rows", []):
        add(
            {
                "id": f"HDB-ASSUMPTION-{_stable_slug(row['assumption_id'])}",
                "kind": "model_assumption",
                "field": row["assumption_id"],
                "value": row.get("value"),
                "unit": row.get("unit"),
                "status": "validated_with_limitations",
                "source_ids": row.get("source_ids") or [],
                "definition": row.get("definition"),
                "assumption_status": row.get("status"),
            }
        )
    for row in baseline.get("household_structure", []):
        add(
            {
                "id": f"HDB-HOUSEHOLD-STRUCTURE-2021-{_stable_slug(row['household_type_code'])}",
                "kind": "observed_census",
                "field": "households_by_type",
                "year": 2021,
                "value": row.get("households"),
                "unit": "households",
                "status": "validated"
                if row.get("status") == "observed"
                else "validated_with_limitations",
                "source_ids": [row.get("source_id")],
                "dimensions": {"household_type_code": row.get("household_type_code")},
                "definition": row.get("definition"),
            }
        )
    for row in baseline.get("building_age_structure", []):
        add(
            {
                "id": f"HDB-BUILDING-AGE-CONTEXT-{_stable_slug(row.get('period_code'))}",
                "kind": "contextual_census",
                "field": "building_age_structure",
                "year": 2021,
                "value": row.get("occupied_houses")
                if row.get("period_code") != "mean"
                else row.get("mean_house_age_years"),
                "unit": "houses" if row.get("period_code") != "mean" else "years",
                "status": "validated"
                if row.get("status") == "observed"
                else "validated_with_limitations",
                "source_ids": [row.get("source_id")],
                "definition": "Building age structure is contextual evidence, not a deterministic replacement forecast or technical condition assessment",
            }
        )
    hist = baseline["historical_stats"]
    if hist.get("mean_annual_completions") is not None:
        add(
            {
                "id": "HDB-HISTORICAL-INTENSITY-MEAN",
                "kind": "observed_history",
                "field": "historical_mean_annual_completions",
                "year": hist.get("window_end"),
                "value": hist.get("mean_annual_completions"),
                "unit": "dwellings per year",
                "status": "validated_with_limitations"
                if hist.get("status") == "limited"
                else "validated",
                "source_ids": hist.get("source_ids", []),
                "reference_period": f"{hist.get('window_start')}-{hist.get('window_end')}",
                "definition": "Observed historical completion intensity after excluding incomplete/method-break years",
            }
        )
    for row in horizon_rows:
        if row.get("status") != "conditional_scenario":
            add(
                {
                    "id": f"HDB-SCENARIO-{_stable_slug(row.get('scenario_id'))}-HORIZON-UNAVAILABLE",
                    "kind": "conditional_scenario",
                    "field": "scenario_status",
                    "year": row.get("horizon_year"),
                    "value": None,
                    "status": "unavailable",
                    "source_ids": demo_base_sources,
                    "reason": row.get("reason"),
                    "scenario_id": row.get("scenario_id"),
                }
            )
            continue
        slug = _stable_slug(row["scenario_id"])
        add(
            {
                "id": f"HDB-SCENARIO-{slug}-HORIZON-POPULATION",
                "kind": "conditional_scenario",
                "field": "horizon_population",
                "year": row.get("horizon_year"),
                "value": row.get("horizon_population"),
                "unit": "people",
                "status": "validated_with_limitations",
                "source_ids": [demography_reference],
                "scenario_id": row.get("scenario_id"),
                "demographic_scenario": row.get("demographic_scenario"),
                "assumption_profile": row.get("assumption_profile"),
                "stock_scenario": row.get("stock_scenario"),
                "definition": "Conditional demographic scenario population, not a forecast or market demand",
            }
        )
        add(
            {
                "id": f"HDB-SCENARIO-{slug}-HORIZON-OCCUPIED-DWELLINGS",
                "kind": "conditional_scenario",
                "field": "horizon_occupied_dwellings",
                "year": row.get("horizon_year"),
                "value": row.get("horizon_occupied_dwellings"),
                "unit": "occupied dwellings",
                "status": "validated_with_limitations",
                "source_ids": demo_base_sources,
                "scenario_id": row.get("scenario_id"),
                "definition": "Conditional occupied dwelling requirement under explicit household/occupancy assumptions",
            }
        )
        add(
            {
                "id": f"HDB-SCENARIO-{slug}-HORIZON-GROSS-CONSTRUCTION",
                "kind": "conditional_scenario",
                "field": "cumulative_gross_new_construction",
                "year": row.get("horizon_year"),
                "value": row.get("cumulative_gross_new_construction"),
                "unit": "dwellings",
                "status": "validated_with_limitations",
                "source_ids": demo_base_sources,
                "scenario_id": row.get("scenario_id"),
                "definition": "Conditional cumulative gross new construction requirement, distinct from additional occupied demand and not a market feasibility estimate",
            }
        )
        # Issue #39: every household profile row at the horizon, so the dependence of the
        # requirement on household size can be published from evidence, not raw rows.
        scenario_fields = {
            "scenario_id": row.get("scenario_id"),
            "demographic_scenario": row.get("demographic_scenario"),
            "assumption_profile": row.get("assumption_profile"),
            "stock_scenario": row.get("stock_scenario"),
            "opening_year": row.get("opening_year"),
            "row_key": row.get("scenario_id"),
            "file": "horizon_summary.csv",
        }
        add(
            {
                "id": f"HDB-SCENARIO-{slug}-HORIZON-HOUSEHOLDS",
                "kind": "conditional_scenario",
                "field": "horizon_households",
                "year": row.get("horizon_year"),
                "value": row.get("horizon_households"),
                "unit": "households",
                "status": "validated_with_limitations",
                "source_ids": demo_base_sources,
                **scenario_fields,
                "definition": "Conditional number of households at the horizon under the household profile; households are not dwellings",
            }
        )
        add(
            {
                "id": f"HDB-SCENARIO-{slug}-HORIZON-ADDITIONAL-OCCUPIED",
                "kind": "conditional_scenario",
                "field": "additional_occupied_requirement",
                "year": row.get("horizon_year"),
                "value": row.get("additional_occupied_requirement"),
                "unit": "occupied dwellings",
                "status": "validated_with_limitations",
                "source_ids": demo_base_sources,
                **scenario_fields,
                "definition": "Signed change in required occupied dwellings from the opening year to the horizon; negative values mean fewer occupied dwellings, not demolition",
            }
        )
        add(
            {
                "id": f"HDB-SCENARIO-{slug}-HORIZON-CUMULATIVE-LOSSES",
                "kind": "conditional_scenario",
                "field": "cumulative_losses",
                "year": row.get("horizon_year"),
                "value": row.get("cumulative_losses"),
                "unit": "dwellings",
                "status": "validated_with_limitations",
                "source_ids": demo_base_sources,
                **scenario_fields,
                "definition": "Cumulative dwelling losses implied by the stock scenario's assumed annual loss rate; an assumption, not observed demolitions",
            }
        )
        population = row.get("horizon_population")
        households = row.get("horizon_households")
        if population is not None and households:
            add(
                {
                    "id": f"HDB-SCENARIO-{slug}-HORIZON-PERSONS-PER-HOUSEHOLD",
                    "kind": "conditional_scenario",
                    "field": "horizon_population_per_household",
                    "year": row.get("horizon_year"),
                    "value": float(population) / float(households),
                    "unit": "people per household",
                    "status": "validated_with_limitations",
                    "source_ids": demo_base_sources,
                    **scenario_fields,
                    "derived_from": [
                        f"HDB-SCENARIO-{slug}-HORIZON-POPULATION",
                        f"HDB-SCENARIO-{slug}-HORIZON-HOUSEHOLDS",
                    ],
                    "definition": "Horizon population divided by horizon households (residents per household, including residents outside private households)",
                }
            )
    for row in construction_rows:
        if row.get("status") != "conditional_scenario":
            continue
        add(
            {
                "id": f"HDB-CONSTRUCTION-{_stable_slug(row.get('construction_scenario'))}-{_stable_slug(row.get('assumption_profile'))}-SURPLUS",
                "kind": "conditional_construction_comparison",
                "field": "construction_surplus_deficit_units",
                "year": row.get("horizon_year"),
                "value": row.get("construction_surplus_deficit_units"),
                "unit": "dwellings",
                "status": "validated_with_limitations",
                "source_ids": demo_base_sources,
                "construction_scenario": row.get("construction_scenario"),
                "definition": "Specified cumulative gross construction minus conditional required cumulative gross new construction",
            }
        )
    for row in target_rows:
        if row.get("status") != "conditional_scenario" or not row.get("is_horizon"):
            continue
        add(
            {
                "id": f"HDB-POPULATION-TARGET-{_stable_slug(row.get('target_label'))}-OCCUPIED",
                "kind": "conditional_population_target",
                "field": "occupied_dwellings",
                "year": row.get("year"),
                "value": row.get("occupied_dwellings"),
                "unit": "occupied dwellings",
                "status": "validated_with_limitations",
                "source_ids": row.get("source_ids") or demo_base_sources,
                "target_population": row.get("target_population"),
                "definition": "Conditional occupied dwelling requirement associated with a user-defined population target by scaling the reference age structure; not an independent cohort forecast",
            }
        )
    def sensitivity_fields(row):
        return {
            "file": "sensitivity.csv",
            "row_key": f"{row.get('sensitivity_dimension')}:{row.get('sensitivity_label')}:{row.get('year')}",
            "sensitivity_dimension": row.get("sensitivity_dimension"),
            "sensitivity_label": row.get("sensitivity_label"),
            "parameter": row.get("parameter"),
            "parameter_value": row.get("parameter_value"),
            "base_parameter_value": row.get("base_parameter_value"),
            "demographic_scenario": row.get("demographic_scenario"),
            "assumption_profile": row.get("assumption_profile"),
            "stock_scenario": row.get("stock_scenario"),
            "baseline_occupied_dwellings": row.get("baseline_occupied_dwellings"),
            "baseline_cumulative_gross_new_construction": row.get(
                "baseline_cumulative_gross_new_construction"
            ),
        }

    for row in sensitivity_rows:
        if not row.get("is_horizon") or row.get("status") != "conditional_scenario":
            continue
        add(
            {
                "id": f"HDB-SENSITIVITY-{_stable_slug(row.get('sensitivity_dimension'))}-{_stable_slug(row.get('sensitivity_label'))}-DELTA",
                "kind": "conditional_sensitivity",
                "field": "cumulative_gross_new_construction_delta",
                "year": row.get("year"),
                "value": row.get("cumulative_gross_new_construction_delta"),
                "unit": "dwellings",
                "status": "validated_with_limitations",
                "source_ids": demo_base_sources,
                **sensitivity_fields(row),
                "definition": "Difference from baseline conditional scenario under one changed assumption; not a statistical confidence interval",
            }
        )
        add(
            {
                "id": f"HDB-SENSITIVITY-{_stable_slug(row.get('sensitivity_dimension'))}-{_stable_slug(row.get('sensitivity_label'))}-OCCUPIED-DELTA",
                "kind": "conditional_sensitivity",
                "field": "occupied_dwellings_delta",
                "year": row.get("year"),
                "value": row.get("occupied_dwellings_delta"),
                "unit": "occupied dwellings",
                "status": "validated_with_limitations",
                "source_ids": demo_base_sources,
                **sensitivity_fields(row),
                "definition": "Difference in required occupied dwellings at the horizon from the baseline conditional scenario under one changed assumption",
            }
        )
    # Ensure deterministic unique IDs.
    used = set()
    for item in findings:
        base_id = item["id"]
        suffix = 2
        while item["id"] in used:
            item["id"] = f"{base_id}-{suffix}"
            suffix += 1
        used.add(item["id"])
    if validation_status == "validation_failed":
        for item in findings:
            item["numeric_status"] = item.get("status")
            item["status"] = "rejected"
            item["value"] = None
    return findings


REQUIRED_FIELDS = {
    "baseline_stock.csv": [
        "section",
        "field",
        "value",
        "unit",
        "kind",
        "status",
        "reference_date",
        "source_ids",
        "definition",
    ],
    "baseline_assumptions.csv": ["assumption_id", "value", "unit", "status", "definition"],
    "household_structure.csv": [
        "municipality_code",
        "census_year",
        "reference_date",
        "household_type_code",
        "household_type",
        "households",
        "denominator_households",
        "share_pct",
        "status",
        "source_id",
        "definition",
    ],
    "building_age_structure.csv": [
        "municipality_code",
        "census_year",
        "reference_date",
        "period_code",
        "period_label",
        "occupied_houses",
        "denominator_occupied_houses",
        "share_pct",
        "mean_house_age_years",
        "status",
        "contextual_use",
        "source_id",
    ],
    "historical_construction_intensity.csv": [
        "municipality_code",
        "year",
        "completed_dwellings",
        "completed_dwellings_family",
        "completed_dwellings_apartment",
        "population_exposure",
        "dwellings_per_1000",
        "completion_status",
        "status",
        "housing_method_break",
        "territorial_break",
        "included_in_historical_intensity",
        "historical_exclusion_reason",
        "source_id",
    ],
    "demand_scenarios_annual.csv": [
        "scenario_id",
        "demographic_scenario",
        "assumption_profile",
        "stock_scenario",
        "year",
        "status",
        "population",
        "households",
        "occupied_dwellings",
        "net_additional_occupied",
        "gross_new_construction",
        "cumulative_gross_new_construction",
        "cumulative_losses",
        "cumulative_reuse",
        "total_stock_if_requirements_met",
    ],
    "constant_population_baseline.csv": [
        "scenario_id",
        "year",
        "status",
        "population",
        "households",
        "occupied_dwellings",
        "gross_new_construction",
        "cumulative_gross_new_construction",
    ],
    "constant_occupancy_density_baseline.csv": [
        "scenario_id",
        "year",
        "status",
        "population",
        "households",
        "occupied_dwellings",
        "households_per_population",
        "gross_new_construction",
        "cumulative_gross_new_construction",
    ],
    "construction_requirements.csv": [
        "scenario_id",
        "demographic_scenario",
        "assumption_profile",
        "stock_scenario",
        "year",
        "status",
        "annual_additional_occupied_requirement",
        "cumulative_additional_occupied_requirement",
        "gross_new_construction",
        "cumulative_gross_new_construction",
        "required_average_annual_construction_to_year",
    ],
    "housing_stock_development.csv": [
        "scenario_id",
        "year",
        "status",
        "opening_total_stock",
        "previous_occupied_dwellings",
        "occupancies",
        "gross_new_construction",
        "built_for_occupancy",
        "built_for_market_reserve",
        "reuse",
        "conversion_additions",
        "losses",
        "total_stock_if_requirements_met",
        "reusable_unoccupied_at_close",
        "other_unoccupied_at_close",
    ],
    "replacement_activation_scenarios.csv": [
        "scenario_id",
        "stock_scenario",
        "year",
        "status",
        "stock_assumption_annual_stock_loss_rate",
        "stock_assumption_census_vacancy_activation_share",
        "losses",
        "cumulative_losses",
        "replacement_need_within_occupied_gap",
        "cumulative_reuse",
        "conversion_additions",
        "gross_new_construction",
        "cumulative_gross_new_construction",
        "total_stock_if_requirements_met",
    ],
    "construction_comparison.csv": [
        "construction_scenario",
        "demographic_scenario",
        "assumption_profile",
        "horizon_year",
        "status",
        "required_cumulative_gross_new_construction",
        "specified_cumulative_gross_new_construction",
        "construction_surplus_deficit_units",
        "required_occupied_dwellings_horizon",
        "available_occupied_dwelling_capacity_horizon",
        "housing_surplus_deficit_units",
        "required_population_horizon",
        "accommodated_population_capacity_horizon",
        "population_capacity_surplus_deficit",
    ],
    "construction_supply_annual.csv": [
        "construction_scenario",
        "demographic_scenario",
        "assumption_profile",
        "year",
        "status",
        "specified_annual_gross_new_construction",
        "specified_cumulative_gross_new_construction",
        "available_occupied_dwelling_capacity",
        "required_occupied_dwellings",
        "housing_surplus_deficit_units",
        "accommodated_population_capacity",
        "population_capacity_surplus_deficit",
    ],
    "migration_turnover.csv": [
        "municipality_code",
        "demographic_scenario",
        "year",
        "assumption",
        "scope",
        "arrivals",
        "departures",
        "assumed_independent_dwelling_takeup_equivalents",
        "assumed_dwelling_release_equivalents",
        "domestic_international_split_available",
        "additive_to_stock_requirement",
        "already_included_in_demographic_scenario",
        "double_counting_prevented",
        "status",
        "reason",
    ],
    "migration_scenario_comparison.csv": [
        "municipality_code",
        "demographic_scenario",
        "reference_demographic_scenario",
        "year",
        "status",
        "population",
        "reference_population",
        "population_difference_vs_reference",
        "households",
        "reference_households",
        "occupied_dwellings",
        "reference_occupied_dwellings",
        "additional_occupied_dwellings_vs_reference",
        "additive_to_other_scenarios",
        "double_counting_prevented",
        "reason",
    ],
    "population_target_scenarios.csv": [
        "municipality_code",
        "target_label",
        "target_population",
        "reference_demographic_scenario",
        "year",
        "status",
        "population",
        "households",
        "occupied_dwellings",
        "annual_additional_occupied_requirement",
        "gross_new_construction",
        "cumulative_gross_new_construction",
        "population_target_residual_at_year",
    ],
    "sensitivity.csv": [
        "sensitivity_dimension",
        "sensitivity_label",
        "kind",
        "year",
        "status",
        "parameter",
        "parameter_value",
        "base_parameter_value",
        "occupied_dwellings",
        "occupied_dwellings_delta",
        "cumulative_gross_new_construction",
        "cumulative_gross_new_construction_delta",
        "input_overrides_json",
        "input_options_json",
    ],
    "sensitivity_definitions.csv": [
        "sensitivity_dimension",
        "sensitivity_label",
        "kind",
        "parameter",
        "parameter_value",
        "base_parameter_value",
        "overrides_json",
        "effective_options_json",
        "status",
        "note",
    ],
    "scenario_definitions.csv": ["kind", "key", "field", "value", "unit", "status", "description"],
    "horizon_summary.csv": [
        "scenario_id",
        "demographic_scenario",
        "assumption_profile",
        "stock_scenario",
        "opening_year",
        "horizon_year",
        "status",
        "opening_population",
        "horizon_population",
        "opening_households",
        "horizon_households",
        "opening_occupied_dwellings",
        "horizon_occupied_dwellings",
        "additional_occupied_requirement",
        "cumulative_gross_new_construction",
        "required_average_annual_construction",
        "required_average_annual_construction_per_1000_population",
    ],
    "historical_intensity_comparison.csv": [
        "scenario_id",
        "demographic_scenario",
        "assumption_profile",
        "stock_scenario",
        "horizon_year",
        "status",
        "required_average_annual_construction",
        "required_average_annual_construction_per_1000_population",
        "historical_mean_annual_completions",
        "historical_mean_intensity_per_1000",
        "required_gross_construction_vs_historical_annual_ratio",
        "required_intensity_vs_historical_ratio",
        "historical_window_start",
        "historical_window_end",
        "historical_status",
    ],
}


def run(
    query,
    *,
    district=None,
    runs_root=Path("runs"),
    out=Path("runs/housing-demand"),
    demography_run=None,
    housing_run=None,
    to=None,
    assumptions=None,
    population_targets=None,
    offline=False,
    refresh=False,
):
    requested_to = None
    if to is not None:
        try:
            requested_to = int(to)
        except (TypeError, ValueError) as error:
            raise ValueError(f"Requested horizon --to must be an integer year: {to!r}") from error
    user_assumptions = copy.deepcopy(assumptions or {})
    if population_targets is not None:
        user_assumptions["population_targets"] = copy.deepcopy(population_targets)
    pre_config = _normalize_assumptions(user_assumptions, anchor=None)
    selected, resolution = resolve_dependencies(
        query,
        district=district,
        runs_root=Path(runs_root),
        demography_run=demography_run,
        housing_run=housing_run,
        requested_to=requested_to,
    )
    municipality = selected["demography"]["municipality"]
    code = str(municipality["code"])
    demography_result = selected["demography"]["result_dir"]
    housing_result = selected["housing"]["result_dir"]
    housing_manifest = _clean_sources(
        _read_json(housing_result / "sources.json").get("verified_objects") or {}
    )
    demography_manifest_raw = _read_json(demography_result / "sources.json")
    demography_manifest = _clean_sources(
        demography_manifest_raw.get("verified_objects") or demography_manifest_raw or {}
    )
    source_hashes = {
        "demography": {
            name: entry["sha256"]
            for name, entry in sorted(demography_manifest.items())
            if entry.get("sha256")
        },
        "housing": {
            name: entry["sha256"]
            for name, entry in sorted(housing_manifest.items())
            if entry.get("sha256")
        },
    }
    dependency_fingerprints = {
        "demography": {
            "fingerprint": selected["demography"]["fingerprint"],
            "state": selected["demography"]["state"],
            "validation_status": selected["demography"]["validation_status"],
            "analytical_files": selected["demography"]["analytical_files"],
        },
        "housing": {
            "fingerprint": selected["housing"]["fingerprint"],
            "state": selected["housing"]["state"],
            "validation_status": selected["housing"]["validation_status"],
            "analytical_files": selected["housing"]["analytical_files"],
        },
    }
    demography_reference = f"demography:{selected['demography']['fingerprint']}"
    housing_reference = f"housing:{selected['housing']['fingerprint']}"
    demo_data = _load_demography_data(selected["demography"], code, requested_to=requested_to)
    opening_year = demo_data["opening_year"]
    horizon = demo_data["end_year"]
    baseline = _extract_baseline(
        selected["housing"], code, opening_year, pre_config, demography_reference
    )
    bridge_info = baseline.get("opening_bridge") or {}
    if baseline["opening"] and bridge_info.get("method_break_years"):
        baseline["issues"].append(
            {
                "check": "opening_stock_bridge_includes_2025_method_break"
                if 2025 in bridge_info.get("method_break_years", [])
                else "opening_stock_bridge_includes_method_break",
                "status": "limited",
                "years": bridge_info.get("method_break_years"),
                "reason": "opening reconstructed stock includes method-break completions (for example 2025 BVZ/RÚIAN); bridge is conditional rather than an unqualified harmonized sum",
            }
        )
    mos_2021 = demo_data["observed_population_by_year"].get(2021)
    population_reference_check = {
        "census_population_2021_reference_date": "2021-03-26",
        "demography_annual_population_2021_reference_date": "2021-12-31",
        "census_population_2021": baseline.get("population_2021"),
        "demography_population_2021": mos_2021,
        "difference": (
            baseline["population_2021"] - mos_2021
            if baseline.get("population_2021") is not None and mos_2021 is not None
            else None
        ),
        "relative_difference_pct": (
            abs(baseline["population_2021"] - mos_2021) * 100 / baseline["population_2021"]
            if baseline.get("population_2021") and mos_2021 is not None
            else None
        ),
        "comparison_role": "contextual_only_different_reference_dates_not_an_equality_test",
        "status": (
            "contextual_different_reference_dates"
            if baseline.get("population_2021") is not None and mos_2021 is not None
            else "unavailable"
        ),
    }
    cross_domain_population = copy.deepcopy(selected["housing"].get("coverage_compatibility") or {})
    cross_domain_population["comparison_role"] = (
        "core_dependency_compatibility_same_date_annual_population"
    )
    cross_domain_population.setdefault("status", "unavailable")
    if cross_domain_population["status"] != "consistent":
        baseline["issues"].append(
            {
                "check": "cross_domain_population_overlap_unavailable",
                "status": "limited",
                "reason": "no comparable accepted same-date annual population overlap between selected housing and demography runs; construction counts preserved with limitation",
                "comparison": cross_domain_population,
            }
        )
    issues = list(baseline["issues"])
    limitations = set()
    if cross_domain_population["status"] != "consistent":
        limitations.add("cross_domain_population_overlap_unavailable")
    core_failure = False
    real_scenario_names = [name for name in demo_data["scenarios"] if name != "constant_population"]
    if not real_scenario_names:
        core_failure = True
        issues.append(
            {
                "check": "no_valid_demographic_scenarios",
                "status": "rejected",
                "reason": "no demography projection scenario passed age-group and population checks",
            }
        )
        limitations.add("no_valid_demographic_scenarios")
    if selected["demography"]["state"] != "complete":
        issues.append(
            {
                "check": "demography_dependency_validation_limitations",
                "status": "limited",
                "dependency": "demography",
                "fingerprint": selected["demography"]["fingerprint"],
                "state": selected["demography"]["state"],
                "reason": "selected demography run has documented projection limitations",
            }
        )
        limitations.add("demography_dependency_validation_limitations")
    if selected["housing"]["state"] != "complete":
        issues.append(
            {
                "check": "housing_dependency_validation_limitations",
                "status": "limited",
                "dependency": "housing",
                "fingerprint": selected["housing"]["fingerprint"],
                "state": selected["housing"]["state"],
                "reason": "selected housing run has documented validation limitations",
            }
        )
        limitations.add("housing_dependency_validation_limitations")
    if resolution["decisions"]["demography"]["stale_opening_year"]:
        issues.append(
            {
                "check": "stale_demography_opening_year_selected",
                "status": "limited",
                "selected_opening_year": resolution["decisions"]["demography"][
                    "selected_opening_year"
                ],
                "latest_available_opening_year": resolution["decisions"]["demography"][
                    "latest_available_opening_year"
                ],
                "reason": "selected projection is older than latest available opening year but retained explicitly",
            }
        )
        limitations.add("stale_demography_opening_year_selected")
    if baseline["opening"] and baseline["opening"].get("includes_2025_method_change"):
        limitations.add("opening_stock_bridge_includes_2025_method_break")
    if (baseline.get("opening_bridge") or {}).get("territorial_break_years"):
        limitations.add("opening_stock_bridge_crosses_territorial_break")
    if baseline["historical_stats"]["status"] == "unavailable":
        limitations.add("historical_construction_intensity_unavailable")
    if baseline["historical_stats"]["status"] == "limited":
        limitations.add("historical_construction_intensity_limited")
    if not baseline["building_age_structure"]:
        limitations.add("contextual_building_age_unavailable")
    anchor = None
    rates = {}
    anchor_ages = {}
    base_age = demo_data["base_age"]
    if baseline["core_usable"]:
        try:
            anchor, rates, anchor_ages = _build_anchor_and_rates(code, baseline, base_age)
        except ValueError as error:
            core_failure = True
            issues.append(
                {
                    "check": "baseline_household_anchor_rejected",
                    "status": "rejected",
                    "reason": str(error),
                }
            )
    else:
        core_failure = True
    if anchor is not None:
        config = _normalize_assumptions(user_assumptions, anchor=anchor)
    else:
        config = pre_config
    preferred = _choose_preferred_scenario(config, demo_data)
    if preferred is None:
        core_failure = True
        issues.append(
            {
                "check": "baseline_demographic_scenario_unavailable",
                "status": "rejected",
                "requested": config["baseline_demographic_scenario"],
                "available": sorted(demo_data["scenarios"]),
                "reason": "requested baseline demographic scenario is not available or validated",
            }
        )
    baseline_source_ids = sorted(
        {source_id for row in baseline["rows"] for source_id in (row.get("source_ids") or [])}
        | set(baseline["bridge_source_ids"])
    )
    # Effective baseline opening model values.
    if not core_failure and anchor is not None:
        try:
            baseline_options = _combo_options(
                config, config["baseline_profile"], config["baseline_stock_scenario"]
            )
            opening_model, opening_physical, opening_stock = _opening_model_state(
                base_age, rates, anchor, baseline_options, baseline["opening"], opening_year
            )
            for field, value, unit, definition in [
                (
                    "opening_modelled_physical_stock",
                    opening_physical,
                    "dwellings",
                    "Reconstructed modelled physical stock at opening year from Census 2021 stock plus accepted completions and explicit bridge assumptions",
                ),
                (
                    "opening_modelled_occupied_dwellings",
                    opening_model["occupied_dwellings"],
                    "occupied dwellings",
                    "Opening occupied dwelling requirement from the household anchor and opening age structure",
                ),
                (
                    "opening_modelled_households",
                    opening_model["households"],
                    "households",
                    "Modelled opening households under baseline assumptions",
                ),
                (
                    "opening_reusable_vacancies",
                    opening_stock.reusable,
                    "dwellings",
                    "Modelled reusable unoccupied dwellings from census vacancies and explicit activation share",
                ),
                (
                    "opening_other_unoccupied",
                    opening_stock.other_unoccupied,
                    "dwellings",
                    "Census-derived unoccupied dwellings not assumed available for residential activation",
                ),
                (
                    "opening_households_per_occupied_dwelling",
                    opening_model["effective_households_per_occupied_dwelling"],
                    "households per occupied dwelling",
                    "Effective households per occupied dwelling under baseline assumptions",
                ),
                (
                    "opening_mean_household_size_modelled",
                    opening_model["other_households"]
                    and (
                        opening_model["household_population"]
                        - opening_model["one_person_households"]
                    )
                    / opening_model["other_households"]
                    if opening_model["other_households"]
                    else None,
                    "members per multi-person household",
                    "Modelled multi-person household size at opening; single-person households are counted separately",
                ),
            ]:
                baseline["rows"].append(
                    {
                        "section": "opening_reconstructed_model",
                        "field": field,
                        "value": value,
                        "unit": unit,
                        "kind": "reconstructed_model_input",
                        "status": "modelled",
                        "reference_date": f"{opening_year}-12-31",
                        "source_ids": baseline_source_ids,
                        "definition": definition,
                    }
                )
            baseline["rows"].append(
                {
                    "section": "opening_reconstructed_model",
                    "field": "completed_additions_included_at_opening",
                    "value": baseline["opening"]["entire_calendar_additions"]
                    + baseline["opening"]["boundary_year_completions"]
                    * baseline_options["opening_2021_completions_fraction"],
                    "unit": "dwellings",
                    "kind": "reconstructed_model_input",
                    "status": "modelled",
                    "reference_date": f"{opening_year}-12-31",
                    "source_ids": baseline_source_ids,
                    "definition": "Complete calendar additions plus the explicitly assumed post-census share of 2021 completions",
                }
            )
            baseline["rows"].append(
                {
                    "section": "opening_reconstructed_model",
                    "field": "completed_dwellings_since_census_reference_date_modelled",
                    "value": baseline["opening"]["entire_calendar_additions"]
                    + baseline["opening"]["boundary_year_completions"]
                    * baseline_options["opening_2021_completions_fraction"],
                    "unit": "dwellings",
                    "kind": "reconstructed_model_input",
                    "status": "modelled",
                    "reference_date": f"{opening_year}-12-31",
                    "source_ids": baseline_source_ids,
                    "definition": "Modelled accepted completions since 2021-03-26 included in the reconstructed opening stock; not a net stock change",
                }
            )
            baseline["rows"].append(
                {
                    "section": "opening_reconstructed_model",
                    "field": "observed_demolition_conversion_occupancy_change_rates",
                    "value": None,
                    "unit": "rate",
                    "kind": "unavailable_input",
                    "status": "unavailable",
                    "reference_date": f"{opening_year}-12-31",
                    "source_ids": baseline_source_ids,
                    "definition": "Harmonized annual demolition, conversion and occupancy-change observations are unavailable; explicit assumptions are used instead and not treated as zero observations",
                }
            )
            bridge_break_years = sorted(
                set(bridge_info.get("territorial_break_years", []))
                | set(bridge_info.get("method_break_years", []))
            )
            if bridge_break_years:
                excluded_complete = fsum(
                    bridge_info.get("complete_additions_by_year", {}).get(year_value, 0.0)
                    for year_value in bridge_break_years
                    if year_value >= 2022
                )
                boundary_term = (
                    0.0
                    if 2021 in bridge_break_years
                    else baseline["opening"]["boundary_year_completions"]
                    * baseline_options["opening_2021_completions_fraction"]
                )
                lower_bound = (
                    baseline["opening"]["census_stock"]
                    + (baseline["opening"]["entire_calendar_additions"] - excluded_complete)
                    + boundary_term
                    + (opening_year - 2021) * baseline_options["opening_net_other_per_year"]
                )
                bounds = {
                    "status": "conditional_bounds_not_harmonized",
                    "break_years": bridge_break_years,
                    "territorial_break_years": bridge_info.get("territorial_break_years", []),
                    "method_break_years": bridge_info.get("method_break_years", []),
                    "reference_including_accepted_break_year_completions": opening_physical,
                    "lower_excluding_break_year_completions": lower_bound,
                    "difference": opening_physical - lower_bound,
                    "policy": "reference retained conditional; lower bound excludes accepted completions in territorial/method-break bridge years; not an observed range or confidence interval",
                }
                baseline["opening_bridge_bounds"] = bounds
                for field, value in [
                    (
                        "opening_modelled_physical_stock_reference_including_accepted_break_year_completions",
                        opening_physical,
                    ),
                    (
                        "opening_modelled_physical_stock_lower_bound_excluding_break_year_completions",
                        lower_bound,
                    ),
                    (
                        "opening_modelled_physical_stock_break_year_conditionality",
                        opening_physical - lower_bound,
                    ),
                ]:
                    baseline["rows"].append(
                        {
                            "section": "opening_reconstructed_model",
                            "field": field,
                            "value": value,
                            "unit": "dwellings",
                            "kind": "reconstructed_model_input",
                            "status": "modelled_conditional_bound",
                            "reference_date": f"{opening_year}-12-31",
                            "source_ids": baseline_source_ids,
                            "definition": "Conditional opening-stock bound where the bridge crosses territorial/method breaks; reference includes accepted break-year additions, lower bound excludes them; not a confidence interval",
                        }
                    )
        except (ValueError, ArithmeticError, KeyError) as error:
            core_failure = True
            issues.append(
                {
                    "check": "baseline_opening_model_rejected",
                    "status": "rejected",
                    "reason": error.__class__.__name__,
                }
            )
    # Assumption ledger.
    assumption_rows = []
    assume_defs = {
        "opening_2021_completions_fraction": "Fraction of 2021 completed dwellings assumed to occur after the 2021-03-26 census reference date",
        "opening_net_other_per_year": "Assumed annual net other physical stock change before opening year (demolition/conversion/use change residual unknown)",
        "census_vacancy_activation_share": "Assumed share of Census 2021 usually unoccupied dwellings made available for residential use; not evidence of availability",
        "annual_stock_loss_rate": "Assumed annual physical dwelling stock loss rate (demolition/conversion/loss); zero is an explicit assumption, not an observation",
        "annual_conversion_rate": "Assumed maximum annual conversion additions as a fraction of Census 2021 total stock",
        "released_units_reusable_share": "Assumed share of dwellings released by occupancy decline that remains reusable for residential occupancy",
        "market_reserve_per_occupied": "Assumed additional vacant market buffer units per occupied dwelling",
        "private_population_share_delta_2040": "Assumed change in the household population share of total population by 2040",
        "singleton_factor_2040": "Assumed multiplicative change in baseline flat singleton share by 2040",
        "multi_person_size_factor_2040": "Assumed multiplicative change in mean multi-person household size by 2040",
        "households_per_dwelling_factor_2040": "Assumed multiplicative change in effective households per occupied dwelling by 2040; above one means more sharing",
        "flat_singleton_rate": "Unsupported local age-specific household formation rates are not applied; transparent flat baseline singleton share is used",
        "historical_window_years": "Number of latest usable complete historical years used for historical construction intensity",
        "baseline_profile": "Profile used as baseline conditional housing assumption",
        "baseline_demographic_scenario": "Requested baseline demographic scenario or auto preference",
        "baseline_stock_scenario": "Stock scenario used as baseline for opening stock and sensitivity reference",
        "construction_stock_scenario": "Stock scenario used in specified construction supply comparisons",
    }
    for key in sorted(MODEL_OPTION_KEYS | {"historical_window_years"}):
        value = config["base_options"].get(key, config["raw"].get(key))
        unit = (
            "boolean"
            if isinstance(value, bool)
            else "fraction"
            if key in FRACTION_OPTIONS
            else "value"
        )
        if (
            key
            in {
                "annual_stock_loss_rate",
                "census_vacancy_activation_share",
                "annual_conversion_rate",
                "market_reserve_per_occupied",
            }
            and value == 0
        ):
            status = "explicit_zero_assumption_not_observed"
        else:
            status = "explicit_modelling_assumption"
        assumption_rows.append(
            {
                "assumption_id": key,
                "value": value,
                "unit": unit,
                "status": status,
                "definition": assume_defs.get(key, key),
                "source_ids": [],
            }
        )
    for key in (
        "baseline_profile",
        "baseline_demographic_scenario",
        "baseline_stock_scenario",
        "construction_stock_scenario",
    ):
        assumption_rows.append(
            {
                "assumption_id": key,
                "value": config.get(key),
                "unit": "name",
                "status": "explicit_modelling_assumption",
                "definition": assume_defs.get(key, key),
                "source_ids": [],
            }
        )
    baseline["assumption_rows"] = assumption_rows

    # Analytical parameters (no execution paths, timestamps or offline flags).
    normalized_profiles = {
        name: {
            "overrides": item["overrides"],
            "effective_options": _combo_options(config, name, config["baseline_stock_scenario"]),
        }
        for name, item in sorted(config["profiles"].items())
    }
    normalized_stock = {
        name: {
            "overrides": item["overrides"],
            "effective_options": _combo_options(config, config["baseline_profile"], name),
        }
        for name, item in sorted(config["stock_scenarios"].items())
    }
    scenario_availability = {
        name: {"status": info.get("status", "available")}
        for name, info in sorted(demo_data["scenarios"].items())
    }
    for name, info in sorted(demo_data["unavailable_scenarios"].items()):
        scenario_availability[name] = {"status": info["status"], "reason": info["reason"]}
    params_identity = {
        "municipality": municipality,
        "opening_year": opening_year,
        "horizon_year": horizon,
        "requested_to": requested_to,
        "horizon_clipped": demo_data["horizon_clipped"],
        "dependencies": dependency_fingerprints,
        "source_hashes": source_hashes,
        "baseline_observed": {
            key: baseline.get(key)
            for key in (
                "dwellings_total",
                "dwellings_occupied",
                "dwellings_unoccupied",
                "households_total",
                "households_single_person",
                "household_members",
                "mean_household_size",
                "mean_residents_per_occupied_dwelling",
                "residents_in_dwellings",
                "population_2021",
            )
        },
        "baseline_statuses": baseline["statuses"],
        "baseline_reconciliation_problems": baseline["reconciliation_problems"],
        "anchor": {
            "private_share": anchor.private_share if anchor else None,
            "singleton_scale": anchor.singleton_scale if anchor else None,
            "flat_singleton_rate": anchor.flat_singleton_rate if anchor else None,
            "multi_person_size": anchor.multi_person_size if anchor else None,
            "households_per_occupied": anchor.households_per_occupied if anchor else None,
            "singleton_rate_method": "flat_baseline_singleton_share_no_verified_age_specific_rates",
        },
        "opening_stock_bridge": baseline["opening"],
        "historical_construction_intensity": baseline["historical_stats"],
        "base_model_options": config["base_options"],
        "normalized_assumptions": config["raw"],
        "profiles": normalized_profiles,
        "stock_scenarios": normalized_stock,
        "baseline_profile": config["baseline_profile"],
        "baseline_demographic_scenario_requested": config["baseline_demographic_scenario"],
        "preferred_demographic_scenario": preferred,
        "baseline_stock_scenario": config["baseline_stock_scenario"],
        "construction_stock_scenario": config["construction_stock_scenario"],
        "demographic_scenarios": scenario_availability,
        "construction_scenarios": config["construction_scenarios"],
        "sensitivity_definitions": config["sensitivities"],
        "turnover_assumptions": config["turnover_assumptions"],
        "population_targets": config["population_targets"],
        "definitions": {
            "model_methodology": "Litovel-extracted household anchor and dwelling-year accounting model; conditional scenarios",
            "household_anchor": "Census 2021 households, members, singleton households, occupied dwellings and population with flat singleton share because verified local age-specific household formation rates are unavailable",
            "opening_stock": "Census 2021 stock plus accepted completions and explicit boundary/other-net assumptions; reconstructed modelled baseline, not current observed stock",
            "additional_vs_gross": "Additional occupied dwelling requirement is distinct from gross new construction, which also covers losses, market reserve and reuse/conversion assumptions",
            "migration": "Demographic scenarios already include migration; aggregate turnover equivalents are illustrative and never additive; domestic/international split is not fabricated",
            "building_age": "Building age structure is contextual only; no demolition rate, technical condition, renovation need or remaining lifetime is inferred from building age",
            "construction_supply_semantics": "Fixed supply simulation maintains occupied, reusable and other-unoccupied stock; released occupied dwellings follow released_units_reusable_share (non-reusable releases go to other unoccupied, never available); conversions are gap-limited up to the same cap as dwelling_year; unused newly constructed units enter reusable newly built vacancies; unmet occupancy requirements remain explicit and never become occupied stock",
            "historical_intensity_basis": "Historical intensity sums published mid-year population exposure; projected required intensity divides required average annual construction by mean projected closing population; both denominators are labelled separately and are not identical exposure conventions",
            "census_universe_distinction": "Census total population and residents living in dwellings are distinct universes; mean residents per occupied dwelling is taken from its source and is not derived from total census population divided by occupied dwellings",
            "conditionality": "All scenario results are conditional requirements under explicit assumptions, not market demand, financially feasible construction or legally available capacity",
        },
    }
    digest, identity = _fingerprint(params_identity, dependency_fingerprints, source_hashes)
    destination = Path(out) / "results" / digest
    checkpoint_path = Path(out) / "checkpoint.json"
    execution = {
        "analytical_fingerprint": digest,
        "identity_contract": _identity_contract(),
        "invocation": {
            "query": query,
            "district": district,
            "runs_root": str(runs_root),
            "out": str(out),
            "demography_run": str(demography_run) if demography_run is not None else None,
            "housing_run": str(housing_run) if housing_run is not None else None,
            "to": requested_to,
            "assumptions": user_assumptions,
            "offline": bool(offline),
            "refresh": bool(refresh),
        },
        "dependency_resolution": resolution,
        "selected_paths": {
            "demography": str(selected["demography"]["path"]),
            "housing": str(selected["housing"]["path"]),
        },
        "dependency_artifacts": {
            kind: {
                "path": str(selected[kind]["path"]),
                "result_directory": selected[kind]["checkpoint"].get("result_directory"),
                "checkpoint_fingerprint": selected[kind]["fingerprint"],
                "execution_metadata_file": selected[kind]["execution_metadata_file"],
                "full_artifact_files": selected[kind]["artifact_files"],
                "analytical_files_contract": selected[kind]["analytical_files_contract"],
                "analytical_files_verified": selected[kind]["analytical_files"],
            }
            for kind in ("demography", "housing")
        },
        "source_normalization": "Dependency source manifests are normalized without download timestamps, resolved URLs or missing error strings.",
        "validation_failure_policy": "Terminal validation failure retains rejected evidence findings and emits checkpoint state validation_failed before raising.",
    }
    if checkpoint_path.is_file():
        old = _read_json(checkpoint_path)
        expected_analytical = set(ANALYTICAL_OUTPUT_FILES)
        analytical_files = old.get("analytical_files") or {}
        actual_files = (
            {path.name for path in destination.iterdir() if path.is_file()}
            if destination.is_dir()
            else set()
        )
        if (
            old.get("state") in ACCEPTED_HOUSING_STATES
            and old.get("validation_status") == old.get("state")
            and old.get("fingerprint") == digest
            and set(analytical_files) == expected_analytical
            and actual_files == expected_analytical | {EXECUTION_METADATA_FILE}
            and destination.is_dir()
            and (destination / "validation.json").is_file()
            and _read_json(destination / "validation.json").get("status") == old.get("state")
            and all(
                (destination / name).is_file() and sha256(destination / name) == expected
                for name, expected in analytical_files.items()
            )
        ):
            _write_json(destination / EXECUTION_METADATA_FILE, execution)
            files = {
                path.name: sha256(path) for path in sorted(destination.iterdir()) if path.is_file()
            }
            old["files"] = files
            old["artifact_fingerprint"] = _artifact_fingerprint(files)
            _write_json(checkpoint_path, old)
            return old, True
    if destination.is_dir():
        allowed = ANALYTICAL_OUTPUT_FILES | {EXECUTION_METADATA_FILE}
        for existing in destination.iterdir():
            if existing.is_file() and existing.name not in allowed:
                existing.unlink()
    destination.mkdir(parents=True, exist_ok=True)

    all_annual = []
    horizon_rows = []
    combo_failures = []
    stock_flow_checked = 0
    stock_flow_failed = 0
    if not core_failure and anchor is not None and preferred is not None:
        for dem_name in sorted(demo_data["scenarios"]):
            info = demo_data["scenarios"][dem_name]
            for profile_name in sorted(config["profiles"]):
                for stock_name in sorted(config["stock_scenarios"]):
                    scenario_id = f"{dem_name}|{profile_name}|{stock_name}"
                    options = _combo_options(config, profile_name, stock_name)
                    try:
                        _validate_model_options(
                            options, anchor=anchor, label=f"scenario {scenario_id}"
                        )
                        rows = _simulate_path(
                            code,
                            dem_name,
                            info,
                            profile_name,
                            options,
                            baseline["opening"],
                            anchor,
                            base_age,
                            rates,
                            opening_year,
                            horizon,
                        )
                        if not rows:
                            raise ValueError("empty scenario path")
                        running = {
                            "gross_new_construction": 0.0,
                            "reuse": 0.0,
                            "conversion_additions": 0.0,
                            "losses": 0.0,
                        }
                        for row in rows:
                            for field in running:
                                running[field] += row.get(field, 0.0)
                                if not isclose(
                                    row[f"cumulative_{field}"],
                                    running[field],
                                    rel_tol=0,
                                    abs_tol=1e-5,
                                ):
                                    raise ArithmeticError(f"cumulative {field} does not reconcile")
                            residual = row.get("total_stock_if_requirements_met")
                            check = (
                                row.get("opening_total_stock", 0.0)
                                + row.get("gross_new_construction", 0.0)
                                + row.get("conversion_additions", 0.0)
                                - row.get("losses", 0.0)
                                - residual
                            )
                            stock_flow_checked += 1
                            if abs(check) > 1e-5:
                                stock_flow_failed += 1
                                raise ArithmeticError("stock-flow identity failed")
                        enriched = [
                            _enrich_annual_row(
                                row,
                                scenario_id=scenario_id,
                                demographic_scenario=dem_name,
                                profile_name=profile_name,
                                stock_name=stock_name,
                                options=options,
                                opening_year=opening_year,
                                horizon=horizon,
                                baseline=baseline,
                                preferred=preferred,
                            )
                            for row in rows
                        ]
                        all_annual.extend(enriched)
                        hrow = _horizon_row(
                            enriched,
                            baseline=baseline,
                            historical_stats=baseline["historical_stats"],
                            preferred=preferred,
                            opening_year=opening_year,
                            horizon=horizon,
                        )
                        if hrow:
                            horizon_rows.append(hrow)
                    except (ValueError, ArithmeticError, KeyError) as error:
                        combo_failures.append(
                            {
                                "scenario_id": scenario_id,
                                "status": "rejected",
                                "reason": str(error),
                            }
                        )
        for item in combo_failures:
            issues.append(
                {
                    "check": "scenario_simulation_rejected",
                    "status": "rejected",
                    "scenario_id": item["scenario_id"],
                    "reason": item["reason"],
                }
            )
        for name, info in sorted(demo_data["unavailable_scenarios"].items()):
            issues.append(
                {
                    "check": "demographic_scenario_unavailable",
                    "status": info["status"],
                    "demographic_scenario": name,
                    "reason": info["reason"],
                }
            )
            basename = f"{name}|{config['baseline_profile']}|{config['baseline_stock_scenario']}"
            for year_value in range(opening_year + 1, horizon + 1):
                all_annual.append(
                    {
                        "municipality_code": code,
                        "scenario_id": basename,
                        "scenario": name,
                        "assumption": config["baseline_profile"],
                        "demographic_scenario": name,
                        "assumption_profile": config["baseline_profile"],
                        "stock_scenario": config["baseline_stock_scenario"],
                        "year": year_value,
                        "opening_year": opening_year,
                        "horizon_year": horizon,
                        "status": info["status"],
                        "reason": info["reason"],
                    }
                )
            horizon_rows.append(
                {
                    "municipality_code": code,
                    "scenario_id": basename,
                    "demographic_scenario": name,
                    "assumption_profile": config["baseline_profile"],
                    "stock_scenario": config["baseline_stock_scenario"],
                    "opening_year": opening_year,
                    "horizon_year": horizon,
                    "status": info["status"],
                    "reason": info["reason"],
                }
            )
        if not any(row.get("status") == "conditional_scenario" for row in all_annual):
            core_failure = True
            issues.append(
                {
                    "check": "no_usable_housing_demand_scenarios",
                    "status": "rejected",
                    "reason": "no combined scenario simulation passed validation",
                }
            )
    if stock_flow_failed:
        limitations.add("stock_flow_identity_failures_rejected")

    baseline["rows"] = sorted(
        baseline["rows"],
        key=lambda row: (
            row.get("section", ""),
            row.get("field", ""),
            str(row.get("reference_date", "")),
        ),
    )
    # Slice tables derived directly from annual scenarios.
    conditional_annual = [row for row in all_annual if row.get("status") == "conditional_scenario"]
    constant_population_rows = [
        row
        for row in conditional_annual
        if row.get("demographic_scenario") == "constant_population"
        and row.get("assumption_profile") == config["baseline_profile"]
        and row.get("stock_scenario") == config["baseline_stock_scenario"]
    ]
    if not constant_population_rows:
        constant_population_rows = [
            row
            for row in conditional_annual
            if row.get("demographic_scenario") == "constant_population"
            and row.get("assumption_profile") == config["baseline_profile"]
        ]
    occupancy_profile = (
        "constant_occupancy_density"
        if "constant_occupancy_density" in config["profiles"]
        else config["baseline_profile"]
    )
    constant_occupancy_rows = [
        row
        for row in conditional_annual
        if row.get("demographic_scenario") == preferred
        and row.get("assumption_profile") == occupancy_profile
        and row.get("stock_scenario") == config["baseline_stock_scenario"]
    ]
    for row in constant_occupancy_rows:
        row["households_per_population"] = (
            row.get("households") / row.get("population")
            if row.get("households") is not None and row.get("population")
            else None
        )
    construction_requirements_rows = [
        {
            "municipality_code": row.get("municipality_code"),
            "scenario_id": row.get("scenario_id"),
            "demographic_scenario": row.get("demographic_scenario"),
            "assumption_profile": row.get("assumption_profile"),
            "stock_scenario": row.get("stock_scenario"),
            "year": row.get("year"),
            "status": row.get("status"),
            "annual_additional_occupied_requirement": row.get(
                "annual_additional_occupied_requirement"
            ),
            "cumulative_additional_occupied_requirement": row.get(
                "cumulative_additional_occupied_requirement"
            ),
            "gross_new_construction": row.get("gross_new_construction"),
            "cumulative_gross_new_construction": row.get("cumulative_gross_new_construction"),
            "required_average_annual_construction_to_year": row.get(
                "required_average_annual_construction_to_year"
            ),
            "replacement_need_within_occupied_gap": row.get("replacement_need_within_occupied_gap"),
            "losses": row.get("losses"),
            "cumulative_losses": row.get("cumulative_losses"),
            "reuse": row.get("reuse"),
            "cumulative_reuse": row.get("cumulative_reuse"),
            "conversion_additions": row.get("conversion_additions"),
            "cumulative_conversion_additions": row.get("cumulative_conversion_additions"),
            "conditionality": row.get("conditionality"),
        }
        for row in conditional_annual
    ]
    housing_stock_rows = [dict(row) for row in conditional_annual]
    replacement_rows = [
        dict(row) for row in conditional_annual if row.get("demographic_scenario") == preferred
    ]
    historical_intensity_comparison = [
        {
            "municipality_code": row.get("municipality_code"),
            "scenario_id": row.get("scenario_id"),
            "demographic_scenario": row.get("demographic_scenario"),
            "assumption_profile": row.get("assumption_profile"),
            "stock_scenario": row.get("stock_scenario"),
            "horizon_year": row.get("horizon_year"),
            "status": row.get("status"),
            "required_average_annual_construction": row.get("required_average_annual_construction"),
            "required_average_annual_construction_per_1000_population": row.get(
                "required_average_annual_construction_per_1000_population"
            ),
            "historical_mean_annual_completions": row.get("historical_mean_annual_completions"),
            "historical_mean_intensity_per_1000": row.get("historical_mean_intensity_per_1000"),
            "required_gross_construction_vs_historical_annual_ratio": row.get(
                "required_gross_construction_vs_historical_annual_ratio"
            ),
            "required_intensity_vs_historical_ratio": row.get(
                "required_intensity_vs_historical_ratio"
            ),
            "required_minus_historical_average_annual_construction": row.get(
                "required_minus_historical_average_annual_construction"
            ),
            "required_minus_historical_intensity_per_1000": row.get(
                "required_minus_historical_intensity_per_1000"
            ),
            "historical_window_start": row.get("historical_window_start"),
            "historical_window_end": row.get("historical_window_end"),
            "historical_window_years": row.get("historical_window_years"),
            "historical_excluded_years": row.get("historical_excluded_years"),
            "historical_status": row.get("historical_status"),
            "conditionality": "conditional_requirement_vs_observed_history_not_forecast",
        }
        for row in horizon_rows
        if row.get("status") == "conditional_scenario"
    ]
    # Construction supply scenarios.
    construction_comparison = []
    construction_supply_annual = []
    if not core_failure and preferred is not None and anchor is not None:
        requirement_by_combo = defaultdict(dict)
        for row in conditional_annual:
            requirement_by_combo[
                (
                    row.get("demographic_scenario"),
                    row.get("assumption_profile"),
                    row.get("stock_scenario"),
                )
            ][row["year"]] = row
        preferred_info = demo_data["scenarios"][preferred]
        construction_stock_name = config["construction_stock_scenario"]
        for profile_name in sorted(config["profiles"]):
            options = _combo_options(config, profile_name, construction_stock_name)
            req_rows = requirement_by_combo.get(
                (preferred, profile_name, construction_stock_name), {}
            )
            comparison, annual = _construction_rows_for_combo(
                code,
                preferred,
                preferred_info,
                profile_name,
                options,
                construction_stock_name,
                options,
                baseline["opening"],
                anchor,
                base_age,
                rates,
                opening_year,
                horizon,
                config["construction_scenarios"],
                baseline["historical_stats"],
                req_rows,
            )
            construction_comparison.extend(comparison)
            construction_supply_annual.extend(annual)
        for name, spec in sorted(config["construction_scenarios"].items()):
            resolved = _construction_units_resolver(
                spec, baseline["historical_stats"], horizon - opening_year
            )
            if resolved["status"] != "available":
                issues.append(
                    {
                        "check": "construction_scenario_unavailable",
                        "status": "unavailable",
                        "construction_scenario": name,
                        "reason": resolved["reason"],
                    }
                )
                limitations.add(f"construction_scenario_unavailable:{name}")
    # Migration diagnostics and scenario comparison.
    migration_turnover = []
    migration_comparison = []
    if not core_failure and preferred is not None:
        migration_turnover = _turnover_rows(
            code,
            demo_data,
            opening_year,
            horizon,
            config["turnover_assumptions"],
            demography_reference,
        )
        migration_comparison = _migration_comparison_rows(
            all_annual,
            preferred,
            config["baseline_profile"],
            config["baseline_stock_scenario"],
            opening_year,
            horizon,
            demography_reference,
        )
    # User-defined population targets.
    target_rows = []
    if (
        not core_failure
        and preferred is not None
        and config["population_targets"]
        and anchor is not None
    ):
        target_rows = _population_target_rows(
            code,
            preferred,
            demo_data["scenarios"][preferred],
            config,
            baseline["opening"],
            anchor,
            base_age,
            rates,
            opening_year,
            horizon,
            demography_reference,
            baseline_source_ids,
        )
    # Sensitivities (independent conditional variants; not confidence intervals).
    sensitivity_rows = []
    sensitivity_definitions = []
    if not core_failure and preferred is not None and anchor is not None:
        base_profile_name = config["baseline_profile"]
        base_stock_name = config["baseline_stock_scenario"]
        base_options = _combo_options(config, base_profile_name, base_stock_name)
        base_rows_by_year = {
            row["year"]: row
            for row in conditional_annual
            if row.get("demographic_scenario") == preferred
            and row.get("assumption_profile") == base_profile_name
            and row.get("stock_scenario") == base_stock_name
        }
        preferred_info = demo_data["scenarios"][preferred]
        for dimension in sorted(config["sensitivities"]):
            for variant in config["sensitivities"][dimension]:
                label = variant["label"]
                kind = variant["kind"]
                parameter = ""
                parameter_value = None
                base_parameter_value = None
                overrides_dict = {}
                effective_options_json = ""
                definition_status = "available"
                note = ""
                variant_rows = []
                if kind == "model_options":
                    overrides = variant["overrides"]
                    options = {**base_options, **overrides}
                    parameter = ";".join(sorted(overrides))
                    parameter_value = json.dumps(
                        {key: overrides[key] for key in sorted(overrides)},
                        sort_keys=True,
                        ensure_ascii=False,
                    )
                    base_parameter_value = json.dumps(
                        {key: base_options.get(key) for key in sorted(overrides)},
                        sort_keys=True,
                        ensure_ascii=False,
                    )
                    overrides_dict = dict(overrides)
                    effective_options_json = json.dumps(options, sort_keys=True, ensure_ascii=False)
                    try:
                        _validate_model_options(
                            options, anchor=anchor, label=f"sensitivity {dimension}/{label}"
                        )
                        simulated = _simulate_path(
                            code,
                            preferred,
                            preferred_info,
                            base_profile_name,
                            options,
                            baseline["opening"],
                            anchor,
                            base_age,
                            rates,
                            opening_year,
                            horizon,
                        )
                    except (ValueError, ArithmeticError, KeyError) as error:
                        definition_status = "rejected"
                        note = str(error)
                        simulated = []
                        issues.append(
                            {
                                "check": "sensitivity_simulation_rejected",
                                "status": "rejected",
                                "sensitivity_dimension": dimension,
                                "sensitivity_label": label,
                                "reason": str(error),
                            }
                        )
                    for item in simulated:
                        enriched = _enrich_annual_row(
                            item,
                            scenario_id=f"{preferred}|sensitivity:{dimension}:{label}",
                            demographic_scenario=preferred,
                            profile_name=base_profile_name,
                            stock_name=base_stock_name,
                            options=options,
                            opening_year=opening_year,
                            horizon=horizon,
                            baseline=baseline,
                            preferred=preferred,
                        )
                        base = base_rows_by_year.get(item["year"], {})
                        variant_rows.append(
                            {
                                "sensitivity_dimension": dimension,
                                "sensitivity_label": label,
                                "kind": kind,
                                "municipality_code": code,
                                "demographic_scenario": preferred,
                                "assumption_profile": base_profile_name,
                                "stock_scenario": base_stock_name,
                                "year": item["year"],
                                "status": "conditional_scenario",
                                "parameter": parameter,
                                "parameter_value": parameter_value,
                                "base_parameter_value": base_parameter_value,
                                "input_overrides_json": json.dumps(
                                    overrides_dict, sort_keys=True, ensure_ascii=False
                                ),
                                "input_options_json": effective_options_json,
                                "population": item.get("population"),
                                "households": item.get("households"),
                                "occupied_dwellings": item.get("occupied_dwellings"),
                                "baseline_occupied_dwellings": base.get("occupied_dwellings"),
                                "occupied_dwellings_delta": (
                                    item.get("occupied_dwellings") - base.get("occupied_dwellings")
                                    if item.get("occupied_dwellings") is not None
                                    and base.get("occupied_dwellings") is not None
                                    else None
                                ),
                                "gross_new_construction": item.get("gross_new_construction"),
                                "cumulative_gross_new_construction": item.get(
                                    "cumulative_gross_new_construction"
                                ),
                                "baseline_cumulative_gross_new_construction": base.get(
                                    "cumulative_gross_new_construction"
                                ),
                                "cumulative_gross_new_construction_delta": (
                                    item.get("cumulative_gross_new_construction")
                                    - base.get("cumulative_gross_new_construction")
                                    if item.get("cumulative_gross_new_construction") is not None
                                    and base.get("cumulative_gross_new_construction") is not None
                                    else None
                                ),
                                "cumulative_losses": item.get("cumulative_losses"),
                                "baseline_cumulative_losses": base.get("cumulative_losses"),
                                "cumulative_losses_delta": (
                                    item.get("cumulative_losses") - base.get("cumulative_losses")
                                    if item.get("cumulative_losses") is not None
                                    and base.get("cumulative_losses") is not None
                                    else None
                                ),
                                "cumulative_reuse": item.get("cumulative_reuse"),
                                "opening_total_stock": item.get("opening_total_stock"),
                                "baseline_opening_total_stock": base.get("opening_total_stock"),
                                "total_stock_if_requirements_met": item.get(
                                    "total_stock_if_requirements_met"
                                ),
                                "baseline_total_stock_if_requirements_met": base.get(
                                    "total_stock_if_requirements_met"
                                ),
                                "total_stock_delta": (
                                    item.get("total_stock_if_requirements_met")
                                    - base.get("total_stock_if_requirements_met")
                                    if item.get("total_stock_if_requirements_met") is not None
                                    and base.get("total_stock_if_requirements_met") is not None
                                    else None
                                ),
                                "is_horizon": item["year"] == horizon,
                                "conditionality": "conditional_sensitivity_not_confidence_interval",
                            }
                        )
                else:
                    if kind == "construction_historical_factor":
                        factor = variant["historical_factor"]
                        resolved = _construction_units_resolver(
                            {"historical_factor": factor},
                            baseline["historical_stats"],
                            horizon - opening_year,
                        )
                        parameter = "historical_construction_factor"
                        parameter_value = factor
                        base_parameter_value = 1.0
                        overrides_dict = {"historical_factor": factor}
                        effective_options_json = json.dumps(
                            base_options, sort_keys=True, ensure_ascii=False
                        )
                        resolver = resolved["resolver"]
                        definition_status = resolved["status"]
                        note = resolved["reason"]
                    else:
                        units = variant["annual_units"]
                        resolved = _construction_units_resolver(
                            {"annual_units": units},
                            baseline["historical_stats"],
                            horizon - opening_year,
                        )
                        parameter = "annual_units"
                        parameter_value = units
                        base_parameter_value = None
                        overrides_dict = {"annual_units": units}
                        effective_options_json = json.dumps(
                            base_options, sort_keys=True, ensure_ascii=False
                        )
                        resolver = resolved["resolver"]
                        definition_status = resolved["status"]
                        note = resolved["reason"]
                    if resolver is None:
                        for year_value in range(opening_year + 1, horizon + 1):
                            base = base_rows_by_year.get(year_value, {})
                            variant_rows.append(
                                {
                                    "sensitivity_dimension": dimension,
                                    "sensitivity_label": label,
                                    "kind": kind,
                                    "municipality_code": code,
                                    "demographic_scenario": preferred,
                                    "assumption_profile": base_profile_name,
                                    "stock_scenario": base_stock_name,
                                    "year": year_value,
                                    "status": resolved["status"],
                                    "reason": resolved["reason"],
                                    "parameter": parameter,
                                    "parameter_value": parameter_value,
                                    "base_parameter_value": base_parameter_value,
                                    "input_overrides_json": json.dumps(
                                        overrides_dict, sort_keys=True, ensure_ascii=False
                                    ),
                                    "input_options_json": effective_options_json,
                                    "baseline_occupied_dwellings": base.get("occupied_dwellings"),
                                    "baseline_cumulative_gross_new_construction": base.get(
                                        "cumulative_gross_new_construction"
                                    ),
                                    "is_horizon": year_value == horizon,
                                    "conditionality": "conditional_sensitivity_not_confidence_interval",
                                }
                            )
                        issues.append(
                            {
                                "check": "sensitivity_scenario_unavailable",
                                "status": "unavailable",
                                "sensitivity_dimension": dimension,
                                "sensitivity_label": label,
                                "reason": resolved["reason"],
                            }
                        )
                        limitations.add(f"sensitivity_unavailable:{dimension}:{label}")
                    else:
                        try:
                            supply_rows = _simulate_construction_supply(
                                code,
                                preferred,
                                preferred_info,
                                base_profile_name,
                                base_options,
                                base_options,
                                baseline["opening"],
                                anchor,
                                base_age,
                                rates,
                                opening_year,
                                horizon,
                                resolver,
                            )
                            if not supply_rows:
                                raise ValueError("empty construction supply path")
                            for supply in supply_rows:
                                base = base_rows_by_year.get(supply["year"], {})
                                variant_rows.append(
                                    {
                                        "sensitivity_dimension": dimension,
                                        "sensitivity_label": label,
                                        "kind": kind,
                                        "municipality_code": code,
                                        "demographic_scenario": preferred,
                                        "assumption_profile": base_profile_name,
                                        "stock_scenario": base_stock_name,
                                        "year": supply["year"],
                                        "status": "conditional_scenario",
                                        "parameter": parameter,
                                        "parameter_value": parameter_value,
                                        "base_parameter_value": base_parameter_value,
                                        "input_overrides_json": json.dumps(
                                            overrides_dict, sort_keys=True, ensure_ascii=False
                                        ),
                                        "input_options_json": effective_options_json,
                                        "population": base.get("population"),
                                        "households": base.get("households"),
                                        "occupied_dwellings": base.get("occupied_dwellings"),
                                        "baseline_occupied_dwellings": base.get(
                                            "occupied_dwellings"
                                        ),
                                        "occupied_dwellings_delta": 0.0 if base else None,
                                        "gross_new_construction": base.get(
                                            "gross_new_construction"
                                        ),
                                        "cumulative_gross_new_construction": base.get(
                                            "cumulative_gross_new_construction"
                                        ),
                                        "baseline_cumulative_gross_new_construction": base.get(
                                            "cumulative_gross_new_construction"
                                        ),
                                        "cumulative_gross_new_construction_delta": None,
                                        "cumulative_losses": base.get("cumulative_losses"),
                                        "baseline_cumulative_losses": base.get("cumulative_losses"),
                                        "cumulative_reuse": base.get("cumulative_reuse"),
                                        "available_occupied_dwelling_capacity": supply.get(
                                            "available_occupied_dwelling_capacity"
                                        ),
                                        "housing_surplus_deficit_units": supply.get(
                                            "housing_surplus_deficit_units"
                                        ),
                                        "accommodated_population_capacity": supply.get(
                                            "accommodated_population_capacity"
                                        ),
                                        "population_capacity_surplus_deficit": supply.get(
                                            "population_capacity_surplus_deficit"
                                        ),
                                        "specified_cumulative_gross_new_construction": supply.get(
                                            "specified_cumulative_gross_new_construction"
                                        ),
                                        "constructed_dwellings_for_occupancy": supply.get(
                                            "constructed_dwellings_for_occupancy"
                                        ),
                                        "unmet_occupied_requirement_units": supply.get(
                                            "unmet_occupied_requirement_units"
                                        ),
                                        "occupied_dwellings_supported_at_close": supply.get(
                                            "occupied_dwellings_supported_at_close"
                                        ),
                                        "reusable_unoccupied_at_close": supply.get(
                                            "reusable_unoccupied_at_close"
                                        ),
                                        "other_unoccupied_at_close": supply.get(
                                            "other_unoccupied_at_close"
                                        ),
                                        "released_units_to_reusable": supply.get(
                                            "released_units_to_reusable"
                                        ),
                                        "released_units_to_other_unoccupied": supply.get(
                                            "released_units_to_other_unoccupied"
                                        ),
                                        "conversion_additions_for_occupancy": supply.get(
                                            "conversion_additions_for_occupancy"
                                        ),
                                        "construction_surplus_to_reusable_new_vacancies": supply.get(
                                            "construction_surplus_to_reusable_new_vacancies"
                                        ),
                                        "construction_supply_policy": supply.get(
                                            "construction_supply_policy"
                                        ),
                                        "historical_construction_factor": overrides_dict.get(
                                            "historical_factor"
                                        ),
                                        "is_horizon": supply["year"] == horizon,
                                        "conditionality": "conditional_sensitivity_not_confidence_interval",
                                    }
                                )
                        except (ValueError, ArithmeticError, KeyError) as error:
                            definition_status = "rejected"
                            note = str(error)
                            issues.append(
                                {
                                    "check": "sensitivity_simulation_rejected",
                                    "status": "rejected",
                                    "sensitivity_dimension": dimension,
                                    "sensitivity_label": label,
                                    "reason": str(error),
                                }
                            )
                sensitivity_rows.extend(variant_rows)
                sensitivity_definitions.append(
                    {
                        "sensitivity_dimension": dimension,
                        "sensitivity_label": label,
                        "kind": kind,
                        "parameter": parameter,
                        "parameter_value": parameter_value,
                        "base_parameter_value": base_parameter_value,
                        "overrides_json": json.dumps(
                            overrides_dict, sort_keys=True, ensure_ascii=False
                        ),
                        "effective_options_json": effective_options_json,
                        "status": definition_status,
                        "note": note
                        or "conditional sensitivity; not a statistical confidence interval",
                    }
                )
    # Scenario definitions export.
    scenario_definitions = []
    for name, item in sorted(config["profiles"].items()):
        for key, value in sorted(
            _combo_options(config, name, config["baseline_stock_scenario"]).items()
        ):
            if key in FACTOR_KEYS:
                scenario_definitions.append(
                    {
                        "kind": "profile_option",
                        "key": name,
                        "field": key,
                        "value": value,
                        "unit": "fraction" if key in FRACTION_OPTIONS else "factor/value",
                        "status": "conditional_assumption",
                        "description": "Household formation or occupancy-density assumption profile",
                    }
                )
    for name, item in sorted(config["stock_scenarios"].items()):
        for key in sorted(STOCK_OPTION_KEYS):
            scenario_definitions.append(
                {
                    "kind": "stock_scenario_option",
                    "key": name,
                    "field": key,
                    "value": _combo_options(config, config["baseline_profile"], name)[key],
                    "unit": "fraction" if key in FRACTION_OPTIONS else "value",
                    "status": "explicit_zero_assumption_not_observed"
                    if _combo_options(config, config["baseline_profile"], name)[key] == 0
                    and key
                    in {
                        "annual_stock_loss_rate",
                        "census_vacancy_activation_share",
                        "annual_conversion_rate",
                        "market_reserve_per_occupied",
                    }
                    else "conditional_assumption",
                    "description": "Replacement, conversion loss, occupancy activation or opening-stock assumption",
                }
            )
    for name in sorted(demo_data["scenarios"]):
        scenario_definitions.append(
            {
                "kind": "demographic_scenario",
                "key": name,
                "field": "status",
                "value": demo_data["scenarios"][name].get("status"),
                "unit": "status",
                "status": "available",
                "description": "Validated demographic scenario used in conditional housing demand",
            }
        )
    for name, info in sorted(demo_data["unavailable_scenarios"].items()):
        scenario_definitions.append(
            {
                "kind": "demographic_scenario",
                "key": name,
                "field": "status",
                "value": None,
                "unit": "status",
                "status": info["status"],
                "description": f"Unavailable or rejected demographic scenario: {info['reason']}",
            }
        )
    for name, spec in sorted(config["construction_scenarios"].items()):
        scenario_definitions.append(
            {
                "kind": "construction_scenario",
                "key": name,
                "field": "specification",
                "value": json.dumps(spec, sort_keys=True, ensure_ascii=False),
                "unit": "json",
                "status": "conditional_assumption",
                "description": "Specified gross new construction supply comparison scenario",
            }
        )
    for target in config["population_targets"]:
        scenario_definitions.append(
            {
                "kind": "population_target",
                "key": target["label"],
                "field": "population",
                "value": target["population"],
                "unit": "people",
                "status": "conditional_user_definition",
                "description": "User-defined population target scaled from reference age structure; not an independent demographic forecast",
            }
        )
    for combo_dem in sorted(demo_data["scenarios"]):
        for profile_name in sorted(config["profiles"]):
            for stock_name in sorted(config["stock_scenarios"]):
                scenario_definitions.append(
                    {
                        "kind": "scenario_combination",
                        "key": f"{combo_dem}|{profile_name}|{stock_name}",
                        "field": "effective_options_json",
                        "value": json.dumps(
                            _combo_options(config, profile_name, stock_name),
                            sort_keys=True,
                            ensure_ascii=False,
                        ),
                        "unit": "json",
                        "status": "conditional_scenario",
                        "description": "Complete effective model options for independent recomputation",
                    }
                )
    # Validation status.
    if core_failure:
        validation_status = "validation_failed"
    elif any(row.get("status") == "conditional_scenario" for row in horizon_rows):
        validation_status = "complete_with_limitations" if issues or limitations else "complete"
    else:
        validation_status = "validation_failed"
        core_failure = True
        issues.append(
            {
                "check": "no_usable_horizon_results",
                "status": "rejected",
                "reason": "no conditional horizon scenario was produced",
            }
        )
    if validation_status == "complete_with_limitations" and not issues and not limitations:
        issues.append(
            {
                "check": "conditional_model_not_observed_forecast",
                "status": "limited",
                "reason": "scenario results are conditional model outputs, not observations or forecasts",
            }
        )
    all_source_ids = (
        set(housing_manifest)
        | set(demography_manifest)
        | {
            demography_reference,
            housing_reference,
        }
    )
    evidence_findings = _build_evidence_findings(
        code=code,
        baseline=baseline,
        horizon_rows=horizon_rows,
        construction_rows=construction_comparison,
        migration_rows=migration_comparison,
        target_rows=target_rows,
        sensitivity_rows=sensitivity_rows,
        scenario_definitions=scenario_definitions,
        demography_reference=demography_reference,
        housing_reference=housing_reference,
        baseline_source_ids=baseline_source_ids,
        validation_status=validation_status,
    )
    unresolved = sorted(
        {
            source_id
            for finding in evidence_findings
            for source_id in (finding.get("source_ids") or [])
            if source_id not in all_source_ids
        }
    )
    if unresolved:
        issues.append(
            {
                "check": "evidence_source_reference_unresolved",
                "status": "rejected",
                "source_ids": unresolved,
            }
        )
        validation_status = "validation_failed"
        for finding in evidence_findings:
            finding["numeric_status"] = finding.get("status")
            finding["status"] = "rejected"
            finding["value"] = None
    baseline_status = (
        "usable_reconstructed_baseline"
        if baseline["core_usable"] and not core_failure
        else "validation_failed_or_unavailable"
    )
    validation = {
        "status": validation_status,
        "municipality": municipality,
        "issues": issues,
        "limitations": sorted(set(DEFAULT_LIMITATIONS) | limitations),
        "dependency_validation": {
            "demography_fingerprint": selected["demography"]["fingerprint"],
            "demography_state": selected["demography"]["state"],
            "housing_fingerprint": selected["housing"]["fingerprint"],
            "housing_state": selected["housing"]["state"],
            "dependency_references": [demography_reference, housing_reference],
            "source_reference_check": {
                "unresolved_source_ids": unresolved,
                "checked_findings": len(evidence_findings),
            },
        },
        "baseline": {
            "status": baseline_status,
            "reconciliation_problems": baseline["reconciliation_problems"],
            "opening_stock_bridge_status": "modelled" if baseline["opening"] else "unavailable",
            "opening_stock_bridge_breaks": {
                "territorial_break_years": (baseline.get("opening_bridge") or {}).get(
                    "territorial_break_years", []
                ),
                "method_break_years": (baseline.get("opening_bridge") or {}).get(
                    "method_break_years", []
                ),
                "limited_completion_years": (baseline.get("opening_bridge") or {}).get(
                    "limited_completion_years", []
                ),
                "bounds": baseline.get("opening_bridge_bounds"),
            },
            "historical_coverage": baseline["historical_stats"],
            "historical_intensity_status": baseline["historical_stats"].get(
                "intensity_status", baseline["historical_stats"]["status"]
            ),
            "building_age_context_status": "available"
            if baseline["building_age_structure"]
            else "unavailable",
            "population_reference_check": population_reference_check,
            "cross_domain_population_reconciliation": cross_domain_population,
            "units": {
                "population": "persons",
                "households": "households",
                "dwellings": "dwellings",
                "household_size": "members per household",
                "residents_per_occupied_dwelling": "persons per occupied dwelling",
            },
        },
        "scenario_coverage": {
            "demographic_scenarios_available": sorted(demo_data["scenarios"].keys()),
            "demographic_scenarios_unavailable_or_rejected": sorted(
                demo_data["unavailable_scenarios"].keys()
            ),
            "preferred_demographic_scenario": preferred,
            "combined_scenarios_simulated": len(
                {row.get("scenario_id") for row in conditional_annual}
            ),
            "combined_scenarios_rejected": combo_failures,
            "annual_rows": len(all_annual),
        },
        "stock_flow_identities": {
            "checked_rows": stock_flow_checked,
            "failed_rows": stock_flow_failed,
            "tolerance": 1e-5,
            "status": "passed" if stock_flow_failed == 0 else "failed",
        },
        "parameter_validation": {
            "status": "passed",
            "flat_singleton_rate_only": True,
            "age_specific_household_rates_applied": False,
            "zero_replacement_and_activation_are_explicit_assumptions": True,
            "confidence_intervals_claimed": False,
        },
        "execution_contract": {
            "analytical_fingerprint_separate_from_execution_metadata": True,
            "offline_reproduction_supported": True,
            "checkpoint_inventory_exact": True,
        },
        "publication_approval": "pending",
        "web_publication": "not_implemented",
    }
    evidence = {
        "municipality": municipality,
        "status": validation_status,
        "findings": evidence_findings,
        "definitions": params_identity["definitions"],
        "consumption_contract": {
            "authoritative_statuses": ["validated", "validated_with_limitations"],
            "conditional_scenario_rule": (
                "Conditional scenario findings describe model outputs under explicit assumptions; "
                "they are not observed statistics, market demand, financially feasible construction, "
                "legal development capacity, or statistical confidence intervals."
            ),
            "rule": (
                "Ignore rejected and unavailable findings. Never treat unoccupied dwellings as "
                "automatically available; never infer demolition, condition or lifetime from building age; "
                "never add migration turnover equivalents to housing requirements already containing migration."
            ),
        },
        "assumptions": [
            "Census 2021 observations are reference-date stock, not current-year measurements.",
            "Opening current stock is a reconstructed modelled baseline from Census 2021 plus accepted completions and explicit bridge assumptions.",
            "Local verified age-specific household formation rates are unavailable; a flat baseline singleton share is combined with explicit formation/occupancy assumptions.",
            "Households, occupied dwellings and residents are modelled distinctly; one household is not assumed to equal one dwelling.",
            "Zero replacement and zero activation are explicit assumptions, not observed facts.",
            "Demographic scenarios already incorporate migration; turnover equivalents are illustrative and never additive.",
            "Construction scenarios do not generate population or migration; accommodation capacity is conditional.",
            "Building age structure is contextual only and is not a replacement forecast.",
            "Sensitivity contrasts are conditional assumption variations, not statistical confidence intervals.",
        ],
        "limitations": sorted(
            set(DEFAULT_LIMITATIONS)
            | limitations
            | {"demographic_scenario_age_preserving_construction_assumption"}
        ),
    }
    normalized_sources = {
        "municipality": municipality,
        "dependencies": {
            "demography": {
                "fingerprint": selected["demography"]["fingerprint"],
                "state": selected["demography"]["state"],
                "validation_status": selected["demography"]["validation_status"],
                "analytical_files": selected["demography"]["analytical_files"],
                "analytical_files_contract": selected["demography"]["analytical_files_contract"],
                "sources": demography_manifest,
            },
            "housing": {
                "fingerprint": selected["housing"]["fingerprint"],
                "state": selected["housing"]["state"],
                "validation_status": selected["housing"]["validation_status"],
                "analytical_files": selected["housing"]["analytical_files"],
                "analytical_files_contract": selected["housing"]["analytical_files_contract"],
                "sources": housing_manifest,
            },
        },
        "dependency_references": [demography_reference, housing_reference],
        "source_hashes": source_hashes,
        "normalization": "No download timestamps, resolved URLs or transient acquisition errors are included in analytical sources.json.",
    }
    # Write all analytical outputs.
    _write_csv(
        destination / "baseline_stock.csv", baseline["rows"], REQUIRED_FIELDS["baseline_stock.csv"]
    )
    _write_csv(
        destination / "baseline_assumptions.csv",
        baseline["assumption_rows"],
        REQUIRED_FIELDS["baseline_assumptions.csv"],
    )
    _write_csv(
        destination / "household_structure.csv",
        baseline["household_structure"],
        REQUIRED_FIELDS["household_structure.csv"],
    )
    _write_csv(
        destination / "building_age_structure.csv",
        baseline["building_age_structure"],
        REQUIRED_FIELDS["building_age_structure.csv"],
    )
    _write_csv(
        destination / "historical_construction_intensity.csv",
        baseline["historical_construction_rows"],
        REQUIRED_FIELDS["historical_construction_intensity.csv"],
    )
    _write_csv(
        destination / "demand_scenarios_annual.csv",
        all_annual,
        REQUIRED_FIELDS["demand_scenarios_annual.csv"],
    )
    _write_csv(
        destination / "constant_population_baseline.csv",
        constant_population_rows,
        REQUIRED_FIELDS["constant_population_baseline.csv"],
    )
    _write_csv(
        destination / "constant_occupancy_density_baseline.csv",
        constant_occupancy_rows,
        REQUIRED_FIELDS["constant_occupancy_density_baseline.csv"],
    )
    _write_csv(
        destination / "construction_requirements.csv",
        construction_requirements_rows,
        REQUIRED_FIELDS["construction_requirements.csv"],
    )
    _write_csv(
        destination / "housing_stock_development.csv",
        housing_stock_rows,
        REQUIRED_FIELDS["housing_stock_development.csv"],
    )
    _write_csv(
        destination / "replacement_activation_scenarios.csv",
        replacement_rows,
        REQUIRED_FIELDS["replacement_activation_scenarios.csv"],
    )
    _write_csv(
        destination / "construction_comparison.csv",
        construction_comparison,
        REQUIRED_FIELDS["construction_comparison.csv"],
    )
    _write_csv(
        destination / "construction_supply_annual.csv",
        construction_supply_annual,
        REQUIRED_FIELDS["construction_supply_annual.csv"],
    )
    _write_csv(
        destination / "migration_turnover.csv",
        migration_turnover,
        REQUIRED_FIELDS["migration_turnover.csv"],
    )
    _write_csv(
        destination / "migration_scenario_comparison.csv",
        migration_comparison,
        REQUIRED_FIELDS["migration_scenario_comparison.csv"],
    )
    _write_csv(
        destination / "population_target_scenarios.csv",
        target_rows,
        REQUIRED_FIELDS["population_target_scenarios.csv"],
    )
    _write_csv(
        destination / "sensitivity.csv", sensitivity_rows, REQUIRED_FIELDS["sensitivity.csv"]
    )
    _write_csv(
        destination / "sensitivity_definitions.csv",
        sensitivity_definitions,
        REQUIRED_FIELDS["sensitivity_definitions.csv"],
    )
    _write_csv(
        destination / "scenario_definitions.csv",
        scenario_definitions,
        REQUIRED_FIELDS["scenario_definitions.csv"],
    )
    _write_csv(
        destination / "horizon_summary.csv", horizon_rows, REQUIRED_FIELDS["horizon_summary.csv"]
    )
    _write_csv(
        destination / "historical_intensity_comparison.csv",
        historical_intensity_comparison,
        REQUIRED_FIELDS["historical_intensity_comparison.csv"],
    )
    _write_report(
        destination,
        municipality,
        validation,
        baseline,
        config,
        params_identity,
        horizon_rows,
        construction_comparison,
        migration_comparison,
        sensitivity_rows,
        sensitivity_definitions,
        target_rows,
        selected,
        preferred,
    )
    _write_json(destination / "evidence.json", evidence)
    _write_json(destination / "validation.json", validation)
    _write_json(destination / "parameters.json", params_identity)
    _write_json(destination / "sources.json", normalized_sources)
    _write_json(destination / "run_identity.json", identity)
    _write_json(destination / EXECUTION_METADATA_FILE, execution)
    expected_analytical = set(ANALYTICAL_OUTPUT_FILES)
    files = {path.name: sha256(path) for path in sorted(destination.iterdir()) if path.is_file()}
    if set(files) != expected_analytical | {EXECUTION_METADATA_FILE}:
        raise ValueError(
            f"Housing demand output inventory mismatch: {sorted(set(files) ^ (expected_analytical | {EXECUTION_METADATA_FILE}))}"
        )
    checkpoint = {
        "state": validation_status,
        "fingerprint": digest,
        "validation_status": validation_status,
        "analytical_fingerprint": digest,
        "artifact_fingerprint": _artifact_fingerprint(files),
        "result_directory": f"results/{digest}",
        "analytical_files": {name: files[name] for name in sorted(expected_analytical)},
        "execution_metadata_file": EXECUTION_METADATA_FILE,
        "identity_contract": _identity_contract(),
        "files": files,
    }
    _write_json(checkpoint_path, checkpoint)
    if validation_status == "validation_failed":
        raise ValueError(
            "Housing demand validation failed: see validation.json and rejected evidence findings"
        )
    return checkpoint, False


def _fmt(value, decimals=0):
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return f"{value:,.{decimals}f}".replace(",", " ").replace(".", ",")
    return str(value)


def _md_table(columns, rows):
    result = [
        "| " + " | ".join(columns) + " |",
        "| " + " | ".join(["---"] * len(columns)) + " |",
    ]
    for row in rows:
        result.append("| " + " | ".join(str(value).replace("|", "\\|") for value in row) + " |")
    return result


def _write_report(
    destination,
    municipality,
    validation,
    baseline,
    config,
    params_identity,
    horizon_rows,
    construction_rows,
    migration_rows,
    sensitivity_rows,
    sensitivity_definitions,
    target_rows,
    selected,
    preferred,
):
    lines = [
        f"# Podmíněná potřeba bydlení a bytového rozvoje – {municipality['name']} ({municipality['code']})",
        "",
        f"Stav validace: `{validation['status']}`. Výchozí rok prognózy: "
        f"{params_identity['opening_year']}; horizont: {params_identity['horizon_year']}. "
        "Sčítací referenční data jsou k 2021-03-26.",
        "",
        "## Rozsah, podmíněnost a výklad",
        "",
        "Tento výstup je podmíněná modelová analýza potřeb bydlení. Není to pozorovaná "
        "statistika budoucí populace ani prognóza trhu. Nezahrnuje poptávku po bydlení "
        "na trhu, cenovou dostupnost, ceny nemovitostí, finanční proveditelnost, územní "
        "kapacitu, dostupnost pozemků ani webovou publikaci.",
        "",
        "- **Pozorované statistiky:** sčítací údaje 2021 a historické dokončené byty jsou "
        "odděleny a nesou své zdroje a stavy.",
        "- **Rekonstruovaný výchozí stav:** fyzický bytový fond k výchozímu roku je "
        "modelovaný z census 2021, přijatých dokončení a explicitních předpokladů; není "
        "to aktuální pozorované měření. Demolice, konverze a změny užívání nejsou "
        "ověřené roční pozorování.",
        "- **Podmíněné scénáře:** počty domácností, obydlených bytů a hrubé výstavby "
        "závisí na zvoleném demografickém scénáři a explicitních předpokladech o velikosti "
        "domácností, sdílení bytů, uvolňování neobydlených bytů, ztrátách fondu a rezervě.",
        "- **Nepodporované závěry:** stáří domů je pouze kontext, nikoli technický stav, "
        "potřeba rekonstrukce, demolice nebo zbývající životnost. Statisticky neobydlené "
        "byty nejsou automaticky dostupné bydlení. Výstavba sama nevytváří migraci nebo "
        "populační růst.",
        "",
        "## Výchozí pozorované sčítací ukazatele (2021)",
        "",
        "Domácnosti, obydlené byty a obyvatelé jsou oddělené statistické jednotky; jedna "
        "domácnost není ztotožněna s jedním bytem.",
        "",
    ]
    baseline_by_field = {row["field"]: row for row in baseline["rows"]}
    obs_rows = []
    for label, field, unit in [
        ("Populace 2021", "census_population_2021", "osoby"),
        ("Domácnosti celkem", "census_households_total", "domácnosti"),
        ("Jednočlenné domácnosti", "census_households_single_person", "domácnosti"),
        ("Členové domácností", "census_household_members", "osoby"),
        ("Obyvatelé v bytech", "census_residents_in_dwellings", "osoby"),
        ("Byty celkem", "census_dwellings_total", "byty"),
        ("Obydlené byty", "census_dwellings_occupied", "byty"),
        ("Obvykle neobydlené byty", "census_dwellings_unoccupied", "byty"),
        (
            "Obyvatelé na obydlený byt (průměr)",
            "census_mean_residents_per_occupied_dwelling",
            "osoby/byt",
        ),
        ("Průměrná velikost domácnosti", "census_mean_household_size", "členové/domácnost"),
        ("Domácností na obydlený byt", "census_households_per_occupied_dwelling", "domácnosti/byt"),
    ]:
        row = baseline_by_field.get(field, {})
        obs_rows.append(
            (
                label,
                _fmt(row.get("value"), 2),
                unit,
                row.get("status", "unavailable"),
                ", ".join(row.get("source_ids") or []),
            )
        )
    lines += _md_table(("Ukazatel", "Hodnota", "Jednotka", "Stav", "Zdroje"), obs_rows)
    lines += [
        "",
        "Poznámka k jednotkám: celková populace sčítání a obyvatelé bydlící v bytech jsou "
        "odlišné univerzy; průměr obyvatel na obydlený byt je převzat ze svého zdroje a není "
        "odvozován z celkové populace dělené počtem obydlených bytů.",
    ]
    lines += [
        "",
        "## Rekonstruovaný výchozí bytový fond a předpoklady",
        "",
        f"Výchozí rok modelu je {params_identity['opening_year']}. Fyzický fond je "
        "rekonstruovaný model: census 2021 celkový fond + přijatá dokončení od sčítání "
        "+ explicitní podíl dokončení roku 2021 po datu sčítání + explicitní roční "
        "ostatná změna fondu před výchozím rokem. Tato rekonstrukce nenahrazuje "
        "neexistující pozorování demolic, konverzí nebo změn užívání.",
        "",
    ]
    open_rows = []
    for label, field, unit, dec in [
        ("Census 2021 – byty celkem", "census_stock", "byty", 0),
        ("Census 2021 – obvykle neobydlené", "census_vacancies", "byty", 0),
        ("Dokončení 2022–výchozí rok", "entire_calendar_additions", "byty", 0),
        ("Dokončení 2021 (hranice sčítání)", "boundary_year_completions", "byty", 0),
        (
            "Rekonstruovaný fyzický fond k výchozímu roku",
            "opening_modelled_physical_stock",
            "byty",
            1,
        ),
        ("Modelová potřeba obydlených bytů", "opening_modelled_occupied_dwellings", "byty", 1),
        ("Modelové domácnosti", "opening_modelled_households", "domácnosti", 1),
        ("Uvolnitelné neobydlené byty", "opening_reusable_vacancies", "byty", 1),
        ("Ostatní neobydlené byty (nedostupné)", "opening_other_unoccupied", "byty", 1),
    ]:
        if field in {
            "census_stock",
            "census_vacancies",
            "entire_calendar_additions",
            "boundary_year_completions",
        }:
            open_rows.append((label, _fmt((baseline.get("opening") or {}).get(field), dec), unit))
        elif field in baseline_by_field:
            open_rows.append((label, _fmt(baseline_by_field[field].get("value"), dec), unit))
    lines += _md_table(("Položka", "Hodnota", "Jednotka"), open_rows)
    bridge_breaks = baseline.get("opening_bridge") or {}
    bounds = baseline.get("opening_bridge_bounds") or {}
    if bridge_breaks.get("territorial_break_years") or bridge_breaks.get("method_break_years"):
        lines += [
            "",
            "Výchozí fond překračuje územní nebo metodické zlomy. Nejde o bezvýhradně "
            "harmonizovaný součet: referenční hodnota zahrnuje přijatá dokončení ve všech "
            "letech mostu, spodní podmíněná mez vylučuje dokončení v letech zlomu. "
            "Není to pozorovaný interval ani interval spolehlivosti.",
            "",
        ]
        lines += _md_table(
            ("Položka mostu", "Hodnota"),
            [
                (
                    "Územní zlomy v mostu",
                    ", ".join(map(str, bridge_breaks.get("territorial_break_years", []))) or "—",
                ),
                (
                    "Metodické zlomy v mostu",
                    ", ".join(map(str, bridge_breaks.get("method_break_years", []))) or "—",
                ),
                (
                    "Limitovaná dokončení v mostu",
                    ", ".join(map(str, bridge_breaks.get("limited_completion_years", []))) or "—",
                ),
                (
                    "Referenční fyzický fond",
                    _fmt(bounds.get("reference_including_accepted_break_year_completions"), 1),
                ),
                (
                    "Podmíněná spodní mez bez dokončení v letech zlomu",
                    _fmt(bounds.get("lower_excluding_break_year_completions"), 1),
                ),
                ("Rozdíl podmíněných mezí", _fmt(bounds.get("difference"), 1)),
            ],
        )
    lines += [
        "",
        "Hlavní explicitní předpoklady (nuly jsou výslovně předpoklady, ne pozorování):",
        "",
    ]
    assump_rows = []
    for row in baseline.get("assumption_rows", []):
        if row["assumption_id"] in {
            "opening_2021_completions_fraction",
            "opening_net_other_per_year",
            "census_vacancy_activation_share",
            "annual_stock_loss_rate",
            "annual_conversion_rate",
            "released_units_reusable_share",
            "market_reserve_per_occupied",
            "flat_singleton_rate",
        }:
            assump_rows.append(
                (
                    row["assumption_id"],
                    _fmt(row.get("value"), 3),
                    row.get("unit", ""),
                    row.get("status", ""),
                    row.get("definition", ""),
                )
            )
    lines += _md_table(("Předpoklad", "Hodnota", "Jednotka", "Stav", "Definice"), assump_rows)
    lines += [
        "",
        "## Struktura domácností (census 2021)",
        "",
    ]
    structure_rows = [
        (
            row.get("household_type_code"),
            row.get("household_type"),
            _fmt(row.get("households")),
            _fmt(row.get("share_pct"), 2),
            row.get("status"),
        )
        for row in baseline.get("household_structure", [])
    ]
    lines += _md_table(("Kód", "Typ domácnosti", "Domácnosti", "Podíl (%)", "Stav"), structure_rows)
    lines += [
        "",
        "## Stáří budov – kontext sčítání 2021 (nikoli prognóza náhrad)",
        "",
        "Struktura stáří domů je uvedena pouze jako kontext. Z věku domu není odvozena "
        "technická kondice, potřeba rekonstrukce, míra demolic ani zbývající životnost.",
        "",
    ]
    age_rows_table = []
    for row in baseline.get("building_age_structure", []):
        if row.get("period_code") == "mean":
            age_rows_table.append(
                (
                    "průměr",
                    _fmt(row.get("mean_house_age_years"), 2) + " let",
                    "—",
                    row.get("status"),
                )
            )
        else:
            age_rows_table.append(
                (
                    row.get("period_label"),
                    _fmt(row.get("occupied_houses")),
                    _fmt(row.get("share_pct"), 2),
                    row.get("status"),
                )
            )
    lines += _md_table(("Období / ukazatel", "Domy", "Podíl (%)", "Stav"), age_rows_table)
    lines += [
        "",
        "## Historická intenzita výstavby",
        "",
    ]
    hist = baseline["historical_stats"]
    lines += [
        f"- Použité roky (souvislé okno): {', '.join(map(str, hist.get('years_used', []))) or 'žádné'} "
        f"(okno {hist.get('window_start')}–{hist.get('window_end')}; "
        f"{hist.get('years', 0)} let; spojité={hist.get('window_contiguous', True)}).",
        f"- Roky mimo použité okno nebo vyloučené: {', '.join(map(str, hist.get('excluded_years', []))) or 'žádné'} "
        "(mimo zvolené okno, metodické zlomy, chybějící nebo odmítnutá pozorování; rok 2025 BVZ/RÚIAN je oddělen).",
        f"- Územní zlomy v okně: {', '.join(map(str, hist.get('territorial_break_years', []))) or 'žádné'}; "
        f"metodické zlomy: {', '.join(map(str, hist.get('method_break_years', []))) or 'žádné'}.",
        f"- Roky s nedostupným/odmítnutým populačním jmenovatelem: "
        f"{', '.join(map(str, hist.get('exposure_unavailable_years', []))) or 'žádné'}.",
        f"- Průměrné roční dokončené byty (absolutní ukazatel nezávislý na jmenovateli): "
        f"{_fmt(hist.get('mean_annual_completions'), 2)} (stav `{hist.get('completion_status', hist.get('status'))}`); "
        f"intenzita: {_fmt(hist.get('mean_intensity_per_1000'), 2)} bytů na 1 000 obyvatel ročně "
        f"(stav `{hist.get('intensity_status', 'unavailable')}`).",
        "- Historická intenzita používá součet publikované populace jako expozici; "
        "požadovaná průměrná intenzita scénářů používá průměr projekčního koncového stavu "
        "populace. Absolutní poměr roční výstavby a poměr intenzit jsou uvedeny odděleně.",
        "",
    ]
    historical_years_rows = [
        (
            row.get("year"),
            _fmt(row.get("completed_dwellings")),
            _fmt(row.get("population_exposure")),
            _fmt(row.get("dwellings_per_1000"), 2),
            row.get("completion_status"),
            row.get("population_exposure_status"),
            row.get("included_in_historical_completion_window"),
            row.get("included_in_historical_intensity"),
            row.get("historical_exclusion_reason") or "—",
            row.get("historical_intensity_exclusion_reason") or "—",
        )
        for row in baseline.get("historical_construction_rows", [])
    ]
    lines += _md_table(
        (
            "Rok",
            "Dokončené byty",
            "Expozice",
            "Na 1 000",
            "Stav dokončení",
            "Stav expozice",
            "V okně dokončení",
            "V historické intenzitě",
            "Důvod vyloučení",
            "Důvod vyloučení expozice",
        ),
        historical_years_rows,
    )
    lines += [
        "",
        "## Podmíněné scénáře podle demografických scénářů (základní profil a fond)",
        "",
    ]
    demog_rows = [
        (
            row.get("demographic_scenario"),
            row.get("assumption_profile"),
            row.get("stock_scenario"),
            _fmt(row.get("horizon_population")),
            _fmt(row.get("households_change")),
            _fmt(row.get("horizon_occupied_dwellings")),
            _fmt(row.get("additional_occupied_requirement")),
            _fmt(row.get("cumulative_gross_new_construction")),
            _fmt(row.get("required_average_annual_construction_per_1000_population"), 2),
            row.get("status"),
        )
        for row in horizon_rows
        if row.get("demographic_scenario") != "constant_population"
        and row.get("assumption_profile") == config["baseline_profile"]
        and row.get("stock_scenario") == config["baseline_stock_scenario"]
        and row.get("status") == "conditional_scenario"
    ]
    lines += _md_table(
        (
            "Demografie",
            "Profil",
            "Fond",
            "Populace na horizontu",
            "Změna domácností",
            "Obydlené byty",
            "Dodatečná potřeba obydlených bytů",
            "Kumulativní hrubá výstavba",
            "Průměrná intenzita /1 000",
            "Stav",
        ),
        demog_rows,
    )
    lines += [
        "",
        "## Ostatní profily domácností a hustoty obydlenosti (preferovaný demografický scénář)",
        "",
    ]
    profile_rows_table = [
        (
            row.get("assumption_profile"),
            row.get("stock_scenario"),
            _fmt(row.get("horizon_population")),
            _fmt(row.get("horizon_households")),
            _fmt(row.get("horizon_occupied_dwellings")),
            _fmt(row.get("additional_occupied_requirement")),
            _fmt(row.get("cumulative_gross_new_construction")),
            _fmt(row.get("required_average_annual_construction_per_1000_population"), 2),
            row.get("status"),
        )
        for row in horizon_rows
        if row.get("demographic_scenario") == preferred
        and row.get("stock_scenario") == config["baseline_stock_scenario"]
        and row.get("status") == "conditional_scenario"
    ]
    lines += _md_table(
        (
            "Profil",
            "Fond",
            "Populace",
            "Domácnosti",
            "Obydlené byty",
            "Dodatečná potřeba",
            "Kumulativní hrubá výstavba",
            "Intenzita /1 000",
            "Stav",
        ),
        profile_rows_table,
    )
    lines += [
        "",
        "## Ztráty fondu, náhradová výstavba a aktivace neobydlených bytů",
        "",
        "Scénáře fondu mění výslovně zadané předpoklady ztrát a aktivace. Aktivace "
        "představuje pouze zvolený podíl sčítacích neobydlených bytů, nikoli důkaz jejich "
        "skutečné dostupnosti.",
        "",
    ]
    stock_rows_table = [
        (
            row.get("stock_scenario"),
            _fmt(row.get("cumulative_losses")),
            _fmt(row.get("cumulative_reuse")),
            _fmt(row.get("cumulative_conversion_additions")),
            _fmt(row.get("cumulative_gross_new_construction")),
            _fmt(row.get("horizon_total_stock_if_requirements_met")),
            row.get("status"),
        )
        for row in horizon_rows
        if row.get("demographic_scenario") == preferred
        and row.get("assumption_profile") == config["baseline_profile"]
        and row.get("status") == "conditional_scenario"
    ]
    lines += _md_table(
        (
            "Fondový scénář",
            "Kumulativní ztráty",
            "Kumulativní opětovné využití",
            "Konverze",
            "Kumulativní hrubá výstavba",
            "Celkový fond na horizontu",
            "Stav",
        ),
        stock_rows_table,
    )
    lines += [
        "",
        "## Srovnání se zadanými scénáři výstavby a kapacitou ubytování",
        "",
        "Kapacita ubytování je podmíněná kapacita daného fyzického fondu při stejných "
        "předpokladech domácností; nejde o predikci migrace ani o zaručený populační vývoj. "
        "Výstavba sama nemění demografickou trajektorii. Simulace zadané výstavby udržuje "
        "odděleně obydlené, znovu použitelné a ostatní neobydlené byty: uvolněné obydlené byty "
        "se dělí podle `released_units_reusable_share` (část do ostatních neobydlených není "
        "považována za dostupnou), konverze jsou omezeny mezerou poptávky stejně jako v "
        "požadavkovém modelu a nesplněný požadavek zůstává explicitně vykázán.",
        "",
    ]
    construction_table = [
        (
            row.get("construction_scenario"),
            row.get("assumption_profile"),
            row.get("status"),
            _fmt(row.get("required_cumulative_gross_new_construction")),
            _fmt(row.get("specified_cumulative_gross_new_construction")),
            _fmt(row.get("construction_surplus_deficit_units")),
            _fmt(row.get("housing_surplus_deficit_units")),
            _fmt(row.get("accommodated_population_capacity_horizon")),
            _fmt(row.get("required_population_horizon")),
        )
        for row in construction_rows
    ]
    lines += _md_table(
        (
            "Scénář výstavby",
            "Profil",
            "Stav",
            "Požadovaná kumulativní výstavba",
            "Zadaná kumulativní výstavba",
            "Převis/nedostatek výstavby",
            "Převis/nedostatek obydlených bytů",
            "Kapacita populace",
            "Požadovaná populace",
        ),
        construction_table,
    )
    lines += [
        "",
        "## Migrace a dopravní/výměnná diagnostika",
        "",
        "Demografické scénáře již zahrnují migraci. Následující přepočty jsou pouze "
        "ilustrativní podmíněné ekvivalenty odchodů a příchodů; nejsou přičítány k "
        "požadavkům na byty a nevytvářejí domácí/mezinárodní rozdělení, protože zdroj "
        "obsahuje pouze souhrnné toky.",
        "",
    ]
    if migration_rows:
        migration_table = [
            (
                row.get("demographic_scenario"),
                row.get("year"),
                row.get("status"),
                _fmt(row.get("population")),
                _fmt(row.get("population_difference_vs_reference")),
                _fmt(row.get("occupied_dwellings")),
                _fmt(row.get("additional_occupied_dwellings_vs_reference")),
                _fmt(row.get("net_migration")),
                row.get("reason") or "",
            )
            for row in migration_rows
            if row.get("demographic_scenario") != "constant_population"
            and row.get("year") == params_identity["horizon_year"]
        ]
        lines += _md_table(
            (
                "Demografie",
                "Rok",
                "Stav",
                "Populace",
                "Rozdíl populace vs ref.",
                "Obydlené byty",
                "Dodatečné obydlené byty vs ref.",
                "Čistá migrace",
                "Poznámka",
            ),
            migration_table,
        )
    else:
        lines.append("Migrační srovnání není k dispozici.")
    lines += [
        "",
        "## Populační cíle zadané uživatelem",
        "",
    ]
    if target_rows:
        target_table = [
            (
                row.get("target_label"),
                _fmt(row.get("target_population")),
                row.get("year"),
                row.get("status"),
                _fmt(row.get("population")),
                _fmt(row.get("households")),
                _fmt(row.get("occupied_dwellings")),
                _fmt(row.get("cumulative_gross_new_construction")),
            )
            for row in target_rows
            if row.get("is_horizon")
        ]
        lines += _md_table(
            (
                "Cíl",
                "Cílová populace",
                "Rok",
                "Stav",
                "Modelová populace",
                "Domácnosti",
                "Obydlené byty",
                "Kumulativní hrubá výstavba",
            ),
            target_table,
        )
    else:
        lines.append("Nebyly zadány žádné populační cíle.")
    lines += [
        "",
        "## Citlivostní analýza (podmíněné rozdíly, nikoli intervaly spolehlivosti)",
        "",
    ]
    if sensitivity_definitions:
        sens_table = [
            (
                item.get("sensitivity_dimension"),
                item.get("sensitivity_label"),
                item.get("parameter"),
                item.get("parameter_value"),
                item.get("base_parameter_value"),
                item.get("status"),
            )
            for item in sensitivity_definitions
        ]
        lines += _md_table(
            ("Dimenze", "Varianta", "Parametr", "Hodnota", "Základní hodnota", "Stav"),
            sens_table,
        )
        lines.append("")
        horizon_sens = [
            row
            for row in sensitivity_rows
            if row.get("is_horizon") and row.get("status") == "conditional_scenario"
        ]
        if horizon_sens:
            lines += _md_table(
                (
                    "Dimenze",
                    "Varianta",
                    "Rok",
                    "Změna obydlených bytů",
                    "Změna kumulativní hrubé výstavby",
                    "Změna kumulativních ztrát",
                    "Změna celkového fondu",
                    "Kapacita populace",
                    "Stav",
                ),
                [
                    (
                        row.get("sensitivity_dimension"),
                        row.get("sensitivity_label"),
                        row.get("year"),
                        _fmt(row.get("occupied_dwellings_delta")),
                        _fmt(row.get("cumulative_gross_new_construction_delta")),
                        _fmt(row.get("cumulative_losses_delta")),
                        _fmt(row.get("total_stock_delta")),
                        _fmt(row.get("accommodated_population_capacity")),
                        row.get("status"),
                    )
                    for row in horizon_sens
                ],
            )
    lines += [
        "",
        "## Omezení, vyloučené scénáře a diagnostika",
        "",
        f"- Stav validace: `{validation['status']}`; počet validačních záznamů: "
        f"{len(validation.get('issues') or [])}.",
        f"- Dostupné demografické scénáře: {', '.join(sorted(params_identity['demographic_scenarios'].keys()))}.",
        f"- Vyloučené nebo nedostupné demografické scénáře: "
        f"{', '.join(sorted(v for v, info in params_identity['demographic_scenarios'].items() if info.get('status') not in {'available', 'available_constant_population_baseline'})) or 'žádné'}.",
        f"- Výchozí demografický scénář: `{preferred}`. Kontrola bilančních identit fondu: "
        f"{validation['stock_flow_identities']['status']} "
        f"({validation['stock_flow_identities']['checked_rows']} řádků).",
    ]
    issue_counts = {}
    for issue in validation.get("issues", []):
        key = issue.get("check")
        issue_counts[key] = issue_counts.get(key, 0) + 1
    for check, count in sorted(issue_counts.items()):
        lines.append(f"- `{check}`: {count}×")
    for limitation in validation.get("limitations", []):
        lines.append(f"- Omezení: `{limitation}`.")
    lines += [
        "- Nejsou aplikovány neověřené věkově specifické míry tvorby domácností.",
        "- Neobydlené byty nejsou automaticky považovány za dostupné bydlení.",
        "- Stáří budov neurčuje technický stav, potřebu rekonstrukce, demolice ani životnost.",
        "- Kondicionální požadavky nejsou poptávkou trhu, finančně proveditelnou výstavbou ani právně dostupnou kapacitou území.",
        "- Výstup neobsahuje územní kapacitu, hodnocení rozvojových ploch, dostupnost pozemků, dostupnost bydlení, ceny nemovitostí ani webovou publikaci.",
    ]
    (destination / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
