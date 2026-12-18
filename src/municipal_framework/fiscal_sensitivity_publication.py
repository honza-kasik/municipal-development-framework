"""Presentation of validated conditional fiscal sensitivities on the Czech web.

The section shows only admitted composition findings at the effective composition
horizon. Sensitivity variants are differences against the core fiscal scenario of the
same demographic scenario (never against the constant-population demographic baseline);
the two effect families are kept clearly separate. A static chart, exact tables and CSV
work without JavaScript; progressive controls select scenarios and variants.
"""

# ruff: noqa: E501
from __future__ import annotations

import html

from municipal_framework.fiscal_sensitivity import (
    CSV_FIELDS,
    build_fiscal_sensitivity_presentation,
    csv_row_for_entry,
    csv_rows_for_presentation,
)
from municipal_framework.publication_edition import table_html
from municipal_framework.publication_render import cz_compact, cz_number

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
    presentation = fiscal_sensitivity_data(context)
    if presentation.get("status") != "available":
        return None
    rows = csv_rows_for_presentation(presentation)
    if not rows:
        return None
    return CSV_FIELDS, rows


def _bar_geometry(entry, scale):
    """Shared diverging-bar geometry: positions map linearly around the zero axis."""
    if entry.get("bounded"):
        lower = float(entry.get("value_lower") or 0.0)
        upper = float(entry.get("value_upper") or 0.0)
        if lower > upper:
            lower, upper = upper, lower
        left = 50.0 + (lower / scale) * 50.0
        width = ((upper - lower) / scale) * 50.0
        sign_class = "is-bounded" + (" is-equal-bounds" if lower == upper else "")
    else:
        value = float(entry.get("value") or 0.0)
        left_value = min(0.0, value)
        right_value = max(0.0, value)
        left = 50.0 + (left_value / scale) * 50.0
        width = (right_value - left_value) / scale * 50.0
        sign_class = "is-exact " + (
            "is-positive" if value > 0 else ("is-negative" if value < 0 else "is-zero")
        )
    left = max(0.0, min(100.0, left))
    width = max(0.0, min(width, 100.0 - left))
    return left, width, sign_class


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


def _scenario_groups(presentation, scenario_id, selected_ids=None):
    for scenario in presentation.get("scenarios") or []:
        if scenario["id"] != scenario_id:
            continue
        groups = []
        for group in scenario.get("groups") or []:
            variants = [
                entry
                for entry in group.get("variants") or []
                if entry.get("available")
                and (selected_ids is None or entry.get("id") in selected_ids)
            ]
            if variants:
                groups.append((group, variants))
        return scenario, groups
    return None, []


def _bar_chart_html(
    presentation,
    scenario_id,
    selected_ids=None,
    *,
    title=None,
    element_id="fiscal-sensitivity-chart",
):
    scenario, groups = _scenario_groups(presentation, scenario_id, selected_ids)
    if scenario is None or not groups:
        return (
            f'<div class="fiscal-sensitivity-bars" id="{html.escape(element_id)}">'
            "<p>Pro zvolený scénář a výběr není dostupná žádná použitelná citlivostní "
            "varianta.</p></div>"
        )
    all_entries = [entry for _group, variants in groups for entry in variants]
    magnitudes = []
    for entry in all_entries:
        for key in ("value", "value_lower", "value_upper"):
            value = entry.get(key)
            if isinstance(value, (int, float)):
                magnitudes.append(abs(float(value)))
    scale = max(magnitudes) if magnitudes else 1.0
    if scale <= 0:
        scale = 1.0
    title_text = title or (
        f"Citlivosti modelovaných sdílených daňových příjmů – {scenario['label']}, "
        f"{presentation.get('first_fiscal_year')}–{presentation.get('horizon')} "
        f"({presentation.get('unit_label') or 'Kč'}, reálné ceny roku "
        f"{presentation.get('tax_base_year')})"
    )
    parts = [
        f'<div class="fiscal-sensitivity-chart" id="{html.escape(element_id)}">',
        f'<p class="fiscal-sensitivity-chart-title">{html.escape(title_text)}</p>',
    ]
    for group, variants in groups:
        basis = variants[0].get("comparison_basis") or group.get("comparison_basis")
        parts.append('<div class="fiscal-sensitivity-group">')
        parts.append(
            f'<h4>{html.escape(group.get("label") or variants[0].get("group_label") or "")}</h4>'
        )
        parts.append(
            '<p class="fiscal-sensitivity-basis"><strong>Srovnávací varianta:</strong> '
            f"{html.escape(str(basis or '—'))}</p>"
        )
        parts.append('<ul class="fiscal-sensitivity-bars" role="list">')
        for entry in variants:
            left_pct, width_pct, sign_class = _bar_geometry(entry, scale)
            display = _entry_amount(entry)
            aria = (
                f"{entry.get('assumption_label')}: {display}; srovnávací varianta: "
                f"{entry.get('comparison_basis')}"
            )
            parts.append(
                f'<li class="fiscal-sensitivity-bar-item" title="{html.escape(aria)}">'
                f'<span class="fiscal-sensitivity-bar-label">{html.escape(entry.get("assumption_label") or "")}</span>'
                f'<strong class="fiscal-sensitivity-bar-value">{html.escape(display)}</strong>'
                '<span class="fiscal-sensitivity-bar-track" aria-hidden="true">'
                '<span class="fiscal-sensitivity-zero-axis"></span>'
                f'<span class="fiscal-sensitivity-bar {sign_class}" '
                f'style="left:{left_pct:.4f}%;width:{max(0.0, width_pct):.4f}%"></span>'
                "</span></li>"
            )
        parts.append("</ul></div>")
    parts.append(
        '<p class="fiscal-sensitivity-chart-note">Sloupce ukazují rozdíl vůči základnímu '
        "fiskálnímu scénáři se stejným demografickým scénářem; nejde o součet s "
        "demografickým efektem vůči konstantní populaci. Kladný rozdíl znamená vyšší "
        "modelované sdílené daňové příjmy než srovnávací varianta, záporný nižší. "
        "Plný pruh označuje přesnou podmíněnou hodnotu; šrafovaný nebo ohraničený pruh "
        "označuje podmíněné rozpětí mezi uvedenými mezemi, nikoli jediné číslo.</p>"
    )
    parts.append("</div>")
    return "".join(parts)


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


