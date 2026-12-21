"""Vectorworks 2026 Universal MCP Server (`vectorworks-mcp`).

Supports both:
  - `--transport stdio` (default: Antigravity, Claude Desktop, Claude Code, Cursor)
  - `--transport streamable-http --host 127.0.0.1 --port 8765` (remote/HTTP MCP clients)
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

try:
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:  # pragma: no cover - fallback for mcp 1.x
    from mcp.server.fastmcp import FastMCP  # type: ignore[no-redef]

from . import __version__
from .client import VWBridgeError, get_client
from .tools import (
    ai_router_tools,
    arch_tools,
    core_tools,
    draw_tools,
    export_tools,
    health_tools,
    inspect_tools,
    millwork_tools,
    modify_tools,
    opening_tools,
    plan_tools,
    space_tools,
    spec_tools,
    worksheet_tools,
)

INSTRUCTIONS = """\
Vectorworks 2026 live bidirectional MCP bridge (v3.11.0).

Every tool talks directly to Vectorworks 2026 over loopback TCP (127.0.0.1:9878) via the native
C++ SDK plugin `VectorworksMCP.vwlibrary` — no manual sync button, no modal UI lock, and full
single-undo batching on mutations.

Workflow rules:
- Start with `vw_ping` / `vw_host_info` / `vw_get_state` or `vw_inventory` / `vw_layer_census`
  to orient yourself in the open drawing.
- **True geometry only**: NEVER approximate circles, arcs, or rounded corners with segmented
  polylines. Use `vw_draw_circle`, `vw_draw_rounded_rectangle`, `vw_draw_arc` (center-radius),
  and `vw_draw_polyline` with arc/bezier/cubic/radius vertices or `fillet_radius`.
- **2D drafting playbook — pick the native tool for the job**:
  - circles / arcs / ellipses -> `vw_draw_circle`, `vw_draw_arc`, `vw_draw_oval` (`angle` rotates);
    rectangles -> `vw_draw_rectangle` (`angle`), rounded -> `vw_draw_rounded_rectangle`.
  - Outlines with holes, cut-outs, notches or merged parts (plates with bolt holes, L/U-shaped
    worktops, a slab with a stair void) -> draw the simple native parts, then combine them with
    `vw_shape_op` (union / subtract / intersect). Do NOT trace the result point by point.
  - Parallel lines (wall cavities, kerbs, site setbacks) -> `vw_shape_op` op='offset'. NEVER use
    concentric perimeter offsets to fake millwork/joinery section thickness.
- **Architectural Millwork & Joinery Sections (strict accuracy)**:
  - NEVER fake a millwork plan or vertical section by offsetting a 3D mass outline with uniform hatch rings.
  - To cut a section from a 3D millwork object, ALWAYS call `vw_inspect_millwork_3d` and/or
    `vw_section_from_3d` (which slices real 3D sub-components into CUT vs. BEYOND geometry for
    detailed 3D assemblies, or generates constructible joinery inside a conceptual 3D mass).
  - For parametric millwork Plan Sections, Vertical Sections, Front Elevations, or aligned Full
    Packages (`base_cabinet`, `tall_cabinet`, `shelving_credenza`, `banquette`, `reception_desk`),
    call `vw_draw_millwork_section` — or consult `vw_standards(topic="millwork")` when drafting
    bespoke joinery manually (discrete butt-jointed panels, 2-3 mm door/drawer reveals, recessed
    plinth + X-crossed timber framing battens, overhanging worktop, recessed shelves, `06 DETAILS-*`
    cut classes vs. `72 MILLWORK-new furniture` beyond lines).
  - Section fills (concrete, insulation, brick) -> `hatch` with a hatch NAME from the drawing on any
    closed shape (`vw_spec_check` / `spec_context` lists them). Never draw hatch lines by hand.
  - Hidden / centre / dashed lines -> `line_type` with a line type name from the drawing.
  - Leaders, arrows, level and section markers -> lines/polylines/arcs with `start_marker`/`end_marker`.
  - Use `class_name` + `by_class=True` so lines follow the studio class standards; attributes given
    explicitly (e.g. a hatch) are kept, everything else follows the class.
  - Many objects -> `vw_draw_batch` (one undo step) or, better, a drawing spec (below), and check the
    result with `vw_capture_viewport`.
