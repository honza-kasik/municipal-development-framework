# Project architecture

The framework has two entry points. The installed Python package acquires Czech public demographic data and runs calculations, including
workflows that use prepared inputs. The agent skills in the source checkout explain
how to plan, review and document municipal work. A municipality project can use either
entry point independently and keeps its own data, narratives and approval records.

```mermaid
flowchart LR
    Question["Municipality name or code and years"] --> Auto["demography"]
    Sources["Public Czech sources and pinned cache"] --> Auto
    Auto --> Domains["Validated analytical domains"]
    Domains --> Compose["compose / cross-domain"]
    Compose --> CrossReport["Consolidated manifest, evidence, consistency and Czech report"]
    Auto --> Case["Report, coverage, scenarios and optional backtest"]
    Profile["Municipality profile and prepared inputs"] --> Analysis["analyse"]
    Analysis --> Evidence["CSV outputs and evidence.json"]
    Evidence --> Site["Local review site"]
    Profile --> Site
    Documents["Pinned documents"] --> Review["Extraction and similarity candidates"]
    Registers["Local evidence and strategy registers"] --> Strategy["Strategy and action validation"]
```

## Source map

Package module paths below are relative to [`src/municipal_framework/`](../src/municipal_framework).

| Area | Where to start | Responsibility |
| --- | --- | --- |
| Command and input validation | `cli.py`, `profile.py`, `schemas/municipality.schema.json` | Route commands, validate the YAML profile and verify the paths and SHA-256 hashes of the analysis inputs |
| Autonomous demography | `demography.py`, `cz/demography_sources.py`, `cz/demography_model.py`, `cz/demography_diagnostics.py`, `cz/demography_backtest.py` | Resolve a place, acquire public Czech sources, build the population balance, run cohort scenarios and check forecast sensitivities and historical errors |
| Autonomous municipal finance | `finance.py`, `finance_peers.py`, `cz/finance_sources.py`, `cz/finance_ingest.py`, `finance_metrics.py`, `config/finance_classification.yaml` | Resolve a municipality and MONITOR accounting entity, acquire official MONITOR and ČSÚ sources, reconcile accounting data, calculate historical indicators and functional expenditure, compare automatically or explicitly selected peers, and write validated provenance outputs |
| Autonomous RUD calculations | `rud.py`, `cz/rud_rules.py`, `cz/rud_sources.py`, `cz/rud_observed.py`, `schemas/cz-rud-sources.json`, `config/rud_parameters.yaml` | Acquire official e-Sbírka/MF decrees, pinned Act versions, Financial Administration statutory gross-revenue categories and ČSÚ cadastral areas; enforce legal periods and as-of dates; compare and resolve legacy versus statutory tax-base scope; validate annex inputs and termination; reconcile published shares; calculate bounded raw-area-aware marginal effects; validate observed MONITOR revenue through shared finance ingestion; write evidenced Czech outputs |
| Autonomous housing | `housing.py`, `cz/housing_sources.py`, `schemas/cz-housing-sources.json`; reuses `demography.py`, `normalize.py`, `analyze.py`, `finance_peers.py`, `housing_history.py`, `housing_quality.py` | Acquire official MOS/demography, Census 2021, SLDB 2011, RSO06 and BVZ 2025 housing data; validate canonical codes, totals, hierarchies, denominators, duplicates, statuses and source isolation; calculate construction, census stock, households, age, infrastructure, harmonized historical comparisons, normalized peer metrics, evidence and Czech report with analytical/execution identity separation |
| Conditional housing demand | `housing_demand.py`; reuses `housing_model.py`, `housing_scenarios.py`, `housing.py`, `demography.py`, shared dependency validation/evidence/identity patterns | Discover validated demography-projection and housing runs; construct modelled opening stock and household anchor; simulate conditional population, household/occupancy, construction, replacement/activation, migration-capacity and population-target scenarios with sensitivities, stock-flow validation, evidence and Czech report |
| Conditional fiscal scenarios | `fiscal_scenarios.py` | Validate dependency inventories, identity, statuses and request contracts; apply documented horizon/vintage selection; recalculate RUD shares from full annex records for every projected population and scenario; produce constant-population baseline, annual/cumulative differences with separate uncertainty statuses, actual-input sensitivities, unique evidence IDs, normalized analytical artifacts and separate `execution.json` provenance with Czech report |
| Autonomous spatial structure | `spatial.py`, `cz/spatial_sources.py`, `schemas/cz-spatial-sources.json`; reuses `spatial_layers.py`, `spatial_capacity.py`, `housing_quality.py` VFR parsers and `ingest.py` cache pins | Discover and pin RÚIAN/cadastral/VFR/ÚHDP official archives, Atom metadata and SC_D_POZEMKU codebook; validate geometry/CRS/repairs/duplicates/overlaps/coverage/attributes; calculate existing territory, settlement, parcel, registered land-category, building-stock and objective density indicators with GeoParquet/GeoJSON layers, evidence, Czech report and analytical/execution identity separation |
| Autonomous spatial planning and constraints | `spatial_planning.py`, `cz/spatial_planning_sources.py`, `schemas/cz-spatial-planning-sources.json`, `schemas/cz-bpej-protection-classes.json`; reuses `spatial.py`, `spatial_layers.py`, `ingest` cache pins | Reuse validated phase 8A run (contract 1.2.0); discover NGÚP plan metadata with conflict/supersession/amendment resolution and boundary-clipped documented local adapters, acquire VÚV flood/water, AOPK nature/ÚSES and RÚIAN BPEJ layers with validated as-of validity and dated protection-class table, reuse phase 8A forest land, enforce exact plan/area regulation linkage and date intervals, apply fail-closed descriptor coverage/absence policy with independent union and arithmetic audits and terminal hard-failure gating, intersect parcels/buildings/constraints with dissolved combined coverage, write GeoParquet/GeoJSON, validation, evidence, Czech report and analytical/execution identity |
| Autonomous spatial capacity and demand comparison | `spatial_capacity_workflow.py`, `spatial_capacity.py`; reuses `spatial.py`, `spatial_planning.py`, `dependencies.py` | Validate and reuse compatible phase 8A spatial, phase 8B spatial-planning and optional housing-demand runs; preserve declared/upstream eligibility and quarantine conflicts/limited evidence; classify effective-plan residential opportunities including unknown-stage mixed-use exclusion and area-specific coverage/conditionality; allocate overlapping areas uniquely, assign each existing building globally once, dissolve applicable constraints and calculate versioned conditional gross stock-flow, replacement, positive additional, unreplaced loss and signed net change with justified partial-stock bounds; disclose opportunity coverage, advisory-only/missing constraint semantics and verified condition text without compliance claims; compare compatible dwelling-unit demand using exact planning cutoff, validated remaining annual demand slice, prorated linear schedule and separate gross/net/replacement/historical concepts; write validated layers, opportunity coverage, evidence, validation, Czech report and separated analytical/execution identity |
| Shared dependency contracts and composition | `dependencies.py`, `composition.py` (order of the steps), `composition_request.py` (checked options), `composition_selection.py` (choice of runs), `composition_scope.py` (requested and actual scope), `composition_evaluation.py` (which values can be used), `composition_summary.py` (indicators, limitations, gaps), `composition_outputs.py` and `composition_contract.py` (files and their fixed texts), `composition_sources.py` (sources and lineage), `composition_evidence.py` (which findings can be used), `composition_scenarios.py` (scenarios side by side), `composition_findings.py` (findings across domains), `composition_report.py` and `templates/report/` (text report), `domains/` (what each converted domain answers), `evidence_policy.py` (gates values), `run_candidates.py` (checks a finished run), `run_store.py` (writing, verifying and reusing run files), `status_rules.py` (statuses of values and runs, and which allow use) | Centralize domain contract metadata, run detection, checkpoint/analytical-inventory verification, safe independent-run discovery excluding nested internal runs, dependency graph/cycle helpers and deterministic selection; compose arbitrary validated subsets or all eleven domains (including spatial, spatial-planning and spatial-capacity with optional housing-demand capacity comparison) with automatic missing-dependency acquisition through standard workflows, propagated spatial options/local adapters, exact required local-adapter content-identity inventories per explicitly specified role (unreadable explicit inputs rejected, unspecified roles disclose reused adapters), planning/capacity authoritative consumption-contract and hard-failure validation plus recorded dependency analytical-inventory checks, exact snapshot/date/adapter/scenario/effective-horizon compatibility, explicit spatial and historical requested-vs-actual scope coverage, preserved geospatial artifact checksums/CRS/contracts/usability metadata distinguished from composition provenance-only usability, fail-closed evidence/consumer gating of every spatial/planning/capacity metric including nested rows, land indicators, bounds and no-year capacity-demand comparisons bound to selected validated housing-demand identity and effective horizon, consolidated manifest/evidence/source lineage/Czech report, normalized partial-failure identity and history-only demography vs projection-required contracts, analytical identity independent of workspace, execution mode and upstream execution metadata |
| Prepared-profile analysis | `workflow.py`, `periods.py`, `cohort_model.py` | Read the annual panel with DuckDB, aggregate comparison periods, run annual age-by-sex transitions and write traceable results |
| Upstream data and domain analysis | `ingest.py`, `analyze.py`, `validate.py`, `cz/` | Provide normalization, panel building, source reconciliation and adapters for Czech datasets and formats |
| Additional models | `cohort_*.py`, `housing_*.py`, `fiscal_*.py`, `finance_metrics.py`, `spatial_layers.py`, `spatial_capacity.py`, `mobility_diagnostics.py` | Provide the domain calculations that the workflows above share |
| Strategy | `strategic_framework.py`, `strategic_implementation.py`, `implementation_programme.py` | Check evidence and objective references and compile an implementation programme from local registers |
| Evidence and document review | `document_text.py`, `claim_candidates.py`, `text_similarity.py`, `strategy_audit*.py` | Extract and match passages and support a separate review of an official strategy |
| Publication | `publication.py`, `publication_demography.py` (deprecated compatibility), `publication_composition.py` (builds the site), `publication_common.py` (shared context, labels and formatting), `publication_values.py` (building blocks for gated values), `publication_exports.py` (CSV files of the domains), `publication_series.py` (annual values of one municipality for charts and claims), `publication_pages/` (one module per page), `templates/` with `page_templates.py` and `publication_parts.py` (HTML templates and the shared parts they call), `publication_maps.py`, `publication_checks.py`, `age_composition.py`, `age_composition_publication.py`, `fiscal_sensitivity.py`, `fiscal_sensitivity_publication.py`, `migration_evidence.py`, `migration_publication.py`, `publication_edition*.py`, `assets/` | Generate local websites from verified autonomous demography or cross-domain composition runs, with reusable static rendering, explorer/map/profile assets |

