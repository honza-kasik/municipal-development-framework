"""The stylesheet keeps its colours in one palette and has no unused rules (issue #88)."""

import re
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "municipal_framework"
CSS = re.sub(r"/\*.*?\*/", "", (PACKAGE / "assets/styles.css").read_text("utf-8"), flags=re.S)
PALETTE = re.search(r":root \{(.*?)\}", CSS, re.S)[1]
RULES = CSS.replace(PALETTE, "")


def _sources():
    files = [*PACKAGE.rglob("*.py"), *PACKAGE.rglob("*.html"), *PACKAGE.glob("assets/*.js")]
    return "\n".join(path.read_text("utf-8") for path in files)


def test_colours_are_written_only_in_the_palette():
    # White and black are used as they are, mostly for surfaces and for printing.
    assert set(re.findall(r"#[0-9a-fA-F]{3,8}\b", RULES)) <= {"#fff", "#000"}


def test_the_palette_has_no_missing_and_no_unused_variable():
    defined = set(re.findall(r"(--[\w-]+)\s*:", PALETTE))
    used = set(re.findall(r"var\((--[\w-]+)", CSS))
    # Set by the chart components on each bar.
    assert used - defined == {"--bar-value", "--bar-zero"}
    assert defined <= used


def test_every_class_of_the_stylesheet_is_used():
    source = _sources()
    words = set(re.findall(r"[A-Za-z_][\w-]*", source))
    # The ends of some names are added in the code, such as ``bar-`` + role.
    beginnings = set(re.findall(r"([A-Za-z_][\w-]*-)[\"'{]", source))

    def used(name):
        return name in words or any(name.startswith(start) for start in beginnings)

    selectors = " ".join(re.findall(r"([^{}]+)\{", RULES))
    classes = set(re.findall(r"\.([A-Za-z_][\w-]*)", selectors))
    assert sorted(name for name in classes if not used(name)) == []
