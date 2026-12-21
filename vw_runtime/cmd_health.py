"""Model health facts (1 read-only command).

`health_facts` walks the open drawing and returns compact facts per object (type, layer, class,
bounding box, and per type: wall ends and thickness, symbol name and scale, plug-in name and
host wall, Space outline, a signature for groups, and selected record fields). The checks
themselves run in the MCP server (vectorworks_mcp/health.py), where they can be unit-tested
without Vectorworks. Nothing in the drawing is changed.

Strictly Python 3.9.2 compatible and stdlib-only.
"""
import hashlib
import math
import os
import time

import vs

try:
    from .vw_utils import (
        MAX_DEPTH, T_GROUP, T_LINE, T_PARAMETRIC, T_SYMBOL, T_VIEWPORT, T_WALL,
        _all_layers, _bbox, _class_list, _nums, _type, _wall_thickness, command,
        get_units_info, get_uuid, type_name,
    )
except ImportError:  # executed as a top-level module inside Vectorworks
    from vw_utils import (
        MAX_DEPTH, T_GROUP, T_LINE, T_PARAMETRIC, T_SYMBOL, T_VIEWPORT, T_WALL,
        _all_layers, _bbox, _class_list, _nums, _type, _wall_thickness, command,
        get_units_info, get_uuid, type_name,
    )

# BuildResourceList types (Vectorworks 2026; see the v3.9.0 notes): name -> list type
RESOURCE_TYPES = {"symbols": 16, "hatches": 66, "textures": 97, "text_styles": 109,
                  "wall_styles": 127}
MAX_POINTS = 400
MAX_VALUE = 120


def _r(v, nd=1):
    try:
        return round(float(v), nd)
    except Exception:
        return None


def _pon(h):
    try:
        rec = vs.GetParametricRecord(h)
        return vs.GetName(rec) if rec else None
    except Exception:
        return None


def _wall_of(h):
    try:
        parent = vs.GetParent(h)
        if parent and _type(parent) == T_WALL:
            return get_uuid(parent)
    except Exception:
        pass
    return None


def _space_points(h):
    try:
        path = vs.GetCustomObjectPath(h)
        if not path:
            return None
        # the path is in the Space's own coordinates: rotate and move it into the drawing
        try:
            loc = vs.GetSymLoc(h)
            ox, oy = float(loc[0]), float(loc[1])
            rot = math.radians(float(vs.GetSymRot(h)))
        except Exception:
            ox, oy, rot = 0.0, 0.0, 0.0
        ca, sa = math.cos(rot), math.sin(rot)
        pts = []
        for i in range(1, min(int(vs.GetVertNum(path)), MAX_POINTS) + 1):
            v = vs.GetPolylineVertex(path, i)
            x, y = float(v[0][0]), float(v[0][1])
            pts.append([_r(ox + x * ca - y * sa), _r(oy + x * sa + y * ca)])
        return pts
    except Exception:
        return None


def _symbol_scale(h):
    """[x, y, z] scale factors of a symbol instance, or None when unknown/unscaled."""
    try:
        kind = int(vs.GetObjectVariableInt(h, 101))
        if kind <= 1:
            return None
        return [_r(vs.GetObjectVariableReal(h, 102), 4), _r(vs.GetObjectVariableReal(h, 103), 4),
                _r(vs.GetObjectVariableReal(h, 104), 4)]
    except Exception:
        return None


def _fields(h, wanted):
    """{field: value} for record fields whose (lower-case) name is in `wanted`."""
    out = {}
    if not wanted:
        return out
    try:
        n = int(vs.NumRecords(h))
    except Exception:
        return out
    for i in range(1, n + 1):
        try:
            r = vs.GetRecord(h, i)
            rn = vs.GetName(r)
            for j in range(1, int(vs.NumFields(r)) + 1):
                fn = vs.GetFldName(r, j)
                if fn.lower() in wanted:
                    out[fn] = str(vs.GetRField(h, rn, fn))[:MAX_VALUE]
        except Exception:
            continue
    return out


def _group_sig(h):
    """A signature that is equal for groups with the same content at the same relative place."""
    try:
        gb = _bbox(h)
        parts = []
        c = vs.FInGroup(h)
        n = 0
        while c and n < 200:
            b = _bbox(c)
            parts.append("%s|%s|%d,%d,%d,%d" % (_type(c), vs.GetClass(c), round(b[0] - gb[0]),
                                                 round(b[1] - gb[1]), round(b[2] - gb[0]),
                                                 round(b[3] - gb[1])))
            c = vs.NextObj(c)
            n += 1
        parts.sort()
        return hashlib.md5("\n".join(parts).encode("utf-8")).hexdigest()[:16], n
    except Exception:
        return None, 0


def _resources():
    out = {}
    for name, rtype in RESOURCE_TYPES.items():
        try:
            lst, num = vs.BuildResourceList(rtype, 0, "")
            out[name] = [vs.GetNameFromResourceList(lst, i) for i in range(1, int(num) + 1)]
        except Exception:
            out[name] = None
    return out


