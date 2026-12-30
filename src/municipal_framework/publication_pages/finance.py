"""The finance page of a composed website."""

# ruff: noqa: E501

from __future__ import annotations

import html
import re
from collections import defaultdict

from municipal_framework import (
    chart_components,
)
from municipal_framework.publication_common import (
    DOMAIN_PAGES,
    PublicationContext,
    _caveat_box,
    _dataset_exact_tables,
    _evidence_note,
    _exact_values,
    _explorer_block,
    _format_cell,
    _kpis,
    _method_note,
    _money_cs,
    _number,
    _peer_claim,
    _peer_list_details,
    _plain_number,
    _scope_box,
    _section,
    _status_label,
    _unavailable_note,
    _unique_peer_names,
    _value_bars,
    functional_expenditure_data,
    peer_band_rule_text,
    table_html,
    unit_cs,
)
from municipal_framework.publication_edition_interactive import _variant
from municipal_framework.publication_render import cz_number


def _price_index_cs(name):
    text = str(name or "—")
    if "consumer price" in text:
        code = re.search(r"\b(CEN\w+)", text)
        return "index spotřebitelských cen ČSÚ (průměrná roční míra inflace" + (
            f", tabulka {code.group(1)})" if code else ")"
        )
    return text


FUNCTIONAL_EXPORT = "data/vydaje-podle-oblasti.csv"


def _functional_bars_html(year, rows):
    """Stacked bars: current and capital expenditure per function, all values as text."""
    shown = [row for row in rows if (row.get("total") or 0) > 0]
    if not shown:
        return "<p>Graf nelze zobrazit: v tomto roce nejsou kladné výdaje.</p>"
    domain = chart_components.bar_domain([row["total"] for row in shown])
    items = []
    for row in shown:
        current = row.get("current") or 0.0
        capital = row.get("capital") or 0.0
        start = max(current, 0.0)
        marks = [(0, start, "main")] if start else []
        if capital > 0:
            marks.append((start, start + capital, "third"))
        items.append(
            chart_components.bar_row(
                row["label"],
                chart_components.bar_line(marks, _money_cs(row["total"]), domain),
                f"běžné {_money_cs(current)} · investice {_money_cs(capital)}",
            )
        )
    return chart_components.bar_chart(
        f"Skutečné výdaje podle oblastí v roce {year} (běžné ceny)",
        items,
        value_chars=max(len(_money_cs(row["total"])) for row in shown) + 1,
        legend=(("main", "běžné výdaje"), ("third", "kapitálové výdaje (investice)")),
        label=f"Výdaje podle oblastí v roce {year}",
    )


def _functional_table_rows(context, slug, section, year, rows):
    table = []
    for row in rows:
        cells = [row["label"]]
        for key, unit in (
            ("current", "CZK"),
            ("capital", "CZK"),
            ("total", "CZK"),
            ("per_capita_real", "CZK per person"),
        ):
            value = row.get(key)
            cells.append(_format_cell(value, 0))
            if value is not None:
                context.add_claim(
                    slug,
                    section,
                    f"{row['label']} – {FUNCTIONAL_KEY_CS[key]} ({year})",
                    evidence_ids=[row["ids"][key]],
                    value=value,
                    unit=unit,
                    status="validated",
                )
        table.append(cells)
    return table


FUNCTIONAL_KEY_CS = {
    "current": "běžné výdaje",
    "capital": "kapitálové výdaje",
    "total": "výdaje celkem",
    "per_capita_real": "výdaje na obyvatele ve stálých cenách",
}


