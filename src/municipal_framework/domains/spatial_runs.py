"""The check of a finished run that all domains with map outputs share."""

from pathlib import Path

from municipal_framework.regulation_review import REVIEW_CONTRACT_VERSION
from municipal_framework.run_candidates import (
    EXECUTION_METADATA_FILE,
    municipality_identity,
    read_json,
    same_municipality,
)
from municipal_framework.status_rules import Value

METADATA_FILES = {
    "evidence.json",
    "validation.json",
    "parameters.json",
    "sources.json",
    "run_identity.json",
    "geospatial_contract.json",
    "report.md",
}
AUTHORITATIVE = {Value.VALIDATED, Value.VALIDATED_WITH_LIMITATIONS}

# Names under which the runs record their input runs.
DEPENDENCY_NAMES = {
    "spatial": "spatial",
    "spatial_8a": "spatial",
    "spatial_planning": "spatial-planning",
    "spatial-planning": "spatial-planning",
    "housing_demand": "housing-demand",
    "housing-demand": "housing-demand",
}
SPATIAL_DOMAINS = ("spatial", "spatial-planning", "spatial-capacity")


def _object(value):
    return value if isinstance(value, dict) else {}


def identity_parameters(identity):
    """The parameters that the identity of the run repeats."""
    return _object(_object(identity).get("parameters"))


def run_identity(result_dir):
    path = result_dir / "run_identity.json"
    return read_json(path) if path.is_file() else {}


def dependencies_in_sources(result_dir):
    """Fingerprints of the input runs from the record of sources."""
    path = result_dir / "sources.json"
    items = _object(read_json(path)).get("dependency_fingerprints") if path.is_file() else None
    return {
        DEPENDENCY_NAMES[str(name)]: item["fingerprint"]
        for name, item in (items or {}).items()
        if str(name) in DEPENDENCY_NAMES and isinstance(item, dict) and item.get("fingerprint")
    }


def recorded_inputs(parameters, result_dir):
    """Fingerprints of the input runs from every record of the run; the first one counts."""
    recorded = {}
    for record in (parameters, identity_parameters(run_identity(result_dir))):
        for name, item in _object(record.get("dependencies")).items():
            digest = item if isinstance(item, str) else _object(item).get("analytical_fingerprint")
            if digest and str(name) in DEPENDENCY_NAMES:
                recorded.setdefault(DEPENDENCY_NAMES[str(name)], digest)
    return recorded or dependencies_in_sources(result_dir)


def recorded_inventories(candidate):
    """Checksums of the files of each input run, as the run recorded them."""
    places = (
        candidate.get("upstream_dependency_metadata"),
        _object(candidate.get("parameters")).get("dependencies"),
        identity_parameters(candidate.get("identity")).get("dependencies"),
    )
    for place in places:
        found = {
            DEPENDENCY_NAMES.get(str(name), str(name)): dict(item["analytical_files"])
            for name, item in _object(place).items()
            if _object(_object(item).get("analytical_files"))
        }
        if found:
            return found
    return {}


def _layer_files(spec):
    return spec["files"] if isinstance(spec.get("files"), dict) else spec


def _checked_layer_files(kind, name, spec):
    if not isinstance(spec, dict):
        raise ValueError(f"{kind} geospatial_contract layer is invalid: {name!r}")
    files = _layer_files(spec)
    metric, web = files.get("metric"), files.get("web")
    if not metric or not web:
        raise ValueError(f"{kind} geospatial layer {name!r} lacks metric/web files")
    names = Path(str(metric)).name, Path(str(web)).name
    if names != (str(metric), str(web)):
        raise ValueError(f"{kind} geospatial layer {name!r} uses unsafe artifact path")
    if not names[0].endswith(".parquet") or not names[1].endswith(".geojson"):
        raise ValueError(f"{kind} geospatial layer {name!r} has unsupported artifact formats")
    return names


