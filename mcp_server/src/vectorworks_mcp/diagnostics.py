"""Why is the bridge not answering? Read-only checks of the Vectorworks 2026 plugin on this Mac (stdlib only).

"Connection refused" has several causes that need different fixes. The plugin writes its first log line as soon
as Vectorworks loads it, so the log and the process's open files tell "never loaded" from "loaded, not listening".
"""

from __future__ import annotations

import datetime as _dt
import plistlib
import re
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

VW_YEAR = "2026"
#: the Vectorworks build the released plugin is known to load in; update it when a release is tested on another
TESTED_BUILD = "858309"
TESTED_VERSION = f"2026 Update 4 (Build {TESTED_BUILD})"
BUNDLE_NAME = "VectorworksMCP.vwlibrary"
PREFS_DOMAIN = f"net.nemetschek.vectorworks.{VW_YEAR}"
LOG_PATH = Path.home() / "Library" / "Logs" / "VectorworksMCP.log"
DEFAULT_USER_FOLDER = Path.home() / "Library" / "Application Support" / "Vectorworks" / VW_YEAR
DEFAULT_APP = Path(f"/Applications/Vectorworks {VW_YEAR}/Vectorworks {VW_YEAR}.app")


def _run(*cmd: str) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=15).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def parse_folder(raw: str) -> Path | None:
    """The preference holds a file:// URL (or a plain path)."""
    raw = raw.strip()
    if not raw:
        return None
    return Path(unquote(urlparse(raw).path) if raw.startswith("file://") else raw)


def user_folder() -> Path:
    """The user folder Vectorworks is set to use; the standard one when none is set."""
    return parse_folder(_run("defaults", "read", PREFS_DOMAIN, "NNA User Folder")) or DEFAULT_USER_FOLDER


def app_version(app: Path = DEFAULT_APP) -> str | None:
    """For example '31.4.0 (858309)'."""
    try:
        with open(app / "Contents" / "Info.plist", "rb") as f:
            return plistlib.load(f).get("CFBundleShortVersionString")
    except (OSError, plistlib.InvalidFileException):
        return None


def parse_processes(ps_output: str) -> list[dict[str, Any]]:
    """Running Vectorworks applications from `ps -axo pid=,lstart=,comm=` (helpers left out)."""
    out = []
    for line in ps_output.splitlines():
        m = re.match(r"\s*(\d+)\s+(\w{3}\s+\w{3}\s+\d+\s+[\d:]{8}\s+\d{4})\s+(.*/MacOS/Vectorworks)\s*$", line)
        if m:
            year = re.search(r"Vectorworks (\d{4})\.app", m.group(3))
            started = _dt.datetime.strptime(" ".join(m.group(2).split()), "%a %b %d %H:%M:%S %Y")
            out.append({"pid": int(m.group(1)), "started": started, "year": year.group(1) if year else None,
                        "path": m.group(3)})
    return out


def collect() -> dict[str, Any]:
    folder = user_folder()
    bundle = folder / "Plug-ins" / BUNDLE_NAME
    procs = parse_processes(_run("env", "LC_ALL=C", "ps", "-axo", "pid=,lstart=,comm="))
    current = next((p for p in procs if p["year"] == VW_YEAR), None)
    loaded = bool(current) and BUNDLE_NAME in _run("lsof", "-p", str(current["pid"]))
    log = LOG_PATH.read_text(encoding="utf-8", errors="replace") if LOG_PATH.is_file() else None
    return {
        "app_version": app_version(), "user_folder": folder, "plugin_path": bundle,
        "plugin_installed": bundle.is_dir(), "running": procs, "current": current,
        "plugin_loaded": loaded, "log": log,
        "installed_after_start": bool(current) and bundle.is_dir()
        and _dt.datetime.fromtimestamp(bundle.stat().st_ctime) > current["started"],
    }


def diagnose(facts: dict[str, Any]) -> tuple[str, str]:
    """(short cause, what to do) for a bridge that refuses connections."""
    if not facts["current"]:
        others = sorted({p["year"] or "unknown" for p in facts["running"]})
        if others:
            return ("wrong_version_running", f"Vectorworks {', '.join(others)} is running, not {VW_YEAR}. The plugin "
                    f"is for {VW_YEAR} only: open Vectorworks {VW_YEAR}.")
        return "not_running", f"Vectorworks {VW_YEAR} is not running. Open it, open a drawing, and try again."
    if not facts["plugin_installed"]:
        return ("not_installed", f"The plugin is not in the folder Vectorworks uses ({facts['plugin_path'].parent}). "
                "Run scripts/install.sh, then quit Vectorworks with Cmd+Q and reopen it.")
    if facts["plugin_loaded"]:
        return ("loaded_not_listening", "Vectorworks has loaded the plugin, but its connection is not open. Open a "
                f"drawing and wait a moment; if it stays closed, send the end of {LOG_PATH}.")
    if facts["installed_after_start"]:
        return "restart_needed", "The plugin was installed after Vectorworks started. Quit with Cmd+Q and reopen it."
    version = facts["app_version"] or "unknown version"
    text = ("Vectorworks is running but has NOT loaded the plugin, although it is in the right folder. The most likely "
            "reason: Vectorworks 2026 switches off plug-ins without a developer credentials file, and this one has "
            "none yet. Look for a warning about unknown developers at launch, or open Tools > Plug-ins > Plug-in "
            f"Manager, enable VectorworksMCP, then quit with Cmd+Q and reopen. Installed Vectorworks: {version}; the plugin was tested on {TESTED_VERSION}.")
    if TESTED_BUILD not in version:
        text += " This build has not been tested, so it may be a compatibility problem: please report it."
    return "not_loaded", text


def render(facts: dict[str, Any]) -> str:
    cause, advice = diagnose(facts)
    running = ", ".join(f"{p['year'] or '?'} (pid {p['pid']}, started {p['started']:%H:%M:%S})"
                        for p in facts["running"]) or "no"
    yes = lambda v: "yes" if v else "no"  # noqa: E731
    return "\n".join([
        "Diagnosis", f"  Vectorworks {VW_YEAR} app  : {facts['app_version'] or 'not found in /Applications'}",
        f"  Plugin tested on     : {TESTED_VERSION}", f"  Running              : {running}",
        f"  User folder          : {facts['user_folder']}", f"  Plugin installed     : {yes(facts['plugin_installed'])}",
        f"  Plugin loaded        : {yes(facts['plugin_loaded'])}",
        f"  Plugin log           : {'exists' if facts['log'] is not None else 'never created'} ({LOG_PATH})",
        f"  Cause                : {cause}", f"  What to do           : {advice}"])
