"""Schools, doctors and pharmacies; `services.py` in the package calculates them."""

from pathlib import Path

from municipal_framework.domains.base import Domain, Scope
from municipal_framework.evidence_policy import gate_rows, row_key
from municipal_framework.run_candidates import same_inventory
from municipal_framework.run_values import display_path, run_directory
from municipal_framework.status_rules import ACCEPTED_RUN_STATES, Check

INTERPRETATION_BOUNDARY = (
    "registered places are not physicians, opening hours or free capacity; "
    "distances are straight-line from dwelling-weighted part centroids, not "
    "travel times; school capacity belongs to the whole facility"
)
NEAREST_FIELDS = (
    "nearest_service_id",
    "nearest_in_municipality",
    "nearest_municipality_code",
    "nearest_part_code",
    "services_within_part",
)


class Services(Domain):
    kind = "services"
    contract = {
        "analytical_contract_version": "1.0.0",
        "dependencies": ("spatial",),
        "optional_dependencies": (),
        "accepted_states": ACCEPTED_RUN_STATES,
        "description": (
            "Registered schools, doctors and pharmacies, school capacities and straight-line "
            "distances from municipality parts."
        ),
    }
    workflow_module = "services"
    distinct_files = frozenset(
        {"service_accessibility.csv", "service_counts_by_part.csv", "school_capacity.csv"}
    )
    tables = (
        "service_counts_by_part",
        "service_accessibility",
        "school_capacity",
        "source_coverage",
    )
    summary_fields = ("upstream_spatial_fingerprint",)

    def validate(self, *run):
        candidate = super().validate(*run)
        upstream = (candidate["identity"].get("dependencies") or {}).get("spatial") or {}
        if not isinstance(upstream, dict) or not upstream.get("fingerprint"):
            raise ValueError(f"services run lacks spatial dependency identity: {candidate['path']}")
        candidate.update(
            dependencies_recorded={"spatial": upstream["fingerprint"]},
            upstream_spatial_fingerprint=upstream["fingerprint"],
            upstream_spatial_analytical_files=upstream.get("analytical_files") or {},
        )
        return candidate

    def period(self, summary):
        dates = sorted(str(value) for value in summary["reference_dates"].values() if value)
        return (dates[0], dates[-1]) if dates else (None, None)

    def scope(self, candidate, request):
        required = (request.selected.get("spatial") or {}).get("fingerprint")
        actual = candidate.get("upstream_spatial_fingerprint")
        satisfied = "spatial" in request.selected and actual == required
        return Scope(
            dependency_minimum={
                "required_upstream_spatial_fingerprint": required,
                "actual_upstream_spatial_fingerprint": actual,
                "purpose": "municipality_part_and_building_point_dependency",
                "status": Check.SATISFIED if satisfied else Check.NOT_SATISFIED,
            }
        )

    def mismatches(self, candidate, request):
        spatial = request.selected.get("spatial")
        if spatial is None:
            return ["services requires a selected spatial run"]
        reasons = []
        recorded = candidate.get("upstream_spatial_fingerprint")
        if recorded != spatial.get("fingerprint"):
            reasons.append(
                f"services upstream spatial fingerprint {recorded!r} differs from selected "
                f"spatial {spatial.get('fingerprint')!r}"
            )
        inventory = candidate.get("upstream_spatial_analytical_files") or {}
        if inventory and not same_inventory(inventory, spatial):
            reasons.append(
                "services recorded spatial analytical file inventory differs from "
                "selected analytical files"
            )
        return reasons

    def calculate(self, query, district, request, runs_root):
        spatial = request.selected.get("spatial")
        if spatial is None:
            raise ValueError("services execution requires a selected spatial run")
        cache = Path(request.options["services_cache"])
        out = run_directory(runs_root, self.kind, f"spatial-{spatial['fingerprint'][:12]}")
        self.workflow.run(
            query,
            district=district,
            spatial_run=spatial["path"],
            runs_root=Path(runs_root),
            out=out,
            cache=cache,
            offline=False,
            refresh=bool(request.options.get("refresh")),
        )
        return out, {"spatial_run": display_path(spatial["path"]), "cache": display_path(cache)}

    def highlights(self, policy, candidate, data, horizon, scope, selected):
        return {
            "reference_dates": candidate.get("reference_dates") or {},
            "unavailable_sources": candidate.get("unavailable_sources") or [],
            "counts": gate_rows(
                policy,
                data.get("service_counts_by_part"),
                dataset="service_counts_by_part.csv",
                field="registered_places",
                dependent_fields=("unique_addresses",),
                row_key=row_key("geography_level", "geography_code", "service_type"),
            ),
            "accessibility": gate_rows(
                policy,
                data.get("service_accessibility"),
                dataset="service_accessibility.csv",
                field="distance_m",
                dependent_fields=NEAREST_FIELDS,
                row_key=row_key(
                    "municipality_part_code", "service_type", prefix="municipality_part"
                ),
            ),
            "capacity": gate_rows(
                policy,
                data.get("school_capacity"),
                dataset="school_capacity.csv",
                field="capacity",
                dependent_fields=("places_in_municipality", "places_outside_municipality"),
                row_key=row_key("service_type", "facility_id", prefix="facility"),
            ),
            "source_coverage": data.get("source_coverage") or [],
            "interpretation_boundary": INTERPRETATION_BOUNDARY,
        }
