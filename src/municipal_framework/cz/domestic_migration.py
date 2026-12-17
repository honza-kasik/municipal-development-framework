"""Validate and export annual inter-municipal migration flows from CSU Mobilita."""

import csv
import json
from urllib.parse import parse_qs, urlsplit

from municipal_framework.cz.demography_sources import mobility_year_source
from municipal_framework.cz.normalize import territory_years, valid_code
from municipal_framework.mobility_diagnostics import read_mobility

FLOW_FIELDS = (
    "year",
    "origin_code",
    "origin_name",
    "destination_code",
    "destination_name",
    "moves",
    "status",
    "source_id",
    "source_url",
)
COVERAGE_FIELDS = (
    "year",
    "direction",
    "status",
    "observed_moves",
    "pairs_reported",
    "pairs_with_moves",
    "zero_pairs",
    "suppressed_pairs",
    "source_id",
    "source_url",
    "reason",
)
DIRECTIONS = ("in", "out")
DIRECTION_FIELDS = {"in": "dojizdejiciPocet", "out": "vyjizdejiciPocet"}
DIRECTION_MEANINGS = {
    "in": "dojizdejiciPocet: arrivals into the selected municipality from the peer",
    "out": "vyjizdejiciPocet: departures from the selected municipality to the peer",
}
VERIFIED_COVERAGE_STATUSES = frozenset({"observed", "observed_zero"})
MISSING_ROW_SEMANTICS = (
    "Pairs omitted from the API response are not reported and are never filled as zero. "
    "Only explicit pair rows returned by the source are exported; explicit zero values "
    "keep status observed_zero."
)


def export_rows(path, fields, rows):
    """Write one analytical CSV with a stable header even when no rows survived."""

    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(fields))
        writer.writeheader()
        writer.writerows(rows)


def _coordinated_url(url, code, year):
    parsed = urlsplit(url)
    query = parse_qs(parsed.query)
    expected = {
        "KodCisUzemi": ["43"],
        "KodUzemi": [code],
        "NazevTabulkyMatice": ["migrace"],
        "UkazatelNazev": ["POCET"],
        "TimeExtent": [str(year)],
    }
    return parsed.path.endswith("/DojizdkovyProud") and all(
        query.get(key) == value for key, value in expected.items()
    )


def _registry_by_year(path, years):
    if not years:
        return {}
    wanted = set(years)
    territories = territory_years(path, min(wanted), max(wanted))
    result = {}
    for (code, year), (name, _district, _orp) in territories.items():
        if year in wanted:
            result.setdefault(year, {})[code] = name
    return result


def _empty_coverage(year, direction, status, source_id, source_url, reason):
    return {
        "year": year,
        "direction": direction,
        "status": status,
        "observed_moves": "",
        "pairs_reported": "",
        "pairs_with_moves": "",
        "zero_pairs": "",
        "suppressed_pairs": "",
        "source_id": source_id,
        "source_url": source_url,
        "reason": reason,
    }


def _flow_row(year, origin_code, origin_name, destination_code, destination_name,
              moves, source_id, source_url):
    return {
        "year": year,
        "origin_code": origin_code,
        "origin_name": origin_name,
        "destination_code": destination_code,
        "destination_name": destination_name,
        "moves": moves,
        "status": "observed" if moves > 0 else "observed_zero",
        "source_id": source_id,
        "source_url": source_url,
    }


