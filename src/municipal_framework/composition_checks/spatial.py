"""Checks that territory, land-use plan and capacity belong together."""

from municipal_framework import dependencies
from municipal_framework.composition_checks.base import check, verdict
from municipal_framework.domain_statuses import PlanStatus
from municipal_framework.domains import local_inputs
from municipal_framework.domains.spatial_runs import (
    SPATIAL_DOMAINS,
    map_outputs,
    recorded_inventories,
)
from municipal_framework.run_candidates import same_inventory
from municipal_framework.run_values import as_int
from municipal_framework.status_rules import RunState

ONLY_THE_COMPARISON = "capacity_demand_comparison_only_static_capacity_preserved"
# Notes about the optional demand run. They limit the comparison, not the capacity itself.
DEMAND_NOTES = (
    "capacity_demand_comparison_not_linked",
    "recorded_housing_demand_not_selected",
    "capacity_optional_housing_demand_identity_mismatches",
    "capacity_optional_housing_demand_scope_mismatches",
    "capacity_demand_comparison_withheld_reasons",
)


def _fingerprint(run):
    return run.get("fingerprint")


def _different_input(kind, name, recorded, run):
    return {
        "domain": kind,
        "dependency": name,
        "recorded": recorded,
        "selected": _fingerprint(run),
    }


def _different_field(field, recorded, selected):
    return {
        "domain": "spatial-capacity",
        "field": field,
        "recorded": recorded,
        "selected": selected,
    }


def _plan_inputs(plan, territory):
    recorded = plan.get("upstream_spatial_fingerprint")
    detail = {
        "planning_upstream_spatial_fingerprint": recorded,
        "selected_spatial_fingerprint": _fingerprint(territory),
    }
    if recorded == _fingerprint(territory):
        return detail, []
    return detail, [_different_input("spatial-planning", "spatial", recorded, territory)]


def _capacity_mismatches(capacity, recorded, bases):
    """What differs between the selected runs and those that the capacity was made from."""
    found = [
        _different_input("spatial-capacity", name, recorded.get(name), run)
        for name, run in bases.items()
        if recorded.get(name) != _fingerprint(run)
    ]
    inventories = recorded_inventories(capacity)
    found += [
        _different_field(
            f"{name}_analytical_file_inventory",
            "differs_from_selected_analytical_files",
            _fingerprint(run),
        )
        for name, run in bases.items()
        if inventories.get(name) and not same_inventory(inventories[name], run)
    ]
    if plan := bases.get("spatial-planning"):
        metadata = capacity.get("upstream_dependency_metadata") or {}
        as_of = (metadata.get("spatial-planning") or {}).get("as_of")
        if as_of is not None and str(as_of) != str(plan.get("as_of") or ""):
            found.append(_different_field("planning_effective_date", as_of, plan.get("as_of")))
        as_of = capacity.get("planning_as_of")
        if str(as_of or "") != str(plan.get("as_of") or ""):
            found.append(_different_field("planning_as_of", as_of, plan.get("as_of")))
    return found


def _demand_notes(capacity, recorded, demand):
    """How the selected demand run differs from the one that the capacity was compared with."""
    linked = recorded.get("housing-demand")
    if demand is None:
        return {"recorded_housing_demand_not_selected": linked} if linked else {}
    notes = {}
    if not linked:
        notes["capacity_demand_comparison_not_linked"] = True
    elif linked != _fingerprint(demand):
        different = _different_input("spatial-capacity", "housing-demand", linked, demand)
        notes["capacity_optional_housing_demand_identity_mismatches"] = [
            {**different, "affected_scope": ONLY_THE_COMPARISON}
        ]
    inventory = recorded_inventories(capacity).get("housing-demand")
    if inventory and not same_inventory(inventory, demand):
        reason = "housing_demand_analytical_inventory_mismatch"
        notes["capacity_demand_comparison_withheld_reasons"] = [reason]
    metadata = capacity.get("upstream_dependency_metadata") or {}
    scope = (metadata.get("housing-demand") or {}).get("domain_scope") or {}
    periods = [
        {
            **_different_field(f"housing_demand_{field}", scope[field], demand.get(field)),
            "affected_scope": ONLY_THE_COMPARISON,
        }
        for field in ("opening_year", "horizon_year")
        if scope.get(field) is not None and as_int(scope[field]) != as_int(demand.get(field))
    ]
    if periods:
        notes["capacity_optional_housing_demand_scope_mismatches"] = periods
    return notes


