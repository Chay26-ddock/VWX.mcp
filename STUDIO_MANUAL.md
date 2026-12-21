# Vectorworks 2026 AI Bridge — Studio User Manual (v3.2)

A dummy-proof, day-to-day guide for architects, interior architects, and CAD managers using **Vectorworks 2026** (macOS) with **Antigravity**, **Claude Desktop**, or **Claude Code** via the native `VectorworksMCP.vwlibrary` bridge.

- **Private GitHub Repo**: `https://github.com/sbob-arch/vectorworks-mcp`
- **Latest Pre-Built Plugin Release**: `https://github.com/sbob-arch/vectorworks-mcp/releases/latest`

---

## 1. Teammate Installation (No Xcode / No SDK Needed)

Follow these exact steps on any Apple Silicon or Intel Mac with **Vectorworks 2026**.

### Prerequisites
1. **Vectorworks 2026** installed in `/Applications/Vectorworks 2026/`.
2. **GitHub access** to the private repo `https://github.com/sbob-arch/vectorworks-mcp`.
3. **`git`** (macOS will prompt to install Xcode Command Line Tools if missing) and **`uv`** (Python environment manager):
   ```bash
   # Install uv with Homebrew:
   brew install uv
   # Or without Homebrew:
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

### Step-by-Step Setup (Copy & Paste)

1. **Clone the repository** into a convenient folder (e.g. `~/Documents` or `~`):
   ```bash
   git clone https://github.com/sbob-arch/vectorworks-mcp.git && cd vectorworks-mcp
   ```

2. **Download the pre-built Universal plugin** (the `VectorworksMCP-…-macOS-universal.zip` file) from:
   `https://github.com/sbob-arch/vectorworks-mcp/releases/latest`

   The plugin version can be lower than the server version: releases that change only the Python parts don't come with a new plugin.

   Unzip it so `VectorworksMCP.vwlibrary` sits directly inside the `vectorworks-mcp` folder (right next to `scripts/`), then clear any macOS browser quarantine flag:
   ```bash
   xattr -dr com.apple.quarantine VectorworksMCP.vwlibrary
   ```

3. **Fully quit Vectorworks 2026 and Claude Desktop** using **`Cmd+Q`** (or right-click Dock icon -> **Quit**).
   > **Important on macOS**: Clicking the red close button (`X`) only closes a document window — Vectorworks stays running in the background and will **not** load the new plugin until you press `Cmd+Q`.

4. **Run the one-command studio installer**:
   ```bash
   SKIP_PLUGIN_BUILD=1 ./scripts/install.sh
   ```
   What this installs automatically:
   - **Native Vectorworks 2026 Plugin**: `~/Library/Application Support/Vectorworks/2026/Plug-ins/VectorworksMCP.vwlibrary` (Universal `arm64` + `x86_64`).
   - **Embedded VW Python 3.9 Runtime**: `~/.vectorworks-mcp/vw_runtime/` (110 commands, stdlib-only).
   - **Standalone MCP Server**: `~/.vectorworks-mcp/server/.venv/bin/vectorworks-mcp` (installed outside macOS TCC-protected `~/Desktop` so Claude Desktop never hits permission errors).
   - **AI Client Configs**: Registers `"vectorworks"` in **Antigravity**, **Claude Desktop**, and **Claude Code** (creating automatic `.bak.<timestamp>` backups) and retires legacy `vwx-sync.vsm` (moved to `~/.vectorworks-mcp/backups`) / `"vwx-bridge"` (pass `KEEP_LEGACY=1` to skip legacy cleanup).
   - **Studio Slash Commands & Skill**:
     - Claude Code: `/vw-clean-drawing`, `/vw-create-viewport`, `/vw-dim-viewport`, `/vw-export-sheets` (`~/.claude/commands/`)
     - Antigravity: `vw-workflows` skill (`~/.gemini/config/skills/vw-workflows/SKILL.md`)

