"""Auto-Dimensioning Engine for Vectorworks (Viewports & Design Layers).

Extracted cleanly from cmd_draw.py. Strictly Python 3.9.2 compatible and stdlib-only.
"""
import math
import vs

try:
    from .vw_utils import (
        CTX,
        DIM_TYPE,
        MAX_DEPTH,
        T_DIM,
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
        _apply_dim_standard,
        _apply_dim_style,
        _bbox,
        _center_dim_text,
        _decorate,
        _nums,
        _type,
        _vp_annot_transform,
        _vp_find,
        _vp_map_bbox,
        _vp_map_pt,
        _vp_scale,
        command,
        get_uuid,
        guard_layer,
        is_reserved_layer,
    )
except ImportError:
    from vw_utils import (
        CTX,
        DIM_TYPE,
        MAX_DEPTH,
        T_DIM,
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
        _apply_dim_standard,
        _apply_dim_style,
        _bbox,
        _center_dim_text,
        _decorate,
        _nums,
        _type,
        _vp_annot_transform,
        _vp_find,
        _vp_map_bbox,
        _vp_map_pt,
        _vp_scale,
        command,
        get_uuid,
        guard_layer,
        is_reserved_layer,
    )

_SIDE_VECTORS = {
    "top": (0.0, 1.0),
    "north": (0.0, 1.0),
    "up": (0.0, 1.0),
    "bottom": (0.0, -1.0),
    "south": (0.0, -1.0),
    "down": (0.0, -1.0),
    "right": (1.0, 0.0),
    "east": (1.0, 0.0),
    "left": (-1.0, 0.0),
    "west": (-1.0, 0.0),
}

_BUILTIN_DIM_STANDARDS = (
    (1, "Arch"),
    (2, "ASME"),
    (3, "BSI"),
    (4, "DIN"),
    (5, "ISO"),
    (6, "JIS"),
    (7, "SIA"),
    (8, "ASME Dual SideBySide"),
    (9, "ASME Dual Stacked"),
)

_AUTO_DIM_OPENING_RECS = ("Door", "Window", "Door CW", "Window CW")
_AUTO_DIM_FIXTURE_KEYWORDS = (
    "furniture", "millwork", "sanitary", "fixture", "kitchen",
    "appliance", "equipment", "lighting", "ffe", "seating", "cabinet",
)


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
    """Create a linear dimension on the active layer covering `lane`."""
    dt = DIM_TYPE[ax]

    def _make(sign):
        try:
            vs.LinearDim(p1, p2, sign * mag, dt, 771, 770, 0.5)
            made = vs.LNewObj()
            return made, (None if made else "no object created")
        except Exception as e:
            return None, str(e)

    if ax == "a" or lane is None:
        made = {}
        last_err = None
        for sign in (1, -1):
            h, last_err = _make(sign)
            if not h:
                break
            bb = _bbox(h)
            made[sign] = (
                h,
                ((bb[0] + bb[2]) / 2.0 - (p1[0] + p2[0]) / 2.0) * nrm[0]
                + ((bb[1] + bb[3]) / 2.0 - (p1[1] + p2[1]) / 2.0) * nrm[1],
            )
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


