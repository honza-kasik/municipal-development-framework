{% set latest = h.latest_period or {} %}
### Rozpočtové určení daní (RUD)

Ověřené období: {{ latest.period_id }} (vyhláška {{ latest.decree_number }}). Přepočtený hlavní podíl {{ latest.recomputed_share_main_pct|number(6) }} %, zveřejněný podíl {{ latest.published_share_main_pct|number(6) }} %, modelovaná celková sdílená daňová příjmy ve stavu {{ latest.modelled_total_shared_tax_revenue_status }}.
