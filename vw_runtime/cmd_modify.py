"""Object modification, transform, grouping, records, and layer management commands (17 commands).

Strictly Python 3.9.2 compatible and stdlib-only.
"""
import time
import vs

try:
    from .vw_utils import (
        CTX,
        COMMANDS,
        NEVER_DELETE,
        T_GROUP,
        T_SYMBOL,
        _all_layers,
        _bbox,
        _collect_handles,
        _decorate,
        _layer_name,
        _nums,
        _setparent_order_mode,
        _type,
        apply_sheet_properties,
        command,
        find_sheet_title_block,
        get_obj_by_uuid,
        get_uuid,
        guard_layer,
        is_reserved_layer,
        place_title_block,
        read_sheet_properties,
    )
except ImportError:
    from vw_utils import (
        CTX,
        COMMANDS,
        NEVER_DELETE,
        T_GROUP,
        T_SYMBOL,
        _all_layers,
        _bbox,
        _collect_handles,
        _decorate,
        _layer_name,
        _nums,
        _setparent_order_mode,
        _type,
        apply_sheet_properties,
        command,
        find_sheet_title_block,
        get_obj_by_uuid,
        get_uuid,
        guard_layer,
        is_reserved_layer,
        place_title_block,
        read_sheet_properties,
    )

FURN_DEFAULT = ["furn", "meubilair", "kitchen", "terrain", "terrein"]


def _is_furn(cl, pats):
    c = (cl or "").lower()
    return any(pt in c for pt in pats)


def _guard_obj_layer(h):
    lname = _layer_name(h)
    if lname:
        guard_layer(lname)


def _resolve_all(uuids):
    """Look up and guard EVERY uuid before anything changes, so a stale uuid or a reserved-layer
    object fails the call without leaving the earlier objects half-modified."""
    handles = []
    for u in uuids or []:
        h = get_obj_by_uuid(u)
        _guard_obj_layer(h)
        handles.append(h)
    return handles


def _deselect_everything():
    """DSelectAll only clears the active layer; also clear selected objects on other layers."""
    vs.DSelectAll()
    for lh in _all_layers():
        obj = vs.FInLayer(lh)
        while obj:
            try:
                if vs.Selected(obj):
                    vs.SetDSelect(obj)
            except Exception:
                pass
            obj = vs.NextObj(obj)


@command("select_objects", mutating=False)
def cmd_select_objects(p):
    """Replace (or add to, when add=True) the selection with objects specified by uuids."""
    if not p.get("add", False):
        _deselect_everything()
    n = 0
    missing = []
    for u in p.get("uuids", []):
        h = vs.GetObjectByUuid(str(u))
        if h:
            vs.SetSelect(h)
            n += 1
        else:
            missing.append(u)
    return {"selected": n, "missing": missing}


@command("move_objects")
def cmd_move_objects(p):
    """Move objects by (dx, dy) or 3D (dx, dy, dz) when dz is supplied."""
    dx = float(p.get("dx", 0.0))
    dy = float(p.get("dy", 0.0))
    dz = p.get("dz")
    n = 0
    for h in _resolve_all(p.get("uuids", [])):
        if dz is not None and abs(float(dz)) > 0.0:
            vs.Move3DObj(h, dx, dy, float(dz))
        else:
            vs.HMove(h, dx, dy)
        n += 1
    CTX.changed = CTX.changed or n > 0
    return {"moved": n}


@command("rotate_objects")
def cmd_rotate_objects(p):
    """Rotate objects around (cx, cy) by angle degrees counter-clockwise."""
    cx = float(p["cx"])
    cy = float(p["cy"])
    angle = float(p["angle"])
    n = 0
    for h in _resolve_all(p.get("uuids", [])):
        vs.HRotate(h, (cx, cy), angle)
        n += 1
    CTX.changed = CTX.changed or n > 0
    return {"rotated": n}


@command("scale_objects")
def cmd_scale_objects(p):
    """Scale objects about (cx, cy) by (scale_x, scale_y) or uniform factor."""
    sx = float(p.get("scale_x", p.get("factor", 1.0)))
    sy = float(p.get("scale_y", sx))
    cx = p.get("cx")
    cy = p.get("cy")
    scale_text = bool(p.get("scale_text", False))
    n = 0
    for h in _resolve_all(p.get("uuids", [])):
        if cx is None or cy is None:
            b = _bbox(h)
            ox = (b[0] + b[2]) / 2.0
            oy = (b[1] + b[3]) / 2.0
        else:
            ox, oy = float(cx), float(cy)
        vs.HScale2D(h, ox, oy, sx, sy, scale_text)
        n += 1
    CTX.changed = CTX.changed or n > 0
    return {"scaled": n, "scale_x": sx, "scale_y": sy}


def _reflect_point(p, a, b):
    """Reflect point p across the line through a and b (p itself if a == b)."""
    px, py = float(p[0]), float(p[1])
    dx, dy = b[0] - a[0], b[1] - a[1]
    dd = dx * dx + dy * dy
    if dd <= 0.0:
        return (px, py)
    t = ((px - a[0]) * dx + (py - a[1]) * dy) / dd
    fx, fy = a[0] + t * dx, a[1] + t * dy
    return (2.0 * fx - px, 2.0 * fy - py)


