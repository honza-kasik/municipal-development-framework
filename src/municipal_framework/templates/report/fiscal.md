### Podmíněné fiskální scénáře

Fiskální horizont {{ h.first_fiscal_year }}–{{ h.last_fiscal_year }}, rozhodný daňový základ {{ h.tax_base_year }}. Budoucí legislativa je podmíněný předpoklad, nikoli zaručený právní stav.

| Scénář | Kumulativní rozdíl příjmů RUD vs konstantní populace (Kč) | Stav |
| --- | ---: | --- |
{% for row in h.horizon_summary %}
| {{ row.scenario }} | {{ row.cumulative_demographic_effect_czk|number }} | {{ row.status }} |
{% endfor %}

Dodatečné příjmy RUD nejsou čistým přínosem pro municipalní rozpočet: nezahrnují ostatní příjmy, výdaje, úroky ani budoucí legislativní změny.
