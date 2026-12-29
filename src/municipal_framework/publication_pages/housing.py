"""The housing page of a composed website."""

# ruff: noqa: E501

from __future__ import annotations

import html
from collections import defaultdict

from municipal_framework import (
    chart_components,
)
from municipal_framework.census_composition_publication import (
    CSV_PATH as CENSUS_COMPOSITION_EXPORT,
)
from municipal_framework.census_composition_publication import (
    SECTION_ANCHOR as CENSUS_COMPOSITION_ANCHOR,
)
from municipal_framework.publication_common import (
    DOMAIN_PAGES,
    PublicationContext,
    _caveat_box,
    _dataset_exact_tables,
    _evidence_note,
    _exact_values,
    _explorer_block,
    _kpis,
    _method_note,
    _number,
    _peer_claim,
    _peer_list_details,
    _scope_box,
    _section,
    _unavailable_note,
    _unique_peer_names,
    _value_bars,
    census_household_dwelling_data,
    peer_band_rule_text,
    status_cs,
    table_html,
    unit_cs,
)
from municipal_framework.publication_edition_interactive import _variant
from municipal_framework.publication_render import cz_number


def _domain_evidence_series(context, domain, fields, *, kind=None):
    """Build year -> field -> usable finding map from composition evidence only."""
    series = defaultdict(dict)
    years = set()
    evidence = []
    for field in fields:
        for finding in context.findings_for(domain, field=field, kind=kind, usable=True):
            year = _number(finding.get("year"))
            if year is None:
                continue
            y = int(year)
            years.add(y)
            series[field][y] = finding
            evidence.append(finding.get("id"))
    return sorted(years), series, sorted({item for item in evidence if item})


HOUSING_METRIC_LABELS_CS = {
    "completed_dwellings": "Dokončené byty",
    "dwellings_per_1000": "Dokončené byty na 1 000 obyvatel",
    "dwellings_per_1000_census": "Byty na 1 000 obyvatel (Census 2021)",
    "migration_per_1000": "Migrační saldo na 1 000 obyvatel",
    "population_change": "Změna počtu obyvatel",
    "population_growth_pct": "Růst počtu obyvatel (%)",
    "dwellings_total": "Byty celkem (Census 2021)",
    "dwellings_occupied": "Obydlené byty (Census 2021)",
    "dwellings_unoccupied": "Neobydlené byty (Census 2021)",
    "households_total": "Domácnosti celkem (Census 2021)",
    "mean_household_size": "Průměrná velikost domácnosti",
    "mean_house_age_years": "Průměrné stáří domu (roky)",
    "households_per_occupied_dwelling": "Domácnosti na obydlený byt",
    "dwelling_central_heating_share_pct": "Podíl bytů s ústředním vytápěním",
    "dwelling_natural_gas_energy_share_pct": "Podíl bytů vytápěných zemním plynem",
    "dwelling_public_gas_share_pct": "Podíl bytů napojených na veřejný plyn",
    "dwelling_public_water_share_pct": "Podíl bytů napojených na veřejný vodovod",
    "dwelling_owner_house_share_pct": "Podíl bytů ve vlastním domě",
    "dwelling_personal_ownership_share_pct": "Podíl bytů v osobním vlastnictví",
    "dwelling_rental_share_pct": "Podíl nájemních bytů",
    "household_one_complete_family_no_dependent_children_share_pct": "Podíl domácností tvořených jednou úplnou rodinou bez závislých dětí",
    "age_pre_1919_share_pct": "Podíl obydlených domů postavených do roku 1919",
    "age_1920_1945_share_pct": "Podíl obydlených domů z let 1920–1945",
    "age_1946_1970_share_pct": "Podíl obydlených domů z let 1946–1970",
    "age_1971_1980_share_pct": "Podíl obydlených domů z let 1971–1980",
    "age_1981_1990_share_pct": "Podíl obydlených domů z let 1981–1990",
    "age_1991_2000_share_pct": "Podíl obydlených domů z let 1991–2000",
    "age_2001_2010_share_pct": "Podíl obydlených domů z let 2001–2010",
    "age_2011_2015_share_pct": "Podíl obydlených domů z let 2011–2015",
    "age_2016_plus_share_pct": "Podíl obydlených domů z let 2016 a později",
}


def _housing_annual_tables(context, slug, dataset, series, fields):
    """Complete exact table of the housing explorer plus a claim for every value."""
    for field in dataset["indicators"]:
        label, unit, _digits = fields[field]
        for year in dataset["years"]:
            finding = series.get(field, {}).get(year) or {}
            value = _number(finding.get("value"))
            if value is None:
                continue
            context.defer_claim(
                slug,
                "Roční dokončené byty",
                f"{label} ({year})",
                evidence_ids=[finding.get("id")] if finding.get("id") else [],
                value=value,
                unit=unit,
                status=finding.get("consumption_status") or finding.get("status") or "observed",
                kind="finding_value" if finding.get("id") else "derived_scenario_linkage",
                source_reference=("" if finding.get("id") else f"upstream:housing:{field}:{year}"),
            )
    return _dataset_exact_tables(
        dataset,
        [("Roční dokončené byty a vybrané ukazatele", list(fields))],
        "Zobrazit přesné hodnoty",
    )


