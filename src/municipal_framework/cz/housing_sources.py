"""Official Czech housing and census source catalogue and validated parsers."""

import csv
import json
import math
import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from importlib.resources import files
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from municipal_framework.status_rules import Value

CENSUS_2021_YEAR = 2021
CENSUS_2021_DATE = "2021-03-26"
CENSUS_2011_DATE = "2011-03-26"
UNKNOWN_LABELS = {"nezjištěno", "neuvedeno", "nezjisteno", "unknown", "x"}
CENSUS_2021_PERIODS = {
    "3": "1920-1945",
    "6": "1971-1980",
    "7": "1981-1990",
    "10": "1919 a dříve",
    "11": "1991-2000",
    "23": "2001-2010",
    "24": "2011-2015",
    "25": "2016 a později",
    "55": "1946-1970",
    "99": "Nezjištěno",
}
CENSUS_2021_BUILDING_TYPES = {"": "total", "4": "apartment", "51": "family", "55": "other"}
HOUSEHOLD_HIERARCHY = {
    "12": ["13", "10"],
    "13": ["14", "15"],
    "14": ["4", "5", "6", "7"],
    "15": ["8", "9"],
    "11": ["1100", "20"],
}
HOUSEHOLD_CODES = {"4", "5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15", "20", "1100"}
RSO06_REFERENCE_DATES = {2001: "C20010301", 2011: "C20110326", 2021: "C20210326"}

LABEL_CODES = {
    "occupancy": {"obydlen": "1", "obvykle obydlen": "1", "obvykle neobydlen": "52"},
    "building_type": {
        "bytové domy": "4",
        "bytový dům": "4",
        "rodinné domy": "51",
        "ostatní budovy (bez rodinných a bytových domů)": "55",
    },
    "household_type": {
        "rodinné domácnosti": "12",
        "nerodinné domácnosti": "11",
        "domácnost - 1 rodina": "13",
        "domácnost - 1 úplná rodina": "14",
        "domácnost - 1 neúplná rodina": "15",
        "domácnost - 1 rodina - úplná rodina - manželský pár": "4",
        "domácnost - 1 rodina - úplná rodina - faktické manželství": "5",
        "domácnost - 1 rodina - úplná rodina - registrované partnerství": "6",
        "domácnost - 1 rodina - úplná rodina - faktické partnerství": "7",
        "domácnost - 1 rodina - neúplná rodina - osamělý otec": "8",
        "domácnost - 1 rodina - neúplná rodina - osamělá matka": "9",
        "domácnost - 2 a více rodin": "10",
        "domácnost jednotlivce": "1100",
        "vícečlenná nerodinná domácnost": "20",
    },
}

BUILDING_DATASETS = {
    "sldb21_byty_obydlenost_druhdomu": {
        "level": "dwelling",
        "unit_value": "dwelling",
        "metric": "dwelling_occupancy_by_building_type",
        "dims": {"obydlenost_txt": "occupancy", "druhdomu_txt": "building_type"},
        "codes": {"occupancy": ["1"], "building_type": ["4", "51", "55"]},
        "indicators": {"2607": ("dwelling_count", "dwelling_count", "count of dwellings")},
        "additive": "building_type_total",
    },
    "sldb21_domy_obydlen_druh": {
        "level": "building",
        "unit_value": "house",
        "metric": "house_occupancy_by_building_type",
        "dims": {"obydlen_txt": "occupancy", "druh_txt": "building_type"},
        "codes": {"occupancy": ["1", "52"], "building_type": ["4", "51", "55"]},
        "indicators": {"2409": ("house_count", "house_count", "count of houses")},
        "additive": "occupancy_total",
    },
    "sldb21_obydomy_druh_obdobi": {
        "level": "occupied_building",
        "unit_value": "occupied_building",
        "metric": "building_construction_or_reconstruction_period",
        "dims": {"druh_txt": "building_type", "obdobi_txt": "period"},
        "codes": {
            "building_type": ["4", "51", "55"],
            "period": ["3", "6", "7", "10", "11", "23", "24", "25", "55", "99"],
        },
        "indicators": {
            "2409": ("occupied_house_count", "occupied_house_count", "count of occupied houses")
        },
        "additive": "building_type_period_total",
    },
    **{
        source: {
            "level": "occupied_building",
            "unit_value": "occupied_building",
            "metric": metric,
            "dims": {"druh_txt": "building_type", field: "category"},
            "codes": {"building_type": ["4", "51", "55"]},
            "indicators": {
                "2409": ("occupied_house_count", "occupied_house_count", "count of occupied houses")
            },
            "additive": "building_type_category_total",
        }
        for source, field, metric in [
            ("sldb21_obydomy_druh_vodovod", "vodovod_txt", "building_water_supply"),
            ("sldb21_obydomy_druh_plyn", "plyn_txt", "building_gas_supply"),
            ("sldb21_obydomy_druh_vytapeni", "vytapeni_txt", "building_heating_system"),
            ("sldb21_obydomy_druh_zdi", "zdi_txt", "building_wall_material"),
            ("sldb21_obydomy_druh_byty", "byty_txt", "building_dwellings_count"),
            ("sldb21_obydomy_podlazi_druh", "podlazi_txt", "building_floors"),
            ("sldb21_obydomy_druh_vytah", "vytah_txt", "building_elevator"),
            ("sldb21_obydomy_druh_odpad", "odpad_txt", "building_wastewater_connection"),
            ("sldb21_obydomy_druh_vlastnik", "vlastnik_txt", "building_ownership"),
        ]
    },
    "sldb21_obybyty_odpad_druhdomu": {
        "level": "occupied_dwelling",
        "unit_value": "occupied_dwelling",
        "metric": "dwelling_sewerage_connection",
        "dims": {"druhdomu_txt": "building_type", "odpad_txt": "category"},
        "codes": {"building_type": ["4", "51", "55"]},
        "indicators": {
            "2607": (
                "occupied_dwelling_count",
                "occupied_dwelling_count",
                "count of occupied dwellings",
            )
        },
        "additive": "building_type_category_total",
    },
    "sldb21_domacnosti_typ_deti": {
        "level": "housekeeping_household",
        "unit_value": "housekeeping_household",
        "metric": "household_type_by_dependent_children",
        "dims": {"typ_txt": "household_type", "deti_txt": "dependent_children"},
        "codes": {
            "household_type": sorted(HOUSEHOLD_CODES),
            "dependent_children": ["0", "1", "2", "00039999"],
        },
        "indicators": {
            "2423": (
                "housekeeping_household_count",
                "housekeeping_household_count",
                "count of housekeeping households",
            )
        },
        "additive": "household_hierarchy",
    },
    "sldb21_pocty_clenu_typ": {
        "level": "household_member",
        "unit_value": "household_member",
        "metric": "household_members_or_mean_members",
        "dims": {"typ_txt": "household_type", "clenu_txt": "household_size"},
        "codes": {
            "household_type": sorted(HOUSEHOLD_CODES),
            "household_size": ["", "1", "2", "3", "4", "5", "6", "00079999"],
        },
        "indicators": {
            "3337": ("household_member_count", "household_member", "count of household members"),
            "2426": (
                "mean_household_members",
                "members_per_household",
                "mean members per housekeeping household",
            ),
        },
        "additive": "household_hierarchy",
    },
    "sldb21_domacnosti_clenu_typ": {
        "level": "housekeeping_household",
        "unit_value": "housekeeping_household",
        "metric": "household_type_by_size",
        "dims": {"typ_txt": "household_type", "clenu_txt": "household_size"},
        "codes": {
            "household_type": sorted(HOUSEHOLD_CODES),
            "household_size": ["", "1", "2", "3", "4", "5", "6", "00079999"],
        },
        "indicators": {
            "2423": (
                "housekeeping_household_count",
                "housekeeping_household_count",
                "count of housekeeping households",
            )
        },
        "additive": "household_hierarchy",
    },
}


