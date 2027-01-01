"""Presentation of validated conditional fiscal sensitivities on the Czech web.

The section shows only admitted composition findings at the effective composition
horizon. Sensitivity variants are differences against the core fiscal scenario of the
same demographic scenario (never against the constant-population demographic baseline);
the two effect families are kept clearly separate. A static chart, exact tables and CSV
work without JavaScript; progressive controls select scenarios and variants.
"""

# ruff: noqa: E501
from __future__ import annotations

from markupsafe import Markup

from municipal_framework import chart_components
from municipal_framework.fiscal_sensitivity import (
    CSV_FIELDS,
    build_fiscal_sensitivity_presentation,
    csv_row_for_entry,
    csv_rows_for_presentation,
)
from municipal_framework.page_templates import part
from municipal_framework.publication_edition import table_html
from municipal_framework.publication_parts import render_body
from municipal_framework.publication_render import cz_compact, cz_number
from municipal_framework.publication_values import csv_export
from municipal_framework.status_rules import Consumption, Coverage

SECTION_TITLE = "Jak výsledek závisí na předpokladech?"
SECTION_ANCHOR = "jak-vysledek-zavisi-na-predpokladech"
CSV_PATH = "data/fiskalni-citlivosti.csv"

GROUP_ORDER = (
    "tax_base_real_growth",
    "legislation",
    "school_criterion",
    "employment",
)


def _int_or_none(value):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _fiscal_meta(context):
    h = context.highlights.get("fiscal") or {}
    params = context.upstream_object("fiscal", "parameters.json") or {}
    validation = context.upstream_object("fiscal", "validation.json") or {}
    horizon = _int_or_none(context.effective_horizon)
    if horizon is None:
        horizon = _int_or_none(h.get("effective_horizon"))
    tax_base_year = (
        _int_or_none(h.get("tax_base_year"))
        or _int_or_none(params.get("tax_base_year"))
        or _int_or_none((validation.get("years") or {}).get("tax_base_year"))
    )
    first_fiscal_year = (
        _int_or_none(h.get("first_fiscal_year"))
        or _int_or_none(params.get("first_fiscal_year"))
        or _int_or_none((validation.get("years") or {}).get("first_fiscal_year"))
    )
    legislation = params.get("legislation") or h.get("legislation") or {}
    selected_regime_id = legislation.get("selected_regime_id") if isinstance(legislation, dict) else None
    return {
        "highlight": h,
        "parameters": params,
        "validation": validation,
        "horizon": horizon,
        "tax_base_year": tax_base_year,
        "first_fiscal_year": first_fiscal_year,
        "selected_regime_id": selected_regime_id,
        "legislation": legislation if isinstance(legislation, dict) else {},
    }


def fiscal_sensitivity_data(context):
    cached = getattr(context, "_fiscal_sensitivity_data", None)
    if cached is not None:
        return cached
    meta = _fiscal_meta(context)
    findings = [
        finding
        for finding in context.findings
        if finding.get("domain") == "fiscal"
        and finding.get("kind") == "conditional_sensitivity"
    ]
    presentation = build_fiscal_sensitivity_presentation(
        findings,
        effective_horizon=meta["horizon"],
        first_fiscal_year=meta["first_fiscal_year"],
        tax_base_year=meta["tax_base_year"],
        selected_regime_id=meta["selected_regime_id"],
    )
    presentation["selected_regime_id"] = meta["selected_regime_id"]
    context._fiscal_sensitivity_data = presentation
    return presentation