def _expected_files(kind, contract):
    """Files that the contract about map outputs promises."""
    datasets, layers = contract.get("datasets"), contract.get("layers")
    if not isinstance(datasets, dict) or not datasets:
        raise ValueError(f"{kind} geospatial_contract lacks datasets")
    if not isinstance(layers, dict) or not layers:
        raise ValueError(f"{kind} geospatial_contract lacks layers")
    expected = set(METADATA_FILES)
    for name, spec in sorted(datasets.items()):
        if not isinstance(name, str) or not name.endswith(".csv") or not isinstance(spec, dict):
            raise ValueError(f"{kind} geospatial_contract dataset entry is invalid: {name!r}")
        expected.add(name)
    for name, spec in sorted(layers.items()):
        expected.update(_checked_layer_files(kind, name, spec))
    return expected


def _checked_contract(kind, version, run_dir, result_dir):
    path = result_dir / "geospatial_contract.json"
    if not path.is_file():
        raise ValueError(f"{kind} run lacks geospatial_contract.json: {run_dir}")
    contract = read_json(path)
    if not isinstance(contract, dict):
        raise ValueError(f"{kind} geospatial_contract must be an object: {run_dir}")
    for key, label in (
        ("contract_version", "contract version"),
        ("analytical_contract_version", "analytical contract version"),
    ):
        declared = str(contract.get(key) or "")
        if declared != version:
            raise ValueError(
                f"{kind} geospatial {label} {declared!r} is unsupported; expected {version!r}"
            )
    crs = _object(contract.get("crs"))
    if crs.get("analysis") != "EPSG:5514":
        raise ValueError(f"{kind} geospatial contract lacks EPSG:5514 analytical CRS")
    web_crs = str(crs.get("web_geojson") or "").upper()
    if "EPSG:4326" not in web_crs and "CRS84" not in web_crs:
        raise ValueError(f"{kind} geospatial contract lacks EPSG:4326/CRS84 web CRS")
    return contract


def _is_authoritative(consumption):
    statuses = consumption.get("authoritative_statuses") or []
    return AUTHORITATIVE <= {str(item) for item in statuses if str(item).strip()}


def _check_reviewed_plan(kind, review_key, run_dir, contract, validation):
    """Checks of the domains that work with the regulations of a land-use plan."""
    review = validation.get(review_key)
    current = _object(review).get("contract_version") == REVIEW_CONTRACT_VERSION
    if review is not None and not current:
        raise ValueError(f"{kind} regulation citation review contract requires a rerun")
    if validation.get("hard_failure_checks"):
        raise ValueError(f"{kind} run records hard validation failures: {run_dir}")
    consumption = validation.get("consumption_contract")
    if not isinstance(consumption, dict):
        raise ValueError(f"{kind} validation lacks authoritative consumption contract: {run_dir}")
    if not _is_authoritative(consumption):
        raise ValueError(f"{kind} consumption contract is not authoritative: {run_dir}")
    declared = contract.get("consumption_contract")
    if not isinstance(declared, dict):
        raise ValueError(
            f"{kind} geospatial contract lacks authoritative consumption contract: {run_dir}"
        )
    if not _is_authoritative(declared):
        raise ValueError(
            f"{kind} geospatial contract consumption contract is not authoritative: {run_dir}"
        )
    for marker in ("validation_passed", "success", "consumer_usable"):
        if marker in validation and not validation.get(marker):
            raise ValueError(f"{kind} validation {marker} conflicts with success state: {run_dir}")


def _checked_validation(kind, accepted, run_dir, result_dir, state):
    if state not in accepted:
        raise ValueError(f"{kind} run state {state!r} is not reusable: {run_dir}")
    validation = read_json(result_dir / "validation.json")
    if not isinstance(validation, dict):
        raise ValueError(f"{kind} validation.json must be an object: {run_dir}")
    if validation.get("status") != state:
        raise ValueError(
            f"{kind} checkpoint state {state!r} conflicts with validation status "
            f"{validation.get('status')!r}: {run_dir}"
        )
    return validation


def _checked_evidence(kind, run_dir, result_dir, state):
    evidence = read_json(result_dir / "evidence.json")
    if evidence.get("status") not in (None, state):
        raise ValueError(f"{kind} evidence status conflicts with checkpoint state: {run_dir}")
    if not isinstance(evidence.get("findings"), list):
        raise ValueError(f"{kind} evidence lacks findings list: {run_dir}")
    return evidence


