---
name: municipal-analysis
description: Analyse Czech municipalities from a natural-language request, obtain and validate public demographic, finance, RUD, housing, spatial structure and composed cross-domain evidence, run conditional projections and scenarios, reproduce pinned profiles, or develop a strategy from validated evidence.
metadata:
  version: "1.16.0"
---

# Municipal analysis and strategic planning

Pick the task explicitly. Analysis builds the evidence. Strategy evaluates choices using a
given evidence baseline; it can start without running analysis again. Neither requires an
official-strategy audit or a publication.

## Execute the analysis

1. Pick the autonomous domain from the question. Read the
   [autonomous demography procedure](references/autonomous-demography.md) for population,
   the [autonomous finance procedure](references/autonomous-finance.md) for municipal
   budgets, accounting, debt and investment indicators, the
   [autonomous RUD procedure](references/autonomous-rud.md) for tax-sharing revenue and
   legislative parameters, or the
   [autonomous fiscal-scenario procedure](references/autonomous-fiscal.md) for conditional
   fiscal implications of validated demographic scenarios, or the
   [autonomous housing procedure](references/autonomous-housing.md) for historical
   housing and residential development, or the
   [autonomous housing-demand procedure](references/autonomous-housing-demand.md) for
   conditional housing demand and residential development scenarios, the
   [autonomous spatial procedure](references/autonomous-spatial.md) for existing
   municipal territory, cadastral parcels, registered land categories, settlement
   structure, registered building stock and objectively defined residential density,
   the [autonomous spatial capacity procedure](references/autonomous-spatial-capacity.md)
   for residential development capacity and comparison with conditional housing demand,
   or the [composable cross-domain procedure](references/autonomous-composition.md) when a
   question spans several domains (for example demographic and financial development,
   or demographic scenarios with fiscal and housing implications). Any meaningful subset
   of demography, finance, rud, housing, fiscal, housing-demand, spatial,
   spatial-planning and spatial-capacity can be composed; use the official municipality
   name/code, any district context, the requested year window or horizon, and relevant
   spatial options and local adapters. Spatial capacity remains usable standalone
   without housing-demand; housing-demand is included when a capacity-demand comparison
   or housing-demand domain is requested. For PDF-backed planning assertions, follow
   the citation-review procedure in the planning and capacity references and use
   municipal-evidence-review for independent scrutiny. Continue without waiting for
   human decisions and disclose any affected conditional or withheld outputs.
2. From a separate municipality workspace, run `municipal-framework demography <name-or-code>`
   for ordinary Czech demographic questions, `municipal-framework finance <name-or-code>`
   for municipal finance questions, `municipal-framework rud <name-or-code>` for
   municipal tax-sharing revenue, and `municipal-framework fiscal <name-or-code>` for
   conditional fiscal implications of validated demographic scenarios, and
   `municipal-framework housing <name-or-code>` for historical housing analysis, or
   `municipal-framework housing-demand <name-or-code>` for conditional housing demand
   scenarios, and `municipal-framework spatial-planning <name-or-code>` (aliases
   `spatial-plans`, `spatial-constraints`) for land-use plan metadata, documented local
   plan/regulation adapters and official spatial constraint intersections reusing a
   validated phase 8A `spatial` run, `municipal-framework spatial-capacity
   <name-or-code>` for residential development capacity reusing validated spatial,
   spatial-planning and optional housing-demand runs, or
   `municipal-framework compose <name-or-code> --domains ...` (alias
   `cross-domain`) for a composed subset/all of those domains; pass relevant spatial
   options and local adapters through `compose` (`--snapshot`, `--planning-as-of`,
   `--plan-data`, `--regulations`, `--constraint-data`, `--capacity-assumptions`,
   spatial grid options, `--spatial-cache` and `--spatial-run`/
   `--spatial-planning-run`/`--spatial-capacity-run`). Explicit planning adapter files
   must be readable; specified adapter roles require exact content-identity inventories
   (including the repeatable constraint list) while unspecified roles reuse/disclose
   actual adapters. Include `--to YEAR` for a requested horizon/projection endpoint. For
   composition (contract `2.1.0`), required analytical dependencies are added
   automatically and missing compatible domain runs are acquired
   through the standard workflows with shared verified source caches; offline mode
   reuses only existing validated runs, and nested internal workflow runs are excluded
   from independent discovery. For fiscal,
   bootstrap missing dependencies in an empty workspace using the standard demography,
   finance and RUD commands before running fiscal; for housing-demand, acquire/validate
   the demography projection with `demography --to YEAR` and the autonomous housing run
   with `housing` before running housing-demand (or pass explicit validated dependency
   overrides); do not ask the user to prepare inputs or run commands.
   Install the package in an isolated environment if needed. Let the engine acquire,
   validate and pin inputs.
