"""Exercise local publication with pinned synthetic outputs, without fetching public data."""

import csv
import hashlib
import html
import json
from html.parser import HTMLParser

import pytest

from municipal_framework.cli import main
from municipal_framework.profile import sha256
from municipal_framework.publication_demography import publish_demography


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def set_verified_sources(result, names):
    write_json(result / "sources.json", {
        "verified_objects": {
            name: {"url": f"https://example.test/{name}", "sha256": "known"}
            for name in names
        },
        "unavailable": {},
    })


@pytest.fixture
def run(tmp_path):
    root = tmp_path / "run"
    code = "111111"
    municipality = {"name": "Zkušební obec", "code": code, "district": "Okres"}
    identity = {"request": {"municipality": municipality}}
    fingerprint = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    result = root / "results" / fingerprint
    result.mkdir(parents=True)
    write_csv(result / "annual.csv", [
        {"municipality_code": code, "year": 2024, "population": 100, "births": 4,
         "net_migration": -2, "average_age": 44.1293},
        {"municipality_code": code, "year": 2025, "population": 95, "births": 0,
         "net_migration": -1, "average_age": None},
    ])
    write_json(result / "evidence.json", {
        "municipality": municipality,
        "findings": [], "publication_approval": "pending",
    })
    write_json(result / "validation.json", {
        "status": "complete_with_projection_limitations",
        "annual_coverage": {"average_age": {"unavailable_years": [2025]}},
        "projection_limitations": ["jump_off/recent/deaths"],
    })
    write_json(result / "sources.json", {"verified_objects": {}, "unavailable": {}})
    write_json(result / "run_identity.json", identity)
    (result / "report.md").write_text(
        "# Vývoj\n\nStatistické reziduum [BAL-STATISTICAL_RESIDUAL].\n\n"
        "- Skok pro úmrtí: **18 %**.\n- [Evidence](evidence.json).\n",
        encoding="utf-8",
    )
    write_csv(result / "projection.csv", [
        {"municipality_code": code, "scenario": name, "reference_date": "2026-12-31",
         "closing_population": pop, "births": 2, "deaths": 4, "arrivals": 1,
         "departures": 1, "net_migration": 0}
        for name, pop in [("recent", 93), ("zero", 90), ("long", 91)]
    ])
    write_csv(result / "opening_stock.csv", [
        {"sex": sex, "age": age, "population": 1}
        for sex in ("female", "male") for age in range(101)
    ])
    write_csv(result / "backtest.csv", [
        {"metric": "population", "horizon": 3, "scenario": "recent", "absolute_error": 212},
        {"metric": "population", "horizon": 3, "scenario": "persistence", "absolute_error": 165},
    ])
    (result / "annual_panel.parquet").write_bytes(b"not for distribution")
    checkpoint = {"state": "complete_with_projection_limitations", "fingerprint": fingerprint,
                  "result_directory": f"results/{fingerprint}"}

    def seal():
        flow_path = result / "domestic_migration.csv"
        coverage_path = result / "domestic_migration_coverage.csv"
        if flow_path.is_file() and coverage_path.is_file():
            def _read(path):
                with path.open(encoding="utf-8", newline="") as stream:
                    return list(csv.DictReader(stream))

            from municipal_framework.migration_evidence import build_migration_findings

            evidence = json.loads((result / "evidence.json").read_text(encoding="utf-8"))
            base = [
                finding for finding in evidence.get("findings", [])
                if not str(finding.get("id", "")).startswith("MIG-")
            ]
            try:
                migration = build_migration_findings(
                    _read(flow_path), _read(coverage_path), code
                )
            except ValueError:
                migration = []
            evidence["findings"] = base + migration
            write_json(result / "evidence.json", evidence)
        checkpoint["files"] = {p.name: sha256(p) for p in sorted(result.iterdir())}
        write_json(root / "checkpoint.json", checkpoint)

    seal()
    return root, result, checkpoint, seal


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        self.links.extend(value for key, value in attrs if key in {"href", "src"})


def test_site_is_reproducible_complete_and_not_authorized(run, tmp_path):
    root, result, checkpoint, _ = run
    interpretation = tmp_path / "comment.md"
    interpretation.write_text("# Komentář\n\n**Oddělený komentář agenta.**", encoding="utf-8")
    first, second = tmp_path / "one", tmp_path / "two"
    manifest = publish_demography(root, first, interpretation, ["Test agent"])
    assert manifest == publish_demography(root, second, interpretation, ["Test agent"])
    assert manifest["status"] == "review_candidate"
    assert manifest["publisher_authorized"] is False
    assert manifest["analysis_fingerprint"] == checkpoint["fingerprint"]
    assert manifest["interpretation_sha256"] == sha256(interpretation)
    for name, meta in manifest["files"].items():
        assert sha256(first / name) == sha256(second / name) == meta["sha256"]
    assert sha256(first / "annual.csv") == sha256(result / "annual.csv")
    assert not (first / "annual_panel.parquet").exists()
    assert (first / "LICENSES/AGPL-3.0-only.txt").is_file()
    assert (first / "software-source/lvd.js").read_bytes() == (
        first / "assets/lvd.js"
    ).read_bytes()
    for filename in ("index.html", "tisk.html", "zdroje-metodika-a-omezeni.html"):
        parser = Links()
        parser.feed((first / filename).read_text(encoding="utf-8"))
        for link in parser.links:
            if not link.startswith(("#", "https://", "http://")):
                assert (first / link).exists(), link
    for name in ("index.html", "tisk.html"):
        text = (first / name).read_text(encoding="utf-8")
        assert "Statistické reziduum" in text
        assert "18 %" in text
        assert "Rekonstruovaná výchozí věková struktura" in text
        assert "Oddělený komentář agenta." in text
        # An older run without the optional migration outputs remains publishable.
        assert "Odkud se lidé přistěhovali" not in text
    old_inventory = json.loads(
        (first / "distribution-inventory.json").read_text(encoding="utf-8")
    )
    assert old_inventory["claim_register"] is None
    old_components = {component["component_id"] for component in old_inventory["components"]}
    assert not (
        {"internal-migration-extracts", "generated-migration-tables", "claim-registers"}
        & old_components
    )
    assert "claim-register.csv" not in json.dumps(old_inventory)
    print_page = (first / "tisk.html").read_text(encoding="utf-8")
    assert '<script' not in print_page
    assert "Konstantní populace" in print_page
    assert "165,0" in print_page
    assert "212,0" in print_page
    data = json.loads((first / "assets/data/historie.json").read_text())
    assert data["indicators"]["births"]["variants"]["abs"]["values"]["111111"] == [4, 0]
    assert data["indicators"]["average_age"]["variants"]["abs"]["values"]["111111"] == [
        44.13, None,
    ]
    assert checkpoint["files"] == {p.name: sha256(p) for p in sorted(result.iterdir())}


