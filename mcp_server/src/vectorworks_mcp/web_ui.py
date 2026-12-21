"""Local Web Control Panel for Vectorworks 2026 MCP Bridge (v3.2).

Serves a zero-CDN, single-page architectural CAD studio UI strictly on 127.0.0.1
(default port 8766, overrideable via `--ui-port` or `VW_MCP_UI_PORT`), talking
directly to Vectorworks 2026 over the live C++ TCP bridge (`VWClient`).
"""

from __future__ import annotations

import asyncio
import base64
import datetime
import hmac
import json
import os
import queue
import re
import secrets
import socket
import subprocess
import tempfile
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from starlette.concurrency import run_in_threadpool
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from . import __version__
from . import ai_router as AR
from . import handover as HO
from . import planning as PL
from . import sheets as SH
from . import standards as S
from . import studio_presets as PR
from . import user_profiles as UP
from .client import VWBridgeError, VWConnectionError, get_client
from .standards import guard_reserved_layers
from .stats import VALID_AREA_STANDARDS, compute_drawing_stats, list_snapshots
from .web_ui_html import build_control_panel_html
from . import health as H
from .tools import planning_tools, safe_command, safe_native
from .tools.health_tools import run_health_check
from .tools.arch_tools import (
    PDF_UPGRADE_HINT,
    VALID_DETAIL_LEVELS,
    VALID_VP_RENDER_MODES,
    is_unknown_native_method,
)
from .tools.core_tools import VALID_RENDER_MODES, VALID_VIEWS

DEFAULT_UI_HOST = "127.0.0.1"
DEFAULT_UI_PORT = 8766

# Request guard for the Control Panel API (see PanelRequestGuard).
PANEL_TOKEN_HEADER = "x-vw-panel-token"
PANEL_TOKEN_PLACEHOLDER = "__PANEL_TOKEN__"
ALLOWED_PANEL_HOSTNAMES = frozenset({"127.0.0.1", "localhost"})

ALLOWED_AUDITS = frozenset(
    {
        "layer_census",
        "class_usage",
        "class_style_audit",
        "color_scan",
        "text_census",
        "vp_list",
    }
)

ALLOWED_CLEANUPS = frozenset(
    {
        "class_style",
        "setup_class",
        "reclass",
        "reclass_map",
    }
)


def _env_ui_port() -> int:
    raw = os.environ.get("VW_MCP_UI_PORT", str(DEFAULT_UI_PORT)).strip()
    try:
        val = int(raw)
        if 1 <= val <= 65535:
            return val
    except ValueError:
        pass
    return DEFAULT_UI_PORT


async def _read_json_body(request: Request) -> tuple[dict[str, Any] | None, JSONResponse | None]:
    raw = await request.body()
    if not raw.strip():
        return {}, None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, JSONResponse(
            {"ok": False, "error": {"code": "invalid_json", "message": f"Malformed JSON body: {exc}"}},
            status_code=400,
        )
    if not isinstance(data, dict):
        return None, JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "Request body must be a JSON object."}},
            status_code=400,
        )
    return data, None


def _clean(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if v is not None}


def _run_cmd_auto_reload(
    cmd: str,
    args: dict[str, Any] | None = None,
    *,
    undo_name: str | None = None,
    wrap_undo: bool = False,
    timeout_ms: int = 30000,
) -> dict[str, Any]:
    """Run a vw_runtime command; if Vectorworks hasn't reloaded new runtime modules yet, retry once with `_reload=True`."""
    client = get_client()
    try:
        return client.run_command(cmd, args=args, undo_name=undo_name, wrap_undo=wrap_undo, timeout_ms=timeout_ms)
    except VWBridgeError as exc:
        if "unknown vw_runtime command" not in exc.message.lower():
            raise
        retry_args = dict(args or {})
        retry_args["_reload"] = True
        return client.run_command(cmd, args=retry_args, undo_name=undo_name, wrap_undo=wrap_undo, timeout_ms=timeout_ms)


# ------------------------------------------------------------------ API routes
def _host_header_hostname(host: str) -> str:
    """Return the hostname part of a Host header value (handles `[::1]:port`)."""
    host = host.strip().lower()
    if host.startswith("["):
        return host[1 : host.find("]")] if "]" in host else host
    return host.rsplit(":", 1)[0] if ":" in host else host


_DEMO_MODE = False
_DEMO_SANDBOX_DIR: Path | None = None
_DEMO_BLOCKED_PATHS = frozenset({"/api/python", "/api/pick-file", "/api/ai/config"})


def _effective_output_dir(requested: str, fallback: str = "~/Desktop/VW_Exports") -> Path:
    """In Demo Mode, confine all file exports inside the temporary sandbox directory."""
    if _DEMO_MODE and _DEMO_SANDBOX_DIR is not None:
        out = (_DEMO_SANDBOX_DIR / "exports").resolve()
        out.mkdir(parents=True, exist_ok=True)
        return out
    return Path(requested or fallback).expanduser().resolve()


class PanelRequestGuard:
    """Pure-ASGI guard that keeps other websites from driving the Control Panel.

    In live mode, every request must carry Host 127.0.0.1 / localhost.
    In sandboxed `--demo` mode with `allow_remote_host=True`, remote LAN/tunnel
    hosts are allowed while still enforcing the per-launch token, JSON content-type,
    and blocking `/api/python` and `/api/pick-file`.
    """

    def __init__(
        self,
        app: ASGIApp,
        token: str,
        *,
        demo_mode: bool = False,
        allow_remote_host: bool = False,
    ) -> None:
        self.app = app
        self.token = token
        self.demo_mode = bool(demo_mode)
        self.allow_remote_host = bool(allow_remote_host and demo_mode)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        error = self._check(scope, headers)
        if error is not None:
            resp = JSONResponse({"ok": False, "error": {"code": "forbidden", "message": error}}, status_code=403)
            await resp(scope, receive, send)
            return
        await self.app(scope, receive, send)

    def _check(self, scope: Scope, headers: dict[str, str]) -> str | None:
        host = headers.get("host", "")
        if not self.allow_remote_host and _host_header_hostname(host) not in ALLOWED_PANEL_HOSTNAMES:
            return "Request host is not the local Control Panel."

        origin = headers.get("origin")
        if origin is not None:
            norm_origin = origin.strip().lower()
            allowed_origins = {f"http://{host.strip().lower()}"}
            if self.allow_remote_host:
                allowed_origins.add(f"https://{host.strip().lower()}")
            if norm_origin not in allowed_origins:
                return "Cross-origin requests to the Control Panel are not allowed."

        path = scope.get("path", "")
        method = scope.get("method", "GET").upper()
        if self.demo_mode and (path in ("/api/python", "/api/pick-file") or (path == "/api/ai/config" and method == "POST")):
            return "Disabled in Demo Preview Mode (read-only sandbox)."
        if not path.startswith("/api/"):
            return None

        supplied = headers.get(PANEL_TOKEN_HEADER, "")
        if not supplied or not hmac.compare_digest(supplied.encode("utf-8"), self.token.encode("utf-8")):
            return "Missing or invalid Control Panel token. Reload the panel page."

        if scope.get("method", "GET").upper() == "POST":
            ctype = headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if ctype != "application/json":
                return "Control Panel API requests must use Content-Type: application/json."
        return None


async def api_index(request: Request) -> HTMLResponse:
    token = request.app.state.panel_token
    return HTMLResponse(CONTROL_PANEL_HTML.replace(PANEL_TOKEN_PLACEHOLDER, token))


def _sync_status() -> dict[str, Any]:
    client = get_client()
    try:
        ping = client.call_native("ping", timeout_ms=4000)
    except (VWConnectionError, VWBridgeError) as exc:
        return {
            "ok": True,
            "connected": False,
            "bridge": {"host": client.host, "port": client.port, "server_version": __version__},
            "error": exc.message,
            "hint": exc.hint,
        }

    out: dict[str, Any] = {
        "ok": True,
        "connected": True,
        "demo_mode": bool(_DEMO_MODE),
        "bridge": {"host": client.host, "port": client.port, "server_version": __version__},
        "ping": ping,
        "warnings": [],
    }

    for key, fn in (
        ("host_info", lambda: client.call_native("host_info", timeout_ms=8000)),
        ("layers_info", lambda: client.run_command("list_layers", {"include_details": True}, wrap_undo=False, timeout_ms=10000)),
        ("classes_info", lambda: client.run_command("list_classes", {}, wrap_undo=False, timeout_ms=10000)),
        ("auto_update", lambda: client.call_native("get_viewport_auto_update", timeout_ms=5000)),
        ("saved_views", lambda: client.call_native("list_saved_views", timeout_ms=5000)),
    ):
        try:
            out[key] = fn()
        except VWBridgeError as exc:
            out[key] = None
            out["warnings"].append(f"{key}: {exc.message}")

    return out


async def api_status(request: Request) -> JSONResponse:
    del request
    return JSONResponse(await run_in_threadpool(_sync_status))


async def api_capture(request: Request) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    view = body.get("view")
    render_mode = body.get("render_mode")
    if view is not None and view != "" and view not in VALID_VIEWS:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": f"Invalid view '{view}'."}},
            status_code=400,
        )
    if render_mode is not None and render_mode != "" and render_mode not in VALID_RENDER_MODES:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": f"Invalid render_mode '{render_mode}'."}},
            status_code=400,
        )

    params = _clean(
        {
            "path": body.get("path") or None,
            "view": view or None,
            "render_mode": render_mode or None,
            "fit_to_objects": bool(body.get("fit_to_objects", False)),
            "update_viewports": bool(body.get("update_viewports", False)),
            "return_base64": True,
        }
    )
    try:
        res = await run_in_threadpool(get_client().call_native, "capture_viewport", params=params, timeout_ms=60000)
        return JSONResponse({"ok": True, **res})
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


def _sync_view(view: str | None, render_mode: str | None, fit_to_objects: bool, redraw: bool) -> dict[str, Any]:
    client = get_client()
    results: dict[str, Any] = {"ok": True}
    if view is not None:
        results["view"] = client.call_native(
            "set_view",
            params={"view": view, "fit_to_objects": fit_to_objects, "redraw": redraw},
            timeout_ms=15000,
        )
        fit_to_objects = False
    if render_mode is not None:
        results["render_mode"] = client.call_native(
            "set_render_mode",
            params={"mode": render_mode, "redraw": redraw},
            timeout_ms=30000,
        )
    if fit_to_objects:
        results["fit"] = client.call_native(
            "do_menu",
            params={"name": "Fit To Objects", "chunk_index": 0},
            timeout_ms=15000,
        )
    return results


async def api_view(request: Request) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    view = body.get("view")
    render_mode = body.get("render_mode")
    fit_to_objects = bool(body.get("fit_to_objects", False))
    redraw = bool(body.get("redraw", True))

    if view is not None and view not in VALID_VIEWS:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": f"Invalid view '{view}'."}},
            status_code=400,
        )
    if render_mode is not None and render_mode not in VALID_RENDER_MODES:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": f"Invalid render_mode '{render_mode}'."}},
            status_code=400,
        )

    try:
        results = await run_in_threadpool(_sync_view, view, render_mode, fit_to_objects, redraw)
        return JSONResponse(results)
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


async def api_auto_update(request: Request) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    params = _clean(
        {
            "enabled": body.get("enabled"),
            "interval_sec": float(body["interval_sec"]) if body.get("interval_sec") is not None else None,
            "sheet_layer": body.get("sheet_layer") if body.get("sheet_layer") is not None else None,
            "uuids": body.get("uuids"),
            "only_out_of_date": body.get("only_out_of_date"),
            "max_per_tick": int(body["max_per_tick"]) if body.get("max_per_tick") is not None else None,
            "redraw": body.get("redraw"),
            "run_now": bool(body.get("run_now", False)),
        }
    )
    try:
        res = await run_in_threadpool(get_client().call_native, "set_viewport_auto_update", params=params, timeout_ms=30000)
        return JSONResponse({"ok": True, **res})
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


async def api_update_viewports(request: Request) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    args = _clean({"layer": body.get("layer") or None, "uuids": body.get("uuids") or None})
    try:
        res = await run_in_threadpool(
            get_client().run_command,
            "update_viewports",
            args=args,
            undo_name="AI: Update Viewports",
            wrap_undo=True,
            timeout_ms=120000,
        )
        return JSONResponse({"ok": True, **res})
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


async def api_create_viewport(request: Request) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    sheet_layer = str(body.get("sheet_layer") or "").strip()
    if not sheet_layer:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "sheet_layer is required."}},
            status_code=400,
        )
    guard = guard_reserved_layers(sheet_layer)
    if guard:
        return JSONResponse(guard, status_code=400)

    view = body.get("view") or None
    render_mode = body.get("render_mode") or None
    fg_render_mode = body.get("foreground_render_mode") or None
    detail_level = body.get("detail_level") or None

    if view is not None and str(view).lower() not in VALID_VIEWS:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": f"Invalid view '{view}'."}},
            status_code=400,
        )
    for label, rm in (("render_mode", render_mode), ("foreground_render_mode", fg_render_mode)):
        if rm is not None and str(rm).lower() not in VALID_VP_RENDER_MODES:
            return JSONResponse(
                {"ok": False, "error": {"code": "invalid_params", "message": f"Invalid {label} '{rm}'."}},
                status_code=400,
            )
    if detail_level is not None and str(detail_level).lower() not in VALID_DETAIL_LEVELS:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": f"Invalid detail_level '{detail_level}'."}},
            status_code=400,
        )

    args = _clean(
        {
            "sheet_layer": sheet_layer,
            "scale": float(body["scale"]) if body.get("scale") is not None else None,
            "name": body.get("name") or None,
            "drawing_number": body.get("drawing_number") or None,
            "drawing_title": body.get("drawing_title") or None,
            "view": view,
            "render_mode": render_mode,
            "foreground_render_mode": fg_render_mode,
            "visible_layers": body.get("visible_layers"),
            "visible_classes": body.get("visible_classes"),
            "crop_rect": body.get("crop_rect"),
            "auto_crop": bool(body.get("auto_crop", False)),
            "crop_margin": float(body["crop_margin"]) if body.get("crop_margin") is not None else None,
            "crop_visible": bool(body.get("crop_visible", False)),
            "detail_level": detail_level,
            "black_and_white": body.get("black_and_white"),
            "center": body.get("center"),
            "update": bool(body.get("update", True)),
        }
    )
    try:
        res = await run_in_threadpool(
            get_client().run_command,
            "create_viewport",
            args=args,
            undo_name=f"AI: Create Viewport on {sheet_layer}",
            wrap_undo=True,
            timeout_ms=60000,
        )
        return JSONResponse({"ok": True, **res})
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


async def api_audit(request: Request) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    kind = str(body.get("kind") or "").strip()
    if kind not in ALLOWED_AUDITS:
        return JSONResponse(
            {
                "ok": False,
                "error": {
                    "code": "invalid_params",
                    "message": f"Invalid audit kind '{kind}'. Allowed: {', '.join(sorted(ALLOWED_AUDITS))}",
                },
            },
            status_code=400,
        )

    params = body.get("params") if isinstance(body.get("params"), dict) else {}
    if kind == "vp_list" and not params.get("layer"):
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "params.layer is required for vp_list."}},
            status_code=400,
        )

    try:
        res = await run_in_threadpool(
            get_client().run_command, kind, args=_clean(params), wrap_undo=False, timeout_ms=45000
        )
        return JSONResponse({"ok": True, "kind": kind, **res})
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


async def api_cleanup(request: Request) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    action = str(body.get("action") or "").strip()
    if action not in ALLOWED_CLEANUPS:
        return JSONResponse(
            {
                "ok": False,
                "error": {
                    "code": "invalid_params",
                    "message": f"Invalid cleanup action '{action}'. Allowed: {', '.join(sorted(ALLOWED_CLEANUPS))}",
                },
            },
            status_code=400,
        )

    params = dict(body.get("params") or {}) if isinstance(body.get("params"), dict) else {}
    # Dry-run by default for bulk cleanup actions
    dry_run = bool(body.get("dry_run", params.get("dry_run", True)))
    if action in ("class_style", "reclass", "reclass_map"):
        params["dry_run"] = dry_run
        wrap_undo = not dry_run
    else:
        wrap_undo = True

    for layer_key in ("layer", "layers"):
        val = params.get(layer_key)
        if isinstance(val, str):
            guard = guard_reserved_layers(val)
            if guard:
                return JSONResponse(guard, status_code=400)
        elif isinstance(val, list):
            guard = guard_reserved_layers(*[str(x) for x in val])
            if guard:
                return JSONResponse(guard, status_code=400)

    try:
        res = await run_in_threadpool(
            get_client().run_command,
            action,
            args=_clean(params),
            undo_name=f"AI: Cleanup ({action})",
            wrap_undo=wrap_undo,
            timeout_ms=60000,
        )
        return JSONResponse({"ok": True, "action": action, **res})
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


async def api_export_pdf(request: Request) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    raw_path = str(body.get("path") or "").strip()
    if not raw_path:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "Output PDF path is required."}},
            status_code=400,
        )
    expanded_path = os.path.expanduser(raw_path)
    params = _clean(
        {
            "path": expanded_path,
            "layer": body.get("layer") or None,
            "saved_view": body.get("saved_view") or None,
            "saved_views": body.get("saved_views") or None,
            "resolution": int(body["resolution"]) if body.get("resolution") is not None else 300,
            "update_viewports": bool(body.get("update_viewports", False)),
            "open_in_viewer": bool(body.get("open_in_viewer", False)),
        }
    )
    try:
        res = await run_in_threadpool(get_client().call_native, "export_pdf", params=params, timeout_ms=120000)
        return JSONResponse({"ok": True, **res})
    except VWBridgeError as exc:
        err_dict = exc.to_dict()
        if is_unknown_native_method(exc):
            err_dict["error"]["hint"] = PDF_UPGRADE_HINT
        return JSONResponse(err_dict)


async def api_python(request: Request) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    code = body.get("code")
    if not isinstance(code, str) or not code.strip():
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "Python code string is required."}},
            status_code=400,
        )
    params = _clean(
        {
            "code": code,
            "wrap_undo": bool(body.get("wrap_undo", True)),
            "undo_name": str(body.get("undo_name") or "Control Panel Python"),
        }
    )
    try:
        resp = await run_in_threadpool(get_client().call_native_raw, "execute_python", params=params, timeout_ms=30000)
        result = resp.get("result")
        out: dict[str, Any] = {"ok": True, "elapsed_ms": resp.get("elapsed_ms")}
        if isinstance(result, dict):
            out.update(result)
        else:
            out["result"] = result
        if resp.get("stdout") and "stdout" not in out:
            out["stdout"] = resp["stdout"]
        if resp.get("stderr") and "stderr" not in out:
            out["stderr"] = resp["stderr"]
        return JSONResponse(out)
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


BUILTIN_CLASSES = frozenset({"none", "dimension"})
STANDARD_CLASS_NAMES: list[str] = list(S.DDOCK_CLASSES)
_DDOCK_LOWER_TO_CANON: dict[str, str] = {c.lower(): c for c in S.DDOCK_CLASSES}

_RE_FINISH_WF = re.compile(r"(?:^|[^a-z0-9])(wf\s*(?:1[0-2]|0?[1-9]))(?:[^a-z0-9]|$)", re.I)
_RE_FINISH_FL = re.compile(r"(?:^|[^a-z0-9])(fl\s*(?:1[0-2]|0?[1-9])|pl\s*0?[12])(?:[^a-z0-9]|$)", re.I)
_RE_FINISH_CF = re.compile(r"(?:^|[^a-z0-9])(cf\s*0?[1-8])(?:[^a-z0-9]|$)", re.I)
_RE_FIRE_WBDBO = re.compile(r"(?:fire|brand|wbdbo)[^\d]*(30|60|90|120)(?:[^\d]|$)", re.I)

