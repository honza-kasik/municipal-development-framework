"""The index page of a composed website."""

# ruff: noqa: E501

from __future__ import annotations

import html
import math
from collections import Counter, defaultdict

from municipal_framework import (
    chart_components,
    commuting_publication,
    services_publication,
    transport_publication,
    waste_publication,
)
from municipal_framework.age_composition_publication import (
    build_age_overview_card,
)
from municipal_framework.capacity_coverage_publication import (
    SECTION_ANCHOR as CAPACITY_COVERAGE_ANCHOR,
)
from municipal_framework.census_composition_publication import (
    SECTION_ANCHOR as CENSUS_COMPOSITION_ANCHOR,
)
from municipal_framework.fiscal_sensitivity_publication import (
    build_fiscal_sensitivity_overview_card,
)
from municipal_framework.publication_common import (
    DOMAIN_PAGES,
    HOUSING_PROFILE_SHORT_CS,
    MAP_PAGE,
    PublicationContext,
    _annual_values_table,
    _area_cs,
    _capacity_static_requirement,
    _caveat_box,
    _housing_stock_loss_rate,
    _method_note,
    _money_cs,
    _number,
    _outlook_line_chart,
    _reference_scenario_name,
    _scope_box,
    _section,
    _unavailable_note,
    _year_from_value,
    capacity_coverage_publication_data,
    census_household_dwelling_data,
    commuting_publication_data,
    demography_migration_data,
    domain_status_cs,
    functional_expenditure_data,
    projection_opening_population,
    scenario_label,
    services_publication_data,
    table_html,
    territorial_stock_publication_data,
    transport_publication_data,
    waste_publication_data,
)
from municipal_framework.publication_render import cz_number
from municipal_framework.publication_values import matches_findings
from municipal_framework.territorial_stock_publication import (
    SECTION_ANCHOR as TERRITORIAL_STOCK_ANCHOR,
)

DOMAIN_ROLE_CS = {
    "requested": "požadovaná doména",
    "required": "povinná závislost",
    "dependency": "závislost",
    "optional": "volitelná doména",
    "optional_dependency": "volitelná závislost",
}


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


PEER_MIGRATION_EXPORT = "data/peer-migration-comparison.csv"


def _median(values):
    ordered = sorted(float(value) for value in values)
    if not ordered:
        return None
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2.0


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
        numeric_ok = matches_findings(context, evidence_ids, value)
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
            if value is not None and ids and matches_findings(context, ids, value):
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
        numeric_ok = matches_findings(context, ids, value)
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
