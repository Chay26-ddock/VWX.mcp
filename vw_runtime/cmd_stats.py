"""Drawing statistics extraction command for Vectorworks 2026 (cmd_stats.py).

Extracts a bounded, raw, unit-normalized (metric: m, m^2, m^3) JSON inventory
for the 9-category architectural & interior statistics engine.

Strictly Python 3.9.2 compatible and stdlib-only.
"""
import math
import os
import re
import time
import vs

try:
    from .vw_utils import (
        CTX,
        MAX_DEPTH,
        T_ARC,
        T_DIM,
        T_EXTRUDE,
        T_GROUP,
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
        T_TEXT,
        T_VIEWPORT,
        T_WALL,
        _all_layers,
        _bbox,
        _class_list,
        _is_poly_closed,
        _nums,
        _records,
        _type,
        _wall_thickness,
        command,
        get_units_info,
        get_uuid,
        type_name,
    )
except ImportError:
    from vw_utils import (
        CTX,
        MAX_DEPTH,
        T_ARC,
        T_DIM,
        T_EXTRUDE,
        T_GROUP,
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
        T_TEXT,
        T_VIEWPORT,
        T_WALL,
        _all_layers,
        _bbox,
        _class_list,
        _is_poly_closed,
        _nums,
        _records,
        _type,
        _wall_thickness,
        command,
        get_units_info,
        get_uuid,
        type_name,
    )

# Additional 3D Vectorworks node codes (SDK: Kernel/API/Objs.TDType.h)
_TYPES_2D = frozenset((T_LINE, T_RECT, T_OVAL, T_POLYGON, T_ARC, 8, T_ROUNDRECT, 14, T_LOCUS, T_POLYLINE))
_TYPES_3D = frozenset((T_LOCUS3D, T_EXTRUDE, T_POLY3D, 34, 38, 40, T_WALL, T_SLAB, 81, 82, 83, 84, 85, 95, 111, 113))
_TYPES_ANNOT = frozenset((T_TEXT, T_DIM))
T_LIGHT = 81

_RE_SPACE_CLS = re.compile(r"(?:space|room|area|ruimte|oppervlak|bvo|nvo|gfa|nua)", re.I)
_RE_FFE_CLS = re.compile(
    r"(?:^(?:72|73|74|76|79|81|82|83|86|89)(?:[.\-\s_]|$)|furn|meubil|millwork|joinery|kitchen|keuken|seating|desk|table)",
    re.I,
)
_RE_REUSED_CLS = re.compile(r"(?:existing|bestaand|reuse|hergebruik|retain)", re.I)
_RE_FINISH_CLS = re.compile(
    r"(?:^(?:42|43|45)(?:[.\-\s_]|$)|finish|afwerk|floor|vloer|ceiling|plafond|rug|carpet|tapijt)",
    re.I,
)
_RE_LIGHT_CLS = re.compile(r"(?:^63(?:[.\-\s_]|$)|light|verlicht|armatuur|lamp|luminaire)", re.I)
_RE_POWER_DATA_CLS = re.compile(r"(?:^(?:60|61|64)(?:[.\-\s_]|$)|elec|power|data|wandcontact|wcd|socket|outlet)", re.I)
_RE_DATA_CLS = re.compile(r"(?:^64(?:[.\-\s_]|$)|60 E INSTALLATIONS-data|data|network|lan|wifi|telecom|utp)", re.I)
_RE_POWER_CLS = re.compile(r"(?:^(?:60|61)(?:[.\-\s_]|$)|elec|power|wandcontact|wcd|socket|outlet|stroom)", re.I)
_RE_NUMBER = re.compile(r"[-+]?\d+(?:[.,]\d+)?")

_BUILTIN_CLASSES = frozenset(("None", "Dimension"))

