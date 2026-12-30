# Autonomous residential development capacity and demand comparison (phase 8C)

`municipal-framework spatial-capacity` is a standalone conditional residential
development capacity workflow built on validated phase 8A `spatial`, phase 8B
`spatial-planning` and (optionally) housing-demand runs. It reuses validated
geometry, plan/regulation/constraint outputs, dependency contracts, evidence,
checkpoint and reproducibility infrastructure. It does not acquire a parallel spatial
source family, implement a parallel geometry engine, or implement web publication,
strategic recommendations or investment feasibility. Composition integration is
provided by the existing `compose` workflow.

## Running

Run from a separate municipality workspace. Explicit validated dependency paths may be
supplied; otherwise validated runs are discovered under `--runs-root`:

```sh
municipal-framework spatial-capacity Litovel \
  --spatial-run runs/spatial \
  --planning-run runs/spatial-planning \
  --housing-demand-run runs/housing-demand \
  --out runs/spatial-capacity \
  --offline
```

`--spatial-run` is optional when exactly one validated spatial run matches the
planning run's upstream fingerprint; `--planning-run` may be discovered when
unambiguous; `--housing-demand-run` is optional (capacity still runs and demand
comparison is explicitly unavailable). `--assumptions FILE` accepts an explicit
versioned scenario JSON:

```json
{"scenario_version": "1.0.1", "scenarios": {
  "low": {"dwelling_density_per_net_residential_ha": 12, "residential_share_of_available_land": 0.65,
          "public_space_infrastructure_deduction_share": 0.30, "constraint_overlay_deduction_share": 0.50,
          "realization_rate_within_horizon": 0.25, "delivery_period_years": 20, "residents_per_additional_dwelling": 2.1},
  "central": {"...": "..."}, "high": {"...": "..."}}}
```

The built-in scenarios are versioned (`1.0.0` until overridden) and must define
exactly `low`, `central`, `high` with finite bounded values in the documented
monotone order. Capacity output and analytical contracts are `1.1.0` (the remediation
changes stock-flow, coverage, temporal comparison and area-specific condition
semantics and adds `opportunity_coverage.csv`). No density, height, floor-area or
plot-size value is treated as a statutory limit.

## Dependencies

- Phase 8A spatial run: validated checkpoint/inventory/analytical hashes, supported
  output contract `1.2.0`, municipality identity, validated parcels, building points
  and mapped footprints, and observed phase 8A residential density context.
- Phase 8B spatial-planning run: output and analytical contract `1.1.0`, validated
  file inventory, resolved effective/draft/superseded plan documents, effective plan
  inventory, exact linked regulations (including versioned source-pinned local
  regulation adapters), constraint coverage and validated geospatial layers. Its
  recorded upstream spatial fingerprint must match the selected phase 8A run.
- Housing-demand run (optional): validated dependency contract `1.0.0`, municipality
  identity, `horizon_summary.csv` and standard annual `construction_requirements.csv`
  rows. A missing or incompatible run yields unavailable/incompatible comparisons,
  never zero or whole-horizon time-matched claims.

All dependency run paths, execution metadata and invocation data stay in
`execution.json`; analytical identity uses dependency analytical fingerprints, exact
analytical file hashes, contracts, scenario definitions, code/runtime hashes and
local assumptions SHA-256 (never local path or execution timestamps).

## Residential development inventory and eligibility

Only effective, analysis-included plan areas from the validated spatial-planning run
can contribute capacity. Original `plan_id`, `area_id`/`area_original_id`, functional
use, area type and sources are preserved. Upstream resolved and original declared
residential eligibility statuses/values are preserved separately
(`upstream_resolved_residential_*`, `declared_residential_*`,
`residential_eligibility_evidence_status`). Upstream conflicts, rejections,
non-definitive statuses and limited-only regulation evidence are never promoted to
capacity; an explicit declared-versus-upstream conflict is also preserved and
quarantined as unknown. Capacity targets require verified 8B eligibility and verified
development or redevelopment designation, including for mixed-use areas.
Unknown-stage mixed-use is classified `mixed_use_unknown_stage` and is never treated
as development capacity.

Opportunity classification distinguishes:

- `existing_stabilized_residential` — existing stabilized residential areas; never
  counted as additional development capacity;
- `designated_development` — verified residential development areas;
- `redevelopment_transformation` — redevelopment/transformation areas with explicit
  stock-flow replacement/loss accounting;
