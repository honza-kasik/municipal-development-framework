"""Checks between domains and the limits of interpretation, for the page on data and method.

The text is in ``templates/method_checks.html``.
"""

# ruff: noqa: E501

from __future__ import annotations

from municipal_framework.publication_common import _domain_label
from municipal_framework.status_rules import Check

CHECK_STATUS_CS = {
    Check.CONSISTENT: "v pořádku",
    "limited": "omezeno s vysvětlením",
    Check.MISMATCH: "rozpor",
    "contradiction": "rozpor",
    "skipped": "nezkoumáno",
}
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

NOT_EXPLAINED = "K tomuto kódu zatím nemáme vysvětlení."
STATEMENT_MEANING_CS = {
    "school_age_residents_are_not_pupils_and_age_structure_is_not_service_demand": "Počet dětí ve školním věku není počet žáků a věkové složení neříká, kolik lidí bude služby opravdu využívat.",
    "overlapping_age_groups_are_not_additive_totals": "Některé věkové skupiny se překrývají, proto je nelze sčítat.",
    "age_composition_groups_are_conditional_scenario_residents_not_observed_future_structure": "Věkové skupiny v budoucích letech jsou výsledkem podmíněných scénářů, ne skutečně zjištěným složením obyvatel.",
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


def consistency_checks(checks):
    """Result of every check for readers and its codes for a technical review."""
    if not checks:
        return None
    summary, technical = [], []
    for check in checks:
        check_id, status = str(check.get("check_id") or ""), str(check.get("status") or "")
        title, meaning = CONSISTENCY_CHECK_CS.get(
            check_id, ("Mezidoménová kontrola", "Význam a podrobnosti jsou v ověření konzistence.")
        )
        result = CHECK_STATUS_CS.get(status, "stav uveden v ověření" if status else "nezkoumáno")
        contradiction = check.get("is_contradiction")
        summary.append([title, "rozpor vyžadující vyloučení" if contradiction else result, meaning])
        technical.append([
            check_id,
            ", ".join(_domain_label(domain) for domain in check.get("domains") or []),
            status or "—",
            "ano" if contradiction else "ne",
            str(check.get("policy") or ""),
        ])
    return {"summary": summary, "technical": technical}


def interpretation_boundaries(context):
    """What the published results do not say."""
    findings = sorted(
        (
            finding
            for finding in context.findings_for("cross-domain", usable=True)
            if finding.get("kind") == "cross_domain_interpretation_boundary"
        ),
        key=lambda item: str(item.get("statement_code")),
    )
    if not findings:
        return None
    technical = []
    for finding in findings:
        code = str(finding.get("statement_code") or "")
        technical.append([code, STATEMENT_MEANING_CS.get(
            code, NOT_EXPLAINED
        )])
    return {
        "meanings": list(dict.fromkeys(
            meaning for _code, meaning in technical if meaning != NOT_EXPLAINED
        )),
        "technical": technical,
        "evidence_ids": [finding.get("id") for finding in findings],
    }
