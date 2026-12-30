"""The method page of a composed website."""

# ruff: noqa: E501

from __future__ import annotations

import html
import re

from municipal_framework import (
    publication_analytics,
    publication_release,
)
from municipal_framework.publication_common import (
    METHOD_PAGE,
    SCOPE_ISSUE_CS,
    PublicationContext,
    _capacity_status_text,
    _capacity_unit_context_label,
    _caveat_box,
    _domain_label,
    _human_unavailable,
    _method_note,
    _scenario_cards,
    _section,
    _unavailable_note,
    _unavailable_table_html,
    capacity_scenario_catalogue,
    demographic_scenario_catalogue,
    demography_migration_data,
    domain_status_cs,
    fiscal_scenario_catalogue,
    housing_scenario_catalogue,
    table_html,
)
from municipal_framework.publication_demography import safe_inline
from municipal_framework.publication_render import markdown_body

PUBLICATION_CONTRACT_VERSION = "1.0.0"
COMPOSITION_CONTRACT_VERSION = "2.1.0"

GLOSSARY_TERMS = (
    ("pojem-pozorovane", "Pozorované a vypočtené", "Pozorované údaje pocházejí z ověřených zdrojů (ČSÚ, registry, místní dokumenty); vypočtené ukazatele jsou z nich deterministicky odvozené."),
    ("pojem-podmineny-scenar", "Podmíněný scénář", "Výsledek za výslovně zadaných předpokladů. Není to předpověď ani pravděpodobnostní interval a nevyjadřuje doporučení."),
    ("pojem-referencni-scenar", "Referenční scénář", "Scénář, ke kterému se poměřují ostatní varianty. U demografie je to zpravidla „Pokračování nedávné migrace“ (recent); u kapacity střední scénář."),
    ("pojem-meze", "Meze a přesné hodnoty", "Intervalová mez vyjadřuje nejistotu při částečné evidenci. Mez není přesným odhadem a nedostupná hodnota není nula."),
    ("pojem-rud-rozdil", "Kumulativní rozdíl RUD", "Rozdíl podmíněných příjmů z rozpočtového určení daní vůči konstantní populaci za celý horizont. Nejde o celkový rozpočet obce ani čistý fiskální přínos."),
    ("pojem-hruba-vystavba", "Hrubá nová výstavba a dodatkové byty", "Hrubá nová výstavba zahrnuje i náhradu zaniklých bytů, rezervu a změny využití; dodatková potřeba obydlených bytů je užší pojem."),
    ("pojem-nahrazeni", "Nahrazení a čistá změna zásoby", "Nahrazovací kapacita nahrazuje odstraňovanou zásobu; čistá změna zásoby je podepsaný rozdíl mezi přírůstky a úbytky."),
    ("pojem-kategorie-pozemku", "Registrované kategorie pozemků", "Katastrální druhy pozemků jsou správní evidence, nikoli fyzický pokryv ani skutečné využití území a už vůbec ne volné rozvojové pozemky."),
    ("pojem-jednotky", "Domácnosti, byty a obyvatelé", "Domácnost není byt a byt není obyvatel. Údaje ze sčítání k 26. 3. 2021 nejsou ročním stavem k 31. 12."),
    ("pojem-rekonstrukce", "Rekonstruovaná výchozí struktura", "Věková struktura na počátku projekce je rekonstruovaná z ročních bilancí a věkových vzorců, nikoli přímo pozorovaný census."),
    ("pojem-scenare-rodiny", "Rodiny scénářů", "Demografické scénáře mění populační vývoj; bytové scénáře mění předpoklady domácností a zásoby bytů; fiskální scénáře kombinují populaci s právním a daňovým předpokladem; kapacitní scénáře mění předpoklady využití ploch. Nejde o zaměnitelné pojmy."),
    ("pojem-zavislost", "Odvozené a podmíněné výsledky", "Pozorované a vypočtené výsledky popisují minulost nebo ověřený stav. Podmíněné scénáře ukazují, co by nastalo za zadaných předpokladů; nejsou předpovědí ani doporučením."),
    ("pojem-dostupnost", "Nedostupné, odmítnuté a nulové", "Pomlčka znamená, že hodnota není dostupná nebo byla odmítnuta validací. Nula je skutečně nulová hodnota; prázdné pole ani výpadek zdroje se nulou nenahrazují."),
    ("pojem-vrstevnici", "Podobně velké obce (vrstevníci)", "Obce v Česku vybrané podle velikostního pásma kolem počtu obyvatel obce k výchozímu datu. Nejde jen o sousední obce ani o kauzální kontrolní skupinu; konkrétní pásmo, počet a seznam obcí jsou uvedeny přímo u srovnání."),
)


def _md_inline(text, downloads=()):
    return safe_inline(text, set(downloads))


def narrative(text, downloads=()):
    text = re.sub(r"^(#{1,3}) ", r"#\1 ", text, flags=re.MULTILINE)
    rendered = markdown_body(text, inline_renderer=lambda s: _md_inline(s, downloads))
    return rendered.replace("<table>", '<div class="table-wrap"><table>').replace(
        "</table>", "</table></div>"
    )


