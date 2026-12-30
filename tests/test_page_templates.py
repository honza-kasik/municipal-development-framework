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
