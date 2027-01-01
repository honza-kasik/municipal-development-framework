"""Checks of a built composed website."""

# ruff: noqa: E501

from __future__ import annotations

import json
import math
import re
from pathlib import Path

from municipal_framework import (
    publication_analytics,
    publication_release,
    status_rules,
)
from municipal_framework.migration_evidence import (
    finding_is_usable,
)
from municipal_framework.profile import sha256
from municipal_framework.publication_common import (
    DOMAIN_PAGES,
    RESIDENTIAL_ACCEPTED_STATUSES,
    SOIL_PROTECTION_CLASSES,
    PublicationContext,
    _finding_beyond_effective_horizon,
    _load_json,
    _read_csv,
    _year_from_value,
)
from municipal_framework.publication_pages.finance import (
    FUNCTIONAL_EXPORT,
)
from municipal_framework.publication_pages.housing_profile import (
    HOUSING_PROFILE_EXPORT,
)
from municipal_framework.publication_pages.housing_sensitivity import (
    HOUSING_SENSITIVITY_EXPORT,
)
from municipal_framework.publication_pages.method import (
    PUBLICATION_CONTRACT_VERSION,
    SCENARIO_SERIES_EXPORT,
)
from municipal_framework.publication_render import cz_day

# ---------------------------------------------------------------------- verification


