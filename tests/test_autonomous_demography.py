from pathlib import Path

import pytest

from municipal_framework import run_store
from municipal_framework.cz.demography_model import flow_profiles
from municipal_framework.cz.demography_sources import acquire, catalogue, identify
from municipal_framework.demography import run, summary
from municipal_framework.projection import CELLS


def test_identification_disambiguates_without_guessing():
    areas = {
        ("111111", 2025): ("Nová Ves", "Tábor", "TÁBOR"),
        ("222222", 2025): ("Nová Ves", "Brno-venkov", "BRNO"),
        ("333333", 2011): ("Nová Ves", "Tábor", "TÁBOR"),
    }
    with pytest.raises(ValueError, match="111111.*222222"):
        identify(areas, "Nova Ves", None, 2025)
    assert identify(areas, "nova ves", "tabor", 2025)["code"] == "111111"
    assert identify(areas, "222222", None, 2025)["district"] == "Brno-venkov"


def test_catalogue_expands_only_requested_mos_years():
    sources = catalogue(2024, 2025)
    assert sources["mos_2025"]["reference_period"] == [2025, 2025]
    assert sources["mos_2024"]["url"].endswith("mos_data_2024.csv")
    assert "mos_2023" not in sources
    assert "OBY03DHVD" in sources


def test_unavailable_source_does_not_invalidate_others(tmp_path, monkeypatch):
    from municipal_framework.cz import demography_sources as source_module

    def fake_download(config, raw):
        if "unavailable" in config["sources"]:
            raise RuntimeError("provider outage")
        return Path("unused.json")

    def fake_restore(config, raw, path):
        return {"available": {"sha256": "known"}}, {"available": raw / "payload"}

    monkeypatch.setattr(source_module, "download", fake_download)
    monkeypatch.setattr(source_module, "restore", fake_restore)
    inputs = {"available": {}, "unavailable": {}}
    paths, metadata, errors = acquire(inputs, tmp_path)
    assert list(paths) == list(metadata) == ["available"]
    assert errors == {"unavailable": "provider outage"}
    paths, _, errors = acquire(inputs, tmp_path, offline=True)
    assert list(paths) == ["available"]
    assert "unavailable" in errors


def test_missing_projection_keeps_history_and_checkpoint(tmp_path, monkeypatch):
    from municipal_framework import demography

    territories = tmp_path / "territories.csv"
    territories.write_text(
        "koduzemi,obec,platiod,platido,okres,soorp\n111111,Test,2000,9999,Okres,ORP\n"
    )
    registry, history_year = "mos_territories", "mos_2025"
    annual = tmp_path / history_year
    annual.write_text("rok,kodukaz,koduzemi,hodnota\n2025,110900,111111,123\n")
    indicators = tmp_path / "mos_indicators"
    indicators.write_text(
        "kodukaz,nazev,mj,platiod,platido,okruh,zdroj,verifikace_csu,metodika\n"
        "110900,Stav,osoba,2000,9999,,,ano,\n"
    )

    def acquire_local(inputs, *_args, **_kwargs):
        available = {registry: territories, history_year: annual, "mos_indicators": indicators}
        paths = {key: available[key] for key in inputs if key in available}
        manifest = {key: {"sha256": run_store.file_sha256(value)} for key, value in paths.items()}
        return paths, manifest, {key: "Unavailable" for key in inputs if key not in available}

    monkeypatch.setattr(demography, "acquire", acquire_local)
    kwargs = dict(
        district=None,
        first=2025,
        last=2025,
        horizon=2040,
        out=tmp_path / "study",
        cache=tmp_path / "cache",
    )
    result, reused = run("Test", **kwargs)
    assert not reused
    assert result["state"] == "history_only_projection_unavailable"
    folder = kwargs["out"] / result["result_directory"]
    assert (folder / "annual.csv").is_file()
    assert not (folder / "projection.csv").exists()
    assert run("Test", **kwargs)[1]
    (folder / "annual.csv").write_text("wrong")
    assert not run("Test", **kwargs)[1]


def test_counts_keep_gross_components_and_missing_data():
    rows = [
        {"year": 2021, "population": 100, "immigration": 11},
        {"year": 2022, "population": 110, "immigration": 22, "emigration": None},
    ]
    evidence = {row["id"]: row for row in summary(rows, [], {})["findings"]}
    assert evidence["OBS-IMMIGRATION"]["value"] == 22
    assert "OBS-EMIGRATION" not in evidence


def test_combined_migration_reconciles_totals_or_explicitly_falls_back():
    code = "111111"
    years = range(2021, 2024)
    panel = {(code, year): {"immigration": 9, "emigration": 8} for year in years}
    opening = dict.fromkeys(CELLS, 1)
    bands = {
        (code, 2021, "0_14", "5403"): 3,
        (code, 2021, "15_64", "5403"): 5,
        (code, 2021, "65_plus", "5403"): 1,
    }
    flows, evidence = flow_profiles(panel, opening, bands, code, years)
    assert flows["immigration"]["recent"] == [3, 5, 1]
    assert sum(flows["emigration"]["recent"]) == pytest.approx(8)
    assert evidence["emigration"]["age_profile"] == "resident_age_proxy"


def test_national_life_table_fallback_uses_official_year_column(tmp_path):
    from municipal_framework.cz.demography_model import mortality_reference

    path = tmp_path / "life.csv"
    lines = ["Uz0A,CasRC,POHZM,Věk (roky),Hodnota,IndicatorType"]
    lines.extend(f"CZ,2025,{sex},{age},0.01,5500UT" for sex in ("1", "2") for age in range(100))
    path.write_text("\n".join(lines))
    rates, diagnostics = mortality_reference({"OBY04BCR": path}, "6112", [2025])
    assert len(diagnostics["national_substitute_cells"]) == len(CELLS)
    assert rates["female", 100] == 0.01