def test_history_only_and_cli(run, tmp_path, capsys):
    root, result, checkpoint, seal = run
    for name in ("projection.csv", "opening_stock.csv", "backtest.csv"):
        (result / name).unlink()
    checkpoint["state"] = "history_only_projection_unavailable"
    write_json(result / "validation.json", {"status": checkpoint["state"],
               "projection_error": "unavailable"})
    seal()
    out = tmp_path / "site"
    assert main(["publish-demography", str(root), "--out", str(out)]) == 0
    assert json.loads(capsys.readouterr().out)["publisher_authorized"] is False
    assert not (out / "assets/data/scenare.json").exists()
    assert not (out / "projection.csv").exists()
    assert "Historická data zůstávají dostupná" in (out / "index.html").read_text()


def test_tampered_checkpoint_and_nonempty_output_are_rejected(run, tmp_path):
    root, result, _, _ = run
    out = tmp_path / "site"
    out.mkdir()
    (out / "keep.txt").write_text("keep")
    with pytest.raises(ValueError, match="empty publication"):
        publish_demography(root, out)
    with pytest.raises(ValueError, match="outside the run"):
        publish_demography(root, root / "site")
    (result / "annual.csv").write_text("tampered")
    with pytest.raises(ValueError, match="hash differs"):
        publish_demography(root, tmp_path / "other")
    assert not (tmp_path / "other").exists()
    assert (out / "keep.txt").read_text() == "keep"


def test_untrusted_interpretation_cannot_inject_active_markup(run, tmp_path):
    root, _, _, _ = run
    text = tmp_path / "interpretation.md"
    text.write_text('<script>alert(1)</script> [bad](javascript:alert(1)) '
                    '[quote](https://example.test/"onmouseover="alert)', encoding="utf-8")
    out = tmp_path / "site"
    with pytest.raises(ValueError, match="--ai-tool"):
        publish_demography(root, out, text)
    publish_demography(root, out, text, ["Agent"])
    rendered = (out / "index.html").read_text(encoding="utf-8")
    assert '<script>alert(1)</script>' not in rendered
    assert 'href="javascript:' not in rendered
    assert '&quot;onmouseover=&quot;' in rendered


def test_checkpoint_cannot_escape_run(run, tmp_path):
    root, _, checkpoint, _ = run
    checkpoint["result_directory"] = "../outside"
    write_json(root / "checkpoint.json", checkpoint)
    with pytest.raises(ValueError, match="completed autonomous"):
        publish_demography(root, tmp_path / "site")


def test_publication_renders_migration_tables_and_excludes_rejected(run, tmp_path):
    root, result, checkpoint, seal = run
    code = "111111"
    flows = [
        {"year": 2024, "origin_code": "222222", "origin_name": "Soused",
         "destination_code": code, "destination_name": "Zkušební obec", "moves": 10,
         "status": "observed", "source_id": "mobility_111111_2024",
         "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2024"},
        {"year": 2024, "origin_code": code, "origin_name": "Zkušební obec",
         "destination_code": "222222", "destination_name": "Soused", "moves": 4,
         "status": "observed", "source_id": "mobility_111111_2024",
         "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2024"},
        {"year": 2025, "origin_code": "222222", "origin_name": "Soused",
         "destination_code": code, "destination_name": "Zkušební obec", "moves": 5,
         "status": "observed", "source_id": "mobility_111111_2025",
         "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2025"},
        {"year": 2025, "origin_code": code, "origin_name": "Zkušební obec",
         "destination_code": "222222", "destination_name": "Soused", "moves": 2,
         "status": "observed", "source_id": "mobility_111111_2025",
         "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2025"},
        # Rejected, unavailable and suppressed values must never enter the ranking.
        {"year": 2024, "origin_code": "333333", "origin_name": "Odmítnutá",
         "destination_code": code, "destination_name": "Zkušební obec", "moves": "",
         "status": "rejected", "source_id": "mobility_111111_2024", "source_url": ""},
        {"year": 2024, "origin_code": "444444", "origin_name": "Nedostupná",
         "destination_code": code, "destination_name": "Zkušební obec", "moves": "",
         "status": "unavailable", "source_id": "mobility_111111_2024", "source_url": ""},
        {"year": 2024, "origin_code": "555555", "origin_name": "Potlačená",
         "destination_code": code, "destination_name": "Zkušební obec", "moves": "",
         "status": "suppressed", "source_id": "mobility_111111_2024", "source_url": ""},
    ]
    coverage = [
        {"year": 2024, "direction": "in", "status": "observed", "observed_moves": 10,
         "pairs_reported": 1, "pairs_with_moves": 1, "zero_pairs": 0, "suppressed_pairs": 0,
         "source_id": "mobility_111111_2024",
         "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2024", "reason": ""},
        {"year": 2025, "direction": "in", "status": "observed", "observed_moves": 5,
         "pairs_reported": 1, "pairs_with_moves": 1, "zero_pairs": 0, "suppressed_pairs": 0,
         "source_id": "mobility_111111_2025",
         "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2025", "reason": ""},
        {"year": 2024, "direction": "out", "status": "observed", "observed_moves": 4,
         "pairs_reported": 1, "pairs_with_moves": 1, "zero_pairs": 0, "suppressed_pairs": 0,
         "source_id": "mobility_111111_2024",
         "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2024", "reason": ""},
        {"year": 2025, "direction": "out", "status": "observed", "observed_moves": 2,
         "pairs_reported": 1, "pairs_with_moves": 1, "zero_pairs": 0, "suppressed_pairs": 0,
         "source_id": "mobility_111111_2025",
         "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2025", "reason": ""},
    ]
    set_verified_sources(result, ["mobility_111111_2024", "mobility_111111_2025"])
    write_csv(result / "domestic_migration.csv", flows)
    write_csv(result / "domestic_migration_coverage.csv", coverage)
    seal()
    out = tmp_path / "site-migration"
    publish_demography(root, out)
    text = (out / "index.html").read_text(encoding="utf-8")
    assert "Odkud se lidé přistěhovali a kam se odstěhovali?" in text
    assert "Jednotka je počet evidovaných stěhování" in text or (
        "Jednotkou je počet evidovaných stěhování" in text
    )
    assert "Soused (222222)" in text
    assert "15" in text
    assert "Odmítnutá" not in text
    assert "Nedostupná" not in text
    assert "Potlačená" not in text
    assert "Opačný směr – odchody" in text
    assert "Opačný směr – příchody" in text
    assert "pokryto 2 z 2 let" in text
    assert "https://example.test/DojizdkovyProud?TimeExtent=2024" in text
    assert (out / "domestic_migration.csv").is_file()
    assert (out / "domestic_migration_coverage.csv").is_file()
    assert "domestic_migration.csv" in text


