"""Local Czech website for validated cross-domain composition runs.

The publisher is deliberately a consumer of existing validated analytical outputs:
it never downloads sources, executes domain workflows or recalculates indicators.
It verifies the composition checkpoint and, when located, the selected upstream
validated domain runs before rendering. An owner release record can authorize distribution
of a specific build; see ``publication_release``.
"""

# ruff: noqa: E501

from __future__ import annotations

import csv
import hashlib
import html
import json
import math
import re
import urllib.parse
from collections import Counter, defaultdict
from datetime import date
from importlib.metadata import distribution
from importlib.resources import files as resource_files
from pathlib import Path
from shutil import copyfile
from unicodedata import normalize

from municipal_framework import (
    chart_components,
    commuting_publication,
    dependencies,
    population_peers_publication,
    publication_analytics,
    publication_release,
    services_publication,
    transport_publication,
    waste_publication,
)
from municipal_framework.age_composition_publication import (
    _finding_for as _age_finding_for,
)
from municipal_framework.age_composition_publication import (
    _value_at as _age_value_at,
)
from municipal_framework.age_composition_publication import (
    age_composition_data,
    age_csv_export,
    age_public_payload,
    build_age_composition_section,
    build_age_overview_card,
)
from municipal_framework.capacity_coverage_publication import (
    AREA_TABLE_ID as CAPACITY_AREA_TABLE_ID,
)
from municipal_framework.capacity_coverage_publication import (
    AREA_TYPE_LABELS as CAPACITY_AREA_TYPE_LABELS,
)
from municipal_framework.capacity_coverage_publication import (
    CONDITIONS_ANCHOR as CAPACITY_CONDITIONS_ANCHOR,
)
from municipal_framework.capacity_coverage_publication import (
    CSV_FIELDS as CAPACITY_COVERAGE_CSV_FIELDS,
)
from municipal_framework.capacity_coverage_publication import (
    CSV_PATH as CAPACITY_COVERAGE_EXPORT,
)
from municipal_framework.capacity_coverage_publication import (
    REGULATION_STATUS_LABELS as CAPACITY_REGULATION_LABELS,
)
from municipal_framework.capacity_coverage_publication import (
    RULE_CONDITIONALITY_EXPLANATIONS as CAPACITY_RULE_EXPLANATIONS,
)
from municipal_framework.capacity_coverage_publication import (
    RULE_CONDITIONALITY_LABELS as CAPACITY_RULE_LABELS,
)
from municipal_framework.capacity_coverage_publication import (
    SECTION_ANCHOR as CAPACITY_COVERAGE_ANCHOR,
)
from municipal_framework.capacity_coverage_publication import (
    capacity_coverage_data,
)
from municipal_framework.capacity_coverage_publication import (
    csv_rows as capacity_coverage_csv_rows,
)
from municipal_framework.census_composition_publication import (
    CSV_FIELDS as CENSUS_CSV_FIELDS,
)
from municipal_framework.census_composition_publication import (
    CSV_PATH as CENSUS_COMPOSITION_EXPORT,
)
from municipal_framework.census_composition_publication import (
    SECTION_ANCHOR as CENSUS_COMPOSITION_ANCHOR,
)
from municipal_framework.census_composition_publication import (
    census_composition_data,
)
from municipal_framework.census_composition_publication import (
    csv_rows as census_csv_rows,
)
from municipal_framework.composition import population_summary_matches_period
from municipal_framework.cz.demography_labels import SCENARIOS_CS
from municipal_framework.cz.domestic_migration import COVERAGE_FIELDS, FLOW_FIELDS
from municipal_framework.cz.spatial_planning_sources import _bpej_epoch_date
from municipal_framework.fiscal_sensitivity import fiscal_sensitivity_integrity_problems
from municipal_framework.fiscal_sensitivity_publication import (
    CSV_PATH as FISCAL_SENSITIVITY_CSV_PATH,
)
from municipal_framework.fiscal_sensitivity_publication import (
    build_fiscal_sensitivity_overview_card,
    build_fiscal_sensitivity_section,
    fiscal_sensitivity_csv_export,
    fiscal_sensitivity_data,
    fiscal_sensitivity_public_payload,
)
from municipal_framework.migration_evidence import (
    coverage_finding_id,
    finding_is_usable,
    flow_finding_id,
    verify_migration_aggregate,
)
from municipal_framework.migration_publication import (
    MIGRATION_FILES,
    MIGRATION_SECTION,
    migration_claim,
    migration_section,
    validate_migration_inputs,
)
from municipal_framework.profile import sha256
from municipal_framework.publication import copy_publication_assets
from municipal_framework.publication_demography import safe_inline
from municipal_framework.publication_edition import explorer_html, page
from municipal_framework.publication_edition import table_html as _edition_table_html
from municipal_framework.publication_edition_interactive import _variant
from municipal_framework.publication_edition_interactive import write as write_data
from municipal_framework.publication_readability import page_readability_problems
from municipal_framework.publication_render import cz_compact, cz_number, markdown_body
from municipal_framework.territorial_stock_publication import (
    BUILDING_TYPES as TERRITORIAL_BUILDING_TYPES,
)
from municipal_framework.territorial_stock_publication import (
    CSV_FIELDS as TERRITORIAL_CSV_FIELDS,
)
from municipal_framework.territorial_stock_publication import (
    CSV_PATH as TERRITORIAL_STOCK_EXPORT,
)
from municipal_framework.territorial_stock_publication import (
    SECTION_ANCHOR as TERRITORIAL_STOCK_ANCHOR,
)
from municipal_framework.territorial_stock_publication import (
    attribute_coverage_cells as territorial_attribute_coverage_cells,
)
from municipal_framework.territorial_stock_publication import (
    csv_rows as territorial_csv_rows,
)
from municipal_framework.territorial_stock_publication import (
    territorial_stock_data,
)

PUBLICATION_CONTRACT_VERSION = "1.0.0"
COMPOSITION_CONTRACT_VERSION = "2.1.0"
ACCEPTED_COMPOSITION_STATES = {
    "complete",
    "complete_with_limitations",
    "partial_failure",
}
ANALYTICAL_FILES = {
    "cross_domain_consistency.csv",
    "domain_summary.csv",
    "evidence.json",
    "integrated_indicators.csv",
    "manifest.json",
    "parameters.json",
    "report.md",
    "run_identity.json",
    "scenario_linkage.csv",
    "sources.json",
    "validation.json",
}
DOMAIN_ORDER = (
    "demography",
    "finance",
    "rud",
    "fiscal",
    "housing",
    "housing-demand",
    "spatial",
    "spatial-planning",
    "spatial-capacity",
    "services",
    "commuting",
    "transport",
    "population-peers",
    "waste",
)
SPATIAL_DOMAINS = ("spatial", "spatial-planning", "spatial-capacity")
METHOD_PAGE = "zdroje-metodika-a-omezeni"
MAP_PAGE = "mapy"
CROSS_PAGE = "souvislosti"

DOMAIN_PAGES = {
    "demography": ("obyvatelstvo", "Obyvatelstvo"),
    "finance": ("finance", "Finance"),
    "rud": ("rud", "Rozpočtové určení daní"),
    "fiscal": ("fiskalni-scenare", "Fiskální scénáře"),
    "housing": ("bydleni", "Bydlení"),
    "housing-demand": ("potreba-bydleni", "Potřeba bydlení"),
    "spatial": ("uzemi", "Území a parcely"),
    "spatial-planning": ("uzemni-plany", "Územní plány a omezení"),
    "spatial-capacity": ("kapacita", "Rozvojová kapacita"),
    "services": ("sluzby", "Školy, lékaři a lékárny"),
    "commuting": ("dojizdka", "Dojížďka"),
    "transport": ("spojeni", "Spojení veřejnou dopravou"),
    "waste": ("odpady", "Odpady"),
}

UNIT_CS = {
    "people": "osob",
    "persons": "osob",
    "events": "osob",
    "CZK": "Kč",
    "CZK per person": "Kč na obyvatele",
    "CZK_per_resident": "Kč na obyvatele",
    "kg_per_resident": "kg na obyvatele",
    "percent": "%",
    "percentage point": "procentní bod",
    "m2": "m²",
    "ha": "ha",
    "dwellings": "bytů",
    "residents": "obyvatel",
    "households": "domácností",
    "years": "let",
    "year": "rok",
    "buildings": "budov",
    "parcels": "parcel",
    "plan areas": "ploch",
    "documents": "dokumentů",
    "members per household": "členů na domácnost",
    "fraction": "podíl",
    "dwellings_per_year": "bytů/rok",
    "recorded_dwellings_per_ha": "evidovaných bytů/ha",
    "recorded_dwellings_per_gross_grid_ha": "evidovaných bytů/ha hrubé sítě",
    "recorded_dwellings_per_gross_grid_hectare": "evidovaných bytů/ha hrubé sítě",
    "dwellings_per_net_residential_hectare": "bytů/ha čisté rezidenční plochy",
    "residents_per_dwelling": "obyvatel/byt",
    "dwellings per year": "bytů/rok",
    "dwellings per 1,000 inhabitants per year": "bytů/1 000 obyvatel/rok",
    "dwellings per 1,000 inhabitants": "bytů/1 000 obyvatel",
    "net migration per 1,000 inhabitants": "osob/1 000 obyvatel",
    "percent of occupied dwellings": "% obydlených bytů",
    "percent of households": "% domácností",
    "households per occupied dwelling": "domácností/obydlený byt",
}

STATUS_CS = {
    "validated": "ověřeno",
    "observed": "pozorováno",
    "observed_absent": "pozorováno jako nepřítomné",
    "observed_registered": "registrováno",
    "observed_spatial_geometry": "prostorově pozorováno",
    "calculated": "vypočteno",
    "calculated_spatial": "prostorově vypočteno",
    "derived": "odvozeno",
    "validated_with_limitations": "ověřeno s omezeními",
    "derived_with_limitations": "odvozeno s omezeními",
    "limited": "omezeně",
    "conditional": "podmíněné",
    "conditional_scenario": "podmíněný scénář",
    "conditional_assumption": "podmíněný předpoklad",
    "conditional_sensitivity": "podmíněná citlivost",
    "bounded": "intervalová mez",
    "bounded_estimate": "intervalový odhad",
    "uncertain_raw_area": "nejistá hrubá výměra",
    "unavailable": "nedostupné",
    "rejected": "odmítnuto",
    "contextual": "kontextové",
    "exact": "přesná podmíněná hodnota",
    "modelled": "modelováno",
    "reconstructed": "rekonstrukce",
    "reconstructed_model_input": "rekonstruovaný modelový vstup",
    "model_assumption": "modelový předpoklad",
    "inferred_relationship": "odvozený vztah",
    "historiographic": "historický údaj",
    "historical_comparison": "historické srovnání",
    "descriptive_association": "popisná souvislost",
    "peer_comparison": "srovnání s vrstevníky",
    "period_summary": "souhrn období",
    "validation_check": "kontrola dat",
    "observed_annual": "roční pozorování",
    "census_observation": "údaj ze sčítání",
    "derived_indicator": "odvozený ukazatel",
    "observed_census": "údaj ze sčítání",
    "observed_census_context": "kontext ze sčítání",
    "derived_from_observed_census": "odvozeno ze sčítání",
    "observed_history": "historické pozorování",
    "conditional_construction_comparison": "podmíněné srovnání výstavby",
    "constant_population_baseline": "konstantní populace (základna)",
    "cross_domain_consistency": "mezidoménová kontrola",
    "cross_domain_conditional_scenario_linkage": "propojení podmíněných scénářů",
    "cross_domain_interpretation_boundary": "vymezení výkladu",
    "statutory_share": "zákonný podíl",
    "published_official_share": "zveřejněný oficiální podíl",
    "calculated_validation": "kontrolní výpočet",
    "modelled_marginal_share": "modelový marginální podíl",
    "modelled_marginal_revenue": "modelový marginální výnos",
    "capacity_demand_comparison": "srovnání kapacity a podmíněné potřeby",
    "capacity_summary": "souhrn kapacity",
    "capacity_coverage_and_stock": "pokrytí a zásoba",
    "development_conditions": "podmínky rozvoje",
    "development_area_metric": "ukazatel plánovací plochy",
    "development_area_inventory": "inventář plánovacích ploch",
    "constraint_coverage": "pokrytí omezení",
    "constraint_overlap": "překryv omezení",
    "plan_registry_summary": "souhrn registru plánů",
    "area_capacity": "kapacita plochy",
    "opportunity_coverage": "pokrytí příležitostí",
    "residential_area_inventory": "inventář rezidenčních ploch",
    "existing_dwellings": "stávající byty",
    "dependency": "závislost",
}

DOMAIN_STATUS_CS = {
    "complete": "dokončeno",
    "complete_with_limitations": "dokončeno s omezeními",
    "complete_with_projection_limitations": "dokončeno s omezeními projekce",
    "partial_failure": "částečně dokončeno (některé domény nejsou dostupné)",
    "validation_failed": "ověření selhalo",
}

DOMAIN_ROLE_CS = {
    "requested": "požadovaná doména",
    "required": "povinná závislost",
    "dependency": "závislost",
    "optional": "volitelná doména",
    "optional_dependency": "volitelná závislost",
}

SCENARIO_FAMILY_CS = {
    "demographic": "demografický scénář",
    "demography": "demografický scénář",
    "housing_assumption": "předpoklad vývoje domácností",
    "housing_stock": "předpoklad vývoje zásoby bytů",
    "housing_construction": "srovnání dodávky nové výstavby",
    "fiscal_legislation": "fiskální legislativní rámec",
    "fiscal_tax_base": "fiskální citlivost daňového základu",
    "capacity": "scénář rozvojové kapacity",
}

DEMOGRAPHIC_SCENARIO_LABELS_CS = {
    **SCENARIOS_CS,
    "constant_population": "Konstantní populace (referenční základna)",
    "constant_population_baseline": "Konstantní populace (referenční základna)",
}

HOUSING_PROFILE_LABELS_CS = {
    "reference": "Referenční vývoj domácností",
    "constant_occupancy_density": "Konstantní obsazenost bytů",
    "declining_household_size": "Klesající velikost domácností",
    "higher_formation": "Vyšší tvorba domácností",
    "shared_occupancy": "Větší sdílení domácností",
}

HOUSING_STOCK_LABELS_CS = {
    "reference": "Referenční zásoba a obnova",
    "conversion_additions_0_001": "Dodatečné konverze 0,1 % ročně",
    "partial_vacancy_activation": "Částečné využití 25 % neobydlených bytů",
    "released_units_reuse_0_5": "Polovina uvolněných bytů znovu využitelná",
    "replacement_and_partial_activation": "Náhrada a částečné využití neobydlených bytů",
    "replacement_maintenance": "Náhradní údržba zásoby",
}

HOUSING_CONSTRUCTION_LABELS_CS = {
    "zero_new_construction": "Žádná nová výstavba",
    "half_historical_intensity": "Poloviční historická intenzita výstavby",
    "historical_continuation": "Pokračování historické intenzity výstavby",
    "one_and_half_historical_intensity": "1,5násobek historické intenzity výstavby",
}

CAPACITY_SCENARIO_LABELS_CS = {
    "low": "Nízký scénář",
    "central": "Střední (základní) scénář",
    "high": "Vysoký scénář",
}

CAPACITY_PARAMETER_LABELS_CS = {
    "dwelling_density_per_net_residential_ha": "Hustota bydlení na čistý rezidenční hektar",
    "residential_share_of_available_land": "Podíl vytipované půdy určené pro bydlení",
    "public_space_infrastructure_deduction_share": "Srážka na veřejný prostor a infrastrukturu",
    "constraint_overlay_deduction_share": "Srážka na překryv omezení",
    "realization_rate_within_horizon": "Míra realizace v horizontu",
    "delivery_period_years": "Doba dodání",
    "residents_per_additional_dwelling": "Obyvatelé na dodatečný byt",
}

HOUSING_OPTION_LABELS_CS = {
    "households_per_dwelling_factor_2040": "Faktor změny počtu domácností na obydlený byt",
    "multi_person_size_factor_2040": "Faktor změny velikosti vícečlenné domácnosti",
    "singleton_factor_2040": "Faktor změny podílu jednočlenných domácností",
    "private_population_share_delta_2040": "Změna podílu populace v domácnostech",
    "annual_conversion_rate": "Roční míra konverzí (podíl zásoby)",
    "annual_stock_loss_rate": "Roční míra fyzického úbytku zásoby",
    "census_vacancy_activation_share": "Podíl neobydlených bytů z Census 2021 aktivovaných pro bydlení",
    "market_reserve_per_occupied": "Dodatečná tržní rezerva na obydlený byt",
    "opening_2021_completions_fraction": "Podíl dokončených bytů 2021 po datu sčítání",
    "opening_net_other_per_year": "Roční čistá změna ostatní zásoby před výchozím rokem",
    "released_units_reusable_share": "Podíl uvolněných bytů znovu využitelných pro bydlení",
    "flat_singleton_rate": "Jednotná míra jednočlenných domácností podle věku",
    "arrival_independent_share": "Podíl příchodů nezávislých na uvolněných bytech",
    "departure_release_share": "Podíl odchodů uvolňujících byt",
    "persons_per_arrival_group": "Osoby na skupinu příchozích",
    "persons_per_departure_group": "Osoby na skupinu odchozích",
}

COMPARISON_STATUS_CS = {
    "conditional_demand_comparison": "podmíněné srovnání je k dispozici",
    "unavailable_housing_demand_not_selected": "srovnání není k dispozici – nebyl vybrán scénář potřeby bydlení",
    "unavailable_capacity_summary_rejected_or_unavailable": "srovnání není k dispozici – kapacitní souhrn není použitelný",
    "unavailable_no_matching_baseline_comparison": "srovnání není k dispozici – nenalezen odpovídající scénář",
    "unavailable_upstream_demand_horizon_beyond_effective_horizon": "srovnání není k dispozici – zdrojové srovnání se vztahuje k delšímu horizontu, než je efektivní horizont publikace",
    "unavailable_comparison_upstream_demand_horizon_beyond_effective_horizon": "srovnání není k dispozici – zdrojové srovnání se vztahuje k delšímu horizontu, než je efektivní horizont publikace",
}

SCOPE_ISSUE_CS = {
    "capacity_demand_comparison_withheld_for_effective_horizon": "srovnání kapacity s potřebou bydlení je pro kratší efektivní horizont pozastaveno",
    "capacity_domain_partial_or_limited": "kapacitní doména je částečná nebo omezená",
    "capacity_existing_stock_bounds_partial": "stávající bytová zásoba je známa jen jako meze",
    "constraint_coverage_partial_or_unavailable": "pokrytí omezení je částečné nebo nedostupné",
    "mixed_or_unknown_spatial_source_dates": "prostorové zdroje mají smíšená nebo neznámá referenční data",
    "non_modelled_opportunities_excluded_from_capacity": "část ploch není v kapacitním modelu zahrnuta",
    "requested_years_outside_waste_data": "údaje o odpadech jsou jen za část požadovaných let",
    "waste_sources_or_budget_years_unavailable": "některé zdroje o odpadech nejsou dostupné",
    "waste_peer_options_differ_from_defaults": "srovnávací obce pro odpady mají upravené nastavení",
    "omitted_requested_observation_years": "některé požadované roky pozorování nejsou dostupné",
    "partial_area_specific_regulation_coverage": "jen část ploch má ověřenou specifickou regulaci",
    "partially_covered_or_incomplete_requested_years": "požadované roky jsou pokryty jen částečně",
    "planning_domain_partial_or_limited": "plánovací doména je částečná nebo omezená",
    "spatial_domain_partial_or_limited": "prostorová doména je částečná nebo omezená",
    "unsupported_requested_years_before_domain_coverage": "požadované roky před začátkem dostupného právního nebo datového pokrytí nejsou podporovány",
    "no_effective_machine_readable_plan_geometry": "účinná strojově čitelná geometrie územního plánu není k dispozici",
    "spatial_sources_unavailable_or_rejected": "některé prostorové zdroje jsou nedostupné nebo odmítnuté",
    "planning_as_of_differs_from_requested": "plánovací rozhodné datum se liší od požadovaného",
    "requested_planning_adapter_identity_differs": "identita předaných plánovacích adaptérů neodpovídá zvolenému běhu",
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

GLOSSARY_TERMS = (
    ("pojem-pozorovane", "Pozorované a vypočtené", "Pozorované údaje pocházejí z ověřených zdrojů (ČSÚ, registry, místní dokumenty); vypočtené ukazatele jsou z nich deterministicky odvozené."),
    ("pojem-podmineny-scenar", "Podmíněný scénář", "Výsledek za výslovně zadaných předpokladů. Není to předpověď ani pravděpodobnostní interval a nevyjadřuje doporučení."),
    ("pojem-referencni-scenar", "Referenční scénář", "Scénář, ke kterému se poměřují ostatní varianty. U demografie je to zpravidla „Pokračování nedávné migrace“ (recent); u kapacity střední scénář."),
    ("pojem-meze", "Meze a přesné hodnoty", "Intervalová mez vyjadřuje nejistotu při částečné evidenci. Mez není přesným odhadem a nedostupná hodnota není nula."),
    ("pojem-rud-rozdil", "Kumulativní rozdíl RUD", "Rozdíl podmíněných příjmů z rozpočtového určení daní vůči konstantní populaci za celý horizont. Nejde o celkový rozpočet obce ani čistý fiskální přínos."),
    ("pojem-hruba-vystavba", "Hrubá nová výstavba a dodatkové byty", "Hrubá nová výstavba zahrnuje i náhradu zaniklých bytů, rezervu a změny využití; dodatková potřeba obydlených bytů je užší pojem."),
    ("pojem-nahrazeni", "Nahrazení a čistá změna zásoby", "Nahrazovací kapacita nahrazuje odstraňovanou zásobu; čistá změna zásoby je podepsaný rozdíl mezi přírůstky a úbytky."),
    ("pojem-kategorie-pozemku", "Registrované kategorie pozemků", "Katastrální druhy pozemků jsou správní evidence, nikoli fyzický pokryv ani skutečné využití území a už vůbec ne volné rozvojové pozemky."),
    ("pojem-jednotky", "Domácnosti, byty a obyvatelé", "Domácnost není byt a byt není obyvatel. Údaje ze sčítání k 26. 3. 2021 nejsou ročním stavem k 31. 12."),
    ("pojem-rekonstrukce", "Rekonstruovaná výchozí struktura", "Věková struktura na počátku projekce je rekonstruovaná z ročních bilancí a věkových vzorců, nikoli přímo pozorovaný census."),
    ("pojem-scenare-rodiny", "Rodiny scénářů", "Demografické scénáře mění populační vývoj; bytové scénáře mění předpoklady domácností a zásoby bytů; fiskální scénáře kombinují populaci s právním a daňovým předpokladem; kapacitní scénáře mění předpoklady využití ploch. Nejde o zaměnitelné pojmy."),
    ("pojem-zavislost", "Odvozené a podmíněné výsledky", "Pozorované a vypočtené výsledky popisují minulost nebo ověřený stav. Podmíněné scénáře ukazují, co by nastalo za zadaných předpokladů; nejsou předpovědí ani doporučením."),
    ("pojem-dostupnost", "Nedostupné, odmítnuté a nulové", "Pomlčka znamená, že hodnota není dostupná nebo byla odmítnuta validací. Nula je skutečně nulová hodnota; prázdné pole ani výpadek zdroje se nulou nenahrazují."),
    ("pojem-vrstevnici", "Podobně velké obce (vrstevníci)", "Obce v Česku vybrané podle velikostního pásma kolem počtu obyvatel obce k výchozímu datu. Nejde jen o sousední obce ani o kauzální kontrolní skupinu; konkrétní pásmo, počet a seznam obcí jsou uvedeny přímo u srovnání."),
)

SAFE_LAYER_PROPERTIES = {
    "municipality_boundary": (
        "municipality_name",
        "municipality_code",
        "district",
        "reference_date",
        "status",
    ),
    "cadastral_districts": (
        "cadastral_code",
        "cadastral_name",
        "ruian_reference_date",
        "reference_date",
        "status",
        "temporal_compatibility",
    ),
    "settlement_units": (
        "zsj_code",
        "zsj_name",
        "cadastral_code",
        "cadastral_name",
        "related_municipality_part_codes_inferred",
        "spatial_inference_basis",
        "reference_date",
        "status",
        "temporal_compatibility",
    ),
    "parcels": (
        "parcel_id",
        "cadastral_code",
        "land_category_code",
        "category_status",
        "reference_date",
        "status",
        "temporal_compatibility",
    ),
    "building_points": (
        "building_id",
        "building_use",
        "residential_type",
        "completion_year",
        "dwelling_count",
        "geometry_status",
        "reference_date",
        "status",
        "temporal_compatibility",
    ),
    "development_areas": (
        "area_id",
        "area_name",
        "area_type",
        "plan_id",
        "plan_name",
        "plan_status",
        "applicable_as_of",
        "effective_date",
        "functional_use",
        "residential_eligible",
        "residential_eligibility_status",
        "capacity_eligibility_status",
        "capacity_eligibility_reason",
        "applicable_constraint_coverage_status",
        "rule_conditionality_status",
        "area_specific_regulation_status",
        "regulation_status",
        "status",
        "temporal_compatibility",
    ),
    "constraint_layers": (
        "constraint_descriptor_id",
        "constraint_family",
        "constraint_layer_id",
        "constraint_layer_name",
        "constraint_source_id",
        "constraint_feature_uid",
        "source_feature_id",
        "legal_status",
        "legal_basis",
        "designation_status",
        "construction_effect",
        "coverage_semantics",
        "source_reference_date",
        "source_date_status",
        "status",
    ),
    "combined_constraints": (
        "combined_constraint_uid",
        "constraint_layer_count",
        "legal_status",
        "coverage_status",
        "status",
    ),
    "capacity_areas": (
        "capacity_area_uid",
        "area_id",
        "area_name",
        "area_type",
        "plan_id",
        "functional_use_class",
        "functional_use_code",
        "residential_opportunity_type",
        "residential_eligibility_status",
        "capacity_status",
        "capacity_eligibility_status",
        "capacity_eligibility_reason",
        "rule_conditionality_status",
        "area_specific_regulation_status",
        "applicable_constraint_coverage_status",
        "existing_dwelling_count",
        "scenario_version",
        "status",
    ),
    "residential_areas": (
        "residential_area_uid",
        "area_id",
        "area_name",
        "area_type",
        "plan_id",
        "functional_use_class",
        "functional_use_code",
        "residential_eligible",
        "residential_eligibility_status",
        "residential_eligibility_conditions",
        "residential_opportunity_type",
        "capacity_relevant",
        "capacity_eligibility_status",
        "capacity_eligibility_reason",
        "rule_conditionality_status",
        "area_specific_regulation_status",
        "applicable_constraint_coverage_status",
        "status",
    ),
}

MAP_LAYER_SPECS = {
    "spatial": (
        ("municipality_boundary", "Hranice obce", "polygon", True, "#1b64be"),
        ("cadastral_districts", "Katastrální území", "polygon", True, "#486581"),
        ("settlement_units", "Sídelní jednotky (ZSJ)", "polygon", False, "#7a5ea7"),
        ("parcels", "Parcely", "polygon", False, "#be8a2f"),
        ("building_points", "Registrované budovy", "point", False, "#a34964"),
    ),
    "spatial-planning": (
        ("development_areas", "Územní plán", "polygon", True, "#007a68"),
        ("constraint_layers", "Vrstvy omezení", "polygon", False, "#d06b2c"),
        ("combined_constraints", "Kombinované překryvy omezení", "polygon", False, "#8a4b00"),
    ),
    "spatial-capacity": (
        ("capacity_areas", "Plochy posuzované pro výstavbu", "polygon", False, "#c43c86"),
        ("residential_areas", "Plochy s přípustným bydlením", "polygon", False, "#2a7f62"),
    ),
}

SOIL_PROTECTION_CLASSES = ("I", "II", "III", "IV", "V")
SOIL_PROTECTION_TITLE = "Ochrana zemědělské půdy – BPEJ (třídy ochrany půdy I–V)"
FLOOD_ACTIVE_TITLE = "Aktivní zóna záplavového území"
FLOOD_Q100_TITLE = "Záplavové území Q100"
MAP_PATTERN_LABELS_CS = {
    "hatch_dense": "husté šikmé čáry",
    "hatch": "husté šikmé čáry",
    "diagonal": "šikmé čáry",
    "diagonal_reverse": "šikmé čáry opačným směrem",
    "crosshatch": "křížová mřížka",
    "dots": "tečky",
    "horizontal": "vodorovné čáry",
    "vertical": "svislé čáry",
}
MAP_DASH_LABELS_CS = {
    "": "plný obrys",
    "10 4": "dlouze přerušovaný obrys",
    "12 4": "dlouze přerušovaný obrys",
    "8 4": "přerušovaný obrys",
    "7 4": "přerušovaný obrys",
    "7 3": "přerušovaný obrys",
    "6 3": "přerušovaný obrys",
    "6 3 2 3": "čárka a tečka",
    "4 3": "krátce přerušovaný obrys",
    "3 3": "tečkovaný obrys",
    "2 5": "řídký tečkovaný obrys",
    "1 3": "jemný tečkovaný obrys",
}
SOIL_CLASS_STYLES = {
    "I": {
        "fill": "#8b1e1e",
        "fill_opacity": 0.16,
        "stroke": "#8b1e1e",
        "stroke_width": 3.2,
        "stroke_dasharray": "",
        "pattern": "hatch_dense",
    },
    "II": {
        "fill": "#b45309",
        "fill_opacity": 0.16,
        "stroke": "#b45309",
        "stroke_width": 3.0,
        "stroke_dasharray": "12 4",
        "pattern": "crosshatch",
    },
    "III": {
        "fill": "#5f7f1f",
        "fill_opacity": 0.14,
        "stroke": "#5f7f1f",
        "stroke_width": 2.0,
        "stroke_dasharray": "8 4",
        "pattern": "diagonal",
    },
    "IV": {
        "fill": "#1f7a6b",
        "fill_opacity": 0.14,
        "stroke": "#1f7a6b",
        "stroke_width": 2.0,
        "stroke_dasharray": "3 3",
        "pattern": "dots",
    },
    "V": {
        "fill": "#4d648d",
        "fill_opacity": 0.14,
        "stroke": "#4d648d",
        "stroke_width": 2.0,
        "stroke_dasharray": "2 5",
        "pattern": "diagonal_reverse",
    },
    "neuvedena": {
        "fill": "#6b7280",
        "fill_opacity": 0.12,
        "stroke": "#6b7280",
        "stroke_width": 1.6,
        "stroke_dasharray": "1 3",
        "pattern": "dots",
    },
}
FLOOD_LAYER_STYLES = {
    "flood_active_zone": {
        "fill": "#b3261e",
        "fill_opacity": 0.16,
        "stroke": "#b3261e",
        "stroke_width": 3.0,
        "stroke_dasharray": "",
        "pattern": "horizontal",
    },
    "flood_q100": {
        "fill": "#1f5fa8",
        "fill_opacity": 0.16,
        "stroke": "#1f5fa8",
        "stroke_width": 2.6,
        "stroke_dasharray": "10 4",
        "pattern": "vertical",
    },
    "flood_q20": {
        "fill": "#6d4aa3",
        "fill_opacity": 0.14,
        "stroke": "#6d4aa3",
        "stroke_width": 2.0,
        "stroke_dasharray": "6 3 2 3",
        "pattern": "crosshatch",
    },
    "flood_q5": {
        "fill": "#0f766e",
        "fill_opacity": 0.14,
        "stroke": "#0f766e",
        "stroke_width": 1.8,
        "stroke_dasharray": "3 3",
        "pattern": "vertical",
    },
    "flood_q500": {
        "fill": "#64748b",
        "fill_opacity": 0.12,
        "stroke": "#64748b",
        "stroke_width": 1.6,
        "stroke_dasharray": "1 3",
        "pattern": "horizontal",
    },
}
PLAN_LAYER_TITLE = "Územní plán"
CAPACITY_LAYER_TITLE = "Plochy posuzované pro výstavbu"
RESIDENTIAL_PERMITTED_TITLE = "Plochy s přípustným bydlením"
RESIDENTIAL_CONDITIONAL_TITLE = "Plochy s podmíněnou přípustností bydlení"
OVERLAP_ASSESSMENT_NOTE = (
    "Vizuální překryv v mapě ukazuje pouze vzájemnou polohu zobrazených vrstev; není "
    "právním závěrem ani rozhodnutím o způsobilosti k výstavbě. Právní závěry a "
    "způsobilost k výstavbě vycházejí z příslušných ověřených podkladů."
)
RESIDENTIAL_CLASS_LABELS = {
    "existing_stabilized_residential": "stávající obytné plochy",
    "designated_development": "rozvojové plochy bydlení",
    "redevelopment_transformation": "přestavbové plochy bydlení",
    "other": "ostatní plochy s přípustným bydlením",
}
RESIDENTIAL_CLASS_STYLES = {
    "existing_stabilized_residential": {
        "fill": "#2a7f62",
        "fill_opacity": 0.13,
        "stroke": "#2a7f62",
        "stroke_width": 2.3,
        "stroke_dasharray": "",
        "pattern": "diagonal",
    },
    "designated_development": {
        "fill": "#a16207",
        "fill_opacity": 0.13,
        "stroke": "#a16207",
        "stroke_width": 2.3,
        "stroke_dasharray": "8 4",
        "pattern": "hatch_dense",
    },
    "redevelopment_transformation": {
        "fill": "#9d174d",
        "fill_opacity": 0.13,
        "stroke": "#9d174d",
        "stroke_width": 2.3,
        "stroke_dasharray": "6 3 2 3",
        "pattern": "crosshatch",
    },
    "other": {
        "fill": "#0e7490",
        "fill_opacity": 0.12,
        "stroke": "#0e7490",
        "stroke_width": 2.0,
        "stroke_dasharray": "4 3",
        "pattern": "dots",
    },
}
RESIDENTIAL_CONDITIONAL_STYLE = {
    "fill": "#92400e",
    "fill_opacity": 0.10,
    "stroke": "#92400e",
    "stroke_width": 2.0,
    "stroke_dasharray": "3 3",
    "pattern": "dots",
}
RESIDENTIAL_ACCEPTED_STATUSES = {"validated", "validated_with_limitations"}
MAP_OVERLAP_SHORT_NOTE = OVERLAP_ASSESSMENT_NOTE

OTHER_CONSTRAINT_STYLE_PALETTE = (
    ("#2f7d32", "diagonal", "8 4"),
    ("#0e7490", "dots", "3 3"),
    ("#7c3aed", "crosshatch", "10 4"),
    ("#9a5b13", "horizontal", "6 3"),
    ("#1f4e79", "vertical", "4 3"),
    ("#6b21a8", "diagonal_reverse", "2 5"),
    ("#0f766e", "hatch_dense", ""),
    ("#7f1d1d", "diagonal", "12 4"),
)


def _map_style(
    color,
    *,
    pattern="",
    dash="",
    width=1.6,
    opacity=0.16,
    fill=None,
    stroke=None,
):
    return {
        "fill": fill or color,
        "fill_opacity": opacity,
        "stroke": stroke or color,
        "stroke_width": width,
        "stroke_dasharray": dash,
        "pattern": pattern,
    }


def _style_pattern_label(style):
    style = style or {}
    pattern = style.get("pattern") or ""
    if pattern:
        label = "vzor: " + MAP_PATTERN_LABELS_CS.get(pattern, pattern)
    else:
        label = "jednolitá průsvitná výplň"
    dash = str(style.get("stroke_dasharray") or "")
    if dash and dash not in MAP_DASH_LABELS_CS:
        dash_label = f"přerušovaný obrys ({dash})"
    else:
        dash_label = MAP_DASH_LABELS_CS.get(dash, "přerušovaný obrys")
    return label + "; " + dash_label


def _base_map_style(layer_name, color):
    if layer_name == "development_areas":
        return _map_style(color, width=1.8, opacity=0.082)
    if layer_name == "combined_constraints":
        return _map_style(color, pattern="hatch", dash="6 3", width=1.6, opacity=0.09)
    if layer_name == "capacity_areas":
        return _map_style(color, dash="10 4", width=2.0, opacity=0.11)
    if layer_name == "residential_areas":
        return _map_style(color, dash="7 3", width=2.0, opacity=0.10)
    if layer_name == "parcels":
        return _map_style(color, width=0.8, opacity=0.04)
    return _map_style(color, width=1.6, opacity=0.12)


def _other_constraint_style(index):
    color, pattern, dash = OTHER_CONSTRAINT_STYLE_PALETTE[
        index % len(OTHER_CONSTRAINT_STYLE_PALETTE)
    ]
    return _map_style(color, pattern=pattern, dash=dash, width=1.8, opacity=0.14)


def _map_layer_description(layer_name):
    descriptions = {
        "municipality_boundary": "Hranice obce podle ověřených územních dat.",
        "cadastral_districts": "Katastrální území podle ověřených územních dat.",
        "settlement_units": "Sídelní jednotky (ZSJ) podle ověřených územních dat.",
        "parcels": "Parcely podle ověřených katastrálních dat. Registrovaná kategorie pozemku není fyzickým pokryvem ani skutečným využitím území a volný rozvojový pozemek z ní nelze odvodit.",
        "building_points": "Registrované budovy podle ověřených územních dat; bod nevyjadřuje, zda je budova obydlená.",
        "development_areas": "Územní plán – všechny ověřené použitelné plochy účinného územního plánu bez ohledu na to, zda připouštějí bydlení. Plocha územního plánu není automaticky volný stavební pozemek. Pro bydlení použijte samostatný přepínač Plochy s přípustným bydlením. " + OVERLAP_ASSESSMENT_NOTE,
        "combined_constraints": "Kombinované překryvy ověřených vrstev omezení. " + OVERLAP_ASSESSMENT_NOTE,
        "capacity_areas": "Plochy posuzované pro výstavbu z ověřené vrstvy kapacitního modelu. U vybrané plochy se zobrazí ověřený důvod zařazení do modelu, pokud je v datech doložen. Nejde o potvrzení stavební připravenosti ani zaručené výstavby. " + OVERLAP_ASSESSMENT_NOTE,
        "residential_areas": "Plochy s ověřenou přípustností bydlení podle ověřených plánovacích a kapacitních podkladů. " + OVERLAP_ASSESSMENT_NOTE,
    }
    return descriptions.get(layer_name, "Ověřená geoprostorová vrstva převzatá z ověřeného běhu.")


def _map_layer_validity_note(domain, layer_name, dates, snapshot):
    if domain == "spatial-planning" and layer_name != "constraint_layers":
        text = _spatial_dates_text(dates or {})
        return (
            "Referenční data plánovací vrstvy: " + text + "."
            if text
            else "Plánovací vrstva nemá v ověřených datech uvedené referenční datum."
        )
    if domain == "spatial-capacity":
        text = _spatial_dates_text(dates or {})
        return (
            "Referenční data kapacitní vrstvy: " + text + "."
            if text
            else "Kapacitní vrstva nemá v ověřených datech uvedené referenční datum."
        )
    text = _spatial_dates_text(dates or {}) if dates else ""
    if text:
        return "Referenční data vrstvy: " + text + "."
    if snapshot:
        return "Referenční datum vrstvy: " + str(snapshot) + "."
    return "Vrstva nemá v ověřených datech uvedené datum platnosti."


def _map_layer_coverage_note(layer_name, base_note):
    if layer_name in {
        "residential_areas",
        "residential_permitted",
        "residential_conditional",
        "development_areas",
        "capacity_areas",
        "combined_constraints",
    }:
        return base_note + " " + OVERLAP_ASSESSMENT_NOTE
    return base_note


def _pattern_svg_markup(prefix, style):
    """Return inline SVG swatch markup matching the interactive map patterns."""
    color = html.escape(str((style or {}).get("fill") or "#1b64be"))
    stroke = html.escape(str((style or {}).get("stroke") or color))
    fill_opacity = (style or {}).get("fill_opacity", 0.16)
    stroke_width = (style or {}).get("stroke_width", 1.6)
    dash = html.escape(str((style or {}).get("stroke_dasharray") or ""))
    pattern = str((style or {}).get("pattern") or "")
    pid = re.sub(r"[^A-Za-z0-9_-]", "-", str(prefix))
    dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
    defs = ""
    fill_attr = f"{color}" if not pattern else f"url(#{pid})"
    fill_opacity_attr = "" if pattern else f' fill-opacity="{fill_opacity}"'
    if pattern:
        pattern_body = _pattern_source_markup(pattern, color, stroke, fill_opacity)
        defs = (
            f'<defs><pattern id="{pid}" patternUnits="userSpaceOnUse" '
            f'width="8" height="8">{pattern_body}</pattern></defs>'
        )
    return (
        f'<svg class="geo-swatch" viewBox="0 0 36 20" width="36" height="20" '
        f'role="img" aria-hidden="true" focusable="false">{defs}'
        f'<rect x="1" y="1" width="34" height="18" rx="2" fill="{fill_attr}"'
        f'{fill_opacity_attr} stroke="{stroke}" stroke-width="{stroke_width}"{dash_attr}/></svg>'
    )


def _pattern_source_markup(pattern, color, stroke, fill_opacity):
    background = (
        f'<rect width="8" height="8" fill="{color}" '
        f'fill-opacity="{max(0.04, float(fill_opacity or 0.16) * 0.55):.3f}"/>'
    )
    line = f'stroke="{stroke}" stroke-opacity="0.85" stroke-width="1.15" fill="none"'
    if pattern == "hatch_dense":
        return background + f'<path d="M-2,6 L2,2 M0,8 L8,0 M6,10 L10,6" {line}/>'
    if pattern == "diagonal":
        return background + f'<path d="M-2,8 L8,-2 M-1,9 L9,-1 M-2,2 L2,-2 M6,10 L10,6" {line}/>'
    if pattern == "diagonal_reverse":
        return background + f'<path d="M-2,2 L8,10 M-1,1 L9,9 M-2,8 L2,10 M6,-2 L10,2" {line}/>'
    if pattern == "crosshatch":
        return (
            background
            + f'<path d="M-2,8 L8,-2 M-2,2 L8,10 M-1,9 L9,-1 M-1,1 L9,9" {line}/>'
        )
    if pattern == "dots":
        return (
            background
            + f'<circle cx="2" cy="2" r="1.1" fill="{stroke}" fill-opacity="0.9"/>'
            + f'<circle cx="6" cy="6" r="1.1" fill="{stroke}" fill-opacity="0.9"/>'
        )
    if pattern == "horizontal":
        return background + f'<path d="M0,2.5 L8,2.5 M0,6.5 L8,6.5" {line}/>'
    if pattern == "vertical":
        return background + f'<path d="M2.5,0 L2.5,8 M6.5,0 L6.5,8" {line}/>'
    if pattern in {"hatch", ""}:
        if pattern == "hatch":
            return background + f'<path d="M-2,6 L2,2 M0,8 L8,0 M6,10 L10,6" {line}/>'
        return background
    return background + f'<path d="M-2,8 L8,-2 M-2,2 L8,10" {line}/>'


def cz_number_or_dash(value, digits=0):
    if value is None or value == "":
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if not math.isfinite(number):
        return "—"
    return cz_number(number, digits)


def unit_cs(unit):
    if not unit:
        return ""
    return UNIT_CS.get(str(unit), str(unit))


def status_cs(status):
    if not status:
        return "—"
    key = str(status).strip()
    if key in STATUS_CS:
        return STATUS_CS[key]
    mapped = STATUS_CS.get(key.casefold())
    return mapped if mapped else "jiný stav (podrobnosti v ověření)"


def domain_status_cs(status):
    if not status:
        return "—"
    return DOMAIN_STATUS_CS.get(str(status), "stav uveden v ověření")


def comparison_status_cs(status):
    if not status:
        return "srovnání není použito"
    text = str(status)
    if text in COMPARISON_STATUS_CS:
        return COMPARISON_STATUS_CS[text]
    if text.startswith("unavailable"):
        return "srovnání není k dispozici (důvod v ověření)"
    if text.startswith("conditional_demand_comparison"):
        return "podmíněné srovnání je k dispozici"
    return "stav srovnání uveden v ověření"


def scenario_label(name, family="demography"):
    text = str(name or "")
    if family in {"demography", "demographic", "fiscal"}:
        return DEMOGRAPHIC_SCENARIO_LABELS_CS.get(text, "Ověřený demografický scénář")
    if family == "profile":
        return HOUSING_PROFILE_LABELS_CS.get(text, "Ověřený profil domácností")
    if family == "stock":
        return HOUSING_STOCK_LABELS_CS.get(text, "Ověřený scénář zásoby bytů")
    if family == "construction":
        return HOUSING_CONSTRUCTION_LABELS_CS.get(text, "Ověřený scénář výstavby")
    if family == "capacity":
        return CAPACITY_SCENARIO_LABELS_CS.get(text, "Ověřený kapacitní scénář")
    return text


def _status_label(status, consumption=None):
    if not status and not consumption:
        return "—"
    text = status_cs(status or consumption)
    if consumption and status and consumption != status and status_cs(status) != status_cs(consumption):
        if consumption == "limited" and "omezen" in text:
            # "ověřeno s omezeními" already says the value is usable with limitations.
            return text
        if status_cs(consumption)[:7] in text:
            # "podmíněný scénář; využití: podmíněné" says the same thing twice.
            return text
        return f"{text}; využití: {status_cs(consumption)}"
    return text


def _load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _read_csv(path):
    with Path(path).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def _safe_text(value):
    if value is None:
        return ""
    return str(value)


def _number(value):
    if value in (None, ""):
        return None
    try:
        result = float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _md_inline(text, downloads=()):
    return safe_inline(text, set(downloads))


def narrative(text, downloads=()):
    text = re.sub(r"^(#{1,3}) ", r"#\1 ", text, flags=re.MULTILINE)
    rendered = markdown_body(text, inline_renderer=lambda s: _md_inline(s, downloads))
    return rendered.replace("<table>", '<div class="table-wrap"><table>').replace(
        "</table>", "</table></div>"
    )


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _verify_inventory(directory: Path, checkpoint: dict, *, composition: bool):
    digest = checkpoint.get("analytical_fingerprint") or checkpoint.get("fingerprint")
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Invalid composition checkpoint analytical fingerprint")
    state = checkpoint.get("state")
    if state not in ACCEPTED_COMPOSITION_STATES:
        raise ValueError(f"Composition run state {state!r} is not an accepted publication input")
    relative = f"results/{digest}"
    if checkpoint.get("result_directory") != relative:
        raise ValueError(
            "Composition checkpoint result_directory differs from analytical fingerprint"
        )
    if checkpoint.get("validation_status") not in (None, state):
        raise ValueError("Composition checkpoint validation status differs from state")
    files = checkpoint.get("files")
    if not isinstance(files, dict) or not files:
        raise ValueError("Composition checkpoint lacks verified file inventory")
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Composition result directory must be a real directory")
    if directory.resolve() != directory.parents[1].resolve() / relative:
        raise ValueError("Composition result directory escapes the run workspace")
    actual = {
        path.name: sha256(path)
        for path in sorted(directory.iterdir())
        if path.is_file() and not path.is_symlink()
    }
    if set(files) != set(actual):
        raise ValueError(
            "Composition checkpoint inventory differs from result directory: "
            f"missing={sorted(set(files) - set(actual))}; "
            f"unexpected={sorted(set(actual) - set(files))}"
        )
    if any((directory / name).is_symlink() for name in files):
        raise ValueError("Composition result directory contains a symbolic link")
    for name, expected in sorted(files.items()):
        if Path(name).name != name or name in {".", ".."}:
            raise ValueError("Invalid composition checkpoint file name")
        if actual[name] != expected:
            raise ValueError(f"Composition output hash differs: {name}")
    execution_name = checkpoint.get("execution_metadata_file") or "execution.json"
    expected_analytical = {
        name: digest_value for name, digest_value in files.items() if name != execution_name
    }
    analytical = checkpoint.get("analytical_files")
    if composition:
        if not isinstance(analytical, dict):
            raise ValueError("Composition checkpoint lacks analytical file inventory")
        if analytical != expected_analytical:
            raise ValueError(
                "Composition checkpoint analytical inventory differs from verified files"
            )
        if not ANALYTICAL_FILES <= set(analytical):
            raise ValueError(
                "Composition analytical inventory lacks required outputs: "
                f"{sorted(ANALYTICAL_FILES - set(analytical))}"
            )
    elif analytical is not None and analytical != expected_analytical:
        raise ValueError("Upstream analytical inventory differs from checkpoint files")
    return digest, state, actual, execution_name


def _verify_analytical_fingerprints(
    result_dir: Path, manifest: dict, validation: dict, evidence: dict, identity: dict, digest: str
):
    if manifest.get("contract", {}).get("version") != COMPOSITION_CONTRACT_VERSION:
        raise ValueError(
            "Composition contract version is not supported by this publication contract: "
            f"{manifest.get('contract', {}).get('version')!r}"
        )
    if validation.get("contract", {}).get("version") != COMPOSITION_CONTRACT_VERSION:
        raise ValueError("Validation contract version differs from the publication boundary")
    if identity.get("contract", {}).get("version") != COMPOSITION_CONTRACT_VERSION:
        raise ValueError("Run identity contract version differs from the publication boundary")
    for label, payload in (
        ("manifest", manifest),
        ("validation", validation),
        ("evidence", evidence),
    ):
        if payload.get("analytical_fingerprint") != digest:
            raise ValueError(f"{label} analytical fingerprint differs from checkpoint")
    status = manifest.get("status")
    if status != validation.get("status") or status not in ACCEPTED_COMPOSITION_STATES:
        raise ValueError("Composition manifest/validation status is not accepted")
    if manifest.get("publication_approval") != "pending":
        raise ValueError("Composition publication approval is not pending in a review input")
    if validation.get("web_publication") != "not_implemented":
        raise ValueError("Composition run unexpectedly claims web publication")
    integrity = validation.get("evidence_integrity") or {}
    if integrity.get("status") != "passed":
        raise ValueError("Composition evidence integrity did not pass")
    if integrity.get("unresolved_source_references"):
        raise ValueError("Composition evidence contains unresolved source references")
    if integrity.get("duplicate_ids"):
        raise ValueError("Composition evidence contains duplicate evidence identifiers")
    findings = evidence.get("findings")
    if not isinstance(findings, list) or not findings:
        raise ValueError("Composition evidence lacks findings")
    ids = [finding.get("id") for finding in findings]
    if len(ids) != len(set(ids)):
        raise ValueError("Composition evidence contains duplicate finding identifiers")
    for finding in findings:
        if finding.get("consumption_status") in {"rejected", "unavailable"}:
            if finding.get("usable") is True or finding.get("value") is not None:
                raise ValueError(
                    "Composition evidence has a rejected/unavailable finding with a usable value"
                )
        if finding.get("usable") is False and finding.get("value") is not None:
            raise ValueError("Composition evidence has an unusable finding with a value")
    domains = manifest.get("domains")
    if not isinstance(domains, dict) or not domains:
        raise ValueError("Composition manifest lacks selected domains")
    identity_domains = identity.get("domains")
    if not isinstance(identity_domains, dict):
        raise ValueError("Composition identity lacks domain identities")
    for kind, item in sorted(domains.items()):
        identity_item = identity_domains.get(kind)
        if not isinstance(identity_item, dict):
            raise ValueError(f"Composition identity lacks selected domain {kind}")
        if str(item.get("analytical_fingerprint")) != str(
            identity_item.get("analytical_fingerprint")
        ):
            raise ValueError(f"Composition domain identity fingerprint differs for {kind}")
        if str(item.get("contract_version")) != str(identity_item.get("contract_version")):
            raise ValueError(f"Composition domain identity contract differs for {kind}")
        if item.get("analytical_files") != identity_item.get("analytical_files"):
            raise ValueError(f"Composition domain analytical inventory differs for {kind}")
    if any(check.get("is_contradiction") for check in validation.get("consistency_checks") or []):
        raise ValueError("Composition contains a hard cross-domain contradiction")
    if any(
        check.get("status") == "mismatch" for check in validation.get("consistency_checks") or []
    ):
        raise ValueError("Composition contains a mismatched cross-domain consistency check")


def verify_composition_run(run_dir: Path) -> dict:
    """Verify a completed composition checkpoint and all analytical output hashes."""
    run_dir = Path(run_dir)
    checkpoint_path = run_dir / "checkpoint.json"
    if not checkpoint_path.is_file():
        raise ValueError(f"Composition checkpoint missing: {checkpoint_path}")
    checkpoint = _load_json(checkpoint_path)
    digest = checkpoint.get("analytical_fingerprint") or checkpoint.get("fingerprint")
    result_dir = run_dir / "results" / str(digest)
    digest, state, files, execution_name = _verify_inventory(
        result_dir, checkpoint, composition=True
    )
    manifest = _load_json(result_dir / "manifest.json")
    validation = _load_json(result_dir / "validation.json")
    evidence = _load_json(result_dir / "evidence.json")
    identity = _load_json(result_dir / "run_identity.json")
    parameters = _load_json(result_dir / "parameters.json")
    sources = _load_json(result_dir / "sources.json")
    _verify_analytical_fingerprints(result_dir, manifest, validation, evidence, identity, digest)
    if manifest.get("municipality") != validation.get("municipality"):
        raise ValueError("Composition manifest and validation describe different municipalities")
    if manifest.get("municipality") != evidence.get("municipality"):
        raise ValueError("Composition manifest and evidence describe different municipalities")
    if manifest.get("municipality") != sources.get("municipality"):
        raise ValueError("Composition manifest and sources describe different municipalities")
    execution = None
    execution_path = result_dir / execution_name
    if execution_path.is_file():
        execution = _load_json(execution_path)
    return {
        "run_dir": run_dir,
        "result_dir": result_dir,
        "checkpoint": checkpoint,
        "files": files,
        "analytical_files": {
            name: value for name, value in files.items() if name != execution_name
        },
        "execution_name": execution_name,
        "execution": execution,
        "digest": digest,
        "state": state,
        "manifest": manifest,
        "validation": validation,
        "evidence": evidence,
        "identity": identity,
        "parameters": parameters,
        "sources": sources,
    }


def _resolve_upstream_path(run_dir: Path, raw_path):
    if not raw_path:
        return None
    path = Path(str(raw_path))
    if path.is_absolute():
        return path
    candidates = [
        Path.cwd() / path,
        run_dir.parent / path,
        run_dir.parent.parent / path,
        run_dir / path,
    ]
    for candidate in candidates:
        if (candidate / "checkpoint.json").is_file():
            return candidate
    return candidates[0]


def _verify_upstream_domain(domain, candidate, manifest_domain, manifest):
    if candidate.get("kind") != domain:
        raise ValueError(f"Upstream run kind {candidate.get('kind')!r} differs from {domain}")
    fingerprint = candidate.get("analytical_fingerprint") or candidate.get("fingerprint")
    if fingerprint != manifest_domain.get("analytical_fingerprint"):
        raise ValueError(
            f"Upstream {domain} analytical fingerprint differs from composition manifest"
        )
    manifest_files = manifest_domain.get("analytical_files")
    actual_files = candidate.get("analytical_files")
    if isinstance(manifest_files, dict) and actual_files != manifest_files:
        raise ValueError(
            f"Upstream {domain} analytical file inventory differs from composition manifest"
        )
    if domain in SPATIAL_DOMAINS:
        contract = candidate.get("geospatial_contract") or {}
        artifact = (manifest.get("geospatial_artifacts") or {}).get(domain) or {}
        if str(contract.get("contract_version") or "") != str(
            artifact.get("contract_version") or ""
        ):
            raise ValueError(f"Upstream {domain} geospatial contract version differs")
        if sha256(candidate["result_dir"] / "geospatial_contract.json") != str(
            artifact.get("contract_sha256") or ""
        ):
            raise ValueError(f"Upstream {domain} geospatial contract checksum differs")
        layers = artifact.get("layers") or {}
        for layer_name, spec in sorted(layers.items()):
            for kind in ("metric", "web"):
                entry = (spec or {}).get(kind) or {}
                file_name = str(entry.get("file") or "")
                if not file_name or file_name not in candidate["analytical_files"]:
                    raise ValueError(
                        f"Upstream {domain} geospatial layer {layer_name}/{kind} missing"
                    )
                if candidate["analytical_files"][file_name] != entry.get("sha256"):
                    raise ValueError(
                        f"Upstream {domain} geospatial layer {layer_name}/{kind} checksum differs"
                    )
        for dataset_name, entry in sorted((artifact.get("datasets") or {}).items()):
            if dataset_name not in candidate["analytical_files"]:
                raise ValueError(f"Upstream {domain} geospatial dataset {dataset_name} missing")
            if candidate["analytical_files"][dataset_name] != (entry or {}).get("sha256"):
                raise ValueError(
                    f"Upstream {domain} geospatial dataset {dataset_name} checksum differs"
                )
    return candidate


def load_upstream_runs(composition: dict) -> dict:
    """Locate and validate selected upstream domain runs referenced by the composition run.

    Upstream runs are only used as validated analytical inputs. Their filesystem paths
    are never written into the published site. A missing upstream run is recorded as a
    coverage limitation; an existing but inconsistent/tampered run is rejected.
    """
    run_dir = composition["run_dir"]
    manifest = composition["manifest"]
    execution = composition.get("execution") or {}
    selected_paths = execution.get("absolute_selected_paths") or {}
    upstream = {}
    for domain in sorted(manifest.get("domains") or {}):
        raw = selected_paths.get(domain)
        path = _resolve_upstream_path(run_dir, raw)
        if path is None or not (path / "checkpoint.json").is_file():
            upstream[domain] = None
            continue
        try:
            candidate = dependencies.validate_candidate(path)
        except (ValueError, KeyError, OSError, json.JSONDecodeError) as error:
            raise ValueError(f"Upstream validated {domain} dependency rejected: {error}") from error
        _verify_upstream_domain(domain, candidate, manifest["domains"][domain], manifest)
        upstream[domain] = {
            "run_dir": path,
            "result_dir": Path(candidate["result_dir"]),
            "candidate": candidate,
        }
    return upstream


def _upstream_csv(upstream: dict, domain: str, name: str):
    item = upstream.get(domain)
    if not item:
        return []
    path = item["result_dir"] / name
    if not path.is_file():
        return []
    files = item["candidate"].get("analytical_files") or {}
    if name not in files or sha256(path) != files[name]:
        raise ValueError(f"Upstream {domain} file hash differs: {name}")
    return _read_csv(path)


def _upstream_json(upstream: dict, domain: str, name: str):
    item = upstream.get(domain)
    if not item:
        return None
    path = item["result_dir"] / name
    if not path.is_file():
        return None
    files = item["candidate"].get("analytical_files") or {}
    if name not in files or sha256(path) != files[name]:
        raise ValueError(f"Upstream {domain} file hash differs: {name}")
    return _load_json(path)


def _upstream_geojson(upstream: dict, domain: str, name: str):
    item = upstream.get(domain)
    if not item:
        return None
    path = item["result_dir"] / name
    if not path.is_file():
        return None
    files = item["candidate"].get("analytical_files") or {}
    if name not in files or sha256(path) != files[name]:
        raise ValueError(f"Upstream {domain} geospatial file hash differs: {name}")
    payload = _load_json(path)
    if not isinstance(payload, dict) or payload.get("type") != "FeatureCollection":
        raise ValueError(f"Upstream {domain} geospatial layer {name} is not a FeatureCollection")
    if not isinstance(payload.get("features"), list):
        raise ValueError(f"Upstream {domain} geospatial layer {name} lacks features list")
    return payload


def _year_from_value(value):
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return int(value) if float(value).is_integer() else None
    match = re.match(r"^\s*(\d{4})", str(value))
    return int(match.group(1)) if match else None


_FUTURE_SCOPE_TOKENS = (
    "scenario",
    "conditional",
    "horizon",
    "baseline",
    "sensitivity",
    "projection",
    "modelled",
    "forecast",
)


def _finding_beyond_effective_horizon(effective_horizon, domain, finding):
    """Whether a finding belongs to a future scenario beyond the effective horizon."""
    effective = _year_from_value(effective_horizon)
    if effective is None:
        return False
    year = _year_from_value(finding.get("year"))
    horizon_field = _year_from_value(finding.get("demand_horizon_year"))
    if year is not None and year > effective:
        if domain in {"fiscal", "housing-demand"}:
            return True
        kind = str(finding.get("kind") or "").casefold()
        field = str(finding.get("field") or "").casefold()
        status = str(finding.get("original_status") or finding.get("status") or "").casefold()
        if any(token in kind or token in field or token in status for token in _FUTURE_SCOPE_TOKENS):
            return True
    if (
        domain in {"fiscal", "housing-demand"}
        and horizon_field is not None
        and horizon_field > effective
    ):
        return True
    return False


def _indicator_beyond_effective_horizon(effective_horizon, row):
    effective = _year_from_value(effective_horizon)
    if effective is None:
        return False
    year = _year_from_value(row.get("year"))
    if year is None or year <= effective:
        return False
    domain = str(row.get("domain") or "").casefold()
    metric = str(row.get("metric") or "").casefold()
    status = str(row.get("status") or "").casefold()
    if domain in {"fiscal", "housing-demand"}:
        return True
    return any(token in metric or token in status for token in _FUTURE_SCOPE_TOKENS)


class PublicationContext:
    """Verified analytical boundary and gated accessors for public rendering."""

    def __init__(self, composition: dict, upstream: dict, interpretation_path=None, ai_tools=()):
        self.composition = composition
        self.upstream = upstream
        self.manifest = composition["manifest"]
        self.validation = composition["validation"]
        self.evidence = composition["evidence"]
        self.sources = composition["sources"]
        self.municipality = self.manifest["municipality"]
        self.code = str(self.municipality.get("code") or "")
        self.town = str(self.municipality.get("name") or "")
        # Owner release record (public fields) for an approved edition; None for a candidate.
        self.release = None
        self.build_digest = None
        # Optional normalized visitor-analytics configuration (publication_analytics).
        self.analytics = None
        self.highlights = {
            kind: (value or {}).get("highlights") or {}
            for kind, value in (self.manifest.get("domains") or {}).items()
        }
        self.domains = tuple(
            domain for domain in DOMAIN_ORDER if domain in (self.manifest.get("domains") or {})
        )
        request = self.manifest.get("request") or {}
        self.effective_horizon = request.get("horizon")
        self.observed_first = _year_from_value(request.get("first_year"))
        self.observed_through = _year_from_value(request.get("through_year"))
        self.findings = list(self.evidence.get("findings") or [])
        self.all_findings = {finding.get("id"): finding for finding in self.findings}
        self.usable_findings = [
            finding
            for finding in self.findings
            if finding.get("usable") is True
            and finding.get("consumption_status") not in {"rejected", "unavailable"}
            and not _finding_beyond_effective_horizon(
                self.effective_horizon, finding.get("domain"), finding
            )
        ]
        self.beyond_effective_horizon_finding_ids = {
            finding.get("id")
            for finding in self.findings
            if finding.get("usable") is True
            and finding.get("consumption_status") not in {"rejected", "unavailable"}
            and _finding_beyond_effective_horizon(
                self.effective_horizon, finding.get("domain"), finding
            )
        }
        # Single values of compared municipalities stay in the run (issue #74).
        self.withheld_peer_finding_ids = {
            finding.get("id")
            for finding in self.usable_findings
            if waste_publication.is_single_peer_value(finding, self.code)
        }
        self.usable_findings = [
            finding
            for finding in self.usable_findings
            if finding.get("id") not in self.withheld_peer_finding_ids
        ]
        self._by_original = defaultdict(list)
        for finding in self.findings:
            self._by_original[(finding.get("domain"), finding.get("original_id"))].append(finding)
        self._claims = []
        self._claim_counter = 0
        self.page_evidence = defaultdict(set)
        self.referenced_evidence = defaultdict(set)
        self.page_datasets = {}
        self.page_profiles = {}
        self._deferred_claims = []
        self.interpretation_path = interpretation_path
        self.interpretation_text = None
        self.ai_tools = list(ai_tools)
        if interpretation_path is not None:
            self.interpretation_text = Path(interpretation_path).read_text(encoding="utf-8")
        self.page_specs = self._build_page_specs()
        self.indicators = self._load_indicators()
        self.scope = self.manifest.get("request", {}).get("scope_coverage") or {}
        self.scenario_linkage = list(self.manifest.get("scenario_linkage") or [])
        self.geospatial_artifacts = self.manifest.get("geospatial_artifacts") or {}
        self.unavailable_areas = list(self.manifest.get("unavailable_areas") or [])
        self.consistency_checks = list(self.validation.get("consistency_checks") or [])

    def _load_indicators(self):
        path = self.composition["result_dir"] / "integrated_indicators.csv"
        rows = []
        for row in _read_csv(path):
            if (
                str(row.get("usable")).casefold() in {"true", "1"}
                and row.get("consumption_status") not in {"rejected", "unavailable"}
                and not _indicator_beyond_effective_horizon(self.effective_horizon, row)
            ):
                if row.get("domain") == "demography" and row.get("metric") == "population":
                    year = _year_from_value(row.get("year"))
                    if not self.observation_in_scope(year):
                        continue
                    finding = self.all_findings.get(row.get("evidence_id"), {})
                    if not population_summary_matches_period(finding, year):
                        row["evidence_id"] = ""
                rows.append(row)
        return rows

    def observation_in_scope(self, year):
        return (
            year is not None
            and (self.observed_first is None or year >= self.observed_first)
            and (self.observed_through is None or year <= self.observed_through)
        )

    def historical_rows(self, domain, filename):
        return [
            row for row in self.upstream_rows(domain, filename)
            if self.observation_in_scope(_year_from_value(row.get("year")))
        ]

    def _build_page_specs(self):
        specs = [("index", "Přehled")]
        for domain in self.domains:
            if domain in DOMAIN_PAGES:
                specs.append(DOMAIN_PAGES[domain])
        if len(self.domains) > 1:
            specs.append((CROSS_PAGE, "Souvislosti a scénáře"))
        if set(self.domains) & set(SPATIAL_DOMAINS):
            specs.append((MAP_PAGE, "Mapy"))
        specs.append((METHOD_PAGE, "Zdroje, metodika a omezení"))
        return specs

    # ------------------------------------------------------------------ evidence access

    def usable_original(self, domain, original_id):
        for finding in self._by_original.get((domain, original_id), ()):
            if (
                finding.get("usable") is True
                and finding.get("consumption_status") not in {"rejected", "unavailable"}
                and not _finding_beyond_effective_horizon(
                    self.effective_horizon, domain, finding
                )
            ):
                return finding
        return None

    def usable_evidence_ids(self, ids):
        result = []
        for item in ids:
            if not item:
                continue
            finding = self.all_findings.get(str(item))
            if (
                finding
                and finding.get("usable") is True
                and finding.get("consumption_status") not in {"rejected", "unavailable"}
                and not _finding_beyond_effective_horizon(
                    self.effective_horizon, finding.get("domain"), finding
                )
            ):
                result.append(str(item))
        return sorted(set(result))

    def findings_for(self, domain, *, field=None, kind=None, year=None, scenario=None, usable=True):
        result = []
        for finding in self.findings:
            if finding.get("domain") != domain:
                continue
            if usable and not (
                finding.get("usable") is True
                and finding.get("consumption_status") not in {"rejected", "unavailable"}
                and not _finding_beyond_effective_horizon(
                    self.effective_horizon, domain, finding
                )
            ):
                continue
            if field is not None and finding.get("field") != field:
                continue
            if kind is not None and finding.get("kind") != kind:
                continue
            if year is not None and str(finding.get("year")) != str(year):
                continue
            if scenario is not None and str(finding.get("scenario")) != str(scenario):
                continue
            result.append(finding)
        return result

    def first_finding(self, domain, *, field=None, kind=None, year=None, scenario=None):
        found = self.findings_for(
            domain, field=field, kind=kind, year=year, scenario=scenario, usable=True
        )
        return found[0] if found else None

    def indicator(self, domain, metric, *, scenario=None, year=None, status=None):
        matches = []
        for row in self.indicators:
            if row.get("domain") != domain or row.get("metric") != metric:
                continue
            if scenario is not None and str(row.get("scenario") or "") != str(scenario):
                continue
            if year is not None and str(row.get("year") or "") != str(year):
                continue
            if status is not None and row.get("consumption_status") != status:
                continue
            matches.append(row)
        return matches[0] if matches else None

    def metric_status(self, domain, key):
        return (self.highlights.get(domain, {}).get("metric_status") or {}).get(key) or {}

    def highlight_gate(self, domain, metric, value=None, *, digits=0, unit=""):
        """Return a gated display record for a top-level highlight metric."""
        h = self.highlights.get(domain, {})
        entry = (h.get("metric_status") or {}).get(metric) or {}
        if h and metric in h:
            raw = h.get(metric)
        else:
            raw = value
        if entry.get("usable") is False:
            return {
                "value": None,
                "display": "—",
                "usable": False,
                "status": entry.get("status") or "unavailable",
                "consumption_status": entry.get("consumption_status") or "unavailable",
                "evidence_id": entry.get("evidence_id"),
                "reason": entry.get("reason"),
                "metric": metric,
            }
        evidence_id = entry.get("evidence_id")
        if domain == "demography" and evidence_id and metric in {
            "observed_start_population", "observed_end_population", "observed_population_change",
        }:
            first = _year_from_value(h.get("observed_start_year"))
            last = _year_from_value(h.get("observed_end_year"))
            year = first if metric == "observed_start_population" else last
            baseline = first if metric == "observed_population_change" else None
            finding = self.all_findings.get(evidence_id, {})
            if not population_summary_matches_period(finding, year, baseline):
                # Older compositions may cite an endpoint of the full dependency run.
                evidence_id = None
        number = _number(raw)
        display = (
            cz_number(number, digits) if number is not None else ("—" if raw is None else str(raw))
        )
        used_value = raw if raw is not None else value
        return {
            "value": used_value,
            "display": display,
            "usable": raw is not None and entry.get("usable") is not False,
            "status": entry.get("status") or ("validated" if raw is not None else "unavailable"),
            "consumption_status": entry.get("consumption_status")
            or ("validated" if raw is not None else "unavailable"),
            "evidence_id": evidence_id,
            "reason": entry.get("reason"),
            "metric": metric,
        }

    def add_claim(
        self,
        page_slug,
        section,
        label,
        *,
        kind="finding_value",
        evidence_ids=(),
        value=None,
        unit="",
        status="",
        source_reference="",
        note="",
        numeric_check=True,
    ):
        self._claim_counter += 1
        ids = sorted({str(item) for item in evidence_ids if item})
        claim_id = f"CLM-{self._claim_counter:04d}"
        if value is not None and ids and numeric_check:
            for evidence_id in ids:
                finding = self.all_findings.get(evidence_id)
                if (
                    finding
                    and finding.get("usable") is True
                    and isinstance(finding.get("value"), (int, float))
                    and isinstance(value, (int, float))
                ):
                    if not math.isclose(
                        float(finding["value"]), float(value), rel_tol=1e-9, abs_tol=1e-6
                    ):
                        raise ValueError(
                            f"Publication numerical discrepancy for {claim_id}/{evidence_id}"
                        )
        for evidence_id in ids:
            self.referenced_evidence[page_slug].add(evidence_id)
        self._claims.append(
            {
                "claim_id": claim_id,
                "page": page_slug,
                "section": section,
                "kind": kind,
                "label": label,
                "value": "" if value is None else value,
                "unit": unit or "",
                "status": status or "",
                "evidence_ids": ";".join(ids),
                "source_reference": source_reference or "",
                "note": note or "",
            }
        )
        return claim_id

    def defer_claim(self, page_slug, section, label, **kwargs):
        self._deferred_claims.append((page_slug, section, label, kwargs))

    def flush_deferred_claims(self):
        for page_slug, section, label, kwargs in self._deferred_claims:
            self.add_claim(page_slug, section, label, **kwargs)
        self._deferred_claims = []

    def claims(self):
        return list(self._claims)

    # ------------------------------------------------------------------ upstream detail

    def upstream_rows(self, domain, filename):
        return _upstream_csv(self.upstream, domain, filename)

    def upstream_object(self, domain, filename):
        return _upstream_json(self.upstream, domain, filename)

    def upstream_available(self, domain):
        return self.upstream.get(domain) is not None

    def scope_note(self, domain):
        plan = self.scope.get(domain) or {}
        coverage = plan.get("coverage") or {}
        requested = plan.get("requested_scope") or {}
        actual = plan.get("actual_scope") or {}
        issues = coverage.get("issues") or []
        limitations = ((self.manifest.get("domains") or {}).get(domain) or {}).get(
            "limitations"
        ) or []
        unavailable = ((self.manifest.get("domains") or {}).get(domain) or {}).get(
            "unavailable_areas"
        ) or []
        return {
            "status": coverage.get("status"),
            "requested": requested,
            "actual": actual,
            "issues": issues,
            "limitations": limitations,
            "unavailable_areas": unavailable,
        }


def _claim_value_matches(context, evidence_ids, value):
    if value is None or not evidence_ids:
        return True
    for evidence_id in evidence_ids:
        finding = context.all_findings.get(evidence_id)
        if (
            finding
            and isinstance(finding.get("value"), (int, float))
            and isinstance(value, (int, float))
        ):
            if not math.isclose(float(value), float(finding["value"]), rel_tol=1e-9, abs_tol=1e-6):
                return False
    return True


SOURCE_LINE_PLACEHOLDER = "<!--source-providers-->"


def _evidence_note(evidence_ids):
    """Quiet one-line source reference for a block of displayed values.

    Evidence IDs stay machine-readable in ``data-evidence`` (and in the claim/finding
    registers and ``evidence-public.json``); readers see source providers, filled in
    per page by :func:`_fill_source_lines`, and a link to the method page.
    """
    ids = sorted({str(item) for item in evidence_ids if item})
    if not ids:
        return ""
    return (
        f'<p class="source-line" data-evidence="{html.escape(" ".join(ids))}">'
        f"Zdroj: {SOURCE_LINE_PLACEHOLDER}"
        '<a href="zdroje-metodika-a-omezeni.html#overeni">jak jsme počítali a ověřovali</a>'
        "</p>"
    )


# Short Czech names of data providers for reader-facing source lines. Matched in order
# against the provider recorded in the verified source registry.
PROVIDER_SHORT_CS = (
    ("MONITOR", "MONITOR Státní pokladny (MF ČR)"),
    ("Financial Administration", "Finanční správa ČR"),
    ("Ministry of Finance", "Ministerstvo financí ČR"),
    ("Czech Statistical Office", "ČSÚ"),
    ("zeměměřický", "ČÚZK"),
    ("AOPK", "AOPK ČR"),
    ("VÚV", "VÚV TGM"),
    ("e-Sbírka", "e-Sbírka"),
    ("Zákony pro lidi", "Zákony pro lidi"),
    ("NGÚP", "Národní geoportál územního plánování"),
    ("lesnický", "Národní lesnický institut"),
    ("local documented", "podklady obce"),
)


def _provider_short_cs(provider):
    text = str(provider or "")
    for needle, label in PROVIDER_SHORT_CS:
        if needle in text:
            return label
    return None


# Official hosts for registry entries that record a pinned URL but no provider name.
PROVIDER_HOSTS_CS = (("csu.gov.cz", "ČSÚ"), ("czso.cz", "ČSÚ"))


def _provider_from_url_cs(url):
    host = urllib.parse.urlsplit(str(url or "")).hostname or ""
    for suffix, label in PROVIDER_HOSTS_CS:
        if host == suffix or host.endswith("." + suffix):
            return label
    return None


def _source_provider_names(context, evidence_ids):
    entries = getattr(context, "_public_source_entries_cache", None)
    if entries is None:
        entries = _public_source_entries(context)
        context._public_source_entries_cache = entries
    names = []
    for evidence_id in evidence_ids:
        finding = context.all_findings.get(evidence_id) or {}
        source_ids = (
            finding.get("resolved_source_ids")
            or finding.get("source_ids")
            or ([finding["source_id"]] if finding.get("source_id") else [])
        )
        for source_id in source_ids:
            entry = entries.get(str(source_id)) or {}
            name = _provider_short_cs(entry.get("provider")) or _provider_from_url_cs(entry.get("url"))
            if name and name not in names:
                names.append(name)
    return names


def _fill_source_lines(context, body):
    def replace(match):
        ids = html.unescape(match.group(2)).split()
        names = _source_provider_names(context, ids)
        label = (", ".join(names) if names else "ověřené výstupy frameworku") + " · "
        return match.group(1) + match.group(3).replace(
            SOURCE_LINE_PLACEHOLDER, html.escape(label), 1
        )

    return re.sub(
        r'(<p class="source-line" data-evidence="([^"]*)">)(.*?</p>)',
        replace,
        body,
        flags=re.DOTALL,
    )


# Upstream assumption texts are validated analytical outputs and stay unchanged there;
# reader pages replace internal English working terms with plain Czech equivalents.
READER_TERM_REPLACEMENTS = (
    (r"\bjsou drženy na baseline\b", "jsou drženy na výchozích hodnotách"),
    (r"\bna baseline počtu\b", "na výchozím počtu"),
    (r"\bna baseline hrubé výměře\b", "na výchozí hrubé výměře"),
    (r"\bškálováno proxy podílem\b", "odvozeno z podílu"),
    (r"\bškálováno proxy\b", "odvozeno z"),
    (r"\bjde o proxy za\b", "jde o náhradní ukazatel za"),
    (r"\s*\(baseline\)", ""),
    (r"\bbaseline\b", "výchozí hodnota"),
    (r"\bproxy\b", "náhradní ukazatel"),
)


def _reader_terms(text):
    result = str(text)
    for pattern, replacement in READER_TERM_REPLACEMENTS:
        result = re.sub(pattern, replacement, result)
    return result


def _price_index_cs(name):
    text = str(name or "—")
    if "consumer price" in text:
        code = re.search(r"\b(CEN\w+)", text)
        return "index spotřebitelských cen ČSÚ (průměrná roční míra inflace" + (
            f", tabulka {code.group(1)})" if code else ")"
        )
    return text


def _money_cs(value, *, signed=False):
    """Rounded CZK amount for reader prose (exact values stay in tables and claims)."""
    number = _number(value)
    if number is None:
        return "—"
    return f"{cz_compact(number, money=True, signed=signed)}\u00a0Kč"


def _area_cs(value_m2):
    """Area for reader prose: hectares from one hectare up, square metres below."""
    number = _number(value_m2)
    if number is None:
        return "—"
    if abs(number) >= 10_000:
        return f"{cz_number(number / 10_000, 0)}\u00a0ha"
    return f"{cz_number(number, 0)}\u00a0m²"


def _caveat_box(text, title="Důležité omezení", *, key=None):
    """Prominent box for a limitation that changes how a section's numbers are read.

    ``key`` marks a general statement from ``publication_texts``; such boxes render at
    most once per page (see :func:`_reader_cleanup`).
    """
    key_attr = f' data-text-key="{html.escape(key)}"' if key else ""
    return (
        f'<aside class="caveat" role="note"{key_attr}><p><strong>{html.escape(title)}</strong> '
        f"{text}</p></aside>"
    )


def _unavailable_note(text, title="Nedostupné"):
    """Visible statement that a result is unavailable in this verified run.

    Availability is stated plainly where the result would be, without the alarm styling
    reserved for limitations that change how displayed numbers are read.
    """
    return (
        f'<p class="unavailable-note" role="note"><strong>{html.escape(title)}:</strong> '
        f"{text}</p>"
    )


def _method_note(text, title=None, *, key=None):
    """Quiet factual note (price index, reference dates, checks, coverage counts)."""
    key_attr = f' data-text-key="{html.escape(key)}"' if key else ""
    title_html = f"<strong>{html.escape(title)}:</strong> " if title else ""
    return f'<p class="method-note"{key_attr}>{title_html}{text}</p>'


def _dedupe_keyed_blocks(body):
    """Keep only the first block carrying each ``data-text-key`` on a page."""
    seen = set()

    def replace(match):
        key = match.group(2)
        if key in seen:
            return ""
        seen.add(key)
        return match.group(0)

    return re.sub(
        r'<(aside|p)\b[^>]*\bdata-text-key="([^"]+)"[^>]*>.*?</\1>',
        replace,
        body,
        flags=re.DOTALL,
    )


def _dedupe_identical_paragraphs(body, min_chars=60):
    """Drop a prose paragraph that repeats, word for word, an earlier one on the page.

    Tables, per-item cards and source lines are left untouched: they are records, not
    prose, and each card or table must stay self-contained.
    """
    protected = [
        match.span()
        for match in re.finditer(
            r"<(table|article|figure|noscript)\b.*?</\1>", body, flags=re.DOTALL
        )
    ]

    def inside(position):
        return any(start <= position < end for start, end in protected)

    seen = set()
    pieces = []
    last = 0
    for match in re.finditer(r"<p\b([^>]*)>(.*?)</p>", body, flags=re.DOTALL):
        attrs, inner = match.group(1), match.group(2)
        if "<p" in inner or "source-line" in attrs or inside(match.start()):
            continue
        text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", inner))).strip()
        if len(text) < min_chars:
            continue
        if text in seen:
            pieces.append(body[last : match.start()])
            last = match.end()
            continue
        seen.add(text)
    pieces.append(body[last:])
    return "".join(pieces)


def _dedupe_table_hints(body):
    """Show the scroll hint for wide tables once per page; later tables rely on the
    focusable, labelled scroll region and the visual overflow affordance."""
    pattern = re.compile(r'<p class="table-hint">.*?</p>', flags=re.DOTALL)
    hints = list(pattern.finditer(body))
    if len(hints) <= 1:
        return body
    keep = next(
        (
            match
            for match in hints
            if body.startswith('<div class="table-wrap wide-wrap"', match.end())
        ),
        hints[0],
    )
    return pattern.sub(lambda match: match.group(0) if match.start() == keep.start() else "", body)


def _reader_cleanup(context, body):
    body = _fill_source_lines(context, body)
    body = _dedupe_keyed_blocks(body)
    body = _dedupe_identical_paragraphs(body)
    body = _dedupe_table_hints(body)
    return body


def _section(title, body, anchor=""):
    attr = f' id="{html.escape(anchor)}"' if anchor else ""
    return f'<section class="finding"{attr}><h2>{html.escape(title)}</h2>{body}</section>'


def _metric_table(rows, caption):
    columns = [
        ("Ukazatel", "text"),
        ("Hodnota", "num"),
        ("Jednotka", "text"),
        ("Stav", "text"),
        ("Období / scénář", "text"),
    ]
    return table_html(caption, columns, rows)




# ---------------------------------------------------------------------- static SVG charts


AGE_CONCEPT_CS = {
    "Census usual residence, 2021-03-26; annual opening remains separate": (
        "obvyklý pobyt k 26. 3. 2021; výchozí roční stav obyvatel je veden zvlášť"
    ),
}
YEAR_COLUMNS = {"Rok", "Horizont", "První rok", "Poslední rok", "Výchozí rok", "Cílový rok"}
QUIET_TABLE_STATUSES = {"ověřeno", "pozorováno", "vypočteno"}
EMPTY_CELLS = {"", "—"}


def _descriptive_column(name):
    return str(name).startswith("Stav") or name in {"Jednotka", "Poznámka"}


def _cell_text(cell):
    return html.unescape(re.sub(r"<[^>]+>", "", str(cell))).strip()


def table_html(caption, columns, rows, ident=""):
    """Composition table with reader-facing normalization (issue #38).

    Years are printed without digit grouping, unit codes in a "Jednotka" column are
    translated, descriptive columns (status, unit, note) that are empty in every row are
    omitted and a status column that
    is the same for every row is stated once in the caption (validated statuses are not
    stated at all). Values themselves are never changed or dropped.
    """
    columns = list(columns)
    rows = [list(row) for row in rows]
    for index, (name, _kind) in enumerate(columns):
        if name in YEAR_COLUMNS:
            for row in rows:
                if index < len(row) and re.fullmatch(r"\d[\s\u00a0]\d{3}", _cell_text(row[index])):
                    row[index] = re.sub(r"[\s\u00a0]", "", _cell_text(row[index]))
        if name == "Jednotka":
            for row in rows:
                if index < len(row):
                    row[index] = unit_cs(_cell_text(row[index]))
    keep = []
    caption_notes = []
    for index, (name, _kind) in enumerate(columns):
        values = [_cell_text(row[index]) for row in rows if index < len(row)]
        # Data columns keep their dashes: they state that a value is unavailable. Only an
        # empty descriptive column (status, unit, note) is noise.
        if (
            index > 0
            and _descriptive_column(name)
            and len(values) > 1
            and all(value in EMPTY_CELLS for value in values)
        ):
            continue
        if index > 0 and name == "Stav" and len(values) > 1 and len(set(values)) == 1:
            if values[0] not in QUIET_TABLE_STATUSES:
                caption_notes.append(f"stav všech hodnot: {values[0]}")
            continue
        keep.append(index)
    if len(keep) != len(columns):
        columns = [columns[index] for index in keep]
        rows = [[row[index] for index in keep if index < len(row)] for row in rows]
    if caption_notes:
        caption = f"{caption} ({'; '.join(caption_notes)})"
    return _edition_table_html(caption, columns, rows, ident)


def _value_bars(caption, unit, values, *, kinds=None, legend=(), own_scale=0):
    """Bar chart from ``(label, value, lower, upper, status, note)`` tuples.

    Bounds without a value are drawn as an outlined range and never presented as an exact
    value. ``own_scale`` = n gives every n consecutive rows their own axis, for groups of
    rows in different units.
    """
    rows = []
    for index, row in enumerate(values):
        if row[1] is not None or (row[2] is not None and row[3] is not None):
            rows.append((*row[:5], (kinds or {}).get(index, "main"), index))
    if not rows:
        return "<p>Graf nelze zobrazit: nejsou dostupné použitelné hodnoty.</p>"

    def numbers(group):
        return [
            float(number)
            for _label, value, lower, upper, *_rest in group
            for number in ((value,) if value is not None else (lower, upper))
        ]

    items, longest = [], 0
    for label, value, lower, upper, status, kind, index in rows:
        group = [row for row in rows if not own_scale or row[6] // own_scale == index // own_scale]
        domain = chart_components.bar_domain(numbers(group))
        if value is not None:
            if unit == "Kč":
                text = cz_compact(value, money=True, signed=float(value) < 0)
            else:
                text = cz_number(value, 1 if abs(float(value)) % 1 else 0)
            negative = kind == "main" and float(value) < 0
            marks = [(0, value, "second" if negative else kind)]
            note = ""
        else:
            text = f"{cz_number(lower, 0)}–{cz_number(upper, 0)}"
            marks = [(lower, upper, "range")]
            note = status_cs(status or "bounded")
        longest = max(longest, len(text))
        items.append(
            chart_components.bar_row(label, chart_components.bar_line(marks, text, domain), note)
        )
    return chart_components.bar_chart(caption, items, value_chars=longest + 1, legend=legend)


def _exact_values(table, summary="Zobrazit přesné roční hodnoty"):
    """Long exact-value tables stay complete and script-free but start collapsed."""
    return (
        f'<details class="exact-values"><summary>{html.escape(summary)}</summary>'
        f"{table}</details>"
    )


def _range_cs(lower, upper):
    """Bounds as reader text; a missing side is said in words, never shown as "85–—"."""
    lower_missing = lower in EMPTY_CELLS
    upper_missing = upper in EMPTY_CELLS
    if lower_missing and upper_missing:
        return "—"
    if upper_missing:
        return f"alespoň {lower}"
    if lower_missing:
        return f"nejvýše {upper}"
    return f"{lower}–{upper}"


def _cz_count(count, one, few, many):
    """Czech noun form for a count: 1 ukazatel, 2 ukazatele, 5 ukazatelů."""
    if count == 1:
        return f"{count} {one}"
    if 2 <= count <= 4:
        return f"{count} {few}"
    return f"{count} {many}"


def _explorer_scope_note(data, indicators, title, entity_forms=None):
    """Visible statement of what an explorer offers, computed from its dataset.

    Readers see the number and names of the available indicators and, for scenario
    explorers, how many scenarios are shown first out of how many, before touching a
    selector and also without JavaScript (issue #35).
    """
    labels = [data["indicators"][key]["label"] for key in indicators]
    offered = [_cz_count(len(labels), "ukazatel", "ukazatele", "ukazatelů")]
    shown = ["první ukazatel" if len(labels) > 1 else "tento ukazatel"]
    entities = data.get("entities") or {}
    if entity_forms and len(entities) > 1:
        featured = [key for key in data.get("featured") or [] if key in entities]
        featured_count = len(featured) or 1
        offered.append(_cz_count(len(entities), *entity_forms))
        if featured_count >= len(entities):
            every = "všechny" if 2 <= len(entities) <= 4 else "všech"
            shown.append(f"{every} {_cz_count(len(entities), *entity_forms)}")
        else:
            shown.append(f"{featured_count} z {_cz_count(len(entities), *entity_forms)}")
    return (
        '<p class="explorer-scope">'
        f"Graf „{html.escape(title)}“ nabízí {' a '.join(offered)}; zobrazen je nejprve "
        f"{' a '.join(shown)}. Ukazatele: {html.escape(', '.join(labels))}. Přesné "
        f"hodnoty grafu „{html.escape(title)}“ jsou v tabulkách pod ním.</p>"
    )


def _dataset_exact_tables(data, groups, summary):
    """Complete exact tables for a single-municipality explorer dataset (issue #35).

    The cells are read from the dataset itself, so every chart value appears in a table
    with the same rounding. ``groups`` is a sequence of ``(title, keys)`` or
    ``(title, keys, anchor)``; each group becomes its own collapsed, script-free
    disclosure. Every indicator of the dataset must belong to exactly one group,
    otherwise rendering is refused, so a newly added chart metric cannot be left
    without its exact values.
    """
    indicators = data["indicators"]
    grouped = [key for group in groups for key in group[1] if key in indicators]
    if len(grouped) != len(set(grouped)):
        raise ValueError("An explorer indicator is assigned to more than one table")
    missing = [key for key in indicators if key not in grouped]
    if missing:
        raise ValueError(f"Explorer indicators without an exact table: {missing}")
    code = data.get("highlight") or next(iter(data.get("entities") or {}), None)
    years = data["years"]
    blocks = []
    for group in groups:
        title, keys = group[0], [key for key in group[1] if key in indicators]
        anchor = group[2] if len(group) > 2 else ""
        if not keys:
            continue
        columns = [("Rok", "num")]
        series = []
        for key in keys:
            variant = indicators[key]["variants"]["abs"]
            unit = unit_cs(variant.get("unit") or "")
            label = indicators[key]["label"]
            columns.append((f"{label} ({unit})" if unit else label, "num"))
            series.append(((variant.get("values") or {}).get(code) or [], variant.get("digits", 0)))
        rows = []
        for index, year in enumerate(years):
            row = [year]
            for values, digits in series:
                row.append(_format_cell(values[index] if index < len(values) else None, digits))
            rows.append(row)
        count = _cz_count(len(keys), "ukazatel", "ukazatele", "ukazatelů")
        lowered = title[:1].lower() + title[1:]
        label = f"{summary}: {lowered} ({count})" if len(groups) > 1 else f"{summary} ({count})"
        block = _exact_values(table_html(title, columns, rows), label)
        if anchor:
            block = block.replace(
                '<details class="exact-values">',
                f'<details class="exact-values" id="{html.escape(anchor)}">',
                1,
            )
        blocks.append(block)
    return "".join(blocks)


def _format_cell(value, digits=0):
    if value is None or value == "":
        return "—"
    number = _number(value)
    if number is None:
        return html.escape(str(value))
    return html.escape(cz_number(number, digits))


# ---------------------------------------------------------------------- maps


def _iter_points(geometry):
    if not isinstance(geometry, dict):
        return
    gtype = geometry.get("type")
    coords = geometry.get("coordinates")
    if gtype == "Point":
        yield coords
    elif gtype == "MultiPoint":
        yield from (coords or [])
    elif gtype in {"LineString", "MultiLineString"}:
        seq = coords or []
        if gtype == "LineString":
            seq = [seq]
        for line in seq:
            yield from (line or [])
    elif gtype in {"Polygon", "MultiPolygon"}:
        polys = coords or []
        if gtype == "Polygon":
            polys = [polys]
        for poly in polys:
            for ring in poly or []:
                yield from (ring or [])
    elif gtype == "GeometryCollection":
        for part in geometry.get("geometries") or []:
            yield from _iter_points(part)


def _validate_coordinate(point, source):
    if not isinstance(point, (list, tuple)) or len(point) < 2:
        raise ValueError(f"Invalid coordinate in {source}")
    lon, lat = _number(point[0]), _number(point[1])
    if lon is None or lat is None or not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise ValueError(f"Invalid geospatial coordinate in {source}")
    return lon, lat


def _rdp(points, tolerance):
    if len(points) <= 2:
        return points
    start, end = points[0], points[-1]
    dx, dy = end[0] - start[0], end[1] - start[1]
    denom = dx * dx + dy * dy
    max_dist = -1.0
    index = 0
    for i in range(1, len(points) - 1):
        px, py = points[i]
        if denom == 0:
            dist = math.hypot(px - start[0], py - start[1])
        else:
            t = max(0.0, min(1.0, ((px - start[0]) * dx + (py - start[1]) * dy) / denom))
            dist = math.hypot(px - (start[0] + t * dx), py - (start[1] + t * dy))
        if dist > max_dist:
            max_dist = dist
            index = i
    if max_dist <= tolerance:
        return [start, end]
    left = _rdp(points[: index + 1], tolerance)
    right = _rdp(points[index:], tolerance)
    return left[:-1] + right


def _project_coords(points, bounds, width=1000, height=650):
    min_lon, min_lat, max_lon, max_lat = bounds
    mid_lat = math.radians((min_lat + max_lat) / 2.0)
    coslat = max(0.05, math.cos(mid_lat))
    span_x = max(1e-9, (max_lon - min_lon) * coslat)
    span_y = max(1e-9, max_lat - min_lat)
    scale = min((width - 24) / span_x, (height - 24) / span_y)
    offset_x = (width - span_x * scale) / 2.0
    offset_y = (height - span_y * scale) / 2.0
    projected = [
        (offset_x + (lon - min_lon) * coslat * scale, offset_y + (max_lat - lat) * scale)
        for lon, lat in points
    ]
    return projected


def _ring_path(ring, bounds, tolerance, width, height):
    projected = _project_coords(ring, bounds, width, height)
    # Deterministic presentation-only simplification; never used to recompute areas.
    simplified = _rdp(projected, tolerance)
    if len(simplified) < 4:
        simplified = projected
    if simplified[0] != simplified[-1] and len(simplified) > 1:
        simplified.append(simplified[0])
    coords = [f"{round(x, 1):.1f} {round(y, 1):.1f}" for x, y in simplified]
    return "M" + "L".join(coords) + "Z"


def _geometry_to_paths(geometry, bounds, tolerance, width, height):
    if not isinstance(geometry, dict):
        return None, None, None
    gtype = geometry.get("type")
    coords = geometry.get("coordinates")
    if gtype == "Polygon":
        rings = []
        for ring in coords or []:
            if not ring:
                continue
            clean = [_validate_coordinate(pt, "polygon") for pt in ring]
            if clean:
                rings.append(_ring_path(clean, bounds, tolerance, width, height))
        return "polygon", "".join(rings), None
    if gtype == "MultiPolygon":
        rings = []
        for poly in coords or []:
            for ring in poly or []:
                if not ring:
                    continue
                clean = [_validate_coordinate(pt, "multipolygon") for pt in ring]
                if clean:
                    rings.append(_ring_path(clean, bounds, tolerance, width, height))
        return "polygon", "".join(rings), None
    if gtype == "Point":
        lon, lat = _validate_coordinate(coords, "point")
        x, y = _project_coords([(lon, lat)], bounds, width, height)[0]
        return "point", None, (round(x, 1), round(y, 1))
    if gtype == "MultiPoint":
        points = []
        for pt in coords or []:
            lon, lat = _validate_coordinate(pt, "multipoint")
            x, y = _project_coords([(lon, lat)], bounds, width, height)[0]
            points.append((round(x, 1), round(y, 1)))
        return "points", None, points
    if gtype == "GeometryCollection":
        paths = []
        points = []
        for part in geometry.get("geometries") or []:
            kind, path, point = _geometry_to_paths(part, bounds, tolerance, width, height)
            if path:
                paths.append(path)
            if kind == "point" and point:
                points.append(point)
            elif kind == "points" and point:
                points.extend(point)
        if paths:
            return "polygon", "".join(paths), None
        if points:
            return "points", None, points
        return None, None, None
    return None, None, None


def _constraint_group_identity(props):
    props = props or {}
    source_id = str(props.get("constraint_source_id") or props.get("source_id") or "").strip()
    layer_id = str(props.get("constraint_layer_id") or "").strip()
    descriptor = str(props.get("constraint_descriptor_id") or "").strip()
    layer_name = str(props.get("constraint_layer_name") or "").strip()
    family = str(props.get("constraint_family") or "").strip().lower()
    if (
        family == "soil"
        or source_id == "bpej"
        or layer_id.startswith("soil_bpej")
        or descriptor.startswith("bpej:")
        or "bpej" in layer_name.lower()
    ):
        protection_class = "neuvedena"
        for value in (layer_id, descriptor, layer_name):
            match = re.search(r"soil_bpej_class_([IVX]+)", value, re.I) or re.search(
                r"třída ochrany\s+([IVX]+)", value, re.I
            )
            if match:
                candidate = match.group(1).upper()
                if candidate in SOIL_PROTECTION_CLASSES:
                    protection_class = candidate
                    break
        catalog_key = (
            "soil_class:" + protection_class
            if protection_class in SOIL_PROTECTION_CLASSES
            else "soil_class:neuvedena"
        )
        return {
            "kind": "soil",
            "key": "soil_protection",
            "class": protection_class,
            "period": None,
            "title": SOIL_PROTECTION_TITLE,
            "ui_group": "soil_protection",
            "catalog_key": catalog_key,
            "family": "soil",
            "source_id": source_id or "bpej",
        }
    if (
        family == "flood"
        or source_id.startswith("flood_")
        or layer_id.startswith("flood_")
        or descriptor.startswith("flood_")
    ):
        combined = " ".join((source_id, layer_id, descriptor, layer_name)).lower()
        if "active_zone" in combined or "aktivní zóna" in combined:
            return {
                "kind": "flood_active",
                "key": "flood_active_zone",
                "class": None,
                "period": None,
                "title": FLOOD_ACTIVE_TITLE,
                "ui_group": "flood_primary",
                "catalog_key": "flood_active_zone",
                "family": "flood",
                "source_id": source_id or "flood_active_zone",
            }
        period = None
        match = re.search(r"flood_q(\d+)", combined) or re.search(
            r"periodicitou\s+(\d+)\s+let", combined
        )
        if match:
            period = int(match.group(1))
        elif "q100" in combined or "100 let" in combined:
            period = 100
        if period == 100:
            return {
                "kind": "flood_return",
                "key": "flood_q100",
                "class": None,
                "period": 100,
                "title": FLOOD_Q100_TITLE,
                "ui_group": "flood_primary",
                "catalog_key": "flood_q100",
                "family": "flood",
                "source_id": source_id or "flood_q100",
            }
        if period is not None:
            key = f"flood_q{period}"
            return {
                "kind": "flood_return",
                "key": key,
                "class": None,
                "period": period,
                "title": f"Záplavové území Q{period}",
                "ui_group": "flood_secondary",
                "catalog_key": key,
                "family": "flood",
                "source_id": source_id or key,
            }
        return {
            "kind": "flood_return",
            "key": "flood_other",
            "class": None,
            "period": None,
            "title": layer_name or "Záplavové území",
            "ui_group": "flood_secondary",
            "catalog_key": "flood_other",
            "family": "flood",
            "source_id": source_id or "flood_other",
        }
    base_key = (
        layer_id
        or descriptor.split(":", 1)[0]
        or source_id
        or layer_name
        or "constraint"
    )
    base_key = re.sub(r"[^A-Za-z0-9_-]+", "_", base_key).strip("_") or "constraint"
    key = "other:" + base_key
    title = (
        layer_name
        or CONSTRAINT_LAYER_LABELS_CS.get(source_id)
        or CONSTRAINT_LAYER_LABELS_CS.get(layer_id)
        or source_id
        or "Ověřené omezení"
    )
    return {
        "kind": "other",
        "key": key,
        "class": None,
        "period": None,
        "title": title,
        "ui_group": "other_constraints",
        "catalog_key": key,
        "family": family or "other",
        "source_id": source_id or base_key,
    }


def _constraint_soil_enrichment(props, protection_class):
    extra = {"soil_protection_class": protection_class}
    code = str(props.get("bpej_code") or "").strip()
    raw_props = None
    raw_json = props.get("source_properties_json")
    if isinstance(raw_json, dict):
        raw_props = raw_json
    elif isinstance(raw_json, str) and raw_json.strip():
        try:
            parsed = json.loads(raw_json)
        except (TypeError, ValueError):
            parsed = None
        if isinstance(parsed, dict):
            raw_props = parsed
    if raw_props is not None:
        if not code:
            raw_code = raw_props.get("nazev")
            if isinstance(raw_code, str):
                code = raw_code.strip()
        valid_from, from_status = _bpej_epoch_date(raw_props.get("platiod"))
        valid_to, to_status = _bpej_epoch_date(raw_props.get("platido"))
        if valid_from is not None and from_status == "valid":
            extra["bpej_valid_from"] = valid_from.isoformat()
        if valid_to is not None and to_status == "valid":
            extra["bpej_valid_to"] = valid_to.isoformat()
    if re.fullmatch(r"\d{5}", code):
        extra["bpej_code"] = code
    return extra


def _constraint_legal_label(values):
    labels = []
    for value in sorted({str(item) for item in values if str(item)}):
        labels.append(CONSTRAINT_STATUS_LABELS_CS.get(value, value))
    return ", ".join(labels) if labels else "neuvedeno"


def _constraint_catalog_status(row):
    status = str((row or {}).get("coverage_status") or "").strip()
    if status == "verified_absent":
        absence_auth = str((row or {}).get("absence_authoritative") or "").strip().lower()
        explicitly_incomplete = any(
            str((row or {}).get(key) or "").strip().lower() == "false"
            for key in ("inventory_complete", "spatial_coverage_complete")
        )
        if explicitly_incomplete or absence_auth in {"false", "0", "no"}:
            return (
                "no_overlap_not_verified_absence",
                "bez překryvu, ale ověřená úplnost pokrytí není potvrzena; není to ověřená nepřítomnost jevu",
            )
        return "verified_absence", "ověřená nepřítomnost jevu v ověřeném pokrytí"
    if status == "available_no_overlap_in_declared_layer":
        return (
            "no_overlap_not_verified_absence",
            "bez překryvu ve vyhlášené vrstvě; není to ověřená nepřítomnost jevu",
        )
    if status == "available_no_overlap_not_verified_absence":
        return (
            "no_overlap_not_verified_absence",
            "bez překryvu, ale úplnost pokrytí není ověřena; není to ověřená nepřítomnost jevu",
        )
    if status in {
        "unavailable",
        "source_features_rejected",
        "source_geometry_rejected",
        "historical_coverage_unavailable_current_snapshot_only",
    } or status.startswith("partial") or status == "rejected_local_adapter_inventory":
        return (
            "unavailable",
            "chybějící nebo neúplné ověřené pokrytí; není to ověřená nepřítomnost jevu",
        )
    if status in {"available_with_overlap", "unverified_coverage_with_overlap"}:
        return "available", "ověřené pokrytí s překryvem v obci"
    return "unavailable", "pokrytí není v ověřených datech jednoznačně dostupné"


def _constraint_coverage_note_text(
    identity,
    *,
    coverage_statuses,
    coverage_semantics_values,
    row=None,
):
    kind = identity["kind"]
    legal = _constraint_legal_label(
        [row.get("legal_status")] if row and row.get("legal_status") else []
    )
    if kind == "soil":
        text = (
            "BPEJ pokrývá zemědělské půdní jednotky; chybějící polygon neznamená právní "
            "přípustnost využití ani nepřítomnost půdní hodnoty. Třídy I a II jsou vysoce "
            "chráněné, nejsou však automaticky nezastavitelné. Chybějící nebo neúplné "
            "pokrytí není ověřenou nepřítomností jevu. Vizuální překryv v mapě je orientační "
            "a není rozhodnutím o povolení stavby; právní závěry a způsobilost k výstavbě "
            "vycházejí z ověřených podkladů."
        )
        if legal and legal != "neuvedeno":
            text += " Právní stav podle ověřených dat: " + legal + "."
    elif kind == "flood_active":
        text = (
            "Vrstva zobrazuje ověřené vymezení aktivní zóny záplavového území; obsahuje "
            "pouze vyhlášená vymezení, nejde o úplnou hydrologickou mapu rizika. "
            "Vodní toky bez zmapovaného záplavového území v ní nejsou. Chybějící nebo "
            "částečná data nejsou ověřenou nepřítomností jevu. Vizuální překryv v mapě je "
            "orientační screening, není samostatným zákazem výstavby ani rozhodnutím o "
            "povolení; právní závěry a způsobilost k výstavbě vycházejí z ověřených "
            "podkladů a ověřte konkrétní rozhodnutí vodoprávního úřadu."
        )
        if legal and legal != "neuvedeno":
            text += " Právní stav podle ověřených dat: " + legal + "."
    elif kind == "flood_return":
        text = (
            "Vrstva zobrazuje ověřenou vrstvu záplavového území pro zvolenou návratovou "
            "dobu. Obsahuje pouze vyhlášená vymezení, nejde o úplnou hydrologickou mapu "
            "rizika; vodní toky bez zmapovaného záplavového území v ní nejsou. "
            "Chybějící nebo částečná data nejsou ověřenou nepřítomností jevu. Vizuální "
            "překryv v mapě je orientační a není samostatným zákazem výstavby ani "
            "rozhodnutím o povolení; právní závěry a způsobilost k výstavbě vycházejí z "
            "ověřených podkladů."
        )
        if legal and legal != "neuvedeno":
            text += " Právní stav podle ověřených dat: " + legal + "."
    else:
        semantics = []
        for value in sorted(str(item) for item in coverage_semantics_values if str(item)):
            semantics.append(
                {
                    "complete_registry": "úplný registr",
                    "complete_cadastral_inventory": "úplný katastrální inventář",
                    "declared_designations_only": "pouze vyhlášená vymezení",
                    "complete_national_agricultural_mapping": "úplné národní mapování",
                    "not_publicly_available": "veřejně nedostupné",
                }.get(value, value)
            )
        text = "Ověřená vrstva omezení převzatá z ověřeného běhu."
        if semantics:
            text += " Význam pokrytí: " + ", ".join(semantics) + "."
        text += (
            " Chybějící nebo částečná vrstva není ověřenou nepřítomností omezení. "
            "Vizuální překryv v mapě je orientační a není rozhodnutím o stavebním povolení; "
            "právní závěry a způsobilost k výstavbě vycházejí z ověřených podkladů."
        )
        if legal and legal != "neuvedeno":
            text += " Právní stav podle ověřených dat: " + legal + "."
    statuses = [str(item) for item in coverage_statuses if str(item)]
    if statuses and any(item != "available_with_overlap" for item in statuses):
        text += " Stav ověřeného pokrytí: " + "; ".join(
            sorted({_constraint_catalog_status({"coverage_status": item})[1] for item in statuses})
        ) + "."
    return text


def _constraint_validity_note_text(identity, *, statuses, known_values):
    if identity["kind"] in {"flood_active", "flood_return"}:
        if "service_metadata_undated" in statuses or not any(known_values):
            return (
                "Zdroj této záplavové vrstvy nemá v ověřených datech uvedeno datum platnosti "
                "(jde o nedatovaný stav služby). Datum sestavení webu ani datum územního "
                "plánu nejsou datem platnosti vrstvy."
            )
        return (
            "Datum platnosti vrstvy není v ověřených datech doloženo jako souhrnné datum; "
            "datum sestavení webu ani datum územního plánu nejsou datem platnosti vrstvy."
        )
    if identity["kind"] == "soil":
        return (
            "Platnost jednotlivých BPEJ prvků je podle jejich zdrojových atributů; "
            "souhrnné datum platnosti vrstvy není v datech doloženo. Datum sestavení webu "
            "ani datum územního plánu nejsou datem platnosti vrstvy."
        )
    if "service_metadata_undated" in statuses or not any(known_values):
        return (
            "Zdroj vrstvy nemá v ověřených datech uvedeno datum platnosti; datum "
            "sestavení webu ani datum územního plánu nejsou datem platnosti vrstvy."
        )
    if "phase8a_field_level_reference_dates" in statuses:
        return (
            "Referenční data jsou u jednotlivých prvků převzata z ověřené fáze 8A "
            "(katastrální data); souhrnné datum platnosti vrstvy není použito."
        )
    return (
        "Platnost nebo referenční data jsou uvedena u jednotlivých prvků podle ověřeného "
        "zdroje; datum sestavení webu ani datum územního plánu nejsou datem platnosti vrstvy."
    )


def _constraint_layer_description(identity, *, legal_statuses, designation_statuses):
    legal = _constraint_legal_label(legal_statuses)
    if identity["kind"] == "flood_active":
        text = (
            "Aktivní zóna záplavového území. Zobrazuje ověřené vymezení aktivní zóny "
            "záplavového území. Vizuální překryv v mapě pouze ukazuje vzájemnou polohu "
            "vrstev; právní závěry a způsobilost k výstavbě vycházejí z příslušných "
            "ověřených podkladů."
        )
    elif identity["kind"] == "flood_return":
        period = identity.get("period")
        if period == 100:
            text = (
                "Záplavové území Q100. Zobrazuje ověřenou vrstvu záplavového území "
                "s periodicitou 100 let (tzv. stoletá voda)."
            )
        elif period:
            text = (
                f"Záplavové území Q{period}. Zobrazuje ověřenou vrstvu záplavového území "
                f"s periodicitou {period} let."
            )
        else:
            text = (
                "Záplavové území podle návratové doby. Zobrazuje ověřenou vrstvu "
                "záplavového území."
            )
        if "descriptive_return_period_layer" in designation_statuses:
            text += (
                " V ověřených datech je vedena jako popisná vrstva návratové doby, "
                "nikoli jako samostatně ověřené právní vymezení."
            )
        text += (
            " Aktivní zóna záplavového území je samostatný přepínač. Vizuální překryv v mapě "
            "pouze ukazuje vzájemnou polohu vrstev; právní závěry a způsobilost k výstavbě "
            "vycházejí z příslušných ověřených podkladů."
        )
    elif identity["kind"] == "soil":
        text = (
            "Ochrana zemědělské půdy – BPEJ. Zobrazuje ověřené polygony bonitovaných "
            "půdně ekologických jednotek zařazené do tříd ochrany půdy I–V. Třídy "
            "ochrany půdy I a II jsou v mapě i legendě výrazně odlišeny vzorem a "
            "obrysem; jsou vysoce chráněné, nejsou však automaticky nezastavitelné. "
            "U vybraného prvku se zobrazí třída ochrany půdy a kód BPEJ pouze tehdy, "
            "je-li v datech prvku doložen. Vizuální překryv v mapě pouze ukazuje vzájemnou "
            "polohu vrstev; právní závěry a způsobilost k výstavbě vycházejí z příslušných "
            "ověřených podkladů."
        )
    else:
        text = (
            f"{identity['title']}. Ověřená vrstva omezení převzatá z ověřeného běhu. "
            "Vizuální překryv v mapě pouze ukazuje vzájemnou polohu vrstev; právní závěry "
            "a způsobilost k výstavbě vycházejí z příslušných ověřených podkladů."
        )
    if legal and legal != "neuvedeno":
        text += " Právní stav podle ověřených dat: " + legal + "."
    return text


def _constraint_validity_short(identity, *, statuses, known_values):
    if identity["kind"] in {"flood_active", "flood_return"}:
        if "service_metadata_undated" in statuses or not any(known_values):
            return "neuvedeno (zdroj bez data platnosti)"
        return "souhrnné datum platnosti není doloženo"
    if identity["kind"] == "soil":
        return "platnost jednotlivých prvků podle zdrojových atributů"
    if "service_metadata_undated" in statuses or not any(known_values):
        return "neuvedeno (zdroj bez data platnosti)"
    if "phase8a_field_level_reference_dates" in statuses:
        return "referenční data jednotlivých prvků podle fáze 8A"
    return "uvedeno u jednotlivých prvků podle zdroje"


def _filter_sources_for_constraint(all_sources, source_ids):
    if not all_sources:
        return []
    wanted = {str(item) for item in source_ids if item}
    filtered = [
        item
        for item in all_sources
        if isinstance(item, dict) and str(item.get("source_id") or "") in wanted
    ]
    return filtered or list(all_sources)


def _build_constraint_derived_layers(
    context,
    *,
    domain,
    artifact,
    features,
    source_meta_all,
    upstream_meta,
    coverage_rows,
):
    coverage_by_descriptor = {}
    coverage_by_layer = {}
    for row in coverage_rows or []:
        descriptor = str(row.get("constraint_descriptor_id") or "")
        if descriptor:
            coverage_by_descriptor[descriptor] = row
        layer_id = str(row.get("constraint_layer_id") or "")
        if layer_id:
            coverage_by_layer[layer_id] = row
    properties_allowed = SAFE_LAYER_PROPERTIES["constraint_layers"]
    groups = {}
    skipped = []
    for index, feature in enumerate(features):
        if not isinstance(feature, dict):
            continue
        geometry = feature.get("geometry")
        props = feature.get("properties") or {}
        points = list(_iter_points(geometry))
        if not points:
            continue
        clean_points = [_validate_coordinate(pt, f"{domain}/constraint_layers") for pt in points]
        if not clean_points:
            continue
        identity = _constraint_group_identity(props)
        safe_props = {
            key: _safe_text(props.get(key))
            for key in properties_allowed
            if props.get(key) not in (None, "")
        }
        if identity["kind"] == "soil":
            safe_props.update(_constraint_soil_enrichment(props, identity["class"]))
        row = (
            coverage_by_descriptor.get(str(props.get("constraint_descriptor_id") or ""))
            or coverage_by_layer.get(str(props.get("constraint_layer_id") or ""))
        )
        if row:
            safe_props["coverage_status"] = _safe_text(row.get("coverage_status"))
        feature_id = (
            props.get("constraint_feature_uid")
            or props.get("source_feature_id")
            or f"constraint_layers-{index + 1}"
        )
        cleaned = {
            "id": _safe_text(feature_id),
            "geometry": geometry,
            "points": clean_points,
            "properties": safe_props,
            "_identity": identity,
            "_row": row,
            "_raw_props": props,
        }
        group = groups.setdefault(
            identity["key"],
            {
                "identity": identity,
                "features": [],
                "source_ids": set(),
                "legal_statuses": set(),
                "designation_statuses": set(),
                "coverage_statuses": set(),
                "coverage_semantics": set(),
                "source_date_statuses": set(),
                "known_dates": [],
                "rows": [],
                "layer_names": set(),
            },
        )
        group["features"].append(cleaned)
        source_id = identity.get("source_id") or str(props.get("constraint_source_id") or "")
        if source_id:
            group["source_ids"].add(source_id)
        for key, target in (
            ("legal_status", "legal_statuses"),
            ("designation_status", "designation_statuses"),
            ("coverage_semantics", "coverage_semantics"),
            ("source_date_status", "source_date_statuses"),
        ):
            if props.get(key):
                group[target].add(str(props.get(key)))
        if row:
            if row.get("coverage_status"):
                group["coverage_statuses"].add(str(row.get("coverage_status")))
            if row.get("legal_status"):
                group["legal_statuses"].add(str(row.get("legal_status")))
            if row.get("coverage_semantics"):
                group["coverage_semantics"].add(str(row.get("coverage_semantics")))
            if row.get("reference_date_status"):
                group["source_date_statuses"].add(str(row.get("reference_date_status")))
            group["rows"].append(row)
            known = str(row.get("source_date_known") or "").strip().lower() == "true"
            group["known_dates"].append(known)
        if props.get("source_reference_date"):
            group["known_dates"].append(True)
        if props.get("constraint_layer_name"):
            group["layer_names"].add(str(props.get("constraint_layer_name")))
    if not groups:
        return [], skipped
    all_sources = source_meta_all or []
    derived = []
    soil_group = groups.pop("soil_protection", None)
    if soil_group:
        classes_present = sorted(
            {
                feature["_identity"]["class"]
                for feature in soil_group["features"]
                if feature["_identity"]["class"] in SOIL_PROTECTION_CLASSES
            },
            key=lambda value: SOIL_PROTECTION_CLASSES.index(value),
        )
        unknown_present = any(
            feature["_identity"]["class"] not in SOIL_PROTECTION_CLASSES
            for feature in soil_group["features"]
        )
        class_order = {value: index for index, value in enumerate(SOIL_PROTECTION_CLASSES)}
        ordered_features = sorted(
            soil_group["features"],
            key=lambda item: (
                1 if item["_identity"]["class"] not in class_order else 0,
                -class_order.get(item["_identity"]["class"], 0),
                item["id"],
            ),
        )
        for feature in ordered_features:
            feature.pop("_identity", None)
            feature.pop("_row", None)
            feature.pop("_raw_props", None)
        class_styles = {
            value: dict(SOIL_CLASS_STYLES[value])
            for value in classes_present
        }
        if unknown_present:
            class_styles["neuvedena"] = dict(SOIL_CLASS_STYLES["neuvedena"])
        legend = []
        for value in classes_present:
            style = class_styles[value]
            legend.append(
                {
                    "key": value,
                    "label": f"třída ochrany půdy {value}",
                    "style": style,
                    "pattern_label": _style_pattern_label(style),
                }
            )
        if unknown_present:
            style = class_styles["neuvedena"]
            legend.append(
                {
                    "key": "neuvedena",
                    "label": "třída ochrany půdy neuvedena",
                    "style": style,
                    "pattern_label": _style_pattern_label(style),
                }
            )
        identity = soil_group["identity"]
        validity_statuses = soil_group["source_date_statuses"]
        known_values = soil_group["known_dates"]
        primary_style = class_styles.get(classes_present[0] if classes_present else "neuvedena")
        derived.append(
            {
                "id": "constraint_soil_protection",
                "domain": domain,
                "title": SOIL_PROTECTION_TITLE,
                "kind": "polygon",
                "default_visible": False,
                "color": primary_style["fill"],
                "style": primary_style,
                "class_styles": class_styles,
                "class_property": "soil_protection_class",
                "legend": legend,
                "description": _constraint_layer_description(
                    identity,
                    legal_statuses=soil_group["legal_statuses"],
                    designation_statuses=soil_group["designation_statuses"],
                ),
                "coverage_note": _constraint_coverage_note_text(
                    identity,
                    coverage_statuses=soil_group["coverage_statuses"],
                    coverage_semantics_values=soil_group["coverage_semantics"],
                    row=soil_group["rows"][0] if soil_group["rows"] else None,
                ),
                "validity_note": _constraint_validity_note_text(
                    identity,
                    statuses=validity_statuses,
                    known_values=known_values,
                ),
                "validity_short": _constraint_validity_short(
                    identity,
                    statuses=validity_statuses,
                    known_values=known_values,
                ),
                "source": _filter_sources_for_constraint(
                    all_sources, soil_group["source_ids"]
                ),
                "source_reference_dates": {},
                "snapshot_or_as_of": None,
                "parent_layer": "constraint_layers",
                "ui_group": "soil_protection",
                "coverage_statuses": sorted(soil_group["coverage_statuses"]),
                "legal_statuses": sorted(soil_group["legal_statuses"]),
                "source_ids": sorted(soil_group["source_ids"]),
                "catalog_key": "soil_protection",
                "features": ordered_features,
            }
        )
    other_index = 0
    family_order = {"flood": 0, "soil": 1, "nature": 2, "water_protection": 3, "forest": 4}
    ordered_groups = sorted(
        groups.values(),
        key=lambda group: (
            0 if group["identity"]["ui_group"] == "flood_primary" else 1,
            family_order.get(group["identity"]["family"], 9),
            group["identity"]["title"],
            group["identity"]["key"],
        ),
    )
    for group in ordered_groups:
        identity = group["identity"]
        kind = identity["kind"]
        if kind == "flood_active":
            style = dict(FLOOD_LAYER_STYLES["flood_active_zone"])
        elif identity["key"] == "flood_q100":
            style = dict(FLOOD_LAYER_STYLES["flood_q100"])
        elif kind == "flood_return" and identity["key"] in FLOOD_LAYER_STYLES:
            style = dict(FLOOD_LAYER_STYLES[identity["key"]])
        elif kind == "flood_return":
            style = _map_style(
                "#475569",
                pattern="horizontal",
                dash="4 3",
                width=1.6,
                opacity=0.12,
            )
        elif kind == "other":
            style = _other_constraint_style(other_index)
            other_index += 1
        else:
            style = _other_constraint_style(other_index)
            other_index += 1
        layer_id = (
            identity["key"]
            if identity["key"] in {
                "flood_active_zone",
                "flood_q100",
                "flood_q5",
                "flood_q20",
                "flood_q500",
            }
            else "constraint_" + re.sub(r"[^A-Za-z0-9_]+", "_", identity["key"])
        )
        if kind == "other":
            layer_id = "constraint_" + re.sub(
                r"[^A-Za-z0-9_]+", "_", identity["key"].split(":", 1)[-1]
            )
        for feature in group["features"]:
            feature.pop("_identity", None)
            feature.pop("_row", None)
            feature.pop("_raw_props", None)
        validity_statuses = group["source_date_statuses"]
        known_values = group["known_dates"]
        title = identity["title"]
        derived.append(
            {
                "id": layer_id,
                "domain": domain,
                "title": title,
                "kind": "polygon",
                "default_visible": False,
                "color": style["fill"],
                "style": style,
                "legend": [
                    {
                        "key": "layer",
                        "label": title,
                        "style": style,
                        "pattern_label": _style_pattern_label(style),
                    }
                ],
                "description": _constraint_layer_description(
                    identity,
                    legal_statuses=group["legal_statuses"],
                    designation_statuses=group["designation_statuses"],
                ),
                "coverage_note": _constraint_coverage_note_text(
                    identity,
                    coverage_statuses=group["coverage_statuses"],
                    coverage_semantics_values=group["coverage_semantics"],
                    row=group["rows"][0] if group["rows"] else None,
                ),
                "validity_note": _constraint_validity_note_text(
                    identity,
                    statuses=validity_statuses,
                    known_values=known_values,
                ),
                "validity_short": _constraint_validity_short(
                    identity,
                    statuses=validity_statuses,
                    known_values=known_values,
                ),
                "source": _filter_sources_for_constraint(all_sources, group["source_ids"]),
                "source_reference_dates": {},
                "snapshot_or_as_of": None,
                "parent_layer": "constraint_layers",
                "ui_group": identity["ui_group"],
                "coverage_statuses": sorted(group["coverage_statuses"]),
                "legal_statuses": sorted(group["legal_statuses"]),
                "source_ids": sorted(group["source_ids"]),
                "catalog_key": identity["catalog_key"],
                "features": group["features"],
            }
        )
    return derived, skipped


def _build_constraint_catalog(
    context,
    *,
    domain,
    artifact,
    coverage_rows,
    derived_layers,
    constraint_layer_rendered,
    spatial_planning_included,
):
    entries = []
    if not spatial_planning_included:
        return {
            "included": False,
            "entries": [],
            "note": "Vrstvy omezení nejsou součástí této publikované sestavy domén.",
        }
    by_key = {}
    soil_layer = next(
        (layer for layer in derived_layers if layer.get("id") == "constraint_soil_protection"),
        None,
    )
    if soil_layer:
        class_counts = Counter(
            feature["properties"].get("soil_protection_class")
            for feature in soil_layer.get("features", [])
        )
        for value in SOIL_PROTECTION_CLASSES:
            if class_counts.get(value):
                style = (soil_layer.get("class_styles") or {}).get(value, {})
                by_key["soil_class:" + value] = {
                    "key": "soil_class:" + value,
                    "category": "soil",
                    "title": f"třída ochrany půdy {value}",
                    "family": "soil",
                    "source_id": "bpej",
                    "descriptor_id": "",
                    "offered_as_layer": True,
                    "layer_id": soil_layer["id"],
                    "feature_count": class_counts[value],
                    "status": "verified_features",
                    "status_label": "ověřené prvky zobrazeny v mapě",
                    "coverage_note": soil_layer.get("coverage_note") or "",
                    "validity_note": soil_layer.get("validity_note") or "",
                    "legal_status": ", ".join(soil_layer.get("legal_statuses") or []),
                    "pattern_label": _style_pattern_label(style),
                }
        if any(
            feature["properties"].get("soil_protection_class") == "neuvedena"
            for feature in soil_layer.get("features", [])
        ):
            count = sum(
                1
                for feature in soil_layer.get("features", [])
                if feature["properties"].get("soil_protection_class") == "neuvedena"
            )
            by_key["soil_class:neuvedena"] = {
                "key": "soil_class:neuvedena",
                "category": "soil",
                "title": "třída ochrany půdy neuvedena",
                "family": "soil",
                "source_id": "bpej",
                "descriptor_id": "",
                "offered_as_layer": True,
                "layer_id": soil_layer["id"],
                "feature_count": count,
                "status": "verified_features",
                "status_label": "ověřené prvky zobrazeny v mapě",
                "coverage_note": soil_layer.get("coverage_note") or "",
                "validity_note": soil_layer.get("validity_note") or "",
                "legal_status": ", ".join(soil_layer.get("legal_statuses") or []),
                "pattern_label": _style_pattern_label(
                    (soil_layer.get("class_styles") or {}).get("neuvedena", {})
                ),
            }
    for layer in derived_layers:
        if layer.get("id") == "constraint_soil_protection":
            continue
        key = layer.get("catalog_key") or layer["id"]
        first_props = (
            layer["features"][0]["properties"] if layer.get("features") else {}
        )
        by_key[key] = {
            "key": key,
            "category": (
                "flood"
                if layer.get("ui_group") in {"flood_primary", "flood_secondary"}
                else "other"
            ),
            "title": layer["title"],
            "family": str(first_props.get("constraint_family") or ""),
            "source_id": str(first_props.get("constraint_source_id") or ""),
            "descriptor_id": str(first_props.get("constraint_descriptor_id") or ""),
            "offered_as_layer": True,
            "layer_id": layer["id"],
            "feature_count": len(layer.get("features") or []),
            "status": "verified_features",
            "status_label": "ověřené prvky zobrazeny v mapě",
            "coverage_note": layer.get("coverage_note") or "",
            "validity_note": layer.get("validity_note") or "",
            "legal_status": ", ".join(layer.get("legal_statuses") or []),
            "pattern_label": _style_pattern_label(layer.get("style") or {}),
        }
    for row in coverage_rows or []:
        row_identity = _constraint_group_identity(row)
        catalog_key = row_identity["catalog_key"]
        if row_identity["kind"] == "soil":
            if catalog_key not in by_key:
                status, status_label = _constraint_catalog_status(row)
                class_name = row_identity["class"]
                by_key[catalog_key] = {
                    "key": catalog_key,
                    "category": "soil",
                    "title": f"třída ochrany půdy {class_name}",
                    "family": "soil",
                    "source_id": "bpej",
                    "descriptor_id": str(row.get("constraint_descriptor_id") or ""),
                    "offered_as_layer": False,
                    "layer_id": None,
                    "feature_count": 0,
                    "status": status,
                    "status_label": status_label,
                    "coverage_note": _constraint_coverage_note_text(
                        row_identity,
                        coverage_statuses=[row.get("coverage_status") or ""],
                        coverage_semantics_values=[row.get("coverage_semantics") or ""],
                        row=row,
                    ),
                    "validity_note": _constraint_validity_note_text(
                        row_identity,
                        statuses=[row.get("reference_date_status") or ""],
                        known_values=[str(row.get("source_date_known") or "").lower() == "true"],
                    ),
                    "legal_status": str(row.get("legal_status") or ""),
                    "pattern_label": _style_pattern_label(SOIL_CLASS_STYLES.get(row_identity["class"], {})),
                }
            continue
        if catalog_key in by_key:
            continue
        if row_identity["kind"] == "flood_active":
            title = FLOOD_ACTIVE_TITLE
        elif row_identity["kind"] == "flood_return" and row_identity.get("period") == 100:
            title = FLOOD_Q100_TITLE
        elif row_identity["kind"] == "flood_return" and row_identity.get("period"):
            title = f"Záplavové území Q{row_identity['period']}"
        else:
            title = str(row.get("constraint_layer_name") or row_identity["title"])
        status, status_label = _constraint_catalog_status(row)
        if not constraint_layer_rendered:
            status_label += "; geometrie v této edici není k dispozici"
        by_key[catalog_key] = {
            "key": catalog_key,
            "category": (
                "flood"
                if row_identity["kind"] in {"flood_active", "flood_return"}
                else "soil"
                if row_identity["kind"] == "soil"
                else "other"
            ),
            "title": title,
            "family": row_identity["family"],
            "source_id": row_identity["source_id"],
            "descriptor_id": str(row.get("constraint_descriptor_id") or ""),
            "offered_as_layer": False,
            "layer_id": None,
            "feature_count": 0,
            "status": status,
            "status_label": status_label,
            "coverage_note": _constraint_coverage_note_text(
                row_identity,
                coverage_statuses=[row.get("coverage_status") or ""],
                coverage_semantics_values=[row.get("coverage_semantics") or ""],
                row=row,
            ),
            "validity_note": _constraint_validity_note_text(
                row_identity,
                statuses=[row.get("reference_date_status") or ""],
                known_values=[str(row.get("source_date_known") or "").lower() == "true"],
            ),
            "legal_status": str(row.get("legal_status") or ""),
            "pattern_label": "",
        }
    if not by_key.get("flood_active_zone"):
        by_key["flood_active_zone"] = {
            "key": "flood_active_zone",
            "category": "flood",
            "title": FLOOD_ACTIVE_TITLE,
            "family": "flood",
            "source_id": "flood_active_zone",
            "descriptor_id": "",
            "offered_as_layer": False,
            "layer_id": None,
            "feature_count": 0,
            "status": "missing_layer",
            "status_label": "v ověřených datech této edice není vrstva k dispozici; chybějící vrstva není ověřenou nepřítomností",
            "coverage_note": "Vrstva není v ověřených datech této edice k dispozici. Chybějící nebo neúplné pokrytí není ověřenou nepřítomností jevu.",
            "validity_note": "Bez dostupných ověřených dat nelze datum platnosti určit; datum sestavení webu ani datum územního plánu nejsou datem platnosti vrstvy.",
            "legal_status": "",
            "pattern_label": "",
        }
    if not by_key.get("flood_q100"):
        by_key["flood_q100"] = {
            "key": "flood_q100",
            "category": "flood",
            "title": FLOOD_Q100_TITLE,
            "family": "flood",
            "source_id": "flood_q100",
            "descriptor_id": "",
            "offered_as_layer": False,
            "layer_id": None,
            "feature_count": 0,
            "status": "missing_layer",
            "status_label": "v ověřených datech této edice není vrstva k dispozici; chybějící vrstva není ověřenou nepřítomností",
            "coverage_note": "Vrstva není v ověřených datech této edice k dispozici. Chybějící nebo neúplné pokrytí není ověřenou nepřítomností jevu.",
            "validity_note": "Bez dostupných ověřených dat nelze datum platnosti určit; datum sestavení webu ani datum územního plánu nejsou datem platnosti vrstvy.",
            "legal_status": "",
            "pattern_label": "",
        }
    for soil_class in SOIL_PROTECTION_CLASSES:
        soil_key = "soil_class:" + soil_class
        if soil_key in by_key:
            continue
        by_key[soil_key] = {
            "key": soil_key,
            "category": "soil",
            "title": f"třída ochrany půdy {soil_class}",
            "family": "soil",
            "source_id": "bpej",
            "descriptor_id": "",
            "offered_as_layer": False,
            "layer_id": None,
            "feature_count": 0,
            "status": "missing_layer",
            "status_label": "v ověřených datech této edice není třída k dispozici; chybějící vrstva není ověřenou nepřítomností",
            "coverage_note": "Třída ochrany půdy BPEJ není v ověřených datech této edice k dispozici. Chybějící nebo neúplné pokrytí není ověřenou nepřítomností jevu.",
            "validity_note": "Bez dostupných ověřených dat nelze datum platnosti určit; datum sestavení webu ani datum územního plánu nejsou datem platnosti vrstvy.",
            "legal_status": "",
            "pattern_label": "",
        }
    category_order = {"flood": 0, "soil": 1, "other": 2}
    entries = sorted(
        by_key.values(),
        key=lambda entry: (
            category_order.get(entry["category"], 9),
            0 if entry["offered_as_layer"] else 1,
            entry["category"] == "soil" and entry["key"].startswith("soil_class:")
            and SOIL_PROTECTION_CLASSES.index(entry["key"].split(":", 1)[1])
            if entry["category"] == "soil" and entry["key"].split(":", 1)[-1] in SOIL_PROTECTION_CLASSES
            else 99,
            entry["title"],
            entry["key"],
        ),
    )
    return {
        "included": True,
        "entries": entries,
        "note": "Nabídka vrstev odpovídá ověřeným datům této edice. Chybějící nebo neúplné pokrytí není ověřenou nepřítomností jevu.",
    }


INVENTORY_MAP_FIELDS = (
    "residential_eligibility_status",
    "residential_eligibility_conditions",
    "residential_opportunity_type",
    "capacity_eligibility_status",
    "capacity_eligibility_reason",
    "rule_conditionality_status",
    "area_specific_regulation_status",
    "applicable_constraint_coverage_status",
    "capacity_relevant",
)


def _map_area_inventory(context):
    rows = []
    if "spatial-capacity" in context.domains and (context.upstream or {}).get("spatial-capacity"):
        rows = (
            _upstream_csv(context.upstream, "spatial-capacity", "residential_area_inventory.csv")
            or []
        )
    by_key = {}
    for row in rows:
        plan_id = str(row.get("plan_id") or "")
        area_id = str(row.get("area_id") or "")
        if area_id:
            by_key[(plan_id, area_id)] = row
            by_key.setdefault(("", area_id), row)
    return by_key


def _enrich_from_inventory(props, inventory):
    if not inventory:
        return
    plan_id = str(props.get("plan_id") or "")
    area_id = str(props.get("area_id") or "")
    row = inventory.get((plan_id, area_id)) or inventory.get(("", area_id))
    if not row:
        return
    for key in INVENTORY_MAP_FIELDS:
        if key in props and str(props.get(key) or "").strip():
            continue
        value = row.get(key)
        if value not in (None, ""):
            props[key] = _safe_text(value)


def _map_coverage_statuses(features):
    statuses = []
    for feature in features:
        props = feature.get("properties") or {}
        for key in (
            "coverage_status",
            "applicable_constraint_coverage_status",
            "combined_constraint_coverage_status",
        ):
            value = str(props.get(key) or "").strip()
            if value and value not in statuses:
                statuses.append(value)
    return statuses


def _map_coverage_statuses_text(statuses):
    labels = []
    for value in statuses:
        label = _constraint_catalog_status({"coverage_status": value})[1]
        if label not in labels:
            labels.append(label)
    return "; ".join(labels)


def _map_area_coverage_note(layer_name, base_note, features):
    note = _map_layer_coverage_note(layer_name, base_note)
    statuses = _map_coverage_statuses(features)
    if statuses:
        note += " Stav ověřeného pokrytí: " + _map_coverage_statuses_text(statuses) + "."
    return note


def _residential_class_from_props(props):
    opportunity = str(props.get("residential_opportunity_type") or "").strip()
    if opportunity in RESIDENTIAL_CLASS_STYLES:
        return opportunity
    area_type = str(props.get("area_type") or "").strip()
    return {
        "stabilized": "existing_stabilized_residential",
        "development": "designated_development",
        "redevelopment": "redevelopment_transformation",
    }.get(area_type, "other")


def _residential_derived_layers(
    context,
    *,
    domain,
    artifact,
    features,
    source_meta,
    dates,
    snapshot,
):
    flag_counts = {"yes": 0, "conditional": 0, "no": 0, "other": 0}
    excluded_by_status = 0
    permitted = []
    conditional = []
    for feature in features:
        props = feature.get("properties") or {}
        eligible = str(props.get("residential_eligible") or "").strip().lower()
        if eligible in {"yes", "conditional", "no"}:
            flag_counts[eligible] += 1
        else:
            flag_counts["other"] += 1
        status = str(props.get("status") or "").strip()
        if status not in RESIDENTIAL_ACCEPTED_STATUSES:
            excluded_by_status += 1
            continue
        if eligible == "yes":
            cls = _residential_class_from_props(props)
            props["residential_class"] = cls
            permitted.append(feature)
        elif eligible == "conditional":
            props["residential_class"] = "conditional"
            conditional.append(feature)
    audit = {
        "source_layer": "residential_areas",
        "source_feature_count": len(features),
        "flag_counts": flag_counts,
        "excluded_by_status_count": excluded_by_status,
        "permitted_count": len(permitted),
        "conditional_count": len(conditional),
        "excluded_without_verified_eligibility_count": flag_counts["no"] + flag_counts["other"],
    }
    base_coverage_note = (
        "Vrstva je převzata z ověřeného webového EPSG:4326 GeoJSON; "
        "prezentace používá pouze zjednodušenou geometrii pro zobrazení."
    )
    validity_note = _map_layer_validity_note(domain, "residential_areas", dates, snapshot)
    validity_short = _spatial_dates_text(dates) if dates else ("—" if not snapshot else str(snapshot))
    derived = []
    if permitted:
        classes_present = [
            cls
            for cls in RESIDENTIAL_CLASS_LABELS
            if any(
                feature["properties"].get("residential_class") == cls
                for feature in permitted
            )
        ]
        class_styles = {
            cls: dict(RESIDENTIAL_CLASS_STYLES[cls]) for cls in classes_present
        }
        legend = []
        for cls in classes_present:
            style = class_styles[cls]
            legend.append(
                {
                    "key": cls,
                    "label": RESIDENTIAL_CLASS_LABELS[cls],
                    "style": style,
                    "pattern_label": _style_pattern_label(style),
                }
            )
        primary_style = class_styles[classes_present[0]]
        description = (
            "Plochy s přípustným bydlením – pouze prvky s ověřenou přípustností bydlení "
            "(příznak yes a ověřený stav podkladů). V této ověřené edici je takto "
            f"ověřeno {len(permitted)} ploch; podmíněná přípustnost je označena "
            f"samostatně ({flag_counts['conditional']} ploch) a plochy bez ověřené "
            f"přípustnosti ({flag_counts['no']} ploch) zůstávají pouze ve vrstvě "
            "Územní plán. " + OVERLAP_ASSESSMENT_NOTE
        )
        derived.append(
            {
                "id": "residential_permitted",
                "domain": domain,
                "title": RESIDENTIAL_PERMITTED_TITLE,
                "kind": "polygon",
                "default_visible": False,
                "color": primary_style["fill"],
                "style": primary_style,
                "class_styles": class_styles,
                "class_property": "residential_class",
                "legend": legend,
                "description": description,
                "coverage_note": _map_area_coverage_note(
                    "residential_permitted", base_coverage_note, permitted
                ),
                "validity_note": validity_note,
                "validity_short": validity_short,
                "source": source_meta,
                "source_reference_dates": dates,
                "snapshot_or_as_of": snapshot,
                "parent_layer": "residential_areas",
                "derived_from": "residential_areas",
                "ui_group": "housing",
                "ui_order": 2,
                "filter_audit": audit,
                "features": permitted,
            }
        )
    if conditional:
        conditional_style = dict(RESIDENTIAL_CONDITIONAL_STYLE)
        legend = [
            {
                "key": "conditional",
                "label": "podmíněná přípustnost bydlení – vyžaduje ověření podmínek",
                "style": conditional_style,
                "pattern_label": _style_pattern_label(conditional_style),
            }
        ]
        description = (
            "Plochy s podmíněnou přípustností bydlení – přípustnost bydlení je podmíněná "
            "a vyžaduje ověření podmínek podle ověřených podkladů; nejsou zahrnuty do "
            f"ploch s přípustným bydlením ({len(conditional)} ploch v této edici). "
            + OVERLAP_ASSESSMENT_NOTE
        )
        derived.append(
            {
                "id": "residential_conditional",
                "domain": domain,
                "title": RESIDENTIAL_CONDITIONAL_TITLE,
                "kind": "polygon",
                "default_visible": False,
                "color": conditional_style["fill"],
                "style": conditional_style,
                "legend": legend,
                "description": description,
                "coverage_note": _map_area_coverage_note(
                    "residential_conditional", base_coverage_note, conditional
                ),
                "validity_note": validity_note,
                "validity_short": validity_short,
                "source": source_meta,
                "source_reference_dates": dates,
                "snapshot_or_as_of": snapshot,
                "parent_layer": "residential_areas",
                "derived_from": "residential_areas",
                "ui_group": "housing",
                "ui_order": 3,
                "filter_audit": audit,
                "features": conditional,
            }
        )
    return derived


def _map_search_index(out_layers):
    by_id = {layer["id"]: layer for layer in out_layers}
    specs = (
        ("municipality_boundary", "Obec", "municipality_name", "municipality_code"),
        ("cadastral_districts", "Katastrální území", "cadastral_name", "cadastral_code"),
        ("settlement_units", "Sídelní jednotka (ZSJ)", "zsj_name", "zsj_code"),
        ("development_areas", "Plocha územního plánu", "area_name", "area_id"),
    )
    entries = []
    for layer_id, type_label, name_key, code_key in specs:
        layer = by_id.get(layer_id)
        if not layer:
            continue
        for feature in layer.get("features") or []:
            props = feature.get("properties") or {}
            name = str(props.get(name_key) or "").strip()
            code = str(props.get(code_key) or "").strip()
            if not name and not code:
                continue
            detail_parts = []
            if layer_id == "municipality_boundary":
                if props.get("district"):
                    detail_parts.append("okres " + str(props.get("district")))
            elif layer_id == "cadastral_districts":
                if code:
                    detail_parts.append("kód " + code)
            elif layer_id == "settlement_units":
                if props.get("cadastral_name"):
                    detail_parts.append("katastr " + str(props.get("cadastral_name")))
                if code:
                    detail_parts.append("kód " + code)
            elif layer_id == "development_areas":
                if props.get("functional_use"):
                    detail_parts.append(str(props.get("functional_use")))
                if code:
                    detail_parts.append("kód " + code)
            entries.append(
                {
                    "id": f"{layer_id}:{feature.get('id')}",
                    "layer_id": layer_id,
                    "feature_id": str(feature.get("id")),
                    "type": type_label,
                    "label": name or code,
                    "code": code,
                    "detail": " · ".join(detail_parts),
                }
            )
    return entries


def _map_ui_config(layers, catalog, search_index):
    layer_by_id = {layer["id"]: layer for layer in layers}
    present_groups = {str(layer.get("ui_group") or "") for layer in layers}
    section_defs = (
        {
            "key": "plan_housing",
            "title": "Bydlení a výstavba",
            "primary": True,
            "groups": ["plan", "housing", "capacity"],
        },
        {
            "key": "services",
            "title": "Školy, lékaři a lékárny",
            "primary": True,
            "groups": ["services"],
        },
        {
            "key": "flood_primary",
            "title": "Záplavová území",
            "primary": True,
            "groups": ["flood_primary"],
        },
        {
            "key": "soil_protection",
            "title": "Ochrana zemědělské půdy",
            "primary": True,
            "groups": ["soil_protection"],
        },
        {
            "key": "flood_secondary",
            "title": "Další návratové doby záplav",
            "primary": False,
            "groups": ["flood_secondary"],
        },
        {
            "key": "other_constraints",
            "title": "Další ověřená omezení",
            "primary": False,
            "groups": ["other_constraints"],
        },
        {
            "key": "base",
            "title": "Území, parcely a budovy",
            "primary": False,
            "groups": ["base"],
        },
        {
            "key": "other_layers",
            "title": "Ostatní vrstvy",
            "primary": False,
            "groups": ["other_layers"],
        },
    )
    sections = []
    covered_groups = set()
    for section in section_defs:
        groups = [group for group in section["groups"] if group in present_groups]
        if groups:
            sections.append({**section, "groups": groups})
            covered_groups.update(groups)
    leftover = sorted(present_groups - covered_groups)
    if leftover:
        sections.append(
            {
                "key": "additional_layers",
                "title": "Další vrstvy",
                "primary": False,
                "groups": leftover,
            }
        )
    availability_notes = []
    if "development_areas" not in layer_by_id:
        availability_notes.append(
            "V této ověřené edici není k dispozici vrstva ploch územního plánu."
        )
    if not any(layer.get("ui_group") == "housing" for layer in layers):
        availability_notes.append(
            "V této ověřené edici není k dispozici ověřená vrstva přípustnosti bydlení."
        )
    if "capacity_areas" not in layer_by_id:
        availability_notes.append(
            "V této ověřené edici není k dispozici vrstva ploch posuzovaných pro výstavbu."
        )
    if (catalog or {}).get("included"):
        entries = {entry["key"]: entry for entry in catalog.get("entries") or []}
        for key, title in (
            ("flood_active_zone", FLOOD_ACTIVE_TITLE),
            ("flood_q100", FLOOD_Q100_TITLE),
        ):
            entry = entries.get(key)
            if entry and not entry.get("offered_as_layer"):
                availability_notes.append(f"{title}: {entry.get('status_label') or 'není k dispozici'}.")
        if not any(layer.get("ui_group") == "soil_protection" for layer in layers):
            soil_entries = [
                entry
                for entry in catalog.get("entries") or []
                if entry.get("category") == "soil" and not entry.get("offered_as_layer")
            ]
            if soil_entries:
                labels = []
                for entry in soil_entries:
                    label = str(entry.get("status_label") or "není k dispozici")
                    if label not in labels:
                        labels.append(label)
                availability_notes.append(
                    "Ochrana zemědělské půdy (BPEJ): " + "; ".join(labels) + "."
                )
    search_types = sorted({str(entry.get("type") or "") for entry in search_index if entry.get("type")})
    return {
        "sections": sections,
        "advanced_title": "Další vrstvy a omezení",
        "legend_title": "Legenda zapnutých vrstev",
        "overlap_note": OVERLAP_ASSESSMENT_NOTE,
        "map_hint": (
            "Tažením mapu posunete; tlačítka +/−, klávesy +/− a dvojklik používají stejný krok "
            "přiblížení (měřítko se zvětší přibližně o 17,6 %). Kolečko myši a trackpad přibližují "
            "místo pod kurzorem plynule podle velikosti pohybu, kdykoli je ukazatel nad mapou; "
            "mimo mapu kolečko normálně posouvá stránku. Dvěma prsty na displeji přibližujete "
            "a posouváte se středem gesta. Klávesnicí: šipky posunují mapu, +/− přibližují, "
            "0 zobrazí celou mapu a Enter vybere prvky uprostřed zobrazené oblasti."
        ),
        "availability_notes": availability_notes,
        "search": {
            "label": "Najít místo nebo plochu",
            "placeholder": "Najít místo nebo plochu – obec, katastr, sídelní jednotka, plocha nebo kód plochy",
            "available_types": search_types,
            "address_search_available": False,
            "parcel_search_available": False,
            "note": (
                "Hledání podle adres nebo parcelních čísel není v této edici dostupné, protože "
                "pro něj není ověřený index. Hledá se pouze v ověřených názvech územních "
                "jednotek a v názvech a kódech ploch územního plánu."
            ),
        },
    }


def _map_availability_entries(layers, catalog):
    by_id = {layer["id"]: layer for layer in layers}
    entries = []

    def add_available(key, title, layer_id, missing_label):
        layer = by_id.get(layer_id)
        if layer:
            entries.append(
                {
                    "key": key,
                    "title": title,
                    "available": True,
                    "status_label": f"k dispozici ({layer.get('feature_count', 0)} prvků)",
                    "layer_id": layer_id,
                }
            )
        else:
            entries.append(
                {
                    "key": key,
                    "title": title,
                    "available": False,
                    "status_label": missing_label,
                    "layer_id": None,
                }
            )

    add_available(
        "plan",
        PLAN_LAYER_TITLE,
        "development_areas",
        "v této ověřené edici není k dispozici (chybějící vrstva není ověřenou nepřítomností)",
    )
    add_available(
        "housing_permitted",
        RESIDENTIAL_PERMITTED_TITLE,
        "residential_permitted",
        "v této ověřené edici není k dispozici ověřená vrstva přípustnosti bydlení",
    )
    add_available(
        "housing_conditional",
        RESIDENTIAL_CONDITIONAL_TITLE,
        "residential_conditional",
        "v této ověřené edici nejsou k dispozici podmíněně přípustné plochy",
    )
    add_available(
        "capacity",
        CAPACITY_LAYER_TITLE,
        "capacity_areas",
        "v této ověřené edici není k dispozici vrstva ploch posuzovaných pro výstavbu",
    )
    catalog_entries = {
        entry.get("key"): entry
        for entry in ((catalog or {}).get("entries") or [])
    }
    for key, title in (
        ("flood_active_zone", FLOOD_ACTIVE_TITLE),
        ("flood_q100", FLOOD_Q100_TITLE),
    ):
        layer = by_id.get(key)
        if layer:
            entries.append(
                {
                    "key": key,
                    "title": title,
                    "available": True,
                    "status_label": f"k dispozici ({layer.get('feature_count', 0)} prvků)",
                    "layer_id": key,
                }
            )
        else:
            entry = catalog_entries.get(key)
            entries.append(
                {
                    "key": key,
                    "title": title,
                    "available": False,
                    "status_label": str(
                        (entry or {}).get("status_label")
                        or "v této ověřené edici není k dispozici; chybějící vrstva není ověřenou nepřítomností"
                    ),
                    "layer_id": None,
                }
            )
    soil_layer = by_id.get("constraint_soil_protection")
    if soil_layer:
        entries.append(
            {
                "key": "soil_protection",
                "title": "Ochrana zemědělské půdy (BPEJ, třídy ochrany půdy I–V)",
                "available": True,
                "status_label": f"k dispozici ({soil_layer.get('feature_count', 0)} prvků; třídy ochrany půdy I–V)",
                "layer_id": "constraint_soil_protection",
            }
        )
    else:
        soil_entries = [
            entry
            for entry in ((catalog or {}).get("entries") or [])
            if entry.get("category") == "soil"
        ]
        labels = []
        for entry in soil_entries:
            label = str(entry.get("status_label") or "není k dispozici")
            if label not in labels:
                labels.append(label)
        entries.append(
            {
                "key": "soil_protection",
                "title": "Ochrana zemědělské půdy (BPEJ, třídy ochrany půdy I–V)",
                "available": False,
                "status_label": "; ".join(labels)
                or "v této ověřené edici není k dispozici; chybějící vrstva není ověřenou nepřítomností",
                "layer_id": None,
            }
        )
    other_layers = [layer for layer in layers if layer.get("ui_group") == "other_constraints"]
    entries.append(
        {
            "key": "other_constraints",
            "title": "Další ověřená omezení",
            "available": bool(other_layers),
            "status_label": (
                f"k dispozici ({len(other_layers)} vrstev)"
                if other_layers
                else "v této ověřené edici nejsou k dispozici další vrstvy omezení"
            ),
            "layer_id": "other_constraints" if other_layers else None,
        }
    )
    return entries


def _layer_source_meta(context, domain, layer_name, artifact):
    source_ids = set()
    source_meta = []
    for source_id, info in sorted((context.sources.get("sources") or {}).items()):
        if str(info.get("family") or "") in {
            "plan_geometry_local_adapter",
            "plan_regulations_local_adapter",
        }:
            continue
        used_by = info.get("used_by") or []
        if domain in used_by:
            source_ids.add(source_id)
    for source_id in sorted(source_ids):
        info = (context.sources.get("sources") or {}).get(source_id) or {}
        if not isinstance(info, dict):
            continue
        source_meta.append(
            {
                "source_id": source_id,
                "provider": info.get("provider"),
                "title": info.get("title") or info.get("metadata_title"),
                "url": info.get("url"),
                "license": info.get("license"),
                "license_url": info.get("license_url"),
            }
        )
    return source_meta


SERVICE_MAP_COLORS = {
    "kindergarten": "#d1495b",
    "basic_school": "#8f2d56",
    "gp_adult": "#1b64be",
    "gp_child": "#3a86c8",
    "dentist": "#007a68",
    "gynaecology": "#6a4c93",
    "pharmacy": "#c05a1b",
}


def _service_map_layers(context, payload, skipped):
    """One point layer per service type from the verified services GeoJSON (#47)."""
    if payload is None:
        skipped.append({"domain": "services", "layer": "service_points", "reason": "web_layer_file_missing"})
        return []
    data = services_publication_data(context)
    if data.get("status") != "available":
        # The map follows the same gate as the page: no usable services data, no points.
        skipped.append({"domain": "services", "layer": "service_points", "reason": "domain_values_not_consumable"})
        return []
    dates = data.get("reference_dates") or {}
    dates_text = _services_dates_text(dates)
    source_meta = _layer_source_meta(context, "services", "service_points", {})
    by_type = {}
    for index, feature in enumerate(payload.get("features") or []):
        if not isinstance(feature, dict):
            continue
        props = feature.get("properties") or {}
        key = props.get("service_type")
        if key not in services_publication.SERVICE_KEYS:
            continue
        geometry = feature.get("geometry")
        points = [_validate_coordinate(pt, "services/service_points") for pt in _iter_points(geometry)]
        if not points:
            continue
        family = dict((k, fam) for k, _c, _l, fam in services_publication.SERVICE_TYPES)[key]
        safe_props = {"service_label": _safe_text(props.get("service_label"))}
        # Health-provider names can identify physicians and are never published.
        if family == "school" and props.get("name"):
            safe_props["name"] = _safe_text(props.get("name"))
        by_type.setdefault(key, []).append(
            {
                "id": _safe_text(props.get("service_id") or f"service-{index + 1}"),
                "geometry": geometry,
                "points": points,
                "properties": safe_props,
            }
        )
    layers = []
    for order, (key, column, label, _family) in enumerate(services_publication.SERVICE_TYPES):
        features = by_type.get(key)
        if not features:
            continue
        color = SERVICE_MAP_COLORS[key]
        style = {**_map_style(color, width=1.6, opacity=0.85), "point_radius": 5}
        layers.append(
            {
                "id": f"service_{key}",
                "domain": "services",
                "title": column,
                "kind": "point",
                "default_visible": key in {"basic_school", "gp_adult", "pharmacy"},
                "color": color,
                "style": style,
                "legend": [
                    {
                        "key": "layer",
                        "label": column,
                        "style": style,
                        "pattern_label": _style_pattern_label(style),
                    }
                ],
                "description": (
                    f"Registrovaná místa – {label} – v obci, umístěná podle kódu adresního "
                    f"místa RÚIAN. V této ověřené edici je zobrazeno {len(features)} míst."
                ),
                "validity_note": (
                    "Stav registrů: " + dates_text + "." if dates_text
                    else "Vrstva nemá v ověřených datech uvedené datum."
                ),
                "validity_short": dates_text or "—",
                "features": features,
                "source": source_meta,
                "source_reference_dates": dates,
                "snapshot_or_as_of": None,
                "coverage_note": (
                    "Zobrazena jsou jen místa v obci; nejbližší služba za hranicí obce se "
                    "počítá ve vzdálenostech, ale v mapě není."
                ),
                "ui_group": "services",
                "ui_order": 20 + order,
            }
        )
    return layers


def build_map_presentation(context: PublicationContext):
    """Build presentation-only map paths from verified upstream EPSG:4326 web layers."""
    layers = []
    limitations = []
    skipped = []
    spatial_planning_included = "spatial-planning" in context.domains
    coverage_rows = []
    if spatial_planning_included and (context.upstream or {}).get("spatial-planning"):
        coverage_rows = (
            _upstream_csv(context.upstream, "spatial-planning", "constraint_coverage.csv") or []
        )
    constraint_layer_rendered = False
    inventory = _map_area_inventory(context)
    for domain in ("spatial", "spatial-planning", "spatial-capacity"):
        if domain not in context.domains:
            continue
        artifact = context.geospatial_artifacts.get(domain) or {}
        upstream_meta = (context.manifest.get("domains", {}).get(domain) or {}).get(
            "geospatial_artifacts"
        ) or {}
        if not artifact:
            limitations.append(
                f"Doména {domain} nemá v ověřeném běhu metadata geoprostorových vrstev."
            )
            continue
        planning_areas_unavailable = False
        if domain == "spatial-planning":
            summary = context.highlights.get("spatial-planning") or {}
            effective = summary.get("effective_plan_area_count")
            if effective in (None, 0):
                planning_areas_unavailable = True
                limitations.append(
                    "Účinná geometrie územního plánu není v ověřeném běhu k dispozici; "
                    "plochy územního plánu ani odvozená kapacitní mapa se nezobrazují. "
                    "Ověřené vrstvy omezení se zobrazují, pokud jsou v běhu dostupné."
                )
        if domain == "spatial-capacity":
            summary = context.highlights.get("spatial-capacity") or {}
            central = summary.get("central") or {}
            if (
                central.get("capacity_status") in (None, "")
                and central.get("gross_new_stock_capacity_dwellings") is None
            ):
                limitations.append(
                    "Kapacitní vrstvy nejsou v ověřeném běhu použité: kapacitní scénáře jsou "
                    "nedostupné (často chybí účinná geometrie plánu). Kapacitní mapa se nevytváří."
                )
                continue
        if not context.upstream_available(domain):
            limitations.append(
                f"Ověřený upstream běh domény {domain} nebyl v této pracovní kopii nalezen; "
                "geoprostorové vrstvy nejsou v mapě k dispozici."
            )
            continue
        for layer_name, title, kind_hint, default_visible, color in MAP_LAYER_SPECS[domain]:
            if domain == "spatial-planning" and planning_areas_unavailable and layer_name == "development_areas":
                skipped.append(
                    {
                        "domain": domain,
                        "layer": layer_name,
                        "reason": "effective_plan_geometry_unavailable",
                    }
                )
                continue
            layer_meta = (artifact.get("layers") or {}).get(layer_name)
            if not layer_meta or not isinstance(layer_meta, dict):
                continue
            web_file = (layer_meta.get("web") or {}).get("file")
            if not web_file:
                continue
            try:
                payload = _upstream_geojson(context.upstream, domain, str(web_file))
            except (ValueError, KeyError, json.JSONDecodeError, OSError) as error:
                raise ValueError(
                    f"Invalid geospatial asset for {domain}/{layer_name}: {error}"
                ) from error
            if payload is None:
                skipped.append(
                    {
                        "domain": domain,
                        "layer": layer_name,
                        "reason": "web_layer_file_missing",
                    }
                )
                continue
            features = payload.get("features") or []
            if not features:
                skipped.append(
                    {
                        "domain": domain,
                        "layer": layer_name,
                        "reason": "no_verified_features_available",
                    }
                )
                continue
            if layer_name == "constraint_layers":
                all_sources = _layer_source_meta(context, domain, layer_name, artifact)
                derived_layers, derived_skipped = _build_constraint_derived_layers(
                    context,
                    domain=domain,
                    artifact=artifact,
                    features=features,
                    source_meta_all=all_sources,
                    upstream_meta=upstream_meta,
                    coverage_rows=coverage_rows,
                )
                skipped.extend(derived_skipped)
                if derived_layers:
                    layers.extend(derived_layers)
                    constraint_layer_rendered = True
                continue
            properties_allowed = SAFE_LAYER_PROPERTIES.get(layer_name, ())
            cleaned_features = []
            for index, feature in enumerate(features):
                if not isinstance(feature, dict):
                    continue
                geometry = feature.get("geometry")
                props = feature.get("properties") or {}
                points = list(_iter_points(geometry))
                if not points:
                    continue
                clean_points = [_validate_coordinate(pt, f"{domain}/{layer_name}") for pt in points]
                if not clean_points:
                    continue
                safe_props = {
                    key: _safe_text(props.get(key))
                    for key in properties_allowed
                    if props.get(key) not in (None, "")
                }
                feature_id = (
                    props.get("area_id")
                    or props.get("capacity_area_uid")
                    or props.get("parcel_id")
                    or props.get("building_id")
                    or props.get("cadastral_code")
                    or props.get("zsj_code")
                    or f"{layer_name}-{index + 1}"
                )
                if layer_name in {
                    "development_areas",
                    "capacity_areas",
                    "residential_areas",
                }:
                    _enrich_from_inventory(safe_props, inventory)
                cleaned_features.append(
                    {
                        "id": _safe_text(feature_id),
                        "geometry": geometry,
                        "points": clean_points,
                        "properties": safe_props,
                    }
                )
            if not cleaned_features:
                skipped.append(
                    {
                        "domain": domain,
                        "layer": layer_name,
                        "reason": "no_valid_geometries",
                    }
                )
                continue
            dates = artifact.get("source_reference_dates") or {}
            snapshot = artifact.get("snapshot_or_as_of") or upstream_meta.get(
                "snapshot_or_as_of"
            )
            if layer_name == "residential_areas":
                source_meta = _layer_source_meta(context, domain, layer_name, artifact)
                layers.extend(
                    _residential_derived_layers(
                        context,
                        domain=domain,
                        artifact=artifact,
                        features=cleaned_features,
                        source_meta=source_meta,
                        dates=dates,
                        snapshot=snapshot,
                    )
                )
                continue
            style = _base_map_style(layer_name, color)
            if layer_name == "development_areas":
                ui_group = "plan"
                ui_order = 1
            elif layer_name == "capacity_areas":
                ui_group = "capacity"
                ui_order = 4
            elif layer_name == "combined_constraints":
                ui_group = "other_layers"
                ui_order = 80
            elif layer_name in {
                "municipality_boundary",
                "cadastral_districts",
                "settlement_units",
                "parcels",
                "building_points",
            }:
                ui_group = "base"
                ui_order = 90
            else:
                ui_group = "other_layers"
                ui_order = 85
            base_coverage_note = (
                "Vrstva je převzata z ověřeného webového EPSG:4326 GeoJSON; "
                "prezentace používá pouze zjednodušenou geometrii pro zobrazení."
            )
            description = _map_layer_description(layer_name)
            if layer_name == "development_areas":
                description += f" V této ověřené edici je zobrazeno {len(cleaned_features)} ploch územního plánu."
            elif layer_name == "capacity_areas":
                description += f" V této ověřené edici je posuzováno {len(cleaned_features)} ploch."
            legend_label = title
            if layer_name == "development_areas":
                legend_label = "Územní plán – všechny použitelné plochy"
            layers.append(
                {
                    "id": layer_name,
                    "domain": domain,
                    "title": title,
                    "kind": kind_hint,
                    "default_visible": bool(default_visible),
                    "color": color,
                    "style": style,
                    "legend": [
                        {
                            "key": "layer",
                            "label": legend_label,
                            "style": style,
                            "pattern_label": _style_pattern_label(style),
                        }
                    ],
                    "description": description,
                    "validity_note": _map_layer_validity_note(
                        domain, layer_name, dates, snapshot
                    ),
                    "validity_short": (
                        _spatial_dates_text(dates)
                        if dates
                        else ("—" if not snapshot else str(snapshot))
                    ),
                    "features": cleaned_features,
                    "source": _layer_source_meta(context, domain, layer_name, artifact),
                    "source_reference_dates": dates,
                    "snapshot_or_as_of": snapshot,
                    "coverage_note": _map_area_coverage_note(
                        layer_name, base_coverage_note, cleaned_features
                    ),
                    "ui_group": ui_group,
                    "ui_order": ui_order,
                }
            )
    if "services" in context.domains and context.upstream_available("services"):
        try:
            service_payload = _upstream_geojson(
                context.upstream, "services", "service_points.geojson"
            )
        except (ValueError, KeyError, json.JSONDecodeError, OSError) as error:
            raise ValueError(f"Invalid geospatial asset for services: {error}") from error
        layers.extend(_service_map_layers(context, service_payload, skipped))
    if spatial_planning_included and not constraint_layer_rendered:
        limitations.append(
            "Vrstvy omezení nejsou v tomto ověřeném běhu k dispozici; záplavová území ani "
            "ochrana zemědělské půdy se proto v mapě nenabízejí. Chybějící vrstva není "
            "ověřenou nepřítomností jevů."
        )
    if not layers:
        catalog = _build_constraint_catalog(
            context,
            domain="spatial-planning",
            artifact=(context.geospatial_artifacts.get("spatial-planning") or {}),
            coverage_rows=coverage_rows,
            derived_layers=[],
            constraint_layer_rendered=False,
            spatial_planning_included=spatial_planning_included,
        )
        search_index = []
        ui_config = _map_ui_config([], catalog, search_index)
        availability = _map_availability_entries([], catalog)
        return {
            "available": False,
            "layers": [],
            "skipped": skipped,
            "limitations": limitations,
            "constraint_catalog": catalog,
            "search_index": search_index,
            "ui": ui_config,
            "availability": availability,
            "documented": {
                "crs_analytical": "EPSG:5514 (authoritative upstream geometry is preserved)",
                "crs_web": "EPSG:4326 / OGC:CRS84 (presentation inputs)",
                "presentation_only_simplification": "Douglas-Peucker in display coordinates; tolerance 0.6 SVG units; coordinates rounded to 0.1 SVG units",
                "geometry_areas_not_recomputed": True,
            },
        }
    all_features = [
        feature for layer in layers for feature in layer.get("features") or []
    ]
    all_points = [pt for feat in all_features for pt in feat["points"]]
    lons = [p[0] for p in all_points]
    lats = [p[1] for p in all_points]
    bounds = (min(lons), min(lats), max(lons), max(lats))
    width, height = 1000, 650
    tolerance = 0.6
    out_layers = []
    for layer in layers:
        features_out = []
        for feature in layer["features"]:
            ftype, path, point = _geometry_to_paths(
                feature["geometry"], bounds, tolerance, width, height
            )
            if ftype == "polygon" and path:
                item = {"id": feature["id"], "properties": feature["properties"], "path": path}
            elif ftype in {"point", "points"} and point:
                item = {
                    "id": feature["id"],
                    "properties": feature["properties"],
                    "point": point,
                }
            else:
                continue
            features_out.append(item)
        if not features_out:
            skipped.append(
                {
                    "domain": layer["domain"],
                    "layer": layer["id"],
                    "reason": "no_renderable_geometries",
                }
            )
            continue
        out_layer = {
            "id": layer["id"],
            "domain": layer["domain"],
            "title": layer["title"],
            "kind": layer["features"][0].get("kind")
            or ("point" if layer["id"] == "building_points" else "polygon"),
            "default_visible": layer["default_visible"],
            "color": layer["color"],
            "style": layer.get("style") or _base_map_style(layer["id"], layer["color"]),
            "legend": layer.get("legend") or [],
            "description": layer.get("description") or "",
            "validity_note": layer.get("validity_note") or "",
            "validity_short": layer.get("validity_short") or "",
            "feature_count": len(features_out),
            "features": features_out,
            "source": layer["source"],
            "source_reference_dates": layer["source_reference_dates"],
            "snapshot_or_as_of": layer["snapshot_or_as_of"],
            "coverage_note": layer["coverage_note"],
            "ui_group": layer.get("ui_group") or "other_layers",
        }
        for key in (
            "class_styles",
            "class_property",
            "parent_layer",
            "derived_from",
            "ui_order",
            "filter_audit",
            "coverage_statuses",
            "legal_statuses",
            "source_ids",
            "catalog_key",
        ):
            if key in layer:
                out_layer[key] = layer[key]
        out_layers.append(out_layer)
    # Constraint overlays are drawn above plan, capacity and residential areas; their
    # translucent patterned fills keep the underlying plan areas readable.
    non_constraint = [
        layer for layer in out_layers if layer.get("parent_layer") != "constraint_layers"
    ]
    constraint_out = [
        layer for layer in out_layers if layer.get("parent_layer") == "constraint_layers"
    ]
    out_layers = non_constraint + constraint_out
    # Fix layer kind from actual rendered geometry and assign deterministic UI order.
    for index, layer in enumerate(out_layers):
        kinds = {"point" if "point" in feature else "polygon" for feature in layer["features"]}
        layer["kind"] = "mixed" if len(kinds) > 1 else next(iter(kinds))
        if layer.get("ui_order") is None:
            group = layer.get("ui_group") or ""
            layer_id = str(layer.get("id") or "")
            if group == "flood_primary":
                layer["ui_order"] = 10 if layer_id == "flood_active_zone" else 11
            elif group == "soil_protection":
                layer["ui_order"] = 20
            elif group == "flood_secondary":
                layer["ui_order"] = 30 + index
            elif group == "other_constraints":
                layer["ui_order"] = 40 + index
            elif group == "base":
                layer["ui_order"] = 90 + index
            elif group == "other_layers":
                layer["ui_order"] = 80
            else:
                layer["ui_order"] = 60 + index
    catalog = _build_constraint_catalog(
        context,
        domain="spatial-planning",
        artifact=(context.geospatial_artifacts.get("spatial-planning") or {}),
        coverage_rows=coverage_rows,
        derived_layers=[
            layer for layer in out_layers if layer.get("parent_layer") == "constraint_layers"
        ],
        constraint_layer_rendered=constraint_layer_rendered,
        spatial_planning_included=spatial_planning_included,
    )
    search_index = _map_search_index(out_layers)
    ui_config = _map_ui_config(out_layers, catalog, search_index)
    availability = _map_availability_entries(out_layers, catalog)
    return {
        "available": bool(out_layers),
        "width": width,
        "height": height,
        "bounds_wgs84": [round(v, 8) for v in bounds],
        "layers": out_layers,
        "skipped": skipped,
        "limitations": limitations,
        "constraint_catalog": catalog,
        "search_index": search_index,
        "ui": ui_config,
        "availability": availability,
        "documented": {
            "crs_analytical": "EPSG:5514 (authoritative upstream geometry is preserved outside presentation)",
            "crs_web": "EPSG:4326 / OGC:CRS84 (validated web GeoJSON inputs)",
            "presentation_only_simplification": "Douglas-Peucker in display SVG coordinates; tolerance 0.6 SVG units; coordinates rounded to 0.1 SVG units",
            "geometry_areas_not_recomputed": True,
            "no_external_tiles_or_network": True,
            "constraint_layer_grouping": "Derived from verified constraint source/layer identifiers at build time; unavailable or empty categories are not offered as map layers.",
            "residential_layer_grouping": "Residential eligibility layers are derived from verified residential flags and usable status at build time; non-eligible areas remain only in the all-plan layer.",
            "search_index_scope": "Offline verified territorial unit names and plan-area names/codes only; no address or parcel search index is available.",
        },
    }


def _map_layer_legend_entries_html(layer, prefix):
    entries = layer.get("legend") or []
    if not entries:
        style = layer.get("style") or _base_map_style(layer.get("id"), layer.get("color") or "#1b64be")
        entries = [{"label": layer.get("title") or layer.get("id"), "style": style}]
    multiple = len(entries) > 1
    parts = []
    for index, entry in enumerate(entries):
        style = entry.get("style") or layer.get("style") or {}
        swatch = _pattern_svg_markup(f"{prefix}-{index}", style)
        label = html.escape(str(entry.get("label") or layer.get("title") or layer.get("id")))
        pattern_label = html.escape(str(entry.get("pattern_label") or ""))
        title_attr = f' title="{pattern_label}"' if pattern_label else ""
        style_note = (
            f' <span class="geo-legend-style">{pattern_label}</span>'
            if multiple and pattern_label
            else ""
        )
        parts.append(
            f'<span class="map-legend-item"{title_attr}>{swatch}'
            f'<span class="map-legend-label">{label}</span>{style_note}</span>'
        )
    return "".join(parts)


def _static_map_svg(map_data):
    if not map_data.get("available"):
        return _unavailable_note(
            "Žádná ověřená geoprostorová vrstva není v této publikaci k dispozici. "
            "Mapy se nevytvářejí z neověřených nebo dopočtených geometrií."
        )
    width, height = map_data.get("width", 1000), map_data.get("height", 650)
    defs = []
    drawn = []
    visible = [layer for layer in map_data.get("layers", []) if layer.get("default_visible")]
    if not visible:
        visible = map_data.get("layers", [])[:3]
    for layer_index, layer in enumerate(visible):
        color = layer.get("color") or "#1b64be"
        style = layer.get("style") or _base_map_style(layer.get("id"), color)
        if layer.get("kind") in {"point", "points"}:
            for feature in layer["features"]:
                point = feature.get("point")
                if isinstance(point, dict):
                    x, y = point.get("x"), point.get("y")
                elif isinstance(point, list) and len(point) == 2:
                    x, y = point
                else:
                    continue
                if x is None or y is None:
                    continue
                drawn.append(
                    f'<circle cx="{x}" cy="{y}" r="1.8" fill="{html.escape(str(color))}" fill-opacity="0.7"/>'
                )
        else:
            fill = html.escape(str(style.get("fill") or color))
            stroke = html.escape(str(style.get("stroke") or color))
            opacity = style.get("fill_opacity", 0.16)
            dash = str(style.get("stroke_dasharray") or "")
            dash_attr = f' stroke-dasharray="{html.escape(dash)}"' if dash else ""
            stroke_width = style.get("stroke_width", 1.2)
            pattern = str(style.get("pattern") or "")
            fill_attr = fill
            fill_opacity_attr = f' fill-opacity="{opacity}"'
            if pattern:
                pattern_id = f"static-geo-pat-{layer_index}"
                pattern_body = _pattern_source_markup(
                    pattern,
                    str(style.get("fill") or color),
                    str(style.get("stroke") or color),
                    opacity,
                )
                defs.append(
                    f'<pattern id="{pattern_id}" patternUnits="userSpaceOnUse" '
                    f'width="8" height="8">{pattern_body}</pattern>'
                )
                fill_attr = f"url(#{pattern_id})"
                fill_opacity_attr = ""
            for feature in layer["features"]:
                d = feature.get("path")
                if not d:
                    continue
                drawn.append(
                    f'<path d="{d}" fill="{fill_attr}"{fill_opacity_attr} stroke="{stroke}" '
                    f'stroke-width="{stroke_width}"{dash_attr} vector-effect="non-scaling-stroke"/>'
                )
    parts = [
        f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" '
        'aria-label="Statický přehled ověřených geoprostorových vrstev; podrobná interaktivní mapa je níže" '
        'class="static-map" font-size="12">',
    ]
    if defs:
        parts.append("<defs>" + "".join(defs) + "</defs>")
    parts.extend(drawn)
    parts.append("</svg>")
    legend_items = []
    for layer_index, layer in enumerate(visible):
        sub = _map_layer_legend_entries_html(layer, f"static-map-{layer_index}")
        legend_items.append(
            f"<li><strong>{html.escape(str(layer.get('title') or layer.get('id')))}</strong> "
            f"({layer.get('feature_count', 0)} prvků; {html.escape(str(layer.get('domain')))})"
            f'<div class="map-legend-sublist">{sub}</div></li>'
        )
    legend = (
        '<ul class="map-legend" aria-label="Legenda statického přehledu">'
        + "".join(legend_items)
        + "</ul>"
        '<p class="geo-note">Statický přehled bez JavaScriptu zobrazuje pouze výchozí '
        "ověřené vrstvy a tato legenda odpovídá jim. Přepínání jednotlivých vrstev, jejich "
        "vizuální překryv a legendu aktuálně zapnutých vrstev nabízí interaktivní mapa. "
        "Přehled dostupnosti, popis každé vrstvy, její platnost a omezení pokrytí jsou "
        "uvedeny pod mapou.</p>"
    )
    return (
        '<figure class="geo-static"><figcaption>Statický přehled výchozích ověřených vrstev '
        "(bez JavaScriptu). Interaktivní mapa s přepínáním vrstev je níže.</figcaption>"
        + "".join(parts)
        + legend
        + "</figure>"
    )


# ---------------------------------------------------------------------- scenario catalogues


DEMOGRAPHIC_SCENARIO_ORDER = (
    "recent",
    "stress",
    "joint_stress",
    "long",
    "zero",
    "recent_census_shape",
    "recent_fertility3",
    "recent_mortality3",
)

DEMOGRAPHIC_PURPOSE_CS = {
    "recent": "Referenční scénář: pokračování nedávného migračního chování při referenční kalibraci plodnosti a úmrtnosti z ověřeného období.",
    "stress": "Slabší příchody a silnější odchody než v referenčním scénáři: příchody a odchody vycházejí z odlišných krajních let migrační historie.",
    "joint_stress": "Opakování nejslabšího skutečného migračního roku pro příchody i odchody; plodnost a úmrtnost zůstávají referenční.",
    "long": "Delší migrační zkušenost místo pouze nedávného období; plodnost a úmrtnost zůstávají referenční.",
    "zero": "Žádné přistěhování ani vystěhování (migrační saldo 0); plodnost a úmrtnost zůstávají referenční. Nejde o nulový populační růst.",
    "recent_census_shape": "Stejná migrace jako referenční scénář, ale výchozí věková struktura je posunuta směrem k Census 2021 při zachování okrajových součtů.",
    "recent_fertility3": "Stejná migrace a úmrtnost jako referenční scénář, ale plodnost je kalibrována na kratší období (starší roky vyloučeny).",
    "recent_mortality3": "Stejná migrace a plodnost jako referenční scénář, ale úmrtnost je kalibrována na kratší období (starší roky vyloučeny).",
}

OPENING_METHOD_CS = {
    "current_orp_reference": "Rekonstrukce výchozí věkové struktury podle referenčního ORP a roční bilance obce",
    "shifted_municipal_census_constrained_to_margins": "Posun výchozí věkové struktury směrem k Census 2021 při zachování okrajových součtů",
}


def _years_text(years):
    values = sorted({int(y) for y in years if _number(y) is not None})
    if not values:
        return "neuvedeno"
    if len(values) == 1:
        return str(values[0])
    return f"{values[0]}–{values[-1]}"


def _format_param_value(value):
    if isinstance(value, bool):
        return "ano" if value else "ne"
    number = _number(value)
    if number is not None:
        if number == int(number):
            return cz_number(number, 0)
        if abs(number) < 0.01:
            return cz_number(number, 5)
        return cz_number(number, 3)
    return str(value)


def projection_opening_population(context, opening_year):
    """Opening stock of the projection at 31 December of ``opening_year``.

    Read from the first projection year of the validated demography run, so a narrower
    historical observation window never substitutes its own last observed value. The observed
    window end is used only when it is the same year as the projection opening.
    """
    opening_year = _year_from_value(opening_year)
    if opening_year is None:
        return None
    values = set()
    for row in context.upstream_rows("demography", "projection.csv"):
        if str(row.get("municipality_code") or context.code) != str(context.code):
            continue
        if _year_from_value(str(row.get("reference_date") or "")) != opening_year + 1:
            continue
        value = _number(row.get("opening_population"))
        if value is not None and math.isfinite(value):
            values.add(value)
    if len(values) == 1:
        return values.pop()
    if values:
        return None
    h = context.highlights.get("demography") or {}
    if _year_from_value(h.get("observed_end_year")) == opening_year:
        observed = context.highlight_gate("demography", "observed_end_population")
        if observed["usable"]:
            return _number(observed["value"])
    return None


def demographic_scenario_catalogue(context):
    """Read validated demographic scenario inputs and effective-horizon results."""
    h = context.highlights.get("demography") or {}
    params = context.upstream_object("demography", "scenario_parameters.json") or {}
    scenario_params = params.get("scenarios") if isinstance(params.get("scenarios"), dict) else {}
    highlights_scenarios = h.get("scenarios") or {}
    opening_year = h.get("opening_year")
    opening_population = projection_opening_population(context, opening_year)
    effective = context.effective_horizon
    fertility_ref = params.get("fertility") if isinstance(params.get("fertility"), dict) else {}
    mortality_ref = params.get("mortality") if isinstance(params.get("mortality"), dict) else {}
    alt = params.get("alternative_calibrations") if isinstance(params.get("alternative_calibrations"), dict) else {}
    alt_fert = alt.get("fertility") if isinstance(alt.get("fertility"), dict) else {}
    alt_mort = alt.get("mortality") if isinstance(alt.get("mortality"), dict) else {}
    age_structure = params.get("age_structure") if isinstance(params.get("age_structure"), dict) else {}
    names = [name for name in DEMOGRAPHIC_SCENARIO_ORDER if name in highlights_scenarios]
    names.extend(sorted(name for name in highlights_scenarios if name not in names))
    entries = []
    reference_entry = None
    for name in names:
        info = highlights_scenarios.get(name) or {}
        sc = scenario_params.get(name) if isinstance(scenario_params.get(name), dict) else {}
        label = scenario_label(name, "demography")
        purpose = DEMOGRAPHIC_PURPOSE_CS.get(name, "Scénář převzatý z ověřeného demografického běhu; podrobný význam není v datech popsán.")
        arrivals = departures = None
        arr = sc.get("combined_arrivals_by_age")
        dep = sc.get("combined_departures_by_age")
        if isinstance(arr, list) and all(_number(v) is not None for v in arr if isinstance(v, (int, float))):
            if all(isinstance(v, (int, float)) for v in arr):
                arrivals = float(sum(arr))
        if isinstance(dep, list) and all(isinstance(v, (int, float)) for v in dep):
            departures = float(sum(dep))
        balance = _number(sc.get("migration_balance"))
        if arrivals is None and departures is None and balance is not None:
            migration_text = f"Migrační saldo {cz_number(balance, 1)} osob/rok; celkové počty příchodů a odchodů nejsou v datech k dispozici."
        elif arrivals is not None and departures is not None and balance is not None:
            migration_text = (
                f"Přistěhovalí {cz_number(arrivals, 1)} osob/rok, vystěhovalí "
                f"{cz_number(departures, 1)} osob/rok, saldo {cz_number(balance, 1)} osob/rok."
            )
        else:
            migration_text = "Migrační vstupy nejsou v ověřeném souboru parametrů k dispozici."
        origins = sc.get("migration_origins") if isinstance(sc.get("migration_origins"), dict) else {}
        origin_text = "roky příchozích: " + _years_text(origins.get("arrivals_years") or []) + ", roky odchozích: " + _years_text(origins.get("departures_years") or [])
        if sc.get("outside_observed_migration_range"):
            migration_text += " Scénář výslovně leží mimo rozsah pozorované migrace."
        # Determine whether this scenario changes fertility/mortality/age structure compared with recent.
        recent_sc = scenario_params.get("recent") if isinstance(scenario_params.get("recent"), dict) else {}
        fertility_changed = bool(sc and recent_sc and sc.get("fertility") != recent_sc.get("fertility"))
        mortality_changed = bool(sc and recent_sc and sc.get("mortality") != recent_sc.get("mortality"))
        age_method = sc.get("opening_method") or age_structure.get("opening_status")
        if mortality_changed and alt_mort:
            mortality_text = (
                "Kratší kalibrace úmrtnosti: roky "
                + _years_text(alt_mort.get("exposure_years") or [])
                + "; vyloučeny roky "
                + ", ".join(map(str, alt_mort.get("excluded_from_local_fit") or []))
                + "; měřítka podle věkových pásem "
                + ", ".join(f"{k}: {_format_param_value(v)}" for k, v in (alt_mort.get("scale_by_band") or {}).items())
                + "."
            )
        elif mortality_ref:
            mortality_text = (
                "Referenční kalibrace úmrtnosti: roky "
                + _years_text(mortality_ref.get("exposure_years") or mortality_ref.get("period") or [])
                + "; měřítka podle věkových pásem "
                + ", ".join(f"{k}: {_format_param_value(v)}" for k, v in (mortality_ref.get("scale_by_band") or {}).items())
                + "; pozorovaná úmrtí "
                + _format_param_value(mortality_ref.get("observed_deaths"))
                + "."
            )
        else:
            mortality_text = "Kalibrace úmrtnosti není v ověřeném souboru parametrů k dispozici."
        if fertility_changed and alt_fert:
            fertility_text = (
                "Kratší kalibrace plodnosti: roky "
                + _years_text(alt_fert.get("exposure_years") or [])
                + "; vyloučeny roky "
                + ", ".join(map(str, alt_fert.get("excluded_from_local_fit") or []))
                + "; měřítko "
                + _format_param_value(alt_fert.get("scale"))
                + ", pozorované narození "
                + _format_param_value(alt_fert.get("observed_births"))
                + "."
            )
        elif fertility_ref:
            fertility_text = (
                "Referenční kalibrace plodnosti: roky "
                + _years_text(fertility_ref.get("years") or fertility_ref.get("exposure_years") or [])
                + "; měřítko "
                + _format_param_value(fertility_ref.get("scale"))
                + ", pozorované narození "
                + _format_param_value(fertility_ref.get("observed_births"))
                + "."
            )
        else:
            fertility_text = "Kalibrace plodnosti není v ověřeném souboru parametrů k dispozici."
        age_text = OPENING_METHOD_CS.get(str(age_method or ""), str(age_method or "Výchozí věková struktura není v datech podrobněji popsána."))
        if age_structure:
            concept = AGE_CONCEPT_CS.get(
                str(age_structure.get("concept") or ""), "koncept je uveden v metodice"
            )
            age_text = age_text.rstrip()
            if age_text[-1:] not in ".!?":
                age_text += "."
            age_text += (
                f" Rekonstrukce vychází ze sčítání 2021 ({concept}); "
                "rozdíly proti věkovým pásmům jsou uvedeny v metodice."
            )
        result_value = _number(info.get("closing_population"))
        result_text = (
            f"{cz_number(result_value, 1)} osob k {info.get('year') or effective} (stav: {status_cs(info.get('status'))})."
            if result_value is not None and info.get("usable") is not False
            else "Výsledek na efektivním horizontu není v ověřeném běhu použitelný nebo chybí."
        )
        entry = {
            "id": name,
            "label": label,
            "family": "demografický scénář",
            "purpose_cs": purpose,
            "reference_cs": (
                "Referenční scénář pro srovnání ostatních variant."
                if name == "recent"
                else "Srovnává se s referenčním scénářem „Pokračování nedávné migrace“."
            ),
            "opening_cs": (
                f"Výchozí populace k 31. 12. {opening_year}: {cz_number(_number(opening_population), 0)} osob."
                if opening_year is not None and _number(opening_population) is not None
                else "Výchozí populace není v dostupných souhrnech k dispozici."
            ),
            "opening_reference_cs": (
                f"Výchozí populace a věková struktura k 31. 12. {opening_year}; {
                    OPENING_METHOD_CS.get(str(params.get('opening_method') or ''), str(params.get('opening_method') or 'rekonstrukce'))
                }."
            ),
            "migration_cs": migration_text,
            "migration_origins_cs": origin_text,
            "fertility_cs": fertility_text,
            "mortality_cs": mortality_text,
            "age_structure_cs": age_text,
            "result_cs": result_text,
            "result_value": result_value if info.get("usable") is not False else None,
            "result_year": info.get("year") or effective,
            "result_status": info.get("status") or "conditional_scenario",
            "result_consumption_status": info.get("consumption_status") or "conditional",
            "result_evidence_id": info.get("evidence_id"),
        }
        entries.append(entry)
        if name == "recent":
            reference_entry = entry
    return {
        "family": "demografický scénář",
        "reference_id": "recent",
        "reference_label": scenario_label("recent", "demography"),
        "reference": reference_entry,
        "entries": entries,
        "common_cs": (
            f"Společná populace vychází k 31. 12. {opening_year} z rekonstruované věkové struktury; "
            "všechny scénáře používají stejný výchozí stav a jednotný efektivní horizont "
            f"{effective}. Liší se migračními vstupy, kalibrací plodnosti/úmrtnosti nebo "
            "výchozí věkovou strukturou. Podrobný souhrn parametrů je v souboru ověřeného běhu."
        ),
    }


def housing_scenario_catalogue(context):
    """Read validated housing-demand profile, stock and construction scenario definitions."""
    h = context.highlights.get("housing-demand") or {}
    params = context.upstream_object("housing-demand", "parameters.json") or {}
    profile = str(h.get("baseline_profile") or params.get("baseline_profile") or "reference")
    stock = str(h.get("baseline_stock_scenario") or params.get("baseline_stock_scenario") or "reference")
    profiles = params.get("profiles") if isinstance(params.get("profiles"), dict) else {}
    stocks = params.get("stock_scenarios") if isinstance(params.get("stock_scenarios"), dict) else {}
    base_options = params.get("base_model_options") if isinstance(params.get("base_model_options"), dict) else {}
    profile_options = (profiles.get(profile) or {}).get("effective_options") if isinstance(profiles.get(profile), dict) else base_options
    stock_options = (stocks.get(stock) or {}).get("effective_options") if isinstance(stocks.get(stock), dict) else base_options
    selected_options = dict(base_options)
    if isinstance(profile_options, dict):
        selected_options.update(profile_options)
    if isinstance(stock_options, dict):
        selected_options.update(stock_options)

    def option_rows(options):
        rows = []
        for key, value in sorted((options or {}).items()):
            if key in HOUSING_OPTION_LABELS_CS:
                rows.append([HOUSING_OPTION_LABELS_CS[key], _format_param_value(value), status_cs("conditional_assumption")])
        return rows

    def scenario_option_table(collection, label_map):
        rows = []
        for sid, spec in sorted((collection or {}).items()):
            overrides = spec.get("overrides") if isinstance(spec, dict) else {}
            override_text = ", ".join(
                f"{HOUSING_OPTION_LABELS_CS.get(key, key)} = {_format_param_value(value)}"
                for key, value in sorted((overrides or {}).items())
            ) or "bez odchylky od společného základu"
            rows.append([label_map.get(sid, sid), override_text])
        return rows

    construction = params.get("construction_scenarios") if isinstance(params.get("construction_scenarios"), dict) else {}
    construction_rows = []
    for sid, spec in sorted(construction.items()):
        if not isinstance(spec, dict):
            continue
        bits = []
        if spec.get("historical_factor") is not None:
            bits.append("násobek historické intenzity " + _format_param_value(spec.get("historical_factor")))
        if spec.get("annual_units") is not None:
            bits.append("pevný roční počet bytů " + _format_param_value(spec.get("annual_units")))
        construction_rows.append([scenario_label(sid, "construction"), "; ".join(bits) or "podrobný předpis není k dispozici"])
    turnover = params.get("turnover_assumptions") if isinstance(params.get("turnover_assumptions"), dict) else {}
    turnover_rows = []
    for group, values in sorted(turnover.items()):
        if isinstance(values, dict):
            for key, value in sorted(values.items()):
                turnover_rows.append(
                    [f"{group}: {HOUSING_OPTION_LABELS_CS.get(key, key)}", _format_param_value(value)]
                )
    return {
        "family": "předpoklad vývoje domácností a zásoby bytů",
        "profile_id": profile,
        "profile_label": scenario_label(profile, "profile"),
        "stock_id": stock,
        "stock_label": scenario_label(stock, "stock"),
        "profile": profiles.get(profile) if isinstance(profiles, dict) else None,
        "stock": stocks.get(stock) if isinstance(stocks, dict) else None,
        "selected_rows": option_rows(selected_options),
        "profiles_table": scenario_option_table(profiles, HOUSING_PROFILE_LABELS_CS),
        "stocks_table": scenario_option_table(stocks, HOUSING_STOCK_LABELS_CS),
        "construction_table": construction_rows,
        "turnover_table": turnover_rows,
        "baseline_observed": h.get("baseline_observed") or {},
        "baseline_observed_status": h.get("baseline_observed_status") or {},
        "opening_stock_bridge": h.get("opening_stock_bridge") or {},
        "historical_intensity": h.get("historical_construction_intensity") or {},
        "definitions": params.get("definitions") if isinstance(params.get("definitions"), dict) else {},
    }


def fiscal_scenario_catalogue(context):
    h = context.highlights.get("fiscal") or {}
    params = context.upstream_object("fiscal", "parameters.json") or {}
    legislation = params.get("legislation") or h.get("legislation") or {}
    baseline = params.get("baseline_population") or h.get("baseline_population")
    tax_year = params.get("tax_base_year") if params.get("tax_base_year") is not None else h.get("tax_base_year")
    sensitivities = params.get("tax_base_growth_sensitivities_pct")
    first_year = h.get("first_fiscal_year") or params.get("first_fiscal_year") or "—"
    last_year = (
        context.effective_horizon
        or h.get("effective_horizon")
        or h.get("last_fiscal_year")
        or params.get("effective_last_fiscal_year")
        or "—"
    )
    rows = [
        [
            "Výchozí populace (referenční stav)",
            _format_param_value(baseline) + " osob" if baseline is not None else "—",
            "ověřený demografický vstup",
        ],
        [
            "Daňový základ – rozhodný rok",
            str(tax_year) if tax_year is not None else "—",
            "ověřený fiskální parametr",
        ],
        [
            "Reálné roční tempo růstu daňového základu (citlivosti)",
            ", ".join(f"{_format_param_value(v)} %" for v in sensitivities)
            if sensitivities else "—",
            (
                "podmíněné citlivosti; základní scénář 0 %"
                if sensitivities else "ověřené parametry citlivostí nejsou dostupné"
            ),
        ],
        [
            "První fiskální rok",
            str(first_year),
            "ověřený fiskální horizont",
        ],
        [
            "Poslední fiskální rok / efektivní horizont",
            str(last_year),
            "ověřený fiskální horizont",
        ],
    ]
    technical_rows = []
    if isinstance(legislation, dict) and legislation:
        rates = legislation.get("baseline_rates") or {}

        def pct(value):
            number = _number(value)
            if number is None:
                return "—"
            if abs(number) <= 1:
                return cz_number(number * 100, 2) + " %"
            return cz_number(number, 2) + " %"

        alternative = legislation.get("alternative_sensitivity") or {}
        alt_rates = alternative.get("rates") or {}
        rows.extend(
            [
                [
                    "Vyhláška / ověřené období",
                    f"Vyhláška č. {legislation.get('decree_number') or '—'}; ověřené období "
                    + " až ".join(
                        str(item)
                        for item in (
                            legislation.get("verified_period")
                            if isinstance(legislation.get("verified_period"), list)
                            else [legislation.get("verified_period") or "—"]
                        )
                    ),
                    "ověřený právní rámec",
                ],
                [
                    "Základní sazby (hlavní / zaměstnání)",
                    f"{pct(rates.get('main_tax_share_rate'))} / "
                    f"{pct(rates.get('employment_tax_share_rate'))}",
                    "podílové sazby z připnutého právního předpisu",
                ],
                [
                    "Citlivost – předchozí ověřený režim",
                    f"rok {alternative.get('allocation_year') or '—'}: "
                    f"{pct(alt_rates.get('main_tax_share_rate'))} / "
                    f"{pct(alt_rates.get('employment_tax_share_rate'))}",
                    "hypotetická citlivost, nikoli základní scénář",
                ],
            ]
        )
        technical_rows = [
            ["Identifikátor zvoleného režimu", str(legislation.get("selected_regime_id") or "—")],
            ["Identifikátor citlivostního režimu", str(alternative.get("regime_id") or "—")],
            ["Pevně daný budoucí právní stav", "ne – jde o podmíněný předpoklad"],
        ]
    assumptions = []
    for item in params.get("assumptions") if isinstance(params.get("assumptions"), list) else []:
        text = re.sub(r"\s*\(rud-[0-9-]+\)", "", str(item))
        assumptions.append(_reader_terms(text))
    return {
        "family": "fiskální scénář (legislativní a daňový předpoklad)",
        "rows": rows,
        "technical_rows": technical_rows,
        "legislation": legislation,
        "assumptions": assumptions,
    }


def _capacity_unit_context_label(parameter):
    text = str(parameter or "")
    if not text:
        return "kontext hustoty"
    tail = text.split(":", 2)[-1] if ":" in text else text
    map_tail = {
        "all": "všechny způsobilé buňky – celek",
        "family_dominant": "rodinné domy",
        "mixed_or_apartment": "smíšené a bytové domy",
    }
    return "Hustota bytů v hrubé mřížce – " + map_tail.get(tail, "vybraná skupina buněk")


def _capacity_status_text(status):
    text = str(status or "")
    if "observed_context" in text:
        return "pozorovaný kontext (není zákonný limit ani kalibrace)"
    if "analytical_assumption" in text or "conditional_assumption" in text:
        return "podmíněný analytický předpoklad, nikoli zákonný požadavek"
    return status_cs(text or "conditional_assumption")


def capacity_scenario_catalogue(context):
    h = context.highlights.get("spatial-capacity") or {}
    rows = context.upstream_rows("spatial-capacity", "capacity_assumptions.csv")
    parameter_rows = []
    density_context = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        row_type = str(row.get("row_type") or "")
        scenario = str(row.get("scenario_id") or "")
        parameter = str(row.get("parameter") or "")
        if row_type == "scenario_parameter":
            parameter_rows.append(
                {
                    "scenario": scenario,
                    "scenario_label": scenario_label(scenario, "capacity"),
                    "parameter": parameter,
                    "parameter_label": CAPACITY_PARAMETER_LABELS_CS.get(parameter, parameter),
                    "value": _format_param_value(row.get("value")),
                    "unit": unit_cs(row.get("unit") or ""),
                    "status": row.get("status") or "",
                    "definition": row.get("definition") or "",
                    "source_basis": row.get("source_basis") or "",
                }
            )
        elif row_type == "observed_density_context":
            density_context.append(
                {
                    "parameter": parameter,
                    "value": _format_param_value(row.get("value")),
                    "unit": unit_cs(row.get("unit") or ""),
                    "status": row.get("status") or "",
                    "definition": row.get("definition") or "",
                    "source_basis": row.get("source_basis") or "",
                }
            )
    if not parameter_rows:
        # Fallback to the validated composition manifest's scenario parameter metadata.
        scenarios = (h.get("diagnostic_provenance") or {}).get("scenario_parameters") or {}
        if not isinstance(scenarios, dict):
            scenarios = {}
        for scenario, values in sorted(scenarios.items()):
            if not isinstance(values, dict):
                continue
            for parameter, value in sorted(values.items()):
                parameter_rows.append(
                    {
                        "scenario": scenario,
                        "scenario_label": scenario_label(scenario, "capacity"),
                        "parameter": parameter,
                        "parameter_label": CAPACITY_PARAMETER_LABELS_CS.get(parameter, parameter),
                        "value": _format_param_value(value),
                        "unit": "",
                        "status": "analytical_assumption_not_legal_determination",
                        "definition": "",
                        "source_basis": "composition manifest scenario metadata",
                    }
                )
    return {"family": "scénář rozvojové kapacity", "rows": parameter_rows, "density_context": density_context}


SCENARIO_CARD_FIELDS = (
    ("Vztah k referenčnímu scénáři", ("reference_cs",)),
    ("Výchozí stav", ("opening_cs", "opening_reference_cs")),
    ("Migrace", ("migration_cs", "migration_origins_cs")),
    ("Plodnost", ("fertility_cs",)),
    ("Úmrtnost", ("mortality_cs",)),
    ("Věková struktura", ("age_structure_cs",)),
)


def _scenario_field_text(entry, keys):
    return " ".join(str(entry.get(key) or "").strip() for key in keys).strip()


def _scenario_cards(entries):
    """Scenario catalogue cards; assumptions shared by every scenario are stated once
    above the list, so each card shows only what distinguishes the scenario."""
    entries = list(entries)
    # label -> value shared by most scenarios; cards repeat a field only where they differ.
    shared_values = {}
    shared_rows = []
    if len(entries) > 1:
        for label, keys in SCENARIO_CARD_FIELDS:
            counts = Counter(_scenario_field_text(entry, keys) for entry in entries)
            value, count = counts.most_common(1)[0]
            if not value or count < 2 or count * 2 < len(entries):
                continue
            shared_values[label] = value
            exceptions = [
                entry["label"]
                for entry in entries
                if _scenario_field_text(entry, keys) != value
            ]
            exception_text = (
                " Neplatí pro: " + ", ".join(f"„{item}“" for item in exceptions)
                + " (uvedeno u scénáře)."
                if exceptions
                else ""
            )
            value_text = value if value[-1] in ".!?" else f"{value}."
            shared_rows.append(
                f"<li><strong>{html.escape(label)}:</strong> {html.escape(value_text)}"
                f"{html.escape(exception_text)}</li>"
            )
    cards = []
    for entry in entries:
        fields = "".join(
            f"<p><strong>{html.escape(label)}:</strong> "
            f"{html.escape(_scenario_field_text(entry, keys))}</p>"
            for label, keys in SCENARIO_CARD_FIELDS
            if shared_values.get(label) != _scenario_field_text(entry, keys)
        )
        cards.append(
            '<article class="scenario-card">'
            f'<h3>{html.escape(entry["label"])}</h3>'
            f'<p class="scenario-family">{html.escape(entry.get("family") or "scénář")}</p>'
            f'<p><strong>Význam:</strong> {html.escape(entry["purpose_cs"])}</p>'
            + fields
            + f'<p><strong>Výsledek na efektivním horizontu:</strong> {html.escape(entry["result_cs"])}</p>'
            '<details class="technical-details"><summary>Technické údaje scénáře</summary>'
            f'<p class="ids">Identifikátor scénáře v datech: <code>{html.escape(entry["id"])}</code></p>'
            "</details></article>"
        )
    shared = (
        '<div class="scenario-shared"><p><strong>Společné pro scénáře</strong> '
        "(liší-li se scénář, je to uvedeno u něj)</p>"
        f"<ul>{''.join(shared_rows)}</ul></div>"
        if shared_rows
        else ""
    )
    return (
        shared
        + '<div class="scenario-list">'
        + "".join(cards)
        + "</div>"
        + '<p class="method-note">Identifikátory scénářů v technických údajích slouží '
        "k ověření a strojovému zpracování; v textu používáme český název.</p>"
    )


def _scenario_glossary_link(anchor="scenare"):
    return (
        f'<p class="scenario-family">Podmíněné varianty podle ověřených vstupů; nejsou předpovědí, '
        f'pravděpodobností ani doporučením. <a href="zdroje-metodika-a-omezeni.html#{anchor}">'
        "Úplný katalog scénářů, předpokladů a slovník pojmů</a>.</p>"
    )


# Domains published as a section of another domain's page, not as a page of their own.
DOMAIN_SECTION_LABELS = {
    "population-peers": "Srovnání s podobně velkými obcemi v okolí",
}


def _domain_label(domain):
    if domain in DOMAIN_SECTION_LABELS:
        return DOMAIN_SECTION_LABELS[domain]
    return DOMAIN_PAGES.get(domain, (domain, domain))[1]


def _human_scope_issue(issue):
    text = str(issue or "")
    if text in SCOPE_ISSUE_CS:
        return SCOPE_ISSUE_CS[text]
    if text.startswith("source:") or text.startswith("capacity_") or text.startswith("planning_"):
        return "další omezení rozsahu – podrobnosti v metodice"
    return "další omezení rozsahu – podrobnosti v metodice"


def _human_unavailable(item):
    if not isinstance(item, dict):
        return ("—", "—", "—")
    domain = str(item.get("domain") or "")
    area = str(item.get("area") or "")
    reason = str(item.get("reason") or "")
    area_label = SCOPE_AREA_CS.get(area)
    if area_label is None:
        if area == "requested_observation_years":
            area_label = "některé požadované roky pozorování"
        elif area == "requested_observation_years_before_domain_support":
            area_label = "roky před podporovaným právním nebo datovým pokrytím"
        elif area == "modelled_revenue_unavailable":
            area_label = "modelový výnos RUD"
        elif area.startswith("source:"):
            area_label = "zdroj " + area.split(":", 1)[1].replace("_", " ")
        elif area == "source_unavailable":
            area_label = "jeden ze zdrojových souborů"
        else:
            area_label = "další výslovně nedostupná část"
    if reason == "reported_by_domain_validation":
        reason_label = "nahlášeno ověřením příslušné analytické domény"
    elif reason.startswith("omitted_requested_years:"):
        reason_label = "vynechané požadované roky: " + reason.split(":", 1)[1]
    elif reason.startswith("unsupported_requested_years:"):
        reason_label = "roky před začátkem dostupného pokrytí: " + reason.split(":", 1)[1]
    elif reason.startswith("count="):
        bits = dict(part.split("=", 1) for part in reason.split(";") if "=" in part)
        reason_label = (
            "počet položek "
            + bits.get("count", "—")
            + (
                ", hrubá výměra "
                + bits.get("gross_area_m2", "—")
                + " m²"
                if bits.get("gross_area_m2")
                else ""
            )
        )
    elif "not verified absence" in reason:
        reason_label = "nejde o ověřenou nepřítomnost"
    elif reason.startswith("upstream_demand") or "horizon" in reason:
        reason_label = "zdrojové srovnání se vztahuje k delšímu horizontu, než je efektivní horizont publikace"
    elif not reason:
        reason_label = "důvod neuveden"
    else:
        reason_label = "podrobnosti jsou v ověření rozsahu"
    return (_domain_label(domain) if domain else "—", area_label, reason_label)


def _unavailable_table_html(context, limit=80, caption="Výslovně nedostupné oblasti a jejich dopad"):
    rows = []
    for item in context.unavailable_areas:
        if not isinstance(item, dict):
            continue
        domain, area, reason = _human_unavailable(item)
        rows.append([domain, area, reason])
    if not rows:
        return ""
    return table_html(caption, [("Doména", "text"), ("Oblast", "text"), ("Význam omezení", "text")], rows[:limit])


def _unique_peer_names(rows, *, cohort_key=None, cohort_value=None, code_key="municipality_code",
                        name_key="municipality", district_key="district"):
    best = {}
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        if cohort_key and cohort_value is not None and str(row.get(cohort_key) or "") != str(cohort_value):
            continue
        code = str(row.get(code_key) or "").strip()
        name = str(row.get(name_key) or "").strip()
        district = str(row.get(district_key) or "").strip()
        if not code or not name:
            continue
        best[code] = (name, district)
    return sorted(best.values(), key=lambda item: (item[0].casefold(), item[1].casefold()))


def _peer_list_details(title, peers):
    if not peers:
        return ""
    items = "".join(
        f"<li>{html.escape(name)}"
        + (f" <span>(okres {html.escape(district)})</span>" if district else "")
        + "</li>"
        for name, district in peers
    )
    return (
        '<details class="peer-list-details"><summary>'
        + html.escape(title)
        + f" ({len(peers)} obcí)</summary>"
        + '<ul class="peer-municipalities">'
        + items
        + "</ul></details>"
    )


def _peer_claim(context, page, label, value, unit, source_reference):
    if value is None or not isinstance(value, (int, float)) or isinstance(value, bool):
        return
    context.defer_claim(
        page, "Kdo jsou podobně velké obce", label,
        value=value, unit=unit, status="validated",
        kind="derived_scenario_linkage", source_reference=source_reference,
        numeric_check=False,
    )


def _scenario_legend_html(context):
    links = ['<a href="zdroje-metodika-a-omezeni.html#scenare">úplný katalog scénářů a předpokladů</a>']
    return (
        '<aside class="scenario-legend"><p><strong>Scénáře na této stránce:</strong> '
        "podmíněné varianty podle ověřených vstupů; nejsou předpovědí, pravděpodobností ani doporučením. "
        "Každý scénář má český název, význam a výchozí předpoklady; zdrojové identifikátory zůstávají v datech a registrech. "
        + " · ".join(links)
        + ".</p></aside>"
    )


# ---------------------------------------------------------------------- page helpers


def _kpis(context, page_slug, domain, metrics, title="Klíčové ukazatele"):
    cards = []
    all_evidence = []
    for item in metrics:
        if isinstance(item, tuple):
            metric, label, unit, digits = item[:4]
        else:
            metric, label, unit, digits = (
                item["metric"],
                item["label"],
                item["unit"],
                item.get("digits", 0),
            )
        gate = context.highlight_gate(domain, metric, digits=digits, unit=unit)
        value = gate["value"]
        evidence = [gate["evidence_id"]] if gate.get("evidence_id") else []
        if gate.get("usable") and value is not None:
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                numeric_check = True
                claim_kind = "finding_value"
                finding = context.all_findings.get(evidence[0]) if evidence else None
                if (
                    finding
                    and isinstance(finding.get("value"), (int, float))
                    and not math.isclose(
                        float(value), float(finding["value"]), rel_tol=1e-9, abs_tol=1e-6
                    )
                ):
                    # A highlight can be window-specific while its composition status
                    # links a broader aggregate finding; retain the highlight source.
                    numeric_check = False
                    claim_kind = "manifest_highlight"
                context.add_claim(
                    page_slug,
                    title,
                    label,
                    evidence_ids=evidence,
                    value=float(value),
                    unit=unit,
                    status=gate.get("consumption_status") or gate.get("status"),
                    kind=claim_kind,
                    source_reference=(
                        "" if evidence else f"composition:manifest.highlights:{domain}:{metric}"
                    ),
                    numeric_check=numeric_check,
                )
        status = _status_label(gate.get("status"), gate.get("consumption_status"))
        if gate.get("usable"):
            number = _number(value)
            money = unit_cs(unit) == "Kč"
            if number is not None and unit_cs(unit) == "m²" and abs(number) >= 10_000:
                area = _area_cs(number)
                display, area_unit = area.rsplit("\u00a0", 1)
            elif number is not None and (money or abs(number) >= 1e6):
                compact = cz_compact(number, money=money)
                display = compact if compact != cz_number(number, 0) else gate["display"]
            else:
                display = gate["display"]
            exact = gate["display"] + " " + unit_cs(unit)
            title_attr = (
                f' title="Přesně: {html.escape(exact)}"' if display != gate["display"] else ""
            )
            shown_unit = area_unit if number is not None and unit_cs(unit) == "m²" and abs(
                number
            ) >= 10_000 else unit_cs(unit)
            shown = (
                f'<span class="kpi-number"{title_attr}>{display}</span> '
                f'<span class="unit">{html.escape(shown_unit)}</span>'
            )
            # Validated values carry no badge; only statuses that change the reading do.
            consumption = str(gate.get("consumption_status") or gate.get("status") or "")
            shown_note = (
                ""
                if consumption in {"validated", "observed", "calculated", ""}
                else f'<p class="kpi-status">{html.escape(status)}</p>'
            )
        else:
            shown = '<span class="kpi-unavailable">—</span>'
            shown_note = (
                '<p class="kpi-status">Hodnota není použitelná nebo není v ověřeném běhu '
                f"dostupná ({html.escape(status)}).</p>"
            )
        all_evidence.extend(evidence)
        cards.append(
            '<div class="kpi">'
            f'<span class="kpi-label">{html.escape(label)}</span>'
            f'<span class="kpi-value">{shown}</span>{shown_note}'
            "</div>"
        )
    # A status shared by every card is stated once below the grid, not on each card.
    notes = [re.search(r'<p class="kpi-status">.*?</p>', card) for card in cards]
    shared_note = ""
    if len(cards) > 1 and all(notes) and len({note.group(0) for note in notes}) == 1:
        status_html = notes[0].group(0)
        cards = [card.replace(status_html, "") for card in cards]
        shared_note = (
            '<p class="method-note">Stav všech hodnot: '
            + re.sub(r"</?p[^>]*>", "", status_html)
            + "</p>"
        )
    return (
        '<div class="kpi-grid">'
        + "".join(cards)
        + "</div>"
        + shared_note
        + _evidence_note(all_evidence)
    )


SCOPE_FIELD_CS = {
    "first": "od roku",
    "through": "do roku",
    "to": "do roku",
    "horizon": "do roku",
    "as_of": "k datu",
    "snapshot": "stav prostorových dat k",
    "planning_as_of": "plánovací stav k",
}

SCOPE_AREA_CS = {
    "effective_plan_geometry": "účinná geometrie územního plánu",
    "capacity_summary": "kapacitní souhrn",
    "capacity_demand_comparison": "srovnání kapacity s podmíněnou potřebou bydlení",
    "planning_summary": "souhrn plánování",
    "projection_scenario_endpoints": "koncové hodnoty demografických scénářů",
    "peer_comparison": "srovnání s vrstevníky",
    "capacity_candidates_missing_inputs": "kapacitní plochy s chybějícími vstupy",
    "non_modelled_opportunities_excluded_from_capacity": "plochy mimo kapacitní model",
    "area_specific_regulation_coverage_not_supplied": "plochy bez ověřené specifické regulace",
}


def _capacity_status_cs(value):
    text = str(value or "")
    if not text:
        return "—"
    if "unavailable_no_effective_plan_geometry" in text:
        return "nedostupná – chybí účinná geometrie územního plánu"
    if text.startswith("conditional_capacity"):
        return "podmíněná kapacita s částečnými vstupy"
    return "stav kapacity uveden v ověření"


def _scope_box(context, domain):
    scope = context.scope_note(domain)
    requested = scope.get("requested") or {}
    actual = scope.get("actual") or {}
    parts = []
    req_bits = []
    for key in ("first", "through", "to", "horizon", "as_of", "snapshot", "planning_as_of"):
        value = requested.get(key)
        if value is not None and not isinstance(value, (dict, list)):
            req_bits.append(f"{SCOPE_FIELD_CS[key]} {value}")
    if req_bits:
        parts.append("Rozsah stránky: " + ", ".join(req_bits) + ".")
    actual_bits = []
    effective_year = _year_from_value(context.effective_horizon)
    clipped_note = False
    for key in ("first", "through", "to", "horizon", "as_of", "planning_as_of"):
        value = actual.get(key)
        if value is not None and not isinstance(value, (dict, list)):
            value_year = _year_from_value(value)
            if (
                key in {"horizon", "to", "through"}
                and effective_year is not None
                and value_year is not None
                and value_year > effective_year
            ):
                actual_bits.append(f"data do roku {context.effective_horizon}")
                clipped_note = True
            else:
                actual_bits.append(f"{SCOPE_FIELD_CS[key]} {value}")
    if clipped_note:
        actual_bits.append("zdrojová data jsou omezena na stejný horizont")
    if actual.get("capacity_status") is not None:
        actual_bits.append("stav kapacity: " + _capacity_status_cs(actual.get("capacity_status")))
    if context.domains and domain in context.domains and actual:
        # Only the exception is worth a reader's attention.
        if not context.upstream_available(domain):
            actual_bits.append(
                "podrobná data nejsou v této kopii dostupná, použity jsou ověřené souhrny"
            )
    if actual_bits and actual_bits == req_bits:
        parts[-1] = "Období: " + ", ".join(actual_bits) + "."
    elif actual_bits:
        parts.append("Použitá data: " + ", ".join(actual_bits) + ".")
    issues = [
        SCOPE_ISSUE_CS.get(str(issue), "další omezení rozsahu – podrobnosti v metodice")
        for issue in (scope.get("issues") or [])
    ]
    if issues:
        parts.append("Omezení: " + "; ".join(dict.fromkeys(issues)) + ".")
    if scope.get("unavailable_areas"):
        areas = sorted(
            {
                SCOPE_AREA_CS.get(str(item.get("area") or ""), "další výslovně nedostupná oblast")
                for item in scope["unavailable_areas"]
                if isinstance(item, dict)
            }
        )
        if areas:
            parts.append("Nedostupné nebo částečně pokryté oblasti: " + "; ".join(areas) + ".")
    if not parts:
        return ""
    return (
        '<p class="scope-note">'
        + html.escape(" ".join(parts))
        + ' <a href="zdroje-metodika-a-omezeni.html#rozsah">Jaká data a omezení platí</a>.</p>'
    )

def _explorer_block(
    context,
    page_slug,
    dataset_name,
    data,
    title,
    label,
    indicators=None,
    evidence_ids=(),
    source_reference="",
    note="",
    entity_forms=None,
    band=None,
):
    if not indicators:
        indicators = list(data["indicators"])
        if not indicators:
            return ""
    spec = {
        "dataset": dataset_name,
        "id": f"explorer-{dataset_name}",
        "title": title,
        "intro": "Vyberte ukazatel, období a případně scénář nebo obec. Přesné hodnoty jsou v tabulce pod grafem nebo v odkázaných datech; bez JavaScriptu zůstává tabulka a textové shrnutí.",
        "indicators": indicators,
        "entity_label": label,
        "defaults": {
            "indicator": indicators[0],
            "entities": data.get("featured") or [data.get("highlight")],
            "dims": {"unit": "abs"},
        },
    }
    if band and band in (data.get("groups") or {}):
        spec["defaults"]["band"] = band
    context.add_claim(
        page_slug,
        title,
        f"Datový graf a jeho přesná tabulková alternativa: {title}",
        kind="figure_dataset",
        evidence_ids=evidence_ids,
        source_reference=source_reference or f"assets/data/{dataset_name}.json",
        note=note
        or "Hodnoty grafu odpovídají ověřeným analytickým výstupům a tabulce pod grafem; plný datový výběr je v lokálním souboru assets/data/"
        + dataset_name
        + ".json.",
    )
    return explorer_html(spec, {dataset_name: data}) + _explorer_scope_note(
        data, indicators, title, entity_forms
    )


# ---------------------------------------------------------------------- domain pages


def _migration_year_allowed(context, value):
    year = _year_from_value(value)
    if year is None:
        return False
    if not context.observation_in_scope(year):
        return False
    horizon = _year_from_value(context.effective_horizon)
    if horizon is not None and year > horizon:
        return False
    return True


def demography_migration_data(context):
    """Load verified upstream migration outputs clipped to the publication scope."""

    cached = getattr(context, "_demography_migration_data", None)
    if cached is not None:
        return cached
    domain = (context.manifest.get("domains") or {}).get("demography") or {}
    declared = domain.get("analytical_files")
    declared_names = set(declared) if isinstance(declared, dict) else set()
    present = [name for name in MIGRATION_FILES if name in declared_names]
    if not present:
        data = {"status": "absent"}
        context._demography_migration_data = data
        return data
    if len(present) != len(MIGRATION_FILES):
        raise ValueError(
            "Incomplete domestic migration outputs in the composition demography domain: "
            "domestic_migration.csv and domestic_migration_coverage.csv are required "
            "together"
        )
    if not context.upstream_available("demography"):
        data = {"status": "upstream_unavailable"}
        context._demography_migration_data = data
        return data
    item = context.upstream.get("demography") or {}
    files = (item.get("candidate") or {}).get("analytical_files") or {}
    if not set(MIGRATION_FILES) <= set(files):
        raise ValueError("Upstream demography run lacks declared domestic migration outputs")
    raw_flows = context.upstream_rows("demography", "domestic_migration.csv")
    raw_coverage = context.upstream_rows("demography", "domestic_migration_coverage.csv")
    if not raw_coverage:
        raise ValueError(
            "Domestic migration coverage overview has no rows; ranking requires confirmed "
            "years and directions"
        )
    sources = context.upstream_object("demography", "sources.json") or {}
    verified_sources = set((sources.get("verified_objects") or {}).keys())
    flows = [
        row for row in raw_flows if _migration_year_allowed(context, row.get("year"))
    ]
    coverage = [
        row for row in raw_coverage if _migration_year_allowed(context, row.get("year"))
    ]
    validate_migration_inputs(flows, coverage, verified_sources, code=context.code)
    data = {
        "status": "present",
        "flows": flows,
        "coverage": coverage,
        "sources": sources,
        "verified_sources": verified_sources,
    }
    context._demography_migration_data = data
    return data


def _add_composition_migration_claim(context, page_slug, spec):
    prefix = "demography:"
    kind = spec["kind"]
    finding_ids = list(spec.get("finding_ids") or [])
    if kind == "migration_aggregate":
        verify_migration_aggregate(
            finding_ids, spec["value"], context.all_findings, prefix=prefix
        )
        selected = finding_ids
    else:
        selected = []
        for finding_id in finding_ids:
            finding = context.all_findings.get(prefix + finding_id)
            if finding is None:
                raise ValueError(
                    f"Migration analytical finding is missing in composition evidence: "
                    f"{finding_id}"
                )
            if finding_is_usable(finding):
                selected.append(finding_id)
    source_ids = list(spec.get("source_ids") or [])
    source_reference = str(spec.get("source_reference") or "")
    if source_ids:
        source_reference = (
            f"{source_reference}; source_ids={';'.join(sorted(set(source_ids)))}"
        )
    context.add_claim(
        page_slug,
        spec["section"],
        spec["label"],
        kind=kind,
        evidence_ids=[prefix + finding_id for finding_id in selected],
        value=spec["value"],
        unit=spec.get("unit", ""),
        status=spec.get("status", ""),
        source_reference=source_reference,
        note=spec.get("note", ""),
        numeric_check=False,
    )


def _migration_explanation_html(message):
    return (
        '<section class="domestic-migration" id="stehovani">'
        f"<h2>{html.escape(MIGRATION_SECTION)}</h2>"
        f'<p class="migration-meta">{html.escape(message)}</p>'
        "</section>"
    )


def build_demography_migration_section(context, page_slug):
    data = demography_migration_data(context)
    status = data.get("status")
    if status == "absent":
        return ""
    if status == "upstream_unavailable":
        message = (
            "Upstream demografický běh není v této publikaci k dispozici, proto nelze "
            "zobrazit vnitrostátní stěhování mezi obcemi. Ostatní demografické údaje "
            "zůstávají dostupné."
        )
        context.add_claim(
            page_slug,
            MIGRATION_SECTION,
            "Vnitrostátní stěhování – dostupnost",
            kind="figure",
            evidence_ids=[],
            value=None,
            status="unavailable",
            source_reference="upstream:demography:sources.json",
            note=message,
            numeric_check=False,
        )
        return _migration_explanation_html(message)
    if not data.get("coverage"):
        message = (
            "Pro zvolený rozsah publikace neobsahuje ověřený demografický běh žádné "
            "potvrzené roky vnitrostátního stěhování. Tabulky ani graf nejsou zobrazeny."
        )
        context.add_claim(
            page_slug,
            MIGRATION_SECTION,
            "Vnitrostátní stěhování – dostupnost v rozsahu publikace",
            kind="figure",
            evidence_ids=[],
            value=None,
            unit="zobrazených let",
            status="unavailable",
            source_reference="upstream:demography:domestic_migration_coverage.csv",
            note=message,
            numeric_check=False,
        )
        return _migration_explanation_html(message)
    html_text, claims = migration_section(
        data["flows"],
        data["coverage"],
        context.code,
        context.town,
        data["verified_sources"],
        data["sources"],
        page=page_slug,
        section=MIGRATION_SECTION,
        flow_href="data/domestic-migration.csv",
        coverage_href="data/domestic-migration-coverage.csv",
        method_href=f"{METHOD_PAGE}.html",
        source_prefix="upstream:demography:domestic_migration.csv",
        flow_link_label="CSV s ročními řádky v rozsahu publikace",
        coverage_link_label="Přehled pokrytí v rozsahu publikace (CSV)",
    )
    for claim in claims:
        _add_composition_migration_claim(context, page_slug, claim)
    flow_sources = sorted(
        {
            row.get("source_id", "")
            for row in data["flows"]
            if row.get("source_id") in data["verified_sources"]
        }
    )
    coverage_sources = sorted(
        {
            row.get("source_id", "")
            for row in data["coverage"]
            if row.get("source_id") in data["verified_sources"]
        }
    )
    flow_findings = sorted(
        {
            flow_finding_id(
                int(str(row.get("year")).strip()),
                row.get("origin_code", ""),
                row.get("destination_code", ""),
            )
            for row in data["flows"]
            if row.get("status") in {"observed", "observed_zero"}
        }
    )
    coverage_findings = sorted(
        {
            coverage_finding_id(
                int(str(row.get("year")).strip()), row.get("direction", "")
            )
            for row in data["coverage"]
            if row.get("direction") in {"in", "out"}
        }
    )
    for filename, label, description, source_ids, rows, finding_ids in (
        (
            "domestic_migration.csv",
            "Soubor data/domestic-migration.csv – roční řádky vnitrostátního stěhování "
            "v rozsahu publikace",
            "Roční řádky obec původu–obec cíle s počtem, stavem a odkazem na zdroj, "
            "oříznuté na rozsah publikace. Chybějící řádky se nedoplňují nulou; zdrojové "
            "API odpovědi se nedistribuují.",
            flow_sources,
            data["flows"],
            flow_findings,
        ),
        (
            "domestic_migration_coverage.csv",
            "Soubor data/domestic-migration-coverage.csv – přehled pokrytí po roce a směru "
            "v rozsahu publikace",
            "Stavy observed, observed_zero, unavailable, partial, suppressed a rejected po "
            "roce a směru včetně ověřených součtů a zdrojových odkazů, oříznuté na rozsah "
            "publikace.",
            coverage_sources,
            data["coverage"],
            coverage_findings,
        ),
    ):
        _add_composition_migration_claim(
            context,
            page_slug,
            migration_claim(
                page_slug,
                MIGRATION_SECTION,
                label,
                len(rows),
                finding_ids,
                source_ids,
                f"upstream:demography:{filename}; upstream:demography:sources.json",
                description,
                "new_independent_calculation",
                unit="řádků",
                kind="migration_dataset",
            ),
        )
    return html_text


def build_demography_page(context: PublicationContext):
    slug, title = DOMAIN_PAGES["demography"]
    h = context.highlights.get("demography") or {}
    body = [
        f"<h1>{html.escape(title)}</h1>",
        '<p class="lead">Historický vývoj počtu obyvatel, přirozené a migrační bilance, '
        "věkové struktury a podmíněné demografické scénáře.</p>",
        _scope_box(context, "demography"),
    ]
    start_year = h.get("observed_start_year")
    end_year = h.get("observed_end_year")
    body.append(
        _kpis(
            context,
            slug,
            "demography",
            [
                ("observed_start_population", f"Obyvatelé {start_year}", "osob", 0),
                ("observed_end_population", f"Obyvatelé {end_year}", "osob", 0),
                ("observed_population_change", f"Změna {start_year}–{end_year}", "osob", 0),
            ],
        )
    )
    # gated historical annual series from validated upstream demography run
    annual_rows = context.historical_rows("demography", "annual.csv")
    if annual_rows:
        by_year = {}
        for row in annual_rows:
            if str(row.get("municipality_code")) != context.code:
                continue
            year = _number(row.get("year"))
            if year is not None:
                by_year[int(year)] = row
        years = list(range(min(by_year), max(by_year) + 1)) if by_year else []
        field_map = {
            "population": ("Počet obyvatel k 31. 12.", "osob", 0, "POP"),
            "births": ("Narození", "osob", 0, "BIRTHS"),
            "deaths": ("Zemřelí", "osob", 0, "DEATHS"),
            "immigration": ("Přistěhovalí", "osob", 0, "IMMIGRATION"),
            "emigration": ("Vystěhovalí", "osob", 0, "EMIGRATION"),
            "natural_change": ("Přirozená měna", "osob", 0, "NATURAL_CHANGE"),
            "net_migration": ("Saldo stěhování", "osob", 0, "NET_MIGRATION"),
            "statistical_residual": ("Statistické reziduum", "osob", 0, "STATISTICAL_RESIDUAL"),
            "age_0_14_pct": ("Věk 0–14", "%", 1, None),
            "age_15_64_pct": ("Věk 15–64", "%", 1, None),
            "age_65_plus_pct": ("Věk 65+", "%", 1, None),
            "average_age": ("Průměrný věk", "let", 2, None),
            "completed_dwellings": ("Dokončené byty", "bytů", 0, None),
        }
        indicators = {}
        series_values = {}
        for key, (label, unit, digits, evidence_key) in field_map.items():
            values = []
            for y in years:
                row = by_year.get(y, {})
                value = _number(row.get(key))
                # Gate known aggregate/endpoint findings against rejected/unusable values.
                if key == "population" and y in {start_year, end_year}:
                    metric = "observed_start_population" if y == start_year else "observed_end_population"
                    if not context.highlight_gate("demography", metric)["usable"]:
                        value = None
                if evidence_key and key in {
                    "births",
                    "deaths",
                    "immigration",
                    "emigration",
                    "natural_change",
                    "net_migration",
                    "statistical_residual",
                }:
                    finding = context.first_finding("demography", field=key, kind="calculated")
                    if finding is None:
                        value = None
                values.append(value)
            series_values[key] = values
            if any(v is not None for v in values):
                indicators[key] = {
                    "label": label,
                    "zero": key not in {"population", "average_age"},
                    "variants": {
                        "abs": _variant(
                            {context.code: values}, {}, years, unit, digits, groups=False
                        )
                    },
                }
        historical_labels = tuple(
            (key, "Počet obyvatel k 31. 12." if key == "population" else label, unit)
            for key, (label, unit, _digits, _evidence) in field_map.items()
            if key in indicators
        )
        for index, y in enumerate(years):
            for key, field_label, unit in historical_labels:
                if key not in series_values:
                    continue
                value = series_values[key][index]
                if value is None:
                    continue
                context.defer_claim(
                    slug,
                    "Historický vývoj obce",
                    f"{field_label} ({y})",
                    evidence_ids=[],
                    value=value,
                    unit=unit,
                    status="observed" if key in {"population", "births", "deaths"} else "derived",
                    kind="derived_scenario_linkage",
                    source_reference=f"upstream:demography:annual.csv:year={y}:field={key}",
                    numeric_check=False,
                )
        if years:
            dataset = {
                "years": years,
                "entities": {context.code: context.town},
                "featured": [context.code],
                "highlight": context.code,
                "dims": [{"id": "unit", "label": "Jednotka", "options": [["abs", "Hodnota"]]}],
                "groups": {},
                "source": "Ověřený autonomní demografický běh; ČSÚ",
                "indicators": indicators,
            }
            context.page_datasets.setdefault(slug, {})["demografie"] = dataset
            body.append(
                _section(
                    "Historický vývoj v čase",
                    _explorer_block(
                        context,
                        slug,
                        "demografie",
                        dataset,
                        "Obyvatelstvo, pohyb a věková struktura",
                        "Obec",
                        source_reference="upstream:demography:annual.csv",
                    )
                    + _dataset_exact_tables(
                        dataset,
                        [
                            (
                                "Historické roční údaje obce – obyvatelé a pohyb",
                                [
                                    "population",
                                    "births",
                                    "deaths",
                                    "natural_change",
                                    "immigration",
                                    "emigration",
                                    "net_migration",
                                    "statistical_residual",
                                ],
                            ),
                            (
                                "Historické roční údaje obce – věk a dokončené byty",
                                [
                                    "age_0_14_pct",
                                    "age_15_64_pct",
                                    "age_65_plus_pct",
                                    "average_age",
                                    "completed_dwellings",
                                ],
                            ),
                        ],
                        "Zobrazit přesné hodnoty",
                    )
                    + _method_note(
                        "Roční hodnoty pocházejí z ověřeného demografického běhu. "
                        "Případné metodické a územní zlomy jsou uvedeny níže; nejsou slučovány "
                        "do srovnatelných intervalů."
                    ),
                )
            )
        breaks = h.get("breaks") or {}
        if any(breaks.values()):
            break_labels = {
                "census": "sčítání lidu",
                "territorial": "územní změna",
                "methodology": "metodická změna",
                "administrative": "správní změna",
            }
            body.append(
                _method_note(
                    "Zjištěné zlomy časové řady: "
                    + "; ".join(
                        f"{break_labels.get(str(key), 'jiný metodický nebo územní zlom')}: "
                        + ", ".join(map(str, value))
                        for key, value in sorted(breaks.items())
                        if value
                    )
                    + ". Hodnoty před a po zlomu nejsou bez vysvětlení slučovány."
                )
            )
    else:
        body.append(
            _unavailable_note(
                "Podrobná roční řada není v ověřeném upstream běhu k dispozici; "
                "zobrazujeme pouze konsolidované ukazatele z kompozičního běhu."
            )
        )
    peers_html = build_population_peers_section(context, slug)
    if peers_html:
        body.append(peers_html)
    migration_html = build_demography_migration_section(context, slug)
    if migration_html:
        body.append(migration_html)
    age_presentation = age_composition_data(context)
    body.append(build_age_composition_section(context, slug))
    if age_presentation.get("status") == "available":
        context.page_datasets.setdefault(slug, {})["vekove_slozeni"] = age_public_payload(
            context
        )
    # age pyramid from opening stock
    opening = context.upstream_rows("demography", "opening_stock.csv")
    if opening:
        bins = {age: {"male": 0.0, "female": 0.0} for age in range(0, 101, 5)}
        seen = set()
        valid = True
        for row in opening:
            sex = str(row.get("sex") or "")
            age = _number(row.get("age"))
            value = _number(row.get("population"))
            if (
                sex not in {"male", "female"}
                or age is None
                or not 0 <= age <= 100
                or value is None
                or value < 0
            ):
                valid = False
                break
            key = (sex, int(age))
            if key in seen:
                valid = False
                break
            seen.add(key)
            bins[int(age) // 5 * 5][sex] += value
        if valid and len(seen) == 202:
            pyramid_rows = []
            table_rows = []
            for age, row in reversed(list(bins.items())):
                label = "100+" if age == 100 else f"{age}–{age + 4}"
                pyramid_rows.append((label, row["male"], row["female"]))
                table_rows.append([label, cz_number(row["male"], 0), cz_number(row["female"], 0)])
            evidence = []
            opening_finding = context.first_finding("demography", kind="reconstructed")
            if opening_finding:
                evidence.append(opening_finding.get("id"))
            context.add_claim(
                slug,
                "Věková struktura",
                "Rekonstruovaná výchozí věková struktura podle pohlaví",
                kind="figure",
                evidence_ids=evidence,
                source_reference="upstream:demography:opening_stock.csv",
            )
            body.append(
                _section(
                    "Věková struktura na počátku projekce",
                    '<figure class="static-figure"><figcaption>Rekonstruovaná výchozí věková '
                    "struktura podle pohlaví (osoby). Podrobná tabulka je alternativou k obrázku."
                    "</figcaption>"
                    + chart_components.pyramid(
                        "Rekonstruovaná výchozí věková struktura podle pohlaví",
                        pyramid_rows,
                    )
                    + "</figure>"
                    + table_html(
                        "Výchozí věková struktura (rekonstrukce, osoby)",
                        [("Věk", "text"), ("Muži", "num"), ("Ženy", "num")],
                        table_rows,
                    )
                    + _caveat_box(
                        "Věková struktura je rekonstruovaný modelový vstup, nikoli přímo "
                        "pozorovaný census osob v jednotlivých pásmech."
                    ),
                )
            )
    # scenarios
    projection = context.upstream_rows("demography", "projection.csv")
    scenarios = h.get("scenarios") or {}
    horizon = _year_from_value(context.effective_horizon)
    usable_scenarios = []
    for name, info in scenarios.items():
        if not isinstance(info, dict) or not info.get("usable"):
            continue
        info_year = _year_from_value(info.get("year"))
        if horizon is None or info_year is None or info_year > horizon:
            continue
        usable_scenarios.append(name)
    usable_scenarios.sort(
        key=lambda name: (
            DEMOGRAPHIC_SCENARIO_ORDER.index(name)
            if name in DEMOGRAPHIC_SCENARIO_ORDER
            else len(DEMOGRAPHIC_SCENARIO_ORDER),
            name,
        )
    )
    scenario_table = []
    for name in usable_scenarios:
        info = scenarios[name]
        label = scenario_label(name, "demography")
        row = [
            label,
            _format_cell(info.get("year"), 0),
            _format_cell(info.get("closing_population"), 1),
            _status_label(info.get("status"), info.get("consumption_status")),
        ]
        scenario_table.append(row)
        if info.get("closing_population") is not None:
            evidence_ids = [info.get("evidence_id")] if info.get("evidence_id") else []
            context.add_claim(
                slug,
                "Podmíněné scénáře",
                f"Koncový stav obyvatel scénáře {label} ({info.get('year')})",
                evidence_ids=evidence_ids,
                value=float(info["closing_population"]),
                unit="osob",
                status=info.get("consumption_status"),
                source_reference=(
                    ""
                    if evidence_ids
                    else f"upstream:demography:projection.csv:scenario={name}:year={info.get('year')}"
                ),
            )
    catalogue = demographic_scenario_catalogue(context)
    scenario_html = ""
    if catalogue.get("entries"):
        scenario_html += _scenario_glossary_link("scenare-demografie")
        # The full catalogue is secondary to the results and repeated on the method page,
        # so it starts collapsed (complete and script-free).
        scenario_html += (
            '<details class="scenario-assumptions"><summary>Co předpokládají jednotlivé '
            f"scénáře ({len(catalogue['entries'])})</summary>"
            + _method_note(
                html.escape(catalogue["common_cs"]),
                title="Společná nastavení demografických scénářů",
            )
            + _scenario_cards(catalogue["entries"])
            + "</details>"
        )
    if scenario_table:
        scenario_html += (
            "<h3>Výsledek scénářů na efektivním horizontu</h3>"
            + table_html(
                f"Podmíněné scénáře – koncový stav obyvatel (efektivní horizont {context.effective_horizon})",
                [("Scénář", "text"), ("Rok", "num"), ("Obyvatelé", "num"), ("Stav", "text")],
                scenario_table,
            )
        )
        scenario_html += _caveat_box(
            "Scénáře jsou podmíněné kohortní výpočty podle zadaných předpokladů; "
            "nevyjadřují pravděpodobnost ani doporučení a nejde o předpověď."
        )
        if projection:
            grouped = defaultdict(dict)
            for row in projection:
                if str(row.get("municipality_code")) != context.code:
                    continue
                scenario = str(row.get("scenario") or "")
                year = _number(str(row.get("reference_date") or "")[:4])
                if (
                    scenario not in usable_scenarios
                    or year is None
                    or horizon is None
                    or int(year) > horizon
                ):
                    continue
                grouped[scenario][int(year)] = row
            series_scenarios = [name for name in usable_scenarios if grouped.get(name)]
            if series_scenarios:
                years = sorted(
                    {
                        year
                        for name in series_scenarios
                        for year in grouped.get(name, {})
                        if year <= horizon
                    }
                )
                fields = {
                    "closing_population": ("Počet obyvatel k 31. 12.", "osob", 0),
                    "births": ("Narození", "osob", 0),
                    "deaths": ("Zemřelí", "osob", 0),
                    "arrivals": ("Přistěhovalí", "osob", 0),
                    "departures": ("Vystěhovalí", "osob", 0),
                    "net_migration": ("Saldo stěhování", "osob", 0),
                }
                indicators = {}
                for key, (label, unit, digits) in fields.items():
                    values = {
                        name: [
                            _number((grouped.get(name, {}).get(year) or {}).get(key))
                            for year in years
                        ]
                        for name in series_scenarios
                    }
                    indicators[key] = {
                        "label": label,
                        "zero": key != "closing_population",
                        "variants": {
                            "abs": _variant(values, {}, years, unit, digits, groups=False)
                        },
                    }
                dataset = {
                    "years": years,
                    "entities": {name: scenario_label(name, "demography") for name in series_scenarios},
                    "featured": series_scenarios,
                    "highlight": series_scenarios[0],
                    "dims": [{"id": "unit", "label": "Jednotka", "options": [["abs", "Hodnota"]]}],
                    "groups": {},
                    "source": "Podmíněné kohortní scénáře z ověřeného demografického běhu; "
                    f"zobrazeno do efektivního horizontu {context.effective_horizon}",
                    "indicators": indicators,
                }
                context.page_datasets.setdefault(slug, {})["demograficke_scenare"] = dataset
                annual_rows = []
                for name in series_scenarios:
                    label = scenario_label(name, "demography")
                    for year in years:
                        source = grouped.get(name, {}).get(year) or {}
                        row_values = {}
                        for key in fields:
                            row_values[key] = _number(source.get(key))
                        annual_rows.append(
                            [
                                label,
                                year,
                                *[
                                    _format_cell(row_values[key], fields[key][2])
                                    for key in fields
                                ],
                            ]
                        )
                        for key, (field_label, unit, _digits) in fields.items():
                            value = row_values[key]
                            if value is not None:
                                context.defer_claim(
                                    slug,
                                    "Roční průběh demografických scénářů",
                                    f"{field_label} – {label} ({year})",
                                    evidence_ids=[],
                                    value=value,
                                    unit=unit,
                                    status="conditional",
                                    kind="derived_scenario_linkage",
                                    source_reference=(
                                        f"upstream:demography:projection.csv:scenario={name}:"
                                        f"year={year}:field={key}"
                                    ),
                                    numeric_check=False,
                                )
                scenario_html = (
                    _explorer_block(
                        context,
                        slug,
                        "demograficke_scenare",
                        dataset,
                        f"Vývoj podle podmíněných scénářů do horizontu {context.effective_horizon}",
                        "Scénář",
                        entity_forms=("scénář", "scénáře", "scénářů"),
                        evidence_ids=[
                            info.get("evidence_id")
                            for name in series_scenarios
                            for info in [scenarios.get(name) or {}]
                            if isinstance(info, dict) and info.get("evidence_id")
                        ],
                        source_reference="upstream:demography:projection.csv",
                        note=(
                            "Zobrazeny jsou pouze ověřené scénáře a roky do efektivního horizontu "
                            f"{context.effective_horizon}; hodnoty za horizontem nejsou publikovány."
                        ),
                    )
                    + scenario_html
                    + _method_note(
                        f"Graf, jeho datový soubor i tabulka obsahují pouze roky do efektivního horizontu "
                        f"{context.effective_horizon}. Hodnoty za tímto horizontem nejsou součástí publikace."
                    )
                    + _exact_values(table_html(
                        "Roční průběh demografických scénářů do efektivního horizontu "
                        f"{context.effective_horizon}",
                        [
                            ("Scénář", "text"),
                            ("Rok", "num"),
                            ("Počet obyvatel", "num"),
                            ("Narození", "num"),
                            ("Zemřelí", "num"),
                            ("Přistěhovalí", "num"),
                            ("Vystěhovalí", "num"),
                            ("Saldo stěhování", "num"),
                        ],
                        annual_rows,
                    ))
                )
    else:
        scenario_html = _unavailable_note(
            "Podmíněné demografické scénáře nejsou v tomto ověřeném běhu k dispozici "
            "(historický režim, chybějící projekce nebo horizont mimo publikované scénáře). "
            "Historická data zůstávají dostupná."
        )
    body.append(_section("Podmíněné demografické scénáře", scenario_html))
    if usable_scenarios:
        detail_migration_scenarios = [
            name for name in ("recent", "zero", "stress") if name in usable_scenarios
        ] or usable_scenarios[:3]
        detail_migration_charts = (
            _outlook_line_chart(
                context, detail_migration_scenarios, "demography", "arrivals",
                "Přistěhovalí ročně podle scénářů", unit="osob/rok", digits=0, page=slug,
            )
            + _outlook_line_chart(
                context, detail_migration_scenarios, "demography", "departures",
                "Vystěhovalí ročně podle scénářů", unit="osob/rok", digits=0, page=slug,
            )
        )
        if detail_migration_charts:
            body.append(
                _section(
                    "Stěhování podle scénářů",
                    "<p>Roční počty přistěhovalých a vystěhovalých podle vybraných scénářů "
                    "(stejné roční hodnoty jako v tabulce výše; přesné roční hodnoty jsou "
                    "v rozbalovacích tabulkách pod grafy).</p>"
                    + detail_migration_charts,
                    anchor="stehovani-podle-scenaru",
                )
            )
    limitations = h.get("missing_scenarios_at_horizon") or []
    if limitations:
        body.append(
            _caveat_box(
                f"Na efektivním horizontu {h.get('horizon_year')} chybí scénáře: "
                + ", ".join(map(str, limitations))
                + "."
            )
        )
    return {
        "slug": slug,
        "title": title,
        "summary": (
            f"Vývoj obyvatel {start_year}–{end_year} a podmíněné scénáře. "
            "Scénáře nejsou předpověďmi."
        ),
        "body": "".join(body),
    }


FUNCTIONAL_EXPORT = "data/vydaje-podle-oblasti.csv"
FUNCTIONAL_EXPORT_FIELDS = [
    "year",
    "function",
    "function_label_cs",
    "current_czk_nominal",
    "capital_czk_nominal",
    "total_czk_nominal",
    "total_czk_real_per_capita",
    "price_base_year",
    "evidence_ids",
]


def functional_expenditure_data(context):
    """Actual expenditure by service function from gated finance findings (issue #30).

    Only years whose reconciliation finding is usable are published; within them every
    value comes from its own usable finding, so a gated value stays absent, never zero.
    """
    cached = getattr(context, "_functional_expenditure", None)
    if cached is not None:
        return cached
    years = defaultdict(dict)
    reconciliation = {}
    price_base_year = None
    for finding in context.all_findings.values():
        if finding.get("domain") != "finance":
            continue
        original = str(finding.get("original_id") or "")
        if not original.startswith("FIN-FUNCTION-"):
            continue
        usable = context.usable_original("finance", original)
        if usable is None or usable.get("value") is None:
            continue
        year = int(usable["year"])
        if original.startswith("FIN-FUNCTION-RECONCILIATION-"):
            reconciliation[year] = usable
            continue
        function = str(usable.get("function") or "")
        entry = years[year].setdefault(
            function,
            {"function": function, "label": usable.get("function_label_cs") or function, "ids": {}},
        )
        key = "per_capita_real" if "-PER-CAPITA-REAL-" in original else usable.get(
            "expenditure_type"
        )
        if key == "per_capita_real":
            price_base_year = usable.get("price_base_year") or price_base_year
        entry[key] = float(usable["value"])
        entry["ids"][key] = usable["id"]
    published = {}
    for year in sorted(years):
        if year not in reconciliation:
            continue
        rows = sorted(
            years[year].values(),
            key=lambda row: (-(row.get("total") or 0.0), str(row["label"])),
        )
        published[year] = {"rows": rows, "reconciliation": reconciliation[year]}
    result = {
        "status": "available" if published else "unavailable",
        "years": published,
        "price_base_year": price_base_year,
    }
    context._functional_expenditure = result
    return result


def _functional_bars_html(year, rows):
    """Stacked bars: current and capital expenditure per function, all values as text."""
    shown = [row for row in rows if (row.get("total") or 0) > 0]
    if not shown:
        return "<p>Graf nelze zobrazit: v tomto roce nejsou kladné výdaje.</p>"
    domain = chart_components.bar_domain([row["total"] for row in shown])
    items = []
    for row in shown:
        current = row.get("current") or 0.0
        capital = row.get("capital") or 0.0
        start = max(current, 0.0)
        marks = [(0, start, "main")] if start else []
        if capital > 0:
            marks.append((start, start + capital, "third"))
        items.append(
            chart_components.bar_row(
                row["label"],
                chart_components.bar_line(marks, _money_cs(row["total"]), domain),
                f"běžné {_money_cs(current)} · investice {_money_cs(capital)}",
            )
        )
    return chart_components.bar_chart(
        f"Skutečné výdaje podle oblastí v roce {year} (běžné ceny)",
        items,
        value_chars=max(len(_money_cs(row["total"])) for row in shown) + 1,
        legend=(("main", "běžné výdaje"), ("third", "kapitálové výdaje (investice)")),
        label=f"Výdaje podle oblastí v roce {year}",
    )


def functional_expenditure_csv_export(context):
    data = functional_expenditure_data(context)
    if data["status"] != "available":
        return None
    rows = []
    for year, block in data["years"].items():
        for row in block["rows"]:
            rows.append(
                {
                    "year": year,
                    "function": row["function"],
                    "function_label_cs": row["label"],
                    "current_czk_nominal": row.get("current", ""),
                    "capital_czk_nominal": row.get("capital", ""),
                    "total_czk_nominal": row.get("total", ""),
                    "total_czk_real_per_capita": row.get("per_capita_real", ""),
                    "price_base_year": data.get("price_base_year") or "",
                    "evidence_ids": ";".join(sorted(row["ids"].values())),
                }
            )
    return FUNCTIONAL_EXPORT_FIELDS, rows


def _functional_table_rows(context, slug, section, year, rows):
    table = []
    for row in rows:
        cells = [row["label"]]
        for key, unit in (
            ("current", "CZK"),
            ("capital", "CZK"),
            ("total", "CZK"),
            ("per_capita_real", "CZK per person"),
        ):
            value = row.get(key)
            cells.append(_format_cell(value, 0))
            if value is not None:
                context.add_claim(
                    slug,
                    section,
                    f"{row['label']} – {FUNCTIONAL_KEY_CS[key]} ({year})",
                    evidence_ids=[row["ids"][key]],
                    value=value,
                    unit=unit,
                    status="validated",
                )
        table.append(cells)
    return table


FUNCTIONAL_KEY_CS = {
    "current": "běžné výdaje",
    "capital": "kapitálové výdaje",
    "total": "výdaje celkem",
    "per_capita_real": "výdaje na obyvatele ve stálých cenách",
}


def build_functional_expenditure_section(context, slug):
    data = functional_expenditure_data(context)
    title = "Na co obec vydává peníze?"
    if data["status"] != "available":
        return _section(
            title,
            _unavailable_note(
                "Výdaje podle oblastí nejsou v tomto ověřeném běhu k dispozici "
                "(chybí ověřený rozpad nebo nesouhlasí jeho kontrolní součet)."
            ),
            anchor="vydaje-podle-oblasti",
        )
    years = sorted(data["years"])
    latest = years[-1]
    base_year = data.get("price_base_year") or "—"
    latest_block = data["years"][latest]
    reconciliation = latest_block["reconciliation"]
    top = [row for row in latest_block["rows"] if (row.get("total") or 0) > 0][:3]
    for row in top:
        context.add_claim(
            slug,
            title,
            f"{row['label']} – výdaje celkem ({latest})",
            evidence_ids=[row["ids"]["total"]],
            value=row["total"],
            unit="CZK",
            status="validated",
        )
    context.add_claim(
        slug,
        title,
        f"Výdaje rozdělené do oblastí celkem ({latest})",
        evidence_ids=[reconciliation["id"]],
        value=reconciliation["value"],
        unit="CZK",
        status="validated",
    )
    top_text = ", ".join(
        f"{html.escape(row['label'].lower())} ({_money_cs(row['total'])})" for row in top
    )
    difference = reconciliation.get("difference_vs_total_expenditure_czk")
    matches_total = difference is not None and abs(float(difference)) < 0.005
    answer = (
        f"<p>V roce {latest} obec vydala na jednotlivé oblasti celkem "
        f"{_money_cs(reconciliation['value'])}. Nejvíc šlo na {top_text}."
        + (" Součet oblastí odpovídá celkovým výdajům obce." if matches_total else "")
        + "</p>"
    )
    options = "".join(
        f'<option value="{year}"' + (" selected" if year == latest else "") + f">{year}</option>"
        for year in reversed(years)
    )
    controls = (
        '<div class="fx-controls" hidden><label>Rok '
        f'<select data-fx-year aria-controls="fx-years">{options}</select></label> '
        f'<span class="fx-status" aria-live="polite">Zobrazen rok {latest} '
        f"z {len(years)} dostupných let.</span></div>"
    )
    blocks = []
    all_rows = []
    years_with_difference = []
    evidence_ids = [reconciliation["id"]]
    for year in years:
        block = data["years"][year]
        rows = block["rows"]
        zero = [row["label"] for row in rows if row.get("total") == 0]
        year_difference = block["reconciliation"].get("difference_vs_total_expenditure_czk")
        difference_note = ""
        if year_difference is not None and abs(float(year_difference)) >= 0.005:
            direction = "nižší" if float(year_difference) < 0 else "vyšší"
            difference_note = (
                f'<p class="method-note">V roce {year} je součet oblastí o '
                f"{_money_cs(abs(float(year_difference)))} {direction} než celkové výdaje "
                "obce v souhrnném výkazu.</p>"
            )
            years_with_difference.append(year)
        table_rows = _functional_table_rows(context, slug, title, year, rows)
        all_rows.extend([str(year), *cells] for cells in table_rows)
        if year == latest:
            evidence_ids.extend(row["ids"].get("total") for row in rows)
        blocks.append(
            f'<div class="fx-year" data-year="{year}"' + ("" if year == latest else " hidden") + ">"
            + _functional_bars_html(year, rows)
            + difference_note
            + (
                f'<p class="method-note">Bez výdajů v roce {year}: '
                + html.escape(", ".join(zero))
                + ".</p>"
                if zero
                else ""
            )
            + _exact_values(
                table_html(
                    f"Výdaje podle oblastí v roce {year}",
                    [
                        ("Oblast", "text"),
                        ("Běžné výdaje (Kč)", "num"),
                        ("Kapitálové výdaje (Kč)", "num"),
                        ("Celkem (Kč)", "num"),
                        (f"Na obyvatele (Kč, ceny {base_year})", "num"),
                    ],
                    table_rows,
                ),
                f"Zobrazit přesné hodnoty za rok {year}",
            )
            + "</div>"
        )
    all_years = _exact_values(
        table_html(
            f"Výdaje podle oblastí {years[0]}–{latest}",
            [
                ("Rok", "num"),
                ("Oblast", "text"),
                ("Běžné výdaje (Kč)", "num"),
                ("Kapitálové výdaje (Kč)", "num"),
                ("Celkem (Kč)", "num"),
                (f"Na obyvatele (Kč, ceny {base_year})", "num"),
            ],
            all_rows,
        ),
        f"Zobrazit všechny roky {years[0]}–{latest} v tabulce",
    )
    excluded = reconciliation.get("excluded_financing_czk")
    notes = _method_note(
        "Oblasti jsou skupiny oficiálních paragrafů rozpočtové skladby podle klasifikace "
        "frameworku. Zahrnuty jsou jen skutečně utracené peníze, ne schválený ani upravený "
        "rozpočet. Převody mezi vlastními účty obce (paragraf 6330) jsou jen přesuny peněz, "
        "ne výdaj na službu, proto nejsou započteny"
        + (f" (v roce {latest} celkem {_money_cs(excluded)})" if excluded else "")
        + ". Kapitálové výdaje (investice) se rok od roku výrazně mění, jedna stavba může "
        "oblast na rok výrazně zvýšit. Částky jsou v běžných cenách; údaj na obyvatele je "
        f"přepočten na ceny roku {base_year} a vztažen k počtu obyvatel k 31. 12."
        + (
            " V letech "
            + ", ".join(str(year) for year in years_with_difference)
            + " se součet oblastí liší od celkových výdajů v souhrnném výkazu, ačkoli "
            "podrobný výkaz podle paragrafů je úplný; rozdíl uvádíme u daného roku "
            "a nedopočítáváme ho."
            if years_with_difference
            else ""
        ),
        key="functional-expenditure-method",
    )
    context.functional_expenditure_script = True
    return _section(
        title,
        answer
        + '<div class="fx" data-fx id="fx-years">'
        + controls
        + "".join(blocks)
        + "</div>"
        + all_years
        + f'<p class="method-note"><a href="{FUNCTIONAL_EXPORT}">Data (CSV)</a></p>'
        + _evidence_note([item for item in evidence_ids if item])
        + notes,
        anchor="vydaje-podle-oblasti",
    )


def build_census_overview_card(context):
    """Overview route to the Census 2021 household and dwelling section (issue #32)."""
    if census_household_dwelling_data(context)["status"] != "available":
        return ""
    return (
        '<article class="overview-card census-composition-overview-card">'
        f'<h3><a href="bydleni.html#{CENSUS_COMPOSITION_ANCHOR}">Jaké domácnosti tu žijí '
        "a v jakých bytech?</a></h3>"
        "<p>Složení a velikost domácností a obydlené byty podle druhu domu, způsobu užívání, "
        "plochy a počtu místností ze sčítání 2021.</p></article>"
    )


def build_functional_expenditure_overview_card(context):
    """Overview route to the expenditure-by-function section (issue #30)."""
    data = functional_expenditure_data(context)
    if data["status"] != "available":
        return ""
    years = sorted(data["years"])
    latest = years[-1]
    top = next(
        (row for row in data["years"][latest]["rows"] if (row.get("total") or 0) > 0), None
    )
    lead = (
        f" V roce {latest} šlo nejvíc na oblast {html.escape(top['label'].lower())}."
        if top
        else ""
    )
    return (
        '<article class="overview-card functional-expenditure-overview-card">'
        '<h3><a href="finance.html#vydaje-podle-oblasti">Na co obec vydává peníze?</a></h3>'
        "<p>Skutečné výdaje obce rozdělené podle oblastí, jako je doprava, školství nebo "
        f"vodní hospodářství, za roky {years[0]}–{latest}.{lead}</p></article>"
    )


FINANCE_METRIC_GROUPS = (
    {
        "anchor": "finance-prijmy-a-vydaje",
        "question": "Kolik město vybere a utratí?",
        "table": "Příjmy, výdaje a saldo rozpočtu",
        "fields": {
            "total_revenue_czk_nominal": "Všechny příjmy roku po odečtení převodů mezi "
            "vlastními účty (konsolidace).",
            "total_expenditure_czk_nominal": "Všechny výdaje roku po konsolidaci.",
            "budget_balance_czk_nominal": "Příjmy minus výdaje; záporné saldo znamená, že "
            "město v daném roce spotřebovalo rezervy nebo si půjčilo.",
            "current_revenue_czk_nominal": "Pravidelné příjmy (daně, poplatky, neinvestiční "
            "dotace) bez kapitálových příjmů a investičních dotací.",
            "current_expenditure_czk_nominal": "Výdaje na chod města (provoz, mzdy, služby) "
            "bez investic.",
        },
    },
    {
        "anchor": "finance-provoz",
        "question": "Zbývá z běžného provozu na investice?",
        "table": "Provozní hospodaření",
        "fields": {
            "operating_balance_czk_nominal": "Běžné příjmy minus běžné výdaje: kolik z "
            "pravidelného provozu zbude.",
            "operating_balance_after_principal_czk_nominal": "Provozní saldo po splátkách "
            "jistiny úvěrů: kolik zbude na investice z vlastních zdrojů.",
            "operating_margin_pct": "Provozní saldo jako podíl běžných příjmů.",
            "five_year_operating_capacity_czk_2025": "Součet provozního salda po splátkách "
            "za posledních pět let v cenách roku 2025.",
        },
    },
    {
        "anchor": "finance-investice",
        "question": "Kolik město investuje?",
        "table": "Investice",
        "fields": {
            "capital_expenditure_czk_nominal": "Výdaje na investice (stavby, pozemky, "
            "vybavení).",
            "capital_expenditure_per_capita_nominal": "Kapitálové výdaje na obyvatele "
            "k 31. 12.",
            "five_year_capex_volatility_cv_pct": "Jak moc investice na obyvatele kolísají "
            "v pěti letech (variační koeficient v cenách 2025); vyšší hodnota znamená "
            "nerovnoměrnější investice.",
        },
    },
    {
        "anchor": "finance-dluh-a-rezervy",
        "question": "Kolik město dluží a kolik má na účtech?",
        "table": "Dluh a rezervy",
        "fields": {
            "debt_service_czk_nominal": "Úroky a splátky jistiny zaplacené v roce.",
            "debt_balance_czk_nominal": "Součet vybraných dluhových účtů rozvahy na konci "
            "roku; nejde o dluh podle rozpočtových pravidel.",
            "debt_pct_current_revenue": "Vybraný dluh jako podíl běžných příjmů.",
            "bank_reserves_czk_nominal": "Zůstatek na bankovních účtech na konci roku.",
        },
    },
)


def _finance_metric_guide(indicators):
    """Reader-facing overview of the finance chart metrics with links to their tables."""
    groups = []
    for group in FINANCE_METRIC_GROUPS:
        items = [
            f"<dt>{html.escape(indicators[field]['label'])}</dt>"
            f"<dd>{html.escape(text)}</dd>"
            for field, text in group["fields"].items()
            if field in indicators
        ]
        if not items:
            continue
        groups.append(
            f'<h3>{html.escape(group["question"])}</h3>'
            f'<dl class="metric-guide">{"".join(items)}</dl>'
            f'<p><a href="#{group["anchor"]}">Přesné roční hodnoty: '
            f'{html.escape(group["table"].lower())}</a></p>'
        )
    if not groups:
        return ""
    return (
        '<section class="metric-overview" id="financni-ukazatele">'
        "<h2>Co jednotlivé finanční ukazatele znamenají</h2>"
        "<p>Graf výše nabízí všechny tyto ukazatele; pod přehledem jsou jejich přesné roční "
        "hodnoty po tématech.</p>" + "".join(groups) + "</section>"
    )


def build_finance_page(context: PublicationContext):
    slug, title = DOMAIN_PAGES["finance"]
    h = context.highlights.get("finance") or {}
    latest_year = h.get("latest_actual_year")
    body = [
        f"<h1>{html.escape(title)}</h1>",
        '<p class="lead">Historické hospodaření obce, jeho struktura, dluhová pozice a '
        "popisné srovnání s podobně velkými obcemi.</p>",
        _scope_box(context, "finance"),
    ]
    body.append(
        _kpis(
            context,
            slug,
            "finance",
            [
                (
                    "latest_actual_total_revenue_czk_nominal",
                    f"Celkové příjmy ({latest_year})",
                    "CZK",
                    0,
                ),
                (
                    "latest_actual_total_expenditure_czk_nominal",
                    f"Celkové výdaje ({latest_year})",
                    "CZK",
                    0,
                ),
                (
                    "latest_actual_operating_balance_czk_nominal",
                    f"Provozní saldo ({latest_year})",
                    "CZK",
                    0,
                ),
                (
                    "latest_actual_debt_balance_czk_nominal",
                    f"Vybraný dluh ({latest_year})",
                    "CZK",
                    0,
                ),
            ],
        )
    )
    finance_fields = {
        "total_revenue_czk_nominal": ("Celkové příjmy", "CZK", 0),
        "total_expenditure_czk_nominal": ("Celkové výdaje", "CZK", 0),
        "budget_balance_czk_nominal": ("Rozpočtové saldo", "CZK", 0),
        "current_revenue_czk_nominal": ("Běžné příjmy", "CZK", 0),
        "current_expenditure_czk_nominal": ("Běžné výdaje", "CZK", 0),
        "operating_balance_czk_nominal": ("Provozní saldo", "CZK", 0),
        "operating_balance_after_principal_czk_nominal": (
            "Provozní saldo po splátkách jistiny",
            "CZK",
            0,
        ),
        "capital_expenditure_czk_nominal": ("Kapitálové výdaje", "CZK", 0),
        "debt_service_czk_nominal": ("Dluhová služba", "CZK", 0),
        "debt_balance_czk_nominal": ("Vybraný dluh", "CZK", 0),
        "bank_reserves_czk_nominal": ("Bankovní rezervy", "CZK", 0),
        "operating_margin_pct": ("Provozní marže", "%", 1),
        "debt_pct_current_revenue": ("Vybraný dluh / běžné příjmy", "%", 1),
        "capital_expenditure_per_capita_nominal": ("Kapitálové výdaje na obyvatele", "CZK", 0),
        "five_year_operating_capacity_czk_2025": (
            "Pětiletá provozní kapacita (ceny 2025)",
            "CZK",
            0,
        ),
        "five_year_capex_volatility_cv_pct": ("Kolísání investic za 5 let (CV)", "%", 1),
    }
    series = defaultdict(dict)
    years = set()
    evidence_by_field = {}
    for field in finance_fields:
        findings = context.findings_for("finance", field=field, usable=True)
        if not findings:
            continue
        for finding in findings:
            year = _number(finding.get("year"))
            if year is None:
                continue
            years.add(int(year))
            series[field][int(year)] = finding
            evidence_by_field.setdefault(field, []).append(finding.get("id"))
    years_sorted = sorted(years)
    if years_sorted:
        indicators = {}
        for field, (label, unit, digits) in finance_fields.items():
            if field not in series:
                continue
            values = [
                _number(series[field].get(year, {}).get("value")) if year in series[field] else None
                for year in years_sorted
            ]
            if any(v is not None for v in values):
                indicators[field] = {
                    "label": label,
                    "zero": field
                    in {
                        "budget_balance_czk_nominal",
                        "operating_balance_czk_nominal",
                        "operating_balance_after_principal_czk_nominal",
                    },
                    "variants": {
                        "abs": _variant(
                            {context.code: values}, {}, years_sorted, unit, digits, groups=False
                        )
                    },
                }
        if indicators:
            dataset = {
                "years": years_sorted,
                "entities": {context.code: context.town},
                "featured": [context.code],
                "highlight": context.code,
                "dims": [{"id": "unit", "label": "Jednotka", "options": [["abs", "Hodnota"]]}],
                "groups": {},
                "source": "Ověřené konsolidované finanční výstupy",
                "indicators": indicators,
            }
            context.page_datasets.setdefault(slug, {})["finance"] = dataset
            claim_ids = sorted({fid for ids in evidence_by_field.values() for fid in ids})
            body.append(
                _section(
                    "Vývoj příjmů, výdajů a dluhu",
                    _explorer_block(
                        context,
                        slug,
                        "finance",
                        dataset,
                        "Historické finanční ukazatele",
                        "Obec",
                        evidence_ids=claim_ids,
                        source_reference="composition:finance evidence findings",
                        note="Nominální hodnoty v běžných cenách; reálné ukazatele jsou označeny cenovým základem.",
                    ),
                )
            )
        # Complete exact tables for every chart metric, grouped by topic (issue #35).
        for field in indicators:
            for year in years_sorted:
                finding = series.get(field, {}).get(year)
                value = _number(finding.get("value")) if finding else None
                if finding is None or value is None:
                    continue
                context.defer_claim(
                    slug,
                    "Roční finanční ukazatele",
                    f"{finance_fields[field][0]} ({year})",
                    evidence_ids=[finding.get("id")] if finding.get("id") else [],
                    value=value,
                    unit=finance_fields[field][1],
                    status=finding.get("consumption_status") or finding.get("status"),
                    kind="finding_value" if finding.get("id") else "derived_scenario_linkage",
                    source_reference=(
                        "" if finding.get("id") else f"composition:finance:{field}:{year}"
                    ),
                )
        if indicators:
            body.append(
                _finance_metric_guide(indicators)
                + _dataset_exact_tables(
                    dataset,
                    [
                        (group["table"], group["fields"], group["anchor"])
                        for group in FINANCE_METRIC_GROUPS
                    ],
                    "Zobrazit přesné hodnoty",
                )
                + _evidence_note(
                    sorted({fid for ids in evidence_by_field.values() for fid in ids})
                )
                + _caveat_box(
                    "Částky jsou nominální v běžných cenách, není-li u ukazatele uveden cenový "
                    "základ. Hodnoty jsou za skutečné rozpočtové roky; schválené a upravené "
                    "rozpočty nejsou směšovány se skutečností. Pětileté ukazatele existují "
                    "jen pro roky, kdy je k dispozici všech pět předchozích let. Vybraný dluh "
                    "je nestatutárně ohraničený ukazatel vybraných účtů, nikoli celkový dluh "
                    "obce. Pomlčka znamená nedostupnou hodnotu, ne nulu."
                )
            )
        # latest-year budget structure bars from gated evidence
        if latest_year is not None:
            structure_fields = [
                "current_revenue_czk_nominal",
                "current_expenditure_czk_nominal",
                "capital_expenditure_czk_nominal",
                "operating_balance_czk_nominal",
                "budget_balance_czk_nominal",
                "debt_service_czk_nominal",
            ]
            bar_rows = []
            structure_ids = []
            for field in structure_fields:
                finding = series.get(field, {}).get(int(latest_year))
                if not finding or finding.get("value") is None:
                    continue
                value = _number(finding.get("value"))
                label = finance_fields[field][0]
                bar_rows.append((label, value, None, None, finding.get("status"), ""))
                structure_ids.append(finding.get("id"))
                context.add_claim(
                    slug,
                    "Struktura posledního skutečného roku",
                    f"{label} ({latest_year})",
                    evidence_ids=[finding.get("id")],
                    value=value,
                    unit="CZK",
                    status=finding.get("consumption_status"),
                )
            if bar_rows:
                # Only gross flows share one axis; balances are differences of those flows
                # and are stated in words and in the exact table, not as bars beside them.
                balance_labels = {
                    finance_fields[field][0]
                    for field in ("operating_balance_czk_nominal", "budget_balance_czk_nominal")
                    if field in finance_fields
                }
                flow_rows = [row for row in bar_rows if row[0] not in balance_labels]
                balance_rows = [row for row in bar_rows if row[0] in balance_labels]
                balance_text = ""
                if balance_rows:
                    balance_text = (
                        "<p>"
                        + "; ".join(
                            f"{html.escape(label)}: {_money_cs(value, signed=True)}"
                            for label, value, *_ in balance_rows
                        )
                        + ". Saldo je rozdíl příjmů a výdajů, proto není v grafu vedle nich.</p>"
                    )
                figure = ""
                if flow_rows:
                    figure = (
                        _value_bars(
                        "Hrubé příjmy a výdaje "
                        f"v roce {latest_year} v běžných cenách (Kč).",
                            "Kč",
                            flow_rows,
                        )
                    )
                body.append(
                    _section(
                        f"Z čeho se skládal rozpočet v roce {latest_year}?",
                        figure
                        + balance_text
                        + table_html(
                            f"Vybrané rozpočtové ukazatele ({latest_year})",
                            [("Ukazatel", "text"), ("Hodnota (Kč)", "num"), ("Stav", "text")],
                            [
                                [label, _format_cell(value, 0), _status_label(status)]
                                for label, value, _, _, status, _ in bar_rows
                            ],
                        )
                        + _evidence_note(structure_ids),
                    )
                )
    else:
        body.append(
            _unavailable_note(
                "Podrobná roční finanční řada není v ověřeném běhu k dispozici; "
                "zobrazujeme pouze dostupné souhrnné ukazatele."
            )
        )
    body.append(build_functional_expenditure_section(context, slug))
    # peer comparison
    peer = h.get("peer_comparison") or {}
    if peer.get("available"):
        benchmarks = peer.get("benchmarks") or []
        peer_rows = []
        peer_ids = []
        bar_rows = []
        for item in benchmarks:
            if not isinstance(item, dict):
                continue
            if item.get("usable") is False:
                continue
            focus = _number(item.get("focus_value"))
            median = _number(item.get("peer_median"))
            if focus is None and median is None:
                continue
            peer_rows.append(
                [
                    item.get("label_cs") or item.get("metric"),
                    _format_cell(focus, 1),
                    _format_cell(median, 1),
                    unit_cs(item.get("unit")),
                    str(item.get("peer_count_observed", "—"))
                    + "/"
                    + str(item.get("peer_count_eligible", "—")),
                    str(item.get("year") or latest_year),
                ]
            )
            if item.get("evidence_id"):
                peer_ids.append(item["evidence_id"])
                if median is not None:
                    context.add_claim(
                        slug,
                        "Srovnání s podobně velkými obcemi",
                        f"Medián podobně velkých obcí: {item.get('label_cs') or item.get('metric')}",
                        evidence_ids=[item.get("evidence_id")],
                        value=median,
                        unit=unit_cs(item.get("unit")),
                        status=item.get("peer_median_status"),
                    )
                if focus is not None:
                    context.defer_claim(
                        slug,
                        "Srovnání s podobně velkými obcemi",
                        f"Obec: {item.get('label_cs') or item.get('metric')}",
                        evidence_ids=[item.get("evidence_id")],
                        value=focus,
                        unit=unit_cs(item.get("unit")),
                        status=item.get("focus_status") or "observed",
                        kind="derived_scenario_linkage",
                        source_reference=f"composition:finance:peer_comparison:{item.get('metric')}",
                        numeric_check=False,
                    )
            if focus is not None and median is not None:
                bar_rows.append(
                    (
                        item.get("label_cs") or item.get("metric"),
                        focus,
                        None,
                        None,
                        "validated",
                        "obec",
                    )
                )
        if peer_rows:
            method_cs = PEER_METHOD_CS.get(
                str(peer.get("method") or ""), "ověřené pravidlo výběru vrstevníků"
            )
            cohort_cs = PEER_COHORT_CS.get(
                str(peer.get("primary_cohort") or ""), "kohorta podle ověřeného pravidla"
            )
            selection_cs = {
                "ok": "výběr vrstevníků je v pořádku",
                "limited": "výběr vrstevníků je omezený",
            }.get(
                str(peer.get("selection_status") or ""),
                "stav výběru vrstevníků je uveden v metodice",
            )
            note = (
                f"Pravidlo výběru podobně velkých obcí: {method_cs}; {cohort_cs}; {selection_cs}. "
                "Srovnání je popisné, nikoli kauzální."
            )
            finance_params = context.upstream_object("finance", "parameters.json") or {}
            peer_detail = finance_params.get("peer_comparison") or {}
            band = peer_detail.get("population_band") or []
            focus_population = _number(peer_detail.get("focus_population"))
            reference_date = str(peer_detail.get("focus_reference_date") or "").strip()
            cohort_name = str(peer.get("primary_cohort") or "fixed")
            peer_names = _unique_peer_names(
                context.upstream_rows("finance", "peer_members.csv"),
                cohort_key="cohort", cohort_value=cohort_name,
            )
            eligible_values = [
                _number(item.get("peer_count_eligible")) for item in benchmarks
                if isinstance(item, dict) and item.get("usable") is not False
            ]
            eligible_values = [value for value in eligible_values if value is not None]
            peer_count = int(max(eligible_values)) if eligible_values else (len(peer_names) or None)
            peer_context_bits = []
            if len(band) == 2:
                low, high = _number(band[0]), _number(band[1])
                if low is not None and high is not None:
                    peer_context_bits.append(
                        "Podobně velké obce jsou obce v Česku s počtem obyvatel mezi "
                        f"<strong>{cz_number(low, 0)} a {cz_number(high, 0)} obyvateli</strong>"
                        + (f" k {html.escape(reference_date)}" if reference_date else "")
                        + (
                            peer_band_rule_text(
                                peer_detail,
                                adaptive_text=", tedy 50–150 % výchozí hodnoty pro obec "
                                f"({cz_number(focus_population, 0)} osob)",
                            )
                            if focus_population is not None
                            else peer_band_rule_text(peer_detail)
                        )
                        + ". "
                    )
                    _peer_claim(context, slug, "Dolní hranice pásma vrstevníků", int(low), "osob",
                                "upstream:finance:peer_comparison:population_band:lower")
                    _peer_claim(context, slug, "Horní hranice pásma vrstevníků", int(high), "osob",
                                "upstream:finance:peer_comparison:population_band:upper")
            if focus_population is not None:
                _peer_claim(context, slug, "Výchozí populace obce pro pásmo vrstevníků",
                            focus_population, "osob",
                            "upstream:finance:peer_comparison:focus_population")
            if peer_count is not None:
                peer_context_bits.append(
                    f"Jde o <strong>{int(peer_count)} obcí</strong>; jejich složení je pevně dané "
                    "po celé srovnávané období, takže se v čase nemění. "
                )
                _peer_claim(context, slug, "Počet vrstevníků v pevné kohortě", int(peer_count), "obcí",
                            "composition:manifest.finance.peer_comparison:peer_count_eligible")
            peer_context_bits.append(
                f"{html.escape(context.town)} není součástí srovnávací skupiny. Nejde jen o sousední nebo "
                "okresní obce a nejde o kauzální kontrolní skupinu – srovnání je popisný kontext. "
                '<a class="term" href="zdroje-metodika-a-omezeni.html#pojem-vrstevnici">'
                "Co znamenají podobně velké obce?</a>"
            )
            peer_context_html = (
                '<p class="peer-context">' + "".join(peer_context_bits) + "</p>"
                + _peer_list_details("Seznam podobně velkých obcí pro finance", peer_names)
            )
            peer_chart_rows = []
            for item in benchmarks[:4]:
                if not isinstance(item, dict):
                    continue
                focus = _number(item.get("focus_value"))
                median = _number(item.get("peer_median"))
                label = str(item.get("label_cs") or item.get("metric") or "")
                # Both rows are always added so that each pair keeps its own axis and colours.
                peer_chart_rows.append((f"{label} – obec", focus, None, None, "limited", ""))
                peer_chart_rows.append((f"{label} – medián", median, None, None, "limited", ""))
            chart_html = (
                _value_bars(
                "Srovnání obce s mediánem "
                "podobně velkých obcí u vybraných ukazatelů. Každá dvojice má vlastní měřítko; jednotky jsou v tabulce.",
                    "jednotky podle tabulky",
                    peer_chart_rows,
                    kinds={index: "context" for index in range(1, len(peer_chart_rows), 2)},
                    legend=(("main", context.town), ("context", "medián podobně velkých obcí")),
                    own_scale=2,
                )
                if peer_chart_rows
                else ""
            )
            body.append(
                _section(
                    "Srovnání s podobně velkými obcemi",
                    peer_context_html
                    + chart_html
                    + table_html(
                        "Vybrané ukazatele a medián podobně velkých obcí",
                        [
                            ("Ukazatel", "text"),
                            ("Obec", "num"),
                            ("Medián podobně velkých obcí", "num"),
                            ("Jednotka", "text"),
                            ("Pozorovaní / způsobilí", "text"),
                            ("Rok", "num"),
                        ],
                        peer_rows,
                    )
                    + _evidence_note(peer_ids)
                    + _caveat_box(
                        html.escape(note)
                        + " Hodnoty jsou popisným kontextem v odpovídajících roce a jednotkách; "
                        "nejde o kauzální kontrolní skupinu."
                    ),
                )
            )
    elif peer:
        body.append(
            _unavailable_note(
                "Srovnání s podobně velkými obcemi není v tomto ověřeném běhu dostupné nebo není použitelné."
            )
        )
    price = h.get("price_index") or {}
    if price:
        body.append(
            _method_note(
                f"Cenový index pro reálné hodnoty: {_price_index_cs(price.get('name'))}; "
                "základní rok "
                f"{price.get('base_year')}. Reálné a nominální hodnoty nejsou zaměňovány."
            )
        )
    return {
        "slug": slug,
        "title": title,
        "body": "".join(body),
        "summary": "Historické rozpočty, dluh, kapitálové výdaje a popisné srovnání s podobně velkými obcemi.",
    }


def build_rud_page(context: PublicationContext):
    slug, title = DOMAIN_PAGES["rud"]
    h = context.highlights.get("rud") or {}
    latest = h.get("latest_period") or {}
    body = [
        f"<h1>{html.escape(title)}</h1>",
        '<p class="lead">Zákonný podíl obce na sdílených daních, jeho ověření a podmíněná '
        "návaznost na demografické scénáře.</p>",
        _scope_box(context, "rud"),
        f"<p>Právní rámec: {html.escape(str(h.get('legal_framework') or 'neuveden'))}.</p>",
    ]
    period_rows = []
    if latest:
        gate_share = h.get("metric_status", {}).get("recomputed_share_main_pct") or {}
        gate_pub = h.get("metric_status", {}).get("published_share_main_pct") or {}
        share = _number(latest.get("recomputed_share_main_pct"))
        published = _number(latest.get("published_share_main_pct"))
        if share is not None and gate_share.get("usable") is not False:
            context.add_claim(
                slug,
                "Aktuální období",
                "Přepočtený hlavní zákonný podíl",
                evidence_ids=[],
                value=share,
                unit="%",
                status="validated",
                source_reference="manifest:rud.latest_period",
            )
        if published is not None and gate_pub.get("usable") is not False:
            context.add_claim(
                slug,
                "Aktuální období",
                "Zveřejněný hlavní podíl",
                evidence_ids=[],
                value=published,
                unit="%",
                status="validated",
                source_reference="manifest:rud.latest_period",
            )
        body.append(
            _kpis(
                context,
                slug,
                "rud",
                [
                    ("latest_period", "Aktuální období", "", 0),
                ],
            )
            if False
            else ""
        )
        period_rows.append(
            [
                str(latest.get("allocation_year") or "—"),
                str(latest.get("decree_number") or "—"),
                _format_cell(share, 6),
                _format_cell(published, 6),
                _format_cell(latest.get("modelled_total_shared_tax_revenue_czk"), 0)
                if latest.get("modelled_total_shared_tax_revenue_status")
                not in {"unavailable", "rejected"}
                else "—",
            ]
        )
    period_details = (
        '<details class="verification-details"><summary>Technické údaje posledního období</summary>'
        f'<p class="ids">Identifikátor období: <code>{html.escape(str(latest.get("period_id") or "—"))}</code></p>'
        "</details>"
        if latest
        else ""
    )
    body.append(
        table_html(
            "Poslední ověřené období RUD",
            [
                ("Rok", "num"),
                ("Vyhláška", "text"),
                ("Přepočtený podíl (%)", "num"),
                ("Zveřejněný podíl (%)", "num"),
                ("Modelový výnos (Kč)", "num"),
            ],
            period_rows,
        )
        + period_details
        + _method_note(
            "Zákonný podíl je vypočten z ověřených vstupů a porovnán se zveřejněným podílem. "
            "Modelový výnos je podmíněný výpočet podle zákonných sazeb a národních výnosů, "
            "nikoli právní nárok ani závazný rozpočtový výpočet. Podíl je uveden v procentech "
            "(0,0655 % odpovídá podílu 0,000655)."
        )
    )
    fields = {
        "recomputed_share_main_pct": ("Přepočtený hlavní podíl (%)", "%", 6),
        "published_share_main_pct": ("Zveřejněný hlavní podíl (%)", "%", 6),
        "share_main_difference_pct_points": ("Rozdíl podílu (proc. bod)", "pp", 8),
        "modelled_main_shared_tax_revenue_czk": ("Modelový hlavní výnos (Kč)", "CZK", 0),
        "observed_shared_tax_revenue_czk": ("Skutečný sdílený daňový příjem (Kč)", "CZK", 0),
    }
    rud_findings = [f for f in context.findings_for("rud", usable=True) if f.get("field") in fields]
    if rud_findings:
        rows = []
        ids = []
        for finding in sorted(rud_findings, key=lambda x: (str(x.get("year")), str(x.get("id")))):
            label, unit, digits = fields[finding["field"]]
            value = _number(finding.get("value"))
            rows.append(
                [
                    str(finding.get("year") or "—"),
                    label,
                    cz_number(value, digits) if value is not None else "—",
                    unit,
                    _status_label(finding.get("status"), finding.get("consumption_status")),
                ]
            )
            ids.append(finding.get("id"))
            if value is not None:
                context.add_claim(
                    slug,
                    "Podklady RUD",
                    f"{label} ({finding.get('year')})",
                    evidence_ids=[finding.get("id")],
                    value=value,
                    unit=unit,
                    status=finding.get("consumption_status"),
                )
        body.append(
            _section(
                "Výsledky podle období a roku",
                table_html(
                    "Ověřené hodnoty RUD",
                    [
                        ("Rok", "num"),
                        ("Ukazatel", "text"),
                        ("Hodnota", "num"),
                        ("Jednotka", "text"),
                        ("Stav", "text"),
                    ],
                    rows,
                )
                + _evidence_note(ids),
            )
        )
    observed = h.get("observed_annual_statuses") or {}
    if observed:
        body.append(
            table_html(
                "Stav ročních pozorovaných daňových příjmů",
                [
                    ("Rok", "text"),
                    ("Skutečný sdílený příjem", "text"),
                    ("Skutečný celkový daňový příjem", "text"),
                ],
                [
                    [
                        year,
                        status_cs(info.get("observed_shared_tax_revenue_status"))
                        if info.get("observed_shared_tax_revenue_status")
                        else "—",
                        status_cs(info.get("observed_total_tax_revenue_status"))
                        if info.get("observed_total_tax_revenue_status")
                        else "—",
                    ]
                    for year, info in sorted(observed.items())
                    if isinstance(info, dict)
                ],
            )
            + _method_note(
                "Skutečné roční příjmy a modelové dílčí období jsou oddělené pojmy; "
                "neúplný kalendářní rok není vydáván za konečné pozorování."
            )
        )
    body.append(
        _caveat_box(
            "Dodatečné příjmy RUD nejsou čistým přínosem pro rozpočet obce: nezahrnují "
            "ostatní příjmy, výdaje, úroky ani budoucí legislativní změny."
        )
    )
    return {
        "slug": slug,
        "title": title,
        "body": "".join(body),
        "summary": "Zákonné podíly RUD, ověření proti zveřejněným podílům a jejich limity.",
    }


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


def _domain_evidence_series(context, domain, fields, *, kind=None):
    """Build year -> field -> usable finding map from composition evidence only."""
    series = defaultdict(dict)
    years = set()
    evidence = []
    for field in fields:
        for finding in context.findings_for(domain, field=field, kind=kind, usable=True):
            year = _number(finding.get("year"))
            if year is None:
                continue
            y = int(year)
            years.add(y)
            series[field][y] = finding
            evidence.append(finding.get("id"))
    return sorted(years), series, sorted({item for item in evidence if item})


HOUSING_METRIC_LABELS_CS = {
    "completed_dwellings": "Dokončené byty",
    "dwellings_per_1000": "Dokončené byty na 1 000 obyvatel",
    "dwellings_per_1000_census": "Byty na 1 000 obyvatel (Census 2021)",
    "migration_per_1000": "Migrační saldo na 1 000 obyvatel",
    "population_change": "Změna počtu obyvatel",
    "population_growth_pct": "Růst počtu obyvatel (%)",
    "dwellings_total": "Byty celkem (Census 2021)",
    "dwellings_occupied": "Obydlené byty (Census 2021)",
    "dwellings_unoccupied": "Neobydlené byty (Census 2021)",
    "households_total": "Domácnosti celkem (Census 2021)",
    "mean_household_size": "Průměrná velikost domácnosti",
    "mean_house_age_years": "Průměrné stáří domu (roky)",
    "households_per_occupied_dwelling": "Domácnosti na obydlený byt",
    "dwelling_central_heating_share_pct": "Podíl bytů s ústředním vytápěním",
    "dwelling_natural_gas_energy_share_pct": "Podíl bytů vytápěných zemním plynem",
    "dwelling_public_gas_share_pct": "Podíl bytů napojených na veřejný plyn",
    "dwelling_public_water_share_pct": "Podíl bytů napojených na veřejný vodovod",
    "dwelling_owner_house_share_pct": "Podíl bytů ve vlastním domě",
    "dwelling_personal_ownership_share_pct": "Podíl bytů v osobním vlastnictví",
    "dwelling_rental_share_pct": "Podíl nájemních bytů",
    "household_one_complete_family_no_dependent_children_share_pct": "Podíl domácností tvořených jednou úplnou rodinou bez závislých dětí",
    "age_pre_1919_share_pct": "Podíl obydlených domů postavených do roku 1919",
    "age_1920_1945_share_pct": "Podíl obydlených domů z let 1920–1945",
    "age_1946_1970_share_pct": "Podíl obydlených domů z let 1946–1970",
    "age_1971_1980_share_pct": "Podíl obydlených domů z let 1971–1980",
    "age_1981_1990_share_pct": "Podíl obydlených domů z let 1981–1990",
    "age_1991_2000_share_pct": "Podíl obydlených domů z let 1991–2000",
    "age_2001_2010_share_pct": "Podíl obydlených domů z let 2001–2010",
    "age_2011_2015_share_pct": "Podíl obydlených domů z let 2011–2015",
    "age_2016_plus_share_pct": "Podíl obydlených domů z let 2016 a později",
}

PEER_METHOD_CS = {
    "adaptive_size_band": "adaptivní velikostní pásmo kolem výchozí populace obce",
    "explicit": "výslovně zadaný seznam podobně velkých obcí",
    "none": "bez srovnání s podobně velkými obcemi",
}
PEER_COHORT_CS = {
    "fixed": "pevně zvolená skupina podobně velkých obcí",
    "adaptive": "adaptivní kohorta podle velikosti",
}


def _housing_annual_tables(context, slug, dataset, series, fields):
    """Complete exact table of the housing explorer plus a claim for every value."""
    for field in dataset["indicators"]:
        label, unit, _digits = fields[field]
        for year in dataset["years"]:
            finding = series.get(field, {}).get(year) or {}
            value = _number(finding.get("value"))
            if value is None:
                continue
            context.defer_claim(
                slug,
                "Roční dokončené byty",
                f"{label} ({year})",
                evidence_ids=[finding.get("id")] if finding.get("id") else [],
                value=value,
                unit=unit,
                status=finding.get("consumption_status") or finding.get("status") or "observed",
                kind="finding_value" if finding.get("id") else "derived_scenario_linkage",
                source_reference=("" if finding.get("id") else f"upstream:housing:{field}:{year}"),
            )
    return _dataset_exact_tables(
        dataset,
        [("Roční dokončené byty a vybrané ukazatele", list(fields))],
        "Zobrazit přesné hodnoty",
    )


def build_housing_page(context: PublicationContext):
    slug, title = DOMAIN_PAGES["housing"]
    h = context.highlights.get("housing") or {}
    body = [
        f"<h1>{html.escape(title)}</h1>",
        '<p class="lead">Historická bytová výstavba, sčítání 2021, stáří domovního fondu '
        "a popisné srovnání s podobně velkými obcemi.</p>",
        _scope_box(context, "housing"),
    ]
    body.append(
        _kpis(
            context,
            slug,
            "housing",
            [
                ("census_2021_dwellings_total", "Byty celkem (Census 2021)", "bytů", 0),
                ("census_2021_dwellings_occupied", "Obydlené byty (Census 2021)", "bytů", 0),
                ("census_2021_dwellings_unoccupied", "Neobydlené byty (Census 2021)", "bytů", 0),
                (
                    "latest_annual_completed_dwellings",
                    f"Dokončené byty ({h.get('latest_annual_construction_year')})",
                    "bytů",
                    0,
                ),
            ],
        )
    )
    body.append(
        _caveat_box(
            "Census 2021 (26. 3. 2021) zachycuje stavy bytů a domů k datu sčítání; roční "
            "dokončené byty jsou toky podle metodiky MOS/BVZ. Statisticky neobydlené byty "
            "nejsou automaticky volné ani dostupné. Rok 2025 nese metodický zlom a není "
            "slučován do srovnatelného období."
        )
    )
    if "housing-demand" in context.domains:
        hd = context.highlights.get("housing-demand") or {}
        observed = hd.get("baseline_observed") or {}
        observed_status = hd.get("baseline_observed_status") or {}
        household_rows = []
        household_ids = []
        for key, label, unit, digits in (
            ("households_total", "Domácnosti celkem (Census 2021)", "domácností", 0),
            ("households_single_person", "Jednočlenné domácnosti", "domácností", 0),
            ("mean_household_size", "Průměrná velikost domácnosti", "členů/domácnost", 2),
            ("residents_in_dwellings", "Osoby žijící v bytech", "osob", 0),
        ):
            entry = observed_status.get(key) or {}
            value = _number(observed.get(key))
            if entry.get("usable") is False or value is None:
                continue
            household_rows.append(
                [
                    label,
                    cz_number(value, digits),
                    unit,
                    status_cs(entry.get("status") or "observed"),
                ]
            )
            if entry.get("evidence_id"):
                household_ids.append(entry["evidence_id"])
                context.add_claim(
                    slug,
                    "Domácnosti a bydlení (Census 2021)",
                    label,
                    evidence_ids=[entry["evidence_id"]],
                    value=value,
                    unit=unit,
                    status=entry.get("consumption_status") or "observed",
                )
        if household_rows:
            body.append(
                _section(
                    "Domácnosti a obydlené byty (Census 2021)",
                    table_html(
                        "Domácnosti, byty a osoby při sčítání 2021",
                        [
                            ("Ukazatel", "text"),
                            ("Hodnota", "num"),
                            ("Jednotka", "text"),
                            ("Stav", "text"),
                        ],
                        household_rows,
                    )
                    + _evidence_note(household_ids)
                    + _caveat_box(
                        "Domácnosti nejsou byty a osoby nejsou domácnosti; údaje jsou "
                        "z Census 2021 k 26. 3. 2021, nikoli roční stav k 31. 12."
                    ),
                )
            )
    census_section = build_census_composition_section(context, slug)
    if census_section:
        body.append(census_section)
    # Construction time series from composition evidence
    fields = {
        "completed_dwellings": ("Dokončené byty", "bytů", 0),
        "dwellings_per_1000": ("Dokončené byty na 1 000 obyvatel", "bytů/1 000", 2),
        "population": ("Počet obyvatel k 31. 12.", "osob", 0),
        "population_change": ("Změna počtu obyvatel", "osob", 0),
        "migration_per_1000": ("Migrační saldo na 1 000 obyvatel", "osob/1 000", 2),
    }
    years, series, evidence = _domain_evidence_series(
        context, "housing", list(fields), kind="observed_annual"
    )
    # some derived annual fields have kind derived_indicator; merge them
    for field in ("dwellings_per_1000", "population_change", "migration_per_1000"):
        if not series.get(field):
            for finding in context.findings_for(
                "housing", field=field, kind="derived_indicator", usable=True
            ):
                year = _number(finding.get("year"))
                if year is None:
                    continue
                y = int(year)
                # prefer municipal annual series by ID prefix
                if "HOUSING-ANNUAL-" in str(finding.get("id")):
                    series[field][y] = finding
                    evidence.append(finding.get("id"))
                    if y not in years:
                        years.append(y)
    years = sorted(set(years))
    if years:
        indicators = {}
        for field, (label, unit, digits) in fields.items():
            vals = [_number(series.get(field, {}).get(year, {}).get("value")) for year in years]
            if any(v is not None for v in vals):
                indicators[field] = {
                    "label": label,
                    "zero": field == "population_change" or field == "migration_per_1000",
                    "variants": {
                        "abs": _variant({context.code: vals}, {}, years, unit, digits, groups=False)
                    },
                }
        if indicators:
            dataset = {
                "years": years,
                "entities": {context.code: context.town},
                "featured": [context.code],
                "highlight": context.code,
                "dims": [{"id": "unit", "label": "Jednotka", "options": [["abs", "Hodnota"]]}],
                "groups": {},
                "source": "Ověřené roční bytové a demografické výstupy",
                "indicators": indicators,
            }
            context.page_datasets.setdefault(slug, {})["bydleni"] = dataset
            body.append(
                _section(
                    "Bytová výstavba v čase",
                    _explorer_block(
                        context,
                        slug,
                        "bydleni",
                        dataset,
                        "Dokončené byty a doprovodné ukazatele",
                        "Obec",
                        evidence_ids=evidence,
                        source_reference="composition:housing observed annual findings",
                    )
                    + _housing_annual_tables(context, slug, dataset, series, fields)
                    + _evidence_note(evidence),
                )
            )
    else:
        body.append(
            _unavailable_note(
                "Roční bytová řada není v ověřeném běhu k dispozici; "
                "zobrazujeme dostupné souhrnné údaje."
            )
        )
    # Building age distribution from composition evidence
    age_fields = {
        "age_pre_1919_share_pct": "1919 a dříve",
        "age_1920_1945_share_pct": "1920–1945",
        "age_1946_1970_share_pct": "1946–1970",
        "age_1971_1980_share_pct": "1971–1980",
        "age_1981_1990_share_pct": "1981–1990",
        "age_1991_2000_share_pct": "1991–2000",
        "age_2001_2010_share_pct": "2001–2010",
        "age_2011_2015_share_pct": "2011–2015",
        "age_2016_plus_share_pct": "2016 a později",
    }
    age_rows = []
    age_evidence = []
    for field, label in age_fields.items():
        finding = context.first_finding("housing", field=field, kind="derived_indicator")
        if not finding:
            continue
        value = _number(finding.get("value"))
        if value is None:
            continue
        age_rows.append((label, value, None, None, finding.get("status"), ""))
        age_evidence.append(finding.get("id"))
        context.add_claim(
            slug,
            "Stáří domovního fondu",
            f"Podíl obydlených domů – období výstavby nebo rekonstrukce {label}",
            evidence_ids=[finding.get("id")],
            value=value,
            unit="%",
            status=finding.get("consumption_status"),
        )
    if age_rows:
        body.append(
            _section(
                "Stáří domovního fondu (Census 2021)",
                _value_bars(
                "Podíl obydlených domů podle období "
                "výstavby nebo rekonstrukce (%), Census 2021.",
                    "%",
                    age_rows,
                )
                + table_html(
                    "Podíl obydlených domů podle období výstavby nebo rekonstrukce (Census 2021, %)",
                    [("Období", "text"), ("Podíl (%)", "num"), ("Stav", "text")],
                    [
                        [label, cz_number(value, 1), status_cs(status or "derived")]
                        for label, value, _, _, status, _ in age_rows
                    ],
                )
                + _evidence_note(age_evidence)
                + _caveat_box(
                    "Stáří domu je kontextový údaj ze sčítání; technický stav ani životnost "
                    "z něj nelze odvozovat."
                ),
            )
        )
    # peer comparison evidence
    peer = [
        finding
        for finding in context.findings_for("housing", kind="peer_comparison", usable=True)
        if finding.get("value") is not None
    ]
    if peer:
        # Use the fixed cohort at the latest year, one row per metric (no duplicate cohorts).
        latest_peer_year = max((str(item.get("year")) for item in peer), default="")
        latest_items = [
            item for item in peer
            if str(item.get("year")) == latest_peer_year
            and "-fixed-" in str(item.get("id") or "")
        ]
        if not latest_items:
            latest_items = [item for item in peer if str(item.get("year")) == latest_peer_year]
        by_field = {}
        for item in latest_items:
            field = str(item.get("field") or item.get("metric") or item.get("id"))
            by_field.setdefault(field, item)
        selected_peer = list(by_field.values())
        peer_rows = []
        peer_ids = []
        for item in selected_peer:
            value = _number(item.get("value"))
            median = _number(item.get("peer_median"))
            p25 = _number(item.get("peer_p25"))
            p75 = _number(item.get("peer_p75"))
            if value is None and median is None:
                continue
            raw_label = item.get("metric") or item.get("field") or item.get("id")
            label = HOUSING_METRIC_LABELS_CS.get(str(raw_label), "ukazatel bydlení podle evidence")
            unit_label = unit_cs(item.get("unit"))
            eligible = item.get("peer_count_observed")
            total = item.get("peer_count_eligible")
            peer_rows.append(
                [
                    str(label),
                    cz_number(value, 2) if value is not None else "—",
                    cz_number(median, 2) if median is not None else "—",
                    (
                        f"{cz_number(p25, 2)}–{cz_number(p75, 2)}"
                        if p25 is not None and p75 is not None
                        else "—"
                    ),
                    f"{eligible if eligible is not None else '—'}/{total if total is not None else '—'}",
                    str(item.get("year") or "—"),
                ]
            )
            peer_ids.append(item.get("id"))
            if value is not None:
                context.add_claim(
                    slug,
                    "Srovnání s podobně velkými obcemi",
                    f"Ukazatel bydlení: {label}",
                    evidence_ids=[item.get("id")],
                    value=value,
                    unit=unit_label,
                    status=item.get("consumption_status"),
                )
            for field_key, field_label, number in (
                ("peer_median", "Medián podobně velkých obcí", median),
                ("peer_p25", "Dolní kvartil podobně velkých obcí", p25),
                ("peer_p75", "Horní kvartil podobně velkých obcí", p75),
            ):
                if number is None:
                    continue
                context.defer_claim(
                    slug,
                    "Srovnání s podobně velkými obcemi",
                    f"{field_label}: {label} ({item.get('year') or '—'})",
                    evidence_ids=[item.get("id")] if item.get("id") else [],
                    value=number,
                    unit=unit_label,
                    status="validated",
                    kind="derived_scenario_linkage",
                    source_reference=f"housing:peer_comparison:{item.get('id')}:{field_key}",
                    numeric_check=False,
                )
        housing_params = context.upstream_object("housing", "parameters.json") or {}
        housing_validation = context.upstream_object("housing", "validation.json") or {}
        annual_peer_selection = housing_validation.get("peer_selection") or {}
        census_peer_selection = (
            housing_validation.get("census_peer_selection")
            or housing_params.get("census_peer_selection")
            or {}
        )
        annual_band = annual_peer_selection.get("population_band") or []
        annual_focus = _number(annual_peer_selection.get("focus_population"))
        census_band = census_peer_selection.get("band") or []
        census_date = str(census_peer_selection.get("population_reference_date") or "").strip()
        annual_names = _unique_peer_names(
            context.upstream_rows("housing", "peer_membership.csv"),
            cohort_key="cohort", cohort_value="fixed",
        )
        census_names = _unique_peer_names(
            context.upstream_rows("housing", "census_peer_membership.csv")
        )
        annual_codes = housing_params.get("selected_peer_codes") or []
        census_codes = (housing_params.get("census_peer_selection") or {}).get("peer_codes") or []
        annual_count = len(annual_names) or len(annual_codes) or None
        census_count = len(census_names) or len(census_codes) or None
        context_bits = []
        if len(annual_band) == 2 and annual_count:
            low, high = _number(annual_band[0]), _number(annual_band[1])
            if low is not None and high is not None:
                context_bits.append(
                    "Pro roční výstavbu a doprovodné ukazatele se obec srovnává s pevnou "
                    f"skupinou <strong>{int(annual_count)} podobně velkých obcí</strong> v Česku "
                    f"s výchozí populací mezi {cz_number(low, 0)} a {cz_number(high, 0)} obyvateli"
                    + (
                        peer_band_rule_text(
                            annual_peer_selection, housing_params.get("peer_option"),
                            adaptive_text=f" (50–150 % výchozí hodnoty {cz_number(annual_focus, 0)} pro obec)",
                        )
                        if annual_focus is not None
                        else peer_band_rule_text(annual_peer_selection, housing_params.get("peer_option"))
                    )
                    + ". "
                )
                _peer_claim(context, slug, "Dolní hranice pásma ročních podobně velkých obcí", int(low), "osob",
                            "upstream:housing:peer_selection:population_band:lower")
                _peer_claim(context, slug, "Horní hranice pásma ročních podobně velkých obcí", int(high), "osob",
                            "upstream:housing:peer_selection:population_band:upper")
                if annual_focus is not None:
                    _peer_claim(context, slug, "Výchozí populace pro roční pásmo podobně velkých obcí",
                                annual_focus, "osob",
                                "upstream:housing:peer_selection:focus_population")
                _peer_claim(context, slug, "Počet ročních podobně velkých obcí", int(annual_count), "obcí",
                            "upstream:housing:peer_membership.csv")
        if len(census_band) == 2 and census_count:
            low, high = _number(census_band[0]), _number(census_band[1])
            if low is not None and high is not None:
                context_bits.append(
                    "Pro ukazatele ze sčítání 2021 se používá skupina "
                    f"<strong>{int(census_count)} podobně velkých obcí</strong> s počtem obyvatel"
                    + (f" k {html.escape(census_date)}" if census_date else "")
                    + f" mezi {cz_number(low, 0)} a {cz_number(high, 0)} obyvateli"
                    + peer_band_rule_text(
                        census_peer_selection,
                        adaptive_text=" (50–150 % počtu obyvatel obce při sčítání 2021)",
                    )
                    + ". "
                )
                _peer_claim(context, slug, "Dolní hranice pásma sčítacích podobně velkých obcí", int(low), "osob",
                            "upstream:housing:census_peer_selection:band:lower")
                _peer_claim(context, slug, "Horní hranice pásma sčítacích podobně velkých obcí", int(high), "osob",
                            "upstream:housing:census_peer_selection:band:upper")
                _peer_claim(context, slug, "Počet sčítacích podobně velkých obcí", int(census_count), "obcí",
                            "upstream:housing:census_peer_membership.csv")
        context_bits.append(
            f"{html.escape(context.town)} není součástí ani jedné srovnávací skupiny. Nejde jen o sousední "
            "obce ani o kauzální kontrolní skupinu – srovnání je popisný kontext. "
            '<a class="term" href="zdroje-metodika-a-omezeni.html#pojem-vrstevnici">'
            "Co znamenají podobně velké obce?</a>"
        )
        peer_context_html = (
            '<p class="peer-context">' + "".join(context_bits) + "</p>"
            + _peer_list_details("Seznam podobně velkých obcí pro roční výstavbu", annual_names)
            + _peer_list_details("Seznam podobně velkých obcí pro sčítání 2021", census_names)
        )
        if peer_rows:
            body.append(
                _section(
                    "Popisné srovnání s podobně velkými obcemi",
                    peer_context_html
                    + table_html(
                        "Vybrané ukazatele bydlení a medián podobně velkých obcí",
                        [
                            ("Ukazatel", "text"),
                            ("Obec", "num"),
                            ("Medián podobně velkých obcí", "num"),
                            ("Mezi 25. a 75. percentilem", "text"),
                            ("Podobně velkých obcí (pozorováno/způsobilí)", "text"),
                            ("Rok", "num"),
                        ],
                        peer_rows,
                    )
                    + _evidence_note(peer_ids)
                    + _caveat_box(
                        "Srovnání s podobně velkými obcemi je popisný kontext, nikoli kauzální kontrola; "
                        "rozdíly v definicích a metodických zlomech musí čtenář zohlednit."
                    ),
                    "podobne-velke-obce",
                )
            )
    breaks = h.get("housing_method_break_years") or h.get("territorial_break_years")
    if breaks:
        body.append(
            _method_note(
                "Metodické nebo územní zlomy bydlení: "
                + ", ".join(map(str, breaks))
                + "; tyto roky nejsou slučovány do plně srovnatelných období."
            )
        )
    return {
        "slug": slug,
        "title": title,
        "body": "".join(body),
        "summary": "Historická výstavba, Census 2021, stáří domovního fondu a popisné srovnání.",
    }


def census_household_dwelling_data(context):
    """Census 2021 household and dwelling blocks from admitted housing findings (#32)."""
    cached = getattr(context, "_census_composition_cache", None)
    if cached is not None:
        return cached
    findings = (
        context.findings_for("housing", kind="census_observation", usable=False)
        if "housing" in context.domains
        else []
    )
    data = census_composition_data(findings)
    context._census_composition_cache = data
    return data


def census_composition_csv_export(context):
    data = census_household_dwelling_data(context)
    if data["status"] != "available":
        return None
    return (list(CENSUS_CSV_FIELDS), census_csv_rows(data))


def _share_cs(value):
    """Share for reader text: whole percent from 10 %, one decimal below."""
    if value is None:
        return "—"
    return cz_number(value, 0 if value >= 9.95 else 1) + "\u00a0%"


def _census_bars_html(caption, rows, unit_word):
    """Bars for one complete census partition; values written as text."""
    return chart_components.amount_chart(
        caption,
        [
            (
                row["label"],
                row["value"],
                _share_cs(row["share"]),
                f"{cz_number(row['value'], 0)} {unit_word}",
                "unknown" if row.get("unknown") else "main",
            )
            for row in rows
        ],
    )


def _census_claims(context, slug, section, block, rows):
    unit = block["unit"]
    total = block["total"]
    context.add_claim(
        slug, section, f"{block['title']} – celkem",
        evidence_ids=total["ids"], value=total["value"], unit=unit, status=total["status"],
    )
    for row in rows:
        aggregate = len(row["ids"]) > 1
        context.add_claim(
            slug, section, f"{block['title']} – {row['label']}",
            evidence_ids=row["ids"], value=row["value"], unit=unit, status=row["status"],
            kind="census_aggregate" if aggregate else "finding_value",
            numeric_check=not aggregate,
        )
        if row.get("share") is not None:
            context.add_claim(
                slug, section, f"{block['title']} – {row['label']} (podíl)",
                evidence_ids=[*row["ids"], *total["ids"]], value=round(row["share"], 4),
                unit="%", status=row["status"], kind="census_share",
                source_reference=f"housing:census:{block['key']}:share",
                note="podíl z celku včetně kategorie nezjištěno",
                numeric_check=False,
            )


def _census_table(block, label_head, extra=None):
    columns = [(label_head, "text"), (f"Počet ({block['unit']})", "num"), ("Podíl (%)", "num")]
    rows = []
    for row in block["rows"]:
        rows.append([row["label"], cz_number(row["value"], 0), cz_number(row["share"], 1)])
    if extra:
        columns.append(extra[0])
        for target, row in zip(rows, block["rows"]):
            target.append(extra[1](row))
    rows.append(["Celkem", cz_number(block["total"]["value"], 0), cz_number(100, 1)]
                + ([extra[1](None)] if extra else []))
    return table_html(f"{block['title']} k 26. 3. 2021", columns, rows)


def _census_comparison_html(data):
    blocks = data["comparison_2011"]
    if not blocks:
        return ""
    parts = []
    for block in blocks:
        rows = []
        for entry in block["rows"]:
            rows.append(
                [
                    entry["label"],
                    cz_number(entry["old"]["value"], 0),
                    cz_number(entry["old"]["share"], 1),
                    cz_number(entry["new"]["value"], 0),
                    cz_number(entry["new"]["share"], 1),
                ]
            )
        old_total = block["old_total"]["value"]
        rows.append(
            [
                "Celkem",
                cz_number(old_total, 0) if old_total is not None else "—",
                cz_number(100, 1) if old_total is not None else "—",
                cz_number(block["new_total"]["value"], 0),
                cz_number(100, 1),
            ]
        )
        parts.append(
            table_html(
                f"{block['title']}: sčítání 2011 a 2021",
                [
                    ("Kategorie", "text"),
                    (f"2011 ({block['unit']})", "num"),
                    ("2011 podíl (%)", "num"),
                    (f"2021 ({block['unit']})", "num"),
                    ("2021 podíl (%)", "num"),
                ],
                rows,
            )
        )
        split = block.get("by_building_type") or []
        if split:
            order = ["all", "51", "4", "55"]
            names = {"all": "Všechny domy", "51": "Rodinné domy", "4": "Bytové domy", "55": "Ostatní budovy"}
            present = [code for code in order if any(code in entry["cells"] for entry in split)]
            parts.append(
                table_html(
                    f"{block['title']} podle druhu domu, sčítání 2011",
                    [("Kategorie", "text"), *[(f"{names[code]} (bytů)", "num") for code in present]],
                    [
                        [entry["label"], *[
                            cz_number(entry["cells"][code]["value"], 0) if code in entry["cells"] else "—"
                            for code in present
                        ]]
                        for entry in split
                    ],
                )
            )
        if block.get("new_missing"):
            parts.append(
                f'<p class="method-note">{block["title"]}: kategorie z roku 2021 bez obdoby '
                f"v roce 2011 ({html.escape(', '.join(label.lower() for label in block['new_missing']))}) "
                "v tabulce nejsou, proto ani řádky za rok 2021 nedávají dohromady celkový počet.</p>"
            )
        if not block["complete"]:
            missing = {
                "tenure": "byty s jiným nebo nezjištěným důvodem užívání",
                "rooms": "byty s nezjištěným počtem obytných místností",
            }.get(block["key"], "zbývající kategorie")
            parts.append(
                f'<p class="method-note">{block["title"]}: tabulka z roku 2011 neuvádí '
                f"{missing} zvlášť, proto součet řádků za rok 2011 nedává celkový počet "
                "obydlených bytů; podíly jsou ze všech obydlených bytů.</p>"
            )
    return _exact_values(
        '<p>Sčítání 2011 se od roku 2021 liší definicemi a podrobné tabulky z roku 2011 '
        "používají tehdejší hranice obce. Rozdíly proto mohou být skutečnou změnou "
        "(například převody družstevních bytů do osobního vlastnictví) i jen jiným "
        "způsobem sčítání; tato data je nerozliší. Změnu proto nevyčíslujeme.</p>"
        + "".join(parts),
        "Srovnání se sčítáním 2011 (jen orientační)",
    )


def build_census_composition_section(context, slug):
    data = census_household_dwelling_data(context)
    if data["status"] != "available":
        return ""
    blocks = data["blocks"]
    section = "Domácnosti a byty (sčítání 2021)"
    body = [
        "<p>Údaje pocházejí ze sčítání lidu, domů a bytů k <strong>26. 3. 2021</strong>. "
        "Domácnost a byt nejsou totéž: v jednom bytě může žít i více domácností a část "
        "bytů je neobydlená. Podíly počítáme vždy ze všech domácností, nebo ze všech "
        "obydlených bytů, včetně těch, u kterých údaj nebyl zjištěn.</p>"
    ]
    evidence = []
    households = blocks["households"]
    sizes = blocks["sizes"]
    if households["status"] == "available" or sizes["status"] == "available":
        body.append("<h3>Jaké domácnosti tu žijí?</h3>")
    if households["status"] == "available":
        ordered = sorted(households["rows"], key=lambda row: -row["value"])
        first, second = ordered[0], ordered[1]
        body.append(
            f"<p>Při sčítání tu bylo <strong>{cz_number(households['total']['value'], 0)} "
            f"domácností</strong>. Nejčastější skupinou byli {html.escape(first['label'].lower())} "
            f"({_share_cs(first['share'])}), následovaly {html.escape(second['label'].lower())} "
            f"({_share_cs(second['share'])}). Závislé děti jsou děti, které ještě nejsou "
            "ekonomicky samostatné (podle definice sčítání).</p>"
        )
        body.append(
            _census_bars_html(
                f"Domácnosti podle složení, 26. 3. 2021 (podíl ze všech "
                f"{cz_number(households['total']['value'], 0)} domácností)",
                households["rows"],
                "domácností",
            )
        )
        _census_claims(context, slug, section, households, households["rows"])
        evidence += households["total"]["ids"]
        for row in households["rows"]:
            evidence += row["ids"]
        body.append(
            _exact_values(
                _census_table(
                    households, "Skupina domácností",
                    (("Co zahrnuje", "text"), lambda row: row["explanation"] if row else ""),
                ),
                "Zobrazit přesné hodnoty o složení domácností",
            )
        )
    if sizes["status"] == "available":
        body.append(
            _census_bars_html(
                f"Domácnosti podle počtu členů, 26. 3. 2021 (podíl ze všech "
                f"{cz_number(sizes['total']['value'], 0)} domácností)",
                sizes["rows"],
                "domácností",
            )
        )
        _census_claims(context, slug, section, sizes, sizes["rows"])
        evidence += sizes["total"]["ids"]
        for row in sizes["rows"]:
            evidence += row["ids"]
            if row.get("persons"):
                evidence += row["persons"]["ids"]
                context.add_claim(
                    slug, section, f"Osoby v domácnostech – {row['label']}",
                    evidence_ids=row["persons"]["ids"], value=row["persons"]["value"],
                    unit="osob", status=row["persons"]["status"],
                )
        persons_total = sizes.get("persons_total")
        body.append(
            _exact_values(
                _census_table(
                    sizes, "Počet členů",
                    (
                        ("Osob v těchto domácnostech", "num"),
                        lambda row: (
                            cz_number(row["persons"]["value"], 0)
                            if row and row.get("persons")
                            else (cz_number(persons_total["value"], 0) if row is None and persons_total else "—")
                        ),
                    ),
                ),
                "Zobrazit přesné hodnoty o velikosti domácností",
            )
        )
        if persons_total:
            evidence += persons_total["ids"]
            context.add_claim(
                slug, section, "Osoby v domácnostech – celkem",
                evidence_ids=persons_total["ids"], value=persons_total["value"],
                unit="osob", status=persons_total["status"],
            )
    if data["hierarchy"]:
        hierarchy_rows = []
        for row in data["hierarchy"]:
            indent = "\u00a0\u00a0" * row["level"]
            hierarchy_rows.append(
                [
                    indent + row["label"],
                    cz_number(row["households"]["value"], 0),
                    cz_number(row["persons"]["value"], 0) if row["persons"] else "—",
                    cz_number(row["mean"]["value"], 2) if row["mean"] else "—",
                ]
            )
            for key, unit in (("households", "domácností"), ("persons", "osob"), ("mean", "osob na domácnost")):
                cell = row[key]
                if cell:
                    evidence += cell["ids"]
                    context.add_claim(
                        slug, section, f"Typ domácnosti: {row['label']} – {unit}",
                        evidence_ids=cell["ids"], value=cell["value"], unit=unit, status=cell["status"],
                    )
        children_codes = ("0", "1", "2", "00039999")
        children_rows = []
        for row in data.get("children_matrix") or []:
            line = ["\u00a0\u00a0" * max(0, row["level"] - 2) + row["label"]]
            for code in children_codes:
                cell = row["cells"].get(code)
                line.append(cz_number(cell["value"], 0) if cell else "—")
                if cell:
                    evidence += cell["ids"]
                    context.add_claim(
                        slug, section, f"Rodiny podle závislých dětí: {row['label']} ({code})",
                        evidence_ids=cell["ids"], value=cell["value"], unit="domácností", status=cell["status"],
                    )
            children_rows.append(line)
        body.append(
            _exact_values(
                table_html(
                    "Domácnosti podle typu v členění sčítání, 26. 3. 2021",
                    [
                        ("Typ domácnosti", "text"),
                        ("Domácností", "num"),
                        ("Osob", "num"),
                        ("Průměrně osob na domácnost", "num"),
                    ],
                    hierarchy_rows,
                )
                + '<p class="method-note">Řádky jsou vnořené: odsazený řádek je částí řádku nad '
                "ním, proto se jednotlivé řádky nesčítají. Pomlčka znamená, že sčítání "
                "údaj nezveřejnilo; nejde o nulu.</p>"
                + (
                    table_html(
                        "Domácnosti tvořené jednou rodinou podle počtu závislých dětí, 26. 3. 2021",
                        [
                            ("Rodina", "text"),
                            ("Bez závislých dětí", "num"),
                            ("1 dítě", "num"),
                            ("2 děti", "num"),
                            ("3 a více dětí", "num"),
                        ],
                        children_rows,
                    )
                    if children_rows
                    else ""
                ),
                "Zobrazit podrobné členění domácností podle sčítání",
            )
        )
    dwelling_blocks = [
        blocks[key] for key in ("building_type", "tenure", "floor", "rooms") if blocks[key]["status"] == "available"
    ]
    if dwelling_blocks:
        body.append("<h3>V jakých bytech bydlí?</h3>")
        tenure = blocks["tenure"]
        if tenure["status"] == "available":
            by_key = {row["key"]: row for row in tenure["rows"]}
            pieces = [
                f"{_share_cs(by_key[code]['share'])} {text}"
                for code, text in (("1", "ve vlastním domě"), ("2", "v osobním vlastnictví"), ("4", "nájemních"))
                if code in by_key
            ]
            if pieces:
                listed = pieces[0] if len(pieces) == 1 else ", ".join(pieces[:-1]) + " a " + pieces[-1]
                building = blocks["building_type"]
                where = ""
                if building["status"] == "available":
                    shares = {row["key"]: row["share"] for row in building["rows"]}
                    if "51" in shares and "4" in shares:
                        where = (
                            f" V rodinných domech je {_share_cs(shares['51'])} z nich, "
                            f"v bytových domech {_share_cs(shares['4'])}."
                        )
                body.append(
                    f"<p>Z <strong>{cz_number(tenure['total']['value'], 0)} obydlených bytů</strong> "
                    f"bylo {listed}. Třídění vychází z toho, na základě čeho domácnost v bytě bydlí "
                    "(vlastní dům, vlastní byt, družstvo, nájem), ne z toho, komu patří celá budova."
                    f"{where}</p>"
                )
        labels = {
            "building_type": ("Obydlené byty podle druhu domu", "Druh domu"),
            "tenure": ("Obydlené byty podle právního důvodu užívání", "Důvod užívání"),
            "floor": ("Obydlené byty podle plochy bytu", "Plocha bytu"),
            "rooms": ("Obydlené byty podle počtu obytných místností", "Počet obytných místností"),
        }
        for block in dwelling_blocks:
            caption, head = labels[block["key"]]
            body.append(
                _census_bars_html(
                    f"{caption}, 26. 3. 2021 (podíl ze všech "
                    f"{cz_number(block['total']['value'], 0)} obydlených bytů)",
                    block["rows"],
                    "bytů",
                )
            )
            _census_claims(context, slug, section, block, block["rows"])
            evidence += block["total"]["ids"]
            for row in block["rows"]:
                evidence += row["ids"]
            if block["key"] == "building_type":
                all_total = block.get("all_dwellings_total")
                table = _census_table(
                    block, head,
                    (
                        ("Všechny byty včetně neobydlených", "num"),
                        lambda row: (
                            cz_number(row["all_dwellings"]["value"], 0)
                            if row and row.get("all_dwellings")
                            else (cz_number(all_total["value"], 0) if row is None and all_total else "—")
                        ),
                    ),
                )
                for row in [*block["rows"], None]:
                    cell = all_total if row is None else row.get("all_dwellings")
                    if cell:
                        evidence += cell["ids"]
                        context.add_claim(
                            slug, section,
                            f"Všechny byty podle druhu domu – {'celkem' if row is None else row['label']}",
                            evidence_ids=cell["ids"], value=cell["value"], unit="bytů", status=cell["status"],
                        )
            else:
                table = _census_table(block, head)
            mean = block.get("mean")
            if mean:
                evidence += mean["ids"]
                context.add_claim(
                    slug, section, "Průměrný počet obytných místností na obydlený byt",
                    evidence_ids=mean["ids"], value=mean["value"],
                    unit="obytných místností na byt", status=mean["status"],
                )
                table += (
                    f'<p class="method-note">Průměrně {cz_number(mean["value"], 2)} obytné '
                    "místnosti na obydlený byt.</p>"
                )
            body.append(_exact_values(table, f"Zobrazit přesné hodnoty: {head.lower()}"))
    body.append(_census_comparison_html(data))
    for block in data["comparison_2011"]:
        for entry in block.get("by_building_type") or []:
            for building, cell in entry["cells"].items():
                evidence += cell["ids"]
                context.add_claim(
                    slug, section, f"Sčítání 2011: {block['title']} – {entry['label']} ({building})",
                    evidence_ids=cell["ids"], value=cell["value"], unit=block["unit"], status=cell["status"],
                )
        if block["old_total"]["ids"]:
            context.add_claim(
                slug, section, f"Sčítání 2011: {block['title']} – celkem",
                evidence_ids=block["old_total"]["ids"], value=block["old_total"]["value"],
                unit=block["unit"], status=block["old_total"]["status"],
            )
    for block in data["comparison_2011"]:
        for entry in block["rows"]:
            old = entry["old"]
            evidence += old["ids"]
            context.add_claim(
                slug, section, f"Sčítání 2011: {block['title']} – {entry['label']}",
                evidence_ids=old["ids"], value=old["value"], unit=block["unit"], status=old["status"],
            )
            if block["old_total"]["ids"]:
                evidence += block["old_total"]["ids"]
    unavailable = [block for block in blocks.values() if block["status"] != "available"]
    for block in unavailable:
        body.append(
            _unavailable_note(f"{block['title']}: údaj nezobrazujeme, protože {block['reason']}.")
        )
    body.append(
        f'<p class="method-note"><a href="{CENSUS_COMPOSITION_EXPORT}">Data (CSV)</a></p>'
        + _evidence_note(evidence)
    )
    return _section("Jaké domácnosti tu žijí a v jakých bytech?", "".join(body), CENSUS_COMPOSITION_ANCHOR)


HOUSING_PROFILE_EXPORT = "data/potreba-bytu-podle-domacnosti.csv"
HOUSING_SENSITIVITY_EXPORT = "data/citlivost-potreby-bytu.csv"
HOUSING_PROFILE_SUFFIXES = (
    ("size", "PERSONS-PER-HOUSEHOLD"),
    ("households", "HOUSEHOLDS"),
    ("gross", "GROSS-CONSTRUCTION"),
    ("losses", "CUMULATIVE-LOSSES"),
)
HOUSING_PROFILE_FACTORS_CS = (
    ("singleton_factor_2040", "jednočlenných domácností", "více", "méně"),
    ("multi_person_size_factor_2040", "velikost vícečlenných domácností", "větší", "menší"),
    ("households_per_dwelling_factor_2040", "domácností na jeden obydlený byt", "více", "méně"),
)


def _signed_count_cs(value):
    number = int(math.floor(abs(value) + 0.5))
    if number == 0:
        return "0"
    return ("+" if value > 0 else "−") + cz_number(number, 0)


def _about_count_cs(value):
    """Rounded magnitude for prose: tens from 100 up, whole units below."""
    magnitude = abs(value)
    rounded = int(round(magnitude, -1)) if magnitude >= 100 else int(math.floor(magnitude + 0.5))
    return cz_number(rounded, 0)


def _occupied_change_cs(value, opening_year):
    if abs(value) < 0.5:
        return f"přibližně stejně obydlených bytů jako v roce {opening_year}"
    direction = "více" if value > 0 else "méně"
    return f"zhruba o {_about_count_cs(value)} obydlených bytů {direction} než v roce {opening_year}"


def housing_profile_data(context):
    """Requirement under every validated household profile at the effective horizon (#39).

    Only usable housing-demand findings for the published stock scenario at exactly the
    effective horizon are read; a gated value stays absent.
    """
    cached = getattr(context, "_housing_profile_data", None)
    if cached is not None:
        return cached
    h = context.highlights.get("housing-demand") or {}
    stock = str(h.get("baseline_stock_scenario") or "reference")
    published = str(h.get("baseline_profile") or "reference")
    preferred = str(
        h.get("preferred_demographic_scenario") or h.get("baseline_demographic_scenario") or ""
    )
    horizon = _year_from_value(context.effective_horizon)
    cells = {}
    opening_year = None
    for finding in list(context.all_findings.values()):
        if finding.get("domain") != "housing-demand":
            continue
        original = str(finding.get("original_id") or "")
        if not (
            original.startswith("HDB-SCENARIO-")
            and original.endswith("-HORIZON-ADDITIONAL-OCCUPIED")
        ):
            continue
        usable = context.usable_original("housing-demand", original)
        if usable is None or _number(usable.get("value")) is None:
            continue
        if str(usable.get("stock_scenario") or "") != stock:
            continue
        if horizon is None or _year_from_value(usable.get("year")) != horizon:
            continue
        scenario = str(usable.get("demographic_scenario") or "")
        profile = str(usable.get("assumption_profile") or "")
        opening_year = opening_year or usable.get("opening_year")
        cell = {
            "scenario": scenario,
            "profile": profile,
            "additional": _number(usable["value"]),
            "ids": {"additional": usable["id"]},
        }
        prefix = original[: -len("ADDITIONAL-OCCUPIED")]
        for key, suffix in HOUSING_PROFILE_SUFFIXES:
            sibling = context.usable_original("housing-demand", prefix + suffix)
            if sibling is not None and _number(sibling.get("value")) is not None:
                cell[key] = _number(sibling["value"])
                cell["ids"][key] = sibling["id"]
        cells[(scenario, profile)] = cell
    order = [
        str(row.get("demographic_scenario"))
        for row in h.get("reference_profile_horizon_summary") or []
        if isinstance(row, dict)
    ]
    scenarios = [name for name in dict.fromkeys(order) if any(k[0] == name for k in cells)]
    scenarios += sorted({k[0] for k in cells} - set(scenarios))
    if preferred not in scenarios:
        preferred = scenarios[0] if scenarios else preferred
    profiles = [
        name
        for name in {k[1] for k in cells}
        if (cells.get((preferred, name)) or {}).get("size") is not None
    ]
    # Larger households first: the slider runs from fewer to more required dwellings.
    profiles.sort(key=lambda name: (-cells[(preferred, name)]["size"], name != published, name))
    result = {
        "status": "available" if profiles and published in profiles else "unavailable",
        "cells": cells,
        "scenarios": scenarios,
        "profiles": profiles,
        "published": published,
        "preferred": preferred,
        "stock": stock,
        "horizon": horizon,
        "opening_year": opening_year,
    }
    context._housing_profile_data = result
    return result


def housing_profile_csv_export(context):
    data = housing_profile_data(context)
    if data["status"] != "available":
        return None
    fields = [
        "demographic_scenario",
        "assumption_profile",
        "stock_scenario",
        "opening_year",
        "horizon_year",
        "persons_per_household",
        "horizon_households",
        "additional_occupied_requirement",
        "cumulative_gross_new_construction",
        "cumulative_losses",
        "is_published_profile",
        "evidence_ids",
    ]
    rows = []
    for scenario in data["scenarios"]:
        for profile in data["profiles"]:
            cell = data["cells"].get((scenario, profile))
            if not cell:
                continue
            rows.append(
                {
                    "demographic_scenario": scenario,
                    "assumption_profile": profile,
                    "stock_scenario": data["stock"],
                    "opening_year": data["opening_year"] or "",
                    "horizon_year": data["horizon"],
                    "persons_per_household": cell.get("size", ""),
                    "horizon_households": cell.get("households", ""),
                    "additional_occupied_requirement": cell["additional"],
                    "cumulative_gross_new_construction": cell.get("gross", ""),
                    "cumulative_losses": cell.get("losses", ""),
                    "is_published_profile": profile == data["published"],
                    "evidence_ids": ";".join(sorted(cell["ids"].values())),
                }
            )
    return fields, rows


def _profile_factor_text(options):
    bits = []
    for key, noun, up, down in HOUSING_PROFILE_FACTORS_CS:
        factor = _number((options or {}).get(key))
        if factor is None or abs(factor - 1) < 1e-9:
            continue
        percent = _percent_cs(abs(factor - 1))[: -len(" %")]
        if key == "multi_person_size_factor_2040":
            bits.append(f"{noun} o {percent} % {up if factor > 1 else down}")
        else:
            bits.append(f"o {percent} % {up if factor > 1 else down} {noun}")
    return bits


def _profile_explanations(context, data):
    params = context.upstream_object("housing-demand", "parameters.json") or {}
    specs = params.get("profiles") if isinstance(params.get("profiles"), dict) else {}
    explanations = {}
    for profile in data["profiles"]:
        options = (specs.get(profile) or {}).get("effective_options") or {}
        bits = _profile_factor_text(options)
        explanations[profile] = (
            "v roce "
            + str(data["horizon"])
            + " "
            + ", ".join(bits)
            + " než při sčítání 2021"
            if bits
            else "struktura domácností zůstává stejná jako při sčítání 2021"
        )
    return explanations


def _signed_bars_html(caption, rows, scale):
    domain = (-scale, scale) if scale else (0.0, 1.0)
    items, longest = [], 0
    for label, value in rows:
        text = "nelze určit" if value is None else _signed_count_cs(value)
        longest = max(longest, len(text))
        marks = [(0, value, "second" if value < 0 else "main")] if value else []
        items.append(
            chart_components.bar_row(label, chart_components.bar_line(marks, text, domain))
        )
    return chart_components.bar_chart(caption, items, value_chars=longest + 1)


def build_housing_profile_section(context, slug):
    data = housing_profile_data(context)
    title = "Kolik bytů by bylo potřeba, kdyby se domácnosti zmenšovaly?"
    anchor = "velikost-domacnosti"
    if data["status"] != "available":
        return _section(
            title,
            _unavailable_note(
                "Výsledky pro jiné předpoklady o velikosti domácností nejsou v tomto ověřeném "
                "běhu k dispozici; nedopočítáváme je."
            ),
            anchor=anchor,
        )
    cells, profiles, scenarios = data["cells"], data["profiles"], data["scenarios"]
    published, preferred, horizon = data["published"], data["preferred"], data["horizon"]
    opening_year = data["opening_year"] or "výchozím roce"
    explanations = _profile_explanations(context, data)
    scenario_name = scenario_label(preferred, "demography")
    base = cells[(preferred, published)]

    def claim(cell, key, label, unit):
        value = cell.get(key)
        if value is None:
            return
        context.add_claim(
            slug,
            title,
            label,
            evidence_ids=[cell["ids"][key]],
            value=value,
            unit=unit,
            status="conditional",
        )

    smaller = "declining_household_size" if "declining_household_size" in profiles else profiles[-1]
    alternative = cells.get((preferred, smaller))
    intro = (
        f"<p>Hlavní výsledek počítá s tím, že domácnosti budou v roce {horizon} stejně velké "
        f"jako při sčítání 2021: v průměru {cz_number(base['size'], 2)} obyvatele na domácnost. "
        f"Ve scénáři „{html.escape(scenario_name)}“ pak vychází "
        f"{_occupied_change_cs(base['additional'], opening_year)}."
    )
    published_name = scenario_label(published, "profile")
    claim(base, "size", f"Obyvatel na domácnost – {scenario_name}, {published_name} ({horizon})", "osob/domácnost")
    claim(base, "additional", f"Změna potřeby obydlených bytů – {scenario_name}, {published_name} ({horizon})", "bytů")
    if alternative and smaller != published:
        intro += (
            f" Kdyby se domácnosti zmenšily na {cz_number(alternative['size'], 2)} obyvatele, "
            f"vycházelo by {_occupied_change_cs(alternative['additional'], opening_year)}."
        )
        smaller_name = scenario_label(smaller, "profile")
        claim(alternative, "size", f"Obyvatel na domácnost – {scenario_name}, {smaller_name} ({horizon})", "osob/domácnost")
        claim(alternative, "additional", f"Změna potřeby obydlených bytů – {scenario_name}, {smaller_name} ({horizon})", "bytů")
    intro += "</p>"
    scale = max(
        (abs(cell["additional"]) for cell in cells.values() if cell["profile"] in profiles),
        default=0,
    )
    published_index = profiles.index(published)
    step_labels = [
        f"{cz_number(cells[(preferred, name)]['size'], 2)} · {scenario_label(name, 'profile')}"
        for name in profiles
    ]
    ticks = "".join(
        f"<li><strong>{cz_number(cells[(preferred, name)]['size'], 2)}</strong> "
        f"{html.escape(HOUSING_PROFILE_SHORT_CS.get(name) or scenario_label(name, 'profile'))}</li>"
        for name in profiles
    )
    controls = (
        '<div class="hp-controls" hidden>'
        f'<label for="hp-range">Průměrná velikost domácnosti v roce {horizon}</label>'
        f'<input type="range" id="hp-range" min="0" max="{len(profiles) - 1}" step="1" '
        f'value="{published_index}" aria-valuetext="{html.escape(step_labels[published_index])}">'
        f'<ol class="hp-ticks" aria-hidden="true">{ticks}</ol>'
        f'<p class="hp-status" aria-live="polite">Profil {published_index + 1} z {len(profiles)}: '
        f"{html.escape(step_labels[published_index])}</p></div>"
    )
    blocks = []
    for index, name in enumerate(profiles):
        cell = cells[(preferred, name)]
        label = scenario_label(name, "profile")
        claim(cell, "additional", f"Změna potřeby obydlených bytů – {scenario_name}, {label} ({horizon}) – posuvník", "bytů")
        rows = []
        for scenario in scenarios:
            other = cells.get((scenario, name))
            rows.append(
                (scenario_label(scenario, "demography"), other["additional"] if other else None)
            )
        blocks.append(
            f'<div class="hp-profile" data-step="{index}" '
            f'data-label="{html.escape(step_labels[index])}"'
            + ("" if name == published else " hidden")
            + ">"
            + f'<p class="hp-key"><strong>{_signed_count_cs(cell["additional"])}</strong> '
            f"obydlených bytů v roce {horizon} proti roku {opening_year} "
            f"(scénář „{html.escape(scenario_name)}“)</p>"
            + f"<p>Profil „{html.escape(label)}“: v průměru {cz_number(cell['size'], 2)} "
            f"obyvatele na domácnost; {html.escape(explanations[name])}."
            + (" Tento profil používá hlavní výsledek." if name == published else "")
            + "</p>"
            + _signed_bars_html(
                f"Změna potřeby obydlených bytů {opening_year}–{horizon} podle demografických "
                f"scénářů, profil „{html.escape(label)}“ (byty)",
                rows,
                scale,
            )
            + "</div>"
        )
    exact_rows = []
    for scenario in scenarios:
        for name in profiles:
            cell = cells.get((scenario, name))
            if not cell:
                continue
            exact_rows.append(
                [
                    scenario_label(scenario, "demography"),
                    scenario_label(name, "profile") + (" (hlavní výsledek)" if name == published else ""),
                    _format_cell(cell.get("size"), 2),
                    _format_cell(cell.get("households"), 0),
                    _format_cell(cell["additional"], 0),
                    _format_cell(cell.get("gross"), 0),
                ]
            )
            for key, unit, what in (
                ("size", "osob/domácnost", "Obyvatel na domácnost"),
                ("households", "domácností", "Domácnosti"),
                ("additional", "bytů", "Změna potřeby obydlených bytů"),
                ("gross", "bytů", "Hrubá nová výstavba"),
            ):
                claim(
                    cell,
                    key,
                    f"{what} – {scenario_label(scenario, 'demography')}, "
                    f"{scenario_label(name, 'profile')} ({horizon}) – tabulka",
                    unit,
                )
    exact = _exact_values(
        table_html(
            f"Potřeba obydlených bytů podle profilu domácností, {opening_year}–{horizon}",
            [
                ("Demografický scénář", "text"),
                ("Profil domácností", "text"),
                (f"Obyvatel na domácnost {horizon}", "num"),
                (f"Domácnosti {horizon}", "num"),
                (f"Změna potřeby obydlených bytů {opening_year}–{horizon}", "num"),
                (f"Hrubá nová výstavba {opening_year}–{horizon}", "num"),
            ],
            exact_rows,
        ),
        "Zobrazit přesné hodnoty pro všechny profily a scénáře",
    )
    profile_rows = [
        [
            scenario_label(name, "profile"),
            cz_number(cells[(preferred, name)]["size"], 2),
            explanations[name][:1].upper() + explanations[name][1:],
        ]
        for name in profiles
    ]
    explanation = _exact_values(
        table_html(
            "Co jednotlivé profily předpokládají",
            [
                ("Profil domácností", "text"),
                (f"Obyvatel na domácnost {horizon}", "num"),
                ("Předpoklad", "text"),
            ],
            profile_rows,
        ),
        "Co jednotlivé profily předpokládají",
    )
    ids = [cell["ids"]["additional"] for cell in cells.values() if cell["profile"] in profiles]
    context.housing_profile_script = True
    return _section(
        title,
        intro
        + '<div class="hp" data-hp>'
        + controls
        + "".join(blocks)
        + "</div>"
        + exact
        + explanation
        + f'<p class="method-note"><a href="{HOUSING_PROFILE_EXPORT}">Data (CSV)</a></p>'
        + _evidence_note(ids)
        + _method_note(
            "Profily jsou ilustrativní podmíněné předpoklady, ne kalibrovaná prognóza. "
            "Stárnutí obyvatel se do počtu jednočlenných domácností samo nepromítá, protože "
            "pro obec nejsou k dispozici ověřené místní údaje o tom, jak často lidé "
            "v jednotlivých věkových skupinách žijí sami. Domácnost není byt a obyvatel "
            "není domácnost.",
            key="housing-profile-method",
        ),
        anchor=anchor,
    )


HOUSING_SENSITIVITY_GROUPS_CS = {
    "dwelling_stock_replacement_rates": "Zánik bytů",
    "activation_of_unoccupied_dwellings": "Využití neobydlených bytů",
    "baseline_housing_stock_uncertainty": "Výchozí počet bytů",
    "household_size_and_occupancy_density": "Velikost domácností a obsazenost",
    "future_construction_intensity": "Tempo budoucí výstavby",
}
HOUSING_SENSITIVITY_REASONS_CS = {
    "future_construction_intensity": (
        "mění jen srovnání s možnou budoucí výstavbou, potřebu bytů nemění"
    ),
}


def _sensitivity_parameter(raw, parameter):
    if isinstance(raw, dict):
        return _number(raw.get(parameter))
    if isinstance(raw, str) and raw.strip().startswith("{"):
        try:
            return _number(json.loads(raw).get(parameter))
        except (ValueError, AttributeError):
            return None
    return _number(raw)


def _percent_cs(value):
    percent = value * 100
    digits = 0 if abs(percent - round(percent)) < 1e-9 else (1 if abs(percent * 10 - round(percent * 10)) < 1e-9 else 2)
    return cz_number(percent, digits) + " %"


def _sensitivity_assumption_cs(parameter, value):
    if value is None:
        return "hodnota předpokladu není k dispozici"
    if parameter == "annual_stock_loss_rate":
        return "žádný byt nezanikne" if value == 0 else f"každý rok zanikne {_percent_cs(value)} bytů"
    if parameter == "census_vacancy_activation_share":
        return (
            "neobydlené byty ze sčítání se nevyužijí"
            if value == 0
            else f"využije se {_percent_cs(value)} neobydlených bytů ze sčítání"
        )
    if parameter == "opening_2021_completions_fraction":
        return f"do výchozího počtu bytů se započte {_percent_cs(value)} bytů dokončených v roce 2021"
    if parameter == "opening_net_other_per_year":
        if value == 0:
            return "výchozí počet bytů se jinak nemění"
        count = abs(value)
        noun = "byt" if count == 1 else ("byty" if 2 <= count <= 4 else "bytů")
        return (
            f"výchozí počet bytů se z jiných důvodů ročně {'zvýší' if value > 0 else 'sníží'} "
            f"o {cz_number(count, 0)} {noun}"
        )
    if parameter == "historical_construction_factor":
        if abs(value - 1) < 1e-9:
            return "budoucí výstavba poběží stejným tempem jako v minulosti"
        return f"budoucí výstavba dosáhne {_percent_cs(value)} dosavadního tempa"
    if parameter in {
        "singleton_factor_2040",
        "multi_person_size_factor_2040",
        "households_per_dwelling_factor_2040",
    }:
        if abs(value - 1) < 1e-9:
            return "domácnosti zůstanou jako při sčítání 2021"
        percent = _percent_cs(abs(value - 1))
        more = value > 1
        if parameter == "singleton_factor_2040":
            return f"jednočlenných domácností bude o {percent} {'více' if more else 'méně'}"
        if parameter == "multi_person_size_factor_2040":
            return f"vícečlenné domácnosti budou o {percent} {'větší' if more else 'menší'}"
        return (
            f"na jeden obydlený byt připadne o {percent} {'více' if more else 'méně'} domácností"
        )
    return "jiná hodnota předpokladu"


def housing_sensitivity_data(context):
    cached = getattr(context, "_housing_sensitivity_data", None)
    if cached is not None:
        return cached
    horizon = _year_from_value(context.effective_horizon)
    rows = {}
    for finding in list(context.all_findings.values()):
        if finding.get("domain") != "housing-demand":
            continue
        original = str(finding.get("original_id") or "")
        if not original.startswith("HDB-SENSITIVITY-"):
            continue
        key = "occupied" if original.endswith("-OCCUPIED-DELTA") else "gross"
        name = (finding.get("sensitivity_dimension"), finding.get("sensitivity_label"))
        row = rows.setdefault(
            name,
            {
                "dimension": finding.get("sensitivity_dimension"),
                "label": finding.get("sensitivity_label"),
                "parameter": finding.get("parameter"),
                "value": _sensitivity_parameter(finding.get("parameter_value"), finding.get("parameter")),
                "base": _sensitivity_parameter(finding.get("base_parameter_value"), finding.get("parameter")),
                "scenario": finding.get("demographic_scenario"),
                "profile": finding.get("assumption_profile"),
                "stock": finding.get("stock_scenario"),
                "ids": {},
                "reasons": {},
            },
        )
        usable = context.usable_original("housing-demand", original)
        year = _year_from_value(finding.get("year"))
        if usable is None:
            row["reasons"][key] = "neověřeno"
        elif horizon is None or year != horizon:
            row["reasons"][key] = "mimo zobrazený horizont"
        elif _number(usable.get("value")) is None:
            row["reasons"][key] = HOUSING_SENSITIVITY_REASONS_CS.get(
                row["dimension"], "výsledek není k dispozici"
            )
        else:
            row[key] = _number(usable["value"])
            row["ids"][key] = usable["id"]
    ordered = sorted(
        rows.values(),
        key=lambda row: (
            list(HOUSING_SENSITIVITY_GROUPS_CS).index(row["dimension"])
            if row["dimension"] in HOUSING_SENSITIVITY_GROUPS_CS
            else len(HOUSING_SENSITIVITY_GROUPS_CS),
            str(row["parameter"]),
            row["value"] if row["value"] is not None else 0,
        ),
    )
    baseline = {}
    if ordered:
        first = ordered[0]
        scenario_id = f"{first['scenario']}|{first['profile']}|{first['stock']}"
        fields = {
            "horizon_occupied_dwellings": "occupied",
            "cumulative_gross_new_construction": "gross",
        }
        for finding in list(context.all_findings.values()):
            if finding.get("domain") != "housing-demand":
                continue
            original = str(finding.get("original_id") or "")
            if not original.startswith("HDB-SCENARIO-") or finding.get("field") not in fields:
                continue
            if str(finding.get("scenario_id") or "") != scenario_id:
                continue
            item = context.usable_original("housing-demand", original)
            if (
                item is not None
                and _number(item.get("value")) is not None
                and _year_from_value(item.get("year")) == horizon
            ):
                baseline[fields[finding["field"]]] = (_number(item["value"]), item["id"])
    result = {
        "status": "available" if any(row["ids"] for row in ordered) else "unavailable",
        "rows": ordered,
        "baseline": baseline,
        "horizon": horizon,
    }
    context._housing_sensitivity_data = result
    return result


def housing_sensitivity_csv_export(context):
    data = housing_sensitivity_data(context)
    if not data["rows"]:
        return None
    fields = [
        "sensitivity_dimension",
        "sensitivity_label",
        "parameter",
        "base_parameter_value",
        "parameter_value",
        "demographic_scenario",
        "assumption_profile",
        "stock_scenario",
        "horizon_year",
        "occupied_dwellings_delta",
        "cumulative_gross_new_construction_delta",
        "unavailable_reason",
        "evidence_ids",
    ]
    rows = []
    for row in data["rows"]:
        rows.append(
            {
                "sensitivity_dimension": row["dimension"],
                "sensitivity_label": row["label"],
                "parameter": row["parameter"],
                "base_parameter_value": "" if row["base"] is None else row["base"],
                "parameter_value": "" if row["value"] is None else row["value"],
                "demographic_scenario": row["scenario"],
                "assumption_profile": row["profile"],
                "stock_scenario": row["stock"],
                "horizon_year": data["horizon"],
                "occupied_dwellings_delta": row.get("occupied", ""),
                "cumulative_gross_new_construction_delta": row.get("gross", ""),
                "unavailable_reason": "; ".join(sorted(set(row["reasons"].values()))),
                "evidence_ids": ";".join(sorted(row["ids"].values())),
            }
        )
    return fields, rows


def build_housing_sensitivity_section(context, slug):
    data = housing_sensitivity_data(context)
    title = "Jak výsledek závisí na dalších předpokladech?"
    anchor = "citlivost-bydleni"
    if data["status"] != "available":
        return _section(
            title,
            _unavailable_note(
                "Číselné citlivosti potřeby bytů nejsou v tomto ověřeném běhu k dispozici."
            ),
            anchor=anchor,
        )
    horizon = data["horizon"]
    rows = data["rows"]
    first = rows[0]
    scenario_name = scenario_label(first["scenario"], "demography")
    profile_name = scenario_label(first["profile"], "profile")

    def delta_cell(row, key):
        if key in row:
            return _signed_count_cs(row[key]) if abs(row[key]) >= 0.5 else "0"
        return "nelze určit (" + row["reasons"].get(key, "výsledek není k dispozici") + ")"

    table_rows = []
    for row in rows:
        changed = _sensitivity_assumption_cs(row["parameter"], row["value"]).capitalize()
        if row["value"] is not None and row["value"] == row["base"]:
            changed += " (stejně jako výchozí; kontrolní výpočet)"
        table_rows.append(
            [
                HOUSING_SENSITIVITY_GROUPS_CS.get(row["dimension"], "Jiný předpoklad")
                + " (výchozí: "
                + _sensitivity_assumption_cs(row["parameter"], row["base"])
                + ")",
                changed,
                delta_cell(row, "occupied"),
                delta_cell(row, "gross"),
            ]
        )
        for key, unit, what in (
            ("occupied", "bytů", "změna obydlených bytů"),
            ("gross", "bytů", "změna hrubé nové výstavby"),
        ):
            if key in row:
                context.add_claim(
                    slug,
                    title,
                    f"{HOUSING_SENSITIVITY_GROUPS_CS.get(row['dimension'], 'Jiný předpoklad')} – "
                    f"{_sensitivity_assumption_cs(row['parameter'], row['value'])} – {what} ({horizon})",
                    evidence_ids=[row["ids"][key]],
                    value=row[key],
                    unit=unit,
                    status="conditional",
                )
    intro = (
        f"<p>Každá citlivost mění jen jeden předpoklad ve scénáři „{html.escape(scenario_name)}“ "
        f"s profilem domácností „{html.escape(profile_name)}“ a ukazuje, o kolik se v roce "
        f"{horizon} změní potřeba obydlených bytů a součet hrubé nové výstavby."
    )
    baseline = data["baseline"]
    if "occupied" in baseline and "gross" in baseline:
        intro += (
            f" Bez změny předpokladů jde o zhruba {_about_count_cs(baseline['occupied'][0])} "
            f"obydlených bytů a hrubou novou výstavbu {_about_count_cs(baseline['gross'][0])} bytů."
        )
        for key, label in (("occupied", "obydlené byty"), ("gross", "hrubá nová výstavba")):
            context.add_claim(
                slug, title, f"Výchozí výsledek citlivostí – {label} ({horizon})",
                evidence_ids=[baseline[key][1]], value=baseline[key][0], unit="bytů",
                status="conditional",
            )
    strongest = {}
    for key in ("gross", "occupied"):
        candidates = [row for row in rows if abs(row.get(key) or 0) >= 0.5]
        if candidates:
            strongest[key] = max(candidates, key=lambda row: abs(row[key]))
    if "gross" in strongest:
        row = strongest["gross"]
        intro += (
            f" Hrubou novou výstavbu mění nejvíc předpoklad, že "
            f"{_sensitivity_assumption_cs(row['parameter'], row['value'])}: pak by bylo potřeba "
            f"postavit zhruba {_about_count_cs(row['gross'])} bytů "
            + ("navíc." if row["gross"] > 0 else "méně.")
        )
    quiet_losses = [
        row
        for row in rows
        if row["parameter"] == "annual_stock_loss_rate"
        and (row["value"] or 0) > 0
        and "gross" in row
        and abs(row["gross"]) < 0.5
    ]
    if quiet_losses and "gross" in strongest:
        rates = " a ".join(_percent_cs(row["value"]) for row in quiet_losses)
        intro += (
            f" Menší roční úbytek ({rates}) by výstavbu nevyvolal, protože zbylé byty "
            "včetně bytů uvolněných poklesem počtu domácností by potřebě stačily."
        )
    if "occupied" in strongest:
        row = strongest["occupied"]
        intro += (
            f" Počet potřebných obydlených bytů mění nejvíc předpoklad, že "
            f"{_sensitivity_assumption_cs(row['parameter'], row['value'])} "
            f"(zhruba o {_about_count_cs(row['occupied'])} obydlených bytů "
            + ("více)." if row["occupied"] > 0 else "méně).")
        )
    intro += "</p>"
    chart_rows = []
    for row in rows:
        for key, what in (("occupied", "obydlené byty"), ("gross", "hrubá výstavba")):
            if abs(row.get(key) or 0) >= 0.5:
                chart_rows.append(
                    (
                        _sensitivity_assumption_cs(row["parameter"], row["value"]).capitalize()
                        + f" – {what}",
                        row[key],
                    )
                )
    scale = max((abs(value) for _, value in chart_rows), default=0)
    zero_count = sum(
        1 for row in rows if all(abs(row.get(key) or 0) < 0.5 for key in ("occupied", "gross"))
    )
    chart = (
        _signed_bars_html(
            f"Předpoklady, které výsledek v roce {horizon} mění (změna v bytech)",
            chart_rows,
            scale,
        )
        + (
            f"<p>Zbývajících {zero_count} z {len(rows)} citlivostí výsledek v roce {horizon} "
            "nemění nebo jejich vliv nelze určit; všechny jsou v tabulce.</p>"
            if zero_count
            else ""
        )
        if chart_rows
        else f"<p>Žádná citlivost výsledek v roce {horizon} nemění.</p>"
    )
    table = _exact_values(
        table_html(
            f"Citlivosti potřeby bytů v roce {horizon} (scénář {scenario_name})",
            [
                ("Oblast a výchozí předpoklad", "text"),
                ("Změněný předpoklad", "text"),
                ("Změna obydlených bytů", "num"),
                ("Změna hrubé nové výstavby", "num"),
            ],
            table_rows,
        ),
        f"Zobrazit všech {len(rows)} citlivostí v tabulce",
    )
    ids = [identifier for row in rows for identifier in row["ids"].values()]
    return _section(
        title,
        intro
        + chart
        + table
        + f'<p class="method-note"><a href="{HOUSING_SENSITIVITY_EXPORT}">Data (CSV)</a></p>'
        + _evidence_note(ids)
        + _method_note(
            "Citlivosti nejsou interval spolehlivosti ani předpověď. Nulová modelová výstavba "
            "neznamená nulovou poptávku na trhu s byty. Zánik bytů je předpoklad scénáře, "
            "ne pozorované bourání, a neobydlené byty ze sčítání se počítají jen jako "
            "podmíněně využitelné.",
            key="housing-sensitivity-method",
        ),
        anchor=anchor,
    )


def _housing_negative_change_explanation(values, opening_year, horizon):
    """How to read a negative change: a pressure indicator, not empty dwellings (#39)."""
    if not any(value is not None and value < -0.5 for value in values):
        return ""
    start = f"v roce {opening_year}" if opening_year else "ve výchozím roce"
    return (
        f"<p>Záporné číslo znamená, že by v roce {horizon} stačilo méně obydlených bytů než "
        f"{start}: tolik dnes obydlených bytů by při daném počtu obyvatel zůstalo bez "
        "obyvatel, pokud se nic jiného nepřizpůsobí. Model ale nepočítá s tím, že by přebytek "
        "bytů zlevnil bydlení, přilákal nové obyvatele nebo vedl k tomu, že lidé budou bydlet "
        "prostorněji; ve skutečnosti se část přebytku takto nejspíš vyrovná. Číslo proto "
        f"ukazuje tlak na bytový fond, ne počet prázdných bytů v roce {horizon}.</p>"
    )


def _housing_assumption_statements(context, data):
    """Visible statements beside the main result: household profile and dwelling losses."""
    if data["status"] != "available":
        return ""
    horizon = data["horizon"]
    published = data["published"]
    base = data["cells"].get((data["preferred"], published)) or {}
    parts = []
    if base.get("size") is not None:
        parts.append(
            f"<p>Čísla počítají s profilem domácností „{html.escape(scenario_label(published, 'profile'))}“: "
            f"v roce {horizon} v průměru {cz_number(base['size'], 2)} obyvatele na domácnost. "
            "Kdyby se domácnosti zmenšovaly, pokles by byl menší, nebo by bytů bylo potřeba víc; "
            'viz <a href="#velikost-domacnosti">Kolik bytů by bylo potřeba, kdyby se domácnosti '
            "zmenšovaly?</a></p>"
        )
    loss_rate = _housing_stock_loss_rate(context, data["stock"])
    if loss_rate is not None and loss_rate == 0:
        published_cells = [
            cell for (scenario, profile), cell in data["cells"].items() if profile == published
        ]
        zero_gross = sum(1 for cell in published_cells if abs(cell.get("gross") or 0) < 0.5)
        gross_text = (
            " Z tohoto předpokladu vyplývá i nulová hrubá nová výstavba ve scénářích, kde počet "
            "obydlených bytů neroste."
            if zero_gross
            else ""
        )
        parts.append(
            "<p>Model zároveň předpokládá, že žádný byt nezanikne (roční úbytek 0 %; jde "
            "o předpoklad, ne o pozorování). Záporné číslo proto neznamená bourání, ale méně "
            "obydlených bytů než ve výchozím roce."
            + gross_text
            + ' Jak by výsledek změnil zánik bytů, ukazuje <a href="#citlivost-bydleni">'
            "Jak výsledek závisí na dalších předpokladech?</a></p>"
        )
    elif loss_rate is not None:
        parts.append(
            f"<p>Model počítá s ročním úbytkem {_percent_cs(loss_rate)} bytů; jde o předpoklad, "
            'ne o pozorování. Další varianty ukazuje <a href="#citlivost-bydleni">'
            "Jak výsledek závisí na dalších předpokladech?</a></p>"
        )
    return "".join(parts)


def build_housing_demand_page(context: PublicationContext):
    slug, title = DOMAIN_PAGES["housing-demand"]
    h = context.highlights.get("housing-demand") or {}
    body = [
        f"<h1>{html.escape(title)}</h1>",
        '<p class="lead">Podmíněné požadavky na bydlení a vývoj zásoby bytů podle '
        "demografických scénářů. Domácnosti, obydlené byty a obyvatelé jsou odlišné jednotky.</p>",
        _scope_box(context, "housing-demand"),
    ]
    effective_horizon_label = (
        context.effective_horizon
        or h.get("effective_horizon")
        or h.get("horizon_year")
        or "—"
    )
    baseline = h.get("baseline_observed") or {}
    baseline_status = h.get("baseline_observed_status") or {}
    baseline_labels = {
        "population_2021": ("Obyvatelé (Census 2021)", "osob", 0),
        "dwellings_total": ("Byty celkem", "bytů", 0),
        "dwellings_occupied": ("Obydlené byty", "bytů", 0),
        "dwellings_unoccupied": ("Neobydlené byty", "bytů", 0),
        "households_total": ("Domácnosti celkem", "domácností", 0),
        "households_single_person": ("Jednočlenné domácnosti", "domácností", 0),
        "household_members": ("Členové domácností", "osob", 0),
        "mean_household_size": ("Průměrná velikost domácnosti", "členů/domácnost", 2),
        "mean_residents_per_occupied_dwelling": ("Osoby na obydlený byt", "osob/byt", 2),
        "residents_in_dwellings": ("Osoby žijící v bytech", "osob", 0),
    }
    baseline_rows = []
    baseline_ids = []
    for key, (label, unit, digits) in baseline_labels.items():
        entry = baseline_status.get(key) or {}
        if entry.get("usable") is False:
            continue
        value = _number(baseline.get(key))
        if value is None:
            continue
        baseline_rows.append(
            [label, cz_number(value, digits), unit, status_cs(entry.get("status") or "observed")]
        )
        baseline_ids.append(entry.get("evidence_id"))
        context.add_claim(
            slug,
            "Výchozí stav podle sčítání",
            label,
            evidence_ids=[entry.get("evidence_id")] if entry.get("evidence_id") else [],
            value=value,
            unit=unit,
            status=entry.get("consumption_status") or "observed",
            source_reference=(
                ""
                if entry.get("evidence_id")
                else f"composition:manifest.housing-demand:baseline_observed:{key}"
            ),
        )
    if baseline_rows:
        body.append(
            _section(
                "Výchozí stav (Census 2021)",
                table_html(
                    "Výchozí stav domácností a bytů (Census 2021)",
                    [
                        ("Ukazatel", "text"),
                        ("Hodnota", "num"),
                        ("Jednotka", "text"),
                        ("Stav", "text"),
                    ],
                    baseline_rows,
                )
                + _evidence_note(baseline_ids)
                + _caveat_box(
                    "Census 2021 je datován 26. 3. 2021; nejde o roční stav k 31. 12. "
                    "Domácnosti nejsou byty a obyvatelé nejsou domácnosti. Neobydlené byty "
                    "se automaticky nepovažují za volné."
                ),
            )
        )
    horizon_rows = h.get("reference_profile_horizon_summary") or []
    effective_horizon = _year_from_value(context.effective_horizon)
    profile_data = housing_profile_data(context)
    smaller_profile = (
        "declining_household_size"
        if profile_data["status"] == "available"
        and "declining_household_size" in profile_data["profiles"]
        and profile_data["published"] != "declining_household_size"
        else None
    )
    table_rows = []
    bar_rows = []
    horizon_ids = []
    for row in horizon_rows:
        if not isinstance(row, dict):
            continue
        if row.get("usable") is False:
            continue
        row_year = _year_from_value(row.get("horizon_year"))
        if effective_horizon is not None and row_year is not None and row_year > effective_horizon:
            continue
        metrics = row.get("metric_status") or {}
        raw_scenario = str(row.get("demographic_scenario") or row.get("scenario_id") or "—")
        scenario = (
            scenario_label(raw_scenario, "demography")
            if raw_scenario != "—"
            else "—"
        )
        values = {}
        ids = []
        for key in (
            "horizon_population",
            "horizon_households",
            "horizon_occupied_dwellings",
            "additional_occupied_requirement",
            "cumulative_gross_new_construction",
        ):
            entry = metrics.get(key) or {}
            if entry.get("usable") is False:
                values[key] = None
            else:
                values[key] = _number(row.get(key))
            if entry.get("evidence_id"):
                ids.append(entry["evidence_id"])
        if row.get("additional_occupied_requirement") is not None:
            pass
        smaller_cell = (
            profile_data["cells"].get((raw_scenario, smaller_profile)) if smaller_profile else None
        )
        if smaller_cell:
            context.add_claim(
                slug,
                "Podmíněné požadavky na bydlení",
                f"Změna počtu potřebných obydlených bytů při menších domácnostech – scénář {scenario} "
                f"({row.get('horizon_year')})",
                evidence_ids=[smaller_cell["ids"]["additional"]],
                value=smaller_cell["additional"],
                unit="bytů",
                status="conditional",
            )
        table_rows.append(
            [
                scenario,
                _format_cell(row.get("horizon_year"), 0),
                _format_cell(values.get("horizon_population"), 1),
                _format_cell(values.get("horizon_households"), 1),
                _format_cell(values.get("horizon_occupied_dwellings"), 1),
                _format_cell(values.get("additional_occupied_requirement"), 1),
            ]
            + (
                [_format_cell(smaller_cell["additional"] if smaller_cell else None, 1)]
                if smaller_profile
                else []
            )
            + [
                _format_cell(values.get("cumulative_gross_new_construction"), 1),
                _status_label(row.get("consumption_status")),
            ]
        )
        for key, label, unit in (
            ("additional_occupied_requirement", "Změna počtu potřebných obydlených bytů", "bytů"),
            ("cumulative_gross_new_construction", "Kumulativní hrubá nová výstavba", "bytů"),
            ("horizon_population", "Konečná populace", "osob"),
            ("horizon_households", "Konečné domácnosti", "domácností"),
            ("horizon_occupied_dwellings", "Konečné obydlené byty", "bytů"),
        ):
            value = values.get(key)
            ids_for = (
                [(metrics.get(key) or {}).get("evidence_id")]
                if (metrics.get(key) or {}).get("evidence_id")
                else []
            )
            if value is not None:
                derived = key == "additional_occupied_requirement"
                numeric_ok = _claim_value_matches(context, ids_for, value)
                context.add_claim(
                    slug,
                    "Podmíněné požadavky na bydlení",
                    f"{label} – scénář {scenario} ({row.get('horizon_year')})",
                    evidence_ids=ids_for,
                    value=value,
                    unit=unit,
                    status=(metrics.get(key) or {}).get("consumption_status") or "conditional",
                    kind=(
                        "derived_scenario_linkage"
                        if derived
                        else (
                            "manifest_highlight"
                            if not numeric_ok or not ids_for
                            else "finding_value"
                        )
                    ),
                    source_reference=(
                        f"composition:manifest.housing-demand:reference_profile_horizon_summary:{scenario}"
                        if derived or not numeric_ok or not ids_for
                        else ""
                    ),
                    numeric_check=not derived and numeric_ok,
                )
                if key == "additional_occupied_requirement":
                    bar_rows.append((scenario, value, None, None, "conditional", ""))
        horizon_ids.extend(ids)
    if table_rows:
        body.append(
            _section(
                "Podmíněné požadavky na efektivním horizontu",
                _value_bars(
                "Změna počtu potřebných obydlených bytů "
                f"podle demografických scénářů na horizontu {effective_horizon_label} (byty).",
                    "bytů",
                    bar_rows,
                )
                + table_html(
                    "Podmíněné požadavky na bydlení podle scénářů",
                    [
                        ("Scénář", "text"),
                        ("Horizont", "num"),
                        ("Populace", "num"),
                        ("Domácnosti", "num"),
                        ("Obydlené byty", "num"),
                        ("Změna počtu potřebných obydlených bytů", "num"),
                    ]
                    + (
                        [("Při menších domácnostech (byty)", "num")] if smaller_profile else []
                    )
                    + [
                        ("Hrubá nová výstavba (byty)", "num"),
                        ("Stav", "text"),
                    ],
                    table_rows,
                )
                + _housing_negative_change_explanation(
                    [value for _, value, *_ in bar_rows],
                    profile_data.get("opening_year"),
                    effective_horizon_label,
                )
                + _housing_assumption_statements(context, profile_data)
                + _evidence_note(horizon_ids)
                + _caveat_box(
                    "Hodnoty jsou podmíněné požadavky modelu při zadaných předpokladech; "
                    "nejsou tržní poptávkou, finančně proveditelnou výstavbou ani právně "
                    "dostupnou rozvojovou kapacitou."
                ),
            )
        )
    if "housing-demand" in context.domains:
        body.append(build_housing_profile_section(context, slug))
        body.append(build_housing_sensitivity_section(context, slug))
    # annual scenario trajectories from validated upstream demand run (gated to selected baseline
    # and clipped to the effective composition horizon)
    annual_rows = context.upstream_rows("housing-demand", "demand_scenarios_annual.csv")
    hcatalogue = housing_scenario_catalogue(context)
    if "housing-demand" in context.domains:
        body.append(
            _section(
                "Předpoklady scénářů bydlení",
                _scenario_glossary_link("scenare-bydleni")
                + f'<p class="scenario-family">Rodina scénářů: <strong>{html.escape(hcatalogue["family"])}</strong>. '
                f"Vybraný profil domácností: <strong>{html.escape(hcatalogue['profile_label'])}</strong>; "
                f"vybraná zásoba bytů: <strong>{html.escape(hcatalogue['stock_label'])}</strong>.</p>"
                + (
                    "<h3>Společná nastavení vybraného scénáře</h3>"
                    + table_html(
                        "Použité předpoklady vybraného profilu a zásoby bytů",
                        [("Předpoklad", "text"), ("Hodnota", "text"), ("Charakter", "text")],
                        hcatalogue["selected_rows"],
                    )
                    if hcatalogue.get("selected_rows")
                    else "<h3>Společná nastavení vybraného scénáře</h3>"
                    + _unavailable_note(
                        "Podrobné číselné předpoklady nejsou v ověřeném souboru parametrů k dispozici."
                    )
                )
                + (
                    "<h3>Varianty předpokladů domácností</h3>"
                    + table_html(
                        "Přehled profilů domácností a jejich odchylek",
                        [("Profil", "text"), ("Odchylka od společného základu", "text")],
                        hcatalogue["profiles_table"],
                    )
                    if hcatalogue.get("profiles_table")
                    else ""
                )
                + (
                    "<h3>Varianty zásoby a obnovy bytů</h3>"
                    + table_html(
                        "Přehled variant zásoby bytů a jejich odchylek",
                        [("Varianta zásoby", "text"), ("Odchylka od společného základu", "text")],
                        hcatalogue["stocks_table"],
                    )
                    if hcatalogue.get("stocks_table")
                    else ""
                )
                + (
                    "<h3>Srovnání dodávky nové výstavby</h3>"
                    + table_html(
                        "Scénáře srovnání nové výstavby",
                        [("Scénář výstavby", "text"), ("Předpis", "text")],
                        hcatalogue["construction_table"],
                    )
                    if hcatalogue.get("construction_table")
                    else ""
                )
                + (
                    "<h3>Předpoklady obměny obyvatel a bytů</h3>"
                    + table_html(
                        "Předpoklady obměny",
                        [("Předpoklad", "text"), ("Hodnota", "text")],
                        hcatalogue["turnover_table"],
                    )
                    if hcatalogue.get("turnover_table")
                    else ""
                )
                + (
                    ""
                    if any(
                        hcatalogue.get(key)
                        for key in (
                            "profiles_table",
                            "stocks_table",
                            "construction_table",
                            "turnover_table",
                        )
                    )
                    else _unavailable_note(
                        "Podrobné definice profilů domácností, variant zásoby bytů, srovnání výstavby "
                        "ani obměny nejsou v ověřeném souboru parametrů k dispozici; nejsou dopočítávány."
                    )
                )
                + _caveat_box(
                    "Předpoklady jsou modelové vstupy ověřeného bytového běhu, nikoli zákonné normy ani "
                    "doporučení. Domácnost není byt a byt není obyvatel; neobydlené byty se automaticky "
                    "nepovažují za volné. Chybějící hodnoty nejsou nahrazovány nulou."
                ),
                anchor="predpoklady-bydleni",
            )
        )
    if annual_rows:
        profile = h.get("baseline_profile") or "reference"
        stock = h.get("baseline_stock_scenario") or "reference"
        usable_scenarios = {}
        for row in horizon_rows:
            if isinstance(row, dict) and row.get("usable") is not False:
                row_year = _year_from_value(row.get("horizon_year"))
                if (
                    effective_horizon is not None
                    and row_year is not None
                    and row_year > effective_horizon
                ):
                    continue
                scenario_id = row.get("scenario_id") or (
                    f"{row.get('demographic_scenario')}|{profile}|{stock}"
                )
                usable_scenarios[scenario_id] = str(row.get("demographic_scenario") or scenario_id)
        grouped = defaultdict(dict)
        source_fields = (
            "population",
            "households",
            "occupied_dwellings",
            "cumulative_gross_new_construction",
        )
        available_fields = set()
        years = set()
        for row in annual_rows:
            scenario_id = str(row.get("scenario_id") or "")
            if scenario_id not in usable_scenarios:
                continue
            if str(row.get("assumption_profile") or profile) != str(profile):
                continue
            if str(row.get("stock_scenario") or stock) != str(stock):
                continue
            if str(row.get("status") or "conditional_scenario") != "conditional_scenario":
                continue
            year = _number(row.get("year"))
            if year is None:
                continue
            year = int(year)
            if effective_horizon is None or year > effective_horizon:
                continue
            grouped[scenario_id][year] = row
            years.add(year)
            for field in source_fields:
                if row.get(field) not in (None, "") and _number(row.get(field)) is not None:
                    available_fields.add(field)
        years_sorted = sorted(years)
        if grouped and years_sorted and available_fields:
            labels = {
                "population": ("Počet obyvatel", "osob", 0),
                "households": ("Domácnosti", "domácností", 0),
                "occupied_dwellings": ("Obydlené byty", "bytů", 0),
                "cumulative_gross_new_construction": ("Kumulativní hrubá nová výstavba", "bytů", 1),
            }
            scenario_labels = {
                scenario_id: scenario_label(name, "demography")
                for scenario_id, name in usable_scenarios.items()
            }
            indicators = {}
            for field in source_fields:
                if field not in available_fields:
                    continue
                label, unit, digits = labels[field]
                values = {
                    scenario_id: [
                        _number(grouped[scenario_id].get(year, {}).get(field))
                        for year in years_sorted
                    ]
                    for scenario_id in sorted(grouped)
                }
                indicators[field] = {
                    "label": label,
                    "zero": field == "cumulative_gross_new_construction",
                    "variants": {
                        "abs": _variant(values, {}, years_sorted, unit, digits, groups=False)
                    },
                }
            if indicators:
                series_ids = sorted(grouped)
                series_label_to_id = {
                    scenario_id: scenario_labels[scenario_id] for scenario_id in series_ids
                }
                dataset = {
                    "years": years_sorted,
                    "entities": {
                        scenario_id: scenario_labels[scenario_id]
                        for scenario_id in series_ids
                    },
                    "featured": series_ids,
                    "highlight": series_ids[0],
                    "dims": [{"id": "unit", "label": "Jednotka", "options": [["abs", "Hodnota"]]}],
                    "groups": {},
                    "source": "Podmíněné scénáře vývoje bydlení (vybraný profil a zásoba); "
                    f"zobrazeno do efektivního horizontu {context.effective_horizon}",
                    "indicators": indicators,
                }
                context.page_datasets.setdefault(slug, {})["potreba_bydleni"] = dataset
                annual_table_rows = []
                for scenario_id in series_ids:
                    scenario_label_cs = series_label_to_id[scenario_id]
                    for year in years_sorted:
                        source = grouped.get(scenario_id, {}).get(year) or {}
                        row_values = {
                            field: _number(source.get(field)) for field in source_fields
                        }
                        annual_table_rows.append(
                            [
                                scenario_label_cs,
                                year,
                                _format_cell(row_values.get("population"), 0),
                                _format_cell(row_values.get("households"), 0),
                                _format_cell(row_values.get("occupied_dwellings"), 0),
                                _format_cell(
                                    row_values.get("cumulative_gross_new_construction"), 1
                                ),
                            ]
                        )
                        for field, (field_label, unit, _digits) in labels.items():
                            if field not in available_fields:
                                continue
                            value = row_values.get(field)
                            if value is not None:
                                context.defer_claim(
                                    slug,
                                    "Roční průběh scénářů bydlení",
                                    f"{field_label} – {scenario_label_cs} ({year})",
                                    evidence_ids=[],
                                    value=value,
                                    unit=unit,
                                    status="conditional",
                                    kind="derived_scenario_linkage",
                                    source_reference=(
                                        "upstream:housing-demand:demand_scenarios_annual.csv:"
                                        f"scenario={scenario_id}:year={year}:field={field}"
                                    ),
                                    numeric_check=False,
                                )
                body.append(
                    _section(
                        "Vývoj scénářů v čase",
                        _explorer_block(
                            context,
                            slug,
                            "potreba_bydleni",
                            dataset,
                            f"Demografické scénáře a obydlené byty do horizontu {context.effective_horizon}",
                            "Scénář",
                            entity_forms=("scénář", "scénáře", "scénářů"),
                            evidence_ids=horizon_ids,
                            source_reference="upstream:housing-demand:demand_scenarios_annual.csv",
                            note=(
                                f"Hodnoty jsou omezeny na roky do efektivního horizontu "
                                f"{context.effective_horizon} a vybraný profil a zásobu bytů."
                            ),
                        )
                        + _method_note(
                            f"Zobrazeny jsou pouze scénáře vybraného profilu domácností "
                            f"„{html.escape(hcatalogue['profile_label'])}“ a zásoby bytů "
                            f"„{html.escape(hcatalogue['stock_label'])}“ do efektivního horizontu "
                            f"{effective_horizon_label}; jiné kombinace "
                            "nejsou zaměňovány a hodnoty za horizontem nejsou publikovány."
                        )
                        + _exact_values(table_html(
                            "Roční průběh scénářů bydlení do efektivního horizontu "
                            f"{context.effective_horizon}",
                            [
                                ("Scénář", "text"),
                                ("Rok", "num"),
                                ("Počet obyvatel", "num"),
                                ("Domácnosti", "num"),
                                ("Obydlené byty", "num"),
                                ("Kumulativní hrubá nová výstavba", "num"),
                            ],
                            annual_table_rows,
                        )),
                    )
                )
    stock_flow = h.get("stock_flow_identities") or {}
    if stock_flow:
        body.append(
            _method_note(
                f"Kontrola toků zásoby: {stock_flow.get('status')} "
                f"(zkontrolováno {stock_flow.get('checked_rows')} řádků). "
                "Výchozí zásoba je rekonstruovaná, nikoli přímo pozorované roční rozpracování."
            )
        )
    return {
        "slug": slug,
        "title": title,
        "body": "".join(body),
        "summary": "Podmíněné požadavky na bydlení podle demografických scénářů; nejde o tržní poptávku.",
    }


SPATIAL_BUILDING_TYPE_CS = {
    "all": "Všechny typy",
    "apartment": "Bytové domy",
    "family": "Rodinné domy",
    "non_residential": "Nebytové objekty",
    "residential_other": "Ostatní rezidenční objekty",
    "unknown_use": "Neznámé využití",
}
SPATIAL_GROUP_CS = {
    "all_eligible_cells": "všechny způsobilé buňky",
    "morphological_core": "morfologické jádro",
    "morphological_peripheral": "morfologické okraje",
    "municipality": "obec",
}
SPATIAL_COMPOSITION_CS = {
    "all": "vše",
    "family_dominant": "rodinné domy",
    "mixed_or_apartment": "smíšené a bytové domy",
    "all_residential": "všechny rezidenční objekty",
    "apartment": "bytové domy",
    "family": "rodinné domy",
    "residential_other": "ostatní rezidenční objekty",
}
SPATIAL_DENSITY_METRIC_CS = {
    "gross_grid_recorded_dwellings_per_gross_ha": "evidované byty na hektar hrubé mřížky",
    "mapped_residential_footprint_area_m2": "plocha mapovaných rezidenčních stop (m²)",
    "mapped_residential_footprint_coverage_pct": "pokrytí mapovaných rezidenčních stop (%)",
    "mapped_residential_footprint_cross_class_overlap_m2": "překryv stop mezi třídami (m²)",
    "gross_grid_edge_cell_share_pct": "podíl hraničních buněk mřížky (%)",
    "gross_grid_mean_cell_boundary_area_share_pct": "průměrný podíl hranice buňky (%)",
}


def _spatial_dates_text(dates):
    cadastre_dates = sorted(
        str(value) for key, value in dates.items() if str(key).startswith("cadastre_")
    )
    bits = []
    if "ruian" in dates:
        bits.append(f"RÚIAN {dates['ruian']}")
    if "vfr" in dates:
        bits.append(f"VFR {dates['vfr']}")
    if "uhdp" in dates:
        bits.append(f"ÚHDP {dates['uhdp']}")
    if cadastre_dates:
        if cadastre_dates[0] == cadastre_dates[-1]:
            bits.append(f"katastrální data {cadastre_dates[0]}")
        else:
            bits.append(f"katastrální data {cadastre_dates[0]} až {cadastre_dates[-1]}")
    date_key_labels = {
        "planning_as_of": "rozhodné datum plánování",
        "planning_dependency_as_of": "rozhodné datum plánovací závislosti",
    }
    for key, value in dates.items():
        key_text = str(key)
        if key_text in {"ruian", "vfr", "uhdp"} or key_text.startswith("cadastre_"):
            continue
        if key_text == "local_adapter_inputs":
            bits.append("místní plánovací adaptéry ověřeny kontrolním součtem")
        elif key_text in date_key_labels:
            bits.append(f"{date_key_labels[key_text]} {value}")
        else:
            bits.append("další referenční datum podle metodiky")
    return "; ".join(bits)


def territorial_stock_publication_data(context):
    """Registered buildings and dwellings by municipality part (issue #34), cached."""
    cached = getattr(context, "_territorial_stock_cache", None)
    if cached is not None:
        return cached
    if "spatial" not in context.domains:
        data = {"status": "unavailable"}
    else:
        h = context.highlights.get("spatial") or {}
        data = territorial_stock_data(
            h.get("registered_building_statistics"),
            h.get("registered_building_statistics_by_part"),
            territorial_attribute_coverage_cells(context.findings_for("spatial")),
        )
    context._territorial_stock_cache = data
    return data


def territorial_stock_csv_export(context):
    data = territorial_stock_publication_data(context)
    if data.get("status") != "available":
        return None
    return (list(TERRITORIAL_CSV_FIELDS), territorial_csv_rows(data))


def build_territorial_stock_overview_card(context):
    """Overview route to the municipality-part comparison (issue #34)."""
    if territorial_stock_publication_data(context).get("status") != "available":
        return ""
    return (
        '<article class="overview-card territorial-stock-overview-card">'
        f'<h3><a href="uzemi.html#{TERRITORIAL_STOCK_ANCHOR}">Kolik budov a bytů je '
        "v jednotlivých částech obce?</a></h3>"
        "<p>Registrované budovy podle druhu a registrované byty v každé části obce, "
        "se součtem za celou obec.</p></article>"
    )


def _stock_share_cs(value):
    """Share for the part table: never rounds a non-zero share to 0 or a partial one to 100."""
    if value is None:
        return "—"
    if value == 0 or value == 100:
        return cz_number(value, 0) + "\u00a0%"
    if value < 0.05:
        return "méně než 0,1\u00a0%"
    if value >= 99.95:
        return "více než 99,9\u00a0%"
    digits = 1 if value < 9.95 or value >= 99.5 else 0
    return cz_number(value, digits) + "\u00a0%"


def _stock_claim(context, slug, section, label, cell, unit):
    if cell["value"] is None or not cell["ids"]:
        return
    aggregate = len(cell["ids"]) > 1
    context.add_claim(
        slug, section, label, evidence_ids=cell["ids"], value=cell["value"], unit=unit,
        status=cell["status"],
        kind="spatial_aggregate" if aggregate else "finding_value",
        numeric_check=not aggregate,
    )


def build_territorial_stock_section(context, slug):
    data = territorial_stock_publication_data(context)
    if data.get("status") != "available":
        return ""
    section = "Kolik budov a bytů je v jednotlivých částech obce?"
    parts = data["parts"]
    unofficial = data.get("unofficial") or []
    unassigned = data["unassigned"]
    total = data["total"]
    reconciliation = data["reconciliation"]
    dates = data["reference_dates"]
    date_text = (
        "k " + " a ".join(publication_release.cz_date(value) for value in dates)
        if dates
        else "k neuvedenému datu"
    )
    body = []
    biggest = parts[0] if parts and parts[0]["dwelling_share"] is not None else None
    count = len(parts)
    noun = "část" if count == 1 else ("části" if 2 <= count <= 4 else "částí")
    intro = (
        f"<p>Obec má <strong>{cz_number(count, 0)} {noun} obce</strong>. Tabulka ukazuje, "
        "kolik budov a bytů v nich eviduje registr budov (RÚIAN, stav "
        f"{date_text}). "
    )
    if biggest is not None:
        intro += (
            f"Nejvíc bytů je v části <strong>{html.escape(biggest['name'])}</strong>: "
            f"{cz_number(biggest['dwellings']['value'], 0)}, tedy "
            f"{_stock_share_cs(biggest['dwelling_share'])} všech registrovaných bytů v obci. "
        )
    intro += (
        "Jde o byty zapsané v registru, ne o obydlené byty, domácnosti ani počet "
        "obyvatel.</p>"
    )
    body.append(intro)
    # Chart: registered dwellings per named part.
    charted = [part for part in parts if part["dwellings"]["value"] is not None]
    bars = []
    for part in charted:
        share = (
            f"{_stock_share_cs(part['dwelling_share'])} bytů obce · "
            if part["dwelling_share"] is not None
            else ""
        )
        bars.append(
            (
                part["name"],
                part["dwellings"]["value"],
                cz_number(part["dwellings"]["value"], 0),
                f"{share}{cz_number_or_dash(part['buildings']['value'])} budov",
                "main",
            )
        )
    if bars:
        body.append(
            chart_components.amount_chart(
                "Registrované byty podle částí obce "
                + (
                    "(počet bytů; podíl na všech registrovaných bytech v obci)"
                    if data["shares_available"]
                    else "(počet bytů)"
                ),
                bars,
            )
        )
    # Main table: one row per part, the unassigned buildings and the municipal total.
    show_missing = data["missing_by_part_available"]
    columns = [
        ("Část obce", "text"),
        ("Budovy celkem", "num"),
        ("Obytné budovy", "num"),
        ("Registrované byty", "num"),
    ]
    shares = data["shares_available"]
    if shares:
        columns.append(("Podíl na bytech obce", "num"))
    if show_missing:
        columns.append(("Budovy bez údaje o počtu bytů", "num"))
    rows = []
    units = list(parts) + list(unofficial) + ([unassigned] if unassigned else [])
    for unit in units:
        row = [
            unit["name"],
            cz_number_or_dash(unit["buildings"]["value"]),
            cz_number_or_dash(unit["residential_buildings"]["value"]),
            cz_number_or_dash(unit["dwellings"]["value"]),
        ]
        if shares:
            row.append(_stock_share_cs(unit["dwelling_share"]))
            if unit["dwelling_share"] is not None:
                context.add_claim(
                    slug, section, f"{unit['name']} – podíl na registrovaných bytech obce",
                    evidence_ids=[*unit["dwellings"]["ids"], *total["dwellings"]["ids"]],
                    value=round(unit["dwelling_share"], 4), unit="%",
                    status=unit["dwellings"]["status"], kind="spatial_share",
                    note="podíl z registrovaných bytů obce; součet částí odpovídá celku",
                    numeric_check=False,
                )
        if show_missing:
            row.append(cz_number_or_dash(unit["dwellings_missing"]["value"]))
        rows.append(row)
        name = unit["name"]
        _stock_claim(context, slug, section, f"{name} – budovy celkem", unit["buildings"], "budov")
        _stock_claim(context, slug, section, f"{name} – obytné budovy", unit["residential_buildings"], "budov")
        _stock_claim(context, slug, section, f"{name} – registrované byty", unit["dwellings"], "bytů")
        _stock_claim(context, slug, section, f"{name} – budovy bez údaje o počtu bytů", unit["dwellings_missing"], "budov")
    if total is not None:
        row = [
            "Obec celkem",
            cz_number_or_dash(total["buildings"]["value"]),
            cz_number_or_dash(total["residential_buildings"]["value"]),
            cz_number_or_dash(total["dwellings"]["value"]),
        ]
        if shares:
            row.append(_stock_share_cs(100.0))
        if show_missing:
            row.append(cz_number_or_dash(total["dwellings_missing"]["value"]))
        rows.append(row)
        _stock_claim(context, slug, section, "Obec celkem – budovy", total["buildings"], "budov")
        _stock_claim(context, slug, section, "Obec celkem – obytné budovy", total["residential_buildings"], "budov")
        _stock_claim(context, slug, section, "Obec celkem – registrované byty", total["dwellings"], "bytů")
        _stock_claim(context, slug, section, "Obec celkem – budovy bez údaje o počtu bytů", total["dwellings_missing"], "budov")
    body.append(table_html("Registrované budovy a byty podle částí obce", columns, rows))
    # Reconciliation and coverage notes.
    notes = []
    building_check = reconciliation["buildings"]
    dwelling_check = reconciliation["dwellings"]
    if building_check["status"] == "consistent" and dwelling_check["status"] == "consistent":
        notes.append(
            "Součet všech částí obce včetně budov bez uvedené části přesně odpovídá celku obce "
            f"({cz_number(building_check['total'], 0)} budov, "
            f"{cz_number(dwelling_check['total'], 0)} bytů)."
        )
    else:
        for label, check in (("budov", building_check), ("bytů", dwelling_check)):
            if check["status"] == "inconsistent":
                notes.append(
                    f"Součet částí obce ({cz_number(check['parts_sum'], 0)} {label}) se liší od "
                    f"celku obce ({cz_number(check['total'], 0)} {label}); části proto "
                    "nepokrývají celou obec přesně."
                )
            elif check["status"] == "unavailable":
                notes.append(
                    f"Součet {label} za části obce nelze ověřit proti celku obce, protože "
                    "některý údaj chybí."
                )
    if unassigned and unassigned["buildings"]["value"]:
        non_residential = unassigned["types"]["non_residential"]["value"]
        residential = unassigned["residential_buildings"]["value"]
        text = (
            f"Řádek „Bez uvedené části obce“ tvoří {cz_number(unassigned['buildings']['value'], 0)} "
            "budov, které registr nepřiřazuje k žádné části obce"
        )
        if non_residential is not None and residential is not None:
            text += (
                f"; {cz_number(non_residential, 0)} z nich jsou nebytové budovy a "
                f"{cz_number(residential, 0)} obytné"
            )
        text += ". Mezi části je nerozpočítáváme."
        notes.append(text)
    if unofficial:
        notes.append(
            f"{cz_number(len(unofficial), 0)} "
            + ("řádek" if len(unofficial) == 1 else "řádky" if len(unofficial) <= 4 else "řádků")
            + " „mimo seznam částí obce“ patří budovám, u kterých registr budov uvádí kód části "
            "obce, jenž v aktuálním seznamu částí obce chybí (registry mají různé datum). Mezi "
            "části obce je nepočítáme."
        )
    if not data["shares_available"]:
        notes.append(
            "Podíly částí na bytech obce neuvádíme, protože součet částí nelze ověřit proti "
            "celku obce."
        )
    if not show_missing:
        coverage = data["attribute_coverage"]
        all_cov = coverage.get("all_buildings")
        res_cov = coverage.get("residential_buildings")
        text = (
            "Počet bytů je součet za budovy, které ho mají v registru uvedený. Kolik budov "
            "údaj nemá, evidence po částech obce neuvádí"
        )
        if all_cov and res_cov:
            text += (
                f"; za celou obec ho má uvedený {_stock_share_cs(all_cov['value'])} všech budov a "
                f"{_stock_share_cs(res_cov['value'])} obytných budov"
            )
            evidence_cells = [all_cov, res_cov]
            for key, cell in (("všechny budovy", all_cov), ("obytné budovy", res_cov)):
                _stock_claim(
                    context, slug, section,
                    f"Budovy s uvedeným počtem bytů – {key}", cell, "%",
                )
        else:
            evidence_cells = []
        text += "."
        notes.append(text)
    else:
        evidence_cells = []
    body.append(_method_note(" ".join(notes)))
    # Exact building types per part, collapsed.
    type_columns = [("Část obce", "text")] + [
        (label, "num") for _key, label, _res in TERRITORIAL_BUILDING_TYPES
    ] + [("Budovy celkem", "num"), ("Kód části obce", "text")]
    type_rows = []
    for unit in units + ([total] if total else []):
        type_rows.append(
            [unit["name"]]
            + [
                cz_number_or_dash(unit["types"][key]["value"])
                for key, _label, _res in TERRITORIAL_BUILDING_TYPES
            ]
            + [cz_number_or_dash(unit["buildings"]["value"]), unit["code"] or "—"]
        )
        for key, label, _res in TERRITORIAL_BUILDING_TYPES:
            _stock_claim(
                context, slug, section, f"{unit['name']} – {label.lower()}",
                unit["types"][key], "budov",
            )
    body.append(
        _exact_values(
            table_html("Registrované budovy podle druhu a části obce", type_columns, type_rows),
            "Zobrazit budovy podle druhu",
        )
    )
    incomplete = [unit["name"] for unit in units if not unit["types_complete"]]
    if incomplete:
        body.append(
            _method_note(
                "U částí " + ", ".join(html.escape(name) for name in incomplete)
                + " nedávají druhy budov dohromady celkový počet, protože některý údaj chybí."
            )
        )
    body.append(
        _caveat_box(
            "Registr budov eviduje budovy a byty podle správních údajů. Registrovaný byt není "
            "obydlený byt, domácnost ani počet obyvatel a počty obyvatel podle částí obce zde "
            "neodvozujeme. Části obce nejsou totéž co katastrální území ani základní sídelní "
            "jednotky; pro ty registr budov v ověřených datech počty nečlení."
        )
    )
    ids = []
    for unit in units + ([total] if total else []):
        ids.extend(unit["buildings"]["ids"] + unit["dwellings"]["ids"])
    for cell in evidence_cells:
        ids.extend(cell["ids"])
    body.append(_evidence_note(sorted(set(ids))))
    map_link = (
        ' · <a href="mapy.html">Budovy a sídelní jednotky na mapě</a>'
        if (getattr(context, "map_data", None) or {}).get("available")
        else ""
    )
    body.append(
        f'<p class="method-note"><a href="{TERRITORIAL_STOCK_EXPORT}">Data (CSV)</a>'
        f"{map_link}</p>"
    )
    return _section(section, "".join(body), TERRITORIAL_STOCK_ANCHOR)


def build_spatial_page(context: PublicationContext):
    slug, title = DOMAIN_PAGES["spatial"]
    h = context.highlights.get("spatial") or {}
    body = [
        f"<h1>{html.escape(title)}</h1>",
        '<p class="lead">Stávající územní struktura, katastrální členění, registrované '
        "kategorie pozemků, budovy a objektivní hustota bydlení.</p>",
        _scope_box(context, "spatial"),
    ]
    body.append(
        _kpis(
            context,
            slug,
            "spatial",
            [
                ("municipality_area_m2", "Plocha obce", "m2", 0),
                ("cadastral_district_count", "Katastrální území", "ks", 0),
                ("municipality_part_count", "Části obce", "ks", 0),
                ("parcel_geometry_count", "Parcelní geometrie", "parcel", 0),
                ("registered_building_object_records", "Registrované stavební objekty", "budov", 0),
                ("vfr_registered_dwelling_count", "Registrované byty (VFR)", "bytů", 0),
                (
                    "mapped_residential_footprint_coverage_pct",
                    "Pokrytí mapovaných stop (%)",
                    "%",
                    2,
                ),
            ],
        )
    )
    body.append(
        _caveat_box(
            "Registrované katastrální kategorie pozemků nejsou fyzickým pokryvem ani skutečným "
            "využitím území. Registrované byty ve VFR nejsou obydlené byty ani počet obyvatel. "
            "Mapované stopy budov nejsou volným rozvojovým pozemkem. Zdrojová data mají různé "
            "referenční datumy; časová srovnatelnost je uvedena u vrstev."
        )
    )
    # land categories
    land_rows = []
    land_bars = []
    land_ids = []
    excluded_categories = 0
    for category in h.get("land_categories") or []:
        entries = category.get("metric_status") or {}
        area_entry = entries.get("registered_area_m2") or {}
        area = _number(category.get("registered_area_m2"))
        if area_entry.get("usable") is False or area is None:
            excluded_categories += 1
            continue
        name = str(category.get("category_name") or category.get("category_code") or "—")
        code = str(category.get("category_code") or "—")
        missing = _number(category.get("registered_area_missing_count"))
        land_rows.append(
            [
                code,
                name,
                cz_number(area, 0),
                "—" if missing is None else cz_number(missing, 0),
                status_cs(area_entry.get("status") or category.get("status")),
            ]
        )
        land_bars.append((f"{code} {name}", area, None, None, area_entry.get("status"), ""))
        if area_entry.get("evidence_id"):
            land_ids.append(area_entry["evidence_id"])
            context.add_claim(
                slug,
                "Registrované kategorie pozemků",
                f"Registrovaná výměra kategorie {code} {name}",
                evidence_ids=[area_entry["evidence_id"]],
                value=area,
                unit="m²",
                status=area_entry.get("consumption_status"),
            )
    if land_rows:
        # chart only derived from accepted values, sorted by category code for stability
        chart_rows = sorted(land_bars, key=lambda item: item[0])
        body.append(
            _section(
                "Registrované kategorie pozemků",
                _value_bars(
                "Registrovaná výměra podle kategorií "
                "pozemků v obci (m²). Kategorie jsou správní evidence, nikoli fyzický pokryv.",
                    "m²",
                    chart_rows,
                )
                + table_html(
                    "Registrované kategorie pozemků – obec",
                    [
                        ("Kód", "text"),
                        ("Kategorie", "text"),
                        ("Registrovaná výměra (m²)", "num"),
                        ("Chybějící výměra (počet)", "num"),
                        ("Stav", "text"),
                    ],
                    land_rows,
                )
                + _evidence_note(land_ids)
                + (
                    _caveat_box(
                        f"{excluded_categories} kategor(ií) nebylo možné použít kvůli "
                        "odmítnutému nebo nedostupnému stavu; jejich hodnoty nejsou zobrazeny "
                        "a nejsou nahrazeny nulou."
                    )
                    if excluded_categories
                    else ""
                )
                + _method_note(
                    "Nulová registrovaná výměra znamená pozorovanou nulu v evidenci, nikoli "
                    "nedostupný údaj; chybějící hodnoty jsou označeny pomlčkou."
                ),
            )
        )
    # building statistics
    building_rows = []
    building_ids = []
    building_fields = {
        "building_count": ("Budovy", 0),
        "dwelling_count_sum": ("Byty", 0),
        "completion_year_median": ("Medián roku dokončení", 0),
        "footprint_coverage_pct": ("Pokrytí stop (%)", 2),
    }
    for row in h.get("registered_building_statistics") or []:
        raw_group = str(row.get("residential_type") or "all")
        group = SPATIAL_BUILDING_TYPE_CS.get(raw_group, "Jiný typ objektů")
        entries = row.get("metric_status") or {}
        values = {}
        ids = []
        for field, _ in building_fields.items():
            entry = entries.get(field) or {}
            value = _number(row.get(field))
            values[field] = value if entry.get("usable") is not False else None
            if entry.get("usable") is not False and entry.get("evidence_id"):
                ids.append(entry["evidence_id"])
        building_rows.append(
            [group]
            + [
                _format_cell(values[field], digits)
                for field, (_, digits) in building_fields.items()
            ]
        )
        building_ids.extend(ids)
        for field, (label, digits) in building_fields.items():
            value = values[field]
            entry = entries.get(field) or {}
            if value is not None and entry.get("evidence_id"):
                context.add_claim(
                    slug,
                    "Registrované budovy",
                    f"{label} – typ {group}",
                    evidence_ids=[entry["evidence_id"]],
                    value=value,
                    unit="rok"
                    if field == "completion_year_median"
                    else ("%" if field.endswith("_pct") else "počet"),
                    status=entry.get("consumption_status"),
                )
    if building_rows:
        body.append(
            _section(
                "Registrované budovy a byty",
                table_html(
                    "Registrované budovy podle typu (obec)",
                    [
                        ("Typ", "text"),
                        ("Budovy", "num"),
                        ("Byty", "num"),
                        ("Medián roku dokončení", "num"),
                        ("Pokrytí stop (%)", "num"),
                    ],
                    building_rows,
                )
                + _evidence_note(sorted(set(building_ids)))
                + _caveat_box(
                    "Registry evidují budovy a byty podle správních údajů; nejde o skutečně "
                    "obydlené byty, domácnosti ani počet obyvatel. Medián roku dokončení "
                    "nevypovídá o technickém stavu."
                ),
            )
        )
    territorial_section = build_territorial_stock_section(context, slug)
    if territorial_section:
        body.append(territorial_section)
    # residential density rows
    density_rows = []
    density_ids = []
    for row in h.get("residential_density_context") or []:
        entries = row.get("metric_status") or {}
        raw_metric = str(row.get("metric") or "")
        metric = SPATIAL_DENSITY_METRIC_CS.get(raw_metric, "další ukazatel hustoty")
        raw_group = str(row.get("geographic_group") or "")
        raw_composition = str(row.get("composition") or "")
        group = SPATIAL_GROUP_CS.get(raw_group, "další seskupení")
        composition = SPATIAL_COMPOSITION_CS.get(raw_composition, "další složení")
        value_entry = entries.get("median") or entries.get("value") or {}
        if value_entry.get("usable") is False:
            continue
        value = _number(row.get("median"))
        if value is None:
            value = _number(row.get("value"))
        if value is None:
            continue
        evidence_id = value_entry.get("evidence_id")
        density_rows.append(
            [
                group,
                composition,
                metric,
                cz_number(value, 2),
                unit_cs(row.get("unit") or ""),
                status_cs(value_entry.get("status") or row.get("status")),
            ]
        )
        if evidence_id:
            density_ids.append(evidence_id)
            context.add_claim(
                slug,
                "Objektivní hustota bydlení",
                f"{metric} – {group}, {composition}",
                evidence_ids=[evidence_id],
                value=value,
                unit=row.get("unit") or "",
                status=value_entry.get("consumption_status"),
            )
    if density_rows:
        body.append(
            _section(
                "Objektivní hustota bydlení",
                table_html(
                    "Hustota bydlení podle metrik a seskupení",
                    [
                        ("Seskupení", "text"),
                        ("Složení", "text"),
                        ("Metrika", "text"),
                        ("Hodnota", "num"),
                        ("Jednotka", "text"),
                        ("Stav", "text"),
                    ],
                    density_rows[:40],
                )
                + _evidence_note(sorted(set(density_ids)))
                + _caveat_box(
                    "Hustota je vypočtená z mixu mřížkových buněk nebo sídelních jednotek; "
                    "různé denominátory (hrubá buňka versus stopa budov) nejsou zaměňovány. "
                    "Hraniční buňky mají uvedený podíl na hranici území. Hustota není "
                    "normativním limitem ani kapacitou rozvoje."
                ),
            )
        )
    dates = {}
    for candidate in (
        h.get("spatial_reference_dates"),
        h.get("resolved_source_dates"),
    ):
        if isinstance(candidate, dict) and candidate:
            dates = candidate
            break
    if dates:
        body.append(
            _method_note(
                "Referenční data zdrojů: " + html.escape(_spatial_dates_text(dates)) + "."
            )
        )
    if context.map_data.get("available"):
        body.append(f'<p><a href="{MAP_PAGE}.html">Zobrazit ověřené mapové vrstvy území</a></p>')
    return {
        "slug": slug,
        "title": title,
        "body": "".join(body),
        "summary": "Územní, katastrální a sídelní struktura, registrované kategorie a hustota bydlení.",
    }


# ---------------------------------------------------------------------- services (#47)

SERVICES_SOURCE_LABELS = {
    "school": "Rejstřík škol a školských zařízení (MŠMT)",
    "health": "Národní registr poskytovatelů zdravotních služeb (ÚZIS ČR)",
    "address": "adresní místa RÚIAN (ČÚZK)",
}
SERVICES_COUNT_NOUNS = {
    "kindergarten": ("místo mateřské školy", "místa mateřských škol", "míst mateřských škol"),
    "basic_school": ("místo základní školy", "místa základních škol", "míst základních škol"),
    "gp_adult": (
        "ordinaci praktického lékaře pro dospělé",
        "ordinace praktických lékařů pro dospělé",
        "ordinací praktických lékařů pro dospělé",
    ),
    "gp_child": (
        "ordinaci praktického lékaře pro děti",
        "ordinace praktických lékařů pro děti",
        "ordinací praktických lékařů pro děti",
    ),
    "dentist": ("zubní ordinaci", "zubní ordinace", "zubních ordinací"),
    "gynaecology": ("gynekologickou ordinaci", "gynekologické ordinace", "gynekologických ordinací"),
    "pharmacy": ("lékárnu", "lékárny", "lékáren"),
}
SERVICES_CHILD_GROUPS = {
    "kindergarten": ("preschool_3_5", "dětí ve věku 3–5 let"),
    "basic_school": ("school_6_14", "dětí ve věku 6–14 let"),
}
_CZ_ORDER = "aábcčdďeéěfghchiíjklmnňoópqrřsštťuúůvwxyýzž"


def _cz_sort_key(text):
    text = str(text).casefold()
    key = []
    index = 0
    while index < len(text):
        if text.startswith("ch", index):
            key.append(_CZ_ORDER.index("ch"))
            index += 2
            continue
        char = text[index]
        position = _CZ_ORDER.find(char)
        key.append(position if position >= 0 else 100 + ord(char))
        index += 1
    return key


def services_publication_data(context):
    """Registered schools, doctors and pharmacies by municipality part (#47), cached."""
    cached = getattr(context, "_services_cache", None)
    if cached is not None:
        return cached
    if "services" not in context.domains:
        data = {"status": "unavailable"}
    else:
        data = services_publication.services_data(context.highlights.get("services"))
        if data.get("status") == "available":
            town = str(context.town or "").casefold()
            data["parts"].sort(
                key=lambda unit: (unit["name"].casefold() != town, _cz_sort_key(unit["name"]))
            )
    context._services_cache = data
    return data


def services_csv_export(context):
    data = services_publication_data(context)
    if data.get("status") != "available":
        return None
    return (list(services_publication.CSV_FIELDS), services_publication.csv_rows(data))


def build_services_overview_card(context):
    if services_publication_data(context).get("status") != "available":
        return ""
    slug = DOMAIN_PAGES["services"][0]
    return (
        '<article class="overview-card services-overview-card">'
        f'<h3><a href="{slug}.html#{services_publication.SECTION_ANCHOR}">Jak daleko je '
        "do školy, k lékaři a do lékárny?</a></h3>"
        "<p>Registrované školy, ordinace a lékárny v jednotlivých částech obce a "
        "vzdálenost k nejbližší z nich.</p></article>"
    )


def _km_cs(metres):
    if metres is None:
        return "—"
    return cz_number(metres / 1000, 1) + "\u00a0km"


def _services_claim(context, slug, section, label, cell, unit):
    if cell["value"] is None or not cell["ids"]:
        return
    aggregate = len(cell["ids"]) > 1
    context.add_claim(
        slug, section, label, evidence_ids=cell["ids"], value=cell["value"], unit=unit,
        status=cell["status"], kind="services_aggregate" if aggregate else "finding_value",
        numeric_check=not aggregate,
    )


def _services_dates_text(dates):
    bits = []
    if dates.get("school"):
        bits.append("rejstřík škol " + publication_release.cz_date(dates["school"]))
    if dates.get("health"):
        health = dates["health"]
        if len(health) == 7:
            year, month = health.split("-")
            health = f"{int(month)}/{year}"
        else:
            health = publication_release.cz_date(health)
        bits.append("registr zdravotních služeb " + health)
    if dates.get("address"):
        bits.append("adresní místa " + publication_release.cz_date(dates["address"]))
    return "; ".join(bits)


def _services_children_context(context, slug, section, data):
    """School capacity next to scenario children counts: context, never unmet need."""
    presentation = age_composition_data(context)
    years = presentation.get("years") or []
    if presentation.get("status") != "available" or not years:
        return ""
    scenario = presentation.get("reference_scenario")
    first_year = years[0]
    horizon = _year_from_value(context.effective_horizon) or years[-1]
    last_year = horizon if horizon in years else years[-1]
    rows = []
    for key, (group_id, noun) in SERVICES_CHILD_GROUPS.items():
        total = data["capacity_totals"].get(key) or {}
        if total.get("value") is None:
            continue
        values = []
        for year in (first_year, last_year):
            value = _age_value_at(presentation, group_id, scenario, year)
            finding = _age_finding_for(context, group_id, scenario, year)
            if value is None or finding is None:
                values.append(None)
                continue
            values.append(value)
            context.add_claim(
                slug, section, f"{noun} v roce {year} (scénář {SCENARIOS_CS.get(scenario, scenario)})",
                evidence_ids=[finding["id"]], value=value, unit="osob",
                status=finding.get("consumption_status"), kind="finding_value",
                numeric_check=False,
            )
        if all(value is None for value in values):
            continue
        label = dict((k, full) for k, _c, full, _f in services_publication.SERVICE_TYPES)[key]
        rows.append(
            [
                label[0].upper() + label[1:],
                cz_number(total["value"], 0),
                cz_number_or_dash(values[0]),
                cz_number_or_dash(values[1]),
            ]
        )
    if not rows:
        return ""
    scenario_label = SCENARIOS_CS.get(scenario, scenario)
    table = table_html(
        f"Kapacita škol v obci a děti v obci na konci roku (scénář „{scenario_label}“)",
        [
            ("Druh školy", "text"),
            ("Kapacita", "num"),
            (f"Děti {first_year}", "num"),
            (f"Děti {last_year}", "num"),
        ],
        rows,
    )
    return (
        "<h3>Kapacita škol a počet dětí</h3>"
        + table
        + _method_note(
            "Kapacita je nejvyšší povolený počet dětí nebo žáků zapsaný v rejstříku škol, "
            "ne počet volných míst. Děti ve věku 3–5 a 6–14 let jsou obyvatelé obce na konci "
            f"roku {first_year} a {last_year} podle demografického scénáře "
            f"„{html.escape(scenario_label)}“; jde o podmíněný výhled, ne o předpověď. "
            "Školy navštěvují i děti z okolních obcí a ne "
            "všechny děti z obce chodí do školy v obci, takže rozdíl mezi čísly neukazuje "
            "nedostatek ani přebytek míst."
        )
    )


def build_services_page(context: PublicationContext):
    slug, title = DOMAIN_PAGES["services"]
    data = services_publication_data(context)
    body = [f"<h1>{html.escape(title)}</h1>", _scope_box(context, "services")]
    if data.get("status") != "available":
        body.append(
            _unavailable_note(
                "Ověřená data o školách, lékařích a lékárnách nejsou v této edici k dispozici."
            )
        )
        return {"slug": slug, "title": title, "body": "".join(body), "summary": title}
    section = "Školy, ordinace a lékárny podle částí obce"
    types = services_publication.SERVICE_TYPES
    full = {key: label for key, _column, label, _family in types}
    parts = data["parts"]
    municipality = data["municipality"]
    content = []
    # Intro sentence from verified counts.
    counted = [
        (key, municipality[key]["value"]) for key, *_rest in types
        if municipality[key]["value"] is not None
    ]
    count_bits = []
    for key, value in counted:
        _services_claim(context, slug, section, f"Obec – {full[key]} (registrovaná místa)", municipality[key], "míst")
        one, few, many = SERVICES_COUNT_NOUNS[key]
        noun = one if value == 1 else few if 2 <= value <= 4 else many
        count_bits.append(f"{cz_number(value, 0)}&nbsp;{noun}")
    intro = "<p>Úřední registry evidují v obci "
    intro += (", ".join(count_bits[:-1]) + " a " + count_bits[-1]) if len(count_bits) > 1 else "".join(count_bits)
    intro += ". "
    chart_key = services_publication.CHART_SERVICE
    farthest = max(
        (unit for unit in parts if unit["distances"][chart_key]["value"] is not None),
        key=lambda unit: unit["distances"][chart_key]["value"],
        default=None,
    )
    if farthest is not None:
        intro += (
            f"Nejdál k praktickému lékaři pro dospělé to má část <strong>"
            f"{html.escape(farthest['name'])}</strong>: "
            f"{_km_cs(farthest['distances'][chart_key]['value'])} vzdušnou čarou. "
        )
    intro += "Vzdálenost je vzdušná čára od středu zástavby části obce, ne délka cesty.</p>"
    content.append(intro)
    if data.get("counts_lower_bound"):
        content.append(
            '<p class="note">Některé záznamy registrů, které uvádějí tuto obec, nešlo umístit '
            "podle kódu adresy. Počty míst jsou proto nejméně uvedené hodnoty, skutečný počet "
            "může být vyšší.</p>"
        )
    # Chart: distance to the nearest general practitioner for adults.
    charted = sorted(
        (unit for unit in parts if unit["distances"][chart_key]["value"] is not None),
        key=lambda unit: -unit["distances"][chart_key]["value"],
    )
    if charted:
        content.append(
            chart_components.amount_chart(
                "Vzdálenost k nejbližšímu praktickému lékaři pro dospělé "
                "(km vzdušnou čarou od středu zástavby části obce)",
                [
                    (
                        unit["name"],
                        unit["distances"][chart_key]["value"],
                        _km_cs(unit["distances"][chart_key]["value"]),
                        "nejbližší je mimo obec"
                        if unit["outside"][chart_key]
                        else "nejbližší je v obci",
                        "main",
                    )
                    for unit in charted
                ],
            )
        )
    # Distance table: parts x service types.
    columns = [("Část obce", "text")] + [(column, "num") for _key, column, _f, _fam in types]
    rows = []
    any_outside = False
    for unit in parts:
        row = [unit["name"]]
        for key, *_rest in types:
            cell = unit["distances"][key]
            text = _km_cs(cell["value"]).replace("\u00a0km", "")
            if cell["value"] is not None and unit["outside"][key]:
                text += "*"
                any_outside = True
            row.append(text)
            _services_claim(context, slug, section, f"{unit['name']} – vzdálenost: {full[key]}", cell, "m")
        rows.append(row)
    content.append("<h3>Vzdálenost k nejbližší službě podle částí obce</h3>")
    content.append(
        table_html(
            "Km vzdušnou čarou od středu zástavby části obce k nejbližšímu registrovanému místu"
            + ("; * nejbližší místo je mimo obec" if any_outside else ""),
            columns,
            rows,
        )
    )
    content.append(
        _method_note(
            "Nejbližší místo se hledá ve všech obcích, ne jen v této, protože lidé "
            "běžně jezdí i do sousední obce. Střed zástavby je průměr poloh obytných budov "
            "vážený počtem registrovaných bytů; počet obyvatel na adresu veřejně dostupný není."
        )
    )
    # Count table, collapsed. Observed zeros stay zero.
    count_rows = []
    for unit in parts + [{"name": "Obec celkem", "counts": municipality}]:
        row = [unit["name"]]
        for key, *_rest in types:
            cell = unit["counts"][key]
            row.append(cz_number_or_dash(cell["value"]))
            if unit is not None and unit.get("code"):
                _services_claim(context, slug, section, f"{unit['name']} – {full[key]} (registrovaná místa)", cell, "míst")
        count_rows.append(row)
    content.append(
        _exact_values(
            table_html("Registrovaná místa poskytování nebo výuky podle částí obce", columns, count_rows),
            "Zobrazit počet registrovaných míst podle částí obce",
        )
    )
    # School capacity.
    facilities = data["facilities"]
    if facilities:
        cap_rows = []
        for item in facilities:
            cell = item["capacity"]
            unit_label = {"dítě": "dětí", "žák": "žáků"}.get(item["unit"], item["unit"])
            short_name = re.sub(r",\s*okres\s+[^,]+$", "", item["name"])
            short_name = re.sub(r",\s*příspěvková organizace$", "", short_name)
            cap_rows.append(
                [
                    short_name,
                    (cz_number(cell["value"], 0) + f"\u00a0{unit_label}") if cell["value"] is not None else "—",
                    ", ".join(item["part_names"]) or "—",
                ]
            )
            _services_claim(context, slug, section, f"{item['name']} – kapacita ({full[item['service_type']]})", cell, unit_label)
        for key, total in data["capacity_totals"].items():
            if total["value"] is not None:
                _services_claim(context, slug, section, f"Obec – kapacita: {full[key]}", total, "míst")
        content.append("<h3>Registrovaná kapacita škol</h3>")
        content.append(
            table_html(
                "Nejvyšší povolený počet podle rejstříku škol: děti u mateřských škol, žáci u základních",
                [("Škola", "text"), ("Kapacita", "num"), ("Části obce", "text")],
                cap_rows,
            )
        )
        shared = [item["name"] for item in facilities if len(item["part_names"]) > 1]
        if shared:
            content.append(
                _method_note(
                    "Kapacita patří celé škole. U škol s místy výuky ve více částech obce ("
                    + ", ".join(
                        html.escape(re.sub(r",\s*příspěvková organizace$", "", name))
                        for name in shared
                    )
                    + ") ji mezi části nerozdělujeme."
                )
            )
        beyond = [item["name"] for item in facilities if item["places_outside"] != 0]
        if beyond:
            content.append(
                _method_note(
                    "Tyto školy mají místa výuky i mimo obec nebo místo, které nešlo umístit: "
                    + ", ".join(
                        html.escape(re.sub(r",\s*příspěvková organizace$", "", name))
                        for name in beyond
                    )
                    + ". Jejich kapacita patří celé škole, proto ji nesčítáme do kapacity obce."
                )
            )
        content.append(_services_children_context(context, slug, section, data))
    content.append(
        _caveat_box(
            "Registrované místo neznamená, že služba skutečně funguje, kolik má lékař "
            "pacientů ani jaké má ordinační hodiny. Kapacita školy není počet volných míst. "
            "Vzdálenost vzdušnou čarou není délka ani doba cesty a nezohledňuje spádovost."
        )
    )
    dates_text = _services_dates_text(data["reference_dates"])
    content.append(
        _method_note(
            "Zdroje: " + "; ".join(SERVICES_SOURCE_LABELS.values())
            + (f". Stav dat: {html.escape(dates_text)}." if dates_text else ".")
            + " Jména poskytovatelů zdravotních služeb nezveřejňujeme, protože mohou "
            "identifikovat konkrétní lékaře."
        )
    )
    if data["unavailable_sources"]:
        content.append(
            _unavailable_note(
                "Některý registr nebyl v ověřeném běhu dostupný; odpovídající služby se "
                "nezobrazují a nejsou nahrazeny nulou."
            )
        )
    if context.map_data.get("available") and any(
        layer.get("domain") == "services" for layer in context.map_data.get("layers") or []
    ):
        content.append(f'<p><a href="{MAP_PAGE}.html">Zobrazit školy, ordinace a lékárny na mapě</a></p>')
    body.append(_section(section, "".join(content), services_publication.SECTION_ANCHOR))
    return {
        "slug": slug,
        "title": title,
        "body": "".join(body),
        "summary": "Registrované školy, ordinace a lékárny a vzdálenost k nim z částí obce.",
    }


COMMUTING_PURPOSE_COLUMNS = (
    ("work", "Do zaměstnání"),
    ("school", "Do školy"),
    ("total", "Celkem"),
    ("daily", "Z toho denně"),
)


def commuting_publication_data(context):
    """Census 2021 commuting (#46), cached on the context."""
    cached = getattr(context, "_commuting_cache", None)
    if cached is not None:
        return cached
    if "commuting" not in context.domains:
        data = {"status": "unavailable"}
    else:
        data = commuting_publication.commuting_data(context.highlights.get("commuting"))
    context._commuting_cache = data
    return data


def commuting_csv_export(context):
    data = commuting_publication_data(context)
    if data.get("status") != "available":
        return None
    return (list(commuting_publication.CSV_FIELDS), commuting_publication.csv_rows(data))


def population_peers_publication_data(context):
    """Population comparison with similar-sized municipalities (#41), cached."""
    cached = getattr(context, "_population_peers_cache", None)
    if cached is not None:
        return cached
    if "population-peers" not in context.domains:
        data = {"status": "unavailable"}
    else:
        data = population_peers_publication.peers_data(
            context.highlights.get("population-peers")
        )
    context._population_peers_cache = data
    return data


def population_peers_csv_export(context):
    data = population_peers_publication_data(context)
    if data.get("status") != "available":
        return None
    return (
        list(population_peers_publication.CSV_FIELDS),
        population_peers_publication.csv_rows(data, context.code, context.town),
    )


def _peers_claim(context, slug, section, label, cell, unit):
    if cell["value"] is None or not cell["ids"]:
        return
    context.add_claim(
        slug, section, label, evidence_ids=cell["ids"], value=cell["value"], unit=unit,
        status=cell["status"],
    )


def build_population_peers_section(context, slug):
    data = population_peers_publication_data(context)
    if data.get("status") != "available":
        return ""
    module = population_peers_publication
    section = "Jak si obec vede proti podobně velkým obcím v okolí?"
    selection = data["selection"]
    count = data["count"]
    years = data["years"]
    first, last = years[0], years[-1]
    band_range = selection.get("population_band") or []
    radius = _number(selection.get("effective_radius_km"))
    baseline_year = selection.get("baseline_year") or first
    _peers_claim(context, slug, section, "Počet srovnávacích obcí", count, "obcí")
    intro = (
        f"Obec srovnáváme s <strong>{cz_number(count['value'], 0)}</strong> "
        f"{'obcí' if count['value'] == 1 else 'obcemi'}, "
        f"které měly v roce {html.escape(str(baseline_year))} podobný počet obyvatel"
    )
    if len(band_range) == 2 and None not in band_range:
        intro += f" ({cz_number(band_range[0], 0)}–{cz_number(band_range[1], 0)})"
    if radius is not None:
        intro += f" a leží do {cz_number(radius, 0)} km"
    intro += ". Výběr obcí je po celé období stejný."
    content = [f"<p>{intro}</p>"]
    index = next((m for m in data["metrics"] if m["key"] == "population_index"), None)
    if index is not None:
        cells = index["rows"][-1]["cells"]
        focus, median = cells["focus_value"], cells["peer_median"]
        if focus["value"] is not None and median["value"] is not None:
            content.append(
                f"<p>V roce {last} měla obec <strong>{cz_number(focus['value'], 1)} %</strong> "
                f"počtu obyvatel z roku {first}, typická srovnávací obec (medián) "
                f"<strong>{cz_number(median['value'], 1)} %</strong>.</p>"
            )
    has_band = any(
        row["statistics"] == "distribution" for metric in data["metrics"] for row in metric["rows"]
    )
    peer_codes = [member["code"] for member in data["members"]] if data["named_peers"] else []
    indicators = {}
    for metric in data["metrics"]:
        rows = metric["rows"]
        values = {context.code: [row["cells"]["focus_value"]["value"] for row in rows]}
        for code in peer_codes:
            values[code] = [
                (row["peer_values"].get(code) or {}).get("value") for row in rows
            ]
        variant = _variant(values, {}, years, metric["unit"], metric["digits"], groups=False)
        if has_band:
            variant["bands"] = {
                module.GROUP: {
                    "median": [row["cells"]["peer_median"]["value"] for row in rows],
                    "q1": [row["cells"]["peer_p25"]["value"] for row in rows],
                    "q3": [row["cells"]["peer_p75"]["value"] for row in rows],
                    "n": [
                        row["peer_members"] or 0 if row["statistics"] == "distribution" else 0
                        for row in rows
                    ],
                }
            }
        indicators[metric["key"]] = {
            "label": metric["label"],
            "zero": metric["key"] != "population_index",
            "variants": {"abs": variant},
        }
    names = {member["code"]: member["name"] for member in data["members"]}
    dataset = {
        "years": years,
        "entities": {context.code: context.town, **{code: names[code] for code in peer_codes}},
        "featured": [context.code, *peer_codes],
        "highlight": context.code,
        "dims": [{"id": "unit", "label": "Jednotka", "options": [["abs", "Hodnota"]]}],
        "groups": {
            module.GROUP: {"label": "Podobně velké obce v okolí", "short": "podobné obce"}
        }
        if has_band
        else {},
        "source": "Ověřený běh srovnání s podobně velkými obcemi; ČSÚ, ČÚZK",
        "indicators": indicators,
    }
    context.page_datasets.setdefault(slug, {})[module.DATASET] = dataset
    content.append(
        _explorer_block(
            context,
            slug,
            module.DATASET,
            dataset,
            "Obec a podobně velké obce v okolí",
            "Obec",
            evidence_ids=count["ids"],
            source_reference="upstream:population-peers:peer_comparison.csv",
            band=module.GROUP if has_band else None,
        )
    )
    if has_band:
        content.append(
            "<p>Pásmo v grafu je prostřední polovina srovnávacích obcí, čára v něm medián.</p>"
        )
    tables = []
    for metric in data["metrics"]:
        unit = metric["unit"]
        digits = metric["digits"]
        columns = [
            ("Rok", "num"),
            (context.town, "num"),
            ("25. percentil", "num"),
            ("Medián", "num"),
            ("75. percentil", "num"),
            ("Obcí s hodnotou", "num"),
        ] + [(names[code], "num") for code in peer_codes]
        table_rows = []
        for row in metric["rows"]:
            cells = row["cells"]
            line = [row["year"]]
            for field, label in (
                ("focus_value", context.town),
                ("peer_p25", "25. percentil srovnávacích obcí"),
                ("peer_median", "Medián srovnávacích obcí"),
                ("peer_p75", "75. percentil srovnávacích obcí"),
            ):
                cell = cells[field]
                line.append(_format_cell(cell["value"], digits))
                _peers_claim(
                    context, slug, section, f"{metric['label']} – {label} ({row['year']})",
                    cell, unit,
                )
            line.append(_format_cell(row["peer_members"], 0))
            for code in peer_codes:
                cell = row["peer_values"].get(code) or {"value": None, "ids": []}
                line.append(_format_cell(cell["value"], digits))
                _peers_claim(
                    context, slug, section,
                    f"{metric['label']} – {names[code]} ({row['year']})", cell, unit,
                )
            table_rows.append(line)
        tables.append(
            table_html(f"{metric['label']} – obec a srovnávací obce", columns, table_rows)
        )
    count_label = _cz_count(len(tables), "ukazatel", "ukazatele", "ukazatelů")
    content.append(
        _exact_values("".join(tables), f"Zobrazit přesné hodnoty srovnání ({count_label})")
    )
    change = data["focus_territorial_change_year"]
    visible = "Srovnání popisuje okolí obce, nevysvětluje příčiny a srovnávací obce nejsou cílem."
    if change:
        visible = (
            f"{_territory_text(data, change)}, hodnoty kolem tohoto roku proto nejsou "
            "plně srovnatelné. " + visible
        )
    content.append(_method_note(visible))
    notes = [
        "Míry jsou přepočtené na 1 000 obyvatel ke středu roku, aby šly srovnat obce různé "
        "velikosti; index počtu obyvatel je vztažen k prvnímu roku období. Vzdálenost je "
        "vzdušná mezi definičními body obcí.",
        "Medián a kvartily ukazujeme jen tehdy, když má hodnotu dost srovnávacích obcí; "
        "jinak jsou uvedené hodnoty jednotlivých obcí.",
    ]
    exclusions = data["exclusion_counts"]
    changed = exclusions.get("territorial_change_in_window")
    unverified = sum(
        exclusions.get(reason) or 0
        for reason in ("area_unavailable_in_window", "missing_from_territory_register_in_window")
    )
    if changed:
        notes.append(
            "Jinak vhodné obce vyřazené kvůli změně území v období: "
            f"{cz_number(changed, 0)}."
        )
    if unverified:
        notes.append(
            "Jinak vhodné obce vyřazené, protože jejich území v období nešlo ověřit: "
            f"{cz_number(unverified, 0)}."
        )
    notes.append(
        "Sčítání lidu 2001, 2011 a 2021 přepočítala počty obyvatel všech obcí, což se "
        "projevuje v indexu u obce i u srovnávacích obcí."
    )
    member_rows = [
        [
            html.escape(member["name"]),
            html.escape(member["district"]),
            _format_cell(member["distance_km"], 1),
            _format_cell(member["baseline_population"], 0),
        ]
        for member in data["members"]
    ]
    method = "<p>" + " ".join(notes) + "</p>"
    if member_rows:
        method += table_html(
            "Srovnávací obce",
            [
                ("Obec", "text"),
                ("Okres", "text"),
                ("Vzdálenost (km)", "num"),
                (f"Obyvatel {baseline_year}", "num"),
            ],
            member_rows,
        )
    content.append(_exact_values(method, "Jak jsou srovnávací obce vybrané"))
    return _section(section, "".join(content), anchor=module.SECTION_ANCHOR)


MAP_CARD_GROUPS = (
    (("plan", "housing", "capacity"), "územní plán"),
    (("soil_protection",), "ochrana půdy"),
    (("flood_primary", "flood_secondary"), "záplavová území"),
    (("services",), "školy, lékaři a lékárny"),
    (("other_constraints",), "ochrana přírody a další omezení"),
)


def build_map_overview_card(context):
    """Overview card naming what the interactive map actually shows."""
    map_data = getattr(context, "map_data", None) or {}
    if not map_data.get("available"):
        return ""
    groups = {layer.get("ui_group") for layer in map_data.get("layers") or []}
    shown = [label for keys, label in MAP_CARD_GROUPS if groups.intersection(keys)]
    text = (
        "Interaktivní mapa obce: " + ", ".join(shown) + ". Vrstvy jde zapínat a kombinovat."
        if shown
        else "Interaktivní mapa ověřených vrstev obce."
    )
    return (
        '<article class="overview-card map-overview-card">'
        f'<h3><a href="{MAP_PAGE}.html#geo-map">Mapa: kde se v obci co nachází?</a></h3>'
        f"<p>{html.escape(text)}</p></article>"
    )


def build_commuting_overview_card(context):
    data = commuting_publication_data(context)
    if data.get("status") != "available":
        return ""
    net = data["net"]["total"]["value"]
    text = "Kolik lidí z obce dojíždí za prací a do školy, kam, a kolik jich do obce přijíždí."
    if net is not None:
        text = (
            f"Při sčítání 2021 do obce přijíždělo o {cz_number(abs(net), 0)} lidí "
            + ("více" if net > 0 else "méně")
            + " než z ní odjíždělo do jiných obcí."
            if net
            else "Při sčítání 2021 do obce přijíždělo stejně lidí, kolik z ní odjíždělo."
        )
    return (
        '<article class="overview-card commuting-overview-card">'
        f'<h3><a href="{commuting_publication.PAGE_SLUG}.html#'
        f'{commuting_publication.SECTION_ANCHOR}">Kam se dojíždí do práce a do školy?</a></h3>'
        f"<p>{html.escape(text)}</p></article>"
    )


def _commuting_claim(context, slug, section, label, cell):
    if cell["value"] is None or not cell["ids"]:
        return
    aggregate = len(cell["ids"]) > 1
    context.add_claim(
        slug, section, label, evidence_ids=cell["ids"], value=cell["value"], unit="osob",
        status=cell["status"], kind="commuting_aggregate" if aggregate else "finding_value",
        numeric_check=not aggregate,
    )


def _commuting_row(context, slug, section, label, cells, *, signed=False):
    row = [label]
    for purpose, column in COMMUTING_PURPOSE_COLUMNS:
        cell = cells[purpose]
        if cell["value"] is None:
            row.append("—")
            continue
        row.append(cz_number(cell["value"], 0, signed=signed))
        _commuting_claim(context, slug, section, f"{label} – {column.lower()}", cell)
    return row


def _commuting_flow_block(context, slug, section, data, direction):
    items = data["flows"][direction]
    if not items:
        return ""
    top = items[: commuting_publication.TOP_FLOWS]
    if direction == "outbound":
        heading = "Kam obyvatelé nejčastěji vyjíždějí"
        caption = "Obyvatelé obce pracující nebo studující v jiné obci, nejčastější cíle"
        first = "Obec, kam vyjíždějí"
    else:
        heading = "Odkud lidé do obce nejčastěji přijíždějí"
        caption = "Lidé z jiných obcí pracující nebo studující v obci, nejčastější obce bydliště"
        first = "Obec bydliště"
    bars, rows = [], []
    for item in top:
        total = item["cells"]["total"]["value"]
        label = item["name"] + (f" ({item['district']})" if item["district"] and item["district"] != item["name"] else "")
        if total is not None:
            bars.append((label, total, cz_number(total, 0), "", "main"))
        rows.append(_commuting_row(context, slug, section, label, item["cells"]))
    rest = data["rest"][direction]
    if rest["count"]:
        rows.append(
            _commuting_row(
                context, slug, section, f"Ostatní obce ({cz_number(rest['count'], 0)})", rest["cells"]
            )
        )
    columns = [(first, "text")] + [(column, "num") for _purpose, column in COMMUTING_PURPOSE_COLUMNS]
    return (
        f"<h3>{heading}</h3>"
        + chart_components.amount_chart(
            f"{html.escape(caption)} (zaměstnaní, žáci a studenti celkem)", bars
        )
        + _exact_values(table_html(caption, columns, rows), "Zobrazit přesné počty")
    )


def build_commuting_page(context: PublicationContext):
    slug, title = DOMAIN_PAGES["commuting"]
    data = commuting_publication_data(context)
    body = [f"<h1>{html.escape(title)}</h1>", _scope_box(context, "commuting")]
    if data.get("status") != "available":
        body.append(
            _unavailable_note("Ověřená data o dojížďce nejsou v této edici k dispozici.")
        )
        return {"slug": slug, "title": title, "body": "".join(body), "summary": title}
    section = "Dojížďka do práce a do školy při sčítání 2021"
    outbound, inbound, net = data["outbound"], data["inbound"], data["net"]
    content = []
    total = outbound["all"]["total"]
    local = commuting_publication._sum(
        [outbound["at_home"]["total"], outbound["within_municipality"]["total"]]
    )
    leaving = outbound["other_municipality"]["total"]
    arriving = inbound["total"]
    balance = net["total"]
    intro = []
    if total["value"] is not None:
        _commuting_claim(context, slug, section, "Zaměstnaní, žáci a studenti s bydlištěm v obci", total)
        intro.append(
            f"Při sčítání 26. 3. 2021 bydlelo v obci <strong>{cz_number(total['value'], 0)}</strong> "
            "zaměstnaných, žáků a studentů."
        )
    if local["value"] is not None and leaving["value"] is not None:
        _commuting_claim(context, slug, section, "Pracující nebo studující přímo v obci", local)
        _commuting_claim(context, slug, section, "Vyjíždějící do jiných obcí", leaving)
        intro.append(
            f"{cz_number(local['value'], 0)} z nich pracovalo nebo studovalo přímo v obci "
            f"a {cz_number(leaving['value'], 0)} vyjíždělo do jiné obce v Česku."
        )
    if arriving["value"] is not None and balance["value"] is not None:
        _commuting_claim(context, slug, section, "Přijíždějící z jiných obcí", arriving)
        _commuting_claim(context, slug, section, "Saldo dojížďky mezi obcemi", balance)
        if balance["value"] > 0:
            verdict = (
                "Do obce tedy přijíždělo víc lidí, než z ní odjíždělo: obec je pro okolí "
                "spíš místem práce a škol."
            )
        elif balance["value"] < 0:
            verdict = (
                "Z obce tedy odjíždělo víc lidí, než do ní přijíždělo: část obyvatel "
                "pracuje nebo studuje jinde."
            )
        else:
            verdict = "Příjezdy a odjezdy byly vyrovnané."
        intro.append(
            f"Naopak <strong>{cz_number(arriving['value'], 0)}</strong> lidí z jiných obcí do obce "
            f"dojíždělo (saldo {cz_number(balance['value'], 0, signed=True)}). {verdict}"
        )
    if intro:
        content.append("<p>" + " ".join(intro) + "</p>")
    # Where residents work or study.
    columns = [("Kde pracují nebo studují", "text")] + [
        (column, "num") for _purpose, column in COMMUTING_PURPOSE_COLUMNS
    ]
    rows = [
        _commuting_row(context, slug, section, label, outbound[key])
        for key, label in commuting_publication.CATEGORIES
    ]
    content.append("<h3>Kde obyvatelé pracují a studují</h3>")
    content.append(
        table_html(
            "Zaměstnaní, žáci a studenti s bydlištěm v obci podle místa práce nebo školy",
            columns,
            rows,
        )
    )
    content.append(
        _method_note(
            "„Z toho denně“ jsou lidé, kteří uvedli, že do práce nebo školy jezdí denně. "
            "U práce z domova, bez stálého pracoviště a u nezjištěného místa sčítání denní "
            "dojížďku neuvádí, proto je tam pomlčka."
        )
    )
    # Balance.
    content.append("<h3>Příjezdy a odjezdy</h3>")
    content.append(
        table_html(
            "Dojížďka mezi obcí a jinými obcemi v Česku",
            [("Směr", "text")] + [(column, "num") for _purpose, column in COMMUTING_PURPOSE_COLUMNS],
            [
                _commuting_row(context, slug, section, "Odjíždějí do jiných obcí", outbound["other_municipality"]),
                _commuting_row(context, slug, section, "Přijíždějí z jiných obcí", inbound),
                _commuting_row(context, slug, section, "Saldo (příjezdy minus odjezdy)", net, signed=True),
            ],
        )
    )
    content.append(_commuting_flow_block(context, slug, section, data, "outbound"))
    content.append(_commuting_flow_block(context, slug, section, data, "inbound"))
    content.append(
        _caveat_box(
            "Údaje platí k 26. 3. 2021 a mohly je ovlivnit pandemická opatření. Počítají lidi "
            "podle bydliště, ne pracovní místa ani místa ve školách. Lidé, kteří bydlí v "
            "zahraničí a do obce dojíždějí, ve sčítání nejsou. Dojížďka sama nevysvětluje, "
            "proč se lidé stěhují."
        )
    )
    note = (
        "Zdroj: Český statistický úřad, Sčítání lidu, domů a bytů 2021, otevřená data "
        "„Dojížďka mezi obcemi“."
    )
    if data["reconciled"]:
        note += " Součty souhlasí s tabulkou sčítání podle místa pracoviště a školy."
    else:
        note += " Součty se nepodařilo ověřit proti tabulce sčítání podle místa pracoviště a školy."
    content.append(_method_note(note))
    body.append(_section(section, "".join(content), commuting_publication.SECTION_ANCHOR))
    return {
        "slug": slug,
        "title": title,
        "body": "".join(body),
        "summary": "Kam obyvatelé dojíždějí do práce a do školy a kolik lidí do obce přijíždí.",
    }


def transport_publication_data(context):
    """Scheduled public-transport connections (#55), cached on the context."""
    cached = getattr(context, "_transport_cache", None)
    if cached is not None:
        return cached
    if "transport" not in context.domains:
        data = {"status": "unavailable"}
    else:
        data = transport_publication.transport_data(context.highlights.get("transport"))
    context._transport_cache = data
    return data


def transport_csv_export(context):
    data = transport_publication_data(context)
    if data.get("status") != "available":
        return None
    return (list(transport_publication.CSV_FIELDS), transport_publication.csv_rows(data))


def _cz_day(text):
    try:
        day = date.fromisoformat(str(text))
    except ValueError:
        return str(text or "")
    weekdays = ("pondělí", "úterý", "středa", "čtvrtek", "pátek", "sobota", "neděle")
    return f"{weekdays[day.weekday()]} {day.day}. {day.month}. {day.year}"


def _cz_date(text):
    try:
        day = date.fromisoformat(str(text))
    except ValueError:
        return str(text or "")
    return f"{day.day}. {day.month}. {day.year}"


def build_transport_overview_card(context):
    data = transport_publication_data(context)
    if data.get("status") != "available" or not data["destinations"]:
        return ""
    first = data["destinations"][0]
    part = data["main_part"]
    row = transport_publication.find_leading(data, "working", "to", first["code"])
    cell = row["cells"]["connections"] if row else {"value": None}
    text = "Kolik spojů autobusem a vlakem jede z obce do okolních měst a zpět."
    if cell["value"] is not None:
        text = (
            "Ve všední den jede podle jízdního řádu "
            + (f"z části {part['name']} " if part else "")
            + f"do obce {first['name']} "
            f"{cz_number(cell['value'], 0)} spojení."
        )
        text += transport_publication.incomplete_sentence(row)
    return (
        '<article class="overview-card transport-overview-card">'
        f'<h3><a href="{transport_publication.PAGE_SLUG}.html#'
        f'{transport_publication.SECTION_ANCHOR}">Jak se odsud dostanu veřejnou dopravou?</a>'
        f"</h3><p>{html.escape(text)}</p></article>"
    )


def _transport_value(context, slug, section, label, cell, metric):
    if cell["value"] is None:
        return "—"
    if metric in {"first_departure", "last_departure"}:
        shown, unit = transport_publication.hhmm(cell["value"]), "minut od půlnoci"
    elif metric == "shortest_minutes":
        shown, unit = transport_publication.duration(cell["value"]), "minut"
    else:
        shown, unit = cz_number(cell["value"], 0), "spojení"
    if cell["ids"]:
        context.add_claim(
            slug, section, label, evidence_ids=cell["ids"], value=cell["value"], unit=unit,
            status=cell["status"],
        )
    return shown


TRANSPORT_COLUMNS = (
    ("connections", "Kolikrát denně"),
    ("direct", "Bez přestupu"),
    ("shortest_minutes", "Nejrychleji"),
    ("near_fastest", "Nejvýš o 10 min déle"),
    ("slower", "O 10–30 min déle"),
    ("much_slower", "O víc než 30 min déle"),
    ("first_departure", "První odjezd"),
    ("last_departure", "Poslední odjezd"),
)
TRANSPORT_BANDS = (
    ("near_fastest", "near", "podobně rychle jako nejrychlejší (nejvýš o 10 minut déle)",
     "podobně rychle"),
    ("slower", "slower", "o 10 až 30 minut déle", "o 10–30 min déle"),
    ("much_slower", "much", "o víc než 30 minut déle", "o víc než 30 min déle"),
)


def _transport_bars(items):
    """One bar per row: its length is the number of journeys, its parts their duration.

    Every number is also in the exact table; the bar itself is hidden from screen readers.
    """
    totals = [row["cells"]["connections"]["value"] or 0 for _label, row in items if row]
    if not max(totals, default=0):
        return ""
    domain = chart_components.bar_domain(totals)
    rows = []
    for label, row in items:
        note = transport_publication.row_note(row)
        cells = row["cells"] if row else {}
        total = cells["connections"]["value"] if cells else None
        if not total:
            rows.append(
                chart_components.bar_row(label, "", note or "údaj není k dispozici", muted=True)
            )
            continue
        marks, words, start = [], [], 0
        for metric, kind, _text, short in TRANSPORT_BANDS:
            value = cells[metric]["value"]
            if value:
                marks.append((start, start + value, kind))
                words.append(f"{cz_number(value, 0)}× {short}")
                start += value
        fastest = transport_publication.duration(cells["shortest_minutes"]["value"])
        rows.append(
            chart_components.bar_row(
                label,
                chart_components.bar_line(marks, f"{cz_number(total, 0)}× denně", domain),
                "; ".join(part for part in (f"nejrychleji {fastest}", ", ".join(words), note) if part),
            )
        )
    legend = [(kind, text) for _metric, kind, text, _short in TRANSPORT_BANDS]
    return chart_components.bar_legend(legend) + chart_components.bar_list(rows, 10)


def _transport_day_label(label, day):
    text = _cz_day(day)
    return text if text.startswith(label) else f"{label} {text}"


def _transport_table(context, slug, section, data, caption, first_column, items):
    """items: (row label, connection row or None)."""
    columns = [(first_column, "text")] + [
        (label, "text" if metric in {"first_departure", "last_departure", "shortest_minutes"}
         else "num")
        for metric, label in TRANSPORT_COLUMNS
    ]
    rows = []
    for label, row in items:
        note = transport_publication.row_note(row)
        cells = [f"{label} – {note}" if note else label]
        for metric, column in TRANSPORT_COLUMNS:
            cell = row["cells"][metric] if row else {"value": None, "ids": []}
            cells.append(
                _transport_value(context, slug, section, f"{label} – {column.lower()}", cell,
                                 metric)
            )
        rows.append(cells)
    return table_html(caption, columns, rows)


def build_transport_page(context: PublicationContext):
    slug, title = DOMAIN_PAGES["transport"]
    data = transport_publication_data(context)
    body = [f"<h1>{html.escape(title)}</h1>", _scope_box(context, "transport")]
    if data.get("status") != "available" or not data["destinations"]:
        body.append(
            _unavailable_note("Ověřená data o spojích veřejné dopravy nejsou v této edici k dispozici.")
        )
        return {"slug": slug, "title": title, "body": "".join(body), "summary": title}
    section = "Spojení veřejnou dopravou podle jízdních řádů"
    days = data["days"]
    content = []
    first = data["destinations"][0]
    part = data["main_part"]
    origin = f"z části {part['name']}" if part else "z obce"
    sentences = []
    for day_type, opening in (
        ("working", f"Ve všední den ({_cz_day(days.get('working'))})"),
        ("sunday", f"V neděli {_cz_date(days.get('sunday'))}"),
    ):
        head = transport_publication.find_leading(data, day_type, "to", first["code"])
        if not head or head["cells"]["connections"]["value"] is None:
            if part:
                note = transport_publication.row_note(head) or "údaj není k dispozici"
                sentences.append(
                    f"{opening}: počet cest {html.escape(origin)} do obce "
                    f"{html.escape(first['name'])} neuvádíme ({note})."
                )
            continue
        cells = head["cells"]
        label = (
            (f"{origin} " if part else "")
            + f"do {first['name']} – {transport_publication.DAY_LABELS[day_type]}"
        )
        total = _transport_value(
            context, slug, section, f"Cesty {label}", cells["connections"], "connections"
        )
        sentence = (
            f"{opening} je to <strong>{total}krát</strong>."
            if any("můžete vyrazit" in item for item in sentences)
            else f"{opening} můžete vyrazit autobusem nebo vlakem {html.escape(origin)} do obce "
            f"{html.escape(first['name'])} <strong>{total}krát</strong>."
        )
        if cells["shortest_minutes"]["value"] is not None:
            fastest = _transport_value(
                context, slug, section, f"Nejrychlejší cesta {label}",
                cells["shortest_minutes"], "shortest_minutes",
            )
            near = _transport_value(
                context, slug, section, f"Podobně rychlé cesty {label}",
                cells["near_fastest"], "near_fastest",
            )
            sentence += (
                f" Nejrychlejší cesta trvá {fastest}, podobně rychlých (nejvýš o 10 minut "
                f"delších) je včetně ní {near}."
            )
        sentence += transport_publication.incomplete_sentence(head)
        sentences.append(sentence)
    if sentences:
        content.append(f"<p>{' '.join(sentences)}</p>")
    if part and any("krát</strong>" in item for item in sentences):
        content.append(
            f"<p>Tato čísla platí pro největší část obce ({html.escape(part['name'])}). "
            "Srovnání všech částí je níže na stránce.</p>"
        )
    content.append(
        "<p>Počítáme, kolikrát za den můžete vyrazit a dojet do cíle přímo nebo s jedním "
        "přestupem. Ne každá cesta je ale stejně dobrá. Čím delší je pruh, tím víckrát se dá "
        "vyrazit. Barvy ukazují, o kolik déle cesta trvá než ta nejrychlejší toho dne, i s "
        "čekáním na přestup.</p>"
    )
    for day_type in ("working", "sunday"):
        label = transport_publication.DAY_LABELS[day_type]
        for direction, heading, first_column in (
            ("to", f"{origin[0].upper()}{origin[1:]} do okolních měst", "Cíl"),
            ("from", "Z okolních měst zpět do "
             + (f"části {part['name']}" if part else "obce"), "Odkud"),
        ):
            items = []
            for destination in data["destinations"]:
                role = transport_publication.ROLE_LABELS.get(destination["role"], "")
                items.append((
                    f"{destination['name']} ({role})" if role else destination["name"],
                    transport_publication.find_leading(
                        data, day_type, direction, destination["code"]
                    ),
                ))
            caption = f"{heading} – {_transport_day_label(label, days.get(day_type))}"
            block = _transport_table(context, slug, section, data, caption, first_column, items)
            if direction == "to":
                content.append(f"<h3>{html.escape(heading)} ({label})</h3>")
                content.append(_transport_bars(items))
                content.append(_exact_values(block, "Zobrazit přesné údaje a odjezdy"))
            else:
                content.append(_exact_values(block, f"{html.escape(heading)} ({label})"))
    # Municipality parts.
    parts = sorted(
        {(row["origin_code"], row["origin_name"]) for row in data["rows"]
         if row["origin_type"] == "part"},
        key=lambda item: item[1],
    )
    if parts:
        content.append(f"<h3>Z jednotlivých částí obce do obce {html.escape(first['name'])}</h3>")
        content.append(
            "<p>Počítáme jen zastávky a stanice, které leží přímo v dané části obce. "
            "Poznámku „neúplné údaje“ má část, u které některou stanici nebo zastávku nejde "
            "přiřadit a počet by se s ní změnil.</p>"
        )
        if not part and transport_publication.part_exceeds_municipality(data):
            content.append(
                "<p>Část obce může mít víc cest než celá obec. Není to chyba: když z jedné "
                "zastávky jede autobus v 8:00 a z jiné v 8:10 a oba dojedou ve stejnou dobu, za "
                "celou obec počítáme jen ten pozdější.</p>"
            )
        for day_type in ("working", "sunday"):
            label = transport_publication.DAY_LABELS[day_type]
            caption = f"Z částí obce do obce {first['name']} – {_transport_day_label(label, days.get(day_type))}"
            items = [
                (name, transport_publication.find(data, day_type, "to", "part", code, first["code"]))
                for code, name in parts
            ]
            block = _transport_table(context, slug, section, data, caption, "Část obce", items)
            content.append(f"<h4>{html.escape(_transport_day_label(label, days.get(day_type)))}</h4>")
            content.append(_transport_bars(items))
            content.append(_exact_values(block, "Zobrazit přesné údaje a odjezdy"))
        others = data["destinations"][1:]
        for destination in others:
            for day_type in ("working", "sunday"):
                label = transport_publication.DAY_LABELS[day_type]
                caption = (
                    f"Z částí obce do obce {destination['name']} – "
                    f"{_transport_day_label(label, days.get(day_type))}"
                )
                items = [
                    (name, transport_publication.find(
                        data, day_type, "to", "part", code, destination["code"]))
                    for code, name in parts
                ]
                content.append(_exact_values(
                    _transport_table(context, slug, section, data, caption, "Část obce", items),
                    f"Z částí obce do obce {html.escape(destination['name'])} ({label})",
                ))
    notes = []
    coverage = data["coverage"]
    invalid = sorted({line for item in coverage.values()
                      for line in item.get("bus_lines_not_valid_on_day") or []})
    if invalid:
        notes.append(
            f"{len(invalid)} autobusových linek, které obcí nebo cíli projíždějí, v daný den "
            "nemá platný jízdní řád. Jejich spoje nejsou započítané, počty jsou proto nejmenší "
            "možné."
        )
    if data.get("excluded_journeys"):
        notes.append(
            f"{data['excluded_journeys']} spojů má v jízdním řádu nesouvislé časy a nejsou "
            "započítané."
        )
    if data["rail_status"] != "available":
        notes.append("Jízdní řád železnice nebo seznam stanic nebyl k dispozici, vlaky chybí.")
    if data["stations_with_unmatched_names"]:
        notes.append(
            "Některá zastavení vlaků chybí, protože se název stanice v jízdním řádu neshoduje "
            "s úředním seznamem stanic."
        )
    if data["stations_not_assigned"]:
        notes.append(
            "Tyto stanice s vlaky leží na hranici obcí nebo jejich částí a nejde je "
            "jednoznačně přiřadit: "
            + ", ".join(html.escape(name) for name in data["stations_not_assigned"])
            + ". Údaje, které by se s nimi změnily, označujeme jako neúplné."
        )
    if data["stops_without_part"]:
        notes.append(
            f"{data['stops_without_part']} zastávek v obci nejde přiřadit k části obce. "
            + (
                "Do spojení z jednotlivých částí se nepočítají."
                if part
                else "Do spojení z obce se počítají, do spojení z jednotlivých částí ne."
            )
        )
    content.append(
        _caveat_box(
            "Čísla ukazují, co jede podle jízdního řádu v jeden vybraný všední den a jednu "
            "neděli. Neříkají nic o zpoždění, obsazenosti, ceně jízdenky ani o tom, jak daleko "
            "je to na zastávku. Přestup počítáme nejméně 3 minuty na stejné zastávce a 10 minut "
            "mezi zastávkami a stanicemi jedné obce, bez ohledu na skutečnou docházkovou "
            "vzdálenost. Omezení nástupu a výstupu u dálkových autobusů nejsou zohledněna."
            + (" " + " ".join(notes) if notes else "")
        )
    )
    content.append(
        _method_note(
            "Zdroj: Ministerstvo dopravy, Celostátní informační systém o jízdních řádech (CIS "
            f"JŘ), export ze dne {_cz_date(data.get('export_date'))}: autobusové linky (JDF a NeTEx) a "
            "celostátní jízdní řád železnice (NeTEx) včetně změn. Polohy železničních stanic "
            "z číselníku SR70 Správy železnic. Obec stanice určujeme podle katastrálního "
            "území, části obce podle katastrálních území a adresních míst RÚIAN. Cestu "
            "nepočítáme, když se dá vyrazit později a dojet stejně brzy nebo dřív. Zastávky, "
            "které nejde jednoznačně přiřadit k obci, se nepoužívají."
            + (
                " Data ke stažení obsahují i počty za celou obec. Ty vybírají nejvýhodnější "
                "odjezd z kterékoli zastávky v obci, takže nemusí platit pro žádnou z jejích "
                "částí."
                if part
                else ""
            )
        )
    )
    body.append(_section(section, "".join(content), transport_publication.SECTION_ANCHOR))
    return {
        "slug": slug,
        "title": title,
        "body": "".join(body),
        "summary": "Kolik spojů autobusem a vlakem jede z obce a jejích částí do okolních měst.",
    }


def _territory_text(data, year):
    """A change of the territory is stated only when the areas prove it."""
    if data.get("focus_territorial_change_reason") == "territorial_change_in_window":
        return f"Území obce se v roce {year} změnilo"
    return f"Území obce se v roce {year} změnilo nebo ho nejde ověřit"


def _waste_number(value, digits, unit):
    """Small quantities keep a decimal, so that they are not read as an observed zero."""
    if unit.startswith("kg") and digits == 0 and 0 < abs(value) < 10:
        return cz_number(value, 1) if abs(value) >= 0.05 else "méně než 0,1"
    return cz_number(value, digits)


def waste_publication_data(context):
    """Municipal waste (#74), cached on the context."""
    cached = getattr(context, "_waste_cache", None)
    if cached is None:
        cached = (
            waste_publication.waste_data(context.highlights.get("waste"))
            if "waste" in context.domains
            else {"status": "unavailable"}
        )
        context._waste_cache = cached
    return cached


def build_waste_overview_card(context):
    data = waste_publication_data(context)
    if data.get("status") != "available":
        return ""
    texts = []
    year = waste_publication.latest_year(data, "mixed_waste_kg")
    if year:
        value = waste_publication.cell(data, "mixed_waste_kg", year)["value"]
        texts.append(
            f"V roce {year} připadlo na obyvatele {cz_number(value, 0)} kg směsného odpadu."
        )
    year = waste_publication.latest_year(data, "net_contribution_czk")
    if year:
        value = waste_publication.cell(data, "net_contribution_czk", year)["value"]
        texts.append(
            f"Obec na odpady v roce {year} doplatila {cz_number(value, 0)} Kč na obyvatele."
            if value >= 0
            else f"Příjmy z odpadů byly v roce {year} vyšší než výdaje."
        )
    text = " ".join(texts) or "Kolik odpadu obec vyprodukuje a co ji to stojí."
    return (
        '<article class="overview-card waste-overview-card">'
        f'<h3><a href="{waste_publication.PAGE_SLUG}.html">Kolik odpadu vyprodukujeme?</a></h3>'
        f"<p>{html.escape(text)}</p></article>"
    )


def _waste_value(context, section, label, cell, digits, unit):
    """Formatted value with its claim; an unavailable value is a dash."""
    if cell["value"] is None:
        return "—"
    context.add_claim(
        waste_publication.PAGE_SLUG, section, label, evidence_ids=cell["ids"],
        value=cell["value"], unit=unit, status=cell["status"],
    )
    return _waste_number(cell["value"], digits, unit)


def _waste_metric_tables(context, section, data, metrics, unit, digits, what):
    """Exact yearly values of the municipality and the medians of similar municipalities."""
    years = data["years"]
    tables = []
    for field, caption in (
        ("focus_value", f"{what} – {context.town}"),
        ("peer_median", f"{what} – medián podobně velkých obcí"),
    ):
        rows = []
        for metric, label in metrics:
            cells = [waste_publication.cell(data, metric, year, field) for year in years]
            if any(cell["value"] is not None for cell in cells):
                rows.append([label] + [
                    _waste_value(context, section, f"{caption}: {label} ({year})", cell, digits,
                                 unit)
                    for year, cell in zip(years, cells, strict=True)
                ])
        if rows:
            tables.append(
                table_html(caption, [("Ukazatel", "text")] + [(str(y), "num") for y in years], rows)
            )
    return "".join(tables)


def _waste_pair_chart(context, data, caption, items, year, digits, unit):
    """Bars of the municipality above the median of similar municipalities."""
    pairs = []
    for metric, label in items:
        own = waste_publication.cell(data, metric, year)["value"]
        median = waste_publication.cell(data, metric, year, "peer_median")["value"]
        if own is not None or median is not None:
            pairs.append((label, own, median))
    if not pairs:
        return ""
    domain = chart_components.bar_domain(
        [value for _label, *values in pairs for value in values if value is not None]
    )
    compared = any(median is not None for _label, _own, median in pairs)
    rows = []
    for label, own, median in pairs:
        lines = []
        for value, kind in ((own, "main"), (median, "context")):
            if value is None:
                continue
            kind = "second" if value < 0 and kind == "main" else kind
            lines.append(
                chart_components.bar_line(
                    [(0, value, kind)], f"{_waste_number(value, digits, unit)} {unit}", domain
                )
            )
        note = "údaj obce není k dispozici" if own is None else ""
        rows.append(chart_components.bar_row(label, lines, note, muted=own is None))
    legend = (("main", context.town), ("context", "podobně velké obce (medián)"))
    return chart_components.bar_chart(
        html.escape(caption), rows, value_chars=10, legend=legend if compared else ()
    )


def _waste_peer_sentence(data):
    selection, count = data["selection"], data["count"]["value"]
    radius = _number(selection.get("effective_radius_km"))
    within = f"do {cz_number(radius, 0)} km" if radius is not None else "v dosahu výběru"
    if count is None:
        return "Srovnání s podobně velkými obcemi není k dispozici."
    if count == 0:
        return f"Srovnání chybí, protože {within} není žádná podobně velká obec."
    if not waste_publication.has_medians(data):
        known = max((entry["peers"] or 0 for entry in data["comparison"].values()), default=0)
        if known < count:
            return (
                f"Srovnání chybí: podobně velkých obcí je {within} {cz_number(count, 0)}, ale "
                f"použitelné údaje má nejvýš {known} z nich a to je na obvyklou hodnotu málo."
            )
        return (
            f"Srovnání chybí: podobně velkých obcí je {within} jen {cz_number(count, 0)} a to je "
            "na obvyklou hodnotu málo."
        )
    band = selection.get("population_band") or []
    size = (
        f" ({cz_number(band[0], 0)} až {cz_number(band[1], 0)} obyvatel v roce "
        f"{selection.get('baseline_year')})"
        if len(band) == 2 and None not in band
        else ""
    )
    return (
        f"Srovnáváme s podobně velkými obcemi{size} {within}, je jich {cz_number(count, 0)}. "
        "Obvyklá hodnota je medián: polovina z nich má víc a polovina míň."
    )


def _waste_summary(context, section, data):
    def shown(metric, year, field="focus_value"):
        item = waste_publication.cell(data, metric, year, field)
        unit = "Kč na obyvatele" if metric.endswith("_czk") else "kg na obyvatele"
        return _waste_value(context, section, f"{metric} {field} {year}", item, 0, unit)

    sentences = []
    year = waste_publication.latest_year(data, "municipal_waste_kg", "mixed_waste_kg")
    if year:
        total, mixed = shown("municipal_waste_kg", year), shown("mixed_waste_kg", year)
        if "—" not in (total, mixed):
            text = (
                f"V roce {year} připadlo na jednoho obyvatele <strong>{total} kg</strong> "
                f"komunálního odpadu, z toho <strong>{mixed} kg</strong> směsného."
            )
        elif mixed != "—":
            text = f"V roce {year} připadlo na jednoho obyvatele <strong>{mixed} kg</strong> směsného odpadu."
        else:
            text = f"V roce {year} připadlo na jednoho obyvatele <strong>{total} kg</strong> komunálního odpadu."
        usual = [
            shown(metric, year, "peer_median")
            for metric, own in (("municipal_waste_kg", total), ("mixed_waste_kg", mixed))
            if own != "—"
        ]
        if "—" not in usual:
            text += f" V podobně velkých obcích je to obvykle {' a '.join(usual)} kg."
        sentences.append(text)
    year = waste_publication.latest_year(data, "net_contribution_czk")
    if year:
        value = waste_publication.cell(data, "net_contribution_czk", year)["value"]
        if value >= 0:
            text = (
                f"Obec na odpady v roce {year} doplatila "
                f"<strong>{shown('net_contribution_czk', year)} Kč</strong> na obyvatele."
            )
            usual = shown("net_contribution_czk", year, "peer_median")
            if usual != "—":
                text += f" Obvyklý doplatek je {usual} Kč."
        else:
            text = f"Příjmy z odpadů byly v roce {year} vyšší než výdaje, obec tedy nedoplácela."
        sentences.append(text)
    else:
        sentences.append("Kolik obec na odpady doplatila, z dostupných údajů nejde určit.")
    return f"<p>{' '.join(sentences)}</p>"


def _waste_notes(context, section, data):
    """Only the notes that apply to this municipality, after the one that always applies."""
    from municipal_framework import waste

    def years_text(years):
        return ", ".join(str(year) for year in years)

    notes = [
        "Vyšší číslo nemusí znamenat, že lidé víc vyhazují. Mohlo se změnit i to, co obec "
        "hlásí, a v číslech může být odpad firem nebo jednorázových událostí."
    ]
    for material, first, start, last, end in waste_publication.jumps(data):
        label = waste.QUANTITIES[material][0]
        values = [
            _waste_value(context, section, f"{label} {year}", item, 0, "kg na obyvatele")
            for year, item in ((first, start), (last, end))
        ]
        notes.append(
            f"{html.escape(label)}: {values[0]} kg na obyvatele v roce {first} a {values[1]} kg "
            f"v roce {last}. Tak velký rozdíl může znamenat změnu v hlášení, důvod data neuvádějí."
        )
    corrected, changed = waste_publication.corrections_of(data), []
    for year in data["years"]:
        total = data["quantities"].get(("municipal_waste", year))
        if not total or not total["adjustment"]:
            continue
        shown = [
            _waste_value(context, section, f"Komunální odpad {kind} ({year})", total[key], 0,
                         "kg na obyvatele")
            for kind, key in (("hlášený", "reported_kg"), ("započtený", "adjusted_kg"))
        ]
        if "—" not in shown and shown[0] != shown[1]:
            changed.append(f"{year}: hlášeno {shown[0]} kg, započteno {shown[1]} kg")
    if corrected["years"]:
        text = (
            f"Vydavatel dat opravil hlášená množství ({years_text(corrected['years'])}). Důvod: "
            + "; ".join(
                f"{reason} ({', '.join(names)})" if names else reason
                for reason, names in corrected["reasons"].items()
            )
            + "."
        )
        if changed:
            text += f" Komunální odpad na obyvatele, {'; '.join(changed)}."
        notes.append(html.escape(text))
    missing = [
        year for year in data["years"]
        if waste_publication.cell(data, "municipal_waste_kg", year)["value"] is None
    ]
    if missing:
        notes.append(f"Použitelné hlášení o množství odpadu chybí za roky: {years_text(missing)}.")
    unseen = waste_publication.years_with(data, waste.COSTS_NOT_VISIBLE)
    unstated = [
        year for year in data["years"]
        if waste_publication.cell(data, "net_contribution_czk", year)["value"] is None
    ]
    hidden = [
        year for year in waste_publication.years_with(data, waste.COSTS_INCOMPLETE)
        if year not in unstated
    ]
    if hidden:
        notes.append(
            "Doplatek počítáme z výdajů, které má obec v rozpočtu vedené jako odpady. Obec "
            "zároveň platí příspěvek vlastní organizaci na komunální služby. Pokud z něj hradí "
            f"i část nákladů na odpady, je skutečný doplatek vyšší ({years_text(hidden)})."
        )
    if unseen:
        notes.append(
            "Výdaje na odpady nejsou v odpadových položkách rozpočtu vidět, doplatek proto "
            f"neuvádíme ({years_text(unseen)})."
        )
    if other := [year for year in unstated if year not in unseen]:
        notes.append(
            f"Doplatek neuvádíme za roky {years_text(other)}: použitelné údaje chybí "
            "nebo rozpočet žádné výdaje na odpady neobsahuje."
        )
    if higher := waste_publication.years_with(data, waste.REVENUE_HIGHER):
        notes.append(
            f"Příjmy z odpadů byly vyšší než výdaje ({years_text(higher)}), doplatek je proto "
            "záporný. Důvod rozpočet neuvádí, může jít i o platby za jiný rok."
        )
    if no_fee := waste_publication.years_with(data, waste.NO_FEE):
        notes.append(
            f"Rozpočet neuvádí žádný poplatek za odpady ({years_text(no_fee)}). Neznamená to, že "
            "je svoz zdarma: obyvatelé mohou platit jinak, například za službu."
        )
    year = waste_publication.latest_year(data, "net_contribution_czk")
    flagged = data["comparison"].get(("net_contribution_czk", year), {}).get("incomplete_peers")
    if flagged and waste_publication.has_medians(data):
        notes.append(
            "Také některé srovnávané obce platí příspěvek vlastní organizaci, takže jejich "
            f"doplatek může být vyšší. Počet takových obcí v roce {year}: {flagged}."
        )
    if change := data["focus_territorial_change_year"]:
        notes.append(
            f"{_territory_text(data, change)}, roky před ním a po něm nemusí být plně "
            "srovnatelné."
        )
    return "<ul>" + "".join(f"<li>{note}</li>" for note in notes) + "</ul>"


def build_waste_page(context: PublicationContext):
    from municipal_framework import waste

    slug, title = DOMAIN_PAGES["waste"]
    data = waste_publication_data(context)
    body = [f"<h1>{html.escape(title)}</h1>", _scope_box(context, "waste")]
    page = {
        "slug": slug, "title": title,
        "summary": "Kolik odpadu obec vyprodukuje, kolik se vytřídí a kolik na něj obec doplácí.",
    }
    if data.get("status") != "available":
        body.append(_unavailable_note("Ověřená data o odpadech nejsou v této edici k dispozici."))
        return {**page, "body": "".join(body)}
    years = data["years"]
    peers_label = "Podobně velké obce (medián)"

    section = "Množství odpadu"
    charts = []
    for metric, caption in (
        ("mixed_waste_kg", "Směsný odpad (kg na obyvatele)"),
        ("municipal_waste_kg", "Komunální odpad celkem (kg na obyvatele)"),
    ):
        series = [
            (label, values)
            for label, field in ((context.town, "focus_value"), (peers_label, "peer_median"))
            if (values := {
                year: value for year in years
                if (value := waste_publication.cell(data, metric, year, field)["value"]) is not None
            })
        ]
        if any(label == context.town for label, _values in series):
            charts.append(
                chart_components.line_chart(caption, series, zero=True, context=(peers_label,))
            )
    totals = [
        (key, waste.QUANTITIES[key.removesuffix("_kg")][0])
        for key in ("municipal_waste_kg", "mixed_waste_kg", "bulky_waste_kg")
    ]
    content = [
        _waste_summary(context, section, data),
        f"<p>Údaje o odpadech jsou za roky {years[0]} až {years[-1]}. "
        f"{_waste_peer_sentence(data)}</p>",
        f'<div class="line-chart-pair">{"".join(charts)}</div>' if charts else "",
    ]
    if tables := _waste_metric_tables(
        context, section, data, totals, "kg na obyvatele", 1, "Množství odpadu (kg na obyvatele)"
    ):
        content.append(_exact_values(tables, "Zobrazit přesná množství"))
    body.append(_section(section, "".join(content), waste_publication.SECTION_ANCHOR))

    section = "Co se vytřídí"
    materials = [(f"{key}_kg", waste.QUANTITIES[key][0]) for key in waste_publication.MATERIALS]
    year = waste_publication.latest_year(data, *(metric for metric, _label in materials))
    content = []
    if rate_year := waste_publication.latest_year(data, "sorting_rate"):
        rate, usual = (
            _waste_value(
                context, section, f"Oficiální míra třídění {field} ({rate_year})",
                waste_publication.cell(data, "sorting_rate", rate_year, field), 0, "%",
            )
            for field in ("focus_value", "peer_median")
        )
        text = f"V roce {rate_year} byla oficiální míra třídění <strong>{rate} %</strong>"
        content.append(f"<p>{text}{f', obvykle je to {usual} %' if usual != '—' else ''}.</p>")
    if year:
        content.append(
            _waste_pair_chart(
                context, data, f"Vytříděný odpad v roce {year}", materials, year, 0, "kg"
            )
        )
    tables = _waste_metric_tables(
        context, section, data, materials, "kg na obyvatele", 1, "Vytříděný odpad (kg na obyvatele)"
    ) + _waste_metric_tables(
        context, section, data, [("sorting_rate", "Oficiální míra třídění")], "%", 1,
        "Míra třídění (%)",
    )
    if tables:
        content.append(_exact_values(tables, "Zobrazit přesné hodnoty třídění"))
    if content:
        body.append(_section(section, "".join(content), waste_publication.SORTED_ANCHOR))

    section = "Kolik to stojí"
    money = [(f"{key}_czk", waste_publication.MONEY_LABELS[key]) for key in waste_publication.MONEY]
    year = waste_publication.latest_year(data, *(metric for metric, _label in money))
    content = [
        "<p>Doplatek obce je to, co zbývá z běžných výdajů na odpady po odečtení poplatků a "
        "ostatních příjmů. Investice v něm nejsou.</p>"
    ]
    if year:
        content.append(
            _waste_pair_chart(
                context, data, f"Na jednoho obyvatele v roce {year}", money, year, 0, "Kč"
            )
        )
        share = (data["finance"].get(year) or {}).get("purchased_services_share_pct")
        if share and share["value"] is not None:
            shown = _waste_value(
                context, section, f"Podíl nakoupených služeb ({year})", share, 0, "%"
            )
            content.append(
                f"<p>Nakoupené služby tvoří {shown} % výdajů obce na odpady. Co přesně zahrnují a "
                "kdo je dodal, rozpočet neuvádí.</p>"
            )
        amounts = [
            [label] + [
                _waste_value(
                    context, section, f"{label} celkem ({item})",
                    (data["finance"].get(item) or {}).get(key) or {"value": None}, 0, "Kč",
                )
                for item in years
            ]
            for key, label in waste_publication.MONEY_LABELS.items()
        ]
        tables = _waste_metric_tables(
            context, section, data, money, "Kč na obyvatele", 0,
            "Výdaje a příjmy (Kč na obyvatele)",
        ) + table_html(
            f"Výdaje a příjmy celkem (Kč) – {context.town}",
            [("Ukazatel", "text")] + [(str(item), "num") for item in years], amounts,
        )
        content.append(_exact_values(tables, "Zobrazit přesné částky"))
    else:
        content.append(_unavailable_note("Výdaje a příjmy obce na odpady se nepodařilo ověřit."))
    body.append(_section(section, "".join(content), waste_publication.COST_ANCHOR))

    section = "Na co dát pozor"
    content = [_waste_notes(context, section, data)]
    if data["members"]:
        content.append(
            _exact_values(
                table_html(
                    "Srovnávané obce",
                    [("Obec", "text"), ("Okres", "text"), ("Vzdálenost (km)", "num"),
                     (f"Obyvatel {data['selection'].get('baseline_year') or ''}".strip(), "num")],
                    [
                        [
                            html.escape(member["name"]), html.escape(member["district"]),
                            _format_cell(member["distance_km"], 1),
                            _format_cell(member["baseline_population"], 0),
                        ]
                        for member in data["members"]
                    ],
                ),
                "Se kterými obcemi srovnáváme",
            )
        )
    content.append(
        _method_note(
            "Zdroj množství: hlášení obcí v systému VISOH2 Ministerstva životního prostředí, "
            '<a href="https://odpadyvdatech.cz/metodika.html">úprava Odpady v datech (INCIEN)</a>, '
            "licence CC BY 4.0. Zdroj částek: MONITOR Státní pokladny, paragrafy 3721–3729, "
            "skutečné částky bez přepočtu na inflaci. Na obyvatele dělíme počtem obyvatel k 1. "
            "lednu. Cenu za tunu ani kvalitu svozu z těchto dat určit nejde."
        )
    )
    body.append(_section(section, "".join(content), waste_publication.NOTES_ANCHOR))
    return {**page, "body": "".join(body)}


CONSTRAINT_LAYER_LABELS_CS = {
    "flood_active_zone": "aktivní záplavová zóna",
    "flood_q5": "záplavová zóna Q5",
    "flood_q20": "záplavová zóna Q20",
    "flood_q100": "záplavová zóna Q100",
    "flood_q500": "záplavová zóna Q500",
    "water_protection": "ochranné pásmo vodního zdroje",
    "water_chopav": "ochranné pásmo vodárenské nádrže Chrlice/Chopav",
    "water_nitrate_vulnerable": "zranitelná oblast dusičnany",
    "water_source_protection_sources": "ochrana zdrojů vody",
    "nature_mzchu": "maloplošné zvláště chráněné území",
    "nature_mzchu_protection_zone": "ochranné pásmo maloplošného chráněného území",
    "nature_vzchu": "velkoplošné zvláště chráněné území",
    "nature_vzchu_zonation": "zonace velkoplošného chráněného území",
    "nature_natura_evl": "evropsky významná lokalita Natura 2000",
    "nature_natura_po": "ptačí oblast Natura 2000",
    "nature_uses": "územní systém ekologické stability",
    "forest_land": "lesní pozemek",
    "forest_land_8a": "lesní pozemek (vrstva z fáze 8A)",
    "forest_protection_zone": "ochranné pásmo lesa",
    "infrastructure_national": "celostátní dopravní a technická infrastruktura",
}
CONSTRAINT_STATUS_LABELS_CS = {
    "legally_binding": "právně závazné",
    "potentially_limiting": "potenciálně omezující",
    "designation_status": "stav vymezení",
    "advisory": "informativní",
    "analytical": "analytický překryv",
}


def _constraint_descriptor_cs(descriptor):
    text = str(descriptor or "").strip()
    if not text:
        return "ověřený deskriptor omezení"
    parts = [part for part in text.split(":") if part]
    source_parts = []
    status_parts = []
    for part in parts:
        if part in CONSTRAINT_STATUS_LABELS_CS:
            status_parts.append(CONSTRAINT_STATUS_LABELS_CS[part])
        elif part.startswith("soil_bpej_class_"):
            source_parts.append("BPEJ třída " + part.rsplit("_", 1)[-1])
        elif part in CONSTRAINT_LAYER_LABELS_CS:
            source_parts.append(CONSTRAINT_LAYER_LABELS_CS[part])
        elif part in {"soil", "flood", "water", "nature", "forest"}:
            source_parts.append(
                {
                    "soil": "bonitovaná půdně ekologická jednotka",
                    "flood": "záplavové území",
                    "water": "ochrana vody",
                    "nature": "ochrana přírody",
                    "forest": "lesní pozemek",
                }[part]
            )
        elif part.startswith("bpej"):
            source_parts.append("bonitovaná půdně ekologická jednotka")
        else:
            source_parts.append(
                "omezení " + part.replace("_", " ")
                if len(part) < 40
                else "další ověřené omezení"
            )
    source_text = " – ".join(dict.fromkeys(source_parts)) or "ověřené omezení"
    status_text = ", ".join(dict.fromkeys(status_parts))
    return source_text + (f" ({status_text})" if status_text else "")


def build_spatial_planning_page(context: PublicationContext):
    slug, title = DOMAIN_PAGES["spatial-planning"]
    h = context.highlights.get("spatial-planning") or {}
    body = [
        f"<h1>{html.escape(title)}</h1>",
        '<p class="lead">Účinné územně plánovací dokumenty, plochy změn, podmínky '
        "a překryvy ověřených omezení.</p>",
        _scope_box(context, "spatial-planning"),
    ]
    effective = h.get("effective_plan_area_count")
    if effective in (None, 0):
        body.append(
            _unavailable_note(
                "Pro tento ověřený běh není k dispozici účinná strojově čitelná geometrie "
                "územního plánu. Plochy ani odvozené kapacitní mapy se nevytvářejí; "
                "ostatní domény zůstávají použitelné podle svého rozsahu."
            )
        )
    body.append(
        _kpis(
            context,
            slug,
            "spatial-planning",
            [
                ("plan_document_count", "Plánovací dokumenty", "dokumentů", 0),
                ("effective_plan_area_count", "Účinné plochy", "ploch", 0),
                ("effective_plan_gross_area_sum_m2", "Hrubá výměra účinných ploch", "m2", 0),
                ("constraint_layer_count", "Vrstvy omezení", "vrstev", 0),
                ("constraint_unavailable_layer_count", "Nedostupné vrstvy omezení", "vrstev", 0),
            ],
        )
    )
    summary_rows = []
    summary_ids = []
    for metric, label, unit in (
        ("plan_document_count", "Plánovací dokumenty", "dokumentů"),
        ("effective_plan_document_count", "Účinné dokumenty", "dokumentů"),
        ("draft_plan_document_count", "Návrhy dokumentů", "dokumentů"),
        ("superseded_plan_document_count", "Překonané dokumenty", "dokumentů"),
        ("effective_plan_area_count", "Účinné plánovací plochy", "ploch"),
        ("effective_plan_gross_area_sum_m2", "Hrubá výměra účinných ploch", "m²"),
        ("effective_plan_dissolved_area_m2", "Rozpuštěná výměra účinných ploch", "m²"),
        ("effective_plan_occupied_footprint_area_m2", "Zastavěné stopy v účinných plochách", "m²"),
        ("constraint_layer_count", "Vrstvy omezení", "vrstev"),
        ("constraint_available_layer_count", "Dostupné vrstvy omezení", "vrstev"),
        ("constraint_unavailable_layer_count", "Nedostupné vrstvy omezení", "vrstev"),
        ("constraint_partial_layer_count", "Částečné vrstvy omezení", "vrstev"),
        ("constraint_verified_absent_layer_count", "Ověřeně nepřítomné vrstvy", "vrstev"),
    ):
        if metric not in h and metric not in (h.get("metric_status") or {}):
            continue
        gate = context.highlight_gate("spatial-planning", metric, digits=0)
        if gate.get("value") is None or gate.get("usable") is False:
            continue
        summary_rows.append(
            [
                label,
                cz_number(_number(gate.get("value")), 0),
                unit,
                _status_label(gate.get("status"), gate.get("consumption_status")),
            ]
        )
        if gate.get("evidence_id"):
            summary_ids.append(gate["evidence_id"])
            context.add_claim(
                slug,
                "Souhrn územního plánu",
                label,
                evidence_ids=[gate["evidence_id"]],
                value=_number(gate.get("value")),
                unit=unit,
                status=gate.get("consumption_status"),
            )
    if summary_rows:
        body.append(
            _section(
                "Souhrn plánovacích dokumentů a omezení",
                table_html(
                    "Souhrnné ukazatele územního plánu",
                    [
                        ("Ukazatel", "text"),
                        ("Hodnota", "num"),
                        ("Jednotka", "text"),
                        ("Stav", "text"),
                    ],
                    summary_rows,
                )
                + _evidence_note(summary_ids)
                + _caveat_box(
                    "Do kapacity mohou vstupovat pouze účinné a ověřené plochy; návrhy, "
                    "překonané ani neznámé dokumenty se nezapočítávají. Ověřená omezení "
                    "nejsou sama o sobě právním zákazem ani automatickou analytickou srážkou."
                ),
            )
        )
    # constraint coverage evidence
    constraints = [
        finding
        for finding in context.findings_for(
            "spatial-planning", kind="constraint_coverage", usable=True
        )
        if finding.get("value") is not None
    ]
    if constraints:
        rows = []
        ids = []
        for finding in constraints[:30]:
            definition = str(finding.get("definition") or "")
            descriptor = (
                definition.split("Constraint descriptor ", 1)[-1].split(";", 1)[0]
                if "Constraint descriptor " in definition
                else ""
            )
            descriptor_cs = _constraint_descriptor_cs(descriptor)
            rows.append(
                [
                    descriptor_cs,
                    cz_number(_number(finding.get("value")), 0),
                    unit_cs(finding.get("unit")),
                    _status_label(finding.get("status"), finding.get("consumption_status")),
                ]
            )
            ids.append(finding.get("id"))
            context.add_claim(
                slug,
                "Pokrytí ověřených omezení",
                f"Pokrytí omezení: {descriptor_cs}",
                evidence_ids=[finding.get("id")],
                value=_number(finding.get("value")),
                unit=finding.get("unit") or "",
                status=finding.get("consumption_status"),
            )
        body.append(
            _section(
                "Ověřená prostorová omezení",
                table_html(
                    "Pokrytí území obce jednotlivými deskriptory omezení",
                    [
                        ("Deskriptor", "text"),
                        ("Plocha pokrytí (m²)", "num"),
                        ("Jednotka", "text"),
                        ("Stav", "text"),
                    ],
                    rows,
                )
                + _evidence_note(ids)
                + _caveat_box(
                    "Vrstvy omezení mají různé právní statusy a účinky; chybějící nebo "
                    "částečná vrstva není ověřenou nepřítomností omezení. Překryv není "
                    "rozhodnutím o stavebním povolení."
                ),
            )
        )
    if any(
        layer.get("domain") == "spatial-planning"
        for layer in (context.map_data.get("layers") or [])
    ):
        body.append(
            f'<p><a href="{MAP_PAGE}.html">Zobrazit ověřené plochy a překryvy omezení</a></p>'
        )
    return {
        "slug": slug,
        "title": title,
        "body": "".join(body),
        "summary": "Účinné plánovací dokumenty, plochy a ověřená omezení s explicitními limity.",
    }


def _functional_use_names(context):
    """Functional-use names by plan code, read from the published plan-area layer."""
    names = {}
    for layer in (context.map_data or {}).get("layers") or []:
        if layer.get("id") != "development_areas":
            continue
        for feature in layer.get("features") or []:
            props = feature.get("properties") or {}
            area_id = str(props.get("area_id") or feature.get("id") or "")
            name = str(props.get("functional_use") or "")
            code = area_id.split(".", 1)[0] if "." in area_id else ""
            if code and name:
                names.setdefault(code, name)
    return names


def capacity_coverage_publication_data(context):
    cached = getattr(context, "_capacity_coverage_cache", None)
    if cached is not None:
        return cached
    if "spatial-capacity" not in context.domains:
        data = {"status": "unavailable"}
    else:
        total = None
        if "spatial-planning" in context.domains:
            for finding in context.findings_for("spatial-planning", kind="development_area_inventory"):
                if str(finding.get("original_id")) == "PLAN-EFFECTIVE-GEOMETRY-COUNT":
                    total = _number(finding.get("value"))
                    total = int(total) if total is not None else None
        data = capacity_coverage_data(
            context.findings_for("spatial-capacity", usable=False),
            _functional_use_names(context),
            total,
        )
    context._capacity_coverage_cache = data
    return data


def capacity_coverage_csv_export(context):
    data = capacity_coverage_publication_data(context)
    if data.get("status") != "available":
        return None
    return (list(CAPACITY_COVERAGE_CSV_FIELDS), capacity_coverage_csv_rows(data))


def _ha_cs(value_m2, digits=1):
    number = _number(value_m2)
    if number is None:
        return "—"
    return cz_number(number / 10_000, digits)


def _capacity_area_claim(context, slug, section, label, cell, unit):
    if cell["value"] is None or not cell["ids"]:
        return
    context.add_claim(
        slug, section, label, evidence_ids=cell["ids"], value=cell["value"],
        unit=unit, status=cell["status"],
    )


def build_capacity_coverage_section(context, slug):
    data = capacity_coverage_publication_data(context)
    if data.get("status") != "available":
        return ""
    section = "Které plochy se do kapacity počítají?"
    categories = data["categories"]
    evidence = []
    excluded = next(
        (entry for entry in categories if entry["key"] == "excluded_not_effective_plan"), None
    )
    categories = [entry for entry in categories if entry is not excluded]
    present = [entry for entry in categories if (entry["count"]["value"] or 0) > 0]
    empty = [entry for entry in categories if entry["count"]["value"] == 0]
    unavailable = [entry for entry in categories if entry["count"]["value"] is None]
    counted = [entry for entry in present if entry["counted"]]
    counted_count = sum(entry["count"]["value"] for entry in counted)
    counted_area = [entry["unique_area"]["value"] for entry in counted]
    counted_area_value = sum(counted_area) if counted_area and None not in counted_area else None
    counted_area_partial = any(
        entry["unique_area"]["status"] not in ("validated", None) for entry in counted
    )
    gross_partial = any(
        entry["gross_partial"] or entry["gross_area"]["status"] not in ("validated", None)
        for entry in present
    )
    total = data["category_total"]
    body = []
    intro = "<p>Kapacitu nepočítáme pro celé území obce, jen pro plochy, kde územní plán dovoluje novou obytnou výstavbu. "
    if total is not None:
        intro += (
            f"Z <strong>{cz_number(total, 0)} ploch</strong> účinného územního plánu se do "
            f"kapacity počítá <strong>{cz_number(counted_count, 0)}</strong>"
        )
        if counted_area_value is not None:
            intro += (
                f" o celkové výměře {'nejméně ' if counted_area_partial else ''}"
                f"<strong>{_area_cs(counted_area_value)}</strong>"
            )
        intro += (
            ". Ostatní plochy buď už jsou zastavěné a plán je nemění, nebo v nich bydlení "
            "není přípustné, nebo je přípustné jen za podmínek, které nejde převést na počet bytů.</p>"
        )
    else:
        intro += "Počty ploch v některé kategorii nejsou k dispozici, proto celkový počet neuvádíme.</p>"
    body.append(intro)
    if not data["totals_consistent"]:
        body.append(
            _method_note(
                f"Součet ploch v kategoriích ({cz_number(total, 0)}) se liší od počtu ploch "
                f"účinného plánu ({cz_number(data['total_plan_areas'], 0)}); kategorie proto "
                "nemusí pokrývat celé území plánu."
            )
        )
    # Chart: plan areas by category (count), with gross area as text.
    if present:
        body.append(
            chart_components.amount_chart(
                "Plochy územního plánu podle toho, zda se počítají do kapacity (počet ploch)",
                [
                    (
                        entry["label"],
                        entry["count"]["value"],
                        cz_number(entry["count"]["value"], 0),
                        ("počítá se" if entry["counted"] else "nepočítá se")
                        + f" · {_area_cs(entry['gross_area']['value'])} hrubé výměry",
                        "main" if entry["counted"] else "unknown",
                    )
                    for entry in present
                ],
                legend=(("main", "počítá se"), ("unknown", "nepočítá se")),
            )
        )
    rows = []
    for entry in present + unavailable:
        gross = entry["gross_area"]["value"]
        unique = entry["unique_area"]["value"]
        rows.append(
            [
                entry["label"],
                entry["explanation"],
                cz_number_or_dash(entry["count"]["value"]),
                (_ha_cs(gross) + (" (část)" if entry["gross_partial"] else "")) if gross is not None else "—",
                _ha_cs(unique) if unique is not None else "—",
                "ano" if entry["counted"] else "ne",
            ]
        )
        _capacity_area_claim(context, slug, section, f"{entry['label']} – počet ploch", entry["count"], "ploch")
        _capacity_area_claim(context, slug, section, f"{entry['label']} – hrubá výměra", entry["gross_area"], "m²")
        _capacity_area_claim(context, slug, section, f"{entry['label']} – výměra bez překryvů", entry["unique_area"], "m²")
        evidence.extend(entry["count"]["ids"] + entry["gross_area"]["ids"] + entry["unique_area"]["ids"])
    if total is not None:
        gross_values = [entry["gross_area"]["value"] for entry in present + unavailable]
        rows.append(
            [
                "Celkem",
                "",
                cz_number(total, 0),
                (
                    _ha_cs(sum(gross_values)) + (" (část)" if gross_partial else "")
                    if gross_values and None not in gross_values
                    else "—"
                ),
                (
                    _ha_cs(counted_area_value) + (" (část)" if counted_area_partial else "")
                    if counted_area_value is not None
                    else "—"
                ),
                "",
            ]
        )
    body.append(
        table_html(
            "Plochy územního plánu podle kategorie",
            [
                ("Kategorie", "text"),
                ("Co to znamená", "text"),
                ("Počet ploch", "num"),
                ("Hrubá výměra (ha)", "num"),
                ("Výměra bez překryvů (ha)", "num"),
                ("Počítá se do kapacity", "text"),
            ],
            rows,
        )
    )
    note = (
        "Hrubá výměra sčítá plochy tak, jak jsou v plánu vymezené. Výměra bez překryvů je "
        "uvedena jen u ploch, které se počítají do kapacity: tam model rozděluje překrývající "
        "se plochy tak, aby se žádné místo nezapočítalo dvakrát."
    )
    if empty:
        note += " Žádná plocha nespadá do kategorií: " + ", ".join(
            html.escape(entry["label"].lower()) for entry in empty
        ) + "."
    if excluded is not None and excluded["count"]["value"]:
        note += (
            f" Dalších {cz_number(excluded['count']['value'], 0)} ploch pochází z neúčinných, "
            "navržených nebo nahrazených dokumentů; do celku ani do kapacity se nezapočítávají."
        )
        _capacity_area_claim(
            context, slug, section, "Plochy mimo účinný územní plán – počet ploch",
            excluded["count"], "ploch",
        )
    if unavailable:
        note += " Počet ploch není k dispozici pro: " + ", ".join(
            html.escape(entry["label"].lower()) for entry in unavailable
        ) + "; neuvádíme ho jako nulu."
    body.append(f'<p class="method-note">{note}</p>')
    # Functional-use breakdown of every category.
    breakdown = data["breakdown"]
    if breakdown:
        breakdown_rows = [
            [
                item["category_label"],
                (f"{item['name']} ({item['code']})" if item["name"] else item["code"] or "—"),
                cz_number(item["value"], 0),
            ]
            for item in breakdown
        ]
        body.append(
            _exact_values(
                table_html(
                    "Plochy v kategoriích podle funkčního využití",
                    [("Kategorie", "text"), ("Funkční využití (kód)", "text"), ("Počet ploch", "num")],
                    breakdown_rows,
                ),
                f"Zobrazit, z jakých funkčních ploch se kategorie skládají ({len(breakdown_rows)} řádků)",
            )
        )
        if not data["breakdown_complete"]:
            body.append(
                _method_note(
                    "Rozpad podle funkčního využití není úplný: u některých skupin chybí ověřený "
                    "počet, proto se součty nemusí shodovat s počty v kategoriích."
                )
            )
        for item in breakdown:
            evidence.extend(item["ids"])
    # Verified area-specific rules, each listed once with the areas it names.
    rules = {}
    for area in data["areas"] + data["other_conditions"]:
        for item in area["conditions"]:
            rule = rules.setdefault(
                (item["identifier"], item["text"]),
                {"identifier": item["identifier"], "text": item["text"], "types": [], "ids": [], "areas": []},
            )
            for label in item["types"]:
                if label not in rule["types"]:
                    rule["types"].append(label)
            rule["ids"].extend(item["ids"])
            if area["area_id"] not in rule["areas"]:
                rule["areas"].append(area["area_id"])
    rule_list = sorted(rules.values(), key=lambda rule: (rule["identifier"] or "~", rule["text"]))
    for number, rule in enumerate(rule_list, start=1):
        rule["anchor"] = f"{CAPACITY_CONDITIONS_ANCHOR}-{number}"
        rule["name"] = rule["identifier"] or f"podmínka {number}"
    # Modelled areas.
    areas = data["areas"]
    if areas:
        body.append(f"<h3>Seznam {cz_number(len(areas), 0)} ploch, pro které model počítá kapacitu</h3>")
        body.append(
            "<p>U každé plochy uvádíme hrubou novou kapacitu ve středním scénáři a rozsah mezi "
            "nízkým a vysokým scénářem. „Dodatečné byty“ odečítají byty, které už na ploše stojí; "
            "protože stávající byty neznáme u všech budov úplně, uvádíme je jako rozpětí."
            + (" Odkaz u názvu plochy ji ukáže na mapě." if (context.map_data or {}).get("available") else "")
            + "</p>"
        )
        rules_paragraph_index = len(body)
        body.append("")
        uses = {
            (area["functional_use"]["value"] or "", area["functional_use_code"]["value"] or "")
            for area in areas
        }
        single_use = next(iter(uses)) if len(uses) == 1 and next(iter(uses))[0] else None
        if single_use:
            body.append(
                f"<p>Všechny tyto plochy mají v územním plánu stejné funkční využití: "
                f"{html.escape(single_use[0])} ({html.escape(single_use[1])}).</p>"
            )
        area_rows = []
        rule_labels_used = set()
        map_links = bool((context.map_data or {}).get("available"))
        for area in areas:
            area_id = area["area_id"]
            opportunity = area["opportunity_type"]["value"] or ""
            name = area["functional_use"]["value"] or ""
            central = area["gross_new_central"]["value"]
            low = area["gross_new_low"]["value"]
            high = area["gross_new_high"]["value"]
            exact = area["additional_exact"]["value"]
            lower = area["additional_lower"]["value"]
            upper = area["additional_upper"]["value"]
            if exact is not None:
                additional = cz_number(exact, 0)
            else:
                additional = _range_cs(
                    cz_number(lower, 0) if lower is not None else "—",
                    cz_number(upper, 0) if upper is not None else "—",
                )
            rule = area["rule_conditionality"]["value"]
            regulation = area["regulation_status"]["value"]
            if rule:
                rule_text = CAPACITY_RULE_LABELS.get(rule, "jiný stav")
            else:
                rule_text = CAPACITY_REGULATION_LABELS.get(regulation, "neuvedeno")
            rule_labels_used.add(rule_text)
            area_rules = [rules[(item["identifier"], item["text"])] for item in area["conditions"]]
            area_rows.append(
                [
                    (
                        f"[{area_id}]({MAP_PAGE}.html?plocha={urllib.parse.quote(area_id)})"
                        if map_links
                        else area_id
                    ),
                    CAPACITY_AREA_TYPE_LABELS.get(opportunity, opportunity or "—"),
                    *([] if single_use else [name or "—"]),
                    _ha_cs(area["unique_area_m2"]["value"], 2),
                    cz_number_or_dash(central),
                    _range_cs(
                        cz_number(low, 0) if low is not None else "—",
                        cz_number(high, 0) if high is not None else "—",
                    ),
                    additional,
                    rule_text,
                    ", ".join(f"[{rule['name']}](#{rule['anchor']})" for rule in area_rules)
                    or "—",
                ]
            )
            for field, label, unit in (
                ("unique_area_m2", "výměra bez překryvů", "m²"),
                ("gross_new_central", "hrubá nová kapacita, střední scénář", "bytů"),
                ("gross_new_low", "hrubá nová kapacita, nízký scénář", "bytů"),
                ("gross_new_high", "hrubá nová kapacita, vysoký scénář", "bytů"),
                ("additional_exact", "dodatečné byty", "bytů"),
                ("additional_lower", "dodatečné byty – dolní mez", "bytů"),
                ("additional_upper", "dodatečné byty – horní mez", "bytů"),
            ):
                _capacity_area_claim(context, slug, section, f"Plocha {area_id} – {label}", area[field], unit)
                evidence.extend(area[field]["ids"])
        if data["central_total"] is not None:
            area_rows.append(
                ["Celkem", "", *([] if single_use else [""]), "", cz_number(data["central_total"], 0), "", "", "", ""]
            )
        explained = [
            f"<strong>{html.escape(label)}</strong> znamená, že "
            f"{html.escape(CAPACITY_RULE_EXPLANATIONS[label])}"
            for label in sorted(rule_labels_used)
            if label in CAPACITY_RULE_EXPLANATIONS
        ]
        body[rules_paragraph_index] = (
            "<p>Sloupec „Pravidla plochy“ říká, co víme o podmínkách, které územní plán "
            "stanoví právě pro tuto plochu (například výšku zástavby nebo pořadí výstavby)"
            + (": " + "; ".join(explained) if explained else "")
            + ". Ověřená podmínka neznamená, že je splněná.</p>"
        )
        context.capacity_area_script = True
        body.append(
            _exact_values(
                table_html(
                    "Plochy, pro které model počítá kapacitu (byty; střední scénář a rozsah nízký–vysoký)",
                    [
                        ("Plocha", "text"),
                        ("Typ", "text"),
                        *([] if single_use else [("Funkční využití", "text")]),
                        ("Výměra (ha)", "num"),
                        ("Hrubá nová kapacita", "num"),
                        ("Rozsah nízký–vysoký", "text"),
                        ("Dodatečné byty", "text"),
                        ("Pravidla plochy", "text"),
                        ("Podmínky ke konkrétní ploše", "text"),
                    ],
                    area_rows,
                    ident=CAPACITY_AREA_TABLE_ID,
                ),
                f"Zobrazit všech {cz_number(len(areas), 0)} ploch s kapacitou",
            )
        )
    # Verified area-specific conditions, one entry per rule.
    if rule_list:
        modelled_ids = {area["area_id"] for area in areas}
        items = []
        for rule in rule_list:
            named = ", ".join(
                html.escape(area_id) + ("" if area_id in modelled_ids else " (mimo model)")
                for area_id in rule["areas"]
            )
            items.append(
                f'<li id="{rule["anchor"]}"><strong>{html.escape(rule["name"])}</strong> '
                f'– {html.escape(", ".join(rule["types"]))}. '
                f"<span class=\"ca-areas\">Plochy: {named}.</span>"
                f"<p>{html.escape(rule['text'])}</p></li>"
            )
            evidence.extend(rule["ids"])
        body.append(
            f'<details class="exact-values" id="{CAPACITY_CONDITIONS_ANCHOR}"><summary>'
            f"Zobrazit ověřené podmínky ke konkrétním plochám ({cz_number(len(rule_list), 0)} pravidel)"
            "</summary>"
            "<p>Text podmínek je převzatý z územního plánu. Model je do počtu bytů nepřevádí "
            "a jejich splnění neověřuje. Plochy označené „mimo model“ se do kapacity nepočítají.</p>"
            f'<ol class="ca-conditions">{"".join(items)}</ol></details>'
        )
    limitation_text = (
        "Kapacita je podmíněný odhad, ne volný pozemek ani jistá výstavba. Model neví, komu "
        "pozemky patří, zda jsou zasíťované, zda se na nich vyplatí stavět ani zda o ně má "
        "někdo zájem. Obrysy budov a omezení (například záplavová území) jsou k dispozici jen "
        "zčásti a zdroje mají různá data, proto jsou odhady u jednotlivých ploch orientační."
    )
    body.append(_caveat_box(limitation_text))
    body.append(
        f'<p class="method-note"><a href="{CAPACITY_COVERAGE_EXPORT}">Data (CSV)</a></p>'
    )
    body.append(_evidence_note(sorted(set(evidence))))
    return _section(section, "".join(body), CAPACITY_COVERAGE_ANCHOR)


def build_spatial_capacity_page(context: PublicationContext):
    slug, title = DOMAIN_PAGES["spatial-capacity"]
    h = context.highlights.get("spatial-capacity") or {}
    central = h.get("central") or {}
    usable_capacity = bool(
        central.get("capacity_status") not in (None, "")
        and (
            central.get("gross_new_stock_capacity_dwellings") is not None
            or central.get("additional_capacity_lower_bound") is not None
        )
    )
    body = [
        f"<h1>{html.escape(title)}</h1>",
        '<p class="lead">Podmíněná rezidenční rozvojová kapacita z účinných plánovacích '
        "ploch, její nejisté meze a slučitelné srovnání s podmíněnou potřebou bydlení.</p>",
        _scope_box(context, "spatial-capacity"),
    ]
    # Capacity scenario family catalogue and assumptions beside results.
    capacity_catalogue = capacity_scenario_catalogue(context)
    catalogue_rows = [
        [
            row["scenario_label"],
            row["parameter_label"],
            row["value"],
            row["unit"] or "—",
            _capacity_status_text(row["status"]),
        ]
        for row in capacity_catalogue.get("rows") or []
    ]
    density_rows = [
        [
            _capacity_unit_context_label(row.get("parameter")),
            row.get("value") or "—",
            row.get("unit") or "—",
            _capacity_status_text(row.get("status")),
        ]
        for row in (capacity_catalogue.get("density_context") or [])
        if "all_eligible_cells" in str(row.get("parameter") or "")
        and str(row.get("parameter") or "").endswith((":all", ":family_dominant", ":mixed_or_apartment"))
    ]
    catalogue_html = (
        _scenario_glossary_link("scenare-kapacity")
        + '<p class="scenario-family">Rodina scénářů: <strong>scénář rozvojové kapacity</strong>. '
        "Kapacitní scénáře jsou citlivostní analytické předpoklady, nikoli zákonné limity, "
        "zaručená dodávka ani právně dostupné pozemky.</p>"
    )
    if catalogue_rows:
        catalogue_html += (
            "<h3>Hodnoty předpokladů nízkého, středního a vysokého scénáře</h3>"
            + table_html(
                "Kapacitní scénáře – použité předpoklady a jejich charakter",
                [
                    ("Kapacitní scénář", "text"),
                    ("Předpoklad", "text"),
                    ("Hodnota", "text"),
                    ("Jednotka", "text"),
                    ("Charakter", "text"),
                ],
                catalogue_rows,
            )
        )
    else:
        catalogue_html += _unavailable_note(
            "Číselné předpoklady kapacitních scénářů nejsou v ověřeném souboru k dispozici; "
            "kapacitní hodnoty nelze považovat za plně vysvětlené."
        )
    if density_rows:
        catalogue_html += (
            "<h3>Pozorovaný kontext hustoty z prostorového běhu</h3>"
            + table_html(
                "Pozorovaný kontext hustoty – hrubá mřížka, nikoli čistá rezidenční plocha",
                [
                    ("Kontext", "text"),
                    ("Hodnota", "text"),
                    ("Jednotka", "text"),
                    ("Charakter", "text"),
                ],
                density_rows,
            )
        )
    catalogue_html += _caveat_box(
        "Hustoty 12/20/30 bytů na hektar jsou ilustrativní výchozí předpoklady modelu, nikoli "
        "zákonný limit hustoty, výšky, podlažní plochy nebo velikosti pozemku. Pozorovaná hustota "
        "z hrubé mřížky má jiný jmenovatel než podmíněná čistá rezidenční plocha, a proto slouží "
        "jen jako kontextuální kontrola. Meze nejsou přesné odhady: vyjadřují nejistotu při částečné "
        "evidenci stávajících bytů a neuvedené hodnoty nejsou nulou."
    )
    body.append(_section("Kapacitní scénáře: předpoklady a význam", catalogue_html))
    if not usable_capacity:
        body.append(
            _unavailable_note(
                "Kapacitní scénáře nejsou v tomto ověřeném běhu použitelné: chybí účinná "
                "geometrie plánu nebo jsou kapacitní data nedostupná. Kapacitní hodnoty ani "
                "kapacitní mapa se nevytvářejí; nedostupné hodnoty nejsou nahrazeny nulou. "
                "Ostatní použitelné domény zůstávají dostupné."
            )
        )
        withheld = h.get("comparison_withheld_reason")
        body.append(
            _unavailable_note(
                "Srovnání kapacity s podmíněnou potřebou bydlení není pro tento efektivní horizont "
                "a vybraný validovaný scénář použito"
                + (
                    f" ({html.escape(comparison_status_cs(withheld))})"
                    if withheld and comparison_status_cs(withheld) != "stav srovnání uveden v ověření"
                    else ""
                )
                + "; hodnoty nejsou přenášeny ani přepočítávány."
            )
            + (
                '<details class="verification-details"><summary>Technické údaje srovnání</summary>'
                f'<p class="ids">Původní důvod: <code>{html.escape(str(withheld))}</code></p></details>'
                if withheld
                else ""
            )
            + table_html(
                "Stav kapacitních scénářů (bez dopočtených hodnot)",
                [("Kapacitní scénář", "text"), ("Stav", "text"), ("Hodnoty", "text")],
                [
                    [
                        scenario_label(scenario, "capacity"),
                        "nedostupné kvůli chybějící účinné geometrii plánu nebo kapacitním vstupům",
                        "— (nevytváří se)",
                    ]
                    for scenario in ("low", "central", "high")
                ],
            )
        )
        return {
            "slug": slug,
            "title": title,
            "body": "".join(body),
            "summary": "Kapacita není v tomto ověřeném běhu k dispozici; nevytváříme odhady ani mapu.",
        }

    static_requirement = _capacity_static_requirement(context)
    # scenario table
    scenario_rows = []
    scenario_evidence = []
    bar_values = []
    capacity_fields = (
        ("conditional_net_residential_area_m2", "Podmíněná čistá rezidenční plocha (m²)", "m²", 0),
        ("gross_theoretical_capacity_dwellings", "Hrubá teoretická kapacita (byty)", "bytů", 0),
        ("gross_new_stock_capacity_dwellings", "Hrubá nová stavební kapacita (byty)", "bytů", 0),
        ("potential_additional_dwellings", "Přesné dodatečné byty", "bytů", 0),
        ("additional_capacity_lower_bound", "Dolní mez dodatečných bytů", "bytů", 0),
        ("additional_capacity_upper_bound", "Horní mez dodatečných bytů", "bytů", 0),
        ("replacement_capacity_lower_bound", "Dolní mez nahrazovací kapacity", "bytů", 0),
        ("replacement_capacity_upper_bound", "Horní mez nahrazovací kapacity", "bytů", 0),
        ("signed_net_stock_change_lower_bound", "Dolní mez podepsané čisté změny", "bytů", 0),
        ("signed_net_stock_change_upper_bound", "Horní mez podepsané čisté změny", "bytů", 0),
        ("unreplaced_stock_loss_lower_bound", "Dolní mez nenahrazené ztráty", "bytů", 0),
        ("existing_dwelling_count_lower_bound", "Dolní mez stávajících bytů", "bytů", 0),
    )
    for scenario in ("low", "central", "high"):
        srow = (h.get("scenario_summary") or {}).get(scenario) or {}
        status_entries = (h.get("metric_status") or {}).get(scenario) or {}
        if not srow:
            continue
        for field, label, unit, digits in capacity_fields:
            entry = status_entries.get(field) or {}
            value = _number(srow.get(field))
            usable = value is not None and entry.get("usable") is not False
            if not usable:
                continue
            if field in {
                "additional_capacity_lower_bound",
                "additional_capacity_upper_bound",
                "replacement_capacity_lower_bound",
                "replacement_capacity_upper_bound",
                "signed_net_stock_change_lower_bound",
                "signed_net_stock_change_upper_bound",
                "unreplaced_stock_loss_lower_bound",
                "existing_dwelling_count_lower_bound",
            }:
                pass
            scenario_label_cs = scenario_label(scenario, "capacity")
            scenario_rows.append(
                [
                    scenario_label_cs,
                    label,
                    cz_number(value, digits),
                    unit,
                    _status_label(entry.get("status"), entry.get("consumption_status")),
                ]
            )
            evidence_id = entry.get("evidence_id")
            if evidence_id:
                scenario_evidence.append(evidence_id)
                context.add_claim(
                    slug,
                    f"Kapacitní scénář {scenario_label_cs}",
                    f"{label} – {scenario_label_cs}",
                    evidence_ids=[evidence_id],
                    value=value,
                    unit=unit,
                    status=entry.get("consumption_status"),
                )
        # exact additional and ranges for chart/table
        gross = _number(srow.get("gross_new_stock_capacity_dwellings"))
        exact = _number(srow.get("potential_additional_dwellings"))
        lower = _number(srow.get("additional_capacity_lower_bound"))
        upper = _number(srow.get("additional_capacity_upper_bound"))
        scenario_label_cs = scenario_label(scenario, "capacity")
        if gross is not None:
            bar_values.append(
                (f"{scenario_label_cs}: hrubá nová kapacita", gross, None, None, "limited", "")
            )
        if exact is not None:
            bar_values.append(
                (f"{scenario_label_cs}: přesné dodatečné", exact, None, None, "exact", "")
            )
        elif lower is not None and upper is not None:
            bar_values.append(
                (f"{scenario_label_cs}: dodatečné (meze)", None, lower, upper, "bounded", "")
            )
    # summarize bounds table by scenario, preserving unavailable exact values
    bounds_rows = []
    for scenario in ("low", "central", "high"):
        srow = (h.get("scenario_summary") or {}).get(scenario) or {}
        if not srow:
            continue
        entries = (h.get("metric_status") or {}).get(scenario) or {}

        def cell(field, digits=0):
            entry = entries.get(field) or {}
            if entry.get("usable") is False:
                return "—"
            return _format_cell(srow.get(field), digits)

        static_difference_value = (
            static_requirement.get("static_difference")
            if scenario == "central" and static_requirement.get("comparison_available")
            else None
        )
        bounds_rows.append(
            [
                scenario_label(scenario, "capacity"),
                cell("gross_new_stock_capacity_dwellings"),
                cell("potential_additional_dwellings"),
                _range_cs(cell("additional_capacity_lower_bound"), cell("additional_capacity_upper_bound")),
                _range_cs(cell("replacement_capacity_lower_bound"), cell("replacement_capacity_upper_bound")),
                _range_cs(cell("signed_net_stock_change_lower_bound"), cell("signed_net_stock_change_upper_bound")),
                _range_cs(cell("existing_dwelling_count_lower_bound"), cell("existing_dwelling_count_upper_bound")),
                _format_cell(static_difference_value, 0)
                if static_difference_value is not None else "—",
            ]
        )
    joint_explanation = ""
    if static_requirement.get("available"):
        central_capacity = static_requirement["central_gross_new_stock"]
        comparison_available = static_requirement.get("comparison_available")
        deliverable = static_requirement.get("conditional_deliverable_gross_dwellings")
        requirement = static_requirement.get("remaining_gross_new_construction_requirement")
        scenario_cs = scenario_label(
            str(static_requirement.get("reference_scenario") or "recent"), "demography"
        )
        joint_explanation = (
            "<p><strong>Jak číst tři hlavní kapacitní údaje společně:</strong> "
            f"hrubý potenciál posuzovaných ploch ve střední variantě je "
            f"<strong>{cz_number(central_capacity, 0)} bytů</strong> (statická kapacita "
            "za celé plánovací období)."
        )
        if comparison_available and deliverable is not None and requirement is not None:
            joint_explanation += (
                f" Ve zbývajícím období do roku {context.effective_horizon} odpovídá "
                f"uvažovanému tempu výstavby přibližně <strong>{cz_number(deliverable, 0)} "
                "hrubých bytů</strong> a modelová potřeba nové výstavby v referenční "
                "variantě bydlení za totéž zbývající období je "
                f"<strong>{cz_number(requirement, 0)} bytů</strong> "
                f"(scénář „{html.escape(scenario_cs)}“)."
                " Statická kapacita a údaje za zbývající období se vztahují k různým "
                "obdobím, proto je nesrovnáváme jako stejné období. Nulový modelový "
                "požadavek neznamená nulovou poptávku po bytech."
            )
        else:
            joint_explanation += (
                " Ověřené srovnání s podmíněnou potřebou bydlení pro tento horizont není "
                "k dispozici; statická kapacita zůstává podmíněně použitelná."
            )
        joint_explanation += "</p>"
        if comparison_available and static_requirement.get("static_difference") is not None:
            difference = static_requirement["static_difference"]
            diff_ids = context.usable_evidence_ids(static_requirement.get("difference_evidence_ids") or [])
            numeric_ok = _claim_value_matches(context, diff_ids, difference)
            context.defer_claim(
                slug,
                "Kapacitní scénáře a meze",
                "Hrubá kapacita minus požadavek (statická kapacita, střední scénář)",
                evidence_ids=diff_ids,
                value=difference,
                unit="bytů",
                status="conditional",
                kind="finding_value" if numeric_ok and diff_ids else "derived_scenario_linkage",
                source_reference=(
                    ""
                    if numeric_ok and diff_ids
                    else "composition:scenario_linkage:"
                    f"{static_requirement.get('reference_scenario')}:"
                    "spatial_capacity_gross_minus_remaining_gross_requirement_dwellings"
                ),
                numeric_check=bool(numeric_ok and diff_ids),
            )
    body.append(
        _section(
            "Kapacitní scénáře a meze",
            joint_explanation
            + _value_bars(
            "Hrubá nová kapacita a meze dodatečných "
            "bytů podle scénářů. Meze nejsou přesné hodnoty; tabulka uvádí všechny hodnoty.",
                "bytů",
                bar_values,
            )
            + table_html(
                "Kapacitní scénáře – souhrn (byty)",
                [
                    ("Scénář", "text"),
                    ("Hrubá nová kapacita", "num"),
                    ("Přesné dodatečné", "num"),
                    ("Meze dodatečných", "text"),
                    ("Meze nahrazení", "text"),
                    ("Meze podepsané změny", "text"),
                    ("Meze stávajících bytů", "text"),
                    ("Hrubá kapacita minus požadavek (byty)", "num"),
                ],
                bounds_rows,
            )
            + (
                table_html(
                    "Kapacitní ukazatele podle scénářů s přesnou jednotkou",
                    [
                        ("Scénář", "text"),
                        ("Ukazatel", "text"),
                        ("Hodnota", "num"),
                        ("Jednotka", "text"),
                        ("Stav", "text"),
                    ],
                    scenario_rows,
                )
                if scenario_rows
                else ""
            )
            + _evidence_note(sorted(set(scenario_evidence)))
            + _caveat_box(
                "Hrubá nová stavební kapacita, přesné dodatečné byty, nahrazovací jednotky, "
                "nenahrazená ztráta zásoby, podepsaná čistá změna a podmíněné meze jsou "
                "odlišné pojmy. Sloupec „Hrubá kapacita minus požadavek“ náleží ke statické "
                "kapacitě středního scénáře a modelovému požadavku za zbývající období; "
                "nejde o srovnání kapacity a požadavku za stejné období. Meze nejsou "
                "povyšovány na přesné hodnoty a nedostupné hodnoty nejsou nulou. Kapacita "
                "není právně dostupným pozemkem, stavební připraveností ani zaručenou dodávkou."
            ),
        )
    )
    # reader inventory of plan-area categories and the modelled areas (#33)
    coverage_section = build_capacity_coverage_section(context, slug)
    if coverage_section:
        body.append(coverage_section)
    else:
        coverage = h.get("opportunity_coverage_summary") or {}
        if coverage.get("rows") is not None:
            body.append(
                _method_note(
                    f"Pokrytí příležitostí: {coverage.get('rows')} řádků; celkem "
                    f"{cz_number_or_dash(coverage.get('total_count'))} ploch a "
                    f"{_area_cs(coverage.get('total_gross_area_m2'))} hrubé výměry. "
                    "Některé plochy nejsou z kapacitního modelu vyloučeny jako nulové; jsou "
                    "uvedeny jako nemodelované nebo částečně pokryté."
                )
            )
    # compatible demand comparison: only when composition manifest admits consumable rows
    comparison_count = h.get("comparison_row_count") or 0
    comparison_rows = []
    comparison_ids = []
    if comparison_count:
        for row in context.scenario_linkage:
            status = str(row.get("spatial_capacity_demand_comparison_status") or "")
            if status != "conditional_demand_comparison":
                continue
            if str(row.get("horizon_year")) != str(context.effective_horizon):
                continue
            values = {
                "remaining_overlap_years": _number(
                    row.get("spatial_capacity_remaining_overlap_years")
                ),
                "remaining_gross_new_construction_requirement": _number(
                    row.get("spatial_capacity_remaining_gross_new_construction_requirement")
                ),
                "conditional_deliverable_gross_dwellings_within_remaining_overlap": _number(
                    row.get("spatial_capacity_conditional_deliverable_gross_dwellings")
                ),
            }
            ids = [
                row.get(column)
                for column in (
                    "spatial_capacity_remaining_overlap_years_evidence_id",
                    "spatial_capacity_remaining_gross_new_construction_requirement_evidence_id",
                    "spatial_capacity_conditional_deliverable_gross_dwellings_evidence_id",
                )
                if row.get(column)
            ]
            raw_scenario = str(row.get("scenario") or "")
            scenario_label_cs = scenario_label(raw_scenario, "demography")
            comparison_rows.append(
                [
                    scenario_label_cs,
                    str(row.get("horizon_year") or "—"),
                    _format_cell(values["remaining_overlap_years"], 2),
                    _format_cell(values["remaining_gross_new_construction_requirement"], 1),
                    _format_cell(
                        values["conditional_deliverable_gross_dwellings_within_remaining_overlap"],
                        1,
                    ),
                    comparison_status_cs(status),
                ]
            )
            comparison_ids.extend(ids)
            for key, label, unit, id_column in (
                (
                    "remaining_overlap_years",
                    "Zbývající překryv (roky)",
                    "let",
                    "spatial_capacity_remaining_overlap_years_evidence_id",
                ),
                (
                    "remaining_gross_new_construction_requirement",
                    "Zbývající hrubý požadavek na výstavbu",
                    "bytů",
                    "spatial_capacity_remaining_gross_new_construction_requirement_evidence_id",
                ),
                (
                    "conditional_deliverable_gross_dwellings_within_remaining_overlap",
                    "Podmíněně dodatelné hrubé byty ve zbývajícím překryvu",
                    "bytů",
                    "spatial_capacity_conditional_deliverable_gross_dwellings_evidence_id",
                ),
            ):
                value = values[key]
                if value is not None:
                    claim_ids = context.usable_evidence_ids([row.get(id_column)])
                    numeric_ok = _claim_value_matches(context, claim_ids, value)
                    context.add_claim(
                        slug,
                        "Srovnání s podmíněnou potřebou bydlení",
                        f"{label} – {scenario_label_cs}",
                        evidence_ids=claim_ids,
                        value=value,
                        unit=unit,
                        status="conditional",
                        kind="finding_value"
                        if numeric_ok and claim_ids
                        else "derived_scenario_linkage",
                        source_reference=f"composition:scenario_linkage:{raw_scenario}:{key}"
                        if not (numeric_ok and claim_ids)
                        else "",
                        numeric_check=numeric_ok and bool(claim_ids),
                    )
    if comparison_rows:
        preferred_comparison = next(
            (row for row in comparison_rows if row[0] == scenario_label("recent", "demography")),
            comparison_rows[0],
        )
        comparison_chart_rows = [
            (
                "Zbývající hrubý požadavek na výstavbu (byty)",
                _number(preferred_comparison[3]),
                None,
                None,
                "conditional",
                "",
            ),
            (
                "Podmíněně dodatelné hrubé byty (byty)",
                _number(preferred_comparison[4]),
                None,
                None,
                "conditional",
                "",
            ),
        ]
        comparison_chart_html = (
            _value_bars(
            "Srovnání podmíněného hrubého "
            "požadavku a podmíněně dodatelných hrubých bytů pro scénář "
            f"{html.escape(str(preferred_comparison[0]))} na horizontu "
            f"{html.escape(str(preferred_comparison[1]))}.",
                "bytů",
                [row for row in comparison_chart_rows if row[1] is not None],
            )
        )
        body.append(
            _section(
                "Slučitelné srovnání s podmíněnou potřebou bydlení",
                comparison_chart_html
                + table_html(
                    "Srovnání kapacity a podmíněné potřeby bydlení na efektivním horizontu",
                    [
                        ("Demografický scénář", "text"),
                        ("Horizont", "num"),
                        ("Zbývající překryv (roky)", "num"),
                        ("Zbývající hrubý požadavek (byty)", "num"),
                        ("Podmíněně dodatelné hrubé byty", "num"),
                        ("Stav srovnání", "text"),
                    ],
                    comparison_rows,
                )
                + _evidence_note(sorted(set(comparison_ids)))
                + _caveat_box(
                    "Srovnání je podmíněné a platí pouze pro vybraný validovaný scénář "
                    "podmíněné potřeby bydlení, shodný horizont a platný řez po rozhodném "
                    "datu plánování. Srovnává pouze údaje za zbývající období; statická "
                    "kapacita a její rozdíl jsou uvedeny výše, nikoli jako srovnání za stejné "
                    "období. Nejde o tržní poptávku, splněnou poptávku ani důkaz dostatečné "
                    "nabídky. Přebytek kapacity není automaticky realizovaná výstavba."
                ),
            )
        )
    else:
        withheld = h.get("comparison_withheld_reason")
        body.append(
            _section(
                "Srovnání s podmíněnou potřebou bydlení",
                _unavailable_note(
                    "Srovnání kapacity s podmíněnou potřebou bydlení není pro tento efektivní horizont "
                    f"({context.effective_horizon}) a vybraný validovaný scénář použito"
                    + (
                        f" ({html.escape(comparison_status_cs(withheld))})"
                        if withheld and comparison_status_cs(withheld) != "stav srovnání uveden v ověření"
                        else ""
                    )
                    + ". Původní delší srovnání se nepřenáší ani lineárně nepřepočítává; "
                    "statická kapacita výše zůstává podmíněně použitelná."
                )
                + (
                    '<details class="verification-details"><summary>Technické údaje srovnání</summary>'
                    f'<p class="ids">Původní důvod: <code>{html.escape(str(withheld))}</code></p></details>'
                    if withheld
                    else ""
                ),
            )
        )
    # interactive metric/scenario selector for the same gated capacity values
    profile_groups = ["low", "central", "high"]
    profile_groups = [
        group for group in profile_groups if (h.get("scenario_summary") or {}).get(group)
    ]
    profile_rows = {}
    for scenario in profile_groups:
        srow = (h.get("scenario_summary") or {}).get(scenario) or {}
        entries = (h.get("metric_status") or {}).get(scenario) or {}
        row = {}
        for field, label, kind in (
            ("gross_new_stock_capacity_dwellings", "Hrubá nová stavební kapacita (byty)", "bar"),
            (
                "conditional_net_residential_area_m2",
                "Podmíněná čistá rezidenční plocha (m²)",
                "bar",
            ),
            (
                "potential_additional_dwellings",
                "Přesné dodatečné byty (pouze pokud jsou dostupné)",
                "bar",
            ),
            ("additional_capacity_lower_bound", "Meze dodatečných bytů (dolní–horní)", "range"),
            (
                "replacement_capacity_lower_bound",
                "Meze nahrazovací kapacity (dolní–horní)",
                "range",
            ),
            (
                "signed_net_stock_change_lower_bound",
                "Meze podepsané čisté změny zásoby (dolní–horní)",
                "range",
            ),
            (
                "unreplaced_stock_loss_lower_bound",
                "Meze nenahrazené ztráty zásoby (dolní–horní)",
                "range",
            ),
            ("existing_dwelling_count_lower_bound", "Meze stávajících bytů (dolní–horní)", "range"),
        ):
            entry = entries.get(field) or {}
            if kind == "bar":
                value = _number(srow.get(field)) if entry.get("usable") is not False else None
                if value is None:
                    continue
                row[field] = {
                    "value": value,
                    "status": entry.get("status") or "limited",
                    "evidence_id": entry.get("evidence_id") or "",
                }
            else:
                base = field.replace("_lower_bound", "")
                lower = _number(srow.get(base + "_lower_bound"))
                upper = _number(srow.get(base + "_upper_bound"))
                lower_entry = entries.get(base + "_lower_bound") or {}
                upper_entry = entries.get(base + "_upper_bound") or {}
                if lower_entry.get("usable") is False:
                    lower = None
                if upper_entry.get("usable") is False:
                    upper = None
                if lower is None and upper is None:
                    continue
                row[field] = {
                    "lower": lower,
                    "upper": upper,
                    "status": lower_entry.get("status") or upper_entry.get("status") or "bounded",
                    "evidence_id": lower_entry.get("evidence_id")
                    or upper_entry.get("evidence_id")
                    or "",
                }
        profile_rows[scenario] = row
    profile_metrics = {}
    for metric_key, label, digits in (
        ("gross_new_stock_capacity_dwellings", "Hrubá nová stavební kapacita (byty)", 0),
        ("conditional_net_residential_area_m2", "Podmíněná čistá rezidenční plocha (m²)", 0),
        ("potential_additional_dwellings", "Přesné dodatečné byty (pouze pokud dostupné)", 0),
        ("additional_capacity_lower_bound", "Meze dodatečných bytů", 0),
        ("replacement_capacity_lower_bound", "Meze nahrazovací kapacity", 0),
        ("signed_net_stock_change_lower_bound", "Meze podepsané čisté změny zásoby", 0),
        ("unreplaced_stock_loss_lower_bound", "Meze nenahrazené ztráty zásoby", 0),
        ("existing_dwelling_count_lower_bound", "Meze stávajících bytů", 0),
    ):
        if any(metric_key in row for row in profile_rows.values()):
            profile_metrics[metric_key] = {"label": label, "digits": digits}
    if profile_metrics:
        context.page_profiles.setdefault(slug, {})["kapacitni_scenare"] = {
            "title": "Kapacitní scénáře podle ukazatelů",
            "unit": "byty / m²",
            "groups": profile_groups,
            "group_labels": {
                "low": scenario_label("low", "capacity"),
                "central": scenario_label("central", "capacity"),
                "high": scenario_label("high", "capacity"),
            },
            "metrics": profile_metrics,
            "rows": profile_rows,
            "note": "Podmíněné hodnoty; intervalové meze nejsou přesné odhady a chybějící hodnoty nejsou nulou.",
        }
        profile_config = html.escape(
            json.dumps(
                {"dataset": "profiles", "profile": "kapacitni_scenare"},
                ensure_ascii=False,
                separators=(",", ":"),
            )
        )
        body.append(
            '<section class="lvd-profile" id="profil-kapacity" '
            f'data-config="{profile_config}" aria-labelledby="profil-kapacity-h">'
            '<h3 id="profil-kapacity-h">Interaktivní výběr scénáře a ukazatele</h3>'
            '<p class="lvd-intro">Zvolte ukazatel a případně scénář. Přesné hodnoty jsou v tabulkách '
            "výše; bez JavaScriptu zůstávají tabulky a statický graf úplné.</p>"
            '<p class="lvd-nojs">Interaktivní přepínač potřebuje JavaScript. Tabulka a statický graf '
            "výše jsou úplnou alternativou.</p></section>"
        )
    if any(
        layer.get("domain") == "spatial-capacity"
        for layer in (context.map_data.get("layers") or [])
    ):
        body.append(f'<p><a href="{MAP_PAGE}.html">Zobrazit ověřené kapacitní vrstvy</a></p>')
    return {
        "slug": slug,
        "title": title,
        "body": "".join(body),
        "summary": "Podmíněná rozvojová kapacita, meze nejistoty a slučitelné srovnání s potřebou bydlení.",
    }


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


def _map_layer_status_text(layer):
    statuses = layer.get("coverage_statuses") or []
    if statuses:
        labels = []
        for item in statuses:
            label = _constraint_catalog_status({"coverage_status": item})[1]
            if label not in labels:
                labels.append(label)
        return "; ".join(labels)
    statuses = sorted(
        {
            str((feature.get("properties") or {}).get("status") or "")
            for feature in layer.get("features") or []
            if (feature.get("properties") or {}).get("status")
        }
    )
    if statuses:
        return "; ".join(_status_label(status) for status in statuses)
    return _status_label("validated_with_limitations")


# General statements that apply to every map layer; on reader pages they are stated
# once above the layer cards instead of in each card (the interactive map data keeps
# the full per-layer texts).
MAP_GENERAL_SENTENCE_PATTERNS = (
    r"Vizuální překryv v mapě[^.]*\.",
    r"Právní závěry a způsobilost k výstavbě vycházejí z (?:příslušných )?ověřených podkladů\.",
    r"Chybějící nebo (?:částečná|neúplná|neúplné)[^.]*?ověřenou nepřítomností (?:omezení|jevu)\.",
    r"[Dd]atum sestavení webu ani datum územního plánu nejsou datem platnosti vrstvy(?: omezení)?\.",
    r"Ověřená vrstva omezení převzatá z ověřeného běhu\.",
)
MAP_SHARED_NOTES = (
    "Vizuální překryv v mapě je orientační: ukazuje jen vzájemnou polohu vrstev, "
    "není právním závěrem ani rozhodnutím o povolení stavby. Právní závěry a způsobilost "
    "k výstavbě vycházejí z příslušných ověřených podkladů; u záplavových území ověřte "
    "konkrétní rozhodnutí vodoprávního úřadu.",
    "Chybějící nebo neúplná vrstva neznamená, že omezení v území neexistuje.",
    "Datum sestavení webu ani datum územního plánu nejsou datem platnosti vrstvy; "
    "platnost je u každé vrstvy uvedena zvlášť.",
)
LEGAL_STATUS_SENTENCE = re.compile(r"\s*Právní stav podle ověřených dat:\s*([^.]+)\.")


def _map_card_text(text):
    """Return (card text without general statements, legal status label or None)."""
    raw = str(text or "")
    legal = None
    match = LEGAL_STATUS_SENTENCE.search(raw)
    if match:
        legal = match.group(1).strip()
        raw = LEGAL_STATUS_SENTENCE.sub("", raw)
    raw = re.sub(
        r";\s*datum sestavení webu ani datum územního plánu nejsou datem platnosti vrstvy(?: omezení)?\.",
        ".",
        raw,
    )
    for pattern in MAP_GENERAL_SENTENCE_PATTERNS:
        raw = re.sub(pattern, "", raw)
    raw = re.sub(r"\s{2,}", " ", raw).strip()
    return raw or None, legal


def _map_shared_notes_html():
    return (
        '<aside class="map-layers-shared" role="note" data-text-key="map-shared-notes">'
        "<p><strong>Platí pro všechny vrstvy</strong></p><ul>"
        + "".join(f"<li>{html.escape(note)}</li>" for note in MAP_SHARED_NOTES)
        + "</ul></aside>"
    )


def _map_layer_descriptions_html(map_data):
    layers = map_data.get("layers") or []
    if not layers:
        return ""
    cards = []
    for index, layer in enumerate(layers):
        title = html.escape(str(layer.get("title") or layer.get("id")))
        layer_id = html.escape(str(layer.get("id") or ""))
        legend = _map_layer_legend_entries_html(layer, f"desc-swatch-{index}")
        description, legal = _map_card_text(layer.get("description"))
        coverage, coverage_legal = _map_card_text(layer.get("coverage_note"))
        validity, _validity_legal = _map_card_text(
            layer.get("validity_note") or layer.get("validity_short")
        )
        legal = legal or coverage_legal
        status = html.escape(str(_map_layer_status_text(layer) or "—"))
        rows = [("Pokrytí a omezení", coverage)]
        if legal:
            rows.append(("Právní stav", legal))
        rows.append(("Datum a platnost", validity))
        cards.append(
            f'<article class="map-layer-card" id="map-layer-{layer_id}">'
            f"<h3>{title}</h3>"
            f'<p class="map-layer-meta">{layer.get("feature_count", 0)} prvků · '
            f"{html.escape(_domain_label(str(layer.get('domain') or '')))}</p>"
            f'<div class="map-layer-card-legend">{legend}</div>'
            f'<p class="map-layer-meaning">{html.escape(description or "—")}</p>'
            '<details class="layer-details"><summary>Pokrytí, platnost a stav ověření</summary>'
            "<dl>"
            + "".join(
                f"<dt>{html.escape(label)}</dt><dd>{html.escape(value or '—')}</dd>"
                for label, value in rows
            )
            + f"<dt>Stav ověření</dt><dd>{status}</dd></dl></details></article>"
        )
    return _section(
        "Co která vrstva znamená",
        _map_shared_notes_html()
        + '<div class="map-layer-cards">'
        + "".join(cards)
        + "</div>"
        + _method_note(
            "Legenda u každé vrstvy odpovídá jejímu skutečnému zobrazení v interaktivní mapě; "
            "vzory výplní a typy obrysů rozlišují vrstvy i bez spoléhání na barvu."
        ),
        anchor="popis-mapovych-vrstev",
    )


def _map_catalog_cards_html(entries):
    cards = []
    for entry in entries:
        category_label = {
            "flood": "Záplavové území",
            "soil": "Ochrana zemědělské půdy",
            "other": "Další omezení",
        }.get(entry.get("category"), "Omezení")
        offered = (
            "Ano – samostatný přepínač v interaktivní mapě"
            if entry.get("offered_as_layer")
            else "Ne – v této edici bez přepínače vrstvy"
        )
        title = html.escape(str(entry.get("title") or entry.get("key") or "—"))
        status = html.escape(str(entry.get("status_label") or entry.get("status") or "—"))
        coverage, legal = _map_card_text(entry.get("coverage_note"))
        validity, _validity_legal = _map_card_text(entry.get("validity_note"))
        legal_html = (
            f"<p><strong>Právní stav:</strong> {html.escape(legal)}</p>" if legal else ""
        )
        cards.append(
            '<article class="map-catalog-card">'
            f'<p class="map-catalog-meta">{html.escape(category_label)} · '
            f"{html.escape(offered)}</p>"
            f"<h3>{title}</h3>"
            f"<p><strong>Stav ověřeného pokrytí:</strong> {status}</p>"
            + legal_html
            + '<details class="layer-details"><summary>Pokrytí a platnost</summary>'
            f"<p><strong>Pokrytí a omezení:</strong> {html.escape(coverage or '—')}</p>"
            f"<p><strong>Datum a platnost:</strong> {html.escape(validity or '—')}</p>"
            "</details></article>"
        )
    return '<div class="map-catalog-grid">' + "".join(cards) + "</div>"


def _constraint_catalog_html(map_data):
    catalog = map_data.get("constraint_catalog") or {}
    if not catalog:
        return ""
    if catalog.get("included") is False:
        return _section(
            "Záplavová území, ochrana zemědělské půdy a další omezení",
            _caveat_box(
                catalog.get("note")
                or "Vrstvy omezení nejsou součástí této publikované sestavy."
            ),
            anchor="omezeni-a-puda",
        )
    entries = catalog.get("entries") or []
    if not entries:
        return ""
    primary_keys = {
        "flood_active_zone",
        "flood_q100",
        "soil_protection",
    }
    primary = [
        entry
        for entry in entries
        if entry.get("category") in {"flood", "soil"}
        and (
            entry.get("key") in primary_keys
            or entry.get("key", "").startswith("flood_q")
            or entry.get("key", "").startswith("soil_class:")
        )
    ]
    secondary = [
        entry
        for entry in entries
        if entry.get("category") == "other"
    ]
    parts = [
        _method_note(
            _map_card_text(catalog.get("note"))[0]
            or "Nabídka vrstev odpovídá ověřeným datům této edice."
        ),
        _map_shared_notes_html(),
    ]
    if primary:
        parts.append(_map_catalog_cards_html(primary))
    if secondary:
        parts.append(
            '<details class="verification-details"><summary>Další ověřená omezení, chybějící a ověřeně nepřítomné vrstvy ('
            + str(len(secondary))
            + ")</summary>"
            + _map_catalog_cards_html(secondary)
            + "</details>"
        )
    return _section(
        "Záplavová území, ochrana zemědělské půdy a další omezení",
        "".join(parts),
        anchor="omezeni-a-puda",
    )


def _map_availability_html(map_data):
    availability = map_data.get("availability") or []
    limitations = map_data.get("limitations") or []
    parts = []
    if availability:
        items = []
        for entry in availability:
            status_class = "is-available" if entry.get("available") else "is-unavailable"
            items.append(
                f'<li class="geo-availability-item {status_class}">'
                f'<strong>{html.escape(str(entry.get("title") or entry.get("key") or ""))}</strong>: '
                f'{html.escape(str(entry.get("status_label") or "—"))}</li>'
            )
        parts.append(
            '<ul class="geo-availability-list">' + "".join(items) + "</ul>"
            '<p class="geo-note">Chybějící nebo neúplné pokrytí není ověřenou nepřítomností '
            "jevu. Statický přehled bez JavaScriptu zobrazuje výchozí ověřené vrstvy a jeho "
            "legenda odpovídá jim; úplný katalog omezení je níže.</p>"
        )
    if limitations:
        parts.append(
            _caveat_box(" ".join(html.escape(str(item)) for item in limitations))
        )
    if not parts:
        return ""
    return _section(
        "Dostupnost vrstev a omezení",
        "".join(parts),
        anchor="dostupnost-vrstev",
    )


def build_maps_page(context: PublicationContext):
    slug = MAP_PAGE
    title = "Mapy"
    map_data = context.map_data or {}
    body = [
        f"<h1>{html.escape(title)}</h1>",
        '<p class="lead geo-page-lead">Najděte místo nebo plochu, zapněte vrstvy a přečtěte '
        "si, co o něm říkají ověřené podklady.</p>",
    ]
    if not map_data.get("available"):
        body.append(
            _unavailable_note(
                "Žádná ověřená geoprostorová vrstva není pro tuto publikaci k dispozici; "
                "mapy se nevytvářejí z neověřených ani dopočtených geometrií."
            )
        )
        availability_html = _map_availability_html(map_data)
        if availability_html:
            body.append(availability_html)
        catalog_html = _constraint_catalog_html(map_data)
        if catalog_html:
            body.append(catalog_html)
        return {
            "slug": slug,
            "title": title,
            "body": "".join(body),
            "summary": "Mapy nejsou v tomto běhu k dispozici.",
        }
    static_svg = _static_map_svg(map_data)
    layer_rows = []
    for layer in map_data.get("layers") or []:
        source_bits = []
        for item in layer.get("source") or []:
            provider = item.get("provider") or "zdroj podle registru zdrojů"
            bit = provider + (f" ({item.get('license')})" if item.get("license") else "")
            if bit not in source_bits:
                source_bits.append(bit)
        source_attr = "; ".join(source_bits[:3])
        dates = layer.get("source_reference_dates") or {}
        date_text = _spatial_dates_text(dates) if dates else ""
        if layer.get("parent_layer") in {"constraint_layers", "residential_areas"} or layer.get("derived_from"):
            date_text = layer.get("validity_short") or layer.get("validity_note") or "—"
        layer_rows.append(
            [
                layer.get("title") or layer.get("id"),
                _domain_label(str(layer.get("domain") or "")),
                str(layer.get("feature_count") or 0),
                _map_layer_status_text(layer),
                source_attr or "ověřený zdroj",
                date_text or "—",
            ]
        )
        context.add_claim(
            slug,
            "Mapová vrstva",
            f"Vrstva {layer.get('title') or layer.get('id')} ({layer.get('feature_count')} prvků)",
            kind="map_layer",
            evidence_ids=(),
            source_reference=f"geospatial:{layer.get('domain')}:{layer.get('id')}",
            note=layer.get("coverage_note") or "",
        )
    config = html.escape(
        json.dumps(
            {
                "dataset": "geoMap",
                "layers": [
                    {
                        "id": layer["id"],
                        "title": layer["title"],
                        "color": layer["color"],
                        "default_visible": layer["default_visible"],
                        "feature_count": layer["feature_count"],
                        "kind": layer["kind"],
                        "ui_group": layer.get("ui_group"),
                    }
                    for layer in map_data["layers"]
                ],
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
    )
    map_html = (
        '<div class="geo-container">'
        f'<div class="geo-static-fallback">{static_svg}</div>'
        f'<section class="geo-map" id="geo-map" data-config="{config}" '
        'aria-labelledby="geo-map-h">'
        '<h2 id="geo-map-h" class="geo-sr">Interaktivní mapa ověřených vrstev</h2>'
        '<p class="geo-nojs">Interaktivní mapa potřebuje JavaScript. Statická mapa s legendou '
        "a přehled dostupnosti vrstev pod mapou zůstávají dostupné i bez něj.</p>"
        "</section></div>"
    )
    body.append(map_html)
    body.append("<!--geo-map-after-->")
    availability_html = _map_availability_html(map_data)
    descriptions_html = _map_layer_descriptions_html(map_data)
    catalog_html = _constraint_catalog_html(map_data)
    skipped = map_data.get("skipped") or []
    source_table = _exact_values(table_html(
        "Přehled mapových vrstev",
        [
            ("Vrstva", "text"),
            ("Doména", "text"),
            ("Prvků", "num"),
            ("Stav", "text"),
            ("Zdroj a licence", "text"),
            ("Platnost / referenční data", "text"),
        ],
        layer_rows,
    ), "Zobrazit tabulku všech vrstev se zdroji, licencemi a daty")
    source_details = (
        '<section id="zdroje-mapovych-vrstev"><h2>Zdroje, licence a referenční data mapových vrstev</h2>'
        + source_table
        + _method_note(
            "Mapa je pouze prezentační. Autoritativní analytická geometrie zůstává "
            "v ověřených upstream bězích v EPSG:5514; webové vrstvy jsou EPSG:4326/CRS84. "
            "Geometrie v mapě je deterministicky zjednodušená pouze pro zobrazení "
            "(Douglas-Peucker v zobrazovacích souřadnicích, tolerance 0,6 jednotky SVG); "
            "analytické plochy se z ní nepřepočítávají. Mapa nepoužívá externí podkladové "
            "dlaždice, CDN ani síťové služby."
        )
        + (
            _caveat_box(
                "Některé vrstvy nebyly do mapy zařazeny: "
                + "; ".join(
                    f"{item.get('domain')}/{item.get('layer')}: {item.get('reason')}"
                    for item in skipped
                )
                + ". Prázdná nebo nedostupná vrstva není považována za nulový výskyt ani "
                "za ověřenou nepřítomnost jevu."
            )
            if skipped
            else ""
        )
        + '<p><a href="assets/data/geoMap.json">Stáhnout data mapových vrstev (JSON, '
        "prezentační výřezy se zjednodušenou geometrií)</a></p>"
        + _method_note(
            "Sídelní hustota je v ověřených výstupech agregovaná tabulková metrika bez "
            "geometrických buněk v exportovaných mapových vrstvách; proto se v mapě "
            "nezobrazuje jako plošná vrstva a je popsána v sekci Území a parcely."
        )
        + "</section>"
    )
    below_parts = [availability_html, descriptions_html, catalog_html, source_details]
    body.extend(part for part in below_parts if part)
    return {
        "slug": slug,
        "title": title,
        "body": "".join(body),
        "summary": "Ověřené mapové vrstvy území, plánování, bydlení, kapacity, záplavových území a ochrany půdy s vyhledáváním a popisy.",
    }


def _source_attribution_rows(context):
    rows = []
    seen = set()
    for source_id, info in _public_source_entries(context).items():
        key = (
            info.get("provider"),
            info.get("title") or info.get("metadata_title"),
            info.get("url"),
            info.get("license"),
        )
        if key in seen:
            continue
        seen.add(key)
        url = str(info.get("url") or "")
        provider = str(info.get("provider") or info.get("family") or "—")
        title = str(info.get("title") or info.get("metadata_title") or source_id)
        license_text = str(info.get("license") or "—")
        rows.append([provider, title, url, license_text])
    return rows


def _is_code_like(text):
    return bool(re.fullmatch(r"[A-Za-z0-9_./:+-]+", str(text or "").strip()))


def _limitation_lists(items):
    readable, technical = [], []
    domain_prefix = re.compile(
        r"^(?:demography|finance|rud|fiscal|housing|housing-demand|spatial|"
        r"spatial-planning|spatial-capacity|cross-domain):"
    )
    for item in items or []:
        original = str(item).strip()
        if not original:
            continue
        text = original
        if domain_prefix.match(text):
            remainder = domain_prefix.sub("", text, count=1).strip()
            if remainder and remainder[0].isupper():
                text = remainder
        first_chunk = text.split(";", 1)[0]
        has_czech = bool(re.search(r"[áčďéěíňóřšťúůýžÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ]", text))
        starts_lower = bool(text) and text[0].islower()
        if (
            not _is_code_like(text)
            and not starts_lower
            and "_" not in first_chunk
            and (has_czech or " " in text)
        ):
            readable.append(text)
        else:
            technical.append(original)
    return readable, technical


def _limitations_block(items, title="Omezení"):
    readable, technical = _limitation_lists(items)
    html_parts = []
    if readable:
        html_parts.append(
            "<ul>" + "".join(f"<li>{html.escape(item)}</li>" for item in readable) + "</ul>"
        )
    if technical:
        html_parts.append(
            '<details class="verification-details"><summary>Technické kódy omezení ('
            + str(len(technical))
            + ')</summary><p class="ids">' 
            + ", ".join(f"<code>{html.escape(item)}</code>" for item in technical)
            + "</p></details>"
        )
    if not html_parts:
        return ""
    return f"<h3>{html.escape(title)}</h3>" + "".join(html_parts)


def _method_scenario_catalogues(context):
    parts = []
    parts.append(
        _caveat_box(
            "Scénáře jsou podmíněné varianty podle ověřených vstupů. Nejsou předpovědí, "
            "pravděpodobnostním odhadem, právním nárokem ani strategickým doporučením. "
            "Číselné hodnoty a parametry níže pocházejí z připnutých ověřených souborů; "
            "kde vstup v běhu není k dispozici, je to výslovně uvedeno.",
            title="Jak číst scénáře",
        )
    )
    parts.append(
        table_html(
            "Rodiny scénářů a jejich význam",
            [("Rodina scénářů", "text"), ("Co mění", "text")],
            [
                [
                    "Demografické scénáře",
                    "migraci, plodnost, úmrtnost nebo výchozí věkovou strukturu populace",
                ],
                [
                    "Předpoklady bydlení (profil domácností a zásoba bytů)",
                    "velikost a počet domácností, obsazenost bytů, uvolňování a obnovu zásoby",
                ],
                [
                    "Srovnání nové výstavby",
                    "dodávku nových bytů vůči historické intenzitě výstavby",
                ],
                [
                    "Fiskální scénáře",
                    "populační vstup spolu s právním rámcem, daňovým základem a jeho citlivostí",
                ],
                [
                    "Kapacitní scénáře",
                    "analytické předpoklady hustoty, podílu bydlení, srážek, realizace a doby dodání",
                ],
            ],
        )
    )
    if "demography" in context.domains:
        catalogue = demographic_scenario_catalogue(context)
        block = (
            f'<p class="scenario-family">Rodina: <strong>demografický scénář</strong>. '
            f"Referenční scénář: <strong>{html.escape(catalogue.get('reference_label') or '—')}</strong>.</p>"
        )
        if catalogue.get("entries"):
            block += _method_note(
                html.escape(catalogue["common_cs"]),
                title="Společná nastavení demografických scénářů",
            )
            block += _scenario_cards(catalogue["entries"])
        else:
            block += _unavailable_note(
                "Podrobné definice demografických scénářů nejsou v ověřených vstupech k dispozici."
            )
        parts.append(f'<section class="method-subsection" id="scenare-demografie">{block}</section>')
    if "housing-demand" in context.domains:
        hc = housing_scenario_catalogue(context)
        block = (
            f'<p class="scenario-family">Rodina: <strong>{html.escape(hc["family"])}</strong>. '
            f"Vybraný profil domácností: <strong>{html.escape(hc['profile_label'])}</strong>; "
            f"vybraná zásoba bytů: <strong>{html.escape(hc['stock_label'])}</strong>.</p>"
        )
        if hc.get("selected_rows"):
            block += table_html(
                "Společná nastavení vybraného profilu a zásoby bytů",
                [("Předpoklad", "text"), ("Hodnota", "text"), ("Charakter", "text")],
                hc["selected_rows"],
            )
        else:
            block += _unavailable_note(
                "Číselné hodnoty společných předpokladů bydlení nejsou v ověřeném souboru parametrů k dispozici."
            )
        if hc.get("profiles_table"):
            block += "<h3>Profily domácností</h3>" + table_html(
                "Přehled profilů domácností",
                [("Profil", "text"), ("Odchylka od společného základu", "text")],
                hc["profiles_table"],
            )
        if hc.get("stocks_table"):
            block += "<h3>Zásoba a obnova bytů</h3>" + table_html(
                "Přehled variant zásoby bytů",
                [("Varianta zásoby", "text"), ("Odchylka od společného základu", "text")],
                hc["stocks_table"],
            )
        if hc.get("construction_table"):
            block += "<h3>Srovnání dodávky nové výstavby</h3>" + table_html(
                "Scénáře srovnání nové výstavby",
                [("Scénář výstavby", "text"), ("Předpis", "text")],
                hc["construction_table"],
            )
        if hc.get("turnover_table"):
            block += "<h3>Obměna obyvatel a bytů</h3>" + table_html(
                "Předpoklady obměny",
                [("Předpoklad", "text"), ("Hodnota", "text")],
                hc["turnover_table"],
            )
        block += _caveat_box(
            "Bytové scénáře nejsou tržní poptávkou, finančně proveditelnou výstavbou ani právně "
            "dostupnou kapacitou; domácnost není byt a byt není obyvatel. Předpoklady jsou "
            "modelové vstupy ověřeného bytového běhu, nikoli zákonné normy."
        )
        parts.append(f'<section class="method-subsection" id="scenare-bydleni">{block}</section>')
    if "fiscal" in context.domains:
        fc = fiscal_scenario_catalogue(context)
        block = (
            f'<p class="scenario-family">Rodina: <strong>{html.escape(fc["family"])}</strong>.</p>'
            + table_html(
                "Fiskální předpoklady a právní rámec",
                [("Předpoklad", "text"), ("Hodnota", "text"), ("Charakter", "text")],
                fc.get("rows") or [],
            )
        )
        block += "<h3>Společné předpoklady fiskálního modelu</h3>"
        if fc.get("assumptions"):
            block += "<ul>" + "".join(
                f"<li>{html.escape(item)}</li>" for item in fc["assumptions"]
            ) + "</ul>"
        else:
            block += _unavailable_note(
                "Podrobný seznam předpokladů fiskálního modelu není v ověřeném souboru "
                "parametrů k dispozici."
            )
        if fc.get("technical_rows"):
            block += (
                '<details class="verification-details"><summary>Technické identifikátory právního režimu</summary>'
                + table_html(
                    "Technické identifikátory právního rámce",
                    [("Údaj", "text"), ("Hodnota", "text")],
                    fc["technical_rows"],
                )
                + "</details>"
            )
        block += _caveat_box(
            "Budoucí právní úprava a budoucí daňový základ jsou podmíněné předpoklady, nikoli "
            "garance. Fiskální výsledky nezahrnují všechny příjmy a výdaje obce, nejsou jejím "
            "rozpočtem ani čistým přínosem a nezahrnují kauzalitu."
        )
        parts.append(f'<section class="method-subsection" id="scenare-fiskalni">{block}</section>')
    if "spatial-capacity" in context.domains:
        cc = capacity_scenario_catalogue(context)
        block = (
            '<p class="scenario-family">Rodina: <strong>scénář rozvojové kapacity</strong>. '
            "Hodnoty jsou podmíněné analytické předpoklady modelu, nikoli zákonné limity.</p>"
        )
        if cc.get("rows"):
            block += table_html(
                "Kapacitní scénáře – hodnoty předpokladů",
                [
                    ("Kapacitní scénář", "text"),
                    ("Předpoklad", "text"),
                    ("Hodnota", "text"),
                    ("Jednotka", "text"),
                    ("Charakter", "text"),
                ],
                [
                    [
                        row["scenario_label"],
                        row["parameter_label"],
                        row["value"],
                        row["unit"] or "—",
                        _capacity_status_text(row["status"]),
                    ]
                    for row in cc["rows"]
                ],
            )
        else:
            block += _unavailable_note(
                "Číselné předpoklady kapacitních scénářů nejsou v ověřeném souboru k dispozici."
            )
        if cc.get("density_context"):
            block += "<h3>Pozorovaný kontext hustoty (hrubá mřížka)</h3>" + table_html(
                "Pozorované hodnoty hustoty z hrubé mřížky",
                [
                    ("Kontext", "text"),
                    ("Hodnota", "text"),
                    ("Jednotka", "text"),
                    ("Charakter", "text"),
                ],
                [
                    [
                        _capacity_unit_context_label(row.get("parameter")),
                        row.get("value") or "—",
                        row.get("unit") or "—",
                        _capacity_status_text(row.get("status")),
                    ]
                    for row in cc["density_context"]
                    if "all_eligible_cells" in str(row.get("parameter") or "")
                ],
            )
        block += _caveat_box(
            "Hustoty 12/20/30 bytů/ha jsou ilustrativní výchozí předpoklady, nikoli zákonný limit. "
            "Pozorovaná hustota z hrubé mřížky má jiný jmenovatel než čistá rezidenční plocha. "
            "Meze nejsou přesné hodnoty a nedostupné hodnoty nejsou nulou."
        )
        parts.append(f'<section class="method-subsection" id="scenare-kapacity">{block}</section>')
    return "".join(parts)


def build_method_page(context: PublicationContext):
    slug = METHOD_PAGE
    m = context.manifest
    body = [
        "<h1>Zdroje, metodika a omezení</h1>",
        '<p class="lead">Jak byla tato publikace sestavena, co je deterministický výpočet, '
        "co je podmíněný scénář, odkud pocházejí data a co lze ověřit.</p>",
        _section(
            "Původ a rozsah publikace",
            f"<p>Obec: <strong>{html.escape(context.town)}</strong> (kód {html.escape(context.code)}), "
            f"okres {html.escape(str(context.municipality.get('district') or '—'))}.</p>"
            f"<p>Efektivní horizont publikace: <strong>{html.escape('— (bez projekce)' if context.effective_horizon is None else str(context.effective_horizon))}</strong>. "
            "Všechny roční scénářové řady, tabulky, grafy a datové soubory jsou omezeny na tento horizont.</p>"
            f"<p>Zahrnuté domény: {html.escape(', '.join(_domain_label(domain) for domain in context.domains))}.</p>"
            '<p class="ids">Kontrakt publikace: '
            f"<code>{PUBLICATION_CONTRACT_VERSION}</code>; kompoziční kontrakt: "
            f"<code>{COMPOSITION_CONTRACT_VERSION}</code>; analytický otisk vstupu: "
            f"<code>{html.escape(str(context.composition['digest']))}</code>.</p>"
            + table_html(
                "Stav ověření vstupních analytických běhů",
                [
                    ("Doména", "text"),
                    ("Stav ověření", "text"),
                    ("Kontrakt", "text"),
                    ("Podrobný upstream běh", "text"),
                ],
                [
                    [
                        _domain_label(domain),
                        domain_status_cs(
                            (m.get("domains") or {}).get(domain, {}).get("status")
                        ),
                        str(
                            (m.get("domains") or {}).get(domain, {}).get("contract_version") or "—"
                        ),
                        "ověřen a použit"
                        if context.upstream_available(domain)
                        else "nelokalizován (použity jen kompoziční souhrny)",
                    ]
                    for domain in context.domains
                ],
            )
            + '<details class="verification-details"><summary>Technické otisky vstupních domén</summary>'
            + table_html(
                "Technické analytické otisky vstupních domén",
                [("Doména", "text"), ("Analytický otisk", "text")],
                [
                    [
                        _domain_label(domain),
                        str(
                            (m.get("domains") or {}).get(domain, {}).get("analytical_fingerprint")
                            or "—"
                        ),
                    ]
                    for domain in context.domains
                ],
            )
            + "</details>"
            # An approval statement, not a caveat: it must not count toward the caveat limit.
            + (
                f'<p class="release-scope">{_release_scope_note(context)}</p>'
                if context.release
                else ""
            ),
            anchor="rozsah",
        ),
        _section(
            "Scénáře a předpoklady",
            _method_scenario_catalogues(context),
            anchor="scenare",
        ),
        _section(
            "Slovník pojmů",
            '<dl class="glossary">'
            + "".join(
                f'<dt id="{anchor}">{html.escape(term)}</dt><dd>{html.escape(definition)}</dd>'
                for anchor, term, definition in GLOSSARY_TERMS
            )
            + "</dl>",
            anchor="slovnik",
        ),
    ]
    # per-domain methodology and limits
    method_sections = []
    domain_method = {
        "demography": "Historická bilance a podmíněné kohortní projekce jsou převzaty z ověřeného demografického běhu. Census a roční stav mají odlišná data a nejsou zaměňovány.",
        "finance": "Finanční ukazatele jsou převzaty z ověřeného finančního běhu; schválené a upravené rozpočty nejsou směšovány se skutečností. Vybraný dluh je nestatutárně ohraničený ukazatel vybraných účtů.",
        "rud": "Zákonné podíly a modelové výnosy jsou převzaty z ověřeného RUD běhu s připnutými právními obdobími; budoucí právní úprava je podmíněný předpoklad, nikoli garance. Kumulativní rozdíl RUD není celkovým rozpočtem obce.",
        "fiscal": "Fiskální scénáře jsou podmíněné důsledky demografických scénářů podle ověřeného modelu RUD; nejde o rozpočtovou prognózu ani čistý přínos obce.",
        "housing": "Bytová výstavba, Census 2021 a stáří domovního fondu jsou převzaty z ověřeného bytového běhu; neobydlené byty nejsou automaticky volné a stáří domu nevypovídá o technickém stavu.",
        "housing-demand": "Podmíněné požadavky na bydlení vycházejí z rekonstruované výchozí zásoby a explicitních předpokladů; nejsou tržní poptávkou, finančně proveditelnou výstavbou ani právně dostupnou kapacitou.",
        "spatial": "Prostorové ukazatele jsou převzaty z ověřeného prostorového běhu. Registrované kategorie pozemků nejsou fyzickým pokryvem ani využitím; registrované byty nejsou obydlené byty ani počet obyvatel.",
        "spatial-planning": "Do kapacity vstupují pouze účinné a ověřené plánovací plochy; návrhy a překonané dokumenty jsou vyloučeny. Ověřená omezení nejsou sama o sobě právním zákazem ani automatickou srážkou.",
        "population-peers": "Srovnávací obce mají podobný počet obyvatel v prvním roce období (50–150 % obce) a leží v okruhu, který se zvětšuje, dokud jich není dost; výběr je po celé období stejný a obce se změnou území jsou vyřazeny. Míry jsou na 1 000 obyvatel ke středu roku, medián a kvartily se zveřejňují jen při dostatečném počtu obcí. Srovnání je popisné, nevysvětluje příčiny a srovnávací obce nejsou cílem ani kontrolní skupinou.",
        "waste": "Množství odpadu vychází z hlášení obcí ministerstvu životního prostředí v úpravě vydavatele Odpady v datech; hlášené a započtené množství držíme odděleně. Výdaje a příjmy jsou skutečné částky z rozpočtu obce na paragrafech 3721–3729, investice v nich nejsou. Kilogramy i koruny dělíme stejným počtem obyvatel k 1. lednu. Srovnávací obce mají podobný počet obyvatel v prvním roce období a hledáme je v okruhu, který se zvětšuje, dokud jich není dost; medián zveřejňujeme jen při dostatečném počtu obcí.",
        "spatial-capacity": "Kapacita je podmíněný plánovací výpočet s oddělenými hrubými, přesnými, nahrazovacími, ztrátovými a intervalovými pojmy. Meze nejsou přesné hodnoty a nedostupné hodnoty nejsou nulou; kapacita není stavební připraveností ani právně dostupným pozemkem.",
    }
    if "demography" in context.domains:
        migration = demography_migration_data(context)
        if migration.get("status") == "present" and migration.get("coverage"):
            domain_method["demography"] = (
                "Historická bilance a podmíněné kohortní projekce jsou převzaty z "
                "ověřeného demografického běhu. Vnitrostátní stěhování mezi českými "
                "obcemi pochází z API Mobilita ČSÚ (připnuté roční odpovědi a /TimeInfo "
                "jako doklad dostupnosti let). Census a roční stav mají odlišná data a "
                "nejsou zaměňovány."
            )
    for domain in context.domains:
        scope = context.scope_note(domain)
        readable_issues = list(
            dict.fromkeys(_human_scope_issue(issue) for issue in scope.get("issues") or [])
        )
        limitations = scope.get("limitations") or []
        unavailable = scope.get("unavailable_areas") or []
        detail = f"<p>{html.escape(domain_method.get(domain, _domain_label(domain)))}</p>"
        if readable_issues:
            detail += "<p>Omezení pokrytí: " + html.escape("; ".join(readable_issues)) + ".</p>"
        if unavailable:
            detail += "<p>Výslovně nedostupné oblasti: " + html.escape(
                "; ".join(
                    f"{_human_unavailable(item)[1]} – {_human_unavailable(item)[2]}"
                    if isinstance(item, dict)
                    else str(item)
                    for item in unavailable
                )
            ) + ".</p>"
        detail += _limitations_block(limitations, "Omezení běhu domény")
        method_sections.append(
            f'<section class="method-subsection"><h3>{html.escape(_domain_label(domain))}</h3>{detail}</section>'
        )
    body.append(_section("Metodika podle domén", "".join(method_sections)))
    peer_data = getattr(context, "peer_migration", None) or {}
    derived_parts = [
        "<p><strong>Srovnání stěhování s podobně velkými obcemi.</strong> Odvozený ukazatel "
        "vychází z ověřeného panelu <code>annual_construction.csv</code> a pevné skupiny "
        "podobně velkých obcí <code>peer_membership.csv</code> z analytického běhu bydlení. "
        "Za poslední tři společné úplné pozorované roky se u každé obce sečtou přistěhovalí, "
        "vystěhovalí a saldo stěhování a vydělí se součtem středních stavů obyvatel; výsledek "
        "se přepočte na 1 000 obyvatel. Medián se počítá z obecních měr, nikoli z podílu součtů. "
        "Obec sama se do srovnávací skupiny nezahrnuje. Zařazeny jsou jen obce s ověřenými, "
        "úplnými a územně srovnatelnými údaji za celé období; chybějící nebo odmítnuté údaje "
        "se nenahrazují nulou a obec se z daného výpočtu vyřadí.</p>"
    ]
    if peer_data.get("available"):
        derived_parts.append(
            f"<p>V tomto vydání jsou použity roky <strong>{peer_data['period_start']}–"
            f"{peer_data['period_end']}</strong> a zařazeno <strong>"
            f"{peer_data['included_municipalities']}</strong> obcí z pevné skupiny "
            f"{peer_data['fixed_cohort_municipalities']} obcí. Stejná odvozená data používají "
            "text, tabulka i export <a href=\"data/peer-migration-comparison.csv\">"
            "data/peer-migration-comparison.csv</a>.</p>"
        )
    else:
        derived_parts.append(
            "<p>Pro toto vydání není srovnání stěhování s podobně velkými obcemi k dispozici "
            "nebo doména bydlení není zahrnuta; chybějící hodnoty nedosazujeme.</p>"
        )
    if "spatial-capacity" in context.domains:
        derived_parts.append(
            "<p><strong>Statická kapacita a rozdíl vůči modelovému požadavku.</strong> "
            "Ukazatel <code>static_gross_capacity_minus_model_requirement_dwellings</code> "
            "v exportu <a href=\"data/capacity-scenarios.csv\">data/capacity-scenarios.csv</a> "
            "náleží ke statické kapacitě středního scénáře a modelovému požadavku za zbývající "
            "období; není to srovnání kapacity a požadavku za stejné období a nulový modelový "
            "požadavek neznamená nulovou poptávku po bytech.</p>"
        )
    body.append(_section(
        "Odvozené ukazatele",
        "".join(derived_parts),
        anchor="odvozene-ukazatele",
    ))
    # status legend
    legend_rows = [
        ["pozorováno / ověřeno", "zaznamenaný nebo ověřený údaj z validovaného zdroje"],
        ["vypočteno / odvozeno", "deterministicky vypočtený ukazatel z ověřených vstupů"],
        [
            "podmíněný scénář",
            "modelový výsledek za explicitních předpokladů, nikoli předpověď či pravděpodobnost",
        ],
        [
            "intervalová mez",
            "podmíněný interval nejistoty; není přesnou hodnotou ani pravděpodobnostním intervalem",
        ],
        [
            "nedostupné / odmítnuté",
            "hodnota není v publikačním rozsahu použita a zobrazuje se pomlčka, nikdy nula",
        ],
        ["kontextové srovnání", "popisný kontext vrstevníků, nikoli kauzální kontrola"],
        ["rekonstruovaný vstup", "modelově rekonstruovaný výchozí stav, nikoli přímé pozorování"],
    ]
    body.append(
        _section(
            "Význam stavů a datových druhů",
            table_html(
                "Legenda stavů",
                [("Stav", "text"), ("Význam", "text")],
                legend_rows,
            ),
        )
    )
    # limitations/unavailable
    if m.get("limitations"):
        block = _limitations_block(m.get("limitations"), "Omezení publikace")
        if block:
            body.append(_section("Hlavní omezení publikace", block))
    unavailable_html = _unavailable_table_html(context, limit=100, caption="Nedostupné oblasti vstupů")
    if unavailable_html:
        body.append(_section("Nedostupná data a části", unavailable_html))
    # sources and rights
    source_rows = _source_attribution_rows(context)
    if source_rows:
        body.append(
            _section(
                "Zdroje, autoři a podmínky užití",
                table_html(
                    "Použité zdroje a jejich podmínky",
                    [
                        ("Poskytovatel", "text"),
                        ("Zdroj", "text"),
                        ("Odkaz", "text"),
                        ("Licence / podmínky", "text"),
                    ],
                    source_rows[:120],
                )
                + "<p>Kompletní seznam zdrojů, jejich otisků a vazeb je v "
                '<a href="data/sources-public.json">registru zdrojů</a> a v '
                '<a href="distribution-inventory.json">inventáři distribuce</a>. '
                "Zdrojová data mají vlastní podmínky užití; software frameworku je "
                '<a href="LICENSES/AGPL-3.0-only.txt">AGPL-3.0-only</a>, původní metodika '
                'a dokumentace <a href="LICENSES/CC-BY-SA-4.0.txt">CC BY-SA 4.0</a>.</p>',
            )
        )
    body.append(
        _section(
            "Ověření publikace a strukturované podklady",
            "<p>Automatické ověření kontroluje ověření kompozičního vstupu, použitelnost "
            "podkladů, soulad číselných tvrzení s důkazy, vyloučení nedostupných nebo odmítnutých "
            "hodnot, omezení ročních scénářových řad na efektivní horizont, platnost mapových "
            "výstupů, místní odkazy a offline chování, izolaci privátních metadat a nezměněnost "
            "analytických vstupů. Výsledky jsou ve strojovém souboru "
            '<a href="publication-validation.json">publication-validation.json</a>.</p>'
            "<ul>"
            '<li><a href="evidence-public.json">evidence-public.json</a> – použité použitelné důkazní položky s identifikátory a zdrojovou stopou</li>'
            '<li><a href="claim-register.csv">claim-register.csv</a> – registr tvrzení, obrázků a tabulek s vazbou na důkazy</li>'
            '<li><a href="finding-register.csv">finding-register.csv</a> – mapování všech důkazních položek na veřejné místo nebo důvod vyloučení</li>'
            '<li><a href="data/integrated-indicators.csv">data/integrated-indicators.csv</a> – použité integrované ukazatele</li>'
            '<li><a href="data/scenario-linkage.csv">data/scenario-linkage.csv</a> – podmíněné propojení scénářů</li>'
            + (
                '<li><a href="data/peer-migration-comparison.csv">'
                "data/peer-migration-comparison.csv</a> – odvozené srovnání stěhování "
                "s podobně velkými obcemi (pravidlo, období, měrné hodnoty a mediány)</li>"
                if peer_data.get("available") else ""
            )
            + (
                f'<li><a href="{SCENARIO_SERIES_EXPORT}">Roční data scénářů (CSV)</a> '
                '– obyvatelstvo, obsazenost a výstavba, rozdíly příjmů ze sdílených daní '
                'podle dostupnosti ověřených vstupů</li>'
                if context.scenario_series else ""
            )
            + '<li><a href="distribution-inventory.json">distribution-inventory.json</a> – inventář distribuovaných komponent a práv</li>'
            '<li><a href="ATTRIBUTION.md">ATTRIBUTION.md</a> – podmínky užití a atribuce</li>'
            "</ul>",
            anchor="overeni",
        )
    )
    body.append(
        _section(
            "Distribuce, práva a zpřístupněná data",
            "<p>Tato publikace obsahuje pouze souhrnné a odvozené výstupy pro vybranou obec, "
            "kartografické prezentační výřezy ověřených vrstev, software a licenční texty. "
            "Nedistribuuje se surové národní archivy ani cache, surová data jiných obcí, "
            "privátní metadata spuštění, cesty v souborovém systému, osobní či vlastnické údaje "
            "ani nevyřešené komponenty s otevřenými právy.</p>"
            "<p>Úplný inventář distribuovaných komponent, jejich zdrojů, licenčních povinností "
            'a vyloučených komponent je v <a href="distribution-inventory.json">distribution-inventory.json</a> '
            'a shrnutí v <a href="ATTRIBUTION.md">ATTRIBUTION.md</a>.</p>',
        )
    )
    # AI disclosure / interpretation
    ai_text = _ai_disclosure_html(context)
    if context.ai_tools:
        ai_text += (
            "<p>Uvedené nástroje AI pro samostatnou interpretaci: "
            + html.escape(", ".join(context.ai_tools))
            + ". AI přispěla pouze k oddělenému interpretačnímu textu, který je výslovně "
            "označen; deterministické tabulky a čísla pocházejí z výpočtu.</p>"
        )
    interpretation_html = ""
    if context.interpretation_text is not None:
        downloads = {
            "interpretation.md",
            "evidence-public.json",
            "claim-register.csv",
            "finding-register.csv",
            "distribution-inventory.json",
            "publication-validation.json",
        }
        interpretation_html = (
            "<h2>Samostatná interpretace s využitím AI</h2>"
            "<p>Oddělený komentář dodaný uživatelem; nejde o deterministický výstup modelu "
            "ani o schválené stanovisko obce. Níže uvedený text je zpracován bezpečným "
            "převedením Markdownu bez aktivního HTML a skriptů.</p>"
            + narrative(context.interpretation_text, downloads)
            + '<p><a href="interpretation.md">Stáhnout samostatnou interpretaci (Markdown)</a></p>'
        )
    else:
        interpretation_html = (
            "<h2>Samostatná interpretace s využitím AI</h2>"
            "<p>K této publikaci nebyla dodána samostatná interpretace s využitím AI. "
            "Všechny zobrazené hodnoty a texty jsou deterministické výstupy publikace.</p>"
        )
    body.append(_section("Způsob vzniku, AI a ověření", ai_text + interpretation_html))
    body.append(
        _section(
            "Měření návštěvnosti",
            publication_analytics.disclosure_html(context.analytics),
            anchor="mereni-navstevnosti",
        )
    )
    return {
        "slug": slug,
        "title": "Zdroje, metodika a omezení",
        "body": "".join(body),
        "summary": "Metodika, zdroje, práva, AI disclosure, meze a ověření publikace.",
    }


PEER_MIGRATION_EXPORT = "data/peer-migration-comparison.csv"
PEER_MIGRATION_COLUMNS = (
    "period_start", "period_end", "cohort", "cohort_rule",
    "fixed_cohort_municipalities", "included_municipalities", "excluded_municipalities",
    "focus_municipality_code", "focus_municipality_name", "metric",
    "focus_value", "peer_median", "unit", "status", "source_reference",
)


SCENARIO_SERIES_EXPORT = "data/scenario-series.csv"
SCENARIO_SERIES_COLUMNS = (
    "municipality_code", "domain", "scenario", "demographic_scenario",
    "housing_profile", "housing_stock", "year", "reference_date", "price_base_year",
    "metric", "value", "value_lower", "value_upper", "unit", "status",
    "source_reference", "source_run_fingerprint", "evidence_id", "derivation",
)
HOUSING_SERIES_FIELDS = {
    "population": ("osob", "horizon_population"),
    "households": ("domácností", "horizon_occupied_dwellings"),
    "occupied_dwellings": ("bytů", "horizon_occupied_dwellings"),
    "cumulative_gross_new_construction": ("bytů", "cumulative_gross_new_construction"),
    "gross_new_construction": ("bytů", "cumulative_gross_new_construction"),
    "losses": ("bytů", "cumulative_gross_new_construction"),
    "household_population": ("osob", "horizon_population"),
    "modelled_household_persons_per_occupied_dwelling": ("osob/byt", "horizon_occupied_dwellings"),
}
FISCAL_SERIES_FIELDS = {
    "annual_difference_vs_constant_population_czk": "status",
    "cumulative_difference_vs_constant_population_czk": "cumulative_status",
}


def peer_migration_export_rows(comparison):
    if not comparison or not comparison.get("available"):
        return []
    base = {
        "period_start": comparison["period_start"],
        "period_end": comparison["period_end"],
        "cohort": comparison["cohort"],
        "cohort_rule": comparison["cohort_rule"],
        "fixed_cohort_municipalities": comparison["fixed_cohort_municipalities"],
        "included_municipalities": comparison["included_municipalities"],
        "excluded_municipalities": comparison["excluded_municipalities"],
        "focus_municipality_code": comparison["focus_municipality_code"],
        "focus_municipality_name": comparison["focus_municipality_name"],
        "status": "derived_from_validated_observations",
        "source_reference": comparison["source_reference"],
    }
    rows = []
    metric_specs = (
        ("immigration_per_1000", "osob na 1 000 obyvatel a rok"),
        ("emigration_per_1000", "osob na 1 000 obyvatel a rok"),
        ("net_migration_per_1000", "osob na 1 000 obyvatel a rok"),
    )
    for metric, unit in metric_specs:
        rows.append({
            **base,
            "metric": metric,
            "focus_value": round(comparison["focus_rates"][metric], 6),
            "peer_median": round(comparison["peer_median_rates"][metric], 6),
            "unit": unit,
        })
    for metric, unit in (
        ("immigration_total", "osob"),
        ("emigration_total", "osob"),
        ("net_migration_total", "osob"),
        ("natural_change_total", "osob"),
        ("population_midyear_sum", "osob"),
    ):
        value = comparison["focus_totals"].get(metric)
        if value is None:
            continue
        rows.append({
            **base,
            "metric": metric,
            "focus_value": round(value, 6),
            "peer_median": "",
            "unit": unit,
        })
    return rows


def _scenario_series(context):
    """Project verified annual rows into a public long-form dataset with explicit units."""
    horizon = _year_from_value(context.effective_horizon)
    if horizon is None:
        return []
    highlights = context.highlights.get("demography") or {}
    scenarios = {
        name for name, info in (highlights.get("scenarios") or {}).items()
        if info.get("usable") is True
        and _year_from_value(info.get("year")) == horizon
    }
    # A validated endpoint identifies an upstream scenario and metric family.
    # An endpoint excluded solely by the shorter horizon can identify its series,
    # but must never contribute an endpoint value or evidence ID to public data.
    housing_evidence = {}
    fiscal_evidence = {}
    for finding in context.findings:
        if finding.get("kind") != "conditional_scenario":
            continue
        is_usable = (
            finding.get("usable") is True
            and finding.get("consumption_status") in {"conditional", "limited", "bounded"}
        )
        is_clipped = (
            finding.get("composition_scope_status") == "excluded_upstream_beyond_effective_horizon"
            and finding.get("original_status") in {
                "validated", "validated_with_limitations", "exact", "bounded", "uncertain_raw_area",
            }
            and (_year_from_value(finding.get("year")) or 0) > horizon
        )
        if not (is_usable or is_clipped):
            continue
        if finding.get("domain") == "housing-demand":
            housing_evidence[(finding.get("scenario_id"), finding.get("field"))] = finding
        if (
            finding.get("domain") == "fiscal"
            and finding.get("field") == "cumulative_difference_vs_constant_population_czk"
        ):
            fiscal_evidence[finding.get("scenario")] = finding

    series = []
    seen = set()
    fingerprints = context.manifest.get("domains") or {}

    def add(domain, filename, scenario, year, metric, value, unit, *,
            status="conditional", lower=None, upper=None, evidence=None, **dimensions):
        if value is None and (lower is None or upper is None or lower > upper):
            return
        key = (domain, scenario, year, metric)
        if key in seen:
            raise ValueError(f"Duplicate publication scenario metric: {key}")
        seen.add(key)
        evidence_id = ""
        if (
            evidence and evidence.get("usable") is True and value is not None
            and _year_from_value(evidence.get("year")) == year
            and _claim_value_matches(context, [evidence["id"]], value)
        ):
            evidence_id = evidence["id"]
        series.append({
            "municipality_code": context.code, "domain": domain, "scenario": scenario,
            "year": year, "metric": metric, "value": value, "value_lower": lower,
            "value_upper": upper, "unit": unit, "status": status, "evidence_id": evidence_id,
            "source_reference": f"upstream:{domain}:{filename}:scenario={scenario}:year={year}:metric={metric}",
            "source_run_fingerprint": fingerprints.get(domain, {}).get("analytical_fingerprint"),
            **dimensions,
        })

    for row in context.upstream_rows("demography", "projection.csv"):
        scenario = row.get("scenario")
        date = row.get("reference_date")
        year = _year_from_value(date)
        if (
            row.get("municipality_code") != context.code or scenario not in scenarios
            or year is None or year > horizon
        ):
            continue
        for metric in (
            "closing_population", "births", "deaths", "net_migration", "arrivals", "departures",
        ):
            value = _number(row.get(metric))
            if value is not None and (value >= 0 or metric == "net_migration"):
                add("demography", "projection.csv", scenario, year, metric, value, "osob",
                    demographic_scenario=scenario, reference_date=date)

    for row in context.upstream_rows("housing-demand", "demand_scenarios_annual.csv"):
        scenario = row.get("scenario_id")
        demographic = row.get("demographic_scenario")
        profile = row.get("assumption_profile")
        stock = row.get("stock_scenario")
        year = _year_from_value(row.get("year"))
        if (
            demographic not in scenarios | {"constant_population"} or not profile or not stock
            or scenario != f"{demographic}|{profile}|{stock}"
            or row.get("status") != "conditional_scenario" or year is None or year > horizon
        ):
            continue
        values = {metric: _number(row.get(metric)) for metric in HOUSING_SERIES_FIELDS}
        occupied = values["occupied_dwellings"]
        people = values["household_population"]
        ratio_metric = "modelled_household_persons_per_occupied_dwelling"
        values[ratio_metric] = (
            people / occupied if people is not None and occupied and occupied > 0 else None
        )
        for metric, (unit, anchor) in HOUSING_SERIES_FIELDS.items():
            value = values[metric]
            evidence = housing_evidence.get((scenario, anchor))
            if evidence and value is not None and value >= 0 and math.isfinite(value):
                add(
                    "housing-demand", "demand_scenarios_annual.csv", scenario, year, metric,
                    value, unit, evidence=evidence if metric in {
                        "population", "occupied_dwellings", "cumulative_gross_new_construction",
                    } else None,
                    demographic_scenario=demographic, housing_profile=profile, housing_stock=stock,
                    reference_date=row.get("reference_date"),
                    derivation="household_population / occupied_dwellings" if metric == ratio_metric else "",
                )

    for row in context.upstream_rows("fiscal", "annual.csv"):
        scenario = row.get("scenario")
        year = _year_from_value(row.get("year"))
        price_year = _year_from_value(row.get("tax_base_year"))
        evidence = fiscal_evidence.get(scenario)
        if (
            scenario not in scenarios or not evidence or year is None or year > horizon
            or price_year is None
        ):
            continue
        for metric, status_field in FISCAL_SERIES_FIELDS.items():
            status = row.get(status_field)
            if status not in {"exact", "bounded", "uncertain_raw_area"}:
                continue
            value = _number(row.get(metric)) if status == "exact" else None
            if status == "exact" and value is None:
                continue
            lower = _number(row.get(metric.replace("_czk", "_lower_czk"))) if status != "exact" else None
            upper = _number(row.get(metric.replace("_czk", "_upper_czk"))) if status != "exact" else None
            add(
                "fiscal", "annual.csv", scenario, year, metric, value, "CZK",
                status=status, lower=lower, upper=upper, demographic_scenario=scenario,
                price_base_year=price_year, reference_date=row.get("population_reference_date"),
                evidence=evidence if status == "exact" and status_field == "cumulative_status" else None,
            )
    return sorted(series, key=lambda row: (row["domain"], row["scenario"], row["year"], row["metric"]))


def _median(values):
    ordered = sorted(float(value) for value in values)
    if not ordered:
        return None
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2.0


def _reference_scenario_name(context):
    demography = context.highlights.get("demography") or {}
    scenarios = {
        name for name, info in (demography.get("scenarios") or {}).items()
        if isinstance(info, dict) and info.get("usable") is True
    }
    if "recent" in scenarios:
        return "recent"
    for name in DEMOGRAPHIC_SCENARIO_ORDER:
        if name in scenarios:
            return name
    return next(iter(sorted(scenarios)), None)


def peer_band_is_adaptive_50_150(selection, options=None):
    """True only when validated metadata shows the default adaptive 50–150 % size band."""
    selection = selection if isinstance(selection, dict) else {}
    options = options if isinstance(options, dict) else {}
    source = str(selection.get("band_source") or "").strip()
    rule = selection.get("band_rule") if isinstance(selection.get("band_rule"), dict) else {}
    if source:
        return source.startswith("adaptive") and rule.get("id", "multiplicative_50_150_v1") == (
            "multiplicative_50_150_v1"
        )
    if options.get("peer_min") is not None or options.get("peer_max") is not None:
        return False
    return options.get("mode") == "auto" and bool(selection.get("population_band"))


def peer_band_rule_text(selection, options=None, adaptive_text=""):
    """Czech wording of the band rule; never claims 50–150 % for a user-supplied band."""
    selection = selection if isinstance(selection, dict) else {}
    options = options if isinstance(options, dict) else {}
    if peer_band_is_adaptive_50_150(selection, options):
        return adaptive_text
    if str(selection.get("band_source") or "") == "user" or options.get("peer_min") is not None:
        return " (pásmo velikosti zadané při analýze)"
    return ""


def _peer_migration_rates(annual_rows, membership_rows, focus_code, *, selection=None, options=None):
    """Shared derived layer for the three-year migration comparison with similar municipalities.

    Returns observed rates per 1,000 midyear population for the focus municipality and
    the median of municipal rates in the fixed peer cohort. Missing, rejected or
    territorially incomparable observations exclude a municipality; they are never
    replaced by zero.
    """
    focus_code = str(focus_code or "").strip()
    selection = selection or {}
    options = options or {}
    cohort = "explicit" if selection.get("mode") == "explicit" else "fixed"
    band = selection.get("population_band") or []
    custom_band = options.get("peer_min") is not None or (
        (selection.get("band_source") or "") == "user"
    )
    if cohort == "explicit":
        cohort_rule = "explicit_list"
    elif custom_band:
        cohort_rule = "user_supplied_population_band"
    elif band and options.get("mode") == "auto":
        cohort_rule = "adaptive_population_band"
    else:
        cohort_rule = "fixed_cohort_from_validated_housing_run"
    allowed_statuses = {
        "verified", "limited", "derived", "derived_with_limitations", "observed", "validated",
    }
    def truthy(value):
        return str(value or "").strip().casefold() in {"true", "1", "yes", "y"}

    def observation(row):
        if not isinstance(row, dict):
            return None
        status = str(row.get("status") or "").strip().casefold()
        migration_status = str(row.get("migration_status") or "").strip().casefold()
        population_status = str(row.get("population_status") or "").strip().casefold()
        if status not in allowed_statuses:
            return None
        if migration_status and migration_status not in allowed_statuses:
            return None
        if population_status and population_status not in allowed_statuses:
            return None
        reason = str(row.get("reason") or "").strip().casefold()
        if any(truthy(row.get(flag)) for flag in ("territorial_break", "census_break")):
            return None
        if "territorial_break" in reason or "census_break" in reason:
            return None
        values = {}
        for field in ("immigration", "emigration", "net_migration", "population_midyear"):
            number = _number(row.get(field))
            if number is None or not math.isfinite(number):
                return None
            values[field] = number
        if values["population_midyear"] <= 0:
            return None
        if values["immigration"] < 0 or values["emigration"] < 0:
            return None
        natural = _number(row.get("natural_change"))
        if natural is not None and math.isfinite(natural):
            values["natural_change"] = natural
        return values

    by_code_year = defaultdict(dict)
    panel_years = set()
    for row in annual_rows or []:
        if not isinstance(row, dict):
            continue
        code = str(row.get("municipality_code") or row.get("code") or "").strip()
        year = _year_from_value(row.get("year"))
        if code and year is not None:
            by_code_year[code][year] = row
            panel_years.add(year)
    if not by_code_year:
        return {"available": False, "reason": "annual_construction_unavailable"}

    focus_years = sorted(
        year for year in panel_years
        if observation(by_code_year.get(focus_code, {}).get(year)) is not None
    )
    selected_years = None
    for end_year in reversed(focus_years):
        candidate = [end_year - 2, end_year - 1, end_year]
        if all(year in focus_years for year in candidate):
            selected_years = candidate
            break
    if selected_years is None:
        return {"available": False, "reason": "fewer_than_three_complete_focus_years"}

    membership_rows = [row for row in (membership_rows or []) if isinstance(row, dict)]
    cohort_rows = [
        row for row in membership_rows
        if str(row.get("cohort") or "").strip().casefold() == cohort
    ]
    peer_info = {}
    for row in cohort_rows:
        code = str(row.get("municipality_code") or row.get("code") or "").strip()
        if not code or code == focus_code:
            continue
        peer_info.setdefault(code, {
            "name": str(row.get("municipality") or "").strip(),
            "district": str(row.get("district") or "").strip(),
        })
    peer_codes = sorted(peer_info)

    def aggregates(code):
        observations = []
        for year in selected_years:
            obs = observation(by_code_year.get(code, {}).get(year))
            if obs is None:
                return None, None
            observations.append(obs)
        population_sum = sum(item["population_midyear"] for item in observations)
        if population_sum <= 0:
            return None, None
        immigration = sum(item["immigration"] for item in observations)
        emigration = sum(item["emigration"] for item in observations)
        net = sum(item["net_migration"] for item in observations)
        rates = {
            "immigration_per_1000": immigration / population_sum * 1000.0,
            "emigration_per_1000": emigration / population_sum * 1000.0,
            "net_migration_per_1000": net / population_sum * 1000.0,
        }
        totals = {
            "immigration_total": immigration,
            "emigration_total": emigration,
            "net_migration_total": net,
            "population_midyear_sum": population_sum,
        }
        natural_values = [item.get("natural_change") for item in observations]
        totals["natural_change_total"] = (
            sum(natural_values) if all(value is not None for value in natural_values) else None
        )
        return rates, totals

    focus_rates, focus_totals = aggregates(focus_code)
    if focus_rates is None:
        return {"available": False, "reason": "focus_observations_incomplete"}
    included = []
    excluded_reasons = Counter()
    for code in peer_codes:
        rates, _totals = aggregates(code)
        if rates is None:
            excluded_reasons["missing_rejected_or_incomparable"] += 1
            continue
        if any(not math.isfinite(value) for value in rates.values()):
            excluded_reasons["non_finite_rate"] += 1
            continue
        included.append(rates)
    if not included:
        return {"available": False, "reason": "no_comparable_peer_municipalities"}
    medians = {
        key: _median(rate[key] for rate in included)
        for key in ("immigration_per_1000", "emigration_per_1000", "net_migration_per_1000")
    }
    return {
        "available": True,
        "period_start": selected_years[0],
        "period_end": selected_years[-1],
        "years": list(selected_years),
        "cohort": cohort,
        "cohort_rule": cohort_rule,
        "population_band": band,
        "fixed_cohort_municipalities": len(peer_codes),
        "included_municipalities": len(included),
        "excluded_municipalities": len(peer_codes) - len(included),
        "excluded_reasons": dict(excluded_reasons),
        "focus_municipality_code": focus_code,
        "focus_municipality_name": "",
        "focus_rates": focus_rates,
        "focus_totals": focus_totals,
        "peer_median_rates": medians,
        "source_reference": (
            "upstream:housing:annual_construction.csv+peer_membership.csv:"
            f"{cohort}:{selected_years[0]}-{selected_years[-1]}"
        ),
    }


def peer_migration_comparison(context):
    if getattr(context, "_peer_migration_comparison", None) is not None:
        return context._peer_migration_comparison
    if "housing" not in context.domains:
        result = {"available": False, "reason": "housing_domain_not_selected"}
    else:
        annual_rows = context.historical_rows("housing", "annual_construction.csv")
        membership_rows = context.upstream_rows("housing", "peer_membership.csv")
        if not annual_rows or not membership_rows:
            result = {"available": False, "reason": "housing_peer_inputs_unavailable"}
        else:
            validation = context.upstream_object("housing", "validation.json") or {}
            parameters = context.upstream_object("housing", "parameters.json") or {}
            result = _peer_migration_rates(
                annual_rows, membership_rows, context.code,
                selection=validation.get("peer_selection"),
                options=parameters.get("peer_option"),
            )
    if result.get("available"):
        result["focus_municipality_name"] = context.town
    context._peer_migration_comparison = result
    return result


def _outlook_line_chart(
    context, scenarios, domain, metric, title, *, unit, divisor=1, digits=2,
    labels=None, tick_digits=0, page="index",
):
    """Draw exact annual scenario values, leaving gaps where a value is unavailable."""
    series = defaultdict(dict)
    for row in context.scenario_series:
        if (
            row["domain"] == domain and row["metric"] == metric
            and row["scenario"] in scenarios and row["value"] is not None
        ):
            series[row["scenario"]][row["year"]] = row
    if not series:
        return ""
    years = list(range(
        min(min(points) for points in series.values()),
        max(max(points) for points in series.values()) + 1,
    ))
    if len(years) < 2:
        return ""

    lines = []
    for scenario in (name for name in scenarios if name in series):
        label = (labels or {}).get(scenario) or scenario_label(scenario)
        points = sorted(series[scenario].items())
        lines.append((label, {year: item["value"] for year, item in points}))
        for year, item in points:
            context.add_claim(
                page, title, f"{label} ({year})", value=item["value"], unit=item["unit"],
                status=item["status"], source_reference=item["source_reference"],
            )
    table_unit = next(iter(next(iter(series.values())).values()))["unit"]
    return (
        chart_components.line_chart(
            f"{title} ({unit})",
            [(label, {year: value / divisor for year, value in values.items()})
             for label, values in lines],
            digits=tick_digits,
        )
        + '<details class="outlook-annual-values"><summary>Přesné roční hodnoty</summary>'
        + _annual_values_table(f"{title} ({table_unit})", lines, years, digits)
        + "</details>"
    )


def _annual_values_table(caption, lines, years, digits=0):
    """Exact values of a line chart, one column per line; a dash marks a missing year."""
    return table_html(
        caption,
        [("Rok", "num"), *((label, "num") for label, _values in lines)],
        [
            [year, *(cz_number(values[year], digits) if year in values else "—"
                     for _label, values in lines)]
            for year in years
        ],
    )


def _signed_num(value, digits=1):
    number = _number(value)
    if number is None:
        return "—"
    if number > 0:
        return "+" + cz_number(number, digits)
    return cz_number(number, digits)


def _approx_people(value, *, tens_from=200):
    number = abs(float(value))
    if number >= tens_from:
        return int(round(number / 10.0) * 10)
    return int(round(number))


def _population_decline_explanation(context, scenario):
    horizon = _year_from_value(context.effective_horizon)
    if not scenario or horizon is None:
        return ""
    series = defaultdict(dict)
    for row in context.scenario_series:
        if (
            row["domain"] == "demography"
            and row["scenario"] == scenario
            and row["year"] <= horizon
        ):
            series[row["metric"]][row["year"]] = row
    closing = series.get("closing_population") or {}
    if not closing:
        return ""
    years = sorted(closing)
    start_year, end_year = years[0], years[-1]
    contiguous = set(years) == set(range(start_year, end_year + 1))
    horizon_complete = contiguous and end_year == horizon
    opening = None
    for row in context.upstream_rows("demography", "projection.csv"):
        if (
            str(row.get("municipality_code")) == context.code
            and str(row.get("scenario")) == scenario
            and _year_from_value(str(row.get("reference_date") or "")) == start_year
        ):
            opening = _number(row.get("opening_population"))
            if opening is not None:
                break
    if opening is None:
        opening = projection_opening_population(context, start_year - 1)
    final_population = _number((closing.get(end_year) or {}).get("value"))
    if opening is None or final_population is None:
        return (
            '<p class="outlook-cause">Úplný rozklad změny počtu obyvatel není k dispozici '
            "kvůli chybějícím vstupním hodnotám.</p>"
        )
    total_change = final_population - opening
    births, deaths, net_values = [], [], []
    missing_birth_death = False
    missing_migration = False
    for year in range(start_year, end_year + 1):
        if year not in closing:
            missing_birth_death = True
            missing_migration = True
            continue
        birth = _number((series.get("births", {}).get(year) or {}).get("value"))
        death = _number((series.get("deaths", {}).get(year) or {}).get("value"))
        net = _number((series.get("net_migration", {}).get(year) or {}).get("value"))
        if birth is None or death is None:
            missing_birth_death = True
        else:
            births.append(birth)
            deaths.append(death)
        if net is None:
            missing_migration = True
        else:
            net_values.append(net)
    natural = sum(births) - sum(deaths) if not missing_birth_death and births else None
    migration = sum(net_values) if not missing_migration and net_values else None
    residual = None
    if natural is not None and migration is not None:
        residual = total_change - natural - migration
    label = scenario_label(scenario)
    period = f"roky {start_year}–{end_year}" if start_year != end_year else f"rok {start_year}"
    total_magnitude = _approx_people(total_change)
    if total_change < -0.5:
        change_text = f"úbytek asi <strong>{cz_number(total_magnitude, 0)} obyvatel</strong>"
        change_label = "Celkový úbytek podle referenčního scénáře"
        change_value = total_magnitude
    elif total_change > 0.5:
        change_text = f"nárůst asi <strong>{cz_number(total_magnitude, 0)} obyvatel</strong>"
        change_label = "Celkový nárůst podle referenčního scénáře"
        change_value = total_magnitude
    else:
        change_text = "beze změny počtu obyvatel"
        change_label = "Celková změna podle referenčního scénáře"
        change_value = 0
    source_base = f"upstream:demography:projection.csv:scenario={scenario}:years={start_year}-{end_year}"
    text = (
        f'<p class="outlook-cause"><strong>Proč se počet obyvatel mění:</strong> '
        f"V referenčním scénáři „{html.escape(label)}“ model pro {period} ukazuje "
        f"{change_text}.</p>"
    )
    context.defer_claim(
        "index", "Proč se počet obyvatel mění", change_label,
        value=change_value, unit="osob", status="conditional",
        kind="derived_scenario_linkage", source_reference=f"{source_base}:total_change",
        numeric_check=False,
    )
    breakdown = ""
    if natural is not None and migration is not None:
        natural_approx = _approx_people(natural)
        migration_approx = _approx_people(migration)
        parts = []
        if natural < -0.5:
            parts.append(
                f"přibližně <strong>{cz_number(natural_approx, 0)}</strong> připadá na "
                "převahu úmrtí nad narozeními"
            )
            context.defer_claim(
                "index", "Proč se počet obyvatel mění", "Převaha úmrtí nad narozeními",
                value=natural_approx, unit="osob", status="conditional",
                kind="derived_scenario_linkage",
                source_reference=f"{source_base}:births_minus_deaths", numeric_check=False,
            )
        elif natural > 0.5:
            parts.append(
                f"přibližně <strong>{cz_number(natural_approx, 0)}</strong> připadá na "
                "převahu narození nad úmrtími"
            )
            context.defer_claim(
                "index", "Proč se počet obyvatel mění", "Převaha narození nad úmrtími",
                value=natural_approx, unit="osob", status="conditional",
                kind="derived_scenario_linkage",
                source_reference=f"{source_base}:births_minus_deaths", numeric_check=False,
            )
        else:
            parts.append("narození a úmrtí jsou přibližně vyrovnané")
        if migration < -0.5:
            parts.append(
                f"<strong>{cz_number(migration_approx, 0)}</strong> na rozdíl mezi příchody "
                "a odchody (více lidí se odstěhovalo, než přistěhovalo)"
            )
            context.defer_claim(
                "index", "Proč se počet obyvatel mění", "Rozdíl mezi příchody a odchody",
                value=migration_approx, unit="osob", status="conditional",
                kind="derived_scenario_linkage",
                source_reference=f"{source_base}:net_migration", numeric_check=False,
            )
        elif migration > 0.5:
            parts.append(
                f"<strong>{cz_number(migration_approx, 0)}</strong> na rozdíl mezi příchody "
                "a odchody ve prospěch příchozích"
            )
            context.defer_claim(
                "index", "Proč se počet obyvatel mění", "Rozdíl mezi příchody a odchody",
                value=migration_approx, unit="osob", status="conditional",
                kind="derived_scenario_linkage",
                source_reference=f"{source_base}:net_migration", numeric_check=False,
            )
        else:
            parts.append("stěhování bylo přibližně vyrovnané")
        breakdown = "<p>" + " a ".join(parts) + ".</p>"
        if residual is not None and abs(residual) > 1.0:
            residual_approx = _approx_people(residual)
            breakdown += (
                f"<p>Další složka bilance (reziduum) činí přibližně "
                f"<strong>{cz_number(residual_approx, 0)}</strong> osob; "
                "nepřiřazujeme ji automaticky stěhování.</p>"
            )
            context.defer_claim(
                "index", "Proč se počet obyvatel mění", "Další složka bilance (reziduum)",
                value=residual_approx, unit="osob", status="conditional",
                kind="derived_scenario_linkage",
                source_reference=f"{source_base}:residual", numeric_check=False,
            )
        if not horizon_complete:
            missing = sorted(set(range(start_year, horizon + 1)) - set(years))
            breakdown += (
                '<p class="outlook-gap">Bilance není pro celé období do roku '
                f"{horizon} úplná (chybí roky {', '.join(map(str, missing))}); "
                "chybějící hodnoty nedosazujeme.</p>"
            )
    else:
        breakdown = (
            '<p class="outlook-gap">Úplný rozklad na narození, úmrtí a stěhování není '
            "k dispozici kvůli chybějícím ročním hodnotám; chybějící složky nedosazujeme "
            "a nepřiřazujeme je stěhování.</p>"
        )
        if not horizon_complete:
            missing = sorted(set(range(start_year, horizon + 1)) - set(years))
            breakdown += (
                f'<p class="outlook-gap">Chybí roky {", ".join(map(str, missing))}.</p>'
            )
    return text + breakdown


def _outlook_population_chart(context, scenarios, title):
    """Overview population chart: observed history first, then separate scenario paths."""
    horizon = _year_from_value(context.effective_horizon)
    if horizon is None:
        return ""
    highlights = context.highlights.get("demography") or {}
    start_year = _year_from_value(highlights.get("observed_start_year"))
    end_year = _year_from_value(highlights.get("observed_end_year"))
    opening_year = _year_from_value(highlights.get("opening_year")) or end_year
    if end_year is None:
        end_year = opening_year
    observed = {}
    annual_rows = context.historical_rows("demography", "annual.csv")
    annual_by_year = {}
    for row in annual_rows:
        if str(row.get("municipality_code")) != context.code:
            continue
        year = _year_from_value(row.get("year"))
        if year is not None:
            annual_by_year[year] = row
    if start_year is None and annual_by_year:
        start_year = min(annual_by_year)
    if start_year is not None and end_year is not None:
        for year in range(start_year, min(end_year, horizon) + 1):
            row = annual_by_year.get(year)
            if not row:
                continue
            value = _number(row.get("population"))
            if value is None or not math.isfinite(value) or value < 0:
                continue
            if year == start_year and not context.highlight_gate(
                "demography", "observed_start_population",
            )["usable"]:
                continue
            if year == end_year and not context.highlight_gate(
                "demography", "observed_end_population",
            )["usable"]:
                continue
            observed[year] = {"value": value, "row": row}

    scenario_series = defaultdict(dict)
    for row in context.scenario_series:
        if (
            row["domain"] == "demography"
            and row["metric"] == "closing_population"
            and row["scenario"] in scenarios
            and row["value"] is not None
            and row["year"] <= horizon
        ):
            scenario_series[row["scenario"]][row["year"]] = row
    scenarios = [name for name in scenarios if name in scenario_series]
    if not scenarios:
        return ""
    if len({*observed, *(year for points in scenario_series.values() for year in points)}) < 2:
        return ""
    lines = []
    for scenario in scenarios:
        label = scenario_label(scenario)
        points = sorted(scenario_series[scenario].items())
        lines.append((label, {year: item["value"] for year, item in points}))
        for year, item in points:
            context.add_claim(
                "index", title, f"{label} ({year})", value=item["value"], unit="osob",
                status=item["status"], source_reference=item["source_reference"],
            )
    scenario_years = sorted({year for _label, values in lines for year in values})
    observed_end = max(observed) if observed else None
    observed_rows = []
    for year in sorted(observed):
        value = observed[year]["value"]
        observed_rows.append([year, cz_number(value, 0)])
        evidence = context.first_finding("demography", field="population", kind="observed", year=year)
        evidence_ids = context.usable_evidence_ids([evidence.get("id")]) if evidence else []
        numeric_ok = _claim_value_matches(context, evidence_ids, value)
        context.add_claim(
            "index", title, f"Skutečný počet obyvatel ({year})", value=value, unit="osob",
            status="observed", evidence_ids=evidence_ids,
            kind="finding_value" if evidence_ids and numeric_ok else "derived_scenario_linkage",
            source_reference=(
                ""
                if evidence_ids and numeric_ok
                else f"upstream:demography:annual.csv:year={year}:field=population"
            ),
            numeric_check=bool(evidence_ids and numeric_ok),
        )
    history = {year: item["value"] for year, item in sorted(observed.items())}
    chart_markup = chart_components.line_chart(
        f"{title} (osoby)",
        ([("Skutečný vývoj (pozorováno)", history)] if history else []) + lines,
        split=scenario_years[0] if history else None,
        description="Skutečný vývoj počtu obyvatel"
        + (f" do roku {observed_end}" if observed_end else "")
        + f"; podmíněné scénáře od roku {scenario_years[0]} do roku {horizon}.",
    )
    tables = '<details class="outlook-annual-values"><summary>Přesné roční hodnoty</summary>'
    if observed_rows:
        tables += (
            '<p class="outlook-table-title">Skutečný vývoj (pozorováno)</p>'
            + table_html(
                "Počet obyvatel k 31. 12. – skutečný vývoj (osoby)",
                [("Rok", "num"), ("Počet obyvatel", "num")],
                observed_rows,
            )
        )
    tables += (
        '<p class="outlook-table-title">Podmíněné scénáře</p>'
        + _annual_values_table(
            "Počet obyvatel k 31. 12. – podmíněné scénáře (osoby)", lines, scenario_years,
        )
        + "</details>"
    )
    return chart_markup + tables


def _outlook_migration_history_chart(context, title="Stěhování: skutečný vývoj"):
    """Observed annual immigration/emigration chart with exact table and claims."""
    highlights = context.highlights.get("demography") or {}
    start_year = _year_from_value(highlights.get("observed_start_year"))
    end_year = _year_from_value(highlights.get("observed_end_year"))
    if end_year is None:
        end_year = _year_from_value(highlights.get("opening_year"))
    annual_by_year = {}
    for row in context.historical_rows("demography", "annual.csv"):
        if str(row.get("municipality_code")) != context.code:
            continue
        year = _year_from_value(row.get("year"))
        if year is not None:
            annual_by_year[year] = row
    if start_year is None and annual_by_year:
        start_year = min(annual_by_year)
    if start_year is None or end_year is None:
        return ""
    specs = [
        ("immigration", "Přistěhovalí (přišli do obce)"),
        ("emigration", "Vystěhovalí (odešli z obce)"),
    ]
    series, fields = [], []
    for field, label in specs:
        if not any(
            finding.get("kind") in {"calculated", "observed"}
            for finding in context.findings_for("demography", field=field, usable=True)
        ):
            continue
        values = {}
        for year in range(start_year, end_year + 1):
            row = annual_by_year.get(year)
            if not row:
                continue
            value = _number(row.get(field))
            if value is not None and math.isfinite(value) and value >= 0:
                values[year] = value
        if values:
            series.append((label, values))
            fields.append(field)
    if not series:
        return ""
    years = sorted({year for _label, values in series for year in values})
    if len(years) < 2:
        return ""
    for field, (label, values) in zip(fields, series):
        for year, value in values.items():
            context.add_claim(
                "index", title, f"{label} ({year})", value=value, unit="osob/rok",
                status="observed", kind="derived_scenario_linkage",
                source_reference=f"upstream:demography:annual.csv:year={year}:field={field}",
                numeric_check=False,
            )
    return (
        chart_components.line_chart(f"{title} (osob/rok)", series, zero=True)
        + '<details class="outlook-annual-values"><summary>Přesné roční hodnoty</summary>'
        + _annual_values_table("Přistěhovalí a vystěhovalí – skutečný vývoj (osob/rok)", series, years)
        + "</details>"
    )


def _capacity_static_requirement(context):
    if "spatial-capacity" not in context.domains:
        return {"available": False, "reason": "spatial_capacity_domain_not_selected"}
    highlights = context.highlights.get("spatial-capacity") or {}
    metric = "gross_new_stock_capacity_dwellings"
    central = (highlights.get("scenario_summary") or {}).get("central") or {}
    status = ((highlights.get("metric_status") or {}).get("central") or {}).get(metric) or {}
    capacity = _number(central.get(metric))
    if status.get("usable") is not True or capacity is None:
        return {"available": False, "reason": "central_static_capacity_unavailable"}
    horizon = _year_from_value(context.effective_horizon)
    reference_scenario = _reference_scenario_name(context)
    rows = [
        row for row in context.scenario_linkage
        if str(row.get("spatial_capacity_demand_comparison_status") or "")
        == "conditional_demand_comparison"
        and _year_from_value(row.get("horizon_year")) == horizon
    ]
    selected = next(
        (row for row in rows if str(row.get("scenario") or "") == str(reference_scenario)),
        None,
    ) or (rows[0] if rows else None)
    result = {
        "available": True,
        "central_gross_new_stock": capacity,
        "central_status": status,
        "horizon": horizon,
        "reference_scenario": str((selected or {}).get("scenario") or reference_scenario or ""),
        "comparison_available": selected is not None,
        "remaining_overlap_years": None,
        "conditional_deliverable_gross_dwellings": None,
        "remaining_gross_new_construction_requirement": None,
        "static_difference": None,
        "deliverable_evidence_ids": [],
        "requirement_evidence_ids": [],
        "difference_evidence_ids": [],
    }
    if selected is not None:
        result.update({
            "remaining_overlap_years": _number(
                selected.get("spatial_capacity_remaining_overlap_years")
            ),
            "conditional_deliverable_gross_dwellings": _number(
                selected.get("spatial_capacity_conditional_deliverable_gross_dwellings")
            ),
            "remaining_gross_new_construction_requirement": _number(
                selected.get("spatial_capacity_remaining_gross_new_construction_requirement")
            ),
            "static_difference": _number(
                selected.get("spatial_capacity_gross_minus_remaining_gross_requirement_dwellings")
            ),
            "deliverable_evidence_ids": context.usable_evidence_ids(
                [selected.get("spatial_capacity_conditional_deliverable_gross_dwellings_evidence_id")]
            ),
            "requirement_evidence_ids": context.usable_evidence_ids(
                [
                    selected.get(
                        "spatial_capacity_remaining_gross_new_construction_requirement_evidence_id"
                    )
                ]
            ),
            "difference_evidence_ids": context.usable_evidence_ids(
                [
                    selected.get(
                        "spatial_capacity_gross_minus_remaining_gross_requirement_dwellings_evidence_id"
                    )
                ]
            ),
        })
    return result


def _outlook_capacity(context, demographic_scenario, horizon):
    if "spatial-capacity" not in context.domains:
        return ""
    static = _capacity_static_requirement(context)
    if not static.get("available"):
        return '<p><a href="kapacita.html">Co víme o možnostech výstavby</a></p>'
    capacity = static["central_gross_new_stock"]
    status = static["central_status"]
    title = "Kolik bytů by se mohlo postavit"
    context.add_claim(
        "index", title, "Celkový hrubý potenciál posuzovaných ploch (statická kapacita)",
        value=capacity, unit="bytů", status=status["consumption_status"],
        evidence_ids=context.usable_evidence_ids([status.get("evidence_id")]),
        source_reference="composition:manifest.highlights:spatial-capacity:scenario_summary:central:gross_new_stock_capacity_dwellings",
    )
    figures = {}
    if static.get("comparison_available"):
        for label, field, ids in (
            (
                "Uvažované tempo výstavby ve zbývajícím období (hrubé byty)",
                "conditional_deliverable_gross_dwellings",
                static["deliverable_evidence_ids"],
            ),
            (
                "Modelová potřeba nové výstavby v referenční variantě bydlení (hrubé byty)",
                "remaining_gross_new_construction_requirement",
                static["requirement_evidence_ids"],
            ),
        ):
            value = static.get(field)
            if value is not None and ids and _claim_value_matches(context, ids, value):
                figures[label] = value
                context.add_claim(
                    "index", title, label, value=value, unit="bytů",
                    status="conditional", evidence_ids=ids,
                )
    scenario_label_cs = scenario_label(str(static.get("reference_scenario") or demographic_scenario))
    text = (
        f"<p>Ve střední variantě je hrubý potenciál posuzovaných ploch <strong>"
        f"{cz_number(capacity, 0)} bytů</strong> (statická kapacita za celé plánovací období). "
    )
    if static.get("comparison_available") and len(figures) == 2:
        deliverable = figures["Uvažované tempo výstavby ve zbývajícím období (hrubé byty)"]
        requirement = figures[
            "Modelová potřeba nové výstavby v referenční variantě bydlení (hrubé byty)"
        ]
        text += (
            f"Ve zbývajícím období do roku {horizon} odpovídá uvažovanému tempu výstavby "
            f"přibližně <strong>{cz_number(deliverable, 0)} bytů</strong> a modelová potřeba "
            "nové výstavby v referenční variantě bydlení za totéž zbývající období je "
            f"<strong>{cz_number(requirement, 0)} bytů</strong>.</p>"
        )
        text += (
            '<dl class="outlook-totals">'
            '<div><dt>Hrubý potenciál ploch – statická kapacita, střední scénář</dt>'
            f'<dd>{cz_number(capacity, 0)} bytů</dd></div>'
            '<div><dt>Uvažované tempo ve zbývajícím období do roku '
            f'{horizon} (scénář „{html.escape(scenario_label_cs)}“)</dt>'
            f'<dd>přibližně {cz_number(deliverable, 0)} bytů</dd></div>'
            '<div><dt>Modelová potřeba nové výstavby v referenční variantě bydlení '
            f'za totéž zbývající období</dt><dd>{cz_number(requirement, 0)} bytů</dd></div>'
            '</dl>'
            + _caveat_box(
                "Tyto tři údaje je potřeba číst společně. Statická kapacita (hrubý potenciál "
                "posuzovaných ploch) platí pro celé plánovací období, kdežto údaje o uvažovaném "
                "tempu a modelové potřebě se vztahují ke zbývajícímu období do roku "
                f"{horizon}. Čísla proto nesrovnáváme jako stejné období. Nulový modelový "
                "požadavek neznamená nulovou poptávku po bytech."
            )
        )
    else:
        text += (
            "Ověřené srovnání s podmíněnou potřebou bydlení pro tento horizont není "
            "k dispozici; statická kapacita zůstává podmíněně použitelná."
        )
        text += "</p>"
    links = '<a href="kapacita.html">Předpoklady kapacity a další varianty</a>'
    if capacity_coverage_publication_data(context).get("status") == "available":
        links += (
            f' · <a href="kapacita.html#{CAPACITY_COVERAGE_ANCHOR}">Které plochy se do '
            "kapacity počítají</a>"
        )
    if context.map_data.get("available"):
        links += ' · <a href="mapy.html#geo-map">Mapa územního plánu a posuzovaných ploch</a>'
    return f"<h3>{title}</h3>{text}<p>{links}</p>"


HOUSING_PROFILE_SHORT_CS = {
    "reference": "Referenční",
    "declining_household_size": "Menší domácnosti",
    "constant_occupancy_density": "Stejná obsazenost",
    "higher_formation": "Více domácností",
    "shared_occupancy": "Sdílené bydlení",
}
HOUSING_STOCK_SHORT_CS = {
    "reference": "",
    "replacement_maintenance": "+ úbytek fondu",
    "replacement_and_partial_activation": "+ úbytek a využití neobydlených",
    "partial_vacancy_activation": "+ využití neobydlených",
    "released_units_reuse_0_5": "+ poloviční znovuvyužití",
    "conversion_additions_0_001": "+ konverze 0,1 %",
}


def _variant_parts(name):
    parts = str(name or "").split("|")
    if len(parts) != 3:
        return None, str(name or ""), "reference"
    return parts[0], parts[1], parts[2]


def _variant_short_label(name):
    _, profile_name, stock_name = _variant_parts(name)
    profile_short = HOUSING_PROFILE_SHORT_CS.get(profile_name)
    if profile_short is None:
        profile_short = scenario_label(profile_name, "profile")
    stock_short = HOUSING_STOCK_SHORT_CS.get(stock_name)
    if stock_short is None:
        stock_short = scenario_label(stock_name, "stock") if stock_name != "reference" else ""
    return (profile_short + (" " + stock_short if stock_short else "")).strip()


def _variant_full_label(name):
    _, profile_name, stock_name = _variant_parts(name)
    return (
        "profil domácností „" + scenario_label(profile_name, "profile")
        + "“ a zásoba bytů „" + scenario_label(stock_name, "stock") + "“"
    )


def _housing_stock_loss_rate(context, stock_name):
    params = context.upstream_object("housing-demand", "parameters.json") or {}
    stock = (params.get("stock_scenarios") or {}).get(stock_name) if isinstance(params, dict) else None
    options = stock.get("effective_options") if isinstance(stock, dict) else None
    if isinstance(options, dict):
        value = _number(options.get("annual_stock_loss_rate"))
        if value is not None and math.isfinite(value):
            return value
    return None


def _outlook_peer_migration_html(context, data):
    if not data or not data.get("available"):
        return _unavailable_note(
            "Srovnání stěhování mezi obcemi není v tomto ověřeném běhu "
            "dostupné; chybějící hodnoty nedosazujeme."
        )
    rates = data["focus_rates"]
    medians = data["peer_median_rates"]
    totals = data["focus_totals"]
    start, end = data["period_start"], data["period_end"]
    years_label = f"roky {start}–{end}" if start != end else f"rok {start}"
    adaptive = data.get("cohort_rule") == "adaptive_population_band"
    group_label = "Podobně velké obce" if adaptive else "Srovnávané obce"
    comparison_title = (
        "Srovnání stěhování s podobně velkými obcemi" if adaptive else "Srovnání stěhování mezi obcemi"
    )
    typical = "typické podobně velké obce" if adaptive else "typické obce ze srovnávané skupiny"

    def word(focus, median):
        if focus < median - 0.05:
            return "méně"
        if focus > median + 0.05:
            return "více"
        return "přibližně stejně"

    arrival_word = word(rates["immigration_per_1000"], medians["immigration_per_1000"])
    departure_word = word(rates["emigration_per_1000"], medians["emigration_per_1000"])
    if arrival_word == "méně":
        arrival_clause = f"přicházelo méně lidí než do {typical}"
    elif arrival_word == "více":
        arrival_clause = f"přicházelo více lidí než do {typical}"
    else:
        arrival_clause = f"přicházelo přibližně stejně lidí jako do {typical}"
    if departure_word in {"méně", "více"}:
        departure_sentence = f"Současně z ní {departure_word} lidí odcházelo."
    else:
        departure_sentence = "Současně z ní odcházelo přibližně stejně lidí."
    sections = [
        f'<p class="outlook-answer"><strong>Krátká odpověď:</strong> Do obce {html.escape(context.town)} '
        f"{arrival_clause}. {departure_sentence} Srovnání popisuje pozorované rozdíly "
        "a nevysvětluje motivaci jednotlivých lidí.</p>"
    ]
    net_total = totals.get("net_migration_total")
    natural_total = totals.get("natural_change_total")
    if net_total is not None:
        if net_total < -0.5:
            migration_clause = f"ztratila stěhováním <strong>{cz_number(abs(net_total), 0)}</strong> lidí"
        elif net_total > 0.5:
            migration_clause = f"získala stěhováním <strong>{cz_number(net_total, 0)}</strong> lidí"
        else:
            migration_clause = "stěhováním neztratila ani nezískala obyvatele"
        if natural_total is None:
            natural_clause = "; údaj o přirozeném pohybu není k dispozici"
        elif natural_total < -0.5:
            natural_clause = (
                " a převahou úmrtí nad narozeními dalších "
                f"<strong>{cz_number(abs(natural_total), 0)}</strong>"
            )
        elif natural_total > 0.5:
            natural_clause = (
                " a převahou narození nad úmrtími přibylo "
                f"<strong>{cz_number(natural_total, 0)}</strong> lidí"
            )
        else:
            natural_clause = " a narození a úmrtí byla vyrovnaná"
        sections.append(
            f"<p>Ve skutečnosti obec {html.escape(context.town)} za {years_label} "
            f"{migration_clause}{natural_clause}.</p>"
        )
        context.defer_claim(
            "index", comparison_title,
            "Čistá změna stěhováním za sledované roky", value=round(net_total, 3),
            unit="osob", status="observed", kind="derived_scenario_linkage",
            source_reference=f"{data['source_reference']}:focus_net_migration_total",
            numeric_check=False,
        )
        if natural_total is not None:
            context.defer_claim(
                "index", comparison_title,
                "Přirozená změna za sledované roky", value=round(natural_total, 3),
                unit="osob", status="observed", kind="derived_scenario_linkage",
                source_reference=f"{data['source_reference']}:focus_natural_change_total",
                numeric_check=False,
            )
    in_years = f"letech {start}–{end}" if start != end else f"roce {start}"
    sections.append(
        f"<p>V {in_years} připadalo na 1 000 obyvatel ročně "
        f"<strong>{cz_number(rates['immigration_per_1000'], 1)}</strong> přistěhovalých a "
        f"<strong>{cz_number(rates['emigration_per_1000'], 1)}</strong> vystěhovalých, "
        f"saldo {_signed_num(rates['net_migration_per_1000'], 1)}. "
        f"Medián {data['included_municipalities']} podobně velkých obcí činil "
        f"{cz_number(medians['immigration_per_1000'], 1)} přistěhovalých a "
        f"{cz_number(medians['emigration_per_1000'], 1)} vystěhovalých, "
        f"saldo {_signed_num(medians['net_migration_per_1000'], 1)}.</p>"
    )
    table_rows = []
    for metric, label, signed in (
        ("immigration_per_1000", "Přistěhovalí", False),
        ("emigration_per_1000", "Vystěhovalí", False),
        ("net_migration_per_1000", "Saldo stěhování", True),
    ):
        focus = rates[metric]
        median = medians[metric]
        difference = focus - median
        if signed:
            display_focus = _signed_num(focus, 1)
            display_median = _signed_num(median, 1)
            display_difference = _signed_num(difference, 1)
        else:
            display_focus = cz_number(focus, 1)
            display_median = cz_number(median, 1)
            display_difference = _signed_num(difference, 1)
        table_rows.append([label, display_focus, display_median, display_difference])
        for key, value in (
            ("focus", focus), ("peer_median", median), ("difference", difference),
        ):
            context.defer_claim(
                "index", comparison_title,
                f"{label} – {key} (na 1 000 obyvatel ročně)",
                value=round(value, 4), unit="osob na 1 000 obyvatel a rok",
                status="derived_observed", kind="derived_scenario_linkage",
                source_reference=f"{data['source_reference']}:{metric}:{key}",
                numeric_check=False,
            )
    for label, value, unit in (
        ("Počet zařazených srovnávaných obcí", data["included_municipalities"], "obcí"),
        ("Počet obcí v pevné skupině", data["fixed_cohort_municipalities"], "obcí"),
        ("Počet vyřazených obcí", data["excluded_municipalities"], "obcí"),
    ):
        context.defer_claim(
            "index", comparison_title, label,
            value=value, unit=unit, status="derived_observed",
            kind="derived_scenario_linkage",
            source_reference=f"{data['source_reference']}:cohort_counts",
            numeric_check=False,
        )
    sections.append(
        table_html(
            f"{comparison_title} – roční průměr {start}–{end} "
            "(na 1 000 obyvatel)",
            [
                ("Ukazatel", "text"),
                (f"Obec {context.town}", "num"),
                (f"{group_label} – medián", "num"),
                ("Rozdíl obce proti mediánu", "num"),
            ],
            table_rows,
        )
    )
    band = data.get("population_band") or []
    band_text = ""
    if len(band) == 2 and all(_number(item) is not None for item in band):
        low, high = _number(band[0]), _number(band[1])
        band_text = (
            f" v pásmu {cz_number(low, 0)}–{cz_number(high, 0)} obyvatel"
        )
        for label, value in (
            ("Dolní hranice pásma srovnávaných obcí", int(low)),
            ("Horní hranice pásma srovnávaných obcí", int(high)),
        ):
            context.defer_claim(
                "index", comparison_title, label,
                value=value, unit="osob", status="derived_observed",
                kind="derived_scenario_linkage",
                source_reference="upstream:housing:peer_selection:population_band",
                numeric_check=False,
            )
    excluded = data["excluded_municipalities"]
    excluded_text = (
        f"{excluded} vyřazeno pro chybějící, odmítnuté nebo územně nesrovnatelné údaje"
        if excluded
        else "žádná obec nebyla vyřazena"
    )
    group_rule = (
        "výslovně vybrané obce" if data.get("cohort") == "explicit"
        else "pevná skupina obcí z ověřeného bytového běhu"
    )
    sections.append(
        f'<p class="peer-rule">Pravidlo výběru: {group_rule}{band_text}; '
        f"z {data['fixed_cohort_municipalities']} obcí "
        f"bylo zařazeno <strong>{data['included_municipalities']}</strong> obcí s úplnými "
        f"a územně srovnatelnými údaji za {years_label} ({excluded_text}; chybějící údaje "
        "nenahrazujeme nulou). Obec sama není součástí srovnávací skupiny. "
        '<a href="bydleni.html#podobne-velke-obce">Seznam srovnávaných obcí</a>.</p>'
    )
    return "".join(sections)


def _outlook_migration_scenarios_html(context, scenarios, horizon):
    metrics = ("arrivals", "departures", "net_migration")
    series = defaultdict(lambda: defaultdict(dict))
    for row in context.scenario_series:
        if (
            row["domain"] == "demography"
            and row["scenario"] in scenarios
            and row["year"] <= horizon
            and row["metric"] in metrics
            and row["value"] is not None
        ):
            series[row["scenario"]][row["metric"]][row["year"]] = row
    table_rows = []
    scenario_summary = {}
    any_nonconstant = False
    for scenario in scenarios:
        values = {}
        source_refs = {}
        constant = True
        any_value = False
        for metric in metrics:
            points = series.get(scenario, {}).get(metric, {})
            if not points:
                values[metric] = None
                source_refs[metric] = f"upstream:demography:projection.csv:scenario={scenario}:metric={metric}"
                constant = False
                continue
            ordered = [points[year] for year in sorted(points)]
            numbers = [point["value"] for point in ordered]
            if any(value is None or not math.isfinite(value) for value in numbers):
                values[metric] = None
                source_refs[metric] = f"upstream:demography:projection.csv:scenario={scenario}:metric={metric}"
                constant = False
                continue
            any_value = True
            if max(numbers) - min(numbers) > 1e-6:
                constant = False
            values[metric] = sum(numbers) / len(numbers) if not constant else numbers[0]
            source_refs[metric] = ordered[0]["source_reference"]
        if not any_value:
            continue
        if not constant:
            any_nonconstant = True
        def fmt_plain(value, signed=False):
            if value is None:
                return "—"
            if abs(value - round(value)) < 1e-6:
                if signed:
                    return _signed_num(value, 0)
                return cz_number(value, 0)
            return _signed_num(value, 1) if signed else cz_number(value, 1)
        row = [
            scenario_label(scenario),
            fmt_plain(values["arrivals"]),
            fmt_plain(values["departures"]),
            fmt_plain(values["net_migration"], signed=True),
        ]
        table_rows.append(row)
        scenario_summary[scenario] = values
        for metric, label in zip(
            metrics, ("Přistěhovalí ročně", "Vystěhovalí ročně", "Saldo stěhování ročně")
        ):
            value = values.get(metric)
            if value is None:
                continue
            context.defer_claim(
                "index", "Stěhování podle scénářů",
                f"{label} – {scenario_label(scenario)}",
                value=round(value, 4), unit="osob/rok", status="conditional",
                kind="derived_scenario_linkage",
                source_reference=source_refs[metric],
                numeric_check=False,
            )
        scenario_summary[scenario]["constant"] = constant
    if not table_rows:
        return ""
    text = []
    reference = scenario_summary.get("recent")
    if reference and all(reference.get(metric) is not None for metric in metrics):
        text.append(
            f"V referenčním scénáři „{html.escape(scenario_label('recent'))}“ představuje "
            f"{cz_number(reference['arrivals'], 0)} příchodů a "
            f"{cz_number(reference['departures'], 0)} odchodů ročně saldo "
            f"{_signed_num(reference['net_migration'], 0)} lidí ročně."
        )
    worst_name = None
    worst_net = None
    for scenario, values in scenario_summary.items():
        if scenario == "recent" or values.get("net_migration") is None:
            continue
        if worst_net is None or values["net_migration"] < worst_net:
            worst_net = values["net_migration"]
            worst_name = scenario
    if worst_name and worst_net is not None and all(
        scenario_summary[worst_name].get(metric) is not None for metric in metrics
    ):
        values = scenario_summary[worst_name]
        if reference and reference.get("net_migration") is not None and worst_net < reference["net_migration"]:
            text.append(
                f"V nepříznivé variantě „{html.escape(scenario_label(worst_name))}“ je to "
                f"{cz_number(values['arrivals'], 0)} příchodů a "
                f"{cz_number(values['departures'], 0)} odchodů, tedy "
                f"{_signed_num(worst_net, 0)} lidí ročně."
            )
    if any_nonconstant:
        text.append(
            "Roční počty se v některých scénářích v čase mění; v tabulce jsou průměrné "
            "roční hodnoty za efektivní horizont."
        )
    else:
        text.append(
            "Budoucí roční počty jsou v těchto scénářích konstantní. Podrobné křivky "
            "a přesné roční tabulky jsou v detailu."
        )
    return (
        '<p class="outlook-scenario-summary">' + " ".join(text) + "</p>"
        + table_html(
            "Předpoklady a saldo stěhování podle scénářů (roční hodnoty)",
            [
                ("Scénář", "text"),
                ("Přistěhovalí ročně", "num"),
                ("Vystěhovalí ročně", "num"),
                ("Saldo ročně", "num"),
            ],
            table_rows,
        )
        + '<p><a href="obyvatelstvo.html#stehovani-podle-scenaru">'
        "Podrobné křivky a přesné roční tabulky stěhování podle scénářů</a></p>"
    )


def _overview_migration_route(context):
    """Overview link to the migration-by-municipality section, when it has data (#35)."""
    if "demography" not in context.domains:
        return ""
    domestic = demography_migration_data(context)
    if domestic.get("status") in {"absent", "upstream_unavailable"}:
        return ""
    if not domestic.get("coverage"):
        return ""
    return (
        '<p class="topic-route"><a href="obyvatelstvo.html#stehovani">'
        "Odkud se lidé do obce stěhují a kam odcházejí (podle obcí)</a></p>"
    )


def _outlook_section(context):
    horizon = _year_from_value(context.effective_horizon)
    endpoints = [row for row in context.scenario_series if row["year"] == horizon]
    if not endpoints:
        return ""

    def chart(title, values, digits):
        rows = []
        bars = []
        for label, item in values:
            if not item:
                continue
            value, lower, upper = (item[key] for key in ("value", "value_lower", "value_upper"))
            display = (
                cz_number(value, digits)
                if value is not None
                else f"{cz_number(lower, digits)} až {cz_number(upper, digits)}"
            )
            rows.append([label, display])
            mark = (
                (lower, upper, "range") if value is None
                else (0, value, "second" if value < 0 else "main")
            )
            bars.append((label, mark, display))
            for key, number in (("value", value), ("value_lower", lower), ("value_upper", upper)):
                if number is not None:
                    context.add_claim(
                        "index", title, label, value=number, unit=item["unit"], status=item["status"],
                        evidence_ids=[item["evidence_id"]] if item["evidence_id"] else [],
                        source_reference=f'{item["source_reference"]}:{key}',
                    )
        if not rows:
            return ""
        unit = values[0][1]["unit"]
        domain = chart_components.bar_domain([edge for _, mark, _ in bars for edge in mark[:2]])
        return (
            '<div class="outlook-figure">'
            + chart_components.bar_chart(
                f"{html.escape(title)} ({html.escape(unit)})",
                [
                    chart_components.bar_row(
                        label, chart_components.bar_line([mark], display, domain)
                    )
                    for label, mark, display in bars
                ],
                value_chars=max(len(display) for _, _, display in bars) + 1,
            )
            + '<details class="outlook-annual-values"><summary>Přesné hodnoty</summary>'
            + table_html(f"{title} ({unit})", [("Scénář", "text"), ("Hodnota", "num")], rows)
            + "</details></div>"
        )

    def select(domain, metric):
        return {
            row["scenario"]: row for row in endpoints
            if row["domain"] == domain and row["metric"] == metric
        }

    def values(items, names, name_formatter):
        return [(name_formatter(name), items[name]) for name in names if name in items]

    forecast = []
    population = select("demography", "closing_population")
    reference_scenario = _reference_scenario_name(context)
    if population:
        selected = [key for key in ("recent", "zero", "stress") if key in population] or list(population)[:3]
        if reference_scenario not in selected and reference_scenario in population:
            selected = [reference_scenario, *selected][:3]
        trajectories = _outlook_population_chart(
            context, selected,
            "Počet obyvatel: skutečný vývoj a podmíněné scénáře",
        )
        first_scenario_year = min(
            (row["year"] for row in context.scenario_series
             if row["domain"] == "demography" and row["metric"] == "closing_population"),
            default=horizon,
        )
        cause = _population_decline_explanation(context, reference_scenario)
        forecast.append(_section(
            "Jak se může změnit počet obyvatel",
            (trajectories or chart(
                "Počet obyvatel ve vybraných scénářích", values(population, selected, scenario_label),
                0,
            ))
            + cause
            + "<p>Graf ukazuje zvlášť skutečný vývoj obyvatel obce a zvlášť podmíněné "
            f"scénáře od roku {first_scenario_year}. "
            "Výsledky scénářů závisejí na stěhování a na tom, jak se budou vyvíjet "
            'počty narozených a zemřelých. <a href="obyvatelstvo.html">'
            "Historický vývoj a předpoklady všech scénářů</a></p>",
            "vyhled-obyvatele",
        ))
        forecast.append(_reader_guide_html())

    migration_html = _outlook_migration_history_chart(context)
    if "housing" in context.domains:
        peer_data = getattr(context, "peer_migration", None) or peer_migration_comparison(context)
        migration_html += _outlook_peer_migration_html(context, peer_data)
    if population:
        migration_scenarios = [
            key for key in ("recent", "zero", "stress")
            if any(
                row["domain"] == "demography" and row["scenario"] == key
                and row["metric"] == "arrivals"
                for row in context.scenario_series
            )
        ] or selected
        migration_html += _outlook_migration_scenarios_html(context, migration_scenarios, horizon)
    if migration_html:
        migration_html += _overview_migration_route(context)
    if migration_html:
        forecast.append(_section(
            "Jak se lidé stěhují",
            migration_html
            + "<p>Přistěhovalí jsou lidé, kteří se do obce během roku přistěhovali; "
            "vystěhovalí se z obce odstěhovali. Skutečný vývoj je oddělený od podmíněných "
            'scénářů; podrobné roční údaje najdete v <a href="obyvatelstvo.html">'
            "kapitole Obyvatelstvo</a>.</p>",
            "vyhled-stehovani",
        ))

    occupied = select("housing-demand", "occupied_dwellings")
    hh = context.highlights.get("housing-demand") or {}
    demog = hh.get("preferred_demographic_scenario") or hh.get("baseline_demographic_scenario") or "recent"
    profile = hh.get("baseline_profile") or "reference"
    stock = hh.get("baseline_stock_scenario") or "reference"
    base = f"{demog}|{profile}|{stock}"
    smaller = f"{demog}|declining_household_size|{stock}"
    replacement = f"{demog}|declining_household_size|replacement_maintenance"

    if base in occupied:
        observed = context.first_finding(
            "housing-demand", field="census_mean_residents_per_occupied_dwelling",
        )
        observation_text = ""
        observed_year = _year_from_value(observed.get("year")) if observed else None
        if observed_year and (value := _number(observed.get("value"))) is not None:
            observation_text = (
                f"<p>Při sčítání v roce {observed_year} připadalo na obydlený byt "
                f"v průměru <strong>{cz_number(value, 2)} osoby</strong>. Níže zobrazený modelový "
                "poměr vychází z počtu osob v domácnostech a má odlišné vymezení.</p>"
            )
            context.add_claim(
                "index", "Kolik bytů může být potřeba a proč", "Osoby na obydlený byt při sčítání",
                value=value, evidence_ids=[observed["id"]], unit="osob/byt", status="observed",
            )
        gross = select("housing-demand", "cumulative_gross_new_construction")
        occupancy = select("housing-demand", "modelled_household_persons_per_occupied_dwelling")
        comparison = list(dict.fromkeys((base, smaller)))
        construction = list(dict.fromkeys((base, smaller, replacement)))
        profile_labels = {
            scenario_id: _variant_short_label(scenario_id)
            for scenario_id in set(comparison) | set(construction)
        }
        occupancy_chart = _outlook_line_chart(
            context, comparison, "housing-demand",
            "modelled_household_persons_per_occupied_dwelling",
            "Modelový počet osob z domácností na obydlený byt v čase",
            unit="osob/byt", digits=2, tick_digits=2, labels=profile_labels,
        )
        occupied_chart = _outlook_line_chart(
            context, comparison, "housing-demand", "occupied_dwellings",
            "Počet obydlených bytů v čase", unit="bytů", digits=0,
            labels=profile_labels,
        )
        gross_chart = _outlook_line_chart(
            context, construction, "housing-demand", "cumulative_gross_new_construction",
            "Hrubá nová výstavba v součtu v čase", unit="bytů", digits=1,
            labels=profile_labels,
        )
        occupancy_explanation = ""
        if base != smaller and smaller in occupied and base in occupied:
            baseline, alternative = occupied[base], occupied[smaller]
            change = alternative["value"] - baseline["value"]
            magnitude = cz_number(
                round(abs(change), -1) if abs(change) >= 10 else round(abs(change), 1), 0
            )
            if change > 0.5:
                direction_text = f"zhruba o <strong>{magnitude} obydlených bytů více</strong>"
            elif change < -0.5:
                direction_text = f"zhruba o <strong>{magnitude} obydlených bytů méně</strong>"
            else:
                direction_text = "přibližně stejně obydlených bytů"
            occupancy_explanation = (
                '<p class="outlook-answer"><strong>Závěr:</strong> Při stejném počtu obyvatel ' 
                f"vychází ve variantě s menšími domácnostmi {direction_text} než v referenční "
                f"variantě na horizontu {horizon}. Měří se rozdíl v počtu obydlených bytů; "
                "počet nových bytů se počítá zvlášť.</p>"
            )
            context.defer_claim(
                "index", "Kolik bytů může být potřeba a proč",
                "Rozdíl v počtu obydlených bytů při menších domácnostech",
                value=change, unit="bytů", status="conditional",
                kind="derived_scenario_linkage",
                source_reference=(
                    alternative["source_reference"] + " minus " + baseline["source_reference"]
                ),
                numeric_check=False,
            )
        construction_explanation = ""
        smaller_gross = _number((gross.get(smaller) or {}).get("value"))
        replacement_gross = _number((gross.get(replacement) or {}).get("value"))
        if smaller_gross is not None and replacement_gross is not None:
            gross_years = sorted({
                row["year"] for row in context.scenario_series
                if row["domain"] == "housing-demand"
                and row["metric"] == "cumulative_gross_new_construction"
                and row["scenario"] in {smaller, replacement}
                and row["year"] <= horizon
            })
            period = (
                f"roky {gross_years[0]}–{gross_years[-1]}"
                if len(gross_years) > 1 else f"rok {gross_years[0]}"
            ) if gross_years else f"období do roku {horizon}"
            loss_rate = _housing_stock_loss_rate(context, _variant_parts(replacement)[2])
            smaller_round = int(math.floor(smaller_gross + 0.5))
            replacement_round = int(math.floor(replacement_gross + 0.5))
            if loss_rate is not None:
                loss_text = (
                    "při předpokladu hypotetického ročního úbytku fondu "
                    f"{cz_number(loss_rate * 100, 1)} % ročně"
                )
                context.defer_claim(
                    "index", "Kolik bytů může být potřeba a proč",
                    "Modelový roční úbytek fondu v hypotetickém scénáři",
                    value=round(loss_rate * 100, 3), unit="% ročně", status="conditional",
                    kind="derived_scenario_linkage",
                    source_reference=(
                        "upstream:housing-demand:parameters.json:stock_scenarios:"
                        "replacement_maintenance:annual_stock_loss_rate"
                    ),
                    numeric_check=False,
                )
            else:
                loss_text = "při předpokladu modelovaného ročního úbytku fondu (výše není v datech dostupná)"
            construction_explanation = (
                "<p><strong>Potřeba nové výstavby:</strong> Počítá se rok po roce a odděleně "
                "od počtu obydlených bytů. Při menších domácnostech bez modelovaných ztrát "
                f"fondu vychází v součtu za {period} zhruba <strong>{smaller_round} nových "
                f"bytů</strong>. {loss_text[:1].upper() + loss_text[1:]} vychází zhruba "
                f"<strong>{replacement_round} nových bytů</strong>. Tento předpokládaný roční "
                "úbytek je vstupem hypotetického scénáře, nikoli pozorovanou skutečností.</p>"
            )
            for value_label, value_raw, value_round, endpoint in (
                ("Nové byty při menších domácnostech bez ztrát fondu", smaller_gross, smaller_round, gross.get(smaller)),
                ("Nové byty při menších domácnostech s ročním úbytkem fondu", replacement_gross, replacement_round, gross.get(replacement)),
            ):
                context.defer_claim(
                    "index", "Kolik bytů může být potřeba a proč", value_label,
                    value=value_round, unit="bytů", status="conditional",
                    kind="derived_scenario_linkage",
                    source_reference=(
                        (endpoint or {}).get("source_reference")
                        or f"upstream:housing-demand:demand_scenarios_annual.csv:cumulative_gross_new_construction:{value_raw}"
                    ),
                    numeric_check=False,
                )
        else:
            construction_explanation = (
                "<p><strong>Potřeba nové výstavby:</strong> Ověřené hodnoty pro menší "
                "domácnosti bez ztrát nebo s modelovaným úbytkem fondu nejsou pro tento "
                "horizont k dispozici; chybějící hodnoty nedosazujeme.</p>"
            )
        variant_notes = ""
        variants = list(dict.fromkeys((*comparison, *construction)))
        if variants:
            variant_notes = (
                '<div class="variant-explanations"><p><strong>Co znamenají varianty v grafech:</strong></p><ul>'
            )
            for variant in variants:
                detail = _variant_full_label(variant)
                stock_name = _variant_parts(variant)[2]
                loss_rate = _housing_stock_loss_rate(context, stock_name)
                if loss_rate is not None and loss_rate > 0:
                    detail += (
                        f" (hypotetický roční úbytek fondu {cz_number(loss_rate * 100, 1)} %)"
                    )
                variant_notes += (
                    f"<li><strong>{html.escape(_variant_short_label(variant))}</strong> = "
                    f"{html.escape(detail)}.</li>"
                )
            variant_notes += "</ul></div>"
        forecast.append(_section(
            "Kolik bytů může být potřeba a proč",
            occupancy_explanation
            + "<p>Když v jednom bytě bydlí méně lidí, stejný počet obyvatel potřebuje více bytů. "
            f"Srovnání drží stejný demografický scénář ({html.escape(scenario_label(demog))}) "
            "a mění předpoklady o domácnostech či obnově fondu.</p>"
            + observation_text
            + (occupancy_chart or chart("Modelový počet osob z domácností na obydlený byt", values(
                occupancy, comparison, _variant_short_label,
            ), 2))
            + (occupied_chart or chart("Počet obydlených bytů na konci období", values(
                occupied, comparison, _variant_short_label,
            ), 0))
            + variant_notes
            + construction_explanation
            + (gross_chart or chart("Hrubá nová výstavba v součtu za modelované období", values(
                gross, construction, _variant_short_label,
            ), 1))
            + '<p><a href="potreba-bydleni.html#velikost-domacnosti">Kolik bytů by bylo potřeba, '
            "kdyby se domácnosti zmenšovaly?</a> · "
            '<a href="potreba-bydleni.html#citlivost-bydleni">Jak výsledek závisí na dalších '
            "předpokladech?</a> · "
            '<a href="potreba-bydleni.html#predpoklady-bydleni">Výchozí stav a předpoklady bydlení</a>'
            + (
                f' · <a href="bydleni.html#{CENSUS_COMPOSITION_ANCHOR}">Jaké domácnosti tu dnes žijí '
                "a v jakých bytech?</a>"
                if census_household_dwelling_data(context)["status"] == "available"
                else ""
            )
            + "</p>"
            + _outlook_capacity(context, demog, horizon),
            "vyhled-bydleni",
        ))

    annual = select("fiscal", "annual_difference_vs_constant_population_czk")
    cumulative = select("fiscal", "cumulative_difference_vs_constant_population_czk")
    fiscal_scenario = next((name for name in (demog, "recent", *sorted(annual.keys() | cumulative.keys()))
                            if name in annual or name in cumulative), None)
    if fiscal_scenario:
        example = annual.get(fiscal_scenario) or cumulative[fiscal_scenario]
        fiscal_years = sorted({
            row["year"] for row in context.scenario_series
            if row["domain"] == "fiscal" and row["scenario"] == fiscal_scenario
        })
        first_fiscal_year = fiscal_years[0] if fiscal_years else horizon
        price_year = example.get("price_base_year") or (context.highlights.get("fiscal") or {}).get("tax_base_year") or "—"
        title = (
            "Roční rozdíl příjmů ze sdílených daní proti stálému počtu obyvatel "
            f"(ceny {price_year})"
        )
        effect = _outlook_line_chart(
            context, [fiscal_scenario], "fiscal", "annual_difference_vs_constant_population_czk",
            title, unit="mil. Kč", divisor=1_000_000, digits=1,
        )
        totals = []
        annual_value = _number((annual.get(fiscal_scenario) or {}).get("value"))
        cumulative_value = _number((cumulative.get(fiscal_scenario) or {}).get("value"))
        for label, period_label, item in (
            (f"V roce {horizon}", f"rok {horizon}", annual.get(fiscal_scenario)),
            (f"V součtu za roky {first_fiscal_year}–{horizon}", f"roky {first_fiscal_year}–{horizon}", cumulative.get(fiscal_scenario)),
        ):
            if not item:
                continue
            value = item["value"]
            if value is not None:
                display = cz_number(value / 1_000_000, 1)
                context.add_claim(
                    "index", title, label, value=value, unit=item["unit"], status=item["status"],
                    evidence_ids=[item["evidence_id"]] if item["evidence_id"] else [],
                    source_reference=item["source_reference"],
                )
            else:
                display = " až ".join(
                    cz_number(item[key] / 1_000_000, 1) for key in ("value_lower", "value_upper")
                )
                for key in ("value_lower", "value_upper"):
                    context.add_claim(
                        "index", title, label, value=item[key], unit=item["unit"],
                        status=item["status"], source_reference=f'{item["source_reference"]}:{key}',
                    )
            basis_label = (
                f"{label} – rozdíl proti stálému počtu obyvatel, ceny {price_year}"
            )
            totals.append(
                f"<div><dt>{html.escape(basis_label)}</dt><dd>{display} mil. Kč</dd></div>"
            )
        def amount_phrase(value):
            if value is None:
                return "částka není k dispozici"
            magnitude = cz_number(abs(value) / 1_000_000, 1)
            if value < -0.5:
                return f"přibližně o {magnitude} mil. Kč méně"
            if value > 0.5:
                return f"přibližně o {magnitude} mil. Kč více"
            return "přibližně stejně"
        fiscal_sentence = ""
        if annual_value is not None or cumulative_value is not None:
            fiscal_sentence = (
                f"<p>V referenčním scénáři „{html.escape(scenario_label(fiscal_scenario))}“ "
                f"to vychází {amount_phrase(annual_value)} v roce {horizon} a "
                f"{amount_phrase(cumulative_value)} v součtu za roky {first_fiscal_year}–{horizon}, "
                f"při srovnání se stálým počtem obyvatel a v cenách roku {price_year}. "
                "Jde pouze o sdílené daně; ostatní příjmy a výdaje obce mají vlastní vývoj.</p>"
            )
        forecast.append(_section(
            "Co to může znamenat pro příjmy města",
            fiscal_sentence
            + effect
            + '<dl class="outlook-totals">' + "".join(totals) + "</dl>"
            + "<p>Rozdíl je podmíněný a vychází ze změn počtu obyvatel a žáků, které "
            "vstupují do sdílených daní; nejde o celý rozpočet obce.</p>"
            + '<p><a href="fiskalni-scenare.html">Předpoklady a další fiskální scénáře</a></p>',
            "vyhled-finance",
        ))
    links = '<p><a href="data/scenario-series.csv">Stáhnout roční data scénářů (CSV)</a>'
    if "housing" in context.domains:
        peer_data = getattr(context, "peer_migration", None) or {}
        if peer_data.get("available"):
            links += (
                f' · <a href="{PEER_MIGRATION_EXPORT}">'
                "Stáhnout srovnání stěhování mezi obcemi (CSV)</a>"
            )
    links += "</p>"
    return "".join(forecast) + (links if forecast else "")


def build_index_page(context: PublicationContext):
    slug = "index"
    outlook = _outlook_section(context)
    horizon = _year_from_value(context.effective_horizon)
    title = f"{context.town} do roku {horizon}" if outlook else f"{context.town} v datech"
    explanation = "Přehled ověřených údajů o obci a dostupných scénářů dalšího vývoje."
    observed = context.highlight_gate("demography", "observed_end_population")
    observed_year = _year_from_value((context.highlights.get("demography") or {}).get("observed_end_year"))
    if observed["usable"] and observed_year is not None:
        value = _number(observed["value"])
        reference_scenario = _reference_scenario_name(context)
        reference = [
            row for row in context.scenario_series
            if row["domain"] == "demography" and row["scenario"] == reference_scenario
            and row["metric"] == "closing_population" and row["year"] == horizon
        ]
        if value is not None and reference:
            projection = reference[0]
            reference_label = scenario_label(str(reference_scenario or ""), "demography")
            explanation = (
                f"Na konci roku {observed_year} tu žilo <strong>{cz_number(value, 0)} lidí</strong>. "
                f"Podle referenčního scénáře „{html.escape(reference_label)}“ model na konec roku "
                f"{horizon} ukazuje asi <strong>{cz_number(projection['value'], 0)} obyvatel</strong>."
            )
            context.add_claim(
                slug, "Výhled", f"Počet obyvatel na konci roku {observed_year}",
                value=value, unit="osob", status=observed["consumption_status"],
                evidence_ids=context.usable_evidence_ids([observed["evidence_id"]]),
                source_reference="composition:manifest.highlights:demography:observed_end_population",
            )
            context.add_claim(
                slug, "Výhled", f"Počet obyvatel podle referenčního scénáře ({reference_label})",
                value=projection["value"], unit="osob", status=projection["status"],
                source_reference=projection["source_reference"],
            )
    body = [
        '<section class="hero" aria-labelledby="vyhled">',
        '<p class="eyebrow">Přehled obce a podmíněný výhled</p>',
        f'<h1 id="vyhled">{html.escape(title)}</h1>',
        f'<p class="lead">{explanation}</p>',
        "</section>",
    ]
    body.append(outlook)
    # Coverage belongs with methodology, after the reader-facing results.
    coverage = (
        table_html(
            "Rozsah publikace",
            [("Doména", "text"), ("Stav", "text"), ("Úloha", "text")],
            [
                [
                    DOMAIN_PAGES.get(domain, (domain, domain))[1],
                    domain_status_cs(
                        (context.manifest.get("domains") or {}).get(domain, {}).get("status")
                    ),
                    DOMAIN_ROLE_CS.get(
                        str((context.manifest.get("domains") or {}).get(domain, {}).get("role") or ""),
                        "ověřená doména",
                    ),
                ]
                for domain in context.domains
            ],
        )
        + _scope_box(context, "demography")
        + _method_note(
            f"Jednotný efektivní horizont: {'— (bez projekce)' if context.effective_horizon is None else context.effective_horizon}. "
            "Historické roky, cenové báze, census versus roční stav a metodické zlomy "
            "zůstávají oddělené a jsou popsány u příslušných domén."
        )
    )
    # concise headlines per selected domain
    headlines = []
    h = context.highlights

    def index_claim(label, domain, metric, value, unit, evidence_ids=()):
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            return
        ids = context.usable_evidence_ids(evidence_ids)
        numeric_ok = _claim_value_matches(context, ids, value)
        context.add_claim(
            slug,
            "Přehled podle domén",
            label,
            evidence_ids=ids,
            value=value,
            unit=unit,
            kind="finding_value" if ids and numeric_ok else "manifest_highlight",
            source_reference=(
                "" if ids and numeric_ok else f"composition:manifest.highlights:{domain}:{metric}"
            ),
            numeric_check=bool(ids and numeric_ok),
        )

    if "demography" in context.domains:
        start = context.highlight_gate("demography", "observed_start_population")
        end = context.highlight_gate("demography", "observed_end_population")
        if start["usable"] and end["usable"]:
            index_claim(
                "Počet obyvatel na počátku okna",
                "demography",
                "observed_start_population",
                _number(start["value"]),
                "osob",
                [start.get("evidence_id")],
            )
            index_claim(
                "Počet obyvatel na konci okna",
                "demography",
                "observed_end_population",
                _number(end["value"]),
                "osob",
                [end.get("evidence_id")],
            )
            text = (
                f"Počet obyvatel se změnil z {start['display']} ({h['demography'].get('observed_start_year')}) "
                f"na {end['display']} ({h['demography'].get('observed_end_year')})."
            )
            headlines.append(("Obyvatelstvo", "demography", text))
    if "finance" in context.domains:
        rev = context.highlight_gate("finance", "latest_actual_total_revenue_czk_nominal")
        exp = context.highlight_gate("finance", "latest_actual_total_expenditure_czk_nominal")
        if rev["usable"] and exp["usable"]:
            index_claim(
                f"Celkové příjmy {h['finance'].get('latest_actual_year')}",
                "finance",
                "latest_actual_total_revenue_czk_nominal",
                _number(rev["value"]),
                "CZK",
                [rev.get("evidence_id")],
            )
            index_claim(
                f"Celkové výdaje {h['finance'].get('latest_actual_year')}",
                "finance",
                "latest_actual_total_expenditure_czk_nominal",
                _number(exp["value"]),
                "CZK",
                [exp.get("evidence_id")],
            )
            headlines.append(
                (
                    "Finance",
                    "finance",
                    f"V posledním skutečném roce {h['finance'].get('latest_actual_year')} "
                    f"byly celkové příjmy {_money_cs(rev['value'])} a výdaje "
                    f"{_money_cs(exp['value'])}.",
                )
            )
    if "rud" in context.domains:
        latest = h.get("rud", {}).get("latest_period") or {}
        if latest.get("recomputed_share_main_pct") is not None:
            index_claim(
                f"Přepočtený hlavní podíl RUD ({latest.get('allocation_year')})",
                "rud",
                "latest_period.recomputed_share_main_pct",
                _number(latest.get("recomputed_share_main_pct")),
                "%",
            )
            headlines.append(
                (
                    "Rozpočtové určení daní (RUD)",
                    "rud",
                    f"Podle zákona připadá obci hlavní podíl {cz_number(latest.get('recomputed_share_main_pct'), 6)} % "
                    f"ze sdílených daní (ověřeno pro období {latest.get('allocation_year')}). "
                    "Kolik peněz to skutečně znamená, je podmíněný odhad.",
                )
            )
    if "fiscal" in context.domains:
        rows = [
            r
            for r in (h.get("fiscal", {}).get("horizon_summary") or [])
            if isinstance(r, dict)
            and r.get("usable") is not False
            and _number(r.get("cumulative_demographic_effect_czk")) is not None
        ]
        if rows:
            low = min(rows, key=lambda r: _number(r.get("cumulative_demographic_effect_czk")))
            high = max(rows, key=lambda r: _number(r.get("cumulative_demographic_effect_czk")))
            index_claim(
                f"Nejnižší podmíněný fiskální rozdíl – {scenario_label(str(low.get('scenario') or ''), 'demography')}",
                "fiscal",
                "horizon_summary.cumulative_demographic_effect_czk",
                _number(low.get("cumulative_demographic_effect_czk")),
                "CZK",
                [latest.get("evidence_id") for latest in [low] if latest.get("evidence_id")],
            )
            index_claim(
                f"Nejvyšší podmíněný fiskální rozdíl – {scenario_label(str(high.get('scenario') or ''), 'demography')}",
                "fiscal",
                "horizon_summary.cumulative_demographic_effect_czk",
                _number(high.get("cumulative_demographic_effect_czk")),
                "CZK",
                [latest.get("evidence_id") for latest in [high] if latest.get("evidence_id")],
            )
            headlines.append(
                (
                    "Fiskální scénáře",
                    "fiscal",
                    f"Kdyby se počet obyvatel měnil podle různých scénářů, rozdíl ve sdílených "
                    f"daňových příjmech do roku {context.effective_horizon} by se mohl pohybovat zhruba "
                    f"od {_money_cs(low.get('cumulative_demographic_effect_czk'))} "
                    f"do {_money_cs(high.get('cumulative_demographic_effect_czk'))}. "
                    "Není to celý rozpočet obce ani čistý přínos.",
                )
            )
    if "housing" in context.domains:
        occupied = context.highlight_gate("housing", "census_2021_dwellings_occupied")
        total = context.highlight_gate("housing", "census_2021_dwellings_total")
        if occupied["usable"] and total["usable"]:
            index_claim(
                "Byty celkem (Census 2021)",
                "housing",
                "census_2021_dwellings_total",
                _number(total["value"]),
                "bytů",
                [total.get("evidence_id")],
            )
            index_claim(
                "Obydlené byty (Census 2021)",
                "housing",
                "census_2021_dwellings_occupied",
                _number(occupied["value"]),
                "bytů",
                [occupied.get("evidence_id")],
            )
            headlines.append(
                (
                    "Bydlení",
                    "housing",
                    f"Při sčítání 2021 bylo evidováno {total['display']} bytů, z toho "
                    f"{occupied['display']} obydlených; neobydlené byty nejsou automaticky volné.",
                )
            )
    if "housing-demand" in context.domains:
        housing_highlights = h.get("housing-demand", {})
        all_rows = [
            r
            for r in (housing_highlights.get("reference_profile_horizon_summary") or [])
            if isinstance(r, dict) and r.get("usable") is not False
        ]
        scenario_rows = [
            r for r in all_rows
            if str(r.get("demographic_scenario") or r.get("scenario_id") or "") != "constant_population"
        ] or all_rows
        valued_rows = []
        for row in scenario_rows:
            value = _number(row.get("additional_occupied_requirement"))
            if value is None:
                continue
            raw_name = str(row.get("demographic_scenario") or row.get("scenario_id") or "").split("|")[0]
            valued_rows.append((scenario_label(raw_name, "demography"), value))
        if valued_rows:
            values = [value for _label, value in valued_rows]
            low_row = min(valued_rows, key=lambda item: item[1])
            high_row = max(valued_rows, key=lambda item: item[1])
            index_claim(
                f"Změna potřeby obydlených bytů proti výchozímu stavu – největší pokles ({context.effective_horizon})",
                "housing-demand",
                "reference_profile_horizon_summary.additional_occupied_requirement",
                min(values),
                "bytů",
            )
            index_claim(
                f"Změna potřeby obydlených bytů proti výchozímu stavu – nejmenší pokles ({context.effective_horizon})",
                "housing-demand",
                "reference_profile_horizon_summary.additional_occupied_requirement",
                max(values),
                "bytů",
            )
            opening_year = _year_from_value(housing_highlights.get("opening_year"))
            basis = (
                f"výchozím stavem modelu v roce {opening_year}"
                if opening_year is not None else "výchozím stavem modelu"
            )
            if all(value <= 0 for value in values):
                change_sentence = (
                    f"ve srovnání s {basis} nižší, a to o "
                    f"{cz_number(abs(high_row[1]), 1)} až {cz_number(abs(low_row[1]), 1)} obydlených bytů "
                    f"(největší pokles: {low_row[0]}; nejmenší: {high_row[0]})"
                )
            elif all(value >= 0 for value in values):
                change_sentence = (
                    f"ve srovnání s {basis} vyšší, a to o "
                    f"{cz_number(abs(low_row[1]), 1)} až {cz_number(abs(high_row[1]), 1)} obydlených bytů "
                    f"(nejmenší růst: {low_row[0]}; největší: {high_row[0]})"
                )
            else:
                change_sentence = (
                    f"proti {basis} rozdílná: od poklesu o {cz_number(abs(low_row[1]), 1)} obydlených bytů "
                    f"({low_row[0]}) po růst o {cz_number(abs(high_row[1]), 1)} obydlených bytů "
                    f"({high_row[0]})"
                )
            headlines.append(
                (
                    "Potřeba bydlení",
                    "housing-demand",
                    f"Podle podmíněných propočtů na horizontu {context.effective_horizon} je potřeba "
                    f"obydlených bytů {change_sentence} podle jednotlivých demografických scénářů "
                    "při referenčních předpokladech o domácnostech a zásobě bytů. Nejde o tržní "
                    "poptávku ani o návrh, kolik se má postavit.",
                )
            )
    if "spatial" in context.domains:
        area = context.highlight_gate("spatial", "municipality_area_m2")
        parcels = context.highlight_gate("spatial", "parcel_geometry_count")
        if area["usable"] and parcels["usable"]:
            index_claim(
                "Plocha obce",
                "spatial",
                "municipality_area_m2",
                _number(area["value"]),
                "m²",
                [area.get("evidence_id")],
            )
            index_claim(
                "Parcelní geometrie",
                "spatial",
                "parcel_geometry_count",
                _number(parcels["value"]),
                "parcel",
                [parcels.get("evidence_id")],
            )
            headlines.append(
                (
                    "Území",
                    "spatial",
                    f"Obec má rozlohu {_area_cs(area['value'])} a v evidenci je "
                    f"{parcels['display']} parcel. "
                    "Katastrální kategorie neříkají, jak se půda skutečně využívá.",
                )
            )
    if "spatial-planning" in context.domains:
        eff = context.highlight_gate("spatial-planning", "effective_plan_area_count")
        if eff["usable"] and _number(eff["value"]) not in (None, 0):
            index_claim(
                "Účinné plánovací plochy",
                "spatial-planning",
                "effective_plan_area_count",
                _number(eff["value"]),
                "ploch",
                [eff.get("evidence_id")],
            )
            headlines.append(
                (
                    "Územní plány",
                    "spatial-planning",
                    f"Ověřený běh obsahuje {eff['display']} účinných plánovacích ploch; "
                    "návrhy a překonané dokumenty do kapacity nevstupují.",
                )
            )
        else:
            headlines.append(
                (
                    "Územní plány",
                    "spatial-planning",
                    "Účinná strojově čitelná geometrie územního plánu není v tomto běhu k dispozici; "
                    "plochy ani kapacitní mapa se nevytvářejí.",
                )
            )
    if "spatial-capacity" in context.domains:
        headlines.append((
            "Možnosti výstavby", "spatial-capacity",
            "Posuzované plochy, modelované množství nové výstavby a omezení podkladů.",
        ))
    age_card = build_age_overview_card(context, slug) if "demography" in context.domains else ""
    fiscal_sensitivity_card = (
        build_fiscal_sensitivity_overview_card(context, slug)
        if "fiscal" in context.domains
        else ""
    )
    functional_card = (
        build_functional_expenditure_overview_card(context)
        if "finance" in context.domains
        else ""
    )
    census_card = build_census_overview_card(context) if "housing" in context.domains else ""
    territorial_card = build_territorial_stock_overview_card(context)
    services_card = build_services_overview_card(context)
    commuting_card = build_commuting_overview_card(context)
    transport_card = build_transport_overview_card(context)
    waste_card = build_waste_overview_card(context)
    map_card = build_map_overview_card(context)
    if (
        headlines
        or age_card
        or fiscal_sensitivity_card
        or functional_card
        or census_card
        or territorial_card
        or services_card
        or commuting_card
        or transport_card
        or waste_card
        or map_card
    ):
        cards = []
        for label, slug_domain, text in headlines:
            page_slug = DOMAIN_PAGES.get(slug_domain, (slug_domain, label))[0]
            cards.append(
                f'<article class="overview-card"><h3><a href="{page_slug}.html">'
                f"{html.escape(label)}</a></h3><p>{html.escape(text)}</p></article>"
            )
        if age_card:
            cards.append(age_card)
        if fiscal_sensitivity_card:
            cards.append(fiscal_sensitivity_card)
        if functional_card:
            cards.append(functional_card)
        if census_card:
            cards.append(census_card)
        if territorial_card:
            cards.append(territorial_card)
        if services_card:
            cards.append(services_card)
        if commuting_card:
            cards.append(commuting_card)
        if transport_card:
            cards.append(transport_card)
        if waste_card:
            cards.append(waste_card)
        if map_card:
            cards.append(map_card)
        body.append(
            _section(
                "Hlavní čísla podle témat",
                '<div class="overview-grid">' + "".join(cards) + "</div>",
            )
        )
    body.append(_section(
        "Rozsah publikace",
        "<p>Výhled vychází z podmíněných scénářů a mění se "
        "podle zadaných předpokladů.</p>" + coverage,
        "rozsah-publikace",
    ))
    return {
        "slug": slug,
        "title": "Přehled",
        "body": "".join(body),
        "summary": "Souhrnný přehled ověřených výsledků a rozsahu publikace.",
    }


# ---------------------------------------------------------------------- public data and inventories


def _write_csv_file(path: Path, fieldnames, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(fieldnames), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {key: "" if row.get(key) is None else row.get(key) for key in fieldnames}
            )


def _write_json_file(path: Path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _public_evidence_payload(context):
    findings = []
    for finding in sorted(context.usable_findings, key=lambda item: str(item.get("id"))):
        item = dict(finding)
        # internal implementation diagnostics are not public evidence fields
        item.pop("domain_validation_status", None)
        item.pop("classification_error", None)
        findings.append(item)
    return {
        "status": "public_evidence_subset_usable_only",
        "analytical_fingerprint": context.composition["digest"],
        "municipality": context.municipality,
        "contract": {
            "publication_contract_version": PUBLICATION_CONTRACT_VERSION,
            "composition_contract_version": COMPOSITION_CONTRACT_VERSION,
        },
        "finding_count": len(findings),
        "excluded_unusable_finding_count": len(context.findings)
        - len(findings)
        - len(context.withheld_peer_finding_ids),
        "withheld_peer_finding_count": len(context.withheld_peer_finding_ids),
        "findings": findings,
    }


def _public_source_entries(context):
    """Return the source registry filtered to the publication scope."""

    migration = demography_migration_data(context)
    filter_migration_sources = migration.get("status") in {"present", "upstream_unavailable"}
    allowed_migration_sources = set()
    if migration.get("status") == "present":
        for row in (migration.get("coverage") or []) + (migration.get("flows") or []):
            source_id = row.get("source_id", "")
            if source_id:
                allowed_migration_sources.add(source_id)
    entries = {}
    for source_id, info in sorted((context.sources.get("sources") or {}).items()):
        if not isinstance(info, dict):
            continue
        if filter_migration_sources:
            names = {str(source_id)}
            for field in ("source_ids", "aliases"):
                values = info.get(field)
                if isinstance(values, list):
                    names.update(str(value) for value in values)
            mobility_annual = any(
                name.startswith("mobility_") and not name.startswith("mobility_timeinfo_")
                for name in names
            )
            if mobility_annual and not (names & allowed_migration_sources):
                continue
        entries[source_id] = info
    return entries


def _public_sources_payload(context):
    sources = {}
    for source_id, info in _public_source_entries(context).items():
        keep = (
            "source_id",
            "family",
            "provider",
            "title",
            "metadata_title",
            "url",
            "license",
            "license_url",
            "status",
            "dataset_reference_date",
            "reference_date_status",
            "reference_period",
            "version",
            "sha256",
            "used_by",
            "direct_domains",
            "limitations",
        )
        item = {key: info.get(key) for key in keep if info.get(key) not in (None, "", [])}
        sources[source_id] = item
    return {
        "status": "public_source_registry_subset",
        "municipality": context.municipality,
        "sources": sources,
        "dependency_references": context.sources.get("dependency_references") or {},
    }


def _public_data_exports(context):
    out = {}
    indicator_fields = [
        "indicator_id",
        "domain",
        "metric",
        "year",
        "scenario",
        "value",
        "unit",
        "status",
        "consumption_status",
        "usable",
        "evidence_id",
        "reference_file",
        "reference_run_fingerprint",
    ]
    indicator_rows = []
    for row in context.indicators:
        indicator_rows.append({key: row.get(key) for key in indicator_fields})
    out["data/integrated-indicators.csv"] = (indicator_fields, indicator_rows)
    migration = demography_migration_data(context)
    if migration.get("status") == "present" and migration.get("coverage"):
        out["data/domestic-migration.csv"] = (
            FLOW_FIELDS,
            [
                {key: row.get(key, "") for key in FLOW_FIELDS}
                for row in migration.get("flows") or []
            ],
        )
        out["data/domestic-migration-coverage.csv"] = (
            COVERAGE_FIELDS,
            [
                {key: row.get(key, "") for key in COVERAGE_FIELDS}
                for row in migration.get("coverage") or []
            ],
        )
    age_export = age_csv_export(context)
    if age_export:
        out["data/vekove-slozeni.csv"] = age_export
    functional_export = functional_expenditure_csv_export(context)
    if functional_export:
        out[FUNCTIONAL_EXPORT] = functional_export
    census_export = census_composition_csv_export(context)
    if census_export:
        out[CENSUS_COMPOSITION_EXPORT] = census_export
    territorial_export = territorial_stock_csv_export(context)
    if territorial_export:
        out[TERRITORIAL_STOCK_EXPORT] = territorial_export
    services_export = services_csv_export(context)
    if services_export:
        out[services_publication.CSV_PATH] = services_export
    commuting_export = commuting_csv_export(context)
    if commuting_export:
        out[commuting_publication.CSV_PATH] = commuting_export
    peers_export = population_peers_csv_export(context)
    if peers_export:
        out[population_peers_publication.CSV_PATH] = peers_export
    transport_export = transport_csv_export(context)
    if transport_export:
        out[transport_publication.CSV_PATH] = transport_export
    waste_data = waste_publication_data(context)
    if waste_data.get("status") == "available":
        out[waste_publication.CSV_PATH] = (
            list(waste_publication.CSV_FIELDS), waste_publication.csv_rows(waste_data)
        )
    capacity_coverage_export = capacity_coverage_csv_export(context)
    if capacity_coverage_export:
        out[CAPACITY_COVERAGE_EXPORT] = capacity_coverage_export
    profile_export = housing_profile_csv_export(context)
    if profile_export:
        out[HOUSING_PROFILE_EXPORT] = profile_export
    sensitivity_export = housing_sensitivity_csv_export(context)
    if sensitivity_export:
        out[HOUSING_SENSITIVITY_EXPORT] = sensitivity_export
    fiscal_sensitivity_export = fiscal_sensitivity_csv_export(context)
    if fiscal_sensitivity_export:
        out[FISCAL_SENSITIVITY_CSV_PATH] = fiscal_sensitivity_export
    if context.scenario_series:
        out[SCENARIO_SERIES_EXPORT] = (SCENARIO_SERIES_COLUMNS, context.scenario_series)
    peer_rows = peer_migration_export_rows(getattr(context, "peer_migration", None))
    if peer_rows:
        out[PEER_MIGRATION_EXPORT] = (PEER_MIGRATION_COLUMNS, peer_rows)
    # Scenario linkage extract: keep only rows within the effective composition horizon.
    source_linkage = context.composition["result_dir"] / "scenario_linkage.csv"
    effective_years = _year_from_value(context.effective_horizon)
    with source_linkage.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        linkage_fields = list(reader.fieldnames or [])
        linkage_rows = []
        for row in reader:
            linkage_year = _year_from_value(row.get("horizon_year"))
            if effective_years is not None and (
                linkage_year is None or linkage_year > effective_years
            ):
                continue
            if effective_years is None and linkage_year is not None:
                continue
            linkage_rows.append({key: row.get(key) for key in linkage_fields})
    out["data/scenario-linkage.csv"] = (linkage_fields, linkage_rows)
    # capacity scenarios public extract (gated highlight values only)
    capacity_fields = (
        "conditional_net_residential_area_m2",
        "gross_theoretical_capacity_dwellings",
        "gross_new_stock_capacity_dwellings",
        "potential_additional_dwellings",
        "additional_capacity_lower_bound",
        "additional_capacity_upper_bound",
        "replacement_capacity_lower_bound",
        "replacement_capacity_upper_bound",
        "signed_net_stock_change_lower_bound",
        "signed_net_stock_change_upper_bound",
        "unreplaced_stock_loss_lower_bound",
        "existing_dwelling_count_lower_bound",
        "existing_dwelling_count_upper_bound",
    )
    if "spatial-capacity" in context.domains:
        rows = []
        h = context.highlights.get("spatial-capacity") or {}
        for scenario in ("low", "central", "high"):
            summary = (h.get("scenario_summary") or {}).get(scenario) or {}
            statuses = (h.get("metric_status") or {}).get(scenario) or {}
            if not summary:
                continue
            for field in capacity_fields:
                entry = statuses.get(field) or {}
                value = _number(summary.get(field)) if entry.get("usable") is not False else None
                rows.append(
                    {
                        "scenario": scenario,
                        "metric": field,
                        "value": "" if value is None else value,
                        "status": entry.get("status") or ("unavailable" if value is None else ""),
                        "consumption_status": entry.get("consumption_status")
                        or ("unavailable" if value is None else ""),
                        "evidence_id": entry.get("evidence_id") or "",
                    }
                )
        static_req = _capacity_static_requirement(context)
        if static_req.get("comparison_available") and static_req.get("static_difference") is not None:
            rows.append({
                "scenario": "central",
                "metric": "static_gross_capacity_minus_model_requirement_dwellings",
                "value": static_req["static_difference"],
                "status": "conditional",
                "consumption_status": "conditional",
                "evidence_id": ";".join(static_req.get("difference_evidence_ids") or []),
            })
        out["data/capacity-scenarios.csv"] = (
            ["scenario", "metric", "value", "status", "consumption_status", "evidence_id"],
            rows,
        )
        comparison_rows = []
        if (h.get("comparison_row_count") or 0) > 0:
            for linkage in context.scenario_linkage:
                if (
                    str(linkage.get("spatial_capacity_demand_comparison_status") or "")
                    != "conditional_demand_comparison"
                ):
                    continue
                if str(linkage.get("horizon_year")) != str(context.effective_horizon):
                    continue
                comparison_rows.append(
                    {
                        "demographic_scenario": linkage.get("scenario"),
                        "effective_horizon": linkage.get("horizon_year"),
                        "remaining_overlap_years": linkage.get(
                            "spatial_capacity_remaining_overlap_years"
                        ),
                        "remaining_gross_new_construction_requirement": linkage.get(
                            "spatial_capacity_remaining_gross_new_construction_requirement"
                        ),
                        "conditional_deliverable_gross_dwellings_within_remaining_overlap": linkage.get(
                            "spatial_capacity_conditional_deliverable_gross_dwellings"
                        ),
                        "remaining_overlap_years_evidence_id": linkage.get(
                            "spatial_capacity_remaining_overlap_years_evidence_id"
                        ),
                        "remaining_gross_requirement_evidence_id": linkage.get(
                            "spatial_capacity_remaining_gross_new_construction_requirement_evidence_id"
                        ),
                        "deliverable_gross_evidence_id": linkage.get(
                            "spatial_capacity_conditional_deliverable_gross_dwellings_evidence_id"
                        ),
                    }
                )
            if comparison_rows:
                out["data/capacity-comparison.csv"] = (
                    [
                        "demographic_scenario",
                        "effective_horizon",
                        "remaining_overlap_years",
                        "remaining_gross_new_construction_requirement",
                        "conditional_deliverable_gross_dwellings_within_remaining_overlap",
                        "remaining_overlap_years_evidence_id",
                        "remaining_gross_requirement_evidence_id",
                        "deliverable_gross_evidence_id",
                    ],
                    comparison_rows,
                )
    return out


def _finding_register_rows(context):
    locations = defaultdict(set)
    for claim in context.claims():
        ids = claim.get("evidence_ids") or ""
        for item in str(ids).split(";"):
            if item:
                locations[item].add(f"{claim['page']}#{claim['section']}")
    rows = []
    for finding in sorted(context.findings, key=lambda item: str(item.get("id"))):
        evidence_id = str(finding.get("id"))
        usable = finding.get("usable") is True and finding.get("consumption_status") not in {
            "rejected",
            "unavailable",
        }
        withheld = (
            "beyond_effective_composition_horizon"
            if evidence_id in context.beyond_effective_horizon_finding_ids
            else "single_value_of_compared_municipality"
            if evidence_id in context.withheld_peer_finding_ids
            else ""
        )
        if withheld:
            rows.append(
                {
                    "evidence_id": evidence_id,
                    "domain": finding.get("domain") or "",
                    "kind": finding.get("kind") or "",
                    "original_status": finding.get("original_status")
                    or finding.get("status")
                    or "",
                    "consumption_status": finding.get("consumption_status") or "",
                    "usable": "False",
                    "disposition": "excluded",
                    "public_location": "",
                    "exclusion_reason": withheld,
                }
            )
            continue
        if not usable:
            reason = (
                finding.get("composition_scope_status")
                or finding.get("rejection_reason")
                or finding.get("scope_exclusion_reason")
                or f"consumption_status:{finding.get('consumption_status')}"
            )
            rows.append(
                {
                    "evidence_id": evidence_id,
                    "domain": finding.get("domain") or "",
                    "kind": finding.get("kind") or "",
                    "original_status": finding.get("original_status")
                    or finding.get("status")
                    or "",
                    "consumption_status": finding.get("consumption_status") or "",
                    "usable": "False",
                    "disposition": "excluded",
                    "public_location": "",
                    "exclusion_reason": reason,
                }
            )
            continue
        public_locs = sorted(locations.get(evidence_id, ()))
        if public_locs:
            rows.append(
                {
                    "evidence_id": evidence_id,
                    "domain": finding.get("domain") or "",
                    "kind": finding.get("kind") or "",
                    "original_status": finding.get("original_status")
                    or finding.get("status")
                    or "",
                    "consumption_status": finding.get("consumption_status") or "",
                    "usable": "True",
                    "disposition": "published",
                    "public_location": ";".join(public_locs),
                    "exclusion_reason": "",
                }
            )
        else:
            rows.append(
                {
                    "evidence_id": evidence_id,
                    "domain": finding.get("domain") or "",
                    "kind": finding.get("kind") or "",
                    "original_status": finding.get("original_status")
                    or finding.get("status")
                    or "",
                    "consumption_status": finding.get("consumption_status") or "",
                    "usable": "True",
                    "disposition": "structured_evidence_download",
                    "public_location": "evidence-public.json",
                    "exclusion_reason": "",
                }
            )
    by_id = {str(finding.get("id")): finding for finding in context.findings}
    for row in rows:
        finding = by_id.get(str(row.get("evidence_id"))) or {}
        row["source_ids"] = ";".join(str(item) for item in (finding.get("source_ids") or []))
        lineage = []
        for field in (
            "derived_from",
            "input_finding_ids",
            "lineage_finding_ids",
            "component_finding_ids",
        ):
            values = finding.get(field)
            if isinstance(values, list):
                lineage.extend(str(item) for item in values if item)
        for field in ("baseline_finding_id", "current_finding_id"):
            if finding.get(field):
                lineage.append(str(finding[field]))
        row["derived_from"] = ";".join(dict.fromkeys(lineage))
    return rows


def _release_state(context):
    return (
        publication_release.STATE_APPROVED
        if getattr(context, "release", None)
        else publication_release.STATE_GENERATED
    )


def _repository_url(context):
    release = getattr(context, "release", None) or {}
    return release.get("source_repository") or publication_release.SOURCE_REPOSITORY_URL


def _release_footer_note(context):
    """Footer of every page: publisher and contact of an approved edition, its
    independence from the municipality and the framework credit (issue #50)."""
    release = getattr(context, "release", None)
    framework = (
        "Vytvořeno nástrojem "
        + publication_release.link(_repository_url(context), publication_release.FRAMEWORK_NAME)
        + " (otevřený zdrojový kód)."
    )
    if not release:
        return framework
    contact = release["correction_contact"]
    publisher = (
        publication_release.link(release["publisher_url"], release["publisher"])
        if release.get("publisher_url")
        else html.escape(release["publisher"])
    )
    parts = [
        f"Vydává {publisher}. Opravy a připomínky: "
        + publication_release.link(
            publication_release.contact_href(contact), publication_release.contact_label(contact)
        )
        + "."
    ]
    if not release.get("publisher_is_municipality"):
        parts.append(publication_release.independence_note(context.town))
    parts.append(framework)
    return " ".join(parts)


def _release_scope_note(context):
    release = getattr(context, "release", None)
    return (
        f"Vydání schválil(a) {html.escape(release['approved_by'])} dne "
        f"{publication_release.cz_date(release['approved_on'])}; odpovědný vydavatel: "
        f"{html.escape(release['publisher'])}. Schválení se týká znění a rozsahu vydání. "
        "Podmíněné scénáře tím nepřestávají být podmíněné a omezení uvedená na webu platí dál."
        + (
            ""
            if release.get("publisher_is_municipality")
            else " Nejde o oficiální dokument ani stanovisko obce."
        )
    )


def _release_attribution_note(context):
    release = getattr(context, "release", None)
    return (
        f"Vydání schválil(a) {release['approved_by']} dne {release['approved_on']}; "
        f"odpovědný vydavatel: {release['publisher']}; opravy a připomínky: "
        f"{publication_release.contact_label(release['correction_contact'])}; "
        f"zdrojový kód: {_repository_url(context)}."
    )


def _ai_disclosure_html(context):
    """Plain-language account of AI work, deterministic calculation and verification."""
    release = getattr(context, "release", None)
    repository = publication_release.link(_repository_url(context), "veřejném repozitáři")
    parts = [
        "<p><strong>Jak se používá AI.</strong> Analytický a publikační program vznikl "
        "s využitím umělé inteligence (AI). Vlastník publikace rozhoduje o vydání. "
        "Případnou samostatnou interpretaci najdete označenou na webu.</p>",
        "<p><strong>Co je výpočet.</strong> Číselné výsledky počítá deterministický program z "
        "ověřených analytických běhů. Vhodnost zdrojů, definic a předpokladů vyžaduje "
        "samostatné posouzení.</p>",
        "<p><strong>Jak byly výsledky kontrolovány.</strong></p>"
        "<ul>"
        "<li>Registr tvrzení uvádí vazby na důkazy a zdrojové soubory. Při nesouladu "
        "ověřovaných hodnot se sestavení zastaví.</li>"
        "<li>U hodnot s omezeným pokrytím web uvádí dostupnost a omezení. Roční "
        "scénáře končí na zvoleném horizontu.</li>"
        "</ul>",
    ]
    statement = (release or {}).get("human_check_statement")
    if statement:
        parts.append(
            "<p><strong>Co zkontroloval člověk.</strong> " + html.escape(statement) + "</p>"
        )
    parts.append(
        "<p><strong>Co si můžete ověřit sami.</strong> "
        '<a href="claim-register.csv">Registr tvrzení</a> propojuje zveřejněné hodnoty '
        's podklady. Použité zdroje jsou v <a href="data/sources-public.json">'
        "seznamu zdrojů</a> a data ke stažení u jednotlivých tabulek. Zdrojový kód je "
        f"v {repository}; se stejnými vstupy dává stejné výsledky.</p>"
    )
    parts.append(
        "<p><strong>Úsudek AI.</strong> Případná samostatná interpretace AI není "
        "deterministický výpočet a opakovaným spuštěním ji nelze přesně zopakovat. Web "
        "neobsahuje strategická doporučení, hodnocení investiční proveditelnosti ani kauzální "
        "závěry nad rámec ověřených analytických výstupů.</p>"
    )
    if release:
        contact = release["correction_contact"]
        parts.append(
            f"<p><strong>Vydání.</strong> Odpovědný vydavatel: {html.escape(release['publisher'])}. "
            "Opravy a připomínky: "
            + publication_release.link(
                publication_release.contact_href(contact),
                publication_release.contact_label(contact),
            )
            + f". Vydání schválil(a) {html.escape(release['approved_by'])} dne "
            f"{publication_release.cz_date(release['approved_on'])}.</p>"
        )
    else:
        parts.append(
            "<p><strong>Stav.</strong> Tento kandidát zatím nebyl schválen vlastníkem k "
            "vydání; odpovědný vydavatel a kontakt pro opravy se doplní při schválení.</p>"
        )
    return "".join(parts)


def _attribution_markdown(context, inventory):
    lines = [
        f"# Atribuce a podmínky užití – {context.town} v datech",
        "",
        "Tento soubor shrnuje zdroje, licence a podmínky užití komponent "
        "publikace. Úplný inventář je v `distribution-inventory.json`.",
        "",
        "## Software a metodika",
        "",
        "- Municipal Development Framework: software AGPL-3.0-only; původní metodika a "
        "dokumentace CC BY-SA 4.0; příslušné texty jsou v adresáři `LICENSES/`.",
        "- JavaScript a CSS jsou součástí `software-source/` a `assets/`; žádné externí "
        "knihovny ani síťové služby nejsou načítány.",
        "",
        "## Data, odvozené výstupy a mapové vrstvy",
        "",
    ]
    grouped = defaultdict(set)
    for entry in inventory.get("components", []):
        rights = entry.get("attribution") or entry.get("rights_summary") or ""
        if rights:
            grouped[rights].add(entry.get("component_id") or entry.get("category") or "component")
    for attribution, components in sorted(grouped.items()):
        lines.append(f"- **{attribution}** – " + ", ".join(sorted(components)))
    lines.extend(
        [
            "",
            "## Vyloučené komponenty",
            "",
        ]
    )
    for item in inventory.get("excluded", []):
        lines.append(
            f"- `{item.get('component')}` – {item.get('reason')} "
            f"(stav práv: {item.get('rights_status')})"
        )
    lines.extend(
        [
            "",
            *(
                ["## Schválení vydání", "", _release_attribution_note(context), ""]
                if context.release else []
            ),
        ]
    )
    return "\n".join(lines)


def _build_distribution_inventory(context, out: Path, base_files: dict):
    """Build a component-level distribution inventory for all distributed files."""
    paths = sorted(base_files)
    approved = bool(context.release)
    default_rights_status = (
        "cleared_owner_approved_release" if approved else "eligible_for_distribution"
    )
    components = []
    assigned = set()

    def add_component(component_id, category, member_paths, **meta):
        members = sorted(p for p in member_paths if p in base_files and p not in assigned)
        if not members:
            return
        assigned.update(members)
        components.append(
            {
                "component_id": component_id,
                "category": category,
                "paths": members,
                "rights_status": meta.get("rights_status", default_rights_status),
                "rights_decision": meta.get(
                    "rights_decision", "verified_public_or_derived_extract_with_attribution"
                ),
                "license": meta.get("license", ""),
                "attribution": meta.get("attribution", ""),
                "source_reference": meta.get("source_reference", ""),
                "transformation": meta.get("transformation", ""),
                "note": meta.get("note", ""),
            }
        )

    page_paths = [p for p in paths if p.endswith(".html")]
    add_component(
        "pages-czech-static",
        "document",
        page_paths,
        rights_decision="original_generated_documentation_project_license",
        license="CC-BY-SA-4.0 (project documentation), AGPL-3.0-only (software)",
        attribution="Municipal Development Framework; obecní data podle uvedených zdrojů",
        transformation="generated from verified analytical outputs with gated values",
    )
    software_paths = [
        p
        for p in paths
        if p
        in {
            "assets/lvd.js",
            "assets/age-composition.js",
            "assets/fiscal-sensitivity.js",
            "assets/functional-expenditure.js",
            "assets/housing-profiles.js",
            "assets/capacity-areas.js",
            "styles.css",
            "software-source/lvd.js",
            "software-source/age-composition.js",
            "software-source/fiscal-sensitivity.js",
            "software-source/functional-expenditure.js",
            "software-source/housing-profiles.js",
            "software-source/capacity-areas.js",
            "software-source/styles.css",
            "software-source/README.md",
            "LICENSES/AGPL-3.0-only.txt",
            "LICENSES/CC-BY-SA-4.0.txt",
            "THIRD-PARTY-NOTICES.md",
        }
    ]
    add_component(
        "publication-software-assets",
        "software_asset",
        software_paths,
        rights_decision="agpl_software_with_corresponding_source_and_notices",
        license="AGPL-3.0-only; documentation CC BY-SA 4.0; third-party notices included",
        attribution="Municipal Development Framework; licence notices in LICENSES/ and THIRD-PARTY-NOTICES.md",
        transformation="editable JavaScript/CSS source is included in software-source/",
    )
    chart_data_paths = [
        p for p in paths if p.startswith("assets/data/") and not p.startswith("assets/data/geoMap")
    ]
    add_component(
        "chart-data-extracts",
        "derived_extract",
        chart_data_paths,
        license="project documentation CC BY-SA 4.0; underlying municipal data per source attribution",
        attribution="Odvozené datové řady z ověřených analytických běhů; zdroje v ATTRIBUTION.md a zdroji",
        transformation="gated public series; no unavailable/rejected values as zero; no raw source archive",
    )
    geospatial_paths = [p for p in paths if p.startswith("assets/data/geoMap")]
    add_component(
        "geospatial-presentation-extracts",
        "geospatial_layer",
        geospatial_paths,
        rights_decision="derived_presentation_extract_of_verified_public_sources_with_attribution",
        license="podle zdrojů vrstev: CC BY 4.0 / veřejné úřední dokumenty; uvedení zdroje povinné",
        attribution="ČÚZK (RÚIAN/VFR/katastr), VÚV TGM, AOPK ČR, místní úřední plánovací dokumenty podle zdrojů vrstev",
        transformation="presentation-only deterministic Douglas-Peucker simplification; analytical EPSG:5514 geometry not distributed and not recalculated",
        note="Raw upstream GeoJSON/Parquet files are not distributed; only simplified local presentation paths and safe descriptive properties.",
    )
    migration = demography_migration_data(context)
    migration_present = (
        migration.get("status") == "present" and bool(migration.get("coverage"))
    )
    if migration_present:
        add_component(
            "demography-migration-extracts",
            "derived_extract",
            ["data/domestic-migration.csv", "data/domestic-migration-coverage.csv"],
            rights_status=(
                "cleared_owner_approved_release"
                if approved
                else "source_terms_verification_pending_owner_release"
            ),
            rights_decision=(
                "derived_factual_extract_from_csu_public_api_with_attribution"
            ),
            license="ČSÚ Mobilita public API data – source terms apply; attribution required",
            attribution="Český statistický úřad – API Mobilita (DojizdkovyProud, "
            "matice migrace, ukazatel POCET)",
            source_reference="upstream:demography:sources.json; claim-register.csv",
            transformation="validated annual origin–destination rows and coverage statuses "
            "clipped to the publication observation scope; missing rows not zero-filled; "
            "raw API responses and caches not distributed",
            note="Both domestic_migration.csv and domestic_migration_coverage.csv are "
            "required together; the extracts mirror the verified upstream demography run.",
        )
    if "data/vekove-slozeni.csv" in base_files:
        add_component(
            "demography-age-composition-extracts",
            "derived_extract",
            ["data/vekove-slozeni.csv"],
            rights_decision="derived_conditional_scenario_extract_from_validated_demography_outputs",
            license="project documentation CC BY-SA 4.0; underlying municipal data per source attribution",
            attribution="Municipal Development Framework; podmíněné kohortní scénáře z ověřeného demografického běhu",
            source_reference="upstream:demography:projection_groups.csv; claim-register.csv; evidence-public.json",
            transformation="validated, horizon-clipped age group values from composition findings; "
            "sex=all used once; unavailable values blank, never zero-filled; overlapping groups not summed",
            note="CSV contains all available groups, scenarios and in-scope years; the page interactive selection is derived from the same findings.",
        )
    if "data/fiskalni-citlivosti.csv" in base_files:
        add_component(
            "fiscal-sensitivity-extracts",
            "derived_extract",
            ["data/fiskalni-citlivosti.csv"],
            rights_decision="derived_conditional_sensitivity_extract_from_validated_fiscal_outputs",
            license="project documentation CC BY-SA 4.0; underlying municipal data per source attribution",
            attribution="Municipal Development Framework; podmíněné fiskální citlivosti z ověřeného fiskálního běhu",
            source_reference="upstream:fiscal:sensitivity.csv; upstream:fiscal:effects_summary.csv; claim-register.csv; evidence-public.json",
            transformation="admitted sensitivity findings at the effective composition horizon; "
            "shorter horizons aggregated from verified annual sensitivity rows with full lineage; "
            "unavailable values blank, never zero-filled",
            note="CSV contains all admitted sensitivity variants for all available scenarios at the effective horizon.",
        )
    attribution_paths = [p for p in paths if p in {"ATTRIBUTION.md"}]
    add_component(
        "attribution-and-notices",
        "licence_notice",
        attribution_paths,
        license="project documentation CC BY-SA 4.0",
        attribution="Municipal Development Framework; source attributions summarized",
    )
    evidence_paths = [
        p
        for p in paths
        if p
        in {
            "evidence-public.json",
            "claim-register.csv",
            "finding-register.csv",
            "data/integrated-indicators.csv",
            "data/scenario-linkage.csv",
            SCENARIO_SERIES_EXPORT,
            "data/capacity-scenarios.csv",
            "data/capacity-comparison.csv",
            "data/peer-migration-comparison.csv",
            "data/sources-public.json",
            "publication-validation.json",
        }
    ]
    add_component(
        "evidence-and-registers",
        "derived_extract",
        evidence_paths,
        license="project documentation CC BY-SA 4.0; source data attribution as listed",
        attribution="Konsolidované ověřené důkazy a odvozené registry; zdroje v data/sources-public.json",
        transformation="usable findings only; rejected/unavailable values excluded; claim and finding registers retained",
    )
    if "interpretation.md" in paths:
        add_component(
            "optional-ai-interpretation",
            "interpretation",
            ["interpretation.md"],
            rights_status=(
                "requester_supplied_owner_approved_release" if approved
                else "requester_supplied"
            ),
            rights_decision=(
                "requester_supplied_separate_interpretation_approved_by_owner" if approved
                else "requester_supplied_separate_interpretation_pending_owner_approval"
            ),
            license="samostatně dodaný text; podmínky dodavatele",
            attribution="Samostatná interpretace s využitím AI; nástroje: "
            + ", ".join(context.ai_tools),
            transformation="copied verbatim; rendered safely in methodology page",
            note=(
                "Separate interpretation approved by the owner for this edition." if approved
                else "Not a deterministic analytical output and not approved for public release."
            ),
        )
    inventory_paths = [p for p in paths if p == "distribution-inventory.json"]
    add_component(
        "distribution-inventory",
        "distribution_metadata",
        inventory_paths,
        license="project documentation CC BY-SA 4.0",
        attribution="Municipal Development Framework",
        transformation="component-level rights and file inventory",
    )
    remaining = [p for p in paths if p not in assigned]
    if remaining:
        add_component(
            "other-public-files",
            "derived_extract",
            remaining,
            license="project documentation CC BY-SA 4.0; source terms",
            attribution="Municipal Development Framework",
        )
    excluded = [
        {
            "component": "raw_national_source_archives_and_caches",
            "reason": "not distributed; raw national archives and source caches remain in analytical source store",
            "rights_status": "excluded_by_scope",
        },
        {
            "component": "raw_upstream_geojson_and_parquet_layers",
            "reason": "not distributed; only deterministic simplified presentation extracts and safe descriptive properties are published",
            "rights_status": "excluded_raw_source_not_redistributed",
        },
        {
            "component": "raw_upstream_domain_csv_outputs",
            "reason": "not distributed verbatim; only gated public extracts, indicators, evidence subset and claim/finding registers are published",
            "rights_status": "excluded_raw_source_not_redistributed",
        },
        {
            "component": "other_municipalities_raw_records",
            "reason": "not distributed; publication is scoped to the selected municipality only",
            "rights_status": "excluded_by_scope",
        },
        {
            "component": "private_execution_metadata_and_filesystem_paths",
            "reason": "not distributed; execution metadata and local paths remain outside the website",
            "rights_status": "excluded_private_metadata",
        },
        {
            "component": "private_review_records_and_internal_diagnostics",
            "reason": "not distributed; the website contains reader-facing verification and summarized diagnostics",
            "rights_status": "excluded_private_review",
        },
        {
            "component": "personal_or_ownership_information",
            "reason": "not distributed; no personal ownership records are included in the publication scope",
            "rights_status": "excluded_personal_data",
        },
        {
            "component": "restricted_or_unavailable_spatial_sources",
            "reason": "forest_protection_zone and infrastructure_national are unavailable/restricted in the verified run and are not represented as zero",
            "rights_status": "excluded_unresolved_or_unavailable_source",
        },
    ]
    files_inventory = {
        rel: {"sha256": sha256(out / rel), "bytes": (out / rel).stat().st_size} for rel in paths
    }
    components.append(
        {
            "component_id": "generated-figures-and-tables",
            "category": "figure",
            "paths": [],
            "contained_in": page_paths,
            "rights_status": default_rights_status,
            "rights_decision": "original_generated_visualisation_from_validated_outputs",
            "license": "CC-BY-SA-4.0 (project documentation); AGPL-3.0-only (rendering software)",
            "attribution": "Municipal Development Framework; zdroje podle vrstev a tabulek",
            "source_reference": "claim-register.csv",
            "transformation": "deterministic inline SVG and HTML tables from gated analytical values; numerical table alternatives included",
            "note": "Figures and tables are embedded in the Czech HTML pages; no external chart service is used.",
        }
    )
    demography_page = f"{DOMAIN_PAGES['demography'][0]}.html"
    if migration_present and demography_page in page_paths:
        components.append(
            {
                "component_id": "generated-demography-migration-chart",
                "category": "figure",
                "paths": [],
                "contained_in": [demography_page],
                "rights_status": (
                    "cleared_owner_approved_release"
                    if approved
                    else "source_terms_verification_pending_owner_release"
                ),
                "rights_decision": "generated_html_chart_from_validated_outputs_with_claims",
                "license": "CC-BY-SA-4.0 (project documentation); source data terms apply",
                "attribution": "Municipal Development Framework; "
                "ČSÚ – API Mobilita for migration chart data",
                "source_reference": "claim-register.csv; "
                "upstream:demography:domestic_migration.csv; "
                "upstream:demography:domestic_migration_coverage.csv",
                "transformation": "deterministic static HTML/CSS grouped horizontal bars "
                "from the same verified upstream rows as the tables; no JavaScript or "
                "external requests; exact values shown as text; direction labels and "
                "patterns distinguish arrivals and departures without relying on colour",
                "note": "Chart appears only on the demography page; missing comparable "
                "data leaves a short explanation with the tables available.",
            }
        )
    if "data/vekove-slozeni.csv" in base_files and demography_page in page_paths:
        components.append(
            {
                "component_id": "generated-demography-age-composition-chart",
                "category": "figure",
                "paths": [],
                "contained_in": [demography_page],
                "rights_status": default_rights_status,
                "rights_decision": "generated_html_chart_from_validated_outputs_with_claims",
                "license": "CC-BY-SA-4.0 (project documentation); AGPL-3.0-only (rendering software)",
                "attribution": "Municipal Development Framework; podmíněné demografické scénáře",
                "source_reference": "claim-register.csv; data/vekove-slozeni.csv; evidence-public.json",
                "transformation": "deterministic inline SVG line chart with exact HTML table alternative, "
                "progressive selection of available groups/scenarios/years and overlap warning; values from gated findings",
                "note": "The section shows overlapping groups separately and never implies an additive total; static default chart and full tables remain available without JavaScript.",
            }
        )
    fiscal_page = f"{DOMAIN_PAGES['fiscal'][0]}.html"
    if "data/fiskalni-citlivosti.csv" in base_files and fiscal_page in page_paths:
        components.append(
            {
                "component_id": "generated-fiscal-sensitivity-chart",
                "category": "figure",
                "paths": [],
                "contained_in": [fiscal_page],
                "rights_status": default_rights_status,
                "rights_decision": "generated_html_chart_from_validated_outputs_with_claims",
                "license": "CC-BY-SA-4.0 (project documentation); AGPL-3.0-only (rendering software)",
                "attribution": "Municipal Development Framework; podmíněný model sdílených daňových příjmů",
                "source_reference": "claim-register.csv; data/fiskalni-citlivosti.csv; evidence-public.json",
                "transformation": "deterministic static HTML/CSS diverging bar chart with grouped comparison bases, exact HTML table alternative and progressive scenario/variant selection; values from gated findings",
                "note": "The section separates sensitivity effects from the demographic effect versus constant population and never sums variants or different comparison bases.",
            }
        )
    return {
        "version": "1.0.0",
        "inventory_version": "1.0.0",
        "contract_version": PUBLICATION_CONTRACT_VERSION,
        "composition_contract_version": COMPOSITION_CONTRACT_VERSION,
        "municipality": context.municipality,
        "status": _release_state(context),
        "publisher_authorized": approved,
        "inventory_scope": "all distributed files except manifest.json and distribution-inventory.json itself",
        "rights_method": "component-level public-sector information rights assessment; statutory open licences retained with attribution; raw sources excluded",
        "components": components,
        "excluded": excluded,
        "unresolved_components": [],
        "license_obligations": [
            "AGPL-3.0-only: provide corresponding editable JavaScript/CSS source (included in software-source/) and licence text",
            "CC BY-SA 4.0 for project documentation: retain attribution, share alike for adapted documentation",
            "CC BY 4.0 / source-specific terms for spatial and statistical data: retain provider attribution and source links",
            "Official municipal planning documents: derived presentation extracts with source attribution; owner confirms external release wording",
            "Optional separately supplied AI interpretation: clearly labelled, separate from "
            "deterministic analysis, " + (
                "approved by the owner as part of this edition" if approved
                else "pending human approval"
            ),
        ],
        "geospatial_distribution": {
            "authoritative_crs": "EPSG:5514 (preserved in authoritative upstream runs, not redistributed raw)",
            "web_crs": "EPSG:4326 / OGC:CRS84 (verified web GeoJSON inputs)",
            "presentation_only_simplification": "Douglas-Peucker in display coordinates; tolerance 0.6 SVG units",
            "geometry_areas_not_recomputed": True,
        },
        "files": files_inventory,
    }


# ---------------------------------------------------------------------- verification


class _LinkCollector(__import__("html.parser").parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self.ids = set()
        self.scripts = []
        self.external_runtime = []
        self.inline_handlers = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if "id" in values and values["id"]:
            self.ids.add(values["id"])
        for key, value in attrs:
            if key in {"href", "src"} and value is not None:
                self.links.append((tag, key, value))
            if key.lower().startswith("on"):
                self.inline_handlers.append((tag, key))
        if tag == "script":
            src = values.get("src")
            if src is None:
                self.scripts.append(("inline", ""))
            else:
                self.scripts.append(("src", src))
                if re.match(r"^(https?:)?//", str(src)):
                    self.external_runtime.append(src)
        if tag == "link" and values.get("rel") == "stylesheet":
            href = values.get("href") or ""
            if re.match(r"^(https?:)?//", str(href)):
                self.external_runtime.append(href)


def _html_link_problems(site: Path, allowed_external=frozenset()) -> list[str]:
    """Local links and offline assets; only the declared analytics scripts may be external."""
    problems = []
    pages = {}
    collectors = {}
    for path in sorted(site.rglob("*.html")):
        rel = path.relative_to(site).as_posix()
        collector = _LinkCollector()
        try:
            collector.feed(path.read_text(encoding="utf-8"))
        except Exception as error:
            problems.append(f"{rel}: cannot parse HTML: {error}")
            continue
        pages[rel] = path
        collectors[rel] = collector
        external = [src for src in collector.external_runtime if src not in allowed_external]
        if external:
            problems.append(f"{rel}: external runtime asset {external}")
        if collector.inline_handlers:
            problems.append(f"{rel}: inline event handlers {collector.inline_handlers[:3]}")
    for rel, collector in collectors.items():
        base_dir = (site / rel).parent
        for tag, key, target in collector.links:
            target = str(target).strip()
            if not target:
                problems.append(f"{rel}: empty {key}")
                continue
            if target.lower().startswith(("javascript:", "data:text/html", "vbscript:")):
                problems.append(f"{rel}: active URL scheme {target[:30]}")
                continue
            if target.startswith(("http://", "https://", "mailto:", "tel:")):
                continue
            if target.startswith("#"):
                anchor = target[1:]
                if anchor and anchor not in collector.ids:
                    problems.append(f"{rel}: broken same-page anchor {target}")
                continue
            file_part, _, anchor = target.partition("#")
            file_part = file_part.partition("?")[0]
            target_path = (base_dir / file_part).resolve()
            try:
                target_path.relative_to(site.resolve())
            except ValueError:
                problems.append(f"{rel}: link escapes site {target}")
                continue
            if not target_path.is_file():
                problems.append(f"{rel}: broken link {target}")
                continue
            if anchor and target_path.suffix == ".html":
                target_rel = target_path.relative_to(site.resolve()).as_posix()
                style = collectors.get(target_rel)
                if style is not None and anchor not in style.ids:
                    problems.append(f"{rel}: broken anchor {target}")
    return sorted(set(problems))


def _forbidden_path_problems(site: Path, forbidden: list[str]) -> list[str]:
    problems = []
    pattern = re.compile(r"(?:/Users/|/home/|[A-Za-z]:\\\\Users\\\\|/private/var/)")
    for path in sorted(site.rglob("*")):
        if not path.is_file() or path.name == "manifest.json":
            continue
        rel = path.relative_to(site).as_posix()
        if path.suffix.lower() in {".parquet", ".png", ".jpg", ".jpeg", ".gif", ".zip"}:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for item in forbidden:
            if item and item in text:
                problems.append(f"{rel}: contains private invocation path")
        if pattern.search(text):
            problems.append(f"{rel}: contains absolute filesystem path pattern")
        if "execution.json" in text:
            problems.append(f"{rel}: mentions private execution metadata filename")
    return sorted(set(problems))


def _map_data_problems(site: Path, context: PublicationContext) -> list[str]:
    problems = []
    json_path = site / "assets" / "data" / "geoMap.json"
    js_path = site / "assets" / "data" / "geoMap.js"
    if not json_path.is_file():
        if (context.map_data or {}).get("available"):
            problems.append("map data JSON missing although map layers are available")
        return problems
    try:
        data = json.loads(json_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        return [f"invalid map JSON: {error}"]
    if not js_path.is_file() or "LVD.data" not in js_path.read_text(encoding="utf-8"):
        problems.append("map JavaScript data wrapper missing")
    layers = data.get("layers") or []
    if not layers and data.get("available"):
        problems.append("map data contains no layers")
    planning_dates = (
        (context.geospatial_artifacts.get("spatial-planning") or {}).get(
            "source_reference_dates"
        )
        or {}
    )
    planning_as_of = str(planning_dates.get("planning_as_of") or "")
    layer_ids = {layer.get("id") for layer in layers}
    if "constraint_layers" in layer_ids:
        problems.append("monolithic constraint_layers layer was not split into display layers")
    if "residential_areas" in layer_ids:
        problems.append(
            "unfiltered residential_areas layer must be replaced by eligibility-filtered housing layers"
        )
    layer_features = {
        layer.get("id"): {str(feature.get("id")) for feature in layer.get("features") or []}
        for layer in layers
    }
    for layer in layers:
        if not layer.get("features"):
            problems.append(f"map layer {layer.get('id')} has no features")
        for key in ("description", "validity_note", "coverage_note"):
            if not str(layer.get(key) or "").strip():
                problems.append(
                    f"map layer {layer.get('id')} lacks explanatory {key}"
                )
        is_constraint = layer.get("parent_layer") == "constraint_layers"
        if is_constraint:
            if not layer.get("style"):
                problems.append(f"constraint map layer {layer.get('id')} lacks style")
            if planning_as_of and planning_as_of in str(layer.get("validity_note") or ""):
                problems.append(
                    f"constraint map layer {layer.get('id')} uses planning_as_of as layer validity date"
                )
            if planning_as_of and str(layer.get("snapshot_or_as_of") or "") == planning_as_of:
                problems.append(
                    f"constraint map layer {layer.get('id')} exposes planning_as_of as layer snapshot"
                )
            statuses = sorted(
                {
                    str((feature.get("properties") or {}).get("source_date_status") or "")
                    for feature in layer.get("features") or []
                }
            )
            if "service_metadata_undated" in statuses and "nemá v ověřených datech uvedeno datum platnosti" not in str(
                layer.get("validity_note") or ""
            ):
                problems.append(
                    f"undated constraint layer {layer.get('id')} does not state that its source is undated"
                )
            class_styles = layer.get("class_styles") or {}
            if "I" in class_styles and "II" in class_styles:
                first = class_styles["I"]
                second = class_styles["II"]
                if (
                    first.get("pattern") == second.get("pattern")
                    and first.get("stroke_dasharray") == second.get("stroke_dasharray")
                    and first.get("stroke_width") == second.get("stroke_width")
                ):
                    problems.append(
                        f"soil map layer {layer.get('id')} does not distinguish classes I and II without colour"
                    )
        if layer.get("id") in {"residential_permitted", "residential_conditional"}:
            expected_eligible = (
                "yes" if layer.get("id") == "residential_permitted" else "conditional"
            )
            if layer.get("class_styles") and not layer.get("class_property"):
                problems.append(
                    f"housing layer {layer.get('id')} lacks class_property metadata"
                )
            for feature in layer.get("features") or []:
                props = feature.get("properties") or {}
                eligible = str(props.get("residential_eligible") or "").strip().lower()
                status_value = str(props.get("status") or "").strip()
                if eligible != expected_eligible:
                    problems.append(
                        f"housing layer {layer.get('id')} contains residential_eligible={eligible!r}"
                    )
                if status_value not in RESIDENTIAL_ACCEPTED_STATUSES:
                    problems.append(
                        f"housing layer {layer.get('id')} contains unusable feature status {status_value!r}"
                    )
                if str(props.get("area_name") or "").strip().lower().startswith(
                    ("plochy zemědělské", "plochy lesní")
                ):
                    problems.append(
                        f"housing layer {layer.get('id')} contains non-residential agricultural/forest area"
                    )
            class_styles = layer.get("class_styles") or {}
            if layer.get("id") == "residential_permitted" and len(class_styles) > 1:
                signatures = {
                    (
                        style.get("pattern"),
                        style.get("stroke_dasharray"),
                        style.get("stroke_width"),
                    )
                    for style in class_styles.values()
                }
                if len(signatures) < len(class_styles):
                    problems.append(
                        "residential_permitted classes are not distinct without colour"
                    )
        for feature in layer.get("features") or []:
            if "path" in feature:
                d = str(feature.get("path") or "")
                if not d or "nan" in d.lower() or "inf" in d.lower():
                    problems.append(f"invalid path in map layer {layer.get('id')}")
                    break
            elif "point" in feature:
                point = feature["point"]
                points = (
                    point
                    if isinstance(point, list) and point and isinstance(point[0], list)
                    else [point]
                )
                for xy in points:
                    if (
                        not isinstance(xy, (list, tuple))
                        or len(xy) != 2
                        or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in xy)
                    ):
                        problems.append(f"invalid point in map layer {layer.get('id')}")
                        break
            else:
                problems.append(f"map feature without geometry in {layer.get('id')}")
            properties = feature.get("properties") or {}
            if any(
                key in properties
                for key in (
                    "source_properties_json",
                    "central_potential_additional_dwellings",
                    "gross_area_m2",
                )
            ):
                problems.append(
                    f"unsafe analytical property leaked into map layer {layer.get('id')}"
                )
                break
            soil_class = properties.get("soil_protection_class")
            bpej_code = properties.get("bpej_code")
            if soil_class is not None:
                if layer.get("id") != "constraint_soil_protection":
                    problems.append(
                        f"soil protection class leaked into non-soil map layer {layer.get('id')}"
                    )
                    break
                if soil_class not in set(SOIL_PROTECTION_CLASSES) | {"neuvedena"}:
                    problems.append(
                        f"invalid soil protection class in map layer {layer.get('id')}"
                    )
                    break
            if bpej_code is not None:
                if layer.get("id") != "constraint_soil_protection":
                    problems.append(
                        f"BPEJ code leaked into non-soil map layer {layer.get('id')}"
                    )
                    break
                if not re.fullmatch(r"\d{5}", str(bpej_code)):
                    problems.append(
                        f"invalid BPEJ code in map layer {layer.get('id')}"
                    )
                    break
    catalog = data.get("constraint_catalog") or {}
    for entry in catalog.get("entries") or []:
        if entry.get("offered_as_layer"):
            layer_id = entry.get("layer_id")
            if layer_id not in layer_ids:
                problems.append(
                    f"constraint catalog offers missing map layer {layer_id}"
                )
        elif entry.get("category") in {"flood", "soil"} and entry.get("layer_id") in layer_ids:
            problems.append(
                "constraint catalog marks a rendered flood/soil layer as unavailable"
            )
    allowed_search_types = {
        "Obec",
        "Katastrální území",
        "Sídelní jednotka (ZSJ)",
        "Plocha územního plánu",
    }
    for entry in data.get("search_index") or []:
        layer_id = entry.get("layer_id")
        type_label = str(entry.get("type") or "")
        if layer_id not in layer_ids:
            problems.append(f"search index references missing map layer {layer_id}")
            continue
        if type_label not in allowed_search_types:
            problems.append(f"search index exposes unsupported result type {type_label!r}")
        if layer_id in {"parcels", "building_points"}:
            problems.append("search index includes parcel or building index without verified support")
        if str(entry.get("feature_id")) not in layer_features.get(layer_id, set()):
            problems.append(f"search index references missing feature in layer {layer_id}")
        if not type_label or not str(entry.get("label") or "").strip():
            problems.append("search index entry lacks result type or label")
    ui = data.get("ui") or {}
    search_config = ui.get("search") or {}
    if search_config.get("address_search_available") or search_config.get("parcel_search_available"):
        problems.append("address/parcel search advertised without a verified index")
    if not search_config.get("available_types") and (data.get("search_index") or []):
        problems.append("search index exists but available search types are not declared")
    if (context.highlights.get("spatial-planning") or {}).get("effective_plan_area_count") in (
        None,
        0,
    ):
        if any(
            layer.get("domain") == "spatial-planning"
            and layer.get("id") != "combined_constraints"
            and layer.get("parent_layer") != "constraint_layers"
            for layer in layers
        ):
            problems.append(
                "planning area map layer exists despite unavailable effective plan geometry"
            )
    central = (context.highlights.get("spatial-capacity") or {}).get("central") or {}
    if (
        central.get("capacity_status") in (None, "")
        and central.get("gross_new_stock_capacity_dwellings") is None
    ):
        if any(layer.get("domain") == "spatial-capacity" for layer in layers):
            problems.append("capacity map layer exists despite unavailable capacity")
    return sorted(set(problems))


def _claim_problems(context: PublicationContext, site: Path) -> list[str]:
    problems = []
    available_pages = {path.stem for path in site.glob("*.html")}
    for claim in context.claims():
        if claim.get("page") not in available_pages:
            problems.append(
                f"claim {claim.get('claim_id')} points to missing page {claim.get('page')}"
            )
        for finding_id in filter(None, str(claim.get("evidence_ids") or "").split(";")):
            finding = context.all_findings.get(finding_id)
            if finding is None:
                problems.append(
                    f"claim {claim.get('claim_id')} references unknown evidence {finding_id}"
                )
                continue
            if not (
                finding.get("usable") is True
                and finding.get("consumption_status") not in {"rejected", "unavailable"}
            ):
                problems.append(
                    f"claim {claim.get('claim_id')} references unusable evidence {finding_id}"
                )
            value = claim.get("value")
            kind = claim.get("kind")
            if (
                kind not in {
                    "census_aggregate",
                    "census_share",
                    "spatial_aggregate",
                    "services_aggregate",
                    "commuting_aggregate",
                    "spatial_share",
                    "derived_scenario_linkage",
                    "manifest_highlight",
                    "migration_aggregate",
                    "migration_coverage",
                    "migration_dataset",
                }
                and isinstance(value, (int, float))
                and isinstance(finding.get("value"), (int, float))
            ):
                if not math.isclose(
                    float(value), float(finding["value"]), rel_tol=1e-9, abs_tol=1e-6
                ):
                    problems.append(
                        f"claim {claim.get('claim_id')} numerical value differs from {finding_id}"
                    )
        if claim.get("kind") in {
            "census_aggregate",
            "spatial_aggregate",
            "services_aggregate",
            "commuting_aggregate",
        }:
            values = [
                (context.all_findings.get(item) or {}).get("value")
                for item in str(claim.get("evidence_ids") or "").split(";")
                if item
            ]
            if not values or not all(
                isinstance(value, (int, float)) and not isinstance(value, bool) for value in values
            ) or not math.isclose(float(sum(values)), float(claim.get("value") or 0), abs_tol=1e-6):
                problems.append(
                    f"claim {claim.get('claim_id')} {claim.get('kind').split('_')[0]} "
                    "aggregate differs from sum of category findings"
                )
        if claim.get("kind") == "spatial_share":
            values = [
                (context.all_findings.get(item) or {}).get("value")
                for item in str(claim.get("evidence_ids") or "").split(";")
                if item
            ]
            numeric = [
                float(value)
                for value in values
                if isinstance(value, (int, float)) and not isinstance(value, bool)
            ]
            claim_value = claim.get("value")
            if (
                len(values) != 2
                or len(numeric) != 2
                or max(numeric) <= 0
                or not isinstance(claim_value, (int, float))
                or not math.isclose(
                    100 * min(numeric) / max(numeric), float(claim_value), abs_tol=1e-3
                )
            ):
                problems.append(
                    f"claim {claim.get('claim_id')} spatial share differs from its part and "
                    "municipal findings"
                )
        if claim.get("kind") == "migration_aggregate":
            ids = [
                item
                for item in str(claim.get("evidence_ids") or "").split(";")
                if item
            ]
            values = []
            for item in ids:
                finding = context.all_findings.get(item)
                if finding is None or not finding_is_usable(finding):
                    break
                value = finding.get("value")
                if not isinstance(value, (int, float)) or isinstance(value, bool):
                    break
                values.append(value)
            else:
                claim_value = claim.get("value")
                if ids and isinstance(claim_value, (int, float)) and sum(values) != claim_value:
                    problems.append(
                        f"claim {claim.get('claim_id')} migration aggregate differs from "
                        "sum of annual findings"
                    )
        source_ref = str(claim.get("source_reference") or "")
        if not str(claim.get("evidence_ids") or "").strip() and not source_ref:
            problems.append(
                f"claim {claim.get('claim_id')} lacks evidence or documented source reference"
            )
    return sorted(set(problems))


def _evidence_public_problems(site: Path, context: PublicationContext) -> list[str]:
    problems = []
    path = site / "evidence-public.json"
    if not path.is_file():
        return ["evidence-public.json missing"]
    payload = json.loads(path.read_text(encoding="utf-8"))
    findings = payload.get("findings") or []
    ids = [item.get("id") for item in findings]
    if len(ids) != len(set(ids)):
        problems.append("evidence-public.json contains duplicate IDs")
    for finding in findings:
        if finding.get("usable") is not True or finding.get("consumption_status") in {
            "rejected",
            "unavailable",
        }:
            problems.append(
                f"unusable finding leaked into evidence-public.json: {finding.get('id')}"
            )
            break
        if finding.get("id") in context.withheld_peer_finding_ids:
            problems.append(
                f"single value of a compared municipality in evidence-public.json: "
                f"{finding.get('id')}"
            )
            break
        if finding.get("value") in ("NaN", "nan", "Infinity", "-Infinity"):
            problems.append(f"non-finite value in evidence-public.json: {finding.get('id')}")
    register_path = site / "finding-register.csv"
    if not register_path.is_file():
        problems.append("finding-register.csv missing")
    else:
        register = _read_csv(register_path)
        if len(register) != len(context.findings):
            problems.append("finding-register.csv count differs from composition findings")
        register_ids = {row.get("evidence_id") for row in register}
        if register_ids != {str(item.get("id")) for item in context.findings}:
            problems.append("finding-register.csv IDs differ from composition findings")
        excluded_rows = [row for row in register if row.get("disposition") == "excluded"]
        if any(row.get("usable") == "True" for row in excluded_rows):
            problems.append("finding-register.csv marks a usable finding as excluded")
    return sorted(set(problems))


def _age_composition_provenance_problems(context, site: Path) -> list[str]:
    problems = []
    evidence_path = site / "evidence-public.json"
    sources_path = site / "data" / "sources-public.json"
    register_path = site / "finding-register.csv"
    if not evidence_path.is_file() or not sources_path.is_file():
        return ["age composition provenance inputs are missing"]
    findings = json.loads(evidence_path.read_text(encoding="utf-8")).get("findings") or []
    public_sources = (
        json.loads(sources_path.read_text(encoding="utf-8")).get("sources") or {}
    )
    public_ids = {str(finding.get("id")) for finding in findings}
    age_findings = [
        finding
        for finding in findings
        if str(finding.get("id") or "").startswith("demography:AGE-")
    ]
    if not age_findings:
        return []
    for finding in age_findings:
        fid = str(finding.get("id"))
        source_ids = finding.get("source_ids") or []
        resolved = finding.get("resolved_source_ids") or []
        if not source_ids or not resolved:
            problems.append(f"{fid}: empty source_ids/resolved_source_ids")
        if sorted(set(source_ids)) != sorted(set(resolved)):
            problems.append(f"{fid}: source_ids differ from resolved_source_ids")
        for source_id in source_ids:
            if source_id not in public_sources:
                problems.append(f"{fid}: source_id not in sources-public.json: {source_id}")
        if (
            not finding.get("source_reference")
            or "projection_groups.csv" not in str(finding.get("source_reference"))
        ):
            problems.append(f"{fid}: missing projection_groups.csv source reference")
        rows = finding.get("source_rows") or []
        numbers = finding.get("source_row_numbers") or []
        if not rows or (
            finding.get("source_row_number") is None and not numbers
        ):
            problems.append(f"{fid}: missing source row linkage")
        lineage = []
        for field in (
            "derived_from",
            "input_finding_ids",
            "lineage_finding_ids",
            "component_finding_ids",
        ):
            values = finding.get(field)
            if isinstance(values, list):
                lineage.extend(str(value) for value in values if value)
        for field in ("baseline_finding_id", "current_finding_id"):
            if finding.get(field):
                lineage.append(str(finding[field]))
        if (
            finding.get("kind") == "conditional_age_composition_change"
            or finding.get("derived") is True
        ) and not lineage:
            problems.append(f"{fid}: missing input finding lineage")
        for ref in lineage:
            if ref not in public_ids:
                problems.append(f"{fid}: lineage finding not in public evidence: {ref}")
            elif not ref.startswith("demography:AGE-"):
                problems.append(f"{fid}: lineage finding outside age composition: {ref}")
    if register_path.is_file():
        register = {
            str(row.get("evidence_id")): row for row in _read_csv(register_path)
        }
        for finding in age_findings:
            fid = str(finding.get("id"))
            row = register.get(fid)
            if row is None:
                problems.append(f"{fid}: missing from finding-register.csv")
                continue
            register_sources = [
                item
                for item in str(row.get("source_ids") or "").split(";")
                if item
            ]
            if sorted(set(register_sources)) != sorted(
                set(finding.get("source_ids") or [])
            ):
                problems.append(f"{fid}: register source_ids differ from evidence")
            register_lineage = [
                item
                for item in str(row.get("derived_from") or "").split(";")
                if item
            ]
            evidence_lineage = []
            for field in (
                "derived_from",
                "input_finding_ids",
                "lineage_finding_ids",
                "component_finding_ids",
            ):
                values = finding.get(field)
                if isinstance(values, list):
                    evidence_lineage.extend(str(value) for value in values if value)
            for field in ("baseline_finding_id", "current_finding_id"):
                if finding.get(field):
                    evidence_lineage.append(str(finding[field]))
            if set(register_lineage) != set(evidence_lineage):
                problems.append(f"{fid}: register derived_from differs from evidence")
    else:
        problems.append("finding-register.csv missing")
    return sorted(set(problems))


def _fiscal_sensitivity_provenance_problems(context, site: Path) -> list[str]:
    problems = []
    evidence_path = site / "evidence-public.json"
    sources_path = site / "data" / "sources-public.json"
    csv_path = site / FISCAL_SENSITIVITY_CSV_PATH
    if not evidence_path.is_file() or not sources_path.is_file():
        return ["fiscal sensitivity provenance inputs are missing"]
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    public_findings = evidence.get("findings") or []
    source_payload = json.loads(sources_path.read_text(encoding="utf-8"))
    known_sources = set((source_payload.get("sources") or {}).keys()) | set(
        (source_payload.get("dependency_references") or {}).keys()
    )
    public_ids = {str(finding.get("id")) for finding in public_findings}
    by_id = {str(finding.get("id")): finding for finding in public_findings}
    horizon = _year_from_value(context.effective_horizon)
    sensitivity = [
        finding
        for finding in public_findings
        if finding.get("domain") == "fiscal"
        and finding.get("kind") == "conditional_sensitivity"
    ]
    for finding in sensitivity:
        fid = str(finding.get("id"))
        year = _year_from_value(finding.get("year"))
        if horizon is not None and year != horizon:
            problems.append(f"{fid}: year {year} differs from effective horizon {horizon}")
        if finding.get("unit") != "CZK":
            problems.append(f"{fid}: missing or unexpected unit")
        if finding.get("price_basis") != "constant_real_czk_tax_base_year":
            problems.append(f"{fid}: missing price basis")
        if finding.get("price_base_year") is None:
            problems.append(f"{fid}: missing price base year")
        if not finding.get("comparison_basis"):
            problems.append(f"{fid}: missing comparison basis")
        if not finding.get("sensitivity_group"):
            problems.append(f"{fid}: missing sensitivity group")
        source_ids = finding.get("source_ids") or []
        resolved = finding.get("resolved_source_ids") or []
        if not source_ids or not resolved:
            problems.append(f"{fid}: empty source_ids/resolved_source_ids")
        for source_id in source_ids:
            if source_id not in known_sources:
                problems.append(f"{fid}: source_id not in public source registry: {source_id}")
        if finding.get("aggregation"):
            lineage = finding.get("derived_from") or []
            if not lineage:
                problems.append(f"{fid}: derived sensitivity lacks annual lineage")
            for ref in lineage:
                if str(ref) not in public_ids:
                    problems.append(f"{fid}: annual lineage finding not public: {ref}")
            if not finding.get("aggregation_verified"):
                problems.append(f"{fid}: derived aggregation was not verified")
    problems.extend(fiscal_sensitivity_integrity_problems(public_findings))
    if csv_path.is_file():
        rows = _read_csv(csv_path)
        seen_rows = set()
        for index, row in enumerate(rows, start=2):
            fid = str(row.get("finding_id") or "")
            if not fid:
                continue
            seen_rows.add(fid)
            finding = by_id.get(fid) or context.all_findings.get(fid)
            if finding is None:
                problems.append(f"CSV row {index}: unknown finding_id {fid}")
                continue
            row_last = _year_from_value(row.get("last_year"))
            row_first = _year_from_value(row.get("first_year"))
            if horizon is not None:
                if row_last != horizon:
                    problems.append(f"CSV {fid}: last_year differs from effective horizon")
                if row_first is None or row_first > horizon:
                    problems.append(f"CSV {fid}: first_year beyond/after effective horizon")
            if row.get("unit") != "CZK":
                problems.append(f"CSV {fid}: unexpected unit")
            if str(row.get("price_base_year")) != str(finding.get("price_base_year")):
                problems.append(f"CSV {fid}: price base year differs from finding")
            if row.get("available") == "True":
                for csv_key, finding_key in (
                    ("value_czk", "value"),
                    ("value_lower_czk", "value_lower"),
                    ("value_upper_czk", "value_upper"),
                ):
                    raw = row.get(csv_key)
                    actual = _number(raw) if str(raw or "").strip() else None
                    expected = _number(finding.get(finding_key))
                    if actual is None or expected is None:
                        if actual is not expected:
                            problems.append(
                                f"CSV {fid}: {csv_key} differs from finding (missing value)"
                            )
                    elif not math.isclose(actual, expected, rel_tol=1e-9, abs_tol=1e-4):
                        problems.append(f"CSV {fid}: {csv_key} differs from finding value")
                if finding.get("value") == 0 and str(row.get("value_czk") or "").strip() == "":
                    problems.append(f"CSV {fid}: zero value was published as blank")
            elif row.get("available") == "False":
                if str(row.get("value_czk") or "").strip() != "":
                    problems.append(f"CSV {fid}: unavailable row has a numeric value")
    elif sensitivity:
        problems.append("data/fiskalni-citlivosti.csv missing despite published sensitivities")
    register_path = site / "finding-register.csv"
    if register_path.is_file() and sensitivity:
        register = {
            str(row.get("evidence_id")): row for row in _read_csv(register_path)
        }
        for finding in sensitivity:
            fid = str(finding.get("id"))
            row = register.get(fid)
            if row is None:
                problems.append(f"{fid}: missing from finding-register.csv")
                continue
            register_sources = [
                item
                for item in str(row.get("source_ids") or "").split(";")
                if item
            ]
            if sorted(set(register_sources)) != sorted(
                set(finding.get("source_ids") or [])
            ):
                problems.append(f"{fid}: register source_ids differ from evidence")
    return sorted(set(problems))


def _peer_migration_export_problems(site: Path, context: PublicationContext) -> list[str]:
    problems = []
    data = getattr(context, "peer_migration", None) or {}
    path = site / PEER_MIGRATION_EXPORT
    if not data.get("available"):
        if path.exists():
            problems.append("peer-migration-comparison.csv exists although comparison is unavailable")
        return problems
    if not path.is_file():
        return ["peer-migration-comparison.csv missing although comparison is available"]
    rows = _read_csv(path)
    expected = peer_migration_export_rows(data)
    if len(rows) != len(expected):
        return ["peer-migration-comparison.csv row count differs from shared derived layer"]
    for row, wanted in zip(rows, expected):
        if str(row.get("metric")) != str(wanted.get("metric")):
            problems.append("peer-migration-comparison.csv metric order differs from shared layer")
            break
        for field in ("focus_value", "peer_median"):
            actual_value = row.get(field)
            expected_value = wanted.get(field)
            if expected_value in ("", None):
                if actual_value not in ("", None):
                    problems.append(f"peer-migration-comparison.csv unexpected {field}")
                    break
            else:
                actual_number = _number(actual_value)
                if actual_number is None or not math.isclose(
                    actual_number, float(expected_value), rel_tol=1e-9, abs_tol=1e-5
                ):
                    problems.append(f"peer-migration-comparison.csv {field} mismatch for {wanted.get('metric')}")
                    break
        if str(row.get("included_municipalities")) != str(wanted.get("included_municipalities")):
            problems.append("peer-migration-comparison.csv cohort count mismatch")
            break
    return sorted(set(problems))


def _effective_horizon_scope_problems(site: Path, context: PublicationContext) -> list[str]:
    problems = []
    effective = _year_from_value(context.effective_horizon)
    if effective is None:
        return problems
    for path in sorted((site / "assets" / "data").glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            problems.append(f"{path.name}: unreadable data JSON: {error}")
            continue
        datasets = payload if isinstance(payload, dict) else {}
        for name, dataset in datasets.items():
            if not isinstance(dataset, dict):
                continue
            years = [_year_from_value(value) for value in (dataset.get("years") or [])]
            years = [year for year in years if year is not None]
            if years and max(years) > effective:
                problems.append(
                    f"{path.name}:{name} contains year {max(years)} beyond effective horizon {effective}"
                )
    for rel in (
        "data/scenario-linkage.csv",
        "data/integrated-indicators.csv",
        "data/capacity-comparison.csv",
        SCENARIO_SERIES_EXPORT,
        "data/domestic-migration.csv",
        "data/domestic-migration-coverage.csv",
        "data/vekove-slozeni.csv",
        "data/fiskalni-citlivosti.csv",
        FUNCTIONAL_EXPORT,
        HOUSING_PROFILE_EXPORT,
        HOUSING_SENSITIVITY_EXPORT,
    ):
        path = site / rel
        if not path.is_file():
            continue
        for row in _read_csv(path):
            for field in (
                "horizon_year",
                "year",
                "effective_horizon",
                "first_year",
                "last_year",
            ):
                year = _year_from_value(row.get(field))
                if year is not None and year > effective:
                    problems.append(
                        f"{rel}: field {field} contains year {year} beyond effective horizon {effective}"
                    )
                    break
    evidence_path = site / "evidence-public.json"
    if evidence_path.is_file():
        payload = json.loads(evidence_path.read_text(encoding="utf-8"))
        for finding in payload.get("findings") or []:
            if _finding_beyond_effective_horizon(
                effective, finding.get("domain"), finding
            ):
                problems.append(
                    f"evidence-public.json contains out-of-scope finding {finding.get('id')}"
                )
    register_path = site / "finding-register.csv"
    if register_path.is_file():
        for row in _read_csv(register_path):
            if row.get("exclusion_reason") == "beyond_effective_composition_horizon":
                if row.get("disposition") != "excluded" or row.get("usable") != "False":
                    problems.append(
                        "finding-register.csv does not exclude beyond-horizon finding "
                        f"{row.get('evidence_id')}"
                    )
    return sorted(set(problems))


def _hidden_unavailable_leak_problems(site: Path, context: PublicationContext) -> list[str]:
    problems = []
    for path in sorted(site.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in {".html", ".json", ".js", ".csv"}:
            continue
        if path.name in {
            "manifest.json",
            "distribution-inventory.json",
            "publication-validation.json",
        }:
            continue
        text = path.read_text(encoding="utf-8")
        if path.suffix in {".html", ".json", ".js"} and re.search(
            r"(?<![A-Za-z])(?:NaN|Infinity|-Infinity)(?![A-Za-z])", text
        ):
            problems.append(f"{path.relative_to(site)}: contains non-finite numeric token")
        if path.suffix == ".html" and re.search(r">\s*(?:None|null)\s*<", text):
            problems.append(
                f"{path.relative_to(site)}: contains Python/JSON null text in visible cell"
            )
    # if comparisons are withheld, no capacity comparison data or conditional comparison claims
    h = context.highlights.get("spatial-capacity") or {}
    if "spatial-capacity" in context.domains and not (h.get("comparison_row_count") or 0):
        if (site / "data" / "capacity-comparison.csv").exists():
            problems.append("capacity-comparison.csv exists although comparisons are withheld")
        for claim in context.claims():
            if (
                claim.get("page") == DOMAIN_PAGES["spatial-capacity"][0]
                and claim.get("section") == "Srovnání s podmíněnou potřebou bydlení"
            ):
                problems.append("comparison claim exists although comparisons are withheld")
    # unavailable region values in capacity scenario CSV must be blank, not zero
    cap_path = site / "data" / "capacity-scenarios.csv"
    if cap_path.is_file():
        for row in _read_csv(cap_path):
            if row.get("status") in {"unavailable", "rejected"} and row.get("value") not in {
                "",
                None,
            }:
                problems.append(
                    "capacity-scenarios.csv contains value for unavailable/rejected metric"
                )
                break
    return sorted(set(problems))


def verify_composition_publication(
    site: Path, context: PublicationContext | None = None, forbidden_paths: list[str] | None = None
) -> list[str]:
    """Return all detected problems in a generated composition website."""
    site = Path(site)
    problems = []
    manifest_path = site / "manifest.json"
    if not manifest_path.is_file():
        return ["manifest.json missing"]
    manifest = _load_json(manifest_path)
    state = manifest.get("status")
    if state in {publication_release.STATE_GENERATED, "review_candidate"}:
        if manifest.get("publisher_authorized") is not False:
            problems.append("generated website manifest must not authorize the publisher")
    elif state == publication_release.STATE_APPROVED:
        if manifest.get("publisher_authorized") is not True:
            problems.append("approved edition manifest must authorize the publisher")
        digest = manifest.get("build_digest", manifest.get("candidate_digest"))
        if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
            problems.append("approved edition manifest is missing a valid build digest")
        problems.extend(
            "approved edition release record: " + item
            for item in publication_release.release_record_problems(
                manifest.get("release"), digest
            )
        )
    else:
        problems.append("publication manifest has an unknown release state")
    if manifest.get("publication_contract_version") != PUBLICATION_CONTRACT_VERSION:
        problems.append("publication contract version mismatch")
    actual = {
        path.relative_to(site).as_posix(): sha256(path)
        for path in sorted(site.rglob("*"))
        if path.is_file() and not path.is_symlink()
    }
    files = manifest.get("files") or {}
    expected = {name for name in actual if name != "manifest.json"}
    if set(files) != expected:
        problems.append("manifest file inventory differs from site files")
    for name, meta in files.items():
        if name not in actual or actual[name] != (meta or {}).get("sha256"):
            problems.append(f"manifest file hash mismatch: {name}")
    inventory_path = site / "distribution-inventory.json"
    if not inventory_path.is_file():
        problems.append("distribution-inventory.json missing")
    else:
        inventory = _load_json(inventory_path)
        recorded = inventory.get("files") or {}
        inventory_expected = {
            name for name in actual if name not in {"manifest.json", "distribution-inventory.json"}
        }
        if set(recorded) != inventory_expected:
            problems.append("distribution-inventory.json file inventory is incomplete")
        for name, meta in recorded.items():
            if name not in actual or actual[name] != (meta or {}).get("sha256"):
                problems.append(f"distribution inventory hash mismatch: {name}")
        if (
            inventory.get("status") != state
            or inventory.get("publisher_authorized") is not manifest.get("publisher_authorized")
        ):
            problems.append("distribution inventory release state differs from the manifest")
        if not inventory.get("components") or not inventory.get("license_obligations"):
            problems.append("distribution inventory lacks components or licence obligations")
    analytics_allowed = frozenset()
    if manifest.get("analytics") is not None:
        try:
            analytics_allowed = publication_analytics.external_urls(
                publication_analytics.normalize(manifest["analytics"])
            )
        except ValueError as error:
            problems.append(f"manifest analytics configuration is invalid: {error}")
    problems.extend(_html_link_problems(site, analytics_allowed))
    if forbidden_paths:
        problems.extend(_forbidden_path_problems(site, forbidden_paths))
    if context is not None:
        problems.extend(_claim_problems(context, site))
        problems.extend(_evidence_public_problems(site, context))
        problems.extend(_map_data_problems(site, context))
        problems.extend(_hidden_unavailable_leak_problems(site, context))
        problems.extend(_effective_horizon_scope_problems(site, context))
    return sorted(set(problems))


# ---------------------------------------------------------------------- build entry point


def _write_text(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(text)


# Reader topics for primary navigation (issue #38): pages stay at their URLs and are
# grouped under a handful of questions a resident recognises.
TOPIC_GROUPS = (
    ("Přehled", ("index", CROSS_PAGE)),
    ("Lidé", ("obyvatelstvo", "sluzby", "dojizdka", "spojeni", "odpady")),
    ("Bydlení", ("bydleni", "potreba-bydleni", "kapacita")),
    ("Peníze obce", ("finance", "rud", "fiskalni-scenare")),
    ("Území", ("uzemi", "uzemni-plany")),
    ("Mapa", (MAP_PAGE,)),
    ("O datech", (METHOD_PAGE,)),
)
SUBPAGE_LABELS = {
    "index": "Shrnutí",
    CROSS_PAGE: "Jak témata souvisejí",
    "obyvatelstvo": "Obyvatelé",
    "sluzby": "Školy, lékaři a lékárny",
    "dojizdka": "Dojížďka",
    "spojeni": "Spojení veřejnou dopravou",
    "odpady": "Odpady",
    "bydleni": "Byty a výstavba",
    "potreba-bydleni": "Možná potřeba bytů",
    "kapacita": "Kapacita rozvojových ploch",
    "finance": "Hospodaření obce",
    "rud": "Podíl na sdílených daních",
    "fiskalni-scenare": "Výhled sdílených daní",
    "uzemi": "Území a parcely",
    "uzemni-plany": "Územní plán a omezení",
    MAP_PAGE: "Mapa",
    METHOD_PAGE: "Zdroje a metodika",
}
PAGE_QUESTIONS = {
    "obyvatelstvo": "Kolik lidí v obci žije a jak se to může změnit?",
    "sluzby": "Jak daleko je do školy, k lékaři a do lékárny?",
    "dojizdka": "Kam lidé dojíždějí do práce a do školy?",
    "spojeni": "Kolik spojů jede z obce autobusem a vlakem?",
    "odpady": "Kolik odpadu obec vyprodukuje a kolik na něj doplácí?",
    "finance": "Jak obec hospodaří?",
    "rud": "Jaký podíl ze sdílených daní obci patří?",
    "fiskalni-scenare": "Co by změna počtu obyvatel znamenala pro příjmy obce?",
    "bydleni": "Kolik je v obci bytů a kolik se jich staví?",
    "potreba-bydleni": "Kolik bytů může obec potřebovat?",
    "uzemi": "Jak je území obce členěno a co je na něm postaveno?",
    "uzemni-plany": "Co připouští územní plán a jaká omezení v území platí?",
    "kapacita": "Kolik bytů by se mohlo vejít na rozvojové plochy?",
    CROSS_PAGE: "Jak spolu témata souvisejí?",
    MAP_PAGE: "Kde se v obci co nachází?",
    METHOD_PAGE: "Odkud data pocházejí a jak jsme počítali?",
}


def _page_nav(context):
    return [(slug, None, label, False) for slug, label in context.page_specs]


def _topic_groups(context):
    """Topic groups with the pages actually published, in navigation order."""
    available = [slug for slug, _label in context.page_specs]
    labels = dict(context.page_specs)
    grouped = []
    placed = set()
    for topic, slugs in TOPIC_GROUPS:
        pages = [slug for slug in slugs if slug in available]
        placed.update(pages)
        if pages:
            grouped.append([topic, pages])
    for slug in available:
        if slug not in placed:
            grouped.insert(-1, [labels[slug], [slug]])
    return grouped


def _topic_navigation_html(context, current):
    labels = dict(context.page_specs)
    topics = []
    subnav = ""
    for topic, pages in _topic_groups(context):
        if current in pages:
            state = ' aria-current="page"' if pages[0] == current else ' aria-current="true"'
        else:
            state = ""
        topics.append(f'<li><a href="{pages[0]}.html"{state}>{html.escape(topic)}</a></li>')
        if current in pages and len(pages) > 1:
            items = "".join(
                f'<li><a href="{slug}.html"'
                + (' aria-current="page"' if slug == current else "")
                + f">{html.escape(SUBPAGE_LABELS.get(slug, labels[slug]))}</a></li>"
                for slug in pages
            )
            subnav = (
                f'<nav class="subnav" aria-label="Stránky v tématu {html.escape(topic)}">'
                f"<ol>{items}</ol></nav>"
            )
    return (
        '<nav class="sections topic-nav" aria-label="Témata"><ol>'
        + "".join(topics)
        + "</ol></nav>"
        + subnav
    )


def _page_heading(context, slug, body):
    """Replace the domain H1 with the page's reader question and a topic eyebrow."""
    question = PAGE_QUESTIONS.get(slug)
    match = re.search(r"<h1>(.*?)</h1>", body, flags=re.DOTALL)
    if not question or not match:
        return body
    topic = next((name for name, pages in _topic_groups(context) if slug in pages), "")
    label = SUBPAGE_LABELS.get(slug, re.sub(r"<[^>]+>", "", match.group(1)))
    eyebrow = html.escape(f"{topic} · {label}" if topic and topic != label else label)
    heading = f'<p class="page-eyebrow">{eyebrow}</p><h1>{html.escape(question)}</h1>'
    return body[: match.start()] + heading + body[match.end() :]


def _page_contents(body, *, compact=False):
    """Add stable section fragments and a keyboard-accessible contents list."""
    ids = set(re.findall(r' id="([^"]+)"', body))
    entries = []
    topics = []
    pattern = re.compile(
        r'(?P<section><section class="finding"(?: id="(?P<anchor>[^"]+)")?>)?'
        r'<h2>(?P<title>[^<]+)</h2>'
    )

    def add_entry(match):
        title = match["title"]
        anchor = match["anchor"]
        section = match["section"]
        if not anchor:
            ascii_title = normalize("NFKD", html.unescape(title)).encode("ascii", "ignore").decode()
            stem = "kapitola-" + re.sub(r"[^a-z0-9]+", "-", ascii_title.lower()).strip("-")
            anchor = stem
            index = 2
            while anchor in ids:
                anchor = f"{stem}-{index}"
                index += 1
            ids.add(anchor)
        labels = {
            "vyhled-obyvatele": "Obyvatelé",
            "vyhled-stehovani": "Stěhování",
            "vyhled-bydleni": "Bydlení a výstavba",
            "vyhled-finance": "Příjmy města",
        }
        if anchor in labels:
            topics.append(f'<li><a href="#{anchor}">{labels[anchor]}</a></li>')
        entries.append(f'<li><a href="#{anchor}">{title}</a></li>')
        if match["anchor"]:
            return match[0]
        if section:
            return f'{section[:-1]} id="{anchor}"><h2>{title}</h2>'
        return f'<h2 id="{anchor}">{title}</h2>'

    updated = pattern.sub(add_entry, body)
    if not entries:
        return body
    quick = compact and topics
    if not quick and len(entries) <= 3:
        # Short pages need no table of contents; the anchors stay for links.
        return updated
    layout = "page-contents compact-contents" if quick else "page-contents"
    label = "Témata výhledu" if quick else "Na této stránce"
    contents = (
        f'<nav id="obsah-stranky" class="{layout}" aria-label="{label}">'
        f'<p><strong>{label}</strong></p><ol>' + "".join(topics if quick else entries) + "</ol></nav>"
    )
    _, closing, rest = updated.partition("</h1>")
    if not closing:
        return contents + updated
    intro = updated[:len(updated) - len(rest)]
    if rest.startswith('<p class="lead">'):
        lead, closing, rest = rest.partition("</p>")
        intro += lead + closing
    if rest.startswith('<div class="page-intro'):
        block, closing, rest = rest.partition("</div>")
        intro += block + closing
    return intro + contents + rest


PLAIN_INTROS = {
    "obyvatelstvo": (
        "Kolik lidí v obci žije, kolik se jich rodí a umírá a jak se lidé stěhují? "
        "Stránka ukazuje minulý vývoj a několik <a class=\"term\" href=\"zdroje-metodika-a-omezeni.html#pojem-podmineny-scenar\">podmíněných scénářů</a>. "
        "Scénář není předpověď: ukazuje, co by se stalo za určitých předpokladů o stěhování, narozených dětech a délce života."
    ),
    "finance": (
        "Kolik peněz obec přijala a vydala, z čeho je platí a kolik dluží? "
        "Údaje jsou za skutečné rozpočtové roky v běžných cenách. Srovnání s podobně velkými obcemi je jen orientační – ukazuje, jak si obec stojí, ne kdo je lepší."
    ),
    "rud": (
        "Jak velký podíl ze sdílených daní obci patří podle zákona? "
        "Zákonný podíl je vypočtený z ověřených pravidel. <a class=\"term\" href=\"zdroje-metodika-a-omezeni.html#pojem-rud-rozdil\">Modelový výnos</a> je jen podmíněný odhad, ne slib, že obec přesně tolik peněz dostane."
    ),
    "fiskalni-scenare": (
        "Co by pro příjmy obce znamenalo, kdyby se počet obyvatel změnil? "
        "Porovnáváme scénář s variantou, kde počet obyvatel zůstává stejný. Nejde o celý rozpočet obce ani o předpověď – sledujeme jen sdílené daňové příjmy podle použitých pravidel."
    ),
    "bydleni": (
        "Kolik je v obci bytů, kolik se jich staví a z jaké doby pocházejí domy? "
        "Údaje ze sčítání 2021 popisují stav k 26. 3. 2021, roční výstavba je tok v kalendářním roce. "
        "Neobydlený byt ještě neznamená, že je volný k nastěhování."
    ),
    "potreba-bydleni": (
        "Kolik bytů by obec mohla potřebovat, kdyby se domácnosti zmenšovaly nebo rostly? "
        "Domácnost není totéž co byt a byt není totéž co člověk. Výsledky jsou podmíněné odhady podle zvolených předpokladů – nejsou to tržní poptávka ani návrh, kolik se má postavit."
    ),
    "uzemi": (
        "Jak je území obce členěno, jaké pozemky a budovy v něm evidujeme? "
        "Registrované kategorie pozemků jsou úřední evidence, ne skutečné využití půdy v terénu. Registrované byty nejsou totéž co obydlené byty nebo počet obyvatel."
    ),
    "uzemni-plany": (
        "Co připouští územní plán a jaká omezení v území platí? "
        "Do budoucí kapacity vstupují jen účinné ověřené plochy – návrhy a překonané dokumenty se nepoužívají. Plocha označená jako rozvojová ještě neznamená, že na ní lze hned stavět."
    ),
    "kapacita": (
        "Kolik bytů by se teoreticky mohlo vejít na vytipované plochy? "
        "Výsledek je podmíněný: závisí na hustotě zástavby, podílu bydlení, omezeních a tempu výstavby. "
        "Čísla jsou <a class=\"term\" href=\"zdroje-metodika-a-omezeni.html#pojem-meze\">meze a odhady</a>, ne hotový plán ani zaručená výstavba."
    ),
    "souvislosti": (
        "Jak spolu souvisí obyvatelé, bydlení, rozpočet a rozvojové plochy? "
        "Stejný scénář znamená stejné předpoklady o vývoji populace. Souvislost ale neznamená příčinu a podmíněný požadavek na bydlení není poptávka na trhu."
    ),
    "mapy": (
        "Kde se území, plochy a omezení v obci nacházejí? "
        "Mapy ukazují zjednodušené ověřené vrstvy pro přehled. Nejsou právním výstupem pro stavební povolení ani rozhodnutím úřadu."
    ),
    "zdroje-metodika-a-omezeni": (
        "Odkud data pocházejí, co znamenají odborné pojmy a co tento web neříká? "
        "Tato stránka je určená pro hlubší ověření. Jednotlivé pojmy najdete ve slovníku a u každého čísla je uvedeno, odkud pochází."
    ),
}


def _plain_intro_text(slug):
    """The plain answer without its opening question, which is now the page H1."""
    text = PLAIN_INTROS.get(slug) or ""
    if slug in PAGE_QUESTIONS and "? " in text and "<" not in text.split("? ", 1)[0]:
        text = text.split("? ", 1)[1]
    return text


def _plain_intro_aside(slug, scope_html=""):
    text = _plain_intro_text(slug)
    if not text:
        return ""
    return (
        '<div class="page-intro plain-intro">'
        f'<p class="page-answer">{text}</p>'
        + scope_html
        + '<p class="plain-intro-more"><a href="zdroje-metodika-a-omezeni.html#slovnik">'
        "Co znamenají odborné pojmy? Otevřít slovník</a></p></div>"
    )


def _with_plain_intro(body, slug, *, after_marker=None):
    """One short intro under the H1: plain answer, data scope and glossary link.

    The domain lead and the separate scope note are merged into it, so a reader meets
    one block before the numbers instead of three.
    """
    if not _plain_intro_text(slug):
        return body
    scope_html = ""
    scope = re.search(r'<p class="scope-note">.*?</p>', body, flags=re.DOTALL)
    if scope:
        scope_html = scope.group(0)
        body = body[: scope.start()] + body[scope.end() :]
    aside = _plain_intro_aside(slug, scope_html)
    if after_marker and after_marker in body:
        return body.replace(after_marker, after_marker + aside, 1)
    match = re.search(r'<p class="lead">.*?</p>', body, flags=re.DOTALL)
    if match:
        return body[: match.start()] + aside + body[match.end() :]
    closing = body.find("</h1>")
    if closing >= 0:
        return body[: closing + 5] + aside + body[closing + 5 :]
    return aside + body


def _reader_guide_html():
    return (
        '<details class="reader-guide reader-guide-details">'
        "<summary>Jak číst tuto stránku</summary><ul>"
        "<li><strong>Nejdřív shrnutí.</strong> Nahoře najdete hlavní čísla o obci "
        "a to, co z nich vyplývá pro výhled.</li>"
        "<li><strong>Scénář není předpověď.</strong> Ukazuje, co by nastalo za určitých "
        "předpokladů. Skutečný vývoj může být jiný.</li>"
        "<li><strong>Nejistota je vidět.</strong> Kde jsou data nejistá, najdete meze nebo "
        "poznámku. Pomlčka znamená chybějící údaj, ne nulu.</li>"
        "</ul></details>"
    )


def _build_page_html(context, slug, title, body, scripts=()):
    nav = _page_nav(context)
    if slug == MAP_PAGE:
        prepared = _with_plain_intro(body, slug, after_marker="<!--geo-map-after-->")
    else:
        prepared = _with_plain_intro(body, slug)
        prepared = _page_contents(prepared, compact=slug == "index")
    prepared = _page_heading(context, slug, prepared)
    prepared = _reader_cleanup(context, prepared)
    return page(
        nav,
        slug,
        title,
        prepared,
        "Čísla pocházejí z ověřených dat a výpočtů. Scénáře ukazují možné varianty, ne předpověď.",
        tuple(scripts),
        publication_title=f"{context.town} v datech",
        subtitle="Přehled ověřených dat a výhledu obce",
        edition_label=None,
        municipality=context.town,
        method_label="zdroje, metodika a omezení",
        body_class="composition-publication",
        print_link=False,
        compact_navigation=False,
        footer_note=_release_footer_note(context),
        navigation_html=_topic_navigation_html(context, slug),
        body_end_html=publication_analytics.body_html(getattr(context, "analytics", None)),
    )


ASSET_REFERENCE_PATTERN = re.compile(
    r'(<link rel="stylesheet" href="|<script src=")([^"?#:]+\.(?:css|js))(")'
)


def _versioned_asset_references(out: Path, page_html: str) -> str:
    """Append a content fingerprint to local stylesheet and script URLs.

    Static hosts cache assets by URL; without a version a browser can pair a
    new page with an outdated stylesheet or script after the site is updated.
    """

    def replace(match):
        path = out / match.group(2)
        if not path.is_file():
            return match.group(0)
        version = sha256(path)[:12]
        return f"{match.group(1)}{match.group(2)}?v={version}{match.group(3)}"

    return ASSET_REFERENCE_PATTERN.sub(replace, page_html)


def _copy_age_assets(out: Path):
    assets = resource_files("municipal_framework").joinpath("assets")
    for name, target in (
        ("age-composition.js", "assets/age-composition.js"),
        ("age-composition.js", "software-source/age-composition.js"),
        ("fiscal-sensitivity.js", "assets/fiscal-sensitivity.js"),
        ("fiscal-sensitivity.js", "software-source/fiscal-sensitivity.js"),
        ("functional-expenditure.js", "assets/functional-expenditure.js"),
        ("functional-expenditure.js", "software-source/functional-expenditure.js"),
        ("housing-profiles.js", "assets/housing-profiles.js"),
        ("housing-profiles.js", "software-source/housing-profiles.js"),
        ("capacity-areas.js", "assets/capacity-areas.js"),
        ("capacity-areas.js", "software-source/capacity-areas.js"),
    ):
        path = out / target
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(assets.joinpath(name).read_bytes())


def _copy_notices(out: Path):
    try:
        metadata = distribution("municipal-development-framework")
        target = next(
            (member for member in metadata.files or () if member.name == "THIRD-PARTY-NOTICES.md"),
            None,
        )
        if target is not None:
            copyfile(metadata.locate_file(target), out / "THIRD-PARTY-NOTICES.md")
    except Exception:
        pass


def _make_data_files(context, out: Path):
    datasets = {}
    for slug, mapping in context.page_datasets.items():
        for name, dataset in mapping.items():
            datasets[name] = dataset
    if datasets:
        write_data(out, datasets)
    if context.page_profiles:
        profiles = {}
        for mapping in context.page_profiles.values():
            profiles.update(mapping)
        write_data(out, {"profiles": profiles})
    map_data = context.map_data or {}
    if map_data.get("available"):
        write_data(out, {"geoMap": map_data})


def _write_exports(context, out: Path):
    for rel, spec in _public_data_exports(context).items():
        if spec[0] == "__bytes__":
            path = out / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(spec[1])
        else:
            fieldnames, rows = spec
            _write_csv_file(out / rel, fieldnames, rows)
    _write_json_file(out / "evidence-public.json", _public_evidence_payload(context))
    _write_json_file(out / "data" / "sources-public.json", _public_sources_payload(context))
    claims = context.claims()
    claim_fields = [
        "claim_id",
        "page",
        "section",
        "kind",
        "label",
        "value",
        "unit",
        "status",
        "evidence_ids",
        "source_reference",
        "note",
    ]
    _write_csv_file(out / "claim-register.csv", claim_fields, claims)
    finding_fields = [
        "evidence_id",
        "domain",
        "kind",
        "original_status",
        "consumption_status",
        "usable",
        "disposition",
        "public_location",
        "exclusion_reason",
        "source_ids",
        "derived_from",
    ]
    _write_csv_file(out / "finding-register.csv", finding_fields, _finding_register_rows(context))


def _reader_text_problems(context, out: Path) -> list[str]:
    problems = []
    for slug, _label in context.page_specs:
        path = out / f"{slug}.html"
        if not path.is_file():
            continue
        problems.extend(
            page_readability_problems(
                path.name,
                path.read_text(encoding="utf-8"),
                method_page=slug == METHOD_PAGE,
            )
        )
    return problems


def _publication_checks(context, out: Path, forbidden_paths, map_data):
    checks = []

    def add(check_id, problems, detail=""):
        problems = list(problems or [])
        checks.append(
            {
                "check_id": check_id,
                "status": "passed" if not problems else "failed",
                "problems": problems[:50],
                "problem_count": len(problems),
                "detail": detail,
            }
        )
        if problems:
            raise ValueError(f"Publication verification failed ({check_id}): {problems[0]}")

    add(
        "composition_input_verified",
        [],
        "checkpoint, analytical fingerprint, inventory and contract 2.1.0 verified",
    )
    unverified = [domain for domain in context.domains if not context.upstream_available(domain)]
    add(
        "upstream_dependency_verification",
        [],
        f"verified upstream runs: {len(context.domains) - len(unverified)}; "
        f"summary-only fallback domains: {unverified}",
    )
    add(
        "numerical_claims_consistent",
        _claim_problems(context, out),
        f"{len(context.claims())} claims checked against validated findings and registers",
    )
    add(
        "reader_text_editorial",
        _reader_text_problems(context, out),
        "reader pages show no internal identifiers or working terms, no repeated general "
        "statements, at most one caveat box per section and rounded numbers in prose "
        "(exact values remain in tables, tooltips, CSV and registers)",
    )
    add(
        "age_composition_provenance",
        _age_composition_provenance_problems(context, out),
        "age composition findings resolve verified demography source records, rows, "
        "input findings and register references",
    )
    add(
        "fiscal_sensitivity_provenance",
        _fiscal_sensitivity_provenance_problems(context, out),
        "fiscal sensitivity findings preserve comparison basis, unit, price basis, "
        "effective horizon, CSV values, annual aggregation and source lineage",
    )
    add(
        "unavailable_value_leakage",
        _evidence_public_problems(out, context) + _hidden_unavailable_leak_problems(out, context),
        "unusable/rejected findings excluded; withheld comparisons not published; unavailable values blank/not zero",
    )
    add(
        "effective_horizon_scope",
        _effective_horizon_scope_problems(out, context),
        f"annual scenario datasets, downloads and evidence clipped to effective horizon {context.effective_horizon}",
    )
    add(
        "peer_migration_comparison_consistent",
        _peer_migration_export_problems(out, context),
        "three-year peer migration comparison uses one shared layer for web and CSV export",
    )
    add(
        "geospatial_assets_valid",
        _map_data_problems(out, context),
        f"verified presentation layers: {len(map_data.get('layers') or [])}; CRS and simplification documented",
    )
    add(
        "links_and_assets",
        _html_link_problems(out, publication_analytics.external_urls(context.analytics)),
        "local links, anchors and offline asset references checked; external scripts only "
        "from the declared analytics configuration",
    )
    add(
        "private_metadata_isolation",
        _forbidden_path_problems(out, forbidden_paths),
        "no invocation paths or private execution metadata in distributed files",
    )
    add(
        "analytical_inputs_unchanged",
        [],
        "published site was written outside the authoritative composition run and did not modify its files",
    )
    return checks


def publish_composition(
    run: Path, out: Path, interpretation=None, ai_tools=(), *, release_record=None,
    analytics=None,
) -> dict:
    """Build a local website and optionally include verified owner release details."""
    run = Path(run)
    out = Path(out)
    composition = verify_composition_run(run)
    if interpretation is not None:
        interpretation = Path(interpretation)
        if not interpretation.is_file():
            raise ValueError("Separate AI interpretation file is missing")
        if not ai_tools:
            raise ValueError("Supply at least one --ai-tool with --interpretation")
        if interpretation.resolve().is_relative_to(run.resolve()):
            raise ValueError(
                "AI interpretation must be supplied separately from the composition run"
            )
    if out.resolve().is_relative_to(run.resolve()):
        raise ValueError("Choose a separate, empty publication directory outside the run")
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise ValueError("Choose a separate, empty publication directory outside the run")
    upstream = load_upstream_runs(composition)
    context = PublicationContext(composition, upstream, interpretation, ai_tools)
    if not context.domains:
        raise ValueError("The composition contains no domain that has a page on the website")
    context.analytics = publication_analytics.load(analytics) if analytics is not None else None
    context.build_digest = publication_release.build_digest(
        contract_version=PUBLICATION_CONTRACT_VERSION,
        analysis_fingerprint=composition["digest"],
        verified_domains=[domain for domain, item in upstream.items() if item is not None],
        interpretation_sha256=(
            hashlib.sha256(context.interpretation_text.encode("utf-8")).hexdigest()
            if context.interpretation_text is not None
            else None
        ),
        ai_tools=context.ai_tools,
        analytics_sha256=publication_analytics.digest(context.analytics),
    )
    if release_record is not None:
        context.release = publication_release.load_release_record(
            release_record, context.build_digest
        )
    if context.ai_tools and interpretation is None:
        # Tools may be supplied only with a separate interpretation; tolerate empty list otherwise.
        pass
    context.map_data = build_map_presentation(context)
    context.scenario_series = _scenario_series(context)
    context.peer_migration = peer_migration_comparison(context)
    pages = {}
    builders = {
        "index": build_index_page,
        "demography": build_demography_page,
        "finance": build_finance_page,
        "rud": build_rud_page,
        "fiscal": build_fiscal_page,
        "housing": build_housing_page,
        "housing-demand": build_housing_demand_page,
        "spatial": build_spatial_page,
        "spatial-planning": build_spatial_planning_page,
        "spatial-capacity": build_spatial_capacity_page,
        "services": build_services_page,
        "commuting": build_commuting_page,
        "transport": build_transport_page,
        "waste": build_waste_page,
        CROSS_PAGE: build_cross_domain_page,
        MAP_PAGE: build_maps_page,
        METHOD_PAGE: build_method_page,
    }
    domain_by_slug = {slug: domain for domain, (slug, _label) in DOMAIN_PAGES.items()}
    for slug, label in context.page_specs:
        builder = builders.get(slug) or builders.get(domain_by_slug.get(slug))
        if builder is None:
            continue
        result = builder(context)
        pages[slug] = result
    context.flush_deferred_claims()
    # write output only after all analytical verification and page data are ready
    out.mkdir(parents=True, exist_ok=True)
    copy_publication_assets(out)
    _copy_age_assets(out)
    _copy_notices(out)
    _make_data_files(context, out)
    _write_exports(context, out)
    for slug, result in pages.items():
        datasets = context.page_datasets.get(slug, {})
        scripts = tuple(f"assets/data/{name}.js" for name in sorted(datasets))
        if context.page_profiles.get(slug):
            scripts = scripts + ("assets/data/profiles.js",)
        if slug == MAP_PAGE and (context.map_data or {}).get("available"):
            scripts = scripts + ("assets/data/geoMap.js",)
        if scripts:
            scripts = scripts + ("assets/lvd.js",)
        if slug == DOMAIN_PAGES["demography"][0] and "vekove_slozeni" in datasets:
            scripts = scripts + ("assets/age-composition.js",)
        if slug == DOMAIN_PAGES["fiscal"][0] and "fiskalni_citlivosti" in datasets:
            scripts = scripts + ("assets/fiscal-sensitivity.js",)
        if slug == DOMAIN_PAGES["finance"][0] and getattr(
            context, "functional_expenditure_script", False
        ):
            scripts = scripts + ("assets/functional-expenditure.js",)
        if slug == DOMAIN_PAGES["housing-demand"][0] and getattr(
            context, "housing_profile_script", False
        ):
            scripts = scripts + ("assets/housing-profiles.js",)
        if slug == DOMAIN_PAGES["spatial-capacity"][0] and getattr(
            context, "capacity_area_script", False
        ):
            scripts = scripts + ("assets/capacity-areas.js",)
        title = f"{context.town} · {result.get('title') or slug}"
        _write_text(
            out / f"{slug}.html",
            _versioned_asset_references(
                out, _build_page_html(context, slug, title, result["body"], scripts)
            ),
        )
    if context.interpretation_text is not None:
        _write_text(out / "interpretation.md", context.interpretation_text)
    # provisional attribution (without inventory file); final inventory adds all files
    provisional_inventory = _build_distribution_inventory(
        context,
        out,
        {
            path.relative_to(out).as_posix(): sha256(path)
            for path in sorted(out.rglob("*"))
            if path.is_file()
        },
    )
    _write_text(out / "ATTRIBUTION.md", _attribution_markdown(context, provisional_inventory))
    # validate all checks except final inventory completeness; then write validation report
    forbidden_paths = [
        str(composition["run_dir"].resolve()),
        str(composition["result_dir"].resolve()),
    ] + [str(item["run_dir"].resolve()) for item in upstream.values() if item]
    # Write a provisional inventory so links to distribution-inventory.json resolve
    # during link validation; the final inventory is written after validation.
    _write_json_file(out / "distribution-inventory.json", provisional_inventory)
    _write_json_file(
        out / "publication-validation.json",
        {
            "status": "pending_final_validation",
            "release_state": _release_state(context),
            "publisher_authorized": bool(context.release),
        },
    )
    checks = _publication_checks(context, out, forbidden_paths, context.map_data)
    validation_payload = {
        "status": "passed",
        "publication_contract_version": PUBLICATION_CONTRACT_VERSION,
        "composition_contract_version": COMPOSITION_CONTRACT_VERSION,
        "analytical_fingerprint": composition["digest"],
        "checks": checks,
        "claim_count": len(context.claims()),
        "usable_evidence_count": len(context.usable_findings),
        "total_composition_findings": len(context.findings),
        "excluded_unusable_findings": len(context.findings) - len(context.usable_findings),
        "geospatial_presentation": {
            "layers": len(context.map_data.get("layers") or []),
            "available": bool(context.map_data.get("available")),
            "presentation_only": (context.map_data.get("documented") or {}),
        },
        "release_state": _release_state(context),
        "publisher_authorized": bool(context.release),
    }
    _write_json_file(out / "publication-validation.json", validation_payload)
    # final distribution inventory includes validation report and attribution
    all_base = {
        path.relative_to(out).as_posix(): sha256(path)
        for path in sorted(out.rglob("*"))
        if path.is_file() and path.name not in {"manifest.json", "distribution-inventory.json"}
    }
    inventory = _build_distribution_inventory(context, out, all_base)
    _write_json_file(out / "distribution-inventory.json", inventory)
    # verify final inventory completeness before manifest
    inventory_check = {
        "expected": set(all_base) | {"distribution-inventory.json"},
        "actual": {path.relative_to(out).as_posix() for path in out.rglob("*") if path.is_file()},
    }
    if not (inventory_check["expected"] <= inventory_check["actual"]):
        raise ValueError("Distribution inventory is incomplete")
    excluded_requested = sorted(
        set(composition["manifest"].get("request", {}).get("requested_domains") or [])
        - set(context.domains)
    )
    not_requested = sorted(
        set(DOMAIN_ORDER)
        - set(composition["manifest"].get("request", {}).get("requested_domains") or [])
    )
    included_findings = len(context.usable_findings)
    register = _finding_register_rows(context)
    dispositions = Counter(row["disposition"] for row in register)
    manifest_meta = {
        "publication_contract_version": PUBLICATION_CONTRACT_VERSION,
        "composition_contract_version": COMPOSITION_CONTRACT_VERSION,
        "publication_contract": {
            "version": PUBLICATION_CONTRACT_VERSION,
            "composition_boundary_contract_version": COMPOSITION_CONTRACT_VERSION,
        },
        "municipality": context.municipality,
        "published_scope": {
            "domains": list(context.domains),
            "included_domains": list(context.domains),
            "requested_domains": list(
                composition["manifest"].get("request", {}).get("requested_domains") or []
            ),
            "required_domains": list(
                composition["manifest"].get("request", {}).get("required_domains") or []
            ),
            "excluded_requested_domains": excluded_requested,
            "not_requested_domains": not_requested,
            "effective_horizon": context.effective_horizon,
            "first_year": composition["manifest"].get("request", {}).get("first_year"),
            "through_year": composition["manifest"].get("request", {}).get("through_year"),
            "pages": [f"{slug}.html" for slug, _label in context.page_specs],
            "upstream_verified_domains": sorted(
                domain for domain in context.domains if context.upstream_available(domain)
            ),
            "upstream_summary_only_domains": sorted(
                domain for domain in context.domains if not context.upstream_available(domain)
            ),
            "map_layers": [
                {
                    "id": layer.get("id"),
                    "domain": layer.get("domain"),
                    "feature_count": layer.get("feature_count"),
                }
                for layer in context.map_data.get("layers") or []
            ],
            "maps_available": bool(context.map_data.get("available")),
        },
        "effective_horizon": context.effective_horizon,
        "analysis_fingerprint": composition["digest"],
        "input_analytical_fingerprint": composition["digest"],
        "input_analytical_fingerprints": {
            "composition": composition["digest"],
            **{
                kind: (value or {}).get("analytical_fingerprint")
                for kind, value in sorted(composition["manifest"].get("domains", {}).items())
            },
        },
        "analysis_outputs": composition["analytical_files"],
        "input_analytical_files": composition["analytical_files"],
        "domain_fingerprints": {
            kind: (value or {}).get("analytical_fingerprint")
            for kind, value in sorted(composition["manifest"].get("domains", {}).items())
        },
        "upstream_analytical_fingerprints": {
            kind: (value or {}).get("analytical_fingerprint")
            for kind, value in sorted(composition["manifest"].get("domains", {}).items())
        },
        "upstream_dependency_identities": {
            domain: {
                "verified": context.upstream_available(domain),
                "analytical_fingerprint": (
                    composition["manifest"].get("domains", {}).get(domain, {}) or {}
                ).get("analytical_fingerprint"),
                "contract_version": (
                    composition["manifest"].get("domains", {}).get(domain, {}) or {}
                ).get("contract_version"),
            }
            for domain in context.domains
        },
        "included_domains": list(context.domains),
        "excluded_domains": excluded_requested,
        "not_requested_domains": not_requested,
        "included_findings": included_findings,
        "excluded_findings": len(context.findings) - included_findings,
        "finding_dispositions": dict(sorted(dispositions.items())),
        "finding_register": "finding-register.csv",
        "claim_register": "claim-register.csv",
        "claim_count": len(context.claims()),
        "interpretation_sha256": (
            sha256(out / "interpretation.md") if context.interpretation_text is not None else None
        ),
        "interpretation_hash": (
            sha256(out / "interpretation.md") if context.interpretation_text is not None else None
        ),
        "interpretation_included": context.interpretation_text is not None,
        "ai_tools": list(context.ai_tools),
        "ai_disclosure": {
            "deterministic_calculation": True,
            "separate_optional_interpretation": context.interpretation_text is not None,
            "human_approval": (
                f"approved:{context.release['approved_on']}" if context.release else "pending"
            ),
        },
        "rights": {
            "status": (
                "component_inventory_approved_by_owner"
                if context.release
                else "component_inventory_complete"
            ),
            "distribution_inventory": "distribution-inventory.json",
            "unresolved_components": [],
            "excluded_components": [item["component"] for item in inventory["excluded"]],
            "basis": inventory["rights_method"],
        },
        "rights_status": (
            "component_inventory_approved_by_owner"
            if context.release
            else "component_inventory_complete"
        ),
        "validation": {
            "status": "passed",
            "report": "publication-validation.json",
            "sha256": sha256(out / "publication-validation.json"),
            "checks": [check["check_id"] for check in checks],
        },
        "validation_status": "passed",
        "distribution_inventory": "distribution-inventory.json",
        "distribution_inventory_sha256": sha256(out / "distribution-inventory.json"),
        "validation_report": "publication-validation.json",
        "geospatial_contracts": {
            domain: {
                "contract_version": artifact.get("contract_version"),
                "analytical_contract_version": artifact.get("analytical_contract_version"),
                "crs": artifact.get("crs"),
                "layers": artifact.get("layers"),
                "datasets": artifact.get("datasets"),
                "source_reference_dates": artifact.get("source_reference_dates"),
                "snapshot_or_as_of": artifact.get("snapshot_or_as_of"),
                "upstream_geospatial_validity_status": artifact.get(
                    "upstream_geospatial_validity_status"
                ),
                "composition_usability_status": artifact.get("composition_usability_status"),
                "consumable_as_metric": artifact.get("consumable_as_metric"),
                "usability_metadata": artifact.get("usability_metadata"),
                "forbidden_interpretations": artifact.get("forbidden_interpretations"),
            }
            for domain, artifact in sorted(context.geospatial_artifacts.items())
        },
        "map_presentation": {
            "available": bool(context.map_data.get("available")),
            "documented": context.map_data.get("documented") or {},
            "limitations": context.map_data.get("limitations") or [],
            "skipped_layers": context.map_data.get("skipped") or [],
        },
        "release_state": _release_state(context),
        "build_digest": context.build_digest,
        "release": context.release,
        "analytics": context.analytics,
        "source_repository": _repository_url(context),
        "published_pages": [f"{slug}.html" for slug, _label in context.page_specs],
        "outputs_sha256": {
            path.relative_to(out).as_posix(): sha256(path)
            for path in sorted(out.rglob("*"))
            if path.is_file() and path.name != "manifest.json"
        },
        "web_publication": (
            "owner_approved_public_edition" if context.release else "generated_local_website"
        ),
        "external_publication": False,
        "source_registry": "data/sources-public.json",
        "assumption_and_limitation_notes": list(composition["manifest"].get("limitations") or []),
        "unavailable_areas": context.unavailable_areas,
        "ai_interpretation_note": (
            "Samostatná interpretace je oddělený text; deterministické výpočty nejsou jejím výsledkem."
            if context.interpretation_text is not None
            else "Samostatná interpretace s využitím AI nebyla dodána."
        ),
    }
    # final manifest uses existing review_manifest inventory convention
    from municipal_framework.publication import review_manifest

    manifest = review_manifest(
        out,
        status=_release_state(context),
        publisher_authorized=bool(context.release),
        **manifest_meta,
    )
    problems = verify_composition_publication(out, context, forbidden_paths)
    if problems:
        raise ValueError(f"Publication verification failed: {problems[0]}")
    return manifest