_NL_SFB_PREFIX_RULES: list[tuple[re.Pattern[str], str, str]] = [
    (re.compile(r"^00[\s_\-\.]"), "00 BASIS-text & dimensions", "D/DOCK 00 BASIS prefix"),
    (re.compile(r"^06[\s_\-\.]"), "06 DETAILS-text & dimensions", "D/DOCK 06 DETAILS prefix"),
    (re.compile(r"^07[\s_\-\.]"), "07 DESIGN-section", "D/DOCK 07 DESIGN prefix"),
    (re.compile(r"^08[\s_\-\.].*(?:demo|sloop)"), "08 BK GENERIC-demolition work", "D/DOCK 08 demolition prefix"),
    (re.compile(r"^08[\s_\-\.].*(?:exist|bestaand)"), "08 BK GENERIC-existing situation", "D/DOCK 08 existing prefix"),
    (re.compile(r"^08[\s_\-\.]"), "08 BK GENERIC-new situation", "D/DOCK 08 BK GENERIC prefix"),
    (re.compile(r"^09[\s_\-\.].*(?:fire|brand|wbdbo)"), "09 ZONE-fire wbdbo 60", "D/DOCK 09 fire zone prefix"),
    (re.compile(r"^09[\s_\-\.]"), "09 ZONE-space", "D/DOCK 09 ZONE prefix"),
    (re.compile(r"^16[\s_\-\.]"), "16 FOUNDATION-concrete", "D/DOCK 16 FOUNDATION prefix"),
    (re.compile(r"^21[\s_\-\.].*(?:brick|metsel)"), "21 EXTERIOR WALL-brickwork", "D/DOCK 21 exterior brickwork prefix"),
    (re.compile(r"^21[\s_\-\.].*(?:sand|kalkzand)"), "21 EXTERIOR WALL-sandlime brick", "D/DOCK 21 exterior sandlime prefix"),
    (re.compile(r"^21[\s_\-\.]"), "21 EXTERIOR WALL-concrete", "D/DOCK 21 EXTERIOR WALL prefix"),
    (re.compile(r"^22[\s_\-\.].*(?:glas|glass)"), "22 INNER WALL-system wall glass", "D/DOCK 22 glass inner wall prefix"),
    (re.compile(r"^22[\s_\-\.].*(?:system|systeem)"), "22 INNER WALL-system wall closed", "D/DOCK 22 system inner wall prefix"),
    (re.compile(r"^22[\s_\-\.].*(?:beton|concrete|load|dragend|22\.2|22-2)"), "22 INNER WALL-concrete", "D/DOCK 22 concrete inner wall prefix"),
    (re.compile(r"^22[\s_\-\.]"), "22 INNER WALL-metalstud", "D/DOCK 22 INNER WALL prefix"),
    (re.compile(r"^24[\s_\-\.]"), "24 STAIRS-stairs", "D/DOCK 24 STAIRS prefix"),
    (re.compile(r"^27[\s_\-\.]"), "27 ROOFS-roof", "D/DOCK 27 ROOFS prefix"),
    (re.compile(r"^28[\s_\-\.].*(?:steel|staal)"), "28 MAIN SUPPORTING STRUCTURE-steel", "D/DOCK 28 steel structure prefix"),
    (re.compile(r"^28[\s_\-\.]"), "28 MAIN SUPPORTING STRUCTURE-concrete", "D/DOCK 28 MAIN SUPPORTING STRUCTURE prefix"),
    (re.compile(r"^31[\s_\-\.]"), "31 EXTERNAL WALL OPENING-external wall opening", "D/DOCK 31 EXTERNAL WALL OPENING prefix"),
    (re.compile(r"^32[\s_\-\.]"), "32 INNER WALL OPENING-inner wall opening", "D/DOCK 32 INNER WALL OPENING prefix"),
    (re.compile(r"^41[\s_\-\.]"), "41 EXTERNAL WALL FINISH-plaster", "D/DOCK 41 EXTERNAL WALL FINISH prefix"),
    (re.compile(r"^42[\s_\-\.]"), "42 INNER WALL FINISH-WF01", "D/DOCK 42 INNER WALL FINISH prefix"),
    (re.compile(r"^43[\s_\-\.]"), "43 FLOOR FINISH-FL01", "D/DOCK 43 FLOOR FINISH prefix"),
    (re.compile(r"^45[\s_\-\.].*(?:plafond|tekst|maat)"), "45 PLAFONDAFWERKING-tekst & maatvoering", "D/DOCK 45 PLAFONDAFWERKING prefix"),
    (re.compile(r"^45[\s_\-\.]"), "45 CEILING FINISH-CF01", "D/DOCK 45 CEILING FINISH prefix"),
    (re.compile(r"^50[\s_\-\.].*sprinkler"), "50 W INSTALLATIONS-sprinkler", "D/DOCK 50 sprinkler prefix"),
    (re.compile(r"^50[\s_\-\.]"), "50 W INSTALLATIONS-w installations", "D/DOCK 50 W INSTALLATIONS prefix"),
    (re.compile(r"^60[\s_\-\.].*data"), "60 E INSTALLATIONS-data", "D/DOCK 60 data prefix"),
    (re.compile(r"^60[\s_\-\.]"), "60 E INSTALLATIONS-e installation", "D/DOCK 60 E INSTALLATIONS prefix"),
    (re.compile(r"^63[\s_\-\.].*wall"), "63 LIGHTING-wall", "D/DOCK 63 wall lighting prefix"),
    (re.compile(r"^63[\s_\-\.].*floor"), "63 LIGHTING-floor", "D/DOCK 63 floor lighting prefix"),
    (re.compile(r"^63[\s_\-\.]"), "63 LIGHTING-ceiling", "D/DOCK 63 LIGHTING prefix"),
    (re.compile(r"^65[\s_\-\.]"), "65 SECURITY-ceiling", "D/DOCK 65 SECURITY prefix"),
    (re.compile(r"^66[\s_\-\.].*(?:escal|roltrap)"), "66 TRANSPORT INSTALLATIONS-escalator", "D/DOCK 66 escalator prefix"),
    (re.compile(r"^66[\s_\-\.]"), "66 TRANSPORT INSTALLATIONS-elevator", "D/DOCK 66 TRANSPORT INSTALLATIONS prefix"),
    (re.compile(r"^72[\s_\-\.].*(?:exist|bestaand|reuse)"), "72 MILLWORK-existing furniture", "D/DOCK 72 existing millwork prefix"),
    (re.compile(r"^72[\s_\-\.].*(?:shade|blind|zonwer)"), "72 MILLWORK-shade& blinds", "D/DOCK 72 shades/blinds prefix"),
    (re.compile(r"^72[\s_\-\.]"), "72 MILLWORK-new furniture", "D/DOCK 72 MILLWORK prefix"),
    (re.compile(r"^73[\s_\-\.]"), "73 KITCHEN AMENITIES-kitchen", "D/DOCK 73 KITCHEN AMENITIES prefix"),
    (re.compile(r"^74[\s_\-\.]"), "74 SANITARY AMENITIES-sanitary", "D/DOCK 74 SANITARY AMENITIES prefix"),
    (re.compile(r"^79[\s_\-\.]"), "79 FIXED FURNITURE-furniture", "D/DOCK 79 FIXED FURNITURE prefix"),
    (re.compile(r"^80[\s_\-\.]"), "80 CURTAIN-text and dimentions", "D/DOCK 80 CURTAIN prefix"),
    (re.compile(r"^82[\s_\-\.].*(?:exist|bestaand|reuse)"), "82 STANDARD FURNITURE-existing furniture", "D/DOCK 82 existing furniture prefix"),
    (re.compile(r"^82[\s_\-\.].*(?:rug|kleed|tapijt)"), "82 STANDARD FURNITURE-loose rugs", "D/DOCK 82 loose rugs prefix"),
    (re.compile(r"^82[\s_\-\.]"), "82 STANDARD FURNITURE-new furniture", "D/DOCK 82 STANDARD FURNITURE prefix"),
    (re.compile(r"^90[\s_\-\.].*(?:plant|tree|boom|groen|terrain|terrein|people|car|bike|plot)"), "90 TERRAIN-indoor plants & trees", "D/DOCK 90 TERRAIN prefix"),
    (re.compile(r"^90[\s_\-\.]"), "00 BASIS-text & dimensions", "Legacy 90 annotations -> D/DOCK 00 BASIS"),
]

_KEYWORD_RULES: list[tuple[tuple[str, ...], str, str]] = [
    (("fire", "brand", "wbdbo"), "09 ZONE-fire wbdbo 60", "Fire / WBDBO zone keyword"),
    (("space", "ruimte", "room area", "oppervlak", "zone"), "09 ZONE-space", "Space / zone keyword"),
    (("demo", "sloop", "demolit"), "08 BK GENERIC-demolition work", "Demolition keyword"),
    (("existing", "bestaand"), "08 BK GENERIC-existing situation", "Existing situation keyword"),
    (("foundat", "funder", "fundat", "pile", "paal"), "16 FOUNDATION-concrete", "Foundation keyword"),
    (("stair", "trap", "railing", "leuning", "balustr"), "24 STAIRS-stairs", "Stairs keyword"),
    (("escalator", "roltrap"), "66 TRANSPORT INSTALLATIONS-escalator", "Escalator keyword"),
    (("lift", "elevator"), "66 TRANSPORT INSTALLATIONS-elevator", "Elevator / lift keyword"),
    (("roof", "dak"), "27 ROOFS-roof", "Roof keyword"),
    (("kolom", "column", "pillar", "beam", "balk", "struct", "construct"), "28 MAIN SUPPORTING STRUCTURE-concrete", "Structural frame keyword"),
    (("glass wall", "glaswand", "system wall glass", "glazen wand", "glazed partition"), "22 INNER WALL-system wall glass", "Glass system wall keyword"),
    (("system wall", "systeemwand"), "22 INNER WALL-system wall closed", "Closed system wall keyword"),
    (("window", "raam", "kozijn", "curtain wall", "curtainwall", "buitendeur"), "31 EXTERNAL WALL OPENING-external wall opening", "External wall opening / window keyword"),
    (("door", "deur", "swing", "draairicht", "opening", "sparing"), "32 INNER WALL OPENING-inner wall opening", "Inner wall opening / door keyword"),
    (("gevel", "facade", "ext wall", "ext_wall", "ext-wall", "external wall", "buitenwand", "brick", "metsel"), "21 EXTERIOR WALL-brickwork", "Exterior wall / facade keyword"),
    (("metalstud", "metal stud", "drywall", "gyproc", "gips", "partition", "binnenwand", "wand", "wall"), "22 INNER WALL-metalstud", "Inner wall / metalstud keyword"),
    (("beton", "concrete", "loadbearing", "load-bearing", "load_bearing", "dragend", "kern", "core"), "22 INNER WALL-concrete", "Concrete / load-bearing wall keyword"),
    (("sprinkler", "hvac", "lucht", "duct", "vent", "plumb", "water", "riool", "heating", "verwarm", "w-inst"), "50 W INSTALLATIONS-w installations", "W-installations / mechanical keyword"),
    (("data", "network", "ethernet", "utp", "wifi", "telecom", "patch"), "60 E INSTALLATIONS-data", "Data / telecom installation keyword"),
    (("elec", "elektra", "wcd", "power", "socket", "outlet", "stroom", "e-inst"), "60 E INSTALLATIONS-e installation", "Electrical installation keyword"),
    (("light", "verlicht", "lamp", "luminaire", "armatuur", "spot", "led"), "63 LIGHTING-ceiling", "Lighting keyword"),
    (("camera", "security", "beveilig", "cctv", "alarm", "access", "cardreader"), "65 SECURITY-ceiling", "Security keyword"),
    (("kitchen", "keuken", "pantry", "coffee", "culin"), "73 KITCHEN AMENITIES-kitchen", "Kitchen / pantry keyword"),
    (("sanit", "toilet", "wc", "wastafel", "sink", "urinal", "shower", "douche", "bath"), "74 SANITARY AMENITIES-sanitary", "Sanitary keyword"),
    (("millwork", "joinery", "maatwerk", "counter", "balie", "reception", "bar", "vast", "fixed furn", "built-in", "builtin"), "72 MILLWORK-new furniture", "Millwork / fixed counter keyword"),
    (("shade", "blind", "zonwer", "jaloez"), "72 MILLWORK-shade& blinds", "Shades & blinds keyword"),
    (("curtain", "gordijn"), "80 CURTAIN-text and dimentions", "Curtain keyword"),
    (("rug", "kleed", "loose rug"), "82 STANDARD FURNITURE-loose rugs", "Loose rug keyword"),
    (("chair", "stoel", "seat", "zit", "sofa", "bank", "lounge", "stool", "kruk", "table", "tafel", "desk", "bureau", "workstation", "werkplek", "furn", "meub", "cabinet", "kast", "locker"), "82 STANDARD FURNITURE-new furniture", "Standard furniture keyword"),
    (("outdoor", "buiten", "landscape"), "90 TERRAIN-outdoor trees & plants", "Outdoor terrain / plants keyword"),
    (("plant", "tree", "groen", "boom", "planter"), "90 TERRAIN-indoor plants & trees", "Indoor plants & trees keyword"),
    (("people", "person", "car", "auto", "bike", "fiets"), "90 TERRAIN-people cars bikes", "People / cars / bikes keyword"),
    (("plot", "kavel", "perceel", "erfgrens"), "90 TERRAIN-plot boundary", "Plot boundary keyword"),
    (("wall finish", "wall_finish", "wandafwerk", "paint", "verf", "wallpaper", "behang", "acoustic", "akoest"), "42 INNER WALL FINISH-WF01", "Inner wall finish keyword"),
    (("floor", "vloer", "carpet", "tapijt", "tile", "tegel", "parquet", "pvc"), "43 FLOOR FINISH-FL01", "Floor finish keyword"),
    (("ceil", "plafond", "rcp"), "45 CEILING FINISH-CF01", "Ceiling finish keyword"),
    (("grid", "stramien"), "00 BASIS-gridlines", "Gridlines keyword"),
    (("viewport",), "00 BASIS-viewport", "Viewport keyword"),
    (("section", "snede", "doorsnede"), "00 BASIS-section lines", "Section lines keyword"),
    (("revision", "revisie", "cloud", "wolk"), "00 BASIS-revision indicator", "Revision indicator keyword"),
    (("guide", "hulp", "non-plot", "nonplot", "noplot", "defpoints"), "00 BASIS-guidelines", "Guidelines / non-plot keyword"),
    (("sheet", "kader", "titleblock", "stempel"), "00 BASIS-sheetlayer", "Sheet layer / titleblock keyword"),
    (("text", "tekst", "dim", "maat", "annot", "label", "note", "callout", "tag"), "00 BASIS-text & dimensions", "Text & dimensions keyword"),
]


def _sanitize_filename_part(name: str, fallback: str = "sheet") -> str:
    """Sanitize a sheet or document name into a safe single filename component."""
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "-", str(name or ""))
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .-_")
    cleaned = re.sub(r"-{2,}", "-", cleaned)
    if not cleaned or cleaned in (".", ".."):
        return fallback
    return cleaned


def _suggest_ddock_target(class_name: str) -> tuple[str, str, str]:
    """Return (suggested_target, confidence, reason) mapping into the 140 canonical D/DOCK classes."""
    raw = class_name.strip()
    low = raw.lower()

    # 1. Exact case-insensitive match to canonical D/DOCK class (wrong casing / whitespace)
    if low in _DDOCK_LOWER_TO_CANON:
        return _DDOCK_LOWER_TO_CANON[low], "high", "Exact D/DOCK name (case normalization)"

    # 2. Direct finish tag codes (WF01..WF12, FL01..FL12, PL01..PL02, CF01..CF08)
    m_wf = _RE_FINISH_WF.search(raw)
    if m_wf:
        num = int(re.sub(r"\D+", "", m_wf.group(1)))
        target = f"42 INNER WALL FINISH-WF{num:02d}"
        if target in S.DDOCK_CLASS_SET:
            return target, "high", f"Direct wall finish code WF{num:02d}"

    m_fl = _RE_FINISH_FL.search(raw)
    if m_fl:
        tok = re.sub(r"\s+", "", m_fl.group(1)).upper()
        prefix = tok[:2]
        num = int(tok[2:])
        target = f"43 FLOOR FINISH-{prefix}{num:02d}"
        if target in S.DDOCK_CLASS_SET:
            return target, "high", f"Direct floor finish code {prefix}{num:02d}"

    m_cf = _RE_FINISH_CF.search(raw)
    if m_cf:
        num = int(re.sub(r"\D+", "", m_cf.group(1)))
        target = f"45 CEILING FINISH-CF{num:02d}"
        if target in S.DDOCK_CLASS_SET:
            return target, "high", f"Direct ceiling finish code CF{num:02d}"

    # 3. Specific fire WBDBO rating (30 / 60 / 90 / 120)
    m_fire = _RE_FIRE_WBDBO.search(raw)
    if m_fire:
        rating = m_fire.group(1)
        return f"09 ZONE-fire wbdbo {rating}", "high", f"Fire WBDBO {rating} min rating"

    # 4. Explicit sprinkler check before generic W-installations
    if "sprinkler" in low:
        return "50 W INSTALLATIONS-sprinkler", "high", "Sprinkler keyword"

    # 5. NL-SfB numeric prefix rules
    for pat, target, reason in _NL_SFB_PREFIX_RULES:
        if pat.search(low):
            return target, "high", reason

    # 6. Keyword rules (EN + NL)
    for keywords, target, reason in _KEYWORD_RULES:
        if any(kw in low for kw in keywords):
            return target, "medium", reason

    return "__skip__", "low", "No clear D/DOCK match — choose manually or skip"


def _sync_publish_sheets(
    sheets: list[str],
    out_dir: Path,
    prefix_doc: bool,
    doc_name_arg: str,
    update_vps: bool,
) -> dict[str, Any]:
    client = get_client()

    doc_prefix = ""
    if prefix_doc:
        doc_name = doc_name_arg
        if not doc_name:
            try:
                hi = client.call_native("host_info", timeout_ms=8000)
                doc_name = str(hi.get("doc_name") or "").strip()
            except VWBridgeError:
                doc_name = ""
        if doc_name:
            doc_stem = doc_name[:-4] if doc_name.lower().endswith(".vwx") else doc_name
            doc_prefix = _sanitize_filename_part(doc_stem, fallback="Drawing") + "_"

    published: list[dict[str, Any]] = []
    used_names: dict[str, int] = {}
    succeeded = 0
    failed = 0

    for sh in sheets:
        safe_sheet = _sanitize_filename_part(sh, fallback="sheet")
        base_stem = f"{doc_prefix}{safe_sheet}"
        count = used_names.get(base_stem, 0) + 1
        used_names[base_stem] = count
        filename = f"{base_stem}.pdf" if count == 1 else f"{base_stem}_{count}.pdf"
        out_path = (out_dir / filename).resolve()
        if out_path.parent != out_dir:
            failed += 1
            published.append(
                {"sheet": sh, "path": str(out_path), "ok": False, "size_bytes": 0, "error": "Invalid filename path"}
            )
            continue

        vp_updated: int | None = None
        if update_vps:
            try:
                up_res = client.run_command(
                    "update_viewports",
                    args={"layer": sh},
                    wrap_undo=False,
                    timeout_ms=120000,
                )
                vp_updated = int(up_res.get("updated", 0))
            except VWBridgeError as exc:
                failed += 1
                published.append(
                    {
                        "sheet": sh,
                        "path": str(out_path),
                        "ok": False,
                        "size_bytes": 0,
                        "error": f"Viewport update failed: {exc.message}",
                    }
                )
                if isinstance(exc, VWConnectionError):
                    break
                continue

        try:
            exp = client.call_native(
                "export_pdf",
                params={
                    "path": str(out_path),
                    "layer": sh,
                    "resolution": 300,
                    "update_viewports": False,
                    "open_in_viewer": False,
                },
                timeout_ms=120000,
            )
            file_exists = out_path.is_file()
            disk_size = out_path.stat().st_size if file_exists else 0
            if not file_exists or disk_size <= 0:
                failed += 1
                err_msg = (
                    str(exp.get("error") or "").strip()
                    or "PDF export completed without creating a non-empty file on disk."
                )
                published.append(
                    {
                        "sheet": sh,
                        "filename": filename,
                        "path": str(out_path),
                        "ok": False,
                        "size_bytes": disk_size,
                        "error": err_msg,
                    }
                )
                continue
            item: dict[str, Any] = {
                "sheet": sh,
                "filename": filename,
                "path": str(out_path),
                "ok": True,
                "size_bytes": disk_size,
            }
            if vp_updated is not None:
                item["viewports_updated"] = vp_updated
            published.append(item)
            succeeded += 1
        except VWBridgeError as exc:
            failed += 1
            err_msg = f"{exc.message} — {PDF_UPGRADE_HINT}" if is_unknown_native_method(exc) else exc.message
            published.append(
                {
                    "sheet": sh,
                    "filename": filename,
                    "path": str(out_path),
                    "ok": False,
                    "size_bytes": 0,
                    "error": err_msg,
                }
            )
            if isinstance(exc, VWConnectionError) or is_unknown_native_method(exc):
                break

    return {
        "ok": failed == 0,
        "output_dir": str(out_dir),
        "published": published,
        "succeeded": succeeded,
        "failed": failed,
    }


