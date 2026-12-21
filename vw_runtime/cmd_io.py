"""I/O, external library, symbol measurement, DWG import, SVG, PDF, 3D export and save commands (9 commands).

Strictly Python 3.9.2 compatible and stdlib-only.
"""
import math
import os
import time
import vs

try:
    from .vw_utils import (
        CTX,
        NEVER_DELETE,
        T_GROUP,
        T_SYMDEF,
        _all_layers,
        _bbox,
        _class_list,
        _collect_handles,
        _geom,
        _is_poly_closed,
        _nums,
        _pen_rgb8,
        _type,
        _vertex,
        command,
        get_uuid,
        guard_layer,
        is_reserved_layer,
        type_name,
    )
except ImportError:
    from vw_utils import (
        CTX,
        NEVER_DELETE,
        T_GROUP,
        T_SYMDEF,
        _all_layers,
        _bbox,
        _class_list,
        _collect_handles,
        _geom,
        _is_poly_closed,
        _nums,
        _pen_rgb8,
        _type,
        _vertex,
        command,
        get_uuid,
        guard_layer,
        is_reserved_layer,
        type_name,
    )


@command("list_library_symbols", mutating=False)
def cmd_list_library_symbols(p):
    """List symbol definitions inside another .vwx file without opening it."""
    path = str(p["path"])
    if not os.path.exists(path):
        raise ValueError("file not found on this computer: %s" % path)
    rt = int(p.get("res_type", 16))
    lid, n = vs.BuildResourceListN(rt, path)
    flt = str(p.get("contains", "")).lower()
    names = []
    for i in range(1, int(n) + 1):
        nm = vs.GetNameFromResourceList(lid, i)
        if nm and (not flt or flt in nm.lower()):
            names.append(nm)
    return {
        "path": path,
        "total": int(n),
        "names": names[:3000],
        "shown": min(len(names), 3000),
    }


@command("import_library_symbols")
def cmd_import_library_symbols(p):
    """Import named symbol definitions from another .vwx file into the open document."""
    path = str(p["path"])
    if not os.path.exists(path):
        raise ValueError("file not found on this computer: %s" % path)
    rt = int(p.get("res_type", 16))
    wanted = list(p.get("names") or [])
    lid, n = vs.BuildResourceListN(rt, path)
    done = []
    missing = list(wanted)
    for i in range(1, int(n) + 1):
        nm = vs.GetNameFromResourceList(lid, i)
        if nm in wanted:
            h = vs.ImportResourceToCurrentFile(lid, i)
            done.append({"name": nm, "imported": bool(h)})
            if nm in missing:
                missing.remove(nm)
    CTX.invalidate_symbols()
    if done:
        CTX.changed = True
    return {"imported": done, "not_found": missing}


@command("measure_symbols", mutating=False)
def cmd_measure_symbols(p):
    """Measure plan footprints (w, d, offset_x, offset_y) of symbols via temp placement at (0,0) in Top/Plan."""
    out = {}
    have = set(CTX.symbol_names())
    layer = p.get("layer")
    CTX.goto_layer(layer)
    for name in p.get("names", []):
        if name not in have:
            out[name] = {"error": "symbol not in document"}
            continue
        h = None
        try:
            CTX.goto_layer(layer)
            vs.Symbol(name, (0.0, 0.0), 0.0)
            h = vs.LNewObj()
            if not h or vs.GetSymName(h) != name:
                raise RuntimeError("could not instantiate symbol '%s'" % name)
            x1, y1, x2, y2 = _bbox(h)
            ix, iy = _nums(vs.GetSymLoc(h))[:2]
            out[name] = {
                "w": x2 - x1,
                "d": y2 - y1,
                "offset_x": (x1 + x2) / 2.0 - ix,
                "offset_y": (y1 + y2) / 2.0 - iy,
            }
        except Exception as e:
            out[name] = {"error": str(e)}
        finally:
            if h:
                try:
                    vs.DelObject(h)
                except Exception:
                    pass
    return {"symbols": out}