def _parse_payload(payload, code):
    """Validate the source response structure before any coverage classification."""

    if not isinstance(payload, dict):
        raise ValueError("Mobilita response is not a JSON object")
    if payload.get("kodUzemi") != code:
        raise ValueError("Mobilita response geography disagrees with request")
    totals = []
    for field in ("celkemDojizdejicich", "celkemVyjizdejich"):
        value = payload.get(field)
        if type(value) is not int or value < 0:
            raise ValueError(f"Invalid Mobilita endpoint total {field} for {code}")
        totals.append(value)
    net = payload.get("celkovyRozdil")
    if type(net) is not int or net != totals[0] - totals[1]:
        raise ValueError(f"Mobilita net accounting fails for {code}")
    proud = payload.get("proudList")
    if not isinstance(proud, list):
        raise ValueError("Mobilita proudList is not a JSON list")
    pairs = {}
    for item in proud:
        if not isinstance(item, dict):
            raise ValueError(f"Mobilita pair is not a JSON object for {code}")
        peer = item.get("kodUzemi")
        if not isinstance(peer, str) or not valid_code(peer) or peer == code or peer in pairs:
            raise ValueError(f"Invalid or duplicate Mobilita endpoint {code}/{peer}")
        values = {}
        for direction, field in DIRECTION_FIELDS.items():
            if field not in item:
                raise ValueError(f"Mobilita pair {code}/{peer} is missing {field}")
            value = item[field]
            if value is None:
                values[direction] = None
            elif type(value) is not int or value < 0:
                raise ValueError(f"Invalid Mobilita pair counts for {code}/{peer}")
            else:
                values[direction] = value
        if "rozdil" not in item or type(item["rozdil"]) is not int:
            raise ValueError(f"Invalid Mobilita pair difference for {code}/{peer}")
        if (
            values["in"] is not None
            and values["out"] is not None
            and item["rozdil"] != values["in"] - values["out"]
        ):
            raise ValueError(f"Mobilita pair accounting fails for {code}/{peer}")
        pairs[peer] = values
    return totals, pairs


def _suppressed_flow_row(year, origin_code, origin_name, destination_code, destination_name,
                         source_id, source_url):
    return {
        "year": year,
        "origin_code": origin_code,
        "origin_name": origin_name,
        "destination_code": destination_code,
        "destination_name": destination_name,
        "moves": "",
        "status": "suppressed",
        "source_id": source_id,
        "source_url": source_url,
    }


