"""Validated age composition for conditional demographic scenarios.

This module is the shared analytical boundary for ``projection_groups.csv`` used by
composition evidence and publication. It keeps the source rows authoritative: aggregate
``sex=all`` rows are consumed once, male/female rows are used only for validation,
overlapping age groups are never added together, zero stays zero and missing/rejected or
unrecognized-status values stay unusable. Derived values and changes preserve the
limitations, reasons and complete input lineage of their inputs.

The module contains no presentation or file-system side effects. Publication code and
checks share the same catalogue, selection, overlap and aggregation helpers.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict

from municipal_framework.cz.demography_labels import SCENARIOS_CS

TOLERANCE = 1e-4

POLICY_GROUPS = {
    "children_0_2": (0, 3, None, "Děti 0–2 roky", "0–2"),
    "preschool_3_5": (3, 6, None, "Děti 3–5 let", "3–5"),
    "school_6_14": (6, 15, None, "Školní věk 6–14 let", "6–14"),
    "adolescents_15_19": (15, 20, None, "Mladiství 15–19 let", "15–19"),
    "young_adults_20_34": (20, 35, None, "Mladí dospělí 20–34 let", "20–34"),
    "women_15_49": (15, 50, "female", "Ženy 15–49 let", "ženy 15–49"),
    "working_age_15_64": (15, 65, None, "Obyvatelé 15–64 let", "15–64"),
    "age_65_plus": (65, 101, None, "Senioři 65+", "65+"),
    "age_75_plus": (75, 101, None, "Obyvatelé 75+", "75+"),
    "age_85_plus": (85, 101, None, "Obyvatelé 85+", "85+"),
    "total": (0, 101, None, "Celkem", "celkem"),
}
FIVE_GROUPS = {
    f"{age}_{age + 4}": (age, age + 5, None, f"{age}–{age + 4} let", f"{age}–{age + 4}")
    for age in range(0, 100, 5)
}
FIVE_GROUPS["100_plus"] = (100, 101, None, "100 a více let", "100+")

MAIN_GROUPS = ("children_0_14", "working_age_15_64", "age_65_plus")
CHANGE_GROUP_IDS = (
    "children_0_14",
    "school_6_14",
    "working_age_15_64",
    "age_65_plus",
    "age_85_plus",
    "total",
)
SCENARIO_ORDER = (
    "recent",
    "stress",
    "joint_stress",
    "long",
    "zero",
    "recent_census_shape",
    "recent_fertility3",
    "recent_mortality3",
)
REFERENCE_SCENARIO = "recent"
REFERENCE_DATE_SUFFIX = "-12-31"
DERIVED_COMPONENTS = ("children_0_2", "preschool_3_5", "school_6_14")
FIVE_CHILDREN_COMPONENTS = ("0_4", "5_9", "10_14")
ALIGNED_FIVE_GROUPS = {
    "adolescents_15_19": ("15_19",),
    "young_adults_20_34": ("20_24", "25_29", "30_34"),
    "working_age_15_64": (
        "15_19",
        "20_24",
        "25_29",
        "30_34",
        "35_39",
        "40_44",
        "45_49",
        "50_54",
        "55_59",
        "60_64",
    ),
    "age_65_plus": (
        "65_69",
        "70_74",
        "75_79",
        "80_84",
        "85_89",
        "90_94",
        "95_99",
        "100_plus",
    ),
    "age_75_plus": (
        "75_79",
        "80_84",
        "85_89",
        "90_94",
        "95_99",
        "100_plus",
    ),
    "age_85_plus": ("85_89", "90_94", "95_99", "100_plus"),
    "total": tuple(FIVE_GROUPS),
}
# Verified demography source records that feed the cohort projection. Only keys
# actually present (and verified) in the upstream source manifest are attached.
FIXED_PROJECTION_SOURCE_IDS = (
    "OBY02E",
    "OBY02B",
    "OBY03DHVD",
    "OBY04BOR",
    "OBY04BCR",
    "OBY03",
    "OBY06A",
    "ql_csu_population_age",
    "mos_territories",
    "mos_indicators",
    "csu_municipality_orp",
)


def _group(
    group_id,
    *,
    label,
    short_label,
    low,
    high,
    sex="all",
    resolution,
    section,
    derived=False,
    source_group=None,
    components=(),
):
    age_range = (
        "všechny věky"
        if low == 0 and high == 101
        else (f"{low}+" if high == 101 else f"{low}–{high - 1}")
    )
    return {
        "id": group_id,
        "label": label,
        "short_label": short_label,
        "age_range": age_range,
        "age_low": low,
        "age_high": high,
        "sex": sex,
        "resolution": resolution,
        "section": section,
        "derived": derived,
        "source_group": source_group or group_id,
        "components": tuple(components),
    }


def _build_catalog():
    entries = [
        _group(
            "children_0_14",
            label="Děti 0–14 let",
            short_label="0–14",
            low=0,
            high=15,
            resolution="derived",
            section="main",
            derived=True,
            components=DERIVED_COMPONENTS,
        ),
        _group(
            "working_age_15_64",
            label="Obyvatelé 15–64 let",
            short_label="15–64",
            low=15,
            high=65,
            resolution="policy",
            section="main",
            source_group="working_age_15_64",
        ),
        _group(
            "age_65_plus",
            label="Senioři 65+",
            short_label="65+",
            low=65,
            high=101,
            resolution="policy",
            section="main",
            source_group="age_65_plus",
        ),
    ]
    seen = {entry["id"] for entry in entries}
    for group_id, (low, high, sex, label, short_label) in POLICY_GROUPS.items():
        if group_id in seen:
            continue
        entries.append(
            _group(
                group_id,
                label=label,
                short_label=short_label,
                low=low,
                high=high,
                sex=sex or "all",
                resolution="policy",
                section="policy",
                source_group=group_id,
            )
        )
        seen.add(group_id)
    for group_id, (low, high, _sex, label, short_label) in FIVE_GROUPS.items():
        entries.append(
            _group(
                group_id,
                label=label,
                short_label=short_label,
                low=low,
                high=high,
                resolution="five_year",
                section="five_year",
                source_group=group_id,
            )
        )
    return entries


CATALOG = _build_catalog()
CATALOG_BY_ID = {entry["id"]: entry for entry in CATALOG}
CATALOG_ORDER = {entry["id"]: index for index, entry in enumerate(CATALOG)}


def scenario_label_cs(name):
    text = str(name or "")
    return SCENARIOS_CS.get(text, "Ověřený demografický scénář")


def scenario_sort_key(name):
    text = str(name or "")
    if text in SCENARIO_ORDER:
        return (SCENARIO_ORDER.index(text), text)
    return (len(SCENARIO_ORDER), text)


def groups_overlap(first, second):
    """Whether two catalogue groups share any age (and therefore cannot be added)."""
    a = CATALOG_BY_ID.get(first) or first
    b = CATALOG_BY_ID.get(second) or second
    if not isinstance(a, dict) or not isinstance(b, dict):
        return False
    return max(int(a["age_low"]), int(b["age_low"])) < min(
        int(a["age_high"]), int(b["age_high"])
    )


def overlap_pairs(group_ids):
    selected = list(dict.fromkeys(str(group_id) for group_id in group_ids))
    pairs = []
    for index, first in enumerate(selected):
        for second in selected[index + 1 :]:
            if groups_overlap(first, second):
                pairs.append((first, second))
    return pairs


def select_age_groups(
    selected_ids, available_ids=None, *, default=None, maximum=None
):
    """Deterministic selection from actual available catalogue options."""
    available = list(available_ids) if available_ids is not None else [
        entry["id"] for entry in CATALOG
    ]
    available_set = set(available)
    if selected_ids is None:
        selected_ids = default if default is not None else MAIN_GROUPS
    result = []
    for raw in selected_ids:
        group_id = str(raw)
        if group_id in available_set and group_id not in result:
            result.append(group_id)
    if maximum is not None and len(result) > maximum:
        result = result[:maximum]
    return result


def _horizon_year(value):
    if value is None:
        return None
    try:
        return int(str(value)[:4])
    except (TypeError, ValueError):
        return None


def _parse_reference_date(value, context):
    text = str(value or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        raise ValueError(f"Invalid reference_date for {context}: {value!r}")
    if not text.endswith(REFERENCE_DATE_SUFFIX):
        raise ValueError(
            f"Age composition reference_date must be YYYY-12-31 for {context}: {value!r}"
        )
    year = int(text[:4])
    if year < 1900 or year > 2200:
        raise ValueError(f"Implausible reference_date year for {context}: {value!r}")
    return text, year


def _parse_number(value, context, *, allow_blank=True):
    if value is None or str(value).strip() == "":
        if allow_blank:
            return None
        raise ValueError(f"Missing numeric value for {context}")
    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"Invalid numeric value for {context}: {value!r}") from error
    if not math.isfinite(number):
        raise ValueError(f"Non-finite numeric value for {context}: {value!r}")
    if number < 0:
        raise ValueError(f"Negative population for {context}: {value!r}")
    return number


def _normalize_status(value):
    text = str(value or "").strip()
    return text or "conditional_scenario"


def _status_policy(status):
    """Use the composition consumption policy as the single status authority."""
    from municipal_framework.composition import EVIDENCE_STATUS_MAP

    key = str(status or "").strip().casefold()
    mapped = EVIDENCE_STATUS_MAP.get(key)
    if mapped is None:
        return False, "unavailable", f"unrecognized_status:{status}"
    consumption, display = mapped
    if consumption in {"rejected", "unavailable"}:
        return False, consumption, f"status_not_usable:{display or status}"
    return True, consumption, None


def _unusable_status(status):
    return not _status_policy(status)[0]


def projection_source_lineage(
    verified_sources, scenario_parameters=None, scenarios=()
):
    """Build actual source-record lineage from the verified demography manifest.

    Only keys present in ``verified_sources`` are returned; no synthetic source IDs are
    created. MOS calendar-year records are selected from the opening/calibration window
    and each scenario's documented migration origin years.
    """
    manifest = verified_sources if isinstance(verified_sources, dict) else {}
    keys = set(manifest)
    fixed = [key for key in FIXED_PROJECTION_SOURCE_IDS if key in keys]
    mos_years = sorted(
        int(match.group(1))
        for key in keys
        if (match := re.fullmatch(r"mos_(\d{4})", str(key)))
    )
    parameters = scenario_parameters if isinstance(scenario_parameters, dict) else {}
    opening_year = _int_or_none(parameters.get("opening_year"))
    recent_years = (
        set(range(opening_year - 4, opening_year + 1))
        if opening_year is not None
        else set(mos_years)
    )
    scenario_parameters_map = parameters.get("scenarios") or {}

    def ids_for(years):
        chosen = set(fixed)
        for year in sorted(set(years)):
            key = f"mos_{year}"
            if key in keys:
                chosen.add(key)
        if not any(key.startswith("mos_") and re.fullmatch(r"mos_\d{4}", key) for key in chosen):
            # If the manifest has MOS years but no matching window, keep only actual
            # available records rather than inventing identifiers.
            for year in mos_years:
                chosen.add(f"mos_{year}")
        return sorted(chosen)

    default = ids_for(recent_years)
    by_scenario = {}
    requested = set(scenarios) | set(scenario_parameters_map)
    for scenario in requested:
        origins = (scenario_parameters_map.get(scenario) or {}).get("migration_origins") or {}
        years = set(recent_years if opening_year is not None else [])
        for field in ("arrivals_years", "departures_years"):
            years.update(
                int(year)
                for year in origins.get(field) or ()
                if str(year).isdigit()
            )
        if opening_year is None and not origins:
            years.update(mos_years)
        by_scenario[str(scenario)] = ids_for(years)
    return default, by_scenario


def _parse_projection_rows(rows, municipality_code=None, effective_horizon=None):
    result = {}
    horizon = _horizon_year(effective_horizon)
    for index, row in enumerate(rows or (), start=1):
        context = f"projection row {index}"
        if not isinstance(row, dict):
            raise ValueError(f"Invalid {context}")
        code = str(row.get("municipality_code") or "").strip()
        if municipality_code is not None and code and code != str(municipality_code):
            raise ValueError(
                f"Municipality mismatch in {context}: {code!r} != {municipality_code!r}"
            )
        scenario = str(row.get("scenario") or row.get("scenario_or_method") or "").strip()
        if not scenario:
            raise ValueError(f"Missing scenario in {context}")
        date, year = _parse_reference_date(row.get("reference_date"), context)
        if horizon is not None and year > horizon:
            continue
        key = (scenario, date)
        if key in result:
            raise ValueError(f"Duplicate projection total for {scenario} at {date}")
        closing = _parse_number(
            row.get("closing_population", row.get("population")),
            f"{context} closing_population",
        )
        result[key] = (closing, year)
    return result


def _row_key(scenario, date, resolution, group_id, sex):
    return f"{scenario}:{date}:{resolution}:{group_id}:{sex}"


def _numeric_components(index, scenario, date, resolution, components, sex="all"):
    entries = []
    for component in components:
        entries.append(
            (
                component,
                index.get((scenario, date, resolution, component, sex)),
            )
        )
    numeric = [
        item is not None and item.get("value") is not None for _name, item in entries
    ]
    if all(numeric):
        return sum(item["value"] for _name, item in entries), "complete", entries
    if any(item is not None for _name, item in entries):
        return None, "partial", entries
    return None, "unavailable", entries


def _children_numeric(index, scenario, date):
    policy_sum, policy_cov, policy_items = _numeric_components(
        index, scenario, date, "policy", DERIVED_COMPONENTS
    )
    five_sum, five_cov, five_items = _numeric_components(
        index, scenario, date, "five_year", FIVE_CHILDREN_COMPONENTS
    )
    if (
        policy_cov == "complete"
        and five_cov == "complete"
        and not math.isclose(
            policy_sum, five_sum, rel_tol=1e-9, abs_tol=TOLERANCE
        )
    ):
        raise ValueError(
            "Derived children 0-14 from policy groups differs from non-overlapping "
            f"five-year bands at scenario={scenario!r}, reference_date={date!r}: "
            f"{policy_sum} vs {five_sum}"
        )
    if policy_cov == "complete":
        return policy_sum, "policy", policy_items
    if five_cov == "complete":
        return five_sum, "five_year", five_items
    if any(item is not None for _name, item in policy_items):
        return None, "policy", policy_items
    if any(item is not None for _name, item in five_items):
        return None, "five_year", five_items
    return None, "policy", policy_items


def _validate_main_groups(index):
    periods = sorted({(scenario, date) for (scenario, date, *_rest) in index})
    result = {}
    for scenario, date in periods:
        children, _source, _items = _children_numeric(index, scenario, date)
        working_item = index.get(
            (scenario, date, "policy", "working_age_15_64", "all")
        )
        senior_item = index.get((scenario, date, "policy", "age_65_plus", "all"))
        total_item = index.get((scenario, date, "policy", "total", "all"))
        working = working_item.get("value") if working_item is not None else None
        senior = senior_item.get("value") if senior_item is not None else None
        total = total_item.get("value") if total_item is not None else None
        parts = (children, working, senior)
        if total is not None and all(part is not None for part in parts):
            if not math.isclose(
                sum(parts), total, rel_tol=1e-9, abs_tol=TOLERANCE
            ):
                raise ValueError(
                    "projection_groups main age groups 0-14 + 15-64 + 65+ do not sum "
                    f"to total for scenario={scenario!r}, reference_date={date!r}: "
                    f"{sum(parts)} vs {total}"
                )
            status = "complete"
        elif any(part is not None for part in parts) or total is not None:
            status = "partial"
        else:
            status = "unavailable"
        result[(scenario, date)] = {"main_groups_sum": status}
    return result


def _validate_five_groups(index):
    periods = sorted({(scenario, date) for (scenario, date, *_rest) in index})
    result = {}
    for scenario, date in periods:
        all_five, partition, _entries = _numeric_components(
            index, scenario, date, "five_year", tuple(FIVE_GROUPS)
        )
        checks = {}
        for policy_id, bands in ALIGNED_FIVE_GROUPS.items():
            five_sum, five_cov, _five_entries = _numeric_components(
                index, scenario, date, "five_year", bands
            )
            policy_item = index.get((scenario, date, "policy", policy_id, "all"))
            policy_value = (
                policy_item.get("value") if policy_item is not None else None
            )
            if five_cov == "complete" and policy_value is not None:
                if not math.isclose(
                    five_sum, policy_value, rel_tol=1e-9, abs_tol=TOLERANCE
                ):
                    raise ValueError(
                        "projection_groups policy group "
                        f"{policy_id} differs from corresponding five-year bands for "
                        f"scenario={scenario!r}, reference_date={date!r}: "
                        f"{policy_value} vs {five_sum}"
                    )
                checks[policy_id] = "matched"
            elif five_cov == "complete" and policy_item is not None:
                checks[policy_id] = "policy_value_unavailable"
            elif five_cov == "complete":
                checks[policy_id] = "policy_group_missing"
            elif five_cov == "partial":
                checks[policy_id] = "five_year_bands_partial"
            else:
                checks[policy_id] = "five_year_bands_unavailable"
        # Derived children 0-14 comparison is evaluated by _children_numeric.
        children, _source, _items = _children_numeric(index, scenario, date)
        checks["children_0_14"] = (
            "matched" if children is not None else "partial_or_unavailable"
        )
        result[(scenario, date)] = {
            "five_year_partition": partition,
            "all_five_year_sum": all_five,
            "policy_checks": checks,
        }
    return result


def _period_coverage(index):
    main = _validate_main_groups(index)
    five = _validate_five_groups(index)
    result = {}
    for period in sorted(set(main) | set(five)):
        result[period] = {
            "main_groups_sum": (main.get(period) or {}).get("main_groups_sum"),
            "five_year_partition": (five.get(period) or {}).get("five_year_partition"),
            "policy_checks": (five.get(period) or {}).get("policy_checks") or {},
        }
    return result


def _index_groups(
    rows, *, municipality_code=None, projection_rows=None, effective_horizon=None
):
    if rows is None:
        rows = []
    horizon = _horizon_year(effective_horizon)
    index = {}
    scenarios = set()
    dates_by_year = {}
    for row_number, row in enumerate(rows, start=1):
        context = f"projection_groups row {row_number}"
        if not isinstance(row, dict):
            raise ValueError(f"Invalid {context}")
        if not any(str(value or "").strip() for value in row.values()):
            continue
        code = str(row.get("municipality_code") or "").strip()
        if not code:
            raise ValueError(f"Missing municipality_code in {context}")
        if municipality_code is not None and code != str(municipality_code):
            raise ValueError(
                f"Municipality mismatch in {context}: {code!r} != {municipality_code!r}"
            )
        scenario = str(
            row.get("scenario_or_method") or row.get("scenario") or ""
        ).strip()
        if not scenario:
            raise ValueError(f"Missing scenario in {context}")
        date, year = _parse_reference_date(row.get("reference_date"), context)
        if horizon is not None and year > horizon:
            continue
        existing_date = dates_by_year.get(year)
        if existing_date is not None and existing_date != date:
            raise ValueError(
                f"Conflicting reference_date values for year {year}: "
                f"{existing_date!r} and {date!r}"
            )
        dates_by_year[year] = date
        resolution = str(row.get("resolution") or "").strip()
        if resolution not in {"policy", "five_year"}:
            raise ValueError(f"Unsupported resolution {resolution!r} in {context}")
        group_id = str(row.get("age_group") or "").strip()
        definitions = POLICY_GROUPS if resolution == "policy" else FIVE_GROUPS
        if group_id not in definitions:
            raise ValueError(
                f"Unknown age_group {group_id!r} for resolution {resolution!r} in {context}"
            )
        sex = str(row.get("sex") or "").strip().casefold()
        if sex not in {"all", "male", "female"}:
            raise ValueError(f"Unsupported sex {sex!r} in {context}")
        required_sex = definitions[group_id][2]
        if resolution == "policy":
            if group_id == "women_15_49" and sex != "female":
                raise ValueError(
                    f"Policy group women_15_49 must use sex=female in {context}"
                )
            if group_id != "women_15_49" and sex == "all" and required_sex == "female":
                raise ValueError(f"Sex-specific group requires female rows in {context}")
        status = _normalize_status(row.get("status"))
        value = _parse_number(row.get("population"), f"{context} population")
        usable, consumption, status_reason = _status_policy(status)
        if value is None:
            usable = False
            status_reason = status_reason or "missing_population_value"
        key = (scenario, date, resolution, group_id, sex)
        if key in index:
            raise ValueError(
                "Duplicate projection_groups row for "
                f"scenario={scenario!r}, reference_date={date!r}, "
                f"resolution={resolution!r}, age_group={group_id!r}, sex={sex!r}"
            )
        index[key] = {
            "value": value,
            "status": status,
            "usable": usable,
            "consumption_status": consumption,
            "status_reason": status_reason,
            "year": year,
            "reference_date": date,
            "source_row_number": row_number + 1,
            "row_key": _row_key(scenario, date, resolution, group_id, sex),
        }
        scenarios.add(scenario)
    # Cross-checks are performed per scenario/date/resolution/group.
    keys = sorted(
        {
            (scenario, date, resolution, group_id)
            for (scenario, date, resolution, group_id, _sex) in index
        }
    )
    for scenario, date, resolution, group_id in keys:
        def get(sex):
            return index.get((scenario, date, resolution, group_id, sex))
        all_row = get("all")
        male = get("male")
        female = get("female")
        if (
            all_row is not None
            and male is not None
            and female is not None
            and all_row["value"] is not None
            and male["value"] is not None
            and female["value"] is not None
        ):
            expected = male["value"] + female["value"]
            if not math.isclose(all_row["value"], expected, rel_tol=1e-9, abs_tol=TOLERANCE):
                raise ValueError(
                    "projection_groups sex=all differs from male+female for "
                    f"scenario={scenario!r}, reference_date={date!r}, "
                    f"resolution={resolution!r}, age_group={group_id!r}: "
                    f"{all_row['value']} vs {expected}"
                )
    # Five-year bands are a complete partition of 0..100; compare their sum with total.
    totals = {}
    for (scenario, date, resolution, group_id, sex), item in index.items():
        if resolution == "policy" and group_id == "total" and sex == "all":
            totals[(scenario, date)] = item
    for (scenario, date), total_item in sorted(totals.items()):
        if total_item["value"] is None:
            continue
        bands = []
        complete = True
        for group_id in FIVE_GROUPS:
            band = index.get((scenario, date, "five_year", group_id, "all"))
            if band is None or band["value"] is None:
                complete = False
                break
            bands.append(band["value"])
        if complete and not math.isclose(
            sum(bands), total_item["value"], rel_tol=1e-9, abs_tol=TOLERANCE
        ):
            raise ValueError(
                "projection_groups five-year bands do not sum to total for "
                f"scenario={scenario!r}, reference_date={date!r}: "
                f"{sum(bands)} vs {total_item['value']}"
            )
    # Validate main groups and aligned policy groups against available five-year bands.
    _validate_main_groups(index)
    _validate_five_groups(index)
    projection = _parse_projection_rows(
        projection_rows, municipality_code, effective_horizon=effective_horizon
    )
    if projection:
        for (scenario, date), total_item in sorted(totals.items()):
            if total_item["value"] is None:
                continue
            if (scenario, date) not in projection:
                raise ValueError(
                    "projection_groups total lacks matching projection.csv total at "
                    f"scenario={scenario!r}, reference_date={date!r}"
                )
            closing, _year = projection[(scenario, date)]
            if closing is None or not math.isclose(
                total_item["value"], closing, rel_tol=1e-9, abs_tol=TOLERANCE
            ):
                raise ValueError(
                    "projection_groups total differs from projection.csv closing_population at "
                    f"scenario={scenario!r}, reference_date={date!r}: "
                    f"{total_item['value']} vs {closing}"
                )
    return index, scenarios, dates_by_year


def _combine_input_states(label_items):
    """Combine input status/values without upgrading any restriction or unknown status."""
    input_statuses = {}
    statuses = []
    unusable = []
    for label, item in label_items:
        if item is None:
            input_statuses[label] = "missing"
            unusable.append(f"{label}=missing")
            continue
        status = item.get("status") or "unavailable"
        input_statuses[label] = status
        statuses.append(status)
        usable, _consumption, reason = _status_policy(status)
        if item.get("value") is None:
            unusable.append(f"{label}=missing_value")
        elif not usable:
            unusable.append(f"{label}={status}" + (f"({reason})" if reason else ""))
    all_values_present = all(
        item is not None and item.get("value") is not None for _label, item in label_items
    )
    if unusable:
        unique = set(statuses)
        if (
            len(unique) == 1
            and len(statuses) == len(label_items)
            and all_values_present
        ):
            status = statuses[0]
        else:
            status = "unavailable"
        return {
            "usable": False,
            "status": status,
            "reason": "input_not_usable:" + "; ".join(unusable),
            "input_statuses": input_statuses,
        }
    usages = [_status_policy(status)[1] for status in statuses]
    unique = set(statuses)
    if len(unique) == 1:
        status = statuses[0]
    elif "conditional" in usages:
        status = "conditional_scenario"
    elif "limited" in usages:
        status = "validated_with_limitations"
    elif "bounded" in usages:
        status = "bounded"
    else:
        status = "derived"
    return {
        "usable": True,
        "status": status,
        "reason": None,
        "input_statuses": input_statuses,
    }


def _aggregate_children_0_14_detail(index, scenario, date):
    numeric, numeric_cov, _numeric_items = _children_numeric(index, scenario, date)
    policy_items = [
        (component, index.get((scenario, date, "policy", component, "all")))
        for component in DERIVED_COMPONENTS
    ]
    five_items = [
        (component, index.get((scenario, date, "five_year", component, "all")))
        for component in FIVE_CHILDREN_COMPONENTS
    ]
    policy_complete = all(
        item is not None and item.get("value") is not None
        for _component, item in policy_items
    )
    five_complete = all(
        item is not None and item.get("value") is not None
        for _component, item in five_items
    )
    if policy_complete:
        resolution, components, label_items = "policy", DERIVED_COMPONENTS, policy_items
    elif five_complete:
        resolution, components, label_items = (
            "five_year",
            FIVE_CHILDREN_COMPONENTS,
            five_items,
        )
    elif any(item is not None for _component, item in policy_items):
        resolution, components, label_items = "policy", DERIVED_COMPONENTS, policy_items
    elif any(item is not None for _component, item in five_items):
        resolution, components, label_items = (
            "five_year",
            FIVE_CHILDREN_COMPONENTS,
            five_items,
        )
    else:
        resolution, components, label_items = "policy", DERIVED_COMPONENTS, policy_items
    combined = _combine_input_states(label_items)
    raw_value = numeric
    present_items = [
        (component, item)
        for component, item in label_items
        if item is not None
    ]
    missing = [component for component, item in label_items if item is None]
    reason = combined["reason"]
    if raw_value is None and not reason:
        reason = "incomplete_children_0_14_inputs" + (
            ":" + ",".join(missing) if missing else ""
        )
    return {
        "value": raw_value if combined["usable"] and raw_value is not None else None,
        "raw_value": raw_value,
        "status": (
            combined["status"]
            if raw_value is not None
            else (
                combined["status"]
                if not combined["usable"]
                and combined["status"] not in {"conditional_scenario"}
                else "unavailable"
            )
        ),
        "usable": bool(combined["usable"] and raw_value is not None),
        "reason": reason,
        "input_statuses": combined["input_statuses"],
        "components": components,
        "resolution": resolution,
        "items": present_items,
        "missing_components": missing,
        "raw_items": label_items,
    }


def _aggregate_children_0_14(index, scenario, date):
    detail = _aggregate_children_0_14_detail(index, scenario, date)
    return detail["value"], detail["status"]


def aggregate_group_value(index, scenario, date, group_id):
    """Return usable ``(value, status)`` for one group using sex=all once.

    ``index`` is the normalized mapping returned by validation. Derived and direct
    values from unrecognized or restricted statuses preserve that restriction and never
    become usable numeric values. No overlapping group is ever added implicitly.
    """
    group = CATALOG_BY_ID[group_id]
    if group["derived"]:
        return _aggregate_children_0_14(index, scenario, date)
    item = index.get(
        (scenario, date, group["resolution"], group["source_group"], group["sex"])
    )
    if item is None:
        return None, "unavailable"
    combined = _combine_input_states([(group["id"], item)])
    return (
        item["value"] if combined["usable"] and item["value"] is not None else None,
        combined["status"] if combined["usable"] else combined["status"],
    )


def _safe_token(value):
    return re.sub(r"[^A-Za-z0-9]+", "_", str(value)).strip("_").upper()


def age_finding_id(scenario, year, resolution, age_group, *, baseline_year=None):
    base = (
        f"AGE-{int(year)}-{_safe_token(scenario)}-{_safe_token(resolution)}-"
        f"{_safe_token(age_group)}"
    )
    if baseline_year is not None:
        return f"{base}-CHANGE-{int(baseline_year)}"
    return base


def _source_reference(scenario, date, resolution, source_group, sex):
    return (
        "upstream:demography:projection_groups.csv:"
        f"scenario={scenario}:reference_date={date}:resolution={resolution}:"
        f"age_group={source_group}:sex={sex}"
    )


def _direct_finding(
    group,
    scenario,
    date,
    year,
    value,
    status,
    *,
    source_ids=(),
    row_number=None,
    row_key=None,
    status_reason=None,
    coverage=None,
):
    usable, _consumption, reason = _status_policy(status)
    if value is None:
        usable = False
        reason = reason or "missing_population_value"
    if not usable and status_reason:
        reason = status_reason
    output_status = status
    if value is None and usable:
        output_status = "unavailable"
        reason = "missing_population_value"
    finding = {
        "id": age_finding_id(scenario, year, group["resolution"], group["id"]),
        "kind": "conditional_age_composition",
        "scenario": scenario,
        "year": year,
        "reference_date": date,
        "resolution": group["resolution"],
        "age_group": group["id"],
        "age_group_label": group["label"],
        "age_range": group["age_range"],
        "age_low": group["age_low"],
        "age_high": group["age_high"],
        "sex": group["sex"],
        "value": value if usable and value is not None else None,
        "unit": "people",
        "status": output_status,
        "file": "projection_groups.csv",
        "field": "population",
        "dataset": "projection_groups.csv",
        "source_file": "projection_groups.csv",
        "source_reference": _source_reference(
            scenario,
            date,
            group["resolution"],
            group["source_group"],
            group["sex"],
        ),
        "row_key": row_key
        or _row_key(
            scenario, date, group["resolution"], group["source_group"], group["sex"]
        ),
        "source_rows": [
            row_key
            or _row_key(
                scenario, date, group["resolution"], group["source_group"], group["sex"]
            )
        ],
        "source_row_number": row_number,
        "source_row_numbers": [row_number] if row_number is not None else [],
        "source_ids": sorted(set(source_ids)),
        "derived": bool(group["derived"]),
        "derived_from": [],
        "input_finding_ids": [],
        "lineage_finding_ids": [],
        "input_statuses": {group["id"]: status},
    }
    if coverage:
        finding["main_groups_sum_status"] = coverage.get("main_groups_sum")
        finding["five_year_partition_status"] = coverage.get("five_year_partition")
        check = (coverage.get("policy_checks") or {}).get(group["id"])
        if check is not None:
            finding["five_year_reconciliation"] = check
    if not usable:
        finding["reason"] = reason or "value_not_usable"
        finding["status_reason"] = reason or "value_not_usable"
    return finding


def _closure_ids(ids, finding_by_raw_id):
    result = []
    stack = list(ids)
    while stack:
        item = stack.pop(0)
        if not item or item in result:
            continue
        result.append(item)
        finding = finding_by_raw_id.get(item)
        if finding:
            stack.extend(finding.get("input_finding_ids") or [])
            stack.extend(finding.get("derived_from") or [])
    return result


def _source_rows_for_items(items):
    rows = []
    numbers = []
    for _component, item in items:
        if item is None:
            continue
        if item.get("row_key") and item["row_key"] not in rows:
            rows.append(item["row_key"])
        if item.get("source_row_number") is not None:
            numbers.append(item["source_row_number"])
    return rows, sorted(set(numbers))


def _facts_and_findings(
    rows,
    *,
    municipality_code=None,
    projection_rows=None,
    effective_horizon=None,
    verified_sources=None,
    scenario_parameters=None,
):
    horizon = _horizon_year(effective_horizon)
    index, scenarios, dates_by_year = _index_groups(
        rows,
        municipality_code=municipality_code,
        projection_rows=projection_rows,
        effective_horizon=effective_horizon,
    )
    coverage = _period_coverage(index)
    years = sorted(
        year for year in dates_by_year if horizon is None or year <= horizon
    )
    scenario_dates = {}
    for (scenario, date, _resolution, _group_id, _sex), item in index.items():
        if horizon is not None and item["year"] > horizon:
            continue
        scenario_dates.setdefault(scenario, set()).add((item["year"], date))
    active_scenarios = sorted(
        (
            scenario
            for scenario, pairs in scenario_dates.items()
            if any(year in years for year, _date in pairs)
        ),
        key=scenario_sort_key,
    )
    period_by_scenario = {
        scenario: sorted(
            {(year, date) for year, date in pairs if year in years}
        )
        for scenario, pairs in scenario_dates.items()
    }
    default_source_ids, scenario_source_ids = projection_source_lineage(
        verified_sources, scenario_parameters, active_scenarios
    )
    findings = []
    finding_by_raw_id = {}
    details_by_group_year = {}
    values_by_group = {}
    status_by_group = {}
    for group in CATALOG:
        group_values = defaultdict(dict)
        group_status = defaultdict(dict)
        for scenario in active_scenarios:
            source_ids = scenario_source_ids.get(scenario) or default_source_ids
            for year, date in period_by_scenario.get(scenario, ()):
                period_coverage = coverage.get((scenario, date)) or {}
                if group["derived"]:
                    exists = any(
                        (scenario, date, "policy", component, "all") in index
                        for component in DERIVED_COMPONENTS
                    ) or any(
                        (scenario, date, "five_year", component, "all") in index
                        for component in FIVE_CHILDREN_COMPONENTS
                    )
                    if not exists:
                        continue
                    detail = _aggregate_children_0_14_detail(index, scenario, date)
                    raw_value = detail["raw_value"]
                    status = detail["status"]
                    usable = detail["usable"]
                    reason = detail["reason"]
                    finding = _direct_finding(
                        group,
                        scenario,
                        date,
                        year,
                        raw_value,
                        status,
                        source_ids=source_ids,
                        row_key=_row_key(
                            scenario, date, "derived", group["id"], "all"
                        ),
                        status_reason=reason,
                        coverage=period_coverage,
                    )
                    source_rows, source_numbers = _source_rows_for_items(
                        detail["items"]
                    )
                    component_ids = [
                        age_finding_id(scenario, year, detail["resolution"], component)
                        for component, _item in detail["items"]
                    ]
                    finding["value"] = (
                        raw_value if usable and raw_value is not None else None
                    )
                    finding["source_rows"] = source_rows
                    finding["source_row_numbers"] = source_numbers
                    finding["input_source_ids"] = sorted(set(source_ids))
                    finding["source_reference"] = (
                        "upstream:demography:projection_groups.csv:"
                        f"scenario={scenario}:reference_date={date}:"
                        f"resolution={detail['resolution']}:"
                        "age_group="
                        + "+".join(detail["components"])
                        + ":sex=all"
                    )
                    finding["aggregation_formula"] = (
                        f"sum of non-overlapping {detail['resolution']} bands "
                        + ", ".join(detail["components"])
                        + " (sex=all each once)"
                    )
                    finding["component_finding_ids"] = component_ids
                    finding["derived_from"] = list(component_ids)
                    finding["input_finding_ids"] = list(component_ids)
                    finding["lineage_finding_ids"] = list(component_ids)
                    finding["input_statuses"] = detail["input_statuses"]
                    if detail["missing_components"]:
                        finding["missing_input_groups"] = list(
                            detail["missing_components"]
                        )
                    if reason:
                        finding["reason"] = reason
                        finding["status_reason"] = reason
                else:
                    item = index.get(
                        (
                            scenario,
                            date,
                            group["resolution"],
                            group["source_group"],
                            group["sex"],
                        )
                    )
                    if item is None:
                        exists = any(
                            (
                                scenario,
                                date,
                                group["resolution"],
                                group["source_group"],
                                sex,
                            )
                            in index
                            for sex in (
                                ("female",)
                                if group["sex"] == "female"
                                else ("all", "male", "female")
                            )
                        )
                        if not exists:
                            continue
                        raw_value, status, reason = None, "unavailable", "missing_row"
                        source_rows, source_numbers = [], []
                    else:
                        raw_value = item["value"]
                        status = item["status"]
                        reason = item["status_reason"]
                        source_rows, source_numbers = (
                            [item["row_key"]],
                            [item["source_row_number"]],
                        )
                    usable, _consumption, _policy_reason = _status_policy(status)
                    usable = usable and raw_value is not None
                    finding = _direct_finding(
                        group,
                        scenario,
                        date,
                        year,
                        raw_value,
                        status,
                        source_ids=source_ids,
                        row_number=(
                            item.get("source_row_number")
                            if item is not None
                            else None
                        ),
                        row_key=(
                            item.get("row_key")
                            if item is not None
                            else _row_key(
                                scenario,
                                date,
                                group["resolution"],
                                group["source_group"],
                                group["sex"],
                            )
                        ),
                        status_reason=reason,
                        coverage=period_coverage,
                    )
                    finding["input_source_ids"] = sorted(set(source_ids))
                    finding["value"] = raw_value if usable else None
                    finding["source_rows"] = source_rows
                    finding["source_row_numbers"] = source_numbers
                    if not usable:
                        finding["reason"] = reason or (
                            "missing_row" if raw_value is None else finding.get("reason")
                        )
                        finding["status_reason"] = finding["reason"]
                findings.append(finding)
                finding_by_raw_id[finding["id"]] = finding
                group_values[scenario][year] = raw_value
                group_status[scenario][year] = finding["status"]
                details_by_group_year[(group["id"], scenario, year)] = {
                    "raw_value": raw_value,
                    "status": finding["status"],
                    "usable": usable
                    and finding.get("value") is not None
                    and not finding.get("reason"),
                    "finding_id": finding["id"],
                    "source_ids": list(source_ids),
                    "source_rows": list(source_rows),
                    "source_row_numbers": list(source_numbers),
                }
        if group_values:
            values_by_group[group["id"]] = group_values
            status_by_group[group["id"]] = group_status
    # Derived change findings against the first in-scope year of each scenario.
    for group_id in CHANGE_GROUP_IDS:
        group = CATALOG_BY_ID[group_id]
        values = values_by_group.get(group_id) or {}
        for scenario in active_scenarios:
            scenario_values = values.get(scenario) or {}
            available_years = sorted(
                year for year, value in scenario_values.items() if value is not None
            )
            if len(available_years) < 2:
                continue
            baseline_year = available_years[0]
            baseline_date = next(
                date
                for year, date in period_by_scenario.get(scenario, ())
                if year == baseline_year
            )
            baseline_detail = details_by_group_year.get(
                (group_id, scenario, baseline_year)
            )
            if baseline_detail is None:
                continue
            for year in available_years[1:]:
                current_detail = details_by_group_year.get((group_id, scenario, year))
                current_date = next(
                    date
                    for candidate_year, date in period_by_scenario.get(scenario, ())
                    if candidate_year == year
                )
                if current_detail is None:
                    continue
                baseline_finding = baseline_detail["finding_id"]
                current_finding = current_detail["finding_id"]
                if (
                    baseline_detail["raw_value"] is None
                    or current_detail["raw_value"] is None
                ):
                    continue
                baseline_status = baseline_detail["status"]
                current_status = current_detail["status"]
                combined = _combine_input_states(
                    [
                        (
                            f"baseline_{baseline_year}",
                            {
                                "value": baseline_detail["raw_value"],
                                "status": baseline_status,
                            },
                        ),
                        (
                            f"year_{year}",
                            {
                                "value": current_detail["raw_value"],
                                "status": current_status,
                            },
                        ),
                    ]
                )
                baseline_usable = (
                    baseline_detail["usable"]
                    and _status_policy(baseline_status)[0]
                    and baseline_detail["raw_value"] is not None
                )
                current_usable = (
                    current_detail["usable"]
                    and _status_policy(current_status)[0]
                    and current_detail["raw_value"] is not None
                )
                usable = bool(combined["usable"] and baseline_usable and current_usable)
                change = (
                    current_detail["raw_value"] - baseline_detail["raw_value"]
                    if usable
                    else None
                )
                lineage = _closure_ids([baseline_finding, current_finding], finding_by_raw_id)
                source_ids = sorted(
                    set(baseline_detail["source_ids"]) | set(current_detail["source_ids"])
                )
                coverage_record = coverage.get((scenario, current_date)) or coverage.get(
                    (scenario, baseline_date)
                ) or {}
                finding = {
                    "id": age_finding_id(
                        scenario,
                        year,
                        group["resolution"],
                        group_id,
                        baseline_year=baseline_year,
                    ),
                    "kind": "conditional_age_composition_change",
                    "scenario": scenario,
                    "year": year,
                    "baseline_year": baseline_year,
                    "reference_date": current_date,
                    "baseline_reference_date": baseline_date,
                    "resolution": group["resolution"],
                    "age_group": group_id,
                    "age_group_label": group["label"],
                    "age_range": group["age_range"],
                    "age_low": group["age_low"],
                    "age_high": group["age_high"],
                    "sex": group["sex"],
                    "value": change,
                    "unit": "people",
                    "status": combined["status"],
                    "file": "projection_groups.csv",
                    "field": "population_change",
                    "dataset": "projection_groups.csv",
                    "source_file": "projection_groups.csv",
                    "source_reference": (
                        "upstream:demography:projection_groups.csv:"
                        f"scenario={scenario}:baseline_year={baseline_year}:"
                        f"year={year}:age_group={group_id}:change=year_minus_baseline"
                    ),
                    "row_key": (
                        f"{scenario}:change:{baseline_year}-{year}:{group_id}:"
                        f"{group['sex']}"
                    ),
                    "baseline_finding_id": baseline_finding,
                    "current_finding_id": current_finding,
                    "source_rows": list(
                        dict.fromkeys(
                            baseline_detail["source_rows"]
                            + current_detail["source_rows"]
                        )
                    ),
                    "source_row_numbers": sorted(
                        set(
                            baseline_detail["source_row_numbers"]
                            + current_detail["source_row_numbers"]
                        )
                    ),
                    "source_ids": source_ids,
                    "input_source_ids": source_ids,
                    "input_statuses": {
                        str(baseline_year): baseline_status,
                        str(year): current_status,
                    },
                    "component_finding_ids": [baseline_finding, current_finding],
                    "derived_from": list(lineage),
                    "input_finding_ids": [baseline_finding, current_finding],
                    "lineage_finding_ids": list(lineage),
                    "formula": "year value minus first in-scope year value",
                    "derived": bool(group["derived"]),
                    "main_groups_sum_status": coverage_record.get("main_groups_sum"),
                    "five_year_partition_status": coverage_record.get(
                        "five_year_partition"
                    ),
                }
                if not usable:
                    finding["reason"] = combined["reason"] or "input_not_usable"
                    finding["status_reason"] = finding["reason"]
                findings.append(finding)
                finding_by_raw_id[finding["id"]] = finding
    findings.sort(
        key=lambda finding: (
            scenario_sort_key(finding.get("scenario")),
            int(finding.get("year") or 0),
            1 if finding.get("kind") == "conditional_age_composition_change" else 0,
            CATALOG_ORDER.get(str(finding.get("age_group")), len(CATALOG)),
            str(finding.get("id")),
        )
    )
    facts = {
        "years": years,
        "scenarios": active_scenarios,
        "period_by_scenario": period_by_scenario,
        "values": values_by_group,
        "statuses": status_by_group,
        "reference_dates": {
            scenario: {year: date for year, date in pairs}
            for scenario, pairs in period_by_scenario.items()
        },
        "coverage": {
            f"{scenario}:{date}": value
            for (scenario, date), value in sorted(coverage.items())
        },
        "effective_horizon": horizon,
    }
    return facts, findings


def build_age_composition_findings(
    rows,
    *,
    projection_rows=None,
    municipality_code=None,
    effective_horizon=None,
    verified_sources=None,
    scenario_parameters=None,
):
    """Validate ``projection_groups.csv`` rows and return analytical findings."""
    _facts, findings = _facts_and_findings(
        rows,
        municipality_code=municipality_code,
        projection_rows=projection_rows,
        effective_horizon=effective_horizon,
        verified_sources=verified_sources,
        scenario_parameters=scenario_parameters,
    )
    return findings


def validate_projection_groups(
    rows,
    *,
    projection_rows=None,
    municipality_code=None,
    effective_horizon=None,
):
    """Validate age rows and return normalized values keyed by (scenario,date,...)."""
    index, _scenarios, _dates = _index_groups(
        rows,
        municipality_code=municipality_code,
        projection_rows=projection_rows,
        effective_horizon=effective_horizon,
    )
    return index


def prepare_age_composition(
    rows,
    *,
    projection_rows=None,
    municipality_code=None,
    effective_horizon=None,
    verified_sources=None,
    scenario_parameters=None,
):
    """Return validated, horizon-clipped age composition facts for publication."""
    facts, findings = _facts_and_findings(
        rows,
        municipality_code=municipality_code,
        projection_rows=projection_rows,
        effective_horizon=effective_horizon,
        verified_sources=verified_sources,
        scenario_parameters=scenario_parameters,
    )
    return _presentation_from_facts(facts, findings, effective_horizon=effective_horizon)


def _presentation_from_facts(
    facts,
    findings,
    *,
    effective_horizon=None,
    reference_scenario=None,
):
    years = list(facts.get("years") or [])
    scenarios = list(facts.get("scenarios") or [])
    if not years or not scenarios:
        return {
            "status": "unavailable",
            "reason": "no_in_scope_age_composition_rows",
            "years": [],
            "scenarios": [],
            "groups": [],
            "available_group_count": 0,
            "available_scenario_count": 0,
            "default_groups": [],
        }
    by_group_scenario = {}
    for finding in findings:
        if finding.get("kind") != "conditional_age_composition":
            continue
        year = _int_or_none(finding.get("year"))
        if year is None or year not in years:
            continue
        key = (str(finding.get("age_group")), str(finding.get("scenario")))
        value = finding.get("value")
        if finding.get("usable") is False or finding.get("consumption_status") in {
            "rejected",
            "unavailable",
        }:
            value = None
        if value is not None:
            try:
                number = float(value)
            except (TypeError, ValueError):
                number = None
            if number is not None and not math.isfinite(number):
                number = None
            value = number
        by_group_scenario[(key, year)] = {
            "value": value,
            "status": finding.get("status")
            or ("conditional_scenario" if value is not None else "unavailable"),
            "consumption_status": finding.get("consumption_status") or "",
            "usable": finding.get("usable"),
            "finding_id": finding.get("id"),
        }
    groups = []
    available_ids = []
    for group in CATALOG:
        group_id = group["id"]
        scenario_values = {}
        has_any = False
        has_value = False
        for scenario in scenarios:
            values = []
            statuses = []
            for year in years:
                entry = by_group_scenario.get(((group_id, scenario), year))
                if entry is None:
                    values.append(None)
                    statuses.append("unavailable")
                else:
                    has_any = True
                    if entry["value"] is not None:
                        has_value = True
                    values.append(entry["value"])
                    statuses.append(entry["status"])
            scenario_values[scenario] = values
            if any(item is not None for item in values):
                has_any = True
        if not has_any:
            continue
        available_ids.append(group_id)
        groups.append(
            {
                "id": group_id,
                "label": group["label"],
                "short_label": group["short_label"],
                "age_range": group["age_range"],
                "age_low": group["age_low"],
                "age_high": group["age_high"],
                "sex": group["sex"],
                "resolution": group["resolution"],
                "section": group["section"],
                "derived": bool(group["derived"]),
                "components": list(group["components"]),
                "available_with_values": has_value,
                "values": scenario_values,
            }
        )
    if reference_scenario is None:
        reference_scenario = REFERENCE_SCENARIO
    if reference_scenario not in scenarios:
        reference_scenario = scenarios[0]
    default_groups = [group_id for group_id in MAIN_GROUPS if group_id in available_ids]
    if not default_groups:
        default_groups = select_age_groups(
            None, available_ids, default=available_ids[:3], maximum=3
        )
    dates = sorted(
        {
            date
            for pairs in (facts.get("reference_dates") or {}).values()
            for year, date in pairs.items()
            if year in years
        }
    )
    return {
        "status": "available",
        "years": years,
        "scenarios": [
            {"id": scenario, "label": scenario_label_cs(scenario)}
            for scenario in scenarios
        ],
        "reference_scenario": reference_scenario,
        "default_groups": default_groups,
        "groups": groups,
        "available_group_count": len(available_ids),
        "available_scenario_count": len(scenarios),
        "unit": "osob",
        "status_label": "conditional_scenario",
        "effective_horizon": _int_or_none(effective_horizon)
        if effective_horizon is not None
        else facts.get("effective_horizon"),
        "reference_dates": sorted(dates),
        "coverage": facts.get("coverage") or {},
        "values": facts.get("values") or {},
        "statuses": facts.get("statuses") or {},
        "facts": facts,
        "findings": findings,
    }


def _int_or_none(value):
    try:
        return int(str(value)[:4])
    except (TypeError, ValueError):
        return None


def presentation_from_findings(
    findings,
    *,
    effective_horizon=None,
    reference_scenario=None,
):
    """Build publication selection/aggregation data from composition findings."""
    horizon = _int_or_none(effective_horizon) if effective_horizon is not None else None
    relevant = []
    years = set()
    scenarios = set()
    values = defaultdict(lambda: defaultdict(dict))
    statuses = defaultdict(lambda: defaultdict(dict))
    reference_dates = defaultdict(dict)
    seen_keys = set()
    for finding in findings or ():
        if not isinstance(finding, dict):
            continue
        if finding.get("kind") != "conditional_age_composition":
            continue
        raw_id = str(finding.get("original_id") or finding.get("id") or "")
        if not raw_id.startswith("AGE-"):
            continue
        group_id = str(finding.get("age_group") or "")
        if group_id not in CATALOG_BY_ID:
            continue
        scenario = str(finding.get("scenario") or "")
        year = _int_or_none(finding.get("year"))
        if not scenario or year is None:
            continue
        if horizon is not None and year > horizon:
            continue
        raw_date = finding.get("reference_date")
        if raw_date is not None and str(raw_date).strip():
            parsed_date, parsed_year = _parse_reference_date(
                raw_date, f"age finding {raw_id}"
            )
            if parsed_year != year:
                raise ValueError(
                    f"Age finding {raw_id} reference_date year differs from year {year}"
                )
            date = parsed_date
        else:
            date = f"{year}-12-31"
        previous_date = reference_dates[scenario].get(year)
        if previous_date is not None and previous_date != date:
            raise ValueError(
                "Conflicting age composition reference_date values for "
                f"scenario={scenario!r}, year={year}: {previous_date!r} vs {date!r}"
            )
        relevant.append(finding)
        years.add(year)
        scenarios.add(scenario)
        reference_dates[scenario][year] = date
        seen_keys.add((group_id, scenario, year))
        value = finding.get("value")
        if finding.get("usable") is False or finding.get("consumption_status") in {
            "rejected",
            "unavailable",
        }:
            value = None
        if value is not None:
            try:
                value = float(value)
            except (TypeError, ValueError):
                value = None
            if value is not None and not math.isfinite(value):
                value = None
        values[group_id][scenario][year] = value
        statuses[group_id][scenario][year] = (
            finding.get("status")
            or ("conditional_scenario" if value is not None else "unavailable")
        )
    # If a directly supplied finding set lacks the derived 0-14 value, derive it from
    # the three non-overlapping policy component findings (sex=all each once).
    for scenario in sorted(scenarios, key=scenario_sort_key):
        for year in sorted(years):
            if ("children_0_14", scenario, year) in seen_keys:
                continue
            component_values = []
            component_statuses = []
            for source_group in DERIVED_COMPONENTS:
                value = (values.get(source_group, {}).get(scenario) or {}).get(year)
                component_values.append(value)
                component_statuses.append(
                    (statuses.get(source_group, {}).get(scenario) or {}).get(year)
                    or "unavailable"
                )
            if any(value is None for value in component_values):
                component_values = []
                for source_group in FIVE_CHILDREN_COMPONENTS:
                    value = (values.get(source_group, {}).get(scenario) or {}).get(year)
                    component_values.append(value)
            if any(value is None for value in component_values):
                continue
            value = sum(float(item) for item in component_values)
            values["children_0_14"][scenario][year] = value
            statuses["children_0_14"][scenario][year] = "conditional_scenario"
            relevant.append(
                {
                    "kind": "conditional_age_composition",
                    "id": age_finding_id(scenario, year, "derived", "children_0_14"),
                    "original_id": age_finding_id(
                        scenario, year, "derived", "children_0_14"
                    ),
                    "age_group": "children_0_14",
                    "scenario": scenario,
                    "year": year,
                    "reference_date": reference_dates[scenario][year],
                    "value": value,
                    "status": "conditional_scenario",
                    "derived": True,
                }
            )
    if not years or not scenarios:
        return {
            "status": "unavailable",
            "reason": "no_age_composition_findings",
            "years": [],
            "scenarios": [],
            "groups": [],
            "available_group_count": 0,
            "available_scenario_count": 0,
            "default_groups": [],
        }
    sorted_years = sorted(years)
    sorted_scenarios = sorted(scenarios, key=scenario_sort_key)
    facts = {
        "years": sorted_years,
        "scenarios": sorted_scenarios,
        "reference_dates": {
            scenario: dict(reference_dates.get(scenario) or {})
            for scenario in sorted_scenarios
        },
        "values": values,
        "statuses": statuses,
        "effective_horizon": horizon,
    }
    return _presentation_from_facts(
        facts,
        relevant,
        effective_horizon=horizon,
        reference_scenario=reference_scenario,
    )


def csv_rows_for_presentation(presentation):
    """Flatten a prepared presentation to deterministic long-format CSV rows."""
    rows = []
    years = presentation.get("years") or []
    for group in presentation.get("groups") or []:
        group_id = group["id"]
        for scenario in presentation.get("scenarios") or []:
            scenario_id = scenario["id"]
            values = (group.get("values") or {}).get(scenario_id) or []
            for index, year in enumerate(years):
                value = values[index] if index < len(values) else None
                status = (
                    "conditional_scenario" if value is not None else "unavailable"
                )
                rows.append(
                    {
                        "scenario_or_method": scenario_id,
                        "scenario_label": scenario.get("label") or scenario_label_cs(scenario_id),
                        "reference_date": f"{year}-12-31",
                        "year": year,
                        "age_group": group_id,
                        "label": group["label"],
                        "age_range": group["age_range"],
                        "sex": group.get("sex") or "all",
                        "resolution": group.get("resolution") or "",
                        "population": value,
                        "unit": "people",
                        "status": status,
                        "finding_id": age_finding_id(
                            scenario_id,
                            year,
                            group.get("resolution") or "",
                            group_id,
                        )
                        if value is not None
                        else "",
                    }
                )
    return rows
