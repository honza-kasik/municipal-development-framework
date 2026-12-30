"""Keep modules and functions small. Older large ones may only shrink.

``code_size_baseline.json`` lists what was over the limit when the rule was introduced.
After taking large code apart, run ``python tests/test_code_size.py`` to lower the
recorded sizes. The command never raises a size and never adds an entry.
"""

import ast
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src" / "municipal_framework"
BASELINE = Path(__file__).with_name("code_size_baseline.json")
LIMITS = {"files": 800, "functions": 80}


def _functions(node, prefix):
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            name = f"{prefix}{child.name}"
            if not isinstance(child, ast.ClassDef):
                yield name, child.end_lineno - child.lineno + 1
            yield from _functions(child, f"{name}.")
        else:
            yield from _functions(child, prefix)


def measure(package):
    sizes = {"files": {}, "functions": {}}
    for path in sorted(package.rglob("*")):
        if path.suffix not in {".py", ".js", ".css"}:
            continue
        name = path.relative_to(package).as_posix()
        source = path.read_text(encoding="utf-8")
        sizes["files"][name] = len(source.splitlines())
        if path.suffix == ".py":
            for function, lines in _functions(ast.parse(source), f"{name}:"):
                # Functions with equal names, such as overloads, count by the longest one.
                known = sizes["functions"].get(function, 0)
                sizes["functions"][function] = max(known, lines)
    return sizes


def problems(sizes, baseline):
    found = []
    for kind, limit in LIMITS.items():
        recorded = baseline[kind]
        for name, lines in sizes[kind].items():
            allowed = recorded.get(name, limit)
            if lines > allowed:
                found.append(f"{name} has {lines} lines, at most {allowed} are allowed")
        for name in recorded:
            if sizes[kind].get(name, 0) <= limit:
                found.append(f"{name} no longer needs its baseline entry")
    return found


def lowered(sizes, baseline):
    return {
        kind: {
            name: min(lines, sizes[kind][name])
            for name, lines in sorted(baseline[kind].items())
            if sizes[kind].get(name, 0) > limit
        }
        for kind, limit in LIMITS.items()
    }


def test_code_stays_within_the_size_limits():
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    found = problems(measure(PACKAGE), baseline)
    assert not found, "See docs/development.md#size\n" + "\n".join(found)


def test_new_code_has_a_limit_and_old_code_only_shrinks(tmp_path):
    (tmp_path / "old.py").write_text("def big():\n" + "    x = 1\n" * 99, encoding="utf-8")
    (tmp_path / "new.py").write_text("def fresh():\n" + "    x = 1\n" * 80, encoding="utf-8")
    sizes = measure(tmp_path)
    baseline = {"files": {}, "functions": {"old.py:big": 100}}
    assert problems(sizes, baseline) == ["new.py:fresh has 81 lines, at most 80 are allowed"]
    baseline["functions"]["old.py:big"] = 99
    assert "old.py:big has 100 lines, at most 99 are allowed" in problems(sizes, baseline)
    baseline["functions"] = {"old.py:big": 120, "old.py:gone": 300}
    assert "old.py:gone no longer needs its baseline entry" in problems(sizes, baseline)
    assert lowered(sizes, baseline)["functions"] == {"old.py:big": 100}


if __name__ == "__main__":
    current = json.loads(BASELINE.read_text(encoding="utf-8"))
    text = json.dumps(lowered(measure(PACKAGE), current), indent=2)
    BASELINE.write_text(text + "\n", encoding="utf-8")
