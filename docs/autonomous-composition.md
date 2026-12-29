# From a question to a composable cross-domain municipal analysis

Composition contract: `2.1.0` (fail-closed spatial/planning/capacity consumer gating,
effective-horizon capacity-demand comparison contract, exact planning adapter inventory
identity and validated spatial dependency consumption contracts).

Read `AGENTS.md`, the canonical `municipal-analysis` skill and the relevant domain
procedures first. Translate a request such as "Analyze Mohelnice", "Analyze the
demographic and financial development of Telč", "Assess future housing requirements in
Zábřeh" or "Compare demographic scenarios with their fiscal and housing implications"
into:

- the official municipality name/code and district context;
- the meaningful domain subset:
  - population trends/projections → `demography`;
  - historical budgets, indicators and peer context → `finance`;
  - tax-sharing statutory share/legal context → `rud`;
  - historical housing construction/stock → `housing`;
  - conditional fiscal effects of demographic scenarios → `fiscal` (auto-adds
    `demography`, `finance`, `rud`);
  - conditional housing requirements/dwelling scenarios → `housing-demand` (auto-adds
    `demography`, `housing`);
  - existing municipal territory, parcels, registered land categories and building
    stock → `spatial` (phase 8A);
  - effective land-use plans, local plan/regulation adapters and verified constraints →
    `spatial-planning` (phase 8B; auto-adds `spatial`);
  - conditional residential development capacity and optional housing-demand
    comparison → `spatial-capacity` (phase 8C; auto-adds `spatial`,
    `spatial-planning`; `housing-demand` is an optional dependency included when a
    capacity-demand comparison or housing-demand is requested, and standalone capacity
    composition without housing-demand remains valid);
  - registered schools, doctors and pharmacies, school capacities and distances from
    municipality parts → `services` (auto-adds `spatial`);
  - Census 2021 commuting to work and school between municipalities → `commuting`
    (independent, no dependencies);
  - scheduled public-transport connections on representative days → `transport`
    (independent; uses a validated commuting run for default destinations when present);
  - population development compared with similar-sized municipalities nearby →
    `population-peers` (independent; its window follows the selected demographic
    history, otherwise `--from`/`--through`, and it shares the demography cache);
  - municipal waste, sorting and net costs → `waste` (independent; the same window limited
    to the years covered by the waste data, currently 2021–2024; it shares the demography
    and finance caches and selects its own peers from a wider radius);
- requested observation window and final horizon `--to YEAR`, plus relevant spatial
  options and local adapters when spatial domains are involved.

Use a separate municipality workspace, including when starting in the framework
checkout. Do not ask the user to prepare files or run domain commands manually.

## Run

```sh
municipal-framework compose Mohelnice --district Šumperk \
  --domains all --from 2010 --through 2025 --to 2040 \
  --runs-root runs --out runs/composition
```

Useful variants:

```sh
municipal-framework compose Telč --domains demography,finance --to 2040
municipal-framework compose Zábřeh --district Šumperk --domains housing-demand --to 2040
municipal-framework compose Mohelnice --domains fiscal --to 2040 --offline
```

`--domains`/`--domain` select any meaningful subset (including independent `spatial`,
`spatial-planning`, `spatial-capacity`, `services`, `commuting`, `transport`,
`population-peers`, `waste` or meaningful combinations); closure adds
required analytical dependencies automatically. In a clean workspace run online (or with
available verified caches) so `compose` can execute missing dependencies through the
standard domain workflows. Known caches can be supplied with `--cache`,
`--demography-cache`, `--finance-cache`, `--housing-cache`, `--spatial-cache`,
`--services-cache`, `--commuting-cache`, `--transport-cache`, `--waste-cache`;
`--peers auto|none|CODE,CODE` and `--peer-min`/`--peer-max` control peers for an
automatically acquired finance run; `--offline` reuses only existing validated runs and
verified cached sources and does not acquire missing domains.
`--no-execute-missing` disables automatic execution. Explicit validated overrides can be
passed with `--demography-run`, `--finance-run`, `--rud-run`, `--housing-run`,
`--fiscal-run`, `--housing-demand-run`, `--spatial-run`, `--spatial-planning-run`,
`--spatial-capacity-run`, `--services-run`, `--commuting-run`, `--transport-run`,
`--population-peers-run` and `--waste-run`. A population-peers run whose window differs from
the demographic history window, or a waste run that does not cover exactly the available
years of that window, is not reused. A single available waste year is extended by its
neighbour, because the comparison needs two years. The scope coverage lists requested years
without waste data, unavailable waste sources and non-default peer settings; a run without
such gaps is preferred. Do not override with failed, tampered, wrong-municipality or
incompatible runs; they are rejected with a reason.

