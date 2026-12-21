#!/usr/bin/env python3
"""Set the release version everywhere it appears, from one place.

The single source of truth is `__version__` in
`mcp_server/src/vectorworks_mcp/__init__.py` (pyproject.toml reads it via hatch).
The plugin, the embedded runtime and the docs carry literal copies because they
are built or read outside Python; this script rewrites all of them together, and
`mcp_server/tests/test_version_consistency.py` fails CI if any copy drifts.

Usage:
    python3 scripts/bump_version.py 3.2.1     # set a new version
    python3 scripts/bump_version.py --check   # report mismatches, exit 1 if any
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SEMVER = r"\d+\.\d+\.\d+"

# (file, regex with one group around the version, human label)
LOCATIONS: list[tuple[str, str, str]] = [
    ("mcp_server/src/vectorworks_mcp/__init__.py", rf'__version__ = "({SEMVER})"', "Python package __version__"),
    ("mcp_server/src/vectorworks_mcp/__init__.py", rf"server package \(v({SEMVER})\)", "Python package docstring"),
    ("mcp_server/src/vectorworks_mcp/server.py", rf"MCP bridge \(v({SEMVER})\)", "MCP server instructions"),
    ("vw_runtime/__init__.py", rf'VERSION = "({SEMVER})"', "Embedded runtime VERSION"),
    ("plugin/src/JsonProtocol.h", rf'kPluginVersion\s+= "({SEMVER})"', "Plugin kPluginVersion"),
    ("plugin/Info.plist", rf"<key>CFBundleShortVersionString</key>\s*<string>({SEMVER})</string>", "Info.plist short version"),
    ("plugin/Info.plist", rf"<key>CFBundleVersion</key>\s*<string>({SEMVER})</string>", "Info.plist bundle version"),
    ("README.md", rf"^# Vectorworks 2026 MCP Bridge \(v({SEMVER})\)", "README title"),
]


def source_version() -> str:
    text = (REPO / LOCATIONS[0][0]).read_text(encoding="utf-8")
    match = re.search(LOCATIONS[0][1], text)
    if not match:
        raise SystemExit("Could not find __version__ in the Python package.")
    return match.group(1)


def found_versions() -> list[tuple[str, str, list[str]]]:
    """Return (file, label, versions found) for every location."""
    out = []
    for rel, pattern, label in LOCATIONS:
        text = (REPO / rel).read_text(encoding="utf-8")
        out.append((rel, label, re.findall(pattern, text, flags=re.MULTILINE)))
    return out


def check() -> int:
    expected = source_version()
    bad = 0
    for rel, label, versions in found_versions():
        if not versions:
            print(f"MISSING  {label} ({rel})")
            bad += 1
        elif any(v != expected for v in versions):
            print(f"MISMATCH {label} ({rel}): {sorted(set(versions))} != {expected}")
            bad += 1
    if not bad:
        print(f"All {len(LOCATIONS)} version locations are {expected}.")
    return 1 if bad else 0


def bump(new: str) -> int:
    if not re.fullmatch(SEMVER, new):
        raise SystemExit(f"'{new}' is not MAJOR.MINOR.PATCH")
    for rel, pattern, label in LOCATIONS:
        path = REPO / rel
        text = path.read_text(encoding="utf-8")

        def repl(m: re.Match[str]) -> str:
            start, end = m.span(1)
            return m.group(0)[: start - m.start()] + new + m.group(0)[end - m.start():]

        updated, count = re.subn(pattern, repl, text, flags=re.MULTILINE)
        if count == 0:
            raise SystemExit(f"Pattern for {label} not found in {rel}")
        path.write_text(updated, encoding="utf-8")
        print(f"{label:32} {rel}  ({count}x)")
    return check()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    sys.exit(check() if sys.argv[1] == "--check" else bump(sys.argv[1]))