5. **Reopen and verify**:
   - Launch **Vectorworks 2026** and open any `.vwx` document.
   - Reopen **Claude Desktop** / **Antigravity** / **Claude Code**.
   - Run the live smoke test from inside `vectorworks-mcp/`:
     ```bash
     ~/.vectorworks-mcp/server/.venv/bin/python ./scripts/smoke_test.py
     ```
   - Expected output: **`All 5/5 live smoke checks PASSED!`** (including real PNG viewport capture).

---

## 2. Staying Up to Date & Maintainer Workflow

### Getting Studio Updates (Teammates)
Whenever updates are pushed to `main`, run:
```bash
cd vectorworks-mcp
git pull
SKIP_PLUGIN_BUILD=1 ./scripts/install.sh
```
*(If a new GitHub Release includes an updated C++ `.vwlibrary`, download and unzip the new `VectorworksMCP.vwlibrary` into `vectorworks-mcp/`, clear quarantine with `xattr -dr com.apple.quarantine VectorworksMCP.vwlibrary`, then run `SKIP_PLUGIN_BUILD=1 ./scripts/install.sh`.)*

### When Do You Need to Restart?

| What Changed | Vectorworks 2026 Restart (`Cmd+Q`)? | AI Client Restart (Claude / Antigravity)? |
|---|---|---|
| `vw_runtime/` (Python drawing, dimensioning, viewport logic) | **No** (loaded on demand / reloadable live) | **No** |
| `mcp_server/` (MCP tools, schemas, prompts, planner) | **No** | **Yes** (relaunch Claude Desktop / restart MCP session) |
| `plugin/` (C++ `.vwlibrary` release update) | **Yes** (`Cmd+Q` + relaunch VW 2026) | **No** |
| `scripts/install_slash_commands.py` (slash commands / skill) | **No** | **Yes** (start a new chat / session) |

### Maintainer: Building from Source (Xcode + Vectorworks 2026 SDK)
On a developer Mac with Xcode and the Vectorworks 2026 SDK installed:
```bash
cd vectorworks-mcp
# Optional: set VW_SDK=/path/to/SDKVW/SDKLib if SDK is not at default path
./scripts/install.sh
```

### Maintainer: Publishing a New Studio Release
1. Build and verify a portable Universal (`arm64` + `x86_64`) plugin bundle (confirms 0 hardcoded user paths and `runtime_dir.txt == ~/.vectorworks-mcp/vw_runtime`):
   ```bash
   make -C plugin clean && make -C plugin UNIVERSAL=1 verify
   ```
2. Package the zip archive into gitignored `dist/`:
   ```bash
   mkdir -p dist
   ditto -c -k --sequesterRsrc --keepParent \
     plugin/build/VectorworksMCP.vwlibrary \
     dist/VectorworksMCP-3.x.y-macOS-universal.zip
   shasum -a 256 dist/VectorworksMCP-3.x.y-macOS-universal.zip
   ```
3. Commit and push source changes to `main`, then publish the GitHub Release with the zip attached:
   ```bash
   gh release create v3.x.y dist/VectorworksMCP-3.x.y-macOS-universal.zip \
     --title "Vectorworks AI Bridge v3.x.y" \
     --notes "Summary of changes + SHA-256 checksum"
   ```

---

## 3. Vectorworks Studio Control Panel (1-Click Local UI & Claude Artifact)

Prefer buttons instead of typing prompts? Two Control Panels are included:

### Option A — Live Local Web Control Panel (Architectural Studio Light UI)
Opens a calm, daylight-friendly architectural studio dashboard in your browser on `http://127.0.0.1:8766` (100% local, zero external CDN dependencies) connected directly to Vectorworks 2026:
- **Double-click in Finder**: `scripts/Vectorworks Control Panel.command`
- **Or run from Terminal**:
  ```bash
  ~/.vectorworks-mcp/server/.venv/bin/vectorworks-mcp --ui
  ```
