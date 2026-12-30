"""Render the HTML templates of the website with automatic escaping."""

from __future__ import annotations

from jinja2 import Environment, PackageLoader, StrictUndefined
from markupsafe import Markup

from municipal_framework.publication_render import cz_number


def environment(**parts) -> Environment:
    """Return the template environment; ``parts`` are functions that templates may call.

    Every value is escaped unless it is ``Markup``. A name that the page data do not
    define fails the build instead of leaving a gap in the page.
    """
    env = Environment(
        loader=PackageLoader("municipal_framework", "templates"),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["number"] = cz_number
    env.globals.update(parts)
    return env


TEMPLATES = environment()


def part(name: str, *args, content: str | None = None, source="parts.html", **options) -> str:
    """Render one macro of a template file; ``content`` is trusted HTML inside it."""
    if content is not None:
        options["caller"] = lambda: Markup(content)
    return str(getattr(TEMPLATES.get_template(source).module, name)(*args, **options))