# Canonical 140-class D/DOCK studio standard (30 groups, exact studio spellings)
DDOCK_CLASS_GROUPS = {
    "00 BASIS": [
        "detail numbers", "gridlines", "guidelines", "out of scope",
        "revision indicator", "section lines", "sheetlayer",
        "text & dimensions", "viewport",
    ],
    "06 DETAILS": [
        "glass", "hardwood", "multiplex H", "multiplex V",
        "nautural stone", "steel", "text & dimensions",
    ],
    "07 DESIGN": ["section", "shadow", "text & dimensions"],
    "08 BK GENERIC": [
        "demolition work", "existing construction", "existing situation",
        "existing situation Core", "invalid", "new situation",
        "text & dimensions",
    ],
    "09 ZONE": [
        "borderline", "fire wbdbo 30", "fire wbdbo 60", "fire wbdbo 90",
        "fire wbdbo 120", "out of scope", "space", "space information",
    ],
    "16 FOUNDATION": ["concrete", "poles", "text & dimensions"],
    "21 EXTERIOR WALL": ["brickwork", "concrete", "sandlime brick", "text & dimensions"],
    "22 INNER WALL": [
        "concrete", "metalstud", "sandlime brick",
        "system wall closed", "system wall glass", "text & dimensions",
    ],
    "24 STAIRS": ["stairs", "text & dimensions"],
    "27 ROOFS": ["roof", "text & dimensions"],
    "28 MAIN SUPPORTING STRUCTURE": ["concrete", "steel", "text & dimensions"],
    "31 EXTERNAL WALL OPENING": ["external wall opening", "text & dimensions"],
    "32 INNER WALL OPENING": ["inner wall opening", "text & dimensions"],
    "41 EXTERNAL WALL FINISH": ["glass", "plaster", "steel", "wood", "text & dimensions"],
    "42 INNER WALL FINISH": [
        "TAG",
        "WF01", "WF02", "WF03", "WF04", "WF05", "WF06",
        "WF07", "WF08", "WF09", "WF10", "WF11", "WF12",
        "text & dimensions",
    ],
    "43 FLOOR FINISH": [
        "FL01", "FL02", "FL03", "FL04", "FL05", "FL06",
        "FL07", "FL08", "FL09", "FL10", "FL11", "FL12",
        "PL01", "PL02", "TAGS", "text & dimensions",
    ],
    "45 CEILING FINISH": [
        "CF01", "CF02", "CF03", "CF04", "CF05", "CF06", "CF07", "CF08",
        "text & dimensions",
    ],
    "45 PLAFONDAFWERKING": ["tekst & maatvoering"],
    "50 W INSTALLATIONS": ["sprinkler", "w installations", "text & dimensions"],
    "60 E INSTALLATIONS": ["data", "e installation", "text & dimensions"],
    "63 LIGHTING": ["ceiling", "floor", "wall", "text & dimensions"],
    "65 SECURITY": ["ceiling", "floor", "wall", "text & dimensions"],
    "66 TRANSPORT INSTALLATIONS": ["elevator", "escalator", "text & dimensions"],
    "72 MILLWORK": [
        "existing furniture", "loose rugs", "new furniture",
        "shade& blinds", "text & dimensions",
    ],
    "73 KITCHEN AMENITIES": ["kitchen", "text & dimensions"],
    "74 SANITARY AMENITIES": ["sanitary", "text & dimensions"],
    "79 FIXED FURNITURE": ["furniture"],
    "80 CURTAIN": ["text and dimentions"],
    "82 STANDARD FURNITURE": [
        "existing furniture", "loose rugs", "new furniture",
        "Reuse furniture tag", "text & dimensions",
    ],
    "90 TERRAIN": [
        "indoor plants & trees", "outdoor trees & plants",
        "people cars bikes", "plot boundary",
    ],
}

DDOCK_CLASS_SET = frozenset(
    "%s-%s" % (grp, sub)
    for grp, subs in DDOCK_CLASS_GROUPS.items()
    for sub in subs
)

_DDOCK_SPACE_CLASSES = frozenset(("09 ZONE-space", "09 ZONE-space information"))
_DDOCK_FFE_PREFIXES = (
    "72 MILLWORK-",
    "73 KITCHEN AMENITIES-",
    "79 FIXED FURNITURE-",
    "82 STANDARD FURNITURE-",
)
_DDOCK_REUSED_CLASSES = frozenset((
    "08 BK GENERIC-existing construction",
    "08 BK GENERIC-existing situation",
    "08 BK GENERIC-existing situation Core",
    "72 MILLWORK-existing furniture",
    "82 STANDARD FURNITURE-existing furniture",
    "82 STANDARD FURNITURE-Reuse furniture tag",
))
_DDOCK_TEXT_SUFFIXES = ("-text & dimensions", "-tekst & maatvoering", "-text and dimentions")


