"""Editorial checks for reader-facing publication pages (issue #38).

The publication keeps a complete, machine-readable evidence layer (claim and finding
registers, ``evidence-public.json``, ``data-evidence`` attributes and collapsed
technical details). These checks make sure that layer does not leak into the text an
ordinary reader sees, that general statements are not repeated, that prominent caveat
boxes stay reserved for limitations that change how a section is read and that prose
uses rounded numbers (exact values belong in tables, tooltips and CSV).

All functions take page HTML and return a list of problem strings, so they can run on a
generated site and in unit tests alike.
"""

from __future__ import annotations

import html
import re
from collections import Counter

# Regions that are not reader prose: machine-oriented details, code, scripts and styles.
EXCLUDED_REGIONS = (
    r"<script\b.*?</script>",
    r"<style\b.*?</style>",
    r'<details class="(?:verification-details|technical-details)[^"]*".*?</details>',
    r"<code\b.*?</code>",
)
TABLE_REGION = r"<table\b.*?</table>"
# Per-item catalogue records (scenario, map layer cards) behave like table rows: their
# shared field wording is measured, but they are not prose for the repetition check.
RECORD_REGIONS = (r"<article\b.*?</article>",)
# Headings, disclosure labels and the page's own table of contents repeat titles by design.
LABEL_REGIONS = (
    r"<h[1-6]\b.*?</h[1-6]>",
    r"<summary\b.*?</summary>",
    r'<nav id="obsah-stranky".*?</nav>',
    r'<p class="source-line".*?</p>',
)
FIGURE_REGION = r"<figure\b.*?</figure>"
BLOCK_TAGS = (
    r"</?(?:p|li|dd|dt|h[1-6]|figcaption|caption|summary|aside|div|section|article|td|th|tr"
    r"|ul|ol|dl|nav|header|footer|main|br)\b[^>]*>"
)

INTERNAL_IDENTIFIER_PATTERNS = (
    # Namespaced evidence IDs such as finance:FIN-REVENUE-2025.
    re.compile(r"\b[a-z][a-z-]*:[A-Z][A-Z0-9]*-[A-Z0-9][A-Z0-9_-]*"),
    # Bare finding IDs such as FISCAL-DEMOGRAPHIC-CUMULATIVE-recent.
    re.compile(
        r"\b(?:FIN|FISCAL|RUD|AGE|HOUSING|SPATIAL|DEMO|DEMOGRAPHY|CAPACITY|PLANNING|MIG|"
        r"CROSS)-[A-Z][A-Z0-9_-]*"
    ),
    # Legal regime codes such as rud-145-2026.
    re.compile(r"\brud-\d{2,4}-\d{4}\b"),
)
INTERNAL_TERMS = re.compile(r"\b(?:findings?|admitted|baseline|proxy|fingerprint)\b", re.I)

# Explicit, documented exceptions: (page file name, exact matched text) -> reason.
READER_TEXT_ALLOWLIST: dict[tuple[str, str], str] = {}

MIN_REPEATED_SENTENCE_CHARS = 40
# Czech abbreviations that end with a full stop but do not end a sentence.
ABBREVIATION_END = re.compile(
    r"(?:\b(?:mil|mld|tis|č|Sb|tzv|např|resp|tj|zejm|odst|písm|obr|tab|str|ca|cca)|\d)\.$"
)
MAX_CAVEATS_PER_SECTION = 1
MAX_CAVEATS_PER_PAGE = 4
# 1 000 000 and larger written with digit grouping, e.g. "512 275 995".
UNROUNDED_NUMBER = re.compile(r"(?<![\d,])\d{1,3}(?:[ \u00a0\u202f]\d{3}){2,}(?![\d])")


def _strip(pattern, text):
    return re.sub(pattern, " ", text, flags=re.DOTALL | re.IGNORECASE)


def _main(page_html):
    match = re.search(r"<main\b.*?</main>", page_html, flags=re.DOTALL)
    return match.group(0) if match else page_html


def _reader_region(
    page_html, *, drop_tables=False, drop_figures=False, drop_records=False, drop_labels=False
):
    text = _main(page_html)
    for pattern in EXCLUDED_REGIONS:
        text = _strip(pattern, text)
    if drop_tables:
        text = _strip(TABLE_REGION, text)
    if drop_records:
        for pattern in RECORD_REGIONS:
            text = _strip(pattern, text)
    if drop_labels:
        for pattern in LABEL_REGIONS:
            text = _strip(pattern, text)
    if drop_figures:
        text = _strip(FIGURE_REGION, text)
    return text


