"""Read the pinned ČSÚ demographic schemas without inferring missing values."""

import re

import polars as pl

AGES = range(101)
BANDS = {"total": range(101), "0_14": range(15), "15_64": range(15, 65), "65_plus": range(65, 101)}
CENSUS_DATE = "2021-03-26"


def select(path, geographic, places, columns, **filters):
    data = pl.scan_csv(path, infer_schema=False).filter(pl.col(geographic).is_in(places))
    for field, values in filters.items():
        data = data.filter(pl.col(field).is_in(values))
    return data.select(geographic, *columns).collect().iter_rows()


def unique_map(rows):
    result = {}
    for *key, value in rows:
        key = tuple(key)
        if key in result:
            raise ValueError(f"Duplicate statistical observation {key}")
        result[key] = value
    return result


def numeric(value):
    return float(value) if value is not None else None


def count(value, *, signed=False):
    if value is None:
        return None
    if not re.fullmatch(r"-?\d+", value) or (not signed and int(value) < 0):
        raise ValueError(f"Invalid event or population count {value!r}")
    return int(value)


def total(values):
    values = list(values)
    return sum(values) if values and all(value is not None for value in values) else None


def exact_age(label):
    if label is None or label == "Celkem":
        return "total"
    if label.startswith("100 a více"):
        return 100
    match = re.fullmatch(r"(\d+)(?: (?:let|rok|roky))?", label)
    return int(match[1]) if match else "unknown"
