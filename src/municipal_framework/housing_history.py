"""Compile public census, dwelling and historical mobility evidence."""

import csv
import json
from math import fsum
from pathlib import Path
from statistics import correlation

COMPLETIONS = ("completed_dwellings", "completed_dwellings_family", "completed_dwellings_apartment")


def csv_rows(path):
    with path.open(newline="", encoding="utf-8-sig") as file:
        return list(csv.DictReader(file))


def read_json(path):
    return json.loads(Path(path).read_bytes())


def band_of(age):
    if age < 80:
        start = age // 5 * 5
        return f"{start}_{start + 4}"
    return "80_plus"


def value(items, code, year, indicator):
    return items.get((code, year, indicator), {}).get("value")


def historical_rows(codes, panel, moves, windows):
    for code in codes:
        for first, last in windows:
            years = list(range(first, last + 1))
            records = [panel.get((code, y), {}) for y in years]
            vol = {}
            for field in COMPLETIONS:
                obs = [r.get(field) for r in records]
                vol[field + "_observations"] = sum(x is not None for x in obs)
                vol[field] = fsum(obs) if None not in obs else None
            pops = [r.get("population_midyear") for r in records]
            exposure = fsum(pops) if None not in pops and all(p > 0 for p in pops) else None
            before, after = (
                panel.get((code, first - 1), {}).get("population"),
                records[-1].get("population"),
            )
            for scope in ("combined", "domestic", "international_remainder"):
                for age in ("total", "0_14", "15_64", "65_plus"):
                    counts = [moves.get((code, y, age, scope), {}) for y in years]
                    gross = {}
                    for direction in ("arrivals", "departures"):
                        observed = [float(r[direction]) for r in counts if r.get(direction)]
                        gross[direction] = fsum(observed) if len(observed) == len(years) else None
                        gross[f"{direction}_observations"] = len(observed)
                    yield dict(
                        municipality_code=code,
                        first_year=first,
                        last_year=last,
                        years=len(years),
                        scope=scope,
                        age_group=age,
                        **gross,
                        population_change=float(after - before)
                        if None not in (before, after)
                        else None,
                        **vol,
                        population_exposure=exposure,
                        completions_per_1000=vol[COMPLETIONS[0]] * 1000 / exposure
                        if exposure and vol[COMPLETIONS[0]] is not None
                        else None,
                        housing_method_break=any(r.get("housing_method_break") for r in records),
                        territorial_break=any(r.get("territorial_break") for r in records),
                        census_break=any(r.get("census_break") for r in records),
                    )


def lag_associations(codes, panel, moves, *, first_year=2011, last_year=2024):
    for code in codes:
        for scope, _default_first in (("combined", 2011), ("domestic", 2021)):
            for lag in (-1, 0, 1, 2):
                for outcome in ("arrivals", "departures", "net"):
                    pairs = []
                    for year in range(first_year, last_year + 1):
                        outcome_year = year + lag
                        then = panel.get((code, year), {})
                        future = panel.get((code, outcome_year), {})
                        dwelling, base = (
                            then.get("completed_dwellings"),
                            then.get("population_midyear"),
                        )
                        exposure = future.get("population_midyear")
                        observed = moves.get((code, outcome_year, "total", scope), {})
                        if (
                            not first_year <= outcome_year <= last_year
                            or dwelling is None
                            or base is None
                            or base <= 0
                            or exposure is None
                            or exposure <= 0
                            or then.get("territorial_break")
                            or future.get("territorial_break")
                            or then.get("housing_method_break")
                            or future.get("housing_method_break")
                            or outcome not in observed
                            or observed.get(outcome) is None
                        ):
                            continue
                        pairs.append(
                            (
                                int(year),
                                float(dwelling / base) * 1000,
                                float(observed[outcome]) / float(exposure) * 1000,
                            )
                        )
                    x, y = ([r[1] for r in pairs], [r[2] for r in pairs])
                    result = (
                        correlation(x, y)
                        if len(x) >= 5 and len(set(x)) > 1 and len(set(y)) > 1
                        else None
                    )
                    yield dict(
                        municipality_code=code,
                        scope=scope,
                        outcome=outcome,
                        migration_lag=lag,
                        n=len(pairs),
                        period_first_year=first_year,
                        period_last_year=last_year,
                        construction_years=";".join(str(r[0]) for r in pairs),
                        pearson=result,
                        status="descriptive" if result is not None else "insufficient_pairs",
                    )
