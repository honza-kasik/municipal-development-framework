"""Run a municipal population study from a place name and public Czech data."""

import csv
import logging
from datetime import date
from importlib.metadata import version

import duckdb
from polars.exceptions import PolarsError

from municipal_framework import run_store
from municipal_framework.analyze import make_panel
from municipal_framework.cz import international_migration as international
from municipal_framework.cz import normalize, published_years
from municipal_framework.cz.demographic_sources import count, select, unique_map
from municipal_framework.cz.demography_labels import SCENARIOS_CS
from municipal_framework.cz.demography_model import calculate
from municipal_framework.cz.demography_sources import (
    acquire,
    acquire_mobility,
    catalogue,
    identify,
    write_json,
)
from municipal_framework.cz.domestic_migration import (
    COVERAGE_FIELDS,
    FLOW_FIELDS,
    accepted_moves,
    build_domestic_migration,
    export_rows,
)
from municipal_framework.cz.projection_inputs import AGE_CODES, SEX_CODES
from municipal_framework.diagnostics import write_csv
from municipal_framework.domain_statuses import Reconciliation
from municipal_framework.migration_evidence import build_migration_findings
from municipal_framework.status_rules import RunState, Value
from municipal_framework.workflow import annual_rows

INDICATORS = {
    "population": "110900",
    "population_midyear": "111000",
    "births": "110200",
    "deaths": "110300",
    "immigration": "110400",
    "emigration": "110500",
    "natural_change_reported": "110350",
    "net_migration_reported": "110600",
    "area": "140100",
    "average_age": "113000",
    "completed_dwellings": "121800",
    "completed_dwellings_family_mos": "121810",
    "completed_dwellings_apartment_mos": "121820",
}
MOS_UNITS = {
    "area": "hectares",
    "average_age": "years",
    **{name: "dwellings" for name in INDICATORS if name.startswith("completed_")},
}
LOG = logging.getLogger(__name__)
REQUIRED_RESULTS = (
    "annual.csv",
    "annual_panel.parquet",
    "domestic_migration.csv",
    "domestic_migration_coverage.csv",
    "evidence.json",
    international.DATASET,
    "mos_observations.csv",
    "report.md",
    "run_identity.json",
    "sources.json",
    "validation.json",
)


def age_observations(path, code, years):
    result = unique_map(
        (int(year), indicator, sex, band, count(raw))
        for _, year, indicator, sex, band, raw in select(
            path,
            "UZ01234596C",
            [code],
            ["CasRB", "IndicatorType", "POHL2", "VekSkupZakl", "Hodnota"],
            CasRB=list(map(str, years)),
            IndicatorType=["2406P", "2406K2"],
            POHL2=["0", "1", "2"],
            VekSkupZakl=["VEKC", *AGE_CODES],
        )
    )
    public = {
        (code, year, SEX_CODES[sex], AGE_CODES[band]): val
        for (year, indicator, sex, band), val in result.items()
        if indicator == "2406K2" and sex in SEX_CODES and band in AGE_CODES
    }
    series = {}
    for year in years:
        series[year, "population_start"] = result.get((year, "2406P", "0", "VEKC"))
        for key, label in AGE_CODES.items():
            value = result.get((year, "2406K2", "0", key))
            pairs = [public.get((code, year, s, label)) for s in SEX_CODES.values()]
            if value is None and None not in pairs:
                value = sum(pairs)
            series[year, f"age_{label}"] = value
    return public, series


