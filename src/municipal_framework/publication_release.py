"""Build digest, owner approval record and release checks for composition websites."""

from __future__ import annotations

import hashlib
import html
import json
import re
from datetime import date
from pathlib import Path

SOURCE_REPOSITORY_URL = "https://github.com/honza-kasik/municipal-development-framework"
FRAMEWORK_NAME = "Municipal Development Framework"
INDEPENDENCE_MARKER = "Nezávislé zpracování veřejných dat"
STATE_GENERATED = "generated"
STATE_APPROVED = "approved_public_edition"
REQUIRED_DECISIONS = (
    "ai_disclosure",
    "principal_findings",
    "rights_and_distribution",
    "final_release",
)
REQUIRED_FIELDS = (
    "publisher", "correction_contact", "approved_by", "approved_on", "build_digest",
)
# Visible wording that belongs to the pending state only and must not reach an approved edition.
REVIEW_ONLY_PHRASES = (
    "k připomínkám",
    "review_candidate",
    "pracovní verze",
    "kandidát",
    "nebyl schválen",
    "zatím neschválen",
    "publisher_authorized",
    "todo",
    "placeholder",
    "doplnit",
)
_PLACEHOLDER = re.compile(r"^\s*(<.*>|\.\.\.|-|—|tbd|todo|doplnit.*)\s*$", re.IGNORECASE)


def publication_code_digest() -> str:
    """Digest of the installed framework package (code, assets and configuration)."""
    root = Path(__file__).resolve().parent
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if (
            not path.is_file()
            or "__pycache__" in rel.parts
            or path.suffix in {".pyc", ".pyo"}
            or any(part.startswith(".") for part in rel.parts)
        ):
            continue
        digest.update(rel.as_posix().encode("utf-8") + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).hexdigest().encode("ascii") + b"\n")
    return digest.hexdigest()


def build_digest(
    *, contract_version: str, analysis_fingerprint: str, verified_domains,
    interpretation_sha256, ai_tools, analytics_sha256=None
) -> str:
    """Input digest of a publication; independent of the release record and of the state."""
    payload = {
        "publication_contract_version": contract_version,
        "analysis_fingerprint": analysis_fingerprint,
        "verified_upstream_domains": sorted(verified_domains),
        "interpretation_sha256": interpretation_sha256,
        "ai_tools": sorted(ai_tools or ()),
        "analytics_sha256": analytics_sha256,
        "publication_code_digest": publication_code_digest(),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _filled(value) -> bool:
    return isinstance(value, str) and bool(value.strip()) and not _PLACEHOLDER.match(value)


def _is_contact(value: str) -> bool:
    value = value.strip()
    return bool(
        re.match(r"^https://\S+$", value)
        or re.match(r"^mailto:[^@\s]+@[^@\s]+\.[^@\s]+$", value)
        or re.match(r"^[^@\s:/]+@[^@\s]+\.[^@\s]+$", value)
    )


def release_record_problems(record, expected_digest: str | None = None) -> list[str]:
    """Problems that prevent an owner-approved build; empty when the record is complete."""
    if not isinstance(record, dict):
        return ["release record must be a JSON object"]
    if "build_digest" not in record and "candidate_digest" in record:
        record = {**record, "build_digest": record["candidate_digest"]}
    problems = []
    if record.get("release_state") != STATE_APPROVED:
        problems.append(f"release_state must be {STATE_APPROVED}")
    for field in REQUIRED_FIELDS:
        if not _filled(record.get(field)):
            problems.append(f"missing owner field: {field}")
    if _filled(record.get("approved_on")):
        try:
            approved_on = record["approved_on"].strip()
            if date.fromisoformat(approved_on).isoformat() != approved_on:
                raise ValueError
        except ValueError:
            problems.append("approved_on must be an ISO date (YYYY-MM-DD)")
    if _filled(record.get("correction_contact")) and not _is_contact(record["correction_contact"]):
        problems.append("correction_contact must be an https URL or an e-mail address")
    repository = record.get("source_repository")
    if repository is not None and not (
        isinstance(repository, str) and re.match(r"^https://\S+$", repository.strip())
    ):
        problems.append("source_repository must be an https URL")
    publisher_url = record.get("publisher_url")
    if publisher_url is not None and not (
        isinstance(publisher_url, str) and re.match(r"^https://\S+$", publisher_url.strip())
    ):
        problems.append("publisher_url must be an https URL or omitted")
    if not isinstance(record.get("publisher_is_municipality", False), bool):
        problems.append("publisher_is_municipality must be true or false")
    statement = record.get("human_check_statement")
    if statement is not None and not _filled(statement):
        problems.append("human_check_statement must be text supplied by the owner or omitted")
    decisions = record.get("decisions") if isinstance(record.get("decisions"), dict) else {}
    for decision in REQUIRED_DECISIONS:
        if decisions.get(decision) != "approved":
            problems.append(f"owner decision not approved: {decision}")
    if (
        _filled(record.get("build_digest"))
        and not re.fullmatch(r"[a-f0-9]{64}", record["build_digest"].strip())
    ):
        problems.append("build_digest must be a SHA-256 digest")
    elif (
        expected_digest is not None and _filled(record.get("build_digest"))
        and record["build_digest"].strip() != expected_digest
    ):
        problems.append(
            "build_digest does not match this build; the owner approved a different build"
        )
    return problems


def public_release_record(record: dict) -> dict:
    """The owner record fields that are published with an approved edition."""
    statement = record.get("human_check_statement")
    return {
        "release_state": STATE_APPROVED,
        "build_digest": record.get("build_digest", record.get("candidate_digest")).strip(),
        "publisher": record["publisher"].strip(),
        "publisher_url": (
            record["publisher_url"].strip() if record.get("publisher_url") else None
        ),
        "publisher_is_municipality": record.get("publisher_is_municipality", False) is True,
        "correction_contact": record["correction_contact"].strip(),
        "source_repository": (record.get("source_repository") or SOURCE_REPOSITORY_URL).strip(),
        "approved_by": record["approved_by"].strip(),
        "approved_on": record["approved_on"].strip(),
        "decisions": {decision: "approved" for decision in REQUIRED_DECISIONS},
        "human_check_statement": statement.strip() if isinstance(statement, str) else None,
    }


def load_release_record(path: Path, expected_digest: str) -> dict:
    """Read and check an owner release record; refuse incomplete or mismatched records."""
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"Release record not found: {path.name}")
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(f"Release record is not valid JSON: {error.msg}") from error
    problems = release_record_problems(record, expected_digest)
    if problems:
        raise ValueError("Release record refused: " + "; ".join(problems))
    return public_release_record(record)