@command("mirror_objects")
def cmd_mirror_objects(p):
    """Mirror objects across line (x1, y1)-(x2, y2). duplicate=True keeps originals."""
    p1 = (float(p["x1"]), float(p["y1"]))
    p2 = (float(p["x2"]), float(p["y2"]))
    dup = bool(p.get("duplicate", False))
    new_uuids = []
    n = 0
    for h in _resolve_all(p.get("uuids", [])):
        # Vectorworks mirrors a symbol as if it stood at the drawing origin: the flip and
        # rotation are right, the position is not. Reflect its insertion point ourselves
        # and move the result there afterwards.
        target = None
        if _type(h) == T_SYMBOL:
            target = _reflect_point(vs.GetSymLoc(h), p1, p2)
        res_h = vs.Mirror(h, dup, p1, p2)
        n += 1
        if target is not None:
            moved = res_h if (dup or res_h) else h
            if moved:
                loc = vs.GetSymLoc(moved)
                dx, dy = target[0] - loc[0], target[1] - loc[1]
                if abs(dx) > 1e-6 or abs(dy) > 1e-6:
                    vs.HMove(moved, dx, dy)
        if res_h:
            try:
                new_uuids.append(get_uuid(res_h))
            except Exception:
                pass
    CTX.changed = CTX.changed or n > 0
    return {"mirrored": n, "duplicate": dup, "uuids": new_uuids}


@command("duplicate_objects")
def cmd_duplicate_objects(p):
    """Duplicate objects with offset (dx, dy) and optional count (default 1)."""
    dx = float(p.get("dx", 0.0))
    dy = float(p.get("dy", 0.0))
    count = max(1, int(p.get("count", 1)))
    created = []
    for h in _resolve_all(p.get("uuids", [])):
        for step in range(1, count + 1):
            h2 = vs.HDuplicate(h, dx * step, dy * step)
            if h2:
                created.append(get_uuid(h2))
    CTX.changed = CTX.changed or bool(created)
    return {"duplicated": len(created), "uuids": created}


@command("delete_objects")
def cmd_delete_objects(p):
    """Delete objects by uuid (layers, symdefs, and reserved existing-situation layer protected)."""
    n = 0
    missing = []
    protected = []
    # Collect handles first before mutating
    handles = []
    for u in p.get("uuids", []):
        h = vs.GetObjectByUuid(str(u))
        if not h:
            missing.append(u)
            continue
        if _type(h) in NEVER_DELETE or is_reserved_layer(_layer_name(h)):
            protected.append(u)
            continue
        handles.append(h)
    for h in handles:
        vs.DelObject(h)
        n += 1
    CTX.changed = CTX.changed or n > 0
    return {"deleted": n, "missing": missing, "protected": protected}


@command("group_objects")
def cmd_group_objects(p):
    """Group the specified objects (by uuid) on their layer into a single VW Group."""
    uuids = list(p.get("uuids") or [])
    if not uuids:
        raise ValueError("uuids list is required")
    handles = [get_obj_by_uuid(u) for u in uuids]
    layers = set()
    for h in handles:
        lname = _layer_name(h)
        if lname:
            guard_layer(lname)
            layers.add(lname)
    # vs.Group only groups selected objects on the active layer: objects on other layers would be
    # silently left out, so refuse instead of reporting a wrong group.
    if len(layers) > 1:
        raise ValueError("the objects are on different layers (%s); move them to one layer first"
                         % ", ".join(sorted(layers)))
    if layers:
        CTX.goto_layer(next(iter(layers)))
    _deselect_everything()
    for h in handles:
        vs.SetSelect(h)
    vs.Group()
    # LNewObj does not return the group in Vectorworks 2026; the new group is the selection.
    gh = vs.LNewObj()
    if not gh or _type(gh) != T_GROUP:
        gh = vs.FSActLayer()
    if not gh or _type(gh) != T_GROUP:
        raise RuntimeError("Vectorworks did not create a group (are the objects inside another "
                           "group or symbol?)")
    warns = []
    _decorate(gh, p, warns)
    CTX.changed = True
    res = {"uuid": get_uuid(gh), "grouped": len(handles)}
    if warns:
        res["warnings"] = warns
    return res


@command("ungroup_objects")
def cmd_ungroup_objects(p):
    """Ungroup one or more group objects by uuid and return resulting child uuids."""
    handles = []
    skipped = []
    uuids = list(p.get("uuids", []))
    for u, h in zip(uuids, _resolve_all(uuids)):
        if _type(h) != T_GROUP:
            skipped.append(u)
            continue
        handles.append(h)
    ungrouped = 0
    child_uuids = []
    for gh in handles:
        kids = _collect_handles(vs.FInGroup(gh))
        kid_ids = []
        for k in kids:
            try:
                kid_ids.append(get_uuid(k))
            except Exception:
                pass
        vs.HUngroup(gh)
        ungrouped += 1
        child_uuids.extend(kid_ids)
    CTX.changed = CTX.changed or ungrouped > 0
    return {"ungrouped": ungrouped, "child_uuids": child_uuids, "skipped_non_group": skipped}


