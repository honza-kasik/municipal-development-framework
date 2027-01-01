"""What every population scenario means for dwellings and revenue, at the end of the outlook.

The text is in ``templates/outlook_scenarios.html``.
"""

from __future__ import annotations

from municipal_framework.publication_common import (
    DOMAIN_PAGES,
    _number,
    _year_from_value,
    scenario_label,
)
from municipal_framework.publication_pages.housing_profile import housing_profile_data
from municipal_framework.publication_pages.method_checks import interpretation_boundaries
from municipal_framework.publication_parts import render_body
from municipal_framework.publication_render import (
    NBSP,
    cz_about,
    cz_about_change,
    cz_compact,
)
from municipal_framework.publication_values import defer_derived
from municipal_framework.status_rules import Value

SCENARIO_CLAIMS = "Co by znamenaly jednotlivé scénáře?"
BASELINE = "constant_population"
# field: (domain, column of the linkage, name in the claim register, unit, column of evidence)
FIELDS = {
    "population": ("demography", "demography_horizon_population", "Populace na horizontu", "osob",
                   "demography_evidence_id"),
    "dwellings": ("housing_demand", "housing_demand_additional_occupied_requirement",
                  "Změna počtu potřebných obydlených bytů", "bytů", "housing_demand_finding_id"),
    "revenue": ("fiscal", "fiscal_cumulative_demographic_effect_czk",
                "Kumulativní demografický rozdíl RUD", "CZK", "fiscal_evidence_id"),
}
REVENUE_BOUNDS = ("fiscal_cumulative_effect_lower_czk", "fiscal_cumulative_effect_upper_czk")
# Topics that may also bring people or drive them away; no calculation connects them.
NOT_LINKED = (
    ("transport", "spojení"), ("commuting", "dojížďka"), ("services", "školy, lékaři a lékárny"),
)


def _scenario_name(row):
    return scenario_label(str(row.get("scenario") or ""), "demography")


def _value(row, field):
    """A usable value of one domain in a linkage row; a pair of bounds when only they are known."""
    domain, column = FIELDS[field][:2]
    if row.get(f"{domain}_usable") is not True:
        return None
    value = _number(row.get(column))
    if value is None and field == "revenue":
        bounds = tuple(_number(row.get(name)) for name in REVENUE_BOUNDS)
        return None if None in bounds else bounds
    return value


def _claim(context, shown, field, evidence_ids):
    """Register one displayed value, or both of its bounds."""
    domain, column, label, unit, evidence = FIELDS[field]
    row, value = shown["row"], shown[field]
    label = f"{label} – scénář {shown['label']}"
    status = row.get(f"{domain}_consumption_status")
    source = f"composition:scenario_linkage:{shown['scenario']}:{domain}"
    ids = context.usable_evidence_ids([row.get(evidence)])
    evidence_ids.extend(ids)
    if isinstance(value, tuple):
        for name, bound in zip(REVENUE_BOUNDS, value, strict=True):
            context.add_claim(
                "index", SCENARIO_CLAIMS, label, value=bound, unit=unit, status=status,
                source_reference=f"{source}:{name}",
            )
        return
    exact = bool(ids) and field != "dwellings"
    context.add_claim(
        "index", SCENARIO_CLAIMS, label, evidence_ids=ids, value=value, unit=unit, status=status,
        kind="finding_value" if exact else "derived_scenario_linkage",
        source_reference="" if exact else source, numeric_check=exact,
    )


def _results(row):
    """Population, occupied dwellings and revenue of one scenario; a refused value is missing."""
    usable = row.get("demography_usable") is True
    return {
        "scenario": str(row.get("scenario") or ""), "label": _scenario_name(row),
        **{field: _value(row, field) for field in FIELDS},
        "opening": _number(row.get("demography_opening_population")) if usable else None,
        "row": row,
    }


def _baseline(context, found):
    """The unchanged population, to which the revenue of the scenarios is compared."""
    opening = next((row["opening"] for row in found if row["opening"] is not None), None)
    if opening is None or any(row["scenario"] == BASELINE for row in found):
        return None
    dwellings = None
    if "housing-demand" in context.domains:
        data = housing_profile_data(context)
        cell = data["cells"].get((BASELINE, data["published"])) or {}
        dwellings = cell.get("additional")
    return {
        "scenario": BASELINE, "label": scenario_label(BASELINE), "population": opening,
        "dwellings": dwellings, "revenue": None, "row": None,
    }


def connections(context, scoped_rows):
    """What one population scenario means for dwellings and revenue, for every scenario.

    Only the last year of the publication is compared.  ``None`` when there is no usable
    population or nothing to connect it with.  Only values of the result become claims.
    """
    horizon = _year_from_value(context.effective_horizon)
    found = [
        _results(row) for row in scoped_rows if _year_from_value(row.get("horizon_year")) == horizon
    ]
    found = [row for row in found if row["population"] is not None]
    has = {
        name: any(row[name] is not None for row in found) for name in ("dwellings", "revenue")
    }
    if horizon is None or not any(has.values()):
        return None
    baseline = _baseline(context, found)
    rows = sorted([*found, *([baseline] if baseline else [])], key=lambda row: -row["population"])
    evidence_ids = []
    for row in rows:
        for field in ("population", *(name for name in has if has[name])):
            if row[field] is not None and row["row"] is not None:
                _claim(context, row, field, evidence_ids)
    if baseline and has["dwellings"]:
        defer_derived(
            context, "index", SCENARIO_CLAIMS,
            "Změna počtu obydlených bytů při stálém počtu obyvatel", baseline["dwellings"], "bytů",
            "upstream:housing-demand:horizon_summary.csv", status=Value.CONDITIONAL,
        )
    return {"rows": rows, "horizon": horizon, "evidence_ids": evidence_ids, "has": has}


def _revenue(value):
    """Rounded money, or its range when only the bounds are known."""
    if value is None:
        return "—"
    ends = value if isinstance(value, tuple) else (value,)
    texts = [cz_compact(end, money=True, signed=True) for end in ends]
    return f"{' až '.join(dict.fromkeys(texts))}{NBSP}Kč"


def connection_table(found):
    """Columns and rounded cells of the common table of all scenarios."""
    columns = [("Scénář vývoje obyvatel", "text"), ("Obyvatelé", "num")]
    if found["has"]["dwellings"]:
        columns.append(("Obydlené byty", "num"))
    if found["has"]["revenue"]:
        columns.append(("Příjmy ze sdílených daní", "num"))
    rows = []
    for row in found["rows"]:
        cells = [row["label"], cz_about(row["population"])]
        if found["has"]["dwellings"]:
            cells.append("—" if row["dwellings"] is None else cz_about_change(row["dwellings"]))
        if found["has"]["revenue"]:
            cells.append(
                "základ srovnání" if row["row"] is None else _revenue(row["revenue"])
            )
        rows.append(cells)
    return {"columns": columns, "rows": rows}


def build_outlook_scenarios(context):
    """The end of the outlook; empty when population has nothing to be connected with."""
    found = connections(context, context.scenario_linkage)
    if found is None:
        return ""
    return render_body(
        "outlook_scenarios.html",
        found=found,
        horizon=found["horizon"],
        overview=connection_table(found),
        capacity="spatial-capacity" in context.domains,
        apart=[
            (label, f"{DOMAIN_PAGES[domain][0]}.html")
            for domain, label in NOT_LINKED if domain in context.domains
        ],
        boundaries=bool(interpretation_boundaries(context)),
    )