def test_publication_hides_reverse_direction_without_documented_coverage(run, tmp_path):
    root, result, _, seal = run
    code = "111111"
    set_verified_sources(result, ["mobility_111111_2024"])
    write_csv(result / "domestic_migration.csv", [
        {"year": 2024, "origin_code": "222222", "origin_name": "Soused",
         "destination_code": code, "destination_name": "Zkušební obec", "moves": 10,
         "status": "observed", "source_id": "mobility_111111_2024",
         "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2024"},
    ])
    write_csv(result / "domestic_migration_coverage.csv", [
        {"year": 2024, "direction": "in", "status": "observed", "observed_moves": 10,
         "pairs_reported": 1, "pairs_with_moves": 1, "zero_pairs": 0, "suppressed_pairs": 0,
         "source_id": "mobility_111111_2024",
         "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2024", "reason": ""},
        {"year": 2024, "direction": "out", "status": "unavailable", "observed_moves": "",
         "pairs_reported": "", "pairs_with_moves": "", "zero_pairs": "", "suppressed_pairs": "",
         "source_id": "mobility_111111_2024",
         "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2024",
         "reason": "source_unavailable"},
    ])
    seal()
    out = tmp_path / "site-reverse"
    publish_demography(root, out)
    text = (out / "index.html").read_text(encoding="utf-8")
    assert "Opačný směr – odchody" not in text
    assert "Opačný směr – příchody" not in text
    assert "nedostupné" in text


def test_publication_shows_documented_subtotal_with_peer_coverage_and_registers(run, tmp_path):
    root, result, _, seal = run
    code = "111111"
    url = "https://example.test/DojizdkovyProud?TimeExtent=2024"
    flows = [
        {"year": 2024, "origin_code": "333333", "origin_name": "Částečná",
         "destination_code": code, "destination_name": "Zkušební obec", "moves": 16,
         "status": "observed", "source_id": "mobility_111111_2024", "source_url": url},
        {"year": 2024, "origin_code": "222222", "origin_name": "Soused",
         "destination_code": code, "destination_name": "Zkušební obec", "moves": 5,
         "status": "observed", "source_id": "mobility_111111_2024", "source_url": url},
        {"year": 2024, "origin_code": code, "origin_name": "Zkušební obec",
         "destination_code": "222222", "destination_name": "Soused", "moves": 2,
         "status": "observed", "source_id": "mobility_111111_2024", "source_url": url},
        {"year": 2025, "origin_code": "222222", "origin_name": "Soused",
         "destination_code": code, "destination_name": "Zkušební obec", "moves": 3,
         "status": "observed", "source_id": "mobility_111111_2025",
         "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2025"},
        {"year": 2025, "origin_code": code, "origin_name": "Zkušební obec",
         "destination_code": "222222", "destination_name": "Soused", "moves": 1,
         "status": "observed", "source_id": "mobility_111111_2025",
         "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2025"},
    ]
    coverage = []
    coverage_stats = {
        (2024, "in"): (21, 2, 2, 0),
        (2024, "out"): (2, 1, 1, 0),
        (2025, "in"): (3, 1, 1, 0),
        (2025, "out"): (1, 1, 1, 0),
    }
    for (year, direction), (moves, reported, positive, zeros) in coverage_stats.items():
        coverage.append({
            "year": year, "direction": direction, "status": "observed",
            "observed_moves": moves, "pairs_reported": reported,
            "pairs_with_moves": positive, "zero_pairs": zeros, "suppressed_pairs": 0,
            "source_id": f"mobility_111111_{year}",
            "source_url": f"https://example.test/DojizdkovyProud?TimeExtent={year}",
            "reason": "",
        })
    set_verified_sources(result, ["mobility_111111_2024", "mobility_111111_2025"])
    write_csv(result / "domestic_migration.csv", flows)
    write_csv(result / "domestic_migration_coverage.csv", coverage)
    seal()
    out = tmp_path / "site-partial"
    manifest = publish_demography(root, out)
    text = (out / "index.html").read_text(encoding="utf-8")
    # Přerov-like partial peer is ranked with its documented subtotal, not dropped.
    assert "Částečná (333333)" in text
    assert "16" in text
    assert "doloženo 1 z 2 let (2024); 2025 neznámý" in text
    claims = list(csv.DictReader((out / "claim-register.csv").open(encoding="utf-8")))
    partial = [
        claim for claim in claims
        if claim["label"].startswith("Příchody do obce Zkušební obec z obce Částečná")
    ]
    assert partial
    assert partial[0]["value"] == "16"
    assert partial[0]["status"] == "reproduced_with_limitations"
    assert "2025 neznámý" in partial[0]["note"]
    assert "domestic_migration.csv" in partial[0]["source_reference"]
    assert "mobility_111111_2024" in partial[0]["source_reference"]
    assert partial[0]["evidence_ids"] == "MIG-FLOW-2024-333333-111111"
    assert any(claim["label"].startswith("Soubor domestic_migration.csv") for claim in claims)
    assert any(
        claim["label"].startswith("Soubor domestic_migration_coverage.csv")
        for claim in claims
    )
    for claim in claims:
        assert claim["evidence_ids"] or claim["source_reference"], claim
    inventory = json.loads((out / "distribution-inventory.json").read_text(encoding="utf-8"))
    actual = {
        path.relative_to(out).as_posix()
        for path in out.rglob("*")
        if path.is_file() and path.name not in {"manifest.json", "distribution-inventory.json"}
    }
    assert set(inventory["files"]) == actual
    assert inventory["status"] == "review_candidate"
    assert inventory["publisher_authorized"] is False
    assert inventory["claim_register"] == "claim-register.csv"
    migration_component = next(
        component for component in inventory["components"]
        if component["component_id"] == "internal-migration-extracts"
    )
    assert set(migration_component["paths"]) == {
        "domestic_migration.csv", "domestic_migration_coverage.csv"
    }
    assert migration_component["rights_status"]
    assert migration_component["assessment_status"]
    for name in ("domestic_migration.csv", "domestic_migration_coverage.csv"):
        assert inventory["files"][name]["component_id"] == "internal-migration-extracts"
        assert inventory["files"][name]["rights_status"]
        assert inventory["files"][name]["assessment_status"]
    table_component = next(
        component for component in inventory["components"]
        if component["component_id"] == "generated-migration-tables"
    )
    assert table_component["contained_in"] == ["index.html", "tisk.html"]
    assert "zdroje-metodika-a-omezeni.html" not in table_component["contained_in"]
    assert manifest["distribution_inventory"] == "distribution-inventory.json"
    assert manifest["claim_register"] == "claim-register.csv"
    assert manifest["rights_status"] == "component_inventory_pending_owner_release_review"