Spatial options and local adapters are propagated through `compose` and into
automatically executed standard runners: `--snapshot YYYY-MM-DD` (spatial snapshot),
`--planning-as-of YYYY-MM-DD` (effective plan/BPEJ as-of; defaults to `--as-of`),
`--plan-data`, `--regulations`, repeatable `--constraint-data`, spatial grid options
(`--grid-size-m`, `--grid-min-buildings`, `--grid-min-dwelling-coverage`,
`--grid-family-threshold`, `--core-density-threshold`,
`--dominant-settlement-share`), `--capacity-assumptions` (versioned capacity scenario
JSON) and `--capacity-demand-comparison` (requests housing-demand comparison and adds
its dependency closure). Explicitly supplied local adapter paths must be readable files;
missing or unreadable files fail clearly before reuse or acquisition. For every
explicitly specified adapter role (`plan_data`, `regulations`, repeatable
`constraint_data`) compatibility, requested/actual scope, consistency and acquisition
require the exact normalized content-identity inventory including multiplicity: a
requested `constraint_data` list must neither omit nor add layers relative to the
retained run. Unspecified roles may reuse/discover documented adapters and the actual
adapters are disclosed in scope coverage. Only normalized role/SHA-256/suffix identities
(no invocation paths) enter analytical identity. Requested options and local adapter
SHA-256 identities are recorded in the analytical identity; a selected run whose
snapshot, planning as-of, adapter inventories, capacity scenario
version/assumptions, spatial/spatial-planning fingerprints or linked housing-demand
identity/horizon differs is rejected, or its optional comparison is withheld. Planning
and capacity dependency validation enforces the supported contracts' authoritative
consumption statuses and rejects non-empty hard-failure inventories or conflicting
success metadata; where capacity metadata records upstream analytical file inventories,
those inventories must equal the selected validated upstream analytical files (execution
metadata excluded) in addition to the fingerprint. Base installation remains functional
without optional spatial extras; composing existing validated spatial runs reads only
normalized JSON/CSV metadata and does not require geometry libraries.

Record requested vs actual scope explicitly: `--from`/`--through` historical bounds,
finance `--peers`/band, RUD `--as-of` (must match the selected run exactly; a later
as-of run is rejected), housing-demand assumptions/population targets and `--to`
effective horizon are normalized into compatibility, identity, manifest, validation and
report. Shorter validated fallbacks are allowed only as explicit limited coverage with
omitted/unsupported requested years or omitted peer coverage; never present them as
full requested history. Distinguish a complete requested historical finance analysis
from a limited dependency-only finance baseline sufficient for fiscal scenarios. Use
`--to YEAR` (or an existing validated projection run) for `fiscal`/`housing-demand`/
`all`; in a clean workspace with no projection these require `--to YEAR` before
acquisition. History-only demography (`horizon: null`) is supported for historical
subsets (demography, finance/RUD, historical housing) but cannot satisfy fiscal or
housing-demand projection dependencies. RUD years before its earliest configured legal
regime are an explicit domain limit, not data to invent.

Internal nested runs such as `runs/housing/demography` are part of the housing workflow
and are not independently consumable dependencies. Shared discovery excludes them from
automatic selection and diagnostics.

## Inspect and validate

Read `checkpoint.json`, the result directory, `manifest.json`, `validation.json`,
`evidence.json`, `sources.json`, `parameters.json`, `run_identity.json`,
`execution.json`, `domain_summary.csv`, `cross_domain_consistency.csv`,
`scenario_linkage.csv`, `integrated_indicators.csv` and Czech `report.md`.

Check:

