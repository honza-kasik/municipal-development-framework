{% set census = h.baseline_observed %}
{% set reference = h.baseline_reference_horizon %}
### Podmíněné požadavky na bydlení

Východiska (Census 2021, 26. 3. 2021): {{ census.households_total|number }} domácností, {{ census.dwellings_occupied|number }} obydlených bytů a {{ census.residents_in_dwellings|number }} osob žijících v bytech. Domácnosti, byty a obyvatelé jsou odlišné statistické jednotky.
{% if reference %}
Referenční kombinace `{{ reference.scenario_id }}`: horizont {{ reference.horizon_year }} — {{ reference.additional_occupied_requirement|number(1) }} dodatečných obydlených bytů, kumulativní hrubá nová výstavba {{ reference.cumulative_gross_new_construction|number(1) }} bytů, požadovaná průměrná intenzita {{ reference.required_average_annual_construction|number(1) }} bytů/rok.
{% endif %}

Tyto hodnoty jsou podmíněné požadavky modelu za explicitních předpokladů; nejsou tržní poptávkou, finančně proveditelnou výstavbou ani právně dostupnou rozvojovou kapacitou. Statisticky neobydlené byty se nepovažují automaticky za volné.
