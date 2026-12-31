import csv
import json
import zipfile
from dataclasses import replace
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest
import yaml

from municipal_framework import rud
from municipal_framework.cli import main as cli_main
from municipal_framework.cz import rud_observed, rud_rules, rud_sources
from municipal_framework.cz.rud_rules import AnnexRow, components, national_denominators
from municipal_framework.profile import sha256
from tests.files import csv_text, write_zip, xml_rows

CODE = "111111"
OTHER = "222222"
ICO = "12345678"
ENTITY = "1000000001"
OTHER_ICO = "87654321"
OTHER_ENTITY = "1000000002"

ANNEX_DATA = {
    "rud-264-2023": {
        "year": 2023, "focus": (1000, D("5000.0000"), D(100), D(500)),
        "other": (3000, D("30000.0000"), D(50), D(1000)),
    },
    "rud-250-2024": {
        "year": 2024, "focus": (1000, D("5000.0000"), D(100), D(500)),
        "other": (3000, D("30000.0000"), D(50), D(1000)),
    },
    "rud-301-2025": {
        "year": 2025, "focus": (1010, D("5001.0000"), D(105), D(510)),
        "other": (3010, D("30001.0000"), D(55), D(1010)),
    },
    "rud-511-2025": {
        "year": 2025, "focus": (1010, D("5001.0000"), D(105), D(510)),
        "other": (3010, D("30001.0000"), D(55), D(1010)),
    },
    "rud-145-2026": {
        "year": 2026, "focus": (1020, D("5002.0000"), D(110), D(520)),
        "other": (3020, D("30002.0000"), D(60), D(1020)),
    },
}
POPULATIONS = {2023: 1000, 2024: 1000, 2025: 1010, 2026: 1020}
OTHER_POPULATIONS = {2023: 3000, 2024: 3000, 2025: 3010, 2026: 3020}
CSU_AREAS = {
    2022: {CODE: D("5000.0000"), OTHER: D("30000.0000")},
    2023: {CODE: D("5000.0000"), OTHER: D("30000.0000")},
    2024: {CODE: D("5001.0000"), OTHER: D("30001.0000")},
    2025: {CODE: D("5002.0000"), OTHER: D("30002.0000")},
}
FAKE_TAX_CATEGORIES_MILLION = {
    2023: {"dph": D("60000"), "dppo_return": D("15000"), "dpfo_wage": D("10000"),
           "dpfo_withholding": D("5000"), "dpfo_return": D("10000")},
    2024: {"dph": D("66000"), "dppo_return": D("16500"), "dpfo_wage": D("11000"),
           "dpfo_withholding": D("5500"), "dpfo_return": D("11000")},
    2025: {"dph": D("72000"), "dppo_return": D("18000"), "dpfo_wage": D("12000"),
           "dpfo_withholding": D("6000"), "dpfo_return": D("12000")},
}
FAKE_LEGACY_TAX = {
    year: {
        "categories_million_czk": categories,
        "main_base_million_czk": sum(categories.values()),
        "employment_base_million_czk": categories["dpfo_wage"],
        "excluded_categories_million_czk": {},
    }
    for year, categories in FAKE_TAX_CATEGORIES_MILLION.items()
}


def _annex_record(regime_id, code):
    data = ANNEX_DATA[regime_id]
    population, area, pupils, employees = data["focus"] if code == CODE else data["other"]
    return AnnexRow(
        code=code,
        population=D(population),
        area=area,
        pupils=pupils,
        employees=employees,
        share_pct=D(0),
        employment_share_pct=D(0),
    )


def _computed_year(regime):
    rows = {code: _annex_record(regime["id"], code) for code in (CODE, OTHER)}
    denominators = national_denominators(
        list(rows.values()),
        city_factors=regime["city_factors"],
        progressive_steps=rud.progressive_values(regime),
    )
    records = {}
    for code, row in rows.items():
        result = components(
            row,
            denominators,
            weights=rud.weight_values(regime),
            city_factors=regime["city_factors"],
            progressive_steps=rud.progressive_values(regime),
        )
        records[code] = AnnexRow(
            code=code,
            population=row.population,
            area=row.area,
            pupils=row.pupils,
            employees=row.employees,
            share_pct=round(result["main_pct"], 6),
            employment_share_pct=round(result["employment_pct"], 6),
        )
    note = sum(
        rud_rules.progressive(row.population, rud.progressive_values(regime))
        for row in rows.values()
    )
    return records, note


def _decree_payload(regime, records, *, include_pupils_date=True, repealed_decree=None):
    refs = regime["reference_dates"]
    months = {
        1: "ledna", 2: "února", 3: "března", 4: "dubna", 5: "května", 6: "června",
        7: "července", 8: "srpna", 9: "září", 10: "října", 11: "listopadu", 12: "prosince",
    }
    pupils_text = "Přepočtený počet dětí, žáků a studentů"
    if include_pupils_date:
        pupils_text += f" k {refs['pupils'].day}. {refs['pupils'].month}. {refs['pupils'].year}"
    header = [
        "Název kraje", "Název okresu", "Název obce", "Kód obce",
        f"Počet obyvatel obce k {refs['population'].day}. {refs['population'].month}. "
        f"{refs['population'].year}",
        f"Započtená výměra katastrálních území obce k {refs['area'].day}. "
        f"{refs['area'].month}. {refs['area'].year} v hektarech",
        pupils_text,
        "Koeficienty postupných přechodů",
        "Procentní podíl obce na sdílených daních",
        f"Počet zaměstnanců k {refs['employees'].day}. {refs['employees'].month}. "
        f"{refs['employees'].year}",
        "Procentní podíl obce na zaměstnaneckém podílu",
    ]
    body = [header]
    for code, row in sorted(records.items()):
        body.append(
            [
                "Kraj", "Okres", "Testov" if code == CODE else "Jiná", code,
                str(row.population), str(row.area), str(row.pupils), "1.0000",
                f"{row.share_pct:.6f}", str(row.employees), f"{row.employment_share_pct:.6f}",
            ]
        )
    table_html = "<table>" + "".join(
        "<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>"
        for row in body
    ) + "</table>"
    total_other = str(regime["total_other_municipalities_share_pct"]).replace(".", ",")
    note_text = str(regime["progressive_denominator_note"]).replace(".", ",")
    effective = regime["decree_effective_from"]
    fragments = [
        {
            "xhtml": f"<p>Celkové procento, kterým se obce podílejí, činí {total_other} %.</p>"
        },
        {
            "xhtml": "<p>Tato vyhláška nabývá účinnosti dnem "
            f"{effective.day}. {months[effective.month]} {effective.year}.</p>"
        },
        {
            "xhtml": "<p>Pozn.: Součet násobků postupných přechodů za ostatní obce "
            f"činí {note_text}. Toto číslo je nutné použít v propočtech pro rok "
            f"{regime['allocation_year']}.</p>"
        },
        {"xhtml": table_html},
    ]
    if repealed_decree:
        fragments.insert(
            3,
            {
                "xhtml": (
                    f"<p>Vyhláška č. {repealed_decree} Sb., o procentním podílu, "
                    "se zrušuje.</p>"
                )
            },
        )
    return {
        "metadata": {
            "predpisCislo": regime["decree_number"],
            "castkaCislo": regime["decree_number"].split()[0],
        },
        "fragmenty": fragments,
    }