@command("set_class")
def cmd_set_class(p):
    """Assign a class (created if missing) to objects by uuid."""
    cls = str(p.get("class") or p.get("class_name") or "")
    if not cls:
        raise ValueError("class (or class_name) is required")
    CTX.ensure_class(cls)
    n = 0
    for h in _resolve_all(p.get("uuids", [])):
        vs.SetClass(h, cls)
        n += 1
    CTX.changed = CTX.changed or n > 0
    return {"classed": n, "class": cls}


@command("set_attributes")
def cmd_set_attributes(p):
    """Set graphic attributes (fill_rgb, no_fill, pen_rgb, line_weight/line_weight_mm, line_style_index, opacity, by_class, name, class) on objects."""
    uuids = list(p.get("uuids") or [])
    if p.get("uuid"):
        uuids.append(p["uuid"])
    if not uuids:
        raise ValueError("uuid or uuids is required")
    warns = []
    n = 0
    for h in _resolve_all(uuids):
        _decorate(h, p, warns)
        n += 1
    CTX.changed = CTX.changed or n > 0
    res = {"updated": n}
    if warns:
        res["warnings"] = warns
    return res


@command("set_record_field")
def cmd_set_record_field(p):
    """Attach (if needed) a record format and set one or more field values on objects by uuid."""
    rec_name = str(p["record"])
    fields = dict(p.get("fields") or {})
    if p.get("field") is not None:
        fields[str(p["field"])] = p.get("value", "")
    if not fields:
        raise ValueError("field/value or fields dict is required")
    uuids = list(p.get("uuids") or [])
    if p.get("uuid"):
        uuids.append(p["uuid"])
    if not uuids:
        raise ValueError("uuid or uuids is required")

    create_format = bool(p.get("create_if_missing", False))
    fmt = vs.GetObject(rec_name)
    if not fmt and not create_format:
        raise ValueError("no record format named '%s' (pass create_if_missing=True to create it)" % rec_name)
    existing = set()
    if fmt:
        try:
            for j in range(1, int(vs.NumFields(fmt)) + 1):
                existing.add(vs.GetFldName(fmt, j))
        except Exception:
            pass
    missing_fields = [f for f in fields if str(f) not in existing]
    if missing_fields and fmt and not create_format:
        raise ValueError("record '%s' has no field(s) %s (pass create_if_missing=True to add them)"
                         % (rec_name, ", ".join(map(str, missing_fields))))
    handles = _resolve_all(uuids)
    for fname in missing_fields:
        # fType 4 = text; NewField creates the format too when it does not exist yet.
        vs.NewField(rec_name, str(fname), "", 4, 0)

    n = 0
    for h in handles:
        # Ensure record is attached to object
        attached = False
        try:
            for i in range(1, int(vs.NumRecords(h)) + 1):
                r = vs.GetRecord(h, i)
                if (vs.GetName(r) or "") == rec_name:
                    attached = True
                    break
        except Exception:
            pass
        if not attached:
            vs.SetRecord(h, rec_name)
        for fname, fval in fields.items():
            vs.SetRField(h, rec_name, str(fname), str(fval))
        n += 1
    CTX.changed = CTX.changed or n > 0
    return {"updated": n, "record": rec_name, "fields": list(fields.keys())}


@command("setup_layer")
def cmd_setup_layer(p):
    """Create (if missing) a design or sheet layer; optionally configure scale, elevation, thickness, and activate."""
    name = str(p.get("layer_name") or p.get("name") or "")
    if not name:
        raise ValueError("name (or layer_name) is required")
    guard_layer(name)
    kind = str(p.get("kind", "design")).lower()
    if kind not in ("design", "sheet"):
        raise ValueError("kind must be 'design' or 'sheet', not '%s'" % kind)
    h = vs.GetLayerByName(name)
    if h:
        try:
            actual = "sheet" if int(vs.GetObjectVariableInt(h, 154)) == 2 else "design"
        except Exception:
            actual = kind
        if actual != kind:
            raise ValueError("layer '%s' already exists as a %s layer, not a %s layer" % (name, actual, kind))
    created = not h
    if created:
        h = vs.CreateLayer(name, 1 if kind == "design" else 2)
        if not h:
            raise RuntimeError("could not create layer '%s'" % name)
        CTX.changed = True
    warns = []
    if kind == "design":
        if p.get("scale") is not None:
            vs.SetLScale(h, float(p["scale"]))
            CTX.changed = True
        if p.get("elevation") is not None or p.get("thickness") is not None:
            base, thick = 0.0, 0.0
            try:
                cur = _nums(vs.GetLayerElevation(h))
                if len(cur) >= 2:
                    base, thick = cur[0], cur[1]
            except Exception:
                pass
            new_base = float(p["elevation"]) if p.get("elevation") is not None else base
            new_thick = float(p["thickness"]) if p.get("thickness") is not None else thick
            vs.SetLayerElevation(h, new_base, new_thick)
            CTX.changed = True
    elif p.get("scale") is not None or p.get("elevation") is not None:
        warns.append("scale/elevation only apply to design layers")
    if kind == "sheet":
        sh_warns, sh_props = apply_sheet_properties(
            h,
            name,
            sheet_title=p.get("sheet_title"),
            dpi=p.get("dpi"),
            page_size=p.get("page_size"),
            page_width_mm=p.get("page_width_mm"),
            page_height_mm=p.get("page_height_mm"),
            orientation=p.get("orientation"),
        )
        warns.extend(sh_warns)
    else:
        sh_props = {}
    if p.get("activate"):
        vs.Layer(name)
        CTX.orig_layer = name
        CTX.keep_active_layer = True
    res = {"layer": name, "created": created, "kind": kind}
    if sh_props:
        res.update(sh_props)
    if warns:
        res["warnings"] = warns
    return res


