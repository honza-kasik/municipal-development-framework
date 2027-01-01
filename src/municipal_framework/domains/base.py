"""The questions that every domain answers for the composition.

The composition goes through the domains and asks.  It does not need to know what a domain
measures.  Checks between two domains belong to the composition, not to a domain.
"""

from dataclasses import dataclass, field
from importlib import import_module

from municipal_framework.evidence_policy import BEYOND_HORIZON
from municipal_framework.run_candidates import (
    fallback_dependencies,
    read_csv_optional,
    validate_standalone,
)
from municipal_framework.run_values import as_int
from municipal_framework.status_rules import Check, RunState

NOT_A_DEPENDENCY = {
    "purpose": "not_a_dependency_of_another_requested_domain",
    "status": Check.NOT_APPLICABLE,
}

BEYOND_TARGET_YEAR = (
    BEYOND_HORIZON,
    "Upstream scenario finding refers to a horizon beyond the effective composition horizon; "
    "retained only as labelled upstream source scope diagnostic and not usable in composition "
    "evidence.",
)


def record_entries(record):
    """The items of a record that are records themselves; none when it is not a record."""
    items = record.items() if isinstance(record, dict) else ()
    return {name: item for name, item in items if isinstance(item, dict)}


def own_references(kind, prefix, values):
    """Identifiers of findings under the names that the composition gives them."""
    return [f"{kind}:{value}" if str(value).startswith(prefix) else value for value in values]


def calculation(name):
    """A module that calculates a domain.

    It is imported when needed, because the calculations look for runs of other domains.
    """
    return import_module(f"municipal_framework.{name}")


def rank_by_state(candidate):
    """Prefer a complete run; the fingerprint makes the choice repeatable."""
    complete = 1 if candidate["state"] == RunState.COMPLETE else 0
    return complete, str(candidate.get("analytical_fingerprint"))


def year_issues(coverage):
    """Issues that follow from the years missing in the coverage."""
    issues = {
        "omitted_requested_years": "omitted_requested_observation_years",
        "unsupported_requested_years": "unsupported_requested_years_before_domain_coverage",
        "partially_covered_years": "partially_covered_or_incomplete_requested_years",
    }
    return [issue for key, issue in issues.items() if coverage.get(key)]


def effective_horizon(selected, requested_to):
    """The requested target year, limited by the selected demographic projection."""
    demography = selected.get("demography")
    if demography is None or not demography.get("projection_available", True):
        return None
    end_year = demography.get("end_year")
    if end_year is None:
        return None
    return min(int(requested_to), end_year) if requested_to is not None else end_year


def indicator_status(entry):
    """The part of a value's status that the table of integrated indicators repeats."""
    return {name: (entry or {}).get(name) for name in ("status", "consumption_status", "usable")}


@dataclass(frozen=True)
class Request:
    """What the caller of the composition asked for and which runs are already selected."""

    options: dict
    selected: dict
    requested_to: int | None = None

    def is_requested(self, kind):
        """Whether the caller asked for the domain, not only another domain needs it."""
        return kind in self.options.get("requested", ())

    @property
    def effective_horizon(self):
        return effective_horizon(self.selected, self.requested_to)


@dataclass
class Scope:
    """What a run covers of the request.  An issue means that something is missing."""

    requested: dict = field(default_factory=dict)
    actual: dict = field(default_factory=dict)
    coverage: dict = field(default_factory=dict)
    issues: list = field(default_factory=list)
    actual_years: list = field(default_factory=list)
    dependency_minimum: dict = field(default_factory=lambda: dict(NOT_A_DEPENDENCY))
    composition: dict | None = None
    # Further statements about the scope as a whole.
    notes: dict = field(default_factory=dict)

    def every_issue(self):
        return sorted({*self.issues, *year_issues(self.coverage)})

    @classmethod
    def of_independent_domain(cls, purpose):
        """The scope of a domain that no request narrows and no other domain needs."""
        return cls(dependency_minimum={"purpose": purpose, "status": Check.NOT_APPLICABLE})