def _write_minimal_xlsx(path, rows, sheet_name="Priloha_2"):
    escaped = []
    for row_index, row in enumerate(rows, start=1):
        cells = []
        for column_index, value in enumerate(row):
            letter = ""
            index = column_index
            while True:
                letter = chr(65 + index % 26) + letter
                index = index // 26 - 1
                if index < 0:
                    break
            ref = f"{letter}{row_index}"
            text = "" if value is None else str(value)
            text = (
                text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            )
            cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{text}</t></is></c>')
        escaped.append(f'<row r="{row_index}">' + "".join(cells) + "</row>")
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    sheet = (
        f'<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="{ns}">'
        f"<sheetData>{''.join(escaped)}</sheetData></worksheet>"
    )
    workbook = (
        f'<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="{ns}" '
        f'xmlns:r="{rel_ns}"><sheets><sheet name="{sheet_name}" sheetId="1" '
        'r:id="rId1"/></sheets></workbook>'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/></Relationships>'
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", rels)
        archive.writestr("xl/worksheets/sheet1.xml", sheet)
    return path


def _mf_annex_xlsx(path, regime, records):
    refs = regime["reference_dates"]
    header = [
        "Název kraje", "Název okresu", "Název obce", "Kód obce",
        f"Počet obyvatel k {refs['population'].day}. {refs['population'].month}. "
        f"{refs['population'].year}",
        f"Započtená výměra katastrálních území obce k {refs['area'].day}. "
        f"{refs['area'].month}. {refs['area'].year} v hektarech",
        f"Přepočtený počet dětí, žáků a studentů k {refs['pupils'].day}. "
        f"{refs['pupils'].month}. {refs['pupils'].year}",
        "Koeficienty postupných přechodů",
        "Procentní podíl obce na sdílených daních",
        f"Počet zaměstnanců k {refs['employees'].day}. {refs['employees'].month}. "
        f"{refs['employees'].year}",
        "Procentní podíl obce na zaměstnaneckém podílu",
    ]
    rows = [header]
    for code, row in sorted(records.items()):
        rows.append(
            [
                "Kraj", "Okres", "Testov" if code == CODE else "Jiná", code,
                str(row.population), str(row.area), str(row.pupils), "1.0000",
                f"{row.share_pct:.6f}", str(row.employees), f"{row.employment_share_pct:.6f}",
            ]
        )
    note = str(regime["progressive_denominator_note"]).replace(".", ",")
    rows.append(
        ["POZN.:", f"Součet násobků postupných přechodů za ostatní obce činí {note}"]
    )
    rows.append(
        [
            "",
            "Toto číslo je nutné použít v propočtech pro rok "
            f"{regime['allocation_year']}.",
        ]
    )
    return _write_minimal_xlsx(path, rows)


def _statutory_gross_xlsx(path):
    rows = []
    categories = ("DPH", "DPPO", "DPFO závislá činnost", "DPFO zvláštní sazba",
                  "DPFO podávajících přiznání")
    for year in (2023, 2024, 2025, 2026):
        rows.append([str(year)] + [""] * 6)
        if year == 2026:
            rows.append(
                ["Název druhu příjmu", "inkaso k 31. 10. 2026", "inkaso k 30. 11. 2026"]
            )
            values = {"DPH": 320000, "DPPO": 80000, "DPFO závislá činnost": 60000,
                      "DPFO zvláštní sazba": 30000, "DPFO podávajících přiznání": 25000}
        else:
            rows.append(["Název druhu příjmu", f"inkaso k 31. 12. {year}"])
            million = FAKE_TAX_CATEGORIES_MILLION[year]
            values = {
                "DPH": int(million["dph"] * D(1_000_000)),
                "DPPO": int(million["dppo_return"] * D(1_000_000)),
                "DPFO závislá činnost": int(million["dpfo_wage"] * D(1_000_000)),
                "DPFO zvláštní sazba": int(
                    million["dpfo_withholding"] * D(1_000_000)
                ),
                "DPFO podávajících přiznání": int(million["dpfo_return"] * D(1_000_000)),
            }
        for label in categories:
            value = values[label]
            rows.append([label, str(value)] if year != 2026 else [label, str(value), str(value)])
        total = sum(values.values())
        rows.append(
            ["CELKEM sdílené daně", str(total)]
            if year != 2026
            else ["CELKEM sdílené daně", str(total), str(total)]
        )
        rows.append(["Daň z hazardních her", "1000"] * (1 if year != 2026 else 2))
    _write_minimal_xlsx(path, rows, sheet_name="T A B U L K Y")


def _mf_decree_html(regime):
    effective = regime["decree_effective_from"]
    months = {
        1: "ledna", 2: "února", 3: "března", 4: "dubna", 5: "května", 6: "června",
        7: "července", 8: "srpna", 9: "září", 10: "října", 11: "listopadu", 12: "prosince",
    }
    total = str(regime["total_other_municipalities_share_pct"]).replace(".", ",")
    return (
        f"<html><body><p>Vyhláška č. {regime['decree_number']}</p>"
        f"<p>Č. {regime['sb_number']} VYHLÁŠKA ze dne 24. srpna {regime['sb_year']}</p>"
        f"<p>Celkové procento, kterým se obce podílejí, činí {total} %.</p>"
        f"<p>Vyhláška č. 249/2022 Sb., o procentním podílu, se zrušuje.</p>"
        f"<p>Tato vyhláška nabývá účinnosti dnem {effective.day}. "
        f"{months[effective.month]} {effective.year}.</p></body></html>"
    )


def _act_html(act):
    def pct(value):
        decimal = D(str(value)) * 100
        return f"{decimal.normalize():f}".replace(".", ",")

    def comma(value):
        return str(value).replace(".", ",")

    weights = act["expected_weights"]
    main = pct(act["expected_main_tax_share_rate"])
    employment = pct(act["expected_employment_tax_share_rate"])
    rates = (
        "a) koeficientem {a} b) koeficientem {p} c) koeficientem {s} "
        "d) koeficientem {g}"
    ).format(
        a=comma(weights["area"]),
        p=comma(weights["population"]),
        s=comma(weights["pupils"]),
        g=comma(weights["progressive"]),
    )
    transitional = ""
    if act["valid_from"] == date(2026, 1, 1):
        transitional = (
            "Vyhlášku vydá Ministerstvo financí poprvé a) k 31. říjnu 2024, "
            "b) k 30. září 2024, c) k 1. prosinci 2024, d) k 1. lednu 2025."
        )
    return (
        "<html><body><p>Zákon č. 243/2000 Sb.</p>"
        "<h2>§ 4 Daňové příjmy rozpočtů obcí</h2>"
        "<p>(1) Daňové příjmy rozpočtů obcí tvoří a) výnos daně z nemovitých věcí; "
        "příjemcem je ta obec, na jejímž území se nemovitost nachází, "
        f"b) podíl na {main} % z celostátního hrubého výnosu daně z přidané hodnoty, "
        f"c) podíl na {main} % z celostátního hrubého výnosu daně z příjmů fyzických "
        "osob ze závislé činnosti odváděné plátcem daně, "
        f"d) podíl na {main} % z celostátního hrubého výnosu daně z příjmů fyzických "
        "osob vybírané srážkou podle zvláštní sazby, "
        f"e) podíl na {main} % z celostátního hrubého výnosu daně z příjmů fyzických "
        "osob s výjimkou vybraných příjmů, "
        f"f) podíl na {main} % z celostátního hrubého výnosu daně z příjmů právnických "
        "osob, "
        f"h) podíl na {employment} % z celostátního hrubého výnosu daně z příjmů "
        "fyzických osob ze závislé činnosti odváděné plátcem daně, "
        f"i) podíl na {main} % z výnosu záloh poplatníka v paušálním režimu.</p>"
        "(2) Procento, kterým se obce s výjimkou hlavního města Prahy, Plzně, Ostravy a Brna "
        f"podílejí: {rates} (3) Koeficienty postupných přechodů jsou v příloze.</p>"
        f"<p>maximálně však výměra {act['expected_cadastral_cap_ha_per_resident']} ha "
        "na každého obyvatele obce.</p>"
        "<p>stavu k 30. září roku, který bezprostředně předchází běžnému roku.</p>"
        "<p>stavu k 1. prosinci bezprostředně předcházejícího kalendářního roku.</p>"
        f"<p>{transitional}</p></body></html>"
    )


def _finm_archive(path, year, *, entity_id=ENTITY, ico=ICO, period=None, report="051",
                  shared_values=None, tax_value="300.00", duplicate_201=False,
                  duplicate_203=False, null_item=None, nonfinite=False):
    period = period or f"{year}012"
    shared_values = shared_values or {item: 100 + index for index, item in enumerate(
        rud_observed.SHARED_ITEMS
    )}

    def build_201(code, row_ico, row_entity, row_report, values):
        rows = []
        for item_index, item in enumerate(rud_observed.SHARED_ITEMS):
            amount = "" if item == null_item else str(values[item])
            if nonfinite and item == "1111":
                amount = "NaN"
            rows.append(
                [
                    row_report, "000100", period, row_entity, row_ico, "2", "0000",
                    item, amount, amount, amount, "",
                ]
            )
        return rows

    header_201 = [
        "ZC_VYKAZ:ZC_VYKAZ", "ZC_VTAB:ZC_VTAB", "0FISCPER:0FISCPER",
        "ZC_UCJED:ZC_UCJED", "ZC_ICO:ZC_ICO", "0CI_TYPE:0CI_TYPE",
        "0FUNC_AREA:0FUNC_AREA", "ZCMMT_ITM:ZCMMT_ITM", "ZU_ROZSCH:ZU_ROZSCH",
        "ZU_ROZPZM:ZU_ROZPZM", "ZU_ROZKZ:ZU_ROZKZ", "ZC_FCOPY:ZC_FCOPY",
    ]
    rows_201 = build_201(CODE, ico, entity_id, report, shared_values)
    rows_201.extend(build_201(OTHER, OTHER_ICO, OTHER_ENTITY, report,
                              {item: 200 for item in rud_observed.SHARED_ITEMS}))
    if duplicate_201:
        rows_201.append(rows_201[0])
    finm201 = csv_text(header_201, rows_201)
    header_202 = [
        "ZC_VYKAZ:ZC_VYKAZ", "ZC_VTAB:ZC_VTAB", "0FISCPER:0FISCPER",
        "ZC_UCJED:ZC_UCJED", "ZC_ICO:ZC_ICO", "ZC_POLVYK:ZC_POLVYK",
        "ZU_ROZSCH:ZU_ROZSCH", "ZU_ROZPZM:ZU_ROZPZM", "ZU_ROZKZ:ZU_ROZKZ",
    ]
    finm202 = csv_text(
        header_202,
        [[report, "000300", period, entity_id, ico, "8112", "0.00", "0.00", "0.00"]],
    )
    header_203 = [
        "ZC_VYKAZ:ZC_VYKAZ", "ZC_VTAB:ZC_VTAB", "0FISCPER:0FISCPER",
        "ZC_UCJED:ZC_UCJED", "ZC_ICO:ZC_ICO", "ZC_POLVYK:ZC_POLVYK",
        "ZU_ROZSCH:ZU_ROZSCH", "ZU_ROZPZM:ZU_ROZPZM", "ZU_ROZKZ:ZU_ROZKZ",
    ]
    rows_203 = [[report, "000400", period, entity_id, ico, "4010", tax_value, tax_value, tax_value]]
    if duplicate_203:
        rows_203.append(rows_203[0])
    finm203 = csv_text(header_203, rows_203)
    header_204 = [
        "ZC_VYKAZ:ZC_VYKAZ", "ZC_VTAB:ZC_VTAB", "0FISCPER:0FISCPER",
        "ZC_UCJED:ZC_UCJED", "ZC_ICO:ZC_ICO", "ZC_BUCE:ZC_BUCE", "ZU_AKTZ:ZU_AKTZ",
    ]
    finm204 = csv_text(
        header_204, [[report, "000600", period, entity_id, ico, "6030", "40.00"]]
    )
    member_period = f"{year}012"
    return write_zip(
        path,
        {
            f"FINM201_{member_period}.csv": finm201,
            f"FINM202_{member_period}.csv": finm202,
            f"FINM203_{member_period}.csv": finm203,
            f"FINM204_{member_period}.csv": finm204,
        },
    )


def _seed_pin(cache, name, spec, source_path):
    digest = sha256(source_path)
    objects = cache / "sha256"
    objects.mkdir(parents=True, exist_ok=True)
    target = objects / digest
    target.write_bytes(source_path.read_bytes())
    pin = cache / "pins" / f"{name}.json"
    pin.parent.mkdir(parents=True, exist_ok=True)
    record = {
        name: {
            **spec,
            "sha256": digest,
            "downloaded_at": "2026-01-01T00:00:00+00:00",
            "resolved_url": spec["url"],
        }
    }
    pin.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


@pytest.fixture
def rud_fixture(tmp_path, monkeypatch):
    root = tmp_path / "fixture"
    root.mkdir()
    raw_config = yaml.safe_load(rud.PARAMETERS_PATH.read_text(encoding="utf-8"))
    for raw_regime in raw_config["regimes"]:
        if raw_regime["id"] == "rud-145-2026":
            raw_regime["cadastral_area_source_year"] = 2025
    config_path = root / "parameters.yaml"
    config_path.write_text(yaml.safe_dump(raw_config, allow_unicode=True), encoding="utf-8")
    config = rud.load_parameters(config_path)[0]
    regimes = {regime["id"]: regime for regime in config["regimes"]}
    computed = {}
    raw_by_id = {item["id"]: item for item in raw_config["regimes"]}
    for regime_id, regime in regimes.items():
        records, note = _computed_year(regime)
        computed[regime_id] = records
        raw_by_id[regime_id]["progressive_denominator_note"] = str(note)
    config_path.write_text(yaml.safe_dump(raw_config, allow_unicode=True), encoding="utf-8")
    config = rud.load_parameters(config_path)[0]
    regimes = {regime["id"]: regime for regime in config["regimes"]}
    computed = {
        regime_id: _computed_year(regime)[0] for regime_id, regime in regimes.items()
    }
    territories = root / "territories.csv"
    territories.write_text(
        "koduzemi,obec,platiod,platido,okres,soorp\n"
        f"{CODE},Testov,2000,9999,Okres Test,ORP Test\n"
        f"{OTHER},Jiná,2000,9999,Okres Test,ORP Test\n",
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
                    "end_date": "9999-12-31", "pocob": "1000", "nazev": "Město Testov",
                },
                {
                    "druhuj_id": "4", "zuj_id": OTHER, "ico": OTHER_ICO,
                    "csuis_ucjed_id": OTHER_ENTITY, "start_date": "2010-01-01",
                    "end_date": "9999-12-31", "pocob": "3000", "nazev": "Obec Jiná",
                },
            ],
        ),
        encoding="utf-8",
    )
    population = root / "population.csv"
    with population.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["IndicatorType", "POHL2", "UZ01234596C", "CasR", "Hodnota"])
        for year in (2023, 2024, 2025, 2026):
            writer.writerow(["2406P", "0", CODE, year, POPULATIONS[year]])
            writer.writerow(["2406P", "0", OTHER, year, OTHER_POPULATIONS[year]])
            writer.writerow(["2406P", "0", "CZ", year, 999999])
            writer.writerow(["2406K2", "0", CODE, year, 1])
    cadastral = root / "cadastral.csv"
    with cadastral.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "Ukazatel", "IndicatorType", "Typ ploch", "typp", "Roky", "CasR",
                "SO ORP a obce-SO ORP", "Uz45.ORP", "SO ORP a obce-Obec",
                "Uz45.OBEC", "Hodnota", "MJ_TEXT", "MJ_SYMBOL",
            ]
        )
        for year, values in CSU_AREAS.items():
            for code, area in values.items():
                writer.writerow(
                    [
                        "Výměra území (ha)", "4582", "Celková výměra", "0", year,
                        year, "ORP", "1000", "Testov" if code == CODE else "Jiná",
                        code, str(area), "hectare", "ha",
                    ]
                )
            writer.writerow(
                [
                    "Výměra území (ha)", "4582", "Celková výměra", "0", year,
                    year, "ORP", "1000", "", "", "", "hectare", "ha",
                ]
            )
    fa_workbook = root / "inkaso.xls"
    fa_workbook.write_bytes(b"official-workbook-fixture")
    statutory_workbook = root / "statutory_inkaso.xlsx"
    _statutory_gross_xlsx(statutory_workbook)
    pool_fixture = root / "pool.csv"
    pool_fixture.write_text("Rok,Obce\n2024,1\n", encoding="utf-8")

    static_specs = rud_sources.catalogue([2024, 2025])
    source_files = {
        "municipal_territories": territories,
        "monitor_ucjed": ucjed,
        "csu_population": population,
        "csu_cadastral_area": cadastral,
        "fa_tax_collections": fa_workbook,
        "fa_statutory_gross_revenue": statutory_workbook,
    }
    for year in (2024, 2025):
        source_files[f"monitor_finm_{year}"] = _finm_archive(
            root / f"finm-{year}.zip", year
        )
    cache = tmp_path / "cache"
    for name, spec in static_specs.items():
        if name in source_files:
            _seed_pin(cache, name, spec, source_files[name])
    document_files = {}
    for spec_name, spec in rud_sources.document_specs(config).items():
        if spec_name.startswith("act_"):
            content = _act_html(
                next(act for act in config["legal_framework"]["act_versions"]
                     if act["id"] == spec_name)
            )
            path = root / f"{spec_name}.html"
            path.write_text(content, encoding="utf-8")
        elif spec_name.startswith("rud_mf_decree_"):
            regime_id = "rud-264-2023"
            path = root / f"{spec_name}.html"
            path.write_text(_mf_decree_html(regimes[regime_id]), encoding="utf-8")
        else:
            regime_id = "rud-264-2023"
            path = root / f"{spec_name}.xlsx"
            _mf_annex_xlsx(path, regimes[regime_id], computed[regime_id])
        document_files[spec_name] = path
        _seed_pin(cache, spec_name, spec, path)
    decree_files = {}
    repealed = {
        "rud-250-2024": "264/2023",
        "rud-301-2025": "250/2024",
        "rud-511-2025": "301/2025",
        "rud-145-2026": "511/2025",
    }
    for regime_id in ("rud-250-2024", "rud-301-2025", "rud-511-2025", "rud-145-2026"):
        regime = regimes[regime_id]
        payload = _decree_payload(
            regime,
            computed[regime_id],
            include_pupils_date=regime_id in {"rud-250-2024", "rud-301-2025"},
            repealed_decree=repealed[regime_id],
        )
        path = root / f"decree-{regime_id}.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        decree_files[regime["decree_number"]] = path
        _seed_pin(
            cache,
            rud_sources.decree_pin_name(regime),
            rud_sources.decree_spec(regime),
            path,
        )
    monkeypatch.setattr(
        rud_sources, "load_fa_tax_collections", lambda _path: FAKE_LEGACY_TAX
    )
    return {
        "tmp_path": tmp_path,
        "config_path": config_path,
        "cache": cache,
        "source_files": source_files,
        "document_files": document_files,
        "decree_files": decree_files,
        "regimes": regimes,
        "computed": computed,
    }


