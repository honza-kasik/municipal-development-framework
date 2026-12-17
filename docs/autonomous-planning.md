# Autonomous land-use plan and spatial constraint analysis (phase 8B)

`municipal-framework spatial-planning` (aliases `spatial-plans`, `spatial-constraints`)
adds autonomous planning-document discovery and spatial-development-constraint
intersection analysis on top of a validated phase 8A `spatial` run. It reuses the
phase 8A municipality identity, validated boundary/parcels/buildings, source dates,
content-addressed cache conventions, shared geometry validation, evidence and separate
analytical/execution identities. It does not calculate residential capacity, compare
housing demand, make strategic recommendations, compose other domains or publish a
website.

## Running

Run from a separate municipality workspace, usually passing the validated phase 8A
run workspace explicitly (it may also be discovered under `--runs-root` or acquired
online when missing):

```sh
municipal-framework spatial-planning Litovel \
  --as-of 2026-12-15 \
  --spatial-run runs/spatial \
  --out runs/spatial-planning \
  --cache .municipal-cache/cz-spatial
```

Optional documented local adapters are used when a standardized machine-readable
plan dataset or constraint layer is unavailable:

```sh
municipal-framework spatial-planning Cholina \
  --as-of 2026-12-15 --spatial-run runs/spatial \
  --plan-data local/plan_areas.gpkg \
  --regulations local/regulations.json \
  --constraint-data local/operator_protection_zones.geojson \
  --out runs/spatial-planning --cache .municipal-cache/cz-spatial
```

`--constraint-data` is repeatable. `--offline` reuses verified SHA-256 cache pins and
discovery responses without network access; `--refresh` refreshes official source
queries. `--as-of` selects effective plan versions, regulation applicability and BPEJ
feature validity/classification table date. The workflow requires a validated phase 8A
`spatial` run with supported contract version `1.2.0`; unknown upstream contracts fail
closed. Planning output and analytical contracts are versioned (`1.1.0`).

## Official sources and semantics

| Family | Official source | Legal status and limitations |
| --- | --- | --- |
| Planning document metadata | NGÚP public document registry (`uzemniplanovani.gov.cz/dokumenty-obci`) | Public metadata listing with issued/proposed tabs and effective/approval dates. Machine-readable geometry and regulations are not uniformly published there; PDFs and raster drawings are never converted into geometry. |
| Flood zones and active flood zones | VÚV TGM ISVS/HEIS ArcGIS layers: active zone, Q5, Q20, Q100, Q500 | Active flood zone is an official declared active zone (`legally_binding`, `official_declared_active_zone`). Q5/Q20/Q100/Q500 are descriptive return-period layers marked `potentially_limiting` (`descriptive_return_period_layer`), not automatically verified statutory prohibitions. All carry `construction_effect=not_determined_by_overlay`. Declared-zones-only coverage: zero overlap means no declared feature intersects the boundary, not verified absence of flood hazard. |
| Water-protection and other water constraints | VÚV TGM ISVS/HEIS ArcGIS layers: CHOPAV, water-reservoir/source protection zones, nitrate-vulnerable areas | `legally_binding` declared designations; overlay does not replace a water-authority permit decision. |
| Agricultural soil and BPEJ | RÚIAN purposeful element layer 28 (BPEJ) + packaged official protection-class table from vyhláška č. 48/2011 Sb., ve znění vyhlášky č. 364/2023 Sb. (legal effective from `2024-01-01`) | Per-feature validity `platiod`/`platido` is parsed and validated as of `--as-of`; malformed/missing/inverted dates are never treated as unbounded validity and are excluded from as-of classification with explicit issue/status. 5-digit BPEJ code preserved. Classes I–II are `legally_binding` protection classes, III–V `potentially_limiting`; classes I–II are not automatically unbuildable and missing BPEJ does not establish non-agricultural land. For a requested date before the applicable official classification table, the historical legal class is unavailable (`no_applicable_classification_table_for_date`, legal status `unknown`) while dated geometry may remain a separately labelled observation. |
| Nature and landscape protection | AOPK ČR ArcGIS services: MZCHÚ, protection zones, VZCHÚ, VZCHÚ zonation, contractual protection, Natura 2000 ptačí oblasti/EVL, methodically unified ÚSES | Statutory protected areas and Natura 2000 are `legally_binding`; contractual protection is `potentially_limiting`; ÚSES is `advisory` until incorporated into a plan/decision. Complete official registry layers can report explicit `verified_absent`; an overlay is not itself a legal prohibition. |
| Forest land | Validated phase 8A parcels, registered land category 10 (forest land) | `potentially_limiting`; registered cadastral category, not ownership, not forest management plan and not the 30 m protection zone. Propagates upstream partial parcel inventory as partial coverage. |
| Forest protection zone (30 m) | Official NLI/ÚAP dataset is restricted public-access; not publicly downloadable as a machine-readable layer | Reported `unavailable` with `public_access_restricted`; a local documented adapter may supply verified geometry. Unavailable is never verified absence. |
| Infrastructure and other constraints | No unified public national open machine-readable layer discovered; VÚV water-protection layers are reported under water protection; local operator/planning adapters are accepted | `infrastructure_national` is reported `unavailable` with `no_public_dataset`; local adapter features are isolated and classified explicitly. |
| Local plan/regulation/constraint adapters | Documented GeoJSON/GeoPackage (`--plan-data`, `--constraint-data`) and JSON/CSV (`--regulations`) | Verified local sources only; exact file SHA-256 is recorded in analytical source/identity data while local paths remain execution-only. Local plan/regulation adapters require explicit status/effective dates. Local constraint coverage defaults to `local_adapter_unverified_coverage`; explicit complete absence requires both a documented `coverage_scope` and complete coverage semantics (`local_adapter_verified_complete_layer`), otherwise it is downgraded to unverified. |

