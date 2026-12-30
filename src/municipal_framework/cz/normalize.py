"""Convert published source rows to observations with explicit source keys."""

import csv
import io
import re
import unicodedata
import zipfile
from decimal import Decimal
from pathlib import Path

MOS = ("rok", "kodukaz", "koduzemi", "hodnota")
CODEBOOK = (
    "kodukaz",
    "nazev",
    "mj",
    "platiod",
    "platido",
    "okruh",
    "zdroj",
    "verifikace_csu",
    "metodika",
)
TERRITORIES = ("koduzemi", "uzemi", "platiod", "platido", "okres", "soorp")
HOUSING = (
    "idhod",
    "hodnota",
    "stapro_kod",
    "tb_cis",
    "tb_kod",
    "vuzemi_cis",
    "vuzemi_kod",
    "rok",
    "casref_od",
    "casref_do",
    "stapro_txt",
    "tb_txt",
    "vuzemi_txt",
)
UAP = (
    "idhod",
    "hodnota",
    "vuk_id",
    "rok",
    "uzemi_cis",
    "uzemi_kod",
    "uzemi_txt",
    "prislorp_kod",
    "prislorp_txt",
    "vuk_txt",
)
AGE = (
    "ukazatel",
    "indicatortype",
    "pohlaví",
    "pohl2",
    "věkové skupiny (základní)",
    "vekskupzakl",
    "rok",
    "casrb",
    "všechna území",
    "uz01234596c",
    "hodnota",
)
AVERAGE_AGE = (
    "ukazatel",
    "indicatortype",
    "pohlaví",
    "pohl2",
    "rok",
    "casrb",
    "všechna území",
    "uz012345c",
    "hodnota",
)
DATASTAT = {
    "annual_age": (AGE, "uz01234596c"),
    "annual_average_age": (AVERAGE_AGE, "uz012345c"),
}
AGE_INDICATORS = {
    ("2406P", "VEKC"): "population_start",
    ("2406K2", "VEK014"): "age_0_14",
    ("2406K2", "VEK1564"): "age_15_64",
    ("2406K2", "VEK65AV"): "age_65_plus",
}
FIELDS = (
    "municipality_code",
    "year",
    "indicator",
    "value",
    "unit",
    "status",
    "source_id",
    "source_code",
    "source_label",
    "source_unit",
    "raw_value",
    "source_record",
)


