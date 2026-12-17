# Planning regulation citation review

1. Establish the official text-layer PDF independently in the plan geometry
   adapter. Scope each citation to the exact effective plan version and area.
   Record the physical PDF page and literal quotation.
2. Run planning from the municipality workspace and inspect the citation checks
   in `validation.json`. Use municipal-evidence-review to check scope, units and
   exceptions independently.
3. Run capacity when requested. Declare a dependency only when the consuming
   model needs the assertion. Inspect the material queues and report each affected
   result, its status, and the source page. Continue with the remaining results.
4. Keep any qualified reviewer's decision in a separate municipality file. Apply
   it through a normal rerun. Keep the assessment unresolved until an exact
   matching decision is supplied.

## Configure the review

Use the existing `--regulations` JSON adapter with an optional `citation_review`
object. Keep the existing `regulations` list for planning rules. Citation
assertions provide a separate evidence check and never grant residential eligibility.
The same adapter works through `spatial-planning` and `compose`.

Set `regulation_pdf_url` and `regulation_pdf_sha256` on the plan geometry
features for the resolved plan document. Use the same values across its effective
features. Derive the pin from the issuing authority's published copy before
preparing citations. The citation adapter repeats the hash and may repeat the URL.
Planning treats missing or conflicting document pins as unverified. A page URL
points to the publisher. The run verifies the pinned local bytes and records
their SHA-256 separately.

```json
{
  "regulations": [],
  "citation_review": {
    "plan_id": "P1",
    "effective_date": "2024-01-01",
    "pdf": "plan.pdf",
    "pdf_sha256": "<64 lowercase hexadecimal characters>",
    "source_url": "https://example.test/plan.pdf",
    "decisions": "regulation-decisions.json",
    "assertions": [
      {
        "area_id": "A1",
        "regulation_id": "R1",
        "claim": "maximum_coverage",
        "value": "30",
        "unit": "%",
        "citation": "Area A1: maximum coverage 30 %",
        "page_reference": 12,
        "capacity_dependency": "required",
        "question": "Does the coverage limit apply to the modelled area, and how should it enter the estimate?"
      }
    ]
  }
}
```

Paths are relative to the adapter unless absolute. `source_url` and `decisions`
are optional. The plan ID, effective date and area ID must match an effective
area in the validated planning run. The PDF is read and hashed locally and the
one-based physical page is checked. Publication URLs link to the cited page.
The adapter, PDF and any decision file participate in analytical identity. The
adapter hash and both sections come from one snapshot.
Unavailable and altered PDFs remain explicit evidence failures. Ordinary JSON
and CSV adapters continue to work without this opt-in block.

Declare `capacity_dependency` according to the consuming model. When the area
would otherwise have a capacity estimate, the run behaves as follows.

| Dependency | Effect |
| --- | --- |
| `context_only` | Record the evidence state and continue without an escalation. |
| `conditional_without_input` | Produce the supported conditional estimate without the unresolved input. |
| `required` | Withhold numerical capacity for the affected area and continue with other areas. |

Planning records source checks under `regulation_citation_review` in
`validation.json`. Capacity writes assertion outcomes and material queues under
`regulation_review` in its `validation.json`. Verified literal citations requiring
interpretation enter the expert queue. Missing, altered, unreadable, ambiguous or
mismatched sources go to the source input queue. Keep the requested page number
and a link when the publisher pin and physical page are verified. Quote and text
extraction failures have their own status. A specialist decision that identifies a
missing model input goes to the model input queue. An area with no otherwise
supported capacity creates no capacity-review task. Runs return their results
without asking for an answer. Planning retains malformed input diagnostics and
continues with independent data. A stale plan version for a current exact plan
and area stays unresolved and follows its declared capacity dependency. A source
with no exact target area stays in planning validation. Composition carries
material questions, outcomes, source pages and the capacity validation hash.
If any required assertion withholds an area, all material entries report that
area outcome and retain their individual dependency effects. Opportunity
coverage lists modelled and non-modelled counts and areas separately.

An authorised reviewer may write a separate JSON file under `"decisions"` as a
list of objects. Each object contains the planning-generated `review_id`,
`disposition`, `reviewer`, `reviewed_on` (ISO date) and `reason`. Supported
dispositions are `context_only`, `conditional_without_input`, `needs_model_input`
and `unable_to_assess`. The latter preserves the original dependency. On rerun,
only an applicable assertion with a matching review ID and a verified literal
citation can use the decision. A contradicted text binding remains unresolved.
The review ID covers the plan version, area, PDF pin, proposed assertion,
citation and intended model use. Keep the decision file in the municipality
workspace. The workflow consumes supplied decisions as provenance records.
The review identity also includes the municipality, resolved plan document and
its PDF URL. Rerun planning and capacity when a checkpoint predates the supported
citation-review contract. Existing decisions replay when their review ID still
matches.

The workflow never converts a quoted number into an automatic model deduction.
An expert decision that requires a new model input keeps the estimate withheld
under the current contract. Model changes require a separately defined and
validated calculation.
