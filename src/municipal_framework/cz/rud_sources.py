"""Official-source acquisition and parsing for Czech municipal tax sharing (RUD)."""

import csv
import hashlib
import html
import json
import logging
import re
import tempfile
import time
import xml.etree.ElementTree as ET
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from importlib.resources import files
from pathlib import Path
from urllib.request import Request, urlopen
from zipfile import ZipFile

import duckdb
import xlrd

from municipal_framework.cz import demography_sources, finance_sources
from municipal_framework.domain_statuses import TaxBaseComparison
from municipal_framework.ingest import checksum, restore

logging.getLogger("pypdf").setLevel(logging.ERROR)
LOG = logging.getLogger(__name__)
ESBIRKA_BASE = "https://e-sbirka.gov.cz"
DECREE_POLL_ATTEMPTS = 120
POLL_SLEEP_SECONDS = 0.5
USER_AGENT = "Mozilla/5.0 (compatible; MunicipalDevelopmentFramework/0.2)"


def _source_schema():
    return json.loads(
        files("municipal_framework")
        .joinpath("schemas/cz-rud-sources.json")
        .read_text(encoding="utf-8")
    )


def catalogue(years):
    """Return the static RUD source inventory, reusing finance source definitions."""
    years = sorted(set(years))
    base = finance_sources.catalogue(years[0] if years else 2024, years[-1] if years else 2024)
    keys = ["municipal_territories", "monitor_ucjed", "csu_population"]
    keys.extend(f"monitor_finm_{year}" for year in years)
    sources = {key: base[key] for key in keys}
    sources.update(_source_schema()["sources"])
    return sources


def decree_pin_name(entry):
    return f"rud_decree_{int(entry['sb_number'])}_{int(entry['sb_year'])}"


def decree_spec(entry):
    year = int(
        entry.get(
            "allocation_year",
            entry.get("reference_year", entry.get("annex_year", entry["sb_year"])),
        )
    )
    number = int(entry["sb_number"])
    return {
        "provider": "Office of the Government of the Czech Republic - e-Sbírka",
        "url": f"{ESBIRKA_BASE}/sbr-externi/castky/sb/{int(entry['sb_year'])}/{number}",
        "documentation": f"{ESBIRKA_BASE}/",
        "reference_period": [year, year],
        "revision_status": (
            "Official informative JSON of the consolidated decree text and annex, "
            "pinned on retrieval from e-Sbírka"
        ),
        "limitations": (
            "The official informative JSON is an official reproduction of the decree "
            "and its annex. Earlier annual decrees may not be exposed through the "
            "public e-Sbírka API; absent official documents are not reconstructed."
        ),
        "decree_number": str(entry["decree_number"]),
    }


def acquire_static(sources, cache, *, offline=False, refresh=False):
    return demography_sources.acquire(sources, cache, offline=offline, refresh=refresh)


def _request_bytes(url, *, accept=None):
    headers = {"User-Agent": USER_AGENT}
    if accept:
        headers["Accept"] = accept
    request = Request(url, headers=headers)
    try:
        with urlopen(request, timeout=120) as response:
            content_type = response.headers.get_content_type()
            if content_type == "text/html":
                raise ValueError(f"Received HTML from {response.url}")
            data = response.read()
            resolved_url = response.url
    except OSError as error:
        raise RuntimeError(f"Could not download {url}: {error}") from error
    if not data:
        raise ValueError(f"Empty official response from {url}")
    return data, resolved_url


def _request_json(url):
    data, _resolved = _request_bytes(url, accept="application/json")
    try:
        return json.loads(data)
    except json.JSONDecodeError as error:
        raise ValueError(f"Official response from {url} is not valid JSON") from error


def _object_path(cache, data):
    digest = hashlib.sha256(data).hexdigest()
    objects = cache / "sha256"
    objects.mkdir(parents=True, exist_ok=True)
    destination = objects / digest
    if destination.exists():
        if checksum(destination) != digest:
            raise ValueError(f"Corrupt existing object {digest}")
        return digest, destination
    with tempfile.TemporaryDirectory(dir=objects) as tmp:
        candidate = Path(tmp) / "download"
        candidate.write_bytes(data)
        candidate.chmod(0o444)
        try:
            destination.hardlink_to(candidate)
        except FileExistsError:
            if checksum(destination) != digest:
                raise ValueError(f"Corrupt existing object {digest}") from None
    return digest, destination


