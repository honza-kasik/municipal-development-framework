# From a question to a local municipal finance assessment

For “Analyse the finances of Mohelnice from 2010 to 2025 and compare it with similar
municipalities”, resolve the place and run
`municipal-framework finance Mohelnice --district Šumperk --out runs/mohelnice` from the
municipality's separate workspace. Automatic peer selection is the default
(`--peers auto`) and uses the deterministic adaptive rule
`multiplicative_50_150_v1` around the focus population on 31 December before the first
requested year (lower 50%, upper 150%); if that focus population is unavailable, no
fallback band is substituted and the benchmark is unavailable. Use `--peers none` for
the single municipality only, `--peers CODE,CODE` or unique official names for explicit
peers, and `--peer-min`/`--peer-max` together to supply a user-selected band. Use `--from` and `--through` for an explicit complete
year window. If official names repeat, use the district from context or disambiguate from
the listed official candidates. Never silently substitute a municipal part for a
municipality.

Keep the per-source CAS cache between related tasks. Run the same command after an
interruption. Use `--offline` to verify or replay from pinned bytes and `--refresh` only
when examining a newer official vintage. Store the cache outside a public release or Git
export. A failed optional source or year is recorded; preserve other usable years.

Read `checkpoint.json`, then open the run directory it identifies. Accept a checkpoint
for reuse only when its state is `complete` or `complete_with_limitations`, it has a
usable actual year and its mandatory output inventory verifies. `validation_failed` and
`no_usable_financial_year` are not successful results; the CLI exits non-zero for them.
A year whose accounts have an unexplained difference is left out, unless it is the newest one
(`year_accounting_validation_failed`); say which year is missing and why.
The source manifest records actual retrieval dates, URLs, reference periods and the
identity of source bytes. Examine `validation.json` before using `annual.csv`,
`functional_expenditure.csv` or `functional_reconciliation.csv`. Check which years were
processed or rejected, the audit summary (`checked`, `passed`, `skipped`,
`possible_rounding`, `failed`), skipped reasons, discrepancy classification and bounds,
copied-line flags, population exposure coverage, tagged-event availability, debt
completeness states, functional reconciliation statuses (internal reconstruction vs
published comparison, including `not_checked` and `incomplete`), classification coverage
and whether real values are available. Use `parameters.json` for the resolved municipality, accounting entity,
population exposure by year and versioned classification configuration. Read the
`price_index` block to get the price index name and base year before quoting real values.
Reproducibility depends on retaining source pins and content-addressed source bytes.

Keep approved, amended and actual budgets apart and quote actual for historical
outcomes. Keep financing operations out of revenue and expenditure. Distinguish missing
values (empty/null, listed in coverage) from observed zeros. Show nominal and real values
with the named price index and base year, and name the population denominator: ČSÚ
closing stock at 31 December (OBY02A indicator 2406K2), never the UCJED `pocob` field.
Multi-year indicators need five observed years; do not use them for earlier years.
Treat debt as selected-account debt, not statutory fiscal-rule debt; report a total only
when all selected accounts are observed and non-null, and describe a labelled partial
sum as partial. Check `functional_reconciliation.csv` and its coverage counts: mapped plus excluded
(534/636) plus unmapped must equal detailed source expenditure; published comparisons
require their published operands and must not be called reconciled when missing; per-type
mismatches propagate to totals; unmapped source lines are disclosed even when their net
amount is zero. Malformed balance-sheet content rejects stock metrics for that year
without discarding budget flows. Functional expenditure follows
the year-specific legal regime (323/2002 Sb. through 2021, 412/2021 Sb. from 2022) and
does not show full delivery costs through municipal companies or contributory
organisations.

Write an interpretation in the user's language outside the engine-owned result directory.
Cite evidence IDs (`FIN-*`) and selectors for exact figures, distinguish observed,
calculated and interpretive statements, and state what data could change the conclusion.
Do not present historical operating surplus as future investment capacity, do not make
fiscal forecasts or RUD scenarios from this run, and do not claim causal effects. Record
the issuing agent, any human interventions and publication approval state. This workflow
does not publish or approve a website.


## Peer comparison review

Declare the peer method before interpreting outcomes. Default automatic selection uses
the adaptive rule recorded in `validation.json` (`band_rule`, `focus_population`,
`focus_reference_date`, `population_band`, `band_source`, `fallback`) with a fixed cohort
by baseline population and a dynamic cohort by annual population; the focus municipality
is excluded. Explicit peers must be official municipality codes or unique names and are
recorded with their rationale in the interpretation. Check `validation.json`
`peer_comparison` for selection metadata, cohort sizes, selected peer codes, peer-year
statuses, peer audit/validation status counts, invalid peer-years, coverage status and
latest metric coverage.

Read `peer_validation.csv` for per-peer audit and validation results. Policy: invalid
local FINM records or unexplained actual-stage accounting audit discrepancies exclude
that peer-year from all metrics; missing operands/skipped checks, possible-rounding or
non-actual discrepancies and rejected stock components accept the peer-year as
`validated_with_limitations` while preserving usable flow metrics; missing accounting
entity or core statement is absent, not invalid. Read `peer_members.csv` for membership,
`peer_comparison.csv` for per-year focus values, peer quartiles/median, percentile rank
and eligible/observed/missing counts split into invalid, no financial record and missing
metric, and `peer_period_summary.csv` for identical-year complete-case period means. Check
`years_included`, `years_contiguous` and `comparable_year_gaps`; label gaps explicitly.
Coverage status is `full_coverage`, `limited_coverage` or `unavailable`; never present a
limited/unavailable benchmark as complete. Treat missing values as missing, never zero.
Percentile is `100 × (count lower + 0.5 × count equal) / n`. Compare only the same
accounting years, actual budget stage, indicator definitions, ČSÚ 31 December population
and CPI base year. Do not make causal claims or treat size-band peers as a control group;
report cohort size, dynamic sensitivity, audit exclusions and missing coverage in every
comparison claim. Cite `FIN-PEER-*` evidence IDs; use `direct_source_ids`,
`selection_source_ids`, `membership_reference` and `selection_reference` to distinguish
metric-data provenance from selection dependencies.

## Rules that always apply

- Exclude an incomplete current year from the window.
- Verify the resolved municipality and its accounting entity before you quote a value.
- Do not integrate housing into a finance run.
