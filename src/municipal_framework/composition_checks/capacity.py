"""Checks of residential capacity against its own arithmetic, the plan and housing demand."""

from collections import Counter

from municipal_framework.composition_checks.base import check, verdict
from municipal_framework.domains import capacity_comparison, capacity_values
from municipal_framework.evidence_policy import gate_row_value, has_usable_status
from municipal_framework.run_values import as_int, is_close
from municipal_framework.status_rules import Check, RunState

GROSS_NEW = "gross_new_stock_capacity_dwellings"
CONDITIONAL_GROSS = "conditional_gross_capacity_dwellings"
COMPLETE_STOCK = "existing_dwelling_data_complete"
NOT_MODELLED = "non_modelled_opportunity_count"
NO_RULE = "area_specific_rule_not_supplied_area_count"
RULE_CONFLICT = "area_specific_rule_conflict_area_count"
# The exact value of each quantity and the start of the names of its bounds.
BOUNDED = {
    "potential_additional_dwellings": "additional_capacity",
    "replacement_or_redevelopment_capacity_dwellings": "replacement_capacity",
    "signed_net_stock_change_dwellings": "signed_net_stock_change",
    "unreplaced_stock_loss_dwellings": "unreplaced_stock_loss",
    "potential_resident_capacity": "resident_capacity",
    "existing_stock_affected_dwellings": "existing_stock_affected",
    "removed_stock_dwellings": "removed_stock",
}
NOT_MODELLED_TYPES = {
    "mixed_use_unknown_stage",
    "territorial_reserve",
    "unknown_residential_eligibility",
    "conditional_restriction_not_modelled",
    "other_residential_designation",
}
DISTINCTIONS = [
    "gross_construction_versus_additional_replacement_and_signed_net_stock_change",
    "exact_values_versus_conditional_bounds",
    "theoretical_capacity_versus_conditional_delivery",
    "housing_requirements_versus_market_demand",
    "resident_capacity_not_fiscal_revenue_basis_or_demographic_forecast",
]
DOCUMENTS = (
    "plan_document_count",
    "effective_plan_document_count",
    "draft_plan_document_count",
    "superseded_plan_document_count",
)
CONSTRAINT_LAYERS = (
    "constraint_layer_count",
    "constraint_available_layer_count",
    "constraint_unavailable_layer_count",
    "constraint_partial_layer_count",
    "constraint_verified_absent_layer_count",
)
CAPACITY_COVERAGE = (
    "capacity_unavailable_area_count",
    NOT_MODELLED,
    "non_modelled_opportunity_gross_area_m2",
    "area_specific_rule_verified_area_count",
    NO_RULE,
    RULE_CONFLICT,
)


class ScenarioAccounts:
    """The values of one capacity scenario and what does not add up in them."""

    def __init__(self, policy, row):
        self.policy, self.row = policy, row
        self.scenario, self.usable = capacity_values.scenario_id(row), has_usable_status(row)
        self.violations, self.bounded = [], False
        self.entry = {
            "capacity_status": self.value("capacity_status"),
            "row_status": row.get("status"),
            "row_usable": self.usable,
        }
        self._compare_gross()
        for exact, name in BOUNDED.items():
            self._compare_bounds(exact, f"{name}_lower_bound", f"{name}_upper_bound")
        self._describe_stock()

    def value(self, field):
        return capacity_values.summary_value(self.policy, self.row, field).get("value")

    def _keep(self, *fields):
        self.entry |= {field: self.value(field) for field in fields}
        return [self.entry[field] for field in fields]

    def _violation(self, text):
        self.violations.append(f"{self.scenario}: {text}")

    @property
    def lacks_plan_geometry(self):
        status = str(self.entry["capacity_status"] or "")
        return self.usable and status.startswith("unavailable_no_effective_plan_geometry")

    def _compare_gross(self):
        gross, conditional = self._keep(GROSS_NEW, CONDITIONAL_GROSS)
        if self.usable and None not in (gross, conditional) and not is_close(gross, conditional):
            self._violation("gross new stock differs from conditional gross capacity")

    def _compare_bounds(self, exact_field, lower_field, upper_field):
        lower, upper, exact = self._keep(lower_field, upper_field, exact_field)
        if not self.usable:
            return
        known = None not in (lower, upper)
        if known and lower > upper + 1e-6:
            self._violation(f"{lower_field} exceeds {upper_field}")
        if exact is None:
            if lower is not None or upper is not None:
                self.bounded = self.entry["exact_value_withheld_bounded"] = True
        elif not known or not is_close(lower, exact) or not is_close(upper, exact):
            self._violation(f"exact {exact_field} differs from published bounds")

    def _describe_stock(self):
        complete = self.value(COMPLETE_STOCK)
        if complete is not None:
            self.entry[COMPLETE_STOCK] = complete
        if complete is False:
            self.bounded = True
            self._keep("existing_dwelling_count_lower_bound", "existing_dwelling_count_upper_bound")
        self._keep("stock_flow_accounting_status", NOT_MODELLED, NO_RULE)


