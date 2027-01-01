"""The housing demand page; its text is in ``templates/housing_demand.html``."""

from __future__ import annotations

from collections import defaultdict

from markupsafe import Markup

from municipal_framework import publication_series
from municipal_framework.publication_common import (
    DOMAIN_PAGES,
    HOUSING_PROFILE_SHORT_CS,
    PublicationContext,
    _explorer_block,
    _format_cell,
    _housing_stock_loss_rate,
    _number,
    _status_label,
    _year_from_value,
    housing_scenario_catalogue,
    scenario_label,
    status_cs,
)
from municipal_framework.publication_pages.housing_answer import build_answer, occupied_charts
from municipal_framework.publication_pages.housing_construction import (
    assumes_no_loss,
    build_construction_range,
)
from municipal_framework.publication_pages.housing_profile import (
    HOUSING_PROFILE_EXPORT,
    build_housing_profile_section,
    housing_profile_data,
    main_household_change,
    other_profiles,
)
from municipal_framework.publication_pages.housing_sensitivity import (
    build_housing_sensitivity_section,
)
from municipal_framework.publication_parts import domain_page, render_body
from municipal_framework.publication_render import cz_number
from municipal_framework.publication_values import finding_or_reference, usable_number, usable_rows
from municipal_framework.status_rules import Consumption, Coverage, Value

