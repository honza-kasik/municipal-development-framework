"""Domains that answer for themselves, and the direction of imports between the layers."""

import ast
import importlib
from pathlib import Path

import pytest

from municipal_framework import dependencies, run_store
from municipal_framework.domains import DOMAINS, capacity_comparison
from municipal_framework.domains.base import Domain, Request
from municipal_framework.domains.demand_assumptions import assumptions_match
from municipal_framework.domains.demography_runs import HISTORY_FILES
from municipal_framework.domains.fiscal import rows_at_horizon
from municipal_framework.domains.observed_years import history_coverage, observation_window

PACKAGE = Path(dependencies.__file__).parent
SHARED = ("run_values.py", "run_candidates.py", "evidence_policy.py")
REQUIRED = ("period", "scope", "calculate", "highlights")


def _imports(path):
    """Package modules imported when the module is loaded."""
    found = set()
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.ImportFrom) and node.module == "municipal_framework":
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module.startswith("municipal_framework."):
            found.add(node.module.split(".")[1])
    return found


@pytest.mark.parametrize("kind", DOMAINS)
def test_domain_answers_every_question(kind, tmp_path):
    domain = DOMAINS[kind]
    assert domain.kind == kind and dependencies.DOMAIN_CONTRACTS[kind] is domain.contract
    missing = [name for name in REQUIRED if getattr(type(domain), name) is getattr(Domain, name)]
    assert missing == []
    outputs = getattr(domain.workflow, "ANALYTICAL_OUTPUT_FILES", None)
    if kind != "demography":  # Its output files depend on whether it has a projection.
        assert domain.distinct_files <= set(outputs or domain.workflow.REQUIRED_OUTPUT_FILES)
    (tmp_path / "annual.csv").write_text("year,budget_stage\n", encoding="utf-8")
    assert dependencies.detect_domain(tmp_path, domain.distinct_files) == kind


def test_imports_go_one_way():
    compositions = {path.stem for path in PACKAGE.glob("composition*")}
    above = {"dependencies", "domains", *compositions}
    for name in SHARED:
        assert not _imports(PACKAGE / name) & above, name
    calculations = {domain.workflow_module for domain in DOMAINS.values()}
    for path in (PACKAGE / "domains").glob("*.py"):
        assert not _imports(path) & {"dependencies", *compositions, *calculations}, path.name


def test_no_step_of_the_composition_imports_the_whole():
    for path in PACKAGE.glob("composition_*.py"):
        assert "composition" not in _imports(path), path.name


def test_a_scenario_without_the_target_year_is_named():
    data = {"horizon": [{"scenario": "low", "last_year": "2030"}], "scenarios": ["low", "high"]}
    [high, low] = rows_at_horizon(data, {"first_fiscal_year": 2026}, 2030)
    assert low == data["horizon"][0]
    assert high["status"] == "unavailable" and "cumulative_revenue_czk" not in high


def _demand_scope(folder, last_year, target, statuses, failed=()):
    """The scope of a run with one row a year for each scenario and its status."""
    columns = "demographic_scenario,assumption_profile,stock_scenario,scenario_id,status"
    rows = [
        f"{name},reference,reference,{name}|reference|reference,{status}"
        for name, status in statuses.items()
    ]
    annual = [f"{row},{year}" for row in rows for year in range(2026, last_year + 1)]
    for name, header, lines in (
        ("demand_scenarios_annual.csv", f"{columns},year", annual),
        (
            "horizon_summary.csv",
            f"{columns},horizon_year,opening_year",
            [f"{row},{last_year},2025" for row in rows],
        ),
    ):
        (folder / name).write_text("\n".join([header, *lines]), encoding="utf-8")
    rejected = [{"scenario_id": name} for name in failed]
    candidate = {
        "result_dir": folder,
        "horizon_year": last_year,
        "parameters": {},
        "validation": {"scenario_coverage": {"combined_scenarios_rejected": rejected}},
    }
    request = Request({}, {"demography": {"end_year": last_year}}, target)
    return DOMAINS["housing-demand"].scope(candidate, request)


