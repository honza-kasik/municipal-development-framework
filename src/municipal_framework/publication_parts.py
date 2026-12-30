"""Render the content of a page, with the tables and charts that Python still prepares."""

from __future__ import annotations

import re
from functools import wraps

from markupsafe import Markup, escape

from municipal_framework import chart_components, publication_common
from municipal_framework.page_templates import environment


def _markup(function):
    """Mark the HTML that an existing helper returns as safe for a template."""

    @wraps(function)
    def call(*args, **kwargs):
        return Markup(function(*args, **kwargs))

    return call


def _amount_chart(caption, bars, legend=()):
    return chart_components.amount_chart(str(escape(caption)), bars, legend=legend)


def _change_chart(caption, rows, scale):
    return chart_components.change_chart(str(escape(caption)), rows, scale)


def _value_bars(caption, unit, values):
    return publication_common._value_bars(str(escape(caption)), unit, values)


PARTS = environment(
    amount_chart=_markup(_amount_chart),
    change_chart=_markup(_change_chart),
    evidence_note=_markup(publication_common._evidence_note),
    table=_markup(publication_common.table_html),
    value_bars=_markup(_value_bars),
)


def render_body(template: str, **data) -> str:
    """Render the content of one page.

    Line breaks in a template only format its source: one between two tags disappears and
    one inside a sentence is a space. A paragraph starts and ends without a space.
    """
    text = PARTS.get_template(template).render(**data)
    text = re.sub(r">\s*\n\s*<", "><", text.strip())
    text = re.sub(r"(<p\b[^>]*>)\s+|\s+(?=</p>)", r"\1", text)
    return re.sub(r"[ \t]*\n\s*", " ", text)


def domain_page(context, domain: str, template: str, summary: str, **data) -> dict:
    """Render the page of one domain with its title and the box on the scope of its data."""
    slug, title = publication_common.DOMAIN_PAGES[domain]
    scope = Markup(publication_common._scope_box(context, domain))
    body = render_body(template, title=title, scope=scope, **data)
    return {"slug": slug, "title": title, "body": body, "summary": summary}
