"""The text report of the composition.

The text is in ``templates/report``: one template for the whole and one for each described domain.
This module prepares the values that need more than their formatting.
"""

import json
from collections import Counter
from html import escape

from jinja2 import ChainableUndefined, Environment, PackageLoader
from jinja2.exceptions import UndefinedError
from jinja2.utils import missing

from municipal_framework.composition_sources import in_order
from municipal_framework.domains import DOMAINS
from municipal_framework.domains.spatial_runs import SPATIAL_DOMAINS
from municipal_framework.run_values import as_float, json_ready
from municipal_framework.status_rules import Check, Consumption

# Main values kept as lists of scenarios, each with its own status.
SCENARIO_LISTS = ("horizon_summary", "reference_profile_horizon_summary")
# Main values with their statuses in a separate item, and how the report names them.
STATUS_ITEMS = {"metric_status": "", "baseline_observed_status": "baseline."}


def _number(value, decimals=0):
    number = as_float(value)
    return "—" if number is None else f"{number:,.{decimals}f}".replace(",", " ")


def _json(value, **options):
    return json.dumps(json_ready(value), ensure_ascii=False, **options)


class _Absent(ChainableUndefined):
    """A value that a run does not have; it behaves like None and does not stop the composition.

    A name that this module does not pass to the template is a mistake and fails.
    """

    __slots__ = ()

    def __init__(self, hint=None, obj=missing, name=None, exc=UndefinedError):
        super().__init__(hint, obj, name, exc)
        if obj is missing:
            self._fail_with_undefined_error()

    def __str__(self):
        return "None"

    def __eq__(self, other):
        return other is None or isinstance(other, _Absent)

    __hash__ = ChainableUndefined.__hash__


def _environment():
    """The templates write Markdown, so only the values marked in them are escaped."""
    environment = Environment(
        loader=PackageLoader("municipal_framework", "templates/report"),
        autoescape=False,
        undefined=_Absent,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )
    environment.filters.update(
        number=_number,
        text=lambda value: escape(str(value)),
        oneline=lambda value: " ".join(str(value).split()),
    )
    return environment


TEMPLATES = _environment()


def _years(label):
    return lambda years: f"{label}{','.join(map(str, years))}"


def _labelled(label):
    return lambda value: f"{label} {value}"


def _window(window):
    return f"roky {window.get('first')}–{window.get('through')} ({window.get('basis')})"


def _peers(peers):
    mode = (peers.get("requested") or {}).get("mode")
    actual, status = peers.get("actual_mode"), peers.get("status")
    return f"vrstevníci: požadováno={mode}, skutečně={actual}, stav={status}"


# What the table says about the requested scope, the actual scope and the coverage, in this order.
REQUESTED = (
    ("observation_window", _window),
    ("peers", lambda value: f"vrstevníci {_json(value, sort_keys=True)}"),
    ("as_of", _labelled("as-of")),
    ("projection_horizon", _labelled("horizont")),
    ("horizon", _labelled("horizont")),
    ("population_targets", lambda value: f"populační cíle {_json(value, sort_keys=True)}"),
    ("snapshot", _labelled("snapshot")),
    ("as_of", _labelled("as-of")),
    (
        "capacity_assumptions",
        lambda value: f"kapacitní předpoklady/scénář {value.get('scenario_version')}",
    ),
    (
        "capacity_demand_comparison",
        lambda value: f"srovnání s podmíněnou poptávkou={bool(value)}",
    ),
)
ACTUAL = (
    ("observation_years", lambda years: f"skutečné roky {', '.join(map(str, years)) or 'žádné'}"),
    ("as_of", _labelled("skutečné as-of")),
    ("upstream_projection_end_year", _labelled("upstream horizont")),
    ("horizon", _labelled("skutečný horizont")),
    ("effective_horizon", _labelled("efektivní horizont složení")),
    ("history_only", lambda _value: "pouze historická řada bez projekce"),
    ("snapshot", _labelled("snapshot")),
    ("as_of", _labelled("as-of")),
    ("effective_plan_geometry_status", _labelled("geometrie účinných ploch:")),
    ("planning_as_of", _labelled("plánovací as-of")),
    ("scenario_version", _labelled("scénář kapacity")),
    ("capacity_status", _labelled("stav kapacity")),
    ("non_modelled_opportunity_count", _labelled("nemodelované příležitosti")),
    (
        "area_specific_rule_not_supplied_area_count",
        _labelled("plošně specifická pravidla nedodaná"),
    ),
)
COVERAGE = (
    ("omitted_requested_years", _years("vynechané požadované roky: ")),
    ("unsupported_requested_years", _years("roky před podporou domény: ")),
    ("issues", _years("problémy: ")),
    ("peers", _peers),
    ("financial_scope_kind", _labelled("finanční typ rozsahu:")),
    ("financial_scope_kind_note", str),
)