def _parse_float(val):
    """Best-effort numeric parser handling EU decimals and unit suffixes."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        v = float(val)
        return None if (math.isnan(v) or math.isinf(v)) else v
    s = str(val).strip()
    if not s:
        return None
    m = _RE_NUMBER.search(s)
    if not m:
        return None
    num = m.group(0)
    if "," in num and "." not in num:
        num = num.replace(",", ".")
    try:
        return float(num)
    except Exception:
        return None


def _parse_bool(val):
    if isinstance(val, bool):
        return val
    s = str(val or "").strip().lower()
    if s in ("true", "yes", "1", "y", "ja", "reused", "existing"):
        return True
    if s in ("false", "no", "0", "n", "nee", "new"):
        return False
    return None


def _to_meters_smart(val, unit_to_m, max_reasonable_m=50.0):
    """Parse a length/height field from a record string and convert to meters."""
    if val is None:
        return None
    s = str(val).strip()
    num = _parse_float(s)
    if num is None:
        return None
    sl = s.lower()
    if "mm" in sl:
        return num * 0.001
    if "cm" in sl:
        return num * 0.01
    if "in" in sl or '"' in sl:
        return num * 0.0254
    if "ft" in sl or "'" in sl:
        return num * 0.3048
    if re.search(r"(?:^|[\d\s])m(?:\b|$)", sl) and "mm" not in sl:
        return num
    # Heuristic when unit suffix is absent: if > max_reasonable_m assume doc units
    if abs(num) > max_reasonable_m and unit_to_m:
        return num * unit_to_m
    return num


def _to_m2_smart(val, unit_to_m):
    if val is None:
        return None
    s = str(val).strip()
    num = _parse_float(s)
    if num is None:
        return None
    sl = s.lower()
    if "mm" in sl:
        return num * 1e-6
    if "cm" in sl:
        return num * 1e-4
    if "ft" in sl or "sq ft" in sl:
        return num * 0.09290304
    if "m" in sl:
        return num
    if abs(num) > 100000.0 and unit_to_m:
        return num * (unit_to_m ** 2)
    return num


def _get_pio_and_records(h):
    """Return (pio_name_or_None, records_dict) safely."""
    recs = _records(h)
    pio_name = None
    try:
        pr = vs.GetParametricRecord(h)
        if pr:
            pio_name = vs.GetName(pr) or None
            if pio_name and pio_name not in recs:
                fields = {}
                try:
                    nf = int(vs.NumFields(pr))
                    for j in range(1, nf + 1):
                        fn = vs.GetFldName(pr, j)
                        try:
                            fields[fn] = str(vs.GetRField(h, pio_name, fn))
                        except Exception:
                            pass
                except Exception:
                    pass
                if fields:
                    recs[pio_name] = fields
    except Exception:
        pass
    return pio_name, recs


def _flatten_fields(recs):
    """Return list of (lower_field_name, raw_field_name, value) across all records."""
    flat = []
    for _rn, fdict in (recs or {}).items():
        if not isinstance(fdict, dict):
            continue
        for k, v in fdict.items():
            if v is None:
                continue
            sv = str(v).strip()
            if sv == "":
                continue
            flat.append((k.lower(), k, sv))
    return flat


def _pick_field(flat_fields, exact_names, sub_names=()):
    """Find first non-empty field value matching exact_names (lower) or sub_names (lower)."""
    for want in exact_names:
        for kl, _k, v in flat_fields:
            if kl == want:
                return v
    for sub in sub_names:
        for kl, _k, v in flat_fields:
            if sub in kl:
                return v
    return None


def _symdef_dimension_map():
    """Inspect every symbol definition once -> {sym_name: '2d' | '3d' | 'hybrid'}."""
    out = {}
    try:
        sd = vs.FSymDef()
        while sd:
            nm = vs.GetName(sd)
            if not nm:
                try:
                    nm = vs.GetSymName(sd)
                except Exception:
                    nm = None
            if nm:
                has_2d = False
                has_3d = False
                try:
                    c = vs.FInSymDef(sd)
                    steps = 0
                    while c and steps < 500:
                        steps += 1
                        ct = _type(c)
                        if ct in _TYPES_3D:
                            has_3d = True
                        elif ct in _TYPES_2D or ct in _TYPES_ANNOT:
                            has_2d = True
                        if has_2d and has_3d:
                            break
                        c = vs.NextObj(c)
                except Exception:
                    pass
                if has_2d and has_3d:
                    out[nm] = "hybrid"
                elif has_3d:
                    out[nm] = "3d"
                else:
                    out[nm] = "2d"
            sd = vs.NextSymDef(sd)
    except Exception:
        pass
    return out


def _safe_area_m2(h, utm, bbox_m):
    # HAreaN is in document length units squared; vs.HArea returns None in VW 2026 Python, which
    # made every area fall back to the bounding box (too big for L-shaped or round objects).
    for fn in ("HAreaN", "HArea"):
        try:
            a = abs(float(getattr(vs, fn)(h)))
            if a > 0.0:
                return a * (utm ** 2)
        except Exception:
            pass
    if bbox_m:
        w = max(0.0, bbox_m[2] - bbox_m[0])
        d = max(0.0, bbox_m[3] - bbox_m[1])
        return w * d
    return 0.0


def _safe_perim_m(h, utm, bbox_m):
    try:
        pm = float(vs.HPerim(h))
        if pm > 0.0:
            return pm * utm
    except Exception:
        pass
    if bbox_m:
        w = max(0.0, bbox_m[2] - bbox_m[0])
        d = max(0.0, bbox_m[3] - bbox_m[1])
        return 2.0 * (w + d)
    return 0.0


def _is_standard_class(cname):
    if not cname or cname in _BUILTIN_CLASSES:
        return True
    return cname in DDOCK_CLASS_SET


def _is_ddock_text_class(cname):
    cl = (cname or "").lower()
    return any(cl.endswith(suf) for suf in _DDOCK_TEXT_SUFFIXES)


def _is_reused_class(cname):
    if not cname:
        return False
    if cname in _DDOCK_REUSED_CLASSES or cname.startswith("08 BK GENERIC-existing"):
        return True
    return bool(_RE_REUSED_CLS.search(cname))


@command("drawing_stats", mutating=False)
def cmd_drawing_stats(p):
    """Extract raw, metric-normalized drawing inventory for the 9-category statistics engine."""
    max_items = int(p.get("max_items", 5000))
    only_layers = set(p.get("layers") or [])

    units = get_units_info()
    utm = units.get("unit_to_m")
    if not utm or utm <= 0.0:
        utm = 0.001  # safe metric fallback (mm -> m)

    # 1. Document & Layer Metadata
    file_name = None
    file_path = None
    file_size = None
    try:
        file_name = vs.GetFName()
    except Exception:
        pass
    try:
        file_path = vs.GetFPathName()
        if file_path and os.path.isfile(file_path):
            file_size = os.path.getsize(file_path)
    except Exception:
        pass

    design_layers = []
    sheet_layers = []
    design_layer_handles = []
    for lh in _all_layers():
        lname = vs.GetLName(lh) or ""
        ltype = 1
        try:
            ltype = int(vs.GetObjectVariableInt(lh, 154))
        except Exception:
            ltype = 1
        vis_str = "visible"
        try:
            vis_code = int(vs.GetLVis(lh))
            vis_str = {0: "visible", -1: "invisible", 2: "gray"}.get(vis_code, str(vis_code))
        except Exception:
            pass
        if ltype == 2:
            sheet_layers.append({"name": lname, "visibility": vis_str})
        else:
            rec = {"name": lname, "visibility": vis_str}
            try:
                rec["scale"] = float(vs.GetLScale(lh))
            except Exception:
                rec["scale"] = None
            try:
                elev = _nums(vs.GetLayerElevation(lh))
                if len(elev) >= 2:
                    rec["elevation"] = round(elev[0] * utm, 4)
                    rec["wall_height"] = round(elev[1] * utm, 4)
            except Exception:
                rec["elevation"] = None
                rec["wall_height"] = None
            design_layers.append(rec)
            if not only_layers or lname in only_layers:
                design_layer_handles.append((lh, lname, rec.get("wall_height")))

    doc_info = {
        "file": file_name,
        "file_path": file_path,
        "file_size_bytes": file_size,
        "units": units,
        "timestamp": time.time(),
        "design_layers": design_layers,
        "sheet_layers": sheet_layers,
    }

    # Pre-scan symbol definitions & classes
    symdef_dim = _symdef_dimension_map()
    defined_syms = set(CTX.symbol_names()) | set(symdef_dim.keys())
    used_syms = set()
    all_classes = _class_list()
    non_standard_classes = [c for c in all_classes if not _is_standard_class(c)]

    spaces = []
    ffe_items = []
    ffe_total = [0]
    walls = []
    doors = []
    windows = []
    slabs_finishes = []
    lighting = []
    power_data = []

    health = {
        "total_objects": 0,
        "by_dimension": {
            "2d": 0,
            "3d": 0,
            "hybrid_symbol": 0,
            "annotation_text_dim": 0,
            "other": 0,
        },
        "default_class_objects": 0,
        "total_classes": len(all_classes),
        "non_standard_classes": non_standard_classes,
        "defined_symbols_count": len(defined_syms),
        "used_symbols_count": 0,
        "unused_symbols": [],
        "objects_with_records": 0,
        "objects_with_product_id": 0,
        "objects_with_finish": 0,
    }

    def check_is_3d(h, t, sym_name=None):
        if t == T_SYMBOL and sym_name:
            return symdef_dim.get(sym_name) in ("3d", "hybrid")
        if t in _TYPES_3D:
            return True
        if t in _TYPES_2D or t in _TYPES_ANNOT:
            return False
        try:
            d3 = _nums(vs.Get3DInfo(h))
            if len(d3) >= 3 and (abs(d3[0]) > 1e-6 or abs(d3[1]) > 1e-6 or abs(d3[2]) > 1e-6):
                return True
        except Exception:
            pass
        return False

    def visit(h, lname, layer_wall_h_m, depth):
        while h:
            try:
                t = _type(h)
                if t == T_VIEWPORT:
                    h = vs.NextObj(h)
                    continue

                health["total_objects"] += 1
                cl = vs.GetClass(h) or "None"
                if cl == "None":
                    health["default_class_objects"] += 1

                # Classify dimension bucket
                sym_name = None
                if t == T_SYMBOL:
                    try:
                        sym_name = vs.GetSymName(h) or ""
                    except Exception:
                        sym_name = ""
                    if sym_name:
                        used_syms.add(sym_name)
                    sdim = symdef_dim.get(sym_name, "2d")
                    if sdim == "hybrid":
                        health["by_dimension"]["hybrid_symbol"] += 1
                    elif sdim == "3d":
                        health["by_dimension"]["3d"] += 1
                    else:
                        health["by_dimension"]["2d"] += 1
                elif t in _TYPES_ANNOT:
                    health["by_dimension"]["annotation_text_dim"] += 1
                elif t in _TYPES_3D:
                    health["by_dimension"]["3d"] += 1
                elif t in _TYPES_2D:
                    health["by_dimension"]["2d"] += 1
                elif t == T_PARAMETRIC:
                    if check_is_3d(h, t):
                        health["by_dimension"]["3d"] += 1
                    else:
                        health["by_dimension"]["2d"] += 1
                else:
                    health["by_dimension"]["other"] += 1

                # Get UUID & bbox in meters
                try:
                    uid = get_uuid(h)
                except Exception:
                    uid = ""
                bbox_m = None
                center_m = None
                try:
                    b = _bbox(h)
                    bbox_m = [round(b[0] * utm, 4), round(b[1] * utm, 4), round(b[2] * utm, 4), round(b[3] * utm, 4)]
                    center_m = [round((bbox_m[0] + bbox_m[2]) / 2.0, 4), round((bbox_m[1] + bbox_m[3]) / 2.0, 4)]
                except Exception:
                    pass

                # Records & PIO info
                pio_name, recs = _get_pio_and_records(h)
                flat = _flatten_fields(recs)
                if recs:
                    health["objects_with_records"] += 1
                prod_id = _pick_field(
                    flat,
                    ("product_id", "product id", "sku", "article", "artikelnummer", "code", "id", "tag", "mark"),
                    ("product", "sku", "artikel", "item_code", "part_no"),
                )
                finish_val = _pick_field(
                    flat,
                    ("finish", "material", "afwerking", "surface", "color", "colour"),
                    ("finish", "materi", "afwerk"),
                )
                if prod_id:
                    health["objects_with_product_id"] += 1
                if finish_val:
                    health["objects_with_finish"] += 1

                pio_low = (pio_name or "").lower()
                rec_names_low = [rn.lower() for rn in recs.keys()]

                # ---- A. SPACES ----
                is_space_pio = (pio_low == "space") or (
                    t != T_SYMBOL
                    and any(k in rn for rn in rec_names_low for k in ("space", "room", "ruimte"))
                )
                is_closed_2d = t in (T_POLYGON, T_RECT, T_ROUNDRECT) or (
                    t == T_POLYLINE and _is_poly_closed(h, default=False)
                )
                is_space_poly = (not is_space_pio) and is_closed_2d and (
                    (cl in _DDOCK_SPACE_CLASSES) or bool(_RE_SPACE_CLS.search(cl))
                )

                if is_space_pio or is_space_poly:
                    area_m2 = _safe_area_m2(h, utm, bbox_m)
                    rec_area = _to_m2_smart(
                        _pick_field(flat, ("area", "net area", "gross area", "11_area", "oppervlak"), ("area",)),
                        utm,
                    )
                    if (area_m2 <= 0.0) and rec_area:
                        area_m2 = rec_area
                    perim_m = _safe_perim_m(h, utm, bbox_m)
                    rec_perim = _to_meters_smart(
                        _pick_field(flat, ("perim", "perimeter", "omtrek"), ("perim",)), utm
                    )
                    if (perim_m <= 0.0) and rec_perim:
                        perim_m = rec_perim
                    ceil_h = _to_meters_smart(
                        _pick_field(
                            flat,
                            ("extrude height", "ceiling height", "gross height", "net height", "height", "hoogte"),
                            ("ceiling_h", "ceil_h", "height"),
                        ),
                        utm,
                    )
                    if ceil_h is None:
                        ceil_h = layer_wall_h_m
                    vol_m3 = _parse_float(_pick_field(flat, ("volume", "gross volume", "net volume"), ("volume",)))
                    if vol_m3 is None and area_m2 and ceil_h:
                        vol_m3 = area_m2 * ceil_h

                    sp_name = (
                        _pick_field(flat, ("11_name", "name", "space name", "room name", "naam"), ("room_name", "space_name"))
                        or (vs.GetName(h) or "")
                        or cl
                    )
                    sp_num = _pick_field(flat, ("11_number", "number", "room number", "space number", "nummer"), ("number",))
                    sp_func = _pick_field(
                        flat,
                        ("11_occupancy type", "occupancy type", "function", "category", "usage", "functie", "type"),
                        ("occup", "funct", "usage", "type"),
                    )
                    sp_dept = _pick_field(flat, ("department", "afdeling", "zone", "team"), ("depart", "zone"))
                    sp_cap = _parse_float(_pick_field(flat, ("capacity", "seats", "occupants", "max occupancy"), ("capac", "seat")))
                    sp_code_occ = _parse_float(
                        _pick_field(flat, ("code occupant load", "occupant load", "proposed occupant"), ("occupant",))
                    )
                    f_floor = _pick_field(flat, ("finish floor", "floor finish", "vloerafwerking"), ("floor", "vloer"))
                    f_wall = _pick_field(flat, ("finish wall", "wall finish", "wandafwerking"), ("wall", "wand"))
                    f_ceil = _pick_field(flat, ("finish ceiling", "ceiling finish", "plafondafwerking"), ("ceil", "plafond"))

                    spaces.append({
                        "uuid": uid,
                        "name": sp_name,
                        "number": sp_num,
                        "level": lname,
                        "area_m2": round(area_m2, 3) if area_m2 is not None else 0.0,
                        "perimeter_m": round(perim_m, 3) if perim_m is not None else 0.0,
                        "ceiling_height_m": round(ceil_h, 3) if ceil_h is not None else None,
                        "volume_m3": round(vol_m3, 3) if vol_m3 is not None else None,
                        "function": sp_func,
                        "department": sp_dept,
                        "finish_floor": f_floor,
                        "finish_wall": f_wall,
                        "finish_ceiling": f_ceil,
                        "capacity": int(round(sp_cap)) if sp_cap is not None else None,
                        "code_occupant_load": int(round(sp_code_occ)) if sp_code_occ is not None else None,
                        "bbox_m": bbox_m,
                        "source_type": "Space PIO" if is_space_pio else "Area Polygon",
                        "record_fields_present": sorted(set(k for _kl, k, _v in flat))[:40],
                    })

                # ---- B. WALLS ----
                elif t == T_WALL:
                    length_m = 0.0
                    try:
                        p1 = _nums(vs.GetSegPt1(h))[:2]
                        p2 = _nums(vs.GetSegPt2(h))[:2]
                        length_m = math.hypot(p2[0] - p1[0], p2[1] - p1[1]) * utm
                    except Exception:
                        try:
                            length_m = float(vs.HLength(h)) * utm
                        except Exception:
                            pass
                    wt = _wall_thickness(h)
                    thick_m = (wt * utm) if wt is not None else None
                    height_m = None
                    try:
                        wh = _nums(vs.WallHeight(h))
                        if len(wh) >= 2:
                            height_m = ((wh[0] + wh[1]) / 2.0) * utm
                        elif len(wh) == 1:
                            height_m = wh[0] * utm
                    except Exception:
                        height_m = layer_wall_h_m
                    style_name = ""
                    try:
                        style_name = str(vs.GetWallStyle(h) or "")
                    except Exception:
                        pass
                    area_m2 = (length_m * height_m) if (length_m and height_m) else None
                    walls.append({
                        "uuid": uid,
                        "class": cl,
                        "layer": lname,
                        "length_m": round(length_m, 3),
                        "thickness_m": round(thick_m, 4) if thick_m is not None else None,
                        "height_m": round(height_m, 3) if height_m is not None else None,
                        "area_m2": round(area_m2, 3) if area_m2 is not None else None,
                        "style_name": style_name,
                    })

                # ---- C. DOORS & WINDOWS ----
                elif ("door" in pio_low) or ("window" in pio_low):
                    w_m = _to_meters_smart(_pick_field(flat, ("width", "doorwidth", "overallwidth", "clearwidth"), ("width",)), utm)
                    h_m = _to_meters_smart(_pick_field(flat, ("height", "doorheight", "overallheight", "clearheight"), ("height",)), utm)
                    glaz_m2 = _to_m2_smart(_pick_field(flat, ("glazing area", "net glazed area", "glass area"), ("glaz", "glass")), utm)
                    is_window = ("window" in pio_low) and ("door" not in pio_low)
                    if "windoor" in pio_low:
                        wd_type = (_pick_field(flat, ("formtype", "type", "config"), ("type",)) or "").lower()
                        is_window = "window" in wd_type and "door" not in wd_type
                    if is_window:
                        if glaz_m2 is None and w_m and h_m:
                            glaz_m2 = w_m * h_m * 0.8
                        windows.append({
                            "uuid": uid,
                            "class": cl,
                            "layer": lname,
                            "width_m": round(w_m, 3) if w_m is not None else None,
                            "height_m": round(h_m, 3) if h_m is not None else None,
                            "glazing_area_m2": round(glaz_m2, 3) if glaz_m2 is not None else None,
                        })
                    else:
                        door_type = _pick_field(flat, ("config", "configuration", "doortype", "operation", "type"), ("config", "type")) or pio_name
                        doors.append({
                            "uuid": uid,
                            "class": cl,
                            "layer": lname,
                            "door_type": door_type,
                            "width_m": round(w_m, 3) if w_m is not None else None,
                            "height_m": round(h_m, 3) if h_m is not None else None,
                            "glazing_area_m2": round(glaz_m2, 3) if glaz_m2 is not None else None,
                        })

                # ---- D. SLABS & FINISH POLYS ----
                elif t == T_SLAB or (is_closed_2d and _RE_FINISH_CLS.search(cl)):
                    cll = cl.lower()
                    if t == T_SLAB:
                        fkind = "slab"
                    elif cll.startswith("45") or "ceil" in cll or "plafond" in cll:
                        fkind = "ceiling"
                    elif cll.startswith("42") or "wall" in cll or "wand" in cll:
                        fkind = "wall_finish"
                    else:
                        fkind = "floor"
                    slabs_finishes.append({
                        "uuid": uid,
                        "class": cl,
                        "layer": lname,
                        "kind": fkind,
                        "area_m2": round(_safe_area_m2(h, utm, bbox_m), 3),
                        "perim_m": round(_safe_perim_m(h, utm, bbox_m), 3),
                        "finish": finish_val or cl,
                    })

                # ---- E. LIGHTING & MEP ----
                is_text_annot = (t in _TYPES_ANNOT) and _is_ddock_text_class(cl)
                # Avoid counting hundreds of thousands of exploded 2D line/arc fragments inside groups
                is_mep_frag = (depth > 0 and t in (T_LINE, T_ARC))
                is_lighting = (not is_text_annot) and (not is_mep_frag) and (t != T_GROUP) and (
                    t == T_LIGHT
                    or "lighting" in pio_low
                    or "light" in pio_low
                    or (cl.startswith("63 LIGHTING-") and not _is_ddock_text_class(cl))
                    or bool(_RE_LIGHT_CLS.search(cl))
                )
                is_power_data = (not is_text_annot) and (not is_mep_frag) and (t != T_GROUP) and (not is_lighting) and (
                    (cl.startswith("60 E INSTALLATIONS-") and not _is_ddock_text_class(cl))
                    or bool(_RE_POWER_DATA_CLS.search(cl))
                )

                if is_lighting and len(lighting) < max_items:
                    watt = _parse_float(_pick_field(flat, ("wattage", "watts", "power", "load", "vermogen"), ("watt", "power")))
                    lux_tgt = _parse_float(_pick_field(flat, ("target illuminance", "target lux", "illuminance_target"), ("target",)))
                    lux_act = _parse_float(_pick_field(flat, ("illuminance", "lux", "actual illuminance"), ("lux", "illum")))
                    lighting.append({
                        "uuid": uid,
                        "name": sym_name or pio_name or (vs.GetName(h) or ""),
                        "class": cl,
                        "layer": lname,
                        "center_m": center_m,
                        "wattage_w": watt,
                        "illuminance_target": lux_tgt,
                        "illuminance_actual": lux_act,
                    })
                elif is_power_data and len(power_data) < max_items:
                    if cl == "60 E INSTALLATIONS-data" or _RE_DATA_CLS.search(cl):
                        mkind = "data"
                    elif cl == "60 E INSTALLATIONS-e installation" or _RE_POWER_CLS.search(cl):
                        mkind = "power"
                    else:
                        mkind = "other"
                    power_data.append({
                        "uuid": uid,
                        "name": sym_name or pio_name or (vs.GetName(h) or ""),
                        "class": cl,
                        "layer": lname,
                        "center_m": center_m,
                        "kind": mkind,
                    })

                # ---- F. FF&E / MILLWORK ----
                is_ddock_ffe = any(cl.startswith(px) for px in _DDOCK_FFE_PREFIXES) and not _is_ddock_text_class(cl)
                is_ffe = (
                    not is_text_annot
                    and not is_space_pio
                    and not is_space_poly
                    and not is_lighting
                    and not is_power_data
                    and t not in (T_WALL, T_SLAB, T_GROUP)
                    and ("door" not in pio_low)
                    and ("window" not in pio_low)
                    and (
                        t == T_SYMBOL
                        or is_ddock_ffe
                        or (not _is_ddock_text_class(cl) and bool(_RE_FFE_CLS.search(cl)))
                    )
                )
                if is_ffe:
                    ffe_total[0] += 1
                    if len(ffe_items) < max_items:
                        mfr = _pick_field(flat, ("manufacturer", "brand", "supplier", "merk", "fabrikant"), ("manuf", "brand", "suppl"))
                        cat = _pick_field(flat, ("category", "type", "group", "categorie"), ("categ",))
                        status = _pick_field(flat, ("status", "phase", "procurement", "order status"), ("status",))
                        price = _parse_float(_pick_field(flat, ("price", "cost", "unit price", "prijs", "kosten"), ("price", "cost", "prijs")))
                        seat_type = _pick_field(flat, ("seat_type", "seat type", "seating type", "workstation type"), ("seat_type", "seating"))
                        seat_cnt = _parse_float(_pick_field(flat, ("seat_count", "seats", "capacity", "persons", "personen"), ("seat", "capac")))
                        epd_gwp = _parse_float(_pick_field(flat, ("epd_gwp", "gwp", "co2", "embodied carbon", "kgco2e"), ("gwp", "co2", "carbon")))
                        has_epd_raw = _pick_field(flat, ("has_epd", "epd", "epd url", "epd_id"), ("epd",))
                        has_epd = (epd_gwp is not None) or (_parse_bool(has_epd_raw) is True) or (bool(has_epd_raw) and _parse_bool(has_epd_raw) is not False)
                        cert = _pick_field(flat, ("certification", "cert", "fsc", "pefc", "cradle", "c2c", "ecolabel"), ("cert", "fsc", "c2c"))
                        reused_raw = _pick_field(flat, ("reused", "existing", "circular", "secondhand", "hergebruik"), ("reuse", "circul", "exist"))
                        reused = (_parse_bool(reused_raw) is True) or _is_reused_class(cl)

                        ffe_items.append({
                            "uuid": uid,
                            "name": sym_name or pio_name or (vs.GetName(h) or "") or cl,
                            "class": cl,
                            "layer": lname,
                            "type_name": type_name(t),
                            "is_3d": check_is_3d(h, t, sym_name=sym_name),
                            "bbox_m": bbox_m,
                            "center_m": center_m,
                            "records": recs,
                            "product_id": prod_id,
                            "manufacturer": mfr,
                            "category": cat,
                            "status": status,
                            "price": price,
                            "seat_type": seat_type,
                            "seat_count": int(round(seat_cnt)) if seat_cnt is not None else None,
                            "epd_gwp": epd_gwp,
                            "has_epd": bool(has_epd),
                            "certification": cert,
                            "reused": bool(reused),
                            "finish": finish_val,
                        })

                if t == T_GROUP and depth < MAX_DEPTH:
                    visit(vs.FInGroup(h), lname, layer_wall_h_m, depth + 1)
            except Exception:
                pass
            h = vs.NextObj(h)

    for lh, lname, lwh in design_layer_handles:
        visit(vs.FInLayer(lh), lname, lwh, 0)

    unused = sorted(defined_syms - used_syms)
    health["used_symbols_count"] = len(used_syms & defined_syms)
    health["unused_symbols"] = unused[:200]
    health["unused_symbols_total"] = len(unused)

    return {
        "doc": doc_info,
        "spaces": spaces,
        "ffe": ffe_items,
        "ffe_total_count": ffe_total[0],
        "ffe_truncated": ffe_total[0] > len(ffe_items),
        "partitions_openings_finishes": {
            "walls": walls,
            "doors": doors,
            "windows": windows,
            "slabs_finishes": slabs_finishes,
        },
        "mep_lighting": {
            "lighting": lighting,
            "power_data": power_data,
        },
        "health": health,
    }
