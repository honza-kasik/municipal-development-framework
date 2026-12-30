# From a question to autonomous spatial structure analysis

For questions about existing municipal territory, cadastral districts, settlements,
parcels, registered land categories, building stock or residential density, run from a
separate municipality workspace:

```sh
municipal-framework spatial Mohelnice --district Šumperk \
  --out runs/spatial --cache .municipal-cache/cz-spatial
```

Install optional geospatial extras first when needed with
`python -m pip install ".[spatial]"`. Use `--snapshot YYYY-MM-DD` for archived VFR/ÚHDP
snapshot selection where official archives exist; RÚIAN/cadastral current snapshots keep
actual Atom dates and mixed dates are disclosed. `--offline` reuses verified cache pins
and discovery indexes; `--refresh` refreshes sources. No prepared municipal configuration
is required.

The command discovers RÚIAN municipal/cadastral archives and Atom feeds, VFR monthly
building/codelist archives from official directory listings, the official SC_D_POZEMKU
codebook and quarterly ÚHDP archives. Sources are sha256-pinned with isolated failure
handling. Inspect `checkpoint.json`, `validation.json`, `spatial_layer_validation.csv`,
`evidence.json`, `sources.json`, `parameters.json`, `run_identity.json`, `execution.json`
and Czech `report.md`. Outputs include the required CSVs (`territorial_structure.csv`,
`cadastral_districts.csv`, `settlement_structure.csv`, `land_categories.csv`,
`parcel_statistics.csv`, `registered_building_statistics.csv`,
`building_attribute_coverage.csv`, `residential_density.csv`,
`spatial_layer_validation.csv`, `source_coverage.csv`) and validated EPSG:5514 GeoParquet
plus EPSG:4326 GeoJSON layers for municipality boundary, cadastral districts, ZSJ,
parcels, building points and building footprints.

Verify:
- municipality/cadastral identity, actual source dates and snapshot compatibility; VFR
  supported version/record/batch/file-type/member/archive consistency and
  PlatnostDatK/ISUI validity date distinct from distribution Datum; unknown/mismatched
  validity or malformed XML/archives isolate the VFR family rather than abort;
- CRS/geometry validity, actual projected/transformed coordinate plausibility before
  consumption/export (core boundary rejected terminally, optional layers isolated),
  documented repairs/exclusions with strict final geometry/ID postconditions and identity
  quarantine before geometry filtering, duplicate quarantine, multipart buildings counted
  once, parcel overlaps above `1 m²`, coverage gaps/outside boundaries, raw parcel-area
  sums versus dissolved area, cross-district parcel geometry and attribute ID conflicts
  detected on original source inventories before local geometry/membership/duplicate
  quarantine (all conflicting copies removed, no same ID surviving in another district),
  raw-versus-accepted inventory counts (`raw_*_record_count`, `accepted_*_record_count`,
  `inventory_status`) distinct from availability, one-to-one attribute joins and
  post-quarantine audit recalculation, area reconciliations, and land-category
  denominators with expected/observed district coverage, missing-area versus observed-zero
  semantics, partial-share withholding and partial-domain ÚHDP gating; any quarantined or
  excluded record makes the parcel inventory partial: accepted counts/area subtotals stay
  with explicit partial coverage, while complete denominators, authoritative municipal
  shares, `observed_absent` categories and verified ÚHDP matches are withheld; unavailable
  coverage is not zero;
- municipal parts, cadastral districts and ZSJ remain distinct; ZSJ/part relations use
  official fields versus point-based spatial inference with explicit basis;
- land categories are registered cadastral categories (`DRUPOZ_KOD`) with official
  codebook names, not physical cover/use or available development land; ÚHDP is compared
  only at matching reference dates and definitions;
- VFR building/residential type, use, completion, registered dwellings, floors, registered
  and mapped footprint areas and attribute coverage; missing attributes are never zero;
  registered dwellings are not census occupied dwellings or population; mapped footprint
  coverage is the dissolved boundary-clipped union validated in 0-100 and distinct from
  raw per-object sums/overlap/outside diagnostics, with no mapped footprints unavailable
  rather than zero; historical VFR-only counts remain independently usable when dates
  differ, while cross-source derived metrics are explicitly conditional or unavailable;
- density definitions and denominators: configurable gross grid size/minimum buildings/
  coverage/family/core threshold with effective settings in analytical identity; default
  200 m / >=4 buildings / >=90% dwelling coverage / >=10 dwellings per gross grid ha;
  report gross edge-cell boundary share without changing the gross denominator; objective
  core/peripheral morphological threshold (not an administrative centre); mapped footprint
  coverage and net residential parcel-proxy density with ambiguous/unmatched joins and
  missing dwelling counts reported (not a planning zone, capacity or available land);
- field-level source dates/temporal compatibility and source dependencies in rows,
  evidence and geospatial layer contracts (mixed vintage conditional, unknown dates not
  verified matches); missing optional source families isolated without zero substitution;
- rejected/unavailable observations are excluded from indicators, benchmarks, summaries,
  evidence values and report; unique evidence IDs resolve to sources; analytical identity
  excludes execution metadata and execution.json keeps retrieval timestamps/raw failures;
- checkpoint reuse/tamper detection and offline reproduction.

Do not implement land-use plan acquisition, legally designated development-area
inventories, flood/soil/constraint overlays, available-land estimates, future residential
capacity, housing-demand versus spatial-capacity comparisons, strategic recommendations or
web publication from a spatial run. Spatial domain composition is provided by the existing `compose` workflow; do not implement new analytical models, land-availability determinations or publication from a spatial run.

## Rules that always apply

- Keep buildings, dwellings, addresses, parcels and residents distinct.
- Never treat unbuilt, garden or agricultural land as available development land.
- Never infer technical condition from the completion year.
- Never use a RÚIAN date as the date of a VFR or parcel field.
