import tomllib
from pathlib import Path

import municipal_framework

ROOT = Path(__file__).resolve().parents[1]


def test_package_version_matches_pyproject():
    """Both version sources move together; see docs/releasing.md."""
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert municipal_framework.__version__ == pyproject["project"]["version"]
