# Verification procedures for municipal finance, peers, RUD and fiscal scenarios

Use these procedures with the canonical municipal-evidence-review skill. Review the
consuming municipality workspace outputs and pinned sources, not only summary prose.
Record whether each check was executed, what it found and any limitation that changes a
claim or decision.

## Autonomous municipal finance runs

- Confirm the resolved municipality, official code, district context and accounting
  entity/ICO. Check that approved, amended and actual budgets are distinct and incomplete
  current years are excluded from final comparisons.
- Verify run validation and rejected years; preserve missing versus observed-zero values
  and inspect reconciliation discrepancies and classification coverage. Confirm that
  financing operations are excluded from revenue and expenditure, and that functional
  expenditure reconciliation was checked.
- Name the CPI price index and base year for real values; confirm deflation uses that
  base and dated official population exposure rather than UCJED `pocob`. Treat
  selected-account debt as non-statutory and check debt completeness before debt claims.
- Reproduce at least one sensitive indicator from `annual.csv` and its source lines.
  Do not accept a finance run as a fiscal projection, RUD calculation or housing analysis.

## Municipal finance peer comparisons

- Confirm the focus municipality is excluded from peers and that automatic selection uses
  the documented adaptive band around the focus baseline population (or explicit official
  municipalities); no undocumented fallback band is allowed when baseline population is
  unavailable.
- Audit every eligible peer-year and verify excluded invalid peer-years are distinguished
  from absent years and metric-missing data. Report year coverage, gaps and any peer that
  was excluded.
- Check comparisons use identical years, indicator definitions, population exposure and
  CPI base year. Describe peers as descriptive context, not causal controls, and verify
  aggregate values include only commensurable peer-years.
- Recompute one comparative table or median from the peer rows and confirm it matches the
  reported output and source inventory.

## Czech municipal tax-sharing (RUD) runs

- Confirm exact decree validity periods, termination/repeal evidence and pinned Act
  versions; check decree metadata, allocation year, reference dates, weights, statutory
  rates, cap and transitional dates against the pinned legal texts. Unverified periods
  must remain unverified and never be extrapolated.
- Verify every annex input was validated: finite nonnegative values, integral population
  and employees, unique codes, required fields and the 10 ha per resident counted-area
  cap. Reconcile all published official shares and the focus share; check ČSÚ opening
  population and raw cadastral-area baselines and note source-vintage discrepancies.
- Keep three quantities separate: statutory allocation shares, tax-category-resolved
  modelled revenue and validated observed MONITOR revenue. Confirm the national tax base
  uses the official statutory gross-revenue dataset by category and the Act rate for each
  calendar year (plus the separate employment rate); reject the legacy aggregate transfer
  proxy. Check `tax_base_comparison.csv` and accept the statutory gross dataset as
  authoritative only where documented scope differences are resolved; an unresolved
  mismatch is a material validation failure.
- Confirm 2026 statutory shares may be calculated as-of-date, but incomplete-year national
  collections or MONITOR observations are unavailable/not final. Check bounded raw-area
  counterfactuals are marked uncertain, not exact, and observed revenue statuses and
  reasons are visible. Verify evidence source dependencies and rejected findings.

## Conditional fiscal implications of demographic scenarios

- Verify automatic dependency resolution or explicit runs: selected demographic, finance
  and RUD runs must have complete hashed inventories, accepted and mutually consistent
  checkpoint/validation statuses, consistent run-identity municipality and supported
  contracts. Reject failed/conflicting validation, tampered files, identity mismatches,
  unusable finance actual-year data and incompatible periods. Check selection policy:
  latest compatible demographic opening year, requested `--to` horizon honored and
  clipping recorded, conservative finance vintage contract ranking rather than
  fingerprint order, RUD period population reference matching the first fiscal year,
  stale-opening-year flags, and explicit rejection/decision reasons in `execution.json`
  or dependency decisions. Do not reuse wrong-municipality or stale runs silently.
- Confirm tax-base comparison coverage explicitly: `resolved_documented_scope_differences`
  requires all complete statutory years compared; empty or partial overlap must be
  labelled unavailable/partial, never resolved, and the selected tax-base year must be
  covered or validation must fail. Preserve independently verified share-only RUD
  evidence when monetary findings are rejected.
- Confirm every projected year and scenario recalculates the RUD share from full annex
  records and national denominators with coefficients, caps and raw-area bounds; a
  one-resident marginal extrapolation presented as a scenario result is invalid.
- Check the constant-population baseline exists and that annual and cumulative differences
  are relative to it under identical legislation, tax base and other municipalities.
  Check arithmetic of at least one annual and cumulative row and of one sensitivity
  difference.
- Audit stated assumptions for national population and other municipalities, school
  criteria scaling, employment, cadastral area and future tax bases. Verify constant-real
  tax base uses the latest complete statutory year and that real-growth, legislative,
  school and employment sensitivities are separate from demographic effects. Future
  legislation must be labelled hypothetical and not a guaranteed future legal regime.