def catalogue():
    return json.loads(
        files("municipal_framework")
        .joinpath("schemas/cz-housing-sources.json")
        .read_text(encoding="utf-8")
    )["sources"]


def _number(raw, *, fractional=False):
    if raw is None or str(raw).strip() == "":
        return None, "missing"
    text = str(raw).strip()
    if text in {"-", ".", "x", "X", "i.d.", "NA"}:
        return None, "suppressed_or_unavailable"
    try:
        value = Decimal(text.replace(" ", "").replace(",", "."))
    except InvalidOperation as error:
        raise ValueError(f"Invalid census value {raw!r}") from error
    if not value.is_finite() or value < 0:
        raise ValueError(f"Invalid census value {raw!r}")
    if not fractional and value != value.to_integral_value():
        raise ValueError(f"Expected integer count, got {raw!r}")
    if fractional and not math.isfinite(float(value)):
        raise ValueError(f"Non-finite converted mean {raw!r}")
    return (float(value) if fractional else int(value)), "observed"


def _label(value):
    text = " ".join((value or "").split())
    return "total" if not text else text


def _unknown(label):
    return str(label).casefold() in UNKNOWN_LABELS


def _base_row(
    *,
    code,
    year,
    date_value,
    source_id,
    level,
    unit_value,
    indicator_code,
    indicator,
    indicator_label,
    metric,
    dimensions,
    dimension_codes,
    value,
    raw,
    status,
    source_record,
    category_status="reported",
):
    return {
        "municipality_code": code,
        "census_year": year,
        "reference_date": date_value,
        "source_id": source_id,
        "geography_level": "municipality",
        "level": level,
        "unit": unit_value,
        "unit_value": unit_value,
        "indicator_code": indicator_code,
        "indicator": indicator,
        "indicator_label": indicator_label,
        "metric": metric,
        "dimensions": dimensions,
        "dimension_codes": dimension_codes,
        "category": dimensions.get("category", dimensions.get("occupancy", "total")),
        "building_type": dimensions.get("building_type", ""),
        "denominator": None,
        "value": value,
        "raw_value": raw,
        "status": status,
        "evidence_status": {
            Value.OBSERVED: Value.VALIDATED,
            Value.LIMITED: Value.VALIDATED_WITH_LIMITATIONS,
            Value.REJECTED: Value.REJECTED,
        }.get(status, Value.UNAVAILABLE),
        "category_status": category_status,
        "source_record": source_record,
        "rejection_reason": None,
    }