Every workflow stores its result through `run_store.py`. A run is reused only when its
fingerprint matches and its files are exactly those of the checkpoint: a changed, missing or
extra file means a new calculation. A new result is written to a directory of its own and takes
its place when it is complete; a valid result is never changed. Only `execution.json` is
renewed on reuse, because `publish-composition` finds the input runs through it. Two
differences remain on purpose:

- `demography`, `finance` and `rud` write the checkpoint already while they work, so a failed
  run says where it stopped. They therefore write straight to the final directory. They have no
  `execution.json`, and some of their files are optional.
- The fingerprint of `spatial-planning` and `spatial-capacity` covers only the modules that
  decide their result, because these runs take minutes. The other older workflows cover the
  whole package.

A workflow that reads another run verifies it with `run_store.verify_checkpoint` or, for
spatial runs, with its own stricter check.

`finance` runs from a separate municipality workspace and writes a checkpoint, annual
and functional expenditure tables, evidence, validation, run identity and a Markdown
briefing. It reuses `finance_ingest` and `finance_metrics`, parameterized by requested
years and price base year, and does not publish a site or run fiscal forecasts. `rud`
reuses the shared finance source cache, ingestion and rules, writes statutory share,
tax-category modelled and validated observed revenue, marginal and validation outputs,
and does not run long-term fiscal projections or publish a site. `fiscal` consumes
verified demography, finance and RUD checkpoints, recomputes statutory shares for every
projected population from complete annex records and writes conditional annual,
baseline, sensitivity, effect, validation, evidence and Czech report outputs; it does
not publish a site.