- Export review: sensitivity actual inputs must match the values used (compare against
  core inputs and recompute at least one school and employment sensitivity from exported
  inputs/rates/bases). Check every evidence ID is distinctive and unique, including
  signed and fractional growth rates, and traces to an exact scenario/effect/assumption
  row in `effects_summary.csv`.
- Uncertainty review: requested, available, unavailable and bounded years must be
  distinct. Full-horizon cumulative bounds must be blank when any year is unavailable;
  `partial_cumulative_*` values are subtotals, never full-horizon bounds or zero. Annual
  and cumulative statuses must be separate so a bounded middle year cannot be labelled
  exact by an exact final year. Verify report, CSV, horizon and evidence agree, and
  terminal validation failure marks all emitted findings rejected with an unusable
  consumption contract.
- Identity review: execution-specific invocation/discovery provenance belongs in
  `execution.json`, not normalized analytical artifacts. The analytical fingerprint may
  stay equal across offline/online mode, auto/explicit selection or equivalent workspace
  paths while the artifact fingerprint changes with execution metadata; same-mode fresh
  replay should remain byte-identical. Confirm reuse refreshes execution metadata rather
  than preserving an obsolete request record. Do not accept publication approval or web
  publication claims from a fiscal run; approval remains pending.

## Historical housing runs

Verify municipality and demography dependency state/validation-status/identity and focus
panel reconciliation; verify per-metric statuses and that rejected observations do not
enter benchmarks, period totals, associations, evidence values or report values, and that
periods use validated opening-year population and propagate rejected/unavailable/method/
territory breaks. Check official source pins and reference dates (Census 2011-03-26 and
2021-03-26), canonical census row schema and units, official category/building-type/period
codes and hierarchy validation, finite nonnegative and integral counts, duplicate
quarantine, occupancy/total/denominator and cross-source reconciliations, and explicit
missing/unknown/non-exhaustive statuses; confirm officially non-exhaustive wall-material
or dwelling-count categories are limited rather than rejected. Verify reconciliation of
demographic panels isolates conflicting dependency chains without mixing fields or
reviving quarantined values, propagates rejected statuses through periods, associations,
peers and evidence, and preserves independent valid metrics. Verify SLDB 2011
`SLDB_DOMYBYTY.CSV` header/row validation, duplicate-municipality quarantine, house/
dwelling type additive identities, nonnegative exclusive category <= occupied denominator
(non-exhaustive totals allowed), age residual rules, and household hierarchy rejection
kept rejected rather than unavailable; confirm rejected historical observations never
produce calculated changes and detailed original-territory 2011↔2021 comparisons are
explicitly limited, not like-for-like. Verify missing or rejected age categories make
harmonized bands unavailable/rejected (never zero) without crashing other families,
years or municipalities. Verify MOS completed dwellings through 2024 and separate 2025
BVZ/RÚIAN method-break handling with MOS overlap discrepancies disclosed rather than
merged. Audit normalized peer metrics, adaptive band or explicit peers honoring min/max
at 2021 census date, peer exclusion of focus, zero-eligible cohort rows and separate
observed/missing/invalid/limited coverage. Inspect every evidence finding's source
dependencies against `sources.json` and dependency manifests: concrete contributing
source IDs only (no obsolete `sldb21_naren` or generic `mos`), RSO06 identified for dated
census cohort selection, historical comparisons list opening/closing/denominator sources,
BVZ 2025 sources included for 2025 peer/period findings, and missing source coverage not
presented as verified peer comparison. Inspect source-failure isolation, core-focus
failure marking all findings rejected, exact analytical output inventory, normalized
sources/parameters, `execution.json` invocation metadata, checkpoint reuse/tampering
rules, installed-wheel offline reproducibility and analytical identity across
offline/online and workspace modes; artifacts differ only through execution metadata.
Confirm substantive Czech report values, coverage and limitations, and that statistically
unoccupied dwellings are not treated as immediately available, building age is not
technical condition, census infrastructure is not current capacity, and
construction-migration correlations are not causal. Do not accept future housing demand,
household projections, replacement forecasts, affordability, prices, spatial capacity,
land availability or web publication claims from a housing run.


## Conditional housing demand runs

