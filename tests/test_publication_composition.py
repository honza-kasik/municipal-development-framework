"""Regression tests for local review publication of validated composition runs."""

# ruff: noqa: E501

import csv
import hashlib
import json
import re
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

import pytest

from municipal_framework import composition
from municipal_framework.cli import main
from municipal_framework.publication_checks import verify_composition_publication
from municipal_framework.publication_composition import publish_composition
from municipal_framework.publication_release import REQUIRED_DECISIONS, release_gate
from tests import test_composition as ct
from tests.test_composition_spatial import make_nine_domain_workspace


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        self.links.extend(value for key, value in attrs if key in {"href", "src"})


def _compose(tmp_path, domains, *, horizon=2030, workspace_kwargs=None):
    runs = make_nine_domain_workspace(tmp_path, **(workspace_kwargs or {}))
    out = tmp_path / "composition"
    checkpoint, _ = composition.run(
        ct.NAME,
        district=ct.DISTRICT,
        domains=domains,
        runs_root=runs,
        out=out,
        to=horizon,
        offline=True,
    )
    return out, runs, checkpoint


def _result(out, checkpoint):
    return Path(out) / "results" / checkpoint["fingerprint"]


def test_publication_finds_input_runs_moved_since_the_first_composition(tmp_path):
    out, runs, first = _compose(tmp_path, ["demography", "finance"])
    publish_composition(out, tmp_path / "before")
    moved = runs.rename(tmp_path / "moved-runs")
    again, reused = composition.run(
        ct.NAME,
        district=ct.DISTRICT,
        domains=["demography", "finance"],
        runs_root=moved,
        out=out,
        to=2030,
        offline=True,
    )
    assert reused and again["fingerprint"] == first["fingerprint"]
    publish_composition(out, tmp_path / "after")
    for page in ("obyvatelstvo.html", "finance.html"):
        assert (tmp_path / "after" / page).read_bytes() == (tmp_path / "before" / page).read_bytes()


def test_owner_release_record_is_bound_to_the_reviewed_build(tmp_path, monkeypatch):
    from municipal_framework import publication_composition as publisher

    run, _, _ = _compose(tmp_path, ["demography"])
    candidate = tmp_path / "candidate"
    interpretation = tmp_path / "interpretation.md"
    interpretation.write_text("Test interpretation.\n", encoding="utf-8")
    options = {"interpretation": interpretation, "ai_tools": ["Test Tool"]}
    manifest = publish_composition(run, candidate, **options)
    assert any("not an owner-approved" in issue for issue in release_gate(candidate))
    for path in candidate.glob("*.html"):
        page = path.read_text(encoding="utf-8").casefold()
        assert "k připomínkám" not in page
        assert "review_candidate" not in page

    record_path = tmp_path / "test-release.json"
    record = {
        "release_state": "approved_public_edition",
        "build_digest": manifest["build_digest"],
        "publisher": "Example Publisher",
        "correction_contact": "corrections@example.org",
        "approved_by": "Example Reviewer",
        "approved_on": "2026-12-16",
        "decisions": dict.fromkeys(REQUIRED_DECISIONS, "approved"),
    }
    record_path.write_text(json.dumps(record), encoding="utf-8")
    approved = tmp_path / "approved"
    approved_manifest = publish_composition(run, approved, release_record=record_path, **options)
    assert approved_manifest["build_digest"] == manifest["build_digest"]
    assert approved_manifest["publisher_authorized"] is True
    assert release_gate(approved) == []
    assert "k připomínkám" not in (approved / "index.html").read_text(encoding="utf-8").casefold()
    inventory = json.loads((approved / "distribution-inventory.json").read_text())
    ai_component = next(
        entry for entry in inventory["components"]
        if entry["component_id"] == "optional-ai-interpretation"
    )
    assert ai_component["rights_decision"].endswith("_approved_by_owner")
    assert "pending human approval" not in " ".join(inventory["license_obligations"])

    # The approval statement is a plain paragraph, so it never pushes the methodology page
    # over the caveat-box limit (an approved Litovel edition failed on that before #50).
    method = (approved / "zdroje-metodika-a-omezeni.html").read_text(encoding="utf-8")
    assert '<p class="release-scope">Vydání schválil(a) Example Reviewer' in method
    assert method.count("caveat") == (candidate / "zdroje-metodika-a-omezeni.html").read_text(
        encoding="utf-8"
    ).count("caveat")
    # Footer credit and independence (issue #50): every page names the framework, the
    # publisher with an optional profile link and states that it is not a municipal document.
    for path in approved.glob("*.html"):
        page = path.read_text(encoding="utf-8")
        assert "Vytvořeno nástrojem <a href=" in page and "Municipal Development Framework</a>" in page
        assert "Nezávislé zpracování veřejných dat, nikoli oficiální dokument ani stanovisko obce" in page
    for path in candidate.glob("*.html"):
        page = path.read_text(encoding="utf-8")
        assert "Municipal Development Framework</a>" in page
        assert "Nezávislé zpracování" not in page
    linked = dict(record, publisher_url="https://example.org/profile")
    record_path.write_text(json.dumps(linked), encoding="utf-8")
    linked_site = tmp_path / "linked"
    publish_composition(run, linked_site, release_record=record_path, **options)
    assert '<a href="https://example.org/profile">Example Publisher</a>' in (
        linked_site / "index.html"
    ).read_text(encoding="utf-8")
    assert release_gate(linked_site) == []
    municipal = dict(record, publisher_is_municipality=True)
    record_path.write_text(json.dumps(municipal), encoding="utf-8")
    municipal_site = tmp_path / "municipal"
    publish_composition(run, municipal_site, release_record=record_path, **options)
    assert "Nezávislé zpracování" not in (municipal_site / "index.html").read_text(encoding="utf-8")
    assert release_gate(municipal_site) == []
    for bad in ({"publisher_url": "http://example.org"}, {"publisher_is_municipality": "yes"}):
        record_path.write_text(json.dumps(dict(record, **bad)), encoding="utf-8")
        with pytest.raises(ValueError, match="Release record refused"):
            publish_composition(run, tmp_path / f"bad-{len(bad)}-{sorted(bad)[0]}", release_record=record_path, **options)
    # The gate notices a page that lost its credit or independence statement.
    index = linked_site / "index.html"
    index.write_text(
        index.read_text(encoding="utf-8").replace("Vytvořeno nástrojem", "Hotovo").replace(
            "Nezávislé zpracování", "Zpracování"
        ),
        encoding="utf-8",
    )
    problems = release_gate(linked_site)
    assert "index.html does not credit Municipal Development Framework" in problems
    assert "index.html does not state that the edition is independent" in problems
    record_path.write_text(json.dumps(record), encoding="utf-8")

    (approved / "manifest.json").write_text("{", encoding="utf-8")
    assert release_gate(approved)

    monkeypatch.setattr(publisher, "load_upstream_runs", lambda _: {"demography": None})
    changed = tmp_path / "summary-only"
    with pytest.raises(ValueError, match="different build"):
        publish_composition(run, changed, release_record=record_path, **options)
    assert not changed.exists()


def test_overview_keeps_the_table_of_scenarios_without_the_input_runs(tmp_path):
    out, runs, _checkpoint = _compose(tmp_path, ["demography", "fiscal", "housing-demand"])
    runs.rename(tmp_path / "elsewhere")
    publish_composition(out, tmp_path / "site")
    page = (tmp_path / "site/index.html").read_text(encoding="utf-8")
    assert 'id="vyhled-scenare"' in page
    assert "Stáhnout roční data scénářů" not in page


def test_publication_composition_subset_is_reproducible_and_complete(tmp_path):
    out, runs, checkpoint = _compose(tmp_path, ["demography", "finance"])
    first, second = tmp_path / "site-one", tmp_path / "site-two"
    manifest = publish_composition(out, first)
    assert manifest == publish_composition(out, second)
    assert manifest["status"] == "generated"
    assert manifest["publisher_authorized"] is False
    assert manifest["release_state"] == "generated"
    assert manifest["publication_contract_version"] == "1.0.0"
    assert manifest["composition_contract_version"] == "2.1.0"
    assert manifest["analysis_fingerprint"] == checkpoint["fingerprint"]
    assert manifest["published_scope"]["domains"] == ["demography", "finance"]
    assert manifest["effective_horizon"] == 2030
    for name, meta in manifest["files"].items():
        assert hashlib.sha256((first / name).read_bytes()).hexdigest() == meta["sha256"]
        assert (first / name).read_bytes() == (second / name).read_bytes()
    pages = {path.name for path in first.glob("*.html")}
    assert {
        "index.html",
        "obyvatelstvo.html",
        "finance.html",
        "souvislosti.html",
        "zdroje-metodika-a-omezeni.html",
    } == pages
    assert not (
        {
            "mapy.html",
            "kapacita.html",
            "uzemni-plany.html",
            "bydleni.html",
            "fiskalni-scenare.html",
            "rud.html",
        }
        & pages
    )
    index = (first / "index.html").read_text(encoding="utf-8")
    assert "bydleni.html" not in index and "mapy.html" not in index
    # Positive same-horizon case: the demographic scenario series ends at the effective horizon.
    same_horizon = json.loads((first / "assets/data/demograficke_scenare.json").read_text(encoding="utf-8"))
    assert same_horizon["years"] == list(range(2026, 2031))
    demography_html = (first / "obyvatelstvo.html").read_text(encoding="utf-8")
    assert "Roční průběh demografických scénářů" in demography_html
    assert "Jak přesný je odhad počtu narozených?" in demography_html
    assert "Pokračování nedávné migrace" in demography_html
    assert "Slabší příchody a silnější odchody" in demography_html
    assert "Výsledek na efektivním horizontu" in demography_html
    for path in sorted(first.glob("*.html")):
        parser = Links()
        parser.feed(path.read_text(encoding="utf-8"))
        for link in parser.links:
            if link and not link.startswith(("#", "http://", "https://", "mailto:", "tel:")):
                assert link.split("#", 1)[0] != "tisk.html"
                assert (first / link.split("#", 1)[0].split("?", 1)[0]).exists(), f"{path.name}: {link}"
    assert "tisk.html" not in manifest["files"]
    # A former address is not a page of the publication.
    pages.remove("souvislosti.html")
    assert set(manifest["published_pages"]) == pages
    assert set(manifest["published_scope"]["pages"]) == pages
    assert (first / "ATTRIBUTION.md").is_file()
    assert (first / "distribution-inventory.json").is_file()
    assert (first / "claim-register.csv").is_file()
    assert (first / "finding-register.csv").is_file()
    assert (first / "evidence-public.json").is_file()
    inventory = json.loads((first / "distribution-inventory.json").read_text(encoding="utf-8"))
    assert inventory["status"] == "generated"
    assert inventory["publisher_authorized"] is False
    assert inventory["components"] and inventory["license_obligations"]
    assert inventory["unresolved_components"] == []
    actual = {
        path.relative_to(first).as_posix()
        for path in first.rglob("*")
        if path.is_file() and path.name not in {"manifest.json", "distribution-inventory.json"}
    }
    assert set(inventory["files"]) == actual
    validation = json.loads((first / "publication-validation.json").read_text(encoding="utf-8"))
    assert validation["status"] == "passed"
    evidence = json.loads((first / "evidence-public.json").read_text(encoding="utf-8"))
    assert evidence["findings"]
    assert all(item["usable"] is True for item in evidence["findings"])
    assert verify_composition_publication(first) == []
    # no private invocation paths or execution metadata in distributed files
    for path in first.rglob("*"):
        if path.is_file() and path.suffix in {".html", ".json", ".js", ".csv", ".md", ".txt"}:
            text = path.read_text(encoding="utf-8")
            assert str(tmp_path) not in text
            assert "execution.json" not in text
    # output safety
    with pytest.raises(ValueError, match="empty publication"):
        publish_composition(out, first)
    with pytest.raises(ValueError, match="outside the run"):
        publish_composition(out, out / "site")


def test_publication_composition_cli_interpretation_and_tamper_rejection(tmp_path, capsys):
    out, runs, checkpoint = _compose(tmp_path, ["demography", "finance"])
    interpretation = tmp_path / "interpretation.md"
    interpretation.write_text(
        "# Komentář\n\n**Oddělený text.** <script>alert(1)</script> "
        "[bad](javascript:alert(1)) [evidence](evidence-public.json)\n",
        encoding="utf-8",
    )
    site = tmp_path / "site"
    code = main(
        [
            "publish-composition",
            str(out),
            "--out",
            str(site),
            "--interpretation",
            str(interpretation),
            "--ai-tool",
            "Test agent",
        ]
    )
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["publisher_authorized"] is False
    assert payload["ai_tools"] == ["Test agent"]
    method = (site / "zdroje-metodika-a-omezeni.html").read_text(encoding="utf-8")
    assert "Oddělený text." in method
    assert "<script>alert(1)</script>" not in method
    assert 'href="javascript:' not in method
    with pytest.raises(ValueError, match="ai-tool"):
        publish_composition(out, tmp_path / "site-missing-tools", interpretation)
    inside = out / "interpretation.md"
    inside.write_text("# uvnitř běhu\n", encoding="utf-8")
    with pytest.raises(ValueError, match="separately"):
        publish_composition(out, tmp_path / "site-inside", inside, ["Test agent"])
    inside.unlink()

    # A file added by the file manager does not block the publication.
    (_result(out, checkpoint) / ".DS_Store").write_bytes(b"finder")
    publish_composition(out, tmp_path / "site-after-finder")

    # Tampered composition analytical output is rejected before writing a site.
    composed = _result(out, checkpoint)
    (composed / "manifest.json").write_text(
        (composed / "manifest.json").read_text() + " ", encoding="utf-8"
    )
    bad_site = tmp_path / "site-bad"
    with pytest.raises(ValueError, match="hash differs"):
        publish_composition(out, bad_site)
    assert not bad_site.exists()


