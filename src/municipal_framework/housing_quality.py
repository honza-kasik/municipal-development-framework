"""Public census and RÚIAN housing attributes with explicit units and missingness."""

import csv
import re
from collections import Counter, defaultdict
from io import TextIOWrapper
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from municipal_framework.status_rules import Value


def number(value):
    if not value or value.strip() in {"-", ".", "x", "X", "NA"}:
        return None
    if not re.fullmatch(r"[0-9]+(?:\.0+)?", value.strip()):
        raise ValueError(f"Unexpected count representation {value!r}")
    return int(value.split(".")[0])


def attribute_row(
    code, source, unit, metric, group, value, *, part="", denominator=None, status=Value.OBSERVED
):
    return dict(
        municipality_code=code,
        settlement_part_code=part,
        source_id=source,
        unit=unit,
        indicator=metric,
        category=group,
        value=value,
        denominator=denominator,
        evidence_status="unknown" if value is None else status,
    )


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
CENSUS_2021_BUILDING_TYPES = {
    "": "all",
    "4": "Bytové domy",
    "51": "Rodinné domy",
    "55": "Ostatní budovy (bez rodinných a bytových domů)",
}


CENSUS_2011_AGE = {
    "717": "1919 a dříve",
    "718": "1920-1970",
    "719": "1971-1980",
    "7110": "1981-1990",
    "7111": "1991-2000",
    "7112": "2001-2011",
}
CENSUS_TYPES = {
    "1": "all",
    "2": "Rodinné domy",
    "3": "Bytové domy",
    "4": "Ostatní budovy (bez rodinných a bytových domů)",
}
CENSUS_2011_DWELLINGS = {
    "811": ("occupancy", "occupied"),
    "812": ("tenure", "owner_of_building"),
    "813": ("tenure", "owner_of_dwelling"),
    "814": ("tenure", "rental"),
    "815": ("tenure", "cooperative"),
    "816": ("habitable_rooms_2011", "1"),
    "817": ("habitable_rooms_2011", "2"),
    "818": ("habitable_rooms_2011", "3"),
    "819": ("habitable_rooms_2011", "4"),
    "8110": ("habitable_rooms_2011", "5+"),
}


