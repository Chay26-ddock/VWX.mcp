"""Battle-tested Vectorworks 2026 Python (vs.*) utilities, guards, and registry.

Strictly Python 3.9.2 compatible and stdlib-only.
"""
import math
import re
import vs

# ---------------------------------------------------------------------------
# Node type codes (SDK: Kernel/API/Objs.TDType.h)
# ---------------------------------------------------------------------------
T_LINE = 2
T_RECT = 3
T_OVAL = 4
T_POLYGON = 5
T_ARC = 6
T_TEXT = 10
T_GROUP = 11
T_ROUNDRECT = 13
T_SYMBOL = 15
T_SYMDEF = 16
T_LOCUS = 17
T_POLYLINE = 21
T_EXTRUDE = 24
T_POLY3D = 25
T_LAYER = 31
T_LOCUS3D = 9
T_DIM = 63
T_WALL = 68
T_SLAB = 71
T_PARAMETRIC = 86
T_VIEWPORT = 122

TYPE_NAMES = {
    T_LINE: "line",
    T_RECT: "rectangle",
    T_OVAL: "oval",
    T_POLYGON: "polygon",
    T_ARC: "arc",
    T_LOCUS3D: "3d locus",
    T_TEXT: "text",
    T_GROUP: "group",
    T_ROUNDRECT: "rounded rectangle",
    T_SYMBOL: "symbol",
    T_SYMDEF: "symbol definition",
    T_LOCUS: "locus",
    T_POLYLINE: "polyline",
    T_EXTRUDE: "extrude",
    T_POLY3D: "3d polygon",
    T_LAYER: "layer",
    T_DIM: "dimension",
    T_WALL: "wall",
    T_SLAB: "slab",
    T_PARAMETRIC: "plug-in object",
    T_VIEWPORT: "viewport",
}

NEVER_DELETE = (T_LAYER, T_SYMDEF)

# Viewport sub-group constants & dimension styling constants
VP_CROP = 1
VP_ANNOTATION = 2
VP_CACHE = 3
VP_SCALE_VAR = 1003

DIM_TYPE = {"h": 0, "v": 1, "a": 4}
DIM_STYLE_PAPER_REAL = {2: 0.5, 43: 0.5, 17: 3.52778, 40: 10.0, 1238: 10.0, 1239: 10.0}
DIM_STYLE_SCALE_REAL = (1236, 1237)
# Do NOT hardcode ov 1248 (file-specific TextStyle refID that does not exist across files)
DIM_STYLE_INT = {}

# Polyline vertex types (MiniCadCallBacks.h:713)
VERTEX_TYPES = {
    "corner": 0,
    "bezier": 1,
    "cubic": 2,
    "arc": 3,
    "fillet": 3,
    "radius": 4,
}

# Text formatting constants (MiniCadCallBacks.h:570-647)
TEXT_H_ALIGN = {
    "left": 1,
    "center": 2,
    "right": 3,
    "justify": 4,
}
TEXT_V_ALIGN = {
    "top": 1,
    "top_box": 1,
    "top_baseline": 2,
    "center": 3,
    "center_box": 3,
    "bottom_baseline": 4,
    "bottom": 5,
    "bottom_box": 5,
}
TEXT_SPACING = {
    "custom": 0,
    "single": 2,
    "1.5": 3,
    "three_halves": 3,
    "double": 4,
}

# Viewport view -> (ovViewportProjectionType=1000, ovViewportViewType=1007)
VP_VIEW_MAP = {
    "top_plan": (6, 0),
    "top": (0, 7),
    "front": (0, 3),
    "back": (0, 4),
    "left": (0, 5),
    "right": (0, 6),
    "bottom": (0, 8),
    "right_iso": (0, 9),
    "left_iso": (0, 10),
    "right_rear_iso": (0, 11),
    "left_rear_iso": (0, 12),
}

# Viewport render mode -> TRenderMode (MiniCadCallBacks.h:2026-2044)
VP_RENDER_MAP = {
    "wireframe": 0,
    "quick": 1,
    "solid": 2,
    "shaded_solid": 3,
    "shaded_no_lines": 4,
    "final_shaded": 5,
    "hidden_line": 6,
    "dashed_hidden_line": 7,
    "shaded": 11,
    "opengl": 11,
    "fast_renderworks": 12,
    "fast_shadow_renderworks": 13,
    "final_renderworks": 14,
    "custom_renderworks": 15,
    "artistic_renderworks": 17,
    "sketch": 18,
}

VP_DETAIL_MAP = {
    "low": 0,
    "medium": 1,
    "high": 2,
}

MAX_DEPTH = 12
MAX_SELECTION = 500

# ---------------------------------------------------------------------------
# Command Registry
# ---------------------------------------------------------------------------
COMMANDS = {}
MUTATING_COMMANDS = set()


def command(name, mutating=True):
    """Register a vw_runtime command handler."""
    def deco(fn):
        COMMANDS[name] = fn
        if mutating:
            MUTATING_COMMANDS.add(name)
        return fn
    return deco


# ---------------------------------------------------------------------------
# Safety Rails: Reserved Layer Guard
# ---------------------------------------------------------------------------
_RESERVED_KEY = "00existingsituation"
RESERVED_LAYERS = {
    "00 Existing Situation": (
        "reserved for the externally referenced ProjectCode_ProjectName_00-ES file "
        "(writing or deleting on this layer causes a namespace collision)"
    ),
}


def _norm_layer_key(name):
    return re.sub(r"[\s_\-]+", "", str(name or "")).lower()


def is_reserved_layer(name):
    return bool(name) and _norm_layer_key(name) == _RESERVED_KEY


def is_reserved_where(where):
    if not where or not where.startswith("layer:"):
        return False
    return is_reserved_layer(where[6:])


def guard_layer(name):
    if is_reserved_layer(name):
        raise ValueError(
            "layer '%s' is reserved for the externally referenced existing-situation file; "
            "writes and deletes are blocked" % name
        )


# ---------------------------------------------------------------------------
# Per-call Execution Context
# ---------------------------------------------------------------------------
class RunContext(object):
    def __init__(self):
        self.reset()

    def reset(self):
        self.classes_ready = set()
        self.orig_layer = None
        self.orig_class = None
        self.keep_active_layer = False
        self.keep_active_class = False
        self.changed = False
        self._sym_names = None

    def symbol_names(self):
        if self._sym_names is None:
            names = []
            h = vs.FSymDef()
            while h:
                n = vs.GetName(h)
                if not n:
                    try:
                        n = vs.GetSymName(h)
                    except Exception:
                        n = None
                if n:
                    names.append(n)
                h = vs.NextSymDef(h)
            self._sym_names = names
        return self._sym_names

    def invalidate_symbols(self):
        self._sym_names = None

    def ensure_class(self, name):
        if name and name not in self.classes_ready:
            vs.NameClass(str(name))
            self.classes_ready.add(str(name))

    def goto_layer(self, name):
        ah = vs.ActLayer()
        active_name = (vs.GetLName(ah) if ah else None) or self.orig_layer
        if name:
            target = str(name)
            guard_layer(target)
            if target != active_name:
                vs.Layer(target)
        else:
            if active_name:
                guard_layer(active_name)


CTX = RunContext()


# ---------------------------------------------------------------------------
# Tuple Flattening, Units & Basic Getters
# ---------------------------------------------------------------------------
def _flat(v):
    if isinstance(v, (list, tuple)):
        for item in v:
            for x in _flat(item):
                yield x
    else:
        yield v


def _nums(v):
    return [float(x) for x in _flat(v)]


def _nl(s):
    return str(s).replace("\r\n", "\n").replace("\r", "\n")


def _type(h):
    """Object type code; falls back to GetTypeN if GetType returns None."""
    t = None
    try:
        t = vs.GetType(h)
    except Exception:
        t = None
    if t is None:
        try:
            t = vs.GetTypeN(h)
        except Exception:
            t = None
    return t


def type_name(t):
    return TYPE_NAMES.get(t, "type %s" % t)


def get_uuid(h):
    return str(vs.GetObjectUuid(h))


def get_obj_by_uuid(uuid):
    h = vs.GetObjectByUuid(str(uuid))
    if not h:
        raise ValueError("no object found with uuid '%s'" % uuid)
    return h


def _bbox(h):
    """Normalized [xmin, ymin, xmax, ymax] bounding box."""
    n = _nums(vs.GetBBox(h))
    x1, y1, x2, y2 = n[0], n[1], n[2], n[3]
    return [min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)]


def _vertex(h, i):
    """Return (x, y, vertex_type, arc_radius) for 1-based vertex index i."""
    n = _nums(vs.GetPolylineVertex(h, i))
    return (
        n[0],
        n[1],
        int(n[2]) if len(n) > 2 else 0,
        n[3] if len(n) > 3 else 0.0,
    )


def _is_poly_closed(h, default=False):
    for fn_name in ("IsPolyClosed", "GetPolyClosed"):
        fn = getattr(vs, fn_name, None)
        if fn is not None:
            try:
                return bool(fn(h))
            except Exception:
                pass
    return default


def _rgb16(rgb):
    """Accept [r, g, b] in 0-255; return 16-bit tuple (0-65535) for VW."""
    return (int(rgb[0]) * 257, int(rgb[1]) * 257, int(rgb[2]) * 257)


def _pen_rgb8(h):
    try:
        v = _nums(vs.GetPenFore(h))
        if len(v) >= 3:
            scale = max(v[:3]) > 255
            return tuple(int(round(x / 257.0)) if scale else int(round(x)) for x in v[:3])
    except Exception:
        pass
    return None


def _fill_rgb8(h):
    try:
        v = _nums(vs.GetFillFore(h))
        if len(v) >= 3:
            scale = max(v[:3]) > 255
            return tuple(int(round(x / 257.0)) if scale else int(round(x)) for x in v[:3])
    except Exception:
        pass
    return None


