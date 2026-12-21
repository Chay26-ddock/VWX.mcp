# Vectorworks 2026 Studio Control Panel — Claude Artifact Blueprint

> **Tip — Want 1-Click Direct Live Execution (No Copy-Pasting into Chat)?**
> Claude Artifacts run inside a browser sandbox and cannot open local TCP sockets directly, so the Artifact below generates ready-to-paste prompts for Claude Desktop.
> For **direct 1-click live execution** (with live PNG viewport previews, instant camera buttons, viewport creation, auto-update toggle, and PDF export), launch the built-in local Control Panel instead:
> - Double-click `scripts/Vectorworks Control Panel.command`, **or**
> - Run `~/.vectorworks-mcp/server/.venv/bin/vectorworks-mcp --ui` (opens `http://127.0.0.1:8766`).

---

## How to Use This File in Claude Desktop

1. Attach this file (`CONTROL_PANEL_PROMPT.md`) or paste its contents into a Claude Desktop chat with the `vectorworks` MCP server enabled.
2. Ask Claude:
   > **"Build the Vectorworks Control Panel artifact from CONTROL_PANEL_PROMPT.md"**
3. Use the interactive Artifact sidebar to configure a task, click **Copy Prompt**, and paste it into the chat so Claude executes the exact `vectorworks` MCP tools live in Vectorworks 2026.

---

## Artifact Specification (for Claude)

Build a single-file interactive **React** Artifact (`VectorworksControlPanel.jsx`) styled with Tailwind CSS in a crisp **light architectural studio** palette (warm gray canvas `#F6F6F4`, sidebar `#F9F9F8`, pure white cards `#FFFFFF` with `1px solid #EAEAE7`, near-black primary CTAs `#18181B`, warm coral-orange accent `#E85D44` for toggles/sliders/highlights, and tabular monospace figures).

### Layout & Navigation
- **Header**: Title `"Vectorworks 2026 Studio Control Panel"`, badge `"v3.1 Prompt Builder"`, and a compact banner reminding the user: *"Paste the generated prompt into chat for Claude to run via the live `vectorworks` MCP server — or run `vectorworks-mcp --ui` for 1-click direct control."*
- **Left Tab Bar (8 Studio Workflows)** + **Right Workspace** (structured controls on top + live **Generated Prompt Preview** box with a **Copy Prompt** button + `"Copied!"` confirmation badge at the bottom).

### The 8 Required Workflow Tabs

0. **Drawing Statistics & Snapshots (`vw_drawing_stats` / `vw_stats_history`)**
   - Controls:
     - Area Standard segmented selector (`NEN 2580`, `BOMA`, `IPMS`)
     - Optional `Planned FTE` & `Gross Area Override (m²)` numeric inputs
     - Toggle: `Save Version Snapshot` + optional `Snapshot Label` input (e.g. `SD Baseline`)
     - Focus checkboxes: `Headline KPIs`, `Space & Area`, `Capacity & Density`, `FF&E & Cost`, `Finishes/Walls/Openings`, `Lighting & MEP`, `Sustainability/EPD`, `Model Health`, `Version Delta History`
   - Generated prompt instructs Claude to call `vw_drawing_stats(area_standard=..., planned_fte=..., gross_area_override=..., save_snapshot=..., snapshot_label=...)` (and optionally `vw_stats_history`), summarize the headline KPIs with confidence/provenance notes, and report any model health or room-completeness flags.

1. **Clean Drawing — D/DOCK Class Mapper (`/vw-clean-drawing`)**
   - Controls:
     - Optional Target Layer input (placeholder: `All non-reserved layers`)
     - Checkboxes: `Scan Non-D/DOCK Classes & Suggest NL-SfB Mapping`, `Create Missing D/DOCK Standard Classes`, `Enforce By-Class Attributes After Reclassing`, `Pen Color Scan`, `Text Census`
     - Radio/Toggle: `Dry-Run Preview First (Recommended)` (default ON) vs `Apply After Review`
   - Generated prompt instructs Claude to call `vw_host_info`, `vw_standards(topic="classes")`, `vw_class_usage` (mapping non-D/DOCK classes to D/DOCK NL-SfB Table 1 targets), optional `vw_layer_census`/`vw_class_style_audit`/`vw_color_scan`/`vw_text_census`, preview bulk edits with `dry_run=True` (`vw_reclass` / `vw_class_style`), wait for user approval before `dry_run=False`, and **never touch `00 Existing Situation`**.