def _controls_html(presentation):
    scenarios = presentation.get("scenarios") or []
    reference = presentation.get("reference_scenario")
    selected_scenario = next(
        (scenario for scenario in scenarios if scenario["id"] == reference),
        scenarios[0] if scenarios else None,
    )
    scenario_options = "".join(
        f'<option value="{html.escape(scenario["id"])}"'
        + (" selected" if reference == scenario["id"] else "")
        + f'>{html.escape(scenario["label"])} ({scenario["available_variant_count"]} variant)</option>'
        for scenario in scenarios
    )
    if selected_scenario is None:
        return ""
    scenario_label = selected_scenario["label"]
    available = selected_scenario["available_variant_count"]
    entry_count = selected_scenario["entry_count"]
    groups_html = []
    for group in selected_scenario.get("groups") or []:
        labels = []
        for entry in group.get("variants") or []:
            labels.append(
                '<label class="fiscal-sensitivity-variant-option">'
                f'<input type="checkbox" name="fiscal-sensitivity-variant" '
                f'value="{html.escape(str(entry.get("id") or ""))}" checked> '
                f'<span>{html.escape(entry.get("assumption_label") or "")}</span></label>'
            )
        groups_html.append(
            '<fieldset class="fiscal-sensitivity-group-fieldset">'
            f'<legend>{html.escape(group.get("label") or "")}</legend>'
            f'<p class="fiscal-sensitivity-panel-basis">{html.escape(group.get("comparison_basis") or "")}</p>'
            + "".join(labels)
            + "</fieldset>"
        )
    return (
        '<div class="fiscal-sensitivity-controls">'
        '<div class="fiscal-sensitivity-controls-main">'
        '<div class="fiscal-sensitivity-field">'
        '<label for="fiscal-sensitivity-scenario">Scénář</label>'
        f'<select id="fiscal-sensitivity-scenario" class="fiscal-sensitivity-scenario">{scenario_options}</select>'
        "</div>"
        '<button type="button" class="fiscal-sensitivity-variants-button" '
        'aria-expanded="false" aria-controls="fiscal-sensitivity-variants-panel">'
        "Vybrat citlivostní varianty</button>"
        "</div>"
        '<div id="fiscal-sensitivity-variants-panel" class="fiscal-sensitivity-variants-panel" hidden>'
        '<p class="fiscal-sensitivity-panel-note">Zaškrtněte varianty zobrazené v grafu '
        "a tabulce. Každá varianta se porovnává se základním fiskálním scénářem se "
        "stejným demografickým scénářem; varianty se mezi sebou nesčítají.</p>"
        + "".join(groups_html)
        + "</div>"
        "</div>"
        '<p class="fiscal-sensitivity-selection-status">'
        f'Zobrazen scénář <strong class="fiscal-sensitivity-scenario-name">{html.escape(scenario_label)}</strong> '
        '(<strong class="fiscal-sensitivity-scenario-count">1</strong> z '
        f'<strong>{presentation.get("scenario_count") or len(scenarios)}</strong> dostupných scénářů). '
        f'Pro tento scénář je k dispozici <strong class="fiscal-sensitivity-available-count">{available}</strong> '
        f'z <strong class="fiscal-sensitivity-entry-count">{entry_count}</strong> evidovaných variant; vybráno '
        f'<strong class="fiscal-sensitivity-selected-count">{available}</strong>. '
        f'Celkem je dostupných <strong>{presentation.get("total_available_variants") or 0}</strong> '
        "variant citlivostí."
        "</p>"
    )


