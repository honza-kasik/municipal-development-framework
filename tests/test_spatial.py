# ruff: noqa: E501
import csv
import hashlib
import io
import json
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

pytest.importorskip("geopandas")
pytest.importorskip("shapely")

import geopandas as gpd
from shapely import affinity
from shapely.geometry import Point, Polygon, box

from municipal_framework import housing_quality, spatial, spatial_capacity, spatial_layers
from municipal_framework.cz import spatial_sources

CODE = "999999"
NAME = "Testov"
DISTRICT = "Okres Test"
ORP = "ORP TEST"
OFFSET_X = -570000.0
OFFSET_Y = -1100000.0
DATE = "2026-10-01"


def _zip_write(archive, name, payload):
    info = zipfile.ZipInfo(name, date_time=(2026, 10, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    archive.writestr(info, payload)


def _xy(x, y):
    return OFFSET_X + x, OFFSET_Y + y


def _box(x1, y1, x2, y2):
    a, b = _xy(x1, y1)
    c, d = _xy(x2, y2)
    return box(a, b, c, d)


def _point(x, y):
    return Point(*_xy(x, y))


def _cadastre_layers(kind="clean"):
    # Geometry and attribute tables joined by ID_2.
    geometries = [
        {"ID_2": "110001", "KATUZE_KOD": 100001, "OBEC_KOD": 999999},
        {"ID_2": "110002", "KATUZE_KOD": 100001, "OBEC_KOD": 999999},
    ]
    geoms = [_box(0, 0, 250, 1000), _box(250, 0, 500, 1000)]
    if kind == "overlap":
        geoms[1] = _box(240, 0, 490, 1000)
    attributes = [
        {"ID_2": "110001", "KATUZE_KOD": 100001, "PAR_VYMERA": 250000, "DRUPOZ_KOD": 2, "ZPVYPA_KOD": None},
        {"ID_2": "110002", "KATUZE_KOD": 100001, "PAR_VYMERA": 250000, "DRUPOZ_KOD": 13, "ZPVYPA_KOD": None},
    ]
    attrs_geom = [_point(100, 500), _point(350, 500)]
    if kind in {"duplicate_parcel", "local_cross_geometry"}:
        geometries.append(dict(geometries[1]))
        geoms.append(geoms[1])
    if kind == "local_cross_attribute":
        attributes.append(dict(attributes[1]))
        attrs_geom.append(attrs_geom[1])
    if kind == "geometry_only":
        attributes = attributes[:1]
        attrs_geom = attrs_geom[:1]
    if kind == "attribute_only":
        attributes.append(
            {"ID_2": "119999", "KATUZE_KOD": 100001, "PAR_VYMERA": 700, "DRUPOZ_KOD": 14, "ZPVYPA_KOD": None}
        )
        attrs_geom.append(_point(450, 500))
    if kind == "attribute_only_geom_missing":
        # Attribute record without geometry (same as attribute_only case).
        attributes.append(
            {"ID_2": "119998", "KATUZE_KOD": 100001, "PAR_VYMERA": 800, "DRUPOZ_KOD": 14, "ZPVYPA_KOD": None}
        )
        attrs_geom.append(_point(460, 500))
    return geometries, geoms, attributes, attrs_geom


def _cadastre_zip(path, district, kind="clean"):
    geometries, geoms, attributes, attrs_geom = _cadastre_layers("clean" if district == "100002" else kind)
    if district == "100002":
        geometries = [
            {"ID_2": "120001", "KATUZE_KOD": 100002, "OBEC_KOD": 999999},
            {"ID_2": "120002", "KATUZE_KOD": 100002, "OBEC_KOD": 999999},
        ]
        geoms = [_box(500, 0, 750, 1000), _box(750, 0, 1000, 1000)]
        attributes = [
            {"ID_2": "120001", "KATUZE_KOD": 100002, "PAR_VYMERA": 250000, "DRUPOZ_KOD": 13, "ZPVYPA_KOD": None},
            {"ID_2": "120002", "KATUZE_KOD": 100002, "PAR_VYMERA": 250000, "DRUPOZ_KOD": 14, "ZPVYPA_KOD": None},
        ]
        attrs_geom = [_point(600, 500), _point(800, 500)]
        if kind == "cross_district_duplicate_attribute":
            attributes.append(
                {"ID_2": "110001", "KATUZE_KOD": 100002, "PAR_VYMERA": 999, "DRUPOZ_KOD": 14, "ZPVYPA_KOD": None}
            )
            attrs_geom.append(_point(700, 500))
        elif kind in {"cross_district_duplicate_geometry", "local_cross_geometry"}:
            geometries.append(
                {
                    "ID_2": "110001"
                    if kind == "cross_district_duplicate_geometry"
                    else "110002",
                    "KATUZE_KOD": 100002,
                    "OBEC_KOD": 999999,
                }
            )
            geoms.append(_box(500, 0, 550, 1000))
        elif kind == "local_cross_attribute":
            attributes.append(
                {
                    "ID_2": "110002",
                    "KATUZE_KOD": 100002,
                    "PAR_VYMERA": 999,
                    "DRUPOZ_KOD": 14,
                    "ZPVYPA_KOD": None,
                }
            )
            attrs_geom.append(_point(700, 500))
        elif kind == "wrong_membership":
            geometries.append(
                {"ID_2": "129999", "KATUZE_KOD": 100001, "OBEC_KOD": 999999}
            )
            geoms.append(_box(500, 0, 550, 1000))
        elif kind == "cross_district_overlap":
            geoms[0] = _box(490, 0, 750, 1000)
            attributes[0]["PAR_VYMERA"] = 260000
        elif kind == "invalid_coordinates":
            delta_x = 14.0 - min(geometry.bounds[0] for geometry in geoms)
            delta_y = 49.0 - min(geometry.bounds[1] for geometry in geoms)
            geoms = [affinity.translate(g, delta_x, delta_y) for g in geoms]
            attrs_geom = [affinity.translate(g, delta_x, delta_y) for g in attrs_geom]
    tmp = Path(path).parent / f"tmp_cad_{district}"
    tmp.mkdir(parents=True, exist_ok=True)
    files = []
    for layer, columns, records, geometry in (
        ("PARCELY_KN_P", ["ID_2", "KATUZE_KOD", "OBEC_KOD"], geometries, geoms),
        (
            "PARCELY_KN_DEF",
            ["ID_2", "KATUZE_KOD", "PAR_VYMERA", "DRUPOZ_KOD", "ZPVYPA_KOD"],
            attributes,
            attrs_geom,
        ),
    ):
        frame = gpd.GeoDataFrame(records, columns=columns, geometry=geometry, crs="EPSG:5514")
        frame.to_file(tmp / f"{layer}.shp", driver="ESRI Shapefile")
    for part in sorted(tmp.iterdir()):
        if part.is_file():
            files.append(part)
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for part in files:
            _zip_write(archive, f"{district}/{part.name}", part.read_bytes())


def _uhdp_csv(rows):
    categories = ["2", "3", "4", "5", "6", "7", "10", "11", "13", "14"]
    header = [
        "KU_KOD",
        "KU_NAZEV",
        "CELKOVY_POCET_PARCEL",
        "CELKOVA_VYMERA",
    ]
    for code in categories:
        header.extend([f"Kategorie({code})-počet parcel", f"Kategorie({code})-výměra"])
    stream = io.StringIO()
    writer = csv.writer(stream, delimiter=";", lineterminator="\n")
    writer.writerow(header)
    for code, name, values in rows:
        total_count = sum(item[0] for item in values.values())
        total_area = sum(item[1] for item in values.values())
        line = [code, name, total_count, total_area]
        for category in categories:
            count, area = values.get(category, (0, 0))
            line.extend([count, area])
        writer.writerow(line)
    return stream.getvalue().encode("cp1250")


def _uhdp_zip(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        _zip_write(archive, "UHDP-20261001/UHDP-20261001.csv", _uhdp_csv(rows))


def _codebook_zip(path):
    text = (
        "KOD;NAZEV;ZEMEDELSKA_KULTURA;PLATNOST_OD;PLATNOST_DO;ZKRATKA;TYPPPD_KOD;STAVEBNI_PARCELA;POVINNA_OCHRANA_POZ;POVINNY_ZPUSOB_VYUZ\n"
        "2;orná půda;a;01.01.1993;;orná půda;;n;27;n\n"
        "3;chmelnice;a;01.01.1993;;chmelnice;;n;27;n\n"
        "4;vinice;a;01.01.1993;;vinice;;n;27;n\n"
        "5;zahrada;a;01.01.1993;;zahrada;;n;27;n\n"
        "6;ovocný sad;a;01.01.1993;;ovoc. sad;;n;27;n\n"
        "7;trvalý travní porost;a;01.01.1993;;travní p.;;n;27;n\n"
        "8;trvalý travní porost;a;01.01.1993;01.09.2000;travní p.;;n;27;n\n"
        "10;lesní pozemek;n;01.01.1993;;lesní poz;;n;26;n\n"
        "11;vodní plocha;n;01.01.1993;;vodní pl.;;n;;a\n"
        "13;zastavěná plocha a nádvoří;n;01.01.1993;;zast. pl.;;n;;n\n"
        "14;ostatní plocha;n;01.01.1993;;ostat.pl.;;n;;n\n"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        _zip_write(archive, "SC_D_POZEMKU.csv", text.encode("cp1250"))


def _poslist(polygon):
    coords = list(polygon.exterior.coords)
    return " ".join(f"{x:.2f} {y:.2f}" for x, y in coords)


def _vfr_building_xml(building, polygons=None, point=None, omit_completion=False):
    coord = point or building["point"]
    element = ET.Element("StavebniObjekt")
    ET.SubElement(element, "Kod").text = building["id"]
    ET.SubElement(element, "ZpusobVyuzitiKod").text = building["use"]
    part = ET.SubElement(element, "CastObce")
    ET.SubElement(part, "Kod").text = building["part"]
    if not omit_completion:
        ET.SubElement(element, "Dokonceni").text = f"{building['completion']}-01-01"
    ET.SubElement(element, "PocetBytu").text = str(building["dwellings"])
    ET.SubElement(element, "PocetPodlazi").text = str(building["floors"])
    ET.SubElement(element, "ZastavenaPlocha").text = str(building["registered_footprint"])
    geometry = ET.SubElement(element, "Geometrie")
    definition = ET.SubElement(geometry, "DefinicniBod")
    point_el = ET.SubElement(
        definition,
        "Point",
        srsName="urn:ogc:def:crs:EPSG::5514",
        srsDimension="2",
    )
    x, y = coord.x, coord.y
    ET.SubElement(point_el, "pos").text = f"{x:.2f} {y:.2f}"
    if polygons is not None:
        surface = ET.SubElement(
            ET.SubElement(geometry, "OriginalniHranice"),
            "MultiSurface",
            srsName="urn:ogc:def:crs:EPSG::5514",
            srsDimension="2",
        )
        for polygon in polygons:
            surface_member = ET.SubElement(surface, "surfaceMember")
            poly = ET.SubElement(surface_member, "Polygon")
            exterior = ET.SubElement(poly, "exterior")
            ring = ET.SubElement(exterior, "LinearRing")
            ET.SubElement(ring, "posList").text = _poslist(polygon)
    return element


def _vfr_header(parent, file_type, mode=None):
    header = ET.SubElement(parent, "Hlavicka")
    version = "9.9" if mode == "bad_version" else "3.1"
    record_type = "Neplatne" if mode == "bad_record_type" else "Platne"
    batch_type = "Zmenova" if mode == "bad_batch_type" else "Plna"
    file_type_value = "ST_UCIS" if mode == "wrong_type" else file_type
    ET.SubElement(header, "VerzeVFR").text = version
    ET.SubElement(header, "TypZaznamu").text = record_type
    ET.SubElement(header, "TypDavky").text = batch_type
    ET.SubElement(header, "TypSouboru").text = file_type_value
    ET.SubElement(header, "Datum").text = f"{DATE}T13:00:00"
    if mode != "missing_isui":
        validity = ET.SubElement(header, "PlatnostDatK")
        validity_date = "2026-09-30" if mode == "bad_date" else DATE
        ET.SubElement(validity, "ISUI").text = f"{validity_date}T12:00:00"


def _vfr_buildings_zip(path, kind="clean", outside=False, header_mode=None, bad_coordinates=False):
    buildings = [
        {
            "id": "60000000001",
            "part": "800001",
            "use": "7",
            "completion": 2000,
            "dwellings": 1,
            "floors": 2,
            "registered_footprint": 90,
            "point": _point(100, 300),
            "polygons": [_box(95, 295, 105, 304)],
        },
        {
            "id": "60000000002",
            "part": "800001",
            "use": "7",
            "completion": 2010,
            "dwellings": 1,
            "floors": 2,
            "registered_footprint": 100,
            "point": _point(150, 300),
            "polygons": [_box(145, 295, 155, 305)],
        },
        {
            "id": "60000000003",
            "part": "800002",
            "use": "7",
            "completion": 2020,
            "dwellings": 1,
            "floors": 1,
            "registered_footprint": 80,
            "point": _point(350, 300),
            "polygons": [_box(346, 296, 354, 306)],
        },
        {
            "id": "60000000004",
            "part": "800003",
            "use": "6",
            "completion": 1980,
            "dwellings": 12,
            "floors": 5,
            "registered_footprint": 600,
            "point": _point(600, 300),
            "polygons": [_box(590, 290, 600, 300), _box(602, 290, 612, 300)],
        },
        {
            "id": "60000000005",
            "part": "800001",
            "use": "7",
            "completion": 2022,
            "dwellings": 1,
            "floors": 2,
            "registered_footprint": 85,
            "point": _point(130, 350),
            "polygons": [_box(125, 345, 135, 355)],
        },
        {
            "id": "60000000006",
            "part": "800001",
            "use": "7",
            "completion": 2018,
            "dwellings": 1,
            "floors": 2,
            "registered_footprint": 95,
            "point": _point(170, 350),
            "polygons": [_box(165, 345, 175, 355)],
        },
    ]
    if kind == "missing_vfr_attrs":
        buildings[2] = {**buildings[2], "completion": None, "dwellings": None}
    if kind == "duplicate_building":
        buildings.append(dict(buildings[0]))
    if kind == "invalid_building_geometry":
        buildings[1]["polygons"] = [
            Polygon(
                [
                    _xy(145, 295),
                    _xy(155, 305),
                    _xy(145, 305),
                    _xy(155, 295),
                    _xy(145, 295),
                ]
            )
        ]
    if kind == "historical_vfr_mixed":
        buildings[2] = {
            **buildings[2],
            "point": _point(1500, 600),
            "polygons": [_box(1495, 595, 1505, 605)],
        }
        buildings[5] = {**buildings[5], "part": "899999"}
    if kind == "missing_footprints":
        buildings = [{**building, "polygons": None} for building in buildings]
    if kind == "overlapping_footprints":
        buildings[1]["polygons"] = [dict(buildings[0])["polygons"][0]]
    if bad_coordinates:
        from shapely.geometry import Point

        buildings = [
            {
                **building,
                "point": Point(14.5, 49.5),
                "polygons": [box(14, 49, 15, 50)],
            }
            for building in buildings
        ]
    if outside:
        buildings = [
            {**building, "point": _point(1500, 300)} for building in buildings
        ]
    if header_mode == "malformed_xml":
        path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path, "w") as archive:
            _zip_write(
                archive,
                "20261001_OB_999999_UKSH.xml",
                b"<VymennyFormat><Hlavicka><broken>",
            )
        return
    root = ET.Element("VymennyFormat")
    _vfr_header(root, "OB_UKSH", mode=header_mode)
    if header_mode == "missing_data":
        path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path, "w") as archive:
            _zip_write(
                archive,
                "20261001_OB_999999_UKSH.xml",
                ET.tostring(root, encoding="utf-8", xml_declaration=True),
            )
        return
    data = ET.SubElement(root, "Data")
    objects = ET.SubElement(data, "StavebniObjekty")
    for building in buildings:
        omit_completion = building.get("completion") is None
        element = _vfr_building_xml(
            {
                **building,
                "completion": building.get("completion") or 2000,
                "dwellings": building.get("dwellings") if building.get("dwellings") is not None else 0,
            },
            polygons=building.get("polygons"),
            point=building.get("point"),
            omit_completion=omit_completion,
        )
        if building.get("dwellings") is None:
            element.find("PocetBytu").text = None
            element.remove(element.find("PocetBytu"))
        objects.append(element)
    if kind == "duplicate_building":
        # Append a second record with the same Kod.
        objects.append(_vfr_building_xml(buildings[0], polygons=buildings[0]["polygons"]))
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        _zip_write(
            archive,
            "20261001_OB_999999_UKSH.xml",
            ET.tostring(root, encoding="utf-8", xml_declaration=True),
        )


def _vfr_codelists_zip(path):
    root = ET.Element("SpecialniVymennyFormat")
    _vfr_header(root, "ST_UCIS")
    data = ET.SubElement(root, "Data")
    collections = {
        "DruhyKonstrukce": [("1", "zděná")],
        "PripojeniKanalizace": [("1", "ano")],
        "PripojeniPlynu": [("1", "ano")],
        "PripojeniVody": [("1", "ano")],
        "VybaveniVytahu": [("1", "ano")],
        "ZpusobyVytapeni": [("1", "kotel")],
        "ZpusobyVyuzitiObjektu": [
            ("3", "objekt k bydlení"),
            ("6", "bytový dům"),
            ("7", "rodinný dům"),
            ("19", "jiná stavba"),
        ],
    }
    for key, items in collections.items():
        collection = ET.SubElement(data, key)
        for code, name in items:
            item = ET.SubElement(collection, "Polozka")
            ET.SubElement(item, "Kod").text = code
            ET.SubElement(item, "Nazev").text = name
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        _zip_write(
            archive,
            "20261001_ST_UCIS.xml",
            ET.tostring(root, encoding="utf-8", xml_declaration=True),
        )


def _atom_feed(href, length, updated=DATE):
    updated_iso = f"{updated}T12:00:00+02:00"
    root = ET.Element("feed", {"xmlns": "http://www.w3.org/2005/Atom"})
    ET.SubElement(root, "id").text = "https://example.test/feed"
    ET.SubElement(root, "title").text = "Test feed"
    ET.SubElement(root, "updated").text = updated_iso
    ET.SubElement(root, "rights").text = "CC BY 4.0"
    entry = ET.SubElement(root, "entry")
    ET.SubElement(entry, "id").text = href
    ET.SubElement(entry, "title").text = "Test entry"
    ET.SubElement(entry, "updated").text = updated_iso
    ET.SubElement(entry, "link", {"href": href, "length": str(length), "rel": "alternate", "type": "application/vnd.shp"})
    ET.SubElement(entry, "category", {"term": "http://www.opengis.net/def/crs/EPSG/0/5514"})
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _pin(cache, name, spec, payload, source_path: Path):
    digest = hashlib.sha256(payload).hexdigest()
    objects = cache / "sha256"
    objects.mkdir(parents=True, exist_ok=True)
    (objects / digest).write_bytes(payload)
    record = {
        name: {
            **spec,
            "sha256": digest,
            "downloaded_at": "2026-10-02T00:00:00+00:00",
            "resolved_url": spec["url"],
        }
    }
    pins = cache / "pins"
    pins.mkdir(parents=True, exist_ok=True)
    (pins / f"{name}.json").write_text(json.dumps(record), encoding="utf-8")


# Dedicated cache builder using a layer-builder function.
def _build_cache(
    root,
    *,
    variant="clean",
    geometry_crs="EPSG:5514",
    outside_address=False,
    vfr_outside_all=False,
    omit_cadastre=None,
    omit_land_codelist=False,
    omit_vfr_codelists=False,
    omit_uhdp=False,
    omit_ruian_metadata=False,
    omit_cadastral_metadata=False,
    cadastral_date=DATE,
    ruian_date=DATE,
    uhdp_date=DATE,
    uhdp_override=None,
    vfr_header_mode=None,
    vfr_bad_coordinates=False,
    bad_ruian_coordinates=False,
):
    root = Path(root)
    cache = root / "cache"
    source_dir = root / "sources"
    source_dir.mkdir(parents=True, exist_ok=True)
    # Territories pin
    territories = source_dir / "territories.csv"
    territories.write_text(
        '"koduzemi","obec","platiod","platido","okres","soorp"\n'
        f'"{CODE}","{NAME}",2000,9999,"{DISTRICT}","{ORP}"\n',
        encoding="utf-8",
    )
    territory_spec = spatial_sources.source_spec("territories")
    _pin(cache, "territories", territory_spec, territories.read_bytes(), territories)

    # RÚIAN zip
    layers = []
    boundary = _box(0, 0, 1000, 1000)
    cadastral = [
        {"KOD": "100001", "NAZEV": "Katastr A", "OBEC_KOD": CODE},
        {"KOD": "100002", "NAZEV": "Katastr B", "OBEC_KOD": CODE},
    ]
    cadastral_geoms = [_box(0, 0, 500, 1000), _box(500, 0, 1000, 1000)]
    settlements = [
        {"KOD": "900001", "NAZEV": "Sídlo A", "KATUZE_KOD": "100001", "OBEC_KOD": CODE},
        {"KOD": "900002", "NAZEV": "Sídlo B", "KATUZE_KOD": "100001", "OBEC_KOD": CODE},
        {"KOD": "900003", "NAZEV": "Sídlo C", "KATUZE_KOD": "100002", "OBEC_KOD": CODE},
    ]
    settlement_geoms = [_box(0, 0, 300, 1000), _box(300, 0, 500, 1000), _box(500, 0, 1000, 1000)]
    parts = [
        {"KOD": "800001", "NAZEV": "Část A", "OBEC_KOD": CODE},
        {"KOD": "800002", "NAZEV": "Část B", "OBEC_KOD": CODE},
        {"KOD": "800003", "NAZEV": "Část C", "OBEC_KOD": CODE},
    ]
    part_geoms = [_point(100, 700), _point(350, 700), _point(600, 700)]
    addresses = [
        {"KOD": "700001", "COBCE_KOD": "800001", "OBEC_KOD": CODE},
        {"KOD": "700002", "COBCE_KOD": "800002", "OBEC_KOD": CODE},
        {"KOD": "700003", "COBCE_KOD": "800003", "OBEC_KOD": CODE},
    ]
    address_geoms = [
        _point(100, 700),
        _point(350, 700),
        _point(600, 700) if not outside_address else _point(1500, 700),
    ]
    so_b = [
        {"KOD": "60000000001", "COBCE_KOD": "800001", "KNRUIAN_ID": "111"},
        {"KOD": "60000000002", "COBCE_KOD": "800001", "KNRUIAN_ID": "112"},
        {"KOD": "60000000003", "COBCE_KOD": "800002", "KNRUIAN_ID": "113"},
        {"KOD": "60000000004", "COBCE_KOD": "800003", "KNRUIAN_ID": "114"},
        {"KOD": "60000000005", "COBCE_KOD": "800001", "KNRUIAN_ID": "115"},
        {"KOD": "60000000006", "COBCE_KOD": "800001", "KNRUIAN_ID": "116"},
    ]
    so_b_geoms = [
        _point(100, 300),
        _point(150, 300),
        _point(350, 300),
        _point(600, 300) if not vfr_outside_all else _point(1500, 300),
        _point(130, 350),
        _point(170, 350),
    ]
    for layer, columns, records, geoms in [
        ("OBEC_P", ["KOD", "NAZEV"], [{"KOD": CODE, "NAZEV": NAME}], [boundary]),
        ("KATUZE_P", ["KOD", "NAZEV", "OBEC_KOD"], cadastral, cadastral_geoms),
        ("ZSJ_P", ["KOD", "NAZEV", "KATUZE_KOD", "OBEC_KOD"], settlements, settlement_geoms),
        ("CO_B", ["KOD", "NAZEV", "OBEC_KOD"], parts, part_geoms),
        ("ADRM_B", ["KOD", "COBCE_KOD", "OBEC_KOD"], addresses, address_geoms),
        ("SO_B", ["KOD", "COBCE_KOD", "KNRUIAN_ID"], so_b, so_b_geoms),
    ]:
        frame_geoms = list(geoms)
        if bad_ruian_coordinates:
            min_x = min(geometry.bounds[0] for geometry in frame_geoms)
            min_y = min(geometry.bounds[1] for geometry in frame_geoms)
            frame_geoms = [
                affinity.translate(geometry, 14.0 - min_x, 49.0 - min_y)
                for geometry in frame_geoms
            ]
        frame = gpd.GeoDataFrame(records, columns=columns, geometry=frame_geoms, crs=geometry_crs)
        tmp = source_dir / f"ruian_{layer}"
        tmp.mkdir(parents=True, exist_ok=True)
        frame.to_file(tmp / f"{layer}.shp", driver="ESRI Shapefile")
        layers.append((layer, tmp))
    ruian_zip = source_dir / "ruian.zip"
    with zipfile.ZipFile(ruian_zip, "w", zipfile.ZIP_DEFLATED) as archive:
        for _, tmp in layers:
            for part in sorted(tmp.iterdir()):
                if part.is_file():
                    _zip_write(archive, f"{CODE}/{part.name}", part.read_bytes())
    ruian_name = f"ruian_{CODE}"
    ruian_spec = spatial_sources.source_spec("ruian_zip", municipality_code=CODE)
    _pin(cache, ruian_name, ruian_spec, ruian_zip.read_bytes(), ruian_zip)
    if not omit_ruian_metadata:
        ruian_meta = _atom_feed(ruian_spec["url"], len(ruian_zip.read_bytes()), updated=ruian_date)
        meta_spec = spatial_sources.source_spec("ruian_metadata", municipality_code=CODE)
        meta_path = source_dir / "ruian_meta.xml"
        meta_path.write_bytes(ruian_meta)
        _pin(cache, f"ruian_metadata_{CODE}", meta_spec, ruian_meta, meta_path)

    # Cadastral district zips and metadata
    for district in ("100001", "100002"):
        if omit_cadastre == district:
            continue
        cad_zip = source_dir / f"cadastre_{district}.zip"
        _cadastre_zip(cad_zip, district, kind=variant)
        cad_spec = spatial_sources.source_spec("cadastre_zip", cadastral_code=district)
        _pin(cache, f"cadastre_{district}", cad_spec, cad_zip.read_bytes(), cad_zip)
        if not omit_cadastral_metadata:
            cad_meta = _atom_feed(cad_spec["url"], len(cad_zip.read_bytes()), updated=cadastral_date)
            cad_meta_spec = spatial_sources.source_spec(
                "cadastre_metadata", cadastral_code=district
            )
            cad_meta_path = source_dir / f"cadastre_meta_{district}.xml"
            cad_meta_path.write_bytes(cad_meta)
            _pin(
                cache,
                f"cadastre_metadata_{district}",
                cad_meta_spec,
                cad_meta,
                cad_meta_path,
            )
    # Land type codebook
    if not omit_land_codelist:
        codebook = source_dir / "SC_D_POZEMKU.zip"
        _codebook_zip(codebook)
        spec = spatial_sources.source_spec("land_type_codelist")
        _pin(cache, "land_type_codelist", spec, codebook.read_bytes(), codebook)
    # VFR buildings and codelists
    selected = {
        "building_date": "20261001",
        "building_url": f"https://services.cuzk.gov.cz/vfr/202610/20261001_OB_{CODE}_UKSH.xml.zip",
        "codelist_date": "20261001",
        "codelist_url": "https://services.cuzk.gov.cz/vfr/202610/20261001_ST_UCIS.xml.zip",
    }
    specs = spatial_sources.vfr_sources(CODE, selected)
    building_name = f"vfr_buildings_{CODE}_20261001"
    codelist_name = "vfr_codelists_20261001"
    vfr_buildings_path = source_dir / "vfr_buildings.zip"
    _vfr_buildings_zip(
        vfr_buildings_path,
        kind=variant,
        outside=vfr_outside_all,
        header_mode=vfr_header_mode,
        bad_coordinates=vfr_bad_coordinates,
    )
    _pin(cache, building_name, specs[building_name], vfr_buildings_path.read_bytes(), vfr_buildings_path)
    if not omit_vfr_codelists:
        vfr_codelists_path = source_dir / "vfr_codelists.zip"
        _vfr_codelists_zip(vfr_codelists_path)
        _pin(
            cache,
            codelist_name,
            specs[codelist_name],
            vfr_codelists_path.read_bytes(),
            vfr_codelists_path,
        )
    # UHDP
    uhdp_selected = {"date": "20261001", "url": f"https://services.cuzk.cz/sestavy/UHDP/UHDP-{uhdp_date.replace('-', '')}.zip"}
    if omit_uhdp:
        pass
    elif uhdp_date == DATE:
        uhdp_rows = [
            ("100001", "Katastr A", {"2": (1, 250000), "13": (1, 250000)}),
            ("100002", "Katastr B", {"13": (1, 250000), "14": (1, 250000)}),
        ]
        if uhdp_override:
            uhdp_rows = uhdp_override
        uhdp_path = source_dir / "uhdp.zip"
        _uhdp_zip(uhdp_path, uhdp_rows)
        uhdp_specs = spatial_sources.uhdp_sources(uhdp_selected)
        uhdp_name = f"uhdp_{uhdp_selected['date']}"
        _pin(cache, uhdp_name, uhdp_specs[uhdp_name], uhdp_path.read_bytes(), uhdp_path)
    else:
        uhdp_selected = {
            "date": uhdp_date.replace("-", ""),
            "url": f"https://services.cuzk.cz/sestavy/UHDP/UHDP-{uhdp_date.replace('-', '')}.zip",
        }
        # Create an archive with matching selected date name and valid content.
        uhdp_rows = [
            ("100001", "Katastr A", {"2": (1, 250000), "13": (1, 250000)}),
            ("100002", "Katastr B", {"13": (1, 250000), "14": (1, 250000)}),
        ]
        uhdp_path = source_dir / "uhdp.zip"
        _uhdp_zip(uhdp_path, uhdp_rows)
        uhdp_specs = spatial_sources.uhdp_sources(uhdp_selected)
        uhdp_name = f"uhdp_{uhdp_selected['date']}"
        _pin(cache, uhdp_name, uhdp_specs[uhdp_name], uhdp_path.read_bytes(), uhdp_path)
    return {
        "cache": cache,
        "selected_vfr": selected,
        "selected_uhdp": uhdp_selected,
        "source_dir": source_dir,
    }


def _run_synthetic(
    tmp_path, monkeypatch, variant="clean", out_name="run", run_options=None, **options
):
    fixture = _build_cache(Path(tmp_path) / out_name, variant=variant, **options)
    monkeypatch.setattr(
        spatial_sources,
        "discover_vfr",
        lambda code, **kwargs: fixture["selected_vfr"],
    )
    monkeypatch.setattr(
        spatial_sources,
        "discover_uhdp",
        lambda **kwargs: fixture["selected_uhdp"],
    )
    out = tmp_path / out_name
    checkpoint, reused = spatial.run(
        CODE,
        out=out,
        cache=fixture["cache"],
        offline=True,
        **(run_options or {}),
    )
    destination = out / checkpoint["result_directory"]
    return checkpoint, reused, destination, fixture


def _read_csv(path):
    with Path(path).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def test_clean_synthetic_spatial_run_complete_and_outputs(tmp_path, monkeypatch):
    checkpoint, reused, destination, _ = _run_synthetic(tmp_path, monkeypatch)
    assert not reused
    assert checkpoint["state"] in {"complete", "complete_with_limitations"}
    validation = _read_json(destination / "validation.json")
    assert validation["status"] == checkpoint["state"]
    assert _read_json(destination / "evidence.json")["status"] == checkpoint["state"]
    for name in spatial.ANALYTICAL_OUTPUT_FILES:
        assert (destination / name).is_file(), name
    assert (destination / "execution.json").is_file()
    territorial = _read_csv(destination / "territorial_structure.csv")[0]
    assert territorial["municipality_name"] == NAME
    assert float(territorial["municipality_area_m2"]) == pytest.approx(1_000_000.0)
    assert int(territorial["cadastral_district_count"]) == 2
    assert int(territorial["basic_settlement_unit_count"]) == 3
    assert int(territorial["municipality_part_count"]) == 3
    assert int(territorial["address_point_count"]) == 3
    assert int(territorial["registered_building_object_records"]) == 6
    assert int(territorial["parcel_geometry_count"]) == 4
    assert int(territorial["vfr_building_count"]) == 6
    assert int(territorial["vfr_residential_building_count"]) == 6
    assert int(territorial["vfr_registered_dwelling_count"]) == 17
    assert int(territorial["morphological_core_cell_count"]) >= 0
    assert territorial["residential_building_distribution_type"] in {
        "single_part",
        "dominant_part",
        "multiple_parts",
        "unavailable_part_assignment",
        "no_residential_buildings",
    }
    # Land category denominators and same-date UHDP comparison.
    land = _read_csv(destination / "land_categories.csv")
    municipality_land = [row for row in land if row["geography_level"] == "municipality"]
    nonzero_categories = {
        row["category_code"]
        for row in municipality_land
        if float(row["registered_area_m2"] or 0) > 0
    }
    assert nonzero_categories == {"2", "13", "14"}
    shares = [float(row["share_registered_area_pct"]) for row in municipality_land]
    assert sum(shares) == pytest.approx(100.0)
    assert all("matched" in row["comparison_status"] for row in municipality_land)
    assert all(row["category_name"] for row in municipality_land)
    # Settlement level distinction.
    settlement = _read_csv(destination / "settlement_structure.csv")
    zsj = [row for row in settlement if row["geography_level"] == "zsj"]
    parts = [row for row in settlement if row["geography_level"] == "municipality_part"]
    assert len(zsj) == 3 and len(parts) == 3
    assert any(row["related_municipality_part_codes_inferred"] == "800001" for row in zsj)
    assert any(row["related_zsj_codes_inferred"] == "900001" for row in parts)
    # Parcel and building statistics.
    parcels = _read_csv(destination / "parcel_statistics.csv")
    assert len(parcels) == 3
    assert float(next(row for row in parcels if row["geography_level"] == "municipality")["declared_area_m2"]) == pytest.approx(1_000_000.0)
    buildings = _read_csv(destination / "registered_building_statistics.csv")
    all_row = next(
        row
        for row in buildings
        if row["geography_level"] == "municipality" and row["residential_type"] == "all"
    )
    assert int(all_row["building_count"]) == 6
    assert float(all_row["dwelling_count_sum"]) == pytest.approx(17.0)
    assert int(all_row["dwelling_count_10_plus_buildings"]) == 1
    assert int(all_row["geometry_status_verified_polygon_count"]) == 6
    coverage = _read_csv(destination / "building_attribute_coverage.csv")
    assert coverage and all(row["denominator"] for row in coverage if row["record_type"] == "coverage")
    density = _read_csv(destination / "residential_density.csv")
    metrics = {row["metric"] for row in density}
    assert {
        "gross_grid_recorded_dwellings_per_gross_ha",
        "mapped_residential_footprint_coverage_pct",
        "net_residential_density_recorded_dwellings_per_ha",
    } <= metrics
    assert any(
        row["geographic_group"] in {"morphological_core", "morphological_peripheral"}
        and row["cell_count"] == "1"
        for row in density
    )
    # GeoJSON is EPSG:4326 longitude/latitude, parquet remains EPSG:5514.
    geojson = _read_json(destination / "municipality_boundary.geojson")
    coordinate = geojson["features"][0]["geometry"]["coordinates"]
    def first_coord(geom):
        if isinstance(geom[0], (int, float)):
            return geom[0], geom[1]
        return first_coord(geom[0])
    lon, lat = first_coord(coordinate)
    assert 12 < lon < 19 and 47 < lat < 52
    parcel_frame = gpd.read_parquet(destination / "parcels.parquet")
    assert parcel_frame.crs.to_epsg() == 5514
    footprints = gpd.read_parquet(destination / "building_footprints.parquet")
    assert len(footprints) == 6
    # Multipart building remains one feature.
    multipart = footprints[footprints["building_id"] == "60000000004"]
    assert len(multipart) == 1
    assert multipart.geometry.iat[0].geom_type == "MultiPolygon"
    # Analytical identity excludes execution metadata.
    assert _read_json(destination / "parameters.json")["municipality"]["code"] == CODE
    assert _read_json(destination / "run_identity.json")["analytical_fingerprint"] == checkpoint["fingerprint"]


def test_clean_synthetic_validation_passes_all_checks(tmp_path, monkeypatch):
    checkpoint, _, destination, _ = _run_synthetic(tmp_path, monkeypatch)
    checks = _read_csv(destination / "spatial_layer_validation.csv")
    assert any(row["check"] == "crs_epsg_5514" and row["status"] == "passed" for row in checks)
    assert any(row["check"] == "land_category_denominator_sum" for row in checks)
    assert any(row["check"] == "uhdp_same_date_reconciliation" for row in checks)
    limited = [row for row in checks if row["status"] != "passed"]
    assert not limited, limited
    assert checkpoint["state"] == "complete"


def test_missing_building_attributes_are_preserved_not_zero(tmp_path, monkeypatch):
    checkpoint, _, destination, _ = _run_synthetic(
        tmp_path, monkeypatch, variant="missing_vfr_attrs"
    )
    assert checkpoint["state"] == "complete_with_limitations"
    buildings = _read_csv(destination / "registered_building_statistics.csv")
    group = next(
        row
        for row in buildings
        if row["geography_level"] == "municipality" and row["residential_type"] == "family"
    )
    assert int(group["completion_year_missing_count"]) >= 1
    assert int(group["dwelling_count_missing_count"]) >= 1
    checks = _read_csv(destination / "spatial_layer_validation.csv")
    assert any(
        row["check"] == "building_attribute_missingness" and row["status"] == "limited"
        for row in checks
    )
    evidence = _read_json(destination / "evidence.json")
    assert evidence["consumption_contract"]["authoritative_statuses"] == [
        "validated",
        "validated_with_limitations",
    ]
    # Dwelling-count coverage per row is evidence too (issue #34), so publications can
    # say how many buildings lack the attribute in each municipality part.
    building_rows = {
        (row["geography_level"], row["geography_code"] or "municipality", row["residential_type"]): row
        for row in _read_csv(destination / "registered_building_statistics.csv")
    }
    findings = {item["id"]: item for item in evidence["findings"]}
    for (level, code, group), row in building_rows.items():
        for field in ("dwelling_count_observed_count", "dwelling_count_missing_count"):
            if row.get(field) in (None, ""):
                continue
            finding = findings[f"SPATIAL-BUILDING-{level}-{code}-{group}-{field.upper()}"]
            assert float(finding["value"]) == pytest.approx(float(row[field]))
            assert finding["kind"] == "observed_registered"


def test_duplicate_parcel_ids_are_quarantined(tmp_path, monkeypatch):
    checkpoint, _, destination, _ = _run_synthetic(
        tmp_path, monkeypatch, variant="duplicate_parcel"
    )
    checks = _read_csv(destination / "spatial_layer_validation.csv")
    assert any(
        row["check"] == "duplicate_key_quarantined"
        and row["layer_or_source"] == "cadastre_100001"
        and row["status"] == "rejected"
        for row in checks
    )
    parcels = _read_csv(destination / "parcel_statistics.csv")
    district = next(
        row for row in parcels if row["cadastral_code"] == "100001"
    )
    assert int(district["geometry_parcel_count"]) == 1
    assert int(district["quarantined_duplicate_geometry_count"]) >= 2
    assert checkpoint["state"] != "validation_failed"
    # Quarantined records do not leak into geospatial parcels layer.
    frame = gpd.read_parquet(destination / "parcels.parquet")
    assert "110002" not in set(frame["parcel_id"])
    assert "110001" in set(frame["parcel_id"])


def test_parcel_overlap_gap_and_invalid_category_are_documented(tmp_path, monkeypatch):
    checkpoint, _, destination, _ = _run_synthetic(
        tmp_path, monkeypatch, variant="overlap"
    )
    checks = _read_csv(destination / "spatial_layer_validation.csv")
    assert any(
        row["check"] == "parcel_overlap_above_sliver" and row["status"] == "limited"
        for row in checks
    )
    assert any(
        row["check"] == "parcel_boundary_coverage" and row["status"] == "limited"
        for row in checks
    )
    parcels = _read_csv(destination / "parcel_statistics.csv")
    district = next(row for row in parcels if row["cadastral_code"] == "100001")
    assert float(district["overlap_area_above_sliver_m2"]) > 0
    assert float(district["gap_to_ruian_district_m2"]) > 0
    assert checkpoint["state"] == "complete_with_limitations"


def test_geometry_only_and_attribute_only_parcels_reconciled(tmp_path, monkeypatch):
    # Geometry-only parcel (missing attribute record) and attribute-only parcel (missing geometry).
    checkpoint, _, destination, _ = _run_synthetic(
        tmp_path, monkeypatch, variant="geometry_only"
    )
    # geometry_only variant removes one attribute record; add a second run for attribute-only.
    parcels = _read_csv(destination / "parcel_statistics.csv")
    district = next(row for row in parcels if row["cadastral_code"] == "100001")
    assert int(district["geometry_only_count"]) == 1
    assert float(district["geometry_area_m2"]) == pytest.approx(500000.0)
    land = _read_csv(destination / "land_categories.csv")
    missing = [
        row
        for row in land
        if row["geography_level"] == "cadastral_district"
        and row["cadastral_code"] == "100001"
        and row["category_status"] == "missing_attribute_record"
    ]
    assert missing and float(missing[0]["geometry_area_m2"]) == pytest.approx(250000.0)
    checkpoint2, _, destination2, _ = _run_synthetic(
        tmp_path, monkeypatch, variant="attribute_only", out_name="run2"
    )
    parcels2 = _read_csv(destination2 / "parcel_statistics.csv")
    district2 = next(row for row in parcels2 if row["cadastral_code"] == "100001")
    assert int(district2["attribute_only_count"]) == 1
    assert float(district2["declared_area_m2"]) == pytest.approx(500700.0)
    assert checkpoint2["state"] == "complete_with_limitations"


def test_multipart_and_duplicate_building_geometries(tmp_path, monkeypatch):
    checkpoint, _, destination, _ = _run_synthetic(tmp_path, monkeypatch)
    checks = _read_csv(destination / "spatial_layer_validation.csv")
    assert any(
        row["check"] == "multipart_building_not_double_counted"
        and row["status"] == "passed"
        for row in checks
    )
    duplicate_run, _, dup_dest, _ = _run_synthetic(
        tmp_path, monkeypatch, variant="duplicate_building", out_name="dup"
    )
    dup_checks = _read_csv(dup_dest / "spatial_layer_validation.csv")
    assert any(
        row["check"] == "duplicate_building_id_quarantined" and row["status"] == "rejected"
        for row in dup_checks
    )
    buildings = _read_csv(dup_dest / "registered_building_statistics.csv")
    all_row = next(
        row
        for row in buildings
        if row["geography_level"] == "municipality" and row["residential_type"] == "all"
    )
    assert int(all_row["building_count"]) == 5
    assert duplicate_run["state"] == "complete_with_limitations"
    # Invalid VFR footprint geometry repair is documented.
    repair_run, _, repair_dest, _ = _run_synthetic(
        tmp_path,
        monkeypatch,
        variant="invalid_building_geometry",
        out_name="repair",
    )
    repair_checks = _read_csv(repair_dest / "spatial_layer_validation.csv")
    assert any(
        row["check"] == "geometry_repaired" or row["check"] == "vfr_footprint_repaired"
        for row in repair_checks
    )
    assert repair_run["state"] == "complete_with_limitations"
    frames = gpd.read_parquet(repair_dest / "building_footprints.parquet")
    assert frames.geometry.is_valid.all()


def test_invalid_crs_fails_terminal_with_rejected_evidence(tmp_path, monkeypatch):
    fixture = _build_cache(tmp_path, geometry_crs="EPSG:4326")
    monkeypatch.setattr(
        spatial_sources, "discover_vfr", lambda code, **kwargs: fixture["selected_vfr"]
    )
    monkeypatch.setattr(
        spatial_sources, "discover_uhdp", lambda **kwargs: fixture["selected_uhdp"]
    )
    out = tmp_path / "run"
    with pytest.raises(ValueError, match="validation failed"):
        spatial.run(CODE, out=out, cache=fixture["cache"], offline=True)
    checkpoint = _read_json(out / "checkpoint.json")
    assert checkpoint["state"] == "validation_failed"
    destination = out / checkpoint["result_directory"]
    validation = _read_json(destination / "validation.json")
    assert validation["status"] == "validation_failed"
    evidence = _read_json(destination / "evidence.json")
    assert evidence["findings"]
    assert all(finding["status"] == "rejected" for finding in evidence["findings"])
    assert all(finding["value"] is None for finding in evidence["findings"])
    assert all(
        finding["status"] in {"validated", "validated_with_limitations"}
        for finding in evidence["findings"]
    ) is False


def test_source_failure_isolation_keeps_other_families(tmp_path, monkeypatch):
    checkpoint, _, destination, _ = _run_synthetic(
        tmp_path, monkeypatch, omit_cadastre="100002", out_name="cadfail"
    )
    assert checkpoint["state"] == "complete_with_limitations"
    parcels = _read_csv(destination / "parcel_statistics.csv")
    missing = next(row for row in parcels if row["cadastral_code"] == "100002")
    assert missing["status"] == "unavailable"
    assert missing["geometry_parcel_count"] == ""
    assert missing["declared_area_m2"] == ""
    present = next(row for row in parcels if row["cadastral_code"] == "100001")
    assert present["status"] != "unavailable"
    assert int(present["geometry_parcel_count"]) == 2
    land = _read_csv(destination / "land_categories.csv")
    assert any(
        row["geography_level"] == "cadastral_district"
        and row["cadastral_code"] == "100002"
        and row["status"] == "unavailable"
        for row in land
    )
    buildings = _read_csv(destination / "registered_building_statistics.csv")
    assert int(
        next(
            row
            for row in buildings
            if row["geography_level"] == "municipality"
            and row["residential_type"] == "all"
        )["building_count"]
    ) == 6
    # VFR source failure isolated while RÚIAN/cadastral remains available.
    checkpoint2, _, destination2, _ = _run_synthetic(
        tmp_path,
        monkeypatch,
        omit_vfr_codelists=True,
        out_name="vfrfail",
    )
    assert checkpoint2["state"] == "complete_with_limitations"
    building_rows = _read_csv(destination2 / "registered_building_statistics.csv")
    assert all(row["status"] == "unavailable" for row in building_rows)
    assert all(row["building_count"] == "" for row in building_rows)
    density = _read_csv(destination2 / "residential_density.csv")
    assert all(row["status"] == "unavailable" for row in density)
    settlement = _read_csv(destination2 / "settlement_structure.csv")
    assert all(
        row["vfr_building_count"] == ""
        for row in settlement
        if row["geography_level"] == "zsj"
    )
    # Land and settlement families still populated.
    assert _read_csv(destination2 / "parcel_statistics.csv")
    assert _read_csv(destination2 / "cadastral_districts.csv")


def test_outside_boundary_coordinates_and_vfr_rejection(tmp_path, monkeypatch):
    checkpoint, _, destination, _ = _run_synthetic(
        tmp_path, monkeypatch, outside_address=True, out_name="addr"
    )
    assert checkpoint["state"] == "complete_with_limitations"
    territorial = _read_csv(destination / "territorial_structure.csv")[0]
    assert int(territorial["address_point_count"]) == 2
    assert int(territorial["address_points_outside_boundary"]) == 1
    checks = _read_csv(destination / "spatial_layer_validation.csv")
    assert any(
        row["check"] == "points_outside_boundary" and row["status"] == "limited"
        for row in checks
    )
    checkpoint2, _, destination2, _ = _run_synthetic(
        tmp_path, monkeypatch, vfr_outside_all=True, out_name="vfrout"
    )
    assert checkpoint2["state"] == "complete_with_limitations"
    checks2 = _read_csv(destination2 / "spatial_layer_validation.csv")
    assert any(
        row["check"] == "vfr_coordinates_outside_boundary"
        and row["status"] == "rejected"
        for row in checks2
    )
    buildings = _read_csv(destination2 / "registered_building_statistics.csv")
    assert all(row["status"] == "unavailable" for row in buildings)
    sources = _read_json(destination2 / "sources.json")
    assert any(
        entry["status"] == "rejected"
        for entry in sources["rejected_or_unavailable"].values()
    )


def test_uhdp_vintage_mismatch_is_not_compared_and_missing_codelist(tmp_path, monkeypatch):
    checkpoint, _, destination, _ = _run_synthetic(
        tmp_path, monkeypatch, cadastral_date="2026-11-15", out_name="vintage"
    )
    assert checkpoint["state"] == "complete_with_limitations"
    land = _read_csv(destination / "land_categories.csv")
    for row in land:
        if row["geography_level"] == "cadastral_district":
            assert row["comparison_status"] == "vintage_mismatch_not_comparable"
            assert row["uhdp_area_m2"] == ""
            assert row["area_m2_delta"] == ""
    assert "uhdp_vintage_mismatch_not_compared" in _read_json(
        destination / "validation.json"
    )["limitations"]
    checkpoint2, _, destination2, _ = _run_synthetic(
        tmp_path,
        monkeypatch,
        omit_land_codelist=True,
        out_name="nocode",
    )
    assert checkpoint2["state"] == "complete_with_limitations"
    land2 = _read_csv(destination2 / "land_categories.csv")
    assert all(
        row["category_status"] == "codelist_unavailable" for row in land2
    )
    assert all(row["category_name"] == "" for row in land2)
    assert any(
        row["check"] == "land_type_codelist_unavailable"
        for row in _read_csv(destination2 / "spatial_layer_validation.csv")
    )


def test_deterministic_identity_checkpoint_reuse_and_tamper_detection(tmp_path, monkeypatch):
    checkpoint1, reused1, destination1, fixture = _run_synthetic(
        tmp_path, monkeypatch, out_name="run1"
    )
    assert reused1 is False
    checkpoint2, reused2, destination2, _ = _run_synthetic(
        tmp_path, monkeypatch, out_name="run2"
    )
    assert reused2 is False
    assert checkpoint1["fingerprint"] == checkpoint2["fingerprint"]
    files1 = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in destination1.iterdir()
        if p.name != "execution.json"
    }
    files2 = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in destination2.iterdir()
        if p.name != "execution.json"
    }
    assert files1 == files2
    # Same out directory reuses the checkpoint.
    checkpoint3, reused3 = spatial.run(
        CODE,
        out=tmp_path / "run1",
        cache=fixture["cache"],
        offline=True,
    )
    assert reused3 is True
    assert checkpoint3["fingerprint"] == checkpoint1["fingerprint"]
    # Tampering with an analytical artifact prevents reuse and restores content.
    target = destination1 / "territorial_structure.csv"
    target.write_text("tampered\n", encoding="utf-8")
    checkpoint4, reused4 = spatial.run(
        CODE,
        out=tmp_path / "run1",
        cache=fixture["cache"],
        offline=True,
    )
    assert reused4 is False
    assert hashlib.sha256(target.read_bytes()).hexdigest() == files1["territorial_structure.csv"]
    assert checkpoint4["fingerprint"] == checkpoint1["fingerprint"]


