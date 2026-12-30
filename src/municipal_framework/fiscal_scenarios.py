"""Conditional fiscal implications of validated Czech demographic scenarios."""

import csv
import hashlib
import json
import logging
import platform
import re
import unicodedata
from decimal import Decimal, InvalidOperation
from importlib.metadata import version
from pathlib import Path

from municipal_framework import dependencies
from municipal_framework.cz import rud_rules, rud_sources
from municipal_framework.cz.demography_sources import write_json
from municipal_framework.diagnostics import write_csv
from municipal_framework.profile import sha256
from municipal_framework.rud import json_ready

LOG = logging.getLogger(__name__)
EXECUTION_METADATA_FILE = "execution.json"
ANALYTICAL_OUTPUT_FILES = {
    "annual.csv",
    "constant_population_baseline.csv",
    "sensitivity.csv",
    "horizon_summary.csv",
    "effects_summary.csv",
    "tax_base_comparison.csv",
    "validation.json",
    "evidence.json",
    "parameters.json",
    "sources.json",
    "run_identity.json",
    "report.md",
}
REQUIRED_OUTPUT_FILES = ANALYTICAL_OUTPUT_FILES | {EXECUTION_METADATA_FILE}
ACCEPTED_STATES = {"complete", "complete_with_limitations"}
DEFAULT_TAX_BASE_GROWTH_SENSITIVITIES = (-1.0, 1.0)
ZERO = Decimal(0)
ONE = Decimal(1)
D100 = Decimal(100)


def _dec(value):
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError) as error:
        raise ValueError(f"Invalid decimal value: {value!r}") from error
    if not result.is_finite():
        raise ValueError(f"Non-finite decimal value: {value!r}")
    return result


def _normalized(text):
    return "".join(
        char
        for char in unicodedata.normalize("NFKD", str(text).casefold())
        if not unicodedata.combining(char)
    ).strip()


def _stable_slug(value):
    text = str(value)
    text = text.replace("+", "_plus_").replace("-", "_minus_")
    text = re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_")
    return text or "value"


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _read_csv(path):
    with Path(path).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def _write_table(path, fields, rows):
    if rows:
        write_csv(path, [{field: row.get(field) for field in fields} for row in rows])
    else:
        path.write_text(";".join(fields) + "\n", encoding="utf-8")


def _checkpoint_result(run_dir):
    checkpoint_path = Path(run_dir) / "checkpoint.json"
    if not checkpoint_path.is_file():
        raise ValueError(f"Run directory lacks checkpoint.json: {run_dir}")
    checkpoint = _read_json(checkpoint_path)
    if not checkpoint.get("result_directory"):
        raise ValueError(f"Checkpoint lacks result_directory: {run_dir}")
    result_dir = Path(run_dir) / checkpoint["result_directory"]
    if not result_dir.is_dir():
        raise ValueError(f"Checkpoint result directory is missing: {result_dir}")
    files = checkpoint.get("files") or {}
    if not files:
        raise ValueError(f"Checkpoint has no verified output inventory: {run_dir}")
    for name, expected in files.items():
        path = result_dir / name
        if not path.is_file():
            raise ValueError(f"Checkpoint output is missing: {path}")
        if sha256(path) != expected:
            raise ValueError(f"Checkpoint output hash differs: {path}")
    return checkpoint, result_dir


def _required_files(kind):
    if kind == "demography":
        return {
            "annual.csv",
            "projection.csv",
            "projection_groups.csv",
            "opening_stock.csv",
            "scenario_parameters.json",
            "validation.json",
            "evidence.json",
            "run_identity.json",
            "sources.json",
        }
    if kind == "finance":
        return {
            "annual.csv",
            "validation.json",
            "parameters.json",
            "evidence.json",
            "run_identity.json",
        }
    return {
        "periods.csv",
        "validation.json",
        "parameters.json",
        "evidence.json",
        "model_basis.csv",
        "sources.json",
        "run_identity.json",
    }


def _detect_kind(result_dir):
    if (result_dir / "periods.csv").is_file() and (result_dir / "validation.json").is_file():
        return "rud"
    if (
        (result_dir / "projection.csv").is_file()
        and (result_dir / "opening_stock.csv").is_file()
        and (result_dir / "projection_groups.csv").is_file()
    ):
        return "demography"
    annual_path = result_dir / "annual.csv"
    if (
        annual_path.is_file()
        and (result_dir / "parameters.json").is_file()
        and (result_dir / "validation.json").is_file()
    ):
        header_line = annual_path.read_text(encoding="utf-8").splitlines()[0]
        if "budget_stage" in header_line and "tax_revenue_czk_nominal" in header_line:
            return "finance"
    return None


def _municipality_of(kind, result_dir):
    if kind == "demography":
        evidence = _read_json(result_dir / "evidence.json")
        return evidence.get("municipality")
    parameters = _read_json(result_dir / "parameters.json")
    return parameters.get("municipality")


ACCEPTED_STATES_BY_KIND = {
    "demography": {
        "complete",
        "complete_with_limitations",
        "complete_with_projection_limitations",
    },
    "finance": ACCEPTED_STATES,
    "rud": ACCEPTED_STATES,
}
RUD_VERIFICATION_STATUSES = {
    "resolved_documented_scope_differences",
    "partial_documented_scope_differences",
}
FINANCE_CONTRACT_MARKERS = (
    "audit_summary",
    "population_exposure",
    "functional_reconciliation",
    "functional_reconciliation_coverage",
    "debt_metric_definition",
    "peer_comparison",
)
FINANCE_OPTIONAL_OUTPUTS = (
    "functional_reconciliation.csv",
    "peer_comparison.csv",
    "peer_validation.csv",
    "peer_annual.csv",
)


def _run_label(run_dir, runs_root):
    run_path = Path(run_dir).resolve()
    try:
        relative = run_path.relative_to(Path(runs_root).resolve())
        return f"runs/{relative.as_posix()}"
    except ValueError:
        return _display_path(run_path)


def _clean_reason(message, run_dir, label):
    text = str(message)
    for value in {str(run_dir), str(Path(run_dir).resolve())}:
        text = text.replace(value, label)
    return text


def _municipality_consistency(kind, result_dir, identity_request):
    identity_municipality = identity_request.get("municipality")
    if not isinstance(identity_municipality, dict) or not identity_municipality.get("code"):
        raise ValueError("Run identity request lacks municipality identity")
    municipality = _municipality_of(kind, result_dir)
    if not isinstance(municipality, dict) or not municipality.get("code"):
        raise ValueError("Run lacks municipality identity")
    if str(identity_municipality["code"]) != str(municipality["code"]):
        raise ValueError(
            "Run identity municipality code differs from domain output municipality identity"
        )
    for field in ("name", "district"):
        left = identity_municipality.get(field)
        right = municipality.get(field)
        if left and right and _normalized(left) != _normalized(right):
            raise ValueError(f"Run identity municipality {field} differs from domain outputs")
    for name in ("parameters.json", "evidence.json"):
        path = result_dir / name
        if not path.is_file():
            continue
        payload = _read_json(path)
        other = payload.get("municipality") if isinstance(payload, dict) else None
        if isinstance(other, dict) and other.get("code"):
            if str(other["code"]) != str(identity_municipality["code"]):
                raise ValueError(f"Run {name} municipality differs from run_identity request")
    return municipality


def _validate_candidate(run_dir, runs_root=None):
    checkpoint, result_dir = _checkpoint_result(run_dir)
    if (
        dependencies.demography_contract_mode(result_dir) == "history_only"
        and (result_dir / "run_identity.json").is_file()
    ):
        identity = _read_json(result_dir / "run_identity.json")
        request = identity.get("request") if isinstance(identity, dict) else {}
        if isinstance(request, dict) and request.get("horizon") is None:
            raise ValueError(
                "History-only demography run lacks cohort projection required by this workflow"
            )
    kind = _detect_kind(result_dir)
    if kind is None:
        raise ValueError(f"Run is not a supported analytical dependency: {run_dir}")
    required = _required_files(kind)
    files = checkpoint.get("files") or {}
    missing = required - files.keys()
    if missing:
        raise ValueError(f"Run checkpoint lacks required outputs {sorted(missing)}: {run_dir}")
    actual_files = {path.name for path in result_dir.iterdir() if path.is_file()}
    if actual_files != set(files):
        raise ValueError(
            "Run checkpoint inventory differs from result directory "
            f"(unlisted={sorted(actual_files - set(files))}, "
            f"missing={sorted(set(files) - actual_files)}): {run_dir}"
        )
    accepted_states = ACCEPTED_STATES_BY_KIND[kind]
    checkpoint_state = checkpoint.get("state")
    if checkpoint_state not in accepted_states:
        raise ValueError(
            f"Run state {checkpoint_state!r} is not reusable for {kind}: {run_dir}"
        )
    validation = _read_json(result_dir / "validation.json")
    validation_status = validation.get("status")
    if validation_status not in accepted_states:
        raise ValueError(
            f"Run validation status {validation_status!r} is not accepted for {kind}: {run_dir}"
        )
    if validation_status != checkpoint_state:
        raise ValueError(
            f"Run checkpoint state {checkpoint_state!r} conflicts with validation status "
            f"{validation_status!r}: {run_dir}"
        )
    identity = _read_json(result_dir / "run_identity.json")
    if not isinstance(identity, dict) or not isinstance(identity.get("request"), dict):
        raise ValueError(f"Run run_identity.json lacks request contract: {run_dir}")
    request = identity["request"]
    municipality = _municipality_consistency(kind, result_dir, request)
    candidate = {
        "kind": kind,
        "path": run_dir,
        "result_dir": result_dir,
        "checkpoint": checkpoint,
        "validation": validation,
        "identity": identity,
        "request": request,
        "municipality": municipality,
        "fingerprint": checkpoint.get("fingerprint"),
        "state": checkpoint_state,
        "validation_status": validation_status,
        "files": files,
    }
    if kind == "demography":
        params = _read_json(result_dir / "scenario_parameters.json")
        try:
            opening_year = int(params["opening_year"])
            end_year = int(params["end_year"])
            request_first = int(request["first"])
            request_last = int(request["last"])
            request_horizon = int(request["horizon"])
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(
                f"Demography run lacks supported request/contract fields: {run_dir}"
            ) from error
        if opening_year >= end_year:
            raise ValueError(f"Demography run has invalid opening/end years: {run_dir}")
        if request_horizon != end_year:
            raise ValueError(
                "Demography run_identity horizon differs from scenario_parameters end_year: "
                f"{run_dir}"
            )
        if request_first > request_last:
            raise ValueError(f"Demography run request first year exceeds last: {run_dir}")
        if request_last != opening_year:
            raise ValueError(
                "Demography run opening year differs from observed last year in run identity: "
                f"{run_dir}"
            )
        annual = _read_csv(result_dir / "annual.csv")
        observed_years = [
            int(row["year"])
            for row in annual
            if (row.get("year") or "").isdigit() and (row.get("population") or "").strip()
        ]
        if not observed_years:
            raise ValueError(f"Demography run has no usable observed annual population: {run_dir}")
        closing_year = max(observed_years)
        if closing_year != opening_year:
            raise ValueError(
                "Demography run has stale or inconsistent opening year "
                f"({opening_year}) relative to observed closing year ({closing_year}): {run_dir}"
            )
        projection_path = result_dir / "projection.csv"
        if not projection_path.read_text(encoding="utf-8").strip():
            raise ValueError(f"Demography projection.csv is empty: {run_dir}")
        projection = _read_csv(projection_path)
        required_projection_fields = {
            "scenario",
            "reference_date",
            "opening_population",
            "closing_population",
        }
        if not projection or not required_projection_fields <= set(projection[0]):
            raise ValueError(
                f"Demography projection.csv uses an unsupported contract: {run_dir}"
            )
        projection_years = {
            int(str(row.get("reference_date") or "")[:4])
            for row in projection
            if str(row.get("reference_date") or "")[:4].isdigit()
        }
        expected_years = set(range(opening_year + 1, end_year + 1))
        if not expected_years <= projection_years:
            raise ValueError(
                f"Demography projection does not cover its declared horizon: {run_dir}"
            )
        candidate.update(
            opening_year=opening_year,
            end_year=end_year,
            closing_year=closing_year,
        )
    elif kind == "finance":
        try:
            request_first = int(request["first"])
            request_last = int(request["last"])
            price_base_year = int(request["price_base_year"])
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(
                f"Finance run lacks supported request/contract fields: {run_dir}"
            ) from error
        classification = request.get("classification")
        if not isinstance(classification, dict) or not classification.get("version"):
            raise ValueError(
                f"Finance run lacks supported classification contract: {run_dir}"
            )
        if request_first > request_last:
            raise ValueError(f"Finance run request first year exceeds last: {run_dir}")
        annual = _read_csv(result_dir / "annual.csv")
        actual_years = []
        for row in annual:
            if row.get("budget_stage") != "actual" or not (row.get("year") or "").isdigit():
                continue
            tax = row.get("tax_revenue_czk_nominal")
            total = row.get("total_revenue_czk_nominal")
            if tax in (None, "") and total in (None, ""):
                continue
            try:
                if tax not in (None, ""):
                    _dec(tax)
                if total not in (None, ""):
                    _dec(total)
            except ValueError:
                continue
            year = int(row["year"])
            if year < request_first or year > request_last:
                continue
            actual_years.append(year)
        if not actual_years:
            raise ValueError(f"Finance run has no usable actual-year data: {run_dir}")
        latest_actual_year = max(actual_years)
        contract_score = sum(
            1 for marker in FINANCE_CONTRACT_MARKERS if marker in validation
        ) + sum(1 for name in FINANCE_OPTIONAL_OUTPUTS if name in files)
        candidate.update(
            request_first=request_first,
            request_last=request_last,
            price_base_year=price_base_year,
            latest_actual_year=latest_actual_year,
            contract_score=contract_score,
        )
    else:
        try:
            request_first = int(request["first"])
            request_last = int(request["last"])
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(
                f"RUD run lacks supported request/contract fields: {run_dir}"
            ) from error
        if not request.get("as_of_date"):
            raise ValueError(f"RUD run request lacks as_of_date: {run_dir}")
        if request_first > request_last:
            raise ValueError(f"RUD run request first year exceeds last: {run_dir}")
        request_periods = request.get("periods")
        if not isinstance(request_periods, list):
            raise ValueError(f"RUD run_identity request lacks periods: {run_dir}")
        request_period_ids = [
            item.get("period_id") for item in request_periods if isinstance(item, dict)
        ]
        periods = _read_csv(result_dir / "periods.csv")
        required_period_fields = {
            "period_id",
            "regime_id",
            "allocation_year",
            "period_start",
            "period_end",
        }
        if not periods or not required_period_fields <= set(periods[0]):
            raise ValueError(f"RUD run periods.csv uses an unsupported contract: {run_dir}")
        period_ids = [row["period_id"] for row in periods]
        if len(set(period_ids)) != len(period_ids):
            raise ValueError(f"RUD run periods.csv contains duplicate period IDs: {run_dir}")
        if set(period_ids) != {str(item) for item in request_period_ids}:
            raise ValueError(
                f"RUD run_identity periods differ from periods.csv inventory: {run_dir}"
            )
        validation_periods = validation.get("periods_processed")
        if validation_periods is not None and set(validation_periods) != set(period_ids):
            raise ValueError(
                f"RUD validation periods differ from periods.csv inventory: {run_dir}"
            )
        for row in periods:
            if row.get("municipality_code") and str(row["municipality_code"]) != str(
                municipality["code"]
            ):
                raise ValueError(f"RUD periods.csv municipality mismatch: {run_dir}")
            if not row.get("regime_id"):
                raise ValueError(f"RUD periods.csv row lacks regime_id: {run_dir}")
        parameters = _read_json(result_dir / "parameters.json")
        regimes = {
            item.get("id"): item
            for item in parameters.get("regimes", [])
            if isinstance(item, dict) and item.get("id")
        }
        period_reference_years = {}
        for row in periods:
            regime = regimes.get(row["regime_id"])
            reference = (
                (regime or {}).get("reference_dates", {}).get("population")
                if isinstance(regime, dict)
                else None
            )
            if not isinstance(reference, str) or not reference[:4].isdigit():
                raise ValueError(
                    f"RUD run parameters lack population reference date for regime "
                    f"{row['regime_id']}: {run_dir}"
                )
            period_reference_years[row["period_id"]] = int(reference[:4])
        model_meta = validation.get("model_tax_base") or {}
        if model_meta.get("source_id") != "fa_statutory_gross_revenue":
            raise ValueError(
                f"RUD run does not use the verified statutory gross-revenue basis: {run_dir}"
            )
        verification = (
            model_meta.get("source_verification")
            or validation.get("tax_base_source_verification")
            or {}
        )
        if verification.get("status") not in RUD_VERIFICATION_STATUSES:
            raise ValueError(
                "RUD run lacks a resolved or partial documented statutory tax-base "
                f"comparison: {run_dir}"
            )
        if model_meta.get("comparison_covers_model_years") is False:
            raise ValueError(
                f"RUD run tax-base comparison does not cover its model base years: {run_dir}"
            )
        candidate.update(
            request_first=request_first,
            request_last=request_last,
            periods=periods,
            period_reference_years=period_reference_years,
            verification_status=verification.get("status"),
            contract_score=1 if model_meta.get("comparison_covers_model_years") else 0,
            latest_period=max(
                periods,
                key=lambda row: (
                    int(row["allocation_year"]),
                    row["period_end"],
                    row["period_id"],
                ),
            ),
        )
    return candidate