def history(paths, territories, code, first, last, destination):
    notes = []
    config = {
        "mos": {
            name: {
                "code": val,
                "unit": MOS_UNITS.get(name, "people"),
                "years": [max(first, 2001) if name == "average_age" else first, last],
                "signed": name.endswith("_reported"),
            }
            for name, val in INDICATORS.items()
        },
        "units": {
            "people": ["osoba"],
            "hectares": ["ha"],
            "years": ["roky"],
            "dwellings": ["počet"],
        },
    }
    mapping = normalize.indicator_mapping(paths["mos_indicators"], config, first, last, notes)
    available = [year for year in range(first, last + 1) if f"mos_{year}" in paths]
    raw, index = [], {}
    for year in available:
        try:
            records = list(
                normalize.mos_observations(
                    paths[f"mos_{year}"], year, territories, mapping, municipality=code
                )
            )
            index.update(
                unique_map((year, indicator, value) for _, year, indicator, value, *_ in records)
            )
            raw.extend(records)
        except (csv.Error, ValueError) as error:
            notes.append({"check": "annual_source_rejected", "year": year, "reason": str(error)})
    if not any(
        indicator == "population" and value is not None for (_, indicator), value in index.items()
    ):
        raise ValueError("No compatible observed closing-stock records found for the municipality")
    write_csv(
        destination / "mos_observations.csv",
        [dict(zip(normalize.FIELDS, record, strict=True)) for record in raw],
    )

    broad, supplementary = {}, {}
    if "OBY02E" in paths:
        try:
            broad, supplementary = age_observations(paths["OBY02E"], code, range(first, last + 1))
        except (PolarsError, ValueError) as error:
            notes.append({"check": "age_series_rejected", "reason": str(error)})
    observations = [
        (code, year, metric, float(value) if value is not None else None)
        for (year, metric), value in (index | supplementary).items()
    ]
    municipality_years = [
        (code, year, name, district, orp)
        for (municipal_code, year), (name, district, orp) in sorted(territories.items())
        if municipal_code == code
    ]
    panel_path = destination / "annual_panel.parquet"
    with duckdb.connect() as db:
        db.execute("""CREATE TABLE observations (
            municipality_code VARCHAR, year INTEGER, indicator VARCHAR, value DOUBLE)""")
        db.executemany("INSERT INTO observations VALUES (?, ?, ?, ?)", observations)
        db.execute("""CREATE TABLE territories (
            municipality_code VARCHAR, year INTEGER, municipality VARCHAR,
            district VARCHAR, orp VARCHAR)""")
        db.executemany("INSERT INTO territories VALUES (?, ?, ?, ?, ?)", municipality_years)
        make_panel(
            db,
            first,
            [
                *INDICATORS,
                "age_0_14",
                "age_15_64",
                "age_65_plus",
                "housing_stock_2011",
                "housing_stock_2021",
            ],
        )
        db.table("panel").order("year").write_parquet(str(panel_path))
        cursor = db.execute("SELECT * FROM panel ORDER BY year")
        keys = [field[0] for field in cursor.description]
        records = [dict(zip(keys, row, strict=True)) for row in cursor.fetchall()]
    annual = annual_rows(panel_path, first, last)
    for record, row in zip(records, annual, strict=True):
        row.update(
            {
                name: record[name]
                for name in (
                    "births",
                    "deaths",
                    "population_start",
                    "completed_dwellings_family_mos",
                    "completed_dwellings_apartment_mos",
                )
            }
        )
    for record in records:
        for calculated, reported in (
            ("natural_change_calculated", "natural_change_reported"),
            ("net_migration_calculated", "net_migration_reported"),
        ):
            a, b = record[calculated], record[reported]
            if a is not None and b is not None and a != b:
                notes.append(
                    {"check": reported, "year": record["year"], "calculated": a, "published": b}
                )
    write_csv(destination / "annual.csv", annual)
    return {(code, row["year"]): row for row in records}, annual, broad, notes


def annual_coverage(annual):
    derived = {
        "average_age_change": "Requires both adjacent observed age means",
        "dwellings_per_1000": "Requires observed completed dwellings and positive exposure",
        "population_change": "Requires both adjacent closing stocks",
        "statistical_residual": "Requires opening transition and within-year balance",
    }
    return {
        column: {
            "status": Value.UNAVAILABLE if len(unavailable) == len(annual) else Value.PARTIAL,
            "unavailable_years": unavailable,
            "reason": derived.get(
                column,
                (
                    f"MOS indicator {INDICATORS[column]} has no accepted value for this "
                    "municipality and year; see exported observations and source metadata"
                    if column in INDICATORS
                    else "Source observation or calculation input unavailable"
                ),
            ),
        }
        for column in annual[0]
        if (unavailable := [row["year"] for row in annual if row[column] is None])
    }


