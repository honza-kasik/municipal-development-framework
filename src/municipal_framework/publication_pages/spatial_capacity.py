"""The spatial capacity page of a composed website."""

# ruff: noqa: E501

from __future__ import annotations

import html
import json
import urllib.parse

from municipal_framework import (
    chart_components,
)
from municipal_framework.capacity_coverage_publication import (
    AREA_TABLE_ID as CAPACITY_AREA_TABLE_ID,
)
from municipal_framework.capacity_coverage_publication import (
    AREA_TYPE_LABELS as CAPACITY_AREA_TYPE_LABELS,
)
from municipal_framework.capacity_coverage_publication import (
    CONDITIONS_ANCHOR as CAPACITY_CONDITIONS_ANCHOR,
)
from municipal_framework.capacity_coverage_publication import (
    CSV_PATH as CAPACITY_COVERAGE_EXPORT,
)
from municipal_framework.capacity_coverage_publication import (
    REGULATION_STATUS_LABELS as CAPACITY_REGULATION_LABELS,
)
from municipal_framework.capacity_coverage_publication import (
    RULE_CONDITIONALITY_EXPLANATIONS as CAPACITY_RULE_EXPLANATIONS,
)
from municipal_framework.capacity_coverage_publication import (
    RULE_CONDITIONALITY_LABELS as CAPACITY_RULE_LABELS,
)
from municipal_framework.capacity_coverage_publication import (
    SECTION_ANCHOR as CAPACITY_COVERAGE_ANCHOR,
)
from municipal_framework.publication_common import (
    DOMAIN_PAGES,
    MAP_PAGE,
    PublicationContext,
    _area_cs,
    _capacity_static_requirement,
    _capacity_status_text,
    _capacity_unit_context_label,
    _caveat_box,
    _claim_value_matches,
    _evidence_note,
    _exact_values,
    _format_cell,
    _method_note,
    _number,
    _range_cs,
    _scenario_glossary_link,
    _scope_box,
    _section,
    _status_label,
    _unavailable_note,
    _value_bars,
    capacity_coverage_publication_data,
    capacity_scenario_catalogue,
    cz_number_or_dash,
    scenario_label,
    table_html,
)
from municipal_framework.publication_render import cz_number

COMPARISON_STATUS_CS = {
    "conditional_demand_comparison": "podmíněné srovnání je k dispozici",
    "unavailable_housing_demand_not_selected": "srovnání není k dispozici – nebyl vybrán scénář potřeby bydlení",
    "unavailable_capacity_summary_rejected_or_unavailable": "srovnání není k dispozici – kapacitní souhrn není použitelný",
    "unavailable_no_matching_baseline_comparison": "srovnání není k dispozici – nenalezen odpovídající scénář",
    "unavailable_upstream_demand_horizon_beyond_effective_horizon": "srovnání není k dispozici – zdrojové srovnání se vztahuje k delšímu horizontu, než je efektivní horizont publikace",
    "unavailable_comparison_upstream_demand_horizon_beyond_effective_horizon": "srovnání není k dispozici – zdrojové srovnání se vztahuje k delšímu horizontu, než je efektivní horizont publikace",
}


def comparison_status_cs(status):
    if not status:
        return "srovnání není použito"
    text = str(status)
    if text in COMPARISON_STATUS_CS:
        return COMPARISON_STATUS_CS[text]
    if text.startswith("unavailable"):
        return "srovnání není k dispozici (důvod v ověření)"
    if text.startswith("conditional_demand_comparison"):
        return "podmíněné srovnání je k dispozici"
    return "stav srovnání uveden v ověření"


def _ha_cs(value_m2, digits=1):
    number = _number(value_m2)
    if number is None:
        return "—"
    return cz_number(number / 10_000, digits)


def _capacity_area_claim(context, slug, section, label, cell, unit):
    if cell["value"] is None or not cell["ids"]:
        return
    context.add_claim(
        slug, section, label, evidence_ids=cell["ids"], value=cell["value"],
        unit=unit, status=cell["status"],
    )


