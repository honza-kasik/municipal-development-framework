"""The demography page of a composed website."""

# ruff: noqa: E501

from __future__ import annotations

import html
from collections import defaultdict

from municipal_framework import (
    chart_components,
    population_peers_publication,
)
from municipal_framework.age_composition_publication import (
    age_composition_data,
    age_public_payload,
    build_age_composition_section,
)
from municipal_framework.migration_evidence import (
    coverage_finding_id,
    finding_is_usable,
    flow_finding_id,
    verify_migration_aggregate,
)
from municipal_framework.migration_publication import (
    MIGRATION_SECTION,
    migration_claim,
    migration_section,
)
from municipal_framework.publication_common import (
    DEMOGRAPHIC_SCENARIO_ORDER,
    DOMAIN_PAGES,
    METHOD_PAGE,
    PublicationContext,
    _caveat_box,
    _cz_count,
    _dataset_exact_tables,
    _exact_values,
    _explorer_block,
    _format_cell,
    _kpis,
    _method_note,
    _number,
    _outlook_line_chart,
    _peer_member_table,
    _peers_claim,
    _scenario_cards,
    _scenario_glossary_link,
    _scope_box,
    _section,
    _status_label,
    _territory_text,
    _unavailable_note,
    _year_from_value,
    demographic_scenario_catalogue,
    demography_migration_data,
    scenario_label,
    table_html,
)
from municipal_framework.publication_edition_interactive import _variant
from municipal_framework.publication_render import cz_number


def _add_composition_migration_claim(context, page_slug, spec):
    prefix = "demography:"
    kind = spec["kind"]
    finding_ids = list(spec.get("finding_ids") or [])
    if kind == "migration_aggregate":
        verify_migration_aggregate(
            finding_ids, spec["value"], context.all_findings, prefix=prefix
        )
        selected = finding_ids
    else:
        selected = []
        for finding_id in finding_ids:
            finding = context.all_findings.get(prefix + finding_id)
            if finding is None:
                raise ValueError(
                    f"Migration analytical finding is missing in composition evidence: "
                    f"{finding_id}"
                )
            if finding_is_usable(finding):
                selected.append(finding_id)
    source_ids = list(spec.get("source_ids") or [])
    source_reference = str(spec.get("source_reference") or "")
    if source_ids:
        source_reference = (
            f"{source_reference}; source_ids={';'.join(sorted(set(source_ids)))}"
        )
    context.add_claim(
        page_slug,
        spec["section"],
        spec["label"],
        kind=kind,
        evidence_ids=[prefix + finding_id for finding_id in selected],
        value=spec["value"],
        unit=spec.get("unit", ""),
        status=spec.get("status", ""),
        source_reference=source_reference,
        note=spec.get("note", ""),
        numeric_check=False,
    )


def _migration_explanation_html(message):
    return (
        '<section class="domestic-migration" id="stehovani">'
        f"<h2>{html.escape(MIGRATION_SECTION)}</h2>"
        f'<p class="migration-meta">{html.escape(message)}</p>'
        "</section>"
    )


