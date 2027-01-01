# Composition publication procedure

## Input boundary

`municipal-framework publish-composition RUN --out SITE` consumes an existing validated
`compose` run (contract `2.1.0`), never raw downloads or analytical execution. Verify the
checkpoint, analytical fingerprint and file inventory, manifest/validation/evidence/run
identity agreement, zero hard contradictions, evidence integrity, selected domain
fingerprints, geospatial contracts and any located upstream validated domain runs before
rendering. Reject a terminally failed, tampered or inconsistent input. Build only into a
new or empty directory outside RUN.

The composition fail-closed policy is authoritative. Publish only usable findings and
gated highlights/indicators/linkage; rejected/unavailable/unknown values never become
facts or zero. Preserve observed zero, conditional and bounded status, effective horizon,
original evidence IDs, source lineage, limitations and unavailable areas. Capacity-demand
comparisons are shown only when the composition manifest admits consumable matching rows
at the effective horizon; for a shorter effective horizon withhold upstream comparisons
and do not transplant or rescale them, while static capacity stays usable. Never publish
raw upstream CSV rows that could contain rejected values not admitted by composition.

## Pages, figures and maps

Generate a coherent Czech static site only for selected domains, plus overview, optional
cross-domain scenario page, maps when verified geospatial layers exist, and methodology. Use the shared page/table/explorer/static-SVG/browser assets; no external
framework, tiles, CDN or network service is needed. Every chart and map has an exact
numerical or text alternative. Every explorer states below the chart how many
indicators (and, for scenario explorers, how many scenarios shown out of how many) it
offers, computed from its dataset. Single-municipality explorers render their exact
tables from the same dataset with `_dataset_exact_tables`, one collapsed
`Zobrazit přesné hodnoty` disclosure per topic group; rendering fails when a chart
indicator has no table group, so a new metric cannot ship without exact values. The
finance page adds a plain-language guide to its metrics with links to each group, and
the overview links to the domestic origin/destination migration section when it has
coverage. Label observations, reconstructed inputs, conditional
scenarios, bounds and contextual comparisons distinctly. Do not list thousands of raw
findings in the reading flow; provide summaries, claim and finding registers and a usable
evidence subset download.

Maps use verified upstream EPSG:4326 web GeoJSON layers only after upstream checkpoint and
contract verification. Presentation geometry may be deterministically simplified in SVG
coordinates with documented tolerance; authoritative EPSG:5514 geometry stays untouched
and areas are never recomputed from simplified geometry. Show layer controls, legend,
feature metadata, source/reference dates, coverage limitations and methodology. If
effective plan geometry or capacity is unavailable, omit those layers and explain why;
never fabricate development areas or capacity maps. When verified constraint geometry is
available even without an effective plan, show the verified constraint layers while
omitting only unverified plan/capacity layers and explaining the edition's actual scope.

Make the map the main page content: short title/lead immediately followed by the map,
with long intros, full catalogues, source tables and descriptions below it or in
collapsible details. On desktop the map takes most width with the layer panel and detail
beside it; on mobile (breakpoint 959 px) show the map first with a visible “Vrstvy”
button, at least 300 px of the map visible at 390×844 px, a compact legend of enabled
layers, and layers/detail panels opening as a compact stack beside/below the map; layer
toggles and opening/closing panels must preserve map view/zoom. Keep page scrolling
normal around the map on touch devices. Provide offline search “Najít místo nebo plochu”
generated from actually available verified names: territorial units (municipality,
cadastral districts, settlement units) and verified plan-area names/codes; always name
the result type in the suggestion list; selecting a result enables its layer, zooms and
highlights the feature. Never present address or parcel-number search without a verified
index (here explicitly unavailable, not fabricated).

Derive plan/housing presentation layers from verified data at build time: “Územní plán”
shows all applicable plan areas; “Plochy s přípustným bydlením” contains only features
with verified residential eligibility (`yes`) and usable accepted status; conditional
eligibility is a separate layer (“Plochy s podmíněnou přípustností bydlení”); within
permitted housing distinguish existing stabilized residential areas, development and
redevelopment by pattern/outline and legend labels; never show non-eligible/agricultural
or rejected/unavailable features under the housing switch. “Plochy posuzované pro
výstavbu” comes from the verified capacity model layer and, where the verified inventory
documents it, the selected feature detail explains why the area entered the capacity
model. Read verified inventory enrichment (eligibility status, conditions, capacity
inclusion reason, coverage status) without exposing private paths.