- `mixed_use_residential` / verified mixed-use development or redevelopment — mixed-use
  areas with verified stage classification plus descriptive flags;
- `mixed_use_unknown_stage` — mixed-use without verified development/redevelopment
  stage; not modelled;
- `territorial_reserve` — reserves not quantified as available development;
- `unknown_residential_eligibility` — missing/unverified/conflicting/limited-only
  regulation or upstream conflict/rejection preserved as unknown;
- `conditional_restriction_not_modelled` — conditional/exception eligibility kept
  separate and not counted as general capacity;
- `not_residential_eligible`, `other_residential_designation` and
  `excluded_not_effective_plan`.

Regulations are linked only by exact plan/area identity with usable status/date
applicability. General functional rules and area-specific rules are distinguished
(`regulation_scopes`, `area_specific_regulation_status`,
`rule_conditionality_status`). Area-specific rules whose conditions/name/reference/
text reference a different area identifier are quarantined as an unresolved PDF/GIS
identifier discrepancy and never silently attached to another area. Capacity based
solely on verified general functional permission remains explicitly conditional on
unresolved, limited-evidence, unmodelled or not-supplied area-specific rules
(`conditional_on_unresolved_area_specific_rules`,
`conditional_on_limited_regulation_evidence`,
`conditional_on_unmodelled_area_specific_conditions`,
`conditional_on_unverified_area_specific_coverage`). Verified condition text is
carried with authoritative identifier, document/page and scope but is not translated
into dwelling capacity, numeric compliance or satisfaction; missing coverage is
`not_supplied_unverified`, not verified absence. Versioned source-pinned local
regulation adapters may add manually verified area-specific conditions; no generic
PDF parser or fuzzy matching is used.

Inspect `validation.json` for the citation-review queues when the planning
dependency includes PDF-backed assertions. Continue automatically. Contextual
assertions stay in the evidence record, missing source evidence goes to source repair
and material interpretation goes to a qualified reviewer. Keep estimates conditional
when the declared model supports omission of an input. Withhold affected capacity
when a required input is unresolved and preserve other areas. Apply separately
recorded decisions only when the exact review identity matches. See
[the shared citation review procedure](../../../shared/regulation-citation-review.md) for supported dispositions and reruns.

## Geometry, unique allocation and constraints

Capacity is calculated only on unique allocated geometries: capacity-relevant areas
are ordered deterministically (`plan_id`, `area_id`), overlap is subtracted from later
areas, and `overlap_excluded_area_m2`/`unique_allocated_area_m2` are recorded.
Missing effective plan geometry is distinguished from a geometry fully allocated away
by overlapping capacity areas (`unavailable_missing_effective_plan_geometry` versus
`unavailable_fully_overlapped_by_other_capacity_area`); opportunities without a
mapped building are never automatically treated as available. Every inventory row is
disclosed in `opportunity_coverage.csv` by plan status, inclusion, area type,
functional code/class, eligibility and reason, geometry/usable status,
area-specific-rule status, counts, known gross area and unique allocated area, with
partial municipal status and explicit non-modelled vs modelled coverage.

Applicable constraint coverage is derived from descriptor metadata for legally
binding and potentially limiting layers with valid numeric/absence status, complete
inventory/spatial coverage and known source date. Advisory/analytical layers cannot
establish zero deduction (`unavailable_missing_applicable_constraint_coverage`,
`advisory_only_unavailable`); missing/unknown applicable coverage yields unavailable
capacity, while partial observed applicable layers may support explicitly labelled
partial-input conditional scenarios
(`conditional_capacity_partial_inputs`,
`applicable_constraint_coverage_partial_observed_layers_only`). The dissolved
applicable constraint union is intersected on unique geometry and the explicit
scenario deduction share applies only to the non-occupied constraint-covered area so
footprint and constraint deductions are not double counted. The deduction is an
analytical assumption, not a legal determination that an overlay is an absolute
prohibition.

## Existing dwellings: unique global assignment and partial observability