def test_publication_composition_unavailable_geometry_does_not_invent_capacity(tmp_path):
    out, runs, checkpoint = _compose(
        tmp_path,
        ["spatial", "spatial-planning", "spatial-capacity"],
        workspace_kwargs={
            "capacity_kwargs": {"unavailable_geometry": True},
            "planning_kwargs": {"effective_plan_area_count": 0},
        },
    )
    site = tmp_path / "site"
    manifest = publish_composition(out, site)
    assert manifest["published_scope"]["maps_available"] is False
    assert manifest["published_scope"]["map_layers"] == []
    capacity = (site / "kapacita.html").read_text(encoding="utf-8")
    assert "Varianty kapacity nejsou v tomto ověřeném běhu použitelné" in capacity
    assert "kapacitní mapa se nevytváří" in capacity.lower() or "kapacitní mapa" in capacity.lower()
    planning = (site / "uzemni-plany.html").read_text(encoding="utf-8")
    assert "není k dispozici účinná strojově čitelná geometrie" in planning.lower()
    assert (
        "Srovnání kapacity s podmíněnou potřebou bydlení není pro tento efektivní horizont"
        in capacity
    )
    assert not (site / "assets" / "data" / "geoMap.json").exists()
    assert not (site / "data" / "capacity-comparison.csv").exists()


def test_publication_composition_rejects_failed_and_tampered_upstream(tmp_path):
    out, runs, checkpoint = _compose(tmp_path, ["demography", "finance"])
    # Failed composition state cannot become an accepted publication input.
    cp_path = out / "checkpoint.json"
    original = cp_path.read_text(encoding="utf-8")
    cp = json.loads(original)
    cp["state"] = "validation_failed"
    cp["validation_status"] = "validation_failed"
    cp_path.write_text(json.dumps(cp), encoding="utf-8")
    with pytest.raises(ValueError, match="not an accepted publication input"):
        publish_composition(out, tmp_path / "site-failed")
    cp_path.write_text(original, encoding="utf-8")
    # Tampered upstream analytical output is rejected by dependency verification.
    upstream = runs / "finance"
    up_cp = json.loads((upstream / "checkpoint.json").read_text(encoding="utf-8"))
    result = upstream / up_cp.get("result_directory", "")
    target = next(path for path in sorted(result.glob("*.csv")) if path.is_file())
    target.write_text(target.read_text(encoding="utf-8") + "tampered\n", encoding="utf-8")
    bad_site = tmp_path / "site-tampered-upstream"
    with pytest.raises(ValueError, match="rejected|hash differs"):
        publish_composition(out, bad_site)
    assert not bad_site.exists()


def test_capacity_page_without_the_central_gross_capacity(tmp_path, monkeypatch):
    from municipal_framework.publication_pages import spatial_capacity as page

    monkeypatch.setattr(page, "capacity_answer", lambda _context: None)
    out, _runs, _checkpoint = _compose(tmp_path, ["spatial", "spatial-planning", "spatial-capacity"])
    publish_composition(out, tmp_path / "site")
    capacity = (tmp_path / "site" / "kapacita.html").read_text(encoding="utf-8")
    assert "vešlo ve střední variantě, tento výpočet neobsahuje" in capacity
    assert "Bude to stačit?" not in capacity
    assert "Podrobné hodnoty variant" in capacity


def test_publication_composition_withholds_longer_horizon_comparison(tmp_path):
    out, runs, checkpoint = _compose(
        tmp_path,
        [
            "demography",
            "housing",
            "housing-demand",
            "spatial",
            "spatial-planning",
            "spatial-capacity",
        ],
        horizon=2030,
        workspace_kwargs={"horizon_year": 2040},
    )
    site = tmp_path / "site"
    manifest = publish_composition(out, site)
    assert manifest["effective_horizon"] == 2030
    capacity = (site / "kapacita.html").read_text(encoding="utf-8")
    assert (
        "Srovnání kapacity s podmíněnou potřebou bydlení není pro tento efektivní horizont"
        in capacity
    )
    assert "upstream_demand_horizon_beyond_effective_horizon" in capacity
    assert not (site / "data" / "capacity-comparison.csv").exists()
    import csv

    capacity_scenarios_path = site / "data" / "capacity-scenarios.csv"
    if capacity_scenarios_path.exists():
        capacity_rows = list(csv.DictReader(capacity_scenarios_path.open(encoding="utf-8")))
        assert not any(
            row.get("metric") == "static_gross_capacity_minus_model_requirement_dwellings"
            for row in capacity_rows
        )
    evidence = json.loads((site / "evidence-public.json").read_text(encoding="utf-8"))
    comparison = [
        finding
        for finding in evidence["findings"]
        if finding.get("dataset") == "capacity_demand_comparison.csv"
    ]
    assert comparison == []
    # static capacity remains present and usable
    assert "Podmíněná hrubá nová kapacita" in capacity or "Hrubá nová stavební kapacita" in capacity
    # P1: 2040 upstream dependencies rendered into a 2030 publication end at 2030 everywhere.
    for dataset_name in ("demograficke_scenare", "potreba_bydleni"):
        dataset = json.loads(
            (site / f"assets/data/{dataset_name}.json").read_text(encoding="utf-8")
        )
        assert dataset["years"], dataset_name
        assert max(dataset["years"]) == 2030, dataset_name
        assert all(year <= 2030 for year in dataset["years"]), dataset_name
        js_text = (site / f"assets/data/{dataset_name}.js").read_text(encoding="utf-8")
        assert "2031" not in js_text and "2040" not in js_text, dataset_name
    linked = csv.DictReader((site / "data/scenario-linkage.csv").open(encoding="utf-8"))
    assert {row["horizon_year"] for row in linked} <= {"2030"}
    indicators = csv.DictReader((site / "data/integrated-indicators.csv").open(encoding="utf-8"))
    for row in indicators:
        year = row.get("year")
        if year and year.isdigit():
            assert int(year) <= 2030, row
    for finding in evidence["findings"]:
        if isinstance(finding.get("year"), (int, float)):
            assert finding["year"] <= 2030, finding.get("id")
    register = list(csv.DictReader((site / "finding-register.csv").open(encoding="utf-8")))
    for row in register:
        if row["exclusion_reason"] == "beyond_effective_composition_horizon":
            assert row["disposition"] == "excluded" and row["usable"] == "False"
    demography_html = (site / "obyvatelstvo.html").read_text(encoding="utf-8")
    housing_demand_html = (site / "potreba-bydleni.html").read_text(encoding="utf-8")
    assert "Roční průběh demografických scénářů do efektivního horizontu 2030" in demography_html
    assert "Roční průběh scénářů bydlení do roku 2030" in housing_demand_html
    overview = (site / "index.html").read_text(encoding="utf-8")
    assert f'<h1 id="vyhled">{ct.NAME} do roku 2030</h1>' in overview
    assert overview.index("Jak se může změnit počet obyvatel") < overview.index(
        "Stáhnout roční data scénářů"
    ) < overview.index('id="rozsah-publikace"')
    assert 'class="page-contents compact-contents"' in overview
    population_chart = re.search(
        r'<figure class="line-chart static-figure">.*?</figure>', overview, re.DOTALL
    )
    assert population_chart and 'class="line-curve"' in population_chart[0]
    assert "2026" in population_chart[0] and "2030" in population_chart[0]
    # The first overview chart separates observed history from conditional scenarios.
    assert 'line-series-observed' in population_chart[0]
    assert 'line-observed-band' in population_chart[0]
    assert 'skutečný vývoj' in population_chart[0]
    assert 'scénáře od 2026' in population_chart[0]
    assert "Počet obyvatel k 31. 12. – skutečný vývoj" in overview
    assert "Počet obyvatel k 31. 12. – podmíněné scénáře" in overview
    assert 'class="outlook-annual-values"><summary>Přesné roční hodnoty' in overview
    assert 'aria-label="Na této stránce"' in housing_demand_html
    assert 'href="#predpoklady-bydleni"' in housing_demand_html
    with (site / "data" / "scenario-series.csv").open(encoding="utf-8") as stream:
        series = list(csv.DictReader(stream))
    assert series and max(int(row["year"]) for row in series) == 2030
    assert all(row["source_run_fingerprint"] for row in series)


def test_publication_composition_does_not_publish_rejected_capacity_values(tmp_path):
    out, runs, checkpoint = _compose(
        tmp_path,
        ["spatial", "spatial-planning", "spatial-capacity"],
        workspace_kwargs={
            "capacity_kwargs": {
                "summary_overrides": {
                    "central": {"status": "rejected"},
                }
            }
        },
    )
    site = tmp_path / "site"
    manifest = publish_composition(out, site)
    capacity = (site / "kapacita.html").read_text(encoding="utf-8")
    # Rejected central scenario values are gated and never shown as facts.
    assert "Varianty kapacity nejsou v tomto ověřeném běhu použitelné" in capacity
    # The fingerprint of a linked file can contain any digits.
    shown = re.sub(r"\?v=[0-9a-f]+", "", capacity)
    assert "361" not in shown and "531" not in shown
    assert manifest["published_scope"]["maps_available"] is False
    evidence = json.loads((site / "evidence-public.json").read_text(encoding="utf-8"))
    assert all(item["usable"] is True for item in evidence["findings"])


def test_publication_composition_history_only_has_no_scenario_series(tmp_path):
    ct.make_history_demography(tmp_path)
    out = tmp_path / "history-composition"
    checkpoint, _ = composition.run(
        ct.NAME,
        district=ct.DISTRICT,
        domains=["demography"],
        runs_root=tmp_path / "runs",
        out=out,
        offline=True,
    )
    assert checkpoint["state"] in {"complete_with_limitations", "complete", "complete_with_projection_limitations"}
    site = tmp_path / "history-site"
    manifest = publish_composition(out, site)
    assert manifest["effective_horizon"] is None
    assert not (site / "assets/data/demograficke_scenare.json").exists()
    html = (site / "obyvatelstvo.html").read_text(encoding="utf-8")
    assert "historický režim" in html
    assert "Podmíněné demografické scénáře nejsou" in html
    annual_path = site / "assets/data/demografie.json"
    if annual_path.exists():
        data = json.loads(annual_path.read_text(encoding="utf-8"))
        assert max(data["years"]) <= 2025
    assert "Roční průběh demografických scénářů" not in html
    method = (site / "zdroje-metodika-a-omezeni.html").read_text(encoding="utf-8")
    assert "Vnitrostátní stěhování" not in method