@command("import_dwg")
def cmd_import_dwg(p):
    """Import a DWG/DXF file into the document and report new layers, classes, and optionally object geometry."""
    path = str(p["path"])
    if not os.path.exists(path):
        raise ValueError("DWG/DXF file not found: %s" % path)
    before_classes = set(_class_list())
    before_layers = [vs.GetLName(lh) for lh in _all_layers()]
    active = p.get("layer")
    CTX.goto_layer(active)

    existing = set()

    def collect(h):
        while h:
            try:
                existing.add(get_uuid(h))
                if _type(h) == T_GROUP:
                    collect(vs.FInGroup(h))
            except Exception:
                pass
            h = vs.NextObj(h)

    for lh in _all_layers():
        collect(vs.FInLayer(lh))

    res = vs.ImportDXFDWGFile(path, bool(p.get("batch_mode", True)))
    CTX.changed = True
    after_layers = [vs.GetLName(lh) for lh in _all_layers()]
    new_layers = [l for l in after_layers if l not in before_layers]
    new_classes = [c for c in _class_list() if c not in before_classes]

    out = {
        "import_result": res,
        "new_layers": new_layers,
        "new_classes": new_classes,
        "objects": [],
    }
    if p.get("dump", True):
        max_objs = int(p.get("max_objects", 5000))
        for lh in _all_layers():
            ln = vs.GetLName(lh) or ""
            if ln in new_layers or (active and ln == active):
                h = vs.FInLayer(lh)
                while h and len(out["objects"]) < max_objs:
                    try:
                        u = get_uuid(h)
                        if u not in existing:
                            g = _geom(h)
                            g["layer"] = ln
                            g["uuid"] = u
                            out["objects"].append(g)
                    except Exception as e:
                        out["objects"].append({"err": str(e)[:80]})
                    h = vs.NextObj(h)
    out["object_count"] = len(out["objects"])
    return out


@command("purge_import")
def cmd_purge_import(p):
    """DESTRUCTIVE: delete all objects on named layers, delete those layers, and delete named classes. Requires confirm=True."""
    if not p.get("confirm", False):
        raise ValueError("purge_import is destructive; pass confirm=True to execute")
    layers = list(p.get("layers") or [])
    for ln in layers:
        guard_layer(ln)

    removed, notes = 0, []
    for ln in layers:
        lh = vs.GetLayerByName(str(ln))
        if not lh:
            notes.append("layer not found: %s" % ln)
            continue
        for h in _collect_handles(vs.FInLayer(lh)):
            try:
                if _type(h) in NEVER_DELETE:
                    continue
                vs.DelObject(h)
                removed += 1
            except Exception as e:
                notes.append("del fail %s" % e)

    # Switch away from any layer about to be deleted
    remaining_layers = [vs.GetLName(l) for l in _all_layers() if vs.GetLName(l) not in layers]
    deleted_layers = []
    for ln in layers:
        lh = vs.GetLayerByName(str(ln))
        if lh:
            try:
                if vs.ActLayer() == lh:
                    if remaining_layers:
                        vs.Layer(remaining_layers[0])
                        CTX.orig_layer = remaining_layers[0]
                    else:
                        notes.append("layer %s is the only active layer; not deleted" % ln)
                        continue
                vs.DelObject(lh)
                deleted_layers.append(ln)
            except Exception as e:
                notes.append("layer delete failed %s: %s" % (ln, e))

    gone_classes = []
    for cn in p.get("classes") or []:
        if cn in _class_list() and cn != "None":
            try:
                vs.DelClass(cn)
                gone_classes.append(cn)
            except Exception as e:
                notes.append("class delete failed %s: %s" % (cn, e))
    CTX.changed = True
    return {
        "objects_removed": removed,
        "layers_deleted": deleted_layers,
        "classes_deleted": gone_classes,
        "notes": notes,
        "layers_after": [vs.GetLName(l) for l in _all_layers()],
        "classes_after": _class_list(),
    }