@pytest.mark.parametrize("last_year", [2030, 2040])
def test_every_missing_demand_scenario_is_reported(tmp_path, last_year):
    calculated = {"low": "conditional_scenario", "high": "conditional_scenario"}
    scope = _demand_scope(tmp_path, last_year, 2030, calculated)
    assert scope.issues == [] and "unavailable_fields" not in scope.actual
    refused = {**calculated, "high": "rejected"}
    # A scenario that failed has no rows; another profile is not part of the main result.
    failed = ["middle|reference|reference", "middle|other|reference"]
    scope = _demand_scope(tmp_path, last_year, 2030, refused, failed)
    assert scope.issues == ["missing_or_unavailable_requested_housing_demand_endpoints"]
    missing = ["high|reference|reference", "middle|reference|reference"]
    assert scope.actual["unavailable_fields"] == {"housing_demand_scenarios": missing}


def test_runs_with_other_inputs_or_settings_have_their_own_directory(tmp_path):
    base = tmp_path / "housing-demand"
    base.mkdir()
    (base / "checkpoint.json").write_text("{}", encoding="utf-8")

    def directory(fingerprint="a", **settings):
        selected = {name: {"fingerprint": fingerprint} for name in ("demography", "housing")}
        request = Request({}, selected, 2030)
        return DOMAINS["housing-demand"].output_directory(request, tmp_path, **settings)

    assert directory(assumptions={"loss": 1}) == directory(assumptions={"loss": 1})
    others = {directory(), directory("b"), directory(assumptions={"loss": 1})}
    assert len(others) == 3 and base not in others


def test_fiscal_run_must_come_from_the_selected_runs():
    selected = {
        name: {"fingerprint": name, "opening_year": 2025, "end_year": 2040}
        for name in ("demography", "finance", "rud")
    }
    candidate = {
        "first_fiscal_year": 2026,
        "last_fiscal_year": 2040,
        "parameters": {"dependencies": {name: {"fingerprint": name} for name in selected}},
    }
    fiscal = DOMAINS["fiscal"]
    assert fiscal.mismatches(candidate, Request({}, selected, 2035)) == []
    assert len(fiscal.mismatches({**candidate, "last_fiscal_year": 2030},
                                 Request({}, selected, 2035))) == 1
    selected["rud"] = {"fingerprint": "other"}
    (reason,) = fiscal.mismatches(candidate, Request({}, selected, 2035))
    assert "rud" in reason


def test_requested_years_come_from_the_caller_then_the_run_then_the_default():
    window = observation_window({"first": 2015, "through": None}, (2012, 2024), (2010, 2025))
    assert window == {"first": 2015, "through": 2024, "basis": "explicit_composition_options"}
    window = observation_window({}, (2012, 2024), (2010, 2025))
    assert (window["first"], window["basis"]) == (2012, "selected_run_declared_request")
    window = observation_window({}, (None, None), (2010, 2025))
    assert (window["through"], window["basis"]) == (2025, "domain_default_window")


def test_missing_years_differ_from_years_that_cannot_have_data():
    coverage = history_coverage({"first": 2022, "through": 2025}, [2024, 2025, 2026], 2023, {2025})
    assert coverage["unsupported_requested_years"] == [2022]
    assert coverage["omitted_requested_years"] == [2023]
    assert coverage["partially_covered_years"] == [2025]
    assert coverage["extra_actual_years"] == [2026]


def test_budget_table_alone_does_not_make_a_finance_run(tmp_path):
    names = DOMAINS["finance"].distinct_files
    (tmp_path / "annual.csv").write_text("year,population\n", encoding="utf-8")
    assert dependencies.detect_domain(tmp_path, names) is None