def _run_fixture(fixture, output, first=2024, last=2025, **overrides):
    kwargs = dict(
        district="Okres Test",
        first=first,
        last=last,
        out=fixture["tmp_path"] / output,
        cache=fixture["cache"],
        offline=True,
        parameters=fixture["config_path"],
    )
    kwargs.update(overrides)
    return rud.run("Testov", **kwargs)


def test_parameters_legal_periods_act_versions_tax_rates_and_asof():
    config, meta = rud.load_parameters()
    assert meta["version"] == "1.1.0"
    assert [regime["id"] for regime in config["regimes"]] == [
        "rud-264-2023", "rud-250-2024", "rud-301-2025", "rud-511-2025", "rud-145-2026",
    ]
    assert config["regimes"][0]["valid_from"] == date(2023, 9, 1)
    assert config["regimes"][0]["valid_to"] == date(2024, 8, 31)
    assert config["regimes"][1]["valid_to"] == date(2025, 8, 31)
    assert config["regimes"][2]["valid_to"] == date(2025, 12, 31)
    assert config["regimes"][3]["valid_to"] == date(2026, 8, 31)
    assert config["regimes"][4]["valid_to"] is None
    assert [act["id"] for act in config["legal_framework"]["act_versions"]] == [
        "act_243_2000_2021", "act_243_2000_2024", "act_243_2000_2025",
        "act_243_2000_2026_01", "act_243_2000_2026_09",
    ]
    assert {
        year: item["act_version_id"] for year, item in config["tax_year_regimes"].items()
    } == {
        2023: "act_243_2000_2021", 2024: "act_243_2000_2024",
        2025: "act_243_2000_2025", 2026: "act_243_2000_2026_01",
    }
    window = rud.periods_for_window(config, 2024, 2025, date(2026, 12, 15))
    assert [period["period_id"] for period in window["periods"]] == [
        "rud-264-2023:2024-01-01..2024-08-31",
        "rud-250-2024:2024-09-01..2025-08-31",
        "rud-301-2025:2025-09-01..2025-12-31",
    ]
    assert window["years_fully_covered"] == [2024, 2025]
    assert window["unverified_gaps"] == []
    current = rud.periods_for_window(config, 2026, 2026, date(2026, 10, 15))
    assert [period["period_id"] for period in current["periods"]] == [
        "rud-511-2025:2026-01-01..2026-08-31",
        "rud-145-2026:2026-09-01..2026-10-15",
    ]
    assert current["periods"][1]["period_clipped_to_as_of_date"] is True
    assert current["years_fully_covered"] == []
    assert current["years_incomplete_by_as_of"] == [2026]
    root = Path(__file__).resolve().parents[1]
    assert (root / "config/rud_parameters.yaml").resolve() == (
        root / "src/municipal_framework/config/rud_parameters.yaml"
    ).resolve()


