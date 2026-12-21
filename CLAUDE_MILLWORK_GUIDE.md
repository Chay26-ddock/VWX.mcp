# D/DOCK Millwork & Joinery Sectioning Guide (Instructions for Claude)

This guide defines how Claude (and any other MCP client connected to `vectorworks-mcp`) must generate **architecturally accurate millwork & joinery sections** in Vectorworks 2026 — and how to calibrate or extend the engine on live D/DOCK `.vwx` files.

---

## 1. Hard Drafting Rules (Never Violate)

1. **NEVER fake a section by offsetting a 3D outline.**
   - Do **not** take a 3D bounding box / viewport rectangle and run `vw_shape_op(op="offset")` with concentric hatch bands around the perimeter. That produces a hollow wall tube, not buildable millwork.
2. **Every panel is a discrete butt-jointed or mitered piece.**
   - Separate left/right gables (or boxed hollow pilasters `>= 40 mm` drawn as 4 discrete boards), internal vertical dividers stopping at the back panel, a rebated rear back panel (`9 mm` with `10 mm` rear scribing void), and separate front door/drawer leaf panels.
3. **Real construction tolerances & hardware clearances:**
   - Door/drawer reveal gap: **3 mm** (2–3 mm) between adjacent fronts and top/bottom reveals.
   - Overlay bumper standoff: **2 mm** between carcass front edge and back of door.
   - Recessed plinth / toe-kick: **100 mm H × 50 mm recess**, backed by **44 mm structural timber framing battens drawn with architectural `X` diagonals**.
   - Countertop / worktop: **30 mm** thick (`06 DETAILS-nautural stone` or `06 DETAILS-hardwood`) with **20 mm** front overhang past door faces.
   - Adjustable shelves: **22 mm** thick (`06 DETAILS-multiplex H`), set back **25 mm** from carcass front edge.
   - Drawer boxes: **13 mm** side runner clearance each side (Blum standard).
   - Ceiling/wall scribe filler: **15 mm** strip (`06 DETAILS-hardwood`) on tall/full-height units.
4. **Strict Cut vs. Beyond Graphic Hierarchy (Canonical D/DOCK Classes):**
   - **Cut boards (0.35 mm pen + material fill/hatch):**
     - `06 DETAILS-multiplex H` — horizontal cut panels (shelves, carcass bottom/top)
     - `06 DETAILS-multiplex V` — vertical cut panels (gables, dividers, back, doors/drawers, plinth face)
     - `06 DETAILS-hardwood` — solid timber cladding, capping, scribe strips, `X`-crossed framing battens
     - `06 DETAILS-nautural stone` — stone/laminate countertops *(exact D/DOCK class spelling)*
     - `06 DETAILS-steel` — concealed hinges, LED channels, cantilevered banquette table rails, pulls
     - `06 DETAILS-glass` — glazed cabinet doors
   - **Beyond / projection lines (0.13 mm pen, no fill):**
     - `72 MILLWORK-new furniture` — recessed shelf edges beyond cut, drawer boxes beyond, hinge swing triangles (dashed), countertop overhang projection (dashed)
   - **Dimensions & callouts:** `06 DETAILS-text & dimensions`
   - **Datum / section lines:** `00 BASIS-section lines`
5. **Never write to or delete on `00 Existing Situation`.**

---

## 2. Standard MCP Tool Workflow

### A. Starting from a 3D Millwork Object in Vectorworks
1. Inspect the selected (or UUID-referenced) 3D object first:
   ```json
   vw_inspect_millwork_3d(cut_z_mm=500, cut_x_mm=1200)
   ```
2. Check `classification` in the response:
   - `"detailed_3d"` — object has `>= 3` distinct 3D panel sub-components. Calling `vw_section_from_3d(mode="auto")` slices those **real 3D sub-components** into CUT vs. BEYOND geometry with dimensions.
   - `"conceptual_mass"` or `"parametric_pio"` — object is a conceptual massing block or Cabinet PIO. Calling `vw_section_from_3d(mode="auto")` reads its exact `W × D × H` envelope and builds accurate, constructible joinery inside those exact bounds.
3. Run a dry-run preview first if needed, then draw live in one undo step:
   ```json
   vw_section_from_3d(mode="auto", views="full_package", dry_run=false)
   ```
4. Visually inspect the result:
   ```json
   vw_capture_viewport(view="top_plan", fit_to_objects=true)
   ```

### B. Drawing a Parametric Millwork Package Directly
Supported typologies: `base_cabinet`, `tall_cabinet`, `shelving_credenza`, `banquette`, `reception_desk`.

Example (Office Millwork Shelving + Credenza with 4 bays):
```json
vw_draw_millwork_section(
  typology="shelving_credenza",
  width_mm=2400,
  depth_mm=550,
  height_mm=2700,
  views="full_package",
  bays=[
    {"type": "door", "width": 600, "hinge": "left"},
    {"type": "drawers", "width": 600, "drawer_count": 3},
    {"type": "drawers", "width": 600, "drawer_count": 3},
    {"type": "door", "width": 600, "hinge": "right"}
  ],
  spec={
    "board_thick": 18,
    "back_thick": 9,
    "door_thick": 18,
    "reveal_gap": 3,
    "plinth_h": 100,
    "plinth_recess": 50,
    "countertop_thick": 30,
    "countertop_overhang": 20,
    "upper_depth": 380,
    "upper_shelves": 4,
    "led_channel": true,
    "scribe_w": 15
  }
)
```

Example (Banquette Seating with Cantilevered Table):
```json
vw_draw_millwork_section(
  typology="banquette",
  width_mm=2200,
  depth_mm=620,
  height_mm=1000,
  views="full_package",
  spec={"seat_height": 450, "cushion_thick": 50, "backrest_angle_deg": 98, "include_table": true}
)
```

---

## 3. Calibration & Tuning Checklist for Live `.vwx` Testing

If Shane asks you to refine the millwork output against a live Vectorworks template:

1. **Runtime engine file:** `vw_runtime/millwork_engine.py` (auto-reloaded via `vw_runtime/cmd_draw.py` — **never** overwrite `~/.vectorworks-mcp/vw_runtime/dispatcher.py`).
2. **Syncing runtime changes to live Vectorworks:**
   ```bash
   cp vw_runtime/millwork_engine.py vw_runtime/cmd_draw.py ~/.vectorworks-mcp/vw_runtime/
   ```
   Then run any command with `_reload=True` (or restart Vectorworks) to pick up edits immediately.
3. **Common studio tweaks in `DEFAULT_SPEC` (`vw_runtime/millwork_engine.py`) and `MILLWORK_STANDARDS_MM` (`mcp_server/src/vectorworks_mcp/standards.py`):**
   - Switch `back_thick` between `9.0` (rebated) and `18.0` (full carcass back)
   - Switch `door_overlay` between `"overlay"` and `"inset"`
   - Pass `end_pilaster_w=50` or `80` for hollow wire-chase pilasters
   - Pass `hatch_cut="<Exact Hatch Resource Name>"` to apply a specific Vectorworks vector hatch to cut boards (when `06 DETAILS-*` classes already exist with hatches in the open `.vwx`, `by_class_if_exists=True` inherits them automatically!)
4. **Always run tests after any edit:**
   ```bash
   export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
   /Users/shane/Desktop/SDK/vectorworks-mcp/mcp_server/.venv/bin/pytest
   ```
   Keep `vw_runtime/*.py` Python 3.9.2 compatible and stdlib-only, and keep `web_ui_html.py` / `ui_parts/` zero-CDN and monochrome apart from the red `--accent`.
