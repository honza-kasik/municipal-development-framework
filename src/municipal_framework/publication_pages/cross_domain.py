"""The cross domain page of a composed website."""

# ruff: noqa: E501

from __future__ import annotations

import html

from municipal_framework.publication_common import (
    CROSS_PAGE,
    DOMAIN_PAGES,
    PublicationContext,
    _capacity_static_requirement,
    _caveat_box,
    _domain_label,
    _evidence_note,
    _format_cell,
    _method_note,
    _number,
    _range_cs,
    _section,
    _unavailable_note,
    _unavailable_table_html,
    _year_from_value,
    scenario_label,
    table_html,
)

CONSISTENCY_CHECK_CS = {
    "municipality_identity": ("Identita obce", "Všechny vybrané domény popisují stejnou úřední obec."),
    "dependency_graph_and_contracts": ("Závislosti a kontrakty", "Vyšší domény používají kompatibilní ověřené podklady a kontrakty."),
    "domain_scope_completeness": ("Rozsah domén", "Požadované domény jsou zahrnuty nebo je jejich omezení výslovně uvedeno."),
    "population_demography_housing_same_date": ("Populace demografie a bydlení", "Ke stejnému datu roční bilance odpovídá populace v demografii a bydlení."),
    "population_finance_exposure_same_reference_date": ("Populace financí a demografie", "Počet obyvatel použitý ve financích odpovídá referenčnímu datu demografie."),
    "population_fiscal_demography_scenarios": ("Populace fiskálních scénářů", "Fiskální model vstupuje do každého scénáře se stejnou populací jako demografie."),
    "population_housing_demand_demography_scenarios": ("Populace scénářů bydlení", "Scénáře potřeby bydlení používají stejné populace jako demografie."),
    "population_fiscal_housing_demand_scenario_inputs": ("Společné vstupy scénářů", "Fiskální a bytové scénáře sdílejí stejný demografický scénář."),
    "scenario_identities_demography_fiscal": ("Identita demografie a fiskálních scénářů", "Scénáře jsou propojené shodným identifikátorem."),
    "scenario_identities_demography_housing_demand": ("Identita demografie a bytových scénářů", "Scénáře jsou propojené shodným identifikátorem."),
    "scenario_horizons": ("Horizont scénářů", "Všechny scénáře používají jednotný efektivní horizont."),
    "scenario_population_baseline": ("Výchozí populace scénářů", "Scénáře vycházejí ze stejné výchozí populace."),
    "statistical_units_and_denominators": ("Jednotky a jmenovatele", "Domácnosti, byty a obyvatelé zůstávají odlišnými jednotkami."),
    "census_vs_annual_reference_dates": ("Census a roční stav", "Březnové sčítání a roční stav k 31. 12. mají odlišná referenční data."),
    "historical_breaks_and_methodology": ("Historické zlomy", "Známé metodické a územní zlomy jsou výslovně uvedeny."),
    "monetary_price_base_assumptions": ("Cenová báze", "Nominální a reálné hodnoty se nemíchají; cenový základ je uveden."),
    "legislative_and_future_law_assumptions": ("Budoucí legislativa", "Budoucí právní režim je podmíněný předpoklad, nikoli zaručené právo."),
    "dependency_identity_compatibility": ("Identita podkladových běhů", "Použité běhy odpovídají zaznamenaným otiskům a inventářům."),
    "missing_rejected_limited_observations": ("Nedostupná a omezená pozorování", "Odmítnuté nebo nedostupné hodnoty jsou vyloučeny a nejsou nahrazeny nulou."),
    "spatial_dependency_identity_compatibility": ("Prostorové závislosti", "Prostorové domény používají shodné ověřené geometrické a plánovací běhy."),
    "spatial_source_dates_plan_effective_date_and_adapter_identity": ("Data zdrojů a plánovací adaptéry", "Referenční data, rozhodné datum plánu a identita adaptérů jsou uvedeny."),
    "spatial_capacity_stock_flow_and_bounds": ("Kapacitní tok zásoby a meze", "Hrubá kapacita, přesné hodnoty, meze a nedostupné hodnoty zůstávají oddělené."),
    "spatial_plan_geometry_and_regulatory_coverage": ("Geometrie plánu a regulace", "Dostupnost účinných ploch a pokrytí regulací je výslovně omezena."),
    "spatial_capacity_demand_scenario_horizon_compatibility": ("Srovnání kapacity a potřeby", "Srovnání se použije jen při shodném horizontu a vybraném scénáři potřeby bydlení."),
    "spatial_geospatial_artifacts_and_usability_metadata": ("Geoprostorové artefakty", "Mapové vrstvy mají ověřené kontrolní součty, souřadnicový systém a metadata."),
    "domain_scope_coverage": ("Pokrytí požadovaného rozsahu", "Požadovaný a skutečný rozsah jsou odděleně uvedeny."),
}