def _download_decree(spec):
    meta = _request_json(spec["url"])
    try:
        document_id = meta["pravneZavazneZneni"]["odkazPdfVcetneUplnychZneni"][
            "dokumentId"
        ]
    except (KeyError, TypeError) as error:
        raise ValueError("e-Sbírka metadata lacks a document identifier") from error
    request = _request_json(
        f"{ESBIRKA_BASE}/sbr-externi/stahni/informativni-zneni/{document_id}/JSON"
    )
    request_id = request.get("pozadavekId")
    if request_id is None:
        raise ValueError("e-Sbírka informative-JSON request was not accepted")
    file_id = None
    for attempt in range(DECREE_POLL_ATTEMPTS):
        state = _request_json(
            f"{ESBIRKA_BASE}/souborove-sluzby/verejne-pozadavky-dokumenty/"
            f"pozadavky/{request_id}"
        )
        status = state.get("stav")
        if status == "OK":
            file_id = state.get("id") or state.get("souborId")
            if file_id is None:
                raise ValueError("e-Sbírka request finished without a file identifier")
            break
        if status not in {"PROBIHA", "CEKA", "WAIT", "PENDING"}:
            raise RuntimeError(f"e-Sbírka informative-JSON request failed: {status}")
        if attempt + 1 < DECREE_POLL_ATTEMPTS:
            time.sleep(POLL_SLEEP_SECONDS)
    if file_id is None:
        raise RuntimeError("e-Sbírka informative-JSON request timed out")
    data, resolved_url = _request_bytes(
        f"{ESBIRKA_BASE}/souborove-sluzby/soubory/{file_id}", accept="application/json"
    )
    try:
        document = json.loads(data)
    except json.JSONDecodeError as error:
        raise ValueError("e-Sbírka informative JSON is not valid JSON") from error
    if not document.get("fragmenty"):
        raise ValueError("e-Sbírka informative JSON contains no fragments")
    return data, {
        "metadata_url": spec["url"],
        "resolved_url": resolved_url,
        "esbirka_document_id": document_id,
        "request_id": request_id,
        "file_id": file_id,
    }


def _acquire_decree(entry, cache, *, offline=False, refresh=False):
    name = decree_pin_name(entry)
    spec = decree_spec(entry)
    config = {"sources": {name: spec}}
    pin = cache / "pins" / f"{name}.json"
    if pin.is_file() and not refresh:
        try:
            record, paths = restore(config, cache, pin)
            return record[name], paths[name], None
        except (ValueError, KeyError, OSError) as error:
            if offline:
                return None, None, str(error)
    if offline:
        return None, None, "Source has no verified cached object"
    try:
        LOG.info("Stahuji %s (%s)", name, entry["decree_number"])
        data, details = _download_decree(spec)
        digest, path = _object_path(cache, data)
        record = {
            name: {
                **spec,
                "sha256": digest,
                "downloaded_at": datetime.now(UTC).isoformat(),
                **details,
            }
        }
        demography_sources.write_json(pin, record)
        restored, paths = restore(config, cache, pin)
        LOG.info("Ověřen a uložen %s", name)
        return restored[name], paths[name], None
    except (RuntimeError, ValueError, OSError) as error:
        return None, None, str(error)


def acquire_decrees(entries, cache, *, offline=False, refresh=False):
    paths, manifest, missing = {}, {}, {}
    for entry in entries:
        if entry.get("source_adapter", "esbirka") != "esbirka":
            continue
        name = decree_pin_name(entry)
        record, path, error = _acquire_decree(
            entry, cache, offline=offline, refresh=refresh
        )
        if error is None:
            manifest[name] = record
            paths[name] = path
        else:
            missing[name] = error
    return paths, manifest, missing


def load_cadastral_area_table(path, years):
    """Read RSO03A total municipal area in hectares for requested reference years."""
    wanted = sorted(set(int(year) for year in years))
    if not wanted:
        return {}
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        header = next(csv.reader(stream))
    columns = {name: "VARCHAR" for name in header}
    year_list = ",".join(f"'{year}'" for year in wanted)
    query = (
        """SELECT "Roky", "Uz45.OBEC", "Hodnota" FROM read_csv(?, delim=',', """
        """header=true, columns=?, quote='"') WHERE "IndicatorType" = '4582' """
        f"""AND "typp" = '0' AND "Roky" IN ({year_list})"""
    )
    connection = duckdb.connect()
    try:
        rows = connection.execute(query, [str(path), columns]).fetchall()
    finally:
        connection.close()
    values = {}
    for raw_year, raw_code, raw_value in rows:
        code = str(raw_code or "").strip()
        if len(code) != 6 or not code.isdigit():
            continue
        if raw_year is None or raw_value is None:
            raise ValueError("Missing value in ČSÚ cadastral-area source")
        year = int(raw_year)
        try:
            value = Decimal(str(raw_value).replace(",", "."))
        except InvalidOperation as error:
            raise ValueError(f"Invalid cadastral area for {code}/{year}: {raw_value!r}") from error
        if not value.is_finite() or value < 0:
            raise ValueError(f"Invalid cadastral area for {code}/{year}: {value}")
        by_year = values.setdefault(year, {})
        if code in by_year and by_year[code] != value:
            raise ValueError(f"Conflicting cadastral areas for {code}/{year}")
        by_year[code] = value
    return values


_TAX_CATEGORY_LABELS = {
    "dph": "DPH celkem *)",
    "dpfo_wage": "Daň z příjmů FO ze závislé činnosti",
    "dpfo_withholding": "Daň z příjmů srážkou dle zvláštní sazby",
    "dpfo_return": "Daň z příjmů FO z přiznání",
    "dppo_return": "Daň z příjmů PO z přiznání",
}


def _normalize_label(value):
    return " ".join(str(value).replace("\u00a0", " ").split())