class _LinkCollector(__import__("html.parser").parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self.ids = set()
        self.scripts = []
        self.external_runtime = []
        self.inline_handlers = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if "id" in values and values["id"]:
            self.ids.add(values["id"])
        for key, value in attrs:
            if key in {"href", "src"} and value is not None:
                self.links.append((tag, key, value))
            if key.lower().startswith("on"):
                self.inline_handlers.append((tag, key))
        if tag == "script":
            src = values.get("src")
            if src is None:
                self.scripts.append(("inline", ""))
            else:
                self.scripts.append(("src", src))
                if re.match(r"^(https?:)?//", str(src)):
                    self.external_runtime.append(src)
        if tag == "link" and values.get("rel") == "stylesheet":
            href = values.get("href") or ""
            if re.match(r"^(https?:)?//", str(href)):
                self.external_runtime.append(href)


def _html_link_problems(site: Path, allowed_external=frozenset()) -> list[str]:
    """Local links and offline assets; only the declared analytics scripts may be external."""
    problems = []
    pages = {}
    collectors = {}
    for path in sorted(site.rglob("*.html")):
        rel = path.relative_to(site).as_posix()
        collector = _LinkCollector()
        try:
            collector.feed(path.read_text(encoding="utf-8"))
        except Exception as error:
            problems.append(f"{rel}: cannot parse HTML: {error}")
            continue
        pages[rel] = path
        collectors[rel] = collector
        external = [src for src in collector.external_runtime if src not in allowed_external]
        if external:
            problems.append(f"{rel}: external runtime asset {external}")
        if collector.inline_handlers:
            problems.append(f"{rel}: inline event handlers {collector.inline_handlers[:3]}")
    for rel, collector in collectors.items():
        base_dir = (site / rel).parent
        for tag, key, target in collector.links:
            target = str(target).strip()
            if not target:
                problems.append(f"{rel}: empty {key}")
                continue
            if target.lower().startswith(("javascript:", "data:text/html", "vbscript:")):
                problems.append(f"{rel}: active URL scheme {target[:30]}")
                continue
            if target.startswith(("http://", "https://", "mailto:", "tel:")):
                continue
            if target.startswith("#"):
                anchor = target[1:]
                if anchor and anchor not in collector.ids:
                    problems.append(f"{rel}: broken same-page anchor {target}")
                continue
            file_part, _, anchor = target.partition("#")
            file_part = file_part.partition("?")[0]
            target_path = (base_dir / file_part).resolve()
            try:
                target_path.relative_to(site.resolve())
            except ValueError:
                problems.append(f"{rel}: link escapes site {target}")
                continue
            if not target_path.is_file():
                problems.append(f"{rel}: broken link {target}")
                continue
            if anchor and target_path.suffix == ".html":
                target_rel = target_path.relative_to(site.resolve()).as_posix()
                style = collectors.get(target_rel)
                if style is not None and anchor not in style.ids:
                    problems.append(f"{rel}: broken anchor {target}")
    return sorted(set(problems))


def _forbidden_path_problems(site: Path, forbidden: list[str]) -> list[str]:
    problems = []
    pattern = re.compile(r"(?:/Users/|/home/|[A-Za-z]:\\\\Users\\\\|/private/var/)")
    for path in sorted(site.rglob("*")):
        if not path.is_file() or path.name == "manifest.json":
            continue
        rel = path.relative_to(site).as_posix()
        if path.suffix.lower() in {".parquet", ".png", ".jpg", ".jpeg", ".gif", ".zip"}:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for item in forbidden:
            if item and item in text:
                problems.append(f"{rel}: contains private invocation path")
        if pattern.search(text):
            problems.append(f"{rel}: contains absolute filesystem path pattern")
        if "execution.json" in text:
            problems.append(f"{rel}: mentions private execution metadata filename")
    return sorted(set(problems))


def _states_day(text, day):
    """Whether a text names an ISO date, also as readers see it."""
    forms = "|".join(re.escape(form) for form in (day, cz_day(day))) if day else "(?!)"
    return re.search(rf"(?<!\d)(?:{forms})(?!\d)", str(text or "")) is not None


def _map_data_problems(site: Path, context: PublicationContext) -> list[str]:
    problems = []
    json_path = site / "assets" / "data" / "geoMap.json"
    js_path = site / "assets" / "data" / "geoMap.js"
    if not json_path.is_file():
        if (context.map_data or {}).get("available"):
            problems.append("map data JSON missing although map layers are available")
        return problems
    try:
        data = json.loads(json_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        return [f"invalid map JSON: {error}"]
    if not js_path.is_file() or "LVD.data" not in js_path.read_text(encoding="utf-8"):
        problems.append("map JavaScript data wrapper missing")
    layers = data.get("layers") or []
    if not layers and data.get("available"):
        problems.append("map data contains no layers")
    planning_dates = (
        (context.geospatial_artifacts.get("spatial-planning") or {}).get(
            "source_reference_dates"
        )
        or {}
    )
    planning_as_of = str(planning_dates.get("planning_as_of") or "")
    layer_ids = {layer.get("id") for layer in layers}
    if "constraint_layers" in layer_ids:
        problems.append("monolithic constraint_layers layer was not split into display layers")
    if "residential_areas" in layer_ids:
        problems.append(
            "unfiltered residential_areas layer must be replaced by eligibility-filtered housing layers"
        )
    layer_features = {
        layer.get("id"): {str(feature.get("id")) for feature in layer.get("features") or []}
        for layer in layers
    }
    for layer in layers:
        if not layer.get("features"):
            problems.append(f"map layer {layer.get('id')} has no features")
        for key in ("description", "validity_note", "coverage_note"):
            if not str(layer.get(key) or "").strip():
                problems.append(
                    f"map layer {layer.get('id')} lacks explanatory {key}"
                )
        is_constraint = layer.get("parent_layer") == "constraint_layers"
        if is_constraint:
            if not layer.get("style"):
                problems.append(f"constraint map layer {layer.get('id')} lacks style")
            if _states_day(layer.get("validity_note"), planning_as_of):
                problems.append(
                    f"constraint map layer {layer.get('id')} uses planning_as_of as layer validity date"
                )
            if planning_as_of and str(layer.get("snapshot_or_as_of") or "") == planning_as_of:
                problems.append(
                    f"constraint map layer {layer.get('id')} exposes planning_as_of as layer snapshot"
                )
            statuses = sorted(
                {
                    str((feature.get("properties") or {}).get("source_date_status") or "")
                    for feature in layer.get("features") or []
                }
            )
            if "service_metadata_undated" in statuses and "nemá v ověřených datech uvedeno datum platnosti" not in str(
                layer.get("validity_note") or ""
            ):
                problems.append(
                    f"undated constraint layer {layer.get('id')} does not state that its source is undated"
                )
            class_styles = layer.get("class_styles") or {}
            if "I" in class_styles and "II" in class_styles:
                first = class_styles["I"]
                second = class_styles["II"]
                if (
                    first.get("pattern") == second.get("pattern")
                    and first.get("stroke_dasharray") == second.get("stroke_dasharray")
                    and first.get("stroke_width") == second.get("stroke_width")
                ):
                    problems.append(
                        f"soil map layer {layer.get('id')} does not distinguish classes I and II without colour"
                    )
        if layer.get("id") in {"residential_permitted", "residential_conditional"}:
            expected_eligible = (
                "yes" if layer.get("id") == "residential_permitted" else "conditional"
            )
            if layer.get("class_styles") and not layer.get("class_property"):
                problems.append(
                    f"housing layer {layer.get('id')} lacks class_property metadata"
                )
            for feature in layer.get("features") or []:
                props = feature.get("properties") or {}
                eligible = str(props.get("residential_eligible") or "").strip().lower()
                status_value = str(props.get("status") or "").strip()
                if eligible != expected_eligible:
                    problems.append(
                        f"housing layer {layer.get('id')} contains residential_eligible={eligible!r}"
                    )
                if status_value not in RESIDENTIAL_ACCEPTED_STATUSES:
                    problems.append(
                        f"housing layer {layer.get('id')} contains unusable feature status {status_value!r}"
                    )
                if str(props.get("area_name") or "").strip().lower().startswith(
                    ("plochy zemědělské", "plochy lesní")
                ):
                    problems.append(
                        f"housing layer {layer.get('id')} contains non-residential agricultural/forest area"
                    )
            class_styles = layer.get("class_styles") or {}
            if layer.get("id") == "residential_permitted" and len(class_styles) > 1:
                signatures = {
                    (
                        style.get("pattern"),
                        style.get("stroke_dasharray"),
                        style.get("stroke_width"),
                    )
                    for style in class_styles.values()
                }
                if len(signatures) < len(class_styles):
                    problems.append(
                        "residential_permitted classes are not distinct without colour"
                    )
        for feature in layer.get("features") or []:
            if "path" in feature:
                d = str(feature.get("path") or "")
                if not d or "nan" in d.lower() or "inf" in d.lower():
                    problems.append(f"invalid path in map layer {layer.get('id')}")
                    break
            elif "point" in feature:
                point = feature["point"]
                points = (
                    point
                    if isinstance(point, list) and point and isinstance(point[0], list)
                    else [point]
                )
                for xy in points:
                    if (
                        not isinstance(xy, (list, tuple))
                        or len(xy) != 2
                        or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in xy)
                    ):
                        problems.append(f"invalid point in map layer {layer.get('id')}")
                        break
            else:
                problems.append(f"map feature without geometry in {layer.get('id')}")
            properties = feature.get("properties") or {}
            if any(
                key in properties
                for key in (
                    "source_properties_json",
                    "central_potential_additional_dwellings",
                    "gross_area_m2",
                )
            ):
                problems.append(
                    f"unsafe analytical property leaked into map layer {layer.get('id')}"
                )
                break
            soil_class = properties.get("soil_protection_class")
            bpej_code = properties.get("bpej_code")
            if soil_class is not None:
                if layer.get("id") != "constraint_soil_protection":
                    problems.append(
                        f"soil protection class leaked into non-soil map layer {layer.get('id')}"
                    )
                    break
                if soil_class not in set(SOIL_PROTECTION_CLASSES) | {"neuvedena"}:
                    problems.append(
                        f"invalid soil protection class in map layer {layer.get('id')}"
                    )
                    break
            if bpej_code is not None:
                if layer.get("id") != "constraint_soil_protection":
                    problems.append(
                        f"BPEJ code leaked into non-soil map layer {layer.get('id')}"
                    )
                    break
                if not re.fullmatch(r"\d{5}", str(bpej_code)):
                    problems.append(
                        f"invalid BPEJ code in map layer {layer.get('id')}"
                    )
                    break
    catalog = data.get("constraint_catalog") or {}
    for entry in catalog.get("entries") or []:
        if entry.get("offered_as_layer"):
            layer_id = entry.get("layer_id")
            if layer_id not in layer_ids:
                problems.append(
                    f"constraint catalog offers missing map layer {layer_id}"
                )
        elif entry.get("category") in {"flood", "soil"} and entry.get("layer_id") in layer_ids:
            problems.append(
                "constraint catalog marks a rendered flood/soil layer as unavailable"
            )
    allowed_search_types = {
        "Obec",
        "Katastrální území",
        "Sídelní jednotka (ZSJ)",
        "Plocha územního plánu",
    }
    for entry in data.get("search_index") or []:
        layer_id = entry.get("layer_id")
        type_label = str(entry.get("type") or "")
        if layer_id not in layer_ids:
            problems.append(f"search index references missing map layer {layer_id}")
            continue
        if type_label not in allowed_search_types:
            problems.append(f"search index exposes unsupported result type {type_label!r}")
        if layer_id in {"parcels", "building_points"}:
            problems.append("search index includes parcel or building index without verified support")
        if str(entry.get("feature_id")) not in layer_features.get(layer_id, set()):
            problems.append(f"search index references missing feature in layer {layer_id}")
        if not type_label or not str(entry.get("label") or "").strip():
            problems.append("search index entry lacks result type or label")
    ui = data.get("ui") or {}
    search_config = ui.get("search") or {}
    if search_config.get("address_search_available") or search_config.get("parcel_search_available"):
        problems.append("address/parcel search advertised without a verified index")
    if not search_config.get("available_types") and (data.get("search_index") or []):
        problems.append("search index exists but available search types are not declared")
    if (context.highlights.get("spatial-planning") or {}).get("effective_plan_area_count") in (
        None,
        0,
    ):
        if any(
            layer.get("domain") == "spatial-planning"
            and layer.get("id") != "combined_constraints"
            and layer.get("parent_layer") != "constraint_layers"
            for layer in layers
        ):
            problems.append(
                "planning area map layer exists despite unavailable effective plan geometry"
            )
    central = (context.highlights.get("spatial-capacity") or {}).get("central") or {}
    if (
        central.get("capacity_status") in (None, "")
        and central.get("gross_new_stock_capacity_dwellings") is None
    ):
        if any(layer.get("domain") == "spatial-capacity" for layer in layers):
            problems.append("capacity map layer exists despite unavailable capacity")
    return sorted(set(problems))


# Claims whose value is computed from their findings instead of repeating one of them.
DERIVED_CLAIM_KINDS = frozenset({
    "census_aggregate",
    "census_share",
    "spatial_aggregate",
    "services_aggregate",
    "commuting_aggregate",
    "spatial_share",
    "derived_scenario_linkage",
    "manifest_highlight",
    "migration_aggregate",
    "migration_balance",
    "migration_coverage",
    "migration_dataset",
})


def _claim_problems(context: PublicationContext, site: Path) -> list[str]:
    problems = []
    available_pages = {path.stem for path in site.glob("*.html")}
    for claim in context.claims():
        if claim.get("page") not in available_pages:
            problems.append(
                f"claim {claim.get('claim_id')} points to missing page {claim.get('page')}"
            )
        for finding_id in filter(None, str(claim.get("evidence_ids") or "").split(";")):
            finding = context.all_findings.get(finding_id)
            if finding is None:
                problems.append(
                    f"claim {claim.get('claim_id')} references unknown evidence {finding_id}"
                )
                continue
            if not status_rules.finding_usable(finding):
                problems.append(
                    f"claim {claim.get('claim_id')} references unusable evidence {finding_id}"
                )
            value = claim.get("value")
            kind = claim.get("kind")
            if (
                kind not in DERIVED_CLAIM_KINDS
                and isinstance(value, (int, float))
                and isinstance(finding.get("value"), (int, float))
            ):
                if not math.isclose(
                    float(value), float(finding["value"]), rel_tol=1e-9, abs_tol=1e-6
                ):
                    problems.append(
                        f"claim {claim.get('claim_id')} numerical value differs from {finding_id}"
                    )
        if claim.get("kind") in {
            "census_aggregate",
            "spatial_aggregate",
            "services_aggregate",
            "commuting_aggregate",
        }:
            values = [
                (context.all_findings.get(item) or {}).get("value")
                for item in str(claim.get("evidence_ids") or "").split(";")
                if item
            ]
            if not values or not all(
                isinstance(value, (int, float)) and not isinstance(value, bool) for value in values
            ) or not math.isclose(float(sum(values)), float(claim.get("value") or 0), abs_tol=1e-6):
                problems.append(
                    f"claim {claim.get('claim_id')} {claim.get('kind').split('_')[0]} "
                    "aggregate differs from sum of category findings"
                )
        if claim.get("kind") == "spatial_share":
            values = [
                (context.all_findings.get(item) or {}).get("value")
                for item in str(claim.get("evidence_ids") or "").split(";")
                if item
            ]
            numeric = [
                float(value)
                for value in values
                if isinstance(value, (int, float)) and not isinstance(value, bool)
            ]
            claim_value = claim.get("value")
            if (
                len(values) != 2
                or len(numeric) != 2
                or max(numeric) <= 0
                or not isinstance(claim_value, (int, float))
                or not math.isclose(
                    100 * min(numeric) / max(numeric), float(claim_value), abs_tol=1e-3
                )
            ):
                problems.append(
                    f"claim {claim.get('claim_id')} spatial share differs from its part and "
                    "municipal findings"
                )
        if claim.get("kind") == "migration_aggregate":
            ids = [
                item
                for item in str(claim.get("evidence_ids") or "").split(";")
                if item
            ]
            values = []
            for item in ids:
                finding = context.all_findings.get(item)
                if finding is None or not finding_is_usable(finding):
                    break
                value = finding.get("value")
                if not isinstance(value, (int, float)) or isinstance(value, bool):
                    break
                values.append(value)
            else:
                claim_value = claim.get("value")
                if ids and isinstance(claim_value, (int, float)) and sum(values) != claim_value:
                    problems.append(
                        f"claim {claim.get('claim_id')} migration aggregate differs from "
                        "sum of annual findings"
                    )
        source_ref = str(claim.get("source_reference") or "")
        if not str(claim.get("evidence_ids") or "").strip() and not source_ref:
            problems.append(
                f"claim {claim.get('claim_id')} lacks evidence or documented source reference"
            )
    return sorted(set(problems))


def _evidence_public_problems(site: Path, context: PublicationContext) -> list[str]:
    problems = []
    path = site / "evidence-public.json"
    if not path.is_file():
        return ["evidence-public.json missing"]
    payload = json.loads(path.read_text(encoding="utf-8"))
    findings = payload.get("findings") or []
    ids = [item.get("id") for item in findings]
    if len(ids) != len(set(ids)):
        problems.append("evidence-public.json contains duplicate IDs")
    for finding in findings:
        if not status_rules.finding_usable(finding):
            problems.append(
                f"unusable finding leaked into evidence-public.json: {finding.get('id')}"
            )
            break
        if finding.get("id") in context.withheld_peer_finding_ids:
            problems.append(
                f"single value of a compared municipality in evidence-public.json: "
                f"{finding.get('id')}"
            )
            break
        if finding.get("value") in ("NaN", "nan", "Infinity", "-Infinity"):
            problems.append(f"non-finite value in evidence-public.json: {finding.get('id')}")
    register_path = site / "finding-register.csv"
    if not register_path.is_file():
        problems.append("finding-register.csv missing")
    else:
        register = _read_csv(register_path)
        if len(register) != len(context.findings):
            problems.append("finding-register.csv count differs from composition findings")
        register_ids = {row.get("evidence_id") for row in register}
        if register_ids != {str(item.get("id")) for item in context.findings}:
            problems.append("finding-register.csv IDs differ from composition findings")
        excluded_rows = [row for row in register if row.get("disposition") == "excluded"]
        if any(row.get("usable") == "True" for row in excluded_rows):
            problems.append("finding-register.csv marks a usable finding as excluded")
    return sorted(set(problems))


def _effective_horizon_scope_problems(site: Path, context: PublicationContext) -> list[str]:
    problems = []
    effective = _year_from_value(context.effective_horizon)
    if effective is None:
        return problems
    for path in sorted((site / "assets" / "data").glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            problems.append(f"{path.name}: unreadable data JSON: {error}")
            continue
        datasets = payload if isinstance(payload, dict) else {}
        for name, dataset in datasets.items():
            if not isinstance(dataset, dict):
                continue
            years = [_year_from_value(value) for value in (dataset.get("years") or [])]
            years = [year for year in years if year is not None]
            if years and max(years) > effective:
                problems.append(
                    f"{path.name}:{name} contains year {max(years)} beyond effective horizon {effective}"
                )
    for rel in (
        "data/scenario-linkage.csv",
        "data/integrated-indicators.csv",
        "data/capacity-comparison.csv",
        SCENARIO_SERIES_EXPORT,
        "data/domestic-migration.csv",
        "data/domestic-migration-coverage.csv",
        "data/international-migration.csv",
        "data/vekove-slozeni.csv",
        "data/fiskalni-citlivosti.csv",
        FUNCTIONAL_EXPORT,
        HOUSING_PROFILE_EXPORT,
        HOUSING_SENSITIVITY_EXPORT,
    ):
        path = site / rel
        if not path.is_file():
            continue
        for row in _read_csv(path):
            for field in (
                "horizon_year",
                "year",
                "effective_horizon",
                "first_year",
                "last_year",
            ):
                year = _year_from_value(row.get(field))
                if year is not None and year > effective:
                    problems.append(
                        f"{rel}: field {field} contains year {year} beyond effective horizon {effective}"
                    )
                    break
    evidence_path = site / "evidence-public.json"
    if evidence_path.is_file():
        payload = json.loads(evidence_path.read_text(encoding="utf-8"))
        for finding in payload.get("findings") or []:
            if _finding_beyond_effective_horizon(
                effective, finding.get("domain"), finding
            ):
                problems.append(
                    f"evidence-public.json contains out-of-scope finding {finding.get('id')}"
                )
    register_path = site / "finding-register.csv"
    if register_path.is_file():
        for row in _read_csv(register_path):
            if row.get("exclusion_reason") == "beyond_effective_composition_horizon":
                if row.get("disposition") != "excluded" or row.get("usable") != "False":
                    problems.append(
                        "finding-register.csv does not exclude beyond-horizon finding "
                        f"{row.get('evidence_id')}"
                    )
    return sorted(set(problems))


def _hidden_unavailable_leak_problems(site: Path, context: PublicationContext) -> list[str]:
    problems = []
    for path in sorted(site.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in {".html", ".json", ".js", ".csv"}:
            continue
        if path.name in {
            "manifest.json",
            "distribution-inventory.json",
            "publication-validation.json",
        }:
            continue
        text = path.read_text(encoding="utf-8")
        if path.suffix in {".html", ".json", ".js"} and re.search(
            r"(?<![A-Za-z])(?:NaN|Infinity|-Infinity)(?![A-Za-z])", text
        ):
            problems.append(f"{path.relative_to(site)}: contains non-finite numeric token")
        if path.suffix == ".html" and re.search(r">\s*(?:None|null)\s*<", text):
            problems.append(
                f"{path.relative_to(site)}: contains Python/JSON null text in visible cell"
            )
    # if comparisons are withheld, no capacity comparison data or conditional comparison claims
    h = context.highlights.get("spatial-capacity") or {}
    if "spatial-capacity" in context.domains and not (h.get("comparison_row_count") or 0):
        if (site / "data" / "capacity-comparison.csv").exists():
            problems.append("capacity-comparison.csv exists although comparisons are withheld")
        for claim in context.claims():
            if (
                claim.get("page") == DOMAIN_PAGES["spatial-capacity"][0]
                and claim.get("section") == "Srovnání s podmíněnou potřebou bydlení"
            ):
                problems.append("comparison claim exists although comparisons are withheld")
    # unavailable region values in capacity scenario CSV must be blank, not zero
    cap_path = site / "data" / "capacity-scenarios.csv"
    if cap_path.is_file():
        for row in _read_csv(cap_path):
            if not status_rules.row_usable(row.get("status")) and row.get("value") not in {"", None}:
                problems.append(
                    "capacity-scenarios.csv contains value for unavailable/rejected metric"
                )
                break
    return sorted(set(problems))


def verify_composition_publication(
    site: Path, context: PublicationContext | None = None, forbidden_paths: list[str] | None = None
) -> list[str]:
    """Return all detected problems in a generated composition website."""
    site = Path(site)
    problems = []
    manifest_path = site / "manifest.json"
    if not manifest_path.is_file():
        return ["manifest.json missing"]
    manifest = _load_json(manifest_path)
    state = manifest.get("status")
    if state in {publication_release.STATE_GENERATED, "review_candidate"}:
        if manifest.get("publisher_authorized") is not False:
            problems.append("generated website manifest must not authorize the publisher")
    elif state == publication_release.STATE_APPROVED:
        if manifest.get("publisher_authorized") is not True:
            problems.append("approved edition manifest must authorize the publisher")
        digest = manifest.get("build_digest", manifest.get("candidate_digest"))
        if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
            problems.append("approved edition manifest is missing a valid build digest")
        problems.extend(
            "approved edition release record: " + item
            for item in publication_release.release_record_problems(
                manifest.get("release"), digest
            )
        )
    else:
        problems.append("publication manifest has an unknown release state")
    if manifest.get("publication_contract_version") != PUBLICATION_CONTRACT_VERSION:
        problems.append("publication contract version mismatch")
    actual = {
        path.relative_to(site).as_posix(): sha256(path)
        for path in sorted(site.rglob("*"))
        if path.is_file() and not path.is_symlink()
    }
    files = manifest.get("files") or {}
    expected = {name for name in actual if name != "manifest.json"}
    if set(files) != expected:
        problems.append("manifest file inventory differs from site files")
    for name, meta in files.items():
        if name not in actual or actual[name] != (meta or {}).get("sha256"):
            problems.append(f"manifest file hash mismatch: {name}")
    inventory_path = site / "distribution-inventory.json"
    if not inventory_path.is_file():
        problems.append("distribution-inventory.json missing")
    else:
        inventory = _load_json(inventory_path)
        recorded = inventory.get("files") or {}
        inventory_expected = {
            name for name in actual if name not in {"manifest.json", "distribution-inventory.json"}
        }
        if set(recorded) != inventory_expected:
            problems.append("distribution-inventory.json file inventory is incomplete")
        for name, meta in recorded.items():
            if name not in actual or actual[name] != (meta or {}).get("sha256"):
                problems.append(f"distribution inventory hash mismatch: {name}")
        if (
            inventory.get("status") != state
            or inventory.get("publisher_authorized") is not manifest.get("publisher_authorized")
        ):
            problems.append("distribution inventory release state differs from the manifest")
        if not inventory.get("components") or not inventory.get("license_obligations"):
            problems.append("distribution inventory lacks components or licence obligations")
    analytics_allowed = frozenset()
    if manifest.get("analytics") is not None:
        try:
            analytics_allowed = publication_analytics.external_urls(
                publication_analytics.normalize(manifest["analytics"])
            )
        except ValueError as error:
            problems.append(f"manifest analytics configuration is invalid: {error}")
    problems.extend(_html_link_problems(site, analytics_allowed))
    if forbidden_paths:
        problems.extend(_forbidden_path_problems(site, forbidden_paths))
    if context is not None:
        problems.extend(_claim_problems(context, site))
        problems.extend(_evidence_public_problems(site, context))
        problems.extend(_map_data_problems(site, context))
        problems.extend(_hidden_unavailable_leak_problems(site, context))
        problems.extend(_effective_horizon_scope_problems(site, context))
    return sorted(set(problems))