def _human_scope_issue(issue):
    text = str(issue or "")
    if text in SCOPE_ISSUE_CS:
        return SCOPE_ISSUE_CS[text]
    if text.startswith("source:") or text.startswith("capacity_") or text.startswith("planning_"):
        return "další omezení rozsahu – podrobnosti v metodice"
    return "další omezení rozsahu – podrobnosti v metodice"


def _source_attribution_rows(context):
    rows = []
    seen = set()
    for source_id, info in _public_source_entries(context).items():
        key = (
            info.get("provider"),
            info.get("title") or info.get("metadata_title"),
            info.get("url"),
            info.get("license"),
        )
        if key in seen:
            continue
        seen.add(key)
        url = str(info.get("url") or "")
        provider = str(info.get("provider") or info.get("family") or "—")
        title = str(info.get("title") or info.get("metadata_title") or source_id)
        license_text = str(info.get("license") or "—")
        rows.append([provider, title, url, license_text])
    return rows


def _is_code_like(text):
    return bool(re.fullmatch(r"[A-Za-z0-9_./:+-]+", str(text or "").strip()))


def _limitation_lists(items):
    readable, technical = [], []
    domain_prefix = re.compile(
        r"^(?:demography|finance|rud|fiscal|housing|housing-demand|spatial|"
        r"spatial-planning|spatial-capacity|cross-domain):"
    )
    for item in items or []:
        original = str(item).strip()
        if not original:
            continue
        text = original
        if domain_prefix.match(text):
            remainder = domain_prefix.sub("", text, count=1).strip()
            if remainder and remainder[0].isupper():
                text = remainder
        first_chunk = text.split(";", 1)[0]
        has_czech = bool(re.search(r"[áčďéěíňóřšťúůýžÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ]", text))
        starts_lower = bool(text) and text[0].islower()
        if (
            not _is_code_like(text)
            and not starts_lower
            and "_" not in first_chunk
            and (has_czech or " " in text)
        ):
            readable.append(text)
        else:
            technical.append(original)
    return readable, technical


def _limitations_block(items, title="Omezení"):
    readable, technical = _limitation_lists(items)
    html_parts = []
    if readable:
        html_parts.append(
            "<ul>" + "".join(f"<li>{html.escape(item)}</li>" for item in readable) + "</ul>"
        )
    if technical:
        html_parts.append(
            '<details class="verification-details"><summary>Technické kódy omezení ('
            + str(len(technical))
            + ')</summary><p class="ids">' 
            + ", ".join(f"<code>{html.escape(item)}</code>" for item in technical)
            + "</p></details>"
        )
    if not html_parts:
        return ""
    return f"<h3>{html.escape(title)}</h3>" + "".join(html_parts)


