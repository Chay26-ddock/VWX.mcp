"""Auto-Tagging Engine for Vectorworks (Furniture, Lighting, Walls, Plinths, Electrical).

Supports both Design Layers and Sheet Layer Viewport Annotations, 2D collision avoidance
with optional leader lines, and optional missing Record Format attachment.
Extracted cleanly from cmd_draw.py. Strictly Python 3.9.2 compatible and stdlib-only.
"""
import math
import re
import vs

try:
    from .vw_utils import (
        CTX,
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
        T_SYMDEF,
        T_TEXT,
        T_VIEWPORT,
        T_WALL,
        VP_ANNOTATION,
        _all_layers,
        _bbox,
        _class_list,
        _records,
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
        T_SYMDEF,
        T_TEXT,
        T_VIEWPORT,
        T_WALL,
        VP_ANNOTATION,
        _all_layers,
        _bbox,
        _class_list,
        _records,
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

T_LIGHT = 81
T_RECORD_DEF = 47

TAG_CATEGORY_ORDER = ("furniture", "lighting", "walls", "plinths", "electrical")

TAG_CATEGORY_META = {
    "furniture": {
        "label": "Furniture",
        "prefix": "F",
        "style_kw": ("lf ", "lf_", "lf-", "loose furn", "furn", "ffe", "ff&e", "meub", "ff "),
        "preferred_classes": (
            "82 STANDARD FURNITURE-text & dimensions",
            "72 MILLWORK-text & dimensions",
        ),
        "class_kw": ("furniture", "meubilair", "millwork", "ffe", "ff&e"),
        "default_class": "82 STANDARD FURNITURE-text & dimensions",
    },
    "lighting": {
        "label": "Lighting",
        "prefix": "L",
        "style_kw": ("light", "lamp", "lum", "verl", "lt ", "lt-", "li "),
        "preferred_classes": (
            "63 LIGHTING-text & dimensions",
        ),
        "class_kw": ("lighting", "verlichting", "lamp", "luminaire"),
        "default_class": "63 LIGHTING-text & dimensions",
    },
    "walls": {
        "label": "Walls",
        "prefix": "W",
        "style_kw": ("wall", "wand", "wf", "partition", "wt"),
        "preferred_classes": (
            "42 INNER WALL FINISH-text & dimensions",
            "22 INNER WALL-text & dimensions",
        ),
        "class_kw": ("wall finish", "inner wall", "wall", "wand"),
        "default_class": "42 INNER WALL FINISH-text & dimensions",
    },
    "plinths": {
        "label": "Plinths",
        "prefix": "PL",
        "style_kw": ("plint", "plinth", "skirt", "baseboard", "ffl", "floor"),
        "preferred_classes": (
            "43 FLOOR FINISH-TAGS",
            "43 FLOOR FINISH-text & dimensions",
        ),
        "class_kw": ("plint", "plinth", "skirt", "baseboard", "floor finish"),
        "default_class": "43 FLOOR FINISH-TAGS",
    },
    "electrical": {
        "label": "Electrical",
        "prefix": "E",
        "style_kw": ("elec", "elek", "power", "data", "socket", "wcd", "e-inst", "e inst", "el "),
        "preferred_classes": (
            "60 E INSTALLATIONS-text & dimensions",
            "60 DATA & E INSTALLATIONS-text & dimensions",
        ),
        "class_kw": ("e installation", "e installatie", "data", "elec", "elek", "power"),
        "default_class": "60 E INSTALLATIONS-text & dimensions",
    },
}

_TAG_EXCLUDE_CLASS_KW = (
    "text", "dim", "tag", "label", "annot", "hatch", "note",
    "schedule", "legend", "title", "grid", "axis", "crop", "viewport",
    "section line", "elevation", "callout", "marker",
)

_TAG_SKIP_PIO_NAMES = (
    "Data Tag", "Space", "Door", "Window", "Title Block Border",
    "Drawing Label", "North Arrow", "Scale Bar", "Reference Marker",
    "Detail-Callout Marker", "Section-Elevation Line", "Callout",
    "Graphic Legend", "Stake Object", "Grid Line",
)

_PLINTH_CODE_RE = re.compile(r"(?:^|[\s_\-/])pl\d+", re.IGNORECASE)
_WALL_CODE_RE = re.compile(r"(?:^|[\s_\-/])wf\d+", re.IGNORECASE)
_SHORT_CODE_RE = re.compile(r"\b([A-Z]{1,4}[-]?\d{1,3}[A-Z]?)\b")
_TAG_SYM_RE = re.compile(r"(?:^|[\s_\-/])(tags?|id[\-_ ]?tags?|labels?|callouts?|markers?)(?:$|[\s_\-/])", re.IGNORECASE)


def _obj_record_names(h):
    """Return list of record names attached to handle h."""
    names = []
    try:
        n = int(vs.NumRecords(h) or 0)
        for i in range(1, n + 1):
            rh = vs.GetRecord(h, i)
            if rh:
                rn = vs.GetName(rh) or ""
                if rn:
                    names.append(rn)
    except Exception:
        pass
    return names


def _is_data_tag_obj(h):
    """Return True if handle h is a Vectorworks Data Tag PIO."""
    if _type(h) != T_PARAMETRIC:
        return False
    for rn in _obj_record_names(h):
        if rn == "Data Tag":
            return True
    return False


def _is_excluded_tag_class(cls_low):
    return any(kw in cls_low for kw in _TAG_EXCLUDE_CLASS_KW)


def _discover_tag_resources():
    """Return (data_tag_styles, tag_symbols, record_formats) from the active document."""
    data_tag_styles = []
    tag_symbols = []
    record_formats = []
    seen_styles = set()
    seen_syms = set()
    seen_recs = set()
    try:
        res_id, count = vs.BuildResourceList(T_SYMDEF, 0, "")
        for i in range(1, int(count or 0) + 1):
            name = vs.GetNameFromResourceList(res_id, i) or ""
            if not name:
                continue
            h = vs.GetResourceFromList(res_id, i)
            if not h:
                continue
            is_dt_style = False
            try:
                ch = vs.FInSymDef(h)
                steps = 0
                while ch and steps < 64:
                    steps += 1
                    if _is_data_tag_obj(ch):
                        is_dt_style = True
                        break
                    ch = vs.NextObj(ch)
            except Exception:
                pass
            if is_dt_style:
                if name not in seen_styles:
                    seen_styles.add(name)
                    data_tag_styles.append(name)
            else:
                if _TAG_SYM_RE.search(name):
                    if name not in seen_syms:
                        seen_syms.add(name)
                        tag_symbols.append(name)
    except Exception:
        pass

    try:
        r_id, r_cnt = vs.BuildResourceList(T_RECORD_DEF, 0, "")
        for i in range(1, int(r_cnt or 0) + 1):
            rn = (vs.GetNameFromResourceList(r_id, i) or "").strip()
            if rn and rn not in seen_recs and not rn.startswith("IFC"):
                seen_recs.add(rn)
                record_formats.append(rn)
    except Exception:
        pass

    data_tag_styles.sort(key=lambda s: s.lower())
    tag_symbols.sort(key=lambda s: s.lower())
    record_formats.sort(key=lambda s: s.lower())
    return data_tag_styles, tag_symbols, record_formats


def _classify_tag_object(h, cls_name, sym_name, pio_name):
    """Classify a top-level design-layer object into one of TAG_CATEGORY_ORDER, or None."""
    t = _type(h)
    if t in (T_DIM, T_TEXT, T_LOCUS, T_LOCUS3D, T_VIEWPORT, T_LAYER, T_SYMDEF):
        return None
    if t == T_PARAMETRIC:
        if pio_name in _TAG_SKIP_PIO_NAMES or _is_data_tag_obj(h):
            return None

    cls_low = (cls_name or "").lower()
    sym_low = (sym_name or "").lower()
    pio_low = (pio_name or "").lower()

    if _is_excluded_tag_class(cls_low):
        return None

    is_plinth_cls = (
        any(k in cls_low for k in ("plinth", "plint", "skirting", "baseboard", "sokkel", "podium"))
        or bool(_PLINTH_CODE_RE.search(cls_low))
    )
    is_plinth_sym = any(k in sym_low for k in ("plinth", "plint", "skirting", "baseboard", "sokkel"))
    if is_plinth_cls or is_plinth_sym:
        if t in (T_SYMBOL, T_PARAMETRIC, T_GROUP, T_POLYGON, T_POLYLINE, T_RECT, T_ROUNDRECT, T_EXTRUDE, T_WALL, T_SLAB, T_LINE):
            return "plinths"

    if t == T_LIGHT:
        return "lighting"
    is_light_cls = any(k in cls_low for k in (
        "63 lighting", "lighting", "verlichting", "luminaire", "armatuur",
    ))
    is_light_sym = any(k in sym_low for k in (
        "light", "lamp", "spot", "pendant", "sconce", "luminaire", "downlight", "armatuur", "tracklight",
    ))
    if is_light_cls or is_light_sym or "lighting" in pio_low:
        if t in (T_SYMBOL, T_PARAMETRIC, T_GROUP, T_RECT, T_OVAL, T_ROUNDRECT, T_POLYGON, T_POLYLINE, T_EXTRUDE):
            return "lighting"

    is_elec_cls = any(k in cls_low for k in (
        "60 e installation", "60 data", "e installation", "e installatie",
        "electrical", "elektra", "power", "socket", "outlet", "switch",
        "wcd", "stopcontact", "floorbox", "floor box", "telecom", "av-inst",
    ))
    is_elec_sym = any(k in sym_low for k in (
        "socket", "outlet", "switch", "wcd", "rj45", "floorbox", "floor box",
        "stopcontact", "schakelaar", "thermostat", "intercom", "elektra", "data point", "power",
    ))
    if is_elec_cls or is_elec_sym:
        if t in (T_SYMBOL, T_PARAMETRIC, T_GROUP, T_RECT, T_OVAL, T_ROUNDRECT, T_POLYGON, T_POLYLINE, T_EXTRUDE):
            return "electrical"

    if t == T_WALL:
        return "walls"
    is_wall_cls = (
        any(k in cls_low for k in (
            "21 exterior wall", "22 inner wall", "42 inner wall finish",
            "wall finish", "inner wall", "exterior wall", "partition",
            "wandafwerking", "accent wall", "acoustic wall", "glass wall",
        ))
        or bool(_WALL_CODE_RE.search(cls_low))
    )
    if is_wall_cls:
        if t in (T_SYMBOL, T_PARAMETRIC, T_GROUP, T_POLYGON, T_POLYLINE, T_RECT, T_EXTRUDE):
            return "walls"

    is_furn_cls = any(k in cls_low for k in (
        "82 standard furniture", "72 millwork", "furniture", "meubilair",
        "ff&e", "ffe", "millwork", "seating", "loose furn", "fixed furn",
    ))
    is_furn_sym = any(k in sym_low for k in (
        "chair", "desk", "table", "sofa", "stool", "bench", "cabinet",
        "credence", "credenza", "wardrobe", "locker", "bookcase", "shelf",
        "stoel", "tafel", "bureau", "bank", "kast", "poef", "ottoman", "lounge",
    ))
    if is_furn_cls or is_furn_sym:
        if t in (T_SYMBOL, T_PARAMETRIC, T_GROUP):
            return "furniture"

    return None


def _suggest_tag_defaults(data_tag_styles, classes):
    """Suggest best (style, tag_class) for each of the 5 categories based on document resources."""
    cls_set = set(classes)
    cls_low_map = {c.lower(): c for c in classes}
    suggestions = {}
    for cat in TAG_CATEGORY_ORDER:
        meta = TAG_CATEGORY_META[cat]
        best_style = "__studio_badge__"
        for kw in meta["style_kw"]:
            hit = None
            for st in data_tag_styles:
                if kw in st.lower():
                    hit = st
                    break
            if hit:
                best_style = hit
                break

        best_cls = meta["default_class"]
        found_cls = None
        for pref in meta["preferred_classes"]:
            if pref in cls_set:
                found_cls = pref
                break
            if pref.lower() in cls_low_map:
                found_cls = cls_low_map[pref.lower()]
                break
        if not found_cls:
            for c in classes:
                cl = c.lower()
                if any(k in cl for k in meta["class_kw"]) and any(t in cl for t in ("tag", "text", "dim", "label")):
                    found_cls = c
                    break
        if found_cls:
            best_cls = found_cls

        suggestions[cat] = {
            "category": cat,
            "label": meta["label"],
            "style": best_style,
            "tag_class": best_cls,
        }
    return suggestions


def _tag_bbox(h, vp_xf=None):
    """Return normalized dict {x1, y1, x2, y2, w, h} or None."""
    try:
        bb = _bbox(h)
        if not bb or len(bb) < 4:
            return None
        if vp_xf is not None:
            bb = _vp_map_bbox(bb, vp_xf)
        x1, y1, x2, y2 = float(bb[0]), float(bb[1]), float(bb[2]), float(bb[3])
        return {"x1": x1, "y1": y1, "x2": x2, "y2": y2, "w": abs(x2 - x1), "h": abs(y2 - y1)}
    except Exception:
        return None


def _scan_layer_tag_candidates(lh, vp_xf=None, crop_box=None):
    """Scan a design layer and return (candidates_by_cat, existing_tag_points, existing_tag_rects, existing_dt_count)."""
    by_cat = {cat: [] for cat in TAG_CATEGORY_ORDER}
    tag_points = []
    tag_rects = []
    dt_count = 0

    def _in_crop(bb):
        if crop_box is None:
            return True
        return bb["x1"] <= crop_box[2] and bb["x2"] >= crop_box[0] and bb["y1"] <= crop_box[3] and bb["y2"] >= crop_box[1]

    h = vs.FInLayer(lh)
    while h:
        t = _type(h)
        cls_name = vs.GetClass(h) or ""
        cls_low = cls_name.lower()

        if _is_data_tag_obj(h):
            dt_count += 1
            bb = _tag_bbox(h, vp_xf=vp_xf)
            if bb and _in_crop(bb):
                tag_points.append(((bb["x1"] + bb["x2"]) * 0.5, (bb["y1"] + bb["y2"]) * 0.5, cls_low))
                tag_rects.append((bb["x1"], bb["y1"], bb["x2"], bb["y2"]))
            h = vs.NextObj(h)
            continue

        if ("tag" in cls_low or "text & dimensions" in cls_low) and t in (T_GROUP, T_SYMBOL, T_TEXT):
            bb = _tag_bbox(h, vp_xf=vp_xf)
            if bb and _in_crop(bb) and max(bb["w"], bb["h"]) <= 2500.0:
                tag_points.append(((bb["x1"] + bb["x2"]) * 0.5, (bb["y1"] + bb["y2"]) * 0.5, cls_low))
                tag_rects.append((bb["x1"], bb["y1"], bb["x2"], bb["y2"]))
            h = vs.NextObj(h)
            continue

        sym_name = ""
        pio_name = ""
        if t == T_SYMBOL:
            try:
                sym_name = vs.GetSymName(h) or ""
            except Exception:
                sym_name = ""
        elif t == T_PARAMETRIC:
            rnames = _obj_record_names(h)
            pio_name = rnames[0] if rnames else ""

        cat = _classify_tag_object(h, cls_name, sym_name, pio_name)
        if cat:
            bb = _tag_bbox(h, vp_xf=vp_xf)
            if bb and _in_crop(bb):
                if cat in ("walls", "plinths") and max(bb["w"], bb["h"]) < 150.0:
                    h = vs.NextObj(h)
                    continue
                if cat in ("furniture", "lighting", "electrical") and max(bb["w"], bb["h"]) < 10.0:
                    h = vs.NextObj(h)
                    continue
                by_cat[cat].append({
                    "h": h,
                    "type": t,
                    "class": cls_name,
                    "sym_name": sym_name,
                    "pio_name": pio_name,
                    "bb": bb,
                    "cx": (bb["x1"] + bb["x2"]) * 0.5,
                    "cy": (bb["y1"] + bb["y2"]) * 0.5,
                })
        h = vs.NextObj(h)

    return by_cat, tag_points, tag_rects, dt_count


def _scan_vp_existing_tags(vp):
    """Collect existing tag points & rects already sitting in a viewport's annotation group."""
    pts = []
    rects = []
    dt_cnt = 0
    try:
        g = vs.GetVPGroup(vp, VP_ANNOTATION)
        c = vs.FInGroup(g) if g else None
        while c:
            t = _type(c)
            cls_low = (vs.GetClass(c) or "").lower()
            is_dt = _is_data_tag_obj(c)
            if is_dt or (("tag" in cls_low or "text & dimensions" in cls_low) and t in (T_GROUP, T_SYMBOL, T_TEXT)):
                if is_dt:
                    dt_cnt += 1
                bb = _tag_bbox(c)
                if bb and max(bb["w"], bb["h"]) <= 3500.0:
                    pts.append(((bb["x1"] + bb["x2"]) * 0.5, (bb["y1"] + bb["y2"]) * 0.5, cls_low))
                    rects.append((bb["x1"], bb["y1"], bb["x2"], bb["y2"]))
            c = vs.NextObj(c)
    except Exception:
        pass
    return pts, rects, dt_cnt


def _is_candidate_already_tagged(cand, tag_points, layer_scale):
    """Proximity check to avoid double-tagging items that already have a tag."""
    if not tag_points:
        return False
    bb = cand["bb"]
    cx, cy = cand["cx"], cand["cy"]
    pad = max(320.0, 6.5 * float(layer_scale or 50.0))
    is_compact = max(bb["w"], bb["h"]) <= 3200.0

    for tx, ty, _tcls in tag_points:
        if is_compact:
            if (bb["x1"] - pad) <= tx <= (bb["x2"] + pad) and (bb["y1"] - pad) <= ty <= (bb["y2"] + pad):
                return True
        else:
            if abs(tx - cx) <= pad and abs(ty - cy) <= pad:
                return True
    return False


def _rects_overlap(a, b, pad=0.0):
    return not (
        (a[2] + pad) < b[0]
        or (b[2] + pad) < a[0]
        or (a[3] + pad) < b[1]
        or (b[3] + pad) < a[1]
    )


def _find_non_overlapping_slot(cx, cy, tag_w, tag_h, placed_rects, pad):
    """Spiral-search around (cx, cy) to find the closest collision-free rectangle slot."""
    hw = tag_w * 0.5
    hh = tag_h * 0.5

    def _free(x, y):
        cand = (x - hw, y - hh, x + hw, y + hh)
        for r in placed_rects:
            if _rects_overlap(cand, r, pad=pad):
                return False, cand
        return True, cand

    ok, rect = _free(cx, cy)
    if ok:
        return cx, cy, rect, False

    # 3 concentric rings × 8 compass directions
    rings = (
        (tag_w * 0.95, tag_h * 1.25),
        (tag_w * 1.7, tag_h * 2.2),
        (tag_w * 2.5, tag_h * 3.2),
    )
    angles = (
        (0.0, 1.0), (1.0, 0.0), (0.0, -1.0), (-1.0, 0.0),
        (0.707, 0.707), (0.707, -0.707), (-0.707, -0.707), (-0.707, 0.707),
    )
    for rx, ry in rings:
        for dx, dy in angles:
            nx = cx + dx * rx
            ny = cy + dy * ry
            ok, rect = _free(nx, ny)
            if ok:
                return nx, ny, rect, True

    # Fallback: place just above the cluster
    ny = cy + tag_h * 3.8
    return cx, ny, (cx - hw, ny - hh, cx + hw, ny + hh), True


def _derive_badge_label(cand, cat, seq_num):
    """Derive a clean, human-readable studio code for a Studio Callout Badge."""
    try:
        recs = _records(cand["h"])
        for rname, fields in recs.items():
            if rname.lower() == "data tag":
                continue
            for key_pref in ("code", "tag", "mark", "item code", "type mark", "finish code", "id", "reference", "ref", "number"):
                for fk, fv in fields.items():
                    fkl = fk.lower().strip()
                    if fkl == key_pref or fkl.endswith(" " + key_pref) or fkl.endswith("_" + key_pref):
                        val = str(fv or "").strip()
                        if val and val not in ("0", "-", "N/A", "None") and len(val) <= 22:
                            return val
    except Exception:
        pass

    cls_name = cand.get("class") or ""
    if cat in ("walls", "plinths"):
        m = _SHORT_CODE_RE.search(cls_name)
        if m:
            return m.group(1).upper()

    sym_name = (cand.get("sym_name") or "").strip()
    if sym_name:
        m = _SHORT_CODE_RE.search(sym_name)
        if m and len(m.group(1)) >= 3:
            return m.group(1).upper()
        clean = re.sub(r"[^A-Za-z0-9\-_ ]+", "", sym_name).strip()
        if clean:
            return clean[:16]

    prefix = TAG_CATEGORY_META[cat]["prefix"]
    return "%s-%02d" % (prefix, seq_num)


def _place_studio_callout_badge(tx, ty, label_text, layer_scale, tag_cls, leader_from=None):
    """Create a crisp paper-scaled vector callout badge (+ optional thin leader) grouped on tag_cls."""
    sc = max(1.0, float(layer_scale or 50.0))
    txt = str(label_text or "TAG").strip()[:22] or "TAG"
    h_mm = 3.8 * sc
    w_mm = max(7.5 * sc, (len(txt) * 1.85 + 3.2) * sc)
    rx = 1.2 * sc

    vs.BeginGroup()
    try:
        if leader_from is not None:
            ax, ay = float(leader_from[0]), float(leader_from[1])
            dist = math.hypot(tx - ax, ty - ay)
            if dist > h_mm * 0.7:
                vs.MoveTo(ax, ay)
                vs.LineTo(tx, ty)
                h_ln = vs.LNewObj()
                if h_ln:
                    try:
                        vs.SetPenFore(h_ln, (20000, 20000, 20000))
                        vs.SetLW(h_ln, 4)
                    except Exception:
                        pass
                    if tag_cls:
                        vs.SetClass(h_ln, tag_cls)

        vs.RRect((tx - w_mm * 0.5, ty + h_mm * 0.5), (tx + w_mm * 0.5, ty - h_mm * 0.5), (rx, rx))
        h_box = vs.LNewObj()
        if h_box:
            try:
                vs.SetFPat(h_box, 1)
                vs.SetFillBack(h_box, (65535, 65535, 65535))
                vs.SetPenFore(h_box, (8000, 8000, 8000))
                vs.SetLW(h_box, 7)
            except Exception:
                pass
            if tag_cls:
                vs.SetClass(h_box, tag_cls)

        vs.MoveTo(tx, ty)
        vs.CreateText(txt)
        h_txt = vs.LNewObj()
        if h_txt:
            try:
                vs.SetTextJust(h_txt, 2)
                vs.SetTextVerticalAlign(h_txt, 3)
                vs.SetTextSize(h_txt, 0, len(txt), 7.0)
                vs.SetTextStyle(h_txt, 0, len(txt), 1)
                vs.SetFPat(h_txt, 0)
            except Exception:
                pass
            if tag_cls:
                vs.SetClass(h_txt, tag_cls)
    finally:
        vs.EndGroup()

    h_grp = vs.LNewObj()
    if h_grp and tag_cls:
        vs.SetClass(h_grp, tag_cls)
        vs.ResetObject(h_grp)
    return h_grp


def _ensure_record_attached(h, record_name):
    """Attach `record_name` to handle `h` if missing. Returns True if attached now."""
    if not record_name:
        return False
    existing = _obj_record_names(h)
    if record_name in existing:
        return False
    try:
        vs.SetRecord(h, record_name)
        return True
    except Exception:
        return False


def _move_to_vp_annotation(vp, h):
    """Move a newly created object into a viewport's annotation group."""
    uid = get_uuid(h)
    added = vs.AddVPAnnotationObject(vp, h)
    h2 = vs.GetObjectByUuid(uid) or h
    if not added or not vs.IsVPGroupContainedObject(h2, VP_ANNOTATION):
        try:
            vs.DelObject(h2)
        except Exception:
            pass
        return None
    return h2


@command("list_tag_context", mutating=False)
def cmd_list_tag_context(p):
    """Discover document Data Tag styles, 2D tag symbols, record formats, classes, layers, and sheet viewports."""
    active_layer = vs.GetLName(vs.ActLayer()) or ""
    data_tag_styles, tag_symbols, record_formats = _discover_tag_resources()
    classes = _class_list()
    suggestions = _suggest_tag_defaults(data_tag_styles, classes)

    design_layers = []
    viewports = []
    totals_by_cat = {cat: 0 for cat in TAG_CATEGORY_ORDER}
    total_existing_tags = 0

    for lh in _all_layers():
        ltype = int(vs.GetObjectVariableInt(lh, 154) or 1)
        lname = vs.GetLName(lh) or ""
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
                    _pts, _rects, vp_dt = _scan_vp_existing_tags(h)
                    viewports.append({
                        "sheet": lname,
                        "name": vs.GetName(h) or get_uuid(h),
                        "uuid": get_uuid(h),
                        "drawing_number": dnum,
                        "drawing_title": dtitle,
                        "scale": round(float(sc), 4),
                        "existing_tags": vp_dt,
                    })
                h = vs.NextObj(h)
            continue

        reserved = is_reserved_layer(lname)
        sc = float(vs.GetLScale(lh) or 50.0)
        counts = {cat: 0 for cat in TAG_CATEGORY_ORDER}
        existing_dt = 0
        if not reserved:
            by_cat, _tpts, _trects, existing_dt = _scan_layer_tag_candidates(lh)
            for cat in TAG_CATEGORY_ORDER:
                c_len = len(by_cat[cat])
                counts[cat] = c_len
                totals_by_cat[cat] += c_len
            total_existing_tags += existing_dt
        design_layers.append({
            "name": lname,
            "scale": round(sc, 4),
            "active": lname == active_layer,
            "reserved": reserved,
            "counts": counts,
            "total_items": sum(counts.values()),
            "existing_data_tags": existing_dt,
        })

    categories = []
    for cat in TAG_CATEGORY_ORDER:
        sug = suggestions[cat]
        categories.append({
            "id": cat,
            "label": sug["label"],
            "count": totals_by_cat[cat],
            "default_style": sug["style"],
            "default_class": sug["tag_class"],
        })

    return {
        "active_layer": active_layer,
        "data_tag_styles": data_tag_styles,
        "tag_symbols": tag_symbols,
        "record_formats": record_formats,
        "classes": classes,
        "design_layers": design_layers,
        "viewports": viewports,
        "categories": categories,
        "total_existing_data_tags": total_existing_tags,
    }


@command("auto_tag_elements")
def cmd_auto_tag_elements(p):
    """Automatically place studio Data Tags, 2D Tag Symbols, or Callout Badges on design layers or viewport annotations."""
    mode = str(p.get("mode") or "design_layer").strip().lower()
    if mode not in ("design_layer", "viewports"):
        raise ValueError("mode must be 'design_layer' or 'viewports'")

    raw_cats = p.get("categories")
    if isinstance(raw_cats, list) and raw_cats:
        categories = [str(c).strip().lower() for c in raw_cats if str(c).strip().lower() in TAG_CATEGORY_ORDER]
    else:
        categories = list(TAG_CATEGORY_ORDER)
    if not categories:
        raise ValueError("Select at least one category (furniture, lighting, walls, plinths, electrical).")

    style_map = p.get("style_map") if isinstance(p.get("style_map"), dict) else {}
    class_map = p.get("class_map") if isinstance(p.get("class_map"), dict) else {}
    skip_already_tagged = bool(p.get("skip_already_tagged", True))
    avoid_overlap = bool(p.get("avoid_overlap", True))
    draw_leaders = bool(p.get("draw_leaders", True))
    attach_record = str(p.get("attach_record") or "").strip()
    dry_run = bool(p.get("dry_run", False))
    try:
        offset_mm = max(-25.0, min(25.0, float(p.get("offset_mm", 0.0))))
    except (TypeError, ValueError):
        offset_mm = 0.0
    try:
        max_per_cat = max(1, min(1000, int(p.get("max_per_category", 250))))
    except (TypeError, ValueError):
        max_per_cat = 250

    data_tag_styles, tag_symbols, _rec_fmts = _discover_tag_resources()
    dt_style_set = set(data_tag_styles)
    sym_set = set(tag_symbols)
    classes = _class_list()
    suggestions = _suggest_tag_defaults(data_tag_styles, classes)

    resolved = {}
    for cat in categories:
        req_style = str(style_map.get(cat) or "auto").strip()
        use_style = suggestions[cat]["style"] if (not req_style or req_style.lower() == "auto") else req_style
        if use_style == "__studio_badge__":
            pmode, style_ref = "badge", "__studio_badge__"
        elif use_style.startswith("sym:"):
            sym_n = use_style[4:].strip()
            pmode = "symbol" if sym_n else "badge"
            style_ref = sym_n or "__studio_badge__"
        elif use_style in dt_style_set:
            pmode, style_ref = "data_tag", use_style
        elif use_style in sym_set:
            pmode, style_ref = "symbol", use_style
        else:
            pmode, style_ref = "badge", "__studio_badge__"

        req_cls = str(class_map.get(cat) or "auto").strip()
        use_cls = suggestions[cat]["tag_class"] if (not req_cls or req_cls.lower() == "auto") else req_cls
        resolved[cat] = {"mode": pmode, "style": style_ref, "class": use_cls}

    per_cat_summary = {
        cat: {
            "category": cat,
            "label": TAG_CATEGORY_META[cat]["label"],
            "mode": resolved[cat]["mode"],
            "style_used": resolved[cat]["style"],
            "class_used": resolved[cat]["class"],
            "found": 0,
            "already_tagged": 0,
            "planned": 0,
            "created": 0,
            "nudged": 0,
            "records_attached": 0,
            "errors": 0,
            "uuids": [],
        }
        for cat in categories
    }
    layer_reports = []
    created_native_dt = 0
    total_found = 0
    total_already = 0
    total_planned = 0
    total_created = 0
    total_nudged = 0
    total_records_attached = 0
    total_errors = 0

    def _run_target(target_label, goto_layer_name, sc, by_cat, tag_points, tag_rects, existing_dt, vp=None):
        nonlocal created_native_dt, total_found, total_already, total_planned
        nonlocal total_created, total_nudged, total_records_attached, total_errors

        if not dry_run:
            CTX.goto_layer(goto_layer_name)
            for cat in categories:
                cls_n = resolved[cat]["class"]
                if cls_n:
                    try:
                        vs.NameClass(cls_n)
                    except Exception:
                        pass

        placed_rects = list(tag_rects)
        layer_planned = 0
        layer_created = 0
        layer_by_cat = {}
        pad = 1.2 * sc

        for cat in categories:
            cands = by_cat.get(cat) or []
            cands.sort(key=lambda c: (-round(c["cy"], 1), round(c["cx"], 1)))
            cfg = resolved[cat]
            csum = per_cat_summary[cat]
            cat_found = len(cands)
            cat_already = 0
            cat_created = 0

            to_tag = []
            for cand in cands:
                if skip_already_tagged and _is_candidate_already_tagged(cand, tag_points, sc):
                    cat_already += 1
                    continue
                if len(to_tag) >= max_per_cat:
                    break
                to_tag.append(cand)

            cat_planned = len(to_tag)
            csum["found"] += cat_found
            csum["already_tagged"] += cat_already
            csum["planned"] += cat_planned
            total_found += cat_found
            total_already += cat_already
            total_planned += cat_planned
            layer_planned += cat_planned

            if not dry_run and to_tag:
                shift = offset_mm * sc
                seq = 0
                for cand in to_tag:
                    seq += 1
                    if attach_record and _ensure_record_attached(cand["h"], attach_record):
                        csum["records_attached"] += 1
                        total_records_attached += 1

                    base_x = cand["cx"] + shift
                    base_y = cand["cy"] + shift
                    est_w = 10.0 * sc
                    est_h = 4.2 * sc
                    nudged = False
                    if avoid_overlap:
                        tx, ty, rect, nudged = _find_non_overlapping_slot(
                            base_x, base_y, est_w, est_h, placed_rects, pad
                        )
                    else:
                        tx, ty = base_x, base_y
                        rect = (tx - est_w * 0.5, ty - est_h * 0.5, tx + est_w * 0.5, ty + est_h * 0.5)

                    h_tag = None
                    try:
                        if cfg["mode"] == "data_tag":
                            h_tag = vs.CreateCustomObjectN("Data Tag", (tx, ty), 0.0, False)
                            if h_tag:
                                vs.SetPluginStyle(h_tag, cfg["style"])
                                if vp is not None:
                                    h_tag = _move_to_vp_annotation(vp, h_tag)
                                if h_tag:
                                    if hasattr(vs, "DT_AssociateWithObj"):
                                        try:
                                            vs.DT_AssociateWithObj(h_tag, cand["h"])
                                        except Exception:
                                            pass
                                    if cfg["class"]:
                                        vs.SetClass(h_tag, cfg["class"])
                                    vs.ResetObject(h_tag)
                                    created_native_dt += 1
                        elif cfg["mode"] == "symbol":
                            vs.Symbol(cfg["style"], (tx, ty), 0.0)
                            h_tag = vs.LNewObj()
                            if h_tag and vp is not None:
                                h_tag = _move_to_vp_annotation(vp, h_tag)
                            if h_tag and cfg["class"]:
                                vs.SetClass(h_tag, cfg["class"])
                                vs.ResetObject(h_tag)
                        else:
                            lbl = _derive_badge_label(cand, cat, seq)
                            leader_pt = (cand["cx"], cand["cy"]) if (nudged and draw_leaders) else None
                            h_tag = _place_studio_callout_badge(tx, ty, lbl, sc, cfg["class"], leader_from=leader_pt)
                            if h_tag and vp is not None:
                                h_tag = _move_to_vp_annotation(vp, h_tag)
                    except Exception:
                        h_tag = None

                    if h_tag:
                        cat_created += 1
                        csum["created"] += 1
                        total_created += 1
                        layer_created += 1
                        if nudged:
                            csum["nudged"] += 1
                            total_nudged += 1
                        if len(csum["uuids"]) < 100:
                            csum["uuids"].append(get_uuid(h_tag))
                        tag_points.append((tx, ty, (cfg["class"] or "").lower()))
                        placed_rects.append(rect)
                    else:
                        csum["errors"] += 1
                        total_errors += 1

            layer_by_cat[cat] = {
                "found": cat_found,
                "already_tagged": cat_already,
                "planned": cat_planned,
                "created": cat_created,
            }

        layer_reports.append({
            "target": target_label,
            "layer": goto_layer_name,
            "scale": round(sc, 4),
            "existing_data_tags": existing_dt,
            "planned": layer_planned,
            "created": layer_created,
            "by_category": layer_by_cat,
        })

    target_names = []
    if mode == "viewports":
        req_vps = p.get("viewports")
        targets = []
        if req_vps:
            for item in req_vps:
                if isinstance(item, dict):
                    sh = str(item.get("sheet") or "")
                    vref = item.get("viewport") or item.get("uuid") or item.get("name")
                    if sh and vref:
                        targets.append((sh, _vp_find(sh, vref)))
        else:
            for lh in _all_layers():
                if int(vs.GetObjectVariableInt(lh, 154) or 1) != 2:
                    continue
                sh = vs.GetLName(lh) or ""
                h = vs.FInLayer(lh)
                while h:
                    if _type(h) == T_VIEWPORT:
                        targets.append((sh, h))
                    h = vs.NextObj(h)

        for sh, vp in targets:
            vp_name = vs.GetName(vp) or get_uuid(vp)
            tlabel = "%s / %s" % (sh, vp_name)
            target_names.append(tlabel)
            sc = _vp_scale(vp) or 50.0
            xf = _vp_annot_transform(vp)
            crop_box = None
            try:
                crop = vs.GetVPCropObject(vp)
                if crop:
                    cb = _bbox(crop)
                    pad_c = max(100.0, 0.05 * max(cb[2] - cb[0], cb[3] - cb[1]))
                    crop_box = [cb[0] - pad_c, cb[1] - pad_c, cb[2] + pad_c, cb[3] + pad_c]
            except Exception:
                crop_box = None

            merged_by_cat = {cat: [] for cat in TAG_CATEGORY_ORDER}
            vp_pts, vp_rects, vp_dt = _scan_vp_existing_tags(vp)

            for lh in _all_layers():
                if int(vs.GetObjectVariableInt(lh, 154) or 1) == 2:
                    continue
                if is_reserved_layer(vs.GetLName(lh) or ""):
                    continue
                try:
                    ok, vis = vs.GetVPLayerVisibility(vp, lh)
                    if not (ok and vis == 0):
                        continue
                except Exception:
                    continue
                l_cat, l_pts, l_rects, _ldt = _scan_layer_tag_candidates(lh, vp_xf=xf, crop_box=crop_box)
                for cat in TAG_CATEGORY_ORDER:
                    merged_by_cat[cat].extend(l_cat[cat])
                vp_pts.extend(l_pts)
                vp_rects.extend(l_rects)

            _run_target(tlabel, sh, sc, merged_by_cat, vp_pts, vp_rects, vp_dt, vp=vp)
    else:
        raw_layers = p.get("layers")
        if isinstance(raw_layers, str):
            raw_layers = [raw_layers]
        if not raw_layers:
            active = vs.GetLName(vs.ActLayer()) or ""
            raw_layers = [active] if active else []
        target_layers = [str(x).strip() for x in raw_layers if str(x).strip()]
        if not target_layers:
            raise ValueError("Select at least one design layer to tag.")
        for lname in target_layers:
            guard_layer(lname)

        layer_map = {
            (vs.GetLName(lh) or ""): (lh, int(vs.GetObjectVariableInt(lh, 154) or 1))
            for lh in _all_layers()
        }
        for lname in target_layers:
            if lname not in layer_map or layer_map[lname][1] != 1:
                continue
            target_names.append(lname)
            lh = layer_map[lname][0]
            sc = float(vs.GetLScale(lh) or 50.0)
            by_cat, tag_points, tag_rects, existing_dt = _scan_layer_tag_candidates(lh)
            _run_target(lname, lname, sc, by_cat, tag_points, tag_rects, existing_dt, vp=None)

    if not dry_run and total_created > 0:
        if created_native_dt > 0 and hasattr(vs, "DT_ResetAllDataTags"):
            try:
                vs.DT_ResetAllDataTags()
            except Exception:
                pass
        CTX.changed = True

    return {
        "mode": mode,
        "dry_run": dry_run,
        "skip_already_tagged": skip_already_tagged,
        "avoid_overlap": avoid_overlap,
        "draw_leaders": draw_leaders,
        "attach_record": attach_record,
        "offset_mm": offset_mm,
        "layers": target_names,
        "categories": [per_cat_summary[c] for c in categories],
        "layer_reports": layer_reports,
        "total_found": total_found,
        "total_already_tagged": total_already,
        "total_planned": total_planned,
        "total_created": total_created,
        "total_nudged": total_nudged,
        "total_records_attached": total_records_attached,
        "total_errors": total_errors,
    }
