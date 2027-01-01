# Demography, migration and housing

## Accounting

- Population change = natural change + net migration + census/other residual. Census
  rebasing (2001, 2011, 2021) and territorial changes are the residual, never observed
  growth or decline.
- Rates per 1,000 use the published mid-year population; fall back to the mean of adjacent
  year-end counts only outside breaks. Name the denominator in every output.
- Five-year averages need five consecutive, unbroken years.

## Migration

- Show both gross flows next to net migration. For peer-relative claims compare each gross
  flow against a justified peer distribution. A place-only study can describe absolute flows.
- Keep apart: domestic flows (ČSÚ mobility origin–destination), the derived international
  remainder (`international_migration.csv`, from 2021), citizenship, commuting and registered residence.
- Counts are registered moving events, not persons. Flows do not reveal motives.
- Age-specific emigration rates use the origin population at risk; destination-normalised
  immigration intensity is not a propensity of destination residents.
- Age margins and origin–destination pairs are separate products. A claim about who moves
  where needs jointly classified age × destination data; if unavailable, specify a custom
  ČSÚ request instead of combining margins.

## Housing

- Completions per 1,000 inhabitants; the 2025 completion series follows a new RÚIAN-based
  method — flag periods that include it.
- Census housing and households (2001, 2011, 2021) use different residence definitions;
  separate definition change from real change.
- Stock growth during population decline is described through household size and
  occupancy, without causal claims.
