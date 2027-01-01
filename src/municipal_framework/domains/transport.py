"""Public transport connections; `transport.py` in the package calculates them."""

from pathlib import Path

from municipal_framework.domains.base import Domain, Scope
from municipal_framework.evidence_policy import gate_finding_fields, row_key
from municipal_framework.run_values import display_path, run_directory
from municipal_framework.status_rules import ACCEPTED_RUN_STATES

INTERPRETATION_BOUNDARY = (
    "scheduled supply on one representative working day and one Sunday; not "
    "service quality, punctuality, ridership or fares; at most one transfer"
)


class Transport(Domain):
    kind = "transport"
    contract = {
        "analytical_contract_version": "1.1.0",
        "dependencies": (),
        "optional_dependencies": (),
        "accepted_states": ACCEPTED_RUN_STATES,
        "description": (
            "Scheduled public-transport connections from the municipality and its parts on "
            "representative days."
        ),
    }
    workflow_module = "transport"
    distinct_files = frozenset({"transport_connections.csv", "transport_stops.csv"})
    tables = ("transport_connections", "transport_stops")
    summary_fields = ("representative_days",)

    def validate(self, *run):
        candidate = super().validate(*run)
        validation = candidate["validation"]
        # Default destinations taken from a commuting run tie the run to that run.
        uses_commuting = any(
            (item or {}).get("role") == "top_commuting_destination"
            for item in validation.get("destinations") or []
        )
        candidate.update(
            representative_days=validation.get("representative_days") or {},
            upstream_commuting_fingerprint=(
                validation.get("commuting_run_fingerprint") if uses_commuting else None
            ),
        )
        return candidate

    def period(self, summary):
        days = summary["representative_days"] or {}
        return (
            summary["reference_dates"].get("timetable_export"),
            days.get("sunday") or days.get("working"),
        )

    def scope(self, candidate, request):
        return Scope.of_independent_domain("independent_timetable_domain")

    def mismatches(self, candidate, request):
        recorded = candidate.get("upstream_commuting_fingerprint")
        commuting = request.selected.get("commuting")
        if not recorded or commuting is None or recorded == commuting.get("fingerprint"):
            return []
        return [
            f"transport destinations come from commuting run {recorded!r}, not the selected "
            f"commuting run {commuting.get('fingerprint')!r}"
        ]

    def calculate(self, query, district, request, runs_root):
        cache = Path(request.options["transport_cache"])
        out = run_directory(runs_root, self.kind, "timetable")
        commuting = request.selected.get("commuting")
        self.workflow.run(
            query,
            district=district,
            commuting_run=commuting["path"] if commuting else None,
            runs_root=runs_root,
            out=out,
            cache=cache,
            refresh=bool(request.options.get("refresh")),
        )
        return out, {"cache": display_path(cache)}

    def highlights(self, policy, candidate, data, horizon, scope, selected):
        validation = candidate.get("validation") or {}
        rail = validation.get("rail") or {}
        unassigned = rail.get("stations_not_assigned") or []
        return {
            "reference_dates": candidate.get("reference_dates") or {},
            "representative_days": validation.get("representative_days") or {},
            "export_date": validation.get("export_date"),
            "destinations": validation.get("destinations") or [],
            "transfer_rule": validation.get("transfer_rule") or {},
            "rail_status": rail.get("status"),
            "stations_with_unmatched_names": len(rail.get("stations_with_unmatched_names") or {}),
            "stations_not_assigned": (
                unassigned if rail.get("stations_not_assigned_change_counts") else []
            ),
            "coverage": validation.get("coverage") or {},
            "unmapped_stops": validation.get("unmapped_stops_named_like_a_relevant_municipality"),
            "stops_without_part": validation.get("stops_of_the_municipality_without_part"),
            "main_part": validation.get("main_part"),
            "journey_times": validation.get("journey_times") or {},
            "connections": gate_finding_fields(
                policy,
                data.get("transport_connections"),
                domain=self.kind,
                dataset="transport_connections.csv",
                fields=self.workflow.METRICS,
                row_key=row_key(
                    "day_type", "direction", "origin_type", "origin_code", "destination_code"
                ),
            ),
            "interpretation_boundary": INTERPRETATION_BOUNDARY,
        }
