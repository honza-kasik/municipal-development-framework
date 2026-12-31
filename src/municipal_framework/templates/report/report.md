# Souhrnná mezidoménová analýza obce {{ municipality.name }} ({{ municipality.code }})

- Stav složení: **{{ status }}**
- Požadované domény: {{ requested|join(', ') }}
- Zahrnuté domény včetně závislostí: {{ selected|join(', ') or 'žádné' }}
- Okres: {{ municipality.district or 'neuvedeno' }}; ORP: {{ municipality.orp_name or 'neuvedeno' }}
- Schválení zveřejnění: **čeká na lidské schválení**; webová publikace není součástí tohoto výstupu.
- Tento dokument je deterministický souhrn validovaných doménových výstupů. Není strategickým doporučením ani kauzálním modelem.

## Rozsah a metodika složení

Analýza skládá nezávisle spustitelné domény (demografie, historické finance, RUD, historické bydlení, podmíněné fiskální scénáře a podmíněné požadavky na bydlení). Chybějící analytické závislosti se dohledávají automaticky v rámci uzavření grafu závislostí; požadovaný rozsah se nikdy tiše nezmenšuje. Selhání jedné domény ponechá úspěšné nezávislé domény dostupné a ostatní označí jako nedostupné.

{% if failures %}
### Neúplný rozsah (částečné selhání)

{% for kind, failure in failures|dictsort(true) %}
- **{{ kind }}** (`{{ failure.code }}`): {{ failure.reason }}
{% endfor %}

{% endif %}
### Řešení závislostí

{% for kind, run in runs %}
- **{{ kind }}**: analytický otisk `{{ run.analytical_fingerprint or '—' }}`; stav `{{ run.state or 'nedostupné' }}`
{% endfor %}

## Rozsah požadovaný a skutečný

{% if scope_rows %}
| Doména | Role | Požadovaný rozsah / možnosti | Skutečné pokrytí | Stav | Omezení a poznámky |
| --- | --- | --- | --- | --- | --- |
{% for row in scope_rows %}
| {{ row|join(' | ') }} |
{% endfor %}

Požadovaný rozsah je hodnocen odděleně od minimálního rozsahu závislostí. Kratší ověřený běh může být použit jako výslovně označený omezený fallback, nikdy však není vydáván za úplné pokrytí požadovaného historického období.
{% else %}
Rozsah požadovaných a skutečných dat nebyl k dispozici.
{% endif %}

## Hlavní výsledky podle domén

{% if status == 'validation_failed' %}
**Validace složení selhala: všechny konsolidované důkazní položky jsou odmítnuté a nepoužitelné. Následující diagnostické hodnoty nesmějí být použity ani publikovány.**

{% endif %}
{% for section in sections %}
{{ section }}

{% endfor %}
{% if not has_results %}
Nebyly získány žádné použitelné doménové výsledky.

{% endif %}
## Mezidoménové kontroly konzistence

| Kontrola | Domény | Stav | Rozpor | Vysvětlení / politika |
| --- | --- | --- | --- | --- |
{% for check in checks %}
| {{ check.check_id }} | {{ check.domains|join(', ') }} | {{ check.status }} | {{ 'ano' if check.is_contradiction else 'ne' }} | {{ check.note }} |
{% endfor %}

Kontroly rozlišují skutečné rozpory (např. rozdílná populace ke stejnému datu) od legitimních metodických rozdílů (březnové census versus prosincový roční stav, územní a metodické zlomy, nominální a reálné cenové báze). Neshody se nevynucují umělým sjednocením.

{% if linkage %}
## Provázání scénářů mezi demografií, fiskem a bydlením

| Scénář | Horizont | Demografie populace | Fiskální kumulativní efekt (Kč) | Stav fiskálního scénáře | Bydlení: dodatečné obydlené byty | Stav bydlení |
| --- | ---: | ---: | ---: | --- | ---: | --- |
{% for row in linkage %}
| {{ row.scenario }} | {{ row.horizon_year }} | {{ row.demography_horizon_population|number(1) }} | {{ row.fiscal_cumulative_demographic_effect_czk|default(none)|number }} | {{ row.fiscal_summary_status|default('—', true) }} | {{ row.housing_demand_additional_occupied_requirement|default(none)|number(1) }} | {{ row.housing_demand_summary_status|default('—', true) }} |
{% endfor %}

