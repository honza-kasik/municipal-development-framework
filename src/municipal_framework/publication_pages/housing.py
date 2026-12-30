"""The housing page of a composed website; its text is in ``templates/housing.html``."""

from __future__ import annotations

from collections import defaultdict

from markupsafe import Markup

from municipal_framework import publication_series
from municipal_framework.publication_common import (
    DOMAIN_PAGES,
    PublicationContext,
    _dataset_exact_tables,
    _explorer_block,
    _kpis,
    _number,
    _peer_claim,
    _peer_list_details,
    _unique_peer_names,
    peer_band_rule_text,
    status_cs,
    unit_cs,
)
from municipal_framework.publication_pages.housing_census import (
    build_census_composition_section,
    census_day,
)
from municipal_framework.publication_parts import domain_page
from municipal_framework.publication_render import cz_number

PEER_SECTION = "Srovnání s podobně velkými obcemi"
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
    "household_one_complete_family_no_dependent_children_share_pct": (
        "Podíl domácností tvořených jednou úplnou rodinou bez závislých dětí"
    ),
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
# Label, unit and decimal places of every metric that the chart offers.
ANNUAL_FIELDS = {
    "completed_dwellings": ("Dokončené byty", "bytů", 0),
    "dwellings_per_1000": ("Dokončené byty na 1 000 obyvatel", "bytů/1 000", 2),
    "population": ("Počet obyvatel k 31. 12.", "osob", 0),
    "population_change": ("Změna počtu obyvatel", "osob", 0),
    "migration_per_1000": ("Migrační saldo na 1 000 obyvatel", "osob/1 000", 2),
}
# Construction or reconstruction periods of occupied houses.
AGE_FIELDS = {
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
HOUSEHOLD_FIELDS = (
    ("households_total", "Domácnosti celkem (Census 2021)", "domácností", 0),
    ("households_single_person", "Jednočlenné domácnosti", "domácností", 0),
    ("mean_household_size", "Průměrná velikost domácnosti", "členů/domácnost", 2),
    ("residents_in_dwellings", "Osoby žijící v bytech", "osob", 0),
)


def _key_figures(context, slug, highlights):
    completed = f"Dokončené byty ({highlights.get('latest_annual_construction_year')})"
    return Markup(_kpis(context, slug, "housing", [
        ("census_2021_dwellings_total", "Byty celkem (Census 2021)", "bytů", 0),
        ("census_2021_dwellings_occupied", "Obydlené byty (Census 2021)", "bytů", 0),
        ("census_2021_dwellings_unoccupied", "Neobydlené byty (Census 2021)", "bytů", 0),
        ("latest_annual_completed_dwellings", completed, "bytů", 0),
    ]))


def _households(context, slug):
    """Observed households that the housing-demand run starts from, or ``None``."""
    if "housing-demand" not in context.domains:
        return None
    highlights = context.highlights.get("housing-demand") or {}
    observed = highlights.get("baseline_observed") or {}
    statuses = highlights.get("baseline_observed_status") or {}
    rows, evidence_ids = [], []
    for key, label, unit, digits in HOUSEHOLD_FIELDS:
        entry, value = statuses.get(key) or {}, _number(observed.get(key))
        if entry.get("usable") is False or value is None:
            continue
        status = status_cs(entry.get("status") or "observed")
        rows.append([label, cz_number(value, digits), unit, status])
        if entry.get("evidence_id"):
            evidence_ids.append(entry["evidence_id"])
            context.add_claim(
                slug,
                "Domácnosti a bydlení (Census 2021)",
                label,
                evidence_ids=[entry["evidence_id"]],
                value=value,
                unit=unit,
                status=entry.get("consumption_status") or "observed",
            )
    return {"rows": rows, "evidence_ids": evidence_ids} if rows else None


def _add_findings(series, field, findings):
    """File findings under their year and return the IDs of those that state one."""
    added = []
    for finding in findings:
        year = _number(finding.get("year"))
        if year is not None:
            series[field][int(year)] = finding
            added.append(finding.get("id"))
    return added


def _annual_findings(context):
    """Usable annual findings as ``{metric: {year: finding}}`` and their IDs."""
    series, observed = defaultdict(dict), []
    for field in ANNUAL_FIELDS:
        observed += _add_findings(series, field, context.findings_for(
            "housing", field=field, kind="observed_annual", usable=True
        ))
    evidence_ids = sorted({item for item in observed if item})
    # Some annual metrics are derived indicators; their IDs tell them from other periods.
    for field in ("dwellings_per_1000", "population_change", "migration_per_1000"):
        if not series.get(field):
            derived = context.findings_for(
                "housing", field=field, kind="derived_indicator", usable=True
            )
            annual = [item for item in derived if "HOUSING-ANNUAL-" in str(item.get("id"))]
            evidence_ids += _add_findings(series, field, annual)
    return series, evidence_ids


def _construction(context, slug, series, years, evidence_ids):
    """The chart of annual values and its exact table, or ``None`` without any value."""
    dataset = publication_series.chart_dataset(
        context, ANNUAL_FIELDS, series, years,
        zero=("population_change", "migration_per_1000"),
        source="Ověřené roční bytové a demografické výstupy",
    )
    if dataset is None:
        return None
    context.page_datasets.setdefault(slug, {})["bydleni"] = dataset
    explorer = _explorer_block(
        context,
        slug,
        "bydleni",
        dataset,
        "Dokončené byty a doprovodné ukazatele",
        "Obec",
        evidence_ids=evidence_ids,
        source_reference="composition:housing observed annual findings",
    )
    publication_series.defer_annual_claims(
        context, slug, "Roční dokončené byty", ANNUAL_FIELDS, series, dataset,
        reference="upstream:housing", status="observed",
    )
    tables = _dataset_exact_tables(
        dataset,
        [("Roční dokončené byty a vybrané ukazatele", list(ANNUAL_FIELDS))],
        "Zobrazit přesné hodnoty",
    )
    return {
        "explorer": Markup(explorer),
        "tables": Markup(tables),
        "evidence_ids": evidence_ids,
    }


def _building_ages(context, slug):
    """Shares of occupied houses by period, or ``None`` when no share is known."""
    bars, rows, evidence_ids = [], [], []
    for field, label in AGE_FIELDS.items():
        finding = context.first_finding("housing", field=field, kind="derived_indicator") or {}
        value, status = _number(finding.get("value")), finding.get("status")
        if value is None:
            continue
        bars.append((label, value, None, None, status, ""))
        rows.append([label, cz_number(value, 1), status_cs(status or "derived")])
        evidence_ids.append(finding.get("id"))
        context.add_claim(
            slug,
            "Stáří domovního fondu",
            f"Podíl obydlených domů – období výstavby nebo rekonstrukce {label}",
            evidence_ids=[finding.get("id")],
            value=value,
            unit="%",
            status=finding.get("consumption_status"),
        )
    return {"bars": bars, "rows": rows, "evidence_ids": evidence_ids} if rows else None


def _latest_comparisons(context):
    """Comparisons of the last year, one per metric, with the fixed group preferred."""
    findings = [
        item
        for item in context.findings_for("housing", kind="peer_comparison", usable=True)
        if item.get("value") is not None
    ]
    latest_year = max((str(item.get("year")) for item in findings), default="")
    latest = [item for item in findings if str(item.get("year")) == latest_year]
    fixed = [item for item in latest if "-fixed-" in str(item.get("id") or "")]
    by_field = {}
    for item in fixed or latest:
        by_field.setdefault(str(item.get("field") or item.get("metric") or item.get("id")), item)
    return list(by_field.values())


def _claim_comparison(context, slug, item, label, value, spread):
    unit = unit_cs(item.get("unit"))
    if value is not None:
        context.add_claim(
            slug,
            PEER_SECTION,
            f"Ukazatel bydlení: {label}",
            evidence_ids=[item.get("id")],
            value=value,
            unit=unit,
            status=item.get("consumption_status"),
        )
    for (key, number), name in zip(
        spread.items(), ("Medián", "Dolní kvartil", "Horní kvartil"), strict=True
    ):
        if number is not None:
            context.defer_claim(
                slug,
                PEER_SECTION,
                f"{name} podobně velkých obcí: {label} ({item.get('year') or '—'})",
                evidence_ids=[item.get("id")] if item.get("id") else [],
                value=number,
                unit=unit,
                status="validated",
                kind="derived_scenario_linkage",
                source_reference=f"housing:peer_comparison:{item.get('id')}:{key}",
                numeric_check=False,
            )


def _comparison_rows(context, slug):
    """Table rows of the comparisons and the evidence behind them."""
    rows, evidence_ids = [], []
    for item in _latest_comparisons(context):
        value = _number(item.get("value"))
        spread = {key: _number(item.get(key)) for key in ("peer_median", "peer_p25", "peer_p75")}
        median, low, high = spread.values()
        if value is None and median is None:
            continue
        metric = str(item.get("metric") or item.get("field") or item.get("id"))
        label = HOUSING_METRIC_LABELS_CS.get(metric, "ukazatel bydlení podle evidence")
        counts = [item.get(f"peer_count_{kind}") for kind in ("observed", "eligible")]
        rows.append([
            label,
            "—" if value is None else cz_number(value, 2),
            "—" if median is None else cz_number(median, 2),
            "—" if None in (low, high) else f"{cz_number(low, 2)}–{cz_number(high, 2)}",
            "/".join("—" if count is None else str(count) for count in counts),
            str(item.get("year") or "—"),
        ])
        evidence_ids.append(item.get("id"))
        _claim_comparison(context, slug, item, label, value, spread)
    return rows, evidence_ids


def _band(selection, key, count):
    """Recorded population limits of a group with known members, or ``None``."""
    band = selection.get(key) or []
    low, high = map(_number, band) if len(band) == 2 else (None, None)
    return None if not count or low is None or high is None else (low, high)


def _claim_group(context, slug, name, source, limits, population, count, count_source):
    """Register the limits, the initial population and the size of a compared group."""
    low, high = limits
    for label, value, unit, reference in (
        (f"Dolní hranice pásma {name}", int(low), "osob", f"{source}:lower"),
        (f"Horní hranice pásma {name}", int(high), "osob", f"{source}:upper"),
        ("Výchozí populace pro roční pásmo podobně velkých obcí", population, "osob",
         "upstream:housing:peer_selection:focus_population"),
        (f"Počet {name}", count, "obcí", f"upstream:housing:{count_source}"),
    ):
        _peer_claim(context, slug, label, value, unit, reference)


def _annual_group(context, slug, selection, options, count):
    """The fixed group for annual construction, or ``None`` when its limits are unknown."""
    limits = _band(selection, "population_band", count)
    if limits is None:
        return None
    population = _number(selection.get("focus_population"))
    adaptive = "" if population is None else (
        f" (50–150 % výchozí hodnoty {cz_number(population, 0)} pro obec)"
    )
    _claim_group(
        context, slug, "ročních podobně velkých obcí",
        "upstream:housing:peer_selection:population_band", limits, population, count,
        "peer_membership.csv",
    )
    return {
        "count": count,
        "low": cz_number(limits[0], 0),
        "high": cz_number(limits[1], 0),
        "rule": peer_band_rule_text(selection, options, adaptive_text=adaptive),
    }


def _census_group(context, slug, selection, count):
    """The group for census metrics, or ``None`` when its limits are unknown."""
    limits = _band(selection, "band", count)
    if limits is None:
        return None
    _claim_group(
        context, slug, "sčítacích podobně velkých obcí",
        "upstream:housing:census_peer_selection:band", limits, None, count,
        "census_peer_membership.csv",
    )
    return {
        "count": count,
        "date": str(selection.get("population_reference_date") or "").strip(),
        "low": cz_number(limits[0], 0),
        "high": cz_number(limits[1], 0),
        "rule": peer_band_rule_text(
            selection, adaptive_text=" (50–150 % počtu obyvatel obce při sčítání 2021)"
        ),
    }


def _peers(context, slug):
    """Comparison with similar municipalities, or ``None`` when no metric has one."""
    rows, evidence_ids = _comparison_rows(context, slug)
    if not rows:
        return None
    parameters = context.upstream_object("housing", "parameters.json") or {}
    validation = context.upstream_object("housing", "validation.json") or {}
    recorded = parameters.get("census_peer_selection") or {}
    annual = _unique_peer_names(
        context.upstream_rows("housing", "peer_membership.csv"),
        cohort_key="cohort", cohort_value="fixed",
    )
    census = _unique_peer_names(context.upstream_rows("housing", "census_peer_membership.csv"))
    return {
        "annual": _annual_group(
            context, slug, validation.get("peer_selection") or {}, parameters.get("peer_option"),
            len(annual) or len(parameters.get("selected_peer_codes") or []),
        ),
        "census": _census_group(
            context, slug, validation.get("census_peer_selection") or recorded,
            len(census) or len(recorded.get("peer_codes") or []),
        ),
        "annual_members": Markup(
            _peer_list_details("Seznam podobně velkých obcí pro roční výstavbu", annual)
        ),
        "census_members": Markup(
            _peer_list_details("Seznam podobně velkých obcí pro sčítání 2021", census)
        ),
        "rows": rows,
        "evidence_ids": evidence_ids,
    }


def housing_page(context: PublicationContext) -> dict:
    """Values for the housing template. Claims are registered in the order of the page."""
    slug = DOMAIN_PAGES["housing"][0]
    highlights = context.highlights.get("housing") or {}
    key_figures = _key_figures(context, slug, highlights)
    households = _households(context, slug)
    census_composition = Markup(build_census_composition_section(context, slug))
    series, evidence_ids = _annual_findings(context)
    years = sorted({year for by_year in series.values() for year in by_year})
    return {
        "town": context.town,
        "census": census_day(),
        "key_figures": key_figures,
        "households": households,
        "census_composition": census_composition,
        "has_years": bool(years),
        "construction": _construction(context, slug, series, years, evidence_ids),
        "ages": _building_ages(context, slug),
        "peers": _peers(context, slug),
        "breaks": highlights.get("housing_method_break_years")
        or highlights.get("territorial_break_years"),
    }


def build_housing_page(context: PublicationContext):
    return domain_page(
        context,
        "housing",
        "housing.html",
        "Historická výstavba, Census 2021, stáří domovního fondu a popisné srovnání.",
        **housing_page(context),
    )
