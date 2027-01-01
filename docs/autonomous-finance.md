# Autonomous Czech municipal finance

## Gap analysis

| User requirement | Extracted 0.1.0 workflow | Autonomous workflow |
| --- | --- | --- |
| Start with a question and a place name | Required prepared finance inputs and a municipality project | Canonical agent instructions resolve the official municipality code and district through the ČSÚ municipal register and match the MONITOR accounting entity for every requested year. |
| Obtain reproducible public evidence | Reused MONITOR parsers and calculations with source selection managed by the project | A packaged source catalogue selects annual MONITOR FIN 2-12 M and Rozvaha extracts, the UCJED and paragraph codelists, the ČSÚ annual municipal population series and the ČSÚ inflation series. Raw bytes, URLs, reference periods and retrieval dates are pinned in a content-addressed cache. |
| Prepare and validate the municipality's own inputs | Required project-supplied tables and configuration | The workflow builds the entity mapping, accounting data and classification mapping itself. No pre-authored municipality files are needed. The missing functional classification configuration ships as a versioned package resource and can be overridden. |
| Recover when a step fails | Reuse mainly by replaying prepared inputs | Every source is checkpointed independently. A failed year or optional classification/CPI source is recorded and other years remain available. A complete run is reused only when sources, code, configuration, runtime and output hashes match. |
| Explain the results | Prepared evidence and municipality narrative | The run produces annual tables, functional spending, evidence selectors, validation, parameters, a Czech factual briefing and a separate agent interpretation. |
| Keep approvals explicit | Private review and approval gate | Finance does not assign publication approval, publish a site or run forecasts. |

## Ask a question

> Analyse the revenues, expenditures, operating balance, debt and investment indicators
> of Mohelnice from 2010 to 2025.

An agent installs the package if needed and runs this command from a separate
municipality workspace:

`municipal-framework finance Mohelnice --district Šumperk --out runs/mohelnice`

Peer comparison is enabled automatically (`--peers auto`, default). Without a user band
the deterministic rule `multiplicative_50_150_v1` uses the focus municipality's
population on 31 December before the first requested year: lower = floor(0.5 × population)
and upper = ceil(1.5 × population). For example, 9,615 inhabitants produce the band
4,807–14,423. The reference date, focus population, resolved band, rule/version,
exclusions and fallback state are recorded in validation, parameters and run identity.
If that focus population is unavailable, no fallback band is substituted and the
benchmark is labelled unavailable. Use `--peer-min` and `--peer-max` together to supply
an explicit band, `--peers none` for single-municipality analysis only, and
`--peers CODE,CODE` (or unique official names) for explicit peers. Automatic selection
reuses the benchmark methodology: fixed cohort by baseline population in the resolved
band and a dynamic cohort by annual population in the same band; the focus municipality
is excluded. Explicit peers are validated against the official municipal register.

Read `runs/mohelnice/checkpoint.json` for the result directory. Use `--from YEAR` and
`--through YEAR` for an explicit complete-year window. Use a district or official code
when the municipality name is ambiguous. The default window is 2010 through the last
year whose budgets and balance sheets are published; the run says so when it is not the last
complete calendar year. An incomplete current year is rejected.

The first online run downloads shared national sources and annual archives, including
the UCJED codelist. Subsequent studies can share the content-addressed cache. `--offline`
replays from verified cached bytes and `--refresh` requests new source vintages. A failed
source is recorded and can be retried by a normal online run. Copy the used bytes and
source pins to an approved reproduction bundle if the provider may revise them.

## Analytical scope and assumptions

- The ČSÚ municipal register identifies the municipality code, name, district and ORP.
  The MONITOR UCJED codelist matches a municipality record (`druhuj_id=4`, `zuj_id` equal
  to the six-digit code) valid on 31 December of each year. The IČO and MONITOR entity
  identifier are validated and used to filter every archive row. Entity resolution is
  separate from population exposure; changes of the accounting entity between years are
  retained in the output.