REQUIREMENT_SECTION = "Kolik bytů bude obydlených?"
DATASET = "potreba_bydleni"
ANNUAL_FILE = "upstream:housing-demand:demand_scenarios_annual.csv"
# Label, unit and decimal places.
OPENING_FIELDS = {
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
ANNUAL_FIELDS = {
    "population": ("Počet obyvatel", "osob", 0),
    "households": ("Domácnosti", "domácností", 0),
    "occupied_dwellings": ("Obydlené byty", "bytů", 0),
    "cumulative_gross_new_construction": ("Nové byty celkem od výchozího roku", "bytů", 1),
}
CHANGE = "additional_occupied_requirement"
GROSS = "cumulative_gross_new_construction"
HORIZON_FIELDS = {
    CHANGE: ("Změna počtu potřebných obydlených bytů", "bytů"),
    GROSS: ("Kolik bytů by bylo potřeba postavit", "bytů"),
    "horizon_population": ("Konečná populace", "osob"),
    "horizon_households": ("Konečné domácnosti", "domácností"),
    "horizon_occupied_dwellings": ("Konečné obydlené byty", "bytů"),
}


def _opening(context, slug, highlights):
    """Usable census values that the model starts from."""
    values = highlights.get("baseline_observed") or {}
    statuses = highlights.get("baseline_observed_status") or {}
    rows, evidence_ids = [], []
    for key, (label, unit, digits) in OPENING_FIELDS.items():
        entry, value = statuses.get(key) or {}, usable_number(values, statuses, key)
        if value is None:
            continue
        evidence_id = entry.get("evidence_id")
        status = status_cs(entry.get("status") or Value.OBSERVED)
        rows.append([label, cz_number(value, digits), unit, status])
        evidence_ids.append(evidence_id)
        reference = f"composition:manifest.housing-demand:baseline_observed:{key}"
        context.add_claim(
            slug,
            "Výchozí stav podle sčítání",
            label,
            evidence_ids=[evidence_id] if evidence_id else [],
            value=value,
            unit=unit,
            status=entry.get("consumption_status") or Value.OBSERVED,
            source_reference="" if evidence_id else reference,
        )
    return {"rows": rows, "evidence_ids": evidence_ids}


def _scenario_id(context, row):
    highlights = context.highlights.get("housing-demand") or {}
    profile = str(highlights.get("baseline_profile") or "reference")
    stock = str(highlights.get("baseline_stock_scenario") or "reference")
    return row.get("scenario_id") or f"{row.get('demographic_scenario')}|{profile}|{stock}"


def _horizon_rows(context, highlights):
    """Usable results of the published profile that end within the horizon."""
    horizon = _year_from_value(context.effective_horizon)

    def within(row):
        year = _year_from_value(row.get("horizon_year"))
        return horizon is None or year is None or year <= horizon

    return [
        row
        for row in usable_rows(highlights.get("reference_profile_horizon_summary"))
        if within(row)
    ]


def _claim_horizon(context, slug, row, scenario, values):
    for key, (label, unit) in HORIZON_FIELDS.items():
        if values[key] is None:
            continue
        entry = (row.get("metric_status") or {}).get(key) or {}
        evidence_ids = [entry["evidence_id"]] if entry.get("evidence_id") else []
        reference = (
            "composition:manifest.housing-demand:reference_profile_horizon_summary:" + scenario
        )
        origin = finding_or_reference(
            context, evidence_ids, values[key], reference, kind="manifest_highlight"
        )
        if key == CHANGE:
            # The composition derives the change, so it is not compared with its finding.
            origin |= {
                "kind": "derived_scenario_linkage",
                "source_reference": reference,
                "numeric_check": False,
            }
        context.add_claim(
            slug,
            REQUIREMENT_SECTION,
            f"{label} – scénář {scenario} ({row.get('horizon_year')})",
            value=values[key],
            unit=unit,
            status=entry.get("consumption_status") or Consumption.CONDITIONAL,
            **origin,
        )


def _claim_other(context, slug, row, scenario, cell):
    context.add_claim(
        slug,
        REQUIREMENT_SECTION,
        "Změna počtu potřebných obydlených bytů – "
        f"{scenario_label(cell['profile'], 'profile')}, scénář {scenario} "
        f"({row.get('horizon_year')})",
        evidence_ids=[cell["ids"]["additional"]],
        value=cell["additional"],
        unit="bytů",
        status=Value.CONDITIONAL,
    )


def _requirement(context, slug, horizon_rows, horizon_label):
    """Requirement of every scenario at the horizon, also in the other household variants."""
    data = housing_profile_data(context)
    others = other_profiles(data) if data["status"] == Coverage.AVAILABLE else []
    rows, results, evidence_ids = [], [], []
    for row in horizon_rows:
        name = str(row.get("demographic_scenario") or row.get("scenario_id") or "—")
        scenario = name if name == "—" else scenario_label(name, "demography")
        statuses = {
            key: (row.get("metric_status") or {}).get(key) or {} for key in HORIZON_FIELDS
        }
        values = {key: usable_number(row, statuses, key) for key in statuses}
        evidence_ids += [entry.get("evidence_id") for entry in statuses.values()]
        cells = [data["cells"].get((name, profile)) for profile in others]
        for cell in filter(None, cells):
            _claim_other(context, slug, row, scenario, cell)
            evidence_ids.append(cell["ids"]["additional"])
        _claim_horizon(context, slug, row, scenario, values)
        results.append({
            "name": name,
            "id": _scenario_id(context, row),
            "scenario": scenario,
            "year": _year_from_value(row.get("horizon_year")),
            "occupied": values["horizon_occupied_dwellings"],
            "change": values[CHANGE],
        })
        rows.append([
            scenario + (" (hlavní)" if name == data["main"] else ""),
            _format_cell(row.get("horizon_year"), 0),
            *(
                _format_cell(values[f"horizon_{field}"], 0)
                for field in ("population", "households", "occupied_dwellings")
            ),
            _format_cell(values[CHANGE], 0),
            *(_format_cell(cell and cell["additional"], 0) for cell in cells),
            _format_cell(values[GROSS], 0),
            _status_label(row.get("consumption_status")),
        ])
    changes = [row["change"] for row in results if row["change"] is not None]
    return {
        "rows": rows,
        "results": results,
        "others": [
            HOUSING_PROFILE_SHORT_CS.get(name) or scenario_label(name, "profile")
            for name in others
        ],
        "export": HOUSING_PROFILE_EXPORT if data["status"] == Coverage.AVAILABLE else None,
        "notes": Markup(build_change_notes(context, data, changes, horizon_label)),
        "evidence_ids": [evidence_id for evidence_id in evidence_ids if evidence_id],
    }


def build_change_notes(context, data, changes, horizon):
    """How to read the main result: pressure on dwellings and the assumptions behind it (#39)."""
    available, published = data["status"] == Coverage.AVAILABLE, data["published"]
    base = data["cells"].get((data["preferred"], published)) or {}
    return render_body(
        "housing_change.html",
        negative=any(change < -0.5 for change in changes),
        opening_year=data["opening_year"],
        horizon=horizon,
        profile=scenario_label(published, "profile"),
        profile_year=data["horizon"],
        size=base.get("size") if available else None,
        loss_rate=_housing_stock_loss_rate(context, data["stock"]) if available else None,
        no_construction=any(
            abs(cell.get("gross") or 0) < 0.5
            for (_scenario, profile), cell in data["cells"].items()
            if profile == published
        ),
    )


def _annual_series(context, highlights, horizon_rows):
    """Names and annual values of the published scenarios up to the horizon."""
    profile = str(highlights.get("baseline_profile") or "reference")
    stock = str(highlights.get("baseline_stock_scenario") or "reference")
    names = {}
    for row in horizon_rows:
        scenario = row.get("demographic_scenario")
        scenario_id = _scenario_id(context, row)
        names[scenario_id] = scenario_label(str(scenario or scenario_id), "demography")
    expected = {
        "assumption_profile": profile,
        "stock_scenario": stock,
        "status": Value.CONDITIONAL_SCENARIO,
    }
    horizon = _year_from_value(context.effective_horizon)
    series = defaultdict(dict)
    for row in context.upstream_rows("housing-demand", "demand_scenarios_annual.csv") or []:
        scenario_id, year = str(row.get("scenario_id") or ""), _number(row.get("year"))
        if (
            scenario_id in names
            and all(str(row.get(key) or value) == value for key, value in expected.items())
            and None not in (year, horizon)
            and int(year) <= horizon
        ):
            series[scenario_id][int(year)] = {
                field: _number(row.get(field)) for field in ANNUAL_FIELDS
            }
    return {name: names[name] for name in sorted(series)}, series


def _annual(context, slug, names, series, evidence_ids):
    """The chart of the annual course and its exact table, or ``None`` without a value."""
    dataset = publication_series.scenario_dataset(
        names, series, ANNUAL_FIELDS, zero={GROSS},
        source=(
            "Podmíněné scénáře vývoje bydlení (vybraný profil a zásoba); "
            f"zobrazeno do roku {context.effective_horizon}"
        ),
    )
    if dataset is None:
        return None
    context.page_datasets.setdefault(slug, {})[DATASET] = dataset
    rows = publication_series.scenario_rows(
        context, slug, "Roční průběh scénářů bydlení", names, series, ANNUAL_FIELDS,
        dataset["years"], file=ANNUAL_FILE,
    )
    explorer = _explorer_block(
        context,
        slug,
        DATASET,
        dataset,
        f"Obyvatelé, domácnosti a byty podle scénářů do roku {context.effective_horizon}",
        "Scénář",
        entity_forms=("scénář", "scénáře", "scénářů"),
        evidence_ids=evidence_ids,
        source_reference=ANNUAL_FILE,
        note=(
            f"Hodnoty končí rokem {context.effective_horizon} a platí pro hlavní variantu "
            "velikosti domácností a zásoby bytů."
        ),
    )
    return {"explorer": Markup(explorer), "rows": rows}


def build_housing_demand_page(context: PublicationContext):
    slug = DOMAIN_PAGES["housing-demand"][0]
    highlights = context.highlights.get("housing-demand") or {}
    horizon_label = (
        context.effective_horizon
        or highlights.get("effective_horizon")
        or highlights.get("horizon_year")
        or "—"
    )
    horizon_rows = _horizon_rows(context, highlights)
    stock_flow = highlights.get("stock_flow_identities")
    names, series = _annual_series(context, highlights, horizon_rows)
    data = housing_profile_data(context)
    opening_year = data["opening_year"] or _year_from_value(highlights.get("opening_year"))
    # Claims are registered in the order of the page.
    requirement = _requirement(context, slug, horizon_rows, horizon_label)
    answer = Markup(
        build_answer(context, slug, requirement["results"], data["main"], opening_year)
    )
    construction = Markup(build_construction_range(context, slug))
    household_profiles = Markup(build_housing_profile_section(context, slug))
    opening = _opening(context, slug, highlights)
    return domain_page(
        context,
        "housing-demand",
        "housing_demand.html",
        "Podmíněné požadavky na bydlení podle demografických scénářů; nejde o tržní poptávku.",
        answer=answer,
        charts=occupied_charts(
            requirement["results"], series, data["main"], opening_year,
            _year_from_value(horizon_label),
        ),
        opening_year=opening_year,
        household_change=main_household_change(context, data),
        no_loss=assumes_no_loss(context),
        opening=opening,
        requirement=requirement,
        horizon_label=horizon_label,
        household_profiles=household_profiles,
        construction=construction,
        sensitivity=Markup(build_housing_sensitivity_section(context, slug)),
        catalogue=housing_scenario_catalogue(context),
        annual=_annual(context, slug, names, series, requirement["evidence_ids"]),
        stock_flow=stock_flow and {key: stock_flow.get(key) for key in ("status", "checked_rows")},
    )
