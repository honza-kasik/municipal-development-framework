import csv
import hashlib
import json
import platform
import zipfile
from datetime import date
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest

from municipal_framework import finance, finance_peers
from municipal_framework.cli import main as cli_main
from municipal_framework.cz import finance_ingest, finance_sources
from municipal_framework.cz.finance_ingest import (
    accounting_map,
    accounting_records,
    functional_mapping,
)
from municipal_framework.finance import load_classification
from municipal_framework.finance_metrics import (
    DEBT_ACCOUNTS,
    add_five_year_indicators,
    annual_record,
    cpi_factors,
    fiscal_metrics,
    functional_expenditure,
    functional_reconciliation,
    selected_flows,
)
from municipal_framework.profile import sha256

CODE = "111111"
ICO = "12345678"
ENTITY = "1000000001"
YEARS = tuple(range(2020, 2025))
POPULATIONS = {2020: 1000, 2021: 1010, 2022: 1020, 2023: 1030, 2024: 1040}


def xml_rows(root, rows):
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', f"<{root}>"]
    for row in rows:
        lines.append("<row>")
        lines.extend(f"<{key}>{value}</{key}>" for key, value in row.items())
        lines.append("</row>")
    lines.append(f"</{root}>")
    return "\n".join(lines) + "\n"


def csv_text(header, rows):
    return "\n".join([";".join(header), *(";".join(map(str, row)) for row in rows)]) + "\n"


def write_zip(path, members):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in members.items():
            archive.writestr(name, content)
    return path


def rewrite_member(source, target, member_prefix, transform):
    with zipfile.ZipFile(source) as archive, zipfile.ZipFile(
        target, "w", zipfile.ZIP_DEFLATED
    ) as out:
        for name in archive.namelist():
            content = archive.read(name)
            if name.startswith(member_prefix):
                content = transform(content)
            out.writestr(name, content)
    return target


def build_year_sources(
    root, year, *, summary_overrides=None, empty_statement=False, extra_finm201=None
):
    period = f"{year}012"
    finm201_rows = [
        ["051", "000100", period, ENTITY, ICO, "2", "0000", "1111",
         "100.00", "100.00", "100.00", ""],
        ["051", "000200", period, ENTITY, ICO, "3", "6111", "5141",
         "20.00", "20.00", "20.00", ""],
        ["051", "000200", period, ENTITY, ICO, "3", "3111", "6121",
         "30.00", "30.00", "30.00", ""],
    ]
    finm201_rows.extend(extra_finm201 or [])
    finm201 = csv_text(
        [
            "ZC_VYKAZ:ZC_VYKAZ", "ZC_VTAB:ZC_VTAB", "0FISCPER:0FISCPER",
            "ZC_UCJED:ZC_UCJED", "ZC_ICO:ZC_ICO", "0CI_TYPE:0CI_TYPE",
            "0FUNC_AREA:0FUNC_AREA", "ZCMMT_ITM:ZCMMT_ITM", "ZU_ROZSCH:ZU_ROZSCH",
            "ZU_ROZPZM:ZU_ROZPZM", "ZU_ROZKZ:ZU_ROZKZ", "ZC_FCOPY:ZC_FCOPY",
        ],
        finm201_rows,
    )
    financing_rows = [
        ["051", "000300", period, ENTITY, ICO, "8000", "-50.00", "-50.00", "-50.00", ""],
    ]
    for item in ("8112", "8114", "8122", "8124", "8212", "8214", "8222", "8224"):
        amount = "-10.00" if item == "8112" else "0.00"
        financing_rows.append(
            ["051", "000300", period, ENTITY, ICO, item, amount, amount, amount, ""]
        )
    finm202 = csv_text(
        [
            "ZC_VYKAZ:ZC_VYKAZ", "ZC_VTAB:ZC_VTAB", "0FISCPER:0FISCPER",
            "ZC_UCJED:ZC_UCJED", "ZC_ICO:ZC_ICO", "ZC_POLVYK:ZC_POLVYK",
            "ZU_ROZSCH:ZU_ROZSCH", "ZU_ROZPZM:ZU_ROZPZM", "ZU_ROZKZ:ZU_ROZKZ",
            "ZC_FCOPY:ZC_FCOPY",
        ],
        financing_rows,
    )
    summary = {
        "4010": "100.00", "4020": "0.00", "4030": "0.00", "4040": "0.00",
        "4050": "100.00", "4060": "0.00", "4200": "100.00", "4210": "20.00",
        "4220": "30.00", "4240": "50.00", "4250": "0.00", "4430": "50.00",
        "4440": "50.00", "4450": "-50.00", "4460": "0.00", "4470": "-50.00",
    }
    for key, value in (summary_overrides or {}).items():
        if value is None:
            summary.pop(key, None)
        else:
            summary[key] = value
    finm203_rows = [] if empty_statement else [
        ["051", "000400", period, ENTITY, ICO, item, value, value, value, ""]
        for item, value in summary.items()
    ]
    finm203 = csv_text(
        [
            "ZC_VYKAZ:ZC_VYKAZ", "ZC_VTAB:ZC_VTAB", "0FISCPER:0FISCPER",
            "ZC_UCJED:ZC_UCJED", "ZC_ICO:ZC_ICO", "ZC_POLVYK:ZC_POLVYK",
            "ZU_ROZSCH:ZU_ROZSCH", "ZU_ROZPZM:ZU_ROZPZM", "ZU_ROZKZ:ZU_ROZKZ",
            "ZC_FCOPY:ZC_FCOPY",
        ],
        finm203_rows,
    )
    finm204 = csv_text(
        ["ZC_VYKAZ:ZC_VYKAZ", "ZC_VTAB:ZC_VTAB", "0FISCPER:0FISCPER",
         "ZC_UCJED:ZC_UCJED", "ZC_ICO:ZC_ICO", "ZC_BUCE:ZC_BUCE", "ZU_AKTZ:ZU_AKTZ"],
        [
            ["051", "000600", period, ENTITY, ICO, "6030", "40.00"],
            ["051", "000600", period, ENTITY, ICO, "6020", "40.00"],
        ],
    )
    event_header = [
        "ZC_VYKAZ:ZC_VYKAZ", "ZC_VTAB:ZC_VTAB", "0FISCPER:0FISCPER",
        "ZC_UCJED:ZC_UCJED", "ZC_ICO:ZC_ICO", "ZC_MIMUD:ZC_MIMUD",
        "0FUNC_AREA:0FUNC_AREA", "ZCMMT_ITM:ZCMMT_ITM", "ZC_NASTRJ:ZC_NASTRJ",
        "ZC_ZDROJ:ZC_ZDROJ", "ZU_ROZKZM:ZU_ROZKZM",
    ]
    finm210 = csv_text(
        event_header,
        [["051", "001010", period, ENTITY, ICO, "01", "6111", "1111", "0000", "", "100.00"]],
    )
    finm211 = csv_text(
        event_header,
        [["051", "001010", period, ENTITY, ICO, "01", "6111", "5141", "0000", "", "20.00"]],
    )
    rozv_rows = [
        ["001", "000100", period, ENTITY, ICO, "AKTIVA", "0", "1000.00"],
        ["001", "000100", period, ENTITY, ICO, "PASIVA", "0", "1000.00"],
    ]
    for index, account in enumerate(DEBT_ACCOUNTS):
        closing = "250.00" if account == "281" else "0.00"
        rozv_rows.append(
            ["001", "000100", period, ENTITY, ICO, f"D.II.{index + 1}.", account, closing]
        )
    for index, (account, closing) in enumerate(
        (
            ("231", "20.00"), ("068", "0.00"), ("236", "0.00"),
            ("241", "0.00"), ("244", "0.00"), ("261", "0.00"),
        ),
        start=1,
    ):
        rozv_rows.append(
            ["001", "000100", period, ENTITY, ICO, f"B.IV.{index}.", account, closing]
        )
    rozv = csv_text(
        ["ZC_VYKAZ:ZC_VYKAZ", "ZC_VTAB:ZC_VTAB", "0FISCPER:0FISCPER",
         "ZC_UCJED:ZC_UCJED", "ZC_ICO:ZC_ICO", "ZC_POLVYK:ZC_POLVYK",
         "ZSYN_UCET:ZC_SYNUC", "ZU_AONET:ZU_AONET"],
        rozv_rows,
    )
    folder = root / "sources"
    folder.mkdir(parents=True, exist_ok=True)
    finm_path = write_zip(
        folder / f"finm-{year}.zip",
        {
            f"FINM201_{period}.csv": finm201,
            f"FINM202_{period}.csv": finm202,
            f"FINM203_{period}.csv": finm203,
            f"FINM204_{period}.csv": finm204,
            f"FINM210_{period}.csv": finm210,
            f"FINM211_{period}.csv": finm211,
        },
    )
    rozv_path = write_zip(folder / f"rozv-{year}.zip", {f"ROZV_{period}.csv": rozv})
    return finm_path, rozv_path


@pytest.fixture
def sources(tmp_path):
    root = tmp_path / "fixture"
    root.mkdir()
    territories = root / "territories.csv"
    territories.write_text(
        "koduzemi,obec,platiod,platido,okres,soorp\n"
        f"{CODE},Testov,2000,9999,Okres Test,ORP Test\n",
        encoding="utf-8",
    )
    ucjed = root / "ucjed.xml"
    ucjed.write_text(
        xml_rows(
            "ciselnik_UCJED_export_20260101",
            [
                {
                    "druhuj_id": "4", "zuj_id": CODE, "ico": ICO,
                    "csuis_ucjed_id": ENTITY, "start_date": "2010-01-01",
                    "end_date": "9999-12-31", "pocob": "1234", "nazev": "Město Testov",
                },
                {
                    "druhuj_id": "7", "zuj_id": "", "ico": "87654321",
                    "csuis_ucjed_id": "1000000002", "start_date": "2010-01-01",
                    "end_date": "9999-12-31", "pocob": "0", "nazev": "Škola Testov",
                },
            ],
        ),
        encoding="utf-8",
    )
    paragraf = root / "paragraf.xml"
    paragraf.write_text(
        xml_rows(
            "ciselnik_PARAGRAF_export_20260101",
            [
                {"paragraf": "0000", "start_date": "2010-01-01",
                 "end_date": "9999-12-31", "nazev": "Pro příjmy"},
                {"paragraf": "3111", "start_date": "2010-01-01",
                 "end_date": "2021-12-31", "nazev": "Předškolní zařízení"},
                {"paragraf": "3111", "start_date": "2022-01-01",
                 "end_date": "9999-12-31", "nazev": "Mateřské školy"},
                {"paragraf": "6111", "start_date": "2010-01-01",
                 "end_date": "9999-12-31", "nazev": "Územní samospráva"},
            ],
        ),
        encoding="utf-8",
    )
    cpi = root / "cpi.csv"
    cpi_rows = [
        ["Průměrná roční míra inflace", "6134J06", "Česko", "CZ", str(year),
         str(year), value, "procento", "%"]
        for year, value in zip(
            YEARS, ("3.2", "3.8", "15.1", "10.7", "2.4"), strict=True
        )
    ]
    with cpi.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            ["Ukazatel", "IndicatorType", "Území", "Uz0", "Měsíce, roky", "CASRMX",
             "Hodnota", "MJ_TEXT", "MJ_SYMBOL"]
        )
        writer.writerows(cpi_rows)
    population = root / "population.csv"
    with population.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            ["Ukazatel", "IndicatorType", "Pohlaví", "POHL2", "Roky", "CasR",
             "Všechna území", "UZ01234596C", "Hodnota"]
        )
        for year in YEARS:
            writer.writerow(
                ["Počet obyvatel k 31. 12. (koncový stav)", "2406K2", "Celkem", "0",
                 year, year, "Testov", CODE, POPULATIONS[year]]
            )
            writer.writerow(
                ["Počet obyvatel k 31. 12. (koncový stav)", "2406K2", "Muži", "1",
                 year, year, "Testov", CODE, 1]
            )
            writer.writerow(
                ["Počet obyvatel k 31. 12. (koncový stav)", "2406K2", "Celkem", "0",
                 year, year, "Jiná", "222222", 999999]
            )
    paths = {
        "municipal_territories": territories,
        "monitor_ucjed": ucjed,
        "monitor_paragraf": paragraf,
        "csu_cpi": cpi,
        "csu_population": population,
    }
    for year in YEARS:
        finm_path, rozv_path = build_year_sources(root, year)
        paths[f"monitor_finm_{year}"] = finm_path
        paths[f"monitor_rozv_{year}"] = rozv_path
    return paths


def metadata(paths):
    return {name: {"sha256": sha256(path)} for name, path in paths.items()}


def fake_acquire_from(paths, calls=None):
    def fake_acquire(config, cache, *, offline=False, refresh=False):
        if calls is not None:
            calls.append({"sources": set(config), "offline": offline, "refresh": refresh})
        available = {name: paths[name] for name in config if name in paths}
        manifest = metadata(available)
        missing = {name: "unavailable" for name in config if name not in available}
        return available, manifest, missing

    return fake_acquire


def run_kwargs(tmp_path, first=2020, last=2024, **overrides):
    kwargs = dict(
        district=None,
        first=first,
        last=last,
        out=tmp_path / "run",
        cache=tmp_path / "cache",
        peers="none",
    )
    kwargs.update(overrides)
    return kwargs


def test_catalogue_expands_only_requested_years():
    config = finance_sources.catalogue(2023, 2025)
    assert config["monitor_finm_2024"]["reference_period"] == [2024, 2024]
    assert config["monitor_finm_2024"]["url"].endswith(
        "/FinM/2024_12_Data_CSUIS_FINM.zip"
    )
    assert config["monitor_rozv_2025"]["url"].endswith(
        "/Rozvaha/2025_12_Data_CSUIS_ROZV.zip"
    )
    assert "monitor_finm_2022" not in config
    assert {"monitor_ucjed", "csu_cpi", "csu_population"} <= config.keys()


