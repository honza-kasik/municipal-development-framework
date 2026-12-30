"""Local Czech website for validated cross-domain composition runs.

The publisher is deliberately a consumer of existing validated analytical outputs:
it never downloads sources, executes domain workflows or recalculates indicators.
It verifies the composition checkpoint and, when located, the selected upstream
validated domain runs before rendering. An owner release record can authorize distribution
of a specific build; see ``publication_release``.
"""

# ruff: noqa: E501

from __future__ import annotations

import csv
import hashlib
import html
import json
import math
import re
import urllib.parse
from collections import Counter, defaultdict
from importlib.metadata import distribution
from importlib.resources import files as resource_files
from pathlib import Path
from shutil import copyfile
from unicodedata import normalize

from municipal_framework import (
    commuting_publication,
    dependencies,
    population_peers_publication,
    publication_analytics,
    publication_release,
    services_publication,
    status_rules,
    transport_publication,
    waste_publication,
)
from municipal_framework.age_composition_publication import (
    age_csv_export,
)
from municipal_framework.capacity_coverage_publication import (
    CSV_FIELDS as CAPACITY_COVERAGE_CSV_FIELDS,
)
from municipal_framework.capacity_coverage_publication import (
    CSV_PATH as CAPACITY_COVERAGE_EXPORT,
)
from municipal_framework.capacity_coverage_publication import (
    csv_rows as capacity_coverage_csv_rows,
)
from municipal_framework.census_composition_publication import (
    CSV_FIELDS as CENSUS_CSV_FIELDS,
)
from municipal_framework.census_composition_publication import (
    CSV_PATH as CENSUS_COMPOSITION_EXPORT,
)
from municipal_framework.census_composition_publication import (
    csv_rows as census_csv_rows,
)
from municipal_framework.cz.domestic_migration import COVERAGE_FIELDS, FLOW_FIELDS
from municipal_framework.fiscal_sensitivity import fiscal_sensitivity_integrity_problems
from municipal_framework.fiscal_sensitivity_publication import (
    CSV_PATH as FISCAL_SENSITIVITY_CSV_PATH,
)
from municipal_framework.fiscal_sensitivity_publication import (
    fiscal_sensitivity_csv_export,
)
from municipal_framework.profile import sha256
from municipal_framework.publication import copy_publication_assets
from municipal_framework.publication_checks import (
    _claim_problems,
    _effective_horizon_scope_problems,
    _evidence_public_problems,
    _forbidden_path_problems,
    _hidden_unavailable_leak_problems,
    _html_link_problems,
    _map_data_problems,
    verify_composition_publication,
)
from municipal_framework.publication_common import (
    CROSS_PAGE,
    DOMAIN_ORDER,
    DOMAIN_PAGES,
    MAP_PAGE,
    METHOD_PAGE,
    SOURCE_LINE_PLACEHOLDER,
    SPATIAL_DOMAINS,
    PublicationContext,
    _capacity_static_requirement,
    _claim_value_matches,
    _load_json,
    _number,
    _read_csv,
    _year_from_value,
    capacity_coverage_publication_data,
    census_household_dwelling_data,
    commuting_publication_data,
    demography_migration_data,
    functional_expenditure_data,
    services_publication_data,
    territorial_stock_publication_data,
    transport_publication_data,
    waste_publication_data,
)
from municipal_framework.publication_edition import page
from municipal_framework.publication_edition_interactive import write as write_data
from municipal_framework.publication_maps import (
    build_map_presentation,
)
from municipal_framework.publication_pages.commuting import (
    build_commuting_page,
)
from municipal_framework.publication_pages.cross_domain import (
    build_cross_domain_page,
)
from municipal_framework.publication_pages.demography import (
    build_demography_page,
    population_peers_publication_data,
)
from municipal_framework.publication_pages.finance import (
    FUNCTIONAL_EXPORT,
    build_finance_page,
)
from municipal_framework.publication_pages.fiscal import (
    build_fiscal_page,
)
from municipal_framework.publication_pages.housing import (
    build_housing_page,
)
from municipal_framework.publication_pages.housing_demand import (
    HOUSING_PROFILE_EXPORT,
    HOUSING_SENSITIVITY_EXPORT,
    build_housing_demand_page,
    housing_profile_data,
    housing_sensitivity_data,
)
from municipal_framework.publication_pages.index import (
    PEER_MIGRATION_EXPORT,
    build_index_page,
    peer_migration_comparison,
)
from municipal_framework.publication_pages.maps import (
    build_maps_page,
)
from municipal_framework.publication_pages.method import (
    COMPOSITION_CONTRACT_VERSION,
    PUBLICATION_CONTRACT_VERSION,
    SCENARIO_SERIES_EXPORT,
    _public_source_entries,
    _repository_url,
    build_method_page,
)
from municipal_framework.publication_pages.rud import (
    build_rud_page,
)
from municipal_framework.publication_pages.services import (
    build_services_page,
)
from municipal_framework.publication_pages.spatial import (
    build_spatial_page,
)
from municipal_framework.publication_pages.spatial_capacity import (
    build_spatial_capacity_page,
)
from municipal_framework.publication_pages.spatial_planning import (
    build_spatial_planning_page,
)
from municipal_framework.publication_pages.transport import (
    build_transport_page,
)
from municipal_framework.publication_pages.waste import (
    build_waste_page,
)
from municipal_framework.publication_readability import page_readability_problems
from municipal_framework.territorial_stock_publication import (
    CSV_FIELDS as TERRITORIAL_CSV_FIELDS,
)
from municipal_framework.territorial_stock_publication import (
    CSV_PATH as TERRITORIAL_STOCK_EXPORT,
)
from municipal_framework.territorial_stock_publication import (
    csv_rows as territorial_csv_rows,
)

ANALYTICAL_FILES = {
    "cross_domain_consistency.csv",
    "domain_summary.csv",
    "evidence.json",
    "integrated_indicators.csv",
    "manifest.json",
    "parameters.json",
    "report.md",
    "run_identity.json",
    "scenario_linkage.csv",
    "sources.json",
    "validation.json",
}


def _verify_inventory(directory: Path, checkpoint: dict, *, composition: bool):
    digest = checkpoint.get("analytical_fingerprint") or checkpoint.get("fingerprint")
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Invalid composition checkpoint analytical fingerprint")
    state = checkpoint.get("state")
    if state not in status_rules.ACCEPTED_COMPOSITION_STATES:
        raise ValueError(f"Composition run state {state!r} is not an accepted publication input")
    relative = f"results/{digest}"
    if checkpoint.get("result_directory") != relative:
        raise ValueError(
            "Composition checkpoint result_directory differs from analytical fingerprint"
        )
    if checkpoint.get("validation_status") not in (None, state):
        raise ValueError("Composition checkpoint validation status differs from state")
    files = checkpoint.get("files")
    if not isinstance(files, dict) or not files:
        raise ValueError("Composition checkpoint lacks verified file inventory")
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Composition result directory must be a real directory")
    if directory.resolve() != directory.parents[1].resolve() / relative:
        raise ValueError("Composition result directory escapes the run workspace")
    actual = {
        path.name: sha256(path)
        for path in sorted(directory.iterdir())
        if path.is_file() and not path.is_symlink()
    }
    if set(files) != set(actual):
        raise ValueError(
            "Composition checkpoint inventory differs from result directory: "
            f"missing={sorted(set(files) - set(actual))}; "
            f"unexpected={sorted(set(actual) - set(files))}"
        )
    if any((directory / name).is_symlink() for name in files):
        raise ValueError("Composition result directory contains a symbolic link")
    for name, expected in sorted(files.items()):
        if Path(name).name != name or name in {".", ".."}:
            raise ValueError("Invalid composition checkpoint file name")
        if actual[name] != expected:
            raise ValueError(f"Composition output hash differs: {name}")
    execution_name = checkpoint.get("execution_metadata_file") or "execution.json"
    expected_analytical = {
        name: digest_value for name, digest_value in files.items() if name != execution_name
    }
    analytical = checkpoint.get("analytical_files")
    if composition:
        if not isinstance(analytical, dict):
            raise ValueError("Composition checkpoint lacks analytical file inventory")
        if analytical != expected_analytical:
            raise ValueError(
                "Composition checkpoint analytical inventory differs from verified files"
            )
        if not ANALYTICAL_FILES <= set(analytical):
            raise ValueError(
                "Composition analytical inventory lacks required outputs: "
                f"{sorted(ANALYTICAL_FILES - set(analytical))}"
            )
    elif analytical is not None and analytical != expected_analytical:
        raise ValueError("Upstream analytical inventory differs from checkpoint files")
    return digest, state, actual, execution_name


def _verify_analytical_fingerprints(
    result_dir: Path, manifest: dict, validation: dict, evidence: dict, identity: dict, digest: str
):
    if manifest.get("contract", {}).get("version") != COMPOSITION_CONTRACT_VERSION:
        raise ValueError(
            "Composition contract version is not supported by this publication contract: "
            f"{manifest.get('contract', {}).get('version')!r}"
        )
    if validation.get("contract", {}).get("version") != COMPOSITION_CONTRACT_VERSION:
        raise ValueError("Validation contract version differs from the publication boundary")
    if identity.get("contract", {}).get("version") != COMPOSITION_CONTRACT_VERSION:
        raise ValueError("Run identity contract version differs from the publication boundary")
    for label, payload in (
        ("manifest", manifest),
        ("validation", validation),
        ("evidence", evidence),
    ):
        if payload.get("analytical_fingerprint") != digest:
            raise ValueError(f"{label} analytical fingerprint differs from checkpoint")
    status = manifest.get("status")
    if status != validation.get("status") or status not in status_rules.ACCEPTED_COMPOSITION_STATES:
        raise ValueError("Composition manifest/validation status is not accepted")
    if manifest.get("publication_approval") != "pending":
        raise ValueError("Composition publication approval is not pending in a review input")
    if validation.get("web_publication") != "not_implemented":
        raise ValueError("Composition run unexpectedly claims web publication")
    integrity = validation.get("evidence_integrity") or {}
    if integrity.get("status") != "passed":
        raise ValueError("Composition evidence integrity did not pass")
    if integrity.get("unresolved_source_references"):
        raise ValueError("Composition evidence contains unresolved source references")
    if integrity.get("duplicate_ids"):
        raise ValueError("Composition evidence contains duplicate evidence identifiers")
    findings = evidence.get("findings")
    if not isinstance(findings, list) or not findings:
        raise ValueError("Composition evidence lacks findings")
    ids = [finding.get("id") for finding in findings]
    if len(ids) != len(set(ids)):
        raise ValueError("Composition evidence contains duplicate finding identifiers")
    for finding in findings:
        consumption = finding.get("consumption_status")
        if consumption not in status_rules.CONSUMPTION_STATUSES:
            raise ValueError(f"Finding {finding.get('id')} has unknown status {consumption!r}")
        if not status_rules.is_usable(consumption):
            if finding.get("usable") is True or finding.get("value") is not None:
                raise ValueError(
                    "Composition evidence has a rejected/unavailable finding with a usable value"
                )
        if finding.get("usable") is False and finding.get("value") is not None:
            raise ValueError("Composition evidence has an unusable finding with a value")
    domains = manifest.get("domains")
    if not isinstance(domains, dict) or not domains:
        raise ValueError("Composition manifest lacks selected domains")
    identity_domains = identity.get("domains")
    if not isinstance(identity_domains, dict):
        raise ValueError("Composition identity lacks domain identities")
    for kind, item in sorted(domains.items()):
        identity_item = identity_domains.get(kind)
        if not isinstance(identity_item, dict):
            raise ValueError(f"Composition identity lacks selected domain {kind}")
        if str(item.get("analytical_fingerprint")) != str(
            identity_item.get("analytical_fingerprint")
        ):
            raise ValueError(f"Composition domain identity fingerprint differs for {kind}")
        if str(item.get("contract_version")) != str(identity_item.get("contract_version")):
            raise ValueError(f"Composition domain identity contract differs for {kind}")
        if item.get("analytical_files") != identity_item.get("analytical_files"):
            raise ValueError(f"Composition domain analytical inventory differs for {kind}")
    if any(check.get("is_contradiction") for check in validation.get("consistency_checks") or []):
        raise ValueError("Composition contains a hard cross-domain contradiction")
    if any(
        check.get("status") == "mismatch" for check in validation.get("consistency_checks") or []
    ):
        raise ValueError("Composition contains a mismatched cross-domain consistency check")


def verify_composition_run(run_dir: Path) -> dict:
    """Verify a completed composition checkpoint and all analytical output hashes."""
    run_dir = Path(run_dir)
    checkpoint_path = run_dir / "checkpoint.json"
    if not checkpoint_path.is_file():
        raise ValueError(f"Composition checkpoint missing: {checkpoint_path}")
    checkpoint = _load_json(checkpoint_path)
    digest = checkpoint.get("analytical_fingerprint") or checkpoint.get("fingerprint")
    result_dir = run_dir / "results" / str(digest)
    digest, state, files, execution_name = _verify_inventory(
        result_dir, checkpoint, composition=True
    )
    manifest = _load_json(result_dir / "manifest.json")
    validation = _load_json(result_dir / "validation.json")
    evidence = _load_json(result_dir / "evidence.json")
    identity = _load_json(result_dir / "run_identity.json")
    parameters = _load_json(result_dir / "parameters.json")
    sources = _load_json(result_dir / "sources.json")
    _verify_analytical_fingerprints(result_dir, manifest, validation, evidence, identity, digest)
    if manifest.get("municipality") != validation.get("municipality"):
        raise ValueError("Composition manifest and validation describe different municipalities")
    if manifest.get("municipality") != evidence.get("municipality"):
        raise ValueError("Composition manifest and evidence describe different municipalities")
    if manifest.get("municipality") != sources.get("municipality"):
        raise ValueError("Composition manifest and sources describe different municipalities")
    execution = None
    execution_path = result_dir / execution_name
    if execution_path.is_file():
        execution = _load_json(execution_path)
    return {
        "run_dir": run_dir,
        "result_dir": result_dir,
        "checkpoint": checkpoint,
        "files": files,
        "analytical_files": {
            name: value for name, value in files.items() if name != execution_name
        },
        "execution_name": execution_name,
        "execution": execution,
        "digest": digest,
        "state": state,
        "manifest": manifest,
        "validation": validation,
        "evidence": evidence,
        "identity": identity,
        "parameters": parameters,
        "sources": sources,
    }


def _resolve_upstream_path(run_dir: Path, raw_path):
    if not raw_path:
        return None
    path = Path(str(raw_path))
    if path.is_absolute():
        return path
    candidates = [
        Path.cwd() / path,
        run_dir.parent / path,
        run_dir.parent.parent / path,
        run_dir / path,
    ]
    for candidate in candidates:
        if (candidate / "checkpoint.json").is_file():
            return candidate
    return candidates[0]