def build_capacity_coverage_section(context, slug):
    data = capacity_coverage_publication_data(context)
    if data.get("status") != "available":
        return ""
    section = "Které plochy se do kapacity počítají?"
    categories = data["categories"]
    evidence = []
    excluded = next(
        (entry for entry in categories if entry["key"] == "excluded_not_effective_plan"), None
    )
    categories = [entry for entry in categories if entry is not excluded]
    present = [entry for entry in categories if (entry["count"]["value"] or 0) > 0]
    empty = [entry for entry in categories if entry["count"]["value"] == 0]
    unavailable = [entry for entry in categories if entry["count"]["value"] is None]
    counted = [entry for entry in present if entry["counted"]]
    counted_count = sum(entry["count"]["value"] for entry in counted)
    counted_area = [entry["unique_area"]["value"] for entry in counted]
    counted_area_value = sum(counted_area) if counted_area and None not in counted_area else None
    counted_area_partial = any(
        entry["unique_area"]["status"] not in ("validated", None) for entry in counted
    )
    gross_partial = any(
        entry["gross_partial"] or entry["gross_area"]["status"] not in ("validated", None)
        for entry in present
    )
    total = data["category_total"]
    body = []
    intro = "<p>Kapacitu nepočítáme pro celé území obce, jen pro plochy, kde územní plán dovoluje novou obytnou výstavbu. "
    if total is not None:
        intro += (
            f"Z <strong>{cz_number(total, 0)} ploch</strong> účinného územního plánu se do "
            f"kapacity počítá <strong>{cz_number(counted_count, 0)}</strong>"
        )
        if counted_area_value is not None:
            intro += (
                f" o celkové výměře {'nejméně ' if counted_area_partial else ''}"
                f"<strong>{_area_cs(counted_area_value)}</strong>"
            )
        intro += (
            ". Ostatní plochy buď už jsou zastavěné a plán je nemění, nebo v nich bydlení "
            "není přípustné, nebo je přípustné jen za podmínek, které nejde převést na počet bytů.</p>"
        )
    else:
        intro += "Počty ploch v některé kategorii nejsou k dispozici, proto celkový počet neuvádíme.</p>"
    body.append(intro)
    if not data["totals_consistent"]:
        body.append(
            _method_note(
                f"Součet ploch v kategoriích ({cz_number(total, 0)}) se liší od počtu ploch "
                f"účinného plánu ({cz_number(data['total_plan_areas'], 0)}); kategorie proto "
                "nemusí pokrývat celé území plánu."
            )
        )
    # Chart: plan areas by category (count), with gross area as text.
    if present:
        body.append(
            chart_components.amount_chart(
                "Plochy územního plánu podle toho, zda se počítají do kapacity (počet ploch)",
                [
                    (
                        entry["label"],
                        entry["count"]["value"],
                        cz_number(entry["count"]["value"], 0),
                        ("počítá se" if entry["counted"] else "nepočítá se")
                        + f" · {_area_cs(entry['gross_area']['value'])} hrubé výměry",
                        "main" if entry["counted"] else "unknown",
                    )
                    for entry in present
                ],
                legend=(("main", "počítá se"), ("unknown", "nepočítá se")),
            )
        )
    rows = []
    for entry in present + unavailable:
        gross = entry["gross_area"]["value"]
        unique = entry["unique_area"]["value"]
        rows.append(
            [
                entry["label"],
                entry["explanation"],
                cz_number_or_dash(entry["count"]["value"]),
                (_ha_cs(gross) + (" (část)" if entry["gross_partial"] else "")) if gross is not None else "—",
                _ha_cs(unique) if unique is not None else "—",
                "ano" if entry["counted"] else "ne",
            ]
        )
        _capacity_area_claim(context, slug, section, f"{entry['label']} – počet ploch", entry["count"], "ploch")
        _capacity_area_claim(context, slug, section, f"{entry['label']} – hrubá výměra", entry["gross_area"], "m²")
        _capacity_area_claim(context, slug, section, f"{entry['label']} – výměra bez překryvů", entry["unique_area"], "m²")
        evidence.extend(entry["count"]["ids"] + entry["gross_area"]["ids"] + entry["unique_area"]["ids"])
    if total is not None:
        gross_values = [entry["gross_area"]["value"] for entry in present + unavailable]
        rows.append(
            [
                "Celkem",
                "",
                cz_number(total, 0),
                (
                    _ha_cs(sum(gross_values)) + (" (část)" if gross_partial else "")
                    if gross_values and None not in gross_values
                    else "—"
                ),
                (
                    _ha_cs(counted_area_value) + (" (část)" if counted_area_partial else "")
                    if counted_area_value is not None
                    else "—"
                ),
                "",
            ]
        )
    body.append(
        table_html(
            "Plochy územního plánu podle kategorie",
            [
                ("Kategorie", "text"),
                ("Co to znamená", "text"),
                ("Počet ploch", "num"),
                ("Hrubá výměra (ha)", "num"),
                ("Výměra bez překryvů (ha)", "num"),
                ("Počítá se do kapacity", "text"),
            ],
            rows,
        )
    )
    note = (
        "Hrubá výměra sčítá plochy tak, jak jsou v plánu vymezené. Výměra bez překryvů je "
        "uvedena jen u ploch, které se počítají do kapacity: tam model rozděluje překrývající "
        "se plochy tak, aby se žádné místo nezapočítalo dvakrát."
    )
    if empty:
        note += " Žádná plocha nespadá do kategorií: " + ", ".join(
            html.escape(entry["label"].lower()) for entry in empty
        ) + "."
    if excluded is not None and excluded["count"]["value"]:
        note += (
            f" Dalších {cz_number(excluded['count']['value'], 0)} ploch pochází z neúčinných, "
            "navržených nebo nahrazených dokumentů; do celku ani do kapacity se nezapočítávají."
        )
        _capacity_area_claim(
            context, slug, section, "Plochy mimo účinný územní plán – počet ploch",
            excluded["count"], "ploch",
        )
    if unavailable:
        note += " Počet ploch není k dispozici pro: " + ", ".join(
            html.escape(entry["label"].lower()) for entry in unavailable
        ) + "; neuvádíme ho jako nulu."
    body.append(f'<p class="method-note">{note}</p>')
    # Functional-use breakdown of every category.
    breakdown = data["breakdown"]
    if breakdown:
        breakdown_rows = [
            [
                item["category_label"],
                (f"{item['name']} ({item['code']})" if item["name"] else item["code"] or "—"),
                cz_number(item["value"], 0),
            ]
            for item in breakdown
        ]
        body.append(
            _exact_values(
                table_html(
                    "Plochy v kategoriích podle funkčního využití",
                    [("Kategorie", "text"), ("Funkční využití (kód)", "text"), ("Počet ploch", "num")],
                    breakdown_rows,
                ),
                f"Zobrazit, z jakých funkčních ploch se kategorie skládají ({len(breakdown_rows)} řádků)",
            )
        )
        if not data["breakdown_complete"]:
            body.append(
                _method_note(
                    "Rozpad podle funkčního využití není úplný: u některých skupin chybí ověřený "
                    "počet, proto se součty nemusí shodovat s počty v kategoriích."
                )
            )
        for item in breakdown:
            evidence.extend(item["ids"])
    # Verified area-specific rules, each listed once with the areas it names.
    rules = {}
    for area in data["areas"] + data["other_conditions"]:
        for item in area["conditions"]:
            rule = rules.setdefault(
                (item["identifier"], item["text"]),
                {"identifier": item["identifier"], "text": item["text"], "types": [], "ids": [], "areas": []},
            )
            for label in item["types"]:
                if label not in rule["types"]:
                    rule["types"].append(label)
            rule["ids"].extend(item["ids"])
            if area["area_id"] not in rule["areas"]:
                rule["areas"].append(area["area_id"])
    rule_list = sorted(rules.values(), key=lambda rule: (rule["identifier"] or "~", rule["text"]))
    for number, rule in enumerate(rule_list, start=1):
        rule["anchor"] = f"{CAPACITY_CONDITIONS_ANCHOR}-{number}"
        rule["name"] = rule["identifier"] or f"podmínka {number}"
    # Modelled areas.
    areas = data["areas"]
    if areas:
        body.append(f"<h3>Seznam {cz_number(len(areas), 0)} ploch, pro které model počítá kapacitu</h3>")
        body.append(
            "<p>U každé plochy uvádíme hrubou novou kapacitu ve středním scénáři a rozsah mezi "
            "nízkým a vysokým scénářem. „Dodatečné byty“ odečítají byty, které už na ploše stojí; "
            "protože stávající byty neznáme u všech budov úplně, uvádíme je jako rozpětí."
            + (" Odkaz u názvu plochy ji ukáže na mapě." if (context.map_data or {}).get("available") else "")
            + "</p>"
        )
        rules_paragraph_index = len(body)
        body.append("")
        uses = {
            (area["functional_use"]["value"] or "", area["functional_use_code"]["value"] or "")
            for area in areas
        }
        single_use = next(iter(uses)) if len(uses) == 1 and next(iter(uses))[0] else None
        if single_use:
            body.append(
                f"<p>Všechny tyto plochy mají v územním plánu stejné funkční využití: "
                f"{html.escape(single_use[0])} ({html.escape(single_use[1])}).</p>"
            )
        area_rows = []
        rule_labels_used = set()
        map_links = bool((context.map_data or {}).get("available"))
        for area in areas:
            area_id = area["area_id"]
            opportunity = area["opportunity_type"]["value"] or ""
            name = area["functional_use"]["value"] or ""
            central = area["gross_new_central"]["value"]
            low = area["gross_new_low"]["value"]
            high = area["gross_new_high"]["value"]
            exact = area["additional_exact"]["value"]
            lower = area["additional_lower"]["value"]
            upper = area["additional_upper"]["value"]
            if exact is not None:
                additional = cz_number(exact, 0)
            else:
                additional = _range_cs(
                    cz_number(lower, 0) if lower is not None else "—",
                    cz_number(upper, 0) if upper is not None else "—",
                )
            rule = area["rule_conditionality"]["value"]
            regulation = area["regulation_status"]["value"]
            if rule:
                rule_text = CAPACITY_RULE_LABELS.get(rule, "jiný stav")
            else:
                rule_text = CAPACITY_REGULATION_LABELS.get(regulation, "neuvedeno")
            rule_labels_used.add(rule_text)
            area_rules = [rules[(item["identifier"], item["text"])] for item in area["conditions"]]
            area_rows.append(
                [
                    (
                        f"[{area_id}]({MAP_PAGE}.html?plocha={urllib.parse.quote(area_id)})"
                        if map_links
                        else area_id
                    ),
                    CAPACITY_AREA_TYPE_LABELS.get(opportunity, opportunity or "—"),
                    *([] if single_use else [name or "—"]),
                    _ha_cs(area["unique_area_m2"]["value"], 2),
                    cz_number_or_dash(central),
                    _range_cs(
                        cz_number(low, 0) if low is not None else "—",
                        cz_number(high, 0) if high is not None else "—",
                    ),
                    additional,
                    rule_text,
                    ", ".join(f"[{rule['name']}](#{rule['anchor']})" for rule in area_rules)
                    or "—",
                ]
            )
            for field, label, unit in (
                ("unique_area_m2", "výměra bez překryvů", "m²"),
                ("gross_new_central", "hrubá nová kapacita, střední scénář", "bytů"),
                ("gross_new_low", "hrubá nová kapacita, nízký scénář", "bytů"),
                ("gross_new_high", "hrubá nová kapacita, vysoký scénář", "bytů"),
                ("additional_exact", "dodatečné byty", "bytů"),
                ("additional_lower", "dodatečné byty – dolní mez", "bytů"),
                ("additional_upper", "dodatečné byty – horní mez", "bytů"),
            ):
                _capacity_area_claim(context, slug, section, f"Plocha {area_id} – {label}", area[field], unit)
                evidence.extend(area[field]["ids"])
        if data["central_total"] is not None:
            area_rows.append(
                ["Celkem", "", *([] if single_use else [""]), "", cz_number(data["central_total"], 0), "", "", "", ""]
            )
        explained = [
            f"<strong>{html.escape(label)}</strong> znamená, že "
            f"{html.escape(CAPACITY_RULE_EXPLANATIONS[label])}"
            for label in sorted(rule_labels_used)
            if label in CAPACITY_RULE_EXPLANATIONS
        ]
        body[rules_paragraph_index] = (
            "<p>Sloupec „Pravidla plochy“ říká, co víme o podmínkách, které územní plán "
            "stanoví právě pro tuto plochu (například výšku zástavby nebo pořadí výstavby)"
            + (": " + "; ".join(explained) if explained else "")
            + ". Ověřená podmínka neznamená, že je splněná.</p>"
        )
        context.capacity_area_script = True
        body.append(
            _exact_values(
                table_html(
                    "Plochy, pro které model počítá kapacitu (byty; střední scénář a rozsah nízký–vysoký)",
                    [
                        ("Plocha", "text"),
                        ("Typ", "text"),
                        *([] if single_use else [("Funkční využití", "text")]),
                        ("Výměra (ha)", "num"),
                        ("Hrubá nová kapacita", "num"),
                        ("Rozsah nízký–vysoký", "text"),
                        ("Dodatečné byty", "text"),
                        ("Pravidla plochy", "text"),
                        ("Podmínky ke konkrétní ploše", "text"),
                    ],
                    area_rows,
                    ident=CAPACITY_AREA_TABLE_ID,
                ),
                f"Zobrazit všech {cz_number(len(areas), 0)} ploch s kapacitou",
            )
        )
    # Verified area-specific conditions, one entry per rule.
    if rule_list:
        modelled_ids = {area["area_id"] for area in areas}
        items = []
        for rule in rule_list:
            named = ", ".join(
                html.escape(area_id) + ("" if area_id in modelled_ids else " (mimo model)")
                for area_id in rule["areas"]
            )
            items.append(
                f'<li id="{rule["anchor"]}"><strong>{html.escape(rule["name"])}</strong> '
                f'– {html.escape(", ".join(rule["types"]))}. '
                f"<span class=\"ca-areas\">Plochy: {named}.</span>"
                f"<p>{html.escape(rule['text'])}</p></li>"
            )
            evidence.extend(rule["ids"])
        body.append(
            f'<details class="exact-values" id="{CAPACITY_CONDITIONS_ANCHOR}"><summary>'
            f"Zobrazit ověřené podmínky ke konkrétním plochám ({cz_number(len(rule_list), 0)} pravidel)"
            "</summary>"
            "<p>Text podmínek je převzatý z územního plánu. Model je do počtu bytů nepřevádí "
            "a jejich splnění neověřuje. Plochy označené „mimo model“ se do kapacity nepočítají.</p>"
            f'<ol class="ca-conditions">{"".join(items)}</ol></details>'
        )
    limitation_text = (
        "Kapacita je podmíněný odhad, ne volný pozemek ani jistá výstavba. Model neví, komu "
        "pozemky patří, zda jsou zasíťované, zda se na nich vyplatí stavět ani zda o ně má "
        "někdo zájem. Obrysy budov a omezení (například záplavová území) jsou k dispozici jen "
        "zčásti a zdroje mají různá data, proto jsou odhady u jednotlivých ploch orientační."
    )
    body.append(_caveat_box(limitation_text))
    body.append(
        f'<p class="method-note"><a href="{CAPACITY_COVERAGE_EXPORT}">Data (CSV)</a></p>'
    )
    body.append(_evidence_note(sorted(set(evidence))))
    return _section(section, "".join(body), CAPACITY_COVERAGE_ANCHOR)


