# Scheduled public-transport connections

`municipal-framework transport` answers how many scheduled bus and train connections run
from a municipality, and from each of its parts, to a few destinations and back on one
representative working day and one Sunday. Run it from a municipality workspace:

```sh
municipal-framework transport Litovel --district Olomouc
```

`--destination CODE` (repeatable) replaces the default destinations, `--working-day` and
`--sunday` (YYYY-MM-DD) replace the default days, `--commuting-run` names the commuting
run used for default destinations (otherwise a validated one is discovered under
`--runs-root`), `--offline` uses only verified cached objects and `--refresh` fetches
them again. The domain has no required analytical dependencies.

## Sources

All objects are pinned by SHA-256 in the content-addressed cache (default
`.municipal-cache/cz-transport`):

| Source | Use |
| --- | --- |
| CIS JŘ `JDF/JDF.zip` (Ministerstvo dopravy) | per bus line version: validity period, stop municipality, part, place and district code |
| CIS JŘ `netex/NeTEx_VerejnaLinkovaDoprava.zip` | bus journeys, stop times and operating-day calendars; the export date sets the default days |
| CIS JŘ `netex/NeTEx_GVD<year>.zip` and every `NeTEx_GVD<year>_updates_*.zip` in the directory listing | national rail timetable of the timetable year with its updates |
| Správa železnic SR70 code list (XLSX, the version whose validity covers the working day, found on the published list page) | station number, name, status and S-JTSK coordinates |
| RÚIAN state exchange file `ST_UKSG` (`ruian_boundaries_*`) | cadastral areas: the municipality of railway stations |
| RÚIAN address points (`ruian_addresses_*`, shared with services) | municipality parts, also of railway stations |
| ČSÚ territory register `mos_uzemi.csv` | official municipality codes, names and districts |

Timetables carry no stop coordinates.

## Matching stops

- **Bus stops** match a municipality only through the JDF municipality name and district
  code: the district code is translated by a fixed, verified table to a register
  district, and the name must match exactly, or token by token as a CIS JŘ abbreviation
  ("Týn n.Vlt."), exactly one municipality of that district. Ambiguous names, unknown
  district codes and foreign stops stay unmapped and are listed in `transport_stops.csv`.
  A NeTEx stop is used only when its name equals the JDF stop it refers to.
- **Municipality parts** of bus stops come from the JDF part field matched to the RÚIAN
  part names of the municipality. An empty part field means the part named like the
  municipality (CIS JŘ naming rule); anything else that does not match is reported and
  the stop counts for the municipality but for no part.
- **Railway stations** belong to the municipality of the RÚIAN cadastral area their SR70
  coordinates lie in. The national boundary file is generalised (at most 4.4 m off at the
  SR70 points near municipal boundaries), so a station within 10 m of another municipality
  stays unassigned; such stations are listed in `transport_stops.csv` as `unmapped` /
  `not_assigned`. A cadastral area is not a municipality part, and a part is
  defined by its buildings. If all address points of the municipality within 300 m are in
  one part, the station belongs to it. If they are in several parts, or there are none, it
  belongs to the part named exactly like its cadastral area (with several parts nearby,
  only if it is one of them). Otherwise it counts for the municipality but for no part.
  A station of the timetable is used
  only if its number is in SR70 and its name equals the SR70 name or is its CIS JŘ
  abbreviation ("Olomouc hl. n."). Other names at relevant stations are listed in
  `validation.json` and make the rows limited.
- No name is matched fuzzily and no stop is guessed.

## Days and calendars

- The working day is the first Tuesday to Thursday after the export date that is not a
  public holiday and not in 20 December–6 January or July–August; the Sunday is the
  following Sunday under the same rule. Explicit days override the rule.
- A journey runs on a day when its NeTEx operating period has the day bit set **and** its
  JDF timetable version is valid on the day. A line with no version valid on the day is
  reported (`bus_lines_not_valid_on_day`) and makes the counts lower bounds; so does a
  JDF line missing from the NeTEx export.
- A rail update replaces the base train with the same `TR/…` identifier on the days the
  update runs.
- Stop times must not decrease along a journey. A drop of more than 12 hours is read as
  passing midnight without a recorded day offset; a smaller drop excludes the journey,
  and both cases are counted in `validation.json`.

## What the run computes

For each day, destination, direction (to the destination and back) and origin (the
municipality and each RÚIAN part):

- the number of connections: Pareto-optimal journeys (no other journey leaves later and
  arrives no later) with at most one transfer, split into direct and with transfer;
- the first and last departure and the shortest scheduled travel time;
- how many journeys take about as long as the fastest one of that row (up to 10 minutes
  longer, including the fastest one itself), 10 to 30 minutes longer and more than
  30 minutes longer. There is no limit on travel time, so these counts show how many of the
  connections are slow detours. The travel time runs from departure to arrival including
  the wait for the transfer. The bands are relative: read them with the shortest time.

A part can have more connections than the whole municipality. The journeys from all stops
of the municipality are compared with each other, so a journey from one part is dropped
when another stop of the municipality offers a later departure with the same or an earlier
arrival. The published page explains this only when it happens in the shown data.

The origin is any mapped stop or station in the municipality (part); the destination is
any mapped stop or station in the destination municipality. A transfer takes at least
3 minutes at the same stop or station and 10 minutes between two stops or stations of
the same municipality, so bus and rail combine only within one municipality. Walking
distances are not modelled.

Default destinations are the regional capital, the district town and the three most
frequent outbound commuting destinations of a validated commuting run.

## Rules

- A connection count of zero is an observed zero only when both the origin and the
  destination have mapped stops; otherwise the row is `unavailable` with no findings.
- Every count is also calculated as if the unassigned stations near the municipality, the
  part or the destination belonged to it. If the result differs, the row carries
  `some_nearby_stations_not_assigned`: a positive count is published as incomplete and a
  zero becomes `unavailable`. If it does not differ, the count (also zero) stands.
  `validation.json` lists the unassigned stations with trains on the days.
- Rows are `validated_with_limitations`; the `limitations` column says when rail data are
  unavailable, when lines are not counted on the day and when stops of the municipality
  have no part.
- Scheduled supply on one day is not service quality, punctuality, ridership or fares.
  Boarding and alighting restrictions of long-distance buses are not modelled.

## Outputs

`parameters.json`, `run_identity.json`, `sources.json`, `validation.json`,
`evidence.json`, `transport_connections.csv`, `transport_stops.csv` and `report.md`, plus
`execution.json`. The analytical fingerprint covers the municipality, destinations, days,
transfer rule, source hashes, the commuting run fingerprint, code hashes and framework
version; reuse requires every recorded file hash to match.

## Composition and publication

Compose it with `--domains transport` (or `all`); `--transport-run` selects an explicit
validated run and `--transport-cache` overrides the cache. Every metric is gated through
the composition consumption policy and a value without its own finding is unavailable.
`publish-composition` adds the page `spojeni.html` (topic „Lidé“) with one table per
direction and destination, the municipality parts, a CSV export and the caveat on every
surface.