- requested vs actual scope: `manifest.request.scope_coverage`,
  `domains.*.requested_scope`/`actual_scope`/`coverage`/`dependency_minimum_scope`,
  omitted/unsupported requested years, peer scope satisfaction, as-of matching,
  population-target matching, finance `financial_scope_kind` and effective horizon vs
  labelled `upstream_source_scope`;
- `validation.json.status` and checkpoint state:
  - `complete` / `complete_with_limitations` — selected requested scope is covered;
  - `partial_failure` — some requested/required domains failed or were unavailable;
    successful independent domains are preserved, failed domains remain explicit
    unavailable areas and must not be described as covered or replaced by zero;
  - `validation_failed` — hard contradiction/integrity failure; command raises and all
    findings are rejected with values cleared;
- requested vs selected domains/roles, dependency graph, contract versions, selected
  analytical fingerprints, analytical inventories and `execution.json` separation;
- every selected domain's own checkpoint state/validation status and limitations;
- effective-horizon clipping: longer upstream demography/fiscal/housing-demand runs
  are labelled with their upstream source horizon and clipped to the single requested
  effective horizon using accepted rows; out-of-scope upstream scenario evidence is
  labelled unavailable and never used;
- cross-domain consistency results and the distinction between:
  - contradictions (`status=mismatch`, `is_contradiction=true`) such as population
    differing at the same reference date, incompatible horizons/scenario identities;
  - legitimate methodological differences such as Census 26 March versus annual
    31 December, territorial/census/housing-method breaks, dated finance exposure vs
    mid-year rate denominators, nominal vs constant-real price bases;
  - limited/unavailable checks caused by missing/rejected observations;
- scenario identities and population inputs across demography, fiscal and housing-demand
  at matching dates;
- spatial dependency identity: spatial-planning upstream spatial fingerprint,
  spatial-capacity spatial/spatial-planning fingerprints, recorded analytical file
  inventories (excluding execution metadata) and planning effective date; optional
  linked housing-demand identity/opening/horizon/effective-horizon contract, requested
  snapshot and actual source dates, exact planning adapter inventories and capacity
  scenario version;
- requested vs actual spatial coverage: unavailable effective plan geometry,
  non-modelled opportunity counts/gross area/unknown geometry, partial area-specific
  regulation coverage, partial constraint inventories and mixed source vintages are
  explicit limitations/unavailable areas, never zero or verified absence;
- geospatial artifacts in `manifest.json`, `validation.json` and `sources.json`:
  layer/dataset file references, SHA-256 checksums, EPSG:5514 analytical and
  EPSG:4326/CRS84 web CRS, contract versions, source dates and usability metadata are
  preserved without simplifying or recalculating authoritative geometry;
- spatial consumer fail-closed gating: every spatial, planning and capacity consumer
  metric (top-level and nested highlight rows, land-category indicators, scenario
  linkage, evidence and report values) passes one status/evidence-aware gate. Bounds
  require an accepted upstream status before bounded status is applied; rejected,
  unavailable or unknown statuses and rejected individual metric findings clear values
  and remain unusable; observed zero is preserved for accepted metrics. A missing
  central capacity scenario is never replaced by an arbitrary first scenario. Terminal
  validation failure clears all analytical consumer values; raw rows/scope inventory
  numbers/diagnostic counts/artifact hashes may remain only as clearly labelled
  non-consumable provenance. Geospatial artifact metadata distinguishes upstream
  validity status from composition-level provenance-only usability while preserving
  layer-level limitations;
- spatial indicators and scenario linkage: capacity gross new-build, exact additional /
  replacement / signed net stock change, unreplaced loss, conditional bounds, exact
  unavailable values, opportunity coverage and non-modelled counts reconcile to the
  authoritative `spatial-capacity` summary; bounded values remain bounded and
  unavailable values remain blank/not usable; scenario linkage and indicators carry
  metric-specific evidence IDs (including land categories and capacity-demand
  comparison rows);