Split the monolithic `constraint_layers` presentation layer at build time from existing
verified source/layer identifiers for every municipality: top-of-panel controls offer
housing/construction, “Aktivní zóna záplavového území”, “Záplavové území Q100” and
agricultural soil protection; Q5/Q20 and all other constraints live in a collapsible
advanced offer. Never offer a switch for a layer without verified features; distinguish
missing/unavailable/partial coverage from verified absence using verified coverage
metadata, and never substitute build date or planning as-of date for a constraint
layer's validity. Flood layers with undated sources must explicitly say so; soil
features show the protection class (“třída ochrany půdy”) and BPEJ code only where
documented in that feature's data. Layers toggle independently and combine with plan,
housing and capacity areas using translucent fills and distinct SVG patterns/outline
dash/width (including soil classes I/II) so plan outlines and overlays remain visible.
The legend near the map is brief and lists only currently enabled layers (with per-class
soil/housing entries). Clicking the map must list all visible verified features at that
point (including a plan area beneath flood layers) in a clear selectable list; feature
detail order is name and area kind, what is shown here, input/coverage status, source and
date, with official codes/methodical data inside collapsed details. Call overlap
“vizuální překryv” (not a legal conclusion); legal conclusions/buildability must come
from the verified inputs. Keyboard users get one map tab stop (no per-polygon tab stops),
search results and hit-list buttons, keyboard map selection (Enter at map centre), and
focus return when closing detail/layers panels; verify Tab traversal and focus return.
Use one zoom-in step for +/− buttons, +/− keys and double-click (scale +15–20 %; use the
reciprocal view-width factor for zoom-out so + then − restores the view). Derive wheel and
trackpad zoom from movement magnitude (including `deltaMode` lines/pages), clamp and batch
rapid events in `requestAnimationFrame` for smooth small changes without jumps, and keep
the map point under the cursor for wheel/trackpad or the gesture midpoint for two-finger
pinch. Enable wheel/trackpad zoom whenever the pointer is over the map stage, without a
toggle button; outside the map the wheel scrolls the page normally and leaves the map view
unchanged. Support macOS trackpad pinch (ctrl+wheel) and Safari gesture events, and keep
touch pinch responsive. Verify hover wheel zoom with cursor anchoring, page scrolling
outside the map, small trackpad deltas, buttons/keys/double-click and pinch midpoint in
a rendered browser.
Server-render the static no-JS map with a legend matching displayed layers, readable
availability overview, descriptions and catalogue. Add regressions for housing flag/
status filtering (Litovel 396 yes / 412 conditional / 689 no; agricultural area excluded),
search-index scope (no address/parcel index), splitting existing constraint features,
missing/absent layers, BPEJ code conditional display and pattern/legend contracts; verify
rendered Litovel and Mohelnice (missing plan geometry) at 390/768/1440 px offline.

## Effective horizon, legibility and reader explanation

Apply one shared effective-horizon and accepted scenario/row/metric scope filter to every
projection or scenario series emitted by the publisher: demography and housing-demand
annual charts, JSON/JS datasets, exact tables, data exports, evidence references,
captions and scope boxes. Never group annual upstream rows from the entire
dependency run when the effective composition horizon is shorter. Keep unavailable
values null, preserve genuine zeros and keep independent static capacity and historical
observations available. Add regressions that render retained longer-horizon dependencies
into a shorter-horizon publication as well as positive same-horizon and history-only cases.

Pages must stay legible at ordinary desktop and mobile widths. Do not apply page-wide
arbitrary word breaking or squeeze text cells into one-character columns. Keep prose
within a comfortable measure in a wider data container; let text wrap naturally while
numeric cells stay nowrap; give numeric headers a separate wrapping class; provide a
keyboard-focusable, named, locally scrollable table wrapper with a visible scroll hint;
and give wide or long-text tables readable minimum column widths. Split cross-domain
scenario content into compact domain-specific tables sharing scenario identity, label
static capacity as independent of demographic scenarios and name the selected capacity
scenario explicitly (central). Keep reader-facing consistency summaries concise and
Czech; put raw check IDs, English policies and technical diagnostics inside collapsed
verification details or downloadable registers.