def test_parameter_validation_and_act_extraction_reject_mismatches(rud_fixture, tmp_path):
    raw = yaml.safe_load(rud.PARAMETERS_PATH.read_text(encoding="utf-8"))
    raw["regimes"][0]["weights"]["progressive"] = "0.77"
    path = tmp_path / "bad.yaml"
    path.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    with pytest.raises(ValueError, match="must sum to 1"):
        rud.load_parameters(path)
    raw = yaml.safe_load(rud.PARAMETERS_PATH.read_text(encoding="utf-8"))
    raw["tax_year_regimes"][0]["act_version_id"] = "missing"
    path.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    with pytest.raises(ValueError, match="unknown Act version"):
        rud.load_parameters(path)
    config = rud.load_parameters(rud_fixture["config_path"])[0]
    paths = {
        act["id"]: rud_fixture["document_files"][act["id"]]
        for act in config["legal_framework"]["act_versions"]
    }
    validation = rud._validate_acts(config, paths)
    assert all(item["status"] == "validated" for item in validation.values())
    validation["act_243_2000_2024"]["parsed"]["main_tax_share_rate"] = D("0.99")
    # A wrong parsed rate must not validate against curated expectations.
    assert validation["act_243_2000_2024"]["parsed"]["main_tax_share_rate"] != (
        config["legal_framework"]["act_versions"][1]["expected_main_tax_share_rate"]
    )
    assert validation["act_243_2000_2026_01"]["parsed"][
        "transitional_first_decree_dates"
    ] == {
        "higher_education_pupils": "2024-10-31",
        "pupils": "2024-09-30",
        "employees": "2024-12-01",
        "other": "2025-01-01",
    }


