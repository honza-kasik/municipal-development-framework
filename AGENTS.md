# Municipal Development Framework

Use one canonical skill directory under .agents/skills. For provider installation see
docs/skills.md. Follow the shared evidence, rights and checkpoint guidance in .agents/shared.

Before you add, change, move or review code, tests or page templates of this framework, read
[docs/development.md](docs/development.md). It sets one responsibility per module, small
files and functions, and the checks that prove a move changed no result.

When a user asks about the population of a Czech municipality, read municipal-analysis
and carry the analysis through to a local, source-linked result in the current turn.
Run the CLI from a separate municipality workspace, including when you start the agent
in the framework checkout. Translate the natural-language question into a municipality name or code, a relevant
observation window and an optional projection endpoint. Set up the Python environment
if needed and use `municipal-framework demography` for standard public data. A prepared
profile or supplied data file is optional. Verify ambiguous places against official
codes and districts and use available context before asking the user.

Read the run validation and evidence, check the population balance and scenario
assumptions, then write a separate interpretation answering the question. Preserve
available work if a source or a scenario is unavailable. Use the existing workflow for
pinned historical profiles and retain their original numerical behavior. Keep the
deterministic outputs, agent interpretation and human approval as separate records.
When the user requests a web presentation, read municipal-publication and prefer
`municipal-framework compose <municipality> --domains demography ... --out COMPOSITION_RUN`
followed by `municipal-framework publish-composition COMPOSITION_RUN --out SITE` on a
validated cross-domain composition run (composition contract 2.1.0, any meaningful
subset of the fourteen domains, including demography alone and history-only demography);
`municipal-framework publish-demography RUN --out SITE` is a deprecated compatibility
publisher for existing autonomous runs. Add `--interpretation FILE --ai-tool NAME` for a
separate AI narrative where supported. Use the actual AI tool name. Publication must consume
verified analytical outputs only, gate values through the composition consumption policy,
respect the effective horizon for capacity-demand comparisons, integrate verified map
layers offline without fabricating unavailable geometry, maintain claim/finding and
component-level distribution/rights registers and keep deterministic analysis, AI
interpretation and human approval distinct. Generate and verify the local website in
the municipality workspace; clip every annual scenario chart, dataset, and export
to the effective composition horizon, publish a verified Czech scenario
catalogue/glossary from pinned inputs, provide honest non-script exact tables for every
material chart, and perform actual rendered browser acceptance at mobile/tablet/desktop,
keyboard, disabled JavaScript and offline before delivery (not static CSS
inspection alone). External publication or deployment requires explicit authorization.

When a user asks about the finances of a Czech municipality, read municipal-analysis
and carry the analysis through to a local, source-linked result in the current turn.
Run the CLI from a separate municipality workspace, including when you start the agent
in the framework checkout. Translate the question into a municipality name or code, a
complete-year observation window and a district when the name is ambiguous. Set up the
Python environment if needed and use `municipal-framework finance` for standard public
MONITOR, UCJED and ČSÚ data. Verify the resolved municipality and accounting entity,
inspect the run validation, distinguish missing values from observed zeros, check
reconciliation discrepancies and classification coverage, verify functional expenditure
reconciliation, peer comparison coverage and debt completeness, and write a separate
interpretation answering the question. Preserve available years when an optional or
annual source is unavailable. Automatic peer selection defaults to the documented
adaptive band around the focus baseline population (no fallback band when that population
is unavailable) and excludes the focus municipality; explicit peers must be official
municipalities. Audit every eligible peer-year, exclude invalid peer-years explicitly,
distinguish invalid from absent and metric-missing data, and report coverage status and
year gaps. Keep comparisons to identical years, indicator definitions, population
exposure and CPI base year, and describe peers as descriptive context rather than causal
controls.
Keep approved, amended and actual budgets apart, exclude incomplete current years, keep
financing operations out of revenue and expenditure, name the price index and base year
for real values, use dated official population exposure rather than UCJED `pocob`, and
describe selected-account debt as non-statutory. Do not implement fiscal projections,
RUD scenarios, housing integration or web publication from a finance run; external
publication requires explicit authorization. Report the workflows and checks actually
executed.

