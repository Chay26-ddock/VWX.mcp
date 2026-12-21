"""Architectural, NL-SfB classing, audit, text translation, and viewport commands (15 commands).

Strictly Python 3.9.2 compatible and stdlib-only.
"""
import re
import vs

try:
    from .vw_utils import (
        CTX,
        MAX_DEPTH,
        T_DIM,
        T_GROUP,
        T_POLYLINE,
        T_TEXT,
        T_VIEWPORT,
        VP_ANNOTATION,
        VP_CACHE,
        VP_DETAIL_MAP,
        VP_RENDER_MAP,
        VP_SCALE_VAR,
        VP_VIEW_MAP,
        _STYLE_DIM,
        _STYLE_SHAPE,
        _STYLE_TYPES,
        _all_layers,
        _bbox,
        _by_class,
        _class_list,
        _colour_name,
        _nl,
        _pen_rgb8,
        _rgb16,
        _style_attrs,
        _type,
        _var_diff,
        _var_dump,
        _vp_cache,
        _vp_find,
        _vp_info,
        _vp_list,
        _vp_scale,
        _walk_all,
        command,
        get_obj_by_uuid,
        get_uuid,
        guard_layer,
        is_reserved_layer,
        is_reserved_where,
        type_name,
    )
    from .cmd_scene import cmd_read_window
except ImportError:
    from vw_utils import (
        CTX,
        MAX_DEPTH,
        T_DIM,
        T_GROUP,
        T_POLYLINE,
        T_TEXT,
        T_VIEWPORT,
        VP_ANNOTATION,
        VP_CACHE,
        VP_DETAIL_MAP,
        VP_RENDER_MAP,
        VP_SCALE_VAR,
        VP_VIEW_MAP,
        _STYLE_DIM,
        _STYLE_SHAPE,
        _STYLE_TYPES,
        _all_layers,
        _bbox,
        _by_class,
        _class_list,
        _colour_name,
        _nl,
        _pen_rgb8,
        _rgb16,
        _style_attrs,
        _type,
        _var_diff,
        _var_dump,
        _vp_cache,
        _vp_find,
        _vp_info,
        _vp_list,
        _vp_scale,
        _walk_all,
        command,
        get_obj_by_uuid,
        get_uuid,
        guard_layer,
        is_reserved_layer,
        is_reserved_where,
        type_name,
    )
    from cmd_scene import cmd_read_window

_LETTERS3 = re.compile(r"[^\W\d_]{3,}", re.UNICODE)


@command("setup_class")
def cmd_setup_class(p):
    """Create/style a class with pen weight (mm), pen/fill RGB, fill mode, line style, Use Graphic at Creation."""
    name = str(p.get("class_name") or p.get("name") or "")
    if not name:
        raise ValueError("class_name (or name) is required")
    have = _class_list()
    created = name not in have
    if not created and not p.get("overwrite", False):
        return {
            "class": name,
            "created": False,
            "skipped": "already exists (pass overwrite=True to restyle)",
        }
    CTX.ensure_class(name)
    if p.get("pen_weight_mm") is not None:
        vs.SetClLW(name, int(round(float(p["pen_weight_mm"]) / 0.0254)))
    if p.get("pen_rgb"):
        vs.SetClPenFore(name, _rgb16(p["pen_rgb"]))
    fill = p.get("fill")
    if fill == "none":
        vs.SetClFPat(name, 0)
    elif fill == "solid":
        vs.SetClFPat(name, 1)
        if p.get("fill_rgb"):
            vs.SetClFillFore(name, _rgb16(p["fill_rgb"]))
    if p.get("line_style_index") is not None:
        vs.SetClLSN(name, int(p["line_style_index"]))
    vs.SetClUseGraphic(name, bool(p.get("use_graphic", True)))
    CTX.changed = True
    return {"class": name, "created": created}


@command("class_usage", mutating=False)
def cmd_class_usage(p):
    """Count every class's usage split between layer objects (incl. groups) and symbol definitions."""
    names = _class_list()
    use = {n: {"layer_objects": 0, "symdef_objects": 0, "types": {}} for n in names}
    use.setdefault("None", {"layer_objects": 0, "symdef_objects": 0, "types": {}})
    unlisted = {}

    def visit(h, where, depth):
        cl = vs.GetClass(h) or "None"
        e = use.get(cl)
        if e is None:
            e = unlisted.setdefault(cl, {"layer_objects": 0, "symdef_objects": 0, "types": {}})
        key = "symdef_objects" if where.startswith("symdef:") else "layer_objects"
        e[key] += 1
        tn = type_name(_type(h))
        e["types"][tn] = e["types"].get(tn, 0) + 1

    _walk_all(visit)
    use.update(unlisted)
    return {
        "class_count": len(names),
        "classes": names,
        "usage": use,
        "unlisted_in_use": sorted(unlisted),
    }


