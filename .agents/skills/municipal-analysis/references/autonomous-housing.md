# From a question to autonomous historical housing analysis

For a question about historical residential construction, housing stock, building age,
technical infrastructure, census comparisons or housing peers, resolve the official
municipality and run from a separate municipality workspace:

```sh
municipal-framework housing Mohelnice --district Šumperk --from 2011 --through 2025 \
  --out runs/housing --cache .municipal-cache/cz-housing \
  --demography-cache .municipal-cache/cz-demography
```

The command first builds or reuses the validated autonomous demographic run (population,
migration and MOS completed-dwelling indicators), then acquires official Census 2021
open-data CSV datasets, official SLDB 2011 houses/dwellings (`SLDB_DOMYBYTY.CSV`) and
households (`SLDB_DOMACNOSTI.CSV`) archives, the official RSO06 historical census series
from `data.csu.gov.cz`, and the official ČSÚ BVZ table 14 municipal completions workbook
for 1997–2025 into the content-addressed cache. Use `--offline` with verified cache
objects, `--refresh` for new vintages, `--peers auto|none|CODE,...`, `--peer-min`/
`--peer-max` and repeatable `--period START-END`. A clean workspace requires no manual
input files. Inspect `checkpoint.json`, `validation.json`, `evidence.json`,
`parameters.json`, `sources.json`, `run_identity.json`, `execution.json` and Czech
`report.md` with the CSV tables:

- `annual_construction.csv`, `construction_periods.csv`,
  `construction_migration_associations.csv` — annual completed dwellings (total,
  family houses, apartment buildings, other), per-metric statuses, intensity per 1,000
  using positive demographic exposure, population/migration, configurable periods using
  validated opening-year population and break/rejection propagation, and descriptive
  associations parameterized to the requested range including observed zeros (never
  causal). Reconciliation conflicts between validated demographic panels isolate the
  affected dependency chain (population/exposure/completion/migration), clear affected
  metrics and never mix panels or revive quarantined values; independent valid fields
  keep explicit statuses. 2025 BVZ is separate, limited due to RÚIAN method break, and
  MOS/BVZ overlap discrepancies are disclosed.
- `census_dwellings.csv`, `census_buildings.csv` — Census 2021 total/usually occupied/
  usually unoccupied dwellings and houses by type and occupancy with canonical
  metadata; statistically unoccupied dwellings are not immediately available housing.
- `census_households.csv` — official 2021 household types/sizes/member counts and
  documented 2011 household categories with hierarchy validation and duplicate-
  municipality quarantine; hierarchy rejection stays rejected (not unavailable) and
  rejected values cannot produce calculated historical change; preserve unknown,
  unavailable and denominator states.
- `census_building_age.csv` — official 2021 occupied building/dwelling
  construction/reconstruction period codes and mean house age, plus official 2011 age
  bands with residual/denominator validation, duplicate quarantine and supported type/
  category identities (category <= occupied denominator; non-exhaustive remain allowed).
  Periods are not exact original construction dates; age is not technical condition and
  detailed 2011↔2021 comparisons are limited original-territory interpretations, not
  like-for-like. Missing/rejected age components make harmonized bands unavailable or
  rejected without failing other families, years or municipalities.
- `census_housing_characteristics.csv` — building/dwelling water, gas, sewerage, heating,
  primary energy, wall material, floors, elevator, dwelling counts, ownership, legal
  use, floor area, rooms and residents; missing information is not absence and census
  observations are not current infrastructure capacity. Officially non-exhaustive
  wall-material and dwelling-count categories are limited, not rejected.
- `historical_census.csv`, `historical_comparisons.csv` — official RSO06 historical
  population and house counts plus limited-interpretation 2011→2021 age-band, tenure and
  household composition comparisons with explicit opening/closing/denominator source
  provenance. Validate integral counts, official reference-date codes and territory
  validity; leave 2001↔2011 population changes uncalculated because registered and usual
  residence differ; 2011 original territorial structure is not harmonized and detailed
  changes are explicitly limited, not like-for-like.
- `peer_membership.csv`, `census_peer_membership.csv`, `peer_comparison.csv`,
  `peer_validation.csv` — adaptive population-band or explicit peers honoring user
  min/max for the 2021 census cohort, annual fixed/dynamic cohorts, normalized metrics
  (stock, occupancy, per-1,000, household size/composition, age shares, ownership,
  tenure and technical shares), min/quartiles/median/max/percentile and separate
  eligible/observed/missing/invalid/limited coverage including zero cohorts.

Validation covers municipality and demography dependency identity/status and dependency-
chain reconciliation isolation, source integrity, duplicate/conflicting rows and
quarantine (including SLDB 2011 municipalities), finite nonnegative/integral values,
official code validation, category/hierarchy/occupancy totals, non-exhaustive category
handling, cross-source and age denominators, missing/unknown versus observed zeros,
source failure isolation, peer coverage and core-focus usability failure. Evidence
findings cite direct manifest sources or resolvable dependency references: occupancy,
age, tenure, household, historical endpoint/denominator and BVZ/MOS sources; RSO06 is
identified as the dated census cohort selection source and missing coverage is not
reported as a verified peer comparison. `validation.json` preserves per-metric issue
statuses; rejected observations are excluded from benchmarks, periods, associations,
evidence values and report values. Checks run without spatial optional dependencies when
not requested. Do not implement future housing demand, household projections,
replacement forecasts, affordability, real estate prices, spatial capacity, land
availability or web publication. Keep municipality findings and narratives in the
municipality workspace and `publication_approval` pending.

## Rules that always apply

- Keep buildings, dwellings, households and residents distinct.
- Compare peers only with identical definitions.
- Verify the exact checkpoint inventory and keep analytical and execution identity apart.
