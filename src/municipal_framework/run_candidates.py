"""Read and check the files of one finished run, whatever its domain."""

import csv
import json
import unicodedata
from pathlib import Path

EXECUTION_METADATA_FILE = "execution.json"


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def read_csv(path):
    with Path(path).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def read_csv_optional(path):
    path = Path(path)
    return read_csv(path) if path.is_file() else []


def header_line(path):
    """The first line of a table; empty when the file is missing or is not text.

    It serves to recognise a run before its files are verified.
    """
    try:
        with Path(path).open("rb") as lines:
            return lines.readline().decode("utf-8", errors="replace")
    except OSError:
        return ""


def normalized(text):
    return "".join(
        char
        for char in unicodedata.normalize("NFKD", str(text or "").casefold())
        if not unicodedata.combining(char)
    ).strip()


def same_municipality(left, right):
    if not isinstance(left, dict) or not isinstance(right, dict):
        return False
    if not left.get("code") or not right.get("code"):
        return False
    if str(left.get("code")) != str(right.get("code")):
        return False
    for field in ("name", "district"):
        if (
            left.get(field)
            and right.get(field)
            and normalized(left[field]) != normalized(right[field])
        ):
            return False
    return True


def municipality_from_identity(identity):
    if not isinstance(identity, dict):
        return None
    for container in (identity.get("parameters"), identity.get("request"), identity):
        if isinstance(container, dict):
            municipality = container.get("municipality")
            if isinstance(municipality, dict) and municipality.get("code"):
                return municipality
    return None


def municipality_identity(kind, result_dir):
    candidates = []
    for name in ("parameters.json", "scenario_parameters.json", "validation.json", "evidence.json"):
        path = result_dir / name
        if path.is_file():
            try:
                payload = read_json(path)
            except (OSError, ValueError, json.JSONDecodeError):
                continue
            if isinstance(payload, dict) and isinstance(payload.get("municipality"), dict):
                candidates.append((name, payload["municipality"]))
    identity_path = result_dir / "run_identity.json"
    if identity_path.is_file():
        try:
            identity = read_json(identity_path)
        except (OSError, ValueError, json.JSONDecodeError):
            identity = None
        municipality = municipality_from_identity(identity)
        if municipality:
            candidates.append(("run_identity.json", municipality))
    if not candidates:
        raise ValueError(f"{kind} run lacks municipality identity")
    primary_name, primary = candidates[0]
    if not primary.get("code"):
        raise ValueError(f"{kind} run {primary_name} lacks municipality code")
    for name, other in candidates[1:]:
        if not other.get("code"):
            raise ValueError(f"{kind} run {name} lacks municipality code")
        if not same_municipality(primary, other):
            raise ValueError(
                f"{kind} run municipality in {name} differs from {primary_name}"
            )
    return primary


def _check_files(kind, output_files, files):
    required = set(output_files)
    missing = required - set(files)
    if missing:
        raise ValueError(f"{kind} run lacks required analytical outputs {sorted(missing)}")
    extras = set(files) - required - {EXECUTION_METADATA_FILE}
    if extras:
        raise ValueError(f"{kind} run has unsupported output files {sorted(extras)}")


def _check_state(kind, state, contract, validation, evidence):
    if state not in contract["accepted_states"]:
        raise ValueError(f"{kind} run state {state!r} is not reusable")
    if validation.get("status") != state:
        raise ValueError(
            f"{kind} checkpoint state {state!r} conflicts with validation status "
            f"{validation.get('status')!r}"
        )
    if evidence.get("status") not in (None, state):
        raise ValueError(
            f"{kind} evidence status {evidence.get('status')!r} conflicts with checkpoint state"
        )


def _check_municipality(kind, name, payload, municipality):
    other = payload.get("municipality") if isinstance(payload, dict) else None
    if not isinstance(other, dict) or not same_municipality(other, municipality):
        raise ValueError(f"{kind} run {name} municipality identity mismatch")


