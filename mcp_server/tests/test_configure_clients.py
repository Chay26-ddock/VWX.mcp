"""Unit tests for `scripts/configure_clients.py` and `scripts/install_slash_commands.py`."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"


def _load_mod(name: str, filename: str):
    path = SCRIPTS_DIR / filename
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_configure_file_preserves_existing_servers_and_creates_backup(tmp_path):
    mod = _load_mod("configure_clients", "configure_clients.py")
    cfg_path = tmp_path / "claude_desktop_config.json"
    original = {
        "mcpServers": {
            "vwx-bridge": {"command": "/legacy/vwx", "args": []},
            "speckle": {"command": "/usr/local/bin/speckle"},
        },
        "preferences": {"theme": "dark"},
    }
    cfg_path.write_text(json.dumps(original, indent=2), encoding="utf-8")

    entry = {
        "command": "/path/to/vectorworks-mcp",
        "args": ["--transport", "stdio"],
        "env": {"VW_MCP_HOST": "127.0.0.1", "VW_MCP_PORT": "9878"},
    }

    # Dry-run leaves disk untouched
    dry = mod.configure_file(cfg_path, "vectorworks", entry, dry_run=True)
    assert dry["changed"] is True
    assert dry["backup_path"] is None
    assert json.loads(cfg_path.read_text()) == original

    # Real run creates backup, adds 'vectorworks', preserves 'vwx-bridge' and top-level keys
    res = mod.configure_file(cfg_path, "vectorworks", entry, dry_run=False)
    assert res["changed"] is True
    assert res["backup_path"] is not None
    assert Path(res["backup_path"]).is_file()
    assert sorted(res["preserved_servers"]) == ["speckle", "vwx-bridge"]

    after = json.loads(cfg_path.read_text())
    assert after["preferences"] == {"theme": "dark"}
    assert after["mcpServers"]["vwx-bridge"] == original["mcpServers"]["vwx-bridge"]
    assert after["mcpServers"]["speckle"] == original["mcpServers"]["speckle"]
    assert after["mcpServers"]["vectorworks"] == entry

    # Second run is idempotent (changed=False, no new backup)
    res2 = mod.configure_file(cfg_path, "vectorworks", entry, dry_run=False)
    assert res2["changed"] is False
    assert res2["backup_path"] is None


def test_cleanup_legacy_removes_vwx_bridge_and_vsm_safely(tmp_path):
    mod = _load_mod("configure_clients", "configure_clients.py")
    cfg_path = tmp_path / "claude_desktop_config.json"
    vsm_path = tmp_path / "vwx-sync.vsm"
    vsm_path.write_text("legacy plugin", encoding="utf-8")

    original = {
        "mcpServers": {
            "vwx-bridge": {"command": "/legacy/vwx", "args": []},
            "speckle": {"command": "/usr/local/bin/speckle"},
        },
        "preferences": {"theme": "dark"},
    }
    cfg_path.write_text(json.dumps(original, indent=2), encoding="utf-8")
    entry = {"command": str(Path.home() / ".vectorworks-mcp/server/.venv/bin/vectorworks-mcp"), "args": ["--transport", "stdio"]}

    # Dry-run must NOT delete vwx-bridge or vwx-sync.vsm
    dry_cfg = mod.configure_file(cfg_path, "vectorworks", entry, dry_run=True, remove_keys=("vwx-bridge",))
    dry_vsm = mod.cleanup_legacy_plugin(vsm_path, dry_run=True)
    assert dry_cfg["removed_servers"] == ["vwx-bridge"]
    assert dry_vsm["would_remove"] is True and dry_vsm["removed"] is False
    assert vsm_path.exists()
    assert "vwx-bridge" in json.loads(cfg_path.read_text())["mcpServers"]

    # Real run creates backup, removes vwx-bridge & vwx-sync.vsm, preserves speckle & preferences
    real_cfg = mod.configure_file(cfg_path, "vectorworks", entry, dry_run=False, remove_keys=("vwx-bridge",))
    real_vsm = mod.cleanup_legacy_plugin(vsm_path, dry_run=False, backup_dir=tmp_path / "backups")
    assert real_cfg["removed_servers"] == ["vwx-bridge"]
    assert real_cfg["backup_path"] is not None and Path(real_cfg["backup_path"]).is_file()
    assert real_vsm["removed"] is True and not vsm_path.exists()
    assert Path(real_vsm["backup_path"]).read_text(encoding="utf-8") == "legacy plugin"  # moved, not deleted

    after = json.loads(cfg_path.read_text())
    assert "vwx-bridge" not in after["mcpServers"]
    assert after["mcpServers"]["speckle"] == original["mcpServers"]["speckle"]
    assert after["mcpServers"]["vectorworks"] == entry
    assert after["preferences"] == {"theme": "dark"}


def test_default_server_dir_is_outside_desktop():
    mod = _load_mod("configure_clients", "configure_clients.py")
    assert "Desktop" not in str(mod.INSTALLED_SERVER_DIR)
    assert str(mod.INSTALLED_SERVER_DIR).endswith(".vectorworks-mcp/server")


def test_install_slash_commands_dry_run_and_idempotent(tmp_path):
    mod = _load_mod("install_slash_commands", "install_slash_commands.py")
    assert str(mod.ANTIGRAVITY_SKILL_FILE).endswith(".gemini/config/skills/vw-workflows/SKILL.md")
    cc_dir = tmp_path / "claude_commands"
    ag_skill = tmp_path / "gemini_config_skills" / "vw-workflows" / "SKILL.md"

    # Dry-run writes nothing
    dry = mod.install_all(
        targets=["claude-code", "antigravity"],
        dry_run=True,
        claude_commands_dir=cc_dir,
        antigravity_skill_file=ag_skill,
    )
    assert not cc_dir.exists()
    assert not ag_skill.exists()
    assert len(dry["targets"]["claude-code"]) == 4
    assert all(item["changed"] for item in dry["targets"]["claude-code"])

    # Real install writes all 4 commands + Antigravity skill
    res = mod.install_all(
        targets=["claude-code", "antigravity"],
        dry_run=False,
        claude_commands_dir=cc_dir,
        antigravity_skill_file=ag_skill,
    )
    assert {p.name for p in cc_dir.glob("*.md")} == {
        "vw-clean-drawing.md",
        "vw-create-viewport.md",
        "vw-dim-viewport.md",
        "vw-export-sheets.md",
    }
    assert ag_skill.is_file()
    skill_text = ag_skill.read_text(encoding="utf-8")
    assert "name: vw-workflows" in skill_text
    assert all(item["changed"] for item in res["targets"]["claude-code"])

    # Second run is idempotent
    res2 = mod.install_all(
        targets=["claude-code", "antigravity"],
        dry_run=False,
        claude_commands_dir=cc_dir,
        antigravity_skill_file=ag_skill,
    )
    assert all(not item["changed"] for item in res2["targets"]["claude-code"])
    assert res2["targets"]["antigravity"][0]["changed"] is False
