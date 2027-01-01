"""Shared components extracted from rud rules."""

import html
import json
import re
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path

from municipal_framework.ingest import checksum
from municipal_framework.status_rules import Value

D = Decimal

CITY_FACTORS = {"554782": D("4.0641"), **dict.fromkeys(("582786", "554821", "554791"), D("2.2961"))}

WEIGHTS = tuple(map(D, ("0.0280", "0.0932", "0.1515", "0.7273")))

PROGRESSIVE_STEPS = (
    (D(0), D(50), D("1")),
    (D(50), D(2000), D("1.07")),
    (D(2000), D(30000), D("1.1523")),
    (D(30000), None, D("1.3663")),
)


@dataclass(frozen=True)
class AnnexRow:
    code: str
    population: Decimal
    area: Decimal
    pupils: Decimal
    employees: Decimal | None
    share_pct: Decimal
    employment_share_pct: Decimal | None


def validate_annex_inputs(rows):
    """Validate every official annex input before any denominator calculation."""
    records = list(rows.values()) if isinstance(rows, dict) else list(rows)
    seen = set()
    for row in records:
        code = str(row.code)
        if len(code) != 6 or not code.isdigit():
            raise ValueError(f"Invalid municipality code in RUD annex: {code!r}")
        if code in seen:
            raise ValueError(f"Duplicate municipality code in RUD annex: {code}")
        seen.add(code)
        required = {
            "population": row.population,
            "counted_area_ha": row.area,
            "pupils": row.pupils,
            "employees": row.employees,
        }
        for name, value in required.items():
            if value is None:
                raise ValueError(f"Missing required RUD input {name} for {code}")
            if not isinstance(value, Decimal):
                raise ValueError(f"Non-decimal RUD input {name} for {code}: {value!r}")
            if not value.is_finite():
                raise ValueError(f"Non-finite RUD input {name} for {code}: {value!r}")
            if value < 0:
                raise ValueError(f"Negative RUD input {name} for {code}: {value}")
        for name in ("population", "employees"):
            value = required[name]
            if value != value.to_integral_value():
                raise ValueError(f"Non-integral RUD input {name} for {code}: {value}")
        cap = D(10) * required["population"]
        if required["counted_area_ha"] > cap:
            raise ValueError(
                f"Counted cadastral area exceeds 10 ha per resident for {code}: "
                f"{required['counted_area_ha']} > {cap}"
            )
        share = row.share_pct
        if not isinstance(share, Decimal) or not share.is_finite() or share < 0:
            raise ValueError(f"Invalid published share for {code}: {share!r}")
    return len(records)


def number(value):
    return D(str(value).replace("\u00a0", "").replace(" ", "").replace(",", "."))


def progressive(n, steps=None):
    if n < 0:
        raise ValueError("Negative resident count")
    steps = PROGRESSIVE_STEPS if steps is None else steps
    total = D(0)
    for first, end, multiplier in steps:
        lower = D(first)
        upper = D(n) if end is None else min(D(n), D(end))
        total += max(D(0), upper - lower) * D(multiplier)
    return total


def property_size_coefficient(n):
    if n < 0:
        raise ValueError("Negative resident count")
    return next(
        D(c)
        for upper, c in (
            (1000, "1"),
            (6000, "1.4"),
            (10000, "1.6"),
            (25000, "2"),
            (50000, "2.5"),
            (n, "3.5"),
        )
        if n <= upper
    )


def national_denominators(rows, *, city_factors=None, progressive_steps=None):
    city_factors = CITY_FACTORS if city_factors is None else city_factors
    progressive_steps = PROGRESSIVE_STEPS if progressive_steps is None else progressive_steps
    residents = sum(x.population for x in rows)
    area = sum(min(x.area, 10 * x.population) for x in rows)
    pupils = sum(x.pupils for x in rows)
    employees = sum(x.employees for x in rows if x.employees is not None)
    others = sum(x.population for x in rows if x.code not in city_factors)
    adjusted = sum(x.population * city_factors.get(x.code, D(1)) for x in rows)
    bands = sum(
        progressive(x.population, progressive_steps)
        for x in rows
        if x.code not in city_factors
    )
    return residents, area, pupils, employees, others, adjusted, bands


