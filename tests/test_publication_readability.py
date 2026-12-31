"""Editorial rules for reader-facing publication pages (issue #38)."""

# ruff: noqa: E501

from types import SimpleNamespace

from municipal_framework import publication_common
from municipal_framework import publication_composition as pc
from municipal_framework.fiscal_sensitivity import assumption_label, regime_label_cs
from municipal_framework.page_templates import part
from municipal_framework.publication_pages import finance as page_finance
from municipal_framework.publication_pages import maps as page_maps
from municipal_framework.publication_readability import (
    caveat_budget_problems,
    internal_identifier_problems,
    page_readability_problems,
    prose_number_problems,
    repeated_sentence_problems,
    table_problems,
    visible_word_count,
    word_budget_problems,
)
from municipal_framework.publication_render import cz_compact

NBSP = "\u00a0"


def page(main):
    return f"<html><body><nav>Menu</nav><main>{main}</main></body></html>"


CLEAN = page(
    "<h1>Finance</h1>"
    '<section class="finding"><h2>Příjmy</h2>'
    "<p>V roce 2025 obec přijala 484 mil. Kč a vydala 512 mil. Kč.</p>"
    '<aside class="caveat"><p><strong>Důležité omezení</strong> Částky jsou nominální.</p></aside>'
    "<table><tr><td>484 218 173</td></tr><tr><td>484 218 173</td></tr></table>"
    '<p class="source-line" data-evidence="finance:FIN-REVENUE-2025">Zdroj: MONITOR</p>'
    '<details class="verification-details"><summary>Technické</summary>'
    "<p>finance:FIN-REVENUE-2025 rud-145-2026 baseline</p></details>"
    "</section>"
)


def test_clean_page_passes_all_checks():
    assert page_readability_problems("finance.html", CLEAN) == []


def test_internal_identifiers_and_terms_fail_outside_technical_details():
    html_text = page(
        "<p>Hodnota finance:FIN-REVENUE-2025 platí.</p>"
        "<p>Režim rud-301-2025 držený konstantně.</p>"
        "<p>Školní počet držen na výchozí hodnotě (baseline) jako proxy.</p>"
        "<p>FISCAL-DEMOGRAPHIC-CUMULATIVE-recent</p>"
    )
    problems = " ".join(internal_identifier_problems("x.html", html_text))
    for fragment in ("finance:FIN-REVENUE-2025", "rud-301-2025", "baseline", "proxy", "FISCAL-"):
        assert fragment in problems


def test_identifiers_in_code_and_technical_details_are_allowed():
    html_text = page(
        '<details class="technical-details"><summary>Technické údaje</summary>'
        "<p>Identifikátor: <code>recent</code> rud-145-2026</p></details>"
        "<p>Kód <code>FIN-REVENUE-2025</code>.</p>"
    )
    assert internal_identifier_problems("x.html", html_text) == []


def test_repeated_sentence_fails_but_tables_cards_headings_and_sources_do_not():
    sentence = "Pomlčka znamená nedostupnou hodnotu, nikoli nulu, v celé tabulce."
    assert repeated_sentence_problems("x.html", page(f"<p>{sentence}</p><p>{sentence}</p>"))
    exempt = page(
        '<nav id="obsah-stranky"><ol><li>Jak se může změnit věkové složení obyvatel?</li></ol></nav>'
        "<h2>Jak se může změnit věkové složení obyvatel?</h2>"
        f"<table><tr><td>{sentence}</td></tr><tr><td>{sentence}</td></tr></table>"
        f"<article><p>{sentence}</p></article><article><p>{sentence}</p></article>"
        '<p class="source-line" data-evidence="a">Zdroj: ČSÚ · jak jsme počítali a ověřovali.</p>'
        '<p class="source-line" data-evidence="b">Zdroj: ČSÚ · jak jsme počítali a ověřovali.</p>'
    )
    assert repeated_sentence_problems("x.html", exempt) == []


def test_abbreviations_do_not_split_sentences():
    text = page(
        "<p>Varianta A by znamenala rozdíl −225 mil. Kč proti základnímu scénáři s nulovým růstem.</p>"
        "<p>Varianta B by znamenala rozdíl +246 mil. Kč proti základnímu scénáři s nulovým růstem.</p>"
    )
    assert repeated_sentence_problems("x.html", text) == []


