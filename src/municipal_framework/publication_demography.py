"""Build a local Czech review site from a verified autonomous demography checkpoint."""

import csv
import hashlib
import html
import json
import math
import re
from pathlib import Path
from shutil import copyfile
from statistics import mean
from urllib.parse import urlsplit

from municipal_framework.cz.demography_labels import SCENARIOS_CS
from municipal_framework.profile import sha256
from municipal_framework.publication import copy_publication_assets, read_rows, review_manifest
from municipal_framework.publication_edition import explorer_html, page, table_html
from municipal_framework.publication_edition_interactive import _variant, write
from municipal_framework.publication_render import cz_number, markdown_body

REQUIRED = {"annual.csv", "evidence.json", "validation.json", "sources.json", "report.md",
            "run_identity.json"}
OPTIONAL = {"projection.csv", "projection_groups.csv", "opening_stock.csv",
            "scenario_parameters.json", "backtest.csv", "domestic_migration.csv",
            "domestic_migration_coverage.csv"}
STATES = {"complete", "complete_with_limitations", "complete_with_projection_limitations",
          "history_only_projection_unavailable"}
METHOD = "zdroje-metodika-a-omezeni"
METRICS = {
    "population": ("Počet obyvatel k 31. 12.", "osob", 0),
    "births": ("Narození", "osob", 0),
    "deaths": ("Zemřelí", "osob", 0),
    "immigration": ("Přistěhovalí", "osob", 0),
    "emigration": ("Vystěhovalí", "osob", 0),
    "natural_change": ("Přirozená měna", "osob", 0),
    "net_migration": ("Saldo stěhování", "osob", 0),
    "statistical_residual": ("Statistické reziduum", "osob", 0),
    "age_0_14_pct": ("Věk 0–14", "%", 1),
    "age_15_64_pct": ("Věk 15–64", "%", 1),
    "age_65_plus_pct": ("Věk 65+", "%", 1),
    "average_age": ("Průměrný věk", "let", 2),
    "completed_dwellings": ("Dokončené byty", "bytů", 0),
}


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def verified_run(run):
    checkpoint = load_json(run / "checkpoint.json")
    digest = checkpoint.get("fingerprint", "")
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Invalid demographic checkpoint fingerprint")
    relative = f"results/{digest}"
    if checkpoint.get("state") not in STATES or checkpoint.get("result_directory") != relative:
        raise ValueError("Expected a completed autonomous demographic run")
    directory = run / relative
    if directory.resolve() != run.resolve() / relative:
        raise ValueError("Result directory must not be a symbolic link")
    inventory = checkpoint.get("files", {})
    if not isinstance(inventory, dict) or not REQUIRED <= inventory.keys():
        raise ValueError("Incomplete demographic checkpoint")
    for name, expected in inventory.items():
        if Path(name).name != name or name in {".", ".."}:
            raise ValueError("Invalid checkpoint file name")
        path = directory / name
        if path.is_symlink() or not path.is_file() or sha256(path) != expected:
            raise ValueError(f"Analysis output hash differs: {name}")
    identity = load_json(directory / "run_identity.json")
    actual = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    if actual != digest:
        raise ValueError("Run identity fingerprint differs from checkpoint")
    if (
        load_json(directory / "evidence.json")["municipality"]
        != identity["request"]["municipality"]
    ):
        raise ValueError("Evidence describes a different municipality from the run identity")
    if load_json(directory / "validation.json")["status"] != checkpoint["state"]:
        raise ValueError("Validation status differs from checkpoint")
    return checkpoint, directory


def number(row, field):
    value = row.get(field)
    if value in (None, ""):
        return None
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"Non-finite value in {field}")
    return result


def safe_inline(text, downloads):
    """Render simple emphasis and links; never interpret raw HTML or active URL schemes."""
    pattern = r"\[([^\]\n]+)\]\(([^)\n]+)\)|\*\*([^*\n]+)\*\*|`([^`\n]+)`"
    parts, start = [], 0
    for match in re.finditer(pattern, text):
        parts.append(html.escape(text[start:match.start()]))
        label, target, strong, code = match.groups()
        if target is not None:
            parsed = urlsplit(target)
            if target in downloads or (parsed.scheme in {"https", "http"} and parsed.netloc):
                parts.append(f'<a href="{html.escape(target)}">{html.escape(label)}</a>')
            else:
                parts.append(html.escape(label + " (" + target + ")"))
        elif strong is not None:
            parts.append(f"<strong>{html.escape(strong)}</strong>")
        else:
            parts.append(f"<code>{html.escape(code)}</code>")
        start = match.end()
    parts.append(html.escape(text[start:]))
    return "".join(parts)


def narrative(text, downloads):
    # The shared Markdown parser supports headings, tables, lists and paragraphs.
    # Demote document headings so the generated page keeps one primary heading.
    text = re.sub(r"^(#{1,3}) ", r"#\1 ", text, flags=re.MULTILINE)
    rendered = markdown_body(text, inline_renderer=lambda s: safe_inline(s, downloads))
    return rendered.replace("<table>", '<div class="table-wrap"><table>').replace(
        "</table>", "</table></div>"
    )


def dataset(years, entities, featured, indicators, source):
    return {"years": years, "entities": entities, "featured": featured, "highlight": featured[0],
            "dims": [{"id": "unit", "label": "Jednotka", "options": [["abs", "Hodnota"]]}],
            "groups": {}, "source": source, "indicators": indicators}


def indicator(label, unit, digits, values, years, zero=False):
    return {"label": label, "zero": zero,
            "variants": {"abs": _variant(values, {}, years, unit, digits, groups=False)}}


def explorer(name, data, title, label):
    return explorer_html({"dataset": name, "id": name, "title": title,
                          "intro": "Zvolte ukazatel a období. Tabulky fungují i bez skriptů.",
                          "indicators": list(data["indicators"]), "entity_label": label,
                          "defaults": {"indicator": next(iter(data["indicators"])),
                                       "entities": [data["highlight"]], "dims": {"unit": "abs"}}},
                         {name: data})


def historical(rows, code, town):
    indexed = {int(row["year"]): row for row in rows}
    if not rows or len(indexed) != len(rows) or any(r["municipality_code"] != code for r in rows):
        raise ValueError("Annual rows do not describe a single municipality and unique years")
    years = list(range(min(indexed), max(indexed) + 1))
    indicators = {}
    for key, (label, unit, digits) in METRICS.items():
        series = [number(indexed.get(y, {}), key) for y in years]
        if any(v is not None for v in series):
            indicators[key] = indicator(label, unit, digits, {code: series}, years,
                                        zero=key != "population")
    if "population" not in indicators:
        raise ValueError("No observed population in the verified run")
    tables = []
    for caption, keys in (
        ("Stavy a pohyb obyvatel", list(METRICS)[:8]),
        ("Věkové složení a bytová výstavba", list(METRICS)[8:]),
    ):
        tables.append(table_html(caption, [("Rok", "num"), *[
            (f"{METRICS[k][0]} ({METRICS[k][1]})", "num") for k in keys]],
            [[year, *[cz_number(number(indexed.get(year, {}), k), METRICS[k][2])
                      for k in keys]] for year in years]))
    return dataset(years, {code: town}, [code], indicators, "ČSÚ – roční údaje"), "".join(tables)


