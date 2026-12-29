"""Deterministic cohort accounting for calendar-year aggregate scenarios."""

from dataclasses import dataclass
from math import fsum, isclose, isfinite, sqrt

from municipal_framework.projection import AGE_BANDS, CELLS, SEXES

BAND_CELLS = tuple(tuple(k for k in CELLS if k[1] in ages) for ages in AGE_BANDS.values())
DIRECTIONS = (
    "domestic_arrivals",
    "domestic_departures",
    "international_arrivals",
    "international_departures",
)


@dataclass(frozen=True)
class Schedule:
    fertility: dict
    mortality: dict
    female_birth_share: float
    flows: dict
    arrival_shape: dict


def profile_weights(values):
    mass = fsum(values.values())
    if mass <= 0 or any(not isfinite(x) or x < 0 for x in values.values()):
        raise ValueError("A demographic allocation requires positive finite weight")
    return {key: value / mass for key, value in values.items()}


def annual_step(stock, schedule):
    """Age after survival, split surviving newborns, then apply closing-age flows."""
    if set(stock) != set(CELLS) or any(not isfinite(x) or x < 0 for x in stock.values()):
        raise ValueError("Invalid opening age-sex population")
    if set(schedule.mortality) != set(CELLS) or any(
        not 0 <= q <= 1 for q in schedule.mortality.values()
    ):
        raise ValueError("Invalid survival schedule")
    if not 0 <= schedule.female_birth_share <= 1 or any(
        a not in range(15, 50) or not isfinite(f) or f < 0 for a, f in schedule.fertility.items()
    ):
        raise ValueError("Invalid fertility schedule")
    births = fsum(stock["female", a] * f for a, f in schedule.fertility.items())
    closing = dict.fromkeys(CELLS, 0.0)
    deaths = fsum(stock[k] * schedule.mortality[k] for k in CELLS)
    for (sex, age), value in stock.items():
        closing[sex, min(age + 1, 100)] += value * (1 - schedule.mortality[sex, age])
    for sex in SEXES:
        share = schedule.female_birth_share if sex == "female" else 1 - schedule.female_birth_share
        surviving = births * share * sqrt(1 - schedule.mortality[sex, 0])
        closing[sex, 0] = surviving
        deaths += births * share - surviving
    components = {"births": births, "deaths": deaths}
    for key in DIRECTIONS:
        values = schedule.flows[key]
        if len(values) != len(BAND_CELLS) or any(not isfinite(v) or v < 0 for v in values):
            raise ValueError(f"Invalid migration counts for {key}")
        components[key] = fsum(values)
    for i, cells in enumerate(BAND_CELLS):
        available = fsum(closing[k] for k in cells)
        departing = (
            schedule.flows["domestic_departures"][i] + schedule.flows["international_departures"][i]
        )
        arriving = (
            schedule.flows["domestic_arrivals"][i] + schedule.flows["international_arrivals"][i]
        )
        if departing > available:
            raise ValueError("Departures exceed eligible surviving residents in an age band")
        stay = 1 - departing / available if available else 1
        weights = profile_weights({k: schedule.arrival_shape[k] for k in cells}) if arriving else {}
        for k in cells:
            closing[k] = closing[k] * stay + arriving * weights.get(k, 0)
    net = (
        components["domestic_arrivals"]
        - components["domestic_departures"]
        + components["international_arrivals"]
        - components["international_departures"]
    )
    if not isclose(
        fsum(stock.values()) + births - deaths + net,
        fsum(closing.values()),
        abs_tol=1e-8,
        rel_tol=0,
    ):
        raise ArithmeticError("Cohort accounting does not reconcile")
    return closing, {**components, "natural_change": births - deaths, "net_migration": net}


def trajectory(stock, schedule, years):
    for year in years:
        opening = fsum(stock.values())
        stock, components = annual_step(stock, schedule(year) if callable(schedule) else schedule)
        yield (
            year,
            stock,
            {
                "opening_population": opening,
                **components,
                "closing_population": fsum(stock.values()),
            },
        )
