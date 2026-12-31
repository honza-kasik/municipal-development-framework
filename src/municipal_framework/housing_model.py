"""Household formation and dwelling accounting conditional on a supplied population."""

from dataclasses import dataclass
from math import fsum, isclose, isfinite

from municipal_framework import household_pace


@dataclass(frozen=True)
class HouseholdAnchor:
    private_share: float
    singleton_scale: float
    flat_singleton_rate: float
    multi_person_size: float
    households_per_occupied: float


@dataclass(frozen=True)
class DwellingStock:
    occupied: float
    reusable: float
    other_unoccupied: float

    @property
    def total(self):
        return fsum((self.occupied, self.reusable, self.other_unoccupied))


def fraction(value):
    if not 0 <= value <= 1:
        raise ValueError(f"Expected a fraction between zero and one: {value}")
    return value


def nonnegative(values):
    if any(not isfinite(x) or x < 0 for x in values):
        raise ValueError("Housing inputs must be finite and nonnegative")


def household_anchor(ages, residents, members, households, singles, occupied, singleton_rates):
    nonnegative([residents, members, households, singles, occupied, *ages.values()])
    if not 0 < occupied <= households < members <= residents or not 0 < singles < households:
        raise ValueError("Incompatible census households, occupied dwellings or residents")
    if not isclose(fsum(ages.values()), residents, abs_tol=0.01, rel_tol=0):
        raise ValueError("Census population does not reconcile to the age distribution")
    expected = fsum(ages[k] * fraction(singleton_rates[k]) for k in ages) * members / residents
    if expected <= 0:
        raise ValueError("Missing or unusable singleton reference rates")
    return HouseholdAnchor(
        members / residents,
        singles / expected,
        singles / members,
        (members - singles) / (households - singles),
        households / occupied,
    )


def formation(ages, rates, anchor, options, year):
    """Households and occupied dwellings of a year; their size changes from the 2021 census."""
    nonnegative(ages.values())
    total = fsum(ages.values())
    private_share = fraction(anchor.private_share)
    private = total * private_share
    single_factor, other_size = household_pace.household_structure(
        anchor, options[household_pace.OPTION], year - household_pace.CENSUS_YEAR
    )
    nonnegative((single_factor, anchor.singleton_scale))
    scale = anchor.singleton_scale * single_factor
    adult_private = fsum(n for (_, band), n in ages.items() if int(band.split("_")[0]) >= 15)
    adult_private *= private_share
    flat = min(
        1.0,
        private * anchor.flat_singleton_rate * single_factor / adult_private
        if adult_private
        else 0,
    )
    by_age = {}
    for key, n in ages.items():
        adult = int(key[1].split("_")[0]) >= 15
        probability = (
            flat
            if options.get("flat_singleton_rate") and adult
            else (min(1, scale * rates[key]) if adult else 0)
        )
        by_age[key] = n * private_share * probability
    singles = fsum(by_age.values())
    per_occupied = anchor.households_per_occupied
    if other_size < 2 or per_occupied <= 0:
        raise ValueError("Invalid multi-person household size or occupied-dwelling factor")
    multiperson = (private - singles) / other_size
    households = singles + multiperson
    occupied = households / per_occupied
    return dict(
        population=total,
        household_population=private,
        outside_household_population=total - private,
        one_person_households=singles,
        older_one_person_households=fsum(
            v for (_, band), v in by_age.items() if int(band.split("_")[0]) >= 65
        ),
        young_adult_one_person_households=fsum(
            v for (_, band), v in by_age.items() if 20 <= int(band.split("_")[0]) < 35
        ),
        other_households=multiperson,
        households=households,
        multi_person_household_size=other_size,
        occupied_dwellings=occupied,
        effective_households_per_occupied_dwelling=per_occupied,
    )


def opening_dwelling_stock(total, occupied, census_vacancies, activation_share):
    """Dwellings of the opening year; a need above the stock is left for the first year."""
    nonnegative((total, occupied, census_vacancies))
    occupied = min(occupied, total)
    vacant = total - occupied
    reuse = min(vacant, census_vacancies * fraction(activation_share))
    return DwellingStock(occupied, reuse, vacant - reuse)


def dwelling_year(opening, occupancies, loss_rate, conversion_cap, return_share, reserve):
    """Distinguish vacancy reuse from additions and book every physical stock change once."""
    nonnegative(
        (
            opening.occupied,
            opening.reusable,
            opening.other_unoccupied,
            occupancies,
            conversion_cap,
            reserve,
        )
    )
    survival = 1 - fraction(loss_rate)
    occupied_surviving = opening.occupied * survival
    released = max(0, occupied_surviving - occupancies)
    market = opening.reusable * survival + released * fraction(return_share)
    other = opening.other_unoccupied * survival + released * (1 - return_share)
    gap = max(0, occupancies - occupied_surviving)
    reused = min(market, gap)
    market -= reused
    conversions = min(conversion_cap, gap - reused)
    built_for_occupancy = gap - reused - conversions
    buffer_units = max(0, reserve - market)
    constructed = built_for_occupancy + buffer_units
    closing = DwellingStock(occupancies, market + buffer_units, other)
    losses = opening.total * loss_rate
    if not isclose(
        closing.total, opening.total + constructed + conversions - losses, abs_tol=1e-8, rel_tol=0
    ):
        raise ArithmeticError("Dwelling stock accounting did not reconcile")
    return closing, dict(
        opening_total_stock=opening.total,
        previous_occupied_dwellings=opening.occupied,
        net_additional_occupied=occupancies - opening.occupied,
        gross_new_construction=constructed,
        built_for_occupancy=built_for_occupancy,
        built_for_market_reserve=buffer_units,
        reuse=reused,
        conversion_additions=conversions,
        losses=losses,
        losses_previously_occupied=opening.occupied * loss_rate,
        replacement_need_within_occupied_gap=min(opening.occupied * loss_rate, gap),
        dwellings_released_by_net_occupancy_decline=released,
        total_stock_if_requirements_met=closing.total,
        minimum_total_stock_requirement=occupancies + other + reserve,
        reusable_unoccupied_at_close=closing.reusable,
        other_unoccupied_at_close=other,
    )


def turnover_equivalents(arrivals, departures, options):
    """Directional market turnover sensitivity, independent of occupied demand accounting."""
    nonnegative((arrivals, departures))
    a, d = options["persons_per_arrival_group"], options["persons_per_departure_group"]
    if a < 1 or d < 1:
        raise ValueError("A moving group must contain at least one person-equivalent")
    return (
        arrivals / a * fraction(options["arrival_independent_share"]),
        departures / d * fraction(options["departure_release_share"]),
    )
