"""Municipal waste as a part of the composition; `waste.py` in the package calculates it."""

from pathlib import Path

from municipal_framework.domains import peer_comparison
from municipal_framework.domains.base import Domain, Scope
from municipal_framework.evidence_policy import gate_finding_fields
from municipal_framework.run_candidates import read_csv_optional
from municipal_framework.run_values import display_path, run_directory, years_between

YEARS_OUTSIDE_DATA = "requested_years_outside_waste_data"
TABLES = (
    "peer_membership",
    "waste_comparison",
    "waste_quantities",
    "waste_finance",
    "waste_corrections",
)
QUANTITY_FIELDS = (
    "reported_t",
    "adjusted_t",
    "reported_kg_per_resident",
    "adjusted_kg_per_resident",
)
INTERPRETATION_BOUNDARY = (
    "reported municipal waste per resident on 1 January and budget paragraphs 372x; a "
    "change in reports is not a change in household behaviour, costs paid through the "
    "municipality's own organisation may be missing, and peers are context, not targets"
)


def _focus(data, name, columns):
    return [
        {key: row.get(key) for key in columns}
        for row in data.get(name) or []
        if row.get("role") == "focus"
    ]


def _window_basis(request):
    if request.selected.get("demography") is not None:
        return "selected_demographic_history"
    if request.options.get("first") is not None or request.options.get("through") is not None:
        return "explicit_composition_options"
    return "domain_default_window"


def _unavailable_inputs(validation):
    sources = {f"source:{name}" for name in validation.get("unavailable_sources") or []}
    budget_years = {
        f"budget_year:{issue.get('year')}"
        for issue in validation.get("issues") or []
        if issue.get("check") == "budget_year"
    }
    return sorted(sources | budget_years)