def input_identity(inputs):
    if not inputs.present(*SPATIAL_DOMAINS):
        return None
    detail, mismatches = {}, []
    if inputs.has("spatial", "spatial-planning"):
        detail, mismatches = _plan_inputs(
            inputs.selected["spatial-planning"], inputs.selected["spatial"]
        )
    if capacity := inputs.selected.get("spatial-capacity"):
        recorded, demand = (
            dependencies.recorded_runs(capacity),
            inputs.selected.get("housing-demand"),
        )
        names = inputs.present("spatial", "spatial-planning")
        bases = {name: inputs.selected[name] for name in names}
        linked = {"housing-demand": demand} if demand and recorded.get("housing-demand") else {}
        detail |= {
            "capacity_recorded_dependencies": recorded,
            "capacity_selected_dependencies": {
                name: _fingerprint(run) for name, run in {**bases, **linked}.items()
            },
            **_demand_notes(capacity, recorded, demand),
        }
        mismatches += _capacity_mismatches(capacity, recorded, bases)
    return check(
        "spatial_dependency_identity_compatibility",
        inputs.present("spatial-planning", "spatial-capacity", "housing-demand"),
        "spatial-planning/capacity upstream spatial and planning analytical fingerprints, planning "
        "effective date and optional housing-demand dependency identity",
        **verdict(mismatches, limited=any(detail.get(note) for note in DEMAND_NOTES)),
        policy="spatial-planning requires the selected spatial analytical fingerprint; "
        "spatial-capacity requires selected spatial/spatial-planning identities and, when linked, "
        "the selected housing-demand identity and horizon",
        detail={**detail, "mismatches": mismatches},
    )


def _last_effective_date(inputs):
    """The latest date from which a plan that applies to the municipality is effective."""
    dates = [
        str(row["effective_date"])
        for row in inputs.data.get("spatial-planning", {}).get("inventory", [])
        if row.get("plan_status") == PlanStatus.EFFECTIVE
        and row.get("applicable_as_of") in {"True", "true", "1"}
        and row.get("effective_date")
    ]
    return max(dates, default=None)


def _request_mismatches(options, territory, plan):
    found = []
    for field, option, run, name in (
        ("spatial_snapshot", "snapshot", territory, "snapshot"),
        ("planning_as_of", "planning_as_of", plan, "as_of"),
    ):
        wanted = options.get(option)
        if wanted is not None and run and str(wanted) != str(run.get(name) or ""):
            found.append({"field": field, "requested": wanted, "actual": run.get(name)})
    wanted = options.get("requested_local_inputs") or []
    actual = plan.get("local_inputs") or []
    if wanted and plan and (different := local_inputs.differences(wanted, actual)):
        found.append(
            {
                "field": "planning_adapter_identity",
                "mismatches": different,
                "actual_local_inputs": actual,
            }
        )
    return found


def _plan_date_mismatches(territory, plan, capacity, last_date):
    """Dates of the plan that the three runs do not have in common."""
    found = []
    upstream, as_of = plan.get("upstream_spatial_fingerprint"), plan.get("as_of")
    if territory and upstream != _fingerprint(territory):
        found.append(
            {
                "field": "planning_upstream_spatial_fingerprint",
                "actual": upstream,
                "selected": _fingerprint(territory),
            }
        )
    if last_date and as_of and last_date > str(as_of):
        found.append(
            {
                "field": "effective_plan_date_after_planning_as_of",
                "effective_date_max": last_date,
                "planning_as_of": str(as_of),
            }
        )
    if not capacity:
        return found
    cutoff = capacity.get("planning_as_of")
    if str(cutoff or "") != str(as_of or ""):
        found.append({"field": "capacity_planning_as_of", "actual": cutoff, "selected": as_of})
    if last_date and cutoff and last_date > str(cutoff):
        found.append(
            {
                "field": "effective_plan_date_after_capacity_planning_as_of",
                "effective_date_max": last_date,
                "capacity_planning_as_of": cutoff,
            }
        )
    return found


def _capacity_cutoff(inputs):
    rows = inputs.data.get("spatial-capacity", {}).get("comparison_rows", [])
    dates = (row.get("capacity_reference_cutoff_date") for row in rows)
    return next((date for date in dates if date), None)


