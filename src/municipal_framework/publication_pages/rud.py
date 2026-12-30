"""The rud page of a composed website."""

# ruff: noqa: E501

from __future__ import annotations

import html

from municipal_framework import status_rules
from municipal_framework.publication_common import (
    DOMAIN_PAGES,
    PublicationContext,
    _caveat_box,
    _evidence_note,
    _format_cell,
    _kpis,
    _method_note,
    _number,
    _scope_box,
    _section,
    _status_label,
    status_cs,
    table_html,
)
from municipal_framework.publication_render import cz_number


def build_rud_page(context: PublicationContext):
    slug, title = DOMAIN_PAGES["rud"]
    h = context.highlights.get("rud") or {}
    latest = h.get("latest_period") or {}
    body = [
        f"<h1>{html.escape(title)}</h1>",
        '<p class="lead">Zákonný podíl obce na sdílených daních, jeho ověření a podmíněná '
        "návaznost na demografické scénáře.</p>",
        _scope_box(context, "rud"),
        f"<p>Právní rámec: {html.escape(str(h.get('legal_framework') or 'neuveden'))}.</p>",
    ]
    period_rows = []
    if latest:
        gate_share = h.get("metric_status", {}).get("recomputed_share_main_pct") or {}
        gate_pub = h.get("metric_status", {}).get("published_share_main_pct") or {}
        share = _number(latest.get("recomputed_share_main_pct"))
        published = _number(latest.get("published_share_main_pct"))
        if share is not None and gate_share.get("usable") is not False:
            context.add_claim(
                slug,
                "Aktuální období",
                "Přepočtený hlavní zákonný podíl",
                evidence_ids=[],
                value=share,
                unit="%",
                status="validated",
                source_reference="manifest:rud.latest_period",
            )
        if published is not None and gate_pub.get("usable") is not False:
            context.add_claim(
                slug,
                "Aktuální období",
                "Zveřejněný hlavní podíl",
                evidence_ids=[],
                value=published,
                unit="%",
                status="validated",
                source_reference="manifest:rud.latest_period",
            )
        body.append(
            _kpis(
                context,
                slug,
                "rud",
                [
                    ("latest_period", "Aktuální období", "", 0),
                ],
            )
            if False
            else ""
        )
        period_rows.append(
            [
                str(latest.get("allocation_year") or "—"),
                str(latest.get("decree_number") or "—"),
                _format_cell(share, 6),
                _format_cell(published, 6),
                _format_cell(latest.get("modelled_total_shared_tax_revenue_czk"), 0)
                if status_rules.row_usable(latest.get("modelled_total_shared_tax_revenue_status"))
                else "—",
            ]
        )
    period_details = (
        '<details class="verification-details"><summary>Technické údaje posledního období</summary>'
        f'<p class="ids">Identifikátor období: <code>{html.escape(str(latest.get("period_id") or "—"))}</code></p>'
        "</details>"
        if latest
        else ""
    )
    body.append(
        table_html(
            "Poslední ověřené období RUD",
            [
                ("Rok", "num"),
                ("Vyhláška", "text"),
                ("Přepočtený podíl (%)", "num"),
                ("Zveřejněný podíl (%)", "num"),
                ("Modelový výnos (Kč)", "num"),
            ],
            period_rows,
        )
        + period_details
        + _method_note(
            "Zákonný podíl je vypočten z ověřených vstupů a porovnán se zveřejněným podílem. "
            "Modelový výnos je podmíněný výpočet podle zákonných sazeb a národních výnosů, "
            "nikoli právní nárok ani závazný rozpočtový výpočet. Podíl je uveden v procentech "
            "(0,0655 % odpovídá podílu 0,000655)."
        )
    )
    fields = {
        "recomputed_share_main_pct": ("Přepočtený hlavní podíl (%)", "%", 6),
        "published_share_main_pct": ("Zveřejněný hlavní podíl (%)", "%", 6),
        "share_main_difference_pct_points": ("Rozdíl podílu (proc. bod)", "pp", 8),
        "modelled_main_shared_tax_revenue_czk": ("Modelový hlavní výnos (Kč)", "CZK", 0),
        "observed_shared_tax_revenue_czk": ("Skutečný sdílený daňový příjem (Kč)", "CZK", 0),
    }
    rud_findings = [f for f in context.findings_for("rud", usable=True) if f.get("field") in fields]
    if rud_findings:
        rows = []
        ids = []
        for finding in sorted(rud_findings, key=lambda x: (str(x.get("year")), str(x.get("id")))):
            label, unit, digits = fields[finding["field"]]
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
        body.append(
            _section(
                "Výsledky podle období a roku",
                table_html(
                    "Ověřené hodnoty RUD",
                    [
                        ("Rok", "num"),
                        ("Ukazatel", "text"),
                        ("Hodnota", "num"),
                        ("Jednotka", "text"),
                        ("Stav", "text"),
                    ],
                    rows,
                )
                + _evidence_note(ids),
            )
        )
    observed = h.get("observed_annual_statuses") or {}
    if observed:
        body.append(
            table_html(
                "Stav ročních pozorovaných daňových příjmů",
                [
                    ("Rok", "text"),
                    ("Skutečný sdílený příjem", "text"),
                    ("Skutečný celkový daňový příjem", "text"),
                ],
                [
                    [
                        year,
                        status_cs(info.get("observed_shared_tax_revenue_status"))
                        if info.get("observed_shared_tax_revenue_status")
                        else "—",
                        status_cs(info.get("observed_total_tax_revenue_status"))
                        if info.get("observed_total_tax_revenue_status")
                        else "—",
                    ]
                    for year, info in sorted(observed.items())
                    if isinstance(info, dict)
                ],
            )
            + _method_note(
                "Skutečné roční příjmy a modelové dílčí období jsou oddělené pojmy; "
                "neúplný kalendářní rok není vydáván za konečné pozorování."
            )
        )
    body.append(
        _caveat_box(
            "Dodatečné příjmy RUD nejsou čistým přínosem pro rozpočet obce: nezahrnují "
            "ostatní příjmy, výdaje, úroky ani budoucí legislativní změny."
        )
    )
    return {
        "slug": slug,
        "title": title,
        "body": "".join(body),
        "summary": "Zákonné podíly RUD, ověření proti zveřejněným podílům a jejich limity.",
    }