def fiscal_sensitivity_public_payload(context):
    presentation = fiscal_sensitivity_data(context)
    scenario_list = []
    for scenario in presentation.get("scenarios") or []:
        scenario_list.append(
            {
                "id": scenario["id"],
                "label": scenario["label"],
                "available_variant_count": scenario["available_variant_count"],
                "entry_count": scenario["entry_count"],
                "groups": [
                    {
                        "id": group["id"],
                        "group_id": group["group_id"],
                        "comparison_basis_key": group["comparison_basis_key"],
                        "label": group["label"],
                        "comparison_basis": group["comparison_basis"],
                        "variants": [
                            {
                                "id": variant.get("id"),
                                "assumption_value": variant.get("assumption_value"),
                                "assumption_label": variant.get("assumption_label"),
                                "group_id": variant.get("group_id"),
                                "group_label": variant.get("group_label"),
                                "effect_type": variant.get("effect_type"),
                                "sensitivity_dimension": variant.get("sensitivity_dimension"),
                                "comparison_basis": variant.get("comparison_basis"),
                                "comparison_basis_key": variant.get("comparison_basis_key"),
                                "value": variant.get("value"),
                                "value_lower": variant.get("value_lower"),
                                "value_upper": variant.get("value_upper"),
                                "bounded": variant.get("bounded"),
                                "available": variant.get("available"),
                                "status": variant.get("status"),
                                "consumption_status": variant.get("consumption_status"),
                                "unit": variant.get("unit"),
                                "price_basis": variant.get("price_basis"),
                                "price_base_year": variant.get("price_base_year"),
                                "first_year": variant.get("first_year"),
                                "last_year": variant.get("last_year"),
                                "aggregation_years": ";".join(
                                    str(year)
                                    for year in ((variant.get("aggregation") or {}).get("years") or [])
                                ),
                                "derived_from": ";".join(
                                    str(item) for item in (variant.get("derived_from") or [])
                                ),
                                "csv": csv_row_for_entry(variant),
                            }
                            for variant in group.get("variants") or []
                        ],
                    }
                    for group in scenario.get("groups") or []
                ],
            }
        )
    years = []
    if presentation.get("first_fiscal_year") is not None and presentation.get("horizon") is not None:
        years = list(range(presentation["first_fiscal_year"], presentation["horizon"] + 1))
    return {
        "status": presentation.get("status"),
        "reason": presentation.get("reason"),
        "horizon": presentation.get("horizon"),
        "first_fiscal_year": presentation.get("first_fiscal_year"),
        "tax_base_year": presentation.get("tax_base_year"),
        "price_basis": presentation.get("price_basis"),
        "unit": presentation.get("unit") or "CZK",
        "unit_label": presentation.get("unit_label") or "Kč",
        "reference_scenario": presentation.get("reference_scenario"),
        "scenario_count": presentation.get("scenario_count") or 0,
        "total_available_variants": presentation.get("total_available_variants") or 0,
        "total_unavailable_variants": presentation.get("total_unavailable_variants") or 0,
        "scenarios": scenario_list,
        "csv_fields": list(CSV_FIELDS),
        "years": years,
    }


def fiscal_sensitivity_csv_export(context):
    return csv_export(fiscal_sensitivity_data(context), CSV_FIELDS, csv_rows_for_presentation)


def _bar_marks(entry):
    """Marks on the shared axis: bounds as a range, exact values from zero."""
    if entry.get("bounded"):
        return [
            (float(entry.get("value_lower") or 0.0), float(entry.get("value_upper") or 0.0), "range")
        ]
    value = float(entry.get("value") or 0.0)
    return [(0.0, value, "second" if value < 0 else "main")] if value else []


def _format_czk(value):
    if value is None:
        return "—"
    return cz_number(value, 0, signed=True) + "\u00a0Kč"


def _entry_amount(entry):
    if not entry.get("available"):
        return "—"
    if entry.get("bounded"):
        return (
            f"{cz_number(entry.get('value_lower'), 0, signed=True)} až "
            f"{cz_number(entry.get('value_upper'), 0, signed=True)}\u00a0Kč"
        )
    return _format_czk(entry.get("value"))


def _status_text(entry):
    if not entry.get("available"):
        return "nedostupné"
    if entry.get("bounded"):
        return "podmíněné rozpětí"
    return "podmíněný odhad"