- capacity-demand comparison contract: static planning capacity remains usable
  independently of housing-demand. A comparison row is consumed only when the selected
  validated housing-demand dependency exists and matches the capacity run's recorded
  dependency identity/inventory/scope, and the exact row matches selected scenario ID,
  profile, stock scenario, opening year, the composition's **effective** horizon,
  comparison status, units and validated annual-slice/overlap semantics. Upstream
  longer-horizon demand comparisons are withheld as unavailable for a shorter effective
  horizon (never transplanted or linearly rescaled) while static capacity and other
  domains remain usable. The same decision applies to comparison evidence (identified
  by `dataset`/`row_key`/`field`, not a numeric `year`), manifest highlights/counts,
  consistency checks, scenario linkage and report; upstream horizon remains labelled
  provenance/diagnostic only. Placeholder or incompatible CSV rows are never advertised
  as present/compatible comparisons;
- spatial consistency checks and boundaries: registered land categories are not
  physical land use or available land, mapped building occupation is not available
  development land, only effective plans contribute capacity, verified constraints are
  not standalone prohibitions or analytical overlay deductions, stabilized areas are
  not development opportunities, gross construction/additional/replacement/signed net
  and exact/bounds/theoretical/conditional delivery remain distinct, housing
  requirements are not market demand, and potential residents are not a demographic
  forecast or direct fiscal revenue basis;
- statistical units: residents, households, occupied dwellings and total dwellings
  remain distinct; households are not equated with dwellings;
- legislative assumption: fiscal regime must exist in selected RUD periods; future law
  is explicitly hypothetical;
- evidence IDs are namespaced and unique; rejected/unavailable findings have
  `usable=false` and never become usable through composition; source references resolve;
  physical source objects are not duplicated and lineage chains are complete;
- `report.md` and manifest cover demographic trends/scenarios, financial position/peer
  benchmarks, RUD/fiscal conditional effects, historical housing/stock, conditional
  housing requirements, scenario linkage, consistency, limitations and unavailable
  areas.

## Interpret

Write the interpretation separately from deterministic outputs. Cite namespaced
evidence IDs and original domain findings. Keep observed, reconstructed, conditional,
limited, unavailable and rejected items distinct.

Never state that:

- additional RUD revenue or fiscal differences equal net municipal fiscal benefit,
  a budget forecast, legal entitlement or guaranteed future law;
- conditional housing requirements equal market demand, financially feasible
  construction, legal development capacity or automatically available unoccupied
  dwellings;
- registered land categories equal physical land use or available development land;
- mapped building occupation means land is free, stabilized areas are development
  opportunities, or effective plan designation means a permit or construction readiness;
- verified constraints are standalone legal prohibitions or equal an analytical overlay
  deduction assumption;
- conditional gross new-build capacity equals exact additional dwellings, replacement
  or signed net stock change; bounded values are exact, unavailable values are zero, or
  theoretical/conditional capacity is guaranteed delivery;
- potential resident capacity is a demographic forecast or direct fiscal revenue basis;
- descriptive peers are causal controls;
- cross-domain scenario linkage proves causality or a strategic conclusion;
- rejected/unavailable findings are usable.

Do not implement new analytical models, land-availability determinations, strategic
recommendations, investment feasibility or web publication from a composition run;
external publication requires explicit human authorization and remains a separate
record. Report the workflows and checks actually executed.

## Conditional age composition on the demography page

`compose` reads `projection_groups.csv` from the selected validated demography run and
adds namespaced analytical findings `demography:AGE-*` through the shared
`age_composition.py` boundary. The boundary validates `YYYY-12-31` reference dates,
`sex=all` versus `male+female`, totals against `projection.csv` at the same date, the
main partition `0–14 + 15–64 + 65+ = total` and aligned policy groups against complete
five-year bands; children 0–14 are derived only from the three non-overlapping policy
bands (or five-year fallback) and cross-checked against the five-year 0–14 bands. Input
statuses use the composition consumption policy, so unknown/restricted inputs never
become usable through aggregation or change findings; unusable results remain null with
their reason, input statuses and complete input-finding lineage. Findings carry actual
verified demography source-record IDs, row keys and namespaced lineage, and public
evidence/registers are checked for that provenance. Unavailable values stay null and
observed zeros stay zero; incomplete inputs are labelled by actual coverage. Overlapping
groups are never summed.

