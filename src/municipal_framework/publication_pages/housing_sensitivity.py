"""Sensitivity of the housing requirement to single assumptions.

The text of the section is in ``templates/housing_sensitivity.html``.
"""

from __future__ import annotations

import json

from municipal_framework.publication_common import _number, _year_from_value, scenario_label
from municipal_framework.publication_pages.housing_profile import (
    SCENARIO_PREFIX,
    demand_findings,
)
from municipal_framework.publication_parts import render_body
from municipal_framework.publication_render import cz_change, cz_number, cz_percent

HOUSING_SENSITIVITY_EXPORT = "data/citlivost-potreby-bytu.csv"
SECTION = "Jak výsledek závisí na dalších předpokladech?"
ANCHOR = "citlivost-bydleni"
GROUPS = {
    "dwelling_stock_replacement_rates": "Zánik bytů",
    "activation_of_unoccupied_dwellings": "Využití neobydlených bytů",
    "baseline_housing_stock_uncertainty": "Výchozí počet bytů",
    "household_size_and_occupancy_density": "Velikost domácností a obsazenost",
    "future_construction_intensity": "Tempo budoucí výstavby",
}
NO_RESULT = "výsledek není k dispozici"
REASONS = {
    "future_construction_intensity": (
        "mění jen srovnání s možnou budoucí výstavbou, potřebu bytů nemění"
    ),
}
BASELINE_FIELDS = {
    "horizon_occupied_dwellings": "occupied",
    "cumulative_gross_new_construction": "gross",
}
FACTORS = {
    "singleton_factor_2040": ("jednočlenných domácností bude o", "více", "méně", ""),
    "multi_person_size_factor_2040": ("vícečlenné domácnosti budou o", "větší", "menší", ""),
    "households_per_dwelling_factor_2040": (
        "na jeden obydlený byt připadne o", "více", "méně", " domácností"
    ),
}
# Changes below half a dwelling are shown as zero.
VISIBLE = 0.5


def _parameter(raw, parameter):
    """Value of the changed parameter, which the results may store as a JSON object."""
    if isinstance(raw, str) and raw.strip().startswith("{"):
        try:
            raw = json.loads(raw)
        except ValueError:
            return None
    return _number(raw.get(parameter) if isinstance(raw, dict) else raw)


def _opening_change(value):
    if value == 0:
        return "výchozí počet bytů se jinak nemění"
    count = abs(value)
    noun = "byt" if count == 1 else "byty" if 2 <= count <= 4 else "bytů"
    direction = "zvýší" if value > 0 else "sníží"
    return f"výchozí počet bytů se z jiných důvodů ročně {direction} o {cz_number(count, 0)} {noun}"


def _factor(parameter, value):
    if abs(value - 1) < 1e-9:
        return "domácnosti zůstanou jako při sčítání 2021"
    start, more, less, end = FACTORS[parameter]
    return f"{start} {cz_percent(abs(value - 1))} {more if value > 1 else less}{end}"


def assumption_text(parameter, value):
    """The assumption as a clause of a sentence."""
    if value is None:
        return "hodnota předpokladu není k dispozici"
    if parameter in FACTORS:
        return _factor(parameter, value)
    if parameter == "opening_net_other_per_year":
        return _opening_change(value)
    share = cz_percent(value)
    if parameter == "annual_stock_loss_rate":
        return "žádný byt nezanikne" if value == 0 else f"každý rok zanikne {share} bytů"
    if parameter == "census_vacancy_activation_share":
        if value == 0:
            return "neobydlené byty ze sčítání se nevyužijí"
        return f"využije se {share} neobydlených bytů ze sčítání"
    if parameter == "opening_2021_completions_fraction":
        return f"do výchozího počtu bytů se započte {share} bytů dokončených v roce 2021"
    if parameter == "historical_construction_factor":
        if abs(value - 1) < 1e-9:
            return "budoucí výstavba poběží stejným tempem jako v minulosti"
        return f"budoucí výstavba dosáhne {share} dosavadního tempa"
    return "jiná hodnota předpokladu"


def _row(finding):
    parameter = finding.get("parameter")
    return {
        "dimension": finding.get("sensitivity_dimension"),
        "label": finding.get("sensitivity_label"),
        "parameter": parameter,
        "value": _parameter(finding.get("parameter_value"), parameter),
        "base": _parameter(finding.get("base_parameter_value"), parameter),
        "scenario": finding.get("demographic_scenario"),
        "profile": finding.get("assumption_profile"),
        "stock": finding.get("stock_scenario"),
        "ids": {},
        "reasons": {},
    }


def _rows(context, horizon):
    """One row per changed assumption; a missing result keeps the reason why."""
    rows = {}
    for original, finding in demand_findings(context, "HDB-SENSITIVITY-"):
        key = "occupied" if original.endswith("-OCCUPIED-DELTA") else "gross"
        name = (finding.get("sensitivity_dimension"), finding.get("sensitivity_label"))
        row = rows.setdefault(name, _row(finding))
        usable = context.usable_original("housing-demand", original)
        if usable is None:
            row["reasons"][key] = "neověřeno"
        elif horizon is None or _year_from_value(finding.get("year")) != horizon:
            row["reasons"][key] = "mimo zobrazený horizont"
        elif _number(usable.get("value")) is None:
            row["reasons"][key] = REASONS.get(row["dimension"], NO_RESULT)
        else:
            row[key] = _number(usable["value"])
            row["ids"][key] = usable["id"]
    order = {name: place for place, name in enumerate(GROUPS)}
    return sorted(rows.values(), key=lambda row: (
        order.get(row["dimension"], len(order)), str(row["parameter"]), row["value"] or 0
    ))