Every material chart needs an honest non-script alternative: a readable summary and an
exact scoped table (including all displayed annual series), not only endpoint rows.

Explain scenarios beside results and controls using one verified Czech catalogue that
reuses the canonical demographic labels and reads the actual pinned inputs
(`scenario_parameters.json`, housing-demand `parameters.json`/definitions, fiscal
parameters/legislative basis and capacity assumptions). Distinguish demographic, housing
assumption/stock, fiscal legal/tax-base sensitivity and capacity families; provide
purpose, reference case, opening population/date, calibration years, migration inputs,
fertility/mortality/age-structure changes, numeric household/stock/legislation/tax-base/
capacity parameters, realization/delivery/residents-per-dwelling values and
effective-horizon results; state explicitly when an input is missing. Define specialist
terms in plain Czech and keep raw scenario identifiers in registers, data or optional
collapsed technical details rather than primary narrative. Preserve separate AI
interpretation and do not invent parameters or municipality-specific text.

## Reading experience for non-experts

Present the evidence as a modern, calm municipal data portal rather than a bare
document: branded sticky header and visible navigation (wrapping on desktop,
horizontally scrollable on mobile), a clear overview hero with the most important
plain-language result and topic links, a short "How to read this page" guide
(summary first, scenarios are not forecasts, uncertainty and missing values are
marked), modern cards for results/overviews/scenarios/caveats, rounded readable
tables and charts, and clear focus states. On each domain page give
a short visible "Srozumitelně" box answering the basic question in everyday Czech,
stating what the figures do and do not mean, with a direct link to the glossary;
use meaning-based scope labels, humanize technical statuses, and keep expert detail
available through topic chips, collapsed verification details and the methodology
page. Do not depend on external fonts, CDNs, scripts or network requests. On the
overview, the first population chart must show actual observed history first and
keep conditional scenarios visually separate (distinct band/divider, solid
observed line versus scenario lines, separate exact tables). Also show observed
immigration/emigration history in a line chart with its exact table and the annual
arrivals/departures of every scenario in one table on the population page, and use time-series line charts for housing occupancy,
occupied dwellings and cumulative new construction instead of end-state bar
charts. Interactive maps
must zoom toward the pointer and smoothly support drag/pinch pan and zoom with
clear instructions; map detail property names/values stay translated or wrapped
so left/right detail columns never overlap.