Verify selected demography projection and housing dependencies: checkpoint inventory and
output hashes, state/validation-status agreement, municipality identity, demography
opening/horizon contract and opening-stock reconciliation, housing coverage of Census 2021
through the opening year, vintage/selection decisions and explicit override compatibility.
Check baseline units: residents, households, occupied dwellings, unoccupied/total
dwellings and household members are distinct; one household is not equated with one
dwelling. Confirm Census 2021 values have their reference date, reconstructed opening
stock is explicitly labelled modelled from census plus accepted completions and explicit
boundary/other-net assumptions, and unavailable demolition/conversion/occupancy-change
observations are not zero. Verify the flat singleton baseline share policy is used
because verified local age-specific household formation rates are unavailable, and that
no unsupported age-specific headship rates are applied. Confirm historical construction
intensity excludes rejected/incomplete years and the 2025 RÚIAN method break, while
building age is contextual only and not used to infer technical condition, renovation,
demolition or lifetime. Audit all demographic scenarios and constant-population baseline;
check constant occupancy-density baselines, declining household-size and alternative
formation/sharing profiles, replacement/loss/conversion/reuse and partial activation
scenarios with configured activation capped by census unoccupied stock and zero
replacement/activation marked explicit assumptions. Verify annual and cumulative
stock-flow identities (`closing = opening + constructed + conversions - losses`),
additional occupied requirement versus gross new construction, required average intensity
against observed historical intensity, specified construction scenario surplus/deficit and
conditional accommodation capacity (not predicted migration). Confirm demand scenarios
already include migration, without a fabricated domestic/international split; migration comparison differences are
not double-counted. Check user population targets are labelled conditional scaled
requirements. Audit sensitivity variants for household size/occupancy density, replacement
rates, activation, future construction intensity/capacity and opening-stock uncertainty:
exported overrides, base values and effective options must reproduce actual outputs;
unavailable values propagate as unavailable; ranges are conditional contrasts, not
confidence intervals. Verify validation parameter bounds and impossible-assumption
rejection, scenario isolation, evidence unique IDs and source referential integrity
against dependency manifests, terminal validation failure with rejected evidence values
cleared, analytical identity separate from `execution.json`, checkpoint reuse/tamper/extra
file handling and installed-wheel offline reproduction. For D1–D5 acceptance also verify: horizon opening household counts and household change
use scenario-specific formation at progress 0 (including one-year horizons) rather than
the first projected year; fixed construction supply maintains occupied, reusable and
other-unoccupied buckets, applies released_units_reusable_share, uses gap-limited
conversions, reports unmet occupancy requirements and does not count other/unused stock as
available; same-date annual population overlaps between housing and demography are
reconciled (with territorial-break years excluded and March census not equated to
December annual stock), required bridge completion years drive candidate rejection and
identity is checked across parameters/validation/evidence/run-identity manifests;
downstream analytical fingerprints and file hashes exclude upstream execution.json while
full dependency artifact inventories remain verified and recorded only in execution.json
(legacy contracts explicit); historical construction uses a contiguous window, validates
population_exposure_status, preserves absolute completions when exposure denominators are
unavailable, discloses all bridge territorial/method-break years with conditional bounds,
includes denominator dependency source IDs, labels historical versus projected intensity
denominator bases separately, and keeps census total population versus residents in
dwellings distinct. Do not accept spatial capacity, development-area assessment, land
availability, affordability, real-estate prices, web publication or claims that
conditional requirements are market demand, financially feasible construction or legally
available development capacity.

## Autonomous spatial structure runs

