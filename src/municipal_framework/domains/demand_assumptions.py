"""The assumptions of housing demand that a caller asks for, compared with those of a run."""

import copy
from math import isfinite


def normalize_population_targets(population_targets):
    if population_targets is None:
        return None
    if not isinstance(population_targets, (list, tuple)):
        raise ValueError("population_targets must be a list")
    normalized = []
    for index, entry in enumerate(population_targets):
        target, label = entry, f"target_{index + 1}"
        if isinstance(entry, dict):
            target = entry.get("population", entry.get("target"))
            label = entry.get("label", label)
        number = isinstance(target, (int, float)) and not isinstance(target, bool)
        if not number or not isfinite(float(target)) or float(target) <= 0:
            raise ValueError(f"Population target {label!r} must be positive")
        normalized.append({"label": str(label), "population": float(target)})
    return normalized


def requested_assumptions(options):
    """The requested assumptions and, apart from them, the population targets."""
    expected = copy.deepcopy(options.get("assumptions") or {})
    own_targets = expected.pop("population_targets", [])
    targets = options.get("normalized_population_targets")
    if targets is None:
        targets = normalize_population_targets(own_targets)
    return expected, copy.deepcopy(targets)


def _contains(actual, expected):
    """Whether every expected value is in the actual ones; others may be there too."""
    if not isinstance(expected, dict):
        return expected == actual
    return isinstance(actual, dict) and all(
        key in actual and _contains(actual[key], value) for key, value in expected.items()
    )


def assumptions_match(parameters, options):
    expected, targets = requested_assumptions(options)
    normalized = parameters.get("normalized_assumptions")
    actual_targets = parameters.get("population_targets")
    if actual_targets is None:
        actual_targets = (normalized or {}).get("population_targets", [])
    try:
        if normalize_population_targets(actual_targets or []) != targets:
            return False
    except ValueError:
        return False
    return not expected or _contains(normalized, expected)
