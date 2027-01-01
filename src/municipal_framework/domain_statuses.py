# SPDX-License-Identifier: AGPL-3.0-only
"""Statuses of one area of analysis that more than one module decides by.

Statuses with a meaning for every domain are in ``status_rules``.
"""

from enum import StrEnum


class PeerSelection(StrEnum):
    """Whether similar municipalities were found for a comparison."""

    OK = "ok"
    """There are enough of them for the comparison."""
    BELOW_MINIMUM = "below_minimum_peers"
    """There are fewer than requested. Show them by name, without statistics of the group."""
    MISSING_POPULATION = "unavailable_missing_focus_population"
    """The size of the analysed municipality is not known, so nothing similar can be found."""
    DISABLED = "disabled"
    """The comparison was not requested."""
    FAILED = "failed"
    """The selection ended with an error."""


class Reconciliation(StrEnum):
    """Whether the parts add up to the total, in a municipal budget or a population balance."""

    RECONCILED = "reconciled"
    """The sums agree."""
    NOT_RECONCILED = "not_reconciled"
    """The sums differ and nothing explains it. Do not use the breakdown."""
    INCOMPLETE = "incomplete"
    """Some items are missing, so the sums cannot be compared."""
    NOT_CHECKED = "not_checked"
    """There is no total to compare with. It is not a confirmation."""


class TaxBaseComparison(StrEnum):
    """How the two sources of national tax revenue compare."""

    RESOLVED = "resolved_documented_scope_differences"
    """All years were compared and the differences are explained by what each source counts."""
    PARTIAL = "partial_documented_scope_differences"
    """As above, but some years are missing in one source and were not verified."""
    UNRESOLVED = "unresolved_mismatch"
    """Some difference has no explanation. The calculated revenue must not be used."""


class DateMatch(StrEnum):
    """Whether the spatial data used together describe the same day."""

    SAME_DATE = "same_reference_date"
    """All of them describe the same day."""
    MIXED_DATES = "mixed_reference_dates_conditional_cross_vintage"
    """They describe different days. The result holds only if nothing changed in between."""
    UNKNOWN_DATE = "unknown_reference_date"
    """The day of some of them is not known, so a change in between cannot be excluded."""
    NOT_APPLICABLE = "not_applicable"
    """No other data enter the result, so there is nothing to compare."""


class PlanStatus(StrEnum):
    """Whether a land-use plan is in force. Only an effective plan decides about land."""

    EFFECTIVE = "effective"
    """The plan is in force on the day of the analysis."""
    NOT_YET_EFFECTIVE = "not_yet_effective"
    """The plan was issued, but comes into force after the day of the analysis."""
    SUPERSEDED = "superseded"
    """A newer plan replaced it."""
    REPEALED = "repealed"
    """The plan was cancelled."""
    DRAFT = "draft"
    """The plan is only proposed."""
    STUDY = "study"
    """A planning study, which does not bind anyone."""
    UNDATED = "undated_not_verified"
    """The day when it came into force is not known, so it must not be treated as in force."""


class LayerCoverage(StrEnum):
    """What a layer of constraints, such as flood areas, says about the municipality."""

    OVERLAP = "available_with_overlap"
    """Something from the layer lies in the municipality."""
    VERIFIED_ABSENT = "verified_absent"
    """The layer is complete and nothing from it lies there. Only this confirms absence."""
    NO_DECLARED_OVERLAP = "available_no_overlap_in_declared_layer"
    """Nothing officially declared lies there. A constraint may exist without being declared."""
    NO_OVERLAP_UNVERIFIED = "available_no_overlap_not_verified_absence"
    """Nothing from the layer lies there, but the layer may be incomplete."""
    OVERLAP_UNVERIFIED = "unverified_coverage_with_overlap"
    """Something lies there and the layer may be incomplete, so the area is a lower bound."""
    PARTIAL_INVENTORY = "partial_source_inventory"
    """Some records of the source could not be used, so the area is a lower bound."""
    FEATURES_REJECTED = "source_features_rejected"
    """No record of the source could be used. Nothing is known about the constraint."""
    GEOMETRY_REJECTED = "source_geometry_rejected"
    """The shapes in the source are broken. Nothing is known about the constraint."""
    INVENTORY_REJECTED = "rejected_local_adapter_inventory"
    """The layer supplied for the municipality was refused as a whole."""
    ONLY_CURRENT = "historical_coverage_unavailable_current_snapshot_only"
    """The source shows only today, so it says nothing about an earlier day."""
