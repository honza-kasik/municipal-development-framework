"""What each assumption of the housing need means, for the list of assumptions of a run."""

from municipal_framework.household_pace import OPTION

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