def parse_coded_dataset(path, source_id, codes):
    spec = BUILDING_DATASETS[source_id]
    dims = spec["dims"]
    indicators = spec["indicators"]
    issues, rows, seen, invalid_groups, duplicate_groups = [], [], {}, set(), set()
    values = defaultdict(dict)
    labels_by_key = {}
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        required = {"idhod", "hodnota", "ukaz_kod", "uzemi_cis", "uzemi_kod", "sldb_datum", *dims}
        if not required <= set(reader.fieldnames or ()):
            raise ValueError(f"{source_id}: unsupported CSV schema")
        for line, row in enumerate(reader, 2):
            code = row["uzemi_kod"]
            if row["uzemi_cis"] != "43" or code not in codes:
                continue
            if not re.fullmatch(r"[0-9]{6}", code):
                issues.append(
                    {
                        "check": "census_invalid_geography",
                        "source_id": source_id,
                        "municipality_code": code,
                        "record": row["idhod"],
                        "status": Value.REJECTED,
                    }
                )
                continue
            if row["sldb_datum"] != CENSUS_2021_DATE:
                raise ValueError(f"{source_id}: unexpected census reference date at line {line}")
            ukaz = row["ukaz_kod"]
            if ukaz not in indicators:
                raise ValueError(f"{source_id}: unexpected indicator {ukaz!r} at line {line}")
            indicator, unit_value, indicator_label = indicators[ukaz]
            labels, cat_codes = {}, {}
            invalid_category = False
            for column, name in dims.items():
                text = _label(row.get(column))
                code_field = column.replace("_txt", "_kod")
                if code_field not in row:
                    code_field = column.replace("_txt", "_cis")
                cat_code = (row.get(code_field) or "").strip()
                expected = spec.get("codes", {}).get(name)
                if text == "total":
                    cat_code = ""
                elif not cat_code and expected is not None:
                    cat_code = LABEL_CODES.get(name, {}).get(str(text).casefold(), "")
                if expected is not None and text != "total" and not _unknown(text):
                    if name == "household_type":
                        if cat_code not in expected and text not in {
                            "Rodinné domácnosti",
                            "Nerodinné domácnosti",
                        }:
                            invalid_category = True
                    elif cat_code not in expected:
                        invalid_category = True
                labels[name] = text
                cat_codes[name] = cat_code
            if invalid_category:
                issues.append(
                    {
                        "check": "census_unexpected_category_code",
                        "source_id": source_id,
                        "municipality_code": code,
                        "record": row["idhod"],
                        "status": Value.REJECTED,
                        "dimensions": labels,
                        "dimension_codes": cat_codes,
                    }
                )
                invalid_groups.add((code, ukaz))
                continue
            key = (code, ukaz, *labels.values())
            raw = row["hodnota"]
            try:
                value, status = _number(raw, fractional=indicator.startswith("mean_"))
            except ValueError as error:
                issues.append(
                    {
                        "check": "census_invalid_value",
                        "source_id": source_id,
                        "municipality_code": code,
                        "record": row["idhod"],
                        "indicator": indicator,
                        "reason": str(error),
                        "status": Value.REJECTED,
                    }
                )
                invalid_groups.add((code, ukaz, *labels.values()))
                continue
            identity = (row["idhod"], raw)
            if key in seen:
                if seen[key] != identity:
                    duplicate_groups.add(key)
                    issues.append(
                        {
                            "check": "census_conflicting_duplicate",
                            "source_id": source_id,
                            "municipality_code": code,
                            "record": row["idhod"],
                            "key": labels,
                            "status": Value.REJECTED,
                        }
                    )
                else:
                    issues.append(
                        {
                            "check": "census_duplicate_alias",
                            "source_id": source_id,
                            "municipality_code": code,
                            "record": row["idhod"],
                        }
                    )
                continue
            seen[key] = identity
            unknown = any(_unknown(label) for label in labels.values() if label != "total")
            out = _base_row(
                code=code,
                year=CENSUS_2021_YEAR,
                date_value=CENSUS_2021_DATE,
                source_id=source_id,
                level=spec["level"],
                unit_value=unit_value,
                indicator_code=ukaz,
                indicator=indicator,
                indicator_label=indicator_label,
                metric=spec["metric"],
                dimensions=labels,
                dimension_codes=cat_codes,
                value=value,
                raw=raw,
                status=status if value is not None else Value.UNAVAILABLE,
                source_record=row["idhod"],
                category_status="unknown_or_unspecified" if unknown else "reported",
            )
            rows.append(out)
            values[(code, ukaz)][tuple(cat_codes[n] for n in dims.values())] = value
            labels_by_key[key] = out
    # Mark rejected invalid/duplicate groups.
    for row in rows:
        labels = row["dimensions"]
        for code, ukaz, *rest in invalid_groups:
            if code == row["municipality_code"] and ukaz == row["indicator_code"]:
                row["status"], row["evidence_status"] = Value.REJECTED, Value.REJECTED
                row["rejection_reason"] = "invalid_value_or_category_in_group"
        for code, ukaz, *rest in duplicate_groups:
            if code == row["municipality_code"] and ukaz == row["indicator_code"]:
                row["status"], row["evidence_status"] = Value.REJECTED, Value.REJECTED
                row["rejection_reason"] = "conflicting_duplicate_group"
    # Additive reconciliation by stable category codes.
    dim_names = list(dims.values())
    if spec["additive"] == "occupancy_total":
        for (code, ukaz), data in values.items():
            type_codes = ["", "4", "51", "55"]
            mismatch = False
            for bt in type_codes:
                total = data.get(("", bt))
                occ = data.get(("1", bt))
                unc = data.get(("52", bt))
                if total is not None and occ is not None and unc is not None and total != occ + unc:
                    mismatch = True
                    issues.append(
                        {
                            "check": "census_occupancy_total_mismatch",
                            "source_id": source_id,
                            "municipality_code": code,
                            "building_type": bt,
                            "total": total,
                            "occupied": occ,
                            "unoccupied": unc,
                            "status": Value.REJECTED,
                        }
                    )
            for occ_code in ("", "1", "52"):
                grand = data.get((occ_code, ""))
                parts = [data.get((occ_code, bt)) for bt in ("4", "51", "55")]
                if grand is not None and all(p is not None for p in parts) and grand != sum(parts):
                    mismatch = True
                    issues.append(
                        {
                            "check": "census_building_type_total_mismatch",
                            "source_id": source_id,
                            "municipality_code": code,
                            "occupancy_code": occ_code,
                            "total": grand,
                            "parts": parts,
                            "status": Value.REJECTED,
                        }
                    )
            if mismatch:
                for row in rows:
                    if row["municipality_code"] == code and row["indicator_code"] == ukaz:
                        row["status"], row["evidence_status"] = Value.REJECTED, Value.REJECTED
                        row["rejection_reason"] = "occupancy_reconciliation_failed"
    elif spec["additive"] == "building_type_total":
        for (code, ukaz), data in values.items():
            grand = data.get(("1", ""))
            parts = [data.get(("1", bt)) for bt in ("4", "51", "55")]
            if grand is not None and all(p is not None for p in parts) and grand != sum(parts):
                issues.append(
                    {
                        "check": "census_building_type_total_mismatch",
                        "source_id": source_id,
                        "municipality_code": code,
                        "total": grand,
                        "parts": parts,
                        "status": Value.REJECTED,
                    }
                )
                for row in rows:
                    if row["municipality_code"] == code and row["indicator_code"] == ukaz:
                        row["status"], row["evidence_status"] = Value.REJECTED, Value.REJECTED
                        row["rejection_reason"] = "building_type_total_mismatch"
    elif spec["additive"] == "household_hierarchy":
        for (code, ukaz), data in values.items():
            if indicators[ukaz][0].startswith("mean_"):
                continue
            mismatch = False
            for parent, children in HOUSEHOLD_HIERARCHY.items():
                # group other dimension values (children counts / household size)
                other_dim = [n for n in dim_names if n != "household_type"][0]
                others = sorted({key[dim_names.index(other_dim)] for key in data})
                for other in others:

                    def val(t):
                        key = []
                        for n in dim_names:
                            key.append(t if n == "household_type" else other)
                        return data.get(tuple(key))

                    pval = val(parent)
                    cvals = [val(c) for c in children]
                    if (
                        pval is not None
                        and all(v is not None for v in cvals)
                        and pval != sum(cvals)
                    ):
                        mismatch = True
                        issues.append(
                            {
                                "check": "census_household_hierarchy_mismatch",
                                "source_id": source_id,
                                "municipality_code": code,
                                "parent_code": parent,
                                "children": children,
                                "other_dimension": other,
                                "parent": pval,
                                "children_sum": sum(cvals),
                                "status": Value.REJECTED,
                            }
                        )
            if mismatch:
                for row in rows:
                    if (
                        row["municipality_code"] == code
                        and row["indicator_code"] == ukaz
                        and not row["indicator"].startswith("mean_")
                    ):
                        row["status"], row["evidence_status"] = Value.REJECTED, Value.REJECTED
                        row["rejection_reason"] = "household_hierarchy_mismatch"
    return rows, issues


