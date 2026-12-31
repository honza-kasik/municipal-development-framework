"""Why the need for dwellings depends on household size, and its three variants.

The text is in ``templates/housing_profile.html``.
"""

from __future__ import annotations

from collections import defaultdict

from markupsafe import Markup

from municipal_framework import chart_components, household_pace, publication_series
from municipal_framework.publication_common import (
    HOUSING_PROFILE_SHORT_CS,
    _format_cell,
    _number,
    _year_from_value,
    cz_number_or_dash,
    scenario_label,
)
from municipal_framework.publication_parts import render_body

HOUSING_PROFILE_EXPORT = "data/potreba-bytu-podle-domacnosti.csv"
SECTION = "Proč potřeba bytů závisí na velikosti domácností?"
ANCHOR = "velikost-domacnosti"
ANNUAL_FILE = "upstream:housing-demand:demand_scenarios_annual.csv"
OCCUPIED = {"occupied_dwellings": ("Obydlené byty", "bytů", 0)}
SCENARIO_PREFIX = "HDB-SCENARIO-"
MAIN_SUFFIX = "ADDITIONAL-OCCUPIED"
SIBLING_SUFFIXES = (
    ("size", "PERSONS-PER-HOUSEHOLD"),
    ("population", "POPULATION"),
    ("households", "HOUSEHOLDS"),
    ("gross", "GROSS-CONSTRUCTION"),
    ("losses", "CUMULATIVE-LOSSES"),
)
# Label and unit of the values, in the order of the exact table.
FIELDS = {
    "size": ("Obyvatel na domácnost", "osob/domácnost"),
    "households": ("Domácnosti", "domácností"),
    "additional": ("Změna potřeby obydlených bytů", "bytů"),
    "gross": ("Hrubá nová výstavba", "bytů"),
}


def demand_findings(context, prefix):
    """``(original identifier, finding)`` of the housing demand findings with this prefix."""
    return [
        (original, finding)
        for finding in list(context.all_findings.values())
        if finding.get("domain") == "housing-demand"
        and (original := str(finding.get("original_id") or "")).startswith(prefix)
    ]


def _cell(context, original, usable):
    """Requirement of one scenario and profile with its evidence; a gated value stays absent."""
    cell = {
        "scenario": str(usable.get("demographic_scenario") or ""),
        "profile": str(usable.get("assumption_profile") or ""),
        "additional": _number(usable["value"]),
        "ids": {"additional": usable["id"]},
    }
    for key, suffix in SIBLING_SUFFIXES:
        name = original.removesuffix(MAIN_SUFFIX) + suffix
        sibling = context.usable_original("housing-demand", name)
        if sibling is not None and _number(sibling.get("value")) is not None:
            cell[key] = _number(sibling["value"])
            cell["ids"][key] = sibling["id"]
    return cell


def _cells(context, stock, horizon):
    """Usable cells of the published stock at exactly the horizon, and their opening year."""
    cells, opening_year = {}, None
    for original, _finding in demand_findings(context, SCENARIO_PREFIX):
        if not original.endswith(f"-HORIZON-{MAIN_SUFFIX}"):
            continue
        usable = context.usable_original("housing-demand", original)
        if (
            usable is None
            or _number(usable.get("value")) is None
            or str(usable.get("stock_scenario") or "") != stock
            or horizon is None
            or _year_from_value(usable.get("year")) != horizon
        ):
            continue
        opening_year = opening_year or usable.get("opening_year")
        cell = _cell(context, original, usable)
        cells[cell["scenario"], cell["profile"]] = cell
    return cells, opening_year


def _scenario_order(highlights, cells):
    """Scenarios with a value: first in the order of the main result, then by name."""
    known = {scenario for scenario, _profile in cells}
    listed = dict.fromkeys(
        str(row.get("demographic_scenario"))
        for row in highlights.get("reference_profile_horizon_summary") or []
        if isinstance(row, dict)
    )
    first = [name for name in listed if name in known]
    return first + sorted(known - set(first))