@command("reclass")
def cmd_reclass(p):
    """Rename or merge classes across the whole document (layers, groups, symdefs). dry_run=True default."""
    mapping = p.get("mapping") or {}
    dry = bool(p.get("dry_run", True))
    plan, done = [], []
    existing = _class_list()
    low = {n.lower(): n for n in existing}
    for old, new in mapping.items():
        if old not in existing:
            plan.append({"old": old, "new": new, "action": "skip (old class not found)"})
            continue
        if old == new:
            plan.append({"old": old, "new": new, "action": "skip (same)"})
            continue
        twin = low.get(new.lower()) if new != "None" else "None"
        # A case-only rename ("Wall" -> "WALL") finds the old class itself: that is a rename, not
        # a merge (merging would move its objects to None when the class is deleted).
        action = "rename" if twin is None or twin == old else "merge"
        plan.append({"old": old, "new": new, "action": action})
        if dry:
            continue
        if action == "rename":
            vs.RenameClass(old, new)
            existing = _class_list()
            low = {n.lower(): n for n in existing}
            done.append({"old": old, "new": new, "action": "renamed"})
        else:
            target = twin
            moved = [0]
            held = [0]

            def visit(h, where, depth, old_c=old, tgt=target, cnt=moved, kept=held):
                if (vs.GetClass(h) or "None") != old_c:
                    return
                if is_reserved_where(where):
                    kept[0] += 1
                    return
                vs.SetClass(h, tgt)
                cnt[0] += 1

            _walk_all(visit)
            # DelClass would move objects still in the class to None, including the protected
            # existing-situation layer's objects; keep the class while anything still uses it.
            if not held[0]:
                vs.DelClass(old)
            existing = _class_list()
            low = {n.lower(): n for n in existing}
            done.append({
                "old": old,
                "new": target,
                "action": "merged",
                "objects_moved": moved[0],
                "kept_on_reserved_layer": held[0],
                "old_class_deleted": old not in existing,
            })
    if not dry and done:
        CTX.changed = True
    return {"dry_run": dry, "plan": plan, "done": done, "classes_after": _class_list()}


@command("reclass_map")
def cmd_reclass_map(p):
    """Type-aware class merge rules [{from, to, types?}] + optional delete_from. dry_run=True default."""
    dry = bool(p.get("dry_run", True))
    rules = {}
    for r in p.get("rules", []):
        rules.setdefault(r["from"], []).append((set(r.get("types") or []), r["to"]))
    if not dry:
        existing = set(_class_list())
        for lst in rules.values():
            for _types, to in lst:
                if to not in existing and to != "None":
                    CTX.ensure_class(to)
                    existing.add(to)

    moved, unmatched = {}, {}

    def visit(h, where, depth):
        if is_reserved_where(where):
            return
        cl = vs.GetClass(h) or "None"
        lst = rules.get(cl)
        if not lst:
            return
        tn = type_name(_type(h))
        target = None
        for types, to in lst:
            if not types:
                target = target or to
            elif tn in types:
                target = to
                break
        if target is None:
            unmatched[cl] = unmatched.get(cl, 0) + 1
            return
        k = "%s -> %s" % (cl, target)
        moved[k] = moved.get(k, 0) + 1
        if not dry:
            vs.SetClass(h, target)

    _walk_all(visit)
    delete_from = list(p.get("delete_from") or [])
    still = {}
    if delete_from:
        def visit2(h, where, depth):
            cl = vs.GetClass(h) or "None"
            if cl in delete_from:
                still[cl] = still.get(cl, 0) + 1
        _walk_all(visit2)

    deleted, failed = [], {}
    if not dry:
        for cn in delete_from:
            if cn in _class_list() and not still.get(cn):
                try:
                    vs.DelClass(cn)
                    if cn not in _class_list():
                        deleted.append(cn)
                    else:
                        failed[cn] = "still listed after DelClass"
                except Exception as e:
                    failed[cn] = str(e)[:60]
        if moved or deleted:
            CTX.changed = True
    return {
        "dry_run": dry,
        "moved": moved,
        "unmatched": unmatched,
        "still_in_use": still,
        "deleted": deleted,
        "delete_failed": failed,
        "classes_after": _class_list(),
    }


@command("color_scan", mutating=False)
def cmd_color_scan(p):
    """Scan pen colours (red/green/black/other) of linework grouped by class, type, and location."""
    types = set(p.get("types") or ["line", "polyline", "polygon", "arc", "rectangle"])
    agg, samples = {}, {}

    def visit(h, where, depth):
        tn = type_name(_type(h))
        if tn not in types:
            return
        c = _pen_rgb8(h)
        cname = _colour_name(c)
        cl = vs.GetClass(h) or "None"
        place = "symdef" if where.startswith("symdef:") else "layer"
        key = "%s|%s|%s|%s" % (cname, cl, tn, place)
        agg[key] = agg.get(key, 0) + 1
        if cname in ("red", "green"):
            s = samples.setdefault(key, [])
            if len(s) < 4:
                try:
                    s.append({"rgb": list(c), "b": [round(v, 0) for v in _bbox(h)], "where": where[:40]})
                except Exception:
                    pass

    _walk_all(visit)
    return {"agg": agg, "samples": samples}


