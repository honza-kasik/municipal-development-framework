"""Store, verify and reuse the result files of an analytical run.

The files that carry the analysis are kept apart from the execution record, so a rerun
with the same inputs, options and code finds the earlier result and reuses it.
"""

from __future__ import annotations

import csv
import hashlib
import json
import platform
import shutil
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from municipal_framework import dependencies

EXECUTION_METADATA_FILE = "execution.json"


def file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path, value):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def write_csv(path, fields, rows, cell=lambda value: "" if value is None else value):
    with Path(path).open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: cell(row.get(field)) for field in fields})


def framework_version():
    try:
        return version("municipal-development-framework")
    except PackageNotFoundError:  # pragma: no cover
        return None


def code_hashes(*names):
    """Hashes of the package modules that decide the result, including this one."""
    root = Path(__file__).resolve().parent
    return {name: file_sha256(root / name) for name in (*names, "run_store.py")}


def analytical_fingerprint(identity):
    payload = json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def verified_objects(records, specs):
    """Describe the pinned source objects for ``sources.json``."""
    return {
        name: {
            "sha256": record["sha256"],
            "url": record["url"],
            "provider": specs[name]["provider"],
            "license": specs[name].get("license", ""),
            "reference_period": specs[name]["reference_period"],
            "status": "available",
        }
        for name, record in sorted(records.items())
    }


def verify_existing(out, fingerprint):
    """Return the checkpoint in ``out`` when it matches and no file was changed."""
    checkpoint_path = out / "checkpoint.json"
    if not checkpoint_path.is_file():
        return None
    try:
        checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        if checkpoint.get("analytical_fingerprint") != fingerprint:
            return None
        result_dir = out / checkpoint["result_directory"]
        files = checkpoint["files"]
        actual = {path.name for path in result_dir.iterdir() if path.is_file()}
        if actual != set(files):
            return None
        for name, digest in files.items():
            if file_sha256(result_dir / name) != digest:
                return None
        return checkpoint
    except (OSError, ValueError, KeyError):
        return None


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


def start(out, fingerprint):
    """Create an empty result directory, replacing one that did not pass verification."""
    result_dir = out / "results" / fingerprint
    if result_dir.exists():
        shutil.rmtree(result_dir)
    result_dir.mkdir(parents=True)
    return result_dir


def finish(
    out, fingerprint, *, state, contract_version, analytical_files, invocation, source_acquisition
):
    """Write the execution record and the checkpoint over the finished analytical files."""
    result_dir = out / "results" / fingerprint
    analytical = {name: file_sha256(result_dir / name) for name in analytical_files}
    write_json(
        result_dir / EXECUTION_METADATA_FILE,
        {
            "invocation": invocation,
            "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "source_acquisition": source_acquisition,
            "runtime": {"python": platform.python_version()},
        },
    )
    files = {
        **analytical,
        EXECUTION_METADATA_FILE: file_sha256(result_dir / EXECUTION_METADATA_FILE),
    }
    checkpoint = {
        "state": state,
        "validation_status": state,
        "contract_version": contract_version,
        "fingerprint": fingerprint,
        "analytical_fingerprint": fingerprint,
        "artifact_fingerprint": dependencies.artifact_fingerprint(files),
        "result_directory": f"results/{fingerprint}",
        "analytical_files": analytical,
        "execution_metadata_file": EXECUTION_METADATA_FILE,
        "files": files,
    }
    write_json(out / "checkpoint.json", checkpoint)
    return _summary(checkpoint, fingerprint)
