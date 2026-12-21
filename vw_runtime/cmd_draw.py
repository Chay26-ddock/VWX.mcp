"""Drawing, 3D, BIM, strict annotation-space dimensions, and detail-cloning commands (17 commands).

Strictly Python 3.9.2 compatible and stdlib-only.
"""
import math
import re
import vs

try:
    from .vw_utils import (
        CTX,
        DIM_TYPE,
        MAX_DEPTH,
        NEVER_DELETE,
        T_DIM,
        T_EXTRUDE,
        T_GROUP,
        T_LAYER,
        T_LINE,
        T_LOCUS,
        T_LOCUS3D,
        T_OVAL,
        T_PARAMETRIC,
        T_POLY3D,
        T_POLYGON,
        T_POLYLINE,
        T_RECT,
        T_ROUNDRECT,
        T_SLAB,
        T_SYMBOL,
        T_SYMDEF,
        T_TEXT,
        T_VIEWPORT,
        T_WALL,
        VP_ANNOTATION,
        _all_layers,
        _apply_dim_formatting,
        _apply_dim_standard,
        _apply_dim_style,
        _apply_text_formatting,
        _bbox,
        _build_poly,
        _center_dim_text,
        _class_list,
        _collect_vp_geometry,
        _decorate,
        _is_in_vp_space,
        _is_poly_closed,
    _layer_name,
        _new_obj_result,
        _nums,
        _records,
        _resolve_snap_anchor,
        _resolve_snap_edge,
        _type,
        _validate_witness_point,
        _vertex,
        _vp_annot_transform,
        _vp_find,
        _vp_map_bbox,
        _vp_map_pt,
        _vp_scale,
        command,
        get_obj_by_uuid,
        get_uuid,
        guard_layer,
        is_reserved_layer,
    )
except ImportError:
    from vw_utils import (
        CTX,
        DIM_TYPE,
        MAX_DEPTH,
        NEVER_DELETE,
        T_DIM,
        T_EXTRUDE,
        T_GROUP,
        T_LAYER,
        T_LINE,
        T_LOCUS,
        T_LOCUS3D,
        T_OVAL,
        T_PARAMETRIC,
        T_POLY3D,
        T_POLYGON,
        T_POLYLINE,
        T_RECT,
        T_ROUNDRECT,
        T_SLAB,
        T_SYMBOL,
        T_SYMDEF,
        T_TEXT,
        T_VIEWPORT,
        T_WALL,
        VP_ANNOTATION,
        _all_layers,
        _apply_dim_formatting,
        _apply_dim_standard,
        _apply_dim_style,
        _apply_text_formatting,
        _bbox,
        _build_poly,
        _center_dim_text,
        _class_list,
        _collect_vp_geometry,
        _decorate,
        _is_in_vp_space,
        _is_poly_closed,
    _layer_name,
        _new_obj_result,
        _nums,
        _records,
        _resolve_snap_anchor,
        _resolve_snap_edge,
        _type,
        _validate_witness_point,
        _vertex,
        _vp_annot_transform,
        _vp_find,
        _vp_map_bbox,
        _vp_map_pt,
        _vp_scale,
        command,
        get_obj_by_uuid,
        get_uuid,
        guard_layer,
        is_reserved_layer,
    )


def _draw_rrect_raw(p):
    """Create a true Vectorworks rounded rectangle via RRect or RRectangleN."""
    rx = p.get("rx")
    if rx is None and p.get("radius") is not None:
        rx = p["radius"]
    if rx is None and p.get("x_diam") is not None:
        x_diam = float(p["x_diam"])
        y_diam = float(p.get("y_diam", x_diam))
    else:
        if rx is None:
            raise ValueError("rx (corner radius) is required for draw_rounded_rectangle")
        rx_f = float(rx)
        ry_f = float(p.get("ry", rx_f))
        if rx_f < 0.0 or ry_f < 0.0:
            raise ValueError("corner radii rx/ry must be >= 0")
        x_diam = 2.0 * rx_f
        y_diam = 2.0 * ry_f

    if all(k in p and p[k] is not None for k in ("cx", "cy", "width", "height")):
        cx = float(p["cx"])
        cy = float(p["cy"])
        w = float(p["width"])
        h = float(p["height"])
        if w <= 0.0 or h <= 0.0:
            raise ValueError("width and height must be > 0")
        ang_deg = float(p.get("angle", 0.0))
        rad = math.radians(ang_deg)
        ca, sa = math.cos(rad), math.sin(rad)
        # Origin is bottom-left corner in local rotated coordinates
        ox = cx - (w / 2.0) * ca + (h / 2.0) * sa
        oy = cy - (w / 2.0) * sa - (h / 2.0) * ca
        if abs(ang_deg) > 1e-9 or hasattr(vs, "RRectangleN"):
            vs.RRectangleN((ox, oy), (ca, sa), w, h, x_diam, y_diam)
        else:
            vs.RRect((cx - w / 2.0, cy + h / 2.0), (cx + w / 2.0, cy - h / 2.0), (x_diam, y_diam))
    elif all(k in p and p[k] is not None for k in ("x1", "y1", "x2", "y2")):
        x1, y1 = float(p["x1"]), float(p["y1"])
        x2, y2 = float(p["x2"]), float(p["y2"])
        xmin, xmax = min(x1, x2), max(x1, x2)
        ymin, ymax = min(y1, y2), max(y1, y2)
        vs.RRect((xmin, ymax), (xmax, ymin), (x_diam, y_diam))
    else:
        raise ValueError("provide (x1, y1, x2, y2) or (cx, cy, width, height) for draw_rounded_rectangle")


def _draw_arc_raw(p):
    """Create a true Vectorworks arc via ArcByCenter (cx, cy, radius) or bbox Arc(p1, p2)."""
    if all(k in p and p[k] is not None for k in ("cx", "cy", "radius")):
        cx = float(p["cx"])
        cy = float(p["cy"])
        r = float(p["radius"])
        if r <= 0.0:
            raise ValueError("arc radius must be > 0")
        start = float(p["start_angle"])
        sweep = p.get("sweep_angle")
        if sweep is None:
            sweep = p.get("arc_angle")
        if sweep is None:
            raise ValueError("sweep_angle (or arc_angle) is required")
        vs.ArcByCenter(cx, cy, r, start, float(sweep))
    elif all(k in p and p[k] is not None for k in ("x1", "y1", "x2", "y2")):
        sweep = p.get("arc_angle")
        if sweep is None:
            sweep = p.get("sweep_angle")
        if sweep is None:
            raise ValueError("arc_angle (or sweep_angle) is required")
        vs.Arc(
            (float(p["x1"]), float(p["y1"])),
            (float(p["x2"]), float(p["y2"])),
            float(p["start_angle"]),
            float(sweep),
        )
    else:
        raise ValueError("provide (cx, cy, radius, start_angle, sweep_angle) or (x1, y1, x2, y2, start_angle, arc_angle)")


@command("draw_line")
def cmd_draw_line(p):
    CTX.goto_layer(p.get("layer"))
    vs.MoveTo((float(p["x1"]), float(p["y1"])))
    vs.LineTo((float(p["x2"]), float(p["y2"])))
    return _new_obj_result(p, T_LINE)[1]


def _rotate_new(p, x1, y1, x2, y2):
    """Rotate the object just made about its centre by p['angle'] degrees (counter-clockwise)."""
    ang = p.get("angle")
    if ang is not None and abs(float(ang)) > 1e-9:
        vs.HRotate(vs.LNewObj(), ((x1 + x2) / 2.0, (y1 + y2) / 2.0), float(ang))


def _draw_rect_raw(p):
    """A true rectangle between (x1, y1) and (x2, y2), optionally rotated about its centre."""
    x1, y1, x2, y2 = float(p["x1"]), float(p["y1"]), float(p["x2"]), float(p["y2"])
    if abs(x2 - x1) < 1e-12 or abs(y2 - y1) < 1e-12:
        raise ValueError("rectangle width and height must be > 0")
    vs.Rect((min(x1, x2), max(y1, y2)), (max(x1, x2), min(y1, y2)))
    _rotate_new(p, x1, y1, x2, y2)


