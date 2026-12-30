# Services, commuting, transport, population peers and waste

Run each command from a separate municipality workspace. `--offline` uses only verified cached
sources and `--refresh` fetches new ones; `--help` lists all options. Every run writes
`checkpoint.json`, `validation.json`, `evidence.json`, `sources.json`, `parameters.json`,
`report.md` and the tables named below. Open `validation.json` first, then the tables.

The full method of a domain is in `docs/autonomous-<domain>.md` of the framework repository.
In a municipality project that file is not in the workspace: the skill is a link, so resolve
its real path to find the repository.

## Services

`municipal-framework services` answers which schools, kindergartens, doctors and pharmacies
a municipality has and how far its parts are from them. It needs a validated spatial run.

- Locate services only by official RÚIAN address codes.
- Keep registered places distinct from physicians, opening hours and free capacity.
- Report straight-line distances from dwelling-weighted centroids of parts. They are neither
  travel times nor weighted by population.
- Never split school capacity between parts. Missing capacity is unavailable, not zero.
- Never export the names of health providers.

Check:

- `source_coverage.csv`: register dates and records that could not be located by code;
- `service_counts_by_part.csv` and `service_locations.csv`: registered places;
- `service_accessibility.csv`: distances, always limited; the nearest service can be outside
  the municipality;
- `school_capacity.csv`: one row per school or facility, with unavailable capacities.

## Commuting

`municipal-framework commuting` answers where residents commute to work or school, who
commutes in, and whether the municipality is a commuter suburb or a local employment centre.

- State the census day, 26 March 2021, and never extrapolate from it.
- Keep these categories distinct: at home, elsewhere in the municipality, another
  municipality, abroad, without a fixed workplace, unknown.
- Daily commuting is undefined, not zero, where the census does not report it.
- State that inbound commuters living abroad are not covered.
- Never present flows as causes of migration.
- Public-transport connections belong to the transport domain.

Check:

- `validation.json`: reconciliation with the independent census totals, excluded rows and
  later changes of the municipality; a difference limits every summary row;
- `commuting_summary.csv`: categories, inbound commuters and the balance, with statuses;
- `commuting_flows.csv`: named origins and destinations.

## Transport

`municipal-framework transport` answers how many bus and train connections run to the
district town or regional capital, and when the first and last ones leave.

- Match bus stops only by the JDF municipality name and district code, and railway stations
  only by the RÚIAN cadastral area of their SR70 coordinates. Report unmapped stops and never
  guess.
- A count that an unassigned station would change is incomplete, never an observed zero. Keep
  verified zero connections distinct from unavailable data.
- State the representative working day and Sunday. When a line has no timetable valid on the
  day, report the counts as lower bounds.
- State on every surface that scheduled supply on one day is not service quality, punctuality,
  ridership or fares.

Default destinations are the regional capital, the district town and the three most frequent
destinations of a validated commuting run. Set others with `--destination CODE`, and the days
with `--working-day` and `--sunday`.

Check:

- `validation.json`: the days, `main_part`, unassigned stations and lines not valid on the day;
- `transport_connections.csv`: connections with at most one transfer, direct ones, first and
  last departure, shortest time and the `limitations` column. Lead with the main part when
  there is one. A part can have more connections than the whole municipality;
- `transport_stops.csv`: mapped, unmapped and unassigned stops.

## Population peers

`municipal-framework population-peers` answers whether a municipality grows or shrinks faster
than similar municipalities nearby.

- Peers come from the adaptive band around the population of the first year, within a radius
  that grows until there are enough of them. They stay fixed for the whole window.
- Exclude peers with a territorial change in the window and disclose one of the focus
  municipality.
- Compare rates per 1 000 mid-year residents and a population index, never absolute counts.
- Publish a median and quartiles only above the distribution threshold, otherwise named peer
  values. Missing values are unavailable, never zero.
- Peers are context, not causal controls or targets.

Set the window with `--from` and `--through`.

Check:

- `peer_membership.csv`: members, distances and reasons for exclusion;
- `validation.json`: the final radius, `below_minimum_peers` and territorial changes;
- `peer_comparison.csv`: focus value, median and quartiles; `named_peers_only` means that no
  median is given;
- `peer_series.csv`: values of the named peers.

## Waste

`municipal-framework waste` answers how much waste a municipality produces and separates, what
it pays for it and how it compares with similar municipalities.

- Keep reported and adjusted quantities apart and disclose each correction.
- Use one population for kilograms and crowns.
- Missing reports and costs that the budget does not show are unavailable, never zero.
- State when the municipality funds its own service organisation that may also pay for waste,
  when revenue exceeds costs and when no fee is recorded.
- Never present a change in reports as a change in household behaviour.
- Do not derive costs per tonne, the efficiency of collection or the supplier from the budget.

Check:

- `waste_quantities.csv` and `waste_corrections.csv`: reported and adjusted quantities;
- `waste_finance.csv`: expenditure, revenue, net contribution and these flags:
  - `costs_may_be_hidden_in_service_organisation`: the net contribution may be too low;
  - `costs_not_visible_in_waste_paragraphs`: expenditure and net contribution unavailable;
  - `revenue_higher_than_expenditure`: the net contribution is negative and valid;
  - `no_fee_recorded`: residents can pay in another way, collection is not free;
- `waste_comparison.csv` and `peer_membership.csv`: medians and the compared municipalities;
- `validation.json`: missing years, excluded municipalities and territorial changes.