def checked_run(kind, output_files, contract, run_dir, checkpoint, result_dir, files):
    """The run with its records, when its files, state and municipality agree."""
    _check_files(kind, output_files, files)
    state = checkpoint.get("state")
    validation = read_json(result_dir / "validation.json")
    evidence = read_json(result_dir / "evidence.json")
    _check_state(kind, state, contract, validation, evidence)
    parameters = read_json(result_dir / "parameters.json")
    municipality = municipality_identity(kind, result_dir)
    _check_municipality(kind, "parameters.json", parameters, municipality)
    _check_municipality(kind, "validation.json", validation, municipality)
    _check_municipality(kind, "evidence.json", evidence, municipality)
    return {
        "kind": kind,
        "path": Path(run_dir),
        "result_dir": result_dir,
        "checkpoint": checkpoint,
        "validation": validation,
        "evidence": evidence,
        "parameters": parameters,
        "identity": read_json(result_dir / "run_identity.json"),
        "sources": read_json(result_dir / "sources.json"),
        "municipality": municipality,
        "fingerprint": checkpoint.get("analytical_fingerprint") or checkpoint.get("fingerprint"),
        "state": state,
        "validation_status": validation.get("status"),
        "contract_version": contract["analytical_contract_version"],
    }


def validate_standalone(kind, output_files, contract, run_dir, checkpoint, result_dir, files):
    """Checks for runs that also record their own identity and contract version."""
    candidate = checked_run(kind, output_files, contract, run_dir, checkpoint, result_dir, files)
    identity = candidate["identity"]
    _check_municipality(kind, "run_identity.json", identity, candidate["municipality"])
    if identity.get("analytical_fingerprint") != candidate["fingerprint"]:
        raise ValueError(f"{kind} run identity differs from checkpoint: {run_dir}")
    supported = contract["analytical_contract_version"]
    for name, payload in (("checkpoint.json", checkpoint), ("run_identity.json", identity)):
        if payload.get("contract_version") != supported:
            raise ValueError(
                f"{kind} run {name} contract version {payload.get('contract_version')!r} "
                f"is not supported (expected {supported})"
            )
    validation = candidate["validation"]
    candidate.update(
        dependencies_recorded={},
        reference_dates=validation.get("reference_dates") or {},
        unavailable_sources=validation.get("unavailable_sources") or [],
    )
    return candidate


def _fingerprints(items):
    return {
        name: item["fingerprint"]
        for name, item in items.items()
        if isinstance(item, dict) and item.get("fingerprint")
    }


def fallback_dependencies(result_dir):
    """Fingerprints of the input runs from the identity, else from the source record."""
    identity_path, sources_path = result_dir / "run_identity.json", result_dir / "sources.json"
    recorded = {}
    if identity_path.is_file():
        identity = read_json(identity_path)
        recorded = _fingerprints(identity.get("dependencies") or identity.get("dependency") or {})
    if not recorded and sources_path.is_file():
        items = read_json(sources_path).get("dependency_fingerprints") or {}
        texts = {name: item for name, item in items.items() if isinstance(item, str)}
        recorded = {**_fingerprints(items), **texts}
    return recorded


def result_checksums(candidate):
    """Checksums of the result files without the record of the last execution."""
    files = candidate.get("analytical_files")
    if not isinstance(files, dict):
        return {}
    execution_name = candidate.get("execution_metadata_file") or EXECUTION_METADATA_FILE
    return {
        str(name): str(digest)
        for name, digest in files.items()
        if str(name) != str(execution_name)
    }


def same_inventory(recorded_files, selected_candidate):
    """Whether the files recorded for an input run are those of the selected run."""
    if not isinstance(recorded_files, dict) or not recorded_files:
        return True
    execution_names = {EXECUTION_METADATA_FILE}
    selected_execution = selected_candidate.get("execution_metadata_file")
    if selected_execution:
        execution_names.add(str(selected_execution))
    recorded_filtered = {
        str(name): str(digest)
        for name, digest in recorded_files.items()
        if str(name) not in execution_names
    }
    if not recorded_filtered:
        return True
    return recorded_filtered == result_checksums(selected_candidate)