def _described(values, descriptions):
    known = [(values.get(name), describe) for name, describe in descriptions]
    return "; ".join(describe(value) for value, describe in known if value is not None)


def _scope_row(kind, plan):
    requested, actual = plan.get("requested_scope") or {}, plan.get("actual_scope") or {}
    coverage, composition = plan.get("coverage") or {}, plan.get("composition_scope") or {}
    end = "upstream_projection_end_year"
    history_only = True if kind == "demography" and actual.get(end) is None else None
    window = requested.get("observation_window") or None
    actual = {
        **actual,
        "effective_horizon": composition.get("effective_horizon"),
        "history_only": history_only,
    }
    notes = {
        **coverage,
        "financial_scope_kind": plan.get("financial_scope_kind"),
        "financial_scope_kind_note": plan.get("financial_scope_kind_note"),
    }
    notes = {name: value for name, value in notes.items() if value}
    return (
        kind,
        plan.get("role"),
        _described({**requested, "observation_window": window}, REQUESTED) or "—",
        _described(actual, ACTUAL) or "—",
        coverage.get("status") or "—",
        _described(notes, COVERAGE).replace("|", "/") or "—",
    )


def _check(check):
    """The check with a note: what does not agree, or the rule of the comparison."""
    note = check.get("policy") or ""
    if check["status"] == Check.MISMATCH:
        note = _json(check.get("detail") or {})[:500]
    return {**check, "note": note.replace("|", "/")}


def _unusable_of(kind, highlight):
    for item, prefix in STATUS_ITEMS.items():
        for field, entry in sorted((highlight.get(item) or {}).items()):
            if entry.get("usable") is False:
                reason = entry.get("reason") or "not usable"
                yield f"{kind}.{prefix}{field}: {entry.get('status')} ({reason})"
    for name in SCENARIO_LISTS:
        for row in highlight.get(name) or []:
            if row.get("usable") is False:
                scenario = row.get("scenario") or row.get("scenario_id") or "scenario"
                yield (
                    f"{kind}.{name}.{scenario}: {row.get('status')} "
                    "(conditional/derived values unavailable or rejected)"
                )


def _sections(highlights, scopes):
    """The text about each domain that has a template, in the order of the registry."""
    for kind, domain in DOMAINS.items():
        if kind in highlights and domain.in_report:
            highlight = highlights[kind]
            facts = domain.report_facts(highlight, scopes.get(kind) or {})
            yield TEMPLATES.get_template(f"{kind}.md").render(h=highlight, **facts).rstrip("\n")


def render_report(validation, sources, findings, selected, decisions, highlights, checks, linkage):
    """The whole report in Markdown."""
    municipality = validation["municipality"]
    scopes = validation.get("scope_coverage") or {}
    consumption = Counter(finding.get("consumption_status") for finding in findings)
    return TEMPLATES.get_template("report.md").render(
        municipality={
            name: municipality.get(name) for name in ("name", "code", "district", "orp_name")
        },
        status=validation["status"],
        requested=validation["requested_domains"],
        selected=sorted(selected),
        failures=validation["failed_domains"],
        runs=[
            (kind, {"analytical_fingerprint": None, "state": None, **(entry.get("selected") or {})})
            for kind, entry in sorted(decisions.items())
        ],
        scope_rows=[_scope_row(kind, scopes[kind]) for kind in in_order(scopes) if scopes[kind]],
        sections=_sections(highlights, scopes),
        has_results=bool(highlights),
        checks=[_check(check) for check in checks],
        linkage=linkage,
        unusable=[
            note for kind in sorted(highlights) for note in _unusable_of(kind, highlights[kind])
        ],
        findings={
            "total": len(findings),
            "unusable": sum(not finding.get("usable") for finding in findings),
            "conditional": consumption[Consumption.CONDITIONAL],
        },
        limitations=validation.get("limitations") or [],
        unavailable_areas=validation.get("unavailable_areas") or [],
        has_map_outputs=not selected.keys().isdisjoint(SPATIAL_DOMAINS),
        source_count=len(sources["sources"]),
        run_count=len(sources["dependency_references"]),
        has_map_files=bool(sources.get("geospatial_artifacts")),
        fingerprint=validation.get("analytical_fingerprint"),
    )
