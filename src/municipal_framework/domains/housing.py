"""Housing stock and construction so far; `housing.py` in the package calculates them."""

import json
from datetime import date
from pathlib import Path

from municipal_framework import status_rules
from municipal_framework.domains.base import calculation
from municipal_framework.domains.observed_years import HistoricalDomain
from municipal_framework.evidence_policy import gate_value, status_entry
from municipal_framework.run_candidates import read_csv, read_csv_optional
from municipal_framework.run_values import as_float, as_int, is_true, run_directory
from municipal_framework.status_rules import ACCEPTED_RUN_STATES, Check, Metric, RunState, Value

FIRST_YEAR = 2010
EARLIEST_YEAR = 2000
LAST_PUBLISHED_YEAR = 2025
CENSUS_YEAR = 2021
OBSERVED = {Metric.VERIFIED, Value.LIMITED, Value.OBSERVED}
# Occupancy in the census of dwellings: the name in the highlights and the category code.
OCCUPANCY = {"total": "", "occupied": "1", "unoccupied": "52"}
INTERPRETATION_BOUNDARY = (
    "historical housing stock and construction are observed census/MOS/BVZ statistics; "
    "building age is contextual and unoccupied dwellings are not automatically available"
)


def _own_rows(candidate, rows):
    """The rows of the municipality itself, without the compared ones."""
    code = str(candidate["municipality"]["code"])
    return [row for row in rows if str(row.get("municipality_code")) == code]


def _json_object(text):
    try:
        return json.loads(text or "{}")
    except ValueError:
        return {}


def _occupancy_finding(policy, category):
    """The finding with the number of dwellings; the one from the general table is preferred."""

    def matches(finding):
        codes = finding.get("dimension_codes") or {}
        return (
            finding.get("domain") == "housing"
            and finding.get("field") == "dwelling_occupancy"
            and isinstance(codes, dict)
            and str(codes.get("category", "")) == category
        )

    def is_general(finding):
        sources = [str(source) for source in finding.get("source_ids") or []]
        return any(
            source.startswith("sldb21_byty_obydlenost") and "druhdomu" not in source
            for source in sources
        )

    found = [finding for finding in policy["by_key"].values() if matches(finding)]
    found = [finding for finding in found if is_general(finding)] or found
    return next((item for item in found if item.get("usable")), found[0] if found else {})


def _dwellings(policy, rows):
    """Dwellings in the census by category, and the status of each number."""
    values, statuses = {}, {}
    for row in rows:
        if row.get("metric") != "dwelling_occupancy":
            continue
        category = str(_json_object(row.get("dimension_codes")).get("category", ""))
        raw_status = row.get("status")
        consumption, _display, error = status_rules.classify_and_report(
            policy["unclassified"], "housing", f"dwelling_occupancy:{category}", raw_status
        )
        usable = status_rules.is_usable(consumption)
        if error or not usable:
            statuses[category] = {
                "status": Value.UNAVAILABLE if usable else consumption,
                "usable": False,
                "reason": error or "metric_status_not_usable",
            }
        elif category not in values:
            gate = gate_value(
                policy,
                "housing",
                as_float(row.get("value")),
                original_id=_occupancy_finding(policy, category).get("original_id"),
                raw_status=raw_status,
            )
            values[category], statuses[category] = gate["value"], status_entry(gate)
    return values, statuses


def _houses(policy, rows):
    """All houses in the census and the status of the number."""
    for row in rows:
        dimensions = _json_object(row.get("dimensions"))
        if (
            row.get("metric") == "house_occupancy_by_building_type"
            and dimensions.get("building_type") == dimensions.get("occupancy") == "total"
        ):
            value = as_float(row.get("value"))
            gate = gate_value(policy, "housing", value, raw_status=row.get("status"))
            return gate["value"], status_entry(gate)
    return None, {}


def _earlier_censuses(policy, rows):
    values = {}
    for row in rows:
        consumption, display, error = status_rules.classify_and_report(
            policy["unclassified"], "housing", row.get("indicator"), row.get("status")
        )
        if not error and status_rules.is_usable(consumption):
            values[f"{row.get('indicator')}_{row.get('census_year')}"] = {
                "value": as_float(row.get("value")),
                "reference_date": row.get("reference_date"),
                "definition": row.get("definition"),
                "status": display or consumption,
            }
    return values