@command("svg_export", mutating=False)
def cmd_svg_export(p):
    """Export the main cluster (or window) of one design layer as an A1-scaled SVG file."""
    t0 = time.time()
    layer = str(p.get("layer") or CTX.orig_layer or "")
    if not layer:
        raise ValueError("layer is required")
    lh = vs.GetLayerByName(layer)
    if not lh:
        raise ValueError("layer not found: '%s'" % layer)
    out_path = str(p.get("path") or "")
    if not out_path:
        raise ValueError("path (output .svg file path) is required")

    out = {"calib": {}}
    # Calibrate arc bbox semantics using a safe temp arc only if layer is not reserved
    arc_full_rect = None
    if not is_reserved_layer(layer):
        th = None
        try:
            vs.Layer(layer)
            vs.ArcByCenter(1000.0, 1000.0, 500.0, 0.0, 90.0)
            th = vs.LNewObj()
            if th:
                bb = _bbox(th)
                out["calib"]["arc_bbox"] = [round(v, 1) for v in bb]
                arc_full_rect = abs(bb[0] - 500.0) < 1.0 and abs(bb[1] - 500.0) < 1.0
        except Exception as e:
            out["calib"]["arc_error"] = str(e)[:80]
        finally:
            if th:
                try:
                    vs.DelObject(th)
                except Exception:
                    pass
    out["calib"]["arc_full_rect"] = arc_full_rect

    def solve3(A, b):
        n = 3
        M = [A[i][:] + [b[i]] for i in range(n)]
        for i in range(n):
            piv = max(range(i, n), key=lambda r: abs(M[r][i]))
            if abs(M[piv][i]) < 1e-9:
                return None
            M[i], M[piv] = M[piv], M[i]
            for r in range(n):
                if r != i:
                    f = M[r][i] / M[i][i]
                    M[r] = [M[r][c] - f * M[i][c] for c in range(n + 1)]
        return [M[i][n] / M[i][i] for i in range(n)]

    def arc_pts(h):
        st, sw = [float(v) for v in _nums(vs.GetArc(h))[:2]]
        b = _bbox(h)
        if arc_full_rect:
            cx, cy, r = (b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0, (b[2] - b[0]) / 2.0
        else:
            a0, a1 = (st, st + sw) if sw >= 0 else (st + sw, st)
            if a1 - a0 >= 359.9:
                cx, cy, r = (b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0, (b[2] - b[0]) / 2.0
            else:
                angs = [a0, a1] + [k * 90.0 for k in range(-8, 9) if a0 < k * 90.0 < a1]
                cs = [math.cos(math.radians(a)) for a in angs]
                sn = [math.sin(math.radians(a)) for a in angs]
                rows = [
                    ([1, 0, min(cs)], b[0]),
                    ([1, 0, max(cs)], b[2]),
                    ([0, 1, min(sn)], b[1]),
                    ([0, 1, max(sn)], b[3]),
                ]
                A = [[sum(r[0][i] * r[0][j] for r in rows) for j in range(3)] for i in range(3)]
                y = [sum(r[0][i] * r[1] for r in rows) for i in range(3)]
                s = solve3(A, y)
                if not s:
                    return []
                cx, cy, r = s
        n = max(6, int(math.ceil(abs(sw) / 6.0)))
        return [
            (
                cx + r * math.cos(math.radians(st + sw * i / float(n))),
                cy + r * math.sin(math.radians(st + sw * i / float(n))),
            )
            for i in range(n + 1)
        ]

    def sty(h):
        pen = _pen_rgb8(h) or (0, 0, 0)
        try:
            lw = int(vs.GetLW(h))
        except Exception:
            lw = 0
        fc = None
        try:
            fp = int(vs.GetFPat(h))
            if fp == 1:
                v = _nums(vs.GetFillFore(h))
                fc = tuple(int(round(x / 257.0)) for x in v[:3])
        except Exception:
            pass
        return (pen, lw, fc)

    symdefs = {}
    sd = vs.FSymDef()
    while sd:
        symdefs[vs.GetName(sd)] = sd
        sd = vs.NextSymDef(sd)
    prim_cache, bbox_cache = {}, {}
    stats = {"types": {}, "sym_ok": 0, "sym_poor": 0, "sym_missing": 0}

    def prims_of(first, depth, single=False):
        res = []
        h = first
        while h:
            try:
                t = _type(h)
                tn = type_name(t)
                cl = vs.GetClass(h) or "None"
                if "out of scope" in cl.lower():
                    h = None if single else vs.NextObj(h)
                    continue
                if tn == "line":
                    a = _nums(vs.GetSegPt1(h))[:2]
                    b = _nums(vs.GetSegPt2(h))[:2]
                    res.append(("L", [tuple(a), tuple(b)], False, cl, sty(h)))
                elif tn in ("polygon", "polyline"):
                    n = int(vs.GetVertNum(h))
                    pts = [(_vertex(h, i)[0], _vertex(h, i)[1]) for i in range(1, min(n, 2000) + 1)]
                    closed = True if tn == "polygon" else _is_poly_closed(h, default=False)
                    res.append(("P", pts, closed, cl, sty(h)))
                elif tn == "rectangle":
                    b = _bbox(h)
                    res.append(("P", [(b[0], b[1]), (b[2], b[1]), (b[2], b[3]), (b[0], b[3])], True, cl, sty(h)))
                elif tn == "oval":
                    b = _bbox(h)
                    cx, cy = (b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0
                    rx, ry = (b[2] - b[0]) / 2.0, (b[3] - b[1]) / 2.0
                    pts = [
                        (cx + rx * math.cos(2 * math.pi * i / 48.0), cy + ry * math.sin(2 * math.pi * i / 48.0))
                        for i in range(48)
                    ]
                    res.append(("P", pts, True, cl, sty(h)))
                elif tn == "arc":
                    pts = arc_pts(h)
                    if len(pts) > 1:
                        res.append(("L", pts, False, cl, sty(h)))
                elif tn == "text":
                    res.append(("T", h, cl))
                elif tn in ("group", "dimension") and depth < 6:
                    res.extend(prims_of(vs.FInGroup(h), depth + 1))
                elif tn == "symbol" and depth < 4:
                    res.append(("S", vs.GetSymName(h), tuple(_nums(vs.GetSymLoc(h))[:2]), float(vs.GetSymRot(h)), cl))
                else:
                    stats["types"][tn] = stats["types"].get(tn, 0) + 1
            except Exception:
                stats["types"]["error"] = stats["types"].get("error", 0) + 1
            h = None if single else vs.NextObj(h)
        return res

    def sd_prims(name):
        if name not in prim_cache:
            sdh = symdefs.get(name)
            if not sdh:
                try:
                    g = vs.GetObject(name)
                    if g and _type(g) == T_SYMDEF:
                        sdh = g
                except Exception:
                    sdh = None
            prim_cache[name] = prims_of(vs.FInSymDef(sdh), 0) if sdh else None
        return prim_cache[name]

    def prim_pts(prims, depth=0):
        pts = []
        for pr in prims or []:
            if pr[0] in ("L", "P"):
                pts.extend(pr[1])
            elif pr[0] == "S" and depth < 3:
                sub = sd_prims(pr[1])
                if sub:
                    a = math.radians(pr[3])
                    ca, sa = math.cos(a), math.sin(a)
                    for x, y in prim_pts(sub, depth + 1):
                        pts.append((pr[2][0] + ca * x - sa * y, pr[2][1] + sa * x + ca * y))
        return pts

    def xf_mk(loc, rot, mx, my):
        a = math.radians(rot)
        ca, sa = math.cos(a), math.sin(a)
        return lambda x, y: (loc[0] + ca * (mx * x) - sa * (my * y), loc[1] + sa * (mx * x) + ca * (my * y))

    tops, big = [], float(p.get("big", 50000))
    skip_cls = set(p.get("skip_classes") or [])
    for h in _collect_handles(vs.FInLayer(lh)):
        try:
            b = _bbox(h)
            if (vs.GetClass(h) or "None") not in skip_cls:
                tops.append((h, b))
        except Exception:
            pass
    out["top_level"] = len(tops)

    cell = 10000.0
    occ = {}
    for h, b in tops:
        if (b[2] - b[0]) > big or (b[3] - b[1]) > big:
            continue
        key = (
            int(math.floor(((b[0] + b[2]) / 2.0) / cell)),
            int(math.floor(((b[1] + b[3]) / 2.0) / cell)),
        )
        occ.setdefault(key, []).append(b)
    seen, comps = set(), []
    keys = set(occ)
    for k in list(occ):
        if k in seen:
            continue
        stack, comp = [k], []
        seen.add(k)
        while stack:
            c = stack.pop()
            comp.append(c)
            for dx in (-2, -1, 0, 1, 2):
                for dy in (-2, -1, 0, 1, 2):
                    n2 = (c[0] + dx, c[1] + dy)
                    if n2 in keys and n2 not in seen:
                        seen.add(n2)
                        stack.append(n2)
        cnt = sum(len(occ[c]) for c in comp)
        bx = [v for c in comp for b in occ[c] for v in (b[0], b[2])]
        by = [v for c in comp for b in occ[c] for v in (b[1], b[3])]
        comps.append({"n": cnt, "bbox": [round(min(bx)), round(min(by)), round(max(bx)), round(max(by))]})
    comps.sort(key=lambda c: -c["n"])
    out["clusters"] = comps[:8]
    ci = int(p.get("cluster", 0))
    win = p.get("window") or (comps[ci]["bbox"] if len(comps) > ci else None)
    if not win:
        raise RuntimeError("nothing to export on layer '%s'" % layer)

    m = 500.0
    win = [win[0] - m, win[1] - m, win[2] + m, win[3] + m]
    out["window"] = win
    W, Hh = win[2] - win[0], win[3] - win[1]
    land = W >= Hh
    sheet_w, sheet_h = (841.0, 594.0) if land else (594.0, 841.0)
    margin = 20.0
    S = p.get("scale")
    if not S:
        for cand in (10, 20, 25, 50, 75, 100, 125, 150, 200, 250, 300, 400, 500, 750, 1000, 1500, 2000, 5000):
            if W / cand <= sheet_w - 2 * margin and Hh / cand <= sheet_h - 2 * margin:
                S = cand
                break
    S = float(S or 1000)
    k = 1.0 / S
    ox = (sheet_w - W * k) / 2.0
    oy = (sheet_h - Hh * k) / 2.0

    def TX(x, y):
        return (ox + (x - win[0]) * k, oy + (win[3] - y) * k)

    groups = {}

    def grp(cl):
        return groups.setdefault(cl, {"fills": [], "paths": {}, "texts": []})

    def rgb_hex(c):
        return "#%02x%02x%02x" % (c[0], c[1], c[2])

    def emit(pr, T, inst_cls):
        kind = pr[0]
        if kind in ("L", "P"):
            pts = [TX(*T(x, y)) for (x, y) in pr[1]]
            if len(pts) < 2:
                return
            cl = pr[3] if pr[3] != "None" else inst_cls
            g = grp(cl)
            pen, lw, fc = pr[4]
            d = "M" + " L".join("%.2f %.2f" % pt for pt in pts) + (" Z" if pr[2] else "")
            wmm = min(1.2, max(0.12, lw * 0.0254)) if lw else 0.13
            if pr[0] == "P" and pr[2] and fc is not None:
                g["fills"].append((rgb_hex(fc), rgb_hex(pen), round(wmm, 2), d))
            else:
                g["paths"].setdefault((rgb_hex(pen), round(wmm, 2)), []).append(d)
        elif kind == "T":
            h = pr[1]
            try:
                o = _nums(vs.GetTextOrientation(h))
                ang = o[2] if len(o) > 2 else 0.0
                txt = vs.GetText(h)
                size = float(vs.GetTextSize(h, 1)) * 0.3528
                just = int(vs.GetTextJust(h))
                x, y = TX(*T(o[0], o[1]))
                lines = str(txt).replace("\n", "\r").split("\r")
                cl = pr[2]
                tspans = ""
                for i, ln in enumerate(lines):
                    esc = ln.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                    tspans += '<tspan x="0" dy="%.2f">%s</tspan>' % (0 if i == 0 else size * 1.2, esc)
                anchor = {1: "start", 2: "middle", 3: "end"}.get(just, "start")
                grp(cl)["texts"].append(
                    '<text transform="translate(%.2f %.2f) rotate(%.1f)" font-size="%.2f" '
                    'text-anchor="%s" font-family="Arial" fill="#000">%s</text>'
                    % (x, y, -ang, max(size, 0.8), anchor, tspans)
                )
            except Exception:
                stats["types"]["text_error"] = stats["types"].get("text_error", 0) + 1
        elif kind == "S":
            sub = sd_prims(pr[1])
            if sub is None:
                stats["sym_missing"] += 1
                return
            T2 = xf_mk(pr[2], pr[3], 1, 1)
            for q in sub:
                emit(q, lambda x, y, T2=T2, T=T: T(*T2(x, y)), pr[4] if pr[4] != "None" else inst_cls)

    can_flatten = bool(p.get("flat", True)) and not is_reserved_layer(layer)
    n_done = 0
    for h, b in tops:
        cx, cy = (b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0
        if not (win[0] <= cx <= win[2] and win[1] <= cy <= win[3]):
            continue
        if (b[2] - b[0]) > big or (b[3] - b[1]) > big:
            continue
        try:
            t = _type(h)
            tn = type_name(t)
            cl = vs.GetClass(h) or "None"
            if "out of scope" in cl.lower():
                continue
            if tn == "symbol" and can_flatten:
                d = vs.HDuplicate(h, 0, 0)
                g = None
                try:
                    vs.SymbolToGroup(d, 2)
                    if _type(d) == T_GROUP:
                        g = d
                    else:
                        ln = vs.LNewObj()
                        if ln and _type(ln) == T_GROUP:
                            g = ln
                    if g is None:
                        stats["flat_fail"] = stats.get("flat_fail", 0) + 1
                    else:
                        stats["flat_ok"] = stats.get("flat_ok", 0) + 1
                        for pr in prims_of(vs.FInGroup(g), 0):
                            emit(pr, lambda x, y: (x, y), cl)
                finally:
                    for o in (g, d):
                        try:
                            if o:
                                vs.DelObject(o)
                                break
                        except Exception:
                            pass
                n_done += 1
                continue
            if tn == "symbol":
                name = vs.GetSymName(h)
                sub = sd_prims(name)
                if not sub:
                    stats["sym_missing"] += 1
                    continue
                if name not in bbox_cache:
                    ps = prim_pts(sub)
                    bbox_cache[name] = (
                        [min(q[0] for q in ps), min(q[1] for q in ps), max(q[0] for q in ps), max(q[1] for q in ps)]
                        if ps
                        else None
                    )
                lb = bbox_cache[name]
                if not lb:
                    stats["sym_missing"] += 1
                    continue
                loc = tuple(_nums(vs.GetSymLoc(h))[:2])
                rot = float(vs.GetSymRot(h))
                best = None
                for mx, my in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
                    T = xf_mk(loc, rot, mx, my)
                    cs = [T(lb[0], lb[1]), T(lb[2], lb[1]), T(lb[2], lb[3]), T(lb[0], lb[3])]
                    bb = [min(c[0] for c in cs), min(c[1] for c in cs), max(c[0] for c in cs), max(c[1] for c in cs)]
                    err = sum(abs(bb[i] - b[i]) for i in range(4))
                    if best is None or err < best[0]:
                        best = (err, T)
                tol = 0.02 * ((b[2] - b[0]) + (b[3] - b[1])) + 20.0
                stats["sym_ok" if best[0] <= tol * 2 else "sym_poor"] += 1
                for pr in sub:
                    emit(pr, best[1], cl)
            else:
                for pr in prims_of(h, 0, True):
                    emit(pr, lambda x, y: (x, y), cl)
            n_done += 1
        except Exception:
            stats["types"]["export_error"] = stats["types"].get("export_error", 0) + 1

    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<svg xmlns="http://www.w3.org/2000/svg" width="%gmm" height="%gmm" viewBox="0 0 %g %g">'
        % (sheet_w, sheet_h, sheet_w, sheet_h),
        '<rect width="%g" height="%g" fill="#ffffff"/>' % (sheet_w, sheet_h),
    ]
    for cl in sorted(groups):
        g = groups[cl]
        gid = "".join(ch if ch.isalnum() else "_" for ch in cl)
        parts.append('<g id="%s" fill="none" stroke-linejoin="round" stroke-linecap="round">' % gid)
        for fcol, pcol, wmm, d in g["fills"]:
            parts.append('<path d="%s" fill="%s" stroke="%s" stroke-width="%g"/>' % (d, fcol, pcol, wmm))
        for (pcol, wmm), ds in g["paths"].items():
            parts.append('<path d="%s" stroke="%s" stroke-width="%g"/>' % (" ".join(ds), pcol, wmm))
        parts.extend(g["texts"])
        parts.append("</g>")
    parts.append("</svg>")
    svg = "\n".join(parts)

    parent_dir = os.path.dirname(os.path.abspath(out_path))
    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(svg)

    out.update({
        "path": out_path,
        "scale": S,
        "sheet": [sheet_w, sheet_h],
        "objects_exported": n_done,
        "classes": len(groups),
        "svg_bytes": len(svg),
        "stats": stats,
        "seconds": round(time.time() - t0, 2),
    })
    return out


@command("export_pdf", mutating=False)
def cmd_export_pdf(p):
    """Export current view, named sheet layer, or saved view(s) to PDF via Vectorworks PDF API."""
    path = str(p["path"])
    parent_dir = os.path.dirname(os.path.abspath(path))
    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)

    saved_views = list(p.get("saved_views") or [])
    if p.get("saved_view"):
        saved_views.append(str(p["saved_view"]))
    if p.get("layer"):
        lh = vs.GetLayerByName(str(p["layer"]))
        if not lh:
            raise ValueError("layer not found: '%s'" % p["layer"])
        vs.Layer(str(p["layer"]))

    opened = vs.OpenPDFDocument(path)
    if not opened:
        raise RuntimeError(
            "vs.OpenPDFDocument returned False for '%s' "
            "(ensure PDF export settings are initialized in Vectorworks)" % path
        )
    exported = []
    try:
        if saved_views:
            for sv in saved_views:
                rc = vs.ExportPDFPages(str(sv))
                exported.append({"view": str(sv), "result": int(rc)})
        else:
            rc = vs.ExportPDFPages("")
            exported.append({"view": p.get("layer") or "active", "result": int(rc)})
    finally:
        vs.ClosePDFDocument()

    exists = os.path.exists(path)
    size = os.path.getsize(path) if exists else 0
    is_pdf = False
    if exists and size >= 5:
        try:
            with open(path, "rb") as f:
                is_pdf = (f.read(5) == b"%PDF-")
        except Exception:
            is_pdf = False
    if not exists or size == 0 or not is_pdf:
        raise RuntimeError(
            "VectorScript OpenPDFDocument/ExportPDFPages did not write a valid PDF to '%s' "
            "(exists=%s, size=%d, valid_pdf=%s). VectorScript OpenPDFDocument requires prior "
            "interactive AcquireExportPDFSettingsAndLocation(); use native C++ export_pdf "
            "(IExportPDF) for headless PDF export." % (path, exists, size, is_pdf)
        )
    return {
        "path": path,
        "exists": True,
        "size_bytes": size,
        "pages": exported,
    }


@command("save_document", mutating=False)
def cmd_save_document(p):
    """Save the active Vectorworks document without dialogs (to path, or current file path if omitted)."""
    path = p.get("path")
    if not path:
        path = vs.GetFPathName()
        if not path:
            raise ValueError("active document has not been saved yet; provide an explicit path")
    path = str(path)
    parent_dir = os.path.dirname(os.path.abspath(path))
    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)
    rc = vs.SaveActiveDocument(path)
    return {
        "path": path,
        "return_code": int(rc) if rc is not None else 0,
        "saved": os.path.exists(path),
    }


# 3D model export: format -> (file extensions, writer). STEP/SAT/IGES always export every visible
# 3D object; STL can be limited to the selection or the active layer.
_EXPORT_3D = {
    "step": ((".step", ".stp"), lambda path, p: vs.ExportSTEP(path, bool(p.get("solids_as_surfaces")))),
    "sat": ((".sat",), lambda path, p: vs.ExportSAT(path, bool(p.get("solids_as_surfaces")))),
    "iges": ((".iges", ".igs"), lambda path, p: vs.ExportIGES(path, bool(p.get("solids_as_surfaces")))),
    "stl": ((".stl",), None),
}
_STL_SCOPES = {"selected": 0, "layer": 1, "all": 2}


@command("export_3d", mutating=False)
def cmd_export_3d(p):
    """Export the 3D model to STEP, SAT, IGES or STL without dialogs."""
    fmt = str(p.get("format") or "").strip().lower()
    if fmt == "stp":
        fmt = "step"
    elif fmt == "igs":
        fmt = "iges"
    if fmt not in _EXPORT_3D:
        raise ValueError("format must be one of step, sat, iges, stl (got %r)" % p.get("format"))
    exts, writer = _EXPORT_3D[fmt]
    path = os.path.expanduser(str(p.get("path") or "").strip())
    if not path or not os.path.isabs(path):
        raise ValueError("path must be an absolute file path (~ is allowed)")
    if os.path.splitext(path)[1].lower() not in exts:
        raise ValueError("a %s file name must end in %s" % (fmt.upper(), " or ".join(exts)))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        os.remove(path)

    out = {"path": path, "format": fmt}
    if fmt == "stl":
        scope = str(p.get("scope") or "all").strip().lower()
        if scope not in _STL_SCOPES:
            raise ValueError("scope must be one of selected, layer, all (got %r)" % p.get("scope"))
        quality = float(p.get("quality") if p.get("quality") is not None else 50)
        if not 0 <= quality <= 100:
            raise ValueError("quality must be between 0 (coarse) and 100 (fine)")
        binary = p.get("binary") is not False
        ok = vs.ExportSTL(path, binary, quality, _STL_SCOPES[scope])
        out.update({"scope": scope, "quality": quality, "binary": binary})
    else:
        ok = writer(path, p)
        out.update({"scope": "all visible 3D objects", "solids_as_surfaces": bool(p.get("solids_as_surfaces"))})

    size = os.path.getsize(path) if os.path.exists(path) else 0
    if not ok or size <= 0:
        hint = ""
        if fmt == "stl" and out["scope"] == "selected":
            hint = " Nothing 3D is selected, or the selection has no 3D geometry."
        else:
            hint = " The drawing may have no visible 3D objects."
        raise RuntimeError("Vectorworks did not write the %s file %s.%s" % (fmt.upper(), path, hint))
    out["size_bytes"] = size
    return out