Organized into **7 left-sidebar views**:
1. **Statistics (Default Landing View)**:
   - Switch area measurement standards (`NEN 2580 | BOMA | IPMS`), enter optional `Planned FTE` or `GFA Override`, click **Copy Note** (1-click studio Markdown summary), or click **Save Snapshot** to persist a version baseline in `~/.vectorworks-mcp/snapshots/`.
   - **6 Headline KPI Cards**: GFA/NUA & Efficiency Ratio, Total Seats & m²/Seat, Rooms by Type, FF&E Pieces / Unique & Complexity Ratio, Data Completeness %, and Version Delta vs last snapshot.
   - **Inline SVG Charts**: Zero-dependency Donut Chart (`Area Split` / `2D vs 3D Split`) and Vertical Bar Chart (`FF&E by Category` / `Rooms by Type`).
   - **8-Tab Detail Switcher**: `1. Space & Area`, `2. Capacity`, `3. FF&E`, `4. Finishes & Walls`, `5. Lighting & MEP`, `6. Sustainability`, `7. Model Health`, `8. Version History` — every metric displays a confidence badge (`High`, `Med`, `Low`, `Needs Data`) and an expandable **Provenance** drawer (`Source`, `Method`, `Exclusions`, `Model Version`, `Timestamp`).
2. **Model Health (read-only)**: Click **Run check** to inspect the open drawing. You get an overall score and a traffic light per category (`Spatial & coordinates`, `Geometry hygiene`, `Walls & openings`, `Data & naming`, `File size & resources`), then the findings, most severe first, each with **Select** and **Zoom to** buttons that pick the objects in Vectorworks. Below them, **Schedule completeness** shows rooms, doors & glazing, walls, FF&E and lighting row by row, with missing fields marked. **Download report** saves an HTML report. Nothing in the drawing changes. The checks and required fields come from the studio profile: the default ships with the server; copy it to `~/.vectorworks-mcp/health-profile.json` and edit it to change thresholds, naming rules or schedule fields. Each run is kept in `~/.vectorworks-mcp/health/`, so the next run says what was fixed.
3. **Viewport & Camera + RFI Capture & Export**: Live PNG viewport preview, standard views, render modes, Fit to Objects, Update VPs + Capture, and **1-Click RFI Capture & Export** — enter an auto-incrementing RFI ID (`RFI-001` -> `RFI-002`...), title, note, and output folder (`~/Desktop/VW_RFIs`), optionally stamp a crisp architectural white footer strip with metadata & wrapped note onto the PNG via browser `<canvas>`, and save both `.png` and a companion `.md` RFI note.
4. **Publish Sheets**: Batch-export multiple sheet layers to PDF with checkboxes (`Select All` / `Clear`), output folder (`~/Desktop/VW_Exports`), filename mode (`{sheet}.pdf` or `{doc}_{sheet}.pdf`), automatic viewport updates, and per-sheet PDF size status.
5. **Clean Drawing (D/DOCK)**: Scans all non-D/DOCK classes in the file, suggests D/DOCK NL-SfB targets with confidence badges and editable dropdowns, creates missing D/DOCK standard classes, previews with `dry_run=True`, and applies in a single Undo step (always protecting `00 Existing Situation`).
6. **Viewports & Auto-Update**: Create Sheet-Layer Viewports + Opt-In Viewport Auto-Update with a coral interval slider (`15s..300s`) and live tick stats.
7. **Audits & Console**: Read-only Layer/Class/By-Class/Color/Text/Viewport audits, Quick Python Console, and live Activity Log.

### Option B — Claude Desktop Interactive Artifact (`CONTROL_PANEL_PROMPT.md`)
If you prefer working entirely inside **Claude Desktop**, attach `CONTROL_PANEL_PROMPT.md` to a chat and ask:
> *"Build the Vectorworks Control Panel artifact from CONTROL_PANEL_PROMPT.md"*

Claude builds an interactive React Artifact prompt-builder for all 6 studio workflows (copy the generated prompt into chat to run it via MCP).

