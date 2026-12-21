"""Export tools (3): DWG/DXF, IFC and 3D model files (STEP/SAT/IGES/STL), all without dialogs."""

from __future__ import annotations

from typing import Any

from . import safe_command, safe_native

_OLD_PLUGIN_HINT = (
    "The Vectorworks MCP plugin loaded in Vectorworks is older than 3.8.0. Install the new plugin, "
    "then quit Vectorworks completely (Cmd+Q) and reopen it."
)


def _with_plugin_hint(res: dict[str, Any]) -> dict[str, Any]:
    message = str((res.get("error") or {}).get("message", ""))
    if not res.get("ok", True) and "Unknown method" in message:
        res["hint"] = _OLD_PLUGIN_HINT
    return res


def register(mcp: Any) -> dict[str, Any]:
    tools: dict[str, Any] = {}

    def tool(fn: Any) -> Any:
        mcp.tool()(fn)
        tools[fn.__name__] = fn
        return fn

    @tool
    def vw_export_dwg(
        path: str,
        version: str = "2018",
        layer: str | None = None,
        selected_only: bool = False,
        classes_as_layers: bool | None = None,
        timeout_ms: int = 300000,
    ) -> dict[str, Any]:
        """Export the drawing to a DWG or DXF file without dialogs (format from the `.dwg`/`.dxf`
        extension of `path`, an absolute path; ~ is allowed; an existing file is replaced).
        What is exported depends on the active layer: from a design layer, ALL visible design
        layers go into model space, one CAD layer each; from a sheet layer, only that sheet.
        `layer` makes that layer active for the export (pass a sheet layer name to export one
        sheet); the previous active layer is restored afterwards. `selected_only` exports only the
        selected objects. `version`: 2018 (default), 2013, 2010, 2007, 2004, 2000, R14 or R12.
        `classes_as_layers` overrides the document's DWG setting for turning classes into CAD
        layers. Other settings (scale, line weights, fonts) come from the document's DWG export
        settings. Needs Vectorworks MCP plugin 3.8.0 or newer."""
        params = {
            "path": path,
            "version": version,
            "layer": layer,
            "selected_only": selected_only,
            "classes_as_layers": classes_as_layers,
        }
        return _with_plugin_hint(
            safe_native("export_dwg", {k: v for k, v in params.items() if v is not None}, timeout_ms=timeout_ms)
        )

    @tool
    def vw_export_ifc(path: str, timeout_ms: int = 600000) -> dict[str, Any]:
        """Export the drawing to an IFC file without dialogs, using the IFC settings stored in the
        drawing (schema, stories, project data). `path` is an absolute path ending in `.ifc`
        (~ is allowed; an existing file is replaced); the result gives the IFC `schema`.
        Vectorworks only exports IFC this way after the drawing has been exported to IFC once by
        hand: if the result's error code is `needs_setup`, ask the user to run File > Export >
        Export IFC Project... once in this drawing, then try again. The file holds what File >
        Export > Export IFC Project would write with the same settings. Vectorworks records an IFC
        export as one undo step (the other exports add none), so vw_undo right after this call
        undoes that step, not the previous change. Needs Vectorworks MCP plugin 3.8.0 or newer."""
        return _with_plugin_hint(safe_native("export_ifc", {"path": path}, timeout_ms=timeout_ms))

    @tool
    def vw_export_3d(
        path: str,
        format: str,
        solids_as_surfaces: bool = False,
        scope: str = "all",
        quality: float = 50,
        binary: bool = True,
        timeout_ms: int = 300000,
    ) -> dict[str, Any]:
        """Read-only. Export the 3D model without dialogs. `format`: 'step' (.step/.stp), 'sat'
        (.sat), 'iges' (.iges/.igs) or 'stl' (.stl); `path` is an absolute path with a matching
        extension (~ is allowed; an existing file is replaced). STEP, SAT and IGES export every
        visible 3D object (`solids_as_surfaces` writes solids as surfaces). For STL, `scope`
        'all' (all layers, default), 'layer' (active layer) or 'selected'; `quality` 0-100 sets
        the mesh fineness; `binary` False writes ASCII STL. 2D objects are not exported."""
        args = {
            "path": path,
            "format": format,
            "solids_as_surfaces": solids_as_surfaces,
            "scope": scope,
            "quality": quality,
            "binary": binary,
        }
        return safe_command("export_3d", args, wrap_undo=False, timeout_ms=timeout_ms)

    return tools
