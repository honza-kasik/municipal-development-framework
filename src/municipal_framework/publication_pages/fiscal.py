"""The fiscal page of a composed website."""

# ruff: noqa: E501

from __future__ import annotations

import html

from municipal_framework.fiscal_sensitivity_publication import (
    build_fiscal_sensitivity_section,
    fiscal_sensitivity_data,
    fiscal_sensitivity_public_payload,
)
from municipal_framework.publication_common import (
    DOMAIN_PAGES,
    PublicationContext,
    _caveat_box,
    _evidence_note,
    _format_cell,
    _method_note,
    _number,
    _scenario_glossary_link,
    _scope_box,
    _section,
    _status_label,
    _unavailable_note,
    _value_bars,
    fiscal_scenario_catalogue,
    scenario_label,
    table_html,
)


def build_fiscal_page(context: PublicationContext):
    slug, title = DOMAIN_PAGES["fiscal"]
    h = context.highlights.get("fiscal") or {}
    rows = h.get("horizon_summary") or []
    catalogue = fiscal_scenario_catalogue(context)
    body = [
        f"<h1>{html.escape(title)}</h1>",
        '<p class="lead">Podmíněné fiskální důsledky demografických scénářů podle '
        "ověřeného modelu sdílených daňových příjmů. Nejde o rozpočet obce ani o prognózu "
        "jejích celkových příjmů.</p>",
        _scope_box(context, "fiscal"),
        _scenario_glossary_link("scenare-fiskalni"),
    ]
    table_rows = []
    evidence_ids = []
    chart_rows = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        scenario = row.get("scenario")
        label = scenario_label(str(scenario or ""), "demography")
        statuses = row.get("metric_status") or {}
        usable = row.get("usable") is not False
        effect = _number(row.get("cumulative_demographic_effect_czk")) if usable else None
        cumulative_revenue = (
            _number(row.get("cumulative_revenue_czk"))
            if usable and (statuses.get("cumulative_revenue_czk") or {}).get("usable") is not False
            else None
        )
        baseline_revenue = (
            _number(row.get("cumulative_constant_population_baseline_revenue_czk"))
            if usable
            and (statuses.get("cumulative_constant_population_baseline_revenue_czk") or {}).get(
                "usable"
            )
            is not False
            else None
        )
        final_population = _number(row.get("final_population_input")) if usable else None
        table_rows.append(
            [
                label,
                _format_cell(row.get("first_year"), 0),
                _format_cell(row.get("last_year"), 0),
                _format_cell(final_population, 1),
                _format_cell(cumulative_revenue, 0),
                _format_cell(effect, 0),
                _format_cell(baseline_revenue, 0),
                _status_label(
                    row.get("fiscal_summary_status")
                    or statuses.get("cumulative_demographic_effect_czk", {}).get("status"),
                    row.get("consumption_status"),
                ),
            ]
        )
        ids = []
        for key in ("cumulative_demographic_effect_czk", "cumulative_revenue_czk"):
            entry = statuses.get(key) or {}
            if entry.get("evidence_id"):
                ids.append(entry["evidence_id"])
        if row.get("evidence_id"):
            ids.append(row["evidence_id"])
        if effect is not None and ids:
            context.add_claim(
                slug,
                "Kumulativní podmíněný fiskální efekt",
                f"Kumulativní demografický rozdíl RUD – {label}",
                evidence_ids=ids,
                value=effect,
                unit="CZK",
                status=row.get("consumption_status"),
            )
            evidence_ids.extend(ids)
        if effect is not None:
            chart_rows.append((label, effect, None, None, "conditional", ""))
        # Claims for every other reader-visible numeric cell in the horizon table.
        for key, field_label, unit, digits, value in (
            ("first_year", "První fiskální rok", "rok", 0, _number(row.get("first_year"))),
            ("last_year", "Poslední fiskální rok", "rok", 0, _number(row.get("last_year"))),
            ("final_population_input", "Vstupní populace na horizontu", "osob", 1, final_population),
            (
                "cumulative_revenue_czk",
                "Kumulativní podmíněné příjmy RUD",
                "CZK",
                0,
                cumulative_revenue,
            ),
            (
                "cumulative_constant_population_baseline_revenue_czk",
                "Kumulativní příjmy při konstantní populaci",
                "CZK",
                0,
                baseline_revenue,
            ),
        ):
            if value is None:
                continue
            context.defer_claim(
                slug,
                "Podmíněné fiskální scénáře",
                f"{field_label} – {label}",
                evidence_ids=[],
                value=value,
                unit=unit,
                status=row.get("consumption_status") or "conditional",
                kind="derived_scenario_linkage",
                source_reference=(
                    f"composition:manifest.highlights:fiscal:horizon_summary:{scenario}:{key}"
                ),
                numeric_check=False,
            )
    if table_rows:
        body.append(
            _section(
                "O kolik by se změnily sdílené daňové příjmy podle scénářů?",
                _value_bars(
                    "Kumulativní podmíněný rozdíl příjmů RUD vůči konstantní populaci (Kč)",
                    "Kč",
                    chart_rows,
                )
                + table_html(
                    "Podmíněné fiskální scénáře na efektivním horizontu",
                    [
                        ("Scénář", "text"),
                        ("První rok", "num"),
                        ("Poslední rok", "num"),
                        ("Vstupní populace", "num"),
                        ("Kumulativní příjmy (Kč)", "num"),
                        ("Kumulativní demografický rozdíl (Kč)", "num"),
                        ("Konstantní populace (Kč)", "num"),
                        ("Stav", "text"),
                    ],
                    table_rows,
                )
                + _evidence_note(evidence_ids)
                + _caveat_box(
                    "Kumulativní demografický rozdíl je rozdíl podmíněných příjmů z rozpočtového "
                    "určení daní vůči scénáři s konstantní populací za celý horizont. Není to celkový "
                    "rozpočet obce, čistý fiskální přínos ani právní nárok; zahrnuje jen sdílené "
                    "daňové příjmy podle použitého modelu. Prázdná hodnota znamená nedostupné, ne nulu."
                ),
                anchor="hlavni-vysledek",
            )
        )
    else:
        body.append(
            _unavailable_note("Podmíněné fiskální scénáře nejsou v tomto ověřeném běhu dostupné.")
        )
    fiscal_sensitivity_presentation = fiscal_sensitivity_data(context)
    body.append(build_fiscal_sensitivity_section(context, slug))
    if fiscal_sensitivity_presentation.get("status") == "available":
        context.page_datasets.setdefault(slug, {})["fiskalni_citlivosti"] = (
            fiscal_sensitivity_public_payload(context)
        )
    # Assumptions beside results
    catalogue_html = (
        f'<p class="scenario-family">Rodina scénářů: <strong>{html.escape(catalogue["family"])}</strong>. '
        "Scénáře kombinují demografické varianty s právním a daňovým rámcem; nejde o "
        "zákonné nároky ani zaručenou budoucí právní úpravu.</p>"
        + table_html(
            "Fiskální předpoklady a jejich charakter",
            [("Předpoklad", "text"), ("Hodnota", "text"), ("Charakter", "text")],
            catalogue.get("rows") or [],
        )
    )
    catalogue_html += "<h3>Společné předpoklady fiskálního modelu</h3>"
    if catalogue.get("assumptions"):
        catalogue_html += (
            "<ul>"
            + "".join(f"<li>{html.escape(item)}</li>" for item in catalogue["assumptions"])
            + "</ul>"
        )
    else:
        catalogue_html += _unavailable_note(
            "Podrobný seznam předpokladů fiskálního modelu není v ověřeném souboru parametrů "
            "k dispozici; předpoklady nejsou dopočítávány ani nahrazovány obecným tvrzením."
        )
    if catalogue.get("technical_rows"):
        catalogue_html += (
            '<details class="verification-details"><summary>Technické identifikátory právního režimu</summary>'
            + table_html(
                "Technické identifikátory právního rámce",
                [("Údaj", "text"), ("Hodnota", "text")],
                catalogue["technical_rows"],
            )
            + "</details>"
        )
    catalogue_html += _caveat_box(
        "Zvolené sazby a koeficienty posledního ověřeného právního režimu jsou pro budoucí roky "
        "drženy konstantní pouze jako podmíněný předpoklad, nikoli jako zaručená budoucí právní "
        "úprava. Daňový základ je v základním scénáři držen v reálných cenách rozhodného roku; "
        "citlivostní varianty přidávají pouze výslovně zvolený hypotetický růst. Ostatní příjmy "
        "obce, výdaje, investice a daň z nemovitých věcí nejsou součástí tohoto modelu."
    )
    body.append(_section("Fiskální scénáře a předpoklady", catalogue_html))
    legislation = h.get("legislation") or {}
    if legislation:
        verified = legislation.get("verified_period") or "—"
        if isinstance(verified, list):
            verified = " až ".join(map(str, verified))
        body.append(
            _section(
                "Legislativní předpoklad a citlivost",
                f"<p>Zvolený ověřený právní rámec: vyhláška č. "
                f"<strong>{html.escape(str(legislation.get('decree_number') or '—'))}</strong> "
                f"(ověřené období {html.escape(str(verified))}).</p>"
                "<p>Koeficienty a zákonné sazby tohoto ověřeného režimu jsou pro budoucí roky "
                "použity jako podmíněný předpoklad, nikoli jako garantovaný budoucí právní stav. "
                "Citlivost na předchozí ověřený režim je hypotetická ukázka vlivu legislativy.</p>"
                + _caveat_box(
                    "Budoucí právní úprava je podmíněný předpoklad, nikoli zaručený právní stav. "
                    "Výsledky nejsou čistým přínosem rozpočtu obce a nezahrnují všechny příjmy, "
                    "výdaje ani investiční rozhodnutí."
                ),
            )
        )
    baseline = h.get("finance_baseline") or {}
    if baseline:
        latest_actual = baseline.get("latest_actual") or {}
        body.append(
            _method_note(
                f"Fiskální model vychází z ověřené finanční báze: poslední skutečný rok "
                f"{latest_actual.get('year')}, daňový základ {h.get('tax_base_year')}, "
                f"horizont {h.get('first_fiscal_year')}–{context.effective_horizon or h.get('effective_horizon') or h.get('last_fiscal_year')}. "
                "Scénáře jsou podmíněné, nikoli prognózou nebo právním nárokem."
            )
        )
    return {
        "slug": slug,
        "title": title,
        "body": "".join(body),
        "summary": "Podmíněné fiskální důsledky demografických scénářů a jejich legislativní omezení.",
    }
