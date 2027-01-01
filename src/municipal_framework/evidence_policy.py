"""Let a value through only when its status and its evidence allow it."""

from municipal_framework import status_rules
from municipal_framework.run_values import as_float, as_int
from municipal_framework.status_rules import Consumption, RunState, Value

# The result of an input run describes a year after the last year of the composition.
BEYOND_HORIZON = "excluded_upstream_beyond_effective_horizon"

# From the strictest; a value without a reservation is not listed.
STRICTNESS = (
    Consumption.BOUNDED, Consumption.CONDITIONAL, Consumption.LIMITED, Consumption.CONTEXTUAL,
)


def build_policy(findings, *, terminal=False):
    by_key = {}
    by_id = {}
    by_metric = {}
    by_field_row = {}
    unclassified = []
    for finding in findings:
        domain = finding.get("domain")
        original_id = finding.get("original_id")
        if original_id is not None:
            by_key[(domain, original_id)] = finding
        by_id[finding.get("id")] = finding
        dataset = finding.get("dataset")
        field = finding.get("field")
        row_key = finding.get("row_key")
        if field is not None and row_key is not None:
            if dataset is not None:
                by_metric[(domain, str(dataset), str(field), str(row_key))] = finding
            by_field_row.setdefault((domain, str(field), str(row_key)), finding)
        error = finding.get("classification_error")
        if error:
            unclassified.append(
                {
                    "evidence_id": finding.get("id"),
                    "domain": domain,
                    "error": error,
                }
            )
    return {
        "by_key": by_key,
        "by_id": by_id,
        "by_metric": by_metric,
        "by_field_row": by_field_row,
        "unclassified": unclassified,
        "terminal": bool(terminal),
    }


def policy_finding(
    policy, domain, original_id=None, *, dataset=None, field=None, row_key=None
):
    if original_id is not None:
        finding = policy.get("by_key", {}).get((domain, original_id))
        if finding is not None:
            return finding
    if field is None or row_key is None:
        return None
    if dataset is not None:
        finding = policy.get("by_metric", {}).get(
            (domain, str(dataset), str(field), str(row_key))
        )
        if finding is not None:
            return finding
    return policy.get("by_field_row", {}).get((domain, str(field), str(row_key)))


def _refused(status, reason, evidence_id, consumption=None):
    return {
        "value": None,
        "status": status,
        "consumption_status": consumption or status,
        "usable": False,
        "evidence_id": evidence_id,
        "reason": reason,
    }


def _combined_status(finding, consumption, display, raw_status, default_status):
    """The stricter of the value's own status and the status of its evidence."""
    evidence = finding.get("consumption_status")
    original = finding.get("original_status")
    strictest = next((item for item in STRICTNESS if item in (consumption, evidence)), consumption)
    if evidence == Consumption.BOUNDED:
        return strictest, Value.BOUNDED
    reserved = evidence in {Consumption.CONDITIONAL, Consumption.LIMITED}
    if reserved and consumption == Consumption.VALIDATED:
        return strictest, str(original) if original else strictest
    if raw_status in (None, ""):
        return strictest, str(original) if original else strictest
    return strictest, display or default_status


def gate_value(
    policy,
    domain,
    value,
    *,
    original_id=None,
    raw_status=None,
    default_consumption=Consumption.VALIDATED,
    default_status=Value.VALIDATED,
    dataset=None,
    field=None,
    row_key=None,
):
    """The value with its status and evidence, or no value and the reason."""
    finding = policy_finding(
        policy, domain, original_id, dataset=dataset, field=field, row_key=row_key
    )
    evidence_id = finding.get("id") if finding else None
    evidence = finding.get("consumption_status") if finding else None
    refused = evidence in {Consumption.REJECTED, Consumption.UNAVAILABLE}
    if policy.get("terminal"):
        status = evidence if refused else RunState.VALIDATION_FAILED
        return _refused(status, "composition_validation_failed", evidence_id, Consumption.REJECTED)
    consumption, display, error = status_rules.classify_and_report(
        policy["unclassified"],
        domain,
        original_id or field,
        raw_status,
        default_consumption=default_consumption,
    )
    if not status_rules.is_usable(consumption):
        return _refused(consumption, status_rules.refusal_reason(raw_status, error), evidence_id)
    if finding is not None and not finding.get("usable"):
        reason = finding.get("classification_error") or finding.get("rejection_reason")
        status = evidence or Consumption.UNAVAILABLE
        return _refused(status, reason or "evidence_not_usable", evidence_id)
    if value is None:
        return _refused(Consumption.UNAVAILABLE, "missing_metric_value_or_endpoint", evidence_id)
    if refused:
        return _refused(evidence, "evidence_not_usable", evidence_id)
    if finding is not None:
        consumption, display = _combined_status(
            finding, consumption, display, raw_status, default_status
        )
    return {
        "value": value,
        "status": display or default_status,
        "consumption_status": consumption,
        "usable": True,
        "evidence_id": evidence_id,
        "reason": None,
    }


