# ruff: noqa: E501
"""Reader inventory of plan-area categories and the modelled capacity areas.

Pure data layer for the capacity page: it reads admitted spatial-capacity
findings only, keeps unavailable values as None (never zero) and records the
evidence IDs behind every number so the publication can register claims.
"""

from __future__ import annotations

import re
from collections import defaultdict

from municipal_framework.status_rules import Coverage, Value

SECTION_ANCHOR = "plochy-v-kapacite"
AREA_TABLE_ID = "kapacita-plochy-tabulka"
CONDITIONS_ANCHOR = "podminky-ploch"
CSV_PATH = "data/kapacita-plochy.csv"

# (category, reader label, explanation, counts towards capacity)
CATEGORIES = (
    (
        "designated_development",
        "Zastavitelné plochy pro bydlení",
        "Nové plochy, které územní plán určuje k zastavění a kde obecně dovoluje bydlení. Počítají se do kapacity.",
        True,
    ),
    (
        "redevelopment_transformation",
        "Plochy přestavby pro bydlení",
        "Už využívaná území určená k přestavbě, kde je bydlení přípustné. Počítají se do kapacity; část nových bytů může jen nahradit stávající.",
        True,
    ),
    (
        "mixed_use_residential",
        "Smíšené plochy s ověřenou etapou",
        "Smíšené plochy, u kterých je ověřeno, že jde o rozvoj s bydlením. Počítají se do kapacity.",
        True,
    ),
    (
        "existing_stabilized_residential",
        "Stávající obytná zástavba",
        "Dnešní zástavba, kterou plán nemění (stabilizované plochy). Novou kapacitu u ní model nepočítá; případné dostavby proluk neodhaduje.",
        False,
    ),
    (
        "conditional_restriction_not_modelled",
        "Bydlení jen za podmínek nebo výjimečně",
        "Plochy, kde regulativ připouští bydlení jen podmíněně nebo výjimečně (například veřejná prostranství, doprava, technická infrastruktura). Podmínky nelze převést na počet bytů, proto je model nepočítá.",
        False,
    ),
    (
        "not_residential_eligible",
        "Bydlení není přípustné",
        "Plochy, kde regulativ bydlení nepřipouští (například zemědělské, lesní, vodní nebo výrobní plochy). Do kapacity se nepočítají.",
        False,
    ),
    (
        "territorial_reserve",
        "Územní rezervy",
        "Plochy chráněné pro možné budoucí využití; dnes se v nich stavět nesmí. Do kapacity se nepočítají.",
        False,
    ),
    (
        "unknown_residential_eligibility",
        "Přípustnost bydlení neověřena",
        "Plochy, u kterých nelze z ověřených regulativů určit, zda je bydlení přípustné. Do kapacity se nepočítají.",
        False,
    ),
    (
        "other_residential_designation",
        "Jiné obytné vymezení",
        "Obytné plochy, které nespadají do žádné z modelovaných kategorií. Do kapacity se nepočítají.",
        False,
    ),
    (
        "excluded_not_effective_plan",
        "Mimo účinný územní plán",
        "Plochy z neúčinných, navržených nebo nahrazených dokumentů. Do kapacity se nikdy nepočítají.",
        False,
    ),
)
CATEGORY_LABELS = {key: label for key, label, _, _ in CATEGORIES}

AREA_TYPE_LABELS = {
    "designated_development": "zastavitelná",
    "redevelopment_transformation": "přestavba",
    "mixed_use_residential": "smíšená",
}

REGULATION_STATUS_LABELS = {
    "verified_rule": "ověřené, nezapočtené",
    "not_supplied_unverified": "neověřené",
}

