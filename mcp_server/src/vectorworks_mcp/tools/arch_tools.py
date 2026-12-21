"""Architectural, NL-SfB classing, audits, text translation, viewports, and I/O tools (22 tools).

Covers all 15 `cmd_arch` commands and 7 `cmd_io` commands (`vw_svg_export` intentionally omitted per Ignore List).
"""

from __future__ import annotations

import os
import os
from typing import Any

from ..client import VWBridgeError, get_client
from ..standards import guard_reserved_layers
from . import safe_command

PDF_UPGRADE_HINT = (
    "Restart Vectorworks 2026 (Cmd+Q and reopen) to activate native headless PDF export (v3.2.0)."
)


def is_unknown_native_method(exc: VWBridgeError) -> bool:
    msg = (exc.message or "").lower()
    return "unknown method" in msg or exc.code in ("unknown_method", "method_not_found")
from .core_tools import VALID_VIEWS
from .plan_tools import record_measured_symbols

VALID_DETAIL_LEVELS = ("low", "medium", "high")
VALID_VP_RENDER_MODES = (
    "wireframe",
    "quick",
    "solid",
    "shaded_solid",
    "shaded_no_lines",
    "final_shaded",
    "hidden_line",
    "dashed_hidden_line",
    "shaded",
    "opengl",
    "fast_renderworks",
    "fast_shadow_renderworks",
    "final_renderworks",
    "custom_renderworks",
    "artistic_renderworks",
    "sketch",
)


