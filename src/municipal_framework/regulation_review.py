"""Verify proposed planning citations against a pinned PDF for local review."""

import csv
import hashlib
import io
import json
import re
from collections import Counter
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urldefrag, urlsplit

from pypdf import PdfReader
from pypdf.errors import PdfReadError

_AREA = r"[A-Z]{2}\.[A-Z][0-9]+"
_AGREEMENT = re.compile(
    r"\([0-9]+\) (?P<rule>PS\.[A-Z][0-9]+): [^:]+? – plocha pro uzavření plánovací smlouvy, "
    r"jejíž obsahem je zejména vzájemná povinnost města a stavebníka poskytnout si "
    r"součinnost při realizaci: a\) záměru v plo(?:še|chách) "
    rf"(?P<areas>{_AREA}(?:, {_AREA})*),"
)
_FIELDS = (
    "plan_id",
    "area_id",
    "regulation_id",
    "claim",
    "value",
    "unit",
    "pdf_sha256",
    "page_reference",
    "page_url",
    "citation",
    "context",
    "citation_status",
    "evidence_status",
    "review_required",
)
REVIEW_INPUT_ROLES = {"regulation_review_pdf", "regulation_review_decisions"}
REVIEW_CONTRACT_VERSION = "1.1.1"
_DEPENDENCIES = {"context_only", "conditional_without_input", "required"}
_DECISIONS = {"context_only", "conditional_without_input", "needs_model_input", "unable_to_assess"}
_PDF_READ_ERRORS = (
    PdfReadError,
    ValueError,
    OSError,
    KeyError,
    TypeError,
    RecursionError,
    NotImplementedError,
)


def _literal_match(page, citation):
    # Keep case, punctuation, diacritics and digits. Allow layout whitespace only.
    literal = r"\s+".join(map(re.escape, citation.split()))
    return list(re.finditer(r"(?<!\w)" + literal + r"(?!\w)", page))


def _agreement_link(record, match, page):
    if record.get("claim") != "planning_agreement_project_area":
        return "needs_review"
    # The source clause must start on its own line. The narrow grammar checks
    # only membership of the explicit project-area list in the named agreement.
    start_of_line = page.rfind("\n", 0, match.start()) + 1
    parsed = _AGREEMENT.fullmatch(" ".join(match.group().split()))
    if not parsed or page[start_of_line : match.start()].strip():
        return "needs_review"
    # A comma may introduce another area on this line or the next. A complete
    # list in this supported layout ends at the next lettered item.
    if not re.match(r"\s+b\)", page[match.end() :]):
        return "needs_review"
    if (
        record.get("regulation_id") == parsed["rule"] == record.get("value")
        and record.get("area_id") in parsed["areas"].split(", ")
        and not record.get("unit")
    ):
        return "text_binding_verified"
    return "binding_mismatch"


def _review(record, reader, texts):
    citation = record.get("citation")
    page_number = record.get("page_reference")
    if isinstance(page_number, str) and re.fullmatch(r"[1-9][0-9]{0,8}", page_number):
        page_number = int(page_number)
    try:
        valid_page = type(page_number) is int and 1 <= page_number <= len(reader.pages)
    except _PDF_READ_ERRORS:
        return "page_unreadable", "unverified", "", None
    if not isinstance(citation, str) or not citation.strip():
        return "not_supplied", "unverified", "", page_number if valid_page else None
    if not valid_page:
        return "invalid_page", "unverified", "", None
    if page_number not in texts:
        try:
            texts[page_number] = reader.pages[page_number - 1].extract_text() or ""
        except _PDF_READ_ERRORS:
            texts[page_number] = None
    page = texts[page_number]
    if page is None:
        return "page_unreadable", "unverified", "", page_number
    if not page.strip():
        return "no_text_layer", "unverified", "", page_number
    matches = _literal_match(page, citation)
    if not matches:
        return "not_found", "unverified", "", page_number
    if len(matches) > 1:
        return "ambiguous", "needs_review", "", page_number
    match = matches[0]
    context = " ".join(page[max(0, match.start() - 150) : match.end() + 150].split())
    return "matched", _agreement_link(record, match, page), context, page_number


def load_review_inputs(adapter, payload):
    """Read the optional citation bundle and snapshot its local inputs once."""
    path = Path(adapter)
    if not isinstance(payload, dict) or "citation_review" not in payload:
        return None, {}, []
    config = payload["citation_review"]
    if not isinstance(config, dict):
        return {}, {}, ["citation_review_not_an_object"]

    inputs = {}
    issues = []
    for field, role in (
        ("pdf", "regulation_review_pdf"),
        ("decisions", "regulation_review_decisions"),
    ):
        if field not in config and field == "decisions":
            continue
        value = config.get(field)
        if not isinstance(value, str) or not value.strip():
            issues.append(f"invalid_{field}_path")
            continue
        input_path = path.parent / value
        try:
            content = input_path.read_bytes() if input_path.is_file() else None
        except OSError:
            content = None
        inputs[role] = (input_path, content)
    return config, inputs, issues