def test_publication_requires_both_migration_files_for_new_outputs(run, tmp_path):
    root, result, _, seal = run
    write_csv(result / "domestic_migration.csv", [
        {"year": 2024, "origin_code": "222222", "origin_name": "Soused",
         "destination_code": "111111", "destination_name": "Zkušební obec", "moves": 1,
         "status": "observed", "source_id": "mobility_111111_2024",
         "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2024"},
    ])
    seal()
    with pytest.raises(ValueError, match="Incomplete domestic migration outputs"):
        publish_demography(root, tmp_path / "site-incomplete")

    # A run that declares migration outputs cannot silently fall back to an old-run layout.
    (result / "domestic_migration.csv").unlink()
    validation = json.loads((result / "validation.json").read_text(encoding="utf-8"))
    validation["domestic_migration"] = {"status": "observed"}
    write_json(result / "validation.json", validation)
    seal()
    with pytest.raises(ValueError, match="declares domestic migration outputs"):
        publish_demography(root, tmp_path / "site-declared-missing")


def test_publication_rejects_empty_coverage_overview(run, tmp_path):
    root, result, _, seal = run
    set_verified_sources(result, ["mobility_111111_2024"])
    write_csv(result / "domestic_migration.csv", [
        {"year": 2024, "origin_code": "222222", "origin_name": "Soused",
         "destination_code": "111111", "destination_name": "Zkušební obec", "moves": 5,
         "status": "observed", "source_id": "mobility_111111_2024",
         "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2024"},
    ])
    (result / "domestic_migration_coverage.csv").write_text(
        "year,direction,status\n", encoding="utf-8"
    )
    seal()
    with pytest.raises(ValueError, match="coverage overview has no rows"):
        publish_demography(root, tmp_path / "site-empty-coverage")


def test_claim_register_only_references_sources_listed_in_sources_json(run, tmp_path):
    root, result, _, seal = run
    set_verified_sources(
        result, ["mobility_timeinfo_111111", "mobility_111111_2024"]
    )
    write_csv(result / "domestic_migration.csv", [
        {"year": 2024, "origin_code": "222222", "origin_name": "Soused",
         "destination_code": "111111", "destination_name": "Zkušební obec", "moves": 5,
         "status": "observed", "source_id": "mobility_111111_2024",
         "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2024"},
        {"year": 2024, "origin_code": "111111", "origin_name": "Zkušební obec",
         "destination_code": "222222", "destination_name": "Soused", "moves": 0,
         "status": "observed_zero", "source_id": "mobility_111111_2024",
         "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2024"},
    ])
    write_csv(result / "domestic_migration_coverage.csv", [
        {"year": 2020, "direction": "in", "status": "unavailable", "observed_moves": "",
         "pairs_reported": "", "pairs_with_moves": "", "zero_pairs": "",
         "suppressed_pairs": "", "source_id": "mobility_111111_2020", "source_url": "",
         "reason": "year_not_in_source_coverage"},
        {"year": 2020, "direction": "out", "status": "unavailable", "observed_moves": "",
         "pairs_reported": "", "pairs_with_moves": "", "zero_pairs": "",
         "suppressed_pairs": "", "source_id": "mobility_111111_2020", "source_url": "",
         "reason": "year_not_in_source_coverage"},
        {"year": 2024, "direction": "in", "status": "observed", "observed_moves": 5,
         "pairs_reported": 1, "pairs_with_moves": 1, "zero_pairs": 0, "suppressed_pairs": 0,
         "source_id": "mobility_111111_2024",
         "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2024", "reason": ""},
        {"year": 2024, "direction": "out", "status": "observed_zero", "observed_moves": 0,
         "pairs_reported": 1, "pairs_with_moves": 0, "zero_pairs": 1, "suppressed_pairs": 0,
         "source_id": "mobility_111111_2024",
         "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2024", "reason": ""},
    ])
    seal()
    out = tmp_path / "site-sources"
    publish_demography(root, out)
    claims = list(csv.DictReader((out / "claim-register.csv").open(encoding="utf-8")))
    claim_text = json.dumps(claims)
    assert "mobility_111111_2020" not in claim_text
    assert "mobility_111111_2024" in claim_text
    assert any(
        claim["value"] == "5"
        and "MIG-FLOW-2024-222222-111111" in claim["evidence_ids"]
        and "mobility_111111_2024" in claim["source_reference"]
        for claim in claims
    )


def _chart_fragment(text):
    start = text.index('id="migracni-graf"')
    end = text.index("</figure>", start) + len("</figure>")
    return text[start:end]


def _write_migration_site(result, flows, coverage, sources, seal):
    write_json(result / "sources.json", {"verified_objects": sources, "unavailable": {}})
    write_csv(result / "domestic_migration.csv", flows)
    write_csv(result / "domestic_migration_coverage.csv", coverage)
    seal()


