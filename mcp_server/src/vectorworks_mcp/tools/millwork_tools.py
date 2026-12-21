"""Architectural Millwork & Joinery Section MCP tools (3 tools).

Replaces naive perimeter-offset "hollow box" millwork sections with real,
constructible joinery geometry on canonical D/DOCK detail classes:
  - `vw_inspect_millwork_3d`: read true W x D x H, sub-components & cut slices of a 3D millwork object.
  - `vw_draw_millwork_section`: draw accurate 2D Plan Section, Vertical Section, Front Elevation, or
    aligned Full Package with discrete butt-jointed panels, door/drawer reveals, recessed plinth +
    X-crossed timber framing battens, overhanging worktops, recessed shelves, dims & callouts.
  - `vw_section_from_3d`: convert a selected/UUID 3D millwork object into accurate 2D sections
    (slicing real 3D sub-components for detailed 3D assemblies, or populating constructible joinery
    inside the exact envelope of a conceptual 3D mass).
"""

from __future__ import annotations

from typing import Any

from ..standards import guard_reserved_layers
from . import safe_command


def register(mcp: Any) -> dict[str, Any]:
    tools: dict[str, Any] = {}

    def tool(fn: Any) -> Any:
        mcp.tool()(fn)
        tools[fn.__name__] = fn
        return fn

    @tool
    def vw_inspect_millwork_3d(
        uuid: str | None = None,
        name: str | None = None,
        layer: str | None = None,
        cut_z_mm: float | None = None,
        cut_x_mm: float | None = None,
        timeout_ms: int = 20000,
    ) -> dict[str, Any]:
        """Inspect a 3D millwork object, group, symbol, or Cabinet PIO in Vectorworks.
        Omit uuid and name to inspect the currently selected object.
        Returns exact W x D x H in mm, sub-component breakdown, classification
        ('detailed_3d', 'parametric_pio', or 'conceptual_mass'), inferred typology,
        and optional CUT vs. BEYOND slice counts at `cut_z_mm` / `cut_x_mm`.
        Always call this before drafting a bespoke millwork section from a 3D model."""
        return safe_command(
            "inspect_millwork_3d",
            {
                "uuid": uuid,
                "name": name,
                "layer": layer,
                "cut_z_mm": cut_z_mm,
                "cut_x_mm": cut_x_mm,
            },
            wrap_undo=False,
            timeout_ms=timeout_ms,
        )

    @tool
    def vw_draw_millwork_section(
        typology: str = "base_cabinet",
        width_mm: float | None = None,
        depth_mm: float | None = None,
        height_mm: float | None = None,
        views: list[str] | str = "full_package",
        bays: list[dict[str, Any]] | None = None,
        spec: dict[str, Any] | None = None,
        cut_z_mm: float | None = None,
        layer: str | None = None,
        origin_x: float = 0.0,
        origin_y: float = 0.0,
        name_prefix: str | None = None,
        dry_run: bool = False,
        timeout_ms: int = 45000,
    ) -> dict[str, Any]:
        """Draw accurate, buildable architectural 2D Millwork/Joinery drawings in ONE undo step.
        NEVER uses concentric perimeter offsets — every panel (gables, internal dividers, rebated
        rear back, doors/drawers with 2-3 mm reveals, recessed plinth + X-crossed timber framing
        battens, overhanging worktop, recessed shelves, scribe filler, dashed door swings) is drawn
        as discrete, accurately dimensioned geometry on canonical D/DOCK `06 DETAILS-*` & `72 MILLWORK-*`
        classes with proper Cut (0.35 mm) vs. Beyond (0.13 mm) lineweights.

        typology: 'base_cabinet', 'tall_cabinet', 'shelving_credenza', 'banquette', or 'reception_desk'.
        views: 'full_package' (aligned Plan Section + Front Elevation + Vertical Section) or a list of
               any of ['plan_section', 'front_elevation', 'vertical_section'].
        bays: optional list of bay dicts, e.g. [{'type':'drawers','width':600,'drawer_count':3},
              {'type':'door','width':600,'hinge':'left'}, {'type':'double_door','width':1000},
              {'type':'open_shelves','width':800,'shelves':4}, {'type':'appliance','width':600}].
        spec: optional construction overrides in mm (board_thick=18, back_thick=9, back_recess=10,
              door_thick=18, door_overlay='overlay'|'inset', reveal_gap=3, plinth_h=100,
              plinth_recess=50, countertop_thick=30, countertop_overhang=20, shelf_thick=22,
              shelf_setback=25, scribe_w=15, end_pilaster_w=0, led_channel=True, include_table=False,
              hatch_cut=None, include_dims=True, include_callouts=True).
        dry_run: True returns the full panel manifest & exact coordinates without mutating the drawing."""
        refusal = guard_reserved_layers(layer)
        if refusal:
            return refusal
        return safe_command(
            "draw_millwork_section",
            {
                "typology": typology,
                "width_mm": width_mm,
                "depth_mm": depth_mm,
                "height_mm": height_mm,
                "views": views,
                "bays": bays,
                "spec": spec,
                "cut_z_mm": cut_z_mm,
                "layer": layer,
                "origin_x": origin_x,
                "origin_y": origin_y,
                "name_prefix": name_prefix,
                "dry_run": dry_run,
            },
            undo_name=f"Draw Millwork Section ({typology})",
            wrap_undo=not dry_run,
            timeout_ms=timeout_ms,
        )

    @tool
    def vw_section_from_3d(
        uuid: str | None = None,
        name: str | None = None,
        source_layer: str | None = None,
        target_layer: str | None = None,
        mode: str = "auto",
        typology: str | None = None,
        views: list[str] | str | None = None,
        bays: list[dict[str, Any]] | None = None,
        spec: dict[str, Any] | None = None,
        cut_z_mm: float | None = None,
        cut_x_mm: float | None = None,
        origin_x: float | None = None,
        origin_y: float | None = None,
        name_prefix: str | None = None,
        dry_run: bool = False,
        timeout_ms: int = 45000,
    ) -> dict[str, Any]:
        """Convert a selected/UUID 3D millwork object in Vectorworks into accurate 2D sections in ONE undo step.
        NEVER fakes thickness by offsetting the 3D outer perimeter.
        - mode='auto' (default): if the 3D object contains >= 3 distinct sub-panels ('detailed_3d'), slices
          those real 3D sub-components at `cut_z_mm` / `cut_x_mm` into CUT (`06 DETAILS-*`) vs. BEYOND
          (`72 MILLWORK-*`) geometry; if it is a conceptual 3D mass or Cabinet PIO, reads its exact
          W x D x H envelope and generates constructible architectural joinery inside those exact bounds.
        - mode='slice_3d': force real 3D sub-component slicing.
        - mode='parametric': force constructible parametric joinery inside the measured 3D envelope.
        Defaults to placing the 2D sections neatly beside the source object unless origin_x/origin_y are given."""
        refusal = guard_reserved_layers(target_layer)
        if refusal:
            return refusal
        return safe_command(
            "section_from_3d",
            {
                "uuid": uuid,
                "name": name,
                "source_layer": source_layer,
                "target_layer": target_layer,
                "mode": mode,
                "typology": typology,
                "views": views,
                "bays": bays,
                "spec": spec,
                "cut_z_mm": cut_z_mm,
                "cut_x_mm": cut_x_mm,
                "origin_x": origin_x,
                "origin_y": origin_y,
                "name_prefix": name_prefix,
                "dry_run": dry_run,
            },
            undo_name="Section Millwork from 3D",
            wrap_undo=not dry_run,
            timeout_ms=timeout_ms,
        )

    return tools