def review_input_identity(role, path, content):
    return {
        "role": role,
        "sha256": hashlib.sha256(content).hexdigest() if content is not None else None,
        "suffix": path.suffix.casefold(),
    }


def _read_decisions(inputs):
    if "regulation_review_decisions" not in inputs:
        return "not_supplied", {}
    _, content = inputs["regulation_review_decisions"]
    if content is None:
        return "unavailable", {}
    try:
        payload = json.loads(content)
        rows = payload["decisions"]
        if not isinstance(rows, list):
            raise ValueError
        decisions = {}
        for row in rows:
            key = row["review_id"]
            if (
                not re.fullmatch(r"[a-f0-9]{64}", key)
                or key in decisions
                or row["disposition"] not in _DECISIONS
                or any(
                    not isinstance(row[k], str) or not row[k].strip()
                    for k in ("reviewer", "reason")
                )
            ):
                raise ValueError
            date.fromisoformat(row["reviewed_on"])
            decisions[key] = {
                field: row[field]
                for field in (
                    "review_id",
                    "disposition",
                    "reviewer",
                    "reason",
                    "reviewed_on",
                )
            }
    except (ValueError, KeyError, TypeError):
        return "invalid", {}
    return "available", decisions


def _source_url(value):
    if not isinstance(value, str) or not value:
        return ""
    try:
        parts = urlsplit(value)
        if (
            parts.scheme == "https"
            and parts.hostname
            and parts.username is None
            and parts.password is None
        ):
            return urldefrag(value)[0]
    except ValueError:
        pass
    return ""


def _pdf_reader(content, expected_hash):
    if content is None:
        return "pdf_unavailable", None, None
    digest = hashlib.sha256(content).hexdigest()
    if digest != expected_hash:
        return "pdf_checksum_mismatch", digest, None
    try:
        reader = PdfReader(io.BytesIO(content))
        if not reader.is_encrypted:
            return "available", digest, reader
    except _PDF_READ_ERRORS:
        pass
    return "pdf_unreadable", digest, None


def review_planning_assertions(config, inputs, input_issues, effective_areas, municipality_code):
    """Check separately declared assertions against an independently pinned plan version."""
    issues = list(input_issues)
    plan_id = config.get("plan_id")
    effective_date = config.get("effective_date")
    expected_hash = config.get("pdf_sha256")
    assertions = config.get("assertions")
    if not isinstance(plan_id, str) or not plan_id.strip():
        plan_id = ""
        issues.append("invalid_plan_id")
    try:
        valid_date = date.fromisoformat(effective_date).isoformat() == effective_date
    except (TypeError, ValueError):
        valid_date = False
    if not valid_date:
        issues.append("invalid_effective_date")
    if not isinstance(expected_hash, str) or not re.fullmatch(r"[a-f0-9]{64}", expected_hash):
        issues.append("invalid_pdf_pin")
    source_url = _source_url(config.get("source_url"))
    if config.get("source_url") and not source_url:
        issues.append("invalid_source_url")
    if not isinstance(assertions, list) or not assertions:
        issues.append("invalid_assertions")
        assertions = []
    config_invalid = any(issue != "invalid_decisions_path" for issue in issues)
    _, content = inputs.get("regulation_review_pdf", (None, None))
    pdf_status, digest, reader = _pdf_reader(content, expected_hash)
    decision_state, decisions = _read_decisions(inputs)
    texts, reviewed, scoped = {}, {}, []
    for record in assertions:
        if not isinstance(record, dict):
            issues.append("invalid_assertion")
            continue
        key = tuple(record.get(field) for field in ("area_id", "regulation_id", "claim"))
        if any(not isinstance(value, str) or not value.strip() for value in key):
            issues.append("invalid_assertion_identity")
            if not isinstance(key[0], str) or not key[0].strip():
                continue
        scoped.append((key, record))
    duplicates = Counter(key for key, _ in scoped if all(isinstance(value, str) for value in key))
    for key, record in scoped:
        area = effective_areas.get((plan_id, key[0]))
        scope_status = "plan_area_not_found"
        if area is not None:
            scope_status = (
                "matched"
                if valid_date and effective_date == area["effective_date"]
                else "plan_version_mismatch"
            )
        dependency = record.get("capacity_dependency")
        question = record.get("question", "")
        row_invalid = (
            any(not isinstance(value, str) or not value.strip() for value in key)
            or not isinstance(dependency, str)
            or dependency not in _DEPENDENCIES
            or not isinstance(question, str)
            or (dependency != "context_only" and not question.strip())
        )
        if all(isinstance(value, str) for value in key) and duplicates[key] > 1:
            row_invalid = True
        if row_invalid:
            issues.append("invalid_or_duplicate_assertion")
        official_url = _source_url(area.get("source_url")) if area else ""
        pin = area.get("pdf_sha256") if area else None
        source_bound = (
            scope_status == "matched"
            and bool(official_url)
            and bool(pin)
            and expected_hash == pin
            and (not source_url or source_url == official_url)
        )
        status, evidence, context, page_number = "unverified_plan_document", "unverified", "", None
        if config_invalid or row_invalid:
            status = "invalid_review_configuration"
        elif scope_status != "matched":
            status = scope_status
        elif source_bound:
            if reader is None:
                status = pdf_status
            else:
                status, evidence, context, page_number = _review(record, reader, texts)
        identity = {
            field: record.get(field)
            for field in (
                "area_id",
                "regulation_id",
                "claim",
                "capacity_dependency",
                "citation",
                "page_reference",
                "value",
                "unit",
                "question",
            )
        } | {
            "municipality_code": municipality_code,
            "plan_id": plan_id,
            "effective_date": effective_date,
            "pdf_sha256": expected_hash,
            "plan_document_id": area.get("plan_document_id") if area else None,
            "source_url": official_url,
        }
        review_id = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        decision = (
            decisions.get(review_id)
            if status == "matched" and evidence != "binding_mismatch"
            else None
        )
        effect = (
            dependency
            if isinstance(dependency, str) and dependency in _DEPENDENCIES
            else "required"
        )
        if decision and decision["disposition"] in {"context_only", "conditional_without_input"}:
            effect = decision["disposition"]
        elif decision and decision["disposition"] == "needs_model_input":
            effect = "required"
        page_url = f"{official_url}#page={page_number}" if page_number is not None else ""
        reviewed[review_id] = identity | {
            "review_id": review_id,
            "scope_status": scope_status,
            "applicable_as_of": scope_status == "matched",
            "capacity_scope_matched": area is not None,
            "citation_status": status,
            "evidence_status": evidence,
            "context": context,
            "page_url": page_url,
            "decision": decision,
            "capacity_effect": effect,
        }
    return {
        "contract_version": REVIEW_CONTRACT_VERSION,
        "pdf_status": pdf_status,
        "actual_pdf_sha256": digest,
        "decision_file_status": decision_state,
        "configuration_issues": sorted(set(issues)),
        "unused_decision_ids": sorted(
            set(decisions)
            - {row["review_id"] for row in reviewed.values() if row["decision"] is not None}
        ),
        "assertions": sorted(reviewed.values(), key=lambda row: row["review_id"]),
    }


