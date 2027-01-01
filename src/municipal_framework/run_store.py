"""Store, verify and reuse the result files of an analytical run.

The files that carry the analysis are kept apart from the execution record, so a rerun
with the same inputs, options and code finds the earlier result and reuses it.
"""

from __future__ import annotations

import csv
import hashlib
import json
import logging
import os
import platform
import shutil
import tempfile
import uuid
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from municipal_framework.status_rules import Coverage

LOG = logging.getLogger(__name__)
EXECUTION_METADATA_FILE = "execution.json"
# Files that a file manager adds on its own; they are no part of a result.
SYSTEM_FILES = {".DS_Store", "Thumbs.db", "desktop.ini"}


def file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path, value):
    """Write a JSON file in one step, so an interrupted run leaves no half of it."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    # A unique name keeps two runs with the same output apart.
    descriptor, partial = tempfile.mkstemp(dir=path.parent, suffix=".partial")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.replace(partial, path)
    except BaseException:
        Path(partial).unlink(missing_ok=True)
        raise


def write_csv(path, fields, rows, cell=lambda value: "" if value is None else value):
    with Path(path).open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: cell(row.get(field)) for field in fields})


def _package_version(name):
    try:
        return version(name)
    except PackageNotFoundError:
        return None


def framework_version():
    return _package_version("municipal-development-framework")


def runtime_versions(*names):
    """Versions of Python and of the packages that decide the result."""
    return {
        "python": platform.python_version(),
        **{name: _package_version(name) for name in names},
    }


# Modules that `dependencies.py` loads to check the input runs, besides `domains/`.
CHECKS_OF_INPUT_RUNS = (
    "age_composition.py",
    "cz/demography_labels.py",
    "evidence_policy.py",
    "fiscal_sensitivity.py",
    "fiscal_summary.py",
    "housing_summary.py",
    "regulation_review.py",
    "run_values.py",
    "status_rules.py",
)


def code_hashes(*names):
    """Hashes of the modules that decide the result, with those that write and check any run."""
    root = Path(__file__).resolve().parent
    shared = ["run_store.py", "run_candidates.py", "status_rules.py"]
    if "dependencies.py" in names:
        shared += CHECKS_OF_INPUT_RUNS
        shared += sorted(f"domains/{path.name}" for path in root.glob("domains/*.py"))
    return {name: file_sha256(root / name) for name in (*names, *shared)}


def package_code(*data_files):
    """Hashes of every package module and of the named data files or patterns."""
    root = Path(__file__).resolve().parent
    data = {path for pattern in data_files for path in root.glob(pattern)}
    return {
        path.relative_to(root).as_posix(): file_sha256(path)
        for path in sorted({*root.rglob("*.py"), *data})
    }


def analytical_fingerprint(identity):
    # The deprecated publish-demography recomputes this from run_identity.json.
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode("utf-8")).hexdigest()


def artifact_fingerprint(files):
    payload = json.dumps(files, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def result_names(names):
    """The names without system files.

    Apply it to the recorded names too: runs up to version 2.1.0 recorded every file.
    """
    return set(names) - SYSTEM_FILES


def result_file_names(result_dir):
    """Names of the result files in a directory."""
    return result_names(path.name for path in Path(result_dir).iterdir() if path.is_file())


def inventory(result_dir):
    """Hash of every result file; an absent directory has none."""
    result_dir = Path(result_dir)
    if not result_dir.is_dir():
        return {}
    return {
        name: file_sha256(result_dir / name)
        for name in sorted(result_file_names(result_dir))
    }


def _analytical(files):
    return {name: files[name] for name in files if name != EXECUTION_METADATA_FILE}


def _unchanged(files, result_dir, replaceable):
    """Whether the directory holds exactly the recorded files; differences are logged."""
    actual = inventory(result_dir)
    different = sorted(
        name
        for name in result_names({*files, *actual}) - set(replaceable)
        if files.get(name) != actual.get(name)
    )
    if different:
        LOG.warning(
            "Výpočet se provede znovu a složka %s se nahradí. Změněné, chybějící nebo "
            "přebývající soubory: %s",
            result_dir,
            ", ".join(different),
        )
    return not different


def verified_objects(records, specs):
    """Describe the pinned source objects for ``sources.json``."""
    return {
        name: {
            "sha256": record["sha256"],
            "url": record["url"],
            "provider": specs[name]["provider"],
            "license": specs[name].get("license", ""),
            "reference_period": specs[name]["reference_period"],
            "status": Coverage.AVAILABLE,
        }
        for name, record in sorted(records.items())
    }


def _recorded_state(checkpoint, result_dir):
    """State of a checkpoint, or ``None`` when its records contradict each other."""
    state = checkpoint["state"]
    if "validation_status" not in checkpoint:
        return state
    validation = json.loads((result_dir / "validation.json").read_text(encoding="utf-8"))
    return state if checkpoint["validation_status"] == state == validation["status"] else None


def verify_existing(out, fingerprint, *, states=None, required=(), replaceable=()):
    """Return the checkpoint in ``out`` when it matches and no file was changed.

    A changed, missing or unlisted file, an unreadable record, a state outside ``states``
    and an absent ``required`` file all mean that the run has to be calculated again.
    A ``replaceable`` file does not count, because the caller writes it anew.
    """
    out = Path(out)
    result_dir = out / "results" / fingerprint
    try:
        checkpoint = json.loads((out / "checkpoint.json").read_text(encoding="utf-8"))
        files = checkpoint["files"]
        if (
            checkpoint["fingerprint"] != fingerprint
            or checkpoint["result_directory"] != f"results/{fingerprint}"
            or not files
            or not set(required) <= set(files)
            or checkpoint.get("analytical_files", _analytical(files)) != _analytical(files)
            or not _unchanged(files, result_dir, replaceable)
        ):
            return None
        state = _recorded_state(checkpoint, result_dir)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return None if state is None or (states is not None and state not in states) else checkpoint


def _summary(checkpoint, fingerprint):
    return {
        "state": checkpoint["state"],
        "fingerprint": fingerprint,
        "result_directory": checkpoint["result_directory"],
    }


def reuse(out, fingerprint):
    """Return the summary of a verified earlier run with this fingerprint, or ``None``."""
    checkpoint = verify_existing(out, fingerprint)
    return None if checkpoint is None else _summary(checkpoint, fingerprint)


def start(out):
    """Create a directory for a new result; ``record`` moves it to its place when complete.

    Until then the earlier result stays, and a run started at the same time has its own.
    """
    result_dir = Path(out) / "results" / f".new-{uuid.uuid4().hex}"
    result_dir.mkdir(parents=True)
    return result_dir


def start_in_place(out, fingerprint):
    """Empty the final result directory of a run that also keeps an unfinished result."""
    result_dir = Path(out) / "results" / fingerprint
    if result_dir.exists():
        shutil.rmtree(result_dir)
    result_dir.mkdir(parents=True)
    return result_dir


def _publish(new, result_dir):
    """Move a complete result to its place; where the same result is, only its record."""
    files = inventory(new)
    if _analytical(inventory(result_dir)) == _analytical(files):
        os.replace(new / EXECUTION_METADATA_FILE, result_dir / EXECUTION_METADATA_FILE)
        shutil.rmtree(new)
    else:
        if result_dir.exists():
            shutil.rmtree(result_dir)
        new.rename(result_dir)
    return files


def record(new, fingerprint, *, state, execution, analytical_files, **fields):
    """Complete the result in the directory from ``start`` and write its checkpoint."""
    out = new.parents[1]
    write_json(new / EXECUTION_METADATA_FILE, execution)
    analytical = _analytical(inventory(new))
    if set(analytical) != set(analytical_files):
        raise ValueError(
            "Output inventory mismatch: "
            f"missing={sorted(set(analytical_files) - set(analytical))}; "
            f"unexpected={sorted(set(analytical) - set(analytical_files))}"
        )
    files = _publish(new, out / "results" / fingerprint)
    checkpoint = {
        "state": state,
        "validation_status": state,
        "fingerprint": fingerprint,
        "analytical_fingerprint": fingerprint,
        "artifact_fingerprint": artifact_fingerprint(files),
        "result_directory": f"results/{fingerprint}",
        "analytical_files": analytical,
        "execution_metadata_file": EXECUTION_METADATA_FILE,
        "files": files,
        **fields,
    }
    write_json(out / "checkpoint.json", checkpoint)
    return checkpoint


def reuse_recorded(out, fingerprint, *, states, execution, analytical_files):
    """Return a verified earlier run with the record of this execution, or ``None``.

    The record says where the inputs are now and why an input failed, so it has to be
    current. A record left behind by an interrupted run is replaced, not calculated again.
    """
    out = Path(out)
    checkpoint = verify_existing(
        out,
        fingerprint,
        states=states,
        required=analytical_files,
        replaceable={EXECUTION_METADATA_FILE},
    )
    if checkpoint is None:
        return None
    result_dir = out / checkpoint["result_directory"]
    # Written next to the result, so that nobody finds an unknown file in it.
    record_path = result_dir.with_name(f".execution-{uuid.uuid4().hex}.json")
    write_json(record_path, execution)
    # Only the record is hashed again; the other hashes are those just verified.
    verified = checkpoint["files"]
    analytical = _analytical({name: verified[name] for name in sorted(result_names(verified))})
    files = {**analytical, EXECUTION_METADATA_FILE: file_sha256(record_path)}
    os.replace(record_path, result_dir / EXECUTION_METADATA_FILE)
    checkpoint.update(
        files=files,
        analytical_files=analytical,
        artifact_fingerprint=artifact_fingerprint(files),
    )
    write_json(out / "checkpoint.json", checkpoint)
    return checkpoint


def finish(
    new,
    fingerprint,
    *,
    state,
    contract_version,
    analytical_files,
    invocation,
    source_acquisition,
):
    """Record a finished run and return its summary."""
    execution = {
        "invocation": invocation,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "source_acquisition": source_acquisition,
        "runtime": runtime_versions(),
    }
    checkpoint = record(
        new,
        fingerprint,
        state=state,
        execution=execution,
        analytical_files=analytical_files,
        contract_version=contract_version,
    )
    return _summary(checkpoint, fingerprint)


def verify_checkpoint(run_dir):
    """Checkpoint and verified files of a run that another workflow is about to read."""
    run_dir = Path(run_dir)
    checkpoint_path = run_dir / "checkpoint.json"
    if not checkpoint_path.is_file():
        raise ValueError(f"Run directory lacks checkpoint.json: {run_dir}")
    checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
    if not checkpoint.get("result_directory"):
        raise ValueError(f"Checkpoint lacks result_directory: {run_dir}")
    result_dir = run_dir / checkpoint["result_directory"]
    if not result_dir.is_dir():
        raise ValueError(f"Checkpoint result directory is missing: {result_dir}")
    files = checkpoint.get("files") or {}
    if not isinstance(files, dict) or not files:
        raise ValueError(f"Checkpoint has no verified output inventory: {run_dir}")
    actual_files = result_file_names(result_dir)
    recorded_files = result_names(files)
    if actual_files != recorded_files:
        raise ValueError(
            "Run checkpoint inventory differs from result directory "
            f"(unlisted={sorted(actual_files - recorded_files)}, "
            f"missing={sorted(recorded_files - actual_files)}): {run_dir}"
        )
    for name in sorted(recorded_files):
        path, expected = result_dir / name, files[name]
        if not path.is_file():
            raise ValueError(f"Checkpoint output is missing: {path}")
        if file_sha256(path) != expected:
            raise ValueError(f"Checkpoint output hash differs: {path}")
    if checkpoint.get("artifact_fingerprint"):
        compact = artifact_fingerprint(files)
        spaced = hashlib.sha256(json.dumps(files, sort_keys=True).encode("utf-8")).hexdigest()
        if checkpoint["artifact_fingerprint"] not in {compact, spaced}:
            raise ValueError(
                f"Checkpoint artifact fingerprint differs from file inventory: {run_dir}"
            )
    execution_name = checkpoint.get("execution_metadata_file") or EXECUTION_METADATA_FILE
    if checkpoint.get("execution_metadata_file") and execution_name not in files:
        raise ValueError(f"Checkpoint declares missing execution metadata file: {run_dir}")
    expected_analytical = {
        name: digest for name, digest in files.items() if name != execution_name
    }
    analytical_files = checkpoint.get("analytical_files")
    if analytical_files is not None:
        if not isinstance(analytical_files, dict) or analytical_files != expected_analytical:
            raise ValueError(
                "Checkpoint analytical_files differs from verified files excluding "
                f"execution metadata: {run_dir}"
            )
    else:
        analytical_files = expected_analytical
    if not analytical_files:
        raise ValueError(f"Checkpoint has no analytical output files: {run_dir}")
    analytical_fingerprint = checkpoint.get("analytical_fingerprint")
    if analytical_fingerprint and checkpoint.get("fingerprint") and (
        analytical_fingerprint != checkpoint.get("fingerprint")
    ):
        raise ValueError(
            f"Checkpoint analytical fingerprint conflicts with run fingerprint: {run_dir}"
        )
    return checkpoint, result_dir, files, analytical_files, execution_name