def territorial_breaks(panel, annual, code):
    breaks = []
    for row in annual:
        year = row["year"]
        if not (row["territorial_break"] or row["census_break"] or row["housing_method_break"]):
            continue
        before, after = panel.get((code, year - 1), {}), panel[code, year]
        changes = (
            {
                field: [before.get(field), after.get(field)]
                for field in ("district", "orp", "area")
                if before and before.get(field) != after.get(field)
            }
            if row["territorial_break"]
            else {}
        )
        breaks.append(
            {
                "year": year,
                "census_rebase": bool(row["census_break"]),
                "housing_method_break": bool(row["housing_method_break"]),
                "territorial_proxy_changes": changes,
                "statistical_residual": row["statistical_residual"],
                "sources": [f"mos_{year - 1}", f"mos_{year}", "mos_territories"] if changes else [],
            }
        )
    return breaks


def summary(annual, projections, municipality):
    observed = [row for row in annual if row["population"] is not None]
    first, last = observed[0], observed[-1]
    result = [
        {
            "id": "POP-START",
            "kind": "observed",
            "year": first["year"],
            "value": first["population"],
            "file": "annual.csv",
            "field": "population",
            "unit": "people",
        },
        {
            "id": "POP-END",
            "kind": "observed",
            "year": last["year"],
            "value": last["population"],
            "file": "annual.csv",
            "field": "population",
            "unit": "people",
        },
        {
            "id": "POP-CHANGE",
            "kind": "calculated",
            "year": last["year"],
            "value": last["population"] - first["population"],
            "file": "annual.csv",
            "field": "population",
            "baseline_year": first["year"],
            "formula": "last closing stock - first closing stock",
            "unit": "people",
        },
    ]
    balance_years = list(range(first["year"] + 1, last["year"] + 1))
    by_year = {row["year"]: row for row in annual}
    balance = {"status": Value.UNAVAILABLE, "years": balance_years}
    if balance_years:
        fields = ("natural_change", "net_migration")
        values = {field: [by_year.get(y, {}).get(field) for y in balance_years] for field in fields}
        missing = {
            field: [y for y, v in zip(balance_years, data, strict=True) if v is None]
            for field, data in values.items()
        }
        balance["missing_years"] = missing
        if not any(missing.values()):
            totals = {field: sum(data) for field, data in values.items()}
            totals["statistical_residual"] = result[2]["value"] - sum(totals.values())
            annual_residuals = [by_year[y].get("statistical_residual") for y in balance_years]
            balance["annual_residual_sum"] = (
                sum(annual_residuals) if None not in annual_residuals else None
            )
            balance["status"] = Reconciliation.RECONCILED
            balance["census_years"] = [y for y in balance_years if by_year[y].get("census_break")]
            for field, value in totals.items():
                result.append(
                    {
                        "id": "BAL-" + field.upper(),
                        "kind": "calculated",
                        "file": "annual.csv",
                        "field": field,
                        "years": balance_years,
                        "unit": "people",
                        "value": value,
                        "formula": (
                            "closing stock difference minus natural change and net migration"
                            if field == "statistical_residual"
                            else "sum over balance years"
                        ),
                    }
                )
    comparison_years = list(range(max(first["year"] + 1, last["year"] - 4), last["year"] + 1))
    by_year = {row["year"]: row for row in annual}
    for metric in (
        "births",
        "deaths",
        "immigration",
        "emigration",
        "natural_change",
        "net_migration",
    ):
        values = [by_year.get(year, {}).get(metric) for year in comparison_years]
        if values and None not in values:
            result.append(
                {
                    "id": "OBS-" + metric.upper(),
                    "kind": "calculated",
                    "years": comparison_years,
                    "value": sum(values),
                    "file": "annual.csv",
                    "field": metric,
                    "formula": "sum over explicitly listed years",
                    "unit": "events",
                }
            )
    if projections:
        horizon = max(row["reference_date"] for row in projections)
        for row in projections:
            if row["reference_date"] == horizon:
                result.append(
                    {
                        "id": "SCENARIO-" + row["scenario"].upper(),
                        "kind": "conditional_scenario",
                        "year": int(horizon[:4]),
                        "scenario": row["scenario"],
                        "value": row["closing_population"],
                        "file": "projection.csv",
                        "field": "closing_population",
                        "unit": "people",
                    }
                )
    return {"municipality": municipality, "findings": result, "long_term_balance": balance}