def build_housing_page(context: PublicationContext):
    slug, title = DOMAIN_PAGES["housing"]
    h = context.highlights.get("housing") or {}
    body = [
        f"<h1>{html.escape(title)}</h1>",
        '<p class="lead">Historická bytová výstavba, sčítání 2021, stáří domovního fondu '
        "a popisné srovnání s podobně velkými obcemi.</p>",
        _scope_box(context, "housing"),
    ]
    body.append(
        _kpis(
            context,
            slug,
            "housing",
            [
                ("census_2021_dwellings_total", "Byty celkem (Census 2021)", "bytů", 0),
                ("census_2021_dwellings_occupied", "Obydlené byty (Census 2021)", "bytů", 0),
                ("census_2021_dwellings_unoccupied", "Neobydlené byty (Census 2021)", "bytů", 0),
                (
                    "latest_annual_completed_dwellings",
                    f"Dokončené byty ({h.get('latest_annual_construction_year')})",
                    "bytů",
                    0,
                ),
            ],
        )
    )
    body.append(
        _caveat_box(
            "Census 2021 (26. 3. 2021) zachycuje stavy bytů a domů k datu sčítání; roční "
            "dokončené byty jsou toky podle metodiky MOS/BVZ. Statisticky neobydlené byty "
            "nejsou automaticky volné ani dostupné. Rok 2025 nese metodický zlom a není "
            "slučován do srovnatelného období."
        )
    )
    if "housing-demand" in context.domains:
        hd = context.highlights.get("housing-demand") or {}
        observed = hd.get("baseline_observed") or {}
        observed_status = hd.get("baseline_observed_status") or {}
        household_rows = []
        household_ids = []
        for key, label, unit, digits in (
            ("households_total", "Domácnosti celkem (Census 2021)", "domácností", 0),
            ("households_single_person", "Jednočlenné domácnosti", "domácností", 0),
            ("mean_household_size", "Průměrná velikost domácnosti", "členů/domácnost", 2),
            ("residents_in_dwellings", "Osoby žijící v bytech", "osob", 0),
        ):
            entry = observed_status.get(key) or {}
            value = _number(observed.get(key))
            if entry.get("usable") is False or value is None:
                continue
            household_rows.append(
                [
                    label,
                    cz_number(value, digits),
                    unit,
                    status_cs(entry.get("status") or "observed"),
                ]
            )
            if entry.get("evidence_id"):
                household_ids.append(entry["evidence_id"])
                context.add_claim(
                    slug,
                    "Domácnosti a bydlení (Census 2021)",
                    label,
                    evidence_ids=[entry["evidence_id"]],
                    value=value,
                    unit=unit,
                    status=entry.get("consumption_status") or "observed",
                )
        if household_rows:
            body.append(
                _section(
                    "Domácnosti a obydlené byty (Census 2021)",
                    table_html(
                        "Domácnosti, byty a osoby při sčítání 2021",
                        [
                            ("Ukazatel", "text"),
                            ("Hodnota", "num"),
                            ("Jednotka", "text"),
                            ("Stav", "text"),
                        ],
                        household_rows,
                    )
                    + _evidence_note(household_ids)
                    + _caveat_box(
                        "Domácnosti nejsou byty a osoby nejsou domácnosti; údaje jsou "
                        "z Census 2021 k 26. 3. 2021, nikoli roční stav k 31. 12."
                    ),
                )
            )
    census_section = build_census_composition_section(context, slug)
    if census_section:
        body.append(census_section)
    # Construction time series from composition evidence
    fields = {
        "completed_dwellings": ("Dokončené byty", "bytů", 0),
        "dwellings_per_1000": ("Dokončené byty na 1 000 obyvatel", "bytů/1 000", 2),
        "population": ("Počet obyvatel k 31. 12.", "osob", 0),
        "population_change": ("Změna počtu obyvatel", "osob", 0),
        "migration_per_1000": ("Migrační saldo na 1 000 obyvatel", "osob/1 000", 2),
    }
    years, series, evidence = _domain_evidence_series(
        context, "housing", list(fields), kind="observed_annual"
    )
    # some derived annual fields have kind derived_indicator; merge them
    for field in ("dwellings_per_1000", "population_change", "migration_per_1000"):
        if not series.get(field):
            for finding in context.findings_for(
                "housing", field=field, kind="derived_indicator", usable=True
            ):
                year = _number(finding.get("year"))
                if year is None:
                    continue
                y = int(year)
                # prefer municipal annual series by ID prefix
                if "HOUSING-ANNUAL-" in str(finding.get("id")):
                    series[field][y] = finding
                    evidence.append(finding.get("id"))
                    if y not in years:
                        years.append(y)
    years = sorted(set(years))
    if years:
        indicators = {}
        for field, (label, unit, digits) in fields.items():
            vals = [_number(series.get(field, {}).get(year, {}).get("value")) for year in years]
            if any(v is not None for v in vals):
                indicators[field] = {
                    "label": label,
                    "zero": field == "population_change" or field == "migration_per_1000",
                    "variants": {
                        "abs": _variant({context.code: vals}, {}, years, unit, digits, groups=False)
                    },
                }
        if indicators:
            dataset = {
                "years": years,
                "entities": {context.code: context.town},
                "featured": [context.code],
                "highlight": context.code,
                "dims": [{"id": "unit", "label": "Jednotka", "options": [["abs", "Hodnota"]]}],
                "groups": {},
                "source": "Ověřené roční bytové a demografické výstupy",
                "indicators": indicators,
            }
            context.page_datasets.setdefault(slug, {})["bydleni"] = dataset
            body.append(
                _section(
                    "Bytová výstavba v čase",
                    _explorer_block(
                        context,
                        slug,
                        "bydleni",
                        dataset,
                        "Dokončené byty a doprovodné ukazatele",
                        "Obec",
                        evidence_ids=evidence,
                        source_reference="composition:housing observed annual findings",
                    )
                    + _housing_annual_tables(context, slug, dataset, series, fields)
                    + _evidence_note(evidence),
                )
            )
    else:
        body.append(
            _unavailable_note(
                "Roční bytová řada není v ověřeném běhu k dispozici; "
                "zobrazujeme dostupné souhrnné údaje."
            )
        )
    # Building age distribution from composition evidence
    age_fields = {
        "age_pre_1919_share_pct": "1919 a dříve",
        "age_1920_1945_share_pct": "1920–1945",
        "age_1946_1970_share_pct": "1946–1970",
        "age_1971_1980_share_pct": "1971–1980",
        "age_1981_1990_share_pct": "1981–1990",
        "age_1991_2000_share_pct": "1991–2000",
        "age_2001_2010_share_pct": "2001–2010",
        "age_2011_2015_share_pct": "2011–2015",
        "age_2016_plus_share_pct": "2016 a později",
    }
    age_rows = []
    age_evidence = []
    for field, label in age_fields.items():
        finding = context.first_finding("housing", field=field, kind="derived_indicator")
        if not finding:
            continue
        value = _number(finding.get("value"))
        if value is None:
            continue
        age_rows.append((label, value, None, None, finding.get("status"), ""))
        age_evidence.append(finding.get("id"))
        context.add_claim(
            slug,
            "Stáří domovního fondu",
            f"Podíl obydlených domů – období výstavby nebo rekonstrukce {label}",
            evidence_ids=[finding.get("id")],
            value=value,
            unit="%",
            status=finding.get("consumption_status"),
        )
    if age_rows:
        body.append(
            _section(
                "Stáří domovního fondu (Census 2021)",
                _value_bars(
                "Podíl obydlených domů podle období "
                "výstavby nebo rekonstrukce (%), Census 2021.",
                    "%",
                    age_rows,
                )
                + table_html(
                    "Podíl obydlených domů podle období výstavby nebo rekonstrukce (Census 2021, %)",
                    [("Období", "text"), ("Podíl (%)", "num"), ("Stav", "text")],
                    [
                        [label, cz_number(value, 1), status_cs(status or "derived")]
                        for label, value, _, _, status, _ in age_rows
                    ],
                )
                + _evidence_note(age_evidence)
                + _caveat_box(
                    "Stáří domu je kontextový údaj ze sčítání; technický stav ani životnost "
                    "z něj nelze odvozovat."
                ),
            )
        )
    # peer comparison evidence
    peer = [
        finding
        for finding in context.findings_for("housing", kind="peer_comparison", usable=True)
        if finding.get("value") is not None
    ]
    if peer:
        # Use the fixed cohort at the latest year, one row per metric (no duplicate cohorts).
        latest_peer_year = max((str(item.get("year")) for item in peer), default="")
        latest_items = [
            item for item in peer
            if str(item.get("year")) == latest_peer_year
            and "-fixed-" in str(item.get("id") or "")
        ]
        if not latest_items:
            latest_items = [item for item in peer if str(item.get("year")) == latest_peer_year]
        by_field = {}
        for item in latest_items:
            field = str(item.get("field") or item.get("metric") or item.get("id"))
            by_field.setdefault(field, item)
        selected_peer = list(by_field.values())
        peer_rows = []
        peer_ids = []
        for item in selected_peer:
            value = _number(item.get("value"))
            median = _number(item.get("peer_median"))
            p25 = _number(item.get("peer_p25"))
            p75 = _number(item.get("peer_p75"))
            if value is None and median is None:
                continue
            raw_label = item.get("metric") or item.get("field") or item.get("id")
            label = HOUSING_METRIC_LABELS_CS.get(str(raw_label), "ukazatel bydlení podle evidence")
            unit_label = unit_cs(item.get("unit"))
            eligible = item.get("peer_count_observed")
            total = item.get("peer_count_eligible")
            peer_rows.append(
                [
                    str(label),
                    cz_number(value, 2) if value is not None else "—",
                    cz_number(median, 2) if median is not None else "—",
                    (
                        f"{cz_number(p25, 2)}–{cz_number(p75, 2)}"
                        if p25 is not None and p75 is not None
                        else "—"
                    ),
                    f"{eligible if eligible is not None else '—'}/{total if total is not None else '—'}",
                    str(item.get("year") or "—"),
                ]
            )
            peer_ids.append(item.get("id"))
            if value is not None:
                context.add_claim(
                    slug,
                    "Srovnání s podobně velkými obcemi",
                    f"Ukazatel bydlení: {label}",
                    evidence_ids=[item.get("id")],
                    value=value,
                    unit=unit_label,
                    status=item.get("consumption_status"),
                )
            for field_key, field_label, number in (
                ("peer_median", "Medián podobně velkých obcí", median),
                ("peer_p25", "Dolní kvartil podobně velkých obcí", p25),
                ("peer_p75", "Horní kvartil podobně velkých obcí", p75),
            ):
                if number is None:
                    continue
                context.defer_claim(
                    slug,
                    "Srovnání s podobně velkými obcemi",
                    f"{field_label}: {label} ({item.get('year') or '—'})",
                    evidence_ids=[item.get("id")] if item.get("id") else [],
                    value=number,
                    unit=unit_label,
                    status="validated",
                    kind="derived_scenario_linkage",
                    source_reference=f"housing:peer_comparison:{item.get('id')}:{field_key}",
                    numeric_check=False,
                )
        housing_params = context.upstream_object("housing", "parameters.json") or {}
        housing_validation = context.upstream_object("housing", "validation.json") or {}
        annual_peer_selection = housing_validation.get("peer_selection") or {}
        census_peer_selection = (
            housing_validation.get("census_peer_selection")
            or housing_params.get("census_peer_selection")
            or {}
        )
        annual_band = annual_peer_selection.get("population_band") or []
        annual_focus = _number(annual_peer_selection.get("focus_population"))
        census_band = census_peer_selection.get("band") or []
        census_date = str(census_peer_selection.get("population_reference_date") or "").strip()
        annual_names = _unique_peer_names(
            context.upstream_rows("housing", "peer_membership.csv"),
            cohort_key="cohort", cohort_value="fixed",
        )
        census_names = _unique_peer_names(
            context.upstream_rows("housing", "census_peer_membership.csv")
        )
        annual_codes = housing_params.get("selected_peer_codes") or []
        census_codes = (housing_params.get("census_peer_selection") or {}).get("peer_codes") or []
        annual_count = len(annual_names) or len(annual_codes) or None
        census_count = len(census_names) or len(census_codes) or None
        context_bits = []
        if len(annual_band) == 2 and annual_count:
            low, high = _number(annual_band[0]), _number(annual_band[1])
            if low is not None and high is not None:
                context_bits.append(
                    "Pro roční výstavbu a doprovodné ukazatele se obec srovnává s pevnou "
                    f"skupinou <strong>{int(annual_count)} podobně velkých obcí</strong> v Česku "
                    f"s výchozí populací mezi {cz_number(low, 0)} a {cz_number(high, 0)} obyvateli"
                    + (
                        peer_band_rule_text(
                            annual_peer_selection, housing_params.get("peer_option"),
                            adaptive_text=f" (50–150 % výchozí hodnoty {cz_number(annual_focus, 0)} pro obec)",
                        )
                        if annual_focus is not None
                        else peer_band_rule_text(annual_peer_selection, housing_params.get("peer_option"))
                    )
                    + ". "
                )
                _peer_claim(context, slug, "Dolní hranice pásma ročních podobně velkých obcí", int(low), "osob",
                            "upstream:housing:peer_selection:population_band:lower")
                _peer_claim(context, slug, "Horní hranice pásma ročních podobně velkých obcí", int(high), "osob",
                            "upstream:housing:peer_selection:population_band:upper")
                if annual_focus is not None:
                    _peer_claim(context, slug, "Výchozí populace pro roční pásmo podobně velkých obcí",
                                annual_focus, "osob",
                                "upstream:housing:peer_selection:focus_population")
                _peer_claim(context, slug, "Počet ročních podobně velkých obcí", int(annual_count), "obcí",
                            "upstream:housing:peer_membership.csv")
        if len(census_band) == 2 and census_count:
            low, high = _number(census_band[0]), _number(census_band[1])
            if low is not None and high is not None:
                context_bits.append(
                    "Pro ukazatele ze sčítání 2021 se používá skupina "
                    f"<strong>{int(census_count)} podobně velkých obcí</strong> s počtem obyvatel"
                    + (f" k {html.escape(census_date)}" if census_date else "")
                    + f" mezi {cz_number(low, 0)} a {cz_number(high, 0)} obyvateli"
                    + peer_band_rule_text(
                        census_peer_selection,
                        adaptive_text=" (50–150 % počtu obyvatel obce při sčítání 2021)",
                    )
                    + ". "
                )
                _peer_claim(context, slug, "Dolní hranice pásma sčítacích podobně velkých obcí", int(low), "osob",
                            "upstream:housing:census_peer_selection:band:lower")
                _peer_claim(context, slug, "Horní hranice pásma sčítacích podobně velkých obcí", int(high), "osob",
                            "upstream:housing:census_peer_selection:band:upper")
                _peer_claim(context, slug, "Počet sčítacích podobně velkých obcí", int(census_count), "obcí",
                            "upstream:housing:census_peer_membership.csv")
        context_bits.append(
            f"{html.escape(context.town)} není součástí ani jedné srovnávací skupiny. Nejde jen o sousední "
            "obce ani o kauzální kontrolní skupinu – srovnání je popisný kontext. "
            '<a class="term" href="zdroje-metodika-a-omezeni.html#pojem-vrstevnici">'
            "Co znamenají podobně velké obce?</a>"
        )
        peer_context_html = (
            '<p class="peer-context">' + "".join(context_bits) + "</p>"
            + _peer_list_details("Seznam podobně velkých obcí pro roční výstavbu", annual_names)
            + _peer_list_details("Seznam podobně velkých obcí pro sčítání 2021", census_names)
        )
        if peer_rows:
            body.append(
                _section(
                    "Popisné srovnání s podobně velkými obcemi",
                    peer_context_html
                    + table_html(
                        "Vybrané ukazatele bydlení a medián podobně velkých obcí",
                        [
                            ("Ukazatel", "text"),
                            ("Obec", "num"),
                            ("Medián podobně velkých obcí", "num"),
                            ("Mezi 25. a 75. percentilem", "text"),
                            ("Podobně velkých obcí (pozorováno/způsobilí)", "text"),
                            ("Rok", "num"),
                        ],
                        peer_rows,
                    )
                    + _evidence_note(peer_ids)
                    + _caveat_box(
                        "Srovnání s podobně velkými obcemi je popisný kontext, nikoli kauzální kontrola; "
                        "rozdíly v definicích a metodických zlomech musí čtenář zohlednit."
                    ),
                    "podobne-velke-obce",
                )
            )
    breaks = h.get("housing_method_break_years") or h.get("territorial_break_years")
    if breaks:
        body.append(
            _method_note(
                "Metodické nebo územní zlomy bydlení: "
                + ", ".join(map(str, breaks))
                + "; tyto roky nejsou slučovány do plně srovnatelných období."
            )
        )
    return {
        "slug": slug,
        "title": title,
        "body": "".join(body),
        "summary": "Historická výstavba, Census 2021, stáří domovního fondu a popisné srovnání.",
    }