RULE_CONDITIONALITY_LABELS = {
    "conditional_on_unmodelled_area_specific_conditions": "ověřené, nezapočtené",
    "conditional_on_unverified_area_specific_coverage": "neověřené",
    "conditional_on_unresolved_area_specific_rules": "nevyjasněné",
    "conditional_on_limited_regulation_evidence": "doložené jen zčásti",
    "verified_general_functional_eligibility": "jen obecná pravidla",
    "verified_general_functional_eligibility_only": "jen obecná pravidla",
}
RULE_CONDITIONALITY_EXPLANATIONS = {
    "ověřené, nezapočtené": "podmínky jsou ověřené z textu plánu, ale model je do počtu bytů nepřevádí",
    "neověřené": "podmínky nebyly dodány ani ověřeny a výpočet vychází jen z obecných pravidel plochy",
    "nevyjasněné": "pravidla ke konkrétní ploše se nepodařilo jednoznačně přiřadit (podklady si odporují), proto se k nim nepřihlíží",
    "doložené jen zčásti": "pravidla plochy jsou doložena jen omezeně",
    "jen obecná pravidla": "pro plochu platí jen obecná pravidla funkčního využití",
}

# Condition types use snake_case; plan identifiers (SU-5-b-2, PS.A1, ET.02) do not.
_CONDITION_TYPE_TOKEN = re.compile(r"^[a-z]+(?:_[a-z]+)*$")

CONDITION_TYPE_LABELS = {
    "area_specific_height_limit_condition": "výšková hladina",
    "spatial_restriction_text": "prostorové omezení",
    "development_sequencing": "pořadí výstavby (etapizace)",
    "area_specific_sequencing_condition": "pořadí výstavby (etapizace)",
    "area_specific_sequencing_prerequisite_reference": "podmíněno využitím jiné plochy",
    "area_specific_planning_agreement_condition": "plánovací smlouva",
    "planning_agreement_reference": "plánovací smlouva",
    "required_planning_study": "územní studie",
    "area_specific_regulation_condition": "podmínka regulativu",
}

AREA_FIELDS = {
    "OPPORTUNITY-TYPE": "opportunity_type",
    "FUNCTIONAL-USE": "functional_use",
    "FUNCTIONAL-USE-CODE": "functional_use_code",
    "AREA-SPECIFIC-REGULATION-STATUS": "regulation_status",
    "RULE-CONDITIONALITY": "rule_conditionality",
    "GROSS-DESIGNATED-AREA": "gross_area_m2",
    "UNIQUE-ALLOCATED-AREA": "unique_area_m2",
    "GROSS-NEW-STOCK": "gross_new_central",
    "GROSS-NEW-STOCK-LOW": "gross_new_low",
    "GROSS-NEW-STOCK-HIGH": "gross_new_high",
    "ADDITIONAL-DWELLINGS": "additional_exact",
    "ADDITIONAL-LOWER-BOUND": "additional_lower",
    "ADDITIONAL-UPPER-BOUND": "additional_upper",
}


def _cell(finding):
    if finding is None or not finding.get("usable") or finding.get("value") in (None, ""):
        return {"value": None, "ids": [], "status": Value.UNAVAILABLE}
    return {
        "value": finding["value"],
        "ids": [finding["id"]],
        "status": finding.get("consumption_status") or finding.get("status"),
    }


def _original(finding):
    return str(finding.get("original_id") or finding.get("id") or "").split(":", 1)[-1]


def _area_key(spatial_reference):
    reference = str(spatial_reference or "")
    return reference.split("plan_area:", 1)[1] if reference.startswith("plan_area:") else ""


