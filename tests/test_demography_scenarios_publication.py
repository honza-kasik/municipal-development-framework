# SPDX-License-Identifier: AGPL-3.0-only
"""The measured accuracy of projected births on the population page."""

import pytest

from municipal_framework.publication_pages.demography_scenarios import birth_errors


@pytest.mark.parametrize(
    ("population", "group", "total"),
    [
        (499, "do 500 obyvatel", 32),
        (500, "od 500 do 2 tisíc obyvatel", 18),
        (19_999, "od 5 do 20 tisíc obyvatel", 10),
        (20_000, "nad 20 tisíc obyvatel", 8),
    ],
)
def test_the_error_is_that_of_municipalities_of_the_same_size(population, group, total):
    errors = birth_errors(population)
    assert (errors["group"], errors["total"]) == (group, total)


def test_no_error_is_claimed_without_a_population():
    assert birth_errors(None) is None
