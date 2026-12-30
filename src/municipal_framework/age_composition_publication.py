"""Presentation of validated conditional age composition on Czech pages.

All numbers come from gated composition findings prepared by
:mod:`municipal_framework.age_composition`.  The page has a static, readable default
chart/table and an optional progressive enhancement for choosing other available age
groups, scenarios and years.  Overlapping groups are shown as separate series and are
never summed into an additive total.
"""

from __future__ import annotations

from markupsafe import Markup

from municipal_framework.age_composition import (
    CATALOG_BY_ID,
    MAIN_GROUPS,
    age_finding_id,
    csv_rows_for_presentation,
    presentation_from_findings,
    scenario_label_cs,
)
from municipal_framework.chart_components import line_chart
from municipal_framework.page_templates import part
from municipal_framework.publication_edition import table_html
from municipal_framework.publication_parts import render_body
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


def _group_option(group, default_groups):
    return {
        "id": group["id"],
        "label": group["label"],
        "age_range": group["age_range"],
        "checked": group["id"] in default_groups,
        "available": bool(group.get("available_with_values") or group.get("values")),
        "derived": bool(group.get("derived")),
        "women_only": group.get("sex") == "female",
    }


def _control_options(presentation):
    """Choices offered by the interactive controls and their default state."""
    groups = presentation.get("groups") or []
    default_groups = presentation.get("default_groups") or []
    sections = [
        (
            legend,
            [
                _group_option(group, default_groups)
                for group in groups
                if group.get("section") == section_id
            ],
        )
        for section_id, legend in (
            ("main", "Hlavní přehled"),
            ("policy", "Věkové skupiny podle věkové politiky"),
            ("five_year", "Pětiletá věková pásma"),
        )
    ]
    return {
        "scenarios": presentation.get("scenarios") or [],
        "reference": presentation.get("reference_scenario") or DEFAULT_SCENARIO,
        "years": presentation.get("years") or [],
        "sections": [section for section in sections if section[1]],
        "group_count": len(groups),
        "selected_count": len(default_groups),
        "selected_labels": [
            group["label"] for group in groups if group["id"] in default_groups
        ],
    }


def _explanation(context, slug, presentation):
    """Return the evidence-linked sentences that explain the reference scenario."""
    years = presentation.get("years") or []
    scenario = presentation.get("reference_scenario") or DEFAULT_SCENARIO
    scenario_ids = [item["id"] for item in presentation.get("scenarios") or []]
    if len(years) < 2 or scenario not in scenario_ids:
        return []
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
    return sentences


def build_age_composition_section(context, slug="obyvatelstvo"):
    """Return HTML for the age composition section (or an unavailable explanation)."""
    presentation = age_composition_data(context)
    if presentation.get("status") != "available":
        return render_body(
            "age_composition.html", available=False, anchor=SECTION_ANCHOR, title=SECTION_TITLE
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
    lines = []
    for group_id in default_groups:
        values = {year: _value_at(presentation, group_id, reference, year) for year in years}
        values = {year: float(value) for year, value in values.items() if value is not None}
        if values:
            lines.append((CATALOG_BY_ID[group_id]["label"], values))
    static_chart = line_chart(chart_title, lines, zero=True) if lines else ""
    # Default summary values (readable before any JavaScript interaction).
    summary_parts = []
    for group_id in default_groups:
        value = _value_at(presentation, group_id, reference, years[-1])
        if value is not None:
            summary_parts.append(
                f"{CATALOG_BY_ID[group_id]['label']}: {_format(value, 0)}"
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
    return render_body(
        "age_composition.html",
        available=True,
        anchor=SECTION_ANCHOR,
        title=SECTION_TITLE,
        units=units,
        first_year=years[0],
        last_year=years[-1],
        horizon=presentation.get("effective_horizon") or years[-1],
        scenario=scenario_label_cs(reference),
        options=_control_options(presentation),
        summary=summary_parts,
        chart=Markup(static_chart),
        default_table=Markup(default_table),
        all_table=Markup(all_table),
        csv_path=CSV_PATH,
        sentences=_explanation(context, slug, presentation),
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
    return part("age_composition", sentence, source="overview_cards.html")