def test_publication_composition_scenario_guides_layout_and_claims(tmp_path):
    import csv

    domains = [
        "demography",
        "finance",
        "rud",
        "fiscal",
        "housing",
        "housing-demand",
        "spatial",
        "spatial-planning",
        "spatial-capacity",
    ]
    out, runs, checkpoint = _compose(tmp_path, domains)
    site = tmp_path / "site-full"
    publish_composition(out, site)
    pages = {path.name: path.read_text(encoding="utf-8") for path in site.glob("*.html")}
    # P2: reusable layout and table markup; no composition-wide arbitrary wrapping.
    css = (site / "styles.css").read_text(encoding="utf-8")
    assert ".composition-publication main { overflow-wrap: anywhere" not in css
    assert "max-width: 88rem" in css
    # Map detail columns wrap instead of overlapping and map zoom targets the pointer.
    assert ".geo-panel dt," in css and "minmax(0, 1fr)" in css
    assert "touch-action: none" in css
    lvd_js = (site / "assets/lvd.js").read_text(encoding="utf-8")
    assert "GeoMap.prototype.zoomAt" in lvd_js
    assert "GeoMap.prototype.clientToMap" in lvd_js
    assert "MAP_PROPERTY_LABELS" in lvd_js
    assert "MAP_VALUE_LABELS" in lvd_js
    # Local stylesheets and scripts carry a content fingerprint so a static host
    # cannot pair an updated page with a cached outdated asset.
    from municipal_framework.profile import sha256 as file_sha256

    for name, page_html in pages.items():
        references = re.findall(
            r'(?:<link rel="stylesheet" href="|<script src=")([^"]+)"', page_html
        )
        assert references, name
        for reference in references:
            asset, _, version = reference.partition("?v=")
            assert version == file_sha256(site / asset)[:12], (name, reference)
    for path in site.glob("*.html"):
        page_html = path.read_text(encoding="utf-8")
        if "<table" not in page_html:
            continue
        assert 'class="table-wrap' in page_html, path.name
        assert 'role="region"' in page_html, path.name
        assert 'tabindex="0"' in page_html, path.name
        assert "table-hint" in page_html, path.name
    # The former page on links between topics only leads to the overview.
    moved = pages["souvislosti.html"]
    assert 'content="0; url=index.html"' in moved and '<a href="index.html">' in moved
    assert all("souvislosti" not in text for text in pages.values())
    assert 'id="vyhled-scenare"' in pages["index.html"]
    method = pages["zdroje-metodika-a-omezeni.html"]
    assert 'id="kontroly"' in method and 'id="co-nerikaji"' in method
    assert "v pořádku" in method
    assert "Technické diagnostické údaje kontrol" in method
    assert "strukturovaném důkazu" not in method
    visible_cross = re.sub(r"<details.*?</details>", "", method, flags=re.DOTALL)
    visible_cross = re.sub(r"<[^>]+>", " ", visible_cross)
    assert "municipality_identity" not in visible_cross
    assert "joint_stress" not in visible_cross
    # P3: canonical Czech scenario labels and scenario catalogue on pages and in method guide.
    demography = pages["obyvatelstvo.html"]
    for label in (
        "Pokračování nedávné migrace",
        "Slabší příchody a silnější odchody",
    ):
        assert label in demography
    # The complete canonical demographic label set and the clarification of zero migration are
    # reused from the shared Czech demography labels rather than duplicated raw identifiers.
    from municipal_framework.cz.demography_labels import SCENARIOS_CS
    from municipal_framework.publication_common import DEMOGRAPHIC_PURPOSE_CS, scenario_label

    assert scenario_label("recent", "demography") == SCENARIOS_CS["recent"]
    assert scenario_label("zero", "demography") == "Bez přistěhování a vystěhování"
    assert "Nejde o nulový populační růst" in DEMOGRAPHIC_PURPOSE_CS["zero"]
    assert scenario_label("joint_stress", "demography") == SCENARIOS_CS["joint_stress"]
    for phrase in (
        "Význam:",
        "Vztah k referenčnímu scénáři:",
        "Výchozí stav:",
        "Migrace:",
        "Plodnost:",
        "Úmrtnost:",
        "Věková struktura:",
        "Výsledek na efektivním horizontu:",
        "Společná nastavení demografických scénářů",
        "Identifikátor scénáře v datech",
        "zdroje-metodika-a-omezeni.html#scenare-demografie",
    ):
        assert phrase in demography
    housing_demand = pages["potreba-bydleni.html"]
    for phrase in (
        "Předpoklady scénářů bydlení",
        "Roční průběh scénářů bydlení",
        "Vybraný profil domácností",
        "Společná nastavení vybraného scénáře",
        "zdroje-metodika-a-omezeni.html#scenare-bydleni",
        "Podrobné číselné předpoklady nejsou v ověřeném souboru parametrů k dispozici",
    ):
        assert phrase in housing_demand
    from municipal_framework.publication_common import HOUSING_OPTION_LABELS_CS

    assert HOUSING_OPTION_LABELS_CS["household_size_change_per_year"] == (
        "Roční změna průměrné velikosti domácnosti od sčítání 2021 (podíl)"
    )
    fiscal = pages["fiskalni-scenare.html"]
    for phrase in (
        "Vyhláška č.",
        "Daňový základ – rozhodný rok",
        "Společné předpoklady fiskálního modelu",
        "Reálné roční tempo růstu daňového základu (citlivosti)",
        "zdroje-metodika-a-omezeni.html#scenare-fiskalni",
    ):
        assert phrase in fiscal
    capacity = pages["kapacita.html"]
    for phrase in (
        "Všechny předpoklady variant",
        "Hustota bydlení na čistý rezidenční hektar",
        "Střední varianta",
        "Meze nejsou přesné odhady",
        "zdroje-metodika-a-omezeni.html#scenare-kapacity",
    ):
        assert phrase in capacity
    method = pages["zdroje-metodika-a-omezeni.html"]
    # The charts of the housing need link here for the meaning of every scenario they show.
    assert 'href="zdroje-metodika-a-omezeni.html#scenare-demografie"' in housing_demand
    catalogue = method.split('id="scenare-demografie"')[1].split('id="scenare-bydleni"')[0]
    assert scenario_label("constant_population", "demography") in catalogue
    for anchor in (
        'id="rozsah"',
        'id="scenare"',
        'id="scenare-demografie"',
        'id="scenare-bydleni"',
        'id="scenare-fiskalni"',
        'id="scenare-kapacity"',
        'id="slovnik"',
        'id="overeni"',
        'id="pojem-rud-rozdil"',
        'id="pojem-jednotky"',
        'id="pojem-meze"',
        'id="pojem-vrstevnici"',
        'id="odvozene-ukazatele"',
        "Rodiny scénářů a jejich význam",
        "Kumulativní rozdíl RUD",
    ):
        assert anchor in method
    # P4: collapsed verification details, honest non-script tables and substantial claim coverage.
    assert method.count('<details class="verification-details">') >= 2
    # #38: evidence stays machine-readable in data-evidence, readers get one quiet
    # source line per block and no visible evidence identifiers or badges.
    assert '<p class="source-line" data-evidence="' in demography
    assert "Ověřené identifikátory podkladů" not in demography
    assert "<!--source-providers-->" not in demography
    for page_html in pages.values():
        assert page_html.count('<p class="table-hint">') <= 1
    for table_caption in (
        "Historické roční údaje obce",
        "Roční průběh demografických scénářů",
        "Roční průběh scénářů bydlení",
        "Fiskální předpoklady a jejich charakter",
        "Varianty kapacity – použité předpoklady a jejich charakter",
    ):
        assert any(table_caption in page for page in pages.values())
    assert "Slovník pojmů" in method
    claims = list(csv.DictReader((site / "claim-register.csv").open(encoding="utf-8")))
    assert len(claims) > 150
    numeric_claims = [claim for claim in claims if claim.get("value") not in {"", None}]
    assert len(numeric_claims) > 120
    assert any(
        claim["page"] == "obyvatelstvo"
        and "Roční průběh demografických scénářů" in claim["section"]
        and claim["value"] != ""
        for claim in claims
    )
    assert any(
        claim["page"] == "potreba-bydleni"
        and "Roční průběh scénářů bydlení" in claim["section"]
        and claim["value"] != ""
        for claim in claims
    )
    assert any(
        claim["page"] == "finance" and "Roční finanční ukazatele" in claim["section"]
        for claim in claims
    )
    for claim in claims:
        assert claim["evidence_ids"] or claim["source_reference"], claim


@pytest.mark.parametrize("bounded", ["bounded", "bounded_uncertain_raw_area"])
def test_scenario_series_uses_scoped_annual_inputs_and_keeps_bounds(bounded):
    from types import SimpleNamespace

    from municipal_framework.publication_composition import _scenario_series

    housing_id = "recent|recent_pace|reference"
    housing_row = {
        "scenario_id": housing_id,
        "demographic_scenario": "recent",
        "assumption_profile": "recent_pace",
        "stock_scenario": "reference",
        "year": "2030",
        "status": "conditional_scenario",
        "population": "900",
        "household_population": "840",
        "occupied_dwellings": "400",
        "cumulative_gross_new_construction": "0",
    }
    fiscal_row = {
        "scenario": "recent",
        "year": "2030",
        "population_reference_date": "2030-01-01",
        "tax_base_year": "2025",
        "status": bounded,
        "annual_difference_vs_constant_population_lower_czk": "-500",
        "annual_difference_vs_constant_population_upper_czk": "-300",
        "cumulative_status": "unavailable",
        "cumulative_difference_vs_constant_population_czk": "999",
    }
    demography_row = {
        "municipality_code": "123456", "scenario": "recent", "reference_date": "2030-12-31",
        "closing_population": "990", "births": "10", "deaths": "9", "net_migration": "1",
        "arrivals": "5", "departures": "4",
    }
    inputs = {
        "demography": [demography_row],
        "housing-demand": [housing_row, {**housing_row, "year": "2031"}],
        "fiscal": [fiscal_row],
    }
    clipped = {
        "year": 2040,
        "usable": False,
        "consumption_status": "unavailable",
        "composition_scope_status": "excluded_upstream_beyond_effective_horizon",
        "kind": "conditional_scenario",
    }
    context = SimpleNamespace(
        effective_horizon=2030,
        code="123456",
        highlights={"demography": {"scenarios": {"recent": {"usable": True, "year": 2030}}}},
        manifest={"domains": {}},
        upstream_rows=lambda domain, _: inputs[domain],
        findings=[
            {
                **clipped, "domain": "housing-demand", "scenario_id": housing_id,
                "original_status": "validated_with_limitations", "field": metric,
            }
            for metric in ("horizon_occupied_dwellings", "cumulative_gross_new_construction")
        ] + [{
            **clipped, "domain": "fiscal", "scenario": "recent", "original_status": bounded,
            "field": "cumulative_difference_vs_constant_population_czk",
        }],
    )

    output = {row["metric"]: row for row in _scenario_series(context)}
    assert {row["year"] for row in output.values()} == {2030}
    assert not any(row["evidence_id"] for row in output.values())
    assert output["modelled_household_persons_per_occupied_dwelling"]["value"] == 2.1
    assert output["cumulative_gross_new_construction"]["value"] == 0
    assert output["annual_difference_vs_constant_population_czk"]["value"] is None
    assert output["annual_difference_vs_constant_population_czk"]["value_lower"] == -500
    assert output["annual_difference_vs_constant_population_czk"]["price_base_year"] == 2025
    assert "cumulative_difference_vs_constant_population_czk" not in output
    assert "population" not in output  # No admitted population finding.
    assert "losses" not in output  # Missing observations stay missing.
    assert output["arrivals"]["value"] == 5
    assert output["departures"]["value"] == 4
    assert output["net_migration"]["value"] == 1

    context.findings[-1]["original_status"] = "rejected"
    assert not any(row["domain"] == "fiscal" for row in _scenario_series(context))
    context.effective_horizon = None
    assert _scenario_series(context) == []


def test_outlook_line_chart_preserves_negative_values_and_unavailable_years():
    from types import SimpleNamespace

    from municipal_framework.publication_outlook import scenario_chart

    metric = "annual_difference_vs_constant_population_czk"
    claims = []
    context = SimpleNamespace(
        scenario_series=[
            {
                "scenario": "recent", "domain": "fiscal", "metric": metric,
                "year": year, "value": value, "unit": "CZK", "status": "exact",
                "source_reference": f"upstream:fiscal:annual.csv:year={year}",
            }
            for year, value in ((2026, 0), (2027, None), (2028, -20_000_000))
        ],
        add_claim=lambda *args, **kwargs: claims.append(kwargs),
    )
    chart = scenario_chart(
        context, ["recent"], "fiscal", metric, "Roční rozdíl příjmů", unit="mil. Kč",
        divisor=1_000_000, digits=0,
    )
    path = re.search(r'class="line-curve" d="([^"]+)"', chart)[1]
    assert path.count("M") == 2 and "L" not in path
    assert "2027" in chart and "—" in chart
    assert "−20" in chart
    assert [claim["value"] for claim in claims] == [0, -20_000_000]
    # Housing occupancy line chart uses decimal ticks and explicit Czech profile labels.
    occupancy_claims = []
    occupancy_context = SimpleNamespace(
        scenario_series=[
            {
                "scenario": "recent|recent_pace|reference", "domain": "housing-demand",
                "metric": "modelled_household_persons_per_occupied_dwelling", "year": year,
                "value": value, "unit": "osob/byt", "status": "conditional",
                "source_reference": f"upstream:housing-demand:demand_scenarios_annual.csv:year={year}",
            }
            for year, value in ((2026, 2.36), (2027, 2.30), (2028, 2.14))
        ],
        add_claim=lambda *args, **kwargs: occupancy_claims.append(kwargs),
    )
    occupancy_chart = scenario_chart(
        occupancy_context, ["recent|recent_pace|reference"], "housing-demand",
        "modelled_household_persons_per_occupied_dwelling", "Osob na obydlený byt v čase",
        unit="osob/byt", digits=2, tick_digits=2,
        labels={"recent|recent_pace|reference": "Nedávné tempo změny velikosti domácností"},
    )
    assert "Nedávné tempo změny velikosti domácností" in occupancy_chart
    assert "2,30" in occupancy_chart and "2,10" in occupancy_chart
    assert [claim["value"] for claim in occupancy_claims] == [2.36, 2.30, 2.14]


def test_peer_migration_fixed_cohort_rates_export_and_incomplete_exclusions():
    from types import SimpleNamespace

    from municipal_framework.peer_migration import export_rows, migration_rates
    from municipal_framework.publication_pages.outlook_migration import build_peer_migration

    def row(code, year, immigration, emigration, net, population, **extra):
        base = {
            "municipality_code": code,
            "year": str(year),
            "immigration": str(immigration),
            "emigration": str(emigration),
            "net_migration": str(net),
            "population_midyear": str(population),
            "population_exposure": str(population),
            "natural_change": "-10",
            "status": "verified",
            "migration_status": "verified",
            "population_status": "verified",
            "territorial_break": "False",
            "census_break": "False",
            "housing_method_break": "False",
            "reason": "",
        }
        base.update(extra)
        return base

    rows = []
    for year in (2023, 2024, 2025):
        rows.append(row("F", year, 100, 80, 20, 1000))
        rows.append(row("P1", year, 50, 70, -20, 1000))
        rows.append(row("P2", year, 90, 50, 40, 1000))
        rows.append(row("P6", year, 10, 10, 0, 1000))
    rows.extend([
        row("P3", 2023, 10, 10, 0, 1000),
        row("P3", 2024, 10, "", 0, 1000),
        row("P3", 2025, 10, 10, 0, 1000),
        row("P4", 2023, 10, 10, 0, 1000, status="rejected"),
        row("P4", 2024, 10, 10, 0, 1000),
        row("P4", 2025, 10, 10, 0, 1000),
        row("P5", 2023, 10, 10, 0, 1000),
        row("P5", 2024, 10, 10, 0, 1000, territorial_break="True", reason="territorial_break"),
        row("P5", 2025, 10, 10, 0, 1000, census_break="True", reason="census_break"),
    ])
    membership = [
        {"municipality_code": "F", "municipality": "Testov", "district": "Test", "cohort": "fixed"},
        {"municipality_code": "P1", "municipality": "Jedna", "district": "Test", "cohort": "fixed"},
        {"municipality_code": "P2", "municipality": "Dvě", "district": "Test", "cohort": "fixed"},
        {"municipality_code": "P3", "municipality": "Tři", "district": "Test", "cohort": "fixed"},
        {"municipality_code": "P4", "municipality": "Čtyři", "district": "Test", "cohort": "fixed"},
        {"municipality_code": "P5", "municipality": "Pět", "district": "Test", "cohort": "fixed"},
        {"municipality_code": "P6", "municipality": "Šest", "district": "Test", "cohort": "dynamic"},
    ]
    result = migration_rates(
        rows, membership, "F", selection={"population_band": [500, 1500]},
        options={"mode": "auto"},
    )
    assert result["available"] is True
    assert result["years"] == [2023, 2024, 2025]
    assert result["included_municipalities"] == 2
    assert result["fixed_cohort_municipalities"] == 5
    assert result["excluded_municipalities"] == 3
    assert result["focus_rates"]["immigration_per_1000"] == 100.0
    assert result["focus_rates"]["emigration_per_1000"] == 80.0
    assert result["focus_rates"]["net_migration_per_1000"] == 20.0
    assert result["peer_median_rates"]["immigration_per_1000"] == 70.0
    assert result["peer_median_rates"]["emigration_per_1000"] == 60.0
    assert result["peer_median_rates"]["net_migration_per_1000"] == 10.0
    assert result["focus_totals"]["net_migration_total"] == 60.0
    assert result["focus_totals"]["natural_change_total"] == -30.0
    exported = export_rows(result)
    by_metric = {item["metric"]: item for item in exported}
    assert by_metric["immigration_per_1000"]["focus_value"] == 100.0
    assert by_metric["immigration_per_1000"]["peer_median"] == 70.0
    assert by_metric["emigration_per_1000"]["peer_median"] == 60.0
    assert by_metric["net_migration_per_1000"]["peer_median"] == 10.0
    assert by_metric["immigration_total"]["focus_value"] == 300.0
    claims = []
    context = SimpleNamespace(town="Testov", defer_claim=lambda *a, **k: claims.append(k))
    rendered = build_peer_migration(context, result)
    assert "100,0" in rendered and "70,0" in rendered
    assert "Krátká odpověď" in rendered
    assert "Do obce Testov přicházelo více lidí než do typické podobně velké obce" in rendered
    custom = migration_rates(
        rows, membership, "F", selection={"population_band": [900, 1100]},
        options={"mode": "auto", "peer_min": 900, "peer_max": 1100},
    )
    assert export_rows(custom)[0]["cohort_rule"] == "user_supplied_population_band"
    custom_html = build_peer_migration(context, custom)
    assert "900–1" in custom_html and "50–150 %" not in custom_html
    assert "typické obce ze srovnávané skupiny" in custom_html
    explicit = migration_rates(
        rows, membership + [{"municipality_code": "P6", "cohort": "explicit"}],
        "F", selection={"mode": "explicit"},
    )
    assert explicit["included_municipalities"] == 1
    assert explicit["peer_median_rates"]["immigration_per_1000"] == 10.0
    assert "výslovně vybrané obce" in build_peer_migration(context, explicit)

    assert "Medián 2 podobně velkých obcí" in rendered
    assert "chybějící" in rendered
    # Rejected / incomplete / broken observations are excluded, never replaced by zero.
    assert len(claims) >= 9
    assert all(item.get("source_reference") for item in claims)


