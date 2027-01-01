"""The territory of the municipality; `spatial.py` in the package calculates it."""

from pathlib import Path

from municipal_framework.domains import source_rows, spatial_highlights, spatial_runs
from municipal_framework.domains.base import Scope
from municipal_framework.domains.spatial_sources import SpatialDomain
from municipal_framework.run_candidates import read_csv_optional
from municipal_framework.run_store import artifact_fingerprint
from municipal_framework.run_values import display_path, run_directory
from municipal_framework.status_rules import ACCEPTED_RUN_STATES, RunState

SETTINGS = (
    "grid_size_m",
    "grid_min_buildings",
    "grid_min_dwelling_coverage",
    "grid_family_threshold",
    "core_density_threshold",
    "dominant_settlement_share",
)
CATEGORY_BOUNDARY = (
    "registered cadastral categories are not physical land cover or actual land use"
)


def requested_settings(options):
    """The density settings that the caller gave."""
    return {key: options[key] for key in SETTINGS if options.get(key) is not None}


def _known_dates(*groups):
    return sorted({str(value) for group in groups for value in group.values() if value})


def _source_status_counts(parameters):
    counts = {}
    for entry in (parameters.get("source_state") or {}).values():
        if isinstance(entry, dict):
            status = str(entry.get("status") or entry.get("coverage_status") or "unknown")
            counts[status] = counts.get(status, 0) + 1
    return counts


def _differs_from_snapshot(candidate, options):
    requested = options.get("snapshot")
    return requested is not None and str(requested) != str(candidate.get("snapshot") or "")


