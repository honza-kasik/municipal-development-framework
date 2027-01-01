"""Commuting to work and school; `commuting.py` in the package calculates it."""

from pathlib import Path

from municipal_framework.domains.base import Domain, Scope
from municipal_framework.evidence_policy import gate_finding_fields, row_key
from municipal_framework.run_values import display_path, run_directory
from municipal_framework.status_rules import ACCEPTED_RUN_STATES

VALUE_FIELDS = ("work", "school", "total", "daily")
INTERPRETATION_BOUNDARY = (
    "census day 26 March 2021; employed persons and pupils by usual residence, "
    "not jobs or school places; inbound commuters living abroad are not covered; "
    "flows are not causal evidence for migration"
)


class Commuting(Domain):
    kind = "commuting"
    contract = {
        "analytical_contract_version": "1.0.0",
        "dependencies": (),
        "optional_dependencies": (),
        "accepted_states": ACCEPTED_RUN_STATES,
        "description": "Census 2021 commuting to work and school between municipalities.",
    }
    workflow_module = "commuting"
    distinct_files = frozenset({"commuting_summary.csv", "commuting_flows.csv"})
    tables = ("commuting_summary", "commuting_flows")
    summary_fields = ("census_totals_reconciled",)

    def validate(self, *run):
        candidate = super().validate(*run)
        reconciled = candidate["validation"].get("census_totals_reconciled")
        candidate["census_totals_reconciled"] = reconciled
        return candidate

    def period(self, summary):
        census = summary["reference_dates"].get("census")
        return census, census

    def scope(self, candidate, request):
        return Scope.of_independent_domain("independent_census_commuting_domain")

    def calculate(self, query, district, request, runs_root):
        cache = Path(request.options["commuting_cache"])
        out = run_directory(runs_root, self.kind, "census-2021")
        refresh = bool(request.options.get("refresh"))
        self.workflow.run(query, district=district, out=out, cache=cache, refresh=refresh)
        return out, {"cache": display_path(cache)}

    def highlights(self, policy, candidate, data, horizon, scope, selected):
        def gated(table, *key):
            return gate_finding_fields(
                policy,
                data.get(table),
                domain=self.kind,
                dataset=f"{table}.csv",
                fields=VALUE_FIELDS,
                row_key=row_key(*key),
            )

        return {
            "reference_dates": candidate.get("reference_dates") or {},
            "census_totals_reconciled": candidate.get("census_totals_reconciled"),
            "summary": gated("commuting_summary", "direction", "category"),
            "flows": gated("commuting_flows", "direction", "municipality_code"),
            "interpretation_boundary": INTERPRETATION_BOUNDARY,
        }