async def api_publish_sheets(request: Request) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    raw_sheets = body.get("sheets")
    if not isinstance(raw_sheets, list) or not raw_sheets:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "Select at least one sheet layer to publish."}},
            status_code=400,
        )
    sheets = [str(s).strip() for s in raw_sheets if str(s).strip()]
    if not sheets:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "Select at least one non-empty sheet layer."}},
            status_code=400,
        )

    raw_dir = str(body.get("output_dir") or "~/Desktop/VW_Exports").strip()
    if not raw_dir:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "output_dir is required."}},
            status_code=400,
        )
    out_dir = _effective_output_dir(raw_dir)
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return JSONResponse(
            {"ok": False, "error": {"code": "io_error", "message": f"Could not create output_dir '{out_dir}': {exc}"}},
            status_code=400,
        )

    prefix_doc = bool(body.get("prefix_doc", False))
    update_vps = bool(body.get("update_viewports", True))
    doc_name_arg = str(body.get("doc_name") or "").strip()
    res = await run_in_threadpool(_sync_publish_sheets, sheets, out_dir, prefix_doc, doc_name_arg, update_vps)
    return JSONResponse(res)


def _sync_clean_drawing_analyze() -> dict[str, Any]:
    client = get_client()
    usage_res = client.run_command("class_usage", args={}, wrap_undo=False, timeout_ms=45000)

    usage_map = usage_res.get("usage") if isinstance(usage_res.get("usage"), dict) else {}
    class_list = list(usage_res.get("classes") or [])
    if not class_list and usage_map:
        class_list = sorted(usage_map.keys())
    if not class_list:
        try:
            cls_res = client.run_command("list_classes", args={}, wrap_undo=False, timeout_ms=15000)
            class_list = list(cls_res.get("classes") or [])
        except VWBridgeError:
            pass

    seen: set[str] = set()
    ordered_classes: list[str] = []
    for cname in list(class_list) + sorted(usage_map.keys()):
        if cname and cname not in seen:
            seen.add(cname)
            ordered_classes.append(cname)

    non_standard: list[dict[str, Any]] = []
    existing_standard_count = 0

    for cname in ordered_classes:
        if cname.strip().lower() in BUILTIN_CLASSES:
            continue
        if S.is_ddock_class(cname):
            existing_standard_count += 1
            continue
        u = usage_map.get(cname) if isinstance(usage_map.get(cname), dict) else {}
        layer_cnt = int(u.get("layer_objects", 0))
        sym_cnt = int(u.get("symdef_objects", 0))
        suggested, confidence, reason = _suggest_ddock_target(cname)
        non_standard.append(
            {
                "source": cname,
                "layer_count": layer_cnt,
                "symdef_count": sym_cnt,
                "total_count": layer_cnt + sym_cnt,
                "suggested_target": suggested,
                "confidence": confidence,
                "reason": reason,
            }
        )

    non_standard.sort(key=lambda item: (-item["total_count"], item["source"].lower()))
    return {
        "ok": True,
        "non_standard": non_standard,
        "standard_classes": STANDARD_CLASS_NAMES,
        "standard_class_groups": S.DDOCK_CLASS_GROUPS,
        "existing_standard_count": existing_standard_count,
        "total_classes": len(ordered_classes),
    }


async def api_clean_drawing_analyze(request: Request) -> JSONResponse:
    del request
    try:
        res = await run_in_threadpool(_sync_clean_drawing_analyze)
        return JSONResponse(res)
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


def _sync_clean_drawing_run(
    clean_mapping: dict[str, str],
    layers_filter: Any,
    dry_run: bool,
    ensure_standard: bool,
    enforce_by_class: bool,
) -> dict[str, Any]:
    client = get_client()
    classes_created: list[dict[str, Any]] = []

    if not dry_run and ensure_standard:
        for target in sorted(set(clean_mapping.values())):
            entry = S.find_class(target)
            if entry and entry[1] == target:
                prm = S.class_attrs(entry)
                prm["overwrite"] = False
                prm.pop("line_type", None)
                res = client.run_command(
                    "setup_class",
                    args=_clean(prm),
                    undo_name=f"Clean Drawing: Setup {target}",
                    wrap_undo=True,
                    timeout_ms=20000,
                )
                classes_created.append({"class": target, **res})

    reclass_res = client.run_command(
        "reclass",
        args={"mapping": clean_mapping, "dry_run": dry_run},
        undo_name="Clean Drawing: D/DOCK Reclass",
        wrap_undo=not dry_run,
        timeout_ms=60000,
    )

    style_res: dict[str, Any] | None = None
    if enforce_by_class:
        target_classes = sorted(set(clean_mapping.values()))
        style_res = client.run_command(
            "class_style",
            args=_clean({"classes": target_classes, "layers": layers_filter, "dry_run": dry_run}),
            undo_name="Clean Drawing: By-Class Style",
            wrap_undo=not dry_run,
            timeout_ms=60000,
        )

    return {
        "ok": True,
        "dry_run": dry_run,
        "mapped_count": len(clean_mapping),
        "classes_created": classes_created,
        "reclass": reclass_res,
        "class_style": style_res,
    }


async def api_clean_drawing_run(request: Request) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    raw_mapping = body.get("mapping")
    if not isinstance(raw_mapping, dict):
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "mapping object {source: target} is required."}},
            status_code=400,
        )

    clean_mapping: dict[str, str] = {}
    for src, dst in raw_mapping.items():
        s = str(src).strip()
        d = str(dst or "").strip()
        if not s or not d or d == "__skip__" or s == d:
            continue
        if s.lower() in BUILTIN_CLASSES:
            continue
        clean_mapping[s] = d

    if not clean_mapping:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "No valid non-skip class mappings selected."}},
            status_code=400,
        )

    # Guard optional layers filter if provided
    layers_filter = body.get("layers")
    if isinstance(layers_filter, list):
        guard = guard_reserved_layers(*[str(x) for x in layers_filter])
        if guard:
            return JSONResponse(guard, status_code=400)

    dry_run = bool(body.get("dry_run", True))
    ensure_standard = bool(body.get("ensure_standard_classes", True))
    enforce_by_class = bool(body.get("enforce_by_class", False))

    try:
        res = await run_in_threadpool(
            _sync_clean_drawing_run, clean_mapping, layers_filter, dry_run, ensure_standard, enforce_by_class
        )
        return JSONResponse(res)
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


def _parse_stats_params(body: dict[str, Any]) -> tuple[dict[str, Any] | None, JSONResponse | None]:
    area_standard = str(body.get("area_standard") or "NEN 2580").strip()
    if area_standard not in VALID_AREA_STANDARDS:
        return None, JSONResponse(
            {
                "ok": False,
                "error": {
                    "code": "invalid_params",
                    "message": f"Invalid area_standard '{area_standard}'. Allowed: {', '.join(VALID_AREA_STANDARDS)}",
                },
            },
            status_code=400,
        )

    planned_fte_raw = body.get("planned_fte")
    planned_fte: int | None = None
    if planned_fte_raw not in (None, ""):
        if isinstance(planned_fte_raw, bool):
            return None, JSONResponse(
                {"ok": False, "error": {"code": "invalid_params", "message": "planned_fte must be a positive integer."}},
                status_code=400,
            )
        try:
            planned_fte = int(planned_fte_raw)
        except (TypeError, ValueError):
            return None, JSONResponse(
                {"ok": False, "error": {"code": "invalid_params", "message": "planned_fte must be an integer."}},
                status_code=400,
            )
        if planned_fte <= 0:
            return None, JSONResponse(
                {"ok": False, "error": {"code": "invalid_params", "message": "planned_fte must be > 0."}},
                status_code=400,
            )

    gross_override_raw = body.get("gross_area_override")
    gross_override: float | None = None
    if gross_override_raw not in (None, ""):
        if isinstance(gross_override_raw, bool):
            return None, JSONResponse(
                {"ok": False, "error": {"code": "invalid_params", "message": "gross_area_override must be a number."}},
                status_code=400,
            )
        try:
            gross_override = float(gross_override_raw)
        except (TypeError, ValueError):
            return None, JSONResponse(
                {"ok": False, "error": {"code": "invalid_params", "message": "gross_area_override must be numeric."}},
                status_code=400,
            )
        if gross_override <= 0:
            return None, JSONResponse(
                {"ok": False, "error": {"code": "invalid_params", "message": "gross_area_override must be > 0."}},
                status_code=400,
            )

    max_items_raw = body.get("max_items", 5000)
    try:
        max_items = max(100, min(20000, int(max_items_raw)))
    except (TypeError, ValueError):
        max_items = 5000

    layers = body.get("layers")
    if layers is not None and not isinstance(layers, list):
        layers = None

    return {
        "area_standard": area_standard,
        "planned_fte": planned_fte,
        "gross_area_override": gross_override,
        "layers": layers,
        "max_items": max_items,
        "label": str(body.get("label") or "").strip(),
    }, None


async def api_stats(request: Request) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    parsed, perr = _parse_stats_params(body)
    if perr:
        return perr
    assert parsed is not None

    cmd_args = _clean({"layers": parsed["layers"], "max_items": parsed["max_items"]})
    try:
        raw = await run_in_threadpool(
            get_client().run_command, "drawing_stats", args=cmd_args, wrap_undo=False, timeout_ms=60000
        )
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())

    report = await run_in_threadpool(
        compute_drawing_stats,
        raw,
        area_standard=parsed["area_standard"],
        planned_fte=parsed["planned_fte"],
        gross_area_override=parsed["gross_area_override"],
        save_snapshot_flag=False,
    )
    return JSONResponse({"ok": True, **report})


async def api_stats_snapshot(request: Request) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    parsed, perr = _parse_stats_params(body)
    if perr:
        return perr
    assert parsed is not None

    cmd_args = _clean({"layers": parsed["layers"], "max_items": parsed["max_items"]})
    try:
        raw = await run_in_threadpool(
            get_client().run_command, "drawing_stats", args=cmd_args, wrap_undo=False, timeout_ms=60000
        )
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())

    report = await run_in_threadpool(
        compute_drawing_stats,
        raw,
        area_standard=parsed["area_standard"],
        planned_fte=parsed["planned_fte"],
        gross_area_override=parsed["gross_area_override"],
        save_snapshot_flag=True,
        snapshot_label=parsed["label"],
    )
    return JSONResponse({"ok": True, **report})


async def api_stats_history(request: Request) -> JSONResponse:
    doc_name = request.query_params.get("doc_name") or None
    return JSONResponse({"ok": True, **list_snapshots(doc_name)})


_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


async def api_rfi_export(request: Request) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    raw_b64 = str(body.get("png_base64") or "").strip()
    if raw_b64.startswith("data:"):
        comma = raw_b64.find(",")
        if comma != -1:
            raw_b64 = raw_b64[comma + 1 :].strip()
    if not raw_b64:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "png_base64 is required."}},
            status_code=400,
        )
    try:
        png_bytes = base64.b64decode(raw_b64, validate=True)
    except Exception as exc:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": f"Invalid base64 PNG data: {exc}"}},
            status_code=400,
        )
    if len(png_bytes) < len(_PNG_MAGIC) or not png_bytes.startswith(_PNG_MAGIC):
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "Decoded payload is not a valid PNG image."}},
            status_code=400,
        )

    raw_rfi_id = str(body.get("rfi_id") or "RFI-001").strip()
    safe_rfi_id = _sanitize_filename_part(raw_rfi_id, fallback="RFI-001")[:40]
    raw_title = str(body.get("title") or "").strip()
    safe_title = _sanitize_filename_part(raw_title, fallback="")[:60] if raw_title else ""
    note = str(body.get("note") or "").strip()

    raw_dir = str(body.get("output_dir") or "~/Desktop/VW_RFIs").strip()
    if not raw_dir:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "output_dir is required."}},
            status_code=400,
        )
    out_dir = _effective_output_dir(raw_dir)
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return JSONResponse(
            {"ok": False, "error": {"code": "io_error", "message": f"Could not create output_dir '{out_dir}': {exc}"}},
            status_code=400,
        )

    now = datetime.datetime.now()
    ts_file = now.strftime("%Y%m%d-%H%M%S")
    ts_display = now.strftime("%Y-%m-%d %H:%M:%S")
    stem = f"{safe_rfi_id}_{safe_title}_{ts_file}" if safe_title else f"{safe_rfi_id}_{ts_file}"
    png_filename = f"{stem}.png"
    md_filename = f"{stem}.md"

    png_path = (out_dir / png_filename).resolve()
    md_path = (out_dir / md_filename).resolve()
    if png_path.parent != out_dir or md_path.parent != out_dir:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "Invalid sanitized RFI output filename."}},
            status_code=400,
        )

    try:
        png_path.write_bytes(png_bytes)
    except OSError as exc:
        return JSONResponse(
            {"ok": False, "error": {"code": "io_error", "message": f"Failed writing PNG: {exc}"}},
            status_code=500,
        )

    png_size = png_path.stat().st_size if png_path.is_file() else 0
    if png_size <= 0:
        return JSONResponse(
            {"ok": False, "error": {"code": "io_error", "message": "Written PNG file was empty."}},
            status_code=500,
        )

    save_md = bool(body.get("save_markdown", True))
    written_md_path: str | None = None
    if save_md:
        doc_name = str(body.get("doc_name") or "Untitled.vwx").strip()
        active_layer = str(body.get("active_layer") or "—").strip()
        view = str(body.get("view") or "Current").strip()
        render_mode = str(body.get("render_mode") or "Current").strip()
        heading = f"# {safe_rfi_id} — {raw_title}" if raw_title else f"# {safe_rfi_id}"
        md_lines = [
            heading,
            "",
            f"- **RFI ID**: {safe_rfi_id}",
            f"- **Date / Time**: {ts_display}",
            f"- **Document**: {doc_name}",
            f"- **Active Layer**: {active_layer}",
            f"- **View**: {view}",
            f"- **Render Mode**: {render_mode}",
            f"- **Image File**: `{png_filename}`",
            "",
            "## Note",
            "",
            note if note else "_No note entered._",
            "",
            f"![{safe_rfi_id}]({png_filename})",
            "",
        ]
        try:
            md_path.write_text("\n".join(md_lines), encoding="utf-8")
            written_md_path = str(md_path)
        except OSError as exc:
            return JSONResponse(
                {"ok": False, "error": {"code": "io_error", "message": f"Failed writing Markdown note: {exc}"}},
                status_code=500,
            )

    return JSONResponse(
        {
            "ok": True,
            "rfi_id": safe_rfi_id,
            "filename": png_filename,
            "png_path": str(png_path),
            "png_size_bytes": png_size,
            "md_path": written_md_path,
            "output_dir": str(out_dir),
        }
    )



# ------------------------------------------------------------------ model health
_LAST_HEALTH: dict[str, Any] = {}


async def api_health(request: Request) -> JSONResponse:
    """Run the read-only model health check; the full report (with schedule rows) is returned."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    layers = body.get("layers") if isinstance(body.get("layers"), list) else None
    profile = str(body.get("profile_path") or "").strip() or None
    res = await run_in_threadpool(run_health_check, profile, layers)
    if res.get("ok"):
        _LAST_HEALTH.clear()
        _LAST_HEALTH.update(res)
        res = dict(res, history=H.history(res.get("doc"))[-20:])
    return JSONResponse(res)


async def api_health_select(request: Request) -> JSONResponse:
    """Select a finding's objects in Vectorworks; `zoom` also fits the view to them."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    uuids = [str(u) for u in (body.get("uuids") or []) if isinstance(u, str)][:500]
    if not uuids:
        return JSONResponse({"ok": False, "error": {"code": "invalid_params", "message": "uuids is required"}},
                            status_code=400)
    res = await run_in_threadpool(safe_command, "select_objects", {"uuids": uuids, "add": False})
    if res.get("ok", True) and body.get("zoom"):
        z = await run_in_threadpool(safe_native, "do_menu", {"name": "Fit To Objects", "chunk_index": 0})
        res = dict(res, zoomed=bool(z.get("ok", True)))
    return JSONResponse(res)


async def api_health_report(request: Request) -> HTMLResponse | JSONResponse:
    """The last health check as a self-contained HTML report."""
    if not _LAST_HEALTH:
        return JSONResponse({"ok": False, "error": {"code": "no_report", "message": "run the check first"}},
                            status_code=400)
    return HTMLResponse(H.to_html(_LAST_HEALTH))


# ------------------------------------------------------------------ undo / redo
def _sync_undo_redo(menu_name: str, steps: int) -> dict[str, Any]:
    client = get_client()
    info = client.call_native("host_info", timeout_ms=10000)
    if not info.get("doc_name"):
        return {
            "ok": False,
            "error": {
                "code": "no_document",
                "message": "No drawing is open in Vectorworks, so there is nothing to undo or redo.",
            },
        }
    done = 0
    for _ in range(steps):
        client.call_native("do_menu", params={"name": menu_name, "chunk_index": 0}, timeout_ms=15000)
        done += 1
    return {"ok": True, "action": menu_name.lower(), "steps_done": done, "document": info.get("doc_name")}


async def _handle_undo_redo(request: Request, menu_name: str) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    raw_steps = body.get("steps", 1)
    if isinstance(raw_steps, bool):
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "steps must be an integer between 1 and 20."}},
            status_code=400,
        )
    try:
        steps = int(raw_steps)
    except (TypeError, ValueError):
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "steps must be an integer between 1 and 20."}},
            status_code=400,
        )
    if not 1 <= steps <= 20:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "steps must be between 1 and 20."}},
            status_code=400,
        )

    try:
        res = await run_in_threadpool(_sync_undo_redo, menu_name, steps)
        return JSONResponse(res)
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


async def api_undo(request: Request) -> JSONResponse:
    return await _handle_undo_redo(request, "Undo")


async def api_redo(request: Request) -> JSONResponse:
    return await _handle_undo_redo(request, "Redo")


# ------------------------------------------------------------------ sheets creation & drawing list import
_MAX_UPLOAD_BYTES = 15 * 1024 * 1024  # 15 MB


