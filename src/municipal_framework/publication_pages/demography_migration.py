"""Domestic migration of a composed website: its section and the claims of its files."""

from __future__ import annotations

from municipal_framework.migration_evidence import (
    coverage_finding_id,
    finding_is_usable,
    flow_finding_id,
    verify_migration_aggregate,
)
from municipal_framework.migration_publication import (
    MIGRATION_SECTION,
    migration_claim,
    migration_section,
)
from municipal_framework.page_templates import part
from municipal_framework.publication_common import METHOD_PAGE, demography_migration_data
from municipal_framework.publication_pages.international_migration import (
    CSV_PATH as INTERNATIONAL_CSV,
)
from municipal_framework.status_rules import Value

UPSTREAM_UNAVAILABLE = (
    "Upstream demografický běh není v této publikaci k dispozici, proto nelze "
    "zobrazit vnitrostátní stěhování mezi obcemi. Ostatní demografické údaje "
    "zůstávají dostupné."
)
NO_CONFIRMED_YEARS = (
    "Pro zvolený rozsah publikace neobsahuje ověřený demografický běh žádné "
    "potvrzené roky vnitrostátního stěhování. Tabulky ani graf nejsou zobrazeny."
)
FLOW_FILE = (
    "domestic_migration.csv",
    "Soubor data/domestic-migration.csv – roční řádky vnitrostátního stěhování "
    "v rozsahu publikace",
    "Roční řádky obec původu–obec cíle s počtem, stavem a odkazem na zdroj, "
    "oříznuté na rozsah publikace. Chybějící řádky se nedoplňují nulou; zdrojové "
    "API odpovědi se nedistribuují.",
)
COVERAGE_FILE = (
    "domestic_migration_coverage.csv",
    "Soubor data/domestic-migration-coverage.csv – přehled pokrytí po roce a směru "
    "v rozsahu publikace",
    "Stavy observed, observed_zero, unavailable, partial, suppressed a rejected po "
    "roce a směru včetně ověřených součtů a zdrojových odkazů, oříznuté na rozsah "
    "publikace.",
)


def migration_components(approved):
    """Rights and origin of the public migration files: ``(name, files, description)``."""
    shared = {
        "rights_status": "cleared_owner_approved_release" if approved
        else "source_terms_verification_pending_owner_release",
        "source_reference": "upstream:demography:sources.json; claim-register.csv",
    }
    yield "demography-migration-extracts", [
        "data/domestic-migration.csv", "data/domestic-migration-coverage.csv",
    ], shared | {
        "rights_decision": "derived_factual_extract_from_csu_public_api_with_attribution",
        "license": "ČSÚ Mobilita public API data – source terms apply; attribution required",
        "attribution": "Český statistický úřad – API Mobilita (DojizdkovyProud, "
        "matice migrace, ukazatel POCET)",
        "transformation": "validated annual origin–destination rows and coverage statuses "
        "clipped to the publication observation scope; missing rows not zero-filled; "
        "raw API responses and caches not distributed",
        "note": "Both domestic_migration.csv and domestic_migration_coverage.csv are "
        "required together; the extracts mirror the verified upstream demography run.",
    }
    yield "demography-international-migration-extract", [INTERNATIONAL_CSV], shared | {
        "rights_decision": "derived_factual_extract_from_csu_public_data_with_attribution",
        "license": "ČSÚ public data – source terms apply; attribution required",
        "attribution": "Český statistický úřad – API Mobilita, otevřená data MOS "
        "a datová sada OBY06; výpočet Municipal Development Framework",
        "transformation": "all moves of a municipality without the domestic ones, checked "
        "against the published figure of its district; missing values blank, never zero-filled",
    }


def has_domestic_migration(context):
    """Whether the website shows migration by municipality (issue #35)."""
    if "demography" not in context.domains:
        return False
    migration = demography_migration_data(context)
    return migration.get("status") == "present" and bool(migration.get("coverage"))