def _colour_name(c):
    if not c:
        return "?"
    r, g, b = c
    if r > 170 and g < 90 and b < 90:
        return "red"
    if g > 120 and r < 100 and b < 100:
        return "green"
    if r < 40 and g < 40 and b < 40:
        return "black"
    return "other"


def _layer_name(h):
    try:
        lh = vs.GetLayer(h)
        return vs.GetLName(lh) if lh else ""
    except Exception:
        return ""


def get_units_info():
    """Return document units dict: upi, length_mark, area_mark, unit_to_m, unit_to_mm."""
    try:
        u = list(_flat(vs.GetUnits()))
        upi = float(u[3])
        unit_to_m = (0.0254 / upi) if upi else None
        return {
            "upi": upi,
            "length_mark": str(u[4]) if len(u) > 4 else "",
            "area_mark": str(u[5]) if len(u) > 5 else "",
            "unit_to_m": unit_to_m,
            "unit_to_mm": (unit_to_m * 1000.0) if unit_to_m is not None else None,
        }
    except Exception as e:
        return {"error": str(e)}


def mm_to_doc(mm, units=None):
    u = units or get_units_info()
    utm = u.get("unit_to_m")
    if not utm:
        return float(mm)
    return float(mm) * 0.001 / utm


def doc_to_mm(val, units=None):
    u = units or get_units_info()
    utm = u.get("unit_to_m")
    if not utm:
        return float(val)
    return float(val) * utm * 1000.0


def m_to_doc(m, units=None):
    u = units or get_units_info()
    utm = u.get("unit_to_m")
    if not utm:
        return float(m)
    return float(m) / utm


def doc_to_m(val, units=None):
    u = units or get_units_info()
    utm = u.get("unit_to_m")
    if not utm:
        return float(val)
    return float(val) * utm


def _wall_thickness(h):
    """Safely read wall thickness whether GetWallThickness returns (bool, real) or real."""
    try:
        val = vs.GetWallThickness(h)
        if isinstance(val, (list, tuple)):
            if len(val) >= 2:
                return float(val[1]) if val[0] else None
            return float(val[0])
        return float(val)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Collection & Traversal Helpers
# ---------------------------------------------------------------------------
def _all_layers():
    out = []
    lh = vs.FLayer()
    while lh:
        out.append(lh)
        lh = vs.NextLayer(lh)
    return out


def _class_list():
    out = []
    for i in range(1, int(vs.ClassNum()) + 1):
        out.append(vs.ClassList(i))
    return out


def _collect_handles(first_h):
    """Collect a linked list of handles into a Python list BEFORE mutating."""
    out = []
    h = first_h
    while h:
        out.append(h)
        h = vs.NextObj(h)
    return out


def _walk_all(visit, include_symdefs=True, max_depth=MAX_DEPTH):
    """Walk every object across all layers (recursing into groups) and optionally symdefs."""
    def rec(h, where, depth):
        while h:
            try:
                visit(h, where, depth)
                if _type(h) == T_GROUP and depth < max_depth:
                    rec(vs.FInGroup(h), where, depth + 1)
            except Exception:
                pass
            h = vs.NextObj(h)

    lh = vs.FLayer()
    while lh:
        rec(vs.FInLayer(lh), "layer:" + (vs.GetLName(lh) or "?"), 0)
        lh = vs.NextLayer(lh)
    if include_symdefs:
        sd = vs.FSymDef()
        while sd:
            nm = vs.GetName(sd) or "?"
            rec(vs.FInSymDef(sd), "symdef:" + nm, 0)
            sd = vs.NextSymDef(sd)


def _setparent_order_mode(restore_layer_name):
    """Probe whether vs.SetParent appends or prepends on this VW version."""
    mode = "append"
    la = lb = h1 = h2 = None
    try:
        vs.Layer("__vwmcp_tmp_a")
        vs.Layer("__vwmcp_tmp_b")
        la = vs.GetLayerByName("__vwmcp_tmp_a")
        lb = vs.GetLayerByName("__vwmcp_tmp_b")
        vs.Layer("__vwmcp_tmp_a")
        vs.Rect((0.0, 0.0), (10.0, 10.0))
        h1 = vs.LNewObj()
        vs.Rect((20.0, 0.0), (30.0, 10.0))
        h2 = vs.LNewObj()
        vs.SetParent(h1, lb)
        vs.SetParent(h2, lb)
        mode = "append" if vs.FInLayer(lb) == h1 else "prepend"
    except Exception:
        pass
    finally:
        for h in (h1, h2):
            if h:
                try:
                    vs.DelObject(h)
                except Exception:
                    pass
        if restore_layer_name:
            try:
                vs.Layer(restore_layer_name)
            except Exception:
                pass
        for lyr in (la, lb):
            if lyr:
                try:
                    vs.DelObject(lyr)
                except Exception:
                    pass
    return mode


# ---------------------------------------------------------------------------
# Attribute & By-Class Helpers
# ---------------------------------------------------------------------------
_STYLE_LINE = (T_LINE, T_ARC, T_POLYLINE)
_STYLE_SHAPE = (T_RECT, T_OVAL, T_POLYGON, T_ROUNDRECT, T_POLY3D, 111, 113)
_STYLE_DIM = (T_DIM,)
_STYLE_TYPES = _STYLE_LINE + _STYLE_SHAPE + _STYLE_DIM + (T_TEXT,)


def _by_class(fn_name, h):
    try:
        return bool(getattr(vs, fn_name)(h))
    except Exception:
        return None


def _style_attrs(h, t, cl):
    """Return [(label, is_by_class_fn, set_by_class_fn)] safe for object type t."""
    attrs = [
        ("line weight", "IsLWByClass", "SetLWByClass"),
        ("pen colour", "IsPenColorByClass", "SetPenColorByClass"),
    ]
    if t == T_TEXT:
        try:
            if vs.GetClUseTextStyle(cl) and int(vs.GetClTextStyleRef(cl)) != 0:
                attrs.append(("text style", "IsTextStyleByClass", "SetTextStyleByClass"))
        except Exception:
            pass
        return attrs
    attrs.append(("line style", "IsLSByClass", "SetLSByClass"))
    if t in _STYLE_LINE + _STYLE_DIM:
        attrs.append(("marker", "IsMarkerByClass", "SetMarkerByClass"))
    filled = t in _STYLE_SHAPE
    if t == T_POLYLINE:
        filled = _is_poly_closed(h, default=False)
    if filled:
        attrs.append(("fill colour", "IsFillColorByClass", "SetFillColorByClass"))
        attrs.append(("fill pattern", "IsFPatByClass", "SetFPatByClass"))
    return attrs


def _resource_index(name, what):
    """Internal index of a named resource (hatch, line type, text style); ValueError if missing."""
    idx = int(vs.Name2Index(str(name)) or 0)
    if idx <= 0:
        raise ValueError("no %s named '%s' in this drawing" % (what, name))
    return idx


def _set_hatch_fill(h, name):
    """Fill `h` with the named vector hatch (SetFPat takes the negative hatch index)."""
    vs.SetFPat(h, -_resource_index(name, "hatch"))


def _set_line_type(h, name):
    """Give `h` a named line type, e.g. a dashed or centre line (SetLSN takes the negative index)."""
    vs.SetLSN(h, -_resource_index(name, "line type"))


def _set_markers(h, p, warns):
    """Arrowheads / markers at the start and/or end of a line, arc or open polyline.

    The marker shape is the drawing's own default marker (Vectorworks preferences), so arrows
    follow the studio template. `marker_size_mm` (paper size) and `marker_angle` override it."""
    want = {"begin": p.get("start_marker"), "end": p.get("end_marker")}
    if p.get("markers") is not None:
        both = bool(p["markers"])
        want = {"begin": both if want["begin"] is None else want["begin"],
                "end": both if want["end"] is None else want["end"]}
    for side, on in want.items():
        if on is None:
            continue
        getter = vs.GetDefaultBeginningMarker if side == "begin" else vs.GetDefaultEndMarker
        setter = vs.SetObjBeginningMarker if side == "begin" else vs.SetObjEndMarker
        try:
            got = getter()
            _ok, style, angle, size, width, basis, thick = got[:7]
        except Exception:
            style, angle, size, width, basis, thick = 0, 15, 0.125, 0.0625, 0, 0.0
        if p.get("marker_size_mm") is not None:
            size = float(p["marker_size_mm"]) / 25.4  # page inches
            width = size / 2.0
        if p.get("marker_angle") is not None:
            angle = int(p["marker_angle"])
        try:
            ok = setter(h, int(style), int(angle), float(size), float(width), int(basis), float(thick), bool(on))
            if ok is False:
                warns.append("%s marker was not set" % side)
        except Exception as e:
            warns.append("%s marker failed: %s" % (side, e))


# Attributes that `by_class` must leave alone because the caller set them explicitly.
_EXPLICIT_LABELS = {
    "no_fill": ("fill colour", "fill pattern"),
    "fill_rgb": ("fill colour", "fill pattern"),
    "fill_back_rgb": ("fill colour",),
    "fill_pattern": ("fill colour", "fill pattern"),
    "hatch": ("fill colour", "fill pattern"),
    "pen_rgb": ("pen colour",),
    "pen_back_rgb": ("pen colour",),
    "line_weight_mm": ("line weight",),
    "line_weight": ("line weight",),
    "line_style_index": ("line style",),
    "line_type": ("line style",),
    "start_marker": ("marker",),
    "end_marker": ("marker",),
    "markers": ("marker",),
}