def housing_profile_data(context):
    """Requirement under every validated household profile at the effective horizon (#39)."""
    cached = getattr(context, "_housing_profile_data", None)
    if cached is not None:
        return cached
    highlights = context.highlights.get("housing-demand") or {}
    stock = str(highlights.get("baseline_stock_scenario") or "reference")
    published = str(highlights.get("baseline_profile") or "reference")
    preferred = str(
        highlights.get("preferred_demographic_scenario")
        or highlights.get("baseline_demographic_scenario")
        or ""
    )
    horizon = _year_from_value(context.effective_horizon)
    cells, opening_year = _cells(context, stock, horizon)
    scenarios = _scenario_order(highlights, cells)
    if scenarios and preferred not in scenarios:
        preferred = scenarios[0]
    sizes = {
        profile: cell["size"]
        for (scenario, profile), cell in cells.items()
        if scenario == preferred and "size" in cell
    }
    # Larger households first: from fewer to more required dwellings.
    profiles = sorted(sizes, key=lambda name: (-sizes[name], name != published, name))
    context._housing_profile_data = {
        "status": "available" if published in profiles else "unavailable",
        "cells": cells,
        "scenarios": scenarios,
        "profiles": profiles,
        "published": published,
        "preferred": preferred,
        "stock": stock,
        "horizon": horizon,
        "opening_year": opening_year,
    }
    return context._housing_profile_data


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


def other_profiles(data):
    """The variants shown next to the main one."""
    return [name for name in data["profiles"] if name != data["published"]]


def _parameters(context):
    return context.upstream_object("housing-demand", "parameters.json") or {}


def _yearly_change(parameters, name):
    profile = (parameters.get("profiles") or {}).get(name) or {}
    return _number((profile.get("effective_options") or {}).get(household_pace.OPTION))


def _claim(context, slug, data, cell, keys, note=""):
    """Register values of a cell; ``note`` tells apart places that show the same value."""
    scenario = scenario_label(cell["scenario"], "demography")
    profile = scenario_label(cell["profile"], "profile")
    for key in keys:
        if cell.get(key) is None:
            continue
        label, unit = FIELDS[key]
        context.add_claim(
            slug, SECTION, f"{label} – {scenario}, {profile} ({data['horizon']}){note}",
            evidence_ids=[cell["ids"][key]], value=cell[key], unit=unit, status="conditional",
        )


def _variant(parameters, data, name):
    """One variant in the text: how households change and what it means at the horizon."""
    cell = data["cells"][data["preferred"], name]
    return {
        "key": name,
        "label": scenario_label(name, "profile"),
        "main": name == data["published"],
        "change": _yearly_change(parameters, name),
        "size": cell["size"],
        "additional": cell["additional"],
    }


def _annual_occupied(context, data):
    """Occupied dwellings by year in every variant of the main demographic scenario."""
    names = {
        f"{data['preferred']}|{name}|{data['stock']}": HOUSING_PROFILE_SHORT_CS.get(name)
        or scenario_label(name, "profile")
        for name in data["profiles"]
    }
    series, opening_population = defaultdict(dict), None
    for row in context.upstream_rows("housing-demand", "demand_scenarios_annual.csv") or []:
        scenario, year = row.get("scenario_id"), _year_from_value(row.get("year"))
        if (
            scenario in names
            and year is not None
            and year <= data["horizon"]
            and row.get("status") == "conditional_scenario"
        ):
            opening_population = _number(row.get("model_opening_population"))
            series[scenario][year] = {key: _number(row.get(key)) for key in OCCUPIED}
    return names, series, opening_population


