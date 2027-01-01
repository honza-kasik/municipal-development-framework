"""Comparison with similar municipalities; `population_peers.py` in the package calculates it."""

import logging
from pathlib import Path

from municipal_framework.domains import peer_comparison
from municipal_framework.domains.base import Domain, Scope
from municipal_framework.evidence_policy import gate_finding_fields, row_key
from municipal_framework.run_values import display_path, run_directory
from municipal_framework.status_rules import ACCEPTED_RUN_STATES

LOG = logging.getLogger(__name__)
INTERPRETATION_BOUNDARY = (
    "descriptive comparison with similar-sized municipalities nearby, fixed by "
    "first-year population; rates per 1 000 mid-year residents; peers are context, "
    "not causal controls or targets"
)


class PopulationPeers(Domain):
    kind = "population-peers"
    contract = {
        "analytical_contract_version": "1.0.0",
        "dependencies": (),
        "optional_dependencies": (),
        "accepted_states": ACCEPTED_RUN_STATES,
        "description": "Population development compared with similar-sized municipalities nearby.",
    }
    workflow_module = "population_peers"
    distinct_files = frozenset({"peer_comparison.csv", "peer_membership.csv", "peer_series.csv"})
    tables = ("peer_comparison", "peer_membership", "peer_series")

    def validate(self, *run):
        return peer_comparison.with_selection(super().validate(*run))

    def summary(self, candidate):
        return peer_comparison.summary(candidate)

    def period(self, summary):
        return summary.get("first_year"), summary.get("last_year")

    def declared_window(self, candidate):
        return peer_comparison.declared_window(candidate)

    def rank(self, candidate, request):
        return self.declared_window(candidate)[1] or 0, *super().rank(candidate, request)

    def scope(self, candidate, request):
        return Scope.of_independent_domain("independent_population_comparison_domain")

    def _newest_year(self, candidate, request):
        """The last year a run should have when nobody asks for one.

        When a newer run can be calculated, it is the last published year.  Otherwise, and when
        that year cannot be found out, any year that has data is good enough.
        """
        own = self.declared_window(candidate)[1]
        if request.options.get("execute_missing"):
            try:
                cache = Path(request.options["demography_cache"])
                return self.workflow.published_years.last_demographic_year(cache)
            except ValueError as error:
                LOG.warning("%s", error)
        unavailable = candidate["validation"].get("unavailable_sources") or []
        return None if f"mos_{own}" in unavailable else own

    def mismatches(self, candidate, request):
        first, last = peer_comparison.requested_window(request.options, request.selected)
        actual = self.declared_window(candidate)
        if not peer_comparison.last_year_is_requested(request.options, request.selected):
            last = self._newest_year(candidate, request)
        if actual == (first, last):
            return []
        return [
            f"population-peers window {actual[0]}-{actual[1]} differs from the "
            f"demographic history window {first}-{last or 'last year with data'}"
        ]

    def calculate(self, query, district, request, runs_root):
        first, last = peer_comparison.requested_window(request.options, request.selected)
        cache = Path(request.options["demography_cache"])
        if not peer_comparison.last_year_is_requested(request.options, request.selected):
            last = self.workflow.published_years.last_demographic_year(cache)
        out = run_directory(runs_root, self.kind, f"from-{first}-through-{last}")
        self.workflow.run(
            query,
            district=district,
            first=first,
            last=last,
            out=out,
            cache=cache,
            refresh=bool(request.options.get("refresh")),
        )
        return out, {"first": first, "last": last, "cache": display_path(cache)}

    def highlights(self, policy, candidate, data, horizon, scope, selected):
        peers = [row for row in data.get("peer_series") or [] if row.get("role") == "peer"]
        return {
            **peer_comparison.selection_highlight(policy, candidate, data, self.kind),
            "comparison": gate_finding_fields(
                policy,
                data.get("peer_comparison"),
                domain=self.kind,
                dataset="peer_comparison.csv",
                fields=peer_comparison.COMPARISON_FIELDS,
                row_key=row_key("metric", "year"),
            ),
            "peer_series": gate_finding_fields(
                policy,
                peers,
                domain=self.kind,
                dataset="peer_series.csv",
                fields=("value",),
                row_key=row_key("municipality_code", "metric", "year"),
            ),
            "interpretation_boundary": INTERPRETATION_BOUNDARY,
        }