def _verify_upstream_domain(domain, candidate, manifest_domain, manifest):
    if candidate.get("kind") != domain:
        raise ValueError(f"Upstream run kind {candidate.get('kind')!r} differs from {domain}")
    fingerprint = candidate.get("analytical_fingerprint") or candidate.get("fingerprint")
    if fingerprint != manifest_domain.get("analytical_fingerprint"):
        raise ValueError(
            f"Upstream {domain} analytical fingerprint differs from composition manifest"
        )
    manifest_files = manifest_domain.get("analytical_files")
    actual_files = candidate.get("analytical_files")
    if isinstance(manifest_files, dict) and actual_files != manifest_files:
        raise ValueError(
            f"Upstream {domain} analytical file inventory differs from composition manifest"
        )
    if domain in SPATIAL_DOMAINS:
        contract = candidate.get("geospatial_contract") or {}
        artifact = (manifest.get("geospatial_artifacts") or {}).get(domain) or {}
        if str(contract.get("contract_version") or "") != str(
            artifact.get("contract_version") or ""
        ):
            raise ValueError(f"Upstream {domain} geospatial contract version differs")
        if sha256(candidate["result_dir"] / "geospatial_contract.json") != str(
            artifact.get("contract_sha256") or ""
        ):
            raise ValueError(f"Upstream {domain} geospatial contract checksum differs")
        layers = artifact.get("layers") or {}
        for layer_name, spec in sorted(layers.items()):
            for kind in ("metric", "web"):
                entry = (spec or {}).get(kind) or {}
                file_name = str(entry.get("file") or "")
                if not file_name or file_name not in candidate["analytical_files"]:
                    raise ValueError(
                        f"Upstream {domain} geospatial layer {layer_name}/{kind} missing"
                    )
                if candidate["analytical_files"][file_name] != entry.get("sha256"):
                    raise ValueError(
                        f"Upstream {domain} geospatial layer {layer_name}/{kind} checksum differs"
                    )
        for dataset_name, entry in sorted((artifact.get("datasets") or {}).items()):
            if dataset_name not in candidate["analytical_files"]:
                raise ValueError(f"Upstream {domain} geospatial dataset {dataset_name} missing")
            if candidate["analytical_files"][dataset_name] != (entry or {}).get("sha256"):
                raise ValueError(
                    f"Upstream {domain} geospatial dataset {dataset_name} checksum differs"
                )
    return candidate


def load_upstream_runs(composition: dict) -> dict:
    """Locate and validate selected upstream domain runs referenced by the composition run.

    Upstream runs are only used as validated analytical inputs. Their filesystem paths
    are never written into the published site. A missing upstream run is recorded as a
    coverage limitation; an existing but inconsistent/tampered run is rejected.
    """
    run_dir = composition["run_dir"]
    manifest = composition["manifest"]
    execution = composition.get("execution") or {}
    selected_paths = execution.get("absolute_selected_paths") or {}
    upstream = {}
    for domain in sorted(manifest.get("domains") or {}):
        raw = selected_paths.get(domain)
        path = _resolve_upstream_path(run_dir, raw)
        if path is None or not (path / "checkpoint.json").is_file():
            upstream[domain] = None
            continue
        try:
            candidate = dependencies.validate_candidate(path)
        except (ValueError, KeyError, OSError, json.JSONDecodeError) as error:
            raise ValueError(f"Upstream validated {domain} dependency rejected: {error}") from error
        _verify_upstream_domain(domain, candidate, manifest["domains"][domain], manifest)
        upstream[domain] = {
            "run_dir": path,
            "result_dir": Path(candidate["result_dir"]),
            "candidate": candidate,
        }
    return upstream


# Short Czech names of data providers for reader-facing source lines. Matched in order
# against the provider recorded in the verified source registry.
PROVIDER_SHORT_CS = (
    ("MONITOR", "MONITOR Státní pokladny (MF ČR)"),
    ("Financial Administration", "Finanční správa ČR"),
    ("Ministry of Finance", "Ministerstvo financí ČR"),
    ("Czech Statistical Office", "ČSÚ"),
    ("zeměměřický", "ČÚZK"),
    ("AOPK", "AOPK ČR"),
    ("VÚV", "VÚV TGM"),
    ("e-Sbírka", "e-Sbírka"),
    ("Zákony pro lidi", "Zákony pro lidi"),
    ("NGÚP", "Národní geoportál územního plánování"),
    ("lesnický", "Národní lesnický institut"),
    ("local documented", "podklady obce"),
)


def _provider_short_cs(provider):
    text = str(provider or "")
    for needle, label in PROVIDER_SHORT_CS:
        if needle in text:
            return label
    return None


# Official hosts for registry entries that record a pinned URL but no provider name.
PROVIDER_HOSTS_CS = (("csu.gov.cz", "ČSÚ"), ("czso.cz", "ČSÚ"))


def _provider_from_url_cs(url):
    host = urllib.parse.urlsplit(str(url or "")).hostname or ""
    for suffix, label in PROVIDER_HOSTS_CS:
        if host == suffix or host.endswith("." + suffix):
            return label
    return None


def _source_provider_names(context, evidence_ids):
    entries = getattr(context, "_public_source_entries_cache", None)
    if entries is None:
        entries = _public_source_entries(context)
        context._public_source_entries_cache = entries
    names = []
    for evidence_id in evidence_ids:
        finding = context.all_findings.get(evidence_id) or {}
        source_ids = (
            finding.get("resolved_source_ids")
            or finding.get("source_ids")
            or ([finding["source_id"]] if finding.get("source_id") else [])
        )
        for source_id in source_ids:
            entry = entries.get(str(source_id)) or {}
            name = _provider_short_cs(entry.get("provider")) or _provider_from_url_cs(entry.get("url"))
            if name and name not in names:
                names.append(name)
    return names


def _fill_source_lines(context, body):
    def replace(match):
        ids = html.unescape(match.group(2)).split()
        names = _source_provider_names(context, ids)
        label = (", ".join(names) if names else "ověřené výstupy frameworku") + " · "
        return match.group(1) + match.group(3).replace(
            SOURCE_LINE_PLACEHOLDER, html.escape(label), 1
        )

    return re.sub(
        r'(<p class="source-line" data-evidence="([^"]*)">)(.*?</p>)',
        replace,
        body,
        flags=re.DOTALL,
    )


def _dedupe_keyed_blocks(body):
    """Keep only the first block carrying each ``data-text-key`` on a page."""
    seen = set()

    def replace(match):
        key = match.group(2)
        if key in seen:
            return ""
        seen.add(key)
        return match.group(0)

    return re.sub(
        r'<(aside|p)\b[^>]*\bdata-text-key="([^"]+)"[^>]*>.*?</\1>',
        replace,
        body,
        flags=re.DOTALL,
    )


def _dedupe_identical_paragraphs(body, min_chars=60):
    """Drop a prose paragraph that repeats, word for word, an earlier one on the page.

    Tables, per-item cards and source lines are left untouched: they are records, not
    prose, and each card or table must stay self-contained.
    """
    protected = [
        match.span()
        for match in re.finditer(
            r"<(table|article|figure|noscript)\b.*?</\1>", body, flags=re.DOTALL
        )
    ]

    def inside(position):
        return any(start <= position < end for start, end in protected)

    seen = set()
    pieces = []
    last = 0
    for match in re.finditer(r"<p\b([^>]*)>(.*?)</p>", body, flags=re.DOTALL):
        attrs, inner = match.group(1), match.group(2)
        if "<p" in inner or "source-line" in attrs or inside(match.start()):
            continue
        text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", inner))).strip()
        if len(text) < min_chars:
            continue
        if text in seen:
            pieces.append(body[last : match.start()])
            last = match.end()
            continue
        seen.add(text)
    pieces.append(body[last:])
    return "".join(pieces)


def _dedupe_table_hints(body):
    """Show the scroll hint for wide tables once per page; later tables rely on the
    focusable, labelled scroll region and the visual overflow affordance."""
    pattern = re.compile(r'<p class="table-hint">.*?</p>', flags=re.DOTALL)
    hints = list(pattern.finditer(body))
    if len(hints) <= 1:
        return body
    keep = next(
        (
            match
            for match in hints
            if body.startswith('<div class="table-wrap wide-wrap"', match.end())
        ),
        hints[0],
    )
    return pattern.sub(lambda match: match.group(0) if match.start() == keep.start() else "", body)


def _reader_cleanup(context, body):
    body = _fill_source_lines(context, body)
    body = _dedupe_keyed_blocks(body)
    body = _dedupe_identical_paragraphs(body)
    body = _dedupe_table_hints(body)
    return body
FUNCTIONAL_EXPORT_FIELDS = [
    "year",
    "function",
    "function_label_cs",
    "current_czk_nominal",
    "capital_czk_nominal",
    "total_czk_nominal",
    "total_czk_real_per_capita",
    "price_base_year",
    "evidence_ids",
]


def functional_expenditure_csv_export(context):
    data = functional_expenditure_data(context)
    if data["status"] != "available":
        return None
    rows = []
    for year, block in data["years"].items():
        for row in block["rows"]:
            rows.append(
                {
                    "year": year,
                    "function": row["function"],
                    "function_label_cs": row["label"],
                    "current_czk_nominal": row.get("current", ""),
                    "capital_czk_nominal": row.get("capital", ""),
                    "total_czk_nominal": row.get("total", ""),
                    "total_czk_real_per_capita": row.get("per_capita_real", ""),
                    "price_base_year": data.get("price_base_year") or "",
                    "evidence_ids": ";".join(sorted(row["ids"].values())),
                }
            )
    return FUNCTIONAL_EXPORT_FIELDS, rows


def census_composition_csv_export(context):
    data = census_household_dwelling_data(context)
    if data["status"] != "available":
        return None
    return (list(CENSUS_CSV_FIELDS), census_csv_rows(data))


def housing_profile_csv_export(context):
    data = housing_profile_data(context)
    if data["status"] != "available":
        return None
    fields = [
        "demographic_scenario",
        "assumption_profile",
        "stock_scenario",
        "opening_year",
        "horizon_year",
        "persons_per_household",
        "horizon_households",
        "additional_occupied_requirement",
        "cumulative_gross_new_construction",
        "cumulative_losses",
        "is_published_profile",
        "evidence_ids",
    ]
    rows = []
    for scenario in data["scenarios"]:
        for profile in data["profiles"]:
            cell = data["cells"].get((scenario, profile))
            if not cell:
                continue
            rows.append(
                {
                    "demographic_scenario": scenario,
                    "assumption_profile": profile,
                    "stock_scenario": data["stock"],
                    "opening_year": data["opening_year"] or "",
                    "horizon_year": data["horizon"],
                    "persons_per_household": cell.get("size", ""),
                    "horizon_households": cell.get("households", ""),
                    "additional_occupied_requirement": cell["additional"],
                    "cumulative_gross_new_construction": cell.get("gross", ""),
                    "cumulative_losses": cell.get("losses", ""),
                    "is_published_profile": profile == data["published"],
                    "evidence_ids": ";".join(sorted(cell["ids"].values())),
                }
            )
    return fields, rows


def housing_sensitivity_csv_export(context):
    data = housing_sensitivity_data(context)
    if not data["rows"]:
        return None
    fields = [
        "sensitivity_dimension",
        "sensitivity_label",
        "parameter",
        "base_parameter_value",
        "parameter_value",
        "demographic_scenario",
        "assumption_profile",
        "stock_scenario",
        "horizon_year",
        "occupied_dwellings_delta",
        "cumulative_gross_new_construction_delta",
        "unavailable_reason",
        "evidence_ids",
    ]
    rows = []
    for row in data["rows"]:
        rows.append(
            {
                "sensitivity_dimension": row["dimension"],
                "sensitivity_label": row["label"],
                "parameter": row["parameter"],
                "base_parameter_value": "" if row["base"] is None else row["base"],
                "parameter_value": "" if row["value"] is None else row["value"],
                "demographic_scenario": row["scenario"],
                "assumption_profile": row["profile"],
                "stock_scenario": row["stock"],
                "horizon_year": data["horizon"],
                "occupied_dwellings_delta": row.get("occupied", ""),
                "cumulative_gross_new_construction_delta": row.get("gross", ""),
                "unavailable_reason": "; ".join(sorted(set(row["reasons"].values()))),
                "evidence_ids": ";".join(sorted(row["ids"].values())),
            }
        )
    return fields, rows


def territorial_stock_csv_export(context):
    data = territorial_stock_publication_data(context)
    if data.get("status") != "available":
        return None
    return (list(TERRITORIAL_CSV_FIELDS), territorial_csv_rows(data))


def services_csv_export(context):
    data = services_publication_data(context)
    if data.get("status") != "available":
        return None
    return (list(services_publication.CSV_FIELDS), services_publication.csv_rows(data))


def commuting_csv_export(context):
    data = commuting_publication_data(context)
    if data.get("status") != "available":
        return None
    return (list(commuting_publication.CSV_FIELDS), commuting_publication.csv_rows(data))


def population_peers_csv_export(context):
    data = population_peers_publication_data(context)
    if data.get("status") != "available":
        return None
    return (
        list(population_peers_publication.CSV_FIELDS),
        population_peers_publication.csv_rows(data, context.code, context.town),
    )


def transport_csv_export(context):
    data = transport_publication_data(context)
    if data.get("status") != "available":
        return None
    return (list(transport_publication.CSV_FIELDS), transport_publication.csv_rows(data))


def capacity_coverage_csv_export(context):
    data = capacity_coverage_publication_data(context)
    if data.get("status") != "available":
        return None
    return (list(CAPACITY_COVERAGE_CSV_FIELDS), capacity_coverage_csv_rows(data))
PEER_MIGRATION_COLUMNS = (
    "period_start", "period_end", "cohort", "cohort_rule",
    "fixed_cohort_municipalities", "included_municipalities", "excluded_municipalities",
    "focus_municipality_code", "focus_municipality_name", "metric",
    "focus_value", "peer_median", "unit", "status", "source_reference",
)
SCENARIO_SERIES_COLUMNS = (
    "municipality_code", "domain", "scenario", "demographic_scenario",
    "housing_profile", "housing_stock", "year", "reference_date", "price_base_year",
    "metric", "value", "value_lower", "value_upper", "unit", "status",
    "source_reference", "source_run_fingerprint", "evidence_id", "derivation",
)
HOUSING_SERIES_FIELDS = {
    "population": ("osob", "horizon_population"),
    "households": ("domácností", "horizon_occupied_dwellings"),
    "occupied_dwellings": ("bytů", "horizon_occupied_dwellings"),
    "cumulative_gross_new_construction": ("bytů", "cumulative_gross_new_construction"),
    "gross_new_construction": ("bytů", "cumulative_gross_new_construction"),
    "losses": ("bytů", "cumulative_gross_new_construction"),
    "household_population": ("osob", "horizon_population"),
    "modelled_household_persons_per_occupied_dwelling": ("osob/byt", "horizon_occupied_dwellings"),
}
FISCAL_SERIES_FIELDS = {
    "annual_difference_vs_constant_population_czk": "status",
    "cumulative_difference_vs_constant_population_czk": "cumulative_status",
}