@command("class_by_colour")
def cmd_class_by_colour(p):
    """Reassign linework of given pen colours on one layer into target class. dry_run=True default."""
    layer = str(p["layer"])
    guard_layer(layer)
    want = set(p.get("colours") or p.get("colors") or ["red", "green"])
    types = set(p.get("types") or ["line", "polyline", "polygon", "arc", "rectangle"])
    to = str(p.get("to") or p.get("target_class") or "")
    if not to:
        raise ValueError("to (target class) is required")
    dry = bool(p.get("dry_run", True))
    if not dry:
        CTX.ensure_class(to)
    res, done = {}, [0]

    def visit(h, where, depth):
        if where != "layer:" + layer:
            return
        tn = type_name(_type(h))
        if tn not in types:
            return
        c = _pen_rgb8(h)
        cname = _colour_name(c)
        if cname not in want:
            return
        k = "%s|%s|%s" % (cname, vs.GetClass(h) or "None", tn)
        res[k] = res.get(k, 0) + 1
        if not dry:
            vs.SetClass(h, to)
            if p.get("by_class"):
                try:
                    vs.SetPenColorByClass(h)
                    vs.SetLWByClass(h)
                    vs.SetLSByClass(h)
                except Exception as e:
                    res["by_class_error"] = str(e)[:60]
            done[0] += 1

    _walk_all(visit, include_symdefs=False)
    if not dry and done[0] > 0:
        CTX.changed = True
    return {"dry_run": dry, "moved": done[0], "detail": res, "to": to}


def _class_style_run(p, apply_changes):
    only = set(p.get("classes") or [])
    skip = set(p.get("exclude_classes") or ["None"])
    layers = set(p.get("layers") or [])
    with_symdefs = bool(p.get("include_symdefs", False))
    per_class = {}
    tot = {"objects_checked": 0, "objects_changed": 0, "errors": 0}

    def one(h, cl):
        t = _type(h)
        if t not in _STYLE_TYPES:
            return
        tot["objects_checked"] += 1
        e = per_class.setdefault(cl, {"objects": 0, "overridden": 0, "attrs": {}})
        e["objects"] += 1
        touched = False
        for label, is_fn, set_fn in _style_attrs(h, t, cl):
            if _by_class(is_fn, h) is False:
                e["attrs"][label] = e["attrs"].get(label, 0) + 1
                touched = True
                if apply_changes:
                    try:
                        getattr(vs, set_fn)(h)
                    except Exception:
                        tot["errors"] += 1
        if t in _STYLE_SHAPE + (T_POLYLINE,) + _STYLE_DIM:
            try:
                pen, fill = vs.GetOpacityByClassN(h)
                if not (pen and fill):
                    e["attrs"]["opacity"] = e["attrs"].get("opacity", 0) + 1
                    touched = True
                    if apply_changes:
                        vs.SetOpacityByClassN(h, True, True)
            except Exception:
                pass
        if touched:
            e["overridden"] += 1
            tot["objects_changed"] += 1

    def rec(h, depth):
        while h:
            try:
                t = _type(h)
                cl = vs.GetClass(h) or "None"
                if cl not in skip and (not only or cl in only):
                    one(h, cl)
                if (t == T_GROUP or t in _STYLE_DIM) and depth < MAX_DEPTH:
                    rec(vs.FInGroup(h), depth + 1)
            except Exception:
                pass
            h = vs.NextObj(h)

    for lh in _all_layers():
        lname = vs.GetLName(lh) or "?"
        if not is_reserved_layer(lname) and (not layers or lname in layers):
            rec(vs.FInLayer(lh), 0)
    if with_symdefs:
        sd = vs.FSymDef()
        while sd:
            rec(vs.FInSymDef(sd), 0)
            sd = vs.NextSymDef(sd)
    if apply_changes and tot["objects_changed"]:
        CTX.changed = True
    rows = sorted(per_class.items(), key=lambda kv: -kv[1]["overridden"])
    return {
        "dry_run": not apply_changes,
        "totals": tot,
        "by_class": {k: v for k, v in rows},
    }


@command("class_style_audit", mutating=False)
def cmd_class_style_audit(p):
    """Audit which objects override their class graphics instead of using By Class."""
    return _class_style_run(p, False)


@command("class_style")
def cmd_class_style(p):
    """Enforce By Class graphics on objects (safe for symbols & unstyled text). dry_run=True default."""
    return _class_style_run(p, not bool(p.get("dry_run", True)))


