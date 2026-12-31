"""Domains that answer for themselves; see `base.Domain` for the questions.

`composition.py` and `dependencies.py` still handle the remaining domains themselves.
"""

from municipal_framework.domains.commuting import Commuting
from municipal_framework.domains.fiscal import Fiscal
from municipal_framework.domains.population_peers import PopulationPeers
from municipal_framework.domains.services import Services
from municipal_framework.domains.transport import Transport
from municipal_framework.domains.waste import Waste

ANSWERING = (Fiscal(), Services(), Commuting(), Transport(), PopulationPeers(), Waste())
DOMAINS = {domain.kind: domain for domain in ANSWERING}


def find_domain(kind):
    """The domain, or None when it does not answer for itself yet."""
    return DOMAINS.get(kind)