Each registered building ID is assigned globally exactly once to unique eligible
geometry: strict interior `contains` wins, shared edge/vertex `covers` hits use a
documented deterministic lexicographic `(plan_id, area_id)` tie-break. Per-area
observed counts and assigned building counts reconcile independently to the global
union (`existing_dwelling_assignment_reconciliation`). Missing point geometry,
missing dwelling attributes and duplicate building IDs are counted separately and
never converted to zero. Complete existing stock requires complete point-data
coverage without those limitations; merely `point_data_status=available` yields
`partial_point_coverage_available_only`: observed counts are lower bounds, upper
bounds are unavailable, and exact replacement/additional/net metrics are withheld.
When partial existing stock blocks redevelopment stock metrics, justified bounds are
published (affected/removed lower observed upper unavailable; replacement
[lower min(gross, observed), upper gross]; additional [lower 0, upper
max(0, gross-observed)]; unreplaced loss lower max(0, observed-gross) upper
unavailable; signed net change lower unavailable upper gross-observed; resident
bounds from additional bounds), while area and gross new-build metrics are preserved.
For an area whose effective plan geometry is missing, existing stock is
`unavailable_missing_area_geometry` with null observed/lower/upper counts, assigned
count and boundary-tie-break fields (never complete zero stock with zero upper
bound).

## Capacity calculation and stock-flow accounting

For each versioned low/central/high scenario:

1. New development/mixed-use: physical mapped footprint occupation is excluded from
   gross designated area; existing dwellings in those footprints are reported
   separately, never added as new capacity. Gross new-build capacity is exact
   independently of existing-stock reporting completeness (the row carries a partial
   stock-reporting label).
2. Redevelopment/transformation uses an explicit conditional **full-replacement**
   scenario (not a demolition prediction): existing registered dwellings on the
   redevelopment site are old stock affected/removed, gross new-build capacity is
   computed on available redevelopment land (existing occupied footprint retained),
   replacement units are `min(gross, existing)`, positive additions are
   `max(0, gross - existing)`, unreplaced stock loss is `max(0, existing - gross)`,
   and signed net stock change is `gross - existing = positive additions - unreplaced
   loss`. Identities `gross - removed = signed net` and `signed net = positive
   additions - unreplaced loss` are independently checked; partial existing stock
   withholds exact replacement/additional/net metrics and publishes bounds. Positive
   additions remain nonnegative and are not confused with signed portfolio net stock
   change; gross new-build capacity, positive additions, replacement units, loss and
   signed net are distinct in totals and comparison. Unknown retention/removal stays
   conditional/bounded, never fabricated.
3. Residential share and public-space/infrastructure deduction scenario assumptions
   produce `conditional_net_residential_area_m2`; versioned density yields gross
   theoretical capacity, conditional gross capacity, replacement units and additional
   capacity; residents-per-dwelling yields resident capacity where exact additional
   capacity is available.

Missing physical occupation, unavailable applicable constraint coverage or
unavailable existing-dwelling input yields unavailable/null capacity (never zero).
Partial mapped footprints, partial applicable constraint coverage, incomplete parcel
structure, mixed source dates and partial existing stock stay conditional/limited.
Parcels without mapped buildings are never treated as automatically available land;
registered land categories remain contextual, not physical land cover or legal
constraints. No statutory density/height/floor-area/plot-size restriction is
invented. Default densities 12/20/30 are illustrative conditional assumptions;
observed phase 8A gross-grid/footprint density context is included in
`capacity_assumptions.csv` with denominator-mismatch and calibration-limit
disclosures, only for plausibility/order-of-magnitude context and never as a
calibrated transfer or statutory limit.

## Conditions, readiness and area-specific coverage

`development_conditions.csv` records verbatim verified regulatory-text references
(planning agreements, studies, sequencing, infrastructure prerequisites, spatial /
agricultural / flood / environmental conditions), area-specific regulation conditions
with `condition_scope`, `source_document`, `condition_identifier` and page reference,
dissolved constraint-overlay intersections and registered agricultural land-category
context. Verified conditions never establish satisfaction, legal compliance, numeric
capacity translation or readiness scores; capacity conditioned on unmodelled or
unverified area-specific rules says so in status and limitations. Summary and
evidence report verified/not-supplied/conflict area counts, opportunity coverage and
capacity-relevant unverified area IDs; municipality acceptance records document
remaining official unverified condition families and PDF/GIS identifier
discrepancies without reassignment. Ownership availability, infrastructure capacity,
economic viability, developer interest and construction readiness are
`unknown_not_assessed`; geometry alone never establishes them.

## Demand comparison: temporal compatibility and concept separation

When compatible validated housing-demand scenarios are available, comparisons use
dwelling units only and establish explicit reference-period and schedule semantics:

- The planning reference cutoff is the exact maximum of the planning as-of date and
  the latest effective plan date. A plan snapshot at or after the demand horizon end
  is incompatible; municipality, demand status allowlist and consistent positive
  integer `years_projected == horizon_year - opening_year` are validated.
