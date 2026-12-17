# Municipal Development Framework

[![CI](https://github.com/honza-kasik/municipal-development-framework/actions/workflows/ci.yml/badge.svg)](https://github.com/honza-kasik/municipal-development-framework/actions/workflows/ci.yml)

[České README](docs/README.cs.md)

**Municipal analysis should be accessible to everyone.**

Municipal Development Framework is an open-source, agent-first analytical framework for Czech municipalities.

See an example published analysis: [Litovel 2040](https://litovle.cz/vyhled-2040/) (external demo). The demo presents data from an early stage of publication; its visual design and presentation are still being improved and may change.

It enables citizens, elected representatives, journalists, researchers and municipal authorities to conduct their own evidence-based analyses using public data, transparent methodology and reproducible calculations.

Ask a question about a municipality in natural language and let the framework acquire, validate and analyse the relevant data.

## Why this project exists

Understanding municipal development should not require access to proprietary analytical platforms or expensive consultancy services.

Public data should enable public scrutiny. Analytical results should be independently verifiable, methodological assumptions should be transparent, and alternative development scenarios should be accessible to everyone.

Municipal Development Framework aims to make this possible by combining:

- Open-source analytical software.
- Open and documented methodology.
- Autonomous public data acquisition.
- Deterministic and reproducible calculations.
- AI-assisted analysis and interpretation.
- Independence from specific AI providers.

The framework provides autonomous workflows for demography, municipal finance, RUD, housing, conditional fiscal/housing scenarios, existing spatial structure and cross-domain composition.

The framework itself is free and open-source. Using an external AI agent may require a separate subscription or incur usage costs.

## Start with a question

Clone this repository and open Codex or Claude Code from the checkout. Then ask:

> Analyse how the population of Telč has changed and project it to 2040. Explain the results, cite the sources and describe the assumptions.

The agent should execute the workflow, acquire and validate the required public data, review the evidence and deliver a source-linked interpretation.

No manually prepared municipal profile, dataset or projection parameters are required for the autonomous demographic workflow.

You can also [install the agent skills in another project](docs/skills.md).

## What you can do

| Task | How to use the framework | Result |
| --- | --- | --- |
| Analyse a municipality from its name or code | `municipal-framework demography` | Official source lookup, historical population analysis, optional projections and traceable evidence |
| Analyse municipal finances from its name or code | `municipal-framework finance` | Official municipality and MONITOR entity resolution, historical revenue, expenditure, debt and investment indicators, descriptive peer comparisons, provenance and validation |
| Calculate municipal tax-sharing (RUD) shares | `municipal-framework rud` | Versioned legal parameters, official published-share validation, statutory shares, statutory gross-revenue model versus observed revenue, marginal population effects and Czech report |
| Assess conditional fiscal implications of demographic scenarios | `municipal-framework fiscal` | Verified dependency reuse, full RUD share recalculation per projected population, constant-population baseline, annual and cumulative differences, separated demographic/legislative/macroeconomic sensitivities and Czech report |
| Analyse historical housing and residential development | `municipal-framework housing` | MOS/BVZ residential construction, Census 2021 housing stock, households, building age, infrastructure, integrated SLDB 2011/RSO06 historical comparisons and normalized municipal peers |
| Model conditional housing demand and development scenarios | `municipal-framework housing-demand` | Conditional household/occupied-dwelling scenarios, construction requirements, replacement/activation, migration-capacity diagnostics, population targets and sensitivities from validated demography and housing runs |
| Analyse existing municipal land and settlement structure | `municipal-framework spatial` | Official RÚIAN, cadastral, VFR and ÚHDP acquisition; territory, cadastral districts, ZSJ/parts, parcels (original-inventory cross-district conflict quarantine, raw-versus-accepted completeness), registered land categories, building attributes/footprints and objective residential density with validated GeoParquet/GeoJSON layers, evidence, validation and Czech report |
| Analyse residential development capacity and demand comparison | `municipal-framework spatial-capacity` | Effective-plan residential opportunity classification with preserved eligibility/conflicts and area-specific coverage, unique building-ID and overlap allocation, applicable-constraint gating, explicit stock-flow capacity with partial-stock bounds, opportunity coverage, verified conditions versus readiness unknowns, time-matched compatible dwelling-unit demand comparison with prorated linear schedule and separate gross/net/loss concepts, GeoParquet/GeoJSON, evidence, validation and Czech report |
| Analyse land-use plans and spatial development constraints | `municipal-framework spatial-planning` (aliases `spatial-plans`, `spatial-constraints`) | NGÚP plan-document metadata with conflict/supersession resolution, documented local plan/regulation/constraint adapters, official VÚV flood/water, RÚIAN BPEJ classification by as-of date, AOPK nature and phase 8A forest-land overlays, fail-closed constraint coverage policy and descriptor-level intersections with dissolved combined coverage, GeoParquet/GeoJSON, validation, evidence and Czech report |
| Compose cross-domain municipal analysis | `municipal-framework compose` (alias `cross-domain`) | Any subset or all of demography, finance, RUD, housing, fiscal, housing-demand, spatial, spatial-planning and spatial-capacity domains (contract `2.1.0`) with automatic dependency acquisition/reuse, spatial options and exact local adapter inventory propagation, dependency consumption-contract validation, cross-domain consistency checks, fail-closed spatial/planning/capacity consumer and effective-horizon comparison gating, preserved geospatial artifact metadata, consolidated evidence/source lineage, scenario linkage with evidence IDs and Czech report |
| Reproduce an existing analysis | `municipal-framework analyse` | Pinned input profile, peer comparisons and conditional population projections |
| Present an analysis for review | `municipal-framework compose ...` + `publish-composition` (or `publish` for a prepared profile; `publish-demography` is a deprecated compatibility path for older runs) | Local static review site with a responsive legible Czech layout, horizon-clipped scenario charts/data with exact non-script tables, verified scenario catalogues and glossary, print edition, verified maps, claim/finding and distribution-rights registers, evidence downloads and optional separate AI interpretation |
| Review source documents | `municipal-framework audit-extract` or `audit-compare` | Statements or passage matches with source locations for independent verification |
| Build a wider municipal study or strategy | Python modules and agent skills | Reusable calculations for housing, finance and spatial capacity, plus checks for strategy and implementation registers |

Demography and historical municipal finance are autonomous analytical workflows. Strategy and document review can start independently. Wider municipal studies still require domain-specific preparation.

## Design principles

- **Agent-first:** users describe analytical questions rather than manually assembling data pipelines.
- **Deterministic calculations:** quantitative results are produced by testable code, not generated by language models.
- **Evidence-based analysis:** source provenance, assumptions, data limitations and methodological risks are explicitly documented.
- **Reproducibility:** pinned inputs, content-addressed caching and offline execution support independent verification.
- **AI-assisted interpretation:** agents explain results and evaluate evidence without replacing deterministic calculations.
- **Human oversight:** analytical outputs and AI interpretations remain distinguishable, with explicit review and publication approval.
- **Model independence:** the analytical core can run without an AI agent or a specific LLM provider.

## Command-line usage

The framework can also be used directly, without an AI agent.

Use Python 3.12–3.14. Run these commands from the framework checkout to install the toolkit in a virtual environment on macOS or Linux.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install .

# Choose a separate municipality workspace.
mkdir -p ~/municipal-analysis/telc
cd ~/municipal-analysis/telc

municipal-framework demography Telč --to 2040 --out runs/telc
municipal-framework compose Telč --domains demography --to 2040 --runs-root runs --out runs/composition-telc
municipal-framework publish-composition runs/composition-telc --out site/telc
```

Open `site/telc/index.html` for a local Czech review website. No prepared profile
or network access is needed for publication. For a validated cross-domain composition
run use `municipal-framework publish-composition runs/composition --out site/composition`;
see the [publication workflow](docs/workflow.md#publish-a-composition-review-candidate).
The agent can also include its separate AI interpretation; external release remains
subject to human approval.

Optional dependencies:

| Extra | Purpose |
| --- | --- |
| `".[audit]"` | PDF extraction |
| `".[economy]"` | Legacy Excel support |
| `".[spatial]"` | Geospatial tools and the autonomous `spatial` command |

Install extras using the same `python -m pip install` command. The base installation covers demographic analysis and the review site.

Run from the municipality workspace so that the source cache and outputs stay outside the framework checkout.

The run writes a checkpoint to the requested directory and retains the data in a local content-addressed cache.

Additional options include:

- `--from 2016` for a shorter historical window.
- `--offline` for a replay of verified cached inputs.
- `--backtest` for held-out historical checks of population projections.

Use the [profile guide](docs/workflow.md) for exact reproduction of an existing profile.

## Documentation

- [Autonomous demography](docs/autonomous-demography.md) — execution contract, validation and remaining limitations.
- [Autonomous municipal finance](docs/autonomous-finance.md) — MONITOR-based execution contract, validation and remaining limitations.
- [Autonomous RUD calculations](docs/autonomous-rud.md) — versioned legislative parameters, statutory shares, statutory gross-revenue model versus observed revenue, tax-base scope verification, marginal effects and validation.
- [Autonomous historical housing](docs/autonomous-housing.md) — residential construction, Census 2021 and SLDB 2011 housing and building characteristics, official 2025 BVZ completions, historical comparisons, normalized peer benchmarks and validation safeguards.
- [Autonomous land-use plans and spatial constraints](docs/autonomous-planning.md) — NGÚP plan-document metadata, documented local plan/regulation/constraint adapters, official flood/soil/nature/water/forest overlays, legal-status separation, unavailable-versus-verified-absence semantics, dissolved constraint coverage, outputs and reproducibility.
- [Autonomous spatial structure](docs/autonomous-spatial.md) — official RÚIAN/cadastral/VFR/ÚHDP discovery and caching, existing territory/settlement/parcel/land-category/building-structure analysis, geometry validation, density definitions, outputs and reproducibility.
- [Conditional housing demand scenarios](docs/autonomous-housing-demand.md) — validated-baseline household/dwelling scenarios, construction requirements, replacement/activation, migration-capacity diagnostics, population targets, sensitivities and validation safeguards.
- [Conditional fiscal implications of demographic scenarios](docs/autonomous-fiscal.md) — dependency reuse, full RUD recalculation, assumptions, baseline, sensitivities, validation and limitations.
- [Composable cross-domain analysis](docs/autonomous-composition.md) — domain composition, dependency closure and overrides, nested-run exclusion, cross-domain consistency, partial failure, consolidated evidence/source lineage and reproducibility.
- [Workflow guide](docs/workflow.md) — available commands, input formats, outputs and reproducibility.
- [Project architecture](docs/architecture.md) — source tree, component architecture and verification procedures.
- [Agent skills](docs/skills.md) — analytical procedures and installation for Codex or Claude Code.
- [Component status](docs/extraction-status.md) — extraction from the original Litovel project, portability checks and remaining development work.

## Licences

Software is AGPL-3.0-only. Original documentation, methodology and textual skills are CC BY-SA 4.0.

Third-party dependencies and independently acquired inputs retain their own terms.

See [component rights](LICENSES/COMPONENTS.md) and [third-party notices](THIRD-PARTY-NOTICES.md).