def _add_claim(context, page_slug, spec):
    """Register a claim of the migration section with the evidence of the composition."""
    prefix = "demography:"
    kind = spec["kind"]
    finding_ids = list(spec.get("finding_ids") or [])
    if kind == "migration_aggregate":
        verify_migration_aggregate(
            finding_ids, spec["value"], context.all_findings, prefix=prefix
        )
        selected = finding_ids
    else:
        selected = []
        for finding_id in finding_ids:
            finding = context.all_findings.get(prefix + finding_id)
            if finding is None:
                raise ValueError(
                    f"Migration analytical finding is missing in composition evidence: "
                    f"{finding_id}"
                )
            if finding_is_usable(finding):
                selected.append(finding_id)
    source_ids = list(spec.get("source_ids") or [])
    source_reference = str(spec.get("source_reference") or "")
    if source_ids:
        source_reference = (
            f"{source_reference}; source_ids={';'.join(sorted(set(source_ids)))}"
        )
    context.add_claim(
        page_slug,
        spec["section"],
        spec["label"],
        kind=kind,
        evidence_ids=[prefix + finding_id for finding_id in selected],
        value=spec["value"],
        unit=spec.get("unit", ""),
        status=spec.get("status", ""),
        source_reference=source_reference,
        note=spec.get("note", ""),
        numeric_check=False,
    )


def _missing_section(context, page_slug, label, message, reference, unit=""):
    context.add_claim(
        page_slug,
        MIGRATION_SECTION,
        label,
        kind="figure",
        evidence_ids=[],
        value=None,
        unit=unit,
        status=Value.UNAVAILABLE,
        source_reference=reference,
        note=message,
        numeric_check=False,
    )
    return part("missing_section", MIGRATION_SECTION, message, source="migration.html")


def _year(row):
    return int(str(row.get("year")).strip())


def _claim_file(context, page_slug, file, rows, finding_ids, verified_sources):
    """Register a public file with the findings and the verified sources of its rows."""
    filename, label, description = file
    sources = {row.get("source_id", "") for row in rows if row.get("source_id") in verified_sources}
    _add_claim(
        context,
        page_slug,
        migration_claim(
            page_slug,
            MIGRATION_SECTION,
            label,
            len(rows),
            sorted(finding_ids),
            sorted(sources),
            f"upstream:demography:{filename}; upstream:demography:sources.json",
            description,
            "new_independent_calculation",
            unit="řádků",
            kind="migration_dataset",
        ),
    )


def _claim_files(context, page_slug, data):
    flows = {
        flow_finding_id(_year(row), row.get("origin_code", ""), row.get("destination_code", ""))
        for row in data["flows"]
        if row.get("status") in {Value.OBSERVED, Value.OBSERVED_ZERO}
    }
    coverage = {
        coverage_finding_id(_year(row), row.get("direction", ""))
        for row in data["coverage"]
        if row.get("direction") in {"in", "out"}
    }
    verified = data["verified_sources"]
    _claim_file(context, page_slug, FLOW_FILE, data["flows"], flows, verified)
    _claim_file(context, page_slug, COVERAGE_FILE, data["coverage"], coverage, verified)


def build_demography_migration_section(context, page_slug, abroad_href=""):
    data = demography_migration_data(context)
    status = data.get("status")
    if status == "absent":
        return ""
    if status == "upstream_unavailable":
        return _missing_section(
            context, page_slug, "Vnitrostátní stěhování – dostupnost", UPSTREAM_UNAVAILABLE,
            "upstream:demography:sources.json",
        )
    if not data.get("coverage"):
        return _missing_section(
            context, page_slug, "Vnitrostátní stěhování – dostupnost v rozsahu publikace",
            NO_CONFIRMED_YEARS, "upstream:demography:domestic_migration_coverage.csv",
            unit="zobrazených let",
        )
    section, claims = migration_section(
        data["flows"],
        data["coverage"],
        context.code,
        context.town,
        data["verified_sources"],
        data["sources"],
        page=page_slug,
        section=MIGRATION_SECTION,
        flow_href="data/domestic-migration.csv",
        coverage_href="data/domestic-migration-coverage.csv",
        method_href=f"{METHOD_PAGE}.html",
        source_prefix="upstream:demography:domestic_migration.csv",
        abroad_href=abroad_href,
    )
    for claim in claims:
        _add_claim(context, page_slug, claim)
    _claim_files(context, page_slug, data)
    return section
