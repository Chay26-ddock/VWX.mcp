"""Core native Vectorworks MCP tools (12 tools).

Includes connectivity, host info, live state, Python/VectorScript execution,
menu/tool invocation, visual viewport capture (MCP ImageContent), and view/render control.
"""

from __future__ import annotations

import json
from typing import Any

from mcp.types import ImageContent, TextContent

from ..client import VWBridgeError, get_client
from . import clean_params, make_image_content, make_text_content, safe_command, safe_native

VALID_VIEWS = (
    "top_plan",
    "top",
    "front",
    "back",
    "left",
    "right",
    "bottom",
    "right_iso",
    "left_iso",
    "right_rear_iso",
    "left_rear_iso",
)

VALID_RENDER_MODES = (
    "wireframe",
    "shaded",
    "hidden_line",
    "dashed_hidden_line",
    "fast_renderworks",
    "final_renderworks",
)


MAX_UNDO_STEPS = 20


def register(mcp: Any) -> dict[str, Any]:
    tools: dict[str, Any] = {}

    def tool(fn: Any) -> Any:
        mcp.tool()(fn)
        tools[fn.__name__] = fn
        return fn

    @tool
    def vw_ping(timeout_ms: int = 5000) -> dict[str, Any]:
        """Check connectivity to the live Vectorworks 2026 C++ MCP plugin (127.0.0.1:9878).
        Returns protocol version, plugin version, PID, port, and configured vw_runtime path."""
        return safe_native("ping", timeout_ms=timeout_ms)

    @tool
    def vw_host_info(timeout_ms: int = 10000) -> dict[str, Any]:
        """Return Vectorworks host version, active document name/path/saved status, and document units."""
        return safe_native("host_info", timeout_ms=timeout_ms)

    @tool
    def vw_get_state(max_selection: int = 500, timeout_ms: int = 30000) -> dict[str, Any]:
        """Return a live snapshot of the active Vectorworks document: file, units, active layer/class,
        layers, classes, symbol names, and current selection with geometry."""
        return safe_command(
            "get_state",
            {"max_selection": max_selection},
            wrap_undo=False,
            timeout_ms=timeout_ms,
        )

    @tool
    def vw_run_python(
        code: str,
        undo_name: str = "AI Python Script",
        wrap_undo: bool = True,
        extra_paths: list[str] | None = None,
        inject_vars: dict[str, Any] | None = None,
        timeout_ms: int = 30000,
    ) -> dict[str, Any]:
        """Execute Python code directly inside Vectorworks 2026's embedded Python 3.9.2 engine
        with `vs` pre-imported. Assign a JSON-serializable value to `result` to return structured data;
        stdout and stderr are captured automatically. Wrapped in one Vectorworks undo event by default."""
        return safe_native(
            "execute_python",
            {
                "code": code,
                "undo_name": undo_name,
                "wrap_undo": wrap_undo,
                "extra_paths": extra_paths,
                "inject_vars": inject_vars,
            },
            timeout_ms=timeout_ms,
            include_envelope=True,
        )

    @tool
    def vw_run_vectorscript(
        code: str,
        undo_name: str = "AI VectorScript",
        wrap_undo: bool = True,
        timeout_ms: int = 30000,
    ) -> dict[str, Any]:
        """Compile and execute VectorScript directly inside Vectorworks 2026 with error dialogs
        suppressed. Returns compile errors (with line number) or execution status."""
        return safe_native(
            "execute_vectorscript",
            {
                "code": code,
                "undo_name": undo_name,
                "wrap_undo": wrap_undo,
            },
            timeout_ms=timeout_ms,
            include_envelope=True,
        )

    @tool
    def vw_do_menu(name: str, chunk_index: int = 0, timeout_ms: int = 30000) -> dict[str, Any]:
        """Invoke a Vectorworks menu command by universal name (e.g. 'Fit To Objects', 'Save',
        'Update All Viewports'). chunk_index selects a sub-item for chunked menus (default 0)."""
        return safe_native(
            "do_menu",
            {"name": name, "chunk_index": chunk_index},
            timeout_ms=timeout_ms,
        )

    def _undo_redo(menu_name: str, steps: int, timeout_ms: int) -> dict[str, Any]:
        if not isinstance(steps, int) or not 1 <= steps <= MAX_UNDO_STEPS:
            return {
                "ok": False,
                "error": {"code": "invalid_params", "message": f"steps must be between 1 and {MAX_UNDO_STEPS}."},
            }
        # do_menu works without a drawing (File > New), so check here: there is nothing to undo.
        info = safe_native("host_info", timeout_ms=timeout_ms)
        if not info.get("ok"):
            return info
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
            res = safe_native("do_menu", {"name": menu_name}, timeout_ms=timeout_ms)
            if not res.get("ok"):
                res["steps_done"] = done
                return res
            done += 1
        return {"ok": True, "action": menu_name.lower(), "steps_done": done, "document": info.get("doc_name")}

    @tool
    def vw_undo(steps: int = 1, timeout_ms: int = 15000) -> dict[str, Any]:
        """Undo the last change(s) in the active Vectorworks drawing, like Edit > Undo.

        Every mutating vw_* tool call is recorded as ONE undo step, so steps=1 reverts the whole
        last tool call (e.g. an entire vw_draw_batch or vw_plan_apply). Undo also reverts changes
        the user made by hand, so confirm with the user before undoing more than your own last
        action. Vectorworks does not report whether anything was left to undo; check the result
        with vw_get_state or vw_capture_viewport. steps: 1-20."""
        return _undo_redo("Undo", steps, timeout_ms)

    @tool
    def vw_redo(steps: int = 1, timeout_ms: int = 15000) -> dict[str, Any]:
        """Redo change(s) previously reverted with vw_undo (or Edit > Undo), like Edit > Redo.
        Only works straight after an undo; any new change clears the redo history. steps: 1-20."""
        return _undo_redo("Redo", steps, timeout_ms)

    @tool
    def vw_set_tool(name: str, timeout_ms: int = 10000) -> dict[str, Any]:
        """Activate a Vectorworks tool by universal name (e.g. 'Selection', 'Wall', 'Line')."""
        return safe_native("set_tool", {"name": name}, timeout_ms=timeout_ms)

    @tool
    def vw_capture_viewport(
        path: str | None = None,
        update_viewports: bool = False,
        view: str | None = None,
        render_mode: str | None = None,
        fit_to_objects: bool = False,
        return_image: bool = True,
        timeout_ms: int = 60000,
    ) -> list[TextContent | ImageContent]:
        """Capture the active Vectorworks drawing viewport as a PNG image so the AI can visually
        inspect the drawing. Optionally switches view (e.g. 'top_plan', 'right_iso'), render_mode
        (e.g. 'wireframe', 'shaded', 'hidden_line'), fits to objects, or updates sheet viewports
        first. Returns MCP ImageContent (PNG) alongside metadata JSON."""
        if view is not None and view not in VALID_VIEWS:
            return [
                make_text_content(
                    json.dumps(
                        {
                            "ok": False,
                            "error": {
                                "code": "invalid_params",
                                "message": f"Invalid view '{view}'. Valid views: {', '.join(VALID_VIEWS)}",
                            },
                        }
                    )
                )
            ]
        if render_mode is not None and render_mode not in VALID_RENDER_MODES:
            return [
                make_text_content(
                    json.dumps(
                        {
                            "ok": False,
                            "error": {
                                "code": "invalid_params",
                                "message": (
                                    f"Invalid render_mode '{render_mode}'. "
                                    f"Valid modes: {', '.join(VALID_RENDER_MODES)}"
                                ),
                            },
                        }
                    )
                )
            ]
        try:
            res = get_client().call_native(
                "capture_viewport",
                params=clean_params(
                    {
                        "path": path,
                        "update_viewports": update_viewports,
                        "return_base64": return_image,
                        "view": view,
                        "render_mode": render_mode,
                        "fit_to_objects": fit_to_objects,
                    }
                ),
                timeout_ms=timeout_ms,
            )
        except VWBridgeError as exc:
            return [make_text_content(json.dumps(exc.to_dict()))]

        b64 = res.pop("base64", None)
        mime_type = str(res.get("mime_type") or "image/png")
        meta = {"ok": True, **res}
        contents: list[TextContent | ImageContent] = [make_text_content(json.dumps(meta))]
        if return_image and isinstance(b64, str) and b64:
            contents.append(make_image_content(b64, mime_type=mime_type))
        return contents

    @tool
    def vw_set_view(
        view: str,
        fit_to_objects: bool = False,
        redraw: bool = True,
        timeout_ms: int = 15000,
    ) -> dict[str, Any]:
        """Set the active Vectorworks view projection.
        Valid views: top_plan, top, front, back, left, right, bottom, right_iso, left_iso,
        right_rear_iso, left_rear_iso."""
        if view not in VALID_VIEWS:
            return {
                "ok": False,
                "error": {
                    "code": "invalid_params",
                    "message": f"Invalid view '{view}'. Valid views: {', '.join(VALID_VIEWS)}",
                },
            }
        return safe_native(
            "set_view",
            {"view": view, "fit_to_objects": fit_to_objects, "redraw": redraw},
            timeout_ms=timeout_ms,
        )

    @tool
    def vw_set_render_mode(
        mode: str,
        redraw: bool = True,
        timeout_ms: int = 30000,
    ) -> dict[str, Any]:
        """Set the active layer render mode.
        Valid modes: wireframe, shaded, hidden_line, dashed_hidden_line,
        fast_renderworks, final_renderworks."""
        if mode not in VALID_RENDER_MODES:
            return {
                "ok": False,
                "error": {
                    "code": "invalid_params",
                    "message": f"Invalid mode '{mode}'. Valid modes: {', '.join(VALID_RENDER_MODES)}",
                },
            }
        return safe_native(
            "set_render_mode",
            {"mode": mode, "redraw": redraw},
            timeout_ms=timeout_ms,
        )

    @tool
    def vw_list_saved_views(timeout_ms: int = 10000) -> dict[str, Any]:
        """List all Saved Views in the active Vectorworks document."""
        return safe_native("list_saved_views", timeout_ms=timeout_ms)

    @tool
    def vw_restore_saved_view(
        name: str,
        redraw: bool = True,
        timeout_ms: int = 20000,
    ) -> dict[str, Any]:
        """Restore a Saved View by exact name."""
        return safe_native(
            "restore_saved_view",
            {"name": name, "redraw": redraw},
            timeout_ms=timeout_ms,
        )

    @tool
    def vw_set_viewport_auto_update(
        enabled: bool,
        interval_sec: float | None = None,
        sheet_layer: str | None = None,
        uuids: list[str] | None = None,
        only_out_of_date: bool = True,
        max_per_tick: int = 20,
        redraw: bool = True,
        run_now: bool = False,
        timeout_ms: int = 30000,
    ) -> dict[str, Any]:
        """Configure the opt-in native C++ Viewport Auto-Update interval engine inside Vectorworks 2026.
        Disabled by default. When enabled, periodically updates out-of-date sheet viewports
        (ovViewportDirty) on idle main-thread ticks without creating undo events, changing the active
        layer/selection, or interrupting modal dialogs / mouse drags.
        interval_sec is clamped to 5.0..3600.0 (default 60.0); max_per_tick clamped to 1..200.
        Pass run_now=True to trigger an immediate idle-safe update pass."""
        return safe_native(
            "set_viewport_auto_update",
            {
                "enabled": enabled,
                "interval_sec": interval_sec,
                "sheet_layer": sheet_layer,
                "uuids": uuids,
                "only_out_of_date": only_out_of_date,
                "max_per_tick": max_per_tick,
                "redraw": redraw,
                "run_now": run_now,
            },
            timeout_ms=timeout_ms,
        )

    @tool
    def vw_get_viewport_auto_update(timeout_ms: int = 10000) -> dict[str, Any]:
        """Return the current configuration and runtime statistics (ticks, updated count,
        last_updated_names, last_skipped_reason) of the Viewport Auto-Update interval engine."""
        return safe_native("get_viewport_auto_update", timeout_ms=timeout_ms)

    return tools