3. Inspect the checkpoint and domain validation before using results. For demography check
   the stock-flow balance, data coverage, age reconstruction checks, initial birth/death
   deviations and migration regimes. For finance check processed and rejected years,
   reconciliation discrepancies, missing versus zero coverage, accounting entity identity,
   classification coverage, price-index base year and population exposure. For RUD check
   processed/rejected periods, exact legal validity periods, configured versus
   processed coverage and unverified gaps, versioned legal regime, Act pinning and
   decree/termination metadata, all annex input validation and published-share
   reconciliation, ČSÚ opening-population and cadastral-area baselines, tax-category
   model versus validated observed annual revenue statuses, bounded/uncertain
   counterfactuals, as-of incomplete-year observations and unavailable inputs. For fiscal
   scenarios check dependency state/validation-status consistency, run-identity and
   inventory consistency, compatibility/vintage selection, requested horizon clipping,
   stale-opening-year flags, statutory tax-base comparison coverage of the selected base
   year, full RUD share recalculation per projected population, constant-population
   baseline, annual and cumulative differences, separated
   demographic/legislative/macroeconomic effects, actual alternative sensitivity inputs,
   unique evidence IDs, explicit assumptions, unavailable-versus-bounded coverage and
   bounds, rejected terminal evidence with consumption contract, hypothetical future
   legislation, normalized analytical artifacts versus execution metadata, and offline
   reproducibility. For housing check demography dependency validation/identity and panel
   reconciliation with dependency-chain isolation (population/exposure/completion/
   migration mismatches clear affected fields and never mix panels or revive quarantined
   inputs), per-metric status propagation (rejected excluded from benchmarks, periods,
   associations, evidence values and report), official census codes and
   category/hierarchy/occupancy/age-denominator totals, SLDB 2011 duplicate quarantine
   and tenure/type denominator validation, household hierarchy rejection, missing/rejected
   age-category handling without workflow failure, duplicate quarantine and source-failure
   isolation, official SLDB 2011 and BVZ 2025 integration, limited original-territory
   2011→2021 comparisons, normalized metrics and peer coverage including zero cohorts,
   non-exhaustive source limitations, direct evidence source provenance / referential
   integrity (including RSO06 selection and BVZ period/peer sources), and exact
   analytical inventory / `execution.json` identity with offline wheel replay. For
   housing-demand check dependency discovery/selection and explicit overrides, demography
   horizon/opening-year and housing Census 2021-through-opening compatibility, checkpoint
   hashes and states, distinct residents/households/occupied dwellings, reconstructed
   modelled opening stock and explicit zero replacement/activation assumptions, flat
   singleton-rate policy (no unsupported age-specific formation rates), constant
   population and constant occupancy-density baselines, all validated demographic
   scenarios, household/occupancy profiles, stock loss/conversion/activation scenarios,
   construction requirements and historical intensity comparison, aggregate-only
   migration turnover marked non-additive/no split, population targets, independent
   sensitivity inputs with recomputable effective options (not confidence intervals),
   stock-flow/cumulative identities, impossible-assumption rejection, unavailable input
   propagation, source referential integrity, terminal rejected evidence handling,
   analytical identity versus `execution.json`, checkpoint integrity and offline/wheel
   reproducibility. For composed cross-domain analysis check requested/subset scope
   closure and cycles, missing-dependency acquisition or explicit partial_failure,
   exact validated checkpoints/fingerprints/inventories, explicit override rejection,
   nested internal-run exclusion, same-date population and scenario/horizon consistency,
   unit/denominator and census-versus-annual distinctions, price-base and legislative
   assumptions, missing/rejected/limited propagation, unique namespaced evidence IDs,
   deduplicated source objects with complete dependency chains, cross-domain conditional
   scenario linkage without causality or net-benefit/market-demand conflation,
   requested-vs-actual scope coverage (historical bounds, peer settings, statutory
   as-of, population targets, effective horizon and finance baseline-vs-full-history
   distinction), fail-closed propagation of rejected/unavailable/unknown statuses into
   all consumer outputs (including nested spatial/planning rows, land-category
   indicators, bounds only after accepted status, no arbitrary first capacity scenario,
   terminal clearing with labelled non-consumable provenance and separate upstream
   artifact validity vs composition usability), validated planning/capacity consumption
   contracts and recorded dependency analytical inventories, capacity-demand comparisons
   consumed only for a selected validated matching housing-demand dependency and exact
   scenario/profile/stock/opening/effective-horizon/status/units/annual-slice row (with
   shorter horizons withholding comparisons without rescaling and static capacity
   remaining usable, applied consistently to no-year comparison evidence, highlights,
   consistency, linkage and report), normalized partial-failure identity/reuse, history-only
   demography versus required projection horizon for scenario-dependent subsets, and
   analytical identity independent of workspace/execution mode/upstream
   `execution.json`. For spatial structure check official source discovery/snapshot
   dates and mixed-vintage disclosure, VFR format/version/record/batch/type and
   PlatnostDatK/ISUI validity versus distribution Datum, cached checksum/pin validation
   and failure isolation, geometry CRS/validity with documented repairs/exclusions and
   strict final postconditions, identity quarantine before geometry filtering,
   multipart building single counting, parcel overlap above the sliver threshold and
   boundary coverage/gaps/outside area, raw versus dissolved parcel area, cross-district
   parcel identity decided from original source inventories before local
   geometry/membership/duplicate quarantine, raw-versus-accepted inventory counts and
   completeness propagation (partial inventories preserve accepted subtotals but withhold
   complete denominators, shares, observed-absent categories and verified ÚHDP matches),
   one-to-one attribute joins with post-quarantine audit reconciliation,
   declared-versus-geometric and complete land-category denominator reconciliation with
   expected/observed district coverage, missing-area versus observed-zero semantics and
   partial-share/partial-domain ÚHDP gating, coordinate
   plausibility before consumption/export, same-date ÚHDP comparison compatibility,
   missing VFR attribute/footprint coverage (never zero), dissolved boundary-clipped
   footprint coverage versus raw object sums (validated 0-100; unavailable when no mapped
   footprint is known), official versus inferred municipality-part/ZSJ relations,
   configurable gross-grid eligibility/coverage/core assumptions with effective settings
   in identity and edge-cell boundary share, field-level source dates/temporal
   compatibility (mixed conditional, unknown not match), rejected/unavailable evidence
   consumption, analytical identity versus execution metadata, checkpoint
   reuse/tamper detection and offline reproduction. For spatial planning inspect
   validated phase 8A contract `1.2.0` and dependency identity/hashes (fail closed on
   unknown versions), NGÚP preferred identity/effective dates with explicit conflict
   exclusion, supersession limited to independently validated effective applicable
   documents (draft/future/expired/repealed/rejected/conflicting documents cannot
   invalidate effective plans), consistent document metadata across all associated
   features with conflicting records quarantined and inventory limitations propagated
   (no document-level promotion of draft features), supersedes/amendment resolution
   (no unmerged amendment treated as a consolidated plan), effective/draft/
   superseded/not-yet-effective plan versions with
   dates and territorial coverage, municipality-boundary clipping/rejection and
   cross-layer duplicate/partial-adapter propagation, documented local plan/regulation/
   constraint adapter inputs and explicit geometry/regulation availability (no PDF
   geometry fabrication), exact plan/area regulation linkage and date interval
   applicability with conflict handling and no definitive eligibility without verified
   applicable rules, legal/designation/construction-effect separation
   (legally_binding/advisory/analytical/potentially_limiting/unknown), official
   flood/water/BPEJ/nature/forest-land sources including BPEJ validity/classification
   table dates and historical snapshot restrictions, fail-closed unavailable versus
   partial lower bound versus verified-absent constraint coverage with documented
   verified local coverage scope, unique descriptor identity and per-descriptor/combined
   union reconciliation, pagination completeness, duplicate/missing-ID quarantine and
   documented geometry repair/exclusion, partial source inventory propagation,
   independent building point/footprint coverage, gross plan area/occupied footprint/
   parcel and individual constraint intersections, dissolved combined constraint coverage
   without double counting, source-date/temporal compatibility, exact evidence source
   references and terminal hard-failure gating (`validation_failed`, nonzero CLI, no
   reuse), unique evidence IDs, exact output inventory and analytical/execution identity
   separation, checkpoint reuse/tamper detection and offline/wheel reproduction; reject
   capacity, housing-demand, feasibility, ownership, composition or publication claims.
   For spatial capacity inspect validated spatial (`1.2.0`), spatial-planning (`1.1.0`)
   and optional compatible housing-demand dependencies with exact fingerprints,
   contracts and inventories; capacity output/analytical contract `1.1.0` and exact
   19-file analytical inventory; effective-plan-only inclusion and exclusion of
   draft/superseded/rejected/unknown areas; classification of stabilized, verified
   designated development, redevelopment/transformation, mixed-use only with verified
   development/redevelopment stage (unknown-stage mixed-use remains not modelled),
   territorial reserves, conditional/unknown eligibility and non-residential areas;
   preservation of upstream resolved and original declared eligibility with no
   promotion of conflict/rejection/limited-only evidence; original area identifiers,
   general-functional versus area-specific regulation scope, unresolved
   identifier-discrepancy quarantine and explicit conditionality of capacity based on
   general permission when area-specific rules are unresolved, limited, unmodelled or
   not supplied (missing coverage is not verified absence; verified condition text is
   not satisfaction or numeric compliance); opportunity coverage breakout of modelled
   and non-modelled areas by area type/functional code/eligibility/geometry with
   missing geometry distinguished from full overlap; applicable constraint descriptors
   with advisory-only coverage unavailable rather than zero deduction and partial
   observed layers explicitly labelled partial-input conditional scenarios; unique
   global building-ID assignment (strict interior then deterministic boundary
   tie-break), independent reconciliation, observed lower-bound handling when point
   coverage is merely available, separate missing-attribute/geometry/duplicate counts
   and no exact replacement/net metrics from partial stock; unique overlap allocation,
   dissolved constraint coverage, physical occupation/registered parcel/legal
   constraint/assumption separation, explicit full-replacement redevelopment stock-flow
   with gross new-build, removed/affected stock, replacement, positive additions,
   unreplaced loss, signed net change identities and justified partial-stock bounds;
   versioned low/central/high scenario bounds and no invented statutory
   density/height/floor-area/plot limits; illustrative 12/20/30 density defaults with
   denominator-mismatch caveats against observed gross-grid/footprint context,
   missing/partial/rejected inputs as bounded, conditional or unavailable/null (never
   zero or fabricated precision); verified conditions separated from assumptions and no
   geometry-derived ownership/infrastructure/viability/interest/readiness claims;
   compatible demand comparison in dwelling units using explicit planning reference
   cutoff, validated annual remaining-demand slice after cutoff with linear
   partial-year proration, status allowlist and annual semantic checks, linear
   realization schedule prorated to actual remaining overlap (1- and 15-year horizons
   not equated), separate gross new-build vs gross requirement, contextual signed net
   stock change vs signed occupied requirement, replacement vs modeled exogenous losses
   and historical gross completions vs gross annual equivalent, no ratios with
   zero/negative denominators while preserving signed differences, unavailable/
   incompatible horizon/unit/status handling and no demand-satisfaction claim from
   excess capacity; stable evidence IDs, exact source provenance, consumption
   statuses, analytical/execution identity separation, checkpoint tamper/reuse,
   terminal `validation_failed` consumption gating and nonzero CLI, and offline/wheel
   reproducibility; composition integration is provided by the existing `compose`
   workflow without new analytical models; reject web publication, strategic
   recommendations or investment feasibility modelling.
   Distinguish forecast error from deterministic
   replay and use the rolling-origin backtest when model accuracy is in scope. Retry
   recoverable outages and preserve usable results. Ask the user only when genuine
   ambiguity or a material unavailable private input requires them.