def test_tax_category_parser_excludes_non_main_and_handles_flat_rate(monkeypatch):
    class FakeSheet:
        nrows = 20
        ncols = 14

        def __init__(self, values):
            self.values = values

        def cell_value(self, row, column):
            return self.values[row][column]

        def row_values(self, row):
            return self.values[row]

    labels = [
        "", "DPH celkem *)", "Daň z příjmů PO z přiznání", "Daň z neočekávaných zisků",
        "Daň z příjmů FO z přiznání", "Daň z příjmů FO ze závislé činnosti",
        "Daň z příjmů srážkou dle zvláštní sazby", "Daň z nemovitých věcí",
        "Daň silniční", "Odvod z nadměrných příjmů", "", "", "", "",
    ]
    values = [[0] * 14 for _ in range(20)]
    values[5][1] = "D R U H   P Ř Í J M U"
    values[5][2] = 2024.0
    for index, label in enumerate(labels):
        values[6 + index][1] = label
    numbers = [0, 1000, 400, 30.5, 120, 200, 80, 25.0, 5.0, 4.0]
    for index, number in enumerate(numbers):
        values[6 + index][2] = number
    fake_workbook = type(
        "Workbook",
        (),
        {"nsheets": 1, "sheet_by_index": lambda self, _i: FakeSheet(values)},
    )()
    monkeypatch.setattr(rud_sources.xlrd, "open_workbook", lambda _path: fake_workbook)
    result = rud_sources.load_fa_tax_collections("unused")
    data = result[2024]
    assert data["main_base_million_czk"] == D("1800")
    assert data["employment_base_million_czk"] == D("200")
    assert data["categories_million_czk"]["dpfo_return"] == D("120")
    assert "Daň z nemovitých věcí" in data["excluded_categories_million_czk"]
    assert "Daň z neočekávaných zisků" in data["excluded_categories_million_czk"]
    assert "Daň z nemovitých věcí" not in data["included_labels"]


def test_annex_input_validation_rejects_invalid_values():
    good = AnnexRow("111111", D(4), D(40), D(0), D(10), D("0.1"), D("0.1"))
    with pytest.raises(ValueError, match="exceeds 10 ha"):
        rud_rules.reconciliation(
            {"111111": replace(good, area=D(45))}, D(1), weights=(
                D("0.03"), D("0.10"), D("0.09"), D("0.78")
            )
        )
    for bad in (
        replace(good, population=D(-1)),
        replace(good, population=D("1.5")),
        replace(good, area=D(-1)),
        replace(good, pupils=D("-0.1")),
        replace(good, pupils=D("NaN")),
        replace(good, employees=None),
        replace(good, employees=D("1.5")),
    ):
        with pytest.raises(ValueError):
            rud_rules.validate_annex_inputs([bad])
    rows = [
        ["K", "O", "Testov", "111111", "4", "45.0", "0", "1", "0.1", "10", "0.1"],
        ["POZN.:", "Součet činí 5"],
    ]
    with pytest.raises(ValueError, match="exceeds 10 ha"):
        rud_rules.annex_records(rows)


