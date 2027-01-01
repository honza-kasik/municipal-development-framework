"""How runs with map outputs record their sources, and their input runs among them."""

from municipal_framework.domains.base import Domain, record_entries
from municipal_framework.status_rules import Value

# Names under which the input runs stand among the sources, and the families of such records.
INPUT_MARKERS = {
    "upstream_spatial_run": "spatial",
    "spatial_8a_run": "spatial",
    "spatial_planning_run": "spatial-planning",
    "spatial-planning_run": "spatial-planning",
    "housing_demand_run": "housing-demand",
}
INPUT_FAMILIES = {"analytical_dependency", "spatial_8a_upstream"}
REJECTED = {"status": Value.UNAVAILABLE, "usability_status": "unavailable_or_rejected"}


class SpatialDomain(Domain):
    """A domain with map outputs."""

    lists_refused_sources = True

    def source_records(self, candidate):
        """Records of the source files, also of those that could not be used."""
        sources, records = (
            record_entries(candidate.get("sources")),
            super().source_records(candidate),
        )
        for key, entry in record_entries(sources.get("source_state")).items():
            if key not in INPUT_MARKERS and str(entry.get("family") or "") not in INPUT_FAMILIES:
                records.setdefault(key, entry)
        for key, entry in record_entries(sources.get("rejected_or_unavailable")).items():
            records[key] = {**records.get(key, {}), **REJECTED, **entry}
        return records

    def input_markers(self, candidate):
        state = record_entries(candidate.get("sources")).get("source_state", {})
        return {key: (INPUT_MARKERS[key], state[key]) for key in state if key in INPUT_MARKERS}