def components(
    row,
    denominators,
    *,
    weights=None,
    city_factors=None,
    progressive_steps=None,
):
    weights = WEIGHTS if weights is None else weights
    city_factors = CITY_FACTORS if city_factors is None else city_factors
    progressive_steps = PROGRESSIVE_STEPS if progressive_steps is None else progressive_steps
    population, area, pupils, employees, others, adjusted, bands = denominators
    if population == 0 or area == 0 or pupils == 0 or adjusted == 0 or bands == 0:
        raise ValueError("Zero national RUD denominator")
    if row.employees is not None and employees == 0:
        raise ValueError("Zero national employment denominator")
    factor = city_factors.get(row.code)
    progressive_share = (
        factor * row.population / adjusted
        if factor
        else others * progressive(row.population, progressive_steps) / (adjusted * bands)
    )
    fractions = (
        min(row.area, 10 * row.population) / area,
        row.population / population,
        row.pupils / pupils,
        progressive_share,
    )
    result = {
        k: 100 * fraction * weight
        for k, fraction, weight in zip(
            ("area", "population", "pupils", "progressive"), fractions, weights, strict=True
        )
    }
    return {
        **result,
        "main_pct": sum(result.values()),
        "employment_pct": None if row.employees is None else 100 * row.employees / employees,
    }


def source_path(raw, entry):
    obj = raw / "sha256" / entry["sha256"]
    if checksum(obj) != entry["sha256"]:
        raise ValueError(f"Incorrect source bytes: {obj}")
    return obj


def annex_records(rows, note=None):
    records = {}
    for cells in rows:
        if cells and str(cells[0]).upper().startswith("POZN"):
            if note is None:
                note = number(str(cells[1]).split("činí", 1)[1])
            continue
        if len(cells) < 11:
            continue
        code = str(cells[3]).replace("\u00a0", "").replace(" ", "").strip()
        if len(code) != 6 or not code.isdigit():
            continue
        if code in records:
            raise ValueError(f"Duplicate municipality {code}")
        records[code] = AnnexRow(
            code,
            number(cells[4]),
            number(cells[5]),
            number(cells[6]),
            number(cells[9]) if str(cells[9]).strip() else None,
            number(cells[8]),
            number(cells[10]) if str(cells[10]).strip() else None,
        )
    if note is None or not records:
        raise ValueError("Incomplete RUD annex")
    validate_annex_inputs(records)
    return records, note


def reconciliation(
    rows,
    expected_progressive,
    *,
    weights=None,
    city_factors=None,
    progressive_steps=None,
):
    validate_annex_inputs(rows)
    d = national_denominators(
        list(rows.values()),
        city_factors=city_factors,
        progressive_steps=progressive_steps,
    )
    expected = D("0.00000101")
    main_error = D(0)
    employment_error = D(0)
    shares = D(0)
    for row in rows.values():
        actual = components(
            row,
            d,
            weights=weights,
            city_factors=city_factors,
            progressive_steps=progressive_steps,
        )
        shares += actual["main_pct"]
        main_error = max(main_error, abs(round(actual["main_pct"], 6) - row.share_pct))
        if row.employment_share_pct is not None and actual["employment_pct"] is not None:
            employment_error = max(
                employment_error, abs(round(actual["employment_pct"], 6) - row.employment_share_pct)
            )
    if (
        main_error > expected
        or employment_error > expected
        or abs(d[-1] - expected_progressive) > D("0.00001")
    ):
        raise ValueError(f"Published shares differ: {main_error}, {employment_error}")
    return {
        "municipalities": len(rows),
        "national_population": d[0],
        "counted_area_ha": d[1],
        "weighted_pupils": d[2],
        "employment_denominator": d[3],
        "progressive_denominator": d[-1],
        "recomputed_shares_sum_pct": shares,
        "max_main_error_pct_points": main_error,
        "max_employee_error_pct_points": employment_error,
    }


class _XhtmlTableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        elif tag in ("td", "th"):
            self.cell = []
        elif tag == "br" and self.cell is not None:
            self.cell.append(" ")

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = None

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)


def _html_text(value):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", value)).split())