def build_demography_migration_section(context, page_slug):
    data = demography_migration_data(context)
    status = data.get("status")
    if status == "absent":
        return ""
    if status == "upstream_unavailable":
        message = (
            "Upstream demografický běh není v této publikaci k dispozici, proto nelze "
            "zobrazit vnitrostátní stěhování mezi obcemi. Ostatní demografické údaje "
            "zůstávají dostupné."
        )
        context.add_claim(
            page_slug,
            MIGRATION_SECTION,
            "Vnitrostátní stěhování – dostupnost",
            kind="figure",
            evidence_ids=[],
            value=None,
            status="unavailable",
            source_reference="upstream:demography:sources.json",
            note=message,
            numeric_check=False,
        )
        return _migration_explanation_html(message)
    if not data.get("coverage"):
        message = (
            "Pro zvolený rozsah publikace neobsahuje ověřený demografický běh žádné "
            "potvrzené roky vnitrostátního stěhování. Tabulky ani graf nejsou zobrazeny."
        )
        context.add_claim(
            page_slug,
            MIGRATION_SECTION,
            "Vnitrostátní stěhování – dostupnost v rozsahu publikace",
            kind="figure",
            evidence_ids=[],
            value=None,
            unit="zobrazených let",
            status="unavailable",
            source_reference="upstream:demography:domestic_migration_coverage.csv",
            note=message,
            numeric_check=False,
        )
        return _migration_explanation_html(message)
    html_text, claims = migration_section(
        data["flows"],
        data["coverage"],
        context.code,
        context.town,
        data["verified_sources"],
        data["sources"],
        page=page_slug,
        section=MIGRATION_SECTION,
        flow_href="data/domestic-migration.csv",
        coverage_href="data/domestic-migration-coverage.csv",
        method_href=f"{METHOD_PAGE}.html",
        source_prefix="upstream:demography:domestic_migration.csv",
        flow_link_label="CSV s ročními řádky v rozsahu publikace",
        coverage_link_label="Přehled pokrytí v rozsahu publikace (CSV)",
    )
    for claim in claims:
        _add_composition_migration_claim(context, page_slug, claim)
    flow_sources = sorted(
        {
            row.get("source_id", "")
            for row in data["flows"]
            if row.get("source_id") in data["verified_sources"]
        }
    )
    coverage_sources = sorted(
        {
            row.get("source_id", "")
            for row in data["coverage"]
            if row.get("source_id") in data["verified_sources"]
        }
    )
    flow_findings = sorted(
        {
            flow_finding_id(
                int(str(row.get("year")).strip()),
                row.get("origin_code", ""),
                row.get("destination_code", ""),
            )
            for row in data["flows"]
            if row.get("status") in {"observed", "observed_zero"}
        }
    )
    coverage_findings = sorted(
        {
            coverage_finding_id(
                int(str(row.get("year")).strip()), row.get("direction", "")
            )
            for row in data["coverage"]
            if row.get("direction") in {"in", "out"}
        }
    )
    for filename, label, description, source_ids, rows, finding_ids in (
        (
            "domestic_migration.csv",
            "Soubor data/domestic-migration.csv – roční řádky vnitrostátního stěhování "
            "v rozsahu publikace",
            "Roční řádky obec původu–obec cíle s počtem, stavem a odkazem na zdroj, "
            "oříznuté na rozsah publikace. Chybějící řádky se nedoplňují nulou; zdrojové "
            "API odpovědi se nedistribuují.",
            flow_sources,
            data["flows"],
            flow_findings,
        ),
        (
            "domestic_migration_coverage.csv",
            "Soubor data/domestic-migration-coverage.csv – přehled pokrytí po roce a směru "
            "v rozsahu publikace",
            "Stavy observed, observed_zero, unavailable, partial, suppressed a rejected po "
            "roce a směru včetně ověřených součtů a zdrojových odkazů, oříznuté na rozsah "
            "publikace.",
            coverage_sources,
            data["coverage"],
            coverage_findings,
        ),
    ):
        _add_composition_migration_claim(
            context,
            page_slug,
            migration_claim(
                page_slug,
                MIGRATION_SECTION,
                label,
                len(rows),
                finding_ids,
                source_ids,
                f"upstream:demography:{filename}; upstream:demography:sources.json",
                description,
                "new_independent_calculation",
                unit="řádků",
                kind="migration_dataset",
            ),
        )
    return html_text


