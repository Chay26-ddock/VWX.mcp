"""2D/3D true-geometry drawing, rich text, BIM, symbol placement, batching, annotation-space dimensioning,
and detail-cloning tools, plus 2D shape operations (18 tools).

Drafting rule: NEVER approximate circles, arcs, or rounded corners with segmented polylines.
Always use `vw_draw_circle`, `vw_draw_rounded_rectangle`, `vw_draw_arc`, or `vw_draw_polyline`
with true `arc`/`bezier`/`cubic`/`radius` vertices or `fillet_radius`.
"""

from __future__ import annotations

from typing import Any

from ..standards import guard_reserved_layers
from . import safe_command


def _style_args(
    layer: str | None = None,
    class_name: str | None = None,
    name: str | None = None,
    fill_rgb: list[int] | None = None,
    no_fill: bool | None = None,
    pen_rgb: list[int] | None = None,
    line_weight: int | None = None,
    line_weight_mm: float | None = None,
    by_class: bool | None = None,
) -> dict[str, Any]:
    return {
        "layer": layer,
        "class": class_name,
        "name": name,
        "fill_rgb": fill_rgb,
        "no_fill": no_fill,
        "pen_rgb": pen_rgb,
        "line_weight": line_weight,
        "line_weight_mm": line_weight_mm,
        "by_class": by_class,
    }


def _extra_args(**kw: Any) -> dict[str, Any]:
    """Optional 2D attributes (hatch, line_type, markers, angle) without the ones left out."""
    return {k: v for k, v in kw.items() if v is not None}