def read_esbirka_decree(path):
    """Parse the official e-Sbírka informative JSON and its annex table."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    fragments = data.get("fragmenty") or []
    tables = []
    texts = []
    for fragment in fragments:
        xhtml = fragment.get("xhtml") or ""
        texts.append(_html_text(xhtml))
        if "<table" in xhtml:
            parser = _XhtmlTableParser()
            parser.feed(xhtml)
            tables.append(parser.rows)
    if not tables:
        raise ValueError("RUD decree JSON contains no annex table")
    table = max(tables, key=len)
    if len(table) < 2:
        raise ValueError("RUD decree annex table is unexpectedly small")
    header = table[0]
    note = None
    for text in texts:
        if "POZN" in text or "Pozn" in text:
            match = re.search(r"činí\s+([0-9][0-9\s\u00a0]*,[0-9]+)", text)
            if match:
                note = number(match.group(1))
                break
    if note is None:
        raise ValueError("RUD decree JSON lacks the progressive total note")
    records, note = annex_records(table[1:], note=note)
    full_text = " ".join(texts)
    effective_from = None
    match = re.search(
        r"nabývá účinnosti dnem\s+(\d{1,2})\.\s*([^\s]+)\s+(\d{4})", full_text
    )
    if match:
        months = {
            "ledna": 1, "února": 2, "března": 3, "dubna": 4, "května": 5,
            "června": 6, "července": 7, "srpna": 8, "září": 9, "října": 10,
            "listopadu": 11, "prosince": 12,
        }
        month = months.get(match.group(2).strip().lower())
        if month is not None:
            effective_from = date(int(match.group(3)), month, int(match.group(1)))
    total_other = None
    for text in texts:
        if "Celkové procento" in text:
            match = re.search(r"činí\s+([0-9][0-9\s\u00a0]*,[0-9]+)\s*%", text)
            if match:
                total_other = number(match.group(1))
                break
    metadata = data.get("metadata") or {}
    year_match = re.search(r"pro rok\s+([0-9]{4})", full_text)
    repealed = []
    for text in texts:
        if "se zrušuje" not in text:
            continue
        repealed.extend(re.findall(r"Vyhláška č\.\s*([0-9]+/[0-9]{4})\s*Sb\.", text))
    dates = reference_dates_from_header(header, allow_missing_pupils=True)
    reference_dates = {
        "population": dates["population_reference_date"],
        "area": dates["area_reference_date"],
        "pupils": dates["pupils_reference_date"],
        "employees": dates["employees_reference_date"],
    }
    return {
        "records": records,
        "note": note,
        "header": header,
        "reference_dates": reference_dates,
        "predpis_cislo": metadata.get("predpisCislo"),
        "castka_cislo": metadata.get("castkaCislo"),
        "decree_year": int(year_match.group(1)) if year_match else None,
        "effective_from": effective_from.isoformat() if effective_from else None,
        "total_other_municipalities_share_pct": total_other,
        "repealed_decrees": sorted(set(repealed)),
    }


_CZECH_MONTHS = {
    "leden": 1, "ledna": 1, "lednu": 1,
    "únor": 2, "února": 2, "únoru": 2,
    "březen": 3, "března": 3, "březnu": 3,
    "duben": 4, "dubna": 4, "dubnu": 4,
    "květen": 5, "května": 5, "květnu": 5,
    "červen": 6, "června": 6, "červnu": 6,
    "červenec": 7, "července": 7, "červenci": 7,
    "srpen": 8, "srpna": 8, "srpnu": 8,
    "září": 9,
    "říjen": 10, "října": 10, "říjnu": 10,
    "listopad": 11, "listopadu": 11,
    "prosinec": 12, "prosince": 12, "prosinci": 12,
}


def parse_czech_date(text):
    if not text:
        return None
    text = " ".join(str(text).split())
    match = re.search(r"k\s+(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})", text)
    if match:
        return date(int(match.group(3)), int(match.group(2)), int(match.group(1)))
    match = re.search(r"k\s+(\d{1,2})\.\s*([A-Za-zÁ-ž]+)\s+(\d{4})", text)
    if match and match.group(2).lower() in _CZECH_MONTHS:
        return date(int(match.group(3)), _CZECH_MONTHS[match.group(2).lower()], int(match.group(1)))
    return None


def reference_dates_from_header(header, *, allow_missing_pupils=False):
    def find(cell, label, optional=False):
        value = parse_czech_date(cell)
        if value is None and not optional:
            raise ValueError(f"Missing reference date in RUD annex heading: {label}")
        return value

    cells = list(header) + [""] * max(0, 11 - len(header))
    return {
        "population_reference_date": find(cells[4], "population"),
        "area_reference_date": find(cells[5], "area"),
        "pupils_reference_date": find(
            cells[6], "pupils", optional=allow_missing_pupils
        ),
        "employees_reference_date": find(cells[9], "employees"),
    }


def reference_dates_from_annex_rows(rows):
    """Find reference dates in an official spread-sheet annex header block."""
    header_rows = []
    for row in rows:
        if any(
            isinstance(cell, str) and re.fullmatch(r"[0-9]{6}", cell.strip())
            for cell in row[3:4]
        ):
            break
        header_rows.append(row)
        if len(header_rows) > 20:
            break
    columns = {}
    for keyword, key in (
        ("obyvatel", "population"),
        ("výměra", "area"),
        ("dětí", "pupils"),
        ("žák", "pupils"),
        ("zaměstnanc", "employees"),
    ):
        for r, row in enumerate(header_rows):
            for c, cell in enumerate(row):
                text = " ".join(str(cell).split()).lower()
                if keyword in text and key not in columns:
                    columns[key] = (r, c)
                    break
            if key in columns:
                break
    result = {}
    for key in ("population", "area", "pupils", "employees"):
        value = None
        if key in columns:
            r0, c0 = columns[key]
            for row in header_rows[r0:]:
                if c0 < len(row):
                    value = parse_czech_date(row[c0])
                    if value is not None:
                        break
        result[f"{key}_reference_date"] = value
    return result


def progressive_bracket(n, steps=None):
    steps = PROGRESSIVE_STEPS if steps is None else steps
    n = D(n)
    for index, (first, end, _multiplier) in enumerate(steps):
        if n >= D(first) and (end is None or n < D(end)):
            return index
    raise ValueError(f"Population {n} is outside progressive brackets")


def population_sensitivity(
    row,
    rows,
    delta,
    *,
    weights=None,
    city_factors=None,
    progressive_steps=None,
    raw_area_options=None,
    raw_area=None,
    main_tax_pool_czk=None,
    tax_transfer_pool=None,
):
    """Exact or explicitly bounded partial finite difference for a population change.

    Annex area is the legally counted area, not raw cadastral area. If the cap
    binds, raw cadastral area must come from a validated official source; when
    unavailable or ambiguous, positive scenarios return bounded sensitivities and
    are never labelled exact.
    """
    if main_tax_pool_czk is None:
        main_tax_pool_czk = tax_transfer_pool
    if raw_area is not None and raw_area_options is None:
        raw_area_options = [raw_area]
    baseline_rows = list(rows.values()) if isinstance(rows, dict) else list(rows)
    weights = WEIGHTS if weights is None else weights
    city_factors = CITY_FACTORS if city_factors is None else city_factors
    progressive_steps = PROGRESSIVE_STEPS if progressive_steps is None else progressive_steps
    validate_annex_inputs([row])
    baseline_denominators = national_denominators(
        baseline_rows,
        city_factors=city_factors,
        progressive_steps=progressive_steps,
    )
    baseline = components(
        row,
        baseline_denominators,
        weights=weights,
        city_factors=city_factors,
        progressive_steps=progressive_steps,
    )
    new_population = row.population + D(delta)
    if new_population < 0:
        raise ValueError("Counterfactual population cannot be negative")
    cap = D(10) * row.population
    new_cap = D(10) * new_population
    raw_options = []
    if raw_area_options is not None:
        for value in raw_area_options:
            value = D(value)
            if not value.is_finite() or value < 0:
                continue
            if abs(min(value, cap) - row.area) <= D("0.00011"):
                raw_options.append(value)
    if row.area < cap:
        raw_low = raw_high = row.area
        raw_status = (
            "official_cadastral_area_equals_uncapped_annex_counted"
            if raw_options
            else "inferred_uncapped_annex_counted_equals_raw"
        )
        raw_source_matches_baseline = bool(raw_options) if raw_area_options else None
    elif row.area == cap:
        if raw_options:
            raw_low, raw_high = min(raw_options), max(raw_options)
            raw_status = (
                "official_cadastral_area"
                if raw_low == raw_high
                else "official_cadastral_area_range"
            )
            raw_source_matches_baseline = True
        else:
            raw_low = raw_high = None
            raw_status = "unavailable_or_unvalidated_on_cap"
            raw_source_matches_baseline = False if raw_area_options else None
    else:
        raise ValueError("Counted area exceeds 10 ha per resident")

    def evaluate(new_area):
        new_row = replace(row, population=new_population, area=new_area)
        counterfactual_rows = [
            new_row if item.code == row.code else item for item in baseline_rows
        ]
        counterfactual_denominators = national_denominators(
            counterfactual_rows,
            city_factors=city_factors,
            progressive_steps=progressive_steps,
        )
        counterfactual = components(
            new_row,
            counterfactual_denominators,
            weights=weights,
            city_factors=city_factors,
            progressive_steps=progressive_steps,
        )
        share_delta = counterfactual["main_pct"] - baseline["main_pct"]
        return {
            "new_area": new_area,
            "share_delta": share_delta,
            "modelled_delta": None
            if main_tax_pool_czk is None
            else share_delta * D(main_tax_pool_czk) / D(100),
            "components": counterfactual,
        }

    if raw_low is not None:
        area_low = min(raw_low, new_cap)
        area_high = min(raw_high, new_cap)
    elif delta > 0:
        area_low, area_high = row.area, new_cap
    else:
        area_low = area_high = new_cap
    low = evaluate(area_low)
    high = evaluate(area_high)
    exact = area_low == area_high
    bracket_changed = progressive_bracket(
        row.population, progressive_steps
    ) != progressive_bracket(new_population, progressive_steps)
    baseline_area = row.area
    counted_area_changed_low = area_low != baseline_area
    counted_area_changed_high = area_high != baseline_area
    result = {
        "delta_population": D(delta),
        "baseline_population": row.population,
        "counterfactual_population": new_population,
        "baseline_share_main_pct": baseline["main_pct"],
        "baseline_progressive_units": progressive(row.population, progressive_steps),
        "counterfactual_progressive_units": progressive(new_population, progressive_steps),
        "baseline_progressive_bracket": progressive_bracket(row.population, progressive_steps),
        "counterfactual_progressive_bracket": progressive_bracket(
            new_population, progressive_steps
        ),
        "progressive_bracket_changed": bracket_changed,
        "baseline_counted_area_ha": baseline_area,
        "baseline_area_is_capped": row.area == cap,
        "raw_area_status": raw_status,
        "raw_area_source_matches_baseline": raw_source_matches_baseline,
        "is_exact": exact,
        "counterfactual_counted_area_ha_lower": area_low,
        "counterfactual_counted_area_ha_upper": area_high,
        "counted_area_changed_lower": counted_area_changed_low,
        "counted_area_changed_upper": counted_area_changed_high,
        "share_delta_pct_points_lower": low["share_delta"],
        "share_delta_pct_points_upper": high["share_delta"],
        "modelled_revenue_delta_czk_lower": low["modelled_delta"],
        "modelled_revenue_delta_czk_upper": high["modelled_delta"],
    }
    if raw_low is not None:
        result["raw_area_ha"] = raw_low if raw_low == raw_high else None
        result["raw_area_lower_ha"] = raw_low
        result["raw_area_upper_ha"] = raw_high
    else:
        result["raw_area_ha"] = None
        result["raw_area_lower_ha"] = cap if delta > 0 else None
        result["raw_area_upper_ha"] = None
    if exact:
        result.update(
            {
                "counterfactual_share_main_pct": low["components"]["main_pct"],
                "share_delta_pct_points": low["share_delta"],
                "modelled_revenue_delta_czk": low["modelled_delta"],
                "counterfactual_counted_area_ha": area_low,
                "counted_area_changed": counted_area_changed_low,
                "status": Value.EXACT,
            }
        )
    else:
        result.update(
            {
                "counterfactual_share_main_pct": None,
                "share_delta_pct_points": None,
                "modelled_revenue_delta_czk": None,
                "counterfactual_counted_area_ha": None,
                "counted_area_changed": counted_area_changed_low or counted_area_changed_high,
                "status": Value.UNCERTAIN_RAW_AREA,
            }
        )
    return result


def observed_tax_revenue(
    raw,
    manifest,
    year,
    ico,
    *,
    municipality_code=None,
    entity_id=None,
):
    """Delegate to the validated finance ingestion path; legacy unvalidated mode is rejected."""
    if municipality_code is None or entity_id is None:
        from municipal_framework.cz import rud_observed

        return rud_observed.empty_observed(
            Value.REJECTED,
            "validated_finance_entity_required: pass municipality_code and entity_id",
        )
    from municipal_framework.cz import rud_observed

    name = f"monitor_finm_{year}"
    if name not in manifest:
        return rud_observed.empty_observed(Value.UNAVAILABLE, "monitor_finm_source_unavailable")
    return rud_observed.observed_tax_revenue(
        source_path(raw, manifest[name]),
        year,
        municipality_code,
        entity_id,
        ico,
    )
