"""Shared static presentation for verified domestic migration outputs.

Both publication paths render the same verified rows, chart, tables and source links.
Claim records are returned as plain dictionaries so each publisher can bind them to its
own register and provenance schema.
"""

import re
from functools import partial
from urllib.parse import urlsplit

from markupsafe import Markup

from municipal_framework import chart_components
from municipal_framework.migration_evidence import coverage_finding_id, flow_finding_id
from municipal_framework.page_templates import part
from municipal_framework.publication_edition import table_html
from municipal_framework.publication_render import cz_number
from municipal_framework.status_rules import Value

MIGRATION_FILES = ("domestic_migration.csv", "domestic_migration_coverage.csv")
MIGRATION_SECTION = "Odkud se lidé stěhují a kam odcházejí?"
# Municipalities in the chart and in the table, by arrivals and departures together.
CHART_ROWS = 8
TABLE_ROWS = 15
ALL_YEARS = "všechny"
VERIFIED_COVERAGE_STATUSES = frozenset({Value.OBSERVED, Value.OBSERVED_ZERO})
TABLE_COVERED_STATUSES = VERIFIED_COVERAGE_STATUSES | {Value.PARTIAL}
WITHOUT_VALUE = {Value.SUPPRESSED, Value.UNAVAILABLE, Value.REJECTED}
FLOW_STATUSES = VERIFIED_COVERAGE_STATUSES | WITHOUT_VALUE
COVERAGE_STATUSES = TABLE_COVERED_STATUSES | WITHOUT_VALUE
COVERAGE_NUMERIC_FIELDS = (
    "observed_moves",
    "pairs_reported",
    "pairs_with_moves",
    "zero_pairs",
    "suppressed_pairs",
)
DIRECTIONS = frozenset({"in", "out"})
COVERAGE_STATUS_LABELS = {
    "observed": "doloženo",
    "observed_zero": "doložena nula",
    "partial": "neúplné",
    "unavailable": "nedostupné",
    "rejected": "odmítnuté",
    "suppressed": "potlačené",
}
MIGRATION_UNIT = "počet evidovaných stěhování"

_migration = partial(part, source="migration.html")


def _parse_year(value):
    try:
        year = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError(f"Invalid domestic migration year {value!r}") from None
    if not 1900 <= year <= 2200:
        raise ValueError(f"Invalid domestic migration year {value!r}")
    return year


def _nonnegative_int(value, label):
    text = "" if value is None else str(value).strip()
    if not re.fullmatch(r"[0-9]+", text):
        raise ValueError(f"Invalid domestic migration {label} {value!r}")
    return int(text)


def years_label(years):
    if not years:
        return "žádné"
    years = sorted(set(years))
    parts, start, previous = [], years[0], years[0]
    for year in years[1:]:
        if year == previous + 1:
            previous = year
            continue
        parts.append(str(start) if start == previous else f"{start}–{previous}")
        start = previous = year
    parts.append(str(start) if start == previous else f"{start}–{previous}")
    return ", ".join(parts)


def migration_rows(rows, direction, code, allowed_years):
    peer_years = {}
    names = {}
    sources = {}
    for row in rows:
        if row.get("status") not in VERIFIED_COVERAGE_STATUSES:
            continue
        raw_moves = row.get("moves", "")
        try:
            moves = int(str(raw_moves).strip())
        except (TypeError, ValueError):
            raise ValueError(f"Invalid domestic migration moves {raw_moves!r}") from None
        year = _parse_year(row.get("year"))
        if moves < 0:
            raise ValueError(f"Invalid domestic migration moves {raw_moves!r}")
        if allowed_years is not None and year not in allowed_years:
            continue
        if direction == "in":
            origin, destination = row.get("origin_code"), row.get("destination_code")
            if destination != code or origin == code:
                continue
            peer, name = origin, row.get("origin_name", "")
        else:
            origin, destination = row.get("origin_code"), row.get("destination_code")
            if origin != code or destination == code:
                continue
            peer, name = destination, row.get("destination_name", "")
        if not peer:
            continue
        by_year = peer_years.setdefault(peer, {})
        if year in by_year:
            raise ValueError(f"Duplicate domestic migration row for {peer}/{year}")
        by_year[year] = moves
        sources.setdefault(peer, {})[year] = row.get("source_id", "")
        names[peer] = name or names.get(peer, "")
    return peer_years, names, sources