def parse_single_dimensional(
    path,
    source_id,
    code,
    indicator,
    codes,
    category_field,
    metric,
    unit,
    level,
    *,
    fractional=False,
    mean_indicator=None,
    expected_codes=None,
    mean_unit="value",
):
    output, issues, seen = [], [], {}
    grouped = defaultdict(dict)
    invalid_groups, incomplete_groups = set(), set()
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        required = {
            "idhod",
            "hodnota",
            "ukaz_kod",
            "uzemi_cis",
            "uzemi_kod",
            "sldb_datum",
            category_field + "_txt",
        }
        if not required <= set(reader.fieldnames or ()):
            raise ValueError(f"{source_id}: unsupported CSV schema")
        for line, row in enumerate(reader, 2):
            muni = row["uzemi_kod"]
            if row["uzemi_cis"] != "43" or muni not in codes:
                continue
            if not re.fullmatch(r"[0-9]{6}", muni):
                issues.append(
                    {
                        "check": "census_invalid_geography",
                        "source_id": source_id,
                        "municipality_code": muni,
                        "status": Value.REJECTED,
                    }
                )
                invalid_groups.add((muni, row["ukaz_kod"]))
                continue
            if row["sldb_datum"] != CENSUS_2021_DATE:
                raise ValueError(f"{source_id}: unexpected census reference date at line {line}")
            ukaz = row["ukaz_kod"]
            if ukaz == mean_indicator:
                raw = row["hodnota"]
                try:
                    value, status = _number(raw, fractional=True)
                except ValueError as error:
                    issues.append(
                        {
                            "check": "census_invalid_value",
                            "source_id": source_id,
                            "municipality_code": muni,
                            "record": row["idhod"],
                            "reason": error.__class__.__name__,
                            "status": Value.REJECTED,
                        }
                    )
                    rejected = _base_row(
                        code=muni,
                        year=CENSUS_2021_YEAR,
                        date_value=CENSUS_2021_DATE,
                        source_id=source_id,
                        level=level,
                        unit_value=mean_unit,
                        indicator_code=ukaz,
                        indicator=metric + "_mean",
                        indicator_label=row.get("ukaz_txt", ""),
                        metric=metric + "_mean",
                        dimensions={"category": "total"},
                        dimension_codes={"category": ""},
                        value=None,
                        raw=raw,
                        status=Value.REJECTED,
                        source_record=row["idhod"],
                    )
                    rejected["rejection_reason"] = "invalid_or_nonfinite_value"
                    output.append(rejected)
                    continue
                output.append(
                    _base_row(
                        code=muni,
                        year=CENSUS_2021_YEAR,
                        date_value=CENSUS_2021_DATE,
                        source_id=source_id,
                        level=level,
                        unit_value=mean_unit,
                        indicator_code=ukaz,
                        indicator=metric + "_mean",
                        indicator_label=row.get("ukaz_txt", ""),
                        metric=metric + "_mean",
                        dimensions={"category": "total"},
                        dimension_codes={"category": ""},
                        value=value,
                        raw=raw,
                        status=status if value is not None else Value.UNAVAILABLE,
                        source_record=row["idhod"],
                    )
                )
                continue
            if ukaz != indicator:
                raise ValueError(f"{source_id}: unexpected indicator {ukaz!r} at line {line}")
            label = _label(row.get(category_field + "_txt"))
            cat_code_field = (
                category_field + "_kod"
                if category_field + "_kod" in row
                else category_field + "_cis"
            )
            cat_code = (row.get(cat_code_field) or "").strip()
            if label == "total":
                cat_code = ""
            if not cat_code and label != "total":
                cat_code = LABEL_CODES.get(
                    {
                        "obydlenost": "occupancy",
                        "typ": "household_type",
                        "druh": "building_type",
                        "druhdomu": "building_type",
                    }.get(category_field, ""),
                    {},
                ).get(str(label).casefold(), "")
            if (
                expected_codes is not None
                and label != "total"
                and not _unknown(label)
                and cat_code not in expected_codes
            ):
                issues.append(
                    {
                        "check": "census_unexpected_category_code",
                        "source_id": source_id,
                        "municipality_code": muni,
                        "category": label,
                        "category_code": cat_code,
                        "status": Value.REJECTED,
                    }
                )
                invalid_groups.add((muni, ukaz))
                continue
            key = (muni, ukaz, label)
            raw = row["hodnota"]
            try:
                value, status = _number(raw, fractional=fractional)
            except ValueError as error:
                issues.append(
                    {
                        "check": "census_invalid_value",
                        "source_id": source_id,
                        "municipality_code": muni,
                        "record": row["idhod"],
                        "reason": str(error),
                        "status": Value.REJECTED,
                    }
                )
                invalid_groups.add((muni, ukaz))
                continue
            if key in seen:
                if seen[key] != (row["idhod"], raw):
                    issues.append(
                        {
                            "check": "census_conflicting_duplicate",
                            "source_id": source_id,
                            "municipality_code": muni,
                            "key": label,
                            "status": Value.REJECTED,
                        }
                    )
                    invalid_groups.add((muni, ukaz))
                else:
                    issues.append(
                        {
                            "check": "census_duplicate_alias",
                            "source_id": source_id,
                            "municipality_code": muni,
                            "record": row["idhod"],
                        }
                    )
                continue
            seen[key] = (row["idhod"], raw)
            grouped[muni][label] = value
            row_out = _base_row(
                code=muni,
                year=CENSUS_2021_YEAR,
                date_value=CENSUS_2021_DATE,
                source_id=source_id,
                level=level,
                unit_value=unit,
                indicator_code=ukaz,
                indicator=metric,
                indicator_label=row.get("ukaz_txt", ""),
                metric=metric,
                dimensions={"category": label},
                dimension_codes={"category": cat_code},
                value=value,
                raw=raw,
                status=status if value is not None else Value.UNAVAILABLE,
                source_record=row["idhod"],
                category_status="unknown_or_unspecified" if _unknown(label) else "reported",
            )
            output.append(row_out)
    for muni, cats in grouped.items():
        if "total" not in cats:
            issues.append(
                {
                    "check": "census_total_missing",
                    "source_id": source_id,
                    "municipality_code": muni,
                    "status": Value.LIMITED,
                }
            )
            incomplete_groups.add(muni)
            continue
        total = cats["total"]
        details = [v for k, v in cats.items() if k != "total"]
        if any(v is None for v in details):
            issues.append(
                {
                    "check": "census_incomplete_categories",
                    "source_id": source_id,
                    "municipality_code": muni,
                    "indicator": indicator,
                    "status": Value.LIMITED,
                }
            )
            incomplete_groups.add(muni)
        elif total is not None and sum(details) != total:
            issues.append(
                {
                    "check": "census_total_mismatch",
                    "source_id": source_id,
                    "municipality_code": muni,
                    "indicator": indicator,
                    "reported_total": total,
                    "category_sum": sum(details),
                    "status": Value.REJECTED,
                }
            )
            invalid_groups.add((muni, indicator))
    for row in output:
        if row["indicator_code"] != mean_indicator:
            row["denominator"] = grouped.get(row["municipality_code"], {}).get("total")
        if row["indicator_code"] != mean_indicator and (
            (row["municipality_code"], row["indicator_code"]) in invalid_groups
            or row["municipality_code"] in {g[0] for g in invalid_groups}
        ):
            row["status"], row["evidence_status"] = Value.REJECTED, Value.REJECTED
            row["rejection_reason"] = "category_total_or_value_validation_failed"
        elif row["municipality_code"] in incomplete_groups and row["status"] == Value.OBSERVED:
            row["status"] = Value.LIMITED
            row["evidence_status"] = Value.VALIDATED_WITH_LIMITATIONS
    return output, issues