def _method_scenario_catalogues(context):
    parts = []
    parts.append(
        _caveat_box(
            "Scénáře jsou podmíněné varianty podle ověřených vstupů. Nejsou předpovědí, "
            "pravděpodobnostním odhadem, právním nárokem ani strategickým doporučením. "
            "Číselné hodnoty a parametry níže pocházejí z připnutých ověřených souborů; "
            "kde vstup v běhu není k dispozici, je to výslovně uvedeno.",
            title="Jak číst scénáře",
        )
    )
    parts.append(
        table_html(
            "Rodiny scénářů a jejich význam",
            [("Rodina scénářů", "text"), ("Co mění", "text")],
            [
                [
                    "Demografické scénáře",
                    "migraci, plodnost, úmrtnost nebo výchozí věkovou strukturu populace",
                ],
                [
                    "Předpoklady bydlení (profil domácností a zásoba bytů)",
                    "velikost a počet domácností, obsazenost bytů, uvolňování a obnovu zásoby",
                ],
                [
                    "Srovnání nové výstavby",
                    "dodávku nových bytů vůči historické intenzitě výstavby",
                ],
                [
                    "Fiskální scénáře",
                    "populační vstup spolu s právním rámcem, daňovým základem a jeho citlivostí",
                ],
                [
                    "Kapacitní scénáře",
                    "analytické předpoklady hustoty, podílu bydlení, srážek, realizace a doby dodání",
                ],
            ],
        )
    )
    if "demography" in context.domains:
        catalogue = demographic_scenario_catalogue(context)
        block = (
            f'<p class="scenario-family">Rodina: <strong>demografický scénář</strong>. '
            f"Referenční scénář: <strong>{html.escape(catalogue.get('reference_label') or '—')}</strong>.</p>"
        )
        if catalogue.get("entries"):
            block += _method_note(
                html.escape(catalogue["common_cs"]),
                title="Společná nastavení demografických scénářů",
            )
            block += _scenario_cards(catalogue["entries"])
        else:
            block += _unavailable_note(
                "Podrobné definice demografických scénářů nejsou v ověřených vstupech k dispozici."
            )
        parts.append(f'<section class="method-subsection" id="scenare-demografie">{block}</section>')
    if "housing-demand" in context.domains:
        hc = housing_scenario_catalogue(context)
        block = (
            f'<p class="scenario-family">Rodina: <strong>{html.escape(hc["family"])}</strong>. '
            f"Vybraný profil domácností: <strong>{html.escape(hc['profile_label'])}</strong>; "
            f"vybraná zásoba bytů: <strong>{html.escape(hc['stock_label'])}</strong>.</p>"
        )
        if hc.get("selected_rows"):
            block += table_html(
                "Společná nastavení vybraného profilu a zásoby bytů",
                [("Předpoklad", "text"), ("Hodnota", "text"), ("Charakter", "text")],
                hc["selected_rows"],
            )
        else:
            block += _unavailable_note(
                "Číselné hodnoty společných předpokladů bydlení nejsou v ověřeném souboru parametrů k dispozici."
            )
        if hc.get("profiles_table"):
            block += "<h3>Profily domácností</h3>" + table_html(
                "Přehled profilů domácností",
                [("Profil", "text"), ("Odchylka od společného základu", "text")],
                hc["profiles_table"],
            )
        if hc.get("stocks_table"):
            block += "<h3>Zásoba a obnova bytů</h3>" + table_html(
                "Přehled variant zásoby bytů",
                [("Varianta zásoby", "text"), ("Odchylka od společného základu", "text")],
                hc["stocks_table"],
            )
        if hc.get("construction_table"):
            block += "<h3>Srovnání dodávky nové výstavby</h3>" + table_html(
                "Scénáře srovnání nové výstavby",
                [("Scénář výstavby", "text"), ("Předpis", "text")],
                hc["construction_table"],
            )
        if hc.get("turnover_table"):
            block += "<h3>Obměna obyvatel a bytů</h3>" + table_html(
                "Předpoklady obměny",
                [("Předpoklad", "text"), ("Hodnota", "text")],
                hc["turnover_table"],
            )
        block += _caveat_box(
            "Bytové scénáře nejsou tržní poptávkou, finančně proveditelnou výstavbou ani právně "
            "dostupnou kapacitou; domácnost není byt a byt není obyvatel. Předpoklady jsou "
            "modelové vstupy ověřeného bytového běhu, nikoli zákonné normy."
        )
        parts.append(f'<section class="method-subsection" id="scenare-bydleni">{block}</section>')
    if "fiscal" in context.domains:
        fc = fiscal_scenario_catalogue(context)
        block = (
            f'<p class="scenario-family">Rodina: <strong>{html.escape(fc["family"])}</strong>.</p>'
            + table_html(
                "Fiskální předpoklady a právní rámec",
                [("Předpoklad", "text"), ("Hodnota", "text"), ("Charakter", "text")],
                fc.get("rows") or [],
            )
        )
        block += "<h3>Společné předpoklady fiskálního modelu</h3>"
        if fc.get("assumptions"):
            block += "<ul>" + "".join(
                f"<li>{html.escape(item)}</li>" for item in fc["assumptions"]
            ) + "</ul>"
        else:
            block += _unavailable_note(
                "Podrobný seznam předpokladů fiskálního modelu není v ověřeném souboru "
                "parametrů k dispozici."
            )
        if fc.get("technical_rows"):
            block += (
                '<details class="verification-details"><summary>Technické identifikátory právního režimu</summary>'
                + table_html(
                    "Technické identifikátory právního rámce",
                    [("Údaj", "text"), ("Hodnota", "text")],
                    fc["technical_rows"],
                )
                + "</details>"
            )
        block += _caveat_box(
            "Budoucí právní úprava a budoucí daňový základ jsou podmíněné předpoklady, nikoli "
            "garance. Fiskální výsledky nezahrnují všechny příjmy a výdaje obce, nejsou jejím "
            "rozpočtem ani čistým přínosem a nezahrnují kauzalitu."
        )
        parts.append(f'<section class="method-subsection" id="scenare-fiskalni">{block}</section>')
    if "spatial-capacity" in context.domains:
        cc = capacity_scenario_catalogue(context)
        block = (
            '<p class="scenario-family">Rodina: <strong>scénář rozvojové kapacity</strong>. '
            "Hodnoty jsou podmíněné analytické předpoklady modelu, nikoli zákonné limity.</p>"
        )
        if cc.get("rows"):
            block += table_html(
                "Kapacitní scénáře – hodnoty předpokladů",
                [
                    ("Kapacitní scénář", "text"),
                    ("Předpoklad", "text"),
                    ("Hodnota", "text"),
                    ("Jednotka", "text"),
                    ("Charakter", "text"),
                ],
                [
                    [
                        row["scenario_label"],
                        row["parameter_label"],
                        row["value"],
                        row["unit"] or "—",
                        _capacity_status_text(row["status"]),
                    ]
                    for row in cc["rows"]
                ],
            )
        else:
            block += _unavailable_note(
                "Číselné předpoklady kapacitních scénářů nejsou v ověřeném souboru k dispozici."
            )
        if cc.get("density_context"):
            block += "<h3>Pozorovaný kontext hustoty (hrubá mřížka)</h3>" + table_html(
                "Pozorované hodnoty hustoty z hrubé mřížky",
                [
                    ("Kontext", "text"),
                    ("Hodnota", "text"),
                    ("Jednotka", "text"),
                    ("Charakter", "text"),
                ],
                [
                    [
                        _capacity_unit_context_label(row.get("parameter")),
                        row.get("value") or "—",
                        row.get("unit") or "—",
                        _capacity_status_text(row.get("status")),
                    ]
                    for row in cc["density_context"]
                    if "all_eligible_cells" in str(row.get("parameter") or "")
                ],
            )
        block += _caveat_box(
            "Hustoty 12/20/30 bytů/ha jsou ilustrativní výchozí předpoklady, nikoli zákonný limit. "
            "Pozorovaná hustota z hrubé mřížky má jiný jmenovatel než čistá rezidenční plocha. "
            "Meze nejsou přesné hodnoty a nedostupné hodnoty nejsou nulou."
        )
        parts.append(f'<section class="method-subsection" id="scenare-kapacity">{block}</section>')
    return "".join(parts)