def census_houses_2011(path, codes, issues=None):
    """Parse official SLDB 2011 house/dwelling archive with documented column assumptions.

    Official dataset documentation (SLDB_BYTY.htm): uzcis 43 = municipalities, vse7111-4 =
    all houses by type, vse7121-4 = occupied houses by type (all/family/apartment/other),
    vse7171..vse71124 = occupied houses by construction/reconstruction period and type,
    vse8111-4 = occupied dwellings by type, vse812-815 = tenure categories, vse816-8110 =
    dwelling size categories.
    """
    characteristics, ages = [], []
    source = "census_2011_houses_dwellings"
    geography = {("43", c) for c in codes}
    suffixes = tuple(CENSUS_TYPES)
    required = {"typuz_naz", "nazev", "uzcis", "uzkod"}
    for suffix in suffixes:
        required.add(f"vse712{suffix}")
        required.update(f"vse{key}{suffix}" for key in CENSUS_2011_AGE)
        required.update(f"vse{key}{suffix}" for key in CENSUS_2011_DWELLINGS)

    def reject(line, code, reason, *, check="census_2011_row_rejected"):
        if issues is not None:
            issues.append(
                {
                    "check": check,
                    "source_id": "csu_sldb_2011_domybyty",
                    "municipality_code": code,
                    "line": line,
                    "reason": reason,
                    "status": Value.REJECTED,
                }
            )

    try:
        archive = ZipFile(path)
    except (BadZipFile, OSError) as error:
        raise ValueError("Invalid SLDB 2011 houses/dwellings ZIP archive") from error
    rows = []
    with (
        archive,
        TextIOWrapper(archive.open("SLDB_DOMYBYTY.CSV"), encoding="cp1250") as stream,
    ):
        reader = csv.DictReader(stream)
        if not required <= set(reader.fieldnames or ()):
            raise ValueError("SLDB 2011 houses/dwellings archive lacks expected columns")
        optional_total_houses = all(
            f"vse711{suffix}" in (reader.fieldnames or ()) for suffix in suffixes
        )
        for line, row in enumerate(reader, 2):
            code = row.get("uzkod", "")
            if (row.get("uzcis"), code) not in geography:
                continue
            rows.append((line, code, row))
    # Quarantine any municipality appearing more than once before emitting observations.
    by_code = defaultdict(list)
    for item in rows:
        by_code[item[1]].append(item)
    for code, items in by_code.items():
        if len(items) > 1:
            reject(
                items[0][0],
                code,
                f"duplicate_municipality_rows:{len(items)}",
                check="census_2011_duplicate_municipality",
            )
    for line, code, row in rows:
        if len(by_code[code]) > 1:
            continue
        if not re.fullmatch(r"[0-9]{6}", code):
            reject(line, code, "invalid_municipality_code")
            continue
        try:
            values = {
                name: number(row[name])
                for name in required - {"typuz_naz", "nazev", "uzcis", "uzkod"}
            }
        except ValueError:
            reject(line, code, "invalid_count_value")
            continue
        if optional_total_houses:
            for suffix in suffixes:
                values[f"vse711{suffix}"] = number(row[f"vse711{suffix}"])
        invalid_reason = None
        # Supported additive identities across exclusive building/dwelling types.
        occupied_houses = values["vse7121"]
        type_houses = [values[f"vse712{suffix}"] for suffix in ("2", "3", "4")]
        if (
            occupied_houses is not None
            and all(value is not None for value in type_houses)
            and occupied_houses != sum(type_houses)
        ):
            invalid_reason = "occupied_house_type_total_mismatch"
        occupied_dwellings = values["vse8111"]
        type_dwellings = [values[f"vse811{suffix}"] for suffix in ("2", "3", "4")]
        if (
            invalid_reason is None
            and occupied_dwellings is not None
            and all(value is not None for value in type_dwellings)
            and occupied_dwellings != sum(type_dwellings)
        ):
            invalid_reason = "occupied_dwelling_type_total_mismatch"
        if invalid_reason is None and optional_total_houses:
            total_houses = values["vse7111"]
            all_type_houses = [values[f"vse711{suffix}"] for suffix in ("2", "3", "4")]
            if (
                total_houses is not None
                and all(value is not None for value in all_type_houses)
                and total_houses != sum(all_type_houses)
            ):
                invalid_reason = "house_type_total_mismatch"
            elif (
                total_houses is not None
                and occupied_houses is not None
                and occupied_houses > total_houses
            ):
                invalid_reason = "occupied_houses_exceed_total_houses"
            else:
                for suffix in suffixes:
                    total = values[f"vse711{suffix}"]
                    occupied = values[f"vse712{suffix}"]
                    if total is not None and occupied is not None and occupied > total:
                        invalid_reason = "occupied_houses_exceed_total_houses"
                        break
        if invalid_reason is None:
            for suffix in suffixes:
                occupied = values[f"vse712{suffix}"]
                bands = {
                    period: values[f"vse{key}{suffix}"] for key, period in CENSUS_2011_AGE.items()
                }
                if (
                    occupied is not None
                    and all(value is not None for value in bands.values())
                    and sum(bands.values()) > occupied
                ):
                    invalid_reason = "building_age_bands_exceed_occupied_stock"
                    break
                denominator = values[f"vse811{suffix}"]
                if denominator is not None:
                    for keys, reason in (
                        (("812", "813", "814", "815"), "tenure_category_exceeds_denominator"),
                        (("816", "817", "818", "819", "8110"), "room_category_exceeds_denominator"),
                    ):
                        counts = [
                            values[f"vse{key}{suffix}"]
                            for key in keys
                            if values[f"vse{key}{suffix}"] is not None
                        ]
                        if any(count > denominator for count in counts):
                            invalid_reason = reason
                            break
                        if sum(counts) > denominator:
                            invalid_reason = reason.replace(
                                "exceeds_denominator", "sum_exceeds_denominator"
                            )
                            break
                    if invalid_reason:
                        break
        if invalid_reason:
            reject(line, code, invalid_reason)
            continue
        for suffix, building_type in CENSUS_TYPES.items():
            occupied = values[f"vse712{suffix}"]
            bands = {period: values[f"vse{key}{suffix}"] for key, period in CENSUS_2011_AGE.items()}
            if occupied is not None and all(n is not None for n in bands.values()):
                residual = occupied - sum(bands.values())
                if residual < 0:
                    reject(line, code, "building_age_bands_exceed_occupied_stock")
                    ages[:] = [item for item in ages if item["municipality_code"] != code]
                    characteristics[:] = [
                        item for item in characteristics if item["municipality_code"] != code
                    ]
                    break
                bands["Nezjištěno – residual"] = residual
            for period, count in bands.items():
                ages.append(
                    {
                        **attribute_row(
                            code,
                            source,
                            "occupied_building",
                            "construction_or_reconstruction_period",
                            period,
                            count,
                            denominator=occupied,
                            status=Value.CALCULATED if "residual" in period else Value.OBSERVED,
                        ),
                        "building_type": building_type,
                    }
                )
            denominator = values[f"vse811{suffix}"]
            for key, (metric, category) in CENSUS_2011_DWELLINGS.items():
                characteristics.append(
                    {
                        **attribute_row(
                            code,
                            source,
                            "occupied_dwelling",
                            metric,
                            category,
                            values[f"vse{key}{suffix}"],
                            denominator=denominator,
                        ),
                        "building_type": building_type,
                    }
                )
    return characteristics, ages


