"""Read numbers from run files and describe where a run belongs."""

import re
from math import isclose
from pathlib import Path


def as_int(value):
    if value in (None, ""):
        return None
    try:
        return int(float(str(value)))
    except (TypeError, ValueError):
        return None


def as_float(value):
    if value in (None, ""):
        return None
    try:
        number = float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def is_close(left, right):
    """Whether two calculated values are the same except for rounding."""
    return isclose(left, right, rel_tol=1e-9, abs_tol=1e-6)


def is_true(value):
    return str(value).strip().casefold() in {"true", "1", "yes", "y"}


def years_between(first, through):
    if first is None or through is None or first > through:
        return []
    return list(range(int(first), int(through) + 1))


def display_path(path):
    if path is None:
        return None
    resolved = Path(path).resolve()
    try:
        return resolved.relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return resolved.as_posix()


def run_directory(runs_root, kind, suffix):
    base = Path(runs_root) / kind
    if not (base / "checkpoint.json").exists():
        return base
    safe_suffix = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(suffix)).strip("-") or "default"
    return Path(runs_root) / f"{kind}-composition-{safe_suffix}"


def stable_slug(value):
    """The value as a part of an identifier."""
    text = str(value).replace("+", "_plus_").replace("-", "_minus_")
    return re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_") or "value"


def json_ready(value):
    """The value as JSON can store it; a number that is not finite becomes null."""
    if isinstance(value, dict):
        return {str(key): json_ready(item) for key, item in value.items()}
    if isinstance(value, (set, frozenset)):
        return [json_ready(item) for item in sorted(value)]
    if isinstance(value, (list, tuple)):
        return [json_ready(item) for item in value]
    if isinstance(value, Path):
        return value.as_posix()
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return None
        return value
    return value