@pytest.mark.parametrize(("kind", "header"), [("fiscal", b"year"), ("finance", b"budget_stage")])
def test_damaged_table_does_not_stop_the_search_for_runs(kind, header, tmp_path):
    domain = DOMAINS[kind]
    names = {"annual.csv", "parameters.json", "validation.json", *domain.distinct_files}
    (tmp_path / "annual.csv").write_bytes(b"\xff\xfe" + header + b"\n")
    assert dependencies.detect_domain(tmp_path, names) == kind
    (tmp_path / "annual.csv").unlink()
    assert dependencies.detect_domain(tmp_path, names) == (None if kind == "finance" else kind)


def test_population_history_is_recognised_by_its_table(tmp_path):
    table = tmp_path / "annual.csv"
    for header, kind in {"year,population": "demography", "year,rate": None, "": None}.items():
        table.write_text(header, encoding="utf-8")
        assert dependencies.detect_domain(tmp_path, HISTORY_FILES) == kind
    table.unlink()
    assert dependencies.detect_domain(tmp_path, HISTORY_FILES) is None


@pytest.mark.parametrize("requested_to", [None, 2040])
def test_scenarios_need_a_population_projection(requested_to):
    demography = DOMAINS["demography"]
    history = {"projection_available": False, "opening_year": 2024, "end_year": None}
    request = Request({"closure": ["demography", "fiscal"]}, {}, requested_to)
    assert "history-only" in demography.mismatches(history, request)[0]
    # Without a target year the projection cannot be calculated either.
    assert bool(demography.obstacle(request)) == (requested_to is None)
    alone = Request({"closure": ["demography"]}, {}, None)
    assert demography.mismatches(history, alone) == [] and demography.obstacle(alone) is None


def test_run_fits_only_the_requested_assumptions():
    parameters = {
        "normalized_assumptions": {"loss": {"rate": 1, "from": 2026}},
        "population_targets": [{"label": "target_1", "population": 100}],
    }
    asked = {"loss": {"rate": 1}, "population_targets": [100]}
    assert assumptions_match(parameters, {"assumptions": asked})
    assert not assumptions_match(parameters, {"assumptions": {**asked, "loss": {"rate": 2}}})
    # Targets that nobody asked for make another run.
    assert not assumptions_match(parameters, {})


def test_territory_says_how_the_run_differs_from_the_request(tmp_path):
    spatial = DOMAINS["spatial"]
    asked = {"snapshot": "2026-01-01", "grid_size_m": 200}
    options = {**asked, "requested_spatial_settings": {"grid_size_m": 200}}
    request = Request(options, {})
    run = {
        "result_dir": tmp_path,
        "validation_status": "complete",
        "snapshot": "2025-01-01",
        "parameters": {
            "settings": {"grid_size_m": 100},
            "source_state": {"parcels": {"status": "rejected"}},
        },
    }
    assert spatial.scope(run, request).every_issue() == [
        "requested_spatial_setting_differs:grid_size_m",
        "requested_spatial_snapshot_differs",
        "spatial_sources_unavailable_or_rejected",
    ]
    assert len(spatial.mismatches(run, request)) == 2
    same = {**run, "snapshot": "2026-01-01", "parameters": {"settings": {"grid_size_m": 200}}}
    assert spatial.scope(same, request).every_issue() == spatial.mismatches(same, request) == []


def _loaded_files(name):
    """Package files that the module loads directly."""
    for node in ast.parse((PACKAGE / name).read_text(encoding="utf-8")).body:
        if isinstance(node, ast.ImportFrom) and node.module.startswith("municipal_framework"):
            base = PACKAGE.joinpath(*node.module.split(".")[1:])
            modules = [base, *(base / alias.name for alias in node.names)]
            files = [path.with_suffix(".py") for path in modules]
            if base != PACKAGE:
                files.append(base / "__init__.py")
            yield from (path.relative_to(PACKAGE).as_posix() for path in files if path.is_file())