async def api_sheets_parse(request: Request) -> JSONResponse:
    """Parse an uploaded CSV or Excel (.xlsx) drawing list sent as base64 JSON."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    filename = str(body.get("filename") or "drawing_list.csv").strip()
    raw_b64 = str(body.get("content_base64") or "").strip()
    if raw_b64.startswith("data:"):
        comma = raw_b64.find(",")
        if comma != -1:
            raw_b64 = raw_b64[comma + 1 :].strip()
    if not raw_b64:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "content_base64 is required."}},
            status_code=400,
        )
    try:
        data = base64.b64decode(raw_b64, validate=True)
    except Exception as exc:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": f"Invalid base64 file payload: {exc}"}},
            status_code=400,
        )
    if len(data) > _MAX_UPLOAD_BYTES:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "Uploaded file exceeds 15 MB limit."}},
            status_code=400,
        )

    try:
        parsed = await run_in_threadpool(SH.parse_drawing_list_bytes, data, filename)
    except SH.MissingExcelDependencyError as exc:
        return JSONResponse(
            {"ok": False, "error": {"code": "missing_dependency", "message": str(exc)}},
            status_code=400,
        )
    except ValueError as exc:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": str(exc)}},
            status_code=400,
        )
    except Exception as exc:
        return JSONResponse(
            {"ok": False, "error": {"code": "parse_error", "message": f"Could not parse '{filename}': {exc}"}},
            status_code=400,
        )

    return JSONResponse({"ok": True, "filename": filename, **parsed})


async def api_sheets_create(request: Request) -> JSONResponse:
    """Create (or optionally update) one or more sheet layers in Vectorworks."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    raw_sheets = body.get("sheets")
    if not isinstance(raw_sheets, list) or not raw_sheets:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "Provide at least one sheet to create."}},
            status_code=400,
        )

    if_exists = str(body.get("if_exists") or "skip").strip().lower()
    if if_exists not in ("skip", "update"):
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "if_exists must be 'skip' or 'update'."}},
            status_code=400,
        )

    create_viewport = bool(body.get("create_viewport", False))
    vp_view = str(body.get("vp_view") or "top_plan").strip().lower()
    vp_render_mode = str(body.get("vp_render_mode") or "wireframe").strip().lower()
    if vp_view not in VALID_VIEWS:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": f"Invalid vp_view '{vp_view}'."}},
            status_code=400,
        )
    if vp_render_mode not in VALID_VP_RENDER_MODES:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": f"Invalid vp_render_mode '{vp_render_mode}'."}},
            status_code=400,
        )

    visible_layers = body.get("visible_layers")
    if visible_layers is not None and not isinstance(visible_layers, list):
        visible_layers = None

    clean_sheets: list[dict[str, Any]] = []
    for item in raw_sheets:
        if not isinstance(item, dict):
            return JSONResponse(
                {"ok": False, "error": {"code": "invalid_params", "message": "Each sheet entry must be an object."}},
                status_code=400,
            )
        code = str(item.get("code") or "").strip()
        if not code:
            return JSONResponse(
                {"ok": False, "error": {"code": "invalid_params", "message": "Every sheet row requires a Drawing Code."}},
                status_code=400,
            )
        guard = guard_reserved_layers(code)
        if guard:
            return JSONResponse(guard, status_code=400)

        entry: dict[str, Any] = {
            "code": code,
            "name": str(item.get("name") or "").strip(),
            "orientation": SH.parse_orientation(item.get("orientation"), default="landscape"),
        }
        ps = str(item.get("page_size") or "").strip()
        if ps and ps.lower() != "custom":
            entry["page_size"] = ps
        if item.get("page_width_mm") not in (None, "") and item.get("page_height_mm") not in (None, ""):
            try:
                pw = float(item["page_width_mm"])
                ph = float(item["page_height_mm"])
            except (TypeError, ValueError):
                return JSONResponse(
                    {"ok": False, "error": {"code": "invalid_params", "message": f"Invalid custom dimensions for '{code}'."}},
                    status_code=400,
                )
            if pw <= 0 or ph <= 0:
                return JSONResponse(
                    {"ok": False, "error": {"code": "invalid_params", "message": f"Dimensions must be > 0 for '{code}'."}},
                    status_code=400,
                )
            entry["page_width_mm"] = pw
            entry["page_height_mm"] = ph
        elif "page_size" not in entry:
            entry["page_size"] = "A1"

        scale_val = SH.parse_scale(item.get("scale"))
        if scale_val is not None:
            entry["scale"] = scale_val

        dpi_raw = item.get("dpi")
        if dpi_raw not in (None, ""):
            entry["dpi"] = SH.parse_dpi(dpi_raw, default=300)
        else:
            entry["dpi"] = 300

        clean_sheets.append(entry)

    raw_tbb_style = body.get("title_block_style")
    # Preserve exact Title Block style name (may have trailing spaces in templates)
    tbb_style = str(raw_tbb_style) if (raw_tbb_style is not None and str(raw_tbb_style).strip()) else None

    args = _clean(
        {
            "sheets": clean_sheets,
            "if_exists": if_exists,
            "title_block_style": tbb_style,
            "create_viewport": create_viewport,
            "visible_layers": visible_layers if visible_layers else None,
            "vp_view": vp_view,
            "vp_render_mode": vp_render_mode,
            "vp_auto_crop": bool(body.get("vp_auto_crop", True)),
            "vp_update": bool(body.get("vp_update", False)),
        }
    )
    try:
        res = await run_in_threadpool(
            _run_cmd_auto_reload,
            "create_sheets",
            args=args,
            undo_name=f"AI: Create {len(clean_sheets)} Sheet(s)",
            wrap_undo=True,
            timeout_ms=120000,
        )
        return JSONResponse({"ok": True, **res})
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


async def api_sheets_template(request: Request) -> Response:
    """Download a drawing list template (.xlsx or .csv) with canonical studio headers."""
    fmt = (request.query_params.get("format") or "xlsx").strip().lower()
    if fmt == "csv":
        data = SH.build_template_csv()
        return Response(
            content=data,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="drawing-list-template.csv"'},
        )
    if fmt == "xlsx":
        try:
            data = await run_in_threadpool(SH.build_template_xlsx)
        except SH.MissingExcelDependencyError as exc:
            return JSONResponse(
                {"ok": False, "error": {"code": "missing_dependency", "message": str(exc)}},
                status_code=400,
            )
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="drawing-list-template.xlsx"'},
        )
    return JSONResponse(
        {"ok": False, "error": {"code": "invalid_params", "message": "format must be 'xlsx' or 'csv'."}},
        status_code=400,
    )


def _sync_fetch_sheet_register() -> tuple[list[dict[str, Any]], str]:
    client = get_client()
    layers_res = client.run_command("list_layers", {"include_details": True}, wrap_undo=False, timeout_ms=15000)
    layers = layers_res.get("layers") or []
    sheets = [l for l in layers if isinstance(l, dict) and (l.get("layer_type") or l.get("type")) == "sheet"]
    doc_name = ""
    try:
        hi = client.call_native("host_info", timeout_ms=8000)
        doc_name = str(hi.get("doc_name") or "").strip()
    except VWBridgeError:
        pass
    return sheets, doc_name


async def api_sheets_register(request: Request) -> Response:
    """Export the active Vectorworks drawing's sheet layers as a Drawing Register (.xlsx or .csv)."""
    fmt = (request.query_params.get("format") or "xlsx").strip().lower()
    if fmt not in ("xlsx", "csv"):
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "format must be 'xlsx' or 'csv'."}},
            status_code=400,
        )
    try:
        sheets, doc_name = await run_in_threadpool(_sync_fetch_sheet_register)
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict(), status_code=502)

    stem = _sanitize_filename_part(
        doc_name[:-4] if doc_name.lower().endswith(".vwx") else doc_name,
        fallback="drawing",
    )
    if fmt == "csv":
        data = SH.build_register_csv(sheets)
        return Response(
            content=data,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{stem}_drawing_register.csv"'},
        )
    try:
        data = await run_in_threadpool(SH.build_register_xlsx, sheets, doc_name)
    except SH.MissingExcelDependencyError as exc:
        return JSONResponse(
            {"ok": False, "error": {"code": "missing_dependency", "message": str(exc)}},
            status_code=400,
        )
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{stem}_drawing_register.xlsx"'},
    )


async def api_layer_show(request: Request) -> JSONResponse:
    """Switch Vectorworks to a specific layer (sheet or design) and fit view."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    layer = str(body.get("layer") or "").strip()
    if not layer:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "layer is required."}},
            status_code=400,
        )
    args = {
        "layer": layer,
        "select_all": bool(body.get("select_all", False)),
        "fit": bool(body.get("fit", True)),
    }
    try:
        res = await run_in_threadpool(
            get_client().run_command, "show_layer", args=args, wrap_undo=False, timeout_ms=15000
        )
        return JSONResponse({"ok": True, **res})
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


async def api_saved_view(request: Request) -> JSONResponse:
    """Restore a Saved View in Vectorworks by name."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    name = str(body.get("name") or "").strip()
    if not name:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "Saved view name is required."}},
            status_code=400,
        )
    try:
        res = await run_in_threadpool(
            get_client().call_native, "restore_saved_view", params={"name": name}, timeout_ms=15000
        )
        return JSONResponse({"ok": True, **res})
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


async def api_viewports_list(request: Request) -> JSONResponse:
    """List viewports on a sheet layer with scale, view, render mode, and out-of-date status."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    layer = str(body.get("layer") or "").strip()
    if not layer:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "layer (sheet layer name) is required."}},
            status_code=400,
        )
    try:
        res = await run_in_threadpool(
            get_client().run_command, "vp_list", args={"layer": layer}, wrap_undo=False, timeout_ms=20000
        )
        return JSONResponse({"ok": True, **res})
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


def _sync_focus_viewport(layer: str, uuid: str) -> dict[str, Any]:
    client = get_client()
    if layer:
        client.run_command("show_layer", args={"layer": layer, "select_all": False, "fit": False}, wrap_undo=False, timeout_ms=15000)
    sel = client.run_command("select_objects", args={"uuids": [uuid], "add": False}, wrap_undo=False, timeout_ms=15000)
    client.call_native("do_menu", params={"name": "Fit To Objects", "chunk_index": 0}, timeout_ms=15000)
    return {"ok": True, "layer": layer, "uuid": uuid, "selected": sel.get("selected", 0)}


async def api_viewports_focus(request: Request) -> JSONResponse:
    """Switch to a viewport's sheet layer, select the viewport by UUID, and Fit To Objects."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    uuid = str(body.get("uuid") or "").strip()
    layer = str(body.get("layer") or "").strip()
    if not uuid:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "uuid is required."}},
            status_code=400,
        )
    try:
        res = await run_in_threadpool(_sync_focus_viewport, layer, uuid)
        return JSONResponse(res)
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


# ------------------------------------------------------------------ schedules explorer & CAD/BIM/3D export
_VALID_CAD_EXPORTS = frozenset({"dwg", "dxf", "ifc", "step", "sat", "iges", "stl"})
_VALID_DWG_VERSIONS = frozenset({"2018", "2013", "2010", "2007", "2004", "2000", "R14", "R12"})


async def api_schedules_load(request: Request) -> JSONResponse:
    """Read live Spaces, Openings (doors/windows), Worksheet list, or one Worksheet's cells."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    kind = str(body.get("kind") or "spaces").strip().lower()
    try:
        if kind == "spaces":
            sp_args: dict[str, Any] = {}
            if isinstance(body.get("layers"), list) and body["layers"]:
                sp_args["layers"] = [str(x).strip() for x in body["layers"] if str(x).strip()]
            elif body.get("layer"):
                sp_args["layer"] = str(body["layer"]).strip()
            res = await run_in_threadpool(
                get_client().run_command, "list_spaces", args=sp_args, wrap_undo=False, timeout_ms=30000
            )
            return JSONResponse({"ok": True, "kind": "spaces", **res})
        if kind == "openings":
            res = await run_in_threadpool(
                get_client().run_command, "list_openings", args={}, wrap_undo=False, timeout_ms=30000
            )
            return JSONResponse({"ok": True, "kind": "openings", **res})
        if kind == "worksheets":
            res = await run_in_threadpool(
                get_client().run_command, "list_worksheets", args={}, wrap_undo=False, timeout_ms=20000
            )
            return JSONResponse({"ok": True, "kind": "worksheets", **res})
        if kind == "worksheet":
            ws_name = str(body.get("name") or "")
            if not ws_name.strip():
                return JSONResponse(
                    {"ok": False, "error": {"code": "invalid_params", "message": "Worksheet name is required."}},
                    status_code=400,
                )
            res = await run_in_threadpool(
                get_client().run_command,
                "read_worksheet",
                args={"name": ws_name},
                wrap_undo=False,
                timeout_ms=30000,
            )
            return JSONResponse({"ok": True, "kind": "worksheet", **res})
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())

    return JSONResponse(
        {"ok": False, "error": {"code": "invalid_params", "message": f"Invalid schedule kind '{kind}'."}},
        status_code=400,
    )


async def api_schedules_export(request: Request) -> Response:
    """Export a schedule/worksheet table payload as CSV or Excel (.xlsx)."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    fmt = str(body.get("format") or "csv").strip().lower()
    if fmt not in ("csv", "xlsx"):
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "format must be 'csv' or 'xlsx'."}},
            status_code=400,
        )
    raw_cols = body.get("columns")
    raw_rows = body.get("rows")
    if not isinstance(raw_rows, list):
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "rows list is required."}},
            status_code=400,
        )
    columns = [str(c) for c in raw_cols] if isinstance(raw_cols, list) else []
    rows = [list(r) if isinstance(r, list) else [r] for r in raw_rows]
    stem = _sanitize_filename_part(str(body.get("filename_stem") or "schedule"), fallback="schedule")
    title = str(body.get("title") or stem)

    if fmt == "csv":
        data = SH.build_table_csv(columns, rows)
        return Response(
            content=data,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{stem}.csv"'},
        )
    try:
        data = await run_in_threadpool(SH.build_table_xlsx, columns, rows, title)
    except SH.MissingExcelDependencyError as exc:
        return JSONResponse(
            {"ok": False, "error": {"code": "missing_dependency", "message": str(exc)}},
            status_code=400,
        )
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{stem}.xlsx"'},
    )


def _sync_export_cad(
    fmt: str,
    out_dir: Path,
    custom_stem: str,
    version: str,
    layer: str | None,
    selected_only: bool,
    scope: str,
    quality: float,
    solids_as_surfaces: bool,
) -> dict[str, Any]:
    client = get_client()
    stem = custom_stem
    if not stem:
        doc_name = ""
        try:
            hi = client.call_native("host_info", timeout_ms=8000)
            doc_name = str(hi.get("doc_name") or "").strip()
        except VWBridgeError:
            pass
        doc_stem = doc_name[:-4] if doc_name.lower().endswith(".vwx") else doc_name
        base = _sanitize_filename_part(doc_stem, fallback="Drawing")
        stem = f"{base}_{_sanitize_filename_part(layer, fallback='sheet')}" if layer else base
    else:
        stem = _sanitize_filename_part(stem, fallback="export")

    filename = f"{stem}.{fmt}"
    out_path = (out_dir / filename).resolve()
    if out_path.parent != out_dir:
        raise ValueError("Invalid sanitized export filename.")

    if fmt in ("dwg", "dxf"):
        params = _clean(
            {
                "path": str(out_path),
                "version": version,
                "layer": layer,
                "selected_only": selected_only,
            }
        )
        res = client.call_native("export_dwg", params=params, timeout_ms=300000)
    elif fmt == "ifc":
        res = client.call_native("export_ifc", params={"path": str(out_path)}, timeout_ms=600000)
    else:
        res = client.run_command(
            "export_3d",
            args={
                "path": str(out_path),
                "format": fmt,
                "scope": scope,
                "quality": quality,
                "solids_as_surfaces": solids_as_surfaces,
                "binary": True,
            },
            wrap_undo=False,
            timeout_ms=300000,
        )

    size_bytes = out_path.stat().st_size if out_path.is_file() else 0
    return {
        "ok": True,
        "format": fmt,
        "filename": filename,
        "path": str(out_path),
        "size_bytes": size_bytes,
        "result": res,
    }


async def api_export_cad(request: Request) -> JSONResponse:
    """Dialog-free export to DWG, DXF, IFC, STEP, SAT, IGES, or STL."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    fmt = str(body.get("format") or "dwg").strip().lower()
    if fmt not in _VALID_CAD_EXPORTS:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": f"Unsupported format '{fmt}'."}},
            status_code=400,
        )

    version = str(body.get("version") or "2018").strip()
    if fmt in ("dwg", "dxf") and version not in _VALID_DWG_VERSIONS:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": f"Unsupported DWG version '{version}'."}},
            status_code=400,
        )

    scope = str(body.get("scope") or "all").strip().lower()
    if scope not in ("all", "layer", "selected"):
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "scope must be 'all', 'layer', or 'selected'."}},
            status_code=400,
        )

    try:
        quality = max(0.0, min(100.0, float(body.get("quality", 50))))
    except (TypeError, ValueError):
        quality = 50.0

    raw_dir = str(body.get("output_dir") or "~/Desktop/VW_Exports").strip()
    if not raw_dir:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "output_dir is required."}},
            status_code=400,
        )
    out_dir = _effective_output_dir(raw_dir)
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return JSONResponse(
            {"ok": False, "error": {"code": "io_error", "message": f"Could not create output_dir '{out_dir}': {exc}"}},
            status_code=400,
        )

    layer = str(body.get("layer") or "").strip() or None
    custom_stem = str(body.get("filename") or "").strip()
    selected_only = bool(body.get("selected_only", False))
    solids_as_surfaces = bool(body.get("solids_as_surfaces", False))

    try:
        res = await run_in_threadpool(
            _sync_export_cad, fmt, out_dir, custom_stem, version, layer, selected_only, scope, quality, solids_as_surfaces
        )
        return JSONResponse(res)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": {"code": "invalid_params", "message": str(exc)}}, status_code=400)
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


# ------------------------------------------------------------------ batch title blocks, batch DWG, schedule edits, text replace
async def api_title_blocks_get(request: Request) -> JSONResponse:
    """Read Project Data and common Sheet Data across all Title Block Borders."""
    del request
    try:
        res = await run_in_threadpool(
            _run_cmd_auto_reload, "get_title_block_data", args={}, wrap_undo=False, timeout_ms=20000
        )
        return JSONResponse({"ok": True, **res})
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


async def api_title_blocks_update(request: Request) -> JSONResponse:
    """Batch-update Title Block Project Data and/or Sheet Data across sheets in one undo step."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    proj = body.get("project_data") if isinstance(body.get("project_data"), dict) else {}
    sh = body.get("sheet_data") if isinstance(body.get("sheet_data"), dict) else {}
    proj_clean = {str(k): str(v) for k, v in proj.items() if v is not None}
    sh_clean = {str(k): str(v) for k, v in sh.items() if v is not None}
    if not proj_clean and not sh_clean:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "Provide at least one project_data or sheet_data field."}},
            status_code=400,
        )
    sheets = body.get("sheets") if isinstance(body.get("sheets"), list) else None
    if sheets:
        guard = guard_reserved_layers(*[str(s) for s in sheets])
        if guard:
            return JSONResponse(guard, status_code=400)

    args = _clean({"project_data": proj_clean or None, "sheet_data": sh_clean or None, "sheets": sheets or None})
    try:
        res = await run_in_threadpool(
            _run_cmd_auto_reload,
            "update_title_block_data",
            args=args,
            undo_name="AI: Update Title Blocks",
            wrap_undo=True,
            timeout_ms=30000,
        )
        return JSONResponse({"ok": True, **res})
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


