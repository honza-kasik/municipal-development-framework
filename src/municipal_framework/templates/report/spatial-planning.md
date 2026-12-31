### Územní plány a prostorová omezení

Plánovací as-of: {{ h.as_of }}; nejzazší datum účinnosti: {{ h.effective_plan_date_max or '—' }}; dokumenty celkem: {{ h.plan_document_count|number }}, účinné: {{ h.effective_plan_document_count|number }}, návrhové/neúčinné: {{ h.draft_plan_document_count|number }}, nahrazené: {{ h.superseded_plan_document_count|number }}; účinné plochy: {{ h.effective_plan_area_count|number }} (geometrie {{ h.effective_plan_geometry_status }}).
{% if h.local_inputs %}
Lokální adaptéry: {% for item in h.local_inputs %}{{ item.role }} sha256={{ (item.sha256 or '')[:12] }}{{ '; ' if not loop.last }}{% endfor %}.
{% endif %}
Vrstvy omezení: celkem {{ h.constraint_layer_count|number }}; dostupné {{ h.constraint_available_layer_count|number }}; nedostupné {{ h.constraint_unavailable_layer_count|number }}; částečné {{ h.constraint_partial_layer_count|number }}. Pouze účinné plánovací dokumenty jsou způsobilé; ověřená omezení nejsou samostatným právním zákazem ani analytickou srážkou.
