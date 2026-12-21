#!/usr/bin/env python3
"""Install Vectorworks 2026 Studio Slash Commands & Skills.

Targets:
  - claude-code : ~/.claude/commands/vw-{clean-drawing,create-viewport,dim-viewport,export-sheets}.md
  - antigravity : ~/.gemini/config/skills/vw-workflows/SKILL.md

Supports `--dry-run`, `--targets claude-code,antigravity`, and `--json`.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

CLAUDE_COMMANDS_DIR = Path.home() / ".claude" / "commands"
ANTIGRAVITY_SKILL_FILE = Path.home() / ".gemini" / "config" / "skills" / "vw-workflows" / "SKILL.md"

CLAUDE_COMMANDS: dict[str, str] = {
    "vw-clean-drawing.md": """---
description: Audit and clean a Vectorworks 2026 drawing (NL-SfB classes, By-Class graphics, colours, text) with dry-run preview first.
argument-hint: "[optional layer name or focus area]"
---

Perform a disciplined, dry-run-first CAD cleanup on the active Vectorworks 2026 document.
Focus scope (if provided): `$ARGUMENTS`

Follow this exact workflow:
1. **Orient (Read-Only)**:
   - Call `vw_host_info`, `vw_layer_census`, `vw_class_usage`, `vw_class_style_audit`, and `vw_color_scan`.
   - Call `vw_standards(topic="classes")` to reference the studio NL-SfB Table 1 standard.
   - If text cleanup is requested, also call `vw_text_census`.
2. **Analyze & Propose**:
   - Report non-standard classes, empty/duplicate classes, objects overriding By Class graphics, and coloured linework needing reclassing.
   - Never touch the reserved externally-referenced `00 Existing Situation` layer (any spelling variant).
3. **Dry-Run Preview**:
   - Preview all bulk mutations with `dry_run=True` (`vw_reclass`, `vw_reclass_map`, `vw_class_by_colour`, `vw_class_style`, `vw_replace_text`).
   - Present the exact counts and mapping table to the user and **wait for explicit approval** before executing with `dry_run=False`.
4. **Apply & Verify**:
   - Execute approved changes with `dry_run=False` (each runs in a single undo step).
   - Capture a quick confirmation view with `vw_capture_viewport` if visual changes occurred.
""",
    "vw-create-viewport.md": """---
description: Create a properly configured sheet-layer viewport in Vectorworks 2026 with view, render mode, title/number, auto-crop, and non-overlapping sheet placement.
argument-hint: "<sheet layer> [scale, view, render mode, or title]"
---

Create a publication-ready sheet-layer viewport in the active Vectorworks 2026 document.
User specification: `$ARGUMENTS`

Follow this exact workflow:
1. **Inspect Document & Sheet**:
   - Call `vw_list_layers(include_details=True)` and `vw_list_classes()` to confirm exact design layer and sheet layer names.
   - If the target sheet layer already exists, call `vw_vp_list(layer=<sheet_layer>)` to see existing viewports and drawing numbers.
2. **Create Viewport**:
   - Call `vw_create_viewport` with:
     - `sheet_layer` (never `00 Existing Situation`)
     - `scale` (e.g. `50` for 1:50, `20` for 1:20, `100` for 1:100)
     - `view` (`top_plan`, `front`, `left`, `right`, `back`, `right_iso`, etc.)
     - `render_mode` (`wireframe`, `shaded`, `hidden_line`, `dashed_hidden_line`) and optional `foreground_render_mode`
     - `drawing_number`, `drawing_title`, `visible_layers`, `visible_classes`
     - `auto_crop=True` (or explicit `crop_rect` / `auto_crop_uuids`), `crop_visible=False`
     - `crop_rect` is `[x1, y1, x2, y2]` in design-layer coordinates (converted to the sheet using the scale); pass `crop_space='sheet'` only for paper coordinates
     - All classes are shown by default; `visible_classes` limits them. Read `warnings` for an empty crop or empty viewport.
     - Omit `center` to use smart non-overlapping sheet placement unless exact sheet coordinates were requested.
3. **Visually Verify**:
   - Switch to the sheet layer (`vw_show_layer`) and call `vw_capture_viewport(fit_to_objects=True)` to inspect framing, crop, lineweights, and title placement.
""",
    "vw-dim-viewport.md": """---
description: Add snapped, annotation-space dimensions (linear, chain, baseline, angular, radial/diameter) to a Vectorworks 2026 sheet-layer viewport.
argument-hint: "<sheet layer> <viewport name or index> [what to dimension]"
---