def _sync_publish_dwgs(
    sheets: list[str],
    out_dir: Path,
    prefix_doc: bool,
    doc_name_arg: str,
    version: str,
) -> dict[str, Any]:
    client = get_client()
    doc_prefix = ""
    if prefix_doc:
        doc_name = doc_name_arg
        if not doc_name:
            try:
                hi = client.call_native("host_info", timeout_ms=8000)
                doc_name = str(hi.get("doc_name") or "").strip()
            except VWBridgeError:
                doc_name = ""
        if doc_name:
            doc_stem = doc_name[:-4] if doc_name.lower().endswith(".vwx") else doc_name
            doc_prefix = _sanitize_filename_part(doc_stem, fallback="Drawing") + "_"

    published: list[dict[str, Any]] = []
    used_names: dict[str, int] = {}
    succeeded = 0
    failed = 0

    for sh in sheets:
        safe_sheet = _sanitize_filename_part(sh, fallback="sheet")
        base_stem = f"{doc_prefix}{safe_sheet}"
        count = used_names.get(base_stem, 0) + 1
        used_names[base_stem] = count
        filename = f"{base_stem}.dwg" if count == 1 else f"{base_stem}_{count}.dwg"
        out_path = (out_dir / filename).resolve()
        if out_path.parent != out_dir:
            failed += 1
            published.append({"sheet": sh, "path": str(out_path), "ok": False, "size_bytes": 0, "error": "Invalid path"})
            continue
        try:
            client.call_native(
                "export_dwg",
                params={"path": str(out_path), "version": version, "layer": sh},
                timeout_ms=300000,
            )
            disk_size = out_path.stat().st_size if out_path.is_file() else 0
            if disk_size <= 0:
                failed += 1
                published.append(
                    {"sheet": sh, "filename": filename, "path": str(out_path), "ok": False, "size_bytes": 0, "error": "DWG export produced no file on disk."}
                )
                continue
            published.append({"sheet": sh, "filename": filename, "path": str(out_path), "ok": True, "size_bytes": disk_size})
            succeeded += 1
        except VWBridgeError as exc:
            failed += 1
            published.append({"sheet": sh, "filename": filename, "path": str(out_path), "ok": False, "size_bytes": 0, "error": exc.message})
            if isinstance(exc, VWConnectionError):
                break

    return {
        "ok": failed == 0,
        "output_dir": str(out_dir),
        "published": published,
        "succeeded": succeeded,
        "failed": failed,
    }


async def api_publish_dwgs(request: Request) -> JSONResponse:
    """Batch-export selected sheet layers as individual DWG files."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    raw_sheets = body.get("sheets")
    if not isinstance(raw_sheets, list) or not raw_sheets:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "Select at least one sheet layer to export as DWG."}},
            status_code=400,
        )
    sheets = [str(s).strip() for s in raw_sheets if str(s).strip()]
    version = str(body.get("version") or "2018").strip()
    if version not in _VALID_DWG_VERSIONS:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": f"Unsupported DWG version '{version}'."}},
            status_code=400,
        )
    raw_dir = str(body.get("output_dir") or "~/Desktop/VW_Exports").strip()
    out_dir = _effective_output_dir(raw_dir)
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return JSONResponse(
            {"ok": False, "error": {"code": "io_error", "message": f"Could not create output_dir '{out_dir}': {exc}"}},
            status_code=400,
        )

    prefix_doc = bool(body.get("prefix_doc", False))
    doc_name_arg = str(body.get("doc_name") or "").strip()
    res = await run_in_threadpool(_sync_publish_dwgs, sheets, out_dir, prefix_doc, doc_name_arg, version)
    return JSONResponse(res)


async def api_schedules_edit_space(request: Request) -> JSONResponse:
    """Inline-edit a Space's number and/or name in Vectorworks (single undo step)."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    uuid = str(body.get("uuid") or "").strip()
    if not uuid:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "uuid is required."}},
            status_code=400,
        )
    args = _clean(
        {
            "uuids": [uuid],
            "number": str(body["number"]).strip() if body.get("number") is not None else None,
            "name": str(body["name"]).strip() if body.get("name") is not None else None,
        }
    )
    if "number" not in args and "name" not in args:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "Provide number and/or name."}},
            status_code=400,
        )
    try:
        res = await run_in_threadpool(
            get_client().run_command,
            "set_space_fields",
            args=args,
            undo_name="AI: Edit Space",
            wrap_undo=True,
            timeout_ms=20000,
        )
        return JSONResponse({"ok": True, **res})
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


def _sync_edit_opening(args: dict[str, Any]) -> dict[str, Any]:
    client = get_client()
    try:
        res = client.call_native(
            "edit_openings",
            params={"args": args, "undo_name": "AI: Edit Opening"},
            timeout_ms=30000,
        )
        return {"ok": True, **res}
    except VWBridgeError as exc:
        if "Unknown method" not in exc.message:
            raise
    res = client.run_command(
        "set_opening_fields",
        args=args,
        undo_name="AI: Edit Opening",
        wrap_undo=True,
        timeout_ms=30000,
    )
    return {"ok": True, **res}


async def api_schedules_edit_opening(request: Request) -> JSONResponse:
    """Inline-edit a Door or Window's ID, width, and/or height in Vectorworks (single undo step)."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    uuid = str(body.get("uuid") or "").strip()
    if not uuid:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "uuid is required."}},
            status_code=400,
        )
    args: dict[str, Any] = {"uuids": [uuid]}
    if body.get("id_label") is not None:
        args["id_label"] = str(body["id_label"]).strip()
    for dim_key in ("width", "height"):
        if body.get(dim_key) not in (None, ""):
            try:
                val = float(body[dim_key])
            except (TypeError, ValueError):
                return JSONResponse(
                    {"ok": False, "error": {"code": "invalid_params", "message": f"{dim_key} must be numeric."}},
                    status_code=400,
                )
            if val <= 0:
                return JSONResponse(
                    {"ok": False, "error": {"code": "invalid_params", "message": f"{dim_key} must be > 0."}},
                    status_code=400,
                )
            args[dim_key] = val

    if len(args) == 1:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "Provide id_label, width, and/or height."}},
            status_code=400,
        )
    try:
        res = await run_in_threadpool(_sync_edit_opening, args)
        return JSONResponse(res)
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


async def api_replace_text(request: Request) -> JSONResponse:
    """Find & replace text across the drawing (skips reserved layer; dry_run=True default)."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    find_str = str(body.get("find") or "")
    replace_str = str(body.get("replace") or "")
    if not find_str:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "find text is required."}},
            status_code=400,
        )
    exact_match = bool(body.get("exact_match", False))
    dry_run = bool(body.get("dry_run", True))
    layer = str(body.get("layer") or "").strip() or None
    if layer:
        guard = guard_reserved_layers(layer)
        if guard:
            return JSONResponse(guard, status_code=400)

    args: dict[str, Any] = {"dry_run": dry_run}
    if exact_match:
        args["mapping"] = {find_str: replace_str}
    else:
        args["substrings"] = {find_str: replace_str}
    if layer:
        args["layers"] = [layer]

    try:
        res = await run_in_threadpool(
            get_client().run_command,
            "replace_text",
            args=args,
            undo_name=f"AI: Replace Text '{find_str[:24]}'",
            wrap_undo=not dry_run,
            timeout_ms=45000,
        )
        return JSONResponse({"ok": True, "dry_run": dry_run, **res})
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


# ------------------------------------------------------------------ Drawing Tab: Auto-Dimensioning


def _sync_dim_context() -> dict[str, Any]:
    res = _run_cmd_auto_reload("list_dim_standards", args={"probe_custom": True}, timeout_ms=30000)
    return {"ok": True, **res}


async def api_drawing_dim_context(request: Request) -> JSONResponse:
    """Return document dimension standards, dim classes, sheet viewports, and design layers."""
    try:
        res = await run_in_threadpool(_sync_dim_context)
        return JSONResponse(res)
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


def _sync_auto_dimension(args: dict[str, Any], dry_run: bool) -> dict[str, Any]:
    res = _run_cmd_auto_reload(
        "auto_dimension",
        args=args,
        undo_name=f"Auto-Dimension ({args.get('detail_level', 'rooms')})",
        wrap_undo=not dry_run,
        timeout_ms=90000,
    )
    return {"ok": True, **res}


async def api_drawing_auto_dimension(request: Request) -> JSONResponse:
    """Auto-dimension all/selected sheet viewports or selected design layer(s)."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    mode = str(body.get("mode") or "viewports").strip().lower()
    if mode not in ("viewports", "design_layer"):
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "mode must be 'viewports' or 'design_layer'."}},
            status_code=400,
        )

    detail_level = str(body.get("detail_level") or "rooms").strip().lower()
    if detail_level not in ("overall", "rooms", "detailed"):
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "detail_level must be 'overall', 'rooms', or 'detailed'."}},
            status_code=400,
        )

    raw_sides = body.get("sides")
    sides = [str(s).lower() for s in raw_sides if str(s).lower() in ("top", "bottom", "left", "right")] if isinstance(raw_sides, list) else ["top", "right"]
    if not sides:
        sides = ["top", "right"]

    try:
        min_seg = max(20.0, min(5000.0, float(body.get("min_segment_mm", 150.0))))
    except (TypeError, ValueError):
        min_seg = 150.0

    dry_run = bool(body.get("dry_run", False))
    clear_existing = bool(body.get("clear_existing", False))
    include_openings = bool(body.get("include_openings", False))
    stagger_short = bool(body.get("stagger_short", True))
    dim_standard = str(body.get("dim_standard") or "auto").strip()
    dim_class = str(body.get("dim_class") or "auto").strip()

    args: dict[str, Any] = {
        "mode": mode,
        "detail_level": detail_level,
        "sides": sides,
        "min_segment_mm": min_seg,
        "dry_run": dry_run,
        "clear_existing": clear_existing,
        "include_openings": include_openings,
        "stagger_short": stagger_short,
        "dim_standard": dim_standard,
        "dim_class": dim_class,
    }

    if mode == "viewports":
        vps = body.get("viewports")
        if isinstance(vps, list) and vps:
            args["viewports"] = vps
    else:
        layers = body.get("layers")
        if isinstance(layers, str):
            layers = [layers]
        if not isinstance(layers, list) or not [str(x).strip() for x in layers if str(x).strip()]:
            return JSONResponse(
                {"ok": False, "error": {"code": "invalid_params", "message": "Select at least one design layer to dimension."}},
                status_code=400,
            )
        clean_layers = [str(x).strip() for x in layers if str(x).strip()]
        guard = guard_reserved_layers(*clean_layers)
        if guard:
            return JSONResponse(guard, status_code=400)
        args["layers"] = clean_layers

    try:
        res = await run_in_threadpool(_sync_auto_dimension, args, dry_run)
        return JSONResponse(res)
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


# ------------------------------------------------------------------ Auto-Tagging (FF&E Categories)


_VALID_TAG_CATEGORIES = ("furniture", "lighting", "walls", "plinths", "electrical")


def _sync_tag_context() -> dict[str, Any]:
    res = _run_cmd_auto_reload("list_tag_context", args={}, timeout_ms=45000)
    return {"ok": True, **res}


async def api_drawing_tag_context(request: Request) -> JSONResponse:
    """Return document Data Tag styles, 2D tag symbols, classes, layers, and item counts per category."""
    try:
        res = await run_in_threadpool(_sync_tag_context)
        return JSONResponse(res)
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


def _sync_auto_tag(args: dict[str, Any], dry_run: bool) -> dict[str, Any]:
    res = _run_cmd_auto_reload(
        "auto_tag_elements",
        args=args,
        undo_name="Auto-Tag Elements",
        wrap_undo=not dry_run,
        timeout_ms=90000,
    )
    return {"ok": True, **res}


async def api_drawing_auto_tag(request: Request) -> JSONResponse:
    """Auto-tag furniture, lighting, walls, plinths, and electrical items on design layers or viewport annotations."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    mode = str(body.get("mode") or "design_layer").strip().lower()
    if mode not in ("design_layer", "viewports"):
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "mode must be 'design_layer' or 'viewports'."}},
            status_code=400,
        )

    raw_cats = body.get("categories")
    if isinstance(raw_cats, list):
        cats = [str(c).strip().lower() for c in raw_cats if str(c).strip().lower() in _VALID_TAG_CATEGORIES]
    else:
        cats = list(_VALID_TAG_CATEGORIES)
    if not cats:
        return JSONResponse(
            {
                "ok": False,
                "error": {
                    "code": "invalid_params",
                    "message": "Select at least one category: furniture, lighting, walls, plinths, or electrical.",
                },
            },
            status_code=400,
        )

    raw_style_map = body.get("style_map")
    style_map = {str(k).strip().lower(): str(v).strip() for k, v in raw_style_map.items()} if isinstance(raw_style_map, dict) else {}
    raw_class_map = body.get("class_map")
    class_map = {str(k).strip().lower(): str(v).strip() for k, v in raw_class_map.items()} if isinstance(raw_class_map, dict) else {}

    dry_run = bool(body.get("dry_run", False))
    skip_already = bool(body.get("skip_already_tagged", True))
    avoid_overlap = bool(body.get("avoid_overlap", True))
    draw_leaders = bool(body.get("draw_leaders", True))
    attach_record = str(body.get("attach_record") or "").strip()
    try:
        offset_mm = max(-25.0, min(25.0, float(body.get("offset_mm", 0.0))))
    except (TypeError, ValueError):
        offset_mm = 0.0
    try:
        max_per_cat = max(1, min(1000, int(body.get("max_per_category", 250))))
    except (TypeError, ValueError):
        max_per_cat = 250

    args: dict[str, Any] = {
        "mode": mode,
        "categories": cats,
        "style_map": style_map,
        "class_map": class_map,
        "skip_already_tagged": skip_already,
        "avoid_overlap": avoid_overlap,
        "draw_leaders": draw_leaders,
        "attach_record": attach_record,
        "offset_mm": offset_mm,
        "max_per_category": max_per_cat,
        "dry_run": dry_run,
    }

    if mode == "viewports":
        vps = body.get("viewports")
        if isinstance(vps, list) and vps:
            args["viewports"] = vps
    else:
        layers = body.get("layers")
        if isinstance(layers, str):
            layers = [layers]
        if not isinstance(layers, list) or not [str(x).strip() for x in layers if str(x).strip()]:
            return JSONResponse(
                {"ok": False, "error": {"code": "invalid_params", "message": "Select at least one design layer to tag."}},
                status_code=400,
            )
        clean_layers = [str(x).strip() for x in layers if str(x).strip()]
        guard = guard_reserved_layers(*clean_layers)
        if guard:
            return JSONResponse(guard, status_code=400)
        args["layers"] = clean_layers

    try:
        res = await run_in_threadpool(_sync_auto_tag, args, dry_run)
        return JSONResponse(res)
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


_VALID_MW_TYPOLOGIES = {"base_cabinet", "tall_cabinet", "shelving_credenza", "banquette", "reception_desk"}


def _sync_millwork_section(args: dict[str, Any], dry_run: bool) -> dict[str, Any]:
    res = _run_cmd_auto_reload(
        "draw_millwork_section",
        args=args,
        wrap_undo=not dry_run,
        undo_name=f"Draw Millwork Section ({args.get('typology', 'cabinet')})",
        timeout_ms=60000,
    )
    return {"ok": True, **res}


def _sync_section_from_3d(args: dict[str, Any], dry_run: bool) -> dict[str, Any]:
    res = _run_cmd_auto_reload(
        "section_from_3d",
        args=args,
        wrap_undo=not dry_run,
        undo_name="Section Millwork from 3D",
        timeout_ms=60000,
    )
    return {"ok": True, **res}


async def api_drawing_millwork_section(request: Request) -> JSONResponse:
    """Draw accurate parametric architectural millwork sections (Plan Section, Vertical Section, Front Elevation)."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    typology = str(body.get("typology") or "base_cabinet").strip().lower()
    if typology not in _VALID_MW_TYPOLOGIES:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": f"Invalid typology '{typology}'."}},
            status_code=400,
        )

    layer = str(body.get("layer") or "").strip() or None
    if layer:
        guard = guard_reserved_layers(layer)
        if guard:
            return JSONResponse(guard, status_code=400)

    dry_run = bool(body.get("dry_run", False))
    args: dict[str, Any] = {
        "typology": typology,
        "views": body.get("views") or "full_package",
        "dry_run": dry_run,
    }
    for num_k in ("width_mm", "depth_mm", "height_mm", "cut_z_mm", "origin_x", "origin_y"):
        if body.get(num_k) not in (None, ""):
            try:
                args[num_k] = float(body[num_k])
            except (TypeError, ValueError):
                pass
    if isinstance(body.get("bays"), list) and body["bays"]:
        args["bays"] = body["bays"]
    if isinstance(body.get("spec"), dict) and body["spec"]:
        args["spec"] = body["spec"]
    if layer:
        args["layer"] = layer
    if body.get("name_prefix"):
        args["name_prefix"] = str(body["name_prefix"]).strip()

    try:
        res = await run_in_threadpool(_sync_millwork_section, args, dry_run)
        return JSONResponse(res)
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


async def api_drawing_section_from_3d(request: Request) -> JSONResponse:
    """Convert selected/UUID 3D millwork object into accurate 2D plan & vertical sections (zero fake offsets)."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    target_layer = str(body.get("target_layer") or body.get("layer") or "").strip() or None
    if target_layer:
        guard = guard_reserved_layers(target_layer)
        if guard:
            return JSONResponse(guard, status_code=400)

    mode = str(body.get("mode") or "auto").strip().lower()
    if mode not in ("auto", "slice_3d", "parametric"):
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "mode must be 'auto', 'slice_3d', or 'parametric'."}},
            status_code=400,
        )

    dry_run = bool(body.get("dry_run", False))
    args: dict[str, Any] = {"mode": mode, "dry_run": dry_run}
    for k in ("uuid", "name", "source_layer", "typology", "views", "name_prefix"):
        if body.get(k) not in (None, ""):
            args[k] = body[k]
    if target_layer:
        args["target_layer"] = target_layer
    for num_k in ("cut_z_mm", "cut_x_mm", "origin_x", "origin_y"):
        if body.get(num_k) not in (None, ""):
            try:
                args[num_k] = float(body[num_k])
            except (TypeError, ValueError):
                pass
    if isinstance(body.get("spec"), dict) and body["spec"]:
        args["spec"] = body["spec"]

    try:
        res = await run_in_threadpool(_sync_section_from_3d, args, dry_run)
        return JSONResponse(res)
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


# ------------------------------------------------------------------ FF&E Schedule & Excel Export


def _sync_ffe_load(args: dict[str, Any]) -> dict[str, Any]:
    res = _run_cmd_auto_reload("ffe_schedule", args=args, timeout_ms=60000)
    return {"ok": True, **res}


async def api_ffe_load(request: Request) -> JSONResponse:
    """Extract live FF&E schedule from Sheet Layer(s) or Design Layers with tags, finishes, dims & placement."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    args: dict[str, Any] = {
        "include_2d_geometry": bool(body.get("include_2d_geometry", True)),
        "include_existing": bool(body.get("include_existing", False)),
        "auto_generate_codes": bool(body.get("auto_generate_codes", False)),
    }
    sheet_layer = str(body.get("sheet_layer") or "").strip()
    if sheet_layer:
        args["sheet_layer"] = sheet_layer
    if isinstance(body.get("layers"), list) and body["layers"]:
        args["layers"] = [str(x).strip() for x in body["layers"] if str(x).strip()]
    if body.get("min_size_mm") not in (None, ""):
        try:
            args["min_size_mm"] = max(20.0, float(body["min_size_mm"]))
        except (TypeError, ValueError):
            pass

    try:
        res = await run_in_threadpool(_sync_ffe_load, args)
        return JSONResponse(res)
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


def _sync_ffe_snap_item(uuid: str, width: int, height: int) -> dict[str, Any]:
    client = get_client()
    try:
        client.run_command(
            "focus_objects",
            args={"uuids": [uuid], "fit": True, "deselect_after_fit": True},
            wrap_undo=False,
            timeout_ms=15000,
        )
    except Exception:
        pass
    cap = client.call_native(
        "capture_viewport",
        params={"width": width, "height": height, "fit_to_objects": True, "return_base64": True},
        timeout_ms=25000,
    )
    b64 = str(cap.get("base64") or "").strip()
    mime = str(cap.get("mime_type") or "image/png").strip()
    if not b64:
        return {"ok": False, "error": {"code": "capture_failed", "message": "No snapshot image returned from Vectorworks."}}
    data_url = b64 if b64.startswith("data:") else f"data:{mime};base64,{b64}"
    return {"ok": True, "uuid": uuid, "snap_b64": data_url, "width": cap.get("width", width), "height": cap.get("height", height)}


async def api_ffe_snap_item(request: Request) -> JSONResponse:
    """Focus a specific FF&E object UUID in Vectorworks and capture a clean thumbnail snap."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    uuid = str(body.get("uuid") or "").strip()
    if not uuid:
        return JSONResponse({"ok": False, "error": {"code": "invalid_params", "message": "uuid is required."}}, status_code=400)
    try:
        w = max(120, min(800, int(body.get("width", 320))))
        h = max(90, min(600, int(body.get("height", 240))))
    except (TypeError, ValueError):
        w, h = 320, 240
    try:
        res = await run_in_threadpool(_sync_ffe_snap_item, uuid, w, h)
        return JSONResponse(res)
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