def years_phrase(years):
    """Years after a preposition: ``rok 2024`` or ``roky 2021–2025``."""
    return f"{'rok' if len(years) == 1 else 'roky'} {years_label(years)}"


def migration_coverage(coverage_rows, direction):
    rows = [row for row in coverage_rows if row.get("direction") == direction]
    observed = set()
    statuses = {}
    sources = {}
    for row in rows:
        raw_year = row.get("year")
        if raw_year in (None, ""):
            continue
        year = _parse_year(raw_year)
        if year in statuses:
            raise ValueError(
                f"Duplicate domestic migration coverage row for {direction}/{year}"
            )
        status = row.get("status", Value.UNAVAILABLE)
        statuses[year] = status
        sources[year] = row.get("source_id", "")
        if status in VERIFIED_COVERAGE_STATUSES:
            observed.add(year)
    return sorted(observed), statuses, sources


def coverage_text(years, statuses):
    if not years and not statuses:
        return "období ani pokrytí nejsou v podkladech uvedeny"
    period = years_label(sorted(statuses) or years)
    covered = [year for year in sorted(statuses) if statuses[year] in VERIFIED_COVERAGE_STATUSES]
    total = len(statuses or years)
    text = (
        f"období {period}; pokryto {len(covered)} z {total} let"
        if total
        else f"období {period}; pokrytí neuvedeno"
    )
    runs = []
    for year in sorted(statuses):
        if statuses[year] in VERIFIED_COVERAGE_STATUSES:
            continue
        label = COVERAGE_STATUS_LABELS.get(statuses[year], statuses[year])
        if runs and runs[-1][2] == label and runs[-1][1] + 1 == year:
            runs[-1][1] = year
        else:
            runs.append([year, year, label])
    gaps = [
        f"{first} {label}" if first == last else f"{first}–{last} {label}"
        for first, last, label in runs
    ]
    if gaps:
        text += "; " + ", ".join(gaps)
    return text


def peer_coverage_text(covered_years, period_years, statuses):
    if not period_years:
        return "pokrytí obce neuvedeno"
    covered = sorted(set(covered_years))
    missing = [year for year in period_years if year not in covered]
    text = f"doloženo {len(covered)} z {len(period_years)} let"
    if covered:
        detail = years_label(covered)
        partial_covered = [
            year for year in covered if statuses.get(year) == "partial"
        ]
        if partial_covered:
            detail += f"; neúplné pokrytí směru ({years_label(partial_covered)})"
        text += f" ({detail})"
    if missing:
        # Consecutive years with the same label read as one range: "2011–2020 nedostupné".
        runs = []
        for year in missing:
            status = statuses.get(year)
            label = (
                COVERAGE_STATUS_LABELS.get(status, "neznámý")
                if status not in VERIFIED_COVERAGE_STATUSES
                else "neznámý"
            )
            if runs and runs[-1][2] == label and runs[-1][1] + 1 == year:
                runs[-1][1] = year
            else:
                runs.append([year, year, label])
        text += "; " + ", ".join(
            f"{first} {label}" if first == last else f"{first}–{last} {label}"
            for first, last, label in runs
        )
    return text


def http_url(url):
    if not url:
        return None
    parsed = urlsplit(url)
    if parsed.scheme in {"https", "http"} and parsed.netloc:
        return url
    return None


def migration_source_links(coverage_rows, years, sources, code):
    """Verified yearly answers as ``(year, url)`` and the addresses of year availability."""
    mapping = {}
    for row in coverage_rows:
        source_id = row.get("source_id", "")
        row_url = http_url(row.get("source_url", ""))
        if source_id and row_url:
            mapping.setdefault(source_id, row_url)
    for name, info in (sources.get("verified_objects") or {}).items():
        source_url = http_url(info.get("url", ""))
        if source_url:
            mapping.setdefault(name, source_url)
    verified = set(sources.get("verified_objects") or {})
    annual = []
    for year in sorted(set(years)):
        source_id = None
        for row in coverage_rows:
            try:
                row_year = int(row.get("year", ""))
            except (TypeError, ValueError):
                continue
            if (
                row_year == year
                and row.get("status") in VERIFIED_COVERAGE_STATUSES
                and row.get("source_id") in verified
            ):
                source_id = row["source_id"]
                break
        if source_id is None:
            candidate = f"mobility_{code}_{year}"
            if candidate in verified:
                source_id = candidate
        url = http_url(mapping.get(source_id, "")) if source_id else None
        if source_id:
            annual.append((year, url))
    timeinfo = []
    for source_id in sorted(set(mapping) | verified):
        if not source_id.startswith("mobility_timeinfo_") or source_id not in verified:
            continue
        timeinfo.append(http_url(mapping.get(source_id, "")))
    return {"annual": annual, "timeinfo": list(dict.fromkeys(timeinfo))}