def parse_simple_indicator(
    path,
    source_id,
    code,
    metric,
    codes,
    *,
    unit="value",
    label_field=None,
    fractional=False,
    geography_level="municipality",
    unit_value=None,
):
    output, issues, seen = [], [], set()
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        required = {"idhod", "hodnota", "ukaz_kod", "uzemi_cis", "uzemi_kod", "sldb_datum"}
        if not required <= set(reader.fieldnames or ()):
            raise ValueError(f"{source_id}: unsupported CSV schema")
        for line, row in enumerate(reader, 2):
            muni = row["uzemi_kod"]
            if row["uzemi_cis"] != "43" or muni not in codes:
                continue
            if row["sldb_datum"] != CENSUS_2021_DATE:
                raise ValueError(f"{source_id}: unexpected census reference date at line {line}")
            if row["ukaz_kod"] != code:
                continue
            key = (muni, row["ukaz_kod"])
            if key in seen:
                issues.append(
                    {
                        "check": "census_conflicting_duplicate",
                        "source_id": source_id,
                        "municipality_code": muni,
                        "status": Value.REJECTED,
                    }
                )
                continue
            seen.add(key)
            raw = row["hodnota"]
            try:
                value, status = _number(raw, fractional=fractional)
            except ValueError as error:
                issues.append(
                    {
                        "check": "census_invalid_value",
                        "source_id": source_id,
                        "municipality_code": muni,
                        "record": row["idhod"],
                        "reason": str(error),
                        "status": Value.REJECTED,
                    }
                )
                output.append(
                    _base_row(
                        code=muni,
                        year=CENSUS_2021_YEAR,
                        date_value=CENSUS_2021_DATE,
                        source_id=source_id,
                        level=geography_level,
                        unit_value=unit_value or unit,
                        indicator_code=code,
                        indicator=metric,
                        indicator_label=row.get("ukaz_txt", ""),
                        metric=metric,
                        dimensions={"category": "total"},
                        dimension_codes={"category": ""},
                        value=None,
                        raw=raw,
                        status=Value.REJECTED,
                        source_record=row["idhod"],
                    )
                )
                output[-1]["rejection_reason"] = "invalid_or_unavailable_value"
                continue
            output.append(
                _base_row(
                    code=muni,
                    year=CENSUS_2021_YEAR,
                    date_value=CENSUS_2021_DATE,
                    source_id=source_id,
                    level=geography_level,
                    unit_value=unit_value or unit,
                    indicator_code=code,
                    indicator=metric,
                    indicator_label=row.get("ukaz_txt", ""),
                    metric=metric,
                    dimensions={"category": "total"},
                    dimension_codes={"category": ""},
                    value=value,
                    raw=raw,
                    status=status if value is not None else Value.UNAVAILABLE,
                    source_record=row["idhod"],
                )
            )
    return output, issues