def test_evidence_contract_and_sources_metadata(tmp_path, monkeypatch):
    checkpoint, _, destination, _ = _run_synthetic(tmp_path, monkeypatch)
    evidence = _read_json(destination / "evidence.json")
    sources = _read_json(destination / "sources.json")
    validation = _read_json(destination / "validation.json")
    ids = [finding["id"] for finding in evidence["findings"]]
    assert len(ids) == len(set(ids))
    available_names = set(sources["verified_objects"])
    for finding in evidence["findings"]:
        assert finding["status"] in {
            "validated",
            "validated_with_limitations",
            "rejected",
            "unavailable",
        }
        assert finding["dataset"] in spatial.CSV_FIELDS or finding["dataset"] in {
            "validation.json",
            "spatial_layer_validation.csv",
        }
        assert isinstance(finding["source_ids"], list)
        assert set(finding["source_ids"]) <= available_names | set(
            sources["rejected_or_unavailable"]
        )
        if finding["status"] in {"rejected", "unavailable"}:
            assert finding["value"] is None
    assert evidence["consumption_contract"]["authoritative_statuses"] == [
        "validated",
        "validated_with_limitations",
    ]
    assert "cadastral_land_category_is_registered_category_not_physical_land_cover_or_actual_land_use" in validation["limitations"]
    assert "no_land_use_plan_no_constraint_overlays_no_capacity_no_web_publication" in validation["limitations"]
    for name in ("ruian_999999", "cadastre_100001", "land_type_codelist"):
        entry = sources["verified_objects"][name]
        assert entry["sha256"] and entry["url"] and entry["license"]
        assert entry["dataset_reference_date"] or name == "land_type_codelist"
    vfr_entry = sources["verified_objects"]["vfr_buildings_999999_20261001"]
    assert vfr_entry["version"].startswith("VFR 3.1")
    assert vfr_entry["crs"] == "EPSG:5514"
    # Execution metadata retains retrieval timestamp, not analytical sources.json.
    execution = _read_json(destination / "execution.json")
    assert execution["source_acquisition"]["records"]["ruian_999999"]["downloaded_at"]
    assert "downloaded_at" not in sources["verified_objects"]["ruian_999999"]
    # Validation checks all passed in clean fixture.
    checks = _read_csv(destination / "spatial_layer_validation.csv")
    assert checks and all(row["status"] == "passed" for row in checks)