def build_method_page(context: PublicationContext):
    slug = METHOD_PAGE
    m = context.manifest
    body = [
        "<h1>Zdroje, metodika a omezení</h1>",
        '<p class="lead">Jak byla tato publikace sestavena, co je deterministický výpočet, '
        "co je podmíněný scénář, odkud pocházejí data a co lze ověřit.</p>",
        _section(
            "Původ a rozsah publikace",
            f"<p>Obec: <strong>{html.escape(context.town)}</strong> (kód {html.escape(context.code)}), "
            f"okres {html.escape(str(context.municipality.get('district') or '—'))}.</p>"
            f"<p>Efektivní horizont publikace: <strong>{html.escape('— (bez projekce)' if context.effective_horizon is None else str(context.effective_horizon))}</strong>. "
            "Všechny roční scénářové řady, tabulky, grafy a datové soubory jsou omezeny na tento horizont.</p>"
            f"<p>Zahrnuté domény: {html.escape(', '.join(_domain_label(domain) for domain in context.domains))}.</p>"
            '<p class="ids">Kontrakt publikace: '
            f"<code>{PUBLICATION_CONTRACT_VERSION}</code>; kompoziční kontrakt: "
            f"<code>{COMPOSITION_CONTRACT_VERSION}</code>; analytický otisk vstupu: "
            f"<code>{html.escape(str(context.composition['digest']))}</code>.</p>"
            + table_html(
                "Stav ověření vstupních analytických běhů",
                [
                    ("Doména", "text"),
                    ("Stav ověření", "text"),
                    ("Kontrakt", "text"),
                    ("Podrobný upstream běh", "text"),
                ],
                [
                    [
                        _domain_label(domain),
                        domain_status_cs(
                            (m.get("domains") or {}).get(domain, {}).get("status")
                        ),
                        str(
                            (m.get("domains") or {}).get(domain, {}).get("contract_version") or "—"
                        ),
                        "ověřen a použit"
                        if context.upstream_available(domain)
                        else "nelokalizován (použity jen kompoziční souhrny)",
                    ]
                    for domain in context.domains
                ],
            )
            + '<details class="verification-details"><summary>Technické otisky vstupních domén</summary>'
            + table_html(
                "Technické analytické otisky vstupních domén",
                [("Doména", "text"), ("Analytický otisk", "text")],
                [
                    [
                        _domain_label(domain),
                        str(
                            (m.get("domains") or {}).get(domain, {}).get("analytical_fingerprint")
                            or "—"
                        ),
                    ]
                    for domain in context.domains
                ],
            )
            + "</details>"
            # An approval statement, not a caveat: it must not count toward the caveat limit.
            + (
                f'<p class="release-scope">{_release_scope_note(context)}</p>'
                if context.release
                else ""
            ),
            anchor="rozsah",
        ),
        _section(
            "Scénáře a předpoklady",
            _method_scenario_catalogues(context),
            anchor="scenare",
        ),
        _section(
            "Slovník pojmů",
            '<dl class="glossary">'
            + "".join(
                f'<dt id="{anchor}">{html.escape(term)}</dt><dd>{html.escape(definition)}</dd>'
                for anchor, term, definition in GLOSSARY_TERMS
            )
            + "</dl>",
            anchor="slovnik",
        ),
    ]
    # per-domain methodology and limits
    method_sections = []
    domain_method = {
        "demography": "Historická bilance a podmíněné kohortní projekce jsou převzaty z ověřeného demografického běhu. Census a roční stav mají odlišná data a nejsou zaměňovány.",
        "finance": "Finanční ukazatele jsou převzaty z ověřeného finančního běhu; schválené a upravené rozpočty nejsou směšovány se skutečností. Vybraný dluh je nestatutárně ohraničený ukazatel vybraných účtů.",
        "rud": "Zákonné podíly a modelové výnosy jsou převzaty z ověřeného RUD běhu s připnutými právními obdobími; budoucí právní úprava je podmíněný předpoklad, nikoli garance. Kumulativní rozdíl RUD není celkovým rozpočtem obce.",
        "fiscal": "Fiskální scénáře jsou podmíněné důsledky demografických scénářů podle ověřeného modelu RUD; nejde o rozpočtovou prognózu ani čistý přínos obce.",
        "housing": "Bytová výstavba, Census 2021 a stáří domovního fondu jsou převzaty z ověřeného bytového běhu; neobydlené byty nejsou automaticky volné a stáří domu nevypovídá o technickém stavu.",
        "housing-demand": "Podmíněné požadavky na bydlení vycházejí z rekonstruované výchozí zásoby a explicitních předpokladů; nejsou tržní poptávkou, finančně proveditelnou výstavbou ani právně dostupnou kapacitou.",
        "spatial": "Prostorové ukazatele jsou převzaty z ověřeného prostorového běhu. Registrované kategorie pozemků nejsou fyzickým pokryvem ani využitím; registrované byty nejsou obydlené byty ani počet obyvatel.",
        "spatial-planning": "Do kapacity vstupují pouze účinné a ověřené plánovací plochy; návrhy a překonané dokumenty jsou vyloučeny. Ověřená omezení nejsou sama o sobě právním zákazem ani automatickou srážkou.",
        "population-peers": "Srovnávací obce mají podobný počet obyvatel v prvním roce období (50–150 % obce) a leží v okruhu, který se zvětšuje, dokud jich není dost; výběr je po celé období stejný a obce se změnou území jsou vyřazeny. Míry jsou na 1 000 obyvatel ke středu roku, medián a kvartily se zveřejňují jen při dostatečném počtu obcí. Srovnání je popisné, nevysvětluje příčiny a srovnávací obce nejsou cílem ani kontrolní skupinou.",
        "waste": "Množství odpadu vychází z hlášení obcí ministerstvu životního prostředí v úpravě vydavatele Odpady v datech; hlášené a započtené množství držíme odděleně. Výdaje a příjmy jsou skutečné částky z rozpočtu obce na paragrafech 3721–3729, investice v nich nejsou. Kilogramy i koruny dělíme stejným počtem obyvatel k 1. lednu. Srovnávací obce mají podobný počet obyvatel v prvním roce období a hledáme je v okruhu, který se zvětšuje, dokud jich není dost; medián zveřejňujeme jen při dostatečném počtu obcí.",
        "spatial-capacity": "Kapacita je podmíněný plánovací výpočet s oddělenými hrubými, přesnými, nahrazovacími, ztrátovými a intervalovými pojmy. Meze nejsou přesné hodnoty a nedostupné hodnoty nejsou nulou; kapacita není stavební připraveností ani právně dostupným pozemkem.",
    }
    if "demography" in context.domains:
        migration = demography_migration_data(context)
        if migration.get("status") == "present" and migration.get("coverage"):
            domain_method["demography"] = (
                "Historická bilance a podmíněné kohortní projekce jsou převzaty z "
                "ověřeného demografického běhu. Vnitrostátní stěhování mezi českými "
                "obcemi pochází z API Mobilita ČSÚ (připnuté roční odpovědi a /TimeInfo "
                "jako doklad dostupnosti let). Census a roční stav mají odlišná data a "
                "nejsou zaměňovány."
            )
    for domain in context.domains:
        scope = context.scope_note(domain)
        readable_issues = list(
            dict.fromkeys(_human_scope_issue(issue) for issue in scope.get("issues") or [])
        )
        limitations = scope.get("limitations") or []
        unavailable = scope.get("unavailable_areas") or []
        detail = f"<p>{html.escape(domain_method.get(domain, _domain_label(domain)))}</p>"
        if readable_issues:
            detail += "<p>Omezení pokrytí: " + html.escape("; ".join(readable_issues)) + ".</p>"
        if unavailable:
            detail += "<p>Výslovně nedostupné oblasti: " + html.escape(
                "; ".join(
                    f"{_human_unavailable(item)[1]} – {_human_unavailable(item)[2]}"
                    if isinstance(item, dict)
                    else str(item)
                    for item in unavailable
                )
            ) + ".</p>"
        detail += _limitations_block(limitations, "Omezení běhu domény")
        method_sections.append(
            f'<section class="method-subsection"><h3>{html.escape(_domain_label(domain))}</h3>{detail}</section>'
        )
    body.append(_section("Metodika podle domén", "".join(method_sections)))
    peer_data = getattr(context, "peer_migration", None) or {}
    derived_parts = [
        "<p><strong>Srovnání stěhování s podobně velkými obcemi.</strong> Odvozený ukazatel "
        "vychází z ověřeného panelu <code>annual_construction.csv</code> a pevné skupiny "
        "podobně velkých obcí <code>peer_membership.csv</code> z analytického běhu bydlení. "
        "Za poslední tři společné úplné pozorované roky se u každé obce sečtou přistěhovalí, "
        "vystěhovalí a saldo stěhování a vydělí se součtem středních stavů obyvatel; výsledek "
        "se přepočte na 1 000 obyvatel. Medián se počítá z obecních měr, nikoli z podílu součtů. "
        "Obec sama se do srovnávací skupiny nezahrnuje. Zařazeny jsou jen obce s ověřenými, "
        "úplnými a územně srovnatelnými údaji za celé období; chybějící nebo odmítnuté údaje "
        "se nenahrazují nulou a obec se z daného výpočtu vyřadí.</p>"
    ]
    if peer_data.get("available"):
        derived_parts.append(
            f"<p>V tomto vydání jsou použity roky <strong>{peer_data['period_start']}–"
            f"{peer_data['period_end']}</strong> a zařazeno <strong>"
            f"{peer_data['included_municipalities']}</strong> obcí z pevné skupiny "
            f"{peer_data['fixed_cohort_municipalities']} obcí. Stejná odvozená data používají "
            "text, tabulka i export <a href=\"data/peer-migration-comparison.csv\">"
            "data/peer-migration-comparison.csv</a>.</p>"
        )
    else:
        derived_parts.append(
            "<p>Pro toto vydání není srovnání stěhování s podobně velkými obcemi k dispozici "
            "nebo doména bydlení není zahrnuta; chybějící hodnoty nedosazujeme.</p>"
        )
    if "spatial-capacity" in context.domains:
        derived_parts.append(
            "<p><strong>Statická kapacita a rozdíl vůči modelovému požadavku.</strong> "
            "Ukazatel <code>static_gross_capacity_minus_model_requirement_dwellings</code> "
            "v exportu <a href=\"data/capacity-scenarios.csv\">data/capacity-scenarios.csv</a> "
            "náleží ke statické kapacitě středního scénáře a modelovému požadavku za zbývající "
            "období; není to srovnání kapacity a požadavku za stejné období a nulový modelový "
            "požadavek neznamená nulovou poptávku po bytech.</p>"
        )
    body.append(_section(
        "Odvozené ukazatele",
        "".join(derived_parts),
        anchor="odvozene-ukazatele",
    ))
    # status legend
    legend_rows = [
        ["pozorováno / ověřeno", "zaznamenaný nebo ověřený údaj z validovaného zdroje"],
        ["vypočteno / odvozeno", "deterministicky vypočtený ukazatel z ověřených vstupů"],
        [
            "podmíněný scénář",
            "modelový výsledek za explicitních předpokladů, nikoli předpověď či pravděpodobnost",
        ],
        [
            "intervalová mez",
            "podmíněný interval nejistoty; není přesnou hodnotou ani pravděpodobnostním intervalem",
        ],
        [
            "nedostupné / odmítnuté",
            "hodnota není v publikačním rozsahu použita a zobrazuje se pomlčka, nikdy nula",
        ],
        ["kontextové srovnání", "popisný kontext vrstevníků, nikoli kauzální kontrola"],
        ["rekonstruovaný vstup", "modelově rekonstruovaný výchozí stav, nikoli přímé pozorování"],
    ]
    body.append(
        _section(
            "Význam stavů a datových druhů",
            table_html(
                "Legenda stavů",
                [("Stav", "text"), ("Význam", "text")],
                legend_rows,
            ),
        )
    )
    # limitations/unavailable
    if m.get("limitations"):
        block = _limitations_block(m.get("limitations"), "Omezení publikace")
        if block:
            body.append(_section("Hlavní omezení publikace", block))
    unavailable_html = _unavailable_table_html(context, limit=100, caption="Nedostupné oblasti vstupů")
    if unavailable_html:
        body.append(_section("Nedostupná data a části", unavailable_html))
    # sources and rights
    source_rows = _source_attribution_rows(context)
    if source_rows:
        body.append(
            _section(
                "Zdroje, autoři a podmínky užití",
                table_html(
                    "Použité zdroje a jejich podmínky",
                    [
                        ("Poskytovatel", "text"),
                        ("Zdroj", "text"),
                        ("Odkaz", "text"),
                        ("Licence / podmínky", "text"),
                    ],
                    source_rows[:120],
                )
                + "<p>Kompletní seznam zdrojů, jejich otisků a vazeb je v "
                '<a href="data/sources-public.json">registru zdrojů</a> a v '
                '<a href="distribution-inventory.json">inventáři distribuce</a>. '
                "Zdrojová data mají vlastní podmínky užití; software frameworku je "
                '<a href="LICENSES/AGPL-3.0-only.txt">AGPL-3.0-only</a>, původní metodika '
                'a dokumentace <a href="LICENSES/CC-BY-SA-4.0.txt">CC BY-SA 4.0</a>.</p>',
            )
        )
    body.append(
        _section(
            "Ověření publikace a strukturované podklady",
            "<p>Automatické ověření kontroluje ověření kompozičního vstupu, použitelnost "
            "podkladů, soulad číselných tvrzení s důkazy, vyloučení nedostupných nebo odmítnutých "
            "hodnot, omezení ročních scénářových řad na efektivní horizont, platnost mapových "
            "výstupů, místní odkazy a offline chování, izolaci privátních metadat a nezměněnost "
            "analytických vstupů. Výsledky jsou ve strojovém souboru "
            '<a href="publication-validation.json">publication-validation.json</a>.</p>'
            "<ul>"
            '<li><a href="evidence-public.json">evidence-public.json</a> – použité použitelné důkazní položky s identifikátory a zdrojovou stopou</li>'
            '<li><a href="claim-register.csv">claim-register.csv</a> – registr tvrzení, obrázků a tabulek s vazbou na důkazy</li>'
            '<li><a href="finding-register.csv">finding-register.csv</a> – mapování všech důkazních položek na veřejné místo nebo důvod vyloučení</li>'
            '<li><a href="data/integrated-indicators.csv">data/integrated-indicators.csv</a> – použité integrované ukazatele</li>'
            '<li><a href="data/scenario-linkage.csv">data/scenario-linkage.csv</a> – podmíněné propojení scénářů</li>'
            + (
                '<li><a href="data/peer-migration-comparison.csv">'
                "data/peer-migration-comparison.csv</a> – odvozené srovnání stěhování "
                "s podobně velkými obcemi (pravidlo, období, měrné hodnoty a mediány)</li>"
                if peer_data.get("available") else ""
            )
            + (
                f'<li><a href="{SCENARIO_SERIES_EXPORT}">Roční data scénářů (CSV)</a> '
                '– obyvatelstvo, obsazenost a výstavba, rozdíly příjmů ze sdílených daní '
                'podle dostupnosti ověřených vstupů</li>'
                if context.scenario_series else ""
            )
            + '<li><a href="distribution-inventory.json">distribution-inventory.json</a> – inventář distribuovaných komponent a práv</li>'
            '<li><a href="ATTRIBUTION.md">ATTRIBUTION.md</a> – podmínky užití a atribuce</li>'
            "</ul>",
            anchor="overeni",
        )
    )
    body.append(
        _section(
            "Distribuce, práva a zpřístupněná data",
            "<p>Tato publikace obsahuje pouze souhrnné a odvozené výstupy pro vybranou obec, "
            "kartografické prezentační výřezy ověřených vrstev, software a licenční texty. "
            "Nedistribuuje se surové národní archivy ani cache, surová data jiných obcí, "
            "privátní metadata spuštění, cesty v souborovém systému, osobní či vlastnické údaje "
            "ani nevyřešené komponenty s otevřenými právy.</p>"
            "<p>Úplný inventář distribuovaných komponent, jejich zdrojů, licenčních povinností "
            'a vyloučených komponent je v <a href="distribution-inventory.json">distribution-inventory.json</a> '
            'a shrnutí v <a href="ATTRIBUTION.md">ATTRIBUTION.md</a>.</p>',
        )
    )
    # AI disclosure / interpretation
    ai_text = _ai_disclosure_html(context)
    if context.ai_tools:
        ai_text += (
            "<p>Uvedené nástroje AI pro samostatnou interpretaci: "
            + html.escape(", ".join(context.ai_tools))
            + ". AI přispěla pouze k oddělenému interpretačnímu textu, který je výslovně "
            "označen; deterministické tabulky a čísla pocházejí z výpočtu.</p>"
        )
    interpretation_html = ""
    if context.interpretation_text is not None:
        downloads = {
            "interpretation.md",
            "evidence-public.json",
            "claim-register.csv",
            "finding-register.csv",
            "distribution-inventory.json",
            "publication-validation.json",
        }
        interpretation_html = (
            "<h2>Samostatná interpretace s využitím AI</h2>"
            "<p>Oddělený komentář dodaný uživatelem; nejde o deterministický výstup modelu "
            "ani o schválené stanovisko obce. Níže uvedený text je zpracován bezpečným "
            "převedením Markdownu bez aktivního HTML a skriptů.</p>"
            + narrative(context.interpretation_text, downloads)
            + '<p><a href="interpretation.md">Stáhnout samostatnou interpretaci (Markdown)</a></p>'
        )
    else:
        interpretation_html = (
            "<h2>Samostatná interpretace s využitím AI</h2>"
            "<p>K této publikaci nebyla dodána samostatná interpretace s využitím AI. "
            "Všechny zobrazené hodnoty a texty jsou deterministické výstupy publikace.</p>"
        )
    body.append(_section("Způsob vzniku, AI a ověření", ai_text + interpretation_html))
    body.append(
        _section(
            "Měření návštěvnosti",
            publication_analytics.disclosure_html(context.analytics),
            anchor="mereni-navstevnosti",
        )
    )
    return {
        "slug": slug,
        "title": "Zdroje, metodika a omezení",
        "body": "".join(body),
        "summary": "Metodika, zdroje, práva, AI disclosure, meze a ověření publikace.",
    }


