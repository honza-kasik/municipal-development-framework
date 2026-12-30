"""The waste page of a composed website."""

# ruff: noqa: E501

from __future__ import annotations

import html

from municipal_framework import (
    chart_components,
    waste_publication,
)
from municipal_framework.publication_common import (
    DOMAIN_PAGES,
    PublicationContext,
    _exact_values,
    _method_note,
    _number,
    _peer_member_table,
    _peers_claim,
    _scope_box,
    _section,
    _territory_text,
    _unavailable_note,
    table_html,
    waste_publication_data,
)
from municipal_framework.publication_render import cz_number


def _waste_number(value, digits, unit):
    """Small quantities keep a decimal, so that they are not read as an observed zero."""
    if unit.startswith("kg") and digits == 0 and 0 < abs(value) < 10:
        return cz_number(value, 1) if abs(value) >= 0.05 else "méně než 0,1"
    return cz_number(value, digits)


def _waste_value(context, section, label, cell, digits, unit):
    """Formatted value with its claim; an unavailable value is a dash."""
    if cell["value"] is None:
        return "—"
    _peers_claim(context, waste_publication.PAGE_SLUG, section, label, cell, unit)
    return _waste_number(cell["value"], digits, unit)


def _waste_metric_tables(context, section, data, metrics, unit, digits, what):
    """Exact yearly values of the municipality and the medians of similar municipalities."""
    years = data["years"]
    tables = []
    for field, caption in (
        ("focus_value", f"{what} – {context.town}"),
        ("peer_median", f"{what} – medián podobně velkých obcí"),
    ):
        rows = []
        for metric, label in metrics:
            cells = [waste_publication.cell(data, metric, year, field) for year in years]
            if any(cell["value"] is not None for cell in cells):
                rows.append([label] + [
                    _waste_value(context, section, f"{caption}: {label} ({year})", cell, digits,
                                 unit)
                    for year, cell in zip(years, cells, strict=True)
                ])
        if rows:
            tables.append(
                table_html(caption, [("Ukazatel", "text")] + [(str(y), "num") for y in years], rows)
            )
    return "".join(tables)


def _waste_pair_chart(context, data, caption, items, year, digits, unit):
    return chart_components.comparison_chart(
        caption,
        context.town,
        [
            (label, *(waste_publication.cell(data, metric, year, field)["value"]
                      for field in ("focus_value", "peer_median")))
            for metric, label in items
        ],
        lambda value: f"{_waste_number(value, digits, unit)} {unit}",
    )


def _waste_peer_sentence(data):
    selection, count = data["selection"], data["count"]["value"]
    radius = _number(selection.get("effective_radius_km"))
    within = f"do {cz_number(radius, 0)} km" if radius is not None else "v dosahu výběru"
    if count is None:
        return "Srovnání s podobně velkými obcemi není k dispozici."
    if count == 0:
        return f"Srovnání chybí, protože {within} není žádná podobně velká obec."
    if not waste_publication.has_medians(data):
        known = max((entry["peers"] or 0 for entry in data["comparison"].values()), default=0)
        if known < count:
            return (
                f"Srovnání chybí: podobně velkých obcí je {within} {cz_number(count, 0)}, ale "
                f"použitelné údaje má nejvýš {known} z nich a to je na obvyklou hodnotu málo."
            )
        return (
            f"Srovnání chybí: podobně velkých obcí je {within} jen {cz_number(count, 0)} a to je "
            "na obvyklou hodnotu málo."
        )
    band = selection.get("population_band") or []
    size = (
        f" ({cz_number(band[0], 0)} až {cz_number(band[1], 0)} obyvatel v roce "
        f"{selection.get('baseline_year')})"
        if len(band) == 2 and None not in band
        else ""
    )
    return (
        f"Srovnáváme s podobně velkými obcemi{size} {within}, je jich {cz_number(count, 0)}. "
        "Obvyklá hodnota je medián: polovina z nich má víc a polovina míň."
    )


