"""Presentation of validated conditional age composition on Czech pages.

All numbers come from gated composition findings prepared by
:mod:`municipal_framework.age_composition`.  The page has a static, readable default
chart/table and an optional progressive enhancement for choosing other available age
groups, scenarios and years.  Overlapping groups are shown as separate series and are
never summed into an additive total.
"""

from __future__ import annotations

import html

from municipal_framework.age_composition import (
    CATALOG_BY_ID,
    MAIN_GROUPS,
    age_finding_id,
    csv_rows_for_presentation,
    presentation_from_findings,
    scenario_label_cs,
)
from municipal_framework.publication_edition import table_html
from municipal_framework.publication_render import cz_number

SECTION_TITLE = "Jak se může změnit věkové složení obyvatel?"
SECTION_ANCHOR = "vekove-slozeni"
CSV_PATH = "data/vekove-slozeni.csv"
CSV_FIELDS = (
    "scenario_or_method",
    "scenario_label",
    "reference_date",
    "year",
    "age_group",
    "label",
    "age_range",
    "sex",
    "resolution",
    "population",
    "unit",
    "status",
    "finding_id",
)
DEFAULT_SCENARIO = "recent"
COLORS = ("#1b64be", "#c05a1b", "#008a5a", "#8a3fa0", "#b58b00", "#4b6b8a")
DASHES = ("", "7 4", "2 4", "10 4 2 4", "5 3", "1 5")


def age_composition_data(context):
    """Return cached validated publication facts derived from composition findings."""
    cached = getattr(context, "_age_composition_data", None)
    if cached is not None:
        return cached
    data = presentation_from_findings(
        context.findings,
        effective_horizon=context.effective_horizon,
        reference_scenario=DEFAULT_SCENARIO,
    )
    context._age_composition_data = data
    return data


def _finding_for(context, group_id, scenario, year, *, baseline_year=None):
    group = CATALOG_BY_ID[group_id]
    original_id = age_finding_id(
        scenario,
        year,
        group["resolution"],
        group_id,
        baseline_year=baseline_year,
    )
    return context.usable_original("demography", original_id)


def _format(value, digits=1):
    if value is None:
        return "—"
    return cz_number(value, digits)


def _value_at(presentation, group_id, scenario, year):
    group = next(
        (item for item in presentation.get("groups") or [] if item["id"] == group_id),
        None,
    )
    if group is None:
        return None
    years = presentation.get("years") or []
    if year not in years:
        return None
    values = (group.get("values") or {}).get(scenario) or []
    index = years.index(year)
    return values[index] if index < len(values) else None


def _public_payload(presentation):
    return {
        "status": presentation.get("status"),
        "years": list(presentation.get("years") or []),
        "scenarios": list(presentation.get("scenarios") or []),
        "reference_scenario": presentation.get("reference_scenario"),
        "default_groups": list(presentation.get("default_groups") or []),
        "available_group_count": presentation.get("available_group_count") or 0,
        "available_scenario_count": presentation.get("available_scenario_count") or 0,
        "unit": presentation.get("unit") or "osob",
        "status_label": presentation.get("status_label") or "conditional_scenario",
        "effective_horizon": presentation.get("effective_horizon"),
        "reference_dates": list(presentation.get("reference_dates") or []),
        "groups": [
            {
                "id": group["id"],
                "label": group["label"],
                "short_label": group.get("short_label"),
                "age_range": group.get("age_range"),
                "age_low": group.get("age_low"),
                "age_high": group.get("age_high"),
                "sex": group.get("sex"),
                "resolution": group.get("resolution"),
                "section": group.get("section"),
                "derived": bool(group.get("derived")),
                "available_with_values": bool(group.get("available_with_values")),
                "values": group.get("values") or {},
            }
            for group in presentation.get("groups") or []
        ],
    }


def age_public_payload(context):
    return _public_payload(age_composition_data(context))


def age_csv_export(context):
    data = age_composition_data(context)
    if data.get("status") != "available":
        return None
    rows = csv_rows_for_presentation(data)
    if not rows:
        return None
    return CSV_FIELDS, rows


