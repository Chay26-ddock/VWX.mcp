"""Studio Presets store (JSON-backed, per-studio/client reusable presets).

Stores reusable settings for Auto-Dimensioning, Auto-Tagging, Clean Drawing,
and Handover Pipelines in ~/.vectorworks-mcp/studio_presets.json (overridable
via VW_MCP_PRESETS_PATH for isolated testing).
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any


BUILTIN_PRESETS: dict[str, dict[str, Any]] = {
    "D/DOCK Standard": {
        "name": "D/DOCK Standard",
        "builtin": True,
        "description": "D/DOCK Amsterdam interior architecture defaults (D/DOCK dim style, LF/FFL tags, full handover).",
        "auto_dim": {
            "mode": "viewports",
            "detail_level": "rooms",
            "dim_standard": "D/DOCK",
            "dim_class": "auto",
            "sides": ["top", "right"],
            "min_segment_mm": 150,
            "include_openings": True,
            "clear_existing": False,
        },
        "auto_tag": {
            "mode": "design_layer",
            "categories": ["furniture", "lighting", "walls", "plinths", "electrical"],
            "skip_already_tagged": True,
            "avoid_overlap": True,
            "draw_leaders": True,
            "offset_mm": 0.0,
            "attach_record": "",
            "style_map": {
                "furniture": "LF Tags",
                "lighting": "__studio_badge__",
                "walls": "__studio_badge__",
                "plinths": "FFL TAG FLOOR",
                "electrical": "__studio_badge__",
            },
            "class_map": {
                "furniture": "82 STANDARD FURNITURE-text & dimensions",
                "lighting": "63 LIGHTING-text & dimensions",
                "walls": "42 INNER WALL FINISH-text & dimensions",
                "plinths": "43 FLOOR FINISH-TAGS",
                "electrical": "60 E INSTALLATIONS-text & dimensions",
            },
        },
        "handover": {
            "run_qa_gate": True,
            "strict_qa_gate": False,
            "stamp_title_blocks": False,
            "update_viewports": True,
            "publish_pdf": True,
            "publish_dwg": False,
            "export_ffe": True,
            "ffe_template": "studio_full",
            "export_register": True,
        },
    },
    "Client Presentation Issue": {
        "name": "Client Presentation Issue",
        "builtin": True,
        "description": "Clean client-facing package: Rooms auto-dim, clean FF&E presentation Excel, PDF sheets only.",
        "auto_dim": {
            "mode": "viewports",
            "detail_level": "overall",
            "dim_standard": "auto",
            "dim_class": "auto",
            "sides": ["top", "right"],
            "min_segment_mm": 200,
            "include_openings": False,
            "clear_existing": False,
        },
        "auto_tag": {
            "mode": "viewports",
            "categories": ["furniture", "lighting"],
            "skip_already_tagged": True,
            "avoid_overlap": True,
            "draw_leaders": True,
            "offset_mm": 0.0,
            "attach_record": "",
            "style_map": {},
            "class_map": {},
        },
        "handover": {
            "run_qa_gate": True,
            "strict_qa_gate": False,
            "stamp_title_blocks": True,
            "update_viewports": True,
            "publish_pdf": True,
            "publish_dwg": False,
            "export_ffe": True,
            "ffe_template": "client_presentation",
            "export_register": True,
        },
    },
    "Procurement & Tender Package": {
        "name": "Procurement & Tender Package",
        "builtin": True,
        "description": "Full tender package: detailed dims with openings, PDF + DWG sheets, QS Procurement Excel.",
        "auto_dim": {
            "mode": "viewports",
            "detail_level": "detailed",
            "dim_standard": "auto",
            "dim_class": "auto",
            "sides": ["top", "right", "bottom", "left"],
            "min_segment_mm": 120,
            "include_openings": True,
            "clear_existing": False,
        },
        "auto_tag": {
            "mode": "design_layer",
            "categories": ["furniture", "lighting", "walls", "plinths", "electrical"],
            "skip_already_tagged": True,
            "avoid_overlap": True,
            "draw_leaders": True,
            "offset_mm": 0.0,
            "attach_record": "",
            "style_map": {},
            "class_map": {},
        },
        "handover": {
            "run_qa_gate": True,
            "strict_qa_gate": True,
            "stamp_title_blocks": True,
            "update_viewports": True,
            "publish_pdf": True,
            "publish_dwg": True,
            "export_ffe": True,
            "ffe_template": "procurement_qs",
            "export_register": True,
        },
    },
}


def presets_file_path() -> Path:
    env = os.environ.get("VW_MCP_PRESETS_PATH", "").strip()
    if env:
        return Path(env).expanduser()
    return Path.home() / ".vectorworks-mcp" / "studio_presets.json"


def _read_user_presets(path: Path | None = None) -> dict[str, dict[str, Any]]:
    target = path or presets_file_path()
    if not target.exists():
        return {}
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return {
                str(k): v
                for k, v in raw.items()
                if isinstance(v, dict)
            }
    except Exception:
        pass
    return {}


def _write_user_presets(data: dict[str, dict[str, Any]], path: Path | None = None) -> None:
    target = path or presets_file_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def list_presets(path: Path | None = None) -> list[dict[str, Any]]:
    """Return built-in presets merged with user-saved presets."""
    merged: dict[str, dict[str, Any]] = {}
    for name, preset in BUILTIN_PRESETS.items():
        merged[name] = dict(preset)
    for name, preset in _read_user_presets(path).items():
        item = dict(preset)
        item["name"] = name
        item["builtin"] = False
        merged[name] = item
    return sorted(merged.values(), key=lambda p: (not p.get("builtin", False), p["name"].lower()))


def save_preset(name: str, payload: dict[str, Any], path: Path | None = None) -> dict[str, Any]:
    """Create or update a user studio preset."""
    clean_name = str(name or "").strip()[:80]
    if not clean_name:
        raise ValueError("Preset name is required.")
    user = _read_user_presets(path)
    entry = {
        "name": clean_name,
        "builtin": False,
        "description": str(payload.get("description") or "").strip()[:240],
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "auto_dim": payload.get("auto_dim") if isinstance(payload.get("auto_dim"), dict) else {},
        "auto_tag": payload.get("auto_tag") if isinstance(payload.get("auto_tag"), dict) else {},
        "handover": payload.get("handover") if isinstance(payload.get("handover"), dict) else {},
    }
    user[clean_name] = entry
    _write_user_presets(user, path)
    return entry


def delete_preset(name: str, path: Path | None = None) -> bool:
    """Delete a user-saved preset. Returns False if built-in or not found."""
    clean_name = str(name or "").strip()
    user = _read_user_presets(path)
    if clean_name not in user:
        return False
    del user[clean_name]
    _write_user_presets(user, path)
    return True


def import_presets_json(raw_data: Any, path: Path | None = None) -> int:
    """Import one preset dict or a list/map of presets into user presets."""
    items: list[dict[str, Any]] = []
    if isinstance(raw_data, list):
        items = [x for x in raw_data if isinstance(x, dict) and x.get("name")]
    elif isinstance(raw_data, dict):
        if "name" in raw_data and ("auto_dim" in raw_data or "auto_tag" in raw_data or "handover" in raw_data):
            items = [raw_data]
        elif isinstance(raw_data.get("presets"), list):
            items = [x for x in raw_data["presets"] if isinstance(x, dict) and x.get("name")]
        else:
            for k, v in raw_data.items():
                if isinstance(v, dict):
                    obj = dict(v)
                    obj.setdefault("name", str(k))
                    items.append(obj)
    if not items:
        raise ValueError("No valid preset entries found in JSON.")
    count = 0
    for it in items[:50]:
        save_preset(str(it["name"]), it, path=path)
        count += 1
    return count