def register(mcp: Any) -> dict[str, Any]:
    tools: dict[str, Any] = {}

    def tool(fn: Any) -> Any:
        mcp.tool()(fn)
        tools[fn.__name__] = fn
        return fn

    @tool
    def vw_draw_line(
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        layer: str | None = None,
        class_name: str | None = None,
        name: str | None = None,
        pen_rgb: list[int] | None = None,
        line_weight: int | None = None,
        line_weight_mm: float | None = None,
        by_class: bool | None = None,
        line_type: str | None = None,
        start_marker: bool | None = None,
        end_marker: bool | None = None,
        marker_size_mm: float | None = None,
    ) -> dict[str, Any]:
        """Draw a 2D line from (x1, y1) to (x2, y2) in document units.
        `line_type` takes a line type name from the drawing (e.g. a dashed hidden line or a centre
        line); `start_marker` / `end_marker` add the drawing's default arrowhead (leaders, callouts,
        level arrows), `marker_size_mm` sets its size on paper."""
        guard = guard_reserved_layers(layer)
        if guard:
            return guard
        return safe_command(
            "draw_line",
            {
                "x1": x1,
                "y1": y1,
                "x2": x2,
                "y2": y2,
                **_style_args(layer, class_name, name, None, None, pen_rgb, line_weight, line_weight_mm, by_class),
                **_extra_args(line_type=line_type, start_marker=start_marker, end_marker=end_marker, marker_size_mm=marker_size_mm),
            },
            undo_name="AI: Draw Line",
            wrap_undo=True,
        )

    @tool
    def vw_draw_rectangle(
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        layer: str | None = None,
        class_name: str | None = None,
        name: str | None = None,
        fill_rgb: list[int] | None = None,
        no_fill: bool | None = None,
        pen_rgb: list[int] | None = None,
        line_weight: int | None = None,
        line_weight_mm: float | None = None,
        by_class: bool | None = None,
        angle: float | None = None,
        hatch: str | None = None,
        line_type: str | None = None,
    ) -> dict[str, Any]:
        """Draw a true 2D rectangle between opposite corners (x1, y1) and (x2, y2); `angle` rotates
        it counter-clockwise about its centre (degrees). `hatch` fills it with a named hatch from the
        drawing (e.g. a concrete or insulation section hatch); `line_type` gives a named line type."""
        guard = guard_reserved_layers(layer)
        if guard:
            return guard
        return safe_command(
            "draw_rectangle",
            {
                "x1": x1,
                "y1": y1,
                "x2": x2,
                "y2": y2,
                **_style_args(layer, class_name, name, fill_rgb, no_fill, pen_rgb, line_weight, line_weight_mm, by_class),
                **_extra_args(hatch=hatch, line_type=line_type, angle=angle),
            },
            undo_name="AI: Draw Rectangle",
            wrap_undo=True,
        )

    @tool
    def vw_draw_circle(
        cx: float,
        cy: float,
        radius: float,
        layer: str | None = None,
        class_name: str | None = None,
        name: str | None = None,
        fill_rgb: list[int] | None = None,
        no_fill: bool | None = None,
        pen_rgb: list[int] | None = None,
        line_weight: int | None = None,
        line_weight_mm: float | None = None,
        by_class: bool | None = None,
        hatch: str | None = None,
        line_type: str | None = None,
    ) -> dict[str, Any]:
        """Draw a TRUE Vectorworks 2D circle centred at (cx, cy) with given radius in document units.
        NEVER approximate circles with segmented polylines — always use this tool (or vw_draw_oval)."""
        guard = guard_reserved_layers(layer)
        if guard:
            return guard
        if radius <= 0:
            return {"ok": False, "error": {"code": "invalid_params", "message": "radius must be > 0"}}
        return safe_command(
            "draw_circle",
            {
                "cx": cx,
                "cy": cy,
                "radius": radius,
                **_style_args(layer, class_name, name, fill_rgb, no_fill, pen_rgb, line_weight, line_weight_mm, by_class),
                **_extra_args(hatch=hatch, line_type=line_type),
            },
            undo_name="AI: Draw Circle",
            wrap_undo=True,
        )

    @tool
    def vw_draw_rounded_rectangle(
        rx: float,
        ry: float | None = None,
        x1: float | None = None,
        y1: float | None = None,
        x2: float | None = None,
        y2: float | None = None,
        cx: float | None = None,
        cy: float | None = None,
        width: float | None = None,
        height: float | None = None,
        angle: float | None = None,
        layer: str | None = None,
        class_name: str | None = None,
        name: str | None = None,
        fill_rgb: list[int] | None = None,
        no_fill: bool | None = None,
        pen_rgb: list[int] | None = None,
        line_weight: int | None = None,
        line_weight_mm: float | None = None,
        by_class: bool | None = None,
        hatch: str | None = None,
        line_type: str | None = None,
    ) -> dict[str, Any]:
        """Draw a TRUE Vectorworks rounded rectangle (RRect / RRectangleN) with corner radius `rx`
        (and optional `ry`, defaults to `rx`). Provide either bounding corners (x1, y1, x2, y2) OR
        centre/size/rotation (cx, cy, width, height, angle?).
        NEVER approximate rounded rectangles or filleted corners with segmented polylines."""
        guard = guard_reserved_layers(layer)
        if guard:
            return guard
        has_bbox = all(v is not None for v in (x1, y1, x2, y2))
        has_center = all(v is not None for v in (cx, cy, width, height))
        if not has_bbox and not has_center:
            return {
                "ok": False,
                "error": {
                    "code": "invalid_params",
                    "message": "Provide either (x1, y1, x2, y2) or (cx, cy, width, height).",
                },
            }
        return safe_command(
            "draw_rounded_rectangle",
            {
                "rx": rx,
                "ry": ry,
                "x1": x1,
                "y1": y1,
                "x2": x2,
                "y2": y2,
                "cx": cx,
                "cy": cy,
                "width": width,
                "height": height,
                "angle": angle,
                **_style_args(layer, class_name, name, fill_rgb, no_fill, pen_rgb, line_weight, line_weight_mm, by_class),
                **_extra_args(hatch=hatch, line_type=line_type),
            },
            undo_name="AI: Draw Rounded Rectangle",
            wrap_undo=True,
        )

    @tool
    def vw_draw_oval(
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        layer: str | None = None,
        class_name: str | None = None,
        name: str | None = None,
        fill_rgb: list[int] | None = None,
        no_fill: bool | None = None,
        pen_rgb: list[int] | None = None,
        line_weight: int | None = None,
        line_weight_mm: float | None = None,
        by_class: bool | None = None,
        angle: float | None = None,
        hatch: str | None = None,
        line_type: str | None = None,
    ) -> dict[str, Any]:
        """Draw a true Vectorworks oval/ellipse inscribed in the bounding box (x1, y1)-(x2, y2);
        `angle` rotates it about its centre. Supports `hatch` and `line_type`.
        NEVER approximate ovals or ellipses with segmented polylines."""
        guard = guard_reserved_layers(layer)
        if guard:
            return guard
        return safe_command(
            "draw_oval",
            {
                "x1": x1,
                "y1": y1,
                "x2": x2,
                "y2": y2,
                **_style_args(layer, class_name, name, fill_rgb, no_fill, pen_rgb, line_weight, line_weight_mm, by_class),
                **_extra_args(hatch=hatch, line_type=line_type, angle=angle),
            },
            undo_name="AI: Draw Oval",
            wrap_undo=True,
        )

    @tool
    def vw_draw_arc(
        start_angle: float,
        arc_angle: float | None = None,
        sweep_angle: float | None = None,
        cx: float | None = None,
        cy: float | None = None,
        radius: float | None = None,
        x1: float | None = None,
        y1: float | None = None,
        x2: float | None = None,
        y2: float | None = None,
        layer: str | None = None,
        class_name: str | None = None,
        name: str | None = None,
        pen_rgb: list[int] | None = None,
        line_weight: int | None = None,
        line_weight_mm: float | None = None,
        by_class: bool | None = None,
        line_type: str | None = None,
        start_marker: bool | None = None,
        end_marker: bool | None = None,
        marker_size_mm: float | None = None,
    ) -> dict[str, Any]:
        """Draw a TRUE Vectorworks circular/elliptical arc.
        Supports TWO modes:
          1. Center-radius (preferred for circular arcs & door swings): (cx, cy, radius, start_angle, sweep_angle/arc_angle)
          2. Bounding-box: (x1, y1, x2, y2, start_angle, arc_angle/sweep_angle)
        NEVER approximate arcs with segmented polylines."""
        guard = guard_reserved_layers(layer)
        if guard:
            return guard
        has_center = all(v is not None for v in (cx, cy, radius))
        has_bbox = all(v is not None for v in (x1, y1, x2, y2))
        if not has_center and not has_bbox:
            return {
                "ok": False,
                "error": {
                    "code": "invalid_params",
                    "message": "Provide either (cx, cy, radius) or (x1, y1, x2, y2).",
                },
            }
        if arc_angle is None and sweep_angle is None:
            return {
                "ok": False,
                "error": {"code": "invalid_params", "message": "Provide sweep_angle or arc_angle."},
            }
        return safe_command(
            "draw_arc",
            {
                "cx": cx,
                "cy": cy,
                "radius": radius,
                "x1": x1,
                "y1": y1,
                "x2": x2,
                "y2": y2,
                "start_angle": start_angle,
                "arc_angle": arc_angle,
                "sweep_angle": sweep_angle,
                **_style_args(layer, class_name, name, None, None, pen_rgb, line_weight, line_weight_mm, by_class),
                **_extra_args(line_type=line_type, start_marker=start_marker, end_marker=end_marker, marker_size_mm=marker_size_mm),
            },
            undo_name="AI: Draw Arc",
            wrap_undo=True,
        )

    @tool
    def vw_draw_polyline(
        points: list[Any],
        closed: bool = False,
        fillet_radius: float | None = None,
        layer: str | None = None,
        class_name: str | None = None,
        name: str | None = None,
        fill_rgb: list[int] | None = None,
        no_fill: bool | None = None,
        pen_rgb: list[int] | None = None,
        line_weight: int | None = None,
        line_weight_mm: float | None = None,
        by_class: bool | None = None,
        select: str | None = None,
        hatch: str | None = None,
        line_type: str | None = None,
        start_marker: bool | None = None,
        end_marker: bool | None = None,
        marker_size_mm: float | None = None,
    ) -> dict[str, Any]:
        """Draw a 2D polyline (closed=False) or polygon (closed=True) with TRUE curve vertex support.
        Each item in `points` may be `[x, y]` OR a rich vertex dict:
          {"x": float, "y": float, "type": "corner"|"arc"|"bezier"|"cubic"|"radius", "radius"?: float}.
        Pass `fillet_radius` to apply a true circular arc fillet to interior corner vertices.
        `hatch` fills a closed polygon with a named hatch; `line_type` and arrowheads
        (`start_marker`/`end_marker`) suit open leaders and section/elevation markers.
        NEVER approximate smooth curves or fillets with dense straight-line segments.
        For shapes with holes or cut-outs, draw the parts and combine them with `vw_shape_op`."""
        guard = guard_reserved_layers(layer)
        if guard:
            return guard
        return safe_command(
            "draw_polyline",
            {
                "points": points,
                "closed": closed,
                "fillet_radius": fillet_radius,
                "select": select,
                **_style_args(layer, class_name, name, fill_rgb, no_fill, pen_rgb, line_weight, line_weight_mm, by_class),
                **_extra_args(hatch=hatch, line_type=line_type, start_marker=start_marker, end_marker=end_marker, marker_size_mm=marker_size_mm),
            },
            undo_name="AI: Draw Polyline",
            wrap_undo=True,
        )

    @tool
    def vw_create_text(
        x: float,
        y: float,
        text: str,
        size: float | None = None,
        font: str | None = None,
        bold: bool | None = None,
        italic: bool | None = None,
        underline: bool | None = None,
        h_align: str | None = None,
        v_align: str | None = None,
        spacing: str | float | None = None,
        wrap_width: float | None = None,
        angle: float | None = None,
        layer: str | None = None,
        class_name: str | None = None,
        name: str | None = None,
    ) -> dict[str, Any]:
        """Create a rich text annotation at (x, y) with optional typography and layout controls:
        size (pt), font name, bold/italic/underline, h_align ('left'|'center'|'right'|'justify'),
        v_align ('top'|'top_baseline'|'center'|'bottom_baseline'|'bottom'),
        spacing ('single'|'1.5'|'double' or float leading), wrap_width (doc units), and angle (deg CCW)."""
        guard = guard_reserved_layers(layer)
        if guard:
            return guard
        return safe_command(
            "create_text",
            {
                "x": x,
                "y": y,
                "text": text,
                "size": size,
                "font": font,
                "bold": bold,
                "italic": italic,
                "underline": underline,
                "h_align": h_align,
                "v_align": v_align,
                "spacing": spacing,
                "wrap_width": wrap_width,
                "angle": angle,
                "layer": layer,
                "class": class_name,
                "name": name,
            },
            undo_name="AI: Create Text",
            wrap_undo=True,
        )

    @tool
    def vw_create_locus(
        x: float,
        y: float,
        z: float | None = None,
        layer: str | None = None,
        class_name: str | None = None,
        name: str | None = None,
    ) -> dict[str, Any]:
        """Create a 2D locus at (x, y), or a 3D locus when z is provided."""
        guard = guard_reserved_layers(layer)
        if guard:
            return guard
        return safe_command(
            "create_locus",
            {"x": x, "y": y, "z": z, "layer": layer, "class": class_name, "name": name},
            undo_name="AI: Create Locus",
            wrap_undo=True,
        )

    @tool
    def vw_draw_wall(
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        thickness: float | None = None,
        height: float | None = None,
        start_height: float | None = None,
        end_height: float | None = None,
        layer: str | None = None,
        class_name: str | None = None,
        name: str | None = None,
        by_class: bool | None = None,
    ) -> dict[str, Any]:
        """Draw a straight BIM wall from (x1, y1) to (x2, y2) with optional thickness and height(s) in document units."""
        guard = guard_reserved_layers(layer)
        if guard:
            return guard
        return safe_command(
            "draw_wall",
            {
                "x1": x1,
                "y1": y1,
                "x2": x2,
                "y2": y2,
                "thickness": thickness,
                "height": height,
                "start_height": start_height,
                "end_height": end_height,
                "layer": layer,
                "class": class_name,
                "name": name,
                "by_class": by_class,
            },
            undo_name="AI: Draw Wall",
            wrap_undo=True,
        )

    @tool
    def vw_create_extrude(
        bottom_z: float = 0.0,
        top_z: float | None = None,
        height: float | None = None,
        points: list[list[float]] | None = None,
        rect: dict[str, float] | None = None,
        oval: dict[str, float] | None = None,
        layer: str | None = None,
        class_name: str | None = None,
        name: str | None = None,
        fill_rgb: list[int] | None = None,
        pen_rgb: list[int] | None = None,
        by_class: bool | None = None,
    ) -> dict[str, Any]:
        """Create a 3D extrude between bottom_z and top_z (or bottom_z + height) from a 2D profile:
        `points` ([[x,y],...]), `rect` ({x1,y1,x2,y2}), or `oval` ({x1,y1,x2,y2})."""
        guard = guard_reserved_layers(layer)
        if guard:
            return guard
        return safe_command(
            "create_extrude",
            {
                "bottom_z": bottom_z,
                "top_z": top_z,
                "height": height,
                "points": points,
                "rect": rect,
                "oval": oval,
                **_style_args(layer, class_name, name, fill_rgb, None, pen_rgb, None, None, by_class),
            },
            undo_name="AI: Create Extrude",
            wrap_undo=True,
        )

    @tool
    def vw_create_3d_poly(
        points: list[list[float]],
        layer: str | None = None,
        class_name: str | None = None,
        name: str | None = None,
        fill_rgb: list[int] | None = None,
        pen_rgb: list[int] | None = None,
        by_class: bool | None = None,
    ) -> dict[str, Any]:
        """Create a 3D polygon through [[x, y, z], ...] vertices in document units."""
        guard = guard_reserved_layers(layer)
        if guard:
            return guard
        return safe_command(
            "create_3d_poly",
            {
                "points": points,
                **_style_args(layer, class_name, name, fill_rgb, None, pen_rgb, None, None, by_class),
            },
            undo_name="AI: Create 3D Poly",
            wrap_undo=True,
        )

    @tool
    def vw_create_slab(
        points: list[list[float]],
        elevation: float | None = None,
        slab_style: int | None = None,
        layer: str | None = None,
        class_name: str | None = None,
        name: str | None = None,
        by_class: bool | None = None,
    ) -> dict[str, Any]:
        """Create a BIM Slab from a closed 2D polygon [[x, y], ...] with optional elevation and slab_style index."""
        guard = guard_reserved_layers(layer)
        if guard:
            return guard
        return safe_command(
            "create_slab",
            {
                "points": points,
                "elevation": elevation,
                "slab_style": slab_style,
                "layer": layer,
                "class": class_name,
                "name": name,
                "by_class": by_class,
            },
            undo_name="AI: Create Slab",
            wrap_undo=True,
        )

    @tool
    def vw_place_symbol(
        name: str,
        x: float,
        y: float,
        rotation: float = 0.0,
        layer: str | None = None,
        class_name: str | None = None,
    ) -> dict[str, Any]:
        """Place an existing symbol definition by exact name at insertion point (x, y), rotated CCW in degrees."""
        guard = guard_reserved_layers(layer)
        if guard:
            return guard
        return safe_command(
            "place_symbol",
            {
                "name": name,
                "x": x,
                "y": y,
                "rotation": rotation,
                "layer": layer,
                "class": class_name,
            },
            undo_name=f"AI: Place Symbol {name}",
            wrap_undo=True,
        )

    @tool
    def vw_draw_batch(
        layer: str,
        items: list[dict[str, Any]],
        scale: float | None = None,
        undo_name: str = "AI: Draw Batch",
        timeout_ms: int = 60000,
    ) -> dict[str, Any]:
        """Draw multiple true-geometry primitives on one layer in a single command & single Vectorworks undo step.
        Item kinds (`k`): 'poly' (supports rich arc/bezier/cubic/radius vertex dicts & fillet_radius),
        'line', 'rect', 'rrect', 'circle', 'oval', 'arc' (center-radius or bbox), 'text' (rich typography),
        'symbol', 'wall'. Every item also takes the style keys class, fill_rgb, no_fill, pen_rgb,
        line_weight_mm, by_class, plus `hatch` (named hatch), `line_type` (named line type),
        `start_marker`/`end_marker` (arrowheads) and, for 'rect'/'oval', `angle` (rotation about
        the centre). NEVER approximate curves with segmented polylines."""
        guard = guard_reserved_layers(layer)
        if guard:
            return guard
        if not items:
            return {"ok": False, "error": {"code": "invalid_params", "message": "items list is empty"}}
        return safe_command(
            "draw_batch",
            {"layer": layer, "items": items, "scale": scale},
            undo_name=undo_name,
            wrap_undo=True,
            timeout_ms=timeout_ms,
        )

    @tool
    def vw_shape_op(
        op: str,
        uuids: list[str],
        distance: float | None = None,
        smooth_corners: bool = False,
        keep_originals: bool | None = None,
        class_name: str | None = None,
        fill_rgb: list[int] | None = None,
        no_fill: bool | None = None,
        hatch: str | None = None,
        pen_rgb: list[int] | None = None,
        line_weight_mm: float | None = None,
        line_type: str | None = None,
        by_class: bool | None = None,
    ) -> dict[str, Any]:
        """Combine or offset 2D shapes with Vectorworks' own Modify commands, giving ONE exact native
        shape (arcs stay arcs). Use this for complex outlines instead of tracing them point by point:
          - 'union'     (Add Surface): merge all `uuids` into one outline, e.g. an L-shaped worktop
                        from two rectangles or a room outline from overlapping parts.
          - 'subtract'  (Clip Surface): cut every later uuid out of the FIRST one; a cutter that lies
                        fully inside makes a hole, e.g. a plate with bolt holes, a sink cut-out.
          - 'intersect' (Intersect Surface): keep only the overlap of the shapes.
          - 'offset'    one uuid by `distance` (+ outward, - inward), e.g. a wall finish line, a
                        kerb or a cavity line; `smooth_corners` rounds outward corners.
        Operands must be rectangles, rounded rectangles, circles/ovals, polygons or CLOSED polylines
        (draw them first, e.g. with vw_draw_batch, and pass their uuids). By default the operands
        are consumed (offset keeps its source); set keep_originals to change that. Style args are
        applied to the result. Returns the new shape's uuid; one undo step."""
        if not uuids:
            return {"ok": False, "error": {"code": "invalid_params", "message": "uuids is empty"}}
        if str(op).strip().lower() == "offset" and not distance:
            return {"ok": False, "error": {"code": "invalid_params", "message": "offset needs a non-zero distance"}}
        payload: dict[str, Any] = {
            "op": op,
            "uuids": list(uuids),
            "distance": distance,
            "smooth_corners": smooth_corners,
            "keep_originals": keep_originals,
            **_extra_args(class_name=class_name, fill_rgb=fill_rgb, no_fill=no_fill, hatch=hatch, pen_rgb=pen_rgb,
                          line_weight_mm=line_weight_mm, line_type=line_type, by_class=by_class),
        }
        if "class_name" in payload:
            payload["class"] = payload.pop("class_name")
        return safe_command("shape_op", payload, undo_name=f"AI: Shape {op}", wrap_undo=True)

    @tool
    def vw_draw_dimensions(
        layer: str,
        viewport: str | int,
        dims: list[dict[str, Any]],
        class_name: str | None = None,
        style: bool = True,
        style_scale: float | None = None,
        require_geometry: bool = True,
        snap_tolerance: float | None = None,
        timeout_ms: int = 45000,
    ) -> dict[str, Any]:
        """Create geometry-snapped dimensions STRICTLY inside a sheet-layer viewport's annotation group.
        `viewport` (name, UUID, or 0-based index int/str) is REQUIRED — dimensions are never placed on design layers.

        Supported `kind` / `axis` entries in `dims`:
          - 'h' / 'v' / 'a' (aligned): linear dimension (via `a, b, at, lane` or `p1, p2, off, side` or `snap`/`snap_from`/`snap_to`)
          - 'chain': true VW Chain Dimension (`stops` or `points` or `snap_uuids`, `axis`, `at`, `lane`)
          - 'baseline': stacked outward-stepped baseline dims (`origin`, `targets`, `axis`, `at`, `lane`, `step`)
          - 'angular': angle between two rays/lines (`vertex`, `p1`, `p2`, `offset`, `pos_angle`, or `snap_lines`)
          - 'radial' / 'diameter': circular dimension (`uuid` of circle/arc/oval OR `cx, cy, radius`, `angle`, `text_offset`, `shoulder`)

        Object snapping & zero-floating validation:
          - Use `snap: {"uuid": ..., "edge": "top"|"bottom"|"left"|"right"|"p1"|"p2"}` or
            `snap_from` / `snap_to: {"uuid": ..., "anchor": "top_left"|"top_right"|"bottom_left"|"bottom_right"|"left"|"right"|"top"|"bottom"|"center"|"p1"|"p2"|"vertex", "index"?: int}`.
          - `require_geometry=True` (default) verifies every witness point lies within `snap_tolerance` (default 5.0 doc units)
            of real visible geometry in the viewport crop, rejecting floating dimensions with nearest snap candidates.
          - Optional per-dim formatting: `note`, `leader_text`, `trailer_text`, `precision`, `box_text`, `show_value`."""
        guard = guard_reserved_layers(layer)
        if guard:
            return guard
        if (
            viewport is None
            or isinstance(viewport, bool)
            or (isinstance(viewport, str) and not viewport.strip())
        ):
            return {
                "ok": False,
                "error": {
                    "code": "invalid_params",
                    "message": "Dimensions must be placed in a viewport's annotation group: 'viewport' is required.",
                },
            }
        if not dims:
            return {"ok": False, "error": {"code": "invalid_params", "message": "dims list is empty"}}
        return safe_command(
            "draw_dimensions",
            {
                "layer": layer,
                "viewport": viewport,
                "dims": dims,
                "class": class_name,
                "style": style,
                "style_scale": style_scale,
                "require_geometry": require_geometry,
                "snap_tolerance": snap_tolerance,
            },
            undo_name="AI: Draw Dimensions",
            wrap_undo=True,
            timeout_ms=timeout_ms,
        )

    @tool
    def vw_clone_detail(
        layer: str,
        ops: list[dict[str, Any]],
        timeout_ms: int = 45000,
    ) -> dict[str, Any]:
        """Edit or clone detail geometry on a single layer in one undo step using ops:
        'delete', 'poly', 'mirror', 'dup', 'text' (with optional spatial `src` attribute source)."""
        guard = guard_reserved_layers(layer)
        if guard:
            return guard
        if not ops:
            return {"ok": False, "error": {"code": "invalid_params", "message": "ops list is empty"}}
        return safe_command(
            "clone_detail",
            {"layer": layer, "ops": ops},
            undo_name="AI: Clone Detail",
            wrap_undo=True,
            timeout_ms=timeout_ms,
        )

    return tools
