# Conditional fiscal implications of demographic scenarios

## Gap analysis

| User requirement | Earlier workflow | Autonomous fiscal-scenario workflow |
| --- | --- | --- |
| Reuse validated autonomous outputs | Each domain ran independently | `municipal-framework fiscal` scans verified checkpoints under `--runs-root`, checks complete file inventories, mutually consistent checkpoint state and validation status, run-identity/inventory consistency, municipality identity and supported contracts, then selects compatible demography, finance and RUD runs by documented vintage/horizon policy; explicit runs override selection after the same checks. Requested `--to` horizons are honored and clipping is recorded; alternatives, decisions and rejection reasons are recorded. |
| Recalculate rather than extrapolate | Marginal ±1 resident effects existed only within individual RUD periods | Every projected population and scenario is passed through full RUD share recalculation using all annex records, national denominators, progressive/city coefficients, the 10 ha cap and raw-area bounds. A one-resident marginal effect is never extrapolated into a multi-year scenario. |
| Verify the monetary tax base | Legacy national collection workbook in million CZK | The official Financial Administration statutory gross-revenue workbook by category is authoritative. The legacy series is compared in `tax_base_comparison.csv`; VAT scope differences, DPPO/withholding reclassification with invariant combined sum and hazard-tax exclusion are documented and resolved. Empty overlap is unavailable, partial overlap is explicitly partial, and the selected tax-base year must be covered; mismatches or uncovered base years fail validation. |
| Separate uncertainty and assumptions | Not available | A constant-population baseline, annual and cumulative differences, explicit assumptions for national population, other municipalities, school criterion, employment, cadastral area and tax base, and separate sensitivities are emitted with actual alternative inputs and unique evidence IDs. Requested/available/unavailable/bounded years and annual/cumulative statuses are distinct; full-horizon bounds remain unavailable when any year is missing, and terminal validation failure rejects all evidence. |
| Preserve provenance and offline replay | Not available | Dependency fingerprints and source IDs enter evidence and run identity; normalized analytical artifacts are separated from execution-specific `execution.json`, with distinct analytical and artifact fingerprints. Same-mode replay is byte-identical; offline/online, auto/explicit and equivalent workspace paths keep analytical files identical while showing execution provenance separately. |

## Ask a question

For example: “What are the conditional fiscal implications for Mohelnice's RUD
revenue under the validated demographic scenarios to 2040?”

From a separate municipality workspace:

```sh
municipal-framework fiscal Mohelnice --district Šumperk \
  --runs-root runs --out runs/mohelnice-fiscal \
  --cache .municipal-cache/cz-finance --offline
```

`--to YEAR` requests the final fiscal/projection year; a selected demography run must
cover it and its projection/output is clipped to that year. Without `--to`, the
selected demography run's own horizon applies. The command selects the latest
compatible validated demography run, finance run and RUD run for the same municipality.
A RUD run is reusable only when it passed validation, used the official statutory
gross-revenue basis, has a resolved or explicit partial comparison covering its model
base years, and contains a verified period whose population reference year matches the
first fiscal year. Use explicit run paths when several vintages coexist or a particular
run is required. `--tax-base-growth` is repeatable and sets explicit hypothetical real
annual growth sensitivities; the core tax base is constant in real CZK of the latest
complete statutory year. The shared financial cache is `.municipal-cache/cz-finance`;
`--offline` rejects any missing cache object.

### Clean-workspace execution procedure

`fiscal` discovers and validates dependencies; it does not create missing domain runs.
In an empty municipality workspace an agent first runs the standard domain commands
with verified sources — `demography --to YEAR`, `finance --from/--through`, and
statutory `rud --from/--through/--as-of` — inspects their checkpoints, validation and
run identities, and then runs `fiscal` with explicit paths for the compatible runs (or
lets auto-discovery choose when compatible runs exist). The full command sequence and
handling of missing offline objects and source failures are documented in the
[agent fiscal procedure](../.agents/skills/municipal-analysis/references/autonomous-fiscal.md).
No monolithic orchestration command is added; each dependency remains independently
inspectable and reusable.