def test_migration_chart_sorting_tie_zero_limit_and_partial_exclusion(run, tmp_path):
    root, result, _, seal = run
    code = "111111"
    url = "https://example.test/DojizdkovyProud?TimeExtent=2024"
    source = {"url": url, "sha256": "known"}
    peers = [
        ("200001", "Druhá", 10, 10),
        ("200002", "Shoda", 5, 15),
        ("300001", "Třetí", 5, 5),
        ("400001", "Nula", 0, 4),
        ("500001", "Částečná", 9, None),
        ("100005", "Pětka", 3, 2),
        ("100004", "Čtyřka", 2, 2),
        ("100003", "Trojka", 2, 1),
        ("100002", "Dvojka", 1, 1),
        ("100001", "Jednička", 1, 0),
    ]
    flows = []
    for peer, name, incoming, outgoing in peers:
        flows.append({
            "year": 2024, "origin_code": peer, "origin_name": name,
            "destination_code": code, "destination_name": "Zkušební obec",
            "moves": incoming,
            "status": "observed_zero" if incoming == 0 else "observed",
            "source_id": "mobility_111111_2024", "source_url": url,
        })
        if outgoing is not None:
            flows.append({
                "year": 2024, "origin_code": code, "origin_name": "Zkušební obec",
                "destination_code": peer, "destination_name": name,
                "moves": outgoing,
                "status": "observed_zero" if outgoing == 0 else "observed",
                "source_id": "mobility_111111_2024", "source_url": url,
            })
    coverage = [
        {
            "year": 2024, "direction": "in", "status": "observed",
            "observed_moves": 38, "pairs_reported": 10,
            "pairs_with_moves": 9, "zero_pairs": 1, "suppressed_pairs": 0,
            "source_id": "mobility_111111_2024", "source_url": url, "reason": "",
        },
        {
            "year": 2024, "direction": "out", "status": "observed",
            "observed_moves": 40, "pairs_reported": 9,
            "pairs_with_moves": 8, "zero_pairs": 1, "suppressed_pairs": 0,
            "source_id": "mobility_111111_2024", "source_url": url, "reason": "",
        },
    ]
    _write_migration_site(result, flows, coverage, {"mobility_111111_2024": source}, seal)
    out = tmp_path / "site-chart"
    publish_demography(root, out)
    page = (out / "index.html").read_text(encoding="utf-8")
    chart = _chart_fragment(page)
    for expected in (
        "Příchody a odchody podle obcí",
        "Příchody do obce Zkušební obec",
        "Odchody z obce Zkušební obec",
        "Jednotka: počet evidovaných stěhování",
        "Období: <strong>2024</strong>",
        "migration-bar-arrivals",
        "migration-bar-departures",
        "Druhá (200001)",
        "Shoda (200002)",
        "Nula (400001)",
        'migration-value">0<',
    ):
        assert expected in chart, expected
    assert chart.count('class="migration-peer"') == 8
    assert chart.index("Druhá (200001)") < chart.index("Shoda (200002)")
    assert chart.index("Shoda (200002)") < chart.index("Třetí (300001)")
    # Partially documented peer is excluded from the chart but remains in the tables.
    assert "Částečná (500001)" not in chart
    assert "Částečná (500001)" in page
    assert "500001" in page
    claims = list(csv.DictReader((out / "claim-register.csv").open(encoding="utf-8")))
    chart_claims = [
        claim for claim in claims if claim["label"].startswith("Graf Příchody a odchody podle obcí")
    ]
    assert any(
        "Příchody do obce Zkušební obec z obce Nula (400001)" in claim["label"]
        and claim["value"] == "0"
        for claim in chart_claims
    )
    assert any(
        "společné období" in claim["label"] and claim["value"] == "1"
        for claim in chart_claims
    )
    inventory = json.loads((out / "distribution-inventory.json").read_text(encoding="utf-8"))
    chart_component = next(
        component for component in inventory["components"]
        if component["component_id"] == "generated-migration-chart"
    )
    assert chart_component["contained_in"] == ["index.html", "tisk.html"]
    assert "claim-register.csv" in chart_component["source_reference"]


def test_migration_chart_explains_missing_comparable_data_and_keeps_tables(run, tmp_path):
    root, result, _, seal = run
    code = "111111"
    url = "https://example.test/DojizdkovyProud?TimeExtent=2024"
    flows = [
        {"year": 2024, "origin_code": "222222", "origin_name": "Soused",
         "destination_code": code, "destination_name": "Zkušební obec", "moves": 5,
         "status": "observed", "source_id": "mobility_111111_2024", "source_url": url},
    ]
    coverage = [
        {"year": 2024, "direction": "in", "status": "observed", "observed_moves": 5,
         "pairs_reported": 1, "pairs_with_moves": 1, "zero_pairs": 0, "suppressed_pairs": 0,
         "source_id": "mobility_111111_2024", "source_url": url, "reason": ""},
        {"year": 2024, "direction": "out", "status": "unavailable", "observed_moves": "",
         "pairs_reported": "", "pairs_with_moves": "", "zero_pairs": "", "suppressed_pairs": "",
         "source_id": "legacy_mobility_source", "source_url": url,
         "reason": "source_unavailable"},
    ]
    _write_migration_site(
        result, flows, coverage,
        {"mobility_111111_2024": {"url": url, "sha256": "known"}}, seal,
    )
    out = tmp_path / "site-no-chart"
    publish_demography(root, out)
    page = (out / "index.html").read_text(encoding="utf-8")
    chart = _chart_fragment(page)
    assert "nelze sestavit srovnatelný graf" in chart
    assert "2024 nedostupné" in chart
    assert page.count("<table") >= 2
    assert "Soused (222222)" in page
    claims = list(csv.DictReader((out / "claim-register.csv").open(encoding="utf-8")))
    availability = next(
        claim for claim in claims
        if claim["label"] == "Graf Příchody a odchody podle obcí – dostupnost"
    )
    assert "MIG-COVERAGE-2024-IN" in availability["evidence_ids"].split(";")
    assert "mobility_111111_2024" in availability["source_reference"]