def _comparable_population(by_year):
    """Population by year, and the years where a change of territory prevents a comparison."""
    population, skipped = {}, {}
    for year, row in by_year.items():
        status = row.get("population_status") or row.get("status")
        value = as_float(row.get("population"))
        if value is None or status not in OBSERVED or row.get("status") == Value.REJECTED:
            continue
        if is_true(row.get("territorial_break")):
            skipped[year] = "territorial_break_reference_not_comparable"
        else:
            population[year] = value
    return population, skipped


class Housing(HistoricalDomain):
    kind = "housing"
    in_report = True
    # It needs only observed years, so both runs may differ in their projections.
    other_input_run = "reconciled_by_same_date_population_overlap_not_identical_run"
    contract = {
        "analytical_contract_version": "1.0.0",
        "dependencies": ("demography",),
        "accepted_states": ACCEPTED_RUN_STATES,
        "description": "Historical housing construction, Census stock and residential development.",
    }
    workflow_module = "housing"
    distinct_files = frozenset({"annual_construction.csv"})

    def validate(self, run_dir, checkpoint, result_dir, files):
        return calculation("housing_demand")._validate_housing_candidate(run_dir)

    def summary(self, candidate):
        return {key: candidate.get(key) for key in ("first_year", "last_year")}

    def period(self, summary):
        return summary.get("first_year"), summary.get("last_year")

    def declared_window(self, candidate):
        return as_int(candidate.get("first_year")), as_int(candidate.get("last_year"))

    def rank(self, candidate, request):
        overlap = candidate.get("coverage_compatibility") or {}
        break_lists = ("bridge_territorial_break_years", "bridge_method_break_years")
        return (
            1 if overlap.get("status") == Check.CONSISTENT else 0,
            1 if candidate["state"] == RunState.COMPLETE else 0,
            -sum(len(overlap.get(name) or []) for name in break_lists),
            candidate["last_year"],
            str(candidate["fingerprint"]),
        )

    def default_window(self):
        return FIRST_YEAR, min(date.today().year - 1, LAST_PUBLISHED_YEAR)

    def earliest_year(self, candidate):
        return EARLIEST_YEAR

    def observed_years(self, candidate):
        rows = read_csv_optional(candidate["result_dir"] / "annual_construction.csv")
        return sorted(
            {
                year
                for row in _own_rows(candidate, rows)
                if (year := as_int(row.get("year"))) is not None
                and status_rules.row_usable(row.get("status"))
                and not OBSERVED.isdisjoint(
                    (row.get("population_status"), row.get("completion_status"))
                )
            }
        )

    def scope(self, candidate, request):
        scope = super().scope(candidate, request)
        if "housing-demand" in request.options["closure"]:
            opening = request.selected.get("demography", {}).get("opening_year")
            satisfied = candidate.get("first_year", 9999) <= CENSUS_YEAR and (
                opening is None or candidate.get("last_year", -1) >= opening
            )
            scope.dependency_minimum = {
                "required_first_year_max": CENSUS_YEAR,
                "required_last_year_min": opening,
                "purpose": "housing_demand_census_opening_bridge",
                "status": Check.SATISFIED if satisfied else Check.NOT_SATISFIED,
            }
        return scope

    def _overlap(self, candidate, demography):
        """Compare the population and the years since the census with the demography run."""
        compare = calculation("housing_demand")._housing_demography_compatibility
        code, opening = demography["municipality"]["code"], demography["opening_year"]
        return compare(candidate, demography, code, opening)

    def mismatches(self, candidate, request):
        demography = request.selected.get("demography")
        if demography is None:
            return ["housing requires a selected demography run"]
        reasons = []
        if candidate["first_year"] > CENSUS_YEAR:
            reasons.append(
                f"housing window starts in {candidate['first_year']} after census {CENSUS_YEAR}"
            )
        if candidate["last_year"] < demography["opening_year"]:
            reasons.append(
                f"housing available years end in {candidate['last_year']} before "
                f"demography opening year {demography['opening_year']}"
            )
        overlap = self._overlap(candidate, demography)
        if overlap["bridge_missing_years"]:
            reasons.append(
                "missing or rejected required opening-bridge completion years: "
                + ",".join(map(str, overlap["bridge_missing_years"]))
            )
        if overlap["status"] == Check.MISMATCH:
            reasons.append(
                "same-date annual population differs from selected demography run: "
                + "; ".join(
                    f"{item['year']}:{item['housing_population']}!="
                    f"{item['demography_population']}"
                    for item in overlap["mismatches"][:5]
                )
            )
        return reasons

    def prepared(self, candidate, request):
        """Add the comparison with the selected demography run."""
        overlap = self._overlap(candidate, request.selected["demography"])
        return {**candidate, "coverage_compatibility": overlap}

    def calculate(self, query, district, request, runs_root):
        options = request.options
        first, through = options.get("first"), options.get("through")
        first = int(first) if first is not None else FIRST_YEAR
        last = max(request.selected["demography"]["opening_year"], int(through) if through else 0)
        caches = {
            "cache": Path(options["housing_cache"]),
            "demography_cache": Path(options["demography_cache"]),
        }
        out = run_directory(runs_root, self.kind, f"from-{first}-through-{last}")
        self.workflow.run(
            query,
            district=district,
            first=first,
            through=last,
            out=out,
            **caches,
            offline=False,
            refresh=bool(options.get("refresh")),
        )
        return out, {"first": first, "through": last, **caches}

    def load(self, candidate):
        rows = _own_rows(candidate, read_csv(candidate["result_dir"] / "annual_construction.csv"))
        rows = [(year, row) for row in rows if (year := as_int(row.get("year"))) is not None]
        by_year = dict(rows)
        population, skipped = _comparable_population(by_year)

        def years_with(flag):
            return sorted({year for year, row in rows if is_true(row.get(flag))})

        return {
            "by_year": by_year,
            "population": population,
            "skipped": skipped,
            "method_break_years": years_with("housing_method_break"),
            "territorial_break_years": years_with("territorial_break"),
        }

    def highlights(self, policy, candidate, data, horizon, scope, selected):
        def table(name):
            return _own_rows(candidate, read_csv_optional(candidate["result_dir"] / f"{name}.csv"))

        dwellings, statuses = _dwellings(policy, table("census_dwellings"))
        houses, houses_status = _houses(policy, table("census_buildings"))
        earlier = _earlier_censuses(policy, table("historical_census"))
        year = max(data["by_year"], default=None)
        latest = data["by_year"].get(year, {})
        completed = gate_value(
            policy,
            self.kind,
            as_float(latest.get("completed_dwellings")),
            original_id=_completed_finding(year),
            raw_status=latest.get("completion_status"),
        )
        return {
            **{
                f"census_2021_dwellings_{name}": dwellings.get(code)
                for name, code in OCCUPANCY.items()
            },
            "census_2021_houses_total": houses,
            "census_reference_date": "2021-03-26",
            "historical_census": earlier,
            "latest_annual_construction_year": year,
            "latest_annual_completed_dwellings": completed["value"],
            "latest_annual_completion_status": completed["status"],
            "housing_method_break_years": data["method_break_years"],
            "territorial_break_years": data["territorial_break_years"],
            "validation_issue_count": len((candidate.get("validation") or {}).get("issues") or []),
            "metric_status": {
                **{
                    f"census_dwellings_{name}": statuses.get(code, {})
                    for name, code in OCCUPANCY.items()
                },
                "census_houses_total": houses_status,
                "latest_annual_completed_dwellings": status_entry(completed),
            },
            "interpretation_boundary": INTERPRETATION_BOUNDARY,
        }

    def indicators(self, highlights):
        rows = [
            {
                "metric": f"census_dwellings_{name}",
                "value": highlights.get(f"census_2021_dwellings_{name}"),
                "year": CENSUS_YEAR,
                "reference_file": "census_dwellings.csv",
            }
            for name in OCCUPANCY
        ]
        year = highlights.get("latest_annual_construction_year")
        metric = "latest_annual_completed_dwellings"
        rows.append(
            {
                "metric": metric,
                "value": highlights.get(metric),
                "year": year,
                "reference_file": "annual_construction.csv",
                "original_id": _completed_finding(year),
            }
        )
        return [{**row, "unit": "dwellings", "metric_status_key": row["metric"]} for row in rows]


def _completed_finding(year):
    return None if year is None else f"HOUSING-ANNUAL-COMPLETED_DWELLINGS-{year}"
