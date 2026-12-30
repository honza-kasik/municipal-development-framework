# From a question to conditional fiscal implications of demographic scenarios

Read `AGENTS.md` and the canonical `municipal-analysis` skill. Translate the question
into an official Czech municipality name or code, the requested final horizon year
(`--to YEAR` when the user names a shorter or specific horizon), district when the name
is ambiguous, and whether the question requires new or updated source data. Work from a
separate municipality workspace, including when the agent starts in the framework
checkout. Do not ask the user to prepare files or run commands.

## Clean-workspace dependency bootstrap

`municipal-framework fiscal` consumes validated autonomous runs; it does not acquire
missing demography, finance or RUD runs. In an empty or incomplete workspace, build the
missing compatible dependencies with the standard domain commands first, then verify and
select them explicitly for the fiscal run. This keeps each domain independently
inspectable and avoids a monolithic orchestration command.

1. Resolve the municipality and district. Decide the requested horizon and the latest
   complete observation year. For current-year law use the explicit as-of date.
2. Build or reuse a compatible demographic projection covering the requested horizon:

   ```sh
   municipal-framework demography Mohelnice --district Šumperk \
     --from 2010 --through 2025 --to 2040 \
     --out runs/mohelnice-demography --cache .municipal-cache/cz-demography
   ```

   The projection opening year must equal its last observed year and its declared
   horizon must cover the requested fiscal horizon. Use `--offline` only when every
   required object is already pinned in the selected cache. If an object is missing or
   a source fails, report the missing source honestly and preserve any completed run;
   do not silently substitute a different place, year or stale projection.
3. Build or reuse historical municipal finance covering the demographic closing year:

   ```sh
   municipal-framework finance Mohelnice --district Šumperk \
     --from 2010 --through 2025 --out runs/mohelnice-finance \
     --cache .municipal-cache/cz-finance
   ```

   A finance run is compatible only when its requested window and usable actual-year
   data cover the demographic closing year. Prefer the richest supported contract and
   validation markers when several vintages exist.
4. Build or reuse statutory RUD calculations with verified annex and tax-base sources:

   ```sh
   municipal-framework rud Mohelnice --district Šumperk \
     --from 2024 --through 2026 --as-of 2026-12-15 \
     --out runs/mohelnice-rud --cache .municipal-cache/cz-finance
   ```

   The RUD run must use `fa_statutory_gross_revenue`, include a resolved or explicit
   partial documented comparison that covers its model base years, and contain a
   verified period whose population reference year matches the first fiscal year
   (`demography opening_year + 1`).
5. Inspect each dependency's `checkpoint.json`, `validation.json` and `run_identity.json`.
   The checkpoint state and `validation.json.status` must both be accepted and equal; a
   conflict or `validation_failed` is unusable. Then run fiscal, preferring explicit
   paths for the runs just verified:

   ```sh
   municipal-framework fiscal Mohelnice --district Šumperk \
     --runs-root runs \
     --demography-run runs/mohelnice-demography \
     --finance-run runs/mohelnice-finance \
     --rud-run runs/mohelnice-rud \
     --to 2040 --out runs/mohelnice-fiscal \
     --cache .municipal-cache/cz-finance --offline
   ```

   Omit `--to` only when the selected demography run's own horizon is the requested
   horizon. Omitting explicit run options enables automatic discovery, which records
   considered alternatives, selection decisions and rejected candidates. Explicit
   selection remains available when several valid vintages coexist.

## Dependency validation and compatibility policy

- Candidate checkpoints must have a complete hashed file inventory matching the result
  directory, an accepted checkpoint state equal to the accepted validation status,
  consistent municipality identity across `run_identity.json`, parameters/evidence and
  domain outputs, and supported request/output contracts. Wrong-municipality, failed,
  conflicting, tampered or malformed runs are rejected; rejection reasons are recorded.
- Demography selection prefers the latest opening year, then a horizon satisfying
  `--to` (the smallest sufficient horizon when `--to` is given; otherwise the largest
  available horizon), closing year, validation completeness and deterministic identity.
  A projection that is older than another available opening year is retained only when
  necessary to satisfy the requested horizon and is explicitly flagged with
  `stale_demography_opening_year_selected`.
- Finance selection requires coverage of the demographic closing year, then prefers the
  richest supported contract and validation markers, latest requested window,
  price-base year, usable actual year and deterministic identity — not lexicographic
  fingerprints.
- RUD selection requires a verified period whose population reference year equals the
  first fiscal year; then prefers a resolved full comparison over a partial one,
  latest allocation period, contract coverage and deterministic identity.
- Explicit runs are still checked for validity, municipality and period/horizon
  compatibility. Incompatible explicit selections are rejected with a reason.
- The requested `--to` year clips output to that horizon. The analytical fingerprint
  changes when the requested horizon or effective fiscal years change; the selected
  demography run's original horizon and clipping flag are recorded in validation.