def _baseline(context, row, horizon):
    """Results of the scenario that the sensitivities change, with their evidence."""
    baseline = {}
    scenario_id = f"{row['scenario']}|{row['profile']}|{row['stock']}"
    for original, finding in demand_findings(context, SCENARIO_PREFIX):
        key = BASELINE_FIELDS.get(finding.get("field"))
        if key is None or str(finding.get("scenario_id") or "") != scenario_id:
            continue
        item = context.usable_original("housing-demand", original)
        if (
            item is not None
            and _number(item.get("value")) is not None
            and _year_from_value(item.get("year")) == horizon
        ):
            baseline[key] = (_number(item["value"]), item["id"])
    return baseline


def housing_sensitivity_data(context):
    cached = getattr(context, "_housing_sensitivity_data", None)
    if cached is not None:
        return cached
    horizon = _year_from_value(context.effective_horizon)
    rows = _rows(context, horizon)
    context._housing_sensitivity_data = {
        "status": "available" if any(row["ids"] for row in rows) else "unavailable",
        "rows": rows,
        "baseline": _baseline(context, rows[0], horizon) if rows else {},
        "horizon": horizon,
    }
    return context._housing_sensitivity_data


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


def _group(row):
    return GROUPS.get(row["dimension"], "Jiný předpoklad")


def _changed(row):
    return assumption_text(row["parameter"], row["value"])


def _table_row(row):
    def change(key):
        if key in row:
            return cz_change(row[key])
        return f"nelze určit ({row['reasons'].get(key, NO_RESULT)})"

    same = row["value"] is not None and row["value"] == row["base"]
    return [
        f"{_group(row)} (výchozí: {assumption_text(row['parameter'], row['base'])})",
        _changed(row).capitalize()
        + (" (stejně jako výchozí; kontrolní výpočet)" if same else ""),
        change("occupied"),
        change("gross"),
    ]


def _claim_rows(context, slug, data):
    def claim(label, value, evidence_id):
        context.add_claim(
            slug, SECTION, f"{label} ({data['horizon']})", evidence_ids=[evidence_id],
            value=value, unit="bytů", status="conditional",
        )

    for row in data["rows"]:
        for key, what in (
            ("occupied", "změna obydlených bytů"), ("gross", "změna hrubé nové výstavby")
        ):
            if key in row:
                claim(f"{_group(row)} – {_changed(row)} – {what}", row[key], row["ids"][key])
    if len(data["baseline"]) == len(BASELINE_FIELDS):
        for key, what in (("occupied", "obydlené byty"), ("gross", "hrubá nová výstavba")):
            claim(f"Výchozí výsledek citlivostí – {what}", *data["baseline"][key])


def _is_visible(row, key):
    return abs(row.get(key) or 0) >= VISIBLE


def _strongest(rows, key):
    """The assumption that changes this result the most, or ``None`` without a change."""
    row = max(
        (row for row in rows if _is_visible(row, key)), key=lambda row: abs(row[key]), default=None
    )
    return row and {"assumption": _changed(row), "value": row[key]}


def _sensitivities(context, slug, data):
    rows, baseline = data["rows"], data["baseline"]
    _claim_rows(context, slug, data)
    bars = [
        (f"{_changed(row).capitalize()} – {what}", row[key])
        for row in rows
        for key, what in (("occupied", "obydlené byty"), ("gross", "hrubá výstavba"))
        if _is_visible(row, key)
    ]
    return {
        "horizon": data["horizon"],
        "scenario": scenario_label(rows[0]["scenario"], "demography"),
        "profile": scenario_label(rows[0]["profile"], "profile"),
        "baseline": {key: value for key, (value, _id) in baseline.items()}
        if len(baseline) == len(BASELINE_FIELDS)
        else None,
        "strongest": {key: _strongest(rows, key) for key in ("gross", "occupied")},
        "quiet_losses": [
            cz_percent(row["value"])
            for row in rows
            if row["parameter"] == "annual_stock_loss_rate"
            and (row["value"] or 0) > 0
            and "gross" in row
            and not _is_visible(row, "gross")
        ],
        "bars": bars,
        "scale": max((abs(value) for _label, value in bars), default=0),
        "without_effect": sum(
            not _is_visible(row, "occupied") and not _is_visible(row, "gross") for row in rows
        ),
        "rows": [_table_row(row) for row in rows],
        "export": HOUSING_SENSITIVITY_EXPORT,
        "evidence_ids": [evidence_id for row in rows for evidence_id in row["ids"].values()],
    }


def build_housing_sensitivity_section(context, slug):
    data = housing_sensitivity_data(context)
    page = {"section": SECTION, "anchor": ANCHOR, "available": data["status"] == "available"}
    if page["available"]:
        page |= _sensitivities(context, slug, data)
    return render_body("housing_sensitivity.html", **page)