class Spatial(SpatialDomain):
    kind = "spatial"
    in_report = True
    result_limitations = (
        "spatial_registered_land_category_is_not_physical_land_use_or_available_land",
        "spatial_mapped_occupation_is_not_available_land",
        "spatial_registered_dwellings_are_not_occupied_dwellings_or_population",
        "spatial_morphological_grid_is_not_legal_centre_or_development_zone",
    )
    contract = {
        "analytical_contract_version": "1.2.0",
        "dependencies": (),
        "optional_dependencies": (),
        "accepted_states": ACCEPTED_RUN_STATES,
        "description": (
            "Existing municipal territory, cadastral parcels, registered land categories, "
            "settlement and building structure with validated geospatial outputs."
        ),
    }
    workflow_module = "spatial"
    distinct_files = frozenset(
        {
            "territorial_structure.csv",
            "land_categories.csv",
            "residential_density.csv",
            "spatial_layer_validation.csv",
        }
    )
    tables = (
        "land_categories",
        "residential_density",
        "registered_building_statistics",
        "parcel_statistics",
    )

    def validate(self, run_dir, checkpoint, result_dir, files):
        candidate = spatial_runs.checked_run(
            self.kind, self.contract, run_dir, checkpoint, result_dir, files
        )
        parameters, validation = candidate["parameters"], candidate["validation"]
        dates = parameters.get("spatial_reference_dates")
        dates = dates or validation.get("spatial_reference_dates")
        resolved = parameters.get("resolved_source_dates")
        candidate.update(
            snapshot=parameters.get("requested_snapshot"),
            spatial_reference_dates=dates if isinstance(dates, dict) else {},
            resolved_source_dates=resolved if isinstance(resolved, dict) else {},
            vintage_compatibility=validation.get("vintage_compatibility"),
        )
        return candidate

    def summary(self, candidate):
        return {
            "requested_snapshot": candidate.get("snapshot"),
            "spatial_reference_dates": candidate.get("spatial_reference_dates") or {},
            "resolved_source_dates": candidate.get("resolved_source_dates") or {},
            "vintage_compatibility": candidate.get("vintage_compatibility"),
        }

    def period(self, summary):
        dates = _known_dates(summary.get("spatial_reference_dates") or {})
        return (dates[0], dates[-1]) if dates else (None, None)

    def rank(self, candidate, request):
        dates = _known_dates(candidate.get("spatial_reference_dates") or {})
        return (
            1 if candidate["state"] == RunState.COMPLETE else 0,
            1 if dates else 0,
            dates[-1] if dates else "",
            str(candidate.get("analytical_fingerprint")),
        )

    def requested_scope(self, request):
        return {
            "snapshot": request.options.get("snapshot"),
            "density_settings": requested_settings(request.options),
        }

    def scope(self, candidate, request):
        requested = self.requested_scope(request)
        parameters = candidate.get("parameters") or {}
        settings = parameters.get("settings") or {}
        reference = candidate.get("spatial_reference_dates") or {}
        resolved = candidate.get("resolved_source_dates") or {}
        dates = _known_dates(reference, resolved)
        rows = read_csv_optional(candidate["result_dir"] / "territorial_structure.csv")
        compatibility = rows[0].get("temporal_compatibility") if rows else None
        statuses = _source_status_counts(parameters)
        actual = {
            "snapshot": candidate.get("snapshot"),
            "spatial_reference_dates": reference,
            "resolved_source_dates": resolved,
            "source_date_min": dates[0] if dates else None,
            "source_date_max": dates[-1] if dates else None,
            "density_settings": {key: settings.get(key) for key in requested["density_settings"]},
            "effective_density_settings": {key: settings.get(key) for key in SETTINGS},
            "source_status_counts": statuses,
            "temporal_compatibility": compatibility,
            "registration_category_boundary": CATEGORY_BOUNDARY,
        }
        issues = {
            "requested_spatial_snapshot_differs": _differs_from_snapshot(
                candidate, request.options
            ),
            **{
                f"requested_spatial_setting_differs:{key}": settings.get(key) != expected
                for key, expected in requested["density_settings"].items()
            },
            "spatial_domain_partial_or_limited": (
                candidate.get("validation_status") != RunState.COMPLETE
            ),
            "spatial_sources_unavailable_or_rejected": bool(
                {"unavailable", "rejected"} & statuses.keys()
            ),
            "mixed_or_unknown_spatial_source_dates": any(
                word in str(compatibility or "") for word in ("mixed", "unknown")
            ),
        }
        scope = Scope.of_independent_domain("independent_spatial_base_domain")
        scope.requested, scope.actual = requested, actual
        scope.issues = [issue for issue, applies in issues.items() if applies]
        return scope

    def mismatches(self, candidate, request):
        reasons = []
        if _differs_from_snapshot(candidate, request.options):
            reasons.append(
                f"spatial requested snapshot {request.options['snapshot']!r} differs from "
                f"selected run requested_snapshot {candidate.get('snapshot')!r}"
            )
        settings = (candidate.get("parameters") or {}).get("settings") or {}
        expected = request.options.get("requested_spatial_settings") or {}
        reasons += [
            f"spatial setting {key}={settings.get(key)!r} differs from requested {value!r}"
            for key, value in sorted(expected.items())
            if settings.get(key) != value
        ]
        return reasons

    def calculate(self, query, district, request, runs_root):
        cache, snapshot = Path(request.options["spatial_cache"]), request.options.get("snapshot")
        settings = requested_settings(request.options)
        suffix = artifact_fingerprint({"snapshot": snapshot, "settings": settings})[:12]
        out = run_directory(runs_root, self.kind, suffix)
        self.workflow.run(
            query,
            district=district,
            snapshot=snapshot,
            out=out,
            cache=cache,
            offline=False,
            refresh=bool(request.options.get("refresh")),
            **settings,
        )
        return out, {"snapshot": snapshot, "settings": settings, "cache": display_path(cache)}

    def load(self, candidate):
        rows = read_csv_optional(candidate["result_dir"] / "territorial_structure.csv")
        return {
            **super().load(candidate),
            "territorial_structure": rows[0] if rows else {},
            "source_dates": candidate.get("spatial_reference_dates") or {},
            "resolved_source_dates": candidate.get("resolved_source_dates") or {},
        }

    def highlights(self, policy, candidate, data, horizon, scope, selected):
        return spatial_highlights.highlights(policy, candidate, data)

    def indicators(self, highlights):
        return spatial_highlights.indicators(highlights)

    def source_row_status(self, candidate):
        return source_rows.of_territory(candidate)
