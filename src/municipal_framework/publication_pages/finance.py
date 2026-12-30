"""The finance page of a composed website.

Its text is in ``templates/finance.html`` and ``templates/functional_expenditure.html``.
"""

from __future__ import annotations

import re
from collections import defaultdict

from markupsafe import Markup

from municipal_framework import (
    chart_components,
)
from municipal_framework.publication_common import (
    DOMAIN_PAGES,
    PublicationContext,
    _dataset_exact_tables,
    _explorer_block,
    _format_cell,
    _kpis,
    _money_cs,
    _number,
    _peer_claim,
    _peer_list_details,
    _plain_number,
    _status_label,
    _unique_peer_names,
    functional_expenditure_data,
    peer_band_rule_text,
    unit_cs,
)
from municipal_framework.publication_edition_interactive import _variant
from municipal_framework.publication_parts import domain_page, render_body
from municipal_framework.publication_render import cz_number

FUNCTIONAL_EXPORT = "data/vydaje-podle-oblasti.csv"
FUNCTIONAL_SECTION = "Na co obec vydává peníze?"
PEER_SECTION = "Srovnání s podobně velkými obcemi"
FUNCTIONAL_KEY_CS = {
    "current": "běžné výdaje",
    "capital": "kapitálové výdaje",
    "total": "výdaje celkem",
    "per_capita_real": "výdaje na obyvatele ve stálých cenách",
}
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
# Label, unit and decimal places of every metric that the chart offers.
FINANCE_FIELDS = {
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
BALANCES = (
    "budget_balance_czk_nominal",
    "operating_balance_czk_nominal",
    "operating_balance_after_principal_czk_nominal",
)
# Budget of the last actual year; the two balances are differences of the other amounts.
STRUCTURE_FIELDS = (
    "current_revenue_czk_nominal",
    "current_expenditure_czk_nominal",
    "capital_expenditure_czk_nominal",
    "operating_balance_czk_nominal",
    "budget_balance_czk_nominal",
    "debt_service_czk_nominal",
)
PEER_METHOD_CS = {
    "adaptive_size_band": "adaptivní velikostní pásmo kolem výchozí populace obce",
    "explicit": "výslovně zadaný seznam podobně velkých obcí",
    "none": "bez srovnání s podobně velkými obcemi",
}
PEER_COHORT_CS = {
    "fixed": "pevně zvolená skupina podobně velkých obcí",
    "adaptive": "adaptivní kohorta podle velikosti",
}
PEER_SELECTION_CS = {
    "ok": "výběr vrstevníků je v pořádku",
    "limited": "výběr vrstevníků je omezený",
}


def _price_index_cs(name):
    text = str(name or "—")
    if "consumer price" in text:
        code = re.search(r"\b(CEN\w+)", text)
        return "index spotřebitelských cen ČSÚ (průměrná roční míra inflace" + (
            f", tabulka {code.group(1)})" if code else ")"
        )
    return text


def _functional_chart(year, rows):
    """Stacked bars: current and capital expenditure per function, all values as text."""
    shown = [row for row in rows if (row.get("total") or 0) > 0]
    if not shown:
        return None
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
    return Markup(chart_components.bar_chart(
        f"Skutečné výdaje podle oblastí v roce {year} (běžné ceny)",
        items,
        value_chars=max(len(_money_cs(row["total"])) for row in shown) + 1,
        legend=(("main", "běžné výdaje"), ("third", "kapitálové výdaje (investice)")),
        label=f"Výdaje podle oblastí v roce {year}",
    ))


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


def _functional_year(context, slug, year, block):
    """Chart, table and notes of one year; its values are registered as claims."""
    rows = block["rows"]
    difference = block["reconciliation"].get("difference_vs_total_expenditure_czk")
    differs = difference is not None and abs(float(difference)) >= 0.005
    return {
        "year": year,
        "chart": _functional_chart(year, rows),
        "difference": {
            "amount": _money_cs(abs(float(difference))),
            "lower": float(difference) < 0,
        } if differs else None,
        "without_spending": [row["label"] for row in rows if row.get("total") == 0],
        "rows": _functional_table_rows(context, slug, FUNCTIONAL_SECTION, year, rows),
    }


def _functional_summary(context, slug, year, block):
    """The largest functions and the total of the last year."""
    reconciliation = block["reconciliation"]
    top = [row for row in block["rows"] if (row.get("total") or 0) > 0][:3]
    for row in top:
        context.add_claim(
            slug,
            FUNCTIONAL_SECTION,
            f"{row['label']} – výdaje celkem ({year})",
            evidence_ids=[row["ids"]["total"]],
            value=row["total"],
            unit="CZK",
            status="validated",
        )
    context.add_claim(
        slug,
        FUNCTIONAL_SECTION,
        f"Výdaje rozdělené do oblastí celkem ({year})",
        evidence_ids=[reconciliation["id"]],
        value=reconciliation["value"],
        unit="CZK",
        status="validated",
    )
    difference = reconciliation.get("difference_vs_total_expenditure_czk")
    excluded = reconciliation.get("excluded_financing_czk")
    evidence_ids = [reconciliation["id"], *(row["ids"].get("total") for row in block["rows"])]
    return {
        "latest": year,
        "total": _money_cs(reconciliation["value"]),
        "top": [
            {"label": row["label"].lower(), "amount": _money_cs(row["total"])} for row in top
        ],
        "matches_total": difference is not None and abs(float(difference)) < 0.005,
        "excluded": _money_cs(excluded) if excluded else None,
        "evidence_ids": [item for item in evidence_ids if item],
    }


def functional_expenditure(context, slug) -> dict:
    """Values for the section on expenditure by service function."""
    data = functional_expenditure_data(context)
    page = {
        "title": FUNCTIONAL_SECTION,
        "base_year": data.get("price_base_year") or "—",
        "export": FUNCTIONAL_EXPORT,
    }
    if data["status"] != "available":
        return {**page, "years": []}
    latest = max(data["years"])
    summary = _functional_summary(context, slug, latest, data["years"][latest])
    years = [
        _functional_year(context, slug, year, data["years"][year]) for year in sorted(data["years"])
    ]
    context.functional_expenditure_script = True
    return {
        **page,
        **summary,
        "years": years,
        "all_rows": [[str(block["year"]), *cells] for block in years for cells in block["rows"]],
        "differing_years": [block["year"] for block in years if block["difference"]],
    }


def build_functional_expenditure_section(context, slug):
    return render_body("functional_expenditure.html", **functional_expenditure(context, slug))


def _annual_findings(context):
    """Usable findings as ``{metric: {year: finding}}``, and the IDs of all of them."""
    series, evidence_ids = defaultdict(dict), set()
    for field in FINANCE_FIELDS:
        for finding in context.findings_for("finance", field=field, usable=True) or ():
            year = _number(finding.get("year"))
            if year is not None:
                series[field][int(year)] = finding
                evidence_ids.add(finding.get("id"))
    return series, sorted(evidence_ids)


def _chart_dataset(context, series, years):
    """Data of the interactive chart, or ``None`` when no metric has a value."""
    indicators = {}
    for field, (label, unit, digits) in FINANCE_FIELDS.items():
        values = [
            _number(series[field][year].get("value")) if year in series.get(field, {}) else None
            for year in years
        ]
        if any(value is not None for value in values):
            indicators[field] = {
                "label": label,
                "zero": field in BALANCES,
                "variants": {
                    "abs": _variant({context.code: values}, {}, years, unit, digits, groups=False)
                },
            }
    if not indicators:
        return None
    return {
        "years": years,
        "entities": {context.code: context.town},
        "featured": [context.code],
        "highlight": context.code,
        "dims": [{"id": "unit", "label": "Jednotka", "options": [["abs", "Hodnota"]]}],
        "groups": {},
        "source": "Ověřené konsolidované finanční výstupy",
        "indicators": indicators,
    }


def _defer_annual_claims(context, slug, series, dataset):
    """Register every value of the chart; the exact tables show the same values."""
    for field in dataset["indicators"]:
        label, unit, _digits = FINANCE_FIELDS[field]
        for year in dataset["years"]:
            finding = series[field].get(year) or {}
            value = _number(finding.get("value"))
            if value is None:
                continue
            evidence_id = finding.get("id")
            context.defer_claim(
                slug,
                "Roční finanční ukazatele",
                f"{label} ({year})",
                evidence_ids=[evidence_id] if evidence_id else [],
                value=value,
                unit=unit,
                status=finding.get("consumption_status") or finding.get("status"),
                kind="finding_value" if evidence_id else "derived_scenario_linkage",
                source_reference="" if evidence_id else f"composition:finance:{field}:{year}",
            )


def _metric_guide(indicators):
    """What the metrics of the chart mean, by topic, with the anchor of their exact table."""
    guide = []
    for group in FINANCE_METRIC_GROUPS:
        metrics = [
            (indicators[field]["label"], meaning)
            for field, meaning in group["fields"].items()
            if field in indicators
        ]
        if metrics:
            guide.append({
                "question": group["question"],
                "table": group["table"],
                "anchor": group["anchor"],
                "metrics": metrics,
            })
    return guide


def _annual_series(context, slug, series, years, evidence_ids):
    """The chart of annual values, its guide and its exact tables."""
    dataset = _chart_dataset(context, series, years)
    if dataset is None:
        return None
    context.page_datasets.setdefault(slug, {})["finance"] = dataset
    explorer = _explorer_block(
        context,
        slug,
        "finance",
        dataset,
        "Historické finanční ukazatele",
        "Obec",
        evidence_ids=evidence_ids,
        source_reference="composition:finance evidence findings",
        note=(
            "Nominální hodnoty v běžných cenách; reálné ukazatele jsou označeny cenovým "
            "základem."
        ),
    )
    _defer_annual_claims(context, slug, series, dataset)
    tables = _dataset_exact_tables(
        dataset,
        [(group["table"], group["fields"], group["anchor"]) for group in FINANCE_METRIC_GROUPS],
        "Zobrazit přesné hodnoty",
    )
    return {
        "explorer": Markup(explorer),
        "guide": _metric_guide(dataset["indicators"]),
        "tables": Markup(tables),
        "evidence_ids": evidence_ids,
    }


def _budget_structure(context, slug, series, year):
    """Flows and balances of the last actual year, or ``None`` when none is known.

    Only gross flows share one axis; balances are differences of those flows and are stated
    in words and in the exact table, not as bars beside them.
    """
    if year is None:
        return None
    flows, balances, rows, evidence_ids = [], [], [], []
    for field in STRUCTURE_FIELDS:
        finding = series.get(field, {}).get(int(year))
        if not finding or finding.get("value") is None:
            continue
        value, label = _number(finding.get("value")), FINANCE_FIELDS[field][0]
        if field in BALANCES:
            balances.append((label, _money_cs(value, signed=True)))
        else:
            flows.append((label, value, None, None, finding.get("status"), ""))
        rows.append([label, _format_cell(value, 0), _status_label(finding.get("status"))])
        evidence_ids.append(finding.get("id"))
        context.add_claim(
            slug,
            "Struktura posledního skutečného roku",
            f"{label} ({year})",
            evidence_ids=[finding.get("id")],
            value=value,
            unit="CZK",
            status=finding.get("consumption_status"),
        )
    if not rows:
        return None
    return {"flows": flows, "balances": balances, "rows": rows, "evidence_ids": evidence_ids}


def _claim_benchmark(context, slug, item, focus, median):
    label = item.get("label_cs") or item.get("metric")
    unit = unit_cs(item.get("unit"))
    if median is not None:
        context.add_claim(
            slug,
            PEER_SECTION,
            f"Medián podobně velkých obcí: {label}",
            evidence_ids=[item["evidence_id"]],
            value=median,
            unit=unit,
            status=item.get("peer_median_status"),
        )
    if focus is not None:
        context.defer_claim(
            slug,
            PEER_SECTION,
            f"Obec: {label}",
            evidence_ids=[item["evidence_id"]],
            value=focus,
            unit=unit,
            status=item.get("focus_status") or "observed",
            kind="derived_scenario_linkage",
            source_reference=f"composition:finance:peer_comparison:{item.get('metric')}",
            numeric_check=False,
        )


def _benchmark_rows(context, slug, benchmarks, latest_year):
    """Table rows of the usable benchmarks and the evidence behind them."""
    rows, evidence_ids = [], []
    for item in benchmarks:
        focus, median = _number(item.get("focus_value")), _number(item.get("peer_median"))
        if item.get("usable") is False or (focus is None and median is None):
            continue
        observed, eligible = (
            item.get(f"peer_count_{kind}", "—") for kind in ("observed", "eligible")
        )
        rows.append([
            item.get("label_cs") or item.get("metric"),
            _format_cell(focus, 1),
            _format_cell(median, 1),
            unit_cs(item.get("unit")),
            f"{observed}/{eligible}",
            str(item.get("year") or latest_year),
        ])
        if item.get("evidence_id"):
            evidence_ids.append(item["evidence_id"])
            _claim_benchmark(context, slug, item, focus, median)
    return rows, evidence_ids


def _peer_band(context, slug, selection):
    """Population limits of the compared municipalities, or ``None`` when not recorded."""
    band = selection.get("population_band") or []
    low, high = map(_number, band) if len(band) == 2 else (None, None)
    population = _number(selection.get("focus_population"))
    limits = None
    if low is not None and high is not None:
        adaptive = "" if population is None else (
            f", tedy 50–150 % výchozí hodnoty pro obec ({cz_number(population, 0)} osob)"
        )
        limits = {
            "low": cz_number(low, 0),
            "high": cz_number(high, 0),
            "date": str(selection.get("focus_reference_date") or "").strip(),
            "rule": peer_band_rule_text(selection, adaptive_text=adaptive),
        }
        for name, label, value in (("lower", "Dolní", low), ("upper", "Horní", high)):
            _peer_claim(
                context, slug, f"{label} hranice pásma vrstevníků", int(value), "osob",
                f"upstream:finance:peer_comparison:population_band:{name}",
            )
    _peer_claim(
        context, slug, "Výchozí populace obce pro pásmo vrstevníků", population, "osob",
        "upstream:finance:peer_comparison:focus_population",
    )
    return limits


def _peer_count(context, slug, benchmarks, names):
    """Size of the fixed group: the largest eligible count, else the listed members."""
    eligible = [
        _number(item.get("peer_count_eligible"))
        for item in benchmarks
        if item.get("usable") is not False
    ]
    count = max((value for value in eligible if value is not None), default=len(names) or None)
    if count is None:
        return None
    _peer_claim(
        context, slug, "Počet vrstevníků v pevné kohortě", int(count), "obcí",
        "composition:manifest.finance.peer_comparison:peer_count_eligible",
    )
    return int(count)


def _peer_chart(context, benchmarks):
    return Markup(chart_components.comparison_chart(
        "Srovnání obce s mediánem podobně velkých obcí u vybraných ukazatelů. Každá "
        "dvojice má vlastní měřítko; jednotky jsou v tabulce.",
        context.town,
        [
            (
                str(item.get("label_cs") or item.get("metric") or ""),
                _number(item.get("focus_value")),
                _number(item.get("peer_median")),
            )
            for item in benchmarks
        ],
        _plain_number,
        own_scale=True,
    ))


def _peers(context, slug, peer, latest_year):
    """Comparison with similar municipalities; ``None`` when the run does not mention one."""
    if not peer.get("available"):
        return "unavailable" if peer else None
    recorded = peer.get("benchmarks") or []
    benchmarks = [item for item in recorded if isinstance(item, dict)]
    rows, evidence_ids = _benchmark_rows(context, slug, benchmarks, latest_year)
    if not rows:
        return None
    parameters = context.upstream_object("finance", "parameters.json") or {}
    names = _unique_peer_names(
        context.upstream_rows("finance", "peer_members.csv"),
        cohort_key="cohort",
        cohort_value=str(peer.get("primary_cohort") or "fixed"),
    )
    return {
        "band": _peer_band(context, slug, parameters.get("peer_comparison") or {}),
        "count": _peer_count(context, slug, benchmarks, names),
        "members": Markup(
            _peer_list_details("Seznam podobně velkých obcí pro finance", names)
        ),
        "chart": _peer_chart(
            context, [item for item in recorded[:4] if isinstance(item, dict)]
        ),
        "rows": rows,
        "evidence_ids": evidence_ids,
        "selection": [
            PEER_METHOD_CS.get(
                str(peer.get("method") or ""), "ověřené pravidlo výběru vrstevníků"
            ),
            PEER_COHORT_CS.get(
                str(peer.get("primary_cohort") or ""), "kohorta podle ověřeného pravidla"
            ),
            PEER_SELECTION_CS.get(
                str(peer.get("selection_status") or ""),
                "stav výběru vrstevníků je uveden v metodice",
            ),
        ],
    }


def _key_figures(context, slug, year):
    return Markup(_kpis(context, slug, "finance", [
        (f"latest_actual_{field}", f"{label} ({year})", "CZK", 0)
        for field, label in (
            ("total_revenue_czk_nominal", "Celkové příjmy"),
            ("total_expenditure_czk_nominal", "Celkové výdaje"),
            ("operating_balance_czk_nominal", "Provozní saldo"),
            ("debt_balance_czk_nominal", "Vybraný dluh"),
        )
    ]))


def finance_page(context: PublicationContext) -> dict:
    """Values for the finance template. Claims are registered in the order of the page."""
    slug = DOMAIN_PAGES["finance"][0]
    highlights = context.highlights.get("finance") or {}
    latest_year = highlights.get("latest_actual_year")
    key_figures = _key_figures(context, slug, latest_year)
    findings, evidence_ids = _annual_findings(context)
    years = sorted({year for by_year in findings.values() for year in by_year})
    price = highlights.get("price_index") or {}
    return {
        "town": context.town,
        "latest_year": latest_year,
        "key_figures": key_figures,
        "has_years": bool(years),
        "series": _annual_series(context, slug, findings, years, evidence_ids),
        "structure": _budget_structure(context, slug, findings, latest_year),
        "functional_expenditure": Markup(build_functional_expenditure_section(context, slug)),
        "peers": _peers(context, slug, highlights.get("peer_comparison") or {}, latest_year),
        "price_index": {
            "name": _price_index_cs(price.get("name")),
            "base_year": price.get("base_year"),
        } if price else None,
    }


def build_finance_page(context: PublicationContext):
    return domain_page(
        context,
        "finance",
        "finance.html",
        "Historické rozpočty, dluh, kapitálové výdaje a popisné srovnání s podobně velkými "
        "obcemi.",
        **finance_page(context),
    )