def scenarios(rows, code):
    index = {(r["scenario"], int(r["reference_date"][:4])): r for r in rows}
    if len(index) != len(rows) or any(r["municipality_code"] != code for r in rows):
        raise ValueError("Projection rows have duplicate keys or a different municipality")
    names = sorted({key[0] for key in index}, key=lambda name: (name != "recent", name))
    if any(name not in SCENARIOS_CS for name in names):
        raise ValueError("Unknown demographic scenario label")
    start, end = min(y for _, y in index), max(y for _, y in index)
    years = list(range(start, end + 1))
    fields = {"closing_population": "Počet obyvatel k 31. 12.", "births": "Narození",
              "deaths": "Zemřelí", "arrivals": "Přistěhovalí", "departures": "Vystěhovalí",
              "net_migration": "Saldo stěhování"}
    indicators = {key: indicator(label, "osob", 0, {
        name: [number(index.get((name, y), {}), key) for y in years] for name in names},
        years, zero=key != "closing_population") for key, label in fields.items()}
    table = table_html("Podmíněné scénáře – počet obyvatel k 31. 12.",
                       [("Rok", "num"), *[(SCENARIOS_CS[n], "num") for n in names]],
                       [[y, *[cz_number(number(index.get((n, y), {}), "closing_population"))
                              for n in names]] for y in years])
    return dataset(years, {n: SCENARIOS_CS[n] for n in names}, names, indicators,
                   "Podmíněný kohortní výpočet"), table


def opening_pyramid(rows):
    """Aggregate the reconstructed single-age opening stock, preserving a text fallback."""
    bins = {age: {"male": 0.0, "female": 0.0} for age in range(0, 101, 5)}
    seen = set()
    for row in rows:
        sex, age = row["sex"], int(row["age"])
        value = number(row, "population")
        if (sex, age) in seen or sex not in {"male", "female"} or not 0 <= age <= 100:
            raise ValueError("Invalid opening age stock")
        if value is None or value < 0:
            raise ValueError("Missing or negative opening age stock")
        seen.add((sex, age))
        bins[age // 5 * 5][sex] += value
    if len(seen) != 202:
        raise ValueError("Incomplete opening age stock")
    maximum = max(1, *(v for row in bins.values() for v in row.values()))
    shapes, data = [], []
    for i, (age, row) in enumerate(reversed(list(bins.items()))):
        y = 30 + 17 * i
        label = "100+" if age == 100 else f"{age}–{age + 4}"
        male, female = row["male"], row["female"]
        left, right = 190 * male / maximum, 190 * female / maximum
        shapes.append(f'<rect x="{220-left:.3f}" y="{y}" width="{left:.3f}" height="12" '
                      'fill="#28649b"/>')
        shapes.append(f'<rect x="280" y="{y}" width="{right:.3f}" height="12" fill="#a34964"/>')
        shapes.append(f'<text x="250" y="{y+11}" text-anchor="middle">{label}</text>')
        data.append([label, cz_number(male), cz_number(female)])
    svg = ('<figure><svg viewBox="0 0 500 398" width="100%" role="img" '
           'aria-label="Rekonstruovaná výchozí věková struktura podle pohlaví" font-size="12">'
           '<text x="125" y="16" text-anchor="middle">Muži</text>'
           '<text x="375" y="16" text-anchor="middle">Ženy</text>' + "".join(shapes) +
           '</svg><figcaption>Společná stupnice obou stran; podrobnost uvnitř pásem '
           'je rekonstruovaná, nikoli přímo pozorovaná.</figcaption></figure>')
    return svg + table_html("Výchozí věková struktura (rekonstrukce, osoby)",
                            [("Věk", "text"), ("Muži", "num"), ("Ženy", "num")], data)


VERIFIED_MIGRATION_STATUSES = frozenset({"observed", "observed_zero"})
COVERAGE_STATUS_LABELS = {
    "observed": "doloženo",
    "observed_zero": "doložena nula",
    "partial": "neúplné",
    "unavailable": "nedostupné",
    "rejected": "odmítnuté",
    "suppressed": "potlačené",
}
MIGRATION_FILES = ("domestic_migration.csv", "domestic_migration_coverage.csv")
MIGRATION_SECTION = "Odkud se lidé přistěhovali a kam se odstěhovali?"
CLAIM_FIELDS = (
    "claim_id",
    "page",
    "section",
    "kind",
    "label",
    "value",
    "unit",
    "status",
    "evidence_ids",
    "source_reference",
    "note",
)


def _years_label(years):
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


def _migration_rows(rows, direction, code, allowed_years):
    peer_years = {}
    names = {}
    sources = {}
    for row in rows:
        if row.get("status") not in VERIFIED_MIGRATION_STATUSES:
            continue
        try:
            moves = int(row.get("moves", ""))
            year = int(row.get("year", ""))
        except (TypeError, ValueError):
            continue
        if moves < 0 or (allowed_years is not None and year not in allowed_years):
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


def _migration_coverage(coverage_rows, direction):
    rows = [row for row in coverage_rows if row.get("direction") == direction]
    observed = sorted(
        {
            int(row["year"])
            for row in rows
            if row.get("status") in VERIFIED_MIGRATION_STATUSES and row.get("year")
        }
    )
    statuses = {
        int(row["year"]): row.get("status", "unavailable")
        for row in rows
        if row.get("year")
    }
    sources = {
        int(row["year"]): row.get("source_id", "")
        for row in rows
        if row.get("year")
    }
    return observed, statuses, sources


def _coverage_text(years, statuses):
    if not years and not statuses:
        return "období ani pokrytí nejsou v podkladech uvedeny"
    period = _years_label(years or sorted(statuses))
    covered = [year for year in sorted(statuses) if statuses[year] in VERIFIED_MIGRATION_STATUSES]
    total = len(statuses or years)
    text = (
        f"období {period}; pokryto {len(covered)} z {total} let"
        if total
        else f"období {period}; pokrytí neuvedeno"
    )
    gaps = [
        f"{year} ({COVERAGE_STATUS_LABELS.get(statuses[year], statuses[year])})"
        for year in sorted(statuses)
        if statuses[year] not in VERIFIED_MIGRATION_STATUSES
    ]
    if gaps:
        text += " (" + ", ".join(gaps) + ")"
    return text


def _peer_coverage_text(covered_years, period_years, statuses):
    if not period_years:
        return "pokrytí obce neuvedeno"
    covered = sorted(set(covered_years))
    missing = [year for year in period_years if year not in covered]
    text = f"doloženo {len(covered)} z {len(period_years)} let"
    if covered:
        text += f" ({_years_label(covered)})"
    if missing:
        details = []
        for year in missing:
            status = statuses.get(year)
            label = (
                COVERAGE_STATUS_LABELS.get(status, "neznámý")
                if status not in VERIFIED_MIGRATION_STATUSES
                else "neznámý"
            )
            details.append(f"{year} {label}")
        text += "; " + ", ".join(details)
    return text


def _http_url(url):
    if not url:
        return None
    parsed = urlsplit(url)
    if parsed.scheme in {"https", "http"} and parsed.netloc:
        return url
    return None


def _migration_source_links(coverage_rows, years, sources, code):
    mapping = {}
    for row in coverage_rows:
        source_id = row.get("source_id", "")
        if source_id and row.get("source_url"):
            mapping.setdefault(source_id, row["source_url"])
    for name, info in sources.get("verified_objects", {}).items():
        if info.get("url"):
            mapping.setdefault(name, info["url"])
    verified = set(sources.get("verified_objects", {}))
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
                and row.get("status") in VERIFIED_MIGRATION_STATUSES
                and row.get("source_id") in verified
            ):
                source_id = row["source_id"]
                break
        if source_id is None:
            candidate = f"mobility_{code}_{year}"
            if candidate in verified:
                source_id = candidate
        url = _http_url(mapping.get(source_id, "")) if source_id else None
        if source_id and url:
            annual.append(f'<a href="{html.escape(url)}">{year}</a>')
        elif source_id:
            annual.append(str(year))
    timeinfo = []
    for source_id in sorted(set(mapping) | verified):
        if not source_id.startswith("mobility_timeinfo_") or source_id not in verified:
            continue
        url = _http_url(mapping.get(source_id, ""))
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


