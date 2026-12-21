#!/usr/bin/env python3
"""Idempotent, backup-creating MCP client configurator for Vectorworks MCP v3.

Registers the live Vectorworks 2026 MCP server under key `"vectorworks"`,
leaving every other configured MCP server untouched. `--cleanup-legacy` also retires `"vwx-bridge"`.

Supported clients:
  - antigravity    : ~/.gemini/config/mcp_config.json
  - claude-desktop : ~/Library/Application Support/Claude/claude_desktop_config.json
  - claude-code    : ~/.claude.json
"""

from __future__ import annotations

import argparse
import copy
import datetime
import json
import shutil
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
MCP_SERVER_DIR = REPO_ROOT / "mcp_server"
INSTALLED_SERVER_DIR = Path.home() / ".vectorworks-mcp" / "server"
DEFAULT_UV_BIN = Path("/opt/homebrew/bin/uv")
DEFAULT_SERVER_KEY = "vectorworks"
DEFAULT_PORT = "9878"

CLIENT_PATHS: dict[str, Path] = {
    "antigravity": Path.home() / ".gemini" / "config" / "mcp_config.json",
    "claude-desktop": Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json",
    "claude-code": Path.home() / ".claude.json",
}


def resolve_server_entry(
    *,
    mcp_server_dir: Path = INSTALLED_SERVER_DIR,
    port: str = DEFAULT_PORT,
    use_venv_binary: bool = True,
) -> dict[str, Any]:
    """Build the stdio MCP server config entry for `vectorworks`.

    Defaults to `~/.vectorworks-mcp/server/.venv/bin/vectorworks-mcp` so macOS
    TCC-restricted clients (such as Claude Desktop) never touch `~/Desktop`.
    """
    venv_bin = mcp_server_dir / ".venv" / "bin" / "vectorworks-mcp"
    if use_venv_binary and venv_bin.exists():
        return {
            "command": str(venv_bin),
            "args": ["--transport", "stdio"],
            "env": {
                "VW_MCP_HOST": "127.0.0.1",
                "VW_MCP_PORT": str(port),
            },
        }
    uv_bin = str(DEFAULT_UV_BIN) if DEFAULT_UV_BIN.exists() else (shutil.which("uv") or "uv")
    return {
        "command": uv_bin,
        "args": [
            "--directory",
            str(mcp_server_dir),
            "run",
            "vectorworks-mcp",
            "--transport",
            "stdio",
        ],
        "env": {
            "VW_MCP_HOST": "127.0.0.1",
            "VW_MCP_PORT": str(port),
        },
    }


LEGACY_SERVER_KEY = "vwx-bridge"
LEGACY_VW_PLUGIN_PATH = (
    Path.home() / "Library" / "Application Support" / "Vectorworks" / "2026" / "Plug-ins" / "vwx-sync.vsm"
)

LEGACY_BACKUP_DIR = Path.home() / ".vectorworks-mcp" / "backups"


def merge_server_config(
    existing: dict[str, Any] | None,
    server_key: str,
    entry: dict[str, Any],
    *,
    remove_keys: tuple[str, ...] = (),
) -> tuple[dict[str, Any], bool, list[str]]:
    """Return (updated_config, changed, removed_keys) without touching unrelated keys or MCP servers."""
    base: dict[str, Any] = copy.deepcopy(existing) if isinstance(existing, dict) else {}
    servers = base.get("mcpServers")
    if not isinstance(servers, dict):
        servers = {}
        base["mcpServers"] = servers

    changed = False
    removed: list[str] = []
    for rk in remove_keys:
        if rk != server_key and rk in servers:
            del servers[rk]
            removed.append(rk)
            changed = True

    if servers.get(server_key) != entry:
        servers[server_key] = copy.deepcopy(entry)
        changed = True

    return base, changed, removed