def register(mcp: Any) -> dict[str, Any]:
    tools: dict[str, Any] = {}

    def tool(fn: Any) -> Any:
        mcp.tool()(fn)
        tools[fn.__name__] = fn
        return fn

    # ------------------------------------------------------------ cmd_arch (15)
    @tool
    def vw_setup_class(
        class_name: str,
        pen_weight_mm: float | None = None,
        pen_rgb: list[int] | None = None,
        fill: str | None = None,
        fill_rgb: list[int] | None = None,
        line_style_index: int | None = None,
        use_graphic: bool = True,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        """Create or restyle a class with pen weight (mm), pen/fill RGB (0-255), fill ('none'|'solid'),
        line_style_index, and Use Graphic at Creation. Existing classes are skipped unless overwrite=True."""
        return safe_command(
            "setup_class",
            {
                "class_name": class_name,
                "pen_weight_mm": pen_weight_mm,
                "pen_rgb": pen_rgb,
                "fill": fill,
                "fill_rgb": fill_rgb,
                "line_style_index": line_style_index,
                "use_graphic": use_graphic,
                "overwrite": overwrite,
            },
            undo_name=f"AI: Setup Class {class_name}",
            wrap_undo=True,
        )

    @tool
    def vw_reclass(
        mapping: dict[str, str],
        dry_run: bool = True,
        timeout_ms: int = 60000,
    ) -> dict[str, Any]:
        """Rename or merge classes across the whole document (layers, groups, symbol definitions).
        mapping = {old_class: new_class}. DRY RUN BY DEFAULT; pass dry_run=False to execute."""
        if not mapping:
            return {"ok": False, "error": {"code": "invalid_params", "message": "mapping is empty"}}
        res = safe_command(
            "reclass",
            {"mapping": mapping, "dry_run": dry_run},
            undo_name="AI: Reclass",
            wrap_undo=not dry_run,
            timeout_ms=timeout_ms,
        )
        if res.get("ok") and dry_run:
            res["note"] = "dry run: nothing was changed; repeat with dry_run=False to apply"
        return res

    @tool
    def vw_reclass_map(
        rules: list[dict[str, Any]],
        delete_from: list[str] | None = None,
        dry_run: bool = True,
        timeout_ms: int = 60000,
    ) -> dict[str, Any]:
        """Type-aware class merge rules: [{"from": cls, "to": cls, "types": [type_names]?}].
        delete_from deletes listed classes once empty. DRY RUN BY DEFAULT; pass dry_run=False to apply."""
        if not rules:
            return {"ok": False, "error": {"code": "invalid_params", "message": "rules is empty"}}
        res = safe_command(
            "reclass_map",
            {"rules": rules, "delete_from": delete_from, "dry_run": dry_run},
            undo_name="AI: Reclass Map",
            wrap_undo=not dry_run,
            timeout_ms=timeout_ms,
        )
        if res.get("ok") and dry_run:
            res["note"] = "dry run: nothing was changed; repeat with dry_run=False to apply"
        return res

    @tool
    def vw_class_by_colour(
        layer: str,
        to: str,
        colours: list[str] | None = None,
        types: list[str] | None = None,
        by_class: bool = False,
        dry_run: bool = True,
        timeout_ms: int = 60000,
    ) -> dict[str, Any]:
        """Move linework of given pen colours ('red', 'green', 'black', 'other') on one layer into class `to`.
        by_class=True also sets pen/weight/linestyle By Class. DRY RUN BY DEFAULT."""
        guard = guard_reserved_layers(layer)
        if guard:
            return guard
        res = safe_command(
            "class_by_colour",
            {
                "layer": layer,
                "to": to,
                "colours": colours,
                "types": types,
                "by_class": by_class,
                "dry_run": dry_run,
            },
            undo_name=f"AI: Class By Colour -> {to}",
            wrap_undo=not dry_run,
            timeout_ms=timeout_ms,
        )
        if res.get("ok") and dry_run:
            res["note"] = "dry run: nothing was changed; repeat with dry_run=False to apply"
        return res

    @tool
    def vw_class_style(
        classes: list[str] | None = None,
        exclude_classes: list[str] | None = None,
        layers: list[str] | None = None,
        include_symdefs: bool = False,
        dry_run: bool = True,
        timeout_ms: int = 60000,
    ) -> dict[str, Any]:
        """Enforce By Class graphics on objects (skips symbols & unstyled text safely, skips reserved layer).
        DRY RUN BY DEFAULT; pass dry_run=False to apply."""
        res = safe_command(
            "class_style",
            {
                "classes": classes,
                "exclude_classes": exclude_classes,
                "layers": layers,
                "include_symdefs": include_symdefs,
                "dry_run": dry_run,
            },
            undo_name="AI: Enforce Class Style",
            wrap_undo=not dry_run,
            timeout_ms=timeout_ms,
        )
        if res.get("ok") and dry_run:
            res["note"] = "dry run: nothing was changed; repeat with dry_run=False to apply"
        return res

    @tool
    def vw_class_usage(timeout_ms: int = 45000) -> dict[str, Any]:
        """Read-only. Count every class's usage split between layer objects (incl. groups) and symbol definitions."""
        return safe_command("class_usage", {}, wrap_undo=False, timeout_ms=timeout_ms)

    @tool
    def vw_class_style_audit(
        classes: list[str] | None = None,
        exclude_classes: list[str] | None = None,
        layers: list[str] | None = None,
        include_symdefs: bool = False,
        timeout_ms: int = 45000,
    ) -> dict[str, Any]:
        """Read-only. Audit which objects override class attributes instead of using By Class."""
        return safe_command(
            "class_style_audit",
            {
                "classes": classes,
                "exclude_classes": exclude_classes,
                "layers": layers,
                "include_symdefs": include_symdefs,
            },
            wrap_undo=False,
            timeout_ms=timeout_ms,
        )

    @tool
    def vw_color_scan(types: list[str] | None = None, timeout_ms: int = 45000) -> dict[str, Any]:
        """Read-only. Scan pen colours (red/green/black/other) of linework grouped by class, type, and location."""
        return safe_command("color_scan", {"types": types}, wrap_undo=False, timeout_ms=timeout_ms)

    @tool
    def vw_text_census(
        include_numeric: bool = False,
        symdefs: bool = True,
        max_items: int = 6000,
        timeout_ms: int = 45000,
    ) -> dict[str, Any]:
        """Read-only. List distinct text strings across layers (incl. groups) and symbol definitions with frequencies."""
        return safe_command(
            "text_census",
            {"include_numeric": include_numeric, "symdefs": symdefs, "max_items": max_items},
            wrap_undo=False,
            timeout_ms=timeout_ms,
        )

    @tool
    def vw_replace_text(
        mapping: dict[str, str] | None = None,
        substrings: dict[str, str] | None = None,
        symdefs: bool = True,
        dry_run: bool = True,
        timeout_ms: int = 60000,
    ) -> dict[str, Any]:
        """Replace exact (`mapping`) or substring (`substrings`) text across layers, groups, and symbol definitions
        (preserves line breaks & skips reserved layer). DRY RUN BY DEFAULT; pass dry_run=False to apply."""
        if not mapping and not substrings:
            return {
                "ok": False,
                "error": {"code": "invalid_params", "message": "Provide mapping or substrings"},
            }
        res = safe_command(
            "replace_text",
            {"mapping": mapping, "substrings": substrings, "symdefs": symdefs, "dry_run": dry_run},
            undo_name="AI: Replace Text",
            wrap_undo=not dry_run,
            timeout_ms=timeout_ms,
        )
        if res.get("ok") and dry_run:
            res["note"] = "dry run: nothing was changed; repeat with dry_run=False to apply"
        return res

    @tool
    def vw_vp_list(
        layer: str,
        scan: bool = False,
        cache: bool = False,
        cache_items: int = 60,
        timeout_ms: int = 45000,
    ) -> dict[str, Any]:
        """Read-only. List viewports on a sheet layer with scale, crop bbox, annotation items, and optional cache scan."""
        return safe_command(
            "vp_list",
            {"layer": layer, "scan": scan, "cache": cache, "cache_items": cache_items},
            wrap_undo=False,
            timeout_ms=timeout_ms,
        )

    @tool
    def vw_vp_source(
        layer: str,
        viewport: str | int | None = None,
        max_items: int = 80,
        only_visible: bool = True,
        skip_class_contains: list[str] | None = None,
        timeout_ms: int = 45000,
    ) -> dict[str, Any]:
        """Read-only. Inspect a sheet viewport's crop bbox, visible design layers, and objects touching the crop."""
        return safe_command(
            "vp_source",
            {
                "layer": layer,
                "viewport": viewport,
                "max_items": max_items,
                "only_visible": only_visible,
                "skip_class_contains": skip_class_contains,
            },
            wrap_undo=False,
            timeout_ms=timeout_ms,
        )

    @tool
    def vw_create_viewport(
        sheet_layer: str,
        scale: float | None = None,
        name: str | None = None,
        drawing_number: str | int | None = None,
        drawing_title: str | None = None,
        view: str | None = None,
        project_2d: bool | None = None,
        render_mode: str | None = None,
        foreground_render_mode: str | None = None,
        visible_layers: list[str] | None = None,
        visible_classes: list[str] | None = None,
        crop_rect: list[float] | None = None,
        crop_space: str = "design",
        auto_crop: bool = False,
        auto_crop_uuids: list[str] | None = None,
        crop_margin: float = 50.0,
        crop_visible: bool = False,
        detail_level: str | None = None,
        black_and_white: bool | None = None,
        center: list[float] | None = None,
        update: bool = True,
        timeout_ms: int = 60000,
    ) -> dict[str, Any]:
        """Create a fully configured sheet-layer viewport (creating the sheet layer if missing).
        Supports view ('top_plan', 'front', 'right_iso', ...), project_2d, background render_mode &
        foreground_render_mode ('wireframe', 'shaded', 'hidden_line', 'dashed_hidden_line',
        'fast_renderworks', 'final_renderworks', 'sketch', ...), drawing_number, drawing_title,
        visible_layers/classes, explicit crop_rect OR auto_crop (+ auto_crop_uuids & crop_margin),
        crop_visible (default False), detail_level ('low'|'medium'|'high'), black_and_white,
        and automatic non-overlapping sheet placement when `center` is omitted.

        crop_rect is [x1, y1, x2, y2] in design-layer coordinates (the same numbers you read off
        the design layer) by default; the runtime converts it to sheet coordinates using the
        viewport scale. Pass crop_space='sheet' to give the crop in sheet (paper) coordinates
        instead. auto_crop is always design-layer based and works at any scale. All classes are
        visible unless visible_classes lists the ones to show. drawing_number accepts text or a
        number ('1', 1, 'A1'). The result's `crop_sheet_rect` is where the crop ended up on the
        sheet; `warnings` flags a crop that holds no geometry or a viewport that rendered empty."""
        if crop_space is None or str(crop_space).lower() not in ("design", "sheet"):
            return {
                "ok": False,
                "error": {
                    "code": "invalid_params",
                    "message": f"Invalid crop_space '{crop_space}'. Valid: design, sheet",
                },
            }
        if crop_rect is not None and len(crop_rect) != 4:
            return {
                "ok": False,
                "error": {"code": "invalid_params", "message": "crop_rect must be [x1, y1, x2, y2]"},
            }
        if drawing_number is not None:
            drawing_number = str(drawing_number).strip()
            if len(drawing_number) >= 2 and drawing_number[0] == drawing_number[-1] and drawing_number[0] in "\"'":
                drawing_number = drawing_number[1:-1].strip()
        guard = guard_reserved_layers(sheet_layer)
        if guard:
            return guard
        if view is not None and view.lower() not in VALID_VIEWS:
            return {
                "ok": False,
                "error": {
                    "code": "invalid_params",
                    "message": f"Invalid view '{view}'. Valid views: {', '.join(VALID_VIEWS)}",
                },
            }
        for label, rm in (("render_mode", render_mode), ("foreground_render_mode", foreground_render_mode)):
            if rm is not None and rm.lower() not in VALID_VP_RENDER_MODES:
                return {
                    "ok": False,
                    "error": {
                        "code": "invalid_params",
                        "message": f"Invalid {label} '{rm}'. Valid modes: {', '.join(VALID_VP_RENDER_MODES)}",
                    },
                }
        if detail_level is not None and detail_level.lower() not in VALID_DETAIL_LEVELS:
            return {
                "ok": False,
                "error": {
                    "code": "invalid_params",
                    "message": f"Invalid detail_level '{detail_level}'. Valid: {', '.join(VALID_DETAIL_LEVELS)}",
                },
            }
        return safe_command(
            "create_viewport",
            {
                "sheet_layer": sheet_layer,
                "scale": scale,
                "name": name,
                "drawing_number": drawing_number,
                "drawing_title": drawing_title,
                "view": view,
                "project_2d": project_2d,
                "render_mode": render_mode,
                "foreground_render_mode": foreground_render_mode,
                "visible_layers": visible_layers,
                "visible_classes": visible_classes,
                "crop_rect": crop_rect,
                "crop_space": str(crop_space).lower(),
                "auto_crop": auto_crop,
                "auto_crop_uuids": auto_crop_uuids,
                "crop_margin": crop_margin,
                "crop_visible": crop_visible,
                "detail_level": detail_level,
                "black_and_white": black_and_white,
                "center": center,
                "update": update,
            },
            undo_name=f"AI: Create Viewport on {sheet_layer}",
            wrap_undo=True,
            timeout_ms=timeout_ms,
        )

    @tool
    def vw_update_viewports(
        uuids: list[str] | None = None,
        layer: str | None = None,
        timeout_ms: int = 120000,
    ) -> dict[str, Any]:
        """Update specific viewports by `uuids`, all viewports on sheet `layer`, or all viewports in the document."""
        return safe_command(
            "update_viewports",
            {"uuids": uuids, "layer": layer},
            undo_name="AI: Update Viewports",
            wrap_undo=True,
            timeout_ms=timeout_ms,
        )

    @tool
    def vw_dim_style_diff(
        layer: str,
        mine: list[str],
        viewport: str | int | None = None,
        ref_viewport: str | int | None = None,
        ref_index: int = 0,
        dump_reference: bool = False,
        timeout_ms: int = 45000,
    ) -> dict[str, Any]:
        """Read-only. Diff object variables of bridge-created dimensions (`mine` UUIDs) against a hand-drawn
        reference dimension inside a viewport's annotation group."""
        return safe_command(
            "dim_style_diff",
            {
                "layer": layer,
                "viewport": viewport,
                "mine": mine,
                "ref_viewport": ref_viewport,
                "ref_index": ref_index,
                "dump_reference": dump_reference,
            },
            wrap_undo=False,
            timeout_ms=timeout_ms,
        )

    # ------------------------------------------------------------ cmd_io (7; svg_export omitted per Ignore List)
    @tool
    def vw_list_library_symbols(
        path: str,
        contains: str = "",
        res_type: int = 16,
        timeout_ms: int = 45000,
    ) -> dict[str, Any]:
        """Read-only. List symbol definitions inside an external `.vwx` library file without opening it."""
        path = os.path.expanduser(path)
        if not os.path.isfile(path):
            return {"ok": False, "error": {"code": "file_not_found", "message": f"File not found: {path}"}}
        return safe_command(
            "list_library_symbols",
            {"path": path, "contains": contains or None, "res_type": res_type},
            wrap_undo=False,
            timeout_ms=timeout_ms,
        )

    @tool
    def vw_import_library_symbols(
        path: str,
        names: list[str],
        res_type: int = 16,
        timeout_ms: int = 60000,
    ) -> dict[str, Any]:
        """Import named symbol definitions from an external `.vwx` file into the open document."""
        if not names:
            return {"ok": False, "error": {"code": "invalid_params", "message": "names list is empty"}}
        path = os.path.expanduser(path)
        if not os.path.isfile(path):
            return {"ok": False, "error": {"code": "file_not_found", "message": f"File not found: {path}"}}
        return safe_command(
            "import_library_symbols",
            {"path": path, "names": names, "res_type": res_type},
            undo_name="AI: Import Library Symbols",
            wrap_undo=True,
            timeout_ms=timeout_ms,
        )

    @tool
    def vw_measure_symbols(
        names: list[str],
        layer: str | None = None,
        timeout_ms: int = 45000,
    ) -> dict[str, Any]:
        """Measure plan footprints (w, d, offset_x, offset_y) of symbol definitions in Top/Plan view and
        cache them automatically for offline `vw_plan_*` spatial planning."""
        if not names:
            return {"ok": False, "error": {"code": "invalid_params", "message": "names list is empty"}}
        guard = guard_reserved_layers(layer)
        if guard:
            return guard
        res = safe_command(
            "measure_symbols",
            {"names": names, "layer": layer},
            wrap_undo=False,
            timeout_ms=timeout_ms,
        )
        if res.get("ok") and isinstance(res.get("symbols"), dict):
            record_measured_symbols(res["symbols"])
        return res

    @tool
    def vw_import_dwg(
        path: str,
        layer: str | None = None,
        batch_mode: bool = True,
        dump: bool = True,
        max_objects: int = 5000,
        timeout_ms: int = 120000,
    ) -> dict[str, Any]:
        """Import a `.dwg` or `.dxf` file into the active document and return new layers, classes, and geometry."""
        if not path.lower().endswith((".dwg", ".dxf")):
            return {"ok": False, "error": {"code": "invalid_params", "message": "path must end with .dwg or .dxf"}}
        path = os.path.expanduser(path)
        if not os.path.isfile(path):
            return {"ok": False, "error": {"code": "file_not_found", "message": f"File not found: {path}"}}
        guard = guard_reserved_layers(layer)
        if guard:
            return guard
        return safe_command(
            "import_dwg",
            {
                "path": path,
                "layer": layer,
                "batch_mode": batch_mode,
                "dump": dump,
                "max_objects": max_objects,
            },
            undo_name="AI: Import DWG",
            wrap_undo=True,
            timeout_ms=timeout_ms,
        )

    @tool
    def vw_purge_import(
        layers: list[str] | None = None,
        classes: list[str] | None = None,
        confirm: bool = False,
        timeout_ms: int = 60000,
    ) -> dict[str, Any]:
        """DESTRUCTIVE. Deletes all objects on named layers, deletes those layers, and deletes named classes.
        Refuses unless confirm=True (and never touches the reserved '00 Existing Situation' layer)."""
        layer_list = list(layers or [])
        class_list = list(classes or [])
        if not layer_list and not class_list:
            return {"ok": False, "error": {"code": "invalid_params", "message": "Provide layers and/or classes to purge"}}
        guard = guard_reserved_layers(*layer_list)
        if guard:
            return guard
        if not confirm:
            return {
                "ok": False,
                "status": "refused",
                "error": {
                    "code": "confirmation_required",
                    "message": (
                        f"Destructive operation: would delete layers {layer_list} and classes {class_list}. "
                        "Confirm with the user, then call again with confirm=True."
                    ),
                },
            }
        return safe_command(
            "purge_import",
            {"layers": layer_list, "classes": class_list, "confirm": True},
            undo_name="AI: Purge Import",
            wrap_undo=True,
            timeout_ms=timeout_ms,
        )

    @tool
    def vw_export_pdf(
        path: str,
        layer: str | None = None,
        saved_view: str | None = None,
        saved_views: list[str] | None = None,
        resolution: int = 300,
        update_viewports: bool = False,
        open_in_viewer: bool = False,
        timeout_ms: int = 120000,
    ) -> dict[str, Any]:
        """Export the active view, a named sheet/design layer, or saved view(s) to PDF via native headless C++ IExportPDF."""
        params: dict[str, Any] = {
            "path": os.path.expanduser(path),
            "resolution": resolution,
            "update_viewports": update_viewports,
            "open_in_viewer": open_in_viewer,
        }
        if layer is not None:
            params["layer"] = layer
        if saved_view is not None:
            params["saved_view"] = saved_view
        if saved_views is not None:
            params["saved_views"] = saved_views
        try:
            res = get_client().call_native("export_pdf", params=params, timeout_ms=timeout_ms)
            return {"ok": True, **res}
        except VWBridgeError as exc:
            err = exc.to_dict()
            if is_unknown_native_method(exc):
                err["error"]["hint"] = PDF_UPGRADE_HINT
            return err

    @tool
    def vw_save_document(path: str | None = None, timeout_ms: int = 60000) -> dict[str, Any]:
        """Save the active Vectorworks document silently (to `path`, or in-place if omitted and already saved)."""
        return safe_command("save_document", {"path": path}, wrap_undo=False, timeout_ms=timeout_ms)

    return tools