def test_source_discovery_and_codelist_validation(monkeypatch, tmp_path):
    # VFR directory discovery with snapshot ceiling and code-list pairing.
    pages = {
        "https://services.cuzk.gov.cz/vfr/": (
            '<a href="/vfr/202610">202610</a><a href="/vfr/202609">202609</a>'
            '<a href="/vfr/202608">202608</a>'
        ),
        "https://services.cuzk.gov.cz/vfr/202610/": (
            '<a href="20261003_ST_UCIS.xml.zip">st</a>'
            '<a href="20261031_OB_999999_UKSH.xml.zip">ob</a>'
            '<a href="20261031_OB_540471_UKSH.xml.zip">other</a>'
        ),
        "https://services.cuzk.gov.cz/vfr/202609/": (
            '<a href="20260903_ST_UCIS.xml.zip">st</a>'
            '<a href="20260930_OB_999999_UKSH.xml.zip">ob</a>'
        ),
        "https://services.cuzk.gov.cz/vfr/202608/": (
            '<a href="20260803_ST_UCIS.xml.zip">st</a>'
            '<a href="20260831_OB_999999_UKSH.xml.zip">ob</a>'
        ),
    }
    monkeypatch.setattr(spatial_sources, "_fetch_text", lambda url, timeout=30: pages[url])
    cache = tmp_path / "cache"
    from datetime import date

    selected = spatial_sources.discover_vfr(
        CODE, cache=cache, snapshot=date(2026, 9, 15), offline=False
    )
    assert selected["building_date"] == "20260831"
    assert selected["codelist_date"] == "20260803"
    selected_latest = spatial_sources.discover_vfr(CODE, cache=cache, offline=False)
    assert selected_latest["building_date"] == "20261031"
    offline = spatial_sources.discover_vfr(
        CODE, cache=cache, snapshot=date(2026, 9, 30), offline=True
    )
    assert offline["building_date"] == "20260930"
    # ÚHDP quarterly archive discovery and cache reuse.
    monkeypatch.setattr(
        spatial_sources,
        "_probe_zip",
        lambda url: "UHDP-20261001.zip" in url,
    )
    uhdp = spatial_sources.discover_uhdp(
        cache=cache, snapshot=None, offline=False
    )
    assert uhdp["date"] == "20261001"
    monkeypatch.setattr(
        spatial_sources,
        "_probe_zip",
        lambda url: (_ for _ in ()).throw(AssertionError("offline should not probe")),
    )
    offline_uhdp = spatial_sources.discover_uhdp(
        cache=cache, snapshot=date(2026, 10, 1), offline=True
    )
    assert offline_uhdp["date"] == "20261001"
    # Codebook validation: missing required active code is rejected.
    bad = tmp_path / "bad_codebook.zip"
    with zipfile.ZipFile(bad, "w") as archive:
        archive.writestr(
            "SC_D_POZEMKU.csv",
            "KOD;NAZEV;ZEMEDELSKA_KULTURA;PLATNOST_OD;PLATNOST_DO\n"
            "2;orná půda;a;01.01.1993;\n".encode("cp1250"),
        )
    with pytest.raises(ValueError):
        spatial_sources.land_type_codelist(bad)
    valid = tmp_path / "valid_codebook.zip"
    _codebook_zip(valid)
    parsed = spatial_sources.land_type_codelist(valid)
    assert set(parsed["items"]) == {"2", "3", "4", "5", "6", "7", "10", "11", "13", "14"}
    # ÚHDP total mismatch rejects row.
    uhdp_bad = tmp_path / "uhdp_bad.zip"
    _uhdp_zip(
        uhdp_bad,
        [("100001", "Katastr A", {"2": (1, 250000), "13": (1, 250000)})],
    )
    parsed_uhdp = spatial_sources.uhdp_archive(uhdp_bad, ["100001"])
    assert parsed_uhdp["rows"]
    # Missing expected category column fails validation.
    bad_uhdp = tmp_path / "uhdp_header.zip"
    with zipfile.ZipFile(bad_uhdp, "w") as archive:
        archive.writestr("UHDP-1.csv", "KU_KOD;KU_NAZEV;CELKOVY_POCET_PARCEL;CELKOVA_VYMERA\n".encode("cp1250"))
    with pytest.raises(ValueError):
        spatial_sources.uhdp_archive(bad_uhdp, ["100001"])