`publish-composition` adds “Jak se může změnit věkové složení obyvatel?” to
`obyvatelstvo.html` when the findings are available. The static default chart and exact
table show children 0–14, residents 15–64 and seniors 65+ in the reference scenario.
Progressive controls expose exactly the actually available groups, scenarios and
in-horizon years, display an overlap warning without implying an additive total and let
the reader download the selected CSV; without JavaScript the static default chart, exact
default table, all-values table and full `data/vekove-slozeni.csv` remain available.
Every prose number is linked to findings, the overview page has a short evidence-linked
summary and a direct link to `obyvatelstvo.html#vekove-slozeni`, and the page states
that these are conditional resident age groups, not pupils or actual service demand.
The distribution inventory records the age-composition extract, chart component and
software source; values beyond the effective horizon are excluded everywhere.

## Fiscal sensitivity assumptions on the fiscal page

`fiscal_sensitivity.py` is the shared boundary for admitted fiscal
`conditional_sensitivity` findings and verified annual `sensitivity.csv` rows. Composition
enriches sensitivity findings with CZK unit, real-price base year/basis, comparison basis
and sensitivity group. Sensitivity effects are differences against the core fiscal
scenario of the same demographic scenario; they remain distinct from the demographic
effect against the constant-population baseline and are never summed with it or with
each other across bases. Tax-base growth, legislative regime, school-criterion and
employment variants are grouped with an explicit comparison basis.

When the effective composition horizon is shorter than the upstream fiscal horizon,
cumulative sensitivity values are not transplanted. Composition derives annual findings
from verified annual sensitivity rows clipped to the horizon and horizon findings from
their verified sum, with complete namespaced `derived_from` lineage, aggregation years,
bounds and unit/price-basis metadata. Unavailable years/inputs stay unavailable or
bounded, never zero; an aggregation integrity check runs in composition and publication.
Expected incomplete coverage (for example a missing annual year) remains a labelled
`partial_unavailable`/`unavailable` result with requested, available and missing years,
actual annual lineage and a reason, while a reference to an absent annual finding or an
incomplete complete-result lineage remains an integrity failure. Interval bars in the
static and interactive charts are drawn between the actual lower and upper bounds around
a visible zero axis, with distinct exact/range presentation. Full and selected CSV
exports share one canonical row representation preserving status, consumption status,
bounds, unit, price basis, period, comparison basis and finding ID.
`publish-composition` adds “Jak výsledek závisí na předpokladech?” on
`fiskalni-scenare.html`: the reference demographic scenario is the default, all actually
available scenarios and variants are directly selectable with counts visible before the
selection panel opens, the chart shows changed assumption and signed impact with the
comparison basis, exact tables and a full no-JS table plus CSV are provided, and every
prose number is linked to evidence. The section states that this is a conditional RUD
model and excludes municipal expenditures, other revenues and legislation outside the
defined variants. The index overview links to the section.

## Publication of a validated composition

A separate local website is produced by
`municipal-framework publish-composition RUN --out SITE` from a verified composition
run (contract `2.1.0`), optionally with `--interpretation FILE --ai-tool NAME`. The
publisher never downloads or reruns analytics: it verifies the composition checkpoint,
analytical hashes/fingerprints, selected domain identities, geospatial contracts and
located upstream validated runs; publishes only usable gated values and effective-horizon
capacity comparisons (withholding longer-horizon comparisons on shorter horizons while
keeping static capacity usable); clips every annual scenario chart, dataset, table,
and export to the effective horizon; renders only selected Czech domain pages
with offline charts, exact non-script tables, scenario catalogues and glossary from
pinned inputs, legible responsive layout and verified maps; makes the
map the main page content with map-first desktop/mobile layout, compact layer/detail
panels, offline verified-name search with typed results (no address/parcel index unless
verified), filtered plan/housing layers (verified eligible vs conditional, existing/
development/redevelopment), capacity-model inclusion explanation, all-visible-features
click list, “vizuální překryv” wording, status/source/date detail order with codes in
collapsible details, focus return, unified 15–20 % zoom step for buttons/keys/double-click
with reciprocal zoom-out, movement-derived wheel/trackpad zoom active while the pointer is
over the map stage (no toggle button; page scrolls normally outside the map), macOS
trackpad ctrl+wheel/Safari gesture pinch support, cursor/pinch-midpoint anchoring and
rAF batching, and splits verified constraint layers into
independent flood-active, Q100, collapsible Q5/Q20, soil-protection class I–V and
preserved other-constraint switches with a dynamic enabled-layer legend, pattern-based
non-colour distinction, selected-feature source/validity/coverage detail and no-JS
static map/legend/availability catalogue; omits fabricated geometry/capacity when
unavailable; and writes claim/finding registers,
component-level distribution rights inventory, licence attribution and a manifest
with `status: generated` and `publisher_authorized: false`. Inspect the generated site
at 390/768/1280–1440 px, by keyboard and offline, with and without JavaScript. The website uses public-facing wording from the first build.

