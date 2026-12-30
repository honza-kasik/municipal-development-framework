"""Expenditure by service function on the finance page (issue #30)."""

import re

from municipal_framework import publication_common
from municipal_framework import publication_composition as pc
from municipal_framework.publication_pages import finance as page_finance
from municipal_framework.publication_pages import overview_cards
from municipal_framework.publication_readability import (
    page_readability_problems,
    visible_word_count,
)


def finding(original, year, value, **extra):
    return {
        "id": f"finance:{original}",
        "original_id": original,
        "domain": "finance",
        "year": year,
        "value": value,
        **extra,
    }


def function_findings(year, slug, function, label, current, capital, per_capita):
    rows = []
    for kind, value in (("current", current), ("capital", capital)):
        if value is not None:
            rows.append(
                finding(
                    f"FIN-FUNCTION-{slug}-{kind.upper()}-{year}",
                    year,
                    value,
                    function=function,
                    function_label_cs=label,
                    expenditure_type=kind,
                )
            )
    if current is not None and capital is not None:
        rows.append(
            finding(
                f"FIN-FUNCTION-{slug}-TOTAL-{year}",
                year,
                current + capital,
                function=function,
                function_label_cs=label,
                expenditure_type="total",
            )
        )
        rows.append(
            finding(
                f"FIN-FUNCTION-{slug}-TOTAL-PER-CAPITA-REAL-{year}",
                year,
                per_capita,
                function=function,
                function_label_cs=label,
                expenditure_type="total",
                price_base_year=2025,
            )
        )
    return rows


class FakeContext:
    def __init__(self, findings, gated=()):
        self.all_findings = {item["id"]: item for item in findings}
        self.gated = set(gated)
        self.claims = []

    def usable_original(self, domain, original_id):
        item = self.all_findings.get(f"{domain}:{original_id}")
        if item is None or original_id in self.gated:
            return None
        return item

    def add_claim(self, page, section, label, **kwargs):
        self.claims.append((label, kwargs))


def litovel_like():
    findings = []
    for year in (2024, 2025):
        findings += function_findings(
            year, "WATER-MANAGEMENT", "water_management", "Vodní hospodářství",
            1_500_000.0, 71_400_000.0, 3_000.0,
        )
        findings += function_findings(
            year, "EDUCATION", "education", "Vzdělávání a školské služby",
            27_100_000.0, 0.0, 2_000.0,
        )
        findings += function_findings(
            year, "HEALTH", "health", "Zdravotnictví", 0.0, 0.0, 0.0,
        )
        findings.append(
            finding(
                f"FIN-FUNCTION-RECONCILIATION-{year}",
                year,
                100_000_000.0,
                reconciliation_status="reconciled",
                excluded_financing_czk=600_000_000.0,
                difference_vs_total_expenditure_czk=0.0 if year == 2025 else -11_000.0,
            )
        )
    return findings


def test_section_shows_latest_year_and_keeps_every_year_without_script():
    context = FakeContext(litovel_like())
    html_text = page_finance.build_functional_expenditure_section(context, "finance")
    assert 'id="vydaje-podle-oblasti"' in html_text
    # Without JavaScript: latest year visible, other years hidden, selector hidden.
    assert '<div class="fx-year" data-year="2025">' in html_text
    assert '<div class="fx-year" data-year="2024" hidden>' in html_text
    assert '<div class="fx-controls" hidden>' in html_text
    # The all-years table holds every function and year, including observed zeros.
    all_years = html_text.split("Zobrazit všechny roky 2024–2025 v tabulce")[1]
    assert all_years.count("Zdravotnictví") == 2
    assert "Vodní hospodářství" in all_years
    # Functions with no spending are named, not drawn as empty bars.
    assert "Bez výdajů v roce 2025: Zdravotnictví." in html_text
    # Current and capital spending are shown separately.
    assert "bar-main" in html_text and "bar-third" in html_text
    assert "Součet oblastí odpovídá celkovým výdajům obce." in html_text
    # A year whose sum differs from the summary statement says so.
    assert "V roce 2024 je součet oblastí o 11\u00a0tis.\u00a0Kč nižší" in html_text
    assert "schválený ani upravený" in html_text


def test_gated_values_stay_absent_and_unreconciled_years_are_not_published():
    findings = litovel_like()
    findings = [
        item for item in findings if item["original_id"] != "FIN-FUNCTION-RECONCILIATION-2024"
    ]
    context = FakeContext(findings, gated={"FIN-FUNCTION-EDUCATION-CURRENT-2025"})
    data = publication_common.functional_expenditure_data(context)
    assert sorted(data["years"]) == [2025]
    education = next(
        row for row in data["years"][2025]["rows"] if row["function"] == "education"
    )
    assert "current" not in education
    html_text = page_finance.build_functional_expenditure_section(context, "finance")
    assert 'data-year="2024"' not in html_text
    claimed = {label for label, _ in context.claims}
    assert "Vzdělávání a školské služby – běžné výdaje (2025)" not in claimed
    assert "Vzdělávání a školské služby – kapitálové výdaje (2025)" in claimed
    fields, rows = pc.functional_expenditure_csv_export(context)
    education_row = next(row for row in rows if row["function"] == "education")
    assert education_row["current_czk_nominal"] == ""
    assert education_row["capital_czk_nominal"] == 0.0


def test_every_displayed_value_is_claimed_against_its_finding():
    context = FakeContext(litovel_like())
    page_finance.build_functional_expenditure_section(context, "finance")
    for _, kwargs in context.claims:
        (evidence_id,) = kwargs["evidence_ids"]
        assert context.all_findings[evidence_id]["value"] == kwargs["value"]


def test_unavailable_breakdown_is_stated_not_zero():
    context = FakeContext([])
    html_text = page_finance.build_functional_expenditure_section(context, "finance")
    assert "nejsou v tomto ověřeném běhu k dispozici" in html_text
    assert pc.functional_expenditure_csv_export(context) is None
    assert not re.search(r"\b0 Kč", html_text)


def test_section_passes_editorial_checks_and_hidden_years_do_not_count():
    context = FakeContext(litovel_like())
    section = page_finance.build_functional_expenditure_section(context, "finance")
    section = pc._dedupe_keyed_blocks(section)
    section = pc._dedupe_identical_paragraphs(section)
    section = pc._dedupe_table_hints(section)
    page = f"<html><body><main><h1>Finance</h1>{section}</main></body></html>"
    assert page_readability_problems("finance.html", page) == []
    shown_all_years = page.replace('data-year="2024" hidden>', 'data-year="2024">')
    assert visible_word_count(shown_all_years) > visible_word_count(page)


def test_overview_card_links_to_the_section():
    card = overview_cards.build_functional_expenditure_overview_card(FakeContext(litovel_like()))
    assert 'href="finance.html#vydaje-podle-oblasti"' in card
    assert "za roky 2024–2025" in card
    assert "nejvíc na oblast vodní hospodářství" in card
    assert overview_cards.build_functional_expenditure_overview_card(FakeContext([])) == ""
