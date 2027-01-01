# Running the framework

[Install the package](../README.md#command-line-usage) and run the commands below from your
municipality workspace. For public Czech demographic data, start with
[autonomous demography](autonomous-demography.md). This guide covers prepared-profile
reproduction, local site generation, document review and strategy validation.

`demography` starts with a municipality name or code, acquires and pins public sources,
and writes a local report, evidence, validation and a checkpoint. `finance` follows the
same pattern for historical municipal finance: from a separate municipality workspace,
run `municipal-framework finance <name-or-code> --out runs/NAME` (add `--district` when
the name repeats; `--from` and `--through` select complete years; `--offline` replays
verified cached bytes; `--peers auto|none|CODE,CODE` controls peer comparison and
`--peer-min`/`--peer-max` set the automatic size band). See
[autonomous municipal finance](autonomous-finance.md). `rud` calculates verified
statutory tax-sharing periods from pinned legal and Financial Administration sources; see
[autonomous RUD](autonomous-rud.md). `housing` bootstraps/reuses the validated autonomous demography run, acquires official Census 2021, SLDB 2011, RSO06 and BVZ 2025 housing sources, and writes status-propagated construction, canonical census, harmonized historical comparison, normalized peer and evidence/report outputs; see [historical housing](autonomous-housing.md). `housing-demand` consumes validated autonomous demography-projection and housing runs to
write conditional household, occupied-dwelling, construction-requirement,
replacement/activation, migration-capacity, population-target and sensitivity scenarios
with evidence, validation and Czech report; see [conditional housing demand](autonomous-housing-demand.md). `spatial` discovers and pins official RÚIAN, cadastral, VFR and ÚHDP archives plus
Atom metadata and the SC_D_POZEMKU codebook, validates VFR header/validity contract,
geometry repair/quarantine and coordinate plausibility, analyses existing territory,
settlement, parcel (original-inventory cross-district ID conflict quarantine and
one-to-one post-quarantine joins with raw-versus-accepted inventory completeness
propagation), registered land-category denominators/coverage, registered/dissolved
boundary-clipped building stock and
configurable objective residential density structure with validated GeoParquet/GeoJSON
layers, field-level temporal metadata, evidence and Czech report; install optional
`".[spatial]"` extras when needed; see
[autonomous spatial structure](autonomous-spatial.md). `services` locates registered
schools, doctors and pharmacies by official RÚIAN address codes and measures
straight-line distances from each municipality part; see
[basic services](autonomous-services.md). `commuting` reads Census 2021 commuting
to work and school between municipalities; see [commuting](autonomous-commuting.md). `population-peers` compares
annual population development with similar-sized municipalities nearby; see
[population peers](autonomous-population-peers.md).
`waste` reports municipal waste per resident, sorting and the net costs of the municipality
next to similar-sized municipalities; see [municipal waste](autonomous-waste.md).
`transport` counts scheduled bus and train connections from the municipality and its
parts to a few destinations on a representative working day and Sunday; see
[public transport](autonomous-transport.md).
`spatial-capacity` consumes
validated spatial, spatial-planning and optional housing-demand runs to preserve
declared/upstream eligibility, classify effective-plan opportunities with
area-specific coverage/conditionality, assign existing building IDs uniquely, perform
explicit stock-flow capacity accounting with partial-stock bounds, reconcile
opportunity coverage and compare compatible dwelling-unit demand using the validated
remaining annual slice, prorated linear schedule and distinct gross/net/replacement/
historical concepts; see
[autonomous spatial capacity](autonomous-spatial-capacity.md). `spatial-planning` (aliases `spatial-plans`, `spatial-constraints`) reuses a validated
phase 8A `spatial` run (supported contract `1.2.0`) and adds NGÚP plan-document
metadata with official-priority conflict/supersession/amendment resolution,
documented local GeoJSON/GeoPackage plan and constraint adapters and JSON/CSV
regulations adapters, official VÚV/TGM declared flood zones, active flood zones and
water-protection layers, AOPK ČR protected areas/Natura 2000/ÚSES, RÚIAN BPEJ with
validated per-feature validity and date-applicable official protection-class
classification, and forest land category 10 from phase 8A. It clips/rejects local
plan geometry against the municipality boundary, links exact plan/area regulations
with date-interval/conflict checks, separates legal status, designation status and
construction effect from advisory/analytical/potentially limiting overlays, applies a
fail-closed unavailable/partial/verified-absence policy with unique descriptor identity
and hard-failure gating, reports gross plan areas, occupied footprints, individual
constraint intersections and dissolved combined coverage without double counting, and
writes GeoParquet/GeoJSON layers, validation,
evidence and Czech report. Restrictive forest protection-zone and unified national
infrastructure datasets are reported unavailable unless a documented local adapter
supplies verified geometry. See [autonomous planning](autonomous-planning.md).

`compose` (alias `cross-domain`) composes any meaningful subset or all of the
`demography`, `finance`, `rud`, `housing`, `fiscal`, `housing-demand`, `spatial`,
`spatial-planning` and `spatial-capacity` domains (spatial options and local adapters
are passed through the CLI and standalone capacity composition does not require
housing-demand; explicit adapter files must be readable and specified roles match exact
normalized content identity/multiplicity while unspecified roles disclose reused
adapters), adding required analytical dependencies automatically, acquiring missing compatible runs through
the standard workflows with shared verified source caches, excluding nested internal
runs, validating planning/capacity consumption contracts, hard failures and recorded
dependency analytical inventories, running cross-domain consistency checks and writing
a consolidated manifest, evidence, provenance, consistency/scenario tables and Czech
report; see [composable cross-domain analysis](autonomous-composition.md). Spatial
consumer values fail closed across nested highlights, land indicators, bounds, evidence
and report; capacity-demand comparisons require a selected validated matching
housing-demand dependency and exact scenario/opening/effective-horizon/units/overlap
semantics, and longer upstream comparisons are withheld for shorter effective horizons
without rescaling while static capacity remains usable. Requested historical
bounds, peer settings, RUD as-of, population targets and the single effective horizon are
validated against actual coverage and recorded separately from dependency minimum scope;
shorter fallbacks and omitted coverage are explicit, history-only demography is supported
for historical subsets, and fiscal/housing-demand composition in a clean workspace
requires `--to YEAR`. `fiscal` consumes
validated demography, finance and
RUD checkpoints from `--runs-root runs` (or explicit `--demography-run`, `--finance-run`
and `--rud-run`) and calculates conditional fiscal implications of demographic scenarios,
including a constant-population baseline and separated demographic, legislative and
macroeconomic sensitivities; `--to` requests/clips the final fiscal year. In a clean
workspace create missing dependencies with the standard `demography --to`, `finance` and
`rud` commands first; see [conditional fiscal scenarios](autonomous-fiscal.md). The
prepared-profile commands `analyse` and `publish` share a separate input and output
contract. For a web presentation prefer a demography-only composition run
(`compose --domains demography`) published with `publish-composition` instead of
converting results to a prepared profile; `publish-demography` remains a deprecated
compatibility publisher for existing autonomous run directories.

For source acquisition, a municipality project selects the required datasets and
document versions. The team or an agent can obtain them, using
[`ingest.download`](../src/municipal_framework/ingest.py) for URLs supplied in a
source configuration. This produces local snapshots and a manifest. The analysis
command starts later in the workflow, with three prepared and checksum-pinned
inputs in the municipality profile.

## 1. Prepare the analysis

Copy the [example profile](../examples/municipality.example.yaml) to
`municipality.yaml` in your workspace. Replace its fictional values. Choose the verified
municipality code and region code, the administrative district of a municipality with
extended powers (ORP), the observed years, the comparison periods and the population band.
Use `orp_code` when verified or provide `orp_name`. For each named comparison group,
provide its municipality codes and a rationale. Decide these criteria before reading the
results.

A workspace can use this layout.

```text
municipality-project/
  municipality.yaml
  inputs/
    panel.parquet
    opening-stock.csv
    cohort-schedules.json
  analysis/                 # generated by analyse
  local-site/               # generated by publish
```

The [profile schema](../src/municipal_framework/schemas/municipality.schema.json)
validates the YAML structure. Add `inputs` and provide `model.opening_method` and
`model.end_year` for the analysis command. The `sources` field can hold local document
references. The analysis reads the three files under `inputs`. For each record set
`path`, `sha256`, `source_url` and `definition`. Paths are relative to the profile
directory and must stay inside it. The URL and definition record provenance. The CLI
reads the local bytes and checks their lowercase SHA-256 digests.

For example, the record for a prepared panel has this shape.

```yaml
inputs:
  annual_panel:
    path: inputs/panel.parquet
    sha256: "<replace with the 64-character SHA-256 digest>"
    source_url: "https://example.test/replace-with-source-reference"
    definition: "Annual municipality data, including the reference date and source vintage"
```

Add equivalent records for `opening_stock` and `cohort_schedules`. Use
`shasum -a 256 inputs/panel.parquet` on macOS or `sha256sum inputs/panel.parquet`
on Linux to obtain the digest for this example. Keep the upstream source manifest,
preparation steps and reuse conditions in the municipality project.

### Input file contracts

**Annual panel.** Provide a Parquet table with one row per municipality and year.
Keep municipality codes as strings and measured counts or rates nullable. Include the
observed years and the preceding year so the workflow can calculate consecutive
December-stock changes and fix baseline peer membership. The focus municipality needs
a row for every declared observed year and a usable closing population for the last
year. Each municipality in a named group needs a series in the panel. Only supplied
series are eligible for comparisons.

The columns read by [`periods.annual_comparison`](../src/municipal_framework/periods.py)
are listed here so the table can be prepared from another workflow.

| Data | Columns |
| --- | --- |
| Identity and population | `municipality_code`, `year`, `population`, `population_growth_pct` |
| Break flags | `census_break`, `territorial_break`, `housing_method_break` |
| Exposure and accounting | `rate_population`, `denominator_basis`, `opening_transition_residual`, `population_accounting_residual` |
| Natural change and migration | `natural_change`, `net_migration`, `immigration`, `emigration`, `natural_per_1000`, `migration_per_1000` |
| Housing | `completed_dwellings`, `dwellings_per_1000` |
| Age structure | `age_0_14_pct`, `age_15_64_pct`, `age_65_plus_pct`, `average_age` |

**Opening stock.** Provide a UTF-8 CSV with the header
`municipality_code,reference_date,method,sex,age,population`. Include one row for each
combination of `male` and `female` with ages 0 through 100. Age 100 includes ages
100 and above. Counts must be finite and nonnegative. Every row must match the focus
code, the last complete year's date (`YYYY-12-31`) and `model.opening_method`.
Record the source vintage and reconstruction method. Observed population totals and
the reconstructed age-by-sex stock have different roles even when their totals agree.

**Scenario schedules.** Provide JSON with `municipality_code`, `opening_year` and
`scenarios`, a mapping from scenario name to schedule. The opening year must match
`periods.last_complete_year`. Use the shape produced by
[`cohort_projection.schedule_record`](../src/municipal_framework/cohort_projection.py).
The current CLI uses the same schedule for each projected year within a scenario.

| Field in a schedule | Expected data |
| --- | --- |
| `fertility` | Mapping from ages 15–49 to nonnegative annual rates for women at those ages |
| `mortality` | Annual death probabilities from 0 to 1 for every `sex:age` cell |
| `female_birth_share` | Fraction from 0 to 1 |
| `flows` | Counts for `domestic_arrivals`, `domestic_departures`, `international_arrivals` and `international_departures`, each in age-band order 0–14, 15–64, 65+ |
| `arrival_shape` | Nonnegative `sex:age` weights with positive mass in each receiving age band |

A scenario record with a `status` field is skipped. Supply at least one usable schedule.
The horizon `model.end_year` must be later than the opening year.

## 2. Run and inspect the analysis

```sh
municipal-framework analyse municipality.yaml --out analysis
```

With `--out` omitted, the command uses `workspace.root` relative to the profile
directory. Use a separate output directory from the input files, preferably a fresh
directory for each run you intend to archive.

| File | Contents |
| --- | --- |
| `annual.csv` | Annual rows for the supplied municipalities, including the preceding year when present |
| `comparison.csv` | Selected population and migration indicators across configured periods, with comparison group and coverage details |
| `peer_membership.csv` | Annual membership of the dynamic and fixed size-band groups, when there are members |
| `projection.csv` | Annual scenario population balances, from the year after opening through the horizon |
| `projection_groups.csv` | Scenario population by the model's reported age and sex groupings |
| `evidence.json` | Input metadata and hashes, output hashes, methodology and selectors for the observed opening-year population and each scenario endpoint |

Dynamic size-band membership follows each year's population. Fixed size-band
membership uses population before the comparison period. The named groups use their
declared members. Preserve the coverage counts when interpreting results. A blank
value represents an unavailable result. A projection is conditional on its opening
stock and assumptions.

## 3. Build a local review site

```sh
municipal-framework publish municipality.yaml --analysis analysis --out local-site
```

Use a new or empty output directory. The command checks the municipality code and
the output hashes recorded in `evidence.json`. Use the same profile that produced the
analysis. Open `local-site/index.html` for the Czech population and migration explorer
and `local-site/tisk.html` for the print view. The site includes comparison and
projection CSV downloads, the evidence file, browser assets and licence files.

The candidate's `manifest.json` records output hashes and the status
`review_candidate` with `publisher_authorized: false`. Before any external release,
the municipality project reviews the exact distribution, scope, source attribution and
reuse rights and records the relevant human approvals. The [publication skill](../.agents/skills/municipal-publication/SKILL.md)
describes that process.

### Build a site from autonomous demography

`publish-demography` is deprecated. Prefer a demography-only composition run (composition
contract 2.1.0 supports any meaningful subset of the domains, including demography
alone and history-only demography) published with `publish-composition`:

```sh
municipal-framework compose Telč --domains demography --to 2040 \
  --runs-root runs --out runs/composition-telc
municipal-framework publish-composition runs/composition-telc --out site/telc
```

For an existing autonomous demography run, pass `--runs-root` containing it (or an
explicit `--demography-run`) to `compose`, then publish the composition run. The legacy
compatibility path still works for older runs:

```sh
municipal-framework publish-demography runs/telc --out site/telc
```

Pass the run directory containing `checkpoint.json`, not its fingerprinted result
subdirectory. The builder checks the completed checkpoint and every recorded output
hash. It uses the already calculated results, without fetching or recalibrating sources.
Observation-only runs and runs with unavailable projections produce a historical site.
Choose an empty directory outside the run.

When the upstream demography run contains `projection_groups.csv`, composition evidence
adds validated conditional age-composition findings (namespace `demography:AGE-*`) for
all source age groups and scenarios in the effective horizon. The composer validates the
`YYYY-12-31` reference date, compares `sex=all` with `male+female`, checks the total
against `projection.csv` at the same date, verifies `0–14 + 15–64 + 65+ = total` and
reconciles aligned policy groups with complete five-year bands. Derived children 0–14
come only from the three non-overlapping policy bands (with a five-year fallback) and
are cross-checked against the five-year 0–14 bands. Input statuses use the composition
consumption policy, so unknown or restricted statuses are never upgraded by aggregation
or change findings; unusable results retain values as null, the reason and complete
input-finding lineage. `sex=all` rows are consumed once and overlapping groups are never
added together. Missing values stay null and observed zeros stay zero. Findings carry
resolved source-record IDs from the verified demography manifest, specific row keys and
namespaced input-finding lineage; incomplete inputs are marked by actual coverage.

`fiskalni-scenare.html` shows the difference in shared taxes year by year: a chart of
scenarios that differ in migration and births, and a table with every year and scenario. A year
known only by its bounds is in the table, not in the chart. The overview ends with
the last year of every scenario in all topics. The former `souvislosti.html` leads there.

On `fiskalni-scenare.html`, `publish-composition` adds “Jak výsledek závisí na
předpokladech?” from admitted fiscal sensitivity findings (`conditional_sensitivity`)
at the effective horizon. It covers real tax-base growth, the legislative regime, the
school criterion and employment, always as a difference against the core fiscal scenario
of the same demographic scenario, separately from the demographic effect against the
constant-population baseline. Each group states its comparison basis; variants are never
summed. The default view uses the reference demographic scenario, offers all actually
available scenarios and variants, shows actual availability counts before opening the
selection panel, provides a clear diverging bar chart with signed CZK impacts, exact
tables, a no-JavaScript full table, CSV and evidence-linked municipal explanation.
Tax-base/school/employment inputs and modelled revenue state the 2025 real price basis and
period. If the composition horizon is shorter than the upstream fiscal horizon, cumulative
sensitivity findings are never transplanted: they are recomputed from verified annual
`sensitivity.csv` rows clipped to the effective horizon, with annual findings in
`derived_from`, explicit aggregation metadata, unit/price-basis fields and a composition/
publication aggregation integrity check. Expected missing annual years remain
`partial_unavailable` with actual available/missing-year coverage and lineage; broken
references remain integrity errors. Static and interactive interval bars use the true
lower/upper bounds around a visible zero axis, and selected CSV downloads share the
same canonical fields and actual status/consumption values as the full CSV. The overview page includes a short link to this
question in coordination with the overview question links.

On `obyvatelstvo.html` this produces the section “Jak se změní věk obyvatel?” with
three rounded changes and a clear default chart for children 0–14, residents 15–64 and
seniors 65+ in the reference scenario, controls for the other actually available groups, scenarios
and in-horizon period, a wrapping accessible HTML legend with unique color/dash styles,
explicit overlap warnings, exact tables for the selected range and a full no-JavaScript
table of all available groups/scenarios. The downloadable
`data/vekove-slozeni.csv` is clipped to the effective horizon and keeps unavailable
cells blank. An evidence-linked municipality explanation, the overview card with a
direct link to the section and the school-age-versus-pupils/service-demand boundary are
part of the publication and registers.

On `potreba-bydleni.html` the main housing result states which household profile it
uses and that no dwelling losses are assumed, with a column for each other household
variant. Before the numbers, the section “Proč potřeba bytů závisí na velikosti
domácností?” explains why the need can stay or grow when the population falls, and shows
all household variants year by year in a chart, an exact table and CSV (issue #112). “Jak výsledek závisí na dalších předpokladech?”
lists the numerical housing sensitivities, including dwelling losses (issue #31). The
overview page links to both sections.

On `bydleni.html` the section “Jaké domácnosti tu žijí a v jakých bytech?” presents
household composition and size and occupied dwellings by legal reason of use, floor area
and habitable rooms from Census 2021 (issue #32), with shares of all households or all
occupied dwellings including unknown answers, exact tables without JavaScript,
`data/domacnosti-a-byty-scitani-2021.csv` and a separate, collapsed and only indicative
comparison with Census 2011. The overview page links to this section.

On `uzemi.html` the section “Kolik budov a bytů je v jednotlivých částech obce?” (issue
#34) compares registered buildings and dwellings across the official municipality parts:
dwellings per part as a chart, a table with buildings, residential buildings, registered
dwellings and their share of the municipal total, buildings by type behind a disclosure,
and `data/budovy-a-byty-podle-casti-obce.csv`. Buildings the register assigns to no part
are a separate row, never distributed between parts, and the parts are reconciled with the
municipal totals. Registered dwellings are not occupied dwellings or population. Spatial
evidence now also carries dwelling-count observed and missing counts per building
statistics row; with older spatial runs the per-part missing count is stated as
unavailable and only the municipal attribute coverage is shown.

When the composition includes `services` (issue #47), `sluzby.html` shows how many
registered schools, doctors' surgeries and pharmacies each municipality part has, the
straight-line distance to the nearest one (inside or outside the municipality), school
capacity per school and, with demography scenarios, the scenario number of children of
kindergarten and basic-school age next to that capacity as context only. The map shows
the services in the municipality as point layers; health-provider names are not
published. Values are in `data/skoly-lekari-lekarny-podle-casti-obce.csv`.

When the composition includes `commuting` (issue #46), `dojizdka.html` (topic „Lidé“)
shows where the employed residents, pupils and students worked or studied on the census
day 26 March 2021 (at home, elsewhere in the municipality, another municipality,
abroad, without a fixed workplace, unknown), the inbound commuters from other Czech
municipalities and the inter-municipal balance, and the ten most frequent destinations
and origins as charts with exact tables (the rest as one aggregate row, withheld when
any value is unavailable). Values are in `data/dojizdka-do-prace-a-skol-2021.csv`.

When the composition includes `transport` (issue #55), `spojeni.html` (topic „Lidé“)
shows for the representative working day and Sunday the number of scheduled
connections (direct and with one transfer), the first and last departure and the
shortest travel time from the municipality to each destination and back, and from each
municipality part. Parts without a mapped stop show a dash. Values are in
`data/spojeni-verejnou-dopravou.csv`.

When the composition includes `waste` (issue #74), `odpady.html` (topic „Lidé“) shows
total and mixed waste per resident by year, separated materials, and expenditure, revenue
and the net contribution, each next to the median of similar municipalities where enough
of them have a value. Notes appear only when they apply to the municipality. Values are
in `data/odpady.csv`.

On `kapacita.html` the section “Které plochy se do kapacity počítají?” (issue #33)
counts all effective plan areas by residential opportunity category, with gross area for
every category and overlap-allocated unique area for the categories that contribute
capacity, a breakdown by functional use, and a filterable, sortable list of the modelled
areas with central gross new-build capacity, the low–high scenario range, additional
dwellings (exact or bounded), the status of area-specific rules and links to the map
(`mapy.html?plocha=CODE` selects the area) and to the verified area-specific conditions.
Everything is readable without JavaScript and exported to `data/kapacita-plochy.csv`. The
spatial-capacity evidence now also carries category areas and per-area classification,
gross and unique area and low/high scenario capacity. Composition pages reference local
stylesheets and scripts with a content fingerprint (`styles.css?v=…`) so a static host
cannot serve an outdated cached asset with an updated page.

On `finance.html` the section “Na co obec vydává peníze?” shows actual municipal
expenditure by service function (issue #30) for each fully reconciled year: the latest
year by default with a year selector, current and capital spending as separate bar
segments, exact tables for the selected year and all years without JavaScript, and
`data/vydaje-podle-oblasti.csv`. Approved and amended budgets and transfers between the
municipality's own accounts are excluded, and a year whose function sum differs from
consolidated expenditure says so. The overview page links to this section.

The composition publisher renders the same verified domestic-migration chart, tables,
source links, CSV extracts (`data/domestic-migration.csv` and
`data/domestic-migration-coverage.csv`), claims and distribution-inventory components on
the demography page when the upstream demography run contains those outputs. Migration
analytical findings are consolidated under the `demography:` namespace and gated by the
composition consumption policy; publication claims reference usable finding IDs and
multi-year totals are checked against the sum of their annual findings. Tables retain
explicitly documented values from partial directional coverage with a visible coverage
limitation, while the chart uses only complete comparable coverage in both directions. The legacy
`publish-demography` site contains historical and scenario explorers, a reconstructed
opening age pyramid when available, numerical tables, the deterministic report,
diagnostics, source references and downloadable evidence. When the run contains the
verified Mobilita internal-migration outputs, the site adds the Czech section “Odkud se lidé
stěhují a kam odcházejí?”. A static offline grouped bar chart shows up to eight
municipalities with verified values in both directions for all displayed years, sorted by
the combined total and then by municipality code; missing comparable data leaves a short
explanation. One collapsed table below it gives arrivals, departures and their difference
for up to fifteen municipalities, with the coverage, the verified source links and the
complete CSV downloads. A difference is given only when both directions cover the same
years; rows with other years name them. Municipalities that share their name keep their
code. Table and chart source links point to
the pinned annual API responses used for the displayed numbers and to `/TimeInfo` as the
evidence of available years. Missing source rows are not treated as zeros.

With `international_migration.csv` in the demography run, the population page also has the
section “Kolik lidí přichází z ciziny a kolik do ní odchází?” with a chart, an annual table and
`data/international-migration.csv`. It shows only years in which both directions are known.
Older demography runs do not have the file, and their website stays without the section.
A municipality with a documented partial subtotal remains in the ranking with
its per-municipality coverage label; missing years stay unknown. `publish-demography`
also writes `claim-register.csv` with the provenance of displayed migration values and
CSV files and `distribution-inventory.json` with component- and file-level rights
assessment status. `tisk.html` is readable without scripts.
Only selected municipal outputs are copied, not the source cache or national tables.
Displayed figures may be rounded; the original CSV files retain exact values.

To include a separately written, reviewed-for-scope AI interpretation:

```sh
municipal-framework publish-composition runs/composition-telc --out site/telc-with-comment \
  --interpretation analysis/interpretation.md --ai-tool Codex
```

Use the actual agent name (repeat `--ai-tool` for multiple tools). Only pass material
intended for the review site; private review notes, raw sources and approval records
should remain outside it. Markdown rendering supports simple headings, tables, lists,
emphasis and safe links, not embedded scripts or arbitrary HTML.

The manifest pins the input fingerprint, copied analysis hashes, optional interpretation
hash and all generated files. The same inputs produce the same site bytes. Review
the generated site, rights, AI disclosure and publisher details before external
distribution. See [composition publication and release](autonomous-composition.md#publication-of-a-validated-composition).

### Generate a composition website

```sh
municipal-framework publish-composition runs/composition --out site/composition
```

`publish-composition RUN --out SITE` builds a local Czech website from a
validated `compose` run supporting any meaningful subset of the analytical domains.
Pass the composition run directory containing `checkpoint.json`, not its fingerprinted
result directory. The publication verifies the composition contract `2.1.0`, checkpoint
and analytical hashes/fingerprint, selected domain identities, geospatial contracts and
any located validated upstream runs before writing a new or empty directory outside RUN.
It never downloads sources, executes analytical workflows or recalculates indicators.

Pages and navigation are generated only for the selected domains, with a municipal
overview, domain sections, optional cross-domain scenario linkage, methodology/rights page and an offline interactive map when verified EPSG:4326 web
layers from phases 8A–8D are available. Charts and tables are generated from usable gated
values; rejected/unavailable/unknown values are blank or omitted, observed zero is
preserved, conditional bounds remain bounds, and unavailable plan geometry/capacity never
produces fabricated development areas or capacity maps. Annual scenario charts, JSON/JS
datasets, exact tables and exports are clipped to the effective composition horizon
even when retained upstream dependencies run longer. The site uses a reusable wide layout,
readable wrapping tables with keyboard-accessible local scrolling, compact Czech
cross-domain tables, collapsed verification details, non-script exact tables for every
material chart, and scenario catalogues/glossary from pinned inputs (raw IDs stay in
registers and technical details). Capacity-demand comparisons are published only for
compatible selected validated housing-demand identities and the effective composition
horizon; on shorter horizons upstream comparisons are withheld without transplanting or
rescaling while static capacity stays usable. Rendered browser acceptance at 390, 768 and
1280/1440 px, keyboard, disabled JavaScript and offline is required before
delivery.

Reader pages keep the evidence layer quiet: each block of values has one source line
(data providers and a link to the method page) with evidence IDs in `data-evidence`,
key figures and prose use rounded values (“512 mil. Kč”, areas in hectares) while
tables, tooltips, CSV and registers stay exact, and prominent caveat boxes are reserved
for limitations that change how a section is read; method facts and unavailable results
use quieter notes. The publication check `reader_text_editorial` fails the build when
reader text shows internal identifiers or working terms (for example `rud-145-2026`,
baseline, proxy), repeats a general sentence on a page, exceeds one caveat box per section
(four per page) or shows unrounded numbers in prose. The methodology page remains the
technical layer and is checked only for the caveat budget.

Navigation groups the pages into six reader topics (Přehled, Lidé, Bydlení, Peníze obce,
Území, O datech) with a sub-navigation inside a topic; page URLs do not change. Each topic
page opens with its reader question as the heading and one short intro, lists its
sections only when it has more than three, and keeps tables free of empty status columns,
digit-grouped years and ranges such as "85–—"; the editorial check enforces the table
rules on every page. Topic pages are limited to 2 500 words visible on first render
(collapsed `<details>` and chart labels do not count; the methodology page is exempt);
long exact-value tables and secondary catalogues start collapsed in native disclosures,
so they stay complete without JavaScript.

An optional separate AI interpretation can be attached with the actual tool name:

```sh
municipal-framework publish-composition runs/composition --out site/composition   --interpretation analysis/interpretation.md --ai-tool Codex
```

The deterministic analysis, optional AI interpretation and pending human approval remain
separate. The site includes `manifest.json`, `distribution-inventory.json` (component
rights, licence obligations, excluded raw/private/unresolved components), `ATTRIBUTION.md`,
`publication-validation.json`, `claim-register.csv`, `finding-register.csv`,
`evidence-public.json` and gated data extracts. By default the manifest records
`status: generated` and `publisher_authorized: false`. Check the website in this form
before supplying the owner record for release. Deployment is separate.

### Common setup errors

| What you see | What to check |
| --- | --- |
| The example profile fails at `inputs` | Add all three prepared inputs with their metadata. The example shows the profile layout. |
| A source checksum differs | Confirm the selected file and source version against the municipality's source manifest. Update the digest only for an intentional input change. |
| A focus or peer series is missing | Check the municipality codes, their representation in Parquet and coverage for the configured years. |
| No usable schedule is available | Supply a scenario with complete parameters and without an unavailable status record. |
| Publication cannot load licence files | Run the CLI from a regular package or wheel installation. The site copies licence texts from the installed distribution metadata. |
| Publication rejects the output location | Pass a new or empty directory separate from the analysis directory. |

## Review documents independently

Install the `audit` extra for PDF text extraction. Use pinned local PDFs with a text
layer, or plain-text files with form feeds between pages. Set each checksum variable
to the lowercase SHA-256 digest of the corresponding file.

```sh
municipal-framework audit-extract plan.pdf --document-id PLAN \
  --sha256 "$PLAN_SHA256" --out claims.json

municipal-framework audit-compare plan.pdf reference.pdf \
  --target-sha256 "$PLAN_SHA256" --source-sha256 "$REFERENCE_SHA256" \
  --out matches.json
```

Extraction records candidate passages and their locations. Comparison produces
candidate matches. Verify them in the original documents and use the case's evidence
and counterevidence to assess the claims. Use the
[evidence review skill](../.agents/skills/municipal-evidence-review/SKILL.md)
for independent review and interpretation.

## Validate a strategy and implementation programme

Supply the municipality's own evidence registry, strategy and implementation records.
[`strategic_framework.validate`](../src/municipal_framework/strategic_framework.py)
checks strategy links and prerequisites.
[`strategic_implementation.compile_actions`](../src/municipal_framework/strategic_implementation.py)
compiles actions using the supplied objectives, measures, indicators and evidence IDs.
The [synthetic strategy test](../tests/test_strategy.py) shows the required objects
and a failure case. This workflow can start from an existing evidence baseline.

## Repeat a run

Archive the profile, exact input files and source manifests, schema version, skill
versions if used, framework wheel and its digest, exact installed dependency versions,
and output hashes. To package a versioned wheel from a checkout, run
`python -m pip wheel --no-deps .` and install the resulting file in a separate
environment. When upgrading, run the old and new environments on identical inputs
and compare the resulting tables, evidence selectors and site files.