`spatial-planning` (aliases `spatial-plans`, `spatial-constraints`) consumes a
validated phase 8A `spatial` run (supported contract `1.2.0`) and adds NGÚP
plan-document metadata with official-priority conflict/supersession/amendment
resolution, documented local plan/regulation/constraint adapters with municipal
boundary clipping and exact plan/area regulation linkage, official VÚV flood/water,
AOPK nature/ÚSES, RÚIAN BPEJ dated protection-class and phase 8A forest-land overlays
with separate legal/designation/construction-effect axes, fail-closed descriptor-level
unavailable/partial/verified-absence coverage with pagination reconciliation,
independent union/arithmetic checks and terminal hard-failure gating, parcel/building/
constraint intersections and dissolved combined coverage; it does not estimate
residential capacity, compare housing demand, compose domains or publish a site.

`spatial-capacity` consumes validated phase 8A `spatial`, phase 8B
`spatial-planning` and optional compatible `housing-demand` runs. Under capacity
output/analytical contract `1.1.0` it preserves upstream/declared eligibility,
quarantines conflicts and unresolved area-specific rules, requires verified
development/redevelopment stage, assigns existing building IDs globally once, keeps
missing geometry distinct from full overlap, gates advisory-only or missing constraint
coverage, performs explicit full-replacement redevelopment stock-flow accounting with
justified partial-stock bounds, discloses opportunity coverage and compares compatible
dwelling-unit demand using exact planning cutoff, validated remaining annual demand
slice, prorated linear schedule and separate gross/net/replacement/historical concepts;
it reuses the existing `compose` workflow for cross-domain integration without adding
new analytical models; it does not implement web publication, strategic
recommendations or investment feasibility.