Verify RÚIAN/cadastral geometry, ZSJ and municipality-part identity and actual source
reference dates (RÚIAN/cadastral Atom releases, VFR archive/header dates, ÚHDP date);
confirm snapshot selection does not present current RÚIAN/cadastral snapshots as
historical and that mixed vintages are disclosed. Check source pins/checksums, official
VFR/SC_D_POZEMKU codebook validation, discovery actual endpoints and isolated source
failures: a missing cadastral district or failed VFR/ÚHDP family must not delete
independent families or turn unavailable overlap/area values into zero. Verify VFR
supported version/record/batch/file-type/member/archive consistency and
PlatnostDatK/ISUI validity date distinct from distribution Datum; reject/isolate unknown
or mismatched validity and malformed XML/archives. Verify CRS EPSG:5514 for analysis and
EPSG:4326 longitude/latitude for GeoJSON, plausible projected coordinates and transformed
Czech geographic extent before consumption/export, strict final valid/non-empty/unique
geometry and ID postconditions, documented `make_valid` repairs/exclusions with
diagnostic original/repaired areas, identity quarantine decided before geometry
filtering, original-inventory cross-district parcel geometry/attribute ID conflict
detection before local geometry, membership or duplicate quarantine (a duplicate in one
district must not let the same ID survive in another district), raw-versus-accepted
inventory counts and inventory completeness propagation independent of availability
(quarantined/excluded records preserve accepted subtotals with partial coverage but
withhold complete land-category denominators, authoritative shares, `observed_absent`
zeros and verified ÚHDP matches), duplicate parcel/building ID quarantine, one-to-one
cadastral-code/ID attribute joins with post-quarantine audit recalculation, multipart
footprints counted once per VFR building, pairwise parcel overlap above the `1 m²` sliver threshold,
boundary gap/outside coverage, raw parcel area sum versus dissolved area, declared
`PAR_VYMERA` versus geometric area reconciliation, finite/impossible numeric rejection
and complete land-category denominator/share reconciliation with expected/observed
district coverage, missing-area versus observed-zero semantics and partial-share/
partial-domain ÚHDP withholding. Verify municipality parts (point
representatives), cadastral districts and ZSJ are not equated; official cadastral codes
versus address-point spatial inference carries explicit basis, and no single central
settlement assumption is imposed. Keep cadastral registered land categories distinct from
physical land cover/actual land use and available development land; do not accept owner
personal data or ownership fragmentation claims. Confirm same-date ÚHDP comparison only
when cadastral and ÚHDP dates match and mismatches null comparison values; missing VFR
attributes and footprint exclusions remain missing with coverage counts, not zero.
Check registered VFR dwellings are not occupied dwellings or population, completion year
is not technical condition, and configured gross-grid eligibility/coverage, objective
morphological core threshold (default 200 m, >=4 residential buildings, >=90% dwelling
coverage, >=10 recorded dwellings/gross ha) with reported edge-cell boundary shares,
dissolved boundary-clipped footprint coverage versus raw object/overlap/outside
diagnostics (coverage validated in 0-100; no known mapped footprint is unavailable, not
zero), and net residential parcel-proxy density (ambiguous/unmatched point joins and
missing dwelling counts counted separately) are not conflated or described as planning
zones/centres. Verify field-level source dates/source dependencies (including mixed
vintage conditional or unavailable derived metrics; unknown dates not verified match)
and missing optional source-family isolation. Inspect
unique evidence IDs and source references, authoritative/rejected/unavailable consumption,
terminal failure rejecting all findings/clearing values, exact analytical inventory with
normalized sources/parameters/contract version, `execution.json` holding retrieval
timestamps/resolved URLs/raw errors, analytical identity across workspace/offline/online
modes, checkpoint tamper/reuse and offline wheel reproduction. Confirm Czech report values
and scope restrictions: no plan acquisition, development-area inventory, constraint
overlays, available-land estimate, capacity/demand comparison, strategic recommendation
or web publication from a spatial run.

## Spatial planning and development constraints (phase 8B)

Verify `municipal-framework spatial-planning` (aliases `spatial-plans`,
`spatial-constraints`) consumes a validated phase 8A `spatial` run: checkpoint
inventory/analytical hashes/fingerprint, municipality identity, supported contract
`1.2.0` (unknown fails closed) and field-level source dates; reject tampered,
wrong-municipality or failed-validation upstream runs. Inspect NGÚP plan-document
metadata as preferred identity/status/date and verify explicit official/local conflicts
are flagged and excluded, only independently validated effective applicable documents
can supersede another plan (draft, future, expired, repealed, rejected or conflicting
documents cannot invalidate an effective plan), supersedes/amendment resolution does
not treat unmerged fragments as consolidated plans, document metadata is consistent
across all associated plan features with conflicting records quarantined and inventory
limitations propagated (no document-level promotion of draft features), and effective
versus draft, future and superseded versions remain correct. Verify accepted geometry is clipped to the selected
municipality with original/clipped areas recorded, entirely outside/wrong-municipality
areas rejected, cross-layer duplicate `(plan_id, area_id)` detected before quarantine,
and partial adapter inventory never labelled validated/complete. Verify machine-readable
plan geometry/regulations come only from documented local adapters or verified official
sources: no geometry fabricated from ambiguous PDFs/raster plans, original identifiers/
regulations/source references/source properties preserved, local input SHA-256 hashes
in analytical identity and paths only in execution metadata. Check regulation linkage
uses exact plan/area identity (no cross-plan area-only fallback), effective/validity
dates distinguish missing/malformed/inverted from open-ended intervals, future/expired/
orphan/rejected rules are excluded, and definitive residential eligibility requires
applicable validated regulations (declared assertions preserved but conflicts/unknown
not exposed as definitive). Verify local constraint coverage defaults to unverified
(`local_adapter_unverified_coverage`; complete local absence requires explicit verified
semantics and documented scope), unique descriptor identity includes source/layer/legal/
subgroup, pagination counts/IDs reconcile and truncated/duplicate pages are incomplete.
Verify independent constraints: VÚV TGM ISVS declared flood/active zones (active zone
legally binding; Q5–Q500 descriptive return-period layers `potentially_limiting`) and
water-protection layers, RÚIAN BPEJ with validated per-feature validity as-of date and
official protection-class table applicable on the requested date (pre-table historical
legal class unavailable; classes I–II not automatically unbuildable; missing BPEJ not
non-agricultural land), AOPK ČR protected areas/Natura 2000/ÚSES with legal status,
designation status and construction effect separated from advisory/analytical/
potentially limiting overlays, forest land category 10 from phase 8A, and explicit
unavailable reporting of restricted forest protection-zone and unified national
infrastructure datasets unless a verified local adapter is supplied. Confirm one
fail-closed policy across rows, combined/category summaries, geospatial exports and
evidence: unavailable/rejected/all-unknown constraint coverage is null and never zero or
counted available; verified absence is explicit zero only with complete verified
semantics/date and absence semantics; partial/unverified inventories are labelled lower
bounds without authoritative absence; undated present-day snapshots are not historical
coverage. Verify individual descriptor intersections against each own union and
combined/category unions against independent recomputation; material identity/union/
arithmetic/absence/evidence-reference failures produce `validation_failed`, gate all
findings/values, return nonzero and are never reused, while ordinary missing sources
remain explicit limited partial runs. Verify gross plan areas, independently validated
building point counts and occupied mapped footprints (missing footprints leave occupied
area null, not zero), parcel/building intersections, regulation/eligibility fields,
source dates/temporal compatibility, exact split evidence source references and partial
count labels, analytical/execution identity separation, checkpoint reuse/tamper
detection, exact analytical inventory and deterministic offline/wheel reproduction.
Confirm scope limits: no residential capacity, housing-demand comparison, ownership/
title, construction readiness/feasibility, strategic recommendation, composition or web
publication claims; designated development land or constraint intersections are not
legally available or feasible construction capacity.