SCENARIO_SERIES_EXPORT = "data/scenario-series.csv"


def _public_source_entries(context):
    """Return the source registry filtered to the publication scope."""

    migration = demography_migration_data(context)
    filter_migration_sources = migration.get("status") in {"present", "upstream_unavailable"}
    allowed_migration_sources = set()
    if migration.get("status") == "present":
        for row in (migration.get("coverage") or []) + (migration.get("flows") or []):
            source_id = row.get("source_id", "")
            if source_id:
                allowed_migration_sources.add(source_id)
    entries = {}
    for source_id, info in sorted((context.sources.get("sources") or {}).items()):
        if not isinstance(info, dict):
            continue
        if filter_migration_sources:
            names = {str(source_id)}
            for field in ("source_ids", "aliases"):
                values = info.get(field)
                if isinstance(values, list):
                    names.update(str(value) for value in values)
            mobility_annual = any(
                name.startswith("mobility_") and not name.startswith("mobility_timeinfo_")
                for name in names
            )
            if mobility_annual and not (names & allowed_migration_sources):
                continue
        entries[source_id] = info
    return entries


def _repository_url(context):
    release = getattr(context, "release", None) or {}
    return release.get("source_repository") or publication_release.SOURCE_REPOSITORY_URL


def _release_scope_note(context):
    release = getattr(context, "release", None)
    return (
        f"Vydání schválil(a) {html.escape(release['approved_by'])} dne "
        f"{publication_release.cz_date(release['approved_on'])}; odpovědný vydavatel: "
        f"{html.escape(release['publisher'])}. Schválení se týká znění a rozsahu vydání. "
        "Podmíněné scénáře tím nepřestávají být podmíněné a omezení uvedená na webu platí dál."
        + (
            ""
            if release.get("publisher_is_municipality")
            else " Nejde o oficiální dokument ani stanovisko obce."
        )
    )


