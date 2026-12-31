"""What the text report says about capacity besides its main values."""

import json
import re

from municipal_framework.domains.capacity_highlights import SCENARIOS

QUEUES = {
    "expert_review_queue": "Otázky pro odborníka",
    "source_input_queue": "Podklady k ověření",
    "model_input_queue": "Chybějící vstupy modelu",
}


def _source(question):
    """The page that the question is about: a link, or only its number."""
    link = str(question.get("page_url") or "").replace("<", "%3C").replace(">", "%3E")
    page = str(question.get("page_reference") or "")
    if link.startswith("https://"):
        return f" [Strana zdroje](<{link}>)."
    return f" Požadovaná strana PDF {page}." if re.fullmatch(r"[1-9][0-9]*", page) else ""


def facts(highlight):
    review, summary = (
        highlight.get("regulation_review") or {},
        highlight.get("scenario_summary") or {},
    )
    return {
        "comparison_counts": json.dumps(
            highlight.get("comparison_status_counts") or {}, ensure_ascii=False, sort_keys=True
        ),
        "review": [
            (label, [{**item, "source": _source(item)} for item in review[queue]])
            for queue, label in QUEUES.items()
            if review.get(queue)
        ],
        "scenarios": [(name, summary.get(name, {})) for name in SCENARIOS],
    }