CODELISTS = {
    "DruhKonstrukceKod": "DruhyKonstrukce",
    "PripojeniKanalizaceKod": "PripojeniKanalizace",
    "PripojeniPlynKod": "PripojeniPlynu",
    "PripojeniVodovodKod": "PripojeniVody",
    "VybaveniVytahemKod": "VybaveniVytahu",
    "ZpusobVytapeniKod": "ZpusobyVytapeni",
    "ZpusobVyuzitiKod": "ZpusobyVyuzitiObjektu",
}


def xml_root(path):
    with ZipFile(path) as archive:
        files = [n for n in archive.namelist() if n.lower().endswith(".xml")]
        if len(files) != 1:
            raise ValueError(f"Unexpected VFR archive members: {files}")
        return ElementTree.parse(archive.open(files[0])).getroot()


def vfr_codes(path):
    data = xml_root(path).find("./{*}Data")
    if data is None:
        raise ValueError("Missing VFR Data container in codelist archive")
    output = {}
    for field, collection in CODELISTS.items():
        rows = data.find(f"{{*}}{collection}")
        if rows is None:
            raise ValueError(f"Missing VFR codelist {collection}")
        output[field] = {r.findtext("{*}Kod"): r.findtext("{*}Nazev") for r in rows}
    return output


def coordinates(text):
    values = tuple(map(float, text.split()))
    if len(values) % 2:
        raise ValueError("Unexpected VFR coordinate dimension")
    return list(zip(values[::2], values[1::2], strict=True))


def _repair_footprint(poly):
    from shapely import make_valid

    repaired = make_valid(poly)
    if repaired is None or repaired.is_empty or not repaired.is_valid:
        return None
    if repaired.geom_type in {"Polygon", "MultiPolygon"}:
        return repaired
    if repaired.geom_type == "GeometryCollection":
        polygons = [
            part for part in repaired.geoms if part.geom_type in {"Polygon", "MultiPolygon"}
        ]
        if not polygons:
            return None
        from shapely import union_all

        merged = union_all(polygons)
        if merged.geom_type in {"Polygon", "MultiPolygon"} and merged.is_valid:
            return merged
        return None
    return None


def vfr_geometry(element, *, repair=False):
    from shapely import Point, Polygon, union_all

    geom = element.find("{*}Geometrie")
    if geom is None:
        return None, None, "footprint_missing"
    point = geom.find("./{*}DefinicniBod/{*}Point")
    surface = geom.find("./{*}OriginalniHranice/{*}MultiSurface")
    for item in (point, surface):
        if item is not None and item.get("srsName") != "urn:ogc:def:crs:EPSG::5514":
            raise ValueError("Unexpected VFR coordinate system")
    position = Point(coordinates(point.findtext("{*}pos"))[0]) if point is not None else None
    if surface is None:
        return position, None, "footprint_missing"
    if surface.find(".//{*}ArcString") is not None:
        return position, None, "curved_footprint_excluded"
    polygons = []
    repaired = False
    for poly in surface.findall(".//{*}Polygon"):
        outside = poly.findtext("./{*}exterior/{*}LinearRing/{*}posList")
        if outside is None or poly.find(".//{*}Ring") is not None:
            return position, None, "unsupported_footprint_excluded"
        holes = [
            coordinates(x.text) for x in poly.findall("./{*}interior/{*}LinearRing/{*}posList")
        ]
        p = Polygon(coordinates(outside), holes)
        if not p.is_valid:
            if not repair:
                return position, None, "invalid_footprint_excluded"
            fixed = _repair_footprint(p)
            if fixed is None:
                return position, None, "invalid_footprint_excluded"
            polygons.append(fixed)
            repaired = True
        else:
            polygons.append(p)
    status = (
        "repaired_footprint"
        if repaired and polygons
        else "verified_polygon"
        if polygons
        else "footprint_missing"
    )
    return position, union_all(polygons) if polygons else None, status