def _waste_summary(context, section, data):
    def shown(metric, year, field="focus_value"):
        item = waste_publication.cell(data, metric, year, field)
        unit = "Kč na obyvatele" if metric.endswith("_czk") else "kg na obyvatele"
        return _waste_value(context, section, f"{metric} {field} {year}", item, 0, unit)

    sentences = []
    year = waste_publication.latest_year(data, "municipal_waste_kg", "mixed_waste_kg")
    if year:
        total, mixed = shown("municipal_waste_kg", year), shown("mixed_waste_kg", year)
        if "—" not in (total, mixed):
            text = (
                f"V roce {year} připadlo na jednoho obyvatele <strong>{total} kg</strong> "
                f"komunálního odpadu, z toho <strong>{mixed} kg</strong> směsného."
            )
        elif mixed != "—":
            text = f"V roce {year} připadlo na jednoho obyvatele <strong>{mixed} kg</strong> směsného odpadu."
        else:
            text = f"V roce {year} připadlo na jednoho obyvatele <strong>{total} kg</strong> komunálního odpadu."
        usual = [
            shown(metric, year, "peer_median")
            for metric, own in (("municipal_waste_kg", total), ("mixed_waste_kg", mixed))
            if own != "—"
        ]
        if "—" not in usual:
            text += f" V podobně velkých obcích je to obvykle {' a '.join(usual)} kg."
        sentences.append(text)
    year = waste_publication.latest_year(data, "net_contribution_czk")
    if year:
        value = waste_publication.cell(data, "net_contribution_czk", year)["value"]
        if value >= 0:
            text = (
                f"Obec na odpady v roce {year} doplatila "
                f"<strong>{shown('net_contribution_czk', year)} Kč</strong> na obyvatele."
            )
            usual = shown("net_contribution_czk", year, "peer_median")
            if usual != "—":
                text += f" Obvyklý doplatek je {usual} Kč."
        else:
            text = f"Příjmy z odpadů byly v roce {year} vyšší než výdaje, obec tedy nedoplácela."
        sentences.append(text)
    else:
        sentences.append("Kolik obec na odpady doplatila, z dostupných údajů nejde určit.")
    return f"<p>{' '.join(sentences)}</p>"


def _waste_notes(context, section, data):
    """Only the notes that apply to this municipality, after the one that always applies."""
    from municipal_framework import waste

    def years_text(years):
        return ", ".join(str(year) for year in years)

    notes = [
        "Vyšší číslo nemusí znamenat, že lidé víc vyhazují. Mohlo se změnit i to, co obec "
        "hlásí, a v číslech může být odpad firem nebo jednorázových událostí."
    ]
    for material, first, start, last, end in waste_publication.jumps(data):
        label = waste.QUANTITIES[material][0]
        values = [
            _waste_value(context, section, f"{label} {year}", item, 0, "kg na obyvatele")
            for year, item in ((first, start), (last, end))
        ]
        notes.append(
            f"{html.escape(label)}: {values[0]} kg na obyvatele v roce {first} a {values[1]} kg "
            f"v roce {last}. Tak velký rozdíl může znamenat změnu v hlášení, důvod data neuvádějí."
        )
    corrected, changed = waste_publication.corrections_of(data), []
    for year in data["years"]:
        total = data["quantities"].get(("municipal_waste", year))
        if not total or not total["adjustment"]:
            continue
        shown = [
            _waste_value(context, section, f"Komunální odpad {kind} ({year})", total[key], 0,
                         "kg na obyvatele")
            for kind, key in (("hlášený", "reported_kg"), ("započtený", "adjusted_kg"))
        ]
        if "—" not in shown and shown[0] != shown[1]:
            changed.append(f"{year}: hlášeno {shown[0]} kg, započteno {shown[1]} kg")
    if corrected["years"]:
        text = (
            f"Vydavatel dat opravil hlášená množství ({years_text(corrected['years'])}). Důvod: "
            + "; ".join(
                f"{reason} ({', '.join(names)})" if names else reason
                for reason, names in corrected["reasons"].items()
            )
            + "."
        )
        if changed:
            text += f" Komunální odpad na obyvatele, {'; '.join(changed)}."
        notes.append(html.escape(text))
    missing = [
        year for year in data["years"]
        if waste_publication.cell(data, "municipal_waste_kg", year)["value"] is None
    ]
    if missing:
        notes.append(f"Použitelné hlášení o množství odpadu chybí za roky: {years_text(missing)}.")
    unseen = waste_publication.years_with(data, waste.COSTS_NOT_VISIBLE)
    unstated = [
        year for year in data["years"]
        if waste_publication.cell(data, "net_contribution_czk", year)["value"] is None
    ]
    hidden = [
        year for year in waste_publication.years_with(data, waste.COSTS_INCOMPLETE)
        if year not in unstated
    ]
    if hidden:
        notes.append(
            "Doplatek počítáme z výdajů, které má obec v rozpočtu vedené jako odpady. Obec "
            "zároveň platí příspěvek vlastní organizaci na komunální služby. Pokud z něj hradí "
            f"i část nákladů na odpady, je skutečný doplatek vyšší ({years_text(hidden)})."
        )
    if unseen:
        notes.append(
            "Výdaje na odpady nejsou v odpadových položkách rozpočtu vidět, doplatek proto "
            f"neuvádíme ({years_text(unseen)})."
        )
    if other := [year for year in unstated if year not in unseen]:
        notes.append(
            f"Doplatek neuvádíme za roky {years_text(other)}: použitelné údaje chybí "
            "nebo rozpočet žádné výdaje na odpady neobsahuje."
        )
    if higher := waste_publication.years_with(data, waste.REVENUE_HIGHER):
        notes.append(
            f"Příjmy z odpadů byly vyšší než výdaje ({years_text(higher)}), doplatek je proto "
            "záporný. Důvod rozpočet neuvádí, může jít i o platby za jiný rok."
        )
    if no_fee := waste_publication.years_with(data, waste.NO_FEE):
        notes.append(
            f"Rozpočet neuvádí žádný poplatek za odpady ({years_text(no_fee)}). Neznamená to, že "
            "je svoz zdarma: obyvatelé mohou platit jinak, například za službu."
        )
    year = waste_publication.latest_year(data, "net_contribution_czk")
    flagged = data["comparison"].get(("net_contribution_czk", year), {}).get("incomplete_peers")
    if flagged and waste_publication.has_medians(data):
        notes.append(
            "Také některé srovnávané obce platí příspěvek vlastní organizaci, takže jejich "
            f"doplatek může být vyšší. Počet takových obcí v roce {year}: {flagged}."
        )
    if change := data["focus_territorial_change_year"]:
        notes.append(
            f"{_territory_text(data, change)}, roky před ním a po něm nemusí být plně "
            "srovnatelné."
        )
    return "<ul>" + "".join(f"<li>{note}</li>" for note in notes) + "</ul>"