def _draw_oval_raw(p):
    """A true ellipse inscribed in (x1, y1)-(x2, y2), optionally rotated about its centre."""
    x1, y1, x2, y2 = float(p["x1"]), float(p["y1"]), float(p["x2"]), float(p["y2"])
    if abs(x2 - x1) < 1e-12 or abs(y2 - y1) < 1e-12:
        raise ValueError("oval width and height must be > 0")
    vs.Oval((min(x1, x2), max(y1, y2)), (max(x1, x2), min(y1, y2)))
    _rotate_new(p, x1, y1, x2, y2)


@command("draw_rectangle")
def cmd_draw_rectangle(p):
    CTX.goto_layer(p.get("layer"))
    _draw_rect_raw(p)
    return _new_obj_result(p)[1]


@command("draw_circle")
def cmd_draw_circle(p):
    """Draw a true mathematical Vectorworks circle (exact Oval) centered at (cx, cy) with radius."""
    cx = float(p["cx"])
    cy = float(p["cy"])
    r = float(p["radius"])
    if r <= 0.0:
        raise ValueError("circle radius must be > 0")
    CTX.goto_layer(p.get("layer"))
    vs.Oval((cx - r, cy + r), (cx + r, cy - r))
    h, res = _new_obj_result(p, T_OVAL)
    res["cx"] = cx
    res["cy"] = cy
    res["radius"] = r
    return res


@command("draw_rounded_rectangle")
def cmd_draw_rounded_rectangle(p):
    """Draw a true Vectorworks rounded rectangle via RRect or RRectangleN (supports rotation)."""
    CTX.goto_layer(p.get("layer"))
    _draw_rrect_raw(p)
    return _new_obj_result(p, T_ROUNDRECT)[1]


@command("draw_oval")
def cmd_draw_oval(p):
    CTX.goto_layer(p.get("layer"))
    _draw_oval_raw(p)
    return _new_obj_result(p)[1]


@command("draw_arc")
def cmd_draw_arc(p):
    """Draw a true arc via center-radius (cx, cy, radius, start_angle, sweep_angle) or bbox (x1,y1,x2,y2,start_angle,arc_angle)."""
    CTX.goto_layer(p.get("layer"))
    _draw_arc_raw(p)
    return _new_obj_result(p)[1]


@command("draw_polyline")
def cmd_draw_polyline(p):
    """Draw a 2D polygon/polyline with optional mixed vertex types (corner|arc|bezier|cubic|radius) and/or uniform fillet_radius."""
    points = p.get("points")
    if not points or len(points) < 2:
        raise ValueError("polyline needs at least 2 points")
    CTX.goto_layer(p.get("layer"))
    _build_poly(points, closed=bool(p.get("closed", False)), fillet_radius=p.get("fillet_radius"))
    h, res = _new_obj_result(p, (T_POLYGON, T_POLYLINE))
    sel = p.get("select")
    if sel:
        if sel == "replace":
            vs.DSelectAll()
        vs.SetSelect(h)
    return res


@command("create_text")
def cmd_create_text(p):
    """Create a text object with handle-based rich formatting (font, size, bold/italic/underline, h_align, v_align, spacing, wrap_width, angle)."""
    CTX.goto_layer(p.get("layer"))
    x = float(p["x"])
    y = float(p["y"])
    vs.TextOrigin((x, y))
    vs.CreateText(str(p["text"]))
    h, res = _new_obj_result(p, T_TEXT)
    warns = res.setdefault("warnings", [])
    _apply_text_formatting(h, p, warns)
    if p.get("angle") is not None:
        vs.HRotate(h, (x, y), float(p["angle"]))
    if not warns:
        res.pop("warnings", None)
    return res


@command("create_locus")
def cmd_create_locus(p):
    """Create a 2D locus (x, y) or 3D locus when z is provided."""
    CTX.goto_layer(p.get("layer"))
    x = float(p["x"])
    y = float(p["y"])
    if p.get("z") is not None:
        z = float(p["z"])
        vs.Locus3D((x, y, z))
        h, res = _new_obj_result(p, T_LOCUS3D)
        res["is_3d"] = True
        return res
    vs.Locus((x, y))
    h, res = _new_obj_result(p, T_LOCUS)
    res["is_3d"] = False
    return res


def _second(v):
    """Vectorworks getters return (ok, value) or a bare value; give the value."""
    return v[1] if isinstance(v, tuple) else v


def _set_wall_thickness(h, thickness):
    """Give a wall `thickness`; return a warning string, or None when it worked.

    SetWallThickness does nothing on a wall that has components (the drawing's default wall
    often has some, e.g. plaster + insulation + plaster), because the components set the width.
    Then the widest component (the core) is widened or narrowed by the difference."""
    t = float(thickness)
    try:
        vs.SetWallThickness(h, t)
    except Exception:
        pass
    actual = float(_second(vs.GetWallThickness(h)) or 0.0)
    if abs(actual - t) <= 0.01:
        return None
    n = int(_second(vs.GetNumberOfComponents(h)) or 0)
    if n > 0:
        widths = [float(_second(vs.GetComponentWidth(h, i)) or 0.0) for i in range(1, n + 1)]
        core = max(range(n), key=lambda i: widths[i])
        new_w = widths[core] + (t - actual)
        if new_w <= 0:
            return ("thickness %g is less than the wall's other components (%g); the wall is %g"
                    % (t, actual - widths[core], actual))
        vs.SetComponentWidth(h, core + 1, new_w)
        vs.ResetObject(h)
        actual = float(_second(vs.GetWallThickness(h)) or 0.0)
    if abs(actual - t) > 0.01:
        return "the wall is %g thick, not %g (Vectorworks did not accept the thickness)" % (actual, t)
    return None


@command("draw_wall")
def cmd_draw_wall(p):
    """Draw a straight wall from (x1,y1) to (x2,y2) with optional thickness and start/end heights."""
    CTX.goto_layer(p.get("layer"))
    thickness = p.get("thickness")
    if thickness is not None:
        try:
            vs.DoubLines(float(thickness))
        except Exception:
            pass
    vs.Wall((float(p["x1"]), float(p["y1"])), (float(p["x2"]), float(p["y2"])))
    h, res = _new_obj_result(p, T_WALL)
    warns = res.setdefault("warnings", [])
    if thickness is not None:
        w = _set_wall_thickness(h, thickness)
        if w:
            warns.append(w)
    start_h = p.get("start_height", p.get("height"))
    end_h = p.get("end_height", start_h)
    if start_h is not None:
        try:
            vs.SetWallHeights(h, float(start_h), float(end_h))
        except Exception as e:
            warns.append("SetWallHeights failed: %s" % e)
    if not warns:
        res.pop("warnings", None)
    return res


@command("create_extrude")
def cmd_create_extrude(p):
    """Create a 3D extrude from a 2D polygon/rectangle/oval/circle profile between bottom_z and top_z."""
    CTX.goto_layer(p.get("layer"))
    bottom_z = float(p.get("bottom_z", 0.0))
    if p.get("top_z") is not None:
        top_z = float(p["top_z"])
    elif p.get("height") is not None:
        top_z = bottom_z + float(p["height"])
    else:
        raise ValueError("top_z or height is required")

    vs.BeginXtrd(bottom_z, top_z)
    try:
        if p.get("points"):
            pts = p["points"]
            if len(pts) < 3:
                raise ValueError("extrude polygon profile needs at least 3 points")
            _build_poly(pts, closed=True, fillet_radius=p.get("fillet_radius"))
        elif p.get("circle"):
            c = p["circle"]
            cx, cy, r = float(c["cx"]), float(c["cy"]), float(c["radius"])
            vs.Oval((cx - r, cy + r), (cx + r, cy - r))
        elif p.get("oval"):
            o = p["oval"]
            vs.Oval((float(o["x1"]), float(o["y1"])), (float(o["x2"]), float(o["y2"])))
        elif p.get("rect"):
            r = p["rect"]
            vs.Rect((float(r["x1"]), float(r["y1"])), (float(r["x2"]), float(r["y2"])))
        elif all(k in p for k in ("x1", "y1", "x2", "y2")):
            vs.Rect((float(p["x1"]), float(p["y1"])), (float(p["x2"]), float(p["y2"])))
        else:
            raise ValueError("provide points, circle, rect, oval, or x1/y1/x2/y2 for extrude profile")
    finally:
        vs.EndXtrd()
    h, res = _new_obj_result(p, T_EXTRUDE)
    res["bottom_z"] = bottom_z
    res["top_z"] = top_z
    return res


