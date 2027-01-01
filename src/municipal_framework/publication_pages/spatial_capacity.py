"""The spatial capacity page; its text is in ``templates/spatial_capacity.html``."""

from __future__ import annotations

from markupsafe import Markup

from municipal_framework.publication_common import (
    DOMAIN_PAGES,
    PublicationContext,
    _area_cs,
    _capacity_static_requirement,
    _capacity_status_text,
    _capacity_unit_context_label,
    _format_cell,
    _number,
    _range_cs,
    _status_label,
    capacity_scenario_catalogue,
    cz_number_or_dash,
    scenario_label,
)
from municipal_framework.publication_pages.capacity_answer import (
    build_answer,
    build_enough,
    capacity_answer,
    capacity_chart,
    differences,
)
from municipal_framework.publication_pages.capacity_coverage import (
    build_capacity_coverage_section,
)
from municipal_framework.publication_pages.housing_construction import (
    assumes_no_loss,
    construction_range,
)
from municipal_framework.publication_parts import domain_page
from municipal_framework.publication_render import cz_number
from municipal_framework.publication_values import finding_or_reference, usable_number
from municipal_framework.status_rules import Value

SCENARIOS = ("low", "central", "high")
PROFILE = "kapacitni_scenare"
DETAILS = "Podrobné hodnoty variant"
ENOUGH, ENOUGH_ANCHOR = "Bude to stačit?", "stacilo-by-to"
GROSS = "gross_new_stock_capacity_dwellings"
EXACT = "potential_additional_dwellings"
NET_AREA = "conditional_net_residential_area_m2"
# Metrics that the model may know only as bounds, with their label in the interactive profile.
BOUNDED = {
    "additional_capacity": "Meze dodatečných bytů",
    "replacement_capacity": "Meze nahrazovací kapacity",
    "signed_net_stock_change": "Meze podepsané čisté změny zásoby",
    "unreplaced_stock_loss": "Meze nenahrazené ztráty zásoby",
    "existing_dwelling_count": "Meze stávajících bytů",
}
PROFILE_VALUES = {
    GROSS: "Hrubá nová stavební kapacita (byty)",
    NET_AREA: "Podmíněná čistá rezidenční plocha (m²)",
    EXACT: "Přesné dodatečné byty (pouze pokud dostupné)",
}
METRICS = (
    (NET_AREA, "Podmíněná čistá rezidenční plocha (m²)", "m²"),
    ("gross_theoretical_capacity_dwellings", "Hrubá teoretická kapacita (byty)", "bytů"),
    (GROSS, "Hrubá nová stavební kapacita (byty)", "bytů"),
    (EXACT, "Přesné dodatečné byty", "bytů"),
    ("additional_capacity_lower_bound", "Dolní mez dodatečných bytů", "bytů"),
    ("additional_capacity_upper_bound", "Horní mez dodatečných bytů", "bytů"),
    ("replacement_capacity_lower_bound", "Dolní mez nahrazovací kapacity", "bytů"),
    ("replacement_capacity_upper_bound", "Horní mez nahrazovací kapacity", "bytů"),
    ("signed_net_stock_change_lower_bound", "Dolní mez podepsané čisté změny", "bytů"),
    ("signed_net_stock_change_upper_bound", "Horní mez podepsané čisté změny", "bytů"),
    ("unreplaced_stock_loss_lower_bound", "Dolní mez nenahrazené ztráty", "bytů"),
    ("existing_dwelling_count_lower_bound", "Dolní mez stávajících bytů", "bytů"),
)
LINKAGE = "spatial_capacity_"
OVERLAP = "remaining_overlap_years"
REQUIREMENT = "remaining_gross_new_construction_requirement"
DELIVERABLE = "conditional_deliverable_gross_dwellings"
# Column, name in the source reference, label and unit.
COMPARED = (
    (OVERLAP, OVERLAP, "Zbývající překryv (roky)", "let"),
    (REQUIREMENT, REQUIREMENT, "Zbývající hrubý požadavek na výstavbu", "bytů"),
    (
        DELIVERABLE, f"{DELIVERABLE}_within_remaining_overlap",
        "Podmíněně dodatelné hrubé byty ve zbývajícím překryvu", "bytů",
    ),
)
COMPARABLE = "conditional_demand_comparison"
LONGER_HORIZON = (
    "srovnání není k dispozici – zdrojové srovnání se vztahuje k delšímu horizontu, "
    "než je efektivní horizont publikace"
)
COMPARISON_STATUS_CS = {
    COMPARABLE: "podmíněné srovnání je k dispozici",
    "unavailable_housing_demand_not_selected": (
        "srovnání není k dispozici – nebyl vybrán scénář potřeby bydlení"
    ),
    "unavailable_capacity_summary_rejected_or_unavailable": (
        "srovnání není k dispozici – kapacitní souhrn není použitelný"
    ),
    "unavailable_no_matching_baseline_comparison": (
        "srovnání není k dispozici – nenalezen odpovídající scénář"
    ),
    "unavailable_upstream_demand_horizon_beyond_effective_horizon": LONGER_HORIZON,
    "unavailable_comparison_upstream_demand_horizon_beyond_effective_horizon": LONGER_HORIZON,
}


