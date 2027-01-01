# SPDX-License-Identifier: AGPL-3.0-only
"""The statuses of values and runs, and whether a value with a status may be used.

Three different things carry a status:

- a *value* says how it was obtained (``VALUE_STATUSES``),
- its *consumption status* says how readers may use it (``Consumption``),
- a *run* says how it ended (``RUN_STATES``).

A status that is not listed here never makes a value usable.
"""

from enum import StrEnum
from typing import NamedTuple


class Consumption(StrEnum):
    """How readers may use a value. Decide with :func:`is_usable` whether to show it."""

    VALIDATED = "validated"
    """The value may be used as a fact, without any reservation."""
    LIMITED = "limited"
    """The value may be used only together with its documented limitation, such as
    incomplete coverage."""
    CONDITIONAL = "conditional"
    """The value holds only under stated assumptions. Use it for scenarios and models, and name
    the assumptions next to the value."""
    BOUNDED = "bounded"
    """Only the bounds are known. Show the range, never a single number."""
    CONTEXTUAL = "contextual"
    """The value describes the context and does not support a conclusion."""
    UNAVAILABLE = "unavailable"
    """The value is not known and must not be shown. Say that it is missing; it is not zero."""
    REJECTED = "rejected"
    """The value exists, but failed a check and must not be shown."""


USABLE_CONSUMPTION = frozenset(Consumption) - {Consumption.UNAVAILABLE, Consumption.REJECTED}

# What a usable result of a scenario can have; it is never a plain fact.
SCENARIO_CONSUMPTION = frozenset(
    {Consumption.CONDITIONAL, Consumption.LIMITED, Consumption.BOUNDED}
)


class ValueStatus(NamedTuple):
    consumption: str
    display: str
    meaning: str


_LIMITED = "validated_with_limitations"
VALUE_STATUSES = {
    "validated": ValueStatus(Consumption.VALIDATED, "validated", "Passed all checks."),
    "observed": ValueStatus(Consumption.VALIDATED, "observed", "Taken from an official source."),
    "observed_zero": ValueStatus(
        Consumption.VALIDATED, "observed_zero", "The source reports zero; the value is not missing."
    ),
    "calculated": ValueStatus(
        Consumption.VALIDATED, "calculated", "Calculated from observed values."
    ),
    "derived": ValueStatus(Consumption.VALIDATED, "derived", "Derived from verified values."),
    "supported": ValueStatus(Consumption.VALIDATED, "validated", "Supported by verified evidence."),
    "validated_with_limitations": ValueStatus(
        Consumption.LIMITED, _LIMITED, "Passed the checks, with a documented limitation."
    ),
    "derived_with_limitations": ValueStatus(
        Consumption.LIMITED, _LIMITED, "Derived from values with a documented limitation."
    ),
    "limited": ValueStatus(Consumption.LIMITED, "limited", "Has a documented limitation."),
    "partial": ValueStatus(Consumption.LIMITED, "partial", "Covers only a part of the scope."),
    "conditional_scenario": ValueStatus(
        Consumption.CONDITIONAL, "conditional_scenario", "Result of a scenario."
    ),
    "conditional_assumption": ValueStatus(
        Consumption.CONDITIONAL, "conditional_assumption", "Input chosen for a scenario."
    ),
    "conditional": ValueStatus(Consumption.CONDITIONAL, "conditional", "Depends on assumptions."),
    "conditional_user_definition": ValueStatus(
        Consumption.CONDITIONAL,
        "conditional_user_definition",
        "Depends on a definition the user chose.",
    ),
    "modelled": ValueStatus(Consumption.CONDITIONAL, "modelled", "Result of a model."),
    "exact": ValueStatus(
        Consumption.CONDITIONAL, "exact", "Exact result under a scenario's assumptions."
    ),
    "bounded": ValueStatus(Consumption.BOUNDED, "bounded", "Lies between known bounds."),
    "bounded_estimate": ValueStatus(
        Consumption.BOUNDED, "bounded", "Estimate between known bounds."
    ),
    "bounded_uncertain_raw_area": ValueStatus(
        Consumption.BOUNDED, "bounded", "Bounded because the raw cadastral area is uncertain."
    ),
    "uncertain_raw_area": ValueStatus(
        Consumption.BOUNDED, "bounded", "Uncertain because of the raw cadastral area."
    ),
    "contextual": ValueStatus(Consumption.CONTEXTUAL, "contextual", "Describes the context."),
    "contextual_only": ValueStatus(
        Consumption.CONTEXTUAL, "contextual", "Describes the context only."
    ),
    "rejected": ValueStatus(Consumption.REJECTED, "rejected", "Failed a check."),
    "invalid": ValueStatus(Consumption.REJECTED, "rejected", "Has an invalid form or content."),
    "failed": ValueStatus(Consumption.REJECTED, "rejected", "The calculation or check failed."),
    "unavailable": ValueStatus(Consumption.UNAVAILABLE, "unavailable", "Is not known."),
    "partial_unavailable": ValueStatus(
        Consumption.UNAVAILABLE, "partial_unavailable", "A necessary part is not known."
    ),
    "suppressed": ValueStatus(Consumption.UNAVAILABLE, "suppressed", "Withheld by the source."),
    "unsupported": ValueStatus(
        Consumption.UNAVAILABLE, "unavailable", "Has no supporting evidence."
    ),
    "missing": ValueStatus(Consumption.UNAVAILABLE, "unavailable", "Is missing in the source."),
}
# Statuses that domains give to rows and single metrics of their tables. A finding never
# carries them.
METRIC_STATUSES = {
    "verified": ValueStatus(Consumption.VALIDATED, "validated", "Passed the checks of its source."),
    "incomparable_method_break": ValueStatus(
        Consumption.LIMITED, "incomparable_method_break", "The method changed between the years."
    ),
    "incomplete_not_final": ValueStatus(
        Consumption.LIMITED, "incomplete_not_final", "The period has not ended yet."
    ),
    "incomplete_national_tax_collections_year_not_final": ValueStatus(
        Consumption.UNAVAILABLE,
        "unavailable",
        "National tax collections of the year are not final.",
    ),
    "national_tax_collections_not_available_for_year": ValueStatus(
        Consumption.UNAVAILABLE,
        "unavailable",
        "National tax collections of the year are not published.",
    ),
    "national_tax_collections_unavailable": ValueStatus(
        Consumption.UNAVAILABLE, "unavailable", "National tax collections are not known."
    ),
    "act_version_not_validated": ValueStatus(
        Consumption.UNAVAILABLE, "unavailable", "The version of the tax act was not verified."
    ),
    "tax_year_regime_not_configured": ValueStatus(
        Consumption.UNAVAILABLE, "unavailable", "The tax rules of the year are not covered."
    ),
}

