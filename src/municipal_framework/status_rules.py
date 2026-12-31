# SPDX-License-Identifier: AGPL-3.0-only
"""The statuses of values and runs, and whether a value with a status may be used.

Three different things carry a status:

- a *value* says how it was obtained (``VALUE_STATUSES``),
- its *consumption status* says how readers may use it (``CONSUMPTION_STATUSES``),
- a *run* says how it ended (``RUN_STATES``).

A status that is not listed here never makes a value usable.
"""

from typing import NamedTuple


class ValueStatus(NamedTuple):
    consumption: str
    display: str
    meaning: str


CONSUMPTION_STATUSES = {
    "validated": "The value may be used as a fact.",
    "limited": "The value may be used together with its documented limitation.",
    "conditional": "The value holds only under the stated assumptions.",
    "bounded": "Only the stated bounds are known, not the exact value.",
    "contextual": "The value describes the context and does not support a conclusion.",
    "unavailable": "The value is not known and must not be shown.",
    "rejected": "The value failed a check and must not be shown.",
}
USABLE_CONSUMPTION = frozenset(CONSUMPTION_STATUSES) - {"unavailable", "rejected"}

_LIMITED = "validated_with_limitations"
VALUE_STATUSES = {
    "validated": ValueStatus("validated", "validated", "Passed all checks."),
    "observed": ValueStatus("validated", "observed", "Taken from an official source."),
    "observed_zero": ValueStatus(
        "validated", "observed_zero", "The source reports zero; the value is not missing."
    ),
    "calculated": ValueStatus("validated", "calculated", "Calculated from observed values."),
    "derived": ValueStatus("validated", "derived", "Derived from verified values."),
    "supported": ValueStatus("validated", "validated", "Supported by verified evidence."),
    "validated_with_limitations": ValueStatus(
        "limited", _LIMITED, "Passed the checks, with a documented limitation."
    ),
    "derived_with_limitations": ValueStatus(
        "limited", _LIMITED, "Derived from values with a documented limitation."
    ),
    "limited": ValueStatus("limited", "limited", "Has a documented limitation."),
    "partial": ValueStatus("limited", "partial", "Covers only a part of the scope."),
    "conditional_scenario": ValueStatus(
        "conditional", "conditional_scenario", "Result of a scenario."
    ),
    "conditional_assumption": ValueStatus(
        "conditional", "conditional_assumption", "Input chosen for a scenario."
    ),
    "conditional": ValueStatus("conditional", "conditional", "Depends on assumptions."),
    "conditional_user_definition": ValueStatus(
        "conditional", "conditional_user_definition", "Depends on a definition the user chose."
    ),
    "modelled": ValueStatus("conditional", "modelled", "Result of a model."),
    "exact": ValueStatus("conditional", "exact", "Exact result under a scenario's assumptions."),
    "bounded": ValueStatus("bounded", "bounded", "Lies between known bounds."),
    "bounded_estimate": ValueStatus("bounded", "bounded", "Estimate between known bounds."),
    "bounded_uncertain_raw_area": ValueStatus(
        "bounded", "bounded", "Bounded because the raw cadastral area is uncertain."
    ),
    "uncertain_raw_area": ValueStatus(
        "bounded", "bounded", "Uncertain because of the raw cadastral area."
    ),
    "contextual": ValueStatus("contextual", "contextual", "Describes the context."),
    "contextual_only": ValueStatus("contextual", "contextual", "Describes the context only."),
    "rejected": ValueStatus("rejected", "rejected", "Failed a check."),
    "invalid": ValueStatus("rejected", "rejected", "Has an invalid form or content."),
    "failed": ValueStatus("rejected", "rejected", "The calculation or check failed."),
    "unavailable": ValueStatus("unavailable", "unavailable", "Is not known."),
    "partial_unavailable": ValueStatus(
        "unavailable", "partial_unavailable", "A necessary part is not known."
    ),
    "suppressed": ValueStatus("unavailable", "suppressed", "Withheld by the source."),
    "unsupported": ValueStatus("unavailable", "unavailable", "Has no supporting evidence."),
    "missing": ValueStatus("unavailable", "unavailable", "Is missing in the source."),
}
# Statuses that domains give to rows and single metrics of their tables. A finding never
# carries them.
METRIC_STATUSES = {
    "verified": ValueStatus("validated", "validated", "Passed the checks of its source."),
    "incomparable_method_break": ValueStatus(
        "limited", "incomparable_method_break", "The method changed between the years."
    ),
    "incomplete_not_final": ValueStatus(
        "limited", "incomplete_not_final", "The period has not ended yet."
    ),
    "incomplete_national_tax_collections_year_not_final": ValueStatus(
        "unavailable", "unavailable", "National tax collections of the year are not final."
    ),
    "national_tax_collections_not_available_for_year": ValueStatus(
        "unavailable", "unavailable", "National tax collections of the year are not published."
    ),
    "national_tax_collections_unavailable": ValueStatus(
        "unavailable", "unavailable", "National tax collections are not known."
    ),
    "act_version_not_validated": ValueStatus(
        "unavailable", "unavailable", "The version of the tax act was not verified."
    ),
    "tax_year_regime_not_configured": ValueStatus(
        "unavailable", "unavailable", "The tax rules of the year are not covered."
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
    return known is not None and known.consumption == "bounded"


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


def classify_metric(status, *, default_consumption="validated"):
    """Return the consumption status, the status to display and a problem, if any."""
    key = _key(status)
    if not key:
        return default_consumption, None, None
    known = VALUE_STATUSES.get(key) or _metric_status(key)
    if known is not None:
        return known.consumption, known.display, None
    return "unavailable", "unavailable", f"unrecognized_metric_status:{status}"


def classify_and_report(record, domain, evidence_id, status, *, default_consumption="validated"):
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
        return False, "unavailable", f"unrecognized_status:{status}"
    if not is_usable(known.consumption):
        return False, known.consumption, f"status_not_usable:{known.display}"
    return True, known.consumption, None


def settle(status, consumption=None, usable=None):
    """Return the consumption status and usability of a value from what is known about it."""
    if status == "validation_failed":
        return "rejected", False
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
        if row["status"] != "validation_failed"
        and (error := classify_metric(row["status"])[2])
    ]