def _explanation(context, slug, presentation):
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
        return ""
    horizon = presentation.get("horizon")
    first_year = presentation.get("first_fiscal_year")
    tax_year = presentation.get("tax_base_year")
    price_text = (
        f"reálné ceny roku {tax_year} (konstantní reálný daňový základ)"
        if tax_year is not None
        else "konstantní reálný daňový základ"
    )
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
            status=entry.get("consumption_status") or entry.get("status") or "conditional",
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
    if not sentences:
        return ""
    period_text = (
        f"{first_year}–{horizon}" if first_year is not None and horizon is not None else f"do roku {horizon}"
    )
    explanation = (
        '<div class="fiscal-sensitivity-explanation">'
        "<h3>Co výsledky znamenají</h3>"
        f"<p>Výchozí referenční scénář je <strong>{html.escape(scenario['label'])}</strong>; "
        f"uvedené rozdíly platí pro období {period_text}, jednotku Kč a cenovou bázi: "
        f"{html.escape(price_text)}. Všechny citlivosti jsou podmíněné rozdíly vůči "
        "základnímu fiskálnímu scénáři se stejným demografickým scénářem, ve kterém se "
        "mění pouze uvedený předpoklad. Kladný rozdíl znamená vyšší modelované sdílené "
        "daňové příjmy než srovnávací varianta, záporný rozdíl nižší. Demografický efekt "
        "vůči konstantní populaci je jiný pojem a s těmito citlivostmi se nesčítá.</p>"
        f"<p>{html.escape(' '.join(sentences))}</p>"
        '<p class="fiscal-sensitivity-explanation-note">Jde o podmíněné výsledky modelu '
        "sdílených daňových příjmů (RUD), nikoli o předpověď, právní nárok nebo rozpočet "
        "obce. Výdaje města, ostatní příjmy, daň z nemovitých věcí a změny legislativy "
        "mimo definované varianty tento model nepokrývá.</p>"
        "</div>"
    )
    return explanation


