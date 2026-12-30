# From a question to a local demographic assessment

For “Analyse the population of Telč and project it to 2040”, resolve the place and
run `municipal-framework demography Telč --to 2040 --out runs/telc` from the municipality’s
separate workspace. An observation-only
question omits `--to`. Choose `--from` and `--through` when the user requests explicit
years. If official names repeat, use the district from context or disambiguate from
the listed official candidates. Never silently substitute a municipal part for a municipality.

Keep the per-source CAS cache between related tasks. Run the same command after an
interruption. Use `--offline` to verify or replay from pinned bytes and `--refresh` only
when examining a newer official vintage. The first projection can require several
gigabytes of national source tables. Store the cache outside a public release or Git export.

Read `checkpoint.json`, then open the run directory it identifies. The source manifest
records the actual retrieval date, URLs, transformations implied by source selectors and
the identity of the source bytes. Examine `validation.json` before using `annual.csv` or
`projection.csv`. Explain the stock-flow residual, any territory/census breaks, inferred
age profiles and unavailable migration detail. Use `scenario_parameters.json` to explain
what changes across scenarios. Compare recent and long migration windows and distinguish a
same-year stress case from a constructed extreme outside observation. Read the jump-off
screen, compare the age profile sensitivity and flag incomplete reference periods and proxies.
Use `--backtest` for held-out historical periods and distinguish current-vintage retrospective
accuracy from replay. For a sustained change in calibration, validate across multiple
municipalities before making a default selection.

For an unusual source, verify the provider's metadata and definition before extending
a data adapter or supplementing with separate evidence. Preserve unknown values. Keep a
verified observation-only assessment if the projection is blocked. Avoid causal claims
about individual migration, unsupported peer claims and probabilities for scenario ranges.

Write an interpretation in the user's language outside the engine-owned result directory.
Cite evidence IDs and selectors for exact figures, distinguish observed, reconstructed,
conditional and interpretative statements, and state what could change the conclusion.
Record the issuing agent, any human interventions and publication approval state.
If the user requests a web presentation, use the municipal-publication skill. Prefer a
demography-only composition run (`municipal-framework compose <municipality> --domains
demography ... --out COMPOSITION_RUN`) followed by
`municipal-framework publish-composition COMPOSITION_RUN --out SITE --interpretation FILE
--ai-tool NAME`; `publish-demography RUN --out SITE` is a deprecated compatibility path
for existing runs. Use the actual run directory, separate narrative and agent name.
Verify the candidate. Human approval and any external publication remain separate steps.

## Rules that always apply

- Check the population balance and the scenario assumptions before you interpret a
  projection.
- Check the age reconstruction, the deviation of the first projected births and deaths from
  the observed ones, and the migration regimes.
- A prepared profile or a supplied data file is optional. For a pinned historical profile
  use the `analyse` workflow and keep its original numerical behaviour.