When a user asks about Czech municipal tax-sharing revenue (RUD), read municipal-analysis
and carry the analysis through to a local, source-linked result in the current turn. Run
the CLI from a separate municipality workspace and use `municipal-framework rud` for
verified statutory periods and official sources. Translate the question into a
municipality name or code, a requested year window, an as-of date where relevant and a
district when the name is ambiguous. Verify the resolved municipality and source
provenance, inspect validation, confirm that decree metadata, exact legal validity
periods and termination/repeal sources, pinned Act provisions, all annex inputs and
published official shares, ČSÚ opening-population and cadastral-area baselines match,
and preserve unverified periods without extrapolation. Keep statutory allocation shares,
tax-category-resolved modelled revenue and validated observed MONITOR revenue distinct;
account for population-size (progressive and city) coefficients, the 10 ha per resident
counted-area cap, raw cadastral area for cap-binding counterfactuals and school-related
criteria. Treat raw-area-uncertain or bounded marginal scenarios as uncertain, not exact.
Allow current 2026 statutory calculations as-of-date without treating incomplete-year
financial observations as final. Explicitly document unavailable inputs, assumptions and
legislative limitations. Do not apply current legislation or another period's parameters
backwards, do not invent missing parameters, and do not implement long-term fiscal
projections, RUD scenarios or web publication from a RUD run. Write a separate
interpretation answering the question and report the workflows and checks actually
executed. Keep municipality-specific findings and narratives in the municipality
workspace.

When a user asks about the conditional fiscal implications of Czech municipal
demographic scenarios, read municipal-analysis and carry the analysis through to a
local, source-linked result in the current turn. Run the CLI from a separate
municipality workspace and use `municipal-framework fiscal` to combine validated
autonomous demographic, finance and RUD runs. In an empty or incomplete workspace,
bootstrap missing dependencies with the documented demography (`--to`), finance and
statutory RUD commands, inspect their validation and run identity, and then select the
compatible runs explicitly; do not ask the user to prepare files or run commands.
Resolve analytical dependencies automatically when compatible runs exist (or accept
explicit verified runs), reusing existing outputs and rejecting tampered,
wrong-municipality, conflicting-state, failed-validation or incompatible-period runs.
Prefer the latest compatible demographic opening year and requested `--to` horizon over
longest projections or arbitrary fingerprints, and flag stale opening years explicitly.
Require the selected tax-base year to be covered by the legacy-versus-statutory
comparison; empty or partial comparison must never be reported as fully verified.
Recalculate the RUD share and modelled revenue for every projected population and
scenario from the full annex records and national denominators; do not extrapolate the
marginal effect of one resident. Verify the statutory tax base against the official
Financial Administration statutory gross-revenue dataset and document resolved
scope differences (`tax_base_comparison.csv`). Keep demographic effects distinct from
legislative and macroeconomic sensitivities, include a constant-population baseline,
annual and cumulative differences, constant-real-tax-base assumptions and explicit
sensitivity runs. Export actual alternative sensitivity inputs and unique deterministic
evidence IDs. Preserve unavailable versus bounded coverage with separate annual and
cumulative statuses, never substitute zero for unknown effects, and mark all findings
rejected with a consumption contract on terminal validation failure. Document
assumptions for national population, school criteria, employment, cadastral area and
future tax bases. Treat future legislation as a conditional assumption, never a
guaranteed future legal regime. Keep analytical artifacts normalized and execution
provenance in `execution.json` with distinct analytical and artifact fingerprints. Write
a separate interpretation answering the question. Do not implement web publication or
expenditure forecasting from a fiscal scenario run. Report the workflows and checks
actually executed. Keep municipality-specific findings and narratives in the
municipality workspace.

When a user asks about Czech municipal historical housing and residential development,
read municipal-analysis and carry the analysis through to a local, source-linked result
in the current turn. Run `municipal-framework housing` from a separate municipality
workspace; in an empty workspace let it bootstrap the autonomous demography dependency.
Reuse autonomous demographic acquisition and validated population/migration indicators,
MOS annual completed dwellings, official Census 2021 datasets, official SLDB 2011
houses/dwellings and households archives, official RSO06 historical census series and
the official ČSÚ BVZ 2025 municipal completions workbook (held separately with the 2025
RÚIAN method break). Inspect demography state/identity consistency, validation issues and
per-metric statuses; propagate rejected observations as excluded from benchmarks,
periods, associations, evidence values and the report; keep buildings, dwellings,
households and residents distinct; distinguish missing and unknown categories from
observed zeros; validate official codes, totals, hierarchies, denominators, duplicate
quarantine and source-failure isolation; isolate demographic reconciliation dependency
chains without mixing panels or reviving quarantined values; keep rejected 2011 household
hierarchy and invalid/duplicate observations excluded from calculated changes and label
detailed original-territory 2011 comparisons as limited; handle missing/rejected age
categories without crashing; verify direct evidence source provenance and referential
integrity (including RSO06 cohort selection and BVZ sources); do not treat statistically unoccupied dwellings
as immediately available; do not infer technical condition from building age; do not
treat construction-migration correlations as causal; compare peers with the existing
adaptive band or explicit lists and identical definitions; integrate 2011 data only
under validated original-territory/definition compatibility and compare harmonized
categories only; flag census definition changes and non-exhaustive categories; verify
analytical versus execution identity and exact checkpoint inventory. Do not implement
future housing demand, household projections, replacement forecasts, affordability,
prices, spatial capacity or web publication from a housing run. Report the workflows and
checks actually executed.

