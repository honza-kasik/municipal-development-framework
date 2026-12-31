# Autonomous conditional housing demand and residential development scenarios

`municipal-framework housing-demand` turns validated autonomous demographic scenarios and
validated autonomous housing evidence into conditional housing-demand and residential
construction scenarios. It reuses the household-anchor and dwelling-year accounting model
extracted from Litovel v datech (`housing_model.py`, `housing_scenarios.py`) and the
framework's dependency resolution, source, evidence, validation and analytical-identity
contracts. Results are conditional model estimates, not observations, market demand,
financial feasibility or legally available development capacity.

## Execution and clean-workspace dependencies

Run from a separate municipality workspace. `housing-demand` only consumes existing
validated runs and never downloads sources itself. In a clean workspace create the
dependencies first:

```sh
municipal-framework demography "Mohelnice" --district "Šumperk" \
  --from 2010 --through 2025 --to 2040 --out runs/demography
municipal-framework housing "Mohelnice" --district "Šumperk" \
  --from 2011 --through 2025 --out runs/housing \
  --cache .municipal-cache/cz-housing \
  --demography-cache .municipal-cache/cz-demography
municipal-framework housing-demand "Mohelnice" --district "Šumperk" \
  --runs-root runs --out runs/housing-demand --offline
```

`housing-demand` automatically discovers validated compatible demography and housing runs
under `--runs-root`; use `--demography-run` and `--housing-run` for explicit overrides,
`--to YEAR` to request/clip a horizon, `--assumptions FILE` for a JSON assumption set,
`--population-target VALUE` (repeatable) for user-defined horizon population targets and
`--offline` for deterministic reproduction from existing validated runs. The demography run
must contain a complete validated projection to the requested horizon; the housing run must
cover Census 2021 through the demography opening year. A demography run selected with an
older opening year than the latest available is retained with an explicit limitation only
when required for the requested horizon. Outputs go to `--out/results/<analytical-fingerprint>`
with `checkpoint.json` in `--out`.

## Baseline and statistical units

The baseline keeps residents, households, occupied dwellings, unoccupied dwellings and
total dwellings separate; one household is not assumed to equal one dwelling.

- Observed Census 2021 values from the selected housing run: total/usually occupied/usually
  unoccupied dwellings, housekeeping households, single-person households, household
  members, residents in dwellings, mean household size, mean residents per occupied
  dwelling, population and household structure, and contextual building-age structure.
- Historical construction intensity comes from accepted annual completions in the housing
  run before the opening year, using one contiguous calendar window ending at the latest
  accepted completion year (missing/rejected/method-break years stop the window instead of
  being skipped). The default maximum length is 10 years. Population exposure is used only
  when its `population_exposure_status` is accepted for every window year; otherwise the
  independent absolute completion mean is retained and combined intensity is withheld.
  Exposure statuses, territorial/method-break years, rejected years and completion and
  denominator source IDs are exported. Historical intensity uses summed published
  population exposure; projected required intensity uses mean projected closing population
  and both bases are labelled separately.
- Reconstructed opening stock is explicitly modelled: Census 2021 stock plus accepted
  completions in complete calendar years 2022 through the opening year, plus an explicit
  share of 2021 completions after the 2021-03-26 census date (280 of 365 days, completions
  spread evenly over the year), plus an
  explicit annual other-net stock assumption. Harmonized demolition, conversion and
  occupancy-change observations are unavailable and are not replaced by observed zeros.
  All bridge method/territorial break years and limited completions are disclosed; a bridge
  crossing a territorial or method break exposes a conditional reference and a lower bound
  excluding accepted break-year additions rather than an unqualified harmonized sum.
- Census total population and residents living in dwellings are distinct universes; the
  published mean residents per occupied dwelling is taken from its source and is not
  checked against total census population divided by occupied dwellings. Census March
  reference stock is contextual and not compared for equality with December annual stock.
- The opening household anchor uses the Census 2021 household/member/singleton/occupied
  counts and effective households per occupied dwelling. Verified local age-specific
  household formation rates are unavailable, so the model uses a transparent flat baseline
  singleton share with explicit formation/occupancy factors rather than unsupported
  age-specific headship rates. Demographic projection age structure enters population and
  adult-share validation.
- The physical stock bridge is arithmetic-checked; a failed baseline observation or
  impossible anchor produces terminal `validation_failed` with rejected evidence findings
  and no zero substitution.

## Conditional scenario model

For each validated demographic scenario from the demography run (plus the synthetic
constant-population baseline), every configured household-assumption profile and stock
scenario is simulated with `housing_model.formation` and `housing_model.dwelling_year`:

