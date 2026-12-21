# Commuting to work and school (Census 2021)

`municipal-framework commuting` answers where the employed residents, pupils and
students of a municipality worked or studied on the census day, and how many people from
other Czech municipalities commuted into it. Run it from a municipality workspace:

```sh
municipal-framework commuting Litovel --district Olomouc
```

`--offline` uses only verified cached tables and `--refresh` fetches them again. The
domain has no analytical dependencies.

## Sources

All tables are ČSÚ open data from the 2021 Census (census day 26 March 2021). They are
pinned by SHA-256 in the content-addressed cache (default `.municipal-cache/cz-commuting`):

| Table | Use |
| --- | --- |
| `dojizdka_obce.csv` with its CSVW schema `dojizdka_obce-metadata.json` | flows between all municipalities, separately to work and to school, with daily commuting |
| `sldb2021_vyjizdka_pracoviste_skola_pohlavi.csv` | independent census totals by place of work or school, used only for reconciliation |
| `mos_uzemi.csv` (territory register) | municipality resolution and official names of the other municipalities |

The flows table must carry exactly the published column schema; any other schema is
rejected.

## What the run computes

- **Outbound by category** for residents of the municipality: at the home address,
  elsewhere in the municipality, in another Czech municipality, abroad, without a fixed
  workplace and unknown, each split into work, school, total and daily commuting.
- **Inbound** commuters from other Czech municipalities (rows of all other
  municipalities that name this one as destination) and the **inter-municipal
  balance** (inbound minus outbound to other municipalities).
- **Named flows**: every destination and every origin municipality with work, school,
  total and daily counts. Names come from the territory register; a code missing from it
  keeps the census name and is reported.

## Rules

- Values refer to the census day and are never extrapolated to other years. Pandemic-era
  effects are possible.
- The census does not define daily commuting for work at the home address, without a
  fixed workplace or with an unknown place. Those cells carry no finding and are
  unavailable, never zero.
- Inbound commuters living abroad are not in the census and are never estimated; the
  inbound total and the balance are therefore `validated_with_limitations`.
- The flows table has no row for a category nobody falls into. Such a category is an
  observed zero only when the independent totals table confirms zero; otherwise it is
  unavailable with no finding, and so is the outbound total.
- The municipality is resolved in the territory register as it stood in 2021 (a current
  name or code is accepted too). A municipality that did not exist on the census day is
  rejected. A later name or district change, or a municipality no longer in the current
  register, is reported and limits every summary row; boundary changes are not visible
  in the register.
- Rows with missing, negative or inconsistent values (work + school ≠ total, daily >
  total) are excluded and reported.
- The outbound categories are reconciled with the independent census totals table. A
  difference, or an unavailable totals table, marks every summary row as
  `validated_with_limitations` and is recorded in `validation.json`.
- Commuting flows describe where people worked or studied; they are not jobs or school
  places and are not causal evidence for migration.

## Outputs

`parameters.json`, `run_identity.json`, `sources.json`, `validation.json`,
`evidence.json`, `commuting_summary.csv`, `commuting_flows.csv` and `report.md`, plus
`execution.json` for execution-only metadata. The analytical fingerprint covers the
municipality, parameters, source hashes, code hashes and framework version; reuse
requires every recorded file hash to match.

## Composition and publication

Compose it with `--domains commuting` (or `all`); `--commuting-run` selects an explicit
validated run and `--commuting-cache` overrides the cache. Every value is gated through
the composition consumption policy per purpose, and a value without its own finding is
unavailable. `publish-composition` adds the page `dojizdka.html` (topic „Lidé“); see the
workflow guide.

Scheduled public-transport connections are a separate domain; see [public transport](autonomous-transport.md).