def _blocks(region):
    marked = re.sub(BLOCK_TAGS, "\n", region, flags=re.IGNORECASE)
    plain = html.unescape(re.sub(r"<[^>]+>", " ", marked))
    for line in plain.split("\n"):
        line = re.sub(r"\s+", " ", line).strip()
        if line:
            yield line


def visible_reader_text(page_html):
    """Reader-visible text of the main content, without technical details or code."""
    return " ".join(_blocks(_reader_region(page_html)))


def _sentences(block):
    """Statements ending in punctuation; per-block source attributions are exempt."""
    if block.startswith("Zdroj:"):
        return
    merged = []
    for part in re.split(r"(?<=[.!?])\s+(?=[A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ„])", block):
        if merged and ABBREVIATION_END.search(merged[-1]):
            merged[-1] = f"{merged[-1]} {part}"
        else:
            merged.append(part)
    for part in merged:
        part = part.strip()
        if len(part) >= MIN_REPEATED_SENTENCE_CHARS and part[-1] in ".!?":
            yield part


def _prose_sentences(page_html):
    region = _reader_region(page_html, drop_tables=True, drop_records=True, drop_labels=True)
    for block in _blocks(region):
        yield from _sentences(block)


def internal_identifier_problems(page_name, page_html):
    text = visible_reader_text(page_html)
    problems = []
    for pattern in (*INTERNAL_IDENTIFIER_PATTERNS, INTERNAL_TERMS):
        for match in pattern.finditer(text):
            found = match.group(0)
            if (page_name, found) in READER_TEXT_ALLOWLIST:
                continue
            context = text[max(0, match.start() - 50) : match.end() + 30]
            problems.append(f"{page_name}: internal term {found!r} in reader text: …{context}…")
    return problems


def repeated_sentence_problems(page_name, page_html):
    """General statements belong once per page; table cells are exempt (tables repeat
    labels by design)."""
    counts = Counter(_prose_sentences(page_html))
    return [
        f"{page_name}: sentence repeated {count}×: {sentence[:120]}"
        for sentence, count in sorted(counts.items())
        if count > 1
    ]


def caveat_budget_problems(page_name, page_html):
    main = _reader_region(page_html)
    problems = []
    total = len(re.findall(r'<aside class="caveat\b', main))
    if total > MAX_CAVEATS_PER_PAGE:
        problems.append(
            f"{page_name}: {total} caveat boxes on the page (max {MAX_CAVEATS_PER_PAGE})"
        )
    for chunk in re.split(r"(?=<section\b)", main):
        count = len(re.findall(r'<aside class="caveat\b', chunk))
        if count > MAX_CAVEATS_PER_SECTION:
            heading = re.search(r"<h[12][^>]*>(.*?)</h[12]>", chunk, flags=re.DOTALL)
            title = re.sub(r"<[^>]+>", "", heading.group(1)) if heading else "(úvod stránky)"
            problems.append(
                f"{page_name}: {count} caveat boxes in section {title.strip()!r} "
                f"(max {MAX_CAVEATS_PER_SECTION})"
            )
    return problems


def prose_number_problems(page_name, page_html):
    """Prose and caveat text use rounded values; tables, figures and tooltips stay exact."""
    region = _reader_region(page_html, drop_tables=True, drop_figures=True)
    problems = []
    for paragraph in re.findall(r"<(p|li|dd)\b[^>]*>(.*?)</\1>", region, flags=re.DOTALL):
        text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", paragraph[1])))
        for match in UNROUNDED_NUMBER.finditer(text):
            context = text[max(0, match.start() - 40) : match.end() + 20]
            problems.append(f"{page_name}: unrounded number in prose: …{context}…")
    return problems


MAX_VISIBLE_WORDS = 2500
CLOSED_DETAILS = re.compile(r"<details(?![^>]*\bopen\b)[^>]*>(.*?)</details>", re.DOTALL)


HIDDEN_START = re.compile(r"<([a-zA-Z][a-zA-Z0-9]*)\b[^>]*\shidden(?:[\s=>/][^>]*)?>")


def _without_hidden(page_html):
    """Drop elements carrying the ``hidden`` attribute, with their nested content."""
    text = page_html
    position = 0
    while True:
        match = HIDDEN_START.search(text, position)
        if not match:
            return text
        tag = match.group(1).lower()
        tags = re.compile(rf"<(/?){tag}\b[^>]*>", flags=re.IGNORECASE)
        depth = 0
        end = None
        for item in tags.finditer(text, match.start()):
            depth += -1 if item.group(1) else 1
            if depth == 0:
                end = item.end()
                break
        if end is None:
            return text
        text = text[: match.start()] + text[end:]
        position = match.start()


