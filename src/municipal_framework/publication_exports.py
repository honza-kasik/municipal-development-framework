"""Public CSV files of the domains that arrange their own website data."""

from __future__ import annotations

from functools import partial

from municipal_framework import (
    capacity_coverage_publication,
    census_composition_publication,
    commuting_publication,
    population_peers_publication,
    services_publication,
    territorial_stock_publication,
    transport_publication,
    waste_publication,
)
from municipal_framework.publication_common import (
    capacity_coverage_publication_data,
    census_household_dwelling_data,
    commuting_publication_data,
    population_peers_publication_data,
    services_publication_data,
    territorial_stock_publication_data,
    transport_publication_data,
    waste_publication_data,
)
from municipal_framework.publication_pages import international_migration
from municipal_framework.publication_values import csv_export

# Each module names its file and columns and arranges the rows from the data.
DOMAIN_DATA = {
    census_composition_publication: census_household_dwelling_data,
    territorial_stock_publication: territorial_stock_publication_data,
    services_publication: services_publication_data,
    commuting_publication: commuting_publication_data,
    population_peers_publication: population_peers_publication_data,
    transport_publication: transport_publication_data,
    waste_publication: waste_publication_data,
    capacity_coverage_publication: capacity_coverage_publication_data,
    international_migration: international_migration.international_migration_data,
}


def domain_export(context, module):
    """Columns and rows of one domain, or ``None`` when it has no available data."""
    rows = module.csv_rows
    if module is population_peers_publication:
        rows = partial(rows, code=context.code, name=context.town)
    return csv_export(DOMAIN_DATA[module](context), module.CSV_FIELDS, rows)


def domain_exports(context) -> dict:
    """``{path: (columns, rows)}`` of every domain with available data."""
    exports = {module.CSV_PATH: domain_export(context, module) for module in DOMAIN_DATA}
    return {path: export for path, export in exports.items() if export}
