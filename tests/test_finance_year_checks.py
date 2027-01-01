"""A year whose accounts do not pass a check is left out; the last year makes the run fail."""

import csv
import json
from types import SimpleNamespace

import pytest

from municipal_framework import finance
from municipal_framework.composition_summary import unavailable_in
from municipal_framework.finance_year_checks import hides_newer_year, rejection
from municipal_framework.publication_pages import finance as page
from tests.test_autonomous_finance import (  # noqa: F401 - sources is a fixture
    build_year_sources,
    fake_acquire_from,
    run_kwargs,
    sources,
)


def difference(code="111111", classification="unexplained"):
    return {"municipality_code": code, "classification": classification, "stage": "actual",
            "check": "budget_balance", "difference_czk": 90}


@pytest.mark.parametrize("item", [
    difference(code="222222"), difference(classification="possible_rounding_not_proven"),
])
def test_other_municipalities_and_possible_rounding_do_not_reject_the_year(item):
    assert rejection({"111111": {}}, {"discrepancies": [item]}, "111111") is None


def test_an_unexplained_difference_rejects_the_year():
    audit = {"discrepancies": [difference()]}
    reason, issue = rejection({"111111": {}}, audit, "111111")
    assert reason == "focus_accounting_validation_failed"
    assert issue["reason"] == "actual/budget_balance: 90 CZK"
    issues = [{"year": 2023, **issue}]
    assert hides_newer_year(issues, 2022) and not hides_newer_year(issues, 2024)
    gaps = unavailable_in("finance", {"validation": {"issues": issues}})
    assert gaps == ["year_accounting_validation_failed"]


def run_with_wrong_year(sources, year, tmp_path, monkeypatch, without=()):  # noqa: F811
    folder = tmp_path / "wrong"
    folder.mkdir()
    paths = dict(sources)
    paths[f"monitor_finm_{year}"], paths[f"monitor_rozv_{year}"] = build_year_sources(
        folder, year, summary_overrides={"4470": "-10.00"}
    )
    paths = {name: path for name, path in paths.items() if name not in without}
    monkeypatch.setattr(finance, "acquire", fake_acquire_from(paths))
    kwargs = run_kwargs(tmp_path)
    result, _reused = finance.run("Testov", **kwargs)
    return kwargs["out"] / result["result_directory"], result


@pytest.mark.parametrize("year", [2020, 2022])
def test_a_wrong_first_or_middle_year_is_left_out(
    year, sources, tmp_path, monkeypatch,  # noqa: F811
):
    folder, result = run_with_wrong_year(sources, year, tmp_path, monkeypatch)
    assert result["state"] == "complete_with_limitations"
    assert result["usable_actual_years"] == [item for item in range(2020, 2025) if item != year]
    validation = json.loads((folder / "validation.json").read_text("utf-8"))
    assert validation["years_rejected"] == [year]
    issue = next(item for item in validation["issues"]
                 if item["check"] == "year_accounting_validation_failed")
    assert issue["year"] == year and issue["reason"]
    assert validation["audit_summary"]["failed"] > 0
    assert {item["year"] for item in validation["discrepancies"]} == {year}
    assert "unexplained_validation_discrepancies" in validation["limitations"]
    assert f"Rok {year} není použit" in (folder / "report.md").read_text("utf-8")
    for name in ("annual.csv", "functional_expenditure.csv"):
        with (folder / name).open(encoding="utf-8") as stream:
            assert str(year) not in {row["year"] for row in csv.DictReader(stream)}
    with (folder / "annual.csv").open(encoding="utf-8") as stream:
        last = [row for row in csv.DictReader(stream) if row["year"] == "2024"][0]
    assert not any(value for name, value in last.items() if name.startswith("five_year_"))


def test_a_wrong_last_year_fails_the_run(sources, tmp_path, monkeypatch):  # noqa: F811
    with pytest.raises(ValueError, match="Finance validation failed"):
        run_with_wrong_year(sources, 2024, tmp_path, monkeypatch)


def test_a_wrong_year_before_a_missing_last_one_fails_the_run(
    sources, tmp_path, monkeypatch,  # noqa: F811
):
    with pytest.raises(ValueError, match="Finance validation failed"):
        run_with_wrong_year(sources, 2023, tmp_path, monkeypatch, without={"monitor_finm_2024"})


def test_the_website_chart_keeps_the_year_that_is_left_out(monkeypatch):
    shown = {}
    findings = {"total_revenue_czk_nominal": {year: {"value": 1} for year in (2018, 2019, 2021)}}
    monkeypatch.setattr(page, "_annual_findings", lambda _context: (findings, []))
    monkeypatch.setattr(page, "_annual_series", lambda *args: shown.update(years=args[3]))
    for part in ("_key_figures", "_budget_structure", "_peers"):
        monkeypatch.setattr(page, part, lambda *_args: None)
    monkeypatch.setattr(page, "build_functional_expenditure_section", lambda *_args: "")
    page.finance_page(SimpleNamespace(highlights={}, town="Obec"))
    assert shown["years"] == [2018, 2019, 2020, 2021]
