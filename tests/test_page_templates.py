"""Templates escape values, fail on gaps and keep HTML out of the page data."""

import ast
import re
from pathlib import Path

import pytest
from jinja2 import UndefinedError

from municipal_framework import publication_common, publication_parts
from municipal_framework.page_templates import part
from municipal_framework.publication_edition import page
from municipal_framework.publication_parts import PARTS, render_body


def _frame(**changes):
    options = {
        "publication_title": "Obec v datech",
        "subtitle": "Přehled",
        "edition_label": None,
        "municipality": "Obec",
    }
    nav = [("prvni", 1, "První", False), ("druha", None, "A & B", True)]
    return page(nav, "druha", "Nadpis", "<p>Text</p>", "Zdroj", **{**options, **changes})


def test_frame_escapes_text_and_keeps_trusted_html():
    result = _frame(municipality="<b>Obec</b>", publication_title="A & B")
    assert "<title>Nadpis – A &amp; B</title>" in result
    assert "&lt;b&gt;Obec&lt;/b&gt;." in result
    assert '<main id="obsah">\n<p>Text</p>\n</main>' in result
    assert '<li><a href="prvni.html">1. První</a></li>' in result
    assert (
        '<li class="proposal"><a href="druha.html" aria-current="page">A &amp; B</a></li>' in result
    )


def test_frame_options():
    result = _frame(
        footer_note="<strong>Vydáno</strong>",
        navigation_html="<nav>Témata</nav>",
        compact_navigation=True,
        print_link=False,
        scripts=("assets/lvd.js",),
        body_class="site",
        body_end_html="<img>",
    )
    assert "pracovní verze" not in result and "<strong>Vydáno</strong></p>" in result
    assert "<nav>Témata</nav>" in result and "Oddíly vydání" not in result
    assert "Všechny oddíly" in result and "tisk.html" not in result
    assert '<script src="assets/lvd.js" defer></script>' in result
    assert '<body class="site">' in result and "</footer><img>" in result


def test_missing_value_fails_the_build():
    with pytest.raises(UndefinedError):
        PARTS.from_string("{{ chybi }}").render()


def test_line_breaks_only_format_the_source(monkeypatch):
    template = PARTS.from_string("<p>\n  <b>a</b> <i>b</i>\n  c\n</p>\n<p>{{ x }}</p>")
    monkeypatch.setattr(PARTS, "get_template", lambda _name: template)
    assert render_body("x", x="<d>") == "<p><b>a</b> <i>b</i> c</p><p>&lt;d&gt;</p>"


INLINE = "a|strong|em|code|b|i"


def _loses_space(line, following):
    """Whether the line break between two lines of a template stands for a lost space."""
    # ``render_body`` drops a line break between two tags.
    if re.search(rf"</(?:{INLINE})>$", line) and re.match(rf"<(?:{INLINE})\b", following):
        return True
    # Jinja2 drops a line break after a statement, so the sentence would join the next line.
    sentence = re.sub(r"\{%.*?%\}", "", line)
    return (
        re.search(r"\{% end(?:if|for) %\}$", line) is not None
        and re.search(r"[^\s>]$", sentence) is not None
        and re.match(rf"\w|\{{\{{|\(|<(?:{INLINE})\b", following) is not None
    )


def test_no_line_break_stands_for_a_space_that_gets_lost():
    folder = Path(publication_parts.__file__).parent / "templates"
    templates = sorted(folder.glob("*.html"))
    assert templates
    found = []
    for path in templates:
        lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]
        for number, pair in enumerate(zip(lines, lines[1:], strict=False), 1):
            if _loses_space(*pair):
                found.append(f"{path.name}:{number}")
    assert not found, f"Write the space on one line: {found}"


HTML_TAG = re.compile(r"</?[a-z][a-z0-9]*(?:\s[^<>]*)?/?>|<[a-z][a-z0-9]*\s[a-z-]+=")


def html_in_code(source):
    """Lines of the strings with an HTML tag, except docstrings."""
    tree = ast.parse(source)
    documented = (ast.Module, ast.ClassDef, ast.FunctionDef)
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, documented) and node.body and isinstance(node.body[0], ast.Expr)
    }
    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
        and id(node) not in docstrings and HTML_TAG.search(node.value)
    ]


def test_html_in_code_is_found():
    assert html_in_code("x = f'<p class=\"{a}\">'") == [1]
    assert html_in_code("x = a + '</section>'") == [1]
    assert html_in_code('def f():\n    """Return <p>."""\n    return "a < b, <!--x-->"') == []


def test_page_modules_assemble_no_html():
    package = Path(publication_parts.__file__).parent
    # The older static editions of ``publish-demography`` keep their own HTML until removed.
    # The others check or complete a finished page, or render Markdown.
    exceptions = {
        "publication.py", "publication_demography.py",
        "publication_composition.py", "publication_edition.py", "publication_readability.py",
        "publication_release.py", "publication_checks.py", "publication_render.py",
        "publication_parts.py",
    }
    modules = [
        *(package / "publication_pages").glob("*.py"),
        *package.glob("*publication*.py"), package / "chart_components.py",
        package / "peer_migration.py",
    ]
    found = [
        f"{path.name}:{line}"
        for path in modules if path.name not in exceptions
        for line in html_in_code(path.read_text(encoding="utf-8"))
    ]
    assert not found, f"Move the HTML to a template: {found}"


BAD = "<i>\"&'"
SAFE = "&lt;i&gt;&#34;&amp;&#39;"


def test_shared_parts_escape_text_from_data():
    bad = BAD
    card = {"label": bad, "number": bad, "unit": bad, "exact": bad, "status": bad}
    scenario = {
        "id": bad, "label": bad, "family": bad, "purpose": bad, "result": bad,
        "fields": [(bad, bad)],
    }
    catalogue = {"shared": [(bad, bad, [bad])], "cards": [scenario]}
    release = {
        "publisher": bad, "publisher_url": None, "contact": bad, "contact_href": bad,
        "independence": bad,
    }
    parts = [
        (12, part("peer_list", bad, [(bad, bad)]) * 4),
        (5, part("key_figures", [card], None, content="", source="key_figures.html")),
        (10, part("scenario_cards", catalogue, source="scenario_cards.html")),
        (6, part("release_footer", bad, bad, release, source="frame.html")),
        (3, part("topic_navigation", [(bad, "a", None)], bad, [("a", bad)], "a",
                 source="frame.html")),
        (2, part("heading", bad, bad, source="frame.html")),
        (4, part("explorer_scope", bad, [bad], [], [bad], source="explorer.html")),
    ]
    for count, rendered in parts:
        assert rendered.count(SAFE) == count and "<i>" not in rendered


def test_table_cells_are_escaped_once():
    members = [{"name": "A & <B>", "district": "C", "distance_km": 1, "baseline_population": 2}]
    table = publication_common._peer_member_table("Obce", members, 2000)
    assert ">A &amp; &lt;B&gt;<" in table


def test_status_shared_by_all_cards_is_stated_once():
    cards = [
        {"label": label, "number": "1", "unit": "", "exact": None, "status": "podmíněné"}
        for label in "AB"
    ]
    rendered = part("key_figures", cards, "podmíněné", content="", source="key_figures.html")
    assert rendered.count("podmíněné") == 1 and "kpi-status" not in rendered
