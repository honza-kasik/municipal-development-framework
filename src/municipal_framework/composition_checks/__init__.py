"""Checks between domains.  They belong to no single domain, so the composition asks them.

Every check is a function that receives the ``Inputs`` and returns its result, or None when the
domains that it compares were not selected.
"""

from municipal_framework.composition_checks import (
    capacity,
    methodology,
    population,
    runs,
    scenarios,
    spatial,
)

CHECKS = (
    runs.municipality_identity,
    runs.dependency_graph_and_contracts,
    runs.domain_scope_completeness,
    population.demography_and_housing,
    population.finance_and_demography,
    population.fiscal_and_demography,
    population.demand_and_demography,
    population.fiscal_and_demand,
    scenarios.fiscal_identities,
    scenarios.demand_identities,
    scenarios.horizons,
    population.common_baseline,
    methodology.units_and_denominators,
    population.census_and_annual,
    methodology.historical_breaks,
    methodology.price_base,
    methodology.future_law,
    runs.dependency_identity,
    runs.isolated_observations,
    spatial.input_identity,
    spatial.source_dates,
    capacity.arithmetic,
    capacity.plan_coverage,
    capacity.demand_comparison,
    spatial.map_files,
)


def run_checks(inputs):
    """The results of all checks that apply to the selected domains, in a fixed order."""
    results = (each(inputs) for each in CHECKS)
    return [result for result in results if result is not None]