@command("text_census", mutating=False)
def cmd_text_census(p):
    """Distinct text strings across layers (incl. groups) and symbol definitions with frequencies."""
    include_numeric = bool(p.get("include_numeric", False))
    max_items = int(p.get("max_items", 6000))
    uniq = {}
    tot = {"texts": 0, "empty": 0, "numeric_skipped": 0, "unreadable": 0}

    def visit(h, where, depth):
        if _type(h) != T_TEXT:
            return
        tot["texts"] += 1
        try:
            s = str(vs.GetText(h))
        except Exception:
            tot["unreadable"] += 1
            return
        key = _nl(s).strip()
        if not key:
            tot["empty"] += 1
            return
        if not include_numeric and not _LETTERS3.search(key):
            tot["numeric_skipped"] += 1
            return
        e = uniq.get(key)
        if e is None:
            e = uniq[key] = {"n": 0, "cls": {}, "where": where[:40]}
        e["n"] += 1
        cl = vs.GetClass(h) or "None"
        e["cls"][cl] = e["cls"].get(cl, 0) + 1

    _walk_all(visit, include_symdefs=bool(p.get("symdefs", True)))
    items = sorted(uniq.items(), key=lambda kv: (-kv[1]["n"], kv[0]))
    rows = []
    for key, e in items[:max_items]:
        top = max(e["cls"].items(), key=lambda kv: kv[1])[0]
        rows.append([key, e["n"], top, e["where"]])
    return {
        "totals": tot,
        "unique_listed": len(rows),
        "unique_total": len(uniq),
        "truncated": len(items) > max_items,
        "items": rows,
    }


@command("replace_text")
def cmd_replace_text(p):
    """Replace full or substring text across layers/groups/symdefs (skips reserved layer). dry_run=True default."""
    dry = bool(p.get("dry_run", True))
    full = {_nl(str(k)).strip(): str(v) for k, v in (p.get("mapping") or {}).items()}
    subs = [(str(k), str(v)) for k, v in (p.get("substrings") or {}).items() if k]
    hits = {k: 0 for k in full}
    sub_hits = {k: 0 for k, _ in subs}
    changed, errors, texts = [0], [], [0]

    def visit(h, where, depth):
        if _type(h) != T_TEXT or is_reserved_where(where):
            return
        texts[0] += 1
        try:
            s = str(vs.GetText(h))
        except Exception:
            return
        norm = _nl(s)
        key = norm.strip()
        new = None
        if key in full:
            hits[key] += 1
            lead = norm[: len(norm) - len(norm.lstrip())]
            trail = norm[len(norm.rstrip()) :]
            new = lead + full[key] + trail
        elif subs:
            cur = norm
            for k, v in subs:
                if k in cur:
                    sub_hits[k] += 1
                    cur = cur.replace(k, v)
            if cur != norm:
                new = cur
        if new is None or new == norm:
            return
        sep = "\r" if "\r" in s else None
        out = new.replace("\n", sep) if sep else new
        changed[0] += 1
        if not dry:
            try:
                vs.SetText(h, out)
            except Exception as e:
                errors.append("%s: %s" % (key[:40], str(e)[:60]))

    _walk_all(visit, include_symdefs=bool(p.get("symdefs", True)))
    if not dry and changed[0]:
        CTX.changed = True
    return {
        "dry_run": dry,
        "texts_seen": texts[0],
        "texts_changed": changed[0],
        "mapping_unused": [k for k, n in hits.items() if n == 0][:300],
        "mapping_unused_count": sum(1 for n in hits.values() if n == 0),
        "substring_hits": {k: n for k, n in sub_hits.items() if n},
        "errors": errors[:50],
    }


@command("vp_list", mutating=False)
def cmd_vp_list(p):
    """List viewports on a sheet layer with scale, crop bbox, annotation items, and optional cache scan."""
    layer = p.get("layer")
    if not layer:
        raise ValueError("layer (a sheet layer) is required")
    res = []
    for h in _vp_list(layer):
        info = _vp_info(h, bool(p.get("scan", False)))
        if p.get("cache"):
            for gt, gname in ((VP_CACHE, "cache"), (4, "group4")):
                try:
                    info[gname] = _vp_cache(h, gt, int(p.get("cache_items", 60)))
                except Exception as e:
                    info[gname] = {"error": str(e)[:80]}
        res.append(info)
    return {"layer": layer, "viewports": res}


@command("vp_source", mutating=False)
def cmd_vp_source(p):
    """Inspect what a viewport displays: crop bbox and per-layer visibility + objects touching the crop."""
    vp = _vp_find(p.get("layer"), p.get("viewport"))
    crop = vs.GetVPCropObject(vp)
    cb = [round(v, 2) for v in _bbox(crop)] if crop else _bbox(vp)
    cap = int(p.get("max_items", 80))
    layers = []
    for lh in _all_layers():
        name = vs.GetLName(lh) or ""
        try:
            ok, vis = vs.GetVPLayerVisibility(vp, lh)
        except Exception as e:
            ok, vis = False, "err %s" % str(e)[:40]
        rec = {"layer": name, "vis": vis, "scale": float(vs.GetLScale(lh))}
        if ok and (vis == 0 or not p.get("only_visible", True)):
            try:
                rw = cmd_read_window({
                    "windows": [cb],
                    "layers": [name],
                    "skip_class_contains": p.get("skip_class_contains", []),
                })
                rec["found"] = rw.get("found")
                by = {}
                for it in rw.get("items", []):
                    k = "%s|%s" % (it["c"], it["t"])
                    by[k] = by.get(k, 0) + 1
                rec["by_class_type"] = by
                if rec["found"] and rec["found"] <= cap:
                    rec["items"] = rw.get("items")
            except Exception as e:
                rec["error"] = str(e)[:80]
        layers.append(rec)
    return {"viewport": vs.GetName(vp) or get_uuid(vp), "crop": cb, "layers": layers}


