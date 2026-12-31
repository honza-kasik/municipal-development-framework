### Historické bydlení a bytová výstavba

Census 2021 (26. 3. 2021): celkem {{ h.census_2021_dwellings_total|number }} bytů, z toho {{ h.census_2021_dwellings_occupied|number }} obvykle obydlených a {{ h.census_2021_dwellings_unoccupied|number }} obvykle neobydlených; domů celkem {{ h.census_2021_houses_total|number }}. Poslední roční dokončené byty: {{ h.latest_annual_completed_dwellings|number }} ({{ h.latest_annual_construction_year }}, stav {{ h.latest_annual_completion_status }}).
{% if h.housing_method_break_years or h.territorial_break_years %}
Metodické zlomy výstavby: {{ h.housing_method_break_years }}; územní zlomy: {{ h.territorial_break_years }}. Tyto roky nejsou slučovány do srovnatelných období.
{% endif %}