def _municipality_matches(municipality, query, district):
    if re.fullmatch(r"[0-9]{6}", str(query).strip()):
        if municipality.get("code") != str(query).strip():
            return False
    elif _normalized(municipality.get("name")) != _normalized(query):
        return False
    if district and _normalized(municipality.get("district")) != _normalized(district):
        return False
    return True


def _display_path(path):
    path = Path(path).resolve()
    try:
        return path.relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _candidate_summary(candidate):
    summary = {
        "kind": candidate["kind"],
        "result_directory": candidate["checkpoint"].get("result_directory"),
        "fingerprint": candidate["fingerprint"],
        "state": candidate["state"],
        "validation_status": candidate["validation_status"],
        "municipality": candidate["municipality"],
    }
    if candidate["kind"] == "demography":
        summary.update(
            opening_year=candidate["opening_year"],
            closing_year=candidate["closing_year"],
            end_year=candidate["end_year"],
        )
    elif candidate["kind"] == "finance":
        summary.update(
            request_last=candidate["request_last"],
            price_base_year=candidate["price_base_year"],
            latest_actual_year=candidate["latest_actual_year"],
            contract_score=candidate["contract_score"],
        )
    else:
        period = candidate.get("baseline_period") or candidate["latest_period"]
        summary.update(
            request_last=candidate["request_last"],
            selected_period_id=period["period_id"],
            selected_period_population_reference_year=candidate[
                "period_reference_years"
            ].get(period["period_id"]),
            verification_status=candidate["verification_status"],
            contract_score=candidate["contract_score"],
        )
    return summary


def _demography_rank(candidate, requested_to):
    state_priority = {
        "complete": 2,
        "complete_with_limitations": 1,
        "complete_with_projection_limitations": 0,
    }.get(candidate["state"], 0)
    horizon_rank = -candidate["end_year"] if requested_to is not None else candidate[
        "end_year"
    ]
    return (
        candidate["opening_year"],
        horizon_rank,
        candidate["closing_year"],
        state_priority,
        str(candidate["fingerprint"]),
        candidate["path"].as_posix(),
    )


def _finance_rank(candidate):
    state_priority = 1 if candidate["state"] == "complete" else 0
    return (
        candidate["contract_score"],
        candidate["request_last"],
        candidate["price_base_year"],
        candidate["latest_actual_year"],
        state_priority,
        str(candidate["fingerprint"]),
        candidate["path"].as_posix(),
    )


def _rud_aligned_period(candidate, desired_population_reference_year):
    aligned = [
        period
        for period in candidate["periods"]
        if candidate["period_reference_years"].get(period["period_id"])
        == desired_population_reference_year
    ]
    if not aligned:
        return None
    return max(
        aligned,
        key=lambda row: (
            int(row["allocation_year"]),
            row["period_end"],
            row["period_id"],
        ),
    )


def _rud_rank(candidate, baseline_period):
    verification_priority = (
        1
        if candidate["verification_status"] == "resolved_documented_scope_differences"
        else 0
    )
    return (
        verification_priority,
        int(baseline_period["allocation_year"]),
        baseline_period["period_end"],
        candidate["contract_score"],
        str(candidate["fingerprint"]),
        candidate["path"].as_posix(),
    )


def _reject_record(run_dir, runs_root, reason, *, fingerprint=None, kind=None):
    record = {
        "path": _run_label(run_dir, runs_root),
        "reason": reason,
    }
    if fingerprint is not None:
        record["fingerprint"] = fingerprint
    if kind is not None:
        record["kind"] = kind
    return record


def resolve_dependencies(
    query,
    *,
    district,
    runs_root,
    demography_run=None,
    finance_run=None,
    rud_run=None,
    requested_to=None,
):
    runs_root = Path(runs_root)
    explicit = {
        "demography": demography_run,
        "finance": finance_run,
        "rud": rud_run,
    }
    scanned_run_dirs, _nested = dependencies.discover_run_directories(
        runs_root, [path for path in explicit.values() if path is not None]
    )
    candidates, rejected = [], []
    relevant_kinds = {"demography", "finance", "rud", None}
    for run_dir in sorted(scanned_run_dirs, key=lambda item: item.as_posix()):
        # Other analytical outputs and composite results may live below the runs
        # root; they are results, not fiscal dependencies, and must not perturb
        # provenance or hashes. Internal nested workflow runs were already
        # excluded by shared discovery.
        try:
            preview_kind = dependencies.preview_kind(run_dir)
        except (ValueError, KeyError, OSError, json.JSONDecodeError):
            preview_kind = None
        if preview_kind not in relevant_kinds:
            continue
        label = _run_label(run_dir, runs_root)
        try:
            preview_checkpoint = _read_json(run_dir / "checkpoint.json")
            preview_result = run_dir / str(preview_checkpoint.get("result_directory") or "")
            if (
                preview_kind == "demography"
                and preview_result.is_dir()
                and dependencies.demography_contract_mode(preview_result)
                == "history_only"
            ):
                rejected.append(
                    _reject_record(
                        run_dir,
                        runs_root,
                        "history-only demography run lacks cohort projection required by "
                        "fiscal scenarios",
                        fingerprint=preview_checkpoint.get("fingerprint"),
                        kind="demography",
                    )
                )
                continue
        except (ValueError, KeyError, OSError, json.JSONDecodeError):
            pass
        try:
            candidate = _validate_candidate(run_dir, runs_root)
        except (ValueError, KeyError, json.JSONDecodeError, OSError) as error:
            rejected.append(
                _reject_record(
                    run_dir,
                    runs_root,
                    _clean_reason(error, run_dir, label),
                )
            )
            continue
        if not _municipality_matches(candidate["municipality"], query, district):
            continue
        candidates.append(candidate)
    if candidates:
        codes = {
            candidate["municipality"]["code"]
            for candidate in candidates
            if _municipality_matches(candidate["municipality"], query, district)
        }
        if len(codes) > 1 and not district and not re.fullmatch(r"[0-9]{6}", str(query)):
            details = ", ".join(
                f"{candidate['municipality']['name']} "
                f"({candidate['municipality']['district']}, {candidate['municipality']['code']})"
                for candidate in candidates[:10]
            )
            raise ValueError(
                f"Municipality {query!r} matches multiple places: {details}; "
                "specify district or code"
            )
    selected = {}
    decisions = {}

    def explicit_candidate(kind):
        explicit_path = explicit[kind]
        explicit_resolved = Path(explicit_path).resolve()
        kind_candidates = [item for item in candidates if item["kind"] == kind]
        match = next(
            (
                item
                for item in kind_candidates
                if item["path"].resolve() == explicit_resolved
            ),
            None,
        )
        if match is None:
            errors = [
                item
                for item in rejected
                if item["path"] == _run_label(explicit_path, runs_root)
            ]
            if errors:
                raise ValueError(
                    f"Explicit {kind} run is not a valid reusable dependency: "
                    f"{errors[0]['reason']}"
                )
            raise ValueError(
                f"Explicit {kind} run does not match municipality/dependency kind: "
                f"{explicit_path}"
            )
        if not _municipality_matches(match["municipality"], query, district):
            raise ValueError(
                f"Explicit {kind} run belongs to another municipality: "
                f"{match['municipality']}"
            )
        return match

    demography_candidates = [item for item in candidates if item["kind"] == "demography"]
    if explicit["demography"] is not None:
        selected_demography = explicit_candidate("demography")
        if (
            requested_to is not None
            and selected_demography["end_year"] < requested_to
        ):
            raise ValueError(
                f"Explicit demography run ends in {selected_demography['end_year']}, "
                f"before requested horizon {requested_to}"
            )
    else:
        if not demography_candidates:
            errors = [item for item in rejected if "demography" in item["reason"].lower()]
            detail = f"; rejected: {errors[:3]}" if errors else ""
            raise ValueError(
                f"No validated reusable demography run found for {query!r} under "
                f"{runs_root}{detail}. Create one with municipal-framework demography "
                f"<municipality> --to YEAR --out runs/<name>."
            )
        eligible = []
        for candidate in demography_candidates:
            if requested_to is not None and candidate["end_year"] < requested_to:
                rejected.append(
                    _reject_record(
                        candidate["path"],
                        runs_root,
                        f"demography projection ends in {candidate['end_year']}, "
                        f"before requested horizon {requested_to}",
                        fingerprint=candidate["fingerprint"],
                        kind="demography",
                    )
                )
                continue
            eligible.append(candidate)
        if not eligible:
            raise ValueError(
                f"No validated demography run extends to requested horizon {requested_to} "
                f"for {query!r} under {runs_root}"
            )
        selected_demography = max(
            eligible, key=lambda item: _demography_rank(item, requested_to)
        )
    first_fiscal_year = selected_demography["opening_year"] + 1
    if requested_to is not None and requested_to < first_fiscal_year:
        raise ValueError(
            f"Requested horizon {requested_to} precedes first fiscal year {first_fiscal_year}"
        )
    latest_opening_year = max(
        (item["opening_year"] for item in demography_candidates),
        default=selected_demography["opening_year"],
    )
    stale_opening_year = selected_demography["opening_year"] < latest_opening_year
    if stale_opening_year:
        rejected.append(
            _reject_record(
                selected_demography["path"],
                runs_root,
                "selected demography opening year "
                f"{selected_demography['opening_year']} is older than latest available "
                f"opening year {latest_opening_year}; retained with explicit limitation",
                fingerprint=selected_demography["fingerprint"],
                kind="demography",
            )
        )
    selected["demography"] = selected_demography
    decisions["demography"] = {
        "selection_rule": (
            "latest opening year, then smallest projection horizon covering requested "
            "to year (or largest horizon when no to year requested), then closing year, "
            "validation completeness and deterministic identity"
        ),
        "requested_to": requested_to,
        "selected_opening_year": selected_demography["opening_year"],
        "selected_end_year": selected_demography["end_year"],
        "latest_available_opening_year": latest_opening_year,
        "stale_opening_year": stale_opening_year,
        "closing_year": selected_demography["closing_year"],
        "alternatives_considered": [
            {
                "fingerprint": item["fingerprint"],
                "opening_year": item["opening_year"],
                "end_year": item["end_year"],
                "closing_year": item["closing_year"],
                "state": item["state"],
                "selected": item is selected_demography,
            }
            for item in sorted(
                demography_candidates,
                key=lambda item: str(item["fingerprint"]),
            )
        ],
    }

    finance_candidates = [item for item in candidates if item["kind"] == "finance"]
    closing_year = selected_demography["closing_year"]
    compatible_finance = []
    for candidate in finance_candidates:
        reasons = []
        if candidate["request_last"] < closing_year:
            reasons.append(
                f"request last year {candidate['request_last']} precedes demography "
                f"closing year {closing_year}"
            )
        if candidate["latest_actual_year"] < closing_year:
            reasons.append(
                f"latest usable actual year {candidate['latest_actual_year']} precedes "
                f"demography closing year {closing_year}"
            )
        if reasons:
            if not (
                explicit["finance"] is not None
                and candidate["path"].resolve() == Path(explicit["finance"]).resolve()
            ):
                rejected.append(
                    _reject_record(
                        candidate["path"],
                        runs_root,
                        "finance run incompatible with requested closing year: "
                        + "; ".join(reasons),
                        fingerprint=candidate["fingerprint"],
                        kind="finance",
                    )
                )
            continue
        compatible_finance.append(candidate)
    if explicit["finance"] is not None:
        selected_finance = explicit_candidate("finance")
        if selected_finance not in compatible_finance:
            raise ValueError(
                "Explicit finance run is incompatible with demography closing year "
                f"{closing_year}: {explicit['finance']}"
            )
    else:
        if not compatible_finance:
            relevant = [
                item
                for item in rejected
                if item.get("kind") == "finance"
                or "finance" in item.get("reason", "").lower()
            ] or rejected
            detail = "; ".join(
                f"{item['path']}: {item['reason']}" for item in relevant[-3:]
            )
            raise ValueError(
                f"No validated reusable finance run covers closing year {closing_year} "
                f"for {query!r} under {runs_root}"
                + (f" (rejected: {detail})" if detail else "")
                + ". Create one with municipal-framework finance <municipality> "
                "--out runs/<name>."
            )
        selected_finance = max(compatible_finance, key=_finance_rank)
    selected["finance"] = selected_finance
    decisions["finance"] = {
        "selection_rule": (
            "compatible with demography closing year; then richest supported contract "
            "and validation markers, latest requested window, price-base year, usable "
            "actual year, validation completeness and deterministic identity"
        ),
        "required_closing_year": closing_year,
        "selected_request_last": selected_finance["request_last"],
        "selected_latest_actual_year": selected_finance["latest_actual_year"],
        "selected_price_base_year": selected_finance["price_base_year"],
        "selected_contract_score": selected_finance["contract_score"],
        "alternatives_considered": [
            {
                "fingerprint": item["fingerprint"],
                "request_last": item["request_last"],
                "price_base_year": item["price_base_year"],
                "latest_actual_year": item["latest_actual_year"],
                "contract_score": item["contract_score"],
                "state": item["state"],
                "selected": item is selected_finance,
            }
            for item in sorted(
                finance_candidates, key=lambda item: str(item["fingerprint"])
            )
        ],
    }

    rud_candidates = [item for item in candidates if item["kind"] == "rud"]
    desired_population_reference_year = selected_demography["opening_year"] + 1
    aligned_rud = []
    for candidate in rud_candidates:
        aligned_period = _rud_aligned_period(
            candidate, desired_population_reference_year
        )
        if aligned_period is None:
            reference_years = sorted(set(candidate["period_reference_years"].values()))
            reason = (
                "RUD run has no verified period whose population reference year matches "
                f"first fiscal year {desired_population_reference_year} "
                f"(available: {reference_years})"
            )
            if not (
                explicit["rud"] is not None
                and candidate["path"].resolve() == Path(explicit["rud"]).resolve()
            ):
                rejected.append(
                    _reject_record(
                        candidate["path"],
                        runs_root,
                        reason,
                        fingerprint=candidate["fingerprint"],
                        kind="rud",
                    )
                )
            continue
        candidate["baseline_period"] = aligned_period
        aligned_rud.append(candidate)
    if explicit["rud"] is not None:
        selected_rud = explicit_candidate("rud")
        if selected_rud not in aligned_rud:
            raise ValueError(
                "Explicit RUD run is incompatible with first fiscal year "
                f"{desired_population_reference_year}: {explicit['rud']}"
            )
    else:
        if not aligned_rud:
            detail = "; ".join(
                [
                    f"{item['path']}: {item['reason']}"
                    for item in rejected
                    if item.get("kind") == "rud"
                    or "RUD" in item.get("reason", "")
                    or "rud" in item.get("reason", "")
                ][:3]
            )
            raise ValueError(
                f"No validated reusable RUD run covers first fiscal year "
                f"{desired_population_reference_year} for {query!r} under {runs_root}"
                + (f" (rejected: {detail})" if detail else "")
                + ". Create one with municipal-framework rud <municipality> "
                "--as-of YYYY-MM-DD --out runs/<name>."
            )
        selected_rud = max(
            aligned_rud,
            key=lambda item: _rud_rank(item, item["baseline_period"]),
        )
    selected["rud"] = selected_rud
    decisions["rud"] = {
        "selection_rule": (
            "verified period population reference year must match first fiscal year; "
            "then resolved full comparison over partial, latest allocation period, "
            "supported contract coverage and deterministic identity"
        ),
        "required_population_reference_year": desired_population_reference_year,
        "selected_period_id": selected_rud["baseline_period"]["period_id"],
        "selected_period_end": selected_rud["baseline_period"]["period_end"],
        "selected_verification_status": selected_rud["verification_status"],
        "alternatives_considered": [
            {
                "fingerprint": item["fingerprint"],
                "period_id": item.get("baseline_period", item["latest_period"])[
                    "period_id"
                ],
                "population_reference_year": item["period_reference_years"].get(
                    item.get("baseline_period", item["latest_period"])["period_id"]
                ),
                "verification_status": item["verification_status"],
                "selected": item is selected_rud,
            }
            for item in sorted(rud_candidates, key=lambda item: str(item["fingerprint"]))
        ],
    }

    candidate_counts = {
        kind: sum(1 for item in candidates if item["kind"] == kind)
        for kind in ("demography", "finance", "rud")
    }
    compatible_counts = {
        "demography": len(demography_candidates),
        "finance": len(compatible_finance),
        "rud": len(aligned_rud),
    }
    rank_rules = {
        "demography": decisions["demography"]["selection_rule"],
        "finance": decisions["finance"]["selection_rule"],
        "rud": decisions["rud"]["selection_rule"],
    }
    resolution = {
        kind: {
            "selected": _candidate_summary(selected[kind]),
            "candidate_count": candidate_counts[kind],
            "compatible_candidate_count": compatible_counts[kind],
            "rank_rule": rank_rules[kind],
        }
        for kind in ("demography", "finance", "rud")
    }
    resolution["decisions"] = decisions
    resolution["rejected_candidates"] = sorted(
        rejected,
        key=lambda item: (
            item.get("path", ""),
            item.get("reason", ""),
            str(item.get("fingerprint", "")),
        ),
    )
    return selected, resolution