def _share_cs(value):
    """Share for reader text: whole percent from 10 %, one decimal below."""
    if value is None:
        return "—"
    return cz_number(value, 0 if value >= 9.95 else 1) + "\u00a0%"


def _census_bars_html(caption, rows, unit_word):
    """Bars for one complete census partition; values written as text."""
    return chart_components.amount_chart(
        caption,
        [
            (
                row["label"],
                row["value"],
                _share_cs(row["share"]),
                f"{cz_number(row['value'], 0)} {unit_word}",
                "unknown" if row.get("unknown") else "main",
            )
            for row in rows
        ],
    )


def _census_claims(context, slug, section, block, rows):
    unit = block["unit"]
    total = block["total"]
    context.add_claim(
        slug, section, f"{block['title']} – celkem",
        evidence_ids=total["ids"], value=total["value"], unit=unit, status=total["status"],
    )
    for row in rows:
        aggregate = len(row["ids"]) > 1
        context.add_claim(
            slug, section, f"{block['title']} – {row['label']}",
            evidence_ids=row["ids"], value=row["value"], unit=unit, status=row["status"],
            kind="census_aggregate" if aggregate else "finding_value",
            numeric_check=not aggregate,
        )
        if row.get("share") is not None:
            context.add_claim(
                slug, section, f"{block['title']} – {row['label']} (podíl)",
                evidence_ids=[*row["ids"], *total["ids"]], value=round(row["share"], 4),
                unit="%", status=row["status"], kind="census_share",
                source_reference=f"housing:census:{block['key']}:share",
                note="podíl z celku včetně kategorie nezjištěno",
                numeric_check=False,
            )