def _decorate(h, p, warns):
    """Apply optional common attributes (class, name, fill, hatch, pen, weight, line type,
    markers, opacity, by_class).

    `by_class` sets every attribute the caller did NOT give explicitly to follow the class, so
    e.g. a hatch with by_class keeps its hatch while its pen and line weight come from the class.
    """
    cls = p.get("class") or p.get("class_name")
    explicit = set()
    try:
        if cls:
            CTX.ensure_class(cls)
            vs.SetClass(h, str(cls))
        if p.get("name"):
            vs.SetName(h, str(p["name"]))
    except Exception as e:
        warns.append("attribute error: %s" % e)

    def _apply(key, fn):
        if p.get(key) is None:
            return
        try:
            fn(p[key])
            explicit.update(_EXPLICIT_LABELS.get(key, ()))
        except Exception as e:
            warns.append("%s: %s" % (key, e))

    if p.get("no_fill"):
        _apply("no_fill", lambda v: vs.SetFPat(h, 0))
    elif p.get("fill_rgb"):
        def _fill(v):
            vs.SetFPat(h, 1)
            vs.SetFillFore(h, _rgb16(v))
        _apply("fill_rgb", _fill)
    if p.get("fill_back_rgb"):
        _apply("fill_back_rgb", lambda v: vs.SetFillBack(h, _rgb16(v)))
    _apply("fill_pattern", lambda v: vs.SetFPat(h, int(v)))
    # A hatch goes last among the fill settings so a fill colour cannot overwrite it.
    if p.get("hatch"):
        _apply("hatch", lambda v: _set_hatch_fill(h, v))
    if p.get("pen_rgb"):
        _apply("pen_rgb", lambda v: vs.SetPenFore(h, _rgb16(v)))
    if p.get("pen_back_rgb"):
        _apply("pen_back_rgb", lambda v: vs.SetPenBack(h, _rgb16(v)))
    if p.get("line_weight_mm") is not None:
        _apply("line_weight_mm", lambda v: vs.SetLW(h, int(round(float(v) / 0.0254))))
    elif p.get("line_weight") is not None:
        _apply("line_weight", lambda v: vs.SetLW(h, int(v)))
    _apply("line_style_index", lambda v: vs.SetLSN(h, int(v)))
    if p.get("line_type"):
        _apply("line_type", lambda v: _set_line_type(h, v))
    if any(p.get(k) is not None for k in ("start_marker", "end_marker", "markers")):
        _set_markers(h, p, warns)
        explicit.add("marker")
    opacity_given = any(p.get(k) is not None for k in ("opacity", "pen_opacity", "fill_opacity"))
    if opacity_given:
        try:
            pen_op = int(p.get("pen_opacity", p.get("opacity", 100)))
            fill_op = int(p.get("fill_opacity", p.get("opacity", 100)))
            vs.SetOpacityN(h, pen_op, fill_op)
        except Exception as e:
            warns.append("opacity: %s" % e)

    if p.get("by_class") and not cls:
        try:
            cls = vs.GetClass(h)  # by_class on its own: follow the class the object already has
        except Exception:
            cls = None
    if p.get("by_class") and cls and _type(h) != T_SYMBOL:
        t = _type(h)
        for lbl, _isfn, setfn in _style_attrs(h, t, str(cls)):
            if lbl in explicit:
                continue
            try:
                getattr(vs, setfn)(h)
            except Exception:
                pass
        if not opacity_given:
            try:
                vs.SetOpacityByClassN(h, True, True)
            except Exception:
                pass


def _new_obj_result(p, expect_type=None):
    h = vs.LNewObj()
    if not h:
        raise RuntimeError("object was not created")
    t = _type(h)
    if expect_type is not None and t is not None:
        allowed = expect_type if isinstance(expect_type, tuple) else (expect_type,)
        if t not in allowed:
            raise RuntimeError("created object has unexpected type %s" % t)
    warns = []
    _decorate(h, p, warns)
    CTX.changed = True
    res = {"uuid": get_uuid(h)}
    if warns:
        res["warnings"] = warns
    return h, res


# ---------------------------------------------------------------------------
# Record Helpers
# ---------------------------------------------------------------------------
def _records(h):
    """Return {record_name: {field: value}} for every record attached to handle h."""
    out = {}
    try:
        n = int(vs.NumRecords(h))
    except Exception:
        return out
    for i in range(1, n + 1):
        try:
            r = vs.GetRecord(h, i)
            rn = vs.GetName(r) or ("record%d" % i)
            fields = {}
            for j in range(1, int(vs.NumFields(r)) + 1):
                fn = vs.GetFldName(r, j)
                try:
                    fields[fn] = str(vs.GetRField(h, rn, fn))
                except Exception as e:
                    fields[fn] = "<err %s>" % str(e)[:40]
            out[rn] = fields
        except Exception as e:
            out["record%d" % i] = {"_error": str(e)[:60]}
    return out


# ---------------------------------------------------------------------------
# Object Description & Compact Geometry Helpers
# ---------------------------------------------------------------------------
def _describe(h, layer_name=None, include_records=False):
    t = _type(h)
    rec = {
        "uuid": get_uuid(h),
        "type": t,
        "type_name": type_name(t),
        "name": vs.GetName(h) or "",
        "class": vs.GetClass(h) or "None",
        "layer": layer_name if layer_name is not None else _layer_name(h),
    }
    try:
        rec["bbox"] = _bbox(h)
    except Exception:
        pass
    try:
        if t == T_LINE:
            rec["p1"] = _nums(vs.GetSegPt1(h))[:2]
            rec["p2"] = _nums(vs.GetSegPt2(h))[:2]
        elif t in (T_POLYGON, T_POLYLINE):
            pts, arcs = [], False
            n = int(vs.GetVertNum(h))
            for i in range(1, min(n, 400) + 1):
                x, y, vtype, rad = _vertex(h, i)
                pts.append([x, y])
                if vtype != 0 or abs(rad) > 1e-9:
                    arcs = True
            rec["points"] = pts
            rec["vertex_count"] = n
            rec["closed"] = True if t == T_POLYGON else _is_poly_closed(h, default=False)
            rec["has_arcs"] = arcs
        elif t in (T_RECT, T_ROUNDRECT) and "bbox" in rec:
            x1, y1, x2, y2 = rec["bbox"]
            rec["points"] = [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]
            rec["closed"] = True
        elif t == T_SYMBOL:
            rec["symbol"] = vs.GetSymName(h)
            rec["location"] = _nums(vs.GetSymLoc(h))[:2]
            rec["rotation"] = float(vs.GetSymRot(h))
        elif t == T_TEXT:
            rec["text"] = _nl(vs.GetText(h))
        elif t == T_WALL:
            wt = _wall_thickness(h)
            if wt is not None:
                rec["thickness"] = wt
            try:
                wh = _nums(vs.WallHeight(h))
                if len(wh) >= 2:
                    rec["heights"] = [wh[0], wh[1]]
            except Exception:
                pass
            try:
                rec["p1"] = _nums(vs.GetSegPt1(h))[:2]
                rec["p2"] = _nums(vs.GetSegPt2(h))[:2]
            except Exception:
                pass
        elif t == T_SLAB:
            try:
                rec["height"] = float(vs.GetSlabHeight(h))
            except Exception:
                pass
        elif t == T_DIM:
            try:
                rec["text"] = str(vs.GetDimText(h))
            except Exception:
                pass
        elif t == T_VIEWPORT:
            rec["scale"] = _vp_scale(h)
    except Exception as e:
        rec["geometry_error"] = str(e)

    if include_records:
        rec["records"] = _records(h)
        try:
            rec["pen_rgb"] = list(_pen_rgb8(h)) if _pen_rgb8(h) else None
            rec["fill_pattern"] = int(vs.GetFPat(h))
            if rec["fill_pattern"] == 1:
                rec["fill_rgb"] = list(_fill_rgb8(h)) if _fill_rgb8(h) else None
            rec["line_weight_mils"] = int(vs.GetLW(h))
        except Exception:
            pass
        try:
            hh = _nums(vs.Get3DInfo(h))
            if len(hh) >= 3:
                rec["size_3d"] = [round(v, 3) for v in hh[:3]]
        except Exception:
            pass
    return rec


def _geom(h, depth=0):
    """Compact geometry representation for DWG dumps (recurses groups)."""
    t = _type(h)
    g = {
        "t": type_name(t),
        "tn": t,
        "c": vs.GetClass(h) or "None",
        "b": [round(v, 2) for v in _bbox(h)],
    }
    try:
        if t == T_LINE:
            g["p1"] = [round(v, 2) for v in _nums(vs.GetSegPt1(h))[:2]]
            g["p2"] = [round(v, 2) for v in _nums(vs.GetSegPt2(h))[:2]]
        elif t == T_ARC:
            a = vs.GetArc(h)
            g["arc"] = [round(float(v), 3) for v in _nums(a)[:2]]
        elif t in (T_POLYGON, T_POLYLINE):
            n = int(vs.GetVertNum(h))
            g["pts"] = []
            for i in range(1, min(n, 400) + 1):
                v = _vertex(h, i)
                g["pts"].append([round(v[0], 2), round(v[1], 2), v[2], round(v[3], 2)])
            g["closed"] = True if t == T_POLYGON else _is_poly_closed(h, default=False)
        elif t == T_TEXT:
            g["text"] = _nl(vs.GetText(h))
        elif t == T_SYMBOL:
            g["sym"] = vs.GetSymName(h)
        elif t == T_GROUP and depth < 8:
            kids, c = [], vs.FInGroup(h)
            while c and len(kids) < 500:
                kids.append(_geom(c, depth + 1))
                c = vs.NextObj(c)
            g["kids"] = kids
    except Exception as e:
        g["err"] = str(e)[:80]
    return g


# ---------------------------------------------------------------------------
# Viewport & Dimension Style Helpers
# ---------------------------------------------------------------------------
def _vp_list(layer_name):
    out = []
    lh = vs.GetLayerByName(str(layer_name))
    h = vs.FInLayer(lh) if lh else None
    while h:
        if _type(h) == T_VIEWPORT:
            out.append(h)
        h = vs.NextObj(h)
    return out


