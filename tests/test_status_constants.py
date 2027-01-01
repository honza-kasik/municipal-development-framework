"""Statuses that several modules decide by are written as constants (issue #105)."""

import ast
import inspect
import re
from pathlib import Path

import pytest

from municipal_framework import domain_statuses, status_rules
from municipal_framework.status_rules import (
    Check,
    Consumption,
    Coverage,
    RunState,
    Value,
)

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "municipal_framework"
# Each kind of status, and the names that hold it.
DATA = (
    "cover|inventor|footprint|point|denominator|parcel|geometry|building|dwelling_data"
    "|land_category|attribute_|intersection|source_status|_cov$"
)
NOT_A_STATUS = "basis|note|semantics|label|policy|href"
VALUE_NAME = rf"^(?!.*({DATA}|land_|regulation)).*status(es)?$"
KINDS = {
    Consumption: "consumption",
    Value: VALUE_NAME,
    Coverage: rf"^(?!.*({NOT_A_STATUS})).*({DATA})",
    RunState: r"^(state|states|validation_status)$",
}
DOMAIN_KINDS = [
    kind for kind in vars(domain_statuses).values()
    if inspect.isclass(kind) and kind.__module__ == domain_statuses.__name__
]
# Words of one kind only are checked in every status.
COMMON_WORDS = {"ok", "incomplete", "not_checked", "not_applicable", "disabled", "failed"}
DISTINCT = {
    Coverage.COMPLETE, Coverage.AVAILABLE, *Check,
    *(word for kind in DOMAIN_KINDS for word in kind),
} - COMMON_WORDS
# Statuses in conditions that no code writes, because they come from elsewhere.
FROM_ELSEWHERE = {
    *("OK", "PROBIHA", "CEKA", "WAIT", "PENDING"),  # The state of a request to e-Sbírka.
    "proposed_for_discussion",  # Written by the author of a strategy.
    # Kept for eligibility statuses that come with the records of a land-use plan.
    "limited_regulation_evidence_only",
}
# Modules with statuses of their own, which a person gives to claims of a strategy.
OTHER_STATUSES = {"strategy_audit.py", "strategy_audit_evidence.py"}


def _name(node):
    """The name of a variable, an attribute or the field that is read from a mapping."""
    if isinstance(node, ast.BoolOp):
        return _name(node.values[0])
    if getattr(getattr(node, "func", None), "id", "") == "str" and node.args:
        return _name(node.args[0])
    if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "get" and node.args:
        return _name(node.args[0])
    if isinstance(node, ast.Subscript):
        return _name(node.slice)
    value = getattr(node, "id", None) or getattr(node, "attr", None)
    return value or str(getattr(node, "value", ""))


def _texts(node):
    """Plain texts that the expression can have as its value, or contains as a collection."""
    if isinstance(node, ast.Constant):
        return {node.value} if isinstance(node.value, str) else set()
    parts = []
    if isinstance(node, (ast.Set, ast.Tuple, ast.List)):
        parts = node.elts
    elif isinstance(node, ast.BoolOp):
        parts = node.values
    elif isinstance(node, ast.IfExp):
        parts = [node.body, node.orelse]
    return {text for part in parts for text in _texts(part)}


def _pairs(tree):
    """Each name with the expression that it is compared with or that is assigned to it."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            sides = [node.left, *node.comparators]
            if isinstance(node.ops[0], ast.In) and isinstance(sides[1], ast.Call):
                continue  # A word inside a longer text.
            yield from ((one, other) for one in sides for other in sides if one is not other)
        elif isinstance(node, ast.Dict):
            yield from ((key, value) for key, value in zip(node.keys, node.values) if key)
        elif isinstance(node, ast.Assign):
            yield from ((target, node.value) for target in node.targets)
        elif isinstance(node, ast.BoolOp):
            yield node, node
        elif isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "get":
            if len(node.args) == 2:
                yield node.args
        elif isinstance(node, ast.keyword) and node.arg:
            yield ast.Name(node.arg), node.value
        elif isinstance(node, ast.arguments):
            plain = [*node.posonlyargs, *node.args]
            named = [*plain[len(plain) - len(node.defaults):], *node.kwonlyargs]
            defaults = [*node.defaults, *node.kw_defaults]
            yield from ((ast.Name(a.arg), d) for a, d in zip(named, defaults) if d)


def plain_statuses(source, statuses, names):
    return sorted(
        {text for name, value in _pairs(ast.parse(source))
         if re.search(names, _name(name).casefold())
         for text in _texts(value) & set(statuses)}
    )


@pytest.mark.parametrize(
    ("statuses", "names"), [*KINDS.items(), (DISTINCT, r"(status(es)?|reason)$")]
)
def test_shared_statuses_are_not_written_as_text(statuses, names):
    found = {
        str(path.relative_to(PACKAGE)): texts
        for path in sorted(PACKAGE.rglob("*.py"))
        if path.name not in OTHER_STATUSES
        if (texts := plain_statuses(path.read_text("utf-8"), statuses, names))
    }
    assert found == {}


def _conditions(tree):
    """Comparisons, each with whether it looks for a part of a longer text."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            sides = [node.left, *node.comparators]
            names = [name for side in sides for part in ast.walk(side) if (name := _name(part))]
            is_part = isinstance(node.ops[0], (ast.In, ast.NotIn)) and not isinstance(
                sides[1], (ast.Set, ast.Tuple, ast.List)
            )
            if any(re.search(r"status(es)?$", name) for name in names):
                yield node, is_part, {text for side in sides for text in _texts(side) if text}


