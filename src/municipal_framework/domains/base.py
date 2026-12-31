"""The questions that every domain answers for the composition.

The composition goes through the domains and asks.  It does not need to know what a domain
measures.  Checks between two domains belong to the composition, not to a domain.
"""

from dataclasses import dataclass, field
from importlib import import_module

NOT_A_DEPENDENCY = {
    "purpose": "not_a_dependency_of_another_requested_domain",
    "status": "not_applicable",
}


def effective_horizon(selected, requested_to):
    """The requested target year, limited by the selected demographic projection."""
    demography = selected.get("demography")
    if demography is None or not demography.get("projection_available", True):
        return None
    end_year = demography.get("end_year")
    if end_year is None:
        return None
    return min(int(requested_to), end_year) if requested_to is not None else end_year


@dataclass(frozen=True)
class Request:
    """What the caller of the composition asked for and which runs are already selected."""

    options: dict
    selected: dict
    requested_to: int | None = None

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


class Domain:
    """One domain.  A subclass answers with its own content; the defaults mean "nothing to add"."""

    kind: str
    contract: dict
    workflow_module: str
    # Output files that together identify a run of this domain.
    distinct_files: frozenset
    # Issues that another run of the domain cannot remove.
    permanent_issues = frozenset()

    @property
    def workflow(self):
        """The module that calculates the domain.

        It is imported when needed, because the calculations look for runs of other domains.
        """
        return import_module(f"municipal_framework.{self.workflow_module}")

    # The finished run

    def validate(self, run_dir, checkpoint, result_dir, files):
        """Return the checked run, or raise ValueError when it cannot be used."""
        raise NotImplementedError

    def recorded_dependencies(self, parameters):
        """Fingerprints of the runs this run was calculated from, by domain."""
        return {}

    def summary(self, candidate):
        """The main facts about the coverage of the run."""
        raise NotImplementedError

    def period(self, summary):
        """The first and the last year of the results."""
        raise NotImplementedError

    def declared_window(self, candidate):
        """The observed years the run was asked for, when it has such a request."""
        return None, None

    # The run against the request

    def requested_scope(self, request):
        """The part of the request that concerns this domain."""
        raise NotImplementedError

    def scope(self, candidate, request):
        """Compare what was requested with what the run covers."""
        raise NotImplementedError

    def mismatches(self, candidate, request):
        """Reasons why the run does not fit the request and the selected runs."""
        raise NotImplementedError

    def calculate(self, query, district, request, runs_root):
        """Calculate the domain for the request; return its directory and the used options."""
        raise NotImplementedError

    # The content

    def load(self, candidate):
        """Read the tables that the main values come from."""
        raise NotImplementedError

    def highlights(self, policy, candidate, data, horizon):
        """The main values, each with its status and evidence."""
        raise NotImplementedError

    def source_objects(self, candidate):
        """Checksums of source files that the run lists apart from its source records."""
        return {}

    def findings(self, candidate, findings, horizon, default_source_ids):
        """The findings of the run with those that the target year requires."""
        return findings

    def complete_finding(self, finding, candidate):
        """Add what the composition needs to know about one finding, in place."""

    def is_beyond_horizon(self, finding):
        """Whether the finding depends on the target year, so later years do not count."""
        return False

    def indicators(self, highlights):
        """Rows of the table of integrated indicators."""
        return []