def test_geometry_helpers_repair_quarantine_and_multipart(tmp_path):
    # Invalid polygon repair documented and multipart footprints retained once.
    bowtie = Polygon(
        [
            _xy(0, 0),
            _xy(10, 10),
            _xy(0, 10),
            _xy(10, 0),
            _xy(0, 0),
        ]
    )
    frame = gpd.GeoDataFrame({"ID_2": ["1"], "KATUZE_KOD": ["100001"], "OBEC_KOD": ["999999"]}, geometry=[bowtie], crs="EPSG:5514")
    issues = []
    repaired = spatial_layers.validate_layer(
        frame,
        "parcels",
        spatial_layers.METRIC_CRS,
        {"Polygon", "MultiPolygon"},
        "ID_2",
        repair=True,
        quarantine=True,
        issues=issues,
    )
    assert repaired.geometry.is_valid.all()
    assert any(issue["check"] == "geometry_repaired" for issue in issues)
    duplicate = gpd.GeoDataFrame(
        {
            "ID_2": ["1", "1"],
            "KATUZE_KOD": ["100001", "100001"],
            "OBEC_KOD": ["999999", "999999"],
        },
        geometry=[_box(0, 0, 10, 10), _box(0, 0, 10, 10)],
        crs="EPSG:5514",
    )
    issues2 = []
    cleaned = spatial_layers.validate_layer(
        duplicate,
        "parcels",
        spatial_layers.METRIC_CRS,
        {"Polygon", "MultiPolygon"},
        "ID_2",
        allow_empty=True,
        repair=True,
        quarantine=True,
        issues=issues2,
    )
    assert cleaned.empty
    assert any(issue["check"] == "duplicate_key_quarantined" for issue in issues2)
    assert spatial_layers.overlap_statistics(
        gpd.GeoDataFrame(geometry=[_box(0, 0, 10, 10), _box(0, 0, 10, 10)], crs="EPSG:5514")
    )["above_sliver_m2"] == pytest.approx(100.0)
    # Multipart footprint returns a single MultiPolygon geometry.
    element = ET.Element("StavebniObjekt")
    _vfr_header(ET.Element("VymennyFormat"), "OB_UKSH")
    geometry = ET.SubElement(element, "Geometrie")
    point = ET.SubElement(geometry, "DefinicniBod")
    pt = ET.SubElement(point, "Point", srsName="urn:ogc:def:crs:EPSG::5514")
    ET.SubElement(pt, "pos").text = f"{_xy(1, 1)[0]:.2f} {_xy(1, 1)[1]:.2f}"
    surface = ET.SubElement(
        ET.SubElement(geometry, "OriginalniHranice"),
        "MultiSurface",
        srsName="urn:ogc:def:crs:EPSG::5514",
    )
    for polygon in (_box(0, 0, 5, 5), _box(10, 0, 15, 5)):
        poly = ET.SubElement(ET.SubElement(surface, "surfaceMember"), "Polygon")
        ring = ET.SubElement(ET.SubElement(poly, "exterior"), "LinearRing")
        ET.SubElement(ring, "posList").text = _poslist(polygon)
    position, footprint, status = housing_quality.vfr_geometry(element)
    assert position is not None
    assert footprint.geom_type == "MultiPolygon"
    assert status == "verified_polygon"
    # Incomplete/unsupported curved geometry is excluded, not counted.
    curved = ET.fromstring(ET.tostring(element))
    curved.find(".//{*}Polygon").set("x", "y")
    # Insert arc marker check through a synthetic surface containing ArcString.
    curved_geom = ET.Element("Geometrie")
    curved_surface = ET.SubElement(
        ET.SubElement(curved_geom, "OriginalniHranice"),
        "MultiSurface",
        srsName="urn:ogc:def:crs:EPSG::5514",
    )
    ET.SubElement(ET.SubElement(curved_surface, "surfaceMember"), "ArcString")
    wrapper = ET.Element("StavebniObjekt")
    wrapper.append(curved_geom)
    assert housing_quality.vfr_geometry(wrapper)[2] == "curved_footprint_excluded"


