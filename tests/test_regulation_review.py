import csv
import hashlib
import json

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from municipal_framework.cli import main
from municipal_framework.regulation_review import _agreement_link, _literal_match


def _write_text_pdf(pdf, *, unreadable_page=False):
    writer = PdfWriter()
    page = writer.add_blank_page(200, 200)
    page[NameObject("/Resources")] = DictionaryObject(
        {
            NameObject("/Font"): DictionaryObject(
                {
                    NameObject("/F1"): DictionaryObject(
                        {
                            NameObject("/Type"): NameObject("/Font"),
                            NameObject("/Subtype"): NameObject("/Type1"),
                            NameObject("/BaseFont"): NameObject("/Helvetica"),
                        }
                    ),
                }
            ),
        }
    )
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf (Area A: 30 %) Tj ET")
    page.replace_contents(stream)
    writer.add_blank_page(200, 200)
    if unreadable_page:
        unreadable = writer.add_blank_page(200, 200)
        unreadable[NameObject("/Resources")] = page[NameObject("/Resources")]
        unsupported_stream = DecodedStreamObject()
        unsupported_stream[NameObject("/Filter")] = NameObject("/UnrecognizedFilter")
        unsupported_stream.set_data(b"This page uses an unsupported content stream")
        unreadable.replace_contents(unsupported_stream)
    writer.write(pdf)


def test_review_checks_the_pinned_pdf_page_without_confirming_numeric_scope(tmp_path):
    pdf, adapter, out = (tmp_path / name for name in ("plan.pdf", "rules.json", "review.csv"))
    _write_text_pdf(pdf)

    record = {
        "regulation_id": "height",
        "area_id": "B",
        "claim": "maximum_coverage",
        "value": "30",
        "unit": "%",
        "citation": "Area A: 30 %",
        "page_reference": 1,
    }
    data = {
        "plan_id": "plan-1",
        "pdf_sha256": hashlib.sha256(pdf.read_bytes()).hexdigest(),
        "regulations": [
            record,
            dict(record, regulation_id="whitespace", citation="Area A:\n30 %"),
            dict(record, regulation_id="altered", citation="Area A: 31 %"),
            dict(record, regulation_id="page", page_reference=3),
            dict(record, regulation_id="blank", page_reference=2),
            dict(record, regulation_id="legacy", citation=""),
        ],
    }
    adapter.write_text(json.dumps(data), encoding="utf-8")
    command = ["review-regulation-citations", str(pdf), str(adapter), "--out", str(out)]
    assert main(command) == 0
    with out.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert [row["citation_status"] for row in rows] == [
        "matched",
        "matched",
        "not_found",
        "invalid_page",
        "no_text_layer",
        "not_supplied",
    ]
    assert rows[0]["evidence_status"] == "needs_review"
    assert rows[0]["review_required"] == "True"
    assert rows[0]["page_url"] == f"{pdf.as_uri()}#page=1"
    assert rows[2]["page_url"] == f"{pdf.as_uri()}#page=1"
    assert rows[3]["page_url"] == ""
    assert rows[4]["page_url"] == f"{pdf.as_uri()}#page=2"

    original = out.read_bytes()
    assert main(command) == 0
    assert out.read_bytes() == original
    for pinned_input in (pdf, adapter):
        hardlink = tmp_path / (pinned_input.stem + "-alias.csv")
        hardlink.hardlink_to(pinned_input)
        input_bytes = pinned_input.read_bytes()
        with pytest.raises(SystemExit) as result:
            main([*command[:-1], str(hardlink)])
        assert result.value.code == 2
        assert pinned_input.read_bytes() == input_bytes

    pdf.write_bytes(pdf.read_bytes() + b"\n% changed\n")
    with pytest.raises(SystemExit) as result:
        main(command)
    assert result.value.code == 2
    assert out.read_bytes() == original


@pytest.mark.parametrize("failure", ["credential_url", "unreadable_pdf"])
def test_standalone_reports_invalid_sources_without_writing_csv(tmp_path, capsys, failure):
    pdf, adapter, out = (tmp_path / name for name in ("plan.pdf", "rules.json", "review.csv"))
    if failure == "unreadable_pdf":
        pdf.write_bytes(b"")
    else:
        _write_text_pdf(pdf)
    proposal = {
        "plan_id": "P1",
        "pdf_sha256": hashlib.sha256(pdf.read_bytes()).hexdigest(),
        "regulations": [{"regulation_id": "R1", "citation": "Area A: 30 %", "page_reference": 1}],
    }
    if failure == "credential_url":
        proposal["source_url"] = "https://fixture-user:test-secret@example.test/plan.pdf"
    adapter.write_text(json.dumps(proposal), encoding="utf-8")
    with pytest.raises(SystemExit) as result:
        main(["review-regulation-citations", str(pdf), str(adapter), "--out", str(out)])
    assert result.value.code == 2
    assert not out.exists()
    error = capsys.readouterr().err
    assert "test-secret" not in error
    if failure == "credential_url":
        assert "HTTPS source_url without credentials" in error
    else:
        assert "Pinned PDF cannot be opened" in error


def test_agreement_link_requires_exact_area_rule_and_value():
    citation = (
        "(1) PS.A1: Example – plocha pro uzavření plánovací smlouvy, "
        "jejíž obsahem je zejména vzájemná povinnost města a stavebníka poskytnout si "
        "součinnost při realizaci: a) záměru v plochách SU.A100, SU.A200,"
    )
    page = "Heading\n" + citation + "\nb) related infrastructure."
    (match,) = _literal_match(page, citation)
    record = {
        "claim": "planning_agreement_project_area",
        "regulation_id": "PS.A1",
        "value": "PS.A1",
        "area_id": "SU.A200",
    }
    assert _agreement_link(record, match, page) == "text_binding_verified"
    (truncated,) = _literal_match(page, citation.removesuffix(" SU.A200,"))
    assert _agreement_link(record, truncated, page) == "needs_review"
    for changed in ({"area_id": "SU.A20"}, {"value": "PS.A2"}, {"unit": "%"}):
        assert _agreement_link(record | changed, match, page) == "binding_mismatch"
    inline_page = "See " + citation
    (inline_match,) = _literal_match(inline_page, citation)
    assert _agreement_link(record, inline_match, inline_page) == "needs_review"