STATEMENT_MEANING_CS = {
    "additional_rud_revenue_is_not_net_municipal_fiscal_benefit": "Dodatečné příjmy z RUD nejsou čistým přínosem pro rozpočet obce: nezahrnují ostatní příjmy, výdaje ani úroky.",
    "conditional_housing_requirements_are_not_market_demand_or_legal_capacity": "Podmíněné požadavky na bydlení nejsou tržní poptávkou, finančně proveditelnou výstavbou ani právně dostupnou kapacitou.",
    "housing_demand_requirements_are_not_market_demand_or_satisfied_demand": "Požadavky na bydlení nejsou tržní poptávkou ani důkazem uspokojené poptávky.",
    "mapped_building_occupation_is_not_available_development_land": "Mapované zastavění budovami neznamená volný rozvojový pozemek.",
    "only_effective_validated_plan_areas_are_capacity_eligible_not_draft_or_superseded": "Do kapacity vstupují pouze účinné ověřené plánovací plochy; návrhy a překonané dokumenty nikoli.",
    "potential_resident_capacity_is_not_a_demographic_forecast_or_direct_fiscal_revenue_basis": "Potenciální rezidenční kapacita není demografickou prognózou ani přímým základem fiskálních příjmů.",
    "registered_cadastral_land_category_is_not_physical_land_cover_or_actual_land_use": "Registrované katastrální kategorie pozemků nejsou fyzickým pokryvem ani skutečným využitím území.",
    "registered_vfr_dwellings_are_not_occupied_dwellings_or_population": "Registrované byty ve VFR nejsou obydlenými byty ani počtem obyvatel.",
    "spatial_capacity_gross_new_build_additional_replacement_signed_net_exact_and_bounds_remain_distinct_and_conditional": "Hrubá nová kapacita, přesné dodatkové byty, nahrazení, podepsaná změna zásoby a meze zůstávají odlišnými podmíněnými pojmy.",
    "theoretical_or_conditional_capacity_is_not_guaranteed_delivery_or_construction_readiness": "Teoretická ani podmíněná kapacita není zaručenou dodávkou stavby ani stavební připraveností.",
    "verified_constraint_overlays_are_not_standalone_legal_prohibitions_or_analytical_assumption_deductions": "Ověřené překryvy omezení nejsou samostatným právním zákazem ani automatickou analytickou srážkou.",
}


def _scenario_legend_html(context):
    links = ['<a href="zdroje-metodika-a-omezeni.html#scenare">úplný katalog scénářů a předpokladů</a>']
    return (
        '<aside class="scenario-legend"><p><strong>Scénáře na této stránce:</strong> '
        "podmíněné varianty podle ověřených vstupů; nejsou předpovědí, pravděpodobností ani doporučením. "
        "Každý scénář má český název, význam a výchozí předpoklady; zdrojové identifikátory zůstávají v datech a registrech. "
        + " · ".join(links)
        + ".</p></aside>"
    )


