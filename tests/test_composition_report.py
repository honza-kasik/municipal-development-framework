"""The text report: what it says about values that are missing, refused or come from outside."""

import re
from pathlib import Path

import pytest
from jinja2.exceptions import UndefinedError

from municipal_framework import composition_report
from municipal_framework.composition_report import TEMPLATES, render_report
from municipal_framework.domains import DOMAINS
from municipal_framework.domains.planning_highlights import highlights as planning_highlights

VALIDATION = {
    "municipality": {"name": "Obec", "code": "1"},
    "status": "complete",
    "requested_domains": ["finance"],
    "failed_domains": {},
    "analytical_fingerprint": "f" * 64,
}
CAPACITY = {
    "planning_as_of": "2026-01-01",
    "scenario_version": "v1",
    "effective_horizon": 2040,
    "capacity_status": None,
    "comparison_row_count": 0,
    "comparison_status_counts": {},
    "comparison_withheld_reason": None,
    "scenario_summary": {},
}


def _report(highlights=None, **validation):
    sources = {"sources": {}, "dependency_references": {}}
    highlights = highlights or {}
    selected = dict.fromkeys(highlights, {})
    return render_report(
        {**VALIDATION, **validation}, sources, [], selected, {}, highlights, [], []
    )


def _question(**facts):
    return {
        "area_id": "Z1",
        "regulation_id": "R1",
        "question": "Platí?",
        "capacity_outcome": "unavailable",
        "citation_status": "unverified",
        "page_url": None,
        "page_reference": None,
        **facts,
    }


def _capacity_report(**facts):
    review = {"expert_review_queue": [_question(**facts)]}
    return _report({"spatial-capacity": {**CAPACITY, "regulation_review": review}})


def test_every_described_domain_has_a_template_and_no_template_is_left_over():
    described = {f"{kind}.md" for kind, domain in DOMAINS.items() if domain.in_report}
    assert set(TEMPLATES.list_templates()) == described | {"report.md"}


def test_a_missing_value_is_a_dash_and_not_zero():
    report = _report({"spatial-capacity": CAPACITY})
    assert "| low | — |" + " — |" * 2 in report


def test_a_plan_without_a_summary_does_not_stop_the_report():
    plan = planning_highlights({}, {"result_dir": Path("no-such-run")}, {"summary": {}})
    assert "plan_document_count" not in plan
    assert "dokumenty celkem: —" in _report({"spatial-planning": plan})


@pytest.mark.parametrize("kind", [kind for kind, domain in DOMAINS.items() if domain.in_report])
def test_a_domain_without_any_value_does_not_stop_the_report(kind):
    assert "### " in _report({kind: {}})


@pytest.mark.parametrize("kind", [kind for kind, domain in DOMAINS.items() if domain.in_report])
def test_the_domain_knows_every_value_that_its_template_reads(kind):
    package = Path(composition_report.__file__).parent
    template = (package / f"templates/report/{kind}.md").read_text(encoding="utf-8")
    known = " ".join(
        path.read_text(encoding="utf-8") for path in (package / "domains").glob("*.py")
    )
    names = set(re.findall(r"\bh\.(\w+)", template))
    # Finance and housing join some names from a prefix and a field.
    prefix = re.compile(r"^(latest_actual|census_2021)_")
    assert names
    unknown = [
        name
        for name in names
        if not any(re.search(rf"\b{word}\b", known) for word in (name, prefix.sub("", name)))
    ]
    assert not unknown


def test_a_mistyped_name_in_a_template_fails():
    with pytest.raises(UndefinedError):
        TEMPLATES.from_string("{{ sektions }}").render(sections=[])


def test_text_from_the_plan_cannot_add_markup():
    report = _capacity_report(question="Je\n <script> v ploše?", area_id="<b>")
    assert "Plocha &lt;b&gt;, regulativ R1" in report
    assert "Je &lt;script&gt; v ploše?" in report


@pytest.mark.parametrize(
    ("facts", "expected"),
    [
        ({"page_url": "https://a.test/<x>"}, "[Strana zdroje](<https://a.test/%3Cx%3E>)."),
        ({"page_url": "http://a.test", "page_reference": "12"}, "Požadovaná strana PDF 12."),
        ({"page_reference": "0"}, "Platí?\n"),
    ],
)
def test_a_question_leads_to_the_page_only_when_it_is_known(facts, expected):
    assert expected in _capacity_report(**facts)


def test_refused_values_are_listed_and_a_long_list_is_shortened():
    entry = {"usable": False, "status": "rejected", "reason": None}
    statuses = {f"value_{number:02}": entry for number in range(62)}
    report = _report({"waste": {"metric_status": statuses}})
    assert "- waste.value_00: rejected (not usable)" in report
    assert "- … a dalších 2 položek." in report


def test_a_failed_composition_warns_before_any_value():
    warning = "Validace složení selhala"
    assert warning in _report(status="validation_failed")
    assert warning not in _report()


def test_the_scope_table_separates_the_request_from_the_run():
    plan = {
        "role": "requested",
        "requested_scope": {"horizon": 2040},
        "actual_scope": {"horizon": 2035},
        "coverage": {"status": "partial", "issues": ["a|b"]},
    }
    report = _report(scope_coverage={"fiscal": plan})
    row = (
        "| fiscal | requested | horizont 2040 | skutečný horizont 2035 | partial | problémy: a/b |"
    )
    assert row in report