4. Interpret the results separately from deterministic outputs. Cite evidence IDs,
   explain reasonable competing interpretations and report the published source limits.
   For housing-demand keep observed census statistics, reconstructed baseline, conditional
   scenarios and unsupported conclusions separate; never describe conditional housing
   requirements as market demand, financially feasible construction or legally available
   development capacity.
5. If a web presentation is requested, follow municipal-publication and build a local
   review site from a validated cross-domain composition run (`compose` +
   `publish-composition`, contract 2.1.0, any meaningful subset of the thirteen domains other than `waste`,
   including demography alone); `publish-demography` is a deprecated compatibility path
   for existing autonomous runs. Keep the local review candidate unauthorized; do not
   deploy, approve or externally publish it. Composition publication consumes only
   verified analytical outputs, gates all values through the composition consumption
   policy, respects the effective horizon for capacity-demand comparisons, integrates
   verified map layers (splitting verified constraints such as flood zones and BPEJ
   soil-protection classes into independent, pattern-distinguished display layers with
   a dynamic enabled-layer legend and no-JS descriptions/coverage), and maintains
   claim/finding and distribution registers.

For exact historical reproduction with prepared inputs, use the profile contract and
`municipal-framework analyse <municipality.yaml>`.

- Keep observed, calculated, reconstructed and conditional results distinct. Investigate
  competing mechanisms and counterevidence. Treat a null effect or a negative result fairly.
- For strategy development use [the strategic-planning procedure](references/strategic-planning.md).
  Strategy objectives, alternatives or public priorities require explicit human value choices.
- Before a handover use [the shared checkpoint procedure](../../shared/state-and-checkpoints.md).

Read the relevant domain reference before selecting metrics or interpreting results:
benchmarks, demography/migration/housing, economy/transport/services, finance, or spatial
constraints. Apply [source rights rules](../../shared/public-sector-information-rights.md).
