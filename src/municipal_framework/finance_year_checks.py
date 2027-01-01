"""Whether the accounts of a municipality can be used for a year."""

from municipal_framework.status_rules import Value

DIFFERENCE = "year_accounting_validation_failed"


def _unexplained(audit, code):
    return [
        item for item in audit.get("discrepancies", [])
        if item.get("municipality_code") == code and item.get("classification") == "unexplained"
    ]


def rejection(year_data, audit, code):
    """Why the year cannot be used: ``(reason code, what to report)``, or ``None``.

    An unexplained difference does not say which of the compared amounts is wrong, so the whole
    year is left out.  That also holds for the planned budgets, unlike with the municipalities in
    the comparison, because only their actual amounts are used.
    """
    if errors := audit.get("local_errors", {}).get(code, {}).get("financial"):
        return "focus_financial_validation_rejected", {
            "check": "year_validation_rejected", "reason": "; ".join(errors),
        }
    if code not in year_data:
        return "focus_data_not_accepted", {
            "check": "year_validation_rejected",
            "reason": "Focus municipality data was not accepted",
        }
    if found := _unexplained(audit, code):
        return "focus_accounting_validation_failed", {
            "check": DIFFERENCE,
            "status": Value.REJECTED,
            "reason": "; ".join(
                f"{item['stage']}/{item['check']}: {item.get('difference_czk')} CZK"
                for item in found
            ),
        }
    return None


def hides_newer_year(issues, latest_year):
    """Whether a year left out because of a difference is newer than every usable year.

    Such a run fails, because older accounts must not pass for the current ones.
    """
    return any(issue["check"] == DIFFERENCE and issue["year"] > latest_year for issue in issues)


def report_lines(issues):
    """Sentences of the text report about the years left out because of a difference."""
    return [
        f"- Rok {issue['year']} není použit: kontrola účetních údajů nesedí a rozdíl se nepodařilo "
        f"vysvětlit ({issue['reason']})."
        for issue in issues if issue["check"] == DIFFERENCE
    ]