def test_population_sensitivity_counts_raw_vs_capped_area_and_bounds():
    rows = {
        "100001": AnnexRow("100001", D(10), D("50.0"), D(1), D(10), D(0), D(0)),
        "100002": AnnexRow("100002", D(100), D("100.0"), D(1), D(10), D(0), D(0)),
    }
    below = rud_rules.population_sensitivity(rows["100001"], rows, 1)
    assert below["status"] == "exact"
    assert below["baseline_area_is_capped"] is False
    assert below["raw_area_status"] == (
        "inferred_uncapped_annex_counted_equals_raw"
    )
    assert below["counterfactual_counted_area_ha"] == D("50.0")

    capped_rows = {
        "100003": AnnexRow("100003", D(4), D("40.0"), D(1), D(10), D(0), D(0)),
        "100002": AnnexRow("100002", D(100), D("100.0"), D(1), D(10), D(0), D(0)),
    }
    unknown_plus = rud_rules.population_sensitivity(capped_rows["100003"], capped_rows, 1)
    assert unknown_plus["status"] == "uncertain_raw_area"
    assert unknown_plus["share_delta_pct_points"] is None
    assert unknown_plus["modelled_revenue_delta_czk"] is None
    assert unknown_plus["counterfactual_counted_area_ha_lower"] == D("40.0")
    assert unknown_plus["counterfactual_counted_area_ha_upper"] == D("50")
    assert (
        unknown_plus["share_delta_pct_points_lower"]
        < unknown_plus["share_delta_pct_points_upper"]
    )
    unknown_minus = rud_rules.population_sensitivity(capped_rows["100003"], capped_rows, -1)
    assert unknown_minus["status"] == "exact"
    assert unknown_minus["counterfactual_counted_area_ha"] == D("30")

    raw45 = rud_rules.population_sensitivity(
        capped_rows["100003"], capped_rows, 1, raw_area_options=[D(45)]
    )
    assert raw45["status"] == "exact"
    assert raw45["raw_area_ha"] == D(45)
    assert raw45["counterfactual_counted_area_ha"] == D(45)
    raw_equal_cap = rud_rules.population_sensitivity(
        capped_rows["100003"], capped_rows, 1, raw_area_options=[D(40)]
    )
    assert raw_equal_cap["status"] == "exact"
    assert raw_equal_cap["counterfactual_counted_area_ha"] == D(40)
    range_raw = rud_rules.population_sensitivity(
        capped_rows["100003"], capped_rows, 1, raw_area_options=[D(40), D(45)]
    )
    assert range_raw["status"] == "uncertain_raw_area"
    assert range_raw["counterfactual_counted_area_ha_lower"] == D(40)
    assert range_raw["counterfactual_counted_area_ha_upper"] == D(45)
    capped_minus_raw = rud_rules.population_sensitivity(
        capped_rows["100003"], capped_rows, -1, raw_area_options=[D(45)],
        main_tax_pool_czk=D(1000000),
    )
    assert capped_minus_raw["status"] == "exact"
    assert capped_minus_raw["counterfactual_counted_area_ha"] == D(30)
    assert capped_minus_raw["modelled_revenue_delta_czk"] == (
        capped_minus_raw["share_delta_pct_points"] * D(1000000) / D(100)
    )

    transition_rows = {
        "100004": AnnexRow("100004", D(49), D("100.0"), D(1), D(10), D(0), D(0)),
        "100002": AnnexRow("100002", D(100), D("100.0"), D(1), D(10), D(0), D(0)),
    }
    transition = rud_rules.population_sensitivity(
        transition_rows["100004"], transition_rows, 1
    )
    assert transition["progressive_bracket_changed"] is True
    changed_rows = [
        replace(transition_rows["100004"], population=D(50), area=D("100.0")),
        transition_rows["100002"],
    ]
    expected = components(
        changed_rows[0], national_denominators(changed_rows)
    )["main_pct"] - components(
        transition_rows["100004"],
        national_denominators(list(transition_rows.values())),
    )["main_pct"]
    assert transition["share_delta_pct_points"] == expected


def test_cadastral_baseline_validates_source_and_declared_vintage(rud_fixture):
    config = rud.load_parameters(rud_fixture["config_path"])[0]
    regime = next(item for item in config["regimes"] if item["id"] == "rud-250-2024")
    records = rud_fixture["computed"]["rud-250-2024"]
    table = {2023: CSU_AREAS[2023], 2024: CSU_AREAS[2024]}
    period = {
        **regime,
        "period_start": date(2024, 9, 1),
        "period_end": date(2025, 8, 31),
        "period_id": "test",
    }
    check = rud._cadastral_baseline(records, CODE, period, table, 2023)
    assert check["status"] == "validated"
    assert check["cap_binding_count"] == 0
    assert check["focus_baseline_status"] == "validated_official_raw_area"
    assert check["focus_raw_area_options_ha"] == [5000.0]
    discrepancy = rud._cadastral_baseline(records, CODE, period, table, 2024)
    assert discrepancy["declaration_discrepancy"] is True
    assert discrepancy["status"] == "validated_with_declared_reference_discrepancy"
    assert discrepancy["focus_raw_area_options_ha"] == [5000.0]


def test_observed_validated_ingestion_rejections_and_independent_rows(tmp_path):
    good = _finm_archive(tmp_path / "good.zip", 2024)
    observed = rud_observed.observed_tax_revenue(good, 2024, CODE, ENTITY, ICO)
    assert observed["shared_status"] == "observed"
    assert observed["shared_receipts_czk"] == sum(
        100 + index for index in range(5)
    )
    assert observed["tax_revenue_czk"] == D("300.00")
    assert observed["tax_revenue_status"] == "observed"
    assert observed["validation_status"] == "validated"

    wrong = _finm_archive(
        tmp_path / "wrong.zip", 2024, entity_id="9999999999", period="2024012", report="052"
    )
    # Wrong report code and wrong entity: use January period as well.
    wrong = _finm_archive(
        tmp_path / "wrong2.zip", 2024, entity_id="9999999999", period="2024012", report="051"
    )
    partial = _finm_archive(
        tmp_path / "wrong3.zip", 2024, entity_id="9999999999", period="202401", report="052"
    )
    for path in (wrong, partial):
        result = rud_observed.observed_tax_revenue(path, 2024, CODE, ENTITY, ICO)
        assert result["shared_status"] in {"rejected", "unavailable"}
        assert result["tax_revenue_status"] in {"rejected", "unavailable"}
        assert result["shared_receipts_czk"] is None
        assert result["tax_revenue_czk"] is None

    duplicate_both = _finm_archive(
        tmp_path / "dup-both.zip", 2024, duplicate_201=True, duplicate_203=True
    )
    duplicate = rud_observed.observed_tax_revenue(
        duplicate_both, 2024, CODE, ENTITY, ICO
    )
    assert duplicate["shared_status"] == "rejected"
    assert duplicate["tax_revenue_status"] == "rejected"
    assert duplicate["validation_status"] == "rejected"
    assert duplicate["errors"]

    duplicate_203 = _finm_archive(tmp_path / "dup-203.zip", 2024, duplicate_203=True)
    retained = rud_observed.observed_tax_revenue(
        duplicate_203, 2024, CODE, ENTITY, ICO
    )
    assert retained["shared_status"] == "observed"
    assert retained["tax_revenue_status"] == "rejected"
    assert retained["validation_status"] == "rejected"

    null_line = _finm_archive(tmp_path / "null-line.zip", 2024, null_item="1111")
    null_result = rud_observed.observed_tax_revenue(
        null_line, 2024, CODE, ENTITY, ICO
    )
    assert null_result["shared_status"] == "partial"
    assert null_result["shared_receipts_czk"] is None
    assert null_result["item_details"]["1111"]["status"] == (
        "incomplete_null_contributing_lines"
    )
    assert "1111" in null_result["null_shared_items"]
    assert null_result["tax_revenue_status"] == "observed"

    nonfinite = _finm_archive(tmp_path / "nan.zip", 2024, nonfinite=True)
    nan_result = rud_observed.observed_tax_revenue(
        nonfinite, 2024, CODE, ENTITY, ICO
    )
    assert nan_result["shared_status"] == "rejected"
    assert nan_result["tax_revenue_status"] == "rejected"


