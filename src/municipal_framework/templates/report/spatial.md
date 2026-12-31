### Stávající prostorová struktura a evidence

Snapshot: {{ h.requested_snapshot or 'neuvedeno' }}; zdrojová data: {{ h.spatial_reference_dates }}. Plocha obce: {{ h.municipality_area_m2|number }} m²; katastrálních území: {{ h.cadastral_district_count|number }}; částí obce: {{ h.municipality_part_count|number }}; registrované stavby: {{ h.registered_building_object_records|number }}; registrované byty (VFR, nikoli obydlené): {{ h.vfr_registered_dwelling_count|number }}.

Registrované kategorie pozemků nejsou fyzickým pokryvem ani skutečným využitím území; mapované zastavění není volným rozvojovým pozemkem a registrované byty nejsou obydlené byty ani populace. Hustota ze 200m mřížky a morfologické jádro jsou popisné, nikoli právní.