def _ai_disclosure_html(context):
    """Plain-language account of AI work, deterministic calculation and verification."""
    release = getattr(context, "release", None)
    repository = publication_release.link(_repository_url(context), "veřejném repozitáři")
    parts = [
        "<p><strong>Jak se používá AI.</strong> Analytický a publikační program vznikl "
        "s využitím umělé inteligence (AI). Vlastník publikace rozhoduje o vydání. "
        "Případnou samostatnou interpretaci najdete označenou na webu.</p>",
        "<p><strong>Co je výpočet.</strong> Číselné výsledky počítá deterministický program z "
        "ověřených analytických běhů. Vhodnost zdrojů, definic a předpokladů vyžaduje "
        "samostatné posouzení.</p>",
        "<p><strong>Jak byly výsledky kontrolovány.</strong></p>"
        "<ul>"
        "<li>Registr tvrzení uvádí vazby na důkazy a zdrojové soubory. Při nesouladu "
        "ověřovaných hodnot se sestavení zastaví.</li>"
        "<li>U hodnot s omezeným pokrytím web uvádí dostupnost a omezení. Roční "
        "scénáře končí na zvoleném horizontu.</li>"
        "</ul>",
    ]
    statement = (release or {}).get("human_check_statement")
    if statement:
        parts.append(
            "<p><strong>Co zkontroloval člověk.</strong> " + html.escape(statement) + "</p>"
        )
    parts.append(
        "<p><strong>Co si můžete ověřit sami.</strong> "
        '<a href="claim-register.csv">Registr tvrzení</a> propojuje zveřejněné hodnoty '
        's podklady. Použité zdroje jsou v <a href="data/sources-public.json">'
        "seznamu zdrojů</a> a data ke stažení u jednotlivých tabulek. Zdrojový kód je "
        f"v {repository}; se stejnými vstupy dává stejné výsledky.</p>"
    )
    parts.append(
        "<p><strong>Úsudek AI.</strong> Případná samostatná interpretace AI není "
        "deterministický výpočet a opakovaným spuštěním ji nelze přesně zopakovat. Web "
        "neobsahuje strategická doporučení, hodnocení investiční proveditelnosti ani kauzální "
        "závěry nad rámec ověřených analytických výstupů.</p>"
    )
    if release:
        contact = release["correction_contact"]
        parts.append(
            f"<p><strong>Vydání.</strong> Odpovědný vydavatel: {html.escape(release['publisher'])}. "
            "Opravy a připomínky: "
            + publication_release.link(
                publication_release.contact_href(contact),
                publication_release.contact_label(contact),
            )
            + f". Vydání schválil(a) {html.escape(release['approved_by'])} dne "
            f"{publication_release.cz_date(release['approved_on'])}.</p>"
        )
    else:
        parts.append(
            "<p><strong>Stav.</strong> Tento kandidát zatím nebyl schválen vlastníkem k "
            "vydání; odpovědný vydavatel a kontakt pro opravy se doplní při schválení.</p>"
        )
    return "".join(parts)