def test_density_context_preserves_reuse_and_objective_zones():
    buildings = []
    for x in range(4):
        for y in range(1):
            buildings.append(
                {
                    "point": Point(_xy(10 + x * 10, 10 + y * 10)),
                    "part": "P1",
                    "residential_type": "family",
                    "dwelling_count": 1,
                }
            )
    cells = spatial_capacity.density_cells(
        buildings,
        min_buildings=4,
        min_coverage=0.9,
        family_threshold=0.8,
    )
    assert len(cells) == 1
    cell = next(iter(cells.values()))
    assert cell["recorded_dwellings_per_gross_grid_ha"] == pytest.approx(1.0)
    cx, cy = next(iter(cells))
    zones = {(CODE, cx, cy): "morphological_peripheral"}
    rows = spatial_capacity.density_context(
        {CODE: buildings},
        CODE,
        None,
        cell_zones=zones,
        min_buildings=4,
        min_coverage=0.9,
        family_threshold=0.8,
    )
    assert rows[0]["geographic_group"] == "morphological_peripheral"
    assert rows[0]["unit"] == "recorded_dwellings_per_gross_grid_hectare"


# ---------------------------------------------------------------------------
# G1-G6 remediation regression tests
# ---------------------------------------------------------------------------


def test_g1_mixed_geometry_repair_quarantine_and_postconditions():
    bow = Polygon([_xy(0, 0), _xy(2, 2), _xy(0, 2), _xy(2, 0), _xy(0, 0)])
    collinear = Polygon([_xy(0, 0), _xy(1, 0), _xy(2, 0), _xy(0, 0)])
    frame = gpd.GeoDataFrame(
        {"id": [1, 2, 3, 4]},
        geometry=[_box(10, 10, 11, 11), None, bow, collinear],
        crs="EPSG:5514",
    )
    issues = []
    result = spatial_layers.validate_layer(
        frame,
        "mixed",
        spatial_layers.METRIC_CRS,
        {"Polygon", "MultiPolygon"},
        "id",
        repair=True,
        quarantine=True,
        issues=issues,
    )
    assert list(result["id"]) == [1, 3]
    assert result.geometry.is_valid.all()
    assert result.geometry.geom_type.isin({"Polygon", "MultiPolygon"}).all()
    repaired = next(item for item in issues if item["check"] == "geometry_repaired")
    excluded = next(item for item in issues if item["check"] == "geometry_excluded")
    assert repaired["affected_count"] == 1
    assert "original_area_m2" in repaired and "repaired_area_m2" in repaired
    assert excluded["affected_count"] == 2
    assert excluded["missing_or_empty_count"] == 1
    assert excluded["unrepairable_invalid_count"] == 1
    # Duplicate identity is decided before geometry filtering: the malformed
    # duplicate cannot revive its valid sibling and neither survives.
    duplicate = gpd.GeoDataFrame(
        {"id": ["dup", "dup", "ok"]},
        geometry=[None, _box(0, 0, 1, 1), _box(0, 0, 1, 1)],
        crs="EPSG:5514",
    )
    issues2 = []
    result2 = spatial_layers.validate_layer(
        duplicate,
        "duplicate",
        spatial_layers.METRIC_CRS,
        {"Polygon", "MultiPolygon"},
        "id",
        repair=True,
        quarantine=True,
        issues=issues2,
    )
    assert list(result2["id"]) == ["ok"]
    duplicate_issue = next(
        item for item in issues2 if item["check"] == "duplicate_key_quarantined"
    )
    assert duplicate_issue["affected_count"] == 2
    assert not any(item["check"] == "geometry_excluded" for item in issues2)
    # Empty-after-quarantine is explicit and never published as validated.
    only_duplicates = duplicate.loc[duplicate["id"] == "dup"]
    issues3 = []
    empty = spatial_layers.validate_layer(
        only_duplicates,
        "empty",
        spatial_layers.METRIC_CRS,
        {"Polygon", "MultiPolygon"},
        "id",
        allow_empty=True,
        repair=True,
        quarantine=True,
        issues=issues3,
    )
    assert empty.empty
    with pytest.raises(ValueError):
        spatial_layers.validate_layer(
            only_duplicates,
            "empty",
            spatial_layers.METRIC_CRS,
            {"Polygon", "MultiPolygon"},
            "id",
            repair=True,
            quarantine=True,
            issues=[],
        )


