"""Domains that answer for themselves; see `base.Domain` for the questions.

`composition.py` and `dependencies.py` still handle the remaining domains themselves.
"""

from municipal_framework.domains.fiscal import Fiscal
from municipal_framework.domains.waste import Waste

DOMAINS = {domain.kind: domain for domain in (Fiscal(), Waste())}


def find_domain(kind):
    """The domain, or None when it does not answer for itself yet."""
    return DOMAINS.get(kind)
