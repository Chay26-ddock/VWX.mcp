# Vectorworks 2026 MCP Bridge (v3.11.0)

Live, bidirectional, zero-lockout AI bridge for **Vectorworks 2026** (macOS), built on the native **Vectorworks 2026 C++ SDK** (`VectorworksMCP.vwlibrary`) + an embedded Python 3.9 runtime (`vw_runtime`) + a universal **Model Context Protocol (MCP)** server (`vectorworks-mcp`).

Works with **Antigravity**, **Claude Desktop**, **Claude Code**, **Cursor**, and any standard **stdio** or **Streamable HTTP** MCP client. See [STUDIO_MANUAL.md](STUDIO_MANUAL.md) for the day-to-day architectural studio guide.

---

## Quick Start (4 Steps)

> **Tested with:** Vectorworks 2026 Update 4 (Build 858309). The plugin is built with the Vectorworks 2026 SDK, build 832364. Later 2026 updates have not been tested yet. The plugin does not work in Vectorworks 2027.

> **Using Claude, Antigravity, or Cursor?** Open this folder and ask *"Help me install and get started"* — your AI will follow [CLAUDE.md](CLAUDE.md) / [AGENTS.md](AGENTS.md) and walk you through these exact 4 steps.

1. **Install `uv`** *(one-time, skip if already installed)*:
   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```
2. **Run the installer** from this folder:
   ```bash
   # Most users (with pre-built VectorworksMCP.vwlibrary in this folder — no SDK needed):
   SKIP_PLUGIN_BUILD=1 bash scripts/install.sh

   # Or build the C++ plugin from source (requires VW 2026 SDK):
   bash scripts/install.sh
   ```
3. **Restart Vectorworks 2026** and **restart your AI app** (Claude / Antigravity / Cursor).
4. **Launch & go:**
   - **Studio Control Panel:** double-click `scripts/Vectorworks Control Panel.command` *(opens `http://127.0.0.1:8766` — toggle **Simple | BIM** at top-left)*
   - **Test in AI chat:** ask *"Ping Vectorworks and summarize the active drawing"*
   - **No Vectorworks installed? (Demo Sandbox):** `cd mcp_server && uv sync && .venv/bin/vectorworks-mcp --demo`

---

## Architecture

```text
+---------------------------------------------------------------+
|  MCP Client (Antigravity / Claude Desktop / Claude Code /     |
|              Cursor / HTTP MCP Client)                        |
+-------------------------------+-------------------------------+
                                | MCP (stdio or streamable-http :8765)
                                v
+---------------------------------------------------------------+
|  vectorworks-mcp (Python >=3.10, ~/.vectorworks-mcp/server/)  |
|   - 127 MCP Tools (Core + Undo/Redo + Worksheets + Spaces +   |
|     Doors/Windows + Exports + Drawing Specs, Draw/BIM, Dims,  |
|     Modify, Inspect + 9-Category Drawing Stats, Rich          |
|     Viewports/Arch/IO, Offline Spatial Planner)               |
|   - 4 MCP Resources (state, layers, classes, host)            |
|   - 6 Studio MCP Prompts + Claude Code & Antigravity Commands |
|   - Local Light-Mode Studio Control Panel (--ui :8766)        |
|   - Resilient NDJSON TCP Client (busy-retry, 32 MB frames)    |
+-------------------------------+-------------------------------+
                                | Loopback TCP 127.0.0.1:9878 (NDJSON)
                                v
+---------------------------------------------------------------+
|  VectorworksMCP.vwlibrary (Native C++ SDK Plugin, plugin/)    |
|   - Background accept/read thread (poll + self-pipe shutdown) |
|   - CFRunLoopPerformBlock main-thread dispatch (modal/undo    |
|     safe, returns `busy` cleanly instead of deadlocking)      |
|   - Opt-in Idle-Safe Viewport Auto-Update Interval Engine     |
|   - 18 Native C++ Methods + AppKit PNG viewport transcoding   |
+-------------------------------+-------------------------------+
                                | RAII Temp-File IPC (no 32 KiB cap)
                                v
+---------------------------------------------------------------+
|  vw_runtime (Embedded Python 3.9.2, stdlib-only, 110 commands)  |
|   - cmd_scene (14)  - cmd_draw (17)   - cmd_modify (17)       |
|   - cmd_arch (15)   - cmd_io (9)      - cmd_stats (1)         |
|   - cmd_worksheet (5) - cmd_health (1) - cmd_spec (2)         |
+---------------------------------------------------------------+
```

