"""Drawing specs (2 commands): read the names a spec may use, and draw a checked spec.

The MCP server checks a spec first (vectorworks_mcp/spec.py: native-shape guard, names, doors in
walls, dimensions on geometry) and sends only the normalised elements here, already in document
units. Doors and windows are not drawn here: the server inserts them into the new walls with the
native insert_opening command after this command returns.

Strictly Python 3.9.2 compatible and stdlib-only.
"""
import math
import vs

try:
    from .vw_utils import (
        CTX,
        T_DIM,
        T_LINE,
        T_OVAL,
        T_POLYGON,
        T_POLYLINE,
        T_ROUNDRECT,
        T_SYMBOL,
        T_TEXT,
        T_WALL,
        _all_layers,
        _apply_text_formatting,
        _build_poly,
        _class_list,
        _decorate,
        command,
        get_units_info,
        get_uuid,
    )
    from .cmd_draw import _create_linear_dim_raw, _draw_arc_raw, _draw_rrect_raw, _set_wall_thickness, cmd_shape_op
    from .cmd_space import REC as SPACE_REC, _apply as _apply_space
except ImportError:
    from vw_utils import (
        CTX,
        T_DIM,
        T_LINE,
        T_OVAL,
        T_POLYGON,
        T_POLYLINE,
        T_ROUNDRECT,
        T_SYMBOL,
        T_TEXT,
        T_WALL,
        _all_layers,
        _apply_text_formatting,
        _build_poly,
        _class_list,
        _decorate,
        command,
        get_units_info,
        get_uuid,
    )
    from cmd_draw import _create_linear_dim_raw, _draw_arc_raw, _draw_rrect_raw, _set_wall_thickness, cmd_shape_op
    from cmd_space import REC as SPACE_REC, _apply as _apply_space

# BuildResourceList object types (checked live in Vectorworks 2026).
RES_SYMBOL = 16
RES_HATCH = 66
RES_LINE_TYPE = 96
RES_TEXT_STYLE = 109
RES_WALL_STYLE = 127
LAYER_TYPE_SHEET = 2
MAX_NAMES = 5000
STYLE_KEYS = ("class", "fill_rgb", "no_fill", "pen_rgb", "line_weight_mm", "by_class", "hatch", "line_type",
              "start_marker", "end_marker", "marker_size_mm")


def _resource_names(res_type):
    try:
        lst, n = vs.BuildResourceList(res_type, 0, "")
    except Exception:
        return []
    out = []
    for i in range(1, min(int(n), MAX_NAMES) + 1):
        nm = vs.GetNameFromResourceList(lst, i)
        if nm:
            out.append(nm)
    return out


def _wall_style_width(name):
    """Overall thickness of a wall style: the sum of its components (GetWallWidth on a style
    does not match the thickness a wall gets from it)."""
    h = vs.GetObject(str(name))
    if not h:
        return None
    try:
        ok, n = vs.GetNumberOfComponents(h)
        if ok and int(n) > 0:
            total = 0.0
            for i in range(1, int(n) + 1):
                okw, w = vs.GetComponentWidth(h, i)
                if okw:
                    total += float(w)
            if total > 0:
                return total
    except Exception:
        pass
    try:
        return float(vs.GetWallWidth(h)) or None
    except Exception:
        return None


@command("spec_context", mutating=False)
def cmd_spec_context(p):
    """Names a drawing spec may use: design layers, classes, symbols, hatches, line types, text and
    wall styles."""
    units = get_units_info()
    layers = []
    for lh in _all_layers():
        try:
            if int(vs.GetObjectVariableInt(lh, 154)) == LAYER_TYPE_SHEET:
                continue
        except Exception:
            pass
        nm = vs.GetLName(lh)
        if nm:
            layers.append(nm)
    active = vs.ActLayer()
    wall_styles = _resource_names(RES_WALL_STYLE)
    widths = {}
    for nm in wall_styles:
        w = _wall_style_width(nm)
        if w:
            widths[nm] = w
    return {
        "unit_mm": units.get("unit_to_mm"),
        "unit_mark": units.get("length_mark"),
        "active_layer": vs.GetLName(active) if active else None,
        "layers": layers,
        "classes": _class_list(),
        "symbols": list(CTX.symbol_names()),
        "hatches": _resource_names(RES_HATCH),
        "line_types": _resource_names(RES_LINE_TYPE),
        "text_styles": _resource_names(RES_TEXT_STYLE),
        "wall_styles": wall_styles,
        "wall_style_widths": widths,
    }


def _xy(v):
    if isinstance(v, dict):
        return float(v["x"]), float(v["y"])
    return float(v[0]), float(v[1])


def _rect_params(el):
    (x1, y1), (x2, y2) = _xy(el["p1"]), _xy(el["p2"])
    return (x1 + x2) / 2.0, (y1 + y2) / 2.0, abs(x2 - x1), abs(y2 - y1)