def chart_excluded_years(statuses_in, statuses_out, period_years, chart_years):
    missing = [year for year in period_years if year not in chart_years]
    parts = []
    for year in missing:
        label = "neznámý"
        for status in (statuses_in.get(year), statuses_out.get(year)):
            if status not in VERIFIED_COVERAGE_STATUSES:
                label = COVERAGE_STATUS_LABELS.get(status, status or "neznámý")
                break
        parts.append(f"{year} {label}")
    return ", ".join(parts)


def migration_bar_row(label, value, maximum, kind):
    return chart_components.bar_line(
        [(0, value, kind)], cz_number(value), (0.0, float(maximum) or 1.0), label
    )


def sources_reference(source_prefix):
    marker = "domestic_migration.csv"
    if source_prefix.endswith(marker):
        return source_prefix[: -len(marker)] + "sources.json"
    return "sources.json"


def coverage_source_reference(source_prefix):
    marker = "domestic_migration.csv"
    if source_prefix.endswith(marker):
        prefix = source_prefix[: -len(marker)]
        return (
            prefix
            + "domestic_migration_coverage.csv; "
            + sources_reference(source_prefix)
        )
    return f"{source_prefix}; {sources_reference(source_prefix)}"


def migration_claim(page, section, label, value, finding_ids, source_ids,
                    source_reference, note, status, unit=MIGRATION_UNIT,
                    kind="migration_aggregate"):
    return {
        "page": page,
        "section": section,
        "kind": kind,
        "label": label,
        "value": value,
        "unit": unit,
        "status": status,
        "finding_ids": list(finding_ids),
        "source_ids": sorted(set(source_ids)),
        "source_reference": source_reference,
        "note": note,
    }


def coverage_finding_ids(statuses, direction, years=None):
    relevant = sorted(statuses) if years is None else sorted(set(years))
    return [
        coverage_finding_id(year, direction)
        for year in relevant
        if statuses.get(year) in TABLE_COVERED_STATUSES
    ]


def validate_claim_sources(claims, verified_sources):
    for claim in claims:
        source_ids = claim.get("source_ids") or []
        if isinstance(source_ids, str):
            source_ids = source_ids.split(";")
        for source_id in source_ids:
            if source_id and source_id not in verified_sources:
                raise ValueError(
                    "Claim register references a source not listed in sources.json: "
                    f"{source_id}"
                )