def _compute_auto_crop_bbox(vis_layers, auto_crop_uuids, margin):
    """Compute tight model-space union bbox from specific uuids or visible design layers."""
    box = None

    def grow(b):
        nonlocal box
        if box is None:
            box = list(b)
        else:
            box[0] = min(box[0], b[0])
            box[1] = min(box[1], b[1])
            box[2] = max(box[2], b[2])
            box[3] = max(box[3], b[3])

    if auto_crop_uuids:
        for u in auto_crop_uuids:
            h = get_obj_by_uuid(u)
            grow(_bbox(h))
    else:
        layer_filter = set(vis_layers) if vis_layers is not None else None
        for lh in _all_layers():
            ln = vs.GetLName(lh) or ""
            try:
                if int(vs.GetObjectVariableInt(lh, 154)) == 2:
                    continue
            except Exception:
                pass
            if layer_filter is not None and ln not in layer_filter:
                continue
            h = vs.FInLayer(lh)
            while h:
                try:
                    grow(_bbox(h))
                except Exception:
                    pass
                h = vs.NextObj(h)

    if box is None:
        return None
    m = float(margin)
    return [box[0] - m, box[1] - m, box[2] + m, box[3] + m]


def _user_origin():
    """Document user origin (x, y); (0, 0) if it cannot be read."""
    try:
        o = vs.GetOrigin()
        return (float(o[0]), float(o[1]))
    except Exception:
        return (0.0, 0.0)


def _design_rect_to_sheet(rect, scale, origin=(0.0, 0.0), offset=(0.0, 0.0)):
    """Map a design-layer rect [x1, y1, x2, y2] to the sheet coordinates a viewport shows it at.

    Measured live in Vectorworks 2026: a viewport fresh from CreateVP draws design point P at
    sheet point (P + o) / scale - o, where o is the document user origin (GetOrigin); moving the
    viewport later adds that move (`offset`). SetVPCropObject reads the crop object in these sheet
    coordinates, so a design-space crop has to go through this before it is drawn on the sheet.
    """
    s = float(scale) if scale else 1.0
    if s <= 0:
        s = 1.0
    ox, oy = float(origin[0]), float(origin[1])
    dx, dy = float(offset[0]), float(offset[1])
    x1, y1, x2, y2 = [float(v) for v in rect]
    xa, xb = min(x1, x2), max(x1, x2)
    ya, yb = min(y1, y2), max(y1, y2)
    return [
        (xa + ox) / s - ox + dx,
        (ya + oy) / s - oy + dy,
        (xb + ox) / s - ox + dx,
        (yb + oy) / s - oy + dy,
    ]


def _geometry_in_rect(vis_layers, rect, cap=1):
    """Count (up to `cap`) objects on visible design layers whose bbox overlaps a design rect."""
    x1, y1, x2, y2 = [float(v) for v in rect]
    xa, xb, ya, yb = min(x1, x2), max(x1, x2), min(y1, y2), max(y1, y2)
    layer_filter = set(vis_layers) if vis_layers is not None else None
    n = 0
    for lh in _all_layers():
        try:
            if int(vs.GetObjectVariableInt(lh, 154)) == 2:
                continue
        except Exception:
            pass
        if layer_filter is not None and (vs.GetLName(lh) or "") not in layer_filter:
            continue
        h = vs.FInLayer(lh)
        while h:
            try:
                b = _bbox(h)
                if b[0] <= xb and b[2] >= xa and b[1] <= yb and b[3] >= ya:
                    n += 1
                    if n >= cap:
                        return n
            except Exception:
                pass
            h = vs.NextObj(h)
    return n


def _clean_drawing_number(v):
    """str() a drawing number and drop one layer of literal quotes ('"1"' -> '1')."""
    s = str(v).strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        s = s[1:-1].strip()
    return s