def _probe_doc_dim_standards(probe_custom=True):
    """Discover document custom + built-in dimension standards, active default, and dim classes."""
    used_counts = {}
    dim_classes = {}
    seen_names = {}

    def _inspect_dim(h):
        try:
            nm = str(vs.GetObjectVariableString(h, 27) or "").strip()
            idx = int(vs.GetObjectVariableInt(h, 0) or 0)
            cl = vs.GetClass(h) or "Dimension"
            dim_classes[cl] = dim_classes.get(cl, 0) + 1
            if nm:
                used_counts[nm] = used_counts.get(nm, 0) + 1
                if nm not in seen_names:
                    seen_names[nm] = {"name": nm, "index": idx, "custom": idx <= 0}
        except Exception:
            pass

    for lh in _all_layers():
        h = vs.FInLayer(lh)
        while h:
            t = _type(h)
            if t == T_DIM:
                _inspect_dim(h)
            elif t == T_VIEWPORT:
                try:
                    g = vs.GetVPGroup(h, VP_ANNOTATION)
                    c = vs.FInGroup(g) if g else None
                    while c:
                        if _type(c) == T_DIM:
                            _inspect_dim(c)
                        c = vs.NextObj(c)
                except Exception:
                    pass
            h = vs.NextObj(h)

    active_name = ""
    active_idx = 0
    if probe_custom:
        orig_lh = vs.ActLayer()
        probe_lh = None
        for lh in _all_layers():
            try:
                if int(vs.GetObjectVariableInt(lh, 154)) != 2 and not is_reserved_layer(vs.GetLName(lh)):
                    probe_lh = lh
                    break
            except Exception:
                pass
        td = None
        try:
            if probe_lh:
                vs.Layer(vs.GetLName(probe_lh))
            vs.LinearDim((0.0, 0.0), (1000.0, 0.0), 200.0, 0, 771, 770, 0.5)
            td = vs.LNewObj()
            if td:
                active_name = str(vs.GetObjectVariableString(td, 27) or "").strip()
                active_idx = int(vs.GetObjectVariableInt(td, 0) or 0)
                if active_name and active_name not in seen_names:
                    seen_names[active_name] = {
                        "name": active_name,
                        "index": active_idx if active_idx != 0 else -1,
                        "custom": active_idx <= 0,
                    }
                for idx in range(-1, -13, -1):
                    vs.SetObjectVariableInt(td, 0, idx)
                    nm = str(vs.GetObjectVariableString(td, 27) or "").strip()
                    if nm and nm not in seen_names:
                        seen_names[nm] = {"name": nm, "index": idx, "custom": True}
        except Exception:
            pass
        finally:
            if td:
                try:
                    vs.DelObject(td)
                except Exception:
                    pass
            if orig_lh:
                try:
                    vs.Layer(vs.GetLName(orig_lh))
                except Exception:
                    pass

    standards = []
    added = set()
    for nm, info in seen_names.items():
        if info["custom"]:
            standards.append({
                "name": nm,
                "index": info["index"],
                "custom": True,
                "active": (nm == active_name),
                "used_count": used_counts.get(nm, 0),
            })
            added.add(nm)
    for b_idx, b_nm in _BUILTIN_DIM_STANDARDS:
        if b_nm not in added:
            standards.append({
                "name": b_nm,
                "index": b_idx,
                "custom": False,
                "active": (b_nm == active_name),
                "used_count": used_counts.get(b_nm, 0),
            })
            added.add(b_nm)

    if not active_name:
        if used_counts:
            active_name = max(used_counts.items(), key=lambda kv: kv[1])[0]
        elif standards:
            active_name = standards[0]["name"]
    for st in standards:
        st["active"] = (st["name"] == active_name)

    sorted_classes = [k for k, _ in sorted(dim_classes.items(), key=lambda kv: -kv[1])]
    if "Dimension" not in sorted_classes:
        sorted_classes.append("Dimension")

    return {
        "active_standard": active_name,
        "standards": standards,
        "dim_classes": sorted_classes,
    }


@command("list_dim_standards", mutating=False)
def cmd_list_dim_standards(p):
    """List document custom & built-in dimension standards, dim classes, sheet viewports, and design layers."""
    probe = bool(p.get("probe_custom", True))
    info = _probe_doc_dim_standards(probe_custom=probe)

    viewports = []
    design_layers = []
    for lh in _all_layers():
        lname = vs.GetLName(lh) or ""
        try:
            ltype = int(vs.GetObjectVariableInt(lh, 154))
        except Exception:
            ltype = 1
        if ltype == 2:
            h = vs.FInLayer(lh)
            while h:
                if _type(h) == T_VIEWPORT:
                    sc = _vp_scale(h) or 50.0
                    dnum = ""
                    dtitle = ""
                    try:
                        dnum = str(vs.GetObjectVariableString(h, 1033) or "")
                        dtitle = str(vs.GetObjectVariableString(h, 1032) or "")
                    except Exception:
                        pass
                    dim_cnt = 0
                    try:
                        g = vs.GetVPGroup(h, VP_ANNOTATION)
                        c = vs.FInGroup(g) if g else None
                        while c:
                            if _type(c) == T_DIM:
                                dim_cnt += 1
                            c = vs.NextObj(c)
                    except Exception:
                        pass
                    viewports.append({
                        "sheet": lname,
                        "name": vs.GetName(h) or get_uuid(h),
                        "uuid": get_uuid(h),
                        "drawing_number": dnum,
                        "drawing_title": dtitle,
                        "scale": round(float(sc), 4),
                        "existing_dims": dim_cnt,
                    })
                h = vs.NextObj(h)
        else:
            try:
                sc = float(vs.GetLScale(lh) or 50.0)
            except Exception:
                sc = 50.0
            obj_cnt = 0
            wall_cnt = 0
            dim_cnt = 0
            h = vs.FInLayer(lh)
            while h:
                t = _type(h)
                obj_cnt += 1
                if t == T_WALL:
                    wall_cnt += 1
                elif t == T_DIM:
                    dim_cnt += 1
                h = vs.NextObj(h)
            design_layers.append({
                "name": lname,
                "scale": round(sc, 4),
                "object_count": obj_cnt,
                "wall_count": wall_cnt,
                "existing_dims": dim_cnt,
                "reserved": is_reserved_layer(lname),
            })

    info["viewports"] = viewports
    info["design_layers"] = design_layers
    return info


