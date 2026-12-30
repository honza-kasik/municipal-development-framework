"""Annual values of one municipality: the data of the interactive chart and their claims.

``fields`` maps a metric to its label, unit and decimal places, and ``findings`` maps it to
``{year: finding}``.
"""

from __future__ import annotations

from municipal_framework.publication_common import _number
from municipal_framework.publication_edition_interactive import _variant


def chart_dataset(context, fields, findings, years, *, zero, source):
    """Data of the interactive chart, or ``None`` when no metric has a value.

    Metrics in ``zero`` can be negative, so their axis always shows zero.
    """
    indicators = {}
    for field, (label, unit, digits) in fields.items():
        known = findings.get(field, {})
        values = [_number(known[year].get("value")) if year in known else None for year in years]
        if any(value is not None for value in values):
            indicators[field] = {
                "label": label,
                "zero": field in zero,
                "variants": {
                    "abs": _variant({context.code: values}, {}, years, unit, digits, groups=False)
                },
            }
    if not indicators:
        return None
    return {
        "years": years,
        "entities": {context.code: context.town},
        "featured": [context.code],
        "highlight": context.code,
        "dims": [{"id": "unit", "label": "Jednotka", "options": [["abs", "Hodnota"]]}],
        "groups": {},
        "source": source,
        "indicators": indicators,
    }


def defer_annual_claims(
    context, slug, section, fields, findings, dataset, *, reference, status=None
):
    """Register every value of the chart; the exact tables show the same values.

    ``reference`` names the source of a value without a finding of its own, and ``status`` is
    used for a finding that does not state one.
    """
    for field in dataset["indicators"]:
        label, unit, _digits = fields[field]
        for year in dataset["years"]:
            finding = findings[field].get(year) or {}
            value = _number(finding.get("value"))
            if value is None:
                continue
            evidence_id = finding.get("id")
            context.defer_claim(
                slug,
                section,
                f"{label} ({year})",
                evidence_ids=[evidence_id] if evidence_id else [],
                value=value,
                unit=unit,
                status=finding.get("consumption_status") or finding.get("status") or status,
                kind="finding_value" if evidence_id else "derived_scenario_linkage",
                source_reference="" if evidence_id else f"{reference}:{field}:{year}",
            )
