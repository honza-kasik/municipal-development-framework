"""Shared taxes by law; `rud.py` in the package calculates them."""

from datetime import date
from pathlib import Path

from municipal_framework.domains.base import calculation
from municipal_framework.domains.observed_years import HistoricalDomain
from municipal_framework.evidence_policy import gate_value, set_gated
from municipal_framework.run_candidates import read_csv, read_csv_optional
from municipal_framework.run_values import as_float, as_int, run_directory
from municipal_framework.status_rules import ACCEPTED_RUN_STATES, Check

FIRST_YEAR = 2024
# The first regulated year when a run does not say it.
EARLIEST_REGULATED_YEAR = 2023
REVENUE = "modelled_total_shared_tax_revenue_czk"
REVENUE_STATUS = "modelled_total_shared_tax_revenue_status"
OBSERVED_STATUSES = ("observed_shared_tax_revenue_status", "observed_total_tax_revenue_status")
# Main values of the latest period and the start of the identifier of their finding.
SHARE_FINDINGS = {
    "published_share_main_pct": "RUD-PUBLISHED-SHARE",
    "recomputed_share_main_pct": "RUD-STATUTORY-SHARE",
    REVENUE: "RUD-MODELLED-MAIN",
}
SUMMARY_FIELDS = ("request_first", "request_last", "verification_status")


def _recorded_request(candidate):
    return (candidate.get("identity") or {}).get("request") or {}


def _year(text):
    return as_int(str(text or "")[:4])


def _interval_years(start, end):
    first, last = _year(start), _year(end)
    return None if first is None or last is None else range(first, last + 1)


def _finding(start, period):
    return f"{start}-{period}" if period else None


def _aligned_period(candidate, demography):
    """The period whose population reference year is the first year of the fiscal scenarios."""
    find = calculation("fiscal_scenarios")._rud_aligned_period
    return find(candidate, demography["opening_year"] + 1)


def _latest_period(periods):
    def order(row):
        year = int(row.get("allocation_year") or 0)
        return year, row.get("period_end") or "", row.get("period_id") or ""

    return max(periods, key=order, default={})