def capacity_coverage_data(findings, functional_use_names=None, total_plan_areas=None):
    """Category inventory, modelled-area list and area conditions from findings."""
    names = dict(functional_use_names or {})
    by_original = {}
    for finding in findings:
        if finding.get("domain") not in (None, "spatial-capacity"):
            continue
        by_original[_original(finding)] = finding

    categories = []
    for key, label, explanation, counted in CATEGORIES:
        base = f"INV-CATEGORY-{key.upper()}"
        count = _cell(by_original.get(base))
        gross = _cell(by_original.get(f"{base}-GROSS-AREA"))
        known = _cell(by_original.get(f"{base}-GROSS-AREA-KNOWN-COUNT"))
        unique = _cell(by_original.get(f"{base}-UNIQUE-AREA"))
        if base not in by_original:
            continue
        categories.append(
            {
                "key": key,
                "label": label,
                "explanation": explanation,
                "counted": counted,
                "count": count,
                "gross_area": gross,
                "gross_known": known,
                "unique_area": unique,
                "gross_partial": (
                    count["value"] is not None
                    and known["value"] is not None
                    and known["value"] < count["value"]
                ),
            }
        )
    counts = [
        entry["count"]["value"]
        for entry in categories
        if entry["key"] != "excluded_not_effective_plan"
    ]
    category_total = sum(counts) if counts and None not in counts else None

    # Functional-use breakdown from the grouped coverage rows.
    breakdown = defaultdict(lambda: defaultdict(lambda: {"value": 0, "ids": []}))
    breakdown_complete = True
    for finding in findings:
        if finding.get("kind") != "opportunity_coverage" or finding.get("field") != "count":
            continue
        if not finding.get("usable") or finding.get("value") is None:
            breakdown_complete = False
            continue
        parts = str(finding.get("row_key") or "").split("|")
        if len(parts) < 3:
            breakdown_complete = False
            continue
        cell = breakdown[parts[0]][parts[2]]
        cell["value"] += int(finding["value"])
        cell["ids"].append(finding["id"])
    breakdown_rows = []
    for entry in categories:
        groups = breakdown.get(entry["key"]) or {}
        group_sum = sum(item["value"] for item in groups.values())
        if entry["count"]["value"] is None or group_sum != entry["count"]["value"]:
            breakdown_complete = False
        for code, item in sorted(groups.items(), key=lambda pair: (-pair[1]["value"], pair[0])):
            breakdown_rows.append(
                {
                    "category": entry["key"],
                    "category_label": entry["label"],
                    "code": code,
                    "name": names.get(code) or "",
                    "value": item["value"],
                    "ids": sorted(item["ids"]),
                }
            )

    # Modelled areas: one record per plan area from RES-AREA findings.
    areas = {}
    for finding in findings:
        if finding.get("kind") != "area_capacity":
            continue
        original = _original(finding)
        if not original.startswith("RES-AREA-"):
            continue
        suffix = original.split("-", 3)[-1]
        field = AREA_FIELDS.get(suffix)
        if field is None:
            continue
        key = _area_key(finding.get("spatial_reference"))
        if not key:
            continue
        record = areas.setdefault(
            key,
            {
                "key": key,
                "plan_id": key.split("::", 1)[0],
                "area_id": key.split("::", 1)[-1],
                "limitations": "",
            },
        )
        record[field] = _cell(finding)
        if suffix == "GROSS-NEW-STOCK" and finding.get("reason"):
            record["limitations"] = str(finding["reason"])

    # Verified area-specific conditions, deduplicated by rule and text.
    conditions = defaultdict(dict)
    for finding in findings:
        if finding.get("kind") != "development_conditions" or not finding.get("usable"):
            continue
        key = _area_key(finding.get("spatial_reference"))
        if not key or finding.get("value") in (None, ""):
            continue
        row_key = str(finding.get("row_key") or "")
        identifier = row_key.split("::")[-1] if row_key.count("::") >= 2 else ""
        if _CONDITION_TYPE_TOKEN.match(identifier):
            identifier = ""
        text = str(finding["value"])
        entry = conditions[key].setdefault(
            (identifier, text),
            {"identifier": identifier, "text": text, "types": [], "ids": []},
        )
        label = CONDITION_TYPE_LABELS.get(str(finding.get("field") or ""), "podmínka")
        if label not in entry["types"]:
            entry["types"].append(label)
        entry["ids"].append(finding["id"])

    area_rows = []
    for key, record in sorted(areas.items()):
        for field in AREA_FIELDS.values():
            record.setdefault(field, {"value": None, "ids": [], "status": Value.UNAVAILABLE})
        if not any(record[field]["ids"] for field in AREA_FIELDS.values()):
            continue  # every finding for this area is gated: do not list it
        record["conditions"] = sorted(
            conditions.get(key, {}).values(), key=lambda item: (item["identifier"], item["text"])
        )
        area_rows.append(record)
    modelled_keys = {row["key"] for row in area_rows}
    other_conditions = [
        {
            "key": key,
            "area_id": key.split("::", 1)[-1],
            "conditions": sorted(items.values(), key=lambda item: (item["identifier"], item["text"])),
        }
        for key, items in sorted(conditions.items())
        if key not in modelled_keys
    ]

    central_values = [row["gross_new_central"]["value"] for row in area_rows]
    central_total = (
        sum(central_values) if central_values and None not in central_values else None
    )
    usable_counts = [entry for entry in categories if entry["count"]["value"] is not None]
    status = Coverage.AVAILABLE if usable_counts else Coverage.UNAVAILABLE
    return {
        "status": status,
        "categories": categories,
        "category_total": category_total,
        "total_plan_areas": total_plan_areas,
        "totals_consistent": (
            total_plan_areas is None
            or category_total is None
            or category_total == total_plan_areas
        ),
        "breakdown": breakdown_rows,
        "breakdown_complete": breakdown_complete,
        "areas": area_rows,
        "central_total": central_total,
        "other_conditions": other_conditions,
    }


