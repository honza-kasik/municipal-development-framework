"""Shared context, labels, formatting and data for the pages of a composed website."""

# ruff: noqa: E501

from __future__ import annotations

import csv
import html
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

from municipal_framework import (
    chart_components,
    commuting_publication,
    services_publication,
    transport_publication,
    waste_publication,
)
from municipal_framework.capacity_coverage_publication import (
    capacity_coverage_data,
)
from municipal_framework.census_composition_publication import (
    census_composition_data,
)
from municipal_framework.composition import population_summary_matches_period
from municipal_framework.cz.demography_labels import SCENARIOS_CS
from municipal_framework.migration_publication import (
    MIGRATION_FILES,
    validate_migration_inputs,
)
from municipal_framework.profile import sha256
from municipal_framework.publication_edition import explorer_html
from municipal_framework.publication_edition import table_html as _edition_table_html
from municipal_framework.publication_render import cz_compact, cz_number
from municipal_framework.territorial_stock_publication import (
    attribute_coverage_cells as territorial_attribute_coverage_cells,
)
from municipal_framework.territorial_stock_publication import (
    territorial_stock_data,
)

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

SOIL_PROTECTION_CLASSES = ("I", "II", "III", "IV", "V")
RESIDENTIAL_ACCEPTED_STATUSES = {"validated", "validated_with_limitations"}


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


def _number(value):
    if value in (None, ""):
        return None
    try:
        result = float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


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


def _section(title, body, anchor=""):
    attr = f' id="{html.escape(anchor)}"' if anchor else ""
    return f'<section class="finding"{attr}><h2>{html.escape(title)}</h2>{body}</section>'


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


def _value_bars(caption, unit, values):
    """Bar chart from ``(label, value, lower, upper, status, note)`` tuples.

    Bounds without a value are drawn as an outlined range and never presented as an exact
    value.
    """
    rows = [
        row[:5]
        for row in values
        if row[1] is not None or (row[2] is not None and row[3] is not None)
    ]
    if not rows:
        return "<p>Graf nelze zobrazit: nejsou dostupné použitelné hodnoty.</p>"
    domain = chart_components.bar_domain(
        [
            float(number)
            for _label, value, lower, upper, _status in rows
            for number in ((value,) if value is not None else (lower, upper))
        ]
    )
    items, longest = [], 0
    for label, value, lower, upper, status in rows:
        if value is not None:
            negative = float(value) < 0
            if unit == "Kč":
                text = cz_compact(value, money=True, signed=negative)
            else:
                text = _plain_number(value)
            marks = [(0, value, "second" if negative else "main")]
            note = ""
        else:
            text = f"{cz_number(lower, 0)}–{cz_number(upper, 0)}"
            marks = [(lower, upper, "range")]
            note = status_cs(status or "bounded")
        longest = max(longest, len(text))
        items.append(
            chart_components.bar_row(label, chart_components.bar_line(marks, text, domain), note)
        )
    return chart_components.bar_chart(caption, items, value_chars=longest + 1)


def _plain_number(value):
    return cz_number(value, 1 if abs(float(value)) % 1 else 0)


def _peer_member_table(caption, members, baseline_year):
    """Municipalities of a comparison with their distance and first-year population."""
    return table_html(
        caption,
        [("Obec", "text"), ("Okres", "text"), ("Vzdálenost (km)", "num"),
         (f"Obyvatel {baseline_year or ''}".strip(), "num")],
        [
            [
                html.escape(member["name"]), html.escape(member["district"]),
                _format_cell(member["distance_km"], 1),
                _format_cell(member["baseline_population"], 0),
            ]
            for member in members
        ],
    )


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


def _peers_claim(context, slug, section, label, cell, unit):
    if cell["value"] is None or not cell["ids"]:
        return
    context.add_claim(
        slug, section, label, evidence_ids=cell["ids"], value=cell["value"], unit=unit,
        status=cell["status"],
    )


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


def _territory_text(data, year):
    """A change of the territory is stated only when the areas prove it."""
    if data.get("focus_territorial_change_reason") == "territorial_change_in_window":
        return f"Území obce se v roce {year} změnilo"
    return f"Území obce se v roce {year} změnilo nebo ho nejde ověřit"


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


HOUSING_PROFILE_SHORT_CS = {
    "reference": "Referenční",
    "declining_household_size": "Menší domácnosti",
    "constant_occupancy_density": "Stejná obsazenost",
    "higher_formation": "Více domácností",
    "shared_occupancy": "Sdílené bydlení",
}


def _housing_stock_loss_rate(context, stock_name):
    params = context.upstream_object("housing-demand", "parameters.json") or {}
    stock = (params.get("stock_scenarios") or {}).get(stock_name) if isinstance(params, dict) else None
    options = stock.get("effective_options") if isinstance(stock, dict) else None
    if isinstance(options, dict):
        value = _number(options.get("annual_stock_loss_rate"))
        if value is not None and math.isfinite(value):
            return value
    return None