When a user asks about conditional housing demand or residential development scenarios,
read municipal-analysis and carry the analysis through to a local, source-linked result
in the current turn. Run `municipal-framework housing-demand` from a separate municipality
workspace. In a clean workspace first acquire/validate the autonomous demography projection
(`municipal-framework demography <municipality> --to YEAR`) and autonomous housing
(`municipal-framework housing ...`) dependencies, or pass explicit validated
`--demography-run`/`--housing-run` overrides; do not ask the user to prepare inputs. Reuse
the Litovel-extracted household-anchor and dwelling-year accounting model, validated
demographic scenarios, Census 2021 households/dwellings/residents, historical construction
intensity and building-age context. Keep households, occupied dwellings and residents
distinct; label reconstructed opening stock explicitly as modelled; distinguish observed
statistics, reconstructed baseline, conditional scenarios and unsupported conclusions;
isolate rejected/unavailable inputs and never substitute zero; validate dependency
identity/hashes/horizon compatibility and same-date annual population overlap (without
equating March census to December annual stock), opening-bridge break bounds, historical
contiguous-window/exposure-status coverage and absolute completion retention, assumptions
and stock-flow identities including released-dwelling policy and explicit unmet supply
requirements, unique evidence IDs and source referential integrity; separate analytical
identity from upstream/downstream `execution.json` (dependency analytical-file hashes
only); verify checkpoint reuse/tamper detection and offline replay. Reuse the
aggregate migration diagnostics without fabricating domestic/international splits or
double-counting migration already in demographic scenarios. Do not infer demolition,
condition, renovation or lifetime from building age; do not treat unoccupied dwellings as
automatically available; do not present conditional requirements as market demand,
financially feasible construction or legally available capacity; do not implement spatial
capacity, development-area assessment, land availability, housing affordability,
real-estate prices or web publication. Report the workflows and checks actually executed.

Keep municipality-specific sources, findings, legal decisions and narratives in the
consuming municipality workspace. Report the workflows and checks actually executed.

When a user asks about the existing spatial structure, land parcels, registered land
categories, settlement structure, building stock or residential density of a Czech
municipality, read municipal-analysis and carry the analysis through to a local,
source-linked result in the current turn. Run `municipal-framework spatial` from a
separate municipality workspace, installing optional `".[spatial]"` extras when needed.
Use the municipality name or code and district when ambiguous; resolve against the
official ČSÚ territory register and use `--snapshot YYYY-MM-DD` only where official
archives exist (VFR and ÚHDP), recording actual RÚIAN/cadastral/VFR/ÚHDP dates and
disclosing mixed vintages without pretending current snapshots are historical. Verify
VFR format contract (supported version, Platne record, Plna batch, file type, archive
member/name/date consistency, distribution Datum versus validity PlatnostDatK/ISUI);
unknown or mismatched validity dates reject/isolate the VFR family rather than become a
verified match. The
workflow autonomously discovers and pins RÚIAN municipality/cadastral archives and Atom
metadata, VFR monthly building/codelist archives, the official SC_D_POZEMKU codebook and
quarterly ÚHDP archives in a content-addressed cache, preserving independently usable
families when a source fails. Inspect validation, documented geometry repairs/exclusions
with strict final geometry/ID postconditions, identity quarantine before geometry
filtering, original-inventory cross-district parcel geometry and attribute ID conflict
quarantine before local geometry/membership/duplicate quarantine, raw-versus-accepted
parcel inventory completeness propagation (quarantined or excluded records preserve
accepted counts/area subtotals with explicit partial coverage but withhold complete
land-category denominators, authoritative municipal shares, observed-absent categories
and verified ÚHDP matches), duplicate quarantine, sliver/overlap and boundary-coverage
tolerance, area and land-category denominators with explicit expected/observed district
coverage, missing-area versus observed-zero semantics (withhold partial shares and
partial-domain ÚHDP matches), one-to-one cadastral-code/ID attribute joins and
post-quarantine audit recalculation, source-compatible ÚHDP comparison, VFR
attribute/footprint coverage and registered building statistics; distinguish per-object footprint sum diagnostics from
dissolved boundary-clipped municipal coverage (validated in 0–100, unavailable when no
mapped footprint is known); reject implausible/non-finite coordinates before
consumption/export and keep optional source-family failures isolated; keep municipality
parts, cadastral districts and ZSJ
distinct, and distinguish official administrative relations from point-based spatial
inference. Keep buildings, dwellings, addresses, parcels and residents distinct; never
equate cadastral registered land categories with physical land cover or actual land use,
never treat unbuilt, garden or agricultural land as available development land, never
treat missing attributes as zero, never equate registered VFR dwellings with occupied
dwellings or population, and never infer technical condition from completion year. Use
EPSG:5514 for metric operations and EPSG:4326 for web GeoJSON; document configurable grid
size, cell eligibility, minimum sample/coverage and footprint/net density denominators
and record effective settings in analytical identity; report gross-cell boundary edge
share without silently changing the gross denominator; morphological core/peripheral
grids are not legal/administrative centres. Report field-level source dates/temporal
compatibility (mixed cross-vintage metrics conditional, unknown dates not matches) in
rows, evidence and geospatial layer contracts; never substitute a RÚIAN date for VFR or
parcel field dates. Write a separate
interpretation answering the question. Do not implement municipal land-use plan
acquisition or interpretation, legally designated development-area inventories, flood/
soil/constraint overlays, available development land estimates, future residential
capacity or housing-demand comparisons, strategic recommendations or web publication
from a spatial run. Spatial domain composition is provided by the existing
`municipal-framework compose` workflow (phase 8D); report the workflows and checks
actually executed and keep municipality-specific findings and narratives in the
municipality workspace.

