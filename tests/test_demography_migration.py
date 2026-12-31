"""Regression checks for annual inter-municipal migration flows from CSU Mobilita."""

import csv
import json

import pytest

from municipal_framework import demography, run_store
from municipal_framework.cz.demography_sources import mobility_year_source
from municipal_framework.cz.domestic_migration import (
    FLOW_FIELDS,
    build_domestic_migration,
    export_rows,
)


def _territories(tmp_path):
    path = tmp_path / "territories.csv"
    path.write_text(
        "koduzemi,obec,platiod,platido,okres,soorp\n"
        "111111,Testov,2000,9999,Okres,ORP\n"
        "222222,Soused,2000,9999,Okres,ORP\n"
        "333333,Další,2000,9999,Okres,ORP\n"
    )
    return path


def _payload(code, pairs, *, totals=None, net=None):
    rows = []
    incoming_total = outgoing_total = 0
    for peer, incoming, outgoing in pairs:
        incoming_total += incoming
        outgoing_total += outgoing
        rows.append(
            {
                "kodUzemi": peer,
                "vyjizdejiciPocet": outgoing,
                "dojizdejiciPocet": incoming,
                "rozdil": incoming - outgoing,
            }
        )
    totals = totals or [incoming_total, outgoing_total]
    return {
        "kodUzemi": code,
        "celkemDojizdejicich": totals[0],
        "celkemVyjizdejich": totals[1],
        "celkovyRozdil": totals[0] - totals[1] if net is None else net,
        "proudList": rows,
    }


def _write(tmp_path, name, payload):
    path = tmp_path / name
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def _manifest(code, year, path, url=None):
    return {
        f"mobility_{code}_{year}": {
            "url": url or mobility_year_source(code, year)["url"],
            "sha256": "known",
        }
    }


def _build(tmp_path, paths, manifest, missing=None, *, years=(2021,), available=(2021,)):
    return build_domestic_migration(
        {"mos_territories": _territories(tmp_path), **paths},
        manifest,
        {} if missing is None else missing,
        code="111111",
        first=min(years),
        last=max(years),
        available_years=list(available),
        timeinfo_name="mobility_timeinfo_111111",
    )


def _build_with_territories(territories, tmp_path, path, *, years, available):
    return build_domestic_migration(
        {"mos_territories": territories, "mobility_111111_2021": path},
        {
            "mobility_111111_2021": {
                "url": mobility_year_source("111111", 2021)["url"],
                "sha256": "known",
            }
        },
        {},
        code="111111",
        first=min(years),
        last=max(years),
        available_years=list(available),
        timeinfo_name="mobility_timeinfo_111111",
    )


def test_directions_are_not_swapped_and_unit_rows_keep_zero(tmp_path):
    path = _write(
        tmp_path,
        "m2021.json",
        _payload("111111", [("222222", 5, 0), ("333333", 0, 4)]),
    )
    flows, coverage, summary, issues = _build(
        tmp_path,
        {"mobility_111111_2021": path},
        _manifest("111111", 2021, path),
    )
    assert not issues
    rows = {(r["origin_code"], r["destination_code"]): r for r in flows}
    # dojizdejiciPocet is an arrival into the selected municipality, not a departure.
    assert rows["222222", "111111"]["moves"] == 5
    assert rows["222222", "111111"]["status"] == "observed"
    assert rows["111111", "222222"]["moves"] == 0
    assert rows["111111", "222222"]["status"] == "observed_zero"
    assert rows["111111", "333333"]["moves"] == 4
    assert rows["333333", "111111"]["status"] == "observed_zero"
    assert summary["covered_years"] == [2021]
    assert summary["direction_covered_years"] == {"in": [2021], "out": [2021]}
    by_direction = {row["direction"]: row for row in coverage}
    assert by_direction["in"]["observed_moves"] == 5
    assert by_direction["out"]["observed_moves"] == 4
    assert by_direction["in"]["zero_pairs"] == 1


