"""Shared components extracted from spatial capacity."""

from collections import defaultdict
from math import floor

import numpy as np


def density_cells(
    values,
    *,
    cell_size=200,
    min_buildings=4,
    min_coverage=0.9,
    family_threshold=0.8,
):
    """Classify eligible grid cells for existing residential stock.

    The grid is a descriptive exposure grid, not a development parcel or a planning
    designation.  A cell requires the documented minimum sample of residential
    buildings with registered use and dwelling-attribute coverage.
    """
    cells = defaultdict(list)
    for row in values:
        point = row["point"]
        if point is not None and row["residential_type"] is not None:
            cells[floor(point.x / cell_size), floor(point.y / cell_size)].append(row)
    result = {}
    area_ha = cell_size * cell_size / 10_000
    for (cx, cy), items in sorted(cells.items()):
        present = [row for row in items if row["dwelling_count"] is not None]
        if len(items) < min_buildings or len(present) / len(items) < min_coverage:
            continue
        family = sum(row["residential_type"] == "family" for row in present) / len(present)
        label = "family_dominant" if family >= family_threshold else "mixed_or_apartment"
        dwellings = sum(row["dwelling_count"] for row in present)
        result[cx, cy] = {
            "cell_x": cx,
            "cell_y": cy,
            "building_count": len(items),
            "dwelling_attribute_count": len(present),
            "dwelling_attribute_coverage": len(present) / len(items),
            "recorded_dwellings": dwellings,
            "recorded_dwellings_per_gross_grid_ha": dwellings / area_ha,
            "family_share": family,
            "composition": label,
        }
    return result


def density_context(
    buildings,
    focus,
    central=None,
    *,
    cell_zones=None,
    cell_size=200,
    min_buildings=4,
    min_coverage=0.9,
    family_threshold=0.8,
):
    """Fixed 200 m grid. Cells describe existing stock and are not development parcels."""
    output = []
    for code, values in buildings.items():
        by_type = defaultdict(list)
        if cell_zones is not None:
            eligible = density_cells(
                values,
                cell_size=cell_size,
                min_buildings=min_buildings,
                min_coverage=min_coverage,
                family_threshold=family_threshold,
            )
            for (cx, cy), cell in eligible.items():
                zone = cell_zones.get((code, cx, cy), "unclassified")
                by_type[zone, cell["composition"]].append(
                    cell["recorded_dwellings_per_gross_grid_ha"]
                )
        else:
            cells = defaultdict(list)
            for r in values:
                point = r["point"]
                if point is not None and r["residential_type"] is not None:
                    zone = (
                        ("central" if r["part"] == central else "outer")
                        if code == focus
                        else "municipal"
                    )
                    cells[zone, floor(point.x / cell_size), floor(point.y / cell_size)].append(r)
            area_ha = cell_size * cell_size / 10_000
            for (zone, _, _), items in cells.items():
                present = [r for r in items if r["dwelling_count"] is not None]
                if len(items) < min_buildings or len(present) / len(items) < min_coverage:
                    continue
                family = sum(r["residential_type"] == "family" for r in present) / len(
                    present
                )
                label = (
                    "family_dominant" if family >= family_threshold else "mixed_or_apartment"
                )
                by_type[zone, label].append(
                    sum(r["dwelling_count"] for r in present) / area_ha
                )
        for (zone, label), values in sorted(by_type.items()):
            q = np.quantile(values, [0.25, 0.5, 0.75])
            output.append(
                dict(
                    municipality_code=code,
                    geographic_group=zone,
                    composition=label,
                    cell_count=len(values),
                    q25=float(q[0]),
                    median=float(q[1]),
                    q75=float(q[2]),
                    unit="recorded_dwellings_per_gross_grid_hectare",
                )
            )
    return output