def _check_versions(kind, version, parameters, identity):
    for key, label in (
        ("output_contract_version", "output"),
        ("analytical_contract_version", "analytical"),
    ):
        if str(parameters.get(key) or "") != version:
            raise ValueError(f"{kind} parameters {label} contract version is unsupported")
    declared = _object(identity.get("contract"))
    for prefix in ("analytical", "spatial_output", "planning_output", "capacity_output"):
        key = f"{prefix}_contract_version"
        if declared.get(key) is not None and str(declared[key]) != version:
            raise ValueError(f"{kind} identity contract {key} is unsupported: {declared[key]!r}")


def _checked_municipality(kind, run_dir, result_dir, contract, payloads):
    municipality = municipality_identity(kind, result_dir)
    for name, payload in payloads.items():
        other = _object(payload).get("municipality")
        if not isinstance(other, dict) or not same_municipality(other, municipality):
            raise ValueError(f"{kind} run {name}.json municipality identity mismatch")
    declared = _object(contract.get("municipality"))
    if declared.get("code") and not same_municipality(declared, municipality):
        raise ValueError(f"{kind} geospatial contract municipality identity mismatch")
    return municipality


def _artifact_metadata(contract):
    """What the contract says about the map outputs, without paths."""
    consumption = contract.get("consumption_contract")
    layers = {
        name: {
            key: Path(str(value)).name if key in {"metric", "web"} else value
            for key, value in _layer_files(spec).items()
        }
        for name, spec in sorted(contract["layers"].items())
    }
    return {
        "contract_version": str(contract["contract_version"]),
        "analytical_contract_version": str(contract["analytical_contract_version"]),
        "crs": contract["crs"],
        "layers": layers,
        "datasets": sorted(contract["datasets"]),
        "usability": contract.get("layer_usability_contract") or consumption or {},
        "forbidden_interpretations": _object(consumption).get("forbidden_interpretations"),
    }


def _analytical_files(kind, contract, files, execution_name):
    expected = _expected_files(kind, contract)
    analytical = {name: digest for name, digest in files.items() if name != execution_name}
    if set(analytical) != expected:
        raise ValueError(
            f"{kind} analytical inventory differs from geospatial contract: "
            f"missing={sorted(expected - set(analytical))}; "
            f"unexpected={sorted(set(analytical) - expected)}"
        )
    return analytical


def _checked_records(kind, domain_contract, run_dir, result_dir, state, contract, review_key):
    """The records of the run, consistent with each other and with the contract."""
    accepted = domain_contract["accepted_states"]
    validation = _checked_validation(kind, accepted, run_dir, result_dir, state)
    if review_key:
        _check_reviewed_plan(kind, review_key, run_dir, contract, validation)
    evidence = _checked_evidence(kind, run_dir, result_dir, state)
    parameters = read_json(result_dir / "parameters.json")
    identity = read_json(result_dir / "run_identity.json")
    sources = read_json(result_dir / "sources.json")
    if not isinstance(parameters, dict) or not isinstance(identity, dict):
        raise ValueError(f"{kind} parameters/run_identity must be objects: {run_dir}")
    _check_versions(kind, domain_contract["analytical_contract_version"], parameters, identity)
    stated = {"parameters": parameters, "validation": validation, "evidence": evidence}
    municipality = _checked_municipality(kind, run_dir, result_dir, contract, stated)
    return {
        **stated,
        "identity": identity,
        "sources": _object(sources),
        "municipality": municipality,
    }