### What's New in v3.11.0
- **Complex 2D shapes the Vectorworks way (new `vw_shape_op` tool)**: combine native shapes with Vectorworks' own surface commands instead of tracing outlines point by point. `union` (Add Surface), `subtract` (Clip Surface; a cutter fully inside makes a hole, e.g. a plate with bolt holes), `intersect` (Intersect Surface) and `offset` (`distance`, + outward; circles and rectangles stay native). Results are one exact shape — arcs stay arcs — in one undo step.
- **Hatches, line types and arrowheads everywhere**: every drawing tool, every `vw_draw_batch` item and every spec element takes `hatch` (a hatch name from the drawing, on closed shapes), `line_type` (e.g. dashed hidden lines, centre lines) and `start_marker` / `end_marker` (the drawing's default arrowhead, `marker_size_mm` to resize).
- **Rotated rectangles and ovals**: `angle` on `vw_draw_rectangle`, `vw_draw_oval`, batch items and spec ovals.
- **Drawing specs**: a new `region` element (union / subtract / intersect / offset of earlier elements). `vw_spec_check` now refuses hatches on open shapes, hatch + fill colour on one element, unknown line types (`spec_context` lists them) and bad region operands. The SVG preview shows hatches, dashed line types, arrowheads, rotated ovals and region offsets.
- **2D drafting playbook** in the server instructions: which native tool to use for holes, cut-outs, offsets, section hatches, hidden lines and leaders.
- **Fixed**:
  - A spec hatch with `by_class` (or a fill colour) lost its hatch. `by_class` now applies only to the attributes not given explicitly, and works without `class_name` (it follows the object's own class).
  - Spec `wrap_width` was not converted from spec units.
  - `vw_move_objects`, `vw_rotate_objects`, `vw_scale_objects`, `vw_mirror_objects`, `vw_duplicate_objects`, `vw_set_class` and `vw_set_attributes` could change some objects and then fail on a stale uuid; every uuid is now checked first.
  - `vw_group_objects` silently grouped only the active layer's objects; it now refuses objects on several layers and errors if no group is made.
  - `vw_select_objects` did not clear selected objects on other layers.
  - `vw_set_record_field` reported success when the record format or field did not exist.
  - `vw_setup_layer` accepted unknown `kind` values and design/sheet mismatches.
  - `vw_reclass` deleted a class on a case-only rename (`Wall` → `WALL`) and could move objects on the protected existing-situation layer to None.
  - `vw_create_viewport` left the crop rectangle loose on the sheet when cropping failed.
  - Window and region boxes given top-left → bottom-right matched nothing.
  - Dimension snapping treated arcs as full circles around their bounding-box centre; it now uses the arc's real centre, radius and end points.
  - Room finish takeoff used a missing units key (wrong areas outside mm drawings); FF&E and joinery schedules now report mm in any document unit.
  - `~` in library and DWG import paths.
  - `dim_style_diff` returned its error as a success.
  - `vs.HArea` returns None in Vectorworks 2026 Python: drawing-stats areas fell back to bounding boxes (too big for L-shaped and round objects). They now use `HAreaN` (document units squared).
- **No plugin change**: this release changes only the Python parts; restarting Vectorworks is not needed.

### What's New in v3.10.0
- **Model Health check (read-only)**: the new `vw_health_check` tool and the control panel's new **Model Health** page look the open drawing over and score it 0-100 per category: spatial & coordinates, geometry hygiene, walls & openings, data & naming, and file size & resources. It finds:
  - objects far from the origin and a far user origin;
  - overlapping, self-crossing or empty Spaces, and unevenly scaled symbols;
  - zero-size objects, walls or lines shorter than 5 mm, and exact duplicates;
  - doors/windows not in a wall, wall ends that stop just short of a wall or meet one on another layer, and identical groups that could be a symbol;
  - class `None`, class/layer names outside the NL-SfB pattern, duplicate door marks and placeholder values (`TBD`, `-`, `Type 1`);
  - unused symbols and near-duplicate hatches, textures and styles.
- **Each finding links to its objects**: findings come most severe first. In the panel, **Select** and **Zoom to** pick a finding's objects in Vectorworks; through MCP, pass its uuids to `vw_select_objects`.
- **Schedule completeness**: rooms, doors & glazing, walls, FF&E and lighting are listed row by row with missing fields marked, following a studio profile. The default ships with the server; `~/.vectorworks-mcp/health-profile.json` overrides it.
- **Run history and HTML report**: every run is saved in `~/.vectorworks-mcp/health/`, so the next run reports what changed. **Download report** (or `report_html=True`) writes an HTML report.
- **Nothing in the drawing changes**: the check only reads. Fixes come in a later release.
- **Restart needed**: the plugin version changes, so quit and reopen Vectorworks after installing.

### What's New in v3.9.2
- **Walls get the thickness you ask for**: in drawings whose default wall is built from components (the D/DOCK template's is plaster + insulation + plaster = 100 mm), Vectorworks ignored the thickness, so `vw_spec_apply`, `vw_draw_wall` and `vw_draw_batch` drew every wall 100 mm. The widest component, the core, is now widened or narrowed to reach the thickness. A thickness thinner than the finishes is refused with a warning; `vw_spec_apply` returns these as `draw_warnings`.
- **Note**: the core keeps the default wall's name and fill (e.g. "Insulation"). For concrete or sand-lime hatches, give the drawing wall styles and use `style`.
- **No plugin change**: this release changes only the Python parts; restarting Vectorworks is not needed.

### What's New in v3.9.1
- **Fixed `vw_mirror_objects` moving symbols**: Vectorworks mirrors a symbol as if it stood at the drawing origin, so a mirrored symbol (or its mirrored copy) landed far from its place. It now lands at its insertion point reflected across the mirror line; the flip and rotation were already right. Other objects are unchanged.
- **No plugin change**: this release changes only the Python parts; restarting Vectorworks is not needed.

### What's New in v3.9.0
- **Draw from a drawing spec (3 new tools)**: Claude writes a short JSON *drawing spec* of native elements (walls with styles, doors and windows in those walls, circles, arcs, rectangles, rounded rectangles, ovals, polylines, hatches, symbols with rotation and mirroring, Spaces, text with text styles, and dimensions), then `vw_spec_check` checks it, `vw_spec_preview` writes an SVG preview to show the designer, and `vw_spec_apply` draws it. Coordinates may be in mm, cm, m, in or ft with an origin; they are converted to the drawing's units.
- **Native shapes only, enforced in code**: the check refuses a polyline, or a run of separate lines, that imitates a circle, an arc or a rectangle (also rotated ones), and gives the native shape to use instead (`fix`). Real polygons such as a hexagonal table or an L-shaped desk pass. A polyline that must stay one needs `keep_poly` and a note saying why.
- **Names come from the drawing**: symbols, hatches, text styles, wall styles and the target layer must exist in the open drawing; unknown names are refused with the nearest existing names. New classes are allowed and reported. The reserved `00 Existing Situation` layer is refused.
- **Dimensions measure what is drawn**: a spec dimension's points must lie on a vertex or edge of the spec's own elements (wall faces and ends, circle edges and centres, ...). Spec dimensions are placed on the design layer, unlike `vw_draw_dimensions`, which stays annotation-only.
- **Undo**: everything except doors and windows is one undo step; each door or window inserted into a new wall is one more step (`undo_steps` in the result).
- **Fixed along the way**: Vectorworks mirrors a symbol as if it stood at the drawing origin, so a mirrored symbol landed far from its place. `vw_spec_apply` moves it back to its insertion point. Creating a class no longer makes later objects without a class take that class.
- **No plugin change**: this release changes only the Python parts; restarting Vectorworks is not needed.

### What's New in v3.8.0
- **Exports without dialogs (3 new tools)**: `vw_export_dwg` writes a DWG or DXF file (versions 2018 back to R12). From a design layer it exports all visible design layers; pass a sheet layer as `layer` to export just that sheet, or `selected_only` for the selection. `vw_export_ifc` writes an IFC file with the drawing's IFC settings. `vw_export_3d` writes STEP, SAT, IGES or STL.
- **IFC needs one manual export per drawing**: Vectorworks only exports IFC from a script after the drawing has been exported to IFC once through File > Export > Export IFC Project…. Until then `vw_export_ifc` stops with the error code `needs_setup` and says what to do. Drawings that have been exported to IFC before work straight away.
- **Undo**: Vectorworks records an IFC export as one undo step, so an Undo right after `vw_export_ifc` undoes that export step rather than your last change. The DWG/DXF and 3D exports add no undo steps.
- **Plugin update**: DWG/DXF and IFC export are new commands in the C++ plugin, so install it and quit and reopen Vectorworks once (⌘Q). `vw_export_3d` also works with an older plugin.

### What's New in v3.7.0
- **Resize doors & windows inside walls**: `vw_set_opening_fields` with `width`/`height` now also works on doors and windows that are already in a wall. Vectorworks doesn't redraw an in-wall object whose size is changed from a script, so the plugin replaces it with a copy at the new size. The copy goes in the same place in the wall and keeps the ID, the other fields, the class and any attached records. A window keeps its sill height.
- **The copy gets a new uuid**: the result lists each `old_uuid` → `new_uuid` under `replaced`. Use the new uuid in later calls.
- **Undo fixed for doors & windows**: in v3.6.0, undoing `vw_insert_opening` could leave the door or window in the wall. Inserting and editing are now made entirely by the plugin, so each call is exactly one undo step, and Undo/Redo restore the wall correctly.
- **First door/window in a drawing**: the first time, the tools quietly add the Door or Window definition to the drawing (as its own small undo step), so the Preferences dialog never opens and blocks the bridge.
- **Plugin update**: this needs the new C++ plugin, so install it and quit and reopen Vectorworks once (⌘Q). With an older plugin, `vw_set_opening_fields` still changes IDs and fields and explains why it can't resize in-wall objects.

### What's New in v3.6.0
- **Doors & windows (3 new tools)**: `vw_list_openings` lists every Door and Window, including those inside walls, with ID, width and height as real numbers, wall and layer. `vw_insert_opening` puts a new Door or Window into a wall at a distance along it, with size, ID and elevation, as one undo step. `vw_set_opening_fields` changes sizes, IDs and other fields.
- **Known limit**: a door or window that is already in a wall can't be resized from a script, because Vectorworks puts the old size back. The tool refuses this with a clear message. Set the size when inserting, or resize in the Object Info palette. IDs and other fields can be changed.
- **Plugin update**: inserting into a wall uses a new command in the C++ plugin, so install the new plugin and restart Vectorworks once. The tools never open the Door/Window Preferences dialog, which would otherwise block the bridge.

### What's New in v3.5.0
- **Spaces / rooms (3 new tools)**: `vw_list_spaces` lists every Space with its name, number, layer and area as a real number in m² (`area_m2`, worked out from the room outline), plus totals per layer. `vw_create_space` draws a Space from an outline on a design layer with a name, number and class. `vw_set_space_fields` renames or renumbers a Space and sets other Space fields such as the description. Each change is one undo step.
- **Known limit**: a Space's heights follow its layer or story, and Vectorworks resets them when the Space recalculates. The tools refuse height fields with a clear message instead of appearing to set them. Change heights on the layer, or in the Object Info palette.

### What's New in v3.4.0
- **Worksheets & schedules (5 new tools)**: `vw_list_worksheets`, `vw_read_worksheet` (database rows expanded into one row per object; numbers come back as real values, not locale text like "0,33"), `vw_create_worksheet` (cells and formulas, optionally placed on the drawing), `vw_set_worksheet_cells`, and `vw_create_schedule`. The schedule tool builds a live database schedule from Vectorworks criteria such as `(PON='Door')`, with one column per formula. Each change is one undo step.
- **First `vw_runtime` unit tests**: the worksheet commands are tested against an in-memory stand-in for Vectorworks' `vs` module.

### What's New in v3.3.0
- **Undo / redo tools**: `vw_undo(steps=1)` and `vw_redo(steps=1)` work like Edit > Undo / Redo, up to 20 steps. Every mutating `vw_*` call is one undo step, so "undo that" reverts the whole last tool call. They refuse cleanly when no drawing is open.
- **HTTP transport can't be exposed by accident**: `--transport streamable-http --host <anything other than 127.0.0.1/localhost/::1>` now refuses to start unless you also pass `--allow-remote`. The HTTP transport has no authentication, so any non-local address would let others on the network run Python in Vectorworks. With `--allow-remote` it starts with a warning.

### What's New in v3.2.2
- **No more crash when no drawing is open**: commands that need a drawing used to crash Vectorworks if it was on the welcome screen (for example right after launch). The plugin now answers with a clear `no_document` error instead, and MCP clients get a hint to open a drawing first. `host_info`, `ping`, `do_menu` (File > New / Open) and the viewport auto-updater still work without a drawing. Scripts that open or create a drawing themselves can pass `allow_no_document: true`.

### What's New in v3.2.1 (security fix)
- **Control Panel is locked to its own page**: other websites open in your browser can no longer send commands to `--ui` (port 8766). Each launch makes a random token that only the panel page has; `/api/*` calls also need a local `Host`, a same-origin `Origin` and JSON. Nothing changes in how you use the panel.
- **Plugin socket refuses web requests**: `VectorworksMCP.vwlibrary` closes the connection on the first line that is an HTTP request or not valid JSON, so a browser can no longer smuggle a command to port 9878. MCP clients are unaffected.
- **CI and one version number**: GitHub Actions runs the tests on Python 3.10–3.13 and checks `vw_runtime` against Python 3.9; `scripts/bump_version.py` keeps every version copy in step.

### What's New in v3.1.0
- **True Geometry Primitives & Rich Text**: `vw_draw_circle`, `vw_draw_rounded_rectangle`, center-radius `vw_draw_arc`, mixed-vertex (`arc`/`bezier`/`cubic`/`radius` + `fillet_radius`) `vw_draw_polyline`, and rich typography `vw_create_text` — zero segmented curve approximations.
- **Strict Annotation-Space Dimensions + Anti-Floating Snapping**: `vw_draw_dimensions` requires `viewport` (never places dims on design layers), validates witness points against visible viewport geometry (`require_geometry=True`), supports UUID snapping (`snap`/`snap_from`/`snap_to`), and supports `h`, `v`, `a`, `chain`, `baseline`, `angular`, `radial`, and `diameter` dimensions.
- **Rich Sheet Viewports**: `vw_create_viewport` configures view orientation, background & foreground render modes, drawing number/title, auto-crop, crop visibility, detail level, black-and-white mode, and automatic non-overlapping sheet placement.
- **Opt-In Viewport Auto-Update Interval Engine**: `vw_set_viewport_auto_update` / `vw_get_viewport_auto_update` run idle-safe background updates of out-of-date viewports (`ovViewportDirty`) without undo or selection side effects.
- **Studio Slash Commands & Legacy Cleanup**: `scripts/install_slash_commands.py` installs `/vw-clean-drawing`, `/vw-create-viewport`, `/vw-dim-viewport`, and `/vw-export-sheets` for Claude Code and Antigravity; `configure_clients.py --cleanup-legacy` cleanly retires legacy `vwx-sync.vsm` / `"vwx-bridge"` (leaving local archive folders untouched).
- **Drawing Statistics Engine, Provenance & Version Deltas**: `vw_drawing_stats` and `vw_stats_history` extract a single-pass metric-normalized inventory (`cmd_stats.py`) and compute **9 architectural & interior KPI categories** (Space & Area under `NEN 2580`/`BOMA`/`IPMS`, Capacity & Density, FF&E & Complexity, Finishes/Walls/Openings, Lighting/Power/Data, Sustainability/EPD/Reuse, Model Health & Geometry Sanity, Version Deltas, and per-metric Provenance with confidence badges), persisting per-document snapshots in `~/.vectorworks-mcp/snapshots/`.
- **Architectural Studio Light-Mode Control Panel (Local Web UI + Claude Artifact Blueprint)**: Run `vectorworks-mcp --ui` (or double-click `scripts/Vectorworks Control Panel.command`) for a zero-CDN warm light-mode studio dashboard on `http://127.0.0.1:8766` featuring the **Drawing Statistics** default landing view (6 Headline KPI cards, inline SVG Donut & Bar charts, 8-tab detail switcher, Copy Note, Save Snapshot), live PNG viewport previews, multi-sheet PDF publisher, D/DOCK class mapper, viewport creation, coral-slider auto-update engine, audits, and Python console; or attach [CONTROL_PANEL_PROMPT.md](CONTROL_PANEL_PROMPT.md) in Claude Desktop for an interactive React Artifact prompt-builder.
- **Ignore List Honored**: `vw_svg_export` is not exposed as an MCP tool, and `CreateSectionViewport` is not added.

---

## Quick Install (macOS + Vectorworks 2026)

### From Source (with Xcode & Vectorworks 2026 SDK)

```bash
cd vectorworks-mcp
./scripts/install.sh
```

### Studio Teammate Install (Pre-Built Release, No Xcode / SDK Required)

Download `VectorworksMCP.vwlibrary` from the GitHub Release, place it in the repo root next to `scripts/`, and run:

```bash
cd vectorworks-mcp
SKIP_PLUGIN_BUILD=1 ./scripts/install.sh
```

What `scripts/install.sh` does:
1. Compiles and verifies a Universal (`arm64` + `x86_64`) `VectorworksMCP.vwlibrary` bundle via `make -C plugin UNIVERSAL=1 verify` (or uses a pre-built bundle when `SKIP_PLUGIN_BUILD=1`).
2. Copies `VectorworksMCP.vwlibrary` into the `Plug-ins` folder of the user folder set in Vectorworks 2026 (normally `~/Library/Application Support/Vectorworks/2026/`) and verifies its signature.
3. Deploys `vw_runtime/` (clean Python 3.9 stdlib-only runtime) into `~/.vectorworks-mcp/vw_runtime/`.
4. Syncs the dev Python environment in `mcp_server/` and installs a standalone **non-editable** runtime copy into `~/.vectorworks-mcp/server/` (outside macOS TCC-protected `~/Desktop`).
5. Runs `scripts/configure_clients.py --cleanup-legacy` (with automatic `.bak.<timestamp>` backups) to register `"vectorworks"` in **Antigravity**, **Claude Desktop**, and **Claude Code** and retire legacy `vwx-bridge` / `vwx-sync.vsm` (the file is moved to `~/.vectorworks-mcp/backups`; pass `KEEP_LEGACY=1` to keep legacy entries).
6. Runs `scripts/install_slash_commands.py` to install Studio Slash Commands for Claude Code and Antigravity.

Then **quit (`Cmd+Q`) and relaunch Vectorworks 2026** and verify live connectivity:

```bash
~/.vectorworks-mcp/server/.venv/bin/python ./scripts/smoke_test.py
```

---

## MCP Client Configuration Snippets

### Antigravity (`~/.gemini/config/mcp_config.json`), Claude Desktop (`~/Library/Application Support/Claude/claude_desktop_config.json`), Claude Code (`~/.claude.json`), or Cursor (`.cursor/mcp.json`)

*(Installed to `~/.vectorworks-mcp/server/` — outside macOS TCC-protected `~/Desktop` — so sandboxed clients like Claude Desktop can spawn it without permission errors. `scripts/configure_clients.py` expands `$HOME` automatically.)*

```json
{
  "mcpServers": {
    "vectorworks": {
      "command": "/Users/<YOUR_USERNAME>/.vectorworks-mcp/server/.venv/bin/vectorworks-mcp",
      "args": ["--transport", "stdio"],
      "env": {
        "VW_MCP_HOST": "127.0.0.1",
        "VW_MCP_PORT": "9878"
      }
    }
  }
}
```

### Streamable HTTP Mode (Remote / Web MCP Clients)

```bash
~/.vectorworks-mcp/server/.venv/bin/vectorworks-mcp \
  --transport streamable-http --host 127.0.0.1 --port 8765
```

Connect MCP HTTP clients to `http://127.0.0.1:8765/mcp`.

### Local Studio Control Panel (`--ui`)

```bash
# Launch the zero-CDN local Web Control Panel on http://127.0.0.1:8766 (auto-opens browser)
~/.vectorworks-mcp/server/.venv/bin/vectorworks-mcp --ui
# Or double-click in Finder:
#   scripts/Vectorworks Control Panel.command
```

### Dry-Run Install Previews

```bash
~/.vectorworks-mcp/server/.venv/bin/python ./scripts/configure_clients.py --dry-run --cleanup-legacy
~/.vectorworks-mcp/server/.venv/bin/python ./scripts/install_slash_commands.py --dry-run
```

---

## Tool Overview (127 MCP Tools)

| Category | Tools | Highlights |
|---|---|---|
| **Core, Visual & Auto-Update (16)** | `vw_ping`, `vw_host_info`, `vw_get_state`, `vw_run_python`, `vw_run_vectorscript`, `vw_do_menu`, `vw_undo`, `vw_redo`, `vw_set_tool`, `vw_capture_viewport`, `vw_set_view`, `vw_set_render_mode`, `vw_list_saved_views`, `vw_restore_saved_view`, `vw_set_viewport_auto_update`, `vw_get_viewport_auto_update` | Live PNG viewport capture (`ImageContent`), Python/VS execution, undo/redo (one step per tool call), view & render control, opt-in idle-safe viewport auto-update |
| **True-Geometry Drawing & BIM (17)** | `vw_draw_line`, `vw_draw_rectangle`, `vw_draw_circle`, `vw_draw_rounded_rectangle`, `vw_draw_oval`, `vw_draw_arc`, `vw_draw_polyline`, `vw_create_text`, `vw_create_locus`, `vw_draw_wall`, `vw_create_extrude`, `vw_create_3d_poly`, `vw_create_slab`, `vw_place_symbol`, `vw_draw_batch`, `vw_draw_dimensions`, `vw_clone_detail` | True circles/arcs/rrects/bezier/fillet polylines, rich text, strict annotation-space snapped dims (`h`/`v`/`a`/`chain`/`baseline`/`angular`/`radial`/`diameter`) |
| **Modify & Layers (17)** | `vw_select_objects`, `vw_move_objects`, `vw_rotate_objects`, `vw_scale_objects`, `vw_mirror_objects`, `vw_duplicate_objects`, `vw_delete_objects`, `vw_group_objects`, `vw_ungroup_objects`, `vw_set_class`, `vw_set_attributes`, `vw_set_record_field`, `vw_setup_layer`, `vw_show_layer`, `vw_move_layer_content`, `vw_move_in_regions`, `vw_copy_architecture` | Transforms, grouping, records, stacking-order-safe layer moves, regional sorting |
| **Inspection, Census & Statistics (15)** | `vw_list_layers`, `vw_list_classes`, `vw_list_symbols`, `vw_get_selection`, `vw_get_object_info`, `vw_inventory`, `vw_layer_census`, `vw_read_window`, `vw_find_labels`, `vw_find_texts`, `vw_count_symbols`, `vw_furniture_inventory`, `vw_list_records`, `vw_drawing_stats`, `vw_stats_history` | Fast read-only scene queries, spatial bbox window reads, NL-SfB furniture audits, 9-category architectural statistics with provenance & version deltas |
| **Arch, NL-SfB & Viewports (15)** | `vw_setup_class`, `vw_reclass`, `vw_reclass_map`, `vw_class_by_colour`, `vw_class_style`, `vw_class_usage`, `vw_class_style_audit`, `vw_color_scan`, `vw_text_census`, `vw_replace_text`, `vw_vp_list`, `vw_vp_source`, `vw_create_viewport`, `vw_update_viewports`, `vw_dim_style_diff` | Dry-run-safe NL-SfB reclassing, By-Class enforcement, rich viewports (view/render/auto-crop/smart placement) |
| **I/O & Libraries (7)** | `vw_list_library_symbols`, `vw_import_library_symbols`, `vw_measure_symbols`, `vw_import_dwg`, `vw_purge_import`, `vw_export_pdf`, `vw_save_document` | External `.vwx` libraries, DWG/DXF import & cleanup, silent PDF export & save |
| **Worksheets & Schedules (5)** | `vw_list_worksheets`, `vw_read_worksheet`, `vw_create_worksheet`, `vw_set_worksheet_cells`, `vw_create_schedule` | Read any worksheet as a table (database rows expanded per object, numbers as real values), create worksheets with formulas, and live database schedules (doors, windows, symbols, spaces) |
| **Spaces (3)** | `vw_list_spaces`, `vw_create_space`, `vw_set_space_fields` | List rooms with numeric areas (m²) and totals per layer, draw a Space from an outline, rename/renumber Spaces and set their fields |
| **Exports (3)** | `vw_export_dwg`, `vw_export_ifc`, `vw_export_3d` | DWG/DXF (all design layers, one sheet, or the selection), IFC with the drawing's IFC settings, STEP/SAT/IGES/STL, all without dialogs |
| **Drawing specs (3)** | `vw_spec_check`, `vw_spec_preview`, `vw_spec_apply` | Check a JSON drawing spec (refuses polylines or line runs that imitate circles, arcs and rectangles, unknown names, doors outside walls, floating dimensions), preview it as SVG, then draw it with native objects in one undo step (plus one per door/window) |
| **Doors & Windows (3)** | `vw_list_openings`, `vw_insert_opening`, `vw_set_opening_fields` | List doors/windows (also in walls) with numeric sizes, insert a Door/Window into a wall in one undo step, change sizes, IDs and fields |
| **Offline Planner & Standards (15)** | `vw_standards`, `vw_setup_standard_classes`, `vw_symbol_info`, `vw_set_symbol_size`, `vw_plan_list`, `vw_plan_create`, `vw_plan_add_door`, `vw_plan_add_rows`, `vw_plan_add_perimeter`, `vw_plan_add_table_cluster`, `vw_plan_remove_group`, `vw_plan_summary`, `vw_plan_check`, `vw_plan_apply`, `vw_plan_clear` | Pure-Python Minkowski circulation test-fit engine + one-click live apply via `draw_batch` |

### MCP Resources & Prompts
- **Resources (4)**: `vectorworks://state`, `vectorworks://layers`, `vectorworks://classes`, `vectorworks://host`
- **Prompts (6)**: `vw_clean_drawing`, `vw_create_viewport_sheet`, `vw_dim_viewport`, `vw_export_sheets`, `vw_nl_sfb_audit`, `vw_inspect_and_plan`

---

## Development & Testing

```bash
# Run MCP server unit & integration test suite
cd mcp_server
PATH="/opt/homebrew/bin:$PATH" uv run pytest -v

# Check plugin startup log when debugging inside Vectorworks 2026
tail -f ~/Library/Logs/VectorworksMCP.log
```

### Environment Variables
| Variable | Default | Purpose |
|---|---|---|
| `VW_MCP_HOST` | `127.0.0.1` | Host for TCP bridge connection |
| `VW_MCP_PORT` | `9878` | Port for both C++ plugin listener and Python client |
| `VW_MCP_TIMEOUT` | `30` | Default request timeout in seconds |
| `VW_MCP_RUNTIME_DIR` | `~/.vectorworks-mcp/vw_runtime` | Override path to embedded VW Python runtime |
| `VW_MCP_DATA_DIR` | `~/.vectorworks-mcp` | Directory for saved offline plans, standalone server, and symbol cache |
| `VW_MCP_UI_PORT` | `8766` | Port for the local `--ui` Studio Control Panel (bound strictly to `127.0.0.1`) |

---

## Development

- **Tests**: `cd mcp_server && uv run pytest`. GitHub Actions runs them on Python 3.10–3.13 for every push and pull request ([.github/workflows/ci.yml](.github/workflows/ci.yml)). It also checks that `vw_runtime/` still compiles on Python 3.9, which is what Vectorworks embeds.
- **Version numbers**: the single source is `__version__` in `mcp_server/src/vectorworks_mcp/__init__.py`. The plugin (`Info.plist`, `JsonProtocol.h`), the runtime and the docs hold copies. Change them all at once with:

  ```bash
  python3 scripts/bump_version.py 3.2.1
  ```

  `python3 scripts/bump_version.py --check` lists any copy that has drifted, and CI fails if one does.