def _vp_find(layer_name, ref=None):
    vps = _vp_list(layer_name)
    if not vps:
        raise ValueError("no viewport on layer '%s'" % layer_name)
    if ref is None:
        return vps[0]
    if isinstance(ref, bool):
        raise ValueError("viewport reference cannot be a boolean")
    for h in vps:
        if str(ref) == get_uuid(h) or str(ref) == (vs.GetName(h) or "\0"):
            return h
    if isinstance(ref, int) and 0 <= ref < len(vps):
        return vps[ref]
    if isinstance(ref, str) and ref.strip().isdigit():
        idx = int(ref.strip())
        if 0 <= idx < len(vps):
            return vps[idx]
    raise ValueError(
        "viewport '%s' not found on layer '%s' (%d viewports present)"
        % (ref, layer_name, len(vps))
    )


def _vp_group_children(vp, gtype, cap=40):
    g = vs.GetVPGroup(vp, gtype)
    kids = []
    if not g:
        return None, kids, 0
    n = 0
    c = vs.FInGroup(g)
    while c:
        n += 1
        if len(kids) < cap:
            try:
                kids.append({
                    "t": type_name(_type(c)),
                    "c": vs.GetClass(c) or "None",
                    "b": [round(v, 2) for v in _bbox(c)],
                })
            except Exception as e:
                kids.append({"err": str(e)[:60]})
        c = vs.NextObj(c)
    return g, kids, n


def _vp_scale(vp):
    try:
        v = float(vs.GetObjectVariableReal(vp, VP_SCALE_VAR))
        return v if v > 0 else None
    except Exception:
        return None


_VP_RENDER_REV = {}
for _rk, _rv in VP_RENDER_MAP.items():
    if _rv not in _VP_RENDER_REV or _rk == "shaded":
        _VP_RENDER_REV[_rv] = _rk

_VP_VIEW_REV = {}
for _vk, _vv in VP_VIEW_MAP.items():
    if _vv not in _VP_VIEW_REV:
        _VP_VIEW_REV[_vv] = _vk


def _vp_info(vp, scan=False):
    info = {
        "uuid": get_uuid(vp),
        "name": vs.GetName(vp) or "",
        "class": vs.GetClass(vp) or "None",
        "bbox": [round(v, 2) for v in _bbox(vp)],
        "scale": _vp_scale(vp),
    }
    try:
        info["drawing_number"] = str(vs.GetObjectVariableString(vp, 1033) or "")
    except Exception:
        pass
    try:
        info["drawing_title"] = str(vs.GetObjectVariableString(vp, 1032) or "")
    except Exception:
        pass
    try:
        info["out_of_date"] = bool(vs.GetObjectVariableBoolean(vp, 1004))
    except Exception:
        pass
    try:
        rm_code = int(vs.GetObjectVariableInt(vp, 1001))
        info["render_mode"] = _VP_RENDER_REV.get(rm_code, str(rm_code))
    except Exception:
        pass
    try:
        proj = int(vs.GetObjectVariableInt(vp, 1000))
        vtype = int(vs.GetObjectVariableInt(vp, 1007))
        if proj == 6:
            info["view"] = "top_plan"
        else:
            info["view"] = _VP_VIEW_REV.get((proj, vtype), "custom")
    except Exception:
        pass
    for gt, gname in ((VP_CROP, "crop"), (VP_ANNOTATION, "annotation")):
        try:
            g, kids, n = _vp_group_children(vp, gt)
            info[gname] = {"has_group": bool(g), "count": n, "items": kids}
        except Exception as e:
            info[gname] = {"error": str(e)[:80]}
    try:
        crop = vs.GetVPCropObject(vp)
        if crop:
            info["crop_object_bbox"] = [round(v, 2) for v in _bbox(crop)]
    except Exception as e:
        info["crop_object_error"] = str(e)[:60]
    if scan:
        reals, ints = {}, {}
        for i in range(1, 1300):
            try:
                r = vs.GetObjectVariableReal(vp, i)
                if r and abs(r) < 1e8 and len(reals) < 90:
                    reals[i] = round(float(r), 5)
            except Exception:
                pass
            try:
                n = vs.GetObjectVariableInt(vp, i)
                if n and abs(n) < 1e7 and len(ints) < 90:
                    ints[i] = int(n)
            except Exception:
                pass
        info["var_real"], info["var_int"] = reals, ints
    return info


def _vp_cache(vp, gtype=VP_CACHE, cap=60):
    g = vs.GetVPGroup(vp, gtype)
    if not g:
        return {"has_group": False}
    by, items, box = {}, [], [None, None, None, None]
    total = [0]

    def visit(h, depth):
        while h:
            try:
                t = _type(h)
                total[0] += 1
                k = "%s|%s" % (vs.GetClass(h) or "None", type_name(t))
                by[k] = by.get(k, 0) + 1
                b = _bbox(h)
                if t != T_GROUP:
                    for i, f in ((0, min), (1, min), (2, max), (3, max)):
                        box[i] = b[i] if box[i] is None else f(box[i], b[i])
                    if len(items) < cap:
                        items.append({
                            "t": type_name(t),
                            "tn": t,
                            "c": vs.GetClass(h) or "None",
                            "b": [round(v, 1) for v in b],
                            "d": depth,
                        })
                if t == T_GROUP and depth < 6:
                    visit(vs.FInGroup(h), depth + 1)
            except Exception:
                pass
            h = vs.NextObj(h)

    visit(vs.FInGroup(g), 0)
    return {
        "has_group": True,
        "count": total[0],
        "by_class_type": by,
        "bbox": [round(v, 1) if v is not None else None for v in box],
        "items": items,
    }


def _center_dim_text(h, warns=None):
    """Guarantee dimension text sits dead-center between witness lines (ov30=True, ov44=0.5, ov29=True)."""
    try:
        vs.SetObjectVariableBoolean(h, 6, True)    # ovDimShowValue
        vs.SetObjectVariableBoolean(h, 30, True)   # ovDimTextPosInside
        vs.SetObjectVariableReal(h, 44, 0.5)       # ovDimTextOffsetInCurrUnits (0.5 = centered ratio)
        vs.SetObjectVariableReal(h, 4, 0.5)        # ovDimLeaderToLeft
        vs.SetObjectVariableBoolean(h, 29, True)   # ovDimTextPosCalculated
    except Exception as e:
        if warns is not None:
            warns.append("dimension text centering failed: %s" % e)


def _apply_dim_standard(h, dim_standard, dim_std_index=None, warns=None):
    """Apply a named or indexed Vectorworks dimension standard (custom or built-in) to dimension handle h."""
    if not dim_standard and dim_std_index is None:
        return
    try:
        if dim_std_index is not None and int(dim_std_index) != 0:
            vs.SetObjectVariableInt(h, 0, int(dim_std_index))
        if dim_standard:
            vs.SetObjectVariableString(h, 27, str(dim_standard))
    except Exception as e:
        if warns is not None:
            warns.append("dimension standard '%s' failed: %s" % (dim_standard, e))


def _apply_dim_style(h, scale, warns, show_value=True, center_text=True):
    """Apply paper-scaled dimension styling and force geometry/text regeneration in viewport annotation space."""
    try:
        for idx, paper in DIM_STYLE_PAPER_REAL.items():
            vs.SetObjectVariableReal(h, idx, paper * scale)
        for idx in DIM_STYLE_SCALE_REAL:
            vs.SetObjectVariableReal(h, idx, scale)
        for idx, v in DIM_STYLE_INT.items():
            vs.SetObjectVariableInt(h, idx, v)
        vs.SetObjectVariableBoolean(h, 6, bool(show_value))   # ovDimShowValue
        if center_text:
            vs.SetObjectVariableBoolean(h, 30, True)          # ovDimTextPosInside
            vs.SetObjectVariableReal(h, 44, 0.5)              # ovDimTextOffsetInCurrUnits (0.5 = midpoint)
            vs.SetObjectVariableReal(h, 4, 0.5)               # ovDimLeaderToLeft
        vs.SetObjectVariableBoolean(h, 29, True)             # ovDimTextPosCalculated
        vs.ResetObject(h)
        vs.ResetBBox(h)
    except Exception as e:
        warns.append("dimension style not applied: %s" % e)


def _var_dump(h, hi=2200):
    out = {"r": {}, "i": {}, "s": {}}
    for i in range(1, hi):
        try:
            r = vs.GetObjectVariableReal(h, i)
            if r and abs(r) < 1e8:
                out["r"][i] = round(float(r), 5)
        except Exception:
            pass
        try:
            n = vs.GetObjectVariableInt(h, i)
            if n and abs(n) < 1e8:
                out["i"][i] = int(n)
        except Exception:
            pass
        try:
            t = vs.GetObjectVariableString(h, i)
            if t:
                out["s"][i] = str(t)[:60]
        except Exception:
            pass
    return out


def _var_diff(ref, mine):
    d = {}
    for k in ("r", "i", "s"):
        rows = []
        for i in sorted(set(ref[k]) | set(mine[k])):
            if ref[k].get(i) != mine[k].get(i):
                rows.append([i, ref[k].get(i), mine[k].get(i)])
        d[k] = rows
    return d


