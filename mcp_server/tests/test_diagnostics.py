"""The connection diagnosis, the installer's folder lookup, and the facts the docs state."""

from __future__ import annotations

import asyncio
import datetime as dt
import os
import re
import subprocess
from pathlib import Path

import pytest

from vectorworks_mcp import diagnostics as d

REPO = Path(__file__).resolve().parents[2]
needs_repo = pytest.mark.skipif(not (REPO / "scripts" / "install.sh").exists(), reason="Needs a full checkout")
PROC = {"pid": 1, "started": dt.datetime(2026, 12, 14, 11, 55, 39), "year": "2026", "path": "x"}


def facts(**kw):
    base = {"app_version": "31.4.0 (858309)", "user_folder": Path("/u"), "plugin_path": Path("/u/Plug-ins/p"),
            "plugin_installed": True, "running": [PROC], "current": PROC, "plugin_loaded": False, "log": None,
            "installed_after_start": False}
    return {**base, **kw}


@pytest.mark.parametrize("change,cause", [
    ({"running": [], "current": None}, "not_running"),
    ({"running": [{**PROC, "year": "2027"}], "current": None}, "wrong_version_running"),
    ({"plugin_installed": False}, "not_installed"),
    ({"plugin_loaded": True, "log": "x"}, "loaded_not_listening"),
    ({"installed_after_start": True}, "restart_needed"),
    ({}, "not_loaded"),
])
def test_each_cause_is_told_apart(change, cause):
    f = facts(**change)
    assert d.diagnose(f)[0] == cause
    assert cause in d.render(f)


def test_a_plugin_that_never_loaded_points_to_the_plugin_manager():
    assert "Plug-in Manager" in d.diagnose(facts())[1]


def test_an_untested_build_is_named():
    assert "has not been tested" in d.diagnose(facts(app_version="31.7.0 (879357)"))[1]
    assert "has not been tested" not in d.diagnose(facts())[1]


def test_process_list_finds_the_app_and_not_its_helpers():
    app = "/Applications/Vectorworks 2026/Vectorworks 2026.app/Contents"
    out = d.parse_processes(
        f"84030 Mon Dec 14 11:55:39 2026     {app}/MacOS/Vectorworks\n"
        f"84035 Mon Dec 14 11:55:41 2026     {app}/Frameworks/Vectorworks Web Helper.app/Contents/MacOS/Vectorworks Web Helper\n"
        "  715 Tue Dec  1 08:00:00 2026     /Applications/Vectorworks Cloud Services.app/Contents/MacOS/Vectorworks Cloud Services\n")
    assert [(p["pid"], p["year"]) for p in out] == [(84030, "2026")]
    assert out[0]["started"] == dt.datetime(2026, 12, 14, 11, 55, 39)


def test_user_folder_preference_formats():
    assert d.parse_folder("file:///Users/a/My%20Folder/2026/\n") == Path("/Users/a/My Folder/2026")
    assert d.parse_folder("/Users/a/VW") == Path("/Users/a/VW")
    assert d.parse_folder("") is None


@needs_repo
@pytest.mark.parametrize("pref,expected", [
    ("file:///Volumes/Data/VW%20User/2026/", "/Volumes/Data/VW User/2026"),
    ("", "/home/Library/Application Support/Vectorworks/2026"),
])
def test_installer_uses_the_folder_set_in_vectorworks(tmp_path, pref, expected):
    fake = tmp_path / "defaults"
    fake.write_text(f"#!/bin/sh\n[ -n '{pref}' ] || exit 1\nprintf '%s\\n' '{pref}'\n")
    fake.chmod(0o755)
    text = (REPO / "scripts" / "install.sh").read_text()
    fn = text[text.index("vw_user_folder() {"):text.index('VW_USER_DIR="')]
    out = subprocess.run(["/bin/bash", "-c", f"set -euo pipefail\n{fn}\nvw_user_folder"], capture_output=True, text=True,
                         env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "HOME": "/home"}, check=True)
    assert out.stdout == expected


@needs_repo
def test_docs_state_the_real_counts_and_tested_build():
    from vectorworks_mcp.server import mcp
    tools = len(asyncio.run(mcp.list_tools()))
    commands = sum(len(re.findall(r'^@command\(\s*"', p.read_text(), re.M)) for p in (REPO / "vw_runtime").glob("*.py"))
    readme, manual = (REPO / "README.md").read_text(), (REPO / "STUDIO_MANUAL.md").read_text()
    assert set(re.findall(r"(\d+) MCP Tools", readme)) == {str(tools)}
    assert set(re.findall(r"stdlib-only, (\d+) commands", readme)) == {str(commands)}
    assert set(re.findall(r"\((\d+) commands, stdlib-only\)", manual)) == {str(commands)}
    for text in (readme, manual, (REPO / "scripts" / "install.sh").read_text()):
        assert d.TESTED_BUILD in text