def _draw_rect(el):
    (x1, y1), (x2, y2) = _xy(el["p1"]), _xy(el["p2"])
    vs.Rect((min(x1, x2), max(y1, y2)), (max(x1, x2), min(y1, y2)))
    h = vs.LNewObj()
    ang = float(el.get("angle") or 0.0)
    if h and ang:
        vs.HRotate(h, ((x1 + x2) / 2.0, (y1 + y2) / 2.0), ang)
    return h


def _draw_one(el, warns):
    """Draw one element on the active layer; return its handle (decorated by the caller)."""
    k = el["kind"]
    if k == "line":
        vs.MoveTo(_xy(el["p1"]))
        vs.LineTo(_xy(el["p2"]))
        return vs.LNewObj(), T_LINE
    if k == "rect":
        return _draw_rect(el), None
    if k == "rrect":
        cx, cy, w, hgt = _rect_params(el)
        _draw_rrect_raw({"cx": cx, "cy": cy, "width": w, "height": hgt, "rx": float(el["radius"]),
                         "angle": float(el.get("angle") or 0.0)})
        return vs.LNewObj(), T_ROUNDRECT
    if k == "circle":
        cx, cy = _xy(el["center"])
        r = float(el["radius"])
        vs.Oval((cx - r, cy + r), (cx + r, cy - r))
        return vs.LNewObj(), T_OVAL
    if k == "oval":
        (x1, y1), (x2, y2) = _xy(el["p1"]), _xy(el["p2"])
        vs.Oval((min(x1, x2), max(y1, y2)), (max(x1, x2), min(y1, y2)))
        h = vs.LNewObj()
        ang = float(el.get("angle") or 0.0)
        if h and ang:
            vs.HRotate(h, ((x1 + x2) / 2.0, (y1 + y2) / 2.0), ang)
        return h, T_OVAL
    if k == "arc":
        cx, cy = _xy(el["center"])
        _draw_arc_raw({"cx": cx, "cy": cy, "radius": float(el["radius"]), "start_angle": float(el["start"]),
                       "sweep_angle": float(el["sweep"])})
        return vs.LNewObj(), None
    if k == "poly":
        _build_poly(el["points"], closed=bool(el.get("closed", False)), fillet_radius=el.get("fillet_radius"))
        return vs.LNewObj(), (T_POLYGON, T_POLYLINE)
    if k == "hatch":
        if el.get("points") is not None:
            _build_poly(el["points"], closed=True)
            h = vs.LNewObj()
        else:
            h = _draw_rect(el)
        return h, None
    if k == "wall":
        t = el.get("thickness")
        if t is not None:
            vs.DoubLines(float(t))
        vs.Wall(_xy(el["p1"]), _xy(el["p2"]))
        h = vs.LNewObj()
        if h and el.get("style"):
            vs.SetWallStyle(h, str(el["style"]), 0, 0)
        if h and t is not None and not el.get("style"):
            w = _set_wall_thickness(h, t)
            if w:
                warns.append("%s: %s" % (el.get("id"), w))
        if h and el.get("height") is not None:
            vs.SetWallHeights(h, float(el["height"]), float(el["height"]))
        return h, T_WALL
    if k == "symbol":
        name = str(el["name"])
        if name not in CTX.symbol_names():
            raise ValueError("symbol '%s' is not in this document" % name)
        x, y = _xy(el["at"])
        vs.Symbol(name, (x, y), float(el.get("rotation") or 0.0))
        h = vs.LNewObj()
        if h and el.get("mirror"):
            ang = math.radians(float(el.get("rotation") or 0.0))
            # Mirror across the symbol's own vertical axis through its insertion point.
            axis = (x - math.sin(ang), y + math.cos(ang))
            res = vs.Mirror(h, False, (x, y), axis)
            if res:
                h = res
            # Vectorworks mirrors a symbol as if it stood at the drawing origin: the flip and
            # rotation are right, the position is not. Move it back to its insertion point.
            loc = vs.GetSymLoc(h)
            if abs(loc[0] - x) > 1e-6 or abs(loc[1] - y) > 1e-6:
                vs.HMove(h, x - loc[0], y - loc[1])
        return h, T_SYMBOL
    if k == "space":
        _build_poly(el["points"], closed=True)
        poly = vs.LNewObj()
        if not poly:
            raise RuntimeError("Vectorworks could not build the Space outline")
        h = vs.CreateCustomObjectPath(SPACE_REC, poly, None)
        if not h:
            raise RuntimeError("Vectorworks could not create a Space (is the Space plug-in available?)")
        _apply_space(h, el.get("name"), el.get("number"), {})
        vs.ResetObject(h)
        return h, None
    if k == "text":
        x, y = _xy(el["at"])
        vs.TextOrigin((x, y))
        vs.CreateText(str(el["text"]))
        h = vs.LNewObj()
        if h and el.get("style"):
            idx = int(vs.Name2Index(str(el["style"])))
            if idx <= 0:
                raise ValueError("no text style named '%s'" % el["style"])
            vs.SetTextStyleRef(h, idx)
        if h:
            _apply_text_formatting(h, el, warns)
            if el.get("angle"):
                vs.HRotate(h, (x, y), float(el["angle"]))
        return h, T_TEXT
    if k == "dimension":
        return _draw_dimension(el, warns), T_DIM
    raise ValueError("kind '%s' cannot be drawn by apply_spec" % k)


