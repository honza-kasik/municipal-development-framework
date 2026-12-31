### Historické municipalní finance

{% if has_values %}
Nejnovější použitý skutečný rozpočtový rok je {{ h.latest_actual_year }}. Celkové příjmy {{ h.latest_actual_total_revenue_czk_nominal|number }} Kč, celkové výdaje {{ h.latest_actual_total_expenditure_czk_nominal|number }} Kč, provozní saldo {{ h.latest_actual_operating_balance_czk_nominal|number }} Kč a vybraný dluh {{ h.latest_actual_debt_balance_czk_nominal|number }} Kč.
{% else %}
Pro nejnovější použitý skutečný rozpočtový rok {{ h.latest_actual_year }} nejsou použité finanční hodnoty dostupné: odpovídající konsolidovaná evidence je odmítnutá nebo nedostupná a hodnoty nesmějí být použity.
{% endif %}
{% if unusable %}
Nepoužitelné/odmítnuté finanční ukazatele: {{ unusable|join(', ') }} (hodnoty jsou v konsolidovaných výstupech odstraněny).
{% endif %}
{% if scope_kind %}
Typ finančního rozsahu: {{ scope_kind }}
{% endif %}
{% if omitted_years %}
Vynechané požadované historické roky financí: {{ omitted_years|join(',') }}.
{% endif %}
{% if scope_note %}
{{ scope_note }}
{% endif %}
{% if missing_peers %}
Požadované srovnání s vrstevníky nebylo v použitém běhu k dispozici: {{ missing_peers }}.
{% endif %}
{% if h.price_index %}
Cenový index pro reálné hodnoty: {{ h.price_index.name }}, základní rok {{ h.price_index.base_year }}.
{% endif %}
{% set peers = h.peer_comparison %}
{% if peers and peers.available %}
Srovnání s vrstevníky je popisný kontext (metoda: {{ peers.method }}, stav výběru: {{ peers.selection_status }}, primární kohorta: {{ peers.primary_cohort }}); nejde o kauzální kontrolní skupinu.
{% if peers.benchmarks %}

| Rok | Metrika | Jednotka | Obec | Medián vrstevníků | Pozorovaných vrstevníků |
| ---: | --- | --- | ---: | ---: | ---: |
{% for row in peers.benchmarks %}
| {{ row.year }} | {{ row.metric }} | {{ row.unit or '—' }} | {{ row.focus_value|number(2) }} | {{ row.peer_median|number(2) }} | {{ row.peer_count_observed|number }} |
{% endfor %}
{% endif %}
{% endif %}