def parse_age_dataset(path, source_id, codes, *, buildings):
    """Validate Census 2021 construction/reconstruction period distributions."""
    expected_periods = set(CENSUS_2021_PERIODS)
    type_field = "druh_txt" if buildings else "druhdomu_txt"
    code_field = "druh_kod" if buildings else "druhdomu_kod"
    indicator = "occupied_building_age" if buildings else "occupied_dwelling_age"
    metric = "construction_or_reconstruction_period"
    level = "occupied_building" if buildings else "occupied_dwelling"
    unit_value = level
    rows, issues = [], []
    grouped = defaultdict(dict)
    rejected_groups = set()
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        required = {
            "idhod",
            "hodnota",
            "ukaz_kod",
            "uzemi_cis",
            "uzemi_kod",
            "sldb_datum",
            "obdobi_kod",
            "obdobi_txt",
            type_field,
            code_field,
        }
        if not required <= set(reader.fieldnames or ()):
            raise ValueError(f"{source_id}: unsupported age CSV schema")
        for line, row in enumerate(reader, 2):
            muni = row["uzemi_kod"]
            if row["uzemi_cis"] != "43" or muni not in codes:
                continue
            if row["sldb_datum"] != CENSUS_2021_DATE:
                raise ValueError(f"{source_id}: unexpected census reference date at line {line}")
            if row["ukaz_kod"] != ("2409" if buildings else "2607"):
                raise ValueError(f"{source_id}: unexpected age indicator at line {line}")
            if not re.fullmatch(r"[0-9]{6}", muni):
                issues.append(
                    {
                        "check": "census_invalid_geography",
                        "source_id": source_id,
                        "municipality_code": muni,
                        "status": Value.REJECTED,
                    }
                )
                continue
            period_code = (row.get("obdobi_kod") or "").strip()
            if (
                period_code not in expected_periods
                or row["obdobi_txt"] != CENSUS_2021_PERIODS[period_code]
            ):
                issues.append(
                    {
                        "check": "census_unexpected_age_period",
                        "source_id": source_id,
                        "municipality_code": muni,
                        "period_code": period_code,
                        "period_label": row["obdobi_txt"],
                        "status": Value.REJECTED,
                    }
                )
                type_guess = (row.get(code_field) or "").strip()
                if type_guess in CENSUS_2021_BUILDING_TYPES:
                    rejected_groups.add((muni, type_guess))
                continue
            type_code = (row.get(code_field) or "").strip()
            if type_code not in CENSUS_2021_BUILDING_TYPES:
                issues.append(
                    {
                        "check": "census_unexpected_building_type",
                        "source_id": source_id,
                        "municipality_code": muni,
                        "building_type_code": type_code,
                        "status": Value.REJECTED,
                    }
                )
                continue
            raw = row["hodnota"]
            try:
                value, status = _number(raw)
            except ValueError as error:
                issues.append(
                    {
                        "check": "census_invalid_value",
                        "source_id": source_id,
                        "municipality_code": muni,
                        "record": row["idhod"],
                        "reason": str(error),
                        "status": Value.REJECTED,
                    }
                )
                grouped.setdefault((muni, type_code), {})[period_code] = None
                rejected_groups.add((muni, type_code))
                continue
            key = (muni, type_code, period_code)
            if period_code in grouped[(muni, type_code)]:
                issues.append(
                    {
                        "check": "census_conflicting_duplicate",
                        "source_id": source_id,
                        "municipality_code": muni,
                        "key": key,
                        "status": Value.REJECTED,
                    }
                )
                grouped[(muni, type_code)][period_code] = None
                rejected_groups.add((muni, type_code))
                continue
            grouped[(muni, type_code)][period_code] = value
            rows.append(
                _base_row(
                    code=muni,
                    year=CENSUS_2021_YEAR,
                    date_value=CENSUS_2021_DATE,
                    source_id=source_id,
                    level=level,
                    unit_value=unit_value,
                    indicator_code=row["ukaz_kod"],
                    indicator=indicator,
                    indicator_label=row.get("ukaz_txt", ""),
                    metric=metric,
                    dimensions={
                        "building_type": CENSUS_2021_BUILDING_TYPES[type_code],
                        "period": CENSUS_2021_PERIODS[period_code],
                        "category": CENSUS_2021_PERIODS[period_code],
                    },
                    dimension_codes={
                        "building_type": type_code,
                        "period": period_code,
                        "category": period_code,
                    },
                    value=value,
                    raw=raw,
                    status=status if value is not None else Value.UNAVAILABLE,
                    source_record=row["idhod"],
                    category_status="unknown_or_unspecified" if period_code == "99" else "reported",
                )
            )
    for row in rows:
        bt = row["dimension_codes"]["building_type"]
        group = grouped.get((row["municipality_code"], bt), {})
        if (row["municipality_code"], bt) in rejected_groups:
            row["status"], row["evidence_status"] = Value.REJECTED, Value.REJECTED
            row["value"] = None
            row["denominator"] = None
            row["rejection_reason"] = "age_group_validation_failed"
            continue
        complete = set(group) == expected_periods and all(v is not None for v in group.values())
        if complete:
            denominator = sum(group.values())
            row["denominator"] = denominator
            for item in rows:
                if (
                    item["municipality_code"] == row["municipality_code"]
                    and item["dimension_codes"]["building_type"] == bt
                ):
                    item["denominator"] = denominator
        else:
            row["status"], row["evidence_status"] = Value.LIMITED, Value.VALIDATED_WITH_LIMITATIONS
            issues.append(
                {
                    "check": "census_incomplete_age_periods",
                    "source_id": source_id,
                    "municipality_code": row["municipality_code"],
                    "building_type_code": bt,
                    "status": Value.LIMITED,
                }
            )
    # Deduplicate issue entries per group.
    dedup = {}
    for item in issues:
        dedup[(item["check"], item.get("municipality_code"), item.get("building_type_code"))] = item
    return rows, list(dedup.values())