def validate_migration_inputs(flows, coverage_rows, verified_sources, code=None):
    coverage_values = {}
    coverage_by_key = {}
    seen_coverage = set()
    for row in coverage_rows:
        if row.get("year") in (None, ""):
            raise ValueError("Domestic migration coverage row lacks year")
        year = _parse_year(row.get("year"))
        direction = row.get("direction")
        if direction not in DIRECTIONS:
            raise ValueError(f"Invalid domestic migration coverage direction {direction!r}")
        key = (direction, year)
        if key in seen_coverage:
            raise ValueError(
                f"Duplicate domestic migration coverage row for {direction}/{year}"
            )
        seen_coverage.add(key)
        status = row.get("status")
        if status not in COVERAGE_STATUSES:
            raise ValueError(f"Invalid domestic migration coverage status {status!r}")
        coverage_by_key[key] = row
        if status in {Value.OBSERVED, Value.OBSERVED_ZERO, Value.PARTIAL}:
            values = {
                field: _nonnegative_int(row.get(field), field)
                for field in COVERAGE_NUMERIC_FIELDS
            }
            coverage_values[key] = values
            if status == Value.OBSERVED:
                if values["observed_moves"] <= 0:
                    raise ValueError(
                        f"Observed coverage row must have positive observed_moves for "
                        f"{direction}/{year}"
                    )
                if values["suppressed_pairs"] != 0:
                    raise ValueError(
                        f"Observed coverage row cannot have suppressed pairs for {direction}/{year}"
                    )
            elif status == Value.OBSERVED_ZERO:
                if values["observed_moves"] != 0 or values["pairs_with_moves"] != 0:
                    raise ValueError(
                        f"Observed zero coverage row must have zero moves for {direction}/{year}"
                    )
                if values["suppressed_pairs"] != 0:
                    raise ValueError(
                        f"Observed zero coverage row cannot have suppressed pairs for "
                        f"{direction}/{year}"
                    )
            elif values["suppressed_pairs"] <= 0:
                raise ValueError(
                    f"Partial coverage row must record suppressed pairs for {direction}/{year}"
                )
        elif status == Value.SUPPRESSED:
            suppressed_pairs = _nonnegative_int(row.get("suppressed_pairs"), "suppressed_pairs")
            pairs_reported = _nonnegative_int(row.get("pairs_reported"), "pairs_reported")
            if suppressed_pairs <= 0:
                raise ValueError(
                    f"Suppressed coverage row must record suppressed pairs for {direction}/{year}"
                )
            if pairs_reported < suppressed_pairs:
                raise ValueError(
                    f"Suppressed coverage row has fewer reported pairs than suppressed pairs "
                    f"for {direction}/{year}"
                )
            for field in ("observed_moves", "pairs_with_moves", "zero_pairs"):
                raw = row.get(field, "")
                if str(raw if raw is not None else "").strip() != "":
                    raise ValueError(
                        f"Coverage row with status {status!r} must have blank {field} for "
                        f"{direction}/{year}"
                    )
        else:
            for field in COVERAGE_NUMERIC_FIELDS:
                raw = row.get(field, "")
                if str(raw if raw is not None else "").strip() != "":
                    raise ValueError(
                        f"Coverage row with status {status!r} must have blank {field} for "
                        f"{direction}/{year}"
                    )
        if status in VERIFIED_COVERAGE_STATUSES:
            source_id = row.get("source_id", "")
            if not source_id or source_id not in verified_sources:
                raise ValueError(
                    "Domestic migration coverage row references a source not listed in "
                    f"sources.json: {source_id or '(empty)'}"
                )
    flow_stats = {}
    for row in flows:
        if row.get("year") in (None, ""):
            raise ValueError("Domestic migration flow row lacks year")
        year = _parse_year(row.get("year"))
        status = row.get("status")
        if status not in FLOW_STATUSES:
            raise ValueError(f"Invalid domestic migration flow status {status!r}")
        raw_moves = row.get("moves", "")
        if status in VERIFIED_COVERAGE_STATUSES:
            moves = _nonnegative_int(raw_moves, "moves")
            if status == Value.OBSERVED and moves <= 0:
                raise ValueError(
                    f"Observed domestic migration row must have positive moves {raw_moves!r}"
                )
            if status == Value.OBSERVED_ZERO and moves != 0:
                raise ValueError(
                    f"Observed zero domestic migration row has non-zero moves {raw_moves!r}"
                )
        elif str(raw_moves if raw_moves is not None else "").strip() != "":
            raise ValueError(
                f"Domestic migration row with status {status!r} must have blank moves"
            )
        source_id = row.get("source_id", "")
        if not source_id or source_id not in verified_sources:
            raise ValueError(
                "Domestic migration flow row references a source not listed in sources.json: "
                f"{source_id or '(empty)'}"
            )
        if code is not None and status in VERIFIED_COVERAGE_STATUSES:
            origin = row.get("origin_code")
            destination = row.get("destination_code")
            if destination == code and origin != code:
                direction = "in"
            elif origin == code and destination != code:
                direction = "out"
            else:
                raise ValueError(
                    "Domestic migration flow row does not involve the selected municipality "
                    f"or is a self-loop for {year}"
                )
            key = (direction, year)
            coverage_row = coverage_by_key.get(key)
            if coverage_row is None:
                raise ValueError(
                    f"Domestic migration flow row has no coverage row for {direction}/{year}"
                )
            if coverage_row.get("status") not in TABLE_COVERED_STATUSES:
                raise ValueError(
                    f"Domestic migration flow row is verified but coverage status is "
                    f"{coverage_row.get('status')!r} for {direction}/{year}"
                )
            stats = flow_stats.setdefault(
                key, {"moves": 0, "flows": 0, "positive": 0, "zeros": 0}
            )
            stats["moves"] += moves
            stats["flows"] += 1
            stats["positive" if moves > 0 else "zeros"] += 1
    if code is not None:
        for key, coverage_row in coverage_by_key.items():
            status = coverage_row.get("status")
            stats = flow_stats.get(key, {"moves": 0, "flows": 0, "positive": 0, "zeros": 0})
            direction, year = key
            if status in {Value.OBSERVED, Value.OBSERVED_ZERO, Value.PARTIAL}:
                values = coverage_values[key]
                if stats["moves"] != values["observed_moves"]:
                    raise ValueError(
                        f"Coverage observed_moves disagrees with flow rows for {direction}/{year}"
                    )
                if stats["positive"] != values["pairs_with_moves"]:
                    raise ValueError(
                        f"Coverage pairs_with_moves disagrees with flow rows for "
                        f"{direction}/{year}"
                    )
                if stats["zeros"] != values["zero_pairs"]:
                    raise ValueError(
                        f"Coverage zero_pairs disagrees with flow rows for {direction}/{year}"
                    )
                if stats["flows"] != values["pairs_reported"] - values["suppressed_pairs"]:
                    raise ValueError(
                        f"Coverage pair counts disagree with flow rows for {direction}/{year}"
                    )
            elif stats["flows"]:
                raise ValueError(
                    f"Verified flow rows exist for coverage status {status!r} for "
                    f"{direction}/{year}"
                )


