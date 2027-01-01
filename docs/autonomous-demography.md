# Autonomous Czech municipal demography

## Gap analysis

| User requirement | Extracted 0.1.0 workflow | Autonomous workflow |
| --- | --- | --- |
| Start with a question and a place name | Needed a prepared profile and three inputs | Canonical agent instructions map the question to the place, requested dates and optional projection. The CLI resolves the official municipality code and records the district. |
| Obtain reproducible public evidence | Reusable download function and parsers, with source selection in the Litovel project | A packaged ČSÚ catalogue selects the annual MOS tables, municipal age bands, ORP age profiles and supporting demographic schedules. Raw bytes, URLs, metadata and retrieval dates are pinned per source. |
| Prepare and validate the municipality's own inputs | Required existing normalized data and previously calibrated parameters | Reuse MOS indicator lookup, population accounting, within-band reconstruction, local calibration and the existing cohort equations. No pre-authored municipality files. |
| Recover when a step fails | Reuse primarily by replaying pinned inputs | Each successful download is checkpointed. Valid historical results survive missing projection inputs; optional series have explicit fallbacks. A complete run is reused only when sources, relevant code, runtime versions and all output hashes match. |
| Explain the results | Evidence JSON and templated publication based on prepared inputs | The run produces a Czech factual briefing and a traceable evidence register. The agent answers the user's question and documents causal and comparative limitations separately. |
| Keep approvals explicit | Private review builds with an approval gate | Publication remains a separate human decision. Demography does not deploy or assign approval. |

## Ask a question

> How has the population of Telč changed, and how much of the change is associated with
> migration? Project its population to 2040 and explain the assumptions.

An agent installs the package if needed and runs this command from a separate
municipality workspace:

`municipal-framework demography Telč --to 2040 --out runs/telc`. Read
`runs/telc/checkpoint.json` for the result directory. Use `--from 2016` for a shorter
observed series. Use a district or official code when the municipality name is ambiguous.
The normal default requests annual MOS tables from 2000 through the last published year. Early in
a year the data of the previous one are not published yet; the run then uses the year before and
says so. An outage is not taken for an unpublished year: the run stops and asks for `--through`.
A year given with `--through` is never changed.
An unpublished table is recorded as unavailable and the last usable observed year is reported.

A first online run may download several gigabytes of shared national tables. Subsequent
studies can share the content-addressed cache. Download pins survive an interruption and
`--offline` replays from verified objects. A failed source can be retried on a normal online
run. Use `--refresh` to request new source vintages. Copy the used bytes and source pins
to your backup or approved reproduction bundle if the provider may revise them.
The manifest alone cannot recover superseded bytes.

## Analytical scope and assumptions

- Historical MOS indicators are selected through the codebook. Coverage distinguishes
  missing published values from accepted values, and includes derived columns. Housing
  completions are the MOS series. The 2025 construction-method break is marked, and
  late MOS coverage is reported without splicing differently sourced data.
- The full closing-stock change is always broken down where both flow series cover the
  interval. The residual is the stock change less both flows and may include census
  rebasing. A changed administrative assignment or a reported area change of at least
  one hectare flags a possible geographic comparability break. It does not prove a
  population transfer. The evidence records the before-and-after values and source.
- Municipal age/sex margins are distributed using the ORP single-age profile. Where the
  2021 municipal census detail is available, a same-date census comparison uses the ORP
  census minus the municipality and matches the local broad margins. This evaluates the
  differences within those margins using usual residence. An optional census-aged stock
  variant holds the annual margins and rates fixed. Its first-year flow jumps and horizon
  age-group differences are reported. This variant assesses sensitivity rather than
  replacing the observed registered-residence margins.
- Base natural change uses national age-specific fertility and ORP mortality with
  regularized local calibration over five years. Shorter-window sensitivities use the
  latest three years of fertility reference and local births, or the latest three local
  death years with the same ORP life table. Reported exclusions are data-window choices.
  The first projected births and deaths are compared with the last year and the latest
  five-year range. An out-of-range value or absolute difference greater than 10% is
  flagged. A jump is an observed discrepancy against the preceding period.