def build_functional_expenditure_section(context, slug):
    data = functional_expenditure_data(context)
    title = "Na co obec vydává peníze?"
    if data["status"] != "available":
        return _section(
            title,
            _unavailable_note(
                "Výdaje podle oblastí nejsou v tomto ověřeném běhu k dispozici "
                "(chybí ověřený rozpad nebo nesouhlasí jeho kontrolní součet)."
            ),
            anchor="vydaje-podle-oblasti",
        )
    years = sorted(data["years"])
    latest = years[-1]
    base_year = data.get("price_base_year") or "—"
    latest_block = data["years"][latest]
    reconciliation = latest_block["reconciliation"]
    top = [row for row in latest_block["rows"] if (row.get("total") or 0) > 0][:3]
    for row in top:
        context.add_claim(
            slug,
            title,
            f"{row['label']} – výdaje celkem ({latest})",
            evidence_ids=[row["ids"]["total"]],
            value=row["total"],
            unit="CZK",
            status="validated",
        )
    context.add_claim(
        slug,
        title,
        f"Výdaje rozdělené do oblastí celkem ({latest})",
        evidence_ids=[reconciliation["id"]],
        value=reconciliation["value"],
        unit="CZK",
        status="validated",
    )
    top_text = ", ".join(
        f"{html.escape(row['label'].lower())} ({_money_cs(row['total'])})" for row in top
    )
    difference = reconciliation.get("difference_vs_total_expenditure_czk")
    matches_total = difference is not None and abs(float(difference)) < 0.005
    answer = (
        f"<p>V roce {latest} obec vydala na jednotlivé oblasti celkem "
        f"{_money_cs(reconciliation['value'])}. Nejvíc šlo na {top_text}."
        + (" Součet oblastí odpovídá celkovým výdajům obce." if matches_total else "")
        + "</p>"
    )
    options = "".join(
        f'<option value="{year}"' + (" selected" if year == latest else "") + f">{year}</option>"
        for year in reversed(years)
    )
    controls = (
        '<div class="fx-controls" hidden><label>Rok '
        f'<select data-fx-year aria-controls="fx-years">{options}</select></label> '
        f'<span class="fx-status" aria-live="polite">Zobrazen rok {latest} '
        f"z {len(years)} dostupných let.</span></div>"
    )
    blocks = []
    all_rows = []
    years_with_difference = []
    evidence_ids = [reconciliation["id"]]
    for year in years:
        block = data["years"][year]
        rows = block["rows"]
        zero = [row["label"] for row in rows if row.get("total") == 0]
        year_difference = block["reconciliation"].get("difference_vs_total_expenditure_czk")
        difference_note = ""
        if year_difference is not None and abs(float(year_difference)) >= 0.005:
            direction = "nižší" if float(year_difference) < 0 else "vyšší"
            difference_note = (
                f'<p class="method-note">V roce {year} je součet oblastí o '
                f"{_money_cs(abs(float(year_difference)))} {direction} než celkové výdaje "
                "obce v souhrnném výkazu.</p>"
            )
            years_with_difference.append(year)
        table_rows = _functional_table_rows(context, slug, title, year, rows)
        all_rows.extend([str(year), *cells] for cells in table_rows)
        if year == latest:
            evidence_ids.extend(row["ids"].get("total") for row in rows)
        blocks.append(
            f'<div class="fx-year" data-year="{year}"' + ("" if year == latest else " hidden") + ">"
            + _functional_bars_html(year, rows)
            + difference_note
            + (
                f'<p class="method-note">Bez výdajů v roce {year}: '
                + html.escape(", ".join(zero))
                + ".</p>"
                if zero
                else ""
            )
            + _exact_values(
                table_html(
                    f"Výdaje podle oblastí v roce {year}",
                    [
                        ("Oblast", "text"),
                        ("Běžné výdaje (Kč)", "num"),
                        ("Kapitálové výdaje (Kč)", "num"),
                        ("Celkem (Kč)", "num"),
                        (f"Na obyvatele (Kč, ceny {base_year})", "num"),
                    ],
                    table_rows,
                ),
                f"Zobrazit přesné hodnoty za rok {year}",
            )
            + "</div>"
        )
    all_years = _exact_values(
        table_html(
            f"Výdaje podle oblastí {years[0]}–{latest}",
            [
                ("Rok", "num"),
                ("Oblast", "text"),
                ("Běžné výdaje (Kč)", "num"),
                ("Kapitálové výdaje (Kč)", "num"),
                ("Celkem (Kč)", "num"),
                (f"Na obyvatele (Kč, ceny {base_year})", "num"),
            ],
            all_rows,
        ),
        f"Zobrazit všechny roky {years[0]}–{latest} v tabulce",
    )
    excluded = reconciliation.get("excluded_financing_czk")
    notes = _method_note(
        "Oblasti jsou skupiny oficiálních paragrafů rozpočtové skladby podle klasifikace "
        "frameworku. Zahrnuty jsou jen skutečně utracené peníze, ne schválený ani upravený "
        "rozpočet. Převody mezi vlastními účty obce (paragraf 6330) jsou jen přesuny peněz, "
        "ne výdaj na službu, proto nejsou započteny"
        + (f" (v roce {latest} celkem {_money_cs(excluded)})" if excluded else "")
        + ". Kapitálové výdaje (investice) se rok od roku výrazně mění, jedna stavba může "
        "oblast na rok výrazně zvýšit. Částky jsou v běžných cenách; údaj na obyvatele je "
        f"přepočten na ceny roku {base_year} a vztažen k počtu obyvatel k 31. 12."
        + (
            " V letech "
            + ", ".join(str(year) for year in years_with_difference)
            + " se součet oblastí liší od celkových výdajů v souhrnném výkazu, ačkoli "
            "podrobný výkaz podle paragrafů je úplný; rozdíl uvádíme u daného roku "
            "a nedopočítáváme ho."
            if years_with_difference
            else ""
        ),
        key="functional-expenditure-method",
    )
    context.functional_expenditure_script = True
    return _section(
        title,
        answer
        + '<div class="fx" data-fx id="fx-years">'
        + controls
        + "".join(blocks)
        + "</div>"
        + all_years
        + f'<p class="method-note"><a href="{FUNCTIONAL_EXPORT}">Data (CSV)</a></p>'
        + _evidence_note([item for item in evidence_ids if item])
        + notes,
        anchor="vydaje-podle-oblasti",
    )


