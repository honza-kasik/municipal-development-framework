"""States of the templated sections that a complete municipality does not show."""

from types import SimpleNamespace

import pytest

from municipal_framework import age_composition_publication as age
from municipal_framework import fiscal_sensitivity_publication as fiscal
from municipal_framework import migration_publication as migration


def test_unavailable_sections_say_so_and_never_show_a_zero():
    unavailable = {"status": "unavailable"}
    context = SimpleNamespace(_age_composition_data=unavailable)
    section = age.build_age_composition_section(context)
    assert "není v tomto ověřeném běhu k dispozici" in section
    assert "age-controls" not in section
    assert age.build_age_overview_card(context) == ""


def test_unavailable_fiscal_sensitivities_have_no_chart(monkeypatch):
    monkeypatch.setattr(
        fiscal, "fiscal_sensitivity_data", lambda _context: {"status": "unavailable"}
    )
    section = fiscal.build_fiscal_sensitivity_section(None)
    assert "nejsou v tomto ověřeném běhu k dispozici" in section
    assert "bar-chart" not in section
    assert fiscal.build_fiscal_sensitivity_overview_card(None) == ""


@pytest.mark.parametrize("departures", ["observed", "unavailable"])
def test_migration_without_common_values_explains_the_missing_chart(departures):
    source = "mobility_1_2020"
    coverage = [
        {
            "year": "2020",
            "direction": direction,
            "status": status,
            "source_id": source,
            "source_url": "https://example.org/?a=1&b=2",
        }
        for direction, status in (("in", "observed"), ("out", departures))
    ]
    section, claims = migration.migration_section(
        [], coverage, "1", "Obec <i>", {source}, {"verified_objects": {source: {}}},
        page="obyvatelstvo", section="Stěhování", flow_href="flows.csv",
        coverage_href="coverage.csv",
    )
    assert "bar-rows" not in section and "Žádné kladné doložené toky" in section
    assert ("Mimo společné potvrzené pokrytí" in section) == (departures == "unavailable")
    assert "Obec &lt;i&gt;" in section and "<i>" not in section
    assert 'href="https://example.org/?a=1&amp;b=2"' in section
    assert claims[0]["value"] == 0 and claims[0]["kind"] == "migration_coverage"