- Recent and long migration take separate gross-flow medians over five and up to twenty
  years. The longer case requires at least ten paired observations. The zero case sets
  both gross flows to zero. The same-year stress case uses the lowest recent observed
  balance and preserves its paired gross flows. The combined-extrema sensitivity can
  mix years. Its originating years and observed-range position are recorded. A trailing
  five-year median and MAD screen flags candidate changes when the difference exceeds
  the greatest of five events, 30% of the median or three scaled MADs. It assigns no
  cause or probabilities. Age shares come from reconciled flows or an explicit proxy.
- Data gaps can block individual scenarios. Cases with infeasible departures are
  reported, with other usable scenarios and historical results preserved.
- Internal migration between Czech municipalities comes from the public ČSÚ Mobilita API
  (`DojizdkovyProud`, matrix `migrace`, indicator `POCET`). `/TimeInfo` determines the
  available years; each annual response and its request URL, SHA-256 and retrieval time
  are pinned through the same content-addressed cache and `--offline` replay.
  `dojizdejiciPocet` records arrivals from a peer municipality into the selected
  municipality and `vyjizdejiciPocet` departures from the selected municipality to the
  peer. Responses are validated for requested geography and year, peer codes against the
  official ČSÚ territory register, unique pairs, non-negative integer counts, per-pair
  and directional published totals and `celkovyRozdil`. Only explicit pair rows are
  exported; an omitted pair is never filled as zero. Response structure is validated
  before coverage classification, so malformed `proudList` or missing count fields are
  rejected rather than accepted as zero or mislabelled as suppressed; an explicit null
  suppresses only its direction when the opposite direction can still be verified
  independently. A direction with some suppressed pair values keeps its explicitly
  published rows, including observed zeros, and marks the annual direction total as
  `partial` rather than discarding the published counts. Observed zero, unavailable,
  partial, suppressed and rejected data are distinguished in
  `domestic_migration_coverage.csv`; `domestic_migration.csv` holds the accepted
  year-by-year origin–destination rows with counts, status and source link. Directional
  totals are validated independently through one shared parser in
  `mobility_diagnostics.py`, so a mismatch in one direction rejects only that direction
  while the other direction remains independently usable. The unit is registered moving
  events between Czech municipalities and one person can be counted more than once. A
  source outage marks the affected years while preserving the rest of the demographic
  run and projection outputs. Rejected `/TimeInfo` bytes retain their SHA-256, source
  metadata and rejection reason in the source manifest and run identity instead of being
  discarded, so different rejected payloads have different fingerprints and identical
  inputs replay offline. Analytical findings `MIG-FLOW-*` and `MIG-COVERAGE-*` with
  value, unit, year, direction, status and source lineage are added to `evidence.json`;
  multi-year publication subtotals reference the annual findings and verify their sum.
  The payload has no separate year field, so the reference year is verified by the
  pinned `TimeExtent` request and `/TimeInfo`
  coverage.
- Moves from and to abroad are in `international_migration.csv`, one row for each year and
  direction. ČSÚ publishes them directly only for districts of municipalities with extended
  powers (ORP; data set `OBY06`, indicators `5403WZCI` and `5404WCIZ`). The number of a
  municipality is calculated: all its moves (MOS indicators `110400` and `110500`) minus its
  moves from or to other Czech municipalities (Mobilita). The same calculation is made for
  every municipality of the district, and its sum has to equal the published figure of the
  district. A run therefore also
  downloads the Mobilita responses of the whole district; the population part of a housing
  run does not need them and leaves these numbers out.
- A calculated number has the status `calculated`; a calculated zero is a known number. When
  a part is missing the status is `unavailable`, and when the sum differs or a remainder is
  negative it is `rejected`. The column `reason` says why, and the other direction and years
  stay usable. Years without Mobilita data, now those before 2021, are not estimated.
  Departures that people do not report are missing in the source. ČSÚ has no breakdown by
  country for municipalities in these data sets. Findings are named `MIG-ABROAD-*`.