def checked_run(kind, domain_contract, run_dir, checkpoint, result_dir, files, review_key=None):
    """A verified run with map outputs in the form that the composition uses."""
    version = domain_contract["analytical_contract_version"]
    contract = _checked_contract(kind, version, run_dir, result_dir)
    execution_name = checkpoint.get("execution_metadata_file") or EXECUTION_METADATA_FILE
    analytical_files = _analytical_files(kind, contract, files, execution_name)
    state = checkpoint.get("state")
    records = _checked_records(
        kind, domain_contract, run_dir, result_dir, state, contract, review_key
    )
    fingerprint = checkpoint.get("analytical_fingerprint") or checkpoint.get("fingerprint")
    if records["identity"].get("analytical_fingerprint") not in (None, fingerprint):
        raise ValueError(
            f"{kind} identity analytical fingerprint differs from checkpoint: {run_dir}"
        )
    return {
        "kind": kind,
        "path": Path(run_dir),
        "result_dir": result_dir,
        "checkpoint": checkpoint,
        **records,
        "fingerprint": fingerprint,
        "analytical_fingerprint": fingerprint,
        "state": state,
        "validation_status": records["validation"].get("status"),
        "contract_version": version,
        "analytical_contract_version": version,
        "output_contract_version": version,
        "geospatial_contract": contract,
        "analytical_files": analytical_files,
        "analytical_files_contract": "checkpoint_analytical_files_excluding_execution_metadata",
        "execution_metadata_file": execution_name,
        "file_count": len(files),
        "geospatial_artifact_metadata": _artifact_metadata(contract),
    }


def map_outputs(candidate):
    """The map outputs of the run as the composition lists them; None when it has none."""
    metadata = candidate.get("geospatial_artifact_metadata")
    contract = candidate.get("geospatial_contract") or {}
    if not metadata:
        return None
    analytical_files = candidate.get("analytical_files") or {}
    layers = {}
    for name, spec in sorted((contract.get("layers") or {}).items()):
        if not isinstance(spec, dict):
            continue
        files = spec.get("files") if isinstance(spec.get("files"), dict) else spec
        layer_entry = {}
        for key, value in sorted(files.items()):
            if key not in {"metric", "web"}:
                continue
            file_name = Path(str(value)).name
            layer_entry[key] = {
                "file": file_name,
                "sha256": analytical_files.get(file_name),
            }
        layers[name] = layer_entry
    datasets = {}
    for name in sorted((contract.get("datasets") or {}).keys()):
        datasets[name] = {"file": name, "sha256": analytical_files.get(name)}
    parameters = candidate.get("parameters") or {}
    source_dates = (
        parameters.get("spatial_reference_dates")
        or (candidate.get("validation") or {}).get("spatial_reference_dates")
        or {}
    )
    if not source_dates:
        derived_dates = {}
        if candidate.get("kind") == "spatial-planning" and candidate.get("as_of"):
            derived_dates["planning_as_of"] = candidate.get("as_of")
            if candidate.get("local_inputs"):
                derived_dates["local_adapter_inputs"] = "sha256_verified_per_adapter"
        if candidate.get("kind") == "spatial-capacity" and candidate.get("planning_as_of"):
            derived_dates["planning_as_of"] = candidate.get("planning_as_of")
            metadata_dependencies = candidate.get("upstream_dependency_metadata") or {}
            planning_meta = metadata_dependencies.get("spatial-planning") or {}
            if planning_meta.get("as_of"):
                derived_dates["planning_dependency_as_of"] = planning_meta.get("as_of")
            if candidate.get("local_inputs"):
                derived_dates["capacity_assumptions_inputs"] = "sha256_verified_per_adapter"
        source_dates = derived_dates
    return {
        "contract_file": "geospatial_contract.json",
        "contract_sha256": analytical_files.get("geospatial_contract.json"),
        "contract_version": metadata.get("contract_version"),
        "analytical_contract_version": metadata.get("analytical_contract_version"),
        "crs": metadata.get("crs"),
        "layers": layers,
        "datasets": datasets,
        "source_reference_dates": source_dates,
        "snapshot_or_as_of": (
            candidate.get("snapshot")
            or candidate.get("as_of")
            or candidate.get("planning_as_of")
        ),
        "field_level_source_dates_preserved_in": "upstream datasets and sources.json",
        "upstream_geospatial_validity_status": candidate.get("validation_status")
        or candidate.get("state"),
        "composition_usability_status": "provenance_only_not_analytical_consumer_value",
        "consumable_as_metric": False,
        "provenance_only": True,
        "usability_status": candidate.get("validation_status") or candidate.get("state"),
        "usability_metadata": metadata.get("usability") or {},
        "forbidden_interpretations": metadata.get("forbidden_interpretations") or [],
    }