All official ArcGIS queries use the validated phase 8A municipal boundary envelope in
EPSG:5514, are paginated until complete with feature-count and unique-feature-ID
reconciliation across pages, pinned by SHA-256 in the shared spatial cache, validated
for CRS/plausible coordinates/geometry/unique IDs, clipped to the municipal boundary,
and dissolved within each uniquely identified constraint descriptor before intersections.
Contradictory or truncated pages (empty page with `exceededTransferLimit`, duplicate or
missing feature IDs) mark the source inventory incomplete, never verified absence.
Service metadata is often undated; retrieval timestamps remain in `execution.json`,
while per-feature validity dates (BPEJ), source dates and plan effective dates are
retained. Genuine per-feature validity is kept distinct from present-day undated service
snapshots: when evaluating a historical `--as-of` date, undated current-service layers
carry `historical_coverage_unavailable_current_snapshot_only`, `numeric_known=false`
and null coverage rather than historical coverage or verified absence. Service/layer
metadata names are checked against the configured official service layer names;
`designation_status`, `construction_effect`, `legal_status`, `temporal_basis` and
`classification_status` are persisted to rows, coverage, geospatial properties and
evidence.

## Documented local adapters

### Plan geometry (`--plan-data`, GeoJSON or GeoPackage)

Each polygon feature represents one plan area in one plan version. Local files may be
in any valid CRS; they are transformed to EPSG:5514 and checked with the shared
plausible-coordinate and strict valid-geometry postconditions. Canonical properties
(recognised aliases in parentheses):

- `plan_id` (`document_id`, `plan_identifier`), `plan_name` (`document_name`)
- `plan_status` (`status`): `effective`, `draft`, `proposal` (treated as draft),
  `superseded`, `repealed`, `study`; Czech aliases such as `platný`, `návrh`,
  `neplatný` are normalised
- `effective_date` (`effective_from`, `nabyti_ucinnosti`), optional `valid_to`,
  `amendment_number`, `supersedes_plan_id`, `plan_document_id` (`ngup_document_id`)
- `area_id` (`area_identifier`, `identifikator`, `id`), `area_name` (`name`, `nazev`)
- `area_type` (`change_type`, `type`): `development`, `redevelopment`, `stabilized`,
  `reserve`, `other` (Czech aliases such as `rozvojová`, `přestavbová`,
  `stabilizovaná`, `rezerva` are normalised; unknown original value preserved)
- `functional_use` (`land_use`, `functional_use_code`), `functional_use_code`
- `residential_eligible` (`residential_eligibility`): `yes`, `no`, `conditional`,
  `unknown`; absent/unrecognised stays unknown and is never inferred
