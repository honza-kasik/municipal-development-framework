"""Shared components extracted from strategic framework."""

import csv
import hashlib
import re

CLASSIFICATIONS = {
    "observed",
    "reconstructed_estimate",
    "calculated_observation",
    "scenario_result",
    "hypothesis",
    "conditional_fiscal_threshold",
    "normative_choice",
}


def sha(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def read_csv(path):
    with path.open(newline="") as file:
        return list(csv.DictReader(file))


def matches(row, **values):
    return all(row.get(key) == value for key, value in values.items())


def select(rows, **values):
    matches_ = [r for r in rows if matches(r, **values)]
    if len(matches_) != 1:
        raise ValueError(f"Expected one source record for {values}, got {len(matches_)}")
    return matches_[0]


def metric(value, unit, period, kind, source, selector):
    if kind not in CLASSIFICATIONS:
        raise ValueError(f"Unknown evidence class {kind}")
    return {
        "value": value,
        "unit": unit,
        "reference_period": period,
        "classification": kind,
        "source": f"exports/{source}.csv",
        "selector_or_calculation": selector,
    }


def validate(cfg, registry, numbers, plan):
    evidence = {r["id"] for r in registry["findings"] + registry["hypotheses"]}
    hypotheses = {r["id"] for r in registry["hypotheses"]}
    objects = {
        "diagnoses": "DX",
        "alternatives": "ALT",
        "objectives": "OBJ",
        "measures": "M",
        "normative_choices": "N",
    }
    all_ids = set()
    for name, prefix in objects.items():
        for key in cfg[name]:
            if not re.fullmatch(rf"{prefix}-\d{{2}}", key) or key in all_ids:
                raise ValueError(f"Invalid strategic identifier {key}")
            all_ids.add(key)
    references = {
        "evidence": evidence,
        "supports": evidence,
        "counterevidence": evidence,
        "counter": evidence,
        "hypothesis": hypotheses,
        "objectives": cfg["objectives"],
        "normative_choices": cfg["normative_choices"],
        "dependencies": cfg["dependencies"],
        "alternative_objectives": cfg["objectives"],
        "baselines": numbers,
    }
    for collection in objects:
        for ident, record in cfg[collection].items():
            for field, universe in references.items():
                if field in record and (
                    not record[field]
                    or len(record[field]) != len(set(record[field]))
                    or set(record[field]) - set(universe)
                ):
                    raise ValueError(f"{ident} has invalid {field}")
            if any(k in record for k in ("numeric_target", "target_value", "target")):
                raise ValueError(
                    f"{ident} must record target-setting requirements, without a target"
                )
    for ident, record in cfg["objectives"].items():
        if record["diagnosis"] not in cfg["diagnoses"]:
            raise ValueError(f"{ident} has unknown diagnosis")
        for field in ("outcome_indicator", "delivery_indicator", "target_setting"):
            if not record[field]:
                raise ValueError(f"{ident} lacks {field}")
    for ident, measure in cfg["measures"].items():
        if (
            not measure["stop_condition"]
            or not measure["objectives"]
            or not measure["counterevidence"]
        ):
            raise ValueError(f"{ident} needs objectives, counterevidence and a stop condition")
        if measure["priority"] not in {
            "robust",
            "enabling",
            "conditional_investment",
            "evidence_required",
            "unsupported",
        }:
            raise ValueError(f"{ident} has unsupported priority")
    if set(cfg["objectives"]) != {o for m in cfg["measures"].values() for o in m["objectives"]}:
        raise ValueError("An objective has no measure")
    if cfg["preferred_alternative"] not in cfg["alternatives"]:
        raise ValueError("Preferred alternative must be one of the tested alternatives")
    if any(v["status"] != "proposed_for_discussion" for v in cfg["normative_choices"].values()):
        raise ValueError("Normative choices must remain proposals")
    if any(
        cfg["dependencies"].get(gap, {}).get("status") != "unresolved"
        for gap in cfg.get("critical_prerequisites", ())
    ):
        raise ValueError(
            "A critical implementation prerequisite was lost or resolved without evidence"
        )
    if any(k.startswith("ET.") and k not in plan["dependencies"] for k in cfg["dependencies"]):
        raise ValueError("Unrecognised statutory dependency")


def dependencies(cfg, plan):
    for ident, row in cfg["dependencies"].items():
        areas = [
            area_id
            for area_id, area in plan["areas"].items()
            if any(
                r["dependency_id"] == ident for r in area["planning_prerequisites"]["dependencies"]
            )
        ]
        source = plan["dependencies"].get(ident)
        yield {
            "id": ident,
            **row,
            "responsible_institutions": " | ".join(row["responsible_institutions"]),
            "affected_area_ids": " | ".join(sorted(areas)),
            "linked_area_records": len(areas) if source else None,
            "source": " | ".join(r["url"] for r in source["references"])
            if source
            else "exports/fiscal_decision_evidence_matrix.csv",
        }


def decisions(cfg):
    for measure_id, measure in cfg["measures"].items():
        for objective in measure["objectives"]:
            obj = cfg["objectives"][objective]
            gaps = " | ".join(
                dep
                for dep in measure["dependencies"]
                if cfg["dependencies"][dep]["status"] == "unresolved"
            )
            yield {
                "measure": measure_id,
                "objective": objective,
                "diagnosis": obj["diagnosis"],
                "proposed_priority": measure["priority"],
                "normative_choices": " | ".join(obj["normative_choices"]),
                "contribution": measure["contribution"],
                "implementation_prerequisites": gaps,
                "conditions_to_stop": measure["stop_condition"],
                "financial_implications": measure["financial_implications"],
                "implementation_decision": "not_approved",
            }


def matrix(cfg, registry):
    lookup = {r["id"]: r for r in registry["findings"] + registry["hypotheses"]}
    for m_id, measure in cfg["measures"].items():
        for o_id in measure["objectives"]:
            obj = cfg["objectives"][o_id]
            diagnosis = cfg["diagnoses"][obj["diagnosis"]]
            for stage, record in (
                ("diagnosis", diagnosis),
                ("objective", obj),
                ("measure", measure),
            ):
                groups = (
                    ("supports", record.get("evidence", record.get("supports", []))),
                    ("counterevidence", record.get("counterevidence", record.get("counter", []))),
                    ("hypothesis", record.get("hypothesis", [])),
                )
                for relation, evidence in groups:
                    for identity in evidence:
                        row = lookup[identity]
                        yield {
                            "evidence_id": identity,
                            "source_class": row["evidence_type"],
                            "relationship": relation,
                            "stage": stage,
                            "diagnosis": obj["diagnosis"],
                            "objective": o_id,
                            "measure": m_id,
                            "expected_outcome": obj["outcome"],
                            "support_limit": row["methodological_limitations"],
                            "outcome_status": "normative_desired_outcome",
                        }
