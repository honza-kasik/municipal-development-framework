"""How fast the average household gets smaller, calculated from censuses.

The pace is a change per year since the 2021 census. A year therefore has the same household
size in every run, whatever the last year of the run is.
"""

from math import isfinite, log

from municipal_framework.status_rules import Value

OPTION = "household_size_change_per_year"
CENSUS_YEAR = 2021
AS_IN_CENSUS = "households_as_in_2021"
LONG_TERM = "long_term_pace"
RECENT = "recent_pace"

# Members per housekeeping household and the share of one-person households in Czechia.
NATIONAL_SERIES = {
    1991: (2.57, 0.263),
    2001: (2.41, 0.303),
    2011: (2.34, 0.325),
    2021: (2.15, 0.391),
}
NATIONAL_SOURCE = {
    "publisher": "Český statistický úřad",
    "title": "Hospodařící domácnosti podle počtu členů, sčítání 1930–2021",
    "url": "https://csu.gov.cz/docs/107508/fcc5bedb-80f7-5848-7203-d7758bb347f6/130055260302.pdf?version=1.0",
}
# In smaller municipalities the change between two censuses depends on a few households.
LOCAL_PACE_MIN_RESIDENTS = 5000
# A larger change in either direction points to an error or a boundary change, not to households.
LOCAL_PACE_LIMIT = 0.02
# Residents per household in Praha and Brno in 2021, the lowest of municipalities over 2,000.
LOWEST_OBSERVED_SIZE = 1.92

RETIRED_OPTIONS = {
    "private_population_share_delta_2040",
    "singleton_factor_2040",
    "multi_person_size_factor_2040",
    "households_per_dwelling_factor_2040",
}


def pace(opening, closing, years):
    return (closing / opening) ** (1 / years) - 1


def national_pace(since):
    return pace(NATIONAL_SERIES[since][0], NATIONAL_SERIES[2021][0], 2021 - since)


def _larger_household_size(year):
    size, single = NATIONAL_SERIES[year]
    return (size - single) / (1 - single)


# The part of the decrease seen in households of two and more; the rest is more people alone.
LARGER_HOUSEHOLDS_SHARE = log(_larger_household_size(2021) / _larger_household_size(1991)) / log(
    NATIONAL_SERIES[2021][0] / NATIONAL_SERIES[1991][0]
)


def household_structure(anchor, change_per_year, years):
    """Factor of the one-person share and the size of larger households after some years."""
    if change_per_year == 0 or years == 0:
        return 1.0, anchor.multi_person_size
    single, larger = anchor.flat_singleton_rate, anchor.multi_person_size
    factor = (1 + change_per_year) ** years
    per_member = (single + (1 - single) / larger) / factor
    larger *= factor**LARGER_HOUSEHOLDS_SHARE
    if larger < 2:
        raise ValueError("Multi-person household size would fall below two")
    share = (per_member - 1 / larger) / (1 - 1 / larger)
    if not 0 <= share <= 1:
        raise ValueError("Share of people living alone would be outside zero and one")
    return share / single, larger


def _observed(rows, code, year, **expected):
    for row in rows:
        if (
            str(row.get("municipality_code")) == str(code)
            and str(row.get("census_year")) == str(year)
            and row.get("status") == Value.OBSERVED
            and all(row.get(key) == value for key, value in expected.items())
        ):
            value = float(row.get("value") or 0)
            return value if isfinite(value) and value > 0 else None
    return None


def _territory_changed(rows, code):
    """Whether the municipality has other boundaries than in the 2011 census.

    Residents of 2011 are published for the current territory, dwellings for the original one.
    """
    return any(
        str(row.get("municipality_code")) == str(code)
        and 2011 < int(row["year"]) <= CENSUS_YEAR
        and str(row.get("territorial_break")).lower() in {"true", "1"}
        for row in rows
    )


def _local_pace(residents, local):
    """Pace between the censuses, or nothing when the municipality cannot give a reliable one."""
    if None in local.values() or residents[2011] < LOCAL_PACE_MIN_RESIDENTS:
        return None
    change = pace(local[2011], local[2021], 10)
    return change if abs(change) <= LOCAL_PACE_LIMIT else None