def test_caveat_budget_per_section_and_page():
    two = '<aside class="caveat"><p>A</p></aside><aside class="caveat"><p>B</p></aside>'
    assert caveat_budget_problems("x.html", page(f'<section class="finding"><h2>S</h2>{two}</section>'))
    many = "".join(
        f'<section class="finding"><h2>S{i}</h2><aside class="caveat"><p>A</p></aside></section>'
        for i in range(5)
    )
    assert caveat_budget_problems("x.html", page(many))
    notes = (
        '<section class="finding"><h2>S</h2><aside class="caveat"><p>A</p></aside>'
        '<p class="method-note">Cenový index…</p>'
        '<p class="unavailable-note"><strong>Nedostupné:</strong> Řada chybí.</p></section>'
    )
    assert caveat_budget_problems("x.html", page(notes)) == []


def test_unrounded_numbers_fail_in_prose_but_not_in_tables_or_figures():
    assert prose_number_problems("x.html", page("<p>Příjmy byly 484 218 173 Kč.</p>"))
    assert prose_number_problems("x.html", page("<li>Výdaje 512\u00a0275\u00a0995 Kč</li>"))
    allowed = page(
        "<p>Obec má 9 448 obyvatel a rozlohu 4 640 ha; příjmy 484 mil. Kč.</p>"
        "<table><tr><td>484 218 173</td></tr></table>"
        "<figure><p>−224 685 153 Kč</p></figure>"
    )
    assert prose_number_problems("x.html", allowed) == []


def test_method_page_only_checks_caveat_budget():
    html_text = page("<p>finance:FIN-REVENUE-2025 484 218 173 Kč</p>")
    assert page_readability_problems("m.html", html_text, method_page=True) == []


def test_cz_compact_boundaries():
    assert cz_compact(None) == "—"
    assert cz_compact(0, money=True) == "0"
    assert cz_compact(999, money=True) == "999"
    assert cz_compact(12_345, money=True) == f"12,3{NBSP}tis."
    assert cz_compact(999_999, money=True) == f"1{NBSP}mil."
    assert cz_compact(1_000_000, money=True) == f"1{NBSP}mil."
    assert cz_compact(512_275_994.77, money=True) == f"512{NBSP}mil."
    assert cz_compact(1_500_000_000, money=True) == f"1,5{NBSP}mld."
    assert cz_compact(-224_685_153, money=True, signed=True) == f"−225{NBSP}mil."
    assert cz_compact(246_290_867, money=True, signed=True) == f"+246{NBSP}mil."
    # Counts stay exact below a million.
    assert cz_compact(9_448) == f"9{NBSP}448"


def test_area_and_price_index_reader_labels():
    assert publication_common._area_cs(46_397_364) == f"4{NBSP}640{NBSP}ha"
    assert publication_common._area_cs(950) == f"950{NBSP}m²"
    assert publication_common._area_cs(None) == "—"
    label = page_finance._price_index_cs("ČSÚ CEN0101H annual average consumer price inflation (6134J06)")
    assert "index spotřebitelských cen" in label and "annual" not in label


def test_regime_labels_replace_codes():
    assert regime_label_cs("rud-145-2026") == "pravidla RUD podle vyhlášky č. 145/2026 Sb."
    label = assumption_label("hold_rud-301-2025_coefficients_and_rates_constant", "legislation")
    assert "vyhlášky č. 301/2025 Sb." in label and "rud-301" not in label
    assert "baseline" not in assumption_label("constant_baseline_school_count", "school_criterion")


def test_reader_terms_replace_upstream_working_terms():
    text = publication_common._reader_terms(
        "Zaměstnanost je držena na baseline počtu zaměstnanců; školní kritérium je "
        "škálováno proxy podílem populace; jde o proxy za počet žáků."
    )
    assert "baseline" not in text and "proxy" not in text
    assert "na výchozím počtu" in text


