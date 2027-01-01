"""The method page of a composed website.

Its text is in ``templates/method.html`` and the ``method_*.html`` files that it includes.
"""

from __future__ import annotations

import re

from markupsafe import Markup

from municipal_framework import (
    publication_analytics,
    publication_release,
)
from municipal_framework.migration_evidence import without_other_municipalities
from municipal_framework.publication_common import (
    METHOD_PAGE,
    SCOPE_ISSUE_CS,
    PublicationContext,
    _capacity_status_text,
    _capacity_unit_context_label,
    _domain_label,
    _human_unavailable,
    _unavailable_table_html,
    capacity_scenario_catalogue,
    demographic_scenario_catalogue,
    demography_migration_data,
    domain_status_cs,
    fiscal_scenario_catalogue,
    housing_scenario_catalogue,
    scenario_cards,
)
from municipal_framework.publication_demography import safe_inline
from municipal_framework.publication_pages.demography_migration import has_domestic_migration
from municipal_framework.publication_pages.international_migration import international_sources
from municipal_framework.publication_pages.method_checks import (
    consistency_checks,
    interpretation_boundaries,
)
from municipal_framework.publication_parts import render_body
from municipal_framework.publication_render import markdown_body, wrap_tables

PUBLICATION_CONTRACT_VERSION = "1.0.0"
COMPOSITION_CONTRACT_VERSION = "2.1.0"
SCENARIO_SERIES_EXPORT = "data/scenario-series.csv"
# Files of the website that a separate interpretation may link to.
INTERPRETATION_LINKS = frozenset({
    "interpretation.md",
    "evidence-public.json",
    "claim-register.csv",
    "finding-register.csv",
    "distribution-inventory.json",
    "publication-validation.json",
})


def narrative(text, downloads=()):
    """Safe HTML of a Markdown text whose headings stay below the title of the page."""
    text = re.sub(r"^(#{1,3}) ", r"#\1 ", text, flags=re.MULTILINE)
    return wrap_tables(
        markdown_body(text, inline_renderer=lambda line: safe_inline(line, set(downloads)))
    )


def _source_attribution_rows(context):
    """Rows of the source table."""
    rows = []
    seen = set()
    sources = without_other_municipalities(_public_source_entries(context), context.code)
    for source_id, info in sources.items():
        key = (
            info.get("provider"),
            info.get("title") or info.get("metadata_title"),
            info.get("url"),
            info.get("license"),
        )
        if key in seen:
            continue
        seen.add(key)
        url = str(info.get("url") or "")
        provider = str(info.get("provider") or info.get("family") or "—")
        title = str(info.get("title") or info.get("metadata_title") or source_id)
        license_text = str(info.get("license") or "—")
        rows.append([provider, title, url, license_text])
    return rows


def _is_code_like(text):
    return bool(re.fullmatch(r"[A-Za-z0-9_./:+-]+", str(text or "").strip()))


def _limitation_lists(items):
    """Split limitations into sentences for readers and technical codes."""
    readable, technical = [], []
    domain_prefix = re.compile(
        r"^(?:demography|finance|rud|fiscal|housing|housing-demand|spatial|"
        r"spatial-planning|spatial-capacity|cross-domain):"
    )
    for item in items or []:
        original = str(item).strip()
        if not original:
            continue
        text = original
        if domain_prefix.match(text):
            remainder = domain_prefix.sub("", text, count=1).strip()
            if remainder and remainder[0].isupper():
                text = remainder
        first_chunk = text.split(";", 1)[0]
        has_czech = bool(re.search(r"[áčďéěíňóřšťúůýžÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ]", text))
        starts_lower = bool(text) and text[0].islower()
        if (
            not _is_code_like(text)
            and not starts_lower
            and "_" not in first_chunk
            and (has_czech or " " in text)
        ):
            readable.append(text)
        else:
            technical.append(original)
    return {"readable": readable, "technical": technical}


def _scenario_catalogues(context):
    """Definitions of the scenarios of every included domain that has some."""
    catalogues = dict.fromkeys(("demography", "housing", "fiscal", "capacity"))
    if "demography" in context.domains:
        demography = demographic_scenario_catalogue(context)
        entries = demography.get("entries")
        catalogues["demography"] = {
            "reference": demography.get("reference_label") or "—",
            "common": demography["common_cs"] if entries else None,
            "cards": scenario_cards(entries) if entries else None,
        }
    if "housing-demand" in context.domains:
        catalogues["housing"] = housing_scenario_catalogue(context)
    if "fiscal" in context.domains:
        catalogues["fiscal"] = fiscal_scenario_catalogue(context)
    if "spatial-capacity" in context.domains:
        catalogues["capacity"] = _capacity_catalogue(capacity_scenario_catalogue(context))
    return catalogues


def _capacity_catalogue(catalogue):
    return {
        "rows": [
            [
                row["scenario_label"], row["parameter_label"], row["value"], row["unit"] or "—",
                _capacity_status_text(row["status"]),
            ]
            for row in catalogue.get("rows") or []
        ],
        "has_density": bool(catalogue.get("density_context")),
        "density": [
            [
                _capacity_unit_context_label(row.get("parameter")), row.get("value") or "—",
                row.get("unit") or "—", _capacity_status_text(row.get("status")),
            ]
            for row in catalogue.get("density_context") or []
            if "all_eligible_cells" in str(row.get("parameter") or "")
        ],
    }