def unknown_statuses(sources, written=()):
    """Statuses that a condition waits for and nothing in the sources writes."""
    written, waited = set(written), []
    for source in sources:
        tree = ast.parse(source)
        conditions = list(_conditions(tree))
        waited += [(is_part, text) for _, is_part, texts in conditions for text in texts]
        in_conditions = {id(part) for node, _, _ in conditions for part in ast.walk(node)}
        written |= {
            node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
            and id(node) not in in_conditions
        }
    return {
        text for is_part, text in waited
        if text not in written and not (is_part and any(text in longer for longer in written))
    }


def test_every_status_in_a_condition_is_written_somewhere():
    sources = [
        path.read_text("utf-8") for path in PACKAGE.rglob("*.py")
        if path.name not in OTHER_STATUSES
    ]
    settings = {
        text for path in PACKAGE.rglob("*.json")
        for text in re.findall(r'"([^"\n]+)"', path.read_text("utf-8"))
    }
    assert unknown_statuses(sources, settings) == FROM_ELSEWHERE


def test_a_mistyped_status_in_a_condition_is_found():
    source = "row['plan_status'] = 'effective_plan'\nif row['plan_status'] {}: pass"
    assert unknown_statuses([source.format("== 'effective_plan'")]) == set()
    assert unknown_statuses([source.format("in {'efective_plan'}")]) == {"efective_plan"}
    assert unknown_statuses([source.format("== 'effective'")]) == {"effective"}
    part = "row = {'plan_status': 'effective_plan'}\nif '%s' in str(row['plan_status']): pass"
    assert unknown_statuses([part % "effective"]) == set()
    assert unknown_statuses([part % "efective"]) == {"efective"}


@pytest.mark.parametrize("source", [
    "if consumption == 'limited': pass",
    "if row.get('consumption_status') in {'limited', 'other'}: pass",
    "row = {'consumption_status': 'limited' if x else None}",
    "status = row['consumption_status'] or 'limited'",
    "row.get('consumption_status', 'limited')",
    "gate(consumption='limited')",
    "def gate(*, default_consumption='limited'): pass",
])
def test_a_status_written_as_text_is_found(source):
    assert plain_statuses(source, Consumption, "consumption") == ["limited"]
    other_field = source.replace("consumption", "coverage")
    assert plain_statuses(other_field, Consumption, "consumption") == []


@pytest.mark.parametrize("kind", [*KINDS, Check, *DOMAIN_KINDS])
def test_every_status_has_its_meaning_below_it(kind):
    body = ast.parse(inspect.getsource(kind)).body[0].body[1:]
    members, meanings = body[::2], body[1::2]
    assert len(members) == len(meanings) == len(kind)
    for member, meaning in zip(members, meanings, strict=True):
        assert isinstance(member, ast.Assign)
        assert isinstance(meaning, ast.Expr) and meaning.value.value.endswith(".")


def test_every_status_is_used():
    used = {
        f"{getattr(node.value, 'id', '')}.{node.attr}"
        for path in PACKAGE.rglob("*.py") for node in ast.walk(ast.parse(path.read_text("utf-8")))
        if isinstance(node, ast.Attribute)
    }
    kinds = [*KINDS, Check, *DOMAIN_KINDS]
    assert {f"{kind.__name__}.{status.name}" for kind in kinds for status in kind} <= used


def test_the_constants_are_written_to_files_as_their_text():
    assert f"{Consumption.LIMITED}" == str(Consumption.LIMITED) == "limited"
    assert {Consumption.LIMITED: 1}["limited"] == 1
    assert status_rules.is_usable("limited") and not status_rules.is_usable("unavailable")
