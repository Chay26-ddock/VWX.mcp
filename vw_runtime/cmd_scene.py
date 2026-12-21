"""Scene inspection, query, and inventory commands (14 read-only commands).

Strictly Python 3.9.2 compatible and stdlib-only.
"""
import re
import time
import vs

try:
    from .vw_utils import (
        CTX,
        MAX_DEPTH,
        MAX_SELECTION,
        T_DIM,
        T_EXTRUDE,
        T_GROUP,
        T_LAYER,
        T_LINE,
        T_LOCUS,
        T_LOCUS3D,
        T_OVAL,
        T_PARAMETRIC,
        T_POLYGON,
        T_POLYLINE,
        T_RECT,
        T_ROUNDRECT,
        T_SLAB,
        T_SYMBOL,
        T_TEXT,
        T_VIEWPORT,
        T_WALL,
        VP_ANNOTATION,
        _all_layers,
        _bbox,
        _class_list,
        _describe,
        _layer_name,
        _nl,
        _nums,
        _records,
        _type,
        _vertex,
        _vp_annot_transform,
        _vp_group_children,
        _wall_thickness,
        command,
        find_sheet_title_block,
        get_obj_by_uuid,
        get_units_info,
        doc_to_mm,
        get_uuid,
        is_reserved_layer,
        list_title_block_styles,
        read_sheet_properties,
        type_name,
    )
except ImportError:
    from vw_utils import (
        CTX,
        MAX_DEPTH,
        MAX_SELECTION,
        T_DIM,
        T_EXTRUDE,
        T_GROUP,
        T_LAYER,
        T_LINE,
        T_LOCUS,
        T_LOCUS3D,
        T_OVAL,
        T_PARAMETRIC,
        T_POLYGON,
        T_POLYLINE,
        T_RECT,
        T_ROUNDRECT,
        T_SLAB,
        T_SYMBOL,
        T_TEXT,
        T_VIEWPORT,
        T_WALL,
        VP_ANNOTATION,
        _all_layers,
        _bbox,
        _class_list,
        _describe,
        _layer_name,
        _nl,
        _nums,
        _records,
        _type,
        _vertex,
        _vp_annot_transform,
        _vp_group_children,
        _wall_thickness,
        command,
        find_sheet_title_block,
        get_obj_by_uuid,
        get_units_info,
        doc_to_mm,
        get_uuid,
        is_reserved_layer,
        list_title_block_styles,
        read_sheet_properties,
        type_name,
    )


def _layer_info(lh):
    name = vs.GetLName(lh) or ""
    rec = {"name": name}
    try:
        lt = int(vs.GetObjectVariableInt(lh, 154))
        rec["layer_type"] = "sheet" if lt == 2 else "design"
        rec["layer_type_code"] = lt
    except Exception:
        pass
    try:
        rec["scale"] = float(vs.GetLScale(lh))
    except Exception:
        pass
    try:
        vis = int(vs.GetLVis(lh))
        rec["visibility"] = {0: "visible", -1: "invisible", 2: "gray"}.get(vis, str(vis))
        rec["visibility_code"] = vis
    except Exception:
        pass
    try:
        elev = _nums(vs.GetLayerElevation(lh))
        if len(elev) >= 2:
            rec["elevation"] = elev[0]
            rec["wall_height"] = elev[1]
    except Exception:
        pass
    if rec.get("layer_type") == "sheet":
        rec.update(read_sheet_properties(lh))
        try:
            vp_cnt = 0
            h = vs.FInLayer(lh)
            while h:
                if _type(h) == T_VIEWPORT:
                    vp_cnt += 1
                h = vs.NextObj(h)
            rec["viewport_count"] = vp_cnt
        except Exception:
            pass
        tbb_h, tbb_style = find_sheet_title_block(lh)
        rec["has_title_block"] = bool(tbb_h)
        rec["title_block_style"] = tbb_style
    return rec


@command("get_state", mutating=False)
def cmd_get_state(p):
    """Full document snapshot: file, units, active layer/class, layers, classes, symbols, selection."""
    max_sel = int(p.get("max_selection", MAX_SELECTION))
    state = {"ts": time.time()}
    try:
        state["file"] = vs.GetFName()
    except Exception:
        state["file"] = None
    try:
        state["file_path"] = vs.GetFPathName()
    except Exception:
        state["file_path"] = None
    state["units"] = get_units_info()
    try:
        ah = vs.ActLayer()
        state["active_layer"] = vs.GetLName(ah) if ah else None
    except Exception:
        state["active_layer"] = None
    try:
        state["active_class"] = vs.ActiveClass()
    except Exception:
        state["active_class"] = None

    layers = []
    layer_handles = []
    for lh in _all_layers():
        lname = vs.GetLName(lh) or ""
        layers.append(lname)
        layer_handles.append((lh, lname))
    state["layers"] = layers
    state["classes"] = _class_list()
    try:
        state["symbols"] = list(CTX.symbol_names())
    except Exception as e:
        state["symbols"] = []
        state["symbols_error"] = str(e)

    sel = []
    total = 0
    try:
        for lh, lname in layer_handles:
            s = vs.FSObject(lh)
            while s:
                total += 1
                if len(sel) < max_sel:
                    sel.append(_describe(s, lname))
                s = vs.NextSObj(s)
    except Exception as e:
        state["selection_error"] = str(e)
    state["selection"] = sel
    state["selection_count"] = total
    state["selection_truncated"] = total > len(sel)
    return state


@command("list_layers", mutating=False)
def cmd_list_layers(p):
    """List all layers with type (design/sheet), scale, visibility, and elevation."""
    include_details = bool(p.get("include_details", True))
    active = vs.GetLName(vs.ActLayer()) if vs.ActLayer() else None
    layers = []
    for lh in _all_layers():
        if include_details:
            info = _layer_info(lh)
            info["active"] = (info["name"] == active)
            layers.append(info)
        else:
            layers.append(vs.GetLName(lh) or "")
    out = {"active_layer": active, "count": len(layers), "layers": layers}
    if include_details:
        out["title_block_styles"] = list_title_block_styles()
    return out


@command("list_classes", mutating=False)
def cmd_list_classes(p):
    """List all class names in the document (optional substring filter)."""
    flt = str(p.get("contains", "")).lower()
    classes = _class_list()
    if flt:
        classes = [c for c in classes if flt in c.lower()]
    try:
        active = vs.ActiveClass()
    except Exception:
        active = None
    return {"active_class": active, "count": len(classes), "classes": classes}


@command("list_symbols", mutating=False)
def cmd_list_symbols(p):
    """List all symbol definition names in the active document (optional substring filter)."""
    flt = str(p.get("contains", "")).lower()
    names = list(CTX.symbol_names())
    if flt:
        names = [n for n in names if flt in n.lower()]
    return {"count": len(names), "symbols": names}


@command("get_selection", mutating=False)
def cmd_get_selection(p):
    """Return currently selected objects across all layers (or active_layer_only=True)."""
    max_items = int(p.get("max_items", MAX_SELECTION))
    include_records = bool(p.get("include_records", False))
    active_only = bool(p.get("active_layer_only", False))
    sel = []
    total = 0

    if active_only:
        ah = vs.ActLayer()
        aname = vs.GetLName(ah) if ah else ""
        s = vs.FSActLayer()
        while s:
            total += 1
            if len(sel) < max_items:
                sel.append(_describe(s, aname, include_records=include_records))
            s = vs.NextSObj(s)
    else:
        for lh in _all_layers():
            lname = vs.GetLName(lh) or ""
            s = vs.FSObject(lh)
            while s:
                total += 1
                if len(sel) < max_items:
                    sel.append(_describe(s, lname, include_records=include_records))
                s = vs.NextSObj(s)

    return {
        "count": total,
        "truncated": total > len(sel),
        "selection": sel,
    }


@command("get_object_info", mutating=False)
def cmd_get_object_info(p):
    """Inspect one or more objects by uuid (or name) with full geometry, attributes, and records."""
    uuids = list(p.get("uuids") or [])
    if p.get("uuid"):
        uuids.append(p["uuid"])
    if not uuids and p.get("name"):
        h = vs.GetObject(str(p["name"]))
        if not h:
            raise ValueError("no object named '%s'" % p["name"])
        return {"object": _describe(h, _layer_name(h), include_records=True)}

    if not uuids:
        raise ValueError("uuid, uuids, or name is required")

    items = []
    missing = []
    for u in uuids:
        try:
            h = get_obj_by_uuid(u)
            items.append(_describe(h, _layer_name(h), include_records=True))
        except Exception:
            missing.append(u)
    if len(uuids) == 1 and items:
        return {"object": items[0], "objects": items, "missing": missing}
    return {"objects": items, "count": len(items), "missing": missing}


@command("inventory", mutating=False)
def cmd_inventory(p):
    """Top-level objects grouped by class with type counts, layers, bbox, and group children classes."""
    only_layers = set(p.get("layers") or [])
    by_class = {}

    def grow(box, b):
        if box is None:
            return list(b)
        return [min(box[0], b[0]), min(box[1], b[1]), max(box[2], b[2]), max(box[3], b[3])]

    for lh in _all_layers():
        lname = vs.GetLName(lh) or ""
        if only_layers and lname not in only_layers:
            continue
        h = vs.FInLayer(lh)
        while h:
            try:
                t = _type(h)
                tn = type_name(t)
                cl = vs.GetClass(h) or "None"
                e = by_class.setdefault(
                    cl,
                    {"count": 0, "types": {}, "layers": {}, "bbox": None, "group_children": {}},
                )
                e["count"] += 1
                e["types"][tn] = e["types"].get(tn, 0) + 1
                e["layers"][lname] = e["layers"].get(lname, 0) + 1
                try:
                    e["bbox"] = grow(e["bbox"], _bbox(h))
                except Exception:
                    pass
                if t == T_GROUP:
                    c = vs.FInGroup(h)
                    while c:
                        ccl = vs.GetClass(c) or "None"
                        e["group_children"][ccl] = e["group_children"].get(ccl, 0) + 1
                        c = vs.NextObj(c)
            except Exception:
                pass
            h = vs.NextObj(h)
    return {"by_class": by_class}


@command("layer_census", mutating=False)
def cmd_layer_census(p):
    """Per-layer census: type, scale, visibility, top-level counts by class|type, symbols, groups, bbox."""
    only_layers = set(p.get("layers") or [])
    out = []
    for lh in _all_layers():
        lname = vs.GetLName(lh) or ""
        if only_layers and lname not in only_layers:
            continue
        rec = _layer_info(lh)
        counts, grp, syms = {}, {}, {}
        bb = [None, None, None, None]
        n = 0
        h = vs.FInLayer(lh)
        while h:
            try:
                n += 1
                t = _type(h)
                cl = vs.GetClass(h) or "None"
                key = "%s|%s" % (cl, type_name(t))
                counts[key] = counts.get(key, 0) + 1
                try:
                    b = _bbox(h)
                    for i, fn in ((0, min), (1, min), (2, max), (3, max)):
                        bb[i] = b[i] if bb[i] is None else fn(bb[i], b[i])
                except Exception:
                    pass
                if t == T_SYMBOL:
                    nm = vs.GetSymName(h) or "?"
                    syms[nm] = syms.get(nm, 0) + 1
                elif t == T_GROUP:
                    c = vs.FInGroup(h)
                    k = 0
                    while c and k < 400:
                        k += 1
                        ck = "%s|%s" % (vs.GetClass(c) or "None", type_name(_type(c)))
                        grp[ck] = grp.get(ck, 0) + 1
                        c = vs.NextObj(c)
            except Exception:
                pass
            h = vs.NextObj(h)
        rec["n"] = n
        rec["counts"] = counts
        if grp:
            rec["in_groups"] = grp
        if syms:
            rec["symbols"] = syms
        rec["bbox"] = [round(v, 1) if v is not None else None for v in bb]
        out.append(rec)
    return {"layers": out}


@command("read_window", mutating=False)
def cmd_read_window(p):
    """Spatial query: objects (incl. inside groups) whose bbox overlaps any window [x1,y1,x2,y2]."""
    wins = [[float(v) for v in w] for w in (p.get("windows") or [])]
    if not wins and p.get("window"):
        wins = [[float(v) for v in p["window"]]]
    if not wins:
        raise ValueError("windows (list of [x1, y1, x2, y2]) is required")
    # Accept the corners in any order (Vectorworks boxes are usually top-left -> bottom-right).
    wins = [[min(w[0], w[2]), min(w[1], w[3]), max(w[0], w[2]), max(w[1], w[3])] for w in wins]
    layers = p.get("layers") or ([CTX.orig_layer] if CTX.orig_layer else [])
    skip_classes = [str(c).lower() for c in (p.get("skip_class_contains") or [])]
    only_syms = set(p.get("only_symbols") or [])
    only_types = set(p.get("only_types") or [])
    max_items = int(p.get("max_items", 4000))
    out, total = [], [0]

    def hits(b):
        for w in wins:
            if b[0] <= w[2] and b[2] >= w[0] and b[1] <= w[3] and b[3] >= w[1]:
                return True
        return False

    def visit(h, depth):
        while h:
            try:
                t = _type(h)
                b = _bbox(h)
                if hits(b):
                    cl = vs.GetClass(h) or "None"
                    tn = type_name(t)
                    if only_syms and not (t == T_SYMBOL and vs.GetSymName(h) in only_syms):
                        pass
                    elif only_types and tn not in only_types:
                        pass
                    elif not any(sc in cl.lower() for sc in skip_classes):
                        rec = {
                            "uuid": get_uuid(h),
                            "t": tn,
                            "tn": t,
                            "c": cl,
                            "b": [round(v, 1) for v in b],
                            "d": depth,
                        }
                        if t == T_SYMBOL:
                            rec["sym"] = vs.GetSymName(h)
                            try:
                                rec["loc"] = [round(v, 1) for v in _nums(vs.GetSymLoc(h))[:2]]
                                rec["rot"] = round(float(vs.GetSymRot(h)), 2)
                            except Exception:
                                pass
                        elif t in (T_POLYGON, T_POLYLINE, T_WALL, T_SLAB, T_PARAMETRIC):
                            try:
                                n = int(vs.GetVertNum(h))
                                if 0 < n <= 400:
                                    pts = []
                                    for i in range(1, n + 1):
                                        v = _vertex(h, i)
                                        pts.append([round(v[0], 1), round(v[1], 1)])
                                    rec["pts"] = pts
                            except Exception as e:
                                rec["pts_err"] = str(e)[:60]
                        if t == T_WALL:
                            wt = _wall_thickness(h)
                            if wt is not None:
                                rec["thick"] = round(wt, 1)
                        total[0] += 1
                        if len(out) < max_items:
                            out.append(rec)
                if t == T_GROUP and depth < MAX_DEPTH:
                    visit(vs.FInGroup(h), depth + 1)
            except Exception:
                pass
            h = vs.NextObj(h)

    for lname in layers:
        lh = vs.GetLayerByName(str(lname))
        if lh:
            visit(vs.FInLayer(lh), 0)
    return {"found": total[0], "truncated": total[0] > len(out), "items": out}