def census_change(code, dwellings, history, occupied_2021, annual=()):
    """Residents per occupied dwelling in both censuses and the pace used as the recent one."""
    residents = {
        year: _observed(history, code, year, indicator="population") for year in (2011, 2021)
    }
    occupied = {
        2011: _observed(
            dwellings, code, 2011,
            metric="dwelling_occupancy_2011", building_type="all", category="occupied",
        ),
        2021: occupied_2021,
    }
    local = {
        year: residents[year] / occupied[year]
        if residents[year] and occupied[year] else None
        for year in residents
    }
    if _territory_changed(annual, code):
        local[2011] = None
    own = _local_pace(residents, local)
    return {
        "residents_per_occupied_dwelling_2011": local[2011],
        "residents_per_occupied_dwelling_2021": local[2021],
        "recent_pace": national_pace(2011) if own is None else own,
        "recent_pace_basis": "czechia_2011_2021" if own is None else "municipality_2011_2021",
        "long_term_pace": national_pace(1991),
        "long_term_pace_basis": "czechia_1991_2021",
        "national_members_per_household": {
            str(year): size for year, (size, _single) in NATIONAL_SERIES.items()
        },
        "national_source": NATIONAL_SOURCE,
    }


def baseline_rows(change):
    """Observed values behind the pace as arguments of a baseline row."""
    sources = {
        2011: ["csu_census_history_rso06", "csu_sldb_2011_domybyty"],
        2021: ["csu_census_history_rso06", "sldb21_byty_obydlenost"],
    }
    return [
        {
            "section": "household_pace",
            "field": f"residents_per_occupied_dwelling_{year}",
            "value": change[f"residents_per_occupied_dwelling_{year}"],
            "unit": "residents per occupied dwelling",
            "kind": "observed_census",
            "status": Value.OBSERVED,
            "source_ids": source_ids,
            "definition": "Census residents divided by usually occupied dwellings",
            "reference_date": f"{year}-03-26",
        }
        for year, source_ids in sources.items()
        if change[f"residents_per_occupied_dwelling_{year}"] is not None
    ]


def default_profiles(recent=None):
    """The three household variants; the recent pace is national until the local one is known."""
    return {
        AS_IN_CENSUS: {OPTION: 0.0},
        LONG_TERM: {OPTION: national_pace(1991)},
        RECENT: {OPTION: national_pace(2011) if recent is None else recent},
    }


def with_profiles(defaults, change=None):
    """Default assumptions with the household variants of this municipality."""
    recent = change["recent_pace"] if change else None
    return {**defaults, "profiles": default_profiles(recent)}


def validate(options, label):
    value = options.get(OPTION)
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not isfinite(value):
        raise ValueError(f"{label}: {OPTION} must be finite")
    if not -0.05 <= value <= 0.05:
        raise ValueError(f"{label}: {OPTION} is a fraction per year, for example -0.006")


def check_user_options(assumptions):
    """Stop on options that would not reach any variant."""
    reject_retired_options(assumptions)
    if OPTION in (assumptions or {}):
        raise ValueError(
            f"{OPTION} belongs to a household variant: add it to a profile and select the profile "
            "with baseline_profile"
        )


def require_possible(anchor, config, assumptions, last_year):
    """Stop when the main variant or a variant of the user cannot last until the last year."""
    for name in {config["baseline_profile"], *((assumptions or {}).get("profiles") or {})}:
        change = config["profiles"][name]["options"][OPTION]
        try:
            household_structure(anchor, change, last_year - CENSUS_YEAR)
        except ValueError as error:
            reason = f"profile {name}: {OPTION} {change} until {last_year}: {error}"
            raise ValueError(reason) from None


def reject_retired_options(value):
    """Stop on assumption files written for the percentages reached in the last year."""
    if isinstance(value, dict):
        retired = sorted(RETIRED_OPTIONS & set(value))
        if retired:
            raise ValueError(
                f"Options {retired} are no longer supported; use a profile with {OPTION}, "
                "the change of the average household size per year since the 2021 census"
            )
        value = list(value.values())
    if isinstance(value, list):
        for item in value:
            reject_retired_options(item)