def report(destination, evidence, status, missing, notes, parameters, validation):
    muni = evidence["municipality"]
    refs = {item["id"]: item for item in evidence["findings"]}
    first, last = refs["POP-START"], refs["POP-END"]

    def format_number(value):
        return f"{value:,.0f}".replace(",", " ")

    lines = [
        f"# {muni['name']} · Vývoj obyvatelstva",
        "",
        f"Obec ČSÚ {muni['code']}, okres {muni['district']}. Výpočty mají stav `{status}`.",
        "",
        "## Pozorovaný vývoj",
        "",
        f"K 31. prosinci {first['year']} eviduje ČSÚ {format_number(first['value'])} obyvatel. "
        f"K 31. prosinci {last['year']} to bylo {format_number(last['value'])}. "
        f"Rozdíl činí {format_number(refs['POP-CHANGE']['value'])} osob. "
        "[POP-START, POP-END, POP-CHANGE]",
        "",
    ]
    balance = evidence["long_term_balance"]
    if balance["status"] == Reconciliation.RECONCILED:
        years = balance["years"]
        lines += [f"### Rozklad změny mezi koncem let {years[0] - 1} a {years[-1]}", ""]
        for field, label in (
            ("natural_change", "Přirozená měna"),
            ("net_migration", "Saldo stěhování"),
            ("statistical_residual", "Statistické reziduum"),
        ):
            identifier = "BAL-" + field.upper()
            lines.append(f"- {label} **{format_number(refs[identifier]['value'])}** [{identifier}]")
        census = ", ".join(map(str, balance["census_years"])) or "žádný"
        lines += [
            f"- Sčítací roky v okně: {census}. Reziduum je rozdíl mezi změnou stavů "
            "a součtem toků a zahrnuje statistické korekce.",
            "",
        ]
    else:
        lines += ["**Rozklad celého období: nedostupný.** Chybějící roky jsou v evidenci.", ""]
    if validation["breaks"]:
        lines += ["### Zlomy v časové řadě", ""]
        for part in validation["breaks"]:
            reasons = []
            if part["census_rebase"]:
                reasons.append("návaznost na sčítání [OBY02E]")
            if part["housing_method_break"]:
                reasons.append(
                    "změna metodiky dokončených bytů [ČSÚ/BVZ](https://csu.gov.cz/produkty/bvz_cr)"
                )
            for field, (prior, current) in part["territorial_proxy_changes"].items():
                label = {"area": "evidovaná výměra (ha)", "district": "okres", "orp": "ORP"}[field]
                reasons.append(f"{label} {prior} → {current} [MOS]")
            if part["territorial_proxy_changes"]:
                reasons.append("důvod územní změny vyžaduje samostatný doklad")
            residual = part["statistical_residual"]
            text = f" · bilanční reziduum {residual:g}" if residual is not None else ""
            lines.append(f"- {part['year']} · {', '.join(reasons)}{text}")
        lines.append("")
    for key, label in (
        ("natural_change", "Přirozená měna"),
        ("net_migration", "Saldo stěhování"),
        ("immigration", "Přistěhovalí"),
        ("emigration", "Vystěhovalí"),
    ):
        obs = refs.get("OBS-" + key.upper())
        if obs:
            lines.append(
                f"- {label} v letech {obs['years'][0]}–{obs['years'][-1]} "
                f"**{format_number(obs['value'])}** [{obs['id']}]"
            )
    lines.extend(["", "## Podmíněné scénáře", ""])
    if parameters and parameters["scenarios"]:
        bounds = parameters["migration_observed_range"]
        if bounds:
            lines.append(
                f"Pozorované rozpětí salda za dostupné období je {bounds[0]:g} až {bounds[1]:g}."
            )
        for item in evidence["findings"]:
            if item["kind"] == "conditional_scenario":
                variant = parameters["scenarios"][item["scenario"]]
                outside = (
                    " · **mimo pozorované rozpětí**"
                    if variant["outside_observed_migration_range"]
                    else ""
                )
                lines.append(
                    f"- {SCENARIOS_CS[item['scenario']]} · {item['year']} · "
                    f"**{format_number(item['value'])}** obyvatel [{item['id']}] · "
                    f"saldo {variant['migration_balance']:g} za rok{outside}"
                )
        for signal in parameters["migration_screening_signals"]:
            label = {"arrivals": "přistěhovalí", "departures": "vystěhovalí"}[signal["direction"]]
            lines.append(
                f"- {signal['year']} · signál změny režimu ({label}) · "
                f"{signal['observed']:g} proti předchozímu mediánu {signal['prior_median']:g}."
            )
        lines += ["", "### Citlivost kalibrace a výchozího stavu", ""]
        labels = {"births": "narození", "deaths": "úmrtí"}
        flagged_groups = {}
        for ident, diagnostics in parameters["jump_off"].items():
            for field, record in diagnostics.items():
                if record["flagged"]:
                    key = (
                        field,
                        record["observed_latest"],
                        record["projected_first_year"],
                        record["difference_pct"],
                    )
                    flagged_groups.setdefault(key, []).append(ident)
        for (field, observed, projected, diff), scenarios in flagged_groups.items():
            text = f" ({diff:+.1f} %)" if diff is not None else ""
            names = ", ".join(SCENARIOS_CS[ident] for ident in scenarios)
            lines.append(
                f"- Skok pro {labels[field]} · {observed} → {projected:.1f}{text} · {names}."
            )
        for field, info in parameters["alternative_calibrations"].items():
            label = {"fertility": "Plodnost", "mortality": "Úmrtnost"}[field]
            fit = ", ".join(map(str, info["reference_or_local_years"]))
            excluded = ", ".join(map(str, info["excluded_from_local_fit"]))
            lines.append(
                f"- {label} · kratší citlivost používá roky {fit}, "
                f"místní kalibrace vynechává {excluded}."
            )
        age = parameters["age_structure"]
        lines.append(
            "- Výchozí roční struktura vychází z doložených obecních širokých pásem. "
            "Podrobnost uvnitř pásem je rekonstruovaná podle ORP."
        )
        if "single_age_reallocation_share" in age:
            share = 100 * age["single_age_reallocation_share"]
            lines.append(
                f"- Srovnání se sčítáním 2021 · {share:.1f} % "
                "populace by se muselo přesunout mezi jednotkami věku a pohlaví, "
                "aby rekonstrukce uvnitř širokých pásem odpovídala obecnímu sčítání."
            )
        else:
            lines.append("- Nezávislé srovnání s podrobnou strukturou ze sčítání je nedostupné.")
        if "horizon_population_difference" in age:
            diff = age["horizon_population_difference"]
            older = age["horizon_age_group_differences"]["age_85_plus"]
            lines.append(
                f"- Posunutý profil ze sčítání při stejných sazbách mění konečný stav "
                f"o {diff:+.0f} osob a počet ve věku 85+ o {older:+.0f}."
            )
        lines.extend(
            [
                "",
                "Krajní zkouška skládá minima příchodů a maxima odchodů. "
                "Párová zkouška zachovává oba toky ze stejného pozorovaného roku. "
                "Krátká a dlouhá okna jsou alternativní podmínky, bez pravděpodobnostního výkladu.",
            ]
        )
    else:
        lines.append(
            "Dostupné vstupy nestačí pro ověřený kohortní výpočet. "
            "Historické údaje zůstávají dostupné."
        )
    lines.extend(
        [
            "",
            "## Ověření a omezení",
            "",
            "- [Vstupy a zdrojové odkazy](sources.json), "
            "[evidence a výběrové klíče](evidence.json), "
            "[roční řady](annual.csv) a [validace](validation.json).",
            "- Roční údaje používají platné území daného roku. Rezidua populační bilance "
            "a evidované územní zlomy jsou uvedené v tabulce. Agregované stěhování samo "
            "o sobě neurčuje motivaci jednotlivců.",
            "- Výpočet neuděluje schválení k veřejné publikaci.",
        ]
    )
    if validation["backtest"]:
        lines.append(
            "- [Historická validační tabulka](backtest.csv). Každý odhad smí použít jen údaje "
            "s referenčním obdobím do výchozího roku. Publikované revize jsou použity."
            if validation["backtest"]["evaluated_rows"]
            else "- Historická validace nemá dostatek srovnatelných období."
        )
    for metric, label in (
        ("average_age", "průměrný věk"),
        ("completed_dwellings", "dokončené byty"),
    ):
        data = validation["annual_coverage"].get(metric)
        if data and validation["requested_observation_year"] in data["unavailable_years"]:
            lines.append(
                f"- Rok {validation['requested_observation_year']} · {label} "
                "je ve zvolené distribuci MOS nedostupný."
            )
    if missing or notes or (parameters and parameters["limitations"]):
        lines.append("- Nedostupné zdroje, odmítnuté vstupy a omezení scénářů jsou v validaci.")
    (destination / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def fingerprint(parameters, manifest, missing):
    inputs = {
        "request": parameters,
        "source_hashes": {key: val["sha256"] for key, val in manifest.items()},
        "source_failures": missing,
        "code": run_store.package_code("schemas/cz-demography-sources.json"),
        "runtime": run_store.runtime_versions("duckdb", "polars"),
    }
    return run_store.analytical_fingerprint(inputs), inputs


def _acquire_migration(sources, code, years, cache, *, offline, refresh):
    """Add the sources of migration to the acquired ones; return the years they cover."""
    paths = sources[0]
    *mobility, available, timeinfo_name = acquire_mobility(
        code, years, cache, offline=offline, refresh=refresh, acquire_func=acquire
    )
    for target, values in zip(sources, mobility, strict=True):
        target.update(values)
    district = international.acquire_district(
        paths, code, [year for year in years if year in available], cache,
        offline=offline, refresh=refresh, acquire_func=acquire,
    )
    for target, values in zip(sources, district, strict=True):
        target.update(values)
    return available, timeinfo_name


def _migration(sources, code, first, last, available, timeinfo_name, destination, abroad):
    """Write domestic moves and moves across the state border; return their findings.

    Without ``abroad`` the file of moves across the border has no rows.
    """
    paths, manifest, missing = sources
    flows, coverage, summary, issues = build_domestic_migration(
        paths, manifest, missing, code=code, first=first, last=last,
        available_years=available, timeinfo_name=timeinfo_name,
    )
    export_rows(destination / "domestic_migration.csv", FLOW_FIELDS, flows)
    export_rows(destination / "domestic_migration_coverage.csv", COVERAGE_FIELDS, coverage)
    rows, abroad_issues = international.build_international_migration(
        paths, code, range(first, last + 1) if abroad else (),
        None if timeinfo_name in missing else available, accepted_moves(coverage),
    )
    export_rows(destination / international.DATASET, international.FIELDS, rows)
    findings = [
        *build_migration_findings(flows, coverage, code),
        *international.build_international_findings(rows),
    ]
    return findings, summary, [*issues, *abroad_issues]


def run(
    query,
    *,
    district,
    first,
    last,
    horizon,
    out,
    cache,
    offline=False,
    refresh=False,
    backtest=False,
    abroad=True,
):
    """Population study.  ``abroad=False`` leaves out moves from and to abroad, which need
    the sources of the whole district."""
    if last is None:
        last = published_years.last_demographic_year(cache, offline=offline, acquire_func=acquire)
    if not 2000 <= first <= last < date.today().year:
        raise ValueError("Historical window must cover complete calendar years from 2000")
    config = catalogue(first, last)
    if horizon is None:
        config = {
            key: spec for key, spec in config.items() if key.startswith("mos_")
            or key in {"OBY02E", *(international.SOURCES if abroad else ())}
        }
    key = "mos_territories"
    paths, manifest, missing = acquire(
        {key: config.pop(key)}, cache, offline=offline, refresh=refresh
    )
    checkpoint_path = out / "checkpoint.json"
    if key not in paths:
        write_json(
            checkpoint_path, {"state": "municipality_identification_blocked", "missing": missing}
        )
        raise ValueError(f"Cannot identify municipality: {missing[key]}")
    territories = normalize.territory_years(paths[key], first, last)
    municipality = identify(territories, query, district, last)
    LOG.info("Obec %s (%s)", municipality["name"], municipality["code"])
    rest, other_manifest, other_missing = acquire(config, cache, offline=offline, refresh=refresh)
    paths.update(rest)
    manifest.update(other_manifest)
    missing.update(other_missing)
    mobility_years, timeinfo_name = _acquire_migration(
        (paths, manifest, missing), municipality["code"], range(first, last + 1), cache,
        offline=offline, refresh=refresh,
    )
    params = {
        "municipality": municipality,
        "first": first,
        "last": last,
        "horizon": horizon,
        "backtest": backtest,
    }
    digest, identity = fingerprint(params, manifest, missing)
    reused = run_store.verify_existing(out, digest, required=REQUIRED_RESULTS)
    if reused is not None:
        LOG.info("Používám ověřený checkpoint")
        return reused, True
    destination = run_store.start_in_place(out, digest)
    write_json(destination / "sources.json", {"verified_objects": manifest, "unavailable": missing})
    checkpoint = {
        "state": "sources_pinned",
        "fingerprint": digest,
        "result_directory": f"results/{digest}",
    }
    write_json(checkpoint_path, checkpoint)
    if "mos_indicators" not in paths:
        raise ValueError(
            "MOS indicator metadata unavailable; there is no verified historical series"
        )
    code = municipality["code"]
    LOG.info("Zpracovávám historické řady a kontroluji bilanci")
    panel, annual, broad, notes = history(paths, territories, code, first, last, destination)
    migration_findings, mobility_summary, mobility_issues = _migration(
        (paths, manifest, missing), code, first, last, mobility_years, timeinfo_name,
        destination, abroad,
    )
    notes.extend(mobility_issues)
    closing = max(row["year"] for row in annual if row["population"] is not None)
    projections, parameters = [], None
    projection_error = None
    if horizon is not None:
        LOG.info("Sestavuji kohortní scénáře a citlivost")
        try:
            projections, groups, parameters, stock = calculate(
                paths, municipality, panel, closing, horizon, broad
            )
            write_csv(
                destination / "opening_stock.csv",
                [
                    {"sex": sex, "age": age, "population": value}
                    for (sex, age), value in sorted(stock.items())
                ],
            )
            write_json(destination / "scenario_parameters.json", parameters)
            if projections:
                write_csv(destination / "projection.csv", projections)
                write_csv(destination / "projection_groups.csv", groups)
        except (ValueError, KeyError, PolarsError) as error:
            projection_error = str(error)

    notes.extend(
        {"check": "observed_series_missing", "year": row["year"]}
        for row in annual
        if row["population"] is None
    )
    coverage = annual_coverage(annual)
    breaks = territorial_breaks(panel, annual, code)
    status = (
        RunState.COMPLETE_WITH_LIMITATIONS if missing or notes or coverage else RunState.COMPLETE
    )
    if horizon is not None and not projections:
        status = "history_only_projection_unavailable"
    elif horizon is not None and (parameters["limitations"]):
        status = RunState.COMPLETE_WITH_PROJECTION_LIMITATIONS
    evidence = summary(annual, projections, municipality)
    evidence["findings"].extend(migration_findings)
    evidence.update(
        {
            "source_registry": "sources.json",
            "validation": "validation.json",
            "framework_version": version("municipal-development-framework"),
            "publication_approval": "pending",
            "analysis_origin": "deterministic",
        }
    )
    retrospective = None
    if backtest:
        from municipal_framework.cz.demography_backtest import evaluate

        LOG.info("Ověřuji historické projekce s odděleným tréninkovým a validačním obdobím")
        failures, retrospective = evaluate(paths, municipality, panel, closing, broad)
        retrospective["evaluated_rows"] = len(failures)
        if failures:
            write_csv(destination / "backtest.csv", failures)
    validation = {
        "status": status,
        "unavailable_sources": missing,
        "issues": notes,
        "annual_coverage": coverage,
        "breaks": breaks,
        "jump_off": parameters["jump_off"] if parameters else {},
        "backtest": retrospective,
        "age_structure": parameters["age_structure"] if parameters else {},
        "projection_error": projection_error,
        "projection_limitations": parameters["limitations"] if parameters else [],
        "latest_observed_year": closing,
        "requested_observation_year": last,
        "domestic_migration": mobility_summary,
        "publication_approval": "pending",
    }
    write_json(destination / "validation.json", validation)
    write_json(destination / "evidence.json", evidence)
    write_json(destination / "run_identity.json", identity)
    report(destination, evidence, status, missing, notes, parameters, validation)
    checkpoint.update(
        state=status,
        files=run_store.inventory(destination),
    )
    write_json(checkpoint_path, checkpoint)
    return checkpoint, False