def build_fiscal_sensitivity_section(context, slug="fiskalni-scenare"):
    presentation = fiscal_sensitivity_data(context)
    if presentation.get("status") != "available":
        return (
            f'<section class="finding fiscal-sensitivity" id="{SECTION_ANCHOR}">'
            f"<h2>{html.escape(SECTION_TITLE)}</h2>"
            '<aside class="caveat" role="note"><p><strong>Důležité omezení</strong> '
            "Ověřené citlivosti pro efektivní horizont nejsou v tomto ověřeném "
            "běhu k dispozici. Chybějící hodnoty nejsou nahrazeny nulou a kumulativní "
            "hodnota za delší období se do kratší publikace nepřenáší.</p></aside>"
            "</section>"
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
    static_chart = _bar_chart_html(presentation, reference)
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
    controls = _controls_html(presentation)
    period_text = (
        f"{first_year}–{horizon}"
        if first_year is not None and horizon is not None
        else str(horizon)
    )
    price_text = (
        f"reálné ceny roku {tax_year} (konstantní reálný daňový základ)"
        if tax_year is not None
        else "konstantní reálný daňový základ"
    )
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
                    status=entry.get("consumption_status") or entry.get("status") or "bounded",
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
                status=entry.get("consumption_status") or entry.get("status") or "conditional",
                kind="finding_value",
                source_reference=entry.get("source_reference") or CSV_PATH,
                note=(
                    f"podmíněný rozdíl vůči základnímu fiskálnímu scénáři; období "
                    f"{period_text}; {price_text}; srovnávací varianta: "
                    f"{entry.get('comparison_basis')}"
                ),
            )
    explanation = _explanation(context, slug, presentation)
    unavailable_count = presentation.get("total_unavailable_variants") or 0
    unavailable_note = (
        f" V evidenci je navíc {unavailable_count} explicitně nedostupných variant; "
        "v tabulce jsou označené pomlčkou a v CSV prázdnou hodnotou, nikoli nulou."
        if unavailable_count
        else ""
    )
    body = (
        '<p class="fiscal-sensitivity-intro">Tato sekce ukazuje, jak citlivý je podmíněný '
        "výsledek modelu sdílených daňových příjmů obce na změněný předpoklad. "
        f"Zobrazený horizont je {period_text}; jednotka je {unit}; cenová báze: "
        f"{html.escape(price_text)}. Výchozí referenční demografický scénář je "
        f"<strong>{html.escape(scenario['label'])}</strong>; ostatní dostupné scénáře "
        "lze přímo vybrat. Všechny citlivosti jsou rozdílem vůči základnímu fiskálnímu "
        "scénáři se stejným demografickým scénářem, kde se mění pouze uvedený "
        "předpoklad; nejde o součet s demografickým efektem vůči konstantní populaci. "
        "Pro scénář konstantní populace nejsou školní a zaměstnanecké citlivosti "
        "modelovány, protože školní i zaměstnanecké vstupy jsou v něm již drženy na "
        "výchozí hodnotě; k dispozici jsou proto pouze citlivosti daňového základu a "
        "legislativního režimu."
        f"{html.escape(unavailable_note)}</p>"
        + controls
        + '<div class="fiscal-sensitivity-chart-layout">'
        + '<figure class="static-figure fiscal-sensitivity-static-figure">'
        + "<figcaption>"
        + html.escape(
            f"Citlivosti modelovaných sdílených daňových příjmů – {scenario['label']}, "
            f"{period_text} ({unit}, reálné ceny roku {tax_year})"
        )
        + ". Graf zobrazuje rozdíl vůči základnímu fiskálnímu scénáři se stejným "
        "demografickým scénářem; přesné hodnoty jsou v tabulce.</figcaption>"
        + static_chart
        + "</figure>"
        + '<div class="fiscal-sensitivity-interactive-chart" hidden></div>'
        + "</div>"
        + '<details class="fiscal-sensitivity-exact" open><summary>Zobrazit přesné hodnoty</summary>'
        + '<p class="fiscal-sensitivity-table-note">Tabulka obsahuje úplné přesné hodnoty '
        "pro zvolený scénář a výběr variant. Pomlčka znamená nedostupnou hodnotu, nikoli "
        "nulu; podmíněné rozpětí je uvedeno jako rozsah, nikoli jako jediné číslo.</p>"
        + f'<div class="fiscal-sensitivity-static-default">{default_table}</div>'
        + '<div class="fiscal-sensitivity-dynamic-values" hidden></div>'
        + "</details>"
        + '<p class="fiscal-sensitivity-downloads">'
        + f'<a href="{CSV_PATH}" download="fiskalni-citlivosti.csv">'
        + "Stáhnout CSV všech dostupných citlivostí</a>"
        + ' <span class="fiscal-sensitivity-csv-selection-wrap" hidden>'
        + '<a href="#" class="fiscal-sensitivity-csv-selection" download="fiskalni-citlivosti-vyber.csv">'
        + "Stáhnout CSV zvoleného výběru</a></span></p>"
        + '<details class="fiscal-sensitivity-all-values"><summary>Všechny scénáře '
        "a citlivostní varianty (přesné hodnoty bez JavaScriptu)</summary>"
        + all_table
        + "</details>"
        + explanation
        + '<aside class="caveat" role="note"><p><strong>Důležité omezení</strong> '
        "Jde o podmíněné výsledky modelu sdílených daňových příjmů (RUD), nikoli o "
        "předpověď, právní nárok, rozpočet obce nebo čistý fiskální přínos. Model "
        "nezahrnuje výdaje města, ostatní příjmy obce ani změny legislativy mimo "
        "definované varianty. Daňový základ je v základním scénáři držen v reálných "
        f"cenách roku {tax_year if tax_year is not None else 'rozhodného roku'}; "
        "citlivostní varianty přidávají pouze výslovně zvolený hypotetický růst. "
        "Kumulativní hodnoty jsou vztažené k efektivnímu horizontu a hodnoty za delším "
        "horizontem se do kratší publikace nepřenášejí.</p></aside>"
    )
    return (
        f'<section class="finding fiscal-sensitivity" id="{SECTION_ANCHOR}">'
        f"<h2>{html.escape(SECTION_TITLE)}</h2>{body}</section>"
    )


def build_fiscal_sensitivity_overview_card(context, index_slug="index"):
    presentation = fiscal_sensitivity_data(context)
    if presentation.get("status") != "available":
        return ""
    return (
        '<article class="overview-card fiscal-sensitivity-overview-card">'
        f'<h3><a href="fiskalni-scenare.html#{SECTION_ANCHOR}">'
        "Jak výsledek závisí na předpokladech?</a></h3>"
        "<p>Podívejte se, jak se podmíněné modelované sdílené daňové příjmy mění při "
        "jiném růstu daňového základu, legislativním režimu, školním kritériu a "
        "zaměstnanosti. Nejde o rozpočet obce ani o součet s demografickým efektem.</p>"
        '<p><a href="fiskalni-scenare.html#jak-vysledek-zavisi-na-predpokladech">'
        "Jak výsledek závisí na předpokladech?</a></p></article>"
    )