def test_reader_cleanup_dedupes_keyed_blocks_hints_and_identical_paragraphs():
    long_text = "Zobrazen je doložený mezisoučet za roky, které zdroj pro danou obec uvádí."
    body = (
        publication_common._caveat_box("Obecná výhrada.", key="general")
        + publication_common._caveat_box("Obecná výhrada.", key="general")
        + '<p class="table-hint">Širší tabulku lze posouvat.</p><div class="table-wrap">x</div>'
        + '<p class="table-hint">Širší tabulku lze posouvat.</p><div class="table-wrap wide-wrap">y</div>'
        + '<p class="table-hint">Širší tabulku lze posouvat.</p><div class="table-wrap wide-wrap">z</div>'
        + f"<p>{long_text}</p><p>{long_text}</p>"
        + f"<article><p>{long_text}</p></article>"
    )
    context = SimpleNamespace(all_findings={}, _public_source_entries_cache={})
    cleaned = pc.without_repetition(pc._fill_source_lines(context, body))
    assert cleaned.count('data-text-key="general"') == 1
    assert cleaned.count('<p class="table-hint">') == 1
    # The kept hint is the one before the first wide (actually scrollable) table.
    assert '<p class="table-hint">Širší tabulku lze posouvat.</p><div class="table-wrap wide-wrap">y' in cleaned
    # One prose copy plus the self-contained card copy remain.
    assert cleaned.count(long_text) == 2


def test_evidence_note_is_one_quiet_source_line_with_machine_readable_ids():
    note = publication_common._evidence_note(["finance:FIN-REVENUE-2025", "finance:FIN-EXPENDITURE-2025"])
    assert note.startswith('<p class="source-line" data-evidence="')
    assert "finance:FIN-EXPENDITURE-2025 finance:FIN-REVENUE-2025" in note
    assert "Ověření zdrojů" not in note
    context = SimpleNamespace(
        all_findings={
            "finance:FIN-REVENUE-2025": {"resolved_source_ids": ["monitor_finm_2025"]},
            "finance:FIN-EXPENDITURE-2025": {"source_ids": ["csu_population"]},
        },
        _public_source_entries_cache={
            "monitor_finm_2025": {
                "provider": "Ministry of Finance of the Czech Republic - MONITOR Státní pokladny"
            },
            "csu_population": {"provider": "Czech Statistical Office"},
        },
    )
    filled = pc._fill_source_lines(context, note)
    assert "Zdroj: ČSÚ, MONITOR Státní pokladny (MF ČR) · " in filled
    assert publication_common.SOURCE_LINE_PLACEHOLDER not in filled
    unknown = pc._fill_source_lines(
        SimpleNamespace(all_findings={}, _public_source_entries_cache={}), note
    )
    assert "Zdroj: ověřené výstupy frameworku · " in unknown


def test_scenario_cards_state_shared_values_once_with_exceptions():
    def entry(identifier, label, fertility):
        return {
            "id": identifier,
            "label": label,
            "family": "demografický scénář",
            "purpose_cs": "Účel.",
            "reference_cs": "Srovnává se s referenčním scénářem.",
            "opening_cs": "Výchozí stav 2025.",
            "opening_reference_cs": "",
            "migration_cs": "Migrace.",
            "migration_origins_cs": "",
            "fertility_cs": fertility,
            "mortality_cs": "Úmrtnost 2021–2025.",
            "age_structure_cs": "Rekonstrukce.",
            "result_cs": f"Výsledek {label}.",
        }

    catalogue = publication_common.scenario_cards(
        [
            entry("a", "A", "Plodnost 2021–2025."),
            entry("b", "B", "Plodnost 2021–2025."),
            entry("c", "C", "Kratší kalibrace plodnosti."),
        ]
    )
    cards = part("scenario_cards", catalogue, source="scenario_cards.html")
    assert cards.count("Úmrtnost 2021–2025.") == 1
    assert cards.count("Plodnost 2021–2025.") == 1
    assert "Neplatí pro: „C“ (uvedeno u scénáře)." in cards
    assert cards.count("Kratší kalibrace plodnosti.") == 1
    assert "Výsledek A." in cards and "Výsledek C." in cards


def test_map_card_text_moves_general_statements_out_and_keeps_legal_status():
    text, legal = page_maps._map_card_text(
        "Ověřená vrstva omezení převzatá z ověřeného běhu. Význam pokrytí: úplný registr. "
        "Chybějící nebo částečná vrstva není ověřenou nepřítomností omezení. "
        "Vizuální překryv v mapě je orientační a není rozhodnutím o stavebním povolení; "
        "právní závěry a způsobilost k výstavbě vycházejí z ověřených podkladů. "
        "Právní stav podle ověřených dat: právně závazné."
    )
    assert text == "Význam pokrytí: úplný registr."
    assert legal == "právně závazné"