def _central(inputs):
    """The central scenario of the capacity, or None and the reason."""
    rows = inputs.data.get("spatial-capacity", {}).get("summary_rows")
    return capacity_values.central_row(rows)


def _capacity_value(inputs, field):
    central, _problem = _central(inputs)
    if central is None:
        return None
    return capacity_values.summary_value(inputs.policy, central, field).get("value")


def _not_modelled(policy, rows):
    if policy.get("terminal"):
        return None
    return sum(
        as_int(row.get("count")) or 0
        for row in rows
        if row.get("opportunity_type") in NOT_MODELLED_TYPES
    )


def arithmetic(inputs):
    if not inputs.has("spatial-capacity"):
        return None
    data = inputs.data.get("spatial-capacity", {})
    accounts = [ScenarioAccounts(inputs.policy, row) for row in data.get("summary_rows", [])]
    violations = [text for account in accounts for text in account.violations]
    coverage = data.get("opportunity_coverage", [])
    covered, summary = _not_modelled(inputs.policy, coverage), _capacity_value(inputs, NOT_MODELLED)
    if coverage and None not in (covered, summary) and covered != summary:
        violations.append("opportunity_coverage non-modelled count differs from capacity summary")
    bounded = sorted({account.scenario for account in accounts if account.bounded})
    no_geometry = any(account.lacks_plan_geometry for account in accounts)
    incomplete = inputs.selected["spatial-capacity"].get("validation_status") != RunState.COMPLETE
    return check(
        "spatial_capacity_stock_flow_and_bounds",
        ["spatial-capacity"],
        "conditional capacity stock-flow identities, exact values, justified bounds, partial "
        "existing-stock status and non-modelled opportunity disclosure",
        **verdict(violations, limited=bounded or no_geometry or incomplete),
        policy="gross new-build capacity, exact additional/replacement/signed net values, "
        "conditional bounds, unavailable geometry and non-modelled opportunities remain distinct; "
        "bounded values are never promoted to exact and unavailable values are never zero",
        detail={
            "scenarios": {account.scenario: account.entry for account in accounts},
            "bounded_scenarios": bounded,
            "unavailable_effective_plan_geometry": no_geometry,
            "coverage_non_modelled_count": covered,
            "summary_non_modelled_count": summary,
            "arithmetic_violations": violations,
            "distinctions": DISTINCTIONS,
        },
    )


def _plan_value(inputs, field, dataset="planning_summary.csv", row="municipality", finding=None):
    if not inputs.has("spatial-planning"):
        return None
    summary = inputs.data.get("spatial-planning", {}).get("summary", {})
    evidence = {"original_id": finding, "dataset": dataset, "field": field, "row_key": row}
    value = as_int(summary.get(field))
    gate = gate_row_value(inputs.policy, "spatial-planning", summary, value, **evidence)
    return gate.get("value")


def _plan_values(inputs):
    areas = _plan_value(
        inputs,
        "effective_plan_area_count",
        "development_area_inventory.csv",
        "effective_areas",
        "PLAN-EFFECTIVE-GEOMETRY-COUNT",
    )
    documents = {field: _plan_value(inputs, field) for field in DOCUMENTS[1:]}
    registry = _plan_value(
        inputs, DOCUMENTS[0], "plan_documents.csv", finding="PLAN-REGISTRY-COUNT"
    )
    return {
        "planning_effective_plan_area_count": areas,
        "planning_document_counts": {DOCUMENTS[0]: registry, **documents},
        "planning_constraint_layers": {
            field: _plan_value(inputs, field) for field in CONSTRAINT_LAYERS
        },
    }


def _plan_is_limited(inputs, values):
    summary = inputs.data.get("spatial-planning", {}).get("summary", {})
    layers = values["planning_constraint_layers"]
    return (
        not values["planning_effective_plan_area_count"]
        or not has_usable_status(summary)
        or (layers["constraint_unavailable_layer_count"] or 0) > 0
        or (layers["constraint_partial_layer_count"] or 0) > 0
    )


def _capacity_is_limited(inputs, values):
    central, _problem = _central(inputs)
    return not has_usable_status(central) or any(
        (values[field] or 0) > 0 for field in (NOT_MODELLED, NO_RULE, RULE_CONFLICT)
    )