To build an approved edition locally, the owner supplies a separate JSON record with
`release_state` set to `approved_public_edition`, the `build_digest` from the checked
website's manifest, `publisher`, `correction_contact` (HTTPS or email),
`approved_by` and `approved_on` (YYYY-MM-DD). The `decisions` object records `approved`
for `ai_disclosure`, `principal_findings`, `rights_and_distribution` and `final_release`.
Optional public fields are `source_repository`, `human_check_statement`, `publisher_url`
(an https link on the publisher's name, for example a profile page) and
`publisher_is_municipality` (`true` only when the municipality itself publishes). The
approver name and correction contact appear in the generated edition.

Every page footer credits the tool: „Vytvořeno nástrojem Municipal Development Framework“
with a link to the source repository. An approved edition also names the publisher and
the correction contact and, unless `publisher_is_municipality` is `true`, states in fixed
wording that it is an independent processing of public data and not an official document
or position of the municipality. The release gate checks both on every page.

Use the same run and publication options and add `--release-record FILE` with a new
output directory. Changes to package code, analytical inputs, available verified
upstream runs, AI tools or interpretation require another build and owner record.
`municipal-framework publication-release-gate SITE` checks the resulting files and
record locally. Deployment is a separate action.

### Visitor analytics (optional)

`publish-composition --analytics FILE` adds one visitor-analytics service to every page.
The JSON file names the `provider`, its `privacy_url` (https), whether it `uses_cookies`
(true or false), one to three external `scripts` and an optional `noscript_image`:

```json
{
  "provider": "Simple Analytics",
  "privacy_url": "https://www.simpleanalytics.com/privacy",
  "uses_cookies": false,
  "scripts": [{"src": "https://scripts.simpleanalyticscdn.com/latest.js", "async": true}],
  "noscript_image": "https://queue.simpleanalyticscdn.com/noscript.gif"
}
```

A script has `src` (https; `//host/path` becomes `https://host/path`), optional `async`,
`defer`, `crossorigin` and `integrity`, and `attributes` limited to `data-*` names, for
example `{"data-goatcounter": "https://NAME.goatcounter.com/count"}` for GoatCounter.
Inline code, other attributes and other URL schemes are rejected, so services that need an
inline configuration snippet (Google Analytics, Matomo) are not supported. The normalized
configuration is recorded in `manifest.json` and in the build digest, so an owner record
approves a build with or without a given analytics configuration. The method page states
the service, its cookie use and its script host in section `#mereni-navstevnosti`; without
`--analytics` it states that no analytics or other external scripts are used. Publication
checks accept exactly the declared script URLs as external assets and reject any other.

### Annual scenario data for publication

`publish-composition` writes `data/scenario-series.csv` when verified annual scenario
inputs are available within the effective horizon. The overview reads the same data
for its population, housing and shared-tax explanations. The export can also be used
directly in a spreadsheet or another presentation.

The long-form key is `municipality_code, domain, scenario, year, metric`. Housing
rows carry the demographic scenario, household profile and housing stock variant
separately. Fiscal rows identify the population input's reference date and the
constant-price base year. Direct values use `value`, bounded estimates use
`value_lower` and `value_upper`, and unsupported metrics are omitted. Each row
records the selected run fingerprint and source table. An evidence ID is present
when an in-scope finding directly supports the value.

Housing occupancy is the modelled household population divided by modelled occupied
dwellings. The ratio has a different statistical definition from the observed census
mean per occupied dwelling. Cumulative gross construction is a stock-flow result
and differs from the change in occupied dwellings. Fiscal differences use a constant
population reference and cover shared taxes. The export does not estimate the
budget impact of a housing project.
