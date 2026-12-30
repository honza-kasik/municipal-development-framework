from types import SimpleNamespace

import pytest

from municipal_framework.publication_pages import rud as page_rud
from municipal_framework.publication_render import cz_share
from municipal_framework.publication_values import (
    band_limits,
    claim_cell,
    csv_export,
    finding_or_reference,
    gated_cell,
    number,
    sum_cells,
    usable_number,
    usable_rows,
    whole_number,
)


def row(value, **status):
    entry = {"evidence_id": "F1", "usable": True, "consumption_status": "validated", **status}
    return {"births": value, "metric_status": {"births": entry}}


@pytest.mark.parametrize("value", [None, "", True, False, "x", "1,5", float("nan"), "inf"])
def test_what_is_not_a_finite_number_is_unavailable(value):
    assert number(value) is None


def test_numbers_keep_zero_and_read_a_decimal_comma_only_on_request():
    assert number(0) == 0 and number("2.5") == 2.5
    assert number("1,5", decimal_comma=True) == 1.5
    assert number(None, decimal_comma=True) is None and number(True, decimal_comma=True) is None
    assert whole_number("2021.0") == 2021 and whole_number(None) is None


def test_a_gated_cell_needs_a_usable_value_and_its_finding():
    assert gated_cell(row(0), "births") == {"value": 0, "ids": ["F1"], "status": "validated"}
    unproven = row(5, evidence_id=None)
    for withheld in (row(5, usable=False), unproven, row(None), {"births": 5}, None):
        assert gated_cell(withheld, "births")["value"] is None
        assert gated_cell(withheld, "births")["ids"] == []


def test_a_sum_is_never_partial_and_keeps_the_weaker_status():
    first, second = gated_cell(row(2), "births"), gated_cell(row(3, evidence_id="F2"), "births")
    assert sum_cells([first, second]) == {"value": 5, "ids": ["F1", "F2"], "status": "validated"}
    bounded = gated_cell(row(3, consumption_status="bounded"), "births")
    assert sum_cells([first, bounded])["status"] == "limited"
    assert sum_cells([first, gated_cell(None, "births")])["value"] is None
    assert sum_cells([])["value"] is None


class Context:
    def __init__(self):
        self.claims = []

    def add_claim(self, *place, **claim):
        self.claims.append((place, claim))


def test_a_claim_of_a_sum_is_not_compared_with_its_single_findings():
    context = Context()
    single = gated_cell(row(2), "births")
    total = sum_cells([single, gated_cell(row(3, evidence_id="F2"), "births")])
    assert claim_cell(context, "p", "s", "one", single, "osob", aggregate_kind="total") == 2
    assert claim_cell(context, "p", "s", "sum", total, "osob", aggregate_kind="total") == 5
    assert claim_cell(context, "p", "s", "none", gated_cell(None, "births"), "osob") is None
    kinds = [(claim["kind"], claim["numeric_check"]) for _place, claim in context.claims]
    assert kinds == [("finding_value", True), ("total", False)]


def test_a_band_needs_both_limits():
    assert band_limits({"population_band": ["4500", 13500]}) == (4500, 13500)
    assert band_limits({"band": [0, 5]}, "band") == (0, 5)
    for selection in ({}, {"population_band": [1, None]}, {"population_band": [1]}):
        assert band_limits(selection) is None


def test_export_needs_available_data_and_rows():
    rows = [{"a": 1}]
    assert csv_export({"status": "available"}, ("a",), lambda data: rows) == (["a"], rows)
    assert csv_export({"status": "available"}, ("a",), lambda data: []) is None
    assert csv_export({"status": "unavailable"}, ("a",), lambda data: data["missing"]) is None


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (None, "—"), (0, "0 %"), (0.04, "méně než 0,1 %"), (0.05, "0,1 %"), (9.94, "9,9 %"),
        (9.95, "10 %"), (51.4, "51 %"), (99.5, "99,5 %"), (99.96, "více než 99,9 %"),
        (100, "100 %"),
    ],
)
def test_a_share_never_hides_that_something_is_left(value, text):
    assert cz_share(value).replace("\u00a0", " ") == text


def test_a_claim_names_its_file_when_no_finding_states_the_value():
    context = SimpleNamespace(all_findings={"a": {"value": 5.0}, "text": {"value": "x"}})
    found = finding_or_reference(context, ["a", "text"], 5, "file")
    assert (found["kind"], found["source_reference"], found["numeric_check"]) == (
        "finding_value", "", True,
    )
    for evidence_ids, value in ((["a"], 6), ([], 5)):
        other = finding_or_reference(context, evidence_ids, value, "file", kind="manifest")
        assert (other["kind"], other["source_reference"], other["numeric_check"]) == (
            "manifest", "file", False,
        )


def test_a_number_is_used_only_when_its_status_allows_it():
    values = {"known": "1,5", "rejected": 7, "unmarked": 0, "text": "x"}
    statuses = {"known": {"usable": True}, "rejected": {"usable": False}}
    assert usable_number(values, statuses, "known") == 1.5
    assert usable_number(values, statuses, "rejected") is None
    assert usable_number(values, statuses, "unmarked") == 0
    assert usable_number(values, None, "text") is None
    rows = [{"usable": False}, {"usable": True}, {}, "text"]
    assert usable_rows(rows) == [{"usable": True}, {}]
    assert usable_rows(None) == []


def test_tax_share_is_hidden_when_its_status_forbids_it():
    claims = []
    context = SimpleNamespace(add_claim=lambda _slug, _section, label, **_: claims.append(label))
    latest = {"recomputed_share_main_pct": 0.0655, "published_share_main_pct": 0.0656}
    highlights = {"metric_status": {"published_share_main_pct": {"usable": False}}}
    row = page_rud._latest_row(context, "rud", highlights, latest)
    assert row[2:4] == ["0,065500", "—"]
    assert claims == ["Přepočtený hlavní zákonný podíl"]