def plan_coverage(inputs):
    compared = inputs.present("spatial-planning", "spatial-capacity")
    if not compared:
        return None
    plan = _plan_values(inputs)
    evaluated = _capacity_value(inputs, "capacity_evaluated_area_count")
    capacity = {field: _capacity_value(inputs, field) for field in CAPACITY_COVERAGE}
    mismatches = []
    if len(compared) == 2 and plan["planning_effective_plan_area_count"] == 0:
        if (evaluated or 0) > 0:
            mismatches.append("capacity evaluated areas exceed planning effective plan areas")
    limited = (inputs.has("spatial-planning") and _plan_is_limited(inputs, plan)) or (
        inputs.has("spatial-capacity") and _capacity_is_limited(inputs, capacity)
    )
    return check(
        "spatial_plan_geometry_and_regulatory_coverage",
        compared,
        "available effective plan geometry, partial area-specific regulation coverage and "
        "non-modelled opportunity disclosure",
        **verdict(mismatches, limited=limited),
        policy="unavailable effective plan geometry and partial area-specific regulation coverage "
        "are explicit coverage limitations; missing coverage is not verified absence and "
        "non-modelled opportunities are not zero",
        detail={
            **plan,
            "capacity_geometry_status": _capacity_value(inputs, "capacity_status"),
            "capacity_evaluated_area_count": evaluated,
            **capacity,
            "mismatches": mismatches,
        },
    )


def _is_baseline(context, row):
    """Whether the row compares the central capacity with the baseline variant of demand."""
    return (
        isinstance(row, dict)
        and capacity_values.scenario_id(row) == "central"
        and all(
            str(row.get(column) or context[key]) == str(context[key])
            for column, key in (
                ("assumption_profile", "profile"),
                ("stock_scenario", "stock_scenario"),
            )
        )
    )


def _refusal(inputs, context, row):
    """Why the row cannot be used; None when it can."""
    scenario = capacity_comparison.demographic_scenario(row)
    gated = capacity_comparison.gated_row(inputs.policy, context, row, scenario)
    return None if gated["usable"] else gated["reason"]


def _most_frequent(reasons):
    return min(reasons, key=lambda reason: (-reasons[reason], reason), default=None)


def _demand_rows(inputs, context, rows):
    """The baseline rows, the usable ones, the reasons of the others and the main reason."""
    problem = capacity_comparison.obstacle(context, *_central(inputs))
    if problem:
        return [], [], Counter(), problem
    relevant = [row for row in rows if _is_baseline(context, row)]
    if not relevant:
        missing = "no_comparison_rows_for_selected_profile_stock" if rows else "no_comparison_rows"
        return [], [], Counter(), missing
    refusals = [_refusal(inputs, context, row) for row in relevant]
    usable = [row for row, reason in zip(relevant, refusals, strict=True) if reason is None]
    reasons = Counter(reason for reason in refusals if reason is not None)
    return relevant, usable, reasons, _most_frequent(reasons)


def demand_comparison(inputs):
    capacity = inputs.selected.get("spatial-capacity")
    if capacity is None:
        return None
    context = capacity_comparison.comparison_context(inputs.selected, capacity, inputs.horizon)
    rows = inputs.data.get("spatial-capacity", {}).get("comparison_rows", [])
    relevant, usable, reasons, main_reason = _demand_rows(inputs, context, rows)
    cutoffs = (row.get("capacity_reference_cutoff_date") for row in usable)
    return check(
        "spatial_capacity_demand_scenario_horizon_compatibility",
        inputs.present("spatial-capacity", "housing-demand"),
        "capacity-demand comparison scenario ID, profile, stock, opening/effective horizon, units, "
        "annual-slice, evidence status and optional selected housing-demand dependency",
        "limited" if main_reason else Check.CONSISTENT,
        reference_dates=f"planning cutoff={next((date for date in cutoffs if date), None)}",
        policy="capacity-demand comparisons are consumed only when the selected validated "
        "housing-demand dependency matches the capacity run recorded identity and the exact "
        "comparison row matches selected scenario ID, profile, stock scenario, opening year, "
        "effective composition horizon, units and validated annual overlap slice; otherwise "
        "comparisons are withheld as unavailable without transplanting or rescaling upstream "
        "horizons and static capacity remains usable",
        detail={
            "effective_horizon": inputs.horizon,
            "comparison_row_count": len(usable),
            "comparison_status_counts": {capacity_comparison.CONDITIONAL: len(usable)}
            if usable
            else {},
            "comparison_withheld_reason": main_reason,
            "comparison_withheld_row_count": reasons.total(),
            "comparison_dependency_context": {
                "available": context["available"],
                "reason": context["reason"],
                "selected_housing_demand_horizon_year": context["horizon_year"],
                "selected_housing_demand_opening_year": context["opening_year"],
                "effective_horizon": inputs.horizon,
            },
            "diagnostic_provenance": {
                "consumable": False,
                "provenance_only": True,
                "recorded_comparison_row_count": len(rows),
                "relevant_central_comparison_row_count": len(relevant),
            },
            "conditionality": "conditional planning capacity vs conditional housing-demand "
            "requirements; not market demand or satisfied demand",
        },
    )