def gate_scenario_value(policy, domain, value, status, original_id=None):
    """A value that holds only under the assumptions of a scenario."""
    return gate_value(
        policy,
        domain,
        value,
        original_id=original_id,
        raw_status=status,
        default_consumption=Consumption.CONDITIONAL,
        default_status=Value.CONDITIONAL_SCENARIO,
    )


def row_status(row):
    """The status that a table row states about its values."""
    status = row.get("status") if isinstance(row, dict) else None
    return str(status or "").strip() or Value.UNAVAILABLE


def has_usable_status(row):
    """Whether the row states a status that lets its values be used."""
    consumption, _display, error = status_rules.classify_metric(
        row_status(row), default_consumption=Consumption.LIMITED
    )
    return not error and status_rules.is_usable(consumption)


def gate_row_value(
    policy, domain, row, value, *, default_consumption=Consumption.LIMITED, **evidence
):
    """One value of a table row, checked against the status of the row and its evidence."""
    status = row_status(row)
    return gate_value(
        policy,
        domain,
        value,
        raw_status=status,
        default_consumption=default_consumption,
        default_status=status,
        **evidence,
    )


def status_entry(gated):
    return {
        "status": gated["status"],
        "consumption_status": gated["consumption_status"],
        "usable": gated["usable"],
        "evidence_id": gated["evidence_id"],
        "reason": gated.get("reason"),
    }


def set_gated(container, statuses, key, gated):
    container[key] = gated["value"]
    statuses[key] = status_entry(gated)


def scoped_finding_id(policy, domain, original_id, effective_horizon):
    if original_id is None:
        return None
    finding = policy.get("by_key", {}).get((domain, original_id))
    if finding is None:
        return original_id
    if finding.get("composition_scope_status") == BEYOND_HORIZON:
        return None
    year = as_int(finding.get("year"))
    if effective_horizon is not None and year is not None and year > effective_horizon:
        return None
    return original_id


def gate_rows(
    policy, rows, *, dataset, field, row_key, dependent_fields=(), domain="services"
):
    """Gate one numeric services field per row through the composition evidence policy.

    ``dependent_fields`` describe the same observation (nearest service, places outside
    the municipality, ...); they are cleared together with the gated value, so a rejected
    row or a terminal composition never leaves consumable values behind.
    """
    gated_rows = []
    for row in rows or []:
        status = str(row.get("status") or "").strip() or Value.UNAVAILABLE
        raw = row.get(field)
        gate = gate_value(
            policy,
            domain,
            as_float(raw) if raw not in (None, "") else None,
            raw_status=status,
            default_consumption=Consumption.LIMITED,
            default_status=status,
            dataset=dataset,
            field=field,
            row_key=row_key(row),
        )
        gated = {key: value for key, value in row.items() if key != field}
        gated[field] = gate["value"]
        if not gate["usable"]:
            for name in dependent_fields:
                if name in gated:
                    gated[name] = None
        gated["metric_status"] = {field: status_entry(gate)}
        gated["upstream_row_status"] = row.get("status")
        gated_rows.append(gated)
    return gated_rows


def row_key(*columns, prefix=None):
    """A function that names a row by its columns, as the findings of a domain do."""
    start = () if prefix is None else (prefix,)
    return lambda row: ":".join((*start, *(str(row.get(name)) for name in columns)))


def gate_finding_fields(policy, rows, *, domain, dataset, fields, row_key):
    """Gate several numeric fields of each row; a value without its own finding is unusable."""
    rows = list(rows or [])
    gated = [dict(row, metric_status={}) for row in rows]
    for field in fields:
        step = gate_rows(
            policy, rows, dataset=dataset, field=field, row_key=row_key, domain=domain
        )
        for target, source in zip(gated, step, strict=True):
            entry = dict(source["metric_status"][field])
            value = source[field]
            if not entry.get("evidence_id"):
                value = None
                entry.update(usable=False, reason="no_finding_for_value")
            target[field] = value
            target["metric_status"][field] = entry
    return gated