## Analytical scope and assumptions

- **Dependency reuse and vintage policy.** Checkpoints are inspected to detect
  demography (projection, grouping, opening stock, annual history), finance (usable
  actual annual rows) and RUD (verified periods, model basis, parameters, sources) runs.
  The complete output inventory must match the checkpoint hashes, checkpoint state and
  `validation.json.status` must both be accepted and equal, `run_identity.json` must
  match the domain municipality identity, and domain request/output contracts must be
  supported; failed/conflicting validation, wrong municipality, tampered or malformed
  runs are rejected with reasons. Demography selection prefers the latest opening year,
  then a projection satisfying `--to` (smallest sufficient horizon when requested),
  closing year and validation completeness; an older opening year retained only to
  satisfy the requested horizon is flagged with
  `stale_demography_opening_year_selected`. Finance must cover the demography closing
  year and is ranked by supported contract/validation markers, requested window,
  price-base year, usable actual year and deterministic identity — not fingerprint
  order. RUD must have a verified period whose population reference year equals the
  first fiscal year and is ranked by resolution status, allocation period, contract
  coverage and deterministic identity. Alternatives, decisions and rejection reasons
  are recorded in `validation.json.dependencies` and `execution.json`.
- **Full RUD recalculation.** For each projection year and each demographic scenario,
  the town's population input is replaced by the projection value while the latest
  verified annex baseline supplies all other municipalities, cadastral raw area and
  employment counts. The complete municipal annex is revalidated; national denominators
  (population, counted area, school, employees, progressive/city-weighted population)
  are recomputed, and the statutory main and employment shares are recalculated with
  the versioned regime coefficients. Counted area is capped at 10 ha per resident and
  bounded when raw cadastral area is uncertain. No linear extrapolation of the marginal
  one-resident effect is used.
- **Constant-population baseline.** A parallel counterfactual fixes the focus
  population, school input, employment input, cadastral area, national denominators,
  legislation and real tax base at the baseline. Demographic effects are differences
  from this baseline under identical legislation, tax base and other municipalities, so
  they isolate the demographic scenario rather than general growth.
- **Legislative assumption.** The latest verified statutory regime's coefficients and
  rates are held constant for projection years as an explicitly labelled conditional
  assumption (`hypothetical_not_guaranteed_future_law`). This is not a guarantee or
  forecast of future legislation; a sensitivity using the previous verified regime's
  coefficients and rates is also hypothetical. Unverified future periods are never
  extrapolated as legal fact.
- **Tax base and macroeconomic sensitivity.** The base year is the latest complete
  statutory gross-revenue year in the verified Financial Administration workbook. The
  core scenario holds national tax bases constant in real CZK of that base year; the
  sensitivity table reports hypothetical real annual growth scenarios (default ±1 % per
  year, configurable with `--tax-base-growth`). Legislative, macroeconomic, school and
  employment sensitivities are reported separately from demographic effects.
- **National population and other municipalities.** National population is not
  independently projected; other municipalities remain at the latest verified annex
  baseline and only the focus municipality's population follows the demographic
  scenario. This is a partial-equilibrium assumption and a declared limitation.
- **School criteria.** The school criterion is scaled by the projected age 6–14
  population (previous-year proxy) relative to the opening demographic stock and
  anchored to the latest verified official annex school count. It is a proxy for actual
  municipal nursery/school pupil counts.
- **Employment criteria.** The core scenario holds employees at the latest verified
  annex count. The employment sensitivity scales the focus employee count in
  proportion to the projected working-age 15–64 population.
- **Cadastral area and non-RUD revenues.** Raw cadastral area is held at the verified
  baseline and the counted-area cap is re-evaluated as population changes. Property tax
  and other own or non-RUD revenues are excluded from the modelled RUD revenue.

## Tax-base scope verification

