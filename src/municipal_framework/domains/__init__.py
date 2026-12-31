"""Every domain of the framework; see `base.Domain` for the questions they answer."""

from municipal_framework.domains.commuting import Commuting
from municipal_framework.domains.demography import Demography
from municipal_framework.domains.finance import Finance
from municipal_framework.domains.fiscal import Fiscal
from municipal_framework.domains.housing import Housing
from municipal_framework.domains.housing_demand import HousingDemand
from municipal_framework.domains.population_peers import PopulationPeers
from municipal_framework.domains.rud import Rud
from municipal_framework.domains.services import Services
from municipal_framework.domains.spatial import Spatial
from municipal_framework.domains.spatial_capacity import SpatialCapacity
from municipal_framework.domains.spatial_planning import SpatialPlanning
from municipal_framework.domains.transport import Transport
from municipal_framework.domains.waste import Waste

# The indicators of the composition are written in this order.
ANSWERING = (
    Demography(),
    Finance(),
    Rud(),
    Fiscal(),
    Housing(),
    Services(),
    Commuting(),
    Transport(),
    PopulationPeers(),
    Waste(),
    HousingDemand(),
    Spatial(),
    SpatialPlanning(),
    SpatialCapacity(),
)
DOMAINS = {domain.kind: domain for domain in ANSWERING}

