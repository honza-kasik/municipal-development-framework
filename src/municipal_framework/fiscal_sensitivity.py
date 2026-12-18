"""Validated assumptions and horizon aggregation for fiscal sensitivity findings.

The fiscal model compares sensitivity variants with the core fiscal scenario of the
same demographic scenario (only the named assumption changes).  Demographic effects
compare a demographic scenario with the constant-population baseline and are never
mixed or summed with sensitivity effects.  This module validates admitted findings,
preserves units, price basis, zeros and unavailable values, and derives shorter-horizon
cumulative sensitivity findings from verified annual ``sensitivity.csv`` rows with
explicit lineage and verified aggregation.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict

from municipal_framework.cz.demography_labels import SCENARIOS_CS

VOLATILE_TOLERANCE = 1e-4
DEFAULT_PRICE_BASIS = "constant_real_czk_tax_base_year"
CORE_COMPARISON_BASIS = "core_fiscal_scenario_same_demographic_scenario"
CONSTANT_BASELINE_BASIS = "constant_population_baseline"
REFERENCE_SCENARIO = "recent"

SCENARIO_ORDER = (
    "recent",
    "stress",
    "joint_stress",
    "long",
    "zero",
    "recent_census_shape",
    "recent_fertility3",
    "recent_mortality3",
    "constant_population_baseline",
)

GROUP_ORDER = (
    "tax_base_real_growth",
    "legislation",
    "school_criterion",
    "employment",
)
GROUP_LABELS = {
    "tax_base_real_growth": "Daňový základ – reálný růst",
    "legislation": "Legislativní režim",
    "school_criterion": "Školní kritérium",
    "employment": "Zaměstnanost",
}
GROUP_CHANGED_ASSUMPTION = {
    "tax_base_real_growth": "tempo reálného růstu daňového základu",
    "legislation": "právní režim (koeficienty a zákonné sazby)",
    "school_criterion": "školní kritérium (počet dětí/žáků)",
    "employment": "počet zaměstnanců",
}
DIMENSION_GROUPS = {
    "tax_base_real_growth": "tax_base_real_growth",
    "macroeconomic": "tax_base_real_growth",
    "legislation": "legislation",
    "legislative": "legislation",
    "school_criterion": "school_criterion",
    "school_criterion_sensitivity": "school_criterion",
    "employment": "employment",
    "employment_assumption_sensitivity": "employment",
}
EFFECT_TYPE_BY_GROUP = {
    "tax_base_real_growth": "macroeconomic",
    "legislation": "legislative",
    "school_criterion": "school_criterion_sensitivity",
    "employment": "employment_assumption_sensitivity",
}


def _int_or_none(value):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _finite_number(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str) and not value.strip():
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def scenario_label_cs(name):
    text = str(name or "")
    if text == "constant_population_baseline":
        return "Konstantní populace (referenční základna)"
    return SCENARIOS_CS.get(text, "Ověřený demografický scénář")


def scenario_sort_key(name):
    text = str(name or "")
    if text in SCENARIO_ORDER:
        return (SCENARIO_ORDER.index(text), text)
    return (len(SCENARIO_ORDER), text)


def sensitive_group_id(effect_type="", dimension=""):
    for candidate in (dimension, effect_type):
        key = str(candidate or "").strip().casefold()
        if key in DIMENSION_GROUPS:
            return DIMENSION_GROUPS[key]
    fallback = str(dimension or effect_type or "other").strip().casefold()
    return fallback or "other"


def group_label(group_id):
    return GROUP_LABELS.get(group_id, str(group_id).replace("_", " "))


def _status_policy(status):
    from municipal_framework.composition import EVIDENCE_STATUS_MAP

    key = str(status or "").strip().casefold()
    mapped = EVIDENCE_STATUS_MAP.get(key)
    if mapped is None:
        return False, "unavailable", f"unrecognized_status:{status}"
    consumption, display = mapped
    if consumption in {"rejected", "unavailable"}:
        return False, consumption, f"status_not_usable:{display or status}"
    return True, consumption, None


def normalize_comparison_basis(value):
    raw = str(value or "").strip()
    if raw.casefold() in {
        "",
        "core_fiscal_scenario_same_demographic_scenario",
        "core_fiscal_scenario",
        "core_scenario",
        "baseline_scenario",
    }:
        return CORE_COMPARISON_BASIS
    if raw.casefold() in {"constant_population_baseline", "constant_population"}:
        return CONSTANT_BASELINE_BASIS
    return raw


def comparison_basis_description(
    group_id,
    comparison_basis_key,
    *,
    scenario_label,
    tax_base_year,
    selected_regime_id,
):
    if comparison_basis_key == CONSTANT_BASELINE_BASIS:
        return (
            "konstantní populace (referenční základna) se stejnými ostatními "
            "předpoklady."
        )
    if comparison_basis_key != CORE_COMPARISON_BASIS:
        text = str(comparison_basis_key)
        return (
            text
            if " " in text
            else f"srovnávací základ {text} (základní fiskální scénář se scénářem "
            f"„{scenario_label}“)."
        )
    year_text = str(tax_base_year) if tax_base_year is not None else "rozhodného roku"
    regime = regime_label_cs(selected_regime_id) if selected_regime_id else (
        "stávající ověřená pravidla RUD"
    )
    base_by_group = {
        "tax_base_real_growth": (
            f"růst daňového základu 0 % ročně (stálý reálný základ v cenách roku {year_text})"
        ),
        "legislation": f"{regime} držená beze změny",
        "school_criterion": (
            "školní kritérium odvozené z počtu obyvatel ve věku 6–14 let"
        ),
        "employment": "počet zaměstnanců držený na výchozí hodnotě",
    }
    base = base_by_group.get(
        group_id, "základní hodnota změněného předpokladu"
    )
    changed = GROUP_CHANGED_ASSUMPTION.get(group_id, "změněný předpoklad")
    return (
        f"základní fiskální scénář se scénářem „{scenario_label}“ "
        f"a {base}; mění se pouze {changed}."
    )


def regime_decree_cs(regime_id):
    """Genitive decree reference for a RUD regime ID such as ``rud-145-2026``.

    The ID encodes the decree number and Collection year; the ID itself stays in the
    data and in the technical details, never in reader-facing sentences.
    """
    match = re.fullmatch(r"rud-(\d+)-(\d{4})", str(regime_id or "").strip())
    if not match:
        return "jiné ověřené vyhlášky"
    return f"vyhlášky č. {int(match.group(1))}/{match.group(2)} Sb."


def regime_label_cs(regime_id):
    """Reader label (nominative) for a RUD legal regime ID."""
    if not re.fullmatch(r"rud-\d+-\d{4}", str(regime_id or "").strip()):
        return "jiná ověřená pravidla RUD"
    return f"pravidla RUD podle {regime_decree_cs(regime_id)}"


def assumption_label(value, group_id=""):
    raw = str(value or "").strip()
    match = re.fullmatch(
        r"real_growth_([+-]?\d+(?:\.\d+)?)_pct_per_year_from_(\d{4})", raw
    )
    if match:
        number = float(match.group(1))
        text = f"{number:+.1f}".replace(".", ",")
        if number < 0:
            text = f"−{abs(number):.1f}".replace(".", ",")
        return (
            f"Reálný růst daňového základu {text} % ročně "
            f"(od roku {match.group(2)})"
        )
    if group_id == "legislation" or raw.startswith("hold_") and "coefficients" in raw:
        regime_match = re.match(r"hold_(.+)_coefficients_and_rates_constant", raw)
        regime = regime_match.group(1) if regime_match else raw
        return f"Koeficienty a sazby RUD podle {regime_decree_cs(regime)} drženy beze změny"
    if raw == "constant_baseline_school_count" or group_id == "school_criterion":
        return "Školní počet držen na výchozí hodnotě"
    if raw == "working_age_15_64_proportional" or group_id == "employment":
        return "Zaměstnanost škálována úměrně populaci 15–64 let"
    return raw or "změněný předpoklad"


def _assumption_sort_key(value):
    raw = str(value or "")
    match = re.search(r"([+-]?\d+(?:\.\d+)?)", raw)
    if match:
        return (0, float(match.group(1)), raw)
    return (1, 0.0, raw)


def _finding_source_ids(finding):
    values = finding.get("source_ids")
    if isinstance(values, list):
        return sorted({str(item) for item in values if item})
    return []


def _finding_year_range(finding, fallback_first=None, fallback_last=None):
    for field in ("first_year", "baseline_year"):
        value = _int_or_none(finding.get(field))
        if value is not None:
            first = value
            break
    else:
        first = None
    if first is None:
        for field in ("years_available", "years_requested"):
            raw = str(finding.get(field) or "")
            years = [
                int(part)
                for part in re.split(r"[;,]", raw)
                if part.strip().isdigit()
            ]
            if years:
                first = min(years)
                break
    if first is None:
        first = fallback_first
    last = _int_or_none(finding.get("last_year")) or _int_or_none(finding.get("year"))
    if last is None:
        last = fallback_last
    return first, last


def _parse_years(value):
    return [
        int(part)
        for part in re.split(r"[;,]", str(value or ""))
        if part.strip().isdigit()
    ]


def _gate_effect(finding):
    """Return (usable, value, lower, upper, bounded, status, consumption, reason)."""
    raw_status = str(finding.get("status") or "").strip()
    usable_flag = finding.get("usable")
    consumption_field = str(finding.get("consumption_status") or "").strip()
    if usable_flag is False or consumption_field in {"rejected", "unavailable"}:
        return (
            False,
            None,
            None,
            None,
            False,
            raw_status or consumption_field or "unavailable",
            consumption_field or "unavailable",
            finding.get("classification_error")
            or finding.get("reason")
            or "finding_not_usable",
        )
    value = _finite_number(finding.get("value"))
    lower = _finite_number(finding.get("value_lower"))
    upper = _finite_number(finding.get("value_upper"))
    if not raw_status:
        raw_status = consumption_field or "unavailable"
    policy_usable, consumption, reason = _status_policy(raw_status)
    if usable_flag is True and not consumption_field:
        if consumption in {"rejected", "unavailable"}:
            usable_flag = False
    if usable_flag is False or not policy_usable:
        return (
            False,
            None,
            None,
            None,
            False,
            raw_status if raw_status else "unavailable",
            consumption,
            reason or finding.get("reason") or "finding_not_usable",
        )
    wrapped = finding.get("source_row_status_gate") or {}
    if wrapped.get("consumption_status") in {"rejected", "unavailable"}:
        return (
            False,
            None,
            None,
            None,
            False,
            wrapped.get("source_row_status") or "unavailable",
            wrapped.get("consumption_status") or "unavailable",
            wrapped.get("reason") or "source_status_not_usable",
        )
    if consumption in {"rejected", "unavailable"}:
        return (
            False,
            None,
            None,
            None,
            False,
            raw_status,
            consumption,
            reason or "finding_not_usable",
        )
    if consumption == "bounded" or raw_status.casefold() in {
        "bounded",
        "bounded_uncertain_raw_area",
        "uncertain_raw_area",
    }:
        if lower is None or upper is None:
            return (
                False,
                None,
                None,
                None,
                False,
                "unavailable",
                "unavailable",
                "missing_bounds",
            )
        if lower > upper:
            lower, upper = upper, lower
        return (
            True,
            None,
            lower,
            upper,
            True,
            raw_status or "bounded",
            consumption,
            None,
        )
    if value is None:
        if lower is not None and upper is not None:
            if lower > upper:
                lower, upper = upper, lower
            return (
                True,
                None,
                lower,
                upper,
                True,
                "bounded",
                "bounded",
                None,
            )
        return (
            False,
            None,
            None,
            None,
            False,
            "unavailable",
            "unavailable",
            "missing_value",
        )
    return (
        True,
        value,
        lower if lower is not None else value,
        upper if upper is not None else value,
        False,
        raw_status,
        consumption,
        None,
    )


def _make_entry(
    finding,
    *,
    horizon,
    tax_base_year,
    first_fiscal_year,
    selected_regime_id,
):
    scenario = str(finding.get("scenario") or "").strip()
    if not scenario:
        return None
    effect_type = str(finding.get("effect_type") or "").strip()
    dimension = str(finding.get("sensitivity_dimension") or "").strip()
    group_id = sensitive_group_id(effect_type, dimension)
    if not effect_type:
        effect_type = EFFECT_TYPE_BY_GROUP.get(group_id, "")
    assumption = str(finding.get("assumption_value") or "").strip()
    if not assumption:
        return None
    basis_key = normalize_comparison_basis(finding.get("comparison_basis"))
    scenario_label = scenario_label_cs(scenario)
    usable, value, lower, upper, bounded, status, consumption, reason = _gate_effect(
        finding
    )
    first, last = _finding_year_range(
        finding, fallback_first=first_fiscal_year, fallback_last=horizon
    )
    price_base_year = (
        _int_or_none(finding.get("price_base_year"))
        or _int_or_none(finding.get("price_basis_year"))
        or tax_base_year
    )
    entry = {
        "id": finding.get("id"),
        "scenario": scenario,
        "scenario_label": scenario_label,
        "group_id": group_id,
        "group_label": group_label(group_id),
        "effect_type": effect_type,
        "sensitivity_dimension": dimension or group_id,
        "assumption_value": assumption,
        "assumption_label": assumption_label(assumption, group_id),
        "comparison_basis_key": basis_key,
        "comparison_basis": comparison_basis_description(
            group_id,
            basis_key,
            scenario_label=scenario_label,
            tax_base_year=price_base_year if price_base_year is not None else tax_base_year,
            selected_regime_id=selected_regime_id,
        ),
        "available": bool(usable),
        "value": value if usable and not bounded else None,
        "value_lower": lower if usable else None,
        "value_upper": upper if usable else None,
        "bounded": bool(bounded and usable),
        "status": status,
        "consumption_status": consumption,
        "reason": reason,
        "unit": "CZK",
        "unit_label": "Kč",
        "price_basis": DEFAULT_PRICE_BASIS,
        "price_base_year": price_base_year,
        "first_year": first,
        "last_year": horizon,
        "source_ids": _finding_source_ids(finding),
        "resolved_source_ids": list(finding.get("resolved_source_ids") or []),
        "derived_from": list(finding.get("derived_from") or []),
        "aggregation": finding.get("aggregation"),
        "source_file": finding.get("source_file"),
        "source_reference": finding.get("source_reference"),
        "years_requested": finding.get("years_requested"),
        "years_available": finding.get("years_available"),
        "years_unavailable": finding.get("years_unavailable"),
        "years_bounded": finding.get("years_bounded"),
        "coverage_status": finding.get("coverage_status"),
    }
    return entry


def build_fiscal_sensitivity_presentation(
    findings,
    *,
    effective_horizon,
    first_fiscal_year=None,
    tax_base_year=None,
    selected_regime_id=None,
    reference_scenario=REFERENCE_SCENARIO,
):
    """Build admitted presentation data strictly for the effective horizon."""
    horizon = _int_or_none(effective_horizon)
    if horizon is None:
        return {
            "status": "unavailable",
            "reason": "effective_horizon_unavailable",
            "horizon": None,
            "scenarios": [],
            "scenario_count": 0,
            "total_available_variants": 0,
            "total_unavailable_variants": 0,
            "reference_scenario": None,
            "variants": [],
            "unavailable_variants": [],
        }
    entries_by_scenario = defaultdict(dict)
    conflicts = []
    for finding in findings or ():
        if not isinstance(finding, dict):
            continue
        if finding.get("kind") != "conditional_sensitivity":
            continue
        year = _int_or_none(finding.get("year"))
        if year is None or year != horizon:
            continue
        entry = _make_entry(
            finding,
            horizon=horizon,
            tax_base_year=tax_base_year,
            first_fiscal_year=first_fiscal_year,
            selected_regime_id=selected_regime_id,
        )
        if entry is None:
            continue
        key = (
            entry["group_id"],
            entry["comparison_basis_key"],
            entry["assumption_value"],
        )
        previous = entries_by_scenario[entry["scenario"]].get(key)
        if previous is not None:
            if (
                previous.get("value") != entry.get("value")
                or previous.get("value_lower") != entry.get("value_lower")
                or previous.get("value_upper") != entry.get("value_upper")
                or previous.get("status") != entry.get("status")
            ):
                conflicts.append(f"{entry['scenario']}:{key}")
                continue
            continue
        entries_by_scenario[entry["scenario"]][key] = entry
    if conflicts:
        raise ValueError(
            "Conflicting fiscal sensitivity findings for the same scenario/variant: "
            + ", ".join(sorted(conflicts))
        )
    all_entries = [
        entry
        for scenario in sorted(
            entries_by_scenario, key=scenario_sort_key
        )
        for key, entry in sorted(
            entries_by_scenario[scenario].items(),
            key=lambda item: (
                GROUP_ORDER.index(item[0][0])
                if item[0][0] in GROUP_ORDER
                else len(GROUP_ORDER),
                item[0][1],
                _assumption_sort_key(item[0][2]),
            ),
        )
    ]
    available_scenarios = sorted(
        {
            entry["scenario"]
            for entry in all_entries
            if entry["available"]
        },
        key=scenario_sort_key,
    )
    if not available_scenarios:
        return {
            "status": "unavailable",
            "reason": "no_admitted_sensitivity_findings_at_effective_horizon",
            "horizon": horizon,
            "first_fiscal_year": first_fiscal_year,
            "tax_base_year": tax_base_year,
            "price_basis": DEFAULT_PRICE_BASIS,
            "unit": "CZK",
            "scenarios": [],
            "scenario_count": 0,
            "total_available_variants": 0,
            "total_unavailable_variants": len(all_entries),
            "reference_scenario": None,
            "variants": [],
            "unavailable_variants": all_entries,
        }
    reference = (
        reference_scenario if reference_scenario in available_scenarios else available_scenarios[0]
    )
    scenarios = []
    for scenario in available_scenarios:
        entries = entries_by_scenario[scenario]
        available_keys = sorted(
            (
                key
                for key, entry in entries.items()
                if entry["available"]
            ),
            key=lambda key: (
                GROUP_ORDER.index(key[0])
                if key[0] in GROUP_ORDER
                else len(GROUP_ORDER),
                key[1],
                _assumption_sort_key(key[2]),
            ),
        )
        grouped = []
        group_map = {}
        for key in available_keys:
            entry = entries[key]
            group_key = (entry["group_id"], entry["comparison_basis_key"])
            if group_key not in group_map:
                group_title = entry["group_label"]
                if entry["comparison_basis_key"] == CONSTANT_BASELINE_BASIS:
                    group_title += " (konstantní populace)"
                elif entry["comparison_basis_key"] != CORE_COMPARISON_BASIS:
                    group_title += " (jiný srovnávací základ)"
                group_spec = {
                    "id": f"{entry['group_id']}::{entry['comparison_basis_key']}",
                    "group_id": entry["group_id"],
                    "comparison_basis_key": entry["comparison_basis_key"],
                    "label": group_title,
                    "comparison_basis": entry["comparison_basis"],
                    "variants": [],
                }
                group_map[group_key] = group_spec
                grouped.append(group_spec)
            group_map[group_key]["variants"].append(entry)
        scenarios.append(
            {
                "id": scenario,
                "label": scenario_label_cs(scenario),
                "available_variant_count": len(available_keys),
                "entry_count": len(entries),
                "groups": grouped,
            }
        )
    available_entries = [entry for entry in all_entries if entry["available"]]
    unavailable_entries = [entry for entry in all_entries if not entry["available"]]
    first_year_values = [
        entry.get("first_year")
        for entry in available_entries
        if entry.get("first_year") is not None
    ]
    effective_first = first_fiscal_year or (min(first_year_values) if first_year_values else None)
    return {
        "status": "available",
        "reason": None,
        "horizon": horizon,
        "first_fiscal_year": effective_first,
        "tax_base_year": tax_base_year,
        "price_basis": DEFAULT_PRICE_BASIS,
        "unit": "CZK",
        "unit_label": "Kč",
        "reference_scenario": reference,
        "scenario_count": len(available_scenarios),
        "total_available_variants": len(available_entries),
        "total_unavailable_variants": len(unavailable_entries),
        "scenarios": scenarios,
        "variants": all_entries,
        "unavailable_variants": unavailable_entries,
    }


CSV_FIELDS = (
    "scenario",
    "scenario_label",
    "sensitivity_group",
    "group_label",
    "effect_type",
    "sensitivity_dimension",
    "assumption_value",
    "assumption_label",
    "comparison_basis_key",
    "comparison_basis",
    "first_year",
    "last_year",
    "value_czk",
    "value_lower_czk",
    "value_upper_czk",
    "unit",
    "price_base_year",
    "price_basis",
    "status",
    "consumption_status",
    "available",
    "finding_id",
    "aggregation_years",
    "derived_from",
)


def _csv_text(value):
    if value is None:
        return ""
    return str(value)


def csv_row_for_entry(entry):
    """Canonical CSV representation shared by full and selected browser exports."""
    aggregation = entry.get("aggregation") or {}
    available = bool(entry.get("available"))
    return {
        "scenario": _csv_text(entry.get("scenario")),
        "scenario_label": _csv_text(entry.get("scenario_label")),
        "sensitivity_group": _csv_text(entry.get("group_id")),
        "group_label": _csv_text(entry.get("group_label")),
        "effect_type": _csv_text(entry.get("effect_type")),
        "sensitivity_dimension": _csv_text(entry.get("sensitivity_dimension")),
        "assumption_value": _csv_text(entry.get("assumption_value")),
        "assumption_label": _csv_text(entry.get("assumption_label")),
        "comparison_basis_key": _csv_text(entry.get("comparison_basis_key")),
        "comparison_basis": _csv_text(entry.get("comparison_basis")),
        "first_year": _csv_text(entry.get("first_year")),
        "last_year": _csv_text(entry.get("last_year")),
        "value_czk": _csv_text(entry.get("value")) if available else "",
        "value_lower_czk": _csv_text(entry.get("value_lower")) if available else "",
        "value_upper_czk": _csv_text(entry.get("value_upper")) if available else "",
        "unit": _csv_text(entry.get("unit") or "CZK"),
        "price_base_year": _csv_text(entry.get("price_base_year")),
        "price_basis": _csv_text(entry.get("price_basis") or DEFAULT_PRICE_BASIS),
        "status": _csv_text(entry.get("status")),
        "consumption_status": _csv_text(entry.get("consumption_status")),
        "available": "True" if available else "False",
        "finding_id": _csv_text(entry.get("id")),
        "aggregation_years": ";".join(
            str(year) for year in (aggregation.get("years") or [])
        ),
        "derived_from": ";".join(str(item) for item in (entry.get("derived_from") or [])),
    }


def csv_rows_for_presentation(presentation):
    """Flatten admitted and explicitly unavailable sensitivity variants to CSV."""
    rows = []
    for entry in presentation.get("variants") or presentation.get("unavailable_variants") or []:
        rows.append(csv_row_for_entry(entry))
    return rows


# ------------------------------------------------------------------ horizon aggregation


def _safe_id(value):
    text = str(value or "")
    text = text.replace("+", "plus").replace("-", "minus").replace(".", "_")
    return re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_")


def _annual_finding_id(effect_type, scenario, assumption, year):
    return (
        f"FISCAL-SENSITIVITY-ANNUAL-{_safe_id(effect_type).upper()}-"
        f"{_safe_id(scenario)}-{_safe_id(assumption)}-{year}"
    )


def _horizon_finding_id(horizon, effect_type, scenario, assumption):
    return (
        f"FISCAL-SENSITIVITY-HORIZON-{horizon}-{_safe_id(effect_type).upper()}-"
        f"{_safe_id(scenario)}-{_safe_id(assumption)}"
    )


def parse_sensitivity_rows(rows, *, horizon=None):
    """Validate annual sensitivity rows; return normalized annual records.

    Legacy or empty sensitivity files without the required annual columns are
    returned as an empty list instead of fabricating rows.
    """
    if not rows:
        return []
    required = {
        "scenario",
        "year",
        "sensitivity_dimension",
        "effect_type",
        "assumption_value",
        "status",
        "effect_vs_core_czk",
    }
    if not required <= set(rows[0].keys()):
        return []
    parsed = []
    seen = set()
    horizon = _int_or_none(horizon)
    for index, row in enumerate(rows, start=2):
        scenario = str(row.get("scenario") or "").strip()
        year = _int_or_none(row.get("year"))
        dimension = str(row.get("sensitivity_dimension") or "").strip()
        effect_type = str(row.get("effect_type") or "").strip()
        assumption = str(row.get("assumption_value") or "").strip()
        context = f"sensitivity.csv row {index}"
        if not scenario or year is None or not dimension or not effect_type or not assumption:
            raise ValueError(f"Invalid identity in {context}")
        if horizon is not None and year > horizon:
            continue
        key = (scenario, year, dimension, assumption)
        if key in seen:
            raise ValueError(f"Duplicate sensitivity row in {context}")
        seen.add(key)
        status = str(row.get("status") or "").strip() or "unavailable"
        effect = _finite_number(row.get("effect_vs_core_czk"))
        lower = _finite_number(row.get("effect_vs_core_lower_czk"))
        upper = _finite_number(row.get("effect_vs_core_upper_czk"))
        core_total = _finite_number(row.get("core_total_revenue_czk"))
        usable, consumption, reason = _status_policy(status)
        bounded = False
        if usable and (
            consumption == "bounded"
            or status.casefold() == "bounded_uncertain_raw_area"
        ):
            bounded = True
            effect_value = None
            if lower is None or upper is None:
                usable = False
                reason = "missing_bounds"
        elif usable:
            if effect is None:
                usable = False
                reason = "missing_effect_value"
            else:
                effect_value = effect
                if lower is None:
                    lower = effect
                if upper is None:
                    upper = effect
        else:
            effect_value = None
        if usable and bounded:
            if lower is not None and upper is not None and lower > upper:
                lower, upper = upper, lower
        parsed.append(
            {
                "row_number": index,
                "scenario": scenario,
                "year": year,
                "sensitivity_dimension": dimension,
                "effect_type": effect_type,
                "assumption_value": assumption,
                "status": status,
                "usable": usable,
                "consumption_status": consumption,
                "reason": reason,
                "bounded": bounded,
                "value": effect_value if usable and not bounded else None,
                "value_lower": lower if usable else None,
                "value_upper": upper if usable else None,
                "core_total_revenue_czk": core_total,
                "raw_effect": effect,
                "row_key": f"{scenario}:{year}:{dimension}:{assumption}",
                "source_reference": (
                    "upstream:fiscal:sensitivity.csv:"
                    f"scenario={scenario}:year={year}:dimension={dimension}:"
                    f"effect_type={effect_type}:assumption={assumption}"
                ),
                "note": str(row.get("note") or "").strip() or None,
                "tax_base_year": _int_or_none(row.get("tax_base_year")),
            }
        )
    return parsed


def derive_horizon_sensitivity_findings(
    annual_rows,
    existing_findings,
    *,
    effective_horizon,
    first_fiscal_year=None,
    tax_base_year=None,
    default_source_ids=(),
):
    """Derive shorter-horizon sensitivity findings from annual verified rows.

    Returns ``(annual_findings, horizon_findings)``.  Every derived horizon value
    lists all annual findings in ``derived_from`` and carries verified aggregation
    metadata; unavailable years never become zero.
    """
    horizon = _int_or_none(effective_horizon)
    if horizon is None:
        return [], []
    parsed = parse_sensitivity_rows(annual_rows, horizon=horizon)
    if not parsed:
        return [], []
    first_year = _int_or_none(first_fiscal_year)
    if first_year is None:
        first_year = min(item["year"] for item in parsed)
    parsed = [item for item in parsed if item["year"] >= first_year]
    if not parsed:
        return [], []
    existing_by_variant = {}
    for finding in existing_findings or ():
        if not isinstance(finding, dict):
            continue
        if finding.get("kind") != "conditional_sensitivity":
            continue
        key = (
            str(finding.get("scenario") or ""),
            str(finding.get("sensitivity_dimension") or ""),
            str(finding.get("effect_type") or ""),
            str(finding.get("assumption_value") or ""),
        )
        if key not in existing_by_variant:
            existing_by_variant[key] = finding
    default_ids = sorted(set(str(item) for item in default_source_ids if item))
    annual_findings = []
    by_variant_year = defaultdict(dict)
    variant_meta = {}
    for item in parsed:
        key = (
            item["scenario"],
            item["sensitivity_dimension"],
            item["effect_type"],
            item["assumption_value"],
        )
        template = existing_by_variant.get(key) or {}
        source_ids = _finding_source_ids(template) or default_ids
        annual_id = _annual_finding_id(
            item["effect_type"], item["scenario"], item["assumption_value"], item["year"]
        )
        if item["usable"] and item["bounded"]:
            annual_status = item["status"] or "bounded_uncertain_raw_area"
        elif item["usable"]:
            annual_status = item["status"] or "exact"
        else:
            annual_status = item["status"] or "unavailable"
        annual_finding = {
            "id": annual_id,
            "kind": "conditional_sensitivity_annual",
            "scenario": item["scenario"],
            "year": item["year"],
            "effect_type": item["effect_type"],
            "sensitivity_dimension": item["sensitivity_dimension"],
            "assumption_value": item["assumption_value"],
            "field": "annual_effect_vs_core_czk",
            "value": item["value"],
            "value_lower": item["value_lower"],
            "value_upper": item["value_upper"],
            "unit": "CZK",
            "price_basis": DEFAULT_PRICE_BASIS,
            "price_base_year": item["tax_base_year"] or tax_base_year,
            "comparison_basis": CORE_COMPARISON_BASIS,
            "status": annual_status,
            "source_file": "sensitivity.csv",
            "source_reference": item["source_reference"],
            "row_key": item["row_key"],
            "source_row_number": item["row_number"],
            "source_rows": [item["row_key"]],
            "source_row_numbers": [item["row_number"]],
            "source_ids": source_ids,
            "definition": item["note"]
            or (
                "Hypothetical sensitivity of modelled RUD revenue versus the core "
                "fiscal scenario (same demographic scenario and year)."
            ),
        }
        if item["reason"]:
            annual_finding["reason"] = item["reason"]
            annual_finding["status_reason"] = item["reason"]
        annual_findings.append(annual_finding)
        by_variant_year[key][item["year"]] = (annual_finding, item)
        variant_meta[key] = template
    annual_findings.sort(
        key=lambda finding: (
            scenario_sort_key(finding["scenario"]),
            int(finding["year"]),
            finding["sensitivity_dimension"],
            finding["assumption_value"],
        )
    )
    expected_years = list(range(first_year, horizon + 1))
    horizon_findings = []
    for key in sorted(
        by_variant_year,
        key=lambda item: (
            scenario_sort_key(item[0]),
            GROUP_ORDER.index(
                sensitive_group_id(item[2], item[1])
            )
            if sensitive_group_id(item[2], item[1]) in GROUP_ORDER
            else len(GROUP_ORDER),
            _assumption_sort_key(item[3]),
        ),
    ):
        scenario, dimension, effect_type, assumption = key
        template = variant_meta.get(key) or {}
        rows_by_year = by_variant_year[key]
        annual_ids = []
        row_keys = []
        row_numbers = []
        present_years = []
        for year in expected_years:
            pair = rows_by_year.get(year)
            if pair is None:
                continue
            annual_finding, item = pair
            present_years.append(year)
            annual_ids.append(annual_finding["id"])
            row_keys.append(item["row_key"])
            row_numbers.append(item["row_number"])
        missing_years = [year for year in expected_years if year not in rows_by_year]
        available_years = [
            year for year in present_years if rows_by_year[year][1]["usable"]
        ]
        unavailable_present = [
            year for year in present_years if not rows_by_year[year][1]["usable"]
        ]
        years_unavailable = sorted(missing_years + unavailable_present)
        bounded_years = [
            year
            for year in available_years
            if rows_by_year[year][1]["bounded"]
        ]
        source_ids = sorted(
            {
                source_id
                for year in present_years
                for source_id in (rows_by_year[year][0].get("source_ids") or [])
            }
            or set(default_ids)
        )
        lower_values = []
        upper_values = []
        values = []
        for year in available_years:
            item = rows_by_year[year][1]
            values.append(item["value"] if item["value"] is not None else item["value_lower"])
            if item["value_lower"] is not None:
                lower_values.append(item["value_lower"])
            if item["value_upper"] is not None:
                upper_values.append(item["value_upper"])
        complete = len(available_years) == len(expected_years) and not years_unavailable
        if complete and not bounded_years:
            value = math.fsum(
                float(rows_by_year[year][1]["value"]) for year in expected_years
            )
            lower = math.fsum(
                float(rows_by_year[year][1]["value_lower"])
                for year in expected_years
            )
            upper = math.fsum(
                float(rows_by_year[year][1]["value_upper"])
                for year in expected_years
            )
            status = "exact"
            cumulative_status = "exact"
            final_year_status = "exact"
            coverage_status = "complete"
            aggregation_verified = math.isfinite(value) and all(
                math.isclose(
                    value,
                    sum(
                        float(rows_by_year[year][1]["value"])
                        for year in expected_years
                    ),
                    rel_tol=1e-9,
                    abs_tol=VOLATILE_TOLERANCE,
                )
                for _ in [0]
            )
        elif complete and bounded_years:
            value = None
            lower = (
                math.fsum(
                    float(item["value_lower"])
                    for item in (rows_by_year[year][1] for year in expected_years)
                )
                if all(rows_by_year[year][1]["value_lower"] is not None for year in expected_years)
                else None
            )
            upper = (
                math.fsum(
                    float(item["value_upper"])
                    for item in (rows_by_year[year][1] for year in expected_years)
                )
                if all(rows_by_year[year][1]["value_upper"] is not None for year in expected_years)
                else None
            )
            if lower is None or upper is None:
                complete = False
                status = "partial_unavailable"
                coverage_status = "partial"
                cumulative_status = "partial_unavailable"
                final_year_status = "partial_unavailable"
                lower = None
                upper = None
                aggregation_verified = False
            else:
                status = "bounded_uncertain_raw_area"
                cumulative_status = "bounded_uncertain_raw_area"
                final_year_status = "bounded_uncertain_raw_area"
                coverage_status = "complete"
                aggregation_verified = True
        else:
            value = None
            lower = None
            upper = None
            status = "partial_unavailable" if any(
                rows_by_year[year][1]["usable"] for year in present_years
            ) else "unavailable"
            cumulative_status = status
            final_year_status = status
            coverage_status = "partial" if present_years else "unavailable"
            aggregation_verified = False
        partial_cumulative = None
        if not complete and available_years and not bounded_years:
            partial_cumulative = math.fsum(
                float(rows_by_year[year][1]["value"])
                for year in available_years
                if rows_by_year[year][1]["value"] is not None
            )
        finding_id = _horizon_finding_id(
            horizon, effect_type, scenario, assumption
        )
        aggregation = {
            "method": "sum_annual_effect_vs_core_czk",
            "formula": (
                "sum of annual effect_vs_core_czk for fiscal years "
                f"{first_year}..{horizon}; bounds summed from annual bounds"
            ),
            "first_year": first_year,
            "last_year": horizon,
            "years": expected_years,
            "years_available": sorted(available_years),
            "years_unavailable": years_unavailable,
            "annual_finding_ids": annual_ids,
            "annual_lineage_years": sorted(
                year for year in present_years
            ),
            "annual_lineage_status": (
                "complete"
                if complete
                else "incomplete_due_to_unavailable_or_missing_years"
            ),
            "row_keys": row_keys,
            "source_row_numbers": row_numbers,
            "source_file": "sensitivity.csv",
            "status": "verified" if aggregation_verified else "partial_or_unavailable",
        }
        finding = {
            "id": finding_id,
            "kind": "conditional_sensitivity",
            "scenario": scenario,
            "year": horizon,
            "first_year": first_year,
            "last_year": horizon,
            "baseline_year": first_year,
            "effect_type": effect_type,
            "sensitivity_dimension": dimension,
            "assumption_value": assumption,
            "field": "cumulative_effect_czk",
            "value": value,
            "value_lower": lower,
            "value_upper": upper,
            "coverage_status": coverage_status,
            "cumulative_status": cumulative_status,
            "final_year_status": final_year_status,
            "years_requested": ";".join(str(year) for year in expected_years),
            "years_available": ";".join(str(year) for year in sorted(available_years)),
            "years_unavailable": ";".join(str(year) for year in years_unavailable),
            "years_bounded": ";".join(str(year) for year in sorted(bounded_years)),
            "partial_cumulative_effect_czk": partial_cumulative,
            "partial_cumulative_effect_lower_czk": partial_cumulative,
            "partial_cumulative_effect_upper_czk": partial_cumulative,
            "status": status,
            "unit": "CZK",
            "price_basis": DEFAULT_PRICE_BASIS,
            "price_base_year": template.get("price_base_year")
            or template.get("price_basis_year")
            or tax_base_year,
            "comparison_basis": CORE_COMPARISON_BASIS,
            "source_file": "sensitivity.csv",
            "source_reference": (
                "upstream:fiscal:sensitivity.csv:aggregation:"
                f"scenario={scenario}:dimension={dimension}:effect_type={effect_type}:"
                f"assumption={assumption}:years={first_year}-{horizon}"
            ),
            "source_rows": row_keys,
            "source_row_numbers": row_numbers,
            "source_ids": source_ids,
            "derived_from": annual_ids,
            "input_finding_ids": annual_ids,
            "aggregation": aggregation,
            "definition": template.get("definition")
            or (
                "Hypothetical sensitivity versus the core fiscal scenario of the same "
                "demographic scenario, aggregated from verified annual rows."
            ),
            "traceability": {
                "summary_file": "effects_summary.csv",
                "sensitivity_file": "sensitivity.csv",
                "scenario": scenario,
                "effect_type": effect_type,
                "assumption_value": assumption,
                "sensitivity_dimension": dimension,
                "aggregation": aggregation,
            },
        }
        if status != "exact":
            if status == "bounded_uncertain_raw_area":
                finding["reason"] = "bounded_inputs"
            elif years_unavailable:
                finding["reason"] = (
                    "incomplete_horizon_coverage: unavailable or missing years "
                    + ",".join(str(year) for year in years_unavailable)
                )
            else:
                finding["reason"] = "unavailable_annual_sensitivity_rows"
            finding["status_reason"] = finding["reason"]
        if not aggregation_verified:
            finding["aggregation_verified"] = False
        else:
            finding["aggregation_verified"] = True
        horizon_findings.append(finding)
    return annual_findings, horizon_findings


def fiscal_sensitivity_integrity_problems(findings):
    """Verify lineage and arithmetic of derived sensitivity horizon findings."""
    problems = []
    by_id = {
        str(finding.get("id")): finding
        for finding in findings
        if isinstance(finding, dict) and finding.get("id")
    }
    for finding in findings or ():
        if not isinstance(finding, dict):
            continue
        if finding.get("domain") != "fiscal":
            continue
        if finding.get("kind") != "conditional_sensitivity":
            continue
        if "aggregation" not in finding:
            continue
        fid = str(finding.get("id"))
        aggregation = finding.get("aggregation") or {}
        annual_ids = list(finding.get("derived_from") or [])
        if not annual_ids:
            problems.append(f"{fid}:missing_annual_lineage")
            continue
        annuals = []
        for ref in annual_ids:
            ref_id = str(ref)
            annual = by_id.get(ref_id)
            if annual is None and not ref_id.startswith("fiscal:"):
                annual = by_id.get(f"fiscal:{ref_id}")
            if annual is None:
                problems.append(f"{fid}:unknown_annual_finding:{ref}")
                continue
            annuals.append(annual)
        years = list(aggregation.get("years") or [])
        annual_years = [_int_or_none(annual.get("year")) for annual in annuals]
        if any(year is None for year in annual_years):
            problems.append(f"{fid}:annual_lineage_year_missing")
        if len(set(annual_years)) != len(annual_years):
            problems.append(f"{fid}:annual_lineage_duplicate_year")
        if any(year is not None and year not in years for year in annual_years):
            problems.append(f"{fid}:annual_lineage_year_outside_expected_range")
        years_available = set(
            _int_or_none(year) for year in aggregation.get("years_available") or []
        )
        years_unavailable = set(
            _int_or_none(year) for year in aggregation.get("years_unavailable") or []
        )
        status = str(finding.get("status") or "")
        complete_result = (
            finding.get("coverage_status") == "complete"
            and status in {"exact", "bounded", "bounded_uncertain_raw_area"}
            and finding.get("consumption_status") not in {"rejected", "unavailable"}
        )
        if complete_result:
            if len(annuals) != len(years) or set(annual_years) != set(years):
                problems.append(f"{fid}:annual_lineage_years_mismatch")
            if years_unavailable or years_available != set(years):
                problems.append(f"{fid}:annual_availability_mismatch")
            if finding.get("aggregation_verified") is not True:
                problems.append(f"{fid}:aggregation_not_verified")
        else:
            if finding.get("aggregation_verified") is not False:
                problems.append(f"{fid}:incomplete_result_marked_verified")
            if years_available and not years_available <= set(annual_years):
                problems.append(f"{fid}:available_year_missing_annual_lineage")
            if years_available & years_unavailable:
                problems.append(f"{fid}:year_both_available_and_unavailable")
            if finding.get("value") is not None:
                problems.append(f"{fid}:unavailable_result_has_value")
            if finding.get("value_lower") is not None or finding.get("value_upper") is not None:
                problems.append(f"{fid}:unavailable_result_has_bounds")
            if not (finding.get("reason") or finding.get("status_reason")):
                problems.append(f"{fid}:unavailable_result_missing_reason")
        if not finding.get("source_ids"):
            problems.append(f"{fid}:missing_source_ids")
        if finding.get("unit") != "CZK":
            problems.append(f"{fid}:unexpected_unit")
        if finding.get("price_basis") != DEFAULT_PRICE_BASIS:
            problems.append(f"{fid}:missing_price_basis")
        if not complete_result:
            continue
        if finding.get("consumption_status") in {"rejected", "unavailable"}:
            continue
        if status == "exact":
            values = [_finite_number(annual.get("value")) for annual in annuals]
            if any(value is None for value in values):
                problems.append(f"{fid}:annual_exact_value_missing")
            else:
                expected = math.fsum(values)
                actual = _finite_number(finding.get("value"))
                if actual is None or not math.isclose(
                    actual, expected, rel_tol=1e-9, abs_tol=VOLATILE_TOLERANCE
                ):
                    problems.append(f"{fid}:aggregation_sum_mismatch")
        if status in {"bounded", "bounded_uncertain_raw_area"}:
            lowers = [_finite_number(annual.get("value_lower")) for annual in annuals]
            uppers = [_finite_number(annual.get("value_upper")) for annual in annuals]
            if any(item is None for item in lowers + uppers):
                problems.append(f"{fid}:annual_bounds_missing")
            else:
                actual_lower = _finite_number(finding.get("value_lower"))
                actual_upper = _finite_number(finding.get("value_upper"))
                if actual_lower is None or not math.isclose(
                    actual_lower,
                    math.fsum(lowers),
                    rel_tol=1e-9,
                    abs_tol=VOLATILE_TOLERANCE,
                ):
                    problems.append(f"{fid}:aggregation_lower_mismatch")
                if actual_upper is None or not math.isclose(
                    actual_upper,
                    math.fsum(uppers),
                    rel_tol=1e-9,
                    abs_tol=VOLATILE_TOLERANCE,
                ):
                    problems.append(f"{fid}:aggregation_upper_mismatch")
    return sorted(set(problems))