def test_migration_chart_excludes_incomplete_direction_year(run, tmp_path):
    root, result, _, seal = run
    code = "111111"
    urls = {
        2023: "https://example.test/DojizdkovyProud?TimeExtent=2023",
        2024: "https://example.test/DojizdkovyProud?TimeExtent=2024",
    }
    flows = [
        {"year": 2023, "origin_code": "222222", "origin_name": "Soused",
         "destination_code": code, "destination_name": "Zkušební obec", "moves": 5,
         "status": "observed", "source_id": "mobility_111111_2023", "source_url": urls[2023]},
        {"year": 2023, "origin_code": code, "origin_name": "Zkušební obec",
         "destination_code": "222222", "destination_name": "Soused", "moves": 2,
         "status": "observed", "source_id": "mobility_111111_2023", "source_url": urls[2023]},
        {"year": 2024, "origin_code": "222222", "origin_name": "Soused",
         "destination_code": code, "destination_name": "Zkušební obec", "moves": 9,
         "status": "observed", "source_id": "mobility_111111_2024", "source_url": urls[2024]},
        {"year": 2024, "origin_code": code, "origin_name": "Zkušební obec",
         "destination_code": "222222", "destination_name": "Soused", "moves": 0,
         "status": "observed_zero", "source_id": "mobility_111111_2024",
         "source_url": urls[2024]},
    ]
    coverage = [
        {"year": 2023, "direction": "in", "status": "observed", "observed_moves": 5,
         "pairs_reported": 1, "pairs_with_moves": 1, "zero_pairs": 0, "suppressed_pairs": 0,
         "source_id": "mobility_111111_2023", "source_url": urls[2023], "reason": ""},
        {"year": 2023, "direction": "out", "status": "observed", "observed_moves": 2,
         "pairs_reported": 1, "pairs_with_moves": 1, "zero_pairs": 0, "suppressed_pairs": 0,
         "source_id": "mobility_111111_2023", "source_url": urls[2023], "reason": ""},
        {"year": 2024, "direction": "in", "status": "observed", "observed_moves": 9,
         "pairs_reported": 1, "pairs_with_moves": 1, "zero_pairs": 0, "suppressed_pairs": 0,
         "source_id": "mobility_111111_2024", "source_url": urls[2024], "reason": ""},
        {"year": 2024, "direction": "out", "status": "partial", "observed_moves": 0,
         "pairs_reported": 2, "pairs_with_moves": 0, "zero_pairs": 1, "suppressed_pairs": 1,
         "source_id": "mobility_111111_2024", "source_url": urls[2024],
         "reason": "direction_sum_incomplete_due_to_suppressed_values"},
    ]
    sources = {
        "mobility_111111_2023": {"url": urls[2023], "sha256": "known"},
        "mobility_111111_2024": {"url": urls[2024], "sha256": "known"},
    }
    _write_migration_site(result, flows, coverage, sources, seal)
    out = tmp_path / "site-incomplete-chart"
    publish_demography(root, out)
    page = (out / "index.html").read_text(encoding="utf-8")
    chart = _chart_fragment(page)
    assert "Období: <strong>2023</strong>" in chart
    assert "Mimo společné potvrzené pokrytí: 2024 neúplné" in chart
    assert 'migration-value">5<' in chart
    assert 'migration-value">2<' in chart
    assert 'migration-value">9<' not in chart


def test_migration_links_pinned_annual_responses_and_timeinfo(run, tmp_path):
    root, result, _, seal = run
    code = "111111"
    timeinfo_url = "https://example.test/TimeInfo?KodUzemi=111111"
    annual_url = "https://example.test/DojizdkovyProud?KodUzemi=111111&TimeExtent=2024"
    flows = [
        {"year": 2024, "origin_code": "222222", "origin_name": "Soused",
         "destination_code": code, "destination_name": "Zkušební obec", "moves": 5,
         "status": "observed", "source_id": "mobility_111111_2024",
         "source_url": annual_url},
        {"year": 2024, "origin_code": code, "origin_name": "Zkušební obec",
         "destination_code": "222222", "destination_name": "Soused", "moves": 2,
         "status": "observed", "source_id": "mobility_111111_2024",
         "source_url": annual_url},
    ]
    coverage = [
        {"year": 2020, "direction": direction, "status": "unavailable",
         "observed_moves": "", "pairs_reported": "", "pairs_with_moves": "",
         "zero_pairs": "", "suppressed_pairs": "",
         "source_id": "mobility_timeinfo_111111", "source_url": "",
         "reason": "year_not_in_source_coverage"}
        for direction in ("in", "out")
    ] + [
        {"year": 2024, "direction": direction, "status": "observed",
         "observed_moves": 5 if direction == "in" else 2,
         "pairs_reported": 1, "pairs_with_moves": 1, "zero_pairs": 0, "suppressed_pairs": 0,
         "source_id": "mobility_111111_2024", "source_url": annual_url, "reason": ""}
        for direction in ("in", "out")
    ]
    sources = {
        "mobility_timeinfo_111111": {"url": timeinfo_url, "sha256": "known"},
        "mobility_111111_2024": {"url": annual_url, "sha256": "known"},
    }
    _write_migration_site(result, flows, coverage, sources, seal)
    out = tmp_path / "site-source-links"
    publish_demography(root, out)
    page = html.unescape((out / "index.html").read_text(encoding="utf-8"))
    assert annual_url in page
    assert timeinfo_url in page
    assert "2020 nedostupné" in page
    assert "Období zobrazených čísel: 2024" in page
    assert "období 2020, 2024; pokryto 1 z 2 let" in page
    assert "dostupnost let podle" in page
    claim_rows = list(csv.DictReader((out / "claim-register.csv").open(encoding="utf-8")))
    claims = (out / "claim-register.csv").read_text(encoding="utf-8")
    assert "mobility_111111_2024" in claims
    assert "mobility_timeinfo_111111" in claims
    bar_claims = [
        claim for claim in claim_rows
        if claim["label"].startswith("Graf Příchody a odchody podle obcí:")
        and "společné období" not in claim["label"]
    ]
    assert bar_claims
    assert all(claim["status"] == "reproduced_with_limitations" for claim in bar_claims)