Dimension a sheet-layer viewport in Vectorworks 2026 strictly inside its **annotation group** with geometry-snapped witness points.
Target: `$ARGUMENTS`

Rules & Workflow:
1. **Strict Annotation-Space Rule**:
   - NEVER place dimensions on a design layer. Always pass `viewport` to `vw_draw_dimensions`.
   - Keep `require_geometry=True` (default) so every witness point is verified against real visible geometry — zero floating dimensions.
2. **Inspect Viewport Geometry**:
   - Call `vw_vp_list(layer=<sheet_layer>)` to confirm the exact viewport name/UUID and scale.
   - Call `vw_vp_source(layer=<sheet_layer>, viewport=<viewport>)` to inspect visible design layers, crop bounds, and object UUIDs/vertices/circles.
3. **Place Dimensions Cleanly**:
   - Use `vw_draw_dimensions(layer=<sheet_layer>, viewport=<viewport>, dims=[...])`:
     - Prefer `snap` / `snap_from` / `snap_to` referencing exact object UUIDs & anchors (`top_left`, `top_right`, `bottom_left`, `bottom_right`, `center`, `p1`, `p2`, `vertex`).
     - Use `"kind": "chain"` for continuous wall/opening chains, `"kind": "baseline"` for stepped datum dimensions, `"kind": "angular"` for angles, and `"kind": "radial"` / `"diameter"` for true circles/arcs.
     - Offset dimension lanes cleanly outside the geometry so extension lines don't collide.
4. **Visually Verify**:
   - Call `vw_show_layer(layer=<sheet_layer>)` and `vw_capture_viewport(fit_to_objects=True)` to verify readability and zero overlapping dimension text.
""",
    "vw-export-sheets.md": """---
description: Update out-of-date viewports, visually spot-check sheets, and export PDF deliverables from Vectorworks 2026.
argument-hint: "[sheet layer(s) or output PDF path]"
---

Prepare and export publication PDF sheets from the active Vectorworks 2026 document.
Target / output path: `$ARGUMENTS`

Follow this exact workflow:
1. **Inventory Sheets & Viewports**:
   - Call `vw_list_layers(include_details=True)` and identify all `sheet` layers (or the requested subset).
   - Call `vw_vp_list(layer=<sheet>)` on each target sheet to check scales, titles, and viewport counts.
2. **Update Viewports**:
   - Call `vw_update_viewports(layer=<sheet>)` (or across all sheets) so no stale/out-of-date red-border viewports are exported.
3. **Visual Spot-Check**:
   - Call `vw_show_layer(layer=<sheet>)` and `vw_capture_viewport(fit_to_objects=True)` on key sheets to confirm crops, renders, annotations, and dimensions look clean.
4. **Export PDF & Save**:
   - Call `vw_export_pdf(path=<output.pdf>, layer=<sheet>)` (or `saved_views=[...]`).
   - Confirm file existence and non-zero `size_bytes`. Offer to call `vw_save_document()` if the user wants the updated viewport caches saved.
""",
}

ANTIGRAVITY_SKILL_MD = """---
name: vw-workflows
description: Vectorworks 2026 studio workflows for drawing cleanup (/vw-clean-drawing), sheet viewport creation (/vw-create-viewport), strict annotation-space viewport dimensioning (/vw-dim-viewport), and PDF sheet export (/vw-export-sheets).
---

# Vectorworks 2026 Studio Workflows

Use these standardized workflows when working with the `vectorworks` MCP server in Vectorworks 2026.

## Core Studio Rules (Always Enforce)
- **Never write to `00 Existing Situation`** (any spelling/spacing/hyphen variant).
- **True geometry only**: use `vw_draw_circle`, `vw_draw_rounded_rectangle`, `vw_draw_arc` (center-radius), and `vw_draw_polyline` with true `arc`/`bezier`/`cubic`/`radius` vertices or `fillet_radius` — never approximate circles, arcs, or fillets with segmented polylines.
- **Strict annotation-space dimensions**: ALWAYS pass `viewport` to `vw_draw_dimensions` with `require_geometry=True` and prefer `snap`/`snap_from`/`snap_to` UUID anchors so zero dimensions float in empty space.
- **Dry-run first** on bulk mutations (`vw_reclass`, `vw_reclass_map`, `vw_class_by_colour`, `vw_class_style`, `vw_replace_text`, `vw_move_in_regions`).
- **Visual verification**: call `vw_capture_viewport` after significant drawing, viewport, or dimensioning steps.

