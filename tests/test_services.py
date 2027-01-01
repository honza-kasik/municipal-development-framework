import csv
import io
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from municipal_framework import run_store, services
from municipal_framework.status_rules import Value

MUNICIPALITY = {"code": "500001", "name": "Testov"}
PARTS = {"1001": "Testov", "1002": "Ves"}
ADDRESS_HEADER = (
    "Kód ADM;Kód obce;Název obce;Kód MOMC;Název MOMC;Kód obvodu Prahy;Název obvodu Prahy;"
    "Kód části obce;Název části obce;Kód ulice;Název ulice;Typ SO;Číslo domovní;"
    "Číslo orientační;Znak čísla orientačního;PSČ;Souřadnice Y;Souřadnice X;Platí Od"
)


def _address(code, municipality, part, part_name, y, x):
    return f"{code};{municipality};Obec;;;;;{part};{part_name};;;č.p.;1;;;10000;{y};{x};2020-01-01"


def _address_zip(path):
    target = "\n".join(
        [
            ADDRESS_HEADER,
            _address(11, "500001", "1001", "Testov", 500000, 1100000),
            _address(12, "500001", "1001", "Testov", 500100, 1100000),
            _address(13, "500001", "1002", "Ves", 503000, 1100000),
            _address(19, "500001", "1002", "Ves", "", ""),
        ]
    )
    other = "\n".join([ADDRESS_HEADER, _address(21, "500002", "2001", "Jinde", 503500, 1100000)])
    with ZipFile(path, "w") as archive:
        archive.writestr("CSV/20261130_OB_500001_ADR.csv", target.encode("cp1250"))
        archive.writestr("CSV/20261130_OB_500002_ADR.csv", other.encode("cp1250"))
    return path


def _school_register(path):
    payload = {
        "datumVystupu": "2026-12-20",
        "list": [
            {
                "uplnyNazev": "Mateřská škola Testov",
                "skolyAZarizeni": [
                    {
                        "izo": "100",
                        "druh": "A00",
                        "kapacity": [{"mernaJednotka": "04", "nejvyssiPovolenyPocet": 60}],
                        "mistaVyuky": [
                            {"IDmista": "100", "adresa": {"kodRUIAN": 11, "obec": "Testov"}},
                            {"IDmista": "101", "adresa": {"kodRUIAN": 13, "obec": "Testov"}},
                        ],
                    },
                    {
                        "izo": "200",
                        "druh": "B00",
                        "kapacity": [],
                        "mistaVyuky": [{"IDmista": "200", "adresa": {"kodRUIAN": 12}}],
                    },
                    {"izo": "300", "druh": "L13", "kapacity": [], "mistaVyuky": []},
                ],
            },
            {
                "uplnyNazev": "Škola Jinde",
                "skolyAZarizeni": [
                    {
                        "izo": "400",
                        "druh": "B00",
                        "kapacity": [{"mernaJednotka": "01", "nejvyssiPovolenyPocet": 300}],
                        "mistaVyuky": [
                            {"IDmista": "400", "adresa": {"kodRUIAN": 21}},
                            {"IDmista": "401", "adresa": {"kodRUIAN": None}},
                        ],
                    }
                ],
            },
        ],
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _nrpzs(path):
    fields = [
        "MistoPoskytovaniId",
        "ZdravotnickeZarizeniKod",
        "DruhZarizeni",
        "OborPece",
        "RUIANKod",
        "Obec",
    ]
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=fields, delimiter=";")
    writer.writeheader()
    writer.writerow(
        {
            "MistoPoskytovaniId": "1",
            "ZdravotnickeZarizeniKod": "A",
            "DruhZarizeni": "Samost. ordinace všeob. prakt. lékaře",
            "OborPece": "všeobecné praktické lékařství, zubní lékařství",
            "RUIANKod": "12",
        }
    )
    writer.writerow(
        {
            "MistoPoskytovaniId": "2",
            "ZdravotnickeZarizeniKod": "B",
            "DruhZarizeni": "Lékárna",
            "OborPece": "praktické lékárenství",
            "RUIANKod": "21",
        }
    )
    writer.writerow(
        {
            "MistoPoskytovaniId": "3",
            "ZdravotnickeZarizeniKod": "C",
            "DruhZarizeni": "Samostatná ordinace PL - gynekologa",
            "OborPece": "gynekologie a porodnictví",
            "RUIANKod": "999",
            "Obec": "Testov",
        }
    )
    writer.writerow(
        {
            "MistoPoskytovaniId": "4",
            "ZdravotnickeZarizeniKod": "D",
            "DruhZarizeni": "Oční optika",
            "OborPece": "Optometrista",
            "RUIANKod": "11",
        }
    )
    path.write_bytes(stream.getvalue().encode("cp1250"))
    return path


