"""The services page of a composed website."""

# ruff: noqa: E501

from __future__ import annotations

import html
import re

from municipal_framework import (
    chart_components,
    publication_release,
    services_publication,
)
from municipal_framework.age_composition_publication import (
    _finding_for as _age_finding_for,
)
from municipal_framework.age_composition_publication import (
    _value_at as _age_value_at,
)
from municipal_framework.age_composition_publication import (
    age_composition_data,
)
from municipal_framework.cz.demography_labels import SCENARIOS_CS
from municipal_framework.publication_common import (
    DOMAIN_PAGES,
    MAP_PAGE,
    PublicationContext,
    _caveat_box,
    _exact_values,
    _method_note,
    _scope_box,
    _section,
    _unavailable_note,
    _year_from_value,
    cz_number_or_dash,
    services_publication_data,
    table_html,
)
from municipal_framework.publication_render import cz_number

# ---------------------------------------------------------------------- services (#47)

SERVICES_SOURCE_LABELS = {
    "school": "Rejstřík škol a školských zařízení (MŠMT)",
    "health": "Národní registr poskytovatelů zdravotních služeb (ÚZIS ČR)",
    "address": "adresní místa RÚIAN (ČÚZK)",
}
SERVICES_COUNT_NOUNS = {
    "kindergarten": ("místo mateřské školy", "místa mateřských škol", "míst mateřských škol"),
    "basic_school": ("místo základní školy", "místa základních škol", "míst základních škol"),
    "gp_adult": (
        "ordinaci praktického lékaře pro dospělé",
        "ordinace praktických lékařů pro dospělé",
        "ordinací praktických lékařů pro dospělé",
    ),
    "gp_child": (
        "ordinaci praktického lékaře pro děti",
        "ordinace praktických lékařů pro děti",
        "ordinací praktických lékařů pro děti",
    ),
    "dentist": ("zubní ordinaci", "zubní ordinace", "zubních ordinací"),
    "gynaecology": ("gynekologickou ordinaci", "gynekologické ordinace", "gynekologických ordinací"),
    "pharmacy": ("lékárnu", "lékárny", "lékáren"),
}
SERVICES_CHILD_GROUPS = {
    "kindergarten": ("preschool_3_5", "dětí ve věku 3–5 let"),
    "basic_school": ("school_6_14", "dětí ve věku 6–14 let"),
}


def _km_cs(metres):
    if metres is None:
        return "—"
    return cz_number(metres / 1000, 1) + "\u00a0km"


def _services_claim(context, slug, section, label, cell, unit):
    if cell["value"] is None or not cell["ids"]:
        return
    aggregate = len(cell["ids"]) > 1
    context.add_claim(
        slug, section, label, evidence_ids=cell["ids"], value=cell["value"], unit=unit,
        status=cell["status"], kind="services_aggregate" if aggregate else "finding_value",
        numeric_check=not aggregate,
    )


def _services_dates_text(dates):
    bits = []
    if dates.get("school"):
        bits.append("rejstřík škol " + publication_release.cz_date(dates["school"]))
    if dates.get("health"):
        health = dates["health"]
        if len(health) == 7:
            year, month = health.split("-")
            health = f"{int(month)}/{year}"
        else:
            health = publication_release.cz_date(health)
        bits.append("registr zdravotních služeb " + health)
    if dates.get("address"):
        bits.append("adresní místa " + publication_release.cz_date(dates["address"]))
    return "; ".join(bits)


def _services_children_context(context, slug, section, data):
    """School capacity next to scenario children counts: context, never unmet need."""
    presentation = age_composition_data(context)
    years = presentation.get("years") or []
    if presentation.get("status") != "available" or not years:
        return ""
    scenario = presentation.get("reference_scenario")
    first_year = years[0]
    horizon = _year_from_value(context.effective_horizon) or years[-1]
    last_year = horizon if horizon in years else years[-1]
    rows = []
    for key, (group_id, noun) in SERVICES_CHILD_GROUPS.items():
        total = data["capacity_totals"].get(key) or {}
        if total.get("value") is None:
            continue
        values = []
        for year in (first_year, last_year):
            value = _age_value_at(presentation, group_id, scenario, year)
            finding = _age_finding_for(context, group_id, scenario, year)
            if value is None or finding is None:
                values.append(None)
                continue
            values.append(value)
            context.add_claim(
                slug, section, f"{noun} v roce {year} (scénář {SCENARIOS_CS.get(scenario, scenario)})",
                evidence_ids=[finding["id"]], value=value, unit="osob",
                status=finding.get("consumption_status"), kind="finding_value",
                numeric_check=False,
            )
        if all(value is None for value in values):
            continue
        label = dict((k, full) for k, _c, full, _f in services_publication.SERVICE_TYPES)[key]
        rows.append(
            [
                label[0].upper() + label[1:],
                cz_number(total["value"], 0),
                cz_number_or_dash(values[0]),
                cz_number_or_dash(values[1]),
            ]
        )
    if not rows:
        return ""
    scenario_label = SCENARIOS_CS.get(scenario, scenario)
    table = table_html(
        f"Kapacita škol v obci a děti v obci na konci roku (scénář „{scenario_label}“)",
        [
            ("Druh školy", "text"),
            ("Kapacita", "num"),
            (f"Děti {first_year}", "num"),
            (f"Děti {last_year}", "num"),
        ],
        rows,
    )
    return (
        "<h3>Kapacita škol a počet dětí</h3>"
        + table
        + _method_note(
            "Kapacita je nejvyšší povolený počet dětí nebo žáků zapsaný v rejstříku škol, "
            "ne počet volných míst. Děti ve věku 3–5 a 6–14 let jsou obyvatelé obce na konci "
            f"roku {first_year} a {last_year} podle demografického scénáře "
            f"„{html.escape(scenario_label)}“; jde o podmíněný výhled, ne o předpověď. "
            "Školy navštěvují i děti z okolních obcí a ne "
            "všechny děti z obce chodí do školy v obci, takže rozdíl mezi čísly neukazuje "
            "nedostatek ani přebytek míst."
        )
    )


