### Demografie

Historický vývoj populace je k dispozici pro roky {{ h.observed_start_year }}–{{ h.observed_end_year }}: {{ h.observed_start_population|number }} → {{ h.observed_end_population|number }} obyvatel (změna {{ h.observed_population_change|number }}).

{% if h.projection_available|default(true) %}
| Scénář | Koncový rok | Projektovaná populace | Stav |
| --- | ---: | ---: | --- |
{% for scenario, value in (h.scenarios or {})|dictsort(true) %}
| {{ scenario }} | {{ value.year }} | {{ value.closing_population|number(1) }} | {{ value.status or '—' }} |
{% endfor %}

{% if none not in (h.upstream_projection_end_year, h.horizon_year) and h.upstream_projection_end_year != h.horizon_year %}
Zdrojová upstream projekce sahá do roku {{ h.upstream_projection_end_year }}; toto složení používá jednotný efektivní horizont {{ h.horizon_year }}.

{% endif %}
Projekce jsou podmíněné demografické scénáře, nikoli předpovědi ani právní nároky.
{% else %}
Tato složka je pouze historická (history-only): projekce nebyly vyžádány ani nejsou součástí zvoleného běhu; v reportu nejsou uvedeny žádné scénářové hodnoty.
{% endif %}