async def api_ffe_export(request: Request) -> Response:
    """Export the FF&E schedule as a formatted 3-sheet Excel (.xlsx) workbook or CSV."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    fmt = str(body.get("format") or "xlsx").strip().lower()
    if fmt not in ("xlsx", "csv", "json"):
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "format must be 'xlsx', 'csv', or 'json'."}},
            status_code=400,
        )

    ffe_data = body.get("ffe_data")
    if not isinstance(ffe_data, dict) or not isinstance(ffe_data.get("schedule"), list):
        try:
            args = {
                "include_2d_geometry": bool(body.get("include_2d_geometry", True)),
                "include_existing": bool(body.get("include_existing", False)),
            }
            if isinstance(body.get("layers"), list) and body["layers"]:
                args["layers"] = [str(x).strip() for x in body["layers"] if str(x).strip()]
            ffe_data = await run_in_threadpool(_sync_ffe_load, args)
        except VWBridgeError as exc:
            return JSONResponse(exc.to_dict())

    doc_name = str(body.get("doc_name") or "").strip()
    project_title = str(body.get("project_title") or "").strip()
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(doc_name).stem if doc_name else "Vectorworks").strip("_") or "Vectorworks"

    try:
        if fmt == "json":
            data = json.dumps(ffe_data, indent=2, ensure_ascii=False).encode("utf-8")
            return Response(
                content=data,
                media_type="application/json; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="FFE_Schedule_{slug}.json"'},
            )
        if fmt == "csv":
            data = SH.build_ffe_csv(ffe_data.get("schedule") or [])
            return Response(
                content=data,
                media_type="text/csv; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="FFE_Schedule_{slug}.csv"'},
            )
        template = str(body.get("template") or "studio_full").strip().lower()
        data = SH.build_ffe_xlsx(ffe_data, doc_name=doc_name, project_title=project_title, template=template)
        tmpl_suffix = "" if template in ("", "studio_full") else f"_{template}"
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="FFE_Schedule_{slug}{tmpl_suffix}.xlsx"'},
        )
    except ValueError as exc:
        return JSONResponse(
            {"ok": False, "error": {"code": "missing_dependency", "message": str(exc)}},
            status_code=400,
        )


def _sync_schedules_sync_edits(payload: dict[str, Any], dry_run: bool) -> dict[str, Any]:
    client = get_client()
    args = dict(payload)
    args["dry_run"] = dry_run
    res = client.run_command(
        "sync_schedule_edits",
        args=args,
        wrap_undo=(not dry_run),
        undo_name="Studio Panel Schedule Sync",
        timeout_ms=60000,
    )
    return {"ok": True, **res}


async def api_schedules_sync_preview(request: Request) -> JSONResponse:
    """Dry-run preview of staged Studio Panel schedule edits against the live Vectorworks file."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    edits = body.get("edits")
    if not isinstance(edits, list) or not edits:
        return JSONResponse({"ok": False, "error": {"code": "invalid_params", "message": "No staged edits to preview."}}, status_code=400)
    try:
        res = await run_in_threadpool(_sync_schedules_sync_edits, body, True)
        return JSONResponse(res)
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


async def api_schedules_sync_apply(request: Request) -> JSONResponse:
    """Apply staged Studio Panel schedule edits to the live Vectorworks file in 1 atomic Undo event."""
    if _DEMO_MODE:
        return JSONResponse(
            {"ok": False, "error": {"code": "demo_read_only", "message": "Demo Preview is read-only — connect live Vectorworks to push schedule edits."}},
            status_code=403,
        )
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    edits = body.get("edits")
    if not isinstance(edits, list) or not edits:
        return JSONResponse({"ok": False, "error": {"code": "invalid_params", "message": "No staged edits to apply."}}, status_code=400)
    try:
        res = await run_in_threadpool(_sync_schedules_sync_edits, body, False)
        return JSONResponse(res)
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


def _sync_boq_load(args: dict[str, Any]) -> dict[str, Any]:
    client = get_client()
    res = client.run_command("boq_takeoff", args=args, wrap_undo=False, timeout_ms=60000)
    return {"ok": True, **res}


async def api_boq_load(request: Request) -> JSONResponse:
    """Compile a full project Bill of Quantities (Architectural, Openings, Finishes, FF&E & Millwork)."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    args: dict[str, Any] = {"include_existing": bool(body.get("include_existing", False))}
    try:
        res = await run_in_threadpool(_sync_boq_load, args)
        return JSONResponse(res)
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


async def api_boq_export(request: Request) -> Response:
    """Export the Bill of Quantities as a 2-sheet Excel (.xlsx) workbook with live formulas or CSV."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    fmt = str(body.get("format") or "xlsx").strip().lower()
    if fmt not in ("xlsx", "csv", "json"):
        return JSONResponse({"ok": False, "error": {"code": "invalid_params", "message": "format must be 'xlsx', 'csv', or 'json'."}}, status_code=400)
    boq_data = body.get("boq_data")
    if not isinstance(boq_data, dict) or not isinstance(boq_data.get("items"), list):
        try:
            boq_data = await run_in_threadpool(_sync_boq_load, {"include_existing": bool(body.get("include_existing", False))})
        except VWBridgeError as exc:
            return JSONResponse(exc.to_dict())

    doc_name = str(body.get("doc_name") or boq_data.get("doc_name") or "").strip()
    currency = str(body.get("currency") or "€").strip()[:4] or "€"
    try:
        contingency_pct = float(body.get("contingency_pct", 10.0))
        overhead_pct = float(body.get("overhead_pct", 0.0))
        vat_pct = float(body.get("vat_pct", 21.0))
    except (TypeError, ValueError):
        contingency_pct, overhead_pct, vat_pct = 10.0, 0.0, 21.0
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(doc_name).stem if doc_name else "Project").strip("_") or "Project"

    try:
        if fmt == "json":
            data = json.dumps(boq_data, indent=2, ensure_ascii=False).encode("utf-8")
            return Response(content=data, media_type="application/json; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="BoQ_{slug}.json"'})
        if fmt == "csv":
            data = SH.build_boq_csv(boq_data)
            return Response(content=data, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="BoQ_{slug}.csv"'})
        data = SH.build_boq_xlsx(
            boq_data,
            doc_name=doc_name,
            currency=currency,
            contingency_pct=contingency_pct,
            overhead_pct=overhead_pct,
            vat_pct=vat_pct,
        )
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="BoQ_{slug}.xlsx"'},
        )
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": {"code": "missing_dependency", "message": str(exc)}}, status_code=400)


def _drafts_dir() -> Path:
    env_dir = os.environ.get("VW_MCP_DRAFTS_DIR", "").strip()
    if env_dir:
        d = Path(env_dir)
    elif _DEMO_MODE and _DEMO_SANDBOX_DIR:
        d = Path(_DEMO_SANDBOX_DIR) / "studio_drafts"
    else:
        d = Path.home() / ".vectorworks-mcp" / "studio_drafts"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _draft_path(doc_name: str) -> Path:
    stem = Path(doc_name or "default").stem or "default"
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("_").lower() or "default"
    return _drafts_dir() / f"schedules_{slug}.json"


async def api_schedule_draft_get(request: Request) -> JSONResponse:
    """Load saved per-document Schedules & Quantities draft from disk."""
    doc_name = str(request.query_params.get("doc") or "default").strip()
    p = _draft_path(doc_name)
    if not p.exists():
        return JSONResponse({"ok": True, "exists": False, "draft": None})
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return JSONResponse({"ok": True, "exists": True, "draft": data})
    except Exception as exc:
        return JSONResponse({"ok": False, "error": {"code": "read_failed", "message": str(exc)}}, status_code=500)


async def api_schedule_draft_save(request: Request) -> JSONResponse:
    """Persist Schedules & Quantities edits, manual rows, and pricing rates per VW document."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    doc_name = str(body.get("doc_name") or "default").strip()
    draft = body.get("draft")
    if not isinstance(draft, dict):
        return JSONResponse({"ok": False, "error": {"code": "invalid_params", "message": "draft object is required."}}, status_code=400)
    saved_at = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    payload = {"doc_name": doc_name, "saved_at": saved_at, **draft}
    try:
        p = _draft_path(doc_name)
        p.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return JSONResponse({"ok": True, "saved_at": saved_at, "path": str(p)})
    except Exception as exc:
        return JSONResponse({"ok": False, "error": {"code": "write_failed", "message": str(exc)}}, status_code=500)


def _sync_boq_import_report(name: str) -> dict[str, Any]:
    client = get_client()
    res = client.run_command("import_vw_report", args={"name": name, "recalculate": True}, wrap_undo=False, timeout_ms=45000)
    return {"ok": True, **res}


async def api_boq_import_report(request: Request) -> JSONResponse:
    """Import a generated Vectorworks Report (Worksheet resource) into Quantities."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    name = str(body.get("name") or "").strip()
    if not name:
        return JSONResponse({"ok": False, "error": {"code": "invalid_params", "message": "Report name is required."}}, status_code=400)
    try:
        res = await run_in_threadpool(_sync_boq_import_report, name)
        return JSONResponse(res)
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


def _sync_ffe_create_worksheet(ws_name: str, schedule_rows: list[dict[str, Any]]) -> dict[str, Any]:
    client = get_client()
    rows_count = max(2, len(schedule_rows) + 2)
    cols_count = len(SH.FFE_SCHEDULE_COLUMNS)
    created = client.run_command(
        "create_worksheet",
        args={"name": ws_name, "rows": rows_count, "cols": cols_count},
        undo_name=f"Create FF&E Worksheet: {ws_name}",
        wrap_undo=True,
        timeout_ms=30000,
    )
    cells: list[dict[str, Any]] = []
    for c_idx, col_title in enumerate(SH.FFE_SCHEDULE_COLUMNS, start=1):
        cells.append({"row": 1, "col": c_idx, "value": col_title})
    for r_offset, item in enumerate(schedule_rows, start=2):
        vals = SH._ffe_row_values(item)
        for c_idx, val in enumerate(vals, start=1):
            if val != "":
                cells.append({"row": r_offset, "col": c_idx, "value": str(val)})
    tot_r = len(schedule_rows) + 2
    tot_qty = sum(int(r.get("qty") or 0) for r in schedule_rows)
    cells.append({"row": tot_r, "col": 1, "value": "TOTAL"})
    cells.append({"row": tot_r, "col": 11, "value": str(tot_qty)})
    written = client.run_command(
        "set_worksheet_cells",
        args={"name": created.get("name") or ws_name, "cells": cells},
        undo_name=f"Populate FF&E Worksheet: {ws_name}",
        wrap_undo=True,
        timeout_ms=45000,
    )
    return {"ok": True, "worksheet": created.get("name") or ws_name, "rows": len(schedule_rows), "written": written}


async def api_ffe_create_worksheet(request: Request) -> JSONResponse:
    """Create a native Vectorworks worksheet populated with the FF&E schedule."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None

    ws_name = str(body.get("name") or "FF&E Schedule").strip() or "FF&E Schedule"
    schedule_rows = body.get("schedule")
    if not isinstance(schedule_rows, list) or not schedule_rows:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "Load the FF&E schedule first before creating a worksheet."}},
            status_code=400,
        )
    try:
        res = await run_in_threadpool(_sync_ffe_create_worksheet, ws_name, schedule_rows)
        return JSONResponse(res)
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


# ------------------------------------------------------------------ Project Planning (Excel Task Tracker)


def _applescript_str(s: str) -> str:
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _pick_file(start: str | None = None, prompt: str = "Choose a file", kind: str = "xlsx") -> str | None:
    """Show the macOS 'choose file' window and return the chosen POSIX path (None: cancelled)."""
    start_dir = Path(os.path.expanduser(start)).parent if start else Path.home() / "Downloads"
    if not start_dir.is_dir():
        start_dir = Path.home()
    types = ' of type {"org.openxmlformats.spreadsheetml.sheet", "xlsx"}' if kind == "xlsx" else ""
    script = (
        "activate\n"
        "set f to choose file with prompt %s%s default location (POSIX file %s)\n"
        "POSIX path of f" % (_applescript_str(prompt), types, _applescript_str(str(start_dir)))
    )
    proc = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        if "-128" in proc.stderr:
            return None
        raise RuntimeError(proc.stderr.strip() or "file window failed")
    return proc.stdout.strip() or None


async def api_pick_file(request: Request) -> JSONResponse:
    """Open the macOS file window on this computer and return the chosen path."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    try:
        path = await run_in_threadpool(
            _pick_file,
            str(body.get("start") or "").strip() or None,
            str(body.get("prompt") or "Choose a file")[:200],
            "xlsx" if body.get("kind", "xlsx") == "xlsx" else "any",
        )
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        return JSONResponse({"ok": False, "error": {"code": "picker_failed", "message": str(exc)}})
    if not path:
        return JSONResponse({"ok": False, "cancelled": True})
    return JSONResponse({"ok": True, "path": path})


def _str_list(v: Any) -> list[str]:
    if isinstance(v, str):
        v = re.split(r"[,;]", v)
    return [str(x).strip() for x in (v or []) if str(x).strip()]


async def api_planning_status(request: Request) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    tracker = str(body.get("tracker") or "").strip() or None
    res = await run_in_threadpool(
        lambda: planning_tools.run_status(
            os.path.expanduser(tracker) if tracker else None,
            str(body.get("sheet") or "").strip() or None,
            _str_list(body.get("groups")),
            _str_list(body.get("codes")),
        )
    )
    return JSONResponse(res)


async def api_planning_link(request: Request) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    if body.get("unlink"):
        return JSONResponse(await run_in_threadpool(planning_tools.run_unlink))
    tracker = os.path.expanduser(str(body.get("tracker") or "").strip())
    if not tracker:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "Choose or upload a tracker (.xlsx)"}},
            status_code=400,
        )
    res = await run_in_threadpool(
        lambda: planning_tools.run_link(
            tracker,
            str(body.get("sheet") or "").strip() or None,
            _str_list(body.get("groups")),
            _str_list(body.get("codes")),
        )
    )
    return JSONResponse(res)


async def api_planning_upload(request: Request) -> JSONResponse:
    """Accept a browser-uploaded .xlsx tracker, save it in ~/.vectorworks-mcp/planning/uploads/, and link it."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    filename = str(body.get("filename") or "tracker.xlsx").strip()
    b64 = str(body.get("content_base64") or "").strip()
    if not b64:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "content_base64 is required."}},
            status_code=400,
        )
    if "," in b64[:100]:
        b64 = b64.split(",", 1)[1]
    try:
        raw = base64.b64decode(b64)
    except Exception as exc:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": f"Invalid base64 upload: {exc}"}},
            status_code=400,
        )
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(filename).name).strip("_") or "tracker.xlsx"
    if not safe_name.lower().endswith(".xlsx"):
        safe_name += ".xlsx"
    upload_dir = PL.LINKS_DIR / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    dest = upload_dir / safe_name
    dest.write_bytes(raw)
    res = await run_in_threadpool(
        lambda: planning_tools.run_link(
            str(dest),
            str(body.get("sheet") or "").strip() or None,
            _str_list(body.get("groups")),
            _str_list(body.get("codes")),
        )
    )
    return JSONResponse({**res, "uploaded_path": str(dest)})


async def api_planning_write(request: Request) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    updates = body.get("updates")
    if not isinstance(updates, list) or not updates:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "nothing to write"}},
            status_code=400,
        )
    return JSONResponse(await run_in_threadpool(lambda: planning_tools.run_write_back(updates)))


# ------------------------------------------------------------------ Room Finish Takeoff, Joinery & Data QA / 2-Way Sync


async def api_room_finishes_load(request: Request) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    args: dict[str, Any] = {}
    if isinstance(body.get("layers"), list) and body["layers"]:
        args["layers"] = [str(x).strip() for x in body["layers"] if str(x).strip()]
    if body.get("default_ceiling_height_m") not in (None, ""):
        try:
            args["default_ceiling_height_m"] = max(1.0, float(body["default_ceiling_height_m"]))
        except (TypeError, ValueError):
            pass
    try:
        res = await run_in_threadpool(_run_cmd_auto_reload, "room_finish_takeoff", args, timeout_ms=60000)
        return JSONResponse({"ok": True, **res})
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


async def api_room_finishes_export(request: Request) -> Response:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    fmt = str(body.get("format") or "xlsx").strip().lower()
    takeoff = body.get("takeoff")
    if not isinstance(takeoff, dict):
        try:
            takeoff = await run_in_threadpool(_run_cmd_auto_reload, "room_finish_takeoff", {}, timeout_ms=60000)
        except VWBridgeError as exc:
            return JSONResponse(exc.to_dict())
    doc_name = str(body.get("doc_name") or "").strip()
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(doc_name).stem if doc_name else "Vectorworks").strip("_") or "Vectorworks"
    try:
        if fmt == "json":
            return Response(
                content=json.dumps(takeoff, indent=2, ensure_ascii=False).encode("utf-8"),
                media_type="application/json; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="Room_Finishes_{slug}.json"'},
            )
        if fmt == "csv":
            return Response(
                content=SH.build_room_finish_csv(takeoff),
                media_type="text/csv; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="Room_Finishes_{slug}.csv"'},
            )
        return Response(
            content=SH.build_room_finish_xlsx(takeoff, doc_name=doc_name),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="Room_Finishes_{slug}.xlsx"'},
        )
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": {"code": "missing_dependency", "message": str(exc)}}, status_code=400)


async def api_joinery_load(request: Request) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    args = {"include_existing": bool(body.get("include_existing", False))}
    try:
        res = await run_in_threadpool(_run_cmd_auto_reload, "joinery_schedule", args, timeout_ms=60000)
        return JSONResponse({"ok": True, **res})
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


async def api_joinery_export(request: Request) -> Response:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    fmt = str(body.get("format") or "xlsx").strip().lower()
    schedule = body.get("schedule")
    if not isinstance(schedule, list):
        try:
            jdata = await run_in_threadpool(_run_cmd_auto_reload, "joinery_schedule", {}, timeout_ms=60000)
            schedule = jdata.get("schedule") or []
        except VWBridgeError as exc:
            return JSONResponse(exc.to_dict())
    doc_name = str(body.get("doc_name") or "").strip()
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(doc_name).stem if doc_name else "Vectorworks").strip("_") or "Vectorworks"
    try:
        if fmt == "json":
            return Response(
                content=json.dumps({"schedule": schedule}, indent=2, ensure_ascii=False).encode("utf-8"),
                media_type="application/json; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="Joinery_Schedule_{slug}.json"'},
            )
        if fmt == "csv":
            return Response(
                content=SH.build_joinery_csv(schedule),
                media_type="text/csv; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="Joinery_Schedule_{slug}.csv"'},
            )
        return Response(
            content=SH.build_joinery_xlsx(schedule, doc_name=doc_name),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="Joinery_Schedule_{slug}.xlsx"'},
        )
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": {"code": "missing_dependency", "message": str(exc)}}, status_code=400)


async def api_data_qa_audit(request: Request) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    args: dict[str, Any] = {}
    if body.get("record_name"):
        args["record_name"] = str(body["record_name"]).strip()
    if isinstance(body.get("required_fields"), list):
        args["required_fields"] = [str(f).strip() for f in body["required_fields"] if str(f).strip()]
    try:
        res = await run_in_threadpool(_run_cmd_auto_reload, "record_qa_audit", args, timeout_ms=60000)
        return JSONResponse({"ok": True, **res})
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


async def api_data_sync_export(request: Request) -> Response:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    rec_name = str(body.get("record_name") or "").strip()
    if not rec_name:
        return JSONResponse({"ok": False, "error": {"code": "invalid_params", "message": "record_name is required."}}, status_code=400)
    fmt = str(body.get("format") or "xlsx").strip().lower()
    try:
        tbl = await run_in_threadpool(_run_cmd_auto_reload, "export_record_table", {"record_name": rec_name}, timeout_ms=60000)
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", rec_name).strip("_") or "Record"
    cols = tbl.get("columns") or []
    rows = tbl.get("rows") or []
    try:
        if fmt == "json":
            return Response(
                content=json.dumps(tbl, indent=2, ensure_ascii=False).encode("utf-8"),
                media_type="application/json; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="VW_Sync_{slug}.json"'},
            )
        if fmt == "csv":
            return Response(
                content=SH.build_table_csv(cols, rows),
                media_type="text/csv; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="VW_Sync_{slug}.csv"'},
            )
        return Response(
            content=SH.build_table_xlsx(cols, rows, title=f"VW Sync {slug}"[:31]),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="VW_Sync_{slug}.xlsx"'},
        )
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": {"code": "missing_dependency", "message": str(exc)}}, status_code=400)


async def api_data_sync_preview(request: Request) -> JSONResponse:
    """Parse an uploaded .xlsx/.csv with VW_UUID and run a dry-run diff against Vectorworks records."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    rec_name = str(body.get("record_name") or "").strip()
    filename = str(body.get("filename") or "sync.xlsx").strip()
    b64 = str(body.get("content_base64") or "").strip()
    if not rec_name:
        return JSONResponse({"ok": False, "error": {"code": "invalid_params", "message": "Select a target Record Format first."}}, status_code=400)
    if not b64:
        return JSONResponse({"ok": False, "error": {"code": "invalid_params", "message": "Upload an .xlsx or .csv file first."}}, status_code=400)
    if "," in b64[:100]:
        b64 = b64.split(",", 1)[1]
    try:
        raw = base64.b64decode(b64)
        parsed = SH.parse_sync_spreadsheet(raw, filename)
    except (ValueError, Exception) as exc:
        return JSONResponse({"ok": False, "error": {"code": "parse_error", "message": str(exc)}}, status_code=400)
    try:
        diff = await run_in_threadpool(
            _run_cmd_auto_reload,
            "sync_record_updates",
            {"record_name": rec_name, "rows": parsed["rows"], "dry_run": True},
            timeout_ms=60000,
        )
        return JSONResponse({"ok": True, "parsed_rows": parsed["rows"], "record_fields": parsed["record_fields"], **diff})
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