CAPACITY_SCENARIO_VERSION = "1.0.0"
CAPACITY_SCENARIO_KEYS = (
    "dwelling_density_per_net_residential_ha",
    "residential_share_of_available_land",
    "public_space_infrastructure_deduction_share",
    "constraint_overlay_deduction_share",
    "realization_rate_within_horizon",
    "delivery_period_years",
    "residents_per_additional_dwelling",
)
CAPACITY_SCENARIO_BOUNDS = {
    "dwelling_density_per_net_residential_ha": (0.0, 500.0),
    "residential_share_of_available_land": (0.0, 1.0),
    "public_space_infrastructure_deduction_share": (0.0, 1.0),
    "constraint_overlay_deduction_share": (0.0, 1.0),
    "realization_rate_within_horizon": (0.0, 1.0),
    "delivery_period_years": (0.0, 100.0),
    "residents_per_additional_dwelling": (0.0, 10.0),
}
# Explicit conditional bounds; not statutory density limits.
DEFAULT_CAPACITY_SCENARIOS = {
    "low": {
        "dwelling_density_per_net_residential_ha": 12.0,
        "residential_share_of_available_land": 0.65,
        "public_space_infrastructure_deduction_share": 0.30,
        "constraint_overlay_deduction_share": 0.50,
        "realization_rate_within_horizon": 0.25,
        "delivery_period_years": 20.0,
        "residents_per_additional_dwelling": 2.1,
    },
    "central": {
        "dwelling_density_per_net_residential_ha": 20.0,
        "residential_share_of_available_land": 0.80,
        "public_space_infrastructure_deduction_share": 0.20,
        "constraint_overlay_deduction_share": 0.25,
        "realization_rate_within_horizon": 0.50,
        "delivery_period_years": 15.0,
        "residents_per_additional_dwelling": 2.4,
    },
    "high": {
        "dwelling_density_per_net_residential_ha": 30.0,
        "residential_share_of_available_land": 0.90,
        "public_space_infrastructure_deduction_share": 0.10,
        "constraint_overlay_deduction_share": 0.10,
        "realization_rate_within_horizon": 0.75,
        "delivery_period_years": 10.0,
        "residents_per_additional_dwelling": 2.7,
    },
}


def validate_capacity_scenarios(scenarios=None, *, version=None):
    """Validate explicit versioned low/central/high capacity scenarios."""
    version = str(version or CAPACITY_SCENARIO_VERSION).strip()
    if not version:
        raise ValueError("Capacity scenario version must not be empty")
    raw = scenarios if scenarios is not None else DEFAULT_CAPACITY_SCENARIOS
    if not isinstance(raw, dict):
        raise ValueError("Capacity scenarios must be a mapping")
    if set(raw) != {"low", "central", "high"}:
        raise ValueError("Capacity scenarios must define exactly low, central and high")
    normalized = {}
    for name in ("low", "central", "high"):
        values = raw.get(name)
        if not isinstance(values, dict):
            raise ValueError(f"Capacity scenario {name!r} must be a mapping")
        unknown = set(values) - set(CAPACITY_SCENARIO_KEYS)
        if unknown:
            raise ValueError(
                f"Capacity scenario {name!r} contains unsupported parameters {sorted(unknown)}"
            )
        scenario = {}
        for key in CAPACITY_SCENARIO_KEYS:
            if key not in values:
                raise ValueError(f"Capacity scenario {name!r} lacks parameter {key!r}")
            try:
                value = float(values[key])
            except (TypeError, ValueError) as error:
                raise ValueError(
                    f"Capacity scenario {name!r} parameter {key!r} must be numeric"
                ) from error
            if not np.isfinite(value):
                raise ValueError(
                    f"Capacity scenario {name!r} parameter {key!r} must be finite"
                )
            low, high = CAPACITY_SCENARIO_BOUNDS[key]
            if key == "realization_rate_within_horizon":
                if value <= low or value > high:
                    raise ValueError(f"Capacity scenario {name!r} {key} out of bounds")
            elif value < low or value > high:
                raise ValueError(f"Capacity scenario {name!r} {key} out of bounds")
            scenario[key] = value
        normalized[name] = scenario
    increasing = (
        "dwelling_density_per_net_residential_ha",
        "residential_share_of_available_land",
        "realization_rate_within_horizon",
        "residents_per_additional_dwelling",
    )
    decreasing = (
        "public_space_infrastructure_deduction_share",
        "constraint_overlay_deduction_share",
        "delivery_period_years",
    )
    for key in increasing:
        if not (
            normalized["low"][key]
            <= normalized["central"][key]
            <= normalized["high"][key]
        ):
            raise ValueError(f"Capacity scenarios must be ordered low <= central <= high for {key}")
    for key in decreasing:
        if not (
            normalized["low"][key]
            >= normalized["central"][key]
            >= normalized["high"][key]
        ):
            raise ValueError(f"Capacity scenarios must be ordered low >= central >= high for {key}")
    return version, normalized