---

## 4. Studio Slash Commands & MCP Prompts

| Command / Prompt | When to Use | What the AI Does |
|---|---|---|
| `/vw-clean-drawing` (`vw_clean_drawing`) | Imported DWG or messy file needs NL-SfB cleanup | Audits layers, classes, By-Class overrides, pen colours, and text; previews `dry_run=True` mappings; applies only after your approval |
| `/vw-create-viewport` (`vw_create_viewport_sheet`) | Setting up a new plan, elevation, or 3D iso viewport on a sheet | Sets view, render mode(s), scale, drawing number/title, layer/class visibility, auto-crop, and non-overlapping sheet placement; visually verifies via screenshot |
| `/vw-dim-viewport` (`vw_dim_viewport`) | Dimensioning a sheet viewport | Reads visible geometry in the viewport crop and places snapped linear, chain, baseline, angular, or radial/diameter dimensions strictly inside the **viewport annotation group** |
| `/vw-export-sheets` (`vw_export_sheets`) | Issuing a PDF set | Updates all out-of-date viewports, spot-checks sheets visually, exports PDFs, and verifies non-zero file output |
| `vw_nl_sfb_audit` | Quick read-only CAD compliance check | Compares document classes and attributes against NL-SfB Table 1 standards |
| `vw_inspect_and_plan` | Room test-fit & furniture planning | Measures symbols, runs offline Minkowski circulation test-fits, and applies in a single Undo step |

---

## 5. Practical Prompting Cheat Sheet

Copy, paste, and adapt these directly in **Claude Desktop**, **Antigravity**, or **Claude Code**:

| Daily Studio Task | Example Prompt |
|---|---|
| **Quick file orientation** | `"Inspect the open Vectorworks file: list all layers, sheet viewports, and summarize classes and symbols."` |
| **Drawing Statistics & Snapshot** | `"Run vw_drawing_stats under NEN 2580 with planned_fte=60, save a snapshot labeled 'SD Baseline', and show me the headline KPIs and model health flags."` |
| **Visual check (2D or 3D)** | `"Switch to Right Isometric shaded view, fit to objects, and capture a screenshot of the viewport."` |
| **Clean imported DWG** | `"/vw-clean-drawing — audit this file against NL-SfB Table 1 and show me a dry-run reclass plan first."` |
| **Create a sheet viewport** | `"/vw-create-viewport on sheet A-101 at 1:50, Top/Plan wireframe, showing layer '00 Furniture Plan', auto-cropped, titled 'Ground Floor Furniture Plan', Drawing #1."` |
| **Dimension a viewport** | `"/vw-dim-viewport on sheet A-101 viewport 1 — add an exterior chain dimension along the top wall and overall width/depth dimensions, snapped to wall geometry."` |
| **Draw true geometry** | `"On layer '00 Furniture Plan', draw a 1600x800 rounded-corner desk (rx=60mm) and a Ø1200mm round meeting table at (4000, 3000)."` |
| **Plate / worktop with cut-outs** | `"On layer '00 Details', draw a 600x400 steel plate with four Ø18 bolt holes 40mm in from each corner as ONE shape (vw_shape_op subtract), hatched 'Steel'."` |
| **Section with hatches & hidden lines** | `"Draw a 300mm concrete wall section hatched 'Concrete', 100mm insulation hatched 'Insulation', and the hidden foundation edge with line type 'ISO-02 Dashed'."` |
| **Room test-fit** | `"Measure symbols 'Desk_1600x800' and 'Chair_Task', create a test-fit for the selected room polygon with a 900mm door at (4000, 0), pack paired workstation rows, check 900mm circulation + 1500mm turning circle, and apply on '00 Furniture Plan'."` |
| **Enable viewport auto-update** | `"Enable viewport auto-update every 60 seconds for out-of-date viewports only."` |
| **Batch export PDFs** | `"/vw-export-sheets — update all viewports on sheets A-101 and A-102, spot-check them, and export to ~/Desktop/Issue_Set.pdf."` |