def test_run_identity_covers_the_code_that_checks_its_input_runs():
    seen, waiting = set(), {"dependencies.py"}
    while waiting:
        name = waiting.pop()
        seen.add(name)
        waiting |= set(_loaded_files(name)) - seen
    assert {"domains/__init__.py", "domains/spatial_runs.py"} <= seen
    assert seen <= set(run_store.code_hashes("dependencies.py"))


def test_plan_used_for_another_request_says_what_differs(tmp_path):
    planning = DOMAINS["spatial-planning"]
    entry = {"role": "plan_data", "sha256": "a", "suffix": ".gpkg"}
    asked = {"planning_as_of": "2026-06-01", "requested_local_inputs": [entry]}
    request = Request(asked, {"spatial": {"fingerprint": "new"}})
    run = {
        "result_dir": tmp_path,
        "validation_status": "complete",
        "as_of": "2026-01-01",
        "upstream_spatial_fingerprint": "old",
        "local_inputs": [{**entry, "sha256": "b"}],
        "planning_summary": {"status": "observed", "effective_plan_area_count": "2"},
    }
    scope = planning.scope(run, request)
    assert scope.every_issue() == [
        "planning_as_of_differs_from_requested",
        "requested_planning_adapter_identity_differs",
    ]
    assert scope.dependency_minimum["status"] == "not_satisfied"
    assert len(planning.mismatches(run, request)) == 3
    same = {**run, "as_of": "2026-06-01", "upstream_spatial_fingerprint": "new"}
    same["local_inputs"] = [entry, {**entry, "role": "constraint_data"}]
    assert planning.scope(same, request).every_issue() == planning.mismatches(same, request) == []


def _comparison_row(**changes):
    return {
        "capacity_scenario_id": "central",
        "demand_scenario_id": "recent|reference|reference",
        "demand_opening_year": "2025",
        "demand_horizon_year": "2035",
        "comparison_status": "conditional_demand_comparison",
        "demand_units": "dwellings",
        "annual_slice_status": "validated_annual_slice",
        "remaining_overlap_years": "8",
        **changes,
    }


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({}, None),
        ({"demand_horizon_year": "2040"}, capacity_comparison.BEYOND_TARGET_YEAR),
        ({"demand_scenario_id": "recent|other|reference"}, "demand_scenario_id_mismatch"),
        ({"demand_units": "people"}, "comparison_demand_units_incompatible"),
        ({"remaining_overlap_years": "11"}, "remaining_overlap_exceeds_horizon_span"),
    ],
)
def test_comparison_with_demand_needs_the_same_demand_and_years(changes, reason):
    context = {
        "available": True,
        "reason": None,
        "effective_horizon": 2035,
        "opening_year": 2025,
        "profile": "reference",
        "stock_scenario": "reference",
    }
    assert capacity_comparison.refusal(context, _comparison_row(**changes)) == reason


def test_capacity_from_another_plan_does_not_fit(tmp_path):
    capacity = DOMAINS["spatial-capacity"]
    recorded = {"spatial_8a": "s", "spatial_planning": {"analytical_fingerprint": "old"}}
    candidate = {
        "result_dir": tmp_path,
        "parameters": {"dependencies": recorded},
        "planning_as_of": "2026-01-01",
    }
    plan = {"fingerprint": "new", "as_of": "2026-01-01"}
    selected = {"spatial": {"fingerprint": "s"}, "spatial-planning": plan}
    (reason,) = capacity.mismatches(candidate, Request({}, selected))
    assert "spatial-planning dependency fingerprint 'old' differs" in reason
    plan["fingerprint"] = "old"
    assert not capacity.mismatches(candidate, Request({}, selected))


@pytest.mark.parametrize(
    "name",
    sorted(
        path.stem for path in PACKAGE.glob("*.py")
        if "def _code_hashes(" in path.read_text(encoding="utf-8")
    ),
)
def test_a_change_of_the_status_rules_starts_a_new_run(name):
    module = importlib.import_module(f"municipal_framework.{name}")
    assert {"status_rules.py", "domain_statuses.py"} <= set(module._code_hashes())
