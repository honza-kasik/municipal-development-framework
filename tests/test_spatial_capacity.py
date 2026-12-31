# ruff: noqa: E501
import csv
import hashlib
import json
from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import box

from municipal_framework import (
    housing_demand,
    housing_summary,
    run_store,
    spatial_capacity,
    spatial_capacity_workflow,
    spatial_planning,
)
from municipal_framework.domains import local_inputs
from tests import test_spatial_planning as spf
from tests.test_regulation_review import _write_text_pdf

CODE = "503444"
NAME = "Litovel"


def _box(x1, y1, x2, y2):
    return box(spf.OFFSET_X + x1, spf.OFFSET_Y + y1, spf.OFFSET_X + x2, spf.OFFSET_Y + y2)


def _read_csv(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def _constraint_frame(
    geometry=None,
    *,
    constraint_id="F1",
    family="flood",
    layer_id="local_flood_q100",
    layer_name="Lokální záplavové území",
    legal_status="legally_binding",
    coverage_semantics="local_adapter_verified_complete_layer",
):
    return gpd.GeoDataFrame(
        [
            {
                "constraint_id": constraint_id,
                "constraint_family": family,
                "constraint_layer_id": layer_id,
                "constraint_layer_name": layer_name,
                "legal_status": legal_status,
                "legal_basis": "test basis",
                "coverage_semantics": coverage_semantics,
                "coverage_scope": "complete test municipality layer",
                "source_reference": "test-source",
                "source_reference_date": "2026-01-15",
                "geometry": geometry if geometry is not None else _box(0, 0, 1000, 1000),
            }
        ],
        geometry="geometry",
        crs="EPSG:5514",
    )


def _plan_row(area_id, **overrides):
    row = spf._plan_row(
        area_id=area_id,
        geometry=_box(0, 0, 100, 100),
        plan_id="P1",
        plan_name="Územní plán Test",
        plan_status="effective",
        effective_date="2024-01-01",
        area_type="development",
        functional_use="smíšené obytné",
        residential_eligible="yes",
    )
    row.update(overrides)
    return row


def _regulation(plan_id, area_id, **overrides):
    row = {
        "plan_id": plan_id,
        "area_id": area_id,
        "regulation_id": f"R-{plan_id}-{area_id}",
        "regulation_name": "Plochy smíšené obytné všeobecné (SU)",
        "regulation_type": "functional_land_use_conditions",
        "regulation_text": "Přípustné využití: bydlení. Podmínky prostorového uspořádání se stanovují. Pro plochu je vyžadována plánovací smlouva a územní studie.",
        "regulation_reference": "OOP test oddíl VI",
        "page_reference": "PDF s. 25",
        "residential_eligible": "yes",
        "effective_date": "2024-01-01",
    }
    row.update(overrides)
    return row


def _run_planning(case, monkeypatch, plan_rows, regulations, constraints=None):
    frame = gpd.GeoDataFrame(plan_rows, geometry="geometry", crs="EPSG:5514")
    if constraints is None:
        constraints = [_constraint_frame()]
    checkpoint, _ = spf._run_custom_planning(
        case,
        monkeypatch,
        plan_frame=frame,
        regulations=regulations,
        constraint_frames=constraints,
    )
    return checkpoint


def _capacity_run(case, *, demand_run=None, assumptions=None, out=None):
    return spatial_capacity_workflow.run(
        NAME,
        runs_root=case,
        out=out or (case / "capacity"),
        spatial_run=case / "spatial",
        planning_run=case / "custom-planning",
        housing_demand_run=demand_run,
        assumptions=assumptions,
        offline=True,
    )


def test_citation_review_gates_only_affected_capacity_and_replays_decisions(tmp_path, monkeypatch):
    pdf = tmp_path / "plan.pdf"
    _write_text_pdf(pdf)
    pin = hashlib.sha256(pdf.read_bytes()).hexdigest()
    url = "https://example.test/plan.pdf"
    area_ids = ("A1", "A2", "A3")
    plans = [
        _plan_row(
            area_id, geometry=_box(index * 130, 0, index * 130 + 100, 100),
            regulation_pdf_sha256=pin, regulation_pdf_url=url,
        )
        for index, area_id in enumerate(area_ids)
    ]
    assertions = [
        {
            "area_id": area_id, "regulation_id": "R1", "claim": "maximum_coverage",
            "value": "30", "unit": "%", "page_reference": 1, "citation": "Area A: 30 %",
            "capacity_dependency": dependency, "question": "How does the rule affect the estimate?",
        }
        for area_id, dependency in zip(
            area_ids, ("required", "conditional_without_input", "context_only"), strict=True
        )
    ]
    config = {
        "regulations": [_regulation("P1", area_id) for area_id in area_ids],
        "citation_review": {
            "plan_id": "P1", "effective_date": "2024-01-01", "pdf": pdf.name,
            "pdf_sha256": pin, "source_url": url, "decisions": "decisions.json",
            "assertions": assertions,
        },
    }

    def run():
        planning = _run_planning(tmp_path, monkeypatch, plans, config)
        checkpoint, reused = _capacity_run(tmp_path)
        assert not reused
        directory = tmp_path / "capacity" / checkpoint["result_directory"]
        rows = {
            row["area_id"]: row for row in _read_csv(directory / "area_capacity.csv")
            if row["capacity_scenario_id"] == "central"
        }
        validation = json.loads((directory / "validation.json").read_text())
        return planning, checkpoint, rows, validation["regulation_review"]

    planning, capacity, rows, review = run()
    assert rows["A1"]["capacity_status"] == "unavailable_required_regulation_review"
    assert rows["A1"]["conditional_gross_capacity_dwellings"] == ""
    assert "without_unresolved_regulation_input" in rows["A2"]["capacity_status"]
    assert float(rows["A2"]["conditional_gross_capacity_dwellings"]) > 0
    assert "without_unresolved_regulation_input" not in rows["A3"]["capacity_status"]
    assert {item["area_id"] for item in review["expert_review_queue"]} == {"A1", "A2"}
    assert all(item["page_url"] == "https://example.test/plan.pdf#page=1"
               for item in review["expert_review_queue"])
    assert _capacity_run(tmp_path)[1]
    original_inputs = local_inputs.requested(
        None, tmp_path / "custom_regulations.json", None
    )
    first = next(item for item in review["expert_review_queue"] if item["area_id"] == "A1")
    (tmp_path / "decisions.json").write_text(json.dumps({"decisions": [{
        "review_id": first["review_id"],
        "disposition": "context_only",
        "reviewer": "Planning specialist",
        "reviewed_on": "2026-12-16",
        "reason": "The requirement is contextual for this model.",
    }]}))
    changed_inputs = local_inputs.requested(
        None, tmp_path / "custom_regulations.json", None
    )
    assert local_inputs.differences(original_inputs, changed_inputs)
    assert local_inputs.differences(changed_inputs, original_inputs)
    new_planning, new_capacity, rows, review = run()
    assert new_planning["analytical_fingerprint"] != planning["analytical_fingerprint"]
    assert new_capacity["analytical_fingerprint"] != capacity["analytical_fingerprint"]
    assert float(rows["A1"]["conditional_gross_capacity_dwellings"]) > 0
    assert [item["area_id"] for item in review["expert_review_queue"]] == ["A2"]

    pdf.write_bytes(pdf.read_bytes() + b"\n% altered\n")
    _, _, rows, review = run()
    assert rows["A1"]["capacity_status"] == "unavailable_required_regulation_review"
    assert all(item["decision"] is None for item in review["assertions"])
    assert all(item["citation_status"] == "pdf_checksum_mismatch" for item in review["assertions"])
    assert not review["expert_review_queue"]
    assert {item["area_id"] for item in review["source_input_queue"]} == {"A1", "A2"}
    # Even a correct self-declared hash of these foreign bytes is insufficient.
    config["citation_review"]["pdf_sha256"] = hashlib.sha256(pdf.read_bytes()).hexdigest()
    _, _, rows, review = run()
    assert rows["A1"]["conditional_gross_capacity_dwellings"] == ""
    assert {item["citation_status"] for item in review["assertions"]} == {"unverified_plan_document"}
    config["citation_review"]["effective_date"] = "2023-01-01"
    _, _, rows, review = run()
    assert rows["A1"]["conditional_gross_capacity_dwellings"] == ""
    assert {item["scope_status"] for item in review["source_input_queue"]} == {"plan_version_mismatch"}
    assert float(rows["A3"]["conditional_gross_capacity_dwellings"]) > 0

    config["citation_review"]["effective_date"] = "2024-01-01"
    config["citation_review"]["assertions"][0]["capacity_dependency"] = "typo"
    _, _, rows, review = run()
    assert rows["A1"]["conditional_gross_capacity_dwellings"] == ""
    assert float(rows["A3"]["conditional_gross_capacity_dwellings"]) > 0
    a1, = [item for item in review["source_input_queue"] if item["area_id"] == "A1"]
    assert a1["citation_status"] == "invalid_review_configuration"


def test_unreadable_citation_page_withholds_only_affected_capacity(tmp_path, monkeypatch):
    pdf = tmp_path / "plan.pdf"
    _write_text_pdf(pdf, unreadable_page=True)
    pin = hashlib.sha256(pdf.read_bytes()).hexdigest()
    url = "https://example.test/plan.pdf"
    plans = [
        _plan_row(
            area_id, geometry=_box(index * 130, 0, index * 130 + 100, 100),
            regulation_pdf_sha256=pin, regulation_pdf_url=url,
        )
        for index, area_id in enumerate(("A1", "A2"))
    ]
    first = {
        "area_id": "A1", "regulation_id": "R1", "claim": "maximum_coverage",
        "value": "30", "unit": "%", "page_reference": 3, "citation": "Area A: 30 %",
        "capacity_dependency": "required", "question": "How does the rule affect the estimate?",
    }
    assertions = [
        first,
        dict(first, regulation_id="R2", capacity_dependency="conditional_without_input",
             page_reference=1, citation="Area A: 31 %"),
        dict(first, regulation_id="R3", capacity_dependency="conditional_without_input",
             page_reference=2),
        dict(first, regulation_id="R4", capacity_dependency="conditional_without_input",
             page_reference=4),
        dict(first, area_id="A2", regulation_id="R5", capacity_dependency="context_only",
             page_reference=1),
    ]
    config = {
        "regulations": [_regulation("P1", plan["area_id"]) for plan in plans],
        "citation_review": {
            "plan_id": "P1", "effective_date": "2024-01-01", "pdf": pdf.name,
            "pdf_sha256": pin, "source_url": url, "assertions": assertions,
        },
    }
    _run_planning(tmp_path, monkeypatch, plans, config)
    checkpoint, _ = _capacity_run(tmp_path)
    assert checkpoint["state"] == "complete_with_limitations"
    result = tmp_path / "capacity" / checkpoint["result_directory"]
    rows = {
        row["area_id"]: row for row in _read_csv(result / "area_capacity.csv")
        if row["capacity_scenario_id"] == "central"
    }
    assert rows["A1"]["conditional_gross_capacity_dwellings"] == ""
    assert float(rows["A2"]["conditional_gross_capacity_dwellings"]) > 0
    validation = json.loads((result / "validation.json").read_text())
    review = validation["regulation_review"]
    repairs = {item["regulation_id"]: item for item in review["source_input_queue"]}
    assert {key: item["citation_status"] for key, item in repairs.items()} == {
        "R1": "page_unreadable", "R2": "not_found", "R3": "no_text_layer", "R4": "invalid_page",
    }
    assert {key: item["page_url"] for key, item in repairs.items()} == {
        "R1": url + "#page=3", "R2": url + "#page=1", "R3": url + "#page=2", "R4": "",
    }
    assert all(item["capacity_outcome"] == "affected_capacity_withheld" for item in repairs.values())
    assert repairs["R2"]["capacity_effect"] == "conditional_without_input"
    context = next(row for row in review["assertions"] if row["area_id"] == "A2")
    assert context["citation_status"] == "matched"
    assert context["capacity_outcome"] == "context_only"
    coverage = _read_csv(result / "opportunity_coverage.csv")
    assert {
        row["included_in_capacity"]: (
            int(row["count"]), float(row["gross_area_m2"]), float(row["unique_allocated_area_m2"])
        )
        for row in coverage
    } == {"True": (1, 10_000, 10_000), "False": (1, 10_000, 10_000)}
    assert len(coverage) == 2


def test_planning_uses_one_regulations_adapter_snapshot(tmp_path, monkeypatch):
    plan = _plan_row("A1")
    initial = {
        "regulations": [_regulation("P1", "A1", residential_eligible="yes")],
        "citation_review": {"pdf": "not-downloaded.pdf"},
    }
    original = spatial_planning.load_review_inputs
    expected_hash = None

    def replace_adapter(path, payload):
        nonlocal expected_hash
        expected_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        path.write_text(json.dumps({
            "regulations": [_regulation("P1", "A1", residential_eligible="no")],
        }))
        return original(path, payload)

    monkeypatch.setattr(spatial_planning, "load_review_inputs", replace_adapter)
    planning = _run_planning(tmp_path, monkeypatch, [plan], initial)
    result = tmp_path / "custom-planning" / planning["result_directory"]
    params = json.loads((result / "parameters.json").read_text())
    assert next(item["sha256"] for item in params["local_inputs"] if item["role"] == "regulations") == expected_hash
    assert _read_csv(result / "plan_regulations.csv")[0]["residential_eligible"] == "yes"
    validation = json.loads((result / "validation.json").read_text())
    assert "invalid_assertions" in validation["regulation_citation_review"]["configuration_issues"]


def _horizon_rows():
    return [
        {
            "scenario_id": "reference|households_as_in_2021|reference",
            "demographic_scenario": "recent",
            "assumption_profile": "households_as_in_2021",
            "stock_scenario": "reference",
            "opening_year": "2025",
            "horizon_year": "2040",
            "years_projected": "15",
            "status": "conditional_scenario",
            "municipality_code": CODE,
            "additional_occupied_requirement": "100.0",
            "cumulative_gross_new_construction": "150.0",
            "cumulative_losses": "20.0",
            "historical_mean_annual_completions": "5.0",
            "historical_window_years": "10",
            "households_change": "100.0",
            "population_change": "200.0",
        },
        {
            "scenario_id": "reference|recent_pace|reference",
            "demographic_scenario": "recent",
            "assumption_profile": "recent_pace",
            "stock_scenario": "reference",
            "opening_year": "2025",
            "horizon_year": "2040",
            "years_projected": "15",
            "status": "conditional_scenario",
            "municipality_code": CODE,
            "additional_occupied_requirement": "140.0",
            "cumulative_gross_new_construction": "190.0",
            "cumulative_losses": "20.0",
            "historical_mean_annual_completions": "5.0",
            "historical_window_years": "10",
            "households_change": "140.0",
            "population_change": "200.0",
        },
    ]


def _write_csv(path, rows, fields):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _annual_rows_for_horizon(horizon_rows):
    rows = []
    for horizon in horizon_rows or []:
        try:
            opening = int(float(horizon.get("opening_year")))
            horizon_year = int(float(horizon.get("horizon_year")))
        except (TypeError, ValueError):
            continue
        if horizon_year <= opening:
            continue
        years = horizon_year - opening
        try:
            additional = float(horizon.get("additional_occupied_requirement"))
            gross = float(horizon.get("cumulative_gross_new_construction"))
            losses = float(horizon.get("cumulative_losses") or 0.0)
        except (TypeError, ValueError):
            continue
        cumulative_additional = 0.0
        cumulative_gross = 0.0
        cumulative_losses = 0.0
        replacement_need = float(horizon.get("cumulative_replacement_need") or 0.0) / years
        for year in range(opening + 1, horizon_year + 1):
            annual_additional = additional / years
            annual_gross = gross / years
            annual_losses = losses / years
            cumulative_additional += annual_additional
            cumulative_gross += annual_gross
            cumulative_losses += annual_losses
            rows.append(
                {
                    "scenario_id": horizon.get("scenario_id"),
                    "demographic_scenario": horizon.get("demographic_scenario"),
                    "assumption_profile": horizon.get("assumption_profile"),
                    "stock_scenario": horizon.get("stock_scenario"),
                    "year": str(year),
                    "status": horizon.get("status", "conditional_scenario"),
                    "annual_additional_occupied_requirement": str(annual_additional),
                    "cumulative_additional_occupied_requirement": str(cumulative_additional),
                    "gross_new_construction": str(annual_gross),
                    "cumulative_gross_new_construction": str(cumulative_gross),
                    "required_average_annual_construction_to_year": str(
                        cumulative_gross / (year - opening)
                    ),
                    "municipality_code": horizon.get("municipality_code", CODE),
                    "replacement_need_within_occupied_gap": str(replacement_need),
                    "losses": str(annual_losses),
                    "cumulative_losses": str(cumulative_losses),
                    "reuse": "0.0",
                    "cumulative_reuse": "0.0",
                    "conversion_additions": "0.0",
                    "cumulative_conversion_additions": "0.0",
                    "conditionality": horizon.get("conditionality", "conditional"),
                }
            )
    return rows


def _build_housing_demand_run(
    root,
    *,
    horizon_rows=None,
    horizon_fields=None,
    annual_rows=None,
    state="complete_with_limitations",
):
    run = Path(root) / "housing-demand"
    result = run / "results" / "fixture"
    result.mkdir(parents=True, exist_ok=True)
    rows = horizon_rows if horizon_rows is not None else _horizon_rows()
    if annual_rows is None:
        annual_rows = _annual_rows_for_horizon(rows)
    fields_by_file = {
        name: list(fields)
        for name, fields in housing_demand.REQUIRED_FIELDS.items()
    }
    if horizon_fields is not None:
        fields_by_file["horizon_summary.csv"] = list(horizon_fields)
    elif rows:
        fields_by_file["horizon_summary.csv"] = list(
            dict.fromkeys(
                [
                    *fields_by_file.get("horizon_summary.csv", []),
                    *[key for row in rows for key in row],
                ]
            )
        )
    for name in sorted(housing_demand.ANALYTICAL_OUTPUT_FILES):
        path = result / name
        if not name.endswith(".csv"):
            if name == "report.md":
                path.write_text("# fixture\n", encoding="utf-8")
            elif name == "validation.json":
                payload = {
                    "status": state,
                    "municipality": {
                        "code": CODE,
                        "name": NAME,
                        "district": "Olomouc",
                        "orp_name": "LITOVEL",
                    },
                    "limitations": ["fixture_demand_limit"],
                }
                path.write_text(json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8")
            elif name == "evidence.json":
                payload = {
                    "status": state,
                    "municipality": {
                        "code": CODE,
                        "name": NAME,
                        "district": "Olomouc",
                        "orp_name": "LITOVEL",
                    },
                    "findings": [],
                }
                path.write_text(json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8")
            elif name == "parameters.json":
                payload = {
                    "municipality": {
                        "code": CODE,
                        "name": NAME,
                        "district": "Olomouc",
                        "orp_name": "LITOVEL",
                    },
                    "opening_year": 2025,
                    "horizon_year": 2040,
                    "household_pace": {},
                    "dependencies": {
                        "demography": {"fingerprint": "demand-dep-demo"},
                        "housing": {"fingerprint": "demand-dep-housing"},
                    },
                    "analytical_contract_version": housing_summary.CONTRACT_VERSION,
                }
                path.write_text(json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8")
            elif name == "sources.json":
                path.write_text(
                    json.dumps({"verified_objects": {}, "rejected_or_unavailable": {}, "source_state": {}})
                    + "\n",
                    encoding="utf-8",
                )
            elif name == "run_identity.json":
                path.write_text("{}\n", encoding="utf-8")
        elif name == "horizon_summary.csv":
            fields = fields_by_file.get(name, ["placeholder"])
            _write_csv(path, rows, fields)
        elif name == "construction_requirements.csv":
            fields = list(fields_by_file.get(name, ["placeholder"]))
            for annual in annual_rows:
                for key in annual:
                    if key not in fields:
                        fields.append(key)
            _write_csv(path, annual_rows, fields)
        else:
            fields = fields_by_file.get(name, ["placeholder"])
            _write_csv(path, [], fields)
    identity = hashlib.sha256(b"housing-demand-fixture").hexdigest()
    run_identity = {
        "analytical_fingerprint": identity,
        "parameters": {
            "municipality": {
                "code": CODE,
                "name": NAME,
                "district": "Olomouc",
                "orp_name": "LITOVEL",
            }
        },
        "contract": {"analytical_contract_version": housing_summary.CONTRACT_VERSION},
    }
    (result / "run_identity.json").write_text(
        json.dumps(run_identity, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    execution = {"analytical_fingerprint": identity, "executed_at": "2026-12-15T00:00:00+00:00"}
    (result / "execution.json").write_text(
        json.dumps(execution, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    files = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(result.iterdir())
        if path.is_file()
    }
    analytical = {
        name: digest for name, digest in files.items() if name != "execution.json"
    }
    checkpoint = {
        "state": state,
        "fingerprint": identity,
        "validation_status": state,
        "analytical_fingerprint": identity,
        "artifact_fingerprint": run_store.artifact_fingerprint(files),
        "result_directory": "results/fixture",
        "analytical_files": analytical,
        "execution_metadata_file": "execution.json",
        "files": files,
    }
    (run / "checkpoint.json").write_text(
        json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return run


def test_capacity_stabilized_excluded_and_mixed_use_share(tmp_path, monkeypatch):
    case = tmp_path / "case"
    plan_rows = [
        _plan_row(
            "S1",
            area_type="stabilized",
            geometry=_box(0, 0, 100, 100),
        ),
        _plan_row(
            "D1",
            area_type="development",
            functional_use="smíšené obytné",
            geometry=_box(100, 0, 300, 100),
        ),
        _plan_row(
            "N1",
            area_type="development",
            functional_use="komerční",
            residential_eligible="no",
            geometry=_box(300, 0, 400, 100),
        ),
    ]
    regulations = [
        _regulation("P1", "S1", residential_eligible="yes"),
        _regulation("P1", "D1", residential_eligible="yes"),
        _regulation("P1", "N1", residential_eligible="no"),
    ]
    _run_planning(case, monkeypatch, plan_rows, regulations)
    checkpoint, reused = _capacity_run(case)
    assert reused is False
    assert checkpoint["state"] == "complete_with_limitations"
    base = case / "capacity" / checkpoint["result_directory"]
    inventory = {row["area_id"]: row for row in _read_csv(base / "residential_area_inventory.csv")}
    assert inventory["S1"]["residential_opportunity_type"] == "existing_stabilized_residential"
    assert inventory["S1"]["capacity_relevant"] == "False"
    assert inventory["D1"]["residential_opportunity_type"] == "designated_development"
    assert inventory["D1"]["mixed_use_residential"] == "True"
    assert inventory["D1"]["mixed_use_permitting_residential"] == "True"
    assert inventory["N1"]["residential_opportunity_type"] == "not_residential_eligible"
    assert inventory["N1"]["capacity_relevant"] == "False"
    capacity = {
        (row["area_id"], row["capacity_scenario_id"]): row
        for row in _read_csv(base / "area_capacity.csv")
    }
    for scenario in ("low", "central", "high"):
        assert capacity["S1", scenario]["capacity_status"] == "existing_stabilized_not_additional_capacity"
        assert capacity["S1", scenario]["potential_additional_dwellings"] == ""
        assert capacity["N1", scenario]["potential_additional_dwellings"] == ""
        assert capacity["D1", scenario]["capacity_status"].startswith("conditional_capacity")
        assert capacity["D1", scenario]["residential_share_of_available_land"] == str(
            spatial_capacity.DEFAULT_CAPACITY_SCENARIOS[scenario][
                "residential_share_of_available_land"
            ]
        )
    summary = {
        row["capacity_scenario_id"]: row
        for row in _read_csv(base / "capacity_summary.csv")
    }
    assert summary["central"]["existing_stabilized_residential_count"] == "1"
    assert summary["central"]["designated_development_count"] == "1"
    assert summary["central"]["mixed_use_permitting_residential_count"] == "2"
    assert int(summary["central"]["capacity_evaluated_area_count"]) == 1
    # The gross designated capacity excludes the stabilized area.
    gross_inventory = float(inventory["D1"]["gross_area_m2"])
    assert float(summary["central"]["unique_allocated_area_m2"]) == pytest.approx(gross_inventory)
    conditions = _read_csv(base / "development_conditions.csv")
    d1_types = {row["condition_type"] for row in conditions if row["area_id"] == "D1"}
    assert "planning_agreement_reference" in d1_types
    assert "required_planning_study" in d1_types
    assert all(
        row["ownership_availability_status"] == "unknown_not_assessed"
        and row["readiness_status"] == "not_determined_from_geometry"
        for row in _read_csv(base / "area_capacity.csv")
        if row["area_id"] == "D1"
    )


def test_capacity_excludes_draft_superseded_and_rejected_plans(tmp_path, monkeypatch):
    case = tmp_path / "case"
    plan_rows = [
        _plan_row("E1", plan_id="EFF", geometry=_box(0, 0, 100, 100)),
        _plan_row(
            "DRAFT1",
            plan_id="DRAFT",
            plan_status="draft",
            plan_name="Územní plán Draft",
            effective_date="2027-01-01",
            geometry=_box(100, 0, 200, 100),
        ),
        _plan_row(
            "SUP1",
            plan_id="OLD",
            plan_status="superseded",
            plan_name="Územní plán Old",
            effective_date="2010-01-01",
            geometry=_box(200, 0, 300, 100),
        ),
        _plan_row(
            "REJ1",
            plan_id="REJ",
            plan_name="Územní plán Rejected",
            geometry=_box(2000, 0, 2100, 100),
        ),
    ]
    regulations = [
        _regulation("EFF", "E1"),
        _regulation("DRAFT", "DRAFT1"),
        _regulation("OLD", "SUP1"),
        _regulation("REJ", "REJ1"),
    ]
    _run_planning(case, monkeypatch, plan_rows, regulations)
    checkpoint, _ = _capacity_run(case)
    base = case / "capacity" / checkpoint["result_directory"]
    inventory = {row["area_id"]: row for row in _read_csv(base / "residential_area_inventory.csv")}
    assert inventory["E1"]["capacity_relevant"] == "True"
    for area_id in ("DRAFT1", "SUP1", "REJ1"):
        assert inventory[area_id]["capacity_relevant"] == "False"
        assert inventory[area_id]["residential_opportunity_type"] != "designated_development"
    capacity = {
        (row["area_id"], row["capacity_scenario_id"]): row
        for row in _read_csv(base / "area_capacity.csv")
    }
    for area_id in ("DRAFT1", "SUP1", "REJ1"):
        assert capacity[area_id, "central"]["potential_additional_dwellings"] == ""
        assert capacity[area_id, "central"]["capacity_relevant"] == "False"
    summary = _read_csv(base / "capacity_summary.csv")[1]
    assert summary["capacity_scenario_id"] == "central"
    assert int(summary["capacity_candidate_area_count"]) == 1
    assert int(summary["excluded_not_effective_plan_count"]) >= 1


def test_capacity_overlapping_areas_and_dissolved_constraints(tmp_path, monkeypatch):
    case = tmp_path / "case"
    plan_rows = [
        _plan_row("D1", geometry=_box(0, 0, 200, 100)),
        _plan_row("D2", geometry=_box(100, 0, 300, 100)),
    ]
    regulations = [_regulation("P1", "D1"), _regulation("P1", "D2")]
    constraints = [
        _constraint_frame(
            _box(0, 0, 150, 100),
            constraint_id="C1",
            layer_id="flood_layer",
            layer_name="Záplava 1",
        ),
        _constraint_frame(
            _box(50, 0, 250, 100),
            constraint_id="C2",
            layer_id="flood_layer",
            layer_name="Záplava 2",
        ),
    ]
    _run_planning(case, monkeypatch, plan_rows, regulations, constraints)
    checkpoint, _ = _capacity_run(case)
    base = case / "capacity" / checkpoint["result_directory"]
    inventory = {row["area_id"]: row for row in _read_csv(base / "residential_area_inventory.csv")}
    assert float(inventory["D1"]["gross_area_m2"]) == pytest.approx(20_000.0)
    assert float(inventory["D2"]["gross_area_m2"]) == pytest.approx(20_000.0)
    # Unique allocation prevents double counting the 10,000 m2 overlap.
    assert float(inventory["D1"]["unique_allocated_area_m2"]) == pytest.approx(20_000.0)
    assert float(inventory["D2"]["unique_allocated_area_m2"]) == pytest.approx(10_000.0)
    assert float(inventory["D2"]["overlap_excluded_area_m2"]) == pytest.approx(10_000.0)
    summary = {
        row["capacity_scenario_id"]: row
        for row in _read_csv(base / "capacity_summary.csv")
    }
    central = summary["central"]
    assert float(central["unique_allocated_area_m2"]) == pytest.approx(30_000.0)
    assert float(central["gross_designated_area_m2"]) == pytest.approx(30_000.0)
    capacity = {
        (row["area_id"], row["capacity_scenario_id"]): row
        for row in _read_csv(base / "area_capacity.csv")
    }
    # Two overlapping constraint features are dissolved into one combined layer.
    for area_id in ("D1", "D2"):
        row = capacity[area_id, "central"]
        gross = float(row["gross_designated_area_m2"])
        combined = float(row["combined_constraint_area_m2"])
        assert combined <= gross + 1e-3
        assert float(row["applicable_constraint_area_m2"]) <= gross + 1e-3
    checks = {
        row["check"]: row
        for row in _read_csv(base / "capacity_validation.csv")
    }
    assert checks["capacity_scenario_bounds"]["status"] == "passed"
    assert checks["capacity_arithmetic_reconciliation"]["status"] == "passed"
    # Reader inventory evidence (#33): gross category area keeps the overlap,
    # the unique area uses the overlap allocation, and each modelled area
    # carries its classification, areas and low/high scenario capacity.
    evidence = json.loads((base / "evidence.json").read_text(encoding="utf-8"))
    findings = {
        item["id"]: item
        for item in (evidence["findings"] if isinstance(evidence, dict) else evidence)
    }
    category = inventory["D1"]["residential_opportunity_type"]
    prefix = f"INV-CATEGORY-{category.upper()}"
    assert findings[prefix]["value"] == 2
    assert findings[f"{prefix}-GROSS-AREA"]["value"] == pytest.approx(40_000.0)
    assert findings[f"{prefix}-GROSS-AREA-KNOWN-COUNT"]["value"] == 2
    assert findings[f"{prefix}-UNIQUE-AREA"]["value"] == pytest.approx(30_000.0)
    assert "INV-CATEGORY-NOT_RESIDENTIAL_ELIGIBLE-UNIQUE-AREA" not in findings
    assert findings["INV-CATEGORY-NOT_RESIDENTIAL_ELIGIBLE-GROSS-AREA"]["value"] == 0
    areas = {
        item["spatial_reference"]: item
        for item in findings.values()
        if item["id"].endswith("-UNIQUE-ALLOCATED-AREA")
    }
    d2 = next(value for key, value in areas.items() if key.endswith("::D2"))
    assert d2["value"] == pytest.approx(10_000.0)
    index = d2["id"].split("-")[2]
    assert findings[f"RES-AREA-{index}-OPPORTUNITY-TYPE"]["value"] == category
    assert findings[f"RES-AREA-{index}-GROSS-DESIGNATED-AREA"]["value"] == pytest.approx(20_000.0)
    low = findings[f"RES-AREA-{index}-GROSS-NEW-STOCK-LOW"]["value"]
    high = findings[f"RES-AREA-{index}-GROSS-NEW-STOCK-HIGH"]["value"]
    assert low == pytest.approx(float(capacity["D2", "low"]["gross_new_stock_capacity_dwellings"]))
    assert high == pytest.approx(float(capacity["D2", "high"]["gross_new_stock_capacity_dwellings"]))
    assert low <= findings[f"RES-AREA-{index}-GROSS-NEW-STOCK"]["value"] <= high


def test_capacity_missing_regulations_and_constraint_coverage_unavailable(tmp_path, monkeypatch):
    case = tmp_path / "case"
    plan_rows = [_plan_row("D1", geometry=_box(0, 0, 200, 100))]
    # No regulation is supplied: planning inventory cannot verify residential eligibility.
    _run_planning(case, monkeypatch, plan_rows, [])
    checkpoint, _ = _capacity_run(case)
    base = case / "capacity" / checkpoint["result_directory"]
    inventory = {row["area_id"]: row for row in _read_csv(base / "residential_area_inventory.csv")}
    assert inventory["D1"]["residential_opportunity_type"] == "unknown_residential_eligibility"
    assert inventory["D1"]["capacity_relevant"] == "False"
    capacity = {
        row["area_id"]: row
        for row in _read_csv(base / "area_capacity.csv")
        if row["capacity_scenario_id"] == "central"
    }
    assert capacity["D1"]["potential_additional_dwellings"] == ""
    assert capacity["D1"]["capacity_status"] == "unavailable_unknown_residential_eligibility"
    # Now make verified constraint coverage unavailable in the planning run.
    case2 = tmp_path / "case2"
    _run_planning(
        case2,
        monkeypatch,
        [_plan_row("D2", geometry=_box(0, 0, 200, 100))],
        [_regulation("P1", "D2")],
    )
    planning_checkpoint = json.loads((case2 / "custom-planning" / "checkpoint.json").read_text())
    result_dir = case2 / "custom-planning" / planning_checkpoint["result_directory"]
    rows = _read_csv(result_dir / "development_area_inventory.csv")
    for row in rows:
        if row["area_id"] == "D2":
            row["combined_constraint_area_m2"] = ""
            row["combined_legally_binding_area_m2"] = ""
            row["combined_potentially_limiting_area_m2"] = ""
            row["constraint_coverage_status"] = "unavailable"
    _write_csv(
        result_dir / "development_area_inventory.csv",
        rows,
        list(rows[0].keys()),
    )
    files = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(result_dir.iterdir())
        if path.is_file()
    }
    planning_checkpoint["files"] = files
    planning_checkpoint["analytical_files"] = {
        name: digest for name, digest in files.items() if name != "execution.json"
    }
    planning_checkpoint["artifact_fingerprint"] = run_store.artifact_fingerprint(files)
    (case2 / "custom-planning" / "checkpoint.json").write_text(
        json.dumps(planning_checkpoint, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    checkpoint2, _ = _capacity_run(case2)
    base2 = case2 / "capacity" / checkpoint2["result_directory"]
    inv2 = {
        row["area_id"]: row
        for row in _read_csv(base2 / "residential_area_inventory.csv")
    }
    assert inv2["D2"]["residential_opportunity_type"] == "designated_development"
    cap2 = {
        row["area_id"]: row
        for row in _read_csv(base2 / "area_capacity.csv")
        if row["capacity_scenario_id"] == "central"
    }
    assert cap2["D2"]["capacity_status"] == "unavailable_missing_applicable_constraint_coverage"
    assert cap2["D2"]["conditional_net_residential_area_m2"] == ""
    assert cap2["D2"]["potential_additional_dwellings"] == ""


def test_capacity_existing_dwelling_counted_once_and_redevelopment_separate(tmp_path, monkeypatch):
    case = tmp_path / "case"
    # B1 point is at (100, 500) with footprint around it. Two overlapping
    # redevelopment areas both contain the building at their original extents.
    plan_rows = [
        _plan_row("R1", area_type="redevelopment", geometry=_box(0, 0, 200, 100)),
        _plan_row("R2", area_type="redevelopment", geometry=_box(100, 0, 300, 100)),
    ]
    regulations = [_regulation("P1", "R1"), _regulation("P1", "R2")]
    constraints = [
        _constraint_frame(_box(0, 600, 1000, 1000), constraint_id="C1", layer_id="flood_south")
    ]
    # Put redevelopment geometries around the existing building at (100, 500).
    plan_rows = [
        _plan_row("R1", area_type="redevelopment", geometry=_box(0, 400, 200, 600)),
        _plan_row("R2", area_type="redevelopment", geometry=_box(100, 400, 300, 600)),
    ]
    _run_planning(case, monkeypatch, plan_rows, regulations, constraints)
    checkpoint, _ = _capacity_run(case)
    base = case / "capacity" / checkpoint["result_directory"]
    inventory = {row["area_id"]: row for row in _read_csv(base / "residential_area_inventory.csv")}
    assert int(inventory["R1"]["existing_dwelling_count"]) == 1
    # R2's unique geometry excludes the overlap containing B1.
    assert inventory["R2"]["unique_allocated_area_m2"] != ""
    assert float(inventory["R2"]["unique_allocated_area_m2"]) == pytest.approx(20_000.0)
    assert int(inventory["R2"]["existing_dwelling_count"]) == 0
    summary = {
        row["capacity_scenario_id"]: row
        for row in _read_csv(base / "capacity_summary.csv")
    }
    central = summary["central"]
    assert float(central["existing_dwelling_count"]) == pytest.approx(1.0)
    capacities = {
        row["area_id"]: row
        for row in _read_csv(base / "area_capacity.csv")
        if row["capacity_scenario_id"] == "central"
    }
    r1 = capacities["R1"]
    assert r1["existing_dwelling_count"] == "1"
    assert r1["existing_dwelling_data_status"] == "partial_point_coverage_available_only"
    # Available-only point coverage is a lower bound, not complete stock: exact
    # replacement/additional/net metrics are withheld and justified bounds published.
    assert r1["replacement_or_redevelopment_capacity_dwellings"] == ""
    assert r1["potential_additional_dwellings"] == ""
    assert r1["signed_net_stock_change_dwellings"] == ""
    gross = float(r1["conditional_gross_capacity_dwellings"])
    assert float(r1["gross_new_stock_capacity_dwellings"]) == pytest.approx(gross)
    assert float(r1["additional_capacity_lower_bound"]) == pytest.approx(0.0)
    assert float(r1["additional_capacity_upper_bound"]) == pytest.approx(max(0.0, gross - 1.0))
    assert float(r1["replacement_capacity_lower_bound"]) == pytest.approx(min(gross, 1.0))
    assert float(r1["replacement_capacity_upper_bound"]) == pytest.approx(gross)
    assert float(r1["signed_net_stock_change_upper_bound"]) == pytest.approx(gross - 1.0)
    assert r1["signed_net_stock_change_lower_bound"] == ""
    assert float(r1["unreplaced_stock_loss_lower_bound"]) == pytest.approx(max(0.0, 1.0 - gross))
    assert r1["unreplaced_stock_loss_upper_bound"] == ""
    assert central["potential_additional_dwellings"] == ""
    assert float(central["gross_new_stock_capacity_dwellings"]) > 0
    assert central["stock_flow_accounting_status"] == "partial_existing_stock_bounds_only"
    assert float(central["additional_capacity_lower_bound"]) == pytest.approx(0.0)
    assert float(central["additional_capacity_upper_bound"]) > 0
    checks = {row["check"]: row for row in _read_csv(base / "capacity_validation.csv")}
    assert checks["existing_dwelling_assignment_reconciliation"]["status"] == "passed"
    assert checks["capacity_stock_flow_accounting"]["status"] == "passed"


def test_capacity_regulation_scope_and_identifier_discrepancy_quarantine(tmp_path, monkeypatch):
    case = tmp_path / "case"
    plan_rows = [
        _plan_row("SU.A001", geometry=_box(0, 0, 100, 100)),
        _plan_row("SU.A002", geometry=_box(100, 0, 200, 100)),
        _plan_row("PU.A003", plan_id="P2", plan_name="Územní plán Test 2", geometry=_box(0, 200, 100, 300)),
    ]
    regulations = [
        {
            "plan_id": "P1",
            "area_id": "",
            "regulation_id": "R-GENERAL",
            "regulation_name": "Plochy smíšené obytné všeobecné (SU)",
            "regulation_type": "functional_land_use_conditions",
            "regulation_text": "Přípustné využití: bydlení. Obecné podmínky plochy SU.",
            "regulation_reference": "OOP test oddíl VI",
            "residential_eligible": "yes",
            "effective_date": "2024-01-01",
        },
        {
            "plan_id": "P1",
            "area_id": "SU.A002",
            "regulation_id": "R-AREA-MATCH",
            "regulation_name": "Specifická podmínka SU.A002",
            "regulation_type": "area_specific_restriction",
            "regulation_text": "Pro plochu SU.A002 platí podmínka plánovací smlouvy.",
            "residential_eligibility_conditions": "Podmínka platí pro SU.A002",
            "regulation_reference": "OOP test specifická",
            "residential_eligible": "yes",
            "effective_date": "2024-01-01",
        },
        {
            "plan_id": "P1",
            "area_id": "SU.A001",
            "regulation_id": "R-AREA-CONFLICT",
            "regulation_name": "Specifická podmínka SU.A002",
            "regulation_type": "area_specific_restriction",
            "regulation_text": "Pro plochu SU.A002 platí podmínka plánovací smlouvy.",
            "residential_eligibility_conditions": "Podmínka platí pro SU.A002",
            "regulation_reference": "OOP test specifická",
            "residential_eligible": "no",
            "effective_date": "2024-01-01",
        },
        {
            "plan_id": "P2",
            "area_id": "PU.A003",
            "regulation_id": "R-AREA-ONLY-CONFLICT",
            "regulation_name": "Specifická podmínka PU.A009",
            "regulation_type": "area_specific_restriction",
            "regulation_text": "Pro plochu PU.A009 platí podmínka.",
            "residential_eligibility_conditions": "Podmínka platí pro PU.A009",
            "regulation_reference": "OOP test specifická",
            "residential_eligible": "yes",
            "effective_date": "2024-01-01",
        },
    ]
    _run_planning(case, monkeypatch, plan_rows, regulations)
    checkpoint, _ = _capacity_run(case)
    base = case / "capacity" / checkpoint["result_directory"]
    inventory = {row["area_id"]: row for row in _read_csv(base / "residential_area_inventory.csv")}
    assert inventory["SU.A002"]["area_specific_regulation_status"] == "verified_rule"
    assert "general_functional_rule" in inventory["SU.A002"]["regulation_scopes"]
    assert "area_specific_rule" in inventory["SU.A002"]["regulation_scopes"]
    assert inventory["SU.A001"]["regulation_identifier_conflict_status"] == "unresolved_identifier_discrepancy"
    assert inventory["SU.A001"]["area_specific_regulation_status"] == "unresolved_identifier_discrepancy"
    # Upstream conflict is preserved and never promoted despite a valid general rule;
    # the conflicting area-specific rule is quarantined.
    assert inventory["SU.A001"]["upstream_resolved_residential_eligibility_status"] == "conflicting_regulations"
    assert inventory["SU.A001"]["residential_eligible"] == "unknown"
    assert inventory["SU.A001"]["residential_eligibility_status"].startswith("upstream_conflict_preserved")
    assert inventory["PU.A003"]["regulation_identifier_conflict_status"] == "unresolved_identifier_discrepancy"
    assert inventory["PU.A003"]["residential_opportunity_type"] == "unknown_residential_eligibility"
    assert inventory["PU.A003"]["capacity_relevant"] == "False"
    capacity = {
        (row["area_id"], row["capacity_scenario_id"]): row
        for row in _read_csv(base / "area_capacity.csv")
    }
    assert capacity["SU.A002", "central"]["capacity_status"].startswith("conditional_capacity")
    assert capacity["SU.A001", "central"]["capacity_status"] == "unavailable_unknown_residential_eligibility"
    assert capacity["PU.A003", "central"]["capacity_status"] == "unavailable_unknown_residential_eligibility"
    assert capacity["PU.A003", "central"]["potential_additional_dwellings"] == ""
    conditions = _read_csv(base / "development_conditions.csv")
    conflict_conditions = [
        row for row in conditions if row["area_id"] == "SU.A001" and row["condition_type"] == "unresolved_identifier_discrepancy"
    ]
    assert conflict_conditions
    assert conflict_conditions[0]["condition_status"] == "unverified_quarantined"
    assert not any(
        row["area_id"] == "SU.A001"
        and row["condition_type"] == "area_specific_regulation_condition"
        and "SU.A002" in row["condition_text"]
        for row in conditions
    )
    checks = {row["check"]: row for row in _read_csv(base / "capacity_validation.csv")}
    assert checks["regulation_identifier_discrepancy_handling"]["status"] == "limited"


def test_capacity_scenario_bounds_and_custom_assumptions(tmp_path):
    version, scenarios = spatial_capacity.validate_capacity_scenarios()
    assert version == "1.0.0"
    assert scenarios["low"]["dwelling_density_per_net_residential_ha"] <= scenarios["central"][
        "dwelling_density_per_net_residential_ha"
    ] <= scenarios["high"]["dwelling_density_per_net_residential_ha"]
    bad = json.loads(json.dumps(scenarios))
    bad["central"]["dwelling_density_per_net_residential_ha"] = 100.0
    with pytest.raises(ValueError, match="ordered"):
        spatial_capacity.validate_capacity_scenarios(bad)
    out_of_bounds = json.loads(json.dumps(scenarios))
    out_of_bounds["low"]["residential_share_of_available_land"] = 1.5
    with pytest.raises(ValueError, match="out of bounds"):
        spatial_capacity.validate_capacity_scenarios(out_of_bounds)
    custom = json.loads(json.dumps(scenarios))
    custom["low"]["dwelling_density_per_net_residential_ha"] = 10.0
    custom["central"]["dwelling_density_per_net_residential_ha"] = 18.0
    custom["high"]["dwelling_density_per_net_residential_ha"] = 26.0
    version2, custom_scenarios = spatial_capacity.validate_capacity_scenarios(custom, version="1.0.1")
    assert version2 == "1.0.1"
    assert custom_scenarios["central"]["dwelling_density_per_net_residential_ha"] == 18.0
    # Per-area formula: bounds and nonnegative deductions.
    low = spatial_capacity.calculate_area_capacity(
        gross_area_m2=10_000.0,
        occupied_footprint_area_m2=1_000.0,
        existing_dwelling_count=2,
        constraint_nonoccupied_area_m2=3_000.0,
        scenario=custom_scenarios["low"],
        area_type="development",
        opportunity_type="designated_development",
    )
    central = spatial_capacity.calculate_area_capacity(
        gross_area_m2=10_000.0,
        occupied_footprint_area_m2=1_000.0,
        existing_dwelling_count=2,
        constraint_nonoccupied_area_m2=3_000.0,
        scenario=custom_scenarios["central"],
        area_type="development",
        opportunity_type="designated_development",
    )
    high = spatial_capacity.calculate_area_capacity(
        gross_area_m2=10_000.0,
        occupied_footprint_area_m2=1_000.0,
        existing_dwelling_count=2,
        constraint_nonoccupied_area_m2=3_000.0,
        scenario=custom_scenarios["high"],
        area_type="development",
        opportunity_type="designated_development",
    )
    assert (
        low["conditional_net_residential_area_m2"]
        <= central["conditional_net_residential_area_m2"]
        <= high["conditional_net_residential_area_m2"]
        <= 10_000.0
    )
    assert (
        low["potential_additional_dwellings"]
        <= central["potential_additional_dwellings"]
        <= high["potential_additional_dwellings"]
    )
    assert central["conditional_net_residential_area_m2"] >= 0
    assert central["constraint_deduction_area_m2"] >= 0
    # Custom assumptions flow through a real capacity run and are recorded.
    case = tmp_path / "case"
    monkeypatch = pytest.MonkeyPatch()
    try:
        _run_planning(
            case,
            monkeypatch,
            [_plan_row("D1", geometry=_box(0, 0, 200, 100))],
            [_regulation("P1", "D1")],
        )
    finally:
        monkeypatch.undo()
    assumptions_path = tmp_path / "assumptions.json"
    assumptions_path.write_text(
        json.dumps({"scenario_version": "1.0.1", "scenarios": custom}, ensure_ascii=False),
        encoding="utf-8",
    )
    checkpoint, _ = _capacity_run(case, assumptions=assumptions_path)
    base = case / "capacity" / checkpoint["result_directory"]
    assumptions = _read_csv(base / "capacity_assumptions.csv")
    assert any(
        row["scenario_version"] == "1.0.1"
        and row["scenario_id"] == "central"
        and row["parameter"] == "dwelling_density_per_net_residential_ha"
        and float(row["value"]) == 18.0
        for row in assumptions
    )
    assert any(row["row_type"] == "method_boundary" for row in assumptions)


def test_capacity_demand_comparison_compatible_and_incompatible(tmp_path, monkeypatch):
    case = tmp_path / "case"
    _run_planning(
        case,
        monkeypatch,
        [_plan_row("D1", geometry=_box(0, 0, 300, 100))],
        [_regulation("P1", "D1")],
    )
    demand = _build_housing_demand_run(tmp_path / "demand")
    checkpoint, _ = _capacity_run(case, demand_run=demand)
    base = case / "capacity" / checkpoint["result_directory"]
    comparison = _read_csv(base / "capacity_demand_comparison.csv")
    assert len(comparison) == 6  # 3 capacity scenarios x 2 compatible demand rows
    for row in comparison:
        assert row["comparison_status"] == "conditional_demand_comparison"
        assert row["units_compatible"] == "True"
        assert row["demand_units"] == "dwellings"
        assert float(row["demand_full_horizon_additional_occupied_requirement"]) == pytest.approx(
            100.0 if row["assumption_profile"] == "households_as_in_2021" else 140.0
        )
        assert float(row["theoretical_additional_capacity_dwellings"]) > 0
        assert float(row["remaining_overlap_years"]) > 0
        assert float(row["remaining_overlap_years"]) < 15.0
        assert float(row["remaining_gross_new_construction_requirement"]) < float(
            row["demand_full_horizon_gross_new_construction_requirement"]
        )
        assert float(row["linear_annual_realization_fraction"]) == pytest.approx(
            min(1.0, float(row["remaining_overlap_years"]) / float(row["delivery_period_years"]))
        )
        assert float(row["conditional_deliverable_gross_dwellings_within_remaining_overlap"]) > 0
        assert float(row["gross_capacity_minus_gross_new_construction_requirement_dwellings"]) != 0
        assert row["annual_slice_status"].startswith("validated_annual")
        assert "not_demand_satisfaction" in row["conditionality"]
    summary = {
        row["capacity_scenario_id"]: row
        for row in _read_csv(base / "capacity_summary.csv")
    }
    assert summary["central"]["demand_comparison_status"] == "conditional_demand_comparison_available"
    assert int(summary["central"]["compatible_demand_scenario_count"]) == 2
    # Incompatible horizon and nonnumeric/units rows are reported unavailable, not compared.
    bad_rows = [
        {
            **_horizon_rows()[0],
            "scenario_id": "bad_horizon",
            "horizon_year": "2020",
            "opening_year": "2025",
        },
        {
            **_horizon_rows()[0],
            "scenario_id": "bad_units",
            "additional_occupied_requirement": "many dwellings",
        },
    ]
    demand_bad = _build_housing_demand_run(tmp_path / "demand-bad", horizon_rows=bad_rows)
    case2 = tmp_path / "case2"
    _run_planning(
        case2,
        monkeypatch,
        [_plan_row("D1", geometry=_box(0, 0, 300, 100))],
        [_regulation("P1", "D1")],
    )
    checkpoint2, _ = _capacity_run(case2, demand_run=demand_bad)
    base2 = case2 / "capacity" / checkpoint2["result_directory"]
    comparison2 = _read_csv(base2 / "capacity_demand_comparison.csv")
    assert len(comparison2) == 6
    for row in comparison2:
        assert row["comparison_status"] != "conditional_demand_comparison"
        assert row["gross_capacity_minus_gross_new_construction_requirement_dwellings"] == ""
        assert row["gross_capacity_vs_gross_new_construction_requirement_contextual_ratio"] == ""
        assert row["net_stock_change_minus_additional_occupied_requirement_dwellings"] == ""
    statuses = {row["comparison_status"] for row in comparison2}
    assert "incompatible_demand_horizon" in statuses
    assert "incompatible_demand_units_or_values" in statuses
    # Missing required demand columns also yields unavailable/incompatible statuses.
    demand_contract = _build_housing_demand_run(
        tmp_path / "demand-contract",
        horizon_rows=[{"scenario_id": "x", "municipality_code": CODE}],
        horizon_fields=["scenario_id", "municipality_code"],
    )
    case3 = tmp_path / "case3"
    _run_planning(
        case3,
        monkeypatch,
        [_plan_row("D1", geometry=_box(0, 0, 300, 100))],
        [_regulation("P1", "D1")],
    )
    checkpoint3, _ = _capacity_run(case3, demand_run=demand_contract)
    base3 = case3 / "capacity" / checkpoint3["result_directory"]
    comparison3 = _read_csv(base3 / "capacity_demand_comparison.csv")
    assert all(row["comparison_status"] == "incompatible_demand_contract" for row in comparison3)
    assert all(row["units_compatible"] == "False" for row in comparison3)


def test_capacity_unavailable_geometry_and_missing_demand(tmp_path, monkeypatch):
    # Only a draft plan -> no effective plan geometry; capacity must stay unavailable.
    case = tmp_path / "empty"
    _run_planning(
        case,
        monkeypatch,
        [
            _plan_row(
                "DRAFT1",
                plan_id="DRAFT",
                plan_status="draft",
                plan_name="Územní plán Draft",
                effective_date="2027-01-01",
                geometry=_box(0, 0, 100, 100),
            )
        ],
        [],
    )
    checkpoint, _ = _capacity_run(case)
    base = case / "capacity" / checkpoint["result_directory"]
    summary = _read_csv(base / "capacity_summary.csv")
    assert summary
    for row in summary:
        assert row["capacity_status"] == "unavailable_no_effective_plan_geometry"
        assert row["potential_additional_dwellings"] == ""
        assert row["conditional_net_residential_area_m2"] == ""
        assert row["status"] == "unavailable"
    capacity = _read_csv(base / "area_capacity.csv")
    assert all(row["potential_additional_dwellings"] == "" for row in capacity)
    comparison = _read_csv(base / "capacity_demand_comparison.csv")
    assert all(row["comparison_status"] == "unavailable_housing_demand" for row in comparison)
    # With valid demand but no capacity, comparison remains unavailable_capacity.
    case2 = tmp_path / "empty2"
    _run_planning(
        case2,
        monkeypatch,
        [
            _plan_row(
                "DRAFT1",
                plan_id="DRAFT",
                plan_status="draft",
                plan_name="Územní plán Draft",
                effective_date="2027-01-01",
                geometry=_box(0, 0, 100, 100),
            )
        ],
        [],
    )
    demand = _build_housing_demand_run(tmp_path / "demand")
    checkpoint2, _ = _capacity_run(case2, demand_run=demand)
    base2 = case2 / "capacity" / checkpoint2["result_directory"]
    comparison2 = _read_csv(base2 / "capacity_demand_comparison.csv")
    assert len(comparison2) == 6
    assert all(row["comparison_status"] == "unavailable_capacity" for row in comparison2)
    assert all(
        row["gross_capacity_minus_gross_new_construction_requirement_dwellings"] == ""
        for row in comparison2
    )


def test_capacity_checkpoint_tamper_offline_reproducibility_and_failure_gate(
    tmp_path, monkeypatch
):
    case = tmp_path / "case"
    _run_planning(
        case,
        monkeypatch,
        [_plan_row("D1", geometry=_box(0, 0, 200, 100))],
        [_regulation("P1", "D1")],
    )
    checkpoint1, reused1 = _capacity_run(case, out=tmp_path / "capacity-a")
    assert reused1 is False
    checkpoint2, reused2 = _capacity_run(case, out=tmp_path / "capacity-b")
    assert reused2 is False
    assert checkpoint1["analytical_fingerprint"] == checkpoint2["analytical_fingerprint"]
    assert checkpoint1["analytical_files"] == checkpoint2["analytical_files"]
    checkpoint_reused, reused3 = _capacity_run(case, out=tmp_path / "capacity-a")
    assert reused3 is True
    assert checkpoint_reused["analytical_fingerprint"] == checkpoint1["analytical_fingerprint"]
    # Tampering an analytical output prevents reuse and restores deterministic output.
    target_file = (
        Path(tmp_path / "capacity-a") / checkpoint1["result_directory"] / "area_capacity.csv"
    )
    target_file.write_text("tampered\n", encoding="utf-8")
    checkpoint_fresh, reused4 = _capacity_run(case, out=tmp_path / "capacity-a")
    assert reused4 is False
    assert checkpoint_fresh["analytical_fingerprint"] == checkpoint1["analytical_fingerprint"]
    assert target_file.read_text(encoding="utf-8") != "tampered\n"
    # Tampering the planning dependency is rejected fail-closed.
    planning_checkpoint = json.loads((case / "custom-planning" / "checkpoint.json").read_text())
    planning_file = (
        case / "custom-planning" / planning_checkpoint["result_directory"] / "plan_documents.csv"
    )
    planning_file.write_text("tampered\n", encoding="utf-8")
    with pytest.raises(ValueError, match="hash mismatch"):
        _capacity_run(case, out=tmp_path / "capacity-c")
    # Terminal arithmetic failure blocks consumption of results.
    case_fail = tmp_path / "case-fail"
    _run_planning(
        case_fail,
        monkeypatch,
        [_plan_row("D1", geometry=_box(0, 0, 200, 100))],
        [_regulation("P1", "D1")],
    )
    original = spatial_capacity.calculate_area_capacity

    def bad_capacity(**kwargs):
        result = original(**kwargs)
        result["potential_additional_dwellings"] = 999999
        return result

    monkeypatch.setattr(spatial_capacity, "calculate_area_capacity", bad_capacity)
    try:
        checkpoint_fail, _ = _capacity_run(case_fail)
    finally:
        monkeypatch.setattr(spatial_capacity, "calculate_area_capacity", original)
    assert checkpoint_fail["state"] == "validation_failed"
    fail_base = case_fail / "capacity" / checkpoint_fail["result_directory"]
    validation = json.loads((fail_base / "validation.json").read_text(encoding="utf-8"))
    assert validation["status"] == "validation_failed"
    assert validation["consumption_contract"]["authoritative_statuses"] == []
    assert validation["hard_failure_checks"]
    evidence = json.loads((fail_base / "evidence.json").read_text(encoding="utf-8"))
    assert evidence["status"] == "validation_failed"
    assert all(
        finding["status"] == "rejected" and finding["value"] is None
        for finding in evidence["findings"]
    )
    capacity = _read_csv(fail_base / "area_capacity.csv")
    assert capacity and all(row["status"] == "rejected" for row in capacity)
    assert all(row["potential_additional_dwellings"] == "" for row in capacity)
    summary = _read_csv(fail_base / "capacity_summary.csv")
    assert all(row["status"] == "rejected" for row in summary)
    geo = json.loads((fail_base / "capacity_areas.geojson").read_text(encoding="utf-8"))
    assert geo["features"] == []


def _refresh_checkpoint(run_dir, result_dir):
    checkpoint_path = Path(run_dir) / "checkpoint.json"
    checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
    files = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(Path(result_dir).iterdir())
        if path.is_file()
    }
    checkpoint["files"] = files
    checkpoint["analytical_files"] = {
        name: digest for name, digest in files.items() if name != "execution.json"
    }
    checkpoint["artifact_fingerprint"] = run_store.artifact_fingerprint(files)
    checkpoint_path.write_text(
        json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _mutate_planning(case, mutator):
    run_dir = case / "custom-planning"
    checkpoint = json.loads((run_dir / "checkpoint.json").read_text(encoding="utf-8"))
    result_dir = run_dir / checkpoint["result_directory"]
    mutator(result_dir)
    _refresh_checkpoint(run_dir, result_dir)
    return result_dir


def test_k1_preserve_upstream_conflict_declared_conflict_limited_only_and_mixed_use_stage(
    tmp_path, monkeypatch
):
    case = tmp_path / "case"
    plan_rows = [
        _plan_row(
            "MD1",
            area_type="development",
            functional_use="smíšené obytné",
            geometry=_box(0, 0, 100, 100),
        ),
        _plan_row(
            "MU1",
            area_type="other",
            functional_use="smíšené obytné",
            geometry=_box(100, 0, 200, 100),
        ),
        _plan_row(
            "C1",
            area_type="development",
            functional_use="smíšené obytné",
            residential_eligible="no",
            geometry=_box(200, 0, 300, 100),
        ),
        _plan_row(
            "SU.Q001",
            area_type="development",
            functional_use="smíšené obytné",
            geometry=_box(300, 0, 400, 100),
        ),
        _plan_row(
            "L1",
            area_type="development",
            functional_use="smíšené obytné",
            geometry=_box(400, 0, 500, 100),
        ),
    ]
    regulations = [
        _regulation("P1", "MD1", regulation_id="R-MD1-G"),
        _regulation("P1", "MU1", regulation_id="R-MU1-G"),
        _regulation("P1", "C1", regulation_id="R-C1-G", residential_eligible="yes"),
        _regulation("P1", "SU.Q001", regulation_id="R-Q1-G", residential_eligible="yes"),
        {
            "plan_id": "P1",
            "area_id": "SU.Q001",
            "regulation_id": "R-Q1-AREA-MISMATCH",
            "regulation_name": "Specifická podmínka SU.Q002",
            "regulation_type": "area_specific_restriction",
            "regulation_text": "Pro plochu SU.Q002 platí podmínka plánovací smlouvy.",
            "residential_eligibility_conditions": "Podmínka platí pro SU.Q002",
            "regulation_reference": "OOP test specifická",
            "residential_eligible": "yes",
            "effective_date": "2024-01-01",
        },
        _regulation("P1", "L1", regulation_id="R-L1-G", residential_eligible="yes"),
    ]
    _run_planning(case, monkeypatch, plan_rows, regulations)

    def mutate(result_dir):
        rows = _read_csv(result_dir / "plan_regulations.csv")
        for row in rows:
            if row.get("regulation_id") == "R-L1-G":
                row["status"] = "limited"
        _write_csv(result_dir / "plan_regulations.csv", rows, list(rows[0].keys()))

    _mutate_planning(case, mutate)
    checkpoint, _ = _capacity_run(case)
    base = case / "capacity" / checkpoint["result_directory"]
    inventory = {row["area_id"]: row for row in _read_csv(base / "residential_area_inventory.csv")}
    # Verified mixed-use development remains capacity-scope conditional.
    assert inventory["MD1"]["residential_opportunity_type"] == "designated_development"
    assert inventory["MD1"]["capacity_relevant"] == "True"
    # Unknown-stage mixed-use is not promoted to development capacity.
    assert inventory["MU1"]["residential_opportunity_type"] == "mixed_use_unknown_stage"
    assert inventory["MU1"]["capacity_relevant"] == "False"
    assert inventory["MU1"]["capacity_eligibility_reason"].startswith(
        "mixed_use_requires_verified"
    )
    # Declared no vs regulation yes preserves both and never promotes.
    assert inventory["C1"]["declared_residential_eligible"] == "no"
    assert inventory["C1"]["upstream_resolved_residential_eligibility_status"] == "conflicting_area_and_regulation"
    assert inventory["C1"]["residential_eligible"] == "unknown"
    assert inventory["C1"]["capacity_relevant"] == "False"
    # Upstream conflict preserved even where a valid general rule exists.
    assert inventory["SU.Q001"]["upstream_resolved_residential_eligibility_status"] == "explicit_from_regulation"
    assert inventory["SU.Q001"]["regulation_identifier_conflict_status"] == "unresolved_identifier_discrepancy"
    assert inventory["SU.Q001"]["residential_eligible"] == "yes"
    assert inventory["SU.Q001"]["rule_conditionality_status"] == "conditional_on_unresolved_area_specific_rules"
    # Limited-only regulation evidence is not definitive despite upstream yes.
    assert inventory["L1"]["regulation_limited_evidence_present"] == "True"
    assert inventory["L1"]["residential_eligible"] == "unknown"
    assert inventory["L1"]["residential_eligibility_status"] == "limited_regulation_evidence_not_definitive"
    assert inventory["L1"]["capacity_relevant"] == "False"
    capacity = {
        (row["area_id"], row["capacity_scenario_id"]): row
        for row in _read_csv(base / "area_capacity.csv")
    }
    assert capacity["MD1", "central"]["capacity_status"].startswith("conditional_capacity")
    assert capacity["MD1", "central"]["capacity_status"].endswith(
        "_unverified_area_specific_coverage"
    )
    assert capacity["MU1", "central"]["capacity_status"] == "unavailable_mixed_use_unknown_stage"
    assert capacity["MU1", "central"]["potential_additional_dwellings"] == ""
    assert capacity["C1", "central"]["capacity_status"] == "unavailable_unknown_residential_eligibility"
    assert capacity["SU.Q001", "central"]["capacity_status"].startswith("conditional_capacity")
    assert capacity["SU.Q001", "central"]["capacity_status"].endswith("_unresolved_area_rules")
    assert float(capacity["SU.Q001", "central"]["conditional_gross_capacity_dwellings"]) > 0
    assert capacity["L1", "central"]["capacity_status"] == "unavailable_unknown_residential_eligibility"
    conditions = _read_csv(base / "development_conditions.csv")
    assert any(
        row["area_id"] == "SU.Q001"
        and row["condition_type"] == "unresolved_identifier_discrepancy"
        and row["condition_status"] == "unverified_quarantined"
        for row in conditions
    )
    assert not any(
        row["area_id"] == "SU.Q001"
        and row["condition_type"] == "area_specific_regulation_condition"
        and "SU.Q002" in row["condition_text"]
        for row in conditions
    )
    checks = {row["check"]: row for row in _read_csv(base / "capacity_validation.csv")}
    assert checks["inventory_eligibility_upstream_integrity"]["status"] == "passed"


def test_k2_global_unique_building_assignment_boundaries_partial_stock_and_missing_attrs():
    # Shared edge and overlapping mixed development/redevelopment boundaries.
    case_rows = [
        {
            "plan_id": "P1",
            "area_id": "D1",
            "plan_status": "effective",
            "analysis_included": True,
            "residential_opportunity_type": "designated_development",
            "capacity_relevant": True,
            "_capacity_relevant": True,
            "_unique_geometry": _box(0, 450, 100, 550),
            "existing_dwelling_data_status": "unavailable",
        },
        {
            "plan_id": "P1",
            "area_id": "R1",
            "plan_status": "effective",
            "analysis_included": True,
            "residential_opportunity_type": "redevelopment_transformation",
            "capacity_relevant": True,
            "_capacity_relevant": True,
            "_unique_geometry": _box(100, 450, 200, 550),
            "existing_dwelling_data_status": "unavailable",
        },
        {
            "plan_id": "P1",
            "area_id": "O2",
            "plan_status": "effective",
            "analysis_included": True,
            "residential_opportunity_type": "designated_development",
            "capacity_relevant": True,
            "_capacity_relevant": True,
            "_unique_geometry": _box(650, 500, 750, 600),
            "existing_dwelling_data_status": "unavailable",
        },
        {
            "plan_id": "P1",
            "area_id": "R2",
            "plan_status": "effective",
            "analysis_included": True,
            "residential_opportunity_type": "redevelopment_transformation",
            "capacity_relevant": True,
            "_capacity_relevant": True,
            "_unique_geometry": _box(650, 500, 660, 550),
            "existing_dwelling_data_status": "unavailable",
        },
    ]
    points = gpd.GeoDataFrame(
        [
            {
                "building_id": "B-EDGE",
                "residential_type": "family",
                "dwelling_count": 2.0,
                "geometry": spf._point(100, 500),
            },
            {
                "building_id": "B-VERTEX",
                "residential_type": "family",
                "dwelling_count": 3.0,
                "geometry": spf._point(650, 500),
            },
        ],
        geometry="geometry",
        crs="EPSG:5514",
    )
    upstream = {
        "point_data_status": "available",
        "building_points": points,
        "building_footprints": gpd.GeoDataFrame(geometry=[], crs="EPSG:5514"),
    }
    rows, summary = spatial_capacity_workflow._allocate_existing_dwellings(
        [dict(row) for row in case_rows], upstream
    )
    by_area = {row["area_id"]: row for row in rows}
    assert summary["assignment_reconciled"] is True
    assert summary["assigned_building_count"] == 2
    assert summary["assigned_dwelling_count"] == 5
    assert sum(1 for row in rows if row["existing_dwelling_count_observed"] == 2) == 1
    assert sum(1 for row in rows if row["existing_dwelling_count_observed"] == 3) == 1
    assert by_area["D1"]["existing_dwelling_boundary_tie_break_count"] == 1
    assert by_area["O2"]["existing_dwelling_boundary_tie_break_count"] == 1
    assert by_area["R1"]["existing_dwelling_count_observed"] == 0
    assert by_area["R2"]["existing_dwelling_count_observed"] == 0
    for row in rows:
        assert row["existing_dwelling_data_status"] == "partial_point_coverage_available_only"
        assert row["existing_dwelling_count_upper_bound"] is None
        assert row["existing_dwelling_count_lower_bound"] == row["existing_dwelling_count_observed"]
    # Missing dwelling attribute, duplicate IDs and missing point geometry.
    bad_points = gpd.GeoDataFrame(
        [
            {
                "building_id": "B-ATTR",
                "residential_type": "family",
                "dwelling_count": None,
                "geometry": spf._point(10, 460),
            },
            {
                "building_id": "B-DUP",
                "residential_type": "family",
                "dwelling_count": 1.0,
                "geometry": spf._point(20, 470),
            },
            {
                "building_id": "B-DUP",
                "residential_type": "family",
                "dwelling_count": 1.0,
                "geometry": spf._point(30, 480),
            },
            {
                "building_id": "B-NOGEOM",
                "residential_type": "family",
                "dwelling_count": 1.0,
                "geometry": None,
            },
        ],
        geometry="geometry",
        crs="EPSG:5514",
    )
    bad_upstream = {
        "point_data_status": "complete",
        "building_points": bad_points,
        "building_footprints": gpd.GeoDataFrame(geometry=[], crs="EPSG:5514"),
    }
    bad_rows = [dict(case_rows[0])]
    bad_rows[0]["_unique_geometry"] = _box(0, 450, 100, 550)
    bad_rows, bad_summary = spatial_capacity_workflow._allocate_existing_dwellings(
        bad_rows, bad_upstream
    )
    assert bad_summary["missing_attribute_building_count"] == 1
    assert bad_summary["missing_geometry_point_count"] == 1
    assert bad_summary["duplicate_building_id_count"] == 1
    assert bad_rows[0]["existing_dwelling_data_status"] in {
        "partial_missing_point_geometry",
        "partial_duplicate_building_ids",
        "partial_missing_dwelling_attributes",
    }
    assert bad_rows[0]["existing_dwelling_count_upper_bound"] is None


def test_k3_stock_flow_identities_gross_below_equal_above_existing_all_scenarios():
    version, scenarios = spatial_capacity.validate_capacity_scenarios()
    assert version == "1.0.0"
    gross_area = 10_000.0
    for scenario_name in ("low", "central", "high"):
        scenario = scenarios[scenario_name]
        base = spatial_capacity.calculate_area_capacity(
            gross_area_m2=gross_area,
            occupied_footprint_area_m2=0.0,
            existing_dwelling_count=0,
            constraint_nonoccupied_area_m2=0.0,
            scenario=scenario,
            area_type="redevelopment",
            opportunity_type="redevelopment_transformation",
        )
        gross_new = base["conditional_gross_capacity_dwellings"]
        assert gross_new > 0
        for existing in (gross_new + 5, gross_new, max(0, gross_new - 3)):
            result = spatial_capacity.calculate_area_capacity(
                gross_area_m2=gross_area,
                occupied_footprint_area_m2=0.0,
                existing_dwelling_count=existing,
                constraint_nonoccupied_area_m2=0.0,
                scenario=scenario,
                area_type="redevelopment",
                opportunity_type="redevelopment_transformation",
            )
            g = result["conditional_gross_capacity_dwellings"]
            replaced = result["replacement_or_redevelopment_capacity_dwellings"]
            positive = result["positive_additional_dwellings"]
            unreplaced = result["unreplaced_stock_loss_dwellings"]
            net = result["signed_net_stock_change_dwellings"]
            removed = result["removed_stock_dwellings"]
            affected = result["existing_stock_affected_dwellings"]
            assert result["stock_flow_accounting_status"] == "exact_conditional_full_replacement_scenario"
            assert affected == existing and removed == existing
            assert replaced == min(g, existing)
            assert positive == max(0, g - existing)
            assert unreplaced == max(0, existing - g)
            assert net == g - existing
            assert net == g - removed
            assert net == positive - unreplaced
            assert replaced + positive == g
            assert positive >= 0 and unreplaced >= 0
            assert result["potential_additional_dwellings"] == positive
        # Partial existing stock withholds exact replacement/additional/net metrics.
        partial = spatial_capacity.calculate_area_capacity(
            gross_area_m2=gross_area,
            occupied_footprint_area_m2=0.0,
            existing_dwelling_count=None,
            constraint_nonoccupied_area_m2=0.0,
            scenario=scenario,
            area_type="redevelopment",
            opportunity_type="redevelopment_transformation",
        )
        assert partial["gross_new_stock_capacity_dwellings"] == gross_new
        for field in (
            "existing_stock_affected_dwellings",
            "removed_stock_dwellings",
            "replacement_or_redevelopment_capacity_dwellings",
            "potential_additional_dwellings",
            "positive_additional_dwellings",
            "potential_resident_capacity",
            "unreplaced_stock_loss_dwellings",
            "signed_net_stock_change_dwellings",
        ):
            assert partial[field] is None
        assert partial["stock_flow_accounting_status"] == "unavailable_existing_stock_incomplete"
    # Redevelopment stock loss coexists with greenfield additions in a portfolio.
    for scenario_name in ("low", "central", "high"):
        scenario = scenarios[scenario_name]
        redevelopment = spatial_capacity.calculate_area_capacity(
            gross_area_m2=gross_area,
            occupied_footprint_area_m2=0.0,
            existing_dwelling_count=100,
            constraint_nonoccupied_area_m2=0.0,
            scenario=scenario,
            area_type="redevelopment",
            opportunity_type="redevelopment_transformation",
        )
        greenfield = spatial_capacity.calculate_area_capacity(
            gross_area_m2=gross_area,
            occupied_footprint_area_m2=0.0,
            existing_dwelling_count=0,
            constraint_nonoccupied_area_m2=0.0,
            scenario=scenario,
            area_type="development",
            opportunity_type="designated_development",
        )
        assert redevelopment["positive_additional_dwellings"] == 0
        assert redevelopment["unreplaced_stock_loss_dwellings"] > 0
        assert redevelopment["signed_net_stock_change_dwellings"] < 0
        assert greenfield["potential_additional_dwellings"] > 0
        portfolio_positive = (
            redevelopment["positive_additional_dwellings"]
            + greenfield["positive_additional_dwellings"]
        )
        portfolio_loss = (
            redevelopment["unreplaced_stock_loss_dwellings"]
            + greenfield["unreplaced_stock_loss_dwellings"]
        )
        portfolio_net = (
            redevelopment["signed_net_stock_change_dwellings"]
            + greenfield["signed_net_stock_change_dwellings"]
        )
        assert portfolio_positive == greenfield["positive_additional_dwellings"]
        assert portfolio_net == portfolio_positive - portfolio_loss


def test_k4_missing_geometry_full_overlap_advisory_constraints_and_partial_coverage(
    tmp_path, monkeypatch
):
    # Missing geometry is distinguished from complete overlap allocation.
    case = tmp_path / "missing-overlap"
    plan_rows = [
        _plan_row("D1", geometry=_box(0, 0, 100, 100)),
        _plan_row("D2", geometry=_box(200, 0, 300, 100)),
        _plan_row("D3", geometry=_box(200, 0, 300, 100)),
    ]
    regulations = [
        _regulation("P1", "D1"),
        _regulation("P1", "D2"),
        _regulation("P1", "D3"),
    ]
    _run_planning(case, monkeypatch, plan_rows, regulations)

    def remove_d1_geometry(result_dir):
        frame = gpd.read_parquet(result_dir / "development_areas.parquet")
        frame = frame.loc[frame["area_id"].astype(str) != "D1"].copy()
        frame.to_parquet(result_dir / "development_areas.parquet", index=False)
        rows = _read_csv(result_dir / "development_area_inventory.csv")
        for row in rows:
            if row["area_id"] == "D1":
                row["geometry_status"] = "unavailable_geometry"
        _write_csv(
            result_dir / "development_area_inventory.csv",
            rows,
            list(rows[0].keys()),
        )

    _mutate_planning(case, remove_d1_geometry)
    checkpoint, _ = _capacity_run(case)
    base = case / "capacity" / checkpoint["result_directory"]
    capacity = {
        row["area_id"]: row
        for row in _read_csv(base / "area_capacity.csv")
        if row["capacity_scenario_id"] == "central"
    }
    assert capacity["D1"]["capacity_status"] == "unavailable_missing_effective_plan_geometry"
    assert capacity["D1"]["conditional_gross_capacity_dwellings"] == ""
    assert capacity["D2"]["capacity_status"].startswith("conditional_capacity")
    assert float(capacity["D2"]["unique_allocated_area_m2"]) == pytest.approx(10_000.0)
    assert capacity["D3"]["capacity_status"] == "unavailable_fully_overlapped_by_other_capacity_area"
    assert capacity["D3"]["capacity_geometry_status"] == "fully_overlapped_by_other_capacity_area"
    coverage = _read_csv(base / "opportunity_coverage.csv")
    assert any(
        row["area_type"] == "development"
        and row["capacity_geometry_status"] == "missing_effective_plan_geometry"
        and int(row["count"]) >= 1
        for row in coverage
    )
    assert any(
        row["capacity_geometry_status"] == "fully_overlapped_by_other_capacity_area"
        and int(row["count"]) >= 1
        for row in coverage
    )
    checks = {row["check"]: row for row in _read_csv(base / "capacity_validation.csv")}
    assert checks["opportunity_coverage_reconciliation"]["status"] == "passed"

    # Advisory-only constraint coverage cannot establish zero deduction.
    case_advisory = tmp_path / "advisory"
    _run_planning(
        case_advisory,
        monkeypatch,
        [_plan_row("A1", geometry=_box(0, 0, 100, 100))],
        [_regulation("P1", "A1")],
        [_constraint_frame(_box(0, 0, 100, 100), legal_status="advisory")],
    )
    def make_advisory_only(result_dir):
        rows = _read_csv(result_dir / "constraint_coverage.csv")
        for row in rows:
            if row.get("legal_status") in {"legally_binding", "potentially_limiting"}:
                row["numeric_known"] = "False"
                row["coverage_status"] = "unavailable"
                row["source_date_known"] = "False"
                row["inventory_complete"] = "False"
                row["spatial_coverage_status"] = "unavailable"
            if row.get("legal_status") == "advisory":
                row["numeric_known"] = "True"
        _write_csv(
            result_dir / "constraint_coverage.csv",
            rows,
            list(rows[0].keys()),
        )

    _mutate_planning(case_advisory, make_advisory_only)
    checkpoint_adv, _ = _capacity_run(case_advisory)
    base_adv = case_advisory / "capacity" / checkpoint_adv["result_directory"]
    adv_capacity = {
        row["area_id"]: row
        for row in _read_csv(base_adv / "area_capacity.csv")
        if row["capacity_scenario_id"] == "central"
    }
    assert adv_capacity["A1"]["capacity_status"] == "unavailable_missing_applicable_constraint_coverage"
    assert adv_capacity["A1"]["applicable_constraint_coverage_status"] == "advisory_only_unavailable"
    assert adv_capacity["A1"]["conditional_gross_capacity_dwellings"] == ""
    assert "advisory_only_constraint_coverage_cannot_establish_zero_deduction" in adv_capacity["A1"]["limitations"]

    # Verified zero applicable intersection still yields conditional capacity.
    case_zero = tmp_path / "zero"
    _run_planning(
        case_zero,
        monkeypatch,
        [_plan_row("Z1", geometry=_box(0, 0, 100, 100))],
        [_regulation("P1", "Z1")],
        [_constraint_frame(_box(500, 500, 600, 600), legal_status="legally_binding")],
    )
    checkpoint_zero, _ = _capacity_run(case_zero)
    base_zero = case_zero / "capacity" / checkpoint_zero["result_directory"]
    zero_capacity = {
        row["area_id"]: row
        for row in _read_csv(base_zero / "area_capacity.csv")
        if row["capacity_scenario_id"] == "central"
    }
    assert zero_capacity["Z1"]["capacity_status"].startswith("conditional_capacity")
    assert float(zero_capacity["Z1"]["applicable_constraint_area_m2"]) == pytest.approx(0.0)
    assert float(zero_capacity["Z1"]["constraint_deduction_area_m2"]) == pytest.approx(0.0)
    assert float(zero_capacity["Z1"]["conditional_gross_capacity_dwellings"]) > 0

    # Partial applicable constraint inventory yields clearly named partial-input scenario.
    case_partial = tmp_path / "partial"
    _run_planning(
        case_partial,
        monkeypatch,
        [_plan_row("P1A", geometry=_box(0, 0, 100, 100))],
        [_regulation("P1", "P1A")],
        [
            _constraint_frame(_box(0, 0, 50, 100), constraint_id="C1", layer_id="flood_a"),
            _constraint_frame(
                _box(50, 0, 100, 100),
                constraint_id="C2",
                layer_id="flood_b",
                layer_name="Záplava 2",
            ),
        ],
    )

    def make_partial(result_dir):
        rows = _read_csv(result_dir / "constraint_coverage.csv")
        marked = False
        for row in rows:
            if row.get("legal_status") in {"legally_binding", "potentially_limiting"} and not marked:
                row["numeric_known"] = "False"
                row["coverage_status"] = "unavailable"
                marked = True
        assert marked
        _write_csv(result_dir / "constraint_coverage.csv", rows, list(rows[0].keys()))

    _mutate_planning(case_partial, make_partial)
    checkpoint_partial, _ = _capacity_run(case_partial)
    base_partial = case_partial / "capacity" / checkpoint_partial["result_directory"]
    partial_capacity = {
        row["area_id"]: row
        for row in _read_csv(base_partial / "area_capacity.csv")
        if row["capacity_scenario_id"] == "central"
    }
    assert partial_capacity["P1A"]["capacity_status"].startswith("conditional_capacity_partial_inputs")
    assert partial_capacity["P1A"]["applicable_constraint_coverage_status"] == "partial"
    assert "applicable_constraint_coverage_partial_observed_layers_only" in partial_capacity["P1A"]["limitations"]
    assert float(partial_capacity["P1A"]["conditional_gross_capacity_dwellings"]) > 0
    partial_summary = {
        row["capacity_scenario_id"]: row
        for row in _read_csv(base_partial / "capacity_summary.csv")
    }
    assert "partial_inputs" in partial_summary["central"]["capacity_status"]
    assert partial_summary["central"]["eligibility_coverage_status"] == "complete"

    # Partial eligibility/non-modelled opportunities alongside evaluated area are disclosed.
    case_mix = tmp_path / "partial-eligibility"
    _run_planning(
        case_mix,
        monkeypatch,
        [
            _plan_row("EVAL", geometry=_box(0, 0, 100, 100)),
            _plan_row(
                "COND",
                functional_use="smíšené obytné",
                residential_eligible="conditional",
                geometry=_box(100, 0, 200, 100),
            ),
        ],
        [
            _regulation("P1", "EVAL"),
            _regulation("P1", "COND", residential_eligible="conditional"),
        ],
    )
    checkpoint_mix, _ = _capacity_run(case_mix)
    base_mix = case_mix / "capacity" / checkpoint_mix["result_directory"]
    mix_summary = {
        row["capacity_scenario_id"]: row
        for row in _read_csv(base_mix / "capacity_summary.csv")
    }
    central_mix = mix_summary["central"]
    assert central_mix["capacity_evaluated_area_count"] == "1"
    assert int(central_mix["conditional_restriction_not_modelled_count"]) == 1
    assert int(central_mix["non_modelled_opportunity_count"]) >= 1
    assert "partial_non_modelled_opportunities" in central_mix["capacity_status"]
    assert central_mix["eligibility_coverage_status"] == "partial_non_modelled_opportunities_present"
    mix_coverage = _read_csv(base_mix / "opportunity_coverage.csv")
    conditional_rows = [
        row for row in mix_coverage if row["opportunity_type"] == "conditional_restriction_not_modelled"
    ]
    assert conditional_rows and sum(int(row["count"]) for row in conditional_rows) == 1


def _synthetic_demand_info(
    *,
    opening=2025,
    horizon=2040,
    years_projected=None,
    gross=100.0,
    losses=10.0,
    additional=100.0,
    status="conditional_scenario",
    annual_rows=None,
):
    if years_projected is None:
        years_projected = horizon - opening
    horizon_row = {
        "scenario_id": "s1",
        "demographic_scenario": "recent",
        "assumption_profile": "households_as_in_2021",
        "stock_scenario": "reference",
        "opening_year": str(opening),
        "horizon_year": str(horizon),
        "years_projected": str(years_projected),
        "status": status,
        "municipality_code": CODE,
        "additional_occupied_requirement": str(additional),
        "cumulative_gross_new_construction": str(gross),
        "cumulative_losses": str(losses),
        "historical_mean_annual_completions": "5.0",
        "historical_window_years": "10",
        "households_change": str(additional),
        "population_change": "100.0",
    }
    if annual_rows is None:
        annual_rows = []
        years = max(1, horizon - opening)
        cumulative_additional = 0.0
        cumulative_gross = 0.0
        cumulative_losses = 0.0
        for year in range(opening + 1, horizon + 1):
            annual_additional = additional / years
            annual_gross = gross / years
            annual_losses = losses / years
            cumulative_additional += annual_additional
            cumulative_gross += annual_gross
            cumulative_losses += annual_losses
            annual_rows.append(
                {
                    "scenario_id": "s1",
                    "year": str(year),
                    "status": status,
                    "municipality_code": CODE,
                    "annual_additional_occupied_requirement": str(annual_additional),
                    "cumulative_additional_occupied_requirement": str(cumulative_additional),
                    "gross_new_construction": str(annual_gross),
                    "cumulative_gross_new_construction": str(cumulative_gross),
                    "replacement_need_within_occupied_gap": "0.0",
                    "losses": str(annual_losses),
                    "cumulative_losses": str(cumulative_losses),
                }
            )
    return {
        "horizon_rows": [horizon_row],
        "construction_requirement_rows": annual_rows,
        "horizon_fieldnames": list(horizon_row),
        "construction_requirement_fieldnames": (
            list(annual_rows[0]) if annual_rows else []
        ),
    }


def _synthetic_comparison_inputs(
    *,
    as_of="2025-01-01",
    effective_date="2025-01-01",
    capacity_gross=130.0,
    capacity_additional=100.0,
    capacity_net=100.0,
    capacity_replacement=0.0,
    capacity_unreplaced=0.0,
    capacity_affected=0.0,
    redevelopment=False,
):
    scenario_version, scenarios = spatial_capacity.validate_capacity_scenarios()
    summary_rows = []
    for name in ("low", "central", "high"):
        summary_rows.append(
            {
                "capacity_scenario_id": name,
                "capacity_status": "conditional_capacity",
                "gross_new_stock_capacity_dwellings": capacity_gross,
                "conditional_gross_capacity_dwellings": capacity_gross,
                "potential_additional_dwellings": capacity_additional,
                "positive_additional_dwellings": capacity_additional,
                "signed_net_stock_change_dwellings": capacity_net,
                "replacement_or_redevelopment_capacity_dwellings": capacity_replacement,
                "unreplaced_stock_loss_dwellings": capacity_unreplaced,
                "existing_stock_affected_dwellings": capacity_affected,
                "additional_capacity_lower_bound": capacity_additional,
                "additional_capacity_upper_bound": capacity_additional,
                "signed_net_stock_change_lower_bound": capacity_net,
                "signed_net_stock_change_upper_bound": capacity_net,
                "replacement_capacity_lower_bound": capacity_replacement,
                "replacement_capacity_upper_bound": capacity_replacement,
                "existing_dwelling_data_complete": True,
            }
        )
    inventory_rows = [
        {
            "plan_id": "P1",
            "area_id": "A1",
            "plan_status": "effective",
            "analysis_included": True,
            "effective_date": effective_date,
            "residential_opportunity_type": (
                "redevelopment_transformation" if redevelopment else "designated_development"
            ),
            "capacity_relevant": True,
        }
    ]
    planning_info = {
        "as_of": as_of,
        "summary": {"as_of_date": as_of},
    }
    return (
        {"code": CODE},
        planning_info,
        inventory_rows,
        summary_rows,
        scenarios,
        scenario_version,
    )


def test_k5_temporal_slice_schedule_statuses_and_gross_net_concepts(tmp_path):
    # 1-year vs 15-year horizons are not equated and linear schedule is prorated.
    for horizon, expected_overlap, expected_fraction in (
        (2026, 1.0, 1.0 / 15.0),
        (2040, 15.0, 1.0),
    ):
        (
            municipality,
            planning_info,
            inventory_rows,
            summary_rows,
            scenarios,
            scenario_version,
        ) = _synthetic_comparison_inputs()
        demand_info = _synthetic_demand_info(opening=2025, horizon=horizon)
        rows, summary_map = spatial_capacity_workflow._prepare_demand_comparison(
            municipality,
            planning_info,
            demand_info,
            inventory_rows,
            summary_rows,
            scenarios,
            scenario_version,
            [],
        )
        central = next(
            row
            for row in rows
            if row["capacity_scenario_id"] == "central"
            and row["demand_scenario_id"] == "s1"
        )
        assert central["comparison_status"] == "conditional_demand_comparison"
        assert float(central["remaining_overlap_years"]) == pytest.approx(expected_overlap)
        assert float(central["linear_annual_realization_fraction"]) == pytest.approx(
            expected_fraction
        )
        assert float(central["conditional_deliverable_gross_dwellings_within_remaining_overlap"]) == pytest.approx(
            130.0 * 0.5 * expected_fraction
        )
        assert float(central["conditional_gross_annual_equivalent_dwellings_per_year"]) == pytest.approx(
            130.0 * 0.5 / 15.0
        )
        assert summary_map["central_compatible"] == 1

    # Exact same-year after-horizon planning date is incompatible with horizon.
    (
        municipality,
        planning_info,
        inventory_rows,
        summary_rows,
        scenarios,
        scenario_version,
    ) = _synthetic_comparison_inputs(as_of="2030-12-31", effective_date="2025-01-01")
    demand_info = _synthetic_demand_info(opening=2025, horizon=2030)
    rows, _ = spatial_capacity_workflow._prepare_demand_comparison(
        municipality,
        planning_info,
        demand_info,
        inventory_rows,
        summary_rows,
        scenarios,
        scenario_version,
        [],
    )
    for row in rows:
        assert row["comparison_status"] == "incompatible_plan_snapshot_outside_demand_horizon"
        assert row["gross_capacity_minus_gross_new_construction_requirement_dwellings"] is None
        assert row["conditional_deliverable_gross_dwellings_within_remaining_overlap"] is None

    # Inconsistent positive integer years_projected is rejected.
    (
        municipality,
        planning_info,
        inventory_rows,
        summary_rows,
        scenarios,
        scenario_version,
    ) = _synthetic_comparison_inputs()
    demand_info = _synthetic_demand_info(opening=2025, horizon=2030, years_projected=4)
    rows, _ = spatial_capacity_workflow._prepare_demand_comparison(
        municipality,
        planning_info,
        demand_info,
        inventory_rows,
        summary_rows,
        scenarios,
        scenario_version,
        [],
    )
    assert all(row["comparison_status"] == "incompatible_demand_years_projected" for row in rows)
    # Missing/mismatched annual year count is rejected as annual slice incompatibility.
    annual = _synthetic_demand_info(opening=2025, horizon=2027)["construction_requirement_rows"][:-1]
    demand_info = _synthetic_demand_info(opening=2025, horizon=2027, annual_rows=annual)
    rows, _ = spatial_capacity_workflow._prepare_demand_comparison(
        municipality,
        planning_info,
        demand_info,
        inventory_rows,
        summary_rows,
        scenarios,
        scenario_version,
        [],
    )
    assert all(
        row["comparison_status"] == "incompatible_demand_annual_slice" for row in rows
    )

    # Rejected and unknown demand statuses block comparisons.
    for status, expected_status in (
        ("rejected", "unavailable_demand_status_rejected"),
        ("mystery_status", "incompatible_unknown_demand_status"),
    ):
        demand_info = _synthetic_demand_info(status=status)
        rows, _ = spatial_capacity_workflow._prepare_demand_comparison(
            municipality,
            planning_info,
            demand_info,
            inventory_rows,
            summary_rows,
            scenarios,
            scenario_version,
            [],
        )
        for row in rows:
            assert row["comparison_status"] == expected_status
            assert row["gross_capacity_minus_gross_new_construction_requirement_dwellings"] is None
            assert row["net_stock_change_minus_additional_occupied_requirement_dwellings"] is None

    # Gross 130 / net 100 are matched to distinct demand concepts; signed occupied
    # decline and zero denominator ratios are handled without fake ratios.
    (
        municipality,
        planning_info,
        inventory_rows,
        summary_rows,
        scenarios,
        scenario_version,
    ) = _synthetic_comparison_inputs(
        capacity_gross=130.0,
        capacity_additional=100.0,
        capacity_net=100.0,
        redevelopment=True,
    )
    demand_info = _synthetic_demand_info(
        opening=2025, horizon=2040, gross=100.0, losses=10.0, additional=-20.0
    )
    rows, _ = spatial_capacity_workflow._prepare_demand_comparison(
        municipality,
        planning_info,
        demand_info,
        inventory_rows,
        summary_rows,
        scenarios,
        scenario_version,
        [],
    )
    central = next(
        row
        for row in rows
        if row["capacity_scenario_id"] == "central"
        and row["demand_scenario_id"] == "s1"
    )
    assert central["comparison_status"] == "conditional_demand_comparison"
    assert float(central["remaining_additional_occupied_requirement"]) == pytest.approx(-20.0)
    assert float(
        central["gross_capacity_minus_gross_new_construction_requirement_dwellings"]
    ) == pytest.approx(30.0)
    assert float(
        central["gross_capacity_vs_gross_new_construction_requirement_contextual_ratio"]
    ) == pytest.approx(1.3)
    assert float(
        central["net_stock_change_minus_additional_occupied_requirement_dwellings"]
    ) == pytest.approx(120.0)
    assert central["net_stock_change_vs_additional_occupied_requirement_contextual_ratio"] is None
    assert "full_replacement_redevelopment" in central["gross_comparison_assumption"]
    assert "not_demand_satisfaction" in central["conditionality"]
    # Zero occupied change: signed difference is preserved, ratio withheld.
    demand_zero = _synthetic_demand_info(
        opening=2025, horizon=2040, gross=100.0, losses=10.0, additional=0.0
    )
    rows_zero, _ = spatial_capacity_workflow._prepare_demand_comparison(
        municipality,
        planning_info,
        demand_zero,
        inventory_rows,
        summary_rows,
        scenarios,
        scenario_version,
        [],
    )
    central_zero = next(
        row
        for row in rows_zero
        if row["capacity_scenario_id"] == "central"
        and row["demand_scenario_id"] == "s1"
    )
    assert central_zero["net_stock_change_vs_additional_occupied_requirement_contextual_ratio"] is None
    assert float(
        central_zero["net_stock_change_minus_additional_occupied_requirement_dwellings"]
    ) == pytest.approx(100.0)
    # Loss-bearing redevelopment: replacement vs modeled exogenous losses stays
    # separate and gross comparison still uses gross new-build capacity (130).
    replacement_summary = [dict(row) for row in summary_rows]
    for row in replacement_summary:
        row["replacement_or_redevelopment_capacity_dwellings"] = 30.0
        row["existing_stock_affected_dwellings"] = 30.0
        row["replacement_capacity_lower_bound"] = 30.0
        row["replacement_capacity_upper_bound"] = 30.0
    rows_loss, _ = spatial_capacity_workflow._prepare_demand_comparison(
        municipality,
        planning_info,
        demand_info,
        inventory_rows,
        replacement_summary,
        scenarios,
        scenario_version,
        [],
    )
    central_loss = next(
        row
        for row in rows_loss
        if row["capacity_scenario_id"] == "central"
        and row["demand_scenario_id"] == "s1"
    )
    assert float(
        central_loss["gross_capacity_minus_gross_new_construction_requirement_dwellings"]
    ) == pytest.approx(30.0)
    assert float(
        central_loss["replacement_units_minus_exogenous_losses_requirement_dwellings"]
    ) == pytest.approx(20.0)
    assert float(
        central_loss["replacement_units_vs_exogenous_losses_requirement_contextual_ratio"]
    ) == pytest.approx(3.0)


def test_k6_area_specific_conditions_coverage_and_density_calibration_boundaries(
    tmp_path, monkeypatch
):
    case = tmp_path / "case"
    plan_rows = [
        _plan_row(
            "V1",
            area_type="development",
            functional_use="smíšené obytné",
            geometry=_box(0, 0, 100, 100),
        ),
        _plan_row(
            "G1",
            area_type="development",
            functional_use="smíšené obytné",
            geometry=_box(100, 0, 200, 100),
        ),
    ]
    regulations = [
        _regulation("P1", "V1", regulation_id="R-V1-G"),
        {
            "plan_id": "P1",
            "area_id": "V1",
            "regulation_id": "R-V1-AREA",
            "regulation_name": "Specifická podmínka V1",
            "regulation_type": "area_specific_planning_condition",
            "regulation_text": (
                "Pro plochu V1 je vyžadována plánovací smlouva a územní studie; "
                "maximální výšková hladina zástavby je 11 m."
            ),
            "residential_eligibility_conditions": (
                "V1: plánovací smlouva, územní studie a maximální výšková hladina 11 m"
            ),
            "regulation_reference": "OOP test, PDF s. 55 (tištěné s. 51)",
            "page_reference": "PDF s. 55",
            "residential_eligible": "yes",
            "effective_date": "2024-01-01",
        },
        _regulation("P1", "G1", regulation_id="R-G1-G"),
    ]
    _run_planning(case, monkeypatch, plan_rows, regulations)
    checkpoint, _ = _capacity_run(case)
    base = case / "capacity" / checkpoint["result_directory"]
    inventory = {row["area_id"]: row for row in _read_csv(base / "residential_area_inventory.csv")}
    assert inventory["V1"]["area_specific_regulation_status"] == "verified_rule"
    assert inventory["V1"]["rule_conditionality_status"] == "conditional_on_unmodelled_area_specific_conditions"
    assert inventory["G1"]["area_specific_regulation_status"] == "not_supplied_unverified"
    assert inventory["G1"]["rule_conditionality_status"] == "conditional_on_unverified_area_specific_coverage"
    # Missing coverage is not verified absence.
    assert inventory["G1"]["area_specific_regulation_status"] != "verified_absent"
    capacity = {
        (row["area_id"], row["capacity_scenario_id"]): row
        for row in _read_csv(base / "area_capacity.csv")
    }
    assert capacity["V1", "central"]["capacity_status"].endswith(
        "_unmodelled_area_specific_conditions"
    )
    assert capacity["G1", "central"]["capacity_status"].endswith(
        "_unverified_area_specific_coverage"
    )
    assert float(capacity["V1", "central"]["conditional_gross_capacity_dwellings"]) > 0
    conditions = _read_csv(base / "development_conditions.csv")
    v1_conditions = [
        row
        for row in conditions
        if row["area_id"] == "V1" and row["condition_scope"] == "area_specific"
    ]
    assert v1_conditions
    assert any(
        row["condition_type"] == "area_specific_regulation_condition"
        and row["condition_identifier"] == "R-V1-AREA"
        and "plánovací smlouva" in row["condition_text"]
        and row["source_document"]
        and row["page_reference"] == "PDF s. 55"
        for row in v1_conditions
    )
    assert any(
        row["condition_type"] == "planning_agreement_reference"
        and row["condition_identifier"] == "R-V1-AREA"
        for row in v1_conditions
    )
    assert any(
        row["condition_type"] == "spatial_restriction_text"
        and "výšková" in row["condition_text"]
        and row["condition_identifier"] == "R-V1-AREA"
        for row in v1_conditions
    )
    summary = {
        row["capacity_scenario_id"]: row
        for row in _read_csv(base / "capacity_summary.csv")
    }
    central = summary["central"]
    assert int(central["area_specific_rule_verified_area_count"]) >= 1
    assert int(central["area_specific_rule_not_supplied_area_count"]) >= 1
    assumptions = _read_csv(base / "capacity_assumptions.csv")
    method_rows = {
        row["parameter"]: row
        for row in assumptions
        if row["row_type"] == "method_boundary"
    }
    density_definition = method_rows["density_calibration_limits"]["definition"]
    assert "12/20/30" in density_definition
    assert "not denominator-compatible" in density_definition
    assert "observed_gross_grid_context" in density_definition
    assert "not as a calibrated transfer or statutory limit" in density_definition
    rule_definition = method_rows["area_specific_rule_coverage"]["definition"]
    assert "not_supplied_unverified" in rule_definition
    assert "not verified absence" in rule_definition
    assert "does not claim compliance" in rule_definition
    assert "existing_building_assignment_and_partial_stock" in method_rows
    assert "demand_comparison_temporal_and_concept_semantics" in method_rows
    evidence = json.loads((base / "evidence.json").read_text(encoding="utf-8"))
    condition_findings = [
        finding
        for finding in evidence["findings"]
        if finding["id"].startswith("CONDITION-AREA-SPECIFIC-")
    ]
    assert any(
        "plánovací smlouva" in str(finding["value"])
        and "not translated into dwelling capacity" in finding["definition"]
        for finding in condition_findings
    )
    assert "density_calibration" in evidence["definitions"]
    assert "rule_conditionality" in evidence["definitions"]
    assert any(
        "default densities 12/20/30" in assumption.lower()
        or "12/20/30" in assumption
        for assumption in evidence["assumptions"]
    )
    report = (base / "report.md").read_text(encoding="utf-8")
    assert "plánovací smlouva" in report
    assert "12/20/30" in report
    assert "nejsou překládány na číselnou kapacitu" in report
    assert "potvrzenou nepřítomností" in report
    assert "R-V1-AREA" in report
    assert "ilustrativní" in report
    checks = {row["check"]: row for row in _read_csv(base / "capacity_validation.csv")}
    assert checks["area_specific_rule_coverage"]["status"] == "limited"


def test_k2_missing_area_geometry_never_publishes_complete_zero_stock():
    rows = [
        {
            "plan_id": "P1",
            "area_id": "MISSING",
            "plan_status": "effective",
            "analysis_included": True,
            "residential_opportunity_type": "designated_development",
            "capacity_relevant": True,
            "_capacity_relevant": True,
            "_geometry_missing": True,
            "_unique_geometry": None,
            "existing_dwelling_data_status": "unavailable",
        },
        {
            "plan_id": "P1",
            "area_id": "KNOWN",
            "plan_status": "effective",
            "analysis_included": True,
            "residential_opportunity_type": "designated_development",
            "capacity_relevant": True,
            "_capacity_relevant": True,
            "_geometry_missing": False,
            "_unique_geometry": _box(0, 0, 100, 100),
            "existing_dwelling_data_status": "unavailable",
        },
    ]
    points = gpd.GeoDataFrame(
        [
            {
                "building_id": "B1",
                "residential_type": "family",
                "dwelling_count": 2.0,
                "geometry": spf._point(50, 50),
            }
        ],
        geometry="geometry",
        crs="EPSG:5514",
    )
    upstream = {
        "point_data_status": "complete",
        "building_points": points,
        "building_footprints": gpd.GeoDataFrame(geometry=[], crs="EPSG:5514"),
    }
    allocated, summary = spatial_capacity_workflow._allocate_existing_dwellings(
        rows, upstream
    )
    by_area = {row["area_id"]: row for row in allocated}
    missing = by_area["MISSING"]
    assert missing["existing_dwelling_data_status"] == "unavailable_missing_area_geometry"
    assert missing["existing_dwelling_count_observed"] is None
    assert missing["existing_dwelling_count"] is None
    assert missing["existing_dwelling_count_lower_bound"] is None
    assert missing["existing_dwelling_count_upper_bound"] is None
    assert missing["existing_assigned_building_count"] is None
    known = by_area["KNOWN"]
    assert known["existing_dwelling_data_status"] == "complete"
    assert known["existing_dwelling_count_observed"] == 2
    assert known["existing_dwelling_count_upper_bound"] == 2
    assert summary["assignment_reconciled"] is True
    assert summary["capacity_relevant_assigned_building_count"] == 1
    assert summary["capacity_relevant_assigned_dwelling_count"] == 2


def test_k5_missing_or_invalid_replacement_need_is_not_zero_or_discarded(tmp_path):
    (
        municipality,
        planning_info,
        inventory_rows,
        summary_rows,
        scenarios,
        scenario_version,
    ) = _synthetic_comparison_inputs()
    base_demand = _synthetic_demand_info(opening=2025, horizon=2027)
    for variant in ("missing_column", "blank", "invalid", "negative"):
        annual = [dict(row) for row in base_demand["construction_requirement_rows"]]
        for index, row in enumerate(annual):
            if variant == "missing_column":
                row.pop("replacement_need_within_occupied_gap", None)
            elif variant == "blank":
                row["replacement_need_within_occupied_gap"] = ""
            elif variant == "invalid":
                if index == 0:
                    row["replacement_need_within_occupied_gap"] = "not-a-number"
            elif variant == "negative":
                if index == 0:
                    row["replacement_need_within_occupied_gap"] = "-2.0"
        demand_info = _synthetic_demand_info(
            opening=2025, horizon=2027, annual_rows=annual
        )
        rows, summary_map = spatial_capacity_workflow._prepare_demand_comparison(
            municipality,
            planning_info,
            demand_info,
            inventory_rows,
            summary_rows,
            scenarios,
            scenario_version,
            [],
        )
        central = next(
            row
            for row in rows
            if row["capacity_scenario_id"] == "central"
            and row["demand_scenario_id"] == "s1"
        )
        assert central["comparison_status"] == "conditional_demand_comparison"
        assert summary_map["central_compatible"] == 1
        assert central["remaining_replacement_need_within_occupied_gap"] is None
        assert float(
            central["remaining_gross_new_construction_requirement"]
        ) == pytest.approx(100.0)
        assert float(
            central["gross_capacity_minus_gross_new_construction_requirement_dwellings"]
        ) == pytest.approx(30.0)
        assert "replacement_need_within_occupied_gap_unavailable_not_zero" in central[
            "limitations"
        ]
    # A complete valid replacement-need series still sums normally.
    demand_valid = _synthetic_demand_info(opening=2025, horizon=2027)
    rows, _ = spatial_capacity_workflow._prepare_demand_comparison(
        municipality,
        planning_info,
        demand_valid,
        inventory_rows,
        summary_rows,
        scenarios,
        scenario_version,
        [],
    )
    central = next(
        row
        for row in rows
        if row["capacity_scenario_id"] == "central"
        and row["demand_scenario_id"] == "s1"
    )
    assert float(central["remaining_replacement_need_within_occupied_gap"]) == pytest.approx(0.0)
    assert "replacement_need_within_occupied_gap_unavailable_not_zero" not in central[
        "limitations"
    ]


def test_capacity_says_why_it_skipped_a_housing_demand_run(tmp_path, caplog):
    run = tmp_path / "demand"
    result = run / "results" / "abc"
    result.mkdir(parents=True)
    names = ("demand_scenarios_annual.csv", "baseline_stock.csv", "migration_turnover.csv")
    checkpoint = {"files": dict.fromkeys(names, "sha256"), "result_directory": "results/abc"}
    (run / "checkpoint.json").write_text(json.dumps(checkpoint))
    assert spatial_capacity_workflow._discover_housing_demand_run("Any", None, tmp_path) is None
    assert "Skipped housing-demand run" in caplog.text
