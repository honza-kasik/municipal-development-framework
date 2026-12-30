# From a question to a local municipal tax-sharing (RUD) result

For a question such as “Calculate the RUD shares for Mohelnice in 2024 and 2025 and
explain the effect of population change”, resolve the official municipality and run
`municipal-framework rud Mohelnice --district Šumperk --from 2024 --through 2025 --out runs/mohelnice-rud`
from a separate municipality workspace. Use `--as-of YYYY-MM-DD` for the statutory
cut-off (default today; cannot be future), the shared cache `.municipal-cache/cz-finance`
(or a verified workspace cache), `--offline` for verified replay and `--refresh` only for
new official vintages. `--from` defaults to 2024; `--through` defaults to the last complete
calendar year. Calculations use only exact legal validity periods with verified decree and
Act sources; unsupported periods are reported, never extrapolated. A current calendar year
may be calculated for statutory shares, but its financial observations are not final.

Read `checkpoint.json`, then the result directory it names. `complete` and
`complete_with_limitations` are reusable; `validation_failed` and `no_usable_rud_period`
are not successful results and the CLI exits non-zero. Examine `validation.json` before
using `periods.csv`, `model_basis.csv`, `marginals.csv`, `observed_annual.csv`,
`observed_tax_items.csv`, `evidence.json` or `report.md`:

- Confirm processed/rejected periods, exact validity dates, configured versus processed
  coverage, unverified gaps and as-of incomplete years. Verify decree metadata, annex
  allocation year, reference dates, total share, termination/repeal evidence and the
  pinned Act version (`act_validation`): curated weights/rates/cap are checked against
  text extracted from the Act. Missing or invalid termination/Act evidence must not count
  as verified coverage.
- Confirm every annex input was validated (finite nonnegative, integral population and
  employees, required fields, unique codes, 10 ha/resident cap) and published shares
  reconcile for all annex municipalities and the focus. Do not accept an over-cap counted
  area or silently treat counted area as raw cadastral area.
- Distinguish statutory shares, model revenue and observed revenue. The model uses the
  authoritative Financial Administration statutory gross-revenue workbook by statutory
  category and the Act rate for each calendar year (25.84 % 2023, 24.92 % 2024, 24.16 %
  2025, 25.93 % 2026), plus a separate 1.5 % employment pool. Verify
  `tax_base_comparison.csv` and validation: the legacy collection workbook is compared
  against the statutory gross base; VAT scope difference (~0.08 %), invariant DPPO +
  withholding reclassification and exclusion of hazard taxes from the Act §4(1) main pool
  must be documented and resolved, otherwise validation fails as `unresolved_mismatch`.
  Annual national bases are prorated to partial periods by calendar days as an explicitly
  labelled approximation; never use the old aggregate municipal transfer proxy. The
  statutory workbook's 2026 series is incomplete, so final 2026 model remains unavailable
  (`incomplete_national_tax_collections_year_not_final`). Empty or partial comparison
  coverage is never labelled resolved; monetary findings require every model base year
  to be covered, while share-only findings remain usable when monetary findings are
  rejected. Do not treat modelled amounts as an entitlement, binding budget calculation or
  fiscal forecast.
- Check cadastral baseline validation. For cap-binding municipalities counterfactuals use
  validated official RSO03A raw area; where unavailable/uncertain, results are bounded
  (`uncertain_raw_area`) and not exact. Non-binding caps remain exact. Report declared
  vintage discrepancies (e.g. `145/2026`) as limitations. Source-vintage differences
  (`264/2023`) limit affected inference.
- Observed MONITOR shared items 1111/1112/1113/1121/1211 and total tax 4010 come only
  through validated shared finance ingestion. Missing rows, null contributing lines and
  observed zeros are distinct; duplicate/ambiguous summaries are rejected per field;
  independently usable fields remain with clear limitations. Check both
  `observed_shared_tax_revenue_status` and `observed_total_tax_revenue_status` plus
  reasons in validation; never present incomplete current-year MONITOR data as final.
- Evidence findings have `direct_source_ids`, `legal_validation_source_ids` and
  `monetary_source_ids`, and statuses `validated`, `validated_with_limitations` or
  `rejected`. Share-only findings have no monetary dependency and remain usable without a
  tax base; monetary findings require `fa_statutory_gross_revenue` and validated legal sources.
  Ignore rejected findings; on failed terminal validation all findings are rejected.

Write the interpretation in the user's language outside the result directory, citing
`RUD-*` evidence and source IDs and separating statutory, modelled and observed values.
State assumptions, bounds/uncertainty, limits and unavailable inputs. Do not perform
long-term fiscal projections, RUD policy scenarios, causal claims or web publication from
a RUD run; conditional demographic fiscal implications use the separate
[autonomous fiscal-scenario procedure](autonomous-fiscal.md).
Keep municipality-specific findings and narratives in the municipality workspace and
leave publication approval `pending`.

## Rules that always apply

- Never apply current legislation or the parameters of another period backwards, and never
  invent a missing parameter.
- Confirm that the ČSÚ opening population and cadastral area match the annex baselines.
- The share depends on the progressive and city population coefficients, on counted area up
  to 10 ha per resident and on school criteria. Account for all of them.