def test_school_capacity_belongs_to_the_facility_and_is_counted_once(tmp_path):
    output_date, facilities = services.parse_school_register(_school_register(tmp_path / "s.json"))
    assert output_date == "2026-12-20"
    by_id = {item["facility_id"]: item for item in facilities}
    assert set(by_id) == {"100", "200", "400"}  # canteens and other kinds are out of scope
    assert by_id["100"]["capacity"] == 60 and len(by_id["100"]["places"]) == 2
    assert by_id["200"]["capacity"] is None and by_id["200"]["capacity_entries"] == 0


def test_health_places_are_classified_by_exact_care_field_and_kind(tmp_path):
    places = services.parse_nrpzs(_nrpzs(tmp_path / "n.csv"))
    assert sorted((p["register_id"], p["service_type"]) for p in places) == [
        ("1", "dentist"),
        ("1", "gp_adult"),
        ("2", "pharmacy"),
        ("3", "gynaecology"),
    ]


def test_addresses_use_epsg5514_and_reject_missing_coordinates(tmp_path):
    found, parts, invalid = services.load_addresses(
        _address_zip(tmp_path / "a.zip"), {"11", "21"}, "500001"
    )
    assert found["11"]["x"] == -500000 and found["11"]["y"] == -1100000
    assert found["21"]["municipality_code"] == "500002"
    assert parts == PARTS and invalid == 1


def _analyse(tmp_path):
    _, facilities = services.parse_school_register(_school_register(tmp_path / "s.json"))
    health = services.parse_nrpzs(_nrpzs(tmp_path / "n.csv"))
    codes = {p["address_code"] for f in facilities for p in f["places"] if p["address_code"]}
    codes |= {p["address_code"] for p in health if p["address_code"]}
    addresses, parts, _ = services.load_addresses(_address_zip(tmp_path / "a.zip"), codes, "500001")
    centroids = [
        {
            "municipality_part_code": "1001",
            "municipality_part_name": "Testov",
            "x_5514": -500050.0,
            "y_5514": -1100000.0,
            "status": Value.VALIDATED_WITH_LIMITATIONS,
        },
        {
            "municipality_part_code": "1002",
            "municipality_part_name": "Ves",
            "x_5514": -503000.0,
            "y_5514": -1100000.0,
            "status": Value.VALIDATED_WITH_LIMITATIONS,
        },
    ]
    return services.analyse(MUNICIPALITY, parts, centroids, facilities, health, addresses)


def test_analysis_counts_parts_finds_nearest_outside_and_never_geocodes(tmp_path):
    locations, counts, accessibility, capacity = _analyse(tmp_path)
    unmatched = [row for row in locations if not row["address_matched"]]
    assert {row["limitations"] for row in unmatched} == {
        "no_address_code_in_register",
        "address_code_not_in_ruian",
    }
    assert all(row.get("x_5514") is None for row in unmatched)
    health = services._coverage(locations, "nrpzs", "health", "Testov")
    assert health["records_unmatched"] == 1
    school = services._coverage(locations, "msmt_school_register", "school", "Testov")
    assert school["records_without_code"] == 1 and school["records_matched"] == 4
    assert school["unlocated_records_naming_municipality"] == 0
    assert all(row["name"] is None for row in locations if row["source_id"] == "nrpzs")
    count = {(r["geography_code"], r["service_type"]): r["registered_places"] for r in counts}
    assert count[("500001", "kindergarten")] == 2 and count[("1002", "kindergarten")] == 1
    assert count[("500001", "pharmacy")] == 0 and count[("500001", "gynaecology")] == 0
    access = {(r["municipality_part_code"], r["service_type"]): r for r in accessibility}
    pharmacy = access[("1002", "pharmacy")]
    assert pharmacy["nearest_in_municipality"] is False and pharmacy["distance_m"] == 500.0
    assert access[("1001", "gynaecology")]["status"] == Value.UNAVAILABLE
    by_id = {row["facility_id"]: row for row in capacity}
    assert (
        by_id["100"]["capacity"] == 60
        and by_id["100"]["part_allocation"] == "not_allocatable_between_places"
    )
    assert (
        by_id["200"]["status"] == Value.UNAVAILABLE and by_id["200"]["capacity"] is None
    )
    assert "400" not in by_id  # facility outside the municipality


def test_evidence_ids_are_unique_and_missing_capacity_stays_null(tmp_path):
    locations, counts, accessibility, capacity = _analyse(tmp_path)
    evidence = services.build_evidence(
        MUNICIPALITY,
        counts,
        accessibility,
        capacity,
        [],
        {"school": "s", "health": "h", "address": "a", "spatial": "sp"},
        {"school": "2026-12-20", "health": "2026-12", "address": "2026-11-30"},
    )
    ids = [item["id"] for item in evidence["findings"]]
    assert len(ids) == len(set(ids))
    missing = next(item for item in evidence["findings"] if item["id"].endswith("BASIC_SCHOOL-200"))
    assert missing["value"] is None and missing["status"] == Value.UNAVAILABLE