def load_fa_tax_collections(path):
    """Read official national gross tax collections by revenue category (million CZK)."""
    try:
        workbook = xlrd.open_workbook(str(path))
    except Exception as error:  # xlrd exposes several format errors
        raise ValueError(f"Unreadable FA tax-collection workbook: {error}") from error
    if workbook.nsheets != 1:
        raise ValueError("Unexpected FA tax-collection workbook sheet count")
    sheet = workbook.sheet_by_index(0)
    year_row = None
    for r in range(min(sheet.nrows, 20)):
        values = sheet.row_values(r)
        if any(_normalize_label(value) == "D R U H   P Ř Í J M U" for value in values):
            year_row = r
            break
    if year_row is None:
        for r in range(min(sheet.nrows, 20)):
            values = sheet.row_values(r)
            if any(
                _normalize_label(value).upper() == "DRUH PŘÍJMU"
                or "D R U H" in _normalize_label(value)
                for value in values
            ):
                year_row = r
                break
    if year_row is None:
        raise ValueError("FA tax-collection workbook lacks revenue-type header row")
    years = {}
    for c in range(sheet.ncols):
        value = sheet.cell_value(year_row, c)
        if isinstance(value, float) and value.is_integer() and 1993 <= value <= 2100:
            years[int(value)] = c
    if not years:
        raise ValueError("FA tax-collection workbook lacks year columns")
    labels = {}
    for r in range(year_row + 1, sheet.nrows):
        label = _normalize_label(sheet.cell_value(r, 1))
        if label:
            labels[label] = r
    normalized_lookup = {}
    for label in labels:
        normalized_lookup.setdefault(_normalize_label(label).casefold(), label)
    resolved = {}
    for key, expected in _TAX_CATEGORY_LABELS.items():
        match = normalized_lookup.get(_normalize_label(expected).casefold())
        if match is None:
            raise ValueError(f"FA tax-collection workbook lacks category {expected!r}")
        resolved[key] = match
    result = {}
    for year, column in sorted(years.items()):
        categories = {}
        for key, label in resolved.items():
            raw_value = sheet.cell_value(labels[label], column)
            if raw_value in ("", None):
                raise ValueError(f"Missing FA tax value {label!r} for {year}")
            try:
                value = Decimal(str(raw_value))
            except InvalidOperation as error:
                raise ValueError(f"Invalid FA tax value for {year}: {raw_value!r}") from error
            if not value.is_finite():
                raise ValueError(f"Non-finite FA tax value for {year}")
            categories[key] = value
        excluded = {}
        for label_text in (
            "Daň z nemovitých věcí",
            "Daň z neočekávaných zisků",
            "Daň silniční",
            "Odvod z nadměrných příjmů",
        ):
            match = normalized_lookup.get(_normalize_label(label_text).casefold())
            if match is not None:
                raw_value = sheet.cell_value(labels[match], column)
                if raw_value not in ("", None):
                    excluded[label_text] = Decimal(str(raw_value))
        main_base = sum(
            categories[key] for key in _TAX_CATEGORY_LABELS
        )
        result[year] = {
            "year": year,
            "reported_unit": "million CZK",
            "categories_million_czk": categories,
            "main_base_million_czk": main_base,
            "employment_base_million_czk": categories["dpfo_wage"],
            "excluded_categories_million_czk": excluded,
            "included_labels": _TAX_CATEGORY_LABELS,
            "notes": (
                "DPFO z přiznání includes both regular self-assessed tax and the "
                "flat-rate tax category; both are multiplied by the same statutory "
                "rate in Act 243/2000 (items e and i) and are included once. "
                "Property tax, windfall tax and other non-main taxes/levies are "
                "excluded from the main and employment bases."
            ),
        }
    return result


def _xlsx_column_index(reference):
    match = re.match(r"([A-Z]+)", reference)
    if not match:
        raise ValueError(f"Invalid XLSX cell reference {reference!r}")
    index = 0
    for char in match.group(1):
        index = index * 26 + ord(char) - 64
    return index - 1


def read_xlsx_rows(path):
    """Minimal standard-library XLSX reader returning sheet rows as text."""
    namespace = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    relationships = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    with ZipFile(path) as archive:
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            for item in root.findall(f"{{{namespace}}}si"):
                shared.append(
                    "".join(node.text or "" for node in item.iter(f"{{{namespace}}}t"))
                )
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        rels = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        relative = {node.get("Id"): node.get("Target") for node in rels}
        sheets = []
        for sheet in workbook.find(f"{{{namespace}}}sheets"):
            target = relative[sheet.get(f"{{{relationships}}}id")]
            if not target.startswith("xl/"):
                target = "xl/" + target.lstrip("/")
            root = ET.fromstring(archive.read(target))
            rows = []
            for row in root.findall(f".//{{{namespace}}}sheetData/{{{namespace}}}row"):
                cells = {}
                for cell in row.findall(f"{{{namespace}}}c"):
                    ref = cell.get("r")
                    cell_type = cell.get("t")
                    value = cell.find(f"{{{namespace}}}v")
                    inline = cell.find(f"{{{namespace}}}is")
                    if cell_type == "s" and value is not None:
                        text = shared[int(value.text)]
                    elif cell_type == "inlineStr" and inline is not None:
                        text = "".join(
                            item.text or ""
                            for item in inline.iter(f"{{{namespace}}}t")
                        )
                    elif value is not None:
                        text = value.text
                    else:
                        text = ""
                    cells[_xlsx_column_index(ref)] = text
                width = max(cells) + 1 if cells else 0
                rows.append([cells.get(index, "") for index in range(width)])
            sheets.append((sheet.get("name"), rows))
        return sheets


