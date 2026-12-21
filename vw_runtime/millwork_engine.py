"""Parametric Architectural Millwork & Joinery Section Engine for Vectorworks.

Replaces naive perimeter-offset "hollow box" sections with real, buildable
joinery construction:
  - Discrete butt-jointed / mitered panels (gables, internal dividers, rebated
    rear back panel, separate door/drawer leaves with 2-3 mm reveal gaps)
  - Recessed plinth / toe-kick with structural timber framing battens ('X'-marks)
  - Overhanging countertop / worktop on distinct stone/hardwood detail class
  - Adjustable recessed shelves, optional LED extrusion channels, ceiling/wall
    scribe filler strips, drawer boxes with runner clearances
  - True Cut vs. Beyond lineweight hierarchy using canonical D/DOCK classes:
      06 DETAILS-multiplex H, 06 DETAILS-multiplex V, 06 DETAILS-hardwood,
      06 DETAILS-nautural stone, 06 DETAILS-steel, 06 DETAILS-glass,
      06 DETAILS-text & dimensions, 72 MILLWORK-new furniture
  - 3D-to-2D inspection and sectioning (`inspect_millwork_3d`, `section_from_3d`)
    that slices detailed multi-part 3D assemblies into real CUT vs. BEYOND parts
    or populates constructible joinery inside a conceptual 3D mass envelope.

Strictly Python 3.9.2 compatible and stdlib-only.
"""
import math
import vs

try:
    from .vw_utils import (
        CTX,
        MAX_DEPTH,
        T_EXTRUDE,
        T_GROUP,
        T_PARAMETRIC,
        T_POLY3D,
        T_SYMBOL,
        _apply_dim_formatting,
        _apply_text_formatting,
        _bbox,
        _class_list,
        _collect_handles,
        _decorate,
        _nums,
        _records,
        _type,
        command,
        doc_to_mm,
        get_obj_by_uuid,
        get_units_info,
        get_uuid,
        guard_layer,
        mm_to_doc,
        type_name,
    )
except ImportError:
    from vw_utils import (
        CTX,
        MAX_DEPTH,
        T_EXTRUDE,
        T_GROUP,
        T_PARAMETRIC,
        T_POLY3D,
        T_SYMBOL,
        _apply_dim_formatting,
        _apply_text_formatting,
        _bbox,
        _class_list,
        _collect_handles,
        _decorate,
        _nums,
        _records,
        _type,
        command,
        doc_to_mm,
        get_obj_by_uuid,
        get_units_info,
        get_uuid,
        guard_layer,
        mm_to_doc,
        type_name,
    )


# ---------------------------------------------------------------------------
# Canonical D/DOCK Millwork Detail Classes & Monochrome Graphic Hierarchy
# ---------------------------------------------------------------------------
CLS_MPX_H = "06 DETAILS-multiplex H"
CLS_MPX_V = "06 DETAILS-multiplex V"
CLS_HARDWOOD = "06 DETAILS-hardwood"
CLS_STONE = "06 DETAILS-nautural stone"   # Exact canonical D/DOCK spelling
CLS_STEEL = "06 DETAILS-steel"
CLS_GLASS = "06 DETAILS-glass"
CLS_DIMS = "06 DETAILS-text & dimensions"
CLS_BEYOND = "72 MILLWORK-new furniture"
CLS_SECTION_LINE = "00 BASIS-section lines"

VALID_TYPOLOGIES = (
    "base_cabinet",
    "tall_cabinet",
    "shelving_credenza",
    "banquette",
    "reception_desk",
)
VALID_VIEWS = ("plan_section", "vertical_section", "front_elevation")

# Distinct monochrome fills per cut material (used if class not pre-styled with hatch)
MATERIAL_STYLES = {
    "mpx_h": {"class": CLS_MPX_H, "fill_rgb": [228, 228, 228], "pen_rgb": [0, 0, 0], "lw_mm": 0.35},
    "mpx_v": {"class": CLS_MPX_V, "fill_rgb": [212, 212, 212], "pen_rgb": [0, 0, 0], "lw_mm": 0.35},
    "hardwood": {"class": CLS_HARDWOOD, "fill_rgb": [196, 196, 196], "pen_rgb": [0, 0, 0], "lw_mm": 0.35},
    "stone": {"class": CLS_STONE, "fill_rgb": [238, 238, 238], "pen_rgb": [0, 0, 0], "lw_mm": 0.35},
    "steel": {"class": CLS_STEEL, "fill_rgb": [145, 145, 145], "pen_rgb": [0, 0, 0], "lw_mm": 0.35},
    "glass": {"class": CLS_GLASS, "fill_rgb": [246, 246, 246], "pen_rgb": [0, 0, 0], "lw_mm": 0.25},
    "foam": {"class": CLS_BEYOND, "fill_rgb": [242, 242, 242], "pen_rgb": [20, 20, 20], "lw_mm": 0.25},
    "beyond": {"class": CLS_BEYOND, "no_fill": True, "pen_rgb": [65, 65, 65], "lw_mm": 0.13},
    "dashed": {"class": CLS_BEYOND, "no_fill": True, "pen_rgb": [90, 90, 90], "lw_mm": 0.13, "dashed": True},
    "datum": {"class": CLS_SECTION_LINE, "no_fill": True, "pen_rgb": [0, 0, 0], "lw_mm": 0.25},
    "batten_x": {"class": CLS_HARDWOOD, "no_fill": True, "pen_rgb": [50, 50, 50], "lw_mm": 0.13},
    "callout": {"class": CLS_DIMS, "no_fill": True, "pen_rgb": [35, 35, 35], "lw_mm": 0.13},
}

# Standard D/DOCK joinery construction defaults (mm)
DEFAULT_SPEC = {
    "board_thick": 18.0,             # Gables, dividers, bottom/top carcass boards
    "back_thick": 9.0,               # Rebated rear back panel (9 or 18 mm)
    "back_recess": 10.0,             # Rear wall scribing/ventilation void
    "door_thick": 18.0,              # Door / drawer front thickness (18-22 mm)
    "door_overlay": "overlay",       # 'overlay' (frameless) or 'inset'
    "door_standoff": 2.0,            # Bumper clearance between carcass & door back
    "reveal_gap": 3.0,               # Shadow gap between adjacent doors/drawers
    "plinth_h": 100.0,               # Recessed toe-kick height
    "plinth_recess": 50.0,           # Toe-kick setback from door front
    "countertop_thick": 30.0,        # Worktop / counter thickness
    "countertop_overhang": 20.0,     # Front overhang past door face
    "countertop_material": "stone",  # 'stone' or 'hardwood'
    "upstand_h": 0.0,                # Optional backsplash height (e.g. 100 mm)
    "shelf_thick": 22.0,             # Adjustable shelf thickness
    "shelf_setback": 25.0,           # Shelf setback from carcass front edge
    "scribe_w": 15.0,                # Wall / ceiling scribe filler width
    "end_pilaster_w": 0.0,           # > 0 creates boxed hollow pilasters (e.g. 50 or 80 mm)
    "drawer_runner_clearance": 13.0, # Side runner clearance each side (Blum std)
    "framing_batten": 44.0,          # Structural timber framing batten size (X-mark)
    "led_channel": True,             # Recessed 12x10 mm LED channel in shelving/tall
    "base_height": 900.0,            # Lower credenza/worktop height for shelving_credenza
    "upper_depth": 380.0,            # Upper shelving depth for shelving_credenza
    "upper_shelves": 4,              # Number of adjustable shelves in upper zone
    "seat_height": 450.0,            # Banquette finished seat height
    "cushion_thick": 50.0,           # Banquette seat & back foam thickness
    "backrest_angle_deg": 98.0,      # Banquette ergonomic backrest angle
    "include_table": False,          # Optional cantilevered steel table for banquette
    "desk_height": 740.0,            # Reception inner worktop height
    "transaction_depth": 300.0,      # Reception upper transaction ledge depth
    "include_dims": True,
    "include_callouts": True,
    "include_swings": True,
    "use_native_dims": True,
    "hatch_cut": None,               # Optional named VW vector hatch for cut boards
    "by_class_if_exists": True,      # Inherit studio class hatch if 06 DETAILS-* exists
}


# ---------------------------------------------------------------------------
# Pure Millimeter Spec Normalization & Bay Layout Solver
# ---------------------------------------------------------------------------
def _merge_spec(typology, raw_spec):
    spec = dict(DEFAULT_SPEC)
    if typology == "base_cabinet":
        spec["led_channel"] = False
    elif typology == "tall_cabinet":
        spec["countertop_thick"] = 0.0
        spec["countertop_overhang"] = 0.0
        spec["upper_shelves"] = 5
    elif typology == "banquette":
        spec["countertop_thick"] = 0.0
        spec["countertop_overhang"] = 0.0
        spec["board_thick"] = 20.0
        spec["led_channel"] = False
    elif typology == "reception_desk":
        spec["countertop_overhang"] = 20.0
        spec["led_channel"] = True

    if isinstance(raw_spec, dict):
        for k, v in raw_spec.items():
            if v is not None:
                spec[k] = v

    # Sanitize numeric bounds so geometry can never invert
    spec["board_thick"] = max(6.0, min(60.0, float(spec["board_thick"])))
    spec["back_thick"] = max(4.0, min(40.0, float(spec["back_thick"])))
    spec["back_recess"] = max(0.0, min(80.0, float(spec["back_recess"])))
    spec["door_thick"] = max(10.0, min(40.0, float(spec["door_thick"])))
    spec["door_standoff"] = max(0.0, min(10.0, float(spec["door_standoff"])))
    spec["reveal_gap"] = max(1.0, min(10.0, float(spec["reveal_gap"])))
    spec["plinth_h"] = max(0.0, min(250.0, float(spec["plinth_h"])))
    spec["plinth_recess"] = max(0.0, min(150.0, float(spec["plinth_recess"])))
    spec["countertop_thick"] = max(0.0, min(120.0, float(spec["countertop_thick"])))
    spec["countertop_overhang"] = max(0.0, min(150.0, float(spec["countertop_overhang"])))
    spec["shelf_thick"] = max(10.0, min(60.0, float(spec["shelf_thick"])))
    spec["shelf_setback"] = max(0.0, min(120.0, float(spec["shelf_setback"])))
    spec["scribe_w"] = max(0.0, min(80.0, float(spec["scribe_w"])))
    spec["end_pilaster_w"] = max(0.0, min(150.0, float(spec["end_pilaster_w"])))
    spec["drawer_runner_clearance"] = max(5.0, min(30.0, float(spec["drawer_runner_clearance"])))
    spec["framing_batten"] = max(20.0, min(80.0, float(spec["framing_batten"])))
    spec["door_overlay"] = "inset" if str(spec.get("door_overlay", "overlay")).lower() == "inset" else "overlay"
    return spec


def _default_dims_for_typology(typology):
    if typology == "base_cabinet":
        return 2400.0, 600.0, 900.0
    if typology == "tall_cabinet":
        return 2400.0, 600.0, 2400.0
    if typology == "shelving_credenza":
        return 2400.0, 550.0, 2700.0
    if typology == "banquette":
        return 2200.0, 620.0, 1000.0
    if typology == "reception_desk":
        return 2600.0, 800.0, 1100.0
    return 2400.0, 600.0, 900.0