def _verified_source(manifest, cache, source_id):
    if source_id not in manifest:
        raise ValueError(f"RUD source manifest lacks required source {source_id}")
    entry = manifest[source_id]
    digest = entry.get("sha256")
    if not isinstance(digest, str) or len(digest) != 64:
        raise ValueError(f"RUD source {source_id} lacks a valid SHA-256")
    path = Path(cache) / "sha256" / digest
    if not path.is_file():
        raise ValueError(f"Verified source object for {source_id} is missing in cache: {path}")
    if sha256(path) != digest:
        raise ValueError(f"Verified source object hash differs for {source_id}: {path}")
    return path, entry


def _load_decree_records(result_dir, check, manifest, cache):
    source_ids = list(check.get("decree_source_ids") or [])
    if not source_ids:
        raise ValueError("Selected RUD period lacks decree source IDs")
    for source_id in source_ids:
        if source_id.startswith("rud_decree_"):
            path, _ = _verified_source(manifest, cache, source_id)
            decree = rud_rules.read_esbirka_decree(path)
            return decree["records"], source_id
        if source_id.startswith("rud_mf_annex_"):
            path, _ = _verified_source(manifest, cache, source_id)
            annex = rud_sources.read_annex_xlsx(path)
            return annex["records"], source_id
    raise ValueError(f"No supported official annex source in {source_ids}")


def _regime_calculation_parameters(raw_regime):
    weights = tuple(
        _dec(raw_regime["weights"][key]) for key in ("area", "population", "pupils", "progressive")
    )
    city_factors = {
        str(code): _dec(value) for code, value in raw_regime.get("city_factors", {}).items()
    }
    steps = tuple(
        (
            _dec(step["lower"]),
            None if step["upper"] is None else _dec(step["upper"]),
            _dec(step["multiplier"]),
        )
        for step in raw_regime["progressive_steps"]
    )
    return weights, city_factors, steps


def _act_rates(result_dir, manifest, cache, act_id, parameters):
    path = None
    try:
        path, _ = _verified_source(manifest, cache, act_id)
    except ValueError:
        path = None
    if path is not None:
        try:
            parsed = rud_sources.parse_act_document(path)
            return {
                "act_source_id": act_id,
                "status": "extracted_from_pinned_act",
                "main_tax_share_rate": parsed["main_tax_share_rate"],
                "employment_tax_share_rate": parsed["employment_tax_share_rate"],
            }
        except (ValueError, OSError, KeyError):
            pass
    for item in parameters.get("legal_framework", {}).get("act_versions", []):
        if item.get("id") != act_id:
            continue
        return {
            "act_source_id": act_id,
            "status": "curated_from_parameters_json_source_unavailable",
            "main_tax_share_rate": _dec(item["expected_main_tax_share_rate"]),
            "employment_tax_share_rate": _dec(item["expected_employment_tax_share_rate"]),
        }
    raise ValueError(f"Act rate for {act_id} is unavailable in RUD dependency")


def _load_rud_context(candidate, cache):
    result_dir = candidate["result_dir"]
    parameters = _read_json(result_dir / "parameters.json")
    validation = _read_json(result_dir / "validation.json")
    sources = _read_json(result_dir / "sources.json")
    manifest = sources.get("verified_objects") or {}
    period_row = candidate.get("baseline_period") or candidate["latest_period"]
    period_id = period_row["period_id"]
    check = validation.get("checks", {}).get(period_id)
    if check is None:
        raise ValueError(f"RUD validation lacks selected period check {period_id}")
    if (check.get("act_validation") or {}).get("status") != "validated":
        raise ValueError("Selected RUD period has unvalidated Act evidence")
    if (check.get("annex_reconciliation") or {}).get("status") != "validated":
        raise ValueError("Selected RUD period annex reconciliation is not validated")
    if (check.get("focus_published_share") or {}).get("status") != "validated":
        raise ValueError("Selected RUD period focus published share is not validated")
    records, annex_source_id = _load_decree_records(result_dir, check, manifest, cache)
    raw_regimes = {item["id"]: item for item in parameters.get("regimes", []) if "id" in item}
    regime_id = period_row["regime_id"]
    if regime_id not in raw_regimes:
        raise ValueError(f"RUD parameters lack selected regime {regime_id}")
    regime = raw_regimes[regime_id]
    baseline_params = _regime_calculation_parameters(regime)
    act_id = check.get("act_version_id") or regime.get("act_version_id")
    baseline_rates = _act_rates(result_dir, manifest, cache, act_id, parameters)
    latest_year = int(regime["allocation_year"])
    previous_regimes = [
        item
        for item in parameters.get("regimes", [])
        if item.get("allocation_year") is not None
        and int(item["allocation_year"]) < latest_year
        and item.get("calculation_enabled", True)
    ]
    alternative = None
    if previous_regimes:
        alt_regime = max(previous_regimes, key=lambda item: int(item["allocation_year"]))
        alt_act_id = alt_regime.get("act_version_id")
        try:
            alt_rates = _act_rates(result_dir, manifest, cache, alt_act_id, parameters)
            alt_params = _regime_calculation_parameters(alt_regime)
            alternative = {
                "regime_id": alt_regime["id"],
                "allocation_year": int(alt_regime["allocation_year"]),
                "parameters": alt_params,
                "rates": alt_rates,
            }
        except ValueError as error:
            alternative = {"regime_id": alt_regime["id"], "error": str(error)}
    cadastral = check.get("cadastral_area_baseline") or {}
    focus_row = records.get(candidate["municipality"]["code"])
    if focus_row is None:
        raise ValueError("Focus municipality is missing from selected decree annex")
    tax_base_path, tax_base_entry = _verified_source(manifest, cache, "fa_statutory_gross_revenue")
    legacy_path = None
    legacy_entry = None
    if "fa_tax_collections" in manifest:
        try:
            legacy_path, legacy_entry = _verified_source(manifest, cache, "fa_tax_collections")
        except ValueError:
            legacy_path = None
    used_sources = {
        "fa_statutory_gross_revenue": tax_base_entry.get("sha256"),
        annex_source_id: (_verified_source(manifest, cache, annex_source_id)[1].get("sha256")),
        act_id: (
            _verified_source(manifest, cache, act_id)[1].get("sha256")
            if act_id in manifest
            else None
        ),
    }
    if alternative and "error" not in alternative:
        alt_act_id = None
        for item in parameters.get("regimes", []):
            if item.get("id") == alternative["regime_id"]:
                alt_act_id = item.get("act_version_id")
                break
        if alt_act_id:
            try:
                used_sources[alt_act_id] = _verified_source(manifest, cache, alt_act_id)[1].get(
                    "sha256"
                )
            except ValueError:
                pass
    if legacy_entry is not None:
        used_sources["fa_tax_collections"] = legacy_entry.get("sha256")
    return {
        "result_dir": result_dir,
        "parameters": parameters,
        "validation": validation,
        "sources": sources,
        "manifest": manifest,
        "period_row": period_row,
        "period_id": period_id,
        "check": check,
        "regime": regime,
        "regime_id": regime_id,
        "records": records,
        "annex_source_id": annex_source_id,
        "baseline_params": baseline_params,
        "baseline_rates": baseline_rates,
        "alternative": alternative,
        "raw_area_options": [
            _dec(value) for value in cadastral.get("focus_raw_area_options_ha") or []
        ],
        "cadastral_baseline": cadastral,
        "tax_base_path": tax_base_path,
        "legacy_path": legacy_path,
        "used_sources": used_sources,
        "focus_baseline_row": focus_row,
        "decree_number": check.get("decree_number"),
        "allocation_year": int(period_row["allocation_year"]),
        "period_start": period_row["period_start"],
        "period_end": period_row["period_end"],
    }


def _load_demography_context(candidate, code, requested_to=None):
    result_dir = candidate["result_dir"]
    validation = _read_json(result_dir / "validation.json")
    evidence = _read_json(result_dir / "evidence.json")
    params = _read_json(result_dir / "scenario_parameters.json")
    projection = _read_csv(result_dir / "projection.csv")
    groups = _read_csv(result_dir / "projection_groups.csv")
    opening_rows = _read_csv(result_dir / "opening_stock.csv")
    annual = _read_csv(result_dir / "annual.csv")
    opening_year = int(params["opening_year"])
    original_end_year = int(params["end_year"])
    end_year = int(requested_to) if requested_to is not None else original_end_year
    if end_year > original_end_year:
        raise ValueError(
            f"Requested horizon {end_year} exceeds demography run end year "
            f"{original_end_year}"
        )
    if end_year <= opening_year:
        raise ValueError(
            f"Requested horizon {end_year} precedes first fiscal year {opening_year + 1}"
        )
    opening_stock = {}
    for row in opening_rows:
        sex, age, population = row.get("sex"), row.get("age"), row.get("population")
        if sex not in {"male", "female"} or age is None:
            continue
        try:
            age_number = int(float(age))
            value = _dec(population)
        except (ValueError, InvalidOperation):
            continue
        if value < 0:
            raise ValueError("Negative demographic opening stock")
        opening_stock[(sex, age_number)] = value
    if not opening_stock:
        raise ValueError("Demography opening_stock.csv has no usable stock rows")
    opening_total = sum(opening_stock.values(), ZERO)
    opening_school = sum(
        (value for (sex, age), value in opening_stock.items() if 6 <= age < 15),
        ZERO,
    )
    opening_working_age = sum(
        (value for (sex, age), value in opening_stock.items() if 15 <= age < 65),
        ZERO,
    )
    observed = {}
    for row in annual:
        year_raw = (row.get("year") or "").strip()
        if year_raw.isdigit() and (row.get("population") or "").strip():
            observed[int(year_raw)] = _dec(row["population"])
    closing_year = max(observed) if observed else opening_year
    projection_by = {}
    scenarios = set()
    for row in projection:
        scenario = row.get("scenario")
        reference = row.get("reference_date") or ""
        if not scenario or not reference[:4].isdigit():
            continue
        year = int(reference[:4])
        opening = row.get("opening_population")
        closing = row.get("closing_population")
        if opening in (None, "") or closing in (None, ""):
            raise ValueError(f"Projection row lacks population values: {row}")
        opening_value = _dec(opening)
        closing_value = _dec(closing)
        if opening_value < 0 or closing_value < 0:
            raise ValueError("Negative projected population")
        projection_by[(scenario, year)] = {
            "opening_population": opening_value,
            "closing_population": closing_value,
        }
        scenarios.add(scenario)
    projection_years = sorted({year for (_scenario, year) in projection_by})
    if not scenarios or not projection_years:
        raise ValueError("Demography run contains no usable projection rows")
    expected_years = list(range(opening_year + 1, end_year + 1))
    missing_projection = [
        (scenario, year)
        for scenario in sorted(scenarios)
        for year in expected_years
        if (scenario, year) not in projection_by
    ]
    if missing_projection:
        raise ValueError(f"Demography projection years are incomplete: {missing_projection[:8]}")
    first_population_values = {
        projection_by[(scenario, expected_years[0])]["opening_population"] for scenario in scenarios
    }
    if len(first_population_values) != 1:
        raise ValueError("Demography scenarios have inconsistent opening populations")
    baseline_population = next(iter(first_population_values))
    group_by = {}
    for row in groups:
        if (
            row.get("resolution") != "policy"
            or row.get("sex") != "all"
            or row.get("scenario_or_method") not in scenarios
        ):
            continue
        reference = row.get("reference_date") or ""
        if not reference[:4].isdigit():
            continue
        year = int(reference[:4])
        group = row.get("age_group")
        if (row.get("scenario_or_method"), year, group) in group_by:
            raise ValueError(
                f"Duplicate projection group row: {row.get('scenario_or_method')}/{year}/{group}"
            )
        value = _dec(row.get("population"))
        if value < 0:
            raise ValueError("Negative projected age group population")
        group_by[(row.get("scenario_or_method"), year, group)] = value
    missing_school = [
        (scenario, year)
        for scenario in sorted(scenarios)
        for year in expected_years[:-1]
        if (scenario, year, "school_6_14") not in group_by and year > opening_year
    ]
    if missing_school:
        raise ValueError(f"Demography projection_groups lacks school_6_14 for {missing_school[:8]}")
    return {
        "result_dir": result_dir,
        "validation": validation,
        "evidence": evidence,
        "params": params,
        "closing_year": closing_year,
        "opening_total": opening_total,
        "opening_school": opening_school,
        "opening_working_age": opening_working_age,
        "baseline_population": baseline_population,
        "closing_population_observed": observed.get(closing_year),
        "observed_population_by_year": observed,
        "projection_by": projection_by,
        "scenarios": sorted(scenarios),
        "group_by": group_by,
        "working_age_scenarios": {
            key[0] for key in group_by if key[2] == "working_age_15_64"
        },
        "years": expected_years,
        "first_fiscal_year": expected_years[0],
        "opening_year": opening_year,
        "original_end_year": original_end_year,
        "end_year": end_year,
        "requested_to": requested_to,
        "horizon_clipped": end_year < original_end_year,
    }


def _finance_context(candidate):
    result_dir = candidate["result_dir"]
    parameters = _read_json(result_dir / "parameters.json")
    validation = _read_json(result_dir / "validation.json")
    annual = _read_csv(result_dir / "annual.csv")
    rows = []
    for row in annual:
        if row.get("budget_stage") != "actual" or not (row.get("year") or "").isdigit():
            continue
        tax = row.get("tax_revenue_czk_nominal")
        total = row.get("total_revenue_czk_nominal")
        if tax in (None, "") and total in (None, ""):
            continue
        rows.append(
            {
                "year": int(row["year"]),
                "tax_revenue_czk_nominal": _dec(tax) if tax not in (None, "") else None,
                "total_revenue_czk_nominal": (_dec(total) if total not in (None, "") else None),
                "operating_balance_czk_nominal": (
                    _dec(row.get("operating_balance_czk_nominal"))
                    if row.get("operating_balance_czk_nominal") not in (None, "")
                    else None
                ),
            }
        )
    latest = max(rows, key=lambda item: item["year"]) if rows else None
    return {
        "result_dir": result_dir,
        "parameters": parameters,
        "validation": validation,
        "latest_actual": latest,
        "actual_year_count": len(rows),
        "price_index": validation.get("price_index"),
    }


def _base_sums(rows, city_factors, steps):
    residents = sum((row.population for row in rows.values()), ZERO)
    area = sum((min(row.area, Decimal(10) * row.population) for row in rows.values()), ZERO)
    pupils = sum((row.pupils for row in rows.values()), ZERO)
    employees = sum((row.employees or ZERO for row in rows.values()), ZERO)
    others = sum((row.population for code, row in rows.items() if code not in city_factors), ZERO)
    adjusted = sum(
        (row.population * city_factors.get(code, ONE) for code, row in rows.items()),
        ZERO,
    )
    bands = sum(
        (
            rud_rules.progressive(row.population, steps)
            for code, row in rows.items()
            if code not in city_factors
        ),
        ZERO,
    )
    return (residents, area, pupils, employees, others, adjusted, bands)


def _focus_area_range(focus_row, raw_area_options, population):
    cap = Decimal(10) * population
    annex_population = focus_row.population
    annex_area = focus_row.area
    if raw_area_options:
        raw_low = min(raw_area_options)
        raw_high = max(raw_area_options)
        low = min(raw_low, cap)
        high = min(raw_high, cap)
        status = (
            "official_cadastral_area" if raw_low == raw_high else "official_cadastral_area_range"
        )
    elif annex_area < Decimal(10) * annex_population:
        low = high = min(annex_area, cap)
        status = "inferred_uncapped_annex_counted_area"
    elif cap <= annex_area:
        low = high = cap
        status = "cap_binding_decrease_exact"
    else:
        low, high = annex_area, cap
        status = "uncertain_raw_area_unavailable_on_cap"
    return low, high, status


