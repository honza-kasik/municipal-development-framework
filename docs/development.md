# Developing the framework

Rules for changing the framework's own code. For the list of modules and what each one
owns, see [architecture](architecture.md).

## One responsibility per module

Each module has one responsibility that fits in its opening docstring as a single
sentence. When a change needs an "and" in that sentence, it belongs in another module.

| Responsibility | Where it lives |
| --- | --- |
| Download, pin and parse a source | `cz/<domain>_sources.py`, `cz/<domain>_ingest.py` |
| Calculate from parsed data | the domain's calculation modules, free of file and network access |
| Order the steps of a run | the domain's `run`, which calls the steps and holds no calculation |
| Write, verify and reuse result files | `run_store.py` |
| Read and check the files of a finished run | `run_candidates.py`, `run_values.py` |
| Say what a domain means for the composition | `domains/<domain>.py`, see [domains](#domains) |
| Compare two domains with each other | `composition_checks/<topic>.py`, see [checks](#checks-between-domains) |
| Let a value through only with a usable status and evidence | `evidence_policy.py` |
| List statuses and decide which allow a value to be used | `status_rules.py` |
| Prepare a domain's data for the website | `<domain>_publication.py` |
| Read a gated value, add up, register or export it | `publication_values.py`; number, share and unit formats are in `publication_render.py` |
| Export the domains' data as public CSV files | `publication_exports.py` |
| Build one page | `publication_pages/<page>.py` selects the values, `templates/<page>.html` holds the text and HTML, see [templates](#page-templates) |
| Draw a chart | `chart_components.py` computes positions, `templates/charts.html` and `lvd.js` hold the markup, see [charts](charts.md) |

Imports go one way: pages and publication modules import calculation modules, which
import source modules. Code that two modules need moves to a third module that both
import.

## Size

A module, script or stylesheet has at most 800 lines and a function at most 80.
`tests/test_code_size.py` enforces both limits. Older code above them is recorded in
`tests/code_size_baseline.json` and may only shrink:

- Put new behaviour in a new or a smaller module and call it from the large one.
- When a change touches a long function, first extract the part you are changing, then
  change it.

After taking large code apart, run `python tests/test_code_size.py` to lower the recorded
sizes. Raising a size or adding an entry needs the maintainer's agreement, for example
for a long table of labels that is a module's only content.

`assets/styles.css` stays in one file. Later rules override earlier ones, so parts in the same
order would follow its history and not responsibilities. It may only shrink, and it has its own
rules, enforced by `tests/test_styles.py`:

- Write a colour only as a variable in `:root`. Use an existing one by its role, such as
  `--text-note`, `--line` or `--soft`. Add a variable only for a colour with a new meaning.
- Remove the rules of a class together with its last use.

## Functions and classes

Use a class when several functions pass the same group of values to each other, or when
data must stay consistent between calls. `PublicationContext` is an example. Name it
after the thing it represents and give it one responsibility. Use a frozen dataclass for
a record that is only read. Keep a calculation that depends only on its arguments as a
plain function.

## Domains

A domain answers the questions in `domains/base.py`: what it depends on, whether a run is
valid, what it covers, whether it fits the request, how to calculate it and what its main
values are. `composition.py` and `dependencies.py` ask the registry in `domains/__init__.py`.

- Add a domain as a class in `domains/` and a line in the registry. Do not add a branch that
  asks which domain it is.
- A check between two domains belongs to [`composition_checks/`](#checks-between-domains).
- A domain whose results are observed years extends `HistoricalDomain` in
  `domains/observed_years.py`, which compares the requested years with the covered ones.
- Domains with map outputs check their runs with `domains/spatial_runs.py`. Files that the caller
  gives to the calculation are compared by content with `domains/local_inputs.py`.
- The defaults in `base.py` describe an independent domain without options. Override only what
  differs.
- Modules in `domains/` do not import `composition.py`, `dependencies.py` or, when loaded, the
  calculation of a domain. A test checks it.

## Checks between domains

A check compares domains that were calculated separately, for example whether finance and
demography use the same population. It is one function in `composition_checks/`, in the module
of its topic. It receives `Inputs` and returns the result of `check()`, or `None` when the
domains that it compares are not selected.

- Add the function to `CHECKS` in `composition_checks/__init__.py`. The order there is the order
  in the results.
- Compare values year by year with `YearlyComparison`. It also keeps the years that could not be
  compared. A check that lists what does not agree gets its status from `verdict()`.
- A disagreement is a mismatch. Missing data or an optional input only limit the check.
- Checks do not import `composition.py`. Put what a value of one domain means in `domains/`.

## Steps of the composition

`composition.py` holds only the order of the steps and what identifies the result:

| Step | Module |
| --- | --- |
| Check the options of the caller | `composition_request.py` |
| Choose a finished run for each domain, or calculate a missing one | `composition_selection.py` |
| Compare the requested and the actual scope | `composition_scope.py` |
| Compare the runs and settle which values can be used | `composition_evaluation.py` |
| State the indicators, limitations and gaps of all domains | `composition_summary.py` |
| Write the files | `composition_outputs.py`, with fixed texts and columns in `composition_contract.py` |

- A new option is a field of `Arguments`. Add it to `identity()` when it can change the result, and
  to `invocation()` in any case.
- No step asks which domain it has. Facts about one domain are questions of `Domain`, for example
  `result_limitations`, `unavailable_areas()` and `summary_columns()`.
- After a failed composition no value may remain. A check whose detail holds values lists them in
  `composition_checks/withheld.py`.

## Sources and findings of the composition

`composition_sources.py` keeps every source file once and traces each result to its runs.
`composition_evidence.py` decides which findings can be used. Both ask the domain about what is
special to it:

- `source_records()` and `input_markers()` say how the run records its sources. Domains with map
  outputs share them in `domains/spatial_sources.py`.
- `exclusion()` says why a finding is outside the composition, for example beyond the target year.
- `source_row_status()` gives the status of the table row behind a finding. The composition
  follows the row when the finding states a better status.
- `complete_finding()` adds facts that only the domain knows.

## Scenarios and findings across domains

`composition_scenarios.py` puts the values of the domains for one demographic scenario in one
row. Each domain supplies its own columns with `scenario_columns()`. A new column also needs a
place in `LINKAGE_FIELDS`, which is the order in the exported table.

`composition_findings.py` holds what no single domain can state. Add a limit of interpretation
as a line in `BOUNDARIES`, and a check whose result is also a finding to `REPORTED_CHECKS`.

A value that holds only under the assumptions of a scenario goes through
`gate_scenario_value()`.

## Statuses

A status that several modules decide by is a member of a `StrEnum`, such as `Consumption` in
`status_rules.py`. Kinds that only one area needs, such as `PlanStatus`, are in
`domain_statuses.py`. A status used in one module only stays text. Compare and assign the member, never its text, so that a typo fails at once.

- Write below each member what the status means and how to treat a value that has it.
- Give each kind of status its own class. The same word can be a member of two kinds.
- Choose the kind by what the status describes: a missing value is `Value.UNAVAILABLE`, data that
  nobody has are `Coverage.UNAVAILABLE`, and a value that must not be shown is
  `Consumption.UNAVAILABLE`.
- A member is written to JSON and CSV files as its text.
- Before you add a kind, look for one that answers the same question. Write in both kinds where
  the boundary is: `Reconciliation` says whether one total equals the sum of its parts, `Check`
  whether a rule holds or two separate results agree.

`tests/test_status_constants.py` checks that shared statuses are not written as text and that every
status in a condition is written somewhere. Add a new general kind to its `KINDS`; kinds in
`domain_statuses.py` are found automatically.

## Reuse

Build from the bottom up. First find or write the general building block, such as a gated
value, its claim, a share or a table row, and then compose the page or the step of a run
from it. Cutting a long function into steps that only it calls meets the size limit, but
leaves nothing to reuse.

- Search for an existing function before writing a helper, a chart or a table. Extend the
  shared one when it nearly fits. Two copies of the same rule drift apart and can end as
  two different numbers on the website.
- A building block takes the values it needs as arguments and names no page or domain.
- A function that states something about one page stays in the module of that page.

## Page templates

Jinja2 templates in `templates/` hold the text and the HTML of the composed website. A page has
a template with the name of its module. Shared are the page frame (`base.html`, `frame.html`,
`page_intro.html`), notes and tables (`parts.html`), key figures (`key_figures.html`), scenario
cards (`scenario_cards.html`) and charts (`charts.html`, `explorer.html`).

- The page module returns values, table rows and the names of statement variants, and
  registers claims. It contains no HTML, which `tests/test_page_templates.py` checks. The
  template contains the text and the HTML.
- A template escapes every value, so pass plain text and do not escape it yourself. Use
  `Markup` only for HTML that another helper of the framework made, never for text from data.
- Import notes, sections and collapsed tables from `templates/parts.html`, and call `table` and
  `amount_chart`; do not repeat their HTML. Build the page with `domain_page`.
- A line break in a template only formats its source. Write a space that separates two tags,
  or that follows `{% endif %}` or `{% endfor %}` inside a sentence, on the same line.
- Dates, years and counts come from the page data, not from the text of the template.
- Where values exist for each year, show their course in a chart and all of them in a table below
  it. The first and the last year alone hide when a change happens. A summary of the last year can
  be added, but not as the only view.
- One word has one meaning for the reader. "Scénář" is how the number of residents develops;
  another assumption of a calculation is a "varianta".
- Do not show an outlook by one scenario alone. Check which assumption causes a visible turn, and
  show a scenario with another assumption next to it.
- The template may name a source only when the calculation always uses that one. Its edition,
  year and date, and every source that depends on the municipality, come from the page data.
- A name that the data do not define fails the build.

## Report templates

The text report of the composition is Markdown in `templates/report/`. `report.md` holds the order
and the common text, and `composition_report.py` prepares its values. A domain that the report
describes sets `in_report` and has a template with the name of the domain. The template reads the
main values as `h`; `report_facts()` adds what needs more than formatting.

- These templates do not escape values, because the result is Markdown. Put text that comes from
  a document outside the framework, such as a question about a regulation, through `text`.
- Write a paragraph on one line. A line break in the template is a line break in the report.
- A main value that a run does not have behaves like `None`, so one missing value cannot stop
  the whole composition. `number` writes it as a dash. A test checks that the domain knows
  every name that its template reads from `h`.

## Moving code

Keep a move separate from a change of behaviour, in its own commit. A move is done when:

- the moved definitions are identical to the originals,
- the affected domains, recalculated offline before and after, differ only in code
  hashes, fingerprints and timestamps,
- a full generated website differs only in its build digest and fingerprints.

## Tests

- Add a test for new behaviour, for a fixed bug, or for a part that no test could reach on its own
  before. A plain move needs no new test when a test already covers the behaviour.
- Test a module through what it offers to others. Call a private function only when the case cannot
  be reached otherwise, because such a test breaks with every move.
- When a new test covers everything that an old one does, delete the old one.
- `tests/files.py` reads and writes small files. `tests/page_checks.py` checks what every page must
  meet. Use them instead of a copy in the test.

## Before handing over a change

- `python -m ruff check src tests` and `python -m pytest` pass. The tests also report
  code that nothing uses and code over the size limits.
- A bug fix has a test that fails on the old code.
- A new or moved module is in the [architecture](architecture.md) table.
- Calculation changes are replayed as described in
  [Verify a change](architecture.md#verify-a-change).