@command("create_3d_poly")
def cmd_create_3d_poly(p):
    """Create a 3D polygon through [[x, y, z], ...] vertices."""
    pts = [(float(pt[0]), float(pt[1]), float(pt[2])) for pt in p["points"]]
    if len(pts) < 2:
        raise ValueError("3D polygon needs at least 2 points")
    CTX.goto_layer(p.get("layer"))
    vs.BeginPoly3D()
    try:
        for pt in pts:
            vs.Add3DPt(pt)
    finally:
        vs.EndPoly3D()
    return _new_obj_result(p, T_POLY3D)[1]


@command("create_slab")
def cmd_create_slab(p):
    """Create a BIM Slab from a closed 2D polygon [[x, y], ...], optional elevation and style index."""
    pts = p["points"]
    if len(pts) < 3:
        raise ValueError("slab profile needs at least 3 points")
    CTX.goto_layer(p.get("layer"))
    prof = _build_poly(pts, closed=True, fillet_radius=p.get("fillet_radius"))
    if not prof:
        raise RuntimeError("could not create slab profile polygon")
    slab = vs.CreateSlab(prof)
    if not slab:
        try:
            vs.DelObject(prof)
        except Exception:
            pass
        raise RuntimeError("vs.CreateSlab returned null handle")
    warns = []
    if p.get("height") is not None or p.get("elevation") is not None:
        h_val = float(p.get("height", p.get("elevation")))
        try:
            vs.SetSlabHeight(slab, h_val)
        except Exception as e:
            warns.append("SetSlabHeight failed: %s" % e)
    if p.get("slab_style") is not None:
        try:
            vs.SetSlabStyle(slab, int(p["slab_style"]))
        except Exception as e:
            warns.append("SetSlabStyle failed: %s" % e)
    _decorate(slab, p, warns)
    CTX.changed = True
    res = {"uuid": get_uuid(slab)}
    if warns:
        res["warnings"] = warns
    return res


@command("place_symbol")
def cmd_place_symbol(p):
    name = str(p["name"])
    if name not in CTX.symbol_names():
        raise ValueError("symbol '%s' is not in this document" % name)
    CTX.goto_layer(p.get("layer"))
    vs.Symbol(name, (float(p["x"]), float(p["y"])), float(p.get("rotation", 0.0)))
    h, res = _new_obj_result(p, T_SYMBOL)
    if vs.GetSymName(h) != name:
        raise RuntimeError("placed object is not symbol '%s'" % name)
    return res


@command("draw_batch")
def cmd_draw_batch(p):
    """Draw many primitives on ONE layer in a single command (poly, line, rect, circle, rrect, oval, arc, text, symbol, wall)."""
    CTX.goto_layer(p.get("layer"))
    if p.get("scale"):
        try:
            vs.SetLScale(vs.ActLayer(), float(p["scale"]))
        except Exception:
            pass
    out = []
    for it in p.get("items", []):
        k = it.get("k") or it.get("kind")
        try:
            if k == "poly":
                pts = it.get("pts") if it.get("pts") is not None else it.get("points")
                _build_poly(pts, closed=bool(it.get("closed", False)), fillet_radius=it.get("fillet_radius"))
                h, res = _new_obj_result(it, (T_POLYGON, T_POLYLINE))
            elif k == "line":
                vs.MoveTo((float(it["x1"]), float(it["y1"])))
                vs.LineTo((float(it["x2"]), float(it["y2"])))
                h, res = _new_obj_result(it, T_LINE)
            elif k == "rect":
                _draw_rect_raw(it)
                h, res = _new_obj_result(it)
            elif k == "circle":
                cx, cy, r = float(it["cx"]), float(it["cy"]), float(it["radius"])
                if r <= 0.0:
                    raise ValueError("circle radius must be > 0")
                vs.Oval((cx - r, cy + r), (cx + r, cy - r))
                h, res = _new_obj_result(it, T_OVAL)
            elif k in ("rrect", "rounded_rect", "rounded_rectangle"):
                _draw_rrect_raw(it)
                h, res = _new_obj_result(it, T_ROUNDRECT)
            elif k == "oval":
                _draw_oval_raw(it)
                h, res = _new_obj_result(it)
            elif k == "arc":
                _draw_arc_raw(it)
                h, res = _new_obj_result(it)
            elif k == "text":
                x, y = float(it["x"]), float(it["y"])
                vs.TextOrigin((x, y))
                vs.CreateText(str(it["text"]))
                h, res = _new_obj_result(it, T_TEXT)
                warns = res.setdefault("warnings", [])
                _apply_text_formatting(h, it, warns)
                if it.get("angle") is not None:
                    vs.HRotate(h, (x, y), float(it["angle"]))
                if not warns:
                    res.pop("warnings", None)
            elif k == "symbol":
                nm = str(it["name"])
                if nm not in CTX.symbol_names():
                    raise ValueError("symbol '%s' is not in this document" % nm)
                vs.Symbol(nm, (float(it["x"]), float(it["y"])), float(it.get("rotation", 0.0)))
                h, res = _new_obj_result(it, T_SYMBOL)
            elif k == "wall":
                if it.get("thickness") is not None:
                    vs.DoubLines(float(it["thickness"]))
                vs.Wall((float(it["x1"]), float(it["y1"])), (float(it["x2"]), float(it["y2"])))
                h, res = _new_obj_result(it, T_WALL)
                if it.get("thickness") is not None:
                    w = _set_wall_thickness(h, it["thickness"])
                    if w:
                        res.setdefault("warnings", []).append(w)
                if it.get("height") is not None:
                    vs.SetWallHeights(h, float(it["height"]), float(it["height"]))
            else:
                raise ValueError("unknown batch item kind '%s'" % k)
            res["k"] = k
            out.append(res)
        except Exception as e:
            out.append({"error": str(e)[:160], "k": k})
    return {
        "made": sum(1 for o in out if "uuid" in o),
        "requested": len(p.get("items", [])),
        "items": out,
    }


# ---------------------------------------------------------------------------
# 2D Shape Operations (Add / Clip / Intersect Surface, Offset)
# ---------------------------------------------------------------------------
# Closed 2D shapes the surface operations work on. A polyline is accepted when it is closed.
SHAPE_OP_TYPES = (T_RECT, T_OVAL, T_POLYGON, T_POLYLINE, T_ROUNDRECT)
SHAPE_STYLE_KEYS = ("class", "class_name", "name", "fill_rgb", "no_fill", "fill_back_rgb", "fill_pattern",
                    "hatch", "pen_rgb", "line_weight", "line_weight_mm", "line_type", "by_class",
                    "opacity", "pen_opacity", "fill_opacity")


def _shape_handle(uuid, need_closed=True):
    h = get_obj_by_uuid(uuid)
    t = _type(h)
    if t not in SHAPE_OP_TYPES:
        raise ValueError("object %s is not a 2D shape (type %s); shape operations take rectangles, "
                         "rounded rectangles, ovals/circles, polygons and closed polylines" % (uuid, t))
    if need_closed and t == T_POLYLINE and not _is_poly_closed(h, default=True):
        raise ValueError("polyline %s is open; close it before using it in a shape operation" % uuid)
    guard_layer(_layer_name(h))
    return h


def _alive(uuid):
    try:
        return vs.GetObjectByUuid(str(uuid)) or None
    except Exception:
        return None


def _delete_uuid(uuid):
    h = _alive(uuid)
    if h:
        vs.DelObject(h)
        return True
    return False