@command("create_sheets")
def cmd_create_sheets(p):
    """Batch-create (or update) sheet layers with title, page size/print area, DPI, and optional starter viewport."""
    raw_sheets = p.get("sheets")
    if not isinstance(raw_sheets, list) or not raw_sheets:
        raise ValueError("sheets list is required and must be non-empty")

    if_exists = str(p.get("if_exists") or "skip").strip().lower()
    if if_exists not in ("skip", "update"):
        raise ValueError("if_exists must be 'skip' or 'update'")

    create_vp = bool(p.get("create_viewport", False))
    vp_visible_layers = p.get("visible_layers")
    vp_view = str(p.get("vp_view") or "top_plan")
    vp_render = str(p.get("vp_render_mode") or "wireframe")
    vp_auto_crop = bool(p.get("vp_auto_crop", True))
    vp_update = bool(p.get("vp_update", False))
    # Preserve exact Title Block style name (may carry trailing spaces in studio templates)
    raw_tbb_style = p.get("title_block_style")
    tbb_style = str(raw_tbb_style) if (raw_tbb_style is not None and str(raw_tbb_style).strip()) else ""

    created_cnt = 0
    updated_cnt = 0
    skipped_cnt = 0
    failed_cnt = 0
    results = []

    for idx, item in enumerate(raw_sheets):
        if not isinstance(item, dict):
            failed_cnt += 1
            results.append({"index": idx, "status": "error", "error": "sheet entry must be an object"})
            continue

        code = str(item.get("code") or item.get("sheet_number") or item.get("name") or "").strip()
        title = item.get("name") if item.get("code") is not None else item.get("sheet_title")
        if item.get("sheet_title") is not None:
            title = item.get("sheet_title")
        elif item.get("title") is not None:
            title = item.get("title")
        title_str = str(title).strip() if title is not None else ""

        if not code:
            failed_cnt += 1
            results.append({"index": idx, "code": "", "name": title_str, "status": "error", "error": "drawing code is required"})
            continue

        try:
            guard_layer(code)
        except Exception as e:
            failed_cnt += 1
            results.append({"index": idx, "code": code, "name": title_str, "status": "error", "error": str(e)})
            continue

        existing = vs.GetLayerByName(code)
        if existing:
            # Verify existing layer is a sheet layer (2) before touching it
            try:
                lt = int(vs.GetObjectVariableInt(existing, 154))
            except Exception:
                lt = 2
            if lt != 2:
                failed_cnt += 1
                results.append({
                    "index": idx,
                    "code": code,
                    "name": title_str,
                    "status": "error",
                    "error": "a design layer named '%s' already exists" % code,
                })
                continue
            if if_exists == "skip":
                skipped_cnt += 1
                props = read_sheet_properties(existing)
                rec = {
                    "index": idx,
                    "code": code,
                    "name": props.get("sheet_title") or title_str,
                    "status": "skipped",
                }
                rec.update(props)
                results.append(rec)
                continue
            lh = existing
            action_status = "updated"
        else:
            lh = vs.CreateLayer(code, 2)
            if not lh:
                failed_cnt += 1
                results.append({
                    "index": idx,
                    "code": code,
                    "name": title_str,
                    "status": "error",
                    "error": "could not create sheet layer '%s'" % code,
                })
                continue
            CTX.changed = True
            action_status = "created"

        try:
            dpi_val = item.get("dpi")
            if dpi_val is None or str(dpi_val).strip() == "":
                dpi_val = 300 if action_status == "created" else None
            warns, props = apply_sheet_properties(
                lh,
                code,
                sheet_title=title_str if title_str else None,
                dpi=dpi_val,
                page_size=item.get("page_size"),
                page_width_mm=item.get("page_width_mm"),
                page_height_mm=item.get("page_height_mm"),
                orientation=item.get("orientation"),
            )
        except Exception as e:
            failed_cnt += 1
            results.append({
                "index": idx,
                "code": code,
                "name": title_str,
                "status": "error",
                "error": str(e),
            })
            continue

        rec = {
            "index": idx,
            "code": code,
            "name": title_str or props.get("sheet_title", ""),
            "status": action_status,
        }
        rec.update(props)
        if item.get("scale") is not None and str(item.get("scale")).strip() != "":
            try:
                rec["scale"] = float(item["scale"])
            except Exception:
                pass

        row_tbb = item.get("title_block_style")
        eff_tbb = str(row_tbb) if (row_tbb is not None and str(row_tbb).strip()) else tbb_style
        if eff_tbb:
            placed, tbb_warns = place_title_block(
                lh,
                code,
                eff_tbb,
                sheet_title=title_str or props.get("sheet_title") or None,
                scale=rec.get("scale"),
            )
            warns.extend(tbb_warns)
            if placed:
                rec["title_block_placed"] = True
                rec["title_block_style"] = eff_tbb

        if create_vp and action_status == "created":
            vp_fn = COMMANDS.get("create_viewport")
            if vp_fn is None:
                warns.append("create_viewport command not registered")
            else:
                try:
                    vp_scale = rec.get("scale") or 50.0
                    vp_args = {
                        "sheet_layer": code,
                        "scale": float(vp_scale),
                        "view": vp_view,
                        "render_mode": vp_render,
                        "drawing_number": "1",
                        "drawing_title": title_str or code,
                        "auto_crop": vp_auto_crop,
                        "update": vp_update,
                    }
                    if vp_visible_layers:
                        vp_args["visible_layers"] = list(vp_visible_layers)
                    vp_res = vp_fn(vp_args)
                    if isinstance(vp_res, dict) and vp_res.get("uuid"):
                        rec["viewport_uuid"] = vp_res["uuid"]
                except Exception as e:
                    warns.append("starter viewport failed: %s" % e)

        if warns:
            rec["warnings"] = warns
        if action_status == "created":
            created_cnt += 1
        else:
            updated_cnt += 1
        results.append(rec)

    return {
        "created": created_cnt,
        "updated": updated_cnt,
        "skipped": skipped_cnt,
        "failed": failed_cnt,
        "total": len(raw_sheets),
        "sheets": results,
    }