def test_rud_run_offline_validates_evidence_model_and_observed(rud_fixture):
    checkpoint, reused = _run_fixture(
        rud_fixture, "run", as_of=date(2026, 12, 15)
    )
    assert reused is False
    assert checkpoint["state"] == "complete_with_limitations"
    assert checkpoint["usable_periods"] == [
        "rud-264-2023:2024-01-01..2024-08-31",
        "rud-250-2024:2024-09-01..2025-08-31",
        "rud-301-2025:2025-09-01..2025-12-31",
    ]
    destination = rud_fixture["tmp_path"] / "run" / checkpoint["result_directory"]
    for name in rud.REQUIRED_OUTPUT_FILES:
        assert (destination / name).is_file()
    validation = json.loads((destination / "validation.json").read_text(encoding="utf-8"))
    assert validation["status"] == "complete_with_limitations"
    assert validation["years_fully_covered"] == [2024, 2025]
    assert validation["unverified_gaps"] == []
    assert all(
        item["status"] == "validated"
        for item in validation["act_validation"].values()
    )
    period_250 = "rud-250-2024:2024-09-01..2025-08-31"
    period_264 = "rud-264-2023:2024-01-01..2024-08-31"
    check = validation["checks"][period_250]
    assert check["annex_reconciliation"]["status"] == "validated"
    assert check["termination_check"]["status"] == "validated"
    assert check["cadastral_area_baseline"]["status"] == "validated"
    assert check["focus_published_share"]["status"] == "validated"
    assert check["focus_employment_share"]["status"] == "validated"
    assert check["population_crosscheck"]["status"] == "matched"
    assert check["modelled_revenue"]["status"] == "modelled"
    assert validation["checks"][period_264]["decree_source_ids"] == [
        "rud_mf_decree_264_2023", "rud_mf_annex_264_2023"
    ]
    assert validation["checks"][period_264]["act_validation"]["status"] == "validated"
    rows = list(csv.DictReader((destination / "periods.csv").open(encoding="utf-8")))
    assert len(rows) == 3
    assert all(row["recomputed_share_main_pct"] for row in rows)
    model_rows = list(csv.DictReader((destination / "model_basis.csv").open(encoding="utf-8")))
    assert {row["year"] for row in model_rows} == {"2024", "2025"}
    assert all(row["status"] == "modelled" for row in model_rows)
    row_250 = next(row for row in rows if row["period_id"] == period_250)
    expected_main = (
        D(row_250["recomputed_share_main_pct"]) / D(100)
        * D(row_250["model_weighted_main_tax_pool_czk"])
    )
    assert D(row_250["modelled_main_shared_tax_revenue_czk"]) == pytest.approx(
        expected_main, rel=D("1e-12")
    )
    assert D(row_250["modelled_employment_shared_tax_revenue_czk"]) > 0
    assert D(row_250["modelled_total_shared_tax_revenue_czk"]) == (
        D(row_250["modelled_main_shared_tax_revenue_czk"])
        + D(row_250["modelled_employment_shared_tax_revenue_czk"])
    )
    observed_rows = list(
        csv.DictReader((destination / "observed_annual.csv").open(encoding="utf-8"))
    )
    assert len(observed_rows) == 2
    assert observed_rows[0]["observed_shared_tax_revenue_status"] == "observed"
    assert observed_rows[0]["observed_total_tax_revenue_status"] == "observed"
    assert observed_rows[0]["observed_shared_tax_revenue_czk"] == "510.00"
    assert observed_rows[1]["observed_total_tax_revenue_czk"] == "300.00"
    evidence = json.loads((destination / "evidence.json").read_text(encoding="utf-8"))
    assert evidence["property_size_coefficient"]["used_in_rud"] is False
    share_finding = next(
        finding for finding in evidence["findings"]
        if finding["kind"] == "statutory_share"
        and finding["period_id"] == period_250
    )
    assert share_finding["status"] == "validated"
    assert share_finding["monetary_source_ids"] == []
    assert "act_243_2000_2024" in share_finding["legal_validation_source_ids"]
    assert share_finding["legal_verification"]["termination_status"] == "validated"
    monetary = next(
        finding for finding in evidence["findings"]
        if finding["kind"] == "modelled"
        and finding["period_id"] == period_250
        and finding["field"] == "modelled_main_shared_tax_revenue_czk"
    )
    assert monetary["monetary_source_ids"] == ["fa_statutory_gross_revenue"]
    assert monetary["status"] == "validated_with_limitations"
    assert evidence["consumption_contract"]["authoritative_statuses"] == [
        "validated", "validated_with_limitations"
    ]
    marginals = list(
        csv.DictReader((destination / "marginals.csv").open(encoding="utf-8"))
    )
    assert len(marginals) == 6
    report = (destination / "report.md").read_text(encoding="utf-8")
    assert "Modelové daňové příjmy" in report
    assert "264/2023 Sb." in report
    assert "Pozorované roční daňové příjmy" in report

    reused_checkpoint, reused_flag = _run_fixture(
        rud_fixture, "run", as_of=date(2026, 12, 15)
    )
    assert reused_flag is True
    assert reused_checkpoint["fingerprint"] == checkpoint["fingerprint"]


def test_rud_checkpoint_invalidated_by_tampered_output(rud_fixture):
    checkpoint, _ = _run_fixture(rud_fixture, "run-tamper", as_of=date(2026, 12, 15))
    destination = (
        rud_fixture["tmp_path"] / "run-tamper" / checkpoint["result_directory"]
    )
    (destination / "periods.csv").write_text("tampered\n", encoding="utf-8")
    _checkpoint, reused = _run_fixture(
        rud_fixture, "run-tamper", as_of=date(2026, 12, 15)
    )
    assert reused is False


def test_rud_2026_asof_preserves_statutory_shares_and_marks_incomplete_observed(rud_fixture):
    checkpoint, _ = _run_fixture(
        rud_fixture, "run-2026", first=2026, last=2026, as_of=date(2026, 10, 15)
    )
    assert checkpoint["usable_periods"] == [
        "rud-511-2025:2026-01-01..2026-08-31",
        "rud-145-2026:2026-09-01..2026-10-15",
    ]
    destination = (
        rud_fixture["tmp_path"] / "run-2026" / checkpoint["result_directory"]
    )
    validation = json.loads((destination / "validation.json").read_text(encoding="utf-8"))
    assert validation["years_incomplete_by_as_of"] == [2026]
    assert validation["years_fully_covered"] == []
    assert validation["checks"]["rud-511-2025:2026-01-01..2026-08-31"][
        "focus_published_share"
    ]["status"] == "validated"
    assert validation["checks"]["rud-145-2026:2026-09-01..2026-10-15"][
        "period_clipped_to_as_of_date"
    ] is True
    assert all(
        check["modelled_revenue"]["status"] == "unavailable"
        and check["modelled_revenue"]["reason"]
        == "incomplete_national_tax_collections_year_not_final"
        for check in validation["checks"].values()
    )
    observed = validation["observed_revenue"]["2026"]
    assert observed["status"] == "incomplete_calendar_year_not_final"
    assert observed["shared_receipts_czk"] is None
    assert observed["tax_revenue_czk"] is None
    assert validation["model_tax_base"]["available_years"] == [2023, 2024, 2025, 2026]
    assert validation["model_tax_base"]["complete_years"] == [2023, 2024, 2025]
    assert validation["model_tax_base"]["incomplete_years"] == [2026]