def _dates_detail(inputs, last_date):
    runs = (inputs.selected.get(kind, {}) for kind in SPATIAL_DOMAINS)
    territory, plan, capacity = runs
    loaded, options = inputs.data.get("spatial", {}), inputs.options
    dates = loaded.get("source_dates", {})
    structure = loaded.get("territorial_structure", {})
    summary = inputs.data.get("spatial-planning", {}).get("summary", {})
    return {
        "requested_snapshot": options.get("snapshot"),
        "spatial_requested_snapshot": territory.get("snapshot"),
        "spatial_reference_dates": dates,
        "spatial_source_date_min": min(dates.values(), default=None),
        "spatial_source_date_max": max(dates.values(), default=None),
        "spatial_temporal_compatibility": structure.get("temporal_compatibility"),
        "planning_as_of": plan.get("as_of"),
        "requested_planning_as_of": options.get("planning_as_of"),
        "planning_effective_date_max": last_date,
        "planning_summary_effective_plan_area_count": summary.get("effective_plan_area_count"),
        "planning_local_inputs": plan.get("local_inputs") if plan else [],
        "requested_planning_local_inputs": options.get("requested_local_inputs") or [],
        "capacity_planning_as_of": capacity.get("planning_as_of"),
        "capacity_scenario_version": capacity.get("scenario_version"),
        "capacity_assumptions_local_inputs": capacity.get("local_inputs") if capacity else [],
        "capacity_reference_cutoff_date": _capacity_cutoff(inputs),
    }


def _dates_are_limited(inputs, compatibility):
    mixed = any(word in str(compatibility or "") for word in ("mixed", "unknown"))
    incomplete = [
        kind
        for kind in inputs.present(*SPATIAL_DOMAINS)
        if inputs.selected[kind].get("validation_status") != RunState.COMPLETE
    ]
    return bool(incomplete or (inputs.has("spatial") and mixed))


def source_dates(inputs):
    compared = inputs.present(*SPATIAL_DOMAINS)
    if not compared:
        return None
    territory, plan, capacity = (inputs.selected.get(kind, {}) for kind in SPATIAL_DOMAINS)
    last_date = _last_effective_date(inputs)
    detail = _dates_detail(inputs, last_date)
    mismatches = _request_mismatches(inputs.options, territory, plan)
    if plan:
        mismatches += _plan_date_mismatches(territory, plan, capacity, last_date)
    limited = _dates_are_limited(inputs, detail["spatial_temporal_compatibility"])
    return check(
        "spatial_source_dates_plan_effective_date_and_adapter_identity",
        compared,
        "spatial snapshot and actual source dates, planning as-of/effective plan date, local "
        "plan/regulation/constraint adapter hashes and capacity planning cutoff",
        **verdict(mismatches, limited=limited),
        reference_dates=f"spatial snapshot={territory.get('snapshot')}; "
        f"planning as_of={plan.get('as_of')}; effective plan date max={last_date}",
        policy="spatial snapshots, actual source dates, effective planning dates and local adapter "
        "identities are preserved exactly; mixed source vintages remain explicitly limited and "
        "never silently harmonized",
        detail={**detail, "mismatches": mismatches},
    )


def _map_violations(run, maps):
    """What is missing in the description of the map files of one run."""
    if not maps:
        return ["missing geospatial artifact metadata"]
    found, crs = [], maps.get("crs") or {}
    if maps.get("contract_version") != dependencies.contract_version(run):
        found.append("contract version mismatch")
    if crs.get("analysis") != "EPSG:5514":
        found.append("analytical CRS is not EPSG:5514")
    web = str(crs.get("web_geojson") or "").upper()
    if "EPSG:4326" not in web and "CRS84" not in web:
        found.append("web CRS is not EPSG:4326/CRS84")
    for name, layer in (maps.get("layers") or {}).items():
        for key in ("metric", "web"):
            entry = layer.get(key)
            if not isinstance(entry, dict) or not entry.get("file") or not entry.get("sha256"):
                found.append(f"layer {name} {key} artifact/checksum missing")
    datasets = (maps.get("datasets") or {}).items()
    return found + [
        f"dataset {name} checksum missing" for name, entry in datasets if not entry.get("sha256")
    ]


def map_files(inputs):
    compared = inputs.present(*SPATIAL_DOMAINS)
    if not compared:
        return None
    maps = {kind: map_outputs(inputs.selected[kind]) for kind in compared}
    violations = [
        f"{kind}: {violation}"
        for kind in compared
        for violation in _map_violations(inputs.selected[kind], maps[kind])
    ]
    return check(
        "spatial_geospatial_artifacts_and_usability_metadata",
        compared,
        "geospatial artifact references, SHA-256 checksums, EPSG:5514/4326 CRS, contract versions, "
        "source dates and usability metadata preservation",
        **verdict(violations),
        policy="geospatial artifacts are referenced without geometry simplification or "
        "recalculation; checksums, CRS, contract versions, source dates and usability boundaries "
        "remain preserved and tampered inventories fail closed",
        detail={"artifacts": maps, "violations": violations},
    )
