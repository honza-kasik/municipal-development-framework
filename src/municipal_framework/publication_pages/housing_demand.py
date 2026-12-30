"""The housing demand page of a composed website."""

# ruff: noqa: E501

from __future__ import annotations

import html
import json
import math
from collections import defaultdict

from municipal_framework import (
    chart_components,
)
from municipal_framework.publication_common import (
    DOMAIN_PAGES,
    HOUSING_PROFILE_SHORT_CS,
    PublicationContext,
    _caveat_box,
    _evidence_note,
    _exact_values,
    _explorer_block,
    _format_cell,
    _housing_stock_loss_rate,
    _method_note,
    _number,
    _scenario_glossary_link,
    _scope_box,
    _section,
    _status_label,
    _unavailable_note,
    _value_bars,
    _year_from_value,
    housing_scenario_catalogue,
    scenario_label,
    status_cs,
    table_html,
)
from municipal_framework.publication_edition_interactive import _variant
from municipal_framework.publication_render import cz_number
from municipal_framework.publication_values import matches_findings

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
                numeric_ok = matches_findings(context, ids_for, value)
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