def test_wrong_municipality_or_year_is_not_accepted(tmp_path):
    wrong_geo = _write(
        tmp_path,
        "wrong.json",
        _payload("999999", [("222222", 5, 1)]),
    )
    flows, coverage, summary, issues = _build(
        tmp_path,
        {"mobility_111111_2021": wrong_geo},
        _manifest("111111", 2021, wrong_geo),
    )
    assert flows == []
    assert summary["rejected_years"] == [2021]
    assert {row["status"] for row in coverage} == {"rejected"}
    assert any(issue["check"] == "domestic_migration_rejected" for issue in issues)

    wrong_year_url = mobility_year_source("111111", 2022)["url"]
    year_path = _write(tmp_path, "wrongyear.json", _payload("111111", [("222222", 3, 1)]))
    flows, coverage, summary, issues = _build(
        tmp_path,
        {"mobility_111111_2021": year_path},
        _manifest("111111", 2021, year_path, url=wrong_year_url),
    )
    assert flows == []
    assert summary["rejected_years"] == [2021]
    assert "source_request_contract_mismatch" in {row["reason"] for row in coverage}

    # A year outside TimeInfo is unavailable, not an observed zero total.
    flows, coverage, summary, issues = _build(
        tmp_path,
        {},
        {},
        years=(2021, 2022),
        available=(2021,),
    )
    assert flows == []
    assert summary["unavailable_years"] == [2021, 2022]
    assert {row["status"] for row in coverage} == {"unavailable"}


def test_duplicates_rejected(tmp_path):
    payload = _payload("111111", [("222222", 5, 1), ("222222", 2, 0)])
    path = _write(tmp_path, "dup.json", payload)
    flows, coverage, summary, issues = _build(
        tmp_path,
        {"mobility_111111_2021": path},
        _manifest("111111", 2021, path),
    )
    assert flows == []
    assert summary["rejected_years"] == [2021]
    assert {row["status"] for row in coverage} == {"rejected"}
    assert any(issue["check"] == "domestic_migration_rejected" for issue in issues)


def test_totals_mismatch_and_unknown_peer_are_rejected(tmp_path):
    bad_totals = _write(
        tmp_path,
        "totals.json",
        _payload("111111", [("222222", 5, 1)], totals=[99, 1]),
    )
    flows, coverage, summary, issues = _build(
        tmp_path,
        {"mobility_111111_2021": bad_totals},
        _manifest("111111", 2021, bad_totals),
    )
    by_direction = {row["direction"]: row for row in coverage}
    assert by_direction["in"]["status"] == "rejected"
    assert by_direction["out"]["status"] == "observed"
    assert summary["rejected_years"] == [2021]
    assert {
        (row["origin_code"], row["destination_code"], row["moves"]) for row in flows
    } == {("111111", "222222", 1)}
    assert any(issue["check"] == "domestic_migration_rejected" for issue in issues)

    unknown_peer = _write(
        tmp_path,
        "peer.json",
        _payload("111111", [("444444", 5, 1)]),
    )
    flows, coverage, summary, issues = _build(
        tmp_path,
        {"mobility_111111_2021": unknown_peer},
        _manifest("111111", 2021, unknown_peer),
    )
    assert flows == [] and summary["rejected_years"] == [2021]
    assert {row["status"] for row in coverage} == {"rejected"}


def test_one_year_outage_preserves_other_year_and_marks_gap(tmp_path):
    path = _write(tmp_path, "m2021.json", _payload("111111", [("222222", 3, 1)]))
    flows, coverage, summary, issues = _build(
        tmp_path,
        {"mobility_111111_2021": path},
        _manifest("111111", 2021, path),
        missing={"mobility_111111_2022": "provider outage"},
        years=(2021, 2022),
        available=(2021, 2022),
    )
    assert {row["year"] for row in flows} == {2021}
    assert summary["covered_years"] == [2021]
    assert summary["unavailable_years"] == [2022]
    assert summary["status"] == "partial"
    by_key = {(row["year"], row["direction"]): row for row in coverage}
    assert by_key[2021, "in"]["status"] == "observed"
    assert by_key[2022, "in"]["status"] == "unavailable"
    assert by_key[2022, "out"]["status"] == "unavailable"
    assert any(
        issue["check"] == "domestic_migration_source_unavailable" and issue["year"] == 2022
        for issue in issues
    )