# --- step 2: template, navigation and tables -------------------------------------------


def _context(slugs):
    labels = {slug: slug for slug in slugs}
    return SimpleNamespace(page_specs=[(slug, labels[slug]) for slug in slugs])


ALL_PAGES = [
    "index", "obyvatelstvo", "finance", "rud", "fiskalni-scenare", "bydleni",
    "potreba-bydleni", "uzemi", "uzemni-plany", "kapacita", "souvislosti", "mapy",
    "zdroje-metodika-a-omezeni",
]


def test_topic_navigation_has_seven_reader_topics_and_a_subnav_for_the_current_topic():
    nav = pc._topic_navigation_html(_context(ALL_PAGES), "rud")
    primary = nav.split('<nav class="subnav"')[0]
    assert primary.count("<li>") == 7
    # The map is a topic of its own, reachable from every page.
    assert '<a href="mapy.html">Mapa</a>' in primary
    assert '<a href="finance.html" aria-current="true">Peníze obce</a>' in primary
    assert 'aria-label="Stránky v tématu Peníze obce"' in nav
    assert '<a href="rud.html" aria-current="page">Podíl na sdílených daních</a>' in nav
    # Every published page stays reachable from the navigation of its own topic.
    for slug in ALL_PAGES:
        assert f'href="{slug}.html"' in pc._topic_navigation_html(_context(ALL_PAGES), slug)


def test_topic_navigation_skips_missing_pages_and_single_page_topics_have_no_subnav():
    slugs = ["index", "obyvatelstvo", "zdroje-metodika-a-omezeni"]
    nav = pc._topic_navigation_html(_context(slugs), "obyvatelstvo")
    assert nav.count("<li>") == 3
    assert "subnav" not in nav
    assert "Peníze obce" not in nav


def test_page_heading_is_a_reader_question_with_topic_eyebrow():
    body = pc._page_heading(_context(ALL_PAGES), "finance", "<h1>Finance</h1><p>x</p>")
    assert '<p class="page-eyebrow">Peníze obce · Hospodaření obce</p>' in body
    assert "<h1>Jak obec hospodaří?</h1>" in body


def test_single_intro_merges_lead_plain_answer_and_scope():
    body = (
        '<h1>Finance</h1><p class="lead">Technický popis domény.</p>'
        '<p class="scope-note">Období: 2011–2025.</p><div class="kpi-grid"></div>'
    )
    merged = pc._with_plain_intro(body, "finance")
    assert merged.count('class="page-intro plain-intro"') == 1
    assert "Technický popis domény" not in merged
    assert "Srozumitelně" not in merged
    # The opening question became the H1 and is not repeated in the intro.
    assert "Kolik peněz obec přijala" not in merged
    intro = merged.split('<div class="page-intro plain-intro">')[1].split("</div>")[0]
    assert '<p class="scope-note">Období: 2011–2025.</p>' in intro


def test_contents_list_only_for_pages_with_more_than_three_sections():
    def sections(count):
        return "<h1>T</h1>" + "".join(
            f'<section class="finding"><h2>S{i}</h2></section>' for i in range(count)
        )

    assert "obsah-stranky" not in pc._page_contents(sections(3))
    assert 'id="kapitola-s0"' in pc._page_contents(sections(3))
    assert "obsah-stranky" in pc._page_contents(sections(4))


def test_reader_table_normalizes_years_units_and_constant_columns_without_losing_values():
    table = publication_common.table_html(
        "Scénáře",
        [("Scénář", "text"), ("Horizont", "num"), ("Hodnota", "num"), ("Jednotka", "text"),
         ("Přesné", "num"), ("Stav", "text")],
        [
            ["A", f"2{NBSP}040", "1 000", "CZK", "—", "podmíněný odhad"],
            ["B", f"2{NBSP}040", "2 000", "CZK", "—", "podmíněný odhad"],
        ],
    )
    assert ">2040<" in table and f"2{NBSP}040" not in table
    assert ">Kč<" in table and "CZK" not in table
    # A data column of dashes stays: it states that the values are unavailable.
    assert "Přesné" in table
    assert ">Stav<" not in table and "(stav všech hodnot: podmíněný odhad)" in table
    assert "1 000" in table and "2 000" in table
    quiet = publication_common.table_html("T", [("A", "text"), ("Stav", "text")], [["x", "ověřeno"], ["y", "ověřeno"]])
    assert "Stav" not in quiet and "ověřeno" not in quiet
    single = publication_common.table_html("T", [("A", "text"), ("Výnos", "num")], [["x", "—"]])
    assert "Výnos" in single