## Workflow 1: Clean Drawing (`/vw-clean-drawing`)
1. Run `vw_host_info`, `vw_layer_census`, `vw_class_usage`, `vw_class_style_audit`, `vw_color_scan`, and `vw_standards(topic="classes")`.
2. Preview cleanups with `dry_run=True` (`vw_reclass`, `vw_reclass_map`, `vw_class_by_colour`, `vw_class_style`, `vw_replace_text`).
3. Present exact change counts and wait for user approval before re-running with `dry_run=False`.

## Workflow 2: Create Viewport Sheet (`/vw-create-viewport`)
1. Inspect design & sheet layers via `vw_list_layers` and existing sheet viewports via `vw_vp_list`.
2. Call `vw_create_viewport` with explicit `sheet_layer`, `scale`, `view`, `render_mode`, `foreground_render_mode`, `drawing_number`, `drawing_title`, `visible_layers`, `auto_crop=True`, `crop_visible=False` (omit `center` for automatic non-overlapping placement).
3. Verify visually via `vw_show_layer` + `vw_capture_viewport`.

## Workflow 3: Dimension Viewport (`/vw-dim-viewport`)
1. Call `vw_vp_list` and `vw_vp_source` to get exact viewport scale, crop bounds, and visible geometry UUIDs/vertices.
2. Call `vw_draw_dimensions(layer=<sheet>, viewport=<vp>, require_geometry=True, dims=[...])` using `chain`, `baseline`, `angular`, `radial`, `diameter`, or `h`/`v`/`a` dims snapped to object UUIDs.
3. Verify readability with `vw_show_layer` + `vw_capture_viewport`.

## Workflow 4: Export Sheets (`/vw-export-sheets`)
1. List sheet layers (`vw_list_layers`) and verify viewports (`vw_vp_list`).
2. Update viewports (`vw_update_viewports`).
3. Spot-check via `vw_capture_viewport`, then export with `vw_export_pdf` and verify non-zero output size.
"""


def write_if_changed(path: Path, content: str, *, dry_run: bool = False) -> dict[str, Any]:
    existed = path.exists()
    existing = path.read_text(encoding="utf-8") if existed else None
    changed = existing != content
    if changed and not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.tmp")
        tmp.write_text(content, encoding="utf-8")
        tmp.replace(path)
    return {
        "path": str(path),
        "existed": existed,
        "changed": changed,
        "dry_run": dry_run,
    }


def install_all(
    *,
    targets: list[str],
    dry_run: bool = False,
    claude_commands_dir: Path = CLAUDE_COMMANDS_DIR,
    antigravity_skill_file: Path = ANTIGRAVITY_SKILL_FILE,
) -> dict[str, Any]:
    results: dict[str, Any] = {"dry_run": dry_run, "targets": {}}
    if "claude-code" in targets:
        files = []
        for filename, content in sorted(CLAUDE_COMMANDS.items()):
            files.append(write_if_changed(claude_commands_dir / filename, content, dry_run=dry_run))
        results["targets"]["claude-code"] = files
    if "antigravity" in targets:
        results["targets"]["antigravity"] = [
            write_if_changed(antigravity_skill_file, ANTIGRAVITY_SKILL_MD, dry_run=dry_run)
        ]
    return results


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Install Vectorworks 2026 studio slash commands for Claude Code and Antigravity."
    )
    parser.add_argument(
        "--targets",
        default="claude-code,antigravity",
        help="Comma-separated targets: claude-code,antigravity",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview files to install without writing to disk.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit machine-readable JSON output.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    valid = {"claude-code", "antigravity"}
    targets = [t.strip() for t in args.targets.split(",") if t.strip()]
    invalid = [t for t in targets if t not in valid]
    if invalid:
        print(f"Error: unknown target(s): {', '.join(invalid)}. Valid: claude-code, antigravity", file=sys.stderr)
        return 2

    res = install_all(targets=targets, dry_run=args.dry_run)
    if args.as_json:
        print(json.dumps(res, indent=2))
    else:
        prefix = "[DRY RUN] " if args.dry_run else ""
        for target, entries in res["targets"].items():
            print(f"{prefix}{target}:")
            for item in entries:
                status = "unchanged" if not item["changed"] else ("would write" if args.dry_run else "installed")
                print(f"  - {status}: {item['path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
