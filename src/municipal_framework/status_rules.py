# SPDX-License-Identifier: AGPL-3.0-only
"""The statuses of values, data and runs, and whether a value with a status may be used.

Five different things carry a status:

- a *value* says how it was obtained (``Value``, or ``Metric`` in a table),
- its *consumption status* says how readers may use it (``Consumption``),
- the *data* behind the values say how complete they are (``Coverage``),
- a *run* says how it ended (``RunState``),
- a *check* says what it found (``Check``).

Statuses that only one area of analysis needs are in ``domain_statuses``.

A status that is not listed here never makes a value usable.
"""

from enum import StrEnum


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


class Coverage(StrEnum):
    """How complete the data are: a source, a layer, an inventory or the items of a sum."""

    COMPLETE = "complete"
    """The data cover the whole territory or all items. Only then a missing item means zero."""
    PARTIAL = "partial"
    """Some of the data are missing. A sum covers only what is known, so it is a lower bound."""
    AVAILABLE = "available"
    """The data were read, but nothing says whether they are complete. Do not conclude from them
    that something does not exist."""
    UNAVAILABLE = "unavailable"
    """There are no usable data. The values that need them are not known; they are not zero."""


class RunState(StrEnum):
    """How the calculation of a domain or of a composition ended."""

    COMPLETE = "complete"
    """All requested results are available. Use them without any reservation."""
    COMPLETE_WITH_LIMITATIONS = "complete_with_limitations"
    """Results are available, with documented limitations. Use them and state the limitations."""
    COMPLETE_WITH_PROJECTION_LIMITATIONS = "complete_with_projection_limitations"
    """Limitations concern only the projection. Observed results have no reservation."""
    PARTIAL_FAILURE = "partial_failure"
    """Some requested domains are not available. Use the others; only a composition ends so."""
    VALIDATION_FAILED = "validation_failed"
    """A check failed and no value of the run may be used."""


# States in which another step may read the results of a domain.
ACCEPTED_RUN_STATES = frozenset({RunState.COMPLETE, RunState.COMPLETE_WITH_LIMITATIONS})
ACCEPTED_COMPOSITION_STATES = ACCEPTED_RUN_STATES | {RunState.PARTIAL_FAILURE}


class Check(StrEnum):
    """What a check of a run or a comparison of two runs found."""

    PASSED = "passed"
    """The rule holds."""
    FAILED = "failed"
    """The rule does not hold. Do not publish what it protects."""
    CONSISTENT = "consistent"
    """The compared results agree."""
    METHOD_DIFFERENCE = "legitimate_methodological_difference"
    """The results differ because they are defined differently. Use both and explain why."""
    MISMATCH = "mismatch"
    """The results should agree and do not. Do not combine them."""
    SATISFIED = "satisfied"
    """The run has at least what the domains that depend on it need."""
    NOT_SATISFIED = "not_satisfied"
    """The run lacks something that another domain needs, so that domain cannot use it."""
    NOT_APPLICABLE = "not_applicable"
    """No other domain needs anything from the run, so there is nothing to check."""


class _Classified(StrEnum):
    """A status with the consumption status that it implies and the status to display."""

    def __new__(cls, text, consumption, display=None):
        member = str.__new__(cls, text)
        member._value_ = text
        member.consumption = consumption
        member.display = display or text
        return member


class Value(_Classified):
    """How a value was obtained. Findings and rows of tables carry it."""

    VALIDATED = "validated", Consumption.VALIDATED
    """The value passed all checks. Give it to a value that a step has verified."""
    OBSERVED = "observed", Consumption.VALIDATED
    """The value was taken from an official source as published."""
    OBSERVED_ZERO = "observed_zero", Consumption.VALIDATED
    """The source reports zero. Show the zero; the value is not missing."""
    CALCULATED = "calculated", Consumption.VALIDATED
    """The value was calculated from observed values."""
    DERIVED = "derived", Consumption.VALIDATED
    """The value was derived from verified values, such as a share or a difference."""
    SUPPORTED = "supported", Consumption.VALIDATED, "validated"
    """Verified evidence supports the value."""
    VALIDATED_WITH_LIMITATIONS = "validated_with_limitations", Consumption.LIMITED
    """The value passed the checks, but has a documented limitation. Show both."""
    DERIVED_WITH_LIMITATIONS = (
        "derived_with_limitations", Consumption.LIMITED, "validated_with_limitations"
    )
    """The value was derived from values of which at least one has a documented limitation."""
    LIMITED = "limited", Consumption.LIMITED
    """The value has a documented limitation. Domains use it for rows of their tables."""
    PARTIAL = "partial", Consumption.LIMITED
    """The value covers only a part of the scope. Say which part; it is not the total."""
    CONDITIONAL_SCENARIO = "conditional_scenario", Consumption.CONDITIONAL
    """The value is a result of a scenario. Name the scenario next to it."""
    CONDITIONAL_ASSUMPTION = "conditional_assumption", Consumption.CONDITIONAL
    """The value is an input chosen for a scenario, not a result."""
    CONDITIONAL = "conditional", Consumption.CONDITIONAL
    """The value depends on assumptions other than a scenario."""
    CONDITIONAL_USER_DEFINITION = "conditional_user_definition", Consumption.CONDITIONAL
    """The value depends on a definition that the user chose."""
    MODELLED = "modelled", Consumption.CONDITIONAL
    """The value is a result of a model."""
    EXACT = "exact", Consumption.CONDITIONAL
    """The value is a single number, exact under the assumptions of a scenario. Its opposite is
    a value known only by its bounds."""
    BOUNDED = "bounded", Consumption.BOUNDED
    """The value lies between known bounds."""
    BOUNDED_ESTIMATE = "bounded_estimate", Consumption.BOUNDED, "bounded"
    """The value is an estimate between known bounds."""
    BOUNDED_UNCERTAIN_RAW_AREA = "bounded_uncertain_raw_area", Consumption.BOUNDED, "bounded"
    """The value is bounded because the raw cadastral area is uncertain."""
    UNCERTAIN_RAW_AREA = "uncertain_raw_area", Consumption.BOUNDED, "bounded"
    """The raw cadastral area itself is uncertain."""
    CONTEXTUAL = "contextual", Consumption.CONTEXTUAL
    """The value describes the context."""
    CONTEXTUAL_ONLY = "contextual_only", Consumption.CONTEXTUAL, "contextual"
    """The value describes the context and must not enter a calculation."""
    REJECTED = "rejected", Consumption.REJECTED
    """The value failed a check."""
    INVALID = "invalid", Consumption.REJECTED, "rejected"
    """The value has an invalid form or content."""
    FAILED = "failed", Consumption.REJECTED, "rejected"
    """The calculation or the check of the value failed."""
    UNAVAILABLE = "unavailable", Consumption.UNAVAILABLE
    """The value is not known, for any reason that has no status of its own."""
    PARTIAL_UNAVAILABLE = "partial_unavailable", Consumption.UNAVAILABLE
    """A necessary part of the value is not known, so there is no total."""
    SUPPRESSED = "suppressed", Consumption.UNAVAILABLE
    """The source withholds the value, usually to protect individuals."""
    UNSUPPORTED = "unsupported", Consumption.UNAVAILABLE, "unavailable"
    """No evidence supports the value."""
    MISSING = "missing", Consumption.UNAVAILABLE, "unavailable"
    """The source should contain the value, but does not."""


