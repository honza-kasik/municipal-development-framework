# Municipal waste

`municipal-framework waste` answers how much municipal waste a municipality produces per
resident, how much of it is separated, what the municipality pays after deducting related
revenue, and how this compares with similar municipalities. Run it from a
municipality workspace:

```sh
municipal-framework waste Litovel --district Olomouc
```

Compose it with `--domains waste`. The composition uses the requested years that the data
cover and rejects a run for other years. `publish-composition`
adds the page `odpady.html` (topic „Lidé“) and `data/odpady.csv`. The page names the
compared municipalities but publishes only their median, never a ranking or single values.

## Sources

| Source | Use |
| --- | --- |
| Odpady v datech (INCIEN), edition 2026-11-21, `panel.zip`, CC BY 4.0 | adjusted annual quantities, residents on 1 January and the official sorting rate of every municipality, 2021–2024 |
| Odpady v datech (INCIEN), `korekce_2024.csv`, CC BY 4.0 | reported and used quantity of every adjusted waste code |
| MONITOR FIN 2-12 M and the accounting-unit register | actual waste expenditure and revenue |
| ČSÚ MOS and ČÚZK RÚIAN state-level data | peer selection and a check of the population |

The original data are the municipal indicators of the Ministry of the Environment (VISOH2).
The ministry shows them in an interactive report; no direct machine-readable export was
found. Adjusted quantities plus the listed differences reproduce the ministry table for all
municipalities and years, except 46 records that the publisher rejects as incomplete.

## Quantities

- **Reported** quantities are what the municipality declared. **Adjusted** quantities are
  used for the comparison. `waste_corrections.csv` lists every adjustment.
- An adjustment either removes waste (`removed`: extraordinary events, waste not counted by
  the ministry, batteries and electronics) or replaces a value by an estimate of the
  publisher (`estimated`). Adjusted values have the status `validated_with_limitations`.
- A missing municipality, a report rejected by the publisher and a zero total or zero mixed
  waste are unavailable. A zero of a single component is kept.
- The official sorting rate is published as it is and does not follow the adjustments.
  It is unavailable when the total or mixed waste of the report is unusable.

## Money

- Current expenditure: items 5xxx on paragraphs 372x. Revenue: fees (items 1337, 1340 and
  1345, depending on the year) and items 2xxx on 372x. The net operating contribution is
  the expenditure minus both. Capital expenditure is separate and capital revenue is not
  counted.
- A blank amount makes its measure unavailable. An invalid budget or register record excludes
  only that municipality, with a reason in `validation.json`.
- Amounts are nominal actual values. A year without current expenditure on 372x is
  unavailable, not free of cost.
- `costs_may_be_hidden_in_service_organisation` marks a municipality that contributes to its
  own organisation (item 5331) under municipal services: roads, housing, lighting,
  cemeteries, other municipal services or public greenery. The budget does not show whether
  the contribution also pays for waste, so the net contribution may be too low. The
  comparison states how many peers carry this flag.
- `costs_not_visible_in_waste_paragraphs`: expenditure is below half of the waste revenue, or
  below the revenue in a municipality with the previous flag. Expenditure and the net
  contribution are unavailable, the revenue stays.
- `revenue_higher_than_expenditure`: the net contribution is negative and published. The
  budget does not give the reason.
- `no_fee_recorded`: the fee is zero in the budget. It does not mean that collection is free;
  residents can pay in another way, for example for a service (item 2111).
- `purchased_services_share_pct` is the share of items 516x in the current expenditure. A
  high share means that the visible costs are mostly invoices. The budget names
  neither the supplier nor the content of the services, and the share does not prove that
  the costs are complete.

## Comparison

Peers are selected by the rules of [population-peers](autonomous-population-peers.md) with
the first year as the baseline. The radius may grow up to 500 km (`--max-radius-km`), so large
cities are compared across the country. The largest ones can still have too few similar
cities for a median. Kilograms and crowns use the same population. The median and
quartiles need at least `--distribution-threshold` peers (default 8). A territorial change of
the municipality itself in the window is reported and lowers the status of its values.

## Outputs

`peer_membership.csv`, `waste_quantities.csv`, `waste_corrections.csv`, `waste_finance.csv`,
`waste_comparison.csv`, `report.md`, `evidence.json`, `validation.json`, `sources.json`,
`parameters.json`, `run_identity.json` and the execution-only `execution.json`.

## Interpretation boundary

A change in a reported quantity is not proof of a change in household behaviour: reports can
include waste of businesses and one-off events, and their scope can change. The domain gives
no cost per tonne by commodity, no return on investment and no efficiency of collection.