def test_municipality_disambiguation_and_period_validation(tmp_path):
    territories = tmp_path / "territories.csv"
    territories.write_text(
        "koduzemi,obec,platiod,platido,okres,soorp\n"
        "111111,Mohelnice,2000,9999,Okres A,ORP A\n"
        "222222,Mohelnice,2000,9999,Okres B,ORP B\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="111111.*222222"):
        finance_sources.identify_municipality(territories, "Mohelnice", None, 2024)
    assert finance_sources.identify_municipality(
        territories, "Mohelnice", "Okres B", 2024
    )["code"] == "222222"
    assert finance_sources.identify_municipality(
        territories, "Mohelnice", "Okres A", 2024
    )["code"] == "111111"
    with pytest.raises(ValueError, match="complete calendar years"):
        finance.run(
            "Testov",
            district=None,
            first=2010,
            last=date.today().year,
            out=tmp_path / "run",
            cache=tmp_path / "cache",
        )


def test_registry_entity_spanning_many_years_is_separate_from_population(sources):
    records, schema = accounting_records(
        sources["monitor_ucjed"], {CODE}, range(2020, 2025)
    )
    assert schema == "ciselnik_UCJED_export_20260101"
    assert records[(2024, CODE)] == {
        "entity": ENTITY, "ico": ICO, "name": "Město Testov",
    }
    assert len(records) == 5
    mapped_entities, _ = accounting_map(
        sources["monitor_ucjed"], {CODE}, range(2020, 2025)
    )
    assert mapped_entities[(2020, CODE)] == (ENTITY, ICO)
    population = finance_sources.load_population(
        sources["csu_population"], CODE, YEARS
    )
    assert population == POPULATIONS
    assert len(set(population.values())) == 5


def test_classification_configuration_legal_regimes_and_single_canonical_content(sources):
    configuration, meta = load_classification()
    assert meta["version"] == "1.1.0"
    regimes = configuration["legal_basis"]
    assert [(item["decree"], item["valid_from"], item["valid_to"]) for item in regimes] == [
        ("323/2002 Sb.", "2010-01-01", "2021-12-31"),
        ("412/2021 Sb.", "2022-01-01", None),
    ]
    assert "oficiální" in configuration["mapping_note"]
    root = Path(__file__).resolve().parents[1]
    root_copy = root / "config/finance_classification.yaml"
    package_copy = root / "src/municipal_framework/config/finance_classification.yaml"
    assert root_copy.resolve() == package_copy.resolve()
    assert root_copy.read_bytes() == package_copy.read_bytes()
    mapped, labels = functional_mapping(
        sources["monitor_paragraf"], configuration, [2021, 2022]
    )
    assert mapped[2021]["3111"] == "education"
    assert mapped[2022]["3111"] == "education"
    assert mapped[2021]["6111"] == "public_administration"
    assert "0000" not in mapped[2021]
    assert (2021, "3111", "education", "Předškolní zařízení") in labels
    assert (2022, "3111", "education", "Mateřské školy") in labels


def test_missing_and_observed_zero_are_distinct():
    db = duckdb.connect()
    db.execute("""
        CREATE TABLE FINM201 (
            municipality_code VARCHAR, item VARCHAR,
            approved DECIMAL(20,2), amended DECIMAL(20,2), actual DECIMAL(20,2))
    """)
    db.executemany(
        "INSERT INTO FINM201 VALUES (?, ?, ?, ?, ?)",
        [
            ("A", "1111", None, None, Decimal("100.00")),
            ("C", "9999", None, None, Decimal("5.00")),
            ("D", "1111", None, None, None),
            ("E", "4251", None, None, Decimal("3.00")),
        ],
    )
    result = selected_flows(
        db, "FINM201", "municipality_code", {"tax": "item LIKE '1%'"}, ["A", "B", "C", "D"]
    )
    internal = selected_flows(
        db,
        "FINM201",
        "municipality_code",
        {"warning": "item LIKE '425%' OR item LIKE '636%'"},
        ["A", "E"],
    )
    assert internal["E"]["warning_actual"] == Decimal("3.00")
    assert internal["A"]["warning_actual"] == Decimal("0")
    assert result["A"]["tax_actual"] == Decimal("100.00")
    assert result["A"]["tax_approved"] is None
    assert result["C"]["tax_actual"] == Decimal("0")
    assert result["D"]["tax_actual"] is None
    assert "B" not in result
    empty = {
        "recap": {}, "detail": {}, "stock": {}, "financing": {}, "bank": {}, "events": {}
    }
    metrics = fiscal_metrics(empty, "actual")
    assert metrics["total_revenue"] is None
    assert metrics["debt_balance"] is None
    assert metrics["debt_balance_status"] == "unavailable"


def test_debt_completeness_status_and_partial_sum():
    zero_stock = dict.fromkeys(DEBT_ACCOUNTS, Decimal("0.00"))
    data = {
        "recap": {}, "detail": {}, "financing": {}, "bank": {}, "events": {},
        "stock": zero_stock,
    }
    metrics = fiscal_metrics(data, "actual")
    assert metrics["debt_balance"] == 0
    assert metrics["debt_balance_status"] == "complete_zero_debt"
    assert metrics["debt_accounts_missing"] is None
    absent_statement = fiscal_metrics({**data, "stock": {}}, "actual")
    assert absent_statement["debt_balance"] is None
    assert absent_statement["debt_balance_status"] == "unavailable"
    assert absent_statement["debt_selected_accounts_partial"] is None
    absent_account = fiscal_metrics({**data, "stock": {"281": Decimal("20.00")}}, "actual")
    assert absent_account["debt_balance"] is None
    assert absent_account["debt_balance_status"] == "incomplete"
    assert absent_account["debt_selected_accounts_partial"] == Decimal("20.00")
    assert absent_account["debt_accounts_observed"] == "281"
    assert "451" in absent_account["debt_accounts_missing"]
    null_stock = dict(zero_stock)
    null_stock["281"] = Decimal("20.00")
    null_stock["451"] = None
    present_null = fiscal_metrics({**data, "stock": null_stock}, "actual")
    assert present_null["debt_balance"] is None
    assert present_null["debt_balance_status"] == "incomplete"
    assert present_null["debt_selected_accounts_partial"] == Decimal("20.00")
    assert present_null["debt_accounts_null"] == "451"
    assert present_null["debt_accounts_missing"] is None


def test_annual_record_requires_explicit_base_year():
    base = {"municipality_code": CODE, "year": 2024, "population_exposure": 1000}
    budget = fiscal_metrics(
        {
            "recap": {}, "detail": {}, "financing": {}, "bank": {}, "events": {},
            "stock": {},
        },
        "approved",
    )
    with pytest.raises(ValueError, match="base_year"):
        annual_record(base, budget, "approved", 1.0, None)
    with pytest.raises(ValueError, match="base_year"):
        add_five_year_indicators([], None)
    with pytest.raises(ValueError, match="base_year"):
        functional_expenditure(
            duckdb.connect(), {"3111": "education"}, [CODE], 2024, {CODE: 1}, 1.0, None, "1.1.0"
        )


def test_cpi_factors_reject_non_finite_and_invalid_coverage(tmp_path):
    annual = {2020: 3.2, 2021: 3.8, 2022: 15.1, 2023: 10.7, 2024: 2.4}
    factors = cpi_factors(annual, base_year=2024)
    assert factors[2024] == 1.0
    assert factors[2023] == pytest.approx(1.024)
    assert factors[2022] == pytest.approx(1.024 * 1.107)
    for bad in (float("nan"), float("inf"), float("-inf"), float("-101")):
        with pytest.raises(ValueError, match="Invalid CPI coverage"):
            cpi_factors({**annual, 2024: bad}, base_year=2024)
    with pytest.raises(ValueError, match="Invalid CPI coverage"):
        cpi_factors({2020: 1.0, 2022: 2.0}, base_year=2022)
    cpi = tmp_path / "cpi.csv"
    with cpi.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["IndicatorType", "CASRMX", "Uz0", "Hodnota"])
        writer.writerow(["6134J06", "2024", "CZ", "nan"])
    with pytest.raises(ValueError, match="Invalid CPI value"):
        finance_sources.load_cpi(cpi, [2024])


def test_load_archive_rejects_null_period_or_report(tmp_path):
    def blank_report(content):
        lines = content.decode("utf-8").splitlines()
        values = lines[1].split(";")
        values[0] = ""
        lines[1] = ";".join(values)
        return ("\n".join(lines) + "\n").encode("utf-8")

    source = build_year_sources(tmp_path / "src", 2024)[0]
    path = tmp_path / "src" / "sources" / "finm-null-report.zip"
    rewrite_member(source, path, "FINM203_", blank_report)
    db = duckdb.connect()
    finance_ingest.prepare_connection(db)
    db.execute("INSERT INTO entity VALUES (?, ?, ?)", [CODE, ENTITY, ICO])
    with pytest.raises(ValueError, match="Unexpected reporting period/type"):
        finance_ingest.load_archive(db, path, "FINM", 2024)


def test_functional_reconciliation_reports_unmapped_excluded_and_partial_stage():
    db = duckdb.connect()
    db.execute("""
        CREATE TABLE FINM201 (
            municipality_code VARCHAR, part VARCHAR, item_type VARCHAR,
            paragraph VARCHAR, item VARCHAR,
            approved DECIMAL(20,2), amended DECIMAL(20,2), actual DECIMAL(20,2))
    """)
    db.executemany(
        "INSERT INTO FINM201 VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (CODE, "000200", "3", "6111", "5141", 20, 20, 20),
            (CODE, "000200", "3", "3111", "6121", 30, 30, 30),
            (CODE, "000200", "3", "6111", "5341", 1, 1, 1),
            (CODE, "000200", "3", "9999", "5161", 7, 8, None),
        ],
    )
    mapped = {"3111": "education", "6111": "public_administration"}
    functional = functional_expenditure(
        db, mapped, [CODE], 2024, {CODE: 1000}, None, 2024, "1.1.0"
    )
    approval_current = next(
        row for row in functional
        if row["function"] == "public_administration"
        and row["expenditure_type"] == "current"
        and row["budget_stage"] == "approved"
    )
    assert approval_current["czk_nominal"] == Decimal("20.00")
    assert approval_current["source_id"] == "monitor_finm_2024"
    actual_current = next(
        row for row in functional
        if row["function"] == "public_administration"
        and row["expenditure_type"] == "current"
        and row["budget_stage"] == "actual"
    )
    assert actual_current["czk_nominal"] is None
    rows, summaries = functional_reconciliation(
        db, mapped, [CODE], 2024, "1.1.0"
    )
    unmapped_approved = next(
        row for row in rows
        if row["mapping_status"] == "unmapped" and row["budget_stage"] == "approved"
    )
    assert unmapped_approved["paragraphs"] == "9999"
    assert unmapped_approved["items"] == "5161"
    assert unmapped_approved["czk_nominal"] == Decimal("7.00")
    unmapped_actual = next(
        row for row in rows
        if row["mapping_status"] == "unmapped" and row["budget_stage"] == "actual"
    )
    assert unmapped_actual["observed_lines"] == 0
    assert unmapped_actual["czk_nominal"] is None
    approved_current = next(
        row for row in summaries
        if row["budget_stage"] == "approved" and row["expenditure_type"] == "current"
    )
    # Approved and amended are complete in both mapped and unmapped buckets.
    assert approved_current["detailed_source_total_czk"] == Decimal("28.00")
    assert approved_current["mapped_total_czk"] == Decimal("20.00")
    assert approved_current["excluded_total_czk"] == Decimal("1.00")
    assert approved_current["unmapped_total_czk"] == Decimal("7.00")
    assert approved_current["reconstructed_total_czk"] == Decimal("28.00")
    assert approved_current["unmapped_paragraphs"] == ["9999"]
    assert approved_current["unmapped_items"] == ["5161"]
    assert approved_current["excluded_items"] == ["5341"]
    assert approved_current["internal_reconstruction_status"] == "reconciled"
    assert approved_current["published_comparison_status"] == "not_checked"
    assert approved_current["status"] == "not_checked"
    actual_current_summary = next(
        row for row in summaries
        if row["budget_stage"] == "actual" and row["expenditure_type"] == "current"
    )
    assert actual_current_summary["source_status"] == "incomplete"
    assert actual_current_summary["status"] == "incomplete"
    assert actual_current_summary["detailed_source_total_czk"] is None
    assert actual_current_summary["unmapped_total_czk"] is None


def test_source_cache_offline_rejects_missing_pin_and_corrupt_object(tmp_path):
    cache = tmp_path / "cache"
    (cache / "sha256").mkdir(parents=True)
    (cache / "pins").mkdir()
    content = b"verified synthetic source"
    digest = hashlib.sha256(content).hexdigest()
    object_path = cache / "sha256" / digest
    object_path.write_bytes(content)
    spec = {
        "url": "https://example.test/source.csv",
        "reference_period": "provider coverage",
        "revision_status": "fixture",
        "limitations": "fixture",
    }
    pin = cache / "pins" / "one.json"
    pin.write_text(
        json.dumps(
            {
                "one": {
                    **spec,
                    "sha256": digest,
                    "downloaded_at": "2026-01-01T00:00:00+00:00",
                }
            }
        ),
        encoding="utf-8",
    )
    paths, manifest, errors = finance.acquire({"one": spec}, cache, offline=True)
    assert set(paths) == {"one"} and errors == {}
    assert manifest["one"]["sha256"] == digest
    object_path.write_bytes(b"corrupt")
    paths, _, errors = finance.acquire({"one": spec}, cache, offline=True)
    assert paths == {} and "missing or corrupt" in errors["one"]
    object_path.write_bytes(content)
    pin.unlink()
    paths, _, errors = finance.acquire({"one": spec}, cache, offline=True)
    assert paths == {} and "no verified cached object" in errors["one"].lower()