def peer_migration_export_rows(comparison):
    if not comparison or not comparison.get("available"):
        return []
    base = {
        "period_start": comparison["period_start"],
        "period_end": comparison["period_end"],
        "cohort": comparison["cohort"],
        "cohort_rule": comparison["cohort_rule"],
        "fixed_cohort_municipalities": comparison["fixed_cohort_municipalities"],
        "included_municipalities": comparison["included_municipalities"],
        "excluded_municipalities": comparison["excluded_municipalities"],
        "focus_municipality_code": comparison["focus_municipality_code"],
        "focus_municipality_name": comparison["focus_municipality_name"],
        "status": "derived_from_validated_observations",
        "source_reference": comparison["source_reference"],
    }
    rows = []
    metric_specs = (
        ("immigration_per_1000", "osob na 1 000 obyvatel a rok"),
        ("emigration_per_1000", "osob na 1 000 obyvatel a rok"),
        ("net_migration_per_1000", "osob na 1 000 obyvatel a rok"),
    )
    for metric, unit in metric_specs:
        rows.append({
            **base,
            "metric": metric,
            "focus_value": round(comparison["focus_rates"][metric], 6),
            "peer_median": round(comparison["peer_median_rates"][metric], 6),
            "unit": unit,
        })
    for metric, unit in (
        ("immigration_total", "osob"),
        ("emigration_total", "osob"),
        ("net_migration_total", "osob"),
        ("natural_change_total", "osob"),
        ("population_midyear_sum", "osob"),
    ):
        value = comparison["focus_totals"].get(metric)
        if value is None:
            continue
        rows.append({
            **base,
            "metric": metric,
            "focus_value": round(value, 6),
            "peer_median": "",
            "unit": unit,
        })
    return rows


def _scenario_series(context):
    """Project verified annual rows into a public long-form dataset with explicit units."""
    horizon = _year_from_value(context.effective_horizon)
    if horizon is None:
        return []
    highlights = context.highlights.get("demography") or {}
    scenarios = {
        name for name, info in (highlights.get("scenarios") or {}).items()
        if info.get("usable") is True
        and _year_from_value(info.get("year")) == horizon
    }
    # A validated endpoint identifies an upstream scenario and metric family.
    # An endpoint excluded solely by the shorter horizon can identify its series,
    # but must never contribute an endpoint value or evidence ID to public data.
    housing_evidence = {}
    fiscal_evidence = {}
    for finding in context.findings:
        if finding.get("kind") != "conditional_scenario":
            continue
        is_usable = (
            finding.get("usable") is True
            and finding.get("consumption_status") in {"conditional", "limited", "bounded"}
        )
        is_clipped = (
            finding.get("composition_scope_status") == "excluded_upstream_beyond_effective_horizon"
            and finding.get("original_status") in {
                "validated", "validated_with_limitations", "exact", "bounded", "uncertain_raw_area",
            }
            and (_year_from_value(finding.get("year")) or 0) > horizon
        )
        if not (is_usable or is_clipped):
            continue
        if finding.get("domain") == "housing-demand":
            housing_evidence[(finding.get("scenario_id"), finding.get("field"))] = finding
        if (
            finding.get("domain") == "fiscal"
            and finding.get("field") == "cumulative_difference_vs_constant_population_czk"
        ):
            fiscal_evidence[finding.get("scenario")] = finding

    series = []
    seen = set()
    fingerprints = context.manifest.get("domains") or {}

    def add(domain, filename, scenario, year, metric, value, unit, *,
            status="conditional", lower=None, upper=None, evidence=None, **dimensions):
        if value is None and (lower is None or upper is None or lower > upper):
            return
        key = (domain, scenario, year, metric)
        if key in seen:
            raise ValueError(f"Duplicate publication scenario metric: {key}")
        seen.add(key)
        evidence_id = ""
        if (
            evidence and evidence.get("usable") is True and value is not None
            and _year_from_value(evidence.get("year")) == year
            and _claim_value_matches(context, [evidence["id"]], value)
        ):
            evidence_id = evidence["id"]
        series.append({
            "municipality_code": context.code, "domain": domain, "scenario": scenario,
            "year": year, "metric": metric, "value": value, "value_lower": lower,
            "value_upper": upper, "unit": unit, "status": status, "evidence_id": evidence_id,
            "source_reference": f"upstream:{domain}:{filename}:scenario={scenario}:year={year}:metric={metric}",
            "source_run_fingerprint": fingerprints.get(domain, {}).get("analytical_fingerprint"),
            **dimensions,
        })

    for row in context.upstream_rows("demography", "projection.csv"):
        scenario = row.get("scenario")
        date = row.get("reference_date")
        year = _year_from_value(date)
        if (
            row.get("municipality_code") != context.code or scenario not in scenarios
            or year is None or year > horizon
        ):
            continue
        for metric in (
            "closing_population", "births", "deaths", "net_migration", "arrivals", "departures",
        ):
            value = _number(row.get(metric))
            if value is not None and (value >= 0 or metric == "net_migration"):
                add("demography", "projection.csv", scenario, year, metric, value, "osob",
                    demographic_scenario=scenario, reference_date=date)

    for row in context.upstream_rows("housing-demand", "demand_scenarios_annual.csv"):
        scenario = row.get("scenario_id")
        demographic = row.get("demographic_scenario")
        profile = row.get("assumption_profile")
        stock = row.get("stock_scenario")
        year = _year_from_value(row.get("year"))
        if (
            demographic not in scenarios | {"constant_population"} or not profile or not stock
            or scenario != f"{demographic}|{profile}|{stock}"
            or row.get("status") != "conditional_scenario" or year is None or year > horizon
        ):
            continue
        values = {metric: _number(row.get(metric)) for metric in HOUSING_SERIES_FIELDS}
        occupied = values["occupied_dwellings"]
        people = values["household_population"]
        ratio_metric = "modelled_household_persons_per_occupied_dwelling"
        values[ratio_metric] = (
            people / occupied if people is not None and occupied and occupied > 0 else None
        )
        for metric, (unit, anchor) in HOUSING_SERIES_FIELDS.items():
            value = values[metric]
            evidence = housing_evidence.get((scenario, anchor))
            if evidence and value is not None and value >= 0 and math.isfinite(value):
                add(
                    "housing-demand", "demand_scenarios_annual.csv", scenario, year, metric,
                    value, unit, evidence=evidence if metric in {
                        "population", "occupied_dwellings", "cumulative_gross_new_construction",
                    } else None,
                    demographic_scenario=demographic, housing_profile=profile, housing_stock=stock,
                    reference_date=row.get("reference_date"),
                    derivation="household_population / occupied_dwellings" if metric == ratio_metric else "",
                )

    for row in context.upstream_rows("fiscal", "annual.csv"):
        scenario = row.get("scenario")
        year = _year_from_value(row.get("year"))
        price_year = _year_from_value(row.get("tax_base_year"))
        evidence = fiscal_evidence.get(scenario)
        if (
            scenario not in scenarios or not evidence or year is None or year > horizon
            or price_year is None
        ):
            continue
        for metric, status_field in FISCAL_SERIES_FIELDS.items():
            status = row.get(status_field)
            if status not in {"exact", "bounded", "uncertain_raw_area"}:
                continue
            value = _number(row.get(metric)) if status == "exact" else None
            if status == "exact" and value is None:
                continue
            lower = _number(row.get(metric.replace("_czk", "_lower_czk"))) if status != "exact" else None
            upper = _number(row.get(metric.replace("_czk", "_upper_czk"))) if status != "exact" else None
            add(
                "fiscal", "annual.csv", scenario, year, metric, value, "CZK",
                status=status, lower=lower, upper=upper, demographic_scenario=scenario,
                price_base_year=price_year, reference_date=row.get("population_reference_date"),
                evidence=evidence if status == "exact" and status_field == "cumulative_status" else None,
            )
    return sorted(series, key=lambda row: (row["domain"], row["scenario"], row["year"], row["metric"]))


# ---------------------------------------------------------------------- public data and inventories


def _write_csv_file(path: Path, fieldnames, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(fieldnames), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {key: "" if row.get(key) is None else row.get(key) for key in fieldnames}
            )