- Only the complete December period (`YYYY012`) of each annual FIN 2-12 M and balance-sheet
  distribution is accepted. Approved, amended and actual budgets are kept as separate
  rows in `annual.csv`; the headline indicators and ratios use the actual stage only.
- Revenue and expenditure use the consolidated published totals. Financing operations
  (loans, repayments and balance changes) are not revenue or expenditure. Current
  revenue is total revenue less capital revenue and capital transfers; current
  expenditure is total expenditure less capital expenditure. Operating balance is
  current revenue less current expenditure.
- Selected-account debt is the sum of the selected actual balance-sheet accounts
  (281, 282, 283, 289, 322, 326, 362, 451, 452, 453, 456, 457), available only from the
  balance sheet for the actual stage. It is published as a total only when all selected
  accounts are observed and non-null; incomplete years publish no total, retain a
  labelled partial sum (`debt_selected_accounts_partial_czk_nominal`) and record the
  missing or null accounts. Complete zero-debt reporting is distinct from unavailable
  data. This is not the statutory fiscal-rule debt definition; in particular account 459
  is not included and its treatment must be verified before any fiscal-rule scenario.
  Principal repayments use the existing financing item list; debt service is interest
  plus principal repayments. Bank reserves come from closure of the bank-account rows.
  Multi-year indicators require five consecutive actual years; earlier years remain null
  by design.
- Real values use the ČSÚ annual average consumer price inflation series
  (`CEN0101H`, indicator `6134J06`) and the prices of the latest requested year. If the
  inflation source, a requested year and cumulative factors are not finite and positive,
  nominal values and validation are preserved and real values remain missing.
- Per-capita values use the independent ČSÚ annual municipal population series
  `OBY02A`, indicator `2406K2` (total sex, code `0`), closing stock at 31 December as
  the explicit year-end exposure denominator. The UCJED `pocob` registry field is not
  used as a historical population series. Missing exposure leaves per-capita values
  missing; no population is imputed.
- Missing stays missing and an observed zero stays zero. Empty CSV cells and JSON nulls
  are not zeros. Financial statements present with zero values remain zero; absent
  statements, accounts or years are reported in `validation.json` coverage.
- Functional expenditure uses the packaged versioned mapping
  `src/municipal_framework/config/finance_classification.yaml` (the root
  `config/finance_classification.yaml` is a link to the same canonical file). Version 1.1.0
  records both legal regimes: decree 323/2002 Sb. through 31 December 2021 and decree
  412/2021 Sb. from 1 January 2022 with its relevant amendments. The broad analytical
  groups are framework groupings of official paragraph sections, not an official
  classification. Paragraph validity comes from the MONITOR codelist for each year; a
  rule change requires a new version.
