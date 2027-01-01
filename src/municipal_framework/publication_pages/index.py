"""The overview of a composed website; its text is in ``templates/index.html``."""

from __future__ import annotations

from markupsafe import Markup

from municipal_framework import peer_migration
from municipal_framework import publication_outlook as outlook
from municipal_framework.publication_common import (
    DOMAIN_PAGES,
    PublicationContext,
    _number,
    _reference_scenario_name,
    _scope_box,
    _year_from_value,
    domain_status_cs,
    scenario_label,
)
from municipal_framework.publication_pages.outlook_fiscal import build_outlook_fiscal
from municipal_framework.publication_pages.outlook_housing import build_outlook_housing
from municipal_framework.publication_pages.outlook_migration import build_outlook_migration
from municipal_framework.publication_pages.outlook_population import build_outlook_population
from municipal_framework.publication_pages.outlook_scenarios import build_outlook_scenarios
from municipal_framework.publication_pages.overview_cards import overview_cards
from municipal_framework.publication_parts import render_body

DOMAIN_ROLE_CS = {
    "requested": "požadovaná doména",
    "required": "povinná závislost",
    "dependency": "závislost",
    "optional": "volitelná doména",
    "optional_dependency": "volitelná závislost",
}
OUTLOOK_SECTIONS = (
    build_outlook_population,
    build_outlook_migration,
    build_outlook_housing,
    build_outlook_fiscal,
)


def _outlook(context):
    """Sections of the outlook, or nothing without a scenario value at the horizon."""
    horizon = _year_from_value(context.effective_horizon)
    if not any(row["year"] == horizon for row in context.scenario_series):
        return []
    sections = [build(context) for build in OUTLOOK_SECTIONS]
    return [Markup(section) for section in sections if section]


def _lead(context):
    """Last observed population and the reference scenario at the horizon."""
    observed = context.highlight_gate("demography", "observed_end_population")
    year = _year_from_value(
        (context.highlights.get("demography") or {}).get("observed_end_year")
    )
    name = _reference_scenario_name(context)
    projected = outlook.endpoints(context, "demography", "closing_population").get(name)
    value = _number(observed["value"])
    if not observed["usable"] or year is None or value is None or not projected:
        return None
    scenario = scenario_label(str(name or ""), "demography")
    context.add_claim(
        "index", "Výhled", f"Počet obyvatel na konci roku {year}", value=value, unit="osob",
        status=observed["consumption_status"],
        evidence_ids=context.usable_evidence_ids([observed["evidence_id"]]),
        source_reference="composition:manifest.highlights:demography:observed_end_population",
    )
    context.add_claim(
        "index", "Výhled", f"Počet obyvatel podle referenčního scénáře ({scenario})",
        value=projected["value"], unit="osob", status=projected["status"],
        source_reference=projected["source_reference"],
    )
    return {
        "year": year, "observed": value, "scenario": scenario, "projected": projected["value"]
    }


def _domains(context):
    """Published domains with their status and role."""
    domains = context.manifest.get("domains") or {}
    rows = []
    for domain in context.domains:
        entry = domains.get(domain, {})
        rows.append([
            DOMAIN_PAGES.get(domain, (domain, domain))[1],
            domain_status_cs(entry.get("status")),
            DOMAIN_ROLE_CS.get(str(entry.get("role") or ""), "ověřená doména"),
        ])
    return rows


def build_index_page(context: PublicationContext):
    # Claims are registered in this order, which their public numbers follow.
    yearly = _outlook(context)
    sections = [*yearly, *filter(None, [Markup(build_outlook_scenarios(context))])]
    lead = _lead(context)
    peers = getattr(context, "peer_migration", None) or {}
    has_peers = "housing" in context.domains and peers.get("available")
    body = render_body(
        "index.html",
        town=context.town,
        horizon=_year_from_value(context.effective_horizon),
        effective_horizon=context.effective_horizon,
        lead=lead,
        outlook=sections,
        yearly=bool(yearly),
        peer_export=peer_migration.EXPORT if has_peers else None,
        cards=overview_cards(context),
        domains=_domains(context),
        scope=Markup(_scope_box(context, "demography")),
    )
    return {
        "slug": "index",
        "title": "Přehled",
        "body": body,
        "summary": "Souhrnný přehled ověřených výsledků a rozsahu publikace.",
    }