---

## 6. Core Studio Drafting Rules Built Into v3.1

### True Geometry Only (No Segmented Curves)
The bridge exposes dedicated native curve & shape primitives so drawings remain clean CAD geometry:
- **Circles**: `vw_draw_circle` (`cx`, `cy`, `radius`) -> true Vectorworks circle/oval
- **Rounded Rectangles**: `vw_draw_rounded_rectangle` (`rx`, `ry`, axis-aligned or rotated) -> true `RRect` / `RRectangleN`
- **Arcs**: `vw_draw_arc` supports both center-radius (`cx`, `cy`, `radius`, `start_angle`, `sweep_angle`) and bounding-box modes
- **Mixed-Vertex Polylines**: `vw_draw_polyline` supports `corner`, `arc`, `bezier`, `cubic`, and `radius` vertices plus uniform `fillet_radius`
- **Rich Text**: `vw_create_text` supports `font`, `size`, `bold`, `italic`, `underline`, `h_align`, `v_align`, `spacing`, `wrap_width`, and `angle`

### Complex 2D: Combine Native Parts, Don't Trace (v3.11)
- **`vw_shape_op`**: `union` (Add Surface), `subtract` (Clip Surface; a cutter fully inside makes a hole), `intersect` (Intersect Surface) and `offset` (`distance`, + outward). Draw the simple native parts first, then combine them into one exact outline — arcs stay arcs.
- **Hatches** (`hatch`) on any closed shape, **line types** (`line_type`, e.g. hidden or centre lines) and **arrowheads** (`start_marker` / `end_marker`) on every drawing tool, in `vw_draw_batch` items and in drawing specs. Names come from the open drawing.
- **Rotated rectangles and ovals** (`angle`).
- **Drawing specs** get a `region` element for the same operations, and `vw_spec_check` refuses hatches on open shapes, a hatch combined with a fill colour, unknown line types and region operands that are open, missing, out of order or used twice.
- **`by_class`** now keeps the attributes you give explicitly (e.g. a hatch) and makes everything else follow the class.

### Strict Annotation-Space Dimensioning & Anti-Floating Snapping
- `vw_draw_dimensions` **requires `viewport`** (name, UUID, or 0-based index) — it refuses to place dimensions on design layers.
- Supported dimension kinds: `h` (horizontal), `v` (vertical), `a` (aligned), `chain` (true VW Chain Dimension), `baseline` (stepped datum stack), `angular`, `radial`, and `diameter`.
- **Moved-viewport transform & crisp regeneration**: Design-layer geometry is mapped cleanly into moved/rotated viewport annotation space (`ov1024`/`ov1025`/`ov1026` + `VP_CACHE`), and every created dimension sets `ovDimTextPosCalculated = True` and calls `vs.ResetObject()` + `vs.ResetBBox()` so text, witness lines, and ticks always render properly at sheet scale.
- **Zero floating dimensions**: `require_geometry=True` (default) verifies every witness point against visible geometry inside the viewport crop (or resolves exact `snap` / `snap_from` / `snap_to` UUID anchors). Any floating coordinate is rejected with nearest snap candidates.

### Opt-In Viewport Auto-Update Interval Engine
Sheet viewports often go out of date (red candy-cane border) while you edit design layers. You can optionally enable idle-safe automatic updates:
- **Enable**: `vw_set_viewport_auto_update(enabled=True, interval_sec=60, only_out_of_date=True)`
- **Check status**: `vw_get_viewport_auto_update()` shows total ticks, updated viewport names, and any skipped ticks.
- **Disable**: `vw_set_viewport_auto_update(enabled=False)`.
- **Safety guarantees**: Disabled by default. Never fires during modal dialogs, mouse drags, or active undo transactions; updates directly via `ISDK::UpdateViewport` without creating Undo entries or changing your active layer or selection.

---

## 7. Safety Rails (Always Active)