def _cluster_coords(vals, merge_tol, min_span):
    """Sort coordinate stops, merge near-duplicates within merge_tol, and filter tiny spans < min_span."""
    if not vals:
        return []
    s = sorted(float(v) for v in vals)
    clusters = [[s[0]]]
    for v in s[1:]:
        if v - clusters[-1][-1] <= merge_tol:
            clusters[-1].append(v)
        else:
            clusters.append([v])
    pts = []
    for i, cl in enumerate(clusters):
        if i == 0:
            pts.append(cl[0])
        elif i == len(clusters) - 1:
            pts.append(cl[-1])
        else:
            pts.append(sum(cl) / float(len(cl)))
    if len(pts) <= 2:
        return pts
    kept = [pts[0]]
    outer_hi = pts[-1]
    for p in pts[1:-1]:
        if (p - kept[-1]) >= min_span and (outer_hi - p) >= min_span:
            kept.append(p)
    if (outer_hi - kept[-1]) >= min_span * 0.5:
        kept.append(outer_hi)
    elif len(kept) > 1:
        kept[-1] = outer_hi
    else:
        kept.append(outer_hi)
    return kept


def _extract_auto_dim_features(layer_handles, vp_xf=None, crop_box=None, min_seg=150.0):
    """Collect overall bbox, structural walls/edges, rooms (Spaces), openings (Doors/Windows), and fixtures."""
    overall = [None, None, None, None]
    wall_x_stops = []
    wall_y_stops = []
    edge_x_stops = []
    edge_y_stops = []
    opening_x_stops = []
    opening_y_stops = []
    opening_cx_stops = []
    opening_cy_stops = []
    fixture_x_stops = []
    fixture_y_stops = []
    rooms = []
    fixtures = []
    wall_count = 0
    geom_count = 0

    def _grow(b):
        if overall[0] is None:
            overall[0], overall[1], overall[2], overall[3] = b[0], b[1], b[2], b[3]
        else:
            overall[0] = min(overall[0], b[0])
            overall[1] = min(overall[1], b[1])
            overall[2] = max(overall[2], b[2])
            overall[3] = max(overall[3], b[3])

    def _in_crop(b):
        if crop_box is None:
            return True
        return b[0] <= crop_box[2] and b[2] >= crop_box[0] and b[1] <= crop_box[3] and b[3] >= crop_box[1]

    def _is_fixture_cls(cl):
        low = (cl or "").lower()
        return any(k in low for k in _AUTO_DIM_FIXTURE_KEYWORDS) or low.startswith(
            ("72 ", "73 ", "74 ", "79 ", "81 ", "82 ", "83 ", "86 ", "89 ")
        )

    def _visit(h, depth):
        nonlocal wall_count, geom_count
        while h:
            try:
                t = _type(h)
                if t in (T_DIM, T_TEXT, T_LOCUS, T_LOCUS3D, T_LAYER, T_VIEWPORT):
                    h = vs.NextObj(h)
                    continue
                cl = vs.GetClass(h) or "None"
                raw_b = _bbox(h)
                b = _vp_map_bbox(raw_b, vp_xf) if vp_xf else list(raw_b)
                bw = abs(b[2] - b[0])
                bh = abs(b[3] - b[1])
                if not _in_crop(b) or (bw < 1.0 and bh < 1.0):
                    h = vs.NextObj(h)
                    continue

                if t == T_PARAMETRIC:
                    rec_names = []
                    try:
                        nr = int(vs.NumRecords(h))
                        for ri in range(1, nr + 1):
                            rn = vs.GetName(vs.GetRecord(h, ri))
                            if rn:
                                rec_names.append(str(rn))
                    except Exception:
                        pass
                    if "Title Block Border" in rec_names or "Data Tag" in rec_names:
                        h = vs.NextObj(h)
                        continue
                    if "Space" in rec_names:
                        rname = ""
                        rnum = ""
                        try:
                            rname = str(vs.GetRField(h, "Space", "Name") or "").strip()
                            rnum = str(vs.GetRField(h, "Space", "Number") or "").strip()
                        except Exception:
                            pass
                        if bw >= min_seg and bh >= min_seg:
                            rooms.append({"name": rname, "number": rnum, "bbox": b, "w": bw, "h": bh})
                            _grow(b)
                            geom_count += 1
                    elif any(rn in _AUTO_DIM_OPENING_RECS for rn in rec_names):
                        cx = (b[0] + b[2]) / 2.0
                        cy = (b[1] + b[3]) / 2.0
                        opening_x_stops.extend([b[0], b[2], cx])
                        opening_y_stops.extend([b[1], b[3], cy])
                        opening_cx_stops.append(cx)
                        opening_cy_stops.append(cy)
                        _grow(b)
                        geom_count += 1
                    else:
                        _grow(b)
                        geom_count += 1
                        if bw >= min_seg and bh >= min_seg:
                            fixture_x_stops.extend([b[0], b[2]])
                            fixture_y_stops.extend([b[1], b[3]])
                            fixtures.append({"bbox": b, "w": bw, "h": bh, "class": cl})
                elif t == T_WALL:
                    wall_count += 1
                    geom_count += 1
                    _grow(b)
                    p1 = _vp_map_pt(*_nums(vs.GetSegPt1(h))[:2], vp_xf) if vp_xf else tuple(_nums(vs.GetSegPt1(h))[:2])
                    p2 = _vp_map_pt(*_nums(vs.GetSegPt2(h))[:2], vp_xf) if vp_xf else tuple(_nums(vs.GetSegPt2(h))[:2])
                    dx = abs(p2[0] - p1[0])
                    dy = abs(p2[1] - p1[1])
                    if dx >= min_seg and dy <= max(25.0, dx * 0.05):
                        wall_y_stops.append((p1[1] + p2[1]) / 2.0)
                        wall_x_stops.extend([min(p1[0], p2[0]), max(p1[0], p2[0])])
                    elif dy >= min_seg and dx <= max(25.0, dy * 0.05):
                        wall_x_stops.append((p1[0] + p2[0]) / 2.0)
                        wall_y_stops.extend([min(p1[1], p2[1]), max(p1[1], p2[1])])
                    else:
                        wall_x_stops.extend([b[0], b[2]])
                        wall_y_stops.extend([b[1], b[3]])
                    try:
                        sub = vs.FIn3D(h)
                        while sub:
                            if _type(sub) in (T_PARAMETRIC, T_SYMBOL):
                                sb = _vp_map_bbox(_bbox(sub), vp_xf) if vp_xf else list(_bbox(sub))
                                if abs(sb[2] - sb[0]) >= 100.0 or abs(sb[3] - sb[1]) >= 100.0:
                                    opening_x_stops.extend([sb[0], sb[2]])
                                    opening_y_stops.extend([sb[1], sb[3]])
                                    opening_cx_stops.append((sb[0] + sb[2]) / 2.0)
                                    opening_cy_stops.append((sb[1] + sb[3]) / 2.0)
                            sub = vs.NextObj(sub)
                    except Exception:
                        pass
                elif t == T_SYMBOL:
                    geom_count += 1
                    _grow(b)
                    low_sn = (vs.GetSymName(h) or "").lower()
                    if any(k in low_sn for k in ("door", "deur", "window", "raam", "kozijn")):
                        opening_x_stops.extend([b[0], b[2]])
                        opening_y_stops.extend([b[1], b[3]])
                        opening_cx_stops.append((b[0] + b[2]) / 2.0)
                        opening_cy_stops.append((b[1] + b[3]) / 2.0)
                    elif bw >= min_seg or bh >= min_seg:
                        fixture_x_stops.extend([b[0], b[2]])
                        fixture_y_stops.extend([b[1], b[3]])
                        fixtures.append({"bbox": b, "w": bw, "h": bh, "class": cl})
                elif t in (T_LINE, T_RECT, T_ROUNDRECT, T_POLYGON, T_POLYLINE, T_SLAB, T_OVAL):
                    geom_count += 1
                    _grow(b)
                    if _is_fixture_cls(cl):
                        if bw >= min_seg and bh >= min_seg:
                            fixture_x_stops.extend([b[0], b[2]])
                            fixture_y_stops.extend([b[1], b[3]])
                            fixtures.append({"bbox": b, "w": bw, "h": bh, "class": cl})
                    if bw >= min_seg:
                        edge_x_stops.extend([b[0], b[2]])
                    if bh >= min_seg:
                        edge_y_stops.extend([b[1], b[3]])
                elif t == T_GROUP and depth < MAX_DEPTH:
                    if _is_fixture_cls(cl) and bw >= min_seg and bh >= min_seg:
                        geom_count += 1
                        _grow(b)
                        fixture_x_stops.extend([b[0], b[2]])
                        fixture_y_stops.extend([b[1], b[3]])
                        fixtures.append({"bbox": b, "w": bw, "h": bh, "class": cl})
                    else:
                        _visit(vs.FInGroup(h), depth + 1)
            except Exception:
                pass
            h = vs.NextObj(h)

    for lh in layer_handles:
        _visit(vs.FInLayer(lh), 0)

    return {
        "overall": overall if overall[0] is not None else None,
        "wall_x_stops": wall_x_stops,
        "wall_y_stops": wall_y_stops,
        "edge_x_stops": edge_x_stops,
        "edge_y_stops": edge_y_stops,
        "opening_x_stops": opening_x_stops,
        "opening_y_stops": opening_y_stops,
        "opening_cx_stops": opening_cx_stops,
        "opening_cy_stops": opening_cy_stops,
        "fixture_x_stops": fixture_x_stops,
        "fixture_y_stops": fixture_y_stops,
        "rooms": rooms,
        "fixtures": fixtures,
        "wall_count": wall_count,
        "geom_count": geom_count,
    }


