"""Shared static presentation for verified domestic migration outputs.

Both publication paths render the same verified rows, chart, tables and source links.
Claim records are returned as plain dictionaries so each publisher can bind them to its
own register and provenance schema.
"""

import html
import re
from urllib.parse import urlsplit

from municipal_framework.migration_evidence import coverage_finding_id, flow_finding_id
from municipal_framework.publication_edition import table_html
from municipal_framework.publication_render import cz_number

MIGRATION_FILES = ("domestic_migration.csv", "domestic_migration_coverage.csv")
MIGRATION_SECTION = "Odkud se lidé přistěhovali a kam se odstěhovali?"
VERIFIED_COVERAGE_STATUSES = frozenset({"observed", "observed_zero"})
TABLE_COVERED_STATUSES = frozenset({"observed", "observed_zero", "partial"})
FLOW_STATUSES = frozenset({"observed", "observed_zero", "suppressed", "unavailable", "rejected"})
COVERAGE_STATUSES = frozenset(
    {"observed", "observed_zero", "partial", "unavailable", "rejected", "suppressed"}
)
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
        status = row.get("status", "unavailable")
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
        f"{first} ({label})" if first == last else f"{first}–{last} ({label})"
        for first, last, label in runs
    ]
    if gaps:
        text += " (" + ", ".join(gaps) + ")"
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
        if source_id and url:
            annual.append(f'<a href="{html.escape(url)}">{year}</a>')
        elif source_id:
            annual.append(str(year))
    timeinfo = []
    for source_id in sorted(set(mapping) | verified):
        if not source_id.startswith("mobility_timeinfo_") or source_id not in verified:
            continue
        url = http_url(mapping.get(source_id, ""))
        if url:
            timeinfo.append(f'<a href="{html.escape(url)}">/TimeInfo</a>')
        else:
            timeinfo.append("/TimeInfo")
    text = "ČSÚ – API Mobilita (DojizdkovyProud, matice migrace, ukazatel POCET)"
    text += "; připnuté roční odpovědi: " + (
        ", ".join(annual) if annual else "žádná potvrzená roční odpověď"
    )
    if timeinfo:
        text += "; dostupnost let podle " + ", ".join(dict.fromkeys(timeinfo))
    return text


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
    width = 100.0 * value / maximum if maximum else 0.0
    return (
        '<div class="migration-bar-row">'
        f'<span class="migration-series-label">{html.escape(label)}</span>'
        '<span class="migration-track">'
        f'<span class="migration-bar migration-bar-{kind}" '
        f'style="width:{width:.1f}%"></span></span>'
        f'<span class="migration-value">{cz_number(value)}</span>'
        "</div>"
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
        if status in {"observed", "observed_zero", "partial"}:
            values = {
                field: _nonnegative_int(row.get(field), field)
                for field in COVERAGE_NUMERIC_FIELDS
            }
            coverage_values[key] = values
            if status == "observed":
                if values["observed_moves"] <= 0:
                    raise ValueError(
                        f"Observed coverage row must have positive observed_moves for "
                        f"{direction}/{year}"
                    )
                if values["suppressed_pairs"] != 0:
                    raise ValueError(
                        f"Observed coverage row cannot have suppressed pairs for {direction}/{year}"
                    )
            elif status == "observed_zero":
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
        elif status == "suppressed":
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
            if status == "observed" and moves <= 0:
                raise ValueError(
                    f"Observed domestic migration row must have positive moves {raw_moves!r}"
                )
            if status == "observed_zero" and moves != 0:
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
            if coverage_row.get("status") not in {"observed", "observed_zero", "partial"}:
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
            if status in {"observed", "observed_zero", "partial"}:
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
    shown = items[:8]
    timeinfo_evidence = sorted(
        source for source in verified_sources if source.startswith("mobility_timeinfo_")
    )
    claims = []
    if not shown:
        if not chart_years:
            message = (
                "Pro společné potvrzené roky nejsou v přehledu pokrytí doložené "
                "hodnoty v obou směrech, proto nelze sestavit srovnatelný graf. "
                "Tabulky níže zůstávají dostupné."
            )
        else:
            message = (
                f"Pro období {years_label(chart_years)} nemá žádná obec doložené "
                "hodnoty v obou směrech za všechny zobrazené roky. Částečně doložené "
                "obce zůstávají v tabulkách níže."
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
        note = ""
        if excluded_text:
            note = (
                f'<p class="migration-chart-meta">Mimo společné potvrzené pokrytí: '
                f"{html.escape(excluded_text)}.</p>"
            )
        html_text = (
            '<figure class="static-figure migration-chart" id="migracni-graf">'
            "<figcaption>Příchody a odchody podle obcí</figcaption>"
            '<div class="outlook-plot migration-bar-chart" role="group" '
            'aria-label="Příchody a odchody podle obcí">'
            f'<p class="migration-chart-meta">{html.escape(message)}</p>'
            + note
            + '<p class="migration-chart-source">Zdroj: '
            + migration_source_links(
                coverage_rows,
                sorted(set(chart_years) | set(observed_in) | set(observed_out)),
                sources,
                code,
            )
            + ".</p></div></figure>"
        )
        return html_text, claims
    maximum = max(1, *(max(item["arrivals"], item["departures"]) for item in shown))
    years_text = ",".join(map(str, chart_years))
    chart_claim_status = (
        "reproduced_with_limitations"
        if excluded_text or len(items) > len(shown)
        else "new_independent_calculation"
    )
    rows_html = []
    for item in shown:
        peer = item["peer"]
        name = item["name"]
        rows_html.append(
            f'<li><div class="migration-peer"><strong>{html.escape(name)} '
            f"({html.escape(peer)})</strong></div>"
            + migration_bar_row("Příchody", item["arrivals"], maximum, "arrivals")
            + migration_bar_row("Odchody", item["departures"], maximum, "departures")
            + "</li>"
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
    meta = (
        f"Období: <strong>{html.escape(years_label(chart_years))}</strong>. "
        "Jednotka: počet evidovaných stěhování."
    )
    if excluded_text:
        meta += f" Mimo společné potvrzené pokrytí: {html.escape(excluded_text)}."
    if len(items) > len(shown):
        meta += (
            f" Zobrazeno {len(shown)} z {len(items)} vyhovujících obcí seřazených podle "
            "součtu příchodů a odchodů sestupně."
        )
    legend = (
        '<ul class="migration-legend" aria-label="Legenda grafu">'
        '<li><span class="migration-swatch migration-swatch-arrivals" '
        'aria-hidden="true"></span>'
        f"Příchody do obce {html.escape(town)}</li>"
        '<li><span class="migration-swatch migration-swatch-departures" '
        'aria-hidden="true"></span>'
        f"Odchody z obce {html.escape(town)}</li></ul>"
    )
    html_text = (
        '<figure class="static-figure migration-chart" id="migracni-graf">'
        "<figcaption>Příchody a odchody podle obcí</figcaption>"
        '<div class="outlook-plot migration-bar-chart" role="group" '
        'aria-label="Příchody a odchody podle obcí">'
        f'<p class="migration-chart-meta">{meta}</p>'
        + legend
        + '<ol class="migration-bars">'
        + "".join(rows_html)
        + "</ol>"
        + '<p class="migration-chart-source">Zdroj: '
        + migration_source_links(coverage_rows, chart_years, sources, code)
        + ".</p></div></figure>"
    )
    return html_text, claims


def migration_table(flows, coverage_rows, direction, other_direction, code, town,
                    verified_sources, sources, *, page, section,
                    source_prefix="domestic_migration.csv",
                    flow_href="domestic_migration.csv"):
    _, statuses, coverage_sources = migration_coverage(coverage_rows, direction)
    _, other_statuses, _ = migration_coverage(coverage_rows, other_direction)
    table_years = sorted(
        year for year, status in statuses.items() if status in TABLE_COVERED_STATUSES
    )
    other_table_years = sorted(
        year for year, status in other_statuses.items() if status in TABLE_COVERED_STATUSES
    )
    peers, names, peer_sources = migration_rows(flows, direction, code, table_years)
    reverse_peers, reverse_names, reverse_sources = migration_rows(
        flows, other_direction, code, other_table_years
    )
    reverse_documented = (
        bool(table_years)
        and bool(other_table_years)
        and set(table_years) <= set(other_table_years)
    )
    period_years = sorted(statuses)
    ranked = []
    for peer, by_year in peers.items():
        covered = sorted(year for year in by_year if year in period_years)
        if not covered:
            continue
        total = sum(by_year[year] for year in covered)
        if total <= 0:
            continue
        coverage_text_value = peer_coverage_text(covered, period_years, statuses)
        reverse = None
        if reverse_documented:
            values = reverse_peers.get(peer, {})
            if all(year in values for year in covered):
                reverse = sum(values[year] for year in covered)
        ranked.append(
            (
                total,
                names.get(peer, reverse_names.get(peer, "")),
                peer,
                reverse,
                coverage_text_value,
                covered,
            )
        )
    ranked.sort(key=lambda item: (-item[0], item[1].casefold(), item[2]))
    if direction == "in":
        caption = f"Odkud se lidé přistěhovali do obce {town} (součet za doložené roky)"
        peer_label, reverse_label = "Obec původu", "Opačný směr – odchody"
        movement = "Příchody do obce {town} z obce {name} ({peer})"
        reverse_movement = "Odchody z obce {town} do obce {name} ({peer}), opačný směr"
    else:
        caption = f"Kam se lidé z obce {town} odstěhovali (součet za doložené roky)"
        peer_label, reverse_label = "Obec cíle", "Opačný směr – příchody"
        movement = "Odchody z obce {town} do obce {name} ({peer})"
        reverse_movement = "Příchody do obce {town} z obce {name} ({peer}), opačný směr"
    columns = [
        (peer_label, "text"),
        ("Počet evidovaných stěhování", "num"),
        ("Pokrytí obce", "text"),
    ]
    if reverse_documented:
        columns.append((reverse_label, "num"))
    rows = []
    claims = []
    for total, name, peer, reverse, coverage_text_value, covered in ranked[:10]:
        evidence = sorted(
            {peer_sources.get(peer, {}).get(year, "") for year in covered}
        )
        if not evidence or any(not source or source not in verified_sources for source in evidence):
            raise ValueError(
                f"Domestic migration claim references a source not listed in sources.json: {peer}"
            )
        row = [f"{name} ({peer})", cz_number(total), coverage_text_value]
        origin = peer if direction == "in" else code
        destination = code if direction == "in" else peer
        years_text = ",".join(map(str, covered))
        covered_partial = any(statuses.get(year) == "partial" for year in covered)
        claim_status = (
            "reproduced_with_limitations"
            if covered_partial or len(covered) < len(period_years)
            else "new_independent_calculation"
        )
        if direction == "in":
            finding_ids = [flow_finding_id(year, peer, code) for year in covered]
        else:
            finding_ids = [flow_finding_id(year, code, peer) for year in covered]
        claims.append(
            migration_claim(
                page,
                section,
                movement.format(town=town, name=name, peer=peer) + " za doložené roky",
                total,
                finding_ids,
                evidence,
                f"{source_prefix}:year=[{years_text}],"
                f"origin_code={origin},destination_code={destination}; "
                f"{sources_reference(source_prefix)}",
                f"Pokrytí obce: {coverage_text_value}. Chybějící roky jsou neznámé, nikoli nula.",
                claim_status,
            )
        )
        if reverse_documented:
            row.append(cz_number(reverse) if reverse is not None else "—")
            if reverse is not None:
                reverse_evidence = sorted(
                    {reverse_sources.get(peer, {}).get(year, "") for year in covered}
                )
                if not reverse_evidence or any(
                    not source or source not in verified_sources for source in reverse_evidence
                ):
                    raise ValueError(
                        "Reverse domestic migration claim references a source not listed "
                        f"in sources.json: {peer}"
                    )
                if direction == "in":
                    reverse_finding_ids = [
                        flow_finding_id(year, code, peer) for year in covered
                    ]
                else:
                    reverse_finding_ids = [
                        flow_finding_id(year, peer, code) for year in covered
                    ]
                claims.append(
                    migration_claim(
                        page,
                        section,
                        reverse_movement.format(town=town, name=name, peer=peer)
                        + " za doložené roky",
                        reverse,
                        reverse_finding_ids,
                        reverse_evidence,
                        f"{source_prefix}:year=[{years_text}],"
                        f"origin_code={destination},destination_code={origin}; "
                        f"{sources_reference(source_prefix)}",
                        "Opačný směr je uveden jen za roky s doloženými řádky v obou "
                        f"směrech. Pokrytí obce: {coverage_text_value}.",
                        claim_status,
                    )
                )
        rows.append(row)
    if not rows:
        empty = ["Žádné kladné doložené toky", "—", "—"]
        if reverse_documented:
            empty.append("—")
        rows.append(empty)
    displayed_years = table_years or period_years
    meta = (
        f"Období zobrazených čísel: "
        f"{html.escape(years_label(displayed_years))}. "
        f"Pokrytí: {html.escape(coverage_text(table_years, statuses))}. "
        f"Zdroj: {migration_source_links(coverage_rows, table_years, sources, code)}."
    )
    table_sources = [coverage_sources.get(year, "") for year in table_years]
    if any(not source or source not in verified_sources for source in table_sources):
        raise ValueError(
            "Domestic migration coverage claim references a source not listed in sources.json"
        )
    timeinfo_evidence = sorted(
        source for source in verified_sources if source.startswith("mobility_timeinfo_")
    )
    period_sources = [
        coverage_sources.get(year, "")
        for year in period_years
        if coverage_sources.get(year) in verified_sources
    ]
    coverage_evidence = sorted(set(period_sources) | set(timeinfo_evidence))
    coverage_claim = migration_claim(
        page,
        section,
        f"Pokrytí tabulky: {caption}",
        len(table_years),
        coverage_finding_ids(statuses, direction, period_years),
        coverage_evidence,
        coverage_source_reference(source_prefix),
        f"Období {years_label(period_years)}; {coverage_text(table_years, statuses)}.",
        "new_independent_calculation"
        if set(table_years) == set(period_years)
        and all(status in VERIFIED_COVERAGE_STATUSES for status in statuses.values())
        else "reproduced_with_limitations",
        unit="doložených let",
        kind="migration_coverage",
    )
    claims.append(coverage_claim)
    extra = (
        '<p data-text-key="migration-flow-subtotal-note">'
        "Zobrazen je doložený mezisoučet za roky, které zdroj pro danou obec uvádí. "
        "Chybějící roky zůstávají neznámé a nejsou považovány za nulu; pokrytí každé obce "
        "je uvedeno přímo v tabulce. Pomlčka v opačném směru znamená, že zdroj pro daný "
        "směr nebo rok řádek neuvedl.</p>"
    )
    if len(ranked) > 10:
        extra += (
            f"<p>Zobrazeno prvních 10 z {len(ranked)} obcí podle doloženého mezisoučtu; "
            f"úplný seznam v rozsahu publikace je v souboru "
            f'<a href="{html.escape(flow_href)}">{html.escape(flow_href)}</a>.</p>'
        )
    coverage_values = {row[2] for row in rows}
    if len(rows) > 1 and len(coverage_values) == 1:
        # The same coverage for every listed municipality is stated once, not per row.
        shared = next(iter(coverage_values))
        caption = f"{caption}; pokrytí všech uvedených obcí: {shared}"
        columns = [column for index, column in enumerate(columns) if index != 2]
        rows = [[cell for index, cell in enumerate(row) if index != 2] for row in rows]
        extra = extra.replace(
            "pokrytí každé obce je uvedeno přímo v tabulce",
            "pokrytí je pro všechny uvedené obce stejné a je uvedeno v popisku tabulky",
        )
    return (
        f'<p class="migration-meta">{meta}</p>'
        + table_html(caption, columns, rows)
        + extra,
        claims,
    )


def migration_section(flows, coverage_rows, code, town, verified_sources, sources, *,
                      page, section, flow_href, coverage_href,
                      method_href="zdroje-metodika-a-omezeni.html",
                      source_prefix="domestic_migration.csv",
                      flow_link_label="Úplné CSV se všemi řádky",
                      coverage_link_label="Přehled pokrytí po roce a směru (CSV)"):
    chart_html, chart_claims = migration_chart(
        flows, coverage_rows, code, town, verified_sources, sources,
        page=page, section=section, source_prefix=source_prefix,
    )
    arrivals, arrival_claims = migration_table(
        flows, coverage_rows, "in", "out", code, town, verified_sources, sources,
        page=page, section=section, source_prefix=source_prefix, flow_href=flow_href,
    )
    departures, departure_claims = migration_table(
        flows, coverage_rows, "out", "in", code, town, verified_sources, sources,
        page=page, section=section, source_prefix=source_prefix, flow_href=flow_href,
    )
    claims = chart_claims + arrival_claims + departure_claims
    html_text = (
        '<section class="domestic-migration" id="stehovani">'
        f"<h2>{html.escape(section)}</h2>"
        "<p>Přehled vnitrostátního stěhování mezi českými obcemi podle ČSÚ. "
        "Jednotkou je počet evidovaných stěhování mezi českými obcemi. "
        "Jedna osoba může být započtena vícekrát.</p>"
        f'<p><a href="{html.escape(flow_href)}">{html.escape(flow_link_label)}</a> · '
        f'<a href="{html.escape(coverage_href)}">{html.escape(coverage_link_label)}</a>'
        "</p>"
        f"{chart_html}"
        f"<h3>Odkud se lidé přistěhovali</h3>{arrivals}"
        f"<h3>Kam se lidé odstěhovali</h3>{departures}"
        f'<p>Zdrojová data a podmínky užití jsou uvedeny v oddílu '
        f'<a href="{html.escape(method_href)}">Zdroje a metodika</a>.</p>'
        "</section>"
    )
    validate_claim_sources(claims, verified_sources)
    return html_text, claims