CSV_FIELDS = (
    "record_type",
    "category",
    "category_label",
    "plan_id",
    "area_id",
    "functional_use_code",
    "functional_use",
    "metric",
    "value",
    "unit",
    "status",
    "evidence_ids",
)


def csv_rows(data):
    rows = []

    def add(record_type, metric, cell, unit, **extra):
        rows.append(
            {
                "record_type": record_type,
                "category": extra.get("category", ""),
                "category_label": extra.get("category_label", ""),
                "plan_id": extra.get("plan_id", ""),
                "area_id": extra.get("area_id", ""),
                "functional_use_code": extra.get("code", ""),
                "functional_use": extra.get("name", ""),
                "metric": metric,
                "value": "" if cell["value"] is None else cell["value"],
                "unit": unit,
                "status": cell["status"],
                "evidence_ids": ";".join(cell["ids"]),
            }
        )

    for entry in data["categories"]:
        meta = {"category": entry["key"], "category_label": entry["label"]}
        add("category", "plan_area_count", entry["count"], "plan areas", **meta)
        add("category", "gross_area_m2", entry["gross_area"], "m2", **meta)
        add("category", "gross_area_known_count", entry["gross_known"], "plan areas", **meta)
        if entry["unique_area"]["ids"]:
            add("category", "unique_allocated_area_m2", entry["unique_area"], "m2", **meta)
    for item in data["breakdown"]:
        add(
            "functional_use_breakdown",
            "plan_area_count",
            {"value": item["value"], "ids": item["ids"], "status": Value.LIMITED},
            "plan areas",
            category=item["category"],
            category_label=item["category_label"],
            code=item["code"],
            name=item["name"],
        )
    for area in data["areas"]:
        meta = {
            "category": area["opportunity_type"]["value"] or "",
            "category_label": CATEGORY_LABELS.get(area["opportunity_type"]["value"] or "", ""),
            "plan_id": area["plan_id"],
            "area_id": area["area_id"],
            "code": area["functional_use_code"]["value"] or "",
            "name": area["functional_use"]["value"] or "",
        }
        for field, metric, unit in (
            ("gross_area_m2", "gross_designated_area_m2", "m2"),
            ("unique_area_m2", "unique_allocated_area_m2", "m2"),
            ("gross_new_low", "gross_new_stock_capacity_dwellings_low", "dwellings"),
            ("gross_new_central", "gross_new_stock_capacity_dwellings_central", "dwellings"),
            ("gross_new_high", "gross_new_stock_capacity_dwellings_high", "dwellings"),
            ("additional_exact", "potential_additional_dwellings_central", "dwellings"),
            ("additional_lower", "additional_capacity_lower_bound_central", "dwellings"),
            ("additional_upper", "additional_capacity_upper_bound_central", "dwellings"),
            ("regulation_status", "area_specific_regulation_status", "status"),
            ("rule_conditionality", "rule_conditionality_status", "status"),
        ):
            add("area", metric, area[field], unit, **meta)
        for condition in area["conditions"]:
            add(
                "area_condition",
                "verified_condition_text",
                {"value": condition["text"], "ids": condition["ids"], "status": Value.LIMITED},
                ", ".join(condition["types"]),
                **meta,
            )
    for item in data["other_conditions"]:
        for condition in item["conditions"]:
            add(
                "area_condition_not_modelled",
                "verified_condition_text",
                {"value": condition["text"], "ids": condition["ids"], "status": Value.LIMITED},
                ", ".join(condition["types"]),
                plan_id=item["key"].split("::", 1)[0],
                area_id=item["area_id"],
            )
    return rows