def _svg_chart(presentation, group_ids, scenario, years, title):
    selected = [
        group
        for group_id in group_ids
        for group in presentation.get("groups") or []
        if group["id"] == group_id
    ]
    year_indices = [index for index, year in enumerate(presentation["years"]) if year in years]
    if not selected or not year_indices:
        return "<p>Graf nelze zobrazit: nejsou vybrány žádné dostupné skupiny.</p>"
    plot_years = [presentation["years"][index] for index in year_indices]
    series = []
    maximum = 0.0
    for group in selected:
        raw = (group.get("values") or {}).get(scenario) or []
        points = []
        for year in plot_years:
            index = presentation["years"].index(year)
            value = raw[index] if index < len(raw) else None
            if value is not None:
                value = float(value)
                maximum = max(maximum, value)
            points.append((year, value))
        if any(value is not None for _year, value in points):
            series.append((group, points))
    if not series:
        return "<p>Graf nelze zobrazit: pro vybraný scénář a období nejsou dostupné hodnoty.</p>"
    maximum = maximum or 1.0
    # Rounded upper tick above the maximum.
    magnitude = 10 ** max(0, len(str(int(maximum))) - 1)
    step = max(1.0, magnitude)
    while step * 4 < maximum:
        step *= 2
    upper = step * (int(maximum / step) + 1)
    width, height = 760, 360
    left, right, top, bottom = 64, 112, 46, 42
    plot_w = width - left - right
    plot_h = height - top - bottom

    def x_pos(index):
        if len(plot_years) == 1:
            return left + plot_w / 2
        return left + index * plot_w / (len(plot_years) - 1)

    def y_pos(value):
        return top + plot_h - (float(value) / upper) * plot_h

    lines = [
        f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" '
        f'aria-label="{html.escape(title)}; přesné hodnoty jsou v tabulce pod grafem" '
        'font-size="12" class="static-chart age-line-chart">',
        f'<text x="8" y="19" font-weight="600">{html.escape(title)}</text>',
    ]
    ticks = 4
    for tick in range(ticks + 1):
        value = upper * tick / ticks
        y = y_pos(value)
        lines.append(
            f'<line x1="{left}" x2="{width - right}" y1="{y:.1f}" y2="{y:.1f}" '
            'stroke="#dbe4ee" stroke-width="1"/>'
        )
        lines.append(
            f'<text x="{left - 8}" y="{y + 4:.1f}" text-anchor="end" fill="#40536b">'
            f"{html.escape(format(round(value), ',').replace(',', ' '))}</text>"
        )
    max_x_labels = min(len(plot_years), 10)
    stride = max(1, int(len(plot_years) / max_x_labels))
    label_indices = list(range(0, len(plot_years), stride))
    if label_indices[-1] != len(plot_years) - 1:
        label_indices.append(len(plot_years) - 1)
    for index in label_indices:
        lines.append(
            f'<text x="{x_pos(index):.1f}" y="{height - 14}" text-anchor="middle" '
            f'fill="#40536b">{plot_years[index]}</text>'
        )
    for series_index, (group, points) in enumerate(series):
        color = COLORS[series_index % len(COLORS)]
        dash = DASHES[series_index % len(DASHES)]
        segments = []
        current = []
        for index, (year, value) in enumerate(points):
            if value is None:
                if current:
                    segments.append(current)
                    current = []
                continue
            current.append((index, year, value))
        if current:
            segments.append(current)
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        for segment in segments:
            coords = " ".join(
                f"{x_pos(index):.1f},{y_pos(value):.1f}"
                for index, _year, value in segment
            )
            lines.append(
                f'<polyline points="{coords}" fill="none" stroke="{color}" '
                f'stroke-width="2.6"{dash_attr} stroke-linecap="round" '
                'stroke-linejoin="round"/>'
            )
            for index, year, value in segment:
                lines.append(
                    f'<circle cx="{x_pos(index):.1f}" cy="{y_pos(value):.1f}" r="3.1" '
                    f'fill="{color}"><title>{html.escape(group["label"])} – '
                    f"{year}: {html.escape(cz_number(value, 1))} osob</title></circle>"
                )
        # Right-hand label with last available value (kept limited to avoid clutter).
        last_index, last_year, last_value = next(
            (
                (plot_years.index(year), year, value)
                for year, value in reversed(points)
                if value is not None
            ),
            (None, None, None),
        )
        if last_value is not None and len(series) <= 6:
            lines.append(
                f'<text x="{width - right + 7}" y="{y_pos(last_value) + 4:.1f}" '
                f'fill="{color}" font-weight="600">'
                f"{html.escape(group.get('short_label') or group['label'])} "
                f"{html.escape(cz_number(last_value, 0))}</text>"
            )
    # Legend under the title.
    legend_x = 8
    legend_y = 35
    for series_index, (group, _points) in enumerate(series):
        color = COLORS[series_index % len(COLORS)]
        dash = DASHES[series_index % len(DASHES)]
        label = group.get("short_label") or group["label"]
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        lines.append(
            f'<line x1="{legend_x}" x2="{legend_x + 18}" y1="{legend_y}" y2="{legend_y}" '
            f'stroke="{color}" stroke-width="2.6"{dash_attr}/>'
        )
        lines.append(
            f'<text x="{legend_x + 23}" y="{legend_y + 4}" fill="#21354d">'
            f"{html.escape(label)}</text>"
        )
        legend_x += 30 + max(38, len(label) * 7)
    lines.append("</svg>")
    return "".join(lines)


