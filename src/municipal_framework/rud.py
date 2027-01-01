"""Autonomous Czech municipal tax-sharing (RUD) calculation from public sources."""

import hashlib
import json
import logging
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from importlib.metadata import version
from importlib.resources import files
from pathlib import Path

import yaml

from municipal_framework import run_store
from municipal_framework.cz import (
    finance_ingest,
    finance_sources,
    rud_observed,
    rud_rules,
    rud_sources,
)
from municipal_framework.cz.demography_sources import write_json
from municipal_framework.diagnostics import write_csv
from municipal_framework.domain_statuses import TaxBaseComparison
from municipal_framework.profile import sha256
from municipal_framework.status_rules import ACCEPTED_RUN_STATES, Check, Metric, RunState, Value

LOG = logging.getLogger(__name__)
PARAMETERS_PATH = files("municipal_framework").joinpath("config/rud_parameters.yaml")
REQUIRED_OUTPUT_FILES = {
    "periods.csv",
    "marginals.csv",
    "model_basis.csv",
    "tax_base_comparison.csv",
    "observed_annual.csv",
    "observed_tax_items.csv",
    "evidence.json",
    "validation.json",
    "sources.json",
    "run_identity.json",
    "parameters.json",
    "report.md",
}
WEIGHT_KEYS = ("area", "population", "pupils", "progressive")
SHARE_TOLERANCE = Decimal("0.00000101")
CADASTRAL_TOLERANCE = Decimal("0.00011")
MODEL_SCOPE = "period_prorated_uniform_daily_accrual_at_official_annual_national_tax_base"

DEFINITIONS = {
    "statutory_allocation_share": (
        "Hlavní zákonný procentní podíl obce na sdílených daních podle § 4 odst. 1 "
        "písm. b) až f) a i) zákona č. 243/2000 Sb. pro dané období; přepočtený z "
        "oficiálních vstupů přílohy vyhlášky a ověřený proti zveřejněnému podílu."
    ),
    "published_official_allocation_share": (
        "Procentní podíl zveřejněný v příloze příslušné vyhlášky Ministerstva financí "
        "v oficiálním znění."
    ),
    "modelled_main_tax_revenue": (
        "Modelový hlavní výnos = zákonný hlavní podíl v % / 100 × zákonná sazba daně "
        "pro daný kalendářní rok × součet národních hrubých výnosů za kategorie DPH, "
        "DPFO ze závislé činnosti, DPFO srážková, DPFO z přiznání (včetně paušální "
        "daně) a DPPO z přiznání; roční národní výnos se pro dílčí období rozkládá "
        "rovnoměrně podle kalendářních dnů. Není to právní nárok, závazný rozpočtový "
        "výpočet ani výnos přiřazený bez aproximace konkrétnímu období."
    ),
    "modelled_employment_tax_revenue": (
        "Modelový zaměstnanecký výnos = zaměstnanecký podíl obce v % / 100 × 1,5 % × "
        "národní hrubý výnos DPFO ze závislé činnosti pro daný kalendářní rok, "
        "rozložený podle kalendářních dnů období."
    ),
    "tax_base_source_verification": (
        "Porovnání staršího ročního souboru Inkasa daní s oficiálním souborem Finanční "
        "správy pro vývoj celostátních hrubých výnosů daní. Statutární hrubý výnos podle "
        "kategorií je autoritativní základ modelu; DPH se liší drobným rozdílem vymezení, "
        "DPPO a srážková DPFO jsou mezi soubory reklasifikovány při zachování součtu a "
        "hazardní daně se do hlavního podílu podle § 4 odst. 1 zákona nezahrnují."
    ),
    "observed_shared_tax_revenue": (
        "Skutečně vykázané roční sdílené daňové položky v MONITOR FINM201 (1111, "
        "1112, 1113, 1121, 1211) po validovaném načtení společnými pravidly financí; "
        "součet se vykazuje jen při pozorování všech pěti položek bez null řádků. "
        "Roční pozorování se neváže k dílčímu období jedné vyhlášky."
    ),
    "observed_total_tax_revenue": (
        "Skutečná celková daňová příjem podle MONITOR FINM203 položky 4010 po "
        "validovaném načtení; obsahuje i místní a nesdílené daně."
    ),
    "marginal_population_effect": (
        "Částečný konečný rozdíl při změně počtu obyvatel zaměřené obce o +1 nebo -1 "
        "obyvatele při nezměněném počtu obyvatel všech ostatních obcí, se znovu "
        "vypočtenými národními jmenovateli, stropem započtené výměry 10 ha na "
        "obyvatele a pásmy postupných přechodů. Při vázaném stropu se použije "
        "validovaná oficiální hrubá katastrální výměra; kde není dostupná nebo je "
        "nejistá, výsledek je označen jako nejistý s mezemi, nikoli jako přesný."
    ),
}


