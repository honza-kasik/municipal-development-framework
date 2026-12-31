# From a question to autonomous conditional housing demand scenarios

For conditional housing demand, construction requirements, household/occupancy scenarios,
replacement/activation assumptions, migration-capacity diagnostics or population-target
housing requirements, run from a separate municipality workspace:

```sh
municipal-framework demography "Mohelnice" --district "Šumperk" \
  --from 2010 --through 2025 --to 2040 --out runs/demography
municipal-framework housing "Mohelnice" --district "Šumperk" \
  --from 2011 --through 2025 --out runs/housing \
  --cache .municipal-cache/cz-housing --demography-cache .municipal-cache/cz-demography
municipal-framework housing-demand "Mohelnice" --district "Šumperk" \
  --runs-root runs --out runs/housing-demand --offline
```

`housing-demand` does not download sources or create its dependencies itself. In an empty
workspace, first acquire/validate the demography projection run and the autonomous housing
run using the commands above (or `--demography-run` / `--housing-run` explicit overrides).
`--to YEAR` selects/clips a compatible horizon; `--assumptions FILE` provides a JSON
configuration for assumptions, profiles, stock scenarios, sensitivities, construction
scenarios and population targets; repeatable `--population-target VALUE` adds user-defined
horizon targets; `--offline` uses only existing validated runs.

Inspect `checkpoint.json`, `validation.json`, `evidence.json`, `parameters.json`,
`sources.json`, `run_identity.json`, `execution.json` and Czech `report.md` with:

- `baseline_stock.csv`, `baseline_assumptions.csv`, `household_structure.csv`,
  `building_age_structure.csv`, `historical_construction_intensity.csv` — observed Census
  2021 counts, distinct households/dwellings/residents, reconstructed modelled opening
  stock and explicit assumptions. Census stock is a reference-date observation, not a
  current-year stock measurement; demolition/conversion/occupancy-change flows are
  unavailable and never zero observations. Building age is contextual only.
- `demand_scenarios_annual.csv`, `constant_population_baseline.csv`,
  `constant_occupancy_density_baseline.csv`, `horizon_summary.csv` — conditional annual
  and horizon household, occupied-dwelling and construction requirements across all
  validated demographic scenarios, configured household/occupancy profiles and stock
  scenarios. Households are not equated with dwellings; effective households per occupied
  dwelling permits multiple households per dwelling. Unsupported age-specific household
  formation rates are not applied; flat baseline singleton share plus explicit factors is
  used.
- `construction_requirements.csv`, `housing_stock_development.csv`,
  `replacement_activation_scenarios.csv` — additional occupied requirements, gross new
  construction, conversions, reuse, losses and replacement need, with stock-flow and
  cumulative identities checked. Zero loss/activation are explicit assumptions; report new
  construction as a range by the yearly loss in `sensitivity.csv`, never as one number; activation
  is only the configured share of Census 2021 unoccupied dwellings and never assumes all
  are available.
- `construction_comparison.csv`, `construction_supply_annual.csv`,
  `historical_intensity_comparison.csv` — required average annual construction and
  intensity vs historical observed intensity (method-break/incomplete years excluded),
  specified construction scenarios (including historical continuation), conditional
  surplus/deficit and accommodation capacity. Construction scenarios never generate
  population or migration; capacity is conditional, not predicted migration.
- `migration_turnover.csv`, `migration_scenario_comparison.csv` — aggregate-only
  conditional turnover equivalents and alternative demographic scenario comparisons.
  Migration is already included in demographic scenarios; turnover is explicitly
  non-additive, no domestic/international split is fabricated, and double-counting is
  prevented.
- `population_target_scenarios.csv` — conditional requirements for user-defined horizon
  targets by scaling the reference age structure; not an independent cohort forecast.
- `sensitivity.csv`, `sensitivity_definitions.csv`, `scenario_definitions.csv` —
  independently configurable conditional contrasts for household size/occupancy density,
  replacement rates, activation, future construction intensity/capacity and opening-stock
  uncertainty, with actual effective options and base values for recomputation. These are
  not statistical confidence intervals.

Validation checks dependency inventory/hashes/state/municipality/identity manifests and
horizon compatibility, accepted required opening-bridge years, same-date annual population
overlap with selected demography (territorial-break years skipped; March census never
forced equal to December annual stock), opening-stock reconciliation and break bounds,
Census 2021 units/reference dates, household and dwelling identities, parameter bounds and
flat-rate policy, unavailable scenario isolation, stock-flow identities, historical
contiguous-window/exposure-status coverage, evidence source referential integrity,
terminal failure rejection and analytical/execution identity separation. Dependency
analytical identity uses only normalized analytical file hashes (legacy demography/housing
contracts exclude `execution.json` explicitly); full upstream artifact inventories and
execution metadata live only in `execution.json`. Fixed construction supply simulation
maintains occupied/reusable/other-unoccupied stock, follows released_units_reusable_share,
uses gap-limited conversions, reports unmet requirements explicitly, and labels
construction capacity separately from physical stock and predicted migration. Horizon
opening household counts come from scenario-specific formation in the opening year. Impossible assumptions must raise; missing
core baseline/input must not be substituted by zero. Keep municipality findings in the
workspace. Do not implement spatial capacity, development-area assessment, land
availability, housing affordability, real-estate prices or web publication, and never
describe conditional requirements as market demand, financially feasible construction or
legally available development capacity.

## Rules that always apply

- Do not infer demolition, condition, renovation or lifetime from building age.
- Keep the absolute number of completions next to every intensity.
- Evidence IDs are unique. Verify checkpoint reuse, tamper detection and offline replay.
