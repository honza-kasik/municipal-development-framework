"""Agent guidance: every domain leads to its reference and every link resolves."""

import re
from pathlib import Path

import pytest

from municipal_framework import dependencies

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / ".agents/skills/municipal-analysis/SKILL.md"
DOCUMENTS = [
    ROOT / "AGENTS.md",
    ROOT / "README.md",
    *sorted((ROOT / "docs").glob("*.md")),
    *sorted((ROOT / ".agents").rglob("*.md")),
]


@pytest.mark.parametrize("path", DOCUMENTS, ids=lambda path: str(path.relative_to(ROOT)))
def test_relative_links_resolve(path):
    links = re.findall(r"\]\(([^)\s]+)\)", path.read_text(encoding="utf-8"))
    local = [link.split("#")[0] for link in links if "://" not in link and link[0] != "#"]
    assert [link for link in local if not (path.parent / link).exists()] == []


@pytest.mark.parametrize("path", [ROOT / "AGENTS.md", SKILL], ids=["AGENTS.md", "SKILL.md"])
def test_every_domain_leads_to_a_reference_that_names_its_command(path):
    rows = re.findall(r"^\| .+ \| `([\w-]+)` \| \[.+\]\(([^)#]+)", path.read_text("utf-8"), re.M)
    routes = dict(rows)
    assert set(routes) == {*dependencies.DOMAIN_ORDER, "compose"}
    for command, reference in routes.items():
        text = (path.parent / reference).read_text(encoding="utf-8")
        assert f"municipal-framework {command}" in text


def test_shared_rules_reach_municipality_projects():
    """Projects receive the skill but not AGENTS.md."""
    assert "## Rules for every domain" in SKILL.read_text(encoding="utf-8")


def test_agents_file_stays_short():
    """It is loaded in every session; domain rules belong to the references."""
    assert len((ROOT / "AGENTS.md").read_text(encoding="utf-8").split()) <= 900
