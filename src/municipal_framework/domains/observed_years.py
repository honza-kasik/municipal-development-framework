"""Shared by the domains with a history: which observed years were requested and covered."""

from municipal_framework.domains.base import Domain, Scope, calculation
from municipal_framework.run_values import years_between


def observation_window(options, declared, default):
    """The requested first and last year and where they come from.

    An explicit request wins, then the request that the run declares, then the default.
    """
    explicit = options.get("first"), options.get("through")
    given = tuple(
        own if own is not None else usual for own, usual in zip(declared, default, strict=True)
    )
    if explicit != (None, None):
        first, through = (
            year if year is not None else other
            for year, other in zip(explicit, given, strict=True)
        )
        basis = "explicit_composition_options"
    else:
        first, through = given
        basis = (
            "selected_run_declared_request" if declared[0] is not None else "domain_default_window"
        )
    return {"first": first, "through": through, "basis": basis}


def year_coverage(requested, supported, actual):
    """Which of the requested years that the data can have are in the run."""
    return {
        "requested_years": requested,
        "supported_requested_years": supported,
        "covered_years": [year for year in supported if year in actual],
        "omitted_requested_years": [year for year in supported if year not in actual],
        "extra_actual_years": [year for year in actual if year not in requested],
    }


def history_coverage(window, actual, earliest, partial=()):
    """The coverage of a requested window by data that start in the earliest year."""
    requested = years_between(window["first"], window["through"])
    supported = [year for year in requested if year >= earliest]
    coverage = year_coverage(requested, supported, actual)
    covered = coverage["covered_years"]
    return {
        **coverage,
        "unsupported_requested_years": [year for year in requested if year < earliest],
        "partially_covered_years": sorted({year for year in partial if year in covered}),
    }


class HistoricalDomain(Domain):
    """A domain whose results are observed years.  A subclass says which years it has."""

    def validate(self, run_dir, checkpoint, result_dir, files):
        """The fiscal scenarios read runs with a history, so they also check them."""
        candidate = calculation("fiscal_scenarios")._validate_candidate(run_dir)
        if candidate["kind"] != self.kind:
            raise ValueError(f"Run contract kind differs from detected kind: {run_dir}")
        return candidate

    def default_window(self):
        """The first and the last year when nobody asks for others."""
        raise NotImplementedError

    def earliest_year(self, candidate):
        """The first year for which the data can exist."""
        raise NotImplementedError

    def observed_years(self, candidate):
        """The years with a usable value in the run, in ascending order."""
        raise NotImplementedError

    def partial_years(self, candidate):
        """Observed years that are not complete."""
        return ()

    def requested_scope(self, request):
        window = observation_window(request.options, (None, None), self.default_window())
        return {"observation_window": window}

    def scope(self, candidate, request):
        declared = self.declared_window(candidate)
        window = observation_window(request.options, declared, self.default_window())
        actual = self.observed_years(candidate)
        return Scope(
            requested={**self.requested_scope(request), "observation_window": window},
            actual={"observation_years": actual},
            actual_years=actual,
            coverage=history_coverage(
                window, actual, self.earliest_year(candidate), self.partial_years(candidate)
            ),
        )
