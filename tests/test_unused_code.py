"""Fail when a module-level function, class or constant can no longer be reached."""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src" / "municipal_framework"
# Kept for the strategy audit planned in issue #51.
KEPT_MODULES = {"strategy_audit.py", "strategy_audit_evidence.py", "text_similarity.py"}


def _names(node):
    found = set()
    for item in ast.walk(node):
        if isinstance(item, ast.Name):
            found.add(item.id)
        elif isinstance(item, ast.Attribute):
            found.add(item.attr)
        elif isinstance(item, ast.alias):
            found.add(item.name.split(".")[-1])
        elif isinstance(item, ast.Constant) and isinstance(item.value, str):
            if re.fullmatch(r"[\w.:]+", item.value):
                found.update(re.split(r"[.:]", item.value))
    return found


def _targets(node):
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    if isinstance(node, ast.Assign):
        return [
            item.id
            for target in node.targets
            for item in ast.walk(target)
            if isinstance(item, ast.Name)
        ]
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return [node.target.id]
    return []


def unreachable(modules, entry_points):
    """Return names that neither the entry points nor top-level code lead to.

    Names are matched without their module, so equal names in two modules count as one.
    The check can therefore miss unused code, but it does not report used code.
    """
    places, uses, reached = {}, {}, set(entry_points)
    for module, source in modules.items():
        tree = ast.parse(source)
        for item in ast.walk(tree):
            if isinstance(item, (ast.Import, ast.ImportFrom)):
                # A renamed import hides the original name from the code that uses it.
                reached |= {a.name.split(".")[-1] for a in item.names if a.asname}
        for node in tree.body:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            targets = _targets(node)
            if not targets or Path(module).name in KEPT_MODULES:
                reached |= _names(node) | set(targets)
            for name in targets:
                places.setdefault(name, []).append(f"{module}:{node.lineno} {name}")
                uses.setdefault(name, set()).update(_names(node) - {name})
    pending = [name for name in reached if name in places]
    seen = set(pending)
    while pending:
        for name in uses[pending.pop()]:
            if name in places and name not in seen:
                seen.add(name)
                pending.append(name)
    return sorted(place for name in set(places) - seen for place in places[name])


def test_every_function_class_and_constant_is_used():
    modules = {
        str(path.relative_to(PACKAGE)): path.read_text(encoding="utf-8")
        for path in PACKAGE.rglob("*.py")
    }
    entry_points = {"main", "__all__"}
    for path in (ROOT / "tests").glob("*.py"):
        entry_points |= _names(ast.parse(path.read_text(encoding="utf-8")))
    assert unreachable(modules, entry_points) == []


def test_unreachable_reports_chains_and_respects_renamed_imports():
    modules = {
        "a.py": "def main():\n    helper()\ndef helper(): pass\n"
        "def dead():\n    dead_too()\ndef dead_too(): pass\nLIMIT = 1\n",
        "b.py": "from a import LIMIT as BOUND\nprint(BOUND)\n",
    }
    assert unreachable(modules, {"main"}) == ["a.py:4 dead", "a.py:6 dead_too"]