The RUD model uses the official Financial Administration statutory gross-revenue
dataset by tax category (`fa_statutory_gross_revenue`, workbook
`GRAFY-INKASA_2022-2026.xlsx`, sheet `T A B U L K Y`, complete years in CZK) and the
Act 243/2000 statutory rate for each calendar year (25.84 % 2023, 24.92 % 2024, 24.16 %
2025, 25.93 % 2026) plus the separate 1.5 % employment pool. The legacy collection
workbook (`fa_tax_collections`, `Inkasa_dani_1993-2025_grafy.xls`, million CZK) is
retained only to document scope differences:

- VAT shows a small scope difference (~0.08 %); the statutory gross-revenue dataset is
  authoritative.
- Corporate income tax and withholding personal income tax are reclassified between
  the two workbooks with an invariant combined sum.
- Wage personal income tax and personal income tax returns match.
- Hazard taxes present in the statutory workbook are excluded from the Act §4(1) shared
  main pool.

`tax_base_comparison.csv` and `validation.json.tax_base_source_verification` record
complete statutory years, legacy coverage, compared years, missing statutory years,
category/year differences and resolutions. Status is
`resolved_documented_scope_differences` only when all complete statutory years are
compared and reconciled; `partial_documented_scope_differences` marks partial overlap;
`unavailable_no_comparable_years` marks empty overlap and `unresolved_mismatch` marks an
unexplained discrepancy. The fiscal model contract requires the selected tax-base year
to be covered by the comparison (`comparison_base_year_covered`); an uncovered or empty
comparison fails validation rather than being labelled verified. Partial comparison
that covers the selected base year remains explicitly partial with a limitation. RUD
share-only findings remain usable when monetary findings are rejected for uncovered
model years. Incomplete current-year national collections are not used as final.

## Outputs

- `annual.csv` — per scenario and year: projected population, school and employee
  inputs, statutory main and employment shares, modelled revenues, annual difference
  against the constant-population baseline, cumulative difference, status and bounds.
- `constant_population_baseline.csv` — baseline levels and cumulative baseline
  modelled revenue by year.
- `sensitivity.csv` — separately identified sensitivities for tax-base real growth,
  legislation, school criterion and employment, with effect against the core scenario
  and bounds. `population_input`, `school_input` and `employees_input` are the actual
  alternative inputs used; `core_*` columns give the core inputs, and actual regimes,
  rates, tax bases, factors and parameter references allow recomputation.
- `effects_summary.csv` and `horizon_summary.csv` — horizon aggregates by effect type
  and scenario, with requested/available/unavailable/bounded years, coverage and
  cumulative statuses, final-year and cumulative effects, partial subtotals,
  statuses and notes. Full-horizon bounds stay blank when a year is unavailable.
  `horizon_summary.csv` is derived from the annual rows by `fiscal_summary.py`. A
  composition to an earlier target year derives it in the same way, so a longer run gives
  the same values as a run to that year.
- `execution.json` — invocation paths/options, explicit selections, alternatives,
  decisions and rejected candidate reasons. It is execution provenance separate from
  normalized analytical artifacts and is included in the artifact fingerprint.
- `tax_base_comparison.csv` — category-by-year legacy versus statutory tax-base
  comparison and documented resolutions.
- `validation.json`, `evidence.json`, `parameters.json`, `sources.json`,
  `run_identity.json`, `execution.json`, `checkpoint.json` and Czech `report.md`.
  Evidence IDs are unique deterministic strings preserving sign/numeric identity, and
  each sensitivity finding traces to its exact effects-summary row. The finding of a
  scenario holds for the whole series: it states `first_year`, `last_year`, and the file,
  column and scenario of its annual rows. `parameters.json` states
  `analytical_contract_version`; runs of another version are not accepted and must be
  calculated again. On terminal
  validation failure all findings are marked `rejected` with an unusable consumption
  contract. The checkpoint records the analytical fingerprint, artifact fingerprint,
  analytical file hashes and execution metadata file; reuse refreshes `execution.json`
  when invocation provenance changes while preserving identical analytical files.

