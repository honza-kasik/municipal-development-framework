"""Shared by the domains that calculate scenarios from other runs up to a target year."""

from municipal_framework import run_candidates, status_rules
from municipal_framework.domains.base import Domain, Scope
from municipal_framework.run_values import as_int


def is_usable_row(row):
    """Whether the status of a scenario row allows its values to be used."""
    consumption, _display, error = status_rules.classify_metric(
        row.get("status"), default_consumption="conditional"
    )
    return not error and status_rules.is_usable(consumption)


def _until(items, year_of, horizon):
    return [item for item in items if (year_of(item) or 0) <= horizon]


class ScenarioDomain(Domain):
    """A domain calculated for scenarios.  A longer run can serve an earlier target year."""

    # The runs it is calculated from, in words.
    needed_runs: str
    # Its last year: the key in the run, the words for messages and the column of the summary.
    last_year_key: str
    last_year_label: str
    last_year_column: str
    # Loaded values that carry the year in their key, and summaries by scenario.
    tables_by_year = ()
    summaries_by_scenario = ()

    def checked_run(self, run_dir, checkpoint, result_dir, files):
        """The checked run with the fingerprints of the runs it was calculated from."""
        outputs = self.workflow.ANALYTICAL_OUTPUT_FILES
        candidate = run_candidates.checked_run(
            self.kind, outputs, self.contract, run_dir, checkpoint, result_dir, files
        )
        recorded = self._recorded(candidate["parameters"], result_dir)
        missing = set(self.contract["dependencies"]) - set(recorded)
        if missing:
            raise ValueError(f"{self.kind} run lacks dependency identity for {sorted(missing)}")
        candidate["dependencies_recorded"] = recorded
        return candidate

    def _recorded(self, parameters, result_dir):
        recorded = self.recorded_dependencies(parameters)
        return recorded or run_candidates.fallback_dependencies(result_dir)

    def requested_scope(self, request):
        return {"horizon": request.requested_to}

    def scope(self, candidate, request):
        horizon, upstream = request.effective_horizon, candidate.get(self.last_year_key)
        requested = request.requested_to is not None
        longer = bool(horizon is not None and upstream is not None and upstream > horizon)
        differs = horizon is not None and upstream != horizon
        return Scope(
            requested=self.requested_scope(request),
            actual={
                "horizon": upstream,
                "clipped_to_requested_horizon": longer,
                "upstream_horizon": upstream,
            },
            issues=["effective_horizon_mismatch"] if differs and not (longer and requested) else [],
            composition={
                "requested_to": request.requested_to,
                "effective_horizon": horizon,
                "upstream_selected_horizon": upstream,
                "clipped_to_requested_horizon": longer,
                "scope_basis": "requested_horizon" if requested else "upstream_selected_horizon",
            },
        )

    def mismatches(self, candidate, request):
        selected, names = request.selected, self.contract["dependencies"]
        if not all(name in selected for name in names):
            return [f"{self.kind} requires selected {self.needed_runs} runs"]
        recorded = self._recorded(candidate.get("parameters") or {}, candidate.get("result_dir"))
        reasons = [
            f"{self.kind} recorded dependency {name} fingerprint {recorded.get(name)!r} differs "
            f"from selected {selected[name]['fingerprint']}"
            for name in names
            if recorded.get(name) != selected[name]["fingerprint"]
        ]
        demography = selected["demography"]
        if not demography.get("projection_available", True):
            reasons.append(
                f"{self.kind} requires a validated demography projection run, "
                "not history-only demography"
            )
        reasons += self.opening_mismatches(candidate, demography)
        last, expected = candidate[self.last_year_key], request.effective_horizon
        label = f"{self.kind} {self.last_year_label} {last}"
        if request.requested_to is None and last != expected:
            reasons.append(f"{label} differs from effective horizon {expected}")
        elif request.requested_to is not None and last < expected:
            reasons.append(f"{label} precedes requested effective horizon {expected}")
        return reasons

    def opening_mismatches(self, candidate, demography):
        """Reasons why the run does not start where the demographic projection starts."""
        raise NotImplementedError

    def clip(self, data, horizon):
        data["annual"] = _until(data["annual"], lambda row: as_int(row.get("year")), horizon)
        for name in self.tables_by_year:
            data[name] = {key: value for key, value in data[name].items() if key[1] <= horizon}

        def last_year(row):
            return as_int(row.get(self.last_year_column))

        data["horizon"] = _until(data["horizon"], last_year, horizon)
        for name in self.summaries_by_scenario:
            data[name] = dict(_until(data[name].items(), lambda item: last_year(item[1]), horizon))
        return data
