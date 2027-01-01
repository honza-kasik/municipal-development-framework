"""The last year of a run when nobody asks for one."""

from datetime import date
from types import SimpleNamespace

import pytest

from municipal_framework import demography, finance, population_peers
from municipal_framework.cz import demography_sources, published_years
from municipal_framework.domains import DOMAINS

JANUARY = date(2027, 1, 2)
NOT_FOUND = "mos: could not download https://example.test: HTTP Error 404: Not Found"


def server(published, failure=NOT_FOUND, asked=None):
    """An ``acquire`` that has the sources whose name ends with one of the published years."""
    def acquire(sources, cache, **_options):
        assert cache / "pins"
        if asked is not None:
            asked.extend(sources)
        missing = {
            name: failure for name in sources if not name.endswith(tuple(map(str, published)))
        }
        return {name: name for name in sources if name not in missing}, {}, missing

    return acquire


def newest(acquire, find=published_years.last_demographic_year, **options):
    return find("cache", acquire_func=acquire, today=JANUARY, **options)


@pytest.mark.parametrize(("published", "expected"), [((2025, 2026), 2026), ((2024, 2025), 2025)])
def test_the_last_published_year_is_used(published, expected, caplog):
    caplog.set_level("INFO")
    assert newest(server(published)) == expected
    assert ("Poslední rok s daty je 2025" in caplog.text) == (expected == 2025)


def test_the_source_is_asked_only_once():
    asked = []
    acquire = server([2025], asked=asked)
    assert newest(acquire) == newest(acquire) == 2025
    assert asked == ["mos_2026", "mos_2025"]


def test_budgets_need_both_files_of_the_year():
    def only_budgets(sources, _cache, **_options):
        return {}, {}, {"monitor_rozv_2026": NOT_FOUND} if "monitor_rozv_2026" in sources else {}

    assert newest(only_budgets, published_years.last_budget_year) == 2025


def test_an_outage_is_not_an_unpublished_year():
    with pytest.raises(ValueError, match="2026 are published: timed out.*--through"):
        newest(server([2025], failure="timed out"))


def test_offline_uses_the_newest_cached_year():
    absent = server([2024], failure=demography_sources.NOT_CACHED)
    assert newest(absent, offline=True) == 2024
    with pytest.raises(ValueError, match="2026 are published"):
        newest(server([2024], failure="Corrupt existing object"), offline=True)


def test_no_data_at_all_stop_the_run():
    with pytest.raises(ValueError, match="No annual data found for 2022-2026"):
        newest(server([]))


@pytest.mark.parametrize(("workflow", "options"), [
    (demography, {"district": None, "first": 2020, "horizon": None}),
    (finance, {"district": None, "first": 2020}),
    (population_peers, {"first": 2020}),
])
@pytest.mark.parametrize("last", [None, 2024])
def test_runs_choose_a_year_only_when_none_is_given(workflow, options, last, tmp_path, monkeypatch):
    class January(date):
        @classmethod
        def today(cls):
            return cls(2027, 1, 2)

    asked = []
    monkeypatch.setattr(published_years, "date", January)
    monkeypatch.setattr(workflow, "date", January)
    monkeypatch.setattr(workflow, "acquire", server([2020, 2025], asked=asked))
    with pytest.raises((ValueError, KeyError)):
        workflow.run("Obec", last=last, out=tmp_path / "out", cache=tmp_path / "cache", **options)
    assert any(name.endswith("_2026") for name in asked) == (last is None)


def composition(kind, tmp_path, **options):
    options = {"demography_cache": tmp_path, "finance_cache": tmp_path, "first": 2020} | options
    return SimpleNamespace(
        options=options, selected={}, requested_to=None, is_requested=lambda _kind: True,
    )


@pytest.mark.parametrize("kind", ["demography", "finance", "population-peers"])
@pytest.mark.parametrize(("through", "expected"), [(None, 2025), (2023, 2023)])
def test_composition_starts_runs_to_the_last_published_year(
    kind, through, expected, tmp_path, monkeypatch,
):
    started = []
    domain = DOMAINS[kind]
    monkeypatch.setattr(domain.workflow, "run", lambda *_args, **used: started.append(used))
    for find in ("last_demographic_year", "last_budget_year"):
        monkeypatch.setattr(published_years, find, lambda _cache: 2025)
    _out, used = domain.calculate(
        "Obec", None, composition(kind, tmp_path, through=through), tmp_path / "runs"
    )
    assert started[0]["last"] == used["last"] == expected


def test_a_comparison_to_any_year_fits_when_no_year_is_asked_for(tmp_path):
    domain = DOMAINS["population-peers"]
    older, newer = ({"first_year": 2020, "last_year": year, "state": "complete",
                     "analytical_fingerprint": "f", "validation": {}} for year in (2024, 2025))
    request = composition("population-peers", tmp_path)
    assert domain.mismatches(older, request) == domain.mismatches(newer, request) == []
    assert domain.rank(newer, request) > domain.rank(older, request)
    assert domain.mismatches(older, composition("population-peers", tmp_path, through=2025))
    empty = newer | {"validation": {"unavailable_sources": ["mos_2025"]}}
    assert "last year with data" in domain.mismatches(empty, request)[0]


def test_an_older_comparison_is_replaced_when_a_newer_one_can_be_calculated(tmp_path, monkeypatch):
    domain = DOMAINS["population-peers"]
    older, newer = ({"first_year": 2020, "last_year": year, "validation": {}}
                    for year in (2024, 2025))
    request = composition("population-peers", tmp_path, execute_missing=True)
    monkeypatch.setattr(published_years, "last_demographic_year", lambda _cache: 2025)
    assert domain.mismatches(older, request)
    assert domain.mismatches(newer, request) == []

    def outage(_cache):
        raise ValueError("timed out")

    monkeypatch.setattr(published_years, "last_demographic_year", outage)
    assert domain.mismatches(older, request) == []