def label(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(re.sub(r"[^\w]+", " ", text).split())


def rows(stream, fields, alternative=None):
    header_row = next(csv.reader([stream.readline().rstrip()], strict=True), [])
    header = tuple(cell.strip().casefold() for cell in header_row)
    reader = csv.reader(stream, strict=True)
    if header not in (fields, alternative):
        raise ValueError(f"Unexpected CSV schema {header!r}, expected {fields!r}")
    for record, values in enumerate(reader, 2):
        if len(values) != len(fields):
            raise ValueError(f"Wrong field count at CSV record {record}")
        yield record, dict(zip(fields, (value.strip() for value in values), strict=True))


def read_csv(path, fields, alternative=None):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        yield from rows(stream, fields, alternative)


def valid_code(code):
    return re.fullmatch(r"[0-9]{6}", code) is not None


def interval(row):
    return int(row["platiod"]), int(row["platido"] or "9999")


def territory_years(path, first, last):
    territories = {}
    alternative = tuple("obec" if field == "uzemi" else field for field in TERRITORIES)
    for _, row in read_csv(path, TERRITORIES, alternative):
        code = row["koduzemi"]
        start, end = interval(row)
        if not valid_code(code) or end < start:
            raise ValueError(f"Invalid municipality or validity interval {row}")
        for year in range(max(first, start), min(last, end) + 1):
            key = code, year
            value = (row["uzemi"], row["okres"], row["soorp"])
            if key in territories:
                raise ValueError(f"Overlapping territorial codebook records for {key}")
            territories[key] = value
    return territories


def indicator_mapping(path, config, first, last, issues):
    codebook = {}
    for _, row in read_csv(path, CODEBOOK):
        code = row["kodukaz"]
        if code in codebook:
            raise ValueError(f"Duplicate MOS indicator code {code}")
        codebook[code] = row
    selected = {}
    for indicator, spec in config["mos"].items():
        code = spec["code"]
        source = codebook.get(code)
        expected_unit = spec["unit"]
        if source is None:
            issues.append({"check": "unknown_indicator_code", "indicator": indicator, "code": code})
            continue
        units = [spec["source_unit"]] if "source_unit" in spec else config["units"][expected_unit]
        if label(source["mj"]) not in units:
            issues.append({"check": "unit_mismatch", "indicator": indicator, "row": source})
            continue

        start, end = interval(source)
        expected_start, expected_end = spec["years"]
        for year in range(max(first, expected_start), min(last, expected_end) + 1):
            if not start <= year <= end:
                issues.append(
                    {"check": "unmapped_indicator_period", "indicator": indicator, "year": year}
                )
                continue
            key = code, year
            if key in selected:
                raise ValueError(f"Multiple indicators use MOS code {code} in {year}")
            selected[key] = indicator, spec, source
    return selected


def numeric(raw, signed=False, fractional=False):
    if raw in ("", "i.d."):
        return None, "protected" if raw else "blank"
    if not re.fullmatch(r"[+-]?[0-9]+(?:[.,][0-9]+)?", raw):
        raise ValueError(f"Unexpected numeric representation {raw!r}")
    value = Decimal(raw.replace(",", "."))
    if (value < 0 and not signed) or (not fractional and value != value.to_integral_value()):
        raise ValueError(f"Impossible indicator value {raw!r}")
    return value, "observed"


def mos_observations(path, year, territory, mapping, *, municipality=None):
    per_year = {code: entry for (code, period), entry in mapping.items() if period == year}
    for record, row in read_csv(path, MOS):
        code = row["koduzemi"]
        if municipality is not None and code != municipality:
            continue
        indicator_code = row["kodukaz"]
        if row["rok"] != str(year):
            raise ValueError(f"MOS {year}, record {record}: unexpected year {row['rok']}")
        if (code, year) not in territory:
            raise ValueError(f"MOS {year}, record {record}: invalid municipality {code}")
        if indicator_code not in per_year:
            continue
        indicator, spec, metadata = per_year[indicator_code]
        try:
            value, status = numeric(
                row["hodnota"], spec.get("signed", False), spec["unit"] in {"hectares", "years"}
            )
            if value is not None:
                if indicator == "average_age" and value > 125:
                    raise ValueError(f"Impossible average age {value}")
        except ValueError as error:
            raise ValueError(f"MOS {year}, record {record}, {indicator}: {error}") from error
        yield (
            code,
            year,
            indicator,
            value,
            spec["unit"],
            status,
            f"mos_{year}",
            indicator_code,
            metadata["nazev"],
            metadata["mj"],
            row["hodnota"],
            str(record),
        )


def age_observations(source, path, territory, first, last, issues):
    fields, geography = DATASTAT[source]
    average = source == "annual_average_age"
    for record, row in read_csv(path, fields):
        source_code = row["indicatortype"], row.get("vekskupzakl", "")
        indicator = (
            ("average_age" if source_code[0] == "5436" else None)
            if average
            else AGE_INDICATORS.get(source_code)
        )
        code = row[geography]
        # The published compact dimension includes multiple geography levels.
        if indicator is None or row["pohl2"] != "0" or not valid_code(code):
            continue
        year = int(row["rok"])
        if not first <= year <= last:
            continue
        if row["casrb"] != row["rok"]:
            raise ValueError(f"DataStat age record {record}: year dimensions disagree")
        if (code, year) not in territory:
            if " (okr. " not in row["všechna území"]:
                continue
            issues.append(
                {
                    "check": "age_territory_outside_mos_year",
                    "code": code,
                    "year": year,
                    "record": record,
                }
            )
            continue
        value, status = numeric(row["hodnota"], fractional=average)
        if average and value is not None and value > 125:
            raise ValueError(f"DataStat age record {record}: impossible average age {value}")
        yield (
            code,
            year,
            indicator,
            value,
            "years" if average else "people",
            status,
            source,
            "/".join(filter(None, source_code)),
            row["ukazatel"]
            if average
            else f"{row['ukazatel']} / {row['věkové skupiny (základní)']}",
            "years" if average else "people",
            row["hodnota"],
            str(record),
        )


def zip_csv(path, fields):
    with zipfile.ZipFile(path) as archive:
        members = [name for name in archive.namelist() if Path(name).suffix.lower() == ".csv"]
        if len(members) != 1:
            raise ValueError(f"Expected one CSV in {path}, found {members!r}")
        with archive.open(members[0]) as binary:
            with io.TextIOWrapper(binary, encoding="utf-8-sig", newline="") as stream:
                for record, row in rows(stream, fields):
                    yield f"{members[0]}:{record}:{row['idhod']}", row