def test_g2_land_aggregation_missing_areas_and_partial_domains():
    import pandas as pd

    attrs = pd.DataFrame(
        [
            dict(
                ID_2="1",
                category_key="2",
                category_code="2",
                category_name="arable",
                category_group="agriculture",
                category_status="observed",
                declared_area_m2=None,
            )
        ]
    )
    empty = gpd.GeoDataFrame(
        {"cadastral_code": []}, geometry=[], crs=spatial_layers.METRIC_CRS
    )
    issues = []
    rows, _ = spatial._build_land_category_rows(
        "123456",
        ["1"],
        {"1": "A"},
        {"1": attrs},
        {"1": "available"},
        empty,
        None,
        {},
        {},
        None,
        False,
        issues,
    )
    district = next(
        row for row in rows if row["geography_level"] == "cadastral_district"
    )
    municipality = next(
        row for row in rows if row["geography_level"] == "municipality"
    )
    assert district["registered_area_m2"] in (None, "")
    assert district["status"] != "validated"
    assert municipality["registered_area_m2"] in (None, "")
    assert municipality["share_registered_area_pct"] in (None, "")
    assert municipality["registered_denominator_status"] == "unavailable"
    assert municipality["status"] != "validated"

    attrs2 = attrs.copy()
    attrs2["declared_area_m2"] = 100
    issues2 = []
    rows2, _ = spatial._build_land_category_rows(
        "123456",
        ["1", "2"],
        {"1": "A", "2": "B"},
        {"1": attrs2, "2": None},
        {"1": "available", "2": "unavailable"},
        empty,
        None,
        {"1": {"updated_date": "2026-01-01"}},
        {"1": {"categories": {"2": {"count": 1, "area_m2": 100}}}},
        "2026-01-01",
        True,
        issues2,
    )
    municipality2 = next(
        row for row in rows2 if row["geography_level"] == "municipality"
    )
    assert float(municipality2["registered_area_m2"]) == pytest.approx(100.0)
    assert municipality2["share_registered_area_pct"] in (None, "")
    assert municipality2["registered_denominator_status"] == "partial"
    assert municipality2["status"] != "validated"
    assert municipality2["comparison_status"] != "matched"
    assert municipality2["uhdp_parcel_count"] in (None, "")
    assert int(municipality2["required_cadastral_district_count"]) == 2
    assert int(municipality2["registered_area_observed_district_count"]) == 1

    # Missing whole district stays partial and is not matched to ÚHDP.
def test_g2_missing_district_and_absent_category_semantics(tmp_path, monkeypatch):
    checkpoint, _, destination, _ = _run_synthetic(
        tmp_path, monkeypatch, omit_cadastre="100002", out_name="missingdistrict"
    )
    assert checkpoint["state"] == "complete_with_limitations"
    land = [
        row
        for row in _read_csv(destination / "land_categories.csv")
        if row["geography_level"] == "municipality"
    ]
    assert land
    for row in land:
        assert row["share_registered_area_pct"] == ""
        assert row["registered_denominator_status"] == "partial"
        assert row["status"] == "validated_with_limitations"
        assert row["comparison_status"] != "matched"
        assert row["uhdp_parcel_count"] == ""
        assert int(row["required_cadastral_district_count"]) == 2
        assert int(row["registered_area_observed_district_count"]) == 1
    unavailable = [
        row
        for row in _read_csv(destination / "land_categories.csv")
        if row["geography_level"] == "cadastral_district"
        and row["cadastral_code"] == "100002"
    ]
    assert len(unavailable) == 1 and unavailable[0]["status"] == "unavailable"
    # Absent category in a complete inventory is observed zero and matches zero UHDP.
    clean_cp, _, clean_dest, _ = _run_synthetic(tmp_path, monkeypatch, out_name="cleanzero")
    clean_land = [
        row
        for row in _read_csv(clean_dest / "land_categories.csv")
        if row["geography_level"] == "municipality"
        and row["category_code"] == "10"
    ]
    assert len(clean_land) == 1
    assert clean_land[0]["category_status"] == "observed_absent"
    assert float(clean_land[0]["registered_area_m2"]) == 0.0
    assert clean_land[0]["comparison_status"] == "matched"
    # A nonzero official category where our complete inventory observes zero is a discrepancy.
    override = [
        ("100001", "Katastr A", {"2": (1, 250000), "13": (1, 250000), "10": (1, 1000)}),
        ("100002", "Katastr B", {"13": (1, 250000), "14": (1, 250000)}),
    ]
    disc_cp, _, disc_dest, _ = _run_synthetic(
        tmp_path, monkeypatch, uhdp_override=override, out_name="zerodisc"
    )
    disc_land = _read_csv(disc_dest / "land_categories.csv")
    cat10 = next(
        row
        for row in disc_land
        if row["geography_level"] == "cadastral_district"
        and row["cadastral_code"] == "100001"
        and row["category_code"] == "10"
    )
    assert cat10["comparison_status"] == "discrepancy"
    assert float(cat10["uhdp_area_m2"]) == pytest.approx(1000.0)
    assert any(
        issue["check"] == "land_category_uhdp_discrepancy"
        for issue in _read_json(disc_dest / "validation.json")["issues"]
    )


def test_g3_footprint_metrics_dissolved_clipping_and_missing(tmp_path, monkeypatch):
    missing = spatial._building_metrics(
        [{"footprint": None, "geometry_status": "footprint_missing"}],
        "vfr",
        "2026-10-01",
        "validated_with_limitations",
    )
    assert missing["mapped_footprint_sum_m2"] is None
    assert missing["mapped_footprint_dissolved_area_m2"] is None
    assert missing["mapped_footprint_missing_count"] == 1
    assert missing["footprint_coverage_pct"] is None
    square = _box(0, 0, 5, 5)
    overlap = spatial._building_metrics(
        [
            {"footprint": square, "geometry_status": "verified_polygon"},
            {"footprint": square, "geometry_status": "verified_polygon"},
        ],
        "vfr",
        "2026-10-01",
        "validated",
    )
    assert overlap["mapped_footprint_sum_m2"] == pytest.approx(25.0)
    assert overlap["mapped_footprint_object_sum_m2"] == pytest.approx(50.0)
    assert overlap["mapped_footprint_overlap_area_m2"] == pytest.approx(25.0)

    boundary = _box(-5, -5, 5, 5)
    points = {
        "CO_B": gpd.GeoDataFrame(
            {"KOD": ["P1"], "NAZEV": ["A"]},
            geometry=[_point(-4, -4)],
            crs=spatial_layers.METRIC_CRS,
        )
    }
    issues = []
    prepared = spatial._prepare_vfr(
        "999999",
        [
            {
                "id": "1",
                "part": "P1",
                "point": _point(0, 0),
                "footprint": _box(-10, -10, 10, 10),
                "geometry_status": "verified_polygon",
                "completion_year": 2000,
                "dwelling_count": 10001,
                "floor_count": 1,
                "footprint_area_m2": 400,
                "ZpusobVyuzitiKod": "rodinný dům",
                "residential_type": "family",
            }
        ],
        boundary,
        points,
        issues,
        source_id="vfr_buildings_999999_20261001",
        ruian_reference_date=DATE,
        vfr_reference_date=DATE,
    )
    assert prepared["limited"] is True
    assert prepared["invalid_numeric_count"] == 1
    assert prepared["accepted"][0]["footprint"].area == pytest.approx(100.0)
    assert prepared["footprint_outside_area_m2"] == pytest.approx(300.0)
    assert any(
        issue["check"] == "vfr_impossible_numeric_attribute" for issue in issues
    )
    rows = spatial._build_density_rows(
        "999999",
        prepared,
        boundary,
        None,
        True,
        DATE,
        issues,
        density_settings=None,
        ruian_reference_date=DATE,
        cadastral_reference_dates={},
    )
    coverage_rows = [
        row
        for row in rows
        if row["metric"] == "mapped_residential_footprint_coverage_pct"
        and row["composition"] == "all_residential"
    ]
    assert coverage_rows
    assert all(
        0.0 <= float(row["value"]) <= 100.0
        for row in coverage_rows
        if row["value"] not in ("", None)
    )
    assert float(coverage_rows[0]["value"]) == pytest.approx(100.0)
    assert coverage_rows[0]["status"] == "validated_with_limitations"

    # Workflow: overlapping footprints dissolve, missing footprints are unavailable.
    overlap_cp, _, overlap_dest, _ = _run_synthetic(
        tmp_path, monkeypatch, variant="overlapping_footprints", out_name="overlapfp"
    )
    territorial = _read_csv(overlap_dest / "territorial_structure.csv")[0]
    dissolved = float(territorial["vfr_mapped_residential_footprint_dissolved_area_m2"])
    object_sum = float(territorial["vfr_mapped_residential_footprint_object_sum_m2"])
    overlap_area = float(territorial["vfr_mapped_residential_footprint_overlap_area_m2"])
    assert object_sum > dissolved
    assert overlap_area == pytest.approx(object_sum - dissolved)
    assert float(territorial["mapped_residential_footprint_coverage_pct"]) <= 100.0
    checks = _read_csv(overlap_dest / "spatial_layer_validation.csv")
    assert any(
        row["check"] == "dissolved_clipped_footprint_coverage"
        and row["status"] == "passed"
        for row in checks
    )
    missing_cp, _, missing_dest, _ = _run_synthetic(
        tmp_path, monkeypatch, variant="missing_footprints", out_name="missingfp"
    )
    assert missing_cp["state"] == "complete_with_limitations"
    buildings = _read_csv(missing_dest / "registered_building_statistics.csv")
    all_row = next(
        row
        for row in buildings
        if row["geography_level"] == "municipality"
        and row["residential_type"] == "all"
    )
    assert int(all_row["mapped_footprint_count"]) == 0
    assert all_row["mapped_footprint_sum_m2"] == ""
    assert all_row["footprint_coverage_pct"] == ""
    assert all_row["status"] == "validated_with_limitations"
    density = _read_csv(missing_dest / "residential_density.csv")
    mapped_area = next(
        row
        for row in density
        if row["metric"] == "mapped_residential_footprint_area_m2"
        and row["composition"] == "all_residential"
    )
    assert mapped_area["value"] == ""
    assert mapped_area["status"] == "unavailable"