def test_half_open_ranges_are_written_in_words():
    assert publication_common._range_cs("85", "—") == "alespoň 85"
    assert publication_common._range_cs("—", "90") == "nejvýše 90"
    assert publication_common._range_cs("85", "90") == "85–90"
    assert publication_common._range_cs("—", "—") == "—"


def test_table_check_fails_on_seeded_violations():
    def table(heads, rows):
        head = "".join(f'<th scope="col">{h}</th>' for h in heads)
        body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
        return page(f"<table><caption>T</caption><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>")

    assert table_problems("x.html", table(["A", "Stav"], [["1", "—"], ["2", "—"]]))
    assert table_problems("x.html", table(["Rok", "B"], [[f"2{NBSP}040", "1"]]))
    assert table_problems("x.html", table(["A", "Meze"], [["1", "85–—"]]))
    assert table_problems("x.html", table(["A", "B"], [["1", "—"]])) == []
    assert table_problems("x.html", table(["A", "Senioři 65+"], [["1", "—"], ["2", "—"]])) == []
    assert table_problems("x.html", table(["Rok", "Meze"], [["2040", "alespoň 85"]])) == []


def test_budget_bar_annotations_are_rounded_in_money_charts():
    chart = publication_common._value_bars("T", "Kč", [("Příjmy", 396_544_109, None, None, "validated", "")])
    assert f"397{NBSP}mil." in chart and "396 544 109" not in chart


# --- step 3: page length ---------------------------------------------------------------


def test_word_budget_counts_only_what_is_visible_on_first_render():
    words = " ".join(["slovo"] * 2400)
    collapsed = " ".join(["detail"] * 5000)
    html_text = page(
        f"<p>{words}</p>"
        f'<details class="exact-values"><summary>Zobrazit přesné hodnoty</summary><p>{collapsed}</p></details>'
        f'<svg><text>{collapsed}</text></svg>'
    )
    assert visible_word_count(html_text) == 2400 + 3
    assert word_budget_problems("x.html", html_text) == []
    opened = html_text.replace('<details class="exact-values">', '<details class="exact-values" open>')
    assert word_budget_problems("x.html", opened)
    assert word_budget_problems("x.html", page(f"<p>{words} {words}</p>"))


def test_method_page_is_exempt_from_word_budget():
    long_page = page("<p>" + " ".join(["slovo"] * 6000) + "</p>")
    assert page_readability_problems("m.html", long_page, method_page=True) == []
    assert page_readability_problems("x.html", long_page)


def test_exact_values_disclosure_keeps_the_whole_table_without_script():
    table = publication_common.table_html("Roky", [("Rok", "num"), ("Hodnota", "num")], [["2026", "1"], ["2027", "2"]])
    wrapped = publication_common._exact_values(table)
    assert wrapped.startswith('<details class="exact-values"><summary>Zobrazit přesné roční hodnoty</summary>')
    assert table in wrapped and "<script" not in wrapped


def test_missing_coverage_years_are_written_as_ranges():
    from municipal_framework.migration_publication import peer_coverage_text

    statuses = {year: "unavailable" for year in range(2011, 2021)}
    statuses.update({2021: "observed", 2022: "observed", 2024: "unavailable"})
    text = peer_coverage_text([2021, 2022], list(range(2011, 2025)), statuses)
    assert "2011–2020 nedostupné" in text
    assert "2023 neznámý" in text and "2024 nedostupné" in text
    assert "2012 nedostupné" not in text


def test_hidden_elements_do_not_count_as_visible_words():
    hidden = " ".join(["skryto"] * 5000)
    html_text = page(
        f'<p>viditelné</p><div class="fx-year" hidden><div><p>{hidden}</p></div></div><p>konec</p>'
    )
    assert visible_word_count(html_text) == 2
    assert word_budget_problems("x.html", html_text) == []
