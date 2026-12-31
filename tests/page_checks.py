"""What every page of the website must meet, for the tests of the pages."""

import math

from municipal_framework import publication_composition
from municipal_framework.publication_readability import (
    internal_identifier_problems,
    page_readability_problems,
)


def assert_readable(name, heading, body):
    """The page as it is published has no internal names and keeps the editorial rules."""
    reader = publication_composition.without_repetition(body)
    page = f"<html><body><main><h1>{heading}</h1>{reader}</main></body></html>"
    assert internal_identifier_problems(name, page) == []
    assert page_readability_problems(name, page) == []


def assert_claims_match_findings(context, share=None):
    """Every number on the page is its finding, or the sum of its findings.

    ``share(values, claimed)`` checks a number that is a share.
    """
    for label, claim in context.claims:
        values = [context.all_findings[item]["value"] for item in claim["evidence_ids"]]
        kind = claim.get("kind") or ""
        if kind.endswith("_aggregate"):
            assert math.isclose(sum(values), claim["value"]), label
        elif share and kind.endswith("_share"):
            assert share(values, claim["value"]), label
        else:
            assert values == [claim["value"]], label