def _plan_auto_dims(
    features,
    scale,
    detail_level="rooms",
    sides=None,
    min_segment_mm=150.0,
    include_openings=False,
    stagger_short=True,
):
    """Build a deduplicated, paper-scaled list of linear dimensions with optional opening chain & short-span stagger."""
    overall = features.get("overall")
    if not overall:
        return []
    xmin, ymin, xmax, ymax = overall
    total_w = xmax - xmin
    total_h = ymax - ymin
    if total_w < 10.0 and total_h < 10.0:
        return []

    lvl = str(detail_level or "rooms").lower()
    if lvl not in ("overall", "rooms", "detailed"):
        lvl = "rooms"
    use_sides = [str(s).lower() for s in (sides or ["top", "right"]) if str(s).lower() in ("top", "bottom", "left", "right")]
    if not use_sides:
        use_sides = ["top", "right"]

    sc = max(1.0, float(scale or 50.0))
    base_off = 9.0 * sc
    tier_step = 7.0 * sc
    merge_tol = max(25.0, min(80.0, min_segment_mm * 0.25))
    short_thresh = 9.0 * sc
    stagger_delta = 1.9 * sc

    raw_wall_x = features["wall_x_stops"] if features["wall_count"] > 0 else features["edge_x_stops"]
    raw_wall_y = features["wall_y_stops"] if features["wall_count"] > 0 else features["edge_y_stops"]

    struct_x = _cluster_coords([xmin, xmax] + raw_wall_x, merge_tol, min_segment_mm) if total_w >= min_segment_mm else []
    struct_y = _cluster_coords([ymin, ymax] + raw_wall_y, merge_tol, min_segment_mm) if total_h >= min_segment_mm else []

    open_x = []
    open_y = []
    if include_openings and lvl in ("rooms", "detailed"):
        ocx = features.get("opening_cx_stops") or []
        ocy = features.get("opening_cy_stops") or []
        if ocx and total_w >= min_segment_mm:
            open_x = _cluster_coords([xmin, xmax] + ocx, max(20.0, merge_tol * 0.6), min_segment_mm)
        if ocy and total_h >= min_segment_mm:
            open_y = _cluster_coords([ymin, ymax] + ocy, max(20.0, merge_tol * 0.6), min_segment_mm)

    det_x = []
    det_y = []
    if lvl == "detailed":
        extra_x = features["opening_x_stops"] + (features["fixture_x_stops"][:80])
        extra_y = features["opening_y_stops"] + (features["fixture_y_stops"][:80])
        if extra_x and total_w >= min_segment_mm:
            det_x = _cluster_coords([xmin, xmax] + raw_wall_x + extra_x, max(20.0, merge_tol * 0.6), min_segment_mm)
        if extra_y and total_h >= min_segment_mm:
            det_y = _cluster_coords([ymin, ymax] + raw_wall_y + extra_y, max(20.0, merge_tol * 0.6), min_segment_mm)

    has_open_x = len(open_x) > 2
    has_open_y = len(open_y) > 2
    has_struct_x = lvl in ("rooms", "detailed") and len(struct_x) > 2
    has_struct_y = lvl in ("rooms", "detailed") and len(struct_y) > 2
    has_det_x = lvl == "detailed" and len(det_x) > max(2, len(struct_x))
    has_det_y = lvl == "detailed" and len(det_y) > max(2, len(struct_y))

    planned = []
    seen_keys = set()

    def _add(category, ax, p1, p2, lane, side):
        span = abs(p2[0] - p1[0]) if ax == "h" else abs(p2[1] - p1[1])
        if span < min_segment_mm * 0.5:
            return
        k = (ax, round(min(p1[0], p2[0]), 0), round(max(p1[0], p2[0]), 0), round(min(p1[1], p2[1]), 0), round(max(p1[1], p2[1]), 0), round(lane, 0))
        if k in seen_keys:
            return
        seen_keys.add(k)
        planned.append({
            "category": category,
            "axis": ax,
            "p1": (float(p1[0]), float(p1[1])),
            "p2": (float(p2[0]), float(p2[1])),
            "lane": float(lane),
            "side": side,
            "span_mm": round(span, 1),
        })

    def _add_chain(category, ax, coords, ref_coord, base_lane, side, sgn):
        prev_short = False
        flip = False
        for i in range(len(coords) - 1):
            a, b = coords[i], coords[i + 1]
            span = abs(b - a)
            lane = base_lane
            is_short = span < short_thresh
            if stagger_short and is_short and prev_short:
                flip = not flip
                if flip:
                    lane = base_lane + sgn * stagger_delta
            else:
                flip = False
            prev_short = is_short
            if ax == "h":
                _add(category, "h", (a, ref_coord), (b, ref_coord), lane, side)
            else:
                _add(category, "v", (ref_coord, a), (ref_coord, b), lane, side)

    # Horizontal sides (top / bottom)
    for side in ("top", "bottom"):
        if side not in use_sides or total_w < min_segment_mm:
            continue
        ref_y = ymax if side == "top" else ymin
        sgn = 1.0 if side == "top" else -1.0
        tier = 0
        if has_open_x:
            _add_chain("opening_chain", "h", open_x, ref_y, ref_y + sgn * (base_off + tier * tier_step), side, sgn)
            tier += 1
        if has_det_x:
            _add_chain("detail_chain", "h", det_x, ref_y, ref_y + sgn * (base_off + tier * tier_step), side, sgn)
            tier += 1
        if has_struct_x:
            _add_chain("wall_chain", "h", struct_x, ref_y, ref_y + sgn * (base_off + tier * tier_step), side, sgn)
            tier += 1
        overall_lane = ref_y + sgn * (base_off + tier * tier_step)
        _add("overall", "h", (xmin, ref_y), (xmax, ref_y), overall_lane, side)

    # Vertical sides (right / left)
    for side in ("right", "left"):
        if side not in use_sides or total_h < min_segment_mm:
            continue
        ref_x = xmax if side == "right" else xmin
        sgn = 1.0 if side == "right" else -1.0
        tier = 0
        if has_open_y:
            _add_chain("opening_chain", "v", open_y, ref_x, ref_x + sgn * (base_off + tier * tier_step), side, sgn)
            tier += 1
        if has_det_y:
            _add_chain("detail_chain", "v", det_y, ref_x, ref_x + sgn * (base_off + tier * tier_step), side, sgn)
            tier += 1
        if has_struct_y:
            _add_chain("wall_chain", "v", struct_y, ref_x, ref_x + sgn * (base_off + tier * tier_step), side, sgn)
            tier += 1
        overall_lane = ref_x + sgn * (base_off + tier * tier_step)
        _add("overall", "v", (ref_x, ymin), (ref_x, ymax), overall_lane, side)

    # Interior Room clear width & depth dimensions (Level 2 & 3)
    if lvl in ("rooms", "detailed"):
        for rm in features.get("rooms") or []:
            rb = rm["bbox"]
            rw = rb[2] - rb[0]
            rh = rb[3] - rb[1]
            if abs(rw - total_w) < 80.0 and abs(rh - total_h) < 80.0:
                continue
            if rw >= min_segment_mm and rh >= min_segment_mm:
                cy_low = rb[1] + rh * 0.22
                cx_left = rb[0] + rw * 0.22
                _add("room", "h", (rb[0], cy_low), (rb[2], cy_low), cy_low, "top")
                _add("room", "v", (cx_left, rb[1]), (cx_left, rb[3]), cx_left, "right")

    # Key Fixture / Furniture dimensions (Level 3 only)
    if lvl == "detailed":
        f_sorted = sorted(features.get("fixtures") or [], key=lambda f: -(f["w"] * f["h"]))
        added_fx = 0
        fx_seen = set()
        for fx in f_sorted:
            if added_fx >= 16:
                break
            fb = fx["bbox"]
            fw, fh = fx["w"], fx["h"]
            if fw < max(400.0, min_segment_mm) or fh < max(350.0, min_segment_mm):
                continue
            key = (round(fb[0] / 50.0), round(fb[1] / 50.0), round(fw / 50.0), round(fh / 50.0))
            if key in fx_seen:
                continue
            fx_seen.add(key)
            off_fx = 3.5 * sc
            _add("fixture", "h", (fb[0], fb[3]), (fb[2], fb[3]), fb[3] + off_fx, "top")
            _add("fixture", "v", (fb[2], fb[1]), (fb[2], fb[3]), fb[2] + off_fx, "right")
            added_fx += 1

    return planned


