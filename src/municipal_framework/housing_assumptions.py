"""What each assumption of the housing need means and which defaults come from data."""

from datetime import date

from municipal_framework.household_pace import OPTION, with_profiles
from municipal_framework.household_pace import check_user_options as check_household_options

CENSUS_DATE = date(2021, 3, 26)
# Dwellings completed in 2021 are spread evenly over the year; this part follows the census.
SHARE_OF_2021_AFTER_CENSUS = (date(2021, 12, 31) - CENSUS_DATE).days / 365
OPENING_STOCK = "baseline_housing_stock_uncertainty"
# Illustrative yearly change of the stock between the census and the opening year.
OPENING_CHANGE = 0.0005


def check_user_options(assumptions):
    """Stop on assumptions that would not reach any result."""
    check_household_options(assumptions)
    if "turnover_assumptions" in (assumptions or {}):
        raise ValueError(
            "turnover_assumptions no longer exist: they did not change the housing need; "
            "remove them from the assumptions"
        )


def _opening_changes(census_stock):
    """Unexplained yearly change of the opening stock, in proportion to the municipality."""
    dwellings = census_stock * OPENING_CHANGE
    return (
        [
            {
                "label": f"opening_other_net_{name}",
                "overrides": {"opening_net_other_per_year": value},
            }
            for name, value in (("minus", -dwellings), ("plus", dwellings))
        ]
        if dwellings
        else []
    )


def for_municipality(defaults, baseline=None):
    """Default assumptions completed with what the baseline says about this municipality."""
    baseline = baseline or {}
    census_stock = (baseline.get("opening") or {}).get("census_stock") or 0
    sensitivities = defaults["sensitivities"]
    changes = [*sensitivities[OPENING_STOCK], *_opening_changes(census_stock)]
    return {
        **with_profiles(defaults, baseline.get("household_pace")),
        "sensitivities": {**sensitivities, OPENING_STOCK: changes},
    }


DEFINITIONS = {
    "opening_2021_completions_fraction": (
        "Fraction of 2021 completed dwellings assumed to occur after the 2021-03-26 census "
        "reference date"
    ),
    "opening_net_other_per_year": (
        "Assumed annual net other physical stock change before opening year "
        "(demolition/conversion/use change residual unknown)"
    ),
    "census_vacancy_activation_share": (
        "Assumed share of Census 2021 usually unoccupied dwellings made available for "
        "residential use; not evidence of availability"
    ),
    "annual_stock_loss_rate": (
        "Assumed annual physical dwelling stock loss rate (demolition/conversion/loss); zero "
        "is an explicit assumption, not an observation"
    ),
    "annual_conversion_rate": (
        "Assumed maximum annual conversion additions as a fraction of Census 2021 total stock"
    ),
    "released_units_reusable_share": (
        "Assumed share of dwellings released by occupancy decline that remains reusable for "
        "residential occupancy"
    ),
    "market_reserve_per_occupied": (
        "Assumed additional vacant market buffer units per occupied dwelling"
    ),
    OPTION: "Assumed change of the average household size per year since the 2021 census",
    "flat_singleton_rate": (
        "Unsupported local age-specific household formation rates are not applied; "
        "transparent flat baseline singleton share is used"
    ),
    "historical_window_years": (
        "Number of latest usable complete historical years used for historical construction "
        "intensity"
    ),
    "baseline_profile": "Profile used as baseline conditional housing assumption",
    "baseline_demographic_scenario": "Requested baseline demographic scenario or auto preference",
    "baseline_stock_scenario": (
        "Stock scenario used as baseline for opening stock and sensitivity reference"
    ),
    "construction_stock_scenario": (
        "Stock scenario used in specified construction supply comparisons"
    ),
}