def _withheld(reason):
    """Why the comparison is missing: the code and, when it is known, its Czech wording."""
    if not reason:
        return None
    code = str(reason)
    text = COMPARISON_STATUS_CS.get(code)
    if text is None and code.startswith("unavailable"):
        text = "srovnání není k dispozici (důvod v ověření)"
    if text is None and code.startswith(COMPARABLE):
        text = COMPARISON_STATUS_CS[COMPARABLE]
    return {"code": code, "reason": text}


def _assumptions(context):
    """Table rows with the assumptions of the scenarios and with the observed densities."""
    catalogue = capacity_scenario_catalogue(context)
    contexts = (":all", ":family_dominant", ":mixed_or_apartment")
    return {
        "assumptions": [
            [
                row["scenario_label"], row["parameter_label"], row["value"], row["unit"] or "—",
                _capacity_status_text(row["status"]),
            ]
            for row in catalogue.get("rows") or []
        ],
        "densities": [
            [
                _capacity_unit_context_label(row.get("parameter")),
                row.get("value") or "—",
                row.get("unit") or "—",
                _capacity_status_text(row.get("status")),
            ]
            for row in catalogue.get("density_context") or []
            if "all_eligible_cells" in str(row.get("parameter") or "")
            and str(row.get("parameter")).endswith(contexts)
        ],
    }


def _scenarios(highlights):
    """Scenarios with their usable numbers; a value that its status rejects is missing."""
    scenarios = []
    for name in SCENARIOS:
        summary = (highlights.get("scenario_summary") or {}).get(name)
        if not summary:
            continue
        statuses = (highlights.get("metric_status") or {}).get(name) or {}
        scenarios.append({
            "name": name,
            "label": scenario_label(name, "capacity"),
            "statuses": statuses,
            "values": {field: usable_number(summary, statuses, field) for field in summary},
        })
    return scenarios


def _bounds(values, metric):
    return tuple(values.get(f"{metric}_{side}_bound") for side in ("lower", "upper"))


def _metric_rows(context, slug, scenarios):
    """Every usable metric of the scenarios as a table row; returns also their evidence."""
    rows, evidence_ids = [], []
    for scenario in scenarios:
        name = scenario["label"]
        for field, label, unit in METRICS:
            value = scenario["values"].get(field)
            if value is None:
                continue
            entry = scenario["statuses"].get(field) or {}
            status = _status_label(entry.get("status"), entry.get("consumption_status"))
            rows.append([name, label, cz_number(value, 0), unit, status])
            if evidence_id := entry.get("evidence_id"):
                evidence_ids.append(evidence_id)
                context.add_claim(
                    slug, DETAILS, f"{label} – {name}",
                    evidence_ids=[evidence_id], value=value, unit=unit,
                    status=entry.get("consumption_status"),
                )
    return rows, evidence_ids


def _bars(scenarios):
    """Gross capacity and additional dwellings; bounds stay a range without a value."""
    bars = []
    for scenario in scenarios:
        name, values = scenario["label"], scenario["values"]
        lower, upper = _bounds(values, "additional_capacity")
        if values.get(GROSS) is not None:
            gross = f"{name}: hrubá nová kapacita"
            bars.append((gross, values[GROSS], None, None, Value.LIMITED, ""))
        if values.get(EXACT) is not None:
            bars.append((f"{name}: přesné dodatečné", values[EXACT], None, None, Value.EXACT, ""))
        elif lower is not None and upper is not None:
            bars.append((f"{name}: dodatečné (meze)", None, lower, upper, Value.BOUNDED, ""))
    return bars