1. `formation` converts projected age-structured population into households and occupied
   dwelling requirements. The average household size changes by a pace per year since the
   2021 census, so a year has the same value in every run, whatever its last year is. The
   share of the change that belongs to households of two and more comes from the same
   national census series; the rest is more people living alone. Effective households per
   occupied dwelling stay as in 2021.
2. `opening_dwelling_stock` and `dwelling_year` book physical stock once: occupied
   requirement, useful unoccupied/reusable units, other unoccupied units, constructed
   units, conversions, losses and occupancy release. The stock-flow identity
   `closing = opening + constructed + conversions - losses` is checked every year.
   Scenario-specific opening households are carried from `formation` in the opening year into
   annual and horizon outputs so horizon household change uses the true modelled opening
   household count, not the first projected year.
3. Fixed construction-supply simulations maintain occupied, reusable and other-unoccupied
   stock explicitly. Released occupied dwellings follow the same
   `released_units_reusable_share` policy as the requirement model (non-reusable releases
   enter other unoccupied stock and are never available); conversions are gap-limited up
   to the same cap; unused newly constructed units enter reusable newly built vacancies
   as an explicit conditional supply assumption; unmet occupancy requirements are
   reported explicitly and never hidden as occupied stock. Capacity is occupied plus
   reusable available stock, not total physical stock.

Three default profiles say how the average household changes
(`household_pace.py`):

| Profile | Change per year | Source |
| --- | --- | --- |
| `households_as_in_2021` | none | 2021 census |
| `long_term_pace` (main) | about -0.6 % | members per household in Czechia, censuses 1991–2021 |
| `recent_pace` | calculated | residents per occupied dwelling in the municipality, censuses 2011 and 2021 |

`recent_pace` uses the national change of 2011–2021 when the local one is not reliable: below 5,000
residents in 2011, without the 2011 data, after a boundary change in 2012–2021 (residents of 2011
are published for the current territory, dwellings for the original one), or above 2 % a year (the
273 larger municipalities range from -1.6 % to 0.4 %). None of the profiles is a
forecast, so they are shown together. To use another pace, add a profile with
`household_size_change_per_year` (a fraction, for example `-0.004`) and select it with
`baseline_profile`. The former `..._2040` percentages are rejected with a message, and a run
calculated with them is not reused.

Default stock scenarios cover explicit zero
replacement/activation, replacement maintenance, partial activation of Census 2021
unoccupied dwellings, and replacement plus activation. Conversions and reduced reuse of
released units have no source for a default; `annual_conversion_rate` and
`released_units_reusable_share` remain available as own assumptions. Zero replacement and zero activation are explicit assumptions, never
observations. The activation share is capped by Census 2021 unoccupied dwellings and never
assumes all statistically unoccupied dwellings are available.

Additional outputs cover:

- **Construction requirements:** annual/cumulative additional occupied-dwelling
  requirements, gross new construction, reusable units, conversions and losses; average
  annual construction intensity required to the horizon (mean projected closing
  population basis) and comparison with historically observed intensity (summed published
  mid-year exposure basis), with absolute annual and intensity ratios reported separately;
  a specified construction supply comparison with explicit unmet requirements, stock
  buckets, conditional occupied-dwelling surplus/deficit and accommodation capacity.
- **History and replacement:** continuation of observed historical construction rates
  excludes method-break and incomplete years; building-age structure is contextual only
  and never used to infer demolition, technical condition, renovation need or remaining
  lifetime.
- **Migration and capacity:** demographic scenarios already include migration, so it is
  never added to their requirements. No domestic/international split is fabricated when the
  demographic source has only aggregate flows. Alternative demographic scenarios are compared
  with the preferred scenario without double-counting.
- **Population targets:** user-defined horizon population targets scale the preferred
  reference age structure linearly to the target, then apply the same household/dwelling
  accounting; this is a conditional scenario, not an independent cohort projection.
- **Sensitivity:** independent conditional variants cover household size/occupancy density,
  dwelling-stock replacement rates, activation of unoccupied dwellings, future construction
  intensity/accommodation capacity and reconstructed opening-stock uncertainty. The
  unexplained yearly change of the opening stock is 0.05 % of the Census 2021 stock, so it
  is in proportion to the municipality. Actual
  effective options, overrides, base values and outputs are exported for independent
  recomputation. These are conditional assumption contrasts, not statistical confidence
  intervals.

## Validation, evidence and identity

- Dependency validation checks checkpoint inventory, output hashes, state/validation
  status agreement, municipality identity, demography opening/horizon contract and opening
  stock reconciliation, and housing coverage of Census 2021 through the opening year.
  Tampered or incompatible dependencies are rejected; explicit overrides report the reason.
