"""Cards with the main numbers of a page, taken from the gated highlights of a domain."""

from __future__ import annotations

import math

from markupsafe import Markup

from municipal_framework.page_templates import part
from municipal_framework.publication_common import (
    _area_cs,
    _evidence_note,
    _number,
    _status_label,
    unit_cs,
)
from municipal_framework.publication_render import cz_compact, cz_number
from municipal_framework.status_rules import Value

QUIET_STATUSES = {Value.VALIDATED, Value.OBSERVED, Value.CALCULATED, ""}


def _claim(context, slug, title, domain, metric, label, unit, gate):
    value, evidence_id = gate["value"], gate.get("evidence_id")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return
    finding = (context.all_findings.get(evidence_id) if evidence_id else None) or {}
    recorded = finding.get("value")
    # A highlight can be window-specific while its composition status links a broader
    # aggregate finding; the claim then names the highlight as its source.
    differs = isinstance(recorded, (int, float)) and not math.isclose(
        float(value), float(recorded), rel_tol=1e-9, abs_tol=1e-6
    )
    context.add_claim(
        slug,
        title,
        label,
        evidence_ids=[evidence_id] if evidence_id else [],
        value=float(value),
        unit=unit,
        status=gate.get("consumption_status") or gate.get("status"),
        kind="manifest_highlight" if differs else "finding_value",
        source_reference=(
            "" if evidence_id else f"composition:manifest.highlights:{domain}:{metric}"
        ),
        numeric_check=not differs,
    )


def _shown_number(gate, unit):
    """``(number, unit)`` of a card; large amounts and areas are shortened."""
    number = _number(gate["value"])
    if number is not None and unit == "m²" and abs(number) >= 10_000:
        return tuple(_area_cs(number).rsplit("\u00a0", 1))
    money = unit == "Kč"
    if number is not None and (money or abs(number) >= 1e6):
        compact = cz_compact(number, money=money)
        if compact != cz_number(number, 0):
            return compact, unit
    return gate["display"], unit


def _card(gate, label, unit):
    status = _status_label(gate.get("status"), gate.get("consumption_status"))
    if not gate.get("usable"):
        missing = f"Hodnota není použitelná nebo není v ověřeném běhu dostupná ({status})."
        return {"label": label, "number": None, "status": missing}
    number, shown_unit = _shown_number(gate, unit)
    # Validated values carry no badge; only statuses that change the reading do.
    consumption = str(gate.get("consumption_status") or gate.get("status") or "")
    return {
        "label": label,
        "number": number,
        "unit": shown_unit,
        "exact": f"{gate['display']} {unit}" if number != gate["display"] else None,
        "status": None if consumption in QUIET_STATUSES else status,
    }


def gated_figure(context, slug, title, domain, metric, label, unit):
    """``{value, status, evidence_id}`` of one registered number.

    The status is given only when it changes the reading.
    """
    gate = context.highlight_gate(domain, metric, unit=unit)
    value = _number(gate["value"]) if gate.get("usable") else None
    if value is not None:
        _claim(context, slug, title, domain, metric, label, unit, gate)
    return {
        "value": value, "status": _card(gate, label, unit)["status"],
        "evidence_id": gate.get("evidence_id"),
    }


def key_figures(context, slug, domain, metrics, title="Klíčové ukazatele"):
    """Render and register ``(metric, label, unit, digits)`` of one domain."""
    cards, evidence = [], []
    for metric, label, unit, digits in metrics:
        gate = context.highlight_gate(domain, metric, digits=digits, unit=unit)
        if gate.get("usable") and gate["value"] is not None:
            _claim(context, slug, title, domain, metric, label, unit, gate)
        evidence.append(gate.get("evidence_id"))
        cards.append(_card(gate, label, unit_cs(unit)))
    statuses = {card["status"] for card in cards}
    shared = cards[0]["status"] if len(cards) > 1 and len(statuses) == 1 else None
    return Markup(part(
        "key_figures", cards, shared, content=_evidence_note(evidence), source="key_figures.html"
    ))