# ---------------------------------------------------------------------------
# v3.1 Rich Polyline, Text, Dimension Formatting & Geometry Snapping Helpers
# ---------------------------------------------------------------------------
def _build_poly(points, closed=False, fillet_radius=None):
    """Build a 2D polygon/polyline supporting [x,y] or rich vertex dicts via Add2DVertex.

    Rich vertex dict: {"x": float, "y": float, "type"?: "corner"|"arc"|"bezier"|"cubic"|"radius", "radius"?: float}.
    When fillet_radius is provided (> 0), interior corner vertices (or all vertices when closed=True)
    that did not explicitly specify a vertex type get vtArc=3 with radius=fillet_radius.
    """
    if not points or len(points) < 2:
        raise ValueError("polyline needs at least 2 points")

    parsed = []
    has_rich = False
    n_pts = len(points)
    frad = float(fillet_radius) if fillet_radius is not None else 0.0
    if frad < 0.0:
        raise ValueError("fillet_radius must be >= 0")

    for idx, item in enumerate(points):
        if isinstance(item, dict):
            x = float(item["x"])
            y = float(item["y"])
            raw_type = item.get("type")
            if raw_type is not None:
                if isinstance(raw_type, int):
                    vtype = int(raw_type)
                else:
                    key = str(raw_type).lower()
                    if key not in VERTEX_TYPES:
                        raise ValueError(
                            "invalid vertex type '%s' (expected one of %s)"
                            % (raw_type, ", ".join(sorted(VERTEX_TYPES)))
                        )
                    vtype = VERTEX_TYPES[key]
                rad = float(item.get("radius", 0.0))
                if vtype != 0 or rad > 0.0:
                    has_rich = True
            else:
                vtype = 0
                rad = float(item.get("radius", 0.0))
                if rad > 0.0:
                    vtype = 3
                    has_rich = True
                elif frad > 0.0 and (closed or (0 < idx < n_pts - 1)):
                    vtype = 3
                    rad = frad
                    has_rich = True
            parsed.append((x, y, vtype, rad))
        else:
            x, y = float(item[0]), float(item[1])
            if frad > 0.0 and (closed or (0 < idx < n_pts - 1)):
                parsed.append((x, y, 3, frad))
                has_rich = True
            else:
                parsed.append((x, y, 0, 0.0))

    if closed:
        vs.ClosePoly()
    else:
        vs.OpenPoly()
    vs.BeginPoly()
    try:
        if has_rich:
            for x, y, vtype, rad in parsed:
                vs.Add2DVertex((x, y), vtype, rad)
        else:
            for x, y, _vt, _r in parsed:
                vs.AddPoint((x, y))
    finally:
        vs.EndPoly()
    return vs.LNewObj()


def _apply_text_formatting(h, p, warns):
    """Apply handle-based text formatting without polluting document defaults."""
    try:
        tlen = int(vs.GetTextLength(h))
    except Exception:
        tlen = len(str(p.get("text", "")))
    if tlen <= 0:
        tlen = max(1, len(str(p.get("text", ""))))

    if p.get("font"):
        fname = str(p["font"])
        try:
            fid = int(vs.GetFontID(fname))
            if fid != 0:
                vs.SetTextFont(h, 0, tlen, fid)
            else:
                warns.append("font '%s' not found; kept default font" % fname)
        except Exception as e:
            warns.append("SetTextFont failed: %s" % e)

    if p.get("size") is not None:
        try:
            vs.SetTextSize(h, 0, tlen, float(p["size"]))
        except Exception as e:
            warns.append("SetTextSize failed: %s" % e)

    style_keys = ("bold", "italic", "underline", "outline", "shadow")
    if any(p.get(k) is not None for k in style_keys):
        mask = 0
        if p.get("bold"):
            mask |= 1
        if p.get("italic"):
            mask |= 2
        if p.get("underline"):
            mask |= 4
        if p.get("outline"):
            mask |= 8
        if p.get("shadow"):
            mask |= 16
        try:
            vs.SetTextStyle(h, 0, tlen, mask)
        except Exception as e:
            warns.append("SetTextStyle failed: %s" % e)

    if p.get("h_align"):
        key = str(p["h_align"]).lower()
        if key not in TEXT_H_ALIGN:
            raise ValueError("invalid h_align '%s' (expected left|center|right|justify)" % p["h_align"])
        try:
            vs.SetTextJust(h, TEXT_H_ALIGN[key])
        except Exception as e:
            warns.append("SetTextJust failed: %s" % e)

    if p.get("v_align"):
        key = str(p["v_align"]).lower()
        if key not in TEXT_V_ALIGN:
            raise ValueError(
                "invalid v_align '%s' (expected top|top_baseline|center|bottom_baseline|bottom)"
                % p["v_align"]
            )
        try:
            vs.SetTextVerticalAlign(h, TEXT_V_ALIGN[key])
        except Exception as e:
            warns.append("SetTextVerticalAlign failed: %s" % e)

    if p.get("spacing") is not None:
        sp = p["spacing"]
        if isinstance(sp, (int, float)) and not isinstance(sp, bool):
            try:
                vs.SetTextSpace(h, 0)
                vs.SetTextLeading(h, float(sp))
            except Exception as e:
                warns.append("SetTextLeading failed: %s" % e)
        else:
            key = str(sp).lower()
            if key in TEXT_SPACING:
                try:
                    vs.SetTextSpace(h, TEXT_SPACING[key])
                except Exception as e:
                    warns.append("SetTextSpace failed: %s" % e)
            else:
                try:
                    val = float(sp)
                    vs.SetTextSpace(h, 0)
                    vs.SetTextLeading(h, val)
                except Exception:
                    raise ValueError("invalid spacing '%s' (expected single|1.5|double|float)" % sp)
    elif p.get("leading") is not None:
        try:
            vs.SetTextSpace(h, 0)
            vs.SetTextLeading(h, float(p["leading"]))
        except Exception as e:
            warns.append("SetTextLeading failed: %s" % e)

    if p.get("wrap_width") is not None:
        w = float(p["wrap_width"])
        if w <= 0:
            raise ValueError("wrap_width must be > 0")
        try:
            vs.SetTextWidth(h, w)
            vs.SetTextWrap(h, True)
        except Exception as e:
            warns.append("SetTextWrap/Width failed: %s" % e)


def _apply_dim_formatting(h, d, warns):
    """Apply optional per-dimension note, leader/trailer text, precision, box_text, show_value."""
    if d.get("note") is not None:
        try:
            vs.SetDimNote(h, str(d["note"]))
        except Exception as e:
            warns.append("SetDimNote failed: %s" % e)
    if d.get("leader_text") is not None:
        try:
            vs.SetObjectVariableString(h, 9, str(d["leader_text"]))
        except Exception as e:
            warns.append("leader_text failed: %s" % e)
    if d.get("trailer_text") is not None:
        try:
            vs.SetObjectVariableString(h, 10, str(d["trailer_text"]))
        except Exception as e:
            warns.append("trailer_text failed: %s" % e)
    if d.get("precision") is not None:
        try:
            vs.SetObjectVariableInt(h, 20, int(d["precision"]))
        except Exception as e:
            warns.append("precision failed: %s" % e)
    if d.get("box_text") is not None:
        try:
            vs.SetObjectVariableBoolean(h, 5, bool(d["box_text"]))
        except Exception as e:
            warns.append("box_text failed: %s" % e)
    if d.get("show_value") is not None:
        try:
            vs.SetObjectVariableBoolean(h, 6, bool(d["show_value"]))
        except Exception as e:
            warns.append("show_value failed: %s" % e)


def _dist_pt_seg(px, py, x1, y1, x2, y2):
    """Return (distance, closest_x, closest_y) from point (px, py) to segment (x1,y1)-(x2,y2)."""
    dx = x2 - x1
    dy = y2 - y1
    l2 = dx * dx + dy * dy
    if l2 <= 1e-12:
        return math.hypot(px - x1, py - y1), x1, y1
    t = ((px - x1) * dx + (py - y1) * dy) / l2
    if t < 0.0:
        t = 0.0
    elif t > 1.0:
        t = 1.0
    cx = x1 + t * dx
    cy = y1 + t * dy
    return math.hypot(px - cx, py - cy), cx, cy


def _vp_annot_transform(vp):
    """Compute design-layer -> viewport annotation-space transform from ov1024/1025/1026 and scale."""
    scale = _vp_scale(vp) or 1.0
    try:
        x_pos = float(vs.GetObjectVariableReal(vp, 1024) or 0.0)
    except Exception:
        x_pos = 0.0
    try:
        y_pos = float(vs.GetObjectVariableReal(vp, 1025) or 0.0)
    except Exception:
        y_pos = 0.0
    try:
        ang = float(vs.GetObjectVariableReal(vp, 1026) or 0.0)
    except Exception:
        ang = 0.0
    dx = x_pos * scale
    dy = y_pos * scale
    rad = math.radians(ang)
    has_rot = abs(ang) > 1e-6
    is_identity = (not has_rot) and abs(dx) < 1e-9 and abs(dy) < 1e-9
    return {
        "scale": scale,
        "dx": dx,
        "dy": dy,
        "ang": ang,
        "ca": math.cos(rad),
        "sa": math.sin(rad),
        "has_rot": has_rot,
        "is_identity": is_identity,
    }


def _vp_map_pt(x, y, xf):
    """Map model-space point (x, y) into viewport annotation space using xf."""
    x, y = float(x), float(y)
    if xf is None or xf["is_identity"]:
        return (x, y)
    if xf["has_rot"]:
        return (
            x * xf["ca"] - y * xf["sa"] + xf["dx"],
            x * xf["sa"] + y * xf["ca"] + xf["dy"],
        )
    return (x + xf["dx"], y + xf["dy"])


def _vp_map_bbox(b, xf):
    if xf is None or xf["is_identity"]:
        return list(b)
    pts = [
        _vp_map_pt(b[0], b[1], xf),
        _vp_map_pt(b[2], b[1], xf),
        _vp_map_pt(b[2], b[3], xf),
        _vp_map_pt(b[0], b[3], xf),
    ]
    return [
        min(p[0] for p in pts),
        min(p[1] for p in pts),
        max(p[0] for p in pts),
        max(p[1] for p in pts),
    ]


def _is_in_vp_space(h):
    """Return True if handle h is already inside a viewport group or on a sheet layer."""
    for gt in (VP_CROP, VP_ANNOTATION, VP_CACHE):
        try:
            if vs.IsVPGroupContainedObject(h, gt):
                return True
        except Exception:
            pass
    try:
        lh = vs.GetLayer(h)
        if lh and int(vs.GetObjectVariableInt(lh, 154)) == 2:
            return True
    except Exception:
        pass
    return False