def build_demography_page(context: PublicationContext):
    slug, title = DOMAIN_PAGES["demography"]
    h = context.highlights.get("demography") or {}
    body = [
        f"<h1>{html.escape(title)}</h1>",
        '<p class="lead">Historický vývoj počtu obyvatel, přirozené a migrační bilance, '
        "věkové struktury a podmíněné demografické scénáře.</p>",
        _scope_box(context, "demography"),
    ]
    start_year = h.get("observed_start_year")
    end_year = h.get("observed_end_year")
    body.append(
        _kpis(
            context,
            slug,
            "demography",
            [
                ("observed_start_population", f"Obyvatelé {start_year}", "osob", 0),
                ("observed_end_population", f"Obyvatelé {end_year}", "osob", 0),
                ("observed_population_change", f"Změna {start_year}–{end_year}", "osob", 0),
            ],
        )
    )
    # gated historical annual series from validated upstream demography run
    annual_rows = context.historical_rows("demography", "annual.csv")
    if annual_rows:
        by_year = {}
        for row in annual_rows:
            if str(row.get("municipality_code")) != context.code:
                continue
            year = _number(row.get("year"))
            if year is not None:
                by_year[int(year)] = row
        years = list(range(min(by_year), max(by_year) + 1)) if by_year else []
        field_map = {
            "population": ("Počet obyvatel k 31. 12.", "osob", 0, "POP"),
            "births": ("Narození", "osob", 0, "BIRTHS"),
            "deaths": ("Zemřelí", "osob", 0, "DEATHS"),
            "immigration": ("Přistěhovalí", "osob", 0, "IMMIGRATION"),
            "emigration": ("Vystěhovalí", "osob", 0, "EMIGRATION"),
            "natural_change": ("Přirozená měna", "osob", 0, "NATURAL_CHANGE"),
            "net_migration": ("Saldo stěhování", "osob", 0, "NET_MIGRATION"),
            "statistical_residual": ("Statistické reziduum", "osob", 0, "STATISTICAL_RESIDUAL"),
            "age_0_14_pct": ("Věk 0–14", "%", 1, None),
            "age_15_64_pct": ("Věk 15–64", "%", 1, None),
            "age_65_plus_pct": ("Věk 65+", "%", 1, None),
            "average_age": ("Průměrný věk", "let", 2, None),
            "completed_dwellings": ("Dokončené byty", "bytů", 0, None),
        }
        indicators = {}
        series_values = {}
        for key, (label, unit, digits, evidence_key) in field_map.items():
            values = []
            for y in years:
                row = by_year.get(y, {})
                value = _number(row.get(key))
                # Gate known aggregate/endpoint findings against rejected/unusable values.
                if key == "population" and y in {start_year, end_year}:
                    metric = "observed_start_population" if y == start_year else "observed_end_population"
                    if not context.highlight_gate("demography", metric)["usable"]:
                        value = None
                if evidence_key and key in {
                    "births",
                    "deaths",
                    "immigration",
                    "emigration",
                    "natural_change",
                    "net_migration",
                    "statistical_residual",
                }:
                    finding = context.first_finding("demography", field=key, kind="calculated")
                    if finding is None:
                        value = None
                values.append(value)
            series_values[key] = values
            if any(v is not None for v in values):
                indicators[key] = {
                    "label": label,
                    "zero": key not in {"population", "average_age"},
                    "variants": {
                        "abs": _variant(
                            {context.code: values}, {}, years, unit, digits, groups=False
                        )
                    },
                }
        historical_labels = tuple(
            (key, "Počet obyvatel k 31. 12." if key == "population" else label, unit)
            for key, (label, unit, _digits, _evidence) in field_map.items()
            if key in indicators
        )
        for index, y in enumerate(years):
            for key, field_label, unit in historical_labels:
                if key not in series_values:
                    continue
                value = series_values[key][index]
                if value is None:
                    continue
                context.defer_claim(
                    slug,
                    "Historický vývoj obce",
                    f"{field_label} ({y})",
                    evidence_ids=[],
                    value=value,
                    unit=unit,
                    status="observed" if key in {"population", "births", "deaths"} else "derived",
                    kind="derived_scenario_linkage",
                    source_reference=f"upstream:demography:annual.csv:year={y}:field={key}",
                    numeric_check=False,
                )
        if years:
            dataset = {
                "years": years,
                "entities": {context.code: context.town},
                "featured": [context.code],
                "highlight": context.code,
                "dims": [{"id": "unit", "label": "Jednotka", "options": [["abs", "Hodnota"]]}],
                "groups": {},
                "source": "Ověřený autonomní demografický běh; ČSÚ",
                "indicators": indicators,
            }
            context.page_datasets.setdefault(slug, {})["demografie"] = dataset
            body.append(
                _section(
                    "Historický vývoj v čase",
                    _explorer_block(
                        context,
                        slug,
                        "demografie",
                        dataset,
                        "Obyvatelstvo, pohyb a věková struktura",
                        "Obec",
                        source_reference="upstream:demography:annual.csv",
                    )
                    + _dataset_exact_tables(
                        dataset,
                        [
                            (
                                "Historické roční údaje obce – obyvatelé a pohyb",
                                [
                                    "population",
                                    "births",
                                    "deaths",
                                    "natural_change",
                                    "immigration",
                                    "emigration",
                                    "net_migration",
                                    "statistical_residual",
                                ],
                            ),
                            (
                                "Historické roční údaje obce – věk a dokončené byty",
                                [
                                    "age_0_14_pct",
                                    "age_15_64_pct",
                                    "age_65_plus_pct",
                                    "average_age",
                                    "completed_dwellings",
                                ],
                            ),
                        ],
                        "Zobrazit přesné hodnoty",
                    )
                    + _method_note(
                        "Roční hodnoty pocházejí z ověřeného demografického běhu. "
                        "Případné metodické a územní zlomy jsou uvedeny níže; nejsou slučovány "
                        "do srovnatelných intervalů."
                    ),
                )
            )
        breaks = h.get("breaks") or {}
        if any(breaks.values()):
            break_labels = {
                "census": "sčítání lidu",
                "territorial": "územní změna",
                "methodology": "metodická změna",
                "administrative": "správní změna",
            }
            body.append(
                _method_note(
                    "Zjištěné zlomy časové řady: "
                    + "; ".join(
                        f"{break_labels.get(str(key), 'jiný metodický nebo územní zlom')}: "
                        + ", ".join(map(str, value))
                        for key, value in sorted(breaks.items())
                        if value
                    )
                    + ". Hodnoty před a po zlomu nejsou bez vysvětlení slučovány."
                )
            )
    else:
        body.append(
            _unavailable_note(
                "Podrobná roční řada není v ověřeném upstream běhu k dispozici; "
                "zobrazujeme pouze konsolidované ukazatele z kompozičního běhu."
            )
        )
    peers_html = build_population_peers_section(context, slug)
    if peers_html:
        body.append(peers_html)
    migration_html = build_demography_migration_section(context, slug)
    if migration_html:
        body.append(migration_html)
    age_presentation = age_composition_data(context)
    body.append(build_age_composition_section(context, slug))
    if age_presentation.get("status") == "available":
        context.page_datasets.setdefault(slug, {})["vekove_slozeni"] = age_public_payload(
            context
        )
    # age pyramid from opening stock
    opening = context.upstream_rows("demography", "opening_stock.csv")
    if opening:
        bins = {age: {"male": 0.0, "female": 0.0} for age in range(0, 101, 5)}
        seen = set()
        valid = True
        for row in opening:
            sex = str(row.get("sex") or "")
            age = _number(row.get("age"))
            value = _number(row.get("population"))
            if (
                sex not in {"male", "female"}
                or age is None
                or not 0 <= age <= 100
                or value is None
                or value < 0
            ):
                valid = False
                break
            key = (sex, int(age))
            if key in seen:
                valid = False
                break
            seen.add(key)
            bins[int(age) // 5 * 5][sex] += value
        if valid and len(seen) == 202:
            pyramid_rows = []
            table_rows = []
            for age, row in reversed(list(bins.items())):
                label = "100+" if age == 100 else f"{age}–{age + 4}"
                pyramid_rows.append((label, row["male"], row["female"]))
                table_rows.append([label, cz_number(row["male"], 0), cz_number(row["female"], 0)])
            evidence = []
            opening_finding = context.first_finding("demography", kind="reconstructed")
            if opening_finding:
                evidence.append(opening_finding.get("id"))
            context.add_claim(
                slug,
                "Věková struktura",
                "Rekonstruovaná výchozí věková struktura podle pohlaví",
                kind="figure",
                evidence_ids=evidence,
                source_reference="upstream:demography:opening_stock.csv",
            )
            body.append(
                _section(
                    "Věková struktura na počátku projekce",
                    '<figure class="static-figure"><figcaption>Rekonstruovaná výchozí věková '
                    "struktura podle pohlaví (osoby). Podrobná tabulka je alternativou k obrázku."
                    "</figcaption>"
                    + chart_components.pyramid(
                        "Rekonstruovaná výchozí věková struktura podle pohlaví",
                        pyramid_rows,
                    )
                    + "</figure>"
                    + table_html(
                        "Výchozí věková struktura (rekonstrukce, osoby)",
                        [("Věk", "text"), ("Muži", "num"), ("Ženy", "num")],
                        table_rows,
                    )
                    + _caveat_box(
                        "Věková struktura je rekonstruovaný modelový vstup, nikoli přímo "
                        "pozorovaný census osob v jednotlivých pásmech."
                    ),
                )
            )
    # scenarios
    projection = context.upstream_rows("demography", "projection.csv")
    scenarios = h.get("scenarios") or {}
    horizon = _year_from_value(context.effective_horizon)
    usable_scenarios = []
    for name, info in scenarios.items():
        if not isinstance(info, dict) or not info.get("usable"):
            continue
        info_year = _year_from_value(info.get("year"))
        if horizon is None or info_year is None or info_year > horizon:
            continue
        usable_scenarios.append(name)
    usable_scenarios.sort(
        key=lambda name: (
            DEMOGRAPHIC_SCENARIO_ORDER.index(name)
            if name in DEMOGRAPHIC_SCENARIO_ORDER
            else len(DEMOGRAPHIC_SCENARIO_ORDER),
            name,
        )
    )
    scenario_table = []
    for name in usable_scenarios:
        info = scenarios[name]
        label = scenario_label(name, "demography")
        row = [
            label,
            _format_cell(info.get("year"), 0),
            _format_cell(info.get("closing_population"), 1),
            _status_label(info.get("status"), info.get("consumption_status")),
        ]
        scenario_table.append(row)
        if info.get("closing_population") is not None:
            evidence_ids = [info.get("evidence_id")] if info.get("evidence_id") else []
            context.add_claim(
                slug,
                "Podmíněné scénáře",
                f"Koncový stav obyvatel scénáře {label} ({info.get('year')})",
                evidence_ids=evidence_ids,
                value=float(info["closing_population"]),
                unit="osob",
                status=info.get("consumption_status"),
                source_reference=(
                    ""
                    if evidence_ids
                    else f"upstream:demography:projection.csv:scenario={name}:year={info.get('year')}"
                ),
            )
    catalogue = demographic_scenario_catalogue(context)
    scenario_html = ""
    if catalogue.get("entries"):
        scenario_html += _scenario_glossary_link("scenare-demografie")
        # The full catalogue is secondary to the results and repeated on the method page,
        # so it starts collapsed (complete and script-free).
        scenario_html += (
            '<details class="scenario-assumptions"><summary>Co předpokládají jednotlivé '
            f"scénáře ({len(catalogue['entries'])})</summary>"
            + _method_note(
                html.escape(catalogue["common_cs"]),
                title="Společná nastavení demografických scénářů",
            )
            + _scenario_cards(catalogue["entries"])
            + "</details>"
        )
    if scenario_table:
        scenario_html += (
            "<h3>Výsledek scénářů na efektivním horizontu</h3>"
            + table_html(
                f"Podmíněné scénáře – koncový stav obyvatel (efektivní horizont {context.effective_horizon})",
                [("Scénář", "text"), ("Rok", "num"), ("Obyvatelé", "num"), ("Stav", "text")],
                scenario_table,
            )
        )
        scenario_html += _caveat_box(
            "Scénáře jsou podmíněné kohortní výpočty podle zadaných předpokladů; "
            "nevyjadřují pravděpodobnost ani doporučení a nejde o předpověď."
        )
        if projection:
            grouped = defaultdict(dict)
            for row in projection:
                if str(row.get("municipality_code")) != context.code:
                    continue
                scenario = str(row.get("scenario") or "")
                year = _number(str(row.get("reference_date") or "")[:4])
                if (
                    scenario not in usable_scenarios
                    or year is None
                    or horizon is None
                    or int(year) > horizon
                ):
                    continue
                grouped[scenario][int(year)] = row
            series_scenarios = [name for name in usable_scenarios if grouped.get(name)]
            if series_scenarios:
                years = sorted(
                    {
                        year
                        for name in series_scenarios
                        for year in grouped.get(name, {})
                        if year <= horizon
                    }
                )
                fields = {
                    "closing_population": ("Počet obyvatel k 31. 12.", "osob", 0),
                    "births": ("Narození", "osob", 0),
                    "deaths": ("Zemřelí", "osob", 0),
                    "arrivals": ("Přistěhovalí", "osob", 0),
                    "departures": ("Vystěhovalí", "osob", 0),
                    "net_migration": ("Saldo stěhování", "osob", 0),
                }
                indicators = {}
                for key, (label, unit, digits) in fields.items():
                    values = {
                        name: [
                            _number((grouped.get(name, {}).get(year) or {}).get(key))
                            for year in years
                        ]
                        for name in series_scenarios
                    }
                    indicators[key] = {
                        "label": label,
                        "zero": key != "closing_population",
                        "variants": {
                            "abs": _variant(values, {}, years, unit, digits, groups=False)
                        },
                    }
                dataset = {
                    "years": years,
                    "entities": {name: scenario_label(name, "demography") for name in series_scenarios},
                    "featured": series_scenarios,
                    "highlight": series_scenarios[0],
                    "dims": [{"id": "unit", "label": "Jednotka", "options": [["abs", "Hodnota"]]}],
                    "groups": {},
                    "source": "Podmíněné kohortní scénáře z ověřeného demografického běhu; "
                    f"zobrazeno do efektivního horizontu {context.effective_horizon}",
                    "indicators": indicators,
                }
                context.page_datasets.setdefault(slug, {})["demograficke_scenare"] = dataset
                annual_rows = []
                for name in series_scenarios:
                    label = scenario_label(name, "demography")
                    for year in years:
                        source = grouped.get(name, {}).get(year) or {}
                        row_values = {}
                        for key in fields:
                            row_values[key] = _number(source.get(key))
                        annual_rows.append(
                            [
                                label,
                                year,
                                *[
                                    _format_cell(row_values[key], fields[key][2])
                                    for key in fields
                                ],
                            ]
                        )
                        for key, (field_label, unit, _digits) in fields.items():
                            value = row_values[key]
                            if value is not None:
                                context.defer_claim(
                                    slug,
                                    "Roční průběh demografických scénářů",
                                    f"{field_label} – {label} ({year})",
                                    evidence_ids=[],
                                    value=value,
                                    unit=unit,
                                    status="conditional",
                                    kind="derived_scenario_linkage",
                                    source_reference=(
                                        f"upstream:demography:projection.csv:scenario={name}:"
                                        f"year={year}:field={key}"
                                    ),
                                    numeric_check=False,
                                )
                scenario_html = (
                    _explorer_block(
                        context,
                        slug,
                        "demograficke_scenare",
                        dataset,
                        f"Vývoj podle podmíněných scénářů do horizontu {context.effective_horizon}",
                        "Scénář",
                        entity_forms=("scénář", "scénáře", "scénářů"),
                        evidence_ids=[
                            info.get("evidence_id")
                            for name in series_scenarios
                            for info in [scenarios.get(name) or {}]
                            if isinstance(info, dict) and info.get("evidence_id")
                        ],
                        source_reference="upstream:demography:projection.csv",
                        note=(
                            "Zobrazeny jsou pouze ověřené scénáře a roky do efektivního horizontu "
                            f"{context.effective_horizon}; hodnoty za horizontem nejsou publikovány."
                        ),
                    )
                    + scenario_html
                    + _method_note(
                        f"Graf, jeho datový soubor i tabulka obsahují pouze roky do efektivního horizontu "
                        f"{context.effective_horizon}. Hodnoty za tímto horizontem nejsou součástí publikace."
                    )
                    + _exact_values(table_html(
                        "Roční průběh demografických scénářů do efektivního horizontu "
                        f"{context.effective_horizon}",
                        [
                            ("Scénář", "text"),
                            ("Rok", "num"),
                            ("Počet obyvatel", "num"),
                            ("Narození", "num"),
                            ("Zemřelí", "num"),
                            ("Přistěhovalí", "num"),
                            ("Vystěhovalí", "num"),
                            ("Saldo stěhování", "num"),
                        ],
                        annual_rows,
                    ))
                )
    else:
        scenario_html = _unavailable_note(
            "Podmíněné demografické scénáře nejsou v tomto ověřeném běhu k dispozici "
            "(historický režim, chybějící projekce nebo horizont mimo publikované scénáře). "
            "Historická data zůstávají dostupná."
        )
    body.append(_section("Podmíněné demografické scénáře", scenario_html))
    if usable_scenarios:
        detail_migration_scenarios = [
            name for name in ("recent", "zero", "stress") if name in usable_scenarios
        ] or usable_scenarios[:3]
        detail_migration_charts = (
            _outlook_line_chart(
                context, detail_migration_scenarios, "demography", "arrivals",
                "Přistěhovalí ročně podle scénářů", unit="osob/rok", digits=0, page=slug,
            )
            + _outlook_line_chart(
                context, detail_migration_scenarios, "demography", "departures",
                "Vystěhovalí ročně podle scénářů", unit="osob/rok", digits=0, page=slug,
            )
        )
        if detail_migration_charts:
            body.append(
                _section(
                    "Stěhování podle scénářů",
                    "<p>Roční počty přistěhovalých a vystěhovalých podle vybraných scénářů "
                    "(stejné roční hodnoty jako v tabulce výše; přesné roční hodnoty jsou "
                    "v rozbalovacích tabulkách pod grafy).</p>"
                    + detail_migration_charts,
                    anchor="stehovani-podle-scenaru",
                )
            )
    limitations = h.get("missing_scenarios_at_horizon") or []
    if limitations:
        body.append(
            _caveat_box(
                f"Na efektivním horizontu {h.get('horizon_year')} chybí scénáře: "
                + ", ".join(map(str, limitations))
                + "."
            )
        )
    return {
        "slug": slug,
        "title": title,
        "summary": (
            f"Vývoj obyvatel {start_year}–{end_year} a podmíněné scénáře. "
            "Scénáře nejsou předpověďmi."
        ),
        "body": "".join(body),
    }


def population_peers_publication_data(context):
    """Population comparison with similar-sized municipalities (#41), cached."""
    cached = getattr(context, "_population_peers_cache", None)
    if cached is not None:
        return cached
    if "population-peers" not in context.domains:
        data = {"status": "unavailable"}
    else:
        data = population_peers_publication.peers_data(
            context.highlights.get("population-peers")
        )
    context._population_peers_cache = data
    return data


def build_population_peers_section(context, slug):
    data = population_peers_publication_data(context)
    if data.get("status") != "available":
        return ""
    module = population_peers_publication
    section = "Jak si obec vede proti podobně velkým obcím v okolí?"
    selection = data["selection"]
    count = data["count"]
    years = data["years"]
    first, last = years[0], years[-1]
    band_range = selection.get("population_band") or []
    radius = _number(selection.get("effective_radius_km"))
    baseline_year = selection.get("baseline_year") or first
    _peers_claim(context, slug, section, "Počet srovnávacích obcí", count, "obcí")
    intro = (
        f"Obec srovnáváme s <strong>{cz_number(count['value'], 0)}</strong> "
        f"{'obcí' if count['value'] == 1 else 'obcemi'}, "
        f"které měly v roce {html.escape(str(baseline_year))} podobný počet obyvatel"
    )
    if len(band_range) == 2 and None not in band_range:
        intro += f" ({cz_number(band_range[0], 0)}–{cz_number(band_range[1], 0)})"
    if radius is not None:
        intro += f" a leží do {cz_number(radius, 0)} km"
    intro += ". Výběr obcí je po celé období stejný."
    content = [f"<p>{intro}</p>"]
    index = next((m for m in data["metrics"] if m["key"] == "population_index"), None)
    if index is not None:
        cells = index["rows"][-1]["cells"]
        focus, median = cells["focus_value"], cells["peer_median"]
        if focus["value"] is not None and median["value"] is not None:
            content.append(
                f"<p>V roce {last} měla obec <strong>{cz_number(focus['value'], 1)} %</strong> "
                f"počtu obyvatel z roku {first}, typická srovnávací obec (medián) "
                f"<strong>{cz_number(median['value'], 1)} %</strong>.</p>"
            )
    has_band = any(
        row["statistics"] == "distribution" for metric in data["metrics"] for row in metric["rows"]
    )
    peer_codes = [member["code"] for member in data["members"]] if data["named_peers"] else []
    indicators = {}
    for metric in data["metrics"]:
        rows = metric["rows"]
        values = {context.code: [row["cells"]["focus_value"]["value"] for row in rows]}
        for code in peer_codes:
            values[code] = [
                (row["peer_values"].get(code) or {}).get("value") for row in rows
            ]
        variant = _variant(values, {}, years, metric["unit"], metric["digits"], groups=False)
        if has_band:
            variant["bands"] = {
                module.GROUP: {
                    "median": [row["cells"]["peer_median"]["value"] for row in rows],
                    "q1": [row["cells"]["peer_p25"]["value"] for row in rows],
                    "q3": [row["cells"]["peer_p75"]["value"] for row in rows],
                    "n": [
                        row["peer_members"] or 0 if row["statistics"] == "distribution" else 0
                        for row in rows
                    ],
                }
            }
        indicators[metric["key"]] = {
            "label": metric["label"],
            "zero": metric["key"] != "population_index",
            "variants": {"abs": variant},
        }
    names = {member["code"]: member["name"] for member in data["members"]}
    dataset = {
        "years": years,
        "entities": {context.code: context.town, **{code: names[code] for code in peer_codes}},
        "featured": [context.code, *peer_codes],
        "highlight": context.code,
        "dims": [{"id": "unit", "label": "Jednotka", "options": [["abs", "Hodnota"]]}],
        "groups": {
            module.GROUP: {"label": "Podobně velké obce v okolí", "short": "podobné obce"}
        }
        if has_band
        else {},
        "source": "Ověřený běh srovnání s podobně velkými obcemi; ČSÚ, ČÚZK",
        "indicators": indicators,
    }
    context.page_datasets.setdefault(slug, {})[module.DATASET] = dataset
    content.append(
        _explorer_block(
            context,
            slug,
            module.DATASET,
            dataset,
            "Obec a podobně velké obce v okolí",
            "Obec",
            evidence_ids=count["ids"],
            source_reference="upstream:population-peers:peer_comparison.csv",
            band=module.GROUP if has_band else None,
        )
    )
    if has_band:
        content.append(
            "<p>Pásmo v grafu je prostřední polovina srovnávacích obcí, čára v něm medián.</p>"
        )
    tables = []
    for metric in data["metrics"]:
        unit = metric["unit"]
        digits = metric["digits"]
        columns = [
            ("Rok", "num"),
            (context.town, "num"),
            ("25. percentil", "num"),
            ("Medián", "num"),
            ("75. percentil", "num"),
            ("Obcí s hodnotou", "num"),
        ] + [(names[code], "num") for code in peer_codes]
        table_rows = []
        for row in metric["rows"]:
            cells = row["cells"]
            line = [row["year"]]
            for field, label in (
                ("focus_value", context.town),
                ("peer_p25", "25. percentil srovnávacích obcí"),
                ("peer_median", "Medián srovnávacích obcí"),
                ("peer_p75", "75. percentil srovnávacích obcí"),
            ):
                cell = cells[field]
                line.append(_format_cell(cell["value"], digits))
                _peers_claim(
                    context, slug, section, f"{metric['label']} – {label} ({row['year']})",
                    cell, unit,
                )
            line.append(_format_cell(row["peer_members"], 0))
            for code in peer_codes:
                cell = row["peer_values"].get(code) or {"value": None, "ids": []}
                line.append(_format_cell(cell["value"], digits))
                _peers_claim(
                    context, slug, section,
                    f"{metric['label']} – {names[code]} ({row['year']})", cell, unit,
                )
            table_rows.append(line)
        tables.append(
            table_html(f"{metric['label']} – obec a srovnávací obce", columns, table_rows)
        )
    count_label = _cz_count(len(tables), "ukazatel", "ukazatele", "ukazatelů")
    content.append(
        _exact_values("".join(tables), f"Zobrazit přesné hodnoty srovnání ({count_label})")
    )
    change = data["focus_territorial_change_year"]
    visible = "Srovnání popisuje okolí obce, nevysvětluje příčiny a srovnávací obce nejsou cílem."
    if change:
        visible = (
            f"{_territory_text(data, change)}, hodnoty kolem tohoto roku proto nejsou "
            "plně srovnatelné. " + visible
        )
    content.append(_method_note(visible))
    notes = [
        "Míry jsou přepočtené na 1 000 obyvatel ke středu roku, aby šly srovnat obce různé "
        "velikosti; index počtu obyvatel je vztažen k prvnímu roku období. Vzdálenost je "
        "vzdušná mezi definičními body obcí.",
        "Medián a kvartily ukazujeme jen tehdy, když má hodnotu dost srovnávacích obcí; "
        "jinak jsou uvedené hodnoty jednotlivých obcí.",
    ]
    exclusions = data["exclusion_counts"]
    changed = exclusions.get("territorial_change_in_window")
    unverified = sum(
        exclusions.get(reason) or 0
        for reason in ("area_unavailable_in_window", "missing_from_territory_register_in_window")
    )
    if changed:
        notes.append(
            "Jinak vhodné obce vyřazené kvůli změně území v období: "
            f"{cz_number(changed, 0)}."
        )
    if unverified:
        notes.append(
            "Jinak vhodné obce vyřazené, protože jejich území v období nešlo ověřit: "
            f"{cz_number(unverified, 0)}."
        )
    notes.append(
        "Sčítání lidu 2001, 2011 a 2021 přepočítala počty obyvatel všech obcí, což se "
        "projevuje v indexu u obce i u srovnávacích obcí."
    )
    method = "<p>" + " ".join(notes) + "</p>"
    if data["members"]:
        method += _peer_member_table("Srovnávací obce", data["members"], baseline_year)
    content.append(_exact_values(method, "Jak jsou srovnávací obce vybrané"))
    return _section(section, "".join(content), anchor=module.SECTION_ANCHOR)