## Validation case: Mohelnice

Validated on **Mohelnice** (`540471`, okres Šumperk) in the municipality workspace from
pinned offline cache objects. Input dependencies resolved automatically and verified:
demography run `77f51d8307cf9976cfdcc53156f874fb89a3b9007dea6bd777e683a33bd92c21`
(`complete_with_projection_limitations`, years 2026–2040), finance run
`45063116eeb0711f5022d6192a95a34da6a37cabe856bea18931356f4ed55d4e`
(`complete_with_limitations`, selected by the supported-contract vintage policy) and RUD
run `b630589e84f4eaf383acd0cef34d5906a4ebeb7a271d124b1dcd000c47b82a5c`
(`complete_with_limitations`, 2024–2026 as of 2026-12-15, statutory gross basis).
The final analytical fingerprint is
`06826768a14d73b721d33ce4a5fcd52c0f1c0df531db0003491cbfc32b8cbed6` and the artifact
fingerprint is `6fb4265b3f00dc3e06316e11afe79520a5adce9b0397147da95478db8d4529af`;
all 13 files (12 normalized analytical files plus `execution.json`) were byte-identical
in two fresh offline replay directories. The analytical fingerprint intentionally
excludes execution metadata; the artifact fingerprint includes it.

Compared with the pre-remediation verified Mohelnice run, all annual, baseline, horizon
numeric values and all sensitivity/core numeric effects were unchanged. Metadata and
provenance corrections changed the selected finance vintage from `71cc84a4…` to the later
supported-contract `45063116…`, made all 52 evidence IDs unique (the prior run had 52
findings but only 43 unique IDs because signed growth rates collided), exported actual
alternative sensitivity inputs, separated `execution.json` provenance into a distinct
artifact fingerprint, and standardized growth assumption strings to full float precision
(`+1.0`/`-1.0`); none of these corrections changed the modelled amounts.

- Baseline population for 2026–2040 is 9,886, matching the official `145/2026` annex
  population; official published share 0.071230 % reconciles to 0.071230201 % (difference
  0.00000020 p.p.). Opening demographic stock: 9,886 residents, 924 aged 6–14 and 6,302
  aged 15–64. Base tax year is 2025 (latest complete statutory gross-revenue year);
  statutory tax-base comparison status is `resolved_documented_scope_differences` for
  2022–2025. Constant-population baseline 2026 modelled RUD revenue is 235,110,132 Kč in
  constant 2025 CZK (230,167,003 main + 4,943,129 employment), repeated unchanged in real
  terms over the horizon.
- Full recalculation produced exact results for all eight demographic scenarios (no
  bounded raw-area uncertainty for Mohelnice). By 2040 projected populations and
  cumulative demographic differences versus the constant-population baseline are:
  `recent` 12,458.7 residents, share 0.088241 %, +454,812,657 Kč; `recent_mortality3`
  12,535.0, 0.088657 %, +465,997,176 Kč; `recent_census_shape` 12,360.2, 0.087398 %,
  +429,227,094 Kč; `recent_fertility3` 12,383.0, 0.087157 %, +434,466,460 Kč;
  `joint_stress` 9,906.7, 0.069506 %, +1,312,776 Kč; `zero` 9,230.9, 0.064499 %,
  -114,130,107 Kč; `long` 8,717.5, 0.060776 %, -211,092,342 Kč; `stress` 7,244.9,
  0.049990 %, -479,382,000 Kč. The final-year 2040 annual demographic difference for
  `recent` is +54,966,390 Kč and for `stress` -68,634,190 Kč.