def _resolve_snap_anchor(spec, vp_xf=None):
    """Resolve {'uuid': str, 'anchor': str, 'index'?: int} to (x, y) in viewport annotation space."""
    if not isinstance(spec, dict) or not spec.get("uuid"):
        raise ValueError("snap anchor spec must be a dict with 'uuid'")
    h = get_obj_by_uuid(spec["uuid"])
    anchor = str(spec.get("anchor", "center")).lower()
    t = _type(h)
    b = _bbox(h)
    cx = (b[0] + b[2]) / 2.0
    cy = (b[1] + b[3]) / 2.0
    xf = None if (vp_xf is None or _is_in_vp_space(h)) else vp_xf

    if anchor == "center":
        pt = (cx, cy)
    elif anchor == "top_left":
        pt = (b[0], b[3])
    elif anchor == "top_right":
        pt = (b[2], b[3])
    elif anchor == "bottom_left":
        pt = (b[0], b[1])
    elif anchor == "bottom_right":
        pt = (b[2], b[1])
    elif anchor == "left":
        pt = (b[0], cy)
    elif anchor == "right":
        pt = (b[2], cy)
    elif anchor == "top":
        pt = (cx, b[3])
    elif anchor == "bottom":
        pt = (cx, b[1])
    elif anchor in ("p1", "p2"):
        if t in (T_LINE, T_WALL):
            pts = _nums(vs.GetSegPt1(h) if anchor == "p1" else vs.GetSegPt2(h))
            pt = (pts[0], pts[1])
        elif t in (T_POLYGON, T_POLYLINE):
            n = int(vs.GetVertNum(h))
            v = _vertex(h, 1 if anchor == "p1" else max(1, n))
            pt = (v[0], v[1])
        else:
            pt = (b[0], b[1]) if anchor == "p1" else (b[2], b[3])
    elif anchor == "vertex":
        idx = int(spec.get("index", 1))
        if idx < 1:
            idx = 1
        n = int(vs.GetVertNum(h))
        if idx > n:
            raise ValueError("vertex index %d out of range (1..%d) for object %s" % (idx, n, spec["uuid"]))
        v = _vertex(h, idx)
        pt = (v[0], v[1])
    else:
        raise ValueError(
            "unknown snap anchor '%s' (expected top_left|top_right|bottom_left|bottom_right|"
            "left|right|top|bottom|center|p1|p2|vertex)" % anchor
        )
    return _vp_map_pt(pt[0], pt[1], xf)


def _resolve_snap_edge(spec, vp_xf=None):
    """Resolve {'uuid': str, 'edge'?: 'top'|'bottom'|'left'|'right'|'p1'|'p2'} to (p1, p2, suggested_axis) in viewport annotation space."""
    if not isinstance(spec, dict) or not spec.get("uuid"):
        raise ValueError("snap spec must be a dict with 'uuid'")
    h = get_obj_by_uuid(spec["uuid"])
    edge = str(spec.get("edge", "")).lower()
    t = _type(h)
    b = _bbox(h)
    xf = None if (vp_xf is None or _is_in_vp_space(h)) else vp_xf
    if not edge:
        if t in (T_LINE, T_WALL):
            p1 = tuple(_nums(vs.GetSegPt1(h))[:2])
            p2 = tuple(_nums(vs.GetSegPt2(h))[:2])
        else:
            edge = "top"
    if edge == "top":
        p1, p2 = (b[0], b[3]), (b[2], b[3])
    elif edge == "bottom":
        p1, p2 = (b[0], b[1]), (b[2], b[1])
    elif edge == "left":
        p1, p2 = (b[0], b[1]), (b[0], b[3])
    elif edge == "right":
        p1, p2 = (b[2], b[1]), (b[2], b[3])
    elif edge in ("p1", "p2", "segment"):
        p1 = tuple(_nums(vs.GetSegPt1(h))[:2])
        p2 = tuple(_nums(vs.GetSegPt2(h))[:2])
    elif edge:
        raise ValueError("unknown snap edge '%s' (expected top|bottom|left|right|segment)" % edge)

    p1 = _vp_map_pt(p1[0], p1[1], xf)
    p2 = _vp_map_pt(p2[0], p2[1], xf)
    dx, dy = abs(p2[0] - p1[0]), abs(p2[1] - p1[1])
    ax = "h" if dy <= 1e-3 else ("v" if dx <= 1e-3 else "a")
    return p1, p2, ax


def _arc_geometry(h, raw_b):
    """((cx, cy), radius, [start point, end point]) of a circular arc, or None.

    HCenter gives an arc's true centre (not its bounding-box centre). The radius follows from the
    bounding box: along each axis the arc reaches r * (largest cos/sin over its sweep), so the
    box edge with the largest such factor (always >= 0.7) gives r exactly."""
    try:
        c = _nums(vs.HCenter(h))
        cx, cy = float(c[0]), float(c[1])
        a = _nums(vs.GetArc(h))
        start, sweep = float(a[0]), float(a[1])
    except Exception:
        return None
    lo, hi = (start, start + sweep) if sweep >= 0 else (start + sweep, start)
    angs = [lo, hi] + [k * 90.0 for k in range(int(math.floor(lo / 90.0)), int(math.ceil(hi / 90.0)) + 1)
                       if lo <= k * 90.0 <= hi]
    cs = [math.cos(math.radians(t)) for t in angs]
    sn = [math.sin(math.radians(t)) for t in angs]
    cands = [(max(cs), raw_b[2] - cx), (-min(cs), cx - raw_b[0]), (max(sn), raw_b[3] - cy), (-min(sn), cy - raw_b[1])]
    f, dist = max(cands, key=lambda fd: fd[0])
    if f <= 1e-6 or dist <= 0:
        return None
    r = dist / f
    ends = [(cx + r * math.cos(math.radians(t)), cy + r * math.sin(math.radians(t))) for t in (start, start + sweep)]
    return (cx, cy), r, ends


def _collect_vp_geometry(vp, max_objects=6000):
    """Collect geometry in viewport annotation space from visible design layers (shifted by ov1024/1025/1026) AND VP_CACHE.

    Returns dict with:
      points: [(x, y, uuid, type_name)]
      segments: [(x1, y1, x2, y2, uuid, type_name)]
      circles: [(cx, cy, rx, ry, uuid, type_name)]
      transform: {scale, dx, dy, ang}
    """
    xf = _vp_annot_transform(vp)
    crop_box = None
    try:
        crop = vs.GetVPCropObject(vp)
        if crop:
            cb = _bbox(crop)
            pad = max(100.0, 0.05 * max(cb[2] - cb[0], cb[3] - cb[1]))
            crop_box = [cb[0] - pad, cb[1] - pad, cb[2] + pad, cb[3] + pad]
    except Exception:
        crop_box = None

    points = []
    segments = []
    circles = []
    seen_objs = [0]

    def in_crop(b):
        if crop_box is None:
            return True
        return b[0] <= crop_box[2] and b[2] >= crop_box[0] and b[1] <= crop_box[3] and b[3] >= crop_box[1]

    def visit(h, depth, cur_xf):
        while h and seen_objs[0] < max_objects:
            try:
                t = _type(h)
                raw_b = _bbox(h)
                b = _vp_map_bbox(raw_b, cur_xf)
                if in_crop(b):
                    seen_objs[0] += 1
                    u = get_uuid(h)
                    tn = type_name(t)
                    # Register mapped bbox corners & center as valid geometric anchors
                    x1, y1, x2, y2 = raw_b
                    c00 = _vp_map_pt(x1, y1, cur_xf)
                    c10 = _vp_map_pt(x2, y1, cur_xf)
                    c11 = _vp_map_pt(x2, y2, cur_xf)
                    c01 = _vp_map_pt(x1, y2, cur_xf)
                    cc = _vp_map_pt((x1 + x2) / 2.0, (y1 + y2) / 2.0, cur_xf)
                    points.append((c00[0], c00[1], u, tn))
                    points.append((c10[0], c10[1], u, tn))
                    points.append((c11[0], c11[1], u, tn))
                    points.append((c01[0], c01[1], u, tn))
                    points.append((cc[0], cc[1], u, tn))
                    if t in (T_LINE, T_WALL):
                        p1 = _vp_map_pt(*_nums(vs.GetSegPt1(h))[:2], cur_xf)
                        p2 = _vp_map_pt(*_nums(vs.GetSegPt2(h))[:2], cur_xf)
                        points.append((p1[0], p1[1], u, tn))
                        points.append((p2[0], p2[1], u, tn))
                        segments.append((p1[0], p1[1], p2[0], p2[1], u, tn))
                    elif t in (T_RECT, T_ROUNDRECT):
                        segments.append((c00[0], c00[1], c10[0], c10[1], u, tn))
                        segments.append((c10[0], c10[1], c11[0], c11[1], u, tn))
                        segments.append((c11[0], c11[1], c01[0], c01[1], u, tn))
                        segments.append((c01[0], c01[1], c00[0], c00[1], u, tn))
                    elif t in (T_POLYGON, T_POLYLINE, T_SLAB):
                        n = int(vs.GetVertNum(h))
                        if 0 < n <= 400:
                            verts = []
                            for i in range(1, n + 1):
                                vx, vy, _vt, _r = _vertex(h, i)
                                mv = _vp_map_pt(vx, vy, cur_xf)
                                verts.append(mv)
                                points.append((mv[0], mv[1], u, tn))
                            for i in range(len(verts) - 1):
                                segments.append((verts[i][0], verts[i][1], verts[i + 1][0], verts[i + 1][1], u, tn))
                            if len(verts) >= 3 and (t in (T_POLYGON, T_SLAB) or _is_poly_closed(h, default=False)):
                                segments.append((verts[-1][0], verts[-1][1], verts[0][0], verts[0][1], u, tn))
                    elif t == T_ARC:
                        arc = _arc_geometry(h, raw_b)
                        if arc:
                            (acx, acy), r, ends = arc
                            mc = _vp_map_pt(acx, acy, cur_xf)
                            circles.append((mc[0], mc[1], r, r, u, tn))
                            points.append((mc[0], mc[1], u, tn))
                            for ex, ey in ends:
                                me = _vp_map_pt(ex, ey, cur_xf)
                                points.append((me[0], me[1], u, tn))
                    elif t == T_OVAL:
                        rx = (b[2] - b[0]) / 2.0
                        ry = (b[3] - b[1]) / 2.0
                        if rx > 0.0 and ry > 0.0:
                            circles.append((cc[0], cc[1], rx, ry, u, tn))
                            points.append((cc[0] + rx, cc[1], u, tn))
                            points.append((cc[0] - rx, cc[1], u, tn))
                            points.append((cc[0], cc[1] + ry, u, tn))
                            points.append((cc[0], cc[1] - ry, u, tn))
                    elif t == T_SYMBOL:
                        try:
                            loc = _vp_map_pt(*_nums(vs.GetSymLoc(h))[:2], cur_xf)
                            points.append((loc[0], loc[1], u, tn))
                        except Exception:
                            pass
                if t == T_GROUP and depth < MAX_DEPTH:
                    visit(vs.FInGroup(h), depth + 1, cur_xf)
            except Exception:
                pass
            h = vs.NextObj(h)

    # 1) Visible design layers transformed by (dx, dy, ang) into viewport annotation space
    for lh in _all_layers():
        try:
            ltype = int(vs.GetObjectVariableInt(lh, 154))
            if ltype == 2:
                continue
        except Exception:
            pass
        try:
            ok, vis = vs.GetVPLayerVisibility(vp, lh)
            if not (ok and vis == 0):
                continue
        except Exception:
            continue
        visit(vs.FInLayer(lh), 0, xf)

    # 2) Viewport render cache (VP_CACHE = 3) already in viewport annotation space (no shift)
    try:
        cache_grp = vs.GetVPGroup(vp, VP_CACHE)
        if cache_grp:
            visit(vs.FInGroup(cache_grp), 0, None)
    except Exception:
        pass

    return {
        "points": points,
        "segments": segments,
        "circles": circles,
        "object_count": seen_objs[0],
        "transform": {
            "scale": xf["scale"],
            "dx": xf["dx"],
            "dy": xf["dy"],
            "ang": xf["ang"],
        },
    }