_TBB_PROJECT_EDIT_FIELDS = (
    "Project Name",
    "Project Number",
    "Project Address",
    "Project ID",
    "Project Date",
)
_TBB_SHEET_EDIT_FIELDS = (
    "Status",
    "Date",
    "Drawn By",
    "Checked By",
    "Check Date",
    "Scale",
    "Notes",
)


def _tbb_record_fields(tbb, rec_name):
    """Return set of field names present on attached record `rec_name` of `tbb`."""
    out = set()
    try:
        nrec = int(vs.NumRecords(tbb) or 0)
        for i in range(1, nrec + 1):
            rh = vs.GetRecord(tbb, i)
            if rh and vs.GetName(rh) == rec_name:
                nf = int(vs.NumFields(rh) or 0)
                for fi in range(1, nf + 1):
                    fn = vs.GetFldName(rh, fi)
                    if fn:
                        out.add(str(fn))
                break
    except Exception:
        pass
    return out


@command("get_title_block_data", mutating=False)
def cmd_get_title_block_data(p):
    """Read Project Data and Sheet Data across all Title Block Borders on sheet layers."""
    del p
    project_data = {}
    sheet_values = {f: [] for f in _TBB_SHEET_EDIT_FIELDS}
    sheets_out = []
    sheet_total = 0

    for lh in _all_layers():
        try:
            if int(vs.GetObjectVariableInt(lh, 154)) != 2:
                continue
        except Exception:
            continue
        sheet_total += 1
        sname = vs.GetLName(lh) or ""
        tbb, style = find_sheet_title_block(lh)
        if not tbb:
            continue

        if not project_data:
            pf = _tbb_record_fields(tbb, "Title Block Project Data")
            for k in _TBB_PROJECT_EDIT_FIELDS:
                if not pf or k in pf:
                    try:
                        val = vs.GetRField(tbb, "Title Block Project Data", k)
                        if val is not None:
                            project_data[k] = str(val)
                    except Exception:
                        pass

        sf = _tbb_record_fields(tbb, "Title Block Sheet Data")
        row_sd = {}
        for k in _TBB_SHEET_EDIT_FIELDS:
            if not sf or k in sf:
                try:
                    val = vs.GetRField(tbb, "Title Block Sheet Data", k)
                    if val is not None:
                        sval = str(val)
                        row_sd[k] = sval
                        sheet_values[k].append(sval)
                except Exception:
                    pass

        sheets_out.append({
            "sheet": sname,
            "style": style,
            "sheet_data": row_sd,
        })

    sheet_common = {}
    mixed_fields = []
    for k, vals in sheet_values.items():
        if not vals:
            continue
        uniq = list(dict.fromkeys(vals))
        if len(uniq) == 1:
            sheet_common[k] = uniq[0]
        else:
            sheet_common[k] = ""
            mixed_fields.append(k)

    return {
        "sheet_total": sheet_total,
        "sheets_with_tbb": len(sheets_out),
        "project_data": project_data,
        "sheet_data_common": sheet_common,
        "mixed_fields": mixed_fields,
        "sheets": sheets_out,
    }