def _default_static_table(presentation, scenario, years):
    groups = [
        group
        for group in presentation.get("groups") or []
        if group["id"] in (presentation.get("default_groups") or MAIN_GROUPS)
    ]
    if not groups or not years:
        return ""
    columns = [("Stav k 31. 12.", "num")] + [
        (group["label"], "num") for group in groups
    ]
    rows = []
    for year in years:
        row = [year]
        for group in groups:
            values = (group.get("values") or {}).get(scenario) or []
            index = presentation["years"].index(year)
            value = values[index] if index < len(values) else None
            row.append(_format(value, 1))
        rows.append(row)
    caption = (
        "Věkové složení – přesné hodnoty "
        f"(scénář {scenario_label_cs(scenario)}, osoby; stav k 31. 12.)"
    )
    return table_html(caption, columns, rows)


def _all_values_table(presentation):
    years = presentation.get("years") or []
    scenarios = presentation.get("scenarios") or []
    groups = presentation.get("groups") or []
    if not years or not scenarios or not groups:
        return ""
    columns = [
        ("Scénář", "text"),
        ("Věková skupina", "text"),
        ("Věk", "text"),
        ("Pohlaví", "text"),
    ] + [(f"{year}", "num") for year in years]
    rows = []
    for scenario in scenarios:
        scenario_id = scenario["id"]
        for group in groups:
            values = (group.get("values") or {}).get(scenario_id) or []
            row = [
                scenario["label"],
                group["label"],
                group["age_range"],
                "ženy" if group.get("sex") == "female" else "všichni",
            ]
            for index, _year in enumerate(years):
                value = values[index] if index < len(values) else None
                row.append(_format(value, 1))
            rows.append(row)
    return table_html(
        "Všechny dostupné věkové skupiny a scénáře (přesné hodnoty, osoby, stav k 31. 12.)",
        columns,
        rows,
    )


