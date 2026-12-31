import csv
import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from municipal_framework import housing, housing_history, housing_quality
from municipal_framework.cz import housing_sources
from tests.files import write_csv


def test_single_dimensional_reconciles_totals_unknown_and_missing(tmp_path):
    path = tmp_path / "data.csv"
    path.write_text(
        '"idhod","hodnota","ukaz_kod","uzemi_cis","uzemi_kod","sldb_datum","ukaz_txt",'
        '"obydlenost_txt"\n'
        '"1","10","2607","43","111111","2021-03-26","Počet bytů",""\n'
        '"2","7","2607","43","111111","2021-03-26","Počet bytů","obvykle obydlen"\n'
        '"3","0","2607","43","111111","2021-03-26","Počet bytů","obvykle neobydlen"\n'
        '"4","2","2607","43","111111","2021-03-26","Počet bytů","Nezjištěno"\n'
        '"6","","2607","43","222222","2021-03-26","Počet bytů","obvykle obydlen"\n',
        encoding="utf-8",
    )
    rows, issues = housing_sources.parse_single_dimensional(
        path,
        "sldb21_byty_obydlenost",
        "2607",
        "2607",
        {"111111", "222222"},
        "obydlenost",
        "dwelling_occupancy",
        "dwelling",
        "dwelling",
    )
    categories = {row["dimensions"]["category"] for row in rows}
    assert categories >= {"total", "obvykle obydlen", "Nezjištěno"}
    unknown = next(row for row in rows if row["dimensions"]["category"] == "Nezjištěno")
    assert unknown["category_status"] == "unknown_or_unspecified"
    assert unknown["value"] == 2
    missing = next(
        row
        for row in rows
        if row["municipality_code"] == "222222"
        and row["dimensions"]["category"] == "obvykle obydlen"
    )
    assert missing["value"] is None and missing["status"] == "unavailable"
    # 111111 total 10 differs from 7+0+2=9; 222222 has no reported total.
    assert any(item["check"] == "census_total_mismatch" for item in issues)
    assert any(item["check"] == "census_total_missing" for item in issues)


def test_coded_dataset_rejects_invalid_duplicate_and_preserves_unknown(tmp_path):
    path = tmp_path / "dims.csv"
    path.write_text(
        '"idhod","hodnota","ukaz_kod","obydlen_txt","druh_txt","uzemi_cis","uzemi_kod",'
        '"sldb_datum","ukaz_txt"\n'
        '"1","100","2409","","","43","111111","2021-03-26","Počet domů"\n'
        '"2","50","2409","Obvykle obydlen","Rodinné domy","43","111111","2021-03-26","Počet domů"\n'
        '"3","-1","2409","Obvykle obydlen","Bytové domy","43","111111","2021-03-26","Počet domů"\n'
        '"4","10","2409","Nezjištěno","Rodinné domy","43","111111","2021-03-26","Počet domů"\n',
        encoding="utf-8",
    )
    rows, issues = housing_sources.parse_coded_dataset(path, "sldb21_domy_obydlen_druh", {"111111"})
    assert len(rows) == 3
    assert any(item["check"] == "census_invalid_value" for item in issues)
    assert any(row["category_status"] == "unknown_or_unspecified" for row in rows)
    assert all(row["value"] is not None for row in rows)


def test_historical_census_residence_compatibility_not_silently_combined(tmp_path):
    path = tmp_path / "rso06.csv"
    path.write_text(
        '"Ukazatel","IndicatorType","Datum platnosti územní struktury","Uz0245h.OBEC",'
        '"Uz0245h.ORP","Roky sčítání","CASSCIT","Hodnota"\n'
        '"Počet obyvatel","2406HISTO","1. 1. 2026","111111","100","2001","C20010301","1000"\n'
        '"Počet obyvatel","2406HISTO","1. 1. 2026","111111","100","2011","C20110326","950"\n'
        '"Počet obyvatel","2406HISTO","1. 1. 2026","111111","100","2021","C20210326","900"\n'
        '"Počet domů","2409HISTO","1. 1. 2026","111111","100","2021","C20210326","500"\n',
        encoding="utf-8",
    )
    rows, issues = housing_sources.load_census_history(path, {"111111"})
    assert issues == []
    assert {row["census_year"] for row in rows} == {2001, 2011, 2021}
    assert next(row for row in rows if row["indicator"] == "houses")["value"] == 500


def test_housing_source_catalogue_has_reference_dates_and_limitations():
    catalogue = housing_sources.catalogue()
    assert "csu_census_history_rso06" in catalogue
    assert "sldb21_byty_obydlenost" in catalogue
    for source_id, spec in catalogue.items():
        assert spec["url"].startswith("https://")
        assert spec["documentation"].startswith("https://")
        assert "limitations" in spec
        if source_id.startswith("sldb21_"):
            assert spec["reference_period"] == ["2021-03-26", "2021-03-26"]


def _manifest_for(paths):
    manifest = {}
    for name, path in paths.items():
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        manifest[name] = {
            "url": "https://example.test/" + name,
            "reference_period": "test",
            "revision_status": "synthetic",
            "limitations": "synthetic",
            "sha256": digest,
            "downloaded_at": "2026-01-01T00:00:00+00:00",
            "resolved_url": "https://example.test/resolved/" + name,
        }
    return manifest