def peer_labels(peers):
    """``{code: name}``; the code is added only to municipalities that share their name."""
    peers = list(peers)
    names = [name for name, _code in peers]
    return {
        code: f"{name} ({code})" if names.count(name) > 1 else name for name, code in peers
    }


def migration_chart(flows, coverage_rows, code, town, verified_sources, sources, *,
                    page, section, source_prefix="domestic_migration.csv"):
    observed_in, statuses_in, coverage_sources_in = migration_coverage(coverage_rows, "in")
    observed_out, statuses_out, coverage_sources_out = migration_coverage(
        coverage_rows, "out"
    )
    period_years = sorted(set(statuses_in) | set(statuses_out))
    chart_years = sorted(set(observed_in) & set(observed_out))
    excluded_text = chart_excluded_years(
        statuses_in, statuses_out, period_years, chart_years
    )
    peers_in, names_in, sources_in = migration_rows(flows, "in", code, observed_in)
    peers_out, names_out, sources_out = migration_rows(flows, "out", code, observed_out)
    items = []
    if chart_years:
        for peer in sorted(set(peers_in) & set(peers_out)):
            if not all(
                year in peers_in[peer] and year in peers_out[peer] for year in chart_years
            ):
                continue
            evidence_arrivals = sorted(
                {sources_in.get(peer, {}).get(year, "") for year in chart_years}
            )
            evidence_departures = sorted(
                {sources_out.get(peer, {}).get(year, "") for year in chart_years}
            )
            for source_id in evidence_arrivals + evidence_departures:
                if not source_id or source_id not in verified_sources:
                    raise ValueError(
                        "Domestic migration chart claim references a source not listed "
                        f"in sources.json: {source_id or '(empty)'}"
                    )
            arrivals = sum(peers_in[peer][year] for year in chart_years)
            departures = sum(peers_out[peer][year] for year in chart_years)
            items.append(
                {
                    "peer": peer,
                    "name": names_in.get(peer) or names_out.get(peer, ""),
                    "arrivals": arrivals,
                    "departures": departures,
                    "evidence_arrivals": evidence_arrivals,
                    "evidence_departures": evidence_departures,
                    "finding_arrivals": [
                        flow_finding_id(year, peer, code) for year in chart_years
                    ],
                    "finding_departures": [
                        flow_finding_id(year, code, peer) for year in chart_years
                    ],
                }
            )
    items.sort(key=lambda item: (-(item["arrivals"] + item["departures"]), item["peer"]))
    shown = items[:CHART_ROWS]
    timeinfo_evidence = sorted(
        source for source in verified_sources if source.startswith("mobility_timeinfo_")
    )
    claims = []
    if not shown:
        if not chart_years:
            message = (
                "Pro společné potvrzené roky nejsou v přehledu pokrytí doložené "
                "hodnoty v obou směrech, proto nelze sestavit srovnatelný graf. "
                "Údaje za jednotlivé obce zůstávají v tabulce."
            )
        else:
            message = (
                f"Pro období {years_label(chart_years)} nemá žádná obec doložené "
                "hodnoty v obou směrech za všechny zobrazené roky. Částečně doložené "
                "obce zůstávají v tabulce."
            )
        availability_evidence = set(timeinfo_evidence)
        for year in sorted(set(observed_in) | set(observed_out)):
            for by_year in (coverage_sources_in, coverage_sources_out):
                source_id = by_year.get(year, "")
                if source_id and source_id in verified_sources:
                    availability_evidence.add(source_id)
        availability_findings = (
            coverage_finding_ids(statuses_in, "in", observed_in)
            + coverage_finding_ids(statuses_out, "out", observed_out)
        )
        unavailable_claim = migration_claim(
            page,
            section,
            "Graf Příchody a odchody podle obcí – dostupnost",
            0,
            availability_findings,
            sorted(availability_evidence),
            coverage_source_reference(source_prefix),
            message
            + (
                f" Mimo společné potvrzené pokrytí: {excluded_text}."
                if excluded_text
                else ""
            ),
            "reproduced_with_limitations",
            unit="zobrazených obcí",
            kind="migration_coverage",
        )
        claims.append(unavailable_claim)
        return _migration("empty_chart", town, message), claims
    maximum = max(1, *(max(item["arrivals"], item["departures"]) for item in shown))
    years_text = ",".join(map(str, chart_years))
    chart_claim_status = _claim_status(excluded_text or len(items) > len(shown))
    rows_html = []
    labels = peer_labels((item["name"], item["peer"]) for item in shown)
    for item in shown:
        peer = item["peer"]
        name = item["name"]
        rows_html.append(
            chart_components.bar_row(
                labels[peer],
                [
                    migration_bar_row("Přišli", item["arrivals"], maximum, "main"),
                    migration_bar_row("Odešli", item["departures"], maximum, "second"),
                ],
            )
        )
        claims.append(
            migration_claim(
                page,
                section,
                f"Graf Příchody a odchody podle obcí: Příchody do obce {town} "
                f"z obce {name} ({peer}) za roky {years_label(chart_years)}",
                item["arrivals"],
                item["finding_arrivals"],
                item["evidence_arrivals"],
                f"{source_prefix}:year=[{years_text}],origin_code={peer},"
                f"destination_code={code}; {sources_reference(source_prefix)}",
                "Graf zahrnuje jen obce s ověřenými hodnotami v obou směrech za všechny "
                f"zobrazené roky. Mimo společné potvrzené pokrytí: "
                f"{excluded_text or 'žádné'}.",
                chart_claim_status,
            )
        )
        claims.append(
            migration_claim(
                page,
                section,
                f"Graf Příchody a odchody podle obcí: Odchody z obce {town} "
                f"do obce {name} ({peer}) za roky {years_label(chart_years)}",
                item["departures"],
                item["finding_departures"],
                item["evidence_departures"],
                f"{source_prefix}:year=[{years_text}],origin_code={code},"
                f"destination_code={peer}; {sources_reference(source_prefix)}",
                "Graf zahrnuje jen obce s ověřenými hodnotami v obou směrech za všechny "
                f"zobrazené roky. Mimo společné potvrzené pokrytí: "
                f"{excluded_text or 'žádné'}.",
                chart_claim_status,
            )
        )
    chart_sources = sorted(
        {coverage_sources_in.get(year, "") for year in chart_years}
        | {coverage_sources_out.get(year, "") for year in chart_years}
        | set(timeinfo_evidence)
    )
    if any(not source or source not in verified_sources for source in chart_sources):
        raise ValueError(
            "Domestic migration chart period claim references a source not listed "
            "in sources.json"
        )
    chart_findings = (
        coverage_finding_ids(statuses_in, "in", chart_years)
        + coverage_finding_ids(statuses_out, "out", chart_years)
    )
    claims.append(
        migration_claim(
            page,
            section,
            "Graf Příchody a odchody podle obcí – společné období",
            len(chart_years),
            chart_findings,
            chart_sources,
            coverage_source_reference(source_prefix),
            f"Období {years_label(chart_years)}; zobrazeno {len(shown)} z {len(items)} "
            f"vyhovujících obcí; mimo společné potvrzené pokrytí: "
            f"{excluded_text or 'žádné'}.",
            chart_claim_status,
            unit="let",
            kind="migration_coverage",
        )
    )
    legend = chart_components.bar_legend(
        (("main", "Přistěhovali se"), ("second", "Odstěhovali se"))
    )
    return _migration(
        "peer_chart",
        town,
        years_phrase(chart_years),
        Markup(legend + chart_components.bar_list(rows_html, len(cz_number(maximum)) + 1)),
    ), claims