- optional inline `regulation_id`, `regulation_text`, `regulation_reference`,
  `page_reference`, `regulation_name`, `regulation_type`,
  `residential_eligibility_conditions`
- `source_url`, `source_reference`, `territorial_coverage_code`,
  `territorial_coverage_name`
- `regulation_pdf_url` and `regulation_pdf_sha256` for the official text PDF used
  by citation review. Supply a consistent pair across the effective features of
  the plan document.

Cross-layer duplicate `(plan_id, area_id)` records are detected from the combined
original inventory before quarantine; all copies are quarantined, missing identifiers
and invalid geometries are excluded or repaired with documented diagnostics. Accepted
polygons are clipped to the validated phase 8A municipality boundary; original and
clipped areas and `boundary_clipped` are recorded. Features with a contradictory
`municipality_code`/`obec_kod` and features entirely outside the selected municipality
are rejected and preserved as rejected inventory rows; boundary clipping is disclosed
as a limitation. Only features belonging to a single resolved effective document
(`effective`, known `effective_date <= --as-of`, validity covering the as-of date) have
`analysis_included=true`. Resolution prefers official NGÚP document metadata for
identity/status/effective date; explicit status/date conflicts between official metadata
and a local adapter are flagged (`plan_document_conflict`) and the version is excluded
(`conflict_unresolved_excluded`), never silently promoted. Only independently validated,
effective and applicable documents may supersede another plan (via explicit
`supersedes_plan_id` or family resolution): draft, proposed, future, expired, repealed,
rejected/inventory-rejected or conflicting documents cannot invalidate an otherwise
effective plan and their supersession relation is ignored with
`plan_supersedes_source_not_effective`. Explicit supersedes relations and newer valid
effective full plans within a plan family supersede older plans and amendment
fragments; unmerged amendment fragments carry `document_completeness=amendment_fragment`
and `consolidated_plan_complete=false`. Document metadata (`plan_id`/name, claimed
status, effective/validity dates, amendment, supersedes and territorial fields) is
validated as consistent across all associated plan features; mixed metadata records
are quarantined (`plan_document_feature_metadata_conflict`), the document is marked
`conflict_unresolved_excluded`, local inventory status is rejected/partial as
applicable, and inventory limitations propagate. Feature-level claimed status is never
promoted to effective by document-level resolution. Drafts, future, superseded,
repealed, expired and study features remain in `plan_documents.csv`/
`development_area_inventory.csv` without effective spatial metrics. A partial adapter
inventory is labelled `available_local_adapter_partial`/`partial`, never `validated` as
a complete plan. Original properties are preserved in `source_properties_json`.

### Regulations (`--regulations`, JSON or CSV)

For PDF-backed assertions, use the [autonomous citation review procedure](../.agents/shared/regulation-citation-review.md).

A JSON list/object (`{"regulations": [...]}`) or CSV with canonical fields `plan_id`,
optional `area_id` (blank = plan-level), `regulation_id`, `regulation_text`,
`regulation_name`, `regulation_type`, `residential_eligible`,
`residential_eligibility_conditions`, `regulation_reference`, `page_reference`,
`source_reference`, `source_url`, `effective_date`, optional `valid_to`,
`source_reference_date`. Duplicate `(plan_id, area_id, regulation_id)` rows are all
quarantined; missing `regulation_id` or missing text stays explicit/limited and is never
fabricated. Inline regulations are also extracted from plan feature properties.
Regulations match only an exact `plan_id` (and optional `area_id`) and must belong to an
effective, applicable, resolved document; area-ID-only fallback across a different
plan/document/version is forbidden and unscoped rules remain unresolved/limited.
`effective_date`/`valid_to` are validated: statuses distinguish `open_ended_interval`,
`bounded_interval`, `unknown_date_missing`, `unknown_start_date`, `malformed_date` and
`inverted_interval`; future, expired, malformed, orphan and rejected rules have
`applicable_as_of=false` and cannot determine eligibility. Area-level declared
eligibility is preserved as `declared_residential_eligible`/`declared_residential_eligibility_status`,
but definitive `residential_eligible` requires applicable validated linked regulation(s).
Conflicts between an area declaration and applicable rules or among applicable rules
are reported (`conflicting_area_and_regulation`, `conflicting_regulations`) and leave
eligibility `unknown`; missing/linked-not-applicable rules get `regulation_status=missing`
or `linked_not_applicable` and `unverified_no_applicable_regulation`.