def test_part_centroid_is_dwelling_weighted_and_unavailable_without_dwellings(tmp_path):
    geopandas = pytest.importorskip("geopandas")
    from shapely.geometry import Point

    frame = geopandas.GeoDataFrame(
        {
            "building_part_code": ["1001", "1001", "1001", "1002"],
            "dwelling_count": [1.0, 3.0, None, 0.0],
        },
        geometry=[Point(0, 0), Point(4, 0), Point(100, 0), Point(9, 9)],
        crs=5514,
    )
    path = tmp_path / "points.parquet"
    frame.to_parquet(path)
    rows = {row["municipality_part_code"]: row for row in services.part_centroids(path, PARTS)}
    assert rows["1001"]["x_5514"] == 3.0 and rows["1001"]["dwellings_weight"] == 4
    assert rows["1002"]["status"] == Value.UNAVAILABLE


def test_run_writes_verified_checkpoint_and_reuses_it(tmp_path, monkeypatch):
    pytest.importorskip("geopandas")
    import geopandas
    from shapely.geometry import Point

    spatial_dir = tmp_path / "spatial" / "results" / "x"
    spatial_dir.mkdir(parents=True)
    geopandas.GeoDataFrame(
        {"building_part_code": ["1001", "1002"], "dwelling_count": [2.0, 1.0]},
        geometry=[Point(-500000, -1100000), Point(-503000, -1100000)],
        crs=5514,
    ).to_parquet(spatial_dir / "building_points.parquet")
    (spatial_dir / "registered_building_statistics.csv").write_text(
        "geography_level,geography_code\nmunicipality_part,1001\nmunicipality_part,1002\n",
        encoding="utf-8",
    )
    (tmp_path / "spatial" / "checkpoint.json").write_text(
        json.dumps({"result_directory": "results/x"})
    )
    candidate = {
        "kind": "spatial",
        "municipality": MUNICIPALITY,
        "fingerprint": "f" * 64,
        "contract_version": "1.2.0",
        "path": tmp_path / "spatial",
        "analytical_files": {"building_points.parquet": "0" * 64},
    }
    monkeypatch.setattr(services, "_resolve_spatial", lambda *args: candidate)
    sources = {
        "msmt_school_register": _school_register(tmp_path / "s.json"),
        "nrpzs_places_2026-12": _nrpzs(tmp_path / "n.csv"),
        "ruian_addresses_20261130": _address_zip(tmp_path / "a.zip"),
    }

    def acquire(name, spec, cache, *, offline=False, refresh=False):
        if name not in sources:
            return None, None, {"reason_class": "download_failed", "message": "missing"}
        path = sources[name]
        record = {
            "sha256": run_store.file_sha256(path),
            "url": spec["url"],
            "license": spec["license"],
        }
        return record, path, None

    monkeypatch.setattr(services.spatial_sources, "acquire_one", acquire)
    from datetime import date

    out = tmp_path / "runs" / "services"
    result, reused = services.run(
        "500001", out=out, cache=tmp_path / "cache", today=date(2026, 12, 20)
    )
    assert not reused and result["state"] == "complete_with_limitations"
    checkpoint, result_dir, files, analytical, execution = run_store.verify_checkpoint(out)
    assert set(analytical) == set(services.ANALYTICAL_OUTPUT_FILES)
    assert execution == "execution.json" and "execution.json" not in analytical
    again, reused = services.run(
        "500001", out=out, cache=tmp_path / "cache", today=date(2026, 12, 20)
    )
    assert reused and again["fingerprint"] == result["fingerprint"]
    (result_dir / "service_counts_by_part.csv").write_text("tampered", encoding="utf-8")
    third, reused = services.run(
        "500001", out=out, cache=tmp_path / "cache", today=date(2026, 12, 20)
    )
    assert not reused
    run_store.verify_checkpoint(out)
    validation = json.loads((Path(out) / third["result_directory"] / "validation.json").read_text())
    assert validation["reference_dates"]["address"] == "2026-11-30"
    # The unlocated gynaecology record names Testov: health counts are only a lower bound.
    with open(Path(out) / third["result_directory"] / "service_counts_by_part.csv") as handle:
        rows = list(csv.DictReader(handle))
    statuses = {(row["geography_level"], row["service_type"]): row["status"] for row in rows}
    assert statuses[("municipality", "gynaecology")] == Value.VALIDATED_WITH_LIMITATIONS
    assert statuses[("municipality", "pharmacy")] == Value.VALIDATED_WITH_LIMITATIONS
    assert statuses[("municipality", "kindergarten")] == Value.VALIDATED


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2026-12-20", "2026-12-20"),
        ("2026-12-20T03:00:00", "2026-12-20"),
        ("20.12.2026", None),
        ("2026-13-40", None),
        (None, None),
    ],
)
def test_register_output_date_is_normalised_or_unavailable(raw, expected):
    assert services._iso_date(raw) == expected