@command("health_facts", mutating=False)
def cmd_health_facts(p):
    """Facts for the model health check. p: max_objects (default 30000), fields (record field
    names to return, any record), layers (only these design layers)."""
    t0 = time.time()
    max_objects = int(p.get("max_objects") or 30000)
    wanted = set(str(f).lower() for f in (p.get("fields") or []))
    only = set(p.get("layers") or [])
    units = get_units_info()

    doc = {"file": None, "file_size_bytes": None}
    try:
        doc["file"] = vs.GetFName()
        path = vs.GetFPathName()
        if path and os.path.isfile(path):
            doc["file_size_bytes"] = os.path.getsize(path)
    except Exception:
        pass
    try:
        doc["user_origin"] = [_r(v) for v in _nums(vs.GetOrigin())[:2]]
    except Exception:
        doc["user_origin"] = None

    layers, objects, sym_use = [], [], {}
    state = {"truncated": False}

    def visit(h, lname, depth, parent):
        while h:
            if len(objects) >= max_objects:
                state["truncated"] = True
                return
            try:
                t = _type(h)
                if t == T_VIEWPORT:
                    h = vs.NextObj(h)
                    continue
                o = {"u": get_uuid(h), "t": t, "ty": type_name(t), "l": lname, "c": vs.GetClass(h)}
                b = _bbox(h)
                o["bb"] = [_r(b[0]), _r(b[1]), _r(b[2]), _r(b[3])]
                if depth:
                    o["d"] = depth
                if parent:
                    o["g"] = parent
                if t == T_WALL:
                    p1, p2 = _nums(vs.GetSegPt1(h)), _nums(vs.GetSegPt2(h))
                    o["p1"], o["p2"] = [_r(p1[0]), _r(p1[1])], [_r(p2[0]), _r(p2[1])]
                    o["th"] = _r(_wall_thickness(h))
                elif t == T_LINE:
                    p1, p2 = _nums(vs.GetSegPt1(h)), _nums(vs.GetSegPt2(h))
                    o["p1"], o["p2"] = [_r(p1[0]), _r(p1[1])], [_r(p2[0]), _r(p2[1])]
                elif t == T_SYMBOL:
                    nm = vs.GetSymName(h)
                    o["s"] = nm
                    sym_use[nm] = sym_use.get(nm, 0) + 1
                    sc = _symbol_scale(h)
                    if sc:
                        o["sc"] = sc
                elif t == T_PARAMETRIC:
                    o["n"] = _pon(h)
                    if o["n"] == "Space":
                        o["pts"] = _space_points(h)
                elif t == T_GROUP:
                    o["sig"], o["k"] = _group_sig(h)
                if t in (T_SYMBOL, T_PARAMETRIC, T_WALL) and wanted:
                    f = _fields(h, wanted)
                    if f:
                        o["f"] = f
                objects.append(o)
                if t == T_GROUP and depth < MAX_DEPTH:
                    visit(vs.FInGroup(h), lname, depth + 1, o["u"])
            except Exception:
                pass
            h = vs.NextObj(h)

    for lh in _all_layers():
        lname = vs.GetLName(lh) or ""
        try:
            kind = "sheet" if int(vs.GetObjectVariableInt(lh, 154)) == 2 else "design"
        except Exception:
            kind = "design"
        rec = {"name": lname, "kind": kind}
        if kind == "design":
            try:
                rec["scale"] = _r(vs.GetLScale(lh), 3)
                elev = _nums(vs.GetLayerElevation(lh))
                rec["elevation"] = _r(elev[0]) if elev else None
            except Exception:
                pass
        start = len(objects)
        if kind == "design" and (not only or lname in only):
            visit(vs.FInLayer(lh), lname, 0, None)
        rec["count"] = len(objects) - start
        layers.append(rec)

    # Doors and windows inside walls are not on the layer list: find them by plug-in name.
    seen = set(o["u"] for o in objects)

    def add_opening(h):
        try:
            u = get_uuid(h)
            if u in seen or len(objects) >= max_objects:
                return
            seen.add(u)
            b = _bbox(h)
            try:
                lname = vs.GetLName(vs.GetLayer(h))
            except Exception:
                lname = None
            o = {"u": u, "t": T_PARAMETRIC, "ty": type_name(T_PARAMETRIC), "l": lname,
                 "c": vs.GetClass(h), "n": _pon(h), "bb": [_r(b[0]), _r(b[1]), _r(b[2]), _r(b[3])]}
            if wanted:
                f = _fields(h, wanted)
                if f:
                    o["f"] = f
            objects.append(o)
        except Exception:
            pass

    try:
        vs.ForEachObject(add_opening, "((PON='Door') | (PON='Window'))")
    except Exception:
        pass
    host = {}
    try:
        def note_host(h):
            w = _wall_of(h)
            if w:
                host[get_uuid(h)] = w
        vs.ForEachObject(note_host, "((PON='Door') | (PON='Window'))")
    except Exception:
        pass
    for o in objects:
        if o.get("n") in ("Door", "Window"):
            o["w"] = host.get(o["u"])

    # Symbols used inside other symbol definitions count as used.
    try:
        sd = vs.FSymDef()
        while sd:
            c = vs.FInSymDef(sd)
            while c:
                if _type(c) == T_SYMBOL:
                    nm = vs.GetSymName(c)
                    sym_use[nm] = sym_use.get(nm, 0) + 1
                c = vs.NextObj(c)
            sd = vs.NextSymDef(sd)
    except Exception:
        pass

    return {
        "doc": doc,
        "units": units,
        "layers": layers,
        "classes": _class_list(),
        "objects": objects,
        "symbol_use": sym_use,
        "resources": _resources(),
        "truncated": state["truncated"],
        "elapsed_s": round(time.time() - t0, 2),
    }