def _controls_html(presentation):
    groups = presentation.get("groups") or []
    default_groups = presentation.get("default_groups") or []
    scenarios = presentation.get("scenarios") or []
    years = presentation.get("years") or []
    reference = presentation.get("reference_scenario") or DEFAULT_SCENARIO
    selected_labels = [
        group["label"] for group in groups if group["id"] in default_groups
    ]
    sections = (
        ("main", "Hlavní přehled"),
        ("policy", "Věkové skupiny podle věkové politiky"),
        ("five_year", "Pětiletá věková pásma"),
    )
    group_fields = []
    for section_id, legend in sections:
        items = [group for group in groups if group.get("section") == section_id]
        if not items:
            continue
        labels = []
        for group in items:
            checked = " checked" if group["id"] in default_groups else ""
            available = group.get("available_with_values") or group.get("values")
            disabled = "" if available else " disabled"
            note = " (odvozeno)" if group.get("derived") else ""
            sex_note = " – pouze ženy" if group.get("sex") == "female" else ""
            labels.append(
                '<label class="age-group-option">'
                f'<input type="checkbox" name="age-group" value="{html.escape(group["id"])}"'
                f"{checked}{disabled}> "
                f'<span>{html.escape(group["label"])} '
                f'({html.escape(group["age_range"])}){note}{sex_note}</span>'
                "</label>"
            )
        group_fields.append(
            f'<fieldset class="age-group-fieldset"><legend>{html.escape(legend)}</legend>'
            + "".join(labels)
            + "</fieldset>"
        )
    scenario_options = "".join(
        f'<option value="{html.escape(item["id"])}"'
        + (" selected" if item["id"] == reference else "")
        + f'>{html.escape(item["label"])} ({html.escape(item["id"])})</option>'
        for item in scenarios
    )
    year_options = "".join(
        f'<option value="{year}">{year}</option>' for year in years
    )
    return (
        '<div class="age-controls">'
        '<div class="age-controls-main">'
        '<div class="age-field"><label for="age-scenario">Scénář</label>'
        f'<select id="age-scenario" class="age-scenario">{scenario_options}</select></div>'
        '<fieldset class="age-field age-period"><legend>Období</legend>'
        '<label for="age-from">od</label>'
        f'<select id="age-from" class="age-from">{year_options}</select>'
        '<label for="age-to">do</label>'
        f'<select id="age-to" class="age-to">{year_options}</select>'
        "</fieldset>"
        '<button type="button" class="age-groups-button" aria-expanded="false" '
        'aria-controls="age-groups-panel">Vybrat věkové skupiny</button>'
        "</div>"
        '<div id="age-groups-panel" class="age-groups-panel" hidden>'
        '<p class="age-panel-note">Zaškrtněte skupiny, které chcete zobrazit. '
        "Překrývající se skupiny se zobrazují odděleně a nikdy se nesčítají do celku.</p>"
        + "".join(group_fields)
        + "</div>"
        '<p class="age-selection-status" aria-label="Zobrazeno '
        f'{len(default_groups)} z {len(groups)} dostupných věkových skupin; scénář 1 z '
        f'{len(scenarios)} dostupných scénářů"><strong class="age-selected-count">'
        f"{len(default_groups)}</strong> z <strong>{len(groups)}</strong> dostupných "
        'věkových skupin; scénář <strong class="age-scenario-count">1</strong> z '
        f"<strong>{len(scenarios)}</strong> dostupných scénářů. "
        f'<span class="age-selected-labels">{html.escape(", ".join(selected_labels))}</span></p>'
        "</div>"
    )