def test_publication_rejects_malformed_coverage_year(run, tmp_path):
    root, result, _, seal = run
    set_verified_sources(result, ["mobility_111111_2024"])
    write_csv(result / "domestic_migration.csv", [
        {"year": 2024, "origin_code": "222222", "origin_name": "Soused",
         "destination_code": "111111", "destination_name": "Zkušební obec", "moves": 5,
         "status": "observed", "source_id": "mobility_111111_2024",
         "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2024"},
    ])
    write_csv(result / "domestic_migration_coverage.csv", [
        {"year": "2024/25", "direction": "in", "status": "observed", "observed_moves": 5,
         "pairs_reported": 1, "pairs_with_moves": 1, "zero_pairs": 0, "suppressed_pairs": 0,
         "source_id": "mobility_111111_2024",
         "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2024", "reason": ""},
    ])
    seal()
    with pytest.raises(ValueError, match="Invalid domestic migration year"):
        publish_demography(root, tmp_path / "site-bad-year")


def test_publication_rejects_malformed_flow_moves_and_coverage_duplicates(run, tmp_path):
    root, result, checkpoint, seal = run
    set_verified_sources(result, ["mobility_111111_2024"])
    write_csv(result / "domestic_migration.csv", [
        {"year": 2024, "origin_code": "222222", "origin_name": "Soused",
         "destination_code": "111111", "destination_name": "Zkušební obec", "moves": "5.0",
         "status": "observed", "source_id": "mobility_111111_2024",
         "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2024"},
    ])
    write_csv(result / "domestic_migration_coverage.csv", [
        {"year": 2024, "direction": "in", "status": "observed", "observed_moves": 5,
         "pairs_reported": 1, "pairs_with_moves": 1, "zero_pairs": 0, "suppressed_pairs": 0,
         "source_id": "mobility_111111_2024",
         "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2024", "reason": ""},
        {"year": 2024, "direction": "out", "status": "observed_zero", "observed_moves": 0,
         "pairs_reported": 1, "pairs_with_moves": 0, "zero_pairs": 1, "suppressed_pairs": 0,
         "source_id": "mobility_111111_2024",
         "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2024", "reason": ""},
    ])
    seal()
    with pytest.raises(ValueError, match="Invalid domestic migration moves"):
        publish_demography(root, tmp_path / "site-bad-moves")

    write_csv(result / "domestic_migration.csv", [
        {"year": 2024, "origin_code": "222222", "origin_name": "Soused",
         "destination_code": "111111", "destination_name": "Zkušební obec", "moves": 5,
         "status": "observed", "source_id": "mobility_111111_2024",
         "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2024"},
    ])
    write_csv(result / "domestic_migration_coverage.csv", [
        {"year": 2024, "direction": "in", "status": "observed", "observed_moves": 5,
         "pairs_reported": 1, "pairs_with_moves": 1, "zero_pairs": 0, "suppressed_pairs": 0,
         "source_id": "mobility_111111_2024",
         "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2024", "reason": ""},
        {"year": 2024, "direction": "in", "status": "rejected", "observed_moves": "",
         "pairs_reported": "", "pairs_with_moves": "", "zero_pairs": "", "suppressed_pairs": "",
         "source_id": "mobility_111111_2024",
         "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2024", "reason": "x"},
        {"year": 2024, "direction": "out", "status": "observed_zero", "observed_moves": 0,
         "pairs_reported": 1, "pairs_with_moves": 0, "zero_pairs": 1, "suppressed_pairs": 0,
         "source_id": "mobility_111111_2024",
         "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2024", "reason": ""},
    ])
    seal()
    with pytest.raises(ValueError, match="Duplicate domestic migration coverage row"):
        publish_demography(root, tmp_path / "site-dup-coverage")


def test_unavailable_chart_source_links_cover_both_directions(run, tmp_path):
    root, result, _, seal = run
    set_verified_sources(result, ["mobility_111111_2024"])
    url = "https://example.test/DojizdkovyProud?TimeExtent=2024"
    rows = [
        {"year": 2024, "origin_code": "111111", "origin_name": "Zkušební obec",
         "destination_code": "222222", "destination_name": "Soused", "moves": 2,
         "status": "observed", "source_id": "mobility_111111_2024", "source_url": url},
    ]
    coverage = [
        {"year": 2024, "direction": "in", "status": "unavailable", "observed_moves": "",
         "pairs_reported": "", "pairs_with_moves": "", "zero_pairs": "", "suppressed_pairs": "",
         "source_id": "mobility_111111_2024", "source_url": url, "reason": "source_unavailable"},
        {"year": 2024, "direction": "out", "status": "observed", "observed_moves": 2,
         "pairs_reported": 1, "pairs_with_moves": 1, "zero_pairs": 0, "suppressed_pairs": 0,
         "source_id": "mobility_111111_2024", "source_url": url, "reason": ""},
    ]
    _write_migration_site(
        result, rows, coverage,
        {"mobility_111111_2024": {"url": url, "sha256": "known"}}, seal,
    )
    out = tmp_path / "site-disjoint"
    publish_demography(root, out)
    page = html.unescape((out / "index.html").read_text(encoding="utf-8"))
    start = page.index('id="migracni-graf"')
    end = page.index("</figure>", start) + len("</figure>")
    chart = page[start:end]
    assert "nelze sestavit srovnatelný graf" in chart
    assert url in chart


def test_publication_rejects_invalid_migration_status_semantics(run, tmp_path):
    root, result, _, seal = run
    set_verified_sources(result, ["mobility_111111_2024"])
    url = "https://example.test/DojizdkovyProud?TimeExtent=2024"
    flow = {
        "year": 2024, "origin_code": "222222", "origin_name": "Soused",
        "destination_code": "111111", "destination_name": "Zkušební obec", "moves": 5,
        "status": "observed", "source_id": "mobility_111111_2024", "source_url": url,
    }
    coverage = {
        "year": 2024, "direction": "in", "status": "observed", "observed_moves": 5,
        "pairs_reported": 1, "pairs_with_moves": 1, "zero_pairs": 0, "suppressed_pairs": 0,
        "source_id": "mobility_111111_2024", "source_url": url, "reason": "",
    }
    cases = [
        ({**flow, "moves": 0}, coverage, "must have positive moves"),
        ({**flow, "status": "observed_zero", "moves": 2}, coverage, "non-zero moves"),
        (flow, {**coverage, "status": "observd"}, "coverage status"),
        (flow, {**coverage, "status": "unavailable", "observed_moves": 5,
                "pairs_reported": "", "pairs_with_moves": "", "zero_pairs": "",
                "suppressed_pairs": ""}, "must have blank observed_moves"),
        (flow, {**coverage, "suppressed_pairs": 1}, "cannot have suppressed pairs"),
    ]
    for index, (flow_row, coverage_row, message) in enumerate(cases):
        write_csv(result / "domestic_migration.csv", [flow_row])
        write_csv(result / "domestic_migration_coverage.csv", [coverage_row])
        seal()
        with pytest.raises(ValueError, match=message):
            publish_demography(root, tmp_path / f"site-invalid-{index}")