def _side(flows, coverage_rows, direction, code):
    """Moves of one direction by municipality and year, within the years with coverage."""
    _, statuses, sources = migration_coverage(coverage_rows, direction)
    years = sorted(year for year, status in statuses.items() if status in TABLE_COVERED_STATUSES)
    peers, names, peer_sources = migration_rows(flows, direction, code, years)
    return {
        "direction": direction, "statuses": statuses, "sources": sources, "years": years,
        "peers": peers, "names": names, "peer_sources": peer_sources,
    }


def _peer_total(side, peer, code):
    """Moves of one municipality in one direction with their evidence; ``None`` if unknown."""
    by_year = side["peers"].get(peer)
    if not by_year:
        return None
    covered = sorted(by_year)
    statuses = side["statuses"]
    partial_years = any(statuses[year] == "partial" for year in covered)
    origin, destination = (peer, code) if side["direction"] == "in" else (code, peer)
    return {
        "value": sum(by_year.values()),
        "covered": covered,
        "coverage": ALL_YEARS if covered == side["years"] and not partial_years
        else peer_coverage_text(covered, side["years"], statuses),
        "limited": len(covered) < len(statuses) or partial_years,
        "findings": [flow_finding_id(year, origin, destination) for year in covered],
        "sources": sorted({side["peer_sources"][peer].get(year, "") for year in covered}),
        "place": (
            f"year=[{','.join(map(str, covered))}],"
            f"origin_code={origin},destination_code={destination}"
        ),
    }


