"""The fiscal page of a composed website; its text is in ``templates/fiscal.html``."""

from __future__ import annotations

from markupsafe import Markup

from municipal_framework.fiscal_sensitivity_publication import (
    build_fiscal_sensitivity_section,
    fiscal_sensitivity_data,
    fiscal_sensitivity_public_payload,
)
from municipal_framework.publication_common import (
    DOMAIN_PAGES,
    PublicationContext,
    _format_cell,
    _number,
    _scenario_glossary_link,
    _status_label,
    fiscal_scenario_catalogue,
    scenario_label,
)
from municipal_framework.publication_parts import domain_page

EFFECT = "cumulative_demographic_effect_czk"
REVENUE = "cumulative_revenue_czk"
BASELINE_REVENUE = "cumulative_constant_population_baseline_revenue_czk"
CLAIMED_FIELDS = (
    ("first_year", "První fiskální rok", "rok"),
    ("last_year", "Poslední fiskální rok", "rok"),
    ("final_population_input", "Vstupní populace na horizontu", "osob"),
    (REVENUE, "Kumulativní podmíněné příjmy RUD", "CZK"),
    (BASELINE_REVENUE, "Kumulativní příjmy při konstantní populaci", "CZK"),
)


def _scenario_values(row):
    """Numbers of one scenario; a value that its status does not admit is missing."""
    statuses = row.get("metric_status") or {}
    usable = row.get("usable") is not False

    def admitted(field):
        return usable and (statuses.get(field) or {}).get("usable") is not False

    return {
        "first_year": _number(row.get("first_year")),
        "last_year": _number(row.get("last_year")),
        "final_population_input": _number(row.get("final_population_input")) if usable else None,
        EFFECT: _number(row.get(EFFECT)) if usable else None,
        REVENUE: _number(row.get(REVENUE)) if admitted(REVENUE) else None,
        BASELINE_REVENUE: (
            _number(row.get(BASELINE_REVENUE)) if admitted(BASELINE_REVENUE) else None
        ),
    }


def _claim_scenario(context, slug, row, label, values):
    """Register the numbers of one scenario and return the evidence of its effect."""
    statuses = row.get("metric_status") or {}
    ids = [
        entry["evidence_id"]
        for entry in (statuses.get(EFFECT) or {}, statuses.get(REVENUE) or {}, row)
        if entry.get("evidence_id")
    ]
    claimed = values[EFFECT] is not None and bool(ids)
    if claimed:
        context.add_claim(
            slug,
            "Kumulativní podmíněný fiskální efekt",
            f"Kumulativní demografický rozdíl RUD – {label}",
            evidence_ids=ids,
            value=values[EFFECT],
            unit="CZK",
            status=row.get("consumption_status"),
        )
    # Every other number of the table that a reader sees.
    for field, field_label, unit in CLAIMED_FIELDS:
        if values[field] is None:
            continue
        context.defer_claim(
            slug,
            "Podmíněné fiskální scénáře",
            f"{field_label} – {label}",
            evidence_ids=[],
            value=values[field],
            unit=unit,
            status=row.get("consumption_status") or "conditional",
            kind="derived_scenario_linkage",
            source_reference=(
                "composition:manifest.highlights:fiscal:horizon_summary:"
                f"{row.get('scenario')}:{field}"
            ),
            numeric_check=False,
        )
    return ids if claimed else []


def _scenarios(context, slug, summary):
    """Table rows, chart values and evidence of the scenarios at the horizon."""
    rows, effects, evidence_ids = [], [], []
    for row in summary:
        if not isinstance(row, dict):
            continue
        label = scenario_label(str(row.get("scenario") or ""), "demography")
        values = _scenario_values(row)
        effect_status = (row.get("metric_status") or {}).get(EFFECT, {}).get("status")
        rows.append(
            [
                label,
                _format_cell(row.get("first_year"), 0),
                _format_cell(row.get("last_year"), 0),
                _format_cell(values["final_population_input"], 1),
                _format_cell(values[REVENUE], 0),
                _format_cell(values[EFFECT], 0),
                _format_cell(values[BASELINE_REVENUE], 0),
                _status_label(
                    row.get("fiscal_summary_status") or effect_status,
                    row.get("consumption_status"),
                ),
            ]
        )
        evidence_ids.extend(_claim_scenario(context, slug, row, label, values))
        if values[EFFECT] is not None:
            effects.append((label, values[EFFECT], None, None, "conditional", ""))
    return {"scenarios": rows, "effects": effects, "evidence_ids": evidence_ids}


def _legislation(highlights):
    legislation = highlights.get("legislation") or {}
    if not legislation:
        return None
    period = legislation.get("verified_period") or "—"
    return {
        "decree": legislation.get("decree_number") or "—",
        "period": " až ".join(map(str, period)) if isinstance(period, list) else period,
    }


def _baseline(context, highlights):
    baseline = highlights.get("finance_baseline") or {}
    if not baseline:
        return None
    return {
        "latest_year": (baseline.get("latest_actual") or {}).get("year"),
        "tax_year": highlights.get("tax_base_year"),
        "first_year": highlights.get("first_fiscal_year"),
        "last_year": context.effective_horizon
        or highlights.get("effective_horizon")
        or highlights.get("last_fiscal_year"),
    }


def build_fiscal_page(context: PublicationContext):
    slug = DOMAIN_PAGES["fiscal"][0]
    highlights = context.highlights.get("fiscal") or {}
    scenarios = _scenarios(context, slug, highlights.get("horizon_summary") or [])
    sensitivity = build_fiscal_sensitivity_section(context, slug)
    if fiscal_sensitivity_data(context).get("status") == "available":
        context.page_datasets.setdefault(slug, {})["fiskalni_citlivosti"] = (
            fiscal_sensitivity_public_payload(context)
        )
    catalogue = fiscal_scenario_catalogue(context)
    return domain_page(
        context,
        "fiscal",
        "fiscal.html",
        "Podmíněné fiskální důsledky demografických scénářů a jejich legislativní omezení.",
        glossary=Markup(_scenario_glossary_link("scenare-fiskalni")),
        sensitivity=Markup(sensitivity),
        catalogue={
            "family": catalogue["family"],
            **{key: catalogue.get(key) or [] for key in ("rows", "assumptions", "technical_rows")},
        },
        legislation=_legislation(highlights),
        baseline=_baseline(context, highlights),
        **scenarios,
    )