def _census_table(block, label_head, extra=None):
    columns = [(label_head, "text"), (f"Počet ({block['unit']})", "num"), ("Podíl (%)", "num")]
    rows = []
    for row in block["rows"]:
        rows.append([row["label"], cz_number(row["value"], 0), cz_number(row["share"], 1)])
    if extra:
        columns.append(extra[0])
        for target, row in zip(rows, block["rows"]):
            target.append(extra[1](row))
    rows.append(["Celkem", cz_number(block["total"]["value"], 0), cz_number(100, 1)]
                + ([extra[1](None)] if extra else []))
    return table_html(f"{block['title']} k 26. 3. 2021", columns, rows)


def _census_comparison_html(data):
    blocks = data["comparison_2011"]
    if not blocks:
        return ""
    parts = []
    for block in blocks:
        rows = []
        for entry in block["rows"]:
            rows.append(
                [
                    entry["label"],
                    cz_number(entry["old"]["value"], 0),
                    cz_number(entry["old"]["share"], 1),
                    cz_number(entry["new"]["value"], 0),
                    cz_number(entry["new"]["share"], 1),
                ]
            )
        old_total = block["old_total"]["value"]
        rows.append(
            [
                "Celkem",
                cz_number(old_total, 0) if old_total is not None else "—",
                cz_number(100, 1) if old_total is not None else "—",
                cz_number(block["new_total"]["value"], 0),
                cz_number(100, 1),
            ]
        )
        parts.append(
            table_html(
                f"{block['title']}: sčítání 2011 a 2021",
                [
                    ("Kategorie", "text"),
                    (f"2011 ({block['unit']})", "num"),
                    ("2011 podíl (%)", "num"),
                    (f"2021 ({block['unit']})", "num"),
                    ("2021 podíl (%)", "num"),
                ],
                rows,
            )
        )
        split = block.get("by_building_type") or []
        if split:
            order = ["all", "51", "4", "55"]
            names = {"all": "Všechny domy", "51": "Rodinné domy", "4": "Bytové domy", "55": "Ostatní budovy"}
            present = [code for code in order if any(code in entry["cells"] for entry in split)]
            parts.append(
                table_html(
                    f"{block['title']} podle druhu domu, sčítání 2011",
                    [("Kategorie", "text"), *[(f"{names[code]} (bytů)", "num") for code in present]],
                    [
                        [entry["label"], *[
                            cz_number(entry["cells"][code]["value"], 0) if code in entry["cells"] else "—"
                            for code in present
                        ]]
                        for entry in split
                    ],
                )
            )
        if block.get("new_missing"):
            parts.append(
                f'<p class="method-note">{block["title"]}: kategorie z roku 2021 bez obdoby '
                f"v roce 2011 ({html.escape(', '.join(label.lower() for label in block['new_missing']))}) "
                "v tabulce nejsou, proto ani řádky za rok 2021 nedávají dohromady celkový počet.</p>"
            )
        if not block["complete"]:
            missing = {
                "tenure": "byty s jiným nebo nezjištěným důvodem užívání",
                "rooms": "byty s nezjištěným počtem obytných místností",
            }.get(block["key"], "zbývající kategorie")
            parts.append(
                f'<p class="method-note">{block["title"]}: tabulka z roku 2011 neuvádí '
                f"{missing} zvlášť, proto součet řádků za rok 2011 nedává celkový počet "
                "obydlených bytů; podíly jsou ze všech obydlených bytů.</p>"
            )
    return _exact_values(
        '<p>Sčítání 2011 se od roku 2021 liší definicemi a podrobné tabulky z roku 2011 '
        "používají tehdejší hranice obce. Rozdíly proto mohou být skutečnou změnou "
        "(například převody družstevních bytů do osobního vlastnictví) i jen jiným "
        "způsobem sčítání; tato data je nerozliší. Změnu proto nevyčíslujeme.</p>"
        + "".join(parts),
        "Srovnání se sčítáním 2011 (jen orientační)",
    )