RUN_STATES = {
    "complete": "All requested results are available.",
    "complete_with_limitations": "Results are available, with documented limitations.",
    "complete_with_projection_limitations": "Limitations concern only the projection.",
    "partial_failure": "Some requested domains are not available.",
    "validation_failed": "A check failed and no value may be used.",
}
ACCEPTED_COMPOSITION_STATES = frozenset(
    {"complete", "complete_with_limitations", "partial_failure"}
)


def _key(status):
    return str(status if status is not None else "").strip().casefold()


def is_usable(consumption):
    """Tell whether a consumption status allows a value to be shown."""
    return consumption in USABLE_CONSUMPTION


def has_only_bounds(status):
    """Tell whether a value with this status is known only by its bounds."""
    known = VALUE_STATUSES.get(_key(status))
    return known is not None and known.consumption == Consumption.BOUNDED


def forbids_use(consumption):
    """Tell whether a recorded consumption status hides a value not classified so far."""
    return bool(consumption) and not is_usable(consumption)


def finding_usable(finding):
    return finding.get("usable") is True and is_usable(finding.get("consumption_status"))


def _metric_status(key):
    """Find a metric status. Of several reasons joined by a semicolon, one that forbids
    use decides."""
    parts = [METRIC_STATUSES.get(part) for part in key.split("; ")]
    if None in parts:
        return None
    return next((part for part in parts if not is_usable(part.consumption)), parts[0])


def classify_metric(status, *, default_consumption=Consumption.VALIDATED):
    """Return the consumption status, the status to display and a problem, if any."""
    key = _key(status)
    if not key:
        return default_consumption, None, None
    known = VALUE_STATUSES.get(key) or _metric_status(key)
    if known is not None:
        return known.consumption, known.display, None
    return Consumption.UNAVAILABLE, "unavailable", f"unrecognized_metric_status:{status}"


def classify_and_report(
    record, domain, evidence_id, status, *, default_consumption=Consumption.VALIDATED
):
    """Classify a metric status and add an unknown one to the validation record."""
    result = classify_metric(status, default_consumption=default_consumption)
    if result[2]:
        entry = {"evidence_id": evidence_id, "domain": domain, "error": result[2]}
        if entry not in record:
            record.append(entry)
    return result


def refusal_reason(status, problem):
    """Say why a metric is not usable, with the domain's own reason when it gives one."""
    if problem:
        return problem
    key = _key(status)
    return "metric_status_not_usable" + ("" if key in VALUE_STATUSES else f":{key}")


def row_usable(status):
    """Tell whether a table row may be used. A row without a status has no reservation."""
    return is_usable(classify_metric(status)[0])


def status_policy(status):
    """Return whether a required status allows use, its consumption status and a reason."""
    known = VALUE_STATUSES.get(_key(status))
    if known is None:
        return False, Consumption.UNAVAILABLE, f"unrecognized_status:{status}"
    if not is_usable(known.consumption):
        return False, known.consumption, f"status_not_usable:{known.display}"
    return True, known.consumption, None


def settle(status, consumption=None, usable=None):
    """Return the consumption status and usability of a value from what is known about it."""
    if status == "validation_failed":
        return Consumption.REJECTED, False
    classified = classify_metric(status)[0]
    if not is_usable(classified):
        return classified, False
    if consumption is None:
        consumption = classified
    return consumption, usable is not False and is_usable(consumption)


def unrecognized(rows):
    """List the rows whose status is not known, for the validation record."""
    return [
        {"indicator_id": row["indicator_id"], "domain": row["domain"], "error": error}
        for row in rows
        if row["status"] != "validation_failed" and (error := classify_metric(row["status"])[2])
    ]