def _migration_claim(page, label, value, evidence_ids, source_reference, note, status):
    return {
        "page": page,
        "section": MIGRATION_SECTION,
        "kind": "calculated_indicator",
        "label": label,
        "value": value,
        "unit": "počet evidovaných stěhování",
        "status": status,
        "evidence_ids": ";".join(evidence_ids),
        "source_reference": source_reference,
        "note": note,
    }


def _migration_table(flows, coverage_rows, direction, other_direction, code, town,
                     verified_sources, sources):
    observed_years, statuses, coverage_sources = _migration_coverage(coverage_rows, direction)
    other_years, _, _ = _migration_coverage(coverage_rows, other_direction)
    # Only years confirmed by the coverage overview can enter the ranking.
    peers, names, peer_sources = _migration_rows(flows, direction, code, observed_years)
    reverse_peers, reverse_names, reverse_sources = _migration_rows(
        flows, other_direction, code, other_years
    )
    reverse_documented = (
        bool(observed_years)
        and bool(other_years)
        and set(observed_years) <= set(other_years)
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
        coverage_text = _peer_coverage_text(covered, period_years, statuses)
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
                coverage_text,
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
    for total, name, peer, reverse, coverage_text, covered in ranked[:10]:
        evidence = sorted(
            {
                peer_sources.get(peer, {}).get(year, "")
                for year in covered
            }
        )
        if not evidence or any(not source or source not in verified_sources for source in evidence):
            raise ValueError(
                f"Domestic migration claim references a source not listed in sources.json: {peer}"
            )
        row = [f"{name} ({peer})", cz_number(total), coverage_text]
        origin = peer if direction == "in" else code
        destination = code if direction == "in" else peer
        years_text = ",".join(map(str, covered))
        claim_status = (
            "reproduced_with_limitations"
            if len(covered) < len(period_years)
            else "new_independent_calculation"
        )
        claims.append(
            _migration_claim(
                "index",
                movement.format(town=town, name=name, peer=peer) + " za doložené roky",
                total,
                evidence,
                f"domestic_migration.csv:year=[{years_text}],"
                f"origin_code={origin},destination_code={destination}; sources.json",
                f"Pokrytí obce: {coverage_text}. Chybějící roky jsou neznámé, nikoli nula.",
                claim_status,
            )
        )
        if reverse_documented:
            row.append(cz_number(reverse) if reverse is not None else "—")
            if reverse is not None:
                reverse_evidence = sorted(
                    {
                        reverse_sources.get(peer, {}).get(year, "")
                        for year in covered
                    }
                )
                if not reverse_evidence or any(
                    not source or source not in verified_sources for source in reverse_evidence
                ):
                    raise ValueError(
                        "Reverse domestic migration claim references a source not listed "
                        f"in sources.json: {peer}"
                    )
                claims.append(
                    _migration_claim(
                        "index",
                        reverse_movement.format(town=town, name=name, peer=peer)
                        + " za doložené roky",
                        reverse,
                        reverse_evidence,
                        f"domestic_migration.csv:year=[{years_text}],"
                        f"origin_code={destination},destination_code={origin}; sources.json",
                        "Opačný směr je uveden jen za roky s doloženými řádky v obou "
                        f"směrech. Pokrytí obce: {coverage_text}.",
                        claim_status,
                    )
                )
        rows.append(row)
    if not rows:
        empty = ["Žádné kladné doložené toky", "—", "—"]
        if reverse_documented:
            empty.append("—")
        rows.append(empty)
    meta = (
        f"Období zobrazených čísel: "
        f"{html.escape(_years_label(observed_years or period_years))}. "
        f"Pokrytí: {html.escape(_coverage_text(observed_years, statuses))}. "
        f"Zdroj: {_migration_source_links(coverage_rows, observed_years, sources, code)}."
    )
    years_sources = [coverage_sources.get(year, "") for year in observed_years]
    if any(not source or source not in verified_sources for source in years_sources):
        raise ValueError(
            "Domestic migration coverage claim references a source not listed in sources.json"
        )
    timeinfo_evidence = sorted(
        source for source in verified_sources if source.startswith("mobility_timeinfo_")
    )
    coverage_evidence = sorted(set(years_sources) | set(timeinfo_evidence))
    coverage_claim = _migration_claim(
        "index",
        f"Pokrytí tabulky: {caption}",
        len(observed_years),
        coverage_evidence,
        "domestic_migration_coverage.csv; sources.json",
        f"Období {_years_label(period_years)}; {_coverage_text(observed_years, statuses)}.",
        "new_independent_calculation"
        if len(observed_years) == len(period_years)
        else "reproduced_with_limitations",
    )
    coverage_claim["unit"] = "doložených let"
    claims.append(coverage_claim)
    extra = (
        "<p>Zobrazen je doložený mezisoučet za roky, které zdroj pro danou obec uvádí. "
        "Chybějící roky zůstávají neznámé a nejsou považovány za nulu; pokrytí každé obce "
        "je uvedeno přímo v tabulce. Pomlčka v opačném směru znamená, že zdroj pro daný "
        "směr nebo rok řádek neuvedl.</p>"
    )
    if len(ranked) > 10:
        extra += (
            f"<p>Zobrazeno prvních 10 z {len(ranked)} obcí podle doloženého mezisoučtu; "
            "úplný seznam je v souboru <code>domestic_migration.csv</code>.</p>"
        )
    return f'<p class="migration-meta">{meta}</p>' + table_html(
        caption, columns, rows
    ) + extra, claims


def _chart_excluded_years(statuses_in, statuses_out, period_years, chart_years):
    missing = [year for year in period_years if year not in chart_years]
    parts = []
    for year in missing:
        label = "neznámý"
        for status in (statuses_in.get(year), statuses_out.get(year)):
            if status not in VERIFIED_MIGRATION_STATUSES:
                label = COVERAGE_STATUS_LABELS.get(status, status or "neznámý")
                break
        parts.append(f"{year} {label}")
    return ", ".join(parts)


def _migration_bar_row(label, value, maximum, kind):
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


def _migration_chart(flows, coverage_rows, code, town, verified_sources, sources):
    observed_in, statuses_in, coverage_sources_in = _migration_coverage(coverage_rows, "in")
    observed_out, statuses_out, coverage_sources_out = _migration_coverage(
        coverage_rows, "out"
    )
    period_years = sorted(set(statuses_in) | set(statuses_out))
    chart_years = sorted(set(observed_in) & set(observed_out))
    excluded_text = _chart_excluded_years(
        statuses_in, statuses_out, period_years, chart_years
    )
    peers_in, names_in, sources_in = _migration_rows(flows, "in", code, observed_in)
    peers_out, names_out, sources_out = _migration_rows(flows, "out", code, observed_out)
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
                f"Pro období {_years_label(chart_years)} nemá žádná obec doložené "
                "hodnoty v obou směrech za všechny zobrazené roky. Částečně doložené "
                "obce zůstávají v tabulkách níže."
            )
        unavailable_claim = _migration_claim(
            "index",
            "Graf Příchody a odchody podle obcí – dostupnost",
            0,
            timeinfo_evidence,
            "domestic_migration_coverage.csv; sources.json",
            message
            + (
                f" Mimo společné potvrzené pokrytí: {excluded_text}."
                if excluded_text
                else ""
            ),
            "reproduced_with_limitations",
        )
        unavailable_claim["unit"] = "zobrazených obcí"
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
            + _migration_source_links(
                coverage_rows, chart_years or observed_in, sources, code
            )
            + ".</p></div></figure>"
        )
        return html_text, claims
    maximum = max(
        1, *(max(item["arrivals"], item["departures"]) for item in shown)
    )
    years_text = ",".join(map(str, chart_years))
    rows_html = []
    for item in shown:
        peer = item["peer"]
        name = item["name"]
        rows_html.append(
            f'<li><div class="migration-peer"><strong>{html.escape(name)} '
            f"({html.escape(peer)})</strong></div>"
            + _migration_bar_row("Příchody", item["arrivals"], maximum, "arrivals")
            + _migration_bar_row("Odchody", item["departures"], maximum, "departures")
            + "</li>"
        )
        evidence = sorted(
            set(item["evidence_arrivals"]) | set(item["evidence_departures"])
        )
        claims.append(
            _migration_claim(
                "index",
                f"Graf Příchody a odchody podle obcí: Příchody do obce {town} "
                f"z obce {name} ({peer}) za roky {_years_label(chart_years)}",
                item["arrivals"],
                item["evidence_arrivals"],
                f"domestic_migration.csv:year=[{years_text}],origin_code={peer},"
                f"destination_code={code}; sources.json",
                "Graf zahrnuje jen obce s ověřenými hodnotami v obou směrech za všechny "
                f"zobrazené roky. Mimo společné potvrzené pokrytí: "
                f"{excluded_text or 'žádné'}.",
                "new_independent_calculation",
            )
        )
        claims.append(
            _migration_claim(
                "index",
                f"Graf Příchody a odchody podle obcí: Odchody z obce {town} "
                f"do obce {name} ({peer}) za roky {_years_label(chart_years)}",
                item["departures"],
                item["evidence_departures"],
                f"domestic_migration.csv:year=[{years_text}],origin_code={code},"
                f"destination_code={peer}; sources.json",
                "Graf zahrnuje jen obce s ověřenými hodnotami v obou směrech za všechny "
                f"zobrazené roky. Mimo společné potvrzené pokrytí: "
                f"{excluded_text or 'žádné'}.",
                "new_independent_calculation",
            )
        )
        # Keep the combined evidence available for validation of exact provenance.
        if any(source not in verified_sources for source in evidence):
            raise ValueError("Domestic migration chart evidence is not pinned")
    chart_sources = sorted(
        {
            coverage_sources_in.get(year, "")
            for year in chart_years
        }
        | {
            coverage_sources_out.get(year, "")
            for year in chart_years
        }
        | set(timeinfo_evidence)
    )
    if any(not source or source not in verified_sources for source in chart_sources):
        raise ValueError(
            "Domestic migration chart period claim references a source not listed "
            "in sources.json"
        )
    claims.append(
        _migration_claim(
            "index",
            "Graf Příchody a odchody podle obcí – společné období",
            len(chart_years),
            chart_sources,
            "domestic_migration_coverage.csv; sources.json",
            f"Období {_years_label(chart_years)}; zobrazeno {len(shown)} z {len(items)} "
            f"vyhovujících obcí; mimo společné potvrzené pokrytí: "
            f"{excluded_text or 'žádné'}.",
            "reproduced_with_limitations"
            if excluded_text or len(items) > len(shown)
            else "new_independent_calculation",
        )
    )
    claims[-1]["unit"] = "let"
    meta = (
        f"Období: <strong>{html.escape(_years_label(chart_years))}</strong>. "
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
        + _migration_source_links(coverage_rows, chart_years, sources, code)
        + ".</p></div></figure>"
    )
    return html_text, claims