def _period_text(presentation):
    first_year, horizon = presentation.get("first_fiscal_year"), presentation.get("horizon")
    if first_year is None or horizon is None:
        return str(horizon)
    return f"{first_year}–{horizon}"


def _price_text(presentation):
    tax_year = presentation.get("tax_base_year")
    if tax_year is None:
        return "konstantní reálný daňový základ"
    return f"reálné ceny roku {tax_year} (konstantní reálný daňový základ)"


def _chart_groups(presentation, scenario_id):
    """Label, comparison basis and bars of every group with an available variant."""
    scenario = next(
        (item for item in presentation.get("scenarios") or [] if item["id"] == scenario_id), {}
    )
    groups = []
    for group in scenario.get("groups") or []:
        variants = [entry for entry in group.get("variants") or [] if entry.get("available")]
        if variants:
            groups.append((group, variants))
    entries = [entry for _group, variants in groups for entry in variants]
    magnitudes = [
        abs(float(entry[key]))
        for entry in entries
        for key in ("value", "value_lower", "value_upper")
        if isinstance(entry.get(key), (int, float))
    ]
    scale = max(magnitudes, default=0.0) or 1.0
    value_chars = max((len(_entry_amount(entry)) for entry in entries), default=0) + 1
    return [
        (
            group.get("label") or variants[0].get("group_label") or "",
            variants[0].get("comparison_basis") or group.get("comparison_basis") or "—",
            Markup(
                chart_components.bar_list(
                    [_chart_row(entry, scale) for entry in variants], value_chars
                )
            ),
        )
        for group, variants in groups
    ]


def _chart_row(entry, scale):
    amount = _entry_amount(entry)
    return chart_components.bar_row(
        entry.get("assumption_label") or "",
        chart_components.bar_line(_bar_marks(entry), amount, (-scale, scale)),
        title=(
            f"{entry.get('assumption_label')}: {amount}; srovnávací varianta: "
            f"{entry.get('comparison_basis')}"
        ),
    )


def _table_html(entries, caption, *, include_scenario=False):
    columns = []
    if include_scenario:
        columns.append(("Scénář", "text"))
    columns.extend(
        [
            ("Skupina citlivosti", "text"),
            ("Změněný předpoklad", "text"),
            ("Srovnávací varianta", "text"),
            ("Dopad na horizontu (Kč)", "num"),
            ("Stav", "text"),
        ]
    )
    rows = []
    for entry in entries:
        row = []
        if include_scenario:
            row.append(entry.get("scenario_label") or "—")
        row.extend(
            [
                entry.get("group_label") or "—",
                entry.get("assumption_label") or "—",
                entry.get("comparison_basis") or "—",
                _entry_amount(entry),
                _status_text(entry),
            ]
        )
        rows.append(row)
    return table_html(caption, columns, rows)


def _control_options(presentation, scenario):
    """Choices offered by the interactive controls; every variant is selected at first."""
    scenarios = presentation.get("scenarios") or []
    return {
        "scenarios": scenarios,
        "reference": presentation.get("reference_scenario"),
        "scenario_count": presentation.get("scenario_count") or len(scenarios),
        "available": scenario["available_variant_count"],
        "entry_count": scenario["entry_count"],
        "total_available": presentation.get("total_available_variants") or 0,
        "groups": [
            {
                "label": group.get("label") or "",
                "basis": group.get("comparison_basis") or "",
                "variants": [
                    (entry.get("id") or "", entry.get("assumption_label") or "")
                    for entry in group.get("variants") or []
                ],
            }
            for group in scenario.get("groups") or []
        ],
    }


