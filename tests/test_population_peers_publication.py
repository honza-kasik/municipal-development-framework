from municipal_framework import population_peers_publication as pp
from municipal_framework import publication_composition as pc
from municipal_framework.publication_pages import population_peers as page_population_peers
from municipal_framework.publication_readability import (
    internal_identifier_problems,
    page_readability_problems,
)

CODE = "500001"
PEERS = (("111111", "Alfa", 12.5), ("222222", "Beta", 30.0))


def _gated_row(row, values, findings, *, rejected=()):
    row = dict(row)
    status = {}
    for field, value in values.items():
        evidence_id = f"population-peers:{row.get('metric')}:{row.get('year')}:{field}"
        usable = field not in rejected and value is not None
        if value is not None:
            findings.append(
                {"id": evidence_id, "domain": "population-peers", "value": value, "usable": True}
            )
        row[field] = value if usable else None
        status[field] = {
            "evidence_id": evidence_id if value is not None else None,
            "usable": usable,
            "consumption_status": "limited" if usable else "rejected",
        }
    row["metric_status"] = status
    return row


def fixture(*, statistics="distribution", rejected=(), count_usable=True):
    findings = []
    comparison = []
    series = []
    for year, focus, median in ((2000, 100.0, 100.0), (2001, 101.0, 98.5)):
        comparison.append(
            _gated_row(
                {
                    "metric": "population_index",
                    "year": str(year),
                    "peer_members": "2",
                    "statistics": statistics,
                },
                {
                    "focus_value": focus,
                    "peer_p25": median - 1,
                    "peer_median": median,
                    "peer_p75": median + 1,
                },
                findings,
                rejected=rejected,
            )
        )
        for index, (code, name, _distance) in enumerate(PEERS):
            row = _gated_row(
                {
                    "municipality_code": code,
                    "municipality_name": name,
                    "role": "peer",
                    "metric": f"population_index-{code}",
                    "year": str(year),
                },
                {"value": median - 1 + 2 * index},
                findings,
            )
            row["metric"] = "population_index"
            series.append(row)
    count_id = "population-peers:POPULATION-PEERS-SELECTION"
    findings.append({"id": count_id, "domain": "population-peers", "value": 2, "usable": True})
    highlight = {
        "window": {"first": 2000, "last": 2001},
        "selection": {
            "peer_count": 2.0 if count_usable else None,
            "metric_status": {
                "peer_count": {
                    "evidence_id": count_id,
                    "usable": count_usable,
                    "consumption_status": "limited",
                }
            },
            "population_band": [4000, 12000],
            "effective_radius_km": 40.0,
            "baseline_year": 2000,
        },
        "members": [
            {
                "municipality_code": code,
                "municipality_name": name,
                "district": "Olomouc",
                "distance_km": distance,
                "baseline_population": 9000,
            }
            for code, name, distance in PEERS
        ],
        "exclusion_counts": {"territorial_change_in_window": 3, "area_unavailable_in_window": 2},
        "focus_territorial_change_year": 2001,
        "comparison": comparison,
        "peer_series": series,
    }
    return highlight, findings


class FakeContext:
    town = "Testov"
    code = CODE
    effective_horizon = 2040

    def __init__(self, highlight, findings, *, domains=("demography", "population-peers")):
        self.domains = list(domains)
        self.highlights = {"population-peers": highlight}
        self.all_findings = {item["id"]: item for item in findings}
        self.claims = []
        self.page_datasets = {}

    def add_claim(self, page, section, label, **kwargs):
        self.claims.append((label, kwargs))


def test_distribution_rows_keep_quartiles_and_reject_unusable_values():
    highlight, _findings = fixture(rejected=("peer_p75",))
    data = pp.peers_data(highlight)
    assert data["status"] == "available"
    assert data["named_peers"] is False
    (metric,) = data["metrics"]
    last = metric["rows"][-1]
    assert last["cells"]["peer_median"]["value"] == 98.5
    assert last["cells"]["peer_p75"]["value"] is None
    assert last["peer_values"] == {}
    assert [member["name"] for member in data["members"]] == ["Alfa", "Beta"]


def test_named_peers_replace_quartiles_below_the_threshold():
    highlight, _findings = fixture(statistics="named_peers_only")
    data = pp.peers_data(highlight)
    assert data["named_peers"] is True
    row = data["metrics"][0]["rows"][-1]
    assert row["cells"]["peer_median"]["value"] is None
    assert row["peer_values"]["111111"]["value"] == 97.5
    assert row["peer_values"]["222222"]["value"] == 99.5
    kinds = [item["record_type"] for item in pp.csv_rows(data, CODE, "Testov")]
    assert kinds.count("peer_member") == 2 and kinds.count("peer_value") == 4


def test_unavailable_without_usable_peer_count():
    highlight, _findings = fixture(count_usable=False)
    assert pp.peers_data(highlight)["status"] == "unavailable"
    assert pp.peers_data({})["status"] == "unavailable"


def test_section_claims_text_and_readability():
    highlight, findings = fixture()
    context = FakeContext(highlight, findings)
    body = page_population_peers.build_population_peers_section(context, "obyvatelstvo")
    assert f'id="{pp.SECTION_ANCHOR}"' in body
    assert "s <strong>2</strong> obcemi" in body
    assert "<strong>101,0 %</strong>" in body and "<strong>98,5 %</strong>" in body
    assert "Území obce se v roce 2001 změnilo" in body
    assert "Alfa" in body and "vyřazené kvůli změně území v období: 3" in body
    assert "nešlo ověřit: 2" in body
    dataset = context.page_datasets["obyvatelstvo"][pp.DATASET]
    bands = dataset["indicators"]["population_index"]["variants"]["abs"]["bands"]
    assert bands[pp.GROUP]["median"] == [100.0, 98.5]
    assert list(dataset["entities"]) == [CODE]
    for label, kwargs in context.claims:
        if kwargs.get("value") is None:
            continue
        values = [context.all_findings[item]["value"] for item in kwargs["evidence_ids"]]
        assert values == [kwargs["value"]], label
    reader = pc._dedupe_keyed_blocks(pc._dedupe_identical_paragraphs(pc._dedupe_table_hints(body)))
    page = f"<html><body><main><h1>Obyvatelstvo</h1>{reader}</main></body></html>"
    assert internal_identifier_problems("obyvatelstvo.html", page) == []
    assert page_readability_problems("obyvatelstvo.html", page) == []


def test_section_shows_named_peer_lines_without_a_distribution():
    highlight, findings = fixture(statistics="named_peers_only")
    context = FakeContext(highlight, findings)
    body = page_population_peers.build_population_peers_section(context, "obyvatelstvo")
    dataset = context.page_datasets["obyvatelstvo"][pp.DATASET]
    assert dataset["groups"] == {}
    assert dataset["featured"] == [CODE, "111111", "222222"]
    assert "Pásmo v grafu" not in body


def test_section_absent_without_the_domain():
    highlight, findings = fixture()
    context = FakeContext(highlight, findings, domains=("demography",))
    assert page_population_peers.build_population_peers_section(context, "obyvatelstvo") == ""
