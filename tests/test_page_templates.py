"""Templates escape values, fail on gaps and keep HTML out of the page data."""

import pytest
from jinja2 import UndefinedError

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
    assert render_body("x", x="<d>") == "<p><b>a</b> <i>b</i> c </p><p>&lt;d&gt;</p>"
