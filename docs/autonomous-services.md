# Basic services and their accessibility

`municipal-framework services` answers which basic services a municipality has, what
capacity its schools are registered for and how far residents of each municipality
part are from the nearest service of each kind. Run it from a municipality workspace
after a validated `spatial` run:

```sh
municipal-framework services Litovel --district Olomouc --spatial-run runs/spatial
```

Without `--spatial-run` the workflow looks for a validated spatial run of the same
municipality under `--runs-root` (default `runs`). `--offline` uses only verified cached
register snapshots, and `--refresh` fetches new ones.

## Sources

All three registers are pinned by SHA-256 in the shared content-addressed cache
(default `.municipal-cache/cz-services`). Their dates go into `validation.json`:

| Register | What it provides | Snapshot |
| --- | --- | --- |
| MŠMT Rejstřík škol a školských zařízení (whole country, JSON-LD) | nursery and basic schools, places of education with RÚIAN address codes, highest permitted capacity | current output, `datumVystupu` |
| ÚZIS NRPZS places of provision (monthly CSV) | general practitioners for adults and for children, dentists, gynaecologists, pharmacies, with RÚIAN address codes | newest available month |
| ČÚZK RÚIAN address points (whole country, CSV) | coordinates, municipality and municipality part of every address code | newest month end |

Service types are fixed in code. School types use the MŠMT codebook (`A00` nursery
school, capacity unit `04` children; `B00` basic school, unit `01` pupils). Health types
use the exact NRPZS field of care, and pharmacies use the facility kind `Lékárna`.

## Method

- **Location by official code only.** Every service is located through the RÚIAN
  address-point code recorded in its register. Records without a code, or with a code
  that RÚIAN does not know, are reported as unmatched in `source_coverage.csv` and are
  never geocoded from text. `unlocated_records_naming_municipality` counts unmatched
  records whose register text names the municipality, as a diagnostic only.
- **Counts per part.** `service_counts_by_part.csv` counts registered places located in
  the municipality and in each municipality part. A place is not a physician, a
  full-time equivalent or opening hours.
- **Accessibility.** For each part, the centroid is the dwelling-weighted mean of the
  registered residential building points from the spatial run. Population per address
  is not public, so the centroid is not population-weighted. `service_accessibility.csv`
  gives the straight-line EPSG:5514 distance to the nearest located service of each
  kind anywhere in the country, inside or outside the municipality. It is not a route
  or a travel time.
- **Capacity.** The register records capacity for the whole school or facility (IZO).
  `school_capacity.csv` lists it once per facility located in the municipality and never
  splits it between places of education or municipality parts. Missing or ambiguous
  capacity stays unavailable, never zero.
- **Privacy.** Health-provider names can identify individual physicians, so they are
  never exported. School names are names of legal entities.

## Outputs

`service_locations.csv`, `service_counts_by_part.csv`, `service_accessibility.csv`,
`school_capacity.csv`, `part_centroids.csv`, `source_coverage.csv`,
`service_points.geojson` (EPSG:4326, services in the municipality), `evidence.json`
with unique finding IDs, `validation.json`, `sources.json`, `parameters.json`,
`run_identity.json`, `report.md` and execution-only `execution.json`. The checkpoint
separates analytical files from execution metadata, and a rerun with identical inputs
reuses the verified result.

## Limits

Registration is not proof of operation. Registered capacity is not free places or
demand. Catchment areas and attendance across municipal borders are not modelled.

## Composition

`municipal-framework compose ... --domains services` (or `all`) adds the domain to a
composed analysis; the closure adds `spatial` automatically. A services run is only
consumed when the spatial fingerprint and analytical file inventory it recorded match
the selected spatial run, so services measured from another spatial snapshot are
rejected with `no_compatible_run` while the spatial domain stays usable. Pass an
explicit run with `--services-run` and a cache with `--services-cache` (default
`CACHE/cz-services`). Counts and capacities are consumed as validated findings;
distances stay limited, because they are straight-line distances from a
dwelling-weighted centroid.

## Web publication

`publish-composition` adds a page `sluzby.html` (topic „Lidé“) when the composition
includes `services`: counts of registered places per part (observed zeros stay zero),
a chart of the distance to the nearest general practitioner for adults, a table of
distances per part and service with a mark for services outside the municipality,
school capacity per school, and, when the demography scenarios are composed, school
capacity next to the number of children aged 3–5 and 6–14 at the end of the first
scenario year and the effective horizon. That comparison is labelled as context: it is
neither unmet need nor surplus. The map gets one point layer per service type for the
services in the municipality; health-provider names are never shown. The table export
is `data/skoly-lekari-lekarny-podle-casti-obce.csv`.