When a user asks about existing municipal land-use plans, development, redevelopment
or stabilized areas, planning regulations or spatial development constraints, read
municipal-analysis and carry the analysis through to a local, source-linked result in
the current turn. Run `municipal-framework spatial-planning` (aliases
`spatial-plans`, `spatial-constraints`) from a separate municipality workspace,
reusing a validated phase 8A `spatial` run (discovering it under `--runs-root` or
acquiring it online when needed) and the shared content-addressed spatial cache;
enforce the supported phase 8A contract `1.2.0` and fail closed on unknown versions.
Use official NGÚP planning-document metadata as the preferred identity/status/effective
date; flag explicit status/date conflicts with a local adapter and exclude the
unresolved version rather than promoting it. Only independently validated, effective
and applicable documents may supersede another plan; draft, proposed, future, expired,
repealed, rejected or conflicting documents must not invalidate an effective plan.
Validate consistent document metadata across all associated plan features, never
promote draft/inconsistent features to effective through document-level resolution, and
quarantine conflicting records with inventory limitations propagated. Resolve
`supersedes_plan_id` and same-family version relations; do not treat unmerged amendment
fragments as a complete consolidated plan. Restrict accepted plan geometry to the
selected validated municipality boundary
(record original/clipped areas and reject entirely outside or wrong-municipality areas),
detect cross-layer duplicate `(plan_id, area_id)` before quarantine and propagate partial
adapter inventory status; preserve rejected/draft/expired metadata without using it in
effective metrics. Never fabricate geometry from ambiguous PDFs or raster plans. Support
the documented local GeoJSON/GeoPackage plan, JSON/CSV regulation and GeoJSON/GeoPackage
constraint adapters when standardized machine-readable data are unavailable, preserving
original identifiers, regulation texts, source references and exact input SHA-256
values. Link regulations only to the exact effective `plan_id`/`area_id` (no area-only
fallback across documents), validate effective/validity date intervals (missing,
malformed and inverted dates are not open-ended applicability), exclude future/expired/
orphan/rejected rules from eligibility, preserve declared assertions but do not expose
definitive residential eligibility without verified applicable linked regulation(s),
and report area/regulation conflicts. Acquire verified official spatial constraints:
VÚV TGM ISVS declared flood zones and active flood zones, VÚV water-protection layers,
RÚIAN BPEJ polygons with validated per-feature validity as of the requested date and the
packaged official vyhláška č. 48/2011 Sb. (as amended) protection-class table only
where applicable on that date (historical class unavailable before table effectiveness;
dated geometry may remain a separately labelled observation), AOPK ČR protected-area/
Natura 2000/ÚSES layers, and registered forest land category 10 reused from phase 8A;
explicitly report non-public/restricted forest protection-zone and unified national
infrastructure layers as unavailable unless a documented local adapter supplies verified
data. Separate legally binding restrictions, designation status and construction effect
from advisory, analytical and potentially limiting overlays; distinguish unavailable/
rejected/all-unknown constraint coverage (null, never zero, not counted available) from
verified absence (explicit zero with complete verified semantics/date and absence
semantics) and from partial/unverified lower bounds; local coverage defaults to
`local_adapter_unverified_coverage` and complete absence requires documented verified
scope semantics. Use one fail-closed policy across rows, combined/category summaries,
geospatial exports and evidence, with unique descriptor identity (source/layer/legal/
subgroup), pagination count/ID reconciliation and incomplete-source handling. Inspect
CRS/coordinate/geometry validation with documented repairs/exclusions and duplicate/
missing-ID quarantine, partial-source propagation, effective/draft/superseded and
missing-regulation handling, intersections with independently validated 8A parcels,
building points and mapped footprints (missing footprints leave occupied area null, not
zero), gross plan areas, occupied footprints, individual descriptor intersections,
dissolved combined constraint coverage without double-counting overlapping layers,
source dates and temporal compatibility (undated present-day snapshots are not
historical coverage), provenance, uncertainty, exact direct/derived evidence source IDs,
evidence/status consistency and analytical/execution identity separation with checkpoint
reuse and offline reproducibility. Hard identity/union/arithmetic/absence/evidence
failures must yield `validation_failed`, gate all consumer findings/values, return
nonzero and never be reused. Do not equate designated development land, unbuilt land,
forest or agricultural parcels, or constraint intersections with legally available land,
feasible construction capacity, a standalone legal prohibition or permit eligibility.
Write a separate interpretation answering the question. Do not implement residential
capacity estimates, housing-demand comparisons, ownership/title analysis, readiness or
feasibility determinations, strategic recommendations, cross-domain composition or web
publication from a spatial-planning run. Report the workflows and checks actually
executed and keep municipality-specific findings and narratives in the municipality
workspace.

