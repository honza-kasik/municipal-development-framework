"""What a check between domains receives and how it states its result."""

from dataclasses import dataclass, field

from municipal_framework.domains.base import effective_horizon
from municipal_framework.evidence_policy import build_policy
from municipal_framework.run_values import is_close
from municipal_framework.status_rules import Check, Value


@dataclass(frozen=True)
class Inputs:
    """The selected runs, their loaded data and the request that they answer."""

    selected: dict
    data: dict
    requested_to: int | None = None
    closure: list = field(default_factory=list)
    requested: list = field(default_factory=list)
    failures: dict = field(default_factory=dict)
    options: dict = field(default_factory=dict)
    policy: dict = field(default_factory=lambda: build_policy([]))

    @property
    def horizon(self):
        return effective_horizon(self.selected, self.requested_to)

    def has(self, *kinds):
        return all(kind in self.selected for kind in kinds)

    def present(self, *kinds):
        """The selected ones of the named domains, in the given order."""
        return [kind for kind in kinds if kind in self.selected]

    def part(self, kind, name):
        """A named object of a run, such as its parameters; empty when it has none."""
        return self.selected.get(kind, {}).get(name) or {}


def check(
    check_id,
    domains,
    comparison,
    status,
    *,
    is_contradiction=False,
    reference_dates="",
    checked_years=None,
    comparable_years=None,
    skipped_years=None,
    mismatch_count=0,
    policy="",
    detail=None,
):
    return {
        "check_id": check_id,
        "domains": list(domains),
        "comparison": comparison,
        "status": status,
        "is_contradiction": bool(is_contradiction),
        "reference_dates": reference_dates,
        "checked_years": sorted(checked_years or []),
        "comparable_years": sorted(comparable_years or []),
        "skipped_years": skipped_years or [],
        "mismatch_count": int(mismatch_count),
        "policy": policy,
        "detail": detail if detail is not None else {},
    }


def verdict(mismatches, limited=False):
    """The result of a check that lists what does not agree."""
    status = Check.MISMATCH if mismatches else Value.LIMITED if limited else Check.CONSISTENT
    return {
        "status": status,
        "is_contradiction": bool(mismatches),
        "mismatch_count": len(mismatches),
    }


class YearlyComparison:
    """Compares the values of two domains year by year and keeps what could not be compared."""

    def __init__(self, left, right):
        self.left, self.right = left, right
        self.comparable, self.skipped, self.mismatches = [], [], []

    def skip(self, reason, **place):
        self.skipped.append({**place, "reason": reason})

    def compare(self, year, left, right, /, **place):
        self.comparable.append(year)
        if not is_close(left, right):
            values = {self.left: left, self.right: right, "difference": left - right}
            self.mismatches.append({**place, **values})

    def result(self):
        nothing = not (self.mismatches or self.skipped or self.comparable)
        return {
            **verdict(self.mismatches, limited=self.skipped),
            **({"status": Value.UNAVAILABLE} if nothing else {}),
            "comparable_years": self.comparable,
            "skipped_years": self.skipped,
        }