def calculate_area_capacity(
    *,
    gross_area_m2,
    occupied_footprint_area_m2,
    existing_dwelling_count,
    constraint_nonoccupied_area_m2,
    scenario,
    area_type,
    opportunity_type,
):
    """Compute conditional area capacity for one scenario without double counting.

    Physical mapped occupation is excluded for new development; redevelopment
    footprint is retained as replacement/redevelopment potential and reported in a
    separate stock-flow reconciliation under an explicit full-replacement scenario
    (not a demolition prediction).  The scenario's explicit constraint deduction
    share applies only to the constraint-covered portion not already occupied;
    residential share and public-space/infrastructure deductions are explicit
    scenario assumptions.  Missing/partial existing stock (None) withholds exact
    replacement/additional/net metrics while preserving independently usable area
    and gross capacity metrics.
    """
    gross = float(gross_area_m2)
    occupied = float(occupied_footprint_area_m2)
    if not np.isfinite(gross) or gross < 0:
        raise ValueError("gross_area_m2 must be finite and nonnegative")
    if not np.isfinite(occupied) or occupied < 0:
        raise ValueError("occupied_footprint_area_m2 must be finite and nonnegative")
    if occupied > gross + 1e-6:
        raise ValueError("occupied footprint exceeds gross designated area")
    occupied = min(occupied, gross)
    if opportunity_type == "redevelopment_transformation":
        available_after_occupation = gross
    else:
        available_after_occupation = max(0.0, gross - occupied)
    constrained = float(constraint_nonoccupied_area_m2 or 0.0)
    if not np.isfinite(constrained) or constrained < 0:
        raise ValueError("constraint_nonoccupied_area_m2 must be finite and nonnegative")
    constrained = min(constrained, available_after_occupation)
    constraint_deduction = constrained * float(scenario["constraint_overlay_deduction_share"])
    available_after_constraint = max(0.0, available_after_occupation - constraint_deduction)
    residential_land = available_after_constraint * float(
        scenario["residential_share_of_available_land"]
    )
    net_residential = residential_land * (
        1.0 - float(scenario["public_space_infrastructure_deduction_share"])
    )
    net_residential = max(0.0, min(net_residential, gross))
    density = float(scenario["dwelling_density_per_net_residential_ha"])
    gross_theoretical_dwellings = int(floor(gross / 10_000.0 * density))
    conditional_gross_dwellings = int(floor(net_residential / 10_000.0 * density))
    residents = float(scenario["residents_per_additional_dwelling"])
    if existing_dwelling_count is None:
        existing = None
        replacement = None
        additional = None
        positive_additional = None
        unreplaced_loss = None
        existing_affected = None
        removed_stock = None
        signed_net_change = None
        resident_capacity = None
    else:
        existing = max(0, int(existing_dwelling_count))
        if opportunity_type == "redevelopment_transformation":
            existing_affected = existing
            removed_stock = existing
            replacement = min(conditional_gross_dwellings, existing)
            positive_additional = max(0, conditional_gross_dwellings - existing)
            unreplaced_loss = max(0, existing - conditional_gross_dwellings)
            signed_net_change = conditional_gross_dwellings - existing
        else:
            existing_affected = 0
            removed_stock = 0
            replacement = 0
            positive_additional = conditional_gross_dwellings
            unreplaced_loss = 0
            signed_net_change = conditional_gross_dwellings
        additional = positive_additional
        resident_capacity = additional * residents
    return {
        "conditional_available_land_after_occupation_m2": available_after_occupation,
        "constraint_deduction_area_m2": constraint_deduction,
        "available_after_constraint_deduction_m2": available_after_constraint,
        "conditional_net_residential_area_m2": net_residential,
        "gross_theoretical_capacity_dwellings": gross_theoretical_dwellings,
        "theoretical_gross_resident_capacity": gross_theoretical_dwellings * residents,
        "conditional_gross_capacity_dwellings": conditional_gross_dwellings,
        "conditional_gross_resident_capacity": conditional_gross_dwellings * residents,
        "replacement_or_redevelopment_capacity_dwellings": replacement,
        "potential_additional_dwellings": additional,
        "positive_additional_dwellings": positive_additional,
        "potential_resident_capacity": resident_capacity,
        "existing_dwelling_count": existing,
        "existing_stock_affected_dwellings": existing_affected,
        "removed_stock_dwellings": removed_stock,
        "gross_new_stock_capacity_dwellings": conditional_gross_dwellings,
        "unreplaced_stock_loss_dwellings": unreplaced_loss,
        "signed_net_stock_change_dwellings": signed_net_change,
        "stock_flow_accounting_status": (
            "exact_conditional_full_replacement_scenario"
            if existing is not None
            else "unavailable_existing_stock_incomplete"
        ),
    }
