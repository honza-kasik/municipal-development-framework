"""Recognise and check finished demography runs, with a projection or with the history only."""

from pathlib import Path

from municipal_framework.domains.base import calculation
from municipal_framework.run_candidates import (
    header_line,
    municipality_identity,
    read_csv,
    read_csv_optional,
    read_json,
    same_municipality,
)
from municipal_framework.run_values import as_int, is_true
from municipal_framework.status_rules import RunState

CONTRACT = {
    "analytical_contract_version": "1.0.0",
    "dependencies": (),
    "accepted_states": {
        RunState.COMPLETE,
        RunState.COMPLETE_WITH_LIMITATIONS,
        RunState.COMPLETE_WITH_PROJECTION_LIMITATIONS,
    },
    "description": "Observed population series, reconstruction and cohort projection scenarios.",
}
PROJECTION_FILES = frozenset({"projection.csv", "opening_stock.csv"})
HISTORY_FILES = frozenset(
    {"annual.csv", "validation.json", "run_identity.json", "evidence.json", "sources.json"}
)


def contract_mode(result_dir, files=None):
    """Say whether the output has a projection or only the history; None for other outputs."""
    result_dir = Path(result_dir)
    if files is None:
        files = [path.name for path in result_dir.iterdir()] if result_dir.is_dir() else []
    names = set(files)
    if names & {*PROJECTION_FILES, "projection_groups.csv"}:
        return "projection"
    if not {"annual.csv", "validation.json", "run_identity.json"} <= names:
        return None
    header = header_line(result_dir / "annual.csv")
    return "history_only" if "population" in header and "budget_stage" not in header else None


def identifies(names, result_dir):
    """Whether the files are a demography run; a history has no file name of its own."""
    if PROJECTION_FILES <= names:
        return True
    return (
        HISTORY_FILES <= names
        and "parameters.json" not in names
        and contract_mode(result_dir, names) == "history_only"
    )


def requested_years(candidate):
    """The observed years the run was asked for."""
    first, last = candidate.get("request_first"), candidate.get("request_last")
    if first is None or last is None:
        request = (candidate.get("identity") or {}).get("request") or {}
        first, last = request.get("first"), request.get("last")
    return as_int(first), as_int(last)


def years_with_population(result_dir):
    return sorted(
        {
            int(row["year"])
            for row in read_csv_optional(result_dir / "annual.csv")
            if str(row.get("year", "")).isdigit() and (row.get("population") or "").strip()
        }
    )


def validate(run_dir, checkpoint, result_dir, files):
    """Return the checked run, or raise ValueError when it cannot be used."""
    if contract_mode(result_dir, files) == "history_only":
        return _validate_history(run_dir, checkpoint, result_dir, files)
    candidate = calculation("housing_demand")._validate_demography_candidate(run_dir)
    candidate["projection_available"] = True
    if isinstance(candidate.get("identity"), dict):
        request = candidate["identity"].get("request") or {}
        candidate["request_first"] = request.get("first")
        candidate["request_last"] = request.get("last")
    candidate["observed_years"] = years_with_population(result_dir)
    return candidate


def _refuse(run_dir, reason):
    raise ValueError(f"History-only demography {reason}: {run_dir}")


def _validate_history(run_dir, checkpoint, result_dir, files):
    if missing := HISTORY_FILES - set(files):
        _refuse(run_dir, f"run lacks required outputs {sorted(missing)}")
    validation = read_json(result_dir / "validation.json")
    state = _checked_state(run_dir, checkpoint.get("state"), validation.get("status"))
    identity = read_json(result_dir / "run_identity.json")
    first, last = _checked_request(run_dir, identity)
    municipality = municipality_identity("demography", result_dir)
    if not same_municipality(identity["request"]["municipality"], municipality):
        _refuse(run_dir, "municipality identity differs")
    evidence = read_json(result_dir / "evidence.json")
    recorded = evidence.get("municipality") if isinstance(evidence, dict) else None
    if not same_municipality(recorded, municipality):
        _refuse(run_dir, "evidence municipality differs")
    sources = read_json(result_dir / "sources.json")
    if not isinstance(sources.get("verified_objects"), dict):
        _refuse(run_dir, "sources.json lacks verified_objects")
    annual = read_csv(result_dir / "annual.csv")
    observed = _checked_population(run_dir, annual)
    return {
        "kind": "demography",
        "path": run_dir,
        "result_dir": result_dir,
        "checkpoint": checkpoint,
        "validation": validation,
        "evidence": evidence,
        "parameters": {},
        "identity": identity,
        "sources": sources,
        "municipality": municipality,
        "fingerprint": checkpoint.get("analytical_fingerprint") or checkpoint.get("fingerprint"),
        "state": state,
        "validation_status": state,
        "projection_available": False,
        "request_first": first,
        "request_last": last,
        "opening_year": max(observed),
        "closing_year": max(observed),
        "end_year": None,
        "observed_population_by_year": observed,
        "observed_population_territorial_break": {
            int(row["year"]): is_true(row.get("territorial_break", ""))
            for row in annual
            if str(row.get("year", "")).isdigit()
        },
        "observed_years": sorted(observed),
    }


def _checked_state(run_dir, state, validation_status):
    accepted = CONTRACT["accepted_states"]
    if state not in accepted:
        _refuse(run_dir, f"run state {state!r} is not reusable")
    if validation_status not in accepted:
        _refuse(run_dir, f"validation status {validation_status!r} is not accepted")
    if validation_status != state:
        _refuse(run_dir, f"checkpoint state {state!r} conflicts with validation status")
    return state


def _checked_request(run_dir, identity):
    """The first and the last requested year of a run without a projection."""
    request = identity.get("request") if isinstance(identity, dict) else None
    if not isinstance(request, dict) or not isinstance(request.get("municipality"), dict):
        _refuse(run_dir, "run identity lacks request contract")
    if request.get("horizon") is not None:
        _refuse(
            run_dir, "run identity declares a projection horizon without projection outputs"
        )
    try:
        first, last = int(request["first"]), int(request["last"])
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(
            f"History-only demography run lacks supported request years: {run_dir}"
        ) from error
    if first > last:
        _refuse(run_dir, "request first exceeds last")
    return first, last


def _checked_population(run_dir, annual):
    """Observed population by year; at least one year must have it."""
    if not annual or not {"year", "population"} <= set(annual[0]):
        _refuse(run_dir, "annual.csv uses unsupported contract")
    observed = {}
    for row in annual:
        year = (row.get("year") or "").strip()
        population = (row.get("population") or "").strip()
        if not year.isdigit() or not population:
            continue
        try:
            value = float(population)
        except ValueError as error:
            raise ValueError(f"Invalid demography annual population: {population}") from error
        if value < 0:
            raise ValueError(f"Negative demography annual population: {run_dir}")
        observed[int(year)] = value
    if not observed:
        _refuse(run_dir, "run has no usable observed population")
    return observed