def build_cross_domain_page(context: PublicationContext):
    slug = CROSS_PAGE
    title = "Souvislosti a scénáře"
    body = [
        f"<h1>{html.escape(title)}</h1>",
        '<p class="lead">Jak spolu souvisejí ověřené domény, které scénáře sdílejí stejný '
        "identifikátor a horizont a kde končí platnost jejich srovnání. Propojení scénářů "
        "nevyjadřuje kauzalitu ani strategické doporučení.</p>",
        _scenario_legend_html(context),
    ]
    linkage = context.scenario_linkage
    if linkage:
        has_demography = "demography" in context.domains
        has_fiscal = "fiscal" in context.domains
        has_housing = "housing-demand" in context.domains
        has_capacity = "spatial-capacity" in context.domains
        effective = _year_from_value(context.effective_horizon)
        # Keep only in-scope rows and present Czech scenario names in the main reading flow.
        scoped_rows = []
        for row in linkage:
            horizon = _year_from_value(row.get("horizon_year"))
            if effective is not None and horizon is not None and horizon > effective:
                continue
            if effective is not None and horizon is None:
                continue
            scoped_rows.append(row)
        ids = []
        if (has_demography or has_fiscal) and scoped_rows:
            columns = [("Scénář", "text"), ("Horizont", "num")]
            if has_demography:
                columns.append(("Populace na horizontu (osob)", "num"))
            if has_fiscal:
                columns.append(("Kumulativní demografický rozdíl RUD (Kč)", "num"))
            rows = []
            for row in scoped_rows:
                raw_scenario = str(row.get("scenario") or "")
                label = scenario_label(raw_scenario, "demography")
                line = [label, _format_cell(row.get("horizon_year"), 0)]
                if has_demography:
                    value = _number(row.get("demography_horizon_population"))
                    usable = row.get("demography_usable") is True and value is not None
                    line.append(_format_cell(value if usable else None, 1))
                    if usable and value is not None:
                        claim_ids = context.usable_evidence_ids([row.get("demography_evidence_id")])
                        ids.extend(claim_ids)
                        context.add_claim(
                            slug,
                            "Scénáře podle domén",
                            f"Populace na horizontu – scénář {label}",
                            evidence_ids=claim_ids,
                            value=value,
                            unit="osob",
                            status=row.get("demography_consumption_status"),
                            kind="finding_value" if claim_ids else "derived_scenario_linkage",
                            source_reference=(
                                ""
                                if claim_ids
                                else f"composition:scenario_linkage:{raw_scenario}:demography"
                            ),
                            numeric_check=bool(claim_ids),
                        )
                if has_fiscal:
                    value = _number(row.get("fiscal_cumulative_demographic_effect_czk"))
                    usable = row.get("fiscal_usable") is True and value is not None
                    line.append(_format_cell(value if usable else None, 0))
                    if usable and value is not None:
                        claim_ids = context.usable_evidence_ids([row.get("fiscal_evidence_id")])
                        ids.extend(claim_ids)
                        context.add_claim(
                            slug,
                            "Scénáře podle domén",
                            f"Kumulativní demografický rozdíl RUD – scénář {label}",
                            evidence_ids=claim_ids,
                            value=value,
                            unit="CZK",
                            status=row.get("fiscal_consumption_status"),
                            kind="finding_value" if claim_ids else "derived_scenario_linkage",
                            source_reference=(
                                ""
                                if claim_ids
                                else f"composition:scenario_linkage:{raw_scenario}:fiscal"
                            ),
                            numeric_check=bool(claim_ids),
                        )
                rows.append(line)
            if rows:
                body.append(
                    _section(
                        "Populace a podmíněný fiskální rozdíl podle scénářů",
                        table_html(
                            "Demografické scénáře, jejich populace na horizontu a podmíněný kumulativní "
                            "rozdíl příjmů RUD vůči konstantní populaci",
                            columns,
                            rows,
                        )
                        + _caveat_box(
                            "Kumulativní demografický rozdíl RUD je rozdíl podmíněných příjmů "
                            "z rozpočtového určení daní vůči konstantní populaci za celý horizont. "
                            "Nejde o celkový rozpočet obce, čistý fiskální přínos ani právní nárok."
                        ),
                    )
                )
        if has_housing and scoped_rows:
            rows = []
            for row in scoped_rows:
                raw_scenario = str(row.get("scenario") or "")
                label = scenario_label(raw_scenario, "demography")
                req = _number(row.get("housing_demand_additional_occupied_requirement"))
                gross = _number(row.get("housing_demand_cumulative_gross_new_construction"))
                usable = row.get("housing_demand_usable") is True
                rows.append(
                    [
                        label,
                        _format_cell(row.get("horizon_year"), 0),
                        _format_cell(req if usable else None, 1),
                        _format_cell(gross if usable else None, 1),
                    ]
                )
                if usable:
                    claim_ids = context.usable_evidence_ids([row.get("housing_demand_finding_id")])
                    ids.extend(claim_ids)
                    if req is not None:
                        context.add_claim(
                            slug,
                            "Scénáře podle domén",
                            f"Změna počtu potřebných obydlených bytů – scénář {label}",
                            evidence_ids=claim_ids,
                            value=req,
                            unit="bytů",
                            status=row.get("housing_demand_consumption_status"),
                            kind="derived_scenario_linkage",
                            source_reference=(
                                f"composition:scenario_linkage:{raw_scenario}:housing_demand"
                            ),
                            numeric_check=False,
                        )
            if rows:
                hd = context.highlights.get("housing-demand") or {}
                profile_label = scenario_label(
                    hd.get("baseline_profile") or "reference", "profile"
                )
                stock_label = scenario_label(
                    hd.get("baseline_stock_scenario") or "reference", "stock"
                )
                body.append(
                    _section(
                        "Podmíněné požadavky na bydlení podle scénářů",
                        f'<p class="scenario-family">Vybraný profil domácností: '
                        f"<strong>{html.escape(profile_label)}</strong>; vybraná zásoba bytů: "
                        f"<strong>{html.escape(stock_label)}</strong>.</p>"
                        + table_html(
                            "Podmíněná potřeba obydlených bytů a hrubá nová výstavba podle "
                            "demografických scénářů",
                            [
                                ("Scénář", "text"),
                                ("Horizont", "num"),
                                ("Změna počtu potřebných obydlených bytů", "num"),
                                ("Kumulativní hrubá nová výstavba (byty)", "num"),
                            ],
                            rows,
                        )
                        + _caveat_box(
                            "Změna počtu potřebných obydlených bytů je užší pojem než hrubá nová "
                            "výstavba: hrubá výstavba zahrnuje i náhradu zaniklých bytů, rezervu "
                            "a změny využití. Ani jeden z údajů není tržní poptávkou, finančně "
                            "proveditelnou výstavbou ani právně dostupnou kapacitou."
                        ),
                    )
                )
        if has_capacity:
            ch = context.highlights.get("spatial-capacity") or {}
            scenario_summary = ch.get("scenario_summary") or {}
            static_req = _capacity_static_requirement(context)
            if scenario_summary:
                rows = []
                for scenario in ("low", "central", "high"):
                    srow = scenario_summary.get(scenario) or {}
                    if not srow:
                        continue
                    entries = (ch.get("metric_status") or {}).get(scenario) or {}

                    def cap_cell(field, digits=0):
                        entry = entries.get(field) or {}
                        value = _number(srow.get(field))
                        if entry.get("usable") is False or value is None:
                            return "—"
                        return _format_cell(value, digits)

                    gross = _number(srow.get("gross_new_stock_capacity_dwellings"))
                    lower = _number(srow.get("additional_capacity_lower_bound"))
                    upper = _number(srow.get("additional_capacity_upper_bound"))
                    static_difference_value = (
                        static_req.get("static_difference")
                        if scenario == "central" and static_req.get("comparison_available")
                        else None
                    )
                    rows.append(
                        [
                            scenario_label(scenario, "capacity"),
                            cap_cell("gross_new_stock_capacity_dwellings"),
                            cap_cell("potential_additional_dwellings"),
                            _range_cs(_format_cell(lower, 0), _format_cell(upper, 0)),
                            _format_cell(static_difference_value, 0)
                            if static_difference_value is not None else "—",
                        ]
                    )
                    if gross is not None:
                        context.defer_claim(
                            slug,
                            "Statická kapacita (nezávislá na demografickém scénáři)",
                            f"Hrubá nová kapacita – {scenario_label(scenario, 'capacity')}",
                            evidence_ids=context.usable_evidence_ids(
                                [(entries.get("gross_new_stock_capacity_dwellings") or {}).get("evidence_id")]
                            ),
                            value=gross,
                            unit="bytů",
                            status="conditional",
                            kind="derived_scenario_linkage",
                            source_reference=f"composition:manifest.highlights:spatial-capacity:scenario_summary:{scenario}:gross_new_stock_capacity_dwellings",
                            numeric_check=False,
                        )
                if rows:
                    chosen = scenario_label("central", "capacity")
                    if static_req.get("comparison_available") and static_req.get("static_difference") is not None:
                        diff_value = static_req["static_difference"]
                        diff_ids = context.usable_evidence_ids(
                            static_req.get("difference_evidence_ids") or []
                        )
                        context.defer_claim(
                            slug,
                            "Statická rozvojová kapacita (nezávislá na demografickém scénáři)",
                            "Hrubá kapacita minus požadavek (statická kapacita, střední scénář)",
                            evidence_ids=diff_ids, value=diff_value, unit="bytů",
                            status="conditional", kind="derived_scenario_linkage",
                            source_reference=(
                                "composition:scenario_linkage:"
                                f"{static_req.get('reference_scenario')}:"
                                "spatial_capacity_gross_minus_remaining_gross_requirement_dwellings"
                            ),
                            numeric_check=False,
                        )
                    body.append(
                        _section(
                            "Statická rozvojová kapacita (nezávislá na demografickém scénáři)",
                            f'<p class="scenario-family">Statická kapacita vychází z účinných plánovacích ploch '
                            f"a nezávisí na zvoleném demografickém scénáři. Pro srovnání s potřebou bydlení "
                            f"je výslovně vybrán <strong>{html.escape(chosen)}</strong>; hodnoty nízkého "
                            "a vysokého scénáře jsou uvedeny jako citlivostní meze. Sloupec "
                            "„Hrubá kapacita minus požadavek“ náleží ke statické kapacitě středního "
                            "scénáře a modelovému požadavku za zbývající období; nejde o srovnání "
                            "za stejné období.</p>"
                            + table_html(
                                "Rozvojová kapacita podle kapacitních scénářů (byty)",
                                [
                                    ("Kapacitní scénář", "text"),
                                    ("Hrubá nová kapacita (byty)", "num"),
                                    ("Přesné dodatečné byty (pokud dostupné)", "num"),
                                    ("Meze dodatečných bytů (byty)", "text"),
                                    ("Hrubá kapacita minus požadavek (byty)", "num"),
                                ],
                                rows,
                            )
                            + _caveat_box(
                                "Hrubá nová kapacita, přesné dodatečné byty a intervalové meze "
                                "jsou odlišné pojmy. Meze nejsou přesná hodnota; kapacita není "
                                "právně dostupným pozemkem ani zaručenou dodávkou. Podrobnosti jsou na "
                                f'<a href="{DOMAIN_PAGES["spatial-capacity"][0]}.html">stránce '
                                "rozvojové kapacity</a>."
                            ),
                        )
                    )
            comparison_rows = []
            comparison_ids = []
            if (ch.get("comparison_row_count") or 0) > 0:
                for row in scoped_rows:
                    status = str(row.get("spatial_capacity_demand_comparison_status") or "")
                    if status != "conditional_demand_comparison":
                        continue
                    if str(row.get("horizon_year")) != str(context.effective_horizon):
                        continue
                    raw_scenario = str(row.get("scenario") or "")
                    label = scenario_label(raw_scenario, "demography")
                    values = {
                        "remaining_overlap_years": _number(
                            row.get("spatial_capacity_remaining_overlap_years")
                        ),
                        "remaining_gross": _number(
                            row.get(
                                "spatial_capacity_remaining_gross_new_construction_requirement"
                            )
                        ),
                        "deliverable": _number(
                            row.get("spatial_capacity_conditional_deliverable_gross_dwellings")
                        ),
                    }
                    comparison_rows.append(
                        [
                            label,
                            _format_cell(row.get("horizon_year"), 0),
                            _format_cell(values["remaining_overlap_years"], 2),
                            _format_cell(values["remaining_gross"], 1),
                            _format_cell(values["deliverable"], 1),
                        ]
                    )
                    evidence_pairs = (
                        (
                            "remaining_overlap_years",
                            "spatial_capacity_remaining_overlap_years_evidence_id",
                            "Zbývající překryv (roky)",
                            "let",
                            "spatial_capacity_remaining_overlap_years",
                        ),
                        (
                            "remaining_gross",
                            "spatial_capacity_remaining_gross_new_construction_requirement_evidence_id",
                            "Zbývající hrubý požadavek na výstavbu",
                            "bytů",
                            "spatial_capacity_remaining_gross_new_construction_requirement",
                        ),
                        (
                            "deliverable",
                            "spatial_capacity_conditional_deliverable_gross_dwellings_evidence_id",
                            "Podmíněně dodatelné hrubé byty",
                            "bytů",
                            "spatial_capacity_conditional_deliverable_gross_dwellings",
                        ),
                    )
                    for key, id_column, field_label, unit, field_name in evidence_pairs:
                        value = values[key]
                        if value is None:
                            continue
                        claim_ids = context.usable_evidence_ids([row.get(id_column)])
                        comparison_ids.extend(claim_ids)
                        context.defer_claim(
                            slug,
                            "Srovnání kapacity s podmíněnou potřebou bydlení",
                            f"{field_label} – scénář {label}",
                            evidence_ids=claim_ids,
                            value=value,
                            unit=unit,
                            status="conditional",
                            kind="derived_scenario_linkage",
                            source_reference=(
                                f"composition:scenario_linkage:{raw_scenario}:{field_name}"
                            ),
                            numeric_check=False,
                        )
                    ids.extend(
                        context.usable_evidence_ids(
                            [
                                row.get("spatial_capacity_gross_new_stock_dwellings_evidence_id"),
                                row.get("spatial_capacity_additional_lower_bound_evidence_id"),
                                row.get("spatial_capacity_additional_upper_bound_evidence_id"),
                            ]
                        )
                    )
                    comparison_ids.extend(
                        context.usable_evidence_ids(
                            [
                                row.get("spatial_capacity_remaining_overlap_years_evidence_id"),
                                row.get("spatial_capacity_remaining_gross_new_construction_requirement_evidence_id"),
                                row.get("spatial_capacity_conditional_deliverable_gross_dwellings_evidence_id"),
                            ]
                        )
                    )
            if comparison_rows:
                body.append(
                    _section(
                        "Srovnání vybraného kapacitního scénáře s podmíněnou potřebou bydlení",
                        f'<p class="scenario-family">Vybraný kapacitní scénář pro srovnání: '
                        f"<strong>{html.escape(scenario_label('central', 'capacity'))}</strong>. "
                        "Srovnání se použije pouze při shodném efektivním horizontu a odpovídajícím "
                        "validovaném scénáři potřeby bydlení.</p>"
                        + table_html(
                            "Srovnání podmíněného hrubého požadavku na výstavbu a podmíněně "
                            "dodatelných hrubých bytů ve zbývajícím překryvu horizontu",
                            [
                                ("Demografický scénář", "text"),
                                ("Horizont", "num"),
                                ("Zbývající překryv (roky)", "num"),
                                ("Zbývající hrubý požadavek (byty)", "num"),
                                ("Podmíněně dodatelné hrubé byty", "num"),
                            ],
                            comparison_rows,
                        )
                        + _evidence_note(sorted(set(comparison_ids or ids)))
                        + _caveat_box(
                            "Srovnání je podmíněné a platí jen pro vybraný validovaný scénář "
                            "potřeby bydlení, shodný horizont a platný řez po rozhodném datu "
                            "plánování. Srovnává pouze údaje za zbývající období; statická "
                            "kapacita a její rozdíl jsou uvedeny výše, nikoli jako srovnání za "
                            "stejné období. Přebytek kapacity není splněnou poptávkou, realizovanou "
                            "výstavbou ani důkazem dostatečné nabídky."
                        ),
                    )
                )
            elif ch.get("comparison_withheld_reason") or (ch.get("comparison_row_count") or 0) == 0:
                body.append(
                    _section(
                        "Srovnání kapacity s podmíněnou potřebou bydlení",
                        _unavailable_note(
                            "Srovnání kapacity s podmíněnou potřebou bydlení není pro tento "
                            "efektivní horizont a vybraný validovaný scénář použito; původní delší "
                            "srovnání se nepřenáší ani nepřepočítává. Statická kapacita výše zůstává "
                            "podmíněně použitelná."
                        ),
                    )
                )
        if ids:
            body.append(_evidence_note(sorted(set(ids))))
    # Reader-facing concise consistency summary; technical diagnostics stay collapsed.
    if context.consistency_checks:
        summary_rows = []
        technical_rows = []
        check_status_labels = {
            "consistent": "v pořádku",
            "limited": "omezeno s vysvětlením",
            "mismatch": "rozpor",
            "contradiction": "rozpor",
            "skipped": "nezkoumáno",
        }
        for check in context.consistency_checks:
            check_id = str(check.get("check_id") or "")
            title_cs, meaning_cs = CONSISTENCY_CHECK_CS.get(
                check_id, ("Mezidoménová kontrola", "Význam a podrobnosti jsou v ověření konzistence.")
            )
            status_raw = str(check.get("status") or "")
            result_cs = check_status_labels.get(
                status_raw, "stav uveden v ověření" if status_raw else "nezkoumáno"
            )
            if check.get("is_contradiction"):
                result_cs = "rozpor vyžadující vyloučení"
            summary_rows.append([title_cs, result_cs, meaning_cs])
            technical_rows.append(
                [
                    check_id,
                    ", ".join(_domain_label(domain) for domain in (check.get("domains") or [])),
                    status_raw or "—",
                    "ano" if check.get("is_contradiction") else "ne",
                    str(check.get("policy") or ""),
                ]
            )
        body.append(
            _section(
                "Kontrola konzistence mezi doménami",
                table_html(
                    "Souhrn kontrol konzistence",
                    [("Kontrola", "text"), ("Výsledek", "text"), ("Význam", "text")],
                    summary_rows,
                )
                + table_html(
                    "Co kontroly rozlišují",
                    [("Situace", "text"), ("Výklad", "text")],
                    [
                        [
                            "Skutečný rozpor",
                            "stejné datum, jednotka nebo identita si odporují; hodnoty se neslučují",
                        ],
                        [
                            "Legitimní metodický rozdíl",
                            "census k 26. 3. versus roční stav k 31. 12., územní a metodické zlomy, "
                            "nominální versus reálné ceny, různé právní režimy nebo smíšená data zdrojů",
                        ],
                    ],
                )
                + _method_note(
                    "Metodické rozdíly se nevynucují umělým sjednocením. Kontroly ověřují "
                    "slučitelnost publikace, nikoli kauzalitu mezi doménami."
                )
                + '<details class="verification-details"><summary>Technické diagnostické údaje '
                "kontrol (strojové kódy a pravidla)</summary>"
                + table_html(
                    "Technické diagnostické údaje kontrol konzistence",
                    [
                        ("Technický kód kontroly", "text"),
                        ("Domény", "text"),
                        ("Technický stav", "text"),
                        ("Rozpor", "text"),
                        ("Politika", "text"),
                    ],
                    technical_rows,
                )
                + '<p>Úplný strojový záznam je v '
                '<a href="publication-validation.json">publication-validation.json</a>.</p></details>',
            )
        )
    # interpretation boundaries from cross-domain findings (reader-facing meanings)
    boundaries = [
        finding
        for finding in context.findings_for("cross-domain", usable=True)
        if finding.get("kind") == "cross_domain_interpretation_boundary"
    ]
    if boundaries:
        rows = []
        ids = []
        technical = []
        for finding in sorted(boundaries, key=lambda item: str(item.get("statement_code"))):
            code = str(finding.get("statement_code") or "")
            meaning = STATEMENT_MEANING_CS.get(
                code, "Význam tohoto vymezení je uveden ve strukturovaném důkazu."
            )
            if [meaning] not in rows:
                rows.append([meaning])
            technical.append([code, meaning])
            ids.append(finding.get("id"))
        body.append(
            _section(
                "Meze interpretace",
                '<p>Co publikované výsledky neříkají a jak je správně číst:</p>'
                + "<ul>"
                + "".join(f"<li>{html.escape(row[0])}</li>" for row in rows)
                + "</ul>"
                + _evidence_note(ids)
                + '<details class="verification-details"><summary>Technické kódy vymezení</summary>'
                + table_html(
                    "Technické kódy a významy vymezení interpretace",
                    [("Kód vymezení", "text"), ("Význam", "text")],
                    technical,
                )
                + "</details>",
            )
        )
    # unavailable areas summary (human-readable)
    unavailable_html = _unavailable_table_html(context, limit=80)
    if unavailable_html:
        body.append(
            _section(
                "Výslovně nedostupné oblasti",
                unavailable_html,
            )
        )
    return {
        "slug": slug,
        "title": title,
        "body": "".join(body),
        "summary": "Mezidoménové scénáře, kontroly konzistence a meze interpretace.",
    }