FINANCE_METRIC_GROUPS = (
    {
        "anchor": "finance-prijmy-a-vydaje",
        "question": "Kolik město vybere a utratí?",
        "table": "Příjmy, výdaje a saldo rozpočtu",
        "fields": {
            "total_revenue_czk_nominal": "Všechny příjmy roku po odečtení převodů mezi "
            "vlastními účty (konsolidace).",
            "total_expenditure_czk_nominal": "Všechny výdaje roku po konsolidaci.",
            "budget_balance_czk_nominal": "Příjmy minus výdaje; záporné saldo znamená, že "
            "město v daném roce spotřebovalo rezervy nebo si půjčilo.",
            "current_revenue_czk_nominal": "Pravidelné příjmy (daně, poplatky, neinvestiční "
            "dotace) bez kapitálových příjmů a investičních dotací.",
            "current_expenditure_czk_nominal": "Výdaje na chod města (provoz, mzdy, služby) "
            "bez investic.",
        },
    },
    {
        "anchor": "finance-provoz",
        "question": "Zbývá z běžného provozu na investice?",
        "table": "Provozní hospodaření",
        "fields": {
            "operating_balance_czk_nominal": "Běžné příjmy minus běžné výdaje: kolik z "
            "pravidelného provozu zbude.",
            "operating_balance_after_principal_czk_nominal": "Provozní saldo po splátkách "
            "jistiny úvěrů: kolik zbude na investice z vlastních zdrojů.",
            "operating_margin_pct": "Provozní saldo jako podíl běžných příjmů.",
            "five_year_operating_capacity_czk_2025": "Součet provozního salda po splátkách "
            "za posledních pět let v cenách roku 2025.",
        },
    },
    {
        "anchor": "finance-investice",
        "question": "Kolik město investuje?",
        "table": "Investice",
        "fields": {
            "capital_expenditure_czk_nominal": "Výdaje na investice (stavby, pozemky, "
            "vybavení).",
            "capital_expenditure_per_capita_nominal": "Kapitálové výdaje na obyvatele "
            "k 31. 12.",
            "five_year_capex_volatility_cv_pct": "Jak moc investice na obyvatele kolísají "
            "v pěti letech (variační koeficient v cenách 2025); vyšší hodnota znamená "
            "nerovnoměrnější investice.",
        },
    },
    {
        "anchor": "finance-dluh-a-rezervy",
        "question": "Kolik město dluží a kolik má na účtech?",
        "table": "Dluh a rezervy",
        "fields": {
            "debt_service_czk_nominal": "Úroky a splátky jistiny zaplacené v roce.",
            "debt_balance_czk_nominal": "Součet vybraných dluhových účtů rozvahy na konci "
            "roku; nejde o dluh podle rozpočtových pravidel.",
            "debt_pct_current_revenue": "Vybraný dluh jako podíl běžných příjmů.",
            "bank_reserves_czk_nominal": "Zůstatek na bankovních účtech na konci roku.",
        },
    },
)