HOUSEHOLDS_2011 = {
    "vse10111": ("total", "Households"),
    "vse10121": ("one_family_total", "Households - 1 family"),
    "vse10131": (
        "couple_without_dependent_children",
        "Households - 1 family - complete - without dependent children",
    ),
    "vse10141": (
        "couple_with_dependent_children",
        "Households - 1 family - complete - with dependent children",
    ),
    "vse10151": (
        "single_parent_without_dependent_children",
        "Households - 1 family - incomplete - without dependent children",
    ),
    "vse10161": (
        "single_parent_with_dependent_children",
        "Households - 1 family - incomplete - with dependent children",
    ),
    "vse10171": ("two_or_more_families", "Households - 2 or more families"),
    "vse10181": ("single_person_households", "Single-person households"),
    "vse10191": ("multi_person_nonfamily_households", "Multi-person non-family households"),
}


def parse_households_2011(path, codes):
    """Read documented SLDB 2011 household counts from official archive.

    Official SLDB_2011 household documentation defines VSE10111 total households,
    VSE10121 one-family households, VSE10131/141 complete families without/with
    dependent children, VSE10151/161 incomplete families without/with dependent
    children, VSE10171 families with 2+ families, VSE10181 single-person and
    VSE10191 multi-person non-family households.
    """
    output, issues = [], []
    try:
        archive = ZipFile(path)
    except (OSError, ValueError, BadZipFile) as error:
        raise ValueError("Invalid SLDB 2011 household ZIP archive") from error
    rows = []
    with archive:
        members = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        if len(members) != 1:
            raise ValueError(f"Unexpected 2011 household archive: {members}")
        with archive.open(members[0]) as raw_stream:
            import io

            stream = io.TextIOWrapper(raw_stream, encoding="cp1250", newline="")
            reader = csv.DictReader(stream)
            required = {"typuz_naz", "nazev", "uzcis", "uzkod", *HOUSEHOLDS_2011}
            if not required <= set(reader.fieldnames or ()):
                raise ValueError("SLDB 2011 household archive lacks expected columns")
            for line, row in enumerate(reader, 2):
                code = row["uzkod"]
                if row["uzcis"] != "43" or code not in codes:
                    continue
                rows.append((line, code, row))
    by_code = defaultdict(list)
    for item in rows:
        by_code[item[1]].append(item)
    for code, items in by_code.items():
        if len(items) > 1:
            issues.append(
                {
                    "check": "census_2011_duplicate_municipality",
                    "source_id": "csu_sldb_2011_domacnosti",
                    "municipality_code": code,
                    "line": items[0][0],
                    "reason": f"duplicate_municipality_rows:{len(items)}",
                    "status": Value.REJECTED,
                }
            )
    for line, code, row in rows:
        if len(by_code[code]) > 1:
            continue
        if not re.fullmatch(r"[0-9]{6}", code):
            issues.append(
                {
                    "check": "census_invalid_geography",
                    "source_id": "csu_sldb_2011_domacnosti",
                    "municipality_code": code,
                    "status": Value.REJECTED,
                }
            )
            continue
        values = {}
        invalid = False
        for field in HOUSEHOLDS_2011:
            raw = row[field]
            try:
                value, status = _number(raw)
            except ValueError:
                issues.append(
                    {
                        "check": "census_invalid_value",
                        "source_id": "csu_sldb_2011_domacnosti",
                        "municipality_code": code,
                        "field": field,
                        "status": Value.REJECTED,
                    }
                )
                invalid = True
                break
            values[field] = (value, status, raw)
        total = values.get("vse10111", (None, None, None))[0]
        hierarchy_ok = not invalid
        if (
            hierarchy_ok
            and total is not None
            and all(values[field][0] is not None for field in HOUSEHOLDS_2011)
        ):
            one_family = values["vse10121"][0]
            if one_family != sum(
                values[field][0] for field in ("vse10131", "vse10141", "vse10151", "vse10161")
            ):
                hierarchy_ok = False
            if total != one_family + sum(
                values[field][0] for field in ("vse10171", "vse10181", "vse10191")
            ):
                hierarchy_ok = False
        if not hierarchy_ok:
            check = (
                "census_2011_household_hierarchy_mismatch"
                if not invalid
                else "census_invalid_value"
            )
            if not invalid:
                issues.append(
                    {
                        "check": check,
                        "source_id": "csu_sldb_2011_domacnosti",
                        "municipality_code": code,
                        "status": Value.REJECTED,
                    }
                )
        for field, (category, label) in HOUSEHOLDS_2011.items():
            if invalid:
                value, status, raw = None, Value.REJECTED, ""
            else:
                value, status, raw = values[field]
                if not hierarchy_ok:
                    status = Value.REJECTED
                    value = None
            row_out = _base_row(
                code=code,
                year=2011,
                date_value=CENSUS_2011_DATE,
                source_id="csu_sldb_2011_domacnosti",
                level="housekeeping_household",
                unit_value="housekeeping_household",
                indicator_code=field,
                indicator="household_count_2011" if field == "vse10111" else "household_type_2011",
                indicator_label=label,
                metric="household_count_2011" if field == "vse10111" else "household_type_2011",
                dimensions={"category": category},
                dimension_codes={"category": category},
                value=value,
                raw=raw,
                status=Value.REJECTED
                if not hierarchy_ok
                else (status if value is not None else Value.UNAVAILABLE),
                source_record=f"{members[0]}:{line}:{field}",
            )
            if field != "vse10111":
                row_out["denominator"] = total if hierarchy_ok else None
            if not hierarchy_ok:
                row_out["evidence_status"] = Value.REJECTED
                row_out["rejection_reason"] = (
                    "invalid_household_value" if invalid else "household_hierarchy_mismatch"
                )
            output.append(row_out)
    return output, issues


