"""What the caller asks the composition for, checked and in one form."""

import copy
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from municipal_framework import dependencies, housing_assumptions
from municipal_framework.domains import local_inputs
from municipal_framework.domains.base import Request, calculation
from municipal_framework.domains.demand_assumptions import normalize_population_targets
from municipal_framework.domains.finance_peers import requested_peers
from municipal_framework.run_values import display_path

SPATIAL_SETTINGS = (
    "grid_size_m",
    "grid_min_buildings",
    "grid_min_dwelling_coverage",
    "grid_family_threshold",
    "core_density_threshold",
    "dominant_settlement_share",
)
CACHES = (
    "spatial", "services", "commuting", "transport", "waste", "demography", "finance", "housing",
)  # fmt: skip
# Caches that the record of the invocation states.
RECORDED_CACHES = ("spatial", "services", "commuting", "transport", "waste")
# Options that the record repeats in their checked form.
RECORDED = frozenset(
    {
        "first",
        "through",
        "to",
        "assumptions",
        "snapshot",
        "planning_as_of",
        "spatial_settings",
        "capacity_demand_comparison",
    }
)
CAPACITY, DEMAND = "spatial-capacity", "housing-demand"


@dataclass(frozen=True)
class Arguments:
    """Everything the caller can set, with the names of the options of ``compose``."""

    query: str
    district: str | None = None
    domains: object = None
    runs_root: Path = Path("runs")
    out: Path = Path("runs/composition")
    to: int | None = None
    first: int | None = None
    through: int | None = None
    overrides: dict | None = None
    offline: bool = False
    refresh: bool = False
    execute_missing: bool = True
    assumptions: dict | None = None
    population_targets: object = None
    as_of: object = None
    cache: Path | None = None
    demography_cache: Path | None = None
    finance_cache: Path | None = None
    housing_cache: Path | None = None
    peers: str = "auto"
    peer_min: int | None = None
    peer_max: int | None = None
    snapshot: object = None
    planning_as_of: object = None
    plan_data: Path | None = None
    regulations: Path | None = None
    constraint_data: object = None
    capacity_assumptions: Path | None = None
    capacity_demand_comparison: bool = False
    spatial_cache: Path | None = None
    services_cache: Path | None = None
    commuting_cache: Path | None = None
    transport_cache: Path | None = None
    waste_cache: Path | None = None
    grid_size_m: float | None = None
    grid_min_buildings: int | None = None
    grid_min_dwelling_coverage: float | None = None
    grid_family_threshold: float | None = None
    core_density_threshold: float | None = None
    dominant_settlement_share: float | None = None

    @property
    def cache_root(self):
        return Path(".municipal-cache") if self.cache is None else Path(self.cache)

    def cache_of(self, name):
        own = getattr(self, f"{name}_cache")
        return self.cache_root / f"cz-{name}" if own is None else Path(own)


def _optional_path(value):
    return None if value is None else Path(value)


def _shown(path):
    return None if path is None else display_path(path)


def _paths(value):
    """One path or several as a list."""
    if value is None:
        return []
    return [Path(item) for item in ([value] if isinstance(value, (str, Path)) else value)]


def _year(value, label):
    try:
        return None if value is None else int(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"Requested {label} must be an integer year: {value!r}") from error


def _iso_date(value):
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value.isoformat()
    try:
        return date.fromisoformat(str(value).strip()).isoformat()
    except ValueError as error:
        raise ValueError(f"As-of date must be an ISO date YYYY-MM-DD: {value!r}") from error


def _years(arguments):
    target = _year(arguments.to, "horizon --to")
    first, through = _year(arguments.first, "--from"), _year(arguments.through, "--through")
    if first is not None and through is not None and first > through:
        raise ValueError("Requested --from year exceeds --through year")
    if target is not None and through is not None and target < through:
        raise ValueError("Requested horizon --to precedes requested --through observation year")
    return {"requested_to": target, "first": first, "through": through}


def _domains(arguments):
    """The requested domains; a comparison of capacity needs the housing demand as well."""
    domains = dependencies.normalize_domains(arguments.domains)
    if arguments.capacity_demand_comparison and CAPACITY in domains and DEMAND not in domains:
        return dependencies.normalize_domains([*domains, DEMAND])
    return domains


def _overrides(arguments):
    overrides = {}
    for name, path in (arguments.overrides or {}).items():
        kind = dependencies.normalize_domain_name(name)
        if kind not in dependencies.DOMAIN_CONTRACTS:
            raise ValueError(f"Unsupported explicit override domain: {name!r}")
        if path is not None:
            overrides[kind] = Path(path)
    return overrides


def _dates_and_inputs(arguments):
    planning_date = (
        arguments.as_of if arguments.planning_as_of is None else arguments.planning_as_of
    )
    as_of = _iso_date(arguments.as_of)
    return {
        "as_of": as_of,
        "requested_as_of": as_of,
        "normalized_population_targets": normalize_population_targets(arguments.population_targets),
        "planning_as_of": _iso_date(planning_date),
        "snapshot": _iso_date(arguments.snapshot),
        "requested_local_inputs": local_inputs.requested(
            arguments.plan_data, arguments.regulations, arguments.constraint_data
        ),
    }


