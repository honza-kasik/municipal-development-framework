"""Municipal waste quantities, net contribution and peers (issue #74)."""

import csv
import hashlib
import json
import zipfile

import duckdb
import pytest

from municipal_framework import run_store, waste
from municipal_framework.status_rules import Value

FOCUS = "100001"
WHO = (FOCUS, "Testov", "focus")
COLUMNS = [column for _label, column, _codes in waste.QUANTITIES.values()]


def _panel(path, rows):
    fields = ["kod_obec", "rok", "population", "mira_oficialni", "dira", *COLUMNS]
    lines = [",".join(fields)]
    for code, year, changes in rows:
        row = {
            "kod_obec": code, "rok": year, "population": 1000, "mira_oficialni": 50, "dira": False,
            **dict.fromkeys(COLUMNS, 10), "prodT_komunalni": 400, "prodT_smesny": 200, **changes,
        }
        lines.append(",".join(str(row[field]) for field in fields))
    with zipfile.ZipFile(path, "w") as archive:
        # A fixed entry date: a rerun must find the same source file at any time.
        archive.writestr(zipfile.ZipInfo("panel.csv"), "\n".join(lines) + "\n")
    return path


def _corrections(path, rows):
    lines = ["kod_obec,obec,rok,druh,kat,slozka,vykazano_t,pouzito_t"]
    lines += [",".join(map(str, (code, "x", *rest))) for code, *rest in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _by_metric(rows):
    return {row["metric"]: row for row in rows}


def test_reported_quantity_is_the_adjusted_one_plus_the_listed_difference(tmp_path):
    panel = waste.load_panel(_panel(tmp_path / "p.zip", [(FOCUS, 2024, {"prodT_objemny": 15})]))
    changes = waste.load_corrections(
        _corrections(
            tmp_path / "k.csv",
            [
                (FOCUS, 2024, "nezapocteno_mzp", "200307", "objemny", 80, 15),
                (FOCUS, 2024, "nepravdepodobna_hodnota", "200139", "plast", 30, 10),
            ],
        )
    )
    key = (FOCUS, 2024)
    rows = _by_metric(waste.quantity_rows(WHO, panel[key], changes[key], 2024))
    assert (rows["bulky_waste"]["reported_t"], rows["bulky_waste"]["adjusted_t"]) == (80, 15)
    assert rows["bulky_waste"]["adjustment"] == "removed"
    assert rows["plastic"]["adjustment"] == "estimated"
    assert rows["separated_materials"]["reported_t"] == 30
    total = rows["municipal_waste"]
    assert (total["reported_t"], total["adjusted_t"]) == (485, 400)
    assert total["adjusted_kg_per_resident"] == 400 and total["adjustment"] == "estimated;removed"
    assert total["status"] == Value.VALIDATED_WITH_LIMITATIONS
    assert rows["mixed_waste"]["status"] == Value.VALIDATED


def test_missing_rejected_and_zero_reports_are_unavailable_not_zero(tmp_path):
    empty = dict.fromkeys(COLUMNS, "")
    panel = waste.load_panel(
        _panel(
            tmp_path / "p.zip",
            [
                (FOCUS, 2022, {"dira": True, **empty}),
                (FOCUS, 2023, {"prodT_komunalni": 0, "prodT_smesny": 0, "sepT_textil": 0}),
            ],
        )
    )
    absent = _by_metric(waste.quantity_rows(WHO, None, [], 2021))["municipal_waste"]
    rejected = _by_metric(waste.quantity_rows(WHO, panel[FOCUS, 2022], [], 2022))
    zero = _by_metric(waste.quantity_rows(WHO, panel[FOCUS, 2023], [], 2023))
    assert absent["reason"] == "municipality_not_in_source"
    assert rejected["municipal_waste"]["reason"] == "report_incomplete_according_to_publisher"
    assert zero["mixed_waste"]["reason"] == "zero_report_is_not_plausible"
    for row in (absent, rejected["municipal_waste"], zero["municipal_waste"]):
        assert row["adjusted_kg_per_resident"] is None and row["reported_t"] is None
        assert row["status"] == Value.UNAVAILABLE
    # A single component can really be zero.
    assert zero["textile"]["adjusted_kg_per_resident"] == 0
    # The source gives a rate even for a zero report; it must not be used.
    assert panel[FOCUS, 2022]["sorting_rate"] is None
    assert panel[FOCUS, 2023]["sorting_rate"] is None


def test_unknown_correction_changed_schema_and_duplicates_are_rejected(tmp_path):
    with pytest.raises(ValueError, match="Unknown waste correction"):
        waste.load_corrections(
            _corrections(tmp_path / "k.csv", [(FOCUS, 2024, "nova", "200301", "x", 1, 1)])
        )
    (tmp_path / "bad.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Unexpected schema"):
        waste.load_corrections(tmp_path / "bad.csv")
    with pytest.raises(ValueError, match="Duplicate waste panel"):
        waste.load_panel(_panel(tmp_path / "p.zip", [(FOCUS, 2024, {}), (FOCUS, 2024, {})]))
    with pytest.raises(ValueError, match="Invalid waste value"):
        waste.load_panel(_panel(tmp_path / "n.zip", [(FOCUS, 2024, {"prodT_smesny": -1})]))


def _accounts(lines):
    with duckdb.connect() as db:
        db.execute(
            "CREATE TABLE FINM201 (municipality_code VARCHAR, part VARCHAR, item_type VARCHAR, "
            "paragraph VARCHAR, item VARCHAR, actual DECIMAL(20,2))"
        )
        db.executemany("INSERT INTO FINM201 VALUES (?, ?, '1', ?, ?, ?)", lines)
        return waste.waste_accounts(db)[0]


@pytest.mark.parametrize("fee_item", ["1337", "1340", "1345"])
def test_net_contribution_counts_every_fee_item_and_leaves_investment_out(fee_item):
    account = _accounts(
        [
            (FOCUS, "000200", "3722", "5169", 1000),
            (FOCUS, "000200", "3725", "5139", 200),
            (FOCUS, "000200", "3722", "6121", 5000),
            (FOCUS, "000200", "3745", "5169", 777),
            (FOCUS, "000100", "0000", fee_item, 500),
            (FOCUS, "000100", "3725", "2324", 300),
            (FOCUS, "000100", "3722", "3113", 40),
            (FOCUS, "000100", "0000", "1111", 9999),
        ]
    )[FOCUS]
    assert account["current_expenditure"] == 1200 and account["fees"] == 500
    assert account["other_revenue"] == 300 and account["net_contribution"] == 400
    assert account["capital_expenditure"] == 5000
    row = waste.finance_row(WHO, 2024, 100, account, None)
    assert row["net_contribution_czk_per_resident"] == 4
    assert row["purchased_services_czk"] == 1000
    assert row["purchased_services_share_pct"] == pytest.approx(100 * 1000 / 1200)
    assert row["status"] == Value.VALIDATED


def test_costs_in_a_service_organisation_are_flagged_and_missing_costs_are_not_zero():
    hidden = _accounts(
        [(FOCUS, "000200", "3722", "5169", 100), (FOCUS, "000200", "3639", "5331", 900)]
    )[FOCUS]
    row = waste.finance_row(WHO, 2024, 100, hidden, None)
    assert waste.COSTS_INCOMPLETE in row["limitations"]
    assert row["status"] == Value.VALIDATED_WITH_LIMITATIONS and row["net_contribution_czk"] == 100
    only_fee = _accounts([(FOCUS, "000100", "0000", "1345", 500)])[FOCUS]
    row = waste.finance_row(WHO, 2024, 100, only_fee, None)
    assert row["net_contribution_czk"] is None and row["current_expenditure_czk"] is None
    assert row["fees_czk_per_resident"] == 5 and row["status"] == Value.VALIDATED_WITH_LIMITATIONS
    row = waste.finance_row(WHO, 2024, 100, None, None)
    assert row["fees_czk"] is None and row["status"] == Value.UNAVAILABLE


def test_costs_below_revenue_are_unavailable_only_with_a_service_organisation():
    lines = [
        (FOCUS, "000200", "3722", "5169", 300),
        (FOCUS, "000100", "0000", "1345", 500),
    ]
    surplus = waste.finance_row(WHO, 2024, 100, _accounts(lines)[FOCUS], None)
    assert surplus["net_contribution_czk"] == -200
    assert surplus["limitations"] == waste.REVENUE_HIGHER
    hidden = _accounts([*lines, (FOCUS, "000200", "3745", "5331", 900)])[FOCUS]
    row = waste.finance_row(WHO, 2024, 100, hidden, None)
    assert waste.COSTS_NOT_VISIBLE in row["limitations"]
    assert row["net_contribution_czk"] is None and row["current_expenditure_czk"] is None
    assert row["fees_czk"] == 500 and row["status"] == Value.VALIDATED_WITH_LIMITATIONS
    assert row["purchased_services_czk"] is None and row["purchased_services_share_pct"] is None


def test_costs_far_below_revenue_are_never_shown():
    lines = [(FOCUS, "000200", "3722", "5169", 249), (FOCUS, "000100", "0000", "1345", 500)]
    row = waste.finance_row(WHO, 2024, 100, _accounts(lines)[FOCUS], None)
    assert row["limitations"] == waste.COSTS_NOT_VISIBLE and row["net_contribution_czk"] is None


def test_zero_fee_is_kept_and_explained():
    lines = [(FOCUS, "000200", "3722", "5169", 900), (FOCUS, "000100", "3722", "2111", 500)]
    row = waste.finance_row(WHO, 2024, 100, _accounts(lines)[FOCUS], None)
    assert row["fees_czk"] == 0 and row["net_contribution_czk"] == 400
    assert row["limitations"] == waste.NO_FEE


def test_blank_amount_makes_the_measure_unavailable_not_zero():
    account = _accounts(
        [(FOCUS, "000200", "3722", "5169", 1000), (FOCUS, "000100", "0000", "1345", None)]
    )[FOCUS]
    row = waste.finance_row(WHO, 2024, 100, account, None)
    assert row["fees_czk"] is None and row["net_contribution_czk"] is None
    assert row["current_expenditure_czk"] == 1000 and row["other_revenue_czk"] == 0
    assert "budget_amount_missing" in row["limitations"]
    assert row["status"] == Value.VALIDATED_WITH_LIMITATIONS


def _load_accounts(monkeypatch, registry, lines):
    def load(db, path, family, year):
        db.execute(
            "CREATE OR REPLACE TEMP TABLE FINM201 (municipality_code VARCHAR, part VARCHAR, "
            "item_type VARCHAR, paragraph VARCHAR, item VARCHAR, actual DECIMAL(20,2))"
        )
        db.executemany("INSERT INTO FINM201 VALUES (?, '000200', '3', '3722', '5169', ?)", lines)

    monkeypatch.setattr(waste.finance_ingest, "accounting_map", registry)
    monkeypatch.setattr(waste.finance_ingest, "load_archive", load)
    paths = {"monitor_ucjed": "x", "monitor_finm_2022": "y"}
    return waste.load_accounts(paths, [FOCUS, "200001"], [2022])


def _entities(path, codes, years):
    return {(y, c): ("0" * 10, "0" * 8) for y in years for c in codes}, "x"


def test_duplicate_lines_of_one_municipality_do_not_remove_the_others(monkeypatch):
    accounts, failures = _load_accounts(
        monkeypatch, _entities, [(FOCUS, 5), ("200001", 1), ("200001", 2)]
    )
    assert set(accounts) == {(FOCUS, 2022)}
    assert failures == {("200001", 2022): "duplicate_budget_lines"}


def test_invalid_register_record_is_isolated_and_a_broken_register_keeps_the_run(monkeypatch):
    def ambiguous(path, codes, years):
        if "200001" in codes:
            raise ValueError("Ambiguous MONITOR municipality match for (2022, '200001')")
        return _entities(path, codes, years)

    accounts, failures = _load_accounts(monkeypatch, ambiguous, [(FOCUS, 5)])
    assert set(accounts) == {(FOCUS, 2022)}
    assert failures == {("200001", 2022): "accounting_record_rejected"}

    def broken(path, codes, years):
        raise waste.ElementTree.ParseError("not well-formed")

    accounts, failures = _load_accounts(monkeypatch, broken, [])
    assert accounts == {} and failures == {2022: "accounting_registry_rejected"}


def _run(
    tmp_path, monkeypatch, *, fail_year=None, focus=None, area=10.0, hidden="200001", step=1.0,
    money=None,
):
    peers = ["200001", "200002", "200003"]
    codes = [FOCUS, *peers]
    rows = [(c, y, (focus or {}) if c == FOCUS else {}) for c in codes for y in (2021, 2022)]
    files = {
        "waste_panel": _panel(tmp_path / "panel.zip", rows),
        "waste_corrections": _corrections(
            tmp_path / "k.csv", [(FOCUS, 2022, "povodnovy_odpad", "200399", "jine", 60, 10)]
        ),
    }

    def acquire(specs, cache, **_mode):
        paths, records = {}, {}
        for name, spec in specs.items():
            path = files.get(name)
            if path is None:
                path = tmp_path / f"{name}.txt"
                path.write_text(name, encoding="utf-8")
            paths[name] = path
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            records[name] = {"sha256": digest, "url": spec["url"]}
        return paths, records, {}

    record = {"sha256": "0" * 64, "url": "https://example.org"}
    years = (2021, 2022)
    accounts = {
        (c, y): {
            "current_expenditure": 1000.0, "fees": 400.0, "other_revenue": 100.0,
            "net_contribution": 500.0, "capital_expenditure": 0.0,
            "service_organisation_contribution": 5.0 if c == hidden else 0.0,
            "purchased_services": 900.0, **((money or {}) if c == FOCUS else {}),
        }
        for c in codes for y in years if y != fail_year
    }
    monkeypatch.setattr(waste, "acquire", acquire)
    monkeypatch.setattr(
        waste, "_acquire_dated",
        lambda *a, **k: ("ruian", waste.peers.ruian_state_spec("20261130"), record, "x", {}),
    )
    monkeypatch.setattr(
        waste.normalize, "territory_years",
        lambda *a: {(c, y): (f"Obec {c}", "Okres", "ORP") for c in codes for y in years},
    )
    monkeypatch.setattr(waste, "identify", lambda *a: {"code": FOCUS, "name": "Testov"})
    monkeypatch.setattr(
        waste.peers, "load_definition_points",
        lambda path: ({c: (-550_000.0 - i * step, -1_100_000.0) for i, c in enumerate(codes)}, {}),
    )
    values = {(c, y): {"population": 1000, "area": 10.0} for c in codes for y in years}
    values[FOCUS, 2022]["area"] = area
    monkeypatch.setattr(waste.peers, "load_mos", lambda *a: (values, [], []))
    failures = {fail_year: "budget_source_unavailable"} if fail_year else {}
    monkeypatch.setattr(waste, "load_accounts", lambda *a: (accounts, failures))
    out = tmp_path / "run"
    result, reused = waste.run("Testov", out=out, min_peers=3, distribution_threshold=3)
    folder = out / result["result_directory"]
    with (folder / "waste_comparison.csv").open(encoding="utf-8") as stream:
        table = {(r["metric"], int(r["year"])): r for r in csv.DictReader(stream)}
    return result, reused, folder, table


def test_run_compares_with_peers_and_is_reused_only_when_untouched(tmp_path, monkeypatch):
    result, reused, folder, table = _run(tmp_path, monkeypatch)
    assert not reused and result["state"] == "complete_with_limitations"
    row = table["net_contribution_czk", 2022]
    assert (row["focus_value"], row["peer_median"]) == ("0.5", "0.5")
    assert row["peers_with_possibly_incomplete_costs"] == "1"
    assert table["municipal_waste_kg", 2022]["peers_with_possibly_incomplete_costs"] == "0"
    evidence = json.loads((folder / "evidence.json").read_text())["findings"]
    sources = json.loads((folder / "sources.json").read_text())["verified_objects"]
    assert evidence and all(set(f["source_ids"]) <= set(sources) for f in evidence)
    assert {p.name for p in folder.iterdir()} == {
        *waste.ANALYTICAL_OUTPUT_FILES, run_store.EXECUTION_METADATA_FILE,
    }
    assert "hlášeno 60,0 t, započteno 10,0 t" in (folder / "report.md").read_text()
    assert _run(tmp_path, monkeypatch)[1] is True
    (folder / "waste_finance.csv").write_text("x", encoding="utf-8")
    assert _run(tmp_path, monkeypatch)[1] is False


def test_missing_budget_year_and_missing_report_keep_the_rest(tmp_path, monkeypatch):
    empty = {"dira": True, **dict.fromkeys(COLUMNS, "")}
    _result, _reused, folder, table = _run(
        tmp_path, monkeypatch, fail_year=2021, focus=empty
    )
    assert table["net_contribution_czk", 2021]["status"] == Value.UNAVAILABLE
    assert table["net_contribution_czk", 2022]["focus_value"] == "0.5"
    mixed = table["mixed_waste_kg", 2022]
    assert mixed["focus_value"] == "" and mixed["peer_median"] == "200.0"
    checks = json.loads((folder / "validation.json").read_text())["issues"]
    assert {"budget_year", "municipal_waste"} <= {item["check"] for item in checks}


def test_territorial_change_of_the_municipality_is_reported(tmp_path, monkeypatch):
    _result, _reused, folder, table = _run(tmp_path, monkeypatch, area=8.0)
    assert {row["status"] for row in table.values()} == {Value.VALIDATED_WITH_LIMITATIONS}
    issues = json.loads((folder / "validation.json").read_text())["issues"]
    assert [i["detail"] for i in issues if i["check"] == "focus_territory"] == [
        "territorial_change_in_window (2022)"
    ]
    assert "Území obce se v období změnilo" in (folder / "report.md").read_text()


def test_report_warns_about_costs_that_may_be_hidden(tmp_path, monkeypatch):
    for name in ("own", "peer"):
        (tmp_path / name).mkdir()
    folder = _run(tmp_path / "own", monkeypatch, hidden=FOCUS)[2]
    assert "Doplatek obce může být vyšší (2021, 2022)" in (folder / "report.md").read_text()
    folder = _run(tmp_path / "peer", monkeypatch)[2]
    report = (folder / "report.md").read_text()
    assert "Doplatek obce může být vyšší" not in report
    assert "může být doplatek vyšší (2022): 1." in report


def test_peers_are_searched_across_the_country(tmp_path, monkeypatch):
    folder = _run(tmp_path, monkeypatch, step=100_000.0)[2]
    selection = json.loads((folder / "validation.json").read_text())["peer_selection"]
    assert selection["peer_count"] == 3 and selection["effective_radius_km"] == 300
    assert "do 300 km: 3" in (folder / "report.md").read_text()


def test_report_explains_a_surplus_and_a_missing_fee(tmp_path, monkeypatch):
    money = {"fees": 0.0, "other_revenue": 1200.0, "net_contribution": -200.0}
    report = (_run(tmp_path, monkeypatch, money=money)[2] / "report.md").read_text()
    assert "Příjmy z odpadů byly vyšší než výdaje (2021, 2022)" in report
    assert "Rozpočet neuvádí žádný poplatek za odpady (2021, 2022)" in report


def test_years_outside_the_source_are_refused(tmp_path, monkeypatch):
    _run(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="Waste data cover 2021-2022"):
        waste.run("Testov", first=2019, out=tmp_path / "other")