def test_g4_cross_district_parcel_identity_and_audit_reconciliation(tmp_path, monkeypatch):
    # Cross-district duplicate attribute ID with one valid geometry.
    attr_cp, _, attr_dest, _ = _run_synthetic(
        tmp_path,
        monkeypatch,
        variant="cross_district_duplicate_attribute",
        out_name="dupattr",
    )
    parcels = _read_csv(attr_dest / "parcel_statistics.csv")
    district1 = next(row for row in parcels if row["cadastral_code"] == "100001")
    district2 = next(row for row in parcels if row["cadastral_code"] == "100002")
    municipality = next(row for row in parcels if row["geography_level"] == "municipality")
    assert int(district1["geometry_parcel_count"]) == 2
    assert int(district1["attribute_parcel_count"]) == 1
    assert int(district1["geometry_only_count"]) == 1
    assert int(district2["geometry_parcel_count"]) == 2
    assert int(district2["attribute_parcel_count"]) == 2
    assert int(municipality["geometry_parcel_count"]) == 4
    assert int(municipality["attribute_parcel_count"]) == 3
    assert int(municipality["matched_parcel_count"]) == 3
    assert int(municipality["geometry_only_count"]) == 1
    assert int(municipality["attribute_only_count"]) == 0
    frame = gpd.read_parquet(attr_dest / "parcels.parquet")
    assert len(frame) == 4
    missing_attr = frame[frame["parcel_id"] == "110001"]
    assert len(missing_attr) == 1
    assert missing_attr.iloc[0]["category_status"] == "missing_attribute_record"
    assert any(
        issue["check"] == "duplicate_key_quarantined"
        and issue["layer"] == "cadastre_100002_attributes"
        for issue in _read_json(attr_dest / "validation.json")["issues"]
    )
    land = [
        row
        for row in _read_csv(attr_dest / "land_categories.csv")
        if row["geography_level"] == "municipality"
    ]
    assert abs(
        sum(float(row["registered_area_m2"]) for row in land if row["registered_area_m2"])
        - 750000.0
    ) < 0.01
    missing_rows = [
        row for row in land if "missing_attribute_record" in row["category_status"]
    ]
    assert missing_rows and float(missing_rows[0]["geometry_area_m2"]) == pytest.approx(
        250000.0
    )
    assert all(
        row["comparison_status"] != "matched"
        and row["share_registered_area_pct"] == ""
        and row["share_geometry_area_pct"] == ""
        and row["category_status"] != "observed_absent"
        for row in land
    )

    # Cross-district duplicate geometry ID: both geometries quarantined, audit recalculated,
    # attributes preserved independently as attribute-only inventory.
    geom_cp, _, geom_dest, _ = _run_synthetic(
        tmp_path,
        monkeypatch,
        variant="cross_district_duplicate_geometry",
        out_name="dupgeom",
    )
    parcels2 = _read_csv(geom_dest / "parcel_statistics.csv")
    d1 = next(row for row in parcels2 if row["cadastral_code"] == "100001")
    d2 = next(row for row in parcels2 if row["cadastral_code"] == "100002")
    muni2 = next(row for row in parcels2 if row["geography_level"] == "municipality")
    assert int(d1["geometry_parcel_count"]) == 1
    assert int(d1["records_raw"]) == 2
    assert int(d1["removed_cross_district_duplicates"]) == 1
    assert int(d2["geometry_parcel_count"]) == 2
    assert int(d2["records_raw"]) == 3
    assert int(d2["removed_cross_district_duplicates"]) == 1
    assert int(muni2["geometry_parcel_count"]) == 3
    assert int(muni2["attribute_parcel_count"]) == 4
    assert int(muni2["matched_parcel_count"]) == 3
    assert int(muni2["attribute_only_count"]) == 1
    assert int(muni2["geometry_only_count"]) == 0
    assert float(muni2["geometry_area_m2"]) == pytest.approx(750000.0)
    frame2 = gpd.read_parquet(geom_dest / "parcels.parquet")
    assert len(frame2) == 3
    assert "110001" not in set(frame2["parcel_id"])
    assert any(
        issue["check"] == "duplicate_key_quarantined"
        and issue["layer"] == "cadastre_100001"
        for issue in _read_json(geom_dest / "validation.json")["issues"]
    )

    # Wrong cadastral membership is excluded and reported.
    member_cp, _, member_dest, _ = _run_synthetic(
        tmp_path, monkeypatch, variant="wrong_membership", out_name="membership"
    )
    member_parcels = _read_csv(member_dest / "parcel_statistics.csv")
    member_d2 = next(
        row for row in member_parcels if row["cadastral_code"] == "100002"
    )
    assert int(member_d2["geometry_parcel_count"]) == 2
    assert int(member_d2["records_raw"]) == 3
    assert int(member_d2["membership_excluded_count"]) == 1
    assert member_d2["status"] == "validated_with_limitations"
    frame3 = gpd.read_parquet(member_dest / "parcels.parquet")
    assert "129999" not in set(frame3["parcel_id"])
    assert any(
        issue["check"] == "parcel_membership_excluded"
        for issue in _read_json(member_dest / "validation.json")["issues"]
    )

    # Overlap between cadastral districts is measured separately from dissolved coverage.
    overlap_cp, _, overlap_dest, _ = _run_synthetic(
        tmp_path, monkeypatch, variant="cross_district_overlap", out_name="district_ov"
    )
    overlap_parcels = _read_csv(overlap_dest / "parcel_statistics.csv")
    overlap_muni = next(
        row for row in overlap_parcels if row["geography_level"] == "municipality"
    )
    overlap_d2 = next(
        row for row in overlap_parcels if row["cadastral_code"] == "100002"
    )
    assert float(overlap_muni["overlap_area_above_sliver_m2"]) == pytest.approx(10000.0)
    assert float(overlap_muni["cross_district_overlap_area_m2"]) == pytest.approx(10000.0)
    assert int(overlap_muni["cross_district_overlap_pair_count"]) == 1
    assert float(overlap_d2["outside_ruian_district_m2"]) == pytest.approx(10000.0)
    assert any(
        issue["check"] == "parcel_cross_district_overlap"
        for issue in _read_json(overlap_dest / "validation.json")["issues"]
    )


def test_g5_coordinate_plausibility_source_contracts_and_mixed_vintage(tmp_path, monkeypatch):
    false_frame = gpd.GeoDataFrame(
        geometry=[box(14, 49, 15, 50)], crs=spatial_layers.METRIC_CRS
    )
    result = spatial._coordinate_check([false_frame])
    assert result["finite"] is True
    assert result["plausible"] is False
    assert result["errors"]
    with pytest.raises(ValueError):
        spatial_layers.coordinate_extent(false_frame, "false_box")
    valid_frame = gpd.GeoDataFrame(
        geometry=[_box(0, 0, 10, 10)], crs=spatial_layers.METRIC_CRS
    )
    positive = spatial._coordinate_check([valid_frame])
    assert positive["finite"] is True and positive["plausible"] is True

    # Core RÚIAN boundary with implausible coordinates fails terminally.
    with pytest.raises(ValueError, match="validation failed"):
        _run_synthetic(
            tmp_path,
            monkeypatch,
            bad_ruian_coordinates=True,
            out_name="badcoord",
        )
    bad_cp = _read_json(tmp_path / "badcoord" / "checkpoint.json")
    assert bad_cp["state"] == "validation_failed"
    bad_evidence = _read_json(
        tmp_path / "badcoord" / bad_cp["result_directory"] / "evidence.json"
    )
    assert bad_evidence["findings"]
    assert all(
        item["status"] == "rejected" and item["value"] is None
        for item in bad_evidence["findings"]
    )

    # Optional cadastral district with implausible coordinates is isolated.
    cad_cp, _, cad_dest, _ = _run_synthetic(
        tmp_path, monkeypatch, variant="invalid_coordinates", out_name="badcad"
    )
    assert cad_cp["state"] == "complete_with_limitations"
    cad_parcels = _read_csv(cad_dest / "parcel_statistics.csv")
    district2 = next(row for row in cad_parcels if row["cadastral_code"] == "100002")
    assert district2["status"] == "unavailable"
    assert district2["geometry_parcel_count"] == ""
    district1 = next(row for row in cad_parcels if row["cadastral_code"] == "100001")
    assert int(district1["geometry_parcel_count"]) == 2
    buildings = _read_csv(cad_dest / "registered_building_statistics.csv")
    assert int(
        next(
            row
            for row in buildings
            if row["geography_level"] == "municipality"
            and row["residential_type"] == "all"
        )["building_count"]
    ) == 6
    cad_sources = _read_json(cad_dest / "sources.json")
    assert cad_sources["rejected_or_unavailable"]["cadastre_100002"]["status"] == "rejected"

    # Optional VFR layer with implausible coordinates is rejected while other families remain.
    vfr_cp, _, vfr_dest, _ = _run_synthetic(
        tmp_path, monkeypatch, vfr_bad_coordinates=True, out_name="badvfr"
    )
    assert vfr_cp["state"] == "complete_with_limitations"
    assert all(
        row["status"] == "unavailable"
        for row in _read_csv(vfr_dest / "registered_building_statistics.csv")
    )
    assert _read_csv(vfr_dest / "parcel_statistics.csv")
    assert _read_csv(vfr_dest / "settlement_structure.csv")
    assert "vfr_source_rejected" in {
        issue["check"] for issue in _read_json(vfr_dest / "validation.json")["issues"]
    }

    # Header/source contract modes reject and isolate the VFR family without crashing.
    for mode in (
        "bad_version",
        "bad_record_type",
        "bad_batch_type",
        "bad_date",
        "missing_isui",
        "wrong_type",
        "malformed_xml",
        "missing_data",
    ):
        cp, _, dest, _ = _run_synthetic(
            tmp_path,
            monkeypatch,
            vfr_header_mode=mode,
            out_name=f"mode_{mode}",
        )
        assert cp["state"] == "complete_with_limitations", mode
        assert all(
            row["status"] == "unavailable"
            for row in _read_csv(dest / "registered_building_statistics.csv")
        ), mode
        assert _read_csv(dest / "parcel_statistics.csv"), mode
        assert _read_csv(dest / "land_categories.csv"), mode
        sources = _read_json(dest / "sources.json")
        rejected_vfr = [
            name
            for name in sources["rejected_or_unavailable"]
            if name.startswith("vfr_buildings")
        ]
        assert rejected_vfr, mode

    # Historical mixed-vintage snapshot: VFR-only counts remain independent;
    # cross-source derived metrics are explicitly conditional and field-dated.
    mixed_cp, _, mixed_dest, _ = _run_synthetic(
        tmp_path,
        monkeypatch,
        variant="historical_vfr_mixed",
        ruian_date="2026-12-10",
        cadastral_date="2026-12-10",
        uhdp_date=DATE,
        out_name="mixedvintage",
    )
    assert mixed_cp["state"] == "complete_with_limitations"
    territorial = _read_csv(mixed_dest / "territorial_structure.csv")[0]
    assert int(territorial["vfr_building_count"]) == 6
    assert territorial["vfr_reference_date"] == DATE
    assert "ruian_reference_date" in territorial or territorial["ruian_reference_date"] == "2026-12-10"
    assert territorial["temporal_compatibility"] == (
        "mixed_reference_dates_conditional_cross_vintage"
    )
    buildings = _read_csv(mixed_dest / "registered_building_statistics.csv")
    all_row = next(
        row
        for row in buildings
        if row["geography_level"] == "municipality"
        and row["residential_type"] == "all"
    )
    assert int(all_row["building_count"]) == 6
    assert all_row["status"] == "validated_with_limitations"
    assert all_row["temporal_compatibility"] == "same_reference_date"
    assert all_row["source_reference_dates"] == f"vfr={DATE}"
    mixed_part = next(
        row
        for row in buildings
        if row["geography_level"] == "municipality_part"
        and row["geography_code"] == "800001"
        and row["residential_type"] == "all"
    )
    assert mixed_part["temporal_compatibility"] == (
        "mixed_reference_dates_conditional_cross_vintage"
    )
    unknown_part = [
        row
        for row in buildings
        if row["geography_level"] == "municipality_part"
        and row["geography_code"] == "899999"
    ]
    assert unknown_part and int(unknown_part[0]["building_count"]) == 1
    density = _read_csv(mixed_dest / "residential_density.csv")
    footprint_row = next(
        row
        for row in density
        if row["metric"] == "mapped_residential_footprint_coverage_pct"
        and row["composition"] == "all_residential"
    )
    assert footprint_row["status"] == "validated_with_limitations"
    assert footprint_row["temporal_compatibility"] == (
        "mixed_reference_dates_conditional_cross_vintage"
    )
    net_row = next(
        row
        for row in density
        if row["metric"] == "net_residential_density_recorded_dwellings_per_ha"
    )
    assert net_row["status"] == "validated_with_limitations"
    assert net_row["temporal_compatibility"] == (
        "mixed_reference_dates_conditional_cross_vintage"
    )
    evidence = _read_json(mixed_dest / "evidence.json")
    vfr_finding = next(
        item
        for item in evidence["findings"]
        if item["id"] == "SPATIAL-TERRITORY-VFR_RESIDENTIAL_BUILDING_COUNT"
    )
    parcel_finding = next(
        item
        for item in evidence["findings"]
        if item["id"] == "SPATIAL-TERRITORY-PARCEL_GEOMETRY_COUNT"
    )
    assert vfr_finding["reference_date"] == DATE
    assert any("vfr_buildings" in source for source in vfr_finding["source_ids"])
    assert "2026-12-10" in str(parcel_finding["reference_date"])
    assert all("vfr_buildings" not in source for source in parcel_finding["source_ids"])

    # Unknown reference dates are not verified matches and withhold date-dependent
    # cross-source metrics rather than producing same-date validated values.
    unknown_cp, _, unknown_dest, _ = _run_synthetic(
        tmp_path,
        monkeypatch,
        omit_ruian_metadata=True,
        omit_cadastral_metadata=True,
        out_name="unknowndates",
    )
    assert unknown_cp["state"] == "complete_with_limitations"
    unknown_density = _read_csv(unknown_dest / "residential_density.csv")
    grid_row = next(
        row
        for row in unknown_density
        if row["metric"] == "gross_grid_recorded_dwellings_per_gross_ha"
        and row["geographic_group"] == "all_eligible_cells"
        and row["composition"] == "all"
    )
    assert grid_row["status"] == "unavailable"
    assert grid_row["median"] == ""
    footprint_unknown = next(
        row
        for row in unknown_density
        if row["metric"] == "mapped_residential_footprint_coverage_pct"
        and row["composition"] == "all_residential"
    )
    assert footprint_unknown["status"] == "unavailable"
    assert footprint_unknown["value"] == ""
    unknown_parcels = _read_csv(unknown_dest / "parcel_statistics.csv")
    unknown_muni = next(
        row for row in unknown_parcels if row["geography_level"] == "municipality"
    )
    assert unknown_muni["coverage_of_ruian_district_pct"] == ""
    unknown_land = [
        row
        for row in _read_csv(unknown_dest / "land_categories.csv")
        if row["geography_level"] == "cadastral_district"
    ]
    assert all(row["comparison_status"] != "matched" for row in unknown_land)