## Residential development capacity and housing-demand comparison (phase 8C)

Verify `municipal-framework spatial-capacity` validates and consumes exact compatible
phase 8A spatial (`1.2.0`), phase 8B spatial-planning (`1.1.0`, matching upstream
spatial fingerprint) and optional validated housing-demand (`1.0.0`) runs: checkpoint
hashes/states/inventories, municipality identity, tamper rejection and no paths or
execution metadata in analytical identity; capacity output/analytical contract
`1.1.0` and exact 19-file analytical inventory including `opportunity_coverage.csv`.

Inspect `residential_area_inventory.csv` and `area_capacity.csv`: only effective,
analysis-included plan areas are capacity-relevant; existing stabilized residential
areas, territorial reserves, unknown-stage mixed-use, conditional/unknown/
non-residential areas and excluded draft/superseded/rejected plans carry no
additional development capacity. Confirm original plan area identifiers, declared and
upstream resolved eligibility preserved separately, no promotion of upstream conflict,
rejection, limited-only regulation evidence or declared-versus-upstream conflict, and
verified development/redevelopment designation required even for mixed-use. Check
general functional versus area-specific regulation scope, exact plan/area linkage,
quarantine of unresolved PDF/GIS identifier discrepancies without reassigning
area-specific rules, and explicit conditionality when capacity rests on general
permission while area-specific rules are unresolved, limited-evidence, unmodelled or
not supplied; missing coverage is not verified absence and verified condition text is
not satisfaction, compliance or numeric capacity translation. Inspect
`opportunity_coverage.csv` for counts, known gross and unique allocated area and
geometry status of modelled, non-modelled and unknown-eligibility opportunities;
confirm missing effective geometry is distinguished from geometry fully allocated away
by overlap and summary partial municipal status/limitations/evidence disclose
non-modelled and partial coverage.

Verify unique allocation of overlapping capacity areas and dissolved applicable
constraint coverage: only legally binding and potentially limiting descriptors with
valid numeric/absence coverage, complete inventory/spatial scope and known source dates
may support deductions; advisory-only coverage is unavailable, not zero deduction;
partial observed applicable layers are explicitly partial-input conditional scenarios,
and missing necessary data is unavailable. Confirm physical mapped occupation, parcel
structure, legal constraints and analytical assumptions remain distinct.

Verify each registered building ID is assigned globally once to unique eligible
geometry using deterministic strict-interior then lexicographic boundary tie-break,
with independent union-ID/dwelling reconciliation and separate missing-attribute,
missing-geometry and duplicate-ID counts. Available-only point coverage is a partial
lower bound, never complete stock; exact replacement/additional/net metrics must be
withheld and justified bounds published when partial existing stock blocks them,
preserving area/gross metrics. Inspect explicit full-replacement redevelopment
stock-flow accounting (not demolition prediction): gross new-build capacity, affected/
removed old stock, replacement units, positive additions, unreplaced stock loss and
signed net change; verify identities gross new-build minus removed = signed net =
positive additions minus unreplaced loss, ordering/bounds, nonnegative positive
additions distinct from signed portfolio net change, and conditional/bounded unknown
retention or removal.

Inspect versioned low/central/high scenario assumptions and bounds in
`capacity_assumptions.csv`: illustrative 12/20/30 density defaults are not statutory
limits; observed phase 8A density context uses non-equivalent gross-grid/footprint
denominators and must expose calibration limits rather than pretend calibration;
verify absence of invented legal density/height/floor-area/plot limits and
stock-flow/summary arithmetic reconciliation. Check `development_conditions.csv`
preserves verbatim regulatory/constraint conditions with condition scope, document and
identifier separately from assumptions, reports area-specific verified/not-supplied/
conflict coverage and remaining unverified IDs/conditions without inferring ownership,
infrastructure capacity, economic viability, developer interest, construction
readiness or arbitrary readiness scores.

