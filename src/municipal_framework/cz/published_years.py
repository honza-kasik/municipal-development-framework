"""The newest year whose annual data are published, used when nobody asks for a year."""

import logging
from datetime import date
from functools import lru_cache
from pathlib import Path

from municipal_framework.cz import demography_sources, finance_sources

LOG = logging.getLogger(__name__)
LOOK_BACK = 5
NOT_PUBLISHED = "HTTP Error 404"


def _search(names, catalogue, cache, offline, acquire_func, last_complete):
    """Try the last complete year and then the earlier ones.

    Only an answer that the file does not exist means an unpublished year.  Any other failure
    stops the run, because an outage must not silently lead to older data.
    """
    absent = demography_sources.NOT_CACHED if offline else NOT_PUBLISHED
    for year in range(last_complete, last_complete - LOOK_BACK, -1):
        sources = {f"{name}_{year}": catalogue(year, year)[f"{name}_{year}"] for name in names}
        _paths, _manifest, missing = acquire_func(sources, cache, offline=offline)
        if not missing:
            if year < last_complete:
                where = "v místní cache nejsou" if offline else "zatím nejsou zveřejněná"
                LOG.info("Poslední rok s daty je %d; novější roční data %s", year, where)
            return year
        failures = [reason for reason in missing.values() if absent not in reason]
        if failures:
            raise ValueError(
                f"Cannot find out whether the data for {year} are published: {failures[0]}. "
                "Try again later or give the last year with --through."
            )
    raise ValueError(
        f"No annual data found for {last_complete - LOOK_BACK + 1}-{last_complete}. "
        "Give the last year with --through."
    )


@lru_cache
def _answer(*search):
    """The year and no error, or no year and the error."""
    try:
        return _search(*search), None
    except ValueError as error:
        return None, str(error)


def _newest(names, catalogue, cache, *, offline, acquire_func, today):
    """Ask only once: a composition asks for every stored run, and an outage can take minutes."""
    last_complete = (today or date.today()).year - 1
    year, error = _answer(names, catalogue, Path(cache), offline, acquire_func, last_complete)
    if error:
        raise ValueError(error)
    return year


def last_demographic_year(cache, *, offline=False, acquire_func=None, today=None):
    """The newest year with the annual population data of municipalities."""
    return _newest(
        ("mos",), demography_sources.catalogue, cache, offline=offline,
        acquire_func=acquire_func or demography_sources.acquire, today=today,
    )


def last_budget_year(cache, *, offline=False, acquire_func=None, today=None):
    """The newest year with both the budgets and the balance sheets of municipalities."""
    return _newest(
        ("monitor_finm", "monitor_rozv"), finance_sources.catalogue, cache, offline=offline,
        acquire_func=acquire_func or demography_sources.acquire, today=today,
    )
