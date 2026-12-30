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
  - schools, doctors and pharmacies → `services` (auto-adds `spatial`);
  - commuting to work and school → `commuting`;
  - scheduled bus and train connections → `transport`;
  - population development against similar municipalities → `population-peers`;
  - municipal waste → `waste`;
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
`spatial-planning`, `spatial-capacity` or meaningful combinations); closure adds
required analytical dependencies automatically. In a clean workspace run online (or with
available verified caches) so `compose` can execute missing dependencies through the
standard domain workflows. Known caches can be supplied with `--cache`,
`--demography-cache`, `--finance-cache`, `--housing-cache`, `--spatial-cache`;
`--peers auto|none|CODE,CODE` and `--peer-min`/`--peer-max` control peers for an
automatically acquired finance run; `--offline` reuses only existing validated runs and
verified cached sources and does not acquire missing domains.
`--no-execute-missing` disables automatic execution. Explicit validated overrides can be
passed with `--demography-run`, `--finance-run`, `--rud-run`, `--housing-run`,
`--fiscal-run`, `--housing-demand-run`, `--spatial-run`, `--spatial-planning-run` and
`--spatial-capacity-run`. Do not override with failed, tampered, wrong-municipality or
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

## Publication of a validated composition

A separate local review candidate is produced by
`municipal-framework publish-composition RUN --out SITE` from a verified composition
run (contract `2.1.0`), optionally with `--interpretation FILE --ai-tool NAME`. The
publisher never downloads or reruns analytics: it verifies the composition checkpoint,
analytical hashes/fingerprints, selected domain identities, geospatial contracts and
located upstream validated runs; publishes only usable gated values and effective-horizon
capacity comparisons (withholding longer-horizon comparisons on shorter horizons while
keeping static capacity usable); clips every annual scenario chart, dataset, table,
export and print view to the effective horizon; renders only selected Czech domain pages
with offline charts, exact non-script tables, scenario catalogues and glossary from
pinned inputs, legible responsive layout, print edition and verified maps; omits
fabricated geometry/capacity when unavailable; and writes claim/finding registers,
component-level distribution rights inventory, licence attribution and an unauthorized
`review_candidate` manifest. Rendered browser acceptance at 390/768/1280–1440 px,
keyboard, disabled JavaScript, offline and A4 print/PDF is required before delivery; no
deployment, publication approval or external release is performed; see the
`municipal-publication` skill procedure.

## Rules that always apply

- Never reduce the requested scope silently.
- These are hard contradictions: different population at the same reference date; scenario
  identities, effective horizons or population inputs of required dependencies that do not
  match; wrong identities of required dependencies; spatial snapshots, plan dates or adapters
  that do not match; broken source integrity and duplicate evidence IDs.
- These are not contradictions: a longer upstream horizon that is clipped to the effective
  one, and an optional housing-demand dependency that does not match the capacity run. The
  second withholds only the capacity-demand comparison; static capacity stays usable.
- Mixed spatial source vintages and historical legislative regimes are methodological
  differences, not contradictions.
- Normalized failure outcomes are part of the analytical identity, so that a reused partial
  failure cannot serve stale diagnostics. Paths and raw error text stay in execution
  metadata.
- Reuse the domain runners and their dependency resolution. Never repeat a domain
  calculation in the composition.
