"""Findings about age composition, which the composition adds to those of the run."""

from municipal_framework.domains.base import own_references

PREFIX = "AGE-"
INPUT_LISTS = (
    "derived_from",
    "input_finding_ids",
    "lineage_finding_ids",
    "component_finding_ids",
)
INPUT_FINDINGS = ("baseline_finding_id", "current_finding_id")
CHANGE = "conditional_age_composition_change"


def complete(kind, finding):
    """Refer to other findings and to sources under their names in the composition."""
    if not str(finding.get("id") or "").startswith(PREFIX):
        return
    for field in INPUT_LISTS:
        if isinstance(finding.get(field), list):
            finding[field] = own_references(kind, PREFIX, finding[field])
    for field in INPUT_FINDINGS:
        if finding.get(field):
            (finding[field],) = own_references(kind, PREFIX, [finding[field]])
    if "input_source_ids" in finding:
        finding["input_source_ids"] = finding["source_ids"]


def _is_about_age(finding):
    original_id = str(finding.get("original_id") or "")
    return finding.get("domain") == "demography" and original_id.startswith(PREFIX)


def _inputs(finding):
    """The findings that the finding was calculated from."""
    lists = [finding.get(field) for field in INPUT_LISTS]
    named = [
        str(value) for values in lists if isinstance(values, list) for value in values if value
    ]
    return named + [str(finding[field]) for field in INPUT_FINDINGS if finding.get(field)]


def _source_problems(finding, source_objects):
    sources = finding.get("source_ids") or []
    problems = [f"unknown_source_id:{source}" for source in sources if source not in source_objects]
    if not sources:
        problems.append("missing_source_ids")
    if "projection_groups.csv" not in str(finding.get("source_reference")):
        problems.append("missing_projection_source_reference")
    numbered = finding.get("source_row_number") is not None or finding.get("source_row_numbers")
    if not finding.get("source_rows") or not numbered:
        problems.append("missing_source_row_linkage")
    return problems


def _input_problems(finding, inputs, by_id):
    problems = []
    derived = finding.get("kind") == CHANGE or finding.get("derived") is True
    if derived and not inputs:
        problems.append("missing_input_finding_lineage")
    for name in inputs:
        if name not in by_id:
            problems.append(f"unknown_lineage_finding:{name}")
        elif not _is_about_age(by_id[name]):
            problems.append(f"lineage_not_age_finding:{name}")
    return problems


def _unusable_problems(finding, inputs):
    """Even a finding that cannot be used must say why and what it was calculated from."""
    if finding.get("kind") == CHANGE:
        problems = [] if finding.get("reason") else ["unusable_change_missing_reason"]
        return problems + ([] if inputs else ["unusable_change_missing_lineage"])
    unexplained = finding.get("derived") is True and finding.get("reason") is None
    return ["unusable_derived_missing_reason"] if unexplained else []


def integrity_problems(findings, source_objects):
    """What is missing between the findings about age, their inputs and their sources."""
    by_id, problems = {finding.get("id"): finding for finding in findings}, set()
    for finding in filter(_is_about_age, findings):
        inputs = _inputs(finding)
        if finding.get("usable") is True:
            found = _source_problems(finding, source_objects)
            found += _input_problems(finding, inputs, by_id)
        else:
            found = _unusable_problems(finding, inputs)
        problems |= {f"{finding.get('id')}:{problem}" for problem in found}
    return sorted(problems)