def domestic_migration_section(directory, downloads, code, town, sources):
    present = [name for name in MIGRATION_FILES if name in downloads]
    if not present:
        return "", []
    if len(present) != len(MIGRATION_FILES):
        raise ValueError(
            "Incomplete domestic migration outputs: domestic_migration.csv and "
            "domestic_migration_coverage.csv must be published together"
        )
    verified_sources = set(sources.get("verified_objects", {}))
    flows = read_rows(directory / "domestic_migration.csv")
    coverage_rows = read_rows(directory / "domestic_migration_coverage.csv")
    if not coverage_rows:
        raise ValueError(
            "Domestic migration coverage overview has no rows; ranking requires confirmed "
            "years and directions"
        )
    for row in flows:
        source_id = row.get("source_id", "")
        if not source_id or source_id not in verified_sources:
            raise ValueError(
                "Domestic migration flow row references a source not listed in sources.json: "
                f"{source_id or '(empty)'}"
            )
    for row in coverage_rows:
        if row.get("status") in VERIFIED_MIGRATION_STATUSES:
            source_id = row.get("source_id", "")
            if not source_id or source_id not in verified_sources:
                raise ValueError(
                    "Domestic migration coverage row references a source not listed in "
                    f"sources.json: {source_id or '(empty)'}"
                )
    chart_html, chart_claims = _migration_chart(
        flows, coverage_rows, code, town, verified_sources, sources
    )
    arrivals, arrival_claims = _migration_table(
        flows, coverage_rows, "in", "out", code, town, verified_sources, sources
    )
    departures, departure_claims = _migration_table(
        flows, coverage_rows, "out", "in", code, town, verified_sources, sources
    )
    claims = chart_claims + arrival_claims + departure_claims
    flow_sources = sorted(
        {
            row.get("source_id", "")
            for row in flows
            if row.get("source_id") in verified_sources
        }
    )
    coverage_sources = sorted(
        {
            row.get("source_id", "")
            for row in coverage_rows
            if row.get("source_id") in verified_sources
        }
    )
    for filename, label, description, source_ids in (
        (
            "domestic_migration.csv",
            "Soubor domestic_migration.csv – úplné roční řádky vnitrostátního stěhování",
            "Roční řádky obec původu–obec cíle s počtem, stavem a odkazem na zdroj. "
            "Chybějící řádky se nedoplňují nulou; zdrojové API odpovědi se nedistribuují.",
            flow_sources,
        ),
        (
            "domestic_migration_coverage.csv",
            "Soubor domestic_migration_coverage.csv – přehled pokrytí po roce a směru",
            "Stavy observed, observed_zero, unavailable, partial, suppressed a rejected po "
            "roce a směru včetně ověřených součtů a zdrojových odkazů.",
            coverage_sources,
        ),
    ):
        rows = read_rows(directory / filename)
        claims.append(
            {
                "page": "index",
                "section": MIGRATION_SECTION,
                "kind": "calculated_indicator",
                "label": label,
                "value": len(rows),
                "unit": "řádků",
                "status": "new_independent_calculation",
                "evidence_ids": ";".join(source_ids),
                "source_reference": f"{filename}; sha256={sha256(directory / filename)}; "
                "sources.json",
                "note": description,
            }
        )
    for claim in claims:
        for source_id in claim["evidence_ids"].split(";"):
            if source_id and source_id not in verified_sources:
                raise ValueError(
                    "Claim register references a source not listed in sources.json: "
                    f"{source_id}"
                )
    html_text = (
        '<section class="domestic-migration" id="stehovani">'
        f"<h2>{MIGRATION_SECTION}</h2>"
        "<p>Přehled vnitrostátního stěhování mezi českými obcemi podle ČSÚ. "
        "Jednotkou je počet evidovaných stěhování mezi českými obcemi. "
        "Jedna osoba může být započtena vícekrát.</p>"
        '<p><a href="domestic_migration.csv">Úplné CSV se všemi řádky</a> · '
        '<a href="domestic_migration_coverage.csv">Přehled pokrytí po roce a směru (CSV)</a>'
        "</p>"
        f"{chart_html}"
        f"<h3>Odkud se lidé přistěhovali</h3>{arrivals}"
        f"<h3>Kam se lidé odstěhovali</h3>{departures}"
        '<p>Zdrojová data a podmínky užití jsou uvedeny v oddílu '
        '<a href="zdroje-metodika-a-omezeni.html">Zdroje a metodika</a>.</p>'
        "</section>"
    )
    return html_text, claims