def _explanation(context, slug, presentation):
    """Build concise evidence-linked municipality explanation."""
    years = presentation.get("years") or []
    scenario = presentation.get("reference_scenario") or DEFAULT_SCENARIO
    scenario_ids = [item["id"] for item in presentation.get("scenarios") or []]
    if len(years) < 2 or scenario not in scenario_ids:
        return ""
    start_year, end_year = years[0], years[-1]
    scenario_text = scenario_label_cs(scenario)
    claims_added = []

    def claim(label, finding, value):
        if finding is None or value is None:
            return None
        finding_id = finding.get("id")
        if not finding_id:
            return None
        context.add_claim(
            slug,
            SECTION_TITLE,
            label,
            kind="finding_value",
            evidence_ids=[finding_id],
            value=float(value),
            unit="osob",
            status=(
                finding.get("consumption_status")
                or finding.get("status")
                or "conditional_scenario"
            ),
            source_reference=finding.get("source_reference")
            or (
                "upstream:demography:projection_groups.csv:"
                f"scenario={scenario}:year={end_year}:age_group={finding.get('age_group')}"
            ),
        )
        claims_added.append(finding_id)
        return finding_id

    def value_data(group_id):
        start = _value_at(presentation, group_id, scenario, start_year)
        end = _value_at(presentation, group_id, scenario, end_year)
        if start is None or end is None:
            return None
        start_finding = _finding_for(context, group_id, scenario, start_year)
        end_finding = _finding_for(context, group_id, scenario, end_year)
        change_finding = _finding_for(
            context, group_id, scenario, end_year, baseline_year=start_year
        )
        if start_finding is None or end_finding is None:
            return None
        return {
            "start": start,
            "end": end,
            "change": end - start,
            "start_finding": start_finding,
            "end_finding": end_finding,
            "change_finding": change_finding,
            "label": CATALOG_BY_ID[group_id]["label"],
        }

    def trend_sentence(data, subject, start_label="", end_label=""):
        if data is None:
            return None
        difference = data["change"]
        if abs(difference) < 0.5:
            phrase = (
                f"{subject} zůstává přibližně na {_format(data['start'], 0)} obyvatelích "
                f"na konci roku {start_year} i {_format(data['end'], 0)} na konci roku {end_year}."
            )
            claim(f"Vysvětlení – {subject} ({start_year})", data["start_finding"], data["start"])
            claim(f"Vysvětlení – {subject} ({end_year})", data["end_finding"], data["end"])
            return phrase
        claim(f"Vysvětlení – {subject} ({start_year})", data["start_finding"], data["start"])
        claim(f"Vysvětlení – {subject} ({end_year})", data["end_finding"], data["end"])
        if data["change_finding"] is None:
            return (
                f"{subject} je {_format(data['start'], 0)} (konec roku {start_year}) "
                f"a {_format(data['end'], 0)} (konec roku {end_year})."
            )
        verb = "klesá" if difference < 0 else "roste"
        direction = "méně" if difference < 0 else "více"
        phrase = (
            f"{subject} {verb} z {_format(data['start'], 0)} (konec roku {start_year}) "
            f"na {_format(data['end'], 0)} (konec roku {end_year}), tedy o "
            f"{_format(abs(difference), 0)} osob {direction}."
        )
        claim(
            f"Vysvětlení – změna {subject} ({start_year}–{end_year})",
            data["change_finding"],
            difference,
        )
        return phrase

    total = value_data("total")
    children = value_data("children_0_14")
    school = value_data("school_6_14")
    working = value_data("working_age_15_64")
    seniors = value_data("age_65_plus")
    oldest = value_data("age_85_plus")
    sentences = []
    subjects = {
        "total": f"Celkový počet obyvatel ve scénáři „{scenario_text}“",
        "children_0_14": "Počet dětí 0–14 let",
        "school_6_14": "Počet obyvatel ve školním věku 6–14 let",
        "working_age_15_64": "Počet obyvatel 15–64 let",
        "age_65_plus": "Počet seniorů 65+",
        "age_85_plus": "Počet obyvatel 85+",
    }
    for group_id, data in (
        ("total", total),
        ("children_0_14", children),
        ("school_6_14", school),
        ("working_age_15_64", working),
        ("age_65_plus", seniors),
        ("age_85_plus", oldest),
    ):
        if data is not None:
            sentence = trend_sentence(data, subjects[group_id])
            if sentence:
                sentences.append(sentence)
    if not sentences:
        return ""
    return (
        '<div class="age-explanation">'
        "<h3>Co z výsledků vyplývá</h3>"
        "<p>"
        + html.escape(" ".join(sentences))
        + "</p>"
        '<p class="age-explanation-note">Jde o podmíněný scénář podle zadaných předpokladů, '
        "nikoli o předpověď. Čísla popisují obyvatele podle věku; školní věk 6–14 let "
        "není počtem žáků a věková struktura sama o sobě nevyjadřuje skutečnou poptávku "
        "po školách, zdravotních nebo sociálních službách.</p>"
        "</div>"
    )