def read_annex_xlsx(path):
    """Parse an official MF decree annex XLSX into annex records and header dates."""
    sheets = read_xlsx_rows(path)
    if not sheets:
        raise ValueError("MF annex workbook contains no sheets")
    _name, rows = max(sheets, key=lambda item: len(item[1]))
    from municipal_framework.cz import rud_rules

    records, note = rud_rules.annex_records(rows)
    for record_code, record in list(records.items()):
        records[record_code] = rud_rules.AnnexRow(
            code=record.code,
            population=record.population,
            area=record.area.quantize(Decimal("0.0001")),
            pupils=record.pupils,
            employees=record.employees,
            share_pct=record.share_pct.quantize(Decimal("0.000001")),
            employment_share_pct=(
                None
                if record.employment_share_pct is None
                else record.employment_share_pct.quantize(Decimal("0.000001"))
            ),
        )
    raw_dates = rud_rules.reference_dates_from_annex_rows(rows)
    reference_dates = {
        "population": raw_dates["population_reference_date"],
        "area": raw_dates["area_reference_date"],
        "pupils": raw_dates["pupils_reference_date"],
        "employees": raw_dates["employees_reference_date"],
    }
    if any(
        reference_dates[key] is None
        for key in ("population", "area", "employees")
    ):
        raise ValueError(f"Incomplete reference dates in MF annex: {reference_dates}")
    joined = " ".join(" ".join(str(cell) for cell in row) for row in rows[:20])
    note_match = None
    for row in rows[-20:]:
        text = " ".join(str(cell) for cell in row)
        if "pro rok" in text:
            note_match = re.search(r"pro rok\s+([0-9]{4})", text)
    if note_match is None:
        all_text = " ".join(" ".join(str(cell) for cell in row) for row in rows)
        note_match = re.search(r"pro rok\s+([0-9]{4})", all_text)
    return {
        "records": records,
        "note": note,
        "reference_dates": reference_dates,
        "decree_year": int(note_match.group(1)) if note_match else None,
        "header_text": joined,
    }


def _html_text(path):
    raw = Path(path).read_text(encoding="utf-8", errors="replace")
    stripped = re.sub(
        r"<script.*?</script>|<style.*?</style>", " ", raw, flags=re.S | re.I
    )
    stripped = re.sub(r"<[^>]+>", " ", stripped)
    return " ".join(html.unescape(stripped).split())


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


def _czech_date(day, month, year):
    number = int(day)
    year = int(year)
    if month.isdigit():
        return date(year, int(month), number)
    month_number = _CZECH_MONTHS.get(month.casefold())
    if month_number is None:
        raise ValueError(f"Unknown Czech month {month!r}")
    return date(year, month_number, number)


def _pdf_text(path):
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    return " ".join(
        " ".join((page.extract_text() or "").split()) for page in reader.pages
    )


def parse_mf_decree_html(path):
    """Extract official MF decree metadata and text facts from PDF or HTML."""
    with Path(path).open("rb") as stream:
        magic = stream.read(5)
    if magic == b"%PDF-":
        text = _pdf_text(path)
    else:
        text = _html_text(path)
    title_match = re.search(
        r"\b([0-9]{1,4})\s+VYHLÁŠKA\s+ze dne\s+[0-9]{1,2}\.\s*\w+\s+([0-9]{4})",
        text,
        flags=re.I,
    )
    number_match = re.search(r"Vyhláška č\.\s*([0-9]+/[0-9]{4})\s*Sb\.", text)
    if title_match:
        decree_number = f"{title_match.group(1)}/{title_match.group(2)} Sb."
    elif number_match:
        decree_number = f"{number_match.group(1)} Sb."
    else:
        raise ValueError("MF decree document lacks decree number")
    total_match = re.search(
        r"Celkové procento.{0,800}?činí\s+([0-9\s\u00a0]+,[0-9]+)\s*%", text
    )
    if not total_match:
        raise ValueError("MF decree page lacks total other-municipalities percentage")
    effective_match = re.search(
        r"Tato vyhláška nabývá účinnosti dnem\s+(\d{1,2})\.\s*([^\s]+)\s+(\d{4})",
        text,
    )
    if not effective_match:
        raise ValueError("MF decree page lacks effective date")
    repealed = sorted(
        set(
            re.findall(
                r"Vyhláška č\.\s*([0-9]+/[0-9]{4})\s+Sb\..{0,500}?se zrušuje",
                text,
                flags=re.S,
            )
        )
    )
    return {
        "predpis_cislo": decree_number,
        "effective_from": _czech_date(
            effective_match.group(1), effective_match.group(2), effective_match.group(3)
        ).isoformat(),
        "total_other_municipalities_share_pct": Decimal(
            total_match.group(1)
            .replace("\u00a0", "")
            .replace(" ", "")
            .replace(",", ".")
        ),
        "repealed_decrees": repealed,
        "full_text": text,
    }