def test_finance_run_is_validated_reproducible_and_offline(sources, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(finance, "acquire", fake_acquire_from(sources, calls))
    kwargs = run_kwargs(tmp_path)
    result, reused = finance.run("Testov", **kwargs)
    assert not reused
    assert result["state"] == "complete"
    assert result["usable_actual_years"] == list(YEARS)
    folder = kwargs["out"] / result["result_directory"]
    for filename in (
        "annual.csv",
        "functional_expenditure.csv",
        "functional_reconciliation.csv",
        "evidence.json",
        "validation.json",
        "sources.json",
        "run_identity.json",
        "parameters.json",
        "report.md",
    ):
        assert (folder / filename).is_file(), filename
    with (folder / "annual.csv").open(encoding="utf-8", newline="") as stream:
        annual = list(csv.DictReader(stream))
    assert len(annual) == len(YEARS) * 3
    assert {row["budget_stage"] for row in annual} == {"approved", "amended", "actual"}
    actual = next(
        row for row in annual if row["year"] == "2024" and row["budget_stage"] == "actual"
    )
    assert actual["total_revenue_czk_nominal"] == "100.00"
    assert actual["total_expenditure_czk_nominal"] == "50.00"
    assert actual["operating_balance_czk_nominal"] == "80.00"
    assert actual["debt_balance_czk_nominal"] == "250.00"
    assert actual["debt_balance_status"] == "complete"
    assert actual["debt_service_czk_nominal"] == "30.00"
    assert actual["capital_expenditure_czk_nominal"] == "30.00"
    assert actual["population_exposure"] == "1040"
    assert actual["population_reference_date"] == "2024-12-31"
    assert float(actual["capital_expenditure_per_capita_nominal"]) == pytest.approx(
        30 / 1040, abs=1e-6
    )
    assert actual["debt_pct_current_revenue"] == "250.0"
    assert actual["operating_margin_pct"] == "80.0"
    assert float(actual["five_year_operating_capacity_czk_2024"]) > 0
    assert float(actual["five_year_capex_volatility_cv_pct"]) >= 0
    approved = next(
        row for row in annual if row["year"] == "2024" and row["budget_stage"] == "approved"
    )
    assert approved["debt_balance_czk_nominal"] == ""
    assert approved["debt_balance_status"] == "not_applicable"
    evidence = json.loads((folder / "evidence.json").read_text(encoding="utf-8"))
    findings = {item["id"]: item for item in evidence["findings"]}
    assert findings["FIN-REVENUE-2024"]["value"] == 100.0
    assert findings["FIN-DEBT-2024"]["value"] == 250.0
    assert findings["FIN-OPERATING-BALANCE-2024"]["value"] == 80.0
    assert findings["FIN-CAPITAL-EXPENDITURE-2024"]["value"] == 30.0
    assert findings["FIN-CAPEX-PER-CAPITA-2024"]["source_ids"] == [
        "monitor_finm_2024", "csu_population",
    ]
    assert findings["FIN-DEBT-PCT-REVENUE-2024"]["source_ids"] == [
        "monitor_rozv_2024", "monitor_finm_2024",
    ]
    assert findings["FIN-FIVE-YEAR-OPERATING-CAPACITY-2024"]["source_ids"] == [
        *[f"monitor_finm_{year}" for year in YEARS], "csu_cpi",
    ]
    assert findings["FIN-FIVE-YEAR-CAPEX-VOLATILITY-2024"]["source_ids"] == [
        *[f"monitor_finm_{year}" for year in YEARS], "csu_cpi", "csu_population",
    ]
    assert evidence["population_exposure"]["indicator"] == "2406K2"
    assert "31 December" in evidence["population_exposure"]["reference_date"]
    validation = json.loads((folder / "validation.json").read_text(encoding="utf-8"))
    assert validation["status"] == "complete"
    assert validation["discrepancies"] == []
    assert validation["audit_checks"] > 0
    assert validation["audit_summary"]["checked"] == validation["audit_checks"]
    assert validation["audit_summary"]["failed"] == 0
    assert validation["population_exposure"]["by_year"]["2024"] == 1040
    assert validation["price_index"] == {
        "name": "ČSÚ CEN0101H annual average consumer price inflation (6134J06)",
        "base_year": 2024,
        "available": True,
    }
    assert validation["classification"]["version"] == "1.1.0"
    assert str(2024) in validation["classification"]["mapped_paragraphs_by_year"]
    reconciliation_coverage = validation["functional_reconciliation_coverage"]
    assert reconciliation_coverage["entries"] == len(YEARS) * 3 * 3
    assert reconciliation_coverage["status_counts"] == {"reconciled": 45}
    assert reconciliation_coverage["internal_reconstruction_status_counts"] == {
        "reconciled": 45
    }
    assert reconciliation_coverage["published_comparison_status_counts"] == {
        "reconciled": 45
    }
    total_reconciliation = next(
        row for row in validation["functional_reconciliation"]
        if row["year"] == 2024
        and row["budget_stage"] == "actual"
        and row["expenditure_type"] == "total"
    )
    assert total_reconciliation["status"] == "reconciled"
    assert total_reconciliation["gross_reconciled"] is True
    assert total_reconciliation["consolidation_explained"] is True
    assert total_reconciliation["unmapped_total_czk"] == 0.0
    assert total_reconciliation["source_id"] == "monitor_finm_2024"
    with (folder / "functional_expenditure.csv").open(
        encoding="utf-8", newline=""
    ) as stream:
        functional = list(csv.DictReader(stream))
    education_capital = next(
        row for row in functional
        if row["year"] == "2024"
        and row["function"] == "education"
        and row["expenditure_type"] == "capital"
        and row["budget_stage"] == "actual"
    )
    assert education_capital["czk_nominal"] == "30.00"
    assert education_capital["source_id"] == "monitor_finm_2024"
    assert education_capital["classification_version"] == "1.1.0"
    zero_current = next(
        row for row in functional
        if row["year"] == "2024"
        and row["function"] == "education"
        and row["expenditure_type"] == "current"
        and row["budget_stage"] == "actual"
    )
    assert Decimal(zero_current["czk_nominal"]) == 0
    assert zero_current["czk_nominal"] != ""
    evidence = json.loads((folder / "evidence.json").read_text(encoding="utf-8"))
    by_id = {finding["id"]: finding for finding in evidence["findings"]}
    capital = by_id["FIN-FUNCTION-EDUCATION-CAPITAL-2024"]
    assert capital["value"] == 30.0
    assert capital["row_key"] == "2024:education:capital:actual"
    assert capital["function_label_cs"] == "Vzdělávání a školské služby"
    assert capital["source_ids"] == ["monitor_finm_2024"]
    # Observed zero stays a finding with value 0, not a missing value.
    assert by_id["FIN-FUNCTION-EDUCATION-CURRENT-2024"]["value"] == 0.0
    total = by_id["FIN-FUNCTION-EDUCATION-TOTAL-2024"]
    assert total["value"] == 30.0
    assert total["derived_from"] == [
        "FIN-FUNCTION-EDUCATION-CURRENT-2024",
        "FIN-FUNCTION-EDUCATION-CAPITAL-2024",
    ]
    reconciliation = by_id["FIN-FUNCTION-RECONCILIATION-2024"]
    assert reconciliation["reconciliation_status"] == "reconciled"
    assert reconciliation["value"] == total_reconciliation["mapped_total_czk"]
    function_totals = sum(
        finding["value"]
        for finding in evidence["findings"]
        if finding["id"].startswith("FIN-FUNCTION-")
        and finding["id"].endswith("-TOTAL-2024")
    )
    assert function_totals == pytest.approx(reconciliation["value"])
    assert not any(
        finding.get("budget_stage") != "actual"
        for finding in evidence["findings"]
        if finding["id"].startswith("FIN-FUNCTION-")
    )
    with (folder / "functional_reconciliation.csv").open(
        encoding="utf-8", newline=""
    ) as stream:
        reconciliation_rows = list(csv.DictReader(stream))
    assert reconciliation_rows
    assert {
        row["source_id"] for row in reconciliation_rows if row["year"] == "2024"
    } == {"monitor_finm_2024"}
    sources_meta = json.loads((folder / "sources.json").read_text(encoding="utf-8"))
    assert sources_meta["verified_objects"]["monitor_finm_2024"]["sha256"] == sha256(
        sources["monitor_finm_2024"]
    )
    identity = json.loads((folder / "run_identity.json").read_text(encoding="utf-8"))
    assert identity["runtime"]["python"] == platform.python_version()
    report = (folder / "report.md").read_text(encoding="utf-8")
    assert "250" in report and "Funkční výdaje" in report
    assert "Ověření a omezení" in report
    assert "31. 12. 2024" in report
    assert result["files"] == {
        path.name: sha256(path) for path in sorted(folder.iterdir()) if path.is_file()
    }
    second, reused = finance.run("Testov", offline=True, **kwargs)
    assert reused and second["fingerprint"] == result["fingerprint"]
    assert calls[-1]["offline"] is True
    (folder / "annual.csv").write_text("tampered", encoding="utf-8")
    third, reused = finance.run("Testov", **kwargs)
    assert not reused and third["fingerprint"] == result["fingerprint"]
    assert (folder / "annual.csv").read_text(encoding="utf-8") != "tampered"
    # A missing mandatory output file or file inventory entry invalidates reuse.
    (folder / "annual.csv").unlink()
    _, reused = finance.run("Testov", **kwargs)
    assert not reused
    checkpoint = json.loads((kwargs["out"] / "checkpoint.json").read_text(encoding="utf-8"))
    del checkpoint["files"]["annual.csv"]
    (kwargs["out"] / "checkpoint.json").write_text(
        json.dumps(checkpoint), encoding="utf-8"
    )
    _, reused = finance.run("Testov", **kwargs)
    assert not reused


def test_missing_optional_and_year_sources_preserve_available_work(
    sources, tmp_path, monkeypatch
):
    paths = {
        name: path
        for name, path in sources.items()
        if name not in {"csu_cpi", "monitor_finm_2020"}
    }
    monkeypatch.setattr(finance, "acquire", fake_acquire_from(paths))
    kwargs = run_kwargs(tmp_path)
    result, reused = finance.run("Testov", **kwargs)
    assert not reused
    assert result["state"] == "complete_with_limitations"
    folder = kwargs["out"] / result["result_directory"]
    validation = json.loads((folder / "validation.json").read_text(encoding="utf-8"))
    assert validation["years_processed"] == [2021, 2022, 2023, 2024]
    assert validation["price_index"]["available"] is False
    assert "real_values_unavailable" in validation["limitations"]
    assert any(
        issue["check"] == "year_source_unavailable" and issue["year"] == 2020
        for issue in validation["issues"]
    )
    with (folder / "annual.csv").open(encoding="utf-8", newline="") as stream:
        annual = list(csv.DictReader(stream))
    assert {row["year"] for row in annual} == {"2021", "2022", "2023", "2024"}
    actual = next(
        row for row in annual if row["year"] == "2024" and row["budget_stage"] == "actual"
    )
    assert actual["total_revenue_czk_nominal"] == "100.00"
    assert actual["operating_balance_czk_2024"] == ""
    assert actual["five_year_operating_capacity_czk_2024"] == ""
    assert actual["debt_balance_czk_nominal"] == "250.00"


def test_missing_population_year_leaves_per_capita_missing(sources, tmp_path, monkeypatch):
    population = tmp_path / "population-missing-2023.csv"
    with population.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            ["Ukazatel", "IndicatorType", "Pohlaví", "POHL2", "Roky", "CasR",
             "Všechna území", "UZ01234596C", "Hodnota"]
        )
        for year in YEARS:
            if year == 2023:
                continue
            writer.writerow(
                ["Počet obyvatel k 31. 12. (koncový stav)", "2406K2", "Celkem", "0",
                 year, year, "Testov", CODE, POPULATIONS[year]]
            )
    paths = {**sources, "csu_population": population}
    monkeypatch.setattr(finance, "acquire", fake_acquire_from(paths))
    kwargs = run_kwargs(tmp_path)
    result, _ = finance.run("Testov", **kwargs)
    assert result["state"] == "complete_with_limitations"
    folder = kwargs["out"] / result["result_directory"]
    validation = json.loads((folder / "validation.json").read_text(encoding="utf-8"))
    assert "population_exposure_missing" in validation["limitations"]
    assert any(
        issue["check"] == "population_exposure_missing" and issue["year"] == 2023
        for issue in validation["issues"]
    )
    with (folder / "annual.csv").open(encoding="utf-8", newline="") as stream:
        annual = list(csv.DictReader(stream))
    actual = next(
        row for row in annual if row["year"] == "2023" and row["budget_stage"] == "actual"
    )
    assert actual["total_revenue_czk_nominal"] == "100.00"
    assert actual["population_exposure"] == ""
    assert actual["capital_expenditure_per_capita_nominal"] == ""
    assert actual["debt_pct_current_revenue"] == "250.0"


@pytest.mark.parametrize("missing", ["csu_population", "csu_cpi", "monitor_paragraf"])
def test_unavailable_source_is_reported_once(sources, tmp_path, monkeypatch, missing):
    paths = {name: path for name, path in sources.items() if name != missing}
    monkeypatch.setattr(finance, "acquire", fake_acquire_from(paths))
    kwargs = run_kwargs(tmp_path, peers="auto")
    result, _ = finance.run("Testov", **kwargs)
    folder = kwargs["out"] / result["result_directory"]
    issues = json.loads((folder / "validation.json").read_text(encoding="utf-8"))["issues"]
    reported = [
        issue for issue in issues
        if issue["check"] == "source_unavailable" and issue["source"] == missing
    ]
    assert len(reported) == 1
    selection = [
        issue for issue in issues if issue["check"] == "peer_selection_population_unavailable"
    ]
    assert len(selection) == (1 if missing == "csu_population" else 0)


def test_missing_accounting_registry_stops_with_a_clear_reason(sources, tmp_path, monkeypatch):
    paths = {name: path for name, path in sources.items() if name != "monitor_ucjed"}
    monkeypatch.setattr(finance, "acquire", fake_acquire_from(paths))
    kwargs = run_kwargs(tmp_path)
    with pytest.raises(ValueError, match="MONITOR accounting registry unavailable"):
        finance.run("Testov", **kwargs)
    checkpoint = json.loads((kwargs["out"] / "checkpoint.json").read_text(encoding="utf-8"))
    assert checkpoint["state"] == "accounting_registry_unavailable"


def test_missing_balance_sheet_preserves_flows_and_leaves_debt_unavailable(
    sources, tmp_path, monkeypatch
):
    paths = {
        name: path for name, path in sources.items() if name != "monitor_rozv_2024"
    }
    monkeypatch.setattr(finance, "acquire", fake_acquire_from(paths))
    kwargs = run_kwargs(tmp_path)
    result, _ = finance.run("Testov", **kwargs)
    assert result["state"] == "complete_with_limitations"
    folder = kwargs["out"] / result["result_directory"]
    validation = json.loads((folder / "validation.json").read_text(encoding="utf-8"))
    assert 2024 in validation["years_processed"]
    assert any(
        issue["check"] == "balance_sheet_source_unavailable" and issue["year"] == 2024
        for issue in validation["issues"]
    )
    assert "balance_sheet_unavailable" in validation["limitations"]
    with (folder / "annual.csv").open(encoding="utf-8", newline="") as stream:
        annual = list(csv.DictReader(stream))
    actual = next(
        row for row in annual if row["year"] == "2024" and row["budget_stage"] == "actual"
    )
    assert actual["total_revenue_czk_nominal"] == "100.00"
    assert actual["total_expenditure_czk_nominal"] == "50.00"
    assert actual["bank_reserves_czk_nominal"] == "40.00"
    assert actual["debt_balance_czk_nominal"] == ""
    assert actual["debt_balance_status"] == "unavailable"
    assert validation["audits"]["2024"]["balance_sheet_status"] == "unavailable"
    assert validation["audits"]["2024"]["check_summary"]["skipped_reasons"].get(
        "balance_sheet_unavailable", 0
    ) == 1