def _peer_rows(sides, code):
    """Municipalities with at least one move, the most important first."""
    rows = []
    for peer in sorted({peer for side in sides for peer in side["peers"]}):
        arrivals, departures = (_peer_total(side, peer, code) for side in sides)
        known = [total for total in (arrivals, departures) if total]
        moves = sum(total["value"] for total in known)
        if not moves:
            continue
        both = len(known) == 2
        # Sums over different years cannot be subtracted.
        comparable = both and arrivals["covered"] == departures["covered"]
        same = both and arrivals["coverage"] == departures["coverage"]
        rows.append({
            "peer": peer,
            "name": next(side["names"][peer] for side in sides if peer in side["names"]),
            "moves": moves,
            "arrivals": arrivals,
            "departures": departures,
            "balance": arrivals["value"] - departures["value"] if comparable else None,
            "coverage": arrivals["coverage"] if same else "; ".join(
                f"{label}: {total['coverage']}"
                for label, total in (("přistěhovalí", arrivals), ("odstěhovalí", departures))
                if total
            ),
        })
    return sorted(rows, key=lambda row: (-row["moves"], row["name"].casefold(), row["peer"]))


def _claim_status(limited):
    return "reproduced_with_limitations" if limited else "new_independent_calculation"


def _table_claims(rows, town, claim, source_prefix):
    """Every displayed total and difference with its evidence."""
    claims = []
    for row in rows:
        peer = f"{row['name']} ({row['peer']})"
        totals = [row["arrivals"], row["departures"]]
        labels = f"Příchody do obce {town} z obce {peer}", f"Odchody z obce {town} do obce {peer}"
        for label, total in zip(labels, totals, strict=True):
            if total is None:
                continue
            claims.append(claim(
                f"{label} za doložené roky", total["value"], total["findings"], total["sources"],
                f"{source_prefix}:{total['place']}; {sources_reference(source_prefix)}",
                f"Pokrytí obce: {total['coverage']}. Chybějící roky jsou neznámé, nikoli nula.",
                _claim_status(total["limited"]),
            ))
        if row["balance"] is not None:
            claims.append(claim(
                f"Rozdíl příchodů a odchodů – {peer}", row["balance"],
                [finding for total in totals for finding in total["findings"]],
                [source for total in totals for source in total["sources"]],
                f"{source_prefix}:peer={row['peer']}; {sources_reference(source_prefix)}",
                f"Příchody minus odchody za stejné roky. Pokrytí obce: {row['coverage']}.",
                _claim_status(any(total["limited"] for total in totals)), kind="migration_balance",
            ))
    return claims