def parse_act_document(path):
    """Extract and return key Act 243/2000 provisions from a pinned consolidated text."""
    text = _html_text(path)
    if "243/2000" not in text:
        raise ValueError("Pinned Act document does not identify Act 243/2000")
    section = text[text.find("§ 4 Daňové příjmy rozpočtů obcí") :]
    if not section:
        raise ValueError("Pinned Act document lacks § 4")
    share = re.search(
        r"podíl na\s+([0-9]+,[0-9]+)\s*%\s*z celostátního hrubého výnosu daně "
        r"z přidané hodnoty",
        section,
    )
    employment = re.search(
        r"h\)\s*podíl na\s+([0-9]+,[0-9]+)\s*%\s*z celostátního hrubého "
        r"výnosu daně z příjmů fyzických osob ze závislé činnosti",
        section,
    )
    if not share or not employment:
        raise ValueError("Pinned Act document lacks municipal tax-share rates")
    main_rate = Decimal(share.group(1).replace(",", ".")) / Decimal(100)
    employment_rate = Decimal(employment.group(1).replace(",", ".")) / Decimal(100)
    part_one_end = section.find("(2) Procento")
    part_one = section[:part_one_end] if part_one_end > 0 else section
    category_phrases = {
        "dph": "z celostátního hrubého výnosu daně z přidané hodnoty",
        "dpfo_wage": (
            "z celostátního hrubého výnosu daně z příjmů fyzických osob "
            "ze závislé činnosti"
        ),
        "dpfo_withholding": (
            "z celostátního hrubého výnosu daně z příjmů fyzických osob "
            "vybírané srážkou podle zvláštní sazby"
        ),
        "dpfo_return": (
            "z celostátního hrubého výnosu daně z příjmů fyzických osob s výjimkou"
        ),
        "dppo_return": (
            "z celostátního hrubého výnosu daně z příjmů právnických osob"
        ),
    }
    missing_categories = [
        key for key, phrase in category_phrases.items() if phrase not in part_one
    ]
    if missing_categories:
        raise ValueError(
            f"Pinned Act § 4(1) lacks tax categories: {missing_categories}"
        )
    if "výnos daně z nemovitých věcí" not in part_one:
        raise ValueError("Pinned Act § 4(1) lacks separate property-tax exclusion")
    part_rates = [
        Decimal(value.replace(",", ".")) / Decimal(100)
        for value in re.findall(r"podíl na\s+([0-9]+,[0-9]+)\s*%", part_one)
    ]
    main_rates = [value for value in part_rates if value != employment_rate]
    if len(main_rates) != 6 or len(set(main_rates)) != 1:
        raise ValueError(
            f"Expected six equal main-share tax rates in Act § 4(1): {part_rates}"
        )
    if main_rates[0] != main_rate:
        raise ValueError("Act § 4(1) main tax rate extraction mismatch")
    if sum(1 for value in part_rates if value == employment_rate) != 1:
        raise ValueError("Expected one employment tax rate in Act § 4(1)")
    start = section.find("(2) Procento, kterým se obce s výjimkou")
    end = section.find("(3) Koeficienty postupných přechodů", start)
    if start < 0 or end < 0:
        raise ValueError("Pinned Act document lacks § 4(2) coefficient formula")
    coefficients = re.findall(
        r"koeficientem\s+([0-9]+,[0-9]+)", section[start:end]
    )[:4]
    if len(coefficients) != 4:
        raise ValueError(f"Could not extract four § 4(2) coefficients: {coefficients}")
    cap_match = re.search(
        r"maximálně však výměra\s+([0-9]+)\s*ha na každého obyvatele obce", section
    )
    pupils_match = re.search(
        r"stavu k\s+(\d{1,2})\.\s*(\w+)\s+roku, který bezprostředně předchází "
        r"běžnému roku",
        section,
    )
    employees_match = re.search(
        r"stavu k\s+(\d{1,2})\.\s*(\w+)\s+bezprostředně předcházejícího "
        r"kalendářního roku",
        section,
    )
    if not cap_match or not pupils_match or not employees_match:
        raise ValueError("Pinned Act document lacks cap or reference-day rules")
    transitional = {}
    for key, pattern in (
        ("higher_education_pupils", r"a\)\s*k\s+31\.\s*říjnu (\d{4})"),
        ("pupils", r"b\)\s*k\s+30\.\s*září (\d{4})"),
        ("employees", r"c\)\s*k\s+1\.\s*prosinci (\d{4})"),
        ("other", r"d\)\s*k\s+1\.\s*lednu (\d{4})"),
    ):
        match = re.search(pattern, section)
        if match:
            year = int(match.group(1))
            day, month = {
                "higher_education_pupils": (31, 10),
                "pupils": (30, 9),
                "employees": (1, 12),
                "other": (1, 1),
            }[key]
            transitional[key] = date(year, month, day).isoformat()
    return {
        "act_number": "243/2000",
        "main_tax_share_rate": main_rate,
        "employment_tax_share_rate": employment_rate,
        "included_main_tax_categories": sorted(category_phrases),
        "excluded_property_tax_confirmed": True,
        "weights": dict(
            zip(
                ("area", "population", "pupils", "progressive"),
                (Decimal(value.replace(",", ".")) for value in coefficients),
                strict=True,
            )
        ),
        "cadastral_cap_ha_per_resident": Decimal(cap_match.group(1)),
        "pupils_reference_day": (
            int(pupils_match.group(1)),
            _CZECH_MONTHS[pupils_match.group(2).casefold()],
        ),
        "employees_reference_day": (
            int(employees_match.group(1)),
            _CZECH_MONTHS[employees_match.group(2).casefold()],
        ),
        "transitional_first_decree_dates": transitional,
    }