## Reading and validating outputs

Read `checkpoint.json`, then the result directory it names. `complete` and
`complete_with_limitations` are reusable; failed validation exits non-zero and marks all
emitted findings `rejected` with an explicit consumption contract. Inspect
`validation.json`, `evidence.json`, `parameters.json`, `sources.json`, `execution.json`
and Czech `report.md` with the machine-readable tables:

- `tax_base_comparison.csv` — comparison of the legacy Financial Administration
  collection series with the official statutory gross-revenue workbook. VAT scope
  differences (~0.08 %), corporate-tax/withholding reclassification with an invariant
  combined sum, and exclusion of hazard taxes from the Act 243/2000 main pool are
  documented and resolved. Status is `resolved_documented_scope_differences` for full
  coverage, `partial_documented_scope_differences` for partial coverage,
  `unavailable_no_comparable_years` for empty overlap, or `unresolved_mismatch`.
  The model contract requires the selected tax-base year to be covered; uncovered or
  empty comparisons fail validation. Authoritative statutory data alone is not labelled
  as verified comparison.
- `constant_population_baseline.csv` — the counterfactual with population, school input,
  employees, cadastral area, national denominators, legislation and real tax base held
  at the baseline. It is the reference for demographic effects.
- `annual.csv` — per-scenario projected population, fully recalculated statutory shares,
  modelled main and employment revenue, annual differences against the baseline,
  cumulative differences, and separate annual and cumulative statuses with bounds.
- `sensitivity.csv` — separate tax-base real-growth, legislative, school-criterion and
  employment sensitivities. Exported `population_input`, `school_input` and
  `employees_input` are the actual alternative inputs used (with `core_*` columns for
  the core inputs), together with actual rates, tax bases, factor and a regime/parameter
  reference sufficient to recompute the result.
- `effects_summary.csv` and `horizon_summary.csv` — horizon aggregates by effect type
  and scenario. Requested, available, unavailable and bounded years are distinct;
  cumulative full-horizon values and bounds are blank when any year is unavailable,
  while a separately named `partial_cumulative_*` subtotal, if present, covers only
  available years and must not be presented as a full-horizon bound or zero.
- `execution.json` and the checkpoint identity fields — execution-specific invocation,
  selection and rejection provenance are separated from normalized analytical artifacts.
  The analytical fingerprint identifies normalized analytical inputs/artifacts; the
  artifact fingerprint covers the complete file inventory including execution metadata.
  Different invocation modes or equivalent workspace paths can therefore share
  analytical files while differing only in execution metadata.

Verify the analytical rules before interpreting:

- Every projected population is passed through a full RUD share recalculation using all
  annex records, national denominators, progressive/city coefficients, the 10 ha per
  resident area cap and bounded raw-area handling. Do not present a one-resident
  marginal extrapolation as a multi-year scenario result.
- Assumptions are explicit: other municipalities and national population stay at the
  latest verified annex baseline; school criteria are scaled by projected age 6–14 proxy
  anchored to the latest annex pupil count; employees stay at baseline in the core
  scenario and are scaled by projected age 15–64 in the employment sensitivity; cadastral
  area is held at verified baseline; future tax base is constant in real CZK of the latest
  complete statutory tax year with explicit hypothetical real-growth sensitivities.
- Future legislation is a conditional assumption, never a guaranteed future legal regime:
  coefficients and statutory rates of the latest verified regime are held constant and
  clearly marked as hypothetical. The previous-regime sensitivity is also hypothetical.
- Keep demographic effects separate from legislative and macroeconomic effects. Report
  annual and cumulative differences, baseline levels, uncertainty bounds and separate
  annual/cumulative/horizon statuses. Missing or incomplete tax years are not used as
  final. All evidence IDs are deterministic and unique; each sensitivity finding traces
  to an exact scenario/effect/assumption row.
- Preserve provenance to input run fingerprints and source IDs. Re-running offline with
  the same inputs reproduces identical analytical files and execution metadata; a
  tampered or changed dependency is rejected or triggers a new fingerprint. Switching
  offline/online mode, auto/explicit selection or equivalent workspace paths keeps the
  analytical outputs identical and changes only `execution.json` (and therefore the
  artifact fingerprint).

Write the interpretation in the user's language outside the result directory. Cite the
fiscal, demographic, RUD and source evidence IDs, distinguish observed history from
conditional modelled values, state assumptions and limitations, and do not describe the
output as a legal entitlement, budget forecast, net fiscal impact or approved public
commitment. Do not implement web publication or publication approval from a fiscal run;
keep municipality findings and narratives in the municipality workspace and
`publication_approval` pending.

## Rules that always apply

- Never substitute zero for an unknown effect.
- Do not forecast expenditure from a fiscal scenario run.