def _coverage_claim(side, claim, verified_sources, source_prefix):
    """How many years of one direction the table is based on."""
    statuses, sources = side["statuses"], side["sources"]
    if any(sources.get(year, "") not in verified_sources for year in side["years"]):
        raise ValueError(
            "Domestic migration coverage claim references a source not listed in sources.json"
        )
    evidence = {source for source in sources.values() if source in verified_sources}
    evidence |= {name for name in verified_sources if name.startswith("mobility_timeinfo_")}
    complete = all(status in VERIFIED_COVERAGE_STATUSES for status in statuses.values())
    label = "přistěhovalí" if side["direction"] == "in" else "odstěhovalí"
    return claim(
        f"Pokrytí tabulky stěhování podle obcí: {label}", len(side["years"]),
        coverage_finding_ids(statuses, side["direction"], sorted(statuses)), sorted(evidence),
        coverage_source_reference(source_prefix),
        f"Období {years_label(sorted(statuses))}; {coverage_text(side['years'], statuses)}.",
        _claim_status(not complete),
        unit="doložených let", kind="migration_coverage",
    )


def migration_table(flows, coverage_rows, code, town, verified_sources, sources, *, page,
                    section, source_prefix="domestic_migration.csv", flow_href):
    """One table with both directions; its years and sources stand below it."""
    claim = partial(migration_claim, page, section)
    sides = [_side(flows, coverage_rows, direction, code) for direction in ("in", "out")]
    ranked = _peer_rows(sides, code)
    rows = ranked[:TABLE_ROWS]
    claims = _table_claims(rows, town, claim, source_prefix)
    for item in claims:
        if not item["source_ids"] or not set(item["source_ids"]) <= set(verified_sources):
            raise ValueError(
                f"Domestic migration claim references a source not listed in sources.json: "
                f"{item['label']}"
            )
    claims += [_coverage_claim(side, claim, verified_sources, source_prefix) for side in sides]
    labels = peer_labels((row["name"], row["peer"]) for row in rows)
    coverages = {row["coverage"] for row in rows}
    columns = [
        ("Obec", "text"), ("Přistěhovali se", "num"), ("Odstěhovali se", "num"),
        ("Rozdíl", "num"),
    ]
    cells = [
        [
            labels[row["peer"]],
            *(cz_number(total["value"]) if total else "—"
              for total in (row["arrivals"], row["departures"])),
            "—" if row["balance"] is None else cz_number(row["balance"], signed=True),
        ]
        for row in rows
    ]
    if len(coverages) > 1:
        columns.append(("Za které roky", "text"))
        cells = [[*line, row["coverage"]] for line, row in zip(cells, rows, strict=True)]
    years = sorted({year for side in sides for year in side["years"]})
    caption = f"Stěhování podle obcí, součet za {years_phrase(years)}"
    return _migration(
        "flow_table",
        Markup(table_html(caption, columns, cells)) if rows else "",
        next(iter(coverages)) if len(coverages) == 1 and ALL_YEARS not in coverages else "",
        [coverage_text(side["years"], side["statuses"]) for side in sides],
        len(rows),
        len(ranked),
        flow_href,
        migration_source_links(coverage_rows, years, sources, code),
    ), claims


def migration_section(flows, coverage_rows, code, town, verified_sources, sources, *,
                      page, section, flow_href, coverage_href, abroad_href="",
                      method_href="zdroje-metodika-a-omezeni.html",
                      source_prefix="domestic_migration.csv",
                      flow_link_label="Všechny obce po letech (CSV)",
                      coverage_link_label="Za které roky data máme (CSV)"):
    chart_html, claims = migration_chart(
        flows, coverage_rows, code, town, verified_sources, sources,
        page=page, section=section, source_prefix=source_prefix,
    )
    table, table_claims = migration_table(
        flows, coverage_rows, code, town, verified_sources, sources,
        page=page, section=section, source_prefix=source_prefix, flow_href=flow_href,
    )
    claims += table_claims
    validate_claim_sources(claims, verified_sources)
    return _migration(
        "section",
        section,
        Markup(chart_html),
        Markup(table),
        [(flow_href, flow_link_label), (coverage_href, coverage_link_label)],
        method_href, abroad_href,
    ), claims