def _write_json_file(path: Path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _public_evidence_payload(context):
    findings = []
    for finding in sorted(context.usable_findings, key=lambda item: str(item.get("id"))):
        item = dict(finding)
        # internal implementation diagnostics are not public evidence fields
        item.pop("domain_validation_status", None)
        item.pop("classification_error", None)
        findings.append(item)
    return {
        "status": "public_evidence_subset_usable_only",
        "analytical_fingerprint": context.composition["digest"],
        "municipality": context.municipality,
        "contract": {
            "publication_contract_version": PUBLICATION_CONTRACT_VERSION,
            "composition_contract_version": COMPOSITION_CONTRACT_VERSION,
        },
        "finding_count": len(findings),
        "excluded_unusable_finding_count": len(context.findings)
        - len(findings)
        - len(context.withheld_peer_finding_ids),
        "withheld_peer_finding_count": len(context.withheld_peer_finding_ids),
        "findings": findings,
    }


def _public_sources_payload(context):
    sources = {}
    for source_id, info in _public_source_entries(context).items():
        keep = (
            "source_id",
            "family",
            "provider",
            "title",
            "metadata_title",
            "url",
            "license",
            "license_url",
            "status",
            "dataset_reference_date",
            "reference_date_status",
            "reference_period",
            "version",
            "sha256",
            "used_by",
            "direct_domains",
            "limitations",
        )
        item = {key: info.get(key) for key in keep if info.get(key) not in (None, "", [])}
        sources[source_id] = item
    return {
        "status": "public_source_registry_subset",
        "municipality": context.municipality,
        "sources": sources,
        "dependency_references": context.sources.get("dependency_references") or {},
    }


def _public_data_exports(context):
    out = {}
    indicator_fields = [
        "indicator_id",
        "domain",
        "metric",
        "year",
        "scenario",
        "value",
        "unit",
        "status",
        "consumption_status",
        "usable",
        "evidence_id",
        "reference_file",
        "reference_run_fingerprint",
    ]
    indicator_rows = []
    for row in context.indicators:
        indicator_rows.append({key: row.get(key) for key in indicator_fields})
    out["data/integrated-indicators.csv"] = (indicator_fields, indicator_rows)
    migration = demography_migration_data(context)
    if migration.get("status") == "present" and migration.get("coverage"):
        out["data/domestic-migration.csv"] = (
            FLOW_FIELDS,
            [
                {key: row.get(key, "") for key in FLOW_FIELDS}
                for row in migration.get("flows") or []
            ],
        )
        out["data/domestic-migration-coverage.csv"] = (
            COVERAGE_FIELDS,
            [
                {key: row.get(key, "") for key in COVERAGE_FIELDS}
                for row in migration.get("coverage") or []
            ],
        )
    age_export = age_csv_export(context)
    if age_export:
        out["data/vekove-slozeni.csv"] = age_export
    functional_export = functional_expenditure_csv_export(context)
    if functional_export:
        out[FUNCTIONAL_EXPORT] = functional_export
    census_export = census_composition_csv_export(context)
    if census_export:
        out[CENSUS_COMPOSITION_EXPORT] = census_export
    territorial_export = territorial_stock_csv_export(context)
    if territorial_export:
        out[TERRITORIAL_STOCK_EXPORT] = territorial_export
    services_export = services_csv_export(context)
    if services_export:
        out[services_publication.CSV_PATH] = services_export
    commuting_export = commuting_csv_export(context)
    if commuting_export:
        out[commuting_publication.CSV_PATH] = commuting_export
    peers_export = population_peers_csv_export(context)
    if peers_export:
        out[population_peers_publication.CSV_PATH] = peers_export
    transport_export = transport_csv_export(context)
    if transport_export:
        out[transport_publication.CSV_PATH] = transport_export
    waste_data = waste_publication_data(context)
    if waste_data.get("status") == "available":
        out[waste_publication.CSV_PATH] = (
            list(waste_publication.CSV_FIELDS), waste_publication.csv_rows(waste_data)
        )
    capacity_coverage_export = capacity_coverage_csv_export(context)
    if capacity_coverage_export:
        out[CAPACITY_COVERAGE_EXPORT] = capacity_coverage_export
    profile_export = housing_profile_csv_export(context)
    if profile_export:
        out[HOUSING_PROFILE_EXPORT] = profile_export
    sensitivity_export = housing_sensitivity_csv_export(context)
    if sensitivity_export:
        out[HOUSING_SENSITIVITY_EXPORT] = sensitivity_export
    fiscal_sensitivity_export = fiscal_sensitivity_csv_export(context)
    if fiscal_sensitivity_export:
        out[FISCAL_SENSITIVITY_CSV_PATH] = fiscal_sensitivity_export
    if context.scenario_series:
        out[SCENARIO_SERIES_EXPORT] = (SCENARIO_SERIES_COLUMNS, context.scenario_series)
    peer_rows = peer_migration_export_rows(getattr(context, "peer_migration", None))
    if peer_rows:
        out[PEER_MIGRATION_EXPORT] = (PEER_MIGRATION_COLUMNS, peer_rows)
    # Scenario linkage extract: keep only rows within the effective composition horizon.
    source_linkage = context.composition["result_dir"] / "scenario_linkage.csv"
    effective_years = _year_from_value(context.effective_horizon)
    with source_linkage.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        linkage_fields = list(reader.fieldnames or [])
        linkage_rows = []
        for row in reader:
            linkage_year = _year_from_value(row.get("horizon_year"))
            if effective_years is not None and (
                linkage_year is None or linkage_year > effective_years
            ):
                continue
            if effective_years is None and linkage_year is not None:
                continue
            linkage_rows.append({key: row.get(key) for key in linkage_fields})
    out["data/scenario-linkage.csv"] = (linkage_fields, linkage_rows)
    # capacity scenarios public extract (gated highlight values only)
    capacity_fields = (
        "conditional_net_residential_area_m2",
        "gross_theoretical_capacity_dwellings",
        "gross_new_stock_capacity_dwellings",
        "potential_additional_dwellings",
        "additional_capacity_lower_bound",
        "additional_capacity_upper_bound",
        "replacement_capacity_lower_bound",
        "replacement_capacity_upper_bound",
        "signed_net_stock_change_lower_bound",
        "signed_net_stock_change_upper_bound",
        "unreplaced_stock_loss_lower_bound",
        "existing_dwelling_count_lower_bound",
        "existing_dwelling_count_upper_bound",
    )
    if "spatial-capacity" in context.domains:
        rows = []
        h = context.highlights.get("spatial-capacity") or {}
        for scenario in ("low", "central", "high"):
            summary = (h.get("scenario_summary") or {}).get(scenario) or {}
            statuses = (h.get("metric_status") or {}).get(scenario) or {}
            if not summary:
                continue
            for field in capacity_fields:
                entry = statuses.get(field) or {}
                value = _number(summary.get(field)) if entry.get("usable") is not False else None
                rows.append(
                    {
                        "scenario": scenario,
                        "metric": field,
                        "value": "" if value is None else value,
                        "status": entry.get("status") or ("unavailable" if value is None else ""),
                        "consumption_status": entry.get("consumption_status")
                        or ("unavailable" if value is None else ""),
                        "evidence_id": entry.get("evidence_id") or "",
                    }
                )
        static_req = _capacity_static_requirement(context)
        if static_req.get("comparison_available") and static_req.get("static_difference") is not None:
            rows.append({
                "scenario": "central",
                "metric": "static_gross_capacity_minus_model_requirement_dwellings",
                "value": static_req["static_difference"],
                "status": "conditional",
                "consumption_status": "conditional",
                "evidence_id": ";".join(static_req.get("difference_evidence_ids") or []),
            })
        out["data/capacity-scenarios.csv"] = (
            ["scenario", "metric", "value", "status", "consumption_status", "evidence_id"],
            rows,
        )
        comparison_rows = []
        if (h.get("comparison_row_count") or 0) > 0:
            for linkage in context.scenario_linkage:
                if (
                    str(linkage.get("spatial_capacity_demand_comparison_status") or "")
                    != "conditional_demand_comparison"
                ):
                    continue
                if str(linkage.get("horizon_year")) != str(context.effective_horizon):
                    continue
                comparison_rows.append(
                    {
                        "demographic_scenario": linkage.get("scenario"),
                        "effective_horizon": linkage.get("horizon_year"),
                        "remaining_overlap_years": linkage.get(
                            "spatial_capacity_remaining_overlap_years"
                        ),
                        "remaining_gross_new_construction_requirement": linkage.get(
                            "spatial_capacity_remaining_gross_new_construction_requirement"
                        ),
                        "conditional_deliverable_gross_dwellings_within_remaining_overlap": linkage.get(
                            "spatial_capacity_conditional_deliverable_gross_dwellings"
                        ),
                        "remaining_overlap_years_evidence_id": linkage.get(
                            "spatial_capacity_remaining_overlap_years_evidence_id"
                        ),
                        "remaining_gross_requirement_evidence_id": linkage.get(
                            "spatial_capacity_remaining_gross_new_construction_requirement_evidence_id"
                        ),
                        "deliverable_gross_evidence_id": linkage.get(
                            "spatial_capacity_conditional_deliverable_gross_dwellings_evidence_id"
                        ),
                    }
                )
            if comparison_rows:
                out["data/capacity-comparison.csv"] = (
                    [
                        "demographic_scenario",
                        "effective_horizon",
                        "remaining_overlap_years",
                        "remaining_gross_new_construction_requirement",
                        "conditional_deliverable_gross_dwellings_within_remaining_overlap",
                        "remaining_overlap_years_evidence_id",
                        "remaining_gross_requirement_evidence_id",
                        "deliverable_gross_evidence_id",
                    ],
                    comparison_rows,
                )
    return out


def _finding_register_rows(context):
    locations = defaultdict(set)
    for claim in context.claims():
        ids = claim.get("evidence_ids") or ""
        for item in str(ids).split(";"):
            if item:
                locations[item].add(f"{claim['page']}#{claim['section']}")
    rows = []
    for finding in sorted(context.findings, key=lambda item: str(item.get("id"))):
        evidence_id = str(finding.get("id"))
        usable = status_rules.finding_usable(finding)
        withheld = (
            "beyond_effective_composition_horizon"
            if evidence_id in context.beyond_effective_horizon_finding_ids
            else "single_value_of_compared_municipality"
            if evidence_id in context.withheld_peer_finding_ids
            else ""
        )
        if withheld:
            rows.append(
                {
                    "evidence_id": evidence_id,
                    "domain": finding.get("domain") or "",
                    "kind": finding.get("kind") or "",
                    "original_status": finding.get("original_status")
                    or finding.get("status")
                    or "",
                    "consumption_status": finding.get("consumption_status") or "",
                    "usable": "False",
                    "disposition": "excluded",
                    "public_location": "",
                    "exclusion_reason": withheld,
                }
            )
            continue
        if not usable:
            reason = (
                finding.get("composition_scope_status")
                or finding.get("rejection_reason")
                or finding.get("scope_exclusion_reason")
                or f"consumption_status:{finding.get('consumption_status')}"
            )
            rows.append(
                {
                    "evidence_id": evidence_id,
                    "domain": finding.get("domain") or "",
                    "kind": finding.get("kind") or "",
                    "original_status": finding.get("original_status")
                    or finding.get("status")
                    or "",
                    "consumption_status": finding.get("consumption_status") or "",
                    "usable": "False",
                    "disposition": "excluded",
                    "public_location": "",
                    "exclusion_reason": reason,
                }
            )
            continue
        public_locs = sorted(locations.get(evidence_id, ()))
        if public_locs:
            rows.append(
                {
                    "evidence_id": evidence_id,
                    "domain": finding.get("domain") or "",
                    "kind": finding.get("kind") or "",
                    "original_status": finding.get("original_status")
                    or finding.get("status")
                    or "",
                    "consumption_status": finding.get("consumption_status") or "",
                    "usable": "True",
                    "disposition": "published",
                    "public_location": ";".join(public_locs),
                    "exclusion_reason": "",
                }
            )
        else:
            rows.append(
                {
                    "evidence_id": evidence_id,
                    "domain": finding.get("domain") or "",
                    "kind": finding.get("kind") or "",
                    "original_status": finding.get("original_status")
                    or finding.get("status")
                    or "",
                    "consumption_status": finding.get("consumption_status") or "",
                    "usable": "True",
                    "disposition": "structured_evidence_download",
                    "public_location": "evidence-public.json",
                    "exclusion_reason": "",
                }
            )
    by_id = {str(finding.get("id")): finding for finding in context.findings}
    for row in rows:
        finding = by_id.get(str(row.get("evidence_id"))) or {}
        row["source_ids"] = ";".join(str(item) for item in (finding.get("source_ids") or []))
        lineage = []
        for field in (
            "derived_from",
            "input_finding_ids",
            "lineage_finding_ids",
            "component_finding_ids",
        ):
            values = finding.get(field)
            if isinstance(values, list):
                lineage.extend(str(item) for item in values if item)
        for field in ("baseline_finding_id", "current_finding_id"):
            if finding.get(field):
                lineage.append(str(finding[field]))
        row["derived_from"] = ";".join(dict.fromkeys(lineage))
    return rows


def _release_state(context):
    return (
        publication_release.STATE_APPROVED
        if getattr(context, "release", None)
        else publication_release.STATE_GENERATED
    )


def _release_footer_note(context):
    """Footer of every page: publisher and contact of an approved edition, its
    independence from the municipality and the framework credit (issue #50)."""
    release = getattr(context, "release", None)
    framework = (
        "Vytvořeno nástrojem "
        + publication_release.link(_repository_url(context), publication_release.FRAMEWORK_NAME)
        + " (otevřený zdrojový kód)."
    )
    if not release:
        return framework
    contact = release["correction_contact"]
    publisher = (
        publication_release.link(release["publisher_url"], release["publisher"])
        if release.get("publisher_url")
        else html.escape(release["publisher"])
    )
    parts = [
        f"Vydává {publisher}. Opravy a připomínky: "
        + publication_release.link(
            publication_release.contact_href(contact), publication_release.contact_label(contact)
        )
        + "."
    ]
    if not release.get("publisher_is_municipality"):
        parts.append(publication_release.independence_note(context.town))
    parts.append(framework)
    return " ".join(parts)


def _release_attribution_note(context):
    release = getattr(context, "release", None)
    return (
        f"Vydání schválil(a) {release['approved_by']} dne {release['approved_on']}; "
        f"odpovědný vydavatel: {release['publisher']}; opravy a připomínky: "
        f"{publication_release.contact_label(release['correction_contact'])}; "
        f"zdrojový kód: {_repository_url(context)}."
    )


def _attribution_markdown(context, inventory):
    lines = [
        f"# Atribuce a podmínky užití – {context.town} v datech",
        "",
        "Tento soubor shrnuje zdroje, licence a podmínky užití komponent "
        "publikace. Úplný inventář je v `distribution-inventory.json`.",
        "",
        "## Software a metodika",
        "",
        "- Municipal Development Framework: software AGPL-3.0-only; původní metodika a "
        "dokumentace CC BY-SA 4.0; příslušné texty jsou v adresáři `LICENSES/`.",
        "- JavaScript a CSS jsou součástí `software-source/` a `assets/`; žádné externí "
        "knihovny ani síťové služby nejsou načítány.",
        "",
        "## Data, odvozené výstupy a mapové vrstvy",
        "",
    ]
    grouped = defaultdict(set)
    for entry in inventory.get("components", []):
        rights = entry.get("attribution") or entry.get("rights_summary") or ""
        if rights:
            grouped[rights].add(entry.get("component_id") or entry.get("category") or "component")
    for attribution, components in sorted(grouped.items()):
        lines.append(f"- **{attribution}** – " + ", ".join(sorted(components)))
    lines.extend(
        [
            "",
            "## Vyloučené komponenty",
            "",
        ]
    )
    for item in inventory.get("excluded", []):
        lines.append(
            f"- `{item.get('component')}` – {item.get('reason')} "
            f"(stav práv: {item.get('rights_status')})"
        )
    lines.extend(
        [
            "",
            *(
                ["## Schválení vydání", "", _release_attribution_note(context), ""]
                if context.release else []
            ),
        ]
    )
    return "\n".join(lines)


def _build_distribution_inventory(context, out: Path, base_files: dict):
    """Build a component-level distribution inventory for all distributed files."""
    paths = sorted(base_files)
    approved = bool(context.release)
    default_rights_status = (
        "cleared_owner_approved_release" if approved else "eligible_for_distribution"
    )
    components = []
    assigned = set()

    def add_component(component_id, category, member_paths, **meta):
        members = sorted(p for p in member_paths if p in base_files and p not in assigned)
        if not members:
            return
        assigned.update(members)
        components.append(
            {
                "component_id": component_id,
                "category": category,
                "paths": members,
                "rights_status": meta.get("rights_status", default_rights_status),
                "rights_decision": meta.get(
                    "rights_decision", "verified_public_or_derived_extract_with_attribution"
                ),
                "license": meta.get("license", ""),
                "attribution": meta.get("attribution", ""),
                "source_reference": meta.get("source_reference", ""),
                "transformation": meta.get("transformation", ""),
                "note": meta.get("note", ""),
            }
        )

    page_paths = [p for p in paths if p.endswith(".html")]
    add_component(
        "pages-czech-static",
        "document",
        page_paths,
        rights_decision="original_generated_documentation_project_license",
        license="CC-BY-SA-4.0 (project documentation), AGPL-3.0-only (software)",
        attribution="Municipal Development Framework; obecní data podle uvedených zdrojů",
        transformation="generated from verified analytical outputs with gated values",
    )
    software_paths = [
        p
        for p in paths
        if p
        in {
            "assets/lvd.js",
            "assets/age-composition.js",
            "assets/fiscal-sensitivity.js",
            "assets/functional-expenditure.js",
            "assets/housing-profiles.js",
            "assets/capacity-areas.js",
            "styles.css",
            "software-source/lvd.js",
            "software-source/age-composition.js",
            "software-source/fiscal-sensitivity.js",
            "software-source/functional-expenditure.js",
            "software-source/housing-profiles.js",
            "software-source/capacity-areas.js",
            "software-source/styles.css",
            "software-source/README.md",
            "LICENSES/AGPL-3.0-only.txt",
            "LICENSES/CC-BY-SA-4.0.txt",
            "THIRD-PARTY-NOTICES.md",
        }
    ]
    add_component(
        "publication-software-assets",
        "software_asset",
        software_paths,
        rights_decision="agpl_software_with_corresponding_source_and_notices",
        license="AGPL-3.0-only; documentation CC BY-SA 4.0; third-party notices included",
        attribution="Municipal Development Framework; licence notices in LICENSES/ and THIRD-PARTY-NOTICES.md",
        transformation="editable JavaScript/CSS source is included in software-source/",
    )
    chart_data_paths = [
        p for p in paths if p.startswith("assets/data/") and not p.startswith("assets/data/geoMap")
    ]
    add_component(
        "chart-data-extracts",
        "derived_extract",
        chart_data_paths,
        license="project documentation CC BY-SA 4.0; underlying municipal data per source attribution",
        attribution="Odvozené datové řady z ověřených analytických běhů; zdroje v ATTRIBUTION.md a zdroji",
        transformation="gated public series; no unavailable/rejected values as zero; no raw source archive",
    )
    geospatial_paths = [p for p in paths if p.startswith("assets/data/geoMap")]
    add_component(
        "geospatial-presentation-extracts",
        "geospatial_layer",
        geospatial_paths,
        rights_decision="derived_presentation_extract_of_verified_public_sources_with_attribution",
        license="podle zdrojů vrstev: CC BY 4.0 / veřejné úřední dokumenty; uvedení zdroje povinné",
        attribution="ČÚZK (RÚIAN/VFR/katastr), VÚV TGM, AOPK ČR, místní úřední plánovací dokumenty podle zdrojů vrstev",
        transformation="presentation-only deterministic Douglas-Peucker simplification; analytical EPSG:5514 geometry not distributed and not recalculated",
        note="Raw upstream GeoJSON/Parquet files are not distributed; only simplified local presentation paths and safe descriptive properties.",
    )
    migration = demography_migration_data(context)
    migration_present = (
        migration.get("status") == "present" and bool(migration.get("coverage"))
    )
    if migration_present:
        add_component(
            "demography-migration-extracts",
            "derived_extract",
            ["data/domestic-migration.csv", "data/domestic-migration-coverage.csv"],
            rights_status=(
                "cleared_owner_approved_release"
                if approved
                else "source_terms_verification_pending_owner_release"
            ),
            rights_decision=(
                "derived_factual_extract_from_csu_public_api_with_attribution"
            ),
            license="ČSÚ Mobilita public API data – source terms apply; attribution required",
            attribution="Český statistický úřad – API Mobilita (DojizdkovyProud, "
            "matice migrace, ukazatel POCET)",
            source_reference="upstream:demography:sources.json; claim-register.csv",
            transformation="validated annual origin–destination rows and coverage statuses "
            "clipped to the publication observation scope; missing rows not zero-filled; "
            "raw API responses and caches not distributed",
            note="Both domestic_migration.csv and domestic_migration_coverage.csv are "
            "required together; the extracts mirror the verified upstream demography run.",
        )
    if "data/vekove-slozeni.csv" in base_files:
        add_component(
            "demography-age-composition-extracts",
            "derived_extract",
            ["data/vekove-slozeni.csv"],
            rights_decision="derived_conditional_scenario_extract_from_validated_demography_outputs",
            license="project documentation CC BY-SA 4.0; underlying municipal data per source attribution",
            attribution="Municipal Development Framework; podmíněné kohortní scénáře z ověřeného demografického běhu",
            source_reference="upstream:demography:projection_groups.csv; claim-register.csv; evidence-public.json",
            transformation="validated, horizon-clipped age group values from composition findings; "
            "sex=all used once; unavailable values blank, never zero-filled; overlapping groups not summed",
            note="CSV contains all available groups, scenarios and in-scope years; the page interactive selection is derived from the same findings.",
        )
    if "data/fiskalni-citlivosti.csv" in base_files:
        add_component(
            "fiscal-sensitivity-extracts",
            "derived_extract",
            ["data/fiskalni-citlivosti.csv"],
            rights_decision="derived_conditional_sensitivity_extract_from_validated_fiscal_outputs",
            license="project documentation CC BY-SA 4.0; underlying municipal data per source attribution",
            attribution="Municipal Development Framework; podmíněné fiskální citlivosti z ověřeného fiskálního běhu",
            source_reference="upstream:fiscal:sensitivity.csv; upstream:fiscal:effects_summary.csv; claim-register.csv; evidence-public.json",
            transformation="admitted sensitivity findings at the effective composition horizon; "
            "shorter horizons aggregated from verified annual sensitivity rows with full lineage; "
            "unavailable values blank, never zero-filled",
            note="CSV contains all admitted sensitivity variants for all available scenarios at the effective horizon.",
        )
    attribution_paths = [p for p in paths if p in {"ATTRIBUTION.md"}]
    add_component(
        "attribution-and-notices",
        "licence_notice",
        attribution_paths,
        license="project documentation CC BY-SA 4.0",
        attribution="Municipal Development Framework; source attributions summarized",
    )
    evidence_paths = [
        p
        for p in paths
        if p
        in {
            "evidence-public.json",
            "claim-register.csv",
            "finding-register.csv",
            "data/integrated-indicators.csv",
            "data/scenario-linkage.csv",
            SCENARIO_SERIES_EXPORT,
            "data/capacity-scenarios.csv",
            "data/capacity-comparison.csv",
            "data/peer-migration-comparison.csv",
            "data/sources-public.json",
            "publication-validation.json",
        }
    ]
    add_component(
        "evidence-and-registers",
        "derived_extract",
        evidence_paths,
        license="project documentation CC BY-SA 4.0; source data attribution as listed",
        attribution="Konsolidované ověřené důkazy a odvozené registry; zdroje v data/sources-public.json",
        transformation="usable findings only; rejected/unavailable values excluded; claim and finding registers retained",
    )
    if "interpretation.md" in paths:
        add_component(
            "optional-ai-interpretation",
            "interpretation",
            ["interpretation.md"],
            rights_status=(
                "requester_supplied_owner_approved_release" if approved
                else "requester_supplied"
            ),
            rights_decision=(
                "requester_supplied_separate_interpretation_approved_by_owner" if approved
                else "requester_supplied_separate_interpretation_pending_owner_approval"
            ),
            license="samostatně dodaný text; podmínky dodavatele",
            attribution="Samostatná interpretace s využitím AI; nástroje: "
            + ", ".join(context.ai_tools),
            transformation="copied verbatim; rendered safely in methodology page",
            note=(
                "Separate interpretation approved by the owner for this edition." if approved
                else "Not a deterministic analytical output and not approved for public release."
            ),
        )
    inventory_paths = [p for p in paths if p == "distribution-inventory.json"]
    add_component(
        "distribution-inventory",
        "distribution_metadata",
        inventory_paths,
        license="project documentation CC BY-SA 4.0",
        attribution="Municipal Development Framework",
        transformation="component-level rights and file inventory",
    )
    remaining = [p for p in paths if p not in assigned]
    if remaining:
        add_component(
            "other-public-files",
            "derived_extract",
            remaining,
            license="project documentation CC BY-SA 4.0; source terms",
            attribution="Municipal Development Framework",
        )
    excluded = [
        {
            "component": "raw_national_source_archives_and_caches",
            "reason": "not distributed; raw national archives and source caches remain in analytical source store",
            "rights_status": "excluded_by_scope",
        },
        {
            "component": "raw_upstream_geojson_and_parquet_layers",
            "reason": "not distributed; only deterministic simplified presentation extracts and safe descriptive properties are published",
            "rights_status": "excluded_raw_source_not_redistributed",
        },
        {
            "component": "raw_upstream_domain_csv_outputs",
            "reason": "not distributed verbatim; only gated public extracts, indicators, evidence subset and claim/finding registers are published",
            "rights_status": "excluded_raw_source_not_redistributed",
        },
        {
            "component": "other_municipalities_raw_records",
            "reason": "not distributed; publication is scoped to the selected municipality only",
            "rights_status": "excluded_by_scope",
        },
        {
            "component": "private_execution_metadata_and_filesystem_paths",
            "reason": "not distributed; execution metadata and local paths remain outside the website",
            "rights_status": "excluded_private_metadata",
        },
        {
            "component": "private_review_records_and_internal_diagnostics",
            "reason": "not distributed; the website contains reader-facing verification and summarized diagnostics",
            "rights_status": "excluded_private_review",
        },
        {
            "component": "personal_or_ownership_information",
            "reason": "not distributed; no personal ownership records are included in the publication scope",
            "rights_status": "excluded_personal_data",
        },
        {
            "component": "restricted_or_unavailable_spatial_sources",
            "reason": "forest_protection_zone and infrastructure_national are unavailable/restricted in the verified run and are not represented as zero",
            "rights_status": "excluded_unresolved_or_unavailable_source",
        },
    ]
    files_inventory = {
        rel: {"sha256": sha256(out / rel), "bytes": (out / rel).stat().st_size} for rel in paths
    }
    components.append(
        {
            "component_id": "generated-figures-and-tables",
            "category": "figure",
            "paths": [],
            "contained_in": page_paths,
            "rights_status": default_rights_status,
            "rights_decision": "original_generated_visualisation_from_validated_outputs",
            "license": "CC-BY-SA-4.0 (project documentation); AGPL-3.0-only (rendering software)",
            "attribution": "Municipal Development Framework; zdroje podle vrstev a tabulek",
            "source_reference": "claim-register.csv",
            "transformation": "deterministic inline SVG and HTML tables from gated analytical values; numerical table alternatives included",
            "note": "Figures and tables are embedded in the Czech HTML pages; no external chart service is used.",
        }
    )
    demography_page = f"{DOMAIN_PAGES['demography'][0]}.html"
    if migration_present and demography_page in page_paths:
        components.append(
            {
                "component_id": "generated-demography-migration-chart",
                "category": "figure",
                "paths": [],
                "contained_in": [demography_page],
                "rights_status": (
                    "cleared_owner_approved_release"
                    if approved
                    else "source_terms_verification_pending_owner_release"
                ),
                "rights_decision": "generated_html_chart_from_validated_outputs_with_claims",
                "license": "CC-BY-SA-4.0 (project documentation); source data terms apply",
                "attribution": "Municipal Development Framework; "
                "ČSÚ – API Mobilita for migration chart data",
                "source_reference": "claim-register.csv; "
                "upstream:demography:domestic_migration.csv; "
                "upstream:demography:domestic_migration_coverage.csv",
                "transformation": "deterministic static HTML/CSS grouped horizontal bars "
                "from the same verified upstream rows as the tables; no JavaScript or "
                "external requests; exact values shown as text; direction labels and "
                "patterns distinguish arrivals and departures without relying on colour",
                "note": "Chart appears only on the demography page; missing comparable "
                "data leaves a short explanation with the tables available.",
            }
        )
    if "data/vekove-slozeni.csv" in base_files and demography_page in page_paths:
        components.append(
            {
                "component_id": "generated-demography-age-composition-chart",
                "category": "figure",
                "paths": [],
                "contained_in": [demography_page],
                "rights_status": default_rights_status,
                "rights_decision": "generated_html_chart_from_validated_outputs_with_claims",
                "license": "CC-BY-SA-4.0 (project documentation); AGPL-3.0-only (rendering software)",
                "attribution": "Municipal Development Framework; podmíněné demografické scénáře",
                "source_reference": "claim-register.csv; data/vekove-slozeni.csv; evidence-public.json",
                "transformation": "deterministic inline SVG line chart with exact HTML table alternative, "
                "progressive selection of available groups/scenarios/years and overlap warning; values from gated findings",
                "note": "The section shows overlapping groups separately and never implies an additive total; static default chart and full tables remain available without JavaScript.",
            }
        )
    fiscal_page = f"{DOMAIN_PAGES['fiscal'][0]}.html"
    if "data/fiskalni-citlivosti.csv" in base_files and fiscal_page in page_paths:
        components.append(
            {
                "component_id": "generated-fiscal-sensitivity-chart",
                "category": "figure",
                "paths": [],
                "contained_in": [fiscal_page],
                "rights_status": default_rights_status,
                "rights_decision": "generated_html_chart_from_validated_outputs_with_claims",
                "license": "CC-BY-SA-4.0 (project documentation); AGPL-3.0-only (rendering software)",
                "attribution": "Municipal Development Framework; podmíněný model sdílených daňových příjmů",
                "source_reference": "claim-register.csv; data/fiskalni-citlivosti.csv; evidence-public.json",
                "transformation": "deterministic static HTML/CSS diverging bar chart with grouped comparison bases, exact HTML table alternative and progressive scenario/variant selection; values from gated findings",
                "note": "The section separates sensitivity effects from the demographic effect versus constant population and never sums variants or different comparison bases.",
            }
        )
    return {
        "version": "1.0.0",
        "inventory_version": "1.0.0",
        "contract_version": PUBLICATION_CONTRACT_VERSION,
        "composition_contract_version": COMPOSITION_CONTRACT_VERSION,
        "municipality": context.municipality,
        "status": _release_state(context),
        "publisher_authorized": approved,
        "inventory_scope": "all distributed files except manifest.json and distribution-inventory.json itself",
        "rights_method": "component-level public-sector information rights assessment; statutory open licences retained with attribution; raw sources excluded",
        "components": components,
        "excluded": excluded,
        "unresolved_components": [],
        "license_obligations": [
            "AGPL-3.0-only: provide corresponding editable JavaScript/CSS source (included in software-source/) and licence text",
            "CC BY-SA 4.0 for project documentation: retain attribution, share alike for adapted documentation",
            "CC BY 4.0 / source-specific terms for spatial and statistical data: retain provider attribution and source links",
            "Official municipal planning documents: derived presentation extracts with source attribution; owner confirms external release wording",
            "Optional separately supplied AI interpretation: clearly labelled, separate from "
            "deterministic analysis, " + (
                "approved by the owner as part of this edition" if approved
                else "pending human approval"
            ),
        ],
        "geospatial_distribution": {
            "authoritative_crs": "EPSG:5514 (preserved in authoritative upstream runs, not redistributed raw)",
            "web_crs": "EPSG:4326 / OGC:CRS84 (verified web GeoJSON inputs)",
            "presentation_only_simplification": "Douglas-Peucker in display coordinates; tolerance 0.6 SVG units",
            "geometry_areas_not_recomputed": True,
        },
        "files": files_inventory,
    }


def _age_composition_provenance_problems(context, site: Path) -> list[str]:
    problems = []
    evidence_path = site / "evidence-public.json"
    sources_path = site / "data" / "sources-public.json"
    register_path = site / "finding-register.csv"
    if not evidence_path.is_file() or not sources_path.is_file():
        return ["age composition provenance inputs are missing"]
    findings = json.loads(evidence_path.read_text(encoding="utf-8")).get("findings") or []
    public_sources = (
        json.loads(sources_path.read_text(encoding="utf-8")).get("sources") or {}
    )
    public_ids = {str(finding.get("id")) for finding in findings}
    age_findings = [
        finding
        for finding in findings
        if str(finding.get("id") or "").startswith("demography:AGE-")
    ]
    if not age_findings:
        return []
    for finding in age_findings:
        fid = str(finding.get("id"))
        source_ids = finding.get("source_ids") or []
        resolved = finding.get("resolved_source_ids") or []
        if not source_ids or not resolved:
            problems.append(f"{fid}: empty source_ids/resolved_source_ids")
        if sorted(set(source_ids)) != sorted(set(resolved)):
            problems.append(f"{fid}: source_ids differ from resolved_source_ids")
        for source_id in source_ids:
            if source_id not in public_sources:
                problems.append(f"{fid}: source_id not in sources-public.json: {source_id}")
        if (
            not finding.get("source_reference")
            or "projection_groups.csv" not in str(finding.get("source_reference"))
        ):
            problems.append(f"{fid}: missing projection_groups.csv source reference")
        rows = finding.get("source_rows") or []
        numbers = finding.get("source_row_numbers") or []
        if not rows or (
            finding.get("source_row_number") is None and not numbers
        ):
            problems.append(f"{fid}: missing source row linkage")
        lineage = []
        for field in (
            "derived_from",
            "input_finding_ids",
            "lineage_finding_ids",
            "component_finding_ids",
        ):
            values = finding.get(field)
            if isinstance(values, list):
                lineage.extend(str(value) for value in values if value)
        for field in ("baseline_finding_id", "current_finding_id"):
            if finding.get(field):
                lineage.append(str(finding[field]))
        if (
            finding.get("kind") == "conditional_age_composition_change"
            or finding.get("derived") is True
        ) and not lineage:
            problems.append(f"{fid}: missing input finding lineage")
        for ref in lineage:
            if ref not in public_ids:
                problems.append(f"{fid}: lineage finding not in public evidence: {ref}")
            elif not ref.startswith("demography:AGE-"):
                problems.append(f"{fid}: lineage finding outside age composition: {ref}")
    if register_path.is_file():
        register = {
            str(row.get("evidence_id")): row for row in _read_csv(register_path)
        }
        for finding in age_findings:
            fid = str(finding.get("id"))
            row = register.get(fid)
            if row is None:
                problems.append(f"{fid}: missing from finding-register.csv")
                continue
            register_sources = [
                item
                for item in str(row.get("source_ids") or "").split(";")
                if item
            ]
            if sorted(set(register_sources)) != sorted(
                set(finding.get("source_ids") or [])
            ):
                problems.append(f"{fid}: register source_ids differ from evidence")
            register_lineage = [
                item
                for item in str(row.get("derived_from") or "").split(";")
                if item
            ]
            evidence_lineage = []
            for field in (
                "derived_from",
                "input_finding_ids",
                "lineage_finding_ids",
                "component_finding_ids",
            ):
                values = finding.get(field)
                if isinstance(values, list):
                    evidence_lineage.extend(str(value) for value in values if value)
            for field in ("baseline_finding_id", "current_finding_id"):
                if finding.get(field):
                    evidence_lineage.append(str(finding[field]))
            if set(register_lineage) != set(evidence_lineage):
                problems.append(f"{fid}: register derived_from differs from evidence")
    else:
        problems.append("finding-register.csv missing")
    return sorted(set(problems))


def _fiscal_sensitivity_provenance_problems(context, site: Path) -> list[str]:
    problems = []
    evidence_path = site / "evidence-public.json"
    sources_path = site / "data" / "sources-public.json"
    csv_path = site / FISCAL_SENSITIVITY_CSV_PATH
    if not evidence_path.is_file() or not sources_path.is_file():
        return ["fiscal sensitivity provenance inputs are missing"]
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    public_findings = evidence.get("findings") or []
    source_payload = json.loads(sources_path.read_text(encoding="utf-8"))
    known_sources = set((source_payload.get("sources") or {}).keys()) | set(
        (source_payload.get("dependency_references") or {}).keys()
    )
    public_ids = {str(finding.get("id")) for finding in public_findings}
    by_id = {str(finding.get("id")): finding for finding in public_findings}
    horizon = _year_from_value(context.effective_horizon)
    sensitivity = [
        finding
        for finding in public_findings
        if finding.get("domain") == "fiscal"
        and finding.get("kind") == "conditional_sensitivity"
    ]
    for finding in sensitivity:
        fid = str(finding.get("id"))
        year = _year_from_value(finding.get("year"))
        if horizon is not None and year != horizon:
            problems.append(f"{fid}: year {year} differs from effective horizon {horizon}")
        if finding.get("unit") != "CZK":
            problems.append(f"{fid}: missing or unexpected unit")
        if finding.get("price_basis") != "constant_real_czk_tax_base_year":
            problems.append(f"{fid}: missing price basis")
        if finding.get("price_base_year") is None:
            problems.append(f"{fid}: missing price base year")
        if not finding.get("comparison_basis"):
            problems.append(f"{fid}: missing comparison basis")
        if not finding.get("sensitivity_group"):
            problems.append(f"{fid}: missing sensitivity group")
        source_ids = finding.get("source_ids") or []
        resolved = finding.get("resolved_source_ids") or []
        if not source_ids or not resolved:
            problems.append(f"{fid}: empty source_ids/resolved_source_ids")
        for source_id in source_ids:
            if source_id not in known_sources:
                problems.append(f"{fid}: source_id not in public source registry: {source_id}")
        if finding.get("aggregation"):
            lineage = finding.get("derived_from") or []
            if not lineage:
                problems.append(f"{fid}: derived sensitivity lacks annual lineage")
            for ref in lineage:
                if str(ref) not in public_ids:
                    problems.append(f"{fid}: annual lineage finding not public: {ref}")
            if not finding.get("aggregation_verified"):
                problems.append(f"{fid}: derived aggregation was not verified")
    problems.extend(fiscal_sensitivity_integrity_problems(public_findings))
    if csv_path.is_file():
        rows = _read_csv(csv_path)
        seen_rows = set()
        for index, row in enumerate(rows, start=2):
            fid = str(row.get("finding_id") or "")
            if not fid:
                continue
            seen_rows.add(fid)
            finding = by_id.get(fid) or context.all_findings.get(fid)
            if finding is None:
                problems.append(f"CSV row {index}: unknown finding_id {fid}")
                continue
            row_last = _year_from_value(row.get("last_year"))
            row_first = _year_from_value(row.get("first_year"))
            if horizon is not None:
                if row_last != horizon:
                    problems.append(f"CSV {fid}: last_year differs from effective horizon")
                if row_first is None or row_first > horizon:
                    problems.append(f"CSV {fid}: first_year beyond/after effective horizon")
            if row.get("unit") != "CZK":
                problems.append(f"CSV {fid}: unexpected unit")
            if str(row.get("price_base_year")) != str(finding.get("price_base_year")):
                problems.append(f"CSV {fid}: price base year differs from finding")
            if row.get("available") == "True":
                for csv_key, finding_key in (
                    ("value_czk", "value"),
                    ("value_lower_czk", "value_lower"),
                    ("value_upper_czk", "value_upper"),
                ):
                    raw = row.get(csv_key)
                    actual = _number(raw) if str(raw or "").strip() else None
                    expected = _number(finding.get(finding_key))
                    if actual is None or expected is None:
                        if actual is not expected:
                            problems.append(
                                f"CSV {fid}: {csv_key} differs from finding (missing value)"
                            )
                    elif not math.isclose(actual, expected, rel_tol=1e-9, abs_tol=1e-4):
                        problems.append(f"CSV {fid}: {csv_key} differs from finding value")
                if finding.get("value") == 0 and str(row.get("value_czk") or "").strip() == "":
                    problems.append(f"CSV {fid}: zero value was published as blank")
            elif row.get("available") == "False":
                if str(row.get("value_czk") or "").strip() != "":
                    problems.append(f"CSV {fid}: unavailable row has a numeric value")
    elif sensitivity:
        problems.append("data/fiskalni-citlivosti.csv missing despite published sensitivities")
    register_path = site / "finding-register.csv"
    if register_path.is_file() and sensitivity:
        register = {
            str(row.get("evidence_id")): row for row in _read_csv(register_path)
        }
        for finding in sensitivity:
            fid = str(finding.get("id"))
            row = register.get(fid)
            if row is None:
                problems.append(f"{fid}: missing from finding-register.csv")
                continue
            register_sources = [
                item
                for item in str(row.get("source_ids") or "").split(";")
                if item
            ]
            if sorted(set(register_sources)) != sorted(
                set(finding.get("source_ids") or [])
            ):
                problems.append(f"{fid}: register source_ids differ from evidence")
    return sorted(set(problems))


def _peer_migration_export_problems(site: Path, context: PublicationContext) -> list[str]:
    problems = []
    data = getattr(context, "peer_migration", None) or {}
    path = site / PEER_MIGRATION_EXPORT
    if not data.get("available"):
        if path.exists():
            problems.append("peer-migration-comparison.csv exists although comparison is unavailable")
        return problems
    if not path.is_file():
        return ["peer-migration-comparison.csv missing although comparison is available"]
    rows = _read_csv(path)
    expected = peer_migration_export_rows(data)
    if len(rows) != len(expected):
        return ["peer-migration-comparison.csv row count differs from shared derived layer"]
    for row, wanted in zip(rows, expected):
        if str(row.get("metric")) != str(wanted.get("metric")):
            problems.append("peer-migration-comparison.csv metric order differs from shared layer")
            break
        for field in ("focus_value", "peer_median"):
            actual_value = row.get(field)
            expected_value = wanted.get(field)
            if expected_value in ("", None):
                if actual_value not in ("", None):
                    problems.append(f"peer-migration-comparison.csv unexpected {field}")
                    break
            else:
                actual_number = _number(actual_value)
                if actual_number is None or not math.isclose(
                    actual_number, float(expected_value), rel_tol=1e-9, abs_tol=1e-5
                ):
                    problems.append(f"peer-migration-comparison.csv {field} mismatch for {wanted.get('metric')}")
                    break
        if str(row.get("included_municipalities")) != str(wanted.get("included_municipalities")):
            problems.append("peer-migration-comparison.csv cohort count mismatch")
            break
    return sorted(set(problems))


# ---------------------------------------------------------------------- build entry point


def _write_text(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(text)


# Reader topics for primary navigation (issue #38): pages stay at their URLs and are
# grouped under a handful of questions a resident recognises.
TOPIC_GROUPS = (
    ("Přehled", ("index", CROSS_PAGE)),
    ("Lidé", ("obyvatelstvo", "sluzby", "dojizdka", "spojeni", "odpady")),
    ("Bydlení", ("bydleni", "potreba-bydleni", "kapacita")),
    ("Peníze obce", ("finance", "rud", "fiskalni-scenare")),
    ("Území", ("uzemi", "uzemni-plany")),
    ("Mapa", (MAP_PAGE,)),
    ("O datech", (METHOD_PAGE,)),
)
SUBPAGE_LABELS = {
    "index": "Shrnutí",
    CROSS_PAGE: "Jak témata souvisejí",
    "obyvatelstvo": "Obyvatelé",
    "sluzby": "Školy, lékaři a lékárny",
    "dojizdka": "Dojížďka",
    "spojeni": "Spojení veřejnou dopravou",
    "odpady": "Odpady",
    "bydleni": "Byty a výstavba",
    "potreba-bydleni": "Možná potřeba bytů",
    "kapacita": "Kapacita rozvojových ploch",
    "finance": "Hospodaření obce",
    "rud": "Podíl na sdílených daních",
    "fiskalni-scenare": "Výhled sdílených daní",
    "uzemi": "Území a parcely",
    "uzemni-plany": "Územní plán a omezení",
    MAP_PAGE: "Mapa",
    METHOD_PAGE: "Zdroje a metodika",
}
PAGE_QUESTIONS = {
    "obyvatelstvo": "Kolik lidí v obci žije a jak se to může změnit?",
    "sluzby": "Jak daleko je do školy, k lékaři a do lékárny?",
    "dojizdka": "Kam lidé dojíždějí do práce a do školy?",
    "spojeni": "Kolik spojů jede z obce autobusem a vlakem?",
    "odpady": "Kolik odpadu obec vyprodukuje a kolik na něj doplácí?",
    "finance": "Jak obec hospodaří?",
    "rud": "Jaký podíl ze sdílených daní obci patří?",
    "fiskalni-scenare": "Co by změna počtu obyvatel znamenala pro příjmy obce?",
    "bydleni": "Kolik je v obci bytů a kolik se jich staví?",
    "potreba-bydleni": "Kolik bytů může obec potřebovat?",
    "uzemi": "Jak je území obce členěno a co je na něm postaveno?",
    "uzemni-plany": "Co připouští územní plán a jaká omezení v území platí?",
    "kapacita": "Kolik bytů by se mohlo vejít na rozvojové plochy?",
    CROSS_PAGE: "Jak spolu témata souvisejí?",
    MAP_PAGE: "Kde se v obci co nachází?",
    METHOD_PAGE: "Odkud data pocházejí a jak jsme počítali?",
}


def _page_nav(context):
    return [(slug, None, label, False) for slug, label in context.page_specs]


def _topic_groups(context):
    """Topic groups with the pages actually published, in navigation order."""
    available = [slug for slug, _label in context.page_specs]
    labels = dict(context.page_specs)
    grouped = []
    placed = set()
    for topic, slugs in TOPIC_GROUPS:
        pages = [slug for slug in slugs if slug in available]
        placed.update(pages)
        if pages:
            grouped.append([topic, pages])
    for slug in available:
        if slug not in placed:
            grouped.insert(-1, [labels[slug], [slug]])
    return grouped


def _topic_navigation_html(context, current):
    labels = dict(context.page_specs)
    topics = []
    subnav = ""
    for topic, pages in _topic_groups(context):
        if current in pages:
            state = ' aria-current="page"' if pages[0] == current else ' aria-current="true"'
        else:
            state = ""
        topics.append(f'<li><a href="{pages[0]}.html"{state}>{html.escape(topic)}</a></li>')
        if current in pages and len(pages) > 1:
            items = "".join(
                f'<li><a href="{slug}.html"'
                + (' aria-current="page"' if slug == current else "")
                + f">{html.escape(SUBPAGE_LABELS.get(slug, labels[slug]))}</a></li>"
                for slug in pages
            )
            subnav = (
                f'<nav class="subnav" aria-label="Stránky v tématu {html.escape(topic)}">'
                f"<ol>{items}</ol></nav>"
            )
    return (
        '<nav class="sections topic-nav" aria-label="Témata"><ol>'
        + "".join(topics)
        + "</ol></nav>"
        + subnav
    )


def _page_heading(context, slug, body):
    """Replace the domain H1 with the page's reader question and a topic eyebrow."""
    question = PAGE_QUESTIONS.get(slug)
    match = re.search(r"<h1>(.*?)</h1>", body, flags=re.DOTALL)
    if not question or not match:
        return body
    topic = next((name for name, pages in _topic_groups(context) if slug in pages), "")
    label = SUBPAGE_LABELS.get(slug, re.sub(r"<[^>]+>", "", match.group(1)))
    eyebrow = html.escape(f"{topic} · {label}" if topic and topic != label else label)
    heading = f'<p class="page-eyebrow">{eyebrow}</p><h1>{html.escape(question)}</h1>'
    return body[: match.start()] + heading + body[match.end() :]


def _page_contents(body, *, compact=False):
    """Add stable section fragments and a keyboard-accessible contents list."""
    ids = set(re.findall(r' id="([^"]+)"', body))
    entries = []
    topics = []
    pattern = re.compile(
        r'(?P<section><section class="finding"(?: id="(?P<anchor>[^"]+)")?>)?'
        r'<h2>(?P<title>[^<]+)</h2>'
    )

    def add_entry(match):
        title = match["title"]
        anchor = match["anchor"]
        section = match["section"]
        if not anchor:
            ascii_title = normalize("NFKD", html.unescape(title)).encode("ascii", "ignore").decode()
            stem = "kapitola-" + re.sub(r"[^a-z0-9]+", "-", ascii_title.lower()).strip("-")
            anchor = stem
            index = 2
            while anchor in ids:
                anchor = f"{stem}-{index}"
                index += 1
            ids.add(anchor)
        labels = {
            "vyhled-obyvatele": "Obyvatelé",
            "vyhled-stehovani": "Stěhování",
            "vyhled-bydleni": "Bydlení a výstavba",
            "vyhled-finance": "Příjmy města",
        }
        if anchor in labels:
            topics.append(f'<li><a href="#{anchor}">{labels[anchor]}</a></li>')
        entries.append(f'<li><a href="#{anchor}">{title}</a></li>')
        if match["anchor"]:
            return match[0]
        if section:
            return f'{section[:-1]} id="{anchor}"><h2>{title}</h2>'
        return f'<h2 id="{anchor}">{title}</h2>'

    updated = pattern.sub(add_entry, body)
    if not entries:
        return body
    quick = compact and topics
    if not quick and len(entries) <= 3:
        # Short pages need no table of contents; the anchors stay for links.
        return updated
    layout = "page-contents compact-contents" if quick else "page-contents"
    label = "Témata výhledu" if quick else "Na této stránce"
    contents = (
        f'<nav id="obsah-stranky" class="{layout}" aria-label="{label}">'
        f'<p><strong>{label}</strong></p><ol>' + "".join(topics if quick else entries) + "</ol></nav>"
    )
    _, closing, rest = updated.partition("</h1>")
    if not closing:
        return contents + updated
    intro = updated[:len(updated) - len(rest)]
    if rest.startswith('<p class="lead">'):
        lead, closing, rest = rest.partition("</p>")
        intro += lead + closing
    if rest.startswith('<div class="page-intro'):
        block, closing, rest = rest.partition("</div>")
        intro += block + closing
    return intro + contents + rest


PLAIN_INTROS = {
    "obyvatelstvo": (
        "Kolik lidí v obci žije, kolik se jich rodí a umírá a jak se lidé stěhují? "
        "Stránka ukazuje minulý vývoj a několik <a class=\"term\" href=\"zdroje-metodika-a-omezeni.html#pojem-podmineny-scenar\">podmíněných scénářů</a>. "
        "Scénář není předpověď: ukazuje, co by se stalo za určitých předpokladů o stěhování, narozených dětech a délce života."
    ),
    "finance": (
        "Kolik peněz obec přijala a vydala, z čeho je platí a kolik dluží? "
        "Údaje jsou za skutečné rozpočtové roky v běžných cenách. Srovnání s podobně velkými obcemi je jen orientační – ukazuje, jak si obec stojí, ne kdo je lepší."
    ),
    "rud": (
        "Jak velký podíl ze sdílených daní obci patří podle zákona? "
        "Zákonný podíl je vypočtený z ověřených pravidel. <a class=\"term\" href=\"zdroje-metodika-a-omezeni.html#pojem-rud-rozdil\">Modelový výnos</a> je jen podmíněný odhad, ne slib, že obec přesně tolik peněz dostane."
    ),
    "fiskalni-scenare": (
        "Co by pro příjmy obce znamenalo, kdyby se počet obyvatel změnil? "
        "Porovnáváme scénář s variantou, kde počet obyvatel zůstává stejný. Nejde o celý rozpočet obce ani o předpověď – sledujeme jen sdílené daňové příjmy podle použitých pravidel."
    ),
    "bydleni": (
        "Kolik je v obci bytů, kolik se jich staví a z jaké doby pocházejí domy? "
        "Údaje ze sčítání 2021 popisují stav k 26. 3. 2021, roční výstavba je tok v kalendářním roce. "
        "Neobydlený byt ještě neznamená, že je volný k nastěhování."
    ),
    "potreba-bydleni": (
        "Kolik bytů by obec mohla potřebovat, kdyby se domácnosti zmenšovaly nebo rostly? "
        "Domácnost není totéž co byt a byt není totéž co člověk. Výsledky jsou podmíněné odhady podle zvolených předpokladů – nejsou to tržní poptávka ani návrh, kolik se má postavit."
    ),
    "uzemi": (
        "Jak je území obce členěno, jaké pozemky a budovy v něm evidujeme? "
        "Registrované kategorie pozemků jsou úřední evidence, ne skutečné využití půdy v terénu. Registrované byty nejsou totéž co obydlené byty nebo počet obyvatel."
    ),
    "uzemni-plany": (
        "Co připouští územní plán a jaká omezení v území platí? "
        "Do budoucí kapacity vstupují jen účinné ověřené plochy – návrhy a překonané dokumenty se nepoužívají. Plocha označená jako rozvojová ještě neznamená, že na ní lze hned stavět."
    ),
    "kapacita": (
        "Kolik bytů by se teoreticky mohlo vejít na vytipované plochy? "
        "Výsledek je podmíněný: závisí na hustotě zástavby, podílu bydlení, omezeních a tempu výstavby. "
        "Čísla jsou <a class=\"term\" href=\"zdroje-metodika-a-omezeni.html#pojem-meze\">meze a odhady</a>, ne hotový plán ani zaručená výstavba."
    ),
    "souvislosti": (
        "Jak spolu souvisí obyvatelé, bydlení, rozpočet a rozvojové plochy? "
        "Stejný scénář znamená stejné předpoklady o vývoji populace. Souvislost ale neznamená příčinu a podmíněný požadavek na bydlení není poptávka na trhu."
    ),
    "mapy": (
        "Kde se území, plochy a omezení v obci nacházejí? "
        "Mapy ukazují zjednodušené ověřené vrstvy pro přehled. Nejsou právním výstupem pro stavební povolení ani rozhodnutím úřadu."
    ),
    "zdroje-metodika-a-omezeni": (
        "Odkud data pocházejí, co znamenají odborné pojmy a co tento web neříká? "
        "Tato stránka je určená pro hlubší ověření. Jednotlivé pojmy najdete ve slovníku a u každého čísla je uvedeno, odkud pochází."
    ),
}


def _plain_intro_text(slug):
    """The plain answer without its opening question, which is now the page H1."""
    text = PLAIN_INTROS.get(slug) or ""
    if slug in PAGE_QUESTIONS and "? " in text and "<" not in text.split("? ", 1)[0]:
        text = text.split("? ", 1)[1]
    return text


def _plain_intro_aside(slug, scope_html=""):
    text = _plain_intro_text(slug)
    if not text:
        return ""
    return (
        '<div class="page-intro plain-intro">'
        f'<p class="page-answer">{text}</p>'
        + scope_html
        + '<p class="plain-intro-more"><a href="zdroje-metodika-a-omezeni.html#slovnik">'
        "Co znamenají odborné pojmy? Otevřít slovník</a></p></div>"
    )


def _with_plain_intro(body, slug, *, after_marker=None):
    """One short intro under the H1: plain answer, data scope and glossary link.

    The domain lead and the separate scope note are merged into it, so a reader meets
    one block before the numbers instead of three.
    """
    if not _plain_intro_text(slug):
        return body
    scope_html = ""
    scope = re.search(r'<p class="scope-note">.*?</p>', body, flags=re.DOTALL)
    if scope:
        scope_html = scope.group(0)
        body = body[: scope.start()] + body[scope.end() :]
    aside = _plain_intro_aside(slug, scope_html)
    if after_marker and after_marker in body:
        return body.replace(after_marker, after_marker + aside, 1)
    match = re.search(r'<p class="lead">.*?</p>', body, flags=re.DOTALL)
    if match:
        return body[: match.start()] + aside + body[match.end() :]
    closing = body.find("</h1>")
    if closing >= 0:
        return body[: closing + 5] + aside + body[closing + 5 :]
    return aside + body


def _build_page_html(context, slug, title, body, scripts=()):
    nav = _page_nav(context)
    if slug == MAP_PAGE:
        prepared = _with_plain_intro(body, slug, after_marker="<!--geo-map-after-->")
    else:
        prepared = _with_plain_intro(body, slug)
        prepared = _page_contents(prepared, compact=slug == "index")
    prepared = _page_heading(context, slug, prepared)
    prepared = _reader_cleanup(context, prepared)
    return page(
        nav,
        slug,
        title,
        prepared,
        "Čísla pocházejí z ověřených dat a výpočtů. Scénáře ukazují možné varianty, ne předpověď.",
        tuple(scripts),
        publication_title=f"{context.town} v datech",
        subtitle="Přehled ověřených dat a výhledu obce",
        edition_label=None,
        municipality=context.town,
        method_label="zdroje, metodika a omezení",
        body_class="composition-publication",
        print_link=False,
        compact_navigation=False,
        footer_note=_release_footer_note(context),
        navigation_html=_topic_navigation_html(context, slug),
        body_end_html=publication_analytics.body_html(getattr(context, "analytics", None)),
    )


ASSET_REFERENCE_PATTERN = re.compile(
    r'(<link rel="stylesheet" href="|<script src=")([^"?#:]+\.(?:css|js))(")'
)


def _versioned_asset_references(out: Path, page_html: str) -> str:
    """Append a content fingerprint to local stylesheet and script URLs.

    Static hosts cache assets by URL; without a version a browser can pair a
    new page with an outdated stylesheet or script after the site is updated.
    """

    def replace(match):
        path = out / match.group(2)
        if not path.is_file():
            return match.group(0)
        version = sha256(path)[:12]
        return f"{match.group(1)}{match.group(2)}?v={version}{match.group(3)}"

    return ASSET_REFERENCE_PATTERN.sub(replace, page_html)


def _copy_age_assets(out: Path):
    assets = resource_files("municipal_framework").joinpath("assets")
    for name, target in (
        ("age-composition.js", "assets/age-composition.js"),
        ("age-composition.js", "software-source/age-composition.js"),
        ("fiscal-sensitivity.js", "assets/fiscal-sensitivity.js"),
        ("fiscal-sensitivity.js", "software-source/fiscal-sensitivity.js"),
        ("functional-expenditure.js", "assets/functional-expenditure.js"),
        ("functional-expenditure.js", "software-source/functional-expenditure.js"),
        ("housing-profiles.js", "assets/housing-profiles.js"),
        ("housing-profiles.js", "software-source/housing-profiles.js"),
        ("capacity-areas.js", "assets/capacity-areas.js"),
        ("capacity-areas.js", "software-source/capacity-areas.js"),
    ):
        path = out / target
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(assets.joinpath(name).read_bytes())


def _copy_notices(out: Path):
    try:
        metadata = distribution("municipal-development-framework")
        target = next(
            (member for member in metadata.files or () if member.name == "THIRD-PARTY-NOTICES.md"),
            None,
        )
        if target is not None:
            copyfile(metadata.locate_file(target), out / "THIRD-PARTY-NOTICES.md")
    except Exception:
        pass


def _make_data_files(context, out: Path):
    datasets = {}
    for slug, mapping in context.page_datasets.items():
        for name, dataset in mapping.items():
            datasets[name] = dataset
    if datasets:
        write_data(out, datasets)
    if context.page_profiles:
        profiles = {}
        for mapping in context.page_profiles.values():
            profiles.update(mapping)
        write_data(out, {"profiles": profiles})
    map_data = context.map_data or {}
    if map_data.get("available"):
        write_data(out, {"geoMap": map_data})


def _write_exports(context, out: Path):
    for rel, spec in _public_data_exports(context).items():
        if spec[0] == "__bytes__":
            path = out / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(spec[1])
        else:
            fieldnames, rows = spec
            _write_csv_file(out / rel, fieldnames, rows)
    _write_json_file(out / "evidence-public.json", _public_evidence_payload(context))
    _write_json_file(out / "data" / "sources-public.json", _public_sources_payload(context))
    claims = context.claims()
    claim_fields = [
        "claim_id",
        "page",
        "section",
        "kind",
        "label",
        "value",
        "unit",
        "status",
        "evidence_ids",
        "source_reference",
        "note",
    ]
    _write_csv_file(out / "claim-register.csv", claim_fields, claims)
    finding_fields = [
        "evidence_id",
        "domain",
        "kind",
        "original_status",
        "consumption_status",
        "usable",
        "disposition",
        "public_location",
        "exclusion_reason",
        "source_ids",
        "derived_from",
    ]
    _write_csv_file(out / "finding-register.csv", finding_fields, _finding_register_rows(context))


def _reader_text_problems(context, out: Path) -> list[str]:
    problems = []
    for slug, _label in context.page_specs:
        path = out / f"{slug}.html"
        if not path.is_file():
            continue
        problems.extend(
            page_readability_problems(
                path.name,
                path.read_text(encoding="utf-8"),
                method_page=slug == METHOD_PAGE,
            )
        )
    return problems


def _publication_checks(context, out: Path, forbidden_paths, map_data):
    checks = []

    def add(check_id, problems, detail=""):
        problems = list(problems or [])
        checks.append(
            {
                "check_id": check_id,
                "status": "passed" if not problems else "failed",
                "problems": problems[:50],
                "problem_count": len(problems),
                "detail": detail,
            }
        )
        if problems:
            raise ValueError(f"Publication verification failed ({check_id}): {problems[0]}")

    add(
        "composition_input_verified",
        [],
        "checkpoint, analytical fingerprint, inventory and contract 2.1.0 verified",
    )
    unverified = [domain for domain in context.domains if not context.upstream_available(domain)]
    add(
        "upstream_dependency_verification",
        [],
        f"verified upstream runs: {len(context.domains) - len(unverified)}; "
        f"summary-only fallback domains: {unverified}",
    )
    add(
        "numerical_claims_consistent",
        _claim_problems(context, out),
        f"{len(context.claims())} claims checked against validated findings and registers",
    )
    add(
        "reader_text_editorial",
        _reader_text_problems(context, out),
        "reader pages show no internal identifiers or working terms, no repeated general "
        "statements, at most one caveat box per section and rounded numbers in prose "
        "(exact values remain in tables, tooltips, CSV and registers)",
    )
    add(
        "age_composition_provenance",
        _age_composition_provenance_problems(context, out),
        "age composition findings resolve verified demography source records, rows, "
        "input findings and register references",
    )
    add(
        "fiscal_sensitivity_provenance",
        _fiscal_sensitivity_provenance_problems(context, out),
        "fiscal sensitivity findings preserve comparison basis, unit, price basis, "
        "effective horizon, CSV values, annual aggregation and source lineage",
    )
    add(
        "unavailable_value_leakage",
        _evidence_public_problems(out, context) + _hidden_unavailable_leak_problems(out, context),
        "unusable/rejected findings excluded; withheld comparisons not published; unavailable values blank/not zero",
    )
    add(
        "effective_horizon_scope",
        _effective_horizon_scope_problems(out, context),
        f"annual scenario datasets, downloads and evidence clipped to effective horizon {context.effective_horizon}",
    )
    add(
        "peer_migration_comparison_consistent",
        _peer_migration_export_problems(out, context),
        "three-year peer migration comparison uses one shared layer for web and CSV export",
    )
    add(
        "geospatial_assets_valid",
        _map_data_problems(out, context),
        f"verified presentation layers: {len(map_data.get('layers') or [])}; CRS and simplification documented",
    )
    add(
        "links_and_assets",
        _html_link_problems(out, publication_analytics.external_urls(context.analytics)),
        "local links, anchors and offline asset references checked; external scripts only "
        "from the declared analytics configuration",
    )
    add(
        "private_metadata_isolation",
        _forbidden_path_problems(out, forbidden_paths),
        "no invocation paths or private execution metadata in distributed files",
    )
    add(
        "analytical_inputs_unchanged",
        [],
        "published site was written outside the authoritative composition run and did not modify its files",
    )
    return checks


def publish_composition(
    run: Path, out: Path, interpretation=None, ai_tools=(), *, release_record=None,
    analytics=None,
) -> dict:
    """Build a local website and optionally include verified owner release details."""
    run = Path(run)
    out = Path(out)
    composition = verify_composition_run(run)
    if interpretation is not None:
        interpretation = Path(interpretation)
        if not interpretation.is_file():
            raise ValueError("Separate AI interpretation file is missing")
        if not ai_tools:
            raise ValueError("Supply at least one --ai-tool with --interpretation")
        if interpretation.resolve().is_relative_to(run.resolve()):
            raise ValueError(
                "AI interpretation must be supplied separately from the composition run"
            )
    if out.resolve().is_relative_to(run.resolve()):
        raise ValueError("Choose a separate, empty publication directory outside the run")
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise ValueError("Choose a separate, empty publication directory outside the run")
    upstream = load_upstream_runs(composition)
    context = PublicationContext(composition, upstream, interpretation, ai_tools)
    if not context.domains:
        raise ValueError("The composition contains no domain that has a page on the website")
    context.analytics = publication_analytics.load(analytics) if analytics is not None else None
    context.build_digest = publication_release.build_digest(
        contract_version=PUBLICATION_CONTRACT_VERSION,
        analysis_fingerprint=composition["digest"],
        verified_domains=[domain for domain, item in upstream.items() if item is not None],
        interpretation_sha256=(
            hashlib.sha256(context.interpretation_text.encode("utf-8")).hexdigest()
            if context.interpretation_text is not None
            else None
        ),
        ai_tools=context.ai_tools,
        analytics_sha256=publication_analytics.digest(context.analytics),
    )
    if release_record is not None:
        context.release = publication_release.load_release_record(
            release_record, context.build_digest
        )
    if context.ai_tools and interpretation is None:
        # Tools may be supplied only with a separate interpretation; tolerate empty list otherwise.
        pass
    context.map_data = build_map_presentation(context)
    context.scenario_series = _scenario_series(context)
    context.peer_migration = peer_migration_comparison(context)
    pages = {}
    builders = {
        "index": build_index_page,
        "demography": build_demography_page,
        "finance": build_finance_page,
        "rud": build_rud_page,
        "fiscal": build_fiscal_page,
        "housing": build_housing_page,
        "housing-demand": build_housing_demand_page,
        "spatial": build_spatial_page,
        "spatial-planning": build_spatial_planning_page,
        "spatial-capacity": build_spatial_capacity_page,
        "services": build_services_page,
        "commuting": build_commuting_page,
        "transport": build_transport_page,
        "waste": build_waste_page,
        CROSS_PAGE: build_cross_domain_page,
        MAP_PAGE: build_maps_page,
        METHOD_PAGE: build_method_page,
    }
    domain_by_slug = {slug: domain for domain, (slug, _label) in DOMAIN_PAGES.items()}
    for slug, label in context.page_specs:
        builder = builders.get(slug) or builders.get(domain_by_slug.get(slug))
        if builder is None:
            continue
        result = builder(context)
        pages[slug] = result
    context.flush_deferred_claims()
    # write output only after all analytical verification and page data are ready
    out.mkdir(parents=True, exist_ok=True)
    copy_publication_assets(out)
    _copy_age_assets(out)
    _copy_notices(out)
    _make_data_files(context, out)
    _write_exports(context, out)
    for slug, result in pages.items():
        datasets = context.page_datasets.get(slug, {})
        scripts = tuple(f"assets/data/{name}.js" for name in sorted(datasets))
        if context.page_profiles.get(slug):
            scripts = scripts + ("assets/data/profiles.js",)
        if slug == MAP_PAGE and (context.map_data or {}).get("available"):
            scripts = scripts + ("assets/data/geoMap.js",)
        if scripts:
            scripts = scripts + ("assets/lvd.js",)
        if slug == DOMAIN_PAGES["demography"][0] and "vekove_slozeni" in datasets:
            scripts = scripts + ("assets/age-composition.js",)
        if slug == DOMAIN_PAGES["fiscal"][0] and "fiskalni_citlivosti" in datasets:
            scripts = scripts + ("assets/fiscal-sensitivity.js",)
        if slug == DOMAIN_PAGES["finance"][0] and getattr(
            context, "functional_expenditure_script", False
        ):
            scripts = scripts + ("assets/functional-expenditure.js",)
        if slug == DOMAIN_PAGES["housing-demand"][0] and getattr(
            context, "housing_profile_script", False
        ):
            scripts = scripts + ("assets/housing-profiles.js",)
        if slug == DOMAIN_PAGES["spatial-capacity"][0] and getattr(
            context, "capacity_area_script", False
        ):
            scripts = scripts + ("assets/capacity-areas.js",)
        title = f"{context.town} · {result.get('title') or slug}"
        _write_text(
            out / f"{slug}.html",
            _versioned_asset_references(
                out, _build_page_html(context, slug, title, result["body"], scripts)
            ),
        )
    if context.interpretation_text is not None:
        _write_text(out / "interpretation.md", context.interpretation_text)
    # provisional attribution (without inventory file); final inventory adds all files
    provisional_inventory = _build_distribution_inventory(
        context,
        out,
        {
            path.relative_to(out).as_posix(): sha256(path)
            for path in sorted(out.rglob("*"))
            if path.is_file()
        },
    )
    _write_text(out / "ATTRIBUTION.md", _attribution_markdown(context, provisional_inventory))
    # validate all checks except final inventory completeness; then write validation report
    forbidden_paths = [
        str(composition["run_dir"].resolve()),
        str(composition["result_dir"].resolve()),
    ] + [str(item["run_dir"].resolve()) for item in upstream.values() if item]
    # Write a provisional inventory so links to distribution-inventory.json resolve
    # during link validation; the final inventory is written after validation.
    _write_json_file(out / "distribution-inventory.json", provisional_inventory)
    _write_json_file(
        out / "publication-validation.json",
        {
            "status": "pending_final_validation",
            "release_state": _release_state(context),
            "publisher_authorized": bool(context.release),
        },
    )
    checks = _publication_checks(context, out, forbidden_paths, context.map_data)
    validation_payload = {
        "status": "passed",
        "publication_contract_version": PUBLICATION_CONTRACT_VERSION,
        "composition_contract_version": COMPOSITION_CONTRACT_VERSION,
        "analytical_fingerprint": composition["digest"],
        "checks": checks,
        "claim_count": len(context.claims()),
        "usable_evidence_count": len(context.usable_findings),
        "total_composition_findings": len(context.findings),
        "excluded_unusable_findings": len(context.findings) - len(context.usable_findings),
        "geospatial_presentation": {
            "layers": len(context.map_data.get("layers") or []),
            "available": bool(context.map_data.get("available")),
            "presentation_only": (context.map_data.get("documented") or {}),
        },
        "release_state": _release_state(context),
        "publisher_authorized": bool(context.release),
    }
    _write_json_file(out / "publication-validation.json", validation_payload)
    # final distribution inventory includes validation report and attribution
    all_base = {
        path.relative_to(out).as_posix(): sha256(path)
        for path in sorted(out.rglob("*"))
        if path.is_file() and path.name not in {"manifest.json", "distribution-inventory.json"}
    }
    inventory = _build_distribution_inventory(context, out, all_base)
    _write_json_file(out / "distribution-inventory.json", inventory)
    # verify final inventory completeness before manifest
    inventory_check = {
        "expected": set(all_base) | {"distribution-inventory.json"},
        "actual": {path.relative_to(out).as_posix() for path in out.rglob("*") if path.is_file()},
    }
    if not (inventory_check["expected"] <= inventory_check["actual"]):
        raise ValueError("Distribution inventory is incomplete")
    excluded_requested = sorted(
        set(composition["manifest"].get("request", {}).get("requested_domains") or [])
        - set(context.domains)
    )
    not_requested = sorted(
        set(DOMAIN_ORDER)
        - set(composition["manifest"].get("request", {}).get("requested_domains") or [])
    )
    included_findings = len(context.usable_findings)
    register = _finding_register_rows(context)
    dispositions = Counter(row["disposition"] for row in register)
    manifest_meta = {
        "publication_contract_version": PUBLICATION_CONTRACT_VERSION,
        "composition_contract_version": COMPOSITION_CONTRACT_VERSION,
        "publication_contract": {
            "version": PUBLICATION_CONTRACT_VERSION,
            "composition_boundary_contract_version": COMPOSITION_CONTRACT_VERSION,
        },
        "municipality": context.municipality,
        "published_scope": {
            "domains": list(context.domains),
            "included_domains": list(context.domains),
            "requested_domains": list(
                composition["manifest"].get("request", {}).get("requested_domains") or []
            ),
            "required_domains": list(
                composition["manifest"].get("request", {}).get("required_domains") or []
            ),
            "excluded_requested_domains": excluded_requested,
            "not_requested_domains": not_requested,
            "effective_horizon": context.effective_horizon,
            "first_year": composition["manifest"].get("request", {}).get("first_year"),
            "through_year": composition["manifest"].get("request", {}).get("through_year"),
            "pages": [f"{slug}.html" for slug, _label in context.page_specs],
            "upstream_verified_domains": sorted(
                domain for domain in context.domains if context.upstream_available(domain)
            ),
            "upstream_summary_only_domains": sorted(
                domain for domain in context.domains if not context.upstream_available(domain)
            ),
            "map_layers": [
                {
                    "id": layer.get("id"),
                    "domain": layer.get("domain"),
                    "feature_count": layer.get("feature_count"),
                }
                for layer in context.map_data.get("layers") or []
            ],
            "maps_available": bool(context.map_data.get("available")),
        },
        "effective_horizon": context.effective_horizon,
        "analysis_fingerprint": composition["digest"],
        "input_analytical_fingerprint": composition["digest"],
        "input_analytical_fingerprints": {
            "composition": composition["digest"],
            **{
                kind: (value or {}).get("analytical_fingerprint")
                for kind, value in sorted(composition["manifest"].get("domains", {}).items())
            },
        },
        "analysis_outputs": composition["analytical_files"],
        "input_analytical_files": composition["analytical_files"],
        "domain_fingerprints": {
            kind: (value or {}).get("analytical_fingerprint")
            for kind, value in sorted(composition["manifest"].get("domains", {}).items())
        },
        "upstream_analytical_fingerprints": {
            kind: (value or {}).get("analytical_fingerprint")
            for kind, value in sorted(composition["manifest"].get("domains", {}).items())
        },
        "upstream_dependency_identities": {
            domain: {
                "verified": context.upstream_available(domain),
                "analytical_fingerprint": (
                    composition["manifest"].get("domains", {}).get(domain, {}) or {}
                ).get("analytical_fingerprint"),
                "contract_version": (
                    composition["manifest"].get("domains", {}).get(domain, {}) or {}
                ).get("contract_version"),
            }
            for domain in context.domains
        },
        "included_domains": list(context.domains),
        "excluded_domains": excluded_requested,
        "not_requested_domains": not_requested,
        "included_findings": included_findings,
        "excluded_findings": len(context.findings) - included_findings,
        "finding_dispositions": dict(sorted(dispositions.items())),
        "finding_register": "finding-register.csv",
        "claim_register": "claim-register.csv",
        "claim_count": len(context.claims()),
        "interpretation_sha256": (
            sha256(out / "interpretation.md") if context.interpretation_text is not None else None
        ),
        "interpretation_hash": (
            sha256(out / "interpretation.md") if context.interpretation_text is not None else None
        ),
        "interpretation_included": context.interpretation_text is not None,
        "ai_tools": list(context.ai_tools),
        "ai_disclosure": {
            "deterministic_calculation": True,
            "separate_optional_interpretation": context.interpretation_text is not None,
            "human_approval": (
                f"approved:{context.release['approved_on']}" if context.release else "pending"
            ),
        },
        "rights": {
            "status": (
                "component_inventory_approved_by_owner"
                if context.release
                else "component_inventory_complete"
            ),
            "distribution_inventory": "distribution-inventory.json",
            "unresolved_components": [],
            "excluded_components": [item["component"] for item in inventory["excluded"]],
            "basis": inventory["rights_method"],
        },
        "rights_status": (
            "component_inventory_approved_by_owner"
            if context.release
            else "component_inventory_complete"
        ),
        "validation": {
            "status": "passed",
            "report": "publication-validation.json",
            "sha256": sha256(out / "publication-validation.json"),
            "checks": [check["check_id"] for check in checks],
        },
        "validation_status": "passed",
        "distribution_inventory": "distribution-inventory.json",
        "distribution_inventory_sha256": sha256(out / "distribution-inventory.json"),
        "validation_report": "publication-validation.json",
        "geospatial_contracts": {
            domain: {
                "contract_version": artifact.get("contract_version"),
                "analytical_contract_version": artifact.get("analytical_contract_version"),
                "crs": artifact.get("crs"),
                "layers": artifact.get("layers"),
                "datasets": artifact.get("datasets"),
                "source_reference_dates": artifact.get("source_reference_dates"),
                "snapshot_or_as_of": artifact.get("snapshot_or_as_of"),
                "upstream_geospatial_validity_status": artifact.get(
                    "upstream_geospatial_validity_status"
                ),
                "composition_usability_status": artifact.get("composition_usability_status"),
                "consumable_as_metric": artifact.get("consumable_as_metric"),
                "usability_metadata": artifact.get("usability_metadata"),
                "forbidden_interpretations": artifact.get("forbidden_interpretations"),
            }
            for domain, artifact in sorted(context.geospatial_artifacts.items())
        },
        "map_presentation": {
            "available": bool(context.map_data.get("available")),
            "documented": context.map_data.get("documented") or {},
            "limitations": context.map_data.get("limitations") or [],
            "skipped_layers": context.map_data.get("skipped") or [],
        },
        "release_state": _release_state(context),
        "build_digest": context.build_digest,
        "release": context.release,
        "analytics": context.analytics,
        "source_repository": _repository_url(context),
        "published_pages": [f"{slug}.html" for slug, _label in context.page_specs],
        "outputs_sha256": {
            path.relative_to(out).as_posix(): sha256(path)
            for path in sorted(out.rglob("*"))
            if path.is_file() and path.name != "manifest.json"
        },
        "web_publication": (
            "owner_approved_public_edition" if context.release else "generated_local_website"
        ),
        "external_publication": False,
        "source_registry": "data/sources-public.json",
        "assumption_and_limitation_notes": list(composition["manifest"].get("limitations") or []),
        "unavailable_areas": context.unavailable_areas,
        "ai_interpretation_note": (
            "Samostatná interpretace je oddělený text; deterministické výpočty nejsou jejím výsledkem."
            if context.interpretation_text is not None
            else "Samostatná interpretace s využitím AI nebyla dodána."
        ),
    }
    # final manifest uses existing review_manifest inventory convention
    from municipal_framework.publication import review_manifest

    manifest = review_manifest(
        out,
        status=_release_state(context),
        publisher_authorized=bool(context.release),
        **manifest_meta,
    )
    problems = verify_composition_publication(out, context, forbidden_paths)
    if problems:
        raise ValueError(f"Publication verification failed: {problems[0]}")
    return manifest