def independence_note(municipality: str) -> str:
    """Fixed wording, so an edition cannot use it to imply municipal endorsement."""
    return (
        f"{INDEPENDENCE_MARKER}, nikoli oficiální dokument ani stanovisko obce "
        f"{html.escape(municipality)}."
    )


def contact_href(contact: str) -> str:
    contact = contact.strip()
    if contact.startswith(("https://", "mailto:")):
        return contact
    return "mailto:" + contact


def contact_label(contact: str) -> str:
    contact = contact.strip()
    return contact[len("mailto:"):] if contact.startswith("mailto:") else contact


def cz_date(value: str) -> str:
    parsed = date.fromisoformat(value)
    return f"{parsed.day}. {parsed.month}. {parsed.year}"


def link(href: str, label: str | None = None) -> str:
    return f'<a href="{html.escape(href, quote=True)}">{html.escape(label or href)}</a>'


def _visible_text(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".html":
        text = re.sub(r"<(script|style)\b.*?</\1>", " ", text, flags=re.S | re.I)
        text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    return re.sub(r"\s+", " ", text)


def visible_review_phrase_problems(site: Path) -> list[str]:
    site = Path(site)
    candidates = sorted(site.glob("*.html")) + [
        site / name for name in ("ATTRIBUTION.md", "interpretation.md") if (site / name).is_file()
    ]
    problems = []
    for path in candidates:
        text = _visible_text(path).casefold()
        for phrase in REVIEW_ONLY_PHRASES:
            if phrase in text:
                problems.append(f"{path.name}: review-only wording '{phrase}'")
    return problems


def release_gate(site: Path) -> list[str]:
    """All problems that block external release of a built publication."""
    from municipal_framework.publication_composition import verify_composition_publication

    site = Path(site)
    manifest_path = site / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict):
            return ["manifest.json must be a JSON object"]
        problems = list(verify_composition_publication(site))
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as error:
        return [f"publication could not be verified: {error}"]
    if manifest.get("status") != STATE_APPROVED or manifest.get("publisher_authorized") is not True:
        problems.append(
            "publication is not an owner-approved public edition "
            f"(status={manifest.get('status')}, "
            f"publisher_authorized={manifest.get('publisher_authorized')})"
        )
        return sorted(set(problems))
    record = manifest.get("release")
    if not isinstance(record, dict):
        return sorted(set(problems))
    problems.extend(visible_review_phrase_problems(site))
    index = site / "index.html"
    if (
        index.is_file() and _filled(record.get("publisher"))
        and _filled(record.get("correction_contact"))
    ):
        footer = _visible_text(index)
        if record["publisher"].strip() not in footer:
            problems.append("index.html does not name the responsible publisher")
        if contact_label(record["correction_contact"]) not in footer:
            problems.append("index.html does not show the correction contact")
    # Every page credits the framework and, unless the municipality itself publishes,
    # states that the website is not an official municipal document.
    for page in sorted(site.glob("*.html")):
        text = _visible_text(page)
        if f"Vytvořeno nástrojem {FRAMEWORK_NAME}" not in text:
            problems.append(f"{page.name} does not credit {FRAMEWORK_NAME}")
        if record.get("publisher_is_municipality") is not True and INDEPENDENCE_MARKER not in text:
            problems.append(f"{page.name} does not state that the edition is independent")
    return sorted(set(problems))