- `construction_requirements.csv` annual output supplies the validated remaining
  demand slice after the cutoff. Calendar years fully after the cutoff are summed;
  a partial cutoff year is prorated linearly within the year from official annual
  requirement flows. Missing/mismatched annual rows or cumulative non-reconciliation
  make the slice incompatible/unavailable; whole-horizon demand is never equated with
  the remaining period. Nonnegative gross construction and losses are validated;
  signed occupied change may legitimately be negative or zero. Missing, blank,
  non-numeric or negative `replacement_need_within_occupied_gap` values are never
  converted to zero: the remaining replacement-need field stays null with an explicit
  limitation while independently valid gross construction comparisons are preserved.
- The explicit linear realization schedule is prorated to actual remaining overlap:
  `linear_annual_realization_fraction = min(1, remaining_overlap_years /
  delivery_period_years)`; deliverable gross/additional/replacement/signed-net values
  multiply by `realization_rate_within_horizon` and that fraction. One-year and
  15-year horizons are never equated; this is a conditional planning assumption, not
  a delivery forecast.
- Gross conditional new-build capacity is compared with the remaining gross new
  construction requirement only under an explicit, recorded redevelopment/removal
  accounting assumption (`gross_comparison_assumption`) without adding replacement
  units again. Signed net stock change is compared with signed additional occupied
  requirement as a labelled contextual signed difference/ratio (not occupancy,
  reserve, reuse or satisfaction evidence); exact net comparison is withheld when
  partial existing stock blocks exact net capacity. Replacement units are compared
  separately with remaining modeled exogenous losses, without double counting.
  Historical mean gross completions are compared with gross annual-equivalent
  construction under the same linear schedule.
- Ratios with zero or negative denominators are withheld while signed differences are
  preserved; non-consumable/rejected/unknown demand statuses block comparisons;
  incompatible/unavailable rows have null computed values. Excess capacity never
  proves demand will be satisfied or deliverable supply.

## Outputs

In `results/<analytical_fingerprint>/` (19 analytical files):

- `residential_area_inventory.csv` — including upstream/declared eligibility,
  rule conditionality, area-specific coverage, geometry availability and unique
  assigned/observed/partial existing-dwelling fields;
- `area_capacity.csv` (all inventory areas × low/central/high; capacity fields null
  for non-eligible/unavailable rows) — including stock-flow and justified bound
  fields;
- `capacity_assumptions.csv` — scenario parameters, observed density context with
  denominator caveat and method boundaries for stock flow, density calibration,
  area-specific coverage and demand comparison;
- `development_conditions.csv` — with condition scope, source document/identifier;
- `capacity_summary.csv` — coverage, stock-flow exact/bounds, assignment and
  area-specific coverage status;
- `opportunity_coverage.csv` — full modelled/non-modelled opportunity breakdown;
- `capacity_demand_comparison.csv` — remaining-slice temporal/schedule fields,
  gross/net/replacement/historical concept fields and conditionality;
- `capacity_validation.csv`, `evidence.json`, `validation.json`, `parameters.json`,
  `sources.json`, `run_identity.json`, `geospatial_contract.json`, `execution.json`
  and Czech `report.md`;
- validated EPSG:5514 GeoParquet and EPSG:4326 canonical GeoJSON layers
  `residential_areas` and `capacity_areas`.

`validation_failed` hard failures (`capacity_scenario_bounds`,
`capacity_stock_flow_accounting`, `capacity_arithmetic_reconciliation`,
`capacity_consumption_integrity`, `demand_comparison_integrity`,
`inventory_eligibility_upstream_integrity`,
`existing_dwelling_assignment_reconciliation`,
`opportunity_coverage_reconciliation`, `evidence_source_reference_integrity`) gate
all consumer findings and values, clear capacity outputs and geospatial layers,
reject evidence, prevent checkpoint reuse and return a nonzero CLI exit. Ordinary
missing/incomplete dependencies remain explicit limited/unavailable partial outputs.

## Boundaries

Composition integration is provided by the existing `compose` workflow; no web
publication, strategic recommendations,
investment feasibility, ownership/title analysis, infrastructure-capacity inference,
legal availability determination or construction-readiness determination is
implemented. Keep municipality-specific findings, acceptance narratives and legal
decisions in the municipality workspace.

## Rules that always apply

- Never treat every residential functional polygon as available development land.
- Never equate a requirement or a theoretical capacity with deliverable supply.
