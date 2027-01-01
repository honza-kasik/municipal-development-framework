"""Moves from and to abroad of a municipality: all moves without the domestic ones.

ČSÚ publishes them directly only for districts of municipalities with extended powers (ORP).
A move across the state border can be added up over municipalities, so the calculated numbers
of a whole district have to give its published figure. Otherwise no number is used.
"""

import polars as pl
from polars.exceptions import PolarsError

from municipal_framework.cz.demographic_sources import count, select, total, unique_map
from municipal_framework.cz.demography_sources import mobility_year_source
from municipal_framework.cz.projection_inputs import municipalities
from municipal_framework.domain_statuses import MissingForeignMoves
from municipal_framework.mobility_diagnostics import parse_mobility
from municipal_framework.status_rules import Value

DATASET = "international_migration.csv"
DISTRICT_SOURCE = "OBY06"
CODEBOOK_SOURCE = "csu_municipality_orp"
SOURCES = (DISTRICT_SOURCE, CODEBOOK_SOURCE)
FIELDS = (
    "year",
    "direction",
    "all_moves",
    "domestic_moves",
    "international_moves",
    "status",
    "reason",
    "method",
    "district_code",
    "district_municipalities",
    "district_calculated",
    "district_published",
    "source_ids",
)
METHOD = "all_moves_minus_domestic_moves"
# Direction: indicator of all moves, and of the moves across the state border.
INDICATORS = {"in": ("110400", "5403WZCI"), "out": ("110500", "5404WCIZ")}
# Prague is a district of its own, which the data set lists under its regional code.
DISTRICT_CODES = {"1000": "CZ01"}


def _readable(issues, source, read, *args):
    """Values of a source; a broken source is reported and leaves its values missing."""
    try:
        return read(*args)
    except (OSError, ValueError, KeyError, PolarsError) as error:
        issues.append(
            {"check": "international_migration_source_rejected", "source": source,
             "reason": str(error)}
        )
        return {}


def _district(paths, code):
    """Code of the district and its municipalities, without them when it is not known."""
    if CODEBOOK_SOURCE not in paths:
        return None, []
    try:
        districts = municipalities(paths)
    except (OSError, ValueError, KeyError):
        return None, []
    district = districts.get(code)
    if district is None:
        return None, []
    return district, sorted(name for name, value in districts.items() if value == district)


def acquire_district(paths, code, years, cache, *, offline, refresh, acquire_func):
    """Domestic moves of the other municipalities in the district.

    A year in which the municipality itself lacks a source needs no others.  Missing responses
    are reported once for a year, not for every municipality.
    """
    if DISTRICT_SOURCE not in paths:
        return {}, {}, {}
    _code, members = _district(paths, code)
    sources = {
        f"mobility_{member}_{year}": mobility_year_source(member, year)
        for member in members if member != code
        for year in years if f"mos_{year}" in paths and f"mobility_{code}_{year}" in paths
    }
    if not sources:
        return {}, {}, {}
    acquired, manifest, failures = acquire_func(
        sources, cache, offline=offline, refresh=refresh
    )
    missing = {}
    for year in years:
        failed = [name for name in sources if name in failures and name.endswith(f"_{year}")]
        if failed:
            missing[f"mobility_district_{year}"] = (
                f"{len(failed)} responses of the district are missing ({', '.join(failed)}): "
                f"{failures[failed[0]]}"
            )
    return acquired, manifest, missing


def _all_moves(path, year, members):
    """``{(municipality, direction): moves}`` from the annual municipal statistics."""
    directions = {codes[0]: direction for direction, codes in INDICATORS.items()}
    data = pl.scan_csv(path, infer_schema=False)
    data = data.rename({name: name.strip() for name in data.collect_schema().names()})
    rows = data.filter(
        pl.col("koduzemi").is_in(members)
        & pl.col("kodukaz").is_in(list(directions))
        & (pl.col("rok") == str(year))
    ).select("koduzemi", "kodukaz", "hodnota").collect().iter_rows()
    return unique_map(
        (code, directions[indicator], count(value.strip() if value else None))
        for code, indicator, value in rows
    )