def _explanation(context, slug, presentation):
    """Return one evidence-linked sentence for every variant of the reference scenario."""
    scenario_id = presentation.get("reference_scenario")
    scenario = next(
        (
            candidate
            for candidate in presentation.get("scenarios") or []
            if candidate["id"] == scenario_id
        ),
        None,
    )
    if scenario is None:
        return []
    horizon = presentation.get("horizon")
    first_year = presentation.get("first_fiscal_year")
    price_text = _price_text(presentation)
    sentences = []

    def claim_value(entry, value, label_suffix=""):
        finding_id = entry.get("id")
        if not finding_id or value is None:
            return
        context.add_claim(
            slug,
            SECTION_TITLE,
            f"{entry.get('assumption_label')} – {scenario['label']} ({horizon}) {label_suffix}".strip(),
            evidence_ids=[finding_id],
            value=float(value),
            unit="CZK",
            status=entry.get("consumption_status") or entry.get("status") or Consumption.CONDITIONAL,
            source_reference=entry.get("source_reference")
            or f"upstream:fiscal:sensitivity.csv:scenario={scenario_id}:assumption={entry.get('assumption_value')}",
            note=(
                "podmíněný rozdíl vůči základnímu fiskálnímu scénáři se stejným "
                f"demografickým scénářem; období {first_year}–{horizon}; {price_text}"
            ),
        )

    def describe(entry):
        label = entry.get("assumption_label") or entry.get("assumption_value")
        if entry.get("bounded"):
            lower = entry.get("value_lower")
            upper = entry.get("value_upper")
            if lower is None or upper is None:
                return None
            claim_value(entry, lower, "dolní mez rozpětí")
            claim_value(entry, upper, "horní mez rozpětí")
            return (
                f"Varianta „{label}“ má podmíněné rozpětí od "
                f"{cz_compact(lower, money=True, signed=True)} do "
                f"{cz_compact(upper, money=True, signed=True)} Kč."
            )
        value = entry.get("value")
        if value is None:
            return None
        claim_value(entry, value)
        display = cz_compact(value, money=True, signed=True) + " Kč"
        group = entry.get("group_id")
        if group == "tax_base_real_growth":
            basis = "proti základnímu scénáři s 0% růstem daňového základu"
        elif group == "legislation":
            basis = (
                "proti základnímu scénáři se stávajícím ověřeným právním režimem"
            )
        elif group == "school_criterion":
            basis = (
                "proti základnímu scénáři se školním kritériem škálovaným podle věku 6–14"
            )
        elif group == "employment":
            basis = (
                "proti základnímu scénáři s počtem zaměstnanců drženým na výchozí hodnotě"
            )
        else:
            basis = "proti základnímu fiskálnímu scénáři se stejným demografickým scénářem"
        return f"Varianta „{label}“ by znamenala rozdíl {display} {basis}."

    for group in scenario.get("groups") or []:
        for entry in group.get("variants") or []:
            sentence = describe(entry)
            if sentence:
                sentences.append(sentence)
    return sentences