def test_suppressed_and_missing_rows_are_not_zero(tmp_path):
    payload = _payload("111111", [("222222", 3, 0)])
    payload["proudList"].append(
        {"kodUzemi": "333333", "vyjizdejiciPocet": None, "dojizdejiciPocet": 2,
         "rozdil": 0}
    )
    payload["celkemDojizdejicich"] = 5
    payload["celkemVyjizdejich"] = 0
    payload["celkovyRozdil"] = 5
    payload["proudList"][0]["rozdil"] = 3
    path = _write(tmp_path, "suppressed.json", payload)
    flows, coverage, summary, issues = _build(
        tmp_path,
        {"mobility_111111_2021": path},
        _manifest("111111", 2021, path),
    )
    by_direction = {row["direction"]: row for row in coverage}
    # The incoming direction is complete; the outgoing direction has an explicit zero
    # and one suppressed count, so its annual total is only partial.
    assert by_direction["in"]["status"] == "observed"
    assert by_direction["in"]["observed_moves"] == 5
    assert by_direction["out"]["status"] == "partial"
    assert by_direction["out"]["observed_moves"] == 0
    assert by_direction["out"]["zero_pairs"] == 1
    assert by_direction["out"]["suppressed_pairs"] == 1
    assert "suppressed" in by_direction["out"]["reason"]
    assert summary["partial_years"] == [2021]
    assert summary["suppressed_years"] == [2021]
    published = [row for row in flows if row["status"] in ("observed", "observed_zero")]
    assert {(row["origin_code"], row["destination_code"], row["moves"]) for row in published} == {
        ("222222", "111111", 3),
        ("333333", "111111", 2),
        ("111111", "222222", 0),
    }
    assert any(row["status"] == "observed_zero" and row["moves"] == 0 for row in flows)
    suppressed = [row for row in flows if row["status"] == "suppressed"]
    assert {(row["origin_code"], row["destination_code"]) for row in suppressed} == {
        ("111111", "333333")
    }
    # The complete exported CSV keeps the published zero row and the suppressed marker.
    export_rows(tmp_path / "export.csv", FLOW_FIELDS, flows)
    with (tmp_path / "export.csv").open(encoding="utf-8") as stream:
        exported = list(csv.DictReader(stream))
    assert any(
        row["origin_code"] == "111111" and row["destination_code"] == "222222"
        and row["moves"] == "0" and row["status"] == "observed_zero"
        for row in exported
    )
    assert any(row["status"] == "suppressed" and row["moves"] == "" for row in exported)
    # A peer omitted from the response is not invented as an observed zero row.
    assert {row["origin_code"] for row in published} | {
        row["destination_code"] for row in published
    } <= {"111111", "222222", "333333"}


def test_malformed_structure_is_rejected_not_observed_zero(tmp_path):
    for index, proud_list in enumerate(({}, "", None)):
        payload = {
            "kodUzemi": "111111",
            "celkemDojizdejicich": 0,
            "celkemVyjizdejich": 0,
            "celkovyRozdil": 0,
            "proudList": proud_list,
        }
        path = _write(tmp_path, f"bad-structure-{index}.json", payload)
        flows, coverage, summary, issues = _build(
            tmp_path,
            {"mobility_111111_2021": path},
            _manifest("111111", 2021, path),
        )
        assert flows == []
        assert summary["rejected_years"] == [2021]
        assert {row["status"] for row in coverage} == {"rejected"}
        assert any(issue["check"] == "domestic_migration_rejected" for issue in issues)


def test_missing_pair_count_key_is_rejected_not_suppressed(tmp_path):
    payload = _payload("111111", [("222222", 3, 1)])
    del payload["proudList"][0]["dojizdejiciPocet"]
    path = _write(tmp_path, "missing-key.json", payload)
    flows, coverage, summary, issues = _build(
        tmp_path,
        {"mobility_111111_2021": path},
        _manifest("111111", 2021, path),
    )
    assert flows == []
    assert summary["rejected_years"] == [2021]
    assert summary["suppressed_years"] == []
    assert {row["status"] for row in coverage} == {"rejected"}