def document_specs(config):
    """Build pinned-source specifications for Act versions and MF decree documents."""
    specifications = {}
    for act in config["legal_framework"].get("act_versions", []):
        valid_from = act["valid_from"]
        valid_to = act.get("valid_to")
        specifications[act["id"]] = {
            "provider": "Zákony pro lidi (AION CS) - public consolidated legal text",
            "url": act["source_url"],
            "documentation": act.get("official_reference_url", act["source_url"]),
            "reference_period": [
                valid_from.year,
                valid_to.year if valid_to is not None else valid_from.year,
            ],
            "revision_status": (
                "Consolidated historical Act version; exact bytes pinned on retrieval"
            ),
            "limitations": (
                "Public consolidated legal text portal used for extraction and comparison "
                "with curated parameters; official e-Sbírka reference is recorded separately."
            ),
        }
    for regime in config["regimes"]:
        if regime.get("source_adapter") == "mf_html_xlsx":
            number = int(regime["sb_number"])
            year = int(regime["sb_year"])
            suffix = f"{number}_{year}"
            specifications[f"rud_mf_decree_{suffix}"] = {
                "provider": "Ministry of Finance of the Czech Republic",
                "url": regime["decree_url"],
                "documentation": (
                    "https://mf.gov.cz/cs/kontrola-a-regulace/legislativa/"
                    "legislativni-dokumenty"
                ),
                "reference_period": [
                    int(regime["allocation_year"]),
                    int(regime["allocation_year"]),
                ],
                "revision_status": (
                    "Official MF decree document; exact bytes pinned on retrieval"
                ),
                "limitations": (
                    "Fallback official source used where the e-Sbírka API did not expose "
                    "the historical annual decree. Decree PDF/HTML text and annex XLSX "
                    "are parsed and validated."
                ),
            }
            specifications[f"rud_mf_annex_{suffix}"] = {
                "provider": "Ministry of Finance of the Czech Republic",
                "url": regime["annex_url"],
                "documentation": (
                    "https://mf.gov.cz/cs/kontrola-a-regulace/legislativa/"
                    "legislativni-dokumenty"
                ),
                "reference_period": [
                    int(regime["allocation_year"]),
                    int(regime["allocation_year"]),
                ],
                "revision_status": (
                    "Official MF annex workbook; exact bytes pinned on retrieval"
                ),
                "limitations": (
                    "Official annex workbook containing counted areas, pupils, employees "
                    "and published shares; parsed with a standard-library XLSX reader."
                ),
            }
    return specifications


def _download_document(spec):
    request = Request(
        spec["url"],
        headers={
            "User-Agent": USER_AGENT,
            "Accept": (
                "text/html,application/vnd.openxmlformats-officedocument."
                "spreadsheetml.sheet,application/vnd.ms-excel,*/*"
            ),
        },
    )
    try:
        with urlopen(request, timeout=120) as response:
            data = response.read()
            resolved_url = response.url
            content_type = response.headers.get_content_type()
    except OSError as error:
        raise RuntimeError(f"Could not download {spec['url']}: {error}") from error
    if not data:
        raise ValueError(f"Empty download from {spec['url']}")
    if (
        spec["url"].lower().endswith((".xlsx", ".xls"))
        and content_type == "text/html"
    ):
        raise ValueError(f"Expected workbook but received HTML from {resolved_url}")
    return data, resolved_url, content_type


def acquire_documents(specifications, cache, *, offline=False, refresh=False):
    """Acquire and pin Act/HTML and official workbook documents with offline verification."""
    paths, manifest, missing = {}, {}, {}
    for name, spec in specifications.items():
        config = {"sources": {name: spec}}
        pin = cache / "pins" / f"{name}.json"
        record = path = None
        error = None
        if pin.is_file() and not refresh:
            try:
                manifest_obj, restored_paths = restore(config, cache, pin)
                record, path = manifest_obj[name], restored_paths[name]
            except (ValueError, KeyError, OSError) as caught:
                if offline:
                    error = str(caught)
                else:
                    error = None
        if record is None and not offline:
            try:
                data, resolved_url, content_type = _download_document(spec)
                digest, object_path = _object_path(cache, data)
                record_obj = {
                    name: {
                        **spec,
                        "sha256": digest,
                        "downloaded_at": datetime.now(UTC).isoformat(),
                        "resolved_url": resolved_url,
                        "content_type": content_type,
                    }
                }
                demography_sources.write_json(pin, record_obj)
                restored, restored_paths = restore(config, cache, pin)
                record, path = restored[name], restored_paths[name]
            except (RuntimeError, ValueError, OSError) as caught:
                error = str(caught)
        elif record is None and offline:
            error = error or "Source has no verified cached object"
        if error is not None or record is None:
            missing[name] = error or "Source has no verified cached object"
        else:
            manifest[name] = record
            paths[name] = path
    return paths, manifest, missing


