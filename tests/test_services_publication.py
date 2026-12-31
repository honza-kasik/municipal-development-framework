import re

from municipal_framework import publication_common, publication_exports, publication_maps
from municipal_framework import services_publication as sp
from municipal_framework.publication_pages import overview_cards
from municipal_framework.publication_pages import services as page_services
from tests.page_checks import assert_claims_match_findings, assert_readable

CODE = "500001"
PARTS = (("1001", "Testov"), ("1002", "Bezdomí"))


def _gated(row, field, value, evidence_id, *, usable=True, status="validated"):
    row = dict(row)
    row[field] = value if usable else None
    row["metric_status"] = {
        field: {
            "evidence_id": evidence_id,
            "usable": usable,
            "consumption_status": status if usable else "rejected",
            "status": status,
        }
    }
    return row


def fixture(*, reject_distance=False, missing_capacity=False):
    findings = []

    def finding(evidence_id, value):
        findings.append({"id": evidence_id, "domain": "services", "value": value, "usable": True})
        return evidence_id

    counts, accessibility, capacity = [], [], []
    for key in sp.SERVICE_KEYS:
        total = 2 if key in {"kindergarten", "pharmacy"} else 0
        counts.append(
            _gated(
                {"geography_level": "municipality", "geography_code": CODE, "service_type": key},
                "registered_places",
                total,
                finding(f"services:COUNT-M-{key}", total),
            )
        )
        for index, (code, name) in enumerate(PARTS):
            value = total if index == 0 else 0
            counts.append(
                _gated(
                    {
                        "geography_level": "municipality_part",
                        "geography_code": code,
                        "geography_name": name,
                        "service_type": key,
                    },
                    "registered_places",
                    value,
                    finding(f"services:COUNT-{code}-{key}", value),
                )
            )
            distance = 150.0 if index == 0 else 4200.0
            rejected = reject_distance and index == 1 and key == "gp_adult"
            accessibility.append(
                _gated(
                    {
                        "municipality_part_code": code,
                        "municipality_part_name": name,
                        "service_type": key,
                        "nearest_in_municipality": "false" if index == 1 else "true",
                    },
                    "distance_m",
                    distance,
                    finding(f"services:DIST-{code}-{key}", distance),
                    usable=not rejected,
                    status="limited",
                )
            )
    for facility, key, value, codes in (
        ("F1", "kindergarten", 40, "1001"),
        ("F2", "kindergarten", 25, "1001;1002"),
        ("F3", "basic_school", 300, "1001"),
    ):
        missing = missing_capacity and facility == "F2"
        row = {
            "facility_id": facility,
            "service_type": key,
            "name": f"Škola {facility}, příspěvková organizace",
            "capacity_unit_label": "dítě" if key == "kindergarten" else "žák",
            "municipality_part_codes": codes,
            "places_outside_municipality": "0",
        }
        if missing:
            capacity.append(
                {**row, "capacity": None, "metric_status": {"capacity": {"usable": False}}}
            )
        else:
            capacity.append(
                _gated(row, "capacity", value, finding(f"services:CAP-{facility}", value))
            )
    highlight = {
        "counts": counts,
        "accessibility": accessibility,
        "capacity": capacity,
        "reference_dates": {"school": "2026-12-20", "health": "2026-12", "address": "2026-11-30"},
        "unavailable_sources": [],
    }
    return highlight, findings


class FakeContext:
    town = "Testov"
    effective_horizon = 2040

    def __init__(self, highlight, findings, *, domains=("spatial", "services")):
        self.domains = list(domains)
        self.highlights = {"services": highlight}
        self.findings = findings
        self.all_findings = {item["id"]: item for item in findings}
        self.claims = []
        self.map_data = {"available": False, "layers": []}
        self.sources = {"sources": {}}

    def add_claim(self, page, section, label, **kwargs):
        self.claims.append((label, kwargs))


def _page(monkeypatch, context, ages=None):
    monkeypatch.setattr(publication_common, "_scope_box", lambda *_args: "")
    monkeypatch.setattr(
        page_services, "age_composition_data", lambda _context: ages or {"status": "unavailable"}
    )
    return page_services.build_services_page(context)