def review_regulations(pdf, adapter, out):
    """Write one review row per assertion. This output is separate from the planning adapter."""
    if out.resolve() in {pdf.resolve(), adapter.resolve()} or (
        out.exists() and any(out.samefile(path) for path in (pdf, adapter) if path.exists())
    ):
        raise ValueError("The review output must be separate from both inputs")
    data = json.loads(adapter.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("regulations"), list):
        raise ValueError("Expected a JSON object with a regulations list")
    plan_id = data.get("plan_id")
    if not isinstance(plan_id, str) or not plan_id.strip():
        raise ValueError("Expected a non-empty plan_id for the pinned document")
    records = data["regulations"]
    for record in records:
        if not isinstance(record, dict) or record.get("plan_id", plan_id) != plan_id:
            raise ValueError("Each regulation must belong to the pinned plan_id")
        if not isinstance(record.get("regulation_id"), str) or not record["regulation_id"].strip():
            raise ValueError("Each regulation must have a non-empty regulation_id")

    local_url = pdf.resolve().as_uri()
    declared_url = data.get("source_url")
    source_url = _source_url(declared_url) if declared_url else local_url
    if not source_url:
        raise ValueError("Expected an HTTPS source_url without credentials")
    try:
        content = pdf.read_bytes() if pdf.is_file() else None
    except OSError:
        content = None
    pdf_status, digest, reader = _pdf_reader(content, data.get("pdf_sha256"))
    if reader is None:
        raise ValueError(
            {
                "pdf_unavailable": "Could not read the PDF file",
                "pdf_checksum_mismatch": "PDF checksum differs from the adapter pin",
                "pdf_unreadable": "Pinned PDF cannot be opened",
            }[pdf_status]
        )

    texts = {}
    rows = []
    for record in records:
        status, evidence, context, page_number = _review(record, reader, texts)
        row = {field: record.get(field, "") for field in _FIELDS}
        row.update(
            plan_id=plan_id,
            pdf_sha256=digest,
            citation_status=status,
            evidence_status=evidence,
            review_required=evidence != "text_binding_verified",
            context=context,
            page_url=f"{local_url}#page={page_number}" if page_number is not None else "",
        )
        rows.append(row)

    with NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        newline="",
        dir=out.parent,
        delete_on_close=False,
    ) as stream:
        writer = csv.DictWriter(stream, fieldnames=(*_FIELDS, "source_url"))
        writer.writeheader()
        for row in rows:
            row["source_url"] = source_url
            writer.writerow(
                {
                    key: "'" + value
                    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@"))
                    else value
                    for key, value in row.items()
                }
            )
        stream.close()
        Path(stream.name).replace(out)