For conditional age composition (issue #28), render the validated
`demography:AGE-*` findings on `obyvatelstvo.html` as “Jak se změní věk obyvatel?”:
rounded changes of the three main groups, default chart and exact table for children 0–14, residents 15–64 and seniors
65+ in the reference scenario; controls with actual counts of displayed/available
groups and scenarios, a “Vybrat věkové skupiny” control, a wrapping accessible HTML
legend with unique color/dash styles, overlap warning without an additive total,
selected-range exact table, no-JS all-values table and horizon-clipped
`data/vekove-slozeni.csv`; findings must resolve verified demography source records and
carry row keys plus namespaced input-finding lineage. Link overview numbers and prose to findings, and state that
school-age residents are not pupils and age structure is not actual service demand.

For expenditure by service function (issue #30), render “Na co obec vydává peníze?”
(`#vydaje-podle-oblasti`) on `finance.html` only from usable `finance:FIN-FUNCTION-*`
findings and only for years with a usable reconciliation finding: latest complete year
by default, a script-revealed year selector over pre-rendered years (no browser
computation), wrapping HTML bars with current and capital spending as separate
segments and written values, functions without spending named rather than drawn, a
per-year exact table, a no-JS all-years table and `data/vydaje-podle-oblasti.csv`.
State that only actual spending is shown (not approved or amended budgets), that
transfers between the municipality's own accounts (paragraph 6330) are excluded, that
amounts are nominal while the per-resident column uses constant prices of the stated
base year, and any year whose function sum differs from consolidated expenditure.
Gated values stay blank, never zero. Hidden years and closed disclosures do not count
toward the visible word budget. The overview page links to the section with a short
card naming the covered years and the largest function in the latest year.

For registered stock by municipality part (issue #34), `uzemi.html` renders “Kolik budov
a bytů je v jednotlivých částech obce?” (`#budovy-podle-casti-obce`) from the gated
composition highlight `registered_building_statistics_by_part` (official part codes and
names) and its `SPATIAL-BUILDING-municipality_part-*` findings. Only the municipality-part
level is used; cadastral districts and ZSJ are distinct geographies without building
statistics. Buildings without a registered part form their own row. Parts plus that row
are reconciled with the municipal row and a difference or an unverifiable sum is
disclosed. Residential buildings are an aggregate claim (`spatial_aggregate`, checked as
the sum of the family, apartment and other residential findings). The per-part count of
buildings without a dwelling count is shown only when its own finding exists; otherwise
the municipal `building_attribute_coverage.csv` coverage is cited. Shares never round a
non-zero value to 0 % or a partial one to 100 %. All values are in
`data/budovy-a-byty-podle-casti-obce.csv`; the overview links to the section.

For commuting (issue #46), a composition that includes `commuting` gets the page
`dojizdka.html` (topic „Lidé“) with “Dojížďka do práce a do školy při sčítání 2021”
(`#dojizdka-do-prace-a-skol`) from the gated composition highlight `commuting`
(`summary`, `flows`) and its `COMMUTING-*` findings. State the census day 26 March 2021
and never extrapolate it. Daily commuting is a dash where the census does not define it.
Inbound commuters living abroad are not covered, so the inbound total and the balance
stay limited. The ten most frequent destinations and origins are charts with exact
tables; the remainder is one `commuting_aggregate` row checked as the sum of its
findings and withheld per purpose when any value is unavailable. Flows are not jobs or
school places and never explain migration.

For public transport (issue #55), a composition that includes `transport` gets the page
`spojeni.html` (topic „Lidé“) with “Spojení veřejnou dopravou podle jízdních řádů”
(`#spojeni-verejnou-dopravou`) from the gated composition highlight `transport`
(`connections`, `destinations`, `representative_days`) and its `TRANSPORT-*` findings.
Name the representative days, show direct and transfer connections, first and last
departure and shortest time per destination and direction, and per municipality part;
a part without a mapped stop is a dash, never zero. Every value is one finding; times are
checked as minutes after midnight. State that scheduled supply on one day is not service
quality, punctuality, ridership or fares, the transfer rule, and any lines not counted.

For municipal waste (issue #74), a composition that includes `waste` gets the page
`odpady.html` (topic „Lidé“) from the gated highlight `waste` (`comparison`, `quantities`,
`finance`, `corrections`, `members`) and its `WASTE-*` findings. State the years covered
and the median only where enough similar municipalities have a value; otherwise say why the
comparison is missing. List the compared municipalities, never their single values or a
ranking; those findings are left out of `evidence-public.json` and marked in the register. Show reported and counted quantities when the publisher corrected them, and the
notes on possibly hidden costs, revenue above expenditure or no recorded fee only when they
apply. Never read a change in reports as a change in behaviour, and publish no cost per
tonne or judgement of the collection. Name VISOH2, Odpady v datech (CC BY 4.0) and MONITOR.

For the comparison with similar-sized municipalities nearby (issue #41), a composition
that includes `population-peers` gets the section “Jak si obec vede proti podobně velkým
obcím v okolí?” (`#srovnani-s-obcemi`) on `obyvatelstvo.html` from the gated highlight
`population-peers` (`selection`, `members`, `comparison`, `peer_series`) and its
`POPULATION-PEERS-*` findings. The section appears only with a usable peer count. The
chart shows the municipality with the peer median and interquartile band where enough
peers have a value, otherwise the named peer lines; one collapsed disclosure holds the
exact table of every metric and year, another the selection rule and the peer list with
district, distance and first-year population. State the peer count, band and radius,
disclose a territorial change of the municipality with its year, and describe the peers
as context, never as causes, targets or controls. The CSV
`data/srovnani-s-podobne-velkymi-obcemi.csv` holds the peer list, the comparison and any
named peer values.

For basic services (issue #47), a composition that includes `services` gets the page
`sluzby.html` (topic „Lidé“) with “Školy, ordinace a lékárny podle částí obce”
(`#skoly-lekari-lekarny`) from the gated composition highlight `services` (`counts`,
`accessibility`, `capacity`) and its `SERVICES-COUNT-*`, `SERVICES-DISTANCE-*` and
`SERVICES-CAPACITY-*` findings. Observed zero counts stay zero; a rejected or missing
distance is a dash and never takes part in “farthest part”. Distances are straight-line
from the dwelling-weighted part centroid and marked when the nearest service lies
outside the municipality. School capacity belongs to the whole school and is never split
between parts; the municipal total per school type is a `services_aggregate` claim
checked as the sum of the school findings and is withheld when any school lacks a
capacity. School capacity may be set next to the reference-scenario children aged 3–5
and 6–14 at the end of the first scenario year and the effective horizon, labelled as a
conditional context and never as unmet need. The map gets one point layer per service
type; health-provider names are never shown. All values are in
`data/skoly-lekari-lekarny-podle-casti-obce.csv`; the overview links to the section.

For capacity coverage (issue #33), `kapacita.html` renders “Které plochy se do kapacity
počítají?” (`#plochy-v-kapacite`) from admitted spatial-capacity findings only: the
`INV-CATEGORY-*` counts with gross area and known-area counts for every category, the
overlap-allocated unique area only where the allocation applies (never a zero for the
other categories), the `OPP-COVERAGE-*` breakdown by functional use (names read from the
published plan-area layer), and one row per modelled area from `RES-AREA-*` findings
(classification, gross and unique area, central gross new-build capacity, low/high
scenario capacity, exact additional dwellings or their bounds, area-specific rule status).
Verified area-specific conditions are listed once per rule with the areas they name,
including areas outside the model; a verified condition is never presented as satisfied.
A category sum that differs from the effective plan-area count, a missing category count
or an unreconciled breakdown is disclosed. The area table enhances to filtering and
sorting with `assets/capacity-areas.js` but stays complete without JavaScript; area codes
link to `mapy.html?plocha=CODE`, which selects the area on the map. All values are in
`data/kapacita-plochy.csv`. Local stylesheets and scripts are referenced with
`?v=<sha256 prefix>` of the published file.

For household and dwelling composition (issue #32), `bydleni.html` renders “Jaké
domácnosti tu žijí a v jakých bytech?” (`#domacnosti-a-byty`) from admitted housing
`census_observation` findings only, at the Census 2021 reference date. Each chart is one
complete partition of a validated total: households by composition (persons living alone,
couples and lone parents with and without dependent children, several families, other
multi-person households) and by size, and occupied dwellings by legal reason of use, floor
area and habitable rooms, with the census “nezjištěno” category kept last and included in
the share denominator. The official household-type hierarchy and the dependent-children
split are checked against their subtotals and never summed twice; a missing, gated or
non-reconciling block is withheld with a reason, not zero-filled. Observed zeros stay 0
and unpublished values stay “—”. Summed categories are registered as `census_aggregate`
claims (checked against the sum of their findings) and shares as `census_share`. Exact
tables (including the full type hierarchy with persons and mean size) work without
JavaScript, `data/domacnosti-a-byty-scitani-2021.csv` holds every value, and Census 2011
appears only in a collapsed limited view of values side by side, without a calculated
change, because 2011 detail uses the original territory and different definitions.

For household profiles and dwelling losses (issue #39), the housing-requirement page
states beside the main result which household profile the numbers use (with its horizon
persons per household) and, when the stock scenario's annual loss rate is 0, that no
dwelling is assumed to disappear (an assumption, not an observation), that a negative
requirement is not demolition and that zero gross construction follows from it. The main
table names the signed column “Změna počtu potřebných obydlených bytů” and adds a column
for each of the other household variants; when a value is negative, a sentence explains that it
counts currently occupied dwellings that would be left without residents if nothing else
adjusted, that the model has no feedback from a dwelling surplus to prices, migration or
space per person, and that it indicates pressure rather than empty dwellings. “Proč potřeba bytů závisí
na velikosti domácností?” (`#velikost-domacnosti`) stands before the numbers. It explains in
plain words why the need can stay or grow when the population falls, how the number of
residents per dwelling changed between the censuses, and what each household variant assumes
and gives. It shows all variants in one annual chart and table, says which one is the main one
and that none is a forecast, and warns when a variant ends below the sizes observed in 2021.
A table of all variants × scenarios is in `data/potreba-bytu-podle-domacnosti.csv`. For housing sensitivities (issue #31), “Jak
výsledek závisí na dalších předpokladech?” (`#citlivost-bydleni`) lists every horizon
sensitivity with changed and base assumption, occupied-dwelling and gross-construction
delta, keeps unavailable deltas as “nelze určit” with a reason and exports
`data/citlivost-potreby-bytu.csv`. Only values at exactly the effective horizon are used.

For fiscal assumption sensitivities (issue #29), render “Jak výsledek závisí na
předpokladech?” on `fiskalni-scenare.html` from admitted fiscal
`conditional_sensitivity` findings at the effective horizon: default reference
demographic scenario, directly selectable available scenarios and variants with actual
counts visible before opening the selection panel, grouped diverging impact chart with
explicit comparison basis per group (never a sum across variants or with the demographic
effect against constant population), exact selected table, full no-JS table, horizon-safe
CSV and evidence-linked explanation of sign, period, CZK unit and real price base.
Shorter horizons must recompute cumulative sensitivity findings from verified annual
rows with complete lineage/aggregation checks instead of reusing longer-horizon values.

## Reader text and the quiet evidence layer (issue #38)

Keep evidence complete but out of the reader's way. A block of displayed values gets one
`<p class="source-line" data-evidence="…">` naming the data providers and linking to the
method page; never list finding IDs, per-number “ověřeno” badges or per-card source
disclosures in reader text. IDs stay in `data-evidence`, the claim/finding registers,
`evidence-public.json` and collapsed technical details. Key-figure cards show a status
only when it changes the reading (limited, conditional, bounded, unavailable); a status
shared by all cards is stated once below them. Use three registers of note:
`_caveat_box` only for a limitation that changes how a section's numbers are read (at most
one per section, four per page), `_method_note` for factual method notes (price index,
reference dates, check counts, series breaks) and `_unavailable_note` for results missing
from the verified run. General statements are written once per page (`data-text-key`
blocks, identical paragraphs and the wide-table hint are deduplicated); catalogue cards
state values shared by most items once with explicit exceptions. Prose, key figures and
chart annotations use rounded values (`cz_compact`: “512 mil. Kč”, areas in ha); exact
values stay in tables, tooltips, CSV and claims. Reader text never shows internal codes
(`rud-145-2026` → “pravidla RUD podle vyhlášky č. 145/2026 Sb.”) or working terms
(baseline, proxy, findings, admitted); upstream texts are translated at render time
without changing analytical outputs. The `reader_text_editorial` publication check
(`publication_readability.py`) fails the build on internal identifiers or terms,
repeated prose sentences, caveat overruns and unrounded numbers in prose; the
methodology page is exempt except for the caveat budget.

Pages share one template. Primary navigation has six reader topics (Přehled, Lidé,
Bydlení, Peníze obce, Území, O datech) linking to the first published page of each topic;
a topic with several pages adds a sub-navigation (`nav.subnav`) on its pages. Page URLs
and anchors are unchanged and every published page is reachable from its topic. The
cross-domain page is a secondary view under Přehled. Each topic page has a topic eyebrow,
an H1 phrased as the reader's question, and one short intro with the plain answer, the
data period and exceptions in scope, and the glossary link (the domain lead, the
"Srozumitelně" box and the separate scope note are merged into it). "Na této stránce"
appears only for pages with more than three sections; the main result comes before
sensitivities and assumptions. Composition tables print years without digit grouping,
translate unit codes, omit status/unit columns that are empty in every row, state a
status shared by all rows once in the caption (validated statuses are not stated) and
write half-open bounds in words ("alespoň 85"); data columns keep their dashes because a
dash states that a value is unavailable. Charts put only commensurable quantities on one
axis (for example gross revenue and expenditure flows, with balances in words and in the
exact table) and money annotations are rounded. `reader_text_editorial` also fails on
all-empty status/unit columns, digit-grouped years and half-open ranges shown as
"85–—".

Topic pages stay within 2 500 visible words (the methodology page is exempt). Visible
means what a reader sees on first render: text inside closed `<details>` other than its
summary and labels inside SVG charts are not counted. Long exact-value tables (annual
scenario series, layer source overview) start collapsed in `details.exact-values`
("Zobrazit přesné roční hodnoty"), map layer cards show the layer's meaning with
coverage, validity and verification status in `details.layer-details`. The demographic
scenario catalogue is only on the methodology page; the population page links to it. Disclosures are native `<details>`, so every
exact value stays available without JavaScript. Coverage gaps are written as year ranges
("2011–2020 nedostupné"), and a coverage shared by every listed municipality is stated
once below the table. `reader_text_editorial` fails a topic page over the word
budget.

## Ordinary-reader homepage and derived indicators

The overview should answer ordinary residents' questions immediately after the hero:
show the headline observed state and reference scenario, four topic links, and the
first population chart visible without scrolling on a 390x844 viewport (move the
"How to read" guide below the first chart or collapse it). Keep observed history
visually separate from scenarios. Under the population chart explain the reference
scenario change from annual data (natural change, net migration and any residual or
missing components separately; never assign a residual or missing value to
migration automatically).

Compare internal migration with similar-sized municipalities using the validated
housing `annual_construction.csv` panel and the fixed cohort in
`peer_membership.csv`: take the latest three common complete observed years,
compute each municipality's sum of arrivals, departures and net migration divided
by the sum of midyear populations per 1,000, take the median of municipal rates,
exclude the focus municipality, incomplete/rejected/territorially incomparable
observations (never zero-substitute), and disclose period, selection rule and
included count. Compute this in one shared layer used by both the web page and a
CSV export and cover all new numbers with claims. Keep the scenario migration
table on the population page; the overview names only the main and the worst scenario.

In the housing section put the occupancy conclusion before the charts, use short
variant names in legends with full meanings beside the charts, and explain new
construction need separately (including whether stock-loss assumptions are
hypothetical). Fix direction wording relative to the stated baseline; never omit
the sign/direction. On the overview and capacity detail explain static gross
potential, conditional deliverable within the remaining overlap period and
remaining model new-construction requirement together, label their different
periods, keep "gross capacity minus requirement" with static capacity rather than
as a remaining-period comparison, and state that zero model requirement is not zero
demand. In the income section attach comparison basis, period and price year
directly to amounts.

## Evidence, rights and release

Create a claim register linking public figures/tables/findings to evidence IDs or
documented provenance, and a finding disposition register mapping all findings to public
locations or exclusion reasons. Include a component-level `distribution-inventory.json`
covering documents, derived datasets, geospatial presentation extracts, figures, software
assets, licences and obligations; record excluded raw archives, other municipalities,
private metadata/paths, personal data and unresolved/restricted components. Copy licence
texts and attribution. Generate the local website with public-facing wording. The manifest records
`status: generated` and `publisher_authorized: false` until owner approval.

## Interpretation and verification

Keep deterministic analysis, optional `--interpretation FILE --ai-tool NAME` and human
approval separate. Render the interpretation with the safe Markdown renderer; never inject
active HTML/script/URL schemes or invent recommendations, causal claims or feasibility
assessments.

Before delivery verify: composition/upstream hashes and identity; numerical claim
reconciliation against evidence; genuine reader-visible values covered by the claim
register (including annual tables, not only generic figure descriptions); effective-
horizon clipping across charts, datasets, exports and evidence; scenario catalogue
and specialist-term completeness against pinned inputs; no unusable/unavailable leakage
or withheld comparisons; resolved local links/anchors and offline assets; no external
runtime dependencies; no private paths/execution metadata; valid geospatial presentation
assets and availability gating; complete distribution inventory; and byte-identical
publication artifacts on
repeated generation and installed-wheel replay from equivalent analytical inputs. Then
perform actual rendered browser acceptance at 390/768/1280–1440 px, keyboard, disabled
JavaScript and offline, checking viewport overflow, narrow text columns,
inaccessible table content and clipped SVG labels on Litovel and Mohelnice 2040/2030 and
restricted subsets; record the rendered checks and never pass visual acceptance based on
static source inspection alone.