class Domain:
    """One domain.  A subclass answers what differs from an independent domain without options."""

    kind: str
    contract: dict
    workflow_module: str
    # Output files that together identify a run of this domain.
    distinct_files: frozenset
    # Tables, without the suffix, that the main values come from.
    tables = ()
    # What the summary says besides the dates and the missing sources.
    summary_fields = ()
    # Whether a finding without a status cannot be used.
    findings_need_status = True
    # What it means when the run was made from another run than the selected one.
    other_input_run = "recorded_dependency_mismatch_requires_validation_failure"
    # Whether the text report describes the domain, in the template named after it.
    in_report = False
    # What the results of the domain do not say, repeated among the limitations of the whole.
    result_limitations = ()
    # Whether the list of sources names those that were refused.
    lists_refused_sources = False
    # Issues that another run of the domain cannot remove.
    permanent_issues = frozenset()

    @property
    def workflow(self):
        """The module that calculates the domain."""
        return calculation(self.workflow_module)

    # The finished run

    def identifies(self, names, result_dir):
        """Whether a run with these files is a run of this domain."""
        return self.distinct_files <= names

    def validate(self, run_dir, checkpoint, result_dir, files):
        """Return the checked run, or raise ValueError when it cannot be used."""
        outputs = self.workflow.ANALYTICAL_OUTPUT_FILES
        return validate_standalone(
            self.kind, outputs, self.contract, run_dir, checkpoint, result_dir, files
        )

    def recorded_dependencies(self, parameters):
        """Fingerprints of the runs this run was calculated from, by domain."""
        return {}

    def recorded_in_files(self, result_dir):
        """The same fingerprints from the other records, when the parameters lack them."""
        return fallback_dependencies(result_dir)

    def input_runs(self, parameters, result_dir):
        """The same fingerprints from whichever record of the run has them."""
        return self.recorded_dependencies(parameters) or self.recorded_in_files(result_dir)

    def summary(self, candidate):
        """The main facts about the coverage of the run."""
        return {
            "reference_dates": candidate.get("reference_dates") or {},
            "unavailable_sources": candidate.get("unavailable_sources") or [],
            **{key: candidate.get(key) for key in self.summary_fields},
        }

    def period(self, summary):
        """The first and the last year of the results."""
        raise NotImplementedError

    def declared_window(self, candidate):
        """The observed years the run was asked for, when it has such a request."""
        return None, None

    def rank(self, candidate, request):
        """Order among runs that fit the request equally well; the highest is used."""
        return rank_by_state(candidate)

    # The run against the request

    def requested_scope(self, request):
        """The part of the request that concerns this domain."""
        return {}

    def scope(self, candidate, request):
        """Compare what was requested with what the run covers."""
        raise NotImplementedError

    def mismatches(self, candidate, request):
        """Reasons why the run does not fit the request and the selected runs."""
        return []

    def obstacle(self, request):
        """Why the domain cannot be calculated for the request, when no finished run fits."""
        return None

    def prepared(self, candidate, request):
        """The accepted run with what later steps need to know about the selected runs."""
        return candidate

    def calculate(self, query, district, request, runs_root):
        """Calculate the domain for the request; return its directory and the used options."""
        raise NotImplementedError

    # The content

    def load(self, candidate):
        """Read the tables that the main values come from."""
        folder = candidate["result_dir"]
        return {name: read_csv_optional(folder / f"{name}.csv") for name in self.tables}

    def clip(self, data, horizon):
        """The loaded tables without the years after the target year."""
        return data

    def highlights(self, policy, candidate, data, horizon, scope, selected):
        """The main values, each with its status and evidence.

        The scope is the comparison of the request with the run, as the composition keeps it.
        The selected runs of the other domains are there for values that compare with them.
        """
        raise NotImplementedError

    def scenario_columns(self, policy, candidate, data, horizon, selected):
        """A function that returns the values for a demographic scenario in the target year."""
        return lambda scenario: {}

    def source_records(self, candidate):
        """What the run recorded about its source files, by their name in the run."""
        return record_entries(record_entries(candidate.get("sources")).get("verified_objects"))

    def input_markers(self, candidate):
        """Input runs that stand among the sources: their name there, domain and record."""
        return {}

    def source_objects(self, candidate):
        """Checksums of source files that the run lists apart from its source records."""
        return {}

    def findings(self, candidate, findings, horizon, default_source_ids):
        """The findings of the run with those that the target year requires."""
        return findings

    def complete_finding(self, finding, candidate):
        """Add what the composition needs to know about one finding, in place."""

    def exclusion(self, candidate, selected, horizon):
        """A function that says why a finding is outside the composition, or returns None.

        The reason is a status and its explanation.
        """
        def excluded(finding):
            year = as_int(finding.get("year"))
            later = None not in (year, horizon) and year > horizon
            return BEYOND_TARGET_YEAR if later and self.is_beyond_horizon(finding) else None

        return excluded

    def source_row_status(self, candidate):
        """A function that returns the status of the table row behind a finding, if known."""
        return lambda finding: None

    def is_beyond_horizon(self, finding):
        """Whether the finding depends on the target year, so later years do not count."""
        return False

    def unavailable_areas(self, data, scope):
        """Parts of the result that cannot be used, each with the reason."""
        return []

    def summary_columns(self, candidate, highlight):
        """Columns of the summary table that only this domain has."""
        return {}

    def report_facts(self, highlight, scope):
        """What the template of the text report needs besides the main values."""
        return {}

    def indicators(self, highlights):
        """Rows of the table of integrated indicators."""
        return []