def _without_collapsed(page_html):
    """Page HTML as first rendered: hidden elements are not shown, closed disclosures
    show only their summary and chart drawings (SVG) carry labels, not reading text."""
    text = re.sub(r"<svg\b.*?</svg>", "", page_html, flags=re.DOTALL)
    text = _without_hidden(text)
    while True:
        match = CLOSED_DETAILS.search(text)
        if not match:
            return text
        summary = re.search(r"<summary\b.*?</summary>", match.group(1), flags=re.DOTALL)
        text = (
            text[: match.start()]
            + "<span>"
            + (summary.group(0) if summary else "")
            + "</span>"
            + text[match.end() :]
        )


def visible_word_count(page_html):
    return len(visible_reader_text(_without_collapsed(page_html)).split())


def word_budget_problems(page_name, page_html, limit=MAX_VISIBLE_WORDS):
    count = visible_word_count(page_html)
    if count > limit:
        return [f"{page_name}: {count} visible words (max {limit}); collapse or move detail"]
    return []


YEAR_HEADERS = {"Rok", "Horizont", "První rok", "Poslední rok", "Výchozí rok", "Cílový rok"}
EMPTY_TABLE_CELLS = {"", "—"}


def _plain(fragment):
    return html.unescape(re.sub(r"<[^>]+>", "", fragment)).strip()


def table_problems(page_name, page_html):
    """Tables carry no all-empty status/unit columns, no digit-grouped years and no half-open
    ranges rendered as "85–—" (issue #38)."""
    problems = []
    for table in re.findall(r"<table\b.*?</table>", page_html, flags=re.DOTALL):
        found = re.search(r"<caption>(.*?)</caption>", table, flags=re.DOTALL)
        caption = _plain(found.group(1))[:60] if found else ""
        heads = [
            _plain(cell)
            for cell in re.findall(r'<th scope="col"[^>]*>(.*?)</th>', table, flags=re.DOTALL)
        ]
        body = re.search(r"<tbody>(.*?)</tbody>", table, flags=re.DOTALL)
        rows = [
            [_plain(cell) for cell in re.findall(r"<t[hd]\b[^>]*>(.*?)</t[hd]>", row, re.DOTALL)]
            for row in re.findall(r"<tr>(.*?)</tr>", body.group(1) if body else "", re.DOTALL)
        ]
        rows = [row for row in rows if len(row) == len(heads)]
        for index, head in enumerate(heads):
            values = [row[index] for row in rows]
            descriptive = head.startswith("Stav") or head in {"Jednotka", "Poznámka"}
            if (
                index
                and descriptive
                and len(values) > 1
                and all(value in EMPTY_TABLE_CELLS for value in values)
            ):
                problems.append(f"{page_name}: empty column '{head}' in table '{caption}'")
            if head in YEAR_HEADERS and any(
                re.fullmatch(r"\d[\s\u00a0]\d{3}", value) for value in values
            ):
                problems.append(f"{page_name}: grouped year in column '{head}' of '{caption}'")
        if any(re.search(r"–\s*—|—\s*–", cell) for row in rows for cell in row):
            problems.append(f"{page_name}: half-open range shown with a dash in '{caption}'")
    return problems


def page_readability_problems(page_name, page_html, *, method_page=False):
    """All editorial problems for one page. The methodology page is the technical
    layer and may show identifiers, exact values and repeated catalogue wording."""
    if method_page:
        return caveat_budget_problems(page_name, page_html) + table_problems(
            page_name, page_html
        )
    return (
        table_problems(page_name, page_html)
        + word_budget_problems(page_name, page_html)
        + internal_identifier_problems(page_name, page_html)
        + repeated_sentence_problems(page_name, page_html)
        + caveat_budget_problems(page_name, page_html)
        + prose_number_problems(page_name, page_html)
    )


def page_metrics(page_html):
    """Reader-facing metrics used for before/after reports."""
    text = visible_reader_text(page_html)
    repeated = Counter(_prose_sentences(page_html))
    record_repeated = Counter(
        sentence
        for block in _blocks(_reader_region(page_html, drop_tables=True, drop_labels=True))
        for sentence in _sentences(block)
    )
    return {
        "words": len(text.split()),
        "visible_words": visible_word_count(page_html),
        "caveats": len(re.findall(r'<aside class="caveat\b', _main(page_html))),
        "repeated_sentences": sum(count - 1 for count in repeated.values() if count > 1),
        "repeated_incl_cards": sum(
            count - 1 for count in record_repeated.values() if count > 1
        ),
        "internal_identifiers": sum(
            len(pattern.findall(text)) for pattern in INTERNAL_IDENTIFIER_PATTERNS
        ),
        "internal_terms": len(INTERNAL_TERMS.findall(text)),
        "scroll_hints": page_html.count('<p class="table-hint">'),
        "unrounded_prose_numbers": len(prose_number_problems("", page_html)),
    }
