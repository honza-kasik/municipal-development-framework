"""Calibrate public schedules and scope explicit demographic assumptions."""

import csv
from functools import cache
from math import fsum

from municipal_framework.projection import AGE_BANDS, CELLS, SEXES, within_margins

BANDS = tuple(AGE_BANDS)
MATERNAL = ("under_20", "20_24", "25_29", "30_34", "35_39", "40_44", "45_plus")


@cache
def rows(path):
    with path.open(newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def birth_sexes(samples, places, years):
    result = {}
    for code in (*places, "CZ"):
        for year in years:
            for sex in SEXES:
                value = samples.get((code, year, "live_births_by_child_sex", sex, "total"))
                if value is not None:
                    key = (year, sex) if code == "CZ" else (code, year, sex)
                    result[key] = value[0]
    return result


def annual_shape(code, year, orp, broad, annual):
    margins = {(s, b): broad.get((code, year, s, b)) for s in SEXES for b in BANDS}
    donor = {k: annual.get((orp, year, *k)) for k in CELLS}
    if None in margins.values() or None in donor.values():
        return None
    return within_margins(margins, donor)


def exposures(code, years, orp, broad, annual):
    result = {}
    for year in years:
        opening = annual_shape(code, year - 1, orp, broad, annual)
        closing = annual_shape(code, year, orp, broad, annual)
        if opening is not None and closing is not None:
            result[year] = {k: (opening[k] + closing[k]) / 2 for k in CELLS}
    return result


def fertility_reference(vital, geography, years):
    rate = {}
    for a in range(15, 50, 5):
        values = [
            vital.get((geography, y, "maternal_age_fertility_rate", "female", f"{a}_{a + 4}"))
            for y in years
        ]
        usable = [v for v in values if v and v[1] > 0]
        if len(usable) != len(years):
            return None
        weighted = fsum(x * n for x, n in usable) / fsum(n for _, n in usable) / 1000
        rate.update(dict.fromkeys(range(a, a + 5), weighted))
    return rate


def fertility(code, years, exposure, vital, panel, reference, prior, *, reference_schedule=None):
    area = reference
    schedule = (
        reference_schedule
        if reference_schedule is not None
        else fertility_reference(vital, area, years)
    )
    if schedule is None:
        area = "CZ"
        schedule = fertility_reference(vital, area, years)
    if schedule is None:
        raise ValueError(f"No complete fertility reference for {list(years)}")
    use = [y for y in years if y in exposure and panel.get((code, y), {}).get("births") is not None]
    expected = [
        fsum(exposure[y]["female", a] * schedule[a] for a in range(lo, lo + 5) for y in use)
        for lo in range(15, 50, 5)
    ]
    observed = fsum(panel[code, y]["births"] for y in use)
    scale = (observed + prior) / (fsum(expected) + prior)
    band_scale = []
    for label, exp_count in zip(MATERNAL, expected, strict=True):
        values = [vital.get((code, y, "live_births_by_maternal_age", "female", label)) for y in use]
        # The two open-ended local maternal categories cannot be reconciled to ages 15–49.
        exact_band = label not in ("under_20", "45_plus")
        if values and exact_band and None not in values:
            band_scale.append(
                (fsum(value[0] for value in values) + prior / 7 * scale) / (exp_count + prior / 7)
            )
        else:
            band_scale.append(scale)
    result = {a: value * band_scale[(a - 15) // 5] for a, value in schedule.items()}
    weighted = fsum(exposure[y]["female", a] * result[a] for a in result for y in use)
    if weighted:
        result = {a: v * scale * fsum(expected) / weighted for a, v in result.items()}
    return result, dict(
        reference=area,
        years=list(years),
        exposure_years=use,
        observed_births=observed,
        expected_births=fsum(expected),
        scale=scale,
        band_scales=band_scale,
        status="transferred_and_pooled" if use else "transferred",
    )


def mortality(code, years, exposure, vital, panel, schedule, prior):
    eligible = [
        y for y in years if y in exposure and panel.get((code, y), {}).get("deaths") is not None
    ]
    expected = fsum(exposure[y][k] * schedule[k] for y in eligible for k in CELLS)
    actual = fsum(panel[code, y]["deaths"] for y in eligible)
    overall = (actual + prior) / (expected + prior)
    result, factors = {}, {}
    for band, ages in AGE_BANDS.items():
        local = [vital.get((code, y, "deaths", "total", band)) for y in eligible]
        expected_band = fsum(
            exposure[y][s, a] * schedule[s, a] for y in eligible for s in SEXES for a in ages
        )
        factor = overall
        if local and None not in local:
            factor = (fsum(x[0] for x in local) + prior * overall) / (expected_band + prior)
        factors[band] = factor
        result.update({k: 1 - (1 - schedule[k]) ** factor for k in CELLS if k[1] in ages})
    return result, dict(
        exposure_years=eligible,
        observed_deaths=actual,
        expected_deaths=expected,
        scale_by_band=factors,
        status="transferred_and_pooled" if eligible else "transferred",
    )


def observed_pair(data, code, year, band, scope):
    row = data.get((code, year, band, scope), {})
    return tuple(float(row[k]) if row.get(k) else None for k in ("arrivals", "departures"))