_STATUTORY_GROSS_CATEGORY_LABELS = {
    "dph": "DPH",
    "dppo_return": "DPPO",
    "dpfo_wage": "DPFO závislá činnost",
    "dpfo_withholding": "DPFO zvláštní sazba",
    "dpfo_return": "DPFO podávajících přiznání",
}
_STATUTORY_GROSS_HAZARD_LABELS = (
    "Daň z hazardních her",
    "Daň z technických her",
    "Daň z ostatních hazardních her",
    "Daň z ostatních technických her",
)


def _parse_transfer_date(header):
    match = re.search(
        r"inkaso k\s+([0-9]{1,2})\.\s*([0-9]{1,2})\.\s*([0-9]{4})",
        " ".join(str(header).split()),
    )
    if not match:
        return None
    try:
        return date(int(match.group(3)), int(match.group(2)), int(match.group(1)))
    except ValueError:
        return None


def load_fa_statutory_gross_revenue(path):
    """Read official FA statutory gross national tax revenues by category and year."""
    sheets = dict(read_xlsx_rows(path))
    if "T A B U L K Y" not in sheets:
        raise ValueError("FA statutory gross-revenue workbook lacks T A B U L K Y sheet")
    rows = sheets["T A B U L K Y"]
    blocks = {}
    current = None
    for row in rows:
        values = [" ".join(str(cell).split()) for cell in row]
        if (
            values
            and re.fullmatch(r"[0-9]{4}", values[0])
            and all(not value for value in values[1:])
        ):
            current = int(values[0])
            blocks[current] = []
        elif current is not None:
            blocks[current].append(values)
    if not blocks:
        raise ValueError("FA statutory gross-revenue workbook contains no year blocks")
    result = {}
    for year, block in sorted(blocks.items()):
        if not block:
            raise ValueError(f"FA statutory gross-revenue block {year} is empty")
        header = block[0]
        date_columns = [
            (index, _parse_transfer_date(cell))
            for index, cell in enumerate(header)
            if "inkaso k" in cell.casefold()
        ]
        date_columns = [(index, value) for index, value in date_columns if value is not None]
        if not date_columns:
            raise ValueError(f"FA statutory gross-revenue block {year} has no dated columns")
        last_index, last_date = max(date_columns, key=lambda item: (item[1], item[0]))
        labels = {}
        for row in block[1:]:
            if not row or not row[0]:
                continue
            label = _normalize_label(row[0])
            labels[label.casefold()] = row
        categories = {}
        category_dates = {}
        for key, expected in _STATUTORY_GROSS_CATEGORY_LABELS.items():
            row = labels.get(_normalize_label(expected).casefold())
            if row is None:
                raise ValueError(f"FA statutory gross-revenue block {year} lacks {expected!r}")
            if last_index >= len(row) or not str(row[last_index]).strip():
                raise ValueError(
                    f"FA statutory gross-revenue block {year} lacks {expected!r} value"
                )
            raw = row[last_index]
            try:
                value = Decimal(str(raw).replace(" ", "").replace(",", "."))
            except InvalidOperation as error:
                raise ValueError(
                    f"Invalid FA gross revenue for {year} {expected}: {raw!r}"
                ) from error
            if not value.is_finite() or value < 0:
                raise ValueError(f"Invalid FA gross revenue for {year} {expected}: {value}")
            categories[key] = value
            category_dates[key] = last_date
        hazard = {}
        for label in _STATUTORY_GROSS_HAZARD_LABELS:
            row = labels.get(_normalize_label(label).casefold())
            if row is not None and last_index < len(row) and str(row[last_index]).strip():
                raw = row[last_index]
                try:
                    value = Decimal(str(raw).replace(" ", "").replace(",", "."))
                except InvalidOperation:
                    value = None
                if value is not None and value.is_finite():
                    hazard[label] = value
        total_row = labels.get("celkem sdílené daně")
        total_value = None
        if (
            total_row is not None
            and last_index < len(total_row)
            and str(total_row[last_index]).strip()
        ):
            total_value = Decimal(
                str(total_row[last_index]).replace(" ", "").replace(",", ".")
            )
        complete = last_date.month == 12 and last_date.day == 31
        result[year] = {
            "year": year,
            "complete": complete,
            "last_observed_date": last_date,
            "reported_unit": "CZK",
            "categories_czk": categories,
            "main_base_czk": sum(categories.values()),
            "employment_base_czk": categories["dpfo_wage"],
            "excluded_hazard_taxes_czk": hazard,
            "reported_total_shared_taxes_czk": total_value,
            "notes": (
                "National monthly cumulative statutory gross revenues as of transfer "
                "deadlines. Included RUD main categories are DPH, DPPO, DPFO dependent "
                "activity, DPFO withholding and DPFO returns. Hazard taxes are reported "
                "separately and excluded from the RUD main base under Act 243/2000 § 4(1)."
            ),
        }
    return result


