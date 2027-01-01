"""The tax-sharing page of a composed website; its text is in ``templates/rud.html``."""

from __future__ import annotations

from municipal_framework import status_rules
from municipal_framework.publication_common import (
    DOMAIN_PAGES,
    PublicationContext,
    _format_cell,
    _number,
    _status_label,
    status_cs,
)
from municipal_framework.publication_parts import domain_page
from municipal_framework.publication_render import cz_number
from municipal_framework.publication_values import usable_number
from municipal_framework.status_rules import Value

FINDING_FIELDS = {
    "recomputed_share_main_pct": ("Přepočtený hlavní podíl (%)", "%", 6),
    "published_share_main_pct": ("Zveřejněný hlavní podíl (%)", "%", 6),
    "share_main_difference_pct_points": ("Rozdíl podílu (proc. bod)", "pp", 8),
    "modelled_main_shared_tax_revenue_czk": ("Modelový hlavní výnos (Kč)", "CZK", 0),
    "observed_shared_tax_revenue_czk": ("Skutečný sdílený daňový příjem (Kč)", "CZK", 0),
}


def _latest_row(context, slug, highlights, latest):
    """Row of the latest verified period; a share that its status forbids is a dash."""
    shares = []
    for field, label in (
        ("recomputed_share_main_pct", "Přepočtený hlavní zákonný podíl"),
        ("published_share_main_pct", "Zveřejněný hlavní podíl"),
    ):
        share = usable_number(latest, highlights.get("metric_status"), field)
        shares.append(share)
        if share is not None:
            context.add_claim(
                slug,
                "Aktuální období",
                label,
                evidence_ids=[],
                value=share,
                unit="%",
                status=Value.VALIDATED,
                source_reference="manifest:rud.latest_period",
            )
    revenue_usable = status_rules.row_usable(
        latest.get("modelled_total_shared_tax_revenue_status")
    )
    return [
        str(latest.get("allocation_year") or "—"),
        str(latest.get("decree_number") or "—"),
        *(_format_cell(share, 6) for share in shares),
        _format_cell(latest.get("modelled_total_shared_tax_revenue_czk"), 0)
        if revenue_usable
        else "—",
    ]


def _results(context, slug):
    """Rows of all usable values by year and the evidence behind them."""
    findings = [
        finding
        for finding in context.findings_for("rud", usable=True)
        if finding.get("field") in FINDING_FIELDS
    ]
    rows, ids = [], []
    for finding in sorted(findings, key=lambda item: (str(item.get("year")), str(item.get("id")))):
        label, unit, digits = FINDING_FIELDS[finding["field"]]
        value = _number(finding.get("value"))
        rows.append(
            [
                str(finding.get("year") or "—"),
                label,
                cz_number(value, digits) if value is not None else "—",
                unit,
                _status_label(finding.get("status"), finding.get("consumption_status")),
            ]
        )
        ids.append(finding.get("id"))
        if value is not None:
            context.add_claim(
                slug,
                "Podklady RUD",
                f"{label} ({finding.get('year')})",
                evidence_ids=[finding.get("id")],
                value=value,
                unit=unit,
                status=finding.get("consumption_status"),
            )
    return rows, ids


def _observed_statuses(observed):
    fields = ("observed_shared_tax_revenue_status", "observed_total_tax_revenue_status")
    return [
        [year, *(status_cs(info[field]) if info.get(field) else "—" for field in fields)]
        for year, info in sorted(observed.items())
        if isinstance(info, dict)
    ]


def build_rud_page(context: PublicationContext):
    slug = DOMAIN_PAGES["rud"][0]
    highlights = context.highlights.get("rud") or {}
    latest = highlights.get("latest_period") or {}
    observed = highlights.get("observed_annual_statuses") or {}
    latest_rows = [_latest_row(context, slug, highlights, latest)] if latest else []
    results, evidence_ids = _results(context, slug)
    return domain_page(
        context,
        "rud",
        "rud.html",
        "Zákonné podíly RUD, ověření proti zveřejněným podílům a jejich limity.",
        legal_framework=highlights.get("legal_framework") or "neuveden",
        latest_rows=latest_rows,
        period_id=latest.get("period_id") or "—",
        results=results,
        evidence_ids=evidence_ids,
        show_observed=bool(observed),
        observed=_observed_statuses(observed),
    )