Scénáře jsou propojeny shodným identifikátorem demografického scénáře. Toto propojení nevyjadřuje kauzalitu ani strategické doporučení; fiskální a bytové hodnoty zůstávají oddělenými podmíněnými výstupy s vlastními předpoklady a nejistotami.

{% endif %}
{% if unusable %}
## Nepoužitelné nebo odmítnuté ukazatele

{% for note in unusable[:60] %}
- {{ note }}
{% endfor %}
{% if unusable|length > 60 %}
- … a dalších {{ unusable|length - 60 }} položek.
{% endif %}

{% endif %}
## Limity, chybějící a odmítnutá pozorování

Celkový počet konsolidovaných důkazních zjištění: {{ findings.total }}; odmítnutých nebo nedostupných (nepoužitelných): {{ findings.unusable }}; podmíněných: {{ findings.conditional }}.

{% if limitations %}
### Uvedená omezení

{% for item in limitations[:80] %}
- {{ item }}
{% endfor %}
{% if limitations|length > 80 %}
- … a dalších {{ limitations|length - 80 }} omezení v `manifest.json`.
{% endif %}

{% endif %}
{% if unavailable_areas %}
### Nedostupné oblasti

{% for item in unavailable_areas[:80] %}
- {{ item.domain }}: {{ item.area }} ({{ item.reason|default('', true) }})
{% endfor %}

{% endif %}
### Závazná pravidla použití

- Odmítnutá a nedostupná zjištění (`consumption_status` = `rejected`/`unavailable`, `usable` = false) nelze použít ani po složení; jejich hodnota je odstraněna.
- Podmíněné scénáře nejsou pozorovanou statistikou, prognózou ani právním nárokem. Dodatečné příjmy RUD nejsou čistým fiskálním přínosem obce.
- Podmíněné požadavky na bydlení nejsou tržní poptávkou, finančně proveditelnou výstavbou ani právně dostupnou kapacitou; neobydlené byty nejsou automaticky dostupné.
- Srovnání s vrstevníky je popisné; mezidoménové vztahy nejsou kauzální. Budoucí legislativa je podmíněný předpoklad.
{% if has_map_outputs %}
- Prostorové hranice: registrované kategorie pozemků nejsou fyzický pokryv ani využití; mapované zastavění není volný rozvojový pozemek; způsobilé jsou pouze účinné plánovací dokumenty (návrhové/nahrazené nikoli); ověřená omezení nejsou samostatným právním zákazem ani analytickou srážkou; stabilizované plochy nejsou rozvojovou příležitostí; přesné kapacitní hodnoty, meze, hrubá výstavba, náhrada a podepsaná čistá změna zásoby zůstávají oddělené; podmíněná kapacita není zaručená dodávka, právní nárok, tržní poptávka ani fiskální příjem.
{% endif %}

## Zdroje, identita a reprodukovatelnost

Konsolidovaný registr obsahuje {{ source_count }} jedinečných fyzických zdrojových objektů a {{ run_count }} odkazů na analytické závislosti bez duplikace identických objektů. Úplné řetězce zdrojových závislostí jsou v `sources.json`; původní i namespacované identifikátory zjištění jsou v `evidence.json`.
{% if has_map_files %}
Geoprostorové artefakty jsou zachovány s odkazy na soubory, SHA-256 kontrolními součty, CRS (EPSG:5514 analyticky, EPSG:4326/CRS84 web), verzemi kontraktů, zdrojovými daty a metadaty použitelnosti bez zjednodušení geometrie; viz `manifest.json`, `validation.json` a `sources.json`.
{% endif %}

Analytický otisk složení: `{{ fingerprint }}`. Analytická identita nezávisí na umístění pracovního prostoru, režimu spuštění, cestách objevení závislostí ani metadatech spuštění upstream běhů; `execution.json` odděluje provenienci vyvolání a lze jej ověřit offline opakováním se stejnými validovanými vstupy.

Publikace ani externí sdílení nejsou tímto výstupem schváleny. Lidské schválení zůstává odděleným krokem.