def _origin(context):
    """Which municipality, horizon and verified runs the publication describes."""
    runs = context.manifest.get("domains") or {}
    return {
        "town": context.town,
        "code": context.code,
        "district": str(context.municipality.get("district") or "—"),
        "horizon": context.effective_horizon,
        "domains": [_domain_label(domain) for domain in context.domains],
        "publication_contract": PUBLICATION_CONTRACT_VERSION,
        "composition_contract": COMPOSITION_CONTRACT_VERSION,
        "fingerprint": str(context.composition["digest"]),
        "runs": [
            [
                _domain_label(domain),
                domain_status_cs(runs.get(domain, {}).get("status")),
                str(runs.get(domain, {}).get("contract_version") or "—"),
                "ověřen a použit"
                if context.upstream_available(domain)
                else "nelokalizován (použity jen kompoziční souhrny)",
            ]
            for domain in context.domains
        ],
        "fingerprints": [
            [_domain_label(domain), str(runs.get(domain, {}).get("analytical_fingerprint") or "—")]
            for domain in context.domains
        ],
    }


def _unavailable_area(item):
    if not isinstance(item, dict):
        return str(item)
    _domain, area, reason = _human_unavailable(item)
    return f"{area} – {reason}"


def _domain_notes(context):
    """Scope and limitations of every included domain."""
    notes = []
    for domain in context.domains:
        scope = context.scope_note(domain)
        issues = [
            SCOPE_ISSUE_CS.get(str(issue or ""), "další omezení rozsahu – podrobnosti v metodice")
            for issue in scope.get("issues") or []
        ]
        notes.append({
            "domain": domain,
            "label": _domain_label(domain),
            "issues": list(dict.fromkeys(issues)),
            "unavailable": [
                _unavailable_area(item) for item in scope.get("unavailable_areas") or []
            ],
            "limitations": _limitation_lists(scope.get("limitations")),
        })
    return notes


def _release(context):
    """The approval of this edition, or ``None`` for a candidate."""
    release = getattr(context, "release", None)
    if not release:
        return None
    contact = release["correction_contact"]
    return {
        "approved_by": release["approved_by"],
        "approved_on": publication_release.cz_date(release["approved_on"]),
        "publisher": release["publisher"],
        "by_municipality": release.get("publisher_is_municipality"),
        "human_check": release.get("human_check_statement"),
        "contact": publication_release.contact_label(contact),
        "contact_href": publication_release.contact_href(contact),
    }


def method_page(context: PublicationContext) -> dict:
    """Values for the method template."""
    text = context.interpretation_text
    return {
        "title": "Zdroje, metodika a omezení",
        "domains": context.domains,
        "origin": _origin(context),
        "release": _release(context),
        "scenarios": _scenario_catalogues(context),
        "domain_notes": _domain_notes(context),
        "domestic_migration": has_domestic_migration(context),
        "peer_migration": getattr(context, "peer_migration", None) or {},
        "limitations": _limitation_lists(context.manifest.get("limitations")),
        "checks": consistency_checks(context.consistency_checks),
        "boundaries": interpretation_boundaries(context),
        "unavailable_areas": Markup(
            _unavailable_table_html(context, limit=100, caption="Nedostupné oblasti vstupů")
        ),
        "source_rows": _source_attribution_rows(context)[:120],
        "scenario_series": SCENARIO_SERIES_EXPORT if context.scenario_series else None,
        "repository": _repository_url(context),
        "ai_tools": context.ai_tools,
        "interpretation": None if text is None else Markup(narrative(text, INTERPRETATION_LINKS)),
        "analytics": Markup(publication_analytics.disclosure_html(context.analytics)),
    }


def build_method_page(context: PublicationContext):
    data = method_page(context)
    return {
        "slug": METHOD_PAGE,
        "title": data["title"],
        "body": render_body("method.html", **data),
        "summary": "Metodika, zdroje, práva, AI disclosure, meze a ověření publikace.",
    }


def _public_source_entries(context):
    """Return the source registry filtered to the publication scope."""

    migration = demography_migration_data(context)
    filter_migration_sources = migration.get("status") in {"present", "upstream_unavailable"}
    allowed_migration_sources = set()
    if migration.get("status") == "present":
        for row in (migration.get("coverage") or []) + (migration.get("flows") or []):
            source_id = row.get("source_id", "")
            if source_id:
                allowed_migration_sources.add(source_id)
        allowed_migration_sources |= international_sources(context)
    entries = {}
    for source_id, info in sorted((context.sources.get("sources") or {}).items()):
        if not isinstance(info, dict):
            continue
        if filter_migration_sources:
            names = {str(source_id)}
            for field in ("source_ids", "aliases"):
                values = info.get(field)
                if isinstance(values, list):
                    names.update(str(value) for value in values)
            mobility_annual = any(
                name.startswith("mobility_") and not name.startswith("mobility_timeinfo_")
                for name in names
            )
            if mobility_annual and not (names & allowed_migration_sources):
                continue
        entries[source_id] = info
    return entries


def _repository_url(context):
    release = getattr(context, "release", None) or {}
    return release.get("source_repository") or publication_release.SOURCE_REPOSITORY_URL
