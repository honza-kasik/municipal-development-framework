"""Shared analytical findings for verified inter-municipal migration outputs."""

import re

from municipal_framework.status_rules import Coverage, Value, is_usable

MIGRATION_UNIT = "events"
MIGRATION_EXPORT_UNIT = "registered_internal_migration_events"
USABLE_FINDING_STATUSES = frozenset(
    {Value.OBSERVED, Value.OBSERVED_ZERO, Value.CALCULATED, Value.PARTIAL}
)


def without_other_municipalities(sources, code):
    """Sources by name, without the yearly migration of other municipalities.

    It only checks the sum of a district and has hundreds of files, so a list for readers leaves
    it to the complete register.
    """
    def own(name):
        place = re.search(r"\bmobility_(\d{6})_\d{4}$", str(name))
        return place is None or place[1] == code

    return {name: info for name, info in sources.items() if own(name)}


def flow_finding_id(year, origin_code, destination_code):
    return f"MIG-FLOW-{int(year)}-{origin_code}-{destination_code}"


def coverage_finding_id(year, direction):
    return f"MIG-COVERAGE-{int(year)}-{str(direction).upper()}"


def finding_is_usable(finding):
    if not isinstance(finding, dict):
        return False
    if "usable" in finding:
        return bool(finding.get("usable")) and is_usable(finding.get("consumption_status"))
    return str(finding.get("status") or "").casefold() in USABLE_FINDING_STATUSES


def _int_or_none(value):
    if value in (None, ""):
        return None
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def build_migration_findings(flows, coverage_rows, code):
    """Build deterministic analytical findings for verified migration rows."""

    findings = []
    seen = set()
    coverage_status = {}
    for row in coverage_rows:
        direction = row.get("direction")
        year = _int_or_none(row.get("year"))
        if direction not in {"in", "out"} or year is None:
            continue
        status = str(row.get("status") or Value.UNAVAILABLE)
        coverage_status[(direction, year)] = status
        finding_id = coverage_finding_id(year, direction)
        if finding_id in seen:
            raise ValueError(f"Duplicate migration finding id {finding_id}")
        seen.add(finding_id)
        numeric_status = status in {Value.OBSERVED, Value.OBSERVED_ZERO, Value.PARTIAL}
        value = _int_or_none(row.get("observed_moves")) if numeric_status else None
        source_id = str(row.get("source_id") or "")
        finding = {
            "id": finding_id,
            "kind": "migration_coverage",
            "status": status,
            "year": year,
            "direction": direction,
            "value": value,
            "unit": MIGRATION_UNIT,
            "unit_detail": MIGRATION_EXPORT_UNIT,
            "dataset": "domestic_migration_coverage.csv",
            "row_key": f"{year}:{direction}",
            "source_ids": [source_id] if source_id else [],
        }
        for field in (
            "pairs_reported",
            "pairs_with_moves",
            "zero_pairs",
            "suppressed_pairs",
        ):
            finding[field] = _int_or_none(row.get(field))
        findings.append(finding)
    for row in flows:
        status = row.get("status")
        if status not in {Value.OBSERVED, Value.OBSERVED_ZERO}:
            continue
        year = _int_or_none(row.get("year"))
        origin = str(row.get("origin_code") or "")
        destination = str(row.get("destination_code") or "")
        if year is None or not origin or not destination:
            raise ValueError("Invalid migration flow row for analytical findings")
        if destination == code and origin != code:
            direction = "in"
            peer = origin
        elif origin == code and destination != code:
            direction = "out"
            peer = destination
        else:
            raise ValueError(
                "Migration flow row does not involve the selected municipality: "
                f"{year}/{origin}/{destination}"
            )
        finding_id = flow_finding_id(year, origin, destination)
        if finding_id in seen:
            raise ValueError(f"Duplicate migration finding id {finding_id}")
        seen.add(finding_id)
        coverage = coverage_status.get((direction, year))
        finding_status = Value.PARTIAL if coverage == Coverage.PARTIAL else status
        source_id = str(row.get("source_id") or "")
        findings.append(
            {
                "id": finding_id,
                "kind": "observed_migration_flow",
                "status": finding_status,
                "observation_status": status,
                "year": year,
                "direction": direction,
                "origin_code": origin,
                "origin_name": str(row.get("origin_name") or ""),
                "destination_code": destination,
                "destination_name": str(row.get("destination_name") or ""),
                "peer_code": peer,
                "value": _int_or_none(row.get("moves")),
                "unit": MIGRATION_UNIT,
                "unit_detail": MIGRATION_EXPORT_UNIT,
                "dataset": "domestic_migration.csv",
                "row_key": f"{year}:{origin}:{destination}",
                "source_ids": [source_id] if source_id else [],
            }
        )
    return findings


def lookup_migration_finding(findings_by_id, finding_id, prefix=""):
    key = f"{prefix}{finding_id}"
    return findings_by_id.get(key)


def verify_migration_aggregate(finding_ids, expected_value, findings_by_id, prefix=""):
    """Verify that usable annual findings sum exactly to a multi-year claim value."""

    if not finding_ids:
        raise ValueError("Migration aggregate claim lacks analytical finding references")
    total = 0
    for finding_id in finding_ids:
        finding = lookup_migration_finding(findings_by_id, finding_id, prefix)
        if finding is None:
            raise ValueError(f"Migration analytical finding is missing: {finding_id}")
        if not finding_is_usable(finding):
            raise ValueError(f"Migration analytical finding is not usable: {finding_id}")
        value = finding.get("value")
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise ValueError(f"Migration analytical finding has no numeric value: {finding_id}")
        total += value
    if total != expected_value:
        raise ValueError(
            f"Migration analytical findings sum to {total}, expected {expected_value}"
        )
    return total