`compose` (alias `cross-domain`) composes validated outputs from `demography`, `finance`,
`rud`, `housing`, `fiscal`, `housing-demand`, `spatial`, `spatial-planning` and
`spatial-capacity` without reimplementing their analytics; optional spatial extras are
not required for six-domain composition or for reusing validated spatial runs.
It resolves the dependency closure automatically, reuses or acquires missing compatible
runs through the standard domain workflows with shared verified source caches, excludes
internal nested workflow runs from independent discovery, checks same-date population and
scenario/horizon consistency while separating contradictions from legitimate
methodological differences, gates all spatial/planning/capacity consumer values through
one status/evidence-aware policy (including nested rows, land indicators, capacity
bounds and effective-horizon capacity-demand comparisons, with terminal failure clearing
analytical values and labelled provenance retained separately), and writes a consolidated
analytical manifest (composition contract `2.1.0`), namespaced evidence, deduplicated
source lineage, consistency table, conditional scenario linkage with metric-specific
evidence IDs and Czech report. See
[composable cross-domain analysis](autonomous-composition.md).

`analyse` calls `workflow.run` on a prepared Parquet file. The upstream module
`analyze.py` builds panels from an observations database and is used by callers that
assemble their own inputs. Likewise, the `publish` command calls
`publication.publish` for prepared profiles. `publish-demography` is a deprecated
compatibility publisher for older autonomous runs: it calls
`publication_demography.publish_demography` on a verified autonomous checkpoint and
shares static assets and renderers without changing the model. `publish-composition`
calls `publication_composition.publish_composition` on a validated composition run
(contract 2.1.0) and any meaningful subset of the domains: it verifies the
composition checkpoint, fingerprints, inventory, domain identities, geospatial contracts
and located upstream validated runs; consumes only gated public analytical values;
renders Czech overview/domain/cross-domain/map/methodology/print pages with a wide
responsive layout, locally scrollable accessible tables, exact non-script tables,
scenario catalogues and glossary from pinned inputs, and offline browser assets; clips
annual scenario datasets/tables/print to the effective horizon; adds validated
conditional age-composition findings and the “Jak se může změnit věkové složení
obyvatel?” demography section with an interactive group/scenario/period selection,
overlap-safe separate series, exact tables and CSV, an overview summary with a direct
section link and evidence-linked boundary statements; consolidates admitted fiscal
sensitivity findings and the “Jak výsledek závisí na předpokladech?” fiscal section with
comparison-basis groups, signed CZK impacts, reference-scenario default, selectable
available scenarios/variants, exact tables/CSV, evidence-linked explanation and
horizon-safe annual aggregation for shorter compositions; withholds longer-horizon
capacity-demand comparisons on shorter effective horizons; preserves unavailable values
without inventing capacity; writes claim/finding registers, component-level distribution
rights inventory and a review-candidate manifest; and verifies numerical claims,
effective-horizon scope, links, map assets, private-path isolation and byte-identical
replay. Rendered browser acceptance at mobile/tablet/desktop, keyboard, no-JS and A4
print is required before delivery. The separate `publish.py` module provides a
DuckDB-based publication function for callers with their own assembly workflow.

The schemas and Czech source catalogue ship with the package. The municipality profile schema is applied by
`profile.load`. The evidence and project-state schemas describe proposed formats.
The CLI writes its own simpler `evidence.json` contract.

## Repository layout

| Path | Contents |
| --- | --- |
| [`pyproject.toml`](../pyproject.toml) | Package metadata, supported Python versions, dependency groups, CLI entry point and tooling configuration |
| [`examples/`](../examples) | A profile template for configuring a municipality workspace |
| [`tests/`](../tests) | Package-level checks for shared behaviour, including an independent strategy example |
| [`.agents/skills/`](../.agents/skills) and [`.agents/shared/`](../.agents/shared) | Canonical procedures, evidence vocabulary, rights checks and checkpoints |
| [`tools/install_skills.py`](../tools/install_skills.py) | Installer for repository-local skill links |

The wheel contains the Python modules, schemas, browser assets and licence files. Use a
source checkout to install the agent skills. Municipality workspaces use the installed
package with their own source cache or a prepared profile, depending on the workflow.

## Verify a change

From an activated Python 3.12–3.14 environment in the source checkout, install the package
with all extras to exercise optional imports as well.

```sh
python -m pip install ".[dev,audit,economy,spatial]"
python -m pytest
```

The tests cover package imports, cohort accounting, peer selection, missing data,
profile paths and hashes, selected finance and audit operations, and
strategy and action references.
The all-module import test skips when GeoPandas is absent.

For changes that affect analytical or publication outputs, install a fresh wheel in a
separate environment and replay the relevant command with the same options and pinned
sources or with the same prepared profile and input hashes. Compare the output tables, evidence selectors and publication files. Record the
tested workflows, environment and differences in the applicable checkpoint.
