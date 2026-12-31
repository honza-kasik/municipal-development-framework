"""Census 2021 household and dwelling composition on the housing page (#32)."""

# ruff: noqa: E501

import copy
import re

from municipal_framework import publication_composition as pc
from municipal_framework.census_composition_publication import (
    census_composition_data,
    csv_rows,
)
from municipal_framework.publication_pages import housing as page_housing
from municipal_framework.publication_pages import overview_cards
from municipal_framework.publication_readability import (
    internal_identifier_problems,
    page_readability_problems,
)

_counter = iter(range(1, 10_000))


def finding(field, value, unit, codes, *, year=2021, category_status="reported", usable=True, denominator=None):
    number = next(_counter)
    return {
        "id": f"housing:HOUSING-CENSUS-{year}-{field}-{number}",
        "domain": "housing",
        "kind": "census_observation",
        "field": field,
        "value": value,
        "unit": unit,
        "year": year,
        "reference_period": f"{year}-03-26",
        "dimension_codes": dict(codes),
        "dimensions": {key: (value_ or "total") for key, value_ in codes.items()},
        "denominator": denominator,
        "category_status": category_status,
        "usable": usable,
        "status": "validated",
        "consumption_status": "validated" if usable else "rejected",
    }


TYPES = {"": 4238, "12": 2665, "13": 2602, "14": 2135, "4": 1718, "5": 416, "6": 0, "7": 1, "15": 467, "8": 70, "9": 397, "10": 63, "11": 1573, "1100": 1512, "20": 61}
PERSONS = {"": 9372, "12": 7738, "13": 7421, "14": 6283, "4": 5027, "5": 1254, "7": 2, "15": 1138, "8": 166, "9": 972, "10": 317, "11": 1634, "1100": 1512, "20": 122}
SIZES = {"1": 1512, "2": 1337, "3": 625, "4": 583, "5": 135, "6": 33, "00079999": 13}
CHILDREN = {"14": {"0": 1276, "1": 350, "2": 413, "00039999": 96}, "15": {"0": 216, "1": 144, "2": 88, "00039999": 19}}
TENURE = {"1": 1639, "2": 1035, "3": 233, "4": 655, "8": 117, "9": 77}
FLOOR = {"399999610040000": 187, "410040610060000": 649, "410060610080000": 1200, "410080620100000": 518, "420100620120000": 372, "420120620150000": 333, "420150799999000": 434}
FLOOR_LABELS = {"399999610040000": "do 39,9 m2", "410040610060000": "40,0-59,9 m2", "410060610080000": "60,0-79,9 m2", "410080620100000": "80,0-99,9 m2", "420100620120000": "100,0-119,9 m2", "420120620150000": "120,0-149,9 m2", "420150799999000": "150,0 a více m2"}
ROOMS = {"1": 157, "2": 934, "3": 1394, "4": 671, "00059999": 598}


def categories(field, values, unknown_code, unknown_value, labels=None):
    rows = [finding(field, 3966, "occupied_dwelling", {"category": ""}, denominator=3966)]
    for code, value in values.items():
        row = finding(field, value, "occupied_dwelling", {"category": code}, denominator=3966)
        if labels:
            row["dimensions"]["category"] = labels[code]
        rows.append(row)
    rows.append(finding(field, unknown_value, "occupied_dwelling", {"category": unknown_code}, category_status="unknown_or_unspecified", denominator=3966))
    return rows


def all_findings():
    rows = []
    for code, value in TYPES.items():
        rows.append(finding("household_type_by_size", value, "housekeeping_household_count", {"household_type": code, "household_size": ""}))
    for code, value in PERSONS.items():
        rows.append(finding("household_members_or_mean_members", value, "household_member", {"household_type": code, "household_size": ""}))
        rows.append(finding("household_members_or_mean_members", round(value / TYPES[code], 2), "members_per_household", {"household_type": code, "household_size": ""}))
    for code, value in SIZES.items():
        rows.append(finding("household_type_by_size", value, "housekeeping_household_count", {"household_type": "", "household_size": code}))
    for family, values in CHILDREN.items():
        for code, value in values.items():
            rows.append(finding("household_type_by_dependent_children", value, "housekeeping_household_count", {"household_type": family, "dependent_children": code}))
    rows += categories("dwelling_legal_reason_of_use", TENURE, "99", 210)
    rows += categories("dwelling_floor_area_category", FLOOR, "9", 273, FLOOR_LABELS)
    rows += categories("dwelling_habitable_rooms_category", ROOMS, "9", 212)
    rows.append(finding("dwelling_habitable_rooms_category_mean", 3.25, "habitable_rooms_per_dwelling", {"category": ""}))
    for building, occupied, everything in (("", 3966, 4567), ("51", 2003, 2492), ("4", 1902, 1999), ("55", 61, 76)):
        rows.append(finding("dwelling_occupancy_by_building_type", occupied, "dwelling_count", {"building_type": building, "occupancy": "1"}))
        rows.append(finding("dwelling_occupancy_by_building_type", everything, "dwelling_count", {"building_type": building, "occupancy": ""}))
    for building, value in (("all", 3706), ("Rodinné domy", 1869), ("Bytové domy", 1802), ("Ostatní budovy (bez rodinných a bytových domů)", 35)):
        rows.append(finding("dwelling_occupancy_2011", value, "occupied_dwelling", {"building_type": building, "category": "occupied"}, year=2011, denominator=value))
    for family, values in {"4": {"0": 1078, "1": 233, "2": 336, "00039999": 71}, "6": {"0": 0, "1": 0, "2": 0, "00039999": 0}}.items():
        for code, value in values.items():
            rows.append(finding("household_type_by_dependent_children", value, "housekeeping_household_count", {"household_type": family, "dependent_children": code}))
    rows.append(finding("household_count_2011", 3925, "housekeeping_household", {"category": "total"}, year=2011))
    for category, value in {
        "single_person_households": 1111, "couple_without_dependent_children": 1226, "couple_with_dependent_children": 893,
        "single_parent_without_dependent_children": 253, "single_parent_with_dependent_children": 249,
        "two_or_more_families": 67, "multi_person_nonfamily_households": 126, "one_family_total": 2621,
    }.items():
        rows.append(finding("household_type_2011", value, "housekeeping_household", {"category": category}, year=2011, denominator=3925))
    for category, value in {"owner_of_building": 1535, "owner_of_dwelling": 642, "rental": 549, "cooperative": 603}.items():
        rows.append(finding("dwelling_tenure_2011", value, "occupied_dwelling", {"building_type": "all", "category": category}, year=2011, denominator=3706))
    return rows


