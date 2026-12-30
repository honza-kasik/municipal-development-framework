"""Public cohort inputs with exact code and reference-date matching."""

import csv

import polars as pl

from municipal_framework.cz.demographic_sources import (
    AGES,
    BANDS,
    count,
    exact_age,
    select,
    unique_map,
)

SEXES = ("male", "female")
SEX_CODES = {"1": "male", "2": "female"}
AGE_CODES = {"VEK014": "0_14", "VEK1564": "15_64", "VEK65AV": "65_plus"}
MOVE_CODES = {"400000610015000": "0_14", "410015610065000": "15_64", "410065799999000": "65_plus"}


def municipalities(paths):
    with paths["csu_municipality_orp"].open(newline="", encoding="utf-8-sig") as file:
        return {
            key[0]: value
            for key, value in unique_map(
                (row["chodnota2"], row["chodnota1"])
                for row in csv.DictReader(file)
                if row["kodcis1"] == "65" and row["kodcis2"] == "43"
            ).items()
        }


def age_inputs(paths, codes, regions, years):
    dates = [str(year) for year in years]
    broad = unique_map(
        (code, int(year), SEX_CODES[sex], AGE_CODES[age], count(value))
        for code, year, sex, age, value in select(
            paths["OBY02E"],
            "UZ01234596C",
            codes,
            ["CasRB", "POHL2", "VekSkupZakl", "Hodnota"],
            IndicatorType=["2406K2"],
            CasRB=dates,
            POHL2=list(SEX_CODES),
            VekSkupZakl=list(AGE_CODES),
        )
    )
    orp = unique_map(
        (code, int(year), SEX_CODES[sex], exact_age(age), count(value))
        for code, year, sex, age, value in select(
            paths["OBY02B"],
            "UZ01234B",
            regions,
            ["CasRB", "POHL2", "Věk (roky)", "Hodnota"],
            IndicatorType=["2406K2"],
            CasRB=dates,
            POHL2=list(SEX_CODES),
        )
        if exact_age(age) in AGES
    )
    return broad, orp


def life_tables(path, regions, periods):
    return unique_map(
        (code, period, SEX_CODES[sex], int(age), float(value))
        for code, period, sex, age, value in select(
            path,
            "Uz4",
            regions,
            ["CAS5RORP", "POHZM", "Věk (roky)", "Hodnota"],
            IndicatorType=["5500UT"],
            CAS5RORP=periods,
        )
        if age.isdecimal() and int(age) in AGES and value is not None
    )


def migration(path, codes, years):
    return unique_map(
        (code, int(year), MOVE_CODES[band], indicator, count(value))
        for code, year, band, indicator, value in select(
            path,
            "UZ012345B",
            codes,
            ["CasR", "VEKZS5X", "IndicatorType", "Hodnota"],
            CasR=[str(y) for y in years],
            VEKZS5X=list(MOVE_CODES),
            IndicatorType=["5403", "5404"],
        )
    )


def annual_panel(codes, panel_path):
    return {
        (r["municipality_code"], r["year"]): r
        for r in pl.scan_parquet(panel_path)
        .filter(pl.col("municipality_code").is_in(codes))
        .collect()
        .to_dicts()
    }


def reference_fertility(path, first, last):
    rows = []
    with path.open(newline="", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            if (
                row["geography"] == "CZ"
                and row["indicator"] == "maternal_age_fertility_rate"
                and first <= int(row["start_year"]) <= last
                and row["exposure_people_years"]
                and row["value"]
            ):
                rows.append(row)
    result = {}
    for start in range(15, 50, 5):
        group = [r for r in rows if r["age_group"] == f"{start}_{start + 4}"]
        if len(group) != last - first + 1:
            raise ValueError(f"Missing Czech fertility reference for age {start}")
        exposure = sum(float(r["exposure_people_years"]) for r in group)
        rate = sum(float(r["value"]) * float(r["exposure_people_years"]) for r in group) / exposure
        for age in range(start, start + 5):
            result[age] = rate / 1000
    return result


def fine_points(rows, code, year, observed_bands):
    found = {}
    for row in rows:
        key = row["municipality_code"], row["reference_date"], row["residence_concept"]
        if key != (code, f"{year}-12-31", "annual_balance"):
            continue
        if not row["source_id"] or not row["territorial_vintage"]:
            raise ValueError("Optional finer counts require provenance and territorial vintage")
        if row["territorial_vintage"] != str(year):
            raise ValueError("Optional fine input territory must match the opening year")
        sex = row["sex"]
        age = 100 if row["age"] == "100+" else int(row["age"])
        value = count(row["population"])
        if sex not in SEXES or age not in AGES or (sex, age) in found or value is None:
            raise ValueError(f"Invalid or duplicate optional age cell {sex} {age}")
        found[sex, age] = value
    if not found:
        return None
    if len(found) != len(SEXES) * len(AGES):
        raise ValueError("Optional age inputs must provide all sex-age cells including 100+")
    for sex in SEXES:
        for band, ages in BANDS.items():
            if band != "total" and sum(found[sex, a] for a in ages) != observed_bands[sex, band]:
                raise ValueError("Optional detailed age counts fail public margin reconciliation")
    return found