def build_age_composition_section(context, slug="obyvatelstvo"):
    """Return HTML for the age composition section (or an unavailable explanation)."""
    presentation = age_composition_data(context)
    if presentation.get("status") != "available":
        return (
            '<section class="finding" id="vekove-slozeni">'
            f"<h2>{html.escape(SECTION_TITLE)}</h2>"
            '<aside class="caveat" role="note"><p><strong>Důležité omezení</strong> '
            "Věkové složení podmíněných scénářů není v tomto ověřeném běhu k dispozici "
            "v dostupném horizontu. Chybějící údaje nejsou nahrazeny nulou.</p></aside>"
            "</section>"
        )
    years = presentation["years"]
    default_groups = list(presentation.get("default_groups") or [])
    reference = presentation.get("reference_scenario") or DEFAULT_SCENARIO
    units = presentation.get("unit") or "osob"
    all_table = _all_values_table(presentation)
    default_table = _default_static_table(presentation, reference, years)
    chart_title = (
        f"Podmíněný vývoj věkových skupin – {scenario_label_cs(reference)}, "
        f"{years[0]}–{years[-1]} (osoby, stav k 31. 12.)"
    )
    static_chart = _svg_chart(
        presentation, default_groups, reference, years, chart_title
    )
    controls = _controls_html(presentation)
    # Default summary values (readable before any JavaScript interaction).
    summary_parts = []
    for group_id in default_groups:
        value = _value_at(presentation, group_id, reference, years[-1])
        if value is not None:
            summary_parts.append(
                f"{CATALOG_BY_ID[group_id]['label']}: {_format(value, 0)}"
            )
    static_summary = (
        f"V posledním zobrazeném roce {years[-1]} podle scénáře "
        f"„{scenario_label_cs(reference)}“: " + "; ".join(summary_parts) + " osob."
        if summary_parts
        else ""
    )
    # Claims for default chart/table values and dataset linkage.
    default_finding_ids = []
    for group_id in default_groups:
        for year in years:
            finding = _finding_for(context, group_id, reference, year)
            if finding is None or finding.get("value") is None:
                continue
            default_finding_ids.append(finding.get("id"))
            context.defer_claim(
                slug,
                SECTION_TITLE,
                f"{CATALOG_BY_ID[group_id]['label']} – {scenario_label_cs(reference)} "
                f"({year}, {units})",
                evidence_ids=[finding.get("id")],
                value=float(finding["value"]),
                unit=units,
                status=finding.get("consumption_status")
                or finding.get("status")
                or "conditional_scenario",
                kind="finding_value",
                source_reference=finding.get("source_reference")
                or (
                    "upstream:demography:projection_groups.csv:"
                    f"scenario={reference}:year={year}:age_group={group_id}"
                ),
            )
    context.add_claim(
        slug,
        SECTION_TITLE,
        "Interaktivní graf věkového složení a jeho přesná tabulková alternativa",
        kind="figure_dataset",
        evidence_ids=list(dict.fromkeys(default_finding_ids)),
        source_reference=f"assets/data/vekove_slozeni.json; {CSV_PATH}",
        note=(
            "Hodnoty grafu a tabulky odpovídají analytickým findings v evidence; "
            "skupiny se nikdy nesčítají přes překryv ani přes pohlaví."
        ),
    )
    explanation = _explanation(context, slug, presentation)
    overlap_note = (
        "Vybrané skupiny se věkově překrývají; zobrazují se odděleně a nelze je "
        "sčítat do společného celku."
    )
    body = (
        '<p class="age-intro">Podmíněné scénáře ukazují, jak by se mohlo měnit '
        "věkové složení obyvatel obce podle zadaných předpokladů. Podkladová data "
        "pocházejí z ověřeného demografického běhu (projection_groups.csv). Hodnoty "
        f"jsou v {units} ke stavu k 31. 12. příslušného roku; referenční datum "
        "udává počet obyvatel ke konci kalendářního roku, nikoli během roku. "
        f"Zobrazené období je {years[0]}–{years[-1]} a končí efektivním horizontem "
        f"{presentation.get('effective_horizon') or years[-1]}.</p>"
        + controls
        + f'<p class="age-summary" aria-live="polite">{html.escape(static_summary)}</p>'
        + f'<p class="age-overlap-warning" role="status" hidden>{html.escape(overlap_note)}</p>'
        + '<div class="age-chart-layout">'
        + '<figure class="static-figure age-static-figure">'
        + "<figcaption>"
        + html.escape(chart_title)
        + ". Výchozí výběr: děti 0–14, obyvatelé 15–64 a senioři 65+. "
        "Přesné hodnoty jsou v tabulce vedle grafu.</figcaption>"
        + static_chart
        + "</figure>"
        + '<div class="age-interactive-chart" hidden></div>'
        + "</div>"
        + '<details class="age-exact" open><summary>Zobrazit přesné hodnoty</summary>'
        + '<p class="age-table-note">Tabulka obsahuje plné přesné hodnoty pro zvolený '
        "scénář, věkové skupiny a období. Pomlčka znamená nedostupnou hodnotu, nikoli nulu. "
        "Skupiny se překrývají pouze tehdy, pokud to ukazuje upozornění; nikdy se "
        "nesčítají do společného celku.</p>"
        + f'<div class="age-static-default">{default_table}</div>'
        + '<div class="age-dynamic-values" hidden></div>'
        + "</details>"
        + '<p class="age-downloads">'
        + f'<a href="{CSV_PATH}" download="vekove-slozeni.csv">'
        "Stáhnout CSV všech dostupných hodnot</a>"
        + ' <span class="age-csv-selection-wrap" hidden>'
        + '<a href="#" class="age-csv-selection" download="vekove-slozeni-vyber.csv">'
        + "Stáhnout CSV zvoleného výběru</a></span></p>"
        + '<details class="age-all-values"><summary>Všechny dostupné věkové skupiny '
        "a scénáře (přesné hodnoty bez JavaScriptu)</summary>"
        + all_table
        + "</details>"
        + explanation
        + '<aside class="caveat" role="note"><p><strong>Důležité omezení</strong> '
        "Věkové skupiny popisují podmíněný budoucí počet obyvatel podle věku; "
        "nejde o předpověď ani o podmíněnou pravděpodobnost. Školní věk 6–14 let "
        "označuje obyvatele podle věku, nikoli skutečný počet žáků nebo školních míst, "
        "a věková struktura sama nevyjadřuje skutečnou poptávku po službách. "
        "Pokud vyberete překrývající se skupiny (například 0–14 a 5–9), zobrazí se "
        "odděleně s upozorněním a jejich hodnoty se nikdy nesčítají do celku. "
        "Hodnoty za efektivním horizontem nejsou součástí publikace.</p></aside>"
    )
    heading = html.escape(SECTION_TITLE)
    return (
        f'<section class="finding age-composition" id="{SECTION_ANCHOR}">'
        f"<h2>{heading}</h2>{body}</section>"
    )