def replace(rows, field, codes, **changes):
    out = copy.deepcopy(rows)
    for row in out:
        if row["field"] == field and all(row["dimension_codes"].get(k) == v for k, v in codes.items()):
            row.update(changes)
    return out


def test_household_types_form_one_partition_of_all_households():
    data = census_composition_data(all_findings())
    block = data["blocks"]["households"]
    assert block["status"] == "available"
    values = {row["key"]: row["value"] for row in block["rows"]}
    assert values == {
        "single": 1512, "couple_no_children": 1276, "couple_children": 859,
        "lone_parent_no_children": 216, "lone_parent_children": 251,
        "several_families": 63, "multi_nonfamily": 61,
    }
    # Subtotals (family / non-family / one family) are checked, never added again.
    assert sum(values.values()) == block["total"]["value"] == 4238
    couple_children = next(row for row in block["rows"] if row["key"] == "couple_children")
    assert len(couple_children["ids"]) == 3


def test_dwelling_categories_keep_unknown_last_and_shares_use_all_occupied_dwellings():
    data = census_composition_data(all_findings())
    tenure = data["blocks"]["tenure"]
    assert [row["label"] for row in tenure["rows"]][-1] == "Nezjištěno"
    assert tenure["rows"][-1]["unknown"] is True
    assert round(sum(row["share"] for row in tenure["rows"]), 6) == 100
    floor = data["blocks"]["floor"]
    assert [row["label"] for row in floor["rows"]][:2] == ["do 39,9 m²", "40,0–59,9 m²"]
    assert data["blocks"]["rooms"]["mean"]["value"] == 3.25


def test_gated_category_withholds_only_its_block_and_never_becomes_zero():
    rows = replace(all_findings(), "dwelling_legal_reason_of_use", {"category": "4"}, usable=False, consumption_status="rejected")
    data = census_composition_data(rows)
    assert data["blocks"]["tenure"]["status"] == "unavailable"
    assert data["blocks"]["tenure"]["rows"] == []
    assert data["blocks"]["floor"]["status"] == "available"
    assert data["blocks"]["households"]["status"] == "available"
    assert not any(block["key"] == "tenure" for block in data["comparison_2011"])


def test_inconsistent_hierarchy_is_unavailable():
    rows = replace(all_findings(), "household_type_by_dependent_children", {"household_type": "14", "dependent_children": "2"}, value=400)
    assert census_composition_data(rows)["blocks"]["households"]["status"] == "unavailable"
    rows = replace(all_findings(), "dwelling_habitable_rooms_category", {"category": "3"}, value=1000)
    assert census_composition_data(rows)["blocks"]["rooms"]["status"] == "unavailable"


def test_observed_zero_stays_zero_and_unpublished_values_stay_dashes():
    data = census_composition_data(all_findings())
    partnership = next(row for row in data["hierarchy"] if row["code"] == "6")
    assert partnership["households"]["value"] == 0
    assert partnership["persons"] is None and partnership["mean"] is None


def test_2011_is_a_separate_limited_view_without_calculated_change():
    data = census_composition_data(all_findings())
    blocks = {block["key"]: block for block in data["comparison_2011"]}
    assert blocks["households"]["complete"] is True
    assert blocks["tenure"]["complete"] is False  # other and unknown are not listed in 2011
    assert "rooms" not in blocks  # 2011 rooms findings are absent here
    rows = csv_rows(data)
    old = [row for row in rows if row["census_year"] == 2011]
    assert old and {row["comparability"] for row in old} == {"limited_original_2011_territory_and_definitions"}
    assert all("change" not in key for key in rows[0])