def test_publication_narrow_history_window_binds_population_evidence_to_exact_year(tmp_path):
    """A narrower --from/--through window than the dependency run must not cite later endpoints."""
    populations = {2021: 1100.0, 2022: 1080.0, 2023: 1060.0, 2024: 1040.0, 2025: 1000.0}
    findings = [
        {"id": "POP-START", "kind": "observed", "year": 2021, "value": 1100.0, "source_ids": ["mos_2025"]},
        {"id": "POP-END", "kind": "observed", "year": 2025, "value": 1000.0, "source_ids": ["mos_2025"]},
        {
            "id": "POP-CHANGE", "kind": "observed", "year": 2025, "baseline_year": 2021,
            "value": -100.0, "source_ids": ["mos_2025"],
        },
    ]
    ct.make_demography(tmp_path, population_by_year=populations, findings=findings)
    out = tmp_path / "composition"
    composition.run(
        ct.NAME, district=ct.DISTRICT, domains=["demography"], runs_root=tmp_path / "runs",
        out=out, to=2030, first=2021, through=2023, offline=True,
    )
    site = tmp_path / "site"
    manifest = publish_composition(out, site)
    assert manifest["status"] == "generated"
    validation = json.loads((site / "publication-validation.json").read_text(encoding="utf-8"))
    assert validation["status"] == "passed"
    assert verify_composition_publication(site) == []
    with (site / "claim-register.csv").open(encoding="utf-8", newline="") as stream:
        claims = list(csv.DictReader(stream))
    end_claims = [row for row in claims if row["label"] in {"Obyvatelé 2023", "Počet obyvatel na konci okna"}]
    assert end_claims and all(float(row["value"]) == 1060.0 for row in end_claims)
    # The 2025 endpoint finding describes another period and must not back a 2023 value.
    assert not any("demography:POP-END" in row["evidence_ids"] for row in claims)
    assert not any("demography:POP-CHANGE" in row["evidence_ids"] for row in claims)
    change = [row for row in claims if row["label"] == "Změna 2021–2023"]
    assert change and float(change[0]["value"]) == -40.0
    start = [row for row in claims if row["label"] == "Obyvatelé 2021"]
    assert start and "demography:POP-START" in start[0]["evidence_ids"]
    # Historical series stop at the requested observation end.
    observed_years = {
        row["label"] for row in claims if row["label"].startswith("Skutečný počet obyvatel (")
    }
    assert "Skutečný počet obyvatel (2023)" in observed_years
    assert not observed_years & {"Skutečný počet obyvatel (2024)", "Skutečný počet obyvatel (2025)"}
    # The projection opening stock (31 Dec 2025) is never replaced by the window's 2023 value.
    for page in ("obyvatelstvo.html", "zdroje-metodika-a-omezeni.html"):
        text = re.sub(r"\s+", " ", (site / page).read_text(encoding="utf-8").replace("\xa0", " "))
        assert "Výchozí populace k 31. 12. 2025: 1 000 osob" in text, page
        assert "Výchozí populace k 31. 12. 2025: 1 060" not in text, page


def test_peer_band_wording_claims_50_150_only_for_adaptive_band():
    from municipal_framework.publication_common import (
        peer_band_is_adaptive_50_150,
        peer_band_rule_text,
    )

    adaptive = {"band_source": "adaptive", "band_rule": {"id": "multiplicative_50_150_v1"}, "population_band": [5, 15]}
    user = {"band_source": "user", "band_rule": {"id": "user_supplied"}, "population_band": [3000, 20000]}
    assert peer_band_is_adaptive_50_150(adaptive)
    assert peer_band_rule_text(adaptive, adaptive_text=" (50–150 %)") == " (50–150 %)"
    assert not peer_band_is_adaptive_50_150(user)
    assert "50–150" not in peer_band_rule_text(user, adaptive_text=" (50–150 %)")
    assert "zadané" in peer_band_rule_text(user, adaptive_text=" (50–150 %)")
    census = {"band_source": "adaptive_census_2021", "band": [4786, 14360]}
    assert peer_band_is_adaptive_50_150(census)
    # Housing annual selection carries no band_source; the run's peer_option decides.
    annual = {"population_band": [4995, 14985], "focus_population": 9990}
    assert peer_band_is_adaptive_50_150(annual, {"mode": "auto", "peer_min": None, "peer_max": None})
    assert not peer_band_is_adaptive_50_150(annual, {"mode": "auto", "peer_min": 3000, "peer_max": 20000})
    assert "50–150" not in peer_band_rule_text(annual, {"mode": "auto", "peer_min": 3000}, adaptive_text="50–150")
    assert peer_band_rule_text({}, adaptive_text="50–150") == ""


def test_fiscal_catalogue_shows_only_verified_sensitivities():
    from types import SimpleNamespace

    from municipal_framework.publication_common import fiscal_scenario_catalogue

    highlights = {"fiscal": {"tax_base_year": 2025, "baseline_population": 1000.0, "first_fiscal_year": 2026}}

    def context(params):
        return SimpleNamespace(
            highlights=highlights, effective_horizon=2030,
            upstream_object=lambda domain, name: params if (domain, name) == ("fiscal", "parameters.json") else None,
        )

    def sensitivity_row(catalogue):
        return next(row for row in catalogue["rows"] if row[0].startswith("Reálné roční tempo"))

    missing = sensitivity_row(fiscal_scenario_catalogue(context(None)))
    assert missing[1] == "—"
    assert missing[2] == "ověřené parametry citlivostí nejsou dostupné"
    custom = sensitivity_row(fiscal_scenario_catalogue(context({"tax_base_growth_sensitivities_pct": [-2.5, 0.0, 3.0]})))
    assert "3" in custom[1] and "2,5" in custom[1]
    assert "1 %" not in custom[1]


def test_population_decline_decomposition_and_missing_or_residual_components():
    from types import SimpleNamespace

    from municipal_framework.publication_pages.outlook_population import (
        build_population_change,
    )

    def context_for(*, final_population=9145.0, missing_year=None, residual=0.0):
        rows = []
        projection = []
        for index, year in enumerate(range(2026, 2041)):
            closing = 10000.0 - index * 57.0
            if year == 2040:
                closing = final_population
            births, deaths, net = 100.0, 150.0, -7.0
            if year == missing_year:
                net = None
            for metric, value in (
                ("closing_population", closing),
                ("births", births),
                ("deaths", deaths),
                ("net_migration", net),
            ):
                if value is None:
                    continue
                rows.append({
                    "domain": "demography", "scenario": "recent", "year": year,
                    "metric": metric, "value": value,
                    "source_reference": f"upstream:demography:projection.csv:scenario=recent:year={year}:metric={metric}",
                    "status": "conditional", "unit": "osob",
                })
            projection.append({
                "municipality_code": "123456", "scenario": "recent",
                "reference_date": f"{year}-12-31",
                "opening_population": "10000.0" if index == 0 else str(rows[-4]["value"]),
            })
        claims = []
        return SimpleNamespace(
            effective_horizon=2040, code="123456", scenario_series=rows,
            highlights={"demography": {"opening_year": 2025}},
            upstream_rows=lambda domain, filename: projection,
            defer_claim=lambda *a, **k: claims.append(
                {"page": a[0] if len(a) > 0 else "", "section": a[1] if len(a) > 1 else "",
                 "label": a[2] if len(a) > 2 else "", **k}
            ),
            highlight_gate=lambda *a, **k: {"usable": False},
        ), claims

    context, claims = context_for(final_population=9145.0)
    # Opening 10,000 -> final 9,145 = -855; natural 15 * -50 = -750; net 15 * -7 = -105.
    html = build_population_change(context, "recent")
    assert "úbytek asi" in html and "860" in html
    assert "750" in html and "105" in html
    assert "převahu úmrtí nad narozeními" in html
    assert "na rozdíl mezi příchody a odchody" in html
    assert any("Převaha úmrtí nad narozeními" == c["label"] for c in claims)
    assert any("Rozdíl mezi příchody a odchody" == c["label"] for c in claims)
    # Significant residual is reported separately, never assigned to migration.
    context, claims = context_for(final_population=9195.0)
    residual_html = build_population_change(context, "recent")
    assert "Další složka bilance" in residual_html
    assert "nepřiřazujeme ji automaticky stěhování" in residual_html
    migration_claim = next(c for c in claims if c["label"] == "Rozdíl mezi příchody a odchody")
    assert migration_claim["value"] == 105
    # Missing annual component admits the gap instead of assigning it to migration.
    context, claims = context_for(missing_year=2030)
    missing_html = build_population_change(context, "recent")
    assert "Úplný rozklad" in missing_html or "Bilance není" in missing_html
    assert not any(c["label"] == "Rozdíl mezi příchody a odchody" for c in claims)


# ---------------------------------------------------------------------------
# Interactive map constraint-layer splitting, legend and detail regressions


def _map_polygon(lon, lat, size=0.002):
    return {
        "type": "Polygon",
        "coordinates": [
            [
                [lon, lat],
                [lon + size, lat],
                [lon + size, lat + size],
                [lon, lat + size],
                [lon, lat],
            ]
        ],
    }


def _constraint_props(
    family,
    source_id,
    layer_id,
    descriptor_id,
    layer_name,
    *,
    legal_status="legally_binding",
    designation_status="official_designation_layer",
    source_date_status="service_metadata_undated",
    coverage_semantics="declared_designations_only",
    extra=None,
):
    props = {
        "constraint_descriptor_id": descriptor_id,
        "constraint_family": family,
        "constraint_layer_id": layer_id,
        "constraint_layer_name": layer_name,
        "constraint_source_id": source_id,
        "legal_status": legal_status,
        "designation_status": designation_status,
        "construction_effect": "not_determined_by_overlay",
        "coverage_semantics": coverage_semantics,
        "source_date_status": source_date_status,
        "status": "validated_with_limitations",
    }
    if extra:
        props.update(extra)
    return props


def _map_coverage_row(
    descriptor_id,
    source_id,
    layer_id,
    family,
    layer_name,
    coverage_status="available_with_overlap",
    *,
    legal_status="legally_binding",
    coverage_semantics="declared_designations_only",
    reference_date_status="service_metadata_undated",
    source_date_known="False",
    absence_authoritative="False",
    absence_semantics="not_applicable",
):
    return {
        "constraint_descriptor_id": descriptor_id,
        "constraint_source_id": source_id,
        "constraint_layer_id": layer_id,
        "constraint_family": family,
        "constraint_layer_name": layer_name,
        "coverage_status": coverage_status,
        "legal_status": legal_status,
        "coverage_semantics": coverage_semantics,
        "reference_date_status": reference_date_status,
        "source_date_known": source_date_known,
        "absence_authoritative": absence_authoritative,
        "absence_semantics": absence_semantics,
        "limitations": "synthetic verified limitation",
    }


class _FakeMapContext:
    def __init__(self, *, domains, geospatial_artifacts, upstream, sources, planning_as_of):
        self.domains = tuple(domains)
        self.geospatial_artifacts = geospatial_artifacts
        self.upstream = upstream
        self.sources = {"sources": sources}
        self.highlights = {"spatial-planning": {"effective_plan_area_count": 1}}
        self.manifest = {
            "domains": {
                "spatial-planning": {
                    "geospatial_artifacts": {"snapshot_or_as_of": planning_as_of}
                },
                "spatial": {"geospatial_artifacts": {}},
            }
        }
        self.map_data = {}
        self.claims = []

    def upstream_available(self, domain):
        return domain in self.upstream and self.upstream[domain] is not None

    def add_claim(self, page, section, label, **kwargs):
        self.claims.append({"page": page, "section": section, "label": label, **kwargs})