def _domestic_moves(paths, year, members):
    """``{(municipality, direction): moves}``; an incomplete or rejected total is missing."""
    moves = {}
    for member in members:
        source = f"mobility_{member}_{year}"
        if source not in paths:
            continue
        try:
            directions = parse_mobility(paths[source], member)["directions"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        for direction, item in directions.items():
            if item["status"] == "accepted":
                moves[member, direction] = item["total"]
    return moves


def _published(path, district, years):
    """``{(year, direction): moves}`` of the whole district.

    Men and women are added up, because the data set leaves out empty combinations.
    """
    directions = {codes[1]: direction for direction, codes in INDICATORS.items()}
    rows = unique_map(
        (int(year), directions[indicator], sex, count(value))
        for _district, year, indicator, sex, value in select(
            path, "UZ01234B", [DISTRICT_CODES.get(district, district)],
            ["CasR", "IndicatorType", "POHL2", "Hodnota"],
            CasR=[str(year) for year in years], IndicatorType=list(directions),
            POHL2=["0", "1", "2"],
        )
    )
    result = {}
    for year, direction in {key[:2] for key in rows}:
        both = rows.get((year, direction, "0"))
        parts = [rows[year, direction, sex] for sex in "12" if (year, direction, sex) in rows]
        result[year, direction] = both if both is not None else total(parts)
    return result


def _remainder(code, members, direction, everything, domestic, published):
    """Calculated columns of one row, its status and the reason of a missing number."""
    known = [(everything.get((m, direction)), domestic.get((m, direction))) for m in members]
    abroad = {
        member: None if None in pair else pair[0] - pair[1]
        for member, pair in zip(members, known, strict=True)
    }
    calculated = total(abroad.values())
    columns = {
        "all_moves": everything.get((code, direction)),
        "domestic_moves": domestic.get((code, direction)),
        "district_calculated": calculated,
        "district_published": published,
    }
    if published is None:
        return columns, Value.UNAVAILABLE, MissingForeignMoves.NO_DISTRICT_TOTAL
    if calculated is None:
        return columns, Value.UNAVAILABLE, MissingForeignMoves.INCOMPLETE
    if min(abroad.values()) < 0:
        return columns, Value.REJECTED, MissingForeignMoves.NEGATIVE
    if calculated != published:
        return columns, Value.REJECTED, MissingForeignMoves.MISMATCH
    return columns | {"international_moves": abroad[code]}, Value.CALCULATED, ""


def build_international_migration(paths, code, years, available_years, own_moves):
    """One row for every requested year and direction, and what limits them.

    ``available_years`` is ``None`` when the list of years could not be read.  ``own_moves`` are
    the accepted domestic moves of the municipality as ``{(year, direction): moves}``.
    """
    district, members = _district(paths, code)
    covered = [year for year in years if year in (available_years or ())]
    not_covered = (
        MissingForeignMoves.UNKNOWN_YEARS if available_years is None
        else MissingForeignMoves.NO_DOMESTIC_DATA
    )
    issues, published, rows = [], {}, []
    if district and covered and DISTRICT_SOURCE in paths:
        published = _readable(
            issues, DISTRICT_SOURCE, _published, paths[DISTRICT_SOURCE], district, covered
        )
    for year in years:
        everything, domestic = {}, {}
        annual = f"mos_{year}"
        others = [member for member in members if member != code]
        if year in covered:
            domestic = _domestic_moves(paths, year, others) | {
                (code, direction): own_moves.get((year, direction)) for direction in INDICATORS
            }
            if annual in paths:
                everything = _readable(
                    issues, annual, _all_moves, paths[annual], year, members or [code]
                )
        sources = (
            annual, f"mobility_{code}_{year}", *SOURCES,
            *(f"mobility_{member}_{year}" for member in others),
        )
        for direction in INDICATORS:
            columns, status = {}, Value.UNAVAILABLE
            reason = not_covered
            if year in covered:
                columns, status, reason = _remainder(
                    code, members or [code], direction, everything, domestic,
                    published.get((year, direction)),
                )
            rows.append(
                dict.fromkeys(FIELDS)
                | columns
                | {
                    "year": year,
                    "direction": direction,
                    "status": status,
                    "reason": reason,
                    "method": METHOD,
                    "district_code": district,
                    "district_municipalities": len(members) or None,
                    "source_ids": ";".join(name for name in sources if name in paths),
                }
            )
    return rows, issues + _missing(rows)


def _missing(rows):
    """Limitations of years whose sources exist, but give no usable number.

    Years without domestic moves are already reported with the domestic moves.
    """
    return [
        {
            "check": "international_migration_unavailable",
            "year": row["year"],
            "direction": row["direction"],
            "reason": row["reason"],
        }
        for row in rows
        if row["reason"] and row["reason"] not in {
            MissingForeignMoves.NO_DOMESTIC_DATA, MissingForeignMoves.UNKNOWN_YEARS,
        }
    ]


def finding_id(year, direction):
    return f"MIG-ABROAD-{int(year)}-{str(direction).upper()}"


def build_international_findings(rows):
    """Analytical findings of the calculated numbers and of the missing ones."""
    return [
        {
            "id": finding_id(row["year"], row["direction"]),
            "kind": "derived_international_migration",
            "status": row["status"],
            "year": row["year"],
            "direction": row["direction"],
            "value": row["international_moves"],
            "unit": "events",
            "dataset": DATASET,
            "row_key": f"{row['year']}:{row['direction']}",
            "source_ids": [name for name in row["source_ids"].split(";") if name],
        }
        for row in rows
    ]