Verify `capacity_demand_comparison.csv` uses exact planning reference cutoff
max(as-of, effective plan date), validated remaining demand slice from
`construction_requirements.csv` after the cutoff with linear partial-year proration,
consumable status allowlist and semantic validation (nonnegative gross/losses while
signed occupied change is legitimate). Confirm plan snapshots outside demand horizons
and inconsistent years are incompatible; 1- and 15-year horizons are not equated.
Check explicit linear realization schedule prorated to actual remaining overlap,
separate gross new-build capacity vs gross construction requirement under explicit
redevelopment/removal accounting, contextual signed net stock change vs signed
occupied requirement without occupancy/reserve/reuse satisfaction claims, replacement
units vs modeled exogenous losses separately without double counting, historical gross
completions vs gross annual equivalent under the same schedule, signed differences
preserved, ratios withheld for zero/negative denominators, and incompatible/
unavailable rows null rather than zero; excess capacity never proves satisfied demand
or deliverable supply.

Confirm stable evidence IDs/source references, exact validated JSON/GeoParquet/GeoJSON
inventories and CRS, explicit consumption statuses and terminal validation failure
gating (all findings/values rejected/cleared, nonzero CLI, no reuse) alongside normal
unavailable/partial limited runs, plus checkpoint tamper/reuse and offline/wheel
identical analytical artifacts. Confirm scope limits: composition integration is
provided by the `compose` workflow without new analytical models; no web publication,
strategic recommendations, investment feasibility, legal land-availability or
construction-readiness determination.

## Composed cross-domain analyses

Verify `municipal-framework compose` (alias `cross-domain`) outputs as a separate layer
over independently validated domain runs; numerical results must come from the standard
domain workflows, not a parallel calculation engine. Spatial, spatial-planning and
spatial-capacity domains participate in the same registry, dependency closure
(spatial-capacity requires spatial and spatial-planning; housing-demand is optional
and included when capacity-demand comparison is requested), explicit validated
overrides and automatic acquisition while standalone spatial-capacity composition
without housing-demand remains valid. Confirm exact compatibility of municipality
identity, contracts, analytical fingerprints, recorded capacity dependency analytical
file inventories (excluding execution metadata), spatial snapshot and actual source
dates, planning as-of/effective plan dates, exact local plan/regulation/constraint
adapter content-identity inventories per explicitly specified role (including
multiplicity; unreadable/missing explicit inputs fail clearly, unspecified roles disclose
actual adapters), capacity scenario version/assumptions and linked housing-demand
scenario identities/opening/effective horizon. Verify planning/capacity dependency
validation rejects hard failures and non-authoritative consumption contracts while
accepting limited/empty-geometry valid runs. Incompatible required snapshots, dates,
fingerprints or adapter identities are contradictions/rejected candidates; an optional
capacity-demand comparison dependency identity/horizon mismatch withholds only the
comparison and keeps static capacity usable. Verify requested vs actual spatial scope,
unavailable effective plan geometry, non-modelled opportunities and partial
area-specific regulation coverage. Inspect spatial highlights, integrated indicators,
manifest/validation/sources geospatial artifacts (file references, SHA-256 checksums,
EPSG:5514 analytical and EPSG:4326/CRS84 web CRS, contract versions, source dates,
usability metadata, with upstream artifact validity distinguished from composition
provenance-only usability) without geometry simplification, scenario linkage capacity
fields with metric-specific evidence IDs, and Czech report disclosures. Confirm all
spatial consumer metrics (nested rows, land indicators, bounds, scenario linkage,
evidence, report) pass fail-closed status/evidence gating: bounds require accepted
status, rejected/unavailable/unknown status and rejected findings clear values, observed
zero is preserved, missing central capacity does not fall back to another scenario, and
terminal failure clears consumer values leaving labelled non-consumable provenance.
Confirm capacity-demand comparisons are consumed only with a selected validated
housing-demand run matching recorded identity/inventory and exact scenario ID, profile,
stock, opening year, effective composition horizon, comparison status, units and
validated annual-slice/overlap semantics; shorter effective horizons withhold upstream
longer-horizon comparisons without transplanting/rescaling, static capacity and other
domains remain usable, and the same decision applies to comparison evidence identified
by dataset/row_key/field without a numeric year, highlights/counts, consistency,
linkage and report. Preserve spatial distinctions: registered land categories
versus actual land use; mapped occupation versus available land; effective plans versus
draft/superseded plans; verified constraints versus analytical overlay deductions;
stabilized areas versus development opportunities; gross new-build versus exact
additional, replacement, unreplaced loss and signed net stock change; exact values
versus conditional bounds (bounded never exact, unavailable never zero); theoretical
capacity versus conditional delivery; housing requirements versus market demand; and
potential residents not as demographic forecast or direct fiscal revenue basis.
Confirm base installation remains functional without optional spatial extras,
geospatial artifacts are preserved without recalculation, rejected evidence/tampered
geospatial artifacts fail closed, partial failures preserve independent domains, and
offline/wheel replay reproduces analytical identity.

