"""Shared by the domains that compare the municipality with similar ones."""

from datetime import date

from municipal_framework.evidence_policy import gate_finding_fields
from municipal_framework.run_candidates import validate_standalone
from municipal_framework.run_values import as_float, as_int

COMPARISON_FIELDS = ("focus_value", "peer_p25", "peer_median", "peer_p75")
SELECTION_FIELDS = (
    "status",
    "peer_count",
    "peer_codes",
    "effective_radius_km",
    "population_band",
    "focus_baseline_population",
    "baseline_year",
)


def demography_window(candidate):
    """The observed years a demography run was asked for."""
    first, last = candidate.get("request_first"), candidate.get("request_last")
    if first is None or last is None:
        request = (candidate.get("identity") or {}).get("request") or {}
        first, last = request.get("first"), request.get("last")
    return as_int(first), as_int(last)


def requested_window(options, selected):
    """The comparison window: the selected demographic history, else the request."""
    demography = selected.get("demography")
    if demography is not None:
        first, last = demography_window(demography)
        closing = as_int(demography.get("closing_year"))
        if closing is not None and last is not None:
            last = min(last, closing)
        if first is not None and last is not None:
            return first, last
    first = options.get("first")
    through = options.get("through")
    return (
        int(first) if first is not None else 2000,
        int(through) if through is not None else date.today().year - 1,
    )


def declared_window(candidate):
    return as_int(candidate.get("first_year")), as_int(candidate.get("last_year"))


def validate(kind, output_files, contract, run_dir, checkpoint, result_dir, files):
    """Validate a run that compares the municipality with automatically selected peers."""
    candidate = validate_standalone(
        kind, output_files, contract, run_dir, checkpoint, result_dir, files
    )
    validation = candidate["validation"]
    window = validation.get("window") or {}
    selection = validation.get("peer_selection") or {}
    valid_from = (validation.get("definition_points") or {}).get("valid_from")
    candidate.update(
        first_year=window.get("first"),
        last_year=window.get("last"),
        peer_selection={key: selection.get(key) for key in SELECTION_FIELDS},
        reference_dates={"definition_points": str(valid_from or "")[:10] or None},
    )
    return candidate


def summary(candidate):
    return {
        "first_year": candidate.get("first_year"),
        "last_year": candidate.get("last_year"),
        "reference_dates": candidate.get("reference_dates") or {},
        "unavailable_sources": candidate.get("unavailable_sources") or [],
        "peer_selection": candidate.get("peer_selection") or {},
    }


def _gated_selection(policy, candidate, domain):
    """The peer selection; without a usable peer count nothing about the peers is usable."""
    selection = dict(candidate.get("peer_selection") or {})
    complete = candidate.get("state") == "complete"
    row = {
        "peer_count": selection.get("peer_count"),
        "status": "validated" if complete else "validated_with_limitations",
    }
    gated = gate_finding_fields(
        policy,
        [row],
        domain=domain,
        dataset="peer_membership.csv",
        fields=("peer_count",),
        row_key=lambda row: "selection",
    )[0]
    usable = bool(gated["metric_status"]["peer_count"].get("usable"))
    if not usable:
        selection = dict.fromkeys(selection)
    selection.update(peer_count=gated["peer_count"], metric_status=gated["metric_status"])
    return selection, usable


def _member(row):
    return {
        "municipality_code": row.get("municipality_code"),
        "municipality_name": row.get("municipality_name"),
        "district": row.get("district"),
        "distance_km": as_float(row.get("distance_km")),
        "baseline_population": as_int(row.get("baseline_population")),
    }


def selection_highlight(policy, candidate, data, domain):
    """Window, gated peer count and peer identity shared by the comparison domains."""
    validation = candidate.get("validation") or {}
    selection, usable = _gated_selection(policy, candidate, domain)
    members = [
        _member(row)
        for row in data.get("peer_membership") or []
        if row.get("membership") == "member"
    ]
    exclusions = (validation.get("peer_selection") or {}).get("exclusion_counts") or {}
    issues = validation.get("issues") or []
    territory = next((item for item in issues if item.get("check") == "focus_territory"), {})
    return {
        "window": {"first": candidate.get("first_year"), "last": candidate.get("last_year")},
        "reference_dates": candidate.get("reference_dates") or {},
        "selection": selection,
        "members": members if usable else [],
        "exclusion_counts": exclusions if usable else {},
        "focus_territorial_change_year": territory.get("year"),
        "focus_territorial_change_reason": str(territory.get("detail") or "").split(" (")[0]
        or None,
    }