async def api_data_sync_apply(request: Request) -> JSONResponse:
    """Apply validated two-way record updates back to Vectorworks in one undoable event."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    rec_name = str(body.get("record_name") or "").strip()
    rows = body.get("rows")
    if not rec_name or not isinstance(rows, list) or not rows:
        return JSONResponse({"ok": False, "error": {"code": "invalid_params", "message": "record_name and non-empty rows are required."}}, status_code=400)
    try:
        res = await run_in_threadpool(
            _run_cmd_auto_reload,
            "sync_record_updates",
            {"record_name": rec_name, "rows": rows, "dry_run": False},
            undo_name=f"2-Way Sync: {rec_name}",
            wrap_undo=True,
            timeout_ms=60000,
        )
        return JSONResponse({"ok": True, **res})
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


# ------------------------------------------------------------------ Object Locate & QA Inline Bulk-Fix


async def api_objects_focus(request: Request) -> JSONResponse:
    """Switch to the object(s)' layer, select by UUID, and fit Vectorworks view straight to them."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    uuids = body.get("uuids")
    if isinstance(uuids, str):
        uuids = [uuids]
    if not uuids and body.get("uuid"):
        uuids = [str(body["uuid"])]
    clean = [str(u).strip() for u in (uuids or []) if str(u).strip()]
    if not clean:
        return JSONResponse({"ok": False, "error": {"code": "invalid_params", "message": "uuids is required."}}, status_code=400)
    layer = str(body.get("layer") or "").strip()
    fit = bool(body.get("fit", True))
    try:
        res = await run_in_threadpool(
            _run_cmd_auto_reload,
            "focus_objects",
            {"uuids": clean, "layer": layer, "fit": fit},
            timeout_ms=20000,
        )
        return JSONResponse({"ok": True, **res})
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


async def api_data_qa_bulk_fix(request: Request) -> JSONResponse:
    """Inline bulk-fix blank or malformed Record Format fields directly from Pre-Flight QA."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    rec_name = str(body.get("record_name") or "").strip()
    field_name = str(body.get("field") or "").strip()
    new_val = "" if body.get("value") is None else str(body.get("value"))
    raw_uuids = body.get("uuids")
    if isinstance(raw_uuids, str):
        raw_uuids = [raw_uuids]
    uuids = [str(u).strip() for u in (raw_uuids or []) if str(u).strip()]
    if not rec_name or not field_name or not uuids:
        return JSONResponse(
            {"ok": False, "error": {"code": "invalid_params", "message": "record_name, field, and at least one uuid are required."}},
            status_code=400,
        )
    rows = [{"uuid": u, "fields": {field_name: new_val}} for u in uuids[:500]]
    try:
        res = await run_in_threadpool(
            _run_cmd_auto_reload,
            "sync_record_updates",
            {"record_name": rec_name, "rows": rows, "dry_run": False},
            undo_name=f"QA Bulk Fix: {rec_name}.{field_name}",
            wrap_undo=True,
            timeout_ms=60000,
        )
        return JSONResponse({"ok": True, **res})
    except VWBridgeError as exc:
        return JSONResponse(exc.to_dict())


# ------------------------------------------------------------------ Studio Presets (Per-User Scoped)


def _active_user_id(request: Request) -> str:
    return str(getattr(request.app.state, "active_user_id", "") or "").strip()


def _active_presets_path(request: Request) -> Path | None:
    uid = _active_user_id(request)
    if not uid:
        return None
    return UP.user_presets_path(uid)


async def api_presets_list(request: Request) -> JSONResponse:
    return JSONResponse({"ok": True, "presets": PR.list_presets(path=_active_presets_path(request))})


async def api_presets_save(request: Request) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    name = str(body.get("name") or "").strip()
    if not name:
        return JSONResponse({"ok": False, "error": {"code": "invalid_params", "message": "Preset name is required."}}, status_code=400)
    ppath = _active_presets_path(request)
    try:
        saved = PR.save_preset(name, body, path=ppath)
        return JSONResponse({"ok": True, "preset": saved, "presets": PR.list_presets(path=ppath)})
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": {"code": "invalid_params", "message": str(exc)}}, status_code=400)


async def api_presets_delete(request: Request) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    name = str(body.get("name") or "").strip()
    if not name:
        return JSONResponse({"ok": False, "error": {"code": "invalid_params", "message": "Preset name is required."}}, status_code=400)
    ppath = _active_presets_path(request)
    deleted = PR.delete_preset(name, path=ppath)
    if not deleted:
        return JSONResponse(
            {"ok": False, "error": {"code": "not_found", "message": f"User preset '{name}' not found (built-in presets cannot be deleted)."}},
            status_code=404,
        )
    return JSONResponse({"ok": True, "deleted": name, "presets": PR.list_presets(path=ppath)})


async def api_presets_import(request: Request) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    raw = body.get("data") if "data" in body else body
    ppath = _active_presets_path(request)
    try:
        cnt = PR.import_presets_json(raw, path=ppath)
        return JSONResponse({"ok": True, "imported": cnt, "presets": PR.list_presets(path=ppath)})
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": {"code": "invalid_params", "message": str(exc)}}, status_code=400)


# ------------------------------------------------------------------ User Auth, Saved Projects & Per-User History


async def api_auth_users(request: Request) -> JSONResponse:
    uid = _active_user_id(request)
    cur = UP.get_user(uid) if uid else None
    if uid and not cur:
        request.app.state.active_user_id = None
    return JSONResponse({"ok": True, "users": UP.list_users(), "current_user": cur})


async def api_auth_register(request: Request) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    try:
        user = UP.register_user(
            display_name=str(body.get("display_name") or ""),
            role=str(body.get("role") or "Interior Architect"),
            pin=str(body.get("pin") or ""),
        )
        request.app.state.active_user_id = user["user_id"]
        return JSONResponse({"ok": True, "user": user, "users": UP.list_users()})
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": {"code": "invalid_params", "message": str(exc)}}, status_code=400)


async def api_auth_login(request: Request) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    uid = str(body.get("user_id") or "").strip()
    pin = str(body.get("pin") or "")
    if not uid:
        return JSONResponse({"ok": False, "error": {"code": "invalid_params", "message": "Select a user profile."}}, status_code=400)
    try:
        user = UP.authenticate_user(uid, pin=pin)
        request.app.state.active_user_id = user["user_id"]
        return JSONResponse({
            "ok": True,
            "user": user,
            "projects": UP.list_user_projects(user["user_id"]),
            "history": UP.list_user_history(user["user_id"], limit=60),
        })
    except PermissionError as exc:
        return JSONResponse({"ok": False, "error": {"code": "invalid_pin", "message": str(exc)}}, status_code=401)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": {"code": "not_found", "message": str(exc)}}, status_code=404)


async def api_auth_logout(request: Request) -> JSONResponse:
    request.app.state.active_user_id = None
    return JSONResponse({"ok": True})


async def api_auth_delete(request: Request) -> JSONResponse:
    """Remove a local studio user profile (and clear active session if it was signed in)."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    uid = str(body.get("user_id") or "").strip()
    if not uid:
        return JSONResponse({"ok": False, "error": {"code": "invalid_params", "message": "user_id is required."}}, status_code=400)
    try:
        removed = UP.delete_user(uid)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": {"code": "not_found", "message": str(exc)}}, status_code=404)
    if _active_user_id(request) == removed["user_id"]:
        request.app.state.active_user_id = None
    cur_uid = _active_user_id(request)
    return JSONResponse({
        "ok": True,
        "deleted": removed,
        "users": UP.list_users(),
        "current_user": UP.get_user(cur_uid) if cur_uid else None,
    })


async def api_user_projects_list(request: Request) -> JSONResponse:
    uid = _active_user_id(request)
    if not uid:
        return JSONResponse({"ok": True, "projects": [], "history": [], "signed_in": False})
    return JSONResponse({
        "ok": True,
        "signed_in": True,
        "user": UP.get_user(uid),
        "projects": UP.list_user_projects(uid),
        "history": UP.list_user_history(uid, limit=80),
    })


async def api_user_projects_save(request: Request) -> JSONResponse:
    uid = _active_user_id(request)
    if not uid:
        return JSONResponse({"ok": False, "error": {"code": "not_signed_in", "message": "Sign in to save projects."}}, status_code=401)
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    try:
        proj = UP.upsert_user_project(uid, body)
        return JSONResponse({"ok": True, "project": proj, "projects": UP.list_user_projects(uid)})
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": {"code": "invalid_params", "message": str(exc)}}, status_code=400)


async def api_user_projects_delete(request: Request) -> JSONResponse:
    uid = _active_user_id(request)
    if not uid:
        return JSONResponse({"ok": False, "error": {"code": "not_signed_in", "message": "Sign in first."}}, status_code=401)
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    pid = str(body.get("id") or "").strip()
    if not pid:
        return JSONResponse({"ok": False, "error": {"code": "invalid_params", "message": "Project id is required."}}, status_code=400)
    deleted = UP.delete_user_project(uid, pid)
    return JSONResponse({"ok": True, "deleted": deleted, "projects": UP.list_user_projects(uid)})


async def api_user_history_list(request: Request) -> JSONResponse:
    uid = _active_user_id(request)
    if not uid:
        return JSONResponse({"ok": True, "history": [], "signed_in": False})
    doc_name = str(request.query_params.get("doc_name") or "").strip()
    return JSONResponse({"ok": True, "signed_in": True, "history": UP.list_user_history(uid, doc_name=doc_name, limit=120)})


async def api_user_history_add(request: Request) -> JSONResponse:
    uid = _active_user_id(request)
    if not uid:
        return JSONResponse({"ok": True, "saved": False})
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    msg = str(body.get("message") or "").strip()
    if not msg:
        return JSONResponse({"ok": True, "saved": False})
    entry = UP.append_user_history(
        uid,
        message=msg,
        doc_name=str(body.get("doc_name") or ""),
        category=str(body.get("category") or "action"),
    )
    return JSONResponse({"ok": True, "saved": True, "entry": entry})


# ------------------------------------------------------------------ One-Click Handover Pipeline & SSE Jobs


def _run_handover_worker(job: HO.BackgroundJob, cfg: dict[str, Any]) -> None:
    """Execute the multi-step Studio Handover / Issue pipeline with live progress & cancel checks."""
    client = get_client()
    sheets = [str(s).strip() for s in (cfg.get("sheets") or []) if str(s).strip()]
    out_root = str(_effective_output_dir(str(cfg.get("output_dir") or "~/Desktop/VW_Exports").strip()))
    issue_label = str(cfg.get("issue_label") or "").strip()
    run_qa_gate = bool(cfg.get("run_qa_gate", True))
    strict_qa_gate = bool(cfg.get("strict_qa_gate", False))
    stamp_tb = bool(cfg.get("stamp_title_blocks", False))
    update_vps = bool(cfg.get("update_viewports", True))
    pub_pdf = bool(cfg.get("publish_pdf", True))
    pub_dwg = bool(cfg.get("publish_dwg", False))
    dwg_ver = str(cfg.get("dwg_version") or "2018").strip()
    export_ffe = bool(cfg.get("export_ffe", True))
    ffe_template = str(cfg.get("ffe_template") or "studio_full").strip().lower()
    export_register = bool(cfg.get("export_register", True))

    plan_steps: list[str] = []
    if run_qa_gate:
        plan_steps.append("qa_gate")
    if stamp_tb and sheets:
        plan_steps.append("stamp_tb")
    if update_vps and sheets:
        plan_steps.append("update_vps")
    if pub_pdf and sheets:
        plan_steps.extend([f"pdf:{s}" for s in sheets])
    if pub_dwg and sheets:
        plan_steps.extend([f"dwg:{s}" for s in sheets])
    if export_ffe:
        plan_steps.append("export_ffe")
    if export_register:
        plan_steps.append("export_register")
    plan_steps.append("manifest")

    job.total = max(1, len(plan_steps))
    job.progress = 0

    def _check_cancel() -> bool:
        if job.cancel_event.is_set():
            job.finish("cancelled", "Handover cancelled by user.", result=manifest)
            return True
        return False

    def _advance(step_key: str, label: str, status: str, detail: str = "") -> None:
        job.progress = min(job.total, job.progress + 1)
        job.steps.append({"step": step_key, "label": label, "status": status, "detail": detail})
        job.message = f"{label}: {detail}" if detail else label
        job.emit("progress")

    doc_name = str(cfg.get("doc_name") or "").strip()
    if not doc_name:
        try:
            hi = client.call_native("host_info", timeout_ms=8000)
            doc_name = str(hi.get("doc_name") or "Vectorworks")
        except VWBridgeError:
            doc_name = "Vectorworks"

    issue_dir = HO.build_issue_folder(out_root, doc_name, issue_label=issue_label)
    slug = HO.sanitize_slug(doc_name, "Project")
    manifest: dict[str, Any] = {
        "document": doc_name,
        "issue_label": issue_label,
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "output_dir": str(issue_dir),
        "sheets_selected": sheets,
        "files": [],
        "qa_summary": {},
        "warnings": [],
    }

    if run_qa_gate:
        if _check_cancel():
            return
        job.message = "Running Model Health & Pre-Flight Record QA gate…"
        job.emit("progress")
        critical_cnt = 0
        health_score = None
        qa_pct = None
        try:
            hres = run_health_check(include_existing=False)
            health_score = hres.get("score")
            critical_cnt = int((hres.get("counts") or {}).get("error", 0))
            manifest["qa_summary"]["health_score"] = health_score
            manifest["qa_summary"]["health_errors"] = critical_cnt
        except Exception as exc:
            manifest["warnings"].append(f"Health check skipped: {exc}")
        try:
            qres = _run_cmd_auto_reload("record_qa_audit", {}, timeout_ms=45000)
            qa_pct = qres.get("completeness_pct")
            manifest["qa_summary"]["record_completeness_pct"] = qa_pct
            manifest["qa_summary"]["blank_fields"] = qres.get("blank_field_count")
        except Exception as exc:
            manifest["warnings"].append(f"Record QA skipped: {exc}")

        detail = f"Health {health_score if health_score is not None else '—'}/100 ({critical_cnt} errors) · Record QA {qa_pct if qa_pct is not None else '—'}%"
        if strict_qa_gate and critical_cnt > 0:
            _advance("qa_gate", "QA & Health Gate", "blocked", detail)
            job.finish("error", f"Blocked by strict QA gate ({critical_cnt} critical Model Health errors).", result=manifest, error=detail)
            return
        _advance("qa_gate", "QA & Health Gate", "ok" if critical_cnt == 0 else "warn", detail)

    if stamp_tb and sheets:
        if _check_cancel():
            return
        job.message = "Stamping Title Blocks (Revision / Issue Date / Status)…"
        job.emit("progress")
        tb_fields: dict[str, Any] = {}
        if cfg.get("tb_date"):
            tb_fields["date"] = str(cfg["tb_date"]).strip()
        if cfg.get("tb_revision"):
            tb_fields["revision"] = str(cfg["tb_revision"]).strip()
        if cfg.get("tb_status"):
            tb_fields["status"] = str(cfg["tb_status"]).strip()
        if cfg.get("tb_drawn_by"):
            tb_fields["drawn_by"] = str(cfg["tb_drawn_by"]).strip()
        if tb_fields:
            try:
                st_res = _run_cmd_auto_reload(
                    "update_title_blocks",
                    {"sheet_updates": {s: tb_fields for s in sheets}},
                    undo_name="Handover: Stamp Title Blocks",
                    wrap_undo=True,
                    timeout_ms=60000,
                )
                _advance("stamp_tb", "Stamp Title Blocks", "ok", f"Updated {st_res.get('updated_sheets', len(sheets))} sheets")
            except Exception as exc:
                manifest["warnings"].append(f"Title Block stamp failed: {exc}")
                _advance("stamp_tb", "Stamp Title Blocks", "warn", str(exc)[:120])
        else:
            _advance("stamp_tb", "Stamp Title Blocks", "skipped", "No Title Block fields entered")

    if update_vps and sheets:
        if _check_cancel():
            return
        job.message = f"Updating out-of-date viewports across {len(sheets)} sheet(s)…"
        job.emit("progress")
        updated_total = 0
        for sh in sheets:
            if _check_cancel():
                return
            try:
                up = client.run_command("update_viewports", args={"layer": sh}, wrap_undo=False, timeout_ms=120000)
                updated_total += int(up.get("updated", 0))
            except Exception as exc:
                manifest["warnings"].append(f"Viewport update on {sh}: {exc}")
        _advance("update_vps", "Update Viewports", "ok", f"Refreshed {updated_total} viewports")

    if pub_pdf and sheets:
        pdf_dir = issue_dir / "PDF"
        pdf_dir.mkdir(parents=True, exist_ok=True)
        for idx, sh in enumerate(sheets, start=1):
            if _check_cancel():
                return
            job.message = f"Publishing PDF {idx}/{len(sheets)}: {sh}…"
            job.emit("progress")
            res_pdf = _sync_publish_sheets([sh], pdf_dir, True, doc_name, update_vps=False)
            pub_item = (res_pdf.get("published") or [{}])[0]
            if pub_item.get("ok"):
                manifest["files"].append({"kind": "pdf", "sheet": sh, "path": pub_item["path"], "size_bytes": pub_item.get("size_bytes", 0)})
                _advance(f"pdf:{sh}", f"PDF · {sh}", "ok", f"{round(pub_item.get('size_bytes', 0) / 1024.0, 1)} KB")
            else:
                err_txt = str(pub_item.get("error") or "PDF export failed")
                manifest["warnings"].append(f"PDF {sh}: {err_txt}")
                _advance(f"pdf:{sh}", f"PDF · {sh}", "warn", err_txt[:120])

    if pub_dwg and sheets:
        dwg_dir = issue_dir / "DWG"
        dwg_dir.mkdir(parents=True, exist_ok=True)
        for idx, sh in enumerate(sheets, start=1):
            if _check_cancel():
                return
            job.message = f"Publishing DWG {idx}/{len(sheets)}: {sh}…"
            job.emit("progress")
            res_dwg = _sync_publish_dwgs([sh], dwg_dir, True, doc_name, dwg_ver)
            pub_item = (res_dwg.get("published") or [{}])[0]
            if pub_item.get("ok"):
                manifest["files"].append({"kind": "dwg", "sheet": sh, "path": pub_item["path"], "size_bytes": pub_item.get("size_bytes", 0)})
                _advance(f"dwg:{sh}", f"DWG · {sh}", "ok", f"{round(pub_item.get('size_bytes', 0) / 1024.0, 1)} KB")
            else:
                err_txt = str(pub_item.get("error") or "DWG export failed")
                manifest["warnings"].append(f"DWG {sh}: {err_txt}")
                _advance(f"dwg:{sh}", f"DWG · {sh}", "warn", err_txt[:120])

    if export_ffe:
        if _check_cancel():
            return
        job.message = f"Exporting FF&E Schedule ({ffe_template})…"
        job.emit("progress")
        try:
            ffe_data = _sync_ffe_load({"include_2d_geometry": True, "include_existing": False})
            try:
                raw_x = SH.build_ffe_xlsx(ffe_data, doc_name=doc_name, template=ffe_template)
                ffe_path = issue_dir / f"FFE_Schedule_{slug}_{ffe_template}.xlsx"
                ffe_path.write_bytes(raw_x)
            except ValueError:
                raw_c = SH.build_ffe_csv(ffe_data.get("schedule") or [])
                ffe_path = issue_dir / f"FFE_Schedule_{slug}.csv"
                ffe_path.write_bytes(raw_c)
            manifest["files"].append({"kind": "ffe_schedule", "path": str(ffe_path), "size_bytes": ffe_path.stat().st_size})
            _advance("export_ffe", "FF&E Schedule", "ok", f"{ffe_path.name} ({ffe_data.get('total_instances', 0)} items)")
        except Exception as exc:
            manifest["warnings"].append(f"FF&E export failed: {exc}")
            _advance("export_ffe", "FF&E Schedule", "warn", str(exc)[:120])

    if export_register:
        if _check_cancel():
            return
        job.message = "Exporting Drawing Register…"
        job.emit("progress")
        try:
            reg_info = _run_cmd_auto_reload("list_layers", {}, timeout_ms=20000)
            sheet_rows = [l for l in (reg_info.get("layers") or []) if l.get("type") == "sheet"]
            try:
                raw_reg = SH.build_register_xlsx(sheet_rows, doc_name)
                reg_path = issue_dir / f"Drawing_Register_{slug}.xlsx"
                reg_path.write_bytes(raw_reg)
            except ValueError:
                raw_reg = SH.build_register_csv(sheet_rows)
                reg_path = issue_dir / f"Drawing_Register_{slug}.csv"
                reg_path.write_bytes(raw_reg)
            manifest["files"].append({"kind": "drawing_register", "path": str(reg_path), "size_bytes": reg_path.stat().st_size})
            _advance("export_register", "Drawing Register", "ok", f"{reg_path.name} ({len(sheet_rows)} sheets)")
        except Exception as exc:
            manifest["warnings"].append(f"Drawing Register failed: {exc}")
            _advance("export_register", "Drawing Register", "warn", str(exc)[:120])

    mpath = HO.write_issue_manifest(issue_dir, manifest)
    manifest["manifest_path"] = str(mpath)
    _advance("manifest", "Issue Manifest", "ok", f"{len(manifest['files'])} deliverable(s) saved to {issue_dir.name}")
    job.finish("done", f"Handover complete — {len(manifest['files'])} files in {issue_dir}", result=manifest)