class Rud(HistoricalDomain):
    kind = "rud"
    in_report = True
    result_limitations = (
        "additional_rud_revenue_is_not_net_municipal_fiscal_benefit",
        "future_legislation_is_conditional_assumption_not_guaranteed_law",
    )
    contract = {
        "analytical_contract_version": "1.0.0",
        "dependencies": (),
        "accepted_states": ACCEPTED_RUN_STATES,
        "description": (
            "Statutory tax-sharing shares, modelled revenue and verified legal periods."
        ),
    }
    workflow_module = "rud"
    distinct_files = frozenset({"periods.csv"})

    def summary(self, candidate):
        count = len(candidate.get("periods", []))
        return {
            **{key: candidate.get(key) for key in SUMMARY_FIELDS},
            "as_of_date": _recorded_request(candidate).get("as_of_date"),
            "latest_period": candidate.get("latest_period", {}).get("period_id"),
            "verified_period_count": count,
            "period_count": count,
        }

    def period(self, summary):
        return summary.get("request_first"), summary.get("request_last")

    def declared_window(self, candidate):
        request = _recorded_request(candidate)
        return as_int(request.get("first")), as_int(request.get("last"))

    def rank(self, candidate, request):
        period = candidate.get("baseline_period") or candidate.get("latest_period")
        if period is None:
            return 0, "", str(candidate.get("analytical_fingerprint"))
        return calculation("fiscal_scenarios")._rud_rank(candidate, period)

    def default_window(self):
        return FIRST_YEAR, date.today().year

    def earliest_year(self, candidate):
        regimes = (candidate.get("parameters") or {}).get("regimes", []) or []
        years = [as_int(item.get("allocation_year")) for item in regimes if isinstance(item, dict)]
        years = [year for year in years if year is not None]
        if years:
            return min(years)
        legal = (candidate.get("validation") or {}).get("configured_legal_coverage") or {}
        intervals = legal.get("coverage_intervals") if isinstance(legal, dict) else None
        if isinstance(intervals, list) and intervals:
            year = _year(intervals[0].get("start"))
            if year is not None:
                return year
        return EARLIEST_REGULATED_YEAR

    def partial_years(self, candidate):
        validation = candidate.get("validation") or {}
        keys = ("years_with_unverified_periods", "years_incomplete_by_as_of")
        return {int(year) for key in keys for year in validation.get(key) or []}

    def observed_years(self, candidate):
        validation = candidate.get("validation") or {}
        covered = {int(year) for year in validation.get("years_fully_covered") or []}
        covered |= self.partial_years(candidate)
        for interval in validation.get("coverage_intervals") or []:
            if isinstance(interval, dict):
                covered.update(_interval_years(interval.get("start"), interval.get("end")) or ())
        return sorted(covered or self._period_years(candidate))

    def _period_years(self, candidate):
        years = set()
        for row in read_csv_optional(candidate["result_dir"] / "periods.csv"):
            interval = _interval_years(row.get("period_start"), row.get("period_end"))
            allocation_year = as_int(row.get("allocation_year"))
            if interval is not None:
                years.update(interval)
            elif allocation_year is not None:
                years.add(allocation_year)
        return years

    def requested_scope(self, request):
        as_of = request.options.get("requested_as_of")
        return {**super().requested_scope(request), "as_of": as_of}

    def scope(self, candidate, request):
        scope = super().scope(candidate, request)
        requested, actual = scope.requested["as_of"], _recorded_request(candidate).get("as_of_date")
        scope.actual.update(as_of=actual, earliest_supported_year=self.earliest_year(candidate))
        if requested is not None and actual != requested:
            scope.issues.append("as_of_date_differs_from_requested")
        if "fiscal" in request.options["closure"]:
            opening = request.selected.get("demography", {}).get("opening_year", 0)
            years = candidate.get("period_reference_years") or {}
            scope.dependency_minimum = {
                "required_population_reference_year": opening + 1,
                "as_of": requested or actual,
                "purpose": "fiscal_statutory_baseline",
                "status": Check.SATISFIED if opening + 1 in years.values() else Check.NOT_SATISFIED,
            }
        return scope

    def mismatches(self, candidate, request):
        reasons = []
        if "fiscal" in request.options["closure"]:
            demography = request.selected.get("demography")
            if demography is None:
                reasons.append(
                    "RUD fiscal baseline requires a selected demography run with a verified "
                    "opening year"
                )
            elif _aligned_period(candidate, demography) is None:
                years = sorted(set(candidate.get("period_reference_years", {}).values()))
                reasons.append(
                    "RUD run has no verified period whose population reference year matches "
                    f"first fiscal year {demography['opening_year'] + 1} (available: {years})"
                )
        requested = request.options.get("requested_as_of")
        actual = _recorded_request(candidate).get("as_of_date")
        if requested is not None and actual != requested:
            reasons.append(
                f"RUD actual as_of_date {actual!r} differs from requested as_of {requested!r}"
            )
        return reasons

    def prepared(self, candidate, request):
        """Add the period that the fiscal scenarios start from."""
        if "fiscal" not in request.options["closure"]:
            return candidate
        period = _aligned_period(candidate, request.selected["demography"])
        return {**candidate, "baseline_period": period}

    def _requested_years(self, request):
        first, through = request.options.get("first"), request.options.get("through")
        this_year = date.today().year
        first = int(first) if first is not None else FIRST_YEAR
        last = int(through) if through is not None else this_year
        if "fiscal" in request.options["closure"]:
            first = max(first, FIRST_YEAR)
        if "fiscal" in request.options["closure"] and "demography" in request.selected:
            reference_year = request.selected["demography"]["opening_year"] + 1
            last = max(this_year, last, reference_year)
            if last > this_year:
                raise ValueError(
                    f"RUD statutory population reference year {reference_year} is later than "
                    f"current year {this_year}; fiscal scenarios require verified statutory periods"
                )
        last = min(last, this_year)
        return min(first, last), last

    def calculate(self, query, district, request, runs_root):
        first, last = self._requested_years(request)
        as_of = request.options.get("as_of") or date.today().isoformat()
        cache = Path(request.options["finance_cache"])
        out = run_directory(runs_root, self.kind, f"from-{first}-through-{last}-asof-{as_of}")
        self.workflow.run(
            query,
            district=district,
            first=first,
            last=last,
            out=out,
            cache=cache,
            offline=False,
            refresh=bool(request.options.get("refresh")),
            as_of=as_of,
        )
        return out, {"first": first, "last": last, "as_of": str(as_of), "cache": cache}

    def load(self, candidate):
        folder = candidate["result_dir"]
        return {
            "periods": read_csv(folder / "periods.csv"),
            "model_basis": read_csv(folder / "model_basis.csv"),
            "observed": read_csv_optional(folder / "observed_annual.csv"),
        }

    def _latest_highlight(self, policy, latest):
        """The latest period with its gated values, and the statuses of the values."""
        period = latest.get("period_id")
        highlight, statuses = {
            "period_id": period,
            "allocation_year": as_int(latest.get("allocation_year")),
            "period_start": latest.get("period_start"),
            "period_end": latest.get("period_end"),
            "regime_id": latest.get("regime_id"),
            "decree_number": latest.get("decree_number"),
            "population": as_float(latest.get("population")),
        }, {}
        for field, start in SHARE_FINDINGS.items():
            gate = gate_value(
                policy,
                self.kind,
                as_float(latest.get(field)),
                original_id=_finding(start, period),
                raw_status=latest.get(REVENUE_STATUS) if field == REVENUE else None,
            )
            set_gated(highlight, statuses, field, gate)
        revenue = statuses[REVENUE]
        highlight[REVENUE_STATUS] = (
            latest.get(REVENUE_STATUS) if revenue["usable"] else revenue["consumption_status"]
        )
        return highlight, statuses

    def highlights(self, policy, candidate, data, horizon, scope, selected):
        latest, statuses = self._latest_highlight(policy, _latest_period(data["periods"]))
        legal = (candidate.get("parameters") or {}).get("legal_framework") or {}
        return {
            "period_count": len(data["periods"]),
            "latest_period": latest,
            "legal_framework": legal.get("title") or legal.get("act") or legal.get("id"),
            "observed_annual_statuses": {
                str(row.get("year")): {key: row.get(key) for key in OBSERVED_STATUSES}
                for row in data["observed"]
            },
            "verification_status": candidate.get("verification_status"),
            "metric_status": statuses,
        }

    def indicators(self, highlights):
        latest = highlights.get("latest_period") or {}
        units = {"recomputed_share_main_pct": "percent", REVENUE: "CZK"}
        rows = [
            {
                "metric": field,
                "value": latest.get(field),
                "unit": unit,
                "year": latest.get("allocation_year"),
                "scenario": latest.get("period_id"),
                "reference_file": "periods.csv",
                "original_id": _finding(SHARE_FINDINGS[field], latest.get("period_id")),
                "metric_status_key": field,
            }
            for field, unit in units.items()
        ]
        rows[1]["status"] = latest.get(REVENUE_STATUS)
        return rows