def _summary_rows(scenarios, static):
    """One row per scenario; only the central one is compared with the requirement."""
    difference = static.get("static_difference") if static.get("comparison_available") else None
    rows = []
    for scenario in scenarios:
        def bounds(metric, values=scenario["values"]):
            return _range_cs(*(_format_cell(value, 0) for value in _bounds(values, metric)))

        rows.append([
            scenario["label"],
            _format_cell(scenario["values"].get(GROSS), 0),
            _format_cell(scenario["values"].get(EXACT), 0),
            bounds("additional_capacity"),
            bounds("replacement_capacity"),
            bounds("signed_net_stock_change"),
            bounds("existing_dwelling_count"),
            _format_cell(difference if scenario["name"] == "central" else None, 0),
        ])
    return rows


def _joint_reading(context, slug, static):
    """Capacity, deliverable dwellings and requirement that the page explains together."""
    if not static.get("available"):
        return None
    reference = str(static.get("reference_scenario") or "recent")
    compared, difference = static.get("comparison_available"), static.get("static_difference")
    deliverable, requirement = static.get(DELIVERABLE), static.get(REQUIREMENT)
    if compared and difference is not None:
        context.defer_claim(
            slug,
            DETAILS,
            "Hrubá kapacita minus požadavek (statická kapacita, střední varianta)",
            value=difference,
            unit="bytů",
            status=Value.CONDITIONAL,
            **finding_or_reference(
                context,
                context.usable_evidence_ids(static.get("difference_evidence_ids") or []),
                difference,
                f"composition:scenario_linkage:{static.get('reference_scenario')}:"
                "spatial_capacity_gross_minus_remaining_gross_requirement_dwellings",
            ),
        )
    return {
        "capacity": static["central_gross_new_stock"],
        "compared": compared and deliverable is not None and requirement is not None,
        "deliverable": deliverable,
        "requirement": requirement,
        "no_loss": assumes_no_loss(context),
        "has_range": construction_range(context) is not None,
        "scenario": scenario_label(reference, "demography"),
    }


def _claim_comparison(context, slug, row, label, values):
    """Register the compared numbers of one scenario and return their evidence."""
    evidence_ids = []
    for column, name, metric, unit in COMPARED:
        evidence_id = row.get(f"{LINKAGE}{column}_evidence_id")
        if evidence_id:
            evidence_ids.append(evidence_id)
        if values[column] is None:
            continue
        context.add_claim(
            slug,
            "Přesné srovnání s potřebou bytů od data plánu",
            f"{metric} – {label}",
            value=values[column],
            unit=unit,
            status=Value.CONDITIONAL,
            **finding_or_reference(
                context,
                context.usable_evidence_ids([evidence_id]),
                values[column],
                f"composition:scenario_linkage:{row.get('scenario') or ''}:{name}",
            ),
        )
    return evidence_ids


def _comparison(context, slug, highlights):
    """Comparison with the housing demand at the horizon of the publication, or ``None``."""
    if not highlights.get("comparison_row_count"):
        return None
    rows, evidence_ids, by_label = [], [], {}
    for row in context.scenario_linkage:
        if (
            row.get(f"{LINKAGE}demand_comparison_status") != COMPARABLE
            or str(row.get("horizon_year")) != str(context.effective_horizon)
        ):
            continue
        label = scenario_label(str(row.get("scenario") or ""), "demography")
        values = {column: _number(row.get(LINKAGE + column)) for column, *_ in COMPARED}
        by_label.setdefault(label, values)
        evidence_ids += _claim_comparison(context, slug, row, label, values)
        rows.append([
            label,
            str(row.get("horizon_year") or "—"),
            _format_cell(values[OVERLAP], 2),
            _format_cell(values[REQUIREMENT], 1),
            _format_cell(values[DELIVERABLE], 1),
            COMPARISON_STATUS_CS[COMPARABLE],
        ])
    if not rows:
        return None
    reference = scenario_label("recent", "demography")
    shown = reference if reference in by_label else rows[0][0]
    # The chart shows the same rounded numbers as the table.
    bars = [
        (label, round(by_label[shown][column], 1), None, None, "conditional", "")
        for column, label in (
            (REQUIREMENT, "Zbývající hrubý požadavek na výstavbu (byty)"),
            (DELIVERABLE, "Podmíněně dodatelné hrubé byty (byty)"),
        )
        if by_label[shown][column] is not None
    ]
    return {"rows": rows, "scenario": shown, "bars": bars, "evidence_ids": evidence_ids}