def _place_centered_auto_dim(item, scale, dim_class, dim_std_name, dim_std_idx, vp=None):
    """Create one linear dimension with exact scale, dimension standard, and centered dimension text."""
    ax = item["axis"]
    p1 = item["p1"]
    p2 = item["p2"]
    lane = item["lane"]
    side = item["side"]
    nrm = _side_normal(side, ax, p1, p2)
    ref = p1[1] if ax == "h" else p1[0]
    mag = abs(lane - ref)
    warns = []

    if mag < 1.0:
        dt = DIM_TYPE[ax]
        vs.LinearDim(p1, p2, 0.0, dt, 771, 770, 0.5)
        h = vs.LNewObj()
        err = None if h else "no object created"
    else:
        h, _sign, _flipped, err = _create_linear_dim_raw(ax, p1, p2, lane, mag, nrm)
    if not h:
        return None, None, err or "dimension creation failed", warns

    _decorate(h, {"class": dim_class}, warns)
    uid = get_uuid(h)

    if vp is not None:
        added = vs.AddVPAnnotationObject(vp, h)
        h2 = vs.GetObjectByUuid(uid) or h
        if not added or not vs.IsVPGroupContainedObject(h2, VP_ANNOTATION):
            try:
                vs.DelObject(h2)
            except Exception:
                pass
            return None, None, "could not move dimension into viewport annotation group", warns
        h = h2
        _apply_dim_standard(h, dim_std_name, dim_std_idx, warns)
        _apply_dim_style(h, scale, warns, show_value=True, center_text=True)
    else:
        _apply_dim_standard(h, dim_std_name, dim_std_idx, warns)
        _center_dim_text(h, warns)
        try:
            vs.ResetObject(h)
            vs.ResetBBox(h)
        except Exception as e:
            warns.append("dimension reset failed: %s" % e)

    return h, uid, None, warns