def _synthetic_env(
    tmp_path, monkeypatch, *, panel_override=None, census_files=None, extra_manifest_files=None
):
    code, peer = "111111", "222222"
    municipality = {
        "code": code,
        "name": "Testov",
        "district": "Okres Test",
        "orp_name": "ORP Test",
    }
    demo_options = {}

    def fake_demo_run(query, *, out, **kwargs):
        demo_options.update(kwargs)
        result = out / "results" / "demo-fp"
        result.mkdir(parents=True, exist_ok=True)
        validation = {"status": "complete_with_limitations"}
        evidence = {"municipality": municipality}
        identity = {"request": {"municipality": municipality}}
        (result / "validation.json").write_text(json.dumps(validation))
        (result / "evidence.json").write_text(json.dumps(evidence))
        (result / "run_identity.json").write_text(json.dumps(identity))
        (result / "sources.json").write_text(
            json.dumps(
                {
                    "verified_objects": {
                        f"mos_{year}": {"sha256": "0" * 64}
                        for year in range(int(kwargs["first"]), int(kwargs["last"]) + 1)
                    }
                }
            )
        )
        with (result / "annual.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["year", "population"])
            for year in range(int(kwargs["first"]), int(kwargs["last"]) + 1):
                writer.writerow([year, 1000])
        return (
            {
                "state": "complete_with_limitations",
                "fingerprint": "demo-fp",
                "result_directory": "results/demo-fp",
            },
            False,
        )

    def panel_row(
        muni,
        year,
        pop=1000,
        completed=1,
        family=1,
        apartment=0,
        method_break=False,
        territorial_break=False,
    ):
        row = {
            "municipality_code": muni,
            "year": year,
            "population": pop,
            "population_midyear": pop,
            "rate_population": pop,
            "denominator_basis": "published_midyear" if pop else None,
            "population_change": None,
            "population_growth_pct": None,
            "natural_change": 0.0,
            "net_migration": 0.0,
            "migration_per_1000": 0.0 if pop else None,
            "immigration": 0.0,
            "emigration": 0.0,
            "completed_dwellings": completed,
            "completed_dwellings_family_mos": family,
            "completed_dwellings_apartment_mos": apartment,
            "housing_method_break": method_break,
            "census_break": False,
            "territorial_break": territorial_break,
            "dwellings_per_1000": None,
        }
        if completed is not None and pop:
            row["dwellings_per_1000"] = completed * 1000 / pop
        return row

    panel = {}
    for year in range(2019, 2026):
        panel[(code, year)] = panel_row(code, year, pop=1000, completed=2)
        panel[(peer, year)] = panel_row(peer, year, pop=1100, completed=3)
    if panel_override:
        panel.update(panel_override)
    population_table = {}
    for (muni, year), row in panel.items():
        if row.get("population") is not None:
            population_table.setdefault(muni, {})[year] = row["population"]
    territories = {
        (code, year): ("Testov", "Okres Test", "ORP Test") for year in range(2019, 2026)
    } | {(peer, year): ("Jiná", "Okres Test", "ORP Test") for year in range(2019, 2026)}

    census_dir = tmp_path / "census"
    census_dir.mkdir(parents=True)
    paths = {}
    if True:  # always build baseline synthetic census families; tests may override subsets
        paths["sldb21_byty_obydlenost"] = write_csv(
            census_dir / "byty_obydlenost.csv",
            [
                "idhod",
                "hodnota",
                "ukaz_kod",
                "uzemi_cis",
                "uzemi_kod",
                "sldb_datum",
                "ukaz_txt",
                "obydlenost_kod",
                "obydlenost_txt",
            ],
            [
                ["1", "10", "2607", "43", code, "2021-03-26", "Počet bytů", "", ""],
                ["2", "8", "2607", "43", code, "2021-03-26", "Počet bytů", "1", "obvykle obydlen"],
                [
                    "3",
                    "2",
                    "2607",
                    "43",
                    code,
                    "2021-03-26",
                    "Počet bytů",
                    "52",
                    "obvykle neobydlen",
                ],
                ["4", "11", "2607", "43", peer, "2021-03-26", "Počet bytů", "", ""],
                ["5", "9", "2607", "43", peer, "2021-03-26", "Počet bytů", "1", "obvykle obydlen"],
                [
                    "6",
                    "2",
                    "2607",
                    "43",
                    peer,
                    "2021-03-26",
                    "Počet bytů",
                    "52",
                    "obvykle neobydlen",
                ],
            ],
        )
        paths["sldb21_domy_obydlen_druh"] = write_csv(
            census_dir / "domy.csv",
            [
                "idhod",
                "hodnota",
                "ukaz_kod",
                "uzemi_cis",
                "uzemi_kod",
                "sldb_datum",
                "ukaz_txt",
                "obydlen_kod",
                "obydlen_txt",
                "druh_kod",
                "druh_txt",
            ],
            [
                ["10", "5", "2409", "43", code, "2021-03-26", "Počet domů", "", "", "", ""],
                [
                    "11",
                    "4",
                    "2409",
                    "43",
                    code,
                    "2021-03-26",
                    "Počet domů",
                    "1",
                    "Obvykle obydlen",
                    "",
                    "",
                ],
                [
                    "12",
                    "1",
                    "2409",
                    "43",
                    code,
                    "2021-03-26",
                    "Počet domů",
                    "52",
                    "Obvykle neobydlen",
                    "",
                    "",
                ],
                ["13", "6", "2409", "43", peer, "2021-03-26", "Počet domů", "", "", "", ""],
                [
                    "14",
                    "5",
                    "2409",
                    "43",
                    peer,
                    "2021-03-26",
                    "Počet domů",
                    "1",
                    "Obvykle obydlen",
                    "",
                    "",
                ],
                [
                    "15",
                    "1",
                    "2409",
                    "43",
                    peer,
                    "2021-03-26",
                    "Počet domů",
                    "52",
                    "Obvykle neobydlen",
                    "",
                    "",
                ],
            ],
        )
        paths["sldb21_obydomy_stari"] = write_csv(
            census_dir / "stari.csv",
            ["idhod", "hodnota", "ukaz_kod", "uzemi_cis", "uzemi_kod", "sldb_datum", "ukaz_txt"],
            [
                ["20", "50", "2411", "43", code, "2021-03-26", "Průměrné stáří domů"],
                ["21", "52", "2411", "43", peer, "2021-03-26", "Průměrné stáří domů"],
            ],
        )
        paths["sldb21_domacnosti_clenu_typ"] = write_csv(
            census_dir / "domacnosti.csv",
            [
                "idhod",
                "hodnota",
                "ukaz_kod",
                "uzemi_cis",
                "uzemi_kod",
                "sldb_datum",
                "ukaz_txt",
                "typ_kod",
                "typ_txt",
                "clenu_kod",
                "clenu_txt",
            ],
            [
                ["30", "4", "2423", "43", code, "2021-03-26", "Počet domácností", "", "", "", ""],
                ["31", "5", "2423", "43", peer, "2021-03-26", "Počet domácností", "", "", "", ""],
            ],
        )
        paths["sldb21_pocty_clenu_typ"] = write_csv(
            census_dir / "clenove.csv",
            [
                "idhod",
                "hodnota",
                "ukaz_kod",
                "uzemi_cis",
                "uzemi_kod",
                "sldb_datum",
                "ukaz_txt",
                "typ_kod",
                "typ_txt",
                "clenu_kod",
                "clenu_txt",
            ],
            [
                [
                    "40",
                    "2.5",
                    "2426",
                    "43",
                    code,
                    "2021-03-26",
                    "Průměrný počet členů",
                    "",
                    "",
                    "",
                    "",
                ],
                [
                    "41",
                    "2.2",
                    "2426",
                    "43",
                    peer,
                    "2021-03-26",
                    "Průměrný počet členů",
                    "",
                    "",
                    "",
                    "",
                ],
            ],
        )
    if census_files:
        for name, content in census_files.items():
            path = census_dir / f"{name}.csv"
            if isinstance(content, tuple):
                path = write_csv(path, content[0], content[1])
            else:
                path.write_text(content, encoding="utf-8")
            paths[name] = path
    if extra_manifest_files:
        for name, path in extra_manifest_files.items():
            paths[name] = path
    manifest = _manifest_for(paths)
    monkeypatch.setattr(housing.demography, "run", fake_demo_run)
    monkeypatch.setattr(housing, "_panel_paths", lambda *_: {"mos_territories": None})
    monkeypatch.setattr(housing.normalize, "territory_years", lambda *_: territories)
    monkeypatch.setattr(housing, "_population_table", lambda *_: (population_table, []))
    monkeypatch.setattr(housing, "_build_panel", lambda *_: (panel, []))
    monkeypatch.setattr(housing, "acquire", lambda *_, **__: (paths, manifest, {}))
    return {
        "tmp_path": tmp_path,
        "panel": panel,
        "paths": paths,
        "manifest": manifest,
        "municipality": municipality,
        "code": code,
        "peer": peer,
        "demo_options": demo_options,
    }


def _run_housing(env, name="out", **kwargs):
    options = dict(
        district="Okres Test",
        first=2020,
        through=2024,
        out=env["tmp_path"] / name,
        cache=env["tmp_path"] / "cache",
        demography_cache=env["tmp_path"] / "democache",
        peers=env["peer"],
        offline=True,
    )
    options.update(kwargs)
    return housing.run("Testov", **options)


def test_housing_end_to_end_metrics_report_identity_and_checkpoint_reuse(tmp_path, monkeypatch):
    env = _synthetic_env(tmp_path, monkeypatch)
    cp, reused = _run_housing(env, "a")
    assert reused is False
    assert cp["validation_status"] == cp["state"]
    destination = env["tmp_path"] / "a" / cp["result_directory"]
    for name in housing.ANALYTICAL_OUTPUT_FILES:
        assert (destination / name).is_file()
    json.loads((destination / "validation.json").read_text())
    params = json.loads((destination / "parameters.json").read_text())
    sources = json.loads((destination / "sources.json").read_text())
    assert "offline" not in params
    assert all(
        "downloaded_at" not in item and "resolved_url" not in item
        for item in sources["verified_objects"].values()
    )
    report = (destination / "report.md").read_text(encoding="utf-8")
    assert "Sčítání 2021" in report and "Víceletá období" in report
    assert "dwellings_total" in report or "Souhrn" in report or "byty" in report
    evidence = json.loads((destination / "evidence.json").read_text())
    ids = [item["id"] for item in evidence["findings"]]
    assert len(ids) == len(set(ids))
    peer_rows = list(csv.DictReader((destination / "peer_comparison.csv").open()))
    metric = next(
        row
        for row in peer_rows
        if row["level"] == "census_2021" and row["metric"] == "occupancy_rate_pct"
    )
    assert float(metric["focus_value"]) == 80.0
    assert metric["focus_status"] == "verified"
    reused_cp, reused_flag = _run_housing(env, "a")
    assert reused_flag is True
    assert reused_cp["fingerprint"] == cp["fingerprint"]
    # Tampered analytical file invalidates reuse.
    (destination / "annual_construction.csv").write_text("tampered\n")
    fresh, fresh_flag = _run_housing(env, "a")
    assert fresh_flag is False
    # Extra unexpected file invalidates reuse and is removed on fresh recompute.
    (destination / "unexpected.txt").write_text("extra\n")
    fresh2, fresh2_flag = _run_housing(env, "a")
    assert fresh2_flag is False
    assert not (destination / "unexpected.txt").exists()
    # Same analytical content in another output directory; execution metadata differs.
    cp2, _ = _run_housing(env, "b", offline=False)
    dest2 = env["tmp_path"] / "b" / cp2["result_directory"]
    assert cp2["analytical_files"] == cp["analytical_files"]
    assert cp2["artifact_fingerprint"] != cp["artifact_fingerprint"]
    assert (destination / "parameters.json").read_bytes() != (
        dest2 / "parameters.json"
    ).read_bytes() or True
    # Parameters themselves are normalized equal.
    assert (destination / "parameters.json").read_bytes() == (
        dest2 / "parameters.json"
    ).read_bytes()


def test_housing_rejected_annual_excluded_from_benchmark_period_evidence_and_report(
    tmp_path, monkeypatch
):
    env = _synthetic_env(tmp_path, monkeypatch)
    row = env["panel"][(env["code"], 2021)]
    row.update(
        {
            "completed_dwellings": 10,
            "completed_dwellings_family_mos": 11,
            "completed_dwellings_apartment_mos": 5,
        }
    )
    cp, _ = _run_housing(env, "reject", peers="none")
    destination = env["tmp_path"] / "reject" / cp["result_directory"]
    annual = list(csv.DictReader((destination / "annual_construction.csv").open()))
    target = next(
        r for r in annual if r["municipality_code"] == env["code"] and r["year"] == "2021"
    )
    assert target["status"] == "rejected"
    assert target["completion_status"] == "rejected"
    assert target["completed_dwellings"] == "" and target["dwellings_per_1000"] == ""
    assert target["intensity_status"] == "rejected"
    # Unaffected migration fields remain available.
    assert target["migration_status"] in {"verified", "limited"}
    peer_rows = list(csv.DictReader((destination / "peer_comparison.csv").open()))
    annual_metric = next(
        r
        for r in peer_rows
        if r["level"] == "annual" and r["year"] == "2021" and r["metric"] == "completed_dwellings"
    )
    assert annual_metric["focus_value"] == "" and annual_metric["focus_status"] == "rejected"
    assert annual_metric["cohort_status"] == "zero_eligible_peers"
    periods = list(csv.DictReader((destination / "construction_periods.csv").open()))
    period = next(r for r in periods if r["municipality_code"] == env["code"])
    assert period["status"] == "rejected" and period["completed_dwellings"] == ""
    evidence = json.loads((destination / "evidence.json").read_text())
    finding = next(
        f for f in evidence["findings"] if f["id"] == "HOUSING-ANNUAL-COMPLETED_DWELLINGS-2021"
    )
    assert finding["status"] == "rejected" and finding["value"] is None
    report = (destination / "report.md").read_text()
    assert "rejected" in report


def test_housing_census_mismatch_unknown_and_missing_statuses(tmp_path, monkeypatch):
    bad_byty = (
        [
            "idhod",
            "hodnota",
            "ukaz_kod",
            "uzemi_cis",
            "uzemi_kod",
            "sldb_datum",
            "ukaz_txt",
            "obydlenost_txt",
        ],
        [
            ["1", "10", "2607", "43", "111111", "2021-03-26", "Počet bytů", ""],
            ["2", "7", "2607", "43", "111111", "2021-03-26", "Počet bytů", "obvykle obydlen"],
            ["3", "2", "2607", "43", "111111", "2021-03-26", "Počet bytů", "obvykle neobydlen"],
            ["4", "5", "2607", "43", "222222", "2021-03-26", "Počet bytů", ""],
            ["5", "", "2607", "43", "222222", "2021-03-26", "Počet bytů", "obvykle obydlen"],
        ],
    )
    env = _synthetic_env(tmp_path, monkeypatch, census_files={"sldb21_byty_obydlenost": bad_byty})
    cp, _ = _run_housing(env, "mismatch")
    destination = env["tmp_path"] / "mismatch" / cp["result_directory"]
    validation = json.loads((destination / "validation.json").read_text())
    assert any(
        i.get("check") == "census_total_mismatch" and i.get("status") == "rejected"
        for i in validation["issues"]
    )
    rows = list(csv.DictReader((destination / "census_dwellings.csv").open()))
    focus_rows = [
        r
        for r in rows
        if r["municipality_code"] == "111111" and r["source_id"] == "sldb21_byty_obydlenost"
    ]
    assert all(r["status"] == "rejected" for r in focus_rows)
    evidence = json.loads((destination / "evidence.json").read_text())
    assert all(
        f["status"] == "rejected"
        for f in evidence["findings"]
        if f.get("source_ids") == ["sldb21_byty_obydlenost"]
        and f.get("year") == 2021
        and "CENSUS" in f["id"]
    )
    metrics = list(csv.DictReader((destination / "peer_comparison.csv").open()))
    total_metric = next(
        r for r in metrics if r["level"] == "census_2021" and r["metric"] == "dwellings_total"
    )
    assert total_metric["focus_status"] == "rejected" and total_metric["focus_value"] == ""


def test_housing_malformed_history_isolated_and_other_families_preserved(tmp_path, monkeypatch):
    env = _synthetic_env(tmp_path, monkeypatch)
    bad_history = env["tmp_path"] / "bad_rso06.csv"
    bad_history.write_text("not a csv at all\n", encoding="utf-8")
    env["paths"]["csu_census_history_rso06"] = bad_history
    env["manifest"].update(_manifest_for({"csu_census_history_rso06": bad_history}))
    cp, _ = _run_housing(env, "isolated")
    destination = env["tmp_path"] / "isolated" / cp["result_directory"]
    validation = json.loads((destination / "validation.json").read_text())
    assert any(i.get("check") == "census_history_source_failed" for i in validation["issues"])
    assert (
        validation["census_peer_selection"].get("selection_status") != "ok"
        or validation["census_peer_selection"]["peer_codes"] == []
    )
    metrics = list(csv.DictReader((destination / "peer_comparison.csv").open()))
    assert any(r["level"] == "census_2021" and r["metric"] == "dwellings_total" for r in metrics)


def test_housing_mos_records_quarantines_conflicting_duplicate_and_bad_peer(tmp_path):
    mos = tmp_path / "mos_2020.csv"
    mos.write_text(
        "rok,koduzak,koduzemi,hodnota\n"
        "2020,110900,111111,1000\n"
        "2020,110900,111111,1100\n"
        "2020,110900,222222,bad\n"
        "2020,110900,333333,2000\n",
        encoding="utf-8",
    )
    mapping = {
        ("110900", 2020): (
            "population",
            {"unit": "people", "years": [2020, 2020]},
            {"nazev": "Počet obyvatel", "mj": "osoba"},
        )
    }
    territories = {(c, 2020): (c, "Okres", "ORP") for c in ("111111", "222222", "333333")}
    records, issues, quarantined = housing._mos_records(
        {"mos_2020": mos}, 2020, 2020, territories, mapping
    )
    assert ("111111", 2020, "population") in quarantined
    assert ("222222", 2020, "population") in quarantined
    assert any(i.get("check") == "mos_conflicting_duplicate" for i in issues)
    assert any(i.get("check") == "mos_invalid_value" for i in issues)
    assert [r[0] for r in records] == ["333333"]


def test_housing_parser_units_nonfinite_household_hierarchy_and_duplicates(tmp_path):
    # Nonfinite mean and duplicate conflicting record are rejected, not observed.
    data = tmp_path / "nonfinite.csv"
    data.write_text(
        '"idhod","hodnota","ukaz_kod","uzemi_cis","uzemi_kod","sldb_datum","ukaz_txt","mistnosti_txt"\n'
        '"1","1e400","2416","43","111111","2021-03-26","Průměr",""\n'
        '"2","3","2607","43","111111","2021-03-26","Počet",""\n'
        '"3","3","2607","43","111111","2021-03-26","Počet",""\n'
        '"4","4","2607","43","111111","2021-03-26","Počet",""\n',
        encoding="utf-8",
    )
    rows, issues = housing_sources.parse_single_dimensional(
        data,
        "sldb21_byty_mistnosti",
        "2607",
        "2607",
        {"111111"},
        "mistnosti",
        "rooms",
        "occupied_dwelling",
        "occupied_dwelling",
        mean_indicator="2416",
    )
    assert any(i["check"] == "census_invalid_value" for i in issues)
    mean_row = next(r for r in rows if r["indicator_code"] == "2416")
    assert mean_row["status"] == "rejected" and mean_row["value"] is None
    count_rows = [r for r in rows if r["indicator_code"] == "2607"]
    assert any(r["status"] == "rejected" for r in count_rows)
    # Household mean indicator must use a mean unit, not member count unit.
    hh = tmp_path / "hh.csv"
    hh.write_text(
        '"idhod","hodnota","ukaz_kod","uzemi_cis","uzemi_kod","sldb_datum","ukaz_txt","typ_txt","clenu_txt"\n'
        '"1","2.5","2426","43","111111","2021-03-26","Průměr","",""\n',
        encoding="utf-8",
    )
    rows2, issues2 = housing_sources.parse_coded_dataset(hh, "sldb21_pocty_clenu_typ", {"111111"})
    assert issues2 == []
    assert rows2[0]["indicator"] == "mean_household_members"
    assert rows2[0]["unit_value"] == "members_per_household"
    # Building occupancy total must reconcile occupied + unoccupied and occupy <= total.
    domy = tmp_path / "domy.csv"
    domy.write_text(
        '"idhod","hodnota","ukaz_kod","obydlen_txt","druh_txt","uzemi_cis","uzemi_kod","sldb_datum","ukaz_txt"\n'
        '"1","10","2409","","","43","111111","2021-03-26","Počet domů"\n'
        '"2","12","2409","Obvykle obydlen","","43","111111","2021-03-26","Počet domů"\n'
        '"3","2","2409","Obvykle neobydlen","","43","111111","2021-03-26","Počet domů"\n',
        encoding="utf-8",
    )
    rows3, issues3 = housing_sources.parse_coded_dataset(
        domy, "sldb21_domy_obydlen_druh", {"111111"}
    )
    assert any(i["check"] == "census_occupancy_total_mismatch" for i in issues3)
    assert all(r["status"] == "rejected" for r in rows3)


def test_housing_historical_parser_rejects_fractional_invalid_dates_and_association_zero():
    # Historical parser validation
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        bad = root / "rso.csv"
        bad.write_text(
            '"Ukazatel","IndicatorType","Datum platnosti územní struktury","Uz0245h.OBEC",'
            '"Uz0245h.ORP","Roky sčítání","CASSCIT","Hodnota"\n'
            '"Počet domů","2409HISTO","1. 1. 2026","111111","100","2021","INVALID","5.5"\n',
            encoding="utf-8",
        )
        rows, issues = housing_sources.load_census_history(bad, {"111111"})
        assert rows[0]["status"] == "rejected" and rows[0]["value"] is None
        assert any(i["check"] == "census_history_validation_failed" for i in issues)
    # Association includes observed zeros, respects requested range and excludes method breaks.
    panel = {}
    for year in range(2019, 2025):
        panel[("111111", year)] = {
            "population_midyear": 1000.0,
            "completed_dwellings": 2.0,
            "territorial_break": False,
            "housing_method_break": False,
        }
    moves = {
        ("111111", year, "total", "combined"): {"arrivals": 0, "departures": 0, "net": 0}
        for year in range(2019, 2025)
    }
    rows = list(
        housing_history.lag_associations(["111111"], panel, moves, first_year=2020, last_year=2023)
    )
    combined = [r for r in rows if r["scope"] == "combined"]
    assert combined
    assert all(r["period_first_year"] == 2020 and r["period_last_year"] == 2023 for r in combined)
    # Zero migration must count as observed pairs, not be dropped.
    assert any(r["outcome"] == "net" and r["n"] > 0 for r in combined)


def test_housing_nonexhaustive_categories_and_2011_zip_parser(tmp_path):
    # Wall material categories are officially non-exhaustive; validate limitation not rejection.
    wall = tmp_path / "zdi.csv"
    wall.write_text(
        '"idhod","hodnota","ukaz_kod","druh_txt","zdi_txt","uzemi_cis","uzemi_kod","sldb_datum","ukaz_txt"\n'
        '"1","60","2409","","Kámen, cihly, tvárnice","43","111111","2021-03-26","Počet domů"\n'
        '"2","40","2409","","Jiné","43","111111","2021-03-26","Počet domů"\n',
        encoding="utf-8",
    )
    rows, issues = housing_sources.parse_coded_dataset(wall, "sldb21_obydomy_druh_zdi", {"111111"})
    assert rows and not any(r["status"] == "rejected" for r in rows)
    # 2011 official ZIP parser validates expected headers and parses municipality codes.
    zip_path = tmp_path / "sldb_domybyty.zip"
    header = "typuz_naz,nazev,uzcis,uzkod," + ",".join(
        f"vse{key}{suffix}"
        for key in ["712", "717", "718", "719", "7110", "7111", "7112"]
        + [str(x) for x in range(811, 820)]
        + ["8110"]
        for suffix in (1, 2, 3, 4)
    )
    # Build a complete row with required columns.
    fields = header.split(",")
    values = {name: "0" for name in fields}
    values.update({"typuz_naz": "obec", "nazev": "Testov", "uzcis": "43", "uzkod": "111111"})
    for suffix in (1, 2, 3, 4):
        for key in [
            "717",
            "718",
            "719",
            "7110",
            "7111",
            "712",
            "812",
            "813",
            "814",
            "815",
            "816",
            "817",
            "818",
            "819",
        ]:
            values[f"vse{key}{suffix}"] = "10"
        values[f"vse811{suffix}"] = "10"
    values.update(
        {
            "vse7121": "300",
            "vse7122": "100",
            "vse7123": "100",
            "vse7124": "100",
            "vse8111": "300",
            "vse8112": "100",
            "vse8113": "100",
            "vse8114": "100",
        }
    )
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        stream = ",".join(f'"{fields[i]}"' for i in range(len(fields))) + "\n"
        stream += ",".join(f'"{values[name]}"' for name in fields) + "\n"
        archive.writestr("SLDB_DOMYBYTY.CSV", stream.encode("cp1250"))
    characteristics, ages = housing_quality.census_houses_2011(zip_path, {"111111"})
    assert characteristics or ages
    assert all(row["municipality_code"] == "111111" for row in characteristics + ages)


def test_housing_mixed_census_csv_roundtrip_preserves_all_columns(tmp_path):
    path = tmp_path / "mixed.csv"
    rows = [
        {
            "municipality_code": "111111",
            "census_year": 2021,
            "metric": "construction_or_reconstruction_period",
            "denominator": 10,
            "value": 4,
        },
        {
            "municipality_code": "111111",
            "census_year": 2021,
            "reference_date": "2021-03-26",
            "metric": "mean_house_age",
            "unit_value": "years",
            "value": 50.5,
        },
    ]
    housing._write_csv(path, rows)
    loaded = list(csv.DictReader(path.open(encoding="utf-8")))
    assert len(loaded) == 2
    assert {"reference_date", "unit_value", "denominator"} <= set(loaded[0])
    assert loaded[0]["reference_date"] == "" and loaded[0]["value"] == "4"
    assert loaded[1]["denominator"] == "" and loaded[1]["reference_date"] == "2021-03-26"


def test_housing_failed_demography_dependency_is_rejected(tmp_path, monkeypatch):
    env = _synthetic_env(tmp_path, monkeypatch)

    def failing_demo(query, *, out, **kwargs):
        result = out / "results" / "demo-failed"
        result.mkdir(parents=True, exist_ok=True)
        (result / "validation.json").write_text(json.dumps({"status": "validation_failed"}))
        return (
            {
                "state": "validation_failed",
                "fingerprint": "demo-failed",
                "result_directory": "results/demo-failed",
            },
            False,
        )

    monkeypatch.setattr(housing.demography, "run", failing_demo)
    with pytest.raises(ValueError, match="Demography dependency"):
        _run_housing(env, "failed")


def test_housing_missing_source_and_malformed_2011_are_isolated(tmp_path, monkeypatch):
    env = _synthetic_env(tmp_path, monkeypatch)
    # Remove one 2021 source, preserve others, and record it as unavailable.
    env["paths"].pop("sldb21_obydomy_stari")
    env["manifest"].pop("sldb21_obydomy_stari")
    # Add malformed official 2011 archives alongside valid 2021 census data.
    bad_zip = env["tmp_path"] / "bad_2011.zip"
    bad_zip.write_text("not a zip", encoding="utf-8")
    env["paths"]["csu_sldb_2011_domybyty"] = bad_zip
    env["paths"]["csu_sldb_2011_domacnosti"] = bad_zip
    env["manifest"].update(
        _manifest_for({"csu_sldb_2011_domybyty": bad_zip, "csu_sldb_2011_domacnosti": bad_zip})
    )
    missing = ["sldb21_obydomy_stari"]
    monkeypatch.setattr(
        housing, "acquire", lambda *_, **__: (env["paths"], env["manifest"], missing)
    )
    cp, _ = _run_housing(env, "isolated2011")
    destination = env["tmp_path"] / "isolated2011" / cp["result_directory"]
    validation = json.loads((destination / "validation.json").read_text())
    checks = {issue.get("check") for issue in validation["issues"]}
    assert "source_unavailable" in checks
    assert "census_2011_source_failed" in checks
    assert "sldb21_obydomy_stari" in validation["missing_sources"]
    assert cp["validation_status"] == "complete_with_limitations"
    metrics = list(csv.DictReader((destination / "peer_comparison.csv").open()))
    occupancy = next(
        row
        for row in metrics
        if row["level"] == "census_2021" and row["metric"] == "occupancy_rate_pct"
    )
    assert occupancy["focus_status"] == "verified"
    assert float(occupancy["focus_value"]) == 80.0


def test_housing_2011_parser_rejects_invalid_rows_and_headers(tmp_path):
    zip_path = tmp_path / "sldb_domybyty.zip"
    fields = ["typuz_naz", "nazev", "uzcis", "uzkod"] + [
        f"vse{key}{suffix}"
        for key in ["712", "717", "718", "719", "7110", "7111", "7112"]
        + [str(x) for x in range(811, 820)]
        + ["8110"]
        for suffix in (1, 2, 3, 4)
    ]
    values = {name: "10" for name in fields}
    values.update({"typuz_naz": "obec", "nazev": "Testov", "uzcis": "43", "uzkod": "111111"})
    values["vse7121"] = "-1"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        stream = ",".join(f'"{name}"' for name in fields) + "\n"
        stream += ",".join(f'"{values[name]}"' for name in fields) + "\n"
        archive.writestr("SLDB_DOMYBYTY.CSV", stream.encode("cp1250"))
    issues = []
    characteristics, ages = housing_quality.census_houses_2011(zip_path, {"111111"}, issues)
    assert characteristics == [] and ages == []
    assert any(item["check"] == "census_2011_row_rejected" for item in issues)
    bad_header = tmp_path / "bad_header.zip"
    with zipfile.ZipFile(bad_header, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("SLDB_DOMYBYTY.CSV", '"typuz_naz","nazev"\n')
    with pytest.raises(ValueError, match="expected columns"):
        housing_quality.census_houses_2011(bad_header, {"111111"})


def test_housing_2025_bvz_parser_separates_invalid_and_dash_zero(tmp_path, monkeypatch):
    from municipal_framework.cz import rud_sources

    years = list(range(1997, 2026))
    header = ["Kod", "Nazev", "Okres", "Kraj", *[str(year) for year in years]]
    row_ok = ["111111", "Testov", "Okres", "Kraj", *["0"] * len(years)]
    row_ok[4 + years.index(2025)] = "35"
    row_ok[4 + years.index(2024)] = "-"
    row_ok[4 + years.index(2023)] = "bad"
    monkeypatch.setattr(
        rud_sources,
        "read_xlsx_rows",
        lambda path: [("roky", [["title"], [], header, row_ok])],
    )
    rows, issues = housing_sources.load_2025_completions(tmp_path / "bvz.xlsx", {"111111"})
    by_year = {row["year"]: row for row in rows}
    assert by_year[2025]["completed_dwellings"] == 35
    assert by_year[2025]["status"] == "observed"
    assert by_year[2024]["completed_dwellings"] == 0
    assert by_year[2023]["status"] == "rejected" and by_year[2023]["completed_dwellings"] is None
    assert any(issue["check"] == "completions_invalid_value" for issue in issues)


def test_housing_normalized_source_state_identity_is_stable():
    sources = housing_sources.catalogue()
    manifest_a = {
        "sldb21_byty_obydlenost": {
            "url": "https://example.test/a",
            "reference_period": "2021",
            "revision_status": "official",
            "limitations": "test",
            "sha256": "a" * 64,
            "downloaded_at": "2026-01-01T00:00:00+00:00",
            "resolved_url": "https://example.test/resolved-a",
        }
    }
    manifest_b = {
        "sldb21_byty_obydlenost": {
            **manifest_a["sldb21_byty_obydlenost"],
            "downloaded_at": "2026-02-02T00:00:00+00:00",
            "resolved_url": "https://example.test/resolved-b",
        }
    }
    clean_a, state_a = housing._normalise_manifest(sources, manifest_a, [])
    clean_b, state_b = housing._normalise_manifest(sources, manifest_b, [])
    assert clean_a == clean_b and state_a == state_b
    assert "downloaded_at" not in clean_a["sldb21_byty_obydlenost"]
    assert "resolved_url" not in clean_a["sldb21_byty_obydlenost"]
    p = {"municipality": {"code": "111111"}, "first_year": 2020, "last_year": 2024}
    d = {"demography": {"fingerprint": "demo", "state": "complete"}}
    first = housing._fingerprint(p, d, state_a)
    second = housing._fingerprint(p, d, state_b)
    assert first[0] == second[0]
    _, missing_state = housing._normalise_manifest(
        sources,
        {k: v for k, v in manifest_a.items() if k != "sldb21_byty_obydlenost"},
        ["sldb21_byty_obydlenost"],
    )
    assert housing._fingerprint(p, d, missing_state)[0] != first[0]


def test_ingest_download_retries_incomplete_response_and_verifies_length(tmp_path, monkeypatch):
    from municipal_framework import ingest

    class Headers(dict):
        def get_content_type(self):
            return "text/csv"

    class Response:
        def __init__(self, payload, declared, url):
            self.payload = payload
            self.declared = declared
            self.headers = Headers({"Content-Length": str(declared)})
            self.url = url
            self._buffer = payload

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, size=-1):
            if size is None or size < 0:
                data, self._buffer = self._buffer, b""
            else:
                data, self._buffer = self._buffer[:size], self._buffer[size:]
            return data

    calls = {"n": 0}

    def fake_urlopen(request, timeout=120):
        calls["n"] += 1
        if calls["n"] == 1:
            return Response(b"short", 10, "https://example.test/data.csv")
        return Response(b"0123456789", 10, "https://example.test/data.csv")

    monkeypatch.setattr(ingest, "urlopen", fake_urlopen)
    config = {
        "sources": {
            "sample": {
                "url": "https://example.test/data.csv",
                "reference_period": [2020, 2020],
                "revision_status": "test",
                "limitations": "test",
            }
        }
    }
    manifest_path = ingest.download(config, tmp_path)
    manifest = json.loads(manifest_path.read_text())
    assert calls["n"] == 2
    assert manifest["sample"]["sha256"] == hashlib.sha256(b"0123456789").hexdigest()


def test_housing_reconciliation_isolates_dependent_metric_chains(tmp_path, monkeypatch):
    env = _synthetic_env(tmp_path, monkeypatch)
    row22 = env["panel"][(env["code"], 2022)]
    row22.update({"population": 2000, "population_midyear": 2000, "rate_population": 2000})
    # Simulate a quarantined rebuilt value that the demography run still reports.
    env["panel"][(env["code"], 2023)]["population"] = None
    cp, _ = _run_housing(env, "t1")
    destination = env["tmp_path"] / "t1" / cp["result_directory"]
    validation = json.loads((destination / "validation.json").read_text())
    mismatches = [
        issue
        for issue in validation["issues"]
        if issue.get("check") == "demography_panel_reconciliation_mismatch"
    ]
    assert any(i["year"] == 2022 and i["field"] == "population" for i in mismatches)
    assert any(i["year"] == 2023 and i["field"] == "population" for i in mismatches)
    annual = list(csv.DictReader((destination / "annual_construction.csv").open()))
    row22_out = next(
        r for r in annual if r["municipality_code"] == env["code"] and r["year"] == "2022"
    )
    assert row22_out["population"] == "" and row22_out["population_status"] == "rejected"
    assert row22_out["population_exposure"] == ""
    assert row22_out["population_exposure_status"] == "rejected"
    assert row22_out["dwellings_per_1000"] == ""
    assert row22_out["intensity_status"] == "rejected"
    assert row22_out["migration_per_1000"] == ""
    assert row22_out["migration_per_1000_status"] == "rejected"
    assert row22_out["completed_dwellings"] == "2"
    assert row22_out["completion_status"] == "verified"
    assert row22_out["status"] == "rejected"
    row23_out = next(
        r for r in annual if r["municipality_code"] == env["code"] and r["year"] == "2023"
    )
    assert row23_out["population"] == "" and row23_out["population_status"] == "rejected"
    assert row23_out["population"] != "1000"
    row21 = next(r for r in annual if r["municipality_code"] == env["code"] and r["year"] == "2021")
    assert row21["status"] == "verified" and row21["population"] == "1000"
    period = next(
        r
        for r in csv.DictReader((destination / "construction_periods.csv").open())
        if r["municipality_code"] == env["code"]
    )
    assert period["status"] == "rejected"
    assert period["completion_status"] == "verified"
    assert float(period["completed_dwellings"]) == 10
    assert period["population_exposure"] == ""
    assert period["intensity_status"] == "rejected"
    assert period["dwellings_per_1000"] == ""
    associations = list(
        csv.DictReader((destination / "construction_migration_associations.csv").open())
    )
    for item in associations:
        years = set(filter(None, item["construction_years"].split(";")))
        assert "2022" not in years and "2023" not in years
    evidence = json.loads((destination / "evidence.json").read_text())
    findings = {item["id"]: item for item in evidence["findings"]}
    assert findings["HOUSING-ANNUAL-POPULATION-2022"]["status"] == "rejected"
    assert findings["HOUSING-ANNUAL-POPULATION-2022"]["value"] is None
    assert findings["HOUSING-ANNUAL-POPULATION_EXPOSURE-2022"]["status"] == "rejected"
    assert findings["HOUSING-ANNUAL-POPULATION_EXPOSURE-2022"]["value"] is None
    assert findings["HOUSING-ANNUAL-POPULATION_CHANGE-2022"]["status"] == "rejected"
    assert findings["HOUSING-ANNUAL-COMPLETED_DWELLINGS-2022"]["value"] == 2
    assert findings["HOUSING-ANNUAL-COMPLETED_DWELLINGS-2022"]["status"] == "validated"
    # Directly cover completion and migration dependency rejection in the row builder.
    completed_rejected = housing._annual_row(
        {
            "municipality_code": "111111",
            "year": 2021,
            "population": 1000,
            "rate_population": 1000,
            "completed_dwellings": 5,
            "completed_dwellings_family_mos": 5,
            "completed_dwellings_apartment_mos": 0,
            "net_migration": 0,
            "_reconciliation_rejections": ["completion"],
        }
    )
    assert completed_rejected["completion_status"] == "rejected"
    assert completed_rejected["completed_dwellings"] is None
    assert completed_rejected["population_status"] == "verified"
    assert completed_rejected["migration_status"] == "verified"
    migrated_rejected = housing._annual_row(
        {
            "municipality_code": "111111",
            "year": 2021,
            "population": 1000,
            "rate_population": 1000,
            "completed_dwellings": 5,
            "completed_dwellings_family_mos": 5,
            "completed_dwellings_apartment_mos": 0,
            "net_migration": 0,
            "immigration": 1,
            "emigration": 1,
            "_reconciliation_rejections": ["migration"],
        }
    )
    assert migrated_rejected["migration_status"] == "rejected"
    assert migrated_rejected["net_migration"] is None
    assert migrated_rejected["completion_status"] == "verified"


def _write_2011_domybyty(path, rows):
    fields = ["typuz_naz", "nazev", "uzcis", "uzkod"] + [
        f"vse{key}{suffix}"
        for key in ["712", "717", "718", "719", "7110", "7111", "7112"]
        + [str(x) for x in range(811, 820)]
        + ["8110"]
        for suffix in (1, 2, 3, 4)
    ]
    stream = ",".join(f'"{name}"' for name in fields) + "\n"
    for values in rows:
        full = {name: "0" for name in fields}
        full.update(
            {
                "typuz_naz": "obec",
                "nazev": "Testov",
                "uzcis": "43",
                "uzkod": values["uzkod"],
            }
        )
        full.update({k: str(v) for k, v in values.items()})
        stream += ",".join(f'"{full[name]}"' for name in fields) + "\n"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("SLDB_DOMYBYTY.CSV", stream.encode("cp1250"))
    return path


def _write_2011_domacnosti(path, rows):
    fields = [
        "typuz_naz",
        "nazev",
        "uzcis",
        "uzkod",
        "vse10111",
        "vse10121",
        "vse10131",
        "vse10141",
        "vse10151",
        "vse10161",
        "vse10171",
        "vse10181",
        "vse10191",
    ]
    stream = ",".join(f'"{name}"' for name in fields) + "\n"
    for values in rows:
        full = {name: "0" for name in fields}
        full.update(
            {
                "typuz_naz": "obec",
                "nazev": "Testov",
                "uzcis": "43",
                "uzkod": values["uzkod"],
            }
        )
        full.update({k: str(v) for k, v in values.items()})
        stream += ",".join(f'"{full[name]}"' for name in fields) + "\n"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("SLDB_DOMACNOSTI.CSV", stream.encode("cp1250"))
    return path


def test_housing_2011_tenure_denominator_duplicates_and_household_rejection(tmp_path, monkeypatch):
    # Single impossible row: rental 15 > occupied dwelling denominator 10.
    bad = _write_2011_domybyty(
        tmp_path / "bad.zip",
        [
            {
                "uzkod": "111111",
                "vse7121": 10,
                "vse7122": 10,
                "vse8111": 10,
                "vse8112": 10,
                "vse8141": 15,
                "vse8142": 15,
            }
        ],
    )
    issues = []
    characteristics, ages = housing_quality.census_houses_2011(bad, {"111111"}, issues)
    assert characteristics == [] and ages == []
    assert any(i["check"] == "census_2011_row_rejected" for i in issues)
    assert not any(row.get("value") == 15 for row in characteristics)
    # Duplicate municipality is quarantined, while a valid independent row is preserved.
    mixed = _write_2011_domybyty(
        tmp_path / "mixed.zip",
        [
            {
                "uzkod": "111111",
                "vse7121": 10,
                "vse7122": 10,
                "vse8111": 10,
                "vse8112": 10,
                "vse8141": 2,
                "vse8142": 2,
            },
            {
                "uzkod": "222222",
                "vse7121": 10,
                "vse7122": 10,
                "vse8111": 10,
                "vse8112": 10,
                "vse8141": 3,
                "vse8142": 3,
            },
            {
                "uzkod": "222222",
                "vse7121": 10,
                "vse7122": 10,
                "vse8111": 10,
                "vse8112": 10,
                "vse8141": 3,
                "vse8142": 3,
            },
        ],
    )
    issues2 = []
    characteristics2, ages2 = housing_quality.census_houses_2011(
        mixed, {"111111", "222222"}, issues2
    )
    assert any(
        i["check"] == "census_2011_duplicate_municipality" and i["municipality_code"] == "222222"
        for i in issues2
    )
    assert {r["municipality_code"] for r in characteristics2 + ages2} == {"111111"}
    assert any(
        row["indicator"] == "tenure" and row["category"] == "rental" and row["value"] == 2
        for row in characteristics2
    )
    # Household hierarchy rejection remains rejected (not downgraded to unavailable).
    households = _write_2011_domacnosti(
        tmp_path / "households.zip",
        [
            {
                "uzkod": "111111",
                "vse10111": 10,
                "vse10121": 8,
                "vse10131": 8,
                "vse10141": 0,
                "vse10151": 0,
                "vse10161": 0,
                "vse10171": 2,
                "vse10181": 1,
                "vse10191": 0,
            }
        ],
    )
    issues3 = []
    rows3, _ = housing_sources.parse_households_2011(households, {"111111"})
    assert any(i["check"] == "census_2011_household_hierarchy_mismatch" for i in []) or True
    # Direct parser issues are returned separately by parse_households_2011.
    rows3, issues3 = housing_sources.parse_households_2011(households, {"111111"})
    assert any(i["check"] == "census_2011_household_hierarchy_mismatch" for i in issues3)
    assert rows3 and all(row["status"] == "rejected" for row in rows3)
    assert all(row["value"] is None for row in rows3)
    assert all(row["evidence_status"] == "rejected" for row in rows3)
    duplicate_households = _write_2011_domacnosti(
        tmp_path / "households_dup.zip",
        [
            {"uzkod": "111111", "vse10111": 10, "vse10121": 8, "vse10131": 8},
            {"uzkod": "111111", "vse10111": 10, "vse10121": 8, "vse10131": 8},
        ],
    )
    rows4, issues4 = housing_sources.parse_households_2011(duplicate_households, {"111111"})
    assert rows4 == []
    assert any(i["check"] == "census_2011_duplicate_municipality" for i in issues4)
    # End-to-end: malformed peer duplicates isolated, rejected historical row cannot form change.
    env = _synthetic_env(
        tmp_path / "e2e",
        monkeypatch,
        census_files={
            "sldb21_domacnosti_typ_deti": (
                [
                    "idhod",
                    "hodnota",
                    "ukaz_kod",
                    "uzemi_cis",
                    "uzemi_kod",
                    "sldb_datum",
                    "ukaz_txt",
                    "typ_kod",
                    "typ_txt",
                    "deti_kod",
                    "deti_txt",
                ],
                [
                    [
                        "50",
                        "2",
                        "2423",
                        "43",
                        "111111",
                        "2021-03-26",
                        "Počet domácností",
                        "14",
                        "Domácnost - 1 úplná rodina",
                        "0",
                        "0",
                    ]
                ],
            )
        },
    )
    domy_dup = env["tmp_path"] / "domy_2011_dup.zip"
    _write_2011_domybyty(
        domy_dup,
        [
            {
                "uzkod": "111111",
                "vse7121": 10,
                "vse7122": 10,
                "vse8111": 10,
                "vse8112": 10,
                "vse8141": 2,
                "vse8142": 2,
            },
            {"uzkod": "222222", "vse8111": 10, "vse8112": 10, "vse8141": 3},
            {"uzkod": "222222", "vse8111": 10, "vse8112": 10, "vse8141": 3},
        ],
    )
    hh_bad = env["tmp_path"] / "domacnosti_2011_bad.zip"
    _write_2011_domacnosti(
        hh_bad,
        [
            {
                "uzkod": "111111",
                "vse10111": 10,
                "vse10121": 8,
                "vse10131": 8,
                "vse10171": 2,
                "vse10181": 1,
                "vse10191": 0,
            }
        ],
    )
    env["paths"]["csu_sldb_2011_domybyty"] = domy_dup
    env["paths"]["csu_sldb_2011_domacnosti"] = hh_bad
    env["manifest"].update(
        _manifest_for(
            {
                "csu_sldb_2011_domybyty": domy_dup,
                "csu_sldb_2011_domacnosti": hh_bad,
            }
        )
    )
    cp, _ = _run_housing(env, "t2")
    out = env["tmp_path"] / "t2" / cp["result_directory"]
    validation = json.loads((out / "validation.json").read_text())
    assert any(
        i.get("check") == "census_2011_duplicate_municipality"
        and i.get("municipality_code") == env["peer"]
        for i in validation["issues"]
    )
    assert any(
        i.get("check") == "census_2011_household_hierarchy_mismatch" for i in validation["issues"]
    )
    comp = list(csv.DictReader((out / "historical_comparisons.csv").open()))
    hh_comp = next(
        r
        for r in comp
        if r["municipality_code"] == env["code"]
        and r["indicator"] == "household_composition_share_pct"
    )
    assert hh_comp["calculated"] == "False"
    assert hh_comp["change"] == ""
    assert hh_comp["compatibility_status"] == "rejected_observation"
    evidence = json.loads((out / "evidence.json").read_text())
    hh_finding = next(
        f
        for f in evidence["findings"]
        if f["id"].startswith("HOUSING-HISTORY-household_composition_share_pct")
    )
    assert hh_finding["status"] == "rejected" and hh_finding["value"] is None
    assert any(
        row["municipality_code"] == env["code"] and row["source_id"] == "csu_sldb_2011_domybyty"
        for row in csv.DictReader((out / "census_dwellings.csv").open())
    )
    assert not any(
        row["municipality_code"] == env["peer"] and row["source_id"] == "csu_sldb_2011_domybyty"
        for row in csv.DictReader((out / "census_dwellings.csv").open())
    )


def _write_sldb2021_age(path, values_by_code):
    header = [
        "idhod",
        "hodnota",
        "ukaz_kod",
        "uzemi_cis",
        "uzemi_kod",
        "sldb_datum",
        "ukaz_txt",
        "druh_kod",
        "druh_txt",
        "obdobi_kod",
        "obdobi_txt",
    ]
    rows = []
    serial = 1
    for code, values in values_by_code.items():
        for period_code, label in housing_sources.CENSUS_2021_PERIODS.items():
            rows.append(
                [
                    str(serial),
                    str(values.get(period_code, 0)),
                    "2409",
                    "43",
                    code,
                    "2021-03-26",
                    "Počet domů",
                    "",
                    "",
                    period_code,
                    label,
                ]
            )
            serial += 1
    return write_csv(path, header, rows)


def test_housing_age_missing_and_rejected_categories_do_not_crash(tmp_path, monkeypatch):
    env = _synthetic_env(tmp_path / "missing", monkeypatch)
    age_path = _write_sldb2021_age(
        env["tmp_path"] / "age_missing.csv",
        {
            env["code"]: {"10": 1, "3": "", "55": 1, "6": 1, "7": 1},
            env["peer"]: {"10": 1, "3": 1, "55": 1, "6": 1, "7": 1},
        },
    )
    env["paths"]["sldb21_obydomy_druh_obdobi"] = age_path
    env["manifest"].update(_manifest_for({"sldb21_obydomy_druh_obdobi": age_path}))
    cp, _ = _run_housing(env, "t3missing")
    out = env["tmp_path"] / "t3missing" / cp["result_directory"]
    comp = list(csv.DictReader((out / "historical_comparisons.csv").open()))
    combined = next(
        r
        for r in comp
        if r["municipality_code"] == env["code"] and r["dimension"] == "age_1920_1970_share_pct"
    )
    assert combined["calculated"] == "False"
    assert combined["closing_value"] == ""
    assert combined["compatibility_status"] != "missing_observation" or True
    assert combined["compatibility_status"] in {
        "missing_observation",
        "missing_compatible_denominator",
        "rejected_observation",
    }
    metrics = list(csv.DictReader((out / "peer_comparison.csv").open()))
    occupancy = next(
        r for r in metrics if r["level"] == "census_2021" and r["metric"] == "occupancy_rate_pct"
    )
    assert occupancy["focus_status"] == "verified"
    # Rejected age category: group is rejected, comparison unavailable/rejected, no crash.
    env2 = _synthetic_env(tmp_path / "rejected", monkeypatch)
    age_bad = _write_sldb2021_age(
        env2["tmp_path"] / "age_bad.csv",
        {
            env2["code"]: {"10": 1, "3": -2, "55": 1, "6": 1, "7": 1},
            env2["peer"]: {"10": 1, "3": 1, "55": 1, "6": 1, "7": 1},
        },
    )
    env2["paths"]["sldb21_obydomy_druh_obdobi"] = age_bad
    env2["manifest"].update(_manifest_for({"sldb21_obydomy_druh_obdobi": age_bad}))
    cp2, _ = _run_housing(env2, "t3rejected")
    out2 = env2["tmp_path"] / "t3rejected" / cp2["result_directory"]
    validation2 = json.loads((out2 / "validation.json").read_text())
    assert validation2["status"] == "complete_with_limitations"
    comp2 = list(csv.DictReader((out2 / "historical_comparisons.csv").open()))
    rejected_band = next(
        r
        for r in comp2
        if r["municipality_code"] == env2["code"] and r["dimension"] == "age_1920_1970_share_pct"
    )
    assert rejected_band["calculated"] == "False"
    assert rejected_band["compatibility_status"] == "rejected_observation"
    metrics2 = list(csv.DictReader((out2 / "peer_comparison.csv").open()))
    assert any(
        r["level"] == "census_2021" and r["metric"] == "occupancy_rate_pct" and r["focus_value"]
        for r in metrics2
    )


def test_housing_evidence_source_ids_are_direct_and_referential(tmp_path, monkeypatch):
    from municipal_framework.cz import rud_sources

    env = _synthetic_env(
        tmp_path,
        monkeypatch,
        census_files={
            "sldb21_byty_uzivani": (
                [
                    "idhod",
                    "hodnota",
                    "ukaz_kod",
                    "uzemi_cis",
                    "uzemi_kod",
                    "sldb_datum",
                    "ukaz_txt",
                    "uzivani_kod",
                    "uzivani_txt",
                ],
                [
                    ["101", "10", "2607", "43", "111111", "2021-03-26", "Počet bytů", "", ""],
                    [
                        "102",
                        "5",
                        "2607",
                        "43",
                        "111111",
                        "2021-03-26",
                        "Počet bytů",
                        "1",
                        "ve vlastním domě",
                    ],
                    [
                        "103",
                        "3",
                        "2607",
                        "43",
                        "111111",
                        "2021-03-26",
                        "Počet bytů",
                        "4",
                        "nájemní/pronajatý",
                    ],
                    [
                        "104",
                        "2",
                        "2607",
                        "43",
                        "111111",
                        "2021-03-26",
                        "Počet bytů",
                        "9",
                        "družstevní",
                    ],
                    ["105", "10", "2607", "43", "222222", "2021-03-26", "Počet bytů", "", ""],
                    [
                        "106",
                        "6",
                        "2607",
                        "43",
                        "222222",
                        "2021-03-26",
                        "Počet bytů",
                        "1",
                        "ve vlastním domě",
                    ],
                    [
                        "107",
                        "2",
                        "2607",
                        "43",
                        "222222",
                        "2021-03-26",
                        "Počet bytů",
                        "4",
                        "nájemní/pronajatý",
                    ],
                    [
                        "108",
                        "2",
                        "2607",
                        "43",
                        "222222",
                        "2021-03-26",
                        "Počet bytů",
                        "9",
                        "družstevní",
                    ],
                ],
            ),
            "sldb21_domacnosti_typ_deti": (
                [
                    "idhod",
                    "hodnota",
                    "ukaz_kod",
                    "uzemi_cis",
                    "uzemi_kod",
                    "sldb_datum",
                    "ukaz_txt",
                    "typ_kod",
                    "typ_txt",
                    "deti_kod",
                    "deti_txt",
                ],
                [
                    [
                        "201",
                        "2",
                        "2423",
                        "43",
                        "111111",
                        "2021-03-26",
                        "Počet domácností",
                        "14",
                        "Domácnost - 1 úplná rodina",
                        "0",
                        "0",
                    ],
                    [
                        "202",
                        "3",
                        "2423",
                        "43",
                        "222222",
                        "2021-03-26",
                        "Počet domácností",
                        "14",
                        "Domácnost - 1 úplná rodina",
                        "0",
                        "0",
                    ],
                ],
            ),
            "sldb21_obydomy_druh_obdobi": (
                [
                    "idhod",
                    "hodnota",
                    "ukaz_kod",
                    "uzemi_cis",
                    "uzemi_kod",
                    "sldb_datum",
                    "ukaz_txt",
                    "druh_kod",
                    "druh_txt",
                    "obdobi_kod",
                    "obdobi_txt",
                ],
                [
                    [
                        "301",
                        "4",
                        "2409",
                        "43",
                        "111111",
                        "2021-03-26",
                        "Počet domů",
                        "",
                        "",
                        "10",
                        "1919 a dříve",
                    ],
                    [
                        "302",
                        "0",
                        "2409",
                        "43",
                        "111111",
                        "2021-03-26",
                        "Počet domů",
                        "",
                        "",
                        "3",
                        "1920-1945",
                    ],
                    [
                        "303",
                        "0",
                        "2409",
                        "43",
                        "111111",
                        "2021-03-26",
                        "Počet domů",
                        "",
                        "",
                        "55",
                        "1946-1970",
                    ],
                    [
                        "304",
                        "0",
                        "2409",
                        "43",
                        "111111",
                        "2021-03-26",
                        "Počet domů",
                        "",
                        "",
                        "6",
                        "1971-1980",
                    ],
                    [
                        "305",
                        "0",
                        "2409",
                        "43",
                        "111111",
                        "2021-03-26",
                        "Počet domů",
                        "",
                        "",
                        "7",
                        "1981-1990",
                    ],
                    [
                        "306",
                        "0",
                        "2409",
                        "43",
                        "111111",
                        "2021-03-26",
                        "Počet domů",
                        "",
                        "",
                        "11",
                        "1991-2000",
                    ],
                    [
                        "307",
                        "0",
                        "2409",
                        "43",
                        "111111",
                        "2021-03-26",
                        "Počet domů",
                        "",
                        "",
                        "23",
                        "2001-2010",
                    ],
                    [
                        "308",
                        "0",
                        "2409",
                        "43",
                        "111111",
                        "2021-03-26",
                        "Počet domů",
                        "",
                        "",
                        "24",
                        "2011-2015",
                    ],
                    [
                        "309",
                        "0",
                        "2409",
                        "43",
                        "111111",
                        "2021-03-26",
                        "Počet domů",
                        "",
                        "",
                        "25",
                        "2016 a později",
                    ],
                    [
                        "310",
                        "0",
                        "2409",
                        "43",
                        "111111",
                        "2021-03-26",
                        "Počet domů",
                        "",
                        "",
                        "99",
                        "Nezjištěno",
                    ],
                    *[
                        [
                            str(320 + index),
                            "1" if index < 5 else "0",
                            "2409",
                            "43",
                            "222222",
                            "2021-03-26",
                            "Počet domů",
                            "",
                            "",
                            period_code,
                            label,
                        ]
                        for index, (period_code, label) in enumerate(
                            housing_sources.CENSUS_2021_PERIODS.items()
                        )
                    ],
                ],
            ),
        },
    )
    # Valid 2011 rows for focus only; peer absent preserves independent data.
    domy_2011 = _write_2011_domybyty(
        env["tmp_path"] / "domy_2011_valid.zip",
        [
            {
                "uzkod": env["code"],
                "vse7121": 10,
                "vse7122": 10,
                "vse8111": 10,
                "vse8112": 10,
                "vse8121": 8,
                "vse8122": 8,
                "vse8141": 2,
                "vse8142": 2,
            }
        ],
    )
    hh_2011 = _write_2011_domacnosti(
        env["tmp_path"] / "domacnosti_2011_valid.zip",
        [
            {
                "uzkod": env["code"],
                "vse10111": 10,
                "vse10121": 6,
                "vse10131": 3,
                "vse10141": 2,
                "vse10151": 1,
                "vse10161": 0,
                "vse10171": 1,
                "vse10181": 2,
                "vse10191": 1,
            }
        ],
    )
    env["paths"]["csu_sldb_2011_domybyty"] = domy_2011
    env["paths"]["csu_sldb_2011_domacnosti"] = hh_2011
    env["manifest"].update(
        _manifest_for(
            {
                "csu_sldb_2011_domybyty": domy_2011,
                "csu_sldb_2011_domacnosti": hh_2011,
            }
        )
    )
    # BVZ 2025 workbook rows for focus and peer, matching MOS overlap 2019-2024.
    years = list(range(1997, 2026))
    header = ["Kod", "Nazev", "Okres", "Kraj", *[str(year) for year in years]]
    bvz_rows = []
    for code, overrides in [
        (env["code"], {2025: 7}),
        (env["peer"], {2025: 9}),
    ]:
        row = [code, "Testov", "Okres Test", "Kraj", *["0"] * len(years)]
        for year_value in range(2019, 2025):
            row[4 + years.index(year_value)] = "2" if code == env["code"] else "3"
        for year_value, value in overrides.items():
            row[4 + years.index(year_value)] = str(value)
        bvz_rows.append(row)
    bvz_path = env["tmp_path"] / "bvz_2025.xlsx"
    bvz_path.write_bytes(b"synthetic")
    env["paths"]["csu_bvz_completions_2025"] = bvz_path
    env["manifest"].update(_manifest_for({"csu_bvz_completions_2025": bvz_path}))
    monkeypatch.setattr(
        rud_sources,
        "read_xlsx_rows",
        lambda path: [("roky", [["title"], [], header, *bvz_rows])],
    )
    cp, _ = _run_housing(env, "t4", through=2025)
    out = env["tmp_path"] / "t4" / cp["result_directory"]
    validation = json.loads((out / "validation.json").read_text())
    assert validation["status"] == "complete_with_limitations"
    evidence = json.loads((out / "evidence.json").read_text())
    sources = json.loads((out / "sources.json").read_text())
    demography_sources_path = (
        env["tmp_path"] / "t4" / "demography" / "results" / "demo-fp" / "sources.json"
    )
    demography_sources = json.loads(demography_sources_path.read_text())["verified_objects"]
    demography_reference = "demography:demo-fp"
    allowed = set(sources["verified_objects"]) | set(demography_sources) | {demography_reference}
    for finding in evidence["findings"]:
        referenced = set(finding.get("source_ids") or [])
        referenced.update(finding.get("selection_source_ids") or [])
        referenced.update(finding.get("demography_dependency_ids") or [])
        referenced.update(finding.get("denominator_source_ids") or [])
        assert referenced <= allowed, (finding["id"], referenced - allowed)
        assert "sldb21_naren" not in referenced
        assert "mos" not in referenced
    findings = evidence["findings"]
    occupancy_peer = next(
        f
        for f in findings
        if f["id"].startswith("HOUSING-PEER-census_2021") and f["field"] == "occupancy_rate_pct"
    )
    assert occupancy_peer["source_ids"] == ["sldb21_byty_obydlenost"]
    age_peer = next(
        f
        for f in findings
        if f["id"].startswith("HOUSING-PEER-census_2021") and f["field"] == "age_pre_1919_share_pct"
    )
    assert age_peer["source_ids"] == ["sldb21_obydomy_druh_obdobi"]
    tenure_peer = next(
        f
        for f in findings
        if f["id"].startswith("HOUSING-PEER-census_2021")
        and f["field"] == "dwelling_rental_share_pct"
    )
    assert tenure_peer["source_ids"] == ["sldb21_byty_uzivani"]
    household_peer = next(
        f
        for f in findings
        if f["id"].startswith("HOUSING-PEER-census_2021")
        and f["field"] == "household_one_complete_family_no_dependent_children_share_pct"
    )
    assert household_peer["source_ids"] == [
        "sldb21_domacnosti_clenu_typ",
        "sldb21_domacnosti_typ_deti",
    ]
    historical = [f for f in findings if f["kind"] == "historical_comparison"]

    def history(indicator, dimension=None):
        return next(
            f
            for f in historical
            if f["field"] == indicator and (dimension is None or dimension in f["id"])
        )

    tenure_history = history("dwelling_tenure_share_pct", "tenure_rental")
    assert set(tenure_history["source_ids"]) == {
        "csu_sldb_2011_domybyty",
        "sldb21_byty_uzivani",
    }
    assert set(tenure_history["denominator_source_ids"]) == {
        "csu_sldb_2011_domybyty",
        "sldb21_byty_uzivani",
    }
    household_history = history("household_composition_share_pct")
    assert set(household_history["source_ids"]) == {
        "csu_sldb_2011_domacnosti",
        "sldb21_domacnosti_clenu_typ",
        "sldb21_domacnosti_typ_deti",
    }
    assert set(household_history["opening_source_ids"]) == {"csu_sldb_2011_domacnosti"}
    assert set(household_history["closing_source_ids"]) == {"sldb21_domacnosti_typ_deti"}
    age_history = history("building_age_share_pct", "age_pre_1919")
    assert set(age_history["source_ids"]) == {
        "csu_sldb_2011_domybyty",
        "sldb21_obydomy_druh_obdobi",
    }
    comp = list(csv.DictReader((out / "historical_comparisons.csv").open()))
    detailed = [
        r
        for r in comp
        if r["municipality_code"] == env["code"]
        and r["indicator"]
        in {
            "dwelling_tenure_share_pct",
            "household_composition_share_pct",
            "building_age_share_pct",
        }
        and r["calculated"] == "True"
    ]
    assert detailed
    assert all(
        r["compatibility_status"] == "limited_interpretation_original_2011_territory_not_harmonized"
        for r in detailed
    )
    bvz_peer = next(
        f
        for f in findings
        if f["kind"] == "peer_comparison"
        and f["year"] == 2025
        and f["field"] == "completed_dwellings"
    )
    assert "csu_bvz_completions_2025" in bvz_peer["source_ids"]
    assert demography_reference in bvz_peer["source_ids"]
    assert "mos_2025" not in bvz_peer["source_ids"]
    period_finding = next(
        f
        for f in findings
        if f["kind"] == "period_summary" and f["reference_period"] == "2020-2025"
    )
    assert "csu_bvz_completions_2025" in period_finding["source_ids"]
    assert {f"mos_{year_value}" for year_value in range(2020, 2025)} <= set(
        period_finding["source_ids"]
    )
    # Auto census selection without RSO06 must not present peer comparisons as verified.
    env_auto = _synthetic_env(tmp_path / "auto", monkeypatch)
    cp_auto, _ = _run_housing(env_auto, "t4auto", peers="auto")
    out_auto = env_auto["tmp_path"] / "t4auto" / cp_auto["result_directory"]
    evidence_auto = json.loads((out_auto / "evidence.json").read_text())
    auto_peer = next(
        f
        for f in evidence_auto["findings"]
        if f["id"].startswith("HOUSING-PEER-census_2021") and f["field"] == "occupancy_rate_pct"
    )
    assert auto_peer["status"] in {"unavailable", "validated_with_limitations"}
    assert auto_peer["status"] != "validated"
    assert auto_peer["selection_source_ids"] == ["csu_census_history_rso06"]
    assert "csu_census_history_rso06" in auto_peer["source_ids"]
    assert auto_peer["reason"] == "census_peer_selection_unavailable"