def configure_file(
    path: Path,
    server_key: str,
    entry: dict[str, Any],
    *,
    dry_run: bool = False,
    remove_keys: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Update a single client JSON config file safely with timestamped backup."""
    existed = path.exists()
    existing_data: dict[str, Any] = {}
    if existed:
        raw = path.read_text(encoding="utf-8")
        if raw.strip():
            existing_data = json.loads(raw)
            if not isinstance(existing_data, dict):
                raise ValueError(f"Config file {path} does not contain a JSON object at top level.")

    updated, changed, removed = merge_server_config(
        existing_data,
        server_key,
        entry,
        remove_keys=remove_keys,
    )
    preserved_servers = [k for k in updated.get("mcpServers", {}) if k != server_key]

    result: dict[str, Any] = {
        "path": str(path),
        "existed": existed,
        "changed": changed,
        "dry_run": dry_run,
        "server_key": server_key,
        "removed_servers": removed,
        "preserved_servers": preserved_servers,
        "backup_path": None,
    }

    if dry_run or not changed:
        return result

    path.parent.mkdir(parents=True, exist_ok=True)
    if existed:
        ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = path.with_name(f"{path.name}.bak.{ts}")
        shutil.copy2(path, backup)
        result["backup_path"] = str(backup)

    tmp = path.with_name(f"{path.name}.tmp")
    tmp.write_text(json.dumps(updated, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)
    return result


def cleanup_legacy_plugin(
    plugin_path: Path = LEGACY_VW_PLUGIN_PATH,
    *,
    dry_run: bool = False,
    backup_dir: Path | None = None,
) -> dict[str, Any]:
    """Move legacy `vwx-sync.vsm` out of the Plug-ins folder into a backup folder; nothing is deleted."""
    existed = plugin_path.exists() or plugin_path.is_symlink()
    removed = False
    backup: Path | None = None
    if existed and not dry_run:
        ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = (backup_dir or LEGACY_BACKUP_DIR) / f"{plugin_path.name}.bak.{ts}"
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(plugin_path), str(backup))
        removed = True
    return {
        "path": str(plugin_path),
        "existed": existed,
        "removed": removed,
        "would_remove": existed and dry_run,
        "dry_run": dry_run,
        "backup_path": str(backup) if backup else None,
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Register the Vectorworks 2026 MCP server in Antigravity, Claude Desktop, and Claude Code."
    )
    parser.add_argument(
        "--clients",
        default="antigravity,claude-desktop,claude-code",
        help="Comma-separated list of clients: antigravity,claude-desktop,claude-code",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview changes without modifying any files on disk.",
    )
    parser.add_argument(
        "--cleanup-legacy",
        action="store_true",
        help=(
            "Remove legacy 'vwx-bridge' entry from Claude Desktop config (with backup) "
            "and move vwx-sync.vsm from the Vectorworks 2026 Plug-ins folder to ~/.vectorworks-mcp/backups "
            "(leaves any local VW archive folders untouched)."
        ),
    )
    parser.add_argument(
        "--plugins-dir",
        type=Path,
        default=LEGACY_VW_PLUGIN_PATH.parent,
        help="Vectorworks 2026 Plug-ins folder to clean up (default: the standard user folder).",
    )
    parser.add_argument(
        "--port",
        default=DEFAULT_PORT,
        help="TCP port of the Vectorworks MCP C++ plugin (default: 9878).",
    )
    parser.add_argument(
        "--server-key",
        default=DEFAULT_SERVER_KEY,
        help="Key under mcpServers (default: 'vectorworks').",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit machine-readable JSON output.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    requested = [c.strip() for c in args.clients.split(",") if c.strip()]
    invalid = [c for c in requested if c not in CLIENT_PATHS]
    if invalid:
        print(
            f"Error: unknown client(s): {', '.join(invalid)}. "
            f"Valid choices: {', '.join(CLIENT_PATHS)}",
            file=sys.stderr,
        )
        return 2

    entry = resolve_server_entry(port=str(args.port))
    summary: dict[str, Any] = {
        "server_key": args.server_key,
        "entry": entry,
        "dry_run": args.dry_run,
        "cleanup_legacy": args.cleanup_legacy,
        "clients": {},
    }

    for client_name in requested:
        target = CLIENT_PATHS[client_name]
        remove_keys = (LEGACY_SERVER_KEY,) if (args.cleanup_legacy and client_name == "claude-desktop") else ()
        res = configure_file(
            target,
            args.server_key,
            entry,
            dry_run=args.dry_run,
            remove_keys=remove_keys,
        )
        summary["clients"][client_name] = res

    if args.cleanup_legacy:
        summary["legacy_plugin"] = cleanup_legacy_plugin(
            args.plugins_dir / LEGACY_VW_PLUGIN_PATH.name, dry_run=args.dry_run
        )

    if args.as_json:
        print(json.dumps(summary, indent=2))
    else:
        mode = "[DRY RUN] " if args.dry_run else ""
        print(f"{mode}Vectorworks MCP server entry ({args.server_key}):")
        print(json.dumps(entry, indent=2))
        print()
        for cname, info in summary["clients"].items():
            status = "unchanged" if not info["changed"] else ("would update" if args.dry_run else "updated" if info["existed"] else "created")
            print(f"- {cname}: {status} ({info['path']})")
            print(f"    preserved servers: {info['preserved_servers']}")
            if info["removed_servers"]:
                verb = "would remove" if args.dry_run else "removed"
                print(f"    {verb} legacy : {info['removed_servers']}")
            if info["backup_path"]:
                print(f"    backup created   : {info['backup_path']}")
            elif info["changed"] and not info["existed"]:
                print("    backup           : none needed, there was no earlier file")
        if "legacy_plugin" in summary:
            lp = summary["legacy_plugin"]
            if lp["existed"]:
                action = "would move to backup" if args.dry_run else "moved to backup"
                print(f"- legacy plugin: {action} ({lp['path']})")
                if lp["backup_path"]:
                    print(f"    backup           : {lp['backup_path']}")
            else:
                print(f"- legacy plugin: already absent ({lp['path']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