#### Standalone citation inspection

From the municipality workspace, check proposed citations against an official
text-layer PDF and write a review table:

```sh
municipal-framework review-regulation-citations plan.pdf regulations.json --out review.csv
```

Provide a JSON object with `plan_id`, `pdf_sha256` for the original PDF bytes,
optional `source_url`, and a `regulations` array. Each row has a `regulation_id`,
optional `area_id`, `claim`, proposed `value` and `unit`, literal `citation`, and
one-based physical PDF `page_reference`. A row-level `plan_id` must match the
document's plan ID.

The CSV records the quotation status, surrounding text, and a link to the local
PDF page. The supported automated association is
`claim=planning_agreement_project_area` for an explicit, complete project-area
list in a planning agreement. Other matched claims remain open for interpretation.
Use the CSV for review and the autonomous procedure above for input to planning
and capacity runs.

### Constraint layers (`--constraint-data`, GeoJSON or GeoPackage)

Each polygon feature carries `constraint_id` (`feature_id`, `OBJECTID`, `id`),
`constraint_family`, `constraint_layer_id` (`constraint_layer`, `layer_id`),
`constraint_layer_name` (`constraint_name`, `name`), `legal_status`
(`legally_binding`, `advisory`, `analytical`, `potentially_limiting`, `unknown`),
optional `legal_basis`, `coverage_semantics`, `coverage_scope`, `source_id`,
`source_reference`, `source_url`, `source_reference_date` (`source_date`),
`limitations`, `provider`. Missing/unrecognised legal status stays `unknown` with a
limitation. Duplicate identifiers within a layer quarantine all copies and make that
layer's accepted inventory partial; partial layers never claim verified absence.
Local adapter coverage defaults to `local_adapter_unverified_coverage`; legacy
`local_adapter_provided_layer` is downgraded to unverified. Explicit complete absence
requires documented `coverage_scope` plus `local_adapter_verified_complete_layer` (or
other configured complete semantics); otherwise local no-overlap is
`available_no_overlap_not_verified_absence`, never authoritative absence. Every
descriptor receives a unique `constraint_descriptor_id` composed from source, layer,
legal group and subgroup; individual intersections and unions key on the full
descriptor identity, never layer ID alone. Descriptor policy fields include
`coverage_semantics`, `spatial_coverage_complete`, `inventory_complete`,
`source_date_known`, `temporal_basis`, `classification_status`,
`classification_effective_from`, `absence_authoritative` and `numeric_known`.

## Analysis and outputs

For each effective plan area, the workflow intersects with validated phase 8A parcels
(dissolved area and per-parcel rows), mapped building footprints/registered building
points (dissolved occupied footprint area, building counts and per-building rows), and
every available/local constraint descriptor. One fail-closed policy controls individual
rows, combined/category summaries, geospatial exports and evidence: unavailable,
rejected, all-unknown and historical-unavailable descriptors have `numeric_known=false`,
null intersections and are excluded from available counts; partial inventories produce
label-led lower-bound intersections with `absence_authoritative=false`, never
authoritative absence; unverified local coverage is a labelled lower bound; explicit
verified absence or declared-designation no-overlap has its own status and semantics.
Individual constraint intersections use the dissolved union of each unique descriptor;
combined constraint coverage is the dissolved union of numerically eligible descriptors
(also split by legal status). Overlapping layers are never added together:
`constraint_overlap_double_count_m2` reports the double-counting difference. Combined
coverage is marked `partial_sources_unavailable_or_limited` when any configured source
is unavailable or incomplete.

In `results/<analytical_fingerprint>/`:

- `plan_documents.csv` — NGÚP and local plan/study metadata, official versus resolved
  status/date, resolution/completeness/conflict/supersession, raw/accepted feature
  counts, local inventory status, amendment identification, effective dates,
  effective/draft/superseded/not-yet-effective status, applicability as of date,
  territorial coverage, geometry/regulation availability and limitations.