def _capacity_assumptions(path, closure):
    """The scenarios of the capacity from a file, and what identifies them."""
    if path is None:
        return {"requested_capacity_assumptions": None, "capacity_assumptions_identity": None}
    if CAPACITY not in closure:
        raise ValueError(
            "Capacity assumptions were supplied but spatial-capacity is not required by "
            "requested domains"
        )
    load = calculation("spatial_capacity_workflow")._load_assumption_config
    scenario_version, scenarios, basis, inputs = load(path)
    assumptions = {"scenario_version": scenario_version, "scenarios": scenarios}

    def order(item):
        return tuple(item.get(name) or "" for name in ("role", "sha256", "suffix"))

    identity = {
        **assumptions,
        "local_inputs": sorted(inputs, key=order),
        "source_basis": basis,
    }
    return {
        "requested_capacity_assumptions": assumptions,
        "capacity_assumptions_identity": identity,
    }


def _options(arguments, domains, closure):
    """Everything that a domain can read about the request."""
    peers = {name: getattr(arguments, name) for name in ("peers", "peer_min", "peer_max")}
    settings = {name: getattr(arguments, name) for name in SPATIAL_SETTINGS}
    assumptions_path = _optional_path(arguments.capacity_assumptions)
    housing_assumptions.check_user_options(arguments.assumptions)
    return {
        **_dates_and_inputs(arguments),
        **_capacity_assumptions(assumptions_path, closure),
        "requested": set(domains),
        "closure": closure,
        "refresh": bool(arguments.refresh),
        "offline": bool(arguments.offline),
        "execute_missing": bool(arguments.execute_missing) and not arguments.offline,
        "assumptions": copy.deepcopy(arguments.assumptions or {}),
        "population_targets": copy.deepcopy(arguments.population_targets),
        **settings,
        "requested_spatial_settings": {
            name: value for name, value in settings.items() if value is not None
        },
        "capacity_assumptions_path": assumptions_path,
        "capacity_demand_comparison_requested": bool(arguments.capacity_demand_comparison)
        or {CAPACITY, DEMAND} <= set(domains),
        "plan_data": _optional_path(arguments.plan_data),
        "regulations": _optional_path(arguments.regulations),
        "constraint_data": _paths(arguments.constraint_data),
        **{f"{name}_cache": arguments.cache_of(name) for name in CACHES},
        **peers,
        "peer_request": requested_peers(peers),
    }


@dataclass(frozen=True)
class CompositionRequest:
    arguments: Arguments
    # The requested domains, these with everything they need, and the same in order of calculation.
    domains: tuple
    closure: tuple
    order: tuple
    overrides: dict
    options: dict

    @property
    def runs_root(self):
        return Path(self.arguments.runs_root)

    @property
    def out(self):
        return Path(self.arguments.out)

    @property
    def target_year(self):
        return self.options["requested_to"]

    def role(self, kind):
        return "requested" if kind in self.domains else "dependency"

    def to_domains(self, selected):
        """The request as a domain sees it, with the runs selected so far."""
        return Request(self.options, selected, self.target_year)

    def identity(self):
        """The options that can change the result."""
        options = self.options
        return copy.deepcopy(
            {
                "first": options["first"],
                "through": options["through"],
                "to": options["requested_to"],
                "as_of": options["as_of"],
                "peers": options["peer_request"],
                "assumptions": options["assumptions"],
                "population_targets": options["normalized_population_targets"],
                "snapshot": options["snapshot"],
                "planning_as_of": options["planning_as_of"],
                "spatial_settings": options["requested_spatial_settings"],
                "planning_local_inputs": options["requested_local_inputs"],
                "capacity_assumptions": options["capacity_assumptions_identity"],
                "capacity_demand_comparison": options["capacity_demand_comparison_requested"],
            }
        )

    def invocation(self):
        """How the composition was started; it does not identify the result."""
        arguments, options = self.arguments, self.options
        return {
            **{name: value for name, value in self.identity().items() if name in RECORDED},
            "query": arguments.query,
            "district": arguments.district,
            "domains": list(self.domains),
            "runs_root": display_path(self.runs_root),
            "out": display_path(self.out),
            "peers": arguments.peers,
            "peer_min": arguments.peer_min,
            "peer_max": arguments.peer_max,
            "overrides": {kind: display_path(path) for kind, path in self.overrides.items()},
            "offline": options["offline"],
            "execute_missing": bool(arguments.execute_missing),
            "as_of": None if arguments.as_of is None else str(arguments.as_of),
            "population_targets": copy.deepcopy(arguments.population_targets),
            "cache": display_path(arguments.cache_root),
            "plan_data": _shown(arguments.plan_data),
            "regulations": _shown(arguments.regulations),
            "constraint_data": [display_path(path) for path in options["constraint_data"]],
            "capacity_assumptions": _shown(options["capacity_assumptions_path"]),
            **{f"{name}_cache": display_path(options[f"{name}_cache"]) for name in RECORDED_CACHES},
        }


def read_request(arguments):
    """Check the arguments; ValueError says what the caller has to correct."""
    domains = _domains(arguments)
    closure = dependencies.dependency_closure(domains)
    order = dependencies.topological_order(closure)
    years, overrides = _years(arguments), _overrides(arguments)
    options = {**years, **_options(arguments, domains, closure)}
    return CompositionRequest(arguments, domains, closure, order, overrides, options)