def build_services_page(context: PublicationContext):
    slug, title = DOMAIN_PAGES["services"]
    data = services_publication_data(context)
    body = [f"<h1>{html.escape(title)}</h1>", _scope_box(context, "services")]
    if data.get("status") != "available":
        body.append(
            _unavailable_note(
                "Ověřená data o školách, lékařích a lékárnách nejsou v této edici k dispozici."
            )
        )
        return {"slug": slug, "title": title, "body": "".join(body), "summary": title}
    section = "Školy, ordinace a lékárny podle částí obce"
    types = services_publication.SERVICE_TYPES
    full = {key: label for key, _column, label, _family in types}
    parts = data["parts"]
    municipality = data["municipality"]
    content = []
    # Intro sentence from verified counts.
    counted = [
        (key, municipality[key]["value"]) for key, *_rest in types
        if municipality[key]["value"] is not None
    ]
    count_bits = []
    for key, value in counted:
        _services_claim(context, slug, section, f"Obec – {full[key]} (registrovaná místa)", municipality[key], "míst")
        one, few, many = SERVICES_COUNT_NOUNS[key]
        noun = one if value == 1 else few if 2 <= value <= 4 else many
        count_bits.append(f"{cz_number(value, 0)}&nbsp;{noun}")
    intro = "<p>Úřední registry evidují v obci "
    intro += (", ".join(count_bits[:-1]) + " a " + count_bits[-1]) if len(count_bits) > 1 else "".join(count_bits)
    intro += ". "
    chart_key = services_publication.CHART_SERVICE
    farthest = max(
        (unit for unit in parts if unit["distances"][chart_key]["value"] is not None),
        key=lambda unit: unit["distances"][chart_key]["value"],
        default=None,
    )
    if farthest is not None:
        intro += (
            f"Nejdál k praktickému lékaři pro dospělé to má část <strong>"
            f"{html.escape(farthest['name'])}</strong>: "
            f"{_km_cs(farthest['distances'][chart_key]['value'])} vzdušnou čarou. "
        )
    intro += "Vzdálenost je vzdušná čára od středu zástavby části obce, ne délka cesty.</p>"
    content.append(intro)
    if data.get("counts_lower_bound"):
        content.append(
            '<p class="note">Některé záznamy registrů, které uvádějí tuto obec, nešlo umístit '
            "podle kódu adresy. Počty míst jsou proto nejméně uvedené hodnoty, skutečný počet "
            "může být vyšší.</p>"
        )
    # Chart: distance to the nearest general practitioner for adults.
    charted = sorted(
        (unit for unit in parts if unit["distances"][chart_key]["value"] is not None),
        key=lambda unit: -unit["distances"][chart_key]["value"],
    )
    if charted:
        content.append(
            chart_components.amount_chart(
                "Vzdálenost k nejbližšímu praktickému lékaři pro dospělé "
                "(km vzdušnou čarou od středu zástavby části obce)",
                [
                    (
                        unit["name"],
                        unit["distances"][chart_key]["value"],
                        _km_cs(unit["distances"][chart_key]["value"]),
                        "nejbližší je mimo obec"
                        if unit["outside"][chart_key]
                        else "nejbližší je v obci",
                        "main",
                    )
                    for unit in charted
                ],
            )
        )
    # Distance table: parts x service types.
    columns = [("Část obce", "text")] + [(column, "num") for _key, column, _f, _fam in types]
    rows = []
    any_outside = False
    for unit in parts:
        row = [unit["name"]]
        for key, *_rest in types:
            cell = unit["distances"][key]
            text = _km_cs(cell["value"]).replace("\u00a0km", "")
            if cell["value"] is not None and unit["outside"][key]:
                text += "*"
                any_outside = True
            row.append(text)
            _services_claim(context, slug, section, f"{unit['name']} – vzdálenost: {full[key]}", cell, "m")
        rows.append(row)
    content.append("<h3>Vzdálenost k nejbližší službě podle částí obce</h3>")
    content.append(
        table_html(
            "Km vzdušnou čarou od středu zástavby části obce k nejbližšímu registrovanému místu"
            + ("; * nejbližší místo je mimo obec" if any_outside else ""),
            columns,
            rows,
        )
    )
    content.append(
        _method_note(
            "Nejbližší místo se hledá ve všech obcích, ne jen v této, protože lidé "
            "běžně jezdí i do sousední obce. Střed zástavby je průměr poloh obytných budov "
            "vážený počtem registrovaných bytů; počet obyvatel na adresu veřejně dostupný není."
        )
    )
    # Count table, collapsed. Observed zeros stay zero.
    count_rows = []
    for unit in parts + [{"name": "Obec celkem", "counts": municipality}]:
        row = [unit["name"]]
        for key, *_rest in types:
            cell = unit["counts"][key]
            row.append(cz_number_or_dash(cell["value"]))
            if unit is not None and unit.get("code"):
                _services_claim(context, slug, section, f"{unit['name']} – {full[key]} (registrovaná místa)", cell, "míst")
        count_rows.append(row)
    content.append(
        _exact_values(
            table_html("Registrovaná místa poskytování nebo výuky podle částí obce", columns, count_rows),
            "Zobrazit počet registrovaných míst podle částí obce",
        )
    )
    # School capacity.
    facilities = data["facilities"]
    if facilities:
        cap_rows = []
        for item in facilities:
            cell = item["capacity"]
            unit_label = {"dítě": "dětí", "žák": "žáků"}.get(item["unit"], item["unit"])
            short_name = re.sub(r",\s*okres\s+[^,]+$", "", item["name"])
            short_name = re.sub(r",\s*příspěvková organizace$", "", short_name)
            cap_rows.append(
                [
                    short_name,
                    (cz_number(cell["value"], 0) + f"\u00a0{unit_label}") if cell["value"] is not None else "—",
                    ", ".join(item["part_names"]) or "—",
                ]
            )
            _services_claim(context, slug, section, f"{item['name']} – kapacita ({full[item['service_type']]})", cell, unit_label)
        for key, total in data["capacity_totals"].items():
            if total["value"] is not None:
                _services_claim(context, slug, section, f"Obec – kapacita: {full[key]}", total, "míst")
        content.append("<h3>Registrovaná kapacita škol</h3>")
        content.append(
            table_html(
                "Nejvyšší povolený počet podle rejstříku škol: děti u mateřských škol, žáci u základních",
                [("Škola", "text"), ("Kapacita", "num"), ("Části obce", "text")],
                cap_rows,
            )
        )
        shared = [item["name"] for item in facilities if len(item["part_names"]) > 1]
        if shared:
            content.append(
                _method_note(
                    "Kapacita patří celé škole. U škol s místy výuky ve více částech obce ("
                    + ", ".join(
                        html.escape(re.sub(r",\s*příspěvková organizace$", "", name))
                        for name in shared
                    )
                    + ") ji mezi části nerozdělujeme."
                )
            )
        beyond = [item["name"] for item in facilities if item["places_outside"] != 0]
        if beyond:
            content.append(
                _method_note(
                    "Tyto školy mají místa výuky i mimo obec nebo místo, které nešlo umístit: "
                    + ", ".join(
                        html.escape(re.sub(r",\s*příspěvková organizace$", "", name))
                        for name in beyond
                    )
                    + ". Jejich kapacita patří celé škole, proto ji nesčítáme do kapacity obce."
                )
            )
        content.append(_services_children_context(context, slug, section, data))
    content.append(
        _caveat_box(
            "Registrované místo neznamená, že služba skutečně funguje, kolik má lékař "
            "pacientů ani jaké má ordinační hodiny. Kapacita školy není počet volných míst. "
            "Vzdálenost vzdušnou čarou není délka ani doba cesty a nezohledňuje spádovost."
        )
    )
    dates_text = _services_dates_text(data["reference_dates"])
    content.append(
        _method_note(
            "Zdroje: " + "; ".join(SERVICES_SOURCE_LABELS.values())
            + (f". Stav dat: {html.escape(dates_text)}." if dates_text else ".")
            + " Jména poskytovatelů zdravotních služeb nezveřejňujeme, protože mohou "
            "identifikovat konkrétní lékaře."
        )
    )
    if data["unavailable_sources"]:
        content.append(
            _unavailable_note(
                "Některý registr nebyl v ověřeném běhu dostupný; odpovídající služby se "
                "nezobrazují a nejsou nahrazeny nulou."
            )
        )
    if context.map_data.get("available") and any(
        layer.get("domain") == "services" for layer in context.map_data.get("layers") or []
    ):
        content.append(f'<p><a href="{MAP_PAGE}.html">Zobrazit školy, ordinace a lékárny na mapě</a></p>')
    body.append(_section(section, "".join(content), services_publication.SECTION_ANCHOR))
    return {
        "slug": slug,
        "title": title,
        "body": "".join(body),
        "summary": "Registrované školy, ordinace a lékárny a vzdálenost k nim z částí obce.",
    }