@command("find_labels", mutating=False)
def cmd_find_labels(p):
    """Find text objects and room/area/space-classed objects on given layers (incl. inside groups)."""
    layers = p.get("layers") or ([CTX.orig_layer] if CTX.orig_layer else [])
    min_x = p.get("min_x")
    max_items = int(p.get("max_items", 800))
    out, count = [], [0]

    def visit(h, lname, depth):
        while h:
            try:
                t = _type(h)
                cl = vs.GetClass(h) or "None"
                cll = cl.lower()
                want = (t == T_TEXT) or ("area" in cll) or ("room" in cll) or ("space" in cll)
                if want:
                    b = _bbox(h)
                    c = [(b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0]
                    if min_x is None or c[0] >= float(min_x):
                        rec = {
                            "uuid": get_uuid(h),
                            "layer": lname,
                            "type": type_name(t),
                            "class": cl,
                            "centre": c,
                            "bbox": b,
                            "depth": depth,
                        }
                        if t == T_TEXT:
                            try:
                                rec["text"] = _nl(vs.GetText(h))
                            except Exception as e:
                                rec["text_error"] = str(e)
                        else:
                            rec["name"] = vs.GetName(h) or ""
                            if t == T_SYMBOL:
                                rec["symbol"] = vs.GetSymName(h)
                        count[0] += 1
                        if len(out) < max_items:
                            out.append(rec)
                if t == T_GROUP and depth < MAX_DEPTH:
                    visit(vs.FInGroup(h), lname, depth + 1)
            except Exception:
                pass
            h = vs.NextObj(h)

    for lname in layers:
        lh = vs.GetLayerByName(str(lname))
        if lh:
            visit(vs.FInLayer(lh), str(lname), 0)
    return {"found": count[0], "truncated": count[0] > len(out), "items": out}


@command("find_texts", mutating=False)
def cmd_find_texts(p):
    """Regex search across text objects on given layers (skipping reserved existing-situation layer)."""
    layers = p.get("layers") or ([CTX.orig_layer] if CTX.orig_layer else [])
    pats = [re.compile(str(x), re.I | re.S) for x in (p.get("patterns") or [".*"])]
    mx = int(p.get("max_items", 3000))
    top_only = bool(p.get("top_level_only", False))
    include_reserved = bool(p.get("include_reserved", False))
    out, total = [], [0]

    def visit(h, lname, depth):
        while h:
            try:
                t = _type(h)
                if t == T_TEXT:
                    tx = _nl(vs.GetText(h))
                    if any(r.search(tx) for r in pats):
                        total[0] += 1
                        if len(out) < mx:
                            b = _bbox(h)
                            out.append({
                                "uuid": get_uuid(h),
                                "layer": lname,
                                "class": vs.GetClass(h) or "None",
                                "text": tx,
                                "cx": (b[0] + b[2]) / 2.0,
                                "cy": (b[1] + b[3]) / 2.0,
                                "bbox": list(b),
                                "top": depth == 0,
                            })
                elif t == T_GROUP and depth < MAX_DEPTH and not top_only:
                    visit(vs.FInGroup(h), lname, depth + 1)
            except Exception:
                pass
            h = vs.NextObj(h)

    for lname in layers:
        if not include_reserved and is_reserved_layer(lname):
            continue
        lh = vs.GetLayerByName(str(lname))
        if lh:
            visit(vs.FInLayer(lh), str(lname), 0)
    return {"found": total[0], "truncated": total[0] > len(out), "items": out}


@command("count_symbols", mutating=False)
def cmd_count_symbols(p):
    """Count placed symbol instances across layers (and inside groups), grouped by symbol name."""
    only = set(p.get("layers") or [])
    by_name, scanned, skipped = {}, [0], [0]

    def visit(h, lname, depth):
        while h:
            scanned[0] += 1
            try:
                t = _type(h)
                if t == T_SYMBOL:
                    nm = vs.GetSymName(h) or "?"
                    e = by_name.setdefault(nm, {"count": 0, "layers": {}, "classes": {}})
                    e["count"] += 1
                    e["layers"][lname] = e["layers"].get(lname, 0) + 1
                    cl = vs.GetClass(h) or "None"
                    e["classes"][cl] = e["classes"].get(cl, 0) + 1
                elif t == T_GROUP and depth < MAX_DEPTH:
                    visit(vs.FInGroup(h), lname, depth + 1)
            except Exception:
                skipped[0] += 1
            h = vs.NextObj(h)

    layers_scanned = []
    for lh in _all_layers():
        lname = vs.GetLName(lh) or ""
        if not only or lname in only:
            layers_scanned.append(lname)
            visit(vs.FInLayer(lh), lname, 0)
    return {
        "total_instances": sum(e["count"] for e in by_name.values()),
        "by_name": by_name,
        "layers_scanned": layers_scanned,
        "objects_scanned": scanned[0],
        "skipped": skipped[0],
    }


@command("furniture_inventory", mutating=False)
def cmd_furniture_inventory(p):
    """Full furniture inventory by NL-SfB class prefixes with 3D dims, records, and space objects."""
    prefixes = p.get("class_prefixes") or ["79 ", "82 ", "89 ", "73 ", "82-1", "82-2", "81_", "83_", "86_"]
    only = set(p.get("layers") or [])
    items, other_syms, rec_sum, spaces = [], {}, {}, []

    def is_furn(cl):
        return any((cl or "").startswith(px) for px in prefixes)

    def info(h, lname, depth, parent):
        t = _type(h)
        cl = vs.GetClass(h) or "None"
        it = {
            "layer": lname,
            "class": cl,
            "type": type_name(t),
            "depth": depth,
            "parent": parent,
        }
        try:
            it["uuid"] = get_uuid(h)
        except Exception:
            pass
        it["name"] = vs.GetName(h) or ""
        try:
            it["bbox"] = [round(v, 1) for v in _bbox(h)]
        except Exception:
            pass
        if t == T_SYMBOL:
            it["symbol"] = vs.GetSymName(h)
            try:
                it["loc"] = [round(v, 1) for v in _nums(vs.GetSymLoc(h))[:2]]
                it["rot"] = round(float(vs.GetSymRot(h)), 2)
            except Exception:
                pass
            try:
                hh = _nums(vs.Get3DInfo(h))
                it["h_w_d_3d"] = [round(v, 1) for v in hh[:3]]
            except Exception:
                pass
        if t == T_GROUP:
            kids, kcls, c = 0, {}, vs.FInGroup(h)
            while c:
                kids += 1
                k = vs.GetClass(c) or "None"
                kcls[k] = kcls.get(k, 0) + 1
                c = vs.NextObj(c)
            it["children"] = kids
            it["child_classes"] = kcls
        it["records"] = _records(h)
        return it

    def visit(h, lname, depth, parent):
        while h:
            try:
                t = _type(h)
                cl = vs.GetClass(h) or "None"
                recs_n = 0
                try:
                    recs_n = int(vs.NumRecords(h))
                except Exception:
                    pass
                if recs_n:
                    r = _records(h)
                    for rn, f in r.items():
                        e = rec_sum.setdefault(
                            rn,
                            {"count": 0, "fields": list(f.keys()), "classes": {}, "sample": f},
                        )
                        e["count"] += 1
                        e["classes"][cl] = e["classes"].get(cl, 0) + 1
                        low = rn.lower()
                        if any(k in low for k in ("space", "room", "ruimte", "vertrek", "area")) and len(spaces) < 400:
                            sp = info(h, lname, depth, parent)
                            try:
                                n = int(vs.GetVertNum(h))
                                if 0 < n <= 200:
                                    sp["pts"] = [
                                        [round(_vertex(h, i)[0], 1), round(_vertex(h, i)[1], 1)]
                                        for i in range(1, n + 1)
                                    ]
                            except Exception:
                                pass
                            spaces.append(sp)
                if is_furn(cl) and t != T_LAYER:
                    items.append(info(h, lname, depth, parent))
                else:
                    if t == T_SYMBOL:
                        sn = vs.GetSymName(h) or "?"
                        k = "%s | %s" % (sn, cl)
                        other_syms[k] = other_syms.get(k, 0) + 1
                    if t == T_GROUP and depth < MAX_DEPTH:
                        visit(vs.FInGroup(h), lname, depth + 1, "group")
            except Exception:
                pass
            h = vs.NextObj(h)

    for lh in _all_layers():
        lname = vs.GetLName(lh) or ""
        if not only or lname in only:
            visit(vs.FInLayer(lh), lname, 0, "")
    return {
        "items": items,
        "item_count": len(items),
        "other_symbols": other_syms,
        "records_summary": rec_sum,
        "space_objects": spaces,
    }


@command("list_records", mutating=False)
def cmd_list_records(p):
    """List records attached to a specific object (uuid) or summarize all record formats in the document."""
    if p.get("uuid"):
        h = get_obj_by_uuid(p["uuid"])
        return {"uuid": str(p["uuid"]), "records": _records(h)}

    only_layers = set(p.get("layers") or [])
    formats = {}
    objects_with_records = 0

    def visit(h, lname, depth):
        nonlocal objects_with_records
        while h:
            try:
                t = _type(h)
                n = 0
                try:
                    n = int(vs.NumRecords(h))
                except Exception:
                    pass
                if n > 0:
                    objects_with_records += 1
                    cl = vs.GetClass(h) or "None"
                    r = _records(h)
                    for rn, fields in r.items():
                        e = formats.setdefault(
                            rn,
                            {"count": 0, "fields": list(fields.keys()), "layers": {}, "classes": {}, "sample": fields},
                        )
                        e["count"] += 1
                        e["layers"][lname] = e["layers"].get(lname, 0) + 1
                        e["classes"][cl] = e["classes"].get(cl, 0) + 1
                if t == T_GROUP and depth < MAX_DEPTH:
                    visit(vs.FInGroup(h), lname, depth + 1)
            except Exception:
                pass
            h = vs.NextObj(h)

    for lh in _all_layers():
        lname = vs.GetLName(lh) or ""
        if not only_layers or lname in only_layers:
            visit(vs.FInLayer(lh), lname, 0)
    return {
        "objects_with_records": objects_with_records,
        "record_format_count": len(formats),
        "record_formats": formats,
    }


# ---------------------------------------------------------------------------
# FF&E Schedule Extractor (Symbols, PIOs, Groups, and Drafted 2D FF&E)
# ---------------------------------------------------------------------------
_FFE_CLASS_PREFIXES = (
    "72 ", "72-", "72_", "73 ", "73-", "73_", "74 ", "74-", "74_",
    "79 ", "79-", "79_", "81 ", "81-", "81_", "82 ", "82-", "82_",
    "83 ", "83-", "83_", "86 ", "86-", "86_", "89 ", "89-", "89_",
)
_FFE_CLASS_KEYWORDS = (
    "ffe", "ff&e", "furniture", "meubilair", "millwork", "joinery", "maatwerk",
    "sanitary", "sanitair", "plumbing", "kitchen", "keuken", "appliance",
    "lighting", "verlichting", "luminaire", "fixture", "equipment",
    "seating", "rug", "carpet", "curtain", "blind", "shade", "plant", "planter",
    "signage", "artwork", "decor", "acousti",
)
_FFE_EXCLUDE_CLASS_SUBS = (
    "text & dim", "text&dim", "dimension", "annotation", "maatvoer", "tag", "label", "grid", "axis",
)
_FFE_EXCLUDE_SYM_SUBS = (
    "starting point", "laying direction", "north arrow", "scale bar",
    "section marker", "detail marker", "elevation marker", "grid bubble",
    "drawing label", "title block", "callout", "revision",
)
_FFE_EXCLUDE_PIOS = {
    "Space", "Data Tag", "Title Block Border", "Door", "Window", "Door CW", "Window CW",
    "Callout", "Drawing Label", "Drawing Label2", "North Arrow", "Scale Bar",
    "Reference Marker", "Section-Elevation Line", "Grid Line", "Elevation Benchmark",
    "Stair", "CW Stair", "Ramp", "Railing/Fence", "Column", "Structural Member",
    "Roof Face", "Slab", "Wall", "Hyperlink", "Stake Object", "Revision Cloud",
}


def _ffe_is_class_match(cl, custom_prefixes=None):
    low = (cl or "").strip().lower()
    if not low or low == "none":
        return False
    if any(ex in low for ex in _FFE_EXCLUDE_CLASS_SUBS):
        return False
    if custom_prefixes:
        return any(low.startswith(px.lower()) for px in custom_prefixes)
    if low.startswith(_FFE_CLASS_PREFIXES):
        return True
    if low.startswith(("90 ", "90-", "90_")) and ("plant" in low or "tree" in low or "green" in low):
        return True
    return any(k in low for k in _FFE_CLASS_KEYWORDS)


def _ffe_category(cl, sym_name, pio_name):
    txt = ("%s %s %s" % (cl or "", sym_name or "", pio_name or "")).lower()
    if any(k in txt for k in ("rug", "carpet", "tapijt", "mat")):
        return "Rugs & Soft Furnishings"
    if any(k in txt for k in ("shade", "blind", "curtain", "gordijn", "drape")):
        return "Window Treatments"
    if any(k in txt for k in ("plant", "tree", "planter", "green", "groen")):
        return "Planters & Greenery"
    if any(k in txt for k in ("74 ", "74-", "sanitary", "sanitair", "plumbing", "wc", "toilet", "basin", "sink", "shower", "bath", "faucet", "tap")):
        return "Sanitary & Plumbing"
    if any(k in txt for k in ("73 ", "73-", "kitchen", "keuken", "appliance", "fridge", "oven", "dishwasher", "coffee", "minibar", "mini bar")):
        return "Kitchen & Appliances"
    if any(k in txt for k in ("light", "lamp", "luminaire", "pendant", "sconce", "chandelier", "verlichting", "spot")):
        return "Lighting"
    if any(k in txt for k in ("72 ", "72-", "millwork", "joinery", "cabinet", "wardrobe", "credenza", "counter", "bar", "banquette", "maatwerk", "luggage")):
        return "Millwork & Joinery"
    if any(k in txt for k in ("83 ", "86 ", "89 ", "tv", "screen", "monitor", "audio", "speaker", "equipment", "printer", "av")):
        return "Equipment & AV"
    if any(k in txt for k in ("82 ", "82-", "81 ", "79 ", "furniture", "meubilair", "chair", "table", "desk", "sofa", "bed", "stool", "bench", "seating", "lounge")):
        return "Loose Furniture"
    return "Other FF&E"


def _ffe_extract_rec_meta(recs, cl=""):
    """Extract normalized FF&E fields (including SKU, lead time, phase, finish code) from attached records."""
    meta = {
        "code": "",
        "sku": "",
        "description": "",
        "manufacturer": "",
        "model": "",
        "finish": "",
        "finish_code": "",
        "supplier": "",
        "lead_time": "",
        "phase": "",
        "unit_cost": None,
        "notes": "",
        "has_record": bool(recs),
    }

    flat = {}
    for _rn, fields in (recs or {}).items():
        if not isinstance(fields, dict):
            continue
        for k, v in fields.items():
            sv = str(v or "").strip()
            if sv and sv.lower() not in ("none", "n/a", "0", "0.0", "false"):
                lk = re.sub(r"[\s_\-]+", "", str(k).lower())
                if lk not in flat:
                    flat[lk] = sv

    def _pick(keys):
        for k in keys:
            if k in flat:
                return flat[k]
        for fk, fv in flat.items():
            for k in keys:
                if k in fk:
                    return fv
        return ""

    if flat:
        meta["code"] = _pick(("ffecode", "itemcode", "mark", "code", "id", "tag", "nummer", "articlecode"))
        meta["sku"] = _pick(("sku", "artnr", "articlenumber", "catalognumber", "catalog", "partnumber"))
        meta["description"] = _pick(("description", "omschrijving", "itemname", "productname", "name", "type"))
        meta["manufacturer"] = _pick(("manufacturer", "brand", "merk", "fabrikant", "maker"))
        meta["model"] = _pick(("model", "modelnumber", "product", "series"))
        meta["finish"] = _pick(("finish", "material", "materiaal", "color", "colour", "kleur", "fabric", "upholstery"))
        meta["finish_code"] = _pick(("finishcode", "materialcode", "fincode", "matcode", "specno", "speccode"))
        meta["supplier"] = _pick(("supplier", "vendor", "leverancier", "dealer"))
        meta["lead_time"] = _pick(("leadtime", "levertijd", "deliverytime", "delivery"))
        meta["phase"] = _pick(("phase", "status", "fase", "procurementstatus", "orderstatus"))
        meta["notes"] = _pick(("notes", "note", "comment", "remarks", "opmerking"))

        raw_cost = _pick(("unitcost", "unitprice", "price", "cost", "prijs", "stuksprijs"))
        if raw_cost:
            m = re.search(r"([0-9]+(?:[.,][0-9]+)?)", raw_cost.replace(" ", ""))
            if m:
                try:
                    meta["unit_cost"] = round(float(m.group(1).replace(",", ".")), 2)
                except Exception:
                    pass

    # Infer Phase/Status from class name if not explicitly set in a record
    if not meta["phase"] and cl:
        low_cl = cl.lower()
        if any(k in low_cl for k in ("demolish", "sloop", "remove")):
            meta["phase"] = "Demolish"
        elif any(k in low_cl for k in ("existing", "bestaand", "reuse", "hergebruik")):
            meta["phase"] = "Existing"
        elif any(k in low_cl for k in ("new", "proposed", "nieuw")):
            meta["phase"] = "Proposed"
    return meta


def _ffe_collect_spaces():
    """Collect Space PIOs sorted smallest-area-first so nested rooms beat enclosing envelopes."""
    spaces = []
    for lh in _all_layers():
        try:
            if int(vs.GetObjectVariableInt(lh, 154)) == 2:
                continue
        except Exception:
            continue
        h = vs.FInLayer(lh)
        while h:
            if _type(h) == T_PARAMETRIC:
                try:
                    nr = int(vs.NumRecords(h))
                    is_sp = False
                    for ri in range(1, nr + 1):
                        if vs.GetName(vs.GetRecord(h, ri)) == "Space":
                            is_sp = True
                            break
                    if is_sp:
                        b = _bbox(h)
                        area = max(1.0, abs(b[2] - b[0]) * abs(b[3] - b[1]))
                        rnum = str(vs.GetRField(h, "Space", "Number") or "").strip()
                        rname = str(vs.GetRField(h, "Space", "Name") or "").strip()
                        lbl = ("%s %s" % (rnum, rname)).strip() or "Unnamed Space"
                        spaces.append({"label": lbl, "number": rnum, "name": rname, "bbox": b, "area": area})
                except Exception:
                    pass
            h = vs.NextObj(h)
    spaces.sort(key=lambda s: s["area"])
    return spaces


def _ffe_find_room(cx, cy, spaces):
    for sp in spaces:
        b = sp["bbox"]
        if b[0] <= cx <= b[2] and b[1] <= cy <= b[3]:
            return sp["label"]
    return "Unassigned"


def _vp_unmap_pt(ax, ay, xf):
    """Inverse of _vp_map_pt: map viewport annotation-space (ax, ay) back to model-space (mx, my)."""
    ax, ay = float(ax), float(ay)
    if xf is None or xf.get("is_identity"):
        return (ax, ay)
    rx = ax - xf["dx"]
    ry = ay - xf["dy"]
    if xf.get("has_rot"):
        return (
            rx * xf["ca"] + ry * xf["sa"],
            -rx * xf["sa"] + ry * xf["ca"],
        )
    return (rx, ry)


def _ffe_extract_tag_text(h):
    """Extract displayed text/code from a Vectorworks Data Tag, Callout, or Text annotation."""
    t = _type(h)
    if t == T_TEXT:
        try:
            return str(vs.GetText(h) or "").strip()
        except Exception:
            return ""
    texts = []
    # 1. Inspect inner text objects inside Data Tag / Callout PIO group
    try:
        c = vs.FInGroup(h)
        steps = 0
        while c and steps < 40:
            steps += 1
            ct = _type(c)
            if ct == T_TEXT:
                s = str(vs.GetText(c) or "").strip()
                if s and s not in texts:
                    texts.append(s)
            elif ct == T_GROUP:
                sub = vs.FInGroup(c)
                sub_n = 0
                while sub and sub_n < 20:
                    sub_n += 1
                    if _type(sub) == T_TEXT:
                        s = str(vs.GetText(sub) or "").strip()
                        if s and s not in texts:
                            texts.append(s)
                    sub = vs.NextObj(sub)
            c = vs.NextObj(c)
    except Exception:
        pass
    if texts:
        return " ".join(texts)[:48].strip()
    # 2. Fallback to Callout / Data Tag record fields
    try:
        recs = _records(h)
        for _rn, fields in recs.items():
            if not isinstance(fields, dict):
                continue
            for fk in ("Text", "Tag Text", "Label", "ID", "Mark", "Code", "Keynote Text", "Note"):
                v = str(fields.get(fk) or "").strip()
                if v and len(v) <= 48:
                    return v
    except Exception:
        pass
    return ""


def _looks_like_ffe_code(txt):
    s = str(txt or "").strip()
    if not s or len(s) > 20:
        return False
    return bool(re.match(r"^[A-Za-z]{1,5}(?:[\-._][A-Za-z]{1,4})?[\-._\s]?\d{1,4}[A-Za-z]?$", s))


def _vp_layer_vis(vp_h, dl_h):
    """Return integer visibility code from vs.GetVPLayerVisibility (handles tuple or int)."""
    try:
        rv = vs.GetVPLayerVisibility(vp_h, dl_h)
        if isinstance(rv, (tuple, list)):
            return int(rv[1]) if len(rv) > 1 else -1
        return int(rv)
    except Exception:
        return -1


def _sheet_title(slh):
    """Return a Sheet Layer's title (ObjectVariable 159), or ''."""
    try:
        return str(vs.GetObjectVariableString(slh, 159) or "").strip()
    except Exception:
        return ""


def _sheet_page_rect(slh):
    """Return (x1, y1, x2, y2) page bounds of a Sheet Layer from its Title Block Border."""
    h = vs.FInLayer(slh)
    while h:
        if _type(h) == T_PARAMETRIC:
            try:
                nr = int(vs.NumRecords(h))
                for ri in range(1, nr + 1):
                    if (vs.GetName(vs.GetRecord(h, ri)) or "") == "Title Block Border":
                        b = _bbox(h)
                        if (b[2] - b[0]) > 100.0 and (b[3] - b[1]) > 100.0:
                            return b
            except Exception:
                pass
        h = vs.NextObj(h)
    return (-430.0, -305.0, 430.0, 305.0)


def _bbox_on_page(bb, pr, margin=20.0):
    """Return True if object bbox center lies inside page rect or >=40% of its area overlaps."""
    cx = (bb[0] + bb[2]) * 0.5
    cy = (bb[1] + bb[3]) * 0.5
    if (pr[0] - margin) <= cx <= (pr[2] + margin) and (pr[1] - margin) <= cy <= (pr[3] + margin):
        return True
    ox = max(0.0, min(bb[2], pr[2]) - max(bb[0], pr[0]))
    oy = max(0.0, min(bb[3], pr[3]) - max(bb[1], pr[1]))
    area = max(1.0, (bb[2] - bb[0]) * (bb[3] - bb[1]))
    return (ox * oy) / area >= 0.40


def _parse_material_legend(txt):
    """Parse tab/space-aligned material legends ('Metal\\tGunmetal\\tF01\\r...') into {code: desc}."""
    res = {}
    for line in re.split(r"[\r\n]+", txt or ""):
        parts = [p.strip() for p in re.split(r"\t+|\s{2,}", line.strip()) if p.strip()]
        if len(parts) < 2:
            continue
        code = ""
        desc_parts = []
        for p in parts:
            if not code and re.match(r"^(?:FF?|MT|MAT)[\-_]?\d{1,3}[A-Za-z]?$", p):
                code = p.upper()
            else:
                desc_parts.append(p)
        if code and desc_parts:
            res[code] = " ".join(desc_parts)
    return res


_FLOOR_PLAN_SHEET_KW = (
    "floor plan", "ff&e plan", "ffe plan", "furniture plan", "layout plan",
    "ground floor", "first floor", "second floor", "level 0", "level 1", "level 2",
    "overall plan", "general arrangement", "ga plan", "reflected ceiling", "rcp",
    "finish plan", "demolition", "existing plan", "key plan", "site plan",
)
_SPEC_VIEW_SUFFIX_RE = re.compile(
    r"^\s*([A-Za-z]{1,4}(?:\.[A-Za-z]{1,4})?\.?\d{1,3}[A-Za-z]?)\s*(?:[-–—:]\s*(.+))?$"
)
_VIEW_ONLY_WORDS = (
    "plan", "elevation", "elevations", "section", "sections", "detail", "details",
    "plan & elevation", "elevation & section", "plan & section", "isometric", "3d",
)
_SPEC_BOILER_PREFIXES = (
    "principle drawing", "not for tender", "not for construction",
    "all materials to be cross-checked", "all dimensions in mm",
    "scale ", "scale:", "no scale", "materials", "plan", "section ",
    "elevation ", "side elevation", "isometric view", "exploded isometric",
    "kit of parts", "kit logic", "dt0", "part ", "bar elevation",
    "image reference", "2-module configurations",
)


def _normalize_spec_code(code):
    """Normalize 'MW01' -> 'MW.01' when matching multi-view millwork codes, leaving dotted codes intact."""
    c = str(code or "").strip().upper()
    m = re.match(r"^([A-Z]{2,3})(\d{2,3}[A-Z]?)$", c)
    if m:
        return "%s.%s" % (m.group(1), m.group(2))
    return c


def _is_spec_sheet_title(stitle, sname=""):
    """True when a Sheet Layer title represents an FF&E/millwork item specification sheet."""
    t = (stitle or sname or "").strip()
    if not t:
        return False
    low = t.lower()
    if any(k in low for k in _FLOOR_PLAN_SHEET_KW):
        return False
    # Multi-item slash title like 'W.S.01 / W.G.01 / W.R.01'
    if "/" in t:
        parts = [p.strip() for p in t.split("/") if p.strip()]
        if len(parts) >= 2 and all(re.match(r"^[A-Za-z]{1,4}(?:\.[A-Za-z]{1,4})?\.?\d{1,3}[A-Za-z]?$", p) for p in parts):
            return True
    return bool(_SPEC_VIEW_SUFFIX_RE.match(t))


def _spec_category_from_code_name(code, name):
    txt = ("%s %s" % (code or "", name or "")).lower()
    if any(k in txt for k in ("seating", "upholstr", "bolster", "back rest", "chair", "sofa", "stool", "bench", "end table", "corner table", "table", "desk")) and "reception desk" not in txt:
        return "Loose Furniture"
    if re.match(r"^m\.(s|br|e|ct)\.", (code or "").lower()):
        return "Loose Furniture"
    if any(k in txt for k in ("light", "lamp", "pendant", "luminaire")):
        return "Lighting"
    if any(k in txt for k in ("rug", "carpet", "curtain", "blind")):
        return "Rugs & Soft Furnishings"
    return "Millwork & Joinery"


def _extract_dims_from_notes_and_vp_dims(notes, vp_dim_entries):
    """Extract W × D × H mm string from explicit callout/text notes or real VW Dimension objects."""
    # 1. Explicit 'Module Size:' / 'Overall W ... x D ... x H ...' note
    for note in notes:
        m = re.search(
            r"(?:Module\s*Size|Overall)\s*:?\s*(?:W\s*)?(\d+(?:\.\d+)?)\s*[x×]\s*(?:D\s*)?(\d+(?:\.\d+)?)(?:\s*[x×]\s*(?:H\s*)?(\d+(?:\.\d+)?))?\s*(?:mm)?",
            note,
            re.I,
        )
        if m:
            nums = [int(round(float(m.group(1)))), int(round(float(m.group(2))))]
            if m.group(3):
                nums.append(int(round(float(m.group(3)))))
            w = nums[0]
            d = nums[1]
            h = nums[2] if len(nums) > 2 else None
            return (" × ".join(str(n) for n in nums) + " mm"), w, d, h
    # 2. Multi-portal / named dimension callouts ('Portal 1: H2800 x W4800mm')
    portals = []
    for note in notes:
        for mp in re.finditer(r"(Portal\s*\d+\s*:\s*H\s*\d+\s*[x×]\s*W\s*\d+\s*mm)", note, re.I):
            val = re.sub(r"\s+", " ", mp.group(1)).strip()
            if val not in portals:
                portals.append(val)
    if portals:
        return "; ".join(sorted(portals)), None, None, None
    # 3. Fallback: real Dimension objects (vs.GetDimText) from on-page Viewport Annotations
    h_vals = []
    v_vals = []
    for dt, orient in vp_dim_entries:
        s = str(dt or "").strip()
        if not s or "°" in s or "rad" in s.lower():
            continue
        m = re.search(r"(\d+(?:[.,]\d+)?)", s)
        if not m:
            continue
        try:
            v = int(round(float(m.group(1).replace(",", "."))))
        except Exception:
            continue
        if v < 150 or v > 25000:
            continue
        if orient == "H":
            h_vals.append(v)
        else:
            v_vals.append(v)
    if h_vals or v_vals:
        w = max(h_vals) if h_vals else None
        h = max(v_vals) if v_vals else None
        # Detect a distinct secondary horizontal dimension (e.g. side elevation / plan depth)
        d = None
        if w and len(h_vals) >= 2:
            sec = [v for v in h_vals if int(w * 0.22) <= v <= int(w * 0.88)]
            if sec:
                # Prefer a value that appears more than once (consistent across views), else max secondary
                counts = {}
                for v in sec:
                    counts[v] = counts.get(v, 0) + 1
                best_sec = sorted(counts.items(), key=lambda kv: (-kv[1], -kv[0]))[0][0]
                d = best_sec
        if w and d and h:
            return "%d × %d × %d mm" % (w, d, h), w, d, h
        if w and h:
            return "%d × %d mm" % (w, h), w, None, h
        if w:
            return "W %d mm" % w, w, None, None
        if h:
            return "H %d mm" % h, None, None, h
    return "", None, None, None


def _is_2d_view_symbol(sym_name):
    """True for 2D orthographic view block symbols like 'M.S.02_ELEVATION_A', 'M.BR.01_PLAN'."""
    low = (sym_name or "").lower()
    return bool(re.search(r"(_elevation|_section|_plan|_iso|elevation_[a-z]|section_[a-z]|_2a\b|_a\d\b)", low))


_DDOCK_FFE_REC = "DDOCK_FFE_Data"
_DDOCK_FFE_FIELDS = (
    ("Code", 4),
    ("Item Name", 4),
    ("Finish", 4),
    ("Tags", 4),
    ("Qty", 1),
    ("Placement Location", 4),
    ("Unit Cost", 4),
    ("Notes", 4),
)


def _ensure_ddock_ffe_record():
    """Ensure the studio FF&E Record Format exists in the active VW document."""
    try:
        if not vs.GetObject(_DDOCK_FFE_REC):
            for fname, ftype in _DDOCK_FFE_FIELDS:
                vs.NewField(_DDOCK_FFE_REC, fname, "", ftype, 0)
    except Exception:
        pass


def _read_ddock_ffe_record(h):
    """Read DDOCK_FFE_Data fields from a handle if attached, else {}."""
    out = {}
    if not h:
        return out
    try:
        nr = int(vs.NumRecords(h))
        for ri in range(1, nr + 1):
            if (vs.GetName(vs.GetRecord(h, ri)) or "") == _DDOCK_FFE_REC:
                for fname, _ft in _DDOCK_FFE_FIELDS:
                    v = str(vs.GetRField(h, _DDOCK_FFE_REC, fname) or "").strip()
                    if v:
                        out[fname] = v
                break
    except Exception:
        pass
    return out


def _collect_spec_sheet_items(target_sheets, all_sheet_handles):
    """Extract structured FF&E item records directly from Spec Sheet Layers (on-page only)."""
    # Build global material legend dictionary across all sheet layers so every sheet resolves finish codes
    global_mat = {}
    for slh, _sn in all_sheet_handles:
        pr = _sheet_page_rect(slh)
        h = vs.FInLayer(slh)
        while h:
            if _type(h) == T_TEXT:
                try:
                    bb = _bbox(h)
                    if _bbox_on_page(bb, pr):
                        m = _parse_material_legend(str(vs.GetText(h) or ""))
                        if len(m) >= 3:
                            global_mat.update(m)
                except Exception:
                    pass
            h = vs.NextObj(h)

    spec_rows = []
    # Keep track of multi-view sheets for merging (only when sheet title has an explicit view suffix like '- Plan', '- Elevation', '- Details')
    merged_by_code = {}

    def _sheet_sort_key(item):
        sn = item[1]
        return (int(sn) if sn.isdigit() else 9999, sn)

    for slh, sname in sorted(target_sheets, key=_sheet_sort_key):
        stitle = _sheet_title(slh)
        pr = _sheet_page_rect(slh)
        local_mat = dict(global_mat)
        on_txts = []
        on_bmps = []   # (area, uuid, bb)
        on_vps = []    # (vp_name, uuid, bb, callouts, dim_entries)
        saved_rec = {}

        h = vs.FInLayer(slh)
        while h:
            try:
                t = _type(h)
                rec_here = _read_ddock_ffe_record(h)
                if rec_here:
                    saved_rec.update(rec_here)
                bb = _bbox(h)
                if _bbox_on_page(bb, pr):
                    if t == T_TEXT:
                        tx = str(vs.GetText(h) or "").strip()
                        if tx:
                            m = _parse_material_legend(tx)
                            if len(m) >= 3:
                                local_mat.update(m)
                            else:
                                on_txts.append((tx, bb))
                    elif t == 14:  # Bitmap / Image
                        w = abs(bb[2] - bb[0])
                        ht = abs(bb[3] - bb[1])
                        if not (w < 60.0 and ht < 30.0):
                            on_bmps.append((w * ht, get_uuid(h), bb))
                    elif t == T_VIEWPORT:
                        vp_callouts = []
                        vp_dims = []
                        ag = vs.GetVPGroup(h, VP_ANNOTATION)
                        ah = vs.FInGroup(ag) if ag else None
                        an_n = 0
                        while ah and an_n < 2000:
                            an_n += 1
                            at = _type(ah)
                            if at == T_TEXT:
                                s = str(vs.GetText(ah) or "").strip()
                                if s:
                                    vp_callouts.append(s)
                            elif at == T_DIM:
                                try:
                                    db = _bbox(ah)
                                    dx = abs(db[2] - db[0])
                                    dy = abs(db[3] - db[1])
                                    dt = str(vs.GetDimText(ah) or "").strip()
                                    if dt:
                                        vp_dims.append((dt, "H" if dx >= dy else "V"))
                                except Exception:
                                    pass
                            elif at == T_PARAMETRIC:
                                try:
                                    rn = str(vs.GetName(vs.GetRecord(ah, 1)) or "") if int(vs.NumRecords(ah)) > 0 else ""
                                    if rn in ("Callout", "Data Tag"):
                                        subs = []
                                        c = vs.FInGroup(ah)
                                        c_n = 0
                                        while c and c_n < 30:
                                            c_n += 1
                                            if _type(c) == T_TEXT:
                                                stx = str(vs.GetText(c) or "").strip()
                                                if stx:
                                                    subs.append(stx)
                                            c = vs.NextObj(c)
                                        if subs:
                                            vp_callouts.append(" ".join(subs))
                                        elif rn == "Callout":
                                            ct = str(vs.GetRField(ah, "Callout", "Text") or "").strip()
                                            if ct:
                                                vp_callouts.append(ct)
                                except Exception:
                                    pass
                            ah = vs.NextObj(ah)
                        on_vps.append((vs.GetName(h) or "", get_uuid(h), bb, vp_callouts, vp_dims))
            except Exception:
                pass
            h = vs.NextObj(h)

        on_bmps.sort(key=lambda x: -x[0])
        on_vps_sorted = sorted(on_vps, key=lambda x: -((x[2][2] - x[2][0]) * (x[2][3] - x[2][1])))

        # Case 1: Multi-item slash sheet (e.g. 'W.S.01 / W.G.01 / W.R.01')
        if "/" in stitle:
            sub_codes = [p.strip() for p in stitle.split("/") if p.strip()]
            if len(sub_codes) >= 2 and all(re.match(r"^[A-Za-z]{1,4}(?:\.[A-Za-z]{1,4})?\.?\d{1,3}[A-Za-z]?$", p) for p in sub_codes):
                for sc in sub_codes:
                    # Match viewport and label belonging to this sub-code
                    match_vp = None
                    for vp in on_vps:
                        if sc.lower() in vp[0].lower():
                            match_vp = vp
                            break
                    match_name = ""
                    for tx, _bb in on_txts:
                        clean = re.sub(r"[\r\n]+", " ", tx).strip()
                        if sc.lower() in clean.lower() and clean.upper() != stitle.upper() and len(clean) <= 100:
                            match_name = clean
                            break
                    vp_notes = list(match_vp[3]) if match_vp else []
                    vp_dims = list(match_vp[4]) if match_vp else []
                    dims_str, w_mm, d_mm, h_mm = _extract_dims_from_notes_and_vp_dims(vp_notes, vp_dims)
                    snap_uid = match_vp[1] if match_vp else (on_bmps[0][1] if on_bmps else (on_vps_sorted[0][1] if on_vps_sorted else get_uuid(slh)))
                    spec_rows.append({
                        "code": sc,
                        "item_name": match_name,
                        "category": _spec_category_from_code_name(sc, match_name),
                        "sheet_nums": [sname],
                        "layer": "Sheet %s" % sname,
                        "dimensions": dims_str,
                        "width_mm": w_mm,
                        "depth_mm": d_mm,
                        "height_mm": h_mm,
                        "tags": [],
                        "finishes_map": {},
                        "snap_uuids": [snap_uid] if snap_uid else [],
                        "mergeable": False,
                    })
                continue

        # Case 2: Standard single-item spec sheet (or multi-view sheet like 'MW.01 - Elevation')
        m_title = _SPEC_VIEW_SUFFIX_RE.match(stitle or sname)
        raw_code = m_title.group(1).strip() if m_title else (stitle or sname)
        title_suffix = (m_title.group(2) or "").strip() if m_title else ""
        is_view_sheet = bool(title_suffix) and (title_suffix.lower() in _VIEW_ONLY_WORDS)
        code = _normalize_spec_code(raw_code) if is_view_sheet or re.match(r"^MW\d{2}$", raw_code, re.I) else raw_code

        # Extract descriptive item name from on-page text (or non-view title suffix)
        item_name = ""
        if title_suffix and not is_view_sheet:
            item_name = title_suffix
        for tx, _bb in on_txts:
            clean = re.sub(r"[\r\n]+", " ", tx).strip()
            clean = re.sub(r"\s{2,}", " ", clean)
            low = clean.lower()
            if len(clean) < 5 or clean.upper() == (stitle or "").upper() or clean.upper() == raw_code.upper():
                continue
            if any(low.startswith(bp) for bp in _SPEC_BOILER_PREFIXES):
                continue
            if re.match(r"^[A-Za-z]{1,4}(?:\.[A-Za-z]{1,4})?\.?\d{1,3}[A-Za-z]?$", clean):
                continue
            if re.match(r"^overall\s+", low) or re.match(r"^\d+x\s+", low):
                continue
            if len(clean) <= 120 and len(clean) > len(item_name):
                item_name = clean

        all_notes = [re.sub(r"[\r\n]+", " ", tx) for tx, _ in on_txts]
        all_vp_dims = []
        for vp in on_vps:
            all_notes.extend([re.sub(r"[\r\n]+", " ", c) for c in vp[3]])
            all_vp_dims.extend(vp[4])

        dims_str, w_mm, d_mm, h_mm = _extract_dims_from_notes_and_vp_dims(all_notes, all_vp_dims)

        # Harvest real finish / detail tags from on-page callouts & texts
        tags = []
        finishes_map = {}
        for note in all_notes:
            for fm in re.findall(r"\b(FF?\d{2}|MT-\d{2}|DT\d{2})\b", note):
                fu = fm.upper()
                if fu in ("F00", "FF00"):
                    continue
                if fu not in tags:
                    tags.append(fu)
                if fu in local_mat and fu not in finishes_map:
                    finishes_map[fu] = local_mat[fu]

        snap_uuids = []
        if on_bmps:
            snap_uuids.append(on_bmps[0][1])
        if on_vps_sorted:
            if on_vps_sorted[0][1] not in snap_uuids:
                snap_uuids.append(on_vps_sorted[0][1])
        if not snap_uuids:
            snap_uuids.append(get_uuid(slh))

        # Merge multi-view sheets of the same base code (e.g. 'MW01 - Plan' + 'MW.01 - Elevation' + 'MW.01 - Details')
        if is_view_sheet and code in merged_by_code:
            prev = merged_by_code[code]
            if sname not in prev["sheet_nums"]:
                prev["sheet_nums"].append(sname)
            prev["layer"] = "Sheets %s" % ", ".join(prev["sheet_nums"])
            if item_name and not prev["item_name"]:
                prev["item_name"] = item_name
                prev["category"] = _spec_category_from_code_name(code, item_name)
            if dims_str and not prev["dimensions"]:
                prev["dimensions"] = dims_str
                prev["width_mm"] = w_mm
                prev["depth_mm"] = d_mm
                prev["height_mm"] = h_mm
            for tg in tags:
                if tg not in prev["tags"]:
                    prev["tags"].append(tg)
            prev["finishes_map"].update(finishes_map)
            for su in snap_uuids:
                if su not in prev["snap_uuids"]:
                    prev["snap_uuids"].append(su)
        else:
            row = {
                "code": saved_rec.get("Code") or code,
                "item_name": saved_rec.get("Item Name") or item_name,
                "category": _spec_category_from_code_name(saved_rec.get("Code") or code, saved_rec.get("Item Name") or item_name),
                "sheet_nums": [sname],
                "layer": "Sheet %s" % sname,
                "dimensions": dims_str,
                "width_mm": w_mm,
                "depth_mm": d_mm,
                "height_mm": h_mm,
                "tags": tags,
                "finishes_map": finishes_map,
                "saved_rec": saved_rec,
                "snap_uuids": snap_uuids,
                "mergeable": is_view_sheet,
            }
            spec_rows.append(row)
            if is_view_sheet:
                merged_by_code[code] = row

    return spec_rows


@command("ffe_schedule", mutating=False)
def cmd_ffe_schedule(p):
    """Extract a complete FF&E schedule from Sheet Layer(s) or Design Layers with tags, finishes, dims & room mapping.

    Missing fields not present in the VW file are left empty ('', None) so users can fill them manually.
    """
    only_layers = set(str(x) for x in (p.get("layers") or []) if str(x).strip())
    sheet_layer_req = str(p.get("sheet_layer") or "").strip()
    include_2d = bool(p.get("include_2d_geometry", True))
    include_existing = bool(p.get("include_existing", False))
    auto_gen_codes = bool(p.get("auto_generate_codes", False))
    custom_prefixes = [str(x) for x in (p.get("class_prefixes") or []) if str(x).strip()] or None
    min_dim_mm = max(20.0, float(p.get("min_size_mm", 120.0)))
    mmf = doc_to_mm(1.0) or 1.0  # mm per document unit: sizes are reported in mm in any drawing

    spaces = _ffe_collect_spaces()
    raw_items = []
    layers_scanned = []
    sheet_layers_available = []
    sheet_layer_choices = []
    design_layer_handles = []
    sheet_layer_handles = []

    for lh in _all_layers():
        lname = vs.GetLName(lh) or ""
        is_sheet = False
        try:
            is_sheet = int(vs.GetObjectVariableInt(lh, 154)) == 2
        except Exception:
            pass
        if is_sheet:
            st = _sheet_title(lh)
            sheet_layers_available.append(lname)
            sheet_layer_choices.append({
                "name": lname,
                "title": st,
                "label": ("%s — %s" % (lname, st)) if st and st != lname else lname,
            })
            sheet_layer_handles.append((lh, lname))
        else:
            design_layer_handles.append((lh, lname))

    sheet_layer_choices.sort(key=lambda c: (int(c["name"]) if c["name"].isdigit() else 9999, c["name"]))
    sheet_layers_available = [c["name"] for c in sheet_layer_choices]

    # Partition requested Sheet Layers into Spec Sheets (FF&E item sheets) vs Plan Sheets (floor plan viewports)
    sheet_model_tags = []   # (model_x, model_y, tag_text, sheet_name)
    sheet_visible_design_layers = set()
    vp_crop_boxes_model = []  # optional model-space crop bboxes from sheet viewports
    direct_sheet_layers_to_scan = []
    spec_target_sheets = []
    plan_target_sheets = []

    if sheet_layer_req:
        target_sheets = [
            (lh, nm) for (lh, nm) in sheet_layer_handles
            if sheet_layer_req == "__all_sheets__" or nm == sheet_layer_req
        ]
        for slh, sname in target_sheets:
            st = _sheet_title(slh)
            if _is_spec_sheet_title(st, sname):
                spec_target_sheets.append((slh, sname))
            else:
                plan_target_sheets.append((slh, sname))

        # 1. Extract FF&E items directly from Spec Sheet Layers (on-page only — zero raw CAD part explosion)
        if spec_target_sheets:
            spec_items = _collect_spec_sheet_items(spec_target_sheets, sheet_layer_handles)
            for _slh, sname in spec_target_sheets:
                if sname not in layers_scanned:
                    layers_scanned.append(sname)
            for si in spec_items:
                srec = si.get("saved_rec") or {}
                fin_list = ["%s (%s)" % (k, v) for k, v in si["finishes_map"].items()]
                finish_str = srec.get("Finish") or "; ".join(fin_list)
                tags_list = [x.strip() for x in srec["Tags"].split(",") if x.strip()] if srec.get("Tags") else list(si["tags"])
                uc_val = None
                if srec.get("Unit Cost"):
                    try:
                        uc_val = round(float(str(srec["Unit Cost"]).replace(",", ".")), 2)
                    except Exception:
                        uc_val = None
                qty_override = 1
                if srec.get("Qty"):
                    try:
                        qty_override = max(1, int(round(float(str(srec["Qty"]).replace(",", ".")))))
                    except Exception:
                        qty_override = 1
                raw_items.append({
                    "uuid": si["snap_uuids"][0] if si["snap_uuids"] else "",
                    "extra_uuids": si["snap_uuids"],
                    "sheet_nums": list(si.get("sheet_nums") or []),
                    "qty_override": qty_override,
                    "source_kind": "sheet_layer",
                    "item_name": si["item_name"],
                    "symbol": "",
                    "category": si["category"],
                    "layer": si["layer"],
                    "class": "Sheet Layer",
                    "room": srec.get("Placement Location") or "",
                    "placement_location": srec.get("Placement Location") or "",
                    "tags": tags_list,
                    "dimensions": si["dimensions"],
                    "width_mm": si["width_mm"],
                    "depth_mm": si["depth_mm"],
                    "height_mm": si["height_mm"],
                    "x": 0.0,
                    "y": 0.0,
                    "rot": 0.0,
                    "code": si["code"],
                    "sku": "",
                    "description": "",
                    "manufacturer": "",
                    "model": "",
                    "finish": finish_str,
                    "finish_code": ", ".join(si["finishes_map"].keys()),
                    "supplier": "",
                    "lead_time": "",
                    "phase": "",
                    "unit_cost": uc_val,
                    "notes": srec.get("Notes") or "",
                    "has_record": bool(si["tags"] or si["finishes_map"] or srec),
                })

        # 2. For Floor-Plan Sheet Layers, harvest on-page Viewport Annotations & visible Design Layers
        for slh, sname in plan_target_sheets:
            direct_sheet_layers_to_scan.append((slh, sname))
            pr = _sheet_page_rect(slh)
            h = vs.FInLayer(slh)
            while h:
                try:
                    t = _type(h)
                    if t == T_VIEWPORT and _bbox_on_page(_bbox(h), pr):
                        xf = _vp_annot_transform(h)
                        for dlh, dname in design_layer_handles:
                            if not include_existing and is_reserved_layer(dname):
                                continue
                            if _vp_layer_vis(h, dlh) == 0:
                                sheet_visible_design_layers.add(dname)
                        try:
                            crop_h = vs.GetVPCropObject(h)
                            if crop_h:
                                cb = _bbox(crop_h)
                                p1 = _vp_unmap_pt(cb[0], cb[1], xf)
                                p2 = _vp_unmap_pt(cb[2], cb[3], xf)
                                vp_crop_boxes_model.append((
                                    min(p1[0], p2[0]), min(p1[1], p2[1]),
                                    max(p1[0], p2[0]), max(p1[1], p2[1]),
                                ))
                        except Exception:
                            pass
                        ag = vs.GetVPGroup(h, VP_ANNOTATION)
                        ah = vs.FInGroup(ag) if ag else None
                        an_n = 0
                        while ah and an_n < 2000:
                            an_n += 1
                            at = _type(ah)
                            is_tag = False
                            if at == T_PARAMETRIC:
                                try:
                                    rn = str(vs.GetName(vs.GetRecord(ah, 1)) or "") if int(vs.NumRecords(ah)) > 0 else ""
                                    if rn in ("Data Tag", "Callout"):
                                        is_tag = True
                                except Exception:
                                    pass
                            elif at == T_TEXT:
                                acl = (vs.GetClass(ah) or "").lower()
                                if any(k in acl for k in ("tag", "ffe", "furn", "millwork", "72 ", "82 ")):
                                    is_tag = True
                            if is_tag:
                                ttxt = _ffe_extract_tag_text(ah)
                                if ttxt and not re.match(r"^[0-9.,\s]+(mm|cm|m)?$", ttxt.lower()):
                                    ab = _bbox(ah)
                                    mx, my = _vp_unmap_pt((ab[0] + ab[2]) * 0.5, (ab[1] + ab[3]) * 0.5, xf)
                                    sheet_model_tags.append((mx, my, ttxt, sname))
                            ah = vs.NextObj(ah)
                except Exception:
                    pass
                h = vs.NextObj(h)

    # First pass per layer: collect text labels & Data Tags on design/sheet layers
    def _collect_ffe_labels_and_tags(lh):
        labels = []
        tags = []
        h = vs.FInLayer(lh)
        while h:
            try:
                t = _type(h)
                if t == T_TEXT:
                    cl = (vs.GetClass(h) or "").lower()
                    if any(k in cl for k in ("furniture", "millwork", "sanitary", "ffe", "72 ", "74 ", "82 ", "tag")):
                        txt = str(vs.GetText(h) or "").strip()
                        if txt and len(txt) <= 48 and not re.match(r"^[0-9.,\s]+(mm|cm|m)?$", txt.lower()):
                            b = _bbox(h)
                            cx, cy = (b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0
                            if "tag" in cl or _looks_like_ffe_code(txt):
                                tags.append((cx, cy, txt))
                            else:
                                labels.append((cx, cy, txt))
                elif t == T_PARAMETRIC:
                    rn = str(vs.GetName(vs.GetRecord(h, 1)) or "") if int(vs.NumRecords(h)) > 0 else ""
                    if rn in ("Data Tag", "Callout"):
                        txt = _ffe_extract_tag_text(h)
                        if txt and not re.match(r"^[0-9.,\s]+(mm|cm|m)?$", txt.lower()):
                            b = _bbox(h)
                            tags.append(((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0, txt))
            except Exception:
                pass
            h = vs.NextObj(h)
        return labels, tags

    def _nearest_label(cx, cy, labels, max_dist_mm=900.0):
        best = None
        best_d = max_dist_mm / mmf
        for lx, ly, txt in labels:
            d = ((cx - lx) ** 2 + (cy - ly) ** 2) ** 0.5
            if d < best_d:
                best_d = d
                best = txt
        return best or ""

    def _nearby_tags(cx, cy, layer_tags, max_dist_mm=950.0):
        found = []
        lim = max_dist_mm / mmf
        for tx, ty, txt in layer_tags:
            if ((cx - tx) ** 2 + (cy - ty) ** 2) ** 0.5 <= lim:
                if txt not in found:
                    found.append(txt)
        for tx, ty, txt, _sn in sheet_model_tags:
            if ((cx - tx) ** 2 + (cy - ty) ** 2) ** 0.5 <= lim:
                if txt not in found:
                    found.append(txt)
        return found

    def _dims_of(h, t):
        b = _bbox(h)
        w = abs(b[2] - b[0]) * mmf
        d = abs(b[3] - b[1]) * mmf
        ht = 0.0
        try:
            info3 = _nums(vs.Get3DInfo(h))
            if len(info3) >= 3 and info3[2] > 0:
                ht = float(info3[2]) * mmf
                if w < 1.0 and info3[1] > 0:
                    w = float(info3[1]) * mmf
                if d < 1.0 and info3[0] > 0:
                    d = float(info3[0]) * mmf
            elif len(info3) >= 3 and info3[0] > 0 and w < 1.0:
                ht = float(info3[0]) * mmf
        except Exception:
            pass
        # Normalize W >= D for consistent grouping of rotated identical items
        w_n, d_n = (max(w, d), min(w, d))
        return round(w_n, 0), round(d_n, 0), round(ht, 0), b

    def _in_vp_crop(cx, cy):
        if not vp_crop_boxes_model:
            return True
        pad = 250.0 / mmf
        for x1, y1, x2, y2 in vp_crop_boxes_model:
            if (x1 - pad) <= cx <= (x2 + pad) and (y1 - pad) <= cy <= (y2 + pad):
                return True
        return False

    def _add_item(h, lname, t, cl, source_kind, item_name, labels, layer_tags, is_direct_sheet=False):
        w_mm, d_mm, h_mm, b = _dims_of(h, t)
        if source_kind == "2d_geometry" and (w_mm < min_dim_mm or d_mm < min_dim_mm * 0.4):
            return
        cx = (b[0] + b[2]) / 2.0
        cy = (b[1] + b[3]) / 2.0
        if not is_direct_sheet and sheet_layer_req and not _in_vp_crop(cx, cy):
            return
        room = "" if is_direct_sheet else _ffe_find_room(cx, cy, spaces)
        if room == "Unassigned":
            room = ""
        recs = _records(h)
        meta = _ffe_extract_rec_meta(recs, cl=cl)
        pio_name = ""
        if t == T_PARAMETRIC:
            try:
                if int(vs.NumRecords(h)) > 0:
                    pio_name = str(vs.GetName(vs.GetRecord(h, 1)) or "")
            except Exception:
                pass
        sym_name = vs.GetSymName(h) if t == T_SYMBOL else ""
        cat = _ffe_category(cl, sym_name, pio_name)

        # Name ONLY if item actually has one (symbol/PIO/explicit name/nearby label) — else leave blank!
        final_name = (item_name or "").strip()
        if not final_name or final_name.lower() == "none":
            if source_kind == "2d_geometry":
                final_name = _nearest_label(cx, cy, labels)
            else:
                final_name = sym_name or pio_name or ""

        # Collect nearby Data Tags (from Sheet Layer VP annotations or design layer)
        item_tags = _nearby_tags(cx, cy, layer_tags)
        code = meta["code"]
        if not code and item_tags:
            for tg in item_tags:
                if _looks_like_ffe_code(tg):
                    code = tg
                    break

        rot = 0.0
        if t == T_SYMBOL:
            try:
                rot = round(float(vs.GetSymRot(h)), 1)
            except Exception:
                pass

        dims_str = ""
        if w_mm > 0 and d_mm > 0:
            dims_str = "%d×%d%s mm" % (int(w_mm), int(d_mm), ("×%d" % int(h_mm)) if h_mm > 0 else "")

        raw_items.append({
            "uuid": get_uuid(h),
            "source_kind": source_kind,
            "item_name": final_name,
            "symbol": sym_name,
            "category": cat,
            "layer": lname,
            "class": cl,
            "room": room,
            "placement_location": room or (lname if is_direct_sheet else ""),
            "tags": item_tags,
            "dimensions": dims_str,
            "width_mm": int(w_mm) if w_mm > 0 else None,
            "depth_mm": int(d_mm) if d_mm > 0 else None,
            "height_mm": int(h_mm) if h_mm > 0 else None,
            "x": round(cx, 1),
            "y": round(cy, 1),
            "rot": rot,
            "code": code,
            "sku": meta["sku"],
            "description": meta["description"],
            "manufacturer": meta["manufacturer"],
            "model": meta["model"],
            "finish": meta["finish"],
            "finish_code": meta["finish_code"],
            "supplier": meta["supplier"],
            "lead_time": meta["lead_time"],
            "phase": meta["phase"],
            "unit_cost": meta["unit_cost"],
            "notes": meta["notes"],
            "has_record": meta["has_record"] or bool(item_tags),
        })

    def _visit(h, lname, depth, labels, layer_tags, is_direct_sheet=False):
        while h:
            try:
                t = _type(h)
                if t in (T_DIM, T_TEXT, T_LOCUS, T_LOCUS3D, T_LAYER, T_VIEWPORT, T_WALL, T_LINE):
                    h = vs.NextObj(h)
                    continue
                cl = vs.GetClass(h) or "None"
                cl_match = _ffe_is_class_match(cl, custom_prefixes)
                if t == T_SYMBOL:
                    sn = str(vs.GetSymName(h) or "").strip()
                    low_sn = sn.lower()
                    if not any(ex in low_sn for ex in _FFE_EXCLUDE_SYM_SUBS) and not _is_2d_view_symbol(sn):
                        sym_kw = any(k in low_sn for k in _FFE_CLASS_KEYWORDS + ("wc", "chair", "table", "desk", "sofa", "bed", "sink", "basin", "lamp", "cabinet", "wardrobe"))
                        if cl_match or sym_kw:
                            _add_item(h, lname, t, cl, "symbol", sn, labels, layer_tags, is_direct_sheet=is_direct_sheet)
                elif t == T_PARAMETRIC:
                    pio_rec = ""
                    try:
                        if int(vs.NumRecords(h)) > 0:
                            pio_rec = str(vs.GetName(vs.GetRecord(h, 1)) or "")
                    except Exception:
                        pass
                    if pio_rec and pio_rec not in _FFE_EXCLUDE_PIOS:
                        pio_kw = any(k in pio_rec.lower() for k in ("furn", "cabinet", "seating", "table", "chair", "desk", "bed", "sanit", "plumb", "light", "equip", "appliance", "shelv", "counter"))
                        if cl_match or pio_kw:
                            nm = vs.GetName(h) or pio_rec
                            if str(nm).lower() == "none":
                                nm = pio_rec
                            _add_item(h, lname, t, cl, "pio", nm, labels, layer_tags, is_direct_sheet=is_direct_sheet)
                elif t == T_GROUP and depth < MAX_DEPTH:
                    if cl_match:
                        nm = vs.GetName(h) or ""
                        if str(nm).lower() == "none":
                            nm = ""
                        _add_item(h, lname, t, cl, "group", nm, labels, layer_tags, is_direct_sheet=is_direct_sheet)
                    else:
                        _visit(vs.FInGroup(h), lname, depth + 1, labels, layer_tags, is_direct_sheet=is_direct_sheet)
                elif include_2d and cl_match and t in (T_RECT, T_ROUNDRECT, T_OVAL, T_POLYGON, T_POLYLINE, T_EXTRUDE):
                    nm = vs.GetName(h) or ""
                    if str(nm).lower() == "none":
                        nm = ""
                    _add_item(h, lname, t, cl, "2d_geometry", nm, labels, layer_tags, is_direct_sheet=is_direct_sheet)
            except Exception:
                pass
            h = vs.NextObj(h)

    # 1. Scan direct symbols/items placed on selected Floor-Plan Sheet Layer(s)
    for slh, sname in direct_sheet_layers_to_scan:
        layers_scanned.append(sname)
        s_labels, s_tags = _collect_ffe_labels_and_tags(slh)
        _visit(vs.FInLayer(slh), sname, 0, s_labels, s_tags, is_direct_sheet=True)

    # 2. Scan Design Layers ONLY when:
    #    - User explicitly selected Design Layers (sheet_layer_req == ""), OR
    #    - Floor-Plan Sheet Layer(s) were scanned and have visible design layers (never for Spec Sheet packs!)
    should_scan_design = (not sheet_layer_req) or (bool(plan_target_sheets) and bool(sheet_visible_design_layers))
    if should_scan_design:
        for lh, lname in design_layer_handles:
            if not include_existing and is_reserved_layer(lname):
                continue
            if only_layers and lname not in only_layers:
                continue
            if sheet_layer_req and sheet_visible_design_layers and lname not in sheet_visible_design_layers:
                continue
            layers_scanned.append(lname)
            labels, layer_tags = _collect_ffe_labels_and_tags(lh)
            _visit(vs.FInLayer(lh), lname, 0, labels, layer_tags, is_direct_sheet=False)

    # Group into structured FF&E Schedule rows
    grouped_map = {}
    for it in raw_items:
        w_b = int(round((it["width_mm"] or 0) / 10.0) * 10)
        d_b = int(round((it["depth_mm"] or 0) / 10.0) * 10)
        h_b = int(round((it["height_mm"] or 0) / 10.0) * 10)
        if it["source_kind"] == "sheet_layer":
            gkey = ("sheet_layer", it["layer"], it["code"].lower(), it["item_name"].lower())
        else:
            gkey = (
                it["code"].lower(),
                it["category"],
                it["item_name"].lower(),
                w_b,
                d_b,
                h_b,
                it["manufacturer"].lower(),
                it["model"].lower(),
                it["finish"].lower(),
                it["phase"].lower(),
            )
        grp = grouped_map.get(gkey)
        if grp is None:
            grp = {
                "code": it["code"],
                "sku": it["sku"],
                "category": it["category"],
                "item_name": it["item_name"],
                "description": it["description"],
                "rooms_set": set(),
                "layers_set": set(),
                "tags_set": set(),
                "class": it["class"],
                "dimensions": it["dimensions"],
                "width_mm": it["width_mm"],
                "depth_mm": it["depth_mm"],
                "height_mm": it["height_mm"],
                "qty": 0,
                "manufacturer": it["manufacturer"],
                "model": it["model"],
                "finish": it["finish"],
                "finish_code": it["finish_code"],
                "supplier": it["supplier"],
                "lead_time": it["lead_time"],
                "phase": it["phase"],
                "unit_cost": it["unit_cost"],
                "notes": it["notes"],
                "source_kind": it["source_kind"],
                "has_record": it["has_record"],
                "uuids": [],
                "sheet_nums": [],
            }
            grouped_map[gkey] = grp
        grp["qty"] += int(it.get("qty_override") or 1)
        if it["placement_location"]:
            grp["rooms_set"].add(it["placement_location"])
        grp["layers_set"].add(it["layer"])
        for sn in it.get("sheet_nums") or []:
            if sn and sn not in grp["sheet_nums"]:
                grp["sheet_nums"].append(sn)
        for tg in it.get("tags") or []:
            grp["tags_set"].add(tg)
        for u in (it.get("extra_uuids") or [it["uuid"]]):
            if u and u not in grp["uuids"] and len(grp["uuids"]) < 200:
                grp["uuids"].append(u)

    def _row_sort_key(g):
        if g["source_kind"] == "sheet_layer":
            m = re.search(r"(\d+)", ", ".join(sorted(g["layers_set"])))
            snum = int(m.group(1)) if m else 9999
            return (0, snum, g["code"] or "zzz", (g["item_name"] or "zzz").lower())
        return (1, g["category"], g["code"] or "zzz", (g["item_name"] or "zzz").lower(), -g["qty"])

    schedule_rows = sorted(grouped_map.values(), key=_row_sort_key)

    next_num = 1
    existing_codes = set(g["code"].upper() for g in schedule_rows if g["code"])
    code_by_uuid = {}
    out_schedule = []
    for g in schedule_rows:
        code = g["code"]
        if not code and auto_gen_codes:
            while ("FFE-%03d" % next_num) in existing_codes:
                next_num += 1
            code = "FFE-%03d" % next_num
            existing_codes.add(code)
            next_num += 1
        for u in g["uuids"]:
            code_by_uuid[u] = code
        uc = g["unit_cost"]
        tc = round(uc * g["qty"], 2) if uc is not None else None
        loc_str = ", ".join(sorted(g["rooms_set"]))
        tags_str = ", ".join(sorted(g["tags_set"]))
        out_schedule.append({
            "code": code,
            "sku": g["sku"],
            "category": g["category"],
            "item_name": g["item_name"],
            "description": g["description"],
            "rooms": loc_str,
            "placement_location": loc_str,
            "tags": tags_str,
            "dimensions": g["dimensions"],
            "snap_b64": "",
            "layer": ", ".join(sorted(g["layers_set"])),
            "class": g["class"],
            "width_mm": g["width_mm"],
            "depth_mm": g["depth_mm"],
            "height_mm": g["height_mm"],
            "qty": g["qty"],
            "manufacturer": g["manufacturer"],
            "model": g["model"],
            "finish": g["finish"],
            "finish_code": g["finish_code"],
            "supplier": g["supplier"],
            "lead_time": g["lead_time"],
            "phase": g["phase"],
            "unit_cost": uc,
            "total_cost": tc,
            "notes": g["notes"],
            "source_kind": g["source_kind"],
            "has_record": g["has_record"],
            "uuids": g["uuids"],
            "sheet_nums": g["sheet_nums"],
        })

    # Category summary
    cat_map = {}
    for row in out_schedule:
        ce = cat_map.setdefault(row["category"], {"category": row["category"], "unique_types": 0, "total_qty": 0, "total_cost": 0.0})
        ce["unique_types"] += 1
        ce["total_qty"] += row["qty"]
        if row["total_cost"] is not None:
            ce["total_cost"] = round(ce["total_cost"] + row["total_cost"], 2)
    by_category = sorted(cat_map.values(), key=lambda c: (-c["total_qty"], c["category"]))

    # Room-by-room summary
    room_map = {}
    for it in raw_items:
        code = code_by_uuid.get(it["uuid"], "")
        it["code"] = code
        loc = it["placement_location"] or ""
        rk = (loc, it["layer"], code, it["category"], it["item_name"], it["width_mm"], it["depth_mm"], it["height_mm"])
        re_row = room_map.get(rk)
        if re_row is None:
            re_row = {
                "room": loc,
                "layer": it["layer"],
                "code": code,
                "category": it["category"],
                "item_name": it["item_name"],
                "dimensions": it["dimensions"],
                "qty": 0,
            }
            room_map[rk] = re_row
        re_row["qty"] += 1
    by_room = sorted(room_map.values(), key=lambda r: (r["room"] or "zzz", r["code"] or "zzz"))

    # Data Health summary for pre-procurement QA
    untagged_uuids = [it["uuid"] for it in raw_items if not it["has_record"]]
    unassigned_uuids = [it["uuid"] for it in raw_items if not it["placement_location"]]
    missing_sku = sum(1 for it in raw_items if not it["sku"] and not it["model"])
    missing_finish = sum(1 for it in raw_items if not it["finish"] and not it["finish_code"])
    total_n = len(raw_items)
    tagged_n = total_n - len(untagged_uuids)
    comp_pct = round(100.0 * tagged_n / float(total_n), 1) if total_n else 100.0

    out = {
        "total_instances": total_n,
        "unique_types": len(out_schedule),
        "categories_count": len(by_category),
        "rooms_detected": len(spaces),
        "layers_scanned": layers_scanned,
        "sheet_layer_used": sheet_layer_req,
        "sheet_layers_available": sheet_layers_available,
        "sheet_layer_choices": sheet_layer_choices,
        "source_mode": "sheet_spec" if (spec_target_sheets and not plan_target_sheets) else ("sheet_plan" if sheet_layer_req else "design_layers"),
        "data_health": {
            "total_items": total_n,
            "tagged_count": tagged_n,
            "untagged_count": len(untagged_uuids),
            "missing_sku_count": missing_sku,
            "missing_finish_count": missing_finish,
            "unassigned_room_count": len(unassigned_uuids),
            "completeness_pct": comp_pct,
            "untagged_uuids": untagged_uuids[:200],
            "unassigned_uuids": unassigned_uuids[:200],
        },
        "schedule": out_schedule,
        "by_category": by_category,
        "by_room": by_room,
    }
    if bool(p.get("include_instances", False)):
        out["instances"] = raw_items[:1000]
    return out


# ---------------------------------------------------------------------------
# Room & Finish Takeoff Aggregator (Spaces + Room Finishes + Finish Polygons)
# ---------------------------------------------------------------------------
def _parse_num_m(raw_val, utm=0.001, is_area=False):
    s = str(raw_val or "").strip()
    if not s:
        return None
    m = re.search(r"(-?[0-9]+(?:[.,][0-9]+)?(?:[eE][+-]?[0-9]+)?)", s.replace(" ", ""))
    if not m:
        return None
    try:
        v = float(m.group(1).replace(",", "."))
    except Exception:
        return None
    low = s.lower()
    if is_area:
        if "m²" in low or "m2" in low or "sq m" in low:
            return abs(v)
        if "mm" in low:
            return abs(v) * 1e-6
        return abs(v) * (utm * utm) if abs(v) > 5000.0 else abs(v)
    if "mm" in low:
        return abs(v) * 0.001
    if "cm" in low:
        return abs(v) * 0.01
    if "m" in low and "mm" not in low:
        return abs(v)
    return abs(v) * utm if abs(v) > 50.0 else abs(v)


def _clean_finish_val(v):
    s = str(v or "").strip()
    if not s or s.lower() in ("none", "n/a", "-", "--", "0", "false", "undefined"):
        return ""
    return s


@command("room_finish_takeoff", mutating=False)
def cmd_room_finish_takeoff(p):
    """Aggregate Space room finishes + areas/perimeters/heights into flat material takeoff rollups."""
    only_layers = set(str(x) for x in (p.get("layers") or []) if str(x).strip())
    default_ceil_m = max(1.0, float(p.get("default_ceiling_height_m", 2.8)))

    units = get_units_info()
    mm_per_unit = float(units.get("unit_to_mm") or 1.0)
    utm = mm_per_unit / 1000.0

    rooms = []
    rollup_map = {}
    design_layers_scanned = []
    model_finish_geoms = []  # (layer, ftype, code, cx, cy, area_m2)

    def _add_rollup(ftype, code, room_lbl, area_m2=0.0, length_m=0.0):
        c = _clean_finish_val(code)
        if not c:
            return
        k = (ftype, c.lower())
        e = rollup_map.get(k)
        if e is None:
            e = {
                "finish_type": ftype,
                "finish_code": c,
                "rooms_set": set(),
                "total_area_m2": 0.0,
                "total_length_m": 0.0,
            }
            rollup_map[k] = e
        if room_lbl:
            e["rooms_set"].add(room_lbl)
        e["total_area_m2"] += float(area_m2 or 0.0)
        e["total_length_m"] += float(length_m or 0.0)

    def _space_field(h, candidates):
        for fn in candidates:
            try:
                v = _clean_finish_val(vs.GetRField(h, "Space", fn))
                if v:
                    return v
            except Exception:
                pass
        return ""

    # Strictly scan Design Layers (Model) — never Sheet Layers, never reserved existing layer
    for lh in _all_layers():
        lname = vs.GetLName(lh) or ""
        try:
            if int(vs.GetObjectVariableInt(lh, 154)) == 2:
                continue
        except Exception:
            continue
        if is_reserved_layer(lname):
            continue
        if only_layers and lname not in only_layers:
            continue
        design_layers_scanned.append(lname)

        # First collect finish model surfaces (slabs/polys/walls on 42/43/45 classes) on this design layer
        h = vs.FInLayer(lh)
        while h:
            try:
                t = _type(h)
                cl = vs.GetClass(h) or ""
                low = cl.lower()
                if t in (T_POLYGON, T_POLYLINE, T_RECT, T_SLAB, T_WALL) and not any(x in low for x in ("text", "dim", "tag")):
                    ftype = ""
                    if low.startswith(("43 ", "43-")) or "floor finish" in low:
                        ftype = "Baseboard" if ("-pl" in low or "plint" in low or "plinth" in low) else "Floor"
                    elif low.startswith(("42 ", "42-")) or "wall finish" in low:
                        ftype = "Wall"
                    elif low.startswith(("45 ", "45-")) or "ceiling finish" in low or "ceiling" in low:
                        ftype = "Ceiling"
                    if ftype:
                        b = _bbox(h)
                        a_m2 = 0.0
                        try:
                            a_m2 = abs(float(vs.HAreaN(h))) * utm * utm
                        except Exception:
                            a_m2 = abs(b[2] - b[0]) * abs(b[3] - b[1]) * utm * utm
                        if a_m2 >= 0.05 or t == T_WALL:
                            code = cl.split("-")[-1].strip() if "-" in cl else cl
                            model_finish_geoms.append((lname, ftype, code, (b[0] + b[2]) * 0.5, (b[1] + b[3]) * 0.5, a_m2))
            except Exception:
                pass
            h = vs.NextObj(h)

        # Now harvest Space objects on this design layer
        h = vs.FInLayer(lh)
        while h:
            try:
                t = _type(h)
                if t == T_PARAMETRIC:
                    nr = int(vs.NumRecords(h))
                    is_sp = False
                    for ri in range(1, nr + 1):
                        if vs.GetName(vs.GetRecord(h, ri)) == "Space":
                            is_sp = True
                            break
                    if is_sp:
                        rnum = str(vs.GetRField(h, "Space", "Number") or "").strip()
                        rname = str(vs.GetRField(h, "Space", "Name") or vs.GetRField(h, "Space", "11_Name") or "").strip()
                        lbl = ("%s %s" % (rnum, rname)).strip() or "Unnamed Space"
                        b = _bbox(h)
                        bw_m = abs(b[2] - b[0]) * utm
                        bd_m = abs(b[3] - b[1]) * utm
                        area_m2 = _parse_num_m(vs.GetRField(h, "Space", "Area"), utm, is_area=True)
                        if not area_m2:
                            try:
                                area_m2 = abs(float(vs.HAreaN(h))) * utm * utm
                            except Exception:
                                area_m2 = bw_m * bd_m
                        perim_m = _parse_num_m(vs.GetRField(h, "Space", "Perim"), utm, is_area=False)
                        if not perim_m:
                            perim_m = 2.0 * (bw_m + bd_m)
                        ceil_h = (
                            _parse_num_m(vs.GetRField(h, "Space", "Extrusion Height"), utm)
                            or _parse_num_m(vs.GetRField(h, "Space", "Floor2Floor Height"), utm)
                            or default_ceil_m
                        )
                        if ceil_h < 1.0 or ceil_h > 25.0:
                            ceil_h = default_ceil_m

                        floor_fin = _space_field(h, ("Floor Finish", "11_Floor Finish", "FloorFinish", "Floor"))
                        base_fin = _space_field(h, ("Baseboard Finish", "Baseboard", "11_Baseboard", "Skirting"))
                        ceil_fin = _space_field(h, ("Ceiling Finish", "11_Ceiling Finish", "CeilingFinish", "Ceiling"))
                        wall_n = _space_field(h, ("North Wall Finish", "Wall Finish North", "Wall Finish N", "Wall Finish"))
                        wall_s = _space_field(h, ("South Wall Finish", "Wall Finish South", "Wall Finish S"))
                        wall_e = _space_field(h, ("East Wall Finish", "Wall Finish East", "Wall Finish E"))
                        wall_w = _space_field(h, ("West Wall Finish", "Wall Finish West", "Wall Finish W"))

                        wall_codes = [w for w in (wall_n, wall_s, wall_e, wall_w) if w]

                        # Enrich blank Space finish fields directly from Design Layer model finish geometry inside this room
                        for glayer, gtype, gcode, gcx, gcy, _ga in model_finish_geoms:
                            if glayer != lname:
                                continue
                            if b[0] <= gcx <= b[2] and b[1] <= gcy <= b[3]:
                                if gtype == "Floor" and not floor_fin:
                                    floor_fin = gcode
                                elif gtype == "Baseboard" and not base_fin:
                                    base_fin = gcode
                                elif gtype == "Ceiling" and not ceil_fin:
                                    ceil_fin = gcode
                                elif gtype == "Wall" and not wall_codes:
                                    wall_codes.append(gcode)

                        wall_area_m2 = round(perim_m * ceil_h, 2)
                        _add_rollup("Floor", floor_fin, lbl, area_m2=area_m2)
                        _add_rollup("Ceiling", ceil_fin, lbl, area_m2=area_m2)
                        _add_rollup("Baseboard", base_fin, lbl, length_m=perim_m)

                        if len(wall_codes) == 1:
                            _add_rollup("Wall", wall_codes[0], lbl, area_m2=wall_area_m2)
                        elif wall_codes:
                            share = wall_area_m2 / float(len(wall_codes))
                            for wc in wall_codes:
                                _add_rollup("Wall", wc, lbl, area_m2=share)

                        missing = []
                        if not floor_fin:
                            missing.append("Floor")
                        if not wall_codes:
                            missing.append("Wall")
                        if not ceil_fin:
                            missing.append("Ceiling")

                        rooms.append({
                            "uuid": get_uuid(h),
                            "number": rnum,
                            "name": rname,
                            "layer": lname,
                            "area_m2": round(area_m2, 2),
                            "perimeter_m": round(perim_m, 2),
                            "ceiling_height_m": round(ceil_h, 2),
                            "wall_area_m2": wall_area_m2,
                            "floor_finish": floor_fin,
                            "baseboard_finish": base_fin,
                            "wall_finish": " / ".join(sorted(set(wall_codes))) if wall_codes else "",
                            "ceiling_finish": ceil_fin,
                            "missing_finishes": missing,
                        })
            except Exception:
                pass
            h = vs.NextObj(h)

    # Fallback: rollup directly from Design Layer finish model surfaces when no Space objects exist
    surface_finishes = []
    if not rollup_map and model_finish_geoms:
        for glayer, gtype, gcode, _gcx, _gcy, ga in model_finish_geoms:
            if ga >= 0.05:
                _add_rollup(gtype, gcode, glayer, area_m2=ga)
                surface_finishes.append({"layer": glayer, "finish_type": gtype, "code": gcode, "area_m2": round(ga, 2)})

    rollup = []
    for e in sorted(rollup_map.values(), key=lambda x: (x["finish_type"], -x["total_area_m2"], -x["total_length_m"], x["finish_code"])):
        rollup.append({
            "finish_type": e["finish_type"],
            "finish_code": e["finish_code"],
            "rooms_count": len(e["rooms_set"]),
            "rooms": ", ".join(sorted(e["rooms_set"]))[:160],
            "total_area_m2": round(e["total_area_m2"], 2),
            "total_length_m": round(e["total_length_m"], 2),
        })

    rooms.sort(key=lambda r: (r["number"] or "zzz", r["name"].lower()))
    missing_uuids = [r["uuid"] for r in rooms if r["missing_finishes"]]
    n_rooms = len(rooms)
    with_fin = sum(1 for r in rooms if not r["missing_finishes"])
    comp_pct = round(100.0 * with_fin / float(n_rooms), 1) if n_rooms else (100.0 if rollup else 0.0)

    return {
        "rooms_count": n_rooms,
        "rollup_count": len(rollup),
        "total_floor_area_m2": round(sum(r["area_m2"] for r in rooms), 2),
        "total_wall_area_m2": round(sum(r["wall_area_m2"] for r in rooms), 2),
        "source_layer_kind": "design_layers",
        "design_layers_scanned": design_layers_scanned,
        "source_mode": "spaces" if rooms else ("surface_classes" if surface_finishes else "empty"),
        "data_health": {
            "rooms_count": n_rooms,
            "rooms_complete": with_fin,
            "rooms_missing_finishes": len(missing_uuids),
            "completeness_pct": comp_pct,
            "missing_uuids": missing_uuids[:200],
        },
        "rollup": rollup,
        "rooms": rooms,
    }


# ---------------------------------------------------------------------------
# Cabinetry, Countertop & Joinery Spec Harvester
# ---------------------------------------------------------------------------
_JOINERY_PIO_KEYWORDS = (
    "cabinet", "countertop", "counter", "shelv", "xg cw", "interiorcad",
    "wardrobe", "casework", "vanity", "millwork", "cupboard", "drawer",
)


@command("joinery_schedule", mutating=False)
def cmd_joinery_schedule(p):
    """Harvest parametric Cabinets, Countertops, InteriorCAD/XG shelves, and 72 MILLWORK joinery specs."""
    only_layers = set(str(x) for x in (p.get("layers") or []) if str(x).strip())
    include_existing = bool(p.get("include_existing", False))
    spaces = _ffe_collect_spaces()
    raw_units = []
    mmf = doc_to_mm(1.0) or 1.0  # mm per document unit

    def _pick_flat(flat, keys):
        for k in keys:
            if k in flat:
                return flat[k]
        for fk, fv in flat.items():
            for k in keys:
                if k in fk:
                    return fv
        return ""

    def _joinery_kind(pio_name, sym_name, cl):
        txt = ("%s %s %s" % (pio_name, sym_name, cl)).lower()
        if "countertop" in txt or "worktop" in txt or "blad" in txt:
            return "Countertop"
        if "wall cabinet" in txt or "upper" in txt:
            return "Wall Cabinet"
        if "utility" in txt or "tall" in txt or "wardrobe" in txt or "kast" in txt:
            return "Tall / Wardrobe"
        if "base cabinet" in txt or "vanity" in txt or "cabinet" in txt:
            return "Base Cabinet"
        if "shelf" in txt or "shelv" in txt:
            return "Shelving"
        return "Custom Millwork"

    def _visit(h, lname, depth):
        while h:
            try:
                t = _type(h)
                if t in (T_DIM, T_TEXT, T_LOCUS, T_LOCUS3D, T_LAYER, T_VIEWPORT, T_WALL, T_LINE):
                    h = vs.NextObj(h)
                    continue
                cl = vs.GetClass(h) or "None"
                low_cl = cl.lower()
                if any(ex in low_cl for ex in _FFE_EXCLUDE_CLASS_SUBS):
                    h = vs.NextObj(h)
                    continue

                is_millwork_cls = low_cl.startswith(("72 ", "72-", "72_")) or any(k in low_cl for k in ("millwork", "joinery", "cabinet", "maatwerk", "casework"))
                pio_name = ""
                if t == T_PARAMETRIC:
                    try:
                        if int(vs.NumRecords(h)) > 0:
                            pio_name = str(vs.GetName(vs.GetRecord(h, 1)) or "")
                    except Exception:
                        pass
                sym_name = str(vs.GetSymName(h) or "") if t == T_SYMBOL else ""
                is_joinery_pio = bool(pio_name) and any(k in pio_name.lower() for k in _JOINERY_PIO_KEYWORDS)
                is_joinery_sym = bool(sym_name) and (is_millwork_cls or any(k in sym_name.lower() for k in ("cabinet", "counter", "vanity", "wardrobe", "credenza", "reception", "bar", "joinery", "millwork")))

                if is_joinery_pio or is_joinery_sym or (t == T_GROUP and is_millwork_cls):
                    b = _bbox(h)
                    w_mm = round(abs(b[2] - b[0]) * mmf, 0)
                    d_mm = round(abs(b[3] - b[1]) * mmf, 0)
                    h_mm = 0.0
                    try:
                        i3 = _nums(vs.Get3DInfo(h))
                        if len(i3) >= 3 and i3[0] > 0:
                            h_mm = round(float(i3[0]) * mmf, 0)
                    except Exception:
                        pass
                    w_n, d_n = (max(w_mm, d_mm), min(w_mm, d_mm))
                    cx, cy = (b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0
                    room = _ffe_find_room(cx, cy, spaces)
                    recs = _records(h)
                    flat = {}
                    for _rn, fields in recs.items():
                        if isinstance(fields, dict):
                            for k, v in fields.items():
                                sv = str(v or "").strip()
                                if sv and sv.lower() not in ("none", "n/a", "0", "0.0", "false"):
                                    lk = re.sub(r"[\s_\-]+", "", str(k).lower())
                                    if lk not in flat:
                                        flat[lk] = sv

                    code = _pick_flat(flat, ("id", "mark", "code", "unitid", "cabinetid", "tag", "nummer"))
                    door_fin = _pick_flat(flat, ("doorfinish", "frontfinish", "doorstyle", "frontmaterial", "finish"))
                    carcass_fin = _pick_flat(flat, ("carcassfinish", "boxfinish", "bodyfinish", "carcassmaterial", "material"))
                    top_fin = _pick_flat(flat, ("countertopfinish", "topfinish", "worktop", "countermaterial", "surface"))
                    edge_band = _pick_flat(flat, ("edgebanding", "edge", "edgetreatment", "cant", "kantenband"))
                    hardware = _pick_flat(flat, ("hardware", "pull", "handle", "hinge", "greep", "beslag"))
                    cutouts = _pick_flat(flat, ("sink", "cutout", "appliance", "faucet", "tap", "hob", "cooktop"))
                    mfr = _pick_flat(flat, ("manufacturer", "brand", "supplier", "merk"))
                    notes = _pick_flat(flat, ("notes", "note", "comment", "remarks"))
                    nm = sym_name or pio_name or (vs.GetName(h) or "")
                    if not nm or nm.lower() == "none":
                        nm = "%s (%dx%d)" % (_joinery_kind(pio_name, sym_name, cl), int(w_n), int(d_n))

                    raw_units.append({
                        "uuid": get_uuid(h),
                        "code": code,
                        "kind": _joinery_kind(pio_name, sym_name, cl),
                        "item_name": nm,
                        "pio_type": pio_name or ("Symbol" if t == T_SYMBOL else "Group"),
                        "room": room,
                        "layer": lname,
                        "class": cl,
                        "width_mm": int(w_n),
                        "depth_mm": int(d_n),
                        "height_mm": int(h_mm),
                        "door_finish": door_fin,
                        "carcass_finish": carcass_fin,
                        "top_finish": top_fin,
                        "edge_banding": edge_band,
                        "hardware": hardware,
                        "cutouts": cutouts,
                        "manufacturer": mfr,
                        "notes": notes,
                    })
                elif t == T_GROUP and depth < MAX_DEPTH:
                    _visit(vs.FInGroup(h), lname, depth + 1)
            except Exception:
                pass
            h = vs.NextObj(h)

    for lh in _all_layers():
        lname = vs.GetLName(lh) or ""
        try:
            if int(vs.GetObjectVariableInt(lh, 154)) == 2:
                continue
        except Exception:
            continue
        if not include_existing and is_reserved_layer(lname):
            continue
        if only_layers and lname not in only_layers:
            continue
        _visit(vs.FInLayer(lh), lname, 0)

    grouped = {}
    for u in raw_units:
        gk = (
            u["code"].lower(), u["kind"], u["item_name"].lower(),
            int(round(u["width_mm"] / 10.0) * 10),
            int(round(u["depth_mm"] / 10.0) * 10),
            int(round(u["height_mm"] / 10.0) * 10),
            u["door_finish"].lower(), u["top_finish"].lower(), u["hardware"].lower(),
        )
        g = grouped.get(gk)
        if g is None:
            g = dict(u)
            g["qty"] = 0
            g["rooms_set"] = set()
            g["layers_set"] = set()
            g["uuids"] = []
            grouped[gk] = g
        g["qty"] += 1
        g["rooms_set"].add(u["room"])
        g["layers_set"].add(u["layer"])
        if len(g["uuids"]) < 200:
            g["uuids"].append(u["uuid"])

    rows = sorted(grouped.values(), key=lambda x: (x["kind"], x["code"] or "zzz", x["item_name"].lower()))
    next_id = 1
    out_rows = []
    for g in rows:
        code = g["code"] or ("JN-%03d" % next_id)
        if not g["code"]:
            next_id += 1
        out_rows.append({
            "code": code,
            "kind": g["kind"],
            "item_name": g["item_name"],
            "pio_type": g["pio_type"],
            "rooms": ", ".join(sorted(g["rooms_set"])),
            "layer": ", ".join(sorted(g["layers_set"])),
            "class": g["class"],
            "width_mm": g["width_mm"],
            "depth_mm": g["depth_mm"],
            "height_mm": g["height_mm"],
            "qty": g["qty"],
            "door_finish": g["door_finish"],
            "carcass_finish": g["carcass_finish"],
            "top_finish": g["top_finish"],
            "edge_banding": g["edge_banding"],
            "hardware": g["hardware"],
            "cutouts": g["cutouts"],
            "manufacturer": g["manufacturer"],
            "notes": g["notes"],
            "uuids": g["uuids"],
        })

    return {
        "total_units": len(raw_units),
        "unique_types": len(out_rows),
        "schedule": out_rows,
    }


# ---------------------------------------------------------------------------
# Pre-Flight Record & Data Tag Completeness Auditor + Round-Trip Export
# ---------------------------------------------------------------------------
@command("record_qa_audit", mutating=False)
def cmd_record_qa_audit(p):
    """Audit Record Formats & IFC Psets for blank/missing fields before generating schedules or Data Tags."""
    target_rec = str(p.get("record_name") or "").strip()
    req_fields = [str(f).strip() for f in (p.get("required_fields") or []) if str(f).strip()]
    max_issues = max(50, min(500, int(p.get("max_issues", 250))))

    formats = {}
    data_tags_count = 0
    objs_for_target = []

    def _visit(h, lname, depth):
        nonlocal data_tags_count
        while h:
            try:
                t = _type(h)
                nr = 0
                try:
                    nr = int(vs.NumRecords(h))
                except Exception:
                    pass
                if nr > 0:
                    for ri in range(1, nr + 1):
                        rec = vs.GetRecord(h, ri)
                        rn = str(vs.GetName(rec) or "")
                        if not rn:
                            continue
                        if rn == "Data Tag":
                            data_tags_count += 1
                        nf = int(vs.NumFields(rec))
                        fe = formats.get(rn)
                        if fe is None:
                            fnames = [str(vs.GetFldName(rec, fi) or "") for fi in range(1, nf + 1)]
                            fe = {
                                "name": rn,
                                "count": 0,
                                "fields_count": len(fnames),
                                "fields": fnames[:60],
                                "is_ifc": ("ifc" in rn.lower()),
                            }
                            formats[rn] = fe
                        fe["count"] += 1
                        if target_rec and rn == target_rec:
                            fvals = {}
                            for fn in fe["fields"]:
                                fvals[fn] = str(vs.GetRField(h, rn, fn) or "").strip()
                            objs_for_target.append({
                                "uuid": get_uuid(h),
                                "layer": lname,
                                "class": vs.GetClass(h) or "None",
                                "name": (vs.GetSymName(h) if t == T_SYMBOL else (vs.GetName(h) or "")) or type_name(t),
                                "fields": fvals,
                            })
                if t == T_GROUP and depth < MAX_DEPTH:
                    _visit(vs.FInGroup(h), lname, depth + 1)
            except Exception:
                pass
            h = vs.NextObj(h)

    for lh in _all_layers():
        lname = vs.GetLName(lh) or ""
        try:
            if int(vs.GetObjectVariableInt(lh, 154)) == 2:
                continue
        except Exception:
            continue
        _visit(vs.FInLayer(lh), lname, 0)

    fmt_list = sorted(formats.values(), key=lambda f: (f["is_ifc"], -f["count"], f["name"].lower()))

    # Auto-pick the most useful record if caller didn't specify one
    if not target_rec and fmt_list:
        preferred = [f for f in fmt_list if f["name"] not in ("Data Tag", "Title Block Border", "Callout", "RevitEntity")]
        target_rec = (preferred[0] if preferred else fmt_list[0])["name"]
        # Re-collect objects for auto-selected target
        objs_for_target = []
        _visit_target = target_rec

        def _collect_auto(h, lname, depth):
            while h:
                try:
                    t = _type(h)
                    nr = int(vs.NumRecords(h)) if t != T_LAYER else 0
                    for ri in range(1, nr + 1):
                        rec = vs.GetRecord(h, ri)
                        if str(vs.GetName(rec) or "") == _visit_target:
                            fvals = {}
                            for fn in formats[_visit_target]["fields"]:
                                fvals[fn] = str(vs.GetRField(h, _visit_target, fn) or "").strip()
                            objs_for_target.append({
                                "uuid": get_uuid(h),
                                "layer": lname,
                                "class": vs.GetClass(h) or "None",
                                "name": (vs.GetSymName(h) if t == T_SYMBOL else (vs.GetName(h) or "")) or type_name(t),
                                "fields": fvals,
                            })
                            break
                    if t == T_GROUP and depth < MAX_DEPTH:
                        _collect_auto(vs.FInGroup(h), lname, depth + 1)
                except Exception:
                    pass
                h = vs.NextObj(h)

        for lh in _all_layers():
            try:
                if int(vs.GetObjectVariableInt(lh, 154)) == 2:
                    continue
            except Exception:
                continue
            _collect_auto(vs.FInLayer(lh), vs.GetLName(lh) or "", 0)

    field_stats = []
    issues = []
    total_objs = len(objs_for_target)
    if target_rec and target_rec in formats and total_objs > 0:
        fnames = formats[target_rec]["fields"]
        check_fields = req_fields if req_fields else fnames[:15]
        for fn in fnames:
            filled = 0
            samples = []
            for o in objs_for_target:
                val = o["fields"].get(fn, "")
                if val and val.lower() not in ("none", "n/a", "false"):
                    filled += 1
                    if len(samples) < 3 and val not in samples:
                        samples.append(val[:40])
            blank = total_objs - filled
            field_stats.append({
                "field": fn,
                "filled": filled,
                "blank": blank,
                "fill_pct": round(100.0 * filled / float(total_objs), 1),
                "samples": samples,
            })

        for o in objs_for_target:
            blanks = [fn for fn in check_fields if not o["fields"].get(fn)]
            if blanks and len(issues) < max_issues:
                issues.append({
                    "uuid": o["uuid"],
                    "layer": o["layer"],
                    "class": o["class"],
                    "name": o["name"],
                    "blank_count": len(blanks),
                    "blank_fields": blanks[:8],
                })

    avg_fill = round(sum(f["fill_pct"] for f in field_stats) / float(len(field_stats)), 1) if field_stats else 0.0
    return {
        "formats": [{"name": f["name"], "count": f["count"], "fields_count": f["fields_count"], "is_ifc": f["is_ifc"]} for f in fmt_list],
        "active_record": target_rec,
        "object_count": total_objs,
        "data_tags_count": data_tags_count,
        "completeness_pct": avg_fill,
        "field_stats": field_stats,
        "issues_count": len(issues),
        "issues": issues,
    }


@command("export_record_table", mutating=False)
def cmd_export_record_table(p):
    """Export all instances of a Record Format with stable VW_UUID for two-way Excel/CSV editing."""
    rec_name = str(p.get("record_name") or "").strip()
    if not rec_name:
        raise ValueError("record_name is required")
    max_rows = max(100, min(4000, int(p.get("max_rows", 2500))))
    field_names = None
    rows = []

    def _visit(h, lname, depth):
        nonlocal field_names
        while h and len(rows) < max_rows:
            try:
                t = _type(h)
                nr = int(vs.NumRecords(h)) if t != T_LAYER else 0
                for ri in range(1, nr + 1):
                    rec = vs.GetRecord(h, ri)
                    if str(vs.GetName(rec) or "") == rec_name:
                        if field_names is None:
                            nf = int(vs.NumFields(rec))
                            field_names = [str(vs.GetFldName(rec, fi) or "") for fi in range(1, nf + 1)][:40]
                        nm = (vs.GetSymName(h) if t == T_SYMBOL else (vs.GetName(h) or "")) or type_name(t)
                        r = [get_uuid(h), lname, vs.GetClass(h) or "None", nm]
                        for fn in field_names:
                            r.append(str(vs.GetRField(h, rec_name, fn) or ""))
                        rows.append(r)
                        break
                if t == T_GROUP and depth < MAX_DEPTH:
                    _visit(vs.FInGroup(h), lname, depth + 1)
            except Exception:
                pass
            h = vs.NextObj(h)

    for lh in _all_layers():
        lname = vs.GetLName(lh) or ""
        try:
            if int(vs.GetObjectVariableInt(lh, 154)) == 2:
                continue
        except Exception:
            continue
        _visit(vs.FInLayer(lh), lname, 0)

    cols = ["VW_UUID", "Layer", "Class", "Object"] + (field_names or [])
    return {
        "record_name": rec_name,
        "columns": cols,
        "record_fields": field_names or [],
        "row_count": len(rows),
        "rows": rows,
    }


# ---------------------------------------------------------------------------
# Staged Bidirectional Schedule -> Vectorworks Sync (1 Atomic Undo Event)
# ---------------------------------------------------------------------------
_FFE_TO_DDOCK_FIELD = {
    "code": "Code",
    "item_name": "Item Name",
    "finish": "Finish",
    "tags": "Tags",
    "qty": "Qty",
    "placement_location": "Placement Location",
    "unit_cost": "Unit Cost",
    "notes": "Notes",
}
_SPACE_TO_PIO_FIELD = {
    "number": "Number",
    "name": "Name",
    "floor_finish": "11_Floor Finish",
    "wall_finish": "11_Wall Finish",
    "ceiling_finish": "11_Ceiling Finish",
    "base_finish": "11_Base Finish",
    "occupancy": "Occupancy",
}
_OPENING_TO_PIO_FIELD = {
    "id_tag": "IDLabel",
    "fire_rating": "FireRating",
    "hardware_set": "HardwareSet",
    "notes": "Notes",
}


def _find_sheet_title_block(slh):
    """Return the Title Block Border handle on a Sheet Layer, or None."""
    h = vs.FInLayer(slh)
    while h:
        if _type(h) == T_PARAMETRIC:
            try:
                nr = int(vs.NumRecords(h))
                for ri in range(1, nr + 1):
                    if (vs.GetName(vs.GetRecord(h, ri)) or "") == "Title Block Border":
                        return h
            except Exception:
                pass
        h = vs.NextObj(h)
    return None


def _find_cross_ref_callouts(old_code, exclude_sheets):
    """Find callouts/texts on OTHER sheets that mention old_code as a standalone token."""
    hits = []
    if not old_code or len(old_code) < 2:
        return hits
    pat = re.compile(r"(?<![A-Za-z0-9._])" + re.escape(old_code) + r"(?![A-Za-z0-9._])")
    for lh in _all_layers():
        try:
            if int(vs.GetObjectVariableInt(lh, 154)) != 2:
                continue
        except Exception:
            continue
        sn = vs.GetLName(lh) or ""
        if sn in exclude_sheets:
            continue
        pr = _sheet_page_rect(lh)
        h = vs.FInLayer(lh)
        while h:
            try:
                t = _type(h)
                if t == T_VIEWPORT and _bbox_on_page(_bbox(h), pr):
                    ag = vs.GetVPGroup(h, VP_ANNOTATION)
                    ah = vs.FInGroup(ag) if ag else None
                    an_n = 0
                    while ah and an_n < 1500:
                        an_n += 1
                        at = _type(ah)
                        if at == T_PARAMETRIC and int(vs.NumRecords(ah)) > 0:
                            rn = str(vs.GetName(vs.GetRecord(ah, 1)) or "")
                            if rn == "Callout":
                                ct = str(vs.GetRField(ah, "Callout", "Text") or "")
                                if pat.search(ct):
                                    hits.append({"sheet": sn, "kind": "Callout", "handle": ah, "text": ct[:100]})
                        ah = vs.NextObj(ah)
            except Exception:
                pass
            h = vs.NextObj(h)
    return hits


@command("sync_schedule_edits", mutating=True)
def cmd_sync_schedule_edits(p):
    """Preview (dry_run=True) or apply (dry_run=False) staged Studio Panel schedule edits back to Vectorworks.

    Runs atomically inside a single Vectorworks Undo event. Never modifies '00 Existing Situation'
    and never fakes CAD geometry from a Dimensions cell.
    """
    kind = str(p.get("kind") or "ffe").strip().lower()
    dry_run = bool(p.get("dry_run", True))
    update_cross_refs = bool(p.get("update_cross_refs", False))
    edits = p.get("edits") or []
    if not isinstance(edits, list):
        raise ValueError("edits must be a list")

    actions = []
    warnings = []
    cross_refs_found = []
    applied_count = 0
    skipped_count = 0

    if not dry_run and kind == "ffe":
        _ensure_ddock_ffe_record()

    for ed in edits:
        if not isinstance(ed, dict):
            continue
        changes = ed.get("changes") or {}
        if not isinstance(changes, dict) or not changes:
            continue
        uuids = [str(u).strip() for u in (ed.get("uuids") or []) if str(u).strip()]
        sheet_nums = [str(s).strip() for s in (ed.get("sheet_nums") or []) if str(s).strip()]
        source_kind = str(ed.get("source_kind") or "").strip().lower()
        old_code = str(ed.get("old_code") or "").strip()
        old_name = str(ed.get("old_name") or "").strip()
        row_label = str(ed.get("row_label") or old_code or old_name or "Row")

        # Never push Dimensions back to CAD geometry
        if "dimensions" in changes:
            warnings.append("%s: Dimensions change is schedule-only (will not resize CAD geometry)." % row_label)

        # ---- 1. ROOMS & SPACES ----
        if kind == "spaces":
            for uid in uuids:
                h = get_obj_by_uuid(uid)
                if not h:
                    skipped_count += 1
                    continue
                lh = vs.GetLayer(h)
                lname = vs.GetLName(lh) if lh else ""
                if is_reserved_layer(lname):
                    warnings.append("%s: Skipped — on reserved layer '%s'." % (row_label, lname))
                    skipped_count += 1
                    continue
                for fk, new_val in changes.items():
                    pio_f = _SPACE_TO_PIO_FIELD.get(fk)
                    if not pio_f:
                        continue
                    old_val = str(vs.GetRField(h, "Space", pio_f) or "").strip()
                    nv = "" if new_val is None else str(new_val).strip()
                    actions.append({
                        "row": row_label,
                        "field": fk,
                        "before": old_val,
                        "after": nv,
                        "target": "Space PIO (%s) · %s" % (lname, pio_f),
                    })
                    if not dry_run:
                        vs.SetRField(h, "Space", pio_f, nv)
                        applied_count += 1
                if not dry_run:
                    try:
                        vs.ResetObject(h)
                    except Exception:
                        pass
            continue

        # ---- 2. DOORS & WINDOWS ----
        if kind == "openings":
            for uid in uuids:
                h = get_obj_by_uuid(uid)
                if not h:
                    skipped_count += 1
                    continue
                lh = vs.GetLayer(h)
                lname = vs.GetLName(lh) if lh else ""
                if is_reserved_layer(lname):
                    warnings.append("%s: Skipped — on reserved layer '%s'." % (row_label, lname))
                    skipped_count += 1
                    continue
                pio_rec = ""
                try:
                    if int(vs.NumRecords(h)) > 0:
                        pio_rec = str(vs.GetName(vs.GetRecord(h, 1)) or "")
                except Exception:
                    pass
                if not pio_rec:
                    skipped_count += 1
                    continue
                for fk, new_val in changes.items():
                    pio_f = _OPENING_TO_PIO_FIELD.get(fk)
                    if not pio_f:
                        continue
                    old_val = str(vs.GetRField(h, pio_rec, pio_f) or "").strip()
                    nv = "" if new_val is None else str(new_val).strip()
                    actions.append({
                        "row": row_label,
                        "field": fk,
                        "before": old_val,
                        "after": nv,
                        "target": "%s PIO (%s) · %s" % (pio_rec, lname, pio_f),
                    })
                    if not dry_run:
                        vs.SetRField(h, pio_rec, pio_f, nv)
                        applied_count += 1
                if not dry_run:
                    try:
                        vs.ResetObject(h)
                    except Exception:
                        pass
            continue

        # ---- 3. FF&E SCHEDULE (Sheet-Layer Spec Sheets OR Symbols/PIOs) ----
        if source_kind == "sheet_layer" and sheet_nums:
            new_code = str(changes.get("code") or "").strip() if "code" in changes else ""
            new_name = str(changes.get("item_name") or "").strip() if "item_name" in changes else ""

            for sn in sheet_nums:
                slh = vs.GetLayerByName(sn)
                if not slh:
                    skipped_count += 1
                    continue
                tb_h = _find_sheet_title_block(slh)
                rec_target = tb_h or (get_obj_by_uuid(uuids[0]) if uuids else None)

                # A. Sheet Title + Title Block + on-page heading text when Code changes
                if "code" in changes and old_code and new_code and new_code != old_code:
                    st = _sheet_title(slh)
                    pat_code = re.compile(r"(?<![A-Za-z0-9._])" + re.escape(old_code) + r"(?![A-Za-z0-9._])")
                    if pat_code.search(st):
                        new_st = pat_code.sub(new_code, st)
                        actions.append({
                            "row": row_label,
                            "field": "code",
                            "before": st,
                            "after": new_st,
                            "target": "Sheet %s Title & Title Block" % sn,
                        })
                        if not dry_run:
                            try:
                                vs.SetObjectVariableString(slh, 159, new_st)
                            except Exception:
                                pass
                            if tb_h:
                                try:
                                    vs.SetRField(tb_h, "Title Block Sheet Data", "Sheet Title", new_st)
                                    vs.ResetObject(tb_h)
                                except Exception:
                                    pass
                            applied_count += 1
                    # Update exact on-page heading text matching old_code
                    pr = _sheet_page_rect(slh)
                    th = vs.FInLayer(slh)
                    while th:
                        if _type(th) == T_TEXT and _bbox_on_page(_bbox(th), pr):
                            tx = str(vs.GetText(th) or "").strip()
                            if tx == old_code:
                                actions.append({
                                    "row": row_label,
                                    "field": "code",
                                    "before": tx,
                                    "after": new_code,
                                    "target": "Sheet %s Heading Text" % sn,
                                })
                                if not dry_run:
                                    vs.SetText(th, new_code)
                                    applied_count += 1
                        th = vs.NextObj(th)

                # B. On-page descriptive text when Name changes
                if "item_name" in changes and old_name and new_name != old_name:
                    pr = _sheet_page_rect(slh)
                    th = vs.FInLayer(slh)
                    while th:
                        if _type(th) == T_TEXT and _bbox_on_page(_bbox(th), pr):
                            tx_clean = re.sub(r"\s{2,}", " ", re.sub(r"[\r\n]+", " ", str(vs.GetText(th) or "").strip()))
                            if tx_clean == old_name:
                                actions.append({
                                    "row": row_label,
                                    "field": "item_name",
                                    "before": old_name,
                                    "after": new_name,
                                    "target": "Sheet %s Description Text" % sn,
                                })
                                if not dry_run:
                                    vs.SetText(th, new_name)
                                    applied_count += 1
                                break
                        th = vs.NextObj(th)

                # C. Persist ALL edited FF&E metadata cleanly into DDOCK_FFE_Data record on the sheet
                if rec_target:
                    cur_rec = _read_ddock_ffe_record(rec_target)
                    for fk, nv_raw in changes.items():
                        rf = _FFE_TO_DDOCK_FIELD.get(fk)
                        if not rf:
                            continue
                        nv = "" if nv_raw is None else str(nv_raw).strip()
                        actions.append({
                            "row": row_label,
                            "field": fk,
                            "before": cur_rec.get(rf, ""),
                            "after": nv,
                            "target": "Sheet %s · %s.%s" % (sn, _DDOCK_FFE_REC, rf),
                        })
                        if not dry_run:
                            try:
                                vs.SetRecord(rec_target, _DDOCK_FFE_REC)
                                vs.SetRField(rec_target, _DDOCK_FFE_REC, rf, nv)
                                applied_count += 1
                            except Exception:
                                pass

            # D. Cross-reference callout check on OTHER sheets when Code changes
            if "code" in changes and old_code and new_code and new_code != old_code:
                xrefs = _find_cross_ref_callouts(old_code, set(sheet_nums))
                pat_code = re.compile(r"(?<![A-Za-z0-9._])" + re.escape(old_code) + r"(?![A-Za-z0-9._])")
                for xr in xrefs:
                    cross_refs_found.append({
                        "sheet": xr["sheet"],
                        "old_code": old_code,
                        "new_code": new_code,
                        "text": xr["text"],
                    })
                    if update_cross_refs and not dry_run:
                        try:
                            orig_ct = str(vs.GetRField(xr["handle"], "Callout", "Text") or "")
                            new_ct = pat_code.sub(new_code, orig_ct)
                            vs.SetRField(xr["handle"], "Callout", "Text", new_ct)
                            vs.ResetObject(xr["handle"])
                            applied_count += 1
                        except Exception:
                            pass
        else:
            # Placed FF&E Symbols / PIOs / Groups on Design Layers -> attach/update DDOCK_FFE_Data
            for uid in uuids:
                h = get_obj_by_uuid(uid)
                if not h:
                    skipped_count += 1
                    continue
                lh = vs.GetLayer(h)
                lname = vs.GetLName(lh) if lh else ""
                if is_reserved_layer(lname):
                    warnings.append("%s: Skipped — on reserved layer '%s'." % (row_label, lname))
                    skipped_count += 1
                    continue
                cur_rec = _read_ddock_ffe_record(h)
                for fk, nv_raw in changes.items():
                    rf = _FFE_TO_DDOCK_FIELD.get(fk)
                    if not rf:
                        continue
                    nv = "" if nv_raw is None else str(nv_raw).strip()
                    actions.append({
                        "row": row_label,
                        "field": fk,
                        "before": cur_rec.get(rf, ""),
                        "after": nv,
                        "target": "%s (%s) · %s.%s" % (type_name(_type(h)), lname, _DDOCK_FFE_REC, rf),
                    })
                    if not dry_run:
                        try:
                            vs.SetRecord(h, _DDOCK_FFE_REC)
                            vs.SetRField(h, _DDOCK_FFE_REC, rf, nv)
                            applied_count += 1
                        except Exception:
                            pass
                if not dry_run:
                    try:
                        vs.ResetObject(h)
                    except Exception:
                        pass

    if not dry_run:
        try:
            vs.ReDrawAll()
        except Exception:
            pass

    return {
        "dry_run": dry_run,
        "kind": kind,
        "actions_count": len(actions),
        "applied_count": applied_count,
        "skipped_count": skipped_count,
        "actions": actions[:200],
        "cross_refs": cross_refs_found[:50],
        "warnings": warnings[:50],
    }


# ---------------------------------------------------------------------------
# Project Bill of Quantities (BoQ) & Cost Takeoff Aggregator
# ---------------------------------------------------------------------------
@command("boq_takeoff", mutating=False)
def cmd_boq_takeoff(p):
    """Compile a full project Bill of Quantities (Architectural, Openings, Finishes, FF&E & Millwork)."""
    include_existing = bool(p.get("include_existing", False))
    mmf = doc_to_mm(1.0) or 1.0
    m_per_u = mmf / 1000.0
    m2_per_u2 = m_per_u * m_per_u

    items = []
    # ---- Section 01: Architectural Elements (Walls, Slabs, Roofs on Design Layers) ----
    wall_by_cls = {}
    slab_by_cls = {}
    opening_groups = {}

    for lh in _all_layers():
        lname = vs.GetLName(lh) or ""
        try:
            if int(vs.GetObjectVariableInt(lh, 154)) == 2:
                continue
        except Exception:
            continue
        if not include_existing and is_reserved_layer(lname):
            continue
        h = vs.FInLayer(lh)
        while h:
            try:
                t = _type(h)
                cl = vs.GetClass(h) or "None"
                if t == T_WALL:
                    l_u = 0.0
                    h_u = 0.0
                    try:
                        p1, p2 = vs.GetSegPt1(h), vs.GetSegPt2(h)
                        l_u = ((p2[0] - p1[0]) ** 2 + (p2[1] - p1[1]) ** 2) ** 0.5
                    except Exception:
                        b = _bbox(h)
                        l_u = max(abs(b[2] - b[0]), abs(b[3] - b[1]))
                    try:
                        h_u = float(vs.HHeight(h) or 0.0)
                    except Exception:
                        h_u = 0.0
                    len_m = l_u * m_per_u
                    h_m = h_u * m_per_u
                    area_m2 = (len_m * h_m) if h_m >= 0.3 else 0.0
                    e = wall_by_cls.setdefault(cl, {"len_m": 0.0, "area_m2": 0.0, "count": 0})
                    e["len_m"] += len_m
                    e["area_m2"] += area_m2
                    e["count"] += 1
                elif t == T_PARAMETRIC:
                    rn = str(vs.GetName(vs.GetRecord(h, 1)) or "") if int(vs.NumRecords(h)) > 0 else ""
                    if rn in ("Slab", "Roof Face", "Roof"):
                        a_u2 = 0.0
                        try:
                            a_u2 = float(vs.ObjAreaN(h) or 0.0)
                        except Exception:
                            b = _bbox(h)
                            a_u2 = abs(b[2] - b[0]) * abs(b[3] - b[1])
                        key = "%s — %s" % (rn, cl)
                        e = slab_by_cls.setdefault(key, {"area_m2": 0.0, "count": 0})
                        e["area_m2"] += a_u2 * m2_per_u2
                        e["count"] += 1
                    elif rn in ("Door", "Window", "Door CW", "Window CW"):
                        tag = str(vs.GetRField(h, rn, "IDLabel") or "").strip()
                        w_s = str(vs.GetRField(h, rn, "Width") or "").strip()
                        h_s = str(vs.GetRField(h, rn, "Height") or "").strip()
                        fr = str(vs.GetRField(h, rn, "FireRating") or "").strip()
                        ok = (rn, w_s, h_s, fr)
                        og = opening_groups.setdefault(ok, {"kind": rn, "w": w_s, "h": h_s, "fr": fr, "tags": [], "qty": 0})
                        og["qty"] += 1
                        if tag and tag not in og["tags"] and len(og["tags"]) < 8:
                            og["tags"].append(tag)
            except Exception:
                pass
            h = vs.NextObj(h)

    idx_arch = 1
    for cl, st in sorted(wall_by_cls.items()):
        if st["area_m2"] > 0.05:
            items.append({
                "section": "01 Architectural",
                "code": "ARC-W%02d" % idx_arch,
                "description": "Walls — %s (%d walls, %.1f lm)" % (cl, st["count"], st["len_m"]),
                "unit": "m²",
                "qty": round(st["area_m2"], 2),
                "waste_pct": 5.0,
                "unit_rate": None,
                "source": "Design Layers",
            })
        elif st["len_m"] > 0.05:
            items.append({
                "section": "01 Architectural",
                "code": "ARC-W%02d" % idx_arch,
                "description": "Walls — %s (%d walls)" % (cl, st["count"]),
                "unit": "lm",
                "qty": round(st["len_m"], 2),
                "waste_pct": 5.0,
                "unit_rate": None,
                "source": "Design Layers",
            })
        idx_arch += 1

    idx_slab = 1
    for sk, st in sorted(slab_by_cls.items()):
        if st["area_m2"] > 0.05:
            items.append({
                "section": "01 Architectural",
                "code": "ARC-S%02d" % idx_slab,
                "description": "%s (%d elements)" % (sk, st["count"]),
                "unit": "m²",
                "qty": round(st["area_m2"], 2),
                "waste_pct": 5.0,
                "unit_rate": None,
                "source": "Design Layers",
            })
            idx_slab += 1

    # ---- Section 02: Doors & Windows ----
    idx_op = 1
    for _ok, og in sorted(opening_groups.items(), key=lambda kv: (kv[1]["kind"], -kv[1]["qty"])):
        dim_part = ("%s × %s" % (og["w"], og["h"])) if (og["w"] and og["h"]) else ""
        fr_part = (" · Fire %s" % og["fr"]) if og["fr"] else ""
        desc = "%s %s%s" % (og["kind"], dim_part, fr_part)
        items.append({
            "section": "02 Openings",
            "code": (og["tags"][0] if len(og["tags"]) == 1 else ("OP-%02d" % idx_op)),
            "description": desc.strip(),
            "unit": "pcs",
            "qty": og["qty"],
            "waste_pct": 0.0,
            "unit_rate": None,
            "source": "Design Layers",
        })
        idx_op += 1

    # ---- Section 03: Room Finishes (Design Layers) ----
    try:
        fin_res = cmd_room_finish_takeoff({"include_existing": include_existing})
        idx_fin = 1
        for r in (fin_res.get("rollup") or []):
            q = float(r.get("gross_qty") or r.get("net_qty") or 0.0)
            if q <= 0.0:
                continue
            items.append({
                "section": "03 Finishes",
                "code": "FIN-%02d" % idx_fin,
                "description": "%s — %s" % (r.get("surface") or "Finish", r.get("material") or "Unspecified"),
                "unit": r.get("unit") or "m²",
                "qty": round(float(r.get("net_qty") or q), 2),
                "waste_pct": float(r.get("waste_pct") or 10.0),
                "unit_rate": None,
                "source": "Design Layers",
            })
            idx_fin += 1
    except Exception:
        pass

    # ---- Section 04: FF&E & Millwork (Sheet Layers) ----
    try:
        ffe_res = cmd_ffe_schedule({"sheet_layer": "__all_sheets__", "include_existing": include_existing, "auto_generate_codes": False})
        for r in (ffe_res.get("schedule") or []):
            code = r.get("code") or ""
            nm = r.get("item_name") or ""
            dims = r.get("dimensions") or ""
            fin = r.get("finish") or ""
            desc_parts = [p for p in (nm, dims, fin) if p]
            items.append({
                "section": "04 FF&E & Millwork",
                "code": code,
                "description": " · ".join(desc_parts) if desc_parts else (r.get("layer") or "FF&E Item"),
                "unit": "pcs",
                "qty": int(r.get("qty") or 1),
                "waste_pct": 0.0,
                "unit_rate": r.get("unit_cost"),
                "source": r.get("layer") or "Sheet Layers",
            })
    except Exception:
        pass

    sections_summary = {}
    for it in items:
        s = it["section"]
        se = sections_summary.setdefault(s, {"section": s, "line_count": 0, "priced_count": 0, "subtotal": 0.0})
        se["line_count"] += 1
        if it.get("unit_rate") is not None:
            se["priced_count"] += 1
            bill_q = float(it["qty"]) * (1.0 + float(it.get("waste_pct") or 0.0) / 100.0)
            se["subtotal"] = round(se["subtotal"] + bill_q * float(it["unit_rate"]), 2)

    vw_reports = _scan_vw_reports()
    return {
        "doc_name": vs.GetFName() or "",
        "item_count": len(items),
        "items": items,
        "sections": [sections_summary[k] for k in sorted(sections_summary.keys())],
        "vw_reports": vw_reports,
    }


def _classify_vw_report(name):
    low = (name or "").lower()
    if any(k in low for k in ("boq", "quantit", "takeoff", "take-off", "take off", "cost", "budget", "material", "area", "volume")):
        return "quantities"
    if any(k in low for k in ("ff&e", "ffe", "furnit", "meubil")):
        return "ffe"
    if any(k in low for k in ("millwork", "joinery", "cabinet", "maatwerk")):
        return "millwork"
    if any(k in low for k in ("finish", "afwerk")):
        return "finishes"
    if any(k in low for k in ("room", "space", "ruimte")):
        return "rooms"
    if any(k in low for k in ("door", "window", "deur", "raam", "kozijn", "opening")):
        return "openings"
    return "report"


def _scan_vw_reports():
    """List generated Vectorworks Reports (Worksheet resources) anywhere in the Resource Manager."""
    out = []
    try:
        lid, count = vs.BuildResourceList(18, 0, "")
        for i in range(1, int(count) + 1):
            nm = str(vs.GetNameFromResourceList(lid, i) or "").strip()
            if not nm:
                continue
            ws = vs.GetObject(nm)
            if not ws:
                continue
            rows, cols = vs.GetWSRowColumnCount(ws)
            rows, cols = int(rows), int(cols)
            has_db = False
            for r in range(1, min(rows, 50) + 1):
                try:
                    if vs.IsWSDatabaseRow(ws, r):
                        has_db = True
                        break
                except Exception:
                    pass
            placed = False
            try:
                placed = bool(vs.GetWSImage(ws))
            except Exception:
                pass
            out.append({
                "name": nm,
                "category": _classify_vw_report(nm),
                "rows": rows,
                "cols": cols,
                "has_database": has_db,
                "placed": placed,
            })
    except Exception:
        pass
    return out


def _parse_float_safe(txt, val=None):
    if val is not None:
        try:
            return float(val)
        except Exception:
            pass
    s = str(txt or "").strip()
    if not s:
        return None
    m = re.search(r"(-?[0-9]+(?:[.,][0-9]+)?)", s.replace(" ", ""))
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", "."))
    except Exception:
        return None


@command("import_vw_report", mutating=False)
def cmd_import_vw_report(p):
    """Read a generated Vectorworks Report (Worksheet resource) and parse its rows into structured Quantities items."""
    name = str(p.get("name") or "").strip()
    if not name:
        raise ValueError("name is required")
    ws = vs.GetObject(name)
    if not ws or _type(ws) != 18:
        raise ValueError("No Vectorworks report/worksheet named '%s'" % name)
    if p.get("recalculate", True):
        try:
            vs.RecalculateWS(ws)
        except Exception:
            pass

    rows_n, cols_n = vs.GetWSRowColumnCount(ws)
    rows_n, cols_n = min(int(rows_n), 500), min(int(cols_n), 40)

    # Extract raw rows (expanding Database subrows automatically)
    flat_rows = []
    for r in range(1, rows_n + 1):
        is_db = False
        try:
            is_db = bool(vs.IsWSDatabaseRow(ws, r))
        except Exception:
            pass
        if is_db:
            sub_cnt = 0
            try:
                sub_cnt = int(vs.GetWSSubrowCount(ws, r))
            except Exception:
                pass
            for sub in range(1, min(sub_cnt, 500) + 1):
                row_cells = []
                for c in range(1, cols_n + 1):
                    txt = str(vs.GetWSSubrowCellString(ws, r, c, sub) or "").strip()
                    val = None
                    try:
                        if vs.IsWSSubrowCellNumber(ws, r, c, sub):
                            val = float(vs.GetWSSubrowCellValue(ws, r, c, sub))
                    except Exception:
                        pass
                    row_cells.append((txt, val))
                if any(t for t, _ in row_cells):
                    flat_rows.append(("sub", row_cells))
        else:
            row_cells = []
            for c in range(1, cols_n + 1):
                txt = str(vs.GetWSCellString(ws, r, c) or "").strip()
                val = None
                try:
                    if vs.IsWSCellNumber(ws, r, c):
                        val = float(vs.GetWSCellValue(ws, r, c))
                except Exception:
                    pass
                row_cells.append((txt, val))
            if any(t for t, _ in row_cells):
                flat_rows.append(("row", row_cells))

    if not flat_rows:
        return {"name": name, "item_count": 0, "items": [], "headers": []}

    # Detect header row (first non-empty row with >=2 text cells, preferring one with recognizable column names)
    hdr_idx = 0
    hdr_kw = ("code", "id", "mark", "name", "desc", "item", "material", "qty", "count", "area", "length", "volume", "unit", "price", "cost", "rate", "finish", "room", "layer")
    best_score = -1
    for i, (rk, rcells) in enumerate(flat_rows[:8]):
        if rk == "sub":
            break
        texts = [t.lower() for t, _ in rcells if t]
        if len(texts) < 2:
            continue
        sc = sum(1 for t in texts if any(k in t for k in hdr_kw))
        if sc > best_score:
            best_score = sc
            hdr_idx = i

    headers = [t for t, _ in flat_rows[hdr_idx][1]]
    low_h = [h.lower() for h in headers]

    def _find_col(keys):
        for k in keys:
            for ci, h in enumerate(low_h):
                if k in h:
                    return ci
        return -1

    c_code = _find_col(("code", "mark", "tag", "id", "nummer", "no."))
    c_desc = _find_col(("description", "omschrijving", "item", "name", "material", "finish", "type", "symbol"))
    c_qty = _find_col(("qty", "quantity", "count", "amount", "aantal", "area", "oppervlak", "length", "lengte", "volume", "m2", "m²"))
    c_unit = _find_col(("unit", "eenheid"))
    c_rate = _find_col(("unit price", "unit cost", "unit rate", "rate", "price", "cost", "prijs"))

    # Infer unit from quantity header if no explicit unit column
    default_unit = "pcs"
    if c_qty >= 0:
        qh = low_h[c_qty]
        if any(k in qh for k in ("area", "m2", "m²", "sq", "oppervlak")):
            default_unit = "m²"
        elif any(k in qh for k in ("len", "perim", "lm", "m1")):
            default_unit = "lm"
        elif any(k in qh for k in ("vol", "m3", "m³")):
            default_unit = "m³"

    items = []
    sec_name = "00 VW Report · %s" % name
    for rk, rcells in flat_rows[hdr_idx + 1:]:
        texts = [t for t, _ in rcells]
        if all(not t for t in texts):
            continue
        # Skip obvious summary/total footer rows
        first_txt = next((t.lower() for t in texts if t), "")
        if first_txt.startswith(("total", "subtotal", "sum", "totaal")):
            continue

        code = texts[c_code] if (c_code >= 0 and c_code < len(texts)) else ""
        if c_desc >= 0 and c_desc < len(texts):
            desc = texts[c_desc]
        else:
            desc = " · ".join([t for ci, t in enumerate(texts) if t and ci not in (c_code, c_qty, c_unit, c_rate)][:3])
        if not desc and not code:
            continue

        qty_val = 1.0
        if c_qty >= 0 and c_qty < len(rcells):
            qf = _parse_float_safe(rcells[c_qty][0], rcells[c_qty][1])
            if qf is not None:
                qty_val = round(qf, 2)

        unit = (texts[c_unit] if (c_unit >= 0 and c_unit < len(texts) and texts[c_unit]) else default_unit)
        rate_val = None
        if c_rate >= 0 and c_rate < len(rcells):
            rf = _parse_float_safe(rcells[c_rate][0], rcells[c_rate][1])
            if rf is not None:
                rate_val = round(rf, 2)

        items.append({
            "section": sec_name,
            "code": code,
            "description": desc or code,
            "unit": unit,
            "qty": qty_val,
            "waste_pct": 0.0,
            "unit_rate": rate_val,
            "source": "VW Report: %s" % name,
        })

    return {
        "name": name,
        "headers": headers,
        "item_count": len(items),
        "items": items,
    }