async def api_handover_start(request: Request) -> JSONResponse:
    """Start a background One-Click Studio Handover / Issue Pipeline job."""
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    job = HO.start_job("handover", "Studio Handover Pipeline", lambda j: _run_handover_worker(j, body))
    return JSONResponse({"ok": True, "job_id": job.job_id, "job": job.snapshot()})


async def api_job_status(request: Request) -> JSONResponse:
    job_id = request.path_params.get("job_id", "")
    job = HO.get_job(job_id)
    if not job:
        return JSONResponse({"ok": False, "error": {"code": "not_found", "message": "Job not found."}}, status_code=404)
    return JSONResponse({"ok": True, "job": job.snapshot()})


async def api_job_cancel(request: Request) -> JSONResponse:
    job_id = request.path_params.get("job_id", "")
    job = HO.cancel_job(job_id)
    if not job:
        return JSONResponse({"ok": False, "error": {"code": "not_found", "message": "Job not found."}}, status_code=404)
    return JSONResponse({"ok": True, "job": job.snapshot()})


async def api_job_events(request: Request) -> Response:
    """Stream real-time Server-Sent Events (SSE) progress updates for a running background job."""
    job_id = request.path_params.get("job_id", "")
    job = HO.get_job(job_id)
    if not job:
        return JSONResponse({"ok": False, "error": {"code": "not_found", "message": "Job not found."}}, status_code=404)

    q = job.subscribe()

    async def _gen():
        try:
            while True:
                try:
                    ev = await asyncio.to_thread(q.get, True, 15.0)
                except queue.Empty:
                    yield ": keepalive\n\n"
                    continue
                if ev is None:
                    break
                yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
        finally:
            job.unsubscribe(q)

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ------------------------------------------------------------------ AI Complexity Router & Smart Draw


async def api_ai_config_get(request: Request) -> JSONResponse:
    del request
    return JSONResponse({"ok": True, **AR.get_router_config(), "demo_mode": bool(_DEMO_MODE)})


async def api_ai_config_save(request: Request) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    try:
        cfg = AR.save_router_config(body)
        return JSONResponse({"ok": True, **cfg})
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": {"code": "invalid_params", "message": str(exc)}}, status_code=400)


async def api_ai_classify(request: Request) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    prompt = str(body.get("prompt") or "")
    mode = str(body.get("mode") or "auto")
    try:
        sc_cnt = int(body.get("scene_object_count") or 0)
    except (TypeError, ValueError):
        sc_cnt = 0
    return JSONResponse({"ok": True, **AR.classify_drawing_task(prompt, mode=mode, scene_object_count=sc_cnt)})


async def api_ai_draw(request: Request) -> JSONResponse:
    body, err = await _read_json_body(request)
    if err:
        return err
    assert body is not None
    prompt = str(body.get("prompt") or "").strip()
    if not prompt:
        return JSONResponse({"ok": False, "error": {"code": "invalid_params", "message": "Enter a drawing instruction first."}}, status_code=400)
    layer = str(body.get("layer") or "").strip()
    if layer:
        guard = guard_reserved_layers(layer)
        if guard:
            return JSONResponse(guard, status_code=400)
    mode = str(body.get("mode") or "auto").strip().lower()
    dry_run = bool(body.get("dry_run", True))
    try:
        res = await run_in_threadpool(
            AR.execute_ai_draw,
            prompt,
            layer=layer,
            mode=mode,
            dry_run=dry_run,
            demo_mode=bool(_DEMO_MODE),
        )
        return JSONResponse(res)
    except (ValueError, RuntimeError, VWBridgeError) as exc:
        msg = exc.message if isinstance(exc, VWBridgeError) else str(exc)
        return JSONResponse({"ok": False, "error": {"code": "ai_draw_error", "message": msg}}, status_code=400)


def create_web_app(
    token: str | None = None,
    *,
    demo_mode: bool = False,
    allow_remote_host: bool = False,
) -> Starlette:
    """Create the Vectorworks Studio Control Panel Starlette ASGI app.

    A fresh random token is generated per launch unless one is passed (tests).
    The token is embedded only in the panel page and required on every `/api/*` call.
    When `demo_mode=True`, `/api/python` and `/api/pick-file` are blocked and all
    Vectorworks calls are served by the sandboxed `DemoVWClient`.
    """
    app = Starlette(
        debug=False,
        routes=[
            Route("/", api_index, methods=["GET"]),
            Route("/api/status", api_status, methods=["GET"]),
            Route("/api/undo", api_undo, methods=["POST"]),
            Route("/api/redo", api_redo, methods=["POST"]),
            Route("/api/layer/show", api_layer_show, methods=["POST"]),
            Route("/api/saved-view", api_saved_view, methods=["POST"]),
            Route("/api/capture", api_capture, methods=["POST"]),
            Route("/api/view", api_view, methods=["POST"]),
            Route("/api/auto-update", api_auto_update, methods=["POST"]),
            Route("/api/update-viewports", api_update_viewports, methods=["POST"]),
            Route("/api/create-viewport", api_create_viewport, methods=["POST"]),
            Route("/api/viewports/list", api_viewports_list, methods=["POST"]),
            Route("/api/viewports/focus", api_viewports_focus, methods=["POST"]),
            Route("/api/drawing/dim-context", api_drawing_dim_context, methods=["GET"]),
            Route("/api/drawing/auto-dimension", api_drawing_auto_dimension, methods=["POST"]),
            Route("/api/drawing/tag-context", api_drawing_tag_context, methods=["GET"]),
            Route("/api/drawing/auto-tag", api_drawing_auto_tag, methods=["POST"]),
            Route("/api/drawing/millwork-section", api_drawing_millwork_section, methods=["POST"]),
            Route("/api/drawing/section-from-3d", api_drawing_section_from_3d, methods=["POST"]),
            Route("/api/ai/config", api_ai_config_get, methods=["GET"]),
            Route("/api/ai/config", api_ai_config_save, methods=["POST"]),
            Route("/api/ai/classify", api_ai_classify, methods=["POST"]),
            Route("/api/ai/draw", api_ai_draw, methods=["POST"]),
            Route("/api/ffe/load", api_ffe_load, methods=["POST"]),
            Route("/api/ffe/snap-item", api_ffe_snap_item, methods=["POST"]),
            Route("/api/ffe/export", api_ffe_export, methods=["POST"]),
            Route("/api/ffe/create-worksheet", api_ffe_create_worksheet, methods=["POST"]),
            Route("/api/schedules/sync-preview", api_schedules_sync_preview, methods=["POST"]),
            Route("/api/schedules/sync-apply", api_schedules_sync_apply, methods=["POST"]),
            Route("/api/boq/load", api_boq_load, methods=["POST"]),
            Route("/api/boq/export", api_boq_export, methods=["POST"]),
            Route("/api/boq/import-report", api_boq_import_report, methods=["POST"]),
            Route("/api/drafts/schedules", api_schedule_draft_get, methods=["GET"]),
            Route("/api/drafts/schedules", api_schedule_draft_save, methods=["POST"]),
            Route("/api/pick-file", api_pick_file, methods=["POST"]),
            Route("/api/planning/status", api_planning_status, methods=["POST"]),
            Route("/api/planning/link", api_planning_link, methods=["POST"]),
            Route("/api/planning/upload", api_planning_upload, methods=["POST"]),
            Route("/api/planning/write", api_planning_write, methods=["POST"]),
            Route("/api/takeoff/room-finishes", api_room_finishes_load, methods=["POST"]),
            Route("/api/takeoff/room-finishes/export", api_room_finishes_export, methods=["POST"]),
            Route("/api/joinery/load", api_joinery_load, methods=["POST"]),
            Route("/api/joinery/export", api_joinery_export, methods=["POST"]),
            Route("/api/data/qa-audit", api_data_qa_audit, methods=["POST"]),
            Route("/api/data/qa-bulk-fix", api_data_qa_bulk_fix, methods=["POST"]),
            Route("/api/data/sync-export", api_data_sync_export, methods=["POST"]),
            Route("/api/data/sync-preview", api_data_sync_preview, methods=["POST"]),
            Route("/api/data/sync-apply", api_data_sync_apply, methods=["POST"]),
            Route("/api/objects/focus", api_objects_focus, methods=["POST"]),
            Route("/api/presets", api_presets_list, methods=["GET"]),
            Route("/api/presets", api_presets_save, methods=["POST"]),
            Route("/api/presets", api_presets_delete, methods=["DELETE"]),
            Route("/api/presets/import", api_presets_import, methods=["POST"]),
            Route("/api/auth/users", api_auth_users, methods=["GET"]),
            Route("/api/auth/users", api_auth_delete, methods=["DELETE"]),
            Route("/api/auth/delete", api_auth_delete, methods=["POST"]),
            Route("/api/auth/register", api_auth_register, methods=["POST"]),
            Route("/api/auth/login", api_auth_login, methods=["POST"]),
            Route("/api/auth/logout", api_auth_logout, methods=["POST"]),
            Route("/api/user/projects", api_user_projects_list, methods=["GET"]),
            Route("/api/user/projects", api_user_projects_save, methods=["POST"]),
            Route("/api/user/projects", api_user_projects_delete, methods=["DELETE"]),
            Route("/api/user/history", api_user_history_list, methods=["GET"]),
            Route("/api/user/history", api_user_history_add, methods=["POST"]),
            Route("/api/handover/start", api_handover_start, methods=["POST"]),
            Route("/api/jobs/{job_id}", api_job_status, methods=["GET"]),
            Route("/api/jobs/{job_id}/events", api_job_events, methods=["GET"]),
            Route("/api/jobs/{job_id}/cancel", api_job_cancel, methods=["POST"]),
            Route("/api/sheets/parse", api_sheets_parse, methods=["POST"]),
            Route("/api/sheets/create", api_sheets_create, methods=["POST"]),
            Route("/api/sheets/template", api_sheets_template, methods=["GET"]),
            Route("/api/sheets/register", api_sheets_register, methods=["GET"]),
            Route("/api/title-blocks/get", api_title_blocks_get, methods=["GET"]),
            Route("/api/title-blocks/update", api_title_blocks_update, methods=["POST"]),
            Route("/api/schedules/load", api_schedules_load, methods=["POST"]),
            Route("/api/schedules/export", api_schedules_export, methods=["POST"]),
            Route("/api/schedules/edit-space", api_schedules_edit_space, methods=["POST"]),
            Route("/api/schedules/edit-opening", api_schedules_edit_opening, methods=["POST"]),
            Route("/api/export/cad", api_export_cad, methods=["POST"]),
            Route("/api/publish-dwgs", api_publish_dwgs, methods=["POST"]),
            Route("/api/replace-text", api_replace_text, methods=["POST"]),
            Route("/api/audit", api_audit, methods=["POST"]),
            Route("/api/cleanup", api_cleanup, methods=["POST"]),
            Route("/api/export-pdf", api_export_pdf, methods=["POST"]),
            Route("/api/publish-sheets", api_publish_sheets, methods=["POST"]),
            Route("/api/clean-drawing/analyze", api_clean_drawing_analyze, methods=["POST"]),
            Route("/api/clean-drawing/run", api_clean_drawing_run, methods=["POST"]),
            Route("/api/stats", api_stats, methods=["POST"]),
            Route("/api/stats/snapshot", api_stats_snapshot, methods=["POST"]),
            Route("/api/stats/history", api_stats_history, methods=["GET"]),
            Route("/api/rfi/export", api_rfi_export, methods=["POST"]),
            Route("/api/python", api_python, methods=["POST"]),
            Route("/api/health", api_health, methods=["POST"]),
            Route("/api/health/select", api_health_select, methods=["POST"]),
            Route("/api/health/report", api_health_report, methods=["POST"]),
        ],
    )
    app.state.panel_token = token or secrets.token_urlsafe(32)
    app.state.active_user_id = None
    app.state.demo_mode = bool(demo_mode)
    app.add_middleware(
        PanelRequestGuard,
        token=app.state.panel_token,
        demo_mode=bool(demo_mode),
        allow_remote_host=bool(allow_remote_host and demo_mode),
    )
    return app


def _detect_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return str(ip)
    except Exception:
        return ""


def activate_demo_sandbox() -> Path:
    """Install the sandboxed DemoVWClient and isolate user/preset/export storage in a temp folder."""
    global _DEMO_MODE, _DEMO_SANDBOX_DIR
    from . import client as client_mod
    from .demo_bridge import DemoVWClient

    sandbox = Path(tempfile.mkdtemp(prefix="vw_studio_demo_"))
    _DEMO_SANDBOX_DIR = sandbox
    _DEMO_MODE = True
    os.environ["VW_MCP_USERS_DIR"] = str(sandbox / "users")
    os.environ["VW_MCP_PRESETS_PATH"] = str(sandbox / "studio_presets.json")
    os.environ["VW_MCP_AI_CONFIG_PATH"] = str(sandbox / "ai_router_config.json")
    client_mod.set_client(DemoVWClient(sandbox_dir=sandbox))  # type: ignore[arg-type]
    return sandbox


def run_web_ui(
    port: int | None = None,
    *,
    host: str = DEFAULT_UI_HOST,
    demo_mode: bool = False,
    open_browser: bool = True,
) -> None:
    """Launch the Control Panel on `<host>:<port>` (127.0.0.1 by default, or sandboxed `--demo`)."""
    eff_port = int(port) if port is not None else _env_ui_port()
    eff_host = (host or DEFAULT_UI_HOST).strip()

    if demo_mode:
        sandbox = activate_demo_sandbox()
        allow_remote = eff_host not in ("127.0.0.1", "localhost")
        local_url = f"http://127.0.0.1:{eff_port}"
        print(f"D/DOCK Studio Panel v{__version__} [DEMO PREVIEW MODE — Read-Only Sandbox]")
        print(f"  Local URL : {local_url}")
        if allow_remote:
            lan_ip = _detect_lan_ip()
            if lan_ip:
                print(f"  Office LAN: http://{lan_ip}:{eff_port}")
            print(f"  Public URL: run `cloudflared tunnel --url {local_url}` in another terminal to share externally")
        print(f"  Sandbox   : {sandbox} (no live Vectorworks connection; /api/python & file picker disabled)")
        print("Press Ctrl+C to stop.")
    else:
        eff_host = DEFAULT_UI_HOST
        allow_remote = False
        local_url = f"http://{eff_host}:{eff_port}"
        print(f"Vectorworks Studio Control Panel v{__version__} listening at {local_url}")
        print("Bound strictly to 127.0.0.1 (local machine only). Press Ctrl+C to stop.")

    if open_browser:
        def _open() -> None:
            time.sleep(0.45)
            try:
                webbrowser.open(local_url)
            except Exception:
                pass

        threading.Thread(target=_open, daemon=True).start()

    uvicorn.run(
        create_web_app(demo_mode=demo_mode, allow_remote_host=allow_remote),
        host=eff_host,
        port=eff_port,
        log_level="warning",
    )


# ------------------------------------------------------------------ Single-Page Studio UI (Zero CDN)
CONTROL_PANEL_HTML = build_control_panel_html(__version__)