def build_waste_page(context: PublicationContext):
    from municipal_framework import waste

    slug, title = DOMAIN_PAGES["waste"]
    data = waste_publication_data(context)
    body = [f"<h1>{html.escape(title)}</h1>", _scope_box(context, "waste")]
    page = {
        "slug": slug, "title": title,
        "summary": "Kolik odpadu obec vyprodukuje, kolik se vytřídí a kolik na něj obec doplácí.",
    }
    if data.get("status") != "available":
        body.append(_unavailable_note("Ověřená data o odpadech nejsou v této edici k dispozici."))
        return {**page, "body": "".join(body)}
    years = data["years"]
    peers_label = "Podobně velké obce (medián)"

    section = "Množství odpadu"
    charts = []
    for metric, caption in (
        ("mixed_waste_kg", "Směsný odpad (kg na obyvatele)"),
        ("municipal_waste_kg", "Komunální odpad celkem (kg na obyvatele)"),
    ):
        series = [
            (label, values)
            for label, field in ((context.town, "focus_value"), (peers_label, "peer_median"))
            if (values := {
                year: value for year in years
                if (value := waste_publication.cell(data, metric, year, field)["value"]) is not None
            })
        ]
        if any(label == context.town for label, _values in series):
            charts.append(
                chart_components.line_chart(caption, series, zero=True, context=(peers_label,))
            )
    totals = [
        (key, waste.QUANTITIES[key.removesuffix("_kg")][0])
        for key in ("municipal_waste_kg", "mixed_waste_kg", "bulky_waste_kg")
    ]
    content = [
        _waste_summary(context, section, data),
        f"<p>Údaje o odpadech jsou za roky {years[0]} až {years[-1]}. "
        f"{_waste_peer_sentence(data)}</p>",
        f'<div class="line-chart-pair">{"".join(charts)}</div>' if charts else "",
    ]
    if tables := _waste_metric_tables(
        context, section, data, totals, "kg na obyvatele", 1, "Množství odpadu (kg na obyvatele)"
    ):
        content.append(_exact_values(tables, "Zobrazit přesná množství"))
    body.append(_section(section, "".join(content), waste_publication.SECTION_ANCHOR))

    section = "Co se vytřídí"
    materials = [(f"{key}_kg", waste.QUANTITIES[key][0]) for key in waste_publication.MATERIALS]
    year = waste_publication.latest_year(data, *(metric for metric, _label in materials))
    content = []
    if rate_year := waste_publication.latest_year(data, "sorting_rate"):
        rate, usual = (
            _waste_value(
                context, section, f"Oficiální míra třídění {field} ({rate_year})",
                waste_publication.cell(data, "sorting_rate", rate_year, field), 0, "%",
            )
            for field in ("focus_value", "peer_median")
        )
        text = f"V roce {rate_year} byla oficiální míra třídění <strong>{rate} %</strong>"
        content.append(f"<p>{text}{f', obvykle je to {usual} %' if usual != '—' else ''}.</p>")
    if year:
        content.append(
            _waste_pair_chart(
                context, data, f"Vytříděný odpad v roce {year}", materials, year, 0, "kg"
            )
        )
    tables = _waste_metric_tables(
        context, section, data, materials, "kg na obyvatele", 1, "Vytříděný odpad (kg na obyvatele)"
    ) + _waste_metric_tables(
        context, section, data, [("sorting_rate", "Oficiální míra třídění")], "%", 1,
        "Míra třídění (%)",
    )
    if tables:
        content.append(_exact_values(tables, "Zobrazit přesné hodnoty třídění"))
    if content:
        body.append(_section(section, "".join(content), waste_publication.SORTED_ANCHOR))

    section = "Kolik to stojí"
    money = [(f"{key}_czk", waste_publication.MONEY_LABELS[key]) for key in waste_publication.MONEY]
    year = waste_publication.latest_year(data, *(metric for metric, _label in money))
    content = [
        "<p>Doplatek obce je to, co zbývá z běžných výdajů na odpady po odečtení poplatků a "
        "ostatních příjmů. Investice v něm nejsou.</p>"
    ]
    if year:
        content.append(
            _waste_pair_chart(
                context, data, f"Na jednoho obyvatele v roce {year}", money, year, 0, "Kč"
            )
        )
        share = (data["finance"].get(year) or {}).get("purchased_services_share_pct")
        if share and share["value"] is not None:
            shown = _waste_value(
                context, section, f"Podíl nakoupených služeb ({year})", share, 0, "%"
            )
            content.append(
                f"<p>Nakoupené služby tvoří {shown} % výdajů obce na odpady. Co přesně zahrnují a "
                "kdo je dodal, rozpočet neuvádí.</p>"
            )
        amounts = [
            [label] + [
                _waste_value(
                    context, section, f"{label} celkem ({item})",
                    (data["finance"].get(item) or {}).get(key) or {"value": None}, 0, "Kč",
                )
                for item in years
            ]
            for key, label in waste_publication.MONEY_LABELS.items()
        ]
        tables = _waste_metric_tables(
            context, section, data, money, "Kč na obyvatele", 0,
            "Výdaje a příjmy (Kč na obyvatele)",
        ) + table_html(
            f"Výdaje a příjmy celkem (Kč) – {context.town}",
            [("Ukazatel", "text")] + [(str(item), "num") for item in years], amounts,
        )
        content.append(_exact_values(tables, "Zobrazit přesné částky"))
    else:
        content.append(_unavailable_note("Výdaje a příjmy obce na odpady se nepodařilo ověřit."))
    body.append(_section(section, "".join(content), waste_publication.COST_ANCHOR))

    section = "Na co dát pozor"
    content = [_waste_notes(context, section, data)]
    if data["members"]:
        content.append(
            _exact_values(
                _peer_member_table(
                    "Srovnávané obce", data["members"], data["selection"].get("baseline_year")
                ),
                "Se kterými obcemi srovnáváme",
            )
        )
    content.append(
        _method_note(
            "Zdroj množství: hlášení obcí v systému VISOH2 Ministerstva životního prostředí, "
            '<a href="https://odpadyvdatech.cz/metodika.html">úprava Odpady v datech (INCIEN)</a>, '
            "licence CC BY 4.0. Zdroj částek: MONITOR Státní pokladny, paragrafy 3721–3729, "
            "skutečné částky bez přepočtu na inflaci. Na obyvatele dělíme počtem obyvatel k 1. "
            "lednu. Cenu za tunu ani kvalitu svozu z těchto dat určit nejde."
        )
    )
    body.append(_section(section, "".join(content), waste_publication.NOTES_ANCHOR))
    return {**page, "body": "".join(body)}