def test_data_keeps_observed_zeros_and_gates_unusable_distances():
    highlight, _findings = fixture(reject_distance=True)
    data = sp.services_data(highlight)
    assert data["status"] == "available"
    parts = {unit["code"]: unit for unit in data["parts"]}
    assert parts["1002"]["counts"]["gp_adult"]["value"] == 0
    assert parts["1002"]["distances"]["gp_adult"]["value"] is None
    assert parts["1002"]["outside"]["pharmacy"] is True
    assert parts["1001"]["outside"]["pharmacy"] is False
    totals = data["capacity_totals"]
    assert totals["kindergarten"]["value"] == 65
    assert totals["basic_school"]["value"] == 300
    shared = next(item for item in data["facilities"] if item["facility_id"] == "F2")
    assert shared["part_names"] == ["Testov", "Bezdomí"]


def test_capacity_total_withheld_when_a_facility_lacks_capacity():
    highlight, _findings = fixture(missing_capacity=True)
    totals = sp.services_data(highlight)["capacity_totals"]
    assert totals["kindergarten"]["value"] is None
    assert totals["kindergarten"]["ids"] == []


def test_unavailable_without_any_usable_value():
    assert sp.services_data({})["status"] == "unavailable"
    assert (
        sp.services_data({"counts": [{"service_type": "pharmacy", "registered_places": 2}]})[
            "status"
        ]
        == "unavailable"
    )


def test_csv_rows_cover_municipality_parts_and_capacity():
    highlight, _findings = fixture()
    rows = sp.csv_rows(sp.services_data(highlight))
    kinds = [row["record_type"] for row in rows]
    assert kinds.count("municipality_count") == len(sp.SERVICE_KEYS)
    assert kinds.count("municipality_part") == len(sp.SERVICE_KEYS) * len(PARTS)
    assert kinds.count("school_capacity") == 3
    assert all(set(row) == set(sp.CSV_FIELDS) for row in rows)
    full_name = next(row for row in rows if row["facility_id"] == "F1")["facility_name"]
    assert full_name.endswith("příspěvková organizace")


def test_page_text_claims_and_readability(monkeypatch):
    highlight, findings = fixture(reject_distance=True)
    context = FakeContext(highlight, findings)
    result = _page(monkeypatch, context)
    body = result["body"]
    assert f'id="{sp.SECTION_ANCHOR}"' in body
    assert "<script" not in body
    assert "2\u00a0místa mateřských škol" in body and "2\u00a0lékárny" in body
    assert "0\u00a0ordinací" in body
    # The rejected distance for Bezdomí never takes part in "farthest part".
    assert "to má část <strong>Testov</strong>" in body
    # The rejected distance is a dash, never zero; outside-municipality marks stay.
    assert "4,2*" in body
    assert "Škola F2</" in body.replace("</span>", "</")
    assert (
        "příspěvková organizace"
        not in body.split("Registrovaná kapacita škol")[1].split("Kapacita patří")[0]
    )
    assert_claims_match_findings(context)
    labels = [label for label, _kwargs in context.claims]
    assert "Bezdomí – vzdálenost: praktický lékař pro dospělé" not in labels
    assert "Obec – kapacita: mateřská škola" in labels
    assert_readable("sluzby.html", "Služby", body)
    card = overview_cards.build_services_overview_card(context)
    assert card.count(f'href="sluzby.html#{sp.SECTION_ANCHOR}"') == 1


def test_page_unavailable_without_services_domain(monkeypatch):
    highlight, findings = fixture()
    context = FakeContext(highlight, findings, domains=("spatial",))
    result = _page(monkeypatch, context)
    assert "nejsou v této edici k dispozici" in result["body"]
    assert overview_cards.build_services_overview_card(context) == ""
    assert publication_exports.domain_export(context, sp) is None


YEARS = range(2026, 2042)