def json_ready(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): json_ready(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [json_ready(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _parse_decimal(value, label):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as error:
        raise ValueError(f"RUD parameter {label} is not a decimal") from error
    if not result.is_finite():
        raise ValueError(f"RUD parameter {label} must be finite")
    return result


def _parse_date(value, label):
    try:
        return date.fromisoformat(str(value))
    except ValueError as error:
        raise ValueError(f"RUD parameter {label} is not an ISO date") from error


def _normalize_weights(weights_raw, label):
    if not isinstance(weights_raw, dict) or set(weights_raw) != set(WEIGHT_KEYS):
        raise ValueError(f"{label} weights must contain {WEIGHT_KEYS}")
    weights = {
        key: _parse_decimal(weights_raw[key], f"{label}.weights.{key}")
        for key in WEIGHT_KEYS
    }
    if any(value <= 0 for value in weights.values()):
        raise ValueError(f"{label} weights must be positive")
    if sum(weights.values()) != Decimal(1):
        raise ValueError(f"{label} weights must sum to 1")
    return weights


def _normalize_regime(regime, act_ids):
    if not isinstance(regime, dict):
        raise ValueError("RUD regime must be a mapping")
    for key in (
        "id",
        "decree_number",
        "allocation_year",
        "sb_year",
        "sb_number",
        "source_adapter",
        "decree_effective_from",
        "valid_from",
        "terminated_by",
        "act_version_id",
        "cadastral_area_source_year",
        "weights",
        "city_factors",
        "progressive_steps",
        "employment_tax_share_rate",
        "total_other_municipalities_share_pct",
        "progressive_denominator_note",
        "reference_dates",
        "calculation_enabled",
    ):
        if key not in regime:
            raise ValueError(f"RUD regime lacks {key}")
    if regime["source_adapter"] not in {"esbirka", "mf_html_xlsx"}:
        raise ValueError(f"RUD regime {regime['id']} has unknown source_adapter")
    if regime["source_adapter"] == "mf_html_xlsx":
        if not regime.get("decree_url") or not regime.get("annex_url"):
            raise ValueError(f"RUD regime {regime['id']} needs MF decree/annex URLs")
    if not isinstance(regime["id"], str) or not regime["id"].strip():
        raise ValueError("RUD regime id must be non-empty")
    if not isinstance(regime["decree_number"], str) or not regime["decree_number"].strip():
        raise ValueError("RUD regime needs a decree_number")
    if not isinstance(regime["calculation_enabled"], bool):
        raise ValueError("RUD regime calculation_enabled must be boolean")
    annex_year = int(regime["allocation_year"])
    valid_from = _parse_date(regime["valid_from"], "valid_from")
    raw_valid_to = regime.get("valid_to")
    valid_to = (None if raw_valid_to is None else _parse_date(raw_valid_to, "valid_to"))
    terminated_by = regime.get("terminated_by")
    if valid_to is None:
        if terminated_by is not None:
            raise ValueError(
                f"RUD regime {regime['id']} open-ended validity needs terminated_by null"
            )
    elif valid_to < valid_from:
        raise ValueError(f"RUD regime {regime['id']} has an inverted validity period")
    elif not isinstance(terminated_by, str) or not terminated_by.strip():
        raise ValueError(f"RUD regime {regime['id']} needs terminated_by")
    effective_from = _parse_date(
        regime["decree_effective_from"], f"{regime['id']}.decree_effective_from"
    )
    if effective_from != valid_from:
        raise ValueError(f"RUD regime {regime['id']} validity must begin at its effective date")
    if not (
        valid_from <= date(annex_year, 12, 31)
        and (valid_to is None or valid_to >= date(annex_year, 1, 1))
    ):
        raise ValueError(
            f"RUD regime {regime['id']} validity does not intersect its allocation year"
        )
    if regime["act_version_id"] not in act_ids:
        raise ValueError(
            f"RUD regime {regime['id']} names unknown Act version {regime['act_version_id']}"
        )
    source_year = int(regime["cadastral_area_source_year"])
    if source_year < 1990 or source_year > 2100:
        raise ValueError(f"RUD regime {regime['id']} cadastral source year is invalid")
    weights = _normalize_weights(regime["weights"], f"RUD regime {regime['id']}")
    city_factors = {}
    if not isinstance(regime["city_factors"], dict):
        raise ValueError(f"RUD regime {regime['id']} city_factors must be a mapping")
    for code, value in regime["city_factors"].items():
        code = str(code)
        if len(code) != 6 or not code.isdigit():
            raise ValueError(f"RUD regime {regime['id']} has invalid city code {code}")
        decimal_value = _parse_decimal(value, f"{regime['id']}.city_factors.{code}")
        if decimal_value <= 0:
            raise ValueError(f"RUD city factor for {code} must be positive")
        city_factors[code] = decimal_value
    steps_raw = regime["progressive_steps"]
    if not isinstance(steps_raw, list) or not steps_raw:
        raise ValueError(f"RUD regime {regime['id']} needs progressive_steps")
    steps, expected_lower = [], Decimal(0)
    for index, step in enumerate(steps_raw):
        if not isinstance(step, dict) or not {"lower", "upper", "multiplier"} <= set(step):
            raise ValueError(f"RUD regime {regime['id']} invalid progressive step {index}")
        lower = _parse_decimal(step["lower"], f"{regime['id']}.step.lower")
        upper = (
            None
            if step["upper"] is None
            else _parse_decimal(step["upper"], f"{regime['id']}.step.upper")
        )
        multiplier = _parse_decimal(step["multiplier"], f"{regime['id']}.step.multiplier")
        if lower != expected_lower:
            raise ValueError(f"RUD regime {regime['id']} progressive steps are not contiguous")
        if upper is not None and upper <= lower:
            raise ValueError(f"RUD regime {regime['id']} progressive step upper is invalid")
        if multiplier <= 0:
            raise ValueError(f"RUD regime {regime['id']} progressive multiplier must be positive")
        if upper is None and index != len(steps_raw) - 1:
            raise ValueError(f"RUD regime {regime['id']} open bracket must be last")
        if upper is not None and index == len(steps_raw) - 1:
            raise ValueError(f"RUD regime {regime['id']} final bracket must be open")
        steps.append({"lower": lower, "upper": upper, "multiplier": multiplier})
        expected_lower = upper
    employment_rate = _parse_decimal(
        regime["employment_tax_share_rate"], f"{regime['id']}.employment_tax_share_rate"
    )
    if not Decimal(0) < employment_rate <= Decimal(1):
        raise ValueError(f"RUD regime {regime['id']} employment_tax_share_rate is out of range")
    total_other = _parse_decimal(
        regime["total_other_municipalities_share_pct"],
        f"{regime['id']}.total_other_municipalities_share_pct",
    )
    if not Decimal(0) < total_other <= Decimal(100):
        raise ValueError(f"RUD regime {regime['id']} total_other share is out of range")
    progressive_note = _parse_decimal(
        regime["progressive_denominator_note"], f"{regime['id']}.progressive_denominator_note"
    )
    if progressive_note <= 0:
        raise ValueError(f"RUD regime {regime['id']} progressive note must be positive")
    reference_raw = regime["reference_dates"]
    if not isinstance(reference_raw, dict) or set(reference_raw) != {
        "population",
        "area",
        "pupils",
        "employees",
    }:
        raise ValueError(f"RUD regime {regime['id']} reference_dates are incomplete")
    reference_dates = {
        key: _parse_date(value, f"{regime['id']}.reference_dates.{key}")
        for key, value in reference_raw.items()
    }
    return {
        **regime,
        "allocation_year": annex_year,
        "sb_year": int(regime["sb_year"]),
        "sb_number": int(regime["sb_number"]),
        "decree_effective_from": effective_from,
        "valid_from": valid_from,
        "valid_to": valid_to,
        "terminated_by": terminated_by,
        "cadastral_area_source_year": source_year,
        "weights": weights,
        "city_factors": city_factors,
        "progressive_steps": steps,
        "employment_tax_share_rate": employment_rate,
        "total_other_municipalities_share_pct": total_other,
        "progressive_denominator_note": progressive_note,
        "reference_dates": reference_dates,
    }


def _normalize_act_version(item):
    if not isinstance(item, dict):
        raise ValueError("Act version must be a mapping")
    for key in (
        "id",
        "act_version_date",
        "valid_from",
        "source_url",
        "expected_weights",
        "expected_main_tax_share_rate",
        "expected_employment_tax_share_rate",
        "expected_cadastral_cap_ha_per_resident",
    ):
        if key not in item:
            raise ValueError(f"Act version lacks {key}")
    valid_from = _parse_date(item["valid_from"], f"{item['id']}.valid_from")
    valid_to = (
        None
        if item.get("valid_to") is None
        else _parse_date(item["valid_to"], f"{item['id']}.valid_to")
    )
    if valid_to is not None and valid_to < valid_from:
        raise ValueError(f"Act version {item['id']} has inverted validity")
    transitional = {}
    for key, value in (item.get("expected_transitional_first_decree_dates") or {}).items():
        transitional[key] = _parse_date(value, f"{item['id']}.transitional.{key}")
    return {
        **item,
        "act_version_date": _parse_date(item["act_version_date"], f"{item['id']}.date"),
        "valid_from": valid_from,
        "valid_to": valid_to,
        "expected_weights": _normalize_weights(
            item["expected_weights"], f"Act version {item['id']}"
        ),
        "expected_main_tax_share_rate": _parse_decimal(
            item["expected_main_tax_share_rate"], f"{item['id']}.main_rate"
        ),
        "expected_employment_tax_share_rate": _parse_decimal(
            item["expected_employment_tax_share_rate"], f"{item['id']}.employment_rate"
        ),
        "expected_cadastral_cap_ha_per_resident": _parse_decimal(
            item["expected_cadastral_cap_ha_per_resident"], f"{item['id']}.cap"
        ),
        "expected_transitional_first_decree_dates": transitional,
    }


def load_parameters(path=None):
    if path is None:
        content = PARAMETERS_PATH.read_text(encoding="utf-8")
        source = "packaged:src/municipal_framework/config/rud_parameters.yaml"
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    else:
        path = Path(path)
        content = path.read_text(encoding="utf-8")
        source = str(path)
        digest = sha256(path)
    raw = yaml.safe_load(content)
    if not isinstance(raw, dict):
        raise ValueError("RUD parameters configuration must be a mapping")
    if not isinstance(raw.get("version"), str) or not raw["version"].strip():
        raise ValueError("RUD parameters configuration needs a version")
    _parse_date(raw.get("effective_from"), "effective_from")
    legal = raw.get("legal_framework")
    if not isinstance(legal, dict):
        raise ValueError("RUD parameters configuration needs legal_framework")
    act_raw = legal.get("act_versions")
    if not isinstance(act_raw, list) or not act_raw:
        raise ValueError("RUD legal_framework needs act_versions")
    act_versions = [_normalize_act_version(item) for item in act_raw]
    act_ids = [item["id"] for item in act_versions]
    if len(act_ids) != len(set(act_ids)):
        raise ValueError("Act version ids must be unique")
    ordered_acts = sorted(act_versions, key=lambda item: item["valid_from"])
    for previous, current in zip(ordered_acts, ordered_acts[1:]):
        if previous["valid_to"] is None or current["valid_from"] <= previous["valid_to"]:
            raise ValueError("Act versions overlap or leave open validity before successor")
    if not isinstance(raw.get("calculation_policy"), dict):
        raise ValueError("RUD parameters configuration needs calculation_policy")
    for key in ("assumptions", "limitations"):
        if not isinstance(raw.get(key), list) or any(
            not isinstance(item, str) or not item.strip() for item in raw[key]
        ):
            raise ValueError(f"RUD parameters {key} must be a string list")
    regimes_raw = raw.get("regimes")
    if not isinstance(regimes_raw, list) or not regimes_raw:
        raise ValueError("RUD parameters configuration needs regimes")
    regimes = [_normalize_regime(item, act_ids) for item in regimes_raw]
    ids = [item["id"] for item in regimes]
    if len(ids) != len(set(ids)):
        raise ValueError("RUD regime ids must be unique")
    ordered = sorted(regimes, key=lambda item: item["valid_from"])
    for previous, current in zip(ordered, ordered[1:]):
        if previous["valid_to"] is None or current["valid_from"] <= previous["valid_to"]:
            raise ValueError(
                f"RUD regimes {previous['id']} and {current['id']} overlap in validity"
            )
    tax_raw = raw.get("tax_year_regimes")
    if not isinstance(tax_raw, list) or not tax_raw:
        raise ValueError("RUD parameters configuration needs tax_year_regimes")
    tax_year_regimes = {}
    for item in tax_raw:
        if not isinstance(item, dict) or "year" not in item or "act_version_id" not in item:
            raise ValueError("tax_year_regimes entries need year and act_version_id")
        year = int(item["year"])
        if year in tax_year_regimes:
            raise ValueError(f"Duplicate tax_year_regimes year {year}")
        if item["act_version_id"] not in act_ids:
            raise ValueError(f"tax_year_regimes {year} names unknown Act version")
        tax_year_regimes[year] = {
            "year": year,
            "act_version_id": item["act_version_id"],
            "note": item.get("note"),
        }
    cadastral = raw.get("cadastral_area_source")
    if not isinstance(cadastral, dict) or not cadastral.get("source_id"):
        raise ValueError("RUD parameters configuration needs cadastral_area_source")
    return {
        **raw,
        "version": raw["version"],
        "effective_from": _parse_date(raw["effective_from"], "effective_from"),
        "legal_framework": {
            **legal,
            "act_versions": act_versions,
        },
        "regimes": regimes,
        "tax_year_regimes": tax_year_regimes,
        "cadastral_area_source": cadastral,
    }, {"source": source, "sha256": digest, "version": raw["version"]}


def weight_values(regime):
    return tuple(regime["weights"][key] for key in WEIGHT_KEYS)


def progressive_values(regime):
    return tuple(
        (step["lower"], step["upper"], step["multiplier"])
        for step in regime["progressive_steps"]
    )


def _merge_intervals(intervals):
    ordered = sorted((start, end) for start, end in intervals)
    merged = []
    for start, end in ordered:
        if merged and start <= merged[-1][1] + timedelta(days=1):
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def periods_for_window(config, first, last, as_of_date=None):
    as_of_date = date.today() if as_of_date is None else as_of_date
    if as_of_date > date.today():
        raise ValueError("As-of date cannot be in the future")
    if last > as_of_date.year:
        raise ValueError("Requested window cannot extend beyond the as-of date year")
    requested_end = date(last, 12, 31)
    window_start = date(first, 1, 1)
    window_end = min(requested_end, as_of_date)
    if as_of_date < window_start:
        raise ValueError("As-of date precedes the requested historical window")
    periods = []
    for regime in config["regimes"]:
        if not regime["calculation_enabled"]:
            continue
        regime_end = regime["valid_to"] or window_end
        if regime_end < window_start or regime["valid_from"] > window_end:
            continue
        start = max(regime["valid_from"], window_start)
        end = min(regime_end, window_end)
        if start > end:
            continue
        periods.append(
            {
                **regime,
                "period_start": start,
                "period_end": end,
                "period_clipped_to_requested_window": (
                    start != regime["valid_from"]
                    or (regime["valid_to"] is not None and end < regime["valid_to"])
                ),
                "period_clipped_to_as_of_date": (
                    as_of_date < requested_end and end == as_of_date
                ),
                "period_id": f"{regime['id']}:{start.isoformat()}..{end.isoformat()}",
            }
        )
    periods.sort(key=lambda item: item["period_start"])
    for previous, current in zip(periods, periods[1:]):
        if current["period_start"] <= previous["period_end"]:
            raise ValueError("Verified RUD periods overlap")
    intervals = _merge_intervals(
        [(item["period_start"], item["period_end"]) for item in periods]
    )
    gaps = []
    cursor = window_start
    for start, end in intervals:
        if start > cursor:
            gaps.append(
                {
                    "start": cursor.isoformat(),
                    "end": (start - timedelta(days=1)).isoformat(),
                    "reason": "no_verified_legislative_parameters",
                }
            )
        cursor = max(cursor, end + timedelta(days=1))
    if cursor <= window_end:
        gaps.append(
            {
                "start": cursor.isoformat(),
                "end": window_end.isoformat(),
                "reason": "no_verified_legislative_parameters",
            }
        )
    years_fully_covered = []
    years_with_unverified = []
    years_incomplete = []
    for year in range(first, last + 1):
        year_start, year_end = date(year, 1, 1), date(year, 12, 31)
        if year_end > window_end:
            years_incomplete.append(year)
            if any(
                gap["start"] <= window_end.isoformat() and gap["end"] >= year_start.isoformat()
                for gap in gaps
            ):
                years_with_unverified.append(year)
            continue
        covered = any(start <= year_start and end >= year_end for start, end in intervals)
        if covered:
            years_fully_covered.append(year)
        else:
            years_with_unverified.append(year)
    return {
        "as_of_date": as_of_date,
        "requested_window_end": requested_end,
        "window_start": window_start,
        "window_end": window_end,
        "periods": periods,
        "coverage_intervals": [
            {"start": start.isoformat(), "end": end.isoformat()}
            for start, end in intervals
        ],
        "unverified_gaps": gaps,
        "years_fully_covered": years_fully_covered,
        "years_with_unverified_periods": years_with_unverified,
        "years_incomplete_by_as_of": years_incomplete,
    }


def observed_year_sets(periods, requested_years, as_of_date):
    overlapping = [
        year
        for year in requested_years
        if any(
            period["period_start"] <= date(year, 12, 31)
            and period["period_end"] >= date(year, 1, 1)
            for period in periods
        )
    ]
    final_years = [year for year in overlapping if date(year, 12, 31) <= as_of_date]
    incomplete_years = [year for year in overlapping if year not in final_years]
    return overlapping, final_years, incomplete_years


def processed_coverage(rows, first, last, window_end):
    window_start = date(first, 1, 1)
    intervals = _merge_intervals(
        [(row["period_start"], row["period_end"]) for row in rows]
    )
    gaps = []
    cursor = window_start
    for start, end in intervals:
        if start > cursor:
            gaps.append(
                {
                    "start": cursor.isoformat(),
                    "end": (start - timedelta(days=1)).isoformat(),
                }
            )
        cursor = max(cursor, end + timedelta(days=1))
    if cursor <= window_end:
        gaps.append({"start": cursor.isoformat(), "end": window_end.isoformat()})
    years_fully, years_gaps = [], []
    for year in range(first, last + 1):
        year_start, year_end = date(year, 1, 1), date(year, 12, 31)
        if year_end > window_end:
            continue
        covered = any(start <= year_start and end >= year_end for start, end in intervals)
        (years_fully if covered else years_gaps).append(year)
    return {
        "coverage_intervals": [
            {"start": start.isoformat(), "end": end.isoformat()}
            for start, end in intervals
        ],
        "gaps": gaps,
        "years_fully_covered": years_fully,
        "years_with_gaps": years_gaps,
    }


def year_coverage_status(year, periods):
    year_start, year_end = date(year, 1, 1), date(year, 12, 31)
    intervals = _merge_intervals(
        [
            (
                max(period["period_start"], year_start),
                min(period["period_end"], year_end),
            )
            for period in periods
            if period["period_start"] <= year_end and period["period_end"] >= year_start
        ]
    )
    if not intervals:
        return "no_verified_period", []
    full = any(start == year_start and end == year_end for start, end in intervals)
    regime_ids = [
        period.get("regime_id", period.get("id"))
        for period in periods
        if period["period_start"] <= year_end and period["period_end"] >= year_start
    ]
    status = "full_calendar_year" if full else "partial_calendar_year"
    return status, sorted({value for value in regime_ids if value})


def _short_decree_number(decree_number):
    return decree_number.removesuffix(" Sb.").strip()


def _regime_parameters(regime):
    return {
        "weights": weight_values(regime),
        "city_factors": regime["city_factors"],
        "progressive_steps": progressive_values(regime),
    }


def _expected_reference_dates(regime, act_parsed, config):
    """Validate configured annex reference dates against actuator text/transitional rules."""
    expected = dict(regime["reference_dates"])
    act_id = regime["act_version_id"]
    act = act_parsed[act_id]
    errors = []
    if regime.get("uses_transitional_first_decree_dates"):
        transitional = act.get("transitional_first_decree_dates") or {}
        expected_act_dates = {
            "population": transitional.get("other"),
            "area": transitional.get("other"),
            "pupils": transitional.get("pupils"),
            "employees": transitional.get("employees"),
        }
        for key, value in expected_act_dates.items():
            if value is None:
                continue
            expected_date = date.fromisoformat(value)
            if expected[key] != expected_date:
                errors.append(
                    f"Act transitional {key} date {expected_date} differs from configured "
                    f"{expected[key]}"
                )
    else:
        allocation_year = regime["allocation_year"]
        pupils_day, pupils_month = act["pupils_reference_day"]
        employees_day, employees_month = act["employees_reference_day"]
        from_act = {
            "population": date(allocation_year, 1, 1),
            "area": date(allocation_year, 1, 1),
            "pupils": date(allocation_year - 1, pupils_month, pupils_day),
            "employees": date(allocation_year - 1, employees_month, employees_day),
        }
        for key, value in from_act.items():
            if expected[key] != value:
                errors.append(
                    f"Act {key} reference date {value} differs from configured {expected[key]}"
                )
    return errors


def _validate_decree(regime, decree, act_parsed, config):
    parameters = _regime_parameters(regime)
    checks = []
    if decree.get("predpis_cislo") != regime["decree_number"]:
        raise ValueError(
            f"Decree metadata {decree.get('predpis_cislo')!r} differs from "
            f"configured {regime['decree_number']!r}"
        )
    checks.append("decree_number_matches")
    if decree.get("effective_from") != regime["decree_effective_from"].isoformat():
        raise ValueError(
            f"Decree effective date {decree.get('effective_from')!r} differs from "
            f"configured {regime['decree_effective_from'].isoformat()!r}"
        )
    checks.append("decree_effective_date_matches")
    if decree.get("decree_year") != regime["allocation_year"]:
        raise ValueError(
            f"Decree calculation year {decree.get('decree_year')!r} differs from "
            f"configured {regime['allocation_year']!r}"
        )
    checks.append("decree_allocation_year_matches")
    if decree.get("total_other_municipalities_share_pct") != regime[
        "total_other_municipalities_share_pct"
    ]:
        raise ValueError("Decree total other-municipalities share differs from configured value")
    checks.append("decree_total_other_share_matches")
    for key, value in (decree.get("reference_dates") or {}).items():
        if value is None:
            continue
        if regime["reference_dates"].get(key) != value:
            raise ValueError(
                f"Decree annex {key} reference date {value} differs from configured "
                f"{regime['reference_dates'].get(key)}"
            )
    checks.append("decree_reference_dates_match")
    act_errors = _expected_reference_dates(regime, act_parsed, config)
    if act_errors:
        raise ValueError("; ".join(act_errors))
    checks.append("act_reference_dates_match")
    if decree.get("note") != regime["progressive_denominator_note"]:
        raise ValueError("Decree progressive-denominator note differs from configured value")
    checks.append("progressive_denominator_note_matches")
    reconciliation = rud_rules.reconciliation(
        decree["records"],
        decree["note"],
        **parameters,
    )
    checks.append("annex_inputs_and_published_shares_reconciled")
    return checks, reconciliation


def _termination_check(regime, parsed_by_number):
    if regime["valid_to"] is None:
        return {
            "status": "not_applicable_open_ended_as_of_date",
            "terminating_decree": None,
            "checks": ["regime_effective_from_verified", "open_ended_validity_as_of_date"],
        }
    terminator = regime["terminated_by"]
    term_decree = parsed_by_number.get(terminator)
    if term_decree is None:
        return {
            "status": "source_unavailable",
            "terminating_decree": terminator,
            "detail": "Terminating decree source is not available and verified",
        }
    if term_decree.get("predpis_cislo") != terminator:
        return {
            "status": Check.FAILED,
            "terminating_decree": terminator,
            "detail": "Terminating decree metadata differs",
        }
    expected_effective = (regime["valid_to"] + timedelta(days=1)).isoformat()
    if term_decree.get("effective_from") != expected_effective:
        return {
            "status": Check.FAILED,
            "terminating_decree": terminator,
            "detail": "Terminating decree effective date does not end regime validity",
        }
    if _short_decree_number(regime["decree_number"]) not in term_decree.get(
        "repealed_decrees", []
    ):
        return {
            "status": Check.FAILED,
            "terminating_decree": terminator,
            "detail": "Terminating decree does not explicitly repeal this regime",
        }
    return {
        "status": Value.VALIDATED,
        "terminating_decree": terminator,
        "checks": [
            "terminating_decree_effective_date_matches",
            "terminating_decree_repeals_regime",
        ],
    }


def _validate_acts(config, paths):
    results = {}
    for act in config["legal_framework"]["act_versions"]:
        result = {
            "id": act["id"],
            "status": Value.UNAVAILABLE,
            "curated": {
                "weights": act["expected_weights"],
                "main_tax_share_rate": act["expected_main_tax_share_rate"],
                "employment_tax_share_rate": act["expected_employment_tax_share_rate"],
                "cadastral_cap_ha_per_resident": act[
                    "expected_cadastral_cap_ha_per_resident"
                ],
                "transitional_first_decree_dates": act[
                    "expected_transitional_first_decree_dates"
                ],
            },
            "checks": [],
            "errors": [],
        }
        path = paths.get(act["id"])
        if path is None:
            result["errors"].append("act_source_unavailable")
            results[act["id"]] = result
            continue
        try:
            parsed = rud_sources.parse_act_document(path)
        except (ValueError, OSError, KeyError) as error:
            result["status"] = Value.REJECTED
            result["errors"].append(str(error))
            results[act["id"]] = result
            continue
        checks = []
        if parsed["weights"] != act["expected_weights"]:
            result["errors"].append(
                f"Act weights {parsed['weights']} differ from curated "
                f"{act['expected_weights']}"
            )
        else:
            checks.append("weights_match_curated")
        if parsed["main_tax_share_rate"] != act["expected_main_tax_share_rate"]:
            result["errors"].append(
                f"Act main tax rate {parsed['main_tax_share_rate']} differs from curated "
                f"{act['expected_main_tax_share_rate']}"
            )
        else:
            checks.append("main_tax_share_rate_matches_curated")
        if (
            parsed["employment_tax_share_rate"]
            != act["expected_employment_tax_share_rate"]
        ):
            result["errors"].append("Act employment tax rate differs from curated value")
        else:
            checks.append("employment_tax_share_rate_matches_curated")
        if (
            parsed["cadastral_cap_ha_per_resident"]
            != act["expected_cadastral_cap_ha_per_resident"]
        ):
            result["errors"].append("Act cadastral area cap differs from curated value")
        else:
            checks.append("cadastral_area_cap_matches_curated")
        if parsed["pupils_reference_day"] != (30, 9):
            result["errors"].append(
                f"Unexpected pupils reference day {parsed['pupils_reference_day']}"
            )
        else:
            checks.append("pupils_reference_day_extracted")
        if parsed["employees_reference_day"] != (1, 12):
            result["errors"].append(
                f"Unexpected employees reference day {parsed['employees_reference_day']}"
            )
        else:
            checks.append("employees_reference_day_extracted")
        if set(parsed.get("included_main_tax_categories") or []) == {
            "dph", "dpfo_return", "dpfo_wage", "dpfo_withholding", "dppo_return"
        } and parsed.get("excluded_property_tax_confirmed"):
            checks.append("tax_base_categories_verified_against_act")
        else:
            result["errors"].append("Act tax-base categories could not be verified")
        expected_transitional = {
            key: value.isoformat()
            for key, value in act["expected_transitional_first_decree_dates"].items()
        }
        parsed_transitional = parsed.get("transitional_first_decree_dates") or {}
        if expected_transitional:
            if parsed_transitional != expected_transitional:
                result["errors"].append(
                    f"Act transitional dates {parsed_transitional} differ from curated "
                    f"{expected_transitional}"
                )
            else:
                checks.append("transitional_first_decree_dates_match_curated")
        result.update(
            {
                "status": Value.VALIDATED if not result["errors"] else Value.REJECTED,
                "checks": checks,
                "extracted": {
                    "weights": parsed["weights"],
                    "main_tax_share_rate": parsed["main_tax_share_rate"],
                    "employment_tax_share_rate": parsed["employment_tax_share_rate"],
                    "cadastral_cap_ha_per_resident": parsed[
                        "cadastral_cap_ha_per_resident"
                    ],
                    "pupils_reference_day": parsed["pupils_reference_day"],
                    "employees_reference_day": parsed["employees_reference_day"],
                    "transitional_first_decree_dates": parsed_transitional,
                },
                "parsed": parsed,
            }
        )
        results[act["id"]] = result
    return results


def _model_basis(period, config, act_validation, fa_data):
    segments = []
    weighted_main = Decimal(0)
    weighted_employment = Decimal(0)
    available = fa_data is not None
    reasons = []
    for year in range(period["period_start"].year, period["period_end"].year + 1):
        seg_start = max(period["period_start"], date(year, 1, 1))
        seg_end = min(period["period_end"], date(year, 12, 31))
        days = (seg_end - seg_start).days + 1
        total_days = 366 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 365
        segment = {
            "period_id": period["period_id"],
            "year": year,
            "segment_start": seg_start,
            "segment_end": seg_end,
            "days_in_segment": days,
            "days_in_year": total_days,
            "status": Value.MODELLED,
            "reason": None,
            "main_tax_share_rate": None,
            "main_tax_base_czk": None,
            "main_tax_pool_czk": None,
            "main_pool_weighted_czk": None,
            "employment_tax_share_rate": None,
            "employment_tax_base_czk": None,
            "employment_tax_pool_czk": None,
            "employment_pool_weighted_czk": None,
        }
        year_config = config["tax_year_regimes"].get(year)
        if year_config is None:
            segment["status"] = Value.UNAVAILABLE
            segment["reason"] = "tax_year_regime_not_configured"
            available = False
            reasons.append(segment["reason"])
        else:
            act_id = year_config["act_version_id"]
            act = act_validation.get(act_id)
            if not act or act["status"] != Value.VALIDATED:
                segment["status"] = Value.UNAVAILABLE
                segment["reason"] = "act_version_not_validated"
                available = False
                reasons.append(segment["reason"])
            elif fa_data is None or year not in fa_data:
                segment["status"] = Value.UNAVAILABLE
                segment["reason"] = "national_tax_collections_not_available_for_year"
                available = False
                reasons.append(segment["reason"])
            elif fa_data[year].get("complete") is False:
                segment["status"] = Value.UNAVAILABLE
                segment["reason"] = "incomplete_national_tax_collections_year_not_final"
                available = False
                reasons.append(segment["reason"])
            else:
                parsed = act["parsed"]
                main_rate = parsed["main_tax_share_rate"]
                employment_rate = parsed["employment_tax_share_rate"]
                data = fa_data[year]
                main_base = data.get("main_base_czk")
                employment_base = data.get("employment_base_czk")
                if main_base is None:
                    main_base = data["main_base_million_czk"] * Decimal(1_000_000)
                if employment_base is None:
                    employment_base = (
                        data["employment_base_million_czk"] * Decimal(1_000_000)
                    )
                main_pool = main_base * main_rate
                employment_pool = employment_base * employment_rate
                fraction = Decimal(days) / Decimal(total_days)
                segment.update(
                    {
                        "main_tax_share_rate": main_rate,
                        "main_tax_base_czk": main_base,
                        "main_tax_pool_czk": main_pool,
                        "main_pool_weighted_czk": main_pool * fraction,
                        "employment_tax_share_rate": employment_rate,
                        "employment_tax_base_czk": employment_base,
                        "employment_tax_pool_czk": employment_pool,
                        "employment_pool_weighted_czk": employment_pool * fraction,
                    }
                )
                weighted_main += main_pool * fraction
                weighted_employment += employment_pool * fraction
        segments.append(segment)
    if not available:
        status = Value.UNAVAILABLE
        reason = "; ".join(sorted(set(reasons))) or "national_tax_collections_unavailable"
        weighted_main = weighted_employment = None
    else:
        status, reason = Value.MODELLED, None
    return {
        "status": status,
        "reason": reason,
        "scope": MODEL_SCOPE,
        "segments": segments,
        "weighted_main_tax_pool_czk": weighted_main,
        "weighted_employment_tax_pool_czk": weighted_employment,
    }


def _population_crosscheck(records, code, year, opening_population):
    if opening_population is None:
        return {
            "status": Value.UNAVAILABLE,
            "reason": "csu_population_source_unavailable_or_not_loaded",
            "focus_opening_population_csu": None,
            "annex_municipalities": len(records),
        }
    table = opening_population
    compared = matched = missing = 0
    mismatches = []
    for municipality_code, row in sorted(records.items()):
        value = table.get(municipality_code, {}).get(year)
        if value is None:
            missing += 1
            continue
        compared += 1
        if Decimal(value) == row.population:
            matched += 1
        else:
            mismatches.append(
                {
                    "municipality_code": municipality_code,
                    "annex_population": json_ready(row.population),
                    "csu_opening_population": value,
                }
            )
    focus_csu = table.get(code, {}).get(year)
    focus_row = records.get(code)
    focus_match = (
        None
        if focus_csu is None or focus_row is None
        else Decimal(focus_csu) == focus_row.population
    )
    status = (
        "matched"
        if mismatches == [] and missing == 0
        else ("mismatched" if mismatches else "incomplete")
    )
    return {
        "status": status,
        "source_id": "csu_population",
        "indicator": finance_sources.POPULATION_OPENING_INDICATOR,
        "reference_date": f"{year}-01-01",
        "annex_municipalities": len(records),
        "compared": compared,
        "matched": matched,
        "missing_in_csu": missing,
        "mismatches": mismatches[:50],
        "mismatch_count": len(mismatches),
        "focus_opening_population_csu": focus_csu,
        "focus_match": focus_match,
    }


def _cadastral_baseline(
    records,
    code,
    period,
    cadastral_table,
    declared_year,
):
    selected_year = period["cadastral_area_source_year"]
    result = {
        "source_id": "csu_cadastral_area",
        "selected_source_year": selected_year,
        "declared_reference_date": period["reference_dates"]["area"].isoformat(),
        "declared_source_year": declared_year,
        "status": Value.UNAVAILABLE,
        "municipalities_checked": 0,
        "cap_binding_count": 0,
        "matched_count": 0,
        "mismatch_count": 0,
        "missing_count": 0,
        "max_abs_difference_ha": None,
        "focus_raw_area_options_ha": [],
        "focus_baseline_status": Value.UNAVAILABLE,
        "declared_year_check": None,
        "declaration_discrepancy": False,
    }
    if cadastral_table is None or selected_year not in cadastral_table:
        return result
    selected_areas = cadastral_table[selected_year]

    def inspect_year(areas):
        checked = cap_binding = matched = mismatched = missing = 0
        max_diff = Decimal(0)
        mismatches = []
        for row_code, row in records.items():
            raw = areas.get(row_code)
            if raw is None:
                missing += 1
                continue
            checked += 1
            cap = Decimal(10) * row.population
            if raw > cap:
                cap_binding += 1
                diff = abs(row.area - cap)
            else:
                diff = abs(row.area - raw)
            if diff <= CADASTRAL_TOLERANCE:
                matched += 1
            else:
                mismatched += 1
                max_diff = max(max_diff, diff)
                if len(mismatches) < 20:
                    mismatches.append(
                        {
                            "municipality_code": row_code,
                            "annex_counted_area_ha": json_ready(row.area),
                            "official_raw_area_ha": json_ready(raw),
                            "difference_ha": json_ready(diff),
                            "cap_binding": raw > cap,
                        }
                    )
        return {
            "checked": checked,
            "cap_binding_count": cap_binding,
            "matched_count": matched,
            "mismatch_count": mismatched,
            "missing_count": missing,
            "max_abs_difference_ha": max_diff if mismatched else Decimal(0),
            "mismatches": mismatches,
        }

    selected_result = inspect_year(selected_areas)
    result.update(
        {
            "municipalities_checked": selected_result["checked"],
            "cap_binding_count": selected_result["cap_binding_count"],
            "matched_count": selected_result["matched_count"],
            "mismatch_count": selected_result["mismatch_count"],
            "missing_count": selected_result["missing_count"],
            "max_abs_difference_ha": selected_result["max_abs_difference_ha"],
            "mismatches": selected_result["mismatches"],
        }
    )
    if selected_result["missing_count"]:
        result["status"] = "incomplete"
    elif selected_result["mismatch_count"]:
        result["status"] = "validated_with_source_discrepancies"
    else:
        result["status"] = Value.VALIDATED
    if declared_year != selected_year:
        declared_areas = cadastral_table.get(declared_year)
        if declared_areas is not None:
            declared_result = inspect_year(declared_areas)
            result["declared_year_check"] = declared_result
            result["declaration_discrepancy"] = (
                declared_result["mismatch_count"] > 0
                or declared_result["missing_count"] > 0
            )
            if result["declaration_discrepancy"]:
                result["status"] = "validated_with_declared_reference_discrepancy"
    focus_row = records.get(code)
    options = []
    if focus_row is not None:
        cap = Decimal(10) * focus_row.population
        for year in sorted({selected_year, declared_year}):
            areas = cadastral_table.get(year) or {}
            raw = areas.get(code)
            if raw is None:
                continue
            if abs(min(raw, cap) - focus_row.area) <= CADASTRAL_TOLERANCE:
                if raw not in options:
                    options.append(raw)
    result["focus_raw_area_options_ha"] = [json_ready(value) for value in options]
    if options:
        result["focus_baseline_status"] = (
            "validated_official_raw_area"
            if len(options) == 1
            else "validated_official_raw_area_range"
        )
    elif focus_row is not None and focus_row.area < Decimal(10) * focus_row.population:
        result["focus_baseline_status"] = "inferred_uncapped_annex_counted_area"
    else:
        result["focus_baseline_status"] = "raw_area_unavailable_or_unvalidated_on_cap"
    return result


def _period_row(
    period,
    code,
    municipality,
    annex,
    components,
    denominators,
    model,
    model_basis,
    opening_population,
    csu_check,
    cadastral_check,
    plus_one,
    minus_one,
):
    def value_or_none(data, key):
        return None if data is None else data.get(key)

    main_modelled = (
        None
        if model["status"] != Value.MODELLED
        else components["main_pct"] / Decimal(100)
        * model["weighted_main_tax_pool_czk"]
    )
    employment_modelled = (
        None
        if model["status"] != Value.MODELLED or components["employment_pct"] is None
        else components["employment_pct"] / Decimal(100)
        * model["weighted_employment_tax_pool_czk"]
    )
    total_modelled = (
        None
        if main_modelled is None or employment_modelled is None
        else main_modelled + employment_modelled
    )
    focus_csu = csu_check.get("focus_opening_population_csu")
    population_year = period["reference_dates"]["population"].year
    if (
        opening_population is None
        or opening_population.get(code, {}).get(population_year) is None
    ):
        crosscheck_status = Value.UNAVAILABLE if opening_population is None else Value.MISSING
    elif Decimal(focus_csu) == annex.population:
        crosscheck_status = "matched"
    else:
        crosscheck_status = "mismatched"
    status_reason = model["reason"]
    return {
        "municipality_code": code,
        "municipality_name": municipality["name"],
        "period_id": period["period_id"],
        "regime_id": period["id"],
        "decree_source_id": (
            f"rud_decree_{period['sb_number']}_{period['sb_year']}"
            if period["source_adapter"] == "esbirka"
            else f"rud_mf_decree_{period['sb_number']}_{period['sb_year']}"
        ),
        "decree_source_ids": (
            [f"rud_decree_{period['sb_number']}_{period['sb_year']}"]
            if period["source_adapter"] == "esbirka"
            else [
                f"rud_mf_decree_{period['sb_number']}_{period['sb_year']}",
                f"rud_mf_annex_{period['sb_number']}_{period['sb_year']}",
            ]
        ),
        "decree_number": period["decree_number"],
        "decree_effective_from": period["decree_effective_from"],
        "allocation_year": period["allocation_year"],
        "regime_valid_from": period["valid_from"],
        "regime_valid_to": period["valid_to"],
        "terminated_by": period["terminated_by"],
        "period_start": period["period_start"],
        "period_end": period["period_end"],
        "period_clipped_to_requested_window": period[
            "period_clipped_to_requested_window"
        ],
        "period_clipped_to_as_of_date": period["period_clipped_to_as_of_date"],
        "population": annex.population,
        "counted_area_ha": annex.area,
        "pupils": annex.pupils,
        "employees": annex.employees,
        "progressive_units": rud_rules.progressive(
            annex.population, progressive_values(period)
        ),
        "city_factor": period["city_factors"].get(code),
        "published_share_main_pct": annex.share_pct,
        "recomputed_share_main_pct": components["main_pct"],
        "share_main_difference_pct_points": components["main_pct"] - annex.share_pct,
        "published_share_employment_pct": annex.employment_share_pct,
        "recomputed_share_employment_pct": components["employment_pct"],
        "share_employment_difference_pct_points": (
            None
            if components["employment_pct"] is None
            or annex.employment_share_pct is None
            else components["employment_pct"] - annex.employment_share_pct
        ),
        "component_area_pct": components["area"],
        "component_population_pct": components["population"],
        "component_pupils_pct": components["pupils"],
        "component_progressive_pct": components["progressive"],
        "national_population": denominators[0],
        "national_counted_area_ha": denominators[1],
        "national_weighted_pupils": denominators[2],
        "national_employment_denominator": denominators[3],
        "national_progressive_denominator": denominators[6],
        "model_scope": MODEL_SCOPE,
        "model_weighted_main_tax_pool_czk": model["weighted_main_tax_pool_czk"],
        "model_weighted_employment_tax_pool_czk": model[
            "weighted_employment_tax_pool_czk"
        ],
        "modelled_main_shared_tax_revenue_czk": main_modelled,
        "modelled_main_shared_tax_revenue_status": (
            Value.MODELLED
            if main_modelled is not None
            else status_reason or Value.UNAVAILABLE
        ),
        "modelled_employment_shared_tax_revenue_czk": employment_modelled,
        "modelled_employment_shared_tax_revenue_status": (
            Value.MODELLED
            if employment_modelled is not None
            else (
                "unavailable_employment_share_missing"
                if components["employment_pct"] is None
                else status_reason or Value.UNAVAILABLE
            )
        ),
        "modelled_total_shared_tax_revenue_czk": total_modelled,
        "modelled_total_shared_tax_revenue_status": (
            Value.MODELLED if total_modelled is not None else status_reason or Value.UNAVAILABLE
        ),
        "population_csu_opening": focus_csu,
        "population_crosscheck_status": crosscheck_status,
        "cadastral_baseline_status": cadastral_check["focus_baseline_status"],
        "marginal_population_plus_one_share_delta_pct_points": value_or_none(
            plus_one, "share_delta_pct_points"
        ),
        "marginal_population_plus_one_share_delta_lower_pct_points": value_or_none(
            plus_one, "share_delta_pct_points_lower"
        ),
        "marginal_population_plus_one_share_delta_upper_pct_points": value_or_none(
            plus_one, "share_delta_pct_points_upper"
        ),
        "marginal_population_plus_one_status": value_or_none(plus_one, "status"),
        "marginal_population_plus_one_modelled_revenue_delta_czk": value_or_none(
            plus_one, "modelled_revenue_delta_czk"
        ),
        "marginal_population_plus_one_modelled_revenue_delta_lower_czk": value_or_none(
            plus_one, "modelled_revenue_delta_czk_lower"
        ),
        "marginal_population_plus_one_modelled_revenue_delta_upper_czk": value_or_none(
            plus_one, "modelled_revenue_delta_czk_upper"
        ),
        "marginal_population_minus_one_share_delta_pct_points": value_or_none(
            minus_one, "share_delta_pct_points"
        ),
        "marginal_population_minus_one_share_delta_lower_pct_points": value_or_none(
            minus_one, "share_delta_pct_points_lower"
        ),
        "marginal_population_minus_one_share_delta_upper_pct_points": value_or_none(
            minus_one, "share_delta_pct_points_upper"
        ),
        "marginal_population_minus_one_status": value_or_none(minus_one, "status"),
        "marginal_population_minus_one_modelled_revenue_delta_czk": value_or_none(
            minus_one, "modelled_revenue_delta_czk"
        ),
        "marginal_population_minus_one_modelled_revenue_delta_lower_czk": value_or_none(
            minus_one, "modelled_revenue_delta_czk_lower"
        ),
        "marginal_population_minus_one_modelled_revenue_delta_upper_czk": value_or_none(
            minus_one, "modelled_revenue_delta_czk_upper"
        ),
    }


def _marginal_row(period, code, delta, sensitivity, model):
    available = model["status"] == Value.MODELLED
    return {
        "municipality_code": code,
        "period_id": period["period_id"],
        "allocation_year": period["allocation_year"],
        "period_start": period["period_start"],
        "period_end": period["period_end"],
        "delta_population": sensitivity["delta_population"],
        "status": sensitivity["status"],
        "is_exact": sensitivity["is_exact"],
        "baseline_population": sensitivity["baseline_population"],
        "counterfactual_population": sensitivity["counterfactual_population"],
        "baseline_counted_area_ha": sensitivity["baseline_counted_area_ha"],
        "baseline_area_is_capped": sensitivity["baseline_area_is_capped"],
        "raw_area_status": sensitivity["raw_area_status"],
        "raw_area_source_matches_baseline": sensitivity["raw_area_source_matches_baseline"],
        "raw_area_ha": sensitivity.get("raw_area_ha"),
        "raw_area_lower_ha": sensitivity.get("raw_area_lower_ha"),
        "raw_area_upper_ha": sensitivity.get("raw_area_upper_ha"),
        "counterfactual_counted_area_ha": sensitivity.get("counterfactual_counted_area_ha"),
        "counterfactual_counted_area_ha_lower": sensitivity[
            "counterfactual_counted_area_ha_lower"
        ],
        "counterfactual_counted_area_ha_upper": sensitivity[
            "counterfactual_counted_area_ha_upper"
        ],
        "counted_area_changed": sensitivity["counted_area_changed"],
        "counted_area_changed_lower": sensitivity["counted_area_changed_lower"],
        "counted_area_changed_upper": sensitivity["counted_area_changed_upper"],
        "baseline_progressive_units": sensitivity["baseline_progressive_units"],
        "counterfactual_progressive_units": sensitivity["counterfactual_progressive_units"],
        "progressive_bracket_changed": sensitivity["progressive_bracket_changed"],
        "baseline_share_main_pct": sensitivity["baseline_share_main_pct"],
        "counterfactual_share_main_pct": sensitivity.get("counterfactual_share_main_pct"),
        "share_delta_pct_points": sensitivity.get("share_delta_pct_points"),
        "share_delta_pct_points_lower": sensitivity["share_delta_pct_points_lower"],
        "share_delta_pct_points_upper": sensitivity["share_delta_pct_points_upper"],
        "model_weighted_main_tax_pool_czk": (
            model["weighted_main_tax_pool_czk"] if available else None
        ),
        "modelled_revenue_delta_czk": sensitivity.get("modelled_revenue_delta_czk"),
        "modelled_revenue_delta_czk_lower": sensitivity[
            "modelled_revenue_delta_czk_lower"
        ],
        "modelled_revenue_delta_czk_upper": sensitivity[
            "modelled_revenue_delta_czk_upper"
        ],
        "modelled_revenue_delta_status": (
            Value.MODELLED
            if available and sensitivity.get("modelled_revenue_delta_czk") is not None
            else (
                "modelled_bounded"
                if available and sensitivity["status"] == Value.UNCERTAIN_RAW_AREA
                else model["reason"] or Metric.NATIONAL_TAX_COLLECTIONS_UNAVAILABLE
            )
        ),
        "modelled_revenue_scope": MODEL_SCOPE,
        "assumption": "all_other_municipalities_population_unchanged_partial_equilibrium",
    }


def _finding(
    identifier,
    kind,
    period,
    value,
    field,
    unit,
    direct_source_ids,
    legal_validation_source_ids,
    monetary_source_ids,
    definition,
    status,
    *,
    file="periods.csv",
    extra=None,
):
    source_ids = sorted(
        set(direct_source_ids) | set(legal_validation_source_ids) | set(monetary_source_ids)
    )
    finding = {
        "id": identifier,
        "kind": kind,
        "year": period.get("allocation_year"),
        "allocation_year": period.get("allocation_year"),
        "period_id": period.get("period_id"),
        "period_start": period.get("period_start"),
        "period_end": period.get("period_end"),
        "value": json_ready(value),
        "file": file,
        "field": field,
        "unit": unit,
        "source_id": direct_source_ids[0] if direct_source_ids else None,
        "source_ids": source_ids,
        "direct_source_ids": sorted(direct_source_ids),
        "legal_validation_source_ids": sorted(legal_validation_source_ids),
        "monetary_source_ids": sorted(monetary_source_ids),
        "definition": definition,
        "status": status,
    }
    if extra:
        finding.update(extra)
    return finding


def _evidence(
    municipality,
    rows,
    observed_rows,
    marginal_rows,
    parameters_meta,
    config,
    validation,
    act_validation,
    period_checks,
):
    findings = []
    overall_status = validation["status"]
    for row in rows:
        period = {
            "allocation_year": row["allocation_year"],
            "period_id": row["period_id"],
            "period_start": row["period_start"],
            "period_end": row["period_end"],
        }
        slug = row["period_id"].replace(":", "-").replace("..", "_to_")
        checks = period_checks[row["period_id"]]
        period_limitations = checks.get("limitations") or []
        share_limitations = [
            item for item in period_limitations if item != "modelled_revenue_unavailable"
        ]
        period_status = (
            Value.REJECTED
            if overall_status == RunState.VALIDATION_FAILED
            else (
                Value.VALIDATED_WITH_LIMITATIONS
                if share_limitations
                else Value.VALIDATED
            )
        )
        model_meta = validation.get("model_tax_base") or {}
        comparison_usable = bool(model_meta.get("comparison_covers_model_years"))
        monetary_status = (
            Value.VALIDATED_WITH_LIMITATIONS
            if overall_status != RunState.VALIDATION_FAILED and comparison_usable
            else Value.REJECTED
        )
        monetary_comparison_extra = {
            "tax_base_comparison_status": (
                (model_meta.get("source_verification") or {}).get("status")
            ),
            "tax_base_comparison_covers_model_years": comparison_usable,
        }
        direct = row["decree_source_ids"]
        act_id = checks["act_version_id"]
        legal = [
            act_id,
            *(
                [checks["termination_check"]["terminating_decree_source_id"]]
                if checks["termination_check"].get("terminating_decree_source_id")
                else []
            ),
            "csu_population",
            "csu_cadastral_area",
        ]
        legal_extra = {
            "legal_verification": {
                "act_source_id": act_id,
                "act_status": act_validation.get(act_id, {}).get("status"),
                "decree_source_ids": direct,
                "termination_status": checks["termination_check"]["status"],
                "termination_source_ids": (
                    [checks["termination_check"]["terminating_decree_source_id"]]
                    if checks["termination_check"].get("terminating_decree_source_id")
                    else []
                ),
                "population_crosscheck_status": checks["population_crosscheck"]["status"],
                "cadastral_baseline_status": checks["cadastral_area_baseline"]["status"],
            }
        }
        findings.extend(
            [
                _finding(
                    f"RUD-STATUTORY-SHARE-{slug}",
                    "statutory_share",
                    period,
                    row["recomputed_share_main_pct"],
                    "recomputed_share_main_pct",
                    "percent",
                    direct,
                    legal,
                    [],
                    DEFINITIONS["statutory_allocation_share"],
                    period_status,
                    extra=legal_extra,
                ),
                _finding(
                    f"RUD-PUBLISHED-SHARE-{slug}",
                    "published_official_share",
                    period,
                    row["published_share_main_pct"],
                    "published_share_main_pct",
                    "percent",
                    direct,
                    legal,
                    [],
                    DEFINITIONS["published_official_allocation_share"],
                    period_status,
                    extra=legal_extra,
                ),
                _finding(
                    f"RUD-SHARE-DIFFERENCE-{slug}",
                    "calculated_validation",
                    period,
                    row["share_main_difference_pct_points"],
                    "share_main_difference_pct_points",
                    "percentage point",
                    direct,
                    legal,
                    [],
                    "Rozdíl přepočteného a oficiálně zveřejněného hlavního podílu.",
                    period_status,
                    extra=legal_extra,
                ),
            ]
        )
        if row["modelled_main_shared_tax_revenue_czk"] is not None:
            findings.append(
                _finding(
                    f"RUD-MODELLED-MAIN-{slug}",
                    "modelled",
                    period,
                    row["modelled_main_shared_tax_revenue_czk"],
                    "modelled_main_shared_tax_revenue_czk",
                    "CZK",
                    direct,
                    legal,
                    ["fa_statutory_gross_revenue"],
                    DEFINITIONS["modelled_main_tax_revenue"],
                    monetary_status,
                    extra={
                        **legal_extra,
                        "modelled_revenue_scope": MODEL_SCOPE,
                        **monetary_comparison_extra,
                    },
                )
            )
        if row["modelled_employment_shared_tax_revenue_czk"] is not None:
            findings.append(
                _finding(
                    f"RUD-MODELLED-EMPLOYMENT-{slug}",
                    "modelled",
                    period,
                    row["modelled_employment_shared_tax_revenue_czk"],
                    "modelled_employment_shared_tax_revenue_czk",
                    "CZK",
                    direct,
                    legal,
                    ["fa_statutory_gross_revenue"],
                    DEFINITIONS["modelled_employment_tax_revenue"],
                    monetary_status,
                    extra={
                        **legal_extra,
                        "modelled_revenue_scope": MODEL_SCOPE,
                        **monetary_comparison_extra,
                    },
                )
            )
        for delta_label, suffix in (("PLUS-ONE", "plus_one"), ("MINUS-ONE", "minus_one")):
            share_column = f"marginal_population_{suffix}_share_delta_pct_points"
            status_column = f"marginal_population_{suffix}_status"
            exact_value = row.get(share_column)
            lower = row.get(
                f"marginal_population_{suffix}_share_delta_lower_pct_points"
            )
            upper = row.get(
                f"marginal_population_{suffix}_share_delta_upper_pct_points"
            )
            if exact_value is None and lower is None:
                continue
            is_exact = row.get(status_column) == "exact"
            findings.append(
                _finding(
                    f"RUD-MARGINAL-{delta_label}-{slug}",
                    "modelled_marginal_share",
                    period,
                    exact_value if is_exact else None,
                    share_column,
                    "percentage point",
                    direct,
                    legal,
                    [],
                    DEFINITIONS["marginal_population_effect"],
                    period_status,
                    extra={
                        **legal_extra,
                        "value_lower": json_ready(lower),
                        "value_upper": json_ready(upper),
                        "is_exact": is_exact,
                        "counterfactual_status": row.get(status_column),
                    },
                )
            )
            revenue_value = row.get(
                f"marginal_population_{suffix}_modelled_revenue_delta_czk"
            )
            revenue_lower = row.get(
                f"marginal_population_{suffix}_modelled_revenue_delta_lower_czk"
            )
            revenue_upper = row.get(
                f"marginal_population_{suffix}_modelled_revenue_delta_upper_czk"
            )
            if revenue_value is not None or revenue_lower is not None:
                findings.append(
                    _finding(
                        f"RUD-MARGINAL-{delta_label}-REVENUE-{slug}",
                        "modelled_marginal_revenue",
                        period,
                        revenue_value if is_exact else None,
                        f"marginal_population_{suffix}_modelled_revenue_delta_czk",
                        "CZK",
                        direct,
                        legal,
                        ["fa_statutory_gross_revenue"],
                        DEFINITIONS["marginal_population_effect"],
                        monetary_status,
                        extra={
                            **legal_extra,
                            "value_lower": json_ready(revenue_lower),
                            "value_upper": json_ready(revenue_upper),
                            "is_exact": is_exact,
                            "modelled_revenue_scope": MODEL_SCOPE,
                            **monetary_comparison_extra,
                        },
                    )
                )
    for observed in observed_rows:
        year = observed["year"]
        period = {
            "allocation_year": year,
            "period_id": None,
            "period_start": None,
            "period_end": None,
        }
        status = (
            Value.REJECTED
            if overall_status == RunState.VALIDATION_FAILED
            else (
                Value.VALIDATED
                if observed["observed_shared_tax_revenue_status"] == Value.OBSERVED
                and observed["observed_total_tax_revenue_status"] == Value.OBSERVED
                else Value.VALIDATED_WITH_LIMITATIONS
            )
        )
        if observed["observed_shared_tax_revenue_czk"] is not None:
            findings.append(
                _finding(
                    f"RUD-OBSERVED-SHARED-{year}",
                    "observed",
                    period,
                    observed["observed_shared_tax_revenue_czk"],
                    "observed_shared_tax_revenue_czk",
                    "CZK",
                    [f"monitor_finm_{year}"],
                    ["monitor_ucjed"],
                    [],
                    DEFINITIONS["observed_shared_tax_revenue"],
                    status,
                    file="observed_annual.csv",
                )
            )
        if observed["observed_total_tax_revenue_czk"] is not None:
            findings.append(
                _finding(
                    f"RUD-OBSERVED-TOTAL-TAX-{year}",
                    "observed",
                    period,
                    observed["observed_total_tax_revenue_czk"],
                    "observed_total_tax_revenue_czk",
                    "CZK",
                    [f"monitor_finm_{year}"],
                    ["monitor_ucjed"],
                    [],
                    DEFINITIONS["observed_total_tax_revenue"],
                    status,
                    file="observed_annual.csv",
                )
            )
    for finding in findings:
        for edge in ("period_start", "period_end"):
            if finding[edge] is not None:
                finding[edge] = json_ready(finding[edge])
    authoritative = [Value.VALIDATED, Value.VALIDATED_WITH_LIMITATIONS]
    return {
        "municipality": municipality,
        "evidence_status": validation["status"],
        "regime_parameters": {
            "version": parameters_meta["version"],
            "sha256": parameters_meta["sha256"],
            "source": parameters_meta["source"],
            "regimes_used": sorted({row["regime_id"] for row in rows}),
            "periods_used": [row["period_id"] for row in rows],
        },
        "consumption_contract": {
            "finding_status_values": [*authoritative, Value.REJECTED],
            "authoritative_statuses": authoritative,
            "rule": (
                "Consumers must ignore findings with status 'rejected'. Share-only findings "
                "have empty monetary_source_ids and remain usable when no tax base exists. "
                "Monetary findings require the listed fa_statutory_gross_revenue, "
                "validated Act and decree sources, comparison coverage of every model "
                "base year and retain the stated modelled_revenue_scope; otherwise "
                "they are rejected."
            ),
        },
        "definitions": DEFINITIONS,
        "findings": findings,
        "marginal_rows_file": "marginals.csv",
        "model_basis_file": "model_basis.csv",
        "marginal_row_count": len(marginal_rows),
        "observed_annual_file": "observed_annual.csv",
        "observed_item_file": "observed_tax_items.csv",
        "property_size_coefficient": {
            "used_in_rud": False,
            "note": config["legal_framework"].get("property_tax_note"),
        },
        "legal_framework": config["legal_framework"],
        "calculation_policy": config["calculation_policy"],
        "act_validation": {
            act_id: {
                "status": item["status"],
                "checks": item["checks"],
                "errors": item["errors"],
            }
            for act_id, item in act_validation.items()
        },
        "assumptions": config["assumptions"],
        "declared_limitations": config["limitations"],
        "validation_limitations": validation["limitations"],
        "source_registry": "sources.json",
        "validation": "validation.json",
        "framework_version": version("municipal-development-framework"),
        "publication_approval": "pending",
        "analysis_origin": "deterministic",
    }


def format_number(value, digits=0):
    if value is None:
        return "—"
    if isinstance(value, Decimal):
        value = float(value)
    return f"{value:,.{digits}f}".replace(",", " ")


def _comparison_report_text(validation):
    model_meta = validation.get("model_tax_base") or {}
    comparison = model_meta.get("source_verification") or {}
    status = comparison.get("status")
    compared = comparison.get("years_compared") or []
    missing = comparison.get("missing_statutory_years") or []
    if status == TaxBaseComparison.RESOLVED:
        return (
            "Porovnání se starším souborem Inkasa daní je v [tax_base_comparison.csv]"
            "(tax_base_comparison.csv) a ve validaci; statutární hrubý výnos je autoritativní "
            "základ a zjištěné rozdíly vymezení jsou dokumentované. "
        )
    if status == TaxBaseComparison.PARTIAL:
        return (
            "Porovnání se starším souborem Inkasa daní je částečné: porovnané roky "
            f"{', '.join(str(year) for year in compared) or 'žádné'}, chybějící roky "
            f"{', '.join(str(year) for year in missing) or 'žádné'}; podrobnosti jsou v "
            "[tax_base_comparison.csv](tax_base_comparison.csv). Monetární nálezy jsou "
            "použitelné pouze při pokrytí všech modelových základních let. "
        )
    if status == TaxBaseComparison.UNRESOLVED:
        return (
            "Porovnání daňového základu obsahuje nevyřešené rozdíly vymezení; "
            "monetární nálezy jsou odmítnuty, podrobnosti jsou v "
            "[tax_base_comparison.csv](tax_base_comparison.csv). "
        )
    return (
        "Porovnání se starším souborem Inkasa daní nebylo ověřeno ("
        f"stav `{status or Value.UNAVAILABLE}`); statutární hrubý výnos je použit jako "
        "autoritativní základ bez nároku na ověřené srovnání a monetární nálezy jsou "
        "použitelné pouze při pokrytí modelových základních let. "
    )


def _report(
    destination,
    period_rows,
    observed_rows,
    marginal_rows,
    municipality,
    validation,
    config,
    meta,
):
    lines = [
        f"# Rozpočtové určení daní – {municipality['name']} ({municipality['code']})",
        "",
        "Tento výstup je deterministický místní návrh podkladu; nejde o rozpočtovou "
        "prognózu, právní rozhodnutí ani schválenou veřejnou publikaci.",
        "",
        "## Shrnutí",
        "",
        f"- Stav validace: `{validation['status']}`.",
        f"- As-of datum výpočtu: {validation['as_of_date']}; požadované roky: "
        f"{', '.join(map(str, validation['years_requested']))}.",
        "- Ověřená období: "
        + (
            ", ".join(
                f"`{row['period_id']}` ({row['decree_number']})" for row in period_rows
            )
            or "žádné"
        )
        + ".",
        "- Roky plně pokryté ověřenými režimy: "
        + (", ".join(map(str, validation["years_fully_covered"])) or "žádné")
        + "; roky s nedoloženou částí: "
        + (
            ", ".join(map(str, validation["years_with_unverified_periods"]))
            or "žádné"
        )
        + "; roky nedokončené k as-of datu: "
        + (", ".join(map(str, validation["years_incomplete_by_as_of"])) or "žádné")
        + ".",
    ]
    if validation["unverified_gaps"]:
        lines.append(
            "- Nedoložené intervaly (nevypočítávají se): "
            + "; ".join(
                f"{gap['start']} až {gap['end']}"
                for gap in validation["unverified_gaps"]
            )
            + "."
        )
    if validation.get("periods_rejected"):
        lines.append(
            "- Odmítnutá období: "
            + ", ".join(item["period_id"] for item in validation["periods_rejected"])
            + "."
        )
    lines += [
        f"- Verze parametrů RUD: `{meta['version']}` (SHA-256 `{meta['sha256']}`).",
        "- Zákonný podíl je vázán na přesnou dobu platnosti vyhlášky a připnuté znění "
        "zákona; modelový daňový výnos a pozorované příjmy jsou oddělené veličiny.",
        "",
        "## Zákonný podíl a ověření proti oficiální vyhlášce",
        "",
        "| Období | Vyhláška | Alokační rok | Obyvatelé | Započtená výměra (ha) | "
        "Děti/žáci | Zaměstnanci | Přepočtený podíl (%) | Zveřejněný podíl (%) | "
        "Rozdíl (p.b.) | Zaměstnanecký podíl (%) |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in period_rows:
        lines.append(
            f"| {row['period_start']}–{row['period_end']} | {row['decree_number']} | "
            f"{row['allocation_year']} | {format_number(row['population'])} | "
            f"{format_number(row['counted_area_ha'], 4)} | {format_number(row['pupils'])} | "
            f"{format_number(row['employees'])} | "
            f"{format_number(row['recomputed_share_main_pct'], 6)} | "
            f"{format_number(row['published_share_main_pct'], 6)} | "
            f"{format_number(row['share_main_difference_pct_points'], 6)} | "
            f"{format_number(row['published_share_employment_pct'], 6)} |"
        )
    lines += [
        "",
        "Podíl se skládá ze složek výměry (strop 10 ha na obyvatele), počtu obyvatel, "
        "přepočteného školního počtu a postupných přechodů; statutární města mají "
        "zvláštní koeficient. Všechny řádky přílohy se validují před výpočtem. "
        "Koeficient velikostní kategorie daně z nemovitých věcí se pro RUD nepoužívá.",
        "",
        "## Modelové daňové příjmy",
        "",
        "| Období | Vážený hlavní základ (Kč) | Hlavní model (Kč) | "
        "Zaměstnanecký model (Kč) | Celkem model (Kč) | Stav modelu |",
        "| --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for row in period_rows:
        lines.append(
            f"| {row['period_start']}–{row['period_end']} | "
            f"{format_number(row['model_weighted_main_tax_pool_czk'])} | "
            f"{format_number(row['modelled_main_shared_tax_revenue_czk'])} | "
            f"{format_number(row['modelled_employment_shared_tax_revenue_czk'])} | "
            f"{format_number(row['modelled_total_shared_tax_revenue_czk'])} | "
            f"`{row['modelled_total_shared_tax_revenue_status']}` |"
        )
    lines += [
        "",
        "Model používá oficiální národní statutární hrubé výnosy Finanční správy podle kategorií "
        "(DPH, DPFO ze závislé činnosti, DPFO srážková, DPFO z přiznání včetně paušální "
        "daně a DPPO z přiznání) a zákonnou sazbu podle připnutého znění zákona "
        "(25,84 % pro rok 2023, 24,92 % pro rok 2024, 24,16 % pro rok 2025, 25,93 % pro "
        "rok 2026). Roční národní výnos se pro dílčí období rozkládá rovnoměrně podle "
        "kalendářních dnů; podrobný základ je v [model_basis.csv](model_basis.csv). "
        "Daň z nemovitých věcí, daň z neočekávaných zisků, silniční daň, hazardní a "
        "loterijní odvody, sankce a agregátní převody obcím se jako základ nepoužívají. "
        + _comparison_report_text(validation)
        + "Zaměstnanecký model používá samostatných 1,5 % DPFO ze závislé činnosti. "
        "Nejde o právní nárok, závazný rozpočtový výpočet ani výnos přiřazený bez "
        "aproximace konkrétnímu období.",
        "",
        "## Pozorované roční daňové příjmy",
        "",
        "| Rok | Pokrytí zákonnými obdobími | Ověřené režimy | Pozorované sdílené daně (Kč) | "
        "Stav sdílených | Pozorované celkové daňové příjmy (Kč) | Stav celkových |",
        "| ---: | --- | --- | ---: | --- | ---: | --- |",
    ]
    for row in observed_rows:
        lines.append(
            f"| {row['year']} | `{row['statutory_coverage_status']}` | "
            f"{row['verified_regime_ids'] or '—'} | "
            f"{format_number(row['observed_shared_tax_revenue_czk'])} | "
            f"`{row['observed_shared_tax_revenue_status']}` | "
            f"{format_number(row['observed_total_tax_revenue_czk'])} | "
            f"`{row['observed_total_tax_revenue_status']}` |"
        )
    lines += [
        "",
        "Pozorované hodnoty se načítají validovanou cestou společnou s financemi "
        "(kontrola UCJED entity, IČO, úplného prosincového období, typu výkazu, duplicit "
        "a null řádků). Roční pozorování nelze přiřadit dílčímu období jedné vyhlášky; "
        "hodnoty za nedokončený běžný rok se nepovažují za konečné. Podrobnosti jsou v "
        "[observed_annual.csv](observed_annual.csv) a [observed_tax_items.csv]"
        "(observed_tax_items.csv).",
        "",
        "## Marginální efekt změny počtu obyvatel",
        "",
        "| Období | Δ obyvatel | Stav | Podíl před (%) | Δ podílu (p.b.) | "
        "Meze Δ podílu (p.b.) | Δ modelu (Kč) | Meze Δ modelu (Kč) | "
        "Změna výměry / pásma |",
        "| --- | ---: | --- | ---: | ---: | --- | ---: | --- | --- |",
    ]
    for row in marginal_rows:
        lines.append(
            f"| {row['period_start']}–{row['period_end']} | "
            f"{format_number(row['delta_population'])} | `{row['status']}` | "
            f"{format_number(row['baseline_share_main_pct'], 6)} | "
            f"{format_number(row['share_delta_pct_points'], 6)} | "
            f"{format_number(row['share_delta_pct_points_lower'], 6)} – "
            f"{format_number(row['share_delta_pct_points_upper'], 6)} | "
            f"{format_number(row['modelled_revenue_delta_czk'])} | "
            f"{format_number(row['modelled_revenue_delta_czk_lower'])} – "
            f"{format_number(row['modelled_revenue_delta_czk_upper'])} | "
            f"{'výměra' if row['counted_area_changed'] else 'bez změny'}"
            f"{', pásmo' if row['progressive_bracket_changed'] else ''} |"
        )
    lines += [
        "",
        "Marginální efekt je částečný konečný rozdíl při nezměněném počtu obyvatel "
        "všech ostatních obcí se znovu vypočtenými národními jmenovateli. U cap-binding "
        "obcí se používá validovaná oficiální hrubá katastrální výměra; pokud není "
        "dostupná nebo je nejistá, je výsledek označen jako nejistý s mezemi, nikoli "
        "přesný. Nejde o populační prognózu ani o dlouhodobou fiskální projekci; plné "
        "hodnoty jsou v [marginals.csv](marginals.csv).",
        "",
        "## Ověření, zdroje a omezení",
        "",
        "- [Vstupy a zdrojové odkazy](sources.json), [evidence](evidence.json), "
        "[období a podíly](periods.csv), [modelový základ](model_basis.csv), "
        "[marginální efekty](marginals.csv) a [validace](validation.json).",
    ]
    for period_id, check in validation["checks"].items():
        reconciliation = check["annex_reconciliation"]
        crosscheck = check["population_crosscheck"]
        cadastral = check["cadastral_area_baseline"]
        lines.append(
            f"- Období `{period_id}`: vyhláška `{check['decree_number']}` – "
            f"`{reconciliation['status']}` (max. chyba hlavního podílu "
            f"{reconciliation['max_main_error_pct_points']}); ČSÚ obyvatelé – "
            f"`{crosscheck['status']}`; katastrální výměra – `{cadastral['status']}`; "
            f"ukončení platnosti – `{check['termination_check']['status']}`; "
            f"zákon – `{check['act_validation']['status']}`."
        )
    for issue in validation["issues"]:
        lines.append(
            f"- Nález: `{issue.get('check')}` – {json.dumps(issue, ensure_ascii=False)}."
        )
    if validation["limitations"]:
        lines.append(
            "- Omezení: " + ", ".join(f"`{item}`" for item in validation["limitations"]) + "."
        )
    lines += [
        "- Právní rámec: "
        + config["legal_framework"].get("act", "neuvedeno").rstrip(".")
        + ". "
        + config["calculation_policy"].get("unsupported_period_note", ""),
        "- Školní a zaměstnanecké vstupy jsou převzaty z oficiální přílohy vyhlášky; "
        "populace se křížově ověřuje proti otevíracímu stavu ČSÚ OBY02A (ukazatel 2406P) "
        "a hrubá katastrální výměra proti ČSÚ RSO03A.",
        "- Výstup neobsahuje dlouhodobé fiskální projekce, RUD scénáře ani veřejnou "
        "publikaci; schválení k publikaci zůstává `pending`.",
    ]
    (destination / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def fingerprint(parameters, manifest, missing):
    inputs = json_ready({
        "request": parameters,
        "source_hashes": {key: val["sha256"] for key, val in manifest.items()},
        "source_failures": missing,
        "code": run_store.package_code(
            "schemas/cz-rud-sources.json", "config/rud_parameters.yaml"
        ),
        "runtime": run_store.runtime_versions(
            "duckdb",
            "polars",
            "PyYAML",
            "jsonschema",
            "xlrd",
            "pypdf",
            "municipal-development-framework",
        ),
    })
    return run_store.analytical_fingerprint(inputs), inputs


def reusable_checkpoint(out, digest):
    """Verified earlier run with at least one usable year or period, or ``None``."""
    checkpoint = run_store.verify_existing(
        out, digest, states=ACCEPTED_RUN_STATES, required=REQUIRED_OUTPUT_FILES
    )
    if checkpoint is None or not checkpoint.get("usable_periods"):
        return None
    return checkpoint


def _write_table(path, fields, rows):
    if rows:
        write_csv(path, [{field: row.get(field) for field in fields} for row in rows])
    else:
        path.write_text(";".join(fields) + "\n", encoding="utf-8")


def run(
    query,
    *,
    district,
    first,
    last,
    out,
    cache,
    offline=False,
    refresh=False,
    parameters=None,
    as_of=None,
):
    today = date.today()
    if first > last or last > today.year:
        raise ValueError(
            "Historical RUD window must cover requested years up to the current year"
        )
    as_of_date = today if as_of is None else as_of
    if isinstance(as_of_date, str):
        as_of_date = date.fromisoformat(as_of_date)
    out, cache = Path(out), Path(cache)
    config, parameters_meta = load_parameters(parameters)
    requested_years = list(range(first, last + 1))
    window = periods_for_window(config, first, last, as_of_date)
    periods = window["periods"]
    if not periods:
        raise ValueError(
            "No verified historical RUD legislative period overlaps the requested years; "
            "unsupported periods are not extrapolated"
        )
    overlapping_observed_years, final_observed_years, incomplete_observed_years = (
        observed_year_sets(periods, requested_years, as_of_date)
    )
    static_sources = rud_sources.catalogue(final_observed_years)
    territory_spec = {"municipal_territories": static_sources.pop("municipal_territories")}
    checkpoint_path = out / "checkpoint.json"
    paths, manifest, missing = rud_sources.acquire_static(
        territory_spec, cache, offline=offline, refresh=refresh
    )
    if "municipal_territories" not in paths:
        write_json(
            checkpoint_path,
            {"state": "municipality_identification_blocked", "missing": missing},
        )
        raise ValueError(
            f"Cannot identify municipality: {missing['municipal_territories']}"
        )
    municipality = finance_sources.identify_municipality(
        paths["municipal_territories"], query, district, last
    )
    code = municipality["code"]
    LOG.info("Obec %s (%s)", municipality["name"], code)
    rest_paths, rest_manifest, rest_missing = rud_sources.acquire_static(
        static_sources, cache, offline=offline, refresh=refresh
    )
    paths.update(rest_paths)
    manifest.update(rest_manifest)
    missing.update(rest_missing)
    document_specifications = rud_sources.document_specs(config)
    document_paths, document_manifest, document_missing = rud_sources.acquire_documents(
        document_specifications, cache, offline=offline, refresh=refresh
    )
    paths.update(document_paths)
    manifest.update(document_manifest)
    missing.update(document_missing)
    regime_by_decree = {regime["decree_number"]: regime for regime in config["regimes"]}
    selected_decrees = {}

    def register_decree(decree_number):
        if decree_number in selected_decrees:
            return
        entry = regime_by_decree.get(decree_number)
        if entry is None:
            return
        selected_decrees[decree_number] = entry
        if entry.get("terminated_by"):
            register_decree(entry["terminated_by"])

    for period in periods:
        register_decree(period["decree_number"])
    decree_paths, decree_manifest, decree_missing = rud_sources.acquire_decrees(
        list(selected_decrees.values()),
        cache,
        offline=offline,
        refresh=refresh,
    )
    paths.update(decree_paths)
    manifest.update(decree_manifest)
    missing.update(decree_missing)
    period_identity = [
        {
            "period_id": period["period_id"],
            "regime_id": period["id"],
            "allocation_year": period["allocation_year"],
            "period_start": period["period_start"],
            "period_end": period["period_end"],
            "period_clipped_to_requested_window": period[
                "period_clipped_to_requested_window"
            ],
            "period_clipped_to_as_of_date": period["period_clipped_to_as_of_date"],
        }
        for period in periods
    ]
    parameters_identity = {
        "municipality": municipality,
        "first": first,
        "last": last,
        "as_of_date": as_of_date,
        "rud_parameters": {
            "version": parameters_meta["version"],
            "sha256": parameters_meta["sha256"],
        },
        "requested_years": requested_years,
        "periods": period_identity,
        "coverage": {
            "coverage_intervals": window["coverage_intervals"],
            "unverified_gaps": window["unverified_gaps"],
            "years_incomplete_by_as_of": window["years_incomplete_by_as_of"],
        },
    }
    digest, identity = fingerprint(parameters_identity, manifest, missing)
    reused = reusable_checkpoint(out, digest)
    if reused is not None:
        LOG.info("Používám ověřený checkpoint")
        return reused, True
    destination = run_store.start_in_place(out, digest)
    write_json(
        destination / "sources.json",
        {
            "verified_objects": manifest,
            "unavailable": missing,
            "parameters_configuration": parameters_meta,
        },
    )
    checkpoint = {
        "state": "sources_pinned",
        "fingerprint": digest,
        "result_directory": f"results/{digest}",
    }
    write_json(checkpoint_path, checkpoint)
    issues = []
    limitations = set()
    material_failure = False
    if window["unverified_gaps"]:
        issues.append(
            {
                "check": "unverified_legislative_periods_not_calculated",
                "gaps": window["unverified_gaps"],
                "years_with_unverified_periods": window[
                    "years_with_unverified_periods"
                ],
            }
        )
        limitations.add("unverified_legislative_periods_not_calculated")
    if window["years_incomplete_by_as_of"]:
        issues.append(
            {
                "check": "as_of_date_incomplete_year",
                "years": window["years_incomplete_by_as_of"],
                "as_of_date": as_of_date.isoformat(),
            }
        )
        limitations.add("as_of_date_incomplete_year")
    act_validation = _validate_acts(config, paths)
    act_parsed = {
        act_id: item["parsed"]
        for act_id, item in act_validation.items()
        if item.get("parsed") is not None
    }
    for act_id, item in act_validation.items():
        if item["status"] != Value.VALIDATED:
            issues.append(
                {
                    "check": f"act_version_{item['status']}",
                    "act_version_id": act_id,
                    "errors": item["errors"],
                }
            )
            limitations.add("act_version_validation_limitations")
    parsed_decrees = {}
    decree_parse_errors = {}
    for decree_number, entry in selected_decrees.items():
        if entry["source_adapter"] == "esbirka":
            source_id = rud_sources.decree_pin_name(entry)
            if source_id not in paths:
                continue
            try:
                decree = rud_rules.read_esbirka_decree(paths[source_id])
                decree["source_ids"] = [source_id]
                parsed_decrees[decree_number] = decree
            except (ValueError, KeyError, OSError) as error:
                decree_parse_errors[decree_number] = str(error)
        else:
            mf_name = f"rud_mf_decree_{entry['sb_number']}_{entry['sb_year']}"
            annex_name = f"rud_mf_annex_{entry['sb_number']}_{entry['sb_year']}"
            if mf_name not in paths or annex_name not in paths:
                continue
            try:
                decree_text = rud_sources.parse_mf_decree_html(paths[mf_name])
                annex = rud_sources.read_annex_xlsx(paths[annex_name])
                decree = {
                    **decree_text,
                    **annex,
                    "source_ids": [mf_name, annex_name],
                }
                parsed_decrees[decree_number] = decree
            except (ValueError, KeyError, OSError) as error:
                decree_parse_errors[decree_number] = str(error)
    for decree_number, error in sorted(decree_parse_errors.items()):
        issues.append(
            {
                "check": "decree_source_rejected",
                "decree_number": decree_number,
                "reason": error,
            }
        )
        limitations.add("decree_source_rejected")
    population_reference_years = sorted(
        {period["reference_dates"]["population"].year for period in periods}
    )
    opening_population = None
    if "csu_population" in paths:
        try:
            opening_population = finance_sources.load_opening_population_table(
                paths["csu_population"], population_reference_years
            )
        except (ValueError, OSError) as error:
            issues.append(
                {"check": "population_crosscheck_rejected", "reason": str(error)}
            )
            limitations.add("population_crosscheck_unavailable")
    else:
        issues.append(
            {
                "check": "source_unavailable",
                "source": "csu_population",
                "reason": missing.get("csu_population", "unavailable"),
            }
        )
        limitations.add("population_crosscheck_unavailable")
    cadastral_table = None
    if "csu_cadastral_area" in paths:
        cadastral_years = sorted(
            {
                period["cadastral_area_source_year"]
                for period in periods
            }
            | {
                period["reference_dates"]["area"].year - 1
                for period in periods
            }
        )
        try:
            cadastral_table = rud_sources.load_cadastral_area_table(
                paths["csu_cadastral_area"], cadastral_years
            )
        except (ValueError, OSError) as error:
            issues.append(
                {"check": "cadastral_area_source_rejected", "reason": str(error)}
            )
            limitations.add("cadastral_area_source_unavailable")
    else:
        issues.append(
            {
                "check": "source_unavailable",
                "source": "csu_cadastral_area",
                "reason": missing.get("csu_cadastral_area", "unavailable"),
            }
        )
        limitations.add("cadastral_area_source_unavailable")
    fa_data = None
    if "fa_statutory_gross_revenue" in paths:
        try:
            fa_data = rud_sources.load_fa_statutory_gross_revenue(
                paths["fa_statutory_gross_revenue"]
            )
        except (ValueError, OSError, KeyError) as error:
            issues.append(
                {
                    "check": "fa_statutory_gross_revenue_rejected",
                    "reason": str(error),
                }
            )
            limitations.add("model_tax_base_unavailable")
    else:
        issues.append(
            {
                "check": "source_unavailable",
                "source": "fa_statutory_gross_revenue",
                "reason": missing.get("fa_statutory_gross_revenue", "unavailable"),
            }
        )
        limitations.add("model_tax_base_unavailable")
    legacy_tax_data = None
    if "fa_tax_collections" in paths:
        try:
            legacy_tax_data = rud_sources.load_fa_tax_collections(
                paths["fa_tax_collections"]
            )
        except (ValueError, OSError) as error:
            issues.append(
                {"check": "fa_tax_collections_rejected", "reason": str(error)}
            )
            limitations.add("legacy_tax_base_verification_unavailable")
    else:
        issues.append(
            {
                "check": "source_unavailable",
                "source": "fa_tax_collections",
                "reason": missing.get("fa_tax_collections", "unavailable"),
            }
        )
        limitations.add("legacy_tax_base_verification_unavailable")
    tax_base_comparison = None
    if fa_data is not None and legacy_tax_data is not None:
        tax_base_comparison = rud_sources.compare_tax_bases(
            legacy_tax_data, fa_data
        )
        comparison_status = tax_base_comparison["status"]
        if comparison_status == TaxBaseComparison.UNRESOLVED:
            material_failure = True
            issues.append(
                {
                    "check": "tax_base_scope_mismatch_unresolved",
                    "unresolved": tax_base_comparison["unresolved_mismatches"],
                }
            )
            limitations.add("tax_base_scope_mismatch_unresolved")
        elif comparison_status == TaxBaseComparison.RESOLVED:
            limitations.add("legacy_tax_base_scope_differences_documented")
        elif comparison_status == TaxBaseComparison.PARTIAL:
            issues.append(
                {
                    "check": "legacy_tax_base_comparison_partial",
                    "complete_statutory_years": tax_base_comparison[
                        "complete_statutory_years"
                    ],
                    "legacy_coverage_years": tax_base_comparison[
                        "legacy_coverage_years"
                    ],
                    "years_compared": tax_base_comparison["years_compared"],
                    "missing_statutory_years": tax_base_comparison[
                        "missing_statutory_years"
                    ],
                }
            )
            limitations.add("legacy_tax_base_comparison_partial")
        else:
            issues.append(
                {
                    "check": "legacy_tax_base_comparison_unavailable",
                    "comparison_status": comparison_status,
                    "complete_statutory_years": tax_base_comparison[
                        "complete_statutory_years"
                    ],
                    "legacy_coverage_years": tax_base_comparison[
                        "legacy_coverage_years"
                    ],
                    "years_compared": tax_base_comparison["years_compared"],
                    "missing_statutory_years": tax_base_comparison[
                        "missing_statutory_years"
                    ],
                }
            )
            limitations.add("legacy_tax_base_verification_unavailable")
    limitations.add("model_uses_uniform_daily_accrual_approximation")
    limitations.add("observed_annual_values_not_period_attributable")
    limitations.add("pupil_and_employee_inputs_from_decree_only")
    limitations.add("property_size_coefficient_not_applicable")
    limitations.add("no_long_term_projections_or_publication")
    entities_by_year = {}
    if final_observed_years:
        if "monitor_ucjed" in paths:
            try:
                registry, _schema = finance_ingest.accounting_records(
                    paths["monitor_ucjed"], {code}, final_observed_years
                )
                for year in final_observed_years:
                    record = registry.get((year, code))
                    if record is not None:
                        entities_by_year[year] = record
                missing_entities = [
                    year for year in final_observed_years if year not in entities_by_year
                ]
                if missing_entities:
                    issues.append(
                        {
                            "check": "observed_accounting_entity_missing",
                            "years": missing_entities,
                            "municipality_code": code,
                        }
                    )
                    limitations.add("observed_revenue_unavailable")
            except (ValueError, OSError) as error:
                issues.append(
                    {"check": "monitor_registry_rejected", "reason": str(error)}
                )
                limitations.add("observed_revenue_unavailable")
        else:
            issues.append(
                {
                    "check": "source_unavailable",
                    "source": "monitor_ucjed",
                    "reason": missing.get("monitor_ucjed", "unavailable"),
                }
            )
            limitations.add("observed_revenue_unavailable")
    observed_rows, observed_item_rows, observed_checks = [], [], {}
    for year in overlapping_observed_years:
        coverage_status, regime_ids = year_coverage_status(year, periods)
        if year in incomplete_observed_years:
            reason = "incomplete_calendar_year_not_final"
            observed = rud_observed.empty_observed(
                "incomplete_calendar_year_not_final", reason
            )
            observed["tax_revenue_detail"]["status"] = "incomplete_calendar_year_not_final"
            y_issues = [
                {
                    "check": "observed_year_incomplete_not_final",
                    "year": year,
                    "reason": reason,
                }
            ]
            limitations.add("incomplete_current_year_observations_not_final")
        else:
            entity = entities_by_year.get(year)
            finm_name = f"monitor_finm_{year}"
            y_issues = []
            if entity is None:
                observed = rud_observed.empty_observed(
                    Value.UNAVAILABLE, "accounting_entity_unavailable"
                )
                result_status = Value.UNAVAILABLE
            elif finm_name not in paths:
                observed = rud_observed.empty_observed(
                    Value.UNAVAILABLE,
                    missing.get(finm_name, "monitor_finm_source_unavailable"),
                )
                result_status = Value.UNAVAILABLE
            else:
                observed = rud_observed.observed_tax_revenue(
                    paths[finm_name], year, code, entity["entity"], entity["ico"]
                )
                result_status = observed["validation_status"]
            if result_status == Value.REJECTED:
                y_issues.append(
                    {
                        "check": "observed_revenue_rejected",
                        "year": year,
                        "errors": observed.get("errors"),
                    }
                )
                limitations.add("observed_revenue_rejected")
            elif result_status != Value.VALIDATED:
                if observed["shared_status"] != Value.OBSERVED:
                    y_issues.append(
                        {
                            "check": "observed_shared_tax_not_complete",
                            "year": year,
                            "status": observed["shared_status"],
                            "reason": observed.get("shared_reason"),
                            "missing_items": observed.get("missing_shared_items"),
                            "null_items": observed.get("null_shared_items"),
                        }
                    )
                    limitations.add("observed_revenue_incomplete")
                if observed["tax_revenue_status"] != Value.OBSERVED:
                    y_issues.append(
                        {
                            "check": "observed_total_tax_unavailable",
                            "year": year,
                            "status": observed["tax_revenue_status"],
                            "reason": observed.get("tax_revenue_reason"),
                        }
                    )
                    limitations.add("observed_revenue_incomplete")
            if entity is not None:
                for item in rud_observed.SHARED_ITEMS:
                    detail = observed["item_details"][item]
                    observed_item_rows.append(
                        {
                            "municipality_code": code,
                            "year": year,
                            "item": item,
                            "amount_czk": detail.get("amount_czk"),
                            "status": detail["status"],
                            "row_count": detail.get("row_count"),
                            "observed_row_count": detail.get("observed_row_count"),
                            "null_row_count": detail.get("null_row_count"),
                            "monitor_entity_id": entity["entity"],
                            "monitor_ico": entity["ico"],
                        }
                    )
        observed_rows.append(
            {
                "municipality_code": code,
                "municipality_name": municipality["name"],
                "year": year,
                "legislative_coverage_status": coverage_status,
                "legislative_regime_ids": ";".join(regime_ids),
                "statutory_coverage_status": coverage_status,
                "verified_regime_ids": ";".join(regime_ids),
                "observed_shared_tax_revenue_czk": observed.get("shared_receipts_czk"),
                "observed_shared_tax_partial_czk": observed.get(
                    "partial_shared_receipts_czk"
                ),
                "observed_shared_tax_revenue_status": observed["shared_status"],
                "observed_shared_tax_reason": observed.get("shared_reason"),
                "observed_total_tax_revenue_czk": observed.get("tax_revenue_czk"),
                "observed_total_tax_revenue_status": observed["tax_revenue_status"],
                "observed_total_tax_reason": observed.get("tax_revenue_reason"),
                "observed_monitor_entity_id": (
                    entities_by_year.get(year, {}).get("entity")
                ),
                "observed_monitor_ico": entities_by_year.get(year, {}).get("ico"),
                "source_ids": ";".join(observed.get("source_ids") or []),
                "validation_status": observed.get("validation_status"),
                "reason": observed.get("reason"),
            }
        )
        observed_checks[str(year)] = {
            "legislative_coverage_status": coverage_status,
            "legislative_regime_ids": regime_ids,
            "statutory_coverage_status": coverage_status,
            "verified_regime_ids": regime_ids,
            "status": observed["shared_status"],
            "shared_status": observed["shared_status"],
            "shared_reason": observed.get("shared_reason"),
            "tax_revenue_status": observed["tax_revenue_status"],
            "tax_revenue_reason": observed.get("tax_revenue_reason"),
            "validation_status": observed.get("validation_status"),
            "reason": observed.get("reason"),
            "shared_receipts_czk": observed.get("shared_receipts_czk"),
            "partial_shared_receipts_czk": observed.get(
                "partial_shared_receipts_czk"
            ),
            "tax_revenue_czk": observed.get("tax_revenue_czk"),
            "missing_shared_items": observed.get("missing_shared_items"),
            "null_shared_items": observed.get("null_shared_items"),
            "item_details": observed.get("item_details"),
            "tax_revenue_detail": observed.get("tax_revenue_detail"),
            "errors": observed.get("errors"),
            "source_ids": observed.get("source_ids"),
            "accounting_entity": entities_by_year.get(year),
            "issues": y_issues,
        }
        issues.extend(y_issues)
    rows, marginal_rows, model_basis_rows, checks = [], [], [], {}
    rejected_periods = []
    for period in periods:
        period_id = period["period_id"]
        y_issues = []
        y_limitations = set()
        decree = parsed_decrees.get(period["decree_number"])
        if decree is None:
            reason = decree_parse_errors.get(
                period["decree_number"],
                missing.get(
                    f"rud_decree_{period['sb_number']}_{period['sb_year']}"
                    if period["source_adapter"] == "esbirka"
                    else f"rud_mf_decree_{period['sb_number']}_{period['sb_year']}",
                    "decree_source_unavailable",
                ),
            )
            y_issues.append(
                {
                    "check": "decree_source_unavailable",
                    "period_id": period_id,
                    "reason": reason,
                }
            )
            rejected_periods.append({"period_id": period_id, "reason": reason})
            issues.extend(y_issues)
            limitations.add("decree_source_unavailable")
            continue
        act_id = period["act_version_id"]
        if act_id not in act_parsed or act_validation[act_id]["status"] != Value.VALIDATED:
            reason = "regime_act_version_not_validated"
            y_issues.append(
                {
                    "check": "act_version_validation_failed",
                    "period_id": period_id,
                    "act_version_id": act_id,
                }
            )
            rejected_periods.append({"period_id": period_id, "reason": reason})
            issues.extend(y_issues)
            limitations.add("act_version_validation_failed")
            continue
        try:
            decree_checks, reconciliation = _validate_decree(
                period, decree, act_parsed, config
            )
        except (ValueError, KeyError, OSError) as error:
            y_issues.append(
                {
                    "check": "decree_validation_failed",
                    "period_id": period_id,
                    "reason": str(error),
                }
            )
            rejected_periods.append({"period_id": period_id, "reason": str(error)})
            issues.extend(y_issues)
            limitations.add("decree_validation_failed")
            continue
        termination_check = _termination_check(period, parsed_decrees)
        if termination_check["status"] not in {
            Value.VALIDATED,
            "not_applicable_open_ended_as_of_date",
        }:
            reason = termination_check.get("detail") or termination_check["status"]
            y_issues.append(
                {
                    "check": "termination_validation_failed",
                    "period_id": period_id,
                    "termination_check": termination_check,
                }
            )
            rejected_periods.append({"period_id": period_id, "reason": reason})
            issues.extend(y_issues)
            limitations.add("termination_validation_failed")
            continue
        row = decree["records"].get(code)
        if row is None:
            reason = "municipality_missing_from_official_annex"
            y_issues.append(
                {
                    "check": reason,
                    "period_id": period_id,
                    "municipality_code": code,
                }
            )
            rejected_periods.append({"period_id": period_id, "reason": reason})
            issues.extend(y_issues)
            limitations.add(reason)
            continue
        parameters_values = _regime_parameters(period)
        all_rows = list(decree["records"].values())
        denominators = rud_rules.national_denominators(
            all_rows,
            city_factors=parameters_values["city_factors"],
            progressive_steps=parameters_values["progressive_steps"],
        )
        components = rud_rules.components(
            row,
            denominators,
            weights=parameters_values["weights"],
            city_factors=parameters_values["city_factors"],
            progressive_steps=parameters_values["progressive_steps"],
        )
        main_difference = components["main_pct"] - row.share_pct
        focus_share_ok = abs(main_difference) <= SHARE_TOLERANCE
        employment_difference = (
            None
            if components["employment_pct"] is None or row.employment_share_pct is None
            else components["employment_pct"] - row.employment_share_pct
        )
        employment_ok = (
            employment_difference is not None
            and abs(employment_difference) <= SHARE_TOLERANCE
        )
        if not focus_share_ok:
            material_failure = True
            y_issues.append(
                {
                    "check": "focus_published_share_mismatch",
                    "period_id": period_id,
                    "difference_pct_points": json_ready(main_difference),
                }
            )
            y_limitations.add("focus_published_share_mismatch")
        if not employment_ok:
            material_failure = True
            y_issues.append(
                {
                    "check": "focus_published_employment_share_mismatch",
                    "period_id": period_id,
                    "difference_pct_points": json_ready(employment_difference),
                }
            )
            y_limitations.add("focus_employment_share_mismatch")
        population_year = period["reference_dates"]["population"].year
        csu_check = _population_crosscheck(
            decree["records"], code, population_year, opening_population
        )
        if csu_check["status"] == "mismatched":
            material_failure = True
            y_issues.append(
                {
                    "check": "population_crosscheck_mismatch",
                    "period_id": period_id,
                    "reference_year": population_year,
                    "mismatch_count": csu_check["mismatch_count"],
                    "focus_match": csu_check["focus_match"],
                }
            )
            y_limitations.add("population_crosscheck_mismatch")
        elif csu_check["status"] in {"incomplete", Value.UNAVAILABLE}:
            y_issues.append(
                {
                    "check": f"population_crosscheck_{csu_check['status']}",
                    "period_id": period_id,
                    "reference_year": population_year,
                    "missing_in_csu": csu_check.get("missing_in_csu"),
                }
            )
            y_limitations.add(f"population_crosscheck_{csu_check['status']}")
        declared_area_year = period["reference_dates"]["area"].year - 1
        cadastral_check = _cadastral_baseline(
            decree["records"],
            code,
            period,
            cadastral_table,
            declared_area_year,
        )
        if cadastral_check["status"] != Value.VALIDATED:
            y_issues.append(
                {
                    "check": "cadastral_area_baseline_limitation",
                    "period_id": period_id,
                    "status": cadastral_check["status"],
                    "selected_source_year": cadastral_check["selected_source_year"],
                    "declared_source_year": cadastral_check["declared_source_year"],
                    "mismatch_count": cadastral_check["mismatch_count"],
                    "missing_count": cadastral_check["missing_count"],
                }
            )
            y_limitations.add(
                f"cadastral_area_{cadastral_check['status']}"
            )
        if cadastral_check["declaration_discrepancy"]:
            y_limitations.add("cadastral_declared_reference_date_mismatch")
        model = _model_basis(period, config, act_validation, fa_data)
        for segment in model["segments"]:
            model_basis_rows.append(segment)
        if model["status"] != Value.MODELLED:
            y_issues.append(
                {
                    "check": "modelled_revenue_unavailable",
                    "period_id": period_id,
                    "reason": model["reason"],
                }
            )
            y_limitations.add("modelled_revenue_unavailable")
        raw_options = [
            Decimal(str(value))
            for value in cadastral_check.get("focus_raw_area_options_ha") or []
        ]
        sensitivity = {}
        for delta in (1, -1):
            try:
                sensitivity[delta] = rud_rules.population_sensitivity(
                    row,
                    all_rows,
                    delta,
                    weights=parameters_values["weights"],
                    city_factors=parameters_values["city_factors"],
                    progressive_steps=parameters_values["progressive_steps"],
                    raw_area_options=raw_options or None,
                    main_tax_pool_czk=(
                        model["weighted_main_tax_pool_czk"]
                        if model["status"] == Value.MODELLED
                        else None
                    ),
                )
            except ValueError as error:
                y_issues.append(
                    {
                        "check": "marginal_effect_failed",
                        "period_id": period_id,
                        "delta_population": delta,
                        "reason": str(error),
                    }
                )
                y_limitations.add("marginal_effect_unavailable")
        if any(
            item["status"] == Value.UNCERTAIN_RAW_AREA for item in sensitivity.values()
        ):
            y_limitations.add("marginal_effect_bounded_uncertain_raw_area")
        for delta, item in sensitivity.items():
            marginal_rows.append(_marginal_row(period, code, delta, item, model))
        rows.append(
            _period_row(
                period,
                code,
                municipality,
                row,
                components,
                denominators,
                model,
                model["segments"],
                opening_population,
                csu_check,
                cadastral_check,
                sensitivity.get(1),
                sensitivity.get(-1),
            )
        )
        termination_source_id = None
        if termination_check.get("terminating_decree"):
            terminator_entry = next(
                (
                    entry
                    for entry in config["regimes"]
                    if entry["decree_number"] == period["terminated_by"]
                ),
                None,
            )
            if terminator_entry is not None:
                termination_source_id = (
                    f"rud_decree_{terminator_entry['sb_number']}_"
                    f"{terminator_entry['sb_year']}"
                    if terminator_entry["source_adapter"] == "esbirka"
                    else f"rud_mf_decree_{terminator_entry['sb_number']}_"
                    f"{terminator_entry['sb_year']}"
                )
        checks[period_id] = {
            "period_id": period_id,
            "regime_id": period["id"],
            "decree_number": period["decree_number"],
            "decree_source_id": decree["source_ids"][0],
            "decree_source_ids": decree["source_ids"],
            "allocation_year": period["allocation_year"],
            "period_start": period["period_start"],
            "period_end": period["period_end"],
            "regime_valid_from": period["valid_from"],
            "regime_valid_to": period["valid_to"],
            "terminated_by": period["terminated_by"],
            "period_clipped_to_requested_window": period[
                "period_clipped_to_requested_window"
            ],
            "period_clipped_to_as_of_date": period["period_clipped_to_as_of_date"],
            "act_version_id": act_id,
            "act_validation": {
                "status": act_validation[act_id]["status"],
                "checks": act_validation[act_id]["checks"],
            },
            "decree_checks": decree_checks,
            "termination_check": {
                **termination_check,
                "terminating_decree_source_id": termination_source_id,
            },
            "annex_reconciliation": {
                "status": Value.VALIDATED,
                **reconciliation,
                "statutory_input_validation_status": Value.VALIDATED,
            },
            "focus_published_share": {
                "status": Value.VALIDATED if focus_share_ok else Check.FAILED,
                "published_share_main_pct": row.share_pct,
                "recomputed_share_main_pct": components["main_pct"],
                "difference_pct_points": main_difference,
                "tolerance_pct_points": SHARE_TOLERANCE,
            },
            "focus_employment_share": {
                "status": Value.VALIDATED
                if employment_ok
                else ("not_checked" if employment_difference is None else Check.FAILED),
                "published_share_employment_pct": row.employment_share_pct,
                "recomputed_share_employment_pct": components["employment_pct"],
                "difference_pct_points": employment_difference,
                "tolerance_pct_points": SHARE_TOLERANCE,
            },
            "statutory_input_validation": {
                "status": Value.VALIDATED,
                "annex_municipalities_validated": len(decree["records"]),
                "focus_population": row.population,
                "focus_counted_area_ha": row.area,
                "area_within_10ha_per_resident_cap": (
                    row.area <= Decimal(10) * row.population
                ),
                "focus_pupils": row.pupils,
                "focus_employees": row.employees,
            },
            "population_crosscheck": csu_check,
            "cadastral_area_baseline": cadastral_check,
            "modelled_revenue": {
                "status": model["status"],
                "reason": model["reason"],
                "scope": MODEL_SCOPE,
                "segments": model["segments"],
                "weighted_main_tax_pool_czk": model["weighted_main_tax_pool_czk"],
                "weighted_employment_tax_pool_czk": model[
                    "weighted_employment_tax_pool_czk"
                ],
            },
            "marginal_effects": {
                "status": Value.VALIDATED if len(sensitivity) == 2 else "incomplete",
                "deltas": sorted(sensitivity),
                "counterfactual_status": {
                    str(delta): item["status"] for delta, item in sensitivity.items()
                },
                "raw_area_status": {
                    str(delta): item["raw_area_status"]
                    for delta, item in sensitivity.items()
                },
                "counted_area_or_bracket_changed": any(
                    item["progressive_bracket_changed"]
                    or item["counted_area_changed_lower"]
                    or item["counted_area_changed_upper"]
                    for item in sensitivity.values()
                ),
            },
            "issues": y_issues,
            "limitations": sorted(y_limitations),
        }
        issues.extend(y_issues)
        limitations.update(y_limitations)
    processed_periods = [
        {
            "id": row["regime_id"],
            "period_start": row["period_start"],
            "period_end": row["period_end"],
        }
        for row in rows
    ]
    for observed in observed_rows:
        status_text, regime_ids = year_coverage_status(observed["year"], processed_periods)
        observed["statutory_coverage_status"] = status_text
        observed["verified_regime_ids"] = ";".join(regime_ids)
        observed_checks[str(observed["year"])].update(
            {
                "statutory_coverage_status": status_text,
                "verified_regime_ids": regime_ids,
            }
        )
    model_base_years = sorted(
        {
            int(segment["year"])
            for segment in model_basis_rows
            if segment.get("status") == Value.MODELLED and segment.get("year") is not None
        }
    )
    comparison_status = (tax_base_comparison or {}).get("status")
    compared_years = set((tax_base_comparison or {}).get("years_compared") or [])
    uncovered_model_years = sorted(set(model_base_years) - compared_years)
    comparison_covers_model_years = (
        bool(model_base_years)
        and not uncovered_model_years
        and comparison_status
        in {TaxBaseComparison.RESOLVED, TaxBaseComparison.PARTIAL}
    )
    if model_base_years and not comparison_covers_model_years:
        issues.append(
            {
                "check": "tax_base_comparison_does_not_cover_model_base_years",
                "model_base_years": model_base_years,
                "compared_years": sorted(compared_years),
                "uncovered_model_years": uncovered_model_years,
                "comparison_status": comparison_status,
            }
        )
        limitations.add("legacy_tax_base_comparison_model_year_uncovered")
    processed = processed_coverage(rows, first, last, window["window_end"])
    if not rows:
        validation = json_ready(
            {
                "status": "no_usable_rud_period",
                "as_of_date": as_of_date,
                "unavailable_sources": missing,
                "issues": issues,
                "years_requested": requested_years,
                "years_fully_covered": window["years_fully_covered"],
                "years_with_unverified_periods": window[
                    "years_with_unverified_periods"
                ],
                "years_incomplete_by_as_of": window["years_incomplete_by_as_of"],
                "unverified_gaps": window["unverified_gaps"],
                "processed_coverage": processed,
                "periods_processed": [],
                "periods_rejected": rejected_periods,
                "limitations": sorted(limitations),
                "parameters_configuration": parameters_meta,
                "act_validation": act_validation,
                "publication_approval": "pending",
            }
        )
        write_json(destination / "validation.json", validation)
        checkpoint.update(
            state="no_usable_rud_period",
            files=run_store.inventory(destination),
        )
        write_json(checkpoint_path, checkpoint)
        raise ValueError("No usable RUD legal period for the requested window")
    if material_failure:
        status = RunState.VALIDATION_FAILED
    elif issues or missing or limitations:
        status = RunState.COMPLETE_WITH_LIMITATIONS
    else:
        status = RunState.COMPLETE
    gap_map = {
        (gap["start"], gap["end"]): gap for gap in window["unverified_gaps"]
    }
    for gap in processed["gaps"]:
        gap_map.setdefault(
            (gap["start"], gap["end"]),
            {
                **gap,
                "reason": "no_processed_verified_period_or_source_validation_failure",
            },
        )
    effective_gaps = [gap_map[key] for key in sorted(gap_map)]
    validation = json_ready(
        {
            "status": status,
            "as_of_date": as_of_date,
            "unavailable_sources": missing,
            "issues": issues,
            "years_requested": requested_years,
            "years_fully_covered": processed["years_fully_covered"],
            "years_with_unverified_periods": sorted(
                set(window["years_with_unverified_periods"])
                | set(processed["years_with_gaps"])
            ),
            "years_incomplete_by_as_of": window["years_incomplete_by_as_of"],
            "coverage_intervals": processed["coverage_intervals"],
            "unverified_gaps": effective_gaps,
            "configured_legal_coverage": {
                "years_fully_covered": window["years_fully_covered"],
                "years_with_unverified_periods": window[
                    "years_with_unverified_periods"
                ],
                "years_incomplete_by_as_of": window["years_incomplete_by_as_of"],
                "coverage_intervals": window["coverage_intervals"],
                "unverified_gaps": window["unverified_gaps"],
            },
            "processed_coverage": processed,
            "periods_processed": [row["period_id"] for row in rows],
            "periods_rejected": rejected_periods,
            "allocation_years_processed": sorted({row["allocation_year"] for row in rows}),
            "parameters_configuration": parameters_meta,
            "act_validation": act_validation,
            "checks": checks,
            "observed_revenue": observed_checks,
            "tax_base_source_verification": json_ready(tax_base_comparison),
            "model_tax_base": {
                "source_id": "fa_statutory_gross_revenue",
                "available_years": sorted(fa_data) if fa_data else [],
                "complete_years": sorted(
                    year for year, item in (fa_data or {}).items() if item.get("complete")
                ),
                "incomplete_years": sorted(
                    year
                    for year, item in (fa_data or {}).items()
                    if not item.get("complete")
                ),
                "unit": "CZK (official statutory gross-revenue workbook)",
                "scope": MODEL_SCOPE,
                "included_categories": [
                    "DPH",
                    "DPPO",
                    "DPFO ze závislé činnosti",
                    "DPFO zvláštní sazba",
                    "DPFO podávajících přiznání",
                ],
                "excluded_categories": [
                    "Daň z nemovitých věcí",
                    "Daň z neočekávaných zisků",
                    "Daň silniční",
                    "spotřební daně",
                    "hazardní daně a technické hry",
                    "sankce, pokuty, příslušenství a ostatní převody",
                ],
                "source_verification": json_ready(tax_base_comparison),
                "model_base_years": model_base_years,
                "compared_years": sorted(compared_years),
                "uncovered_model_years": uncovered_model_years,
                "comparison_covers_model_years": comparison_covers_model_years,
                "monetary_findings_require_comparison_coverage": True,
            },
            "observed_revenue_item_semantics": {
                "shared_items": sorted(rud_observed.SHARED_ITEMS),
                "total_tax_item": "4010",
                "missing_is_not_zero": True,
                "granularity": "calendar_year_observation_not_period_attribution",
                "validated_by": (
                    "shared finance_ingest.load_archive + "
                    "finance_metrics.financial_local_errors"
                ),
            },
            "limitations": sorted(limitations),
            "declared_assumptions": config["assumptions"],
            "declared_limitations": config["limitations"],
            "value_semantics": (
                "null denotes missing or unavailable data; zero denotes an observed zero"
            ),
            "publication_approval": "pending",
        }
    )
    evidence = json_ready(
        _evidence(
            municipality,
            rows,
            observed_rows,
            marginal_rows,
            parameters_meta,
            config,
            validation,
            act_validation,
            checks,
        )
    )
    write_json(destination / "validation.json", validation)
    write_json(destination / "evidence.json", evidence)
    write_json(destination / "run_identity.json", identity)
    write_json(
        destination / "parameters.json",
        json_ready(
            {
                "request": {
                    "query": query,
                    "district": district,
                    "first": first,
                    "last": last,
                    "as_of": as_of_date,
                },
                "municipality": municipality,
                "parameters_configuration": parameters_meta,
                "version": config["version"],
                "effective_from": config["effective_from"],
                "legal_framework": config["legal_framework"],
                "calculation_policy": config["calculation_policy"],
                "assumptions": config["assumptions"],
                "limitations": config["limitations"],
                "regimes": config["regimes"],
                "tax_year_regimes": config["tax_year_regimes"],
                "cadastral_area_source": config["cadastral_area_source"],
                "periods_used": [
                    {
                        "period_id": period["period_id"],
                        "regime_id": period["id"],
                        "decree_number": period["decree_number"],
                        "allocation_year": period["allocation_year"],
                        "period_start": period["period_start"],
                        "period_end": period["period_end"],
                        "regime_valid_from": period["valid_from"],
                        "regime_valid_to": period["valid_to"],
                        "terminated_by": period["terminated_by"],
                        "period_clipped_to_requested_window": period[
                            "period_clipped_to_requested_window"
                        ],
                        "period_clipped_to_as_of_date": period[
                            "period_clipped_to_as_of_date"
                        ],
                    }
                    for period in periods
                ],
                "coverage": {
                    "as_of_date": window["as_of_date"],
                    "window_start": window["window_start"],
                    "window_end": window["window_end"],
                    "coverage_intervals": window["coverage_intervals"],
                    "unverified_gaps": window["unverified_gaps"],
                    "years_fully_covered": window["years_fully_covered"],
                    "years_with_unverified_periods": window[
                        "years_with_unverified_periods"
                    ],
                    "years_incomplete_by_as_of": window["years_incomplete_by_as_of"],
                },
                "observed_years_final": final_observed_years,
                "observed_years_incomplete_not_final": incomplete_observed_years,
                "source_registry": "sources.json",
            }
        ),
    )
    write_csv(destination / "periods.csv", rows)
    marginal_fields = list(marginal_rows[0]) if marginal_rows else [
        "municipality_code",
        "period_id",
        "delta_population",
        "status",
    ]
    _write_table(destination / "marginals.csv", marginal_fields, marginal_rows)
    model_fields = [
        "period_id",
        "year",
        "segment_start",
        "segment_end",
        "days_in_segment",
        "days_in_year",
        "status",
        "reason",
        "main_tax_share_rate",
        "main_tax_base_czk",
        "main_tax_pool_czk",
        "main_pool_weighted_czk",
        "employment_tax_share_rate",
        "employment_tax_base_czk",
        "employment_tax_pool_czk",
        "employment_pool_weighted_czk",
    ]
    _write_table(destination / "model_basis.csv", model_fields, model_basis_rows)
    comparison_fields = [
        "year",
        "category",
        "legacy_inkaso_czk",
        "statutory_gross_revenue_czk",
        "difference_statutory_minus_legacy_czk",
        "difference_pct",
        "resolution",
    ]
    _write_table(
        destination / "tax_base_comparison.csv",
        comparison_fields,
        (tax_base_comparison or {}).get("rows", []),
    )
    observed_fields = [
        "municipality_code",
        "municipality_name",
        "year",
        "legislative_coverage_status",
        "legislative_regime_ids",
        "statutory_coverage_status",
        "verified_regime_ids",
        "observed_shared_tax_revenue_czk",
        "observed_shared_tax_partial_czk",
        "observed_shared_tax_revenue_status",
        "observed_shared_tax_reason",
        "observed_total_tax_revenue_czk",
        "observed_total_tax_revenue_status",
        "observed_total_tax_reason",
        "observed_monitor_entity_id",
        "observed_monitor_ico",
        "source_ids",
        "validation_status",
        "reason",
    ]
    _write_table(
        destination / "observed_annual.csv",
        observed_fields,
        observed_rows,
    )
    observed_item_fields = [
        "municipality_code",
        "year",
        "item",
        "amount_czk",
        "status",
        "row_count",
        "observed_row_count",
        "null_row_count",
        "monitor_entity_id",
        "monitor_ico",
    ]
    _write_table(
        destination / "observed_tax_items.csv",
        observed_item_fields,
        observed_item_rows,
    )
    _report(
        destination,
        rows,
        observed_rows,
        marginal_rows,
        municipality,
        validation,
        config,
        parameters_meta,
    )
    checkpoint.update(
        state=status,
        usable_periods=[row["period_id"] for row in rows],
        usable_allocation_years=sorted({row["allocation_year"] for row in rows}),
        files=run_store.inventory(destination),
    )
    write_json(checkpoint_path, checkpoint)
    if status == RunState.VALIDATION_FAILED:
        raise ValueError(
            "RUD validation failed: official share reconciliation or parameter "
            "validation failed; see validation.json"
        )
    return checkpoint, False