- **Strict annotation-space dimensions**: `vw_draw_dimensions` ALWAYS requires `viewport` (never
  places dimensions on design layers) and defaults to `require_geometry=True` with UUID object
  snapping (`snap`/`snap_from`/`snap_to`) so dimensions never float in empty space.
- **Undo**: every mutating tool call is ONE undo step; `vw_undo` / `vw_redo` revert or restore it.
  Undo also reverts the user's own manual edits, so confirm before undoing more than your last call.
- **Worksheets**: `vw_read_worksheet` returns numbers as float `value` (display `text` is locale-formatted);
  build door/window/furniture lists with `vw_create_schedule` (live database rows) rather than typing values.
- **Spaces**: `vw_list_spaces` gives room areas as float `area_m2`; `vw_create_space` draws a room from an
  outline on a design layer. Space heights follow the layer/story and cannot be set through these tools.
- **Doors & windows**: `vw_list_openings` finds doors/windows (also inside walls); `vw_insert_opening` puts a
  new Door/Window into a wall at an `offset` along it (one undo step, no preferences dialog);
  `vw_set_opening_fields` resizes them, also inside walls, where the object is replaced by a copy
  with a NEW uuid (see `replaced` in the result).
- **Exports**: `vw_export_dwg` writes DWG/DXF (all visible design layers, or one sheet via `layer`),
  `vw_export_ifc` writes IFC (the drawing must have been exported to IFC once by hand; error code
  `needs_setup` means ask the user to do that; it adds one undo step), `vw_export_3d` writes STEP/SAT/IGES/STL, and
  `vw_export_pdf` writes PDF. All run without dialogs; give absolute file paths.
- **Drawing from an instruction (preferred for anything more than a few objects)**: write a drawing
  spec of native elements, run `vw_spec_check` and fix every error (it refuses polylines or line
  runs that imitate circles, arcs or rectangles, unknown symbols/hatches/styles, doors outside
  walls, dimensions not on drawn geometry, hatches on open shapes and bad region operands), make a preview with `vw_spec_preview` and ask the
  designer to approve it, then draw with `vw_spec_apply`. Use symbols from the drawing or library
  for furniture; never draw furniture out of lines. Spec dimensions go on the design layer.
- **Visual verification**: use `vw_capture_viewport` (returns real PNG `ImageContent`) to inspect
  2D plans, 3D views, sheet viewports, and dimensions.
- **Opt-in Viewport Auto-Update**: use `vw_set_viewport_auto_update` / `vw_get_viewport_auto_update`
  if the user wants automatic idle-safe background updates of out-of-date sheet viewports.
- **Test-fit planning**: measure symbols with `vw_measure_symbols`, iterate offline with
  `vw_plan_create` -> `vw_plan_add_door` -> `vw_plan_add_rows`/`_perimeter`/`_table_cluster`
  -> `vw_plan_check`, then apply live in ONE undo step with `vw_plan_apply`.
- **Safety rails**: bulk mutations (`vw_reclass`, `vw_reclass_map`, `vw_class_by_colour`,
  `vw_class_style`, `vw_replace_text`, `vw_move_in_regions`) default to `dry_run=True`;
  `vw_purge_import` requires `confirm=True`; writes/deletes to the reserved externally-referenced
  layer `00 Existing Situation` are always refused.