def test_middle_year_mapping_failure_is_local(sources, tmp_path, monkeypatch):
    real_mapping = finance_ingest.functional_mapping

    def flaky_mapping(path, configuration, years):
        if list(years) == [2022]:
            raise ValueError("simulated mapping failure")
        return real_mapping(path, configuration, years)

    monkeypatch.setattr(finance_ingest, "functional_mapping", flaky_mapping)
    monkeypatch.setattr(finance, "acquire", fake_acquire_from(sources))
    kwargs = run_kwargs(tmp_path)
    result, _ = finance.run("Testov", **kwargs)
    assert result["state"] == "complete_with_limitations"
    folder = kwargs["out"] / result["result_directory"]
    validation = json.loads((folder / "validation.json").read_text(encoding="utf-8"))
    assert any(
        issue["check"] == "functional_classification_rejected" and issue["year"] == 2022
        for issue in validation["issues"]
    )
    with (folder / "annual.csv").open(encoding="utf-8", newline="") as stream:
        annual = list(csv.DictReader(stream))
    assert {int(row["year"]) for row in annual} == set(YEARS)
    with (folder / "functional_expenditure.csv").open(
        encoding="utf-8", newline=""
    ) as stream:
        functional = list(csv.DictReader(stream))
    assert {int(row["year"]) for row in functional} == {2020, 2021, 2023, 2024}


def test_empty_core_statement_is_rejected_and_never_reused(sources, tmp_path, monkeypatch):
    root = tmp_path / "empty"
    root.mkdir()
    paths = dict(sources)
    empty_path = root / "finm-2024-empty.zip"
    rewrite_member(
        paths["monitor_finm_2024"],
        empty_path,
        "FINM203_",
        lambda content: content.splitlines(keepends=True)[0] + b"\n",
    )
    paths["monitor_finm_2024"] = empty_path
    monkeypatch.setattr(finance, "acquire", fake_acquire_from(paths))
    kwargs = run_kwargs(tmp_path)
    result, _ = finance.run("Testov", **kwargs)
    assert result["state"] == "complete_with_limitations"
    folder = kwargs["out"] / result["result_directory"]
    validation = json.loads((folder / "validation.json").read_text(encoding="utf-8"))
    assert validation["years_rejected"] == [2024]
    assert any(
        issue["check"] == "core_statement_missing" and issue["year"] == 2024
        for issue in validation["issues"]
    )
    with (folder / "annual.csv").open(encoding="utf-8", newline="") as stream:
        annual = list(csv.DictReader(stream))
    assert {int(row["year"]) for row in annual} == {2020, 2021, 2022, 2023}
    # All years empty: run must fail, checkpoint must not be reused, CLI must exit 2.
    all_empty = {}
    for year in YEARS:
        target = root / f"finm-{year}-empty.zip"
        rewrite_member(
            sources[f"monitor_finm_{year}"],
            target,
            "FINM203_",
            lambda content: content.splitlines(keepends=True)[0] + b"\n",
        )
        all_empty[f"monitor_finm_{year}"] = target
    paths.update(all_empty)
    failed_kwargs = run_kwargs(tmp_path / "failed")
    with pytest.raises(ValueError, match="No usable MONITOR financial year"):
        finance.run("Testov", **failed_kwargs)
    checkpoint = json.loads(
        (failed_kwargs["out"] / "checkpoint.json").read_text(encoding="utf-8")
    )
    assert checkpoint["state"] == "no_usable_financial_year"
    with pytest.raises(ValueError, match="No usable MONITOR financial year"):
        finance.run("Testov", **failed_kwargs)
    with pytest.raises(SystemExit) as error:
        cli_main(["finance", "Testov", "--from", "2020", "--through", "2024",
                  "--out", str(failed_kwargs["out"]), "--cache", str(failed_kwargs["cache"])])
    assert error.value.code == 2


def test_all_sources_unavailable_blocks_identification(tmp_path, monkeypatch):
    monkeypatch.setattr(finance, "acquire", fake_acquire_from({}))
    with pytest.raises(ValueError, match="Cannot identify municipality"):
        finance.run("Testov", **run_kwargs(tmp_path))
    checkpoint = json.loads((tmp_path / "run/checkpoint.json").read_text(encoding="utf-8"))
    assert checkpoint["state"] == "municipality_identification_blocked"


def test_audit_rounding_bound_and_unexplained_material_failure(sources, tmp_path, monkeypatch):
    # All fixture values are multiples of 10 CZK. A 10 CZK financing difference is within
    # the explicit three-term quantization bound; a 40 CZK difference exceeds it.
    root = tmp_path / "rounding"
    root.mkdir()
    finm, _ = build_year_sources(root, 2010, summary_overrides={"4470": "-40.00"})
    db = duckdb.connect()
    finance_ingest.prepare_connection(db)
    db.execute("INSERT INTO entity VALUES (?, ?, ?)", [CODE, ENTITY, ICO])
    finance_ingest.load_archive(db, finm, "FINM", 2010)
    _, audit = finance.metrics.data_for_year(
        db, 2010, [CODE], True, balance_sheet_available=False
    )
    discrepancy = next(
        item for item in audit["discrepancies"]
        if item["check"] == "financing_minus_cash_balance"
    )
    assert discrepancy["classification"] == "possible_rounding_not_proven"
    assert discrepancy["difference_czk"] == Decimal("-10.00")
    assert discrepancy["quantization_unit_czk"] == Decimal("10")
    assert discrepancy["rounding_error_bound_czk"] == Decimal("15")
    assert discrepancy["rounding_terms"] == 3
    assert audit["check_summary"]["possible_rounding"] == 3
    assert audit["check_summary"]["failed"] == 0
    large = root / "large"
    large.mkdir()
    bad_finm, bad_rozv = build_year_sources(large, 2024, summary_overrides={"4470": "-10.00"})
    paths = dict(sources)
    paths["monitor_finm_2024"] = bad_finm
    paths["monitor_rozv_2024"] = bad_rozv
    monkeypatch.setattr(finance, "acquire", fake_acquire_from(paths))
    kwargs = run_kwargs(tmp_path)
    with pytest.raises(ValueError, match="Finance validation failed"):
        finance.run("Testov", **kwargs)
    checkpoint = json.loads((kwargs["out"] / "checkpoint.json").read_text(encoding="utf-8"))
    assert checkpoint["state"] == "validation_failed"
    folder = kwargs["out"] / checkpoint["result_directory"]
    validation = json.loads((folder / "validation.json").read_text(encoding="utf-8"))
    assert validation["status"] == "validation_failed"
    assert validation["audit_summary"]["failed"] == 3
    assert any(
        item["classification"] == "unexplained" for item in validation["discrepancies"]
    )