def _validate_witness_point(pt, geom_index, tol=5.0):
    """Validate that witness point (x, y) lies within tol of real geometry in geom_index.

    Returns (is_valid, nearest_candidates[:3]).
    """
    px, py = float(pt[0]), float(pt[1])
    best = []

    def consider(dist, cx, cy, u, tn, kind):
        if len(best) < 6 or dist < best[-1][0]:
            best.append((dist, round(cx, 2), round(cy, 2), u, tn, kind))
            best.sort(key=lambda r: r[0])
            if len(best) > 6:
                best.pop()

    for vx, vy, u, tn in geom_index["points"]:
        d = math.hypot(px - vx, py - vy)
        if d <= tol:
            return True, []
        consider(d, vx, vy, u, tn, "point")

    for x1, y1, x2, y2, u, tn in geom_index["segments"]:
        d, cx, cy = _dist_pt_seg(px, py, x1, y1, x2, y2)
        if d <= tol:
            return True, []
        consider(d, cx, cy, u, tn, "segment")

    for cx, cy, rx, ry, u, tn in geom_index["circles"]:
        dc = math.hypot(px - cx, py - cy)
        if dc <= tol:
            return True, []
        # Distance to circle/ellipse perimeter (exact for circle, close approx for oval)
        r_avg = (rx + ry) / 2.0
        if dc > 1e-9:
            ux, uy = (px - cx) / dc, (py - cy) / dc
            ex, ey = cx + ux * rx, cy + uy * ry
            dp = math.hypot(px - ex, py - ey)
            if dp <= tol:
                return True, []
            consider(min(dc, dp), ex if dp < dc else cx, ey if dp < dc else cy, u, tn, "circle")
        else:
            consider(r_avg, cx + rx, cy, u, tn, "circle")

    # Deduplicate nearest candidates by rounded coords
    uniq = []
    seen = set()
    for d, cx, cy, u, tn, kind in best:
        key = (cx, cy, u)
        if key not in seen:
            seen.add(key)
            uniq.append({
                "point": [cx, cy],
                "distance": round(d, 2),
                "uuid": u,
                "type": tn,
                "match": kind,
            })
        if len(uniq) >= 3:
            break
    return False, uniq


# ---------------------------------------------------------------------------
# Sheet Layer properties & standard page sizes (SDK: ObjectVariables.h)
# ---------------------------------------------------------------------------
OV_LAYER_TYPE = 154
OV_LAYER_DPI = 155               # short: printing DPI for sheet layers
OV_LAYER_REPAGINATE = 156        # bool: True = one page, False = multi-page
OV_LAYER_DESCRIPTION = 159       # string: sheet layer title
OV_LAYER_SHEET_WIDTH = 165       # real (inches): sheet printable width
OV_LAYER_SHEET_HEIGHT = 166      # real (inches): sheet printable height
OV_LAYER_SHEET_PAPER_WIDTH = 167   # real (inches): sheet paper width
OV_LAYER_SHEET_PAPER_HEIGHT = 168  # real (inches): sheet paper height

MM_PER_INCH = 25.4

# Landscape (width, height) in mm
STANDARD_PAGE_SIZES_MM = {
    "A0": (1189.0, 841.0),
    "A1": (841.0, 594.0),
    "A2": (594.0, 420.0),
    "A3": (420.0, 297.0),
    "A4": (297.0, 210.0),
    "ARCH C": (609.6, 457.2),
    "ARCH D": (914.4, 609.6),
    "ARCH E": (1219.2, 914.4),
}

_SIZE_DIM_RE = re.compile(
    r"^\s*(\d+(?:[.,]\d+)?)\s*(?:mm)?\s*[xX\u00d7\*]\s*(\d+(?:[.,]\d+)?)\s*(?:mm)?\s*$"
)


def match_standard_page_size(w_mm, h_mm, tol_mm=3.5):
    """Identify standard sheet format name (e.g. 'A1') and orientation from mm dimensions."""
    if not w_mm or not h_mm or w_mm <= 0 or h_mm <= 0:
        return None, None
    orient = "portrait" if h_mm > w_mm else "landscape"
    long_s = max(float(w_mm), float(h_mm))
    short_s = min(float(w_mm), float(h_mm))
    for name, (sw, sh) in STANDARD_PAGE_SIZES_MM.items():
        if abs(long_s - sw) <= tol_mm and abs(short_s - sh) <= tol_mm:
            return name, orient
    return "Custom", orient


def resolve_sheet_size_mm(page_size=None, page_width_mm=None, page_height_mm=None, orientation=None):
    """Resolve sheet (width_mm, height_mm, label, orientation) from format name or explicit mm.

    Returns (None, None, None, None) when no size was requested.
    Raises ValueError on invalid size strings or non-positive custom dimensions.
    """
    norm_orient = None
    if orientation is not None and str(orientation).strip():
        o = str(orientation).strip().lower()
        if o in ("landscape", "liggend", "l", "horizontal", "horizontaal"):
            norm_orient = "landscape"
        elif o in ("portrait", "staand", "p", "vertical", "verticaal"):
            norm_orient = "portrait"
        else:
            raise ValueError("invalid orientation '%s' (expected 'landscape' or 'portrait')" % orientation)

    w_mm = None
    h_mm = None

    if page_width_mm is not None and page_height_mm is not None:
        w_mm = float(page_width_mm)
        h_mm = float(page_height_mm)
        if w_mm <= 0 or h_mm <= 0:
            raise ValueError("page_width_mm and page_height_mm must be > 0")
    elif page_size is not None and str(page_size).strip():
        raw = str(page_size).strip()
        m_dim = _SIZE_DIM_RE.match(raw)
        if m_dim:
            w_mm = float(m_dim.group(1).replace(",", "."))
            h_mm = float(m_dim.group(2).replace(",", "."))
            if w_mm <= 0 or h_mm <= 0:
                raise ValueError("custom page dimensions must be > 0")
        else:
            low = raw.lower()
            # Infer orientation hint embedded in size string (e.g. 'A1 portrait', 'A3 staand', 'A1P')
            inferred = None
            if any(tok in low for tok in ("portrait", "staand")):
                inferred = "portrait"
            elif any(tok in low for tok in ("landscape", "liggend")):
                inferred = "landscape"
            cleaned = re.sub(
                r"\b(iso|din|us|landscape|portrait|liggend|staand|sheet|paper|format)\b",
                " ",
                low,
            )
            cleaned = re.sub(r"[\s_\-]+", " ", cleaned).strip().upper()
            # Handle trailing L/P suffix like 'A1L' or 'A3P'
            m_iso = re.match(r"^(A[0-4])\s*([LP])?$", cleaned)
            if m_iso:
                key = m_iso.group(1)
                if m_iso.group(2) == "P" and inferred is None:
                    inferred = "portrait"
                elif m_iso.group(2) == "L" and inferred is None:
                    inferred = "landscape"
                w_mm, h_mm = STANDARD_PAGE_SIZES_MM[key]
            elif cleaned in STANDARD_PAGE_SIZES_MM:
                w_mm, h_mm = STANDARD_PAGE_SIZES_MM[cleaned]
            else:
                raise ValueError("unsupported page_size '%s' (use A0-A4, ARCH C/D/E, or WxH mm)" % page_size)
            if norm_orient is None and inferred is not None:
                norm_orient = inferred
    else:
        return None, None, None, None

    # Apply requested orientation (default to preserving custom WxH, or landscape for named sizes)
    if norm_orient == "portrait" and w_mm > h_mm:
        w_mm, h_mm = h_mm, w_mm
    elif norm_orient == "landscape" and h_mm > w_mm:
        w_mm, h_mm = h_mm, w_mm

    label, eff_orient = match_standard_page_size(w_mm, h_mm)
    return round(w_mm, 2), round(h_mm, 2), label, eff_orient