- Sensitivities stay separate from demographic effects. At the constant-population
  baseline, holding the previous `rud-301-2025` coefficients and rates would change
  cumulative 2026–2040 revenue by -366,988,739 Kč (hypothetical, not a legal forecast);
  hypothetical ±1 % real annual tax-base growth changes it by +295,736,687 Kč / -269,383,807 Kč.
  Employment scaled by projected age 15–64 changes `recent` by +11,553,285 Kč and `stress`
  by -10,828,876 Kč cumulatively; holding the school criterion at the baseline count
  changes `recent` by -113,326,368 Kč. All reported effects are `exact` under the stated
  assumptions; no incomplete 2026 tax year is used as the base. Validation issues list
  is empty; limitations record constant real tax base, held-constant legislation and
  other municipalities, school proxy, constant employment baseline, excluded non-RUD
  revenues and no web publication.

These are conditional sensitivities, not a legal entitlement or budget forecast.

### Clean-workspace black-box acceptance: Telč

A separate acceptance run used a municipality not previously used for fiscal scenarios
(`Telč`, official code `588024`) in a new empty workspace
(`/Users/honza/municipal-analysis/telc-fiscal-acceptance`) with the shared verified
source caches and `--offline`, starting from the single natural-language task “assess
the conditional fiscal implications of Telč's validated demographic scenarios to 2040”.
The agent executed the documented domain bootstrap without asking the user for files or
commands:

1. `demography 588024 --from 2010 --through 2025 --to 2040` (the name/district lookup
   did not match the cached ČSÚ territory label, so the official code verified from the
   cached territory source was used) produced `26e989eb…`
   (`complete_with_projection_limitations`).
2. `finance 588024 --from 2010 --through 2025` produced a `validation_failed` run because
   91 peer-years failed peer accounting validation and the focus 2010 audit had a 40 CZK
   discrepancy outside the observed 10 CZK quantization bound. The finance dependency is
   contextual only, so the agent retried the documented finance command for the required
   baseline year with peer comparison disabled: `finance 588024 --from 2025 --through
   2025 --peers none`, producing validated `6d193854…` (`complete`). The failed run was
   rejected by fiscal discovery with an explicit reason and was not reused.
3. `rud 588024 --from 2024 --through 2026 --as-of 2026-12-15` produced validated
   `d405cca4…` (`complete_with_limitations`).
4. `fiscal 588024 --runs-root runs --demography-run runs/demography --finance-run
   runs/finance-2025 --rud-run runs/rud --to 2040 --out runs/fiscal-final` produced
   `complete_with_limitations` with zero validation issues, 52 unique evidence findings,
   2026–2040 horizon, baseline population 5,105, 2026 constant-real baseline RUD revenue
   134,685,424 Kč and analytical fingerprint `18304839f7b8c794744aa7dbd4324ae9c32c91714041952a60896d164e8dbfd3`
   (explicit selection artifact fingerprint
   `bf1138806ad0442ad9f578ee6c2b07371f157f4fc4e8c80dc626cbf4b8831314`).
5. Automatic discovery in the same workspace (`fiscal 588024 --runs-root runs --to 2040`)
   rejected the failed finance run with its recorded reason, selected the same three
   validated dependencies, produced identical analytical files/fingerprint and a
   different artifact fingerprint `e2eba9e2eb423897ae58109d6aad65085ab9d74974a8e7f134df896ce1c7faf6`
   reflecting the separate execution metadata.

Data/validation limitations recorded for Telč: the failed peer-comparison finance run
was not used; finance is historical context only; demographic projection carries
`complete_with_projection_limitations`; all fiscal limitations (constant real tax base,
held-constant hypothetical legislation and other municipalities, school proxy, baseline
employment, excluded non-RUD revenues and no web publication) remain in validation.
Commands, invoked options, rejected candidates and selected dependency paths are
recorded in `execution.json`; municipality outputs remain in the Telč workspace.

## Boundaries

This workflow produces conditional sensitivity analysis, not a legal entitlement,
binding budget calculation, fiscal forecast or approved public commitment. It does not
project non-RUD revenues or expenditures, does not forecast future legislation, does not
implement web publication, and leaves publication approval `pending`. Independent human
expert review remains pending.