def test_missing_termination_document_rejects_dependent_periods(rud_fixture):
    pin = rud_fixture["cache"] / "pins/rud_decree_250_2024.json"
    pin.unlink()
    checkpoint, _ = _run_fixture(
        rud_fixture, "run-missing-termination", as_of=date(2026, 12, 15)
    )
    assert checkpoint["usable_periods"] == [
        "rud-301-2025:2025-09-01..2025-12-31"
    ]
    destination = (
        rud_fixture["tmp_path"] / "run-missing-termination" / checkpoint["result_directory"]
    )
    validation = json.loads((destination / "validation.json").read_text(encoding="utf-8"))
    rejected = {item["period_id"] for item in validation["periods_rejected"]}
    assert "rud-264-2023:2024-01-01..2024-08-31" in rejected
    assert "rud-250-2024:2024-09-01..2025-08-31" in rejected
    assert validation["periods_processed"] == [
        "rud-301-2025:2025-09-01..2025-12-31"
    ]
    assert validation["processed_coverage"]["years_fully_covered"] == []
    assert "2024" in [str(year) for year in validation["processed_coverage"]["years_with_gaps"]]
    observed_2025 = validation["observed_revenue"]["2025"]
    assert observed_2025["verified_regime_ids"] == ["rud-301-2025"]
    assert observed_2025["statutory_coverage_status"] == "partial_calendar_year"


def test_missing_tax_base_keeps_share_only_evidence_without_monetary_dependency(
    rud_fixture,
):
    pin = rud_fixture["cache"] / "pins/fa_statutory_gross_revenue.json"
    pin.unlink()
    checkpoint, _ = _run_fixture(
        rud_fixture, "run-share-only", as_of=date(2026, 12, 15)
    )
    assert checkpoint["state"] == "complete_with_limitations"
    destination = (
        rud_fixture["tmp_path"] / "run-share-only" / checkpoint["result_directory"]
    )
    validation = json.loads((destination / "validation.json").read_text(encoding="utf-8"))
    assert all(
        check["modelled_revenue"]["status"] == "unavailable"
        for check in validation["checks"].values()
    )
    evidence = json.loads((destination / "evidence.json").read_text(encoding="utf-8"))
    share_findings = [
        finding for finding in evidence["findings"]
        if finding["kind"] in {"statutory_share", "modelled_marginal_share"}
    ]
    assert share_findings
    assert all(finding["monetary_source_ids"] == [] for finding in share_findings)
    assert all(finding["status"] == "validated" for finding in share_findings)
    monetary_findings = [
        finding for finding in evidence["findings"]
        if finding["kind"] in {"modelled", "modelled_marginal_revenue"}
    ]
    assert monetary_findings == []


def test_uncovered_model_base_year_rejects_monetary_but_keeps_share_evidence(
    rud_fixture, monkeypatch
):
    monkeypatch.setattr(
        rud_sources,
        "load_fa_tax_collections",
        lambda _path: {year: item for year, item in FAKE_LEGACY_TAX.items() if year == 2024},
    )
    checkpoint, _ = _run_fixture(
        rud_fixture, "run-partial-comparison", as_of=date(2026, 12, 15)
    )
    assert checkpoint["state"] == "complete_with_limitations"
    destination = (
        rud_fixture["tmp_path"]
        / "run-partial-comparison"
        / checkpoint["result_directory"]
    )
    validation = json.loads((destination / "validation.json").read_text(encoding="utf-8"))
    assert validation["tax_base_source_verification"]["status"] == (
        "partial_documented_scope_differences"
    )
    assert validation["model_tax_base"]["comparison_covers_model_years"] is False
    assert validation["model_tax_base"]["uncovered_model_years"] == [2025]
    assert any(
        issue["check"] == "tax_base_comparison_does_not_cover_model_base_years"
        for issue in validation["issues"]
    )
    evidence = json.loads((destination / "evidence.json").read_text(encoding="utf-8"))
    share_findings = [
        finding
        for finding in evidence["findings"]
        if finding["kind"] in {"statutory_share", "published_official_share"}
    ]
    assert share_findings
    assert all(
        finding["status"] in {"validated", "validated_with_limitations"}
        for finding in share_findings
    )
    monetary_findings = [
        finding
        for finding in evidence["findings"]
        if finding["kind"] == "modelled" and finding["period_end"] == "2025-08-31"
    ]
    assert monetary_findings
    assert all(finding["status"] == "rejected" for finding in monetary_findings)


def test_validation_failure_marks_evidence_rejected(rud_fixture):
    population = rud_fixture["source_files"]["csu_population"]
    text = population.read_text(encoding="utf-8")
    # Change focus opening population for 2024 only; statutory share is still
    # processed but the material cross-check mismatch fails the terminal run.
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if f"2406P,0,{CODE},2024," in line:
            lines[index] = f"2406P,0,{CODE},2024,999"
    population.write_text("\n".join(lines) + "\n", encoding="utf-8")
    spec = rud_sources.catalogue([2024, 2025])["csu_population"]
    _seed_pin(rud_fixture["cache"], "csu_population", spec, population)
    with pytest.raises(ValueError, match="RUD validation failed"):
        _run_fixture(rud_fixture, "run-failed", as_of=date(2026, 12, 15))
    validation_path = next(
        (rud_fixture["tmp_path"] / "run-failed" / "results").glob("*/validation.json")
    )
    validation = json.loads(validation_path.read_text(encoding="utf-8"))
    assert validation["status"] == "validation_failed"
    evidence = json.loads(
        (validation_path.parent / "evidence.json").read_text(encoding="utf-8")
    )
    assert evidence["evidence_status"] == "validation_failed"
    assert evidence["findings"]
    assert all(finding["status"] == "rejected" for finding in evidence["findings"])


def test_rud_cli_runs_offline(rud_fixture, capsys):
    out = rud_fixture["tmp_path"] / "cli-run"
    assert cli_main(
        [
            "rud", CODE, "--from", "2024", "--through", "2025",
            "--as-of", "2026-12-15",
            "--out", str(out), "--cache", str(rud_fixture["cache"]),
            "--parameters", str(rud_fixture["config_path"]), "--offline",
        ]
    ) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["state"] == "complete_with_limitations"
    assert len(printed["usable_periods"]) == 3


def test_decree_and_act_parsers_reject_tampered_inputs(rud_fixture):
    config = rud.load_parameters(rud_fixture["config_path"])[0]
    decree = rud_rules.read_esbirka_decree(rud_fixture["decree_files"]["250/2024 Sb."])
    record = decree["records"][CODE]
    decree["records"][CODE] = replace(record, share_pct=record.share_pct + D("0.1"))
    paths = {
        act["id"]: rud_fixture["document_files"][act["id"]]
        for act in config["legal_framework"]["act_versions"]
    }
    act_validation = rud._validate_acts(config, paths)
    act_parsed = {key: item["parsed"] for key, item in act_validation.items()}
    period = next(
        period for period in rud.periods_for_window(
            config, 2024, 2025, date(2026, 12, 15)
        )["periods"]
        if period["id"] == "rud-250-2024"
    )
    with pytest.raises(ValueError, match="Published shares differ"):
        rud._validate_decree(period, decree, act_parsed, config)