- Confirm requested and required domain scope closure (`manifest.json`/`validation.json`):
  every requested domain and recursive dependency is accounted for; arbitrary independent
  subsets work; dependency graph is acyclic; no requested scope is silently reduced.
  Check missing-domain acquisition through standard workflows with shared verified caches,
  offline reuse-only behavior, explicit overrides checked for validity/municipality/scope,
  and that failed, conflicting, tampered or incompatible runs are rejected with reasons.
  Check `partial_failure`: successful independent domains remain traceable; failed or
  unavailable domains/dependents are explicit unavailable areas, never zero-filled or
  described as covered. Confirm internal nested workflow runs such as a housing run's
  private observation-only `demography` child are excluded from independent dependency
  discovery and do not appear as rejected dependency noise; an explicitly supplied path
  is still validated deliberately.
- Inspect `checkpoint.json`, `manifest.json`, `validation.json`, `evidence.json`,
  `sources.json`, `parameters.json`, `run_identity.json`, `execution.json`,
  `domain_summary.csv`, `cross_domain_consistency.csv`, `scenario_linkage.csv`,
  `integrated_indicators.csv` and Czech `report.md`. Verify exact analytical inventory
  and hashes, selected analytical fingerprints/contract versions, full upstream artifact
  inventories only in execution metadata, checkpoint reuse/tamper/extra-file handling,
  offline reproduction and byte-identical analytical files across workspace paths,
  execution modes and upstream `execution.json` variation (artifact fingerprint may
  differ through execution metadata only).
- Audit cross-domain consistency and classify results correctly:
  - official code/name/district identity and territorial validity; disclosed
    territorial/census/housing-method breaks limit comparison rather than creating
    contradictions;
  - population values at identical reference dates (demography vs housing year-end
    annual stock; dated finance closing-stock exposure vs demography same year-end or
    legacy undated exposure vs prior year-end; fiscal scenario input vs demography
    1 January opening/closing instant; housing-demand scenario population vs demography
    closing population; fiscal vs housing-demand scenario inputs at matching dates);
  - demographic scenario identity sets and opening/final horizons across demography,
    fiscal and housing-demand; available vs explicitly unavailable scenario records;
  - observed opening, projection opening and fiscal baseline populations;
  - distinct resident/household/occupied-dwelling/total-dwelling units, additive
    identities and stock-flow checks;
  - Census 2021-03-26 versus annual 2021-12-31 recorded as a legitimate methodological
    difference, never forced equal;
  - nominal/real monetary price bases (finance CPI base, fiscal constant-real tax-base
    year) and hypothetical future-law assumptions;
  - fiscal selected regime existence in selected RUD periods;
  - exact recorded upstream fingerprints for fiscal/housing-demand; housing's internal
    observation-only demography reconciled by same-date accepted population overlap,
    not falsely equated with a projection run;
  - missing/rejected/limited observation propagation. Hard contradictions (same-date
    population mismatch, incompatible horizon/identity, unresolved source reference,
    duplicate evidence ID) must yield `validation_failed`, reject all emitted findings,
    clear values and raise rather than remain usable.
- Verify consolidated evidence: stable unique namespaced IDs (domain and cross-domain)
  referencing original finding IDs/statuses, explicit consumption statuses and
  `usable=false` for rejected/unavailable findings with values cleared; source references
  resolve; identical physical source objects are stored once with aliases and
  `direct_domains`/`used_by`; dependency references and complete source dependency chains
  are traceable; cross-domain derived findings and scenario linkage are conditional
  co-occurrence, not causal or strategic conclusions. Cross-check report/manifest
  coverage of demographic trends/scenarios, financial position and descriptive peer
  benchmarks, RUD/fiscal conditional effects, historical housing stock/construction,
  conditional housing requirements, consistency, limitations and unavailable areas.
- Verify requested versus actual scope in `manifest.request.scope_coverage` and each
  domain's `requested_scope`/`actual_scope`/`coverage`/`dependency_minimum_scope`:
  explicit historical `--from`/`--through` bounds and actual usable years (omitted and
  domain-unsupported years listed separately, including RUD pre-earliest-regime limits);
  normalized finance peer settings vs actual peer metadata (omitted peer coverage is
  explicit, requested `none` suppresses peer usage); RUD explicit `--as-of` exact match
  (no later information); housing-demand assumptions/population targets; effective
  horizon vs labelled upstream projection end year. Distinguish a complete requested
  historical finance analysis (`financial_scope_kind`) from a limited dependency-only
  finance baseline sufficient for fiscal scenarios; never record a short fallback as
  full history or weaken finance audit validation to make composition succeed.