- Validation checks Census 2021 reference dates, population/household/occupied-dwelling
  counts and units, positive denominators, household/member ordering, household and
  dwelling distinction, parameter bounds (finite fractions, nonnegative rates, positive
  factors, valid targets, flat singleton rate only), unavailable-scenario isolation,
  stock-flow and cumulative identities, evidence source referential integrity and core
  usability. Impossible assumptions raise `ValueError`; terminal validation failure writes
  a `validation_failed` checkpoint and rejected evidence with cleared values before raising.
- Evidence findings use deterministic unique IDs and cite concrete source IDs from the
  selected housing/demography manifests or resolvable dependency references
  (`demography:<fingerprint>`, `housing:<fingerprint>`). Missing coverage is not reported
  as a validated scenario.
- Dependency validation verifies full artifact inventories and hashes and housing
  identity against parameters, validation, evidence and run-identity manifests. Downstream
  analytical identity includes only normalized dependency analytical-file hashes, never
  upstream `execution.json`: dependency execution metadata and full artifact inventories
  are retained only in `execution.json`. Legacy demography and housing checkpoints use an
  explicit analytical-files contract excluding `execution.json`; housing checkpoints with
  `analytical_files` must match all non-execution artifacts. Independently re-executed or
  metadata-altered upstream runs with identical analytical artifacts produce identical
  downstream analytical fingerprints and file hashes; only downstream `execution.json` and
  artifact hashes differ.
- Analytical identity covers normalized municipality/horizon, dependency fingerprints and
  normalized analytical-file/source hashes, model assumptions/definitions, code and
  runtime. Invocation paths, offline mode, explicit dependency paths and discovery
  rejection records live only in `execution.json`. Reuse verifies the exact analytical
  inventory and hashes; tampered or extra files and stale failed checkpoints invalidate
  reuse.

## Outputs

Analytical outputs include `baseline_stock.csv`, `baseline_assumptions.csv`,
`household_structure.csv`, `building_age_structure.csv`,
`historical_construction_intensity.csv`, `demand_scenarios_annual.csv`,
`constant_population_baseline.csv`, `constant_occupancy_density_baseline.csv`,
`construction_requirements.csv`, `housing_stock_development.csv`,
`replacement_activation_scenarios.csv`, `construction_comparison.csv`,
`construction_supply_annual.csv`,
`migration_scenario_comparison.csv`, `population_target_scenarios.csv`,
`sensitivity.csv`, `sensitivity_definitions.csv`, `scenario_definitions.csv`,
`horizon_summary.csv`, `historical_intensity_comparison.csv`, `evidence.json`,
`validation.json`, `parameters.json`, `sources.json`, `run_identity.json`, Czech
`report.md`, plus execution-only `execution.json` and the workspace `checkpoint.json`.

