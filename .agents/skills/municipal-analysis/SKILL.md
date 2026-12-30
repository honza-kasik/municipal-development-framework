---
name: municipal-analysis
description: Analyse Czech municipalities from a natural-language request, obtain and validate public demographic, finance, RUD, housing, spatial, services, commuting, transport, waste and composed cross-domain evidence, run conditional projections and scenarios, reproduce pinned profiles, or develop a strategy from validated evidence.
metadata:
  version: "1.17.0"
---

# Municipal analysis and strategic planning

Pick the task explicitly. Analysis builds the evidence. Strategy evaluates choices using a
given evidence baseline; it can start without running analysis again. Neither requires an
official-strategy audit or a publication.

## Domains

| Question about | Command | Read first |
| --- | --- | --- |
| Population, projections | `demography` | [demography](references/autonomous-demography.md) |
| Budget, debt, investment | `finance` | [finance](references/autonomous-finance.md) |
| Tax-sharing revenue (RUD) | `rud` | [rud](references/autonomous-rud.md) |
| Fiscal effects of demographic scenarios | `fiscal` | [fiscal](references/autonomous-fiscal.md) |
| Housing stock and construction so far | `housing` | [housing](references/autonomous-housing.md) |
| Future housing demand, residential development scenarios | `housing-demand` | [housing-demand](references/autonomous-housing-demand.md) |
| Territory, parcels, land categories, buildings, density | `spatial` | [spatial](references/autonomous-spatial.md) |
| Land-use plans, development areas, regulations, constraints | `spatial-planning` | [planning](references/autonomous-planning.md) |
| Residential development capacity, comparison with demand | `spatial-capacity` | [spatial-capacity](references/autonomous-spatial-capacity.md) |
| Schools, doctors, pharmacies and distance to them | `services` | [local-context](references/autonomous-local-context.md#services) |
| Commuting to work and school | `commuting` | [local-context](references/autonomous-local-context.md#commuting) |
| Bus and train connections | `transport` | [local-context](references/autonomous-local-context.md#transport) |
| Growth against similar municipalities | `population-peers` | [local-context](references/autonomous-local-context.md#population-peers) |
| Municipal waste, sorting and its costs | `waste` | [local-context](references/autonomous-local-context.md#waste) |
| Several of these at once, or a composed analysis | `compose` | [composition](references/autonomous-composition.md) |

## Rules for every domain

- **Workspace:** run the CLI from a separate municipality workspace, also when you start in
  the framework checkout. Sources, findings, legal decisions and narratives of a municipality stay
  there.
- **Autonomy:** translate the question into a municipality name or code, years and options.
  Set up the Python environment and build missing dependencies yourself. Verify an ambiguous
  place against official codes and districts, and use the available context before you ask the
  user.
- **Validation first:** read the checkpoint, validation and evidence before you use a result.
  Never use rejected or unavailable values.
- **Missing is not zero:** keep missing, unavailable, bounded and observed zero values
  distinct. Keep observed, reconstructed and conditional values distinct.
- **Partial results:** when a source or a scenario is unavailable, preserve the rest and name
  what is missing.
- **No causal claims:** peers, correlations and linked scenarios are context. A conditional
  scenario is not a forecast.
- **Separate records:** keep deterministic outputs, the interpretation by an agent and human
  approval apart. Write the interpretation as a separate file that answers the question.
- **Scope:** a domain run produces no strategic recommendation, feasibility claim or website.
- **Publication:** external publication or deployment requires explicit authorization.
- **Report** the workflows and checks you actually executed.

## Execute the analysis

1. Pick the domain in the table above and read its reference before you run anything. For
   PDF-backed planning assertions also follow the
   [citation review procedure](../../shared/regulation-citation-review.md) and use
   municipal-evidence-review for independent scrutiny. Continue without waiting for human
   decisions and disclose any affected conditional or withheld outputs.
2. From a separate municipality workspace, run
   `municipal-framework <command> <name-or-code>`. Install the package in an isolated
   environment if needed. Use the official municipality name or code, the district when the
   name is ambiguous, and the requested years or horizon. Build missing dependencies with the
   standard commands as the reference describes. Do not ask the user to prepare inputs or run
   commands. Let the engine acquire, validate and pin inputs.
3. Before you use any result, open the checkpoint and `validation.json` and go through every
   check in the domain reference. Then confirm for every domain:
   - the municipality, period and requested scope are the ones the user asked for;
   - rejected, unavailable, limited and bounded values are identified, with their reasons;
   - every value you will quote has a usable finding with a resolvable source;
   - dependencies come from validated runs of the same municipality and a compatible period.

   Distinguish forecast error from deterministic replay and use the rolling-origin backtest
   when model accuracy is in scope. Retry recoverable outages and preserve usable results. Ask
   the user only when genuine ambiguity or a material unavailable private input requires them.
4. Interpret the results separately from deterministic outputs. Cite evidence IDs,
   explain reasonable competing interpretations and report the published source limits.
5. If a web presentation is requested, follow municipal-publication and build a local review
   site from a validated composition run. Keep it unauthorized; do not deploy, approve or
   externally publish it.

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