"""


def _resource_json(fn: Any) -> str:
    try:
        data = fn()
        return json.dumps(data, indent=2, ensure_ascii=False)
    except VWBridgeError as exc:
        return json.dumps(exc.to_dict(), indent=2, ensure_ascii=False)


def create_server() -> tuple[Any, dict[str, Any]]:
    """Build and wire the Vectorworks MCP server with all tools, resources, and prompts."""
    mcp = FastMCP("vectorworks", instructions=INSTRUCTIONS, version=__version__)

    registered_tools: dict[str, Any] = {}
    tool_modules = (
        ai_router_tools,
        core_tools,
        draw_tools,
        millwork_tools,
        modify_tools,
        inspect_tools,
        arch_tools,
        plan_tools,
        worksheet_tools,
        space_tools,
        opening_tools,
        export_tools,
        spec_tools,
        health_tools,
    )
    for module in tool_modules:
        registered_tools.update(module.register(mcp))

    # ------------------------------------------------------------ MCP Resources
    @mcp.resource(
        "vectorworks://state",
        name="Active Document State",
        description="Live snapshot of the active Vectorworks document (file, units, layers, classes, symbols, selection).",
        mime_type="application/json",
    )
    def resource_state() -> str:
        return _resource_json(lambda: get_client().run_command("get_state", args={}, wrap_undo=False))

    @mcp.resource(
        "vectorworks://layers",
        name="Document Layers",
        description="All design and sheet layers with scale, visibility, and elevation.",
        mime_type="application/json",
    )
    def resource_layers() -> str:
        return _resource_json(
            lambda: get_client().run_command("list_layers", args={"include_details": True}, wrap_undo=False)
        )

    @mcp.resource(
        "vectorworks://classes",
        name="Document Classes",
        description="All class names in the active Vectorworks document.",
        mime_type="application/json",
    )
    def resource_classes() -> str:
        return _resource_json(lambda: get_client().run_command("list_classes", args={}, wrap_undo=False))

    @mcp.resource(
        "vectorworks://host",
        name="Vectorworks Host Info",
        description="Vectorworks 2026 version, active document metadata, and document units.",
        mime_type="application/json",
    )
    def resource_host() -> str:
        return _resource_json(lambda: get_client().call_native("host_info"))

    # ------------------------------------------------------------ MCP Prompts
    @mcp.prompt(
        name="vw_inspect_and_plan",
        description="Guided workflow to inspect a selected room, measure furniture symbols, run an offline spatial test-fit with circulation check, apply to Vectorworks, and visually verify via viewport capture.",
    )
    def prompt_inspect_and_plan(
        room_goal: str = "workstation layout",
        target_layer: str = "00 Furniture Plan",
        clear_width_mm: int = 900,
    ) -> str:
        return (
            f"Design a Vectorworks interior test-fit for: {room_goal}.\n"
            "Follow these steps:\n"
            "1. Call `vw_get_state` to inspect units, layers, available symbols, and the selected room polygon.\n"
            "2. Call `vw_measure_symbols` for the furniture symbols you plan to place.\n"
            "3. Create an offline plan with `vw_plan_create`, register doors with `vw_plan_add_door`, "
            "and test furniture layouts using `vw_plan_add_rows`, `vw_plan_add_perimeter`, and/or "
            "`vw_plan_add_table_cluster`.\n"
            f"4. Verify circulation with `vw_plan_check` (clear width {clear_width_mm} mm, and wheelchair "
            "turning circle if required). Iterate until circulation passes.\n"
            f"5. Apply the plan in one undo step via `vw_plan_apply(layer={target_layer!r}, standard_classes=True)`.\n"
            "6. Call `vw_capture_viewport(view='top_plan', fit_to_objects=True)` to visually inspect the result.\n"
            "Never modify or write to the reserved `00 Existing Situation` layer."
        )

    @mcp.prompt(
        name="vw_nl_sfb_audit",
        description="Audit an unfamiliar Vectorworks drawing against D/DOCK NL-SfB classing and By-Class attribute standards before proposing dry-run cleanup actions.",
    )
    def prompt_nl_sfb_audit(target_layer: str = "") -> str:
        scope = f" focusing on layer '{target_layer}'" if target_layer else " across the whole document"
        return (
            f"Perform a read-only D/DOCK studio CAD standards audit{scope}:\n"
            "1. Call `vw_standards(topic='classes')` to load the canonical 140-class D/DOCK (`<GROUP>-<subclass>`) reference.\n"
            "2. Call `vw_layer_census`, `vw_class_usage`, `vw_class_style_audit`, and `vw_color_scan`.\n"
            "3. Identify non-D/DOCK class names, empty/duplicate classes, objects overriding By Class graphics, "
            "and coloured linework needing reclassing into exact canonical D/DOCK classes.\n"
            "4. Propose a concrete mapping and preview it using `vw_reclass(..., dry_run=True)` and "
            "`vw_class_style(..., dry_run=True)`. Wait for user approval before running with `dry_run=False`.\n"
            "Never touch the reserved `00 Existing Situation` layer."
        )

    @mcp.prompt(
        name="vw_clean_drawing",
        description="Studio workflow (/vw-clean-drawing): audit classes against the canonical 140-class D/DOCK standard, check By-Class overrides, pen colours, and text, preview with dry_run=True, and apply after approval.",
    )
    def prompt_clean_drawing(target_layer: str = "") -> str:
        scope = f" on layer '{target_layer}'" if target_layer else " across the open document"
        return (
            f"Clean the Vectorworks 2026 drawing{scope}:\n"
            "1. Read-only audit: `vw_host_info`, `vw_layer_census`, `vw_class_usage`, "
            "`vw_class_style_audit`, `vw_color_scan`, `vw_text_census`, and `vw_standards(topic='classes')` "
            "(canonical 140-class D/DOCK `<GROUP>-<subclass>` standard).\n"
            "2. Preview all bulk changes with `dry_run=True` (`vw_reclass`, `vw_reclass_map`, "
            "`vw_class_by_colour`, `vw_class_style`, `vw_replace_text`).\n"
            "3. Present exact change counts and wait for user approval before calling with `dry_run=False`.\n"
            "4. Visually verify with `vw_capture_viewport`. Never touch `00 Existing Situation`."
        )

    @mcp.prompt(
        name="vw_create_viewport_sheet",
        description="Studio workflow (/vw-create-viewport): configure a sheet-layer viewport with view, render mode, title/number, auto-crop, and non-overlapping sheet layout.",
    )
    def prompt_create_viewport_sheet(
        sheet_layer: str = "A-101 Plan",
        scale: float = 50.0,
        view: str = "top_plan",
        render_mode: str = "wireframe",
        drawing_title: str = "Floor Plan",
    ) -> str:
        return (
            f"Create a publication-ready viewport on sheet layer '{sheet_layer}':\n"
            "1. Call `vw_list_layers` and `vw_vp_list` to confirm existing layers, viewports, and drawing numbers.\n"
            f"2. Call `vw_create_viewport(sheet_layer={sheet_layer!r}, scale={scale}, view={view!r}, "
            f"render_mode={render_mode!r}, drawing_title={drawing_title!r}, auto_crop=True, crop_visible=False)` "
            "(omitting `center` for automatic non-overlapping placement, and setting `visible_layers` appropriately).\n"
            f"3. Call `vw_show_layer(layer={sheet_layer!r})` and `vw_capture_viewport(fit_to_objects=True)` to visually inspect."
        )

    @mcp.prompt(
        name="vw_dim_viewport",
        description="Studio workflow (/vw-dim-viewport): add geometry-snapped linear, chain, baseline, angular, or radial/diameter dimensions strictly inside a sheet viewport's annotation group.",
    )
    def prompt_dim_viewport(sheet_layer: str = "A-101 Plan", viewport: str = "1") -> str:
        return (
            f"Dimension viewport '{viewport}' on sheet layer '{sheet_layer}' strictly inside its annotation group:\n"
            f"1. Call `vw_vp_list(layer={sheet_layer!r})` and `vw_vp_source(layer={sheet_layer!r}, viewport={viewport!r})` "
            "to inspect visible design layers, crop bounds, and exact object UUIDs/vertices/circles.\n"
            "2. Call `vw_draw_dimensions` with `viewport` ALWAYS set and `require_geometry=True` (default). "
            "Use `snap` / `snap_from` / `snap_to` UUID anchors and `chain` / `baseline` / `angular` / `radial` / `diameter` kinds as needed.\n"
            f"3. Call `vw_show_layer(layer={sheet_layer!r})` and `vw_capture_viewport(fit_to_objects=True)` to verify readability."
        )

    @mcp.prompt(
        name="vw_export_sheets",
        description="Studio workflow (/vw-export-sheets): update out-of-date viewports, visually spot-check sheets, and export PDF deliverables.",
    )
    def prompt_export_sheets(output_path: str = "/tmp/sheets.pdf", sheet_layer: str = "") -> str:
        target = f"sheet layer '{sheet_layer}'" if sheet_layer else "all sheet layers"
        return (
            f"Export publication PDF for {target} to '{output_path}':\n"
            "1. Call `vw_list_layers(include_details=True)` and `vw_vp_list` on target sheet(s).\n"
            "2. Call `vw_update_viewports` so no out-of-date viewports are exported.\n"
            "3. Spot-check sheet framing with `vw_show_layer` + `vw_capture_viewport`.\n"
            f"4. Call `vw_export_pdf(path={output_path!r}" + (f", layer={sheet_layer!r}" if sheet_layer else "") + ")` "
            "and verify non-zero output file size."
        )

    return mcp, registered_tools


mcp, REGISTERED_TOOLS = create_server()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="vectorworks-mcp",
        description="Universal MCP server & Studio Control Panel for Vectorworks 2026 (live C++ SDK bridge).",
    )
    parser.add_argument(
        "--ui",
        action="store_true",
        help="Launch the local Vectorworks Studio Control Panel web UI on 127.0.0.1 instead of MCP stdio/HTTP.",
    )
    parser.add_argument(
        "--ui-port",
        type=int,
        default=None,
        help="Bind port for --ui Control Panel (default: env VW_MCP_UI_PORT or 8766).",
    )
    parser.add_argument(
        "--ui-host",
        default="127.0.0.1",
        help="Bind host for --demo Control Panel (default: 127.0.0.1; use 0.0.0.0 with --demo for office LAN sharing).",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run the Studio Control Panel in sandboxed Demo Preview Mode (no Vectorworks required; /api/python disabled).",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="When running --ui, do not automatically open the browser.",
    )
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http"),
        default="stdio",
        help="MCP transport mode (default: stdio).",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Bind host for streamable-http transport (default: 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Bind port for streamable-http transport (default: 8765).",
    )
    parser.add_argument(
        "--allow-remote",
        action="store_true",
        help=(
            "Allow --host to be a non-loopback address. DANGER: anyone who can reach that address "
            "can run Python inside Vectorworks; there is no authentication."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"vectorworks-mcp {__version__}",
    )
    return parser.parse_args(argv)


LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "[::1]"})


def check_http_host(host: str, *, allow_remote: bool) -> None:
    """Refuse to expose the bridge beyond this Mac unless explicitly allowed.

    The HTTP transport has no authentication, and every tool can drive Vectorworks
    (including `vw_run_python`). On 127.0.0.1 the MCP SDK also blocks DNS rebinding;
    on any other address it does not.
    """
    if host.strip().lower() in LOOPBACK_HOSTS:
        return
    if not allow_remote:
        raise SystemExit(
            f"Refusing to listen on {host!r}: the HTTP transport has no authentication, so anyone "
            "who can reach this address could run Python inside Vectorworks. Use the default "
            "--host 127.0.0.1, or add --allow-remote if you really mean to expose it."
        )
    print(
        f"WARNING: listening on {host!r} with --allow-remote. Anyone who can reach this address "
        "can control Vectorworks, including running Python. Use only on a trusted network.",
        file=sys.stderr,
    )


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    if args.ui or args.demo:
        from .web_ui import run_web_ui

        run_web_ui(
            port=args.ui_port,
            host=args.ui_host if args.demo else "127.0.0.1",
            demo_mode=bool(args.demo),
            open_browser=not args.no_browser,
        )
        return
    if args.transport == "streamable-http":
        check_http_host(args.host, allow_remote=args.allow_remote)
        mcp.run(transport="streamable-http", host=args.host, port=args.port)
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main(sys.argv[1:])