2. **Create Viewport (`/vw-create-viewport`)**
   - Controls:
     - Sheet Layer input (e.g. `A-101 Plan`)
     - Drawing Number & Drawing Title inputs
     - Scale selector (`1:5`, `1:10`, `1:20`, `1:25`, `1:50`, `1:100`, `1:200`)
     - View selector (`top_plan`, `top`, `front`, `back`, `left`, `right`, `right_iso`, `left_iso`)
     - Background Render Mode (`wireframe`, `shaded`, `hidden_line`, `dashed_hidden_line`) & Foreground Render Mode (`none`, `hidden_line`, `dashed_hidden_line`, `wireframe`)
     - Visible Design Layers text input (comma-separated, optional)
     - Checkboxes: `Auto-crop to visible geometry` (default ON), `Show crop border` (default OFF), `Black & White only` (default OFF)
   - Generated prompt instructs Claude to call `vw_create_viewport` with exact parameters (omitting `center` for smart non-overlapping placement), then `vw_show_layer` + `vw_capture_viewport(fit_to_objects=True)`.

3. **Annotation Dimensions (`/vw-dim-viewport`)**
   - Controls:
     - Sheet Layer input & Viewport name/index input (both marked **required** — note strict annotation-space rule!)
     - Dimension Type selector: `Chain (Exterior/Interior)`, `Baseline (Datum Stack)`, `Linear (H/V/Aligned)`, `Angular`, `Radial / Diameter`
     - Snapping Mode toggle: `Strict Geometry Snapping (require_geometry=True, zero floating dims)` (default ON)
     - Optional Note / Tolerance (`snap_tolerance`, default `5.0`)
     - Free-text description of what elements to dimension (e.g. `"overall exterior walls and window openings along north facade"`)
   - Generated prompt instructs Claude to inspect geometry via `vw_vp_list` + `vw_vp_source`, place dimensions strictly inside the viewport annotation group via `vw_draw_dimensions(layer=..., viewport=..., require_geometry=True, ...)` using `snap`/`snap_from`/`snap_to` UUID anchors, and visually verify via `vw_capture_viewport`.

4. **Viewport Auto-Update**
   - Controls:
     - Action selector: `Enable Auto-Update`, `Disable Auto-Update`, `Check Status Only`, `Update All Viewports Now`
     - Interval selector (`15s`, `30s`, `60s`, `120s`, `300s`)
     - Optional Sheet Layer filter
     - Toggle: `Only update out-of-date viewports (ovViewportDirty)` (default ON)
     - Toggle: `Run an immediate update pass (run_now=True)`
   - Generated prompt maps directly to `vw_set_viewport_auto_update`, `vw_get_viewport_auto_update`, or `vw_update_viewports`.

5. **Multi-Sheet Publisher — Export Sheets to PDF (`/vw-export-sheets`)**
   - Controls:
     - Target Sheet Layer(s) multi-line / comma-separated selector (leave blank to pick up all `layer_type == "sheet"` layers)
     - Output Folder input (default `~/Desktop/VW_Exports`)
     - Filename pattern select: `{sheet}.pdf` or `{doc}_{sheet}.pdf`
     - Checkboxes: `Update all viewports before publishing` (default ON), `Visual spot-check via vw_capture_viewport` (default ON), `Save .vwx document after export` (default OFF)
   - Generated prompt instructs Claude to call `vw_list_layers(include_details=True)` to discover all sheet layers, `vw_update_viewports` per selected sheet, optional `vw_capture_viewport`, `vw_export_pdf` for each selected sheet into the output folder, and report per-sheet file sizes.

6. **True-Geometry Quick Draw**
   - Controls:
     - Primitive selector: `True Circle (vw_draw_circle)`, `Rounded Rectangle (vw_draw_rounded_rectangle)`, `Center-Radius Arc (vw_draw_arc)`, `Filleted / Curved Polyline (vw_draw_polyline)`, `Rich Text Annotation (vw_create_text)`
     - Dynamic dimension inputs matching the selected primitive (e.g. `cx, cy, radius`, or `width, height, rx, angle`, or `fillet_radius`, or `text, font, size, h_align`)
     - Target Layer & Class inputs (with inline warning badge: *"Never targets `00 Existing Situation`"*)
   - Generated prompt instructs Claude to draw using the exact true-geometry MCP tool (**never** approximating circles, arcs, or fillets with segmented polylines) and verify via `vw_capture_viewport`.

7. **RFI Capture & Note Export**
   - Controls:
     - RFI ID input (default `RFI-001`, auto-incrementable), optional Title / Subject, multiline RFI Note / Comment, Output Folder (`~/Desktop/VW_RFIs`), optional View & Render Mode selectors, and checkboxes for `Stamp architectural metadata & note strip onto PNG` and `Save companion Markdown note (.md)`.
   - Generated prompt instructs Claude to capture the active viewport via `vw_capture_viewport` (optionally setting view/render mode first) and record a structured RFI summary note matching the local Control Panel's `Capture & Save RFI` workflow.

### UX Polish Requirements
- Zero external API calls or broken dependencies; use standard React hooks (`useState`, `useMemo`) and Tailwind utility classes only.
- Live prompt preview updates immediately on every control change.
- Include a **Reset Defaults** button per tab and a **Copy Prompt** button with clipboard fallback.
