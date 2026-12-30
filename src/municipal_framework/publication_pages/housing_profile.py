"""Housing requirement by household profile; the text is in ``templates/housing_profile.html``."""

from __future__ import annotations

from municipal_framework.publication_common import (
    HOUSING_PROFILE_SHORT_CS,
    _format_cell,
    _number,
    _year_from_value,
    scenario_label,
)
from municipal_framework.publication_parts import render_body
from municipal_framework.publication_render import cz_number, cz_percent

HOUSING_PROFILE_EXPORT = "data/potreba-bytu-podle-domacnosti.csv"
SECTION = "Kolik bytů by bylo potřeba, kdyby se domácnosti zmenšovaly?"
ANCHOR = "velikost-domacnosti"
SMALLER = "declining_household_size"
SCENARIO_PREFIX = "HDB-SCENARIO-"
MAIN_SUFFIX = "ADDITIONAL-OCCUPIED"
SIBLING_SUFFIXES = (
    ("size", "PERSONS-PER-HOUSEHOLD"),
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
    # Larger households first: the slider runs from fewer to more required dwellings.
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


def _factor_texts(options):
    """How a profile differs from the census, one text per changed factor."""
    texts = []
    for key, text in (
        ("singleton_factor_2040", "o {percent} {more} jednočlenných domácností"),
        ("multi_person_size_factor_2040", "velikost vícečlenných domácností o {percent} {larger}"),
        (
            "households_per_dwelling_factor_2040",
            "o {percent} {more} domácností na jeden obydlený byt",
        ),
    ):
        factor = _number(options.get(key))
        if factor is None or abs(factor - 1) < 1e-9:
            continue
        texts.append(text.format(
            percent=cz_percent(abs(factor - 1)),
            more="více" if factor > 1 else "méně",
            larger="větší" if factor > 1 else "menší",
        ))
    return texts


def _explanation(context, name, horizon):
    params = context.upstream_object("housing-demand", "parameters.json") or {}
    specs = params.get("profiles") if isinstance(params.get("profiles"), dict) else {}
    texts = _factor_texts((specs.get(name) or {}).get("effective_options") or {})
    if not texts:
        return "struktura domácností zůstává stejná jako při sčítání 2021"
    return f"v roce {horizon} {', '.join(texts)} než při sčítání 2021"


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


def _profile(context, data, name):
    """One step of the slider: the change in every scenario under this profile."""
    cell = data["cells"][data["preferred"], name]
    label = scenario_label(name, "profile")
    others = {scenario: data["cells"].get((scenario, name)) for scenario in data["scenarios"]}
    return {
        "label": label,
        "short": HOUSING_PROFILE_SHORT_CS.get(name) or label,
        "size": cell["size"],
        "step": f"{cz_number(cell['size'], 2)} · {label}",
        "additional": cell["additional"],
        "explanation": _explanation(context, name, data["horizon"]),
        "bars": [
            (scenario_label(scenario, "demography"), other["additional"] if other else None)
            for scenario, other in others.items()
        ],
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


def _household_profiles(context, slug, data):
    """Values for the template. Claims are registered in the order of the section."""
    published, names = data["published"], data["profiles"]
    cells = {name: data["cells"][data["preferred"], name] for name in names}
    smaller = SMALLER if SMALLER in names else names[-1]
    for name in dict.fromkeys((published, smaller)):
        _claim(context, slug, data, cells[name], ("size", "additional"))
    for name in names:
        _claim(context, slug, data, cells[name], ("additional",), " – posuvník")
    shown = [cell for cell in data["cells"].values() if cell["profile"] in names]
    profiles = [_profile(context, data, name) for name in names]
    return {
        "horizon": data["horizon"],
        "opening_year": data["opening_year"] or "výchozím roce",
        "scenario": scenario_label(data["preferred"], "demography"),
        "base": cells[published],
        "smaller": cells[smaller] if smaller != published else None,
        "profiles": profiles,
        "published_index": names.index(published),
        "scale": max(abs(cell["additional"]) for cell in shown),
        "rows": _exact_rows(context, slug, data),
        "assumptions": [
            [
                profile["label"],
                cz_number(profile["size"], 2),
                profile["explanation"][:1].upper() + profile["explanation"][1:],
            ]
            for profile in profiles
        ],
        "export": HOUSING_PROFILE_EXPORT,
        "evidence_ids": [cell["ids"]["additional"] for cell in shown],
    }


def build_housing_profile_section(context, slug):
    data = housing_profile_data(context)
    page = {"section": SECTION, "anchor": ANCHOR, "available": data["status"] == "available"}
    if page["available"]:
        page |= _household_profiles(context, slug, data)
        context.housing_profile_script = True
    return render_body("housing_profile.html", **page)