def _draw_dimension(el, warns):
    """A linear dimension on the design layer, on the side given by the sign of offset."""
    p1, p2 = _xy(el["p1"]), _xy(el["p2"])
    off = float(el.get("offset") if el.get("offset") is not None else 0.0)
    orient = str(el.get("orient") or "auto").lower()
    if orient == "auto":
        if abs(p1[1] - p2[1]) < 1e-9:
            orient = "h"
        elif abs(p1[0] - p2[0]) < 1e-9:
            orient = "v"
        else:
            orient = "a"
    ax = {"h": "h", "horizontal": "h", "v": "v", "vertical": "v"}.get(orient, "a")
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    ln = math.hypot(dx, dy) or 1.0
    if ax == "h":
        nrm = (0.0, 1.0 if off >= 0 else -1.0) if dx >= 0 else (0.0, -1.0 if off >= 0 else 1.0)
    elif ax == "v":
        nrm = (-1.0 if off >= 0 else 1.0, 0.0) if dy >= 0 else (1.0 if off >= 0 else -1.0, 0.0)
    else:
        s = 1.0 if off >= 0 else -1.0
        nrm = (-dy / ln * s, dx / ln * s)
    mag = abs(off) if abs(off) > 0 else ln * 0.1
    h, _sign, _flipped, err = _create_linear_dim_raw(ax, p1, p2, None, mag, nrm)
    if not h:
        raise RuntimeError("dimension not created: %s" % (err or "unknown"))
    return h


def _apply_region(el, ids, items):
    """Combine earlier spec elements with a native surface operation (see cmd_shape_op)."""
    eid = el.get("id")
    of = [str(x) for x in (el.get("of") or [])]
    missing = [x for x in of if x not in ids]
    if missing:
        raise ValueError("region operands were not drawn: %s" % ", ".join(missing))
    payload = dict((key, el[key]) for key in STYLE_KEYS if key in el)
    payload.update({"op": el.get("op"), "uuids": [ids[x] for x in of], "distance": el.get("distance"),
                    "smooth_corners": el.get("smooth_corners"), "keep_originals": el.get("keep_originals")})
    res = cmd_shape_op(payload)
    item = {"id": eid, "kind": "region", "op": res.get("op"), "uuid": res["uuid"]}
    if res.get("warnings"):
        item["warnings"] = res["warnings"]
    consumed = set(res.get("consumed") or [])
    for x in of:
        if ids.get(x) in consumed:
            ids.pop(x, None)
            for it in items:
                if it.get("id") == x:
                    it["consumed_by"] = eid
    return item


@command("apply_spec")
def cmd_apply_spec(p):
    """Draw checked spec elements on one design layer (the caller wraps this in one undo step).

    elements: normalised spec elements (document units). Doors/windows are refused here.
    Returns ids -> uuid for every element drawn and a list of per-element errors."""
    layer = p.get("layer")
    if not layer or not vs.GetLayerByName(str(layer)):
        raise ValueError("no layer named '%s'" % layer)
    CTX.goto_layer(str(layer))
    elements = p.get("elements") or []
    # Creating a class makes it the active class; restore it before each element so an element
    # without a class does not take the previous element's class.
    try:
        start_class = vs.ActiveClass()
    except Exception:
        start_class = None
    ids = {}
    items = []
    for el in elements:
        eid, k = el.get("id"), el.get("kind")
        warns = []
        try:
            if start_class and vs.ActiveClass() != start_class:
                vs.NameClass(start_class)
            if k in ("door", "window"):
                raise ValueError("doors/windows are inserted by the server after apply_spec")
            if k == "region":
                item = _apply_region(el, ids, items)
                items.append(item)
                if "uuid" in item:
                    ids[eid] = item["uuid"]
                continue
            h, expect = _draw_one(el, warns)
            if not h:
                raise RuntimeError("object was not created")
            # Only the style keys: 'name' of a symbol/Space is not an object name.
            _decorate(h, dict((key, el[key]) for key in STYLE_KEYS if key in el), warns)
            CTX.changed = True
            uuid = get_uuid(h)
            ids[eid] = uuid
            item = {"id": eid, "kind": k, "uuid": uuid}
            if warns:
                item["warnings"] = warns
            items.append(item)
        except Exception as e:
            items.append({"id": eid, "kind": k, "error": str(e)[:200]})
    if start_class and vs.ActiveClass() != start_class:
        vs.NameClass(start_class)
    return {
        "layer": str(layer),
        "made": len(ids),
        "requested": len(elements),
        "ids": ids,
        "items": items,
        "errors": [i for i in items if "error" in i],
    }