class FakeContext:
    domains = ["housing"]

    def __init__(self, findings):
        self.findings = findings
        self.all_findings = {item["id"]: item for item in findings}
        self.claims = []

    def findings_for(self, domain, *, kind=None, usable=True, **_):
        return [item for item in self.findings if item["domain"] == domain and (kind is None or item["kind"] == kind)]

    def add_claim(self, page, section, label, **kwargs):
        self.claims.append((label, kwargs))


def test_section_has_exact_tables_csv_link_and_matching_claims():
    context = FakeContext(all_findings())
    section = page_housing.build_census_composition_section(context, "bydleni")
    assert 'id="domacnosti-a-byty"' in section
    assert "26. 3. 2021" in section
    assert section.count('<details class="exact-values">') >= 6
    assert "data/domacnosti-a-byty-scitani-2021.csv" in section
    assert "<script" not in section
    assert "Srovnání se sčítáním 2011 (jen orientační)" in section
    for label, kwargs in context.claims:
        ids = kwargs["evidence_ids"]
        values = [context.all_findings[item]["value"] for item in ids]
        if kwargs.get("kind") == "census_aggregate":
            assert sum(values) == kwargs["value"], label
        elif kwargs.get("kind") == "census_share":
            assert 0 <= kwargs["value"] <= 100
        else:
            assert values == [kwargs["value"]], label
    reader = pc._dedupe_keyed_blocks(pc._dedupe_identical_paragraphs(pc._dedupe_table_hints(section)))
    page = f"<html><body><main><h1>Bydlení</h1>{reader}</main></body></html>"
    assert internal_identifier_problems("bydleni.html", page) == []
    assert page_readability_problems("bydleni.html", page) == []
    text = re.sub(r"<[^>]+>", " ", section)
    assert "Nezjištěno" in text and "do 39,9 m²" in text


def test_unavailable_blocks_are_explained():
    rows = replace(all_findings(), "dwelling_floor_area_category", {"category": ""}, usable=False, consumption_status="rejected")
    section = page_housing.build_census_composition_section(FakeContext(rows), "bydleni")
    assert "Obydlené byty podle plochy: údaj nezobrazujeme" in section


def test_no_admitted_census_findings_means_no_section():
    assert page_housing.build_census_composition_section(FakeContext([]), "bydleni") == ""


def test_occupied_dwellings_by_kind_of_house_and_children_matrix():
    data = census_composition_data(all_findings())
    building = data["blocks"]["building_type"]
    assert building["status"] == "available"
    assert [(row["label"], row["value"], row["all_dwellings"]["value"]) for row in building["rows"]] == [
        ("Rodinné domy", 2003, 2492), ("Bytové domy", 1902, 1999), ("Ostatní budovy", 61, 76),
    ]
    assert building["all_dwellings_total"]["value"] == 4567
    matrix = {row["code"]: row for row in data["children_matrix"]}
    assert matrix["6"]["cells"]["0"]["value"] == 0  # observed zero, not missing
    assert set(matrix["4"]["cells"]) == {"0", "1", "2", "00039999"}
    comparison = {block["key"]: block for block in data["comparison_2011"]}
    assert comparison["building_type"]["complete"] is True
    assert comparison["tenure"]["old_total"]["ids"]  # 2011 denominator is itself a finding
    section = page_housing.build_census_composition_section(FakeContext(all_findings()), "bydleni")
    assert "V rodinných domech je 51\u00a0% z nich, v bytových domech 48\u00a0%." in section
    assert "údaj nezobrazujeme" not in section


def test_2011_total_without_its_own_finding_is_withheld():
    rows = replace(all_findings(), "dwelling_occupancy_2011", {"building_type": "all"}, usable=False, consumption_status="rejected")
    data = census_composition_data(rows)
    tenure = next(block for block in data["comparison_2011"] if block["key"] == "tenure")
    assert tenure["old_total"]["value"] is None and tenure["old_total"]["ids"] == []
    context = FakeContext(rows)
    section = page_housing.build_census_composition_section(context, "bydleni")
    table = section.split("Obydlené byty podle právního důvodu užívání: sčítání 2011 a 2021")[1].split("</table>")[0]
    assert "3 706" not in table
    assert not [label for label, _ in context.claims if label.startswith("Sčítání 2011: Obydlené byty podle právního") and label.endswith("celkem")]


def test_2021_categories_without_2011_counterpart_are_named():
    data = census_composition_data(all_findings())
    tenure = next(block for block in data["comparison_2011"] if block["key"] == "tenure")
    assert tenure["new_missing"] == ["Jiné bezplatné užívání", "Jiný důvod užívání", "Nezjištěno"]
    section = page_housing.build_census_composition_section(FakeContext(all_findings()), "bydleni")
    assert "kategorie z roku 2021 bez obdoby v roce 2011 (jiné bezplatné užívání, jiný důvod užívání, nezjištěno)" in section


def test_overview_card_depends_only_on_census_data():
    context = FakeContext(all_findings())
    card = overview_cards.build_census_overview_card(context)
    assert 'href="bydleni.html#domacnosti-a-byty"' in card
    assert overview_cards.build_census_overview_card(FakeContext([])) == ""
