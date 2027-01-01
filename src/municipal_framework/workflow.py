"""Representative annual diagnostic, cohort projection and traceable evidence."""

import csv
import json
from pathlib import Path

import duckdb

from municipal_framework.cohort_model import Schedule, trajectory
from municipal_framework.cohort_projection import stock_rows
from municipal_framework.diagnostics import write_csv
from municipal_framework.periods import annual_comparison, comparisons
from municipal_framework.profile import load, local_path, sha256, verify_inputs
from municipal_framework.status_rules import Value

METRICS = (
    "population_change",
    "natural_change",
    "net_migration",
    "statistical_residual",
    "immigration",
    "emigration",
    "immigration_per_1000",
    "emigration_per_1000",
)


def annual_rows(path: Path, first: int, last: int):
    with duckdb.connect() as db:
        annual_comparison(db, path)
        cursor = db.execute(
            "SELECT * FROM annual WHERE year BETWEEN ? AND ? ORDER BY municipality_code, year",
            [first, last],
        )
        keys = [col[0] for col in cursor.description]
        return [dict(zip(keys, row, strict=True)) for row in cursor.fetchall()]


def read_schedule(data: dict) -> Schedule:
    def age_sex(values):
        return {
            (sex, int(age)): float(value)
            for key, value in values.items()
            for sex, age in [key.split(":", 1)]
        }

    return Schedule(
        fertility={int(age): float(value) for age, value in data["fertility"].items()},
        mortality=age_sex(data["mortality"]),
        female_birth_share=data["female_birth_share"],
        flows=data["flows"],
        arrival_shape=age_sex(data["arrival_shape"]),
    )


def project(code: str, opening: dict, schedules: dict, year: int, end: int, method: str):
    for name, data in schedules.items():
        if "status" in data:
            continue
        for period, stock, values in trajectory(
            opening, read_schedule(data), range(year + 1, end + 1)
        ):
            yield (
                {
                    "municipality_code": code,
                    "scenario": name,
                    "reference_date": f"{period}-12-31",
                    "baseline_method": method,
                    **{key: round(value, 8) for key, value in values.items()},
                    "accounting_adjustment": 0,
                    "unit": "people_or_events",
                    "status": Value.CONDITIONAL_SCENARIO,
                },
                stock,
            )


def run(profile_path: Path, out: Path | None = None) -> Path:
    cfg = load(profile_path)
    root = profile_path.parent
    paths = verify_inputs(cfg, root)
    out = out or local_path(root, cfg["workspace"]["root"])
    if out.resolve() in {path.parent.resolve() for path in paths.values()}:
        raise ValueError("Choose a separate output directory")
    out.mkdir(parents=True, exist_ok=True)
    focus, name = (cfg["focus"][k] for k in ("code", "name"))
    first, last = (cfg["periods"][k] for k in ("first_year", "last_complete_year"))
    horizon = cfg["model"]["end_year"]
    groups = {key: val["codes"] for key, val in cfg["comparisons"].get("named_groups", {}).items()}
    rows = annual_rows(paths["annual_panel"], first - 1, last)
    series = {}
    for row in rows:
        series.setdefault(str(row["municipality_code"]), {})[row["year"]] = row
    if focus not in series or set(range(first, last + 1)) - series[focus].keys():
        raise ValueError("Focus municipality has missing annual records")
    if any(code not in series for codes in groups.values() for code in codes):
        raise ValueError("A declared peer municipal series is missing")
    comparisons_rows, member_rows = comparisons(
        series,
        {code: code for code in series},
        focus,
        cfg["comparisons"]["size_band"],
        periods=cfg["periods"]["comparison_windows"],
        named_groups=groups,
    )
    selected = [r for r in comparisons_rows if r["metric"] in METRICS]
    with paths["opening_stock"].open(encoding="utf-8", newline="") as stream:
        stock_rows_in = list(csv.DictReader(stream))
    opening = {(row["sex"], int(row["age"])): float(row["population"]) for row in stock_rows_in}
    method = cfg["model"]["opening_method"]
    if len(opening) != len(stock_rows_in) or any(
        row["municipality_code"] != focus
        or row["reference_date"] != f"{last}-12-31"
        or row["method"] != method
        for row in stock_rows_in
    ):
        raise ValueError("Opening stock is duplicated or belongs to a different profile")
    schedules = json.loads(paths["cohort_schedules"].read_text(encoding="utf-8"))
    if schedules["municipality_code"] != focus or schedules["opening_year"] != last:
        raise ValueError("Scenario schedules belong to a different opening population")
    projections = list(project(focus, opening, schedules["scenarios"], last, horizon, method))
    if not projections:
        raise ValueError("No scenario has a usable schedule")
    outputs = {
        "annual.csv": rows,
        "comparison.csv": selected,
        "projection.csv": [r for r, _ in projections],
        "projection_groups.csv": [
            r
            for period, stock in projections
            for r in stock_rows(
                focus,
                period["scenario"],
                int(period["reference_date"][:4]),
                stock,
                Value.CONDITIONAL_SCENARIO,
            )
        ],
    }
    if member_rows:
        outputs["peer_membership.csv"] = member_rows
    for target, records in outputs.items():
        write_csv(out / target, records)
    evidence = {
        "municipality": {"code": focus, "name": name},
        "comparison_coverage": "Only series present in the pinned panel are eligible.",
        "inputs": {
            k: {key: val for key, val in record.items() if key != "path"}
            for k, record in cfg["inputs"].items()
        },
        "outputs": {key: sha256(out / key) for key in outputs},
        "findings": [
            {
                "id": "POP-OPEN",
                "kind": "observed",
                "year": last,
                "value": int(series[focus][last]["population"]),
                "artifact": "annual.csv",
                "selector": {"municipality_code": focus, "year": last, "field": "population"},
            },
            *[
                {
                    "id": f"SCENARIO-{r['scenario']}",
                    "kind": "conditional_scenario",
                    "year": horizon,
                    "value": r["closing_population"],
                    "artifact": "projection.csv",
                    "selector": {
                        "municipality_code": focus,
                        "scenario": r["scenario"],
                        "reference_date": r["reference_date"],
                        "field": "closing_population",
                    },
                }
                for r, _ in projections
                if r["reference_date"] == f"{horizon}-12-31"
            ],
        ],
        "methodology": {
            "opening_stock": "calibrated age-by-sex reconstruction as specified by the profile",
            "model": "existing cohort-component annual transition with pinned schedules",
            "interpretation": "conditional scenarios, not probabilities or policy recommendations",
        },
    }
    (out / "evidence.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n")
    return out