def vfr_buildings(path, codes, geometry=False, *, repair=False, quarantine=False, issues=None):
    data = xml_root(path).find("./{*}Data/{*}StavebniObjekty")
    if data is None:
        raise ValueError("Missing VFR StavebniObjekty data container")
    buildings = []
    seen = set()
    duplicates = set()
    duplicate_skips = 0
    missing_ids = 0
    for element in data:
        identifier = element.findtext("{*}Kod")
        if not identifier:
            if not quarantine:
                raise ValueError("Missing or repeated VFR building identifier")
            missing_ids += 1
            continue
        if identifier in seen:
            if not quarantine:
                raise ValueError("Missing or repeated VFR building identifier")
            duplicates.add(identifier)
            duplicate_skips += 1
            continue
        seen.add(identifier)
        fields = {}
        for attribute, definitions in codes.items():
            raw = element.findtext(f"{{*}}{attribute}")
            if raw is not None and raw not in definitions:
                raise ValueError(f"Unknown VFR codelist value {attribute}={raw}")
            name = definitions.get(raw)
            fields[attribute] = None if name and name.casefold().startswith("nezji") else name
        point, footprint, geometry_status = (
            vfr_geometry(element, repair=repair) if geometry else (None, None, "not_loaded")
        )
        buildings.append(
            dict(
                id=identifier,
                part=element.findtext("./{*}CastObce/{*}Kod"),
                residential_type={"6": "apartment", "7": "family", "3": "residential_other"}.get(
                    element.findtext("{*}ZpusobVyuzitiKod")
                ),
                completion_year=number((element.findtext("{*}Dokonceni") or "")[:4]),
                dwelling_count=number(element.findtext("{*}PocetBytu")),
                floor_count=number(element.findtext("{*}PocetPodlazi")),
                footprint_area_m2=number(element.findtext("{*}ZastavenaPlocha")),
                point=point,
                footprint=footprint,
                geometry_status=geometry_status,
                **fields,
            )
        )
    if quarantine and (duplicates or missing_ids):
        before = len(buildings)
        buildings = [item for item in buildings if item["id"] not in duplicates]
        removed_duplicates = before - len(buildings)
        if issues is not None:
            if duplicates:
                issues.append(
                    {
                        "check": "duplicate_building_id_quarantined",
                        "layer": "vfr_buildings",
                        "status": Value.REJECTED,
                        "affected_count": removed_duplicates + duplicate_skips,
                        "distinct_keys": len(duplicates),
                        "detail": "VFR buildings with repeated Kod quarantined",
                    }
                )
            if missing_ids:
                issues.append(
                    {
                        "check": "missing_building_id_excluded",
                        "layer": "vfr_buildings",
                        "status": Value.REJECTED,
                        "affected_count": missing_ids,
                        "detail": "VFR buildings without Kod excluded",
                    }
                )
    return buildings


def registry_summary(code, buildings, parts=False):
    variables = [
        *CODELISTS,
        "completion_year",
        "dwelling_count",
        "floor_count",
        "footprint_area_m2",
        "geometry_status",
    ]
    groups = defaultdict(list)
    for r in buildings:
        if r["residential_type"] is None:
            continue
        groups["", "all"].append(r)
        groups["", r["residential_type"]].append(r)
        if parts and r["part"]:
            groups[r["part"], "all"].append(r)
            groups[r["part"], r["residential_type"]].append(r)
    for (part, form), items in sorted(groups.items()):
        for variable in variables:
            values = Counter(r[variable] for r in items)
            yield {
                **attribute_row(
                    code,
                    f"vfr_{code}",
                    "registered_building",
                    variable,
                    "coverage",
                    len(items) - values[None],
                    part=part,
                    denominator=len(items),
                    status=Value.CALCULATED,
                ),
                "building_type": form,
            }
            for value, n in sorted(values.items(), key=lambda x: str(x[0])):
                row = attribute_row(
                    code,
                    f"vfr_{code}",
                    "registered_building",
                    variable,
                    value if value is not None else "unknown",
                    n,
                    part=part,
                    denominator=len(items),
                )
                yield {**row, "building_type": form}