1. **`00 Existing Situation` Protection**: Any write, draw, move, or delete targeting `00 Existing Situation` (regardless of spacing, hyphens, underscores, or capitalization — including when it is the active layer and `layer` is omitted) is blocked on both the MCP server and VW runtime sides.
2. **Single-Undo Batching**: Drawing, layout apply, reclassing, and dimensioning operations wrap in named Vectorworks undo events (`Cmd+Z` reverts an entire AI step cleanly).
3. **Dry-Run by Default**: `vw_reclass`, `vw_reclass_map`, `vw_class_by_colour`, `vw_class_style`, `vw_replace_text`, and `vw_move_in_regions` always preview first (`dry_run=True`).
4. **Confirm Gate**: Destructive `vw_purge_import` refuses unless `confirm=True` is explicitly passed.
5. **Protected Types**: Layers (`31`) and Symbol Definitions (`16`) can never be deleted by `vw_delete_objects` or `vw_purge_import`.

---

## 8. Dummy-Proof Troubleshooting

**Start here:** with Vectorworks open, run the smoke test. If it can't connect, it prints a diagnosis: which Vectorworks is running, whether the plugin is in the right folder, whether Vectorworks loaded it, and what to do.

| What you see | What it means |
|---|---|
| `~/Library/Logs/VectorworksMCP.log` does not exist | Vectorworks never loaded the plugin. Opening a drawing won't help. Vectorworks 2026 switches off plug-ins from unknown developers by default, and shows a warning at launch. Enable **VectorworksMCP** there or under **Tools → Plug-ins → Plug-in Manager**, then quit with `Cmd+Q` and reopen. |
| The log exists and ends with `kVCOMRegisterInterfaces` | The plugin is loaded but not listening yet. Open a drawing. |
| The log ends with `listening on 127.0.0.1:9878` | The plugin is running. |

**Tested with:** Vectorworks 2026 Update 4 (Build 858309). Later 2026 updates have not been tested yet. The plugin does not work in Vectorworks 2027.

| Symptom | Likely Cause & Exact Fix |
|---|---|
| `Connection refused at 127.0.0.1:9878` | **1.** Closing a Vectorworks window (`X`) does **not** quit macOS apps — press **`Cmd+Q`** in Vectorworks 2026 and relaunch it.<br>**2.** Check `~/Library/Logs/VectorworksMCP.log` to confirm `BridgeServer listening on 127.0.0.1:9878`.<br>**3.** If macOS blocked the downloaded plugin, run:<br>`xattr -dr com.apple.quarantine ~/Library/Application\ Support/Vectorworks/2026/Plug-ins/VectorworksMCP.vwlibrary`<br>then `Cmd+Q` and relaunch Vectorworks 2026. |
| `"Do I still need to press vwx-sync?"` | **No!** v3.1 runs live over native C++ TCP — `vwx-sync` is completely retired and automatically cleaned up by `./scripts/install.sh`. |
| `error.code == "busy"` | A modal dialog (Preferences, Save As, Edit Symbol, etc.) is open or a mouse drag is active in Vectorworks. Close the dialog and retry. |
| Claude Desktop shows `Operation not permitted` on `~/Desktop` | Re-run `SKIP_PLUGIN_BUILD=1 ./scripts/install.sh` so Claude Desktop points to `~/.vectorworks-mcp/server/.venv/bin/vectorworks-mcp` (outside `~/Desktop`), then `Cmd+Q` and reopen Claude Desktop. |
| `uv: command not found` | Install `uv` via `brew install uv` (or `curl -LsSf https://astral.sh/uv/install.sh \| sh`), open a new terminal, and re-run `./scripts/install.sh`. |
| Viewport capture looks stale | Pass `update_viewports=True` to `vw_capture_viewport`, run `vw_update_viewports`, or enable `vw_set_viewport_auto_update`. |
| Want to undo an AI change | Press **`Cmd+Z`** in Vectorworks — every mutating tool call is wrapped in a single named Undo event. |