def _resolve_bays(width_mm, typology, raw_bays, spec):
    """Compute exact non-overlapping panel & clear-bay x-intervals summing strictly to width_mm."""
    t = spec["board_thick"]
    end_w = spec["end_pilaster_w"] if spec["end_pilaster_w"] >= t else t
    left_w = end_w
    right_w = end_w

    if raw_bays and isinstance(raw_bays, list):
        bays_in = [dict(b) if isinstance(b, dict) else {"type": str(b)} for b in raw_bays]
    elif typology == "banquette":
        n_ribs = max(2, int(round(width_mm / 600.0)))
        bays_in = [{"type": "banquette_bay"} for _ in range(n_ribs)]
    elif typology == "reception_desk":
        n = max(2, min(6, int(round((width_mm - left_w - right_w) / 700.0))))
        bays_in = []
        for i in range(n):
            bays_in.append({"type": "knee_space" if i == n // 2 else "drawers", "drawer_count": 3})
    elif typology == "base_cabinet":
        n = max(1, min(8, int(round((width_mm - left_w - right_w) / 600.0))))
        bays_in = []
        for i in range(n):
            if n >= 3 and i == 0:
                bays_in.append({"type": "drawers", "drawer_count": 3})
            else:
                bays_in.append({"type": "door", "hinge": "left" if (i % 2 == 0) else "right"})
    elif typology == "shelving_credenza":
        n = max(1, min(8, int(round((width_mm - left_w - right_w) / 600.0))))
        bays_in = []
        for i in range(n):
            bays_in.append({
                "type": "drawers" if (n >= 3 and i == n // 2) else "door",
                "upper_type": "open_shelves",
                "hinge": "left" if (i % 2 == 0) else "right",
                "drawer_count": 3,
                "shelves": int(spec.get("upper_shelves", 4)),
            })
    else:  # tall_cabinet
        n = max(1, min(8, int(round((width_mm - left_w - right_w) / 600.0))))
        bays_in = [
            {"type": "door", "hinge": "left" if (i % 2 == 0) else "right", "shelves": int(spec.get("upper_shelves", 5))}
            for i in range(n)
        ]

    n_bays = max(1, len(bays_in))
    div_t = t
    avail_clear = width_mm - left_w - right_w - (n_bays - 1) * div_t
    if avail_clear <= n_bays * 40.0:
        raise ValueError(
            "width_mm (%.1f) too narrow for %d bays with %.1f mm boards" % (width_mm, n_bays, t)
        )

    # Resolve individual bay clear widths so they sum EXACTLY to avail_clear
    specified = []
    unspecified_idx = []
    for i, b in enumerate(bays_in):
        w_val = b.get("clear_width")
        if w_val is None and b.get("width") is not None:
            # Caller gave module width (center-to-center or nominal); convert cleanly
            w_val = float(b["width"]) - div_t
        if w_val is not None and float(w_val) > 0:
            specified.append((i, max(60.0, float(w_val))))
        else:
            unspecified_idx.append(i)

    clear_widths = [0.0] * n_bays
    spec_sum = sum(w for _, w in specified)

    if not unspecified_idx:
        # Scale proportionally if user widths don't exactly equal avail_clear
        if spec_sum > 0:
            scale = avail_clear / spec_sum
            running = 0.0
            for idx, (i, w) in enumerate(specified):
                if idx == len(specified) - 1:
                    clear_widths[i] = round(avail_clear - running, 2)
                else:
                    cw = round(w * scale, 2)
                    clear_widths[i] = cw
                    running += cw
        else:
            running = 0.0
            for i in range(n_bays):
                if i == n_bays - 1:
                    clear_widths[i] = round(avail_clear - running, 2)
                else:
                    cw = round(avail_clear / float(n_bays), 2)
                    clear_widths[i] = cw
                    running += cw
    else:
        rem = avail_clear - spec_sum
        if rem < len(unspecified_idx) * 60.0:
            # Too tight: scale everything proportionally
            eq_unspec = max(200.0, avail_clear / float(n_bays))
            raw_all = [0.0] * n_bays
            for i, w in specified:
                raw_all[i] = w
            for i in unspecified_idx:
                raw_all[i] = eq_unspec
            tot = sum(raw_all)
            running = 0.0
            for i in range(n_bays):
                if i == n_bays - 1:
                    clear_widths[i] = round(avail_clear - running, 2)
                else:
                    cw = round(raw_all[i] * (avail_clear / tot), 2)
                    clear_widths[i] = cw
                    running += cw
        else:
            for i, w in specified:
                clear_widths[i] = round(w, 2)
            rem = avail_clear - sum(clear_widths[i] for i, _ in specified)
            each = rem / float(len(unspecified_idx))
            running_u = 0.0
            for idx, i in enumerate(unspecified_idx):
                if idx == len(unspecified_idx) - 1:
                    clear_widths[i] = round(rem - running_u, 2)
                else:
                    cw = round(each, 2)
                    clear_widths[i] = cw
                    running_u += cw

    # Assemble exact x intervals
    resolved_bays = []
    dividers = []
    x = left_w
    for i, b in enumerate(bays_in):
        cw = clear_widths[i]
        btype = str(b.get("type") or "door").lower()
        doors = int(b.get("doors") or (2 if (btype == "double_door" or (btype == "door" and cw >= 750.0)) else 1))
        resolved_bays.append({
            "index": i,
            "type": btype,
            "upper_type": str(b.get("upper_type") or ("open_shelves" if typology == "shelving_credenza" else btype)).lower(),
            "x1": x,
            "x2": x + cw,
            "clear_w": cw,
            "doors": doors,
            "hinge": str(b.get("hinge") or ("left" if i % 2 == 0 else "right")).lower(),
            "drawer_count": max(1, min(8, int(b.get("drawer_count", 3)))),
            "shelves": max(0, min(12, int(b.get("shelves", 1 if typology == "base_cabinet" else spec.get("upper_shelves", 4))))),
            "glazing": bool(b.get("glazing", False)),
            "label": str(b.get("label") or ""),
        })
        x += cw
        if i < n_bays - 1:
            dividers.append({"x1": x, "x2": x + div_t, "w": div_t})
            x += div_t

    return {
        "left_end": {"x1": 0.0, "x2": left_w, "w": left_w, "hollow": left_w >= max(40.0, 2.0 * t + 4.0)},
        "right_end": {"x1": width_mm - right_w, "x2": width_mm, "w": right_w, "hollow": right_w >= max(40.0, 2.0 * t + 4.0)},
        "dividers": dividers,
        "bays": resolved_bays,
    }


# ---------------------------------------------------------------------------
# Pure Primitive Collectors (All coordinates in local mm)
# ---------------------------------------------------------------------------
def _add_rect(prims, x1, y1, x2, y2, mat, role, meta=None):
    if abs(x2 - x1) < 0.05 or abs(y2 - y1) < 0.05:
        return
    item = {
        "k": "rect",
        "x1": round(min(x1, x2), 3),
        "y1": round(min(y1, y2), 3),
        "x2": round(max(x1, x2), 3),
        "y2": round(max(y1, y2), 3),
        "mat": mat,
        "role": role,
    }
    if meta:
        item.update(meta)
    prims.append(item)


def _add_rrect(prims, x1, y1, x2, y2, rx, mat, role):
    if abs(x2 - x1) < 0.05 or abs(y2 - y1) < 0.05:
        return
    prims.append({
        "k": "rrect",
        "x1": round(min(x1, x2), 3),
        "y1": round(min(y1, y2), 3),
        "x2": round(max(x1, x2), 3),
        "y2": round(max(y1, y2), 3),
        "rx": round(float(rx), 3),
        "mat": mat,
        "role": role,
    })


def _add_line(prims, x1, y1, x2, y2, mat, role, arrow_end=False):
    if math.hypot(x2 - x1, y2 - y1) < 0.05:
        return
    prims.append({
        "k": "line",
        "x1": round(x1, 3),
        "y1": round(y1, 3),
        "x2": round(x2, 3),
        "y2": round(y2, 3),
        "mat": mat,
        "role": role,
        "arrow_end": bool(arrow_end),
    })


def _add_circle(prims, cx, cy, r, mat, role):
    if r <= 0.05:
        return
    prims.append({
        "k": "circle",
        "cx": round(cx, 3),
        "cy": round(cy, 3),
        "r": round(r, 3),
        "mat": mat,
        "role": role,
    })


def _add_poly(prims, pts, mat, role, closed=True):
    prims.append({
        "k": "poly",
        "pts": [(round(float(x), 3), round(float(y), 3)) for x, y in pts],
        "closed": bool(closed),
        "mat": mat,
        "role": role,
    })


def _add_text(prims, x, y, text, size_pt=7.5, align="left", role="label", bold=False):
    prims.append({
        "k": "text",
        "x": round(x, 3),
        "y": round(y, 3),
        "text": str(text),
        "size_pt": float(size_pt),
        "align": align,
        "bold": bool(bold),
        "role": role,
    })


def _add_dim(dims, x1, y1, x2, y2, offset_mm, orient="h", role="dim"):
    span = abs(x2 - x1) if orient == "h" else abs(y2 - y1)
    if span < 0.5:
        return
    dims.append({
        "x1": round(x1, 3),
        "y1": round(y1, 3),
        "x2": round(x2, 3),
        "y2": round(y2, 3),
        "offset_mm": round(offset_mm, 3),
        "orient": orient,
        "value_mm": round(span, 1),
        "role": role,
    })


def _add_timber_batten(prims, x1, y1, x2, y2, role="plinth_batten"):
    """Draw a structural timber batten/stud in section: hardwood rect + architectural 'X' diagonals."""
    _add_rect(prims, x1, y1, x2, y2, "hardwood", role)
    _add_line(prims, x1, y1, x2, y2, "batten_x", role + "_x")
    _add_line(prims, x1, y2, x2, y1, "batten_x", role + "_x")


def _add_hollow_pilaster(prims, x1, y1, x2, y2, skin_t, role="pilaster"):
    """Draw a boxed hollow architectural pilaster (like 50-80 mm wire-chase end pillar) using 4 discrete boards."""
    _add_rect(prims, x1, y1, x1 + skin_t, y2, "mpx_v", role + "_outer")
    _add_rect(prims, x2 - skin_t, y1, x2, y2, "mpx_v", role + "_inner")
    if (y2 - y1) > 2.2 * skin_t and (x2 - x1) > 2.0 * skin_t:
        _add_rect(prims, x1 + skin_t, y1, x2 - skin_t, y1 + skin_t, "mpx_v", role + "_front")
        _add_rect(prims, x1 + skin_t, y2 - skin_t, x2 - skin_t, y2, "mpx_v", role + "_rear")


# ---------------------------------------------------------------------------
# View 1: Horizontal Plan Section (Discrete Panels, Reveals, Internal Clearances)
# ---------------------------------------------------------------------------
def build_plan_section_geometry(width_mm, depth_mm, height_mm, typology, bays_layout, spec, cut_z_mm=None):
    """Build accurate architectural Plan Section geometry in local mm (Front at y=0, Rear Wall at y=depth_mm)."""
    prims = []
    dims = []
    t = spec["board_thick"]
    back_t = spec["back_thick"]
    back_rec = spec["back_recess"]
    door_t = spec["door_thick"]
    standoff = spec["door_standoff"]
    gap = spec["reveal_gap"]
    overlay = spec["door_overlay"]
    overhang = spec["countertop_overhang"] if spec["countertop_thick"] > 0 else 0.0
    setback = spec["shelf_setback"]
    runner_clr = spec["drawer_runner_clearance"]

    if cut_z_mm is None:
        cut_z_mm = 300.0 if typology == "banquette" else (500.0 if typology in ("base_cabinet", "reception_desk") else 1200.0)

    # Rear wall reference datum line (beyond)
    _add_line(prims, -80.0, depth_mm, width_mm + 80.0, depth_mm, "datum", "rear_wall_line")

    # ---- Banquette Plan Section (timber framing + cladding + cushion projection) ----
    if typology == "banquette":
        clad_t = t
        batten = min(spec["framing_batten"], max(25.0, depth_mm * 0.1))
        back_struct_d = 120.0
        # Discrete front timber cladding board
        _add_rect(prims, clad_t, 0.0, width_mm - clad_t, clad_t, "hardwood", "front_cladding")
        # Left & right end gable claddings
        _add_rect(prims, 0.0, 0.0, clad_t, depth_mm, "hardwood", "left_gable")
        _add_rect(prims, width_mm - clad_t, 0.0, width_mm, depth_mm, "hardwood", "right_gable")
        # Rear structural backrest panel
        _add_rect(prims, clad_t, depth_mm - back_struct_d, width_mm - clad_t, depth_mm - back_struct_d + clad_t, "mpx_v", "backrest_panel")
        # Structural framing studs/battens (X-marked) along front & rear rails
        xs_studs = [clad_t] + [d["x1"] for d in bays_layout["dividers"]] + [width_mm - clad_t - batten]
        for sx in xs_studs:
            _add_timber_batten(prims, sx, clad_t, sx + batten, clad_t + batten, "front_stud")
            _add_timber_batten(prims, sx, depth_mm - back_struct_d - batten, sx + batten, depth_mm - back_struct_d, "rear_stud")
            # Internal cross-rib board beyond
            _add_line(prims, sx + batten * 0.5, clad_t + batten, sx + batten * 0.5, depth_mm - back_struct_d - batten, "beyond", "seat_rib")
        # Upholstered back cushion projection (beyond, rounded rect)
        _add_rrect(prims, clad_t + 5.0, depth_mm - back_struct_d - spec["cushion_thick"], width_mm - clad_t - 5.0, depth_mm - back_struct_d, 10.0, "beyond", "back_cushion_proj")
        # Seat cushion perimeter projection
        _add_rrect(prims, clad_t + 2.0, 2.0, width_mm - clad_t - 2.0, depth_mm - back_struct_d - spec["cushion_thick"], 10.0, "dashed", "seat_cushion_proj")
        if spec["include_dims"]:
            _add_dim(dims, 0.0, 0.0, clad_t, 0.0, -110.0, "h", "dim_gable")
            _add_dim(dims, clad_t, 0.0, width_mm - clad_t, 0.0, -110.0, "h", "dim_clear")
            _add_dim(dims, width_mm - clad_t, 0.0, width_mm, 0.0, -110.0, "h", "dim_gable")
            _add_dim(dims, 0.0, 0.0, width_mm, 0.0, -210.0, "h", "dim_overall_w")
            _add_dim(dims, 0.0, 0.0, 0.0, depth_mm, -140.0, "v", "dim_overall_d")
        _add_text(prims, 0.0, -310.0, "PLAN SECTION (CUT +%.0f mm) · %.0f x %.0f mm" % (cut_z_mm, width_mm, depth_mm), 8.5, "left", "view_title", True)
        return {
            "view": "plan_section",
            "cut_z_mm": cut_z_mm,
            "bbox_mm": [-220.0, -360.0, width_mm + 120.0, depth_mm + 100.0],
            "primitives": prims,
            "dimensions": dims,
            "panel_count": sum(1 for p in prims if p["k"] == "rect" and p["mat"] != "beyond"),
            "bays": bays_layout["bays"],
        }

    # ---- Cabinetry / Shelving / Reception Plan Section ----
    has_doors_at_cut = any(
        b["type"] in ("door", "double_door", "drawers")
        for b in bays_layout["bays"]
    )
    if typology == "shelving_credenza" and cut_z_mm > spec["base_height"]:
        # Cutting through upper open shelving zone (shallower depth!)
        eff_depth = min(depth_mm, float(spec["upper_depth"]))
        y_rear = depth_mm
        y_front_zone = depth_mm - eff_depth
        has_doors_at_cut = any(b["upper_type"] in ("door", "double_door") for b in bays_layout["bays"])
        # Show lower credenza front edge & countertop below cut as beyond/projection lines!
        _add_line(prims, 0.0, 0.0, width_mm, 0.0, "beyond", "lower_credenza_front")
        _add_line(prims, 0.0, 0.0, 0.0, y_front_zone, "beyond", "lower_credenza_left")
        _add_line(prims, width_mm, 0.0, width_mm, y_front_zone, "beyond", "lower_credenza_right")
        if overhang > 0:
            _add_line(prims, 0.0, -overhang, width_mm, -overhang, "dashed", "countertop_overhang_proj")
    else:
        eff_depth = depth_mm
        y_rear = depth_mm
        y_front_zone = 0.0

    # Carcass front plane vs door front plane (never fused into one offset ring!)
    if has_doors_at_cut and overlay == "overlay":
        y_door_front = y_front_zone
        y_door_back = y_front_zone + door_t
        y_carcass_front = y_door_back + standoff
    else:
        y_door_front = y_front_zone
        y_door_back = y_front_zone + door_t
        y_carcass_front = y_front_zone

    y_back_rear = y_rear - back_rec
    y_back_front = y_back_rear - back_t

    # 1. Left & Right Outer Gables (or Hollow Pilasters) — discrete vertical cut panels
    le = bays_layout["left_end"]
    re_ = bays_layout["right_end"]
    if le["hollow"]:
        _add_hollow_pilaster(prims, le["x1"], y_carcass_front, le["x2"], y_rear, t, "left_pilaster")
    else:
        _add_rect(prims, le["x1"], y_carcass_front, le["x2"], y_rear, "mpx_v", "left_gable")

    if re_["hollow"]:
        _add_hollow_pilaster(prims, re_["x1"], y_carcass_front, re_["x2"], y_rear, t, "right_pilaster")
    else:
        _add_rect(prims, re_["x1"], y_carcass_front, re_["x2"], y_rear, "mpx_v", "right_gable")

    # 2. Internal Vertical Dividers — butt cleanly against y_back_front (never overlapping back panel!)
    for idx, div in enumerate(bays_layout["dividers"]):
        _add_rect(prims, div["x1"], y_carcass_front, div["x2"], y_back_front, "mpx_v", "divider_%d" % (idx + 1))

    # 3. Rebated Rear Back Panel — discrete panel set between left & right gables
    _add_rect(prims, le["x2"], y_back_front, re_["x1"], y_back_rear, "mpx_v", "back_panel")

    # 4. Per-bay Front Leaves (Doors / Drawers with exact reveals) + Internal Beyond Details
    n_bays = len(bays_layout["bays"])
    for i, bay in enumerate(bays_layout["bays"]):
        bx1, bx2 = bay["x1"], bay["x2"]
        btype = bay["upper_type"] if (typology == "shelving_credenza" and cut_z_mm > spec["base_height"]) else bay["type"]

        # Calculate outer front leaf span (with exact reveal_gap between neighbors)
        if overlay == "overlay":
            leaf_left = 0.0 if i == 0 else (bx1 - t * 0.5 + gap * 0.5)
            leaf_right = width_mm if i == n_bays - 1 else (bx2 + t * 0.5 - gap * 0.5)
            # If outer pilasters are hollow/wide, overlay stops flush or inset inside pilaster
            if i == 0 and le["hollow"]:
                leaf_left = le["x2"] + gap
            if i == n_bays - 1 and re_["hollow"]:
                leaf_right = re_["x1"] - gap
        else:
            leaf_left = bx1 + gap
            leaf_right = bx2 - gap

        front_mat = "glass" if bay["glazing"] else "mpx_v"

        if btype in ("door", "double_door"):
            if bay["doors"] >= 2 and (leaf_right - leaf_left) > 200.0:
                mid = (leaf_left + leaf_right) * 0.5
                _add_rect(prims, leaf_left, y_door_front, mid - gap * 0.5, y_door_back, front_mat, "door_leaf_%d_L" % (i + 1))
                _add_rect(prims, mid + gap * 0.5, y_door_front, leaf_right, y_door_back, front_mat, "door_leaf_%d_R" % (i + 1))
            else:
                _add_rect(prims, leaf_left, y_door_front, leaf_right, y_door_back, front_mat, "door_leaf_%d" % (i + 1))
            # Recessed internal shelf edge beyond cut
            shelf_y = y_carcass_front + setback
            if shelf_y < y_back_front - 20.0:
                _add_line(prims, bx1, shelf_y, bx2, shelf_y, "beyond", "shelf_edge_beyond")
            # Concealed cup hinge indicator on hinge side
            hx = (bx1 + 22.0) if bay["hinge"] == "left" else (bx2 - 22.0)
            _add_circle(prims, hx, y_carcass_front + 37.0, 12.0, "beyond", "hinge_cup")

        elif btype == "drawers":
            # Separate drawer front panel
            _add_rect(prims, leaf_left, y_door_front, leaf_right, y_door_back, front_mat, "drawer_front_%d" % (i + 1))
            # Internal drawer box sides + back with runner clearances (beyond/cut detail like Image 6!)
            dx1 = bx1 + runner_clr
            dx2 = bx2 - runner_clr
            d_box_t = 16.0
            dy_front = y_carcass_front + 6.0
            dy_back = min(y_back_front - 30.0, dy_front + 450.0)
            if (dx2 - dx1) > 4.0 * d_box_t and (dy_back - dy_front) > 80.0:
                _add_rect(prims, dx1, dy_front, dx1 + d_box_t, dy_back, "beyond", "drawer_box_L")
                _add_rect(prims, dx2 - d_box_t, dy_front, dx2, dy_back, "beyond", "drawer_box_R")
                _add_rect(prims, dx1 + d_box_t, dy_back - d_box_t, dx2 - d_box_t, dy_back, "beyond", "drawer_box_back")
                _add_rect(prims, dx1 + d_box_t, dy_front, dx2 - d_box_t, dy_front + d_box_t, "beyond", "drawer_subfront")
                # Runner tracks in the 13 mm side clearance zone
                _add_line(prims, bx1 + runner_clr * 0.5, dy_front, bx1 + runner_clr * 0.5, dy_back, "dashed", "runner_L")
                _add_line(prims, bx2 - runner_clr * 0.5, dy_front, bx2 - runner_clr * 0.5, dy_back, "dashed", "runner_R")

        elif btype == "open_shelves":
            # No door! Show recessed shelf front edge & rear LED groove beyond
            shelf_y = y_carcass_front + setback
            if shelf_y < y_back_front - 20.0:
                _add_line(prims, bx1, shelf_y, bx2, shelf_y, "beyond", "open_shelf_edge")

        elif btype == "knee_space":
            # Modesty panel setback at back/mid for reception desk
            mod_y = y_front_zone + min(220.0, eff_depth * 0.35)
            _add_rect(prims, bx1, mod_y, bx2, mod_y + t, "mpx_v", "modesty_panel")

        elif btype == "appliance":
            # Clear appliance niche with dashed outline
            _add_rect(prims, bx1 + 5.0, y_carcass_front + 5.0, bx2 - 5.0, y_back_front - 5.0, "dashed", "appliance_clearance")

    # 5. Countertop overhang dashed projection line (when cutting below counter)
    if overhang > 0 and cut_z_mm <= spec["base_height"]:
        _add_line(prims, 0.0, -overhang, width_mm, -overhang, "dashed", "countertop_overhang_proj")
        _add_line(prims, 0.0, 0.0, 0.0, -overhang, "dashed", "countertop_overhang_L")
        _add_line(prims, width_mm, 0.0, width_mm, -overhang, "dashed", "countertop_overhang_R")

    # 6. Accurate Dimension Chains (Panel-by-panel clear widths + overall W & D)
    if spec["include_dims"]:
        dim_y1 = -110.0 - overhang
        dim_y2 = -210.0 - overhang
        # Chain 1: gable | bay1 | div | bay2 | ... | gable (exact conservation to width_mm!)
        _add_dim(dims, le["x1"], y_front_zone, le["x2"], y_front_zone, dim_y1 - y_front_zone, "h", "dim_left_gable")
        for idx, bay in enumerate(bays_layout["bays"]):
            _add_dim(dims, bay["x1"], y_front_zone, bay["x2"], y_front_zone, dim_y1 - y_front_zone, "h", "dim_bay_%d" % (idx + 1))
            if idx < len(bays_layout["dividers"]):
                dv = bays_layout["dividers"][idx]
                _add_dim(dims, dv["x1"], y_front_zone, dv["x2"], y_front_zone, dim_y1 - y_front_zone, "h", "dim_div_%d" % (idx + 1))
        _add_dim(dims, re_["x1"], y_front_zone, re_["x2"], y_front_zone, dim_y1 - y_front_zone, "h", "dim_right_gable")
        # Chain 2: Overall width
        _add_dim(dims, 0.0, y_front_zone, width_mm, y_front_zone, dim_y2 - y_front_zone, "h", "dim_overall_w")
        # Left side depth breakdown
        if has_doors_at_cut and overlay == "overlay":
            _add_dim(dims, 0.0, y_door_front, 0.0, y_carcass_front, -95.0, "v", "dim_door_depth")
        _add_dim(dims, 0.0, y_carcass_front, 0.0, y_back_front, -95.0, "v", "dim_clear_depth")
        _add_dim(dims, 0.0, y_back_front, 0.0, y_rear, -95.0, "v", "dim_back_zone")
        _add_dim(dims, 0.0, 0.0, 0.0, depth_mm, -185.0, "v", "dim_overall_d")

    _add_text(
        prims,
        0.0,
        -300.0 - overhang,
        "PLAN SECTION (CUT +%.0f mm) · %.0f x %.0f mm" % (cut_z_mm, width_mm, depth_mm),
        8.5,
        "left",
        "view_title",
        True,
    )

    return {
        "view": "plan_section",
        "cut_z_mm": cut_z_mm,
        "bbox_mm": [-240.0, -350.0 - overhang, width_mm + 120.0, depth_mm + 100.0],
        "primitives": prims,
        "dimensions": dims,
        "panel_count": sum(1 for p in prims if p["k"] == "rect" and p["mat"] not in ("beyond", "dashed")),
        "bays": bays_layout["bays"],
    }


# ---------------------------------------------------------------------------
# View 2: Vertical Section (Plinth X-Battens, Carcass, Overhang, Shelves, Scribe)
# ---------------------------------------------------------------------------
def build_vertical_section_geometry(width_mm, depth_mm, height_mm, typology, bays_layout, spec):
    """Build accurate architectural Vertical Section (Rear Wall at x=0, Front at x=depth_mm, FFL at y=0)."""
    prims = []
    dims = []
    callouts = []   # list of (target_x, target_y, label)

    t = spec["board_thick"]
    back_t = spec["back_thick"]
    back_rec = spec["back_recess"]
    door_t = spec["door_thick"]
    standoff = spec["door_standoff"]
    gap = spec["reveal_gap"]
    plinth_h = spec["plinth_h"]
    plinth_rec = spec["plinth_recess"]
    ct_t = spec["countertop_thick"]
    ct_ov = spec["countertop_overhang"] if ct_t > 0 else 0.0
    ct_mat = "hardwood" if str(spec.get("countertop_material", "stone")).lower() == "hardwood" else "stone"
    shelf_t = spec["shelf_thick"]
    shelf_sb = spec["shelf_setback"]
    scribe_w = spec["scribe_w"]
    batten = min(spec["framing_batten"], max(24.0, plinth_h - 4.0) if plinth_h > 30.0 else 44.0)

    # Finished floor line (FFL) & rear wall datum line
    floor_right = depth_mm + ct_ov + (760.0 if (typology == "banquette" and spec.get("include_table")) else 180.0)
    _add_line(prims, -100.0, 0.0, floor_right, 0.0, "datum", "ffl_datum")
    _add_line(prims, 0.0, -40.0, 0.0, height_mm + 120.0, "datum", "rear_wall_datum")

    # ---- Banquette Vertical Section (Matches Image 4) ----
    if typology == "banquette":
        seat_h = min(height_mm - 200.0, float(spec["seat_height"]))
        cush_t = float(spec["cushion_thick"])
        clad_t = t
        seat_sub_y = seat_h - cush_t - t
        front_x = depth_mm
        kick_x = front_x - plinth_rec
        back_ledge_d = 120.0

        # Plinth kick plate & structural X-battens
        if plinth_h > 0:
            _add_rect(prims, kick_x - clad_t, 0.0, kick_x, plinth_h, "hardwood", "plinth_kick")
            _add_timber_batten(prims, kick_x - clad_t - batten, 0.0, kick_x - clad_t, min(plinth_h, batten), "plinth_batten_front")
            _add_timber_batten(prims, 0.0, 0.0, batten, min(plinth_h, batten), "plinth_batten_rear")
        # Carcass bottom rail & front timber cladding
        _add_rect(prims, 0.0, plinth_h, front_x - clad_t, plinth_h + t, "mpx_h", "carcass_bottom")
        _add_rect(prims, front_x - clad_t, plinth_h, front_x, seat_h - cush_t, "hardwood", "front_cladding")
        # Structural timber framing battens under seat (X-marks)
        _add_timber_batten(prims, front_x - clad_t - batten, seat_sub_y - batten, front_x - clad_t, seat_sub_y, "seat_rail_front")
        _add_timber_batten(prims, back_ledge_d, seat_sub_y - batten, back_ledge_d + batten, seat_sub_y, "seat_rail_rear")
        _add_timber_batten(prims, 0.0, height_mm - clad_t - batten, batten, height_mm - clad_t, "top_rail")
        # Seat substrate board
        _add_rect(prims, back_ledge_d, seat_sub_y, front_x - clad_t, seat_h - cush_t, "mpx_h", "seat_substrate")
        # Backrest framing & angled backrest board (98° ergonomic slope)
        ang_rad = math.radians(max(90.0, min(108.0, float(spec["backrest_angle_deg"]))) - 90.0)
        dx_slope = (height_mm - clad_t - (seat_h - cush_t)) * math.tan(ang_rad)
        back_top_x = back_ledge_d
        back_bot_x = min(front_x - 280.0, back_ledge_d + dx_slope)
        _add_poly(
            prims,
            [
                (back_bot_x, seat_h - cush_t),
                (back_bot_x + clad_t, seat_h - cush_t),
                (back_top_x + clad_t, height_mm - clad_t),
                (back_top_x, height_mm - clad_t),
            ],
            "mpx_v",
            "angled_backrest_board",
        )
        # Top capping ledge
        _add_rect(prims, 0.0, height_mm - clad_t, back_top_x + clad_t, height_mm, "hardwood", "top_capping")
        # 50 mm Upholstered Seat Cushion (true rounded rectangle!)
        _add_rrect(prims, back_bot_x + clad_t, seat_h - cush_t, front_x, seat_h, 12.0, "foam", "seat_cushion")
        # 50 mm Upholstered Backrest Cushion (true rounded rectangle!)
        _add_rrect(prims, back_top_x + clad_t + 4.0, seat_h + 15.0, back_top_x + clad_t + 4.0 + cush_t, height_mm - 90.0, 12.0, "foam", "back_cushion")

        callouts.extend([
            (back_top_x + clad_t, height_mm - clad_t * 0.5, "%.0f mm TIMBER CLADDING & CAPPING" % clad_t),
            (back_top_x + clad_t + cush_t, height_mm - 180.0, "%.0f mm UPHOLSTERED BACK CUSHION" % cush_t),
            (front_x - 40.0, seat_h - cush_t * 0.5, "%.0f mm HIGH-DENSITY FOAM SEAT CUSHION" % cush_t),
            (front_x - clad_t - batten * 0.5, seat_sub_y - batten * 0.5, "STRUCTURAL TIMBER FRAMING (X-BATTENS)"),
            (kick_x, plinth_h * 0.5, "%.0f mm RECESSED TOE-KICK (%.0f mm SETBACK)" % (plinth_h, plinth_rec)),
        ])

        # Optional cantilevered steel table rail & compact laminate tabletop (Image 4!)
        if spec.get("include_table"):
            tbl_h = 740.0
            tbl_t = 25.0
            tbl_w = 700.0
            tbl_gap = 120.0
            tx1 = front_x + tbl_gap
            tx2 = tx1 + tbl_w
            leg_x = (tx1 + tx2) * 0.5
            rail_y = seat_sub_y - 20.0
            _add_rect(prims, tx1, tbl_h - tbl_t, tx2, tbl_h, "stone", "banquette_tabletop")
            _add_rect(prims, front_x, rail_y - 20.0, leg_x + 20.0, rail_y + 20.0, "steel", "table_support_rail_h")
            _add_rect(prims, leg_x - 20.0, rail_y - 20.0, leg_x + 20.0, tbl_h - tbl_t, "steel", "table_support_rail_v")
            callouts.insert(1, (tx2, tbl_h - tbl_t * 0.5, "%.0f mm COMPACT LAMINATE TABLETOP" % tbl_t))
            callouts.insert(2, (leg_x + 20.0, (rail_y + tbl_h) * 0.5, "40 mm STEEL CANTILEVER SUPPORT RAIL"))

        if spec["include_dims"]:
            _add_dim(dims, 0.0, 0.0, 0.0, plinth_h, -110.0, "v", "dim_plinth_h")
            _add_dim(dims, 0.0, plinth_h, 0.0, seat_h - cush_t, -110.0, "v", "dim_carcass_h")
            _add_dim(dims, 0.0, seat_h - cush_t, 0.0, seat_h, -110.0, "v", "dim_cush_h")
            _add_dim(dims, 0.0, seat_h, 0.0, height_mm, -110.0, "v", "dim_back_h")
            _add_dim(dims, 0.0, 0.0, 0.0, height_mm, -210.0, "v", "dim_total_h")
            _add_dim(dims, 0.0, 0.0, kick_x, 0.0, -110.0, "h", "dim_plinth_d")
            _add_dim(dims, kick_x, 0.0, front_x, 0.0, -110.0, "h", "dim_recess_d")
            _add_dim(dims, 0.0, 0.0, front_x, 0.0, -210.0, "h", "dim_total_d")
    else:
        # ---- Cabinetry / Shelving Credenza / Tall Wardrobe / Reception Desk ----
        has_front_door = typology != "reception_desk"
        if has_front_door and spec["door_overlay"] == "overlay":
            x_door_front = depth_mm
            x_door_back = depth_mm - door_t
            x_carcass_front = x_door_back - standoff
        else:
            x_door_front = depth_mm
            x_door_back = depth_mm - door_t
            x_carcass_front = depth_mm

        x_back_rear = back_rec
        x_back_front = back_rec + back_t

        # 1. Recessed Plinth with Structural Timber Framing Battens ('X'-marks, Image 2!)
        if plinth_h > 0:
            kick_x = depth_mm - plinth_rec
            _add_rect(prims, kick_x - t, 0.0, kick_x, plinth_h, "mpx_v", "plinth_kick_plate")
            bh = min(batten, plinth_h)
            _add_timber_batten(prims, kick_x - t - batten, 0.0, kick_x - t, bh, "plinth_batten_front")
            _add_timber_batten(prims, x_back_rear, 0.0, x_back_rear + batten, bh, "plinth_batten_rear")
            mid_bx = (x_back_rear + kick_x - t) * 0.5 - batten * 0.5
            if mid_bx > x_back_rear + batten + 20.0 and (mid_bx + batten) < (kick_x - t - batten - 20.0):
                _add_timber_batten(prims, mid_bx, 0.0, mid_bx + batten, bh, "plinth_batten_mid")
            callouts.append((kick_x, plinth_h * 0.5, "%.0f mm RECESSED PLINTH W/ TIMBER FRAMING" % plinth_h))

        # 2. Reception Desk Section
        if typology == "reception_desk":
            desk_h = min(height_mm - 180.0, float(spec["desk_height"]))
            tx_d = min(depth_mm * 0.48, float(spec["transaction_depth"]))
            # Front visitor-facing vertical cladding apron + structural X-battens
            _add_rect(prims, depth_mm - t, plinth_h, depth_mm, height_mm - ct_t, "hardwood", "front_apron")
            _add_timber_batten(prims, depth_mm - t - batten, plinth_h, depth_mm - t, plinth_h + batten, "apron_batten_bot")
            _add_timber_batten(prims, depth_mm - t - batten, height_mm - ct_t - batten, depth_mm - t, height_mm - ct_t, "apron_batten_top")
            # Raised transaction counter top
            _add_rect(prims, depth_mm - tx_d, height_mm - ct_t, depth_mm + ct_ov, height_mm, ct_mat, "transaction_top")
            # Inner vertical modesty wall behind transaction ledge
            _add_rect(prims, depth_mm - tx_d, plinth_h, depth_mm - tx_d + t, height_mm - ct_t, "mpx_v", "inner_modesty")
            # Staff worktop at desk_h (extending toward staff side x=0)
            _add_rect(prims, 0.0, desk_h - ct_t, depth_mm - tx_d, desk_h, "mpx_h", "staff_worktop")
            # End gable outline beyond
            _add_line(prims, 0.0, plinth_h, 0.0, desk_h - ct_t, "beyond", "gable_beyond")
            callouts.extend([
                (depth_mm + ct_ov, height_mm - ct_t * 0.5, "%.0f mm TRANSACTION TOP (+%.0f mm OVERHANG)" % (ct_t, ct_ov)),
                (depth_mm, (plinth_h + height_mm) * 0.5, "%.0f mm CLADDED FRONT APRON" % t),
                (depth_mm - tx_d - 80.0, desk_h - ct_t * 0.5, "%.0f mm STAFF WORKTOP (+%.0f mm)" % (ct_t, desk_h)),
            ])
            if spec["include_dims"]:
                _add_dim(dims, 0.0, 0.0, 0.0, plinth_h, -110.0, "v", "dim_plinth_h")
                _add_dim(dims, 0.0, plinth_h, 0.0, desk_h, -110.0, "v", "dim_desk_h")
                _add_dim(dims, 0.0, desk_h, 0.0, height_mm, -110.0, "v", "dim_shroud_h")
                _add_dim(dims, 0.0, 0.0, 0.0, height_mm, -210.0, "v", "dim_total_h")
                _add_dim(dims, 0.0, 0.0, depth_mm, 0.0, -140.0, "h", "dim_total_d")
        else:
            # Determine base carcass top height
            if typology == "base_cabinet":
                base_top_y = height_mm - ct_t
            elif typology == "shelving_credenza":
                base_top_y = min(height_mm - 500.0, float(spec["base_height"])) - ct_t
            else:  # tall_cabinet
                base_top_y = height_mm - scribe_w

            # 3. Base / Main Carcass Panels (discrete butt-jointed horizontal & vertical boards!)
            _add_rect(prims, x_back_rear, plinth_h, x_carcass_front, plinth_h + t, "mpx_h", "carcass_bottom")
            _add_rect(prims, x_back_rear, plinth_h + t, x_back_front, base_top_y - t, "mpx_v", "carcass_back")
            _add_rect(prims, x_back_rear, base_top_y - t, x_carcass_front, base_top_y, "mpx_h", "carcass_top")
            # Side gable edge beyond cut plane
            _add_line(prims, x_carcass_front, plinth_h + t, x_carcass_front, base_top_y - t, "beyond", "gable_edge_beyond")

            # 4. Countertop / Worktop (distinct material class + front overhang!)
            if ct_t > 0 and typology in ("base_cabinet", "shelving_credenza"):
                ct_y1 = base_top_y
                ct_y2 = base_top_y + ct_t
                _add_rect(prims, 0.0, ct_y1, depth_mm + ct_ov, ct_y2, ct_mat, "countertop")
                if spec.get("upstand_h", 0.0) > 0:
                    _add_rect(prims, 0.0, ct_y2, 20.0, ct_y2 + float(spec["upstand_h"]), ct_mat, "upstand")
                callouts.append((depth_mm + ct_ov, ct_y1 + ct_t * 0.5, "%.0f mm WORKTOP (+%.0f mm OVERHANG)" % (ct_t, ct_ov)))

            # 5. Front Door or Drawer Stack (with exact reveals & internal shelves/boxes!)
            first_bay = bays_layout["bays"][0] if bays_layout["bays"] else {"type": "door", "drawer_count": 3, "shelves": 1}
            door_y1 = plinth_h + gap
            door_y2 = base_top_y - gap
            if first_bay["type"] == "drawers" and typology != "tall_cabinet":
                n_drw = first_bay["drawer_count"]
                span_y = door_y2 - door_y1
                drw_h = (span_y - (n_drw - 1) * gap) / float(n_drw)
                for di in range(n_drw):
                    dy1 = door_y1 + di * (drw_h + gap)
                    dy2 = dy1 + drw_h
                    _add_rect(prims, x_door_back, dy1, x_door_front, dy2, "mpx_v", "drawer_front_%d" % (di + 1))
                    # Internal drawer box (bottom, back, front sub-face) recessed inside carcass
                    box_x1 = max(x_back_front + 35.0, x_carcass_front - 450.0)
                    box_x2 = x_carcass_front - 6.0
                    box_y1 = dy1 + 14.0
                    box_y2 = dy2 - 24.0
                    if box_y2 > box_y1 + 25.0 and box_x2 > box_x1 + 40.0:
                        _add_rect(prims, box_x1, box_y1, box_x2, box_y1 + 12.0, "mpx_h", "drawer_box_bot")
                        _add_rect(prims, box_x1, box_y1 + 12.0, box_x1 + 16.0, box_y2, "mpx_v", "drawer_box_back")
                        _add_rect(prims, box_x2 - 16.0, box_y1 + 12.0, box_x2, box_y2, "mpx_v", "drawer_box_front")
                        _add_line(prims, box_x1, box_y1 - 4.0, box_x2, box_y1 - 4.0, "dashed", "drawer_runner")
                callouts.append((x_door_front, (door_y1 + door_y2) * 0.5, "%d DRAWER FRONTS (%.0f mm, %.0f mm REVEAL)" % (n_drw, door_t, gap)))
            else:
                # Door front leaf + concealed hinges + handle pull
                _add_rect(prims, x_door_back, door_y1, x_door_front, door_y2, "mpx_v", "door_front")
                # Concealed hinge hardware graphics at top & bottom (like Image 2 Detail 003/004!)
                for hy in (door_y1 + 95.0, door_y2 - 95.0):
                    if door_y1 + 40.0 < hy < door_y2 - 40.0:
                        _add_rect(prims, x_carcass_front - 48.0, hy - 8.0, x_door_back, hy + 8.0, "steel", "concealed_hinge")
                # Pull handle near top
                handle_y = door_y2 - 35.0
                _add_rect(prims, x_door_front, handle_y - 4.0, x_door_front + 22.0, handle_y + 4.0, "steel", "door_handle")
                callouts.append((x_door_front, (door_y1 + door_y2) * 0.5, "%.0f mm DOOR FRONT (%.0f mm REVEAL)" % (door_t, gap)))

                # Internal adjustable shelves inside base/tall carcass (set back from front!)
                n_sh = 1 if typology in ("base_cabinet", "shelving_credenza") else int(spec.get("upper_shelves", 5))
                if n_sh > 0:
                    sh_span = (base_top_y - t) - (plinth_h + t)
                    for si in range(1, n_sh + 1):
                        sy = plinth_h + t + sh_span * (float(si) / float(n_sh + 1)) - shelf_t * 0.5
                        _add_rect(prims, x_back_front, sy, x_carcass_front - shelf_sb, sy + shelf_t, "mpx_h", "shelf_%d" % si)

            # 6. Upper Open Shelving Zone (for shelving_credenza — matches Images 2 & 3!)
            if typology == "shelving_credenza":
                up_d = min(depth_mm, float(spec["upper_depth"]))
                up_y1 = base_top_y + ct_t
                up_y2 = height_mm - scribe_w
                # Upper back panel & top carcass panel
                _add_rect(prims, x_back_rear, up_y1, x_back_front, up_y2 - t, "mpx_v", "upper_back_panel")
                _add_rect(prims, x_back_rear, up_y2 - t, up_d, up_y2, "mpx_h", "upper_top_panel")
                # Upper side gable projection edge beyond
                _add_line(prims, up_d, up_y1, up_d, up_y2 - t, "beyond", "upper_gable_beyond")
                # Adjustable upper timber shelves (set back by shelf_setback from front!)
                n_up = max(1, int(spec.get("upper_shelves", 4)))
                up_clear = (up_y2 - t) - up_y1
                for si in range(1, n_up + 1):
                    sy = up_y1 + up_clear * (float(si) / float(n_up + 1)) - shelf_t * 0.5
                    _add_rect(prims, x_back_front, sy, up_d - shelf_sb, sy + shelf_t, "mpx_h", "upper_shelf_%d" % si)
                    # Shelf pin tick
                    _add_circle(prims, up_d - shelf_sb - 25.0, sy - 3.0, 2.5, "steel", "shelf_pin")
                # Recessed LED aluminium channel under top board (Image 2 Detail 001!)
                if spec.get("led_channel"):
                    led_x = up_d - 38.0
                    _add_rect(prims, led_x, up_y2 - t, led_x + 14.0, up_y2 - t + 10.0, "steel", "led_channel")
                    callouts.append((led_x + 14.0, up_y2 - t + 5.0, "RECESSED LED CHANNEL (14x10 mm)"))
                callouts.append((up_d - shelf_sb, up_y1 + up_clear * 0.55, "%.0f mm ADJUSTABLE SHELF (%.0f mm SETBACK)" % (shelf_t, shelf_sb)))
                callouts.append((x_back_front, up_y1 + up_clear * 0.3, "%.0f mm BACK PANEL (%.0f mm WALL VOID)" % (back_t, back_rec)))

            # 7. Ceiling / Top Scribe Filler Strip (for full-height tall / shelving_credenza — Image 2!)
            if scribe_w > 0 and typology in ("tall_cabinet", "shelving_credenza"):
                top_front_x = min(depth_mm, float(spec["upper_depth"])) if typology == "shelving_credenza" else x_carcass_front
                _add_rect(prims, top_front_x - t, height_mm - scribe_w, top_front_x, height_mm, "hardwood", "ceiling_scribe")
                _add_line(prims, -80.0, height_mm, top_front_x + 140.0, height_mm, "datum", "ceiling_datum")
                callouts.append((top_front_x, height_mm - scribe_w * 0.5, "%.0f mm CEILING SCRIBE FILLER" % scribe_w))

            # 8. Vertical & Horizontal Dimension Chains
            if spec["include_dims"]:
                _add_dim(dims, 0.0, 0.0, 0.0, plinth_h, -110.0, "v", "dim_plinth_h")
                if typology == "shelving_credenza":
                    _add_dim(dims, 0.0, plinth_h, 0.0, base_top_y + ct_t, -110.0, "v", "dim_base_h")
                    _add_dim(dims, 0.0, base_top_y + ct_t, 0.0, height_mm - scribe_w, -110.0, "v", "dim_upper_h")
                    if scribe_w > 0:
                        _add_dim(dims, 0.0, height_mm - scribe_w, 0.0, height_mm, -110.0, "v", "dim_scribe_h")
                    _add_dim(dims, 0.0, height_mm, min(depth_mm, float(spec["upper_depth"])), height_mm, 95.0, "h", "dim_upper_d")
                else:
                    _add_dim(dims, 0.0, plinth_h, 0.0, base_top_y, -110.0, "v", "dim_carcass_h")
                    if ct_t > 0:
                        _add_dim(dims, 0.0, base_top_y, 0.0, base_top_y + ct_t, -110.0, "v", "dim_ct_h")
                _add_dim(dims, 0.0, 0.0, 0.0, height_mm, -210.0, "v", "dim_total_h")

                # Bottom depth breakdown
                if plinth_h > 0 and plinth_rec > 0:
                    _add_dim(dims, 0.0, 0.0, depth_mm - plinth_rec, 0.0, -110.0, "h", "dim_plinth_d")
                    _add_dim(dims, depth_mm - plinth_rec, 0.0, depth_mm, 0.0, -110.0, "h", "dim_plinth_rec")
                if ct_ov > 0:
                    _add_dim(dims, depth_mm, 0.0, depth_mm + ct_ov, 0.0, -110.0, "h", "dim_overhang")
                _add_dim(dims, 0.0, 0.0, depth_mm, 0.0, -210.0, "h", "dim_total_d")

    # 9. Non-overlapping Right-Side Leader Callouts (sorted top-to-bottom like Image 2 & 4!)
    callout_x = floor_right + 90.0
    if spec["include_callouts"] and callouts:
        callouts_sorted = sorted(callouts, key=lambda c: c[1], reverse=True)
        min_gap_y = max(70.0, height_mm * 0.045)
        last_y = height_mm + 200.0
        for tx, ty, lbl in callouts_sorted:
            ly = min(ty, last_y - min_gap_y)
            last_y = ly
            elbow_x = callout_x - 35.0
            _add_line(prims, elbow_x, ly, tx, ty, "callout", "callout_leader", arrow_end=True)
            _add_line(prims, elbow_x, ly, callout_x, ly, "callout", "callout_tail")
            _add_text(prims, callout_x + 12.0, ly, lbl, 7.0, "left", "callout_text")

    _add_text(
        prims,
        0.0,
        -300.0,
        "SECTION A-A · %.0f (D) x %.0f (H) mm" % (depth_mm, height_mm),
        8.5,
        "left",
        "view_title",
        True,
    )

    return {
        "view": "vertical_section",
        "bbox_mm": [-260.0, -350.0, callout_x + 560.0, height_mm + 160.0],
        "primitives": prims,
        "dimensions": dims,
        "panel_count": sum(1 for p in prims if p["k"] in ("rect", "poly", "rrect") and p["mat"] not in ("beyond", "dashed")),
        "batten_count": sum(1 for p in prims if p["role"].endswith("_batten") or "batten_" in p["role"]),
    }


# ---------------------------------------------------------------------------
# View 3: Orthographic Front Elevation (Doors, Reveals, Swing Triangles, Shelves)
# ---------------------------------------------------------------------------
def build_front_elevation_geometry(width_mm, depth_mm, height_mm, typology, bays_layout, spec):
    """Build accurate orthographic Front Elevation (x in [0, W], y in [0, H])."""
    prims = []
    dims = []
    t = spec["board_thick"]
    gap = spec["reveal_gap"]
    plinth_h = spec["plinth_h"]
    ct_t = spec["countertop_thick"]
    scribe_w = spec["scribe_w"]
    shelf_t = spec["shelf_thick"]

    # Floor datum
    _add_line(prims, -100.0, 0.0, width_mm + 100.0, 0.0, "datum", "ffl_datum")

    # Plinth band
    if plinth_h > 0:
        _add_rect(prims, 0.0, 0.0, width_mm, plinth_h, "beyond", "plinth_elev")

    if typology == "banquette":
        seat_h = min(height_mm - 200.0, float(spec["seat_height"]))
        cush_t = float(spec["cushion_thick"])
        _add_rect(prims, 0.0, plinth_h, width_mm, seat_h - cush_t, "beyond", "front_apron_elev")
        _add_rrect(prims, 0.0, seat_h - cush_t, width_mm, seat_h, 10.0, "foam", "seat_cushion_elev")
        _add_rect(prims, 0.0, seat_h, width_mm, height_mm, "beyond", "backrest_elev")
        # Vertical slatted timber rhythm above back cushion
        slat_pitch = 45.0
        sx = slat_pitch
        while sx < width_mm - 10.0:
            _add_line(prims, sx, seat_h, sx, height_mm - t, "beyond", "slat_line")
            sx += slat_pitch
        _add_rrect(prims, t, seat_h + 15.0, width_mm - t, height_mm - 90.0, 10.0, "foam", "back_cushion_elev")
    else:
        # Outer elevation outline & countertop slab edge
        base_top_y = (
            height_mm - ct_t if typology == "base_cabinet"
            else (min(height_mm - 500.0, float(spec["base_height"])) - ct_t if typology == "shelving_credenza"
                  else height_mm - scribe_w)
        )
        if ct_t > 0 and typology in ("base_cabinet", "shelving_credenza", "reception_desk"):
            ct_y = height_mm - ct_t if typology == "reception_desk" else base_top_y
            _add_rect(prims, 0.0, ct_y, width_mm, ct_y + ct_t, "beyond", "countertop_elev")

        if typology == "reception_desk":
            _add_rect(prims, 0.0, plinth_h, width_mm, height_mm - ct_t, "beyond", "reception_apron_elev")
            for div in bays_layout["dividers"]:
                _add_line(prims, (div["x1"] + div["x2"]) * 0.5, plinth_h, (div["x1"] + div["x2"]) * 0.5, height_mm - ct_t, "beyond", "panel_seam")
        else:
            # Outer gable / pilaster elevation strips
            le = bays_layout["left_end"]
            re_ = bays_layout["right_end"]
            if le["hollow"]:
                _add_rect(prims, le["x1"], plinth_h, le["x2"], height_mm, "beyond", "left_pilaster_elev")
            if re_["hollow"]:
                _add_rect(prims, re_["x1"], plinth_h, re_["x2"], height_mm, "beyond", "right_pilaster_elev")

            n_bays = len(bays_layout["bays"])
            door_y1 = plinth_h + gap
            door_y2 = base_top_y - gap

            for i, bay in enumerate(bays_layout["bays"]):
                bx1, bx2 = bay["x1"], bay["x2"]
                if spec["door_overlay"] == "overlay":
                    lx1 = (le["x2"] + gap) if (i == 0 and le["hollow"]) else (0.0 if i == 0 else bx1 - t * 0.5 + gap * 0.5)
                    lx2 = (re_["x1"] - gap) if (i == n_bays - 1 and re_["hollow"]) else (width_mm if i == n_bays - 1 else bx2 + t * 0.5 - gap * 0.5)
                else:
                    lx1 = bx1 + gap
                    lx2 = bx2 - gap

                btype = bay["type"]
                if btype in ("door", "double_door"):
                    leaves = []
                    if bay["doors"] >= 2 and (lx2 - lx1) > 200.0:
                        mid = (lx1 + lx2) * 0.5
                        leaves.append((lx1, mid - gap * 0.5, "left"))
                        leaves.append((mid + gap * 0.5, lx2, "right"))
                    else:
                        leaves.append((lx1, lx2, bay["hinge"]))
                    for dx1, dx2, hinge in leaves:
                        _add_rect(prims, dx1, door_y1, dx2, door_y2, "beyond", "door_elev")
                        # Dashed hinge-swing triangle (apex points to hinge side, Image 5!)
                        if spec["include_swings"]:
                            ym = (door_y1 + door_y2) * 0.5
                            if hinge == "left":
                                _add_line(prims, dx2, door_y1, dx1, ym, "dashed", "swing_tri")
                                _add_line(prims, dx2, door_y2, dx1, ym, "dashed", "swing_tri")
                                hx = dx2 - 35.0
                            else:
                                _add_line(prims, dx1, door_y1, dx2, ym, "dashed", "swing_tri")
                                _add_line(prims, dx1, door_y2, dx2, ym, "dashed", "swing_tri")
                                hx = dx1 + 35.0
                            hy = min(door_y2 - 45.0, max(door_y1 + 45.0, 1050.0 if typology == "tall_cabinet" else door_y2 - 45.0))
                            _add_circle(prims, hx, hy, 9.0, "beyond", "door_knob")

                elif btype == "drawers":
                    n_drw = bay["drawer_count"]
                    span_y = door_y2 - door_y1
                    dh = (span_y - (n_drw - 1) * gap) / float(n_drw)
                    for di in range(n_drw):
                        dy1 = door_y1 + di * (dh + gap)
                        dy2 = dy1 + dh
                        _add_rect(prims, lx1, dy1, lx2, dy2, "beyond", "drawer_elev")
                        _add_circle(prims, (lx1 + lx2) * 0.5, (dy1 + dy2) * 0.5, 9.0, "beyond", "drawer_knob")

                # Upper open shelving bays (for shelving_credenza — Images 2, 3, 6!)
                if typology == "shelving_credenza":
                    up_y1 = base_top_y + ct_t
                    up_y2 = height_mm - scribe_w
                    _add_rect(prims, bx1, up_y1, bx2, up_y2 - t, "beyond", "upper_bay_opening")
                    n_up = max(1, int(bay.get("shelves", spec.get("upper_shelves", 4))))
                    up_clear = (up_y2 - t) - up_y1
                    for si in range(1, n_up + 1):
                        sy = up_y1 + up_clear * (float(si) / float(n_up + 1)) - shelf_t * 0.5
                        _add_rect(prims, bx1, sy, bx2, sy + shelf_t, "beyond", "upper_shelf_elev")

            # Upper outer frame + ceiling scribe band
            if typology == "shelving_credenza":
                up_y1 = base_top_y + ct_t
                _add_rect(prims, 0.0, up_y1, width_mm, height_mm - scribe_w, "beyond", "upper_frame_elev")
            if scribe_w > 0 and typology in ("tall_cabinet", "shelving_credenza"):
                _add_rect(prims, 0.0, height_mm - scribe_w, width_mm, height_mm, "beyond", "scribe_elev")

    if spec["include_dims"]:
        for idx, bay in enumerate(bays_layout["bays"]):
            _add_dim(dims, bay["x1"], height_mm, bay["x2"], height_mm, 110.0, "h", "dim_elev_bay_%d" % (idx + 1))
        _add_dim(dims, 0.0, height_mm, width_mm, height_mm, 210.0, "h", "dim_elev_overall_w")
        _add_dim(dims, 0.0, 0.0, 0.0, height_mm, -150.0, "v", "dim_elev_overall_h")

    _add_text(
        prims,
        0.0,
        -120.0,
        "FRONT ELEVATION · %.0f (W) x %.0f (H) mm" % (width_mm, height_mm),
        8.5,
        "left",
        "view_title",
        True,
    )

    return {
        "view": "front_elevation",
        "bbox_mm": [-220.0, -180.0, width_mm + 120.0, height_mm + 260.0],
        "primitives": prims,
        "dimensions": dims,
        "panel_count": sum(1 for p in prims if p["k"] in ("rect", "rrect")),
    }


# ---------------------------------------------------------------------------
# Vectorworks Emitter (converts local mm -> doc units, creates native objects)
# ---------------------------------------------------------------------------
def _find_dashed_line_type():
    """Return a dashed/hidden line type name if one exists in the active drawing, else None."""
    for cand in ("ISO-02 Dashed", "Dash Style-2", "Hidden", "Dashed", "ISO-07 Dotted"):
        try:
            idx = int(vs.Name2Index(cand) or 0)
            if idx > 0:
                return cand
        except Exception:
            pass
    return None


def _emit_view_to_vw(view_data, ox_doc, oy_doc, units, spec, group_name):
    """Emit all primitives & dimensions of one view into the active Vectorworks layer inside a named Group."""
    existing_classes = set()
    try:
        existing_classes = set(_class_list())
    except Exception:
        pass
    dashed_lt = _find_dashed_line_type()
    hatch_cut = spec.get("hatch_cut")
    by_class_if_exists = bool(spec.get("by_class_if_exists", True))
    use_native_dims = bool(spec.get("use_native_dims", True))

    def _x(mm_val):
        return ox_doc + mm_to_doc(mm_val, units)

    def _y(mm_val):
        return oy_doc + mm_to_doc(mm_val, units)

    def _d(mm_val):
        return mm_to_doc(mm_val, units)

    def _style_for(mat, arrow_end=False):
        st = MATERIAL_STYLES.get(mat, MATERIAL_STYLES["beyond"])
        cls = st["class"]
        dec = {"class": cls, "line_weight_mm": st["lw_mm"], "pen_rgb": st["pen_rgb"]}
        is_cut = mat in ("mpx_h", "mpx_v", "hardwood", "stone", "steel", "glass")
        if by_class_if_exists and cls in existing_classes and is_cut:
            # Inherit studio D/DOCK hatch & graphic style from the existing 06 DETAILS-* class!
            dec = {"class": cls, "by_class": True}
            if hatch_cut:
                dec["hatch"] = hatch_cut
        else:
            if st.get("no_fill"):
                dec["no_fill"] = True
            elif st.get("fill_rgb"):
                dec["fill_rgb"] = st["fill_rgb"]
            if is_cut and hatch_cut:
                dec["hatch"] = hatch_cut
        if st.get("dashed"):
            if dashed_lt:
                dec["line_type"] = dashed_lt
            else:
                dec["line_style_index"] = -2
        if arrow_end:
            dec["end_marker"] = True
            dec["marker_size_mm"] = 1.8
        return dec

    created = 0
    dim_created = 0
    warns = []

    has_group = hasattr(vs, "BeginGroup") and hasattr(vs, "EndGroup")
    if has_group:
        vs.BeginGroup()
    try:
        for p in view_data.get("primitives", []):
            k = p["k"]
            h = None
            if k == "rect":
                vs.Rect((_x(p["x1"]), _y(p["y2"])), (_x(p["x2"]), _y(p["y1"])))
                h = vs.LNewObj()
                if h:
                    _decorate(h, _style_for(p["mat"]), warns)
                    created += 1
            elif k == "rrect":
                xd = _d(2.0 * p["rx"])
                if hasattr(vs, "RRect"):
                    vs.RRect((_x(p["x1"]), _y(p["y2"])), (_x(p["x2"]), _y(p["y1"])), (xd, xd))
                else:
                    vs.Rect((_x(p["x1"]), _y(p["y2"])), (_x(p["x2"]), _y(p["y1"])))
                h = vs.LNewObj()
                if h:
                    _decorate(h, _style_for(p["mat"]), warns)
                    created += 1
            elif k == "line":
                vs.MoveTo((_x(p["x1"]), _y(p["y1"])))
                vs.LineTo((_x(p["x2"]), _y(p["y2"])))
                h = vs.LNewObj()
                if h:
                    _decorate(h, _style_for(p["mat"], arrow_end=p.get("arrow_end", False)), warns)
                    created += 1
            elif k == "circle":
                cx, cy, r = p["cx"], p["cy"], p["r"]
                vs.Oval((_x(cx - r), _y(cy + r)), (_x(cx + r), _y(cy - r)))
                h = vs.LNewObj()
                if h:
                    _decorate(h, _style_for(p["mat"]), warns)
                    created += 1
            elif k == "poly":
                pts = [(_x(px), _y(py)) for px, py in p["pts"]]
                if hasattr(vs, "BeginPoly") and hasattr(vs, "EndPoly"):
                    vs.BeginPoly()
                    for pt in pts:
                        vs.AddPoint(pt)
                    if p.get("closed", True) and pts:
                        vs.AddPoint(pts[0])
                    vs.EndPoly()
                else:
                    for idx in range(len(pts)):
                        a = pts[idx]
                        b = pts[(idx + 1) % len(pts)]
                        vs.MoveTo(a)
                        vs.LineTo(b)
                h = vs.LNewObj()
                if h:
                    _decorate(h, _style_for(p["mat"]), warns)
                    created += 1
            elif k == "text":
                vs.TextOrigin((_x(p["x"]), _y(p["y"])))
                vs.CreateText(p["text"])
                h = vs.LNewObj()
                if h:
                    _decorate(h, {"class": CLS_DIMS, "pen_rgb": [0, 0, 0]}, warns)
                    _apply_text_formatting(
                        h,
                        {
                            "size_pt": p.get("size_pt", 7.5),
                            "h_align": p.get("align", "left"),
                            "v_align": "center",
                            "bold": p.get("bold", False),
                        },
                        warns,
                    )
                    created += 1

        # Dimensions
        for d in view_data.get("dimensions", []):
            p1 = (_x(d["x1"]), _y(d["y1"]))
            p2 = (_x(d["x2"]), _y(d["y2"]))
            off = _d(d["offset_mm"])
            dt = 0 if d["orient"] == "h" else 1
            if use_native_dims and hasattr(vs, "LinearDim"):
                try:
                    vs.LinearDim(p1, p2, off, dt, 771, 770, 0.5)
                    dh = vs.LNewObj()
                    if dh:
                        _decorate(dh, {"class": CLS_DIMS}, warns)
                        _apply_dim_formatting(dh, {"size_pt": 7.0}, warns)
                        dim_created += 1
                        continue
                except Exception as exc:
                    warns.append("LinearDim fallback: %s" % exc)
            # Clean fallback CAD dimension line + centered value text
            if d["orient"] == "h":
                yy = p1[1] + off
                vs.MoveTo((p1[0], yy))
                vs.LineTo((p2[0], yy))
                _decorate(vs.LNewObj(), {"class": CLS_DIMS, "line_weight_mm": 0.13, "pen_rgb": [40, 40, 40]}, warns)
                vs.TextOrigin(((p1[0] + p2[0]) * 0.5, yy + _d(18.0)))
                vs.CreateText("%.0f" % d["value_mm"])
                _decorate(vs.LNewObj(), {"class": CLS_DIMS}, warns)
            else:
                xx = p1[0] + off
                vs.MoveTo((xx, p1[1]))
                vs.LineTo((xx, p2[1]))
                _decorate(vs.LNewObj(), {"class": CLS_DIMS, "line_weight_mm": 0.13, "pen_rgb": [40, 40, 40]}, warns)
                vs.TextOrigin((xx - _d(18.0), (p1[1] + p2[1]) * 0.5))
                vs.CreateText("%.0f" % d["value_mm"])
                _decorate(vs.LNewObj(), {"class": CLS_DIMS}, warns)
            dim_created += 1
    finally:
        if has_group:
            vs.EndGroup()

    group_uuid = None
    if has_group:
        gh = vs.LNewObj()
        if gh:
            try:
                vs.SetClass(gh, CLS_BEYOND)
            except Exception:
                pass
            if group_name:
                try:
                    vs.SetName(gh, group_name)
                except Exception:
                    pass
            group_uuid = get_uuid(gh)

    CTX.changed = True
    return {
        "view": view_data["view"],
        "group_name": group_name,
        "group_uuid": group_uuid,
        "objects_created": created,
        "dimensions_created": dim_created,
        "warnings": warns[:10],
    }


# ---------------------------------------------------------------------------
# 3D Millwork Inspection & Real Sub-Component Slicer
# ---------------------------------------------------------------------------
def _obj_bbox3d_mm(h, units):
    """Extract 3D bounding box [x1, y1, z1, x2, y2, z2] in mm for any VW object."""
    x1, y1, x2, y2 = _bbox(h)
    z1, z2 = 0.0, 0.0
    got_z = False

    if hasattr(vs, "GetBBox3D"):
        try:
            b3 = _nums(vs.GetBBox3D(h))
            if len(b3) >= 6:
                z1, z2 = min(b3[2], b3[5]), max(b3[2], b3[5])
                got_z = True
        except Exception:
            pass

    if not got_z:
        try:
            d3 = _nums(vs.Get3DInfo(h))  # (height_Y, width_X, depth_Z)
            if len(d3) >= 3:
                dz = abs(float(d3[2]))
                cz = dz * 0.5
                if hasattr(vs, "Get3DCntr"):
                    try:
                        c3 = _nums(vs.Get3DCntr(h))
                        if len(c3) >= 3:
                            cz = float(c3[2])
                    except Exception:
                        pass
                z1, z2 = cz - dz * 0.5, cz + dz * 0.5
                got_z = True
        except Exception:
            pass

    return [
        round(doc_to_mm(x1, units), 2),
        round(doc_to_mm(y1, units), 2),
        round(doc_to_mm(z1, units), 2),
        round(doc_to_mm(x2, units), 2),
        round(doc_to_mm(y2, units), 2),
        round(doc_to_mm(z2, units), 2),
    ]


def _find_target_3d(p):
    """Locate target 3D object by uuid, name, or active selection."""
    if p.get("uuid"):
        h = get_obj_by_uuid(str(p["uuid"]))
        if not h:
            raise ValueError("object not found for uuid '%s'" % p["uuid"])
        return h
    if p.get("name"):
        h = vs.GetObject(str(p["name"]))
        if not h:
            raise ValueError("object not found for name '%s'" % p["name"])
        return h
    # Fallback: first selected object on active layer (or specified layer)
    if p.get("layer"):
        lh = vs.GetLayerByName(str(p["layer"]))
        h = vs.FInLayer(lh) if lh else None
        while h:
            if vs.Selected(h):
                return h
            h = vs.NextObj(h)
    h = vs.FSActLayer()
    if h:
        return h
    raise ValueError("No 3D millwork object selected; pass uuid, name, or select an object in Vectorworks.")


def _extract_pio_millwork_params(h):
    """Harvest parametric Cabinet/InteriorCAD fields if the handle is a PIO."""
    recs = _records(h)
    out = {}
    for _rname, fields in recs.items():
        if not isinstance(fields, dict):
            continue
        for k, v in fields.items():
            lk = str(k).lower()
            if any(tok in lk for tok in ("width", "depth", "height", "kick", "plinth", "counter", "shelf", "shelves", "drawer", "door", "bay", "finish", "style")):
                if v not in ("", None):
                    out[k] = v
    return out


def _collect_3d_subcomponents(root_h, units, max_parts=250):
    """Recursively collect leaf 3D sub-components inside Groups, Symbols, or PIOs."""
    parts = []
    root_t = _type(root_h)

    def _walk(h, depth):
        if not h or depth > MAX_DEPTH or len(parts) >= max_parts:
            return
        cur = h
        while cur and len(parts) < max_parts:
            t = _type(cur)
            if t == T_GROUP:
                _walk(vs.FInGroup(cur), depth + 1)
            elif t == T_SYMBOL:
                try:
                    sname = vs.GetSymName(cur)
                    sd = vs.GetObject(sname) if sname else None
                    if sd:
                        _walk(vs.FInSymDef(sd), depth + 1)
                except Exception:
                    pass
            else:
                bb = _obj_bbox3d_mm(cur, units)
                wx = round(bb[3] - bb[0], 2)
                wy = round(bb[4] - bb[1], 2)
                wz = round(bb[5] - bb[2], 2)
                if max(wx, wy, wz) > 1.0:
                    cls = ""
                    try:
                        cls = str(vs.GetClass(cur) or "")
                    except Exception:
                        pass
                    parts.append({
                        "uuid": get_uuid(cur),
                        "type": type_name(t),
                        "class": cls,
                        "bbox3d_mm": bb,
                        "size_mm": [wx, wy, wz],
                    })
            cur = vs.NextObj(cur)

    if root_t == T_GROUP:
        _walk(vs.FInGroup(root_h), 1)
    elif root_t == T_SYMBOL:
        try:
            sname = vs.GetSymName(root_h)
            sd = vs.GetObject(sname) if sname else None
            if sd:
                _walk(vs.FInSymDef(sd), 1)
        except Exception:
            pass
    elif root_t == T_PARAMETRIC:
        try:
            _walk(vs.FInGroup(root_h), 1)
        except Exception:
            pass

    return parts


def _infer_typology_from_dims(w_mm, d_mm, h_mm, name_hint=""):
    low = str(name_hint or "").lower()
    if any(k in low for k in ("banquette", "bench", "booth", "sofa", "seating")):
        return "banquette"
    if any(k in low for k in ("reception", "bar", "counter", "balie")):
        return "reception_desk"
    if any(k in low for k in ("bookcase", "shelv", "credenza", "library", "vitrine")):
        return "shelving_credenza"
    if any(k in low for k in ("wardrobe", "tall", "closet", "kast", "locker")):
        return "tall_cabinet"
    if any(k in low for k in ("kitchen", "base", "vanity", "pantry", "keuken")):
        return "base_cabinet"
    if h_mm <= 550.0:
        return "banquette"
    if h_mm <= 1050.0:
        return "base_cabinet"
    if h_mm >= 1700.0 and d_mm <= 650.0:
        return "shelving_credenza"
    return "tall_cabinet"


def _slice_3d_parts(parts, env_bb, cut_plane, cut_pos_mm):
    """Classify collected 3D sub-components into CUT vs. BEYOND at a horizontal (Z) or vertical (X) cut plane."""
    ex1, ey1, ez1, ex2, ey2, ez2 = env_bb
    cut_items = []
    beyond_items = []

    for pt in parts:
        x1, y1, z1, x2, y2, z2 = pt["bbox3d_mm"]
        if cut_plane == "plan":
            # Cut at Z = ez1 + cut_pos_mm; parts strictly below cut plane are BEYOND
            z_cut = ez1 + cut_pos_mm
            if z1 <= z_cut <= z2:
                cut_items.append({
                    "x1": x1 - ex1,
                    "y1": y1 - ey1,
                    "x2": x2 - ex1,
                    "y2": y2 - ey1,
                    "class": pt["class"],
                    "size_mm": pt["size_mm"],
                })
            elif z2 < z_cut:
                beyond_items.append({
                    "x1": x1 - ex1,
                    "y1": y1 - ey1,
                    "x2": x2 - ex1,
                    "y2": y2 - ey1,
                    "class": pt["class"],
                    "size_mm": pt["size_mm"],
                })
        else:
            # Vertical cross-section cut at X = ex1 + cut_pos_mm; maps (Y, Z) -> (local_x, local_y)
            x_cut = ex1 + cut_pos_mm
            if x1 <= x_cut <= x2:
                cut_items.append({
                    "x1": y1 - ey1,
                    "y1": z1 - ez1,
                    "x2": y2 - ey1,
                    "y2": z2 - ez1,
                    "class": pt["class"],
                    "size_mm": pt["size_mm"],
                })
            elif x2 < x_cut:
                beyond_items.append({
                    "x1": y1 - ey1,
                    "y1": z1 - ez1,
                    "x2": y2 - ey1,
                    "y2": z2 - ez1,
                    "class": pt["class"],
                    "size_mm": pt["size_mm"],
                })

    return cut_items, beyond_items


# ---------------------------------------------------------------------------
# Registered vw_runtime Commands
# ---------------------------------------------------------------------------
@command("inspect_millwork_3d", mutating=False)
def cmd_inspect_millwork_3d(p):
    """Inspect a 3D millwork object/group/symbol/PIO and classify its construction & cut-plane slices."""
    units = get_units_info()
    h = _find_target_3d(p)
    t = _type(h)
    bb = _obj_bbox3d_mm(h, units)
    w_mm = round(bb[3] - bb[0], 2)
    d_mm = round(bb[4] - bb[1], 2)
    h_mm = round(bb[5] - bb[2], 2)

    obj_name = ""
    try:
        obj_name = str(vs.GetName(h) or "")
    except Exception:
        pass
    sym_name = ""
    if t == T_SYMBOL:
        try:
            sym_name = str(vs.GetSymName(h) or "")
        except Exception:
            pass
    cls = ""
    try:
        cls = str(vs.GetClass(h) or "")
    except Exception:
        pass

    parts = _collect_3d_subcomponents(h, units)
    pio_params = _extract_pio_millwork_params(h) if t == T_PARAMETRIC else {}

    # Distinguish detailed multi-part 3D assembly vs parametric PIO vs conceptual solid block
    panel_like = [pt for pt in parts if min(pt["size_mm"]) <= 80.0]
    if t == T_PARAMETRIC and pio_params:
        kind = "parametric_pio"
    elif len(parts) >= 3 and len(panel_like) >= 2:
        kind = "detailed_3d"
    else:
        kind = "conceptual_mass"

    typology_guess = _infer_typology_from_dims(w_mm, d_mm, h_mm, "%s %s %s" % (obj_name, sym_name, cls))

    out = {
        "uuid": get_uuid(h),
        "name": obj_name or sym_name,
        "type": type_name(t),
        "class": cls,
        "classification": kind,
        "inferred_typology": typology_guess,
        "bbox3d_mm": bb,
        "width_mm": w_mm,
        "depth_mm": d_mm,
        "height_mm": h_mm,
        "subcomponent_count": len(parts),
        "panel_like_count": len(panel_like),
        "pio_params": pio_params,
        "subcomponents_sample": parts[:30],
    }

    if p.get("cut_z_mm") is not None:
        cz = float(p["cut_z_mm"])
        cut_c, bey_c = _slice_3d_parts(parts, bb, "plan", cz)
        out["plan_slice"] = {"cut_z_mm": cz, "cut_count": len(cut_c), "beyond_count": len(bey_c)}
    if p.get("cut_x_mm") is not None:
        cx = float(p["cut_x_mm"])
        cut_c, bey_c = _slice_3d_parts(parts, bb, "vertical", cx)
        out["vertical_slice"] = {"cut_x_mm": cx, "cut_count": len(cut_c), "beyond_count": len(bey_c)}

    return out


@command("draw_millwork_section")
def cmd_draw_millwork_section(p):
    """Draw accurate, constructible 2D architectural millwork Plan Section, Vertical Section, and/or Front Elevation."""
    typology = str(p.get("typology") or "base_cabinet").strip().lower()
    if typology not in VALID_TYPOLOGIES:
        raise ValueError("invalid typology '%s'; expected one of: %s" % (typology, ", ".join(VALID_TYPOLOGIES)))

    def_w, def_d, def_h = _default_dims_for_typology(typology)
    width_mm = float(p.get("width_mm", def_w))
    depth_mm = float(p.get("depth_mm", def_d))
    height_mm = float(p.get("height_mm", def_h))
    if width_mm < 200.0 or depth_mm < 150.0 or height_mm < 200.0:
        raise ValueError("millwork dimensions too small: width_mm=%.1f, depth_mm=%.1f, height_mm=%.1f" % (width_mm, depth_mm, height_mm))

    spec = _merge_spec(typology, p.get("spec"))
    bays_layout = _resolve_bays(width_mm, typology, p.get("bays"), spec)

    raw_views = p.get("views")
    if not raw_views:
        single = str(p.get("view") or "full_package").strip().lower()
        if single in ("full_package", "all"):
            views = ["plan_section", "front_elevation", "vertical_section"]
        else:
            views = [single]
    elif isinstance(raw_views, str):
        views = ["plan_section", "front_elevation", "vertical_section"] if raw_views in ("full_package", "all") else [raw_views]
    else:
        views = [str(v).strip().lower() for v in raw_views]

    for v in views:
        if v not in VALID_VIEWS:
            raise ValueError("invalid view '%s'; expected plan_section, vertical_section, front_elevation, or full_package" % v)

    cut_z_mm = float(p["cut_z_mm"]) if p.get("cut_z_mm") is not None else None
    dry_run = bool(p.get("dry_run", False))
    layer = p.get("layer")
    if layer:
        guard_layer(str(layer))

    # Build pure mm geometry for every requested view
    built = {}
    if "plan_section" in views:
        built["plan_section"] = build_plan_section_geometry(width_mm, depth_mm, height_mm, typology, bays_layout, spec, cut_z_mm=cut_z_mm)
    if "front_elevation" in views:
        built["front_elevation"] = build_front_elevation_geometry(width_mm, depth_mm, height_mm, typology, bays_layout, spec)
    if "vertical_section" in views:
        built["vertical_section"] = build_vertical_section_geometry(width_mm, depth_mm, height_mm, typology, bays_layout, spec)

    # Orthographic alignment layout in mm offsets relative to origin:
    # - plan_section sits at (0, 0)
    # - front_elevation sits directly ABOVE plan_section at (0, depth_mm + 520)
    # - vertical_section sits to the RIGHT of front_elevation (aligned horizontally in Z!) at (width_mm + 560, elev_y)
    offsets_mm = {}
    gap_y = 540.0
    gap_x = 580.0
    if "plan_section" in built:
        offsets_mm["plan_section"] = (0.0, 0.0)
        elev_y = depth_mm + gap_y
    else:
        elev_y = 0.0

    if "front_elevation" in built:
        offsets_mm["front_elevation"] = (0.0, elev_y)
        sec_x = width_mm + gap_x
        sec_y = elev_y
    elif "plan_section" in built:
        sec_x = width_mm + gap_x
        sec_y = 0.0
    else:
        sec_x = 0.0
        sec_y = 0.0

    if "vertical_section" in built:
        offsets_mm["vertical_section"] = (sec_x, sec_y)

    summary_bays = [
        {
            "index": b["index"] + 1,
            "type": b["type"],
            "clear_width_mm": round(b["clear_w"], 2),
            "doors": b["doors"],
        }
        for b in bays_layout["bays"]
    ]

    if dry_run:
        return {
            "dry_run": True,
            "typology": typology,
            "width_mm": width_mm,
            "depth_mm": depth_mm,
            "height_mm": height_mm,
            "spec": spec,
            "bays": summary_bays,
            "views": {
                v: {
                    "offset_mm": list(offsets_mm[v]),
                    "bbox_mm": built[v]["bbox_mm"],
                    "primitive_count": len(built[v]["primitives"]),
                    "panel_count": built[v]["panel_count"],
                    "dimension_count": len(built[v]["dimensions"]),
                    "primitives": built[v]["primitives"],
                    "dimensions": built[v]["dimensions"],
                }
                for v in views
            },
        }

    # Live emit into Vectorworks
    CTX.goto_layer(layer)
    units = get_units_info()
    ox_doc = float(p.get("origin_x", 0.0))
    oy_doc = float(p.get("origin_y", 0.0))
    name_prefix = str(p.get("name_prefix") or ("MW_%s" % typology))

    emitted = {}
    for v in views:
        dx_mm, dy_mm = offsets_mm[v]
        vx_doc = ox_doc + mm_to_doc(dx_mm, units)
        vy_doc = oy_doc + mm_to_doc(dy_mm, units)
        gname = "%s_%s_%.0fx%.0f" % (name_prefix, v, width_mm, height_mm if v != "plan_section" else depth_mm)
        emitted[v] = _emit_view_to_vw(built[v], vx_doc, vy_doc, units, spec, gname)

    return {
        "dry_run": False,
        "typology": typology,
        "width_mm": width_mm,
        "depth_mm": depth_mm,
        "height_mm": height_mm,
        "bays": summary_bays,
        "views": emitted,
        "total_objects": sum(e["objects_created"] for e in emitted.values()),
        "total_dimensions": sum(e["dimensions_created"] for e in emitted.values()),
    }


@command("section_from_3d")
def cmd_section_from_3d(p):
    """Turn a selected/UUID 3D millwork object into accurate 2D plan & vertical sections.

    - For detailed multi-part 3D assemblies (`mode='auto'` or `'slice_3d'`), slices the actual
      3D sub-components at the cut plane into CUT (`06 DETAILS-*`) vs. BEYOND (`72 MILLWORK-*`)
      geometry with dimension chains — never a fake perimeter offset.
    - For conceptual 3D masses or parametric Cabinet PIOs (`mode='auto'` or `'parametric'`),
      reads exact W x D x H from the 3D object and generates constructible architectural joinery
      inside that exact envelope.
    """
    units = get_units_info()
    target_layer = p.get("target_layer") or p.get("layer")
    if target_layer:
        guard_layer(str(target_layer))

    info = cmd_inspect_millwork_3d({
        "uuid": p.get("uuid"),
        "name": p.get("name"),
        "layer": p.get("source_layer"),
    })
    h = _find_target_3d({
        "uuid": p.get("uuid") or info["uuid"],
        "name": p.get("name"),
        "layer": p.get("source_layer"),
    })

    w_mm = max(200.0, info["width_mm"])
    d_mm = max(150.0, info["depth_mm"])
    h_mm = max(200.0, info["height_mm"])
    mode = str(p.get("mode") or "auto").strip().lower()
    if mode not in ("auto", "slice_3d", "parametric"):
        raise ValueError("invalid mode '%s'; expected 'auto', 'slice_3d', or 'parametric'" % mode)

    # Default placement: neatly to the right of the source 3D object (in doc units)
    env_bb = info["bbox3d_mm"]
    ox_doc = float(p["origin_x"]) if p.get("origin_x") is not None else mm_to_doc(env_bb[3] + 600.0, units)
    oy_doc = float(p["origin_y"]) if p.get("origin_y") is not None else mm_to_doc(env_bb[1], units)

    use_slice = (mode == "slice_3d") or (mode == "auto" and info["classification"] == "detailed_3d")

    if use_slice:
        parts = _collect_3d_subcomponents(h, units)
        if not parts:
            use_slice = False

    if use_slice:
        cut_z_mm = float(p.get("cut_z_mm", min(h_mm * 0.5, 500.0 if h_mm <= 1100.0 else 1200.0)))
        cut_x_mm = float(p.get("cut_x_mm", w_mm * 0.5))
        spec = _merge_spec("base_cabinet", p.get("spec"))
        dry_run = bool(p.get("dry_run", False))

        raw_views = p.get("views") or ["plan_section", "vertical_section"]
        if isinstance(raw_views, str):
            raw_views = ["plan_section", "vertical_section"] if raw_views in ("full_package", "all") else [raw_views]

        views_built = {}
        for v in raw_views:
            if v not in ("plan_section", "vertical_section"):
                continue
            prims = []
            dims = []
            if v == "plan_section":
                cut_items, bey_items = _slice_3d_parts(parts, env_bb, "plan", cut_z_mm)
                span_x, span_y = w_mm, d_mm
                title = "3D PLAN SECTION (CUT +%.0f mm) · %.0f x %.0f mm" % (cut_z_mm, w_mm, d_mm)
            else:
                cut_items, bey_items = _slice_3d_parts(parts, env_bb, "vertical", cut_x_mm)
                span_x, span_y = d_mm, h_mm
                title = "3D VERTICAL SECTION (X=+%.0f mm) · %.0f x %.0f mm" % (cut_x_mm, d_mm, h_mm)

            # Draw BEYOND elements first (so CUT panels always render crisp on top!)
            for it in bey_items:
                _add_rect(prims, it["x1"], it["y1"], it["x2"], it["y2"], "beyond", "3d_beyond_part")
            for it in cut_items:
                pw = abs(it["x2"] - it["x1"])
                ph = abs(it["y2"] - it["y1"])
                mat = "mpx_h" if pw >= ph else "mpx_v"
                cls_low = it["class"].lower()
                if "stone" in cls_low:
                    mat = "stone"
                elif "hardwood" in cls_low or "timber" in cls_low:
                    mat = "hardwood"
                elif "steel" in cls_low or "metal" in cls_low:
                    mat = "steel"
                elif "glass" in cls_low:
                    mat = "glass"
                _add_rect(prims, it["x1"], it["y1"], it["x2"], it["y2"], mat, "3d_cut_part")

            if spec["include_dims"]:
                _add_dim(dims, 0.0, 0.0, span_x, 0.0, -160.0, "h", "dim_overall_x")
                _add_dim(dims, 0.0, 0.0, 0.0, span_y, -160.0, "v", "dim_overall_y")
            _add_text(prims, 0.0, -260.0, title, 8.5, "left", "view_title", True)

            views_built[v] = {
                "view": v,
                "cut_parts": len(cut_items),
                "beyond_parts": len(bey_items),
                "primitives": prims,
                "dimensions": dims,
            }

        if dry_run:
            return {
                "dry_run": True,
                "strategy": "slice_3d",
                "source": info,
                "views": {
                    k: {
                        "cut_parts": vb["cut_parts"],
                        "beyond_parts": vb["beyond_parts"],
                        "primitive_count": len(vb["primitives"]),
                        "dimension_count": len(vb["dimensions"]),
                    }
                    for k, vb in views_built.items()
                },
            }

        CTX.goto_layer(target_layer)
        emitted = {}
        cur_ox = ox_doc
        for v, vb in views_built.items():
            gname = "MW3D_%s_%s" % (info["name"] or "Object", v)
            emitted[v] = _emit_view_to_vw(vb, cur_ox, oy_doc, units, spec, gname)
            emitted[v]["cut_parts"] = vb["cut_parts"]
            emitted[v]["beyond_parts"] = vb["beyond_parts"]
            cur_ox += mm_to_doc((w_mm if v == "plan_section" else d_mm) + 580.0, units)

        return {
            "dry_run": False,
            "strategy": "slice_3d",
            "source": info,
            "views": emitted,
        }

    # Parametric construction inside exact 3D mass envelope
    typology = str(p.get("typology") or info["inferred_typology"])
    draw_args = {
        "typology": typology,
        "width_mm": w_mm,
        "depth_mm": d_mm,
        "height_mm": h_mm,
        "views": p.get("views") or ["plan_section", "front_elevation", "vertical_section"],
        "bays": p.get("bays"),
        "spec": p.get("spec"),
        "cut_z_mm": p.get("cut_z_mm"),
        "layer": target_layer,
        "origin_x": ox_doc,
        "origin_y": oy_doc,
        "name_prefix": p.get("name_prefix") or ("MW_%s" % (info["name"] or typology)),
        "dry_run": bool(p.get("dry_run", False)),
    }
    res = cmd_draw_millwork_section(draw_args)
    res["strategy"] = "parametric_from_3d_envelope"
    res["source"] = info
    return res
