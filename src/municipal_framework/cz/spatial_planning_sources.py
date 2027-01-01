"""Official Czech planning registries and spatial constraint source acquisition.

Phase 8B reuses the content-addressed cache and HTTP/pinning conventions of the
phase 8A spatial workflow.  Every downloaded object is pinned by SHA-256; official
ArcGIS REST layers are queried per validated municipal envelope and paginated
until complete.  Source failures are isolated by layer so independent constraint
families remain usable.  No ownership or personal data are requested.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import unicodedata
from copy import deepcopy
from datetime import UTC, date, datetime
from html.parser import HTMLParser
from importlib.resources import files
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen

from municipal_framework.domain_statuses import PlanStatus
from municipal_framework.ingest import checksum
from municipal_framework.status_rules import Coverage, Value

LOG = logging.getLogger(__name__)
USER_AGENT = "MunicipalDevelopmentFramework/0.2"
NGUP_DOCUMENTS_URL = "https://uzemniplanovani.gov.cz/dokumenty-obci"
NGUP_DEFAULT_NAMESPACE = "_ngup_tpd_v2_INSTANCE_vwhg"
MAX_PAGES = 100
MAX_PAGE_SIZE = 2000

CONSTRAINT_LAYER_ORDER = (
    "flood_active_zone",
    "flood_q5",
    "flood_q20",
    "flood_q100",
    "flood_q500",
    "water_chopav",
    "water_source_protection_reservoirs",
    "water_source_protection_sources",
    "water_nitrate_vulnerable",
    "bpej",
    "nature_mzchu",
    "nature_mzchu_protection_zone",
    "nature_vzchu",
    "nature_vzchu_zonation",
    "nature_contractual_protection",
    "nature_natura_po",
    "nature_natura_evl",
    "nature_uses",
)


def catalogue():
    return json.loads(
        files("municipal_framework")
        .joinpath("schemas/cz-spatial-planning-sources.json")
        .read_text(encoding="utf-8")
    )["sources"]


def source_spec(kind):
    if kind not in catalogue():
        raise ValueError(f"Unsupported spatial planning source kind: {kind}")
    return deepcopy(catalogue()[kind])


def bpej_classification():
    payload = json.loads(
        files("municipal_framework")
        .joinpath("schemas/cz-bpej-protection-classes.json")
        .read_text(encoding="utf-8")
    )
    mapping = {
        str(code): str(level)
        for level, codes in payload["classes"].items()
        for code in codes
    }
    return payload, mapping


def _failure(reason_class, message):
    return {"reason_class": reason_class, "message": str(message)}


def _failure_class(error):
    if isinstance(error, (RuntimeError, OSError, URLError, TimeoutError, HTTPError)):
        return "download_failed"
    if isinstance(error, (ValueError, KeyError, json.JSONDecodeError)):
        return "source_invalid"
    return "source_validation_failed"


def _safe_name(value):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", str(value)):
        raise ValueError(f"Unsafe cache source name: {value!r}")
    return str(value)


def cached_fetch(name, url, cache, *, offline=False, refresh=False, timeout=120):
    """Fetch or reuse a verified content-addressed HTTP object.

    The cache layout (``sha256/`` objects and ``pins/*.json``) is shared with
    phase 8A sources.  HTML is intentionally accepted for the official NGÚP
    registry listing; callers validate the content contract themselves.
    """
    name = _safe_name(name)
    cache = Path(cache)
    pin = cache / "pins" / f"{name}.json"
    if pin.is_file() and not refresh:
        try:
            record = json.loads(pin.read_text(encoding="utf-8"))
            if record.get("request_url") != url:
                raise ValueError("Cached source request URL differs")
            digest = record["sha256"]
            path = cache / "sha256" / digest
            if not path.is_file() or checksum(path) != digest:
                raise ValueError(f"Missing or corrupt cached object {digest}")
            return record, path, None
        except (OSError, ValueError, KeyError) as error:
            if offline:
                return None, None, _failure("cache_missing", error)
    if offline:
        return None, None, _failure(
            "offline_unavailable", "Source has no verified cached object"
        )
    request = Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urlopen(request, timeout=timeout) as response:
            resolved_url = response.url
            content_type = response.headers.get_content_type()
            payload = response.read()
    except (HTTPError, URLError, TimeoutError, OSError) as error:
        return None, None, _failure("download_failed", error)
    if not payload:
        return None, None, _failure("source_invalid", "Empty HTTP response")
    digest = hashlib.sha256(payload).hexdigest()
    objects = cache / "sha256"
    objects.mkdir(parents=True, exist_ok=True)
    path = objects / digest
    if not path.is_file():
        temporary = path.with_suffix(".tmp")
        temporary.write_bytes(payload)
        temporary.chmod(0o444)
        temporary.replace(path)
    elif checksum(path) != digest:
        return None, None, _failure("cache_corrupt", f"Corrupt cached object {digest}")
    record = {
        "source_name": name,
        "request_url": url,
        "resolved_url": resolved_url,
        "sha256": digest,
        "size": len(payload),
        "content_type": content_type,
        "downloaded_at": datetime.now(UTC).isoformat(),
    }
    pin.parent.mkdir(parents=True, exist_ok=True)
    temporary_pin = pin.with_suffix(".tmp")
    temporary_pin.write_text(
        json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary_pin.replace(pin)
    return record, path, None


def _canonical_sha256(value):
    payload = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _arcgis_metadata(kind, spec, cache, offline, refresh):
    metadata_url = f"{spec['service_url']}/{spec['layer_id']}?f=json"
    record, path, failure = cached_fetch(
        f"planning_meta_{kind}", metadata_url, cache, offline=offline, refresh=refresh
    )
    if failure:
        return None, record, failure
    try:
        metadata = json.loads(path.read_text(encoding="utf-8"))
        if metadata.get("error"):
            raise ValueError(metadata["error"])
        geometry_type = metadata.get("geometryType")
        if geometry_type not in {None, "esriGeometryPolygon"}:
            raise ValueError(f"Unexpected geometry type {geometry_type!r}")
        if geometry_type is None:
            raise ValueError("Layer metadata lacks polygon geometry type")
        expected_name = spec.get("service_layer_name")
        actual_name = metadata.get("name")
        if expected_name:
            if not actual_name:
                raise ValueError("Layer metadata lacks official layer name")
            def _layer_key(value):
                return re.sub(r"\s+", " ", str(value)).strip().casefold()
            if _layer_key(actual_name) != _layer_key(expected_name):
                raise ValueError(
                    f"Official layer name {actual_name!r} differs from expected {expected_name!r}"
                )
        spatial = metadata.get("spatialReference") or {}
        wkid = spatial.get("latestWkid") or spatial.get("wkid")
        if wkid is not None and wkid not in {5514, 102067}:
            raise ValueError(f"Unexpected service spatial reference {wkid!r}")
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as error:
        return None, record, _failure(_failure_class(error), error)
    return metadata, record, None


def _arcgis_feature_identity(feature, index):
    props = feature.get("properties") or {}
    for key in ("OBJECTID", "objectid", "objectId", "FID", "fid"):
        value = props.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    value = feature.get("id")
    if value is not None and str(value).strip():
        return str(value).strip()
    return None


def _arcgis_query_url(spec, bbox, object_field, offset, count):
    params = {
        "f": "geojson",
        "where": "1=1",
        "geometry": ",".join(f"{value:.6f}" for value in bbox),
        "geometryType": "esriGeometryEnvelope",
        "inSR": "5514",
        "outSR": "5514",
        "spatialRel": "esriSpatialRelIntersects",
        "outFields": "*",
        "returnGeometry": "true",
        "orderByFields": object_field,
        "resultOffset": offset,
        "resultRecordCount": count,
    }
    return f"{spec['query_url']}?{urlencode(params)}"


def _arcgis_record(
    spec, kind, status, *, failure_class=None, metadata=None, features=None, records=None
):
    entry = {
        "source_id": kind,
        "provider": spec["provider"],
        "family": spec["family"],
        "url": spec["query_url"],
        "metadata_url": f"{spec['service_url']}/{spec['layer_id']}?f=json",
        "dataset_reference_date": None,
        "reference_date_status": "service_metadata_undated",
        "crs": "EPSG:5514",
        "license": spec["license"],
        "license_url": spec["license_url"],
        "limitations": spec["limitations"],
        "legal_status": spec.get("legal_status"),
        "legal_basis": spec.get("legal_basis"),
        "coverage_semantics": spec.get("coverage_semantics"),
        "coverage_scope": spec.get("coverage_scope"),
        "layer_id": spec.get("layer_id"),
        "layer_name": spec.get("layer_name"),
        "service_layer_name": spec.get("service_layer_name"),
        "designation_status": spec.get("designation_status"),
        "construction_effect": spec.get("construction_effect"),
        "service_date_basis": "feature_validity_dates"
        if kind == "bpej"
        else "undated_current_service_snapshot",
        "status": status,
    }
    if failure_class:
        entry["failure_class"] = failure_class
        entry["sha256"] = None
        entry["raw_feature_count"] = None
    else:
        entry["sha256"] = _canonical_sha256({"features": features})
        entry["cache_object_sha256"] = [item["sha256"] for item in records]
        entry["version"] = (
            f"ArcGIS REST {metadata.get('currentVersion', 'unknown')} "
            f"layer {spec['layer_id']} {metadata.get('name', spec['layer_name'])}"
        )
        entry["raw_feature_count"] = len(features)
    return entry


def acquire_arcgis_layer(kind, municipality_code, bbox, cache, *, offline=False, refresh=False):
    """Acquire one complete paginated official ArcGIS polygon layer."""
    spec = source_spec(kind)
    metadata, metadata_record, failure = _arcgis_metadata(kind, spec, cache, offline, refresh)
    records = [metadata_record] if metadata_record else []
    if failure:
        return {
            "kind": kind,
            "status": Value.UNAVAILABLE,
            "failure": failure,
            "features": [],
            "metadata": None,
            "records": records,
            "analytical": _arcgis_record(
                spec, kind, "unavailable", failure_class=failure["reason_class"]
            ),
        }
    fields = metadata.get("fields") or []
    object_field = metadata.get("objectIdField")
    if not object_field:
        object_field = next(
            (
                field["name"]
                for field in fields
                if field.get("type") == "esriFieldTypeOID"
            ),
            None,
        )
    if not object_field:
        failure = _failure("source_invalid", "Layer metadata lacks object ID field")
        return {
            "kind": kind,
            "status": Value.UNAVAILABLE,
            "failure": failure,
            "features": [],
            "metadata": metadata,
            "records": records,
            "analytical": _arcgis_record(
                spec, kind, "unavailable", failure_class="source_invalid"
            ),
        }
    try:
        service_max = int(metadata.get("maxRecordCount") or 1000)
    except (TypeError, ValueError):
        service_max = 1000
    page_size = max(1, min(service_max, MAX_PAGE_SIZE))
    features, page_count, offset = [], 0, 0
    seen_feature_ids = set()
    page_feature_counts = []
    while True:
        if page_count >= MAX_PAGES:
            failure = _failure("source_invalid", "ArcGIS pagination exceeded safety limit")
            break
        url = _arcgis_query_url(spec, bbox, object_field, offset, page_size)
        record, path, page_failure = cached_fetch(
            f"planning_{kind}_{municipality_code}_p{page_count:03d}",
            url,
            cache,
            offline=offline,
            refresh=refresh,
        )
        if page_failure:
            failure = page_failure
            break
        records.append(record)
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(payload, dict) and payload.get("error"):
                raise ValueError(payload["error"])
            if payload.get("type") != "FeatureCollection":
                raise ValueError("ArcGIS response is not a GeoJSON FeatureCollection")
            crs = payload.get("crs") or {}
            crs_name = str((crs.get("properties") or {}).get("name") or "")
            if crs_name and "5514" not in crs_name and "102067" not in crs_name:
                raise ValueError(f"Unexpected response CRS {crs_name!r}")
            page_features = payload.get("features")
            if not isinstance(page_features, list):
                raise ValueError("ArcGIS response lacks feature list")
            exceeded = bool(
                payload.get("exceededTransferLimit")
                or (payload.get("properties") or {}).get("exceededTransferLimit")
            )
            if exceeded and not page_features:
                raise ValueError(
                    "Contradictory pagination page: empty features with exceededTransferLimit"
                )
            page_ids = []
            for feature_index, feature in enumerate(page_features):
                feature_id = _arcgis_feature_identity(feature, feature_index)
                if feature_id is None:
                    raise ValueError(
                        "ArcGIS feature lacks identifier required for pagination reconciliation"
                    )
                if feature_id in seen_feature_ids:
                    raise ValueError(
                        f"Duplicate ArcGIS feature identifier across pages: {feature_id}"
                    )
                page_ids.append(feature_id)
            seen_feature_ids.update(page_ids)
        except (OSError, ValueError, KeyError, json.JSONDecodeError) as error:
            failure = _failure(_failure_class(error), error)
            break
        features.extend(page_features)
        page_feature_counts.append(len(page_features))
        page_count += 1
        if not page_features:
            break
        if len(page_features) < page_size and not exceeded:
            break
        offset += len(page_features)
    if failure:
        return {
            "kind": kind,
            "status": Value.UNAVAILABLE,
            "failure": failure,
            "features": [],
            "metadata": metadata,
            "records": records,
            "analytical": _arcgis_record(
                spec, kind, "unavailable", failure_class=failure["reason_class"]
            ),
        }
    analytical = _arcgis_record(
        spec,
        kind,
        "available",
        metadata=metadata,
        features=features,
        records=records,
    )
    analytical["page_count"] = page_count
    analytical["page_feature_counts"] = page_feature_counts
    analytical["feature_id_count"] = len(seen_feature_ids)
    analytical["pagination_status"] = "complete_unique_feature_ids"
    analytical["accepted_query_crs"] = "EPSG:5514"
    return {
        "kind": kind,
        "status": Coverage.AVAILABLE,
        "failure": None,
        "features": features,
        "metadata": metadata,
        "records": records,
        "analytical": analytical,
    }


class _NGUPParser(HTMLParser):
    """Extract nested NGÚP tabs, document rows, dates and detail links."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tab_stack = []
        self.table_depth = 0
        self.in_row = False
        self.cells = []
        self.in_cell = False
        self.cell_text = []
        self.cell_hrefs = []
        self.rows = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "gov-tabs-item":
            self.tab_stack.append(str(attributes.get("label") or "").strip())
        elif tag == "table":
            self.table_depth += 1
        elif tag == "tr" and self.table_depth:
            self.in_row = True
            self.cells = []
            self.row_tabs = list(self.tab_stack)
        elif tag in {"td", "th"} and self.in_row:
            self.in_cell = True
            self.cell_text = []
            self.cell_hrefs = []
        elif self.in_cell and attributes.get("href"):
            self.cell_hrefs.append(attributes["href"])

    def handle_data(self, data):
        if self.in_cell:
            self.cell_text.append(data)

    def handle_endtag(self, tag):
        if tag == "gov-tabs-item":
            if self.tab_stack:
                self.tab_stack.pop()
        elif tag == "table":
            self.table_depth = max(0, self.table_depth - 1)
        elif tag in {"td", "th"} and self.in_cell:
            text = re.sub(r"\s+", " ", "".join(self.cell_text)).strip()
            self.cells.append({"text": text, "hrefs": list(self.cell_hrefs)})
            self.in_cell = False
        elif tag == "tr" and self.in_row:
            if self.cells:
                self.rows.append({"tabs": list(self.row_tabs), "cells": self.cells})
            self.in_row = False


def _czech_date(text):
    value = str(text or "").strip()
    if not value:
        return None
    match = re.fullmatch(r"(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})", value)
    if match:
        day, month, year = map(int, match.groups())
        try:
            return date(year, month, day).isoformat()
        except ValueError:
            return None
    try:
        return date.fromisoformat(value[:10]).isoformat()
    except ValueError:
        return None


def _detail_id(href):
    query = parse_qs(urlparse(href).query)
    for key, values in query.items():
        if key.endswith("_id") or key == "id":
            if values and values[0]:
                return values[0]
    return None


def parse_ngup_documents(text):
    parser = _NGUPParser()
    parser.feed(text)
    documents, seen = [], set()
    for row in parser.rows:
        cells = row["cells"]
        if not cells or cells[0]["text"].casefold().startswith("název dokumentace"):
            continue
        detail_urls = [
            href
            for cell in cells
            for href in cell["hrefs"]
            if "detail.jsp" in href
        ]
        if not detail_urls:
            continue
        detail_url = detail_urls[0]
        detail_id = _detail_id(detail_url)
        name = cells[0]["text"]
        date_text = cells[1]["text"] if len(cells) > 1 else ""
        tabs = [label for label in row["tabs"] if label]
        outer = tabs[0] if tabs else "Neuvedeno"
        section = tabs[-1] if len(tabs) > 1 else outer
        effective_date = _czech_date(date_text)
        key = (outer, section, name, effective_date, detail_id)
        if key in seen:
            continue
        seen.add(key)
        documents.append(
            {
                "document_type": outer,
                "listing_section": section,
                "document_name": name,
                "date_text": date_text,
                "effective_date": effective_date,
                "detail_id": detail_id,
                "detail_url": detail_url,
            }
        )
    return documents


def _normalise_plan_family_name(value):
    text = unicodedata.normalize("NFKD", str(value or "").casefold())
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = re.sub(r"^uzemni\s+plan\s+", "", text.strip())
    return re.sub(r"[\s\-]+", "_", text).strip("_")


def _classify_plan_document(row):
    document_type = row["document_type"]
    name = row["document_name"]
    listing = row["listing_section"].casefold()
    name_folded = name.casefold()
    list_folded = listing.casefold()
    is_plan_type = (
        "územní plán" in document_type.casefold()
        and "studie" not in document_type.casefold()
        and "zprávy" not in list_folded
        and "zpráva" not in name_folded
        and not name_folded.startswith("územní studie")
        and not name_folded.startswith("územně analyt")
    )
    is_draft = "projednávan" in listing
    is_amendment = False
    amendment_number = None
    base_name = name
    if is_plan_type:
        match = re.match(
            r"^Změna\s+č\.\s*([0-9]+[A-Za-z]*)\s+(?:ÚP|územního\s+plánu)\s+(.+)$",
            name,
            re.IGNORECASE,
        )
        if match:
            is_amendment = True
            amendment_number = match.group(1)
            base_name = f"Územní plán {match.group(2).strip()}"
    family_source = base_name if is_plan_type else f"{document_type} {name}"
    family = _normalise_plan_family_name(family_source)
    return {
        **row,
        "is_plan_type": is_plan_type,
        "is_draft": is_draft,
        "is_amendment": is_amendment,
        "amendment_number": amendment_number,
        "base_plan_name": base_name.strip(),
        "plan_family": family,
    }


def classify_ngup_documents(raw_documents, *, code, municipality_name, as_of):
    """Classify issued/proposed NGÚP records into effective/superseded/draft states."""
    classified = [_classify_plan_document(row) for row in raw_documents]
    plan_groups = {}
    for row in classified:
        if row["is_plan_type"]:
            plan_groups.setdefault(row["plan_family"], []).append(row)
    for group in plan_groups.values():
        full_effective = [row for row in group
            if not row["is_amendment"]
            and not row["is_draft"]
            and row["effective_date"] is not None
            and row["effective_date"] <= as_of.isoformat()
        ]
        current_full = (
            max(full_effective, key=lambda item: (item["effective_date"], item["detail_id"] or ""))
            if full_effective
            else None
        )
        for row in group:
            if row["is_draft"]:
                row["plan_status"] = PlanStatus.DRAFT
            elif row["effective_date"] is None:
                row["plan_status"] = PlanStatus.UNDATED
            elif row["effective_date"] > as_of.isoformat():
                row["plan_status"] = PlanStatus.NOT_YET_EFFECTIVE
            elif not row["is_amendment"]:
                in_force = row is current_full
                row["plan_status"] = PlanStatus.EFFECTIVE if in_force else PlanStatus.SUPERSEDED
            elif current_full is None:
                row["plan_status"] = PlanStatus.EFFECTIVE
            elif row["effective_date"] < current_full["effective_date"]:
                row["plan_status"] = PlanStatus.SUPERSEDED
            else:
                row["plan_status"] = PlanStatus.EFFECTIVE
    rows = []
    for row in classified:
        if row["is_plan_type"]:
            status = row.get("plan_status", PlanStatus.UNDATED)
            issued = row["is_draft"] is False
            limitations = (
                "NGÚP public listing provides plan metadata and effective dates; "
                "machine-readable planning geometry and regulations are not uniformly "
                "published there."
            )
            if row["is_draft"]:
                limitations += " Proposed/draft document; not an effective plan."
            elif status == PlanStatus.SUPERSEDED:
                limitations += " Superseded by a later effective full plan."
            elif status == PlanStatus.UNDATED:
                limitations += " Effective date missing in the public listing."
            elif status == PlanStatus.NOT_YET_EFFECTIVE:
                limitations += " Effective date is after the as-of date."
        else:
            if row["is_draft"]:
                status = "draft_non_plan"
            elif (
                "studie" in row["document_type"].casefold()
                or "studie" in row["document_name"].casefold()
            ):
                status = "issued_study"
            else:
                status = "issued_supporting_document"
            issued = row["is_draft"] is False
            limitations = (
                "Non-plan planning documentation (study/supporting/analytical record); "
                "not included as an effective land-use plan."
            )
        rows.append(
            {
                "municipality_code": str(code),
                "municipality_name": municipality_name,
                "plan_document_id": row["detail_id"] or "",
                "plan_id": row["plan_family"] if row["is_plan_type"] else "",
                "plan_family": row["plan_family"],
                "plan_name": row["base_plan_name"] if row["is_plan_type"] else row["document_name"],
                "document_name": row["document_name"],
                "document_type": row["document_type"],
                "listing_section": row["listing_section"],
                "is_land_use_plan": bool(row["is_plan_type"]),
                "is_amendment": bool(row["is_amendment"]),
                "amendment_number": row["amendment_number"] or "",
                "issued_or_proposed": "issued" if issued else "proposed",
                "plan_status": status,
                "applicable_as_of": status == PlanStatus.EFFECTIVE,
                "effective_date": row["effective_date"],
                "valid_from": row["effective_date"],
                "valid_to": None,
                "supersedes_plan_id": None,
                "territorial_coverage_code": str(code),
                "territorial_coverage_name": municipality_name,
                "geometry_availability": "unavailable_in_ngup_public_listing",
                "machine_readable_dataset": "none_discovered_in_public_ngup_listing",
                "regulations_status": "unavailable_in_ngup_public_listing",
                "source_id": "ngup_document_search",
                "source_reference": row["detail_url"],
                "source_url": NGUP_DOCUMENTS_URL,
                "document_url": row["detail_url"],
                "source_reference_date": row["effective_date"],
                "temporal_compatibility": "not_applicable_document_effective_date",
                "status": Value.VALIDATED_WITH_LIMITATIONS,
                "limitations": limitations,
            }
        )
    return rows


def discover_ngup(
    code,
    municipality_name,
    cache,
    *,
    as_of,
    offline=False,
    refresh=False,
):
    """Discover official NGÚP planning documents for one municipality."""
    spec = source_spec("ngup_document_search")
    records = []
    index_record, index_path, index_failure = cached_fetch(
        "planning_ngup_index",
        NGUP_DOCUMENTS_URL,
        cache,
        offline=offline,
        refresh=refresh,
    )
    if index_record:
        records.append(index_record)
    namespace = NGUP_DEFAULT_NAMESPACE
    if index_path is not None:
        try:
            index_text = index_path.read_text(encoding="utf-8", errors="replace")
            match = re.search(
                r'name="(_?ngup_tpd_v2_INSTANCE_[^"]+)_territoryCode"', index_text
            )
            if match:
                namespace = match.group(1)
                if not namespace.startswith("_"):
                    namespace = f"_{namespace}"
        except OSError as error:
            index_failure = _failure("source_invalid", error)
    params = {
        "p_p_id": namespace.lstrip("_"),
        "p_p_lifecycle": "0",
        "p_p_state": "normal",
        "p_p_mode": "view",
        f"{namespace}_territoryCode": str(code),
        f"{namespace}_territoryParamName": "codeMunicipality",
        f"{namespace}_searchTerms": str(code),
        f"{namespace}_submitSearch": "",
    }
    url = f"{NGUP_DOCUMENTS_URL}?{urlencode(params)}"
    record, path, failure = cached_fetch(
        f"planning_ngup_documents_{code}",
        url,
        cache,
        offline=offline,
        refresh=refresh,
    )
    if record:
        records.append(record)
    analytical = {
        "source_id": "ngup_document_search",
        "provider": spec["provider"],
        "family": spec["family"],
        "url": spec["url"],
        "query_url": NGUP_DOCUMENTS_URL,
        "dataset_reference_date": None,
        "reference_date_status": "registry_listing_retrieved_date_not_document_date",
        "crs": "not_applicable",
        "license": spec["license"],
        "license_url": spec["license_url"],
        "limitations": spec["limitations"],
        "status": Coverage.AVAILABLE if failure is None else Coverage.UNAVAILABLE,
    }
    if failure is not None:
        analytical["failure_class"] = failure["reason_class"]
        analytical["sha256"] = None
        analytical["raw_document_count"] = None
        return {
            "status": Value.UNAVAILABLE,
            "failure": failure,
            "documents": [],
            "records": records,
            "analytical": analytical,
            "index_failure": index_failure,
        }
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        if "Dokumenty obcí" not in text and "docTypeTabs" not in text:
            raise ValueError("NGÚP response is not the expected document listing page")
        raw_documents = parse_ngup_documents(text)
        documents = classify_ngup_documents(
            raw_documents,
            code=code,
            municipality_name=municipality_name,
            as_of=as_of,
        )
    except (OSError, ValueError) as error:
        failure = _failure(_failure_class(error), error)
        analytical["status"] = Value.UNAVAILABLE
        analytical["failure_class"] = failure["reason_class"]
        analytical["sha256"] = None
        analytical["raw_document_count"] = None
        return {
            "status": Value.UNAVAILABLE,
            "failure": failure,
            "documents": [],
            "records": records,
            "analytical": analytical,
            "index_failure": index_failure,
        }
    analytical.update(
        {
            "sha256": _canonical_sha256({"documents": raw_documents}),
            "cache_object_sha256": [item["sha256"] for item in records],
            "version": "NGÚP public document registry listing v2",
            "raw_document_count": len(raw_documents),
            "document_count": len(documents),
        }
    )
    return {
        "status": Coverage.AVAILABLE,
        "failure": None,
        "documents": documents,
        "records": records,
        "analytical": analytical,
        "index_failure": index_failure,
    }


def bpej_classification_for_date(as_of):
    """Return the official BPEJ protection-class table applicable on as_of."""
    payload, mapping = bpej_classification()
    effective_from = date.fromisoformat(str(payload["legal_effective_from"]))
    effective_to_raw = payload.get("legal_effective_to")
    effective_to = date.fromisoformat(str(effective_to_raw)) if effective_to_raw else None
    if as_of < effective_from:
        return {
            "payload": payload,
            "mapping": {},
            "status": "no_applicable_classification_table_for_date",
            "legal_effective_from": payload["legal_effective_from"],
            "legal_effective_to": effective_to.isoformat() if effective_to else None,
        }
    if effective_to is not None and as_of > effective_to:
        return {
            "payload": payload,
            "mapping": {},
            "status": "classification_table_expired_for_date",
            "legal_effective_from": payload["legal_effective_from"],
            "legal_effective_to": effective_to.isoformat(),
        }
    return {
        "payload": payload,
        "mapping": mapping,
        "status": "applicable_classification_table",
        "legal_effective_from": payload["legal_effective_from"],
        "legal_effective_to": effective_to.isoformat() if effective_to else None,
    }


def _bpej_epoch_date(raw):
    if raw is None:
        return None, "missing"
    if isinstance(raw, bool):
        return None, "malformed_date"
    text = str(raw).strip()
    if not text:
        return None, "missing"
    try:
        number = float(text)
    except (TypeError, ValueError):
        return None, "malformed_date"
    if not (number == number and abs(number) != float("inf")):
        return None, "malformed_date"
    try:
        return datetime.fromtimestamp(number / 1000, tz=UTC).date(), "valid"
    except (TypeError, ValueError, OSError, OverflowError):
        return None, "malformed_date"


def bpej_feature_class(feature, mapping, as_of):
    """Return BPEJ code, class and validated validity for one RÚIAN BPEJ feature.

    Unknown, malformed and inverted validity intervals are never treated as
    unbounded validity.  They remain explicitly not applicable as of the date.
    """
    props = feature.get("properties") or {}
    code = str(props.get("nazev") or "").strip()
    level = mapping.get(code) if mapping else None
    valid_from, from_status = _bpej_epoch_date(props.get("platiod"))
    valid_to, to_status = _bpej_epoch_date(props.get("platido"))
    if from_status == "malformed_date" or to_status == "malformed_date":
        validity_status = "malformed_date"
        valid_as_of = False
    elif from_status == Value.MISSING:
        validity_status = "missing_start_date"
        valid_as_of = False
    elif valid_to is not None and valid_to < valid_from:
        validity_status = "inverted_interval"
        valid_as_of = False
    elif to_status == Value.MISSING:
        validity_status = (
            "valid_open_ended_interval"
            if valid_from <= as_of
            else "outside_validity_interval"
        )
        valid_as_of = valid_from <= as_of
    elif valid_from <= as_of <= valid_to:
        validity_status = "valid_as_of"
        valid_as_of = True
    else:
        validity_status = "outside_validity_interval"
        valid_as_of = False
    return {
        "bpej_code": code,
        "protection_class": level if valid_as_of else None,
        "mapped_protection_class": level,
        "valid_from": valid_from.isoformat() if valid_from else None,
        "valid_to": valid_to.isoformat() if valid_to else None,
        "platiod_raw": props.get("platiod"),
        "platido_raw": props.get("platido"),
        "validity_status": validity_status,
        "valid_as_of": bool(valid_as_of),
    }
