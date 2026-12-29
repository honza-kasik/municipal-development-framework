"""Shared components extracted from cohort projection."""

from dataclasses import asdict

from municipal_framework import cohort_calibration as calibration
from municipal_framework.cohort_reconstruction import (
    FIVE,
    POLICY,
    adjusted_shape,
    aggregate,
    births_shape,
    donor_sets,
    group,
    reconstruct,
    scaled_children,
)
from municipal_framework.cz import projection_inputs
from municipal_framework.projection import AGE_BANDS, CELLS, SEXES, census_shape


def opening(code, config, data, qx, optional_rows=None):
    year = config["opening_year"]
    orp = data["registry"][code]
    broad, annual = data["broad"], data["annual"]
    margins = {(s, b): broad.get((code, year, s, b)) for s in SEXES for b in AGE_BANDS}
    current = {k: annual.get((orp, year, *k)) for k in CELLS}
    if None in (*margins.values(), *current.values()):
        return {}, "unavailable", {}
    if sum(margins.values()) != data["panel"][code, year]["population"]:
        raise ValueError(f"{code}: public opening stock does not reconcile with MOS")
    current_method = "current_orp_reference"
    variants = {current_method: reconstruct(margins, current, current)}
    local = data["census"].get(("43", code))
    selected = current_method
    notes = {current_method: {"reference_contains_target": True, "donor_codes": [orp]}}
    if local is not None and ("65", orp) in data["census"]:
        choices = donor_sets(orp, data["census"])
        sexes = calibration.birth_sexes(data["vital"], [code], range(year - 4, year + 1))
        moves = data["moves"]
        net = {}
        for y in range(year - 4, year + 1):
            values = calibration.observed_pair(moves, code, y, "0_14", "combined")
            if None not in values:
                net[code, y] = values[0] - values[1]
        post, status = births_shape(
            code,
            scaled_children(local, current, 4),
            data["panel"],
            sexes,
            current,
            qx,
            year,
            migration=net,
        )
        portion = config["birthdays_after_census"]
        for label, places in choices.items():
            donors = [
                d for d in places if all(annual.get((d, year, *k)) is not None for k in CELLS)
            ]
            if not donors:
                continue
            before = aggregate([data["census"]["65", d] for d in donors])
            after = aggregate([{k: annual[d, year, *k] for k in CELLS} for d in donors])
            shape = adjusted_shape(
                local, before, after, 4, portion, config["minimum_donor_cohort"], post
            )
            key = f"cohort_change_adjusted/{label}"
            variants[key] = reconstruct(margins, shape, current)
            notes[key] = {
                "reference_contains_target": False,
                "donor_codes": donors,
                "child_method": status,
                "child_migration_years": [y for _, y in net],
                "observed_birth_sex_years": [
                    y
                    for y in range(year - 4, year + 1)
                    if all((code, y, s) in sexes for s in SEXES)
                ],
            }
            if label == "regional_blind":
                selected = key
        variants["historical_unadjusted"] = reconstruct(
            margins, census_shape(local, current, 4, round(portion * 100)), current
        )
        notes["historical_unadjusted"] = {
            "reference_contains_target": True,
            "status": "superseded_historical_benchmark",
        }
    if optional_rows:
        provided = projection_inputs.fine_points(optional_rows, code, year, margins)
        if provided is not None:
            selected = "observed_detail"
            variants[selected] = provided
            notes[selected] = {
                "source_ids": sorted(
                    {r["source_id"] for r in optional_rows if r["municipality_code"] == code}
                )
            }
    return variants, selected, notes


def stock_rows(code, variant, year, stock, status):
    for resolution, groups in (("five_year", FIVE), ("policy", POLICY)):
        for name, definition in groups.items():
            for sex in (*SEXES, "all") if definition[2] is None else (definition[2],):
                yield dict(
                    municipality_code=code,
                    scenario_or_method=variant,
                    reference_date=f"{year}-12-31",
                    resolution=resolution,
                    age_group=name,
                    sex=sex,
                    population=group(stock, definition, None if sex == "all" else sex),
                    unit="people",
                    status=status,
                )


def schedule_record(schedule):
    contents = asdict(schedule)
    for name in ("mortality", "arrival_shape"):
        contents[name] = {f"{s}:{a}": v for (s, a), v in contents[name].items()}
    return contents