def _page_with_children(monkeypatch, values):
    """The services page of a run with the ``values`` by group, scenario and year."""
    highlight, findings = fixture()
    names = {key: "demography:AGE-" + "-".join(map(str, key)) for key in values}
    findings += [
        {"id": names[key], "value": value, "usable": True} for key, value in values.items()
    ]
    context = FakeContext(highlight, findings)
    presentation = {
        "status": "available", "years": list(YEARS),
        "groups": [
            {
                "id": group,
                "values": {
                    scenario: [values.get((group, scenario, year)) for year in YEARS]
                    for scenario in page_services.CHILD_SCENARIOS
                },
            }
            for group in ("preschool_3_5", "school_6_14")
        ],
    }
    monkeypatch.setattr(
        page_services, "_age_finding_for",
        lambda _context, *key: (
            {"id": names[key], "consumption_status": "conditional"} if key in names else None
        ),
    )
    body = _page(monkeypatch, context, presentation)["body"]
    return context, body, " ".join(body.split("Kapacita škol a počet dětí")[-1].split())


def _table_rows(section):
    """Cells of the first table by year."""
    table = section.split("<tbody>")[1].split("</tbody>")[0]
    texts = [re.sub(r"<[^>]+>", " ", row).split() for row in table.split("</tr>")]
    return {cells[0]: cells[1:] for cells in texts if cells}


def test_children_are_shown_for_every_year_and_scenario_and_not_as_a_need(monkeypatch):
    values = {
        ("preschool_3_5", scenario, year): 50.0 + shift - abs(year - 2030)
        for shift, scenario in enumerate(page_services.CHILD_SCENARIOS)
        for year in YEARS
    }
    context, body, section = _page_with_children(monkeypatch, values)
    assert "podmíněný výhled, ne o předpověď" in section
    assert "nedostatek ani přebytek míst" in section
    assert "mateřská škola 65." in section
    # The table has the turn between the first and the last year, and ends at the horizon.
    rows = _table_rows(section)
    assert list(rows) == [str(year) for year in range(2026, 2041)]
    assert rows["2030"] == ["50", "51", "52", "53"]
    claimed = [label for label, _ in context.claims if "3–5 let v roce" in label]
    assert len(claimed) == len(set(claimed)) == 4 * 15
    assert_claims_match_findings(context)
    assert_readable("sluzby.html", "Služby", body)
    # Basic school has capacity but no scenario values, so it has neither a chart nor a capacity.
    assert section.count("<figure") == 1 and "základní škola" not in section


def test_the_page_says_until_when_the_children_are_already_born(monkeypatch):
    groups = ("preschool_3_5", "school_6_14")
    values = {(group, "recent", year): 50.0 for group in groups for year in YEARS}
    _context, _body, section = _page_with_children(monkeypatch, values)
    # The youngest were born by the end of 2025, the last year before the scenarios.
    assert "U dětí ve věku 3–5 let to platí do roku 2028." in section
    assert "U dětí ve věku 6–14 let to platí do roku 2031." in section


def test_a_year_without_evidence_stays_in_the_table(monkeypatch):
    values = {("preschool_3_5", "recent", year): 50.0 for year in (2026, 2027, 2029)}
    values |= {("preschool_3_5", "zero", year): 40.0 for year in range(2026, 2028)}
    _context, _body, section = _page_with_children(monkeypatch, values)
    rows = _table_rows(section)
    assert rows["2027"] == ["50", "40"] and rows["2029"] == ["50", "—"]
    assert rows["2028"] == rows["2040"] == ["—", "—"]
    assert "2026–2040" in section


def test_missing_scenarios_are_named(monkeypatch):
    names = page_services.CHILD_SCENARIOS
    alone = {("preschool_3_5", "zero", year): 40.0 for year in YEARS}
    _context, _body, section = _page_with_children(monkeypatch, alone)
    assert f"jediného dostupného scénáře „{names['zero']}“" in section
    assert "různých scénářů" not in section
    missing = section.split("chybí scénáře: ")[1].split(". ")[0]
    assert missing == "; ".join(name for key, name in names.items() if key != "zero")
    several = {("preschool_3_5", key, year): 40.0 for key in names for year in YEARS}
    _context, _body, section = _page_with_children(monkeypatch, several)
    assert "různých scénářů" in section and "chybí scénáře" not in section