For PDF-backed planning assertions, follow the shared [regulation citation review procedure](.agents/shared/regulation-citation-review.md). Continue the autonomous workflow and report affected capacity and open questions.

When a user asks about schools, kindergartens, doctors, pharmacies or how far residents
of municipality parts are from them, read municipal-analysis and run
`municipal-framework services` from a separate municipality workspace with a validated
spatial run (see docs/autonomous-services.md). Locate services only by official RÚIAN
address codes, keep registered places distinct from physicians, opening hours or free
capacity, report straight-line distances from dwelling-weighted part centroids (never
travel times or population weighting), never split school capacity between parts,
never export health-provider names and keep missing capacity unavailable rather than
zero. Compose it with `--domains services`. Report the workflows and checks actually
executed.

When a user asks where residents commute to work or school, who commutes into the
municipality or whether it is a commuter suburb or a local employment centre, read
municipal-analysis and run `municipal-framework commuting` from a separate municipality
workspace (see docs/autonomous-commuting.md). It uses the ČSÚ Census 2021 open dataset of
commuting between municipalities, reconciled with the census totals by place of work and
school. Keep the census day (26 March 2021) explicit and never extrapolate it, keep the
categories at home, elsewhere in the municipality, another municipality, abroad, without
a fixed workplace and unknown distinct, treat daily commuting as undefined (not zero)
where the census does not report it, state that inbound commuters living abroad are not
covered, and never present flows as causes of migration. Public-transport connections
are not part of this domain. Compose it with `--domains commuting`. Report the workflows
and checks actually executed.

When a user asks how well a municipality or its parts are connected by bus or train, how
many connections run to the district town or regional capital, or when the first and
last connections leave, read municipal-analysis and run `municipal-framework transport`
from a separate municipality workspace (see docs/autonomous-transport.md). It uses the
CIS JŘ national bus (JDF and NeTEx) and rail (NeTEx with updates) timetables, the Správa
železnic SR70 station list, RÚIAN cadastral areas and RÚIAN address points. Match bus stops only by JDF
municipality name and district code against the official register and railway stations
only by the RÚIAN cadastral area their SR70 coordinates lie in; report unmapped stops and never guess. Counts that an unassigned station would change are
incomplete, never an observed zero. State the representative working day and Sunday, report lines whose
timetable is not valid on the day as lower bounds, keep verified zero connections
distinct from unavailable data, and state on every surface that scheduled supply on one
day is not service quality, punctuality, ridership or fares. Compose it with
`--domains transport`. Report the workflows and checks actually executed.

When a user asks whether a municipality grows or shrinks faster than similar
municipalities nearby, read municipal-analysis and run `municipal-framework
population-peers` from a separate municipality workspace (see
docs/autonomous-population-peers.md). It uses ČSÚ MOS annual demography of all
municipalities and RÚIAN definition points. Peers come from the documented adaptive band
around first-year population, within a radius that grows until enough peers are found,
and stay fixed for the whole window; municipalities with a territorial change in the
window are excluded and a focus territorial change is disclosed. Compare rates per 1 000
mid-year residents and a population index, not absolute counts; publish a median and
quartiles only above the distribution threshold, otherwise named peer values; keep
missing values unavailable, never zero; and describe peers as context, not causal
controls or targets. Compose it with `--domains population-peers`. Report the workflows
and checks actually executed.

