"""The status of the table row that a finding was taken from.

A finding can state a better status than its row, for example when only one of them was corrected.
The composition then follows the row.
"""

from pathlib import Path

from municipal_framework.domains.capacity_values import SUMMARY as CAPACITY_SUMMARY
from municipal_framework.domains.spatial_highlights import TERRITORY, slug
from municipal_framework.evidence_policy import row_status
from municipal_framework.run_candidates import read_csv_optional

PLAN_TABLES = {"planning_summary.csv", "plan_documents.csv", "development_area_inventory.csv"}
PLAN_COUNTS = {"PLAN-REGISTRY-COUNT", "PLAN-EFFECTIVE-GEOMETRY-COUNT"}


class SourceRows:
    """Statuses of rows by their table and the key that the findings use."""

    def __init__(self):
        self.rows = {}

    def add(self, table, key, row, *more_fields):
        self.rows[table, key] = (row_status(row), {*row, *more_fields})

    def status(self, table, key, field):
        """The status of the row; None when there is no such row or it lacks the field."""
        status, fields = self.rows.get((table, str(key)), (None, ()))
        return status if field and field in fields else None

    def of_finding(self, finding):
        names = (finding.get(name) for name in ("dataset", "row_key", "field"))
        return self.status(*names)


def _territory_rows(folder, municipality):
    rows = SourceRows()
    structure = read_csv_optional(folder / TERRITORY)[:1]
    for row in structure:
        code = row.get("municipality_code") or municipality.get("code") or ""
        rows.add(TERRITORY, f"municipality:{code}", row, "status")
    for row in read_csv_optional(folder / "land_categories.csv"):
        category = slug(row.get("_category_key") or row.get("category_code") or "missing")
        district = row.get("cadastral_code") or "municipality"
        key = f"{row.get('geography_level')}:{district}:{category}"
        rows.add("land_categories.csv", key, row)
    for row in read_csv_optional(folder / "residential_density.csv"):
        metric = row.get("metric")
        key = f"{row.get('geographic_group')}:{row.get('composition')}:{metric}"
        rows.add("residential_density.csv", key, row, metric)
    for row in read_csv_optional(folder / "registered_building_statistics.csv"):
        place = row.get("geography_code") or "municipality"
        key = f"{row.get('geography_level')}:{place}:{row.get('residential_type')}"
        rows.add("registered_building_statistics.csv", key, row)
    return rows, row_status(structure[0]) if structure else None


def of_territory(candidate):
    if candidate.get("result_dir") is None:
        return lambda finding: None
    folder, municipality = Path(candidate["result_dir"]), candidate.get("municipality") or {}
    rows, whole = _territory_rows(folder, municipality)

    def status(finding):
        about_whole = finding.get("dataset") == TERRITORY or str(finding.get("id")).startswith(
            "SPATIAL-TERRITORY-"
        )
        return rows.of_finding(finding) or (whole if about_whole else None)

    return status


def of_plan(candidate):
    folder = candidate.get("result_dir")
    summary = read_csv_optional(Path(folder) / "planning_summary.csv")[:1] if folder else []
    if not summary:
        return lambda finding: None
    whole, fields = row_status(summary[0]), set(summary[0])

    def status(finding):
        table = str(finding.get("dataset") or "")
        if table and table not in PLAN_TABLES:
            return None
        whole_row = not table or str(finding.get("row_key")) in {"municipality", "effective_areas"}
        from_summary = whole_row and str(finding.get("field") or "") in fields
        return whole if from_summary or finding.get("id") in PLAN_COUNTS else None

    return status


def of_capacity(candidate):
    rows = SourceRows()
    for row in candidate.get("capacity_summary_rows") or []:
        if isinstance(row, dict) and row.get("capacity_scenario_id"):
            rows.add(CAPACITY_SUMMARY, f"scenario:{row['capacity_scenario_id']}", row)

    def status(finding):
        if finding.get("dataset"):
            return rows.of_finding(finding)
        # Older runs do not name the table, but the identifier names the scenario.
        parts = str(finding.get("id")).split("-")
        if parts[:2] != ["CAP", "SUMMARY"] or len(parts) < 4:
            return None
        return rows.status(CAPACITY_SUMMARY, f"scenario:{parts[2].casefold()}", "status")

    return status