def write_claim_register(out, claims):
    path = out / "claim-register.csv"
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(CLAIM_FIELDS))
        writer.writeheader()
        for index, claim in enumerate(claims, 1):
            writer.writerow({"claim_id": f"CLM-{index:04d}", **claim})
    return path


def build_distribution_inventory(out, place, downloads, has_claim_register,
                                migration_pages=()):
    paths = sorted(
        path.relative_to(out).as_posix()
        for path in out.rglob("*")
        if path.is_file() and path.name not in {"manifest.json", "distribution-inventory.json"}
    )
    software_names = {
        "assets/lvd.js",
        "styles.css",
        "software-source/lvd.js",
        "software-source/styles.css",
        "software-source/README.md",
        "LICENSES/AGPL-3.0-only.txt",
        "LICENSES/CC-BY-SA-4.0.txt",
    }
    component_defs = [
        (
            "pages-czech-static",
            "document",
            lambda rel: rel.endswith(".html"),
            {
                "rights_status": "project_original_pending_owner_release",
                "assessment_status": "project_license_recorded",
                "rights_decision": "project_original_generated_documentation",
                "license": "CC-BY-SA-4.0 (project documentation); AGPL-3.0-only (software)",
                "attribution": "Municipal Development Framework; "
                "obecní data podle uvedených zdrojů",
                "source_reference": (
                    "claim-register.csv; sources.json"
                    if has_claim_register
                    else "sources.json"
                ),
                "transformation": "generated from verified analytical outputs",
                "note": "Review candidate; external publication requires owner approval.",
            },
        ),
        (
            "publication-software-assets",
            "software_asset",
            lambda rel: rel in software_names or rel.startswith("software-source/"),
            {
                "rights_status": "open_license_with_corresponding_source_and_notices",
                "assessment_status": "open_license_obligations_recorded",
                "rights_decision": "agpl_software_with_corresponding_source_and_notices",
                "license": "AGPL-3.0-only; documentation CC BY-SA 4.0; licence notices included",
                "attribution": "Municipal Development Framework; licence notices in LICENSES/",
                "source_reference": "LICENSES/",
                "transformation": "editable JavaScript/CSS source is included in software-source/",
                "note": "",
            },
        ),
        (
            "internal-migration-extracts",
            "derived_extract",
            lambda rel: rel in MIGRATION_FILES,
            {
                "rights_status": "source_terms_verification_pending_owner_release",
                "assessment_status":
                "source_and_transformation_recorded_release_assessment_pending",
                "rights_decision": "derived_factual_extract_from_csu_public_api_with_attribution",
                "license": "ČSÚ Mobilita public API data – source terms apply; external release "
                "requires owner assessment",
                "attribution": "Český statistický úřad – API Mobilita (DojizdkovyProud, "
                "matice migrace, ukazatel POCET)",
                "source_reference": "sources.json (mobility_* source pins); claim-register.csv",
                "transformation": "validated annual origin–destination rows and coverage statuses; "
                "missing pairs not zero-filled; raw API responses and caches not distributed",
                "note": "Both domestic_migration.csv and domestic_migration_coverage.csv are "
                "required together for a new run.",
            },
        ),
        (
            "claim-registers",
            "derived_extract",
            lambda rel: rel == "claim-register.csv",
            {
                "rights_status": "project_original_pending_owner_release",
                "assessment_status": "project_license_recorded",
                "rights_decision": "project_original_claim_register",
                "license": "CC-BY-SA-4.0 (project documentation)",
                "attribution": "Municipal Development Framework; sources per claim rows",
                "source_reference": "domestic_migration.csv; domestic_migration_coverage.csv; "
                "sources.json",
                "transformation": "deterministic claim register linking displayed values to "
                "analytical rows and source pins",
                "note": "",
            },
        ),
        (
            "demographic-analytical-outputs",
            "derived_extract",
            lambda rel: rel in downloads,
            {
                "rights_status": "source_terms_verification_pending_owner_release",
                "assessment_status":
                "source_and_transformation_recorded_release_assessment_pending",
                "rights_decision": "derived_or_reproduced_statistical_extracts_with_attribution",
                "license": "source data terms apply; project documentation CC BY-SA 4.0",
                "attribution": "Český statistický úřad and other sources listed in sources.json",
                "source_reference": "sources.json; evidence.json; validation.json",
                "transformation": "verified analytical outputs copied from the run; source cache "
                "and raw national tables are not distributed",
                "note": "Existing demography outputs; rights status recorded per file pending "
                "owner release review.",
            },
        ),
        (
            "chart-data-extracts",
            "derived_extract",
            lambda rel: rel.startswith("assets/data/"),
            {
                "rights_status": "project_original_pending_owner_release",
                "assessment_status": "project_license_recorded",
                "rights_decision": "generated_presentation_series_from_validated_outputs",
                "license": "CC-BY-SA-4.0 (project documentation); source data terms apply",
                "attribution": "Municipal Development Framework; sources in sources.json",
                "source_reference": "sources.json; annual.csv",
                "transformation": "gated public chart series generated from verified run outputs",
                "note": "",
            },
        ),
        (
            "optional-ai-interpretation",
            "interpretation",
            lambda rel: rel == "interpretation.md",
            {
                "rights_status": "requester_supplied_pending_owner_approval",
                "assessment_status": "requester_supplied_separate_interpretation_pending_approval",
                "rights_decision": "requester_supplied_separate_interpretation",
                "license": "samostatně dodaný text; podmínky dodavatele",
                "attribution": "Samostatná interpretace s využitím AI",
                "source_reference": "interpretation.md",
                "transformation": "copied verbatim; rendered safely in methodology page",
                "note": "Separate from deterministic analysis; not approved for release.",
            },
        ),
    ]
    components = []
    assigned = {}
    for component_id, category, match, meta in component_defs:
        members = [rel for rel in paths if rel not in assigned and match(rel)]
        if not members:
            continue
        component = {
            "component_id": component_id,
            "category": category,
            "paths": members,
            **{key: meta.get(key, "") for key in (
                "rights_status",
                "assessment_status",
                "rights_decision",
                "license",
                "attribution",
                "source_reference",
                "transformation",
                "note",
            )},
        }
        components.append(component)
        for rel in members:
            assigned[rel] = component_id
    remaining = [rel for rel in paths if rel not in assigned]
    if remaining:
        component = {
            "component_id": "other-public-files",
            "category": "derived_extract",
            "paths": remaining,
            "rights_status": "source_terms_verification_pending_owner_release",
            "assessment_status":
                "source_and_transformation_recorded_release_assessment_pending",
            "rights_decision": "other_public_file_recorded",
            "license": "project documentation CC BY-SA 4.0; source terms",
            "attribution": "Municipal Development Framework",
            "source_reference": "sources.json",
            "transformation": "published output",
            "note": "",
        }
        components.append(component)
        for rel in remaining:
            assigned[rel] = component["component_id"]
    actual_migration_pages = [
        rel for rel in migration_pages if rel in paths and rel.endswith(".html")
    ]
    if actual_migration_pages:
        components.append(
            {
                "component_id": "generated-migration-tables",
                "category": "figure",
                "paths": [],
                "contained_in": actual_migration_pages,
                "rights_status": "source_terms_verification_pending_owner_release",
                "assessment_status":
                    "source_and_transformation_recorded_release_assessment_pending",
                "rights_decision": "generated_html_tables_from_validated_outputs_with_claims",
                "license": "project documentation CC BY-SA 4.0; source data terms apply",
                "attribution": "Municipal Development Framework; "
                "ČSÚ – API Mobilita for migration tables",
                "source_reference": "claim-register.csv",
                "transformation": "non-script HTML tables from verified rows; documented "
                "subtotals and per-municipality coverage; missing years remain unknown",
                "note": "Migration tables are rendered only on the pages listed in "
                "contained_in and covered by claim-register.csv.",
            }
        )
        components.append(
            {
                "component_id": "generated-migration-chart",
                "category": "figure",
                "paths": [],
                "contained_in": actual_migration_pages,
                "rights_status": "source_terms_verification_pending_owner_release",
                "assessment_status":
                    "source_and_transformation_recorded_release_assessment_pending",
                "rights_decision": "generated_html_chart_from_validated_outputs_with_claims",
                "license": "project documentation CC BY-SA 4.0; source data terms apply",
                "attribution": "Municipal Development Framework; "
                "ČSÚ – API Mobilita for migration chart data",
                "source_reference": "claim-register.csv; domestic_migration.csv; "
                "domestic_migration_coverage.csv",
                "transformation": "deterministic static HTML/CSS grouped horizontal bars "
                "from the same verified rows as the tables; no JavaScript or external "
                "requests; exact values shown as text; direction labels and patterns "
                "distinguish arrivals and departures without relying on colour",
                "note": "Chart appears only on pages listed in contained_in when comparable "
                "verified values exist; otherwise a short explanation is rendered and the "
                "tables remain available.",
            }
        )
    file_meta = {component["component_id"]: component for component in components}
    files_inventory = {}
    for rel in paths:
        component = file_meta[assigned[rel]]
        files_inventory[rel] = {
            "sha256": sha256(out / rel),
            "bytes": (out / rel).stat().st_size,
            "component_id": component["component_id"],
            "rights_status": component["rights_status"],
            "assessment_status": component["assessment_status"],
        }
    return {
        "version": "1.0.0",
        "inventory_version": "1.0.0",
        "municipality": place,
        "status": "review_candidate",
        "publisher_authorized": False,
        "claim_register": "claim-register.csv" if has_claim_register else None,
        "inventory_scope": "all distributed files except manifest.json and "
        "distribution-inventory.json itself",
        "rights_method": "component- and file-level assessment of distributed material; "
        "source attribution and transformation recorded; external release requires owner "
        "review",
        "components": components,
        "excluded": [
            *(
                [
                    {
                        "component": "raw_csu_mobilita_api_responses_and_source_cache",
                        "reason": "not distributed; only validated derived CSV rows and "
                        "coverage metadata are published",
                        "rights_status": "excluded_raw_source_not_redistributed",
                    },
                    {
                        "component": "rejected_or_suppressed_raw_source_payloads",
                        "reason": "not distributed; coverage CSV records only status metadata, "
                        "never raw rejected/suppressed responses",
                        "rights_status": "excluded_unverified_or_restricted_values",
                    },
                ]
                if actual_migration_pages
                else []
            ),
            {
                "component": "raw_csu_mos_national_tables_and_source_cache",
                "reason": "not distributed; only selected municipal outputs are published",
                "rights_status": "excluded_raw_source_not_redistributed",
            },
            {
                "component": "other_municipalities_raw_records",
                "reason": "not distributed; only outputs for the selected municipality are "
                "published",
                "rights_status": "excluded_by_scope",
            },
            {
                "component": "private_execution_metadata_and_filesystem_paths",
                "reason": "not distributed; execution metadata and local paths remain outside "
                "the website",
                "rights_status": "excluded_private_metadata",
            },
            {
                "component": "private_review_records",
                "reason": "not distributed; only reader-facing verification is included",
                "rights_status": "excluded_private_review",
            },
        ],
        "unresolved_components": [],
        "license_obligations": [
            "AGPL-3.0-only: provide corresponding editable JavaScript/CSS source "
            "(included in software-source/) and licence text",
            "CC BY-SA 4.0 for project documentation: retain attribution and share alike",
            "ČSÚ public data: retain provider attribution and source links; confirm source "
            "terms before external release",
            "Optional separately supplied AI interpretation: clearly labelled and pending "
            "human approval",
        ],
        "files": files_inventory,
    }


