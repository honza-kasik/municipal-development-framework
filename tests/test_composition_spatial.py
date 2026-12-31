# ruff: noqa: E501
import builtins
import csv
import hashlib
import io
import json
import re
import shutil
from pathlib import Path

import pytest

from municipal_framework import cli, composition, dependencies, domains, evidence_policy, run_store
from municipal_framework.domains import peer_comparison
from municipal_framework.regulation_review import REVIEW_CONTRACT_VERSION
from tests import test_composition as ct

CODE = ct.CODE
NAME = ct.NAME
MUNICIPALITY = dict(ct.MUNICIPALITY)


def _csv_text(fields, rows):
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=list(fields), extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue()


def _write_run(run_dir, result_dir_name, files, fingerprint, state, execution_metadata=None):
    files = dict(files)
    if execution_metadata is not None:
        files["execution.json"] = execution_metadata
    run_dir = Path(run_dir)
    result = run_dir / "results" / result_dir_name
    result.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        path = result / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, (dict, list)):
            path.write_text(
                json.dumps(content, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
        else:
            path.write_text(str(content), encoding="utf-8")
    full = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(result.iterdir())
        if path.is_file()
    }
    execution_name = "execution.json" if execution_metadata is not None else None
    analytical = {
        name: digest for name, digest in full.items() if name != execution_name
    }
    checkpoint = {
        "state": state,
        "fingerprint": fingerprint,
        "validation_status": state,
        "analytical_fingerprint": fingerprint,
        "artifact_fingerprint": run_store.artifact_fingerprint(full),
        "result_directory": f"results/{result_dir_name}",
        "analytical_files": analytical,
        "files": full,
    }
    if execution_name:
        checkpoint["execution_metadata_file"] = execution_name
    (run_dir / "checkpoint.json").write_text(
        json.dumps(checkpoint, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return run_dir, result


SPATIAL_METRIC_IDS = {
    "municipality_area_m2": "SPATIAL-TERRITORY-MUNICIPALITY_AREA_M2",
    "cadastral_district_count": "SPATIAL-TERRITORY-CADASTRAL_DISTRICT_COUNT",
    "municipality_part_count": "SPATIAL-TERRITORY-MUNICIPALITY_PART_COUNT",
    "basic_settlement_unit_count": "SPATIAL-TERRITORY-BASIC_SETTLEMENT_UNIT_COUNT",
    "address_point_count": "SPATIAL-TERRITORY-ADDRESS_POINT_COUNT",
    "registered_building_object_records": "SPATIAL-TERRITORY-REGISTERED_BUILDING_OBJECT_RECORDS",
    "vfr_residential_building_count": "SPATIAL-TERRITORY-VFR_RESIDENTIAL_BUILDING_COUNT",
    "vfr_registered_dwelling_count": "SPATIAL-TERRITORY-VFR_REGISTERED_DWELLING_COUNT",
    "parcel_geometry_count": "SPATIAL-TERRITORY-PARCEL_GEOMETRY_COUNT",
    "parcel_declared_area_m2": "SPATIAL-TERRITORY-PARCEL_DECLARED_AREA_M2",
    "parcel_geometry_area_m2": "SPATIAL-TERRITORY-PARCEL_GEOMETRY_AREA_M2",
    "mapped_residential_footprint_coverage_pct": "SPATIAL-TERRITORY-MAPPED_RESIDENTIAL_FOOTPRINT_COVERAGE_PCT",
    "net_residential_density_recorded_dwellings_per_ha": "SPATIAL-TERRITORY-NET_RESIDENTIAL_DENSITY_RECORDED_DWELLINGS_PER_HA",
}

SPATIAL_VALUES = {
    "municipality_area_m2": "1000000.0",
    "cadastral_district_count": "2",
    "municipality_part_count": "2",
    "basic_settlement_unit_count": "4",
    "address_point_count": "100",
    "registered_building_object_records": "40",
    "vfr_residential_building_count": "25",
    "vfr_registered_dwelling_count": "50",
    "parcel_geometry_count": "120",
    "parcel_declared_area_m2": "999000.0",
    "parcel_geometry_area_m2": "999500.0",
    "mapped_residential_footprint_coverage_pct": "0.8",
    "net_residential_density_recorded_dwellings_per_ha": "40.0",
}


def make_spatial_run(
    run_dir,
    *,
    fingerprint="a" * 64,
    municipality=None,
    snapshot=None,
    source_dates=None,
    state="complete_with_limitations",
    findings=None,
    contract_edits=None,
    parameters_edits=None,
    execution_metadata=None,
    tamper=False,
):
    municipality = municipality or MUNICIPALITY
    result_name = fingerprint[:12]
    source_dates = source_dates or {"ruian": "2026-12-10", "vfr": "2026-10-31"}
    contract = {
        "contract_version": "1.2.0",
        "analytical_contract_version": "1.2.0",
        "municipality": municipality,
        "crs": {
            "analysis": "EPSG:5514",
            "web_geojson": "OGC:CRS84 (EPSG:4326 longitude, latitude)",
        },
        "datasets": {
            "territorial_structure.csv": {"fields": ["municipality_code"]},
            "land_categories.csv": {"fields": ["municipality_code"]},
            "residential_density.csv": {"fields": ["municipality_code"]},
            "registered_building_statistics.csv": {"fields": ["municipality_code"]},
            "spatial_layer_validation.csv": {"fields": ["municipality_code"]},
        },
        "layers": {
            "municipality_boundary": {
                "files": {
                    "metric": "municipality_boundary.parquet",
                    "web": "municipality_boundary.geojson",
                },
                "geometry_types": ["Polygon"],
                "key": "municipality_code",
            }
        },
        "consumption_contract": {
            "authoritative_statuses": ["validated", "validated_with_limitations"],
            "forbidden_interpretations": [
                "registered cadastral category as physical land cover or actual land use"
            ],
        },
        "layer_usability_contract": {"status": "limited_context_only"},
        "scope_restrictions": ["no_capacity_no_plan_interpetation"],
    }
    if contract_edits:
        contract.update(contract_edits)
    if findings is None:
        findings = [
            {
                "id": evidence_id,
                "kind": "observed_spatial_geometry",
                "field": field,
                "value": float(SPATIAL_VALUES[field]),
                "status": "validated_with_limitations",
                "source_ids": ["ruian_111111"],
                "dataset": "territorial_structure.csv",
                "row_key": f"municipality:{municipality['code']}",
            }
            for field, evidence_id in SPATIAL_METRIC_IDS.items()
        ]
        findings.extend(
            [
                {
                    "id": "SPATIAL-LAND-municipality-municipality-2-REGISTERED_AREA_M2",
                    "kind": "observed_registered",
                    "field": "registered_area_m2",
                    "dataset": "land_categories.csv",
                    "row_key": "municipality:municipality:2",
                    "value": 500000.0,
                    "status": "validated_with_limitations",
                    "source_ids": ["ruian_111111"],
                },
                {
                    "id": "SPATIAL-DENSITY-all_eligible_cells-all-gross_grid_recorded_dwellings_per_gross_ha",
                    "kind": "calculated_spatial",
                    "field": "gross_grid_recorded_dwellings_per_gross_ha",
                    "dataset": "residential_density.csv",
                    "row_key": "all_eligible_cells:all:gross_grid_recorded_dwellings_per_gross_ha",
                    "value": 4.5,
                    "status": "validated_with_limitations",
                    "source_ids": ["ruian_111111"],
                },
                {
                    "id": "SPATIAL-BUILDING-municipality-municipality-all-BUILDING_COUNT",
                    "kind": "observed_registered",
                    "field": "building_count",
                    "dataset": "registered_building_statistics.csv",
                    "row_key": "municipality:municipality:all",
                    "value": 25.0,
                    "status": "validated_with_limitations",
                    "source_ids": ["ruian_111111"],
                },
            ]
        )
    params = {
        "analytical_contract_version": "1.2.0",
        "output_contract_version": "1.2.0",
        "municipality": municipality,
        "requested_snapshot": snapshot,
        "spatial_reference_dates": source_dates,
        "resolved_source_dates": source_dates,
        "settings": {
            "grid_size_m": 200.0,
            "grid_min_buildings": 4,
            "grid_min_dwelling_coverage": 0.9,
            "grid_family_threshold": 0.8,
            "core_density_threshold": 10.0,
            "dominant_settlement_share": 0.6,
        },
        "source_state": {
            "ruian_111111": {"status": "available", "sha256": "1" * 64}
        },
    }
    if parameters_edits:
        params.update(parameters_edits)
    identity = {
        "analytical_fingerprint": fingerprint,
        "contract": {
            "analytical_contract_version": "1.2.0",
            "spatial_output_contract_version": "1.2.0",
        },
        "parameters": {
            "municipality": municipality,
            "requested_snapshot": params.get("requested_snapshot"),
            "settings": params.get("settings"),
            "source_state": params.get("source_state"),
        },
    }
    sources = {
        "verified_objects": {
            "ruian_111111": {
                "source_id": "ruian_111111",
                "family": "ruian",
                "status": "available",
                "url": "https://example.test/ruian",
                "sha256": "1" * 64,
                "dataset_reference_date": "2026-12-10",
                "crs": "EPSG:5514",
            }
        },
        "source_state": {"ruian_111111": {"status": "available"}},
        "rejected_or_unavailable": {},
    }
    territory = {
        "municipality_code": municipality["code"],
        "municipality_name": municipality["name"],
        **SPATIAL_VALUES,
        "status": "validated_with_limitations",
        "temporal_compatibility": "conditional_cross_vintage",
        "source_reference_dates": ";".join(
            f"{key}={value}" for key, value in sorted(source_dates.items())
        ),
    }
    files = {
        "geospatial_contract.json": contract,
        "parameters.json": params,
        "validation.json": {
            "status": state,
            "municipality": municipality,
            "spatial_reference_dates": source_dates,
            "vintage_compatibility": {"status": "conditional"},
            "limitations": ["mixed_reference_dates_conditional_cross_vintage"],
            "issues": [],
        },
        "evidence.json": {
            "status": state,
            "municipality": municipality,
            "findings": findings,
            "limitations": ["mixed_reference_dates_conditional_cross_vintage"],
        },
        "sources.json": sources,
        "run_identity.json": identity,
        "report.md": "# spatial\n",
        "territorial_structure.csv": _csv_text(list(territory.keys()), [territory]),
        "land_categories.csv": _csv_text(
            [
                "municipality_code",
                "geography_level",
                "category_code",
                "category_name",
                "category_status",
                "registered_area_m2",
                "registered_area_missing_count",
            ],
            [
                {
                    "municipality_code": municipality["code"],
                    "geography_level": "municipality",
                    "category_code": "2",
                    "category_name": "orná půda",
                    "category_status": "observed",
                    "registered_area_m2": "500000.0",
                    "registered_area_missing_count": "0",
                    "status": "validated_with_limitations",
                }
            ],
        ),
        "residential_density.csv": _csv_text(
            ["municipality_code", "geographic_group", "composition", "metric", "value", "median", "status"],
            [
                {
                    "municipality_code": municipality["code"],
                    "geographic_group": "all_eligible_cells",
                    "composition": "all",
                    "metric": "gross_grid_recorded_dwellings_per_gross_ha",
                    "value": "4.5",
                    "median": "4.5",
                    "status": "validated_with_limitations",
                }
            ],
        ),
        "registered_building_statistics.csv": _csv_text(
            ["municipality_code", "geography_level", "residential_type", "building_count"],
            [
                {
                    "municipality_code": municipality["code"],
                    "geography_level": "municipality",
                    "residential_type": "all",
                    "building_count": "25",
                    "status": "validated_with_limitations",
                }
            ],
        ),
        "spatial_layer_validation.csv": _csv_text(
            ["municipality_code", "status"], [{"municipality_code": municipality["code"], "status": "validated"}]
        ),
        "municipality_boundary.parquet": "PARQUET-STUB\n",
        "municipality_boundary.geojson": json.dumps(
            {"type": "FeatureCollection", "features": [], "crs": "EPSG:4326"}
        )
        + "\n",
    }
    if tamper:
        files["municipality_boundary.geojson"] = files["municipality_boundary.geojson"] + "tampered"
    run_dir = Path(run_dir)
    if run_dir.is_dir():
        shutil.rmtree(run_dir)
    return _write_run(run_dir, result_name, files, fingerprint, state, execution_metadata)


def make_planning_run(
    run_dir,
    *,
    fingerprint="b" * 64,
    municipality=None,
    spatial_fp="a" * 64,
    as_of="2026-12-15",
    local_inputs=None,
    effective_plan_area_count=5,
    effective_plan_gross_area_m2=500000.0,
    constraints_unavailable=1,
    constraints_partial=1,
    state="complete_with_limitations",
    findings=None,
    limitations=None,
    parameter_edits=None,
    contract_edits=None,
    validation_edits=None,
    execution_metadata=None,
):
    municipality = municipality or MUNICIPALITY
    local_inputs = list(local_inputs or [])
    result_name = fingerprint[:12]
    limitations = list(limitations or [])
    if effective_plan_area_count == 0 and "no_effective_machine_readable_plan_geometry; PDF/raster plans not converted" not in limitations:
        limitations.append("no_effective_machine_readable_plan_geometry; PDF/raster plans not converted")
    contract = {
        "contract_version": "1.1.0",
        "analytical_contract_version": "1.1.0",
        "municipality": municipality,
        "crs": {
            "analysis": "EPSG:5514",
            "web_geojson": "OGC:CRS84 (EPSG:4326 longitude, latitude)",
        },
        "datasets": {
            "development_area_inventory.csv": {"fields": ["municipality_code"]},
            "plan_documents.csv": {"fields": ["municipality_code"]},
            "plan_regulations.csv": {"fields": ["municipality_code"]},
            "planning_summary.csv": {"fields": ["municipality_code"]},
            "constraint_coverage.csv": {"fields": ["municipality_code"]},
        },
        "layers": {
            "development_areas": {
                "files": {
                    "metric": "development_areas.parquet",
                    "web": "development_areas.geojson",
                },
                "geometry_types": ["Polygon"],
                "key": "area_id",
            }
        },
        "consumption_contract": {
            "authoritative_statuses": ["validated", "validated_with_limitations"],
            "forbidden_interpretations": [
                "designated development area as legally available or buildable land"
            ],
        },
        "layer_usability_contract": {"status": "limited_context_only"},
    }
    if contract_edits:
        contract.update(contract_edits)
    summary = {
        "municipality_code": municipality["code"],
        "municipality_name": municipality["name"],
        "as_of_date": as_of,
        "upstream_spatial_analytical_fingerprint": spatial_fp,
        "plan_document_count": 3,
        "effective_plan_document_count": 1,
        "draft_plan_document_count": 1,
        "superseded_plan_document_count": 1,
        "local_plan_feature_count": effective_plan_area_count,
        "accepted_local_plan_feature_count": effective_plan_area_count,
        "effective_plan_area_count": effective_plan_area_count,
        "draft_plan_area_count": 0,
        "superseded_plan_area_count": 0,
        "excluded_plan_area_count": 0,
        "effective_plan_gross_area_sum_m2": effective_plan_gross_area_m2 if effective_plan_area_count else None,
        "effective_plan_dissolved_area_m2": effective_plan_area_count,
        "effective_plan_occupied_footprint_area_m2": 0.0,
        "constraint_layer_count": 5,
        "constraint_available_layer_count": max(0, 5 - (constraints_unavailable or 0) - (constraints_partial or 0)),
        "constraint_unavailable_layer_count": constraints_unavailable or 0,
        "constraint_partial_layer_count": constraints_partial or 0,
        "constraint_verified_absent_layer_count": 0,
        "constraint_overlap_layer_count": 1,
        "status": "validated_with_limitations",
    }
    params = {
        "analytical_contract_version": "1.1.0",
        "output_contract_version": "1.1.0",
        "municipality": municipality,
        "as_of": as_of,
        "local_inputs": local_inputs,
        "settings": {},
        "source_state": {},
        "upstream_spatial": {
            "analytical_fingerprint": spatial_fp,
            "contract_version": "1.2.0",
            "analytical_files": {},
        },
        "limitations": limitations,
    }
    if parameter_edits:
        params.update(parameter_edits)
    identity = {
        "analytical_fingerprint": fingerprint,
        "contract": {
            "analytical_contract_version": "1.1.0",
            "planning_output_contract_version": "1.1.0",
        },
        "parameters": {
            "municipality": municipality,
            "as_of": params.get("as_of"),
            "local_inputs": params.get("local_inputs"),
            "upstream_spatial": params.get("upstream_spatial"),
        },
    }
    if findings is None:
        findings = [
            {
                "id": "PLAN-REGISTRY-COUNT",
                "kind": "plan_registry_summary",
                "field": "plan_document_count",
                "value": 3,
                "status": "validated",
                "source_ids": ["upstream_spatial_run"],
            },
            {
                "id": "PLAN-EFFECTIVE-GEOMETRY-COUNT",
                "kind": "development_area_inventory",
                "field": "effective_plan_area_count",
                "value": effective_plan_area_count,
                "status": "validated_with_limitations",
                "source_ids": ["upstream_spatial_run"],
            },
        ]
    sources = {
        "verified_objects": {
            "upstream_spatial_run": {
                "source_id": "upstream_spatial_run",
                "family": "spatial_8a_upstream",
                "status": "available",
                "sha256": spatial_fp,
                "crs": "EPSG:5514/EPSG:4326",
                "provider": "municipal_framework spatial (phase 8A)",
            }
        },
        "source_state": {
            "upstream_spatial_run": {
                "family": "spatial_8a_upstream",
                "status": "available",
                "sha256": spatial_fp,
            }
        },
        "rejected_or_unavailable": {
            "forest_protection_zone": {
                "family": "forest",
                "status": "unavailable",
                "coverage_status": "unavailable",
                "failure_class": "public_access_restricted",
            }
        },
        "local_inputs": local_inputs,
    }
    inventory_fields = [
        "municipality_code",
        "plan_id",
        "plan_status",
        "applicable_as_of",
        "effective_date",
        "area_id",
    ]
    inventory_rows = []
    for index in range(max(0, effective_plan_area_count)):
        inventory_rows.append(
            {
                "municipality_code": municipality["code"],
                "plan_id": "plan-1",
                "plan_status": "effective",
                "applicable_as_of": "True",
                "effective_date": "2026-09-24",
                "area_id": f"A{index + 1}",
            }
        )
    files = {
        "geospatial_contract.json": contract,
        "parameters.json": params,
        "validation.json": {
            "status": state,
            "municipality": municipality,
            "as_of": params.get("as_of"),
            "upstream_spatial": {
                "analytical_fingerprint": spatial_fp,
                "contract_version": "1.2.0",
                "validation_status": "complete_with_limitations",
            },
            "limitations": limitations,
            "issues": [],
            "consumption_contract": {
                "authoritative_statuses": [
                    "validated",
                    "validated_with_limitations",
                ],
                "forbidden_interpretations": [
                    "designated development area as legally available or buildable land"
                ],
            },
            "hard_failure_checks": [],
        },
        "evidence.json": {
            "status": state,
            "municipality": municipality,
            "findings": findings,
            "limitations": limitations,
        },
        "sources.json": sources,
        "run_identity.json": identity,
        "report.md": "# planning\n",
        "planning_summary.csv": _csv_text(list(summary.keys()), [summary]),
        "development_area_inventory.csv": _csv_text(inventory_fields, inventory_rows),
        "plan_documents.csv": _csv_text(
            ["municipality_code", "plan_id", "plan_status", "effective_date"],
            [
                {
                    "municipality_code": municipality["code"],
                    "plan_id": "plan-1",
                    "plan_status": "effective",
                    "effective_date": "2026-09-24",
                }
            ],
        ),
        "plan_regulations.csv": _csv_text(
            ["municipality_code", "plan_id", "area_id", "regulation_id"],
            [
                {
                    "municipality_code": municipality["code"],
                    "plan_id": "plan-1",
                    "area_id": "A1",
                    "regulation_id": "R1",
                }
            ],
        ),
        "constraint_coverage.csv": _csv_text(
            ["municipality_code", "constraint_descriptor_id", "legal_status", "coverage_status"],
            [
                {
                    "municipality_code": municipality["code"],
                    "constraint_descriptor_id": "desc-1",
                    "legal_status": "legally_binding",
                    "coverage_status": "available_with_overlap",
                }
            ],
        ),
        "development_areas.parquet": "PARQUET-STUB\n",
        "development_areas.geojson": json.dumps(
            {"type": "FeatureCollection", "features": [], "crs": "EPSG:4326"}
        )
        + "\n",
    }
    if validation_edits:
        files["validation.json"] = {
            **files["validation.json"],
            **validation_edits,
        }
    run_dir = Path(run_dir)
    if run_dir.is_dir():
        shutil.rmtree(run_dir)
    return _write_run(run_dir, result_name, files, fingerprint, state, execution_metadata)


CAPACITY_SUMMARY_FIELDS = (
    "municipality_code",
    "municipality_name",
    "scenario_version",
    "capacity_scenario_id",
    "summary_scope",
    "status",
    "capacity_status",
    "plan_document_count",
    "effective_plan_area_count",
    "capacity_evaluated_area_count",
    "capacity_unavailable_area_count",
    "gross_designated_area_m2",
    "unique_allocated_area_m2",
    "existing_mapped_footprint_area_m2",
    "existing_dwelling_count_lower_bound",
    "existing_dwelling_count_upper_bound",
    "existing_dwelling_data_complete",
    "existing_dwelling_missing_attribute_count",
    "existing_dwelling_missing_geometry_count",
    "conditional_net_residential_area_m2",
    "gross_theoretical_capacity_dwellings",
    "conditional_gross_capacity_dwellings",
    "gross_new_stock_capacity_dwellings",
    "potential_additional_dwellings",
    "positive_additional_dwellings",
    "replacement_or_redevelopment_capacity_dwellings",
    "unreplaced_stock_loss_dwellings",
    "signed_net_stock_change_dwellings",
    "potential_resident_capacity",
    "additional_capacity_lower_bound",
    "additional_capacity_upper_bound",
    "replacement_capacity_lower_bound",
    "replacement_capacity_upper_bound",
    "signed_net_stock_change_lower_bound",
    "signed_net_stock_change_upper_bound",
    "unreplaced_stock_loss_lower_bound",
    "unreplaced_stock_loss_upper_bound",
    "existing_stock_affected_lower_bound",
    "existing_stock_affected_upper_bound",
    "removed_stock_lower_bound",
    "removed_stock_upper_bound",
    "resident_capacity_lower_bound",
    "resident_capacity_upper_bound",
    "modeled_opportunity_area_count",
    "non_modelled_opportunity_count",
    "non_modelled_opportunity_gross_area_m2",
    "non_modelled_opportunity_unknown_geometry_count",
    "area_specific_rule_verified_area_count",
    "area_specific_rule_not_supplied_area_count",
    "area_specific_rule_conflict_area_count",
    "eligibility_coverage_status",
    "stock_flow_accounting_status",
)

CAPACITY_EVIDENCE_SUFFIXES = {
    "capacity_evaluated_area_count": "EVALUATED-COUNT",
    "capacity_unavailable_area_count": "UNAVAILABLE-COUNT",
    "gross_theoretical_capacity_dwellings": "GROSS-THEORETICAL",
    "conditional_net_residential_area_m2": "CONDITIONAL-NET-AREA",
    "potential_additional_dwellings": "ADDITIONAL-DWELLINGS",
    "replacement_or_redevelopment_capacity_dwellings": "REPLACEMENT-POTENTIAL",
    "potential_resident_capacity": "RESIDENT-CAPACITY",
    "gross_new_stock_capacity_dwellings": "GROSS-NEW-STOCK",
    "signed_net_stock_change_dwellings": "SIGNED-NET-STOCK",
    "positive_additional_dwellings": "POSITIVE-ADDITIONAL",
    "unreplaced_stock_loss_dwellings": "UNREPLACED-LOSS",
    "additional_capacity_lower_bound": "ADDITIONAL-LOWER-BOUND",
    "additional_capacity_upper_bound": "ADDITIONAL-UPPER-BOUND",
    "replacement_capacity_lower_bound": "REPLACEMENT-LOWER-BOUND",
    "replacement_capacity_upper_bound": "REPLACEMENT-UPPER-BOUND",
    "signed_net_stock_change_lower_bound": "SIGNED-NET-LOWER-BOUND",
    "signed_net_stock_change_upper_bound": "SIGNED-NET-UPPER-BOUND",
    "non_modelled_opportunity_count": "NON-MODELED-OPPORTUNITY-COUNT",
    "area_specific_rule_verified_area_count": "AREA-SPECIFIC-RULE-VERIFIED",
    "area_specific_rule_not_supplied_area_count": "AREA-SPECIFIC-RULE-NOT-SUPPLIED",
    "area_specific_rule_conflict_area_count": "AREA-SPECIFIC-RULE-CONFLICT",
    "eligibility_coverage_status": "ELIGIBILITY-COVERAGE-STATUS",
    "stock_flow_accounting_status": "STOCK-FLOW-ACCOUNTING-STATUS",
}

SCENARIO_VALUES = {
    "low": {
        "conditional_net_residential_area_m2": "137388.4",
        "gross_theoretical_capacity_dwellings": "682",
        "conditional_gross_capacity_dwellings": "119",
        "gross_new_stock_capacity_dwellings": "119",
        "potential_additional_dwellings": None,
        "replacement_or_redevelopment_capacity_dwellings": None,
        "signed_net_stock_change_dwellings": None,
        "potential_resident_capacity": None,
        "additional_capacity_lower_bound": "78",
        "additional_capacity_upper_bound": "115",
        "replacement_capacity_lower_bound": "4",
        "replacement_capacity_upper_bound": "41",
        "signed_net_stock_change_lower_bound": None,
        "signed_net_stock_change_upper_bound": "91",
        "resident_capacity_lower_bound": "163.8",
        "resident_capacity_upper_bound": "241.5",
    },
    "central": {
        "conditional_net_residential_area_m2": "289874.4",
        "gross_theoretical_capacity_dwellings": "1170",
        "conditional_gross_capacity_dwellings": "538",
        "gross_new_stock_capacity_dwellings": "538",
        "potential_additional_dwellings": None,
        "replacement_or_redevelopment_capacity_dwellings": None,
        "signed_net_stock_change_dwellings": None,
        "potential_resident_capacity": None,
        "additional_capacity_lower_bound": "361",
        "additional_capacity_upper_bound": "531",
        "replacement_capacity_lower_bound": "7",
        "replacement_capacity_upper_bound": "177",
        "signed_net_stock_change_lower_bound": None,
        "signed_net_stock_change_upper_bound": "510",
        "resident_capacity_lower_bound": "866.4",
        "resident_capacity_upper_bound": "1274.4",
    },
    "high": {
        "conditional_net_residential_area_m2": "440246.8",
        "gross_theoretical_capacity_dwellings": "1777",
        "conditional_gross_capacity_dwellings": "1279",
        "gross_new_stock_capacity_dwellings": "1279",
        "potential_additional_dwellings": None,
        "replacement_or_redevelopment_capacity_dwellings": None,
        "signed_net_stock_change_dwellings": None,
        "potential_resident_capacity": None,
        "additional_capacity_lower_bound": "858",
        "additional_capacity_upper_bound": "1269",
        "replacement_capacity_lower_bound": "10",
        "replacement_capacity_upper_bound": "421",
        "signed_net_stock_change_lower_bound": None,
        "signed_net_stock_change_upper_bound": "1251",
        "resident_capacity_lower_bound": "2316.6",
        "resident_capacity_upper_bound": "3426.3",
    },
}

CAPACITY_SCENARIOS = {
    "low": {
        "dwelling_density_per_net_residential_ha": 12.0,
        "residential_share_of_available_land": 0.65,
        "public_space_infrastructure_deduction_share": 0.3,
        "constraint_overlay_deduction_share": 0.5,
        "realization_rate_within_horizon": 0.25,
        "delivery_period_years": 20.0,
        "residents_per_additional_dwelling": 2.1,
    },
    "central": {
        "dwelling_density_per_net_residential_ha": 20.0,
        "residential_share_of_available_land": 0.8,
        "public_space_infrastructure_deduction_share": 0.2,
        "constraint_overlay_deduction_share": 0.25,
        "realization_rate_within_horizon": 0.5,
        "delivery_period_years": 15.0,
        "residents_per_additional_dwelling": 2.4,
    },
    "high": {
        "dwelling_density_per_net_residential_ha": 30.0,
        "residential_share_of_available_land": 0.9,
        "public_space_infrastructure_deduction_share": 0.1,
        "constraint_overlay_deduction_share": 0.1,
        "realization_rate_within_horizon": 0.75,
        "delivery_period_years": 10.0,
        "residents_per_additional_dwelling": 2.7,
    },
}


def make_capacity_run(
    run_dir,
    *,
    fingerprint="c" * 64,
    municipality=None,
    spatial_fp="a" * 64,
    planning_fp="b" * 64,
    planning_as_of="2026-12-15",
    scenario_version="1.0.0",
    scenarios=None,
    housing_demand_fp=None,
    housing_demand_scope=None,
    unavailable_geometry=False,
    summary_overrides=None,
    comparison_rows=None,
    findings=None,
    local_inputs=None,
    state="complete_with_limitations",
    parameter_edits=None,
    contract_edits=None,
    validation_edits=None,
    execution_metadata=None,
):
    municipality = municipality or MUNICIPALITY
    scenarios = scenarios or CAPACITY_SCENARIOS
    local_inputs = list(local_inputs or [])
    summary_overrides = summary_overrides or {}
    result_name = fingerprint[:12]
    contract = {
        "contract_version": "1.1.0",
        "analytical_contract_version": "1.1.0",
        "municipality": municipality,
        "crs": {
            "analysis": "EPSG:5514",
            "web_geojson": "OGC:CRS84 (EPSG:4326 longitude, latitude)",
        },
        "datasets": {
            "capacity_summary.csv": {"fields": ["capacity_scenario_id"]},
            "area_capacity.csv": {"fields": ["capacity_scenario_id"]},
            "capacity_demand_comparison.csv": {"fields": ["capacity_scenario_id"]},
            "opportunity_coverage.csv": {"fields": ["opportunity_type"]},
            "capacity_assumptions.csv": {"fields": ["scenario_id"]},
            "residential_area_inventory.csv": {"fields": ["area_id"]},
        },
        "layers": {
            "capacity_areas": {
                "files": {
                    "metric": "capacity_areas.parquet",
                    "web": "capacity_areas.geojson",
                },
                "geometry_types": ["Polygon"],
                "key": "capacity_area_uid",
            }
        },
        "consumption_contract": {
            "authoritative_statuses": ["validated", "validated_with_limitations"],
            "forbidden_interpretations": [
                "designated development area as legally available or buildable land"
            ],
        },
        "layer_usability_contract": {"status": "conditional_capacity_only"},
    }
    if contract_edits:
        contract.update(contract_edits)
    summary_rows = []
    for name in ("low", "central", "high"):
        row = {
            "municipality_code": municipality["code"],
            "municipality_name": municipality["name"],
            "scenario_version": scenario_version,
            "capacity_scenario_id": name,
            "summary_scope": "municipality",
            "status": "validated_with_limitations",
            "capacity_status": "conditional_capacity_partial_inputs",
            "plan_document_count": 3,
            "effective_plan_area_count": 5,
            "capacity_evaluated_area_count": 5,
            "capacity_unavailable_area_count": 0,
            "gross_designated_area_m2": "605333.0",
            "unique_allocated_area_m2": "605333.0",
            "existing_mapped_footprint_area_m2": "13334.0",
            "existing_dwelling_count_lower_bound": "85",
            "existing_dwelling_count_upper_bound": None,
            "existing_dwelling_data_complete": "False",
            "existing_dwelling_missing_attribute_count": "0",
            "existing_dwelling_missing_geometry_count": "0",
            "potential_additional_dwellings": None,
            "positive_additional_dwellings": None,
            "replacement_or_redevelopment_capacity_dwellings": None,
            "unreplaced_stock_loss_dwellings": None,
            "signed_net_stock_change_dwellings": None,
            "potential_resident_capacity": None,
            "unreplaced_stock_loss_lower_bound": "20",
            "unreplaced_stock_loss_upper_bound": None,
            "existing_stock_affected_lower_bound": "20",
            "existing_stock_affected_upper_bound": None,
            "removed_stock_lower_bound": "20",
            "removed_stock_upper_bound": None,
            "modeled_opportunity_area_count": "5",
            "non_modelled_opportunity_count": "7",
            "non_modelled_opportunity_gross_area_m2": "12345.0",
            "non_modelled_opportunity_unknown_geometry_count": "0",
            "area_specific_rule_verified_area_count": "2",
            "area_specific_rule_not_supplied_area_count": "1",
            "area_specific_rule_conflict_area_count": "0",
            "eligibility_coverage_status": "partial_non_modelled_opportunities_present",
            "stock_flow_accounting_status": "partial_existing_stock_bounds_only",
        }
        row.update(SCENARIO_VALUES[name])
        if unavailable_geometry:
            row.update(
                {
                    "capacity_status": "unavailable_no_effective_plan_geometry",
                    "capacity_evaluated_area_count": "0",
                    "capacity_unavailable_area_count": "0",
                    "gross_designated_area_m2": None,
                    "unique_allocated_area_m2": None,
                    "existing_mapped_footprint_area_m2": None,
                    "existing_dwelling_count_lower_bound": None,
                    "existing_dwelling_count_upper_bound": None,
                    "existing_dwelling_data_complete": None,
                    "conditional_net_residential_area_m2": None,
                    "gross_theoretical_capacity_dwellings": None,
                    "conditional_gross_capacity_dwellings": None,
                    "gross_new_stock_capacity_dwellings": None,
                    "potential_additional_dwellings": None,
                    "positive_additional_dwellings": None,
                    "replacement_or_redevelopment_capacity_dwellings": None,
                    "unreplaced_stock_loss_dwellings": None,
                    "signed_net_stock_change_dwellings": None,
                    "potential_resident_capacity": None,
                    "additional_capacity_lower_bound": None,
                    "additional_capacity_upper_bound": None,
                    "replacement_capacity_lower_bound": None,
                    "replacement_capacity_upper_bound": None,
                    "signed_net_stock_change_lower_bound": None,
                    "signed_net_stock_change_upper_bound": None,
                    "unreplaced_stock_loss_lower_bound": None,
                    "unreplaced_stock_loss_upper_bound": None,
                    "existing_stock_affected_lower_bound": None,
                    "existing_stock_affected_upper_bound": None,
                    "removed_stock_lower_bound": None,
                    "removed_stock_upper_bound": None,
                    "resident_capacity_lower_bound": None,
                    "resident_capacity_upper_bound": None,
                    "modeled_opportunity_area_count": "0",
                    "non_modelled_opportunity_count": "0",
                    "non_modelled_opportunity_gross_area_m2": None,
                    "non_modelled_opportunity_unknown_geometry_count": "0",
                    "area_specific_rule_verified_area_count": "0",
                    "area_specific_rule_not_supplied_area_count": "0",
                    "area_specific_rule_conflict_area_count": "0",
                    "eligibility_coverage_status": "unavailable_no_effective_plan_geometry",
                    "stock_flow_accounting_status": "unavailable_no_evaluated_areas",
                }
            )
        row.update(summary_overrides.get(name, {}))
        summary_rows.append(row)
    comparison_fields = [
        "municipality_code",
        "capacity_scenario_id",
        "comparison_status",
        "comparison_reason",
        "demand_scenario_id",
        "demographic_scenario",
        "assumption_profile",
        "stock_scenario",
        "demand_opening_year",
        "demand_horizon_year",
        "demand_accounting_years_projected",
        "capacity_planning_as_of_date",
        "capacity_reference_cutoff_date",
        "remaining_overlap_start_year",
        "remaining_overlap_end_year",
        "remaining_overlap_years",
        "annual_slice_status",
        "demand_units",
        "capacity_units",
        "units_compatible",
        "remaining_gross_new_construction_requirement",
        "remaining_additional_occupied_requirement",
        "conditional_deliverable_gross_dwellings_within_remaining_overlap",
        "gross_capacity_minus_gross_new_construction_requirement_dwellings",
        "gross_capacity_vs_gross_new_construction_requirement_contextual_ratio",
        "conditionality",
    ]
    if comparison_rows is None:
        if unavailable_geometry:
            comparison_rows = [
                {
                    "municipality_code": municipality["code"],
                    "capacity_scenario_id": name,
                    "comparison_status": "unavailable_capacity",
                    "comparison_reason": "capacity_scenario_unavailable",
                    "demand_scenario_id": "recent|reference|reference",
                    "demographic_scenario": "recent",
                    "assumption_profile": "reference",
                    "stock_scenario": "reference",
                    "demand_opening_year": "2025",
                    "demand_horizon_year": "2030",
                    "capacity_planning_as_of_date": planning_as_of,
                    "capacity_reference_cutoff_date": planning_as_of,
                }
                for name in ("low", "central", "high")
            ]
        else:
            comparison_rows = []
            by_name = {row["capacity_scenario_id"]: row for row in summary_rows}
            for scenario in ("recent", "stress"):
                for name in ("low", "central", "high"):
                    summary = by_name[name]
                    comparison_rows.append(
                        {
                            "municipality_code": municipality["code"],
                            "capacity_scenario_id": name,
                            "comparison_status": "conditional_demand_comparison",
                            "comparison_reason": "",
                            "demand_scenario_id": f"{scenario}|reference|reference",
                            "demographic_scenario": scenario,
                            "assumption_profile": "reference",
                            "stock_scenario": "reference",
                            "demand_opening_year": "2025",
                            "demand_horizon_year": housing_demand_scope.get("horizon_year", 2030)
                            if isinstance(housing_demand_scope, dict)
                            else 2030,
                            "demand_accounting_years_projected": str(
                                (
                                    housing_demand_scope.get("horizon_year", 2030)
                                    if isinstance(housing_demand_scope, dict)
                                    else 2030
                                )
                                - 2025
                            ),
                            "capacity_planning_as_of_date": planning_as_of,
                            "capacity_reference_cutoff_date": planning_as_of,
                            "remaining_overlap_start_year": "2026",
                            "remaining_overlap_end_year": str(
                                housing_demand_scope.get("horizon_year", 2030)
                                if isinstance(housing_demand_scope, dict)
                                else 2030
                            ),
                            "remaining_overlap_years": "5.0",
                            "annual_slice_status": "validated_annual_remaining_slice_prorated_linear_partial_year",
                            "demand_units": "dwellings",
                            "capacity_units": "dwellings_and_residents",
                            "units_compatible": "True",
                            "remaining_gross_new_construction_requirement": "100.0",
                            "remaining_additional_occupied_requirement": "80.0",
                            "conditional_deliverable_gross_dwellings_within_remaining_overlap": "50.0",
                            "gross_capacity_minus_gross_new_construction_requirement_dwellings": str(
                                (_float(summary.get("gross_new_stock_capacity_dwellings")) or 0.0) - 100.0
                            ),
                            "gross_capacity_vs_gross_new_construction_requirement_contextual_ratio": "1.0",
                            "conditionality": "conditional_not_market_demand",
                        }
                    )
    coverage_rows = []
    if not unavailable_geometry:
        coverage_rows = [
            {
                "municipality_code": municipality["code"],
                "plan_status": "effective",
                "analysis_included": "True",
                "opportunity_type": "conditional_restriction_not_modelled",
                "area_type": "development",
                "functional_use_code": "PU",
                "functional_use_class": "non_residential",
                "residential_eligible": "conditional",
                "residential_eligibility_status": "explicit_from_verified_regulation",
                "eligibility_reason": "conditional_or_exception_residential_eligibility_not_modelled",
                "geometry_status": "accepted",
                "capacity_geometry_status": "available_original_geometry",
                "area_specific_regulation_status": "not_supplied_unverified",
                "capacity_relevant": "False",
                "included_in_capacity": "False",
                "count": "7",
                "gross_area_known_count": "7",
                "gross_area_m2": "12345.0",
                "unique_allocated_area_m2": "0.0",
            }
        ]
    dependencies_payload = {
        "spatial_8a": {
            "analytical_fingerprint": spatial_fp,
            "contract_version": "1.2.0",
            "state": state,
        },
        "spatial_planning": {
            "analytical_fingerprint": planning_fp,
            "analytical_contract_version": "1.1.0",
            "contract_version": "1.1.0",
            "as_of": planning_as_of,
            "upstream_spatial_fingerprint": spatial_fp,
            "state": state,
        },
    }
    if housing_demand_fp:
        dependencies_payload["housing_demand"] = {
            "analytical_fingerprint": housing_demand_fp,
            "contract_version": "1.0.0",
            "state": state,
            "domain_scope": housing_demand_scope
            or {
                "opening_year": 2025,
                "horizon_year": 2030,
                "requested_to": 2030,
                "horizon_clipped": False,
            },
        }
    params = {
        "analytical_contract_version": "1.1.0",
        "output_contract_version": "1.1.0",
        "municipality": municipality,
        "planning_as_of": planning_as_of,
        "scenario_version": scenario_version,
        "scenarios": scenarios,
        "dependencies": dependencies_payload,
        "local_inputs": local_inputs,
        "limitations": ["conditional_capacity_scenarios_not_statutory_assumptions"],
        "scope_restrictions": ["no_phase_8d_before_composition"],
    }
    if parameter_edits:
        params.update(parameter_edits)
    identity = {
        "analytical_fingerprint": fingerprint,
        "contract": {
            "analytical_contract_version": "1.1.0",
            "capacity_output_contract_version": "1.1.0",
        },
        "parameters": {
            "municipality": municipality,
            "planning_as_of": params.get("planning_as_of"),
            "scenario_version": params.get("scenario_version"),
            "scenarios": params.get("scenarios"),
            "dependencies": params.get("dependencies"),
            "local_inputs": params.get("local_inputs"),
        },
    }
    if findings is None:
        findings = []
        for row in summary_rows:
            scenario = str(row["capacity_scenario_id"])
            for field, suffix in CAPACITY_EVIDENCE_SUFFIXES.items():
                raw = row.get(field)
                value = raw
                if field not in {
                    "eligibility_coverage_status",
                    "stock_flow_accounting_status",
                }:
                    if raw in (None, ""):
                        value = None
                    elif field == "existing_dwelling_data_complete":
                        value = str(raw).casefold() == "true"
                    else:
                        value = float(raw)
                status = (
                    "unavailable"
                    if value is None
                    else "validated_with_limitations"
                )
                findings.append(
                    {
                        "id": f"CAP-SUMMARY-{scenario.upper()}-{suffix}",
                        "kind": "capacity_summary",
                        "dataset": "capacity_summary.csv",
                        "field": field,
                        "row_key": f"scenario:{scenario}",
                        "value": value,
                        "status": status,
                        "source_ids": ["spatial_planning_run"],
                    }
                )
        comparison_suffixes = {
            "remaining_overlap_years": "REMAINING-OVERLAP-YEARS",
            "remaining_gross_new_construction_requirement": "REMAINING-GROSS-REQUIREMENT",
            "remaining_additional_occupied_requirement": "REMAINING-ADDITIONAL-OCCUPIED-REQUIREMENT",
            "conditional_deliverable_gross_dwellings_within_remaining_overlap": "DELIVERABLE-GROSS-WITHIN-REMAINING-OVERLAP",
            "gross_capacity_minus_gross_new_construction_requirement_dwellings": "GROSS-DIFFERENCE",
        }
        for index, row in enumerate(comparison_rows, start=1):
            capacity_scenario = str(row.get("capacity_scenario_id") or "")
            demand_scenario_id = str(row.get("demand_scenario_id") or "")
            if not capacity_scenario or not demand_scenario_id:
                continue
            row_key = f"scenario:{capacity_scenario}|demand:{demand_scenario_id}"
            for field, suffix in comparison_suffixes.items():
                raw = row.get(field)
                value = _float(raw) if raw not in (None, "") else None
                findings.append(
                    {
                        "id": f"DEMAND-COMPARISON-{index:04d}-{suffix}",
                        "kind": "capacity_demand_comparison",
                        "dataset": "capacity_demand_comparison.csv",
                        "field": field,
                        "row_key": row_key,
                        "value": value,
                        "status": "unavailable"
                        if value is None
                        else "validated_with_limitations",
                        "source_ids": ["housing_demand_run"]
                        if housing_demand_fp
                        else ["spatial_planning_run"],
                    }
                )
    sources = {
        "dependencies": dependencies_payload,
        "source_state": {
            "spatial_8a_run": {
                "source_id": "spatial_8a_run",
                "family": "analytical_dependency",
                "status": "available",
                "provider": "validated phase 8A spatial run",
                "analytical_fingerprint": spatial_fp,
                "contract_version": "1.2.0",
            },
            "spatial_planning_run": {
                "source_id": "spatial_planning_run",
                "family": "analytical_dependency",
                "status": "available",
                "provider": "validated phase 8B spatial-planning run",
                "analytical_fingerprint": planning_fp,
                "contract_version": "1.1.0",
            },
            "housing_demand_run": {
                "source_id": "housing_demand_run",
                "family": "analytical_dependency",
                "status": "available" if housing_demand_fp else "unavailable",
                "provider": "validated housing-demand run",
                **({"analytical_fingerprint": housing_demand_fp, "contract_version": "1.0.0"} if housing_demand_fp else {}),
            },
        },
        "local_inputs": local_inputs,
    }
    validation = {
        "status": state,
        "municipality": municipality,
        "planning_as_of": params.get("planning_as_of"),
        "scenario_version": params.get("scenario_version"),
        "limitations": params.get("limitations"),
        "issues": [],
        "consumption_contract": {
            "authoritative_statuses": [
                "validated",
                "validated_with_limitations",
            ],
            "forbidden_interpretations": [
                "designated development area as legally available or buildable land"
            ],
        },
        "hard_failure_checks": [],
    }
    if validation_edits:
        validation.update(validation_edits)
    files = {
        "geospatial_contract.json": contract,
        "parameters.json": params,
        "validation.json": validation,
        "evidence.json": {
            "status": state,
            "municipality": municipality,
            "findings": findings,
            "limitations": params.get("limitations"),
        },
        "sources.json": sources,
        "run_identity.json": identity,
        "report.md": "# capacity\n",
        "capacity_summary.csv": _csv_text(CAPACITY_SUMMARY_FIELDS, summary_rows),
        "area_capacity.csv": _csv_text(
            ["municipality_code", "plan_id", "area_id", "capacity_scenario_id"],
            [
                {
                    "municipality_code": municipality["code"],
                    "plan_id": "plan-1",
                    "area_id": "A1",
                    "capacity_scenario_id": "central",
                }
            ],
        ),
        "capacity_demand_comparison.csv": _csv_text(comparison_fields, comparison_rows),
        "opportunity_coverage.csv": _csv_text(
            [
                "municipality_code",
                "plan_status",
                "analysis_included",
                "opportunity_type",
                "area_type",
                "functional_use_code",
                "functional_use_class",
                "residential_eligible",
                "residential_eligibility_status",
                "eligibility_reason",
                "geometry_status",
                "capacity_geometry_status",
                "area_specific_regulation_status",
                "capacity_relevant",
                "included_in_capacity",
                "count",
                "gross_area_known_count",
                "gross_area_m2",
                "unique_allocated_area_m2",
            ],
            coverage_rows,
        ),
        "capacity_assumptions.csv": _csv_text(
            ["municipality_code", "scenario_version", "row_type", "scenario_id", "parameter", "value", "unit", "status"],
            [
                {
                    "municipality_code": municipality["code"],
                    "scenario_version": scenario_version,
                    "row_type": "method_boundary",
                    "scenario_id": "all",
                    "parameter": "density_calibration_limits",
                    "value": "illustrative_12_20_30",
                    "unit": "text",
                    "status": "analytical_assumption_not_legal_determination",
                }
            ],
        ),
        "residential_area_inventory.csv": _csv_text(
            ["municipality_code", "plan_id", "area_id", "residential_opportunity_type"],
            [
                {
                    "municipality_code": municipality["code"],
                    "plan_id": "plan-1",
                    "area_id": "A1",
                    "residential_opportunity_type": "designated_development",
                }
            ],
        ),
        "capacity_areas.parquet": "PARQUET-STUB\n",
        "capacity_areas.geojson": json.dumps(
            {"type": "FeatureCollection", "features": [], "crs": "EPSG:4326"}
        )
        + "\n",
    }
    run_dir = Path(run_dir)
    if run_dir.is_dir():
        shutil.rmtree(run_dir)
    return _write_run(run_dir, result_name, files, fingerprint, state, execution_metadata)


def _float(value):
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def make_services_run(
    run_dir, *, spatial_run, fingerprint="s" * 64, municipality=None, contract_version=None
):
    from municipal_framework import services

    contract_version = contract_version or services.CONTRACT_VERSION

    municipality = municipality or MUNICIPALITY
    spatial_checkpoint = json.loads((Path(spatial_run) / "checkpoint.json").read_text())
    spatial_fp = spatial_checkpoint["analytical_fingerprint"]
    spatial_files = spatial_checkpoint["analytical_files"]
    code = municipality["code"]
    dates = {"address": "2026-11-30", "health": "2026-12", "school": "2026-12-20"}
    findings = [
        {
            "id": f"SERVICES-COUNT-MUNICIPALITY-{code}-PHARMACY",
            "dataset": "service_counts_by_part.csv",
            "row_key": f"municipality:{code}:pharmacy",
            "field": "registered_places",
            "value": 2,
            "unit": "registered_places",
            "status": "validated",
            "source_ids": ["nrpzs_places_2026-12", "ruian_addresses_20261130"],
            "kind": "observed_registered",
            "reference_date": "2026-12",
        },
        {
            "id": f"SERVICES-DISTANCE-{code}01-PHARMACY",
            "dataset": "service_accessibility.csv",
            "row_key": f"municipality_part:{code}01:pharmacy",
            "field": "distance_m",
            "value": 850.0,
            "unit": "metres_straight_line_epsg5514",
            "status": "validated_with_limitations",
            "source_ids": ["nrpzs_places_2026-12", "ruian_addresses_20261130"],
            "kind": "derived",
            "reference_date": "2026-12",
        },
    ]
    state = "complete_with_limitations"
    identity = {
        "analytical_fingerprint": fingerprint,
        "contract_version": contract_version,
        "municipality": municipality,
        "dependencies": {
            "spatial": {"fingerprint": spatial_fp, "analytical_files": spatial_files}
        },
    }
    files = {name: "" for name in services.ANALYTICAL_OUTPUT_FILES}
    files.update(
        {
            "parameters.json": {"municipality": municipality},
            "run_identity.json": identity,
            "validation.json": {
                "status": state,
                "municipality": municipality,
                "reference_dates": dates,
                "unavailable_sources": [],
            },
            "evidence.json": {
                "status": state,
                "municipality": municipality,
                "findings": findings,
            },
            "sources.json": {
                "verified_objects": {
                    "nrpzs_places_2026-12": {
                        "sha256": "1" * 64,
                        "url": "https://nrpzs.uzis.cz/res/file/export/export-2026-12.csv",
                        "provider": "ÚZIS ČR",
                        "status": "available",
                    },
                    "ruian_addresses_20261130": {
                        "sha256": "2" * 64,
                        "url": "https://vdp.cuzk.gov.cz/vymenny_format/csv/20261130_OB_ADR_csv.zip",
                        "provider": "ČÚZK",
                        "status": "available",
                    },
                },
                "rejected_or_unavailable": {},
                "dependency_fingerprints": {"spatial": {"fingerprint": spatial_fp}},
            },
            "service_counts_by_part.csv": (
                "geography_level,geography_code,service_type,registered_places,status\n"
                f"municipality,{code},pharmacy,2,validated\n"
            ),
            "service_accessibility.csv": (
                "municipality_part_code,service_type,distance_m,status\n"
                f"{code}01,pharmacy,850.0,validated_with_limitations\n"
                f"{code}02,pharmacy,,unavailable\n"
            ),
            "school_capacity.csv": "izo,service_type,capacity\n",
            "service_points.geojson": {"type": "FeatureCollection", "features": []},
        }
    )
    files.pop("execution.json", None)
    run_dir, result = _write_run(
        run_dir,
        fingerprint[:12],
        files,
        fingerprint,
        state,
        execution_metadata={"mode": "test"},
    )
    checkpoint_path = Path(run_dir) / "checkpoint.json"
    checkpoint = json.loads(checkpoint_path.read_text())
    checkpoint["contract_version"] = contract_version
    checkpoint_path.write_text(json.dumps(checkpoint, indent=2, sort_keys=True) + "\n")
    return run_dir, result


def make_commuting_run(run_dir, *, fingerprint="c" * 64, municipality=None):
    from municipal_framework import commuting

    municipality = municipality or MUNICIPALITY
    state = "complete_with_limitations"
    finding = {
        "id": "COMMUTING-NET-OTHER_MUNICIPALITY-TOTAL",
        "dataset": "commuting_summary.csv",
        "row_key": "net:other_municipality",
        "field": "total",
        "value": 5,
        "unit": "persons",
        "status": "validated_with_limitations",
        "source_ids": ["csu_commuting_flows_2021"],
        "kind": "derived",
        "reference_date": commuting.CENSUS_DATE,
    }
    files = {name: "" for name in commuting.ANALYTICAL_OUTPUT_FILES}
    files.update(
        {
            "parameters.json": {"municipality": municipality},
            "run_identity.json": {
                "analytical_fingerprint": fingerprint,
                "contract_version": commuting.CONTRACT_VERSION,
                "municipality": municipality,
            },
            "validation.json": {
                "status": state,
                "municipality": municipality,
                "reference_dates": {"census": commuting.CENSUS_DATE},
                "census_totals_reconciled": True,
                "unavailable_sources": [],
            },
            "evidence.json": {"status": state, "municipality": municipality, "findings": [finding]},
            "sources.json": {
                "verified_objects": {
                    "csu_commuting_flows_2021": {
                        "sha256": "3" * 64,
                        "url": commuting.FLOWS_URL,
                        "provider": "Český statistický úřad",
                        "status": "available",
                    }
                },
                "rejected_or_unavailable": {},
            },
            "commuting_summary.csv": (
                "direction,category,work,school,total,daily,status\n"
                "net,other_municipality,4,1,5,3,validated_with_limitations\n"
            ),
            "commuting_flows.csv": "direction,municipality_code,total,status\n",
        }
    )
    run_dir, result = _write_run(
        run_dir, fingerprint[:12], files, fingerprint, state, execution_metadata={"mode": "test"}
    )
    checkpoint_path = Path(run_dir) / "checkpoint.json"
    checkpoint = json.loads(checkpoint_path.read_text())
    checkpoint["contract_version"] = commuting.CONTRACT_VERSION
    checkpoint_path.write_text(json.dumps(checkpoint, indent=2, sort_keys=True) + "\n")
    return run_dir, result


def make_transport_run(run_dir, *, fingerprint="d" * 64, municipality=None):
    from municipal_framework import transport

    municipality = municipality or MUNICIPALITY
    state = "complete_with_limitations"
    code = str(municipality["code"])
    row_key = f"working:to:municipality:{code}:500496"
    findings = [
        {
            "id": f"TRANSPORT-WORKING-TO-M{code}-500496-{metric.upper()}",
            "dataset": "transport_connections.csv",
            "row_key": row_key,
            "field": metric,
            "value": value,
            "unit": "connections",
            "status": "validated_with_limitations",
            "source_ids": ["cisjr_netex_bus"],
            "kind": "derived",
            "reference_date": "2027-01-07",
        }
        for metric, value in (("connections", 12), ("direct", 9), ("first_departure", 290))
    ]
    days = {"working": "2027-01-07", "sunday": "2027-01-10"}
    files = {name: "" for name in transport.ANALYTICAL_OUTPUT_FILES}
    header = ",".join(transport.CSV_FIELDS["transport_connections.csv"])
    files.update(
        {
            "parameters.json": {"municipality": municipality},
            "run_identity.json": {
                "analytical_fingerprint": fingerprint,
                "contract_version": transport.CONTRACT_VERSION,
                "municipality": municipality,
            },
            "validation.json": {
                "status": state,
                "municipality": municipality,
                "representative_days": days,
                "export_date": "2026-12-18",
                "destinations": [{"code": "500496", "role": "regional_capital",
                                  "name": "Olomouc"}],
                "rail": {"status": "available"},
                "coverage": {},
                "reference_dates": {"timetable_export": "2026-12-18", **days},
                "unavailable_sources": [],
            },
            "evidence.json": {"status": state, "municipality": municipality,
                              "findings": findings},
            "sources.json": {
                "verified_objects": {
                    "cisjr_netex_bus": {
                        "sha256": "4" * 64,
                        "url": transport.BUS_NETEX_URL,
                        "provider": "Ministerstvo dopravy, CIS JŘ",
                        "status": "available",
                    }
                },
                "rejected_or_unavailable": {},
            },
            "transport_connections.csv": (
                header + "\n"
                f"working,2027-01-07,to,municipality,{code},Obec,500496,Olomouc,"
                "regional_capital,12,9,3,290,1310,,,,,1,2,validated_with_limitations,\n"
            ),
            "transport_stops.csv": ",".join(transport.CSV_FIELDS["transport_stops.csv"]) + "\n",
        }
    )
    run_dir, result = _write_run(
        run_dir, fingerprint[:12], files, fingerprint, state, execution_metadata={"mode": "test"}
    )
    checkpoint_path = Path(run_dir) / "checkpoint.json"
    checkpoint = json.loads(checkpoint_path.read_text())
    checkpoint["contract_version"] = transport.CONTRACT_VERSION
    checkpoint_path.write_text(json.dumps(checkpoint, indent=2, sort_keys=True) + "\n")
    return run_dir, result


def make_population_peers_run(
    run_dir,
    *,
    fingerprint="e" * 64,
    municipality=None,
    first=2000,
    last=2025,
    selection_finding=True,
):
    from municipal_framework import population_peers

    municipality = municipality or MUNICIPALITY
    state = "complete_with_limitations"
    status = "validated_with_limitations"
    code = str(municipality["code"])

    def finding(identifier, dataset, row_key, field, value):
        return {
            "id": identifier,
            "dataset": dataset,
            "row_key": row_key,
            "field": field,
            "value": value,
            "unit": "index",
            "status": status,
            "source_ids": [f"mos_{last}"],
            "kind": "derived",
            "reference_date": f"{last}-12-31",
        }

    findings = [
        *(
            [finding("POPULATION-PEERS-SELECTION", "peer_membership.csv", "selection",
                     "peer_count", 2)]
            if selection_finding
            else []
        ),
        *(
            finding(
                f"POPULATION-PEERS-POPULATION-INDEX-{last}-{field.upper()}",
                "peer_comparison.csv",
                f"population_index:{last}",
                field,
                value,
            )
            for field, value in (("focus_value", 95.0), ("peer_median", 90.0))
        ),
        finding(
            f"POPULATION-PEERS-111111-POPULATION-INDEX-{last}",
            "peer_series.csv",
            f"111111:population_index:{last}",
            "value",
            88.0,
        ),
    ]
    files = {name: "" for name in population_peers.ANALYTICAL_OUTPUT_FILES}

    def csv_text(name, *rows):
        return ",".join(population_peers.CSV_FIELDS[name]) + "\n" + "".join(
            ",".join(str(item) for item in row) + "\n" for row in rows
        )

    files.update(
        {
            "parameters.json": {"municipality": municipality, "first": first, "last": last},
            "run_identity.json": {
                "analytical_fingerprint": fingerprint,
                "contract_version": population_peers.CONTRACT_VERSION,
                "municipality": municipality,
            },
            "validation.json": {
                "status": state,
                "municipality": municipality,
                "window": {"first": first, "last": last},
                "definition_points": {"valid_from": "2026-11-30T23:00:40"},
                "peer_selection": {
                    "status": "ok",
                    "peer_count": 2,
                    "peer_codes": ["111111", "222222"],
                    "effective_radius_km": 40.0,
                    "population_band": [4000, 12000],
                    "exclusion_counts": {"outside_effective_radius": 3},
                },
                "issues": [
                    {"check": "focus_territory", "status": status, "year": 2001,
                     "detail": "territorial_change_in_window (2001)"}
                ],
                "unavailable_sources": [],
            },
            "evidence.json": {"status": state, "municipality": municipality,
                              "findings": findings},
            "sources.json": {
                "verified_objects": {
                    f"mos_{last}": {
                        "sha256": "5" * 64,
                        "url": "https://example.invalid/mos.zip",
                        "provider": "Český statistický úřad",
                        "status": "available",
                    }
                },
                "rejected_or_unavailable": {},
            },
            "peer_membership.csv": csv_text(
                "peer_membership.csv",
                ("111111", "Alfa", "Olomouc", 12.5, 9000, "member", "", "", 0.1, ""),
                ("222222", "Beta", "Olomouc", 30.0, 7000, "member", "", "", 0.0, ""),
                ("333333", "Gama", "Olomouc", 60.0, 8000, "excluded",
                 "outside_effective_radius", "", 0.0, ""),
            ),
            "peer_comparison.csv": csv_text(
                "peer_comparison.csv",
                ("population_index", "Index", last, 95.0, 2, 2, 89.0, 90.0, 91.0,
                 "named_peers_only", status),
            ),
            "peer_series.csv": csv_text(
                "peer_series.csv",
                (code, "Obec", "focus", last, "population_index", 95.0, status),
                ("111111", "Alfa", "peer", last, "population_index", 88.0, status),
                ("222222", "Beta", "peer", last, "population_index", 92.0, status),
            ),
        }
    )
    run_dir, result = _write_run(
        run_dir, fingerprint[:12], files, fingerprint, state, execution_metadata={"mode": "test"}
    )
    checkpoint_path = Path(run_dir) / "checkpoint.json"
    checkpoint = json.loads(checkpoint_path.read_text())
    checkpoint["contract_version"] = population_peers.CONTRACT_VERSION
    checkpoint_path.write_text(json.dumps(checkpoint, indent=2, sort_keys=True) + "\n")
    return run_dir, result


def make_waste_run(run_dir, *, fingerprint="d" * 64, municipality=None, first=2021, last=2024):
    from municipal_framework import waste

    municipality = municipality or MUNICIPALITY
    state = "complete"
    year, code = last, str(municipality["code"])
    findings = [
        {
            "id": f"WASTE-{dataset}-{field}".upper(), "dataset": dataset, "row_key": key,
            "field": field, "value": value, "unit": "kg_per_resident", "status": "validated",
            "source_ids": ["waste_panel"], "kind": "derived", "reference_date": f"{year}-12-31",
        }
        for dataset, key, field, value in (
            ("peer_membership.csv", "selection", "peer_count", 1),
            ("waste_comparison.csv", f"mixed_waste_kg:{year}", "focus_value", 200.0),
        )
    ]
    tables = {
        "peer_membership.csv": {"municipality_code": "111111", "municipality_name": "Alfa",
                                "membership": "member"},
        "waste_comparison.csv": {"metric": "mixed_waste_kg", "year": year, "focus_value": 200.0,
                                 "status": "validated"},
        "waste_quantities.csv": {"municipality_code": code, "role": "focus", "year": year,
                                 "metric": "mixed_waste", "status": "unavailable"},
        "waste_finance.csv": {"municipality_code": code, "role": "focus", "year": year,
                              "status": "unavailable"},
        "waste_corrections.csv": None,
    }
    files = {name: "" for name in waste.ANALYTICAL_OUTPUT_FILES}
    for name, row in tables.items():
        fields = waste.CSV_FIELDS[name]
        files[name] = ",".join(fields) + "\n"
        if row:
            files[name] += ",".join(str(row.get(field, "")) for field in fields) + "\n"
    files |= {
        "parameters.json": {"municipality": municipality, "first": first, "last": last,
                            "options": waste.peer_options()},
        "run_identity.json": {"analytical_fingerprint": fingerprint, "municipality": municipality,
                              "contract_version": waste.CONTRACT_VERSION},
        "validation.json": {"status": state, "municipality": municipality, "issues": [],
                            "window": {"first": first, "last": last},
                            "peer_selection": {"status": "ok", "peer_count": 1}},
        "evidence.json": {"status": state, "municipality": municipality, "findings": findings},
        "sources.json": {
            "verified_objects": {"waste_panel": {"sha256": "6" * 64, "status": "available",
                                                 "url": "https://example.invalid/panel.zip"}},
            "rejected_or_unavailable": {},
        },
    }
    _write_run(run_dir, fingerprint[:12], files, fingerprint, state, execution_metadata={})
    checkpoint_path = Path(run_dir) / "checkpoint.json"
    checkpoint = json.loads(checkpoint_path.read_text())
    checkpoint["contract_version"] = waste.CONTRACT_VERSION
    checkpoint_path.write_text(json.dumps(checkpoint, indent=2, sort_keys=True) + "\n")


def test_population_peers_composition_gates_values_without_findings(tmp_path):
    runs = tmp_path / "runs"
    make_population_peers_run(runs / "population-peers", first=2000, last=2025)
    out = tmp_path / "out"
    checkpoint, _ = composition.run(
        NAME,
        district=ct.DISTRICT,
        domains="population_peers",
        runs_root=runs,
        out=out,
        first=2000,
        through=2025,
        offline=True,
    )
    result = _result(out, checkpoint)
    manifest = json.loads((result / "manifest.json").read_text())
    assert checkpoint["state"] == "complete_with_limitations"
    assert manifest["failed_domains"] == {}
    highlight = manifest["domains"]["population-peers"]["highlights"]
    assert highlight["window"] == {"first": 2000, "last": 2025}
    assert highlight["selection"]["peer_count"] == 2.0
    assert [m["municipality_name"] for m in highlight["members"]] == ["Alfa", "Beta"]
    assert highlight["focus_territorial_change_year"] == 2001
    (row,) = highlight["comparison"]
    assert row["focus_value"] == 95.0 and row["peer_median"] == 90.0
    # Quartiles without their own finding are never consumable.
    assert row["peer_p25"] is None and row["peer_p75"] is None
    assert row["metric_status"]["peer_p25"]["usable"] is False
    series = {item["municipality_code"]: item["value"] for item in highlight["peer_series"]}
    assert series == {"111111": 88.0, "222222": None}
    summary = {r["domain"]: r for r in _read_csv(result / "domain_summary.csv")}
    assert summary["population-peers"]["horizon_start"] == "2000"
    assert summary["population-peers"]["horizon_end"] == "2025"


def test_population_peers_without_usable_peer_count_hide_peer_identity(tmp_path):
    runs = tmp_path / "runs"
    make_population_peers_run(runs / "population-peers", selection_finding=False)
    out = tmp_path / "out"
    checkpoint, _ = composition.run(
        NAME,
        district=ct.DISTRICT,
        domains="population-peers",
        runs_root=runs,
        out=out,
        first=2000,
        through=2025,
        offline=True,
    )
    manifest = json.loads((_result(out, checkpoint) / "manifest.json").read_text())
    highlight = manifest["domains"]["population-peers"]["highlights"]
    assert highlight["selection"]["peer_count"] is None
    assert highlight["selection"]["peer_codes"] is None
    assert highlight["selection"]["effective_radius_km"] is None
    assert highlight["members"] == [] and highlight["exclusion_counts"] == {}


def test_population_peers_run_with_another_window_is_not_reused():
    options = {"closure": ["population-peers"], "first": 2000, "through": 2025}
    candidate = {"kind": "population-peers", "first_year": 2005, "last_year": 2025}
    mismatch = composition._compatibility(
        "population-peers", candidate, {}, options, None
    )
    assert any("demographic history window" in reason for reason in mismatch)
    candidate["first_year"] = 2000
    assert not composition._compatibility(
        "population-peers", candidate, {}, options, None
    )


def test_transport_composition_gates_every_metric(tmp_path):
    runs = tmp_path / "runs"
    make_transport_run(runs / "transport")
    out = tmp_path / "out"
    checkpoint, _ = composition.run(
        NAME, district=ct.DISTRICT, domains="transport", runs_root=runs, out=out, offline=True
    )
    result = _result(out, checkpoint)
    manifest = json.loads((result / "manifest.json").read_text())
    assert checkpoint["state"] == "complete_with_limitations"
    assert manifest["failed_domains"] == {}
    highlight = manifest["domains"]["transport"]["highlights"]
    assert highlight["representative_days"]["working"] == "2027-01-07"
    (row,) = highlight["connections"]
    assert row["connections"] == 12.0 and row["direct"] == 9.0
    assert row["metric_status"]["connections"]["usable"] is True
    # Values without their own finding are never consumable, even when the CSV has them.
    assert row["with_transfer"] is None and row["last_departure"] is None
    assert row["metric_status"]["last_departure"]["usable"] is False
    summary = {r["domain"]: r for r in _read_csv(result / "domain_summary.csv")}
    assert summary["transport"]["horizon_start"] == "2026-12-18"
    assert summary["transport"]["horizon_end"] == "2027-01-10"


def make_nine_domain_workspace(
    tmp_path,
    *,
    capacity_kwargs=None,
    planning_kwargs=None,
    spatial_kwargs=None,
    horizon_year=2030,
):
    ct.make_demography(tmp_path, end_year=horizon_year)
    ct.make_finance(tmp_path)
    ct.make_rud(tmp_path)
    ct.make_fiscal(tmp_path, last_year=horizon_year)
    ct.make_housing(tmp_path)
    ct.make_housing_demand(tmp_path, horizon_year=horizon_year)
    runs = tmp_path / "runs"
    spatial_fp = (spatial_kwargs or {}).get("fingerprint", "a" * 64)
    make_spatial_run(runs / "spatial", **(spatial_kwargs or {}))
    planning_fp = (planning_kwargs or {}).get("fingerprint", "b" * 64)
    planning_options = {"spatial_fp": spatial_fp}
    planning_options.update(planning_kwargs or {})
    make_planning_run(runs / "spatial-planning", **planning_options)
    capacity_options = {
        "spatial_fp": spatial_fp,
        "planning_fp": planning_fp,
        "housing_demand_fp": "q" * 64,
        "housing_demand_scope": {
            "opening_year": 2025,
            "horizon_year": horizon_year,
            "requested_to": horizon_year,
            "horizon_clipped": False,
        },
    }
    capacity_options.update(capacity_kwargs or {})
    make_capacity_run(runs / "spatial-capacity", **capacity_options)
    make_services_run(runs / "services", spatial_run=runs / "spatial")
    make_commuting_run(runs / "commuting")
    make_transport_run(runs / "transport")
    demography = dependencies.validate_candidate(runs / "demography", runs_root=runs)
    first, last = peer_comparison.requested_window({}, {"demography": demography})
    make_population_peers_run(runs / "population-peers", first=first, last=last)
    first, last = domains.find_domain("waste").covered_window(
        domains.base.Request({}, {"demography": demography})
    )
    make_waste_run(runs / "waste", first=first, last=last)
    return runs


def _result(out, checkpoint):
    return Path(out) / "results" / checkpoint["fingerprint"]


def _read_csv(path):
    with Path(path).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


# ---------------------------------------------------------------------------
# Spatial dependency graph and subsets
# ---------------------------------------------------------------------------


def test_composition_reports_material_regulation_review(tmp_path):
    runs = tmp_path / "runs"
    make_spatial_run(runs / "spatial")
    make_planning_run(runs / "spatial-planning")
    make_capacity_run(
        runs / "spatial-capacity",
        validation_edits={"regulation_review": {
            "contract_version": REVIEW_CONTRACT_VERSION,
            "expert_review_queue": [{
                "review_id": "d" * 64, "plan_id": "P1", "area_id": "A1", "regulation_id": "R1",
                "question": "How does the rule affect the estimate?",
                "capacity_outcome": "affected_capacity_withheld", "citation_status": "matched",
                "page_url": "https://example.test/plan.pdf#page=1", "pdf_sha256": "e" * 64,
                "scope_status": "matched",
            }],
            "source_input_queue": [
                {
                    "review_id": "f" * 64, "plan_id": "P1", "area_id": "A1", "regulation_id": "R2",
                    "question": "Find the missing quotation.",
                    "capacity_effect": "conditional_without_input",
                    "capacity_outcome": "affected_capacity_withheld", "citation_status": "not_found",
                    "page_reference": 2, "page_url": "https://example.test/plan.pdf#page=2",
                },
                {
                    "review_id": "a" * 64, "plan_id": "P1", "area_id": "A3", "regulation_id": "R3",
                    "question": "Find the right page.",
                    "capacity_outcome": "affected_capacity_withheld", "citation_status": "invalid_page",
                    "page_reference": 99, "page_url": "",
                },
            ],
        }},
    )
    out = tmp_path / "composition"
    checkpoint, _ = composition.run(
        NAME, domains=["spatial-capacity"], runs_root=runs, out=out, offline=True,
    )
    result = _result(out, checkpoint)
    report = (result / "report.md").read_text()
    assert "Plocha A1, regulativ R1" in report
    assert "affected_capacity_withheld" in report
    assert "How does the rule affect the estimate?" in report
    assert "https://example.test/plan.pdf#page=1" in report

    assert "Find the missing quotation." in report
    assert "https://example.test/plan.pdf#page=2" in report
    assert "Požadovaná strana PDF 99." in report
    assert "#page=99" not in report
    manifest = json.loads((result / "manifest.json").read_text())
    review = manifest["domains"]["spatial-capacity"]["highlights"]["regulation_review"]
    repairs = {row["regulation_id"]: row for row in review["source_input_queue"]}
    assert repairs["R2"]["capacity_effect"] == "conditional_without_input"
    assert repairs["R2"]["capacity_outcome"] == "affected_capacity_withheld"
    assert repairs["R3"]["page_reference"] == 99


def test_spatial_dependency_graph_and_meaningful_subsets(tmp_path):
    assert dependencies.normalize_domains(
        ["spatial", "spatial_planning", "spatial_capacity"]
    ) == ("spatial", "spatial-planning", "spatial-capacity")
    assert dependencies.dependency_closure(["spatial"]) == ("spatial",)
    assert dependencies.dependency_closure(["spatial-planning"]) == (
        "spatial",
        "spatial-planning",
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
    assert dependencies.topological_order(["spatial-capacity", "spatial-planning", "spatial"]) == [
        "spatial",
        "spatial-planning",
        "spatial-capacity",
    ]
    assert dependencies.validate_dependency_graph()["status"] == "passed"

    runs = tmp_path / "runs"
    make_spatial_run(runs / "spatial")
    make_planning_run(runs / "spatial-planning")
    make_capacity_run(runs / "spatial-capacity", housing_demand_fp=None)

    # Independent spatial selection.
    cp_spatial, _ = composition.run(
        NAME,
        district=ct.DISTRICT,
        domains=["spatial"],
        runs_root=runs,
        out=tmp_path / "out-spatial",
        offline=True,
    )
    result_spatial = _result(tmp_path / "out-spatial", cp_spatial)
    manifest_spatial = json.loads((result_spatial / "manifest.json").read_text())
    assert manifest_spatial["request"]["selected_domains"] == ["spatial"]
    assert "housing-demand" not in manifest_spatial["domains"]

    # Spatial + planning subset.
    cp_planning, _ = composition.run(
        NAME,
        district=ct.DISTRICT,
        domains=["spatial", "spatial-planning"],
        runs_root=runs,
        out=tmp_path / "out-planning",
        offline=True,
    )
    result_planning = _result(tmp_path / "out-planning", cp_planning)
    manifest_planning = json.loads((result_planning / "manifest.json").read_text())
    assert set(manifest_planning["domains"]) == {"spatial", "spatial-planning"}

    # Capacity closure adds spatial and planning, but standalone capacity does not
    # require housing-demand.
    cp_capacity, _ = composition.run(
        NAME,
        district=ct.DISTRICT,
        domains=["spatial-capacity"],
        runs_root=runs,
        out=tmp_path / "out-capacity",
        offline=True,
    )
    result_capacity = _result(tmp_path / "out-capacity", cp_capacity)
    manifest_capacity = json.loads((result_capacity / "manifest.json").read_text())
    assert set(manifest_capacity["domains"]) == {
        "spatial",
        "spatial-planning",
        "spatial-capacity",
    }
    assert "housing-demand" not in manifest_capacity["domains"]
    assert manifest_capacity["dependency_graph"]["nodes"] == [
        "spatial",
        "spatial-planning",
        "spatial-capacity",
    ]
    validation = json.loads((result_capacity / "validation.json").read_text())
    assert validation["evidence_integrity"]["status"] == "passed"
    assert validation["source_integrity"]["status"] == "passed"

    # Capacity-demand comparison request includes housing-demand closure.
    cp_demand, _ = composition.run(
        NAME,
        district=ct.DISTRICT,
        domains=["spatial-capacity"],
        runs_root=runs,
        out=tmp_path / "out-demand",
        offline=True,
    )
    # Without housing-demand fixtures the comparison flag cannot conjure a run offline;
    # test closure directly through options instead.
    assert cp_demand["state"] in {"complete_with_limitations", "partial_failure"}


def test_spatial_capacity_demand_comparison_request_adds_housing_demand_closure(tmp_path):
    runs = make_nine_domain_workspace(tmp_path)
    cp, _ = composition.run(
        NAME,
        district=ct.DISTRICT,
        domains=["spatial-capacity"],
        capacity_demand_comparison=True,
        runs_root=runs,
        out=tmp_path / "out",
        offline=True,
    )
    result = _result(tmp_path / "out", cp)
    manifest = json.loads((result / "manifest.json").read_text())
    assert {
        "demography",
        "housing",
        "housing-demand",
        "spatial",
        "spatial-planning",
        "spatial-capacity",
    } <= set(manifest["domains"])
    assert cp["state"] == "complete_with_limitations"


# ---------------------------------------------------------------------------
# Nine-domain integration, bounds, artifacts, indicators, scenario linkage
# ---------------------------------------------------------------------------


def test_nine_domain_composition_preserves_bounds_statuses_and_geospatial_artifacts(tmp_path):
    runs = make_nine_domain_workspace(tmp_path)
    out = tmp_path / "composed"
    checkpoint, reused = composition.run(
        NAME,
        district=ct.DISTRICT,
        domains="all",
        runs_root=runs,
        out=out,
        offline=True,
    )
    assert reused is False
    result = _result(out, checkpoint)
    manifest = json.loads((result / "manifest.json").read_text())
    validation = json.loads((result / "validation.json").read_text())
    evidence = json.loads((result / "evidence.json").read_text())
    sources = json.loads((result / "sources.json").read_text())
    assert set(manifest["request"]["selected_domains"]) == set(dependencies.DOMAIN_ORDER)
    assert manifest["request"]["selected_domains"] == sorted(manifest["domains"])
    assert validation["evidence_integrity"]["status"] == "passed"
    assert validation["evidence_integrity"]["unresolved_source_references"] == []
    ids = [finding["id"] for finding in evidence["findings"]]
    assert len(ids) == len(set(ids))
    assert any(finding["id"].startswith("spatial:") for finding in evidence["findings"])
    assert any(finding["id"].startswith("spatial-planning:") for finding in evidence["findings"])
    assert any(finding["id"].startswith("spatial-capacity:") for finding in evidence["findings"])
    boundary = {
        finding["statement_code"]
        for finding in evidence["findings"]
        if finding.get("kind") == "cross_domain_interpretation_boundary"
    }
    assert "registered_cadastral_land_category_is_not_physical_land_cover_or_actual_land_use" in boundary
    assert "spatial_capacity_gross_new_build_additional_replacement_signed_net_exact_and_bounds_remain_distinct_and_conditional" in boundary
    assert "potential_resident_capacity_is_not_a_demographic_forecast_or_direct_fiscal_revenue_basis" in boundary

    # Geospatial artifact references, checksums, CRS, contracts and usability metadata.
    artifacts = manifest["geospatial_artifacts"]
    assert set(artifacts) == {"spatial", "spatial-planning", "spatial-capacity"}
    for kind, artifact in artifacts.items():
        selected = manifest["domains"][kind]
        assert artifact["contract_version"] == selected["contract_version"]
        assert artifact["crs"]["analysis"] == "EPSG:5514"
        assert "EPSG:4326" in artifact["crs"]["web_geojson"] or "CRS84" in artifact["crs"]["web_geojson"]
        assert artifact["contract_sha256"] == selected["analytical_files"]["geospatial_contract.json"]
        for layer in artifact["layers"].values():
            for entry in layer.values():
                assert entry["sha256"] == selected["analytical_files"][entry["file"]]
        for dataset in artifact["datasets"].values():
            assert dataset["sha256"] == selected["analytical_files"][dataset["file"]]
        assert artifact["usability_status"]
        assert artifact["usability_metadata"]
    assert validation["geospatial_artifacts"] == artifacts
    assert sources["geospatial_artifacts"] == artifacts

    # Capacity bounds and conditional statuses.
    indicators = _read_csv(result / "integrated_indicators.csv")
    central_indicators = {
        row["metric"]: row
        for row in indicators
        if row["domain"] == "spatial-capacity" and row["scenario"] == "central"
    }
    assert central_indicators["gross_new_stock_capacity_dwellings"]["value"] == "538.0"
    assert central_indicators["gross_new_stock_capacity_dwellings"]["usable"] == "True"
    assert central_indicators["potential_additional_dwellings"]["value"] == ""
    assert central_indicators["potential_additional_dwellings"]["usable"] == "False"
    assert central_indicators["potential_additional_dwellings"]["consumption_status"] == "unavailable"
    assert central_indicators["additional_capacity_lower_bound"]["value"] == "361.0"
    assert central_indicators["additional_capacity_lower_bound"]["consumption_status"] == "bounded"
    assert central_indicators["additional_capacity_lower_bound"]["status"] == "bounded"
    assert central_indicators["additional_capacity_upper_bound"]["value"] == "531.0"
    assert central_indicators["signed_net_stock_change_upper_bound"]["value"] == "510.0"
    assert central_indicators["signed_net_stock_change_lower_bound"]["value"] == ""
    assert central_indicators["signed_net_stock_change_lower_bound"]["usable"] == "False"
    assert central_indicators["replacement_capacity_lower_bound"]["value"] == "7.0"
    assert central_indicators["replacement_capacity_upper_bound"]["value"] == "177.0"
    assert central_indicators["non_modelled_opportunity_count"]["value"] == "7.0"
    highlights = manifest["domains"]["spatial-capacity"]["highlights"]
    assert highlights["planning_as_of"] == "2026-12-15"
    assert highlights["central"]["gross_new_stock_capacity_dwellings"] == 538.0
    assert highlights["central"]["potential_additional_dwellings"] is None
    assert highlights["central"]["additional_capacity_lower_bound"] == 361.0
    assert highlights["central"]["additional_capacity_upper_bound"] == 531.0
    assert highlights["central"]["stock_flow_accounting_status"] == "partial_existing_stock_bounds_only"

    # Scenario linkage carries capacity bounds and comparison status.
    linkage = _read_csv(result / "scenario_linkage.csv")
    assert linkage
    recent = next(row for row in linkage if row["scenario"] == "recent")
    assert recent["spatial_capacity_gross_new_stock_dwellings"] == "538.0"
    assert recent["spatial_capacity_additional_lower_bound"] == "361.0"
    assert recent["spatial_capacity_additional_upper_bound"] == "531.0"
    assert recent["spatial_capacity_additional_exact_dwellings"] == ""
    assert recent["spatial_capacity_demand_comparison_status"] == "conditional_demand_comparison"
    report = (result / "report.md").read_text(encoding="utf-8")
    assert "Podmíněná rezidenční rozvojová kapacita" in report
    assert "361" in report and "531" in report
    assert "meze nejsou povyšovány" in report
    assert "registrované kategorie pozemků nejsou fyzickým pokryvem" in report.lower()


# ---------------------------------------------------------------------------
# Compatibility of snapshots, plan dates, fingerprints and housing horizons
# ---------------------------------------------------------------------------


def test_spatial_compatibility_snapshot_plan_dates_fingerprints_and_housing_horizon(tmp_path):
    runs = make_nine_domain_workspace(tmp_path)
    # Requested snapshot differs from selected spatial run.
    with pytest.raises(ValueError, match="snapshot.*differs"):
        composition.run(
            NAME,
            district=ct.DISTRICT,
            domains=["spatial", "spatial-planning"],
            runs_root=runs,
            out=tmp_path / "out-snapshot",
            overrides={"spatial": runs / "spatial"},
            snapshot="2025-01-01",
            offline=True,
        )
    # Requested planning as-of differs from selected planning run.
    with pytest.raises(ValueError, match="as_of.*differs"):
        composition.run(
            NAME,
            district=ct.DISTRICT,
            domains=["spatial", "spatial-planning"],
            runs_root=runs,
            out=tmp_path / "out-asof",
            overrides={"spatial": runs / "spatial", "spatial-planning": runs / "spatial-planning"},
            planning_as_of="2026-01-01",
            offline=True,
        )
    # Capacity recorded upstream planning date mismatch.
    bad_date = runs / "capacity-bad-date"
    make_capacity_run(
        bad_date,
        fingerprint="9" * 64,
        spatial_fp="a" * 64,
        planning_fp="b" * 64,
        planning_as_of="2026-12-31",
    )
    with pytest.raises(ValueError, match="planning_as_of"):
        composition.run(
            NAME,
            district=ct.DISTRICT,
            domains=["spatial", "spatial-planning", "spatial-capacity"],
            runs_root=runs,
            out=tmp_path / "out-cap-date",
            overrides={
                "spatial": runs / "spatial",
                "spatial-planning": runs / "spatial-planning",
                "spatial-capacity": bad_date,
            },
            offline=True,
        )
    # Capacity recorded spatial fingerprint mismatch.
    bad_fp = runs / "capacity-bad-fp"
    make_capacity_run(
        bad_fp,
        fingerprint="8" * 64,
        spatial_fp="e" * 64,
        planning_fp="b" * 64,
        planning_as_of="2026-12-15",
    )
    with pytest.raises(ValueError, match="spatial dependency fingerprint"):
        composition.run(
            NAME,
            district=ct.DISTRICT,
            domains=["spatial", "spatial-planning", "spatial-capacity"],
            runs_root=runs,
            out=tmp_path / "out-cap-fp",
            overrides={
                "spatial": runs / "spatial",
                "spatial-planning": runs / "spatial-planning",
                "spatial-capacity": bad_fp,
            },
            offline=True,
        )
    # Planning upstream spatial fingerprint mismatch.
    bad_planning_fp = runs / "planning-bad-fp"
    make_planning_run(
        bad_planning_fp,
        fingerprint="7" * 64,
        spatial_fp="f" * 64,
    )
    with pytest.raises(ValueError, match="upstream spatial fingerprint"):
        composition.run(
            NAME,
            district=ct.DISTRICT,
            domains=["spatial", "spatial-planning"],
            runs_root=runs,
            out=tmp_path / "out-planning-fp",
            overrides={"spatial": runs / "spatial", "spatial-planning": bad_planning_fp},
            offline=True,
        )
    # Incompatible optional housing-demand horizon recorded by capacity run:
    # static planning capacity remains usable while comparisons are withheld.
    hd_dates = runs / "capacity-bad-horizon"
    make_capacity_run(
        hd_dates,
        fingerprint="6" * 64,
        spatial_fp="a" * 64,
        planning_fp="b" * 64,
        planning_as_of="2026-12-15",
        housing_demand_fp="q" * 64,
        housing_demand_scope={
            "opening_year": 2025,
            "horizon_year": 2035,
            "requested_to": 2035,
            "horizon_clipped": False,
        },
    )
    cp_hd, _ = composition.run(
        NAME,
        district=ct.DISTRICT,
        domains=["spatial", "spatial-planning", "spatial-capacity"],
        runs_root=runs,
        out=tmp_path / "out-cap-hd",
        overrides={
            "spatial": runs / "spatial",
            "spatial-planning": runs / "spatial-planning",
            "spatial-capacity": hd_dates,
        },
        offline=True,
    )
    hd_result = _result(tmp_path / "out-cap-hd", cp_hd)
    hd_manifest = json.loads((hd_result / "manifest.json").read_text())
    hd_capacity = hd_manifest["domains"]["spatial-capacity"]["highlights"]
    assert hd_capacity["central"]["gross_new_stock_capacity_dwellings"] == 538.0
    assert hd_capacity["comparison_row_count"] == 0
    assert hd_capacity["comparison_withheld_reason"]


# ---------------------------------------------------------------------------
# Explicit adapter and capacity scenario configuration propagation
# ---------------------------------------------------------------------------


def test_spatial_adapter_and_capacity_assumptions_propagation(tmp_path, monkeypatch):
    plan_file = tmp_path / "plan.gpkg"
    plan_file.write_bytes(b"plan-adapter-v1\n")
    regulations_file = tmp_path / "regulations.json"
    regulations_file.write_text('{"regulations": []}\n', encoding="utf-8")
    plan_sha = hashlib.sha256(plan_file.read_bytes()).hexdigest()
    regs_sha = hashlib.sha256(regulations_file.read_bytes()).hexdigest()
    local_inputs = [
        {"role": "plan_data", "sha256": plan_sha, "suffix": ".gpkg"},
        {"role": "regulations", "sha256": regs_sha, "suffix": ".json"},
    ]
    assumptions_path = tmp_path / "capacity-assumptions.json"
    custom_scenarios = json.loads(json.dumps(CAPACITY_SCENARIOS))
    custom_scenarios["central"]["dwelling_density_per_net_residential_ha"] = 18.0
    assumptions_path.write_text(
        json.dumps(
            {
                "scenario_version": "2.0.0",
                "scenarios": custom_scenarios,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    assumptions_sha = hashlib.sha256(assumptions_path.read_bytes()).hexdigest()

    runs = tmp_path / "runs"
    make_spatial_run(runs / "spatial")
    make_planning_run(
        runs / "spatial-planning",
        local_inputs=local_inputs,
    )
    make_capacity_run(
        runs / "spatial-capacity",
        scenario_version="2.0.0",
        scenarios=custom_scenarios,
        local_inputs=[
            {
                "role": "capacity_assumptions",
                "sha256": assumptions_sha,
                "suffix": ".json",
            }
        ],
    )
    checkpoint, _ = composition.run(
        NAME,
        district=ct.DISTRICT,
        domains=["spatial", "spatial-planning", "spatial-capacity"],
        runs_root=runs,
        out=tmp_path / "out",
        offline=True,
        plan_data=plan_file,
        regulations=regulations_file,
        capacity_assumptions=assumptions_path,
    )
    result = _result(tmp_path / "out", checkpoint)
    manifest = json.loads((result / "manifest.json").read_text())
    options = manifest["request"]["global_requested_options"]
    assert options["planning_local_inputs"] == local_inputs
    assert options["capacity_assumptions"]["scenario_version"] == "2.0.0"
    assert options["capacity_assumptions"]["scenarios"] == custom_scenarios
    assert options["capacity_assumptions"]["local_inputs"][0]["sha256"] == assumptions_sha
    planning_scope = manifest["request"]["scope_coverage"]["spatial-planning"]
    assert planning_scope["requested_scope"]["local_inputs"] == local_inputs
    capacity_scope = manifest["request"]["scope_coverage"]["spatial-capacity"]
    assert capacity_scope["requested_scope"]["capacity_assumptions"]["scenario_version"] == "2.0.0"
    assert capacity_scope["actual_scope"]["scenario_version"] == "2.0.0"
    assert capacity_scope["actual_scope"]["scenarios"] == custom_scenarios

    # A different capacity assumptions version rejects the pre-existing run.
    other_assumptions = tmp_path / "capacity-assumptions-other.json"
    other_scenarios = json.loads(json.dumps(custom_scenarios))
    other_scenarios["central"]["dwelling_density_per_net_residential_ha"] = 21.0
    other_assumptions.write_text(
        json.dumps({"scenario_version": "3.0.0", "scenarios": other_scenarios}, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="scenario version or assumptions"):
        composition.run(
            NAME,
            district=ct.DISTRICT,
            domains=["spatial", "spatial-planning", "spatial-capacity"],
            runs_root=runs,
            out=tmp_path / "out-other",
            overrides={
                "spatial": runs / "spatial",
                "spatial-planning": runs / "spatial-planning",
                "spatial-capacity": runs / "spatial-capacity",
            },
            offline=True,
            capacity_assumptions=other_assumptions,
        )
    # Different adapter bytes reject the pre-existing planning run.
    other_plan = tmp_path / "plan-other.gpkg"
    other_plan.write_bytes(b"different-plan-adapter\n")
    with pytest.raises(ValueError, match="adapter identities differ"):
        composition.run(
            NAME,
            district=ct.DISTRICT,
            domains=["spatial", "spatial-planning"],
            runs_root=runs,
            out=tmp_path / "out-other-plan",
            overrides={"spatial": runs / "spatial", "spatial-planning": runs / "spatial-planning"},
            offline=True,
            plan_data=other_plan,
        )

    # Auto-execution passes snapshot, planning options, adapters and assumptions.
    calls = {}

    def fake_planning_run(query, **kwargs):
        calls["planning"] = {"query": query, **kwargs}
        make_planning_run(
            Path(kwargs["out"]),
            local_inputs=local_inputs,
            as_of=kwargs["as_of"],
        )

    from municipal_framework import spatial_capacity_workflow, spatial_planning

    runs2 = tmp_path / "runs-auto"
    make_spatial_run(runs2 / "spatial")
    monkeypatch.setattr(spatial_planning, "run", fake_planning_run)

    def fake_capacity_run(query, **kwargs):
        calls["capacity"] = {"query": query, **kwargs}
        make_capacity_run(
            Path(kwargs["out"]),
            scenario_version="2.0.0",
            scenarios=custom_scenarios,
            local_inputs=[
                {"role": "capacity_assumptions", "sha256": assumptions_sha, "suffix": ".json"}
            ],
            planning_as_of="2026-12-15",
            spatial_fp="a" * 64,
            planning_fp="b" * 64,
        )

    monkeypatch.setattr(spatial_capacity_workflow, "run", fake_capacity_run)
    cp_auto, _ = composition.run(
        NAME,
        district=ct.DISTRICT,
        domains=["spatial", "spatial-planning", "spatial-capacity"],
        runs_root=runs2,
        out=tmp_path / "out-auto",
        offline=False,
        execute_missing=True,
        planning_as_of="2026-12-15",
        plan_data=plan_file,
        regulations=regulations_file,
        capacity_assumptions=assumptions_path,
    )
    assert calls["planning"]["query"] == NAME
    assert calls["planning"]["as_of"] == "2026-12-15"
    assert Path(calls["planning"]["plan_data"]) == plan_file
    assert Path(calls["planning"]["regulations"]) == regulations_file
    assert Path(calls["planning"]["spatial_run"]) == runs2 / "spatial"
    assert calls["capacity"]["query"] == NAME
    assert Path(calls["capacity"]["assumptions"]) == assumptions_path
    assert Path(calls["capacity"]["planning_run"]).name.startswith("spatial-planning")
    assert calls["capacity"]["discover_housing_demand"] is False
    assert cp_auto["state"] in {"complete", "complete_with_limitations"}


# ---------------------------------------------------------------------------
# Unavailable effective plan geometry and partial failures
# ---------------------------------------------------------------------------


def test_spatial_unavailable_effective_plan_geometry_preserves_other_domains(tmp_path):
    runs = make_nine_domain_workspace(
        tmp_path,
        planning_kwargs={"effective_plan_area_count": 0, "fingerprint": "b" * 64},
        capacity_kwargs={"unavailable_geometry": True, "fingerprint": "c" * 64},
    )
    out = tmp_path / "out"
    checkpoint, _ = composition.run(
        NAME,
        district=ct.DISTRICT,
        domains="all",
        runs_root=runs,
        out=out,
        offline=True,
    )
    result = _result(out, checkpoint)
    manifest = json.loads((result / "manifest.json").read_text())
    validation = json.loads((result / "validation.json").read_text())
    assert checkpoint["state"] == "complete_with_limitations"
    assert set(manifest["request"]["selected_domains"]) == set(dependencies.DOMAIN_ORDER)
    planning_scope = validation["scope_coverage"]["spatial-planning"]
    assert planning_scope["coverage"]["status"] == "limited"
    assert "no_effective_machine_readable_plan_geometry" in planning_scope["coverage"]["issues"]
    assert planning_scope["actual_scope"]["effective_plan_geometry_status"] == "unavailable"
    capacity_scope = validation["scope_coverage"]["spatial-capacity"]
    assert capacity_scope["actual_scope"]["plan_geometry_coverage"] == "unavailable_no_effective_plan_geometry"
    assert "no_effective_machine_readable_plan_geometry" in capacity_scope["coverage"]["issues"]
    unavailable = {(item["domain"], item["area"]) for item in validation["unavailable_areas"]}
    assert ("spatial-planning", "effective_plan_geometry") in unavailable
    assert ("spatial-capacity", "effective_plan_geometry") in unavailable
    assert all(not check["is_contradiction"] for check in validation["consistency_checks"])
    indicators = _read_csv(result / "integrated_indicators.csv")
    domains = {row["domain"] for row in indicators}
    assert {"demography", "finance", "rud", "fiscal", "housing", "housing-demand", "spatial", "spatial-planning", "spatial-capacity"} <= domains
    central = {
        row["metric"]: row
        for row in indicators
        if row["domain"] == "spatial-capacity" and row["scenario"] == "central"
    }
    assert central["gross_new_stock_capacity_dwellings"]["value"] == ""
    assert central["gross_new_stock_capacity_dwellings"]["usable"] == "False"
    assert central["capacity_evaluated_area_count"]["value"] == "0.0" or central["capacity_evaluated_area_count"]["value"] == "0"


def test_spatial_partial_failure_and_recovery(tmp_path):
    runs = make_nine_domain_workspace(tmp_path)
    # Remove capacity run -> spatial and planning still selectable; capacity fails.
    shutil.rmtree(runs / "spatial-capacity")
    out = tmp_path / "out"
    partial, _ = composition.run(
        NAME,
        district=ct.DISTRICT,
        domains="all",
        runs_root=runs,
        out=out,
        offline=True,
    )
    result = _result(out, partial)
    manifest = json.loads((result / "manifest.json").read_text())
    assert partial["state"] == "partial_failure"
    assert "spatial-capacity" in manifest["failed_domains"]
    assert manifest["failed_domains"]["spatial-capacity"]["code"] == "no_compatible_run"
    assert {"spatial", "spatial-planning"} <= set(manifest["domains"])
    assert "demography" in manifest["domains"]
    indicators = _read_csv(result / "integrated_indicators.csv")
    assert any(row["domain"] == "spatial" for row in indicators)
    assert not any(row["domain"] == "spatial-capacity" for row in indicators)

    # Restore capacity run and recover to complete composition in a fresh output.
    make_capacity_run(
        runs / "spatial-capacity",
        spatial_fp="a" * 64,
        planning_fp="b" * 64,
        planning_as_of="2026-12-15",
        housing_demand_fp="q" * 64,
        housing_demand_scope={
            "opening_year": 2025,
            "horizon_year": 2030,
            "requested_to": 2030,
            "horizon_clipped": False,
        },
    )
    recovered, _ = composition.run(
        NAME,
        district=ct.DISTRICT,
        domains="all",
        runs_root=runs,
        out=tmp_path / "out-recovered",
        offline=True,
    )
    result_recovered = _result(tmp_path / "out-recovered", recovered)
    recovered_manifest = json.loads((result_recovered / "manifest.json").read_text())
    assert recovered["state"] == "complete_with_limitations"
    assert recovered_manifest["failed_domains"] == {}
    assert "spatial-capacity" in recovered_manifest["domains"]


# ---------------------------------------------------------------------------
# Rejected evidence, tampered artifacts and analytical identity
# ---------------------------------------------------------------------------


def test_spatial_rejected_evidence_and_tampered_geospatial_artifacts(tmp_path):
    runs = tmp_path / "runs"
    findings = [
        {
            "id": "SPATIAL-TERRITORY-MUNICIPALITY_AREA_M2",
            "kind": "observed_spatial_geometry",
            "field": "municipality_area_m2",
            "value": 1000000.0,
            "status": "rejected",
            "source_ids": ["ruian_111111"],
            "dataset": "territorial_structure.csv",
        }
    ]
    make_spatial_run(runs / "spatial", findings=findings)
    out = tmp_path / "out"
    checkpoint, _ = composition.run(
        NAME,
        district=ct.DISTRICT,
        domains=["spatial"],
        runs_root=runs,
        out=out,
        offline=True,
    )
    result = _result(out, checkpoint)
    evidence = json.loads((result / "evidence.json").read_text())
    rejected = [item for item in evidence["findings"] if item.get("original_id") == "SPATIAL-TERRITORY-MUNICIPALITY_AREA_M2"]
    assert rejected
    assert rejected[0]["consumption_status"] == "rejected"
    assert rejected[0]["usable"] is False
    assert rejected[0]["value"] is None
    manifest = json.loads((result / "manifest.json").read_text())
    assert manifest["domains"]["spatial"]["highlights"]["municipality_area_m2"] is None
    indicators = _read_csv(result / "integrated_indicators.csv")
    area = next(row for row in indicators if row["domain"] == "spatial" and row["metric"] == "municipality_area_m2")
    assert area["value"] == ""
    assert area["usable"] == "False"
    assert area["consumption_status"] == "rejected"

    # Tampered geospatial artifact file fails checkpoint integrity.
    tampered = tmp_path / "runs-tampered" / "spatial"
    make_spatial_run(tampered)
    checkpoint_data = json.loads((tampered / "checkpoint.json").read_text())
    artifact = tampered / checkpoint_data["result_directory"] / "municipality_boundary.geojson"
    artifact.write_text(artifact.read_text(encoding="utf-8") + "tampered", encoding="utf-8")
    with pytest.raises(ValueError, match="valid reusable dependency|hash"):
        composition.run(
            NAME,
            district=ct.DISTRICT,
            domains=["spatial"],
            runs_root=tmp_path / "runs-tampered",
            out=tmp_path / "out-tampered",
            overrides={"spatial": tampered},
            offline=True,
        )
    # Tampered geospatial contract CRS fails contract validation even after hashes update.
    contract_tampered = tmp_path / "runs-contract-tampered" / "spatial"
    _, result_dir = make_spatial_run(contract_tampered)
    contract_path = result_dir / "geospatial_contract.json"
    contract = json.loads(contract_path.read_text())
    contract["crs"]["analysis"] = "EPSG:4326"
    contract_path.write_text(json.dumps(contract, sort_keys=True) + "\n", encoding="utf-8")
    cp = json.loads((contract_tampered / "checkpoint.json").read_text())
    files = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(result_dir.iterdir())
        if path.is_file()
    }
    cp["files"] = files
    cp["analytical_files"] = {name: digest for name, digest in files.items() if name != "execution.json"}
    cp["artifact_fingerprint"] = run_store.artifact_fingerprint(files)
    (contract_tampered / "checkpoint.json").write_text(json.dumps(cp, sort_keys=True) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="EPSG:5514|valid reusable dependency"):
        dependencies.validate_candidate(contract_tampered)


def test_spatial_analytical_identity_and_offline_reproducibility(tmp_path):
    runs = make_nine_domain_workspace(tmp_path)
    first_out = tmp_path / "first"
    second_out = tmp_path / "second"
    first, reused_first = composition.run(
        NAME,
        district=ct.DISTRICT,
        domains="all",
        runs_root=runs,
        out=first_out,
        offline=True,
    )
    assert reused_first is False
    second, reused_second = composition.run(
        NAME,
        district=ct.DISTRICT,
        domains="all",
        runs_root=runs,
        out=second_out,
        offline=True,
    )
    assert reused_second is False
    assert first["fingerprint"] == second["fingerprint"]
    first_result = _result(first_out, first)
    second_result = _result(second_out, second)
    for name in composition.ANALYTICAL_OUTPUT_FILES:
        assert (first_result / name).read_bytes() == (second_result / name).read_bytes()
    assert (first_result / "execution.json").read_bytes() != (second_result / "execution.json").read_bytes()
    reused_checkpoint, reused = composition.run(
        NAME,
        district=ct.DISTRICT,
        domains="all",
        runs_root=runs,
        out=first_out,
        offline=True,
    )
    assert reused is True
    assert reused_checkpoint["fingerprint"] == first["fingerprint"]
    # Changing only upstream spatial execution metadata must not change identity or
    # analytical outputs.
    spatial_run = runs / "spatial"
    cp = json.loads((spatial_run / "checkpoint.json").read_text())
    spatial_result = spatial_run / cp["result_directory"]
    changed = dict(cp)
    changed["files"] = dict(cp["files"])
    execution_path = spatial_result / "execution.json"
    if execution_path.is_file():
        execution_path.write_text(json.dumps({"invocation": {"mode": "different"}}) + "\n", encoding="utf-8")
        changed["files"]["execution.json"] = hashlib.sha256(execution_path.read_bytes()).hexdigest()
    else:
        # Add execution metadata to the upstream run without touching analytical output.
        execution_path.write_text(json.dumps({"invocation": {"mode": "different"}}) + "\n", encoding="utf-8")
        changed["files"]["execution.json"] = hashlib.sha256(execution_path.read_bytes()).hexdigest()
        changed["execution_metadata_file"] = "execution.json"
        changed["analytical_files"] = {
            name: digest for name, digest in changed["files"].items() if name != "execution.json"
        }
    changed["artifact_fingerprint"] = run_store.artifact_fingerprint(changed["files"])
    (spatial_run / "checkpoint.json").write_text(json.dumps(changed, sort_keys=True) + "\n", encoding="utf-8")
    third_out = tmp_path / "third"
    third, _ = composition.run(
        NAME,
        district=ct.DISTRICT,
        domains="all",
        runs_root=runs,
        out=third_out,
        offline=True,
    )
    assert third["fingerprint"] == first["fingerprint"]
    third_result = _result(third_out, third)
    for name in composition.ANALYTICAL_OUTPUT_FILES:
        assert (first_result / name).read_bytes() == (third_result / name).read_bytes()


# ---------------------------------------------------------------------------
# Existing six-domain compatibility, base installation and CLI propagation
# ---------------------------------------------------------------------------


def test_existing_six_domain_composition_without_spatial_extras(tmp_path, monkeypatch):
    ct.make_demography(tmp_path)
    ct.make_finance(tmp_path)
    ct.make_rud(tmp_path)
    ct.make_fiscal(tmp_path)
    ct.make_housing(tmp_path)
    ct.make_housing_demand(tmp_path)
    blocked = {"geopandas", "shapely", "pyproj", "pyogrio", "pyarrow", "pandas"}
    original_import = builtins.__import__

    def guarded_import(name, *args, **kwargs):
        if name.split(".")[0] in blocked:
            raise ImportError(f"blocked optional spatial dependency: {name}")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    checkpoint, _ = composition.run(
        NAME,
        district=ct.DISTRICT,
        domains=("demography", "finance", "rud", "housing", "fiscal", "housing-demand"),
        runs_root=tmp_path / "runs",
        out=tmp_path / "out",
        offline=True,
    )
    result = _result(tmp_path / "out", checkpoint)
    manifest = json.loads((result / "manifest.json").read_text())
    assert checkpoint["state"] == "complete_with_limitations"
    assert set(manifest["domains"]) == {
        "demography",
        "finance",
        "rud",
        "housing",
        "fiscal",
        "housing-demand",
    }
    assert manifest["geospatial_artifacts"] == {}


def test_compose_cli_forwards_spatial_options_adapters_and_overrides(tmp_path, monkeypatch):
    captured = {}

    def fake_compose(query, **kwargs):
        captured["query"] = query
        captured.update(kwargs)
        return {"state": "complete_with_limitations", "fingerprint": "a" * 64}, False

    monkeypatch.setattr(composition, "run", fake_compose)
    plan_file = tmp_path / "plan.gpkg"
    regs_file = tmp_path / "regs.json"
    constraint_file = tmp_path / "constraints.geojson"
    assumptions_file = tmp_path / "assumptions.json"
    plan_file.write_text("plan")
    regs_file.write_text("{}")
    constraint_file.write_text("{}")
    assumptions_file.write_text("{}")
    exit_code = cli.main(
        [
            "compose",
            NAME,
            "--domains",
            "spatial,spatial-planning,spatial-capacity",
            "--runs-root",
            str(tmp_path / "runs"),
            "--out",
            str(tmp_path / "out"),
            "--offline",
            "--snapshot",
            "2025-12-31",
            "--planning-as-of",
            "2026-12-15",
            "--plan-data",
            str(plan_file),
            "--regulations",
            str(regs_file),
            "--constraint-data",
            str(constraint_file),
            "--capacity-assumptions",
            str(assumptions_file),
            "--capacity-demand-comparison",
            "--spatial-cache",
            str(tmp_path / "spatial-cache"),
            "--grid-size-m",
            "250",
            "--grid-min-buildings",
            "5",
            "--grid-min-dwelling-coverage",
            "0.8",
            "--grid-family-threshold",
            "0.7",
            "--core-density-threshold",
            "12",
            "--dominant-settlement-share",
            "0.5",
            "--spatial-run",
            str(tmp_path / "spatial"),
            "--spatial-planning-run",
            str(tmp_path / "planning"),
            "--spatial-capacity-run",
            str(tmp_path / "capacity"),
        ]
    )
    assert exit_code == 0
    assert captured["snapshot"] == "2025-12-31"
    assert captured["planning_as_of"] == "2026-12-15"
    assert captured["plan_data"] == plan_file
    assert captured["regulations"] == regs_file
    assert captured["constraint_data"] == [constraint_file]
    assert captured["capacity_assumptions"] == assumptions_file
    assert captured["capacity_demand_comparison"] is True
    assert captured["spatial_cache"] == tmp_path / "spatial-cache"
    assert captured["grid_size_m"] == 250.0
    assert captured["grid_min_buildings"] == 5
    assert captured["grid_min_dwelling_coverage"] == 0.8
    assert captured["grid_family_threshold"] == 0.7
    assert captured["core_density_threshold"] == 12.0
    assert captured["dominant_settlement_share"] == 0.5
    assert captured["overrides"]["spatial"] == tmp_path / "spatial"
    assert captured["overrides"]["spatial-planning"] == tmp_path / "planning"
    assert captured["overrides"]["spatial-capacity"] == tmp_path / "capacity"


def test_spatial_auto_execution_propagates_snapshot_and_grid_settings(tmp_path, monkeypatch):
    calls = {}

    def fake_spatial_run(query, **kwargs):
        calls["query"] = query
        calls.update(kwargs)
        settings = {
            "grid_size_m": kwargs.get("grid_size_m") or 200.0,
            "grid_min_buildings": kwargs.get("grid_min_buildings") or 4,
            "grid_min_dwelling_coverage": kwargs.get("grid_min_dwelling_coverage") or 0.9,
            "grid_family_threshold": kwargs.get("grid_family_threshold") or 0.8,
            "core_density_threshold": kwargs.get("core_density_threshold") or 10.0,
            "dominant_settlement_share": kwargs.get("dominant_settlement_share") or 0.6,
        }
        make_spatial_run(
            Path(kwargs["out"]),
            snapshot=kwargs.get("snapshot"),
            parameters_edits={"settings": settings},
        )

    from municipal_framework import spatial

    monkeypatch.setattr(spatial, "run", fake_spatial_run)
    runs = tmp_path / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    checkpoint, _ = composition.run(
        NAME,
        district=ct.DISTRICT,
        domains=["spatial"],
        runs_root=runs,
        out=tmp_path / "out",
        offline=False,
        execute_missing=True,
        snapshot="2025-12-31",
        grid_size_m=250,
        grid_min_buildings=5,
        grid_min_dwelling_coverage=0.8,
        grid_family_threshold=0.7,
        core_density_threshold=12,
        dominant_settlement_share=0.5,
    )
    assert checkpoint["state"] in {"complete", "complete_with_limitations"}
    assert calls["snapshot"] == "2025-12-31"
    assert calls["grid_size_m"] == 250
    assert calls["grid_min_buildings"] == 5
    assert calls["grid_min_dwelling_coverage"] == 0.8
    assert calls["grid_family_threshold"] == 0.7
    assert calls["core_density_threshold"] == 12
    assert calls["dominant_settlement_share"] == 0.5
    result = _result(tmp_path / "out", checkpoint)
    manifest = json.loads((result / "manifest.json").read_text())
    assert manifest["request"]["requested_snapshot"] == "2025-12-31"
    assert manifest["domains"]["spatial"]["highlights"]["requested_snapshot"] == "2025-12-31"


# ---------------------------------------------------------------------------
# L1-L4 remediation regressions
# ---------------------------------------------------------------------------


def _review_demography_data():
    return {
        "opening_year": 2025,
        "annual": {2025: {"population": 1000}},
        "scenarios": ["recent"],
        "projection": {
            ("recent", 2030): {
                "closing_population": 900,
                "status": "conditional_scenario",
            }
        },
    }


def _valid_comparison_row(**overrides):
    row = {
        "capacity_scenario_id": "central",
        "demographic_scenario": "recent",
        "assumption_profile": "reference",
        "stock_scenario": "reference",
        "demand_scenario_id": "recent|reference|reference",
        "demand_opening_year": "2025",
        "demand_horizon_year": "2030",
        "demand_accounting_years_projected": "5",
        "capacity_planning_as_of_date": "2026-12-15",
        "capacity_reference_cutoff_date": "2026-12-15",
        "remaining_overlap_start_year": "2026",
        "remaining_overlap_end_year": "2030",
        "remaining_overlap_years": "5.0",
        "annual_slice_status": "validated_annual_remaining_slice_prorated_linear_partial_year",
        "demand_units": "dwellings",
        "capacity_units": "dwellings_and_residents",
        "units_compatible": "True",
        "comparison_status": "conditional_demand_comparison",
        "remaining_gross_new_construction_requirement": "100.0",
        "remaining_additional_occupied_requirement": "80.0",
        "conditional_deliverable_gross_dwellings_within_remaining_overlap": "50.0",
        "gross_capacity_minus_gross_new_construction_requirement_dwellings": "19.0",
        "conditionality": "conditional_not_market_demand",
    }
    row.update(overrides)
    return row


def _capacity_selection_context(tmp_path, comparison_rows):
    cap_dir = tmp_path / "runs" / "capacity"
    make_capacity_run(
        cap_dir,
        housing_demand_fp="q" * 64,
        housing_demand_scope={
            "opening_year": 2025,
            "horizon_year": 2030,
            "requested_to": 2030,
            "horizon_clipped": False,
        },
        comparison_rows=comparison_rows,
    )
    ct.make_housing_demand(tmp_path, horizon_year=2030)
    capacity = dependencies.validate_candidate(cap_dir)
    housing_demand = dependencies.validate_candidate(
        tmp_path / "runs" / "housing-demand"
    )
    capacity_data = composition._load_spatial_capacity_data(capacity)
    selected = {
        "demography": {},
        "spatial-capacity": capacity,
        "housing-demand": housing_demand,
    }
    data = {
        "demography": _review_demography_data(),
        "spatial-capacity": capacity_data,
    }
    return selected, data


def test_l1_rejected_summary_nested_spatial_and_terminal_outputs_fail_closed(tmp_path):
    selected = {"demography": {}, "spatial-capacity": {}}
    summary = {
        "capacity_scenario_id": "central",
        "status": "rejected",
        "conditional_gross_capacity_dwellings": "130",
        "additional_capacity_lower_bound": "50",
        "additional_capacity_upper_bound": "100",
    }
    data = {
        "demography": _review_demography_data(),
        "spatial-capacity": {"summary_rows": [summary]},
    }
    for policy in (
        evidence_policy.build_policy([], terminal=True),
        evidence_policy.build_policy([]),
    ):
        row = composition._scenario_linkage(
            selected, data, 2030, policy, {}, 2030
        )[0]
        assert row["spatial_capacity_conditional_gross_dwellings"] is None
        assert row["spatial_capacity_additional_lower_bound"] is None
        assert row["spatial_capacity_additional_upper_bound"] is None
        assert row["spatial_capacity_remaining_overlap_years"] is None

    # Bounds do not override rejected summary status in highlights.
    candidate = {
        "kind": "spatial-capacity",
        "municipality": MUNICIPALITY,
        "result_dir": tmp_path,
        "analytical_files": {},
    }
    nonterminal = evidence_policy.build_policy([])
    highlight = composition._domain_highlights(
        "spatial-capacity",
        candidate,
        data,
        nonterminal,
        {},
        2030,
        selected=selected,
    )
    assert highlight["central"]["conditional_gross_capacity_dwellings"] is None
    assert highlight["central"]["additional_capacity_lower_bound"] is None
    assert highlight["central"]["additional_capacity_upper_bound"] is None
    assert highlight["comparison_row_count"] == 0

    # Missing central scenario is not replaced by an arbitrary first scenario.
    low_only = {
        "summary_rows": [
            {**summary, "capacity_scenario_id": "low", "status": "validated_with_limitations"},
        ]
    }
    missing_data = {
        "demography": _review_demography_data(),
        "spatial-capacity": low_only,
    }
    row = composition._scenario_linkage(
        selected, missing_data, 2030, nonterminal, {}, 2030
    )[0]
    assert row["spatial_capacity_gross_new_stock_dwellings"] is None
    assert row["spatial_capacity_additional_lower_bound"] is None
    missing_highlight = composition._domain_highlights(
        "spatial-capacity",
        candidate,
        missing_data,
        nonterminal,
        {},
        2030,
        selected=selected,
    )
    assert missing_highlight["central"] == {}
    assert missing_highlight["central_gross_new_stock_capacity_dwellings"] is None

    # Nested spatial rows are gated under terminal failure and rejected status.
    spatial_data = {
        "spatial": {
            "territorial_structure": {
                "municipality_code": MUNICIPALITY["code"],
                "municipality_area_m2": "1000000",
                "status": "validated",
            },
            "land_categories": [
                {
                    "geography_level": "municipality",
                    "category_code": "2",
                    "category_name": "orná půda",
                    "status": "rejected",
                    "registered_area_m2": "500000",
                }
            ],
            "residential_density": [
                {
                    "geographic_group": "all_eligible_cells",
                    "composition": "all",
                    "metric": "gross_grid_recorded_dwellings_per_gross_ha",
                    "value": "4.5",
                    "median": "4.5",
                    "status": "validated_with_limitations",
                }
            ],
            "registered_building_statistics": [
                {
                    "geography_level": "municipality",
                    "residential_type": "all",
                    "building_count": "25",
                    "status": "validated_with_limitations",
                },
                {
                    "geography_level": "municipality_part",
                    "geography_code": "100",
                    "geography_name": "Město",
                    "residential_type": "all",
                    "building_count": "20",
                    "status": "validated_with_limitations",
                },
            ],
        }
    }
    spatial_candidate = {
        "kind": "spatial",
        "municipality": MUNICIPALITY,
        "result_dir": tmp_path,
        "analytical_files": {},
    }
    terminal_policy = evidence_policy.build_policy([], terminal=True)
    spatial_highlight = composition._domain_highlights(
        "spatial",
        spatial_candidate,
        spatial_data,
        terminal_policy,
        {},
        2030,
        selected={"spatial": spatial_candidate},
    )
    assert spatial_highlight["municipality_area_m2"] is None
    assert spatial_highlight["territorial_structure"]["municipality_area_m2"] is None
    assert spatial_highlight["land_categories"][0]["registered_area_m2"] is None
    assert spatial_highlight["residential_density_context"][0]["median"] is None
    assert spatial_highlight["registered_building_statistics"][0]["building_count"] is None
    # Municipality-part rows (issue #34) pass the same terminal gate and keep their names.
    assert len(spatial_highlight["registered_building_statistics"]) == 1
    part_row = spatial_highlight["registered_building_statistics_by_part"][0]
    assert part_row["geography_name"] == "Město"
    assert part_row["building_count"] is None
    assert part_row["metric_status"]["building_count"]["usable"] is False
    indicators = composition._integrated_indicators(
        {"spatial": spatial_candidate},
        {"spatial": spatial_highlight},
        {},
    )
    assert all(not row["usable"] for row in indicators if row["domain"] == "spatial")

    # Rejected individual land-category metric finding clears nested row,
    # indicator status/evidence linkage, and accepted zero is preserved.
    accepted_spatial_data = {
        "spatial": {
            "territorial_structure": {
                "municipality_code": MUNICIPALITY["code"],
                "municipality_area_m2": "1000000",
                "status": "validated",
            },
            "land_categories": [
                {
                    "geography_level": "municipality",
                    "category_code": "2",
                    "category_name": "orná půda",
                    "status": "validated",
                    "registered_area_m2": "500000",
                },
                {
                    "geography_level": "municipality",
                    "category_code": "3",
                    "category_name": "chmelnice",
                    "status": "validated",
                    "registered_area_m2": "0",
                },
            ],
            "residential_density": [],
            "registered_building_statistics": [],
        }
    }
    land_finding = {
        "id": "spatial:SPATIAL-LAND-municipality-municipality-2-REGISTERED_AREA_M2",
        "original_id": "SPATIAL-LAND-municipality-municipality-2-REGISTERED_AREA_M2",
        "domain": "spatial",
        "dataset": "land_categories.csv",
        "field": "registered_area_m2",
        "row_key": "municipality:municipality:2",
        "consumption_status": "rejected",
        "usable": False,
        "value": None,
    }
    land_policy = evidence_policy.build_policy([land_finding])
    land_highlight = composition._domain_highlights(
        "spatial",
        spatial_candidate,
        accepted_spatial_data,
        land_policy,
        {},
        2030,
        selected={"spatial": spatial_candidate},
    )
    assert land_highlight["land_categories"][0]["registered_area_m2"] is None
    assert land_highlight["land_categories"][0]["metric_status"]["registered_area_m2"]["usable"] is False
    assert land_highlight["land_categories"][1]["registered_area_m2"] == 0.0
    land_indicators = composition._integrated_indicators(
        {"spatial": spatial_candidate},
        {"spatial": land_highlight},
        {("spatial", land_finding["original_id"]): {**land_finding, "id": land_finding["id"]}},
    )
    land_rows = [
        row
        for row in land_indicators
        if row["metric"] == "registered_land_category_area_m2"
    ]
    assert len(land_rows) == 2
    assert land_rows[0]["value"] is None and land_rows[0]["usable"] is False
    assert land_rows[1]["value"] == 0.0 and land_rows[1]["usable"] is True


def test_l1_terminal_contradiction_clears_capacity_across_outputs(tmp_path):
    runs = make_nine_domain_workspace(tmp_path)
    # Arithmetic contradiction: lower bound exceeds upper bound.
    make_capacity_run(
        runs / "spatial-capacity",
        spatial_fp="a" * 64,
        planning_fp="b" * 64,
        housing_demand_fp="q" * 64,
        housing_demand_scope={
            "opening_year": 2025,
            "horizon_year": 2030,
            "requested_to": 2030,
            "horizon_clipped": False,
        },
        summary_overrides={
            "central": {
                "additional_capacity_lower_bound": "700",
                "additional_capacity_upper_bound": "500",
            }
        },
    )
    out = tmp_path / "composed"
    with pytest.raises(ValueError, match="Cross-domain composition validation failed"):
        composition.run(
            NAME,
            district=ct.DISTRICT,
            domains="all",
            runs_root=runs,
            out=out,
            offline=True,
        )
    checkpoint = json.loads((out / "checkpoint.json").read_text())
    result = _result(out, checkpoint)
    manifest = json.loads((result / "manifest.json").read_text())
    evidence = json.loads((result / "evidence.json").read_text())
    validation = json.loads((result / "validation.json").read_text())
    report = (result / "report.md").read_text(encoding="utf-8")
    assert validation["status"] == "validation_failed"
    assert all(not finding["usable"] for finding in evidence["findings"])
    capacity = manifest["domains"]["spatial-capacity"]["highlights"]
    assert capacity["central"]["additional_capacity_lower_bound"] is None
    assert capacity["central"]["additional_capacity_upper_bound"] is None
    assert capacity["central"]["gross_new_stock_capacity_dwellings"] is None
    assert capacity["comparison_row_count"] == 0
    linkage = _read_csv(result / "scenario_linkage.csv")
    for row in linkage:
        assert row["spatial_capacity_additional_lower_bound"] == ""
        assert row["spatial_capacity_gross_new_stock_dwellings"] == ""
    indicators = _read_csv(result / "integrated_indicators.csv")
    capacity_indicators = [
        row for row in indicators if row["domain"] == "spatial-capacity"
    ]
    assert capacity_indicators
    assert all(row["value"] == "" and row["usable"] == "False" for row in capacity_indicators)
    # Hex fingerprints/hashes may contain these digits by chance; check numbers only.
    report_numbers = set(re.findall(r"(?<![0-9a-f])[0-9][0-9 \u00a0]*(?![0-9a-f])", re.sub(r"\b[0-9a-f]{16,}\b", "", report)))
    assert not {"700", "500"} & {value.replace(" ", "").replace("\u00a0", "") for value in report_numbers}
    assert "nesmějí být použity" in report


def test_l2_horizon_dependency_units_and_evidence_gating(tmp_path):
    # No housing-demand selected: static capacity remains usable, comparison withheld.
    rows = [_valid_comparison_row(demand_horizon_year="2040")]
    selected, data = _capacity_selection_context(tmp_path, rows)
    selected_no_hd = {
        "demography": {},
        "spatial-capacity": selected["spatial-capacity"],
    }
    policy = evidence_policy.build_policy([])
    row = composition._scenario_linkage(
        selected_no_hd, data, 2030, policy, {}, 2030
    )[0]
    assert row["spatial_capacity_gross_new_stock_dwellings"] == 538.0
    assert row["spatial_capacity_additional_lower_bound"] == 361.0
    assert row["spatial_capacity_demand_comparison_status"] == "unavailable_housing_demand_not_selected"
    assert row["spatial_capacity_remaining_overlap_years"] is None
    assert row["spatial_capacity_remaining_gross_new_construction_requirement"] is None

    # Valid same-horizon comparison with exact scenario identity.
    selected_valid, data_valid = _capacity_selection_context(tmp_path / "valid", [_valid_comparison_row()])
    policy = evidence_policy.build_policy([])
    row = composition._scenario_linkage(
        selected_valid, data_valid, 2030, policy, {}, 2030
    )[0]
    assert row["spatial_capacity_demand_comparison_status"] == "conditional_demand_comparison"
    assert row["spatial_capacity_remaining_overlap_years"] == 5.0
    assert row["spatial_capacity_remaining_gross_new_construction_requirement"] == 100.0
    assert row["spatial_capacity_conditional_deliverable_gross_dwellings"] == 50.0

    # Mismatched exact scenario ID, missing opening/horizon, invalid status
    # and invalid units/slice semantics withhold the comparison only.
    invalid_variants = [
        {"demand_scenario_id": "stress|reference|reference"},
        {"demand_opening_year": ""},
        {"demand_horizon_year": ""},
        {"comparison_status": "unavailable_capacity"},
        {"units_compatible": "False"},
        {"demand_units": "households"},
        {"annual_slice_status": "unvalidated_linear_rescale"},
        {"remaining_overlap_years": "0"},
    ]
    for index, variant in enumerate(invalid_variants):
        selected_variant, data_variant = _capacity_selection_context(
            tmp_path / f"invalid-{index}",
            [_valid_comparison_row(**variant)],
        )
        row = composition._scenario_linkage(
            selected_variant, data_variant, 2030, policy, {}, 2030
        )[0]
        assert row["spatial_capacity_gross_new_stock_dwellings"] == 538.0
        assert row["spatial_capacity_additional_lower_bound"] == 361.0
        assert row["spatial_capacity_demand_comparison_status"] != "conditional_demand_comparison"
        assert row["spatial_capacity_remaining_overlap_years"] is None
        assert row["spatial_capacity_remaining_gross_new_construction_requirement"] is None

    # Rejected demand-comparison evidence finding clears comparison values.
    selected_rejected, data_rejected = _capacity_selection_context(
        tmp_path / "rejected", [_valid_comparison_row()]
    )
    rejected_finding = {
        "id": "spatial-capacity:DEMAND-COMPARISON-0001-REMAINING-OVERLAP-YEARS",
        "original_id": "DEMAND-COMPARISON-0001-REMAINING-OVERLAP-YEARS",
        "domain": "spatial-capacity",
        "kind": "capacity_demand_comparison",
        "dataset": "capacity_demand_comparison.csv",
        "field": "remaining_overlap_years",
        "row_key": "scenario:central|demand:recent|reference|reference",
        "consumption_status": "rejected",
        "usable": False,
        "value": None,
    }
    rejected_policy = evidence_policy.build_policy([rejected_finding])
    row = composition._scenario_linkage(
        selected_rejected, data_rejected, 2030, rejected_policy, {}, 2030
    )[0]
    assert row["spatial_capacity_gross_new_stock_dwellings"] == 538.0
    assert row["spatial_capacity_remaining_overlap_years"] is None
    assert row["spatial_capacity_demand_comparison_status"] != "conditional_demand_comparison"

    # Source-linked comparison evidence has no numeric year; effective horizon
    # 2030 with upstream 2040 comparison rows withholds comparisons/evidence.
    workspace = tmp_path / "workspace-2040"
    runs_2040 = make_nine_domain_workspace(workspace, horizon_year=2040)
    out_2040 = workspace / "out-2040"
    cp_2040, _ = composition.run(
        NAME,
        district=ct.DISTRICT,
        domains="all",
        runs_root=runs_2040,
        out=out_2040,
        to=2040,
        offline=True,
    )
    result_2040 = _result(out_2040, cp_2040)
    linkage_2040 = _read_csv(result_2040 / "scenario_linkage.csv")
    row_2040 = next(row for row in linkage_2040 if row["scenario"] == "recent")
    assert row_2040["spatial_capacity_demand_comparison_status"] == "conditional_demand_comparison"
    assert row_2040["spatial_capacity_remaining_overlap_years"] == "5.0"
    assert row_2040["spatial_capacity_remaining_overlap_years_evidence_id"]
    evidence_2040 = json.loads((result_2040 / "evidence.json").read_text())
    comparison_evidence = [
        finding
        for finding in evidence_2040["findings"]
        if finding.get("dataset") == "capacity_demand_comparison.csv"
    ]
    assert comparison_evidence
    assert all("year" not in finding for finding in comparison_evidence)
    assert any(finding.get("usable") for finding in comparison_evidence)
    usable_id = row_2040["spatial_capacity_remaining_overlap_years_evidence_id"]
    assert any(finding["id"] == usable_id for finding in evidence_2040["findings"])

    out_2030 = workspace / "out-2030"
    cp_2030, _ = composition.run(
        NAME,
        district=ct.DISTRICT,
        domains="all",
        runs_root=runs_2040,
        out=out_2030,
        to=2030,
        offline=True,
    )
    result_2030 = _result(out_2030, cp_2030)
    manifest_2030 = json.loads((result_2030 / "manifest.json").read_text())
    evidence_2030 = json.loads((result_2030 / "evidence.json").read_text())
    report_2030 = (result_2030 / "report.md").read_text(encoding="utf-8")
    capacity_2030 = manifest_2030["domains"]["spatial-capacity"]["highlights"]
    assert capacity_2030["central"]["gross_new_stock_capacity_dwellings"] == 538.0
    assert capacity_2030["central"]["additional_capacity_lower_bound"] == 361.0
    assert capacity_2030["comparison_row_count"] == 0
    assert capacity_2030["comparison_status_counts"] == {}
    assert capacity_2030["comparison_withheld_reason"]
    linkage_2030 = _read_csv(result_2030 / "scenario_linkage.csv")
    row_2030 = next(row for row in linkage_2030 if row["scenario"] == "recent")
    assert row_2030["spatial_capacity_gross_new_stock_dwellings"] == "538.0"
    assert row_2030["spatial_capacity_remaining_overlap_years"] == ""
    assert row_2030["spatial_capacity_demand_comparison_status"].startswith("unavailable_")
    comparison_2030 = [
        finding
        for finding in evidence_2030["findings"]
        if finding.get("dataset") == "capacity_demand_comparison.csv"
    ]
    assert comparison_2030
    assert all(
        finding.get("usable") is False and finding.get("value") is None
        for finding in comparison_2030
    )
    static_capacity_evidence = [
        finding
        for finding in evidence_2030["findings"]
        if finding.get("domain") == "spatial-capacity"
        and finding.get("dataset") == "capacity_summary.csv"
        and finding.get("field") == "gross_new_stock_capacity_dwellings"
    ]
    assert any(finding.get("usable") for finding in static_capacity_evidence)
    scope_2030 = manifest_2030["request"]["scope_coverage"]["spatial-capacity"]
    assert scope_2030["actual_scope"]["demand_comparison_present"] is False
    assert scope_2030["actual_scope"]["demand_comparison_statuses"] == []
    assert scope_2030["actual_scope"]["demand_comparison_effective_horizon"] == 2030
    checks = {
        check["check_id"]: check
        for check in json.loads((result_2030 / "validation.json").read_text())[
            "consistency_checks"
        ]
    }
    comparison_check = checks["spatial_capacity_demand_scenario_horizon_compatibility"]
    assert comparison_check["status"] == "limited"
    assert comparison_check["is_contradiction"] is False
    assert comparison_check["detail"]["effective_horizon"] == 2030
    assert "horizon" in report_2030.lower()


def test_l2_no_housing_demand_selected_composition_keeps_static_capacity(tmp_path):
    runs = make_nine_domain_workspace(tmp_path, horizon_year=2030)
    out = tmp_path / "out-capacity-only"
    checkpoint, _ = composition.run(
        NAME,
        district=ct.DISTRICT,
        domains=["demography", "spatial", "spatial-planning", "spatial-capacity"],
        runs_root=runs,
        out=out,
        to=2030,
        offline=True,
    )
    result = _result(out, checkpoint)
    manifest = json.loads((result / "manifest.json").read_text())
    evidence = json.loads((result / "evidence.json").read_text())
    capacity = manifest["domains"]["spatial-capacity"]["highlights"]
    assert capacity["central"]["gross_new_stock_capacity_dwellings"] == 538.0
    assert capacity["comparison_row_count"] == 0
    assert capacity["comparison_withheld_reason"] == "housing_demand_not_selected"
    comparison_evidence = [
        finding
        for finding in evidence["findings"]
        if finding.get("dataset") == "capacity_demand_comparison.csv"
    ]
    assert comparison_evidence
    assert all(
        finding.get("usable") is False and finding.get("value") is None
        for finding in comparison_evidence
    )
    report = (result / "report.md").read_text(encoding="utf-8")
    assert "nebylo pro tento efektivní horizont" in report or "nebylo" in report


def test_l3_explicit_adapter_inputs_exact_identity_and_file_validation(tmp_path):
    # Equivalent same-content paths and reordered repeatable constraint list match.
    file_a = tmp_path / "a.geojson"
    file_b = tmp_path / "b.geojson"
    file_a.write_text('{"type":"FeatureCollection","features":[]}\n', encoding="utf-8")
    file_b.write_text('{"type":"FeatureCollection","features":[1]}\n', encoding="utf-8")
    copy_a = tmp_path / "copy-of-a.geojson"
    copy_a.write_bytes(file_a.read_bytes())
    requested_ab = composition._normalize_requested_local_inputs(
        None, None, [file_a, file_b]
    )
    reordered = composition._normalize_requested_local_inputs(
        None, None, [file_b, copy_a]
    )
    assert requested_ab == reordered
    sha_a = requested_ab[0]["sha256"]
    sha_b = requested_ab[1]["sha256"]
    entry_a = {"role": "constraint_data", "sha256": sha_a, "suffix": ".geojson"}
    entry_b = {"role": "constraint_data", "sha256": sha_b, "suffix": ".geojson"}
    assert composition._planning_local_inputs_match(
        {"local_inputs": [entry_a, entry_b]},
        {"requested_local_inputs": [entry_a, entry_b]},
    )
    assert composition._planning_local_inputs_match(
        {"local_inputs": [entry_b, entry_a]},
        {"requested_local_inputs": [entry_a, entry_b]},
    )
    assert not composition._planning_local_inputs_match(
        {"local_inputs": [entry_a, entry_b]},
        {"requested_local_inputs": [entry_a]},
    )
    assert not composition._planning_local_inputs_match(
        {"local_inputs": [entry_a]},
        {"requested_local_inputs": [entry_a, entry_b]},
    )
    assert not composition._planning_local_inputs_match(
        {"local_inputs": [entry_a, entry_b]},
        {"requested_local_inputs": [entry_a, entry_a]},
    )
    # Unspecified adapter roles may be reused and are disclosed.
    assert composition._planning_local_inputs_match(
        {
            "local_inputs": [
                {"role": "plan_data", "sha256": "p" * 64, "suffix": ".gpkg"},
                entry_b,
            ]
        },
        {
            "requested_local_inputs": [
                {"role": "plan_data", "sha256": "p" * 64, "suffix": ".gpkg"}
            ]
        },
    )

    for bad in (
        tmp_path / "missing.gpkg",
        tmp_path,
    ):
        with pytest.raises(ValueError):
            composition._normalize_requested_local_inputs(bad, None, None)
        with pytest.raises(ValueError):
            composition._normalize_requested_local_inputs(None, bad, None)
        with pytest.raises(ValueError):
            composition._normalize_requested_local_inputs(None, None, [bad])

    # Readability failure when permissions prevent reading.
    unreadable = tmp_path / "unreadable.json"
    unreadable.write_text("{}\n", encoding="utf-8")
    unreadable.chmod(0)
    try:
        with pytest.raises(ValueError):
            composition._normalize_requested_local_inputs(None, unreadable, None)
    finally:
        unreadable.chmod(0o644)

    # Composition compatibility rejects retained A+B when only A is explicitly
    # requested, and accepts exact A+B; plan_data-only allows unspecified role.
    plan_file = tmp_path / "plan.gpkg"
    regs_file = tmp_path / "regs.json"
    plan_file.write_bytes(b"plan\n")
    regs_file.write_text('{"regulations":[]}\n', encoding="utf-8")
    plan_sha = hashlib.sha256(plan_file.read_bytes()).hexdigest()
    regs_sha = hashlib.sha256(regs_file.read_bytes()).hexdigest()
    local_inputs = [
        {"role": "plan_data", "sha256": plan_sha, "suffix": ".gpkg"},
        {"role": "regulations", "sha256": regs_sha, "suffix": ".json"},
        {
            "role": "constraint_data",
            "sha256": sha_a,
            "suffix": ".geojson",
        },
        {
            "role": "constraint_data",
            "sha256": sha_b,
            "suffix": ".geojson",
        },
    ]
    runs = tmp_path / "runs"
    make_spatial_run(runs / "spatial")
    make_planning_run(runs / "spatial-planning", local_inputs=local_inputs)
    with pytest.raises(ValueError, match="adapter identities differ"):
        composition.run(
            NAME,
            district=ct.DISTRICT,
            domains=["spatial", "spatial-planning"],
            runs_root=runs,
            out=tmp_path / "out-short",
            overrides={
                "spatial": runs / "spatial",
                "spatial-planning": runs / "spatial-planning",
            },
            constraint_data=[file_a],
            offline=True,
        )
    with pytest.raises(ValueError, match="adapter identities differ"):
        composition.run(
            NAME,
            district=ct.DISTRICT,
            domains=["spatial", "spatial-planning"],
            runs_root=runs,
            out=tmp_path / "out-extra",
            overrides={
                "spatial": runs / "spatial",
                "spatial-planning": runs / "spatial-planning",
            },
            constraint_data=[file_a, file_b, file_a],
            offline=True,
        )
    with pytest.raises(ValueError):
        composition.run(
            NAME,
            district=ct.DISTRICT,
            domains=["spatial", "spatial-planning"],
            runs_root=runs,
            out=tmp_path / "out-missing",
            overrides={
                "spatial": runs / "spatial",
                "spatial-planning": runs / "spatial-planning",
            },
            plan_data=tmp_path / "does-not-exist.gpkg",
            offline=True,
        )
    # Exact match with all specified roles succeeds.
    checkpoint, _ = composition.run(
        NAME,
        district=ct.DISTRICT,
        domains=["spatial", "spatial-planning"],
        runs_root=runs,
        out=tmp_path / "out-exact",
        overrides={
            "spatial": runs / "spatial",
            "spatial-planning": runs / "spatial-planning",
        },
        plan_data=plan_file,
        regulations=regs_file,
        constraint_data=[file_b, copy_a],
        offline=True,
    )
    result = _result(tmp_path / "out-exact", checkpoint)
    manifest = json.loads((result / "manifest.json").read_text())
    planning_scope = manifest["request"]["scope_coverage"]["spatial-planning"]
    expected_sorted = sorted(
        local_inputs,
        key=lambda item: (
            item.get("role") or "",
            item.get("sha256") or "",
            item.get("suffix") or "",
        ),
    )
    assert planning_scope["actual_scope"]["local_inputs"] == expected_sorted
    assert planning_scope["actual_scope"]["specified_adapter_roles"] == [
        "constraint_data",
        "plan_data",
        "regulations",
    ]
    # Unspecified roles are reused and disclosed.
    checkpoint, _ = composition.run(
        NAME,
        district=ct.DISTRICT,
        domains=["spatial", "spatial-planning"],
        runs_root=runs,
        out=tmp_path / "out-plan-only",
        overrides={
            "spatial": runs / "spatial",
            "spatial-planning": runs / "spatial-planning",
        },
        plan_data=plan_file,
        offline=True,
    )
    result = _result(tmp_path / "out-plan-only", checkpoint)
    manifest = json.loads((result / "manifest.json").read_text())
    planning_scope = manifest["request"]["scope_coverage"]["spatial-planning"]
    assert planning_scope["actual_scope"]["local_inputs"] == expected_sorted
    assert planning_scope["requested_scope"]["local_inputs"] == [
        {"role": "plan_data", "sha256": plan_sha, "suffix": ".gpkg"}
    ]


def test_planning_scope_reports_adapter_hashes_and_multiplicity(tmp_path):
    constraint_a = {"role": "constraint_data", "sha256": "a" * 64, "suffix": ".geojson"}
    constraint_b = {"role": "constraint_data", "sha256": "b" * 64, "suffix": ".geojson"}
    expected_pdf = {"role": "regulation_review_pdf", "sha256": "e" * 64, "suffix": ".pdf"}
    missing_pdf = dict(expected_pdf, sha256=None)
    plan = {"role": "plan_data", "sha256": "c" * 64, "suffix": ".gpkg"}
    run_dir = tmp_path / "spatial-planning"
    make_planning_run(
        run_dir, local_inputs=[constraint_b, missing_pdf, constraint_a, plan],
    )
    candidate = dependencies.validate_candidate(run_dir)
    scope = composition._evaluate_domain_scope(
        "spatial-planning",
        "requested",
        candidate,
        {},
        {"requested_local_inputs": [expected_pdf, constraint_b, constraint_a, constraint_a]},
        None,
    )

    assert scope["coverage"]["status"] == "limited"
    assert "requested_planning_adapter_identity_differs" in scope["coverage"]["issues"]
    assert scope["actual_scope"]["requested_adapter_mismatches"] == [
        {
            "role": "constraint_data",
            "requested": [
                {"sha256": "a" * 64, "suffix": ".geojson", "count": 2},
                {"sha256": "b" * 64, "suffix": ".geojson", "count": 1},
            ],
            "actual": [
                {"sha256": "a" * 64, "suffix": ".geojson", "count": 1},
                {"sha256": "b" * 64, "suffix": ".geojson", "count": 1},
            ],
        },
        {
            "role": "regulation_review_pdf",
            "requested": [{"sha256": "e" * 64, "suffix": ".pdf", "count": 1}],
            "actual": [{"sha256": "", "suffix": ".pdf", "count": 1}],
        },
    ]


def test_l4_dependency_hard_failures_contract_and_recorded_inventory(tmp_path):
    for kwargs in (
        {"validation_edits": {"hard_failure_checks": ["stock_flow_identity"]}},
        {
            "validation_edits": {
                "consumption_contract": {
                    "authoritative_statuses": ["validated"],
                }
            }
        },
        {
            "validation_edits": {
                "consumption_contract": {"authoritative_statuses": []},
            }
        },
        {"validation_edits": {"consumption_contract": None}},
    ):
        cap_dir = tmp_path / "cap-invalid"
        make_capacity_run(cap_dir, **kwargs)
        with pytest.raises(ValueError):
            dependencies.validate_candidate(cap_dir)
        plan_dir = tmp_path / "plan-invalid"
        make_planning_run(plan_dir, **kwargs)
        with pytest.raises(ValueError):
            dependencies.validate_candidate(plan_dir)

    # Accepted limited contracts and empty accepted plan geometry remain valid.
    valid_cap = tmp_path / "cap-valid"
    make_capacity_run(valid_cap)
    candidate = dependencies.validate_candidate(valid_cap)
    assert candidate["kind"] == "spatial-capacity"
    assert candidate["state"] == "complete_with_limitations"
    valid_plan = tmp_path / "plan-valid-empty"
    make_planning_run(
        valid_plan,
        effective_plan_area_count=0,
        state="complete_with_limitations",
    )
    candidate = dependencies.validate_candidate(valid_plan)
    assert candidate["kind"] == "spatial-planning"
    assert candidate["state"] == "complete_with_limitations"

    # Explicit override with hard failure is rejected, and discovery cannot
    # select it as the required planning dependency.
    runs = tmp_path / "runs"
    make_spatial_run(runs / "spatial")
    bad_planning = runs / "planning-hard-failure"
    make_planning_run(
        bad_planning,
        fingerprint="4" * 64,
        validation_edits={"hard_failure_checks": ["plan_geometry_contract"]},
    )
    with pytest.raises(ValueError):
        composition.run(
            NAME,
            district=ct.DISTRICT,
            domains=["spatial", "spatial-planning"],
            runs_root=runs,
            out=tmp_path / "out-explicit",
            overrides={
                "spatial": runs / "spatial",
                "spatial-planning": bad_planning,
            },
            offline=True,
            execute_missing=False,
        )
    discovery_cp, _ = composition.run(
        NAME,
        district=ct.DISTRICT,
        domains=["spatial", "spatial-planning"],
        runs_root=runs,
        out=tmp_path / "out-discovery",
        offline=True,
        execute_missing=False,
    )
    discovery_result = _result(tmp_path / "out-discovery", discovery_cp)
    discovery_manifest = json.loads(
        (discovery_result / "manifest.json").read_text()
    )
    discovery_execution = json.loads(
        (discovery_result / "execution.json").read_text()
    )
    assert "spatial-planning" not in discovery_manifest["domains"]
    assert discovery_cp["state"] in {"partial_failure", "complete_with_limitations"}
    rejected_text = json.dumps(discovery_execution.get("rejected_candidates", {}))
    assert "hard validation failures" in rejected_text

    # Same fingerprint but differing recorded analytical file inventory is a
    # hard compatibility failure despite matching fingerprints.
    good_runs = tmp_path / "good-runs"
    make_spatial_run(good_runs / "spatial", fingerprint="a" * 64)
    make_planning_run(good_runs / "spatial-planning", fingerprint="b" * 64)
    capacity_inventory_bad = good_runs / "capacity-inventory-bad"
    make_capacity_run(
        capacity_inventory_bad,
        fingerprint="c" * 64,
        spatial_fp="a" * 64,
        planning_fp="b" * 64,
        parameter_edits={
            "dependencies": {
                "spatial_8a": {
                    "analytical_fingerprint": "a" * 64,
                    "contract_version": "1.2.0",
                    "state": "complete_with_limitations",
                    "analytical_files": {
                        "territorial_structure.csv": "0" * 64,
                    },
                },
                "spatial_planning": {
                    "analytical_fingerprint": "b" * 64,
                    "analytical_contract_version": "1.1.0",
                    "contract_version": "1.1.0",
                    "as_of": "2026-12-15",
                    "upstream_spatial_fingerprint": "a" * 64,
                    "state": "complete_with_limitations",
                },
            }
        },
    )
    with pytest.raises(ValueError, match="analytical file inventory differs"):
        composition.run(
            NAME,
            district=ct.DISTRICT,
            domains=["spatial", "spatial-planning", "spatial-capacity"],
            runs_root=good_runs,
            out=tmp_path / "out-inventory",
            overrides={
                "spatial": good_runs / "spatial",
                "spatial-planning": good_runs / "spatial-planning",
                "spatial-capacity": capacity_inventory_bad,
            },
            offline=True,
        )


def test_assemble_evidence_planning_summary_row_key_gates_constraint_overlap(tmp_path):
    def produced(summary_status, *, with_preceding):
        result_dir = tmp_path / f"planning-{summary_status}-{with_preceding}"
        result_dir.mkdir(parents=True)
        (result_dir / "planning_summary.csv").write_text(
            "municipality_code,status,plan_document_count,"
            "effective_plan_area_count,effective_plan_combined_constraint_area_m2\n"
            f"{CODE},{summary_status},3,5,123.0\n",
            encoding="utf-8",
        )
        findings = [
            {
                "id": "PLAN-REGISTRY-COUNT",
                "kind": "plan_registry_summary",
                "field": "plan_document_count",
                "dataset": "plan_documents.csv",
                "row_key": "municipality",
                "value": 3.0,
                "status": "validated",
            },
            {
                "id": "PRECEDING-AREA-FINDING",
                "kind": "development_area_inventory",
                "field": "gross_area_m2",
                "dataset": "development_area_inventory.csv",
                "row_key": "area-1",
                "value": 42.0,
                "status": "validated_with_limitations",
            },
        ] if with_preceding else []
        findings.append(
            {
                "id": "CONSTRAINT-OVERLAP-DIAGNOSTIC",
                "kind": "constraint_overlap",
                "field": "effective_plan_combined_constraint_area_m2",
                "dataset": "planning_summary.csv",
                "row_key": "municipality",
                "value": 123.0,
                "unit": "m2",
                "status": "validated_with_limitations",
            }
        )
        candidate = {
            "kind": "spatial-planning",
            "result_dir": result_dir,
            "validation_status": "complete_with_limitations",
            "state": "complete_with_limitations",
            "fingerprint": "b" * 64,
            "evidence": {"findings": findings},
        }
        line = {
            "spatial-planning": {
                "complete_source_dependency_chain": [],
                "dependency_reference_ids": [],
                "embedded_dependency_references": [],
            }
        }
        assembled, _unresolved, _duplicates, _counts = composition._assemble_evidence(
            {"spatial-planning": candidate},
            {},
            {},
            {},
            line,
        )
        return {finding["original_id"]: finding for finding in assembled}

    # Rejected planning summary status clears the diagnostic regardless of
    # whether preceding findings are present or what row_key they carry.
    for with_preceding in (False, True):
        rejected = produced("rejected", with_preceding=with_preceding)
        diagnostic = rejected["CONSTRAINT-OVERLAP-DIAGNOSTIC"]
        assert diagnostic["usable"] is False
        assert diagnostic["consumption_status"] == "rejected"
        assert diagnostic["value"] is None
        assert diagnostic["source_row_status_gate"]["source_row_status"] == "rejected"
        if with_preceding:
            assert rejected["PRECEDING-AREA-FINDING"]["value"] == 42.0
            assert rejected["PRECEDING-AREA-FINDING"]["usable"] is True

    # Accepted planning summary status leaves accepted values unchanged.
    accepted = produced("validated_with_limitations", with_preceding=True)
    diagnostic = accepted["CONSTRAINT-OVERLAP-DIAGNOSTIC"]
    assert diagnostic["usable"] is True
    assert diagnostic["consumption_status"] == "limited"
    assert diagnostic["status"] == "validated_with_limitations"
    assert diagnostic["value"] == 123.0
    assert "source_row_status_gate" not in diagnostic
    assert accepted["PRECEDING-AREA-FINDING"]["value"] == 42.0
    assert accepted["PRECEDING-AREA-FINDING"]["usable"] is True
    assert accepted["PLAN-REGISTRY-COUNT"]["value"] == 3.0
    assert accepted["PLAN-REGISTRY-COUNT"]["usable"] is True


# ---------------------------------------------------------------------------
# Services domain
# ---------------------------------------------------------------------------


def _services_workspace(tmp_path, **services_kwargs):
    runs = tmp_path / "runs"
    make_spatial_run(runs / "spatial")
    make_services_run(runs / "services", spatial_run=runs / "spatial", **services_kwargs)
    return runs


def test_services_composition_selects_run_and_namespaces_evidence(tmp_path):
    assert dependencies.dependency_closure(("services",)) == ("spatial", "services")
    runs = _services_workspace(tmp_path)
    out = tmp_path / "out"
    checkpoint, _ = composition.run(
        NAME, district=ct.DISTRICT, domains="services", runs_root=runs, out=out, offline=True
    )
    result = _result(out, checkpoint)
    manifest = json.loads((result / "manifest.json").read_text())
    evidence = json.loads((result / "evidence.json").read_text())
    assert checkpoint["state"] == "complete_with_limitations"
    assert set(manifest["domains"]) == {"services", "spatial"}
    assert manifest["failed_domains"] == {}
    findings = {f["original_id"]: f for f in evidence["findings"] if f["domain"] == "services"}
    distance = findings[f"SERVICES-DISTANCE-{CODE}01-PHARMACY"]
    assert distance["id"] == f"services:SERVICES-DISTANCE-{CODE}01-PHARMACY"
    assert distance["consumption_status"] == "limited" and distance["usable"] is True
    count = findings[f"SERVICES-COUNT-MUNICIPALITY-{CODE}-PHARMACY"]
    assert count["consumption_status"] == "validated"
    summary = {row["domain"]: row for row in _read_csv(result / "domain_summary.csv")}
    assert summary["services"]["horizon_start"] == "2026-11-30"
    assert summary["services"]["horizon_end"] == "2026-12-20"
    assert json.loads(summary["services"]["dependency_fingerprints"]) == {"spatial": "a" * 64}
    highlight = manifest["domains"]["services"]["highlights"]
    distances = {row["municipality_part_code"]: row for row in highlight["accessibility"]}
    gated = distances[f"{CODE}01"]
    assert gated["distance_m"] == 850.0
    assert gated["metric_status"]["distance_m"]["evidence_id"] == distance["id"]
    assert gated["metric_status"]["distance_m"]["consumption_status"] == "limited"
    missing = distances[f"{CODE}02"]
    assert missing["distance_m"] is None
    assert missing["metric_status"]["distance_m"]["usable"] is False
    count = highlight["counts"][0]
    assert count["registered_places"] == 2.0
    assert count["metric_status"]["registered_places"]["usable"] is True


def test_services_bound_to_another_spatial_run_is_rejected(tmp_path):
    runs = _services_workspace(tmp_path)
    # Replace the spatial run after the services run recorded its identity.
    shutil.rmtree(runs / "spatial")
    make_spatial_run(runs / "spatial", fingerprint="c" * 64)
    out = tmp_path / "out"
    checkpoint, _ = composition.run(
        NAME,
        district=ct.DISTRICT,
        domains="spatial,services",
        runs_root=runs,
        out=out,
        offline=True,
    )
    manifest = json.loads((_result(out, checkpoint) / "manifest.json").read_text())
    assert checkpoint["state"] == "partial_failure"
    assert "spatial" in manifest["domains"]
    assert manifest["failed_domains"]["services"]["code"] == "no_compatible_run"


def test_tampered_services_run_is_not_consumed(tmp_path):
    runs = _services_workspace(tmp_path)
    result_dir = next((runs / "services" / "results").iterdir())
    (result_dir / "service_accessibility.csv").write_text("tampered", encoding="utf-8")
    with pytest.raises(ValueError):
        dependencies.validate_candidate(runs / "services")
    out = tmp_path / "out"
    checkpoint, _ = composition.run(
        NAME, district=ct.DISTRICT, domains="services", runs_root=runs, out=out, offline=True
    )
    manifest = json.loads((_result(out, checkpoint) / "manifest.json").read_text())
    assert "services" not in manifest["domains"]
    assert "services" in manifest["failed_domains"]


def test_services_run_with_unknown_contract_is_rejected(tmp_path):
    runs = _services_workspace(tmp_path, contract_version="2.0.0")
    with pytest.raises(ValueError, match="contract version"):
        dependencies.validate_candidate(runs / "services")


def test_services_terminal_gate_clears_dependent_fields():
    rows = [
        {
            "municipality_part_code": "1001",
            "service_type": "pharmacy",
            "distance_m": 850.0,
            "nearest_in_municipality": "true",
            "nearest_service_id": "pharmacy:1",
            "services_within_part": 3,
            "status": "validated_with_limitations",
        }
    ]
    dependent = ("nearest_in_municipality", "nearest_service_id", "services_within_part")
    gated = evidence_policy.gate_rows(
        {"terminal": True, "findings": {}},
        rows,
        dataset="service_accessibility.csv",
        field="distance_m",
        row_key=lambda row: f"municipality_part:{row['municipality_part_code']}:pharmacy",
        dependent_fields=dependent,
    )
    row = gated[0]
    assert row["distance_m"] is None
    assert row["metric_status"]["distance_m"]["usable"] is False
    assert all(row[name] is None for name in dependent)


def test_compose_cli_forwards_services_run_and_cache(tmp_path, monkeypatch):
    captured = {}

    def fake_compose(query, **kwargs):
        captured.update(kwargs)
        return {"state": "complete", "fingerprint": "a" * 64}, False

    monkeypatch.setattr(composition, "run", fake_compose)
    assert (
        cli.main(
            [
                "compose",
                NAME,
                "--domains",
                "spatial,services",
                "--domain",
                "demography",
                "--services-run",
                str(tmp_path / "services"),
                "--services-cache",
                str(tmp_path / "cache"),
            ]
        )
        == 0
    )
    assert captured["overrides"]["services"] == tmp_path / "services"
    assert captured["services_cache"] == tmp_path / "cache"
    assert dependencies.normalize_domains(captured["domains"]) == (
        "demography",
        "spatial",
        "services",
    )


def test_transport_run_from_another_commuting_run_is_not_reused():
    from municipal_framework import composition

    options = {"closure": ["commuting", "transport"]}
    candidate = {"kind": "transport", "upstream_commuting_fingerprint": "A"}
    mismatch = composition._compatibility(
        "transport", candidate, {"commuting": {"fingerprint": "B"}}, options, None
    )
    assert any("commuting run" in reason for reason in mismatch)
    assert not composition._compatibility(
        "transport", candidate, {"commuting": {"fingerprint": "A"}}, options, None
    )
    # Requested destinations do not depend on commuting at all.
    assert not composition._compatibility(
        "transport",
        {"kind": "transport", "upstream_commuting_fingerprint": None},
        {"commuting": {"fingerprint": "B"}},
        options,
        None,
    )
