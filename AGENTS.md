# Municipal Development Framework

The framework answers questions about Czech municipalities from official public data. Skills
have one canonical copy under `.agents/skills`; see [docs/skills.md](docs/skills.md) for
installation. Shared rules on evidence, rights and checkpoints are in `.agents/shared`.

## Changing the framework

Before you add, change, move or review code, tests or page templates of this framework, read
[docs/development.md](docs/development.md). It sets one responsibility per module, small
files and functions, and the checks that prove a move changed no result.

## Answering a question about a municipality

Read the [municipal-analysis](.agents/skills/municipal-analysis/SKILL.md) skill and the
reference of the domain, then carry the analysis through to a local, source-linked result in
the current turn. The references hold the rules of each domain; follow them exactly.

| Question about | Command | Read first |
| --- | --- | --- |
| Population, projections | `demography` | [demography](.agents/skills/municipal-analysis/references/autonomous-demography.md) |
| Budget, debt, investment | `finance` | [finance](.agents/skills/municipal-analysis/references/autonomous-finance.md) |
| Tax-sharing revenue (RUD) | `rud` | [rud](.agents/skills/municipal-analysis/references/autonomous-rud.md) |
| Fiscal effects of demographic scenarios | `fiscal` | [fiscal](.agents/skills/municipal-analysis/references/autonomous-fiscal.md) |
| Housing stock and construction so far | `housing` | [housing](.agents/skills/municipal-analysis/references/autonomous-housing.md) |
| Future housing demand, residential development scenarios | `housing-demand` | [housing-demand](.agents/skills/municipal-analysis/references/autonomous-housing-demand.md) |
| Territory, parcels, land categories, buildings, density | `spatial` | [spatial](.agents/skills/municipal-analysis/references/autonomous-spatial.md) |
| Land-use plans, development areas, regulations, constraints | `spatial-planning` | [planning](.agents/skills/municipal-analysis/references/autonomous-planning.md) |
| Residential development capacity, comparison with demand | `spatial-capacity` | [spatial-capacity](.agents/skills/municipal-analysis/references/autonomous-spatial-capacity.md) |
| Schools, doctors, pharmacies and distance to them | `services` | [local-context](.agents/skills/municipal-analysis/references/autonomous-local-context.md#services) |
| Commuting to work and school | `commuting` | [local-context](.agents/skills/municipal-analysis/references/autonomous-local-context.md#commuting) |
| Bus and train connections | `transport` | [local-context](.agents/skills/municipal-analysis/references/autonomous-local-context.md#transport) |
| Growth against similar municipalities | `population-peers` | [local-context](.agents/skills/municipal-analysis/references/autonomous-local-context.md#population-peers) |
| Municipal waste, sorting and its costs | `waste` | [local-context](.agents/skills/municipal-analysis/references/autonomous-local-context.md#waste) |
| Several of these at once, or a composed analysis | `compose` | [composition](.agents/skills/municipal-analysis/references/autonomous-composition.md) |

For a web presentation read
[municipal-publication](.agents/skills/municipal-publication/SKILL.md). Build it with
`compose` and `publish-composition`; `publish-demography` is deprecated. To check evidence or
audit a strategy read
[municipal-evidence-review](.agents/skills/municipal-evidence-review/SKILL.md).

For PDF-backed planning assertions, follow the shared
[regulation citation review procedure](.agents/shared/regulation-citation-review.md).
Continue the autonomous workflow and report affected capacity and open questions.

The rules for every domain are in the skill. Two of them also apply when you change this
repository:

- Sources, findings, legal decisions and narratives of a municipality stay in its own
  workspace, never here.
- External publication or deployment requires explicit authorization.