def load_census_history(path, codes):
    """Read official RSO06 municipal historical census population and house counts."""
    output, issues, seen = [], [], set()
    expected = {
        "2406HISTO": ("population", "registered_residence_2001_usual_residence_2011_2021"),
        "2409HISTO": ("houses", "census_house_count"),
    }
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        required = {
            "Ukazatel",
            "IndicatorType",
            "Datum platnosti územní struktury",
            "Uz0245h.OBEC",
            "Roky sčítání",
            "CASSCIT",
            "Hodnota",
            "Uz0245h.ORP",
        }
        if not required <= set(reader.fieldnames or ()):
            raise ValueError("RSO06: unsupported CSV schema")
        for line, row in enumerate(reader, 2):
            code = row["Uz0245h.OBEC"]
            year = row["Roky sčítání"]
            if code not in codes or year not in {"2001", "2011", "2021"}:
                continue
            indicator = expected.get(row["IndicatorType"])
            if indicator is None:
                continue
            census_year = int(year)
            key = (code, census_year, indicator[0])
            if key in seen:
                issues.append(
                    {
                        "check": "census_history_duplicate",
                        "municipality_code": code,
                        "year": census_year,
                        "indicator": indicator[0],
                        "status": Value.REJECTED,
                    }
                )
                continue
            seen.add(key)
            raw = row["Hodnota"]
            problems = []
            if not re.fullmatch(r"[0-9]{6}", code):
                problems.append("invalid_municipality_code")
            if row["CASSCIT"] != RSO06_REFERENCE_DATES[census_year]:
                problems.append("invalid_reference_date_code")
            validity = row.get("Datum platnosti územní struktury", "").strip()
            match = re.fullmatch(r"(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})", validity)
            if not match or int(match.group(3)) < 2001:
                problems.append("invalid_territory_validity")
            try:
                value, status = _number(raw)
            except ValueError as error:
                problems.append(f"invalid_value:{error}")
                value, status = None, Value.REJECTED
            if problems:
                issues.append(
                    {
                        "check": "census_history_validation_failed",
                        "municipality_code": code,
                        "year": census_year,
                        "indicator": indicator[0],
                        "problems": problems,
                        "status": Value.REJECTED,
                    }
                )
                status = Value.REJECTED
            output.append(
                {
                    "municipality_code": code,
                    "census_year": census_year,
                    "reference_date": row["CASSCIT"],
                    "source_id": "csu_census_history_rso06",
                    "indicator": indicator[0],
                    "definition": indicator[1],
                    "value": value if status != Value.REJECTED else None,
                    "raw_value": raw,
                    "status": status,
                    "evidence_status": status if status == Value.REJECTED else Value.VALIDATED,
                    "unit": "people" if indicator[0] == "population" else "houses",
                    "source_record": f"RSO06:{line}",
                    "territory_validity": validity,
                    "territory_basis": "RSO06_current_territory_harmonized_series",
                    "rejection_reason": ";".join(problems) if problems else None,
                }
            )
    return output, issues


def load_2025_completions(path, codes):
    """Read official 2025 BVZ municipal completed-dwellings table (1997-2025)."""
    from municipal_framework.cz import rud_sources

    sheets = dict(rud_sources.read_xlsx_rows(path))
    if "roky" not in sheets:
        raise ValueError("2025 BVZ completions workbook lacks 'roky' sheet")
    rows = sheets["roky"]
    if len(rows) < 3:
        raise ValueError("2025 BVZ completions workbook is incomplete")
    header = rows[2]
    years = {}
    for index, raw in enumerate(header):
        match = re.match(r"(\d{4})", str(raw))
        if match:
            years[int(match.group(1))] = index
    if 2025 not in years or not all(year in years for year in range(2010, 2026)):
        raise ValueError("2025 BVZ completions workbook has unexpected year columns")
    output, issues, seen = [], [], set()
    for line, row in enumerate(rows[3:], 4):
        code = str(row[0]).strip() if row else ""
        if code not in codes:
            continue
        if not re.fullmatch(r"[0-9]{6}", code):
            issues.append(
                {
                    "check": "completions_invalid_geography",
                    "municipality_code": code,
                    "status": Value.REJECTED,
                }
            )
            continue
        if code in seen:
            issue = {"check": "completions_duplicate", "municipality_code": code}
            issues.append({**issue, "status": Value.REJECTED})
            # Reject all rows for this code.
            for item in output:
                if item["municipality_code"] == code:
                    item["status"], item["evidence_status"], item["value"] = (
                        Value.REJECTED,
                        Value.REJECTED,
                        None,
                    )
                    item["rejection_reason"] = "duplicate_municipality"
            continue
        seen.add(code)
        for year, column in sorted(years.items()):
            if year < 2010:
                continue
            raw = row[column] if column < len(row) else ""
            text = str(raw).strip()
            if text in {"-", ""}:
                value, status = 0, Value.OBSERVED
            else:
                try:
                    value, status = _number(text)
                except ValueError as error:
                    issues.append(
                        {
                            "check": "completions_invalid_value",
                            "municipality_code": code,
                            "year": year,
                            "reason": str(error),
                            "status": Value.REJECTED,
                        }
                    )
                    output.append(
                        {
                            "municipality_code": code,
                            "year": year,
                            "source_id": "csu_bvz_completions_2025",
                            "completed_dwellings": None,
                            "raw_value": text,
                            "status": Value.REJECTED,
                            "evidence_status": Value.REJECTED,
                            "source_record": f"roky:{line}:{column}",
                            "rejection_reason": str(error),
                        }
                    )
                    continue
            output.append(
                {
                    "municipality_code": code,
                    "year": year,
                    "source_id": "csu_bvz_completions_2025",
                    "completed_dwellings": value,
                    "raw_value": text,
                    "status": status,
                    "evidence_status": Value.VALIDATED,
                    "source_record": f"roky:{line}:{column}",
                }
            )
    return output, issues