def _pick_free_sheet_center(existing_boxes, vp_w, vp_h, gap=25.0):
    """Pick a non-overlapping sheet center (cx, cy) next to existing viewports/objects."""
    if not existing_boxes:
        return None
    # Place to the right of the rightmost existing viewport, vertically aligned with its top
    rightmost = max(existing_boxes, key=lambda b: b[2])
    cand_x = rightmost[2] + gap + vp_w / 2.0
    cand_y = rightmost[3] - vp_h / 2.0
    # Verify non-overlap; if overlap, nudge down below the lowest bbox
    def overlaps(cx, cy):
        b = (cx - vp_w / 2.0, cy - vp_h / 2.0, cx + vp_w / 2.0, cy + vp_h / 2.0)
        for eb in existing_boxes:
            if b[0] < eb[2] + 1.0 and b[2] > eb[0] - 1.0 and b[1] < eb[3] + 1.0 and b[3] > eb[1] - 1.0:
                return True
        return False

    if not overlaps(cand_x, cand_y):
        return (cand_x, cand_y)
    min_x = min(b[0] for b in existing_boxes)
    min_y = min(b[1] for b in existing_boxes)
    return (min_x + vp_w / 2.0, min_y - gap - vp_h / 2.0)


@command("create_viewport")
def cmd_create_viewport(p):
    """Create a rich sheet-layer viewport with view, render modes, drawing number/title, auto_crop, and smart placement.

    crop_rect is in design-layer coordinates (crop_space='design', the default) or sheet
    coordinates (crop_space='sheet'); it is drawn on the sheet via _design_rect_to_sheet.
    """
    sheet = str(p.get("sheet_layer") or p.get("layer") or "")
    if not sheet:
        raise ValueError("sheet_layer (or layer) is required")
    guard_layer(sheet)
    h_sheet = vs.GetLayerByName(sheet)
    if not h_sheet:
        h_sheet = vs.CreateLayer(sheet, 2)
        if not h_sheet:
            raise RuntimeError("could not create sheet layer '%s'" % sheet)

    # Snapshot existing viewports on the sheet BEFORE creating the new one (for smart placement)
    existing_vp_boxes = []
    for evp in _vp_list(sheet):
        try:
            existing_vp_boxes.append(_bbox(evp))
        except Exception:
            pass

    vs.Layer(sheet)
    vp = vs.CreateVP(h_sheet)
    if not vp:
        raise RuntimeError("vs.CreateVP returned null handle")

    warns = []
    if p.get("scale") is not None:
        try:
            vs.SetObjectVariableReal(vp, VP_SCALE_VAR, float(p["scale"]))
        except Exception as e:
            warns.append("scale failed: %s" % e)
    if p.get("name") or p.get("viewport_name"):
        vs.SetName(vp, str(p.get("name") or p.get("viewport_name")))
    if p.get("drawing_title") is not None:
        try:
            vs.SetObjectVariableString(vp, 1032, str(p["drawing_title"]))
        except Exception as e:
            warns.append("drawing_title failed: %s" % e)
    drawing_number = None
    if p.get("drawing_number") is not None:
        drawing_number = _clean_drawing_number(p["drawing_number"])
        try:
            vs.SetObjectVariableString(vp, 1033, drawing_number)
        except Exception as e:
            warns.append("drawing_number failed: %s" % e)

    # View orientation & projection
    if p.get("view") is not None:
        vkey = str(p["view"]).lower()
        if vkey not in VP_VIEW_MAP:
            raise ValueError("invalid view '%s' (expected one of %s)" % (p["view"], ", ".join(sorted(VP_VIEW_MAP))))
        proj_type, view_type = VP_VIEW_MAP[vkey]
        try:
            vs.SetObjectVariableInt(vp, 1000, proj_type)
            vs.SetObjectVariableInt(vp, 1007, view_type)
            vs.SetObjectVariableBoolean(vp, 1005, bool(p.get("project_2d", vkey == "top_plan")))
        except Exception as e:
            warns.append("view setup failed: %s" % e)

    # Background & foreground render modes
    if p.get("render_mode") is not None:
        rkey = str(p["render_mode"]).lower()
        if rkey not in VP_RENDER_MAP:
            raise ValueError(
                "invalid render_mode '%s' (expected one of %s)"
                % (p["render_mode"], ", ".join(sorted(VP_RENDER_MAP)))
            )
        try:
            vs.SetObjectVariableInt(vp, 1001, VP_RENDER_MAP[rkey])
        except Exception as e:
            warns.append("render_mode failed: %s" % e)

    if p.get("foreground_render_mode") is not None:
        fkey = str(p["foreground_render_mode"]).lower()
        if fkey not in VP_RENDER_MAP:
            raise ValueError(
                "invalid foreground_render_mode '%s' (expected one of %s)"
                % (p["foreground_render_mode"], ", ".join(sorted(VP_RENDER_MAP)))
            )
        try:
            vs.SetObjectVariableInt(vp, 1036, VP_RENDER_MAP[fkey])
        except Exception as e:
            warns.append("foreground_render_mode failed: %s" % e)

    if p.get("detail_level") is not None:
        dkey = str(p["detail_level"]).lower()
        if dkey not in VP_DETAIL_MAP:
            raise ValueError("invalid detail_level '%s' (expected low|medium|high)" % p["detail_level"])
        try:
            vs.SetObjectVariableInt(vp, 1047, VP_DETAIL_MAP[dkey])
        except Exception as e:
            warns.append("detail_level failed: %s" % e)

    if p.get("black_and_white") is not None:
        try:
            vs.SetObjectVariableBoolean(vp, 1030, bool(p["black_and_white"]))
        except Exception as e:
            warns.append("black_and_white failed: %s" % e)

    # Layer & class visibilities
    vis_layers = p.get("visible_layers")
    if vis_layers is not None:
        vis_set = set(vis_layers)
        for lh in _all_layers():
            ln = vs.GetLName(lh) or ""
            try:
                vs.SetVPLayerVisibility(vp, lh, 0 if ln in vis_set else -1)
            except Exception:
                pass
    # Vectorworks 2026 starts a scripted viewport with every class hidden (GetVPClassVisibility
    # returns -1), which draws an empty viewport. Show all classes unless visible_classes says
    # otherwise.
    vis_classes = p.get("visible_classes")
    vis_cset = set(vis_classes) if vis_classes is not None else None
    class_fail = 0
    for cn in _class_list():
        try:
            vs.SetVPClassVisibility(vp, cn, 0 if vis_cset is None or cn in vis_cset else -1)
        except Exception:
            class_fail += 1
    if class_fail:
        warns.append("could not set viewport visibility for %d class(es)" % class_fail)

    # Crop rect (explicit or auto_crop). crop_rect is in design-layer coordinates unless
    # crop_space='sheet'; the crop object itself must be drawn in sheet coordinates.
    crop_space = str(p.get("crop_space") or "design").lower()
    if crop_space not in ("design", "sheet"):
        raise ValueError("invalid crop_space '%s' (expected 'design' or 'sheet')" % p.get("crop_space"))
    crop_rect = p.get("crop_rect")
    if crop_rect is not None:
        if len(crop_rect) != 4:
            raise ValueError("crop_rect must be [x1, y1, x2, y2]")
        crop_rect = [float(v) for v in crop_rect]
    elif p.get("auto_crop") or p.get("auto_crop_uuids"):
        crop_space = "design"  # auto_crop is always computed from design-layer bboxes
        margin = p.get("crop_margin")
        crop_rect = _compute_auto_crop_bbox(
            vis_layers,
            p.get("auto_crop_uuids"),
            50.0 if margin is None else margin,
        )
        if crop_rect is None:
            warns.append("auto_crop found no geometry to crop")

    vp_scale = _vp_scale(vp) or 1.0
    crop_sheet = None
    crop_design = None
    if crop_rect is not None:
        if crop_space == "sheet":
            x1, y1, x2, y2 = crop_rect
            crop_sheet = [min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)]
            o = _user_origin()
            crop_design = [(v + o[i % 2]) * vp_scale - o[i % 2] for i, v in enumerate(crop_sheet)]
        else:
            crop_design = list(crop_rect)
            crop_sheet = _design_rect_to_sheet(crop_rect, vp_scale, _user_origin())
        sx1, sy1, sx2, sy2 = crop_sheet
        vs.Rect((sx1, sy2), (sx2, sy1))
        ch = vs.LNewObj()
        if ch:
            if not vs.SetVPCropObject(vp, ch):
                warns.append("SetVPCropObject returned False; the viewport is not cropped")
                vs.DelObject(ch)  # do not leave the crop rectangle loose on the sheet
                crop_sheet = None
        if crop_design is not None:
            try:
                if not _geometry_in_rect(vis_layers, crop_design):
                    warns.append(
                        "no objects on the visible design layers overlap the crop %s (design "
                        "coordinates); the viewport will look empty"
                        % [round(v, 2) for v in crop_design]
                    )
            except Exception:
                pass

    # Crop visibility (default False per contract)
    try:
        vs.SetObjectVariableBoolean(vp, 1039, bool(p.get("crop_visible", False)))
    except Exception as e:
        warns.append("crop_visible failed: %s" % e)

    if p.get("update", True):
        try:
            vs.UpdateVP(vp)
        except Exception as e:
            warns.append("UpdateVP failed: %s" % e)
    try:
        vs.ResetObject(vp)  # UpdateVP alone leaves GetBBox at the empty placeholder size
    except Exception:
        pass

    if crop_sheet is None and p.get("update", True):
        # An empty viewport keeps a ~28 x 28 placeholder bbox around the sheet origin.
        try:
            b = _bbox(vp)
            if (b[2] - b[0]) < 30.0 and (b[3] - b[1]) < 30.0 and abs(b[0] + b[2]) < 1.0 and abs(b[1] + b[3]) < 1.0:
                warns.append(
                    "the viewport looks empty after UpdateVP: check visible_layers/visible_classes and "
                    "that the design layers hold geometry"
                )
        except Exception:
            pass

    # Position on sheet AFTER update so _bbox(vp) reflects scaled viewport bounds
    target_center = None
    if p.get("center"):
        target_center = (float(p["center"][0]), float(p["center"][1]))
    elif existing_vp_boxes:
        try:
            b = _bbox(vp)
            vp_w = b[2] - b[0]
            vp_h = b[3] - b[1]
            if (vp_w < 1.0 or vp_h < 1.0) and crop_sheet is not None:
                vp_w = abs(crop_sheet[2] - crop_sheet[0])
                vp_h = abs(crop_sheet[3] - crop_sheet[1])
            vp_w = max(vp_w, 10.0)
            vp_h = max(vp_h, 10.0)
            target_center = _pick_free_sheet_center(existing_vp_boxes, vp_w, vp_h)
        except Exception:
            target_center = None

    moved = (0.0, 0.0)
    if target_center is not None:
        try:
            b = _bbox(vp)
            cur_cx, cur_cy = (b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0
            mdx, mdy = target_center[0] - cur_cx, target_center[1] - cur_cy
            vs.HMove(vp, mdx, mdy)
            moved = (mdx, mdy)
        except Exception as e:
            warns.append("center move failed: %s" % e)

    CTX.changed = True
    res = {
        "uuid": get_uuid(vp),
        "sheet_layer": sheet,
        "scale": _vp_scale(vp),
        "crop_visible": bool(p.get("crop_visible", False)),
    }
    if crop_design is not None:
        res["crop_rect"] = [round(v, 2) for v in crop_design]  # design-layer coordinates
        res["crop_space"] = crop_space
    try:
        res["bbox"] = [round(v, 2) for v in _bbox(vp)]
    except Exception:
        pass
    if crop_sheet is not None:
        # Where the crop sits on the sheet now, after any placement move.
        res["crop_sheet_rect"] = [
            round(crop_sheet[0] + moved[0], 2),
            round(crop_sheet[1] + moved[1], 2),
            round(crop_sheet[2] + moved[0], 2),
            round(crop_sheet[3] + moved[1], 2),
        ]
    if p.get("view") is not None:
        res["view"] = str(p["view"]).lower()
    if p.get("render_mode") is not None:
        res["render_mode"] = str(p["render_mode"]).lower()
    if p.get("foreground_render_mode") is not None:
        res["foreground_render_mode"] = str(p["foreground_render_mode"]).lower()
    if drawing_number is not None:
        res["drawing_number"] = drawing_number
    if p.get("drawing_title") is not None:
        res["drawing_title"] = str(p["drawing_title"])
    if warns:
        res["warnings"] = warns
    return res


@command("update_viewports")
def cmd_update_viewports(p):
    """Update viewports by uuids, on a sheet layer, or across all sheet layers."""
    targets = []
    if p.get("uuids"):
        for u in p["uuids"]:
            h = vs.GetObjectByUuid(str(u))
            if h and _type(h) == T_VIEWPORT:
                targets.append(h)
    elif p.get("layer"):
        targets = _vp_list(p["layer"])
    else:
        for lh in _all_layers():
            h = vs.FInLayer(lh)
            while h:
                if _type(h) == T_VIEWPORT:
                    targets.append(h)
                h = vs.NextObj(h)

    updated, errors = 0, []
    for vp in targets:
        try:
            vs.UpdateVP(vp)
            updated += 1
        except Exception as e:
            errors.append({"uuid": get_uuid(vp), "error": str(e)[:80]})
    CTX.changed = CTX.changed or updated > 0
    return {"updated": updated, "found": len(targets), "errors": errors}


@command("dim_style_diff", mutating=False)
def cmd_dim_style_diff(p):
    """Compare object variables of bridge-created dimensions against a hand-drawn reference dim in a viewport."""
    layer = p.get("layer")
    vp = _vp_find(layer, p.get("viewport"))
    rvp = _vp_find(layer, p.get("ref_viewport")) if p.get("ref_viewport") is not None else vp
    mine_ids = set(str(u) for u in (p.get("mine") or []))

    def dims_in(v):
        g = vs.GetVPGroup(v, VP_ANNOTATION)
        res = []
        c = vs.FInGroup(g) if g else None
        while c:
            if _type(c) == T_DIM:
                res.append(c)
            c = vs.NextObj(c)
        return res

    mine = [c for c in dims_in(vp) if get_uuid(c) in mine_ids]
    dims = [c for c in dims_in(rvp) if get_uuid(c) not in mine_ids]
    if not dims:
        raise ValueError("no reference dimension in the reference viewport's annotation group")
    idx = int(p.get("ref_index", 0))
    ref = dims[idx % len(dims)]
    rv = _var_dump(ref)
    out = {
        "reference": {
            "uuid": get_uuid(ref),
            "class": vs.GetClass(ref) or "None",
            "bbox": [round(v, 1) for v in _bbox(ref)],
            "text": str(vs.GetDimText(ref)),
            "n_reference_dims": len(dims),
        },
        "mine": [],
    }
    for h in mine:
        out["mine"].append({
            "uuid": get_uuid(h),
            "text": str(vs.GetDimText(h)),
            "bbox": [round(v, 1) for v in _bbox(h)],
            "diff_vs_reference": _var_diff(rv, _var_dump(h)),
        })
    if p.get("dump_reference"):
        out["reference_vars"] = rv
    return out