def _make_map_context(
    tmp_path,
    constraint_features,
    coverage_rows,
    *,
    include_constraint_file=True,
    include_constraint_meta=True,
    include_boundary=False,
    planning_as_of="2031-05-05",
):
    files = {}
    if include_constraint_file:
        constraint_payload = {
            "type": "FeatureCollection",
            "crs": "EPSG:4326",
            "features": constraint_features,
        }
        (tmp_path / "constraint_layers.geojson").write_text(
            json.dumps(constraint_payload, ensure_ascii=False), encoding="utf-8"
        )
        files["constraint_layers.geojson"] = hashlib.sha256(
            (tmp_path / "constraint_layers.geojson").read_bytes()
        ).hexdigest()
    if coverage_rows is not None:
        fields = [
            "constraint_descriptor_id",
            "constraint_source_id",
            "constraint_layer_id",
            "constraint_family",
            "constraint_layer_name",
            "coverage_status",
            "legal_status",
            "coverage_semantics",
            "reference_date_status",
            "source_date_known",
            "absence_authoritative",
            "absence_semantics",
            "limitations",
        ]
        import csv as _csv

        with (tmp_path / "constraint_coverage.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = _csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows(coverage_rows)
        files["constraint_coverage.csv"] = hashlib.sha256(
            (tmp_path / "constraint_coverage.csv").read_bytes()
        ).hexdigest()
    planning_layers = {}
    if include_constraint_meta:
        planning_layers["constraint_layers"] = {
            "web": {
                "file": "constraint_layers.geojson",
                "sha256": files.get("constraint_layers.geojson"),
            }
        }
    spatial_layers = {}
    spatial_files = {}
    if include_boundary:
        boundary_payload = {
            "type": "FeatureCollection",
            "crs": "EPSG:4326",
            "features": [
                {
                    "type": "Feature",
                    "id": "boundary-1",
                    "geometry": _map_polygon(17.10, 49.70, 0.02),
                    "properties": {
                        "municipality_name": "Testov",
                        "municipality_code": "123456",
                        "status": "validated",
                    },
                }
            ],
        }
        (tmp_path / "municipality_boundary.geojson").write_text(
            json.dumps(boundary_payload, ensure_ascii=False), encoding="utf-8"
        )
        spatial_files["municipality_boundary.geojson"] = hashlib.sha256(
            (tmp_path / "municipality_boundary.geojson").read_bytes()
        ).hexdigest()
        spatial_layers["municipality_boundary"] = {
            "web": {
                "file": "municipality_boundary.geojson",
                "sha256": spatial_files["municipality_boundary.geojson"],
            }
        }
    artifacts = {
        "spatial-planning": {
            "layers": planning_layers,
            "source_reference_dates": {
                "planning_as_of": planning_as_of,
                "local_adapter_inputs": "sha256_verified_per_adapter",
            },
            "snapshot_or_as_of": planning_as_of,
        }
    }
    upstream = {}
    domains = ["spatial-planning"]
    upstream["spatial-planning"] = {
        "result_dir": tmp_path,
        "candidate": {"analytical_files": files},
    }
    if include_boundary:
        domains.append("spatial")
        artifacts["spatial"] = {
            "layers": spatial_layers,
            "source_reference_dates": {"ruian": "2030-12-10"},
            "snapshot_or_as_of": "2030-12-10",
        }
        upstream["spatial"] = {
            "result_dir": tmp_path,
            "candidate": {"analytical_files": spatial_files},
        }
    sources = {
        "bpej": {
            "family": "geoportal",
            "provider": "ČÚZK – BPEJ",
            "license": "CC BY 4.0",
            "url": "https://example.test/bpej",
            "used_by": ["spatial-planning"],
        },
        "flood_active_zone": {
            "family": "geoportal",
            "provider": "VÚV TGM – aktivní zóna",
            "license": "CC BY 4.0",
            "url": "https://example.test/flood-active",
            "used_by": ["spatial-planning"],
        },
        "flood_q100": {
            "family": "geoportal",
            "provider": "VÚV TGM – Q100",
            "license": "CC BY 4.0",
            "url": "https://example.test/flood-q100",
            "used_by": ["spatial-planning"],
        },
        "nature_mzchu": {
            "family": "geoportal",
            "provider": "AOPK ČR – MZCHÚ",
            "license": "CC BY 4.0",
            "url": "https://example.test/mzchu",
            "used_by": ["spatial-planning"],
        },
        "unrelated_source": {
            "family": "geoportal",
            "provider": "Nesouvisející zdroj",
            "license": "CC BY 4.0",
            "url": "https://example.test/unrelated",
            "used_by": ["spatial-planning"],
        },
    }
    return _FakeMapContext(
        domains=domains,
        geospatial_artifacts=artifacts,
        upstream=upstream,
        sources=sources,
        planning_as_of=planning_as_of,
    )


def _split_test_payload():
    active_props = _constraint_props(
        "flood",
        "flood_active_zone",
        "flood_active_zone",
        "flood_active_zone:flood_active_zone:legally_binding:flood",
        "Záplavové území – aktivní zóna záplavového území",
        designation_status="official_declared_active_zone",
    )
    q100_props = _constraint_props(
        "flood",
        "flood_q100",
        "flood_q100",
        "flood_q100:flood_q100:potentially_limiting:flood",
        "Záplavové území – záplavové území s periodicitou 100 let",
        legal_status="potentially_limiting",
        designation_status="descriptive_return_period_layer",
    )
    q20_props = _constraint_props(
        "flood",
        "flood_q20",
        "flood_q20",
        "flood_q20:flood_q20:potentially_limiting:flood",
        "Záplavové území – záplavové území s periodicitou 20 let",
        legal_status="potentially_limiting",
        designation_status="descriptive_return_period_layer",
    )
    q5_props = _constraint_props(
        "flood",
        "flood_q5",
        "flood_q5",
        "flood_q5:flood_q5:potentially_limiting:flood",
        "Záplavové území – záplavové území s periodicitou 5 let",
        legal_status="potentially_limiting",
        designation_status="descriptive_return_period_layer",
    )
    bpej_props = []
    for cls, code, platido in (
        ("I", "30200", None),
        ("II", "35800", 1742515200000),
        ("III", None, None),
    ):
        source_props = {}
        if code:
            source_props["nazev"] = code
            source_props["platiod"] = 1714176000000
            if platido:
                source_props["platido"] = platido
        bpej_props.append(
            _constraint_props(
                "soil",
                "bpej",
                f"soil_bpej_class_{cls}",
                f"bpej:soil_bpej_class_{cls}:legally_binding:soil",
                f"BPEJ – třída ochrany {cls}",
                designation_status="official_protection_classification",
                source_date_status="feature_validity_attributes_per_feature",
                coverage_semantics="complete_national_agricultural_mapping",
                legal_status="legally_binding" if cls in {"I", "II"} else "potentially_limiting",
                extra={"source_properties_json": json.dumps(source_props)},
            )
        )
    nature_props = _constraint_props(
        "nature",
        "nature_mzchu",
        "nature_mzchu",
        "nature_mzchu:nature_mzchu:legally_binding:nature",
        "Maloplošné zvláště chráněné území (MZCHÚ)",
    )
    features = [
        {
            "type": "Feature",
            "geometry": _map_polygon(17.10, 49.70),
            "properties": active_props,
        },
        {
            "type": "Feature",
            "geometry": _map_polygon(17.11, 49.70),
            "properties": q100_props,
        },
        {
            "type": "Feature",
            "geometry": _map_polygon(17.12, 49.70),
            "properties": q20_props,
        },
        {
            "type": "Feature",
            "geometry": _map_polygon(17.13, 49.70),
            "properties": q5_props,
        },
        *[
            {
                "type": "Feature",
                "geometry": _map_polygon(17.10 + index * 0.01, 49.71),
                "properties": props,
            }
            for index, props in enumerate(bpej_props)
        ],
        {
            "type": "Feature",
            "geometry": _map_polygon(17.17, 49.70),
            "properties": nature_props,
        },
    ]
    coverage = [
        _map_coverage_row(
            "flood_active_zone:flood_active_zone:legally_binding:flood",
            "flood_active_zone",
            "flood_active_zone",
            "flood",
            "Záplavové území – aktivní zóna záplavového území",
        ),
        _map_coverage_row(
            "flood_q100:flood_q100:potentially_limiting:flood",
            "flood_q100",
            "flood_q100",
            "flood",
            "Záplavové území – záplavové území s periodicitou 100 let",
            legal_status="potentially_limiting",
        ),
        _map_coverage_row(
            "flood_q20:flood_q20:potentially_limiting:flood",
            "flood_q20",
            "flood_q20",
            "flood",
            "Záplavové území – záplavové území s periodicitou 20 let",
            legal_status="potentially_limiting",
        ),
        _map_coverage_row(
            "flood_q5:flood_q5:potentially_limiting:flood",
            "flood_q5",
            "flood_q5",
            "flood",
            "Záplavové území – záplavové území s periodicitou 5 let",
            legal_status="potentially_limiting",
        ),
        _map_coverage_row(
            "flood_q500:flood_q500:potentially_limiting:flood",
            "flood_q500",
            "flood_q500",
            "flood",
            "Záplavové území – záplavové území s periodicitou 500 let",
            "available_no_overlap_in_declared_layer",
            legal_status="potentially_limiting",
        ),
        *[
            _map_coverage_row(
                f"bpej:soil_bpej_class_{cls}:legally_binding:soil",
                "bpej",
                f"soil_bpej_class_{cls}",
                "soil",
                f"BPEJ – třída ochrany {cls}",
                coverage_semantics="complete_national_agricultural_mapping",
                reference_date_status="feature_validity_attributes_per_feature",
                source_date_known="True",
            )
            for cls in ("I", "II", "III")
        ],
        _map_coverage_row(
            "nature_mzchu:nature_mzchu:legally_binding:nature",
            "nature_mzchu",
            "nature_mzchu",
            "nature",
            "Maloplošné zvláště chráněné území (MZCHÚ)",
        ),
        _map_coverage_row(
            "forest_protection_zone:forest_protection_zone:legally_binding:forest",
            "forest_protection_zone",
            "forest_protection_zone",
            "forest",
            "forest_protection_zone",
            "unavailable",
            coverage_semantics="not_publicly_available",
            reference_date_status="not_available",
            absence_semantics="source unavailable; absence is not verified",
        ),
        _map_coverage_row(
            "nature_contractual_protection:nature_contractual_protection:potentially_limiting:nature",
            "nature_contractual_protection",
            "nature_contractual_protection",
            "nature",
            "Smluvně chráněné území",
            "verified_absent",
            legal_status="potentially_limiting",
            absence_authoritative="True",
            absence_semantics="verified absent in complete source layer",
        ),
    ]
    return features, coverage


def test_map_constraint_layers_are_split_by_verified_identifiers(tmp_path):
    from municipal_framework.publication_maps import build_map_presentation

    features, coverage = _split_test_payload()
    context = _make_map_context(tmp_path, features, coverage)
    map_data = build_map_presentation(context)
    assert map_data["available"] is True
    layers = {layer["id"]: layer for layer in map_data["layers"]}
    assert "constraint_layers" not in layers
    assert {
        "flood_active_zone",
        "flood_q100",
        "flood_q20",
        "flood_q5",
        "constraint_soil_protection",
        "constraint_nature_mzchu",
    } <= set(layers)
    assert layers["flood_active_zone"]["title"] == "Aktivní zóna záplavového území"
    assert layers["flood_q100"]["title"] == "Záplavové území Q100"
    assert layers["flood_q20"]["title"] == "Záplavové území Q20"
    assert layers["flood_q5"]["title"] == "Záplavové území Q5"
    assert layers["flood_active_zone"]["ui_group"] == "flood_primary"
    assert layers["flood_q100"]["ui_group"] == "flood_primary"
    assert layers["flood_q20"]["ui_group"] == "flood_secondary"
    assert layers["flood_q5"]["ui_group"] == "flood_secondary"
    assert layers["constraint_soil_protection"]["ui_group"] == "soil_protection"
    assert layers["constraint_nature_mzchu"]["ui_group"] == "other_constraints"
    assert layers["flood_active_zone"]["feature_count"] == 1
    assert layers["flood_q100"]["feature_count"] == 1
    assert layers["flood_q20"]["feature_count"] == 1
    assert layers["flood_q5"]["feature_count"] == 1
    assert layers["constraint_soil_protection"]["feature_count"] == 3
    assert layers["constraint_nature_mzchu"]["feature_count"] == 1
    # Soil classes remain one I–V switch; class I and II are distinct without colour.
    soil = layers["constraint_soil_protection"]
    assert "třídy ochrany půdy I–V" in soil["title"]
    assert ["I", "II", "III"] == [entry["key"] for entry in soil["legend"]]
    assert [entry["label"] for entry in soil["legend"]] == [
        "třída ochrany půdy I",
        "třída ochrany půdy II",
        "třída ochrany půdy III",
    ]
    assert soil["class_styles"]["I"]["pattern"] != soil["class_styles"]["II"]["pattern"]
    assert (
        soil["class_styles"]["I"]["stroke_dasharray"]
        != soil["class_styles"]["II"]["stroke_dasharray"]
    )
    assert soil["class_styles"]["I"]["stroke_width"] != soil["class_styles"]["II"]["stroke_width"]
    soil_features = {f["properties"]["soil_protection_class"]: f for f in soil["features"]}
    assert soil_features["I"]["properties"]["bpej_code"] == "30200"
    assert soil_features["I"]["properties"]["bpej_valid_from"] == "2024-04-27"
    assert soil_features["II"]["properties"]["bpej_code"] == "35800"
    assert soil_features["II"]["properties"]["bpej_valid_to"] == "2025-03-21"
    # BPEJ code is omitted where the source feature has no documented code.
    assert "bpej_code" not in soil_features["III"]["properties"]
    for feature in soil["features"]:
        assert "source_properties_json" not in feature["properties"]
    # Flood active and Q100 are described separately and explicitly undated; plan date is not validity.
    active = layers["flood_active_zone"]
    q100 = layers["flood_q100"]
    assert "Aktivní zóna záplavového území" in active["description"]
    assert "Záplavové území Q100" in q100["description"]
    assert active["description"] != q100["description"]
    for layer in (active, q100):
        assert "nemá v ověřených datech uvedeno datum platnosti" in layer["validity_note"]
        assert "2031-05-05" not in layer["validity_note"]
        assert "5. 5. 2031" not in layer["validity_note"]
        assert layer["snapshot_or_as_of"] is None
        assert layer["source_reference_dates"] == {}
        assert "Vizuální překryv" in layer["description"] and "způsobilost k výstavbě" in layer["description"]
        assert "chybějící" in layer["coverage_note"].lower()
    assert active["style"]["pattern"] != q100["style"]["pattern"]
    assert active["style"]["stroke_dasharray"] != q100["style"]["stroke_dasharray"]
    # Sources are filtered to the constraint's verified source, not all planning sources.
    assert [item["source_id"] for item in active["source"]] == ["flood_active_zone"]
    assert [item["source_id"] for item in q100["source"]] == ["flood_q100"]
    assert [item["source_id"] for item in soil["source"]] == ["bpej"]
    # Catalog preserves other constraints and distinguishes missing coverage from verified absence.
    catalog = {entry["key"]: entry for entry in map_data["constraint_catalog"]["entries"]}
    assert catalog["flood_active_zone"]["offered_as_layer"] is True
    assert catalog["flood_q100"]["offered_as_layer"] is True
    assert catalog["soil_class:I"]["offered_as_layer"] is True
    assert catalog["flood_q500"]["offered_as_layer"] is False
    assert catalog["flood_q500"]["status"] == "no_overlap_not_verified_absence"
    assert "není to ověřená nepřítomnost" in catalog["flood_q500"]["status_label"]
    assert "other:forest_protection_zone" in catalog
    assert catalog["other:forest_protection_zone"]["status"] == "unavailable"
    assert catalog["other:forest_protection_zone"]["offered_as_layer"] is False
    assert "není to ověřená nepřítomnost" in catalog["other:forest_protection_zone"]["status_label"]
    assert catalog["other:nature_contractual_protection"]["status"] == "verified_absence"
    assert "ověřená nepřítomnost" in catalog["other:nature_contractual_protection"]["status_label"]
    # A verified_absent flag without authoritative completeness is not treated as verified absence.
    from municipal_framework.publication_pages.maps import _constraint_catalog_status

    assert (
        _constraint_catalog_status(
            {
                "coverage_status": "verified_absent",
                "absence_authoritative": "False",
            }
        )[0]
        == "no_overlap_not_verified_absence"
    )
    assert not any(
        layer_id == "flood_q500" for layer_id in layers
    )
    # Validation accepts the split data and rejects the unsplit monolith.
    data_dir = tmp_path / "site" / "assets" / "data"
    data_dir.mkdir(parents=True)
    (data_dir / "geoMap.json").write_text(json.dumps(map_data, ensure_ascii=False), encoding="utf-8")
    (data_dir / "geoMap.js").write_text("window.LVD=window.LVD||{};LVD.data={};", encoding="utf-8")
    from municipal_framework.publication_checks import _map_data_problems

    assert _map_data_problems(tmp_path / "site", context) == []
    unsplit = dict(map_data)
    unsplit["layers"] = list(map_data["layers"]) + [
        {"id": "constraint_layers", "domain": "spatial-planning", "features": [{"path": "M0 0L1 1"}]}
    ]
    (data_dir / "geoMap.json").write_text(json.dumps(unsplit, ensure_ascii=False), encoding="utf-8")
    assert any(
        "monolithic constraint_layers layer was not split" in problem
        for problem in _map_data_problems(tmp_path / "site", context)
    )


def test_map_layers_page_describes_enabled_layers_without_javascript(tmp_path):
    from municipal_framework.publication_maps import build_map_presentation
    from municipal_framework.publication_pages.maps import build_maps_page

    features, coverage = _split_test_payload()
    context = _make_map_context(tmp_path, features, coverage)
    context.map_data = build_map_presentation(context)
    page = build_maps_page(context)
    html_text = page["body"]
    for phrase in (
        "Co která vrstva znamená",
        "Záplavová území, ochrana zemědělské půdy a další omezení",
        "Aktivní zóna záplavového území",
        "Záplavové území Q100",
        "Ochrana zemědělské půdy – BPEJ",
        "třída ochrany půdy I",
        "třída ochrany půdy II",
        "nemá v ověřených datech uvedeno datum platnosti",
        "Pokrytí a omezení",
        "Vizuální překryv v mapě",
        "způsobilost k výstavbě",
        "není to ověřená nepřítomnost",
        "ověřená nepřítomnost",
        "geo-swatch",
    ):
        assert phrase in html_text, phrase
    assert "Kód BPEJ" not in html_text
    assert "2031-05-05" not in html_text.split("Aktivní zóna záplavového území", 1)[0]
    # Descriptions are server-rendered in the page body, not injected only by JavaScript.
    assert "<script" not in html_text
    assert "Přepínač" in html_text or "přepínač" in html_text
    assert any(claim["kind"] == "map_layer" for claim in context.claims)


def test_map_missing_constraint_layer_is_not_offered_as_verified_absence(tmp_path):
    from municipal_framework.publication_maps import build_map_presentation
    from municipal_framework.publication_pages.maps import build_maps_page

    context = _make_map_context(
        tmp_path,
        [],
        None,
        include_constraint_file=False,
        include_constraint_meta=True,
        include_boundary=True,
    )
    context.highlights["spatial-planning"] = {"effective_plan_area_count": 1}
    map_data = build_map_presentation(context)
    assert map_data["available"] is True
    layer_ids = [layer["id"] for layer in map_data["layers"]]
    assert layer_ids == ["municipality_boundary"]
    assert not any(layer_id.startswith("flood_") for layer_id in layer_ids)
    assert "constraint_soil_protection" not in layer_ids
    assert any(
        "Vrstvy omezení nejsou v tomto ověřeném běhu k dispozici" in text
        for text in map_data["limitations"]
    )
    assert any(
        item.get("layer") == "constraint_layers"
        and item.get("reason") in {"web_layer_file_missing", "no_verified_features_available"}
        for item in map_data["skipped"]
    )
    catalog = {entry["key"]: entry for entry in map_data["constraint_catalog"]["entries"]}
    for key in ("flood_active_zone", "flood_q100"):
        assert catalog[key]["offered_as_layer"] is False
        assert catalog[key]["status"] == "missing_layer"
        assert catalog[key]["layer_id"] is None
        assert "není ověřenou nepřítomností" in catalog[key]["status_label"]
        assert "není ověřenou nepřítomností" in catalog[key]["coverage_note"]
    assert any(
        entry["category"] == "soil" and entry["status"] == "missing_layer"
        for entry in catalog.values()
    )
    context.map_data = map_data
    page_html = build_maps_page(context)["body"]
    assert "Vrstvy omezení nejsou v tomto ověřeném běhu k dispozici" in page_html
    assert "ne – v této edici bez přepínače vrstvy" in page_html.lower() or "Ne – v této edici bez přepínače vrstvy" in page_html
    assert "není ověřenou nepřítomností" in page_html
    assert "Dostupnost vrstev a omezení" in page_html
    assert "Územní plán" in page_html
    assert "Plochy posuzované pro výstavbu" in page_html
    # Interactive data contains only the actually verified base layer.
    assert "Zobrazit vrstvu Aktivní zóna" not in page_html
    assert "Zobrazit vrstvu Hranice obce" not in page_html  # checkboxes are created by JS


def test_map_interactive_assets_include_legend_patterns_and_keyboard_controls():
    import tempfile
    from pathlib import Path

    from municipal_framework.publication import copy_publication_assets

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        copy_publication_assets(out)
        js = (out / "assets" / "lvd.js").read_text(encoding="utf-8")
        css = (out / "styles.css").read_text(encoding="utf-8")
    for marker in (
        "GeoMap.prototype.updateLegend",
        "GEO_ZOOM_STEP = 0.85",
        "GeoMap.prototype.zoomStep",
        "GEO_TRACKPAD_PINCH_SENSITIVITY = 0.03",
        "GEO_GESTURE_ZOOM_EXPONENT = 1.5",
        "GeoMap.prototype.normalizedWheelDelta",
        "GeoMap.prototype.handleWheel",
        "wheelTarget.addEventListener(\"wheel\"",
        "gesturechange",
        "deltaMode",
        "requestAnimationFrame",
        "GeoMap.prototype.openHitsAt",
        "GeoMap.prototype.featureAt",
        "GeoMap.prototype.showHitList",
        "GeoMap.prototype.runSearch",
        "GeoMap.prototype.selectSearchResult",
        "GeoMap.prototype.closeDetail",
        "GeoMap.prototype.buildLayerSections",
        "addMapPatternDefs",
        "geo-legend",
        "geo-more",
        "geo-search-results",
        "geo-hit-list",
        "geo-layers-toggle",
        "Vrstvy",
        "Najít místo nebo plochu",
        "Oficiální kódy a metodické údaje",
        "Vizuální překryv",
        "soil_protection_class",
        "bpej_code",
        "Kód BPEJ",
        "Třída ochrany půdy",
        "Datum a platnost",
        "Stav podkladů",
        "Proč je plocha v kapacitním modelu",
        "geo-panel-content",
        "input.addEventListener(\"change\"",
        "aria-label",
    ):
        assert marker in js, marker
    for marker in (
        ".geo-app",
        ".geo-search-results",
        ".geo-layers-toggle",
        ".geo-hit-list",
        ".geo-detail-panel",
        ".geo-legend",
        ".geo-more",
        ".geo-swatch",
        ".geo-group",
        "stroke-dasharray",
        "geo-layer-label input:focus-visible",
        "@media (max-width: 959px)",
        "height: clamp(300px, 53vh, 430px)",
    ):
        assert marker in css, marker
    # Patterns are drawn in SVG with distinct definitions, not colour alone.
    assert 'pattern === "hatch_dense"' in js
    assert 'pattern === "crosshatch"' in js
    assert 'pattern === "dots"' in js


def test_map_wheel_zoom_is_hover_activated_without_toggle_button():
    import tempfile
    from pathlib import Path

    from municipal_framework.publication import copy_publication_assets

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        copy_publication_assets(out)
        js = (out / "assets" / "lvd.js").read_text(encoding="utf-8")
        css = (out / "styles.css").read_text(encoding="utf-8")
    # Wheel zoom works whenever the pointer is over the map stage; no opt-in toggle.
    assert "geo-wheel-toggle" not in js and "geo-wheel-toggle" not in css
    assert "wheelZoomEnabled" not in js and "setWheelZoom" not in js
    assert 'wheelTarget.addEventListener("wheel"' in js
    assert "kdykoli je ukazatel nad mapou" in js
    assert "GEO_TRACKPAD_PINCH_SENSITIVITY" in js
    assert "GEO_PINCH_ZOOM_EXPONENT = 2.8" in js
    assert "GEO_GESTURE_ZOOM_EXPONENT = 1.5" in js
    assert 'gesturechange' in js
    assert "normalizedWheelDelta" in js and "deltaMode" in js
    assert "requestAnimationFrame" in js


def _write_map_geojson(tmp_path, name, features):
    payload = {"type": "FeatureCollection", "crs": "EPSG:4326", "features": features}
    path = tmp_path / name
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _residential_feature(index, eligible, opportunity, area_type, name, status="validated_with_limitations"):
    return {
        "type": "Feature",
        "geometry": _map_polygon(17.10 + (index % 50) * 0.00011, 49.70 + (index // 50) * 0.00011, 0.0004),
        "properties": {
            "residential_area_uid": f"test-up-2030::A{index:04d}",
            "area_id": f"A{index:04d}",
            "area_name": f"{name} (A{index:04d})",
            "area_type": area_type,
            "plan_id": "test-up-2030",
            "functional_use_class": "mixed_use_residential" if eligible == "yes" else "non_residential",
            "functional_use_code": "SU" if eligible == "yes" else "AU",
            "residential_eligible": eligible,
            "residential_opportunity_type": opportunity,
            "capacity_relevant": "False",
            "status": status,
        },
    }


def _make_residential_map_context(tmp_path, features, planning_as_of="2031-05-05"):
    sha = _write_map_geojson(tmp_path, "residential_areas.geojson", features)
    context = _FakeMapContext(
        domains=["spatial-capacity"],
        geospatial_artifacts={
            "spatial-capacity": {
                "layers": {
                    "residential_areas": {
                        "web": {"file": "residential_areas.geojson", "sha256": sha}
                    }
                },
                "source_reference_dates": {"planning_as_of": planning_as_of},
                "snapshot_or_as_of": planning_as_of,
            }
        },
        upstream={
            "spatial-capacity": {
                "result_dir": tmp_path,
                "candidate": {"analytical_files": {"residential_areas.geojson": sha}},
            }
        },
        sources={},
        planning_as_of=planning_as_of,
    )
    context.highlights = {
        "spatial-capacity": {
            "central": {
                "capacity_status": "conditional",
                "gross_new_stock_capacity_dwellings": 100.0,
            }
        }
    }
    return context


def test_map_housing_layers_filter_litovel_eligibility_and_exclude_agricultural_areas(tmp_path):
    from municipal_framework.publication_checks import _map_data_problems
    from municipal_framework.publication_maps import build_map_presentation

    features = []
    index = 0
    for count, opportunity, area_type in (
        (310, "existing_stabilized_residential", "stabilized"),
        (57, "designated_development", "development"),
        (29, "redevelopment_transformation", "redevelopment"),
    ):
        for _ in range(count):
            features.append(
                _residential_feature(
                    index, "yes", opportunity, area_type, "Plochy smíšené obytné všeobecné"
                )
            )
            index += 1
    for _ in range(412):
        features.append(
            _residential_feature(
                index, "conditional", "conditional_restriction_not_modelled", "stabilized",
                "Plochy dopravy všeobecné",
            )
        )
        index += 1
    for offset in range(689):
        name = "Plochy zemědělské všeobecné" if offset < 144 else "Plochy lesní všeobecné"
        features.append(
            _residential_feature(
                index, "no", "not_residential_eligible", "other", name
            )
        )
        index += 1
    assert len(features) == 1497
    context = _make_residential_map_context(tmp_path, features)
    map_data = build_map_presentation(context)
    layers = {layer["id"]: layer for layer in map_data["layers"]}
    assert "residential_areas" not in layers
    permitted = layers["residential_permitted"]
    conditional = layers["residential_conditional"]
    assert permitted["title"] == "Plochy s přípustným bydlením"
    assert conditional["title"] == "Plochy s podmíněnou přípustností bydlení"
    assert permitted["feature_count"] == 396
    assert conditional["feature_count"] == 412
    audit = permitted["filter_audit"]
    assert audit["flag_counts"] == {"yes": 396, "conditional": 412, "no": 689, "other": 0}
    assert audit["permitted_count"] == 396
    assert audit["conditional_count"] == 412
    assert audit["excluded_by_status_count"] == 0
    assert audit["excluded_without_verified_eligibility_count"] == 689
    permitted_class_counts = Counter(
        feature["properties"]["residential_class"] for feature in permitted["features"]
    )
    assert permitted_class_counts == Counter({
        "existing_stabilized_residential": 310,
        "designated_development": 57,
        "redevelopment_transformation": 29,
    })
    assert [entry["label"] for entry in permitted["legend"]] == [
        "stávající obytné plochy",
        "rozvojové plochy bydlení",
        "přestavbové plochy bydlení",
    ]
    signatures = {
        (style["pattern"], style["stroke_dasharray"])
        for style in permitted["class_styles"].values()
    }
    assert len(signatures) == 3
    for layer in (permitted, conditional):
        for feature in layer["features"]:
            props = feature["properties"]
            assert props["status"] in {"validated", "validated_with_limitations"}
            assert "zemědělské" not in props["area_name"].lower()
            assert "lesní" not in props["area_name"].lower()
        assert "Vizuální překryv v mapě" in layer["description"]
    assert all(
        feature["properties"]["residential_eligible"] == "yes"
        for feature in permitted["features"]
    )
    assert all(
        feature["properties"]["residential_eligible"] == "conditional"
        for feature in conditional["features"]
    )
    assert conditional["description"].count("412") >= 1
    assert "396" in permitted["description"]
    # The full plan layer remains separate and still contains the agricultural area.
    # Data validation accepts the filtered housing layers.
    data_dir = tmp_path / "site" / "assets" / "data"
    data_dir.mkdir(parents=True)
    (data_dir / "geoMap.json").write_text(json.dumps(map_data, ensure_ascii=False), encoding="utf-8")
    (data_dir / "geoMap.js").write_text("window.LVD=window.LVD||{};LVD.data={};", encoding="utf-8")
    assert _map_data_problems(tmp_path / "site", context) == []
    # Validation rejects a non-residential/agricultural feature leaking into the eligible switch.
    bad = json.loads(json.dumps(map_data))
    permitted_layer = next(layer for layer in bad["layers"] if layer["id"] == "residential_permitted")
    permitted_layer["features"][0]["properties"]["residential_eligible"] = "no"
    permitted_layer["features"][0]["properties"]["area_name"] = "Plochy zemědělské všeobecné (AU.B074)"
    (data_dir / "geoMap.json").write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    problems = _map_data_problems(tmp_path / "site", context)
    assert any("contains residential_eligible" in problem for problem in problems)
    assert any("non-residential agricultural/forest area" in problem for problem in problems)


def test_map_housing_layers_respect_usable_status(tmp_path):
    from municipal_framework.publication_maps import build_map_presentation

    features = [
        _residential_feature(0, "yes", "existing_stabilized_residential", "stabilized", "Plocha A", status="validated"),
        _residential_feature(1, "yes", "designated_development", "development", "Plocha B", status="rejected"),
        _residential_feature(2, "conditional", "conditional_restriction_not_modelled", "stabilized", "Plocha C", status="unavailable"),
        _residential_feature(3, "conditional", "conditional_restriction_not_modelled", "stabilized", "Plocha D", status="validated_with_limitations"),
    ]
    context = _make_residential_map_context(tmp_path, features)
    map_data = build_map_presentation(context)
    layers = {layer["id"]: layer for layer in map_data["layers"]}
    assert layers["residential_permitted"]["feature_count"] == 1
    assert layers["residential_conditional"]["feature_count"] == 1
    audit = layers["residential_permitted"]["filter_audit"]
    assert audit["flag_counts"] == {"yes": 2, "conditional": 2, "no": 0, "other": 0}
    assert audit["excluded_by_status_count"] == 2
    assert audit["permitted_count"] == 1
    assert audit["conditional_count"] == 1


def _make_search_map_context(tmp_path):
    spatial_features = {
        "municipality_boundary.geojson": [
            {
                "type": "Feature",
                "geometry": _map_polygon(17.10, 49.70, 0.02),
                "properties": {
                    "municipality_name": "Testov",
                    "municipality_code": "123456",
                    "district": "Testov",
                    "status": "validated",
                },
            }
        ],
        "cadastral_districts.geojson": [
            {
                "type": "Feature",
                "geometry": _map_polygon(17.10, 49.70, 0.01),
                "properties": {
                    "cadastral_code": "611111",
                    "cadastral_name": "Testov u Lesa",
                    "status": "validated",
                },
            }
        ],
        "settlement_units.geojson": [
            {
                "type": "Feature",
                "geometry": _map_polygon(17.10, 49.70, 0.005),
                "properties": {
                    "zsj_code": "111111",
                    "zsj_name": "Testov",
                    "cadastral_name": "Testov u Lesa",
                    "status": "validated",
                },
            }
        ],
    }
    plan_features = [
        {
            "type": "Feature",
            "geometry": _map_polygon(17.10, 49.70, 0.004),
            "properties": {
                "area_id": "AU.B074",
                "area_name": "Plochy zemědělské všeobecné (AU.B074)",
                "area_type": "other",
                "functional_use": "Plochy zemědělské všeobecné",
                "plan_id": "test-up",
                "plan_name": "Územní plán Testov",
                "plan_status": "effective",
                "applicable_as_of": "True",
                "effective_date": "2030-01-01",
                "residential_eligible": "no",
                "regulation_status": "present",
                "status": "validated_with_limitations",
            },
        },
        {
            "type": "Feature",
            "geometry": _map_polygon(17.11, 49.70, 0.004),
            "properties": {
                "area_id": "SU.A010",
                "area_name": "Plochy smíšené obytné všeobecné (SU.A010)",
                "area_type": "stabilized",
                "functional_use": "Plochy smíšené obytné všeobecné",
                "plan_id": "test-up",
                "plan_name": "Územní plán Testov",
                "plan_status": "effective",
                "applicable_as_of": "True",
                "effective_date": "2030-01-01",
                "residential_eligible": "yes",
                "regulation_status": "present",
                "status": "validated_with_limitations",
            },
        },
    ]
    spatial_files = {}
    spatial_layers = {}
    for name, features in spatial_features.items():
        sha = _write_map_geojson(tmp_path, name, features)
        spatial_files[name] = sha
        spatial_layers[name.split(".")[0]] = {"web": {"file": name, "sha256": sha}}
    plan_sha = _write_map_geojson(tmp_path, "development_areas.geojson", plan_features)
    context = _FakeMapContext(
        domains=["spatial", "spatial-planning"],
        geospatial_artifacts={
            "spatial": {
                "layers": spatial_layers,
                "source_reference_dates": {"ruian": "2030-12-10"},
                "snapshot_or_as_of": "2030-12-10",
            },
            "spatial-planning": {
                "layers": {
                    "development_areas": {
                        "web": {"file": "development_areas.geojson", "sha256": plan_sha}
                    }
                },
                "source_reference_dates": {"planning_as_of": "2031-05-05"},
                "snapshot_or_as_of": "2031-05-05",
            },
        },
        upstream={
            "spatial": {
                "result_dir": tmp_path,
                "candidate": {"analytical_files": spatial_files},
            },
            "spatial-planning": {
                "result_dir": tmp_path,
                "candidate": {"analytical_files": {"development_areas.geojson": plan_sha}},
            },
        },
        sources={},
        planning_as_of="2031-05-05",
    )
    context.highlights = {"spatial-planning": {"effective_plan_area_count": 2}}
    return context


def test_map_search_index_contains_only_verified_territorial_and_plan_names(tmp_path):
    from municipal_framework.publication_maps import build_map_presentation

    context = _make_search_map_context(tmp_path)
    map_data = build_map_presentation(context)
    entries = map_data["search_index"]
    types = Counter(entry["type"] for entry in entries)
    assert types == Counter({
        "Obec": 1,
        "Katastrální území": 1,
        "Sídelní jednotka (ZSJ)": 1,
        "Plocha územního plánu": 2,
    })
    assert {entry["layer_id"] for entry in entries} == {
        "municipality_boundary",
        "cadastral_districts",
        "settlement_units",
        "development_areas",
    }
    assert not any(entry["layer_id"] in {"parcels", "building_points"} for entry in entries)
    assert not any("parcel" in entry["type"].lower() or "adres" in entry["type"].lower() for entry in entries)
    search = map_data["ui"]["search"]
    assert search["address_search_available"] is False
    assert search["parcel_search_available"] is False
    assert "adres" not in search["placeholder"].lower()
    assert "parcel" not in search["placeholder"].lower()
    assert search["available_types"] == [
        "Katastrální území", "Obec", "Plocha územního plánu", "Sídelní jednotka (ZSJ)"
    ]
    plan_entry = next(entry for entry in entries if entry["layer_id"] == "development_areas")
    assert plan_entry["label"].startswith("Plochy ")
    assert plan_entry["code"] in {"AU.B074", "SU.A010"}
    # Core layers and availability are generated from the actually present layers.
    assert any(layer["id"] == "development_areas" for layer in map_data["layers"])
    assert not any(layer["id"] == "residential_permitted" for layer in map_data["layers"])
    availability = {entry["key"]: entry for entry in map_data["availability"]}
    assert availability["plan"]["available"] is True
    assert availability["housing_permitted"]["available"] is False
    assert availability["capacity"]["available"] is False
    notes = map_data["ui"]["availability_notes"]
    assert any("přípustnosti bydlení" in note for note in notes)
    assert any("posuzovaných pro výstavbu" in note for note in notes)
    # Page structure puts the map before long intros, descriptions and catalogs.
    from municipal_framework.publication_pages.maps import build_maps_page

    context.map_data = map_data
    body = build_maps_page(context)["body"]
    assert body.index('class="geo-container"') < body.index("Dostupnost vrstev a omezení")
    assert body.index('class="geo-container"') < body.index("Co která vrstva znamená")
    assert "Najít místo nebo plochu" in body or "geo-map" in body


def _csv_text(fields, rows):
    import io

    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(fields))
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def _make_migration_demography(workspace, extra_flows=None, extra_coverage=None):
    from municipal_framework.cz.domestic_migration import COVERAGE_FIELDS, FLOW_FIELDS

    code = ct.CODE
    urls = {
        2024: "https://example.test/DojizdkovyProud?TimeExtent=2024",
        2025: "https://example.test/DojizdkovyProud?TimeExtent=2025",
    }
    timeinfo_url = "https://example.test/TimeInfo?KodUzemi=111111"
    pairs = {
        2024: [("500496", "Olomouc", 18, 10), ("552186", "Červenka", 20, 30),
               ("511382", "Přerov", 16, None)],
        2025: [("500496", "Olomouc", 98, 142), ("552186", "Červenka", 36, 50)],
    }
    flow_rows = []
    for year, entries in pairs.items():
        for peer, name, incoming, outgoing in entries:
            flow_rows.append({
                "year": year, "origin_code": peer, "origin_name": name,
                "destination_code": code, "destination_name": ct.NAME,
                "moves": incoming,
                "status": "observed_zero" if incoming == 0 else "observed",
                "source_id": f"mobility_111111_{year}", "source_url": urls[year],
            })
            if outgoing is not None:
                flow_rows.append({
                    "year": year, "origin_code": code, "origin_name": ct.NAME,
                    "destination_code": peer, "destination_name": name,
                    "moves": outgoing,
                    "status": "observed_zero" if outgoing == 0 else "observed",
                    "source_id": f"mobility_111111_{year}", "source_url": urls[year],
                })
    coverage_rows = []
    coverage_stats = {
        (2024, "in"): (54, 3),
        (2024, "out"): (40, 2),
        (2025, "in"): (134, 2),
        (2025, "out"): (192, 2),
    }
    for (year, direction), (moves, pairs) in coverage_stats.items():
        coverage_rows.append({
            "year": year, "direction": direction, "status": "observed",
            "observed_moves": moves, "pairs_reported": pairs,
            "pairs_with_moves": pairs, "zero_pairs": 0, "suppressed_pairs": 0,
            "source_id": f"mobility_111111_{year}", "source_url": urls[year],
            "reason": "",
        })
    if extra_coverage:
        coverage_rows.extend(extra_coverage)
    base_flow_rows = [dict(row) for row in flow_rows]
    if extra_flows:
        flow_rows.extend(extra_flows)
    sources = {
        "mos_territories": {"url": "https://example.test/mos_uzemi.csv", "sha256": "a" * 64},
        "mos_2025": {"url": "https://example.test/mos_2025.csv", "sha256": "b" * 64},
        "mobility_timeinfo_111111": {"url": timeinfo_url, "sha256": "c" * 64},
        "mobility_111111_2024": {"url": urls[2024], "sha256": "d" * 64},
        "mobility_111111_2025": {"url": urls[2025], "sha256": "e" * 64},
    }
    from municipal_framework.migration_evidence import build_migration_findings

    findings = [
        {
            "id": "POP-END",
            "kind": "observed",
            "year": 2025,
            "value": 1000.0,
            "source_ids": ["mos_2025"],
        },
        *build_migration_findings(base_flow_rows, coverage_rows, code),
    ]
    ct.make_demography(
        workspace,
        sources=sources,
        findings=findings,
        extra_files={
            "domestic_migration.csv": _csv_text(FLOW_FIELDS, flow_rows),
            "domestic_migration_coverage.csv": _csv_text(COVERAGE_FIELDS, coverage_rows),
        },
    )
    return urls, timeinfo_url


def test_composition_publication_renders_verified_domestic_migration(tmp_path):
    urls, timeinfo_url = _make_migration_demography(tmp_path)
    out = tmp_path / "migration-composition"
    composition.run(
        ct.NAME,
        district=ct.DISTRICT,
        domains=["demography"],
        runs_root=tmp_path / "runs",
        out=out,
        to=2030,
        offline=True,
    )
    site = tmp_path / "migration-site"
    manifest = publish_composition(out, site)
    assert manifest["status"] == "generated"
    assert verify_composition_publication(site) == []
    page = (site / "obyvatelstvo.html").read_text(encoding="utf-8")
    start = page.index('id="migracni-graf"')
    end = page.index("</figure>", start) + len("</figure>")
    chart = page[start:end]
    assert "Příchody a odchody podle obcí" in chart
    assert "Příchody do obce Testov" in chart and "Odchody z obce Testov" in chart
    for value in ("116", "152", "56", "80"):
        assert f'bar-value">{value}<' in chart
    assert "Olomouc (500496)" in chart and "Červenka (552186)" in chart
    assert chart.index("Olomouc (500496)") < chart.index("Červenka (552186)")
    assert "Přerov (511382)" not in chart
    assert "Přerov (511382)" in page
    assert "doloženo 1 z 2 let (2024); 2025 neznámý" in page
    assert "data/domestic-migration.csv" in page
    assert "data/domestic-migration-coverage.csv" in page
    import html as html_module

    plain = html_module.unescape(page)
    for url in (urls[2024], urls[2025], timeinfo_url):
        assert url in plain
    assert "dostupnost let podle" in plain
    flow_path = site / "data" / "domestic-migration.csv"
    coverage_path = site / "data" / "domestic-migration-coverage.csv"
    assert flow_path.is_file() and coverage_path.is_file()
    exported = list(csv.DictReader(flow_path.open(encoding="utf-8")))
    assert len(exported) == 9
    assert any(
        row["origin_code"] == "500496" and row["year"] == "2025"
        and row["moves"] == "98"
        for row in exported
    )
    claims = list(csv.DictReader((site / "claim-register.csv").open(encoding="utf-8")))
    migration_claims = [
        claim for claim in claims
        if claim["page"] == "obyvatelstvo"
        and claim["section"] == "Odkud se lidé přistěhovali a kam se odstěhovali?"
    ]
    assert migration_claims
    assert any(
        claim["label"].startswith("Graf Příchody a odchody podle obcí:")
        and claim["value"] in {"116", "152"}
        for claim in migration_claims
    )
    assert all(
        "upstream:demography:domestic_migration" in claim["source_reference"]
        for claim in migration_claims
    )
    assert not any(
        "mobility_111111_2023" in json.dumps(claim) for claim in migration_claims
    )
    assert any(
        claim["label"].startswith("Soubor data/domestic-migration.csv")
        for claim in migration_claims
    )
    assert all(
        "upstream:demography:sources.json" in claim["source_reference"]
        for claim in migration_claims
    )
    assert not any(
        claim["source_reference"].endswith("; sources.json")
        for claim in migration_claims
    )
    checkpoint = json.loads((out / "checkpoint.json").read_text(encoding="utf-8"))
    result_dir = out / checkpoint["result_directory"]
    findings = {
        finding["id"]: finding
        for finding in json.loads(
            (result_dir / "evidence.json").read_text(encoding="utf-8")
        )["findings"]
    }
    flow_finding = findings["demography:MIG-FLOW-2024-500496-111111"]
    assert flow_finding["value"] == 18
    assert flow_finding["unit"] == "events"
    assert flow_finding["year"] == 2024
    assert flow_finding["direction"] == "in"
    assert flow_finding["status"] == "observed"
    assert flow_finding["usable"] is True
    assert flow_finding["source_ids"]
    coverage_finding = findings["demography:MIG-COVERAGE-2024-IN"]
    assert coverage_finding["value"] == 54
    assert coverage_finding["unit"] == "events"
    assert coverage_finding["year"] == 2024
    assert coverage_finding["direction"] == "in"
    assert coverage_finding["status"] == "observed"
    for claim in migration_claims:
        ids = [item for item in claim["evidence_ids"].split(";") if item]
        assert ids, claim
        assert all(item.startswith("demography:MIG-") for item in ids), claim
        for item in ids:
            assert findings[item]["usable"] is True, (claim, item)
        if claim["kind"] == "migration_aggregate":
            assert sum(findings[item]["value"] for item in ids) == float(claim["value"])
    inventory = json.loads((site / "distribution-inventory.json").read_text(encoding="utf-8"))
    migration_component = next(
        component for component in inventory["components"]
        if component["component_id"] == "demography-migration-extracts"
    )
    assert set(migration_component["paths"]) == {
        "data/domestic-migration.csv", "data/domestic-migration-coverage.csv"
    }
    assert migration_component["rights_status"] == (
        "source_terms_verification_pending_owner_release"
    )
    chart_component = next(
        component for component in inventory["components"]
        if component["component_id"] == "generated-demography-migration-chart"
    )
    assert chart_component["contained_in"] == ["obyvatelstvo.html"]
    assert "claim-register.csv" in chart_component["source_reference"]
    assert chart_component["rights_status"] == (
        "source_terms_verification_pending_owner_release"
    )
    method = (site / "zdroje-metodika-a-omezeni.html").read_text(encoding="utf-8")
    assert "Vnitrostátní stěhování" in method


def test_composition_publication_clips_migration_to_observation_scope(tmp_path):
    _make_migration_demography(tmp_path)
    out = tmp_path / "scoped-composition"
    composition.run(
        ct.NAME,
        district=ct.DISTRICT,
        domains=["demography"],
        runs_root=tmp_path / "runs",
        out=out,
        to=2030,
        first=2024,
        through=2024,
        offline=True,
    )
    site = tmp_path / "scoped-site"
    publish_composition(out, site)
    page = (site / "obyvatelstvo.html").read_text(encoding="utf-8")
    start = page.index('id="migracni-graf"')
    end = page.index("</figure>", start) + len("</figure>")
    chart = page[start:end]
    assert "Období: <strong>2024</strong>" in chart
    assert "CSV s ročními řádky v rozsahu publikace" in page
    assert "Úplné CSV se všemi řádky" not in page
    assert 'bar-value">18<' in chart
    assert 'bar-value">10<' in chart
    assert 'bar-value">98<' not in chart
    exported = list(
        csv.DictReader((site / "data" / "domestic-migration.csv").open(encoding="utf-8"))
    )
    assert exported
    assert {row["year"] for row in exported} == {"2024"}
    coverage = list(
        csv.DictReader(
            (site / "data" / "domestic-migration-coverage.csv").open(encoding="utf-8")
        )
    )
    assert {row["year"] for row in coverage} == {"2024"}
    public_sources = json.loads((site / "data" / "sources-public.json").read_text())
    assert "mobility_111111_2024" in public_sources["sources"]
    assert "mobility_timeinfo_111111" in public_sources["sources"]
    assert "mobility_111111_2025" not in public_sources["sources"]
    import html as html_module

    method_text = html_module.unescape(
        (site / "zdroje-metodika-a-omezeni.html").read_text(encoding="utf-8")
    )
    assert "TimeExtent=2024" in method_text
    assert "TimeExtent=2025" not in method_text
    assert "mobility_111111_2025" not in method_text
    claims = list(csv.DictReader((site / "claim-register.csv").open(encoding="utf-8")))
    migration_text = json.dumps([
        claim for claim in claims
        if claim["section"] == "Odkud se lidé přistěhovali a kam se odstěhovali?"
    ])
    assert "mobility_111111_2025" not in migration_text


def test_effective_horizon_check_includes_migration_exports(tmp_path):
    from municipal_framework.publication_checks import _effective_horizon_scope_problems

    class Context:
        effective_horizon = "2024"

    site = tmp_path / "site"
    (site / "data").mkdir(parents=True)
    (site / "data" / "domestic-migration.csv").write_text(
        "year,origin_code,origin_name,destination_code,destination_name,moves,status,"
        "source_id,source_url\n"
        "2025,222222,Soused,111111,Test,5,observed,mobility_111111_2025,https://example.test\n",
        encoding="utf-8",
    )
    problems = _effective_horizon_scope_problems(site, Context())
    assert any(
        "data/domestic-migration.csv" in problem and "2025" in problem
        for problem in problems
    )


def test_composition_out_of_scope_migration_claim_has_blank_value(tmp_path):
    _make_migration_demography(tmp_path)
    out = tmp_path / "out-of-scope-composition"
    composition.run(
        ct.NAME,
        district=ct.DISTRICT,
        domains=["demography"],
        runs_root=tmp_path / "runs",
        out=out,
        to=2030,
        first=2021,
        through=2023,
        offline=True,
    )
    site = tmp_path / "out-of-scope-site"
    publish_composition(out, site)
    page = (site / "obyvatelstvo.html").read_text(encoding="utf-8")
    assert "Odkud se lidé přistěhovali a kam se odstěhovali?" in page
    assert "Pro zvolený rozsah publikace neobsahuje" in page
    assert not (site / "data" / "domestic-migration.csv").exists()
    claims = list(csv.DictReader((site / "claim-register.csv").open(encoding="utf-8")))
    claim = next(
        row for row in claims
        if row["label"] == "Vnitrostátní stěhování – dostupnost v rozsahu publikace"
    )
    assert claim["value"] == ""
    assert claim["status"] == "unavailable"


def test_composition_ignores_invalid_migration_rows_outside_scope(tmp_path):
    _make_migration_demography(
        tmp_path,
        extra_flows=[
            {"year": 2025, "origin_code": "500496", "origin_name": "Olomouc",
             "destination_code": ct.CODE, "destination_name": ct.NAME, "moves": "bad",
             "status": "observed", "source_id": "mobility_111111_2025",
             "source_url": "https://example.test/DojizdkovyProud?TimeExtent=2025"},
        ],
    )
    out = tmp_path / "scoped-invalid-composition"
    composition.run(
        ct.NAME,
        district=ct.DISTRICT,
        domains=["demography"],
        runs_root=tmp_path / "runs",
        out=out,
        to=2030,
        first=2021,
        through=2024,
        offline=True,
    )
    site = tmp_path / "scoped-invalid-site"
    publish_composition(out, site)
    exported = list(
        csv.DictReader((site / "data" / "domestic-migration.csv").open(encoding="utf-8"))
    )
    assert exported
    assert {row["year"] for row in exported} == {"2024"}


def test_composition_rejected_migration_coverage_is_unusable(tmp_path):
    _make_migration_demography(
        tmp_path,
        extra_coverage=[
            {"year": 2023, "direction": direction, "status": "rejected",
             "observed_moves": "", "pairs_reported": "", "pairs_with_moves": "",
             "zero_pairs": "", "suppressed_pairs": "", "source_id": "",
             "source_url": "", "reason": "direction_total_mismatch"}
            for direction in ("in", "out")
        ],
    )
    out = tmp_path / "rejected-migration-composition"
    composition.run(
        ct.NAME,
        district=ct.DISTRICT,
        domains=["demography"],
        runs_root=tmp_path / "runs",
        out=out,
        to=2030,
        first=2021,
        through=2025,
        offline=True,
    )
    checkpoint = json.loads((out / "checkpoint.json").read_text(encoding="utf-8"))
    result_dir = out / checkpoint["result_directory"]
    findings = {
        finding["id"]: finding
        for finding in json.loads(
            (result_dir / "evidence.json").read_text(encoding="utf-8")
        )["findings"]
    }
    for direction in ("IN", "OUT"):
        finding = findings[f"demography:MIG-COVERAGE-2023-{direction}"]
        assert finding["status"] == "rejected"
        assert finding["consumption_status"] == "rejected"
        assert finding["usable"] is False
        assert finding["value"] is None
    site = tmp_path / "rejected-migration-site"
    manifest = publish_composition(out, site)
    assert manifest["validation_status"] == "passed"
    claims = list(csv.DictReader((site / "claim-register.csv").open(encoding="utf-8")))
    migration_claims = [
        claim for claim in claims
        if claim["section"] == "Odkud se lidé přistěhovali a kam se odstěhovali?"
    ]
    assert migration_claims
    assert not any(
        "demography:MIG-COVERAGE-2023-IN" in claim["evidence_ids"]
        or "demography:MIG-COVERAGE-2023-OUT" in claim["evidence_ids"]
        for claim in migration_claims
    )