def _finance_metric_guide(indicators):
    """Reader-facing overview of the finance chart metrics with links to their tables."""
    groups = []
    for group in FINANCE_METRIC_GROUPS:
        items = [
            f"<dt>{html.escape(indicators[field]['label'])}</dt>"
            f"<dd>{html.escape(text)}</dd>"
            for field, text in group["fields"].items()
            if field in indicators
        ]
        if not items:
            continue
        groups.append(
            f'<h3>{html.escape(group["question"])}</h3>'
            f'<dl class="metric-guide">{"".join(items)}</dl>'
            f'<p><a href="#{group["anchor"]}">Přesné roční hodnoty: '
            f'{html.escape(group["table"].lower())}</a></p>'
        )
    if not groups:
        return ""
    return (
        '<section class="metric-overview" id="financni-ukazatele">'
        "<h2>Co jednotlivé finanční ukazatele znamenají</h2>"
        "<p>Graf výše nabízí všechny tyto ukazatele; pod přehledem jsou jejich přesné roční "
        "hodnoty po tématech.</p>" + "".join(groups) + "</section>"
    )


def build_finance_page(context: PublicationContext):
    slug, title = DOMAIN_PAGES["finance"]
    h = context.highlights.get("finance") or {}
    latest_year = h.get("latest_actual_year")
    body = [
        f"<h1>{html.escape(title)}</h1>",
        '<p class="lead">Historické hospodaření obce, jeho struktura, dluhová pozice a '
        "popisné srovnání s podobně velkými obcemi.</p>",
        _scope_box(context, "finance"),
    ]
    body.append(
        _kpis(
            context,
            slug,
            "finance",
            [
                (
                    "latest_actual_total_revenue_czk_nominal",
                    f"Celkové příjmy ({latest_year})",
                    "CZK",
                    0,
                ),
                (
                    "latest_actual_total_expenditure_czk_nominal",
                    f"Celkové výdaje ({latest_year})",
                    "CZK",
                    0,
                ),
                (
                    "latest_actual_operating_balance_czk_nominal",
                    f"Provozní saldo ({latest_year})",
                    "CZK",
                    0,
                ),
                (
                    "latest_actual_debt_balance_czk_nominal",
                    f"Vybraný dluh ({latest_year})",
                    "CZK",
                    0,
                ),
            ],
        )
    )
    finance_fields = {
        "total_revenue_czk_nominal": ("Celkové příjmy", "CZK", 0),
        "total_expenditure_czk_nominal": ("Celkové výdaje", "CZK", 0),
        "budget_balance_czk_nominal": ("Rozpočtové saldo", "CZK", 0),
        "current_revenue_czk_nominal": ("Běžné příjmy", "CZK", 0),
        "current_expenditure_czk_nominal": ("Běžné výdaje", "CZK", 0),
        "operating_balance_czk_nominal": ("Provozní saldo", "CZK", 0),
        "operating_balance_after_principal_czk_nominal": (
            "Provozní saldo po splátkách jistiny",
            "CZK",
            0,
        ),
        "capital_expenditure_czk_nominal": ("Kapitálové výdaje", "CZK", 0),
        "debt_service_czk_nominal": ("Dluhová služba", "CZK", 0),
        "debt_balance_czk_nominal": ("Vybraný dluh", "CZK", 0),
        "bank_reserves_czk_nominal": ("Bankovní rezervy", "CZK", 0),
        "operating_margin_pct": ("Provozní marže", "%", 1),
        "debt_pct_current_revenue": ("Vybraný dluh / běžné příjmy", "%", 1),
        "capital_expenditure_per_capita_nominal": ("Kapitálové výdaje na obyvatele", "CZK", 0),
        "five_year_operating_capacity_czk_2025": (
            "Pětiletá provozní kapacita (ceny 2025)",
            "CZK",
            0,
        ),
        "five_year_capex_volatility_cv_pct": ("Kolísání investic za 5 let (CV)", "%", 1),
    }
    series = defaultdict(dict)
    years = set()
    evidence_by_field = {}
    for field in finance_fields:
        findings = context.findings_for("finance", field=field, usable=True)
        if not findings:
            continue
        for finding in findings:
            year = _number(finding.get("year"))
            if year is None:
                continue
            years.add(int(year))
            series[field][int(year)] = finding
            evidence_by_field.setdefault(field, []).append(finding.get("id"))
    years_sorted = sorted(years)
    if years_sorted:
        indicators = {}
        for field, (label, unit, digits) in finance_fields.items():
            if field not in series:
                continue
            values = [
                _number(series[field].get(year, {}).get("value")) if year in series[field] else None
                for year in years_sorted
            ]
            if any(v is not None for v in values):
                indicators[field] = {
                    "label": label,
                    "zero": field
                    in {
                        "budget_balance_czk_nominal",
                        "operating_balance_czk_nominal",
                        "operating_balance_after_principal_czk_nominal",
                    },
                    "variants": {
                        "abs": _variant(
                            {context.code: values}, {}, years_sorted, unit, digits, groups=False
                        )
                    },
                }
        if indicators:
            dataset = {
                "years": years_sorted,
                "entities": {context.code: context.town},
                "featured": [context.code],
                "highlight": context.code,
                "dims": [{"id": "unit", "label": "Jednotka", "options": [["abs", "Hodnota"]]}],
                "groups": {},
                "source": "Ověřené konsolidované finanční výstupy",
                "indicators": indicators,
            }
            context.page_datasets.setdefault(slug, {})["finance"] = dataset
            claim_ids = sorted({fid for ids in evidence_by_field.values() for fid in ids})
            body.append(
                _section(
                    "Vývoj příjmů, výdajů a dluhu",
                    _explorer_block(
                        context,
                        slug,
                        "finance",
                        dataset,
                        "Historické finanční ukazatele",
                        "Obec",
                        evidence_ids=claim_ids,
                        source_reference="composition:finance evidence findings",
                        note="Nominální hodnoty v běžných cenách; reálné ukazatele jsou označeny cenovým základem.",
                    ),
                )
            )
        # Complete exact tables for every chart metric, grouped by topic (issue #35).
        for field in indicators:
            for year in years_sorted:
                finding = series.get(field, {}).get(year)
                value = _number(finding.get("value")) if finding else None
                if finding is None or value is None:
                    continue
                context.defer_claim(
                    slug,
                    "Roční finanční ukazatele",
                    f"{finance_fields[field][0]} ({year})",
                    evidence_ids=[finding.get("id")] if finding.get("id") else [],
                    value=value,
                    unit=finance_fields[field][1],
                    status=finding.get("consumption_status") or finding.get("status"),
                    kind="finding_value" if finding.get("id") else "derived_scenario_linkage",
                    source_reference=(
                        "" if finding.get("id") else f"composition:finance:{field}:{year}"
                    ),
                )
        if indicators:
            body.append(
                _finance_metric_guide(indicators)
                + _dataset_exact_tables(
                    dataset,
                    [
                        (group["table"], group["fields"], group["anchor"])
                        for group in FINANCE_METRIC_GROUPS
                    ],
                    "Zobrazit přesné hodnoty",
                )
                + _evidence_note(
                    sorted({fid for ids in evidence_by_field.values() for fid in ids})
                )
                + _caveat_box(
                    "Částky jsou nominální v běžných cenách, není-li u ukazatele uveden cenový "
                    "základ. Hodnoty jsou za skutečné rozpočtové roky; schválené a upravené "
                    "rozpočty nejsou směšovány se skutečností. Pětileté ukazatele existují "
                    "jen pro roky, kdy je k dispozici všech pět předchozích let. Vybraný dluh "
                    "je nestatutárně ohraničený ukazatel vybraných účtů, nikoli celkový dluh "
                    "obce. Pomlčka znamená nedostupnou hodnotu, ne nulu."
                )
            )
        # latest-year budget structure bars from gated evidence
        if latest_year is not None:
            structure_fields = [
                "current_revenue_czk_nominal",
                "current_expenditure_czk_nominal",
                "capital_expenditure_czk_nominal",
                "operating_balance_czk_nominal",
                "budget_balance_czk_nominal",
                "debt_service_czk_nominal",
            ]
            bar_rows = []
            structure_ids = []
            for field in structure_fields:
                finding = series.get(field, {}).get(int(latest_year))
                if not finding or finding.get("value") is None:
                    continue
                value = _number(finding.get("value"))
                label = finance_fields[field][0]
                bar_rows.append((label, value, None, None, finding.get("status"), ""))
                structure_ids.append(finding.get("id"))
                context.add_claim(
                    slug,
                    "Struktura posledního skutečného roku",
                    f"{label} ({latest_year})",
                    evidence_ids=[finding.get("id")],
                    value=value,
                    unit="CZK",
                    status=finding.get("consumption_status"),
                )
            if bar_rows:
                # Only gross flows share one axis; balances are differences of those flows
                # and are stated in words and in the exact table, not as bars beside them.
                balance_labels = {
                    finance_fields[field][0]
                    for field in ("operating_balance_czk_nominal", "budget_balance_czk_nominal")
                    if field in finance_fields
                }
                flow_rows = [row for row in bar_rows if row[0] not in balance_labels]
                balance_rows = [row for row in bar_rows if row[0] in balance_labels]
                balance_text = ""
                if balance_rows:
                    balance_text = (
                        "<p>"
                        + "; ".join(
                            f"{html.escape(label)}: {_money_cs(value, signed=True)}"
                            for label, value, *_ in balance_rows
                        )
                        + ". Saldo je rozdíl příjmů a výdajů, proto není v grafu vedle nich.</p>"
                    )
                figure = ""
                if flow_rows:
                    figure = (
                        _value_bars(
                        "Hrubé příjmy a výdaje "
                        f"v roce {latest_year} v běžných cenách (Kč).",
                            "Kč",
                            flow_rows,
                        )
                    )
                body.append(
                    _section(
                        f"Z čeho se skládal rozpočet v roce {latest_year}?",
                        figure
                        + balance_text
                        + table_html(
                            f"Vybrané rozpočtové ukazatele ({latest_year})",
                            [("Ukazatel", "text"), ("Hodnota (Kč)", "num"), ("Stav", "text")],
                            [
                                [label, _format_cell(value, 0), _status_label(status)]
                                for label, value, _, _, status, _ in bar_rows
                            ],
                        )
                        + _evidence_note(structure_ids),
                    )
                )
    else:
        body.append(
            _unavailable_note(
                "Podrobná roční finanční řada není v ověřeném běhu k dispozici; "
                "zobrazujeme pouze dostupné souhrnné ukazatele."
            )
        )
    body.append(build_functional_expenditure_section(context, slug))
    # peer comparison
    peer = h.get("peer_comparison") or {}
    if peer.get("available"):
        benchmarks = peer.get("benchmarks") or []
        peer_rows = []
        peer_ids = []
        bar_rows = []
        for item in benchmarks:
            if not isinstance(item, dict):
                continue
            if item.get("usable") is False:
                continue
            focus = _number(item.get("focus_value"))
            median = _number(item.get("peer_median"))
            if focus is None and median is None:
                continue
            peer_rows.append(
                [
                    item.get("label_cs") or item.get("metric"),
                    _format_cell(focus, 1),
                    _format_cell(median, 1),
                    unit_cs(item.get("unit")),
                    str(item.get("peer_count_observed", "—"))
                    + "/"
                    + str(item.get("peer_count_eligible", "—")),
                    str(item.get("year") or latest_year),
                ]
            )
            if item.get("evidence_id"):
                peer_ids.append(item["evidence_id"])
                if median is not None:
                    context.add_claim(
                        slug,
                        "Srovnání s podobně velkými obcemi",
                        f"Medián podobně velkých obcí: {item.get('label_cs') or item.get('metric')}",
                        evidence_ids=[item.get("evidence_id")],
                        value=median,
                        unit=unit_cs(item.get("unit")),
                        status=item.get("peer_median_status"),
                    )
                if focus is not None:
                    context.defer_claim(
                        slug,
                        "Srovnání s podobně velkými obcemi",
                        f"Obec: {item.get('label_cs') or item.get('metric')}",
                        evidence_ids=[item.get("evidence_id")],
                        value=focus,
                        unit=unit_cs(item.get("unit")),
                        status=item.get("focus_status") or "observed",
                        kind="derived_scenario_linkage",
                        source_reference=f"composition:finance:peer_comparison:{item.get('metric')}",
                        numeric_check=False,
                    )
            if focus is not None and median is not None:
                bar_rows.append(
                    (
                        item.get("label_cs") or item.get("metric"),
                        focus,
                        None,
                        None,
                        "validated",
                        "obec",
                    )
                )
        if peer_rows:
            method_cs = PEER_METHOD_CS.get(
                str(peer.get("method") or ""), "ověřené pravidlo výběru vrstevníků"
            )
            cohort_cs = PEER_COHORT_CS.get(
                str(peer.get("primary_cohort") or ""), "kohorta podle ověřeného pravidla"
            )
            selection_cs = {
                "ok": "výběr vrstevníků je v pořádku",
                "limited": "výběr vrstevníků je omezený",
            }.get(
                str(peer.get("selection_status") or ""),
                "stav výběru vrstevníků je uveden v metodice",
            )
            note = (
                f"Pravidlo výběru podobně velkých obcí: {method_cs}; {cohort_cs}; {selection_cs}. "
                "Srovnání je popisné, nikoli kauzální."
            )
            finance_params = context.upstream_object("finance", "parameters.json") or {}
            peer_detail = finance_params.get("peer_comparison") or {}
            band = peer_detail.get("population_band") or []
            focus_population = _number(peer_detail.get("focus_population"))
            reference_date = str(peer_detail.get("focus_reference_date") or "").strip()
            cohort_name = str(peer.get("primary_cohort") or "fixed")
            peer_names = _unique_peer_names(
                context.upstream_rows("finance", "peer_members.csv"),
                cohort_key="cohort", cohort_value=cohort_name,
            )
            eligible_values = [
                _number(item.get("peer_count_eligible")) for item in benchmarks
                if isinstance(item, dict) and item.get("usable") is not False
            ]
            eligible_values = [value for value in eligible_values if value is not None]
            peer_count = int(max(eligible_values)) if eligible_values else (len(peer_names) or None)
            peer_context_bits = []
            if len(band) == 2:
                low, high = _number(band[0]), _number(band[1])
                if low is not None and high is not None:
                    peer_context_bits.append(
                        "Podobně velké obce jsou obce v Česku s počtem obyvatel mezi "
                        f"<strong>{cz_number(low, 0)} a {cz_number(high, 0)} obyvateli</strong>"
                        + (f" k {html.escape(reference_date)}" if reference_date else "")
                        + (
                            peer_band_rule_text(
                                peer_detail,
                                adaptive_text=", tedy 50–150 % výchozí hodnoty pro obec "
                                f"({cz_number(focus_population, 0)} osob)",
                            )
                            if focus_population is not None
                            else peer_band_rule_text(peer_detail)
                        )
                        + ". "
                    )
                    _peer_claim(context, slug, "Dolní hranice pásma vrstevníků", int(low), "osob",
                                "upstream:finance:peer_comparison:population_band:lower")
                    _peer_claim(context, slug, "Horní hranice pásma vrstevníků", int(high), "osob",
                                "upstream:finance:peer_comparison:population_band:upper")
            if focus_population is not None:
                _peer_claim(context, slug, "Výchozí populace obce pro pásmo vrstevníků",
                            focus_population, "osob",
                            "upstream:finance:peer_comparison:focus_population")
            if peer_count is not None:
                peer_context_bits.append(
                    f"Jde o <strong>{int(peer_count)} obcí</strong>; jejich složení je pevně dané "
                    "po celé srovnávané období, takže se v čase nemění. "
                )
                _peer_claim(context, slug, "Počet vrstevníků v pevné kohortě", int(peer_count), "obcí",
                            "composition:manifest.finance.peer_comparison:peer_count_eligible")
            peer_context_bits.append(
                f"{html.escape(context.town)} není součástí srovnávací skupiny. Nejde jen o sousední nebo "
                "okresní obce a nejde o kauzální kontrolní skupinu – srovnání je popisný kontext. "
                '<a class="term" href="zdroje-metodika-a-omezeni.html#pojem-vrstevnici">'
                "Co znamenají podobně velké obce?</a>"
            )
            peer_context_html = (
                '<p class="peer-context">' + "".join(peer_context_bits) + "</p>"
                + _peer_list_details("Seznam podobně velkých obcí pro finance", peer_names)
            )
            chart_html = chart_components.comparison_chart(
                "Srovnání obce s mediánem podobně velkých obcí u vybraných ukazatelů. Každá "
                "dvojice má vlastní měřítko; jednotky jsou v tabulce.",
                context.town,
                [
                    (
                        str(item.get("label_cs") or item.get("metric") or ""),
                        _number(item.get("focus_value")),
                        _number(item.get("peer_median")),
                    )
                    for item in benchmarks[:4]
                    if isinstance(item, dict)
                ],
                _plain_number,
                own_scale=True,
            )
            body.append(
                _section(
                    "Srovnání s podobně velkými obcemi",
                    peer_context_html
                    + chart_html
                    + table_html(
                        "Vybrané ukazatele a medián podobně velkých obcí",
                        [
                            ("Ukazatel", "text"),
                            ("Obec", "num"),
                            ("Medián podobně velkých obcí", "num"),
                            ("Jednotka", "text"),
                            ("Pozorovaní / způsobilí", "text"),
                            ("Rok", "num"),
                        ],
                        peer_rows,
                    )
                    + _evidence_note(peer_ids)
                    + _caveat_box(
                        html.escape(note)
                        + " Hodnoty jsou popisným kontextem v odpovídajících roce a jednotkách; "
                        "nejde o kauzální kontrolní skupinu."
                    ),
                )
            )
    elif peer:
        body.append(
            _unavailable_note(
                "Srovnání s podobně velkými obcemi není v tomto ověřeném běhu dostupné nebo není použitelné."
            )
        )
    price = h.get("price_index") or {}
    if price:
        body.append(
            _method_note(
                f"Cenový index pro reálné hodnoty: {_price_index_cs(price.get('name'))}; "
                "základní rok "
                f"{price.get('base_year')}. Reálné a nominální hodnoty nejsou zaměňovány."
            )
        )
    return {
        "slug": slug,
        "title": title,
        "body": "".join(body),
        "summary": "Historické rozpočty, dluh, kapitálové výdaje a popisné srovnání s podobně velkými obcemi.",
    }

PEER_METHOD_CS = {
    "adaptive_size_band": "adaptivní velikostní pásmo kolem výchozí populace obce",
    "explicit": "výslovně zadaný seznam podobně velkých obcí",
    "none": "bez srovnání s podobně velkými obcemi",
}
PEER_COHORT_CS = {
    "fixed": "pevně zvolená skupina podobně velkých obcí",
    "adaptive": "adaptivní kohorta podle velikosti",
}