def publish_demography(run: Path, out: Path, interpretation=None, ai_tools=()):
    checkpoint, directory = verified_run(run)
    if out.resolve().is_relative_to(run.resolve()) or (out.exists() and (
            not out.is_dir() or any(out.iterdir()))):
        raise ValueError("Choose a separate, empty publication directory outside the run")
    if interpretation is not None and (interpretation.resolve().is_relative_to(directory.resolve())
                                      or not ai_tools):
        raise ValueError("Supply separate AI interpretation and at least one --ai-tool")
    evidence = load_json(directory / "evidence.json")
    validation = load_json(directory / "validation.json")
    sources = load_json(directory / "sources.json")
    place = evidence["municipality"]
    code, town = place["code"], place["name"]
    downloads = sorted((REQUIRED | OPTIONAL) & checkpoint["files"].keys())
    migration_present = [name for name in MIGRATION_FILES if name in downloads]
    if migration_present and len(migration_present) != len(MIGRATION_FILES):
        raise ValueError(
            "Incomplete domestic migration outputs: domestic_migration.csv and "
            "domestic_migration_coverage.csv must be present in the checkpoint"
        )
    if "domestic_migration" in validation and len(migration_present) != len(MIGRATION_FILES):
        raise ValueError(
            "Run declares domestic migration outputs but the checkpoint lacks "
            "domestic_migration.csv and/or domestic_migration_coverage.csv"
        )
    history, tables = historical(read_rows(directory / "annual.csv"), code, town)
    migration_html, migration_claims = domestic_migration_section(
        directory, downloads, code, town, sources
    )
    datasets = {"historie": history}
    history_graph = explorer("historie", history, "Historické ukazatele", "Obec")
    projection_graph, projection_table = "", ""
    if "projection.csv" in downloads:
        projections = read_rows(directory / "projection.csv")
        if not projections:
            raise ValueError("Projection file has no scenario records")
        projection, projection_table = scenarios(projections, code)
        datasets["scenare"] = projection
        projection_graph = explorer("scenare", projection, "Vývoj podle scénářů", "Scénáře")
    else:
        projection_table = ("<p>Podmíněná projekce není součástí tohoto běhu. "
                            "Historická data zůstávají dostupná.</p>")
    if "opening_stock.csv" in downloads:
        projection_table += opening_pyramid(read_rows(directory / "opening_stock.csv"))
    if "projection_groups.csv" in downloads:
        rows = read_rows(directory / "projection_groups.csv")
        if rows:
            end = max(row["reference_date"] for row in rows)
            bands = {"school_6_14": "6–14", "working_age_15_64": "15–64", "age_65_plus": "65+",
                     "age_85_plus": "85+"}
            selection = [r for r in rows if r["reference_date"] == end and r["sex"] == "all"
                         and r["resolution"] == "policy" and r["age_group"] in bands]
            projection_table += table_html(f"Věkové skupiny na konci projekce ({end[:4]})",
                [("Scénář", "text"), ("Věk", "text"), ("Osoby", "num")], [
                    [SCENARIOS_CS[r["scenario_or_method"]], bands[r["age_group"]],
                     cz_number(number(r, "population"))] for r in selection])
    report_text = (directory / "report.md").read_text(encoding="utf-8")
    report_text = re.sub(r"^# [^\n]+\n+", "", report_text, count=1)
    report = narrative(report_text, downloads)
    # All links and figures are local except explicitly attributed source URLs.
    download_links = "".join(f'<li><a href="{name}">{name}</a></li>' for name in downloads)
    source_note = ('<h2>Zdroje a podklady</h2><p>Český statistický úřad: použitá vydání, '
                   'odkazy a otisky jsou v registru zdrojů. Podklady obsahují pouze výstupy '
                   'pro zvolenou obec, nikoli stažené celostátní tabulky ani cache.</p>'
                   f'<ul>{download_links}</ul>')
    if sources.get("verified_objects"):
        source_note += '<h3>Použité zdroje ČSÚ</h3><ul>'
        for name, info in sorted(sources["verified_objects"].items()):
            target = info.get("url", "")
            label = safe_inline(f"[{name}]({target})", downloads)
            source_note += (
                f'<li>{label} · {html.escape(str(info.get("downloaded_at", "")))} · '
                f'<code>{html.escape(str(info.get("sha256", "")))}</code></li>'
            )
        source_note += '</ul>'
    limitations = validation.get("projection_limitations", [])
    coverage = validation.get("annual_coverage", {})
    diagnostic_note = '<h2>Validace a omezení</h2><p>Pomlčka značí nedostupnou hodnotu.</p>'
    unavailable = validation.get("unavailable_sources", {})
    if unavailable:
        diagnostic_note += '<h3>Nedostupné zdroje</h3><ul>' + ''.join(
            f'<li>{html.escape(name)} – {html.escape(str(reason))}</li>'
            for name, reason in sorted(unavailable.items())
        ) + '</ul>'
    if "backtest.csv" in downloads:
        by_scenario = {}
        for row in read_rows(directory / "backtest.csv"):
            if row["metric"] == "population" and int(row["horizon"]) == 3:
                by_scenario.setdefault(row["scenario"], []).append(number(row, "absolute_error"))
        if by_scenario:
            baseline = {"persistence": "Konstantní populace", "median_stock_change": "Medián změn"}
            diagnostic_note += table_html(
                "Retrospektiva: tříletá chyba počtu obyvatel (osoby)",
                [("Scénář", "text"), ("Počet hodnocení", "num"),
                 ("Průměrná absolutní chyba", "num")],
                [[SCENARIOS_CS.get(name, baseline.get(name, "Další scénář")), len(errors),
                  cz_number(mean(errors), 1)] for name, errors in sorted(by_scenario.items())],
            )
            diagnostic_note += (
                '<p>Počty hodnocení se mohou lišit. Srovnejte shodné historické počátky '
                'v souboru backtest.csv. Použita jsou dnes připnutá vydání dat, která '
                'mohou obsahovat zpětné revize.</p>'
            )
    if coverage:
        diagnostic_note += '<ul>' + ''.join(
            f'<li>{html.escape(METRICS.get(key, (key,))[0])}: '
            f'{html.escape(", ".join(map(str, info["unavailable_years"])))}</li>'
            for key, info in sorted(coverage.items())) + '</ul>'
    if limitations:
        diagnostic_note += '<h3>Omezení projekce</h3><ul>' + ''.join(
            f'<li>{html.escape(str(item))}</li>' for item in limitations) + '</ul>'
    if validation.get("projection_error"):
        diagnostic_note += '<p>Projekci nebylo možné sestavit; viz soubor validace.</p>'
    diagnostic_note += ('<p>Scénáře jsou podmíněné výpočty, nikoli pravděpodobnostní předpovědi. '
                        'Opakování výpočtu dokládá reprodukovatelnost, nikoli jeho správnost. '
                        'Podrobnosti a případné retrospektivní kontroly jsou v podkladech.</p>')
    interpretation_html = ''
    interpretation_text = None
    if interpretation is not None:
        interpretation_text = interpretation.read_text(encoding="utf-8")
        interpretation_html = ('<h2>Interpretace s využitím AI</h2><p>Oddělený komentář; '
                               'nejde o deterministický výstup modelu.</p>' +
                               narrative(interpretation_text, downloads))
    method = source_note + diagnostic_note + (
        '<h2>Metoda a původ výstupu</h2><p>Číselné výsledky počítá program. '
        'Program a testy byly připravovány s využitím AI; testy nenahrazují odborné ověření. '
        'Interpretaci agenta nelze zaručeně zopakovat bajtově stejně.</p>'
        '<p>Software: <a href="LICENSES/AGPL-3.0-only.txt">AGPL-3.0-only</a>; '
        'původní metodika a dokumentace: <a href="LICENSES/CC-BY-SA-4.0.txt">CC BY-SA 4.0</a>. '
        'Zdrojová data mají vlastní podmínky užití. Rozsah a práva distribuce '
        'vyžadují posouzení před externím vydáním.</p>'
        '<p>Původ, stav posouzení práv a rozhodnutí pro jednotlivé distribuované soubory '
        'jsou v <a href="distribution-inventory.json">distribution-inventory.json</a>.'
        + (
            ' Registr tvrzení a původ publikovaných migračních hodnot je v '
            '<a href="claim-register.csv">claim-register.csv</a>.'
            if migration_claims
            else ""
        )
        + "</p>")
    if ai_tools:
        method += '<p>Uvedené nástroje AI: ' + html.escape(', '.join(ai_tools)) + '.</p>'
    out.mkdir(parents=True, exist_ok=True)
    copy_publication_assets(out)
    for name in downloads:
        copyfile(directory / name, out / name)
    if interpretation_text is not None:
        (out / "interpretation.md").write_text(interpretation_text, encoding="utf-8")
        method += '<p><a href="interpretation.md">Samostatný text interpretace (Markdown)</a></p>'
    write(out, datasets)
    title = f"{town} · Vývoj obyvatelstva"
    heading = f'<h1>{html.escape(title)}</h1>'
    summary = (f'<p>Obec ČSÚ {html.escape(code)}, okres {html.escape(place["district"])}.</p>'
               '<h2>Výsledky výpočtu</h2>' + report)
    nav = [("index", None, "Přehled", False), (METHOD, None, "Zdroje a metodika", False)]
    common = dict(publication_title=title, subtitle="Demografická analýza", edition_label="MDF",
                  municipality=town, method_label="zdroje a metodika",
                  body_class="demography-publication")
    scripts = tuple(f"assets/data/{name}.js" for name in datasets) + ("assets/lvd.js",)
    for slug, body, js in (
        ("index", heading + summary + history_graph + tables + migration_html
         + projection_graph + projection_table + interpretation_html, scripts),
        (METHOD, '<h1>Zdroje, metodika a omezení</h1>' + method, ()),
        ("tisk", heading + summary + tables + migration_html + projection_table
         + interpretation_html + method, ()),
    ):
        (out / f"{slug}.html").write_text(page(nav, slug, title, body,
            "Municipal Development Framework", js, **common), encoding="utf-8")
    has_claim_register = bool(migration_claims)
    if has_claim_register:
        write_claim_register(out, migration_claims)
    migration_pages = ["index.html", "tisk.html"] if migration_html else []
    inventory = build_distribution_inventory(
        out, place, downloads, has_claim_register, migration_pages
    )
    (out / "distribution-inventory.json").write_text(
        json.dumps(inventory, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return review_manifest(
        out,
        analysis_fingerprint=checkpoint["fingerprint"],
        analysis_outputs={name: checkpoint["files"][name] for name in downloads},
        interpretation_sha256=sha256(out / "interpretation.md")
        if interpretation_text is not None else None,
        ai_tools=list(ai_tools),
        claim_register="claim-register.csv" if has_claim_register else None,
        claim_count=len(migration_claims),
        distribution_inventory="distribution-inventory.json",
        distribution_inventory_sha256=sha256(out / "distribution-inventory.json"),
        rights_status="component_inventory_pending_owner_release_review",
    )