class Waste(Domain):
    kind = "waste"
    contract = {
        "analytical_contract_version": "1.0.0",
        "dependencies": (),
        "optional_dependencies": (),
        "accepted_states": {"complete", "complete_with_limitations"},
        "description": (
            "Municipal waste per resident, sorting and net costs compared with "
            "similar-sized municipalities."
        ),
    }
    workflow_module = "waste"
    distinct_files = frozenset(
        {"waste_quantities.csv", "waste_finance.csv", "waste_comparison.csv"}
    )
    permanent_issues = frozenset({YEARS_OUTSIDE_DATA})

    def validate(self, run_dir, checkpoint, result_dir, files):
        return peer_comparison.validate(
            self.kind,
            self.workflow.ANALYTICAL_OUTPUT_FILES,
            self.contract,
            run_dir,
            checkpoint,
            result_dir,
            files,
        )

    def summary(self, candidate):
        return peer_comparison.summary(candidate)

    def period(self, summary):
        return summary.get("first_year"), summary.get("last_year")

    def declared_window(self, candidate):
        return peer_comparison.declared_window(candidate)

    def covered_window(self, request):
        """The requested years covered by the waste data, or None when there are none.

        A comparison needs two years, so a single covered year is extended by its neighbour.
        """
        first_year, last_year = self.workflow.FIRST_YEAR, self.workflow.LAST_YEAR
        first, last = peer_comparison.requested_window(request.options, request.selected)
        first, last = max(first, first_year), min(last, last_year)
        if first > last:
            return None
        if first == last:
            return (first - 1, last) if first > first_year else (first, last + 1)
        return first, last

    def _no_years(self, request):
        first, last = peer_comparison.requested_window(request.options, request.selected)
        return (
            f"no waste data for the requested years {first}-{last}; the data cover "
            f"{self.workflow.FIRST_YEAR}-{self.workflow.LAST_YEAR}"
        )

    def requested_scope(self, request):
        first, through = peer_comparison.requested_window(request.options, request.selected)
        return {"observation_window": {"first": first, "through": through}}

    def scope(self, candidate, request):
        requested_scope = self.requested_scope(request)
        window = requested_scope["observation_window"]
        requested = years_between(window["first"], window["through"])
        window["basis"] = _window_basis(request)
        actual = years_between(candidate.get("first_year"), candidate.get("last_year"))
        available = range(self.workflow.FIRST_YEAR, self.workflow.LAST_YEAR + 1)
        supported = [year for year in requested if year in available]
        outside = [year for year in requested if year not in available]
        unavailable = _unavailable_inputs(candidate.get("validation") or {})
        peer_options = (candidate.get("parameters") or {}).get("options")
        issues = []
        if outside:
            issues.append(YEARS_OUTSIDE_DATA)
        if unavailable:
            issues.append("waste_sources_or_budget_years_unavailable")
        if peer_options != self.workflow.peer_options():
            issues.append("waste_peer_options_differ_from_defaults")
        return Scope(
            requested=requested_scope,
            actual={"observation_years": actual, "peer_options": peer_options},
            actual_years=actual,
            coverage={
                "requested_years": requested,
                "supported_requested_years": supported,
                "covered_years": [year for year in supported if year in actual],
                "omitted_requested_years": [year for year in supported if year not in actual],
                "years_outside_waste_data": outside,
                "extra_actual_years": [year for year in actual if year not in requested],
                "unavailable_inputs": unavailable,
            },
            issues=issues,
            dependency_minimum={
                "purpose": "independent_municipal_waste_domain",
                "status": "not_applicable",
            },
        )

    def mismatches(self, candidate, request):
        expected = self.covered_window(request)
        actual = self.declared_window(candidate)
        if expected is None:
            return [self._no_years(request)]
        if actual != expected:
            return [
                f"waste window {actual[0]}-{actual[1]} differs from the years covered by the "
                f"waste data in the requested window {expected[0]}-{expected[1]}"
            ]
        return []

    def calculate(self, query, district, request, runs_root):
        window = self.covered_window(request)
        if window is None:
            raise ValueError(self._no_years(request))
        first, last = window
        options = request.options
        cache = Path(options["waste_cache"])
        out = run_directory(runs_root, self.kind, f"from-{first}-through-{last}")
        self.workflow.run(
            query,
            district=district,
            first=first,
            last=last,
            out=out,
            cache=cache,
            demography_cache=Path(options["demography_cache"]),
            finance_cache=Path(options["finance_cache"]),
            refresh=bool(options.get("refresh")),
        )
        return out, {"first": first, "last": last, "cache": display_path(cache)}

    def load(self, candidate):
        folder = candidate["result_dir"]
        return {name: read_csv_optional(folder / f"{name}.csv") for name in TABLES}

    def highlights(self, policy, candidate, data, horizon):
        """Gated waste quantities, costs and comparison of the municipality.

        Peers appear only through the distribution and the list of members.  The listed
        corrections carry no amounts; reported and adjusted quantities have their own findings.
        """

        def gated(table, rows, fields, row_key):
            return gate_finding_fields(
                policy, rows, domain=self.kind, dataset=f"{table}.csv", fields=fields,
                row_key=lambda row: ":".join(str(row.get(name)) for name in row_key),
            )

        money = tuple(self.workflow.MONEY)
        money_fields = (
            *(f"{key}_czk" for key in money),
            *(f"{key}_czk_per_resident" for key in money),
            "purchased_services_czk",
            "purchased_services_share_pct",
        )
        quantities = _focus(
            data,
            "waste_quantities",
            ("municipality_code", "year", "metric", "metric_label", *QUANTITY_FIELDS,
             "adjustment", "status", "reason"),
        )
        finance = _focus(
            data,
            "waste_finance",
            ("municipality_code", "year", *money_fields, "status", "limitations"),
        )
        return {
            **peer_comparison.selection_highlight(policy, candidate, data, self.kind),
            "comparison": gated(
                "waste_comparison",
                data.get("waste_comparison"),
                peer_comparison.COMPARISON_FIELDS,
                ("metric", "year"),
            ),
            "quantities": gated(
                "waste_quantities",
                quantities,
                QUANTITY_FIELDS,
                ("municipality_code", "year", "metric"),
            ),
            "finance": gated(
                "waste_finance", finance, money_fields, ("municipality_code", "year")
            ),
            "corrections": _focus(
                data, "waste_corrections", ("year", "waste_code", "waste_name", "correction")
            ),
            "interpretation_boundary": INTERPRETATION_BOUNDARY,
        }