def test_a_scenario_looks_the_same_in_both_charts(monkeypatch):
    values = {
        (group, scenario, year): 40.0
        for group in ("preschool_3_5", "school_6_14")
        for scenario in page_services.CHILD_SCENARIOS
        for year in YEARS
        if (group, scenario) != ("school_6_14", "recent_fertility3")
    }
    _context, _body, section = _page_with_children(monkeypatch, values)
    legends = [
        dict(re.findall(r'class="line-series-(\d)"[^>]*></span>\s*([^<]+?)\s*<', chart))
        for chart in section.split("<figure")[1:]
    ]
    assert len(legends[0]) == 4
    assert legends[1] == {style: name for style, name in legends[0].items() if style != "2"}


def test_children_are_left_out_without_scenario_values(monkeypatch):
    _context, body, _section = _page_with_children(monkeypatch, {})
    assert "Kapacita škol a počet dětí" not in body


def test_service_map_layers_hide_health_provider_names():
    highlight, findings = fixture()
    context = FakeContext(highlight, findings)
    payload = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [17.07, 49.70]},
                "properties": {
                    "service_id": "pharmacy:1",
                    "service_type": "pharmacy",
                    "service_label": "Lékárna",
                    "name": "MUDr. Soukromá",
                },
            },
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [17.08, 49.71]},
                "properties": {
                    "service_id": "kindergarten:F1",
                    "service_type": "kindergarten",
                    "service_label": "Mateřská škola",
                    "name": "Škola F1",
                },
            },
        ],
    }
    skipped = []
    layers = publication_maps._service_map_layers(context, payload, skipped)
    by_id = {layer["id"]: layer for layer in layers}
    assert set(by_id) == {"service_pharmacy", "service_kindergarten"}
    assert "name" not in by_id["service_pharmacy"]["features"][0]["properties"]
    assert by_id["service_kindergarten"]["features"][0]["properties"]["name"] == "Škola F1"
    assert all(layer["ui_group"] == "services" for layer in layers)
    assert publication_maps._service_map_layers(context, None, skipped) == []
    assert skipped[-1]["reason"] == "web_layer_file_missing"


def test_totals_withheld_for_schools_with_places_outside_or_unlocated_records():
    highlight, _findings = fixture()
    for row in highlight["capacity"]:
        if row["facility_id"] == "F3":
            row["places_outside_municipality"] = "1"
    totals = sp.services_data(highlight)["capacity_totals"]
    assert totals["basic_school"]["value"] is None
    assert totals["kindergarten"]["value"] == 65
    highlight, _findings = fixture()
    highlight["source_coverage"] = [
        {"service_family": "school", "unlocated_records_naming_municipality": 1}
    ]
    totals = sp.services_data(highlight)["capacity_totals"]
    assert totals["kindergarten"]["value"] is None and totals["basic_school"]["value"] is None


def test_lower_bound_counts_are_disclosed(monkeypatch):
    highlight, findings = fixture()
    for row in highlight["counts"]:
        if row["service_type"] == "pharmacy":
            row["metric_status"]["registered_places"]["consumption_status"] = "limited"
    data = sp.services_data(highlight)
    assert data["counts_lower_bound"] == ["health"]
    body = _page(monkeypatch, FakeContext(highlight, findings))["body"]
    assert "Počty míst jsou proto nejméně uvedené hodnoty" in body


def test_service_map_layers_follow_the_page_gate():
    highlight, findings = fixture()
    for row in (*highlight["counts"], *highlight["accessibility"], *highlight["capacity"]):
        for entry in row["metric_status"].values():
            entry["usable"] = False
    context = FakeContext(highlight, findings)
    payload = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [17.08, 49.71]},
                "properties": {"service_type": "kindergarten", "name": "Škola F1"},
            }
        ],
    }
    skipped = []
    assert publication_maps._service_map_layers(context, payload, skipped) == []
    assert skipped[-1]["reason"] == "domain_values_not_consumable"