def _send_behind(h, other_uuid, max_steps=20000):
    """Move `h` backward in the stacking order until it lies directly behind `other_uuid`."""
    try:
        other = _alive(other_uuid)
        if not other or vs.GetLayer(other) != vs.GetLayer(h):
            return
        steps = 0
        while vs.NextObj(h) != other and vs.PrevObj(h) and steps < max_steps:
            vs.HMoveBackward(h, False)
            steps += 1
    except Exception:
        pass


def _bbox_area(h):
    b = _bbox(h)
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def _offset_native(h, t, d, smooth):
    """Offset a rectangle or circle as a native rectangle/rounded rectangle/circle; None if the
    object is not one of those (or is rotated)."""
    b = _bbox(h)
    w, hh = b[2] - b[0], b[3] - b[1]
    if t == T_OVAL and abs(w - hh) <= 1e-6 * max(w, hh, 1.0):
        r = w / 2.0 + d
        if r <= 0:
            raise ValueError("offset %g removes the whole circle (radius %g)" % (d, w / 2.0))
        cx, cy = (b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0
        vs.Oval((cx - r, cy + r), (cx + r, cy - r))
        return vs.LNewObj()
    if t == T_RECT:
        # A rotated rectangle covers less than its bounding box; leave it to the polyline offset.
        # HAreaN is in document length units squared (vs.HArea returns None in VW 2026 Python).
        try:
            rotated = abs(float(vs.HAreaN(h))) < w * hh * (1.0 - 1e-6)
        except Exception:
            rotated = True
        if rotated:
            return None
        x1, y1, x2, y2 = b[0] - d, b[1] - d, b[2] + d, b[3] + d
        if x2 - x1 <= 0 or y2 - y1 <= 0:
            raise ValueError("offset %g removes the whole rectangle" % d)
        if smooth and d > 0:
            _draw_rrect_raw({"x1": x1, "y1": y1, "x2": x2, "y2": y2, "rx": d})
        else:
            vs.Rect((x1, y2), (x2, y1))
        return vs.LNewObj()
    return None


@command("shape_op")
def cmd_shape_op(p):
    """Combine or offset 2D shapes with Vectorworks' own surface operations.

    op: 'union' (Add Surface, all `uuids` into one shape), 'subtract' (Clip Surface: cut every
    later uuid out of the first; a cutter fully inside makes a hole), 'intersect' (Intersect
    Surface: the overlap of all uuids), 'offset' (one uuid by `distance`, + = outward).
    keep_originals (default: False, offset: True) keeps the operands. Style keys (class, hatch,
    fill_rgb, pen_rgb, line_weight_mm, line_type, by_class, ...) are applied to the result."""
    op = str(p.get("op") or "").strip().lower()
    aliases = {"add": "union", "combine": "union", "clip": "subtract", "difference": "subtract",
               "cut": "subtract", "intersection": "intersect"}
    op = aliases.get(op, op)
    uuids = [str(u) for u in (p.get("uuids") or [])]
    if op not in ("union", "subtract", "intersect", "offset"):
        raise ValueError("op must be union, subtract, intersect or offset")
    if op == "offset":
        if len(uuids) != 1:
            raise ValueError("offset takes exactly one uuid")
    elif len(uuids) < 2:
        raise ValueError("%s needs at least two uuids" % op)
    if len(set(uuids)) != len(uuids):
        raise ValueError("the same uuid is given twice")
    keep = p.get("keep_originals")
    keep = (op == "offset") if keep is None else bool(keep)
    handles = [_shape_handle(u, need_closed=(op != "offset")) for u in uuids]
    warns = []
    skipped = []

    if op == "union":
        cur, cur_uuid = handles[0], uuids[0]
        if keep:
            cur = vs.HDuplicate(cur, 0, 0)
            cur_uuid = get_uuid(cur)
        for u, h in zip(uuids[1:], handles[1:]):
            other = vs.HDuplicate(h, 0, 0) if keep else h
            other_uuid = get_uuid(other) if keep else u
            r = vs.AddSurface(cur, other)
            if not r:
                skipped.append(u)
                if keep:
                    _delete_uuid(other_uuid)
                continue
            # AddSurface deletes both operands on success; make sure nothing is left behind.
            for old in (cur_uuid, other_uuid):
                if _alive(old) and _alive(old) != r:
                    _delete_uuid(old)
            cur, cur_uuid = r, get_uuid(r)
        if skipped:
            warns.append("not joined because they do not touch or overlap the shape: %s" % ", ".join(skipped))
        result = cur
    elif op == "subtract":
        cur, cur_uuid = handles[0], uuids[0]
        for u, h in zip(uuids[1:], handles[1:]):
            r = vs.ClipSurfaceN(cur, h)
            if not r:
                skipped.append(u)
                continue
            if (cur_uuid != uuids[0] or not keep) and _alive(cur_uuid) and _alive(cur_uuid) != r:
                _delete_uuid(cur_uuid)
            cur, cur_uuid = r, get_uuid(r)
            if not keep:
                _delete_uuid(u)
        if skipped:
            warns.append("not cut because they do not overlap the shape: %s" % ", ".join(skipped))
        if cur_uuid == uuids[0]:
            raise ValueError("none of the cutters overlap the first shape; nothing was cut")
        result = cur
    elif op == "intersect":
        cur, cur_uuid = handles[0], uuids[0]
        for u, h in zip(uuids[1:], handles[1:]):
            r = vs.IntersectSurface(cur, h)
            if not r:
                if cur_uuid not in uuids:
                    _delete_uuid(cur_uuid)
                raise ValueError("the shapes do not overlap; there is no intersection")
            if cur_uuid not in uuids:
                _delete_uuid(cur_uuid)
            cur, cur_uuid = r, get_uuid(r)
        if not keep:
            for u in uuids:
                _delete_uuid(u)
        result = cur
        if _type(result) == T_GROUP:
            warns.append("the overlap is several separate pieces; they are returned as one group")
    else:  # offset
        d = float(p.get("distance") or 0.0)
        if abs(d) < 1e-12:
            raise ValueError("distance must not be 0")
        smooth = bool(p.get("smooth_corners", False))
        h, t = handles[0], _type(handles[0])
        result = _offset_native(h, t, d, smooth)
        if result is None:
            src, tmp_uuid = h, None
            if t not in (T_POLYGON, T_POLYLINE):
                # Ovals, rounded and rotated rectangles: an exact polyline copy (no segments).
                dup = vs.HDuplicate(h, 0, 0)
                dup_uuid = get_uuid(dup)
                src = vs.ConvertToPolyline(dup)
                if not src:
                    _delete_uuid(dup_uuid)
                    raise ValueError("Vectorworks could not convert this shape for offsetting")
                tmp_uuid = get_uuid(src)
                if dup_uuid != tmp_uuid:
                    _delete_uuid(dup_uuid)
            try:
                area0 = _bbox_area(src)
                result = vs.OffsetPolyN(src, d, smooth)
                if not result:
                    raise ValueError("Vectorworks could not offset this shape by %g" % d)
                # OffsetPolyN's sign follows the vertex order; make + mean outward.
                if (_bbox_area(result) > area0) != (d > 0):
                    vs.DelObject(result)
                    result = vs.OffsetPolyN(src, -d, smooth)
                    if not result:
                        raise ValueError("Vectorworks could not offset this shape by %g" % d)
            finally:
                if tmp_uuid:
                    _delete_uuid(tmp_uuid)
        if not keep:
            _delete_uuid(uuids[0])
        elif d > 0 and result:
            # A filled outward offset drawn on top would hide its source: put it just behind it.
            _send_behind(result, uuids[0])

    if not result:
        raise RuntimeError("the shape operation made no object")
    style = dict((k, p[k]) for k in SHAPE_STYLE_KEYS if p.get(k) is not None)
    if style:
        _decorate(result, style, warns)
    CTX.changed = True
    res = {"op": op, "uuid": get_uuid(result), "type": _type(result),
           "consumed": [] if keep else [u for u in uuids if u not in skipped and not _alive(u)]}
    if skipped:
        res["skipped"] = skipped
    if warns:
        res["warnings"] = warns
    return res


# ---------------------------------------------------------------------------
# Strict Annotation-Space Dimension Helpers
# ---------------------------------------------------------------------------
_SIDE_VECTORS = {
    "top": (0.0, 1.0),
    "up": (0.0, 1.0),
    "bottom": (0.0, -1.0),
    "down": (0.0, -1.0),
    "right": (1.0, 0.0),
    "left": (-1.0, 0.0),
}


def _side_normal(side, ax, p1, p2):
    if isinstance(side, (list, tuple)) and len(side) >= 2:
        nx, ny = float(side[0]), float(side[1])
        L = math.hypot(nx, ny)
        return (nx / L, ny / L) if L > 1e-9 else (0.0, 1.0)
    if isinstance(side, str) and side.lower() in _SIDE_VECTORS:
        return _SIDE_VECTORS[side.lower()]
    if ax == "h":
        return (0.0, 1.0)
    if ax == "v":
        return (1.0, 0.0)
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    L = math.hypot(dx, dy)
    return (-dy / L, dx / L) if L > 1e-9 else (0.0, 1.0)


def _create_linear_dim_raw(ax, p1, p2, lane, mag, nrm):
    """Create a linear dimension on the active layer, on the side given by `nrm` (or so that it
    covers `lane`). Returns (handle, offset sign used, flipped, error)."""
    dt = DIM_TYPE[ax]

    def _make(sign):
        try:
            vs.LinearDim(p1, p2, sign * mag, dt, 771, 770, 0.5)
            made = vs.LNewObj()
            return made, (None if made else "no object created")
        except Exception as e:
            return None, str(e)

    if ax == "a" or lane is None:
        # Draw it on both sides and keep the one whose box lies further towards `nrm`. The text
        # sits on one fixed side of the dimension line (left of a vertical one), so testing one
        # box against the measured points is biased: with a small offset both sides can pass or
        # both fail. The bias is the same for both boxes, so comparing them is not.
        made = {}
        last_err = None
        for sign in (1, -1):
            h, last_err = _make(sign)
            if not h:
                break
            bb = _bbox(h)
            made[sign] = (h, ((bb[0] + bb[2]) / 2.0 - (p1[0] + p2[0]) / 2.0) * nrm[0]
                          + ((bb[1] + bb[3]) / 2.0 - (p1[1] + p2[1]) / 2.0) * nrm[1])
        if not made:
            return None, 1, False, last_err
        best = max(made, key=lambda k: made[k][1])
        for sign, (h, _score) in made.items():
            if sign != best:
                vs.DelObject(h)
        return made[best][0], best, best != 1, None

    last_err = None
    flipped = False
    for sign in (1, -1):
        h, last_err = _make(sign)
        if not h:
            break
        bb = _bbox(h)
        lo, hi = (bb[1], bb[3]) if ax == "h" else (bb[0], bb[2])
        if lo - 5.0 <= lane <= hi + 5.0:
            return h, sign, flipped, None
        vs.DelObject(h)
        flipped = True
    return None, 1, flipped, last_err


def _finalize_vp_dim(h, vp, p, d, warns):
    """Decorate, move into viewport annotation group, apply dim style & formatting, and force regeneration."""
    cls = d.get("class") or d.get("class_name") or p.get("class") or p.get("class_name") or "Dimension"
    _decorate(h, {"class": cls}, warns)
    uuid = get_uuid(h)
    try:
        added = vs.AddVPAnnotationObject(vp, h)
        h2 = vs.GetObjectByUuid(uuid) or h
        if not added or not vs.IsVPGroupContainedObject(h2, VP_ANNOTATION):
            raise RuntimeError("could not move dimension into viewport annotation group")
        h = h2
        sc = d.get("style_scale") or p.get("style_scale") or _vp_scale(vp)
        show_val = True if d.get("show_value") is None else bool(d["show_value"])
        if p.get("style", True) and d.get("style", True) and sc:
            _apply_dim_style(h, sc, warns, show_value=show_val)
        elif p.get("style", True) and not sc:
            warns.append("viewport scale unknown; dimension style not applied")
        _apply_dim_formatting(h, d, warns)
        # Always ensure ovDimShowValue (when unset), ovDimTextPosCalculated=True,
        # and full ResetObject + ResetBBox regeneration even when style=False.
        try:
            if d.get("show_value") is None:
                vs.SetObjectVariableBoolean(h, 6, True)
            vs.SetObjectVariableBoolean(h, 29, True)
            vs.ResetObject(h)
            vs.ResetBBox(h)
        except Exception as e:
            warns.append("dimension reset failed: %s" % e)
        return h, uuid
    except Exception:
        try:
            hh = vs.GetObjectByUuid(uuid)
            if hh:
                vs.DelObject(hh)
        except Exception:
            pass
        raise


def _line_intersection(a1, a2, b1, b2):
    x1, y1 = a1
    x2, y2 = a2
    x3, y3 = b1
    x4, y4 = b2
    denom = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(denom) < 1e-9:
        raise ValueError("snap_lines are parallel and have no intersection vertex")
    px = ((x1 * y2 - y1 * x2) * (x3 - x4) - (x1 - x2) * (x3 * y4 - y3 * x4)) / denom
    py = ((x1 * y2 - y1 * x2) * (y3 - y4) - (y1 - y2) * (x3 * y4 - y3 * x4)) / denom
    return (px, py)


def _extract_dim_number(txt):
    m = re.search(r"([0-9]+(?:[.,][0-9]+)?)", str(txt or ""))
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", "."))
    except Exception:
        return None


def _check_points_on_geometry(pts_with_flags, geom_index, tol):
    """Validate every unsnapped point in [(pt, is_snapped, label), ...] against geom_index.

    Returns None if all pass, else an error dict with nearest_candidates.
    """
    for pt, is_snapped, label in pts_with_flags:
        if is_snapped:
            continue
        ok, cands = _validate_witness_point(pt, geom_index, tol=tol)
        if not ok:
            return {
                "error": (
                    "floating witness point %s=%s is not within %.1f doc units of visible viewport geometry "
                    "(use snap/snap_from/snap_to or align to nearest candidate, or pass require_geometry=False)"
                    % (label, [round(pt[0], 2), round(pt[1], 2)], tol)
                ),
                "floating_point": [round(pt[0], 2), round(pt[1], 2)],
                "label": label,
                "nearest_candidates": cands,
            }
    return None


def _resolve_linear_spec(d, vp_xf=None):
    """Resolve a single H/V/aligned dim dict into (ax, p1, p2, lane, mag, nrm, snapped_p1, snapped_p2)."""
    snapped_p1 = False
    snapped_p2 = False
    ax = str(d.get("axis") or d.get("kind") or "").lower()

    if d.get("snap"):
        p1, p2, sug_ax = _resolve_snap_edge(d["snap"], vp_xf=vp_xf)
        snapped_p1 = snapped_p2 = True
        if not ax or ax not in DIM_TYPE:
            ax = sug_ax
    elif d.get("snap_from") or d.get("snap_to"):
        if d.get("snap_from"):
            p1 = _resolve_snap_anchor(d["snap_from"], vp_xf=vp_xf)
            snapped_p1 = True
        else:
            p1 = (float(d["p1"][0]), float(d["p1"][1]))
        if d.get("snap_to"):
            p2 = _resolve_snap_anchor(d["snap_to"], vp_xf=vp_xf)
            snapped_p2 = True
        else:
            p2 = (float(d["p2"][0]), float(d["p2"][1]))
        if not ax or ax not in DIM_TYPE:
            dx, dy = abs(p2[0] - p1[0]), abs(p2[1] - p1[1])
            ax = "h" if dy <= 1e-3 else ("v" if dx <= 1e-3 else "a")
    elif ax == "a" or (d.get("p1") is not None and d.get("p2") is not None):
        if not ax:
            ax = "a"
        p1 = (float(d["p1"][0]), float(d["p1"][1]))
        p2 = (float(d["p2"][0]), float(d["p2"][1]))
    else:
        if ax not in ("h", "v"):
            raise ValueError("linear dim requires axis 'h', 'v', or 'a'")
        a = float(d["a"])
        b = float(d["b"])
        at = float(d["at"])
        p1, p2 = ((a, at), (b, at)) if ax == "h" else ((at, a), (at, b))

    lane = float(d["lane"]) if d.get("lane") is not None else None
    nrm = _side_normal(d.get("side"), ax, p1, p2)
    if ax == "a":
        mag = abs(float(d.get("off", 300.0)))
    elif lane is not None:
        ref = p1[1] if ax == "h" else p1[0]
        mag = abs(lane - ref)
        if d.get("side") is None:
            nrm = (0.0, 1.0 if lane >= ref else -1.0) if ax == "h" else (1.0 if lane >= ref else -1.0, 0.0)
    else:
        off_val = float(d.get("off", 300.0))
        mag = abs(off_val)
        ref = p1[1] if ax == "h" else p1[0]
        sign = 1.0 if off_val >= 0 else -1.0
        if d.get("side") is not None:
            lane = ref + (nrm[1] if ax == "h" else nrm[0]) * mag
        else:
            lane = ref + sign * mag
            nrm = (0.0, sign) if ax == "h" else (sign, 0.0)
    return ax, p1, p2, lane, mag, nrm, snapped_p1, snapped_p2


def _has_vp_ref(ref):
    if ref is None or isinstance(ref, bool):
        return False
    if isinstance(ref, str):
        return bool(ref.strip())
    return isinstance(ref, int)


@command("draw_dimensions")
def cmd_draw_dimensions(p):
    """Strict annotation-space dimensions (h, v, a, chain, baseline, angular, radial, diameter) with object snapping & anti-floating validation."""
    top_vp = p.get("viewport")
    dims_list = list(p.get("dims") or [])

    # STRICT VIEWPORT RULE: never allow design-layer dimensions
    if not _has_vp_ref(top_vp):
        if not dims_list or any(not _has_vp_ref(d.get("viewport")) for d in dims_list):
            raise ValueError("Dimensions must be placed in a viewport's annotation group: 'viewport' is required.")

    layer = p.get("layer")
    if not layer:
        raise ValueError("layer (the sheet layer holding the viewport) is required")
    CTX.goto_layer(layer)

    require_geom = bool(p.get("require_geometry", True))
    tol = float(p.get("snap_tolerance", 5.0))

    vp_cache = {}
    geom_cache = {}
    out = []
    made = 0

    def get_vp(vp_ref):
        if not _has_vp_ref(vp_ref):
            raise ValueError("Dimensions must be placed in a viewport's annotation group: 'viewport' is required.")
        key = str(vp_ref)
        if key not in vp_cache:
            vp_cache[key] = _vp_find(layer, vp_ref)
        return vp_cache[key]

    def get_geom(vp):
        uid = get_uuid(vp)
        if uid not in geom_cache:
            geom_cache[uid] = _collect_vp_geometry(vp)
        return geom_cache[uid]

    for d in dims_list:
        kind = str(d.get("kind") or d.get("axis") or "").lower()
        vp_ref = d.get("viewport") if d.get("viewport") is not None else top_vp
        try:
            vp = get_vp(vp_ref)
        except Exception as e:
            out.append({"kind": kind, "error": str(e)})
            continue

        vp_name = vs.GetName(vp) or get_uuid(vp)
        vp_xf = _vp_annot_transform(vp)
        d_req_geom = bool(d.get("require_geometry", require_geom))
        d_tol = float(d.get("snap_tolerance", tol))

        try:
            # ---------------- 1. LINEAR (h / v / a) ----------------
            if kind in ("h", "v", "a", "linear", ""):
                ax, p1, p2, lane, mag, nrm, sp1, sp2 = _resolve_linear_spec(d, vp_xf=vp_xf)
                rec = {"kind": ax, "axis": ax, "p1": list(p1), "p2": list(p2), "dim_type": DIM_TYPE[ax]}
                if lane is not None:
                    rec["lane"] = lane
                if d_req_geom:
                    err_info = _check_points_on_geometry([(p1, sp1, "p1"), (p2, sp2, "p2")], get_geom(vp), d_tol)
                    if err_info:
                        rec.update(err_info)
                        out.append(rec)
                        continue
                h, off_sign, flipped, err = _create_linear_dim_raw(ax, p1, p2, lane, mag, nrm)
                if h is None:
                    rec["error"] = err or "could not place dimension on requested side"
                    out.append(rec)
                    continue
                rec["offset_sign"] = off_sign
                if flipped:
                    rec["flipped"] = True
                warns = []
                h, uuid = _finalize_vp_dim(h, vp, p, d, warns)
                rec.update({
                    "uuid": uuid,
                    "viewport": vp_name,
                    "annotation": True,
                    "bbox": [round(v, 1) for v in _bbox(h)],
                })
                try:
                    rec["text"] = str(vs.GetDimText(h))
                except Exception:
                    pass
                if warns:
                    rec["warnings"] = warns
                made += 1
                out.append(rec)

            # ---------------- 2. CHAIN DIMENSION ----------------
            elif kind == "chain":
                ax = str(d.get("axis", "h")).lower()
                if ax not in DIM_TYPE:
                    raise ValueError("chain axis must be 'h', 'v', or 'a'")
                pts = []
                snapped = []
                if d.get("snap_uuids"):
                    for item in d["snap_uuids"]:
                        if isinstance(item, dict):
                            pts.append(_resolve_snap_anchor(item, vp_xf=vp_xf))
                        else:
                            pts.append(_resolve_snap_anchor({"uuid": str(item), "anchor": d.get("snap_anchor", "center")}, vp_xf=vp_xf))
                        snapped.append(True)
                elif d.get("points"):
                    for pt in d["points"]:
                        pts.append((float(pt[0]), float(pt[1])))
                        snapped.append(False)
                elif d.get("stops") is not None:
                    at = float(d["at"])
                    for s in d["stops"]:
                        val = float(s)
                        pts.append((val, at) if ax == "h" else (at, val))
                        snapped.append(False)
                else:
                    raise ValueError("chain dim requires 'stops', 'points', or 'snap_uuids'")
                if len(pts) < 2:
                    raise ValueError("chain dim needs at least 2 points/stops")

                rec = {"kind": "chain", "axis": ax, "segments": len(pts) - 1}
                if d_req_geom:
                    err_info = _check_points_on_geometry(
                        [(pts[i], snapped[i], "pt[%d]" % i) for i in range(len(pts))],
                        get_geom(vp),
                        d_tol,
                    )
                    if err_info:
                        rec.update(err_info)
                        out.append(rec)
                        continue

                lane = float(d["lane"]) if d.get("lane") is not None else None
                seg_handles = []
                for i in range(len(pts) - 1):
                    p1, p2 = pts[i], pts[i + 1]
                    nrm = _side_normal(d.get("side"), ax, p1, p2)
                    if ax == "a":
                        mag = abs(float(d.get("off", 300.0)))
                    elif lane is not None:
                        ref = p1[1] if ax == "h" else p1[0]
                        mag = abs(lane - ref)
                    else:
                        mag = abs(float(d.get("off", 300.0)))
                    sh, _sgn, _flp, err = _create_linear_dim_raw(ax, p1, p2, lane, mag, nrm)
                    if sh is None:
                        for prev in seg_handles:
                            try:
                                vs.DelObject(prev)
                            except Exception:
                                pass
                        raise RuntimeError("chain segment %d failed: %s" % (i, err))
                    seg_handles.append(sh)

                # Combine consecutive segments into a true VW chain dimension
                chained = seg_handles[0]
                leftover = []
                for nxt in seg_handles[1:]:
                    combined = None
                    try:
                        combined = vs.CreateChainDimension(chained, nxt)
                    except Exception:
                        combined = None
                    if combined:
                        chained = combined
                    else:
                        leftover.append(nxt)

                warns = []
                final_handles = [chained] + leftover
                uuids = []
                for fh in final_handles:
                    fh2, u = _finalize_vp_dim(fh, vp, p, d, warns)
                    uuids.append(u)
                rec.update({
                    "uuid": uuids[0],
                    "uuids": uuids,
                    "chained_single_object": len(uuids) == 1,
                    "viewport": vp_name,
                    "annotation": True,
                })
                if warns:
                    rec["warnings"] = warns
                made += 1
                out.append(rec)

            # ---------------- 3. BASELINE DIMENSION ----------------
            elif kind == "baseline":
                ax = str(d.get("axis", "h")).lower()
                if ax not in DIM_TYPE:
                    raise ValueError("baseline axis must be 'h', 'v', or 'a'")
                step = float(d.get("step", 300.0))
                if d.get("snap_origin"):
                    orig = _resolve_snap_anchor(d["snap_origin"], vp_xf=vp_xf)
                    orig_snapped = True
                elif isinstance(d.get("origin"), (list, tuple)):
                    orig = (float(d["origin"][0]), float(d["origin"][1]))
                    orig_snapped = False
                else:
                    at = float(d["at"])
                    ov = float(d["origin"])
                    orig = (ov, at) if ax == "h" else (at, ov)
                    orig_snapped = False

                targets = []
                target_snapped = []
                if d.get("snap_targets"):
                    for st in d["snap_targets"]:
                        targets.append(_resolve_snap_anchor(st, vp_xf=vp_xf))
                        target_snapped.append(True)
                else:
                    for tg in d.get("targets") or []:
                        if isinstance(tg, (list, tuple)):
                            targets.append((float(tg[0]), float(tg[1])))
                        else:
                            at = float(d["at"])
                            tv = float(tg)
                            targets.append((tv, at) if ax == "h" else (at, tv))
                        target_snapped.append(False)
                if not targets:
                    raise ValueError("baseline dim requires 'targets' or 'snap_targets'")

                rec = {"kind": "baseline", "axis": ax, "step": step, "tiers": []}
                if d_req_geom:
                    check_list = [(orig, orig_snapped, "origin")] + [
                        (targets[i], target_snapped[i], "target[%d]" % i) for i in range(len(targets))
                    ]
                    err_info = _check_points_on_geometry(check_list, get_geom(vp), d_tol)
                    if err_info:
                        rec.update(err_info)
                        out.append(rec)
                        continue

                base_lane = float(d["lane"]) if d.get("lane") is not None else None
                base_off = float(d.get("off", 300.0))
                tier_uuids = []
                warns = []
                for idx, tg in enumerate(targets):
                    nrm = _side_normal(d.get("side"), ax, orig, tg)
                    if ax == "a":
                        cur_lane = None
                        cur_mag = abs(base_off) + idx * abs(step)
                    elif base_lane is not None:
                        ref = orig[1] if ax == "h" else orig[0]
                        direction = 1.0 if base_lane >= ref else -1.0
                        cur_lane = base_lane + direction * idx * abs(step)
                        cur_mag = abs(cur_lane - ref)
                    else:
                        direction = (nrm[1] if ax == "h" else nrm[0]) or 1.0
                        ref = orig[1] if ax == "h" else orig[0]
                        cur_mag = abs(base_off) + idx * abs(step)
                        cur_lane = ref + direction * cur_mag
                    th, _sgn, _flp, err = _create_linear_dim_raw(ax, orig, tg, cur_lane, cur_mag, nrm)
                    if th is None:
                        rec["tiers"].append({"index": idx, "error": err or "failed"})
                        continue
                    th2, u = _finalize_vp_dim(th, vp, p, d, warns)
                    tier_uuids.append(u)
                    t_rec = {"index": idx, "uuid": u, "target": list(tg)}
                    try:
                        t_rec["text"] = str(vs.GetDimText(th2))
                    except Exception:
                        pass
                    rec["tiers"].append(t_rec)
                rec.update({"uuids": tier_uuids, "viewport": vp_name, "annotation": True})
                if warns:
                    rec["warnings"] = warns
                made += len(tier_uuids)
                out.append(rec)

            # ---------------- 4. ANGULAR DIMENSION ----------------
            elif kind == "angular":
                snapped_all = False
                if d.get("snap_lines"):
                    u1, u2 = d["snap_lines"][0], d["snap_lines"][1]
                    h1, h2 = get_obj_by_uuid(u1), get_obj_by_uuid(u2)
                    xf1 = None if _is_in_vp_space(h1) else vp_xf
                    xf2 = None if _is_in_vp_space(h2) else vp_xf
                    a1 = _vp_map_pt(*_nums(vs.GetSegPt1(h1))[:2], xf1)
                    a2 = _vp_map_pt(*_nums(vs.GetSegPt2(h1))[:2], xf1)
                    b1 = _vp_map_pt(*_nums(vs.GetSegPt1(h2))[:2], xf2)
                    b2 = _vp_map_pt(*_nums(vs.GetSegPt2(h2))[:2], xf2)
                    vert = _line_intersection(a1, a2, b1, b2)
                    p1 = a1 if math.hypot(a1[0] - vert[0], a1[1] - vert[1]) >= math.hypot(a2[0] - vert[0], a2[1] - vert[1]) else a2
                    p2 = b1 if math.hypot(b1[0] - vert[0], b1[1] - vert[1]) >= math.hypot(b2[0] - vert[0], b2[1] - vert[1]) else b2
                    snapped_all = True
                else:
                    vert = (float(d["vertex"][0]), float(d["vertex"][1]))
                    p1 = (float(d["p1"][0]), float(d["p1"][1]))
                    p2 = (float(d["p2"][0]), float(d["p2"][1]))

                rec = {"kind": "angular", "vertex": list(vert), "p1": list(p1), "p2": list(p2)}
                if d_req_geom and not snapped_all:
                    err_info = _check_points_on_geometry(
                        [(vert, False, "vertex"), (p1, False, "p1"), (p2, False, "p2")],
                        get_geom(vp),
                        d_tol,
                    )
                    if err_info:
                        rec.update(err_info)
                        out.append(rec)
                        continue

                default_off = 0.5 * min(
                    math.hypot(p1[0] - vert[0], p1[1] - vert[1]),
                    math.hypot(p2[0] - vert[0], p2[1] - vert[1]),
                )
                offset = float(d.get("offset", max(default_off, 100.0)))
                pos_angle = float(d.get("pos_angle", 0.0))
                vs.AngularDim(p1, p2, vert, offset, 771, 770, pos_angle)
                h = vs.LNewObj()
                if not h:
                    raise RuntimeError("vs.AngularDim created no object")
                warns = []
                h, uuid = _finalize_vp_dim(h, vp, p, d, warns)
                rec.update({
                    "uuid": uuid,
                    "viewport": vp_name,
                    "annotation": True,
                    "bbox": [round(v, 1) for v in _bbox(h)],
                })
                try:
                    rec["text"] = str(vs.GetDimText(h))
                except Exception:
                    pass
                if warns:
                    rec["warnings"] = warns
                made += 1
                out.append(rec)

            # ---------------- 5. RADIAL & DIAMETER DIMENSIONS ----------------
            elif kind in ("radial", "diameter"):
                is_radial = (kind == "radial")
                snapped_circle = False
                if d.get("uuid"):
                    ch = get_obj_by_uuid(d["uuid"])
                    cb = _bbox(ch)
                    raw_cx = (cb[0] + cb[2]) / 2.0
                    raw_cy = (cb[1] + cb[3]) / 2.0
                    xf_c = None if _is_in_vp_space(ch) else vp_xf
                    cx, cy = _vp_map_pt(raw_cx, raw_cy, xf_c)
                    r = ((cb[2] - cb[0]) + (cb[3] - cb[1])) / 4.0
                    snapped_circle = True
                else:
                    cx = float(d["cx"])
                    cy = float(d["cy"])
                    r = float(d["radius"])
                if r <= 0.0:
                    raise ValueError("%s radius must be > 0" % kind)

                ang_rad = math.radians(float(d.get("angle", 45.0)))
                ex = cx + r * math.cos(ang_rad)
                ey = cy + r * math.sin(ang_rad)
                rec = {"kind": kind, "cx": cx, "cy": cy, "radius": r}

                if d_req_geom and not snapped_circle:
                    err_info = _check_points_on_geometry(
                        [((cx, cy), False, "center"), ((ex, ey), False, "circumference")],
                        get_geom(vp),
                        d_tol,
                    )
                    if err_info:
                        rec.update(err_info)
                        out.append(rec)
                        continue

                box1 = (cx - r, cy + r)
                box2 = (cx + r, cy - r)
                start_pt = (cx, cy) if is_radial else (cx - r * math.cos(ang_rad), cy - r * math.sin(ang_rad))
                end_pt = (ex, ey)
                text_off = float(d.get("text_offset", max(r * 0.5, 50.0)))
                shoulder = float(d.get("shoulder", max(r * 0.25, 25.0)))

                # Self-verifying dimType: try (1, 0) for radial and (0, 1) for diameter
                order = (1, 0) if is_radial else (0, 1)
                h = None
                chosen_dt = order[0]
                for attempt_idx, dt_cand in enumerate(order):
                    vs.CircularDim(start_pt, end_pt, box1, box2, text_off, dt_cand, 771, 770, shoulder)
                    cand = vs.LNewObj()
                    if not cand:
                        continue
                    chosen_dt = dt_cand
                    if attempt_idx == 0:
                        try:
                            txt = str(vs.GetDimText(cand))
                            val = _extract_dim_number(txt)
                            looks_diam = ("Ø" in txt or "⌀" in txt or "ø" in txt)
                            looks_rad = txt.strip().upper().startswith("R")
                            wrong = False
                            if is_radial and (looks_diam or (val is not None and abs(val - 2.0 * r) < abs(val - r))):
                                wrong = True
                            elif (not is_radial) and (looks_rad or (val is not None and abs(val - r) < abs(val - 2.0 * r))):
                                wrong = True
                            if wrong:
                                vs.DelObject(cand)
                                continue
                        except Exception:
                            pass
                    h = cand
                    break

                if not h:
                    raise RuntimeError("vs.CircularDim created no object")
                warns = []
                h, uuid = _finalize_vp_dim(h, vp, p, d, warns)
                rec.update({
                    "uuid": uuid,
                    "dim_type": chosen_dt,
                    "viewport": vp_name,
                    "annotation": True,
                    "bbox": [round(v, 1) for v in _bbox(h)],
                })
                try:
                    rec["text"] = str(vs.GetDimText(h))
                except Exception:
                    pass
                if warns:
                    rec["warnings"] = warns
                made += 1
                out.append(rec)

            else:
                out.append({
                    "kind": kind,
                    "error": "unsupported dimension kind '%s' (expected h|v|a|chain|baseline|angular|radial|diameter)" % kind,
                })
        except Exception as e:
            out.append({"kind": kind, "error": str(e)})

    CTX.changed = CTX.changed or made > 0
    return {"made": made, "requested": len(dims_list), "dims": out}


def _find_obj(layer, cls=None, near=None, tn=None):
    lh = vs.GetLayerByName(str(layer))
    best, barea = None, None
    if not lh:
        return None
    h = vs.FInLayer(lh)
    while h:
        try:
            if (cls is None or (vs.GetClass(h) or "None") == cls) and (tn is None or _type(h) == tn):
                b = _bbox(h)
                if near is None or (
                    b[0] - 0.05 <= near[0] <= b[2] + 0.05 and b[1] - 0.05 <= near[1] <= b[3] + 0.05
                ):
                    a = (b[2] - b[0]) * (b[3] - b[1]) + 1e-6
                    if barea is None or a < barea:
                        best, barea = h, a
        except Exception:
            pass
        h = vs.NextObj(h)
    return best


def _copy_attrs(src, dst, done):
    for g, s in (
        ("GetFPat", "SetFPat"),
        ("GetFillFore", "SetFillFore"),
        ("GetFillBack", "SetFillBack"),
        ("GetPenFore", "SetPenFore"),
        ("GetPenBack", "SetPenBack"),
        ("GetLW", "SetLW"),
        ("GetLSN", "SetLSN"),
    ):
        try:
            v = getattr(vs, g)(src)
            getattr(vs, s)(dst, v)
            done.append(g)
        except Exception as e:
            done.append("%s!%s" % (g, str(e)[:40]))


@command("clone_detail")
def cmd_clone_detail(p):
    """Edit/clone details on ONE layer with ops: delete / poly / mirror / dup / text."""
    layer = str(p["layer"])
    CTX.goto_layer(layer)
    out = []
    for op in p.get("ops", []):
        r = {"op": op.get("op"), "label": op.get("label")}
        try:
            kind = op["op"]
            src = None
            if op.get("src"):
                s = op["src"]
                src = _find_obj(layer, s.get("class"), s.get("near"), s.get("tn"))
                if not src:
                    r["error"] = "source not found %s" % s
                    out.append(r)
                    continue
            if kind == "delete":
                if not src:
                    r["error"] = "src required for delete"
                elif _type(src) in NEVER_DELETE:
                    r["error"] = "protected object type"
                else:
                    vs.DelObject(src)
                    r["deleted"] = True
            elif kind in ("poly", "mirror"):
                if kind == "mirror":
                    if not src:
                        raise ValueError("src required for mirror")
                    ax, dy = float(op["axis_x"]), float(op.get("dy", 0.0))
                    n = int(vs.GetVertNum(src))
                    pts = []
                    for i in range(1, n + 1):
                        v = _vertex(src, i)
                        pts.append((2.0 * ax - v[0], v[1] + dy))
                    closed = _is_poly_closed(src, default=bool(op.get("closed", True)))
                else:
                    pts = op["pts"]
                    closed = bool(op.get("closed", True))
                h = _build_poly(pts, closed=closed, fillet_radius=op.get("fillet_radius"))
                if not h:
                    raise RuntimeError("no object created")
                done = []
                if src:
                    _copy_attrs(src, h, done)
                    r["copied"] = done
                    r["src_class"] = vs.GetClass(src)
                warns = []
                dec = {
                    k: op[k]
                    for k in ("class", "class_name", "name", "fill_rgb", "no_fill", "pen_rgb", "line_weight")
                    if k in op
                }
                if src and "class" not in dec and "class_name" not in dec:
                    dec["class"] = vs.GetClass(src)
                _decorate(h, dec, warns)
                if warns:
                    r["warnings"] = warns
                r["uuid"] = get_uuid(h)
                r["n"] = len(pts)
            elif kind == "dup":
                if not src:
                    raise ValueError("src required for dup")
                h = vs.HDuplicate(src, float(op.get("dx", 0.0)), float(op.get("dy", 0.0)))
                r["uuid"] = get_uuid(h)
                r["b"] = [round(v, 2) for v in _bbox(h)]
            elif kind == "text":
                x, y = float(op["x"]), float(op["y"])
                vs.TextOrigin((x, y))
                vs.CreateText(str(op["text"]))
                h = vs.LNewObj()
                warns = []
                _decorate(h, {k: op[k] for k in ("class", "class_name", "name") if k in op}, warns)
                _apply_text_formatting(h, op, warns)
                if op.get("angle") is not None:
                    vs.HRotate(h, (x, y), float(op["angle"]))
                r["uuid"] = get_uuid(h)
            else:
                r["error"] = "unknown op '%s'" % kind
        except Exception as e:
            r["error"] = str(e)[:150]
        out.append(r)
    CTX.changed = True
    return {"ops": out, "errors": sum(1 for o in out if "error" in o)}



# ---------------------------------------------------------------------------
# Sub-engines (extracted cleanly; auto-reloaded whenever cmd_draw reloads)
# ---------------------------------------------------------------------------
import importlib as _importlib
import os as _os
import sys as _sys

_rt_dir = _os.path.dirname(_os.path.abspath(__file__))
if _rt_dir not in _sys.path:
    _sys.path.insert(0, _rt_dir)

try:
    from . import dim_engine as _dim_engine
    from . import tag_engine as _tag_engine
    from . import millwork_engine as _millwork_engine
except ImportError:
    import dim_engine as _dim_engine
    import tag_engine as _tag_engine
    import millwork_engine as _millwork_engine

_importlib.reload(_dim_engine)
_importlib.reload(_tag_engine)
_importlib.reload(_millwork_engine)
