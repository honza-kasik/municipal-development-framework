# Population development compared with similar-sized municipalities nearby

`municipal-framework population-peers` answers how the population of a municipality
developed compared with similar-sized municipalities nearby: whether it grew, lost
residents or attracted newcomers more or less than its regional peers. Run it from a
municipality workspace:

```sh
municipal-framework population-peers Litovel --district Olomouc --from 2000 --through 2025
```

`--offline` uses only verified cached sources and `--refresh` fetches new snapshots. The
default cache is the shared demography cache `.municipal-cache/cz-demography`, so the
nationwide MOS files already pinned by `municipal-framework demography` are reused. The
domain has no analytical dependencies.

## Sources

| Source | Use |
| --- | --- |
| ČSÚ MOS annual files `mos_data_{year}.csv`, indicator codebook and territory register | population on 31 December, published mid-year population, births, deaths, immigration, emigration and registered area of every municipality |
| ČÚZK RÚIAN state-level basic data `{day}_ST_UZSZ.xml.zip` (latest month end) | official definition point of every municipality, EPSG:5514 |

The RÚIAN file must be a full (`Plna`) valid-records (`Platne`) `ST_UZSZ` batch in
exchange-format version 3; anything else is rejected. It is parsed with the Python
standard library, so the base installation works without the optional spatial extras.
Points outside the plausible extent of Czechia are treated as missing.

## Peer selection

- **Size:** the adaptive 50–150 % population band shared with the finance and housing
  peer selectors, applied to the population on 31 December of the first year (`--from`).
- **Distance:** straight-line distance between definition points in EPSG:5514. The radius
  starts at `--radius-km` (default 30) and grows by `--radius-step-km` (default 10) until
  at least `--min-peers` (default 10) municipalities qualify or `--max-radius-km`
  (default 100) is reached. Fewer peers at the maximum radius is reported as
  `below_minimum_peers`.
- **Fixed membership:** the same peers for the whole window. A municipality is excluded
  when it is missing from the territory register in any year or when its registered area
  changes by at least `--area-break-pct` per cent (default 1) in one year. Smaller annual
  area changes are cadastral revisions; the largest one is recorded but does not exclude
  the peer. District or ORP reassignments are recorded, not excluded.
- `peer_membership.csv` lists every candidate in the population band within the maximum
  radius with its distance, baseline population, membership and exclusion reason.

## Comparison

- Births, deaths, natural change, immigration, emigration and net migration per 1 000
  residents, always with the published mid-year population as denominator, and a
  population index (first year = 100). Absolute counts are not compared.
- Per year the median and quartiles are published only when at least
  `--distribution-threshold` (default 8) peers have a value; otherwise only the named peer
  values in `peer_series.csv` are given (`statistics = named_peers_only`).
- Missing values stay unavailable, never zero. A territorial change of the focus
  municipality in the window is reported as a limitation with its year.

## Outputs

`parameters.json`, `run_identity.json`, `sources.json`, `validation.json`,
`evidence.json`, `peer_membership.csv`, `peer_series.csv`, `peer_comparison.csv` and
`report.md`, plus execution-only `execution.json`. The analytical fingerprint covers the
municipality, window, options, source hashes, code and framework version; the checkpoint
is reused only when every analytical file matches its hash.

## Composition

`compose --domains population-peers` (or `all`) selects a validated run whose window
equals the selected demographic history window, or the requested `--from`/`--through`
window without demography, and otherwise executes a new run with the demography cache.
Every comparison value, peer value and the peer count pass through the composition
evidence gate; a value without its own finding is never consumable, and the member list is
published only when the peer count is usable.

## Interpretation boundary

The comparison is descriptive context. It does not explain why a municipality grew or
declined, distance is not travel time, and the census rebasing of 2001, 2011 and 2021
affects the population index of every municipality.