- `plan_regulations.csv` — preserved original regulation identifiers, text, raw and
  validated effective/validity dates and statuses, applicability, eligibility,
  conditions, references/pages and limitations.
- `development_area_inventory.csv` — plan area areas/types/functional use, declared
  versus regulation-derived residential eligibility, applicable regulation count;
  `analysis_included`; source/clipped/gross area and boundary clip flag; overlap with
  other effective areas; parcel/forest-parcel intersections; occupied mapped footprint
  area/count and separately isolated registered building point count with point/footprint
  statuses; per-category and dissolved constraint intersections with descriptor policy
  fields; upstream parcel/building statuses; status and limitations. Superseded/draft/
  rejected/conflicting/outside excluded versions stay listed with null spatial metrics.
- `plan_parcel_intersections.csv` and `plan_building_intersections.csv` — per-feature
  intersections with accepted parcels/buildings, dates and statuses.
- `constraint_intersections.csv` — per effective area × unique descriptor intersections
  with `constraint_descriptor_id`, status, source status, dates, legal/designation/
  construction-effect axes, temporal compatibility and absence/availability semantics.
- `constraint_coverage.csv` — per unique descriptor raw/accepted/excluded/duplicate/
  date-filtered/repaired counts, clipped feature count/area, coverage semantics/scope,
  spatial/inventory completeness, source date/temporal basis, classification status,
  coverage status, failure class, absence semantics, `numeric_known` and
  `absence_authoritative`.
- `source_coverage.csv`, `planning_summary.csv`, `planning_validation.csv`,
  `validation.json`, `evidence.json`, `parameters.json`, `sources.json`,
  `run_identity.json`, `execution.json`, `geospatial_contract.json`, Czech `report.md`.
- Validated layers in EPSG:5514 GeoParquet and canonical EPSG:4326 GeoJSON:
  `development_areas` (all accepted local plan features with applicability flags),
  `constraint_layers` (accepted clipped constraint polygons with source properties) and
  `combined_constraints` (dissolved union per legal status with covered area).

## Validation and boundaries

Validation requires the supported phase 8A contract (`1.2.0`) and verifies upstream
checkpoint/inventory/analytical hashes/fingerprint, business dependency identity and
field-level source dates; unsupported/unknown contracts fail closed. Checks include
geometry/coordinate/CRS postconditions, cross-layer duplicate/missing identifier
quarantine, official/local plan conflict and supersession/amendment resolution,
consistent document metadata across associated features (conflicting records
quarantined), validation that only effective/applicable documents supersede another,
plan geometry availability/partial inventory status, regulation linkage/date/conflict
completeness, plan overlap, independent building-point/footprint coverage, parcel
intersection coverage, descriptor identity integrity, each descriptor intersection
against its own union, combined/category unions against independent recomputation,
overlap dissolution, explicit unavailable-versus-verified-absence policy, evidence
source-reference integrity and GeoJSON CRS. Material arithmetic, identity, union,
absence-policy or evidence-reference failures are hard failures: the run is
`validation_failed`, all consumer findings/values are rejected/cleared, geospatial
layers are empty, the CLI returns nonzero and the checkpoint is never reused. Ordinary
missing/restricted sources remain isolated partial runs (`complete_with_limitations`).
All findings and rows preserve exact direct/derived `source_ids` (merged semicolon
references split and resolved against normalized source entries), partial counts are
labelled limited and source dates/temporal compatibility remain explicit. Analytical
identity includes the upstream phase 8A fingerprint/file hashes, upstream contract,
local input SHA-256 hashes, normalized source state, BPEJ classification version/legal
date, code/runtime hashes and contracts; paths, retrieval timestamps, raw failures and
invocation flags live only in `execution.json`. Verified checkpoints are reused only
when fingerprint and every analytical file hash match and validation is not
`validation_failed`; deterministic offline runs produce identical analytical files.

No residential capacity estimate, housing-demand comparison, ownership/title analysis,
readiness or feasibility determination, strategic recommendation, cross-domain
composition or web publication is produced. Gross designated land, unbuilt/forest/
agricultural parcels and constraint intersections are not legally available or feasible
construction capacity.