def compare_tax_bases(legacy_million_czk, statutory):
    """Compare legacy annual Inkasa tax collections with statutory gross revenues."""
    rows = []
    complete_statutory_years = sorted(
        int(year) for year, item in statutory.items() if item.get("complete")
    )
    legacy_coverage_years = sorted(int(year) for year in legacy_million_czk)
    compared_years = sorted(
        year for year in complete_statutory_years if year in legacy_million_czk
    )
    missing_statutory_years = sorted(
        set(complete_statutory_years) - set(compared_years)
    )
    for year in compared_years:
        legacy = legacy_million_czk[year]
        current = statutory[year]
        legacy_dppo_plus_withholding = (
            legacy["categories_million_czk"]["dppo_return"]
            + legacy["categories_million_czk"]["dpfo_withholding"]
        ) * Decimal(1_000_000)
        statutory_dppo_plus_withholding = (
            current["categories_czk"]["dppo_return"]
            + current["categories_czk"]["dpfo_withholding"]
        )
        combined_difference = (
            statutory_dppo_plus_withholding - legacy_dppo_plus_withholding
        )
        combined_invariant = abs(combined_difference) <= Decimal("1")
        for key in _STATUTORY_GROSS_CATEGORY_LABELS:
            legacy_value = legacy["categories_million_czk"][key] * Decimal(1_000_000)
            statutory_value = current["categories_czk"][key]
            difference = statutory_value - legacy_value
            ratio = abs(difference) / legacy_value if legacy_value else None
            if abs(difference) <= Decimal("0.01"):
                resolution = "identical"
            elif key == "dph" and ratio is not None and ratio <= Decimal("0.005"):
                resolution = (
                    "statutory_gross_revenue_authoritative_documented_dph_scope_difference"
                )
            elif key in {"dppo_return", "dpfo_withholding"} and combined_invariant:
                resolution = "reclassified_within_invariant_dppo_withholding_sum"
            else:
                resolution = "unresolved_statutory_scope_mismatch"
            rows.append(
                {
                    "year": year,
                    "category": key,
                    "legacy_inkaso_czk": legacy_value,
                    "statutory_gross_revenue_czk": statutory_value,
                    "difference_statutory_minus_legacy_czk": difference,
                    "difference_pct": (
                        difference / legacy_value * Decimal(100)
                        if legacy_value
                        else None
                    ),
                    "resolution": resolution,
                }
            )
        rows.append(
            {
                "year": year,
                "category": "dppo_plus_withholding",
                "legacy_inkaso_czk": legacy_dppo_plus_withholding,
                "statutory_gross_revenue_czk": statutory_dppo_plus_withholding,
                "difference_statutory_minus_legacy_czk": combined_difference,
                "difference_pct": (
                    combined_difference / legacy_dppo_plus_withholding * Decimal(100)
                    if legacy_dppo_plus_withholding
                    else None
                ),
                "resolution": (
                    "combined_category_invariant_to_reclassification"
                    if combined_invariant
                    else "unresolved_combined_invariant_mismatch"
                ),
            }
        )
        hazard = sum(current["excluded_hazard_taxes_czk"].values())
        rows.append(
            {
                "year": year,
                "category": "hazard_taxes_excluded",
                "legacy_inkaso_czk": None,
                "statutory_gross_revenue_czk": hazard,
                "difference_statutory_minus_legacy_czk": None,
                "difference_pct": None,
                "resolution": "excluded_from_act_243_2000_shared_main_pool",
            }
        )
    differences = {}
    for item in rows:
        if item["category"] in _STATUTORY_GROSS_CATEGORY_LABELS and item[
            "legacy_inkaso_czk"
        ]:
            diff = item["difference_statutory_minus_legacy_czk"]
            if abs(diff) > Decimal("0.01"):
                differences.setdefault(item["category"], []).append(item["year"])
    unresolved = [
        item
        for item in rows
        if str(item.get("resolution", "")).startswith("unresolved")
    ]
    if unresolved:
        status = TaxBaseComparison.UNRESOLVED
        resolution = (
            "unresolved tax-base scope mismatch; authoritative statutory gross-revenue "
            "dataset retained but comparison is not verified"
        )
        comparison_checked = True
    elif not complete_statutory_years:
        status = "unavailable_no_complete_statutory_years"
        resolution = (
            "no complete statutory gross-revenue year is available; tax-base comparison "
            "was not checked"
        )
        comparison_checked = False
    elif not compared_years:
        status = "unavailable_no_comparable_years"
        resolution = (
            "no complete statutory year overlaps legacy collection coverage; tax-base "
            "comparison was not checked"
        )
        comparison_checked = False
    elif missing_statutory_years:
        status = TaxBaseComparison.PARTIAL
        resolution = (
            "use_fa_statutory_gross_revenue_categories_as_authoritative; compared only "
            "years present in both datasets; missing statutory years are not verified"
        )
        comparison_checked = True
    else:
        status = TaxBaseComparison.RESOLVED
        resolution = (
            "use_fa_statutory_gross_revenue_categories_as_authoritative; "
            "legacy Inkasa DPH and DPPO/withholding presentation differences are "
            "documented; statutory DPPO+withholding combined sum is invariant and "
            "hazard taxes are excluded from the RUD main pool"
        )
        comparison_checked = True
    return {
        "status": status,
        "comparison_checked": comparison_checked,
        "complete_statutory_years": complete_statutory_years,
        "legacy_coverage_years": legacy_coverage_years,
        "years_compared": compared_years,
        "missing_statutory_years": missing_statutory_years,
        "rows": rows,
        "differences_by_category": differences,
        "resolution": resolution,
        "unresolved_mismatches": unresolved,
    }