def _profile_row(scenario):
    """Values and bounds of one scenario for the interactive profile."""
    values, statuses = scenario["values"], scenario["statuses"]
    row = {}
    for field in PROFILE_VALUES:
        if values.get(field) is not None:
            entry = statuses.get(field) or {}
            row[field] = {
                "value": values[field],
                "status": entry.get("status") or Value.LIMITED,
                "evidence_id": entry.get("evidence_id") or "",
            }
    for metric in BOUNDED:
        lower, upper = _bounds(values, metric)
        if lower is None and upper is None:
            continue
        entries = [entry or {} for entry in _bounds(statuses, metric)]
        row[f"{metric}_lower_bound"] = {
            "lower": lower,
            "upper": upper,
            "status": entries[0].get("status") or entries[1].get("status") or Value.BOUNDED,
            "evidence_id": entries[0].get("evidence_id") or entries[1].get("evidence_id") or "",
        }
    return row


def _add_profile(context, slug, scenarios):
    """Store the data of the interactive profile; ``False`` when it has no metric."""
    rows = {scenario["name"]: _profile_row(scenario) for scenario in scenarios}
    labels = PROFILE_VALUES | {f"{key}_lower_bound": label for key, label in BOUNDED.items()}
    metrics = {
        field: {"label": label, "digits": 0}
        for field, label in labels.items()
        if any(field in row for row in rows.values())
    }
    if metrics:
        context.page_profiles.setdefault(slug, {})[PROFILE] = {
            "title": "Varianty kapacity podle ukazatelů",
            "unit": "byty / m²",
            "groups": list(rows),
            "group_labels": {name: scenario_label(name, "capacity") for name in SCENARIOS},
            "metrics": metrics,
            "rows": rows,
            "note": (
                "Podmíněné hodnoty; intervalové meze nejsou přesné odhady a chybějící "
                "hodnoty nejsou nulou."
            ),
        }
    return bool(metrics)


def _coverage_summary(highlights):
    coverage = highlights.get("opportunity_coverage_summary") or {}
    if coverage.get("rows") is None:
        return None
    return {
        "rows": coverage["rows"],
        "count": cz_number_or_dash(coverage.get("total_count")),
        "area": _area_cs(coverage.get("total_gross_area_m2")),
    }


def _results(context, slug, highlights):
    """Everything that needs a usable capacity. Claims keep the order of the page."""
    static = _capacity_static_requirement(context)
    scenarios = _scenarios(highlights)
    answer = capacity_answer(context)
    shown = dict.fromkeys(("answer", "fits", "enough"))
    if answer:
        shown = {
            "answer": Markup(build_answer(context, slug, answer)),
            "fits": {
                "chart": capacity_chart(answer), "central": answer["central"],
                "differences": differences(context, answer),
            },
            "enough": Markup(build_enough(context, slug, ENOUGH, ENOUGH_ANCHOR, answer)),
        }
    metrics, evidence_ids = _metric_rows(context, slug, scenarios)
    layers = context.map_data.get("layers") or []
    return {
        **shown,
        "capacity": {
            "bars": _bars(scenarios),
            "summary": _summary_rows(scenarios, static),
            "metrics": metrics,
            "evidence_ids": evidence_ids,
        },
        "joint": _joint_reading(context, slug, static),
        "coverage": Markup(build_capacity_coverage_section(context, slug)),
        "coverage_summary": _coverage_summary(highlights),
        "comparison": _comparison(context, slug, highlights),
        "horizon": context.effective_horizon,
        "has_profile": _add_profile(context, slug, scenarios),
        "profile_name": PROFILE,
        "on_map": any(layer.get("domain") == "spatial-capacity" for layer in layers),
    }


def _is_usable(highlights):
    central = highlights.get("central") or {}
    return central.get("capacity_status") not in (None, "") and any(
        central.get(field) is not None for field in (GROSS, "additional_capacity_lower_bound")
    )


def build_spatial_capacity_page(context: PublicationContext):
    highlights = context.highlights.get("spatial-capacity") or {}
    page = {
        **_assumptions(context),
        "withheld": _withheld(highlights.get("comparison_withheld_reason")),
    }
    if _is_usable(highlights):
        slug = DOMAIN_PAGES["spatial-capacity"][0]
        page |= _results(context, slug, highlights)
        summary = (
            "Kolik nových bytů by se vešlo na plochy v územním plánu a jestli by to stačilo."
        )
    else:
        reason = "nedostupné kvůli chybějící účinné geometrii plánu nebo kapacitním vstupům"
        page |= {
            "capacity": None,
            "missing": [
                [scenario_label(name, "capacity"), reason, "— (nevytváří se)"] for name in SCENARIOS
            ],
        }
        summary = "Kapacita není v tomto ověřeném běhu k dispozici; nevytváříme odhady ani mapu."
    return domain_page(context, "spatial-capacity", "spatial_capacity.html", summary, **page)