def build_age_overview_card(context, index_slug="index"):
    """Return compact overview card with a direct link to the new section."""
    presentation = age_composition_data(context)
    if presentation.get("status") != "available":
        return ""
    years = presentation.get("years") or []
    if len(years) < 2:
        return ""
    scenario = presentation.get("reference_scenario") or DEFAULT_SCENARIO
    start_year, end_year = years[0], years[-1]
    total_start = _value_at(presentation, "total", scenario, start_year)
    total_end = _value_at(presentation, "total", scenario, end_year)
    senior_start = _value_at(presentation, "age_65_plus", scenario, start_year)
    senior_end = _value_at(presentation, "age_65_plus", scenario, end_year)
    oldest_end = _value_at(presentation, "age_85_plus", scenario, end_year)
    if total_start is None or total_end is None:
        return ""
    scenario_text = scenario_label_cs(scenario)
    # Link overview values to the same validated findings on the index page.
    overview_groups = ["total"]
    if senior_start is not None and senior_end is not None:
        overview_groups.append("age_65_plus")
    oldest_start = _value_at(presentation, "age_85_plus", scenario, start_year)
    if oldest_start is not None and oldest_end is not None:
        overview_groups.append("age_85_plus")
    for group_id in overview_groups:
        for year in (start_year, end_year):
            finding = _finding_for(context, group_id, scenario, year)
            value = _value_at(presentation, group_id, scenario, year)
            if finding is not None and value is not None:
                context.add_claim(
                    index_slug,
                    "Věkové složení",
                    f"{CATALOG_BY_ID[group_id]['label']} podle scénáře {scenario_text} ({year})",
                    kind="finding_value",
                    evidence_ids=[finding.get("id")],
                    value=float(value),
                    unit="osob",
                    status=finding.get("consumption_status")
                    or finding.get("status")
                    or "conditional_scenario",
                    source_reference=finding.get("source_reference")
                    or (
                        "upstream:demography:projection_groups.csv:"
                        f"scenario={scenario}:year={year}:age_group={group_id}"
                    ),
                )
    sentence = (
        f"Podle referenčního scénáře „{scenario_text}“ se celkový počet obyvatel "
        f"mění z {_format(total_start, 0)} ({start_year}) na {_format(total_end, 0)} "
        f"({end_year})."
    )
    if senior_start is not None and senior_end is not None:
        direction = "roste" if senior_end > senior_start else "klesá"
        sentence += (
            f" Skupina 65+ {direction} z {_format(senior_start, 0)} na "
            f"{_format(senior_end, 0)}."
        )
    if oldest_end is not None and oldest_start is not None:
        direction = "roste" if oldest_end > oldest_start else "klesá"
        sentence += (
            f" Nejstarší skupina 85+ {direction} z {_format(oldest_start, 0)} na "
            f"{_format(oldest_end, 0)}."
        )
    return (
        '<article class="overview-card age-overview-card">'
        '<h3><a href="obyvatelstvo.html#vekove-slozeni">Věkové složení</a></h3>'
        f"<p>{html.escape(sentence)}</p>"
        '<p><a href="obyvatelstvo.html#vekove-slozeni">'
        "Jak se může změnit věkové složení obyvatel?</a></p>"
        "</article>"
    )
