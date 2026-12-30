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


def _amount_chart(caption, bars):
    return chart_components.amount_chart(str(escape(caption)), bars)


PARTS = environment(
    amount_chart=_markup(_amount_chart), table=_markup(publication_common.table_html)
)


def render_body(template: str, **data) -> str:
    """Render the content of one page.

    Line breaks in a template only format its source: one between two tags disappears and
    one inside a sentence is a space.
    """
    text = PARTS.get_template(template).render(**data)
    text = re.sub(r">\s*\n\s*<", "><", text.strip())
    return re.sub(r"[ \t]*\n\s*", " ", text)
