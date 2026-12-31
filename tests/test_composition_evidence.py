"""Sources and findings of the selected runs, without calculating any domain."""

from pathlib import Path

import pytest

from municipal_framework.composition_evidence import assemble_evidence, classify
from municipal_framework.composition_sources import assemble_sources
from municipal_framework.domains import DOMAINS
from municipal_framework.domains.demography_findings import integrity_problems

SHA = "a" * 64


def _run(kind, *, sources=None, findings=()):
    return {
        "kind": kind,
        "fingerprint": f"{kind}-run",
        "state": "complete",
        "analytical_files": {},
        "result_dir": Path("no-such-run"),
        "parameters": {},
        "sources": {"verified_objects": sources or {}},
        "evidence": {"findings": list(findings)},
    }


def _selected(*runs):
    return {run["kind"]: run for run in runs}


def test_a_file_named_differently_by_two_domains_is_one_source():
    selected = _selected(
        _run("finance", sources={"budget": {"sha256": SHA, "url": "https://a.test"}}),
        _run("waste", sources={"accounts": {"sha256": SHA, "url": "https://b.test"}}),
    )
    sources = assemble_sources(selected)
    (source,) = sources.objects.values()
    assert source["source_ids"] == ["accounts", "budget"]
    assert source["used_by"] == ["finance", "waste"]
    assert sources.aliases["accounts"] == sources.aliases["budget"] == source["id"]


def test_different_files_with_one_name_stay_apart():
    selected = _selected(
        _run("finance", sources={"population": {"sha256": SHA}}),
        _run("waste", sources={"population": {"sha256": "b" * 64}}),
    )
    sources = assemble_sources(selected)
    assert len(sources.objects) == 2
    assert sources.by_domain["finance"] != sources.by_domain["waste"]


def test_a_finding_keeps_its_value_only_when_it_can_be_used():
    findings = [
        {"id": "GOOD", "value": 1, "status": "validated", "source_ids": ["accounts"]},
        {"id": "BAD", "value": 2, "status": "rejected", "source_ids": ["missing"]},
        {"id": "GOOD", "value": 3, "status": "validated"},
    ]
    selected = _selected(_run("waste", sources={"accounts": {"sha256": SHA}}, findings=findings))
    evidence = assemble_evidence(selected, assemble_sources(selected))
    good, bad = evidence.findings
    assert (good["id"], good["value"], good["usable"]) == ("waste:GOOD", 1, True)
    assert (bad["value"], bad["usable"]) == (None, False)
    assert evidence.unresolved == [{"evidence_id": "waste:BAD", "source_id": "missing"}]
    assert evidence.duplicates == ["waste:GOOD"]


@pytest.mark.parametrize(
    ("kind", "finding", "expected"),
    [
        ("waste", {"status": "invented"}, ("unavailable", "unrecognized_status:invented")),
        ("waste", {}, ("unavailable", "missing_contract_evidence_status")),
        ("finance", {}, ("validated", None)),
        ("finance", {"kind": "conditional_scenario"}, ("conditional", None)),
        ("finance", {"kind": "context"}, ("contextual", None)),
    ],
)
def test_consumption_status_of_a_finding(kind, finding, expected):
    assert classify(DOMAINS[kind], finding, "complete") == expected


def test_a_failed_run_has_no_usable_finding():
    result = classify(DOMAINS["finance"], {"status": "validated"}, "validation_failed")
    assert result == ("rejected", "validation_failed")


def test_a_source_that_failed_is_listed_with_its_state():
    run = _run("spatial")
    run["sources"]["rejected_or_unavailable"] = {"parcels": {"family": "vfr"}}
    source = assemble_sources(_selected(run)).objects["parcels"]
    assert source["usability_status"] == "unavailable_or_rejected"


def test_an_age_finding_must_name_known_inputs():
    finding = {
        "id": "demography:AGE-1",
        "original_id": "AGE-1",
        "domain": "demography",
        "usable": True,
        "derived": True,
        "source_ids": ["projection"],
        "source_reference": "projection_groups.csv",
        "source_rows": [{}],
        "source_row_number": 1,
        "derived_from": ["demography:AGE-2"],
    }
    problems = integrity_problems([finding], {"projection": {}})
    assert problems == ["demography:AGE-1:unknown_lineage_finding:demography:AGE-2"]
    assert integrity_problems([{**finding, "domain": "finance"}], {}) == []