@command("auto_dimension")
def cmd_auto_dimension(p):
    """Automatically dimension selected sheet viewports ('viewports') or design layers ('design_layer')."""
    mode = str(p.get("mode") or "viewports").lower()
    if mode not in ("viewports", "design_layer"):
        raise ValueError("mode must be 'viewports' or 'design_layer'")

    detail_level = str(p.get("detail_level") or "rooms").lower()
    if detail_level not in ("overall", "rooms", "detailed"):
        raise ValueError("detail_level must be 'overall', 'rooms', or 'detailed'")

    sides = p.get("sides") or ["top", "right"]
    min_seg = max(20.0, float(p.get("min_segment_mm", 150.0)))
    dry_run = bool(p.get("dry_run", False))
    clear_existing = bool(p.get("clear_existing", False))
    include_openings = bool(p.get("include_openings", False))
    stagger_short = bool(p.get("stagger_short", True))
    req_std = str(p.get("dim_standard") or "auto").strip()
    req_cls = str(p.get("dim_class") or "auto").strip()

    std_info = _probe_doc_dim_standards(probe_custom=True)
    std_by_name = {s["name"].lower(): s for s in std_info["standards"]}

    if not req_std or req_std.lower() == "auto":
        chosen_std_name = std_info["active_standard"] or "Arch"
    else:
        matched = std_by_name.get(req_std.lower())
        chosen_std_name = matched["name"] if matched else req_std
    matched_std = std_by_name.get(chosen_std_name.lower())
    chosen_std_idx = matched_std["index"] if matched_std else None

    if not req_cls or req_cls.lower() == "auto":
        chosen_cls = std_info["dim_classes"][0] if std_info["dim_classes"] else "Dimension"
    else:
        chosen_cls = req_cls

    targets_report = []
    total_planned = 0
    total_created = 0
    total_cleared = 0
    total_errors = 0

    if mode == "viewports":
        req_vps = p.get("viewports")
        targets = []
        if req_vps:
            for item in req_vps:
                if isinstance(item, dict):
                    sh = str(item.get("sheet") or "")
                    vref = item.get("viewport") or item.get("uuid") or item.get("name")
                    if sh and vref:
                        vp_h = _vp_find(sh, vref)
                        targets.append((sh, vp_h))
        else:
            for lh in _all_layers():
                try:
                    if int(vs.GetObjectVariableInt(lh, 154)) != 2:
                        continue
                except Exception:
                    continue
                sh = vs.GetLName(lh) or ""
                h = vs.FInLayer(lh)
                while h:
                    if _type(h) == T_VIEWPORT:
                        targets.append((sh, h))
                    h = vs.NextObj(h)

        if not targets:
            return {
                "mode": mode,
                "detail_level": detail_level,
                "dim_standard": chosen_std_name,
                "dim_class": chosen_cls,
                "include_openings": include_openings,
                "dry_run": dry_run,
                "targets": [],
                "total_planned": 0,
                "total_created": 0,
                "warning": "No sheet viewports found to dimension.",
            }

        for sh, vp in targets:
            vp_name = vs.GetName(vp) or get_uuid(vp)
            sc = _vp_scale(vp) or 50.0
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

            vis_layers = []
            for lh in _all_layers():
                try:
                    if int(vs.GetObjectVariableInt(lh, 154)) == 2:
                        continue
                    ok, vis = vs.GetVPLayerVisibility(vp, lh)
                    if ok and vis == 0:
                        vis_layers.append(lh)
                except Exception:
                    pass

            feats = _extract_auto_dim_features(vis_layers, vp_xf=xf, crop_box=crop_box, min_seg=min_seg)
            plan = _plan_auto_dims(
                feats, sc,
                detail_level=detail_level,
                sides=sides,
                min_segment_mm=min_seg,
                include_openings=include_openings,
                stagger_short=stagger_short,
            )
            total_planned += len(plan)

            by_cat = {}
            for item in plan:
                by_cat[item["category"]] = by_cat.get(item["category"], 0) + 1

            t_rep = {
                "target": "%s / %s" % (sh, vp_name),
                "sheet": sh,
                "viewport": vp_name,
                "uuid": get_uuid(vp),
                "scale": round(float(sc), 4),
                "dim_standard": chosen_std_name,
                "dim_class": chosen_cls,
                "planned": len(plan),
                "by_category": by_cat,
                "created": 0,
                "cleared": 0,
                "errors": 0,
                "uuids": [],
            }

            if not dry_run and plan:
                CTX.goto_layer(sh)
                if clear_existing:
                    try:
                        g = vs.GetVPGroup(vp, VP_ANNOTATION)
                        c = vs.FInGroup(g) if g else None
                        to_del = []
                        while c:
                            if _type(c) == T_DIM:
                                to_del.append(c)
                            c = vs.NextObj(c)
                        for dh in to_del:
                            vs.DelObject(dh)
                            t_rep["cleared"] += 1
                            total_cleared += 1
                    except Exception:
                        pass
                for item in plan:
                    h, uid, err, _w = _place_centered_auto_dim(
                        item, sc, chosen_cls, chosen_std_name, chosen_std_idx, vp=vp
                    )
                    if err:
                        t_rep["errors"] += 1
                        total_errors += 1
                    else:
                        t_rep["created"] += 1
                        total_created += 1
                        t_rep["uuids"].append(uid)
            targets_report.append(t_rep)
    else:
        req_layers = [str(x) for x in (p.get("layers") or []) if str(x).strip()]
        if not req_layers and p.get("layer"):
            req_layers = [str(p["layer"]).strip()]
        if not req_layers:
            raise ValueError("design_layer mode requires 'layers' (or 'layer')")

        for lname in req_layers:
            guard_layer(lname)
            lh = vs.GetLayerByName(lname)
            if not lh:
                targets_report.append({"target": lname, "layer": lname, "error": "layer not found"})
                total_errors += 1
                continue
            try:
                if int(vs.GetObjectVariableInt(lh, 154)) == 2:
                    targets_report.append({"target": lname, "layer": lname, "error": "is a sheet layer; use mode='viewports'"})
                    total_errors += 1
                    continue
            except Exception:
                pass
            sc = float(vs.GetLScale(lh) or 50.0)
            feats = _extract_auto_dim_features([lh], vp_xf=None, crop_box=None, min_seg=min_seg)
            plan = _plan_auto_dims(
                feats, sc,
                detail_level=detail_level,
                sides=sides,
                min_segment_mm=min_seg,
                include_openings=include_openings,
                stagger_short=stagger_short,
            )
            total_planned += len(plan)

            by_cat = {}
            for item in plan:
                by_cat[item["category"]] = by_cat.get(item["category"], 0) + 1

            t_rep = {
                "target": lname,
                "layer": lname,
                "scale": round(sc, 4),
                "dim_standard": chosen_std_name,
                "dim_class": chosen_cls,
                "planned": len(plan),
                "by_category": by_cat,
                "created": 0,
                "cleared": 0,
                "errors": 0,
                "uuids": [],
            }

            if not dry_run and plan:
                CTX.goto_layer(lname)
                if clear_existing:
                    to_del = []
                    c = vs.FInLayer(lh)
                    while c:
                        if _type(c) == T_DIM:
                            to_del.append(c)
                        c = vs.NextObj(c)
                    for dh in to_del:
                        vs.DelObject(dh)
                        t_rep["cleared"] += 1
                        total_cleared += 1
                for item in plan:
                    h, uid, err, _w = _place_centered_auto_dim(
                        item, sc, chosen_cls, chosen_std_name, chosen_std_idx, vp=None
                    )
                    if err:
                        t_rep["errors"] += 1
                        total_errors += 1
                    else:
                        t_rep["created"] += 1
                        total_created += 1
                        t_rep["uuids"].append(uid)
            targets_report.append(t_rep)

    if not dry_run and (total_created > 0 or total_cleared > 0):
        CTX.changed = True

    return {
        "mode": mode,
        "detail_level": detail_level,
        "sides": sides,
        "dim_standard": chosen_std_name,
        "dim_class": chosen_cls,
        "include_openings": include_openings,
        "stagger_short": stagger_short,
        "centered_text": True,
        "dry_run": dry_run,
        "targets": targets_report,
        "total_planned": total_planned,
        "total_created": total_created,
        "total_cleared": total_cleared,
        "total_errors": total_errors,
    }
