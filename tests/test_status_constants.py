"""Statuses that several modules decide by are written as constants (issue #105)."""

import ast
import inspect
from pathlib import Path

import pytest

from municipal_framework import status_rules
from municipal_framework.status_rules import Consumption

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "municipal_framework"
# Each kind of status, and the part of a name that holds it.
KINDS = {Consumption: "consumption"}


def _name(node):
    """The name of a variable, an attribute or the field that is read from a mapping."""
    if isinstance(node, ast.BoolOp):
        return _name(node.values[0])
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
            yield from ((one, other) for one in sides for other in sides if one is not other)
        elif isinstance(node, ast.Dict):
            yield from ((key, value) for key, value in zip(node.keys, node.values) if key)
        elif isinstance(node, ast.Assign):
            yield from ((target, node.value) for target in node.targets)
        elif isinstance(node, ast.BoolOp):
            yield node, node
        elif isinstance(node, ast.keyword) and node.arg:
            yield ast.Name(node.arg), node.value
        elif isinstance(node, ast.arguments):
            plain = [*node.posonlyargs, *node.args]
            named = [*plain[len(plain) - len(node.defaults):], *node.kwonlyargs]
            defaults = [*node.defaults, *node.kw_defaults]
            yield from ((ast.Name(a.arg), d) for a, d in zip(named, defaults) if d)


def plain_statuses(source, kind, part):
    return sorted(
        {text for name, value in _pairs(ast.parse(source)) if part in _name(name).casefold()
         for text in _texts(value) & set(kind)}
    )


@pytest.mark.parametrize(("kind", "part"), KINDS.items())
def test_shared_statuses_are_not_written_as_text(kind, part):
    found = {
        str(path.relative_to(PACKAGE)): texts
        for path in sorted(PACKAGE.rglob("*.py"))
        if (texts := plain_statuses(path.read_text("utf-8"), kind, part))
    }
    assert found == {}


@pytest.mark.parametrize("source", [
    "if consumption == 'limited': pass",
    "if row.get('consumption_status') in {'limited', 'other'}: pass",
    "row = {'consumption_status': 'limited' if x else None}",
    "status = row['consumption_status'] or 'limited'",
    "gate(consumption='limited')",
    "def gate(*, default_consumption='limited'): pass",
])
def test_a_status_written_as_text_is_found(source):
    assert plain_statuses(source, Consumption, "consumption") == ["limited"]
    other_field = source.replace("consumption", "coverage")
    assert plain_statuses(other_field, Consumption, "consumption") == []


@pytest.mark.parametrize("kind", KINDS)
def test_every_status_has_its_meaning_below_it(kind):
    body = ast.parse(inspect.getsource(kind)).body[0].body[1:]
    members, meanings = body[::2], body[1::2]
    assert len(members) == len(meanings) == len(kind)
    for member, meaning in zip(members, meanings, strict=True):
        assert isinstance(member, ast.Assign)
        assert isinstance(meaning, ast.Expr) and meaning.value.value.endswith(".")


def test_the_constants_are_written_to_files_as_their_text():
    assert f"{Consumption.LIMITED}" == str(Consumption.LIMITED) == "limited"
    assert {Consumption.LIMITED: 1}["limited"] == 1
    assert status_rules.is_usable("limited") and not status_rules.is_usable("unavailable")
