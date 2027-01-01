# Charts on the published pages

All charts share one palette and one set of components (issue #66). Colours are defined
only as `--chart-*` custom properties in `assets/styles.css`. Do not add a colour, a bar
style or a separate legend to a page. `chart_components.py` computes the positions and
`templates/charts.html` holds the markup.

## Fixed meanings

| Token or mark | Meaning |
|---|---|
| `--chart-1`, `bar-main` | the municipality, or the first series |
| `--chart-2`, `bar-second` | the opposite or negative part: departures, decrease (hatched) |
| `--chart-3`, `bar-third` | another part of the same total: capital expenditure (hatched) |
| `--chart-2` to `--chart-7` | further series in this order; an interactive line past the seventh repeats them with a line pattern |
| `--chart-observed` | observed history next to scenarios |
| `--chart-context`, `bar-context`, `line-series-context`, `--chart-band` | median and middle half of similar municipalities |
| `bar-other` | the other scenarios next to one emphasised scenario |
| `line-main` | the main line of a chart, thicker, solid and over the others |
| `bar-unknown` | not determined or not counted (hatched grey) |
| `bar-range` | lower and upper bound, never an exact value (outlined) |
| `--chart-near`, `--chart-slower`, `--chart-much` | ordered steps from good to bad |

The order of `--chart-1` to `--chart-7` was checked for colour-blind readers on neighbouring
series. Colours never stand alone: values are written as text, hatching or dashes repeat the
distinction, and an exact table accompanies every chart.

## Inventory

| Chart | Pages | Renderer | Shared component |
|---|---|---|---|
| Single values and bounds | finance, housing, housing demand, territory, capacity, fiscal scenarios | `_value_bars` | `chart_components.bar_chart` |
| Census shares | housing | `_census_bars_html` | `amount_chart` |
| Dwellings, distances, plan areas, commuting flows | territory, services, capacity, commuting | page builders | `amount_chart` |
| Expenditure by function | finance | `_functional_bars_html` | `bar_chart` |
| Changes from a baseline | housing demand | page builders | `change_chart` |
| Occupied dwellings by scenario, main one emphasised | housing demand | `housing_answer` | `line_chart` and `change_chart` with `main` |
| What changes the number of dwellings to build | housing demand | `housing_influences` | `bar_chart` with `bar-range` |
| Dwellings to build by yearly loss | housing demand | `housing_construction` | `amount_chart` |
| Journeys by travel time | transport | `_transport_bars` | `bar_list` |
| Waste per resident by year | waste | `build_waste_page` | `chart_components.line_chart` |
| Municipality next to the median of similar ones | finance, waste | page builders | `comparison_chart` |
| Arrivals and departures by municipality | population | `migration_publication` | `bar_list` |
| Fiscal sensitivities | fiscal scenarios | `fiscal_sensitivity_publication`, `fiscal-sensitivity.js` | `bar_row` markup |
| Scenario selector | capacity | `ProfileChart` in `lvd.js` | `bar_row` markup |
| Explorer | population, finance, housing | `Explorer` in `lvd.js` | `drawLines` in `lvd.js` |
| Overview outlook and migration | overview, housing demand | `publication_outlook` | `chart_components.line_chart` |
| Age groups | population | `age_composition_publication`, `age-composition.js` | `line_chart` without scripts, `drawLines` with them |
| Age pyramid | population | `chart_components.pyramid`, `publication_demography` | `chart-fill-1`, `chart-fill-2` |

Maps keep their own layer colours and are not part of this palette.

Every line chart ends each line with a marker and its last value, except in a chart of
more than four lines with a main one, where only the main line has it and the others are in
the bars next to them; names are in the legend
below the chart, never shortened next to the line.

Lines are drawn in two places only: `line_chart` for charts that are part of the page and
`drawLines` for charts the reader can change. Static lines also differ by pattern, because
they have no tooltip.