def _annual(context, slug, data):
    """Chart and table of all years; ``None`` when a variant has no annual values."""
    names, series, opening_population = _annual_occupied(context, data)
    if any(not series[name] for name in names):
        return None
    years = sorted({year for values in series.values() for year in values})
    publication_series.scenario_rows(
        context, slug, SECTION, names, series, OCCUPIED, years, file=ANNUAL_FILE
    )
    lines = [
        (label, {year: values["occupied_dwellings"] for year, values in series[name].items()
                 if values["occupied_dwellings"] is not None})
        for name, label in names.items()
    ]
    title = "Kolik obydlených bytů by bylo potřeba podle velikosti domácností"
    return {
        "chart": Markup(chart_components.line_chart(title, lines)),
        "title": title,
        "columns": [("Rok", "text"), *((label, "num") for label, _values in lines)],
        "rows": [
            [str(year), *(cz_number_or_dash(values.get(year)) for _label, values in lines)]
            for year in years
        ],
        "opening_population": opening_population,
    }


def _census(context, slug):
    """Residents per occupied dwelling in both censuses, or ``None`` when one is missing."""
    values = {}
    for year in (2011, 2021):
        name = f"HDB-BASELINE-household_pace-residents_per_occupied_dwelling_{year}"
        finding = context.usable_original("housing-demand", name)
        value = _number(finding.get("value")) if finding else None
        if value is None:
            return None
        values[year] = (value, finding["id"])
    for year, (value, evidence_id) in values.items():
        context.add_claim(
            slug, SECTION, f"Obyvatel na obydlený byt při sčítání {year}",
            evidence_ids=[evidence_id], value=value, unit="osob/byt", status="observed",
        )
    return {
        "opening": values[2011][0],
        "closing": values[2021][0],
        "evidence_ids": [evidence_id for _value, evidence_id in values.values()],
    }


def _exact_rows(context, slug, data):
    rows = []
    for scenario in data["scenarios"]:
        for name in data["profiles"]:
            cell = data["cells"].get((scenario, name))
            if not cell:
                continue
            main = " (hlavní výsledek)" if name == data["published"] else ""
            rows.append([
                scenario_label(scenario, "demography"),
                scenario_label(name, "profile") + main,
                *(_format_cell(cell.get(key), 2 if key == "size" else 0) for key in FIELDS),
            ])
            _claim(context, slug, data, cell, FIELDS, " – tabulka")
    return rows


def _household_variants(context, slug, data):
    """Values for the template. Claims are registered in the order of the section."""
    parameters = _parameters(context)
    pace = parameters.get("household_pace") or {}
    census = _census(context, slug)
    cells = {name: data["cells"][data["preferred"], name] for name in data["profiles"]}
    for name in data["profiles"]:
        _claim(context, slug, data, cells[name], ("additional",), " – vysvětlení")
    main = cells[data["published"]]
    annual = _annual(context, slug, data)
    return {
        "horizon": data["horizon"],
        "opening_year": data["opening_year"] or "výchozím roce",
        "scenario": scenario_label(data["preferred"], "demography"),
        "census": census,
        "national": pace.get("national_members_per_household"),
        "national_source": pace.get("national_source"),
        "recent_basis": pace.get("recent_pace_basis"),
        "variants": [_variant(parameters, data, name) for name in data["profiles"]],
        "population": main.get("population"),
        "annual": annual,
        "below_observed": [
            scenario_label(name, "profile")
            for name, cell in cells.items() if cell["size"] < household_pace.LOWEST_OBSERVED_SIZE
        ],
        "lowest_observed": household_pace.LOWEST_OBSERVED_SIZE,
        "rows": _exact_rows(context, slug, data),
        "export": HOUSING_PROFILE_EXPORT,
        "evidence_ids": [cell["ids"]["additional"] for cell in cells.values()]
        + (census["evidence_ids"] if census else []),
    }


def build_housing_profile_section(context, slug):
    data = housing_profile_data(context)
    page = {"section": SECTION, "anchor": ANCHOR, "available": data["status"] == "available"}
    if page["available"]:
        page |= _household_variants(context, slug, data)
    return render_body("housing_profile.html", **page)