When a user asks how much municipal waste a municipality produces or separates, what it
pays for waste, or how it compares with similar municipalities, read municipal-analysis and
run `municipal-framework waste` from a separate municipality workspace (see
docs/autonomous-waste.md). It uses the VISOH2 municipal reports republished by Odpady v
datech, MONITOR budget paragraphs 372x, ČSÚ MOS and RÚIAN. Keep reported and adjusted
quantities apart and disclose each correction, use one population for kilograms and crowns,
and keep missing reports and costs that the budget does not show unavailable, never zero.
State when the municipality funds its own service organisation that may also pay for waste,
when revenue exceeds costs and when no fee is recorded. Never present a change in reports as
a change in household behaviour, and do not derive costs per tonne, the efficiency of
collection or the supplier from the budget. Compose it with `--domains waste`. Report the
workflows and checks actually executed.

When a user asks about residential development capacity or a comparison with
conditional housing demand, read municipal-analysis and carry the analysis through to a
local, source-linked result in the current turn. Run
`municipal-framework spatial-capacity` from a separate municipality workspace,
reusing validated spatial (phase 8A, contract `1.2.0`), spatial-planning (phase 8B,
output/analytical contract `1.1.0`) and optional compatible housing-demand runs via
explicit paths or shared dependency discovery; capacity output/analytical contract is
`1.1.0` with 19 analytical files including `opportunity_coverage.csv`. Only effective,
analysis-included plan areas may contribute capacity. Preserve upstream resolved and
original declared eligibility statuses/values; never promote upstream conflicts,
rejections or limited-only evidence. Require verified development or redevelopment
designation, including for mixed-use; unknown-stage mixed-use is not modelled as
development. Distinguish existing stabilized residential areas, designated
development, redevelopment/transformation areas, mixed-use areas with verified stage,
territorial reserves, conditional/unknown residential eligibility and non-residential/
excluded areas; never treat every residential functional polygon or parcel without
mapped buildings as available development land. Preserve original plan area identifiers
and distinguish general functional regulations from area-specific rules; exact
plan/area linkage only; quarantine unresolved PDF/GIS identifier discrepancies and
explicitly condition capacity based solely on general permission when area-specific
rules are unresolved, limited, unmodelled or not supplied (missing coverage is not
verified absence; verified condition text is not satisfaction, legal compliance or
numeric capacity). Calculate gross designated area, existing mapped building occupation,
relevant parcel structure, dissolved applicable constraint coverage, conditional net
residential area, gross theoretical capacity, conditional gross new-build capacity,
separate replacement/redevelopment potential, positive and additional dwellings,
unreplaced stock loss, signed net stock change and resident capacity where supported.
Distinguish physical occupation, registered land use, legal constraints and analytical
assumptions; apply explicit versioned low/central/high scenarios for uncertain density,
residential share, infrastructure/public-space deductions, constraint-overlay deduction,
realization rate, delivery period and residents per dwelling; never invent statutory
density, height, floor-area or plot-size limits; default densities 12/20/30 are
illustrative assumptions and phase 8A observed density is contextual only with
non-equivalent gross-grid/footprint denominators and exposed calibration limits.
Assign each registered building ID globally once to unique eligible geometry using
deterministic strict-interior then lexicographic boundary tie-break and reconcile
assigned IDs and dwellings independently. Available-only point coverage, missing
attributes/geometry and duplicate IDs are partial observables: publish observed lower
bounds and justified bounds for replacement/additional/net metrics, preserve
area/gross metrics, and never make exact replacement or net claims from partial stock.
Use one explicit full-replacement redevelopment stock-flow scenario (not demolition
prediction) with identities gross new-build minus removed/affected stock = signed net
stock change = positive additions minus unreplaced loss; preserve nonnegative positive
additions and signed portfolio net stock change distinctly, and keep unknown
retention/removal conditional/bounded. Distinguish missing effective-plan geometry from
fully overlap-allocated geometry; disclose modelled and non-modelled opportunity
coverage by area type, functional code, eligibility reason, geometry status, counts,
gross area and unique allocated area with partial municipal status. Derive applicable
constraint coverage from legally binding and potentially limiting descriptors with
valid numeric/absence status, completeness and temporal limitations; advisory-only
coverage cannot establish zero deduction; missing necessary data is unavailable and
partial observed applicable layers may support explicitly named partial-input
conditional scenarios. Use globally unique building/dwelling accounting, dissolved
overlays and unique area allocation without double counting; separate additional and
replacement capacity. Missing/ambiguous/rejected required inputs must remain bounded,
conditional or unavailable/null, never fabricated precise estimates or zero. Record
verified regulatory and constraint conditions separately from assumptions, including
area-specific verified condition ID/document/page/scope in versioned source-pinned local
adapters without generic PDF parsing or fuzzy matching; do not infer ownership
availability, infrastructure capacity, economic viability, developer interest or
construction readiness from geometry or assign arbitrary readiness scores. Compare with
compatible validated housing-demand scenarios in dwelling units only using exact
planning reference cutoff max(as-of, effective plan date), validated remaining annual
demand slice after cutoff with linear partial-year proration, status allowlist and
semantic checks (nonnegative gross/loss; signed occupied change legitimate), explicit
linear realization schedule prorated to remaining overlap (never equating 1- and
15-year horizons), gross new-build capacity vs gross new construction requirement only
under explicit compatible redevelopment/removal accounting, contextual signed net
stock change vs signed occupied requirement with explicit occupancy/reserve/reuse
caveats, separate replacement vs modeled exogenous losses without double counting, and
historical gross completions vs gross annual equivalent under the same schedule.
Withhold ratios for zero/negative denominators while preserving signed differences;
report unavailable/incompatible comparisons explicitly and never treat excess capacity
as satisfied demand or deliverable supply. Inspect dependency
fingerprints/contracts/inventories, scenario bounds, stock-flow/summary reconciliation,
evidence source references, explicit consumption statuses, analytical/execution
identity separation, checkpoint tamper detection, terminal validation failure gating
(blocking consumption, nonzero CLI, no reuse) and offline/wheel reproducibility.
Composition integration is provided by the existing `compose` workflow; do not
implement new analytical or capacity models, web publication, strategic recommendations
or investment feasibility modelling from a capacity run. Report the workflows and checks actually executed
and keep municipality-specific findings and narratives in the municipality workspace.