def build_census_composition_section(context, slug):
    data = census_household_dwelling_data(context)
    if data["status"] != "available":
        return ""
    blocks = data["blocks"]
    section = "Domácnosti a byty (sčítání 2021)"
    body = [
        "<p>Údaje pocházejí ze sčítání lidu, domů a bytů k <strong>26. 3. 2021</strong>. "
        "Domácnost a byt nejsou totéž: v jednom bytě může žít i více domácností a část "
        "bytů je neobydlená. Podíly počítáme vždy ze všech domácností, nebo ze všech "
        "obydlených bytů, včetně těch, u kterých údaj nebyl zjištěn.</p>"
    ]
    evidence = []
    households = blocks["households"]
    sizes = blocks["sizes"]
    if households["status"] == "available" or sizes["status"] == "available":
        body.append("<h3>Jaké domácnosti tu žijí?</h3>")
    if households["status"] == "available":
        ordered = sorted(households["rows"], key=lambda row: -row["value"])
        first, second = ordered[0], ordered[1]
        body.append(
            f"<p>Při sčítání tu bylo <strong>{cz_number(households['total']['value'], 0)} "
            f"domácností</strong>. Nejčastější skupinou byli {html.escape(first['label'].lower())} "
            f"({_share_cs(first['share'])}), následovaly {html.escape(second['label'].lower())} "
            f"({_share_cs(second['share'])}). Závislé děti jsou děti, které ještě nejsou "
            "ekonomicky samostatné (podle definice sčítání).</p>"
        )
        body.append(
            _census_bars_html(
                f"Domácnosti podle složení, 26. 3. 2021 (podíl ze všech "
                f"{cz_number(households['total']['value'], 0)} domácností)",
                households["rows"],
                "domácností",
            )
        )
        _census_claims(context, slug, section, households, households["rows"])
        evidence += households["total"]["ids"]
        for row in households["rows"]:
            evidence += row["ids"]
        body.append(
            _exact_values(
                _census_table(
                    households, "Skupina domácností",
                    (("Co zahrnuje", "text"), lambda row: row["explanation"] if row else ""),
                ),
                "Zobrazit přesné hodnoty o složení domácností",
            )
        )
    if sizes["status"] == "available":
        body.append(
            _census_bars_html(
                f"Domácnosti podle počtu členů, 26. 3. 2021 (podíl ze všech "
                f"{cz_number(sizes['total']['value'], 0)} domácností)",
                sizes["rows"],
                "domácností",
            )
        )
        _census_claims(context, slug, section, sizes, sizes["rows"])
        evidence += sizes["total"]["ids"]
        for row in sizes["rows"]:
            evidence += row["ids"]
            if row.get("persons"):
                evidence += row["persons"]["ids"]
                context.add_claim(
                    slug, section, f"Osoby v domácnostech – {row['label']}",
                    evidence_ids=row["persons"]["ids"], value=row["persons"]["value"],
                    unit="osob", status=row["persons"]["status"],
                )
        persons_total = sizes.get("persons_total")
        body.append(
            _exact_values(
                _census_table(
                    sizes, "Počet členů",
                    (
                        ("Osob v těchto domácnostech", "num"),
                        lambda row: (
                            cz_number(row["persons"]["value"], 0)
                            if row and row.get("persons")
                            else (cz_number(persons_total["value"], 0) if row is None and persons_total else "—")
                        ),
                    ),
                ),
                "Zobrazit přesné hodnoty o velikosti domácností",
            )
        )
        if persons_total:
            evidence += persons_total["ids"]
            context.add_claim(
                slug, section, "Osoby v domácnostech – celkem",
                evidence_ids=persons_total["ids"], value=persons_total["value"],
                unit="osob", status=persons_total["status"],
            )
    if data["hierarchy"]:
        hierarchy_rows = []
        for row in data["hierarchy"]:
            indent = "\u00a0\u00a0" * row["level"]
            hierarchy_rows.append(
                [
                    indent + row["label"],
                    cz_number(row["households"]["value"], 0),
                    cz_number(row["persons"]["value"], 0) if row["persons"] else "—",
                    cz_number(row["mean"]["value"], 2) if row["mean"] else "—",
                ]
            )
            for key, unit in (("households", "domácností"), ("persons", "osob"), ("mean", "osob na domácnost")):
                cell = row[key]
                if cell:
                    evidence += cell["ids"]
                    context.add_claim(
                        slug, section, f"Typ domácnosti: {row['label']} – {unit}",
                        evidence_ids=cell["ids"], value=cell["value"], unit=unit, status=cell["status"],
                    )
        children_codes = ("0", "1", "2", "00039999")
        children_rows = []
        for row in data.get("children_matrix") or []:
            line = ["\u00a0\u00a0" * max(0, row["level"] - 2) + row["label"]]
            for code in children_codes:
                cell = row["cells"].get(code)
                line.append(cz_number(cell["value"], 0) if cell else "—")
                if cell:
                    evidence += cell["ids"]
                    context.add_claim(
                        slug, section, f"Rodiny podle závislých dětí: {row['label']} ({code})",
                        evidence_ids=cell["ids"], value=cell["value"], unit="domácností", status=cell["status"],
                    )
            children_rows.append(line)
        body.append(
            _exact_values(
                table_html(
                    "Domácnosti podle typu v členění sčítání, 26. 3. 2021",
                    [
                        ("Typ domácnosti", "text"),
                        ("Domácností", "num"),
                        ("Osob", "num"),
                        ("Průměrně osob na domácnost", "num"),
                    ],
                    hierarchy_rows,
                )
                + '<p class="method-note">Řádky jsou vnořené: odsazený řádek je částí řádku nad '
                "ním, proto se jednotlivé řádky nesčítají. Pomlčka znamená, že sčítání "
                "údaj nezveřejnilo; nejde o nulu.</p>"
                + (
                    table_html(
                        "Domácnosti tvořené jednou rodinou podle počtu závislých dětí, 26. 3. 2021",
                        [
                            ("Rodina", "text"),
                            ("Bez závislých dětí", "num"),
                            ("1 dítě", "num"),
                            ("2 děti", "num"),
                            ("3 a více dětí", "num"),
                        ],
                        children_rows,
                    )
                    if children_rows
                    else ""
                ),
                "Zobrazit podrobné členění domácností podle sčítání",
            )
        )
    dwelling_blocks = [
        blocks[key] for key in ("building_type", "tenure", "floor", "rooms") if blocks[key]["status"] == "available"
    ]
    if dwelling_blocks:
        body.append("<h3>V jakých bytech bydlí?</h3>")
        tenure = blocks["tenure"]
        if tenure["status"] == "available":
            by_key = {row["key"]: row for row in tenure["rows"]}
            pieces = [
                f"{_share_cs(by_key[code]['share'])} {text}"
                for code, text in (("1", "ve vlastním domě"), ("2", "v osobním vlastnictví"), ("4", "nájemních"))
                if code in by_key
            ]
            if pieces:
                listed = pieces[0] if len(pieces) == 1 else ", ".join(pieces[:-1]) + " a " + pieces[-1]
                building = blocks["building_type"]
                where = ""
                if building["status"] == "available":
                    shares = {row["key"]: row["share"] for row in building["rows"]}
                    if "51" in shares and "4" in shares:
                        where = (
                            f" V rodinných domech je {_share_cs(shares['51'])} z nich, "
                            f"v bytových domech {_share_cs(shares['4'])}."
                        )
                body.append(
                    f"<p>Z <strong>{cz_number(tenure['total']['value'], 0)} obydlených bytů</strong> "
                    f"bylo {listed}. Třídění vychází z toho, na základě čeho domácnost v bytě bydlí "
                    "(vlastní dům, vlastní byt, družstvo, nájem), ne z toho, komu patří celá budova."
                    f"{where}</p>"
                )
        labels = {
            "building_type": ("Obydlené byty podle druhu domu", "Druh domu"),
            "tenure": ("Obydlené byty podle právního důvodu užívání", "Důvod užívání"),
            "floor": ("Obydlené byty podle plochy bytu", "Plocha bytu"),
            "rooms": ("Obydlené byty podle počtu obytných místností", "Počet obytných místností"),
        }
        for block in dwelling_blocks:
            caption, head = labels[block["key"]]
            body.append(
                _census_bars_html(
                    f"{caption}, 26. 3. 2021 (podíl ze všech "
                    f"{cz_number(block['total']['value'], 0)} obydlených bytů)",
                    block["rows"],
                    "bytů",
                )
            )
            _census_claims(context, slug, section, block, block["rows"])
            evidence += block["total"]["ids"]
            for row in block["rows"]:
                evidence += row["ids"]
            if block["key"] == "building_type":
                all_total = block.get("all_dwellings_total")
                table = _census_table(
                    block, head,
                    (
                        ("Všechny byty včetně neobydlených", "num"),
                        lambda row: (
                            cz_number(row["all_dwellings"]["value"], 0)
                            if row and row.get("all_dwellings")
                            else (cz_number(all_total["value"], 0) if row is None and all_total else "—")
                        ),
                    ),
                )
                for row in [*block["rows"], None]:
                    cell = all_total if row is None else row.get("all_dwellings")
                    if cell:
                        evidence += cell["ids"]
                        context.add_claim(
                            slug, section,
                            f"Všechny byty podle druhu domu – {'celkem' if row is None else row['label']}",
                            evidence_ids=cell["ids"], value=cell["value"], unit="bytů", status=cell["status"],
                        )
            else:
                table = _census_table(block, head)
            mean = block.get("mean")
            if mean:
                evidence += mean["ids"]
                context.add_claim(
                    slug, section, "Průměrný počet obytných místností na obydlený byt",
                    evidence_ids=mean["ids"], value=mean["value"],
                    unit="obytných místností na byt", status=mean["status"],
                )
                table += (
                    f'<p class="method-note">Průměrně {cz_number(mean["value"], 2)} obytné '
                    "místnosti na obydlený byt.</p>"
                )
            body.append(_exact_values(table, f"Zobrazit přesné hodnoty: {head.lower()}"))
    body.append(_census_comparison_html(data))
    for block in data["comparison_2011"]:
        for entry in block.get("by_building_type") or []:
            for building, cell in entry["cells"].items():
                evidence += cell["ids"]
                context.add_claim(
                    slug, section, f"Sčítání 2011: {block['title']} – {entry['label']} ({building})",
                    evidence_ids=cell["ids"], value=cell["value"], unit=block["unit"], status=cell["status"],
                )
        if block["old_total"]["ids"]:
            context.add_claim(
                slug, section, f"Sčítání 2011: {block['title']} – celkem",
                evidence_ids=block["old_total"]["ids"], value=block["old_total"]["value"],
                unit=block["unit"], status=block["old_total"]["status"],
            )
    for block in data["comparison_2011"]:
        for entry in block["rows"]:
            old = entry["old"]
            evidence += old["ids"]
            context.add_claim(
                slug, section, f"Sčítání 2011: {block['title']} – {entry['label']}",
                evidence_ids=old["ids"], value=old["value"], unit=block["unit"], status=old["status"],
            )
            if block["old_total"]["ids"]:
                evidence += block["old_total"]["ids"]
    unavailable = [block for block in blocks.values() if block["status"] != "available"]
    for block in unavailable:
        body.append(
            _unavailable_note(f"{block['title']}: údaj nezobrazujeme, protože {block['reason']}.")
        )
    body.append(
        f'<p class="method-note"><a href="{CENSUS_COMPOSITION_EXPORT}">Data (CSV)</a></p>'
        + _evidence_note(evidence)
    )
    return _section("Jaké domácnosti tu žijí a v jakých bytech?", "".join(body), CENSUS_COMPOSITION_ANCHOR)
