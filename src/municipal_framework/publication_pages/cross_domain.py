"""The page on links between domains; its text is in ``templates/cross_domain.html``."""

# ruff: noqa: E501

from __future__ import annotations

from markupsafe import Markup

from municipal_framework.publication_common import (
    CROSS_PAGE,
    DOMAIN_PAGES,
    PublicationContext,
    _capacity_static_requirement,
    _domain_label,
    _format_cell,
    _number,
    _range_cs,
    _unavailable_table_html,
    _year_from_value,
    scenario_label,
)
from municipal_framework.publication_pages import (
    demography_scenarios,
    fiscal_yearly,
    housing_demand,
)
from municipal_framework.publication_parts import render_body
from municipal_framework.publication_values import usable_number

SCENARIO_CLAIMS = "Scénáře podle domén"
CHECK_STATUS_CS = {
    "consistent": "v pořádku",
    "limited": "omezeno s vysvětlením",
    "mismatch": "rozpor",
    "contradiction": "rozpor",
    "skipped": "nezkoumáno",
}
# (column of the linkage, name in the claim register, unit, decimals)
COMPARISON_FIELDS = (
    ("spatial_capacity_remaining_overlap_years", "Zbývající překryv (roky)", "let", 2),
    ("spatial_capacity_remaining_gross_new_construction_requirement",
     "Zbývající hrubý požadavek na výstavbu", "bytů", 1),
    ("spatial_capacity_conditional_deliverable_gross_dwellings",
     "Podmíněně dodatelné hrubé byty", "bytů", 1),
)
STATIC_CAPACITY_EVIDENCE = (
    "spatial_capacity_gross_new_stock_dwellings_evidence_id",
    "spatial_capacity_additional_lower_bound_evidence_id",
    "spatial_capacity_additional_upper_bound_evidence_id",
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


def _rows_in_scope(context):
    """Linkage rows up to the horizon of the publication."""
    effective = _year_from_value(context.effective_horizon)
    if effective is None:
        return list(context.scenario_linkage)
    return [
        row
        for row in context.scenario_linkage
        if (horizon := _year_from_value(row.get("horizon_year"))) is not None
        and horizon <= effective
    ]


def _scenario_name(row):
    return scenario_label(str(row.get("scenario") or ""), "demography")


def _scenario_value(context, row, column, domain, label, unit, evidence_ids):
    """A usable value of one domain in a linkage row, registered as a claim."""
    value = _number(row.get(column))
    if row.get(f"{domain}_usable") is not True or value is None:
        return None
    ids = context.usable_evidence_ids([row.get(f"{domain}_evidence_id")])
    evidence_ids.extend(ids)
    context.add_claim(
        CROSS_PAGE, SCENARIO_CLAIMS, f"{label} – scénář {_scenario_name(row)}",
        evidence_ids=ids, value=value, unit=unit,
        status=row.get(f"{domain}_consumption_status"),
        kind="finding_value" if ids else "derived_scenario_linkage",
        source_reference=(
            "" if ids else f"composition:scenario_linkage:{row.get('scenario') or ''}:{domain}"
        ),
        numeric_check=bool(ids),
    )
    return value


def _population_and_revenue(context, scoped_rows, evidence_ids):
    """Population and the conditional tax-sharing difference of every scenario."""
    fields = [
        field
        for domain, field in (
            ("demography", ("demography_horizon_population", "demography",
                            "Populace na horizontu", "osob", 1)),
            ("fiscal", ("fiscal_cumulative_demographic_effect_czk", "fiscal",
                        "Kumulativní demografický rozdíl RUD", "CZK", 0)),
        )
        if domain in context.domains
    ]
    if not fields or not scoped_rows:
        return None
    rows = [
        [_scenario_name(row), _format_cell(row.get("horizon_year"), 0)]
        + [
            _format_cell(
                _scenario_value(context, row, column, domain, label, unit, evidence_ids), digits
            )
            for column, domain, label, unit, digits in fields
        ]
        for row in scoped_rows
    ]
    headings = {"osob": "osob", "CZK": "Kč"}
    return {
        "columns": [("Scénář", "text"), ("Horizont", "num")]
        + [(f"{label} ({headings[unit]})", "num") for _c, _d, label, unit, _n in fields],
        "rows": rows,
    }


def _housing_requirements(context, scoped_rows, evidence_ids):
    """Conditional need for occupied dwellings and new construction of every scenario."""
    if "housing-demand" not in context.domains or not scoped_rows:
        return None
    rows = []
    for row in scoped_rows:
        usable = row.get("housing_demand_usable") is True
        needed, gross = (
            _number(row.get(column)) if usable else None
            for column in ("housing_demand_additional_occupied_requirement",
                           "housing_demand_cumulative_gross_new_construction")
        )
        rows.append([
            _scenario_name(row), _format_cell(row.get("horizon_year"), 0),
            _format_cell(needed, 1), _format_cell(gross, 1),
        ])
        if not usable:
            continue
        ids = context.usable_evidence_ids([row.get("housing_demand_finding_id")])
        evidence_ids.extend(ids)
        if needed is not None:
            context.add_claim(
                CROSS_PAGE, SCENARIO_CLAIMS,
                f"Změna počtu potřebných obydlených bytů – scénář {_scenario_name(row)}",
                evidence_ids=ids, value=needed, unit="bytů",
                status=row.get("housing_demand_consumption_status"),
                kind="derived_scenario_linkage",
                source_reference=(
                    f"composition:scenario_linkage:{row.get('scenario') or ''}:housing_demand"
                ),
                numeric_check=False,
            )
    highlight = context.highlights.get("housing-demand") or {}
    return {
        "rows": rows,
        "profile": scenario_label(highlight.get("baseline_profile") or "reference", "profile"),
        "stock": scenario_label(highlight.get("baseline_stock_scenario") or "reference", "stock"),
    }


def _courses(context):
    """Links from each table to the course by year; only to charts that the pages built before really have."""
    explorers = (
        ("demography", "počet obyvatel", demography_scenarios.DATASET),
        ("housing-demand", "potřeba bytů", housing_demand.DATASET),
    )
    links = {}
    for domain, label, dataset in explorers:
        slug = DOMAIN_PAGES[domain][0]
        if dataset in context.page_datasets.get(slug, {}):
            links[domain] = (label, f"{slug}.html#explorer-{dataset}")
    if "fiscal" in context.domains and fiscal_yearly.has_course(context):
        slug = DOMAIN_PAGES["fiscal"][0]
        links["fiscal"] = ("rozdíl příjmů", f"{slug}.html#{fiscal_yearly.ANCHOR}")
    tables = {"scenarios": ("demography", "fiscal"), "housing": ("housing-demand",)}
    return {
        table: [links[domain] for domain in domains if domain in links]
        for table, domains in tables.items()
    }


def _capacity_row(context, highlight, scenario, difference):
    """Capacity of one scenario; ``difference`` belongs to the central one only."""
    values = (highlight.get("scenario_summary") or {}).get(scenario) or {}
    entries = (highlight.get("metric_status") or {}).get(scenario) or {}
    label = scenario_label(scenario, "capacity")

    def shown(field):
        return _format_cell(usable_number(values, entries, field), 0)

    field = "gross_new_stock_capacity_dwellings"
    gross = _number(values.get(field))
    if gross is not None:
        context.defer_claim(
            CROSS_PAGE, "Statická kapacita (nezávislá na demografickém scénáři)",
            f"Hrubá nová kapacita – {label}",
            evidence_ids=context.usable_evidence_ids(
                [(entries.get(field) or {}).get("evidence_id")]
            ),
            value=gross, unit="bytů", status="conditional", kind="derived_scenario_linkage",
            source_reference=(
                f"composition:manifest.highlights:spatial-capacity:scenario_summary:{scenario}:{field}"
            ),
            numeric_check=False,
        )
    bounds = [
        _format_cell(_number(values.get(f"additional_capacity_{side}_bound")), 0)
        for side in ("lower", "upper")
    ]
    return [
        label, shown(field), shown("potential_additional_dwellings"), _range_cs(*bounds),
        _format_cell(difference if scenario == "central" else None, 0),
    ]


def _static_capacity(context, highlight):
    """Capacity of the plan by scenario; it does not depend on a population scenario."""
    summary = highlight.get("scenario_summary") or {}
    static = _capacity_static_requirement(context)
    difference = static.get("static_difference") if static.get("comparison_available") else None
    rows = [
        _capacity_row(context, highlight, scenario, difference)
        for scenario in ("low", "central", "high")
        if summary.get(scenario)
    ]
    if rows and difference is not None:
        context.defer_claim(
            CROSS_PAGE, "Statická rozvojová kapacita (nezávislá na demografickém scénáři)",
            "Hrubá kapacita minus požadavek (statická kapacita, střední varianta)",
            evidence_ids=context.usable_evidence_ids(static.get("difference_evidence_ids") or []),
            value=difference, unit="bytů", status="conditional", kind="derived_scenario_linkage",
            source_reference=(
                f"composition:scenario_linkage:{static.get('reference_scenario')}:"
                "spatial_capacity_gross_minus_remaining_gross_requirement_dwellings"
            ),
            numeric_check=False,
        )
    return rows


def _comparison_row(context, row):
    """Requirement and deliverable dwellings of one scenario in the remaining years."""
    shown = []
    for column, label, unit, digits in COMPARISON_FIELDS:
        value = _number(row.get(column))
        shown.append(_format_cell(value, digits))
        if value is None:
            continue
        context.defer_claim(
            CROSS_PAGE, "Srovnání kapacity s podmíněnou potřebou bydlení",
            f"{label} – scénář {_scenario_name(row)}",
            evidence_ids=context.usable_evidence_ids([row.get(f"{column}_evidence_id")]),
            value=value, unit=unit, status="conditional", kind="derived_scenario_linkage",
            source_reference=f"composition:scenario_linkage:{row.get('scenario') or ''}:{column}",
            numeric_check=False,
        )
    return [_scenario_name(row), _format_cell(row.get("horizon_year"), 0), *shown]


def _capacity_comparison(context, highlight, scoped_rows, evidence_ids):
    """Capacity against the conditional requirement, only for the horizon of the publication."""
    if not (highlight.get("comparison_row_count") or 0) > 0:
        return None
    rows, compared_ids = [], []
    for row in scoped_rows:
        if row.get("spatial_capacity_demand_comparison_status") != "conditional_demand_comparison":
            continue
        if str(row.get("horizon_year")) != str(context.effective_horizon):
            continue
        rows.append(_comparison_row(context, row))
        compared_ids.extend(context.usable_evidence_ids(
            [row.get(f"{column}_evidence_id") for column, *_rest in COMPARISON_FIELDS]
        ))
        evidence_ids.extend(context.usable_evidence_ids(
            [row.get(column) for column in STATIC_CAPACITY_EVIDENCE]
        ))
    return {"rows": rows, "evidence_ids": compared_ids or list(evidence_ids)} if rows else None


def _linkage(context):
    """Scenarios that several domains share, or ``None`` when no domain has scenarios."""
    if not context.scenario_linkage:
        return None
    scoped_rows, evidence_ids = _rows_in_scope(context), []
    linkage = {
        "scenarios": _population_and_revenue(context, scoped_rows, evidence_ids),
        "housing": _housing_requirements(context, scoped_rows, evidence_ids),
        "capacity": None, "comparison": None, "comparison_withheld": False,
        "compared_capacity": scenario_label("central", "capacity"),
        "evidence_ids": evidence_ids,
    }
    if "spatial-capacity" in context.domains:
        highlight = context.highlights.get("spatial-capacity") or {}
        linkage["capacity"] = _static_capacity(context, highlight)
        linkage["comparison"] = _capacity_comparison(
            context, highlight, scoped_rows, evidence_ids
        )
        linkage["comparison_withheld"] = bool(
            highlight.get("comparison_withheld_reason")
            or not highlight.get("comparison_row_count")
        )
    return linkage


def _consistency_checks(checks):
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


def _interpretation_boundaries(context):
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
            code, "Význam tohoto vymezení je uveden ve strukturovaném důkazu."
        )])
    return {
        "meanings": list(dict.fromkeys(meaning for _code, meaning in technical)),
        "technical": technical,
        "evidence_ids": [finding.get("id") for finding in findings],
    }


def cross_domain_page(context: PublicationContext) -> dict:
    """Values for the template; every published value is registered as a claim."""
    return {
        "title": "Souvislosti a scénáře",
        "capacity_page": DOMAIN_PAGES["spatial-capacity"][0],
        "linkage": _linkage(context),
        "courses": _courses(context),
        "checks": _consistency_checks(context.consistency_checks),
        "boundaries": _interpretation_boundaries(context),
        "unavailable_areas": Markup(_unavailable_table_html(context, limit=80)),
    }


def build_cross_domain_page(context: PublicationContext):
    data = cross_domain_page(context)
    return {
        "slug": CROSS_PAGE,
        "title": data["title"],
        "body": render_body("cross_domain.html", **data),
        "summary": "Mezidoménové scénáře, kontroly konzistence a meze interpretace.",
    }
