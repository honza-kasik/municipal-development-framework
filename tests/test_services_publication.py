import math

from municipal_framework import publication_common, publication_exports, publication_maps
from municipal_framework import publication_composition as pc
from municipal_framework import services_publication as sp
from municipal_framework.publication_pages import overview_cards
from municipal_framework.publication_pages import services as page_services
from municipal_framework.publication_readability import (
    internal_identifier_problems,
    page_readability_problems,
)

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


def _page(monkeypatch, context):
    monkeypatch.setattr(publication_common, "_scope_box", lambda *_args: "")
    monkeypatch.setattr(
        page_services, "age_composition_data", lambda _context: {"status": "unavailable"}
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
    for label, kwargs in context.claims:
        values = [context.all_findings[item]["value"] for item in kwargs["evidence_ids"]]
        if kwargs.get("kind") == "services_aggregate":
            assert math.isclose(sum(values), kwargs["value"]), label
        else:
            assert values == [kwargs["value"]], label
    labels = [label for label, _kwargs in context.claims]
    assert "Bezdomí – vzdálenost: praktický lékař pro dospělé" not in labels
    assert "Obec – kapacita: mateřská škola" in labels
    reader = pc._dedupe_keyed_blocks(pc._dedupe_identical_paragraphs(pc._dedupe_table_hints(body)))
    page = f"<html><body><main><h1>Služby</h1>{reader}</main></body></html>"
    assert internal_identifier_problems("sluzby.html", page) == []
    assert page_readability_problems("sluzby.html", page) == []
    card = overview_cards.build_services_overview_card(context)
    assert card.count(f'href="sluzby.html#{sp.SECTION_ANCHOR}"') == 1


def test_page_unavailable_without_services_domain(monkeypatch):
    highlight, findings = fixture()
    context = FakeContext(highlight, findings, domains=("spatial",))
    result = _page(monkeypatch, context)
    assert "nejsou v této edici k dispozici" in result["body"]
    assert overview_cards.build_services_overview_card(context) == ""
    assert publication_exports.domain_export(context, sp) is None


def test_children_context_is_labelled_as_scenario_not_need(monkeypatch):
    highlight, findings = fixture()
    findings.append({"id": "demography:AGE-PRE-2026", "value": 50.0, "usable": True})
    findings.append({"id": "demography:AGE-PRE-2040", "value": 40.0, "usable": True})
    context = FakeContext(highlight, findings)
    presentation = {"status": "available", "years": [2026, 2040], "reference_scenario": "recent"}
    monkeypatch.setattr(publication_common, "_scope_box", lambda *_args: "")
    monkeypatch.setattr(page_services, "age_composition_data", lambda _context: presentation)
    values = {("preschool_3_5", 2026): 50.0, ("preschool_3_5", 2040): 40.0}
    monkeypatch.setattr(
        page_services, "_age_value_at", lambda _p, group, _s, year: values.get((group, year))
    )
    monkeypatch.setattr(
        page_services,
        "_age_finding_for",
        lambda _c, group, _s, year: (
            {"id": f"demography:AGE-PRE-{year}", "consumption_status": "conditional"}
            if (group, year) in values
            else None
        ),
    )
    body = page_services.build_services_page(context)["body"]
    assert "Kapacita škol a počet dětí" in body
    assert "podmíněný výhled, ne o předpověď" in body
    assert "nedostatek ani přebytek míst" in body
    row = body.split("Mateřská škola</span></th>")[1].split("</tr>")[0]
    assert "65" in row and "50" in row and "40" in row
    # Basic school has capacity but no scenario values: its row is omitted.
    assert "Základní škola</span></th>" not in body.split("Kapacita škol a počet dětí")[1]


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