class Metric(_Classified):
    """Statuses that domains give only to rows and single metrics of their tables. A finding
    never carries them."""

    VERIFIED = "verified", Consumption.VALIDATED, "validated"
    """The value passed the checks of its source."""
    INCOMPARABLE_METHOD_BREAK = "incomparable_method_break", Consumption.LIMITED
    """The method changed between the years. Do not calculate the change between them."""
    INCOMPLETE_NOT_FINAL = "incomplete_not_final", Consumption.LIMITED
    """The period has not ended yet and the value will still change."""
    INCOMPLETE_NATIONAL_TAX_COLLECTIONS_YEAR_NOT_FINAL = (
        "incomplete_national_tax_collections_year_not_final", Consumption.UNAVAILABLE, "unavailable"
    )
    """The national tax collections of the year are not final."""
    NATIONAL_TAX_COLLECTIONS_NOT_AVAILABLE_FOR_YEAR = (
        "national_tax_collections_not_available_for_year", Consumption.UNAVAILABLE, "unavailable"
    )
    """The national tax collections of the year are not published."""
    NATIONAL_TAX_COLLECTIONS_UNAVAILABLE = (
        "national_tax_collections_unavailable", Consumption.UNAVAILABLE, "unavailable"
    )
    """The national tax collections are not known."""
    ACT_VERSION_NOT_VALIDATED = "act_version_not_validated", Consumption.UNAVAILABLE, "unavailable"
    """The version of the tax act was not verified."""
    TAX_YEAR_REGIME_NOT_CONFIGURED = (
        "tax_year_regime_not_configured", Consumption.UNAVAILABLE, "unavailable"
    )
    """The tax rules of the year are not covered."""


def _key(status):
    return str(status if status is not None else "").strip().casefold()


def known_value(status):
    """Return the listed status of a value that the text states, if any."""
    key = _key(status)
    return Value(key) if key in Value else None


def is_usable(consumption):
    """Tell whether a consumption status allows a value to be shown."""
    return consumption in USABLE_CONSUMPTION


def has_only_bounds(status):
    """Tell whether a value with this status is known only by its bounds."""
    known = known_value(status)
    return known is not None and known.consumption == Consumption.BOUNDED


def forbids_use(consumption):
    """Tell whether a recorded consumption status hides a value not classified so far."""
    return bool(consumption) and not is_usable(consumption)


def finding_usable(finding):
    return finding.get("usable") is True and is_usable(finding.get("consumption_status"))


def _metric_status(key):
    """Find a metric status. Of several reasons joined by a semicolon, one that forbids
    use decides."""
    parts = key.split("; ")
    if not all(part in Metric for part in parts):
        return None
    parts = [Metric(part) for part in parts]
    return next((part for part in parts if not is_usable(part.consumption)), parts[0])


def classify_metric(status, *, default_consumption=Consumption.VALIDATED):
    """Return the consumption status, the status to display and a problem, if any."""
    key = _key(status)
    if not key:
        return default_consumption, None, None
    known = known_value(key) or _metric_status(key)
    if known is not None:
        return known.consumption, known.display, None
    return Consumption.UNAVAILABLE, Value.UNAVAILABLE, f"unrecognized_metric_status:{status}"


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
    return "metric_status_not_usable" + ("" if key in Value else f":{key}")


def row_usable(status):
    """Tell whether a table row may be used. A row without a status has no reservation."""
    return is_usable(classify_metric(status)[0])


def status_policy(status):
    """Return whether a required status allows use, its consumption status and a reason."""
    known = known_value(status)
    if known is None:
        return False, Consumption.UNAVAILABLE, f"unrecognized_status:{status}"
    if not is_usable(known.consumption):
        return False, known.consumption, f"status_not_usable:{known.display}"
    return True, known.consumption, None


def settle(status, consumption=None, usable=None):
    """Return the consumption status and usability of a value from what is known about it."""
    if status == RunState.VALIDATION_FAILED:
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
        if row["status"] != RunState.VALIDATION_FAILED
        and (error := classify_metric(row["status"])[2])
    ]