def _functional_db(extra_rows=None):
    db = duckdb.connect()
    db.execute("""
        CREATE TABLE FINM201 (
            municipality_code VARCHAR, part VARCHAR, item_type VARCHAR,
            paragraph VARCHAR, item VARCHAR,
            approved DECIMAL(20,2), amended DECIMAL(20,2), actual DECIMAL(20,2))
    """)
    rows = [
        (CODE, "000200", "3", "6111", "5141", 60, 60, 60),
        (CODE, "000200", "3", "3111", "6121", 40, 40, 40),
    ]
    rows.extend(extra_rows or [])
    db.executemany("INSERT INTO FINM201 VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)
    return db


def _summary(summaries, stage, expenditure_type):
    return next(
        item for item in summaries
        if item["budget_stage"] == stage and item["expenditure_type"] == expenditure_type
    )


def test_functional_reconciliation_missing_published_operands_are_not_checked():
    mapped = {"3111": "education", "6111": "public_administration"}
    db = _functional_db()
    full = {
        "current_expenditure_gross": Decimal("60.00"),
        "capital_expenditure": Decimal("40.00"),
        "total_expenditure_gross": Decimal("100.00"),
        "expenditure_consolidation": Decimal("0.00"),
        "total_expenditure": Decimal("100.00"),
    }
    for missing_field, expected_type in (
        ("total_expenditure_gross", "total"),
        ("expenditure_consolidation", "total"),
        ("total_expenditure", "total"),
        ("current_expenditure_gross", "current"),
    ):
        published = dict(full)
        published.pop(missing_field)
        _, summaries = functional_reconciliation(
            db, mapped, [CODE], 2024, "1.1.0", published={(CODE, "actual"): published}
        )
        item = _summary(summaries, "actual", expected_type)
        assert item["internal_reconstruction_status"] == "reconciled"
        assert item["reconciliation_difference_czk"] == Decimal("0")
        assert item["detailed_source_total_czk"] == (
            Decimal("60.00") if expected_type == "current" else Decimal("100.00")
        )
        assert item["status"] == "not_checked"
        assert item["published_comparison_status"] == "not_checked"
        if expected_type == "total":
            if missing_field == "total_expenditure_gross":
                assert item["gross_reconciled"] is None
            else:
                assert item["gross_reconciled"] is True
            if missing_field in {"expenditure_consolidation", "total_expenditure"}:
                assert item["consolidation_explained"] is None
        else:
            total = _summary(summaries, "actual", "total")
            assert total["status"] == "not_checked"
            assert total["per_type_status"]["current"] == "not_checked"
            assert total["published_comparison_status"] == "reconciled"


def test_functional_reconciliation_missing_4240_in_full_run_is_limitation(
    sources, tmp_path, monkeypatch
):
    root = tmp_path / "missing4240"
    root.mkdir()
    finm, _ = build_year_sources(root, 2024, summary_overrides={"4240": None})
    paths = dict(sources)
    paths["monitor_finm_2024"] = finm
    monkeypatch.setattr(finance, "acquire", fake_acquire_from(paths))
    kwargs = run_kwargs(tmp_path)
    result, _ = finance.run("Testov", **kwargs)
    assert result["state"] == "complete_with_limitations"
    folder = kwargs["out"] / result["result_directory"]
    validation = json.loads((folder / "validation.json").read_text(encoding="utf-8"))
    assert any(
        issue["check"] == "functional_reconciliation_not_checked"
        and issue["year"] == 2024
        and issue["expenditure_type"] == "total"
        for issue in validation["issues"]
    )
    assert validation["functional_reconciliation_coverage"]["entries"] > 0
    assert validation["functional_reconciliation_coverage"]["status_counts"].get(
        "not_checked", 0
    ) > 0


def test_functional_reconciliation_propagates_per_type_mismatch_and_unmapped_cancellation():
    mapped = {"3111": "education", "6111": "public_administration"}
    db = _functional_db()
    published = {
        "current_expenditure_gross": Decimal("70.00"),
        "capital_expenditure": Decimal("30.00"),
        "total_expenditure_gross": Decimal("100.00"),
        "expenditure_consolidation": Decimal("0.00"),
        "total_expenditure": Decimal("100.00"),
    }
    _, summaries = functional_reconciliation(
        db, mapped, [CODE], 2024, "1.1.0", published={(CODE, "actual"): published}
    )
    current = _summary(summaries, "actual", "current")
    capital = _summary(summaries, "actual", "capital")
    total = _summary(summaries, "actual", "total")
    assert current["status"] == "not_reconciled"
    assert capital["status"] == "not_reconciled"
    assert current["internal_reconstruction_status"] == "reconciled"
    assert capital["internal_reconstruction_status"] == "reconciled"
    assert total["internal_reconstruction_status"] == "reconciled"
    assert total["published_comparison_status"] == "reconciled"
    assert total["gross_reconciled"] is True
    assert total["consolidation_explained"] is True
    assert total["per_type_status"] == {
        "current": "not_reconciled",
        "capital": "not_reconciled",
    }
    assert total["status"] == "not_reconciled"

    db = _functional_db(
        extra_rows=[
            (CODE, "000200", "3", "9998", "5161", 5, 5, 5),
            (CODE, "000200", "3", "9999", "5162", -5, -5, -5),
        ]
    )
    published = {
        "current_expenditure_gross": Decimal("60.00"),
        "capital_expenditure": Decimal("40.00"),
        "total_expenditure_gross": Decimal("100.00"),
        "expenditure_consolidation": Decimal("0.00"),
        "total_expenditure": Decimal("100.00"),
    }
    _, summaries = functional_reconciliation(
        db, mapped, [CODE], 2024, "1.1.0", published={(CODE, "actual"): published}
    )
    current = _summary(summaries, "actual", "current")
    total = _summary(summaries, "actual", "total")
    assert current["unmapped_total_czk"] == Decimal("0")
    assert current["unmapped_source_lines"] == 2
    assert current["unmapped_paragraphs"] == ["9998", "9999"]
    assert current["status"] == "reconciled"
    assert total["unmapped_total_czk"] == Decimal("0")
    assert total["unmapped_source_lines"] == 2
    assert total["unmapped_paragraphs"] == ["9998", "9999"]
    assert total["status"] == "reconciled"


def test_unmapped_cancellation_in_full_run_is_flagged_even_with_zero_net(
    sources, tmp_path, monkeypatch
):
    root = tmp_path / "unmapped"
    root.mkdir()
    finm, _ = build_year_sources(
        root,
        2024,
        extra_finm201=[
            ["051", "000200", "2024012", ENTITY, ICO, "3", "9998", "5161",
             "5.00", "5.00", "5.00", ""],
            ["051", "000200", "2024012", ENTITY, ICO, "3", "9999", "5162",
             "-5.00", "-5.00", "-5.00", ""],
        ],
    )
    paths = dict(sources)
    paths["monitor_finm_2024"] = finm
    monkeypatch.setattr(finance, "acquire", fake_acquire_from(paths))
    kwargs = run_kwargs(tmp_path)
    result, _ = finance.run("Testov", **kwargs)
    assert result["state"] == "complete_with_limitations"
    folder = kwargs["out"] / result["result_directory"]
    validation = json.loads((folder / "validation.json").read_text(encoding="utf-8"))
    assert any(
        issue["check"] == "functional_unmapped_expenditure"
        and issue["year"] == 2024
        and issue["budget_stage"] == "actual"
        and issue["unmapped_source_lines"] == 2
        and issue["unmapped_total_czk"] == 0.0
        for issue in validation["issues"]
    )
    assert "functional_unmapped_expenditure" in validation["limitations"]


def test_per_type_functional_mismatch_fails_terminal_validation(
    sources, tmp_path, monkeypatch
):
    real = finance.metrics.functional_reconciliation

    def patched(*args, **kwargs):
        rows, summaries = real(*args, **kwargs)
        for item in summaries:
            if item["budget_stage"] == "actual" and item["expenditure_type"] == "current":
                item["status"] = "not_reconciled"
                item["published_comparison_status"] = "not_reconciled"
                item["gross_reconciled"] = False
            if item["budget_stage"] == "actual" and item["expenditure_type"] == "total":
                item["status"] = "not_reconciled"
                item["per_type_status"] = {
                    "current": "not_reconciled",
                    "capital": "reconciled",
                }
        return rows, summaries

    monkeypatch.setattr(finance.metrics, "functional_reconciliation", patched)
    monkeypatch.setattr(finance, "acquire", fake_acquire_from(sources))
    kwargs = run_kwargs(tmp_path)
    with pytest.raises(ValueError, match="Finance validation failed"):
        finance.run("Testov", **kwargs)
    checkpoint = json.loads((kwargs["out"] / "checkpoint.json").read_text(encoding="utf-8"))
    assert checkpoint["state"] == "validation_failed"
    folder = kwargs["out"] / checkpoint["result_directory"]
    validation = json.loads((folder / "validation.json").read_text(encoding="utf-8"))
    assert validation["status"] == "validation_failed"
    assert any(
        issue["check"] == "functional_reconciliation_mismatch"
        and issue["year"] == 2024
        and issue["budget_stage"] == "actual"
        and issue["expenditure_type"] == "current"
        for issue in validation["issues"]
    )
    assert validation["functional_reconciliation_coverage"]["status_counts"].get(
        "not_reconciled", 0
    ) > 0


def _append_rozv_line(line):
    def transform(content):
        text = content.decode("utf-8").rstrip("\n") + "\n" + line + "\n"
        return text.encode("utf-8")

    return transform


def test_malformed_balance_sheet_content_preserves_budget_year_and_no_stale_state(
    sources, tmp_path, monkeypatch
):
    period = "2022012"
    cases = {
        "duplicate": f"001;000100;{period};{ENTITY};{ICO};D.II.1.;281;250.00",
        "ambiguous": f"001;000100;{period};{ENTITY};{ICO};D.II.99.;281;1.00",
    }
    for case, line in cases.items():
        malformed = tmp_path / f"rozv-2022-{case}.zip"
        rewrite_member(
            sources["monitor_rozv_2022"],
            malformed,
            "ROZV_",
            _append_rozv_line(line),
        )
        paths = dict(sources)
        paths["monitor_rozv_2022"] = malformed
        monkeypatch.setattr(finance, "acquire", fake_acquire_from(paths))
        kwargs = run_kwargs(tmp_path / case)
        result, _ = finance.run("Testov", **kwargs)
        assert result["state"] == "complete_with_limitations"
        folder = kwargs["out"] / result["result_directory"]
        validation = json.loads((folder / "validation.json").read_text(encoding="utf-8"))
        issue = next(
            issue for issue in validation["issues"]
            if issue["check"] == "balance_sheet_content_rejected" and issue["year"] == 2022
        )
        if case == "duplicate":
            assert "Conflicting rows" in issue["reason"]
        else:
            assert "Ambiguous synthetic account" in issue["reason"]
        assert "balance_sheet_unavailable" in validation["limitations"]
        audit_2022 = validation["audits"]["2022"]
        assert audit_2022["balance_sheet_status"] == "rejected"
        assert audit_2022["check_summary"]["skipped_reasons"].get(
            "balance_sheet_rejected", 0
        ) == 1
        with (folder / "annual.csv").open(encoding="utf-8", newline="") as stream:
            annual = list(csv.DictReader(stream))
        by_year = {
            int(row["year"]): row
            for row in annual
            if row["budget_stage"] == "actual"
        }
        assert by_year[2022]["total_revenue_czk_nominal"] == "100.00"
        assert by_year[2022]["total_expenditure_czk_nominal"] == "50.00"
        assert by_year[2022]["debt_balance_czk_nominal"] == ""
        assert by_year[2022]["debt_balance_status"] == "unavailable"
        assert by_year[2021]["debt_balance_czk_nominal"] == "250.00"
        assert by_year[2021]["debt_balance_status"] == "complete"
        assert by_year[2023]["debt_balance_czk_nominal"] == "250.00"
        assert by_year[2023]["debt_balance_status"] == "complete"


def test_audit_missing_financing_group_still_checks_recap_identity_and_fails_run(
    sources, tmp_path, monkeypatch
):
    root = tmp_path / "no_financing"
    root.mkdir()
    finm, _ = build_year_sources(root, 2024, summary_overrides={"4440": "999.00"})
    header_only = root / "finm-no-finm202.zip"
    rewrite_member(
        finm,
        header_only,
        "FINM202_",
        lambda content: content.splitlines()[0] + b"\n",
    )
    db = duckdb.connect()
    finance_ingest.prepare_connection(db)
    db.execute("INSERT INTO entity VALUES (?, ?, ?)", [CODE, ENTITY, ICO])
    _, loaded = finance_ingest.load_archive(db, header_only, "FINM", 2024)
    assert "FINM202" in loaded
    _, audit = finance.metrics.data_for_year(
        db, 2024, [CODE], True, balance_sheet_available=False
    )
    summary = audit["check_summary"]
    assert summary["checked"] > 0
    assert summary["failed"] >= 1
    assert any(
        item["check"] == "budget_balance" for item in audit["discrepancies"]
    )
    assert summary["skipped_reasons"].get("financing_group_absent", 0) > 0
    assert any(
        item["check"] == "financing_line_8000"
        and item["reason"] == "financing_group_absent"
        for item in summary["skipped_checks"]
    )
    paths = dict(sources)
    paths["monitor_finm_2024"] = header_only
    monkeypatch.setattr(finance, "acquire", fake_acquire_from(paths))
    kwargs = run_kwargs(tmp_path)
    with pytest.raises(ValueError, match="Finance validation failed"):
        finance.run("Testov", **kwargs)
    checkpoint = json.loads((kwargs["out"] / "checkpoint.json").read_text(encoding="utf-8"))
    assert checkpoint["state"] == "validation_failed"


def test_audit_missing_detail_group_still_checks_available_summary_identities(tmp_path):
    root = tmp_path / "no_detail"
    root.mkdir()
    finm, _ = build_year_sources(root, 2024)
    header_only = root / "finm-no-finm201.zip"
    rewrite_member(
        finm,
        header_only,
        "FINM201_",
        lambda content: content.splitlines()[0] + b"\n",
    )
    db = duckdb.connect()
    finance_ingest.prepare_connection(db)
    db.execute("INSERT INTO entity VALUES (?, ?, ?)", [CODE, ENTITY, ICO])
    finance_ingest.load_archive(db, header_only, "FINM", 2024)
    _, audit = finance.metrics.data_for_year(
        db, 2024, [CODE], True, balance_sheet_available=False
    )
    summary = audit["check_summary"]
    assert summary["checked"] > 0
    assert summary["passed"] > 0
    assert summary["failed"] == 0
    assert audit["discrepancies"] == []
    skipped_detail = [
        item for item in summary["skipped_checks"]
        if item["reason"] == "detail_group_absent"
    ]
    assert {item["check"] for item in skipped_detail} >= {
        "tax_revenue",
        "non_tax_revenue",
        "capital_revenue",
        "total_transfers_gross",
        "current_expenditure_gross",
        "capital_expenditure",
    }
    assert not any(
        item["check"]
        in {
            "revenue_after_consolidation",
            "expenditure_after_consolidation",
            "budget_balance",
        }
        for item in summary["skipped_checks"]
    )
    assert summary["passed"] >= 4


def test_cpi_factors_reject_overflow_underflow_and_preserve_nominal(
    sources, tmp_path, monkeypatch
):
    with pytest.raises(ValueError, match="Invalid CPI coverage"):
        cpi_factors({2023: 1.0, 2024: 1e308, 2025: 1e308})
    with pytest.raises(ValueError, match="Invalid CPI coverage"):
        cpi_factors({year: -99.0 for year in range(2020, 2202)}, base_year=2201)
    modified = tmp_path / "cpi-overflow.csv"
    with sources["csu_cpi"].open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    for row in rows:
        if row["CASRMX"] in {"2023", "2024"}:
            row["Hodnota"] = "1e308"
    with modified.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    paths = {**sources, "csu_cpi": modified}
    monkeypatch.setattr(finance, "acquire", fake_acquire_from(paths))
    kwargs = run_kwargs(tmp_path)
    result, _ = finance.run("Testov", **kwargs)
    assert result["state"] == "complete_with_limitations"
    folder = kwargs["out"] / result["result_directory"]
    validation = json.loads((folder / "validation.json").read_text(encoding="utf-8"))
    assert validation["price_index"]["available"] is False
    assert "real_values_unavailable" in validation["limitations"]
    assert any(issue["check"] == "cpi_rejected" for issue in validation["issues"])
    with (folder / "annual.csv").open(encoding="utf-8", newline="") as stream:
        annual = list(csv.DictReader(stream))
    actual = next(
        row for row in annual if row["year"] == "2024" and row["budget_stage"] == "actual"
    )
    assert actual["operating_balance_czk_nominal"] == "80.00"
    assert actual["operating_balance_czk_2024"] == ""


# ---------------------------------------------------------------------------
# Peer comparison fixtures and regression tests
# ---------------------------------------------------------------------------

PEER_FOCUS = CODE
PEER_PROFILES = {
    "111111": {
        "name": "Testov", "entity": ENTITY, "ico": ICO,
        "revenue": "100.00", "current_exp": "20.00", "capital_exp": "30.00",
        "debt": "250.00",
    },
    "222222": {
        "name": "Peer A", "entity": "1000000002", "ico": "22222222",
        "revenue": "120.00", "current_exp": "40.00", "capital_exp": "20.00",
        "debt": "0.00",
    },
    "333333": {
        "name": "Peer B", "entity": "1000000003", "ico": "33333333",
        "revenue": "80.00", "current_exp": "20.00", "capital_exp": "20.00",
        "debt": "100.00",
    },
    "444444": {
        "name": "Peer Low", "entity": "1000000004", "ico": "44444444",
        "revenue": "70.00", "current_exp": "15.00", "capital_exp": "15.00",
        "debt": "50.00",
    },
    "555555": {
        "name": "Peer High", "entity": "1000000005", "ico": "55555555",
        "revenue": "150.00", "current_exp": "50.00", "capital_exp": "50.00",
        "debt": "200.00",
    },
}
PEER_POPULATIONS = {
    "111111": {2019: 10000, 2020: 10000, 2021: 10000, 2022: 10000, 2023: 10000, 2024: 10000},
    "222222": {2019: 9000, 2020: 9000, 2021: 9000, 2022: 9000, 2023: 9000, 2024: 9000},
    "333333": {2019: 11000, 2020: 11000, 2021: 11000, 2023: 11000, 2024: 11000},
    "444444": {2019: 4800, 2020: 4900, 2021: 5200, 2022: 5400, 2023: 5600, 2024: 5800},
    "555555": {2019: 20000, 2020: 20000, 2021: 20000, 2022: 20000, 2023: 20000, 2024: 20000},
    "666666": {2019: 8000, 2020: 8000, 2021: 8000, 2022: 8000, 2023: 8000, 2024: 8000},
}


def build_peer_year_sources(root, year, profiles):
    period = f"{year}012"
    finm201_rows = []
    financing_rows = []
    summary_rows = []
    bank_rows = []
    event_210_rows = []
    event_211_rows = []
    rozv_rows = []
    for code, profile in sorted(profiles.items()):
        entity, ico = profile["entity"], profile["ico"]
        revenue = Decimal(profile["revenue"])
        current_exp = Decimal(profile["current_exp"])
        capital_exp = Decimal(profile["capital_exp"])
        total_exp = current_exp + capital_exp
        budget_balance = revenue - total_exp
        finm201_rows.extend(
            [
                ["051", "000100", period, entity, ico, "2", "0000", "1111",
                 revenue, revenue, revenue, ""],
                ["051", "000200", period, entity, ico, "3", "6111", "5141",
                 current_exp, current_exp, current_exp, ""],
                ["051", "000200", period, entity, ico, "3", "3111", "6121",
                 capital_exp, capital_exp, capital_exp, ""],
            ]
        )
        financing_rows.append(
            ["051", "000300", period, entity, ico, "8000",
             -budget_balance, -budget_balance, -budget_balance, ""]
        )
        for item in ("8112", "8114", "8122", "8124", "8212", "8214", "8222", "8224"):
            financing_rows.append(
                ["051", "000300", period, entity, ico, item, "0.00", "0.00", "0.00", ""]
            )
        summary = {
            "4010": revenue, "4020": Decimal("0"), "4030": Decimal("0"),
            "4040": Decimal("0"), "4050": revenue, "4060": Decimal("0"),
            "4200": revenue, "4210": current_exp, "4220": capital_exp,
            "4240": total_exp, "4250": Decimal("0"), "4430": total_exp,
            "4440": budget_balance, "4450": -budget_balance,
            "4460": Decimal("0"), "4470": -budget_balance,
        }
        for key, value in (profile.get("summary_overrides") or {}).items():
            if value is None:
                summary.pop(key, None)
            else:
                summary[key] = Decimal(str(value))
        for item, value in summary.items():
            text = f"{value:.2f}"
            summary_rows.append(
                ["051", "000400", period, entity, ico, item, text, text, text, ""]
            )
        bank = ["051", "000600", period, entity, ico, "6030", "40.00"]
        bank_rows.append(bank)
        bank_rows.append(["051", "000600", period, entity, ico, "6020", "40.00"])
        event_210_rows.append(
            ["051", "001010", period, entity, ico, "01", "6111", "1111",
             "0000", "", f"{revenue:.2f}"]
        )
        event_211_rows.append(
            ["051", "001010", period, entity, ico, "01", "6111", "5141",
             "0000", "", f"{current_exp:.2f}"]
        )
        assets = profile.get("assets", "1000.00")
        liabilities = profile.get("liabilities", "1000.00")
        rozv_rows.extend(
            [
                ["001", "000100", period, entity, ico, "AKTIVA", "0", assets],
                ["001", "000100", period, entity, ico, "PASIVA", "0", liabilities],
            ]
        )
        for index, account in enumerate(DEBT_ACCOUNTS):
            closing = profile["debt"] if account == "281" else "0.00"
            rozv_rows.append(
                ["001", "000100", period, entity, ico,
                 f"D.II.{index + 1}.", account, closing]
            )
        for index, account in enumerate(("231", "068", "236", "241", "244", "261"), 1):
            closing = "20.00" if account == "231" else "0.00"
            rozv_rows.append(
                ["001", "000100", period, entity, ico,
                 f"B.IV.{index}.", account, closing]
            )
    finm201 = csv_text(
        ["ZC_VYKAZ:ZC_VYKAZ", "ZC_VTAB:ZC_VTAB", "0FISCPER:0FISCPER",
         "ZC_UCJED:ZC_UCJED", "ZC_ICO:ZC_ICO", "0CI_TYPE:0CI_TYPE",
         "0FUNC_AREA:0FUNC_AREA", "ZCMMT_ITM:ZCMMT_ITM", "ZU_ROZSCH:ZU_ROZSCH",
         "ZU_ROZPZM:ZU_ROZPZM", "ZU_ROZKZ:ZU_ROZKZ", "ZC_FCOPY:ZC_FCOPY"],
        finm201_rows,
    )
    finm202 = csv_text(
        ["ZC_VYKAZ:ZC_VYKAZ", "ZC_VTAB:ZC_VTAB", "0FISCPER:0FISCPER",
         "ZC_UCJED:ZC_UCJED", "ZC_ICO:ZC_ICO", "ZC_POLVYK:ZC_POLVYK",
         "ZU_ROZSCH:ZU_ROZSCH", "ZU_ROZPZM:ZU_ROZPZM", "ZU_ROZKZ:ZU_ROZKZ",
         "ZC_FCOPY:ZC_FCOPY"],
        financing_rows,
    )
    finm203 = csv_text(
        ["ZC_VYKAZ:ZC_VYKAZ", "ZC_VTAB:ZC_VTAB", "0FISCPER:0FISCPER",
         "ZC_UCJED:ZC_UCJED", "ZC_ICO:ZC_ICO", "ZC_POLVYK:ZC_POLVYK",
         "ZU_ROZSCH:ZU_ROZSCH", "ZU_ROZPZM:ZU_ROZPZM", "ZU_ROZKZ:ZU_ROZKZ",
         "ZC_FCOPY:ZC_FCOPY"],
        summary_rows,
    )
    finm204 = csv_text(
        ["ZC_VYKAZ:ZC_VYKAZ", "ZC_VTAB:ZC_VTAB", "0FISCPER:0FISCPER",
         "ZC_UCJED:ZC_UCJED", "ZC_ICO:ZC_ICO", "ZC_BUCE:ZC_BUCE", "ZU_AKTZ:ZU_AKTZ"],
        bank_rows,
    )
    event_header = [
        "ZC_VYKAZ:ZC_VYKAZ", "ZC_VTAB:ZC_VTAB", "0FISCPER:0FISCPER",
        "ZC_UCJED:ZC_UCJED", "ZC_ICO:ZC_ICO", "ZC_MIMUD:ZC_MIMUD",
        "0FUNC_AREA:0FUNC_AREA", "ZCMMT_ITM:ZCMMT_ITM", "ZC_NASTRJ:ZC_NASTRJ",
        "ZC_ZDROJ:ZC_ZDROJ", "ZU_ROZKZM:ZU_ROZKZM",
    ]
    finm210 = csv_text(event_header, event_210_rows)
    finm211 = csv_text(event_header, event_211_rows)
    rozv = csv_text(
        ["ZC_VYKAZ:ZC_VYKAZ", "ZC_VTAB:ZC_VTAB", "0FISCPER:0FISCPER",
         "ZC_UCJED:ZC_UCJED", "ZC_ICO:ZC_ICO", "ZC_POLVYK:ZC_POLVYK",
         "ZSYN_UCET:ZC_SYNUC", "ZU_AONET:ZU_AONET"],
        rozv_rows,
    )
    folder = root / "sources"
    folder.mkdir(parents=True, exist_ok=True)
    finm_path = write_zip(
        folder / f"finm-{year}.zip",
        {
            f"FINM201_{period}.csv": finm201,
            f"FINM202_{period}.csv": finm202,
            f"FINM203_{period}.csv": finm203,
            f"FINM204_{period}.csv": finm204,
            f"FINM210_{period}.csv": finm210,
            f"FINM211_{period}.csv": finm211,
        },
    )
    rozv_path = write_zip(folder / f"rozv-{year}.zip", {f"ROZV_{period}.csv": rozv})
    return finm_path, rozv_path


@pytest.fixture
def peer_sources(sources, tmp_path):
    root = tmp_path / "peer_fixture"
    root.mkdir()
    territories = root / "territories.csv"
    territories.write_text(
        "koduzemi,obec,platiod,platido,okres,soorp\n"
        + "\n".join(
            f"{code},{profile['name']},2000,9999,Okres Test,ORP Test"
            for code, profile in sorted(PEER_PROFILES.items())
        )
        + "\n666666,Peer Missing,2000,9999,Okres Test,ORP Test\n",
        encoding="utf-8",
    )
    population = root / "population.csv"
    with population.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            ["Ukazatel", "IndicatorType", "Pohlaví", "POHL2", "Roky", "CasR",
             "Všechna území", "UZ01234596C", "Hodnota"]
        )
        for code, by_year in sorted(PEER_POPULATIONS.items()):
            for year, value in sorted(by_year.items()):
                writer.writerow(
                    ["Počet obyvatel k 31. 12. (koncový stav)", "2406K2", "Celkem",
                     "0", year, year, PEER_PROFILES.get(code, {}).get("name", code),
                     code, value]
                )
    ucjed_rows = [
        {
            "druhuj_id": "4", "zuj_id": code, "ico": profile["ico"],
            "csuis_ucjed_id": profile["entity"], "start_date": "2010-01-01",
            "end_date": "9999-12-31", "pocob": "0", "nazev": profile["name"],
        }
        for code, profile in sorted(PEER_PROFILES.items())
    ]
    ucjed = root / "ucjed.xml"
    ucjed.write_text(
        xml_rows("ciselnik_UCJED_export_20260101", ucjed_rows), encoding="utf-8"
    )
    paths = {
        "municipal_territories": territories,
        "monitor_ucjed": ucjed,
        "monitor_paragraf": sources["monitor_paragraf"],
        "csu_cpi": sources["csu_cpi"],
        "csu_population": population,
    }
    for year in YEARS:
        finm_path, rozv_path = build_peer_year_sources(root, year, PEER_PROFILES)
        paths[f"monitor_finm_{year}"] = finm_path
        paths[f"monitor_rozv_{year}"] = rozv_path
    return paths


