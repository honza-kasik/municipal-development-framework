"""Annual values for the interactive chart and their claims.

``fields`` maps a metric to its label, unit and decimal places, and ``findings`` maps it to
``{year: finding}``.
"""

from __future__ import annotations

from municipal_framework.publication_common import _number
from municipal_framework.publication_edition_interactive import _variant


def indicator(label, values, years, unit, digits, *, zero):
    """One metric of the chart: ``values`` maps an entity to its value in every year.

    ``zero`` makes the axis always show zero.
    """
    return {
        "label": label,
        "zero": zero,
        "variants": {"abs": _variant(values, {}, years, unit, digits, groups=False)},
    }


def dataset(years, entities, indicators, source, *, groups=None):
    """Data of the interactive chart; it first shows all entities and highlights the first."""
    return {
        "years": years,
        "entities": entities,
        "featured": list(entities),
        "highlight": next(iter(entities)),
        "dims": [{"id": "unit", "label": "Jednotka", "options": [["abs", "Hodnota"]]}],
        "groups": groups or {},
        "source": source,
        "indicators": indicators,
    }


def chart_dataset(context, fields, findings, years, *, zero, source):
    """Data of the findings of the municipality, or ``None`` when no metric has a value.

    Metrics in ``zero`` can be negative, so their axis always shows zero.
    """
    indicators = {}
    for field, (label, unit, digits) in fields.items():
        known = findings.get(field, {})
        values = [_number(known[year].get("value")) if year in known else None for year in years]
        if any(value is not None for value in values):
            indicators[field] = indicator(
                label, {context.code: values}, years, unit, digits, zero=field in zero
            )
    if not indicators:
        return None
    return dataset(years, {context.code: context.town}, indicators, source)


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