- The calculation provides a local Markdown report, tables, evidence, validation and
  input parameters. The agent writes its own interpretation separately. The existing
  profile-driven site generator remains available for pinned editions. `publish-demography`
  is deprecated; prefer a demography-only composition run (`compose --domains demography`)
  published with `publish-composition`; see the
  [local review site procedure](workflow.md#build-a-site-from-autonomous-demography).

## Validation boundaries

Unit tests cover name disambiguation, official source selection, cache reuse, damaged
outputs, incomplete projection inputs, gross-migration verification, initial flow diagnostics and backtest cutoffs. Actual
acquisition and projection must also be verified on a real Czech municipality in a new
workspace. Record the natural-language prompt, input isolation and any intervention.
The case result assesses execution and repeatability. It does not validate long-term
forecast accuracy or establish generalization across every administrative situation.

## Retrospective checks

Add `--backtest` to a projection run. The defaults use origins 10, 6 and 3 years before
the latest closing stock, and hold out the following three years. Forecasts use training
observations through the origin. Fertility years, mortality-period ends and age/migration
inputs are bounded by that same date. Historical ORP names must agree with the official
crosswalk selection. The comparable validation excludes the 2021 census alternative
at all origins. All available scenarios are reported alongside persistence and a
median-stock-change comparator. Census and territory flags in evaluation periods remain
visible. Extracted series use the source releases pinned now, so earlier revisions may
be represented. This is a retrospective, not a reconstruction of past data vintages.

## Accuracy of projected births

The main scenario takes fertility from the last five years, `recent_fertility3` from the
last three. In December 2026 both periods were compared on 5,822 municipalities, all with
complete data and an area that changed by less than 1% in any year. Prague was left out,
because its ages are published under another code.

| Births in total for | Origins | Five years | Three years |
| --- | --- | ---: | ---: |
| the next 3 years | 2008–2022 | 13.7% | 13.1% |
| the next 10 years | 2008–2015 | 13.0% | 11.8% |

The error is the sum of the absolute errors of the municipalities divided by the observed
births, so large municipalities weigh more in it. Errors of the five-year period by size:

| Residents | 3 years in total | Single years | 3 years in total from 2022 |
| --- | ---: | ---: | ---: |
| up to 500 | 31.6% | 50.8% | 38.2% |
| 500–2,000 | 18.4% | 28.0% | 27.1% |
| 2,000–5,000 | 12.9% | 18.0% | 24.5% |
| 5,000–20,000 | 9.8% | 12.4% | 24.9% |
| over 20,000 | 8.3% | 9.1% | 25.1% |

Neither period foresees a turning point. From the origin 2022 both estimates were 23% too
high in total, and the error was 26.7%.

**Decision:** the main scenario keeps five years. The advantage of three years is small
compared with the error of both, and much of it comes from one long rise of fertility.
The population page shows the errors for the size of the published municipality.

To repeat the comparison:

1. Estimate women aged 15–49 of a municipality from its women aged 15–64 (`OBY02E`) and
   the single ages of its ORP (`OBY02B`). The exposure of a year is the mean of the stocks
   at its start and end. ORP ages start in 2003, so the first five-year origin is 2008.
2. For every origin, average the national rates (`OBY03DHVD`) over the period and scale
   them by `(observed births + 100) / (expected births + 100)` of the same period, as
   `cohort_calibration.fertility` does. Observed births are the MOS indicator `110200`.
3. Multiply the rates by the observed women of the target years, and compare the sum of
   births with the observed one. This measures the rates only.
4. Run `cz.demography_backtest.evaluate` on a random sample of municipalities of every
   size. It projects the women too. On 64 municipalities it gave 12.7% and 12.5%.

Update `BIRTH_ERRORS` in `publication_pages/demography_scenarios.py` together with this
section.