def _peer_row(rows, year, cohort, metric):
    return next(
        row for row in rows
        if row["year"] == str(year) and row["cohort"] == cohort and row["metric"] == metric
    )


def test_peer_selection_fixed_dynamic_and_explicit(peer_sources, tmp_path, monkeypatch):
    load_calls = []
    real_load = finance_ingest.load_archive

    def counting_load(db, path, family, year):
        load_calls.append((family, year))
        return real_load(db, path, family, year)

    monkeypatch.setattr(finance_ingest, "load_archive", counting_load)
    monkeypatch.setattr(finance, "acquire", fake_acquire_from(peer_sources))
    kwargs = run_kwargs(tmp_path, peers="auto")
    result, reused = finance.run("Testov", **kwargs)
    assert not reused
    assert result["state"] == "complete_with_limitations"
    folder = kwargs["out"] / result["result_directory"]
    for filename in (
        "peer_members.csv",
        "peer_annual.csv",
        "peer_comparison.csv",
        "peer_period_summary.csv",
        "peer_validation.csv",
    ):
        assert (folder / filename).is_file(), filename
    # Shared national archives are loaded once per year and family, not per peer.
    assert len(load_calls) == len(YEARS) * 2
    assert len(set(load_calls)) == len(load_calls)
    validation = json.loads((folder / "validation.json").read_text(encoding="utf-8"))
    peer_validation = validation["peer_comparison"]
    assert peer_validation["mode"] == "auto"
    assert peer_validation["method"] == "adaptive_size_band"
    assert peer_validation["population_band"] == [5000, 15000]
    assert peer_validation["band_source"] == "adaptive"
    assert peer_validation["focus_population"] == 10000
    assert peer_validation["focus_reference_date"] == "2019-12-31"
    assert peer_validation["band_rule"]["id"] == "multiplicative_50_150_v1"
    assert peer_validation["baseline_year"] == 2019
    assert peer_validation["primary_cohort"] == "fixed"
    assert peer_validation["selected_peer_codes"] == ["222222", "333333", "444444", "666666"]
    # 444444 enters the dynamic cohort only after crossing 5000; 666666 has no entity.
    assert peer_validation["cohort_counts_by_year"]["fixed"]["2024"] == 3
    assert peer_validation["cohort_counts_by_year"]["dynamic"]["2020"] == 3
    assert peer_validation["cohort_counts_by_year"]["dynamic"]["2021"] == 4
    assert peer_validation["peer_year_status_counts"]["missing_accounting_entity"] == 5
    assert peer_validation["peer_year_status_counts"]["processed"] == 15
    assert peer_validation["coverage_status"] == "limited_coverage"
    assert "peer_comparison_limited_coverage" in validation["limitations"]
    assert "peer_comparison_limited_coverage" in {
        issue["check"] for issue in validation["issues"]
    }
    with (folder / "peer_members.csv").open(encoding="utf-8", newline="") as stream:
        members = list(csv.DictReader(stream))
    assert {
        row["municipality_code"] for row in members if row["cohort"] == "fixed"
    } == {"222222", "333333", "666666"}
    assert "444444" in {
        row["municipality_code"] for row in members if row["cohort"] == "dynamic"
        and row["year"] == "2021"
    }
    assert "555555" not in {row["municipality_code"] for row in members}
    with (folder / "peer_comparison.csv").open(encoding="utf-8", newline="") as stream:
        comparison = list(csv.DictReader(stream))
    fixed_latest = _peer_row(
        comparison, 2024, "fixed", "total_revenue_per_capita_real"
    )
    assert fixed_latest["peer_count_eligible"] == "3"
    assert fixed_latest["peer_count_observed"] == "2"
    assert fixed_latest["peer_count_missing"] == "1"
    assert fixed_latest["peer_count_invalid"] == "0"
    assert fixed_latest["peer_count_no_financial_record"] == "1"
    assert float(fixed_latest["focus_value"]) == pytest.approx(0.01)
    # Missing population in 2022 makes Peer B's per-capita indicator missing but not ratios.
    fixed_2022 = _peer_row(
        comparison, 2022, "fixed", "total_revenue_per_capita_real"
    )
    assert fixed_2022["peer_count_eligible"] == "3"
    assert fixed_2022["peer_count_observed"] == "1"
    assert fixed_2022["peer_count_invalid"] == "0"
    assert fixed_2022["peer_count_metric_missing"] == "1"
    assert fixed_2022["peer_count_no_financial_record"] == "1"
    fixed_margin_2022 = _peer_row(comparison, 2022, "fixed", "operating_margin_pct")
    assert fixed_margin_2022["peer_count_metric_missing"] == "0"
    dynamic_latest = _peer_row(
        comparison, 2024, "dynamic", "total_revenue_per_capita_real"
    )
    assert dynamic_latest["peer_count_eligible"] == "4"
    assert dynamic_latest["peer_count_observed"] == "3"
    with (folder / "peer_period_summary.csv").open(
        encoding="utf-8", newline=""
    ) as stream:
        period_rows = list(csv.DictReader(stream))
    fixed_period = next(
        row for row in period_rows
        if row["cohort"] == "fixed" and row["metric"] == "total_revenue_per_capita_real"
    )
    assert fixed_period["years_required"] == "5"
    assert fixed_period["focus_years_observed"] == "5"
    assert fixed_period["peer_count_eligible"] == "3"
    assert fixed_period["peer_count_observed"] == "1"
    assert fixed_period["requested_start_year"] == "2020"
    assert fixed_period["requested_end_year"] == "2024"
    assert fixed_period["years_included"] == "2020;2021;2022;2023;2024"
    assert fixed_period["years_contiguous"] == "True"
    assert fixed_period["peer_count_invalid"] == "0"
    with (folder / "peer_validation.csv").open(encoding="utf-8", newline="") as stream:
        peer_validation_rows = list(csv.DictReader(stream))
    missing_rows = [
        row for row in peer_validation_rows
        if row["municipality_code"] == "666666"
    ]
    assert len(missing_rows) == len(YEARS)
    assert {row["financial_year_status"] for row in missing_rows} == {
        "missing_accounting_entity"
    }
    assert {row["validation_status"] for row in missing_rows} == {"not_available"}
    evidence = json.loads((folder / "evidence.json").read_text(encoding="utf-8"))
    assert evidence["peer_comparison"]["mode"] == "auto"
    assert evidence["peer_comparison"]["coverage_status"] == "limited_coverage"
    assert evidence["peer_comparison"]["selection_dependencies"][
        "automatic_selection_sources"
    ] == ["municipal_territories", "csu_population", "monitor_ucjed"]
    assert any(item["id"].startswith("FIN-PEER-MEDIAN-FIXED-") for item in evidence["findings"])
    assert any(item["id"].startswith("FIN-PEER-RANK-FIXED-") for item in evidence["findings"])
    findings_by_id = {item["id"]: item for item in evidence["findings"]}
    margin = findings_by_id["FIN-PEER-MEDIAN-FIXED-OPERATING-MARGIN-PCT-2024"]
    assert margin["direct_source_ids"] == ["monitor_finm_2024"]
    assert margin["selection_source_ids"] == [
        "municipal_territories", "csu_population", "monitor_ucjed"
    ]
    assert margin["source_ids"] == [
        "monitor_finm_2024", "municipal_territories", "csu_population", "monitor_ucjed"
    ]
    assert margin["membership_reference"] == {
        "file": "peer_members.csv", "cohort": "fixed", "year": 2024
    }
    assert margin["selection_reference"] == {
        "file": "validation.json", "field": "peer_comparison"
    }
    assert margin["coverage_status"] == "limited_coverage"
    per_capita = findings_by_id[
        "FIN-PEER-MEDIAN-FIXED-TOTAL-REVENUE-PER-CAPITA-REAL-2024"
    ]
    assert per_capita["direct_source_ids"] == [
        "monitor_finm_2024", "csu_population", "csu_cpi"
    ]
    assert per_capita["selection_source_ids"] == [
        "municipal_territories", "csu_population", "monitor_ucjed"
    ]
    assert per_capita["source_ids"] == [
        "monitor_finm_2024", "csu_population", "csu_cpi",
        "municipal_territories", "monitor_ucjed"
    ]
    period_evidence = findings_by_id[
        "FIN-PEER-PERIOD-MEDIAN-2020-2024-TOTAL-REVENUE-PER-CAPITA-REAL"
    ]
    assert period_evidence["direct_source_ids"] == [
        *[f"monitor_finm_{year}" for year in YEARS], "csu_population", "csu_cpi"
    ]
    assert period_evidence["selection_source_ids"] == [
        "municipal_territories", "csu_population", "monitor_ucjed"
    ]
    assert period_evidence["membership_reference"] == {
        "file": "peer_members.csv",
        "cohort": "fixed",
        "requested_start_year": 2020,
        "requested_end_year": 2024,
        "years_included": "2020;2021;2022;2023;2024",
    }
    identity = json.loads((folder / "run_identity.json").read_text(encoding="utf-8"))
    resolved = identity["request"]["peer_comparison"]
    assert resolved["method"] == "adaptive_size_band"
    assert resolved["focus_population"] == 10000
    assert resolved["population_band"] == [5000, 15000]
    assert resolved["selected_peer_codes"] == ["222222", "333333", "444444", "666666"]
    assert resolved["cohorts"]["fixed"]["2024"] == ["222222", "333333", "666666"]
    report = (folder / "report.md").read_text(encoding="utf-8")
    assert "Srovnání s vybranými obcemi" in report
    assert "Automatický adaptivní výběr" in report
    assert "multiplicative_50_150_v1" in report
    assert "Krytí srovnání je omezené" in report
    assert "Medián peers" in report
    # Offline replay from the same verified outputs reuses the peer checkpoint.
    _, reused = finance.run("Testov", offline=True, **kwargs)
    assert reused
    # Explicit peer list replaces automatic selection.
    explicit_kwargs = run_kwargs(
        tmp_path / "explicit", peers=["222222", "333333", "444444"]
    )
    explicit_result, _ = finance.run("Testov", **explicit_kwargs)
    assert explicit_result["state"] == "complete_with_limitations"
    explicit_folder = explicit_kwargs["out"] / explicit_result["result_directory"]
    explicit_validation = json.loads(
        (explicit_folder / "validation.json").read_text(encoding="utf-8")
    )
    explicit_peer = explicit_validation["peer_comparison"]
    assert explicit_peer["mode"] == "explicit"
    assert explicit_peer["method"] == "explicit_list"
    assert explicit_peer["selected_peer_codes"] == ["222222", "333333", "444444"]
    with (explicit_folder / "peer_validation.csv").open(
        encoding="utf-8", newline=""
    ) as stream:
        explicit_rows = list(csv.DictReader(stream))
    assert {row["municipality_code"] for row in explicit_rows} == {
        "222222", "333333", "444444"
    }
    assert all(row["financial_year_status"] == "processed" for row in explicit_rows)
    explicit_evidence = json.loads(
        (explicit_folder / "evidence.json").read_text(encoding="utf-8")
    )
    explicit_findings = {item["id"]: item for item in explicit_evidence["findings"]}
    explicit_ratio = explicit_findings[
        "FIN-PEER-MEDIAN-EXPLICIT-OPERATING-MARGIN-PCT-2024"
    ]
    assert explicit_ratio["direct_source_ids"] == ["monitor_finm_2024"]
    assert explicit_ratio["selection_source_ids"] == [
        "municipal_territories", "monitor_ucjed"
    ]
    assert explicit_ratio["selection_mode"] == "explicit"
    explicit_per_capita = explicit_findings[
        "FIN-PEER-MEDIAN-EXPLICIT-TOTAL-REVENUE-PER-CAPITA-REAL-2024"
    ]
    assert explicit_per_capita["direct_source_ids"] == [
        "monitor_finm_2024", "csu_population", "csu_cpi"
    ]
    assert explicit_per_capita["selection_source_ids"] == [
        "municipal_territories", "monitor_ucjed"
    ]
    assert explicit_evidence["peer_comparison"]["selection_dependencies"][
        "explicit_selection_sources"
    ] == ["municipal_territories", "monitor_ucjed"]
    explicit_period = explicit_findings[
        "FIN-PEER-PERIOD-MEDIAN-2020-2024-OPERATING-MARGIN-PCT"
    ]
    assert explicit_period["direct_source_ids"] == [
        *[f"monitor_finm_{year}" for year in YEARS]
    ]
    assert explicit_period["selection_source_ids"] == [
        "municipal_territories", "monitor_ucjed"
    ]
    assert explicit_period["membership_reference"]["years_included"] == (
        "2020;2021;2022;2023;2024"
    )