def test_publication_accepts_emitter_suppressed_coverage_rows(run, tmp_path):
    root, result, _, seal = run
    set_verified_sources(result, ["mobility_111111_2024"])
    url = "https://example.test/DojizdkovyProud?TimeExtent=2024"
    flows = [
        {"year": 2024, "origin_code": peer, "origin_name": name,
         "destination_code": "111111", "destination_name": "Zkušební obec", "moves": "",
         "status": "suppressed", "source_id": "mobility_111111_2024", "source_url": url}
        for peer, name in (("222222", "Soused"), ("333333", "Další"))
    ] + [
        {"year": 2024, "origin_code": "111111", "origin_name": "Zkušební obec",
         "destination_code": peer, "destination_name": name, "moves": "",
         "status": "suppressed", "source_id": "mobility_111111_2024", "source_url": url}
        for peer, name in (("222222", "Soused"), ("333333", "Další"))
    ]
    coverage = [
        {"year": 2024, "direction": direction, "status": "suppressed",
         "observed_moves": "", "pairs_reported": 2, "pairs_with_moves": "",
         "zero_pairs": "", "suppressed_pairs": 2,
         "source_id": "mobility_111111_2024", "source_url": url, "reason": "suppressed"}
        for direction in ("in", "out")
    ]
    _write_migration_site(
        result,
        flows,
        coverage,
        {"mobility_111111_2024": {"url": url, "sha256": "known"}},
        seal,
    )
    out = tmp_path / "site-emitter-suppressed"
    publish_demography(root, out)
    page = (out / "index.html").read_text(encoding="utf-8")
    assert "Odkud se lidé přistěhovali a kam se odstěhovali?" in page
    assert (out / "domestic_migration_coverage.csv").is_file()


def test_publication_rejects_contradictory_coverage_and_flows(run, tmp_path):
    root, result, _, seal = run
    set_verified_sources(result, ["mobility_111111_2024"])
    url = "https://example.test/DojizdkovyProud?TimeExtent=2024"
    flow = {
        "year": 2024, "origin_code": "222222", "origin_name": "Soused",
        "destination_code": "111111", "destination_name": "Zkušební obec", "moves": 5,
        "status": "observed", "source_id": "mobility_111111_2024", "source_url": url,
    }
    observed = {
        "year": 2024, "direction": "in", "status": "observed", "observed_moves": 5,
        "pairs_reported": 1, "pairs_with_moves": 1, "zero_pairs": 0, "suppressed_pairs": 0,
        "source_id": "mobility_111111_2024", "source_url": url, "reason": "",
    }
    unavailable = {**observed, "status": "unavailable", "observed_moves": "",
                   "pairs_reported": "", "pairs_with_moves": "", "zero_pairs": "",
                   "suppressed_pairs": "", "reason": "source_unavailable"}
    cases = [
        ([flow], [unavailable], "verified but coverage status"),
        ([flow], [{**observed, "observed_moves": 7}], "observed_moves disagrees"),
        ([flow], [{**observed, "pairs_reported": 2}], "pair counts disagree"),
    ]
    for index, (flow_rows, coverage_rows, message) in enumerate(cases):
        write_csv(result / "domestic_migration.csv", flow_rows)
        write_csv(result / "domestic_migration_coverage.csv", coverage_rows)
        seal()
        with pytest.raises(ValueError, match=message):
            publish_demography(root, tmp_path / f"site-contradiction-{index}")


def test_table_preserves_partial_documented_subtotal_with_limitation(run, tmp_path):
    root, result, _, seal = run
    url = "https://example.test/DojizdkovyProud?TimeExtent=2024"
    flows = [
        {"year": 2024, "origin_code": "222222", "origin_name": "Soused",
         "destination_code": "111111", "destination_name": "Zkušební obec", "moves": 7,
         "status": "observed", "source_id": "mobility_111111_2024", "source_url": url},
        {"year": 2024, "origin_code": "333333", "origin_name": "Další",
         "destination_code": "111111", "destination_name": "Zkušební obec", "moves": "",
         "status": "suppressed", "source_id": "mobility_111111_2024", "source_url": url},
    ]
    coverage = [
        {"year": 2024, "direction": "in", "status": "partial", "observed_moves": 7,
         "pairs_reported": 2, "pairs_with_moves": 1, "zero_pairs": 0, "suppressed_pairs": 1,
         "source_id": "mobility_111111_2024", "source_url": url,
         "reason": "direction_sum_incomplete_due_to_suppressed_values"},
        {"year": 2024, "direction": "out", "status": "unavailable", "observed_moves": "",
         "pairs_reported": "", "pairs_with_moves": "", "zero_pairs": "",
         "suppressed_pairs": "", "source_id": "mobility_111111_2024", "source_url": url,
         "reason": "source_unavailable"},
    ]
    _write_migration_site(
        result, flows, coverage,
        {"mobility_111111_2024": {"url": url, "sha256": "known"}}, seal,
    )
    out = tmp_path / "site-partial-table"
    publish_demography(root, out)
    page = (out / "index.html").read_text(encoding="utf-8")
    assert "Soused (222222)" in page
    assert '<td class="num">7</td>' in page
    assert "neúplné pokrytí směru" in page
    claims = list(csv.DictReader((out / "claim-register.csv").open(encoding="utf-8")))
    row_claim = next(
        claim for claim in claims
        if claim["label"].startswith("Příchody do obce Zkušební obec z obce Soused")
    )
    assert row_claim["value"] == "7"
    assert row_claim["status"] == "reproduced_with_limitations"
    assert row_claim["evidence_ids"] == "MIG-FLOW-2024-222222-111111"
    assert "neúplné pokrytí směru" in row_claim["note"]
