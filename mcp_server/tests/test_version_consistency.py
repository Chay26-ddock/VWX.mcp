"""Every copy of the release version must match `vectorworks_mcp.__version__`.

The plugin (Info.plist, JsonProtocol.h), the embedded runtime and the docs carry
literal copies. Use `python3 scripts/bump_version.py X.Y.Z` to change them together.
"""

from __future__ import annotations

import importlib.util
from importlib.metadata import version as dist_version
from pathlib import Path

import pytest

import vectorworks_mcp

REPO = Path(__file__).resolve().parents[2]
BUMP_SCRIPT = REPO / "scripts" / "bump_version.py"


def _load_bump():
    spec = importlib.util.spec_from_file_location("bump_version", BUMP_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.skipif(not BUMP_SCRIPT.exists(), reason="Not running from a full repository checkout")
def test_all_version_copies_match_package_version():
    bump = _load_bump()
    expected = vectorworks_mcp.__version__
    problems = [
        f"{label} ({rel}): {versions or 'missing'}"
        for rel, label, versions in bump.found_versions()
        if not versions or any(v != expected for v in versions)
    ]
    assert not problems, f"Version drift from {expected}:\n" + "\n".join(problems)


def test_installed_distribution_version_matches_package():
    assert dist_version("vectorworks-mcp") == vectorworks_mcp.__version__