def test_peer_cli_options_and_invalid_explicit_peer(peer_sources, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(finance, "acquire", fake_acquire_from(peer_sources))
    out = tmp_path / "cli-run"
    assert cli_main([
        "finance", "Testov", "--from", "2020", "--through", "2024",
        "--out", str(out), "--cache", str(tmp_path / "cache"),
        "--peers", "222222,333333", "--peer-min", "5000", "--peer-max", "15000",
    ]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["state"] == "complete_with_limitations"
    folder = out / output["result_directory"]
    validation = json.loads((folder / "validation.json").read_text(encoding="utf-8"))
    assert validation["peer_comparison"]["mode"] == "explicit"
    assert validation["peer_comparison"]["selected_peer_codes"] == ["222222", "333333"]
    with pytest.raises(ValueError, match="Unknown peer municipality code"):
        finance.run(
            "Testov", **run_kwargs(tmp_path / "bad-peer", peers=["999999"])
        )
    with pytest.raises(ValueError, match="must not include the focus"):
        finance.run(
            "Testov", **run_kwargs(tmp_path / "bad-focus", peers=["111111"])
        )
    with pytest.raises(ValueError, match="minimum below maximum"):
        finance.run(
            "Testov", peer_min=15000, peer_max=5000,
            **run_kwargs(tmp_path / "bad-band", peers="auto"),
        )


def _selection_population(codes, values, baseline=2019, last=2024):
    return {
        code: {year: values[code] for year in range(baseline, last + 1)}
        for code in codes
    }


def _selection_directory(codes):
    return {
        code: {
            "code": code,
            "name": f"Obec {code}",
            "district": "Okres",
            "orp_name": "ORP",
            "years": list(range(2019, 2025)),
        }
        for code in codes
    }


def test_adaptive_population_band_sizes_missing_focus_and_overrides():
    def select(focus, peers, **kwargs):
        values = {focus: peers["focus"], **{code: value for code, value in peers["peers"].items()}}
        directory = _selection_directory(values)
        table = _selection_population(values, values)
        return finance_peers.select_peers(
            table,
            directory,
            focus,
            2020,
            2024,
            mode="auto",
            **kwargs,
        )

    village = select(
        "100001",
        {
            "focus": 800,
            "peers": {
                "100002": 900,
                "100003": 10000,
                "100004": 400,
                "100005": 399,
                "100006": 1200,
                "100007": 1201,
            },
        },
    )
    assert village["population_band"] == [400, 1200]
    assert village["selected_peers"] if "selected_peers" in village else village["peer_codes"] == [
        "100002", "100004", "100006"
    ]
    assert village["method"] == "adaptive_size_band"
    assert village["band_rule"]["id"] == "multiplicative_50_150_v1"
    assert village["focus_population"] == 800
    assert village["focus_reference_date"] == "2019-12-31"
    town = select(
        "200001",
        {
            "focus": 10000,
            "peers": {
                "200002": 5000,
                "200003": 15000,
                "200004": 4999,
                "200005": 15001,
            },
        },
    )
    assert town["population_band"] == [5000, 15000]
    assert town["peer_codes"] == ["200002", "200003"]
    city = select(
        "300001",
        {
            "focus": 100000,
            "peers": {
                "300002": 50000,
                "300003": 150000,
                "300004": 49999,
                "300005": 150001,
            },
        },
    )
    assert city["population_band"] == [50000, 150000]
    assert city["peer_codes"] == ["300002", "300003"]
    missing = select(
        "400001",
        {"focus": 800, "peers": {"400002": 900}},
    )
    # Focus baseline missing from population table.
    values = {"400001": 800, "400002": 900}
    directory = _selection_directory(values)
    table = _selection_population(values, values)
    table["400001"].pop(2019)
    missing = finance_peers.select_peers(
        table, directory, "400001", 2020, 2024, mode="auto"
    )
    assert missing["selection_status"] == "unavailable_missing_focus_population"
    assert missing["population_band"] is None
    assert missing["peer_codes"] == []
    assert missing["fallback"] is None
    assert "no fallback band" in missing["notes"][0].lower()
    too_few = select("500001", {"focus": 800, "peers": {"500002": 10000}})
    assert too_few["population_band"] == [400, 1200]
    assert too_few["peer_codes"] == []
    assert too_few["selection_status"] == "ok"
    override = select(
        "600001",
        {"focus": 800, "peers": {"600002": 900, "600003": 10000}},
        low=9000,
        high=11000,
    )
    assert override["population_band"] == [9000, 11000]
    assert override["band_source"] == "user"
    assert override["method"] == "user_size_band"
    assert override["band_rule"]["id"] == "user_supplied"
    assert override["peer_codes"] == ["600003"]


def test_missing_focus_population_prevents_peer_selection_in_full_run(
    peer_sources, tmp_path, monkeypatch
):
    original = peer_sources["csu_population"]
    with original.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    filtered = [
        row for row in rows
        if not (row["UZ01234596C"] == "111111" and row["CasR"] == "2019")
    ]
    population = tmp_path / "population-no-focus-baseline.csv"
    with population.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(filtered)
    paths = {**peer_sources, "csu_population": population}
    monkeypatch.setattr(finance, "acquire", fake_acquire_from(paths))
    kwargs = run_kwargs(tmp_path, peers="auto")
    result, _ = finance.run("Testov", **kwargs)
    assert result["state"] == "complete_with_limitations"
    folder = kwargs["out"] / result["result_directory"]
    validation = json.loads((folder / "validation.json").read_text(encoding="utf-8"))
    peer = validation["peer_comparison"]
    assert peer["selection_status"] == "unavailable_missing_focus_population"
    assert peer["population_band"] is None
    assert peer["focus_population"] is None
    assert peer["selected_peer_count"] == 0
    assert peer["coverage_status"] == "unavailable"
    assert peer["fallback"] is None
    assert any(
        issue["check"] == "peer_selection_unavailable_missing_focus_population"
        for issue in validation["issues"]
    )
    assert "peer_comparison_unavailable" in validation["limitations"]
    report = (folder / "report.md").read_text(encoding="utf-8")
    assert "Srovnávací soubor není dostupný" in report
    assert "náhradní" in report


def _custom_2024_paths(peer_sources, tmp_path, profiles, mutate_finm=None, mutate_rozv=None):
    root = tmp_path / "custom_year"
    root.mkdir(exist_ok=True)
    finm, rozv = build_peer_year_sources(root, 2024, profiles)
    if mutate_finm is not None:
        mutated = root / "finm-mutated.zip"
        rewrite_member(finm, mutated, "FINM201_", mutate_finm)
        finm = mutated
    if mutate_rozv is not None:
        mutated = root / "rozv-mutated.zip"
        rewrite_member(rozv, mutated, "ROZV_", mutate_rozv)
        rozv = mutated
    return {
        **peer_sources,
        "monitor_finm_2024": finm,
        "monitor_rozv_2024": rozv,
    }


def _append_duplicate_entity_line(content, entity):
    lines = content.decode("utf-8").splitlines()
    target = next(line for line in lines[1:] if line.split(";")[3] == entity)
    return ("\n".join([*lines, target]) + "\n").encode("utf-8")


def test_peer_accounting_validation_excludes_invalid_peers_and_discloses_limits(
    peer_sources, tmp_path, monkeypatch
):
    profiles = {
        code: dict(profile)
        for code, profile in PEER_PROFILES.items()
        if code in {"111111", "222222", "333333", "444444", "555555"}
    }
    profiles["222222"]["summary_overrides"] = {"4440": "999.00"}
    profiles["333333"]["assets"] = "1000.00"
    profiles["333333"]["liabilities"] = "900.00"
    profiles["555555"]["summary_overrides"] = {"4240": None}
    paths = _custom_2024_paths(peer_sources, tmp_path, profiles)
    monkeypatch.setattr(finance, "acquire", fake_acquire_from(paths))
    kwargs = run_kwargs(
        tmp_path,
        peers=["222222", "333333", "444444", "555555"],
    )
    result, _ = finance.run("Testov", **kwargs)
    assert result["state"] == "complete_with_limitations"
    folder = kwargs["out"] / result["result_directory"]
    validation = json.loads((folder / "validation.json").read_text(encoding="utf-8"))
    peer = validation["peer_comparison"]
    assert peer["invalid_peer_years"] == [
        {"year": 2024, "municipality_code": "222222"},
        {"year": 2024, "municipality_code": "333333"},
    ]
    assert peer["peer_year_status_counts"]["accounting_validation_failed"] == 2
    assert peer["peer_year_status_counts"]["processed"] == 18
    assert peer["peer_validation_status_counts"]["invalid"] == 2
    assert peer["peer_validation_status_counts"]["validated_with_limitations"] == 1
    assert peer["coverage_status"] == "limited_coverage"
    assert any(
        issue["check"] == "peer_accounting_validation_failed" and issue["count"] == 2
        for issue in validation["issues"]
    )
    assert "peer_validation_failed_years" in validation["limitations"]
    comparison = list(csv.DictReader(open(folder / "peer_comparison.csv")))
    row = _peer_row(comparison, 2024, "explicit", "total_revenue_per_capita_real")
    assert row["peer_count_eligible"] == "4"
    assert row["peer_count_observed"] == "2"
    assert row["peer_count_invalid"] == "2"
    assert row["peer_count_no_financial_record"] == "0"
    assert row["peer_count_metric_missing"] == "0"
    assert row["peer_count_missing"] == "2"
    peer_validation = list(csv.DictReader(open(folder / "peer_validation.csv")))
    by_code = {
        row["municipality_code"]: row
        for row in peer_validation
        if row["year"] == "2024"
    }
    assert by_code["222222"]["financial_year_status"] == "accounting_validation_failed"
    assert by_code["222222"]["validation_status"] == "invalid"
    assert "budget_balance" in by_code["222222"]["financial_year_reason"]
    assert int(by_code["222222"]["audit_failed"]) >= 1
    assert by_code["333333"]["financial_year_status"] == "accounting_validation_failed"
    assert "balance_sheet_assets_liabilities" in by_code["333333"][
        "financial_year_reason"
    ]
    assert by_code["444444"]["financial_year_status"] == "processed"
    assert by_code["444444"]["validation_status"] == "validated"
    assert by_code["555555"]["financial_year_status"] == "processed"
    assert by_code["555555"]["validation_status"] == "validated_with_limitations"
    assert "skipped_checks" in by_code["555555"]["validation_reason"]
    assert int(by_code["555555"]["audit_skipped"]) > 0
    assert int(by_code["555555"]["audit_failed"]) == 0
    with (folder / "peer_annual.csv").open(encoding="utf-8", newline="") as stream:
        peer_annual = list(csv.DictReader(stream))
    assert not any(
        row["municipality_code"] in {"222222", "333333"} and row["year"] == "2024"
        for row in peer_annual
    )
    assert any(
        row["municipality_code"] == "555555"
        and row["year"] == "2024"
        and row["budget_stage"] == "actual"
        for row in peer_annual
    )
    report = (folder / "report.md").read_text(encoding="utf-8")
    assert "2 nevalidních" in report
    assert "Krytí srovnání je omezené" in report


def test_peer_local_financial_and_balance_sheet_failures_are_isolated(
    peer_sources, tmp_path, monkeypatch
):
    profiles = {
        code: dict(profile)
        for code, profile in PEER_PROFILES.items()
        if code in {"111111", "222222", "333333", "444444"}
    }
    paths = _custom_2024_paths(
        peer_sources,
        tmp_path,
        profiles,
        mutate_finm=lambda content: _append_duplicate_entity_line(
            content, profiles["333333"]["entity"]
        ),
        mutate_rozv=lambda content: _append_duplicate_entity_line(
            content, profiles["444444"]["entity"]
        ),
    )
    monkeypatch.setattr(finance, "acquire", fake_acquire_from(paths))
    kwargs = run_kwargs(tmp_path, peers=["222222", "333333", "444444"])
    result, _ = finance.run("Testov", **kwargs)
    assert result["state"] == "complete_with_limitations"
    folder = kwargs["out"] / result["result_directory"]
    validation = json.loads((folder / "validation.json").read_text(encoding="utf-8"))
    assert 2024 in validation["years_processed"]
    assert all(
        item["municipality_code"] == "111111"
        for item in validation["discrepancies"]
    )
    with (folder / "annual.csv").open(encoding="utf-8", newline="") as stream:
        annual = list(csv.DictReader(stream))
    focus_2024 = next(
        row for row in annual
        if row["year"] == "2024" and row["budget_stage"] == "actual"
    )
    assert focus_2024["total_revenue_czk_nominal"] == "100.00"
    assert focus_2024["debt_balance_czk_nominal"] == "250.00"
    assert focus_2024["debt_balance_status"] == "complete"
    with (folder / "peer_annual.csv").open(encoding="utf-8", newline="") as stream:
        peer_annual = list(csv.DictReader(stream))
    peers_2024 = {
        row["municipality_code"]: row
        for row in peer_annual
        if row["year"] == "2024" and row["budget_stage"] == "actual"
    }
    assert set(peers_2024) == {"222222", "444444"}
    assert peers_2024["222222"]["debt_balance_czk_nominal"] == "0.00"
    assert peers_2024["222222"]["debt_balance_status"] == "complete_zero_debt"
    assert peers_2024["444444"]["total_revenue_czk_nominal"] == "70.00"
    assert peers_2024["444444"]["debt_balance_czk_nominal"] == ""
    assert peers_2024["444444"]["debt_balance_status"] == "unavailable"
    peer_validation = list(csv.DictReader(open(folder / "peer_validation.csv")))
    by_code = {
        row["municipality_code"]: row
        for row in peer_validation
        if row["year"] == "2024"
    }
    assert by_code["333333"]["financial_year_status"] == "invalid_financial_record"
    assert by_code["333333"]["validation_status"] == "invalid"
    assert "Conflicting rows" in by_code["333333"]["financial_year_reason"]
    assert by_code["444444"]["financial_year_status"] == "processed"
    assert by_code["444444"]["validation_status"] == "validated_with_limitations"
    assert "balance_sheet_rejected" in by_code["444444"]["validation_reason"]
    assert by_code["222222"]["validation_status"] == "validated"
    comparison = list(csv.DictReader(open(folder / "peer_comparison.csv")))
    revenue_row = _peer_row(
        comparison, 2024, "explicit", "total_revenue_per_capita_real"
    )
    assert revenue_row["peer_count_eligible"] == "3"
    assert revenue_row["peer_count_observed"] == "2"
    assert revenue_row["peer_count_invalid"] == "1"
    assert revenue_row["peer_count_metric_missing"] == "0"
    debt_row = _peer_row(comparison, 2024, "explicit", "debt_pct_current_revenue")
    assert debt_row["peer_count_eligible"] == "3"
    assert debt_row["peer_count_observed"] == "1"
    assert debt_row["peer_count_invalid"] == "1"
    assert debt_row["peer_count_metric_missing"] == "1"
    assert debt_row["peer_count_missing"] == "2"


def test_peer_coverage_unavailable_zero_peers_and_all_peers_missing(
    sources, peer_sources, tmp_path, monkeypatch
):
    monkeypatch.setattr(finance, "acquire", fake_acquire_from(sources))
    zero_kwargs = run_kwargs(tmp_path / "zero", peers="auto")
    zero_result, _ = finance.run("Testov", **zero_kwargs)
    assert zero_result["state"] == "complete_with_limitations"
    zero_folder = zero_kwargs["out"] / zero_result["result_directory"]
    zero_validation = json.loads(
        (zero_folder / "validation.json").read_text(encoding="utf-8")
    )
    zero_peer = zero_validation["peer_comparison"]
    assert zero_peer["selected_peer_count"] == 0
    assert zero_peer["coverage_status"] == "unavailable"
    assert any(
        issue["check"] == "peer_comparison_unavailable"
        for issue in zero_validation["issues"]
    )
    assert "peer_comparison_unavailable" in zero_validation["limitations"]
    zero_report = (zero_folder / "report.md").read_text(encoding="utf-8")
    assert "Srovnávací soubor není dostupný" in zero_report

    ucjed = tmp_path / "ucjed-focus-only.xml"
    ucjed.write_text(
        xml_rows(
            "ciselnik_UCJED_export_20260101",
            [
                {
                    "druhuj_id": "4", "zuj_id": "111111",
                    "ico": PEER_PROFILES["111111"]["ico"],
                    "csuis_ucjed_id": PEER_PROFILES["111111"]["entity"],
                    "start_date": "2010-01-01", "end_date": "9999-12-31",
                    "pocob": "0", "nazev": "Testov",
                }
            ],
        ),
        encoding="utf-8",
    )
    missing_paths = {**peer_sources, "monitor_ucjed": ucjed}
    monkeypatch.setattr(finance, "acquire", fake_acquire_from(missing_paths))
    missing_kwargs = run_kwargs(
        tmp_path / "missing", peers=["222222", "333333"]
    )
    missing_result, _ = finance.run("Testov", **missing_kwargs)
    assert missing_result["state"] == "complete_with_limitations"
    missing_folder = missing_kwargs["out"] / missing_result["result_directory"]
    missing_validation = json.loads(
        (missing_folder / "validation.json").read_text(encoding="utf-8")
    )
    missing_peer = missing_validation["peer_comparison"]
    assert missing_peer["coverage_status"] == "unavailable"
    assert missing_peer["peer_year_status_counts"]["missing_accounting_entity"] == 10
    assert missing_peer["peer_years_processed"] == 0
    assert any(
        issue["check"] == "peer_comparison_unavailable"
        for issue in missing_validation["issues"]
    )
    missing_comparison = list(csv.DictReader(open(missing_folder / "peer_comparison.csv")))
    for row in missing_comparison:
        assert row["peer_count_eligible"] == "2"
        assert row["peer_count_observed"] == "0"
        assert row["peer_count_no_financial_record"] == "2"
        assert row["peer_count_invalid"] == "0"
        assert row["peer_count_missing"] == "2"
    assert "Srovnávací soubor není dostupný" in (
        missing_folder / "report.md"
    ).read_text(encoding="utf-8")


def test_peer_middle_year_gap_labels_included_years(
    peer_sources, tmp_path, monkeypatch
):
    paths = {
        name: path
        for name, path in peer_sources.items()
        if name != "monitor_finm_2022"
    }
    monkeypatch.setattr(finance, "acquire", fake_acquire_from(paths))
    kwargs = run_kwargs(tmp_path, peers=["222222", "333333"])
    result, _ = finance.run("Testov", **kwargs)
    assert result["state"] == "complete_with_limitations"
    folder = kwargs["out"] / result["result_directory"]
    validation = json.loads((folder / "validation.json").read_text(encoding="utf-8"))
    assert validation["years_processed"] == [2020, 2021, 2023, 2024]
    peer = validation["peer_comparison"]
    assert peer["requested_years"] == [2020, 2021, 2022, 2023, 2024]
    assert peer["comparable_years"] == [2020, 2021, 2023, 2024]
    assert peer["comparable_year_gaps"] == [2022]
    assert peer["years_contiguous"] is False
    assert peer["coverage_status"] == "limited_coverage"
    assert any(
        issue["check"] == "peer_comparable_year_gaps"
        and issue["missing_years"] == [2022]
        for issue in validation["issues"]
    )
    assert "peer_comparable_year_gaps" in validation["limitations"]
    period_rows = list(csv.DictReader(open(folder / "peer_period_summary.csv")))
    assert period_rows
    for row in period_rows:
        assert row["requested_start_year"] == "2020"
        assert row["requested_end_year"] == "2024"
        assert row["start_year"] == "2020"
        assert row["end_year"] == "2024"
        assert row["years_included"] == "2020;2021;2023;2024"
        assert row["years_contiguous"] == "False"
    validation_rows = list(csv.DictReader(open(folder / "peer_validation.csv")))
    gap_rows = [row for row in validation_rows if row["year"] == "2022"]
    assert len(gap_rows) == 2
    assert {row["financial_year_status"] for row in gap_rows} == {
        "comparable_year_unavailable"
    }
    assert {row["financial_year_reason"] for row in gap_rows} == {
        "financial_source_unavailable"
    }
    report = (folder / "report.md").read_text(encoding="utf-8")
    assert "chybějící roky 2022" in report
    assert "2020, 2021, 2023, 2024" in report
    assert "years_included" in report


def _functional_row(year, function, spending, value, stage="actual", per_capita=None):
    return {
        "year": year,
        "function": function,
        "expenditure_type": spending,
        "budget_stage": stage,
        "recorded_source_lines": 1,
        "czk_nominal": None if value is None else Decimal(str(value)),
        "czk_2025_per_capita": per_capita,
        "classification_version": "1.1.0",
    }


def _reconciliation(year, status="reconciled", unmapped=0, kind="total"):
    return {
        "year": year,
        "budget_stage": "actual",
        "expenditure_type": kind,
        "status": status,
        "unmapped_source_lines": unmapped,
        "mapped_total_czk": 30.0,
        "excluded_total_czk": 5.0,
        "unmapped_total_czk": 0.0,
    }


def _reconciled_year(year, **override):
    """Current, capital and total reconciliations; override one type's status."""
    return [
        _reconciliation(year, kind=kind, status=override.get(kind, "reconciled"))
        for kind in ("current", "capital", "total")
    ]


def test_functional_evidence_requires_reconciled_years_and_keeps_missing_absent():
    rows = [
        _functional_row(2024, "education", "current", 10, per_capita=Decimal("1")),
        _functional_row(2024, "education", "capital", 20, per_capita=Decimal("2")),
        _functional_row(2024, "transport", "current", None),
        _functional_row(2024, "transport", "capital", 0),
        _functional_row(2024, "education", "current", 99, stage="approved"),
        _functional_row(2023, "education", "current", 10),
        _functional_row(2023, "education", "capital", 20),
    ]
    annual = [
        {"year": 2024, "budget_stage": "actual", "total_expenditure_czk_nominal": Decimal("30")},
        {"year": 2023, "budget_stage": "actual", "total_expenditure_czk_nominal": Decimal("30")},
    ]
    findings = finance.functional_evidence(
        rows,
        _reconciled_year(2024) + _reconciled_year(2023, total="not_reconciled"),
        annual,
        2025,
        {"education": "Vzdělávání"},
    )
    ids = {finding["id"]: finding for finding in findings}
    # An unreconciled year publishes nothing.
    assert not any(identifier.endswith("-2023") for identifier in ids)
    assert ids["FIN-FUNCTION-EDUCATION-TOTAL-2024"]["value"] == 30.0
    assert ids["FIN-FUNCTION-EDUCATION-TOTAL-PER-CAPITA-REAL-2024"]["value"] == 3.0
    assert ids["FIN-FUNCTION-EDUCATION-CURRENT-2024"]["function_label_cs"] == "Vzdělávání"
    # Missing current value: no current finding and no total, but the observed zero stays.
    assert "FIN-FUNCTION-TRANSPORT-CURRENT-2024" not in ids
    assert "FIN-FUNCTION-TRANSPORT-TOTAL-2024" not in ids
    assert ids["FIN-FUNCTION-TRANSPORT-CAPITAL-2024"]["value"] == 0.0
    # Approved budgets never become function findings.
    assert ids["FIN-FUNCTION-EDUCATION-CURRENT-2024"]["value"] == 10.0
    # With an incomplete year the difference to total expenditure is not claimed.
    reconciliation = ids["FIN-FUNCTION-RECONCILIATION-2024"]
    assert reconciliation["difference_vs_total_expenditure_czk"] is None
    assert reconciliation["excluded_financing_czk"] == 5.0


def test_functional_evidence_records_difference_to_total_expenditure():
    rows = [
        _functional_row(2024, "education", "current", 10),
        _functional_row(2024, "education", "capital", 20),
    ]
    annual = [
        {"year": 2024, "budget_stage": "actual", "total_expenditure_czk_nominal": Decimal("31")}
    ]
    findings = finance.functional_evidence(rows, _reconciled_year(2024), annual, 2025)
    reconciliation = next(
        finding for finding in findings if finding["id"] == "FIN-FUNCTION-RECONCILIATION-2024"
    )
    assert reconciliation["difference_vs_total_expenditure_czk"] == -1.0
    assert reconciliation["reconciliation_status"] == "reconciled"


def test_functional_evidence_withholds_a_year_with_unreconciled_capital_spending():
    rows = [
        _functional_row(2024, "education", "current", 10),
        _functional_row(2024, "education", "capital", 20),
    ]
    annual = [
        {"year": 2024, "budget_stage": "actual", "total_expenditure_czk_nominal": Decimal("30")}
    ]
    findings = finance.functional_evidence(
        rows, _reconciled_year(2024, capital="not_reconciled"), annual, 2025
    )
    assert findings == []
    missing_current = [
        item for item in _reconciled_year(2024) if item["expenditure_type"] != "current"
    ]
    assert finance.functional_evidence(rows, missing_current, annual, 2025) == []