- Verify one effective scenario horizon is used consistently in highlights,
  scenario linkage, integrated indicators and report while the longer upstream projection
  is only labelled source scope; missing scenario endpoints are unavailable, not
  silently replaced by later years, including one-year horizons. Verify history-only
  demography is typed with `projection_available=false`, composes historical subsets
  without scenario values, cannot satisfy fiscal/housing-demand projection dependencies,
  and clean scenario-dependent composition requires `--to YEAR` (or existing validated
  projection).
- Verify fail-closed consumer gating: rejected/unavailable metrics never leak from raw
  CSVs into highlights, integrated indicators, scenario linkage, manifest or report;
  unknown upstream evidence statuses fail closed and are flagged; bounded findings stay
  bounded; terminal validation failure gates all consumer values/diagnostics as
  explicitly rejected and unusable. Verify normalized partial-failure outcomes/codes
  and deterministic reasons enter analytical identity while raw error/path diagnostics
  stay only in `execution.json`; differing errors of the same category reproduce
  identical analytical files/fingerprint, same-fingerprint reuse cannot serve stale
  diagnostics, and recovery changes identity.
- Reject interpretations that equate additional RUD revenue or fiscal differences with
  net municipal fiscal benefit, budget forecasts, legal entitlement or guaranteed future
  legislation; equate conditional housing requirements with market demand, financially
  feasible construction or legally available capacity; describe peers as causal
  controls; present cross-domain linkage as causality; or use rejected/unavailable
  findings. Confirm no new analytical model, land-availability determination or
  web publication claim arises from the composition run, and publication approval
  remains pending.


## Composition publication verification

Verify `municipal-framework publish-composition RUN --out SITE` (publication contract
`1.0.0`, composition contract `2.1.0`) as a separate consumer of a validated composition
run: verify checkpoint/analytical fingerprint/file inventory, contract agreement,
manifest/validation/evidence identity, selected domain fingerprints, geospatial contracts
and located upstream validated runs; reject tampered, inconsistent or terminally failed
inputs before output creation. Confirm publication values come only from usable gated
evidence/highlights/indicators/scenario linkage, rejected/unavailable/unknown values are
absent or blank (never zero), observed zero is preserved, effective-horizon capacity
comparisons are withheld when longer upstream rows exist (no transplant/rescale; static
capacity remains), and raw upstream CSV rows are not republished unchecked. Verify Czech
pages/navigation only for selected domains, accessible charts/tables, print edition
without scripts, offline local assets, deterministic maps from verified EPSG:4326 layers
with presentation-only simplification documented and unavailable plan/capacity geometry
omitted, safe optional AI interpretation separated from deterministic calculation and
pending human approval, and `publisher_authorized=false`/review-candidate state.
Inspect `distribution-inventory.json` for component-level rights, licence obligations,
excluded raw archives/other municipalities/private metadata/paths/personal data and
unresolved components; confirm no private invocation paths or execution metadata leak.
Verify claim and finding registers cover genuine reader-visible values (including
visible annual tables, not only generic figure descriptions), source attribution and
licences, numerical claim reconciliation, local links/anchors, geospatial asset validity,
distribution inventory completeness and byte-identical repeated/offline/installed-wheel
outputs.

Verify the effective horizon boundary across every emitted scenario artifact: demography
and housing-demand annual JSON/JS data, static and interactive charts, exact tables,
data exports, captions, scope metadata, evidence references and the print edition must
all end at the effective composition horizon even when retained upstream dependencies
run longer; historical observations and independent static capacity remain. Check that
no annual scenario dataset or download groups rows beyond the horizon and that
beyond-horizon findings are excluded from public evidence and marked excluded in the
finding register.

Treat rendered layout and editorial completeness as release-candidate criteria. Inspect
actual browser renders at 390 px, 768 px and 1280/1440 px with JavaScript both enabled and
disabled, keyboard table scrolling and A4 print/PDF, not only static HTML/CSS source.
Detect viewport overflow, squeezed text columns or one-character table columns,
inaccessible tables, clipped localized SVG/chart labels and script leakage or
interactive-only blocks in print. Confirm reusable table layout, wide data container,
natural word wrapping, nowrap numeric cells, wrapping numeric headers, locally scrollable
focusable wrappers with visible hints, compact Czech cross-domain tables with explicit
static central capacity, concise Czech consistency summary with raw diagnostics in
collapsed details/downloads, and honest non-script exact tables for every material chart.
Confirm scenario catalogues reuse canonical Czech labels and pinned numeric inputs,
distinguish demographic/housing/fiscal/capacity families, disclose missing inputs,
define specialist terms in Czech and keep raw scenario IDs out of primary reading text;
validate claim coverage of actual displayed values against authoritative evidence.