When a user asks for a composed cross-domain municipal analysis, or a question spans
population, municipal finance, RUD, historical housing, conditional fiscal or housing
scenarios, existing spatial structure, land-use plans or residential development
capacity, read municipal-analysis and carry the analysis through to a local,
source-linked result in the current turn. Run `municipal-framework compose` (alias
`cross-domain`) from a separate municipality workspace, selecting any meaningful subset
of demography, finance, rud, housing, fiscal, housing-demand, spatial,
spatial-planning, spatial-capacity, services, commuting, transport, population-peers and
waste domains or `all`; the required analytical
dependency closure is added automatically (services requires spatial; spatial-capacity requires spatial and
spatial-planning; housing-demand is an optional dependency included when a
capacity-demand comparison is requested or housing-demand is explicitly composed) and
missing compatible domain runs are acquired through the standard domain workflows with
shared verified source caches. Preserve standalone spatial-capacity composition without
housing-demand. Do not ask the user to prepare files or run domain commands. Pass
relevant spatial options and local adapters through the CLI (`--snapshot`,
`--planning-as-of`, `--plan-data`, `--regulations`, `--constraint-data`,
`--capacity-assumptions`, spatial grid options, `--spatial-run`,
`--spatial-planning-run`, `--spatial-capacity-run` and cache overrides). Explicit
planning adapter inputs must be readable files; for each explicitly specified adapter
role require exact normalized content identity and multiplicity across compatibility,
scope, consistency and acquisition (unspecified roles may reuse/discover documented
adapters and actual adapters are disclosed), and keep invocation paths out of analytical
identity. Validate exact municipality identity, contract versions, dependency
graph/cycle safety, checkpoint inventories, selected analytical fingerprints, exact
upstream analytical inventories excluding execution metadata, planning/capacity
authoritative consumption contracts and empty hard-failure inventories, recorded
capacity dependency analytical inventories against selected analytical files,
compatibility of snapshots/source dates/effective plan dates/adapters/capacity scenario
assumptions and housing-demand scenario identities and effective horizon, and explicit
overrides; allow any verified independent subset
without a monolithic pipeline. Reuse existing domain runners and dependency resolution;
do not duplicate spatial or numerical calculation logic and keep base installation
functional without optional spatial extras. Exclude internal nested
workflow runs such as a housing run's private observation-only demography child from
independent dependency discovery and diagnostics. Distinguish hard cross-domain
contradictions (population at the same reference date, scenario identities/horizons,
scenario population inputs, required dependency identities, spatial
snapshots/effective plan dates/adapter identities, source integrity or duplicate
evidence IDs) from legitimate methodological differences (including an optional
capacity-demand comparison dependency identity/horizon mismatch that withholds only the
comparison while keeping static capacity usable) and from
(Census 26 March versus annual 31 December, dated population exposure versus mid-year
rate denominators, territorial census and housing-method breaks, nominal versus
constant-real price bases, historical legislative regimes, mixed spatial source
vintages, verified constraints versus analytical deductions). Use partial_failure explicitly when a requested domain is
unavailable while preserving successful independent domains; never silently reduce the
requested scope or substitute zero. Inspect the consolidated analytical manifest,
Czech cross-domain report, consistency table, scenario linkage, domain summary and
consolidated evidence/sources: keep household, occupied-dwelling, total-dwelling and
resident units distinct; preserve namespaced unique evidence IDs, original finding
references and statuses, complete source dependency chains, deduplicated physical source
objects and rejected/unavailable findings as unusable; preserve geospatial artifact
references, checksums, CRS, contract versions, source dates and usability metadata
without simplifying geometry; keep cross-domain scenario linkage conditional and
non-causal without equating additional RUD revenue with net municipal fiscal benefit or
conditional housing requirements with market demand, financially feasible construction
or legally available capacity. Preserve all spatial distinctions: registered land
categories versus actual land use, mapped occupation versus available land, effective
plans versus draft/superseded plans, verified constraints versus analytical assumptions,
stabilized areas versus development opportunities, gross construction versus additional
dwellings/replacement/signed net stock change, exact values versus conditional bounds,
theoretical capacity versus conditional delivery, and housing requirements versus
market demand. Gate every consumer-facing spatial/planning/capacity metric including
nested highlight rows, land-category indicators, scenario linkage, evidence and report
through one status/evidence-aware gate: bounds require accepted upstream status before
becoming bounded, rejected/unavailable/unknown statuses and rejected individual findings
clear values (preserving observed zero), missing central capacity scenario never falls
back to the first scenario, and terminal failure clears all analytical consumer values
(leaving raw rows/scope counts/diagnostic counts/artifact hashes only as clearly
labelled non-consumable provenance; distinguish upstream geospatial artifact validity
from composition-level provenance-only usability). Consume a capacity-demand comparison
only when the selected validated housing-demand run matches the recorded dependency
identity/inventory/scope and the exact row matches scenario ID, profile, stock, opening
year, effective composition horizon, comparison status, units and validated
annual-slice/overlap semantics; withhold longer-horizon comparisons as unavailable for
a shorter effective horizon without transplanting or rescaling (keeping static capacity
and other domains usable), and apply the same decision to comparison evidence
(identified by dataset/row_key/field rather than a numeric year), highlights/counts,
consistency, linkage and report. Never substitute zero for unavailable values or
promote bounded values to exact values; do not extrapolate fiscal revenue directly from
theoretical resident capacity or treat potential residents as a demographic forecast.
Distinguish requested
scope from actual spatial coverage, including unavailable effective plan geometry,
non-modelled opportunities and partial area-specific regulations. Track and report requested versus actual analytical scope separately from dependency
minimum scope: historical observation bounds, finance peer settings/band, RUD statutory
as-of (reject later as-of runs), housing-demand assumptions/population targets, spatial
snapshot/source dates, planning as-of/effective plan dates, local adapter identities,
capacity scenario version/assumptions and the single effective scenario horizon versus
labelled upstream projection end year. Distinguish
complete requested historical finance from a limited finance baseline sufficient for
fiscal scenarios without weakening finance audits; mark omitted requested years, omitted
peer coverage and years before a domain's earliest supported regime explicitly, never
invent earlier statutory data or call a shorter fallback full scope. Use one domain-aware
fail-closed consumption policy across evidence, highlights, scenario linkage, integrated
indicators, manifest and report: rejected/unavailable/unknown statuses clear/gate values,
bounded stays bounded, and terminal contradictions make all consumer findings rejected
and unusable. Include normalized failure outcomes (not paths or raw error text) in
analytical identity so partial-failure reuse cannot serve stale diagnostics; keep raw
diagnostics in execution metadata. Support history-only demography for historical
subsets while requiring `--to YEAR` or an existing validated projection run for fiscal
and housing-demand composition; do not silently reject history-only or consume it as a
projection. Separate analytical
identity (municipality, requested semantic scope and coverage outcomes, normalized
failure outcomes, selected upstream analytical fingerprints and analytical file
inventories, contract, code and runtime) from execution-only metadata and verify
checkpoint reuse/tamper detection and offline reproducibility. Do not
implement new analytical domains, land-availability determinations, strategic
recommendations, investment feasibility or web publication inside a composition run; keep
composition outputs conditional, non-causal and traceable to validated domain runs. A web
presentation is a separate local website produced by the existing
`publish-composition RUN --out SITE` publication workflow consuming the verified
composition run; no external deployment, publication approval or strategic
recommendation is performed by that workflow.
Write a separate interpretation answering the question. Report the workflows and checks
actually executed. Keep municipality-specific findings and narratives in the
municipality workspace.
