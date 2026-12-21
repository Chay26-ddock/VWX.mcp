"""Local per-user accounts, saved project workspace, and activity history store.

Stores studio user profiles and per-user data under:
    ~/.vectorworks-mcp/users/  (overridable via VW_MCP_USERS_DIR for isolated tests)

Each user gets their own isolated folder:
    <users_dir>/<user_id>/profile.json
    <users_dir>/<user_id>/projects.json
    <users_dir>/<user_id>/history.json
    <users_dir>/<user_id>/presets.json
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import time
from pathlib import Path
from typing import Any


def users_root_dir() -> Path:
    env = os.environ.get("VW_MCP_USERS_DIR", "").strip()
    if env:
        return Path(env).expanduser()
    return Path.home() / ".vectorworks-mcp" / "users"


def _slugify_user_id(name: str) -> str:
    clean = re.sub(r"[^a-z0-9]+", "-", (name or "").strip().lower()).strip("-")
    return clean[:40] or ("user-" + secrets.token_hex(3))


def _initials(name: str) -> str:
    parts = [p for p in re.split(r"[\s._-]+", (name or "").strip()) if p]
    if not parts:
        return "U"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[-1][0]).upper()


def _hash_pin(pin: str) -> dict[str, str]:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), bytes.fromhex(salt), 120_000)
    return {"salt": salt, "hash": dk.hex()}


def _verify_pin(pin: str, stored: dict[str, str] | None) -> bool:
    if not stored or not stored.get("hash") or not stored.get("salt"):
        return True
    dk = hashlib.pbkdf2_hmac("sha256", (pin or "").encode("utf-8"), bytes.fromhex(stored["salt"]), 120_000)
    return hmac.compare_digest(dk.hex(), stored["hash"])


def _user_dir(user_id: str) -> Path:
    safe_id = re.sub(r"[^a-z0-9_-]+", "", (user_id or "").lower())
    if not safe_id:
        raise ValueError("Invalid user_id.")
    return users_root_dir() / safe_id


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def _public_profile(profile: dict[str, Any], projects: list[dict[str, Any]] | None = None, history_count: int = 0) -> dict[str, Any]:
    return {
        "user_id": profile.get("user_id", ""),
        "display_name": profile.get("display_name", ""),
        "initials": profile.get("initials") or _initials(profile.get("display_name", "")),
        "role": profile.get("role", "Designer"),
        "has_pin": bool(profile.get("pin_auth") and profile["pin_auth"].get("hash")),
        "created_at": profile.get("created_at", ""),
        "last_login": profile.get("last_login", ""),
        "project_count": len(projects) if projects is not None else 0,
        "history_count": history_count,
    }


def list_users() -> list[dict[str, Any]]:
    root = users_root_dir()
    if not root.exists():
        return []
    out: list[dict[str, Any]] = []
    for sub in sorted(root.iterdir()):
        if not sub.is_dir():
            continue
        prof = _read_json(sub / "profile.json", None)
        if not isinstance(prof, dict) or not prof.get("user_id"):
            continue
        projs = _read_json(sub / "projects.json", [])
        hist = _read_json(sub / "history.json", [])
        out.append(_public_profile(prof, projs if isinstance(projs, list) else [], len(hist) if isinstance(hist, list) else 0))
    out.sort(key=lambda u: u.get("last_login") or "", reverse=True)
    return out


def get_user(user_id: str) -> dict[str, Any] | None:
    try:
        udir = _user_dir(user_id)
    except ValueError:
        return None
    prof = _read_json(udir / "profile.json", None)
    if not isinstance(prof, dict) or not prof.get("user_id"):
        return None
    projs = _read_json(udir / "projects.json", [])
    hist = _read_json(udir / "history.json", [])
    return _public_profile(prof, projs if isinstance(projs, list) else [], len(hist) if isinstance(hist, list) else 0)


def register_user(display_name: str, role: str = "Interior Architect", pin: str = "") -> dict[str, Any]:
    clean_name = str(display_name or "").strip()[:60]
    if not clean_name:
        raise ValueError("Display name is required.")
    clean_role = str(role or "Interior Architect").strip()[:60] or "Interior Architect"
    clean_pin = str(pin or "").strip()
    if clean_pin and len(clean_pin) < 4:
        raise ValueError("PIN / passcode must be at least 4 characters (or leave blank for quick login).")

    base_id = _slugify_user_id(clean_name)
    uid = base_id
    udir = _user_dir(uid)
    if (udir / "profile.json").exists():
        uid = f"{base_id}-{secrets.token_hex(2)}"
        udir = _user_dir(uid)

    now = time.strftime("%Y-%m-%d %H:%M:%S")
    profile = {
        "user_id": uid,
        "display_name": clean_name,
        "initials": _initials(clean_name),
        "role": clean_role,
        "pin_auth": _hash_pin(clean_pin) if clean_pin else None,
        "created_at": now,
        "last_login": now,
    }
    _write_json(udir / "profile.json", profile)
    _write_json(udir / "projects.json", [])
    _write_json(udir / "history.json", [])
    return _public_profile(profile, [], 0)


def authenticate_user(user_id: str, pin: str = "") -> dict[str, Any]:
    udir = _user_dir(user_id)
    prof = _read_json(udir / "profile.json", None)
    if not isinstance(prof, dict) or not prof.get("user_id"):
        raise ValueError("User profile not found.")
    if not _verify_pin(pin, prof.get("pin_auth")):
        raise PermissionError("Incorrect PIN / passcode.")
    prof["last_login"] = time.strftime("%Y-%m-%d %H:%M:%S")
    _write_json(udir / "profile.json", prof)
    projs = _read_json(udir / "projects.json", [])
    hist = _read_json(udir / "history.json", [])
    return _public_profile(prof, projs if isinstance(projs, list) else [], len(hist) if isinstance(hist, list) else 0)


def delete_user(user_id: str) -> dict[str, Any]:
    """Permanently remove a local studio profile and its isolated projects/history/presets folder."""
    udir = _user_dir(user_id)
    prof = _read_json(udir / "profile.json", None)
    if not isinstance(prof, dict) or not prof.get("user_id"):
        raise ValueError("User profile not found.")
    root_resolved = users_root_dir().resolve()
    udir_resolved = udir.resolve()
    if udir_resolved == root_resolved or root_resolved not in udir_resolved.parents:
        raise ValueError("Refused to delete outside users root directory.")
    removed = _public_profile(prof, [], 0)
    shutil.rmtree(udir_resolved)
    return removed


def user_presets_path(user_id: str) -> Path:
    return _user_dir(user_id) / "presets.json"


def list_user_projects(user_id: str) -> list[dict[str, Any]]:
    udir = _user_dir(user_id)
    raw = _read_json(udir / "projects.json", [])
    projs = [p for p in raw if isinstance(p, dict)] if isinstance(raw, list) else []
    projs.sort(key=lambda p: (not bool(p.get("pinned")), p.get("last_opened") or ""), reverse=False)
    # Sort pinned first, then most recently opened
    projs.sort(key=lambda p: p.get("last_opened") or "", reverse=True)
    projs.sort(key=lambda p: not bool(p.get("pinned")))
    return projs


def upsert_user_project(user_id: str, project: dict[str, Any]) -> dict[str, Any]:
    udir = _user_dir(user_id)
    if not (udir / "profile.json").exists():
        raise ValueError("User profile not found.")
    doc_name = str(project.get("doc_name") or "").strip()[:160]
    if not doc_name:
        raise ValueError("doc_name is required.")
    doc_path = str(project.get("doc_path") or "").strip()[:500]
    proj_id = str(project.get("id") or "").strip() or _slugify_user_id(Path(doc_name).stem)
    now = time.strftime("%Y-%m-%d %H:%M:%S")

    projs = list_user_projects(user_id)
    existing = next((p for p in projs if p.get("id") == proj_id or (p.get("doc_name") or "").lower() == doc_name.lower()), None)
    if existing:
        existing["doc_name"] = doc_name
        if doc_path:
            existing["doc_path"] = doc_path
        if "client" in project and project["client"] is not None:
            existing["client"] = str(project["client"]).strip()[:120]
        if "phase" in project and project["phase"] is not None:
            existing["phase"] = str(project["phase"]).strip()[:60]
        if "notes" in project and project["notes"] is not None:
            existing["notes"] = str(project["notes"]).strip()[:500]
        if "pinned" in project:
            existing["pinned"] = bool(project["pinned"])
        if isinstance(project.get("meta"), dict):
            existing["meta"] = {**(existing.get("meta") or {}), **project["meta"]}
        existing["last_opened"] = now
        entry = existing
    else:
        entry = {
            "id": proj_id,
            "doc_name": doc_name,
            "doc_path": doc_path,
            "client": str(project.get("client") or "").strip()[:120],
            "phase": str(project.get("phase") or "Design").strip()[:60],
            "notes": str(project.get("notes") or "").strip()[:500],
            "pinned": bool(project.get("pinned", False)),
            "meta": project.get("meta") if isinstance(project.get("meta"), dict) else {},
            "created_at": now,
            "last_opened": now,
        }
        projs.insert(0, entry)

    _write_json(udir / "projects.json", projs[:100])
    return entry


def delete_user_project(user_id: str, project_id: str) -> bool:
    udir = _user_dir(user_id)
    projs = list_user_projects(user_id)
    kept = [p for p in projs if p.get("id") != project_id]
    if len(kept) == len(projs):
        return False
    _write_json(udir / "projects.json", kept)
    return True


def list_user_history(user_id: str, doc_name: str = "", limit: int = 100) -> list[dict[str, Any]]:
    udir = _user_dir(user_id)
    raw = _read_json(udir / "history.json", [])
    hist = [h for h in raw if isinstance(h, dict)] if isinstance(raw, list) else []
    if doc_name:
        dl = doc_name.strip().lower()
        hist = [h for h in hist if (h.get("doc_name") or "").strip().lower() == dl]
    return hist[: max(1, min(300, int(limit or 100)))]


def append_user_history(user_id: str, message: str, doc_name: str = "", category: str = "action") -> dict[str, Any]:
    udir = _user_dir(user_id)
    if not (udir / "profile.json").exists():
        raise ValueError("User profile not found.")
    raw = _read_json(udir / "history.json", [])
    hist = [h for h in raw if isinstance(h, dict)] if isinstance(raw, list) else []
    entry = {
        "id": secrets.token_hex(6),
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "doc_name": str(doc_name or "").strip()[:160],
        "category": str(category or "action").strip()[:40],
        "message": str(message or "").strip()[:400],
    }
    hist.insert(0, entry)
    _write_json(udir / "history.json", hist[:250])
    return entry
