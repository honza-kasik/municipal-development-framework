# Municipal Development Framework

[![CI](https://github.com/honza-kasik/municipal-development-framework/actions/workflows/ci.yml/badge.svg)](https://github.com/honza-kasik/municipal-development-framework/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/honza-kasik/municipal-development-framework)](https://github.com/honza-kasik/municipal-development-framework/releases/latest)
![Python 3.12–3.14](https://img.shields.io/badge/python-3.12%E2%80%933.14-blue)
![Licence: AGPL-3.0](https://img.shields.io/badge/licence-AGPL--3.0-green)

[Česky](docs/README.cs.md)

**Evidence-based analysis of Czech municipalities from a plain question to a published,
source-linked website.**

Ask an AI agent something like *"How will the population of Telč change by 2040, and what
does it mean for housing and the town budget?"*. The framework finds the official public
data, validates it, runs deterministic and tested calculations, and builds a static website
where every number links back to its source.

**Live example:** [Litovel 2040](https://litovle.cz/data/), a complete outlook for a
town of 9,400 people, generated with this framework (in Czech).

<p align="center">
  <a href="https://litovle.cz/data/"><img src="docs/images/litovel-overview.jpg" alt="Litovel 2040 overview: observed population and conditional scenarios to 2040" width="49%"></a>
  <a href="https://litovle.cz/data/mapy.html"><img src="docs/images/litovel-map.jpg" alt="Offline map of the land-use plan with areas assessed for residential development" width="49%"></a>
</p>

## Why

Understanding how a municipality is changing shouldn't take a proprietary analytics platform
or a consultancy contract. The data is public: population registers, municipal budgets,
tax-sharing rules, censuses, the cadastre and land-use plans. What's missing is a way to
combine it correctly and show the result so that anyone can check it.

This framework is meant for citizens, elected representatives, journalists, researchers
and municipal offices. Language models orchestrate and explain. **They never produce the
numbers.**

## What it answers

Thirteen analytical domains, each an autonomous workflow that acquires and validates its own
data:

| Domain | Question it answers | Command |
| --- | --- | --- |
| Demography | How has the population changed, who moves in and out, and what are plausible scenarios to a horizon year? | `demography` |
| Municipal finance | What does the municipality collect and spend, on which services, and how does it compare with similar municipalities? | `finance` |
| Tax sharing (RUD) | What share of national tax revenue does the municipality receive under the law in force, and why? | `rud` |
| Fiscal scenarios | How would tax-sharing revenue change under each demographic scenario? | `fiscal` |
| Housing | How much has been built, what is the housing stock like, and who lives in it? | `housing` |
| Housing need | How many occupied dwellings would each scenario require, and how much construction? | `housing-demand` |
| Spatial structure | How is the territory divided, what is registered on it, and how dense is it? | `spatial` |
| Land-use plans | Which areas does the effective plan designate, and which flood, nature, soil and water constraints apply? | `spatial-planning` |
| Development capacity | How many dwellings could the designated areas hold, under explicit assumptions, compared with the scenario need? | `spatial-capacity` |
| Basic services | Where are the registered schools, doctors and pharmacies, and how far is the nearest one from each part of the municipality? | `services` |
| Commuting | Where do residents commute to work and school, and who commutes in? | `commuting` |
| Public transport | How many bus and train connections run from the municipality and each part to nearby towns, and when? | `transport` |
| Similar municipalities | Does the population grow or shrink faster than in similar-sized municipalities nearby? | `population-peers` |
| Waste | How much waste is produced and separated, what does it cost the municipality and how do similar ones compare? | `waste` |

`compose` combines any subset of domains into one consistent analysis.
`publish-composition` turns that analysis into a website.

## How it works

```mermaid
flowchart LR
    Q["Question in<br/>natural language"] --> A["AI agent<br/>(Codex, Claude Code)"]
    A --> W["Domain workflows<br/>acquire · validate · calculate"]
    S[("Official sources<br/>ČSÚ · MONITOR · ČÚZK<br/>NGÚP · VÚV · AOPK")] --> W
    W --> C["Composition<br/>consistency checks<br/>evidence gating"]
    C --> P["Static website<br/>charts · maps · exact tables"]
    C --> I["Separate AI<br/>interpretation"]
    P --> H["Human review<br/>and approval"]
    I --> H
```

- **Deterministic core:** every figure comes from tested Python code with pinned inputs. The
  agent picks the workflow and interprets the results. It does not calculate.
- **Evidence for every number:** each published value has a finding ID, a source and a
  consumption status. The publisher refuses to build a page if a displayed value differs
  from its evidence.
- **Fail-closed:** rejected, unavailable or contradictory inputs are never replaced by
  zero or a guess. They stay visibly unavailable, and dependent results are withheld.
- **Scenarios, not forecasts:** projections are labelled as conditional on stated
  assumptions. Households, occupied dwellings, registered dwellings and residents are
  never mixed up.
- **Reproducible:** content-addressed source cache, offline replay, analytical identity
  kept separate from execution metadata, and tamper detection on reused checkpoints.
- **Accessible output:** the website works offline and without JavaScript. Every chart
  has an exact-value table, and rendering is checked in a real browser at mobile, tablet
  and desktop widths.
- **Human in charge:** deterministic results, AI narrative and human approval are kept as
  separate records. External publication requires explicit approval.

## Quick start with an agent

Clone the repository and open [Codex](https://openai.com/codex/) or
[Claude Code](https://claude.com/claude-code) in the checkout. Then ask:

> Analyse how the population of Telč has changed and project it to 2040. Explain the
> results, cite the sources and describe the assumptions.

The agent sets up the environment, runs the workflows in a separate workspace, checks the
validation and evidence, and answers with a source-linked interpretation. You don't need
to prepare any data. The analytical procedures live in [agent skills](docs/skills.md),
which you can also install into other projects.

The framework is free. A commercial AI agent may have its own subscription or usage
costs.

## Command-line usage

Every workflow also runs without an AI agent. Requires Python 3.12–3.14.

```sh
git clone https://github.com/honza-kasik/municipal-development-framework.git
cd municipal-development-framework
python3.12 -m venv .venv && . .venv/bin/activate
python -m pip install ".[spatial]"

# Work in a separate municipality workspace.
mkdir -p ~/municipal-analysis/telc && cd ~/municipal-analysis/telc

municipal-framework compose Telč --domains all --to 2040 --runs-root runs --out runs/composition
municipal-framework publish-composition runs/composition --out site/telc
# then open site/telc/index.html in a browser
```

`compose` acquires the missing domain runs itself and reuses compatible existing ones.
Single domains run directly, for example `municipal-framework demography Telč --to 2040`.
Add `--offline` to replay verified cached inputs. Land-use plans that are not published in
machine-readable form are read through documented local adapters (`--plan-data`,
`--regulations`). Without an adapter, plan-dependent results are reported as unavailable
and the other domains are still published. See the [workflow guide](docs/workflow.md) for all options.

| Optional extra | Purpose |
| --- | --- |
| `".[spatial]"` | Geospatial domains (spatial structure, land-use plans, capacity) and maps |
| `".[audit]"` | PDF extraction for document audits |
| `".[economy]"` | Legacy Excel support |

## Quality

- Around 440 automated tests run in CI on every change, including terminal-failure gating,
  tamper detection and offline replay.
- Every generated website passes 13 publication checks before it is written. For the
  Litovel site that means about 5,000 displayed numbers checked against their evidence.
  The checks also cover that no unavailable value leaks into a page, that scenario data
  is clipped to the effective horizon, that map layers are valid, that links and offline
  assets resolve, that reader text is plain, and that no private execution metadata is
  included.
- New publication features are checked in a rendered browser with JavaScript enabled and
  disabled before release.

## Status and roadmap

The thirteen domains above work end to end on real municipalities. Litovel is the reference
case. Planned or open:

- international migration counts
- strategy work built on the evidence base, with explicit value choices and a
  "no intervention" option

The framework doesn't model housing prices or affordability. It doesn't assess land
ownership, infrastructure capacity or the economic feasibility of development, and it
gives no strategic recommendations. These limits are deliberate and stated on every
generated site.

## Documentation

- [Workflow guide](docs/workflow.md): commands, inputs, outputs, publication
- [Architecture](docs/architecture.md): source tree, components, verification
- [Releasing](docs/releasing.md): versioning and release procedure
- [Agent skills](docs/skills.md): procedures for Codex and Claude Code
- Domain contracts:
  - [demography](docs/autonomous-demography.md)
  - [finance](docs/autonomous-finance.md)
  - [RUD](docs/autonomous-rud.md)
  - [fiscal scenarios](docs/autonomous-fiscal.md)
  - [housing](docs/autonomous-housing.md)
  - [housing need](docs/autonomous-housing-demand.md)
  - [spatial structure](docs/autonomous-spatial.md)
  - [land-use plans](docs/autonomous-planning.md)
  - [development capacity](docs/autonomous-spatial-capacity.md)
  - [basic services](docs/autonomous-services.md)
  - [commuting](docs/autonomous-commuting.md)
  - [public transport](docs/autonomous-transport.md)
  - [similar municipalities](docs/autonomous-population-peers.md)
  - [municipal waste](docs/autonomous-waste.md)
  - [composition](docs/autonomous-composition.md)
- [Charts](docs/charts.md): shared palette, components and chart inventory
- [Component status](docs/extraction-status.md): extraction from the original Litovel
  project

## Contributing

Bug reports, data-source corrections and questions are welcome as
[GitHub issues](https://github.com/honza-kasik/municipal-development-framework/issues).
If a published number looks wrong, include the page address and section. Each generated
site has a claim register (`claim-register.csv`) that links every displayed number to its
evidence.

## Licence

Software is AGPL-3.0-only. Original documentation, methodology and agent skills are
CC BY-SA 4.0. Third-party dependencies and acquired data keep their own terms. See
[component rights](LICENSES/COMPONENTS.md) and [third-party notices](THIRD-PARTY-NOTICES.md).