def build_fiscal_sensitivity_section(context, slug="fiskalni-scenare"):
    presentation = fiscal_sensitivity_data(context)
    if presentation.get("status") != Coverage.AVAILABLE:
        return render_body(
            "fiscal_sensitivity.html",
            available=False,
            anchor=SECTION_ANCHOR,
            title=SECTION_TITLE,
        )
    scenarios = presentation.get("scenarios") or []
    reference = presentation.get("reference_scenario")
    scenario = next(
        (item for item in scenarios if item["id"] == reference), scenarios[0]
    )
    horizon = presentation.get("horizon")
    first_year = presentation.get("first_fiscal_year")
    tax_year = presentation.get("tax_base_year")
    unit = presentation.get("unit_label") or "Kč"
    entries = presentation.get("variants") or []
    reference_entries = [
        entry for entry in entries if entry.get("scenario") == reference
    ]
    all_entries = entries
    default_table = _table_html(
        reference_entries,
        f"Citlivosti – přesné hodnoty pro scénář {scenario['label']} "
        f"({first_year}–{horizon}, {unit}, reálné ceny roku {tax_year})",
    )
    all_table = _table_html(
        all_entries,
        f"Všechny scénáře a citlivostní varianty – přesné hodnoty na efektivním horizontu "
        f"{horizon} ({unit}, období {first_year}–{horizon}, reálné ceny roku {tax_year})",
        include_scenario=True,
    )
    period_text = _period_text(presentation)
    price_text = _price_text(presentation)
    # Claims for every admitted variant shown in the full table and CSV.
    figure_ids = []
    for entry in all_entries:
        finding_id = entry.get("id")
        if entry.get("available") and finding_id:
            figure_ids.append(finding_id)
    context.defer_claim(
        slug,
        SECTION_TITLE,
        "Graf a přesné tabulky citlivostí fiskálního modelu",
        kind="figure_dataset",
        evidence_ids=list(dict.fromkeys(figure_ids)),
        source_reference=f"assets/data/fiskalni_citlivosti.json; {CSV_PATH}",
        note=(
            "Hodnoty grafu, tabulek a CSV odpovídají admitted fiskálním sensitivity "
            "findings na efektivním horizontu; varianty se mezi sebou ani s demografickým "
            "efektem nesčítají."
        ),
    )
    for entry in all_entries:
        finding_id = entry.get("id")
        if not entry.get("available") or not finding_id:
            continue
        prefix = (
            f"{entry.get('scenario_label')} – {entry.get('group_label')} – "
            f"{entry.get('assumption_label')}"
        )
        if entry.get("bounded"):
            for key, suffix in (("value_lower", "dolní mez"), ("value_upper", "horní mez")):
                value = entry.get(key)
                if value is None:
                    continue
                context.defer_claim(
                    slug,
                    SECTION_TITLE,
                    f"{prefix} ({suffix}, {horizon})",
                    evidence_ids=[finding_id],
                    value=float(value),
                    unit="CZK",
                    status=entry.get("consumption_status") or entry.get("status") or Consumption.BOUNDED,
                    kind="bounded_value",
                    source_reference=entry.get("source_reference") or CSV_PATH,
                    note=(
                        f"podmíněné rozpětí; období {period_text}; {price_text}; "
                        f"srovnávací varianta: {entry.get('comparison_basis')}"
                    ),
                )
        else:
            value = entry.get("value")
            if value is None:
                continue
            context.defer_claim(
                slug,
                SECTION_TITLE,
                f"{prefix} ({horizon})",
                evidence_ids=[finding_id],
                value=float(value),
                unit="CZK",
                status=entry.get("consumption_status") or entry.get("status") or Consumption.CONDITIONAL,
                kind="finding_value",
                source_reference=entry.get("source_reference") or CSV_PATH,
                note=(
                    f"podmíněný rozdíl vůči základnímu fiskálnímu scénáři; období "
                    f"{period_text}; {price_text}; srovnávací varianta: "
                    f"{entry.get('comparison_basis')}"
                ),
            )
    return render_body(
        "fiscal_sensitivity.html",
        available=True,
        anchor=SECTION_ANCHOR,
        title=SECTION_TITLE,
        scenario=scenario["label"],
        first_year=first_year,
        horizon=horizon,
        period=period_text,
        prices=price_text,
        tax_year=tax_year,
        unit=unit,
        unavailable_count=presentation.get("total_unavailable_variants") or 0,
        options=_control_options(presentation, scenario),
        chart=_chart_groups(presentation, reference),
        default_table=Markup(default_table),
        all_table=Markup(all_table),
        csv_path=CSV_PATH,
        sentences=_explanation(context, slug, presentation),
    )


def build_fiscal_sensitivity_overview_card(context, index_slug="index"):
    presentation = fiscal_sensitivity_data(context)
    if presentation.get("status") != Coverage.AVAILABLE:
        return ""
    return part("fiscal_sensitivity", SECTION_ANCHOR, source="overview_cards.html")