def _compute_focus(
    context,
    *,
    population,
    school,
    employees,
    parameters,
):
    weights, city_factors, steps = parameters
    focus = context["focus_baseline_row"]
    code = focus.code
    low_area, high_area, area_status = _focus_area_range(
        focus, context["raw_area_options"], population
    )
    parameters_key = (weights, tuple(sorted(city_factors.items())), steps)
    base = context.get("base_sums", {}).get(parameters_key)
    if base is None:
        raise ValueError("Fiscal recalculation context lacks baseline sums")

    def evaluate(area):
        old_factor = city_factors.get(code, ONE)
        old_pop = focus.population
        old_area = min(focus.area, Decimal(10) * old_pop)
        is_city = code in city_factors
        old_bands = ZERO if is_city else rud_rules.progressive(old_pop, steps)
        new_bands = ZERO if is_city else rud_rules.progressive(population, steps)
        residents = base[0] - old_pop + population
        area_total = base[1] - old_area + area
        pupils = base[2] - focus.pupils + school
        employees_total = base[3] - (focus.employees or ZERO) + employees
        others = base[4] - (ZERO if is_city else old_pop) + (ZERO if is_city else population)
        adjusted = base[5] - old_pop * old_factor + population * old_factor
        bands = base[6] - old_bands + new_bands
        denominators = (
            residents,
            area_total,
            pupils,
            employees_total,
            others,
            adjusted,
            bands,
        )
        new_row = rud_rules.AnnexRow(
            code=code,
            population=population,
            area=area,
            pupils=school,
            employees=employees,
            share_pct=ZERO,
            employment_share_pct=ZERO,
        )
        result = rud_rules.components(
            new_row,
            denominators,
            weights=weights,
            city_factors=city_factors,
            progressive_steps=steps,
        )
        return result

    low = evaluate(low_area)
    high = evaluate(high_area)
    exact = low_area == high_area
    return {
        "exact": exact,
        "area_status": area_status,
        "counted_area_lower": low_area,
        "counted_area_upper": high_area,
        "share_lower": min(low["main_pct"], high["main_pct"]),
        "share_upper": max(low["main_pct"], high["main_pct"]),
        "employment_share_lower": min(low["employment_pct"], high["employment_pct"]),
        "employment_share_upper": max(low["employment_pct"], high["employment_pct"]),
        "components_exact": low if exact else None,
    }


def _revenue_bounds(share, rates, main_base_czk, employment_base_czk):
    main_rate = rates["main_tax_share_rate"]
    employment_rate = rates["employment_tax_share_rate"]
    main_low = share["share_lower"] / D100 * main_rate * main_base_czk
    main_high = share["share_upper"] / D100 * main_rate * main_base_czk
    employment_low = share["employment_share_lower"] / D100 * employment_rate * employment_base_czk
    employment_high = share["employment_share_upper"] / D100 * employment_rate * employment_base_czk
    if main_low > main_high:
        main_low, main_high = main_high, main_low
    if employment_low > employment_high:
        employment_low, employment_high = employment_high, employment_low
    return {
        "share_lower": share["share_lower"],
        "share_upper": share["share_upper"],
        "employment_share_lower": share["employment_share_lower"],
        "employment_share_upper": share["employment_share_upper"],
        "main_lower": main_low,
        "main_upper": main_high,
        "employment_lower": employment_low,
        "employment_upper": employment_high,
        "total_lower": main_low + employment_low,
        "total_upper": main_high + employment_high,
        "exact": share["exact"],
        "area_status": share["area_status"],
    }


def _attach_context_base_sums(context, parameters_variants):
    context["base_sums"] = {}
    for weights, city_factors, steps in parameters_variants:
        key = (weights, tuple(sorted(city_factors.items())), steps)
        context["base_sums"][key] = _base_sums(context["records"], city_factors, steps)


def _growth_factor(rate_pct, year, base_year):
    rate = _dec(rate_pct) / D100
    exponent = year - base_year
    if exponent < 0:
        raise ValueError("Fiscal scenario year precedes tax-base year")
    return (ONE + rate) ** exponent


def _scenario_school_ratio(demography, scenario, year):
    reference_year = year - 1
    if reference_year <= demography["opening_year"]:
        return ONE
    key = (scenario, reference_year, "school_6_14")
    if key not in demography["group_by"]:
        raise ValueError(f"Missing projected school-age group: {key}")
    if demography["opening_school"] <= 0:
        return None
    return demography["group_by"][key] / demography["opening_school"]


def _scenario_working_ratio(demography, scenario, year):
    if (
        demography["opening_working_age"] <= 0
        or scenario not in demography.get("working_age_scenarios", set())
    ):
        return None
    reference_year = year - 1
    if reference_year <= demography["opening_year"]:
        return ONE
    key = (scenario, reference_year, "working_age_15_64")
    if key not in demography["group_by"]:
        return None
    return demography["group_by"][key] / demography["opening_working_age"]


def _row_revenue(
    context,
    parameters,
    rates,
    *,
    population,
    school,
    employees,
    main_base_czk,
    employment_base_czk,
):
    share = _compute_focus(
        context,
        population=population,
        school=school,
        employees=employees,
        parameters=parameters,
    )
    return share, _revenue_bounds(share, rates, main_base_czk, employment_base_czk)


def _number(value):
    if value is None:
        return None
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, list):
        return [_number(item) for item in value]
    if isinstance(value, dict):
        return {key: _number(item) for key, item in value.items()}
    return value