def build_domestic_migration(
    paths,
    manifest,
    missing,
    *,
    code,
    first,
    last,
    available_years,
    timeinfo_name,
):
    """Build verified flow rows, per-year/direction coverage and validation summary."""

    requested = list(range(first, last + 1))
    available = sorted(set(available_years))
    flow_rows = []
    coverage_rows = []
    issues = []
    registry = {}
    if "mos_territories" in paths:
        registry = _registry_by_year(paths["mos_territories"], available)
    timeinfo_error = missing.get(timeinfo_name)
    if timeinfo_error and not available:
        issues.append(
            {
                "check": "domestic_migration_timeinfo_unavailable",
                "reason": timeinfo_error,
            }
        )
    uncovered = [year for year in requested if year not in available]
    if uncovered:
        issues.append({"check": "domestic_migration_years_not_covered", "years": uncovered})
    covered_years = []
    partial_years = []
    rejected_years = []
    suppressed_years = []
    unavailable_years = []
    any_accepted_direction = False
    for year in requested:
        source_id = f"mobility_{code}_{year}"
        source_url_default = mobility_year_source(code, year)["url"]
        if year not in available:
            reason = "timeinfo_unavailable" if timeinfo_error else "year_not_in_source_coverage"
            unavailable_years.append(year)
            timeinfo_entry = manifest.get(timeinfo_name, {})
            timeinfo_id = timeinfo_name if timeinfo_entry else ""
            timeinfo_url = timeinfo_entry.get("url", "")
            coverage_rows.extend(
                _empty_coverage(year, direction, "unavailable", timeinfo_id,
                                timeinfo_url, reason)
                for direction in DIRECTIONS
            )
            continue
        if source_id not in paths:
            reason = "source_unavailable"
            if source_id in missing:
                issues.append(
                    {
                        "check": "domestic_migration_source_unavailable",
                        "year": year,
                        "reason": missing[source_id],
                    }
                )
            else:
                issues.append(
                    {
                        "check": "domestic_migration_source_unavailable",
                        "year": year,
                        "reason": "source payload not acquired",
                    }
                )
            unavailable_years.append(year)
            coverage_rows.extend(
                _empty_coverage(year, direction, "unavailable", source_id,
                                manifest.get(source_id, {}).get("url", source_url_default),
                                reason)
                for direction in DIRECTIONS
            )
            continue
        entry = manifest.get(source_id, {})
        source_url = entry.get("url", source_url_default)
        if not _coordinated_url(source_url, code, year):
            rejected_years.append(year)
            issues.append(
                {
                    "check": "domestic_migration_rejected",
                    "year": year,
                    "reason": "source request contract does not name the requested code and year",
                }
            )
            coverage_rows.extend(
                _empty_coverage(year, direction, "rejected", source_id, source_url,
                                "source_request_contract_mismatch")
                for direction in DIRECTIONS
            )
            continue
        try:
            payload = json.loads(paths[source_id].read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError) as error:
            rejected_years.append(year)
            issues.append(
                {"check": "domestic_migration_rejected", "year": year, "reason": str(error)}
            )
            coverage_rows.extend(
                _empty_coverage(year, direction, "rejected", source_id, source_url,
                                "invalid_json")
                for direction in DIRECTIONS
            )
            continue
        try:
            totals, pairs = _parse_payload(payload, code)
        except ValueError as error:
            rejected_years.append(year)
            issues.append(
                {"check": "domestic_migration_rejected", "year": year, "reason": str(error)}
            )
            coverage_rows.extend(
                _empty_coverage(year, direction, "rejected", source_id, source_url,
                                str(error))
                for direction in DIRECTIONS
            )
            continue
        names = registry.get(year)
        if not names or code not in names:
            rejected_years.append(year)
            issues.append(
                {
                    "check": "domestic_migration_rejected",
                    "year": year,
                    "reason": "selected municipality missing from official territory register",
                }
            )
            coverage_rows.extend(
                _empty_coverage(year, direction, "rejected", source_id, source_url,
                                "official_registry_missing_selected")
                for direction in DIRECTIONS
            )
            continue
        invalid_peers = sorted(
            peer for peer in pairs if not valid_code(peer) or peer not in names
        )
        if invalid_peers:
            rejected_years.append(year)
            issues.append(
                {
                    "check": "domestic_migration_rejected",
                    "year": year,
                    "reason": "peer code(s) not in official territory register: "
                    + ", ".join(invalid_peers[:10]),
                }
            )
            coverage_rows.extend(
                _empty_coverage(year, direction, "rejected", source_id, source_url,
                                "official_registry_peer_code")
                for direction in DIRECTIONS
            )
            continue
        has_suppression = any(
            value is None for pair in pairs.values() for value in pair.values()
        )
        if not has_suppression:
            try:
                read_mobility(paths[source_id], code)
            except (ValueError, KeyError, TypeError) as error:
                rejected_years.append(year)
                issues.append(
                    {"check": "domestic_migration_rejected", "year": year, "reason": str(error)}
                )
                coverage_rows.extend(
                    _empty_coverage(year, direction, "rejected", source_id, source_url,
                                    str(error))
                    for direction in DIRECTIONS
                )
                continue
        acceptance = {}
        for position, direction in enumerate(DIRECTIONS):
            values = [pair[direction] for pair in pairs.values()]
            published = [value for value in values if value is not None]
            if any(value is None for value in values):
                if sum(published) > totals[position]:
                    acceptance[direction] = (
                        "rejected",
                        "direction_published_sum_exceeds_total",
                    )
                elif published:
                    acceptance[direction] = (
                        "partial",
                        "direction_sum_incomplete_due_to_suppressed_values",
                    )
                else:
                    acceptance[direction] = (
                        "suppressed",
                        "suppressed_values_in_source_response",
                    )
            elif sum(values) != totals[position]:
                acceptance[direction] = ("rejected", "direction_total_mismatch")
            else:
                acceptance[direction] = ("accepted", "")
        year_rejected = [d for d, (status, _) in acceptance.items() if status == "rejected"]
        year_suppressed = [
            d for d, (status, _) in acceptance.items() if status in ("suppressed", "partial")
        ]
        year_published = [
            d for d, (status, _) in acceptance.items() if status in ("accepted", "partial")
        ]
        if year_rejected:
            rejected_years.append(year)
            issues.append(
                {
                    "check": "domestic_migration_rejected",
                    "year": year,
                    "reason": "direction total disagrees with published total: "
                    + ", ".join(sorted(year_rejected)),
                }
            )
        if year_suppressed:
            suppressed_years.append(year)
            issues.append(
                {
                    "check": "domestic_migration_suppressed",
                    "year": year,
                    "reason": "suppressed (null) pair counts in direction(s): "
                    + ", ".join(sorted(year_suppressed)),
                }
            )
        if year_published:
            any_accepted_direction = True
        if len(year_published) == len(DIRECTIONS) and all(
            status == "accepted" for status, _ in acceptance.values()
        ):
            covered_years.append(year)
        elif year_published:
            partial_years.append(year)
        selected_name = names[code]
        for peer in sorted(pairs):
            peer_name = names[peer]
            for direction in DIRECTIONS:
                if acceptance[direction][0] not in ("accepted", "partial"):
                    continue
                value = pairs[peer][direction]
                if value is None:
                    continue
                if direction == "in":
                    flow_rows.append(
                        _flow_row(year, peer, peer_name, code, selected_name, value,
                                  source_id, source_url)
                    )
                else:
                    flow_rows.append(
                        _flow_row(year, code, selected_name, peer, peer_name, value,
                                  source_id, source_url)
                    )
        for peer in sorted(pairs):
            peer_name = names[peer]
            for direction in DIRECTIONS:
                if acceptance[direction][0] not in ("suppressed", "partial") \
                        or pairs[peer][direction] is not None:
                    continue
                if direction == "in":
                    flow_rows.append(
                        _suppressed_flow_row(year, peer, peer_name, code, selected_name,
                                             source_id, source_url)
                    )
                else:
                    flow_rows.append(
                        _suppressed_flow_row(year, code, selected_name, peer, peer_name,
                                             source_id, source_url)
                    )
        for position, direction in enumerate(DIRECTIONS):
            status, reason = acceptance[direction]
            values = [pair[direction] for pair in pairs.values()]
            if status == "accepted":
                positive = sum(1 for value in values if value > 0)
                zeros = sum(1 for value in values if value == 0)
                coverage_rows.append(
                    {
                        "year": year,
                        "direction": direction,
                        "status": "observed" if positive else "observed_zero",
                        "observed_moves": sum(values),
                        "pairs_reported": len(values),
                        "pairs_with_moves": positive,
                        "zero_pairs": zeros,
                        "suppressed_pairs": 0,
                        "source_id": source_id,
                        "source_url": source_url,
                        "reason": "",
                    }
                )
            elif status == "partial":
                published = [value for value in values if value is not None]
                coverage_rows.append(
                    {
                        "year": year,
                        "direction": direction,
                        "status": "partial",
                        "observed_moves": sum(published),
                        "pairs_reported": len(values),
                        "pairs_with_moves": sum(1 for value in published if value > 0),
                        "zero_pairs": sum(1 for value in published if value == 0),
                        "suppressed_pairs": sum(1 for value in values if value is None),
                        "source_id": source_id,
                        "source_url": source_url,
                        "reason": reason,
                    }
                )
            elif status == "suppressed":
                coverage_rows.append(
                    {
                        "year": year,
                        "direction": direction,
                        "status": "suppressed",
                        "observed_moves": "",
                        "pairs_reported": len(values),
                        "pairs_with_moves": "",
                        "zero_pairs": "",
                        "suppressed_pairs": sum(1 for value in values if value is None),
                        "source_id": source_id,
                        "source_url": source_url,
                        "reason": reason,
                    }
                )
            else:
                coverage_rows.append(
                    _empty_coverage(year, direction, "rejected", source_id, source_url, reason)
                )
    flow_rows.sort(
        key=lambda row: (row["year"], row["origin_code"], row["destination_code"])
    )
    coverage_rows.sort(key=lambda row: (row["year"], DIRECTIONS.index(row["direction"])))
    direction_years = {
        direction: sorted(
            {
                row["year"]
                for row in coverage_rows
                if row["direction"] == direction
                and row["status"] in VERIFIED_COVERAGE_STATUSES
            }
        )
        for direction in DIRECTIONS
    }
    if timeinfo_error and not available:
        overall = "unavailable"
    elif covered_years and len(covered_years) == len(requested) and not rejected_years \
            and not suppressed_years and not unavailable_years:
        overall = "observed"
    elif any_accepted_direction:
        overall = "partial"
    else:
        overall = "unavailable"
    summary = {
        "status": overall,
        "requested_years": requested,
        "available_years": available,
        "covered_years": sorted(covered_years),
        "partial_years": sorted(partial_years),
        "unavailable_years": sorted(unavailable_years),
        "rejected_years": sorted(rejected_years),
        "suppressed_years": sorted(suppressed_years),
        "direction_meanings": DIRECTION_MEANINGS,
        "direction_covered_years": direction_years,
        "missing_row_semantics": MISSING_ROW_SEMANTICS,
        "unit": "registered internal migration events between Czech municipalities; "
        "one person can be counted more than once",
        "files": ["domestic_migration.csv", "domestic_migration_coverage.csv"],
    }
    return flow_rows, coverage_rows, summary, issues