`evidence.json` admits every conditional horizon row of `horizon_summary.csv` (all
household profiles × stock scenarios × demographic scenarios) as
`HDB-SCENARIO-{scenario}-HORIZON-{POPULATION|HOUSEHOLDS|OCCUPIED-DWELLINGS|ADDITIONAL-OCCUPIED|GROSS-CONSTRUCTION|CUMULATIVE-LOSSES}`
with `demographic_scenario`, `assumption_profile`, `stock_scenario` and the place of the
value in the annual table (`file`, `column`, `row_key` with the scenario, and `year`), plus
the derived `...-HORIZON-PERSONS-PER-HOUSEHOLD`
(horizon population / horizon households). The annual rows of
`demand_scenarios_annual.csv` are the basis. Each of these entries holds for all years from
`first_year` to `last_year`, and `value` is that of `year`, the last one. A composition to an
earlier target year takes the values from the annual rows, so a longer run gives the same
result and evidence as a run that ends in that year (`housing_summary.py`). Sensitivities,
construction comparisons and population targets have evidence only for the last year of the
run and are unavailable for an earlier one. Households, occupied dwellings and residents
stay distinct units; a negative additional requirement means fewer occupied dwellings,
not demolition. Each horizon sensitivity has a gross-construction delta (`...-DELTA`)
and an occupied-dwelling delta (`...-OCCUPIED-DELTA`) carrying the dimension, label,
parameter, changed and base values and the baseline scenario; an unavailable delta stays
null, never zero (issues #39, #31). Numerical results are unchanged.

No source gives a reliable yearly loss of dwellings: between the censuses it cannot be told
apart from formerly unoccupied dwellings that became occupied. The website therefore shows
new construction as a range by the yearly loss (`publication_pages/housing_construction.py`),
not as one number. The percentages are examples, not estimates for the municipality.

`parameters.json` states `analytical_contract_version`. Runs of another version are not
reused: calculate the housing need again, then the capacity that compares with it and their
composition. A finished composition with such a run cannot be published again.

## Validation case

The numbers below come from the version that introduced this domain, including default
variants that no longer exist.

**Mohelnice** (540471, opening 2025, horizon 2040, automatic dependencies):
Census 2021 panel: 9,104 residents, 4,597 total / 4,070 occupied / 527 unoccupied
dwellings, 4,307 households, 1,662 single-person households, 9,063 household members,
mean household size 2.10, mean residents per occupied dwelling 2.19, households per
occupied dwelling 1.058. Reconstructed opening 2025 stock: 4,850.75 modelled physical
dwellings (conditional lower bound 4,749.75 excluding 2022 territorial-break and 2025
method-break bridge completions), 4,419.60 modelled occupied requirement, 4,676.96
modelled households and 431.15 other unoccupied dwellings; historical construction
intensity 41.7 completions/year and 4.48 per 1,000 (2015–2024 contiguous window; exposure
statuses accepted; limited by territorial break in 2022). Same-date annual population
overlap with housing is consistent for 13 years; 2013 and 2022 are skipped as
territorial-break references. Recent demographic scenario: 12,636.54 residents, 5,978.21
households, 5,649.24 occupied dwellings, modelled opening households 4,676.96 and horizon
households 5,978.21 (+1,301.25; corrected from first-projection-year basis), +1,229.65
additional occupied requirement = same cumulative gross new construction, required 7.21
per 1,000/year under mean projected closing population. The absolute annual construction
ratio is 1.97× historical average (required 81.98 vs historical 41.7 completions/year);
the intensity ratio is 1.61× historical intensity (7.21 vs 4.48 per 1,000) and uses a
different denominator basis. Stress: 7,042.02 residents and 3,148.18 occupied dwellings
with no gross construction requirement; zero migration: 9,169.05 residents / 4,099.08
occupied; constant population: 9,886 residents / 4,419.60 occupied, zero new construction. Recent profiles: declining household size 6,231.87 occupied (+1,812.27
construction), higher formation 6,235.61, shared occupancy 5,097.68. Stock variants for
recent: replacement maintenance 406.52 losses / 1,604.94 gross construction; 25 %
activation 131.75 reuse / 1,097.90 gross construction; conversion 0.1 % 68.95 conversions
/ 1,160.69 gross construction; replacement + activation 397.74 losses / 130.98 reuse /
1,473.95 gross construction. Historical continuation supplies 625.5 cumulative units
(-604.15 vs required gross; capacity 11,285 residents vs 12,637 required). Analytical
fingerprint `b432b215ad6db08979bc8e31d7bf3863cbc5a32d5783b9bb6194efd83ec8711b`
reproduced identical analytical files across fresh offline runs and a freshly installed
wheel; only execution-dependent artifact hashes differ.

**Telč** (588024, opening 2025, horizon 2040): Census 2021: 5,174 residents, 2,709 / 2,086
/ 623 dwellings, 2,237 households, 794 single-person, 4,995 household members, mean
household size 2.23, mean residents per occupied dwelling 2.35, 1.072 households per
occupied dwelling. Reconstructed 2025 stock 2,727.0 physical (conditional lower
bound 2,724.0 excluding 2025 method-break completions), 2,058.18 occupied requirement,
2,207.17 households; historical intensity 8.0/year and 1.51 per 1,000 (2015–2024
contiguous window; exposure statuses accepted). Same-date annual population overlap is
consistent for 2012–2025; 2011 is skipped as a territorial-break reference. Recent
scenario: 4,428.77 residents, 1,914.80 households, modelled opening households 2,207.17,
horizon households 1,914.80 (-292.37; corrected from first-projection-year basis),
1,785.55 occupied dwellings, -272.63 additional occupied requirement and zero gross
construction; stress: 3,206.07 residents / 1,292.59 occupied; constant population: 5,105
residents / 2,058.18 occupied. Declining household size reduces the decline to -85.88
occupied requirement; shared occupancy -447.69. Replacement maintenance causes 197.52
losses but no gross construction need under declining occupancy; historical continuation
supplies 120 units (capacity 5,402.6 vs 4,428.8 required). Analytical fingerprint
`7afe3bf6b3bd8582ec106b788daca76eabbfd30dd93e5c231c839539c116767a`; validation
`complete_with_limitations`, 3 issues (dependency limitations and 2025 opening-bridge
method break), 4,050 stock-flow rows checked and passed.

## Limitations and excluded scope

Harmonized observed demolition/conversion/occupancy-change flows are unavailable and are
modelled only through explicit assumptions. Local verified age-specific household
formation rates are unavailable; no unsupported rates are applied. Statistically
unoccupied dwellings are not assumed available, building age is not technical condition
or a replacement forecast, and construction scenarios do not induce population or
migration. Spatial capacity, development-area assessment, land availability, housing
affordability, real-estate prices and web publication are out of scope. Conditional
requirements are not market demand, financially feasible construction or legally
available development capacity.