@command("update_title_block_data")
def cmd_update_title_block_data(p):
    """Batch-update Title Block Project Data and/or Sheet Data across sheet layers in one undo step."""
    proj_in = p.get("project_data") if isinstance(p.get("project_data"), dict) else {}
    sheet_in = p.get("sheet_data") if isinstance(p.get("sheet_data"), dict) else {}
    if not proj_in and not sheet_in:
        raise ValueError("provide project_data and/or sheet_data fields to update")

    target_sheets = p.get("sheets")
    target_set = set(str(s) for s in target_sheets if str(s).strip()) if isinstance(target_sheets, list) and target_sheets else None
    if target_set:
        for s in target_set:
            guard_layer(s)

    updated_sheets = []
    skipped_fields = set()

    for lh in _all_layers():
        try:
            if int(vs.GetObjectVariableInt(lh, 154)) != 2:
                continue
        except Exception:
            continue
        sname = vs.GetLName(lh) or ""
        if target_set is not None and sname not in target_set:
            continue
        if is_reserved_layer(sname):
            continue
        tbb, _style = find_sheet_title_block(lh)
        if not tbb:
            continue

        did_change = False
        if proj_in:
            pf = _tbb_record_fields(tbb, "Title Block Project Data")
            for k, v in proj_in.items():
                if v is None:
                    continue
                if pf and k not in pf:
                    skipped_fields.add(k)
                    continue
                vs.SetRField(tbb, "Title Block Project Data", str(k), str(v))
                did_change = True

        if sheet_in:
            sf = _tbb_record_fields(tbb, "Title Block Sheet Data")
            for k, v in sheet_in.items():
                if v is None:
                    continue
                if sf and k not in sf:
                    skipped_fields.add(k)
                    continue
                vs.SetRField(tbb, "Title Block Sheet Data", str(k), str(v))
                did_change = True

        if did_change:
            try:
                vs.ResetObject(tbb)
            except Exception:
                pass
            CTX.changed = True
            updated_sheets.append(sname)

    return {
        "updated": len(updated_sheets),
        "sheets": updated_sheets,
        "skipped_fields": sorted(skipped_fields),
    }


@command("show_layer")
def cmd_show_layer(p):
    """Make a layer visible & active, optionally select all objects on it and fit view."""
    name = str(p.get("layer") or p.get("name") or "")
    if not name:
        raise ValueError("layer is required")
    lh = vs.GetLayerByName(name)
    if not lh:
        raise ValueError("layer not found: '%s'" % name)
    info = {"layer": name}
    try:
        info["vis_before"] = int(vs.GetLVis(lh))
    except Exception:
        pass
    vs.Layer(name)
    try:
        vs.ShowLayer()
    except Exception:
        pass
    CTX.orig_layer = name
    CTX.keep_active_layer = True
    if p.get("select_all", True):
        vs.DSelectAll()
        n = 0
        h = vs.FInLayer(lh)
        while h:
            vs.SetSelect(h)
            n += 1
            h = vs.NextObj(h)
        info["selected"] = n
    if p.get("fit", True):
        for nm in ("Fit To Objects", "Fit to Objects", "FitToObjects"):
            try:
                vs.DoMenuTextByName(nm, 0)
                info["fit"] = nm
                break
            except Exception:
                pass
    try:
        info["zoom"] = float(vs.GetZoom())
    except Exception:
        pass
    CTX.changed = True
    return info


@command("move_layer_content")
def cmd_move_layer_content(p):
    """Move top-level objects from one layer to another while preserving stacking order."""
    t0 = time.time()
    src_name = str(p.get("from_layer") or p.get("from") or "")
    dst_name = str(p.get("to_layer") or p.get("to") or "")
    if not src_name or not dst_name:
        raise ValueError("from_layer and to_layer are required")
    guard_layer(src_name)
    guard_layer(dst_name)
    src_l = vs.GetLayerByName(src_name)
    dst_l = vs.GetLayerByName(dst_name)
    if not src_l or not dst_l:
        raise ValueError("layer not found (from=%s to=%s)" % (bool(src_l), bool(dst_l)))
    if src_l == dst_l:
        raise ValueError("source and destination layers are the same")
    only = set(p.get("only_classes") or [])

    mode = _setparent_order_mode(dst_name)
    vs.Layer(dst_name)

    hs = [
        h for h in _collect_handles(vs.FInLayer(src_l))
        if not only or (vs.GetClass(h) or "None") in only
    ]
    seq = hs if mode == "append" else list(reversed(hs))
    moved, failed = 0, 0
    for h in seq:
        try:
            if vs.SetParent(h, dst_l) is False:
                failed += 1
            else:
                moved += 1
        except Exception:
            failed += 1

    left = len(_collect_handles(vs.FInLayer(src_l)))
    res = {
        "from_layer": src_name,
        "to_layer": dst_name,
        "mode": mode,
        "found": len(hs),
        "moved": moved,
        "failed": failed,
        "left_in_source": left,
        "seconds": round(time.time() - t0, 2),
    }
    if p.get("delete_from_if_empty") and left == 0 and failed == 0:
        try:
            vs.Layer(dst_name)
            vs.DelObject(src_l)
            res["source_layer_deleted"] = True
        except Exception as e:
            res["delete_error"] = str(e)[:100]
    CTX.changed = True
    return res