def _report(
    destination,
    municipality,
    validation,
    context,
    baseline_rows,
    annual_rows,
    sensitivity_rows,
    horizon_rows,
    parameters,
):
    def count_text(value):
        if value is None:
            return "—"
        return f"{value:,.1f}" if float(value) != int(float(value)) else f"{value:,.0f}"

    def money_text(value, lower=None, upper=None):
        if value is not None:
            return f"{value:,.0f}"
        if lower is not None and upper is not None:
            if lower == upper:
                return f"{lower:,.0f}"
            return f"{lower:,.0f} – {upper:,.0f}"
        return "—"

    def share_text(value, lower=None, upper=None):
        if value is not None:
            return f"{value:.6f}"
        if lower is not None and upper is not None:
            if lower == upper:
                return f"{lower:.6f}"
            return f"{lower:.6f} – {upper:.6f}"
        return "—"

    lines = [
        f"# Podmíněné fiskální důsledky demografických scénářů – {municipality['name']} "
        f"({municipality['code']})",
        "",
        "Tento výstup kombinuje ověřené demografické scénáře, ověřená data veřejných "
        "financí a zákonné RUD podíly. Jde o podmíněnou citlivostní analýzu, nikoli o "
        "právní nárok, rozpočtovou prognózu ani schválenou veřejnou publikaci.",
        "",
        "## Shrnutí a vstupní běhy",
        "",
        f"- Stav validace: `{validation['status']}`.",
        f"- První fiskální rok: {validation['first_fiscal_year']}; poslední: "
        f"{validation['last_fiscal_year']}; základní daňový rok: {validation['tax_base_year']}.",
        f"- Stabilní populace (konstantní populační baseline): "
        f"{count_text(validation['baseline']['baseline_population'])} obyvatel.",
        f"- Horizont: první fiskální rok {validation['first_fiscal_year']}; "
        f"požadovaný rok --to {validation.get('requested_to') or 'neuveden'}; "
        f"poslední fiskální rok {validation['last_fiscal_year']} "
        f"(zkrácení projekce: `{validation.get('horizon_clipped_to_requested_to')}`).",
        "- Vstupní ověřené běhy:",
    ]
    for kind in ("demography", "finance", "rud"):
        selected = validation["dependencies"][kind]["selected"]
        lines.append(
            f"  - `{kind}`: výsledek `{selected['result_directory']}` "
            f"(fingerprint `{selected['fingerprint']}`, stav `{selected['state']}`, "
            f"validace `{selected['validation_status']}`)."
        )
    lines += [
        "",
        "## Ověření daňového základu",
        "",
        "Model používá oficiální statutární hrubé výnosy Finanční správy podle kategorií "
        "(DPH, DPPO, DPFO ze závislé činnosti, DPFO zvláštní sazba, DPFO podávajících "
        "přiznání) a zákonné sazby podle připnutého zákona. Starší roční soubor Inkasa "
        "daní byl porovnán proti tomuto základu:",
        "",
    ]
    comparison = validation.get("tax_base_source_verification") or {}
    if comparison.get("status") == "resolved_documented_scope_differences":
        lines.append(
            "- Stav porovnání: `resolved_documented_scope_differences`; rozdíly vymezení "
            "jsou dokumentované a statutární hrubý výnos je autoritativní základ. "
            "DPH se mezi soubory mírně liší vymezením, DPPO a srážková DPFO jsou "
            "reklasifikovány při zachování součtu a hazardní daně jsou z hlavního "
            "podílu podle § 4 odst. 1 zákona vyloučeny. Podrobnosti jsou v "
            "[tax_base_comparison.csv](tax_base_comparison.csv)."
        )
    else:
        lines.append(
            "- Stav porovnání: `"
            + str(comparison.get("status", "unavailable"))
            + "`; podrobnosti a omezení jsou ve [validation.json](validation.json)."
        )
    lines += [
        "",
        "## Předpoklady",
        "",
    ]
    for item in validation["assumptions"]:
        lines.append(f"- {item}")
    lines += [
        "",
        "## Konstantní populační baseline",
        "",
        "| Rok | Populace | Školní vstup | Zaměstnanci | Podíl (%) | Hlavní výnos (Kč) | "
        "Zaměstnanecký výnos (Kč) | Celkem (Kč) | Kumulativně (Kč) |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in baseline_rows:
        share = share_text(
            row["statutory_share_pct"],
            row.get("statutory_share_pct_lower"),
            row.get("statutory_share_pct_upper"),
        )
        main_revenue = money_text(
            row["main_revenue_czk"],
            row.get("main_revenue_czk_lower"),
            row.get("main_revenue_czk_upper"),
        )
        employment_revenue = money_text(
            row["employment_revenue_czk"],
            row.get("employment_revenue_czk_lower"),
            row.get("employment_revenue_czk_upper"),
        )
        total_revenue = money_text(
            row["total_revenue_czk"],
            row.get("total_revenue_czk_lower"),
            row.get("total_revenue_czk_upper"),
        )
        cumulative = money_text(
            row["cumulative_revenue_czk"],
            row.get("cumulative_revenue_czk_lower"),
            row.get("cumulative_revenue_czk_upper"),
        )
        lines.append(
            f"| {row['year']} | {count_text(row['population_input'])} | "
            f"{count_text(row['school_input'])} | {count_text(row['employees_input'])} | "
            f"{share} | {main_revenue} | {employment_revenue} | {total_revenue} | "
            f"{cumulative} |"
        )
    lines += [
        "",
        "## Demografické scénáře: roční a kumulativní rozdíl",
        "",
        "| Scénář | Poslední rok | Populace | Podíl (%) | Roční rozdíl vs. baseline (Kč) | "
        "Kumulativní rozdíl (Kč) | Stav roční | Stav kumulativní |",
        "| --- | ---: | ---: | ---: | ---: | ---: | --- | --- |",
    ]
    last_year = validation["last_fiscal_year"]
    for scenario in sorted({row["scenario"] for row in annual_rows}):
        rows = [row for row in annual_rows if row["scenario"] == scenario]
        last_row = next((row for row in rows if row["year"] == last_year), rows[-1])
        share = share_text(
            last_row["statutory_share_pct"],
            last_row.get("statutory_share_pct_lower"),
            last_row.get("statutory_share_pct_upper"),
        )
        annual_difference = money_text(
            last_row["annual_difference_vs_constant_population_czk"],
            last_row.get("annual_difference_vs_constant_population_lower_czk"),
            last_row.get("annual_difference_vs_constant_population_upper_czk"),
        )
        cumulative_difference = money_text(
            last_row["cumulative_difference_vs_constant_population_czk"],
            last_row.get("cumulative_difference_vs_constant_population_lower_czk"),
            last_row.get("cumulative_difference_vs_constant_population_upper_czk"),
        )
        lines.append(
            f"| {scenario} | {last_row['year']} | "
            f"{count_text(last_row['population_input'])} | {share} | "
            f"{annual_difference} | {cumulative_difference} | "
            f"`{last_row['status']}` | "
            f"`{last_row.get('cumulative_status', last_row['status'])}` |"
        )
    lines += [
        "",
        "Každoroční hodnoty a kumulativní součty jsou v [annual.csv](annual.csv). "
        "Demografický efekt je rozdíl plně přepočteného RUD podílu pro projektovanou "
        "populaci (a školní proxy) proti konstantní populační baseline při stejné "
        "legislativě, daňovém základu a ostatních obcích. Nejde o extrapolaci "
        "marginálního efektu jednoho obyvatele.",
        "",
        "## Legislativní, makroekonomické a další efekty",
        "",
        "| Scénář | Typ efektu | Předpoklad | Kumulativní efekt (Kč) | Stav |",
        "| --- | --- | --- | ---: | --- |",
    ]
    for row in validation.get("effects_summary", []):
        cumulative_text = money_text(
            row["cumulative_effect_czk"],
            row.get("cumulative_effect_lower_czk"),
            row.get("cumulative_effect_upper_czk"),
        )
        lines.append(
            f"| {row['scenario']} | {row['effect_type']} | {row['assumption_value']} | "
            f"{cumulative_text} | `{row['status']}` |"
        )
    lines += [
        "",
        "Demografické efekty jsou oddělené od legislativní citlivosti (hypotetické trvalé "
        "použití předchozích ověřených koeficientů, které není zárukou budoucího práva), "
        "makroekonomické citlivosti (hypotetický reálný růst daňového základu) a "
        "citlivosti školního a zaměstnaneckého kritéria. Podrobnosti jsou v "
        "[sensitivity.csv](sensitivity.csv), [effects_summary.csv](effects_summary.csv) "
        "a [horizon_summary.csv](horizon_summary.csv).",
        "",
        "## Omezení a validace",
        "",
        "- Omezení: " + ", ".join(f"`{item}`" for item in validation["limitations"]) + ".",
        "- Legislativní koeficienty posledního ověřeného režimu se pro budoucí roky "
        "používají jako výslovně podmíněný předpoklad; nejde o záruku budoucí právní "
        "úpravy. Národní populace a ostatní obce jsou drženy na baseline, školní kritérium "
        "je škálováno proxy věku 6–14 let, zaměstnanost je ve výchozím scénáři konstantní "
        "a daňový základ je v reálných cenách roku základu konstantní s citlivostí na "
        "zvolený reálný růst.",
        "- [Validace](validation.json), [evidence](evidence.json), "
        "[parametry](parameters.json), [zdroje](sources.json) a "
        "[tax_base_comparison.csv](tax_base_comparison.csv).",
        "- Výstup neobsahuje webovou publikaci ani schválení k publikaci; "
        "`publication_approval` zůstává `pending`.",
    ]
    (destination / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _fingerprint(parameters, dependency_fingerprints, source_hashes):
    package = Path(__file__).parent
    code = {
        source.relative_to(package).as_posix(): sha256(source)
        for source in sorted(
            [
                *package.rglob("*.py"),
                package / "schemas/cz-rud-sources.json",
                package / "config/rud_parameters.yaml",
            ]
        )
    }
    inputs = json_ready(
        {
            "parameters": parameters,
            "dependencies": dependency_fingerprints,
            "source_hashes": source_hashes,
            "code": code,
            "runtime": {
                "python": platform.python_version(),
                **{
                    name: version(name)
                    for name in (
                        "duckdb",
                        "polars",
                        "PyYAML",
                        "jsonschema",
                        "xlrd",
                        "pypdf",
                        "municipal-development-framework",
                    )
                },
            },
        }
    )
    digest = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()
    return digest, inputs


def _artifact_fingerprint(files):
    payload = json.dumps(files, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _identity_contract():
    return {
        "analytical_fingerprint": (
            "Stable identity of analytical inputs and normalized analytical artifacts "
            "(dependency fingerprints/content hashes, resolved municipality, horizon, "
            "tax-base year, growth sensitivities, source hashes, code and runtime)."
        ),
        "artifact_fingerprint": (
            "Hash of the complete emitted file inventory including execution metadata."
        ),
        "execution_metadata_file": EXECUTION_METADATA_FILE,
        "rule": (
            "Execution-specific invocation paths, explicit selection options, offline "
            "mode and discovery/rejection records are stored only in execution.json; "
            "the same analytical fingerprint can therefore accompany different "
            "artifact fingerprints when execution provenance differs."
        ),
    }


def _reusable_checkpoint(checkpoint, digest, destination):
    if checkpoint.get("fingerprint") != digest:
        return False
    if checkpoint.get("state") not in ACCEPTED_STATES:
        return False
    analytical_files = checkpoint.get("analytical_files")
    if not isinstance(analytical_files, dict):
        return False
    if not set(ANALYTICAL_OUTPUT_FILES) <= analytical_files.keys():
        return False
    return all(
        (destination / name).is_file() and sha256(destination / name) == expected
        for name, expected in analytical_files.items()
    )


def run(
    query,
    *,
    district=None,
    runs_root=Path("runs"),
    out=Path("runs/fiscal"),
    cache=Path(".municipal-cache/cz-finance"),
    demography_run=None,
    finance_run=None,
    rud_run=None,
    tax_base_growth=None,
    offline=False,
    to=None,
):
    runs_root, out, cache = Path(runs_root), Path(out), Path(cache)
    requested_to = None
    if to is not None:
        try:
            requested_to = int(to)
        except (TypeError, ValueError) as error:
            raise ValueError(f"Requested horizon --to must be an integer year: {to!r}") from error
    growth_values = (
        sorted({float(value) for value in tax_base_growth})
        if tax_base_growth
        else sorted({0.0, *DEFAULT_TAX_BASE_GROWTH_SENSITIVITIES})
    )
    if any(not (-100.0 < value < 1000.0) for value in growth_values):
        raise ValueError("Tax-base real growth sensitivity must be between -100 and 1000 %")
    if 0.0 not in growth_values:
        growth_values = sorted({0.0, *growth_values})
    selected, resolution = resolve_dependencies(
        query,
        district=district,
        runs_root=runs_root,
        demography_run=demography_run,
        finance_run=finance_run,
        rud_run=rud_run,
        requested_to=requested_to,
    )
    municipality = selected["demography"]["municipality"]
    code = municipality["code"]
    demography = _load_demography_context(
        selected["demography"], code, requested_to=requested_to
    )
    finance = _finance_context(selected["finance"])
    rud_context = _load_rud_context(selected["rud"], cache)
    # Tax-base sources are read through the RUD source manifest and verified cache.
    statutory_data = rud_sources.load_fa_statutory_gross_revenue(rud_context["tax_base_path"])
    legacy_data = None
    legacy_error = None
    if rud_context["legacy_path"] is not None:
        try:
            legacy_data = rud_sources.load_fa_tax_collections(rud_context["legacy_path"])
        except (ValueError, OSError) as error:
            legacy_error = str(error)
    tax_base_comparison = None
    if legacy_data is not None:
        tax_base_comparison = rud_sources.compare_tax_bases(legacy_data, statutory_data)
    source_hashes = {key: value for key, value in rud_context["used_sources"].items() if value}
    dependency_fingerprints = {
        kind: {
            "fingerprint": selected[kind]["fingerprint"],
            "state": selected[kind]["state"],
            "validation_status": selected[kind]["validation_status"],
            "files": selected[kind]["files"],
        }
        for kind in ("demography", "finance", "rud")
    }
    parameters_identity = {
        "municipality": municipality,
        "requested_to": requested_to,
        "effective_first_fiscal_year": demography["years"][0],
        "effective_last_fiscal_year": demography["years"][-1],
        "tax_base_growth_sensitivities_pct": growth_values,
        "legislative_baseline_regime_id": rud_context["regime_id"],
        "tax_base_year": None,
    }
    issues = []
    limitations = set()
    material_failure = False
    if resolution["decisions"]["demography"]["stale_opening_year"]:
        issues.append(
            {
                "check": "stale_demography_opening_year_selected",
                "selected_opening_year": resolution["decisions"]["demography"][
                    "selected_opening_year"
                ],
                "latest_available_opening_year": resolution["decisions"]["demography"][
                    "latest_available_opening_year"
                ],
                "reason": (
                    "selected projection is older than the latest available opening year "
                    "but was retained explicitly to satisfy the requested horizon"
                ),
            }
        )
        limitations.add("stale_demography_opening_year_selected")
    if tax_base_comparison is None:
        material_failure = True
        issues.append(
            {
                "check": "legacy_tax_base_comparison_unavailable",
                "reason": legacy_error or "legacy source not present in RUD source manifest",
            }
        )
        limitations.add("legacy_tax_base_verification_unavailable")
    elif tax_base_comparison["status"] == "unresolved_mismatch":
        material_failure = True
        issues.append(
            {
                "check": "tax_base_scope_mismatch_unresolved",
                "unresolved": tax_base_comparison["unresolved_mismatches"],
            }
        )
        limitations.add("tax_base_scope_mismatch_unresolved")
    base_year_candidates = [
        int(year)
        for year, item in statutory_data.items()
        if item.get("complete") and int(year) <= demography["closing_year"]
    ]
    if not base_year_candidates:
        raise ValueError(
            "No complete statutory gross-revenue year is available at or before the "
            "demography closing year"
        )
    tax_base_year = max(base_year_candidates)
    parameters_identity["tax_base_year"] = tax_base_year
    tax_base_comparison_base_year_covered = False
    if tax_base_comparison is not None and tax_base_comparison["status"] != "unresolved_mismatch":
        comparison_status = tax_base_comparison["status"]
        compared_years = set(tax_base_comparison.get("years_compared") or [])
        tax_base_comparison_base_year_covered = tax_base_year in compared_years
        if not tax_base_comparison_base_year_covered:
            material_failure = True
            issues.append(
                {
                    "check": "tax_base_base_year_not_compared",
                    "tax_base_year": tax_base_year,
                    "comparison_status": comparison_status,
                    "years_compared": sorted(compared_years),
                    "complete_statutory_years": tax_base_comparison.get(
                        "complete_statutory_years", []
                    ),
                    "legacy_coverage_years": tax_base_comparison.get(
                        "legacy_coverage_years", []
                    ),
                    "missing_statutory_years": tax_base_comparison.get(
                        "missing_statutory_years", []
                    ),
                }
            )
            limitations.add("tax_base_base_year_not_compared")
        elif comparison_status == "resolved_documented_scope_differences":
            limitations.add("legacy_tax_base_scope_differences_documented")
        elif comparison_status == "partial_documented_scope_differences":
            issues.append(
                {
                    "check": "legacy_tax_base_comparison_partial_base_year_covered",
                    "tax_base_year": tax_base_year,
                    "years_compared": sorted(compared_years),
                    "complete_statutory_years": tax_base_comparison.get(
                        "complete_statutory_years", []
                    ),
                    "legacy_coverage_years": tax_base_comparison.get(
                        "legacy_coverage_years", []
                    ),
                    "missing_statutory_years": tax_base_comparison.get(
                        "missing_statutory_years", []
                    ),
                    "policy": (
                        "authoritative statutory basis with partial legacy comparison; "
                        "comparison verification is limited to compared years including "
                        "the selected tax base year"
                    ),
                }
            )
            limitations.add("partial_legacy_tax_base_comparison_base_year_covered")
        else:
            material_failure = True
            issues.append(
                {
                    "check": "tax_base_base_year_not_compared",
                    "tax_base_year": tax_base_year,
                    "comparison_status": comparison_status,
                    "years_compared": sorted(compared_years),
                }
            )
            limitations.add("tax_base_base_year_not_compared")
    base_main = statutory_data[tax_base_year]["main_base_czk"]
    base_employment = statutory_data[tax_base_year]["employment_base_czk"]
    baseline_rates = rud_context["baseline_rates"]
    baseline_params = rud_context["baseline_params"]
    alternative = rud_context["alternative"]
    if alternative and "error" not in alternative:
        alt_params = alternative["parameters"]
        alt_rates = alternative["rates"]
    else:
        alt_params = None
        alt_rates = None
        if alternative and "error" in alternative:
            issues.append(
                {
                    "check": "legislative_sensitivity_unavailable",
                    "reason": alternative["error"],
                }
            )
            limitations.add("legislative_sensitivity_unavailable")
    # Prepare the recalculation context with baseline annex records.
    context = {
        "records": rud_context["records"],
        "focus_baseline_row": rud_context["focus_baseline_row"],
        "raw_area_options": rud_context["raw_area_options"],
    }
    variants = [baseline_params]
    if alt_params is not None:
        variants.append(alt_params)
    _attach_context_base_sums(context, variants)
    focus = context["focus_baseline_row"]
    # Validate official baseline share reconciliation from the selected annex.
    official_share = _compute_focus(
        context,
        population=focus.population,
        school=focus.pupils,
        employees=focus.employees,
        parameters=baseline_params,
    )
    official_difference = official_share["share_upper"] - focus.share_pct
    baseline_annex_valid = abs(official_difference) <= Decimal("0.00000101")
    if not baseline_annex_valid:
        material_failure = True
        issues.append(
            {
                "check": "baseline_annex_share_recompute_mismatch",
                "period_id": rud_context["period_id"],
                "difference_pct_points": json_ready(official_difference),
            }
        )
        limitations.add("baseline_annex_share_recompute_mismatch")
    baseline_population = demography["baseline_population"]
    baseline_school = focus.pupils
    baseline_employees = focus.employees or ZERO
    if demography["opening_total"] != baseline_population:
        issues.append(
            {
                "check": "demographic_opening_stock_projection_mismatch",
                "opening_stock_total": json_ready(demography["opening_total"]),
                "first_projection_opening_population": json_ready(baseline_population),
            }
        )
        limitations.add("demographic_opening_stock_projection_mismatch")
    if demography["opening_school"] <= 0:
        issues.append(
            {
                "check": "zero_opening_school_age_stock",
                "reason": "school-age 6-14 baseline is zero; school count held constant",
            }
        )
        limitations.add("school_criterion_proxy_unavailable_held_constant")
    # Baseline constant-population rows and revenue.
    baseline_share = _compute_focus(
        context,
        population=baseline_population,
        school=baseline_school,
        employees=baseline_employees,
        parameters=baseline_params,
    )
    baseline_base_revenue = _revenue_bounds(
        baseline_share,
        baseline_rates,
        base_main,
        base_employment,
    )
    if not baseline_share["exact"] or abs(
        baseline_share["share_upper"] - focus.share_pct
    ) > Decimal("0.00000101"):
        issues.append(
            {
                "check": "baseline_demographic_opening_share_differs_from_published",
                "period_id": rud_context["period_id"],
                "published_share_pct": json_ready(focus.share_pct),
                "recomputed_share_pct": json_ready(baseline_share["share_upper"]),
                "reason": (
                    "demographic opening population or raw-area bounds differ from "
                    "the official decree annex baseline"
                ),
            }
        )
        limitations.add("baseline_demographic_opening_share_differs_from_published")
    baseline_rows = []
    cumulative_baseline_low = ZERO
    cumulative_baseline_high = ZERO
    cumulative_baseline_exact = True
    for year in demography["years"]:
        cumulative_baseline_low += baseline_base_revenue["total_lower"]
        cumulative_baseline_high += baseline_base_revenue["total_upper"]
        cumulative_baseline_exact = (
            cumulative_baseline_exact and baseline_base_revenue["exact"]
        )
        baseline_rows.append(
            {
                "year": year,
                "population_input": json_ready(baseline_population),
                "population_reference_date": f"{year}-01-01",
                "school_input": json_ready(baseline_school),
                "employees_input": json_ready(baseline_employees),
                "counted_area_ha_lower": json_ready(baseline_share["counted_area_lower"]),
                "counted_area_ha_upper": json_ready(baseline_share["counted_area_upper"]),
                "statutory_share_pct_lower": json_ready(baseline_share["share_lower"]),
                "statutory_share_pct_upper": json_ready(baseline_share["share_upper"]),
                "statutory_share_pct": (
                    json_ready(baseline_share["share_upper"]) if baseline_share["exact"] else None
                ),
                "employment_share_pct_lower": json_ready(baseline_share["employment_share_lower"]),
                "employment_share_pct_upper": json_ready(baseline_share["employment_share_upper"]),
                "main_revenue_czk": (
                    json_ready(baseline_base_revenue["main_upper"])
                    if baseline_base_revenue["exact"]
                    else None
                ),
                "main_revenue_czk_lower": json_ready(baseline_base_revenue["main_lower"]),
                "main_revenue_czk_upper": json_ready(baseline_base_revenue["main_upper"]),
                "employment_revenue_czk": (
                    json_ready(baseline_base_revenue["employment_upper"])
                    if baseline_base_revenue["exact"]
                    else None
                ),
                "employment_revenue_czk_lower": json_ready(
                    baseline_base_revenue["employment_lower"]
                ),
                "employment_revenue_czk_upper": json_ready(
                    baseline_base_revenue["employment_upper"]
                ),
                "total_revenue_czk": (
                    json_ready(baseline_base_revenue["total_upper"])
                    if baseline_base_revenue["exact"]
                    else None
                ),
                "total_revenue_czk_lower": json_ready(baseline_base_revenue["total_lower"]),
                "total_revenue_czk_upper": json_ready(baseline_base_revenue["total_upper"]),
                "cumulative_revenue_czk": (
                    json_ready(cumulative_baseline_high)
                    if cumulative_baseline_exact
                    else None
                ),
                "cumulative_revenue_czk_lower": json_ready(cumulative_baseline_low),
                "cumulative_revenue_czk_upper": json_ready(cumulative_baseline_high),
                "status": "exact"
                if baseline_base_revenue["exact"]
                else "bounded_uncertain_raw_area",
                "cumulative_status": "exact"
                if cumulative_baseline_exact
                else "bounded_uncertain_raw_area",
                "tax_base_year": tax_base_year,
                "tax_base_real_growth_pct": 0.0,
            }
        )
    # Annual scenario rows and core results for sensitivity comparisons.
    annual_rows, sensitivity_rows = [], []
    core_by = {}
    scenario_years = {}
    for scenario in demography["scenarios"]:
        cumulative_low = cumulative_high = ZERO
        cumulative_exact = True
        cumulative_revenue_low = cumulative_revenue_high = ZERO
        cumulative_revenue_exact = True
        rows_for_scenario = []
        for year in demography["years"]:
            projection_row = demography["projection_by"][(scenario, year)]
            population = projection_row["opening_population"]
            school_ratio = _scenario_school_ratio(demography, scenario, year)
            if school_ratio is None:
                school = baseline_school
                school_status = "school_criterion_held_constant_zero_opening_school_age"
            else:
                school = baseline_school * school_ratio
                school_status = "school_age_6_14_prev_year_proxy_scaled"
            share, revenue = _row_revenue(
                context,
                baseline_params,
                baseline_rates,
                population=population,
                school=school,
                employees=baseline_employees,
                main_base_czk=base_main,
                employment_base_czk=base_employment,
            )
            core_by[(scenario, year)] = {
                "population": population,
                "school": school,
                "school_ratio": school_ratio,
                "employees": baseline_employees,
                "share": share,
                "revenue": revenue,
                "school_status": school_status,
            }
            annual_low = revenue["total_lower"] - baseline_base_revenue["total_upper"]
            annual_high = revenue["total_upper"] - baseline_base_revenue["total_lower"]
            cumulative_low += annual_low
            cumulative_high += annual_high
            cumulative_exact = (
                cumulative_exact and revenue["exact"] and baseline_base_revenue["exact"]
            )
            cumulative_revenue_low += revenue["total_lower"]
            cumulative_revenue_high += revenue["total_upper"]
            cumulative_revenue_exact = cumulative_revenue_exact and revenue["exact"]
            exact = revenue["exact"] and baseline_base_revenue["exact"]
            row = {
                "scenario": scenario,
                "year": year,
                "status": "exact" if exact else "bounded_uncertain_raw_area",
                "cumulative_status": (
                    "exact" if cumulative_exact else "bounded_uncertain_raw_area"
                ),
                "population_input": json_ready(population),
                "population_reference_date": f"{year}-01-01",
                "school_input": json_ready(school),
                "school_basis": school_status,
                "employees_input": json_ready(baseline_employees),
                "counted_area_ha_lower": json_ready(share["counted_area_lower"]),
                "counted_area_ha_upper": json_ready(share["counted_area_upper"]),
                "raw_area_status": share["area_status"],
                "statutory_share_pct": json_ready(share["share_upper"]) if share["exact"] else None,
                "statutory_share_pct_lower": json_ready(share["share_lower"]),
                "statutory_share_pct_upper": json_ready(share["share_upper"]),
                "statutory_share_difference_vs_constant_population_pct_points": (
                    json_ready(share["share_upper"] - baseline_share["share_upper"])
                    if share["exact"] and baseline_share["exact"]
                    else None
                ),
                "employment_share_pct_lower": json_ready(share["employment_share_lower"]),
                "employment_share_pct_upper": json_ready(share["employment_share_upper"]),
                "main_revenue_czk": json_ready(revenue["main_upper"]) if revenue["exact"] else None,
                "main_revenue_czk_lower": json_ready(revenue["main_lower"]),
                "main_revenue_czk_upper": json_ready(revenue["main_upper"]),
                "employment_revenue_czk": (
                    json_ready(revenue["employment_upper"]) if revenue["exact"] else None
                ),
                "employment_revenue_czk_lower": json_ready(revenue["employment_lower"]),
                "employment_revenue_czk_upper": json_ready(revenue["employment_upper"]),
                "total_revenue_czk": json_ready(revenue["total_upper"])
                if revenue["exact"]
                else None,
                "total_revenue_czk_lower": json_ready(revenue["total_lower"]),
                "total_revenue_czk_upper": json_ready(revenue["total_upper"]),
                "constant_population_baseline_total_revenue_czk": (
                    json_ready(baseline_base_revenue["total_upper"])
                    if baseline_base_revenue["exact"]
                    else None
                ),
                "constant_population_baseline_total_revenue_czk_lower": json_ready(
                    baseline_base_revenue["total_lower"]
                ),
                "constant_population_baseline_total_revenue_czk_upper": json_ready(
                    baseline_base_revenue["total_upper"]
                ),
                "annual_difference_vs_constant_population_czk": (
                    json_ready(revenue["total_upper"] - baseline_base_revenue["total_upper"])
                    if exact
                    else None
                ),
                "annual_difference_vs_constant_population_lower_czk": json_ready(annual_low),
                "annual_difference_vs_constant_population_upper_czk": json_ready(annual_high),
                "cumulative_difference_vs_constant_population_czk": (
                    json_ready(cumulative_high) if cumulative_exact else None
                ),
                "cumulative_difference_vs_constant_population_lower_czk": json_ready(
                    cumulative_low
                ),
                "cumulative_difference_vs_constant_population_upper_czk": json_ready(
                    cumulative_high
                ),
                "cumulative_scenario_revenue_czk": (
                    json_ready(cumulative_revenue_high)
                    if cumulative_revenue_exact
                    else None
                ),
                "cumulative_scenario_revenue_czk_lower": json_ready(
                    cumulative_revenue_low
                ),
                "cumulative_scenario_revenue_czk_upper": json_ready(
                    cumulative_revenue_high
                ),
                "tax_base_year": tax_base_year,
                "tax_base_real_growth_pct": 0.0,
                "legislative_assumption": (
                    f"hold_verified_{rud_context['regime_id']}_coefficients_constant"
                ),
                "legislative_assumption_status": "hypothetical_not_guaranteed_future_law",
                "legislation_effect_status": "not_guaranteed_future_legal_regime",
            }
            rows_for_scenario.append(row)
            annual_rows.append(row)
        scenario_years[scenario] = rows_for_scenario

    # Sensitivity rows for every scenario and constant-population baseline.
    def add_sensitivity(
        scenario,
        year,
        dimension,
        effect_type,
        assumption_value,
        alt_share,
        alt_revenue,
        core,
        alt_inputs,
        status="exact",
        note=None,
        engine_status=None,
    ):
        alt_exact = alt_revenue["exact"] and core["revenue"]["exact"]
        effect_low = alt_revenue["total_lower"] - core["revenue"]["total_upper"]
        effect_high = alt_revenue["total_upper"] - core["revenue"]["total_lower"]
        if effect_low > effect_high:
            effect_low, effect_high = effect_high, effect_low
        legislation_alt = {
            "legislation_regime_id": alt_inputs["legislation_regime_id"],
            "legislation_assumption": alt_inputs.get("legislation_assumption"),
            "legislation_assumption_status": "hypothetical_not_guaranteed_future_law",
            "legislation_parameters_reference": (
                f"rud:{selected['rud']['fingerprint']}."
                f"{alt_inputs['legislation_regime_id']}"
            ),
            "main_tax_share_rate": alt_inputs["main_tax_share_rate"],
            "employment_tax_share_rate": alt_inputs["employment_tax_share_rate"],
            "main_tax_base_czk": alt_inputs["main_tax_base_czk"],
            "employment_tax_base_czk": alt_inputs["employment_tax_base_czk"],
            "tax_base_factor": alt_inputs["tax_base_factor"],
            "tax_base_real_growth_pct": alt_inputs["tax_base_real_growth_pct"],
        }
        core_legislation = {
            "core_legislation_regime_id": rud_context["regime_id"],
            "core_legislation_assumption_status": "hypothetical_not_guaranteed_future_law",
            "core_main_tax_share_rate": baseline_rates["main_tax_share_rate"],
            "core_employment_tax_share_rate": baseline_rates["employment_tax_share_rate"],
            "core_main_tax_base_czk": base_main,
            "core_employment_tax_base_czk": base_employment,
            "core_tax_base_factor": 1.0,
            "core_tax_base_real_growth_pct": 0.0,
        }
        sensitivity_rows.append(
            {
                "scenario": scenario,
                "year": year,
                "sensitivity_dimension": dimension,
                "effect_type": effect_type,
                "assumption_value": assumption_value,
                "status": "exact" if alt_exact else "bounded_uncertain_raw_area",
                "engine_status": engine_status or status,
                "note": note,
                "population_input": json_ready(alt_inputs["population"]),
                "school_input": json_ready(alt_inputs["school"]),
                "employees_input": json_ready(alt_inputs["employees"]),
                "core_population_input": json_ready(core["population"]),
                "core_school_input": json_ready(core["school"]),
                "core_employees_input": json_ready(core["employees"]),
                **core_legislation,
                **legislation_alt,
                "statutory_share_pct": json_ready(alt_share["share_upper"])
                if alt_share["exact"]
                else None,
                "statutory_share_pct_lower": json_ready(alt_share["share_lower"]),
                "statutory_share_pct_upper": json_ready(alt_share["share_upper"]),
                "main_revenue_czk": json_ready(alt_revenue["main_upper"])
                if alt_revenue["exact"]
                else None,
                "main_revenue_czk_lower": json_ready(alt_revenue["main_lower"]),
                "main_revenue_czk_upper": json_ready(alt_revenue["main_upper"]),
                "employment_revenue_czk": json_ready(alt_revenue["employment_upper"])
                if alt_revenue["exact"]
                else None,
                "employment_revenue_czk_lower": json_ready(alt_revenue["employment_lower"]),
                "employment_revenue_czk_upper": json_ready(alt_revenue["employment_upper"]),
                "total_revenue_czk": json_ready(alt_revenue["total_upper"])
                if alt_revenue["exact"]
                else None,
                "total_revenue_czk_lower": json_ready(alt_revenue["total_lower"]),
                "total_revenue_czk_upper": json_ready(alt_revenue["total_upper"]),
                "effect_vs_core_czk": (
                    json_ready(alt_revenue["total_upper"] - core["revenue"]["total_upper"])
                    if alt_exact
                    else None
                ),
                "effect_vs_core_lower_czk": json_ready(effect_low),
                "effect_vs_core_upper_czk": json_ready(effect_high),
                "core_total_revenue_czk": (
                    json_ready(core["revenue"]["total_upper"])
                    if core["revenue"]["exact"]
                    else None
                ),
                "tax_base_year": tax_base_year,
            }
        )

    # Tax-base growth sensitivities for each scenario and constant baseline.
    constant_core = {
        "population": baseline_population,
        "school": baseline_school,
        "employees": baseline_employees,
        "share": baseline_share,
        "revenue": baseline_base_revenue,
    }
    all_core = {
        ("constant_population_baseline", year): {
            **constant_core,
            "year": year,
        }
        for year in demography["years"]
    }
    all_core.update(
        {(scenario, year): {**core, "year": year} for (scenario, year), core in core_by.items()}
    )
    for (scenario, year), core in all_core.items():
        for growth_pct in growth_values:
            if abs(growth_pct) < 1e-12:
                continue
            factor = _growth_factor(growth_pct, year, tax_base_year)
            alt_main_base = base_main * factor
            alt_employment_base = base_employment * factor
            alt_revenue = _revenue_bounds(
                core["share"],
                baseline_rates,
                alt_main_base,
                alt_employment_base,
            )
            add_sensitivity(
                scenario,
                year,
                "tax_base_real_growth",
                "macroeconomic",
                f"real_growth_{growth_pct:+}_pct_per_year_from_{tax_base_year}",
                core["share"],
                alt_revenue,
                core,
                alt_inputs={
                    "population": core["population"],
                    "school": core["school"],
                    "employees": core["employees"],
                    "legislation_regime_id": rud_context["regime_id"],
                    "legislation_assumption": (
                        f"hold_verified_{rud_context['regime_id']}_coefficients_constant"
                    ),
                    "main_tax_share_rate": baseline_rates["main_tax_share_rate"],
                    "employment_tax_share_rate": baseline_rates[
                        "employment_tax_share_rate"
                    ],
                    "main_tax_base_czk": alt_main_base,
                    "employment_tax_base_czk": alt_employment_base,
                    "tax_base_factor": factor,
                    "tax_base_real_growth_pct": growth_pct,
                },
                note=(
                    "Hypothetical constant real annual growth of the national tax "
                    "base; not a forecast."
                ),
            )
        if alt_params is not None and alt_rates is not None:
            alt_share, alt_revenue = _row_revenue(
                context,
                alt_params,
                alt_rates,
                population=core["population"],
                school=core["school"],
                employees=core["employees"],
                main_base_czk=base_main,
                employment_base_czk=base_employment,
            )
            add_sensitivity(
                scenario,
                year,
                "legislation",
                "legislative",
                f"hold_{alternative['regime_id']}_coefficients_and_rates_constant",
                alt_share,
                alt_revenue,
                core,
                alt_inputs={
                    "population": core["population"],
                    "school": core["school"],
                    "employees": core["employees"],
                    "legislation_regime_id": alternative["regime_id"],
                    "legislation_assumption": (
                        f"hold_{alternative['regime_id']}_coefficients_and_rates_constant"
                    ),
                    "main_tax_share_rate": alt_rates["main_tax_share_rate"],
                    "employment_tax_share_rate": alt_rates[
                        "employment_tax_share_rate"
                    ],
                    "main_tax_base_czk": base_main,
                    "employment_tax_base_czk": base_employment,
                    "tax_base_factor": 1.0,
                    "tax_base_real_growth_pct": 0.0,
                },
                note=(
                    "Hypothetical hold-constant of the previous verified coefficients "
                    "and rates; not a legal forecast or guaranteed future regime."
                ),
            )
        scenario_for_school = scenario
        if scenario == "constant_population_baseline":
            continue
        # School criterion held constant at baseline school count.
        alt_share, alt_revenue = _row_revenue(
            context,
            baseline_params,
            baseline_rates,
            population=core["population"],
            school=baseline_school,
            employees=baseline_employees,
            main_base_czk=base_main,
            employment_base_czk=base_employment,
        )
        add_sensitivity(
            scenario_for_school,
            year,
            "school_criterion",
            "school_criterion_sensitivity",
            "constant_baseline_school_count",
            alt_share,
            alt_revenue,
            core,
            alt_inputs={
                "population": core["population"],
                "school": baseline_school,
                "employees": baseline_employees,
                "legislation_regime_id": rud_context["regime_id"],
                "legislation_assumption": (
                    f"hold_verified_{rud_context['regime_id']}_coefficients_constant"
                ),
                "main_tax_share_rate": baseline_rates["main_tax_share_rate"],
                "employment_tax_share_rate": baseline_rates[
                    "employment_tax_share_rate"
                ],
                "main_tax_base_czk": base_main,
                "employment_tax_base_czk": base_employment,
                "tax_base_factor": 1.0,
                "tax_base_real_growth_pct": 0.0,
            },
            note="Sensitivity holding the school criterion at the baseline annex count.",
        )
        working_ratio = _scenario_working_ratio(demography, scenario_for_school, year)
        if working_ratio is None:
            sensitivity_rows.append(
                {
                    "scenario": scenario_for_school,
                    "year": year,
                    "sensitivity_dimension": "employment",
                    "effect_type": "employment_assumption_sensitivity",
                    "assumption_value": "working_age_15_64_proportional",
                    "status": "unavailable",
                    "engine_status": "unavailable",
                    "note": "Projected working-age group or baseline is unavailable.",
                    "population_input": json_ready(core["population"]),
                    "school_input": json_ready(core["school"]),
                    "employees_input": None,
                    "core_population_input": json_ready(core["population"]),
                    "core_school_input": json_ready(core["school"]),
                    "core_employees_input": json_ready(core["employees"]),
                    "legislation_regime_id": rud_context["regime_id"],
                    "legislation_assumption_status": (
                        "hypothetical_not_guaranteed_future_law"
                    ),
                    "main_tax_share_rate": baseline_rates["main_tax_share_rate"],
                    "employment_tax_share_rate": baseline_rates[
                        "employment_tax_share_rate"
                    ],
                    "core_legislation_regime_id": rud_context["regime_id"],
                    "core_main_tax_share_rate": baseline_rates["main_tax_share_rate"],
                    "core_employment_tax_share_rate": baseline_rates[
                        "employment_tax_share_rate"
                    ],
                    "tax_base_year": tax_base_year,
                    "tax_base_factor": None,
                    "tax_base_real_growth_pct": None,
                }
            )
        else:
            alt_employees = baseline_employees * working_ratio
            alt_share, alt_revenue = _row_revenue(
                context,
                baseline_params,
                baseline_rates,
                population=core["population"],
                school=core["school"],
                employees=alt_employees,
                main_base_czk=base_main,
                employment_base_czk=base_employment,
            )
            add_sensitivity(
                scenario_for_school,
                year,
                "employment",
                "employment_assumption_sensitivity",
                "working_age_15_64_proportional",
                alt_share,
                alt_revenue,
                core,
                alt_inputs={
                    "population": core["population"],
                    "school": core["school"],
                    "employees": alt_employees,
                    "legislation_regime_id": rud_context["regime_id"],
                    "legislation_assumption": (
                        f"hold_verified_{rud_context['regime_id']}_coefficients_constant"
                    ),
                    "main_tax_share_rate": baseline_rates["main_tax_share_rate"],
                    "employment_tax_share_rate": baseline_rates[
                        "employment_tax_share_rate"
                    ],
                    "main_tax_base_czk": base_main,
                    "employment_tax_base_czk": base_employment,
                    "tax_base_factor": 1.0,
                    "tax_base_real_growth_pct": 0.0,
                },
                note=(
                    "Hypothetical proportional scaling of municipal employee count "
                    "with projected resident working-age 15-64 group."
                ),
            )
    # Horizon summary per scenario and constant baseline.
    horizon_rows = []
    scenario_names = ["constant_population_baseline", *demography["scenarios"]]
    for scenario in scenario_names:
        if scenario == "constant_population_baseline":
            rows = [
                {
                    "scenario": scenario,
                    "year": row["year"],
                    "population": _dec(row["population_input"]),
                    "share_lower": baseline_share["share_lower"],
                    "share_upper": baseline_share["share_upper"],
                    "share_exact": baseline_share["exact"],
                    "revenue": baseline_base_revenue,
                    "annual_low": ZERO,
                    "annual_high": ZERO,
                    "cum_low": ZERO,
                    "cum_high": ZERO,
                    "status": "exact"
                    if baseline_base_revenue["exact"]
                    else "bounded_uncertain_raw_area",
                    "cumulative_status": "exact"
                    if cumulative_baseline_exact
                    else "bounded_uncertain_raw_area",
                }
                for row in baseline_rows
            ]
        else:
            rows = []
            for row in scenario_years[scenario]:
                rows.append(
                    {
                        "scenario": scenario,
                        "year": row["year"],
                        "population": _dec(row["population_input"]),
                        "share_lower": _dec(row["statutory_share_pct_lower"]),
                        "share_upper": _dec(row["statutory_share_pct_upper"]),
                        "share_exact": row.get("statutory_share_pct") is not None,
                        "annual_low": _dec(
                            row["annual_difference_vs_constant_population_lower_czk"]
                        ),
                        "annual_high": _dec(
                            row["annual_difference_vs_constant_population_upper_czk"]
                        ),
                        "cum_low": _dec(
                            row["cumulative_difference_vs_constant_population_lower_czk"]
                        ),
                        "cum_high": _dec(
                            row["cumulative_difference_vs_constant_population_upper_czk"]
                        ),
                        "status": row["status"],
                        "cumulative_status": row.get(
                            "cumulative_status", row["status"]
                        ),
                        "revenue_bounds": (
                            row.get("total_revenue_czk_upper"),
                            row.get("total_revenue_czk_upper"),
                        ),
                    }
                )
        if not rows:
            continue
        last = rows[-1]
        horizon_status = last.get("cumulative_status", last["status"])
        if scenario == "constant_population_baseline":
            last_population = last["population"]
            cumulative_revenue_low = baseline_base_revenue["total_lower"] * len(rows)
            cumulative_revenue_high = baseline_base_revenue["total_upper"] * len(rows)
            cumulative_exact = horizon_status == "exact"
            cumulative_demographic_low = cumulative_demographic_high = ZERO
        else:
            last_population = last["population"]
            scenario_rows = scenario_years[scenario]
            cumulative_revenue_low = sum(
                (_dec(row["total_revenue_czk_lower"]) for row in scenario_rows),
                ZERO,
            )
            cumulative_revenue_high = sum(
                (_dec(row["total_revenue_czk_upper"]) for row in scenario_rows),
                ZERO,
            )
            cumulative_exact = horizon_status == "exact"
            cumulative_demographic_low = last["cum_low"]
            cumulative_demographic_high = last["cum_high"]
        baseline_low = baseline_base_revenue["total_lower"] * len(rows)
        baseline_high = baseline_base_revenue["total_upper"] * len(rows)
        horizon_rows.append(
            {
                "scenario": scenario,
                "first_year": rows[0]["year"],
                "last_year": rows[-1]["year"],
                "years": len(rows),
                "baseline_population": json_ready(baseline_population),
                "final_population_input": json_ready(last_population),
                "final_population_difference": json_ready(last_population - baseline_population),
                "final_statutory_share_pct": (
                    json_ready(last["share_upper"])
                    if last["share_exact"]
                    else None
                ),
                "final_statutory_share_pct_lower": json_ready(last["share_lower"]),
                "final_statutory_share_pct_upper": json_ready(last["share_upper"]),
                "cumulative_revenue_czk": (
                    json_ready(cumulative_revenue_high) if cumulative_exact else None
                ),
                "cumulative_revenue_czk_lower": json_ready(cumulative_revenue_low),
                "cumulative_revenue_czk_upper": json_ready(cumulative_revenue_high),
                "cumulative_constant_population_baseline_revenue_czk": (
                    json_ready(baseline_high)
                    if baseline_base_revenue["exact"]
                    else None
                ),
                "cumulative_constant_population_baseline_revenue_czk_lower": json_ready(
                    baseline_low
                ),
                "cumulative_constant_population_baseline_revenue_czk_upper": json_ready(
                    baseline_high
                ),
                "cumulative_demographic_effect_czk": (
                    json_ready(cumulative_demographic_high)
                    if cumulative_exact
                    else None
                ),
                "cumulative_demographic_effect_lower_czk": json_ready(
                    cumulative_demographic_low
                ),
                "cumulative_demographic_effect_upper_czk": json_ready(
                    cumulative_demographic_high
                ),
                "status": horizon_status,
                "final_year_status": last["status"],
                "legislative_assumption_status": (
                    "hypothetical_not_guaranteed_future_law"
                ),
            }
        )
    # Effects summary: demographic and sensitivity effects in long form.
    effects_summary = []
    all_years = list(demography["years"])
    for scenario in ["constant_population_baseline", *demography["scenarios"]]:
        if scenario != "constant_population_baseline":
            rows = scenario_years[scenario]
            last = rows[-1]
            cumulative_status = last.get("cumulative_status", last["status"])
            effects_summary.append(
                {
                    "scenario": scenario,
                    "effect_type": "demographic",
                    "assumption_value": "full_recomputed_share_vs_constant_population_baseline",
                    "sensitivity_dimension": "demographic",
                    "years_requested": ";".join(str(year) for year in all_years),
                    "years_available": ";".join(
                        str(row["year"])
                        for row in rows
                        if row.get("total_revenue_czk_lower") is not None
                    ),
                    "years_unavailable": "",
                    "years_bounded": ";".join(
                        str(row["year"])
                        for row in rows
                        if row["status"] != "exact"
                    ),
                    "coverage_status": "complete",
                    "cumulative_status": cumulative_status,
                    "final_year_status": last["status"],
                    "final_year_effect_czk": last.get(
                        "annual_difference_vs_constant_population_czk"
                    ),
                    "final_year_effect_lower_czk": last.get(
                        "annual_difference_vs_constant_population_lower_czk"
                    ),
                    "final_year_effect_upper_czk": last.get(
                        "annual_difference_vs_constant_population_upper_czk"
                    ),
                    "cumulative_effect_czk": (
                        last.get("cumulative_difference_vs_constant_population_czk")
                        if cumulative_status == "exact"
                        else None
                    ),
                    "cumulative_effect_lower_czk": last.get(
                        "cumulative_difference_vs_constant_population_lower_czk"
                    ),
                    "cumulative_effect_upper_czk": last.get(
                        "cumulative_difference_vs_constant_population_upper_czk"
                    ),
                    "partial_cumulative_effect_czk": None,
                    "partial_cumulative_effect_lower_czk": None,
                    "partial_cumulative_effect_upper_czk": None,
                    "status": cumulative_status,
                    "note": (
                        "Difference from constant-population baseline with identical "
                        "legislation, tax base and other municipalities."
                    ),
                }
            )
        groups = {}
        for row in sensitivity_rows:
            if row["scenario"] != scenario:
                continue
            key = (
                row["effect_type"],
                row["assumption_value"],
                row["sensitivity_dimension"],
            )
            groups.setdefault(key, []).append(row)
        for (effect_type, assumption, dimension), items in sorted(groups.items()):
            by_year = {int(item["year"]): item for item in items}
            available_years = []
            unavailable_years = []
            bounded_years = []
            for year in all_years:
                item = by_year.get(year)
                if (
                    item is None
                    or item.get("status") == "unavailable"
                    or item.get("effect_vs_core_lower_czk") in (None, "")
                    or item.get("effect_vs_core_upper_czk") in (None, "")
                ):
                    unavailable_years.append(year)
                    continue
                available_years.append(year)
                if item.get("status") != "exact":
                    bounded_years.append(year)
            available_items = [by_year[year] for year in available_years]
            complete_coverage = len(available_years) == len(all_years)
            partial_low = sum(
                (
                    _dec(item["effect_vs_core_lower_czk"])
                    for item in available_items
                ),
                ZERO,
            )
            partial_high = sum(
                (
                    _dec(item["effect_vs_core_upper_czk"])
                    for item in available_items
                ),
                ZERO,
            )
            partial_points_available = bool(available_items) and all(
                item.get("effect_vs_core_czk") not in (None, "")
                for item in available_items
            )
            partial_point = (
                json_ready(
                    sum((_dec(item["effect_vs_core_czk"]) for item in available_items), ZERO)
                )
                if partial_points_available
                else None
            )
            if complete_coverage:
                cumulative_lower = json_ready(partial_low)
                cumulative_upper = json_ready(partial_high)
                cumulative_status = (
                    "exact"
                    if all(item.get("status") == "exact" for item in available_items)
                    else "bounded_uncertain_raw_area"
                )
                cumulative_effect = partial_point if cumulative_status == "exact" else None
                coverage_status = "complete"
            else:
                cumulative_lower = None
                cumulative_upper = None
                cumulative_effect = None
                coverage_status = "unavailable" if not available_years else "partial"
                cumulative_status = (
                    "unavailable" if not available_years else "partial_unavailable"
                )
            last_year = all_years[-1]
            last_item = by_year.get(last_year)
            last_available = (
                last_item is not None
                and last_item.get("status") != "unavailable"
                and last_item.get("effect_vs_core_lower_czk") not in (None, "")
                and last_item.get("effect_vs_core_upper_czk") not in (None, "")
            )
            final_status = (
                last_item.get("status", "unavailable")
                if last_item is not None
                else "unavailable"
            )
            note = next(
                (item.get("note") for item in items if item.get("note")), None
            )
            if not complete_coverage:
                missing_text = ", ".join(str(year) for year in unavailable_years)
                note = (
                    f"{note or ''} Full-horizon cumulative bounds are unavailable "
                    f"because sensitivity data are unavailable for year(s) {missing_text}; "
                    "partial_cumulative_* values cover only available years and are not "
                    "a bound for the full horizon."
                ).strip()
            effects_summary.append(
                {
                    "scenario": scenario,
                    "effect_type": effect_type,
                    "assumption_value": assumption,
                    "sensitivity_dimension": dimension,
                    "years_requested": ";".join(str(year) for year in all_years),
                    "years_available": ";".join(str(year) for year in available_years),
                    "years_unavailable": ";".join(str(year) for year in unavailable_years),
                    "years_bounded": ";".join(str(year) for year in bounded_years),
                    "coverage_status": coverage_status,
                    "cumulative_status": cumulative_status,
                    "final_year_status": final_status,
                    "final_year_effect_czk": (
                        last_item.get("effect_vs_core_czk") if last_available else None
                    ),
                    "final_year_effect_lower_czk": (
                        last_item.get("effect_vs_core_lower_czk") if last_available else None
                    ),
                    "final_year_effect_upper_czk": (
                        last_item.get("effect_vs_core_upper_czk") if last_available else None
                    ),
                    "cumulative_effect_czk": cumulative_effect,
                    "cumulative_effect_lower_czk": cumulative_lower,
                    "cumulative_effect_upper_czk": cumulative_upper,
                    "partial_cumulative_effect_czk": partial_point,
                    "partial_cumulative_effect_lower_czk": (
                        json_ready(partial_low) if available_items else None
                    ),
                    "partial_cumulative_effect_upper_czk": (
                        json_ready(partial_high) if available_items else None
                    ),
                    "status": cumulative_status,
                    "note": note,
                }
            )
    limitations.update(
        {
            "legislation_held_constant_not_guaranteed_future_legal_regime",
            "national_population_other_municipalities_and_conditions_held_at_baseline",
            "school_criterion_scaled_by_projected_age_6_14_previous_year_proxy",
            "employment_held_constant_baseline_count",
            "future_tax_base_constant_real_2025_and_sensitivity_only",
            "property_tax_and_other_non_rud_revenues_excluded",
            "full_recalculation_not_marginal_extrapolation",
            "fiscal_scenarios_not_legal_entitlement_or_forecast",
            "web_publication_not_implemented",
        }
    )
    assumptions = [
        "Národní populace není samostatně prognózována: ostatní obce zůstávají na "
        "ověřené příloze posledního RUD režimu a mění se pouze populace zaměřené obce "
        "podle demografického scénáře.",
        "Školní kritérium je škálováno proxy podílem populace ve věku 6–14 let "
        "z demografické projekce k výchozímu stavu a ukotveno na poslední oficiální "
        "školní počet z RUD přílohy; jde o proxy za skutečný počet dětí a žáků ve "
        "školách zřizovaných obcí.",
        "Zaměstnanost je ve výchozím scénáři držena na baseline počtu zaměstnanců "
        "z poslední RUD přílohy; citlivostní varianta ji poměrově škáluje podle "
        "projektované populace 15–64 let.",
        "Budoucí daňový základ je v základním scénáři držen v reálných cenách roku "
        f"{tax_base_year} na úrovni úplného statutárního hrubého výnosu; citlivostní "
        "scénáře přidávají pouze explicitně zvolený hypotetický reálný roční růst.",
        "Legislativní koeficienty a zákonné sazby posledního ověřeného režimu "
        f"({rud_context['regime_id']}) se pro budoucí roky drží konstantní pouze jako "
        "podmíněný scénář; nejde o záruku budoucí právní úpravy. Citlivost s předchozím "
        "ověřeným režimem je hypotetická.",
        "Katastrální výměra se drží na baseline hrubé výměře z ověřeného zdroje a "
        "započtená výměra se přepočítává stropem 10 ha na obyvatele; daň z nemovitých "
        "věcí a ostatní nesdílené příjmy nejsou součástí modelu.",
        "RUD podíl se pro každý projektovaný rok a scénář přepočítává plně z národních "
        "jmenovatelů a zákonných koeficientů; nejde o lineární extrapolaci marginálního "
        "efektu jednoho obyvatele.",
    ]
    # Validation and output files.
    status = "validation_failed" if material_failure else "complete_with_limitations"
    validation = json_ready(
        {
            "status": status,
            "municipality": municipality,
            "dependencies": resolution,
            "dependency_municipality_check": {
                kind: selected[kind]["municipality"] for kind in selected
            },
            "tax_base_year": tax_base_year,
            "first_fiscal_year": demography["years"][0],
            "last_fiscal_year": demography["years"][-1],
            "requested_to": requested_to,
            "demography_original_end_year": demography["original_end_year"],
            "horizon_clipped_to_requested_to": demography["horizon_clipped"],
            "years": demography["years"],
            "tax_base_source_verification": tax_base_comparison
            or {"status": "unavailable", "reason": legacy_error},
            "baseline": {
                "baseline_population": baseline_population,
                "opening_school_age_6_14": demography["opening_school"],
                "opening_working_age_15_64": demography["opening_working_age"],
                "opening_stock_total": demography["opening_total"],
                "closing_population_observed": demography["closing_population_observed"],
                "official_annex_population": focus.population,
                "official_annex_published_share_pct": focus.share_pct,
                "official_annex_recomputed_share_pct": official_share["share_upper"],
                "official_annex_difference_pct_points": official_difference,
                "official_annex_share_validated": baseline_annex_valid,
                "demographic_opening_share_validated": (
                    baseline_share["exact"]
                    and abs(baseline_share["share_upper"] - focus.share_pct)
                    <= Decimal("0.00000101")
                ),
            },
            "legislation": {
                "selected_regime_id": rud_context["regime_id"],
                "decree_number": rud_context["decree_number"],
                "verified_period": [rud_context["period_start"], rud_context["period_end"]],
                "baseline_rates": baseline_rates,
                "alternative_sensitivity": (
                    {key: value for key, value in alternative.items() if key != "parameters"}
                    if alternative
                    else None
                ),
                "assumption": (
                    "Coefficients and statutory rates of the latest verified regime are "
                    "held constant for projection years as a conditional scenario, not "
                    "a guaranteed future legal regime."
                ),
                "guaranteed_future_regime": False,
            },
            "finance_baseline": {
                "latest_actual": finance["latest_actual"],
                "actual_year_count": finance["actual_year_count"],
                "price_index": finance["price_index"],
            },
            "tax_base": {
                "source_id": "fa_statutory_gross_revenue",
                "base_year": tax_base_year,
                "base_main_czk": base_main,
                "base_employment_czk": base_employment,
                "real_growth_sensitivity_pct_per_year": growth_values,
                "price_base": f"constant real CZK of {tax_base_year}",
                "incomplete_2026_used_as_complete": False,
                "comparison_status": (tax_base_comparison or {}).get("status"),
                "comparison_base_year_covered": tax_base_comparison_base_year_covered,
                "comparison_coverage_policy": (
                    "the model contract requires the selected tax base year to be "
                    "covered by the legacy-versus-statutory comparison; partial "
                    "comparison status remains explicit and is not reported as full"
                ),
            },
            "assumptions": assumptions,
            "effects_summary_file": "effects_summary.csv",
            "limitations": sorted(limitations),
            "issues": issues,
            "checks": {
                "dependencies_verified": True,
                "scenarios_calculated": demography["scenarios"],
                "years_calculated": demography["years"],
                "recalculation": "full_components_and_national_denominators",
                "marginal_extrapolation_used": False,
                "constant_population_baseline_present": True,
                "sensitivity_dimensions": [
                    "tax_base_real_growth",
                    "legislation",
                    "school_criterion",
                    "employment",
                ],
            },
            "publication_approval": "pending",
            "web_publication": "not_implemented",
        }
    )
    evidence_findings = []
    horizon_by_scenario = {row["scenario"]: row for row in horizon_rows}
    for scenario in demography["scenarios"]:
        horizon = horizon_by_scenario[scenario]
        evidence_findings.append(
            {
                "id": f"FISCAL-DEMOGRAPHIC-CUMULATIVE-{_stable_slug(scenario)}",
                "kind": "conditional_scenario",
                "scenario": scenario,
                "year": horizon["last_year"],
                "field": "cumulative_difference_vs_constant_population_czk",
                "value": horizon["cumulative_demographic_effect_czk"],
                "value_lower": horizon["cumulative_demographic_effect_lower_czk"],
                "value_upper": horizon["cumulative_demographic_effect_upper_czk"],
                "final_year_status": horizon["final_year_status"],
                "status": horizon["status"],
                "source_file": "horizon_summary.csv",
                "source_ids": [
                    f"demography:{selected['demography']['fingerprint']}",
                    f"finance:{selected['finance']['fingerprint']}",
                    f"rud:{selected['rud']['fingerprint']}",
                    "fa_statutory_gross_revenue",
                    rud_context["annex_source_id"],
                ],
                "definition": (
                    "Cumulative difference of fully recalculated RUD-based modelled "
                    "revenue from constant-population baseline under identical "
                    "legislation, tax base and other municipalities."
                ),
            }
        )
    last_baseline = baseline_rows[-1]
    baseline_status = last_baseline.get(
        "cumulative_status", last_baseline["status"]
    )
    evidence_findings.append(
        {
            "id": "FISCAL-CONSTANT-POPULATION-BASELINE-HORIZON",
            "kind": "constant_population_baseline",
            "scenario": "constant_population_baseline",
            "year": last_baseline["year"],
            "field": "cumulative_revenue_czk",
            "value": last_baseline.get("cumulative_revenue_czk"),
            "value_lower": last_baseline.get("cumulative_revenue_czk_lower"),
            "value_upper": last_baseline.get("cumulative_revenue_czk_upper"),
            "status": baseline_status,
            "source_file": "constant_population_baseline.csv",
            "source_ids": [
                f"demography:{selected['demography']['fingerprint']}",
                f"finance:{selected['finance']['fingerprint']}",
                f"rud:{selected['rud']['fingerprint']}",
                "fa_statutory_gross_revenue",
                rud_context["annex_source_id"],
            ],
            "definition": (
                "Cumulative modelled RUD revenue under the constant-population baseline "
                "with identical legislation, real tax base and other municipalities."
            ),
        }
    )
    for effect_row in effects_summary:
        if effect_row["effect_type"] == "demographic":
            continue
        slug = _stable_slug(effect_row["assumption_value"])
        evidence_findings.append(
            {
                "id": (
                    f"FISCAL-{effect_row['effect_type'].upper()}-"
                    f"{_stable_slug(effect_row['scenario'])}-{slug}"
                ),
                "kind": "conditional_sensitivity",
                "scenario": effect_row["scenario"],
                "effect_type": effect_row["effect_type"],
                "sensitivity_dimension": effect_row.get("sensitivity_dimension"),
                "assumption_value": effect_row["assumption_value"],
                "year": demography["years"][-1],
                "field": "cumulative_effect_czk",
                "value": effect_row.get("cumulative_effect_czk"),
                "value_lower": effect_row.get("cumulative_effect_lower_czk"),
                "value_upper": effect_row.get("cumulative_effect_upper_czk"),
                "coverage_status": effect_row.get("coverage_status"),
                "cumulative_status": effect_row.get("cumulative_status"),
                "final_year_status": effect_row.get("final_year_status"),
                "years_requested": effect_row.get("years_requested"),
                "years_available": effect_row.get("years_available"),
                "years_unavailable": effect_row.get("years_unavailable"),
                "years_bounded": effect_row.get("years_bounded"),
                "partial_cumulative_effect_czk": effect_row.get(
                    "partial_cumulative_effect_czk"
                ),
                "partial_cumulative_effect_lower_czk": effect_row.get(
                    "partial_cumulative_effect_lower_czk"
                ),
                "partial_cumulative_effect_upper_czk": effect_row.get(
                    "partial_cumulative_effect_upper_czk"
                ),
                "status": effect_row["status"],
                "source_file": "effects_summary.csv",
                "source_ids": [
                    f"demography:{selected['demography']['fingerprint']}",
                    f"finance:{selected['finance']['fingerprint']}",
                    f"rud:{selected['rud']['fingerprint']}",
                    "fa_statutory_gross_revenue",
                    rud_context["annex_source_id"],
                ],
                "definition": effect_row.get("note"),
                "traceability": {
                    "summary_file": "effects_summary.csv",
                    "sensitivity_file": "sensitivity.csv",
                    "scenario": effect_row["scenario"],
                    "effect_type": effect_row["effect_type"],
                    "assumption_value": effect_row["assumption_value"],
                    "sensitivity_dimension": effect_row.get("sensitivity_dimension"),
                },
            }
        )
    evidence_usable = status != "validation_failed" and not material_failure
    if not evidence_usable:
        for finding in evidence_findings:
            finding["numeric_status"] = finding.get("status")
            finding["status"] = "rejected"
    consumption_contract = (
        {
            "evidence_status": status,
            "usable": True,
            "accepted_validation_statuses": ["complete", "complete_with_limitations"],
            "rule": (
                "Findings with status 'rejected' must be ignored. Findings with "
                "'partial_unavailable' or 'unavailable' cumulative status are not "
                "full-horizon effects; use explicit bounds where provided and treat "
                "partial_cumulative_* values as partial subtotals only."
            ),
        }
        if evidence_usable
        else {
            "evidence_status": status,
            "usable": False,
            "reason": "validation_failed",
            "rejected_finding_count": len(evidence_findings),
            "rule": (
                "Terminal validation failed; every emitted finding is marked rejected "
                "and must not be consumed. Resolve validation issues and rerun."
            ),
        }
    )
    evidence = json_ready(
        {
            "municipality": municipality,
            "status": status,
            "dependencies": resolution,
            "definitions": {
                "demographic_effect": (
                    "Scenario modelled revenue minus constant-population baseline modelled "
                    "revenue with the same legislation, tax base and other municipalities."
                ),
                "legislative_effect": (
                    "Difference between holding latest verified coefficients/rates and "
                    "holding the previous verified coefficients/rates; hypothetical "
                    "sensitivity, not a guaranteed future law."
                ),
                "macroeconomic_effect": (
                    "Difference under hypothetical constant real tax-base growth versus "
                    "constant real baseline; not a forecast."
                ),
                "constant_population_baseline": (
                    "Focus population, school criterion and employees held at baseline "
                    "with other municipalities and tax base fixed in real terms."
                ),
            },
            "findings": evidence_findings,
            "consumption_contract": consumption_contract,
            "tax_base_source_verification": tax_base_comparison,
            "assumptions": assumptions,
            "limitations": sorted(limitations),
            "source_registry": "sources.json",
            "validation": "validation.json",
            "framework_version": version("municipal-development-framework"),
            "publication_approval": "pending",
            "analysis_origin": "deterministic",
        }
    )
    validation["consumption_contract"] = consumption_contract
    digest, identity = _fingerprint(parameters_identity, dependency_fingerprints, source_hashes)
    destination = out / "results" / digest
    checkpoint_path = out / "checkpoint.json"
    execution = {
        "analytical_fingerprint": digest,
        "identity_contract": _identity_contract(),
        "invocation": {
            "query": query,
            "district": district,
            "runs_root": str(runs_root),
            "demography_run": None if demography_run is None else str(demography_run),
            "finance_run": None if finance_run is None else str(finance_run),
            "rud_run": None if rud_run is None else str(rud_run),
            "cache": str(cache),
            "tax_base_growth": growth_values,
            "requested_to": requested_to,
            "offline": bool(offline),
        },
        "selected_dependencies": {
            kind: {
                "path": _display_path(selected[kind]["path"]),
                "fingerprint": selected[kind]["fingerprint"],
                "result_directory": selected[kind]["checkpoint"].get("result_directory"),
            }
            for kind in ("demography", "finance", "rud")
        },
        "decision_reasons": resolution.get("decisions"),
        "rejected_candidates": resolution.get("rejected_candidates"),
    }
    if checkpoint_path.exists():
        checkpoint = _read_json(checkpoint_path)
        if _reusable_checkpoint(checkpoint, digest, destination):
            execution_path = destination / EXECUTION_METADATA_FILE
            write_json(execution_path, json_ready(execution))
            files = {
                file.name: sha256(file)
                for file in sorted(destination.iterdir())
                if file.is_file()
            }
            checkpoint["files"] = files
            checkpoint["analytical_fingerprint"] = digest
            checkpoint["analytical_files"] = {
                name: files[name] for name in sorted(ANALYTICAL_OUTPUT_FILES) if name in files
            }
            checkpoint["artifact_fingerprint"] = _artifact_fingerprint(files)
            checkpoint["execution_metadata_file"] = EXECUTION_METADATA_FILE
            checkpoint["identity_contract"] = _identity_contract()
            write_json(checkpoint_path, checkpoint)
            return checkpoint, True
    destination.mkdir(parents=True, exist_ok=True)
    write_json(
        destination / "sources.json",
        json_ready(
            {
                "dependencies": resolution,
                "dependency_fingerprints": dependency_fingerprints,
                "source_objects_used": rud_context["used_sources"],
                "tax_base_primary": "fa_statutory_gross_revenue",
                "tax_base_legacy": "fa_tax_collections",
                "municipality": municipality,
                "execution_metadata_file": EXECUTION_METADATA_FILE,
            }
        ),
    )
    write_json(
        destination / "parameters.json",
        json_ready(
            {
                "request": {
                    "requested_to": requested_to,
                    "tax_base_growth_sensitivities_pct": growth_values,
                    "effective_first_fiscal_year": demography["years"][0],
                    "effective_last_fiscal_year": demography["years"][-1],
                },
                "municipality": municipality,
                "dependencies": resolution,
                "first_fiscal_year": demography["years"][0],
                "last_fiscal_year": demography["years"][-1],
                "requested_to": requested_to,
                "horizon_clipped_to_requested_to": demography["horizon_clipped"],
                "tax_base_year": tax_base_year,
                "tax_base_growth_sensitivities_pct": growth_values,
                "baseline_population": baseline_population,
                "legislation": validation["legislation"],
                "assumptions": assumptions,
                "limitations": sorted(limitations),
                "source_registry": "sources.json",
                "execution_metadata_file": EXECUTION_METADATA_FILE,
            }
        ),
    )
    write_json(destination / "run_identity.json", identity)
    baseline_fields = [
        "year",
        "population_input",
        "population_reference_date",
        "school_input",
        "employees_input",
        "counted_area_ha_lower",
        "counted_area_ha_upper",
        "statutory_share_pct_lower",
        "statutory_share_pct_upper",
        "statutory_share_pct",
        "employment_share_pct_lower",
        "employment_share_pct_upper",
        "main_revenue_czk",
        "main_revenue_czk_lower",
        "main_revenue_czk_upper",
        "employment_revenue_czk",
        "employment_revenue_czk_lower",
        "employment_revenue_czk_upper",
        "total_revenue_czk",
        "total_revenue_czk_lower",
        "total_revenue_czk_upper",
        "cumulative_revenue_czk",
        "cumulative_revenue_czk_lower",
        "cumulative_revenue_czk_upper",
        "status",
        "cumulative_status",
        "tax_base_year",
        "tax_base_real_growth_pct",
    ]
    _write_table(destination / "constant_population_baseline.csv", baseline_fields, baseline_rows)
    annual_fields = [
        "scenario",
        "year",
        "status",
        "cumulative_status",
        "population_input",
        "population_reference_date",
        "school_input",
        "school_basis",
        "employees_input",
        "counted_area_ha_lower",
        "counted_area_ha_upper",
        "raw_area_status",
        "statutory_share_pct",
        "statutory_share_pct_lower",
        "statutory_share_pct_upper",
        "statutory_share_difference_vs_constant_population_pct_points",
        "employment_share_pct_lower",
        "employment_share_pct_upper",
        "main_revenue_czk",
        "main_revenue_czk_lower",
        "main_revenue_czk_upper",
        "employment_revenue_czk",
        "employment_revenue_czk_lower",
        "employment_revenue_czk_upper",
        "total_revenue_czk",
        "total_revenue_czk_lower",
        "total_revenue_czk_upper",
        "constant_population_baseline_total_revenue_czk",
        "constant_population_baseline_total_revenue_czk_lower",
        "constant_population_baseline_total_revenue_czk_upper",
        "annual_difference_vs_constant_population_czk",
        "annual_difference_vs_constant_population_lower_czk",
        "annual_difference_vs_constant_population_upper_czk",
        "cumulative_difference_vs_constant_population_czk",
        "cumulative_difference_vs_constant_population_lower_czk",
        "cumulative_difference_vs_constant_population_upper_czk",
        "cumulative_scenario_revenue_czk",
        "cumulative_scenario_revenue_czk_lower",
        "cumulative_scenario_revenue_czk_upper",
        "tax_base_year",
        "tax_base_real_growth_pct",
        "legislative_assumption",
        "legislative_assumption_status",
        "legislation_effect_status",
    ]
    _write_table(destination / "annual.csv", annual_fields, annual_rows)
    sensitivity_fields = [
        "scenario",
        "year",
        "sensitivity_dimension",
        "effect_type",
        "assumption_value",
        "status",
        "engine_status",
        "note",
        "population_input",
        "school_input",
        "employees_input",
        "core_population_input",
        "core_school_input",
        "core_employees_input",
        "core_legislation_regime_id",
        "core_legislation_assumption_status",
        "core_main_tax_share_rate",
        "core_employment_tax_share_rate",
        "core_main_tax_base_czk",
        "core_employment_tax_base_czk",
        "core_tax_base_factor",
        "core_tax_base_real_growth_pct",
        "legislation_regime_id",
        "legislation_assumption",
        "legislation_assumption_status",
        "legislation_parameters_reference",
        "main_tax_share_rate",
        "employment_tax_share_rate",
        "main_tax_base_czk",
        "employment_tax_base_czk",
        "tax_base_factor",
        "tax_base_real_growth_pct",
        "statutory_share_pct",
        "statutory_share_pct_lower",
        "statutory_share_pct_upper",
        "main_revenue_czk",
        "main_revenue_czk_lower",
        "main_revenue_czk_upper",
        "employment_revenue_czk",
        "employment_revenue_czk_lower",
        "employment_revenue_czk_upper",
        "total_revenue_czk",
        "total_revenue_czk_lower",
        "total_revenue_czk_upper",
        "effect_vs_core_czk",
        "effect_vs_core_lower_czk",
        "effect_vs_core_upper_czk",
        "core_total_revenue_czk",
        "tax_base_year",
    ]
    _write_table(destination / "sensitivity.csv", sensitivity_fields, sensitivity_rows)
    effects_fields = [
        "scenario",
        "effect_type",
        "assumption_value",
        "sensitivity_dimension",
        "years_requested",
        "years_available",
        "years_unavailable",
        "years_bounded",
        "coverage_status",
        "cumulative_status",
        "final_year_status",
        "final_year_effect_czk",
        "final_year_effect_lower_czk",
        "final_year_effect_upper_czk",
        "cumulative_effect_czk",
        "cumulative_effect_lower_czk",
        "cumulative_effect_upper_czk",
        "partial_cumulative_effect_czk",
        "partial_cumulative_effect_lower_czk",
        "partial_cumulative_effect_upper_czk",
        "status",
        "note",
    ]
    validation["effects_summary"] = json_ready(effects_summary)
    _write_table(destination / "effects_summary.csv", effects_fields, effects_summary)
    horizon_fields = [
        "scenario",
        "first_year",
        "last_year",
        "years",
        "baseline_population",
        "final_population_input",
        "final_population_difference",
        "final_statutory_share_pct",
        "final_statutory_share_pct_lower",
        "final_statutory_share_pct_upper",
        "cumulative_revenue_czk",
        "cumulative_revenue_czk_lower",
        "cumulative_revenue_czk_upper",
        "cumulative_constant_population_baseline_revenue_czk",
        "cumulative_constant_population_baseline_revenue_czk_lower",
        "cumulative_constant_population_baseline_revenue_czk_upper",
        "cumulative_demographic_effect_czk",
        "cumulative_demographic_effect_lower_czk",
        "cumulative_demographic_effect_upper_czk",
        "status",
        "final_year_status",
        "legislative_assumption_status",
    ]
    _write_table(destination / "horizon_summary.csv", horizon_fields, horizon_rows)
    comparison_fields = [
        "year",
        "category",
        "legacy_inkaso_czk",
        "statutory_gross_revenue_czk",
        "difference_statutory_minus_legacy_czk",
        "difference_pct",
        "resolution",
    ]
    _write_table(
        destination / "tax_base_comparison.csv",
        comparison_fields,
        (tax_base_comparison or {}).get("rows", []),
    )
    _report(
        destination,
        municipality,
        validation,
        context,
        baseline_rows,
        annual_rows,
        sensitivity_rows,
        horizon_rows,
        parameters_identity,
    )
    write_json(destination / "validation.json", validation)
    write_json(destination / "evidence.json", evidence)
    write_json(destination / EXECUTION_METADATA_FILE, json_ready(execution))
    files = {
        file.name: sha256(file) for file in sorted(destination.iterdir()) if file.is_file()
    }
    checkpoint = {
        "state": status,
        "fingerprint": digest,
        "analytical_fingerprint": digest,
        "artifact_fingerprint": _artifact_fingerprint(files),
        "result_directory": f"results/{digest}",
        "usable_years": demography["years"],
        "analytical_files": {
            name: files[name] for name in sorted(ANALYTICAL_OUTPUT_FILES) if name in files
        },
        "execution_metadata_file": EXECUTION_METADATA_FILE,
        "identity_contract": _identity_contract(),
        "files": files,
    }
    write_json(checkpoint_path, checkpoint)
    if status == "validation_failed":
        raise ValueError(
            "Fiscal scenario validation failed: unresolved tax-base or baseline "
            "RUD validation; see validation.json"
        )
    return checkpoint, False