def build_spatial_capacity_page(context: PublicationContext):
    slug, title = DOMAIN_PAGES["spatial-capacity"]
    h = context.highlights.get("spatial-capacity") or {}
    central = h.get("central") or {}
    usable_capacity = bool(
        central.get("capacity_status") not in (None, "")
        and (
            central.get("gross_new_stock_capacity_dwellings") is not None
            or central.get("additional_capacity_lower_bound") is not None
        )
    )
    body = [
        f"<h1>{html.escape(title)}</h1>",
        '<p class="lead">Podmíněná rezidenční rozvojová kapacita z účinných plánovacích '
        "ploch, její nejisté meze a slučitelné srovnání s podmíněnou potřebou bydlení.</p>",
        _scope_box(context, "spatial-capacity"),
    ]
    # Capacity scenario family catalogue and assumptions beside results.
    capacity_catalogue = capacity_scenario_catalogue(context)
    catalogue_rows = [
        [
            row["scenario_label"],
            row["parameter_label"],
            row["value"],
            row["unit"] or "—",
            _capacity_status_text(row["status"]),
        ]
        for row in capacity_catalogue.get("rows") or []
    ]
    density_rows = [
        [
            _capacity_unit_context_label(row.get("parameter")),
            row.get("value") or "—",
            row.get("unit") or "—",
            _capacity_status_text(row.get("status")),
        ]
        for row in (capacity_catalogue.get("density_context") or [])
        if "all_eligible_cells" in str(row.get("parameter") or "")
        and str(row.get("parameter") or "").endswith((":all", ":family_dominant", ":mixed_or_apartment"))
    ]
    catalogue_html = (
        _scenario_glossary_link("scenare-kapacity")
        + '<p class="scenario-family">Rodina scénářů: <strong>scénář rozvojové kapacity</strong>. '
        "Kapacitní scénáře jsou citlivostní analytické předpoklady, nikoli zákonné limity, "
        "zaručená dodávka ani právně dostupné pozemky.</p>"
    )
    if catalogue_rows:
        catalogue_html += (
            "<h3>Hodnoty předpokladů nízkého, středního a vysokého scénáře</h3>"
            + table_html(
                "Kapacitní scénáře – použité předpoklady a jejich charakter",
                [
                    ("Kapacitní scénář", "text"),
                    ("Předpoklad", "text"),
                    ("Hodnota", "text"),
                    ("Jednotka", "text"),
                    ("Charakter", "text"),
                ],
                catalogue_rows,
            )
        )
    else:
        catalogue_html += _unavailable_note(
            "Číselné předpoklady kapacitních scénářů nejsou v ověřeném souboru k dispozici; "
            "kapacitní hodnoty nelze považovat za plně vysvětlené."
        )
    if density_rows:
        catalogue_html += (
            "<h3>Pozorovaný kontext hustoty z prostorového běhu</h3>"
            + table_html(
                "Pozorovaný kontext hustoty – hrubá mřížka, nikoli čistá rezidenční plocha",
                [
                    ("Kontext", "text"),
                    ("Hodnota", "text"),
                    ("Jednotka", "text"),
                    ("Charakter", "text"),
                ],
                density_rows,
            )
        )
    catalogue_html += _caveat_box(
        "Hustoty 12/20/30 bytů na hektar jsou ilustrativní výchozí předpoklady modelu, nikoli "
        "zákonný limit hustoty, výšky, podlažní plochy nebo velikosti pozemku. Pozorovaná hustota "
        "z hrubé mřížky má jiný jmenovatel než podmíněná čistá rezidenční plocha, a proto slouží "
        "jen jako kontextuální kontrola. Meze nejsou přesné odhady: vyjadřují nejistotu při částečné "
        "evidenci stávajících bytů a neuvedené hodnoty nejsou nulou."
    )
    body.append(_section("Kapacitní scénáře: předpoklady a význam", catalogue_html))
    if not usable_capacity:
        body.append(
            _unavailable_note(
                "Kapacitní scénáře nejsou v tomto ověřeném běhu použitelné: chybí účinná "
                "geometrie plánu nebo jsou kapacitní data nedostupná. Kapacitní hodnoty ani "
                "kapacitní mapa se nevytvářejí; nedostupné hodnoty nejsou nahrazeny nulou. "
                "Ostatní použitelné domény zůstávají dostupné."
            )
        )
        withheld = h.get("comparison_withheld_reason")
        body.append(
            _unavailable_note(
                "Srovnání kapacity s podmíněnou potřebou bydlení není pro tento efektivní horizont "
                "a vybraný validovaný scénář použito"
                + (
                    f" ({html.escape(comparison_status_cs(withheld))})"
                    if withheld and comparison_status_cs(withheld) != "stav srovnání uveden v ověření"
                    else ""
                )
                + "; hodnoty nejsou přenášeny ani přepočítávány."
            )
            + (
                '<details class="verification-details"><summary>Technické údaje srovnání</summary>'
                f'<p class="ids">Původní důvod: <code>{html.escape(str(withheld))}</code></p></details>'
                if withheld
                else ""
            )
            + table_html(
                "Stav kapacitních scénářů (bez dopočtených hodnot)",
                [("Kapacitní scénář", "text"), ("Stav", "text"), ("Hodnoty", "text")],
                [
                    [
                        scenario_label(scenario, "capacity"),
                        "nedostupné kvůli chybějící účinné geometrii plánu nebo kapacitním vstupům",
                        "— (nevytváří se)",
                    ]
                    for scenario in ("low", "central", "high")
                ],
            )
        )
        return {
            "slug": slug,
            "title": title,
            "body": "".join(body),
            "summary": "Kapacita není v tomto ověřeném běhu k dispozici; nevytváříme odhady ani mapu.",
        }

    static_requirement = _capacity_static_requirement(context)
    # scenario table
    scenario_rows = []
    scenario_evidence = []
    bar_values = []
    capacity_fields = (
        ("conditional_net_residential_area_m2", "Podmíněná čistá rezidenční plocha (m²)", "m²", 0),
        ("gross_theoretical_capacity_dwellings", "Hrubá teoretická kapacita (byty)", "bytů", 0),
        ("gross_new_stock_capacity_dwellings", "Hrubá nová stavební kapacita (byty)", "bytů", 0),
        ("potential_additional_dwellings", "Přesné dodatečné byty", "bytů", 0),
        ("additional_capacity_lower_bound", "Dolní mez dodatečných bytů", "bytů", 0),
        ("additional_capacity_upper_bound", "Horní mez dodatečných bytů", "bytů", 0),
        ("replacement_capacity_lower_bound", "Dolní mez nahrazovací kapacity", "bytů", 0),
        ("replacement_capacity_upper_bound", "Horní mez nahrazovací kapacity", "bytů", 0),
        ("signed_net_stock_change_lower_bound", "Dolní mez podepsané čisté změny", "bytů", 0),
        ("signed_net_stock_change_upper_bound", "Horní mez podepsané čisté změny", "bytů", 0),
        ("unreplaced_stock_loss_lower_bound", "Dolní mez nenahrazené ztráty", "bytů", 0),
        ("existing_dwelling_count_lower_bound", "Dolní mez stávajících bytů", "bytů", 0),
    )
    for scenario in ("low", "central", "high"):
        srow = (h.get("scenario_summary") or {}).get(scenario) or {}
        status_entries = (h.get("metric_status") or {}).get(scenario) or {}
        if not srow:
            continue
        for field, label, unit, digits in capacity_fields:
            entry = status_entries.get(field) or {}
            value = _number(srow.get(field))
            usable = value is not None and entry.get("usable") is not False
            if not usable:
                continue
            if field in {
                "additional_capacity_lower_bound",
                "additional_capacity_upper_bound",
                "replacement_capacity_lower_bound",
                "replacement_capacity_upper_bound",
                "signed_net_stock_change_lower_bound",
                "signed_net_stock_change_upper_bound",
                "unreplaced_stock_loss_lower_bound",
                "existing_dwelling_count_lower_bound",
            }:
                pass
            scenario_label_cs = scenario_label(scenario, "capacity")
            scenario_rows.append(
                [
                    scenario_label_cs,
                    label,
                    cz_number(value, digits),
                    unit,
                    _status_label(entry.get("status"), entry.get("consumption_status")),
                ]
            )
            evidence_id = entry.get("evidence_id")
            if evidence_id:
                scenario_evidence.append(evidence_id)
                context.add_claim(
                    slug,
                    f"Kapacitní scénář {scenario_label_cs}",
                    f"{label} – {scenario_label_cs}",
                    evidence_ids=[evidence_id],
                    value=value,
                    unit=unit,
                    status=entry.get("consumption_status"),
                )
        # exact additional and ranges for chart/table
        gross = _number(srow.get("gross_new_stock_capacity_dwellings"))
        exact = _number(srow.get("potential_additional_dwellings"))
        lower = _number(srow.get("additional_capacity_lower_bound"))
        upper = _number(srow.get("additional_capacity_upper_bound"))
        scenario_label_cs = scenario_label(scenario, "capacity")
        if gross is not None:
            bar_values.append(
                (f"{scenario_label_cs}: hrubá nová kapacita", gross, None, None, "limited", "")
            )
        if exact is not None:
            bar_values.append(
                (f"{scenario_label_cs}: přesné dodatečné", exact, None, None, "exact", "")
            )
        elif lower is not None and upper is not None:
            bar_values.append(
                (f"{scenario_label_cs}: dodatečné (meze)", None, lower, upper, "bounded", "")
            )
    # summarize bounds table by scenario, preserving unavailable exact values
    bounds_rows = []
    for scenario in ("low", "central", "high"):
        srow = (h.get("scenario_summary") or {}).get(scenario) or {}
        if not srow:
            continue
        entries = (h.get("metric_status") or {}).get(scenario) or {}

        def cell(field, digits=0):
            entry = entries.get(field) or {}
            if entry.get("usable") is False:
                return "—"
            return _format_cell(srow.get(field), digits)

        static_difference_value = (
            static_requirement.get("static_difference")
            if scenario == "central" and static_requirement.get("comparison_available")
            else None
        )
        bounds_rows.append(
            [
                scenario_label(scenario, "capacity"),
                cell("gross_new_stock_capacity_dwellings"),
                cell("potential_additional_dwellings"),
                _range_cs(cell("additional_capacity_lower_bound"), cell("additional_capacity_upper_bound")),
                _range_cs(cell("replacement_capacity_lower_bound"), cell("replacement_capacity_upper_bound")),
                _range_cs(cell("signed_net_stock_change_lower_bound"), cell("signed_net_stock_change_upper_bound")),
                _range_cs(cell("existing_dwelling_count_lower_bound"), cell("existing_dwelling_count_upper_bound")),
                _format_cell(static_difference_value, 0)
                if static_difference_value is not None else "—",
            ]
        )
    joint_explanation = ""
    if static_requirement.get("available"):
        central_capacity = static_requirement["central_gross_new_stock"]
        comparison_available = static_requirement.get("comparison_available")
        deliverable = static_requirement.get("conditional_deliverable_gross_dwellings")
        requirement = static_requirement.get("remaining_gross_new_construction_requirement")
        scenario_cs = scenario_label(
            str(static_requirement.get("reference_scenario") or "recent"), "demography"
        )
        joint_explanation = (
            "<p><strong>Jak číst tři hlavní kapacitní údaje společně:</strong> "
            f"hrubý potenciál posuzovaných ploch ve střední variantě je "
            f"<strong>{cz_number(central_capacity, 0)} bytů</strong> (statická kapacita "
            "za celé plánovací období)."
        )
        if comparison_available and deliverable is not None and requirement is not None:
            joint_explanation += (
                f" Ve zbývajícím období do roku {context.effective_horizon} odpovídá "
                f"uvažovanému tempu výstavby přibližně <strong>{cz_number(deliverable, 0)} "
                "hrubých bytů</strong> a modelová potřeba nové výstavby v referenční "
                "variantě bydlení za totéž zbývající období je "
                f"<strong>{cz_number(requirement, 0)} bytů</strong> "
                f"(scénář „{html.escape(scenario_cs)}“)."
                " Statická kapacita a údaje za zbývající období se vztahují k různým "
                "obdobím, proto je nesrovnáváme jako stejné období. Nulový modelový "
                "požadavek neznamená nulovou poptávku po bytech."
            )
        else:
            joint_explanation += (
                " Ověřené srovnání s podmíněnou potřebou bydlení pro tento horizont není "
                "k dispozici; statická kapacita zůstává podmíněně použitelná."
            )
        joint_explanation += "</p>"
        if comparison_available and static_requirement.get("static_difference") is not None:
            difference = static_requirement["static_difference"]
            diff_ids = context.usable_evidence_ids(static_requirement.get("difference_evidence_ids") or [])
            numeric_ok = _claim_value_matches(context, diff_ids, difference)
            context.defer_claim(
                slug,
                "Kapacitní scénáře a meze",
                "Hrubá kapacita minus požadavek (statická kapacita, střední scénář)",
                evidence_ids=diff_ids,
                value=difference,
                unit="bytů",
                status="conditional",
                kind="finding_value" if numeric_ok and diff_ids else "derived_scenario_linkage",
                source_reference=(
                    ""
                    if numeric_ok and diff_ids
                    else "composition:scenario_linkage:"
                    f"{static_requirement.get('reference_scenario')}:"
                    "spatial_capacity_gross_minus_remaining_gross_requirement_dwellings"
                ),
                numeric_check=bool(numeric_ok and diff_ids),
            )
    body.append(
        _section(
            "Kapacitní scénáře a meze",
            joint_explanation
            + _value_bars(
            "Hrubá nová kapacita a meze dodatečných "
            "bytů podle scénářů. Meze nejsou přesné hodnoty; tabulka uvádí všechny hodnoty.",
                "bytů",
                bar_values,
            )
            + table_html(
                "Kapacitní scénáře – souhrn (byty)",
                [
                    ("Scénář", "text"),
                    ("Hrubá nová kapacita", "num"),
                    ("Přesné dodatečné", "num"),
                    ("Meze dodatečných", "text"),
                    ("Meze nahrazení", "text"),
                    ("Meze podepsané změny", "text"),
                    ("Meze stávajících bytů", "text"),
                    ("Hrubá kapacita minus požadavek (byty)", "num"),
                ],
                bounds_rows,
            )
            + (
                table_html(
                    "Kapacitní ukazatele podle scénářů s přesnou jednotkou",
                    [
                        ("Scénář", "text"),
                        ("Ukazatel", "text"),
                        ("Hodnota", "num"),
                        ("Jednotka", "text"),
                        ("Stav", "text"),
                    ],
                    scenario_rows,
                )
                if scenario_rows
                else ""
            )
            + _evidence_note(sorted(set(scenario_evidence)))
            + _caveat_box(
                "Hrubá nová stavební kapacita, přesné dodatečné byty, nahrazovací jednotky, "
                "nenahrazená ztráta zásoby, podepsaná čistá změna a podmíněné meze jsou "
                "odlišné pojmy. Sloupec „Hrubá kapacita minus požadavek“ náleží ke statické "
                "kapacitě středního scénáře a modelovému požadavku za zbývající období; "
                "nejde o srovnání kapacity a požadavku za stejné období. Meze nejsou "
                "povyšovány na přesné hodnoty a nedostupné hodnoty nejsou nulou. Kapacita "
                "není právně dostupným pozemkem, stavební připraveností ani zaručenou dodávkou."
            ),
        )
    )
    # reader inventory of plan-area categories and the modelled areas (#33)
    coverage_section = build_capacity_coverage_section(context, slug)
    if coverage_section:
        body.append(coverage_section)
    else:
        coverage = h.get("opportunity_coverage_summary") or {}
        if coverage.get("rows") is not None:
            body.append(
                _method_note(
                    f"Pokrytí příležitostí: {coverage.get('rows')} řádků; celkem "
                    f"{cz_number_or_dash(coverage.get('total_count'))} ploch a "
                    f"{_area_cs(coverage.get('total_gross_area_m2'))} hrubé výměry. "
                    "Některé plochy nejsou z kapacitního modelu vyloučeny jako nulové; jsou "
                    "uvedeny jako nemodelované nebo částečně pokryté."
                )
            )
    # compatible demand comparison: only when composition manifest admits consumable rows
    comparison_count = h.get("comparison_row_count") or 0
    comparison_rows = []
    comparison_ids = []
    if comparison_count:
        for row in context.scenario_linkage:
            status = str(row.get("spatial_capacity_demand_comparison_status") or "")
            if status != "conditional_demand_comparison":
                continue
            if str(row.get("horizon_year")) != str(context.effective_horizon):
                continue
            values = {
                "remaining_overlap_years": _number(
                    row.get("spatial_capacity_remaining_overlap_years")
                ),
                "remaining_gross_new_construction_requirement": _number(
                    row.get("spatial_capacity_remaining_gross_new_construction_requirement")
                ),
                "conditional_deliverable_gross_dwellings_within_remaining_overlap": _number(
                    row.get("spatial_capacity_conditional_deliverable_gross_dwellings")
                ),
            }
            ids = [
                row.get(column)
                for column in (
                    "spatial_capacity_remaining_overlap_years_evidence_id",
                    "spatial_capacity_remaining_gross_new_construction_requirement_evidence_id",
                    "spatial_capacity_conditional_deliverable_gross_dwellings_evidence_id",
                )
                if row.get(column)
            ]
            raw_scenario = str(row.get("scenario") or "")
            scenario_label_cs = scenario_label(raw_scenario, "demography")
            comparison_rows.append(
                [
                    scenario_label_cs,
                    str(row.get("horizon_year") or "—"),
                    _format_cell(values["remaining_overlap_years"], 2),
                    _format_cell(values["remaining_gross_new_construction_requirement"], 1),
                    _format_cell(
                        values["conditional_deliverable_gross_dwellings_within_remaining_overlap"],
                        1,
                    ),
                    comparison_status_cs(status),
                ]
            )
            comparison_ids.extend(ids)
            for key, label, unit, id_column in (
                (
                    "remaining_overlap_years",
                    "Zbývající překryv (roky)",
                    "let",
                    "spatial_capacity_remaining_overlap_years_evidence_id",
                ),
                (
                    "remaining_gross_new_construction_requirement",
                    "Zbývající hrubý požadavek na výstavbu",
                    "bytů",
                    "spatial_capacity_remaining_gross_new_construction_requirement_evidence_id",
                ),
                (
                    "conditional_deliverable_gross_dwellings_within_remaining_overlap",
                    "Podmíněně dodatelné hrubé byty ve zbývajícím překryvu",
                    "bytů",
                    "spatial_capacity_conditional_deliverable_gross_dwellings_evidence_id",
                ),
            ):
                value = values[key]
                if value is not None:
                    claim_ids = context.usable_evidence_ids([row.get(id_column)])
                    numeric_ok = _claim_value_matches(context, claim_ids, value)
                    context.add_claim(
                        slug,
                        "Srovnání s podmíněnou potřebou bydlení",
                        f"{label} – {scenario_label_cs}",
                        evidence_ids=claim_ids,
                        value=value,
                        unit=unit,
                        status="conditional",
                        kind="finding_value"
                        if numeric_ok and claim_ids
                        else "derived_scenario_linkage",
                        source_reference=f"composition:scenario_linkage:{raw_scenario}:{key}"
                        if not (numeric_ok and claim_ids)
                        else "",
                        numeric_check=numeric_ok and bool(claim_ids),
                    )
    if comparison_rows:
        preferred_comparison = next(
            (row for row in comparison_rows if row[0] == scenario_label("recent", "demography")),
            comparison_rows[0],
        )
        comparison_chart_rows = [
            (
                "Zbývající hrubý požadavek na výstavbu (byty)",
                _number(preferred_comparison[3]),
                None,
                None,
                "conditional",
                "",
            ),
            (
                "Podmíněně dodatelné hrubé byty (byty)",
                _number(preferred_comparison[4]),
                None,
                None,
                "conditional",
                "",
            ),
        ]
        comparison_chart_html = (
            _value_bars(
            "Srovnání podmíněného hrubého "
            "požadavku a podmíněně dodatelných hrubých bytů pro scénář "
            f"{html.escape(str(preferred_comparison[0]))} na horizontu "
            f"{html.escape(str(preferred_comparison[1]))}.",
                "bytů",
                [row for row in comparison_chart_rows if row[1] is not None],
            )
        )
        body.append(
            _section(
                "Slučitelné srovnání s podmíněnou potřebou bydlení",
                comparison_chart_html
                + table_html(
                    "Srovnání kapacity a podmíněné potřeby bydlení na efektivním horizontu",
                    [
                        ("Demografický scénář", "text"),
                        ("Horizont", "num"),
                        ("Zbývající překryv (roky)", "num"),
                        ("Zbývající hrubý požadavek (byty)", "num"),
                        ("Podmíněně dodatelné hrubé byty", "num"),
                        ("Stav srovnání", "text"),
                    ],
                    comparison_rows,
                )
                + _evidence_note(sorted(set(comparison_ids)))
                + _caveat_box(
                    "Srovnání je podmíněné a platí pouze pro vybraný validovaný scénář "
                    "podmíněné potřeby bydlení, shodný horizont a platný řez po rozhodném "
                    "datu plánování. Srovnává pouze údaje za zbývající období; statická "
                    "kapacita a její rozdíl jsou uvedeny výše, nikoli jako srovnání za stejné "
                    "období. Nejde o tržní poptávku, splněnou poptávku ani důkaz dostatečné "
                    "nabídky. Přebytek kapacity není automaticky realizovaná výstavba."
                ),
            )
        )
    else:
        withheld = h.get("comparison_withheld_reason")
        body.append(
            _section(
                "Srovnání s podmíněnou potřebou bydlení",
                _unavailable_note(
                    "Srovnání kapacity s podmíněnou potřebou bydlení není pro tento efektivní horizont "
                    f"({context.effective_horizon}) a vybraný validovaný scénář použito"
                    + (
                        f" ({html.escape(comparison_status_cs(withheld))})"
                        if withheld and comparison_status_cs(withheld) != "stav srovnání uveden v ověření"
                        else ""
                    )
                    + ". Původní delší srovnání se nepřenáší ani lineárně nepřepočítává; "
                    "statická kapacita výše zůstává podmíněně použitelná."
                )
                + (
                    '<details class="verification-details"><summary>Technické údaje srovnání</summary>'
                    f'<p class="ids">Původní důvod: <code>{html.escape(str(withheld))}</code></p></details>'
                    if withheld
                    else ""
                ),
            )
        )
    # interactive metric/scenario selector for the same gated capacity values
    profile_groups = ["low", "central", "high"]
    profile_groups = [
        group for group in profile_groups if (h.get("scenario_summary") or {}).get(group)
    ]
    profile_rows = {}
    for scenario in profile_groups:
        srow = (h.get("scenario_summary") or {}).get(scenario) or {}
        entries = (h.get("metric_status") or {}).get(scenario) or {}
        row = {}
        for field, label, kind in (
            ("gross_new_stock_capacity_dwellings", "Hrubá nová stavební kapacita (byty)", "bar"),
            (
                "conditional_net_residential_area_m2",
                "Podmíněná čistá rezidenční plocha (m²)",
                "bar",
            ),
            (
                "potential_additional_dwellings",
                "Přesné dodatečné byty (pouze pokud jsou dostupné)",
                "bar",
            ),
            ("additional_capacity_lower_bound", "Meze dodatečných bytů (dolní–horní)", "range"),
            (
                "replacement_capacity_lower_bound",
                "Meze nahrazovací kapacity (dolní–horní)",
                "range",
            ),
            (
                "signed_net_stock_change_lower_bound",
                "Meze podepsané čisté změny zásoby (dolní–horní)",
                "range",
            ),
            (
                "unreplaced_stock_loss_lower_bound",
                "Meze nenahrazené ztráty zásoby (dolní–horní)",
                "range",
            ),
            ("existing_dwelling_count_lower_bound", "Meze stávajících bytů (dolní–horní)", "range"),
        ):
            entry = entries.get(field) or {}
            if kind == "bar":
                value = _number(srow.get(field)) if entry.get("usable") is not False else None
                if value is None:
                    continue
                row[field] = {
                    "value": value,
                    "status": entry.get("status") or "limited",
                    "evidence_id": entry.get("evidence_id") or "",
                }
            else:
                base = field.replace("_lower_bound", "")
                lower = _number(srow.get(base + "_lower_bound"))
                upper = _number(srow.get(base + "_upper_bound"))
                lower_entry = entries.get(base + "_lower_bound") or {}
                upper_entry = entries.get(base + "_upper_bound") or {}
                if lower_entry.get("usable") is False:
                    lower = None
                if upper_entry.get("usable") is False:
                    upper = None
                if lower is None and upper is None:
                    continue
                row[field] = {
                    "lower": lower,
                    "upper": upper,
                    "status": lower_entry.get("status") or upper_entry.get("status") or "bounded",
                    "evidence_id": lower_entry.get("evidence_id")
                    or upper_entry.get("evidence_id")
                    or "",
                }
        profile_rows[scenario] = row
    profile_metrics = {}
    for metric_key, label, digits in (
        ("gross_new_stock_capacity_dwellings", "Hrubá nová stavební kapacita (byty)", 0),
        ("conditional_net_residential_area_m2", "Podmíněná čistá rezidenční plocha (m²)", 0),
        ("potential_additional_dwellings", "Přesné dodatečné byty (pouze pokud dostupné)", 0),
        ("additional_capacity_lower_bound", "Meze dodatečných bytů", 0),
        ("replacement_capacity_lower_bound", "Meze nahrazovací kapacity", 0),
        ("signed_net_stock_change_lower_bound", "Meze podepsané čisté změny zásoby", 0),
        ("unreplaced_stock_loss_lower_bound", "Meze nenahrazené ztráty zásoby", 0),
        ("existing_dwelling_count_lower_bound", "Meze stávajících bytů", 0),
    ):
        if any(metric_key in row for row in profile_rows.values()):
            profile_metrics[metric_key] = {"label": label, "digits": digits}
    if profile_metrics:
        context.page_profiles.setdefault(slug, {})["kapacitni_scenare"] = {
            "title": "Kapacitní scénáře podle ukazatelů",
            "unit": "byty / m²",
            "groups": profile_groups,
            "group_labels": {
                "low": scenario_label("low", "capacity"),
                "central": scenario_label("central", "capacity"),
                "high": scenario_label("high", "capacity"),
            },
            "metrics": profile_metrics,
            "rows": profile_rows,
            "note": "Podmíněné hodnoty; intervalové meze nejsou přesné odhady a chybějící hodnoty nejsou nulou.",
        }
        profile_config = html.escape(
            json.dumps(
                {"dataset": "profiles", "profile": "kapacitni_scenare"},
                ensure_ascii=False,
                separators=(",", ":"),
            )
        )
        body.append(
            '<section class="lvd-profile" id="profil-kapacity" '
            f'data-config="{profile_config}" aria-labelledby="profil-kapacity-h">'
            '<h3 id="profil-kapacity-h">Interaktivní výběr scénáře a ukazatele</h3>'
            '<p class="lvd-intro">Zvolte ukazatel a případně scénář. Přesné hodnoty jsou v tabulkách '
            "výše; bez JavaScriptu zůstávají tabulky a statický graf úplné.</p>"
            '<p class="lvd-nojs">Interaktivní přepínač potřebuje JavaScript. Tabulka a statický graf '
            "výše jsou úplnou alternativou.</p></section>"
        )
    if any(
        layer.get("domain") == "spatial-capacity"
        for layer in (context.map_data.get("layers") or [])
    ):
        body.append(f'<p><a href="{MAP_PAGE}.html">Zobrazit ověřené kapacitní vrstvy</a></p>')
    return {
        "slug": slug,
        "title": title,
        "body": "".join(body),
        "summary": "Podmíněná rozvojová kapacita, meze nejistoty a slučitelné srovnání s potřebou bydlení.",
    }