def read_sheet_properties(lh):
    """Read sheet title (159), DPI (155), and sheet page/print size (165-166 / GetDrawingSizeRectN)."""
    props = {}
    try:
        title = vs.GetObjectVariableString(lh, OV_LAYER_DESCRIPTION)
        if title is not None:
            props["sheet_title"] = str(title)
    except Exception:
        pass
    try:
        dpi_val = vs.GetObjectVariableInt(lh, OV_LAYER_DPI)
        if dpi_val is not None and int(dpi_val) > 0:
            props["dpi"] = int(dpi_val)
    except Exception:
        pass

    w_mm = None
    h_mm = None
    # Live-verified on Vectorworks 2026: ov165/166 hold the actual sheet drawing/page size
    # (updated by SetDrawingRect), while ov167/168 stay fixed at the OS printer paper size.
    try:
        w1 = vs.GetObjectVariableReal(lh, OV_LAYER_SHEET_WIDTH)
        h1 = vs.GetObjectVariableReal(lh, OV_LAYER_SHEET_HEIGHT)
        if w1 and h1 and float(w1) > 0 and float(h1) > 0:
            w_mm = round(float(w1) * MM_PER_INCH, 1)
            h_mm = round(float(h1) * MM_PER_INCH, 1)
    except Exception:
        pass
    if w_mm is None or h_mm is None:
        try:
            rect = vs.GetDrawingSizeRectN(lh)
            nums = _nums(rect)
            if len(nums) >= 4:
                rw = abs(nums[2] - nums[0])
                rh = abs(nums[1] - nums[3])
                if rw > 0 and rh > 0:
                    w_mm = round(doc_to_mm(rw), 1)
                    h_mm = round(doc_to_mm(rh), 1)
        except Exception:
            pass
    if w_mm is None or h_mm is None:
        try:
            w2 = vs.GetObjectVariableReal(lh, OV_LAYER_SHEET_PAPER_WIDTH)
            h2 = vs.GetObjectVariableReal(lh, OV_LAYER_SHEET_PAPER_HEIGHT)
            if w2 and h2 and float(w2) > 0 and float(h2) > 0:
                w_mm = round(float(w2) * MM_PER_INCH, 1)
                h_mm = round(float(h2) * MM_PER_INCH, 1)
        except Exception:
            pass

    if w_mm is not None and h_mm is not None:
        label, orient = match_standard_page_size(w_mm, h_mm)
        props["page_width_mm"] = w_mm
        props["page_height_mm"] = h_mm
        if label:
            props["page_size"] = label
        if orient:
            props["orientation"] = orient
    return props


def apply_sheet_properties(
    lh,
    name,
    sheet_title=None,
    dpi=None,
    page_size=None,
    page_width_mm=None,
    page_height_mm=None,
    orientation=None,
):
    """Apply sheet title (159), DPI (155), and exact page/print area (SetDrawingRect).

    Live-verified on Vectorworks 2026:
    - SetObjectVariableString(lh, 159, title) sets the Sheet Title (ovLayerDescription).
    - SetObjectVariableInt(lh, 155, dpi) sets the Sheet DPI (ovLayerDPI).
    - Activating the sheet layer and calling SetDrawingRect(w_doc, h_doc) sets both the
      printable drawing area and ovLayerSheetWidth/Height (165/166) and TBB_GetPageArea.
    - Do NOT set ovLayerRepaginate (156) to True afterwards: in VW 2026 that resets the
      sheet back to the OS printer's default 1-page paper size (ov167/168).

    Returns (warnings_list, readback_props_dict).
    """
    warns = []
    if sheet_title is not None:
        try:
            vs.SetObjectVariableString(lh, OV_LAYER_DESCRIPTION, str(sheet_title))
            CTX.changed = True
        except Exception as e:
            warns.append("sheet_title failed: %s" % e)

    if dpi is not None:
        dpi_int = int(round(float(dpi)))
        if dpi_int < 1 or dpi_int > 2400:
            raise ValueError("dpi must be between 1 and 2400")
        try:
            vs.SetObjectVariableInt(lh, OV_LAYER_DPI, dpi_int)
            CTX.changed = True
        except Exception as e:
            warns.append("dpi failed: %s" % e)

    w_mm, h_mm, _label, _orient = resolve_sheet_size_mm(
        page_size=page_size,
        page_width_mm=page_width_mm,
        page_height_mm=page_height_mm,
        orientation=orientation,
    )
    if w_mm is not None and h_mm is not None:
        prev_layer = None
        try:
            ah = vs.ActLayer()
            prev_layer = vs.GetLName(ah) if ah else None
        except Exception:
            prev_layer = None
        try:
            vs.Layer(name)
            vs.SetDrawingRect(mm_to_doc(w_mm), mm_to_doc(h_mm))
            CTX.changed = True
        except Exception as e:
            warns.append("SetDrawingRect failed: %s" % e)
        finally:
            if prev_layer and prev_layer != name:
                try:
                    vs.Layer(prev_layer)
                except Exception:
                    pass

    return warns, read_sheet_properties(lh)


def _format_scale_label(scale):
    """Format numeric denominator (e.g. 50.0 -> '1:50') for Title Block Sheet Data."""
    if scale is None or str(scale).strip() == "":
        return None
    try:
        val = float(scale)
        if val <= 0:
            return None
        if abs(val - round(val)) < 1e-6:
            return "1:%d" % int(round(val))
        return "1:%g" % val
    except Exception:
        return str(scale).strip() or None


def _is_title_block_border(h):
    """Return True if object handle is a Title Block Border PIO (type 86)."""
    try:
        if _type(h) != T_PARAMETRIC:
            return False
        pr = vs.GetParametricRecord(h)
        return bool(pr and vs.GetName(pr) == "Title Block Border")
    except Exception:
        return False


def find_sheet_title_block(lh):
    """Return (handle, style_name) of the first Title Block Border on sheet layer `lh`, or (None, '')."""
    try:
        o = vs.FInLayer(lh)
        while o:
            if _is_title_block_border(o):
                try:
                    style = vs.GetPluginStyle(o) or ""
                except Exception:
                    style = ""
                return o, str(style)
            o = vs.NextObj(o)
    except Exception:
        pass
    return None, ""


def list_title_block_styles():
    """Return exact names of Title Block Border styles present in the active document.

    Preserves exact resource strings (including trailing spaces, e.g. 'DDOCK TITLE BLOCK ').
    """
    seen = set()
    styles = []

    def add(nm):
        if nm and isinstance(nm, str) and nm.strip() and nm not in seen:
            seen.add(nm)
            styles.append(nm)

    # 1. Inspect symbol definitions (type 16) that wrap a Title Block Border PIO (plug-in styles)
    try:
        list_id, num = vs.BuildResourceList(16, 0, "")
        for i in range(1, int(num or 0) + 1):
            res_h = vs.GetResourceFromList(list_id, i)
            rname = vs.GetNameFromResourceList(list_id, i)
            if not res_h or not rname:
                continue
            ch = vs.FInSymDef(res_h)
            while ch:
                if _is_title_block_border(ch):
                    add(str(rname))
                    break
                ch = vs.NextObj(ch)
    except Exception:
        pass

    # 2. Also collect styles already applied to Title Block Borders on existing sheet layers
    try:
        for lh in _all_layers():
            if int(vs.GetObjectVariableInt(lh, OV_LAYER_TYPE)) != 2:
                continue
            _tbb, style = find_sheet_title_block(lh)
            if style:
                add(style)
    except Exception:
        pass

    styles.sort(key=lambda s: s.lower())
    return styles


def place_title_block(lh, sheet_name, style_name, sheet_title=None, scale=None):
    """Place a styled Title Block Border on sheet layer `lh` without dialogs.

    Skips placement if the sheet already contains a Title Block Border.
    Returns (placed_bool, warnings_list).
    """
    warns = []
    if not style_name or not str(style_name).strip():
        return False, warns

    existing_tbb, _existing_style = find_sheet_title_block(lh)
    if existing_tbb:
        return False, warns

    prev_layer = None
    try:
        ah = vs.ActLayer()
        prev_layer = vs.GetLName(ah) if ah else None
    except Exception:
        prev_layer = None

    placed = False
    try:
        vs.Layer(sheet_name)
        tbb = vs.CreateCustomObjectN("Title Block Border", 0.0, 0.0, 0.0, False)
        if not tbb:
            warns.append("CreateCustomObjectN('Title Block Border') returned None")
            return False, warns
        try:
            vs.SetClass(tbb, "None")
        except Exception:
            pass
        try:
            ok = vs.SetPluginStyle(tbb, str(style_name))
            if ok is False:
                warns.append("SetPluginStyle('%s') returned False" % style_name)
        except Exception as e:
            warns.append("SetPluginStyle failed: %s" % e)
        try:
            vs.SetRField(tbb, "Title Block Sheet Data", "Sheet Number", str(sheet_name))
            if sheet_title:
                vs.SetRField(tbb, "Title Block Sheet Data", "Sheet Title", str(sheet_title))
            scale_lbl = _format_scale_label(scale)
            if scale_lbl:
                vs.SetRField(tbb, "Title Block Sheet Data", "Scale", scale_lbl)
        except Exception as e:
            warns.append("Title Block Sheet Data update failed: %s" % e)
        try:
            vs.ResetObject(tbb)
        except Exception:
            pass
        CTX.changed = True
        placed = True
    except Exception as e:
        warns.append("title block placement failed: %s" % e)
    finally:
        if prev_layer and prev_layer != sheet_name:
            try:
                vs.Layer(prev_layer)
            except Exception:
                pass

    return placed, warns