def test_g6_density_configuration_edge_cells_and_proxy_diagnostics(tmp_path, monkeypatch):
    defaults = spatial._density_settings()
    assert defaults == spatial.DEFAULT_DENSITY_SETTINGS
    for bad in (
        {"grid_size_m": 0},
        {"grid_size_m": -10},
        {"grid_min_buildings": 0},
        {"grid_min_buildings": 1.5},
        {"grid_min_dwelling_coverage": 0},
        {"grid_min_dwelling_coverage": 1.5},
        {"grid_family_threshold": 0},
        {"core_density_threshold": 0},
        {"dominant_settlement_share": -0.1},
    ):
        with pytest.raises(ValueError):
            spatial._density_settings(bad)
    custom = {
        "grid_size_m": 220,
        "grid_min_buildings": 2,
        "grid_min_dwelling_coverage": 0.8,
        "grid_family_threshold": 0.5,
        "core_density_threshold": 5,
        "dominant_settlement_share": 0.5,
    }
    default_cp, _, default_dest, _ = _run_synthetic(
        tmp_path, monkeypatch, out_name="density_default"
    )
    custom_cp, _, custom_dest, _ = _run_synthetic(
        tmp_path,
        monkeypatch,
        out_name="density_custom",
        run_options=custom,
    )
    assert custom_cp["fingerprint"] != default_cp["fingerprint"]
    parameters = _read_json(custom_dest / "parameters.json")
    assert parameters["settings"]["grid_size_m"] == 220
    assert parameters["settings"]["grid_min_buildings"] == 2
    assert parameters["settings"]["core_density_threshold"] == 5.0
    density = _read_csv(custom_dest / "residential_density.csv")
    grid_rows = [
        row
        for row in density
        if row["metric"] == "gross_grid_recorded_dwellings_per_gross_ha"
    ]
    assert grid_rows
    assert all("cell_size_m=220" in str(row["parameters"]) for row in grid_rows)
    edge_rows = [
        row for row in density if row["metric"] == "gross_grid_edge_cell_share_pct"
    ]
    assert edge_rows and float(edge_rows[0]["value"]) > 0
    assert float(edge_rows[0]["edge_cell_share_pct"]) > 0
    mean_rows = [
        row
        for row in density
        if row["metric"] == "gross_grid_mean_cell_boundary_area_share_pct"
    ]
    assert mean_rows and 0 < float(mean_rows[0]["value"]) <= 100
    # Defaults preserve the original gross 200 m cell definition.
    default_density = _read_csv(default_dest / "residential_density.csv")
    default_grid = [
        row
        for row in default_density
        if row["metric"] == "gross_grid_recorded_dwellings_per_gross_ha"
    ]
    assert all("cell_size_m=200" in str(row["parameters"]) for row in default_grid)

    # Proxy diagnostics distinguish ambiguous joins and missing dwelling counts.
    overlapping = gpd.GeoDataFrame(
        {
            "ID_2": ["A", "B"],
            "category_key": ["13", "13"],
            "geometry": [_box(0, 0, 100, 100), _box(50, 0, 150, 100)],
        },
        crs=spatial_layers.METRIC_CRS,
    )
    building_inside = {
        "id": "1",
        "point": _point(75, 50),
        "dwelling_count": 3,
        "residential_type": "family",
        "spatial_location_usable": True,
        "footprint": None,
    }
    issues = []
    proxy = spatial._net_residential_proxy(
        CODE,
        {"accepted": [building_inside]},
        overlapping,
        issues,
    )
    assert proxy["ambiguous_building_count"] == 1
    assert proxy["matched_building_count"] == 0
    assert proxy["net_density"] is None
    assert proxy["proxy_area_m2"] is None
    assert proxy["status"] == "unavailable"
    assert any(
        issue["check"] == "net_proxy_ambiguous_point_parcel_join" for issue in issues
    )
    single = gpd.GeoDataFrame(
        {
            "ID_2": ["A"],
            "category_key": ["13"],
            "geometry": [_box(0, 0, 100, 100)],
        },
        crs=spatial_layers.METRIC_CRS,
    )
    missing_dwelling = {**building_inside, "dwelling_count": None}
    proxy2 = spatial._net_residential_proxy(
        CODE,
        {"accepted": [missing_dwelling]},
        single,
        [],
    )
    assert proxy2["matched_building_count"] == 1
    assert proxy2["missing_dwelling_building_count"] == 1
    assert proxy2["matched_missing_dwelling_building_count"] == 1
    assert proxy2["matched_dwelling_count"] == 0
    assert proxy2["net_density"] is None
    assert proxy2["status"] == "validated_with_limitations"


def test_missing_optional_uhdp_family_does_not_zero_or_break_other_families(tmp_path, monkeypatch):
    checkpoint, _, destination, _ = _run_synthetic(
        tmp_path, monkeypatch, omit_uhdp=True, out_name="nouhdp"
    )
    assert checkpoint["state"] == "complete_with_limitations"
    land = [
        row
        for row in _read_csv(destination / "land_categories.csv")
        if row["geography_level"] == "municipality"
    ]
    assert land
    assert all(row["comparison_status"] == "uhdp_unavailable" for row in land)
    assert all(row["uhdp_parcel_count"] == "" for row in land)
    assert all(row["uhdp_area_m2"] == "" for row in land)
    checks = _read_csv(destination / "spatial_layer_validation.csv")
    assert any(
        row["check"] == "uhdp_same_date_reconciliation"
        and row["status"] == "unavailable"
        for row in checks
    )
    assert _read_csv(destination / "parcel_statistics.csv")
    assert _read_csv(destination / "registered_building_statistics.csv")
    assert _read_csv(destination / "settlement_structure.csv")
    sources = _read_json(destination / "sources.json")
    assert any("uhdp" in name for name in sources["rejected_or_unavailable"])


def test_g4_original_inventory_cross_district_conflicts_before_local_quarantine(
    tmp_path, monkeypatch
):
    # Local duplicate in district 100001 plus one copy of the same ID in district
    # 100002: original-inventory conflict detection must remove every copy in both
    # districts before local duplicate quarantine can hide the cross-district clash.
    geom_cp, _, geom_dest, _ = _run_synthetic(
        tmp_path,
        monkeypatch,
        variant="local_cross_geometry",
        out_name="local_cross_geom",
    )
    assert geom_cp["state"] == "complete_with_limitations"
    geom_parcels = _read_csv(geom_dest / "parcel_statistics.csv")
    g1 = next(row for row in geom_parcels if row["cadastral_code"] == "100001")
    g2 = next(row for row in geom_parcels if row["cadastral_code"] == "100002")
    gm = next(
        row for row in geom_parcels if row["geography_level"] == "municipality"
    )
    assert int(g1["raw_geometry_record_count"]) == 3
    assert int(g1["accepted_geometry_record_count"]) == 1
    assert int(g1["geometry_parcel_count"]) == 1
    assert int(g1["removed_cross_district_duplicates"]) == 2
    assert int(g2["raw_geometry_record_count"]) == 3
    assert int(g2["accepted_geometry_record_count"]) == 2
    assert int(g2["geometry_parcel_count"]) == 2
    assert int(g2["removed_cross_district_duplicates"]) == 1
    assert int(gm["raw_geometry_record_count"]) == 6
    assert int(gm["accepted_geometry_record_count"]) == 3
    assert g1["inventory_status"] == "partial"
    assert g2["inventory_status"] == "partial"
    assert gm["inventory_status"] == "partial"
    assert gm["status"] != "validated"
    assert g1["status"] == "validated_with_limitations"
    assert g2["status"] == "validated_with_limitations"
    frame = gpd.read_parquet(geom_dest / "parcels.parquet")
    assert "110002" not in set(frame["parcel_id"])
    issues = _read_json(geom_dest / "validation.json")["issues"]
    assert any(
        issue["check"] == "duplicate_key_quarantined"
        and issue["layer"] == "cadastre_100001"
        and issue.get("original_source_inventory") is True
        for issue in issues
    )
    assert any(
        issue["check"] == "duplicate_key_quarantined"
        and issue["layer"] == "cadastre_100002"
        and issue.get("original_source_inventory") is True
        for issue in issues
    )
    # Quarantined geometry records make the parcel inventory partial: accepted
    # subtotals remain, but no complete denominators, shares, observed-absent
    # categories or verified UHDP matches.
    geom_land = _read_csv(geom_dest / "land_categories.csv")
    assert all(
        row["comparison_status"] != "matched"
        and row["uhdp_parcel_count"] == ""
        and row["uhdp_area_m2"] == ""
        and row["share_registered_area_pct"] == ""
        and row["share_geometry_area_pct"] == ""
        and row["category_status"] != "observed_absent"
        for row in geom_land
    )
    assert all(
        row["registered_denominator_status"] in {"partial", "unavailable"}
        and row["geometry_denominator_status"] in {"partial", "unavailable"}
        for row in geom_land
    )
    geom_cadastral = _read_csv(geom_dest / "cadastral_districts.csv")
    assert all(
        row["uhdp_comparison_status"] != "matched"
        for row in geom_cadastral
        if row["geography_level"] == "cadastral_district"
    )
    g1_land = [
        row
        for row in geom_land
        if row["geography_level"] == "cadastral_district"
        and row["cadastral_code"] == "100001"
    ]
    assert g1_land
    assert sum(
        float(row["geometry_area_m2"] or 0) for row in g1_land
    ) == pytest.approx(250000.0)
    assert sum(
        float(row["registered_area_m2"] or 0) for row in g1_land
    ) == pytest.approx(500000.0)

    # Same regression for attribute ID conflicts: local duplicate in district
    # 100001 plus one same-ID record in district 100002 removes all three copies.
    attr_cp, _, attr_dest, _ = _run_synthetic(
        tmp_path,
        monkeypatch,
        variant="local_cross_attribute",
        out_name="local_cross_attr",
    )
    assert attr_cp["state"] == "complete_with_limitations"
    attr_parcels = _read_csv(attr_dest / "parcel_statistics.csv")
    a1 = next(row for row in attr_parcels if row["cadastral_code"] == "100001")
    a2 = next(row for row in attr_parcels if row["cadastral_code"] == "100002")
    am = next(
        row for row in attr_parcels if row["geography_level"] == "municipality"
    )
    assert int(a1["raw_geometry_record_count"]) == 2
    assert int(a1["accepted_geometry_record_count"]) == 2
    assert int(a1["raw_attribute_record_count"]) == 3
    assert int(a1["accepted_attribute_record_count"]) == 1
    assert int(a1["attribute_parcel_count"]) == 1
    assert int(a1["geometry_only_count"]) == 1
    assert int(a2["raw_attribute_record_count"]) == 3
    assert int(a2["accepted_attribute_record_count"]) == 2
    assert int(a2["attribute_parcel_count"]) == 2
    assert int(am["raw_attribute_record_count"]) == 6
    assert int(am["accepted_attribute_record_count"]) == 3
    assert a1["inventory_status"] == "partial"
    assert a2["inventory_status"] == "partial"
    assert am["inventory_status"] == "partial"
    assert am["status"] != "validated"
    attr_land = _read_csv(attr_dest / "land_categories.csv")
    assert all(
        row["comparison_status"] != "matched"
        and row["uhdp_parcel_count"] == ""
        and row["uhdp_area_m2"] == ""
        and row["share_registered_area_pct"] == ""
        and row["share_geometry_area_pct"] == ""
        and row["category_status"] != "observed_absent"
        for row in attr_land
    )
    assert all(
        row["registered_denominator_status"] in {"partial", "unavailable"}
        and row["geometry_denominator_status"] in {"partial", "unavailable"}
        for row in attr_land
    )
    a1_land = [
        row
        for row in attr_land
        if row["geography_level"] == "cadastral_district"
        and row["cadastral_code"] == "100001"
    ]
    assert sum(
        float(row["registered_area_m2"] or 0) for row in a1_land
    ) == pytest.approx(250000.0)
    assert sum(
        float(row["geometry_area_m2"] or 0) for row in a1_land
    ) == pytest.approx(500000.0)
    attr_issues = _read_json(attr_dest / "validation.json")["issues"]
    assert any(
        issue["check"] == "duplicate_key_quarantined"
        and issue["layer"] == "cadastre_100001_attributes"
        and issue.get("original_source_inventory") is True
        for issue in attr_issues
    )
    assert any(
        issue["check"] == "duplicate_key_quarantined"
        and issue["layer"] == "cadastre_100002_attributes"
        and issue.get("original_source_inventory") is True
        for issue in attr_issues
    )


def test_complete_inventory_preserves_clean_denominators_and_matches(
    tmp_path, monkeypatch
):
    checkpoint, _, destination, _ = _run_synthetic(
        tmp_path, monkeypatch, out_name="clean_inventory"
    )
    assert checkpoint["state"] == "complete"
    parcels = _read_csv(destination / "parcel_statistics.csv")
    municipality = next(
        row for row in parcels if row["geography_level"] == "municipality"
    )
    assert municipality["inventory_status"] == "complete"
    assert int(municipality["inventory_complete_district_count"]) == 2
    assert int(municipality["raw_geometry_record_count"]) == int(
        municipality["accepted_geometry_record_count"]
    )
    assert int(municipality["raw_attribute_record_count"]) == int(
        municipality["accepted_attribute_record_count"]
    )
    land = _read_csv(destination / "land_categories.csv")
    assert any(row["category_status"] == "observed_absent" for row in land)
    municipality_land = [
        row for row in land if row["geography_level"] == "municipality"
    ]
    assert all(row["comparison_status"] == "matched" for row in municipality_land)
    assert all(
        row["registered_denominator_status"] == "complete"
        and row["geometry_denominator_status"] == "complete"
        and row["inventory_status"] == "complete"
        for row in municipality_land
    )
    assert sum(
        float(row["share_registered_area_pct"]) for row in municipality_land
    ) == pytest.approx(100.0)
