"""Templates escape values, fail on gaps and keep HTML out of the page data."""

import re
from pathlib import Path

import pytest
from jinja2 import UndefinedError

from municipal_framework import publication_parts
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


def test_no_line_break_separates_two_inline_tags():
    """``render_body`` drops a line break between tags, so a space there would be lost."""
    inline = "a|strong|em|code|b|i"
    broken = re.compile(rf"</(?:{inline})>[ \t]*\n\s*<(?:{inline})\b")
    folder = Path(publication_parts.__file__).parent / "templates"
    templates = sorted(folder.glob("*.html"))
    assert templates
    found = [
        f"{path.name}:{text.count(chr(10), 0, match.start()) + 1}"
        for path in templates
        for text in [path.read_text(encoding="utf-8")]
        for match in broken.finditer(text)
    ]
    assert not found, f"Write the space on one line: {found}"