- `evidence.json` publishes actual functional expenditure (issue #30) only for years
  whose actual current, capital and total reconciliations are each `reconciled` with
  no unmapped lines:
  `FIN-FUNCTION-{FUNCTION}-{CURRENT|CAPITAL|TOTAL}-{year}` (nominal CZK, with
  `function`, Czech `function_label_cs`, `expenditure_type` and the
  `functional_expenditure.csv` row key), `FIN-FUNCTION-{FUNCTION}-TOTAL-PER-CAPITA-REAL-{year}`
  (constant prices of the run base year per resident at 31 December) and
  `FIN-FUNCTION-RECONCILIATION-{year}` (mapped total, excluded financing operations,
  unmapped amount and the difference to consolidated total expenditure, kept in
  `reconciliation_status` so the finding stays consumable). Approved and amended budgets
  never become function findings; a missing value produces no finding and no total,
  while an observed zero remains a finding with value 0.
- `functional_reconciliation.csv` and `validation.json` report mapped, excluded
  (items 534/636) and unmapped amounts, source lines and codes by year, budget stage and
  spending type. Internal reconstruction (mapped + excluded + unmapped = detailed source
  total) is reported separately from comparison with published statements. The detailed
  total must equal published gross expenditure, and the difference from consolidated
  expenditure must equal consolidation line 4250. Missing required published operands
  produce `not_checked`, not `reconciled`; per-type mismatches propagate to the total
  status; and unmapped rows are reported even when their net amount cancels to zero.
  Validation includes explicit status coverage counts. A mapping failure is isolated to
  its year. Budget lines do not show full service costs delivered through municipal
  companies or contributory organisations.
- Audit checks evaluate each identity from its own prerequisites. A missing financing or
  detail group does not suppress checks on available summary lines; missing operands are
  counted as skipped with a reason. Malformed balance-sheet content (duplicate rows or
  ambiguous selected accounts) rejects stock metrics for that year while preserving
  independent budget flows, and state does not leak across years.
- Peer comparisons use the same requested complete years, actual budget stage, annual
  indicator definitions, ČSÚ population exposure and CPI base year for the focus and
  every peer. Shared national FINM and Rozvaha archives are loaded once per year and
  filtered to the focus and selected peer accounting entities; national datasets are not
  downloaded or parsed separately per peer. Comparative indicators cover real per-capita
  total/current revenue and expenditure, operating balance before and after principal,
  capital expenditure, operating margin, selected-account debt ratios, debt service and
  real selected-account debt per capita.
- Every eligible peer municipality-year is audited with the same reconciliation logic as
  the focus, using per-municipality results. Local INVALID FINM rows (duplicate keys or
  unexpected flow codes) invalidate only that peer-year; malformed ROZV content (duplicate
  rows or ambiguous selected accounts) quarantines only that municipality's stock metrics
  while preserving other municipalities' debt and independent flow indicators. Policy:
  a peer-year with unexplained actual-stage discrepancy (including balance-sheet
  assets/liabilities) or invalid local FINM data is excluded from all comparison metrics
  as `invalid`; a peer-year with missing operands, skipped checks, possible-rounding
  discrepancies, non-actual-stage discrepancies or rejected stock components is accepted
  as `validated_with_limitations` and its available metrics remain usable. Missing
  accounting entities or core statements remain `absent`, distinct from invalid and
  metric-missing values. No separate data acquisition pipeline is used for peers.
- `peer_members.csv` records cohort membership and baseline population;
  `peer_annual.csv` records peer annual rows; `peer_comparison.csv` gives per-year
  focus values, peer distribution (minimum, quartiles, median, maximum), percentile rank
  `100 × (count lower + 0.5 × count equal) / n`, and explicit eligible/observed/missing
  counts split into invalid, no financial record and missing metric (their sum equals
  missing); `peer_period_summary.csv` averages only complete annual values over identical
  included years and records the requested bounds, actual `years_included` and
  `years_contiguous` flag; `peer_validation.csv` records every peer-year status, cause,
  audit counts and validation limitations. Missing values are never converted to zero.
- Coverage policy is explicit: statistics are descriptive for all available valid
  observations; no minimum sample-size threshold is asserted. `validation.json` labels
  peer coverage as `full_coverage`, `limited_coverage` (missing/invalid/incomplete/
  limited-validation observations or year gaps) or `unavailable` (no eligible peers or
  no comparable observations), and the same status is prominent in the Czech report.
  Missing requested years are listed as `comparable_year_gaps`, and period outputs and the
  report label the actual included year set. Focus validity and benchmark coverage remain
  separate fields and limitations; an unavailable or limited benchmark never silently
  appears complete.
- Peer evidence findings include `direct_source_ids`, `selection_source_ids` and their
  union `source_ids`, plus `membership_reference` to `peer_members.csv` and
  `selection_reference` to `validation.json`. Automatic cohorts depend on
  `municipal_territories`, `csu_population` and `monitor_ucjed`; explicit cohorts depend
  on `municipal_territories` and `monitor_ucjed`; metric data sources remain separate.
  `evidence.json` exposes selection metadata, coverage status/policy and file references.
- The run produces local Markdown, CSV, JSON and provenance outputs including a Czech
  peer comparison section. A checkpoint is reused only for accepted terminal states
  (`complete` or `complete_with_limitations`) with a usable actual year and a verified
  mandatory output inventory (including peer files when peer comparison was enabled).
  A year of the focus municipality with an unexplained discrepancy in any stage, including
  the planned budgets, is left out: it is listed in `years_rejected`, `validation.json` has
  the reason under `year_accounting_validation_failed` and the differences in
  `discrepancies`, and the other years stay usable. Five-year indicators need five
  consecutive years, so they are not calculated across the gap. The whole run fails when a
  year left out for a discrepancy is newer than every usable year, and when the functional
  expenditure does not reconcile.
  Material validation failures produce `validation_failed` with a non-zero CLI exit;
  empty or unavailable runs fail as `no_usable_financial_year` and are never reused. The
  agent writes its own interpretation separately. This version does not implement fiscal
  projections, RUD or tax-sharing scenarios, housing integration, legislative parameter
  series or web publication.

## Validation boundaries

Unit and integration tests cover municipal disambiguation, source-catalogue expansion,
entity-registry parsing, separate annual ČSÚ population exposure, period-aware
classification mapping and legal regimes, finite CPI validation, missing versus observed
zero values, debt completeness states, functional reconciliation with unmapped amounts
and partial stages, missing and corrupt source pins/objects, a complete synthetic run,
checkpoint reuse, offline invocation, tampered or missing output invalidation, failed-run
non-reuse and preservation of available years or flows when sources are missing. Peer
tests cover adaptive bands for village/town/city scales, missing focus population without
fallback, explicit overrides, fixed/dynamic cohorts, per-peer accounting audits and
invalid-peer exclusion, missing-operand limited validation, local FINM/ROZV failure
isolation, zero/all-missing/partial peer coverage, middle-year gaps and selection-aware
evidence provenance. Actual acquisition must also be verified on a real municipality in a
new workspace; record the natural-language prompt, input isolation and any intervention.
The case result assesses execution and repeatability, not forecast accuracy.

## Validation case: Mohelnice

Run from a separate workspace:

`municipal-framework finance Mohelnice --district Šumperk --from 2010 --through 2025 --out runs/mohelnice`

The official code resolved to `540471` (okres Šumperk), and the accounting entity to
MONITOR `1000016971`, IČO `00303038`. All 16 requested years 2010–2025 were processed
with 544 focus reconciliation checks: 543 passed and one 2010 financing difference of
10 CZK was classified as `possible_rounding_not_proven` using the observed 10 CZK
quantization and an explicit three-term bound of 15 CZK, not as proven rounding. All 144
functional reconciliation entries reconciled exactly to gross detailed expenditure and
the consolidation difference matched line 4250. Selected-account debt is complete for
2012–2025; 2010–2011 lack selected accounts and publish only a labelled partial sum.
Unavailable tagged-event detail before 2022 and cash-account coverage gaps in 2010–2011
remain visible in coverage. The resulting state is `complete_with_limitations`.

Automatic adaptive peer selection uses the focus population of 9,615 at 31 December 2009
and rule `multiplicative_50_150_v1`, giving the resolved band 4,807–14,423. The fixed
cohort has 193 peers in 2025 (192–200 for the dynamic cohort); the union of selected peers
is 214, yielding 3,424 requested peer-years. Per-peer audits accepted 3,348 peer-years:
3,276 validated, 72 validated with limitations and 76 invalid peer-years excluded
(73 in 2010 for actual financing-minus-cash-balance differences beyond the conservative
rounding bound, two budget-balance discrepancies in 2011–2012, and one 2023
balance-sheet assets/liabilities mismatch; all counts and causes are in validation and
`peer_validation.csv`). `validation.json` labels benchmark coverage `limited_coverage`
because of those exclusions and other peer limitations; the common comparison period is
2010–2025 with 352 annual comparison rows and 22 period summary rows. Compared with the
previous fixed 5,000–15,000 band (209 selected peers, 185 fixed in 2025), the adaptive
band includes municipalities of 4,807–4,999 inhabitants, changing cohort size and
comparative quantiles slightly; existing focus analytical values are unchanged. Shared
archives are loaded once per year and family rather than per peer. Reproducibility is
conditional on retaining the pinned source bytes: a fresh offline run from the installed
wheel in an empty output directory must produce identical file hashes, and the source
pins and content-addressed objects must be retained with the bundle.
