### Podmíněná rezidenční rozvojová kapacita

Plánovací as-of: {{ h.planning_as_of }}; scénáře verze `{{ h.scenario_version }}`; efektivní horizont: {{ h.effective_horizon }}; stav kapacity: `{{ h.capacity_status or '—' }}`; použitelných řádků srovnání s podmíněnou poptávkou: {{ h.comparison_row_count|number }} ({{ comparison_counts }}).
{% if h.comparison_withheld_reason %}

Srovnání kapacity s podmíněnou poptávkou nebylo pro tento efektivní horizont ({{ h.effective_horizon }}) a vybraný validovaný housing-demand scénář použito ({{ h.comparison_withheld_reason }}); hodnoty nejsou přenášeny ani přepočítávány a statická kapacita zůstává podmíněně použitelná.
{% endif %}
{% for label, questions in review %}

#### {{ label }}

{% for item in questions %}
- Plocha {{ item.area_id|text }}, regulativ {{ item.regulation_id|text }}. Stav odhadu `{{ item.capacity_outcome|text }}`, stav citace `{{ item.citation_status|text }}`. {{ (item.question or '')|oneline|text }}{{ item.source }}
{% endfor %}
{% endfor %}

| Scénář | Stav | Hrubá nová kapacita (byty) | Přesné dodatečné byty | Meze dodatečných bytů | Meze nahrazovací kapacity | Meze podepsané čisté změny | Dolní/horní mez stávajících bytů | Tok zásoby |
| --- | --- | ---: | ---: | --- | --- | --- | --- | --- |
{% for scenario, row in scenarios %}
| {{ scenario }} | {{ row.capacity_status or '—' }} | {{ row.gross_new_stock_capacity_dwellings|number }} | {{ row.potential_additional_dwellings|number }} | {{ row.additional_capacity_lower_bound|number }}–{{ row.additional_capacity_upper_bound|number }} | {{ row.replacement_capacity_lower_bound|number }}–{{ row.replacement_capacity_upper_bound|number }} | {{ row.signed_net_stock_change_lower_bound|number }}–{{ row.signed_net_stock_change_upper_bound|number }} | {{ row.existing_dwelling_count_lower_bound|number }}/{{ row.existing_dwelling_count_upper_bound|number }} | {{ row.stock_flow_accounting_status or '—' }} |
{% endfor %}

Hrubá nová stavební kapacita, přesné dodatečné byty, nahrazovací jednotky, nerealizovaná ztráta zásoby, podepsaná čistá změna zásoby a podmíněné meze jsou odlišné pojmy; meze nejsou povyšovány na přesné hodnoty a nedostupné hodnoty nejsou nulou. Teoretická ani podmíněná kapacita není zaručenou dodávkou, právně dostupným pozemkem ani stavební připraveností. Požadavky na bydlení nejsou tržní poptávkou; potenciální rezidenční kapacita není demografickou prognózou ani přímým základem fiskálních příjmů.
