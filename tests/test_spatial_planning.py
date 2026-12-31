# ruff: noqa: E501
import csv
import hashlib
import json
from datetime import date
from pathlib import Path

import geopandas as gpd
import pytest
import shapely
from shapely.geometry import Point, box

from municipal_framework import spatial_planning
from municipal_framework.cz import spatial_planning_sources as planning_sources
from municipal_framework.run_store import artifact_fingerprint

OFFSET_X = -570000.0
OFFSET_Y = -1110000.0
CODE = "503444"
NAME = "Litovel"


def _box(x1, y1, x2, y2):
    return box(OFFSET_X + x1, OFFSET_Y + y1, OFFSET_X + x2, OFFSET_Y + y2)


def _point(x, y):
    return Point(OFFSET_X + x, OFFSET_Y + y)


def _write_csv(path, rows, fields):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def _build_spatial_run(
    root,
    *,
    contract_version="1.2.0",
    building_mapped=2,
    building_missing=0,
    include_footprints=True,
    land_category_partial=False,
):
    run = Path(root) / "spatial"
    destination = run / "results" / "upstream"
    destination.mkdir(parents=True, exist_ok=True)
    boundary = gpd.GeoDataFrame(
        [{"municipality_code": CODE, "municipality_name": NAME, "geometry": _box(0, 0, 1000, 1000)}],
        geometry="geometry",
        crs="EPSG:5514",
    )
    boundary.to_parquet(destination / "municipality_boundary.parquet", index=False)
    parcels = gpd.GeoDataFrame(
        [
            {
                "municipality_code": CODE,
                "cadastral_code": "600001",
                "parcel_id": "P1",
                "land_category_code": "2",
                "category_status": "observed",
                "declared_area_m2": 500000.0,
                "geometry_area_m2": 500000.0,
                "reference_date": "2026-01-15",
                "status": "validated",
                "geometry": _box(0, 0, 500, 1000),
            },
            {
                "municipality_code": CODE,
                "cadastral_code": "600001",
                "parcel_id": "P2",
                "land_category_code": "10",
                "category_status": "observed",
                "declared_area_m2": 500000.0,
                "geometry_area_m2": 500000.0,
                "reference_date": "2026-01-15",
                "status": "validated",
                "geometry": _box(500, 0, 1000, 1000),
            },
        ],
        geometry="geometry",
        crs="EPSG:5514",
    )
    parcels.to_parquet(destination / "parcels.parquet", index=False)
    points = gpd.GeoDataFrame(
        [
            {
                "municipality_code": CODE,
                "building_id": "B1",
                "building_part_code": "0",
                "residential_type": "family",
                "building_use": "bydlení",
                "dwelling_count": 1.0,
                "registered_footprint_area_m2": 2000.0,
                "reference_date": "2026-01-15",
                "status": "validated",
                "geometry": _point(100, 500),
            },
            {
                "municipality_code": CODE,
                "building_id": "B2",
                "building_part_code": "0",
                "residential_type": "family",
                "building_use": "bydlení",
                "dwelling_count": 1.0,
                "registered_footprint_area_m2": 2000.0,
                "reference_date": "2026-01-15",
                "status": "validated",
                "geometry": _point(650, 500),
            },
        ],
        geometry="geometry",
        crs="EPSG:5514",
    )
    points.to_parquet(destination / "building_points.parquet", index=False)
    footprints = gpd.GeoDataFrame(
        [
            {
                "municipality_code": CODE,
                "building_id": "B1",
                "building_part_code": "0",
                "residential_type": "family",
                "building_use": "bydlení",
                "registered_footprint_area_m2": 2000.0,
                "reference_date": "2026-01-15",
                "status": "validated",
                "geometry": _box(90, 450, 110, 550),
            },
            {
                "municipality_code": CODE,
                "building_id": "B2",
                "building_part_code": "0",
                "residential_type": "family",
                "building_use": "bydlení",
                "registered_footprint_area_m2": 2000.0,
                "reference_date": "2026-01-15",
                "status": "validated",
                "geometry": _box(640, 450, 660, 550),
            },
        ],
        geometry="geometry",
        crs="EPSG:5514",
    )
    if include_footprints:
        footprints.to_parquet(destination / "building_footprints.parquet", index=False)
    else:
        footprints.iloc[0:0].to_parquet(
            destination / "building_footprints.parquet", index=False
        )
    fields_csv = ["municipality_code", "geography_level", "status", "inventory_status",
                  "geometry_parcel_count", "attribute_parcel_count", "reference_date"]
    _write_csv(
        destination / "parcel_statistics.csv",
        [
            {
                "municipality_code": CODE,
                "geography_level": "municipality",
                "status": "validated",
                "inventory_status": "complete",
                "geometry_parcel_count": 2,
                "attribute_parcel_count": 2,
                "reference_date": "",
            }
        ],
        fields_csv,
    )
    _write_csv(
        destination / "land_categories.csv",
        [
            {
                "municipality_code": CODE,
                "geography_level": "municipality",
                "status": "validated",
                "inventory_status": "complete",
                "category_code": code,
                "category_status": "invalid_category"
                if land_category_partial
                else "observed",
                "registered_area_missing_count": 1
                if land_category_partial
                else 0,
                "registered_denominator_status": "partial"
                if land_category_partial
                else "complete",
                "geometry_denominator_status": "partial"
                if land_category_partial
                else "complete",
                "registered_area_m2": 500000.0,
                "geometry_area_m2": 500000.0,
            }
            for code in ("2", "10")
        ],
        fields_csv
        + [
            "category_code",
            "category_status",
            "registered_area_missing_count",
            "registered_denominator_status",
            "geometry_denominator_status",
            "registered_area_m2",
            "geometry_area_m2",
        ],
    )
    _write_csv(
        destination / "registered_building_statistics.csv",
        [
            {
                "municipality_code": CODE,
                "geography_level": "municipality",
                "residential_type": "all",
                "building_count": 2,
                "mapped_footprint_count": building_mapped,
                "mapped_footprint_missing_count": building_missing,
                "status": "validated",
            }
        ],
        [
            "municipality_code",
            "geography_level",
            "residential_type",
            "building_count",
            "mapped_footprint_count",
            "mapped_footprint_missing_count",
            "status",
        ],
    )
    _write_csv(
        destination / "territorial_structure.csv",
        [
            {
                "municipality_code": CODE,
                "geography_level": "municipality",
                "source_reference_dates": "ruian=2026-01-15",
                "temporal_compatibility": "same_reference_date",
                "status": "validated",
            }
        ],
        [
            "municipality_code",
            "geography_level",
            "source_reference_dates",
            "temporal_compatibility",
            "status",
        ],
    )
    parameters = {
        "municipality": {
            "code": CODE,
            "name": NAME,
            "district": "Olomouc",
            "orp_name": "LITOVEL",
        },
        "requested_snapshot": None,
        "settings": {},
    }
    identity = hashlib.sha256(b"upstream-spatial-fixture").hexdigest()
    (destination / "parameters.json").write_text(
        json.dumps(parameters, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (destination / "validation.json").write_text(
        json.dumps({"status": "complete", "issues": [], "limitations": []}) + "\n",
        encoding="utf-8",
    )
    (destination / "sources.json").write_text(
        json.dumps({"verified_objects": {}, "rejected_or_unavailable": {}}) + "\n",
        encoding="utf-8",
    )
    (destination / "geospatial_contract.json").write_text(
        json.dumps(
            {
                "contract_version": contract_version,
                "analytical_contract_version": contract_version,
                "municipality": parameters["municipality"],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    (destination / "run_identity.json").write_text(
        json.dumps(
            {
                "analytical_fingerprint": identity,
                "municipality": parameters["municipality"],
                "parameters": parameters,
                "contract": {
                    "analytical_contract_version": contract_version,
                    "spatial_output_contract_version": contract_version,
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )
    (destination / "execution.json").write_text(
        json.dumps({"analytical_fingerprint": identity, "status": "complete"}) + "\n",
        encoding="utf-8",
    )
    analytical = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(destination.iterdir())
        if path.name != "execution.json"
    }
    files = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(destination.iterdir())
    }
    checkpoint = {
        "state": "complete",
        "fingerprint": identity,
        "validation_status": "complete",
        "analytical_fingerprint": identity,
        "artifact_fingerprint": artifact_fingerprint(files),
        "result_directory": "results/upstream",
        "analytical_files": analytical,
        "execution_metadata_file": "execution.json",
        "files": files,
    }
    (run / "checkpoint.json").write_text(
        json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return run


def _write_plan_files(root):
    root = Path(root)
    frame = gpd.GeoDataFrame(
        [
            {
                "plan_id": "P1",
                "plan_name": "Územní plán Test",
                "plan_status": "effective",
                "effective_date": "2024-01-01",
                "area_id": "A1",
                "area_name": "Rozvojová plocha A1",
                "area_type": "development",
                "functional_use": "housing",
                "residential_eligible": "conditional",
                "source_url": "https://example.test/plan",
                "source_reference": "plan-document-1",
                "geometry": _box(0, 0, 600, 1000),
            },
            {
                "plan_id": "P1",
                "plan_name": "Územní plán Test",
                "plan_status": "effective",
                "effective_date": "2024-01-01",
                "area_id": "A2",
                "area_name": "Přestavbová plocha A2",
                "area_type": "redevelopment",
                "functional_use": "mixed",
                "source_url": "https://example.test/plan",
                "source_reference": "plan-document-1",
                "geometry": _box(500, 0, 700, 1000),
            },
            {
                "plan_id": "P0",
                "plan_name": "Územní plán Test nahrazený",
                "plan_status": "superseded",
                "effective_date": "2010-01-01",
                "area_id": "A0",
                "area_name": "Překonaná plocha",
                "area_type": "stabilized",
                "functional_use": "housing",
                "geometry": _box(0, 0, 1000, 1000),
            },
            {
                "plan_id": "P2",
                "plan_name": "Územní plán Test návrh",
                "plan_status": "draft",
                "effective_date": "2027-01-01",
                "area_id": "A3",
                "area_name": "Návrhová plocha",
                "area_type": "development",
                "functional_use": "housing",
                "geometry": _box(0, 0, 500, 1000),
            },
        ],
        geometry="geometry",
        crs="EPSG:5514",
    )
    plan_path = root / "plan.gpkg"
    frame.to_file(plan_path, driver="GPKG", layer="development_areas")
    regulations = [
        {
            "plan_id": "P1",
            "area_id": "A1",
            "regulation_id": "R1",
            "regulation_text": "Přípustné podmíněně pro bydlení.",
            "regulation_reference": "text planu str. 12",
            "page_reference": "12",
            "residential_eligible": "conditional",
            "effective_date": "2024-01-01",
        }
    ]
    regulations_path = root / "regulations.json"
    regulations_path.write_text(
        json.dumps(regulations, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    constraints = gpd.GeoDataFrame(
        [
            {
                "constraint_id": "F1",
                "constraint_family": "flood",
                "constraint_layer_id": "local_flood_q100",
                "constraint_layer_name": "Lokální záplavové území",
                "legal_status": "legally_binding",
                "legal_basis": "vodní zákon",
                "coverage_semantics": "local_adapter_verified_complete_layer",
                "coverage_scope": "complete test municipality flood layer",
                "source_reference": "local-flood-source",
                "source_reference_date": "2026-01-15",
                "geometry": _box(0, 0, 700, 1000),
            },
            {
                "constraint_id": "N1",
                "constraint_family": "nature",
                "constraint_layer_id": "local_nature_protection",
                "constraint_layer_name": "Lokální ochrana přírody",
                "legal_status": "legally_binding",
                "legal_basis": "zákon o ochraně přírody",
                "coverage_semantics": "local_adapter_verified_complete_layer",
                "coverage_scope": "complete test municipality nature layer",
                "source_reference": "local-nature-source",
                "source_reference_date": "2026-01-15",
                "geometry": _box(300, 0, 1000, 1000),
            },
        ],
        geometry="geometry",
        crs="EPSG:5514",
    )
    constraints_path = root / "constraints.geojson"
    constraints.to_file(constraints_path, driver="GeoJSON")
    return plan_path, regulations_path, constraints_path


def _mock_sources(monkeypatch, *, failure_kind="flood_active_zone"):
    def fake_ngup(code, name, cache, **kwargs):
        return {
            "status": "available",
            "failure": None,
            "documents": [],
            "records": [],
            "analytical": {
                "source_id": "ngup_document_search",
                "provider": "NGÚP",
                "family": "plan_metadata",
                "url": planning_sources.NGUP_DOCUMENTS_URL,
                "reference_date_status": "registry_listing_retrieved_date_not_document_date",
                "crs": "not_applicable",
                "license": "public",
                "license_url": "https://example.test/license",
                "limitations": "mock NGÚP",
                "status": "available",
                "sha256": hashlib.sha256(b"ngup").hexdigest(),
                "version": "mock",
            },
        }

    def fake_arcgis(kind, code, bbox, cache, **kwargs):
        if kind == "nature_natura_po":
            return {
                "kind": kind,
                "status": "available",
                "failure": None,
                "features": [],
                "metadata": {
                    "currentVersion": 11,
                    "layer_type": "Feature Layer",
                    "fields": [],
                    "maxRecordCount": 1000,
                    "name": planning_sources.source_spec(kind)["service_layer_name"],
                },
                "records": [],
                "analytical": {
                    "source_id": kind,
                    "provider": planning_sources.source_spec(kind)["provider"],
                    "family": planning_sources.source_spec(kind)["family"],
                    "url": planning_sources.source_spec(kind)["query_url"],
                    "metadata_url": None,
                    "dataset_reference_date": "2026-01-15",
                    "reference_date_status": "official_service_snapshot_date_recorded",
                    "version": "mock",
                    "crs": "EPSG:5514",
                    "license": planning_sources.source_spec(kind)["license"],
                    "license_url": planning_sources.source_spec(kind)["license_url"],
                    "limitations": planning_sources.source_spec(kind)["limitations"],
                    "legal_status": planning_sources.source_spec(kind)["legal_status"],
                    "legal_basis": planning_sources.source_spec(kind)["legal_basis"],
                    "coverage_semantics": planning_sources.source_spec(kind)["coverage_semantics"],
                    "coverage_scope": planning_sources.source_spec(kind)["coverage_scope"],
                    "status": "available",
                    "sha256": hashlib.sha256(b"empty").hexdigest(),
                    "raw_feature_count": 0,
                },
            }
        failure = {
            "reason_class": "source_invalid"
            if kind == failure_kind
            else "download_failed",
            "message": f"mock failure {kind}",
        }
        return {
            "kind": kind,
            "status": "unavailable",
            "failure": failure,
            "features": [],
            "metadata": None,
            "records": [],
            "analytical": {
                "source_id": kind,
                "provider": planning_sources.source_spec(kind)["provider"],
                "family": planning_sources.source_spec(kind)["family"],
                "url": planning_sources.source_spec(kind)["query_url"],
                "dataset_reference_date": None,
                "reference_date_status": "service_metadata_undated",
                "crs": "EPSG:5514",
                "license": planning_sources.source_spec(kind)["license"],
                "license_url": planning_sources.source_spec(kind)["license_url"],
                "limitations": planning_sources.source_spec(kind)["limitations"],
                "legal_status": planning_sources.source_spec(kind)["legal_status"],
                "legal_basis": planning_sources.source_spec(kind)["legal_basis"],
                "coverage_semantics": planning_sources.source_spec(kind)["coverage_semantics"],
                "coverage_scope": planning_sources.source_spec(kind)["coverage_scope"],
                "status": "unavailable",
                "failure_class": failure["reason_class"],
                "sha256": None,
                "raw_feature_count": None,
            },
        }

    monkeypatch.setattr(planning_sources, "discover_ngup", fake_ngup)
    monkeypatch.setattr(planning_sources, "acquire_arcgis_layer", fake_arcgis)


def _read_csv(path):
    with Path(path).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def _run_planning(tmp_path, monkeypatch, *, variant="clean", **upstream_options):
    spatial_run = _build_spatial_run(tmp_path, **upstream_options)
    plan_path, regulations_path, constraints_path = _write_plan_files(tmp_path)
    if variant == "duplicates":
        plan = gpd.read_file(plan_path)
        duplicate = plan.copy()
        duplicate["area_id"] = "A1"
        duplicate["geometry"] = [_box(700, 0, 800, 1000)] * len(plan)
        plan = gpd.GeoDataFrame(
            list(plan.to_dict("records")) + list(duplicate.to_dict("records"))[:1],
            geometry="geometry",
            crs="EPSG:5514",
        )
        plan_path = tmp_path / "plan_dup.gpkg"
        plan.to_file(plan_path, driver="GPKG", layer="development_areas")
        constraints = gpd.read_file(constraints_path)
        dup = constraints.iloc[[0]].copy()
        dup["geometry"] = [_box(700, 0, 900, 1000)]
        constraints = gpd.GeoDataFrame(
            list(constraints.to_dict("records")) + list(dup.to_dict("records")),
            geometry="geometry",
            crs="EPSG:5514",
        )
        constraints_path = tmp_path / "constraints_dup.geojson"
        constraints.to_file(constraints_path, driver="GeoJSON")
    _mock_sources(monkeypatch)
    return spatial_planning.run(
        NAME,
        as_of="2026-12-15",
        spatial_run=spatial_run,
        out=tmp_path / "planning",
        cache=tmp_path / "cache",
        plan_data=plan_path,
        regulations=regulations_path,
        constraint_data=[constraints_path],
        offline=True,
    )


def test_local_plan_constraints_intersections_and_dissolved_coverage(tmp_path, monkeypatch):
    checkpoint, reused = _run_planning(tmp_path, monkeypatch)
    assert reused is False
    assert checkpoint["state"] == "complete_with_limitations"
    destination = tmp_path / "planning" / checkpoint["result_directory"]
    plans = _read_csv(destination / "plan_documents.csv")
    statuses = {row["plan_id"]: row["plan_status"] for row in plans}
    assert statuses["P1"] == "effective"
    assert statuses["P0"] == "superseded"
    assert statuses["P2"] == "draft"
    inventory = _read_csv(destination / "development_area_inventory.csv")
    by_area = {row["area_id"]: row for row in inventory}
    assert by_area["A1"]["analysis_included"] == "True"
    assert by_area["A2"]["analysis_included"] == "True"
    assert by_area["A0"]["analysis_included"] == "False"
    assert by_area["A3"]["analysis_included"] == "False"
    assert float(by_area["A1"]["gross_area_m2"]) == pytest.approx(600_000.0)
    assert float(by_area["A2"]["gross_area_m2"]) == pytest.approx(200_000.0)
    assert by_area["A1"]["regulation_status"] == "present"
    assert by_area["A1"]["residential_eligible"] == "conditional"
    assert by_area["A2"]["regulation_status"] == "missing"
    assert by_area["A2"]["residential_eligible"] == "unknown"
    assert float(by_area["A1"]["parcel_intersection_area_m2"]) == pytest.approx(600_000.0)
    assert int(by_area["A1"]["intersecting_parcel_count"]) == 2
    assert int(by_area["A1"]["forest_parcel_count"]) == 1
    assert float(by_area["A1"]["forest_parcel_intersection_area_m2"]) == pytest.approx(100_000.0)
    assert float(by_area["A1"]["occupied_footprint_area_m2"]) == pytest.approx(2_000.0)
    assert int(by_area["A1"]["occupied_footprint_building_count"]) == 1
    assert float(by_area["A2"]["occupied_footprint_area_m2"]) == pytest.approx(2_000.0)
    # Overlapping local flood/nature layers are dissolved, not added twice.
    assert float(by_area["A1"]["combined_constraint_area_m2"]) == pytest.approx(600_000.0)
    # Individual layer sum includes the derived phase 8A forest-land overlay as well;
    # overlapping flood/nature/forest geometries are removed in the dissolved union.
    assert float(by_area["A1"]["constraint_individual_intersection_sum_m2"]) == pytest.approx(
        1_000_000.0
    )
    assert float(by_area["A1"]["constraint_overlap_double_count_m2"]) == pytest.approx(400_000.0)
    assert float(by_area["A1"]["overlap_with_other_effective_plan_areas_m2"]) == pytest.approx(
        100_000.0
    )
    parcel_rows = _read_csv(destination / "plan_parcel_intersections.csv")
    assert {(row["area_id"], row["parcel_id"]) for row in parcel_rows} == {
        ("A1", "P1"),
        ("A1", "P2"),
        ("A2", "P2"),
    }
    building_rows = _read_csv(destination / "plan_building_intersections.csv")
    assert {(row["area_id"], row["building_id"]) for row in building_rows} == {
        ("A1", "B1"),
        ("A2", "B2"),
    }
    intersections = _read_csv(destination / "constraint_intersections.csv")
    flood_a1 = next(
        row
        for row in intersections
        if row["area_id"] == "A1" and row["constraint_layer_id"] == "local_flood_q100"
    )
    nature_a1 = next(
        row
        for row in intersections
        if row["area_id"] == "A1" and row["constraint_layer_id"] == "local_nature_protection"
    )
    assert float(flood_a1["intersection_area_m2"]) == pytest.approx(600_000.0)
    assert float(nature_a1["intersection_area_m2"]) == pytest.approx(300_000.0)
    # Failed official sources stay null/unavailable, not zero.
    failed = next(
        row
        for row in intersections
        if row["area_id"] == "A1" and row["constraint_source_id"] == "flood_active_zone"
    )
    assert failed["intersection_area_m2"] == ""
    assert failed["comparison_status"] == "constraint_source_unavailable"
    assert failed["status"] == "unavailable"
    # Successful empty complete source is explicit verified absence with zero.
    absent = next(
        row
        for row in intersections
        if row["area_id"] == "A1" and row["constraint_source_id"] == "nature_natura_po"
    )
    assert float(absent["intersection_area_m2"]) == 0.0
    assert absent["comparison_status"] == "verified_absent_in_source"
    coverage = _read_csv(destination / "constraint_coverage.csv")
    by_layer = {(row["constraint_source_id"], row["constraint_layer_id"]): row for row in coverage}
    local_cover = [row for row in coverage if row["constraint_layer_id"] == "local_flood_q100"]
    assert local_cover and local_cover[0]["coverage_status"] == "available_with_overlap"
    assert by_layer[("nature_natura_po", "nature_natura_po")]["coverage_status"] == "verified_absent"
    assert by_layer[("flood_active_zone", "flood_active_zone")]["coverage_status"] == "unavailable"
    # Geospatial outputs: metric Parquet EPSG:5514, web GeoJSON EPSG:4326.
    plan_layer = gpd.read_parquet(destination / "development_areas.parquet")
    assert plan_layer.crs.to_epsg() == 5514
    assert len(plan_layer) == 4
    constraint_layer = gpd.read_parquet(destination / "constraint_layers.parquet")
    assert constraint_layer.crs.to_epsg() == 5514
    assert set(constraint_layer["constraint_layer_id"]) == {
        "local_flood_q100",
        "local_nature_protection",
        "forest_land",
    }
    geojson = json.loads((destination / "development_areas.geojson").read_text(encoding="utf-8"))
    assert geojson["type"] == "FeatureCollection"
    first = geojson["features"][0]
    coord = first["geometry"]["coordinates"]
    def first_coord(value):
        return value if isinstance(value[0], (int, float)) else first_coord(value[0])
    lon, lat = first_coord(coord)
    assert 12 < lon < 19 and 47 < lat < 52
    summary = _read_csv(destination / "planning_summary.csv")[0]
    assert int(summary["effective_plan_area_count"]) == 2
    assert float(summary["effective_plan_overlap_area_m2"]) == pytest.approx(100_000.0)
    assert float(summary["effective_plan_dissolved_area_m2"]) == pytest.approx(700_000.0)
    checks = _read_csv(destination / "planning_validation.csv")
    assert any(
        row["check"] == "constraint_overlap_dissolution" and row["status"] == "passed"
        for row in checks
    )
    assert any(
        row["check"] == "constraint_unavailable_vs_absence" and row["status"] == "passed"
        for row in checks
    )
    validation = json.loads((destination / "validation.json").read_text(encoding="utf-8"))
    assert validation["status"] == "complete_with_limitations"
    evidence = json.loads((destination / "evidence.json").read_text(encoding="utf-8"))
    ids = [item["id"] for item in evidence["findings"]]
    assert len(ids) == len(set(ids))
    assert any(
        item["unit"] == "m2"
        and item["status"] == "unavailable"
        and item["value"] is None
        for item in evidence["findings"]
    )
    # Reuse is detected for identical analytical inputs; execution metadata may refresh.
    checkpoint2, reused2 = spatial_planning.run(
        NAME,
        as_of="2026-12-15",
        spatial_run=tmp_path / "spatial",
        out=tmp_path / "planning",
        cache=tmp_path / "cache",
        plan_data=tmp_path / "plan.gpkg",
        regulations=tmp_path / "regulations.json",
        constraint_data=[tmp_path / "constraints.geojson"],
        offline=True,
    )
    assert reused2 is True
    assert checkpoint2["analytical_fingerprint"] == checkpoint["analytical_fingerprint"]
    # A fresh offline run in another workspace has identical analytical files and
    # fingerprint while execution metadata may differ.
    checkpoint3, reused3 = spatial_planning.run(
        NAME,
        as_of="2026-12-15",
        spatial_run=tmp_path / "spatial",
        out=tmp_path / "planning-fresh",
        cache=tmp_path / "cache",
        plan_data=tmp_path / "plan.gpkg",
        regulations=tmp_path / "regulations.json",
        constraint_data=[tmp_path / "constraints.geojson"],
        offline=True,
    )
    assert reused3 is False
    assert checkpoint3["analytical_fingerprint"] == checkpoint["analytical_fingerprint"]
    assert checkpoint3["analytical_files"] == checkpoint["analytical_files"]


def test_duplicate_ids_partial_coverage_and_source_isolation(tmp_path, monkeypatch):
    checkpoint, _ = _run_planning(tmp_path, monkeypatch, variant="duplicates")
    destination = tmp_path / "planning" / checkpoint["result_directory"]
    checks = _read_csv(destination / "planning_validation.csv")
    assert any(
        row["check"] == "duplicate_key_quarantined"
        for row in checks
    )
    coverage = _read_csv(destination / "constraint_coverage.csv")
    dup_layers = [
        row
        for row in coverage
        if row["constraint_layer_id"] in {"local_flood_q100", "local_nature_protection"}
    ]
    assert dup_layers
    assert any(
        int(row["duplicate_quarantined_count"] or 0) >= 2
        and row["coverage_status"] in {"partial_source_inventory", "source_features_rejected"}
        for row in dup_layers
    )
    inventory = _read_csv(destination / "development_area_inventory.csv")
    # Duplicate plan area A1 is quarantined in both copies; unique plan areas remain.
    assert "A1" not in {row["area_id"] for row in inventory if row["analysis_included"] == "True"}
    assert {"A2"}.issubset({row["area_id"] for row in inventory if row["analysis_included"] == "True"})
    # Invalid local constraint adapter is isolated; core outputs still written.
    spatial_run = tmp_path / "spatial"
    bad = tmp_path / "bad_constraint.geojson"
    bad.write_text("{not valid geojson", encoding="utf-8")
    _mock_sources(monkeypatch)
    checkpoint2, _ = spatial_planning.run(
        NAME,
        as_of="2026-12-15",
        spatial_run=spatial_run,
        out=tmp_path / "planning-bad",
        cache=tmp_path / "cache",
        plan_data=tmp_path / "plan.gpkg",
        regulations=tmp_path / "regulations.json",
        constraint_data=[tmp_path / "constraints.geojson", bad],
        offline=True,
    )
    dest2 = tmp_path / "planning-bad" / checkpoint2["result_directory"]
    cov2 = _read_csv(dest2 / "constraint_coverage.csv")
    assert any(
        row["constraint_source_id"].startswith("local_constraint_")
        and row["coverage_status"] == "unavailable"
        for row in cov2
    )
    inv2 = _read_csv(dest2 / "development_area_inventory.csv")
    assert {row["area_id"] for row in inv2 if row["analysis_included"] == "True"} == {"A1", "A2"}


def test_ngup_plan_version_classification_superseded_and_draft():
    raw = [
        {
            "document_type": "Územní plán",
            "listing_section": "Vydaná dokumentace",
            "document_name": "Územní plán Testov",
            "effective_date": "2012-01-01",
            "detail_id": "old",
            "detail_url": "https://example.test/old",
        },
        {
            "document_type": "Územní plán",
            "listing_section": "Vydaná dokumentace",
            "document_name": "Změna č. 1a ÚP Testov",
            "effective_date": "2015-01-01",
            "detail_id": "amend",
            "detail_url": "https://example.test/amend",
        },
        {
            "document_type": "Územní plán",
            "listing_section": "Vydaná dokumentace",
            "document_name": "Územní plán Testov",
            "effective_date": "2024-06-01",
            "detail_id": "new",
            "detail_url": "https://example.test/new",
        },
        {
            "document_type": "Územní plán",
            "listing_section": "Vydaná dokumentace",
            "document_name": "Územní plán Testov",
            "effective_date": "2027-01-01",
            "detail_id": "future",
            "detail_url": "https://example.test/future",
        },
        {
            "document_type": "Územní plán",
            "listing_section": "Projednávaná dokumentace",
            "document_name": "Územní plán Testov nový návrh",
            "effective_date": None,
            "detail_id": "draft",
            "detail_url": "https://example.test/draft",
        },
        {
            "document_type": "Územní plán",
            "listing_section": "Zprávy o uplatňování",
            "document_name": "Zpráva o uplatňování ÚP Testov",
            "effective_date": "2025-12-10",
            "detail_id": "report",
            "detail_url": "https://example.test/report",
        },
    ]
    from datetime import date

    rows = planning_sources.classify_ngup_documents(
        raw, code=CODE, municipality_name="Testov", as_of=date(2026, 12, 15)
    )
    by_id = {row["plan_document_id"]: row for row in rows}
    assert by_id["old"]["plan_status"] == "superseded"
    assert by_id["amend"]["plan_status"] == "superseded"
    assert by_id["new"]["plan_status"] == "effective"
    assert by_id["new"]["applicable_as_of"] is True
    assert by_id["future"]["plan_status"] == "not_yet_effective"
    assert by_id["draft"]["plan_status"] == "draft"
    assert by_id["draft"]["applicable_as_of"] is False
    assert by_id["report"]["is_land_use_plan"] is False
    assert by_id["report"]["plan_status"] == "issued_supporting_document"
    assert by_id["report"]["applicable_as_of"] is False


def test_bpej_classification_mapping_and_validity():
    payload, mapping = planning_sources.bpej_classification()
    assert payload["legal_effective_from"] == "2024-01-01"
    assert len(mapping) == 2995
    assert mapping["30200"] == "1"
    assert mapping["32614"] == "4"
    feature = {
        "properties": {
            "nazev": "30200",
            "platiod": 1714176000000,
            "platido": None,
            "OBJECTID": 1,
        }
    }
    from datetime import date

    info = planning_sources.bpej_feature_class(feature, mapping, date(2026, 12, 15))
    assert info["bpej_code"] == "30200"
    assert info["protection_class"] == "1"
    assert info["valid_as_of"] is True
    old = planning_sources.bpej_feature_class(
        feature, mapping, date(2000, 1, 1)
    )
    assert old["valid_as_of"] is False


def _run_custom_planning(
    tmp_path,
    monkeypatch,
    *,
    plan_frame=None,
    regulations=None,
    constraint_frames=None,
    as_of="2026-12-15",
    ngup_documents=None,
    **upstream_options,
):
    spatial_run = _build_spatial_run(tmp_path, **upstream_options)
    plan_path = tmp_path / "custom_plan.gpkg"
    if plan_frame is not None:
        plan_frame.to_file(plan_path, driver="GPKG", layer="areas")
    reg_path = None
    if regulations is not None:
        reg_path = tmp_path / "custom_regulations.json"
        reg_path.write_text(json.dumps(regulations, ensure_ascii=False), encoding="utf-8")
    constraint_paths = []
    for index, frame in enumerate(constraint_frames or []):
        path = tmp_path / f"custom_constraint_{index}.geojson"
        frame.to_file(path, driver="GeoJSON")
        constraint_paths.append(path)
    _mock_sources(monkeypatch)
    if ngup_documents is not None:
        monkeypatch.setattr(
            planning_sources,
            "discover_ngup",
            lambda code, name, cache, **kwargs: {
                "status": "available",
                "failure": None,
                "documents": ngup_documents,
                "records": [],
                "analytical": {
                    "source_id": "ngup_document_search",
                    "provider": "NGÚP",
                    "family": "plan_metadata",
                    "url": planning_sources.NGUP_DOCUMENTS_URL,
                    "reference_date_status": "registry_listing_retrieved_date_not_document_date",
                    "crs": "not_applicable",
                    "license": "public",
                    "license_url": "https://example.test/license",
                    "limitations": "mock NGÚP",
                    "status": "available",
                    "sha256": hashlib.sha256(b"ngup").hexdigest(),
                    "version": "mock",
                },
            },
        )
    return spatial_planning.run(
        NAME,
        as_of=as_of,
        spatial_run=spatial_run,
        out=tmp_path / "custom-planning",
        cache=tmp_path / "cache",
        plan_data=plan_path if plan_frame is not None else None,
        regulations=reg_path,
        constraint_data=constraint_paths,
        offline=True,
    )


def _plan_row(**overrides):
    row = {
        "plan_id": "P1",
        "plan_name": "Územní plán Test",
        "plan_status": "effective",
        "effective_date": "2024-01-01",
        "area_id": "A1",
        "area_name": "Plocha A1",
        "area_type": "development",
        "functional_use": "housing",
        "residential_eligible": "yes",
        "geometry": _box(0, 0, 100, 100),
    }
    row.update(overrides)
    return row


def _ngup_doc(**overrides):
    row = {
        "municipality_code": CODE,
        "municipality_name": NAME,
        "plan_document_id": "doc-1",
        "plan_id": "test",
        "plan_family": "test",
        "plan_name": "Územní plán Test",
        "document_name": "Územní plán Test",
        "document_type": "Územní plán",
        "listing_section": "Vydaná dokumentace",
        "is_land_use_plan": True,
        "is_amendment": False,
        "amendment_number": "",
        "issued_or_proposed": "issued",
        "plan_status": "effective",
        "applicable_as_of": True,
        "effective_date": "2024-01-01",
        "valid_from": "2024-01-01",
        "valid_to": None,
        "supersedes_plan_id": None,
        "territorial_coverage_code": CODE,
        "territorial_coverage_name": NAME,
        "geometry_availability": "unavailable_in_ngup_public_listing",
        "machine_readable_dataset": "none_discovered_in_public_ngup_listing",
        "regulations_status": "unavailable_in_ngup_public_listing",
        "source_id": "ngup_document_search",
        "source_reference": "https://example.test/doc-1",
        "source_url": planning_sources.NGUP_DOCUMENTS_URL,
        "document_url": "https://example.test/doc-1",
        "source_reference_date": "2024-01-01",
        "temporal_compatibility": "not_applicable_document_effective_date",
        "status": "validated_with_limitations",
        "limitations": "official metadata",
    }
    row.update(overrides)
    return row


def test_j1_official_superseded_conflict_and_amendment_resolution(tmp_path, monkeypatch):
    conflict_frame = gpd.GeoDataFrame(
        [
            _plan_row(
                plan_id="LOCAL",
                plan_document_id="doc-1",
                plan_status="effective",
                effective_date="2024-01-01",
            )
        ],
        geometry="geometry",
        crs="EPSG:5514",
    )
    checkpoint, _ = _run_custom_planning(
        tmp_path / "conflict",
        monkeypatch,
        plan_frame=conflict_frame,
        ngup_documents=[
            _ngup_doc(
                plan_document_id="doc-1",
                plan_status="superseded",
                applicable_as_of=False,
                effective_date="2020-01-01",
            )
        ],
    )
    destination = tmp_path / "conflict" / "custom-planning" / checkpoint["result_directory"]
    docs = _read_csv(destination / "plan_documents.csv")
    doc = next(row for row in docs if row["plan_document_id"] == "doc-1")
    assert doc["plan_status"] == "superseded"
    assert doc["applicable_as_of"] == "False"
    assert doc["resolution_status"] == "conflict_unresolved_excluded"
    assert "ngup_document_search" in doc["source_ids"]
    inventory = _read_csv(destination / "development_area_inventory.csv")
    assert all(row["analysis_included"] == "False" for row in inventory)
    checks = _read_csv(destination / "planning_validation.csv")
    assert any(row["check"] == "plan_document_conflict" for row in checks)

    amendments = gpd.GeoDataFrame(
        [
            _plan_row(
                plan_id="BASE",
                plan_document_id="base-doc",
                area_id="B1",
                effective_date="2020-01-01",
                area_type="stabilized",
                geometry=_box(0, 0, 100, 100),
            ),
            _plan_row(
                plan_id="AMEND1",
                plan_document_id="amend1",
                area_id="A1",
                effective_date="2021-01-01",
                amendment_number="1",
                geometry=_box(100, 0, 200, 100),
            ),
            _plan_row(
                plan_id="AMEND2",
                plan_document_id="amend2",
                area_id="A2",
                effective_date="2022-01-01",
                amendment_number="2",
                supersedes_plan_id="amend1",
                geometry=_box(200, 0, 300, 100),
            ),
        ],
        geometry="geometry",
        crs="EPSG:5514",
    )
    checkpoint2, _ = _run_custom_planning(
        tmp_path / "amend",
        monkeypatch,
        plan_frame=amendments,
    )
    dest2 = tmp_path / "amend" / "custom-planning" / checkpoint2["result_directory"]
    docs2 = {row["plan_document_id"]: row for row in _read_csv(dest2 / "plan_documents.csv")}
    assert docs2["base-doc"]["plan_status"] == "effective"
    assert docs2["amend1"]["plan_status"] == "superseded"
    assert docs2["amend2"]["plan_status"] == "effective"
    assert docs2["amend2"]["document_completeness"] == "amendment_fragment"
    assert docs2["amend2"]["consolidated_plan_complete"] == "False"
    inv2 = {row["area_id"]: row for row in _read_csv(dest2 / "development_area_inventory.csv")}
    assert inv2["B1"]["analysis_included"] == "True"
    assert inv2["A1"]["analysis_included"] == "False"
    assert inv2["A2"]["analysis_included"] == "True"
    assert "unmerged amendment fragment" in inv2["A2"]["limitations"]


def test_j1_invalid_documents_cannot_supersede_effective_plan(tmp_path, monkeypatch):
    rows = [
        _plan_row(
            plan_id="BASE",
            plan_document_id="base-doc",
            area_id="B1",
            effective_date="2020-01-01",
            geometry=_box(0, 0, 100, 100),
        ),
        _plan_row(
            plan_id="DRAFT",
            plan_document_id="draft-doc",
            area_id="D1",
            plan_status="draft",
            effective_date="2025-01-01",
            supersedes_plan_id="base-doc",
            geometry=_box(100, 0, 200, 100),
        ),
        _plan_row(
            plan_id="FUTURE",
            plan_document_id="future-doc",
            area_id="F1",
            effective_date="2030-01-01",
            supersedes_plan_id="base-doc",
            geometry=_box(200, 0, 300, 100),
        ),
        _plan_row(
            plan_id="EXPIRED",
            plan_document_id="expired-doc",
            area_id="E1",
            effective_date="2024-01-01",
            valid_to="2025-12-31",
            supersedes_plan_id="base-doc",
            geometry=_box(300, 0, 400, 100),
        ),
        _plan_row(
            plan_id="REPEALED",
            plan_document_id="repealed-doc",
            area_id="R1",
            plan_status="repealed",
            effective_date="2024-01-01",
            supersedes_plan_id="base-doc",
            geometry=_box(400, 0, 500, 100),
        ),
        _plan_row(
            plan_id="REJECTED",
            plan_document_id="rejected-doc",
            area_id="X1",
            effective_date="2024-01-01",
            supersedes_plan_id="base-doc",
            geometry=_box(2000, 0, 2100, 100),
        ),
        _plan_row(
            plan_id="CONFLICT",
            plan_document_id="conflict-doc",
            area_id="C1",
            effective_date="2024-01-01",
            supersedes_plan_id="base-doc",
            geometry=_box(500, 0, 600, 100),
        ),
        _plan_row(
            plan_id="CONFLICT",
            plan_document_id="conflict-doc",
            area_id="C2",
            plan_status="draft",
            effective_date="2024-01-01",
            supersedes_plan_id="base-doc",
            geometry=_box(600, 0, 700, 100),
        ),
    ]
    frame = gpd.GeoDataFrame(rows, geometry="geometry", crs="EPSG:5514")
    checkpoint, _ = _run_custom_planning(
        tmp_path / "invalid-supersede",
        monkeypatch,
        plan_frame=frame,
    )
    destination = (
        tmp_path / "invalid-supersede" / "custom-planning" / checkpoint["result_directory"]
    )
    docs = {row["plan_document_id"]: row for row in _read_csv(destination / "plan_documents.csv")}
    assert docs["base-doc"]["plan_status"] == "effective"
    assert docs["base-doc"]["applicable_as_of"] == "True"
    assert docs["base-doc"]["resolution_status"] == "resolved_effective_full_plan"
    assert docs["base-doc"]["superseded_by"] == ""
    assert docs["draft-doc"]["plan_status"] == "draft"
    assert docs["future-doc"]["plan_status"] == "not_yet_effective"
    assert docs["expired-doc"]["plan_status"] == "expired_validity"
    assert docs["repealed-doc"]["plan_status"] == "repealed"
    assert docs["rejected-doc"]["status"] != "validated"
    assert docs["rejected-doc"]["applicable_as_of"] == "False"
    assert docs["conflict-doc"]["resolution_status"] == "conflict_unresolved_excluded"
    assert docs["conflict-doc"]["applicable_as_of"] == "False"

    inventory = {row["area_id"]: row for row in _read_csv(destination / "development_area_inventory.csv")}
    assert inventory["B1"]["analysis_included"] == "True"
    assert inventory["B1"]["plan_status"] == "effective"
    for area_id in ("D1", "F1", "E1", "R1", "X1", "C1", "C2"):
        assert inventory[area_id]["analysis_included"] == "False"
    checks = _read_csv(destination / "planning_validation.csv")
    assert sum(
        row["check"] == "plan_supersedes_source_not_effective"
        for row in checks
    ) >= 6


def test_j1_document_feature_metadata_conflict_quarantined_and_limitations_propagated(
    tmp_path, monkeypatch
):
    frame = gpd.GeoDataFrame(
        [
            _plan_row(
                plan_id="GOOD",
                plan_document_id="good-doc",
                plan_name="Územní plán Good",
                area_id="G1",
                effective_date="2024-01-01",
                geometry=_box(0, 0, 100, 100),
            ),
            _plan_row(
                plan_id="MIX",
                plan_document_id="mixed-doc",
                plan_name="Územní plán Mixed",
                area_id="A1",
                effective_date="2024-01-01",
                geometry=_box(100, 0, 200, 100),
            ),
            _plan_row(
                plan_id="MIX",
                plan_document_id="mixed-doc",
                plan_name="Územní plán Mixed",
                area_id="A2",
                plan_status="draft",
                effective_date="2024-01-01",
                geometry=_box(200, 0, 300, 100),
            ),
            _plan_row(
                plan_id="MIX",
                plan_document_id="mixed-doc",
                plan_name="Územní plán Mixed",
                area_id="A3",
                effective_date="2025-01-01",
                geometry=_box(300, 0, 400, 100),
            ),
        ],
        geometry="geometry",
        crs="EPSG:5514",
    )
    checkpoint, _ = _run_custom_planning(
        tmp_path / "metadata-conflict",
        monkeypatch,
        plan_frame=frame,
    )
    destination = (
        tmp_path / "metadata-conflict" / "custom-planning" / checkpoint["result_directory"]
    )
    docs = {row["plan_document_id"]: row for row in _read_csv(destination / "plan_documents.csv")}
    assert docs["good-doc"]["plan_status"] == "effective"
    assert docs["good-doc"]["local_inventory_status"] == "complete"
    mixed = docs["mixed-doc"]
    assert mixed["plan_status"] == "conflict_unresolved_excluded"
    assert mixed["resolution_status"] == "conflict_unresolved_excluded"
    assert mixed["applicable_as_of"] == "False"
    assert mixed["geometry_availability"] == "conflict_unresolved_excluded"
    assert mixed["local_inventory_status"] == "rejected"
    assert mixed["raw_feature_count"] == "3"
    assert mixed["accepted_feature_count"] == "0"
    assert "disagree on document metadata" in mixed["limitations"]

    inventory = {row["area_id"]: row for row in _read_csv(destination / "development_area_inventory.csv")}
    assert inventory["G1"]["analysis_included"] == "True"
    for area_id in ("A1", "A2", "A3"):
        row = inventory[area_id]
        assert row["analysis_included"] == "False"
        assert row["status"] == "rejected"
        assert row["plan_status"] != "effective"
        assert "document_metadata_conflict" in row["limitations"]
        assert "document_metadata_conflict" in row["geometry_status"]

    checks = _read_csv(destination / "planning_validation.csv")
    conflict_checks = [
        row for row in checks if row["check"] == "plan_document_feature_metadata_conflict"
    ]
    assert conflict_checks
    assert sum(int(row["affected_count"] or 0) for row in conflict_checks) == 3
    assert any("claimed_plan_status" in row["detail"] for row in conflict_checks)
    assert any("effective_date" in row["detail"] for row in conflict_checks)

    summary = _read_csv(destination / "planning_summary.csv")[0]
    assert "plan_feature_document_metadata_conflict_quarantined" in summary["limitations"]
    sources = json.loads((destination / "sources.json").read_text(encoding="utf-8"))
    local_sources = [
        entry
        for key, entry in sources["verified_objects"].items()
        if key.startswith("local_plan_")
    ]
    assert local_sources
    assert local_sources[0]["coverage_status"] == "partial_local_adapter_inventory"

    # Direct document-resolution defense: a draft feature is never promoted to effective.
    direct = gpd.GeoDataFrame(
        [
            {
                "plan_feature_key": "MIX::A1",
                "plan_id": "MIX",
                "area_id": "A1",
                "local_document_key": "mixed-doc",
                "claimed_plan_status": "draft",
                "plan_status": "draft",
                "effective_date": "2024-01-01",
                "valid_to": None,
                "geometry": _box(100, 0, 200, 100),
            }
        ],
        geometry="geometry",
        crs="EPSG:5514",
    )
    resolved_direct, _ = spatial_planning._apply_plan_resolution(
        direct,
        [],
        [
            {
                "plan_document_id": "mixed-doc",
                "plan_status": "effective",
                "applicable_as_of": True,
                "resolution_status": "matched_official_and_local",
                "effective_date": "2024-01-01",
                "valid_to": None,
            }
        ],
        date(2026, 12, 15),
    )
    assert not resolved_direct.iloc[0]["analysis_included"]
    assert resolved_direct.iloc[0]["plan_status"] != "effective"


def test_j1_territorial_clipping_wrong_municipality_and_cross_layer_duplicates(
    tmp_path, monkeypatch
):
    layer1 = gpd.GeoDataFrame(
        [
            _plan_row(
                area_id="CLIPPED",
                geometry=_box(-100, 0, 200, 1000),
            ),
            _plan_row(area_id="OUTSIDE", geometry=_box(2000, 0, 2200, 1000)),
            _plan_row(
                area_id="WRONG_MUNI",
                municipality_code="999999",
                geometry=_box(300, 0, 400, 1000),
            ),
            _plan_row(area_id="DUP", geometry=_box(0, 0, 50, 50)),
        ],
        geometry="geometry",
        crs="EPSG:5514",
    )
    layer2 = gpd.GeoDataFrame(
        [
            _plan_row(area_id="DUP", geometry=_box(600, 0, 650, 50)),
        ],
        geometry="geometry",
        crs="EPSG:5514",
    )
    plan_path = tmp_path / "multi.gpkg"
    layer1.to_file(plan_path, driver="GPKG", layer="layer_one")
    layer2.to_file(plan_path, driver="GPKG", layer="layer_two")
    spatial_run = _build_spatial_run(tmp_path)
    _mock_sources(monkeypatch)
    checkpoint, _ = spatial_planning.run(
        NAME,
        as_of="2026-12-15",
        spatial_run=spatial_run,
        out=tmp_path / "multi-out",
        cache=tmp_path / "cache",
        plan_data=plan_path,
        offline=True,
    )
    destination = tmp_path / "multi-out" / checkpoint["result_directory"]
    inventory = _read_csv(destination / "development_area_inventory.csv")
    by_area = {}
    for row in inventory:
        by_area.setdefault(row["area_id"], []).append(row)
    clipped = by_area["CLIPPED"][0]
    assert clipped["analysis_included"] == "True"
    assert float(clipped["source_geometry_area_m2"]) == pytest.approx(300_000.0)
    assert float(clipped["gross_area_m2"]) == pytest.approx(200_000.0)
    assert clipped["boundary_clipped"] == "True"
    assert "clipped to municipality boundary" in clipped["limitations"]
    assert all(row["status"] == "rejected" for row in by_area["OUTSIDE"])
    assert all(row["status"] == "rejected" for row in by_area["WRONG_MUNI"])
    assert all(row["analysis_included"] == "False" and row["status"] == "rejected" for row in by_area["DUP"])
    checks = _read_csv(destination / "planning_validation.csv")
    check_names = {row["check"] for row in checks}
    assert {
        "plan_area_clipped_to_municipal_boundary",
        "plan_area_outside_selected_municipality",
        "plan_area_municipality_identifier_mismatch",
        "duplicate_key_quarantined",
    } <= check_names
    docs = _read_csv(destination / "plan_documents.csv")
    assert docs and docs[0]["local_inventory_status"] == "partial"
    assert docs[0]["geometry_availability"] == "available_local_adapter_partial"
    sources = json.loads((destination / "sources.json").read_text(encoding="utf-8"))
    local_sources = [
        entry
        for key, entry in sources["verified_objects"].items()
        if key.startswith("local_plan_")
    ]
    assert local_sources and local_sources[0]["coverage_status"] == "partial_local_adapter_inventory"


def test_j2_regulation_scope_dates_conflicts_and_missing(tmp_path, monkeypatch):
    frame = gpd.GeoDataFrame(
        [
            _plan_row(
                plan_id="NEW",
                plan_document_id="new-doc",
                area_id="Z1",
                residential_eligible="no",
                geometry=_box(0, 0, 100, 100),
            ),
            _plan_row(
                plan_id="OLD",
                plan_document_id="old-doc",
                area_id="Z1",
                effective_date="2010-01-01",
                geometry=_box(0, 0, 100, 100),
            ),
        ],
        geometry="geometry",
        crs="EPSG:5514",
    )
    regulations = [
        {
            "plan_id": "OLD",
            "area_id": "Z1",
            "regulation_id": "R-OLD",
            "regulation_text": "old rule",
            "residential_eligible": "yes",
            "effective_date": "2020-01-01",
        },
        {
            "plan_id": "NEW",
            "area_id": "Z1",
            "regulation_id": "R-FUTURE",
            "regulation_text": "future rule",
            "residential_eligible": "yes",
            "effective_date": "2030-01-01",
        },
    ]
    checkpoint, _ = _run_custom_planning(
        tmp_path / "reg-scope",
        monkeypatch,
        plan_frame=frame,
        regulations=regulations,
    )
    dest = tmp_path / "reg-scope" / "custom-planning" / checkpoint["result_directory"]
    inv = {row["plan_id"]: row for row in _read_csv(dest / "development_area_inventory.csv") if row["analysis_included"] == "True"}
    new_row = inv["NEW"]
    assert new_row["regulation_status"] == "linked_not_applicable"
    assert new_row["residential_eligible"] == "unknown"
    assert new_row["residential_eligibility_status"] == "unverified_no_applicable_regulation"
    assert new_row["declared_residential_eligible"] == "no"
    regs = {row["regulation_id"]: row for row in _read_csv(dest / "plan_regulations.csv")}
    assert regs["R-OLD"]["applicable_as_of"] == "False"
    assert "plan_not_effective" in regs["R-OLD"]["applicability_status"]
    assert regs["R-FUTURE"]["applicable_as_of"] == "False"
    assert regs["R-FUTURE"]["regulation_date_status"] == "open_ended_interval"
    assert regs["R-FUTURE"]["applicability_status"] == "future_not_applicable"

    # Contradictory area declaration vs applicable regulation; malformed date; missing area rule.
    frame2 = gpd.GeoDataFrame(
        [
            _plan_row(plan_id="NEW", plan_document_id="new-doc", area_id="Z1", residential_eligible="no"),
            _plan_row(
                plan_id="NEW",
                plan_document_id="new-doc",
                area_id="Z2",
                residential_eligible="yes",
                geometry=_box(200, 0, 300, 100),
            ),
        ],
        geometry="geometry",
        crs="EPSG:5514",
    )
    regulations2 = [
        {
            "plan_id": "NEW",
            "area_id": "Z1",
            "regulation_id": "R1",
            "regulation_text": "housing permitted",
            "residential_eligible": "yes",
            "effective_date": "2024-01-01",
        }
    ]
    checkpoint2, _ = _run_custom_planning(
        tmp_path / "reg-conflict",
        monkeypatch,
        plan_frame=frame2,
        regulations=regulations2,
    )
    dest2 = tmp_path / "reg-conflict" / "custom-planning" / checkpoint2["result_directory"]
    inv2 = {row["area_id"]: row for row in _read_csv(dest2 / "development_area_inventory.csv")}
    assert inv2["Z1"]["residential_eligible"] == "unknown"
    assert inv2["Z1"]["residential_eligibility_status"] == "conflicting_area_and_regulation"
    assert inv2["Z2"]["regulation_status"] == "missing"
    assert inv2["Z2"]["residential_eligible"] == "unknown"
    checks2 = _read_csv(dest2 / "planning_validation.csv")
    assert any(row["check"] == "plan_regulation_area_eligibility_conflict" for row in checks2)
    assert any(row["check"] == "plan_regulation_missing" for row in checks2)
    # Missing, malformed and inverted regulation date intervals are not unbounded validity.
    assert (
        spatial_planning._regulation_date_fields(None, None)["regulation_date_status"]
        == "unknown_date_missing"
    )
    assert (
        spatial_planning._regulation_date_fields(None, "2026-01-01")["regulation_date_status"]
        == "unknown_start_date"
    )
    assert (
        spatial_planning._regulation_date_fields("not-a-date", None)["regulation_date_status"]
        == "malformed_date"
    )
    inverted = spatial_planning._regulation_date_fields("2030-01-01", "2020-01-01")
    assert inverted["regulation_date_status"] == "inverted_interval"
    assert (
        spatial_planning._regulation_applicability(
            inverted, date(2026, 12, 15)
        )
        == "inverted_interval"
    )


def test_j3_constraint_policy_rejected_partial_forest_and_pagination(tmp_path, monkeypatch):
    boundary_union = shapely.union_all([_box(0, 0, 1000, 1000)])
    area = _box(0, 0, 500, 500)
    area_row = {"plan_id": "P1", "area_id": "A1", "area_name": "A1", "effective_date": "2026-01-15"}
    # Default local coverage with a feature outside the municipality is unverified, not verified absence.
    outside = gpd.GeoDataFrame(
        [
            {
                "constraint_id": "X1",
                "constraint_family": "flood",
                "constraint_layer_id": "outside_local",
                "legal_status": "legally_binding",
                "geometry": _box(2000, 0, 2100, 100),
            }
        ],
        geometry="geometry",
        crs="EPSG:5514",
    )
    path = tmp_path / "outside.geojson"
    outside.to_file(path, driver="GeoJSON")
    issues = []
    descriptors, _ = spatial_planning._local_constraint_descriptors(
        path,
        municipality_code=CODE,
        boundary_union=boundary_union,
        boundary_area=1_000_000.0,
        issues=issues,
    )
    spatial_planning._assign_descriptor_ids(descriptors)
    descriptor = descriptors[0]
    assert descriptor["coverage_status"] == "available_no_overlap_not_verified_absence"
    assert descriptor["numeric_known"] is True
    assert descriptor["complete"] is False
    assert descriptor["absence_authoritative"] is False
    rows, metrics = spatial_planning._finish_constraint_intersections(
        area, area_row=area_row, descriptors=descriptors, effective_date="2026-01-15", municipality_code=CODE
    )
    assert rows[0]["comparison_status"] == "no_overlap_in_unverified_local_coverage"
    assert rows[0]["status"] == "validated_with_limitations"
    assert metrics["coverage_status"] != "complete"

    # All-rejected source descriptor remains null and unavailable, not zero.
    duplicate = gpd.GeoDataFrame(
        [
            {"constraint_id": "D1", "constraint_family": "flood", "constraint_layer_id": "dup", "legal_status": "legally_binding", "geometry": _box(0, 0, 100, 100)},
            {"constraint_id": "D1", "constraint_family": "flood", "constraint_layer_id": "dup", "legal_status": "legally_binding", "geometry": _box(200, 0, 300, 100)},
        ],
        geometry="geometry",
        crs="EPSG:5514",
    )
    dup_path = tmp_path / "dup.geojson"
    duplicate.to_file(dup_path, driver="GeoJSON")
    dup_descriptors, _ = spatial_planning._local_constraint_descriptors(
        dup_path,
        municipality_code=CODE,
        boundary_union=boundary_union,
        boundary_area=1_000_000.0,
        issues=issues,
    )
    spatial_planning._assign_descriptor_ids(dup_descriptors)
    dup_desc = dup_descriptors[0]
    assert dup_desc["coverage_status"] == "source_features_rejected"
    assert dup_desc["numeric_known"] is False
    dup_rows, dup_metrics = spatial_planning._finish_constraint_intersections(
        area, area_row=area_row, descriptors=dup_descriptors, effective_date="2026-01-15", municipality_code=CODE
    )
    assert dup_rows[0]["intersection_area_m2"] is None
    assert dup_rows[0]["status"] == "rejected"
    assert dup_metrics["combined_area"] is None
    assert dup_metrics["available_count"] == 0
    assert dup_metrics["unavailable_count"] == 1
    assert dup_metrics["combined_legally_binding"] is None

    # Partial forest category inventory with no accepted forest geometry stays null.
    parcels = gpd.GeoDataFrame(
        [
            {
                "municipality_code": CODE,
                "cadastral_code": "600001",
                "parcel_id": "P1",
                "land_category_code": "2",
                "category_status": "observed",
                "declared_area_m2": 1000.0,
                "geometry_area_m2": 1000.0,
                "reference_date": "2026-01-15",
                "status": "validated",
                "geometry": _box(0, 0, 10, 100),
            }
        ],
        geometry="geometry",
        crs="EPSG:5514",
    )
    forest_upstream = {
        "parcels": parcels,
        "parcel_data_status": "complete",
        "parcel_attribute_classification_status": "partial",
        "land_category_data_status": "partial",
        "territory_row": {"source_reference_dates": "ruian=2026-01-15"},
    }
    forest_desc = spatial_planning._forest_land_descriptor(
        forest_upstream,
        municipality_code=CODE,
        boundary_union=boundary_union,
        boundary_area=1_000_000.0,
        issues=issues,
    )
    spatial_planning._assign_descriptor_ids([forest_desc])
    assert forest_desc["coverage_status"] == "partial_source_inventory"
    assert forest_desc["accepted_feature_count"] == 0
    assert forest_desc["numeric_known"] is False
    assert forest_desc["municipality_covered_area_m2"] is None
    forest_rows, forest_metrics = spatial_planning._finish_constraint_intersections(
        area, area_row=area_row, descriptors=[forest_desc], effective_date="2026-01-15", municipality_code=CODE
    )
    assert forest_rows[0]["intersection_area_m2"] is None
    assert forest_metrics["combined_area"] is None
    assert forest_metrics["available_count"] == 0
    assert forest_metrics["unavailable_count"] == 1

    # Pagination ID/count reconciliation rejects contradictory or duplicated pages.
    spec = planning_sources.source_spec("nature_natura_po")

    def fake_acquire(pages):
        def fake_fetch(name, url, cache, **kwargs):
            path_tmp = tmp_path / f"page-{name.replace(':', '_')}.json"
            if "planning_meta_" in name:
                payload = {
                    "currentVersion": 11,
                    "geometryType": "esriGeometryPolygon",
                    "spatialReference": {"latestWkid": 5514},
                    "fields": [{"name": "OBJECTID", "type": "esriFieldTypeOID"}],
                    "objectIdField": "OBJECTID",
                    "maxRecordCount": 2,
                    "name": spec["service_layer_name"],
                }
            else:
                page_index = int(url.split("resultOffset=")[1].split("&")[0]) // 2
                page = pages[page_index] if page_index < len(pages) else {"features": []}
                payload = {
                    "type": "FeatureCollection",
                    "crs": {"properties": {"name": "EPSG:5514"}},
                    **page,
                }
            path_tmp.write_text(json.dumps(payload), encoding="utf-8")
            return (
                {"source_name": name, "sha256": hashlib.sha256(path_tmp.read_bytes()).hexdigest()},
                path_tmp,
                None,
            )
        return fake_fetch

    monkeypatch.setattr(planning_sources, "cached_fetch", fake_acquire([
        {"features": [
            {"id": 1, "properties": {"OBJECTID": 1}, "geometry": None},
            {"id": 2, "properties": {"OBJECTID": 2}, "geometry": None},
        ]},
        {"features": [{"id": 3, "properties": {"OBJECTID": 3}, "geometry": None}]},
    ]))
    ok = planning_sources.acquire_arcgis_layer(
        "nature_natura_po", CODE, (0, 0, 100, 100), tmp_path / "cache", offline=True
    )
    assert ok["status"] == "available"
    assert ok["analytical"]["feature_id_count"] == 3
    assert ok["analytical"]["pagination_status"] == "complete_unique_feature_ids"

    monkeypatch.setattr(planning_sources, "cached_fetch", fake_acquire([
        {"features": [
            {"id": 1, "properties": {"OBJECTID": 1}, "geometry": None},
            {"id": 2, "properties": {"OBJECTID": 2}, "geometry": None},
        ]},
        {"features": [{"id": 2, "properties": {"OBJECTID": 2}, "geometry": None}]},
    ]))
    duplicate_page = planning_sources.acquire_arcgis_layer(
        "nature_natura_po", CODE, (0, 0, 100, 100), tmp_path / "cache", offline=True
    )
    assert duplicate_page["status"] == "unavailable"
    assert "Duplicate" in duplicate_page["failure"]["message"]

    monkeypatch.setattr(planning_sources, "cached_fetch", fake_acquire([
        {"features": [], "exceededTransferLimit": True},
    ]))
    truncated = planning_sources.acquire_arcgis_layer(
        "nature_natura_po", CODE, (0, 0, 100, 100), tmp_path / "cache", offline=True
    )
    assert truncated["status"] == "unavailable"
    assert "empty features" in truncated["failure"]["message"]


def test_j4_descriptor_identity_disjoint_and_legal_subgroups(tmp_path, monkeypatch):
    boundary_union = shapely.union_all([_box(0, 0, 1000, 1000)])
    area = _box(0, 0, 1000, 1000)
    area_row = {"plan_id": "P1", "area_id": "A1", "area_name": "A1", "effective_date": "2026-01-15"}
    issues = []

    def make_descriptor(source_id, legal_status, geometry):
        gpd.GeoDataFrame(
            [
                {
                    "constraint_feature_key": f"{source_id}-1",
                    "source_feature_id": f"{source_id}-1",
                    "source_properties_json": "{}",
                    "source_reference_date": "2026-01-15",
                    "geometry": geometry,
                }
            ],
            geometry="geometry",
            crs="EPSG:5514",
        )
        return spatial_planning._build_constraint_descriptor(
            municipality_code=CODE,
            boundary_union=boundary_union,
            boundary_area=1_000_000.0,
            source_id=source_id,
            constraint_source_id=source_id,
            constraint_layer_id="same_layer",
            constraint_family="test",
            constraint_layer_name=f"Layer {source_id}",
            provider="test",
            legal_status=legal_status,
            legal_basis="test basis",
            coverage_semantics="local_adapter_verified_complete_layer",
            coverage_scope="complete test layer",
            license_text="test",
            limitations="test",
            source_reference="test",
            source_url="test",
            source_reference_date="2026-01-15",
            reference_date_status="single_source_reference_date",
            raw_count=1,
            date_filtered=0,
            records=[
                {
                    "constraint_feature_key": f"{source_id}-1",
                    "source_feature_id": f"{source_id}-1",
                    "source_properties_json": "{}",
                    "source_reference_date": "2026-01-15",
                }
            ],
            geometries=[geometry],
            issues=issues,
            temporal_basis="local_adapter_feature_dates",
            source_date_known=True,
        )

    desc_a = make_descriptor("source-A", "legally_binding", _box(0, 0, 100, 10))
    desc_b = make_descriptor("source-B", "legally_binding", _box(200, 0, 400, 10))
    desc_c = make_descriptor("source-B", "advisory", _box(400, 0, 600, 10))
    spatial_planning._assign_descriptor_ids([desc_a, desc_b, desc_c])
    assert len({d["constraint_descriptor_id"] for d in [desc_a, desc_b, desc_c]}) == 3
    rows, metrics = spatial_planning._finish_constraint_intersections(
        area,
        area_row=area_row,
        descriptors=[desc_a, desc_b, desc_c],
        effective_date="2026-01-15",
        municipality_code=CODE,
    )
    by_source = {(row["constraint_source_id"], row["legal_status"]): row for row in rows}
    assert float(by_source[("source-A", "legally_binding")]["intersection_area_m2"]) == pytest.approx(1000.0)
    assert float(by_source[("source-B", "legally_binding")]["intersection_area_m2"]) == pytest.approx(2000.0)
    assert float(by_source[("source-B", "advisory")]["intersection_area_m2"]) == pytest.approx(2000.0)
    assert float(metrics["combined_area"]) == pytest.approx(5000.0)
    assert float(metrics["individual_sum"]) == pytest.approx(5000.0)
    assert float(metrics["combined_legally_binding"]) == pytest.approx(3000.0)
    assert float(metrics["combined_advisory"]) == pytest.approx(2000.0)


def test_j4_hard_validation_failure_gates_and_is_not_reused(tmp_path, monkeypatch):
    orig = spatial_planning._finish_constraint_intersections

    def tampered(area_geom, **kwargs):
        rows, metrics = orig(area_geom, **kwargs)
        for row in rows:
            if row.get("intersection_area_m2") is not None:
                row["intersection_area_m2"] = float(row["intersection_area_m2"]) + 12345.0
                break
        return rows, metrics

    monkeypatch.setattr(spatial_planning, "_finish_constraint_intersections", tampered)
    checkpoint, reused = _run_planning(tmp_path / "hard", monkeypatch)
    assert reused is False
    assert checkpoint["state"] == "validation_failed"
    destination = tmp_path / "hard" / "planning" / checkpoint["result_directory"]
    validation = json.loads((destination / "validation.json").read_text(encoding="utf-8"))
    assert validation["status"] == "validation_failed"
    assert validation["consumption_contract"]["authoritative_statuses"] == []
    assert validation["hard_failure_checks"]
    evidence = json.loads((destination / "evidence.json").read_text(encoding="utf-8"))
    assert evidence["status"] == "validation_failed"
    assert all(
        finding["status"] == "rejected" and finding["value"] is None
        for finding in evidence["findings"]
    )
    inventory = _read_csv(destination / "development_area_inventory.csv")
    assert inventory and all(row["status"] == "rejected" for row in inventory)
    assert all(row["combined_constraint_area_m2"] == "" for row in inventory)
    intersections = _read_csv(destination / "constraint_intersections.csv")
    assert all(row["status"] == "rejected" and row["intersection_area_m2"] == "" for row in intersections)
    assert json.loads((destination / "evidence.json").read_text(encoding="utf-8"))["consumption_contract"] == validation["consumption_contract"]


def test_j4_cli_returns_nonzero_for_validation_failed(monkeypatch):
    from municipal_framework.cli import main as cli_main

    monkeypatch.setattr(
        spatial_planning,
        "run",
        lambda *args, **kwargs: ({"state": "validation_failed"}, False),
    )
    with pytest.raises(SystemExit) as excinfo:
        cli_main(["spatial-planning", "503444"])
    assert excinfo.value.code == 1


def test_j5_bpej_validity_classification_dates_and_legal_layer_semantics(tmp_path):
    payload, mapping = planning_sources.bpej_classification()
    assert payload["legal_effective_from"] == "2024-01-01"
    malformed = planning_sources.bpej_feature_class(
        {"properties": {"nazev": "30200", "platiod": "not-a-date", "platido": "not-a-date"}},
        mapping,
        date(2026, 12, 15),
    )
    assert malformed["valid_as_of"] is False
    assert malformed["validity_status"] == "malformed_date"
    assert malformed["protection_class"] is None
    missing = planning_sources.bpej_feature_class(
        {"properties": {"nazev": "30200"}}, mapping, date(2026, 12, 15)
    )
    assert missing["valid_as_of"] is False
    assert missing["validity_status"] == "missing_start_date"
    inverted = planning_sources.bpej_feature_class(
        {"properties": {"nazev": "30200", "platiod": 1700000000000, "platido": 1600000000000}},
        mapping,
        date(2026, 12, 15),
    )
    assert inverted["valid_as_of"] is False
    assert inverted["validity_status"] == "inverted_interval"
    pre_table = planning_sources.bpej_classification_for_date(date(2000, 1, 1))
    assert pre_table["status"] == "no_applicable_classification_table_for_date"
    assert pre_table["mapping"] == {}

    # Pre-table as-of leaves historical legal class unavailable while geometry remains observable.
    bpej_result = {
        "status": "available",
        "failure": None,
        "features": [
            {
                "id": 1,
                "properties": {"OBJECTID": 1, "nazev": "30200", "platiod": 1714176000000},
                "geometry": __import__("shapely").geometry.mapping(_box(0, 0, 100, 100)),
            }
        ],
        "records": [],
        "analytical": {
            "reference_date_status": "feature_validity_attributes_per_feature",
            "dataset_reference_date": None,
        },
    }
    issues = []
    descriptors = spatial_planning._official_result_descriptors(
        "bpej",
        bpej_result,
        municipality_code=CODE,
        boundary_union=shapely.union_all([_box(0, 0, 1000, 1000)]),
        boundary_area=1_000_000.0,
        as_of=date(2000, 1, 1),
        issues=issues,
    )
    assert descriptors
    assert all(desc["legal_status"] == "unknown" for desc in descriptors)
    assert all(
        desc["classification_status"] == "no_applicable_classification_table_for_date"
        for desc in descriptors
    )
    assert any(issue["check"] == "bpej_classification_unavailable_for_as_of" for issue in issues)

    # Undated present-day service in historical mode is not available historical coverage.
    service_result = {
        "status": "available",
        "failure": None,
        "features": [
            {
                "id": 9,
                "properties": {"OBJECTID": 9},
                "geometry": __import__("shapely").geometry.mapping(_box(0, 0, 100, 100)),
            }
        ],
        "records": [],
        "analytical": {
            "reference_date_status": "service_metadata_undated",
            "dataset_reference_date": None,
        },
    }
    historical = spatial_planning._official_result_descriptors(
        "nature_natura_po",
        service_result,
        municipality_code=CODE,
        boundary_union=shapely.union_all([_box(0, 0, 1000, 1000)]),
        boundary_area=1_000_000.0,
        as_of=date(2000, 1, 1),
        issues=issues,
    )[0]
    assert historical["coverage_status"] == "historical_coverage_unavailable_current_snapshot_only"
    assert historical["numeric_known"] is False
    assert historical["source_date_known"] is False
    assert historical["complete"] is False
    flood = planning_sources.source_spec("flood_q100")
    active = planning_sources.source_spec("flood_active_zone")
    assert flood["legal_status"] == "potentially_limiting"
    assert flood["designation_status"] == "descriptive_return_period_layer"
    assert active["legal_status"] == "legally_binding"
    assert flood["construction_effect"] == "not_determined_by_overlay"
    assert active["construction_effect"] == "not_determined_by_overlay"


def test_j6_upstream_contract_building_points_merged_sources_and_partial_adapter(
    tmp_path, monkeypatch
):
    # Unsupported upstream spatial contract is rejected fail-closed.
    spatial_run = _build_spatial_run(tmp_path / "bad-contract", contract_version="9.9")
    with pytest.raises(ValueError, match="Unsupported phase 8A spatial"):
        spatial_planning._validate_spatial_run(spatial_run)

    # Valid points with missing mapped footprints keep point counts and null footprint area.
    checkpoint, _ = _run_planning(
        tmp_path / "no-footprints",
        monkeypatch,
        building_mapped=0,
        building_missing=2,
        include_footprints=False,
    )
    dest = tmp_path / "no-footprints" / "planning" / checkpoint["result_directory"]
    inventory = {row["area_id"]: row for row in _read_csv(dest / "development_area_inventory.csv")}
    a2 = inventory["A2"]
    assert int(a2["registered_building_point_count"]) == 1
    assert a2["occupied_footprint_area_m2"] == ""
    assert a2["occupied_footprint_building_count"] == ""
    assert a2["point_data_status"] == "available"
    assert a2["footprint_data_status"] == "unavailable"
    building_rows = _read_csv(dest / "plan_building_intersections.csv")
    b2 = next(row for row in building_rows if row["building_id"] == "B2" and row["area_id"] == "A2")
    assert b2["building_point_inside"] == "True"
    assert b2["footprint_intersection_area_m2"] == ""
    assert b2["occupancy_status"] == "point_inside_footprint_unavailable"
    checks = {row["check"]: row for row in _read_csv(dest / "planning_validation.csv")}
    assert checks["building_intersection_coverage"]["status"] == "limited"

    # Merged official/local documents preserve exact split source references.
    frame = gpd.GeoDataFrame(
        [_plan_row(plan_id="TEST", plan_document_id="doc-match")],
        geometry="geometry",
        crs="EPSG:5514",
    )
    checkpoint2, _ = _run_custom_planning(
        tmp_path / "merged-sources",
        monkeypatch,
        plan_frame=frame,
        ngup_documents=[_ngup_doc(plan_document_id="doc-match")],
    )
    dest2 = tmp_path / "merged-sources" / "custom-planning" / checkpoint2["result_directory"]
    docs = {row["plan_document_id"]: row for row in _read_csv(dest2 / "plan_documents.csv")}
    matched = docs["doc-match"]
    assert matched["plan_status"] == "effective"
    assert matched["source_id"] == "ngup_document_search"
    source_tokens = matched["source_ids"].split(";")
    assert "ngup_document_search" in source_tokens
    assert any(token.startswith("local_plan_") for token in source_tokens)
    sources = json.loads((dest2 / "sources.json").read_text(encoding="utf-8"))
    for token in source_tokens:
        assert token in sources["verified_objects"] or token in sources["rejected_or_unavailable"]
    evidence = json.loads((dest2 / "evidence.json").read_text(encoding="utf-8"))
    all_source_ids = {
        token
        for finding in evidence["findings"]
        for token in finding["source_ids"]
    }
    assert all_source_ids <= set(sources["verified_objects"]) | set(sources["rejected_or_unavailable"])
    assert any(
        row["check"] == "evidence_source_reference_integrity" and row["status"] == "passed"
        for row in _read_csv(dest2 / "planning_validation.csv")
    )