def test_demography_run_inventories_migration_outputs(tmp_path, monkeypatch):
    territories = _territories(tmp_path)
    annual = tmp_path / "mos_2025"
    annual.write_text("rok,kodukaz,koduzemi,hodnota\n2025,110900,111111,100\n")
    indicators = tmp_path / "mos_indicators"
    indicators.write_text(
        "kodukaz,nazev,mj,platiod,platido,okruh,zdroj,verifikace_csu,metodika\n"
        "110900,Stav,osoba,2000,9999,,,ano,\n"
    )
    timeinfo = tmp_path / "timeinfo.json"
    timeinfo.write_text("[2025]")
    mobility = _write(tmp_path, "mobility.json", _payload("111111", [("222222", 7, 2)]))
    available = {
        "mos_territories": territories,
        "mos_indicators": indicators,
        "mos_2025": annual,
        "mobility_timeinfo_111111": timeinfo,
        "mobility_111111_2025": mobility,
    }

    def acquire_local(inputs, *_args, **_kwargs):
        paths = {key: available[key] for key in inputs if key in available}
        manifest = {key: {"sha256": run_store.file_sha256(value)} for key, value in paths.items()}
        return paths, manifest, {key: "Unavailable" for key in inputs if key not in available}

    monkeypatch.setattr(demography, "acquire", acquire_local)
    out = tmp_path / "study"
    result, reused = demography.run(
        "111111",
        district=None,
        first=2025,
        last=2025,
        horizon=None,
        out=out,
        cache=tmp_path / "cache",
    )
    assert not reused
    folder = out / result["result_directory"]
    assert {"domestic_migration.csv", "domestic_migration_coverage.csv"} <= set(
        result["files"]
    )
    with (folder / "domestic_migration.csv").open(encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 2
    assert {(row["origin_code"], row["destination_code"], row["moves"]) for row in rows} == {
        ("222222", "111111", "7"),
        ("111111", "222222", "2"),
    }
    validation = json.loads((folder / "validation.json").read_text(encoding="utf-8"))
    assert validation["domestic_migration"]["covered_years"] == [2025]
    sources = json.loads((folder / "sources.json").read_text(encoding="utf-8"))
    assert "mobility_111111_2025" in sources["verified_objects"]
    # A new-format checkpoint is reusable only when both migration outputs are inventoried.
    checkpoint_path = out / "checkpoint.json"
    checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
    checkpoint["files"].pop("domestic_migration_coverage.csv")
    checkpoint_path.write_text(json.dumps(checkpoint), encoding="utf-8")
    _, reused = demography.run(
        "111111",
        district=None,
        first=2025,
        last=2025,
        horizon=None,
        out=out,
        cache=tmp_path / "cache",
    )
    assert not reused
    restored = json.loads(checkpoint_path.read_text(encoding="utf-8"))
    assert "domestic_migration_coverage.csv" in restored["files"]
    # Removing any mandatory analytical output from disk and inventory blocks reuse.
    restored["files"].pop("annual.csv")
    (folder / "annual.csv").unlink()
    checkpoint_path.write_text(json.dumps(restored), encoding="utf-8")
    _, reused = demography.run(
        "111111",
        district=None,
        first=2025,
        last=2025,
        horizon=None,
        out=out,
        cache=tmp_path / "cache",
    )
    assert not reused
    final = json.loads(checkpoint_path.read_text(encoding="utf-8"))
    assert {"annual.csv", "domestic_migration.csv",
            "domestic_migration_coverage.csv"} <= set(final["files"])


def test_suppressed_direction_with_published_sum_above_total_is_rejected(tmp_path):
    payload = {
        "kodUzemi": "111111",
        "celkemDojizdejicich": 7,
        "celkemVyjizdejich": 2,
        "celkovyRozdil": 5,
        "proudList": [
            {"kodUzemi": "222222", "vyjizdejiciPocet": None, "dojizdejiciPocet": 4,
             "rozdil": 0},
            {"kodUzemi": "333333", "vyjizdejiciPocet": 10, "dojizdejiciPocet": 3,
             "rozdil": -7},
        ],
    }
    path = _write(tmp_path, "conflict.json", payload)
    flows, coverage, summary, issues = _build(
        tmp_path,
        {"mobility_111111_2021": path},
        _manifest("111111", 2021, path),
    )
    by_direction = {row["direction"]: row for row in coverage}
    # Published outgoing pair 10 exceeds published total 2: reject the direction even
    # though another pair is null. The independently consistent incoming direction stays.
    assert by_direction["out"]["status"] == "rejected"
    assert by_direction["out"]["reason"] == "direction_published_sum_exceeds_total"
    assert by_direction["in"]["status"] == "observed"
    assert by_direction["in"]["observed_moves"] == 7
    assert summary["rejected_years"] == [2021]
    assert summary["partial_years"] == [2021]
    assert summary["covered_years"] == []
    assert {
        (row["origin_code"], row["destination_code"], row["moves"])
        for row in flows
    } == {("222222", "111111", 4), ("333333", "111111", 3)}
    assert any(issue["check"] == "domestic_migration_rejected" for issue in issues)


def test_mobility_timeinfo_years_are_normalized(tmp_path):
    from municipal_framework.cz.demography_sources import parse_mobility_years

    path = tmp_path / "timeinfo.json"
    path.write_text("[2025, 2024, 2024, 2023]", encoding="utf-8")
    assert parse_mobility_years(path) == [2023, 2024, 2025]
    path.write_text('["2024"]', encoding="utf-8")
    with pytest.raises(ValueError, match="valid years"):
        parse_mobility_years(path)


def test_foreign_host_with_matching_query_is_rejected(tmp_path):
    path = _write(tmp_path, "host.json", _payload("111111", [("222222", 3, 1)]))
    attacker = (
        "https://attacker.example/DojizdkovyProud?KodCisUzemi=43&KodUzemi=111111"
        "&NazevTabulkyMatice=migrace&UkazatelNazev=POCET&TimeExtent=2021"
    )
    flows, coverage, summary, issues = _build(
        tmp_path,
        {"mobility_111111_2021": path},
        _manifest("111111", 2021, path, url=attacker),
    )
    assert flows == []
    assert summary["rejected_years"] == [2021]
    assert {row["status"] for row in coverage} == {"rejected"}
    assert "source_request_contract_mismatch" in {row["reason"] for row in coverage}


def test_all_suppressed_year_is_partial_not_unavailable(tmp_path):
    payload = {
        "kodUzemi": "111111",
        "celkemDojizdejicich": 0,
        "celkemVyjizdejich": 0,
        "celkovyRozdil": 0,
        "proudList": [
            {"kodUzemi": "222222", "vyjizdejiciPocet": None, "dojizdejiciPocet": None,
             "rozdil": 0},
            {"kodUzemi": "333333", "vyjizdejiciPocet": None, "dojizdejiciPocet": None,
             "rozdil": 0},
        ],
    }
    path = _write(tmp_path, "suppressed-all.json", payload)
    flows, coverage, summary, issues = _build(
        tmp_path,
        {"mobility_111111_2021": path},
        _manifest("111111", 2021, path),
    )
    assert summary["status"] == "partial"
    assert summary["suppressed_years"] == [2021]
    assert summary["covered_years"] == []
    assert {row["status"] for row in coverage} == {"suppressed"}
    assert flows and all(row["status"] == "suppressed" and row["moves"] == "" for row in flows)


def test_registry_uses_only_requested_available_years(tmp_path):
    territories = tmp_path / "territories-scope.csv"
    territories.write_text(
        "koduzemi,obec,platiod,platido,okres,soorp\n"
        "111111,Testov,2020,2020,Okres,ORP\n"
        "111111,Testov,2020,2020,Okres,ORP\n"
        "111111,Testov,2021,2021,Okres,ORP\n"
        "222222,Soused,2021,2021,Okres,ORP\n"
    )
    path = _write(tmp_path, "m2021.json", _payload("111111", [("222222", 3, 1)]))
    flows, coverage, summary, issues = _build_with_territories(
        territories, tmp_path, path, years=(2021,), available=(2020, 2021, 2022)
    )
    assert not issues
    assert summary["available_years"] == [2021]
    assert summary["source_available_years"] == [2020, 2021, 2022]
    assert any(row["status"] == "observed" for row in coverage)


def test_directional_totals_are_validated_independently(tmp_path):
    payload = {
        "kodUzemi": "111111",
        "celkemDojizdejicich": 3,
        "celkemVyjizdejich": 9,
        "celkovyRozdil": -6,
        "proudList": [
            {"kodUzemi": "222222", "vyjizdejiciPocet": 4, "dojizdejiciPocet": 3,
             "rozdil": -1},
        ],
    }
    path = _write(tmp_path, "directions.json", payload)
    flows, coverage, summary, issues = _build(
        tmp_path,
        {"mobility_111111_2021": path},
        _manifest("111111", 2021, path),
    )
    by_direction = {row["direction"]: row for row in coverage}
    assert by_direction["in"]["status"] == "observed"
    assert by_direction["in"]["observed_moves"] == 3
    assert by_direction["out"]["status"] == "rejected"
    assert by_direction["out"]["reason"] == "direction_total_mismatch"
    assert [(row["origin_code"], row["destination_code"], row["moves"]) for row in flows] == [
        ("222222", "111111", 3)
    ]
    assert summary["status"] == "partial"
    assert summary["partial_years"] == [2021]
    assert summary["covered_years"] == []
    assert summary["rejected_years"] == [2021]
    assert any(issue["check"] == "domestic_migration_rejected" for issue in issues)


def test_rejected_timeinfo_provenance_changes_identity_and_replays_offline(
    tmp_path, monkeypatch
):
    from municipal_framework import demography
    from municipal_framework.cz.demography_sources import acquire_mobility

    territories = _territories(tmp_path)
    annual = tmp_path / "mos_2025"
    annual.write_text("rok,kodukaz,koduzemi,hodnota\n2025,110900,111111,100\n")
    indicators = tmp_path / "mos_indicators"
    indicators.write_text(
        "kodukaz,nazev,mj,platiod,platido,okruh,zdroj,verifikace_csu,metodika\n"
        "110900,Stav,osoba,2000,9999,,,ano,\n"
    )
    timeinfo = tmp_path / "timeinfo.json"
    timeinfo.write_text("{}", encoding="utf-8")
    available = {
        "mos_territories": territories,
        "mos_indicators": indicators,
        "mos_2025": annual,
        "mobility_timeinfo_111111": timeinfo,
    }

    calls = []

    def acquire_local(inputs, *_args, **kwargs):
        calls.append({"inputs": sorted(inputs), "offline": kwargs.get("offline")})
        paths = {key: available[key] for key in inputs if key in available}
        manifest = {key: {"sha256": run_store.file_sha256(value)} for key, value in paths.items()}
        return paths, manifest, {key: "Unavailable" for key in inputs if key not in available}

    monkeypatch.setattr(demography, "acquire", acquire_local)
    paths, manifest, missing, years, name = acquire_mobility(
        "111111", [2025], tmp_path / "cache", offline=True, acquire_func=acquire_local
    )
    assert years == []
    assert name in manifest
    assert manifest[name]["sha256"] == run_store.file_sha256(timeinfo)
    assert manifest[name]["validation_status"] == "rejected"
    assert "rejection_reason" in manifest[name]
    assert name in missing

    out = tmp_path / "study-invalid-timeinfo"
    kwargs = dict(
        district=None, first=2025, last=2025, horizon=None, out=out,
        cache=tmp_path / "cache",
    )
    first, reused = demography.run("111111", offline=True, **kwargs)
    assert not reused
    first_dir = out / first["result_directory"]
    sources = json.loads((first_dir / "sources.json").read_text(encoding="utf-8"))
    entry = sources["verified_objects"][name]
    assert entry["sha256"] == run_store.file_sha256(timeinfo)
    assert entry["validation_status"] == "rejected"
    assert entry["rejection_reason"] in sources["unavailable"][name]
    replay, reused = demography.run("111111", offline=True, **kwargs)
    assert reused
    assert replay["fingerprint"] == first["fingerprint"]

    timeinfo.write_text('["invalid"]', encoding="utf-8")
    changed, reused = demography.run("111111", offline=True, **kwargs)
    assert not reused
    assert changed["fingerprint"] != first["fingerprint"]
    assert changed["result_directory"] != first["result_directory"]