@command("move_in_regions")
def cmd_move_in_regions(p):
    """Sort top-level objects on from_layer into target layers by bbox-centre regions & class match. dry_run=True default."""
    src = str(p["from_layer"])
    guard_layer(src)
    src_l = vs.GetLayerByName(src)
    if not src_l:
        raise ValueError("layer '%s' not found" % src)
    regions = p.get("regions") or []
    dry = bool(p.get("dry_run", True))
    dest_cache = {}

    def dest(name):
        guard_layer(name)
        if name not in dest_cache:
            lh = vs.GetLayerByName(str(name))
            if not lh:
                raise ValueError("target layer '%s' not found" % name)
            dest_cache[name] = lh
        return dest_cache[name]

    for r in regions:
        dest(r["default"])
        for bc in r.get("by_class") or []:
            dest(bc["layer"])

    plan = []
    summary, unassigned = {}, 0
    for h in _collect_handles(vs.FInLayer(src_l)):
        try:
            b = _bbox(h)
            cx, cy = (b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0
        except Exception:
            cx = cy = None
        target = None
        if cx is not None:
            cll = (vs.GetClass(h) or "None").lower()
            for r in regions:
                bx1, by1, bx2, by2 = [float(v) for v in r["bbox"]]
                x1, x2 = min(bx1, bx2), max(bx1, bx2)
                y1, y2 = min(by1, by2), max(by1, by2)
                if x1 <= cx <= x2 and y1 <= cy <= y2:
                    target = r["default"]
                    for bc in r.get("by_class") or []:
                        if str(bc["match"]).lower() in cll:
                            target = bc["layer"]
                            break
                    key = (r["name"], target)
                    summary[key] = summary.get(key, 0) + 1
                    break
        if target is None:
            unassigned += 1
        else:
            plan.append((h, target))

    res = {
        "dry_run": dry,
        "to_move": len(plan),
        "unassigned_left_in_place": unassigned,
        "summary": [
            {"region": k[0], "layer": k[1], "objects": v}
            for k, v in sorted(summary.items())
        ],
    }
    if dry:
        return res

    mode = _setparent_order_mode(src)
    seq = plan if mode == "append" else list(reversed(plan))
    moved = failed = 0
    for hh, tn in seq:
        try:
            if vs.SetParent(hh, dest(tn)) is False:
                failed += 1
            else:
                moved += 1
        except Exception:
            failed += 1
    vs.Layer(src)
    CTX.changed = True
    res.update({"moved": moved, "failed": failed, "order_mode": mode})
    return res


@command("copy_architecture")
def cmd_copy_architecture(p):
    """Duplicate everything on given layer(s) EXCEPT furniture classes and shift copies right by width + gap."""
    pats = [str(x).lower() for x in (p.get("furniture_patterns") or FURN_DEFAULT)]
    layers = p.get("layers") or ([CTX.orig_layer] if CTX.orig_layer else [])
    gap_ratio = float(p.get("gap_ratio", 0.1))
    src, kept_by_class, skipped_by_class = [], {}, {}
    box = None
    for lname in layers:
        guard_layer(lname)
        lh = vs.GetLayerByName(str(lname))
        if not lh:
            raise ValueError("layer '%s' not found" % lname)
        for h in _collect_handles(vs.FInLayer(lh)):
            cl = vs.GetClass(h) or "None"
            t = _type(h)
            skip = _is_furn(cl, pats)
            if not skip and t == T_GROUP:
                kids = _collect_handles(vs.FInGroup(h))
                if kids and all(_is_furn(vs.GetClass(k) or "None", pats) for k in kids):
                    skip = True
            if skip:
                skipped_by_class[cl] = skipped_by_class.get(cl, 0) + 1
            else:
                kept_by_class[cl] = kept_by_class.get(cl, 0) + 1
                src.append(h)
                try:
                    b = _bbox(h)
                    box = (
                        list(b)
                        if box is None
                        else [
                            min(box[0], b[0]),
                            min(box[1], b[1]),
                            max(box[2], b[2]),
                            max(box[3], b[3]),
                        ]
                    )
                except Exception:
                    pass
    if not src or box is None:
        raise RuntimeError("nothing to copy")
    if len(src) > 50000:
        raise RuntimeError("too many objects (%d)" % len(src))

    width = box[2] - box[0]
    gap = max(width * gap_ratio, 0.0)
    dx = width + gap
    new_objs, pruned = [], 0

    def prune(g):
        n = 0
        for k in _collect_handles(vs.FInGroup(g)):
            if _is_furn(vs.GetClass(k) or "None", pats):
                vs.DelObject(k)
                n += 1
            elif _type(k) == T_GROUP:
                n += prune(k)
        return n

    for h in src:
        h2 = vs.HDuplicate(h, dx, 0.0)
        if not h2:
            continue
        new_objs.append(h2)
        if _type(h2) == T_GROUP:
            pruned += prune(h2)
    CTX.changed = True
    vs.DSelectAll()
    for h2 in new_objs:
        vs.SetSelect(h2)
    return {
        "duplicated": len(new_objs),
        "skipped_furniture": sum(skipped_by_class.values()),
        "skipped_by_class": skipped_by_class,
        "kept_by_class": kept_by_class,
        "furniture_removed_inside_groups": pruned,
        "source_bbox": box,
        "dx": dx,
        "gap": gap,
        "layers": layers,
    }


@command("sync_record_updates")
def cmd_sync_record_updates(p):
    """Two-way spreadsheet -> Vectorworks record sync by stable VW_UUID. dry_run=True default."""
    rec_name = str(p.get("record_name") or "").strip()
    if not rec_name:
        raise ValueError("record_name is required")
    rows = list(p.get("rows") or [])
    dry_run = bool(p.get("dry_run", True))

    changes = []
    missing_uuids = []
    skipped_reserved = []
    unattached = []
    errors = []
    updated_objects = set()

    for row in rows:
        if not isinstance(row, dict):
            continue
        uid = str(row.get("uuid") or "").strip()
        fields = row.get("fields") or {}
        if not uid or not isinstance(fields, dict):
            continue
        try:
            h = vs.GetObjectByUuid(uid)
        except Exception:
            h = None
        if not h:
            missing_uuids.append(uid)
            continue

        lname = ""
        try:
            lh = vs.GetLayer(h)
            if lh:
                lname = vs.GetLName(lh) or ""
        except Exception:
            pass
        if is_reserved_layer(lname):
            skipped_reserved.append(uid)
            continue

        # Verify record is attached & collect valid field names
        valid_fields = None
        try:
            nr = int(vs.NumRecords(h))
            for ri in range(1, nr + 1):
                rec = vs.GetRecord(h, ri)
                if str(vs.GetName(rec) or "") == rec_name:
                    nf = int(vs.NumFields(rec))
                    valid_fields = set(str(vs.GetFldName(rec, fi) or "") for fi in range(1, nf + 1))
                    break
        except Exception:
            valid_fields = None

        if valid_fields is None:
            unattached.append(uid)
            continue

        obj_name = ""
        try:
            obj_name = vs.GetSymName(h) if _type(h) == 15 else (vs.GetName(h) or "")
        except Exception:
            pass
        if not obj_name or obj_name.lower() == "none":
            obj_name = vs.GetClass(h) or uid[:8]

        obj_changed = False
        for fn, new_val_raw in fields.items():
            if fn not in valid_fields:
                continue
            new_val = "" if new_val_raw is None else str(new_val_raw)
            try:
                old_val = str(vs.GetRField(h, rec_name, fn) or "")
            except Exception:
                old_val = ""
            if old_val == new_val:
                continue
            changes.append({
                "uuid": uid,
                "layer": lname,
                "object": obj_name,
                "field": fn,
                "old": old_val,
                "new": new_val,
            })
            if not dry_run:
                try:
                    vs.SetRField(h, rec_name, fn, new_val)
                    obj_changed = True
                except Exception as e:
                    errors.append({"uuid": uid, "field": fn, "error": str(e)[:120]})

        if obj_changed and not dry_run:
            updated_objects.add(uid)
            try:
                vs.ResetObject(h)
            except Exception:
                pass

    if not dry_run and updated_objects:
        CTX.changed = True

    return {
        "record_name": rec_name,
        "dry_run": dry_run,
        "rows_checked": len(rows),
        "changes_count": len(changes),
        "objects_affected": len(set(c["uuid"] for c in changes)),
        "objects_updated": len(updated_objects),
        "missing_uuids": missing_uuids[:100],
        "skipped_reserved": skipped_reserved[:100],
        "unattached": unattached[:100],
        "errors": errors[:50],
        "changes": changes[:500],
    }


@command("focus_objects", mutating=False)
def cmd_focus_objects(p):
    """Switch to the target object(s)' layer, select them by UUID, and zoom Vectorworks directly to them."""
    raw_uuids = p.get("uuids")
    if isinstance(raw_uuids, str):
        raw_uuids = [raw_uuids]
    if not raw_uuids and p.get("uuid"):
        raw_uuids = [str(p["uuid"])]
    uuids = [str(u).strip() for u in (raw_uuids or []) if str(u).strip()]
    if not uuids:
        raise ValueError("uuids is required")

    handles = []
    target_layer = str(p.get("layer") or "").strip()
    missing = []
    for uid in uuids[:200]:
        h = get_obj_by_uuid(uid)
        if not h:
            missing.append(uid)
            continue
        handles.append((uid, h))
        if not target_layer:
            try:
                lh = vs.GetLayer(h)
                if lh:
                    target_layer = vs.GetLName(lh) or ""
            except Exception:
                pass

    if not handles:
        return {"selected": 0, "layer": target_layer, "missing": missing[:50]}

    if target_layer and vs.GetLayerByName(target_layer):
        vs.Layer(target_layer)
        try:
            vs.ShowLayer()
        except Exception:
            pass
        CTX.orig_layer = target_layer
        CTX.keep_active_layer = True

    vs.DSelectAll()
    for _uid, h in handles:
        try:
            vs.SetSelect(h)
        except Exception:
            pass

    if p.get("fit", True):
        for nm in ("Fit To Objects", "Fit to Objects", "FitToObjects"):
            try:
                vs.DoMenuTextByName(nm, 0)
                break
            except Exception:
                pass
    if p.get("deselect_after_fit", False):
        try:
            vs.DSelectAll()
        except Exception:
            pass
    try:
        vs.ReDrawAll()
    except Exception:
        pass
    return {
        "selected": len(handles),
        "layer": target_layer,
        "missing": missing[:50],
    }
