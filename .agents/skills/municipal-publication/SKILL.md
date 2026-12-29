---
name: municipal-publication
description: Assemble or verify an evidence-first municipal publication from validated inputs. Use for public scope profiles, reproducible static editions, interactive data, rights, accessibility, AI disclosure and release gates.
metadata:
  version: "1.3.0"
---

# Evidence-first municipal publication

Start from authoritative outputs and an explicit publication scope. Prefer a
demography-only composition run (`municipal-framework compose <municipality> --domains
demography ... --out COMPOSITION_RUN`) published with
`municipal-framework publish-composition RUN --out SITE`; composition contract 2.1.0
supports any meaningful subset of the thirteen domains other than `waste`, including demography alone and
history-only demography. `publish-demography RUN --out SITE` is a deprecated
compatibility publisher for existing autonomous runs. Both accept `--interpretation FILE
--ai-tool NAME` for a separate AI narrative. Use the
actual agent name and an empty directory outside RUN. Check the manifest, links, rendered
values and maps. Check the print page for publication commands that provide one. Do not copy private review records, execution metadata or
filesystem paths into the site. For a prepared profile use
`municipal-framework publish PROFILE --analysis ANALYSIS --out SITE`. Analysis can be
published independently of an optional proposed strategy or audit. Apply scope during
generation and packaging to pages, links, downloads, print, software and attribution.
Follow the [composition publication procedure](references/composition-publication.md) for
validated multi-domain runs, including contract 2.1.0 fail-closed consumption, effective
horizon comparison withholding, maps, rights and distribution inventory.

- Catalog each material finding and scenario against a public location or a documented
  exclusion. Cover purpose, assumptions, baseline, mechanism, uncertainty and comparison.
- Publish one consistent Czech scenario catalogue and glossary from the canonical labels
  and pinned upstream inputs: distinguish demographic, housing assumption/stock, fiscal
  legal/tax-base and capacity scenario families; give purpose, reference case, opening
  state, calibration/reference years, numeric assumptions and effective-horizon result;
  disclose missing inputs explicitly instead of inventing parameters; keep raw scenario
  IDs in data, registers or collapsed technical details. Explain specialist terms in
  plain Czech beside results and link the local methodology anchors.
- Clip every annual scenario chart, JSON/JS dataset, table, export, caption
  and evidence reference to the effective composition horizon with one shared accepted
  scenario/row/metric filter. Retained longer-horizon dependencies must never leak later
  endpoints; preserve historical and independent static values. State scope metadata
  using the effective horizon.
- Maintain access to figures, maps, exact values and methods without relying on scripts.
  Every material chart needs an honest non-script exact table (including the displayed
  annual series). Validate numbers against outputs and check mobile, desktop and
  offline paths.
- Layout is a release-candidate criterion, not a CSS afterthought: use the reusable wide
  data container, natural word wrapping, nowrap numeric cells with separate wrapping
  numeric headers, readable column minima with locally scrollable keyboard-accessible
  table wrappers and a visible scroll hint, and compact domain-specific cross-domain
  tables. Put raw technical diagnostics and consistency policy identifiers behind
  collapsed verification details or downloadable registers. Check localized chart and
  SVG labels for clipping.
- Design for common readers without specialist knowledge as well as experts: use a
  modern, calm visual hierarchy (branded header, visible navigation, hero/overview
  guidance, readable cards/charts/tables, clear focus states), give a plain-language
  summary on the overview and a short "Srozumitelně" box on each domain page saying
  what question it answers and what the numbers do not mean, explain scenarios are
  not forecasts, define terms with links to the Czech glossary, and keep technical
  depth behind topic links and collapsed details. Avoid a plain document-like layout;
  keep charts/tables legible on mobile without relying on external
  fonts, scripts or network requests. On the overview, separate observed history
  from conditional scenarios in the first chart and in exact tables; interactive
  maps must put the map first (short title then map; mobile 390×844 shows at least
  300 px of map and a “Vrstvy” button), use offline search of verified names/codes
  with named result types (no address/parcel search without a verified index), list
  all visible features at a click, open compact layer/detail panels, return focus on
  close, keep map view across layer changes, split eligibility-filtered plan/housing/
  capacity and flood/soil/other layers with dynamic legend, patterns/translucency
  and source/status/coverage detail, never offer unverified layers, and keep static
  map/legend/availability readable without JavaScript.
- Perform actual rendered visual and editorial acceptance before delivery: render the
  generated site in a browser at mobile (390 px), tablet (768 px) and desktop
  (1280/1440 px), with JavaScript disabled and enabled and keyboard table navigation. Inspect
  representative scenario, financial, housing and map pages; detect viewport overflow, squeezed text columns, inaccessible table
  content and clipped SVG labels programmatically and by inspection. Do not mark visual
  acceptance as passed from static source inspection alone.
- Assess rights at component and spatial-layer level. Identify the actual distributed
  material, applicable rights, attribution and corresponding source obligations. See
  [licensing](references/distribution-and-licensing.md) and the [shared rights procedure](../../shared/public-sector-information-rights.md).
- Describe AI contribution, deterministic calculations, documented verification and
  interpretive limits. Keep pending approvals and workflow placeholders in technical or
  private review records. Validate the public candidate itself before approval, including
  downloadable narrative.
- The owner controls approval and deployment. Use the
  [release procedure](references/release-states.md) and independently verify the actual ZIP.
  The standalone command builds a local review candidate. The consuming project must
  supply its release record, products, licences and publishing destinations.
  Visitor analytics is optional and owner-supplied: pass `--analytics FILE` only with a
  configuration the owner provides (see docs/autonomous-composition.md); never add one
  on your own.
