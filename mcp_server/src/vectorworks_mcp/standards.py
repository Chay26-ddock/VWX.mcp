"""Architectural CAD standards, canonical D/DOCK studio classes, clearances, and safety guards.

All lengths are in millimetres; use `mm_to_units()` to convert to Vectorworks document units.
"""

from __future__ import annotations

import re
from typing import Any

# --- Anthropometric clearances (mm) -----------------------------------------
CLEARANCES_MM: dict[str, int | tuple[int, int]] = {
    "seating_front": (750, 800),          # legroom / ingress in front of a seat
    "low_table_distance": (400, 450),     # lounge seat front -> coffee table edge
    "dining_perimeter": (900, 1000),      # clear all round a dining table
    "bed_flank_and_foot": 900,
    "kitchen_aisle_single_cook": 900,
    "kitchen_aisle_multi_cook": 1200,
    "secondary_path": 900,
    "primary_path": 1200,
    "wheelchair_turning_diameter": 1500,
    "conversation_range": (1200, 2400),   # between facing lounge seats
}
SECTION_CUT_PLANE_MM = 1200

# --- Canonical D/DOCK Studio Class List (140 classes across 30 groups) ------
# Exact Vectorworks `<GROUP>-<subclass>` spellings preserved verbatim.
DDOCK_CLASS_GROUPS: dict[str, list[str]] = {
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

DDOCK_CLASSES: list[str] = [
    f"{group}-{subclass}"
    for group, subclasses in DDOCK_CLASS_GROUPS.items()
    for subclass in subclasses
]
DDOCK_CLASS_SET: frozenset[str] = frozenset(DDOCK_CLASSES)
DDOCK_BUILTIN_CLASSES: frozenset[str] = frozenset({"None", "Dimension"})


def is_ddock_class(name: str, *, include_builtins: bool = False) -> bool:
    """Return True if `name` is an exact canonical D/DOCK studio class (or VW built-in if requested)."""
    if not isinstance(name, str):
        return False
    if name in DDOCK_CLASS_SET:
        return True
    if include_builtins and name in DDOCK_BUILTIN_CLASSES:
        return True
    return False


# --- Graphic defaults per D/DOCK group: (code, class_name, pen_weight_mm, line_type, fill)
_G20 = (204, 204, 204)
_G10 = (230, 230, 230)
_BLK = (0, 0, 0)
_WHT = (255, 255, 255)

_GROUP_STYLE_DEFAULTS: dict[str, tuple[float, str, tuple[Any, ...]]] = {
    "00 BASIS":                     (0.18, "solid",  ("none",)),
    "06 DETAILS":                   (0.25, "solid",  ("solid", _G10)),
    "07 DESIGN":                    (0.25, "solid",  ("none",)),
    "08 BK GENERIC":                (0.25, "solid",  ("none",)),
    "09 ZONE":                      (0.18, "dashed", ("none",)),
    "16 FOUNDATION":                (0.70, "solid",  ("solid", _G20)),
    "21 EXTERIOR WALL":             (0.70, "solid",  ("solid", _G20)),
    "22 INNER WALL":                (0.50, "solid",  ("solid", _G10)),
    "24 STAIRS":                    (0.50, "solid",  ("solid", _WHT)),
    "27 ROOFS":                     (0.50, "solid",  ("solid", _G10)),
    "28 MAIN SUPPORTING STRUCTURE": (0.70, "solid",  ("solid", _BLK)),
    "31 EXTERNAL WALL OPENING":     (0.35, "solid",  ("none",)),
    "32 INNER WALL OPENING":        (0.35, "solid",  ("none",)),
    "41 EXTERNAL WALL FINISH":      (0.25, "solid",  ("none",)),
    "42 INNER WALL FINISH":         (0.25, "solid",  ("none",)),
    "43 FLOOR FINISH":              (0.18, "solid",  ("none",)),
    "45 CEILING FINISH":            (0.25, "dashed", ("none",)),
    "45 PLAFONDAFWERKING":          (0.18, "solid",  ("none",)),
    "50 W INSTALLATIONS":           (0.25, "solid",  ("none",)),
    "60 E INSTALLATIONS":           (0.25, "solid",  ("none",)),
    "63 LIGHTING":                  (0.25, "solid",  ("none",)),
    "65 SECURITY":                  (0.25, "solid",  ("none",)),
    "66 TRANSPORT INSTALLATIONS":   (0.35, "solid",  ("solid", _WHT)),
    "72 MILLWORK":                  (0.35, "solid",  ("solid", _WHT)),
    "73 KITCHEN AMENITIES":         (0.35, "solid",  ("solid", _WHT)),
    "74 SANITARY AMENITIES":        (0.35, "solid",  ("solid", _WHT)),
    "79 FIXED FURNITURE":           (0.35, "solid",  ("solid", _WHT)),
    "80 CURTAIN":                   (0.25, "solid",  ("none",)),
    "82 STANDARD FURNITURE":        (0.35, "solid",  ("solid", _WHT)),
    "90 TERRAIN":                   (0.18, "solid",  ("none",)),
}


def _build_class_table() -> list[tuple[str, str, float, str, tuple[Any, ...]]]:
    entries: list[tuple[str, str, float, str, tuple[Any, ...]]] = []
    for group, subclasses in DDOCK_CLASS_GROUPS.items():
        code = group.split()[0]
        base_w, base_lt, base_fill = _GROUP_STYLE_DEFAULTS[group]
        for sub in subclasses:
            full_name = f"{group}-{sub}"
            sub_low = sub.lower()
            if any(k in sub_low for k in ("text", "tekst", "tag", "viewport", "guidelines", "gridlines")):
                w, lt, fill = 0.18, "solid", ("none",)
            elif sub_low == "system wall glass" or sub_low == "glass":
                w, lt, fill = 0.35, "solid", ("none",)
            elif group == "08 BK GENERIC" and sub_low == "new situation":
                w, lt, fill = 0.35, "solid", ("none",)
            else:
                w, lt, fill = base_w, base_lt, base_fill
            entries.append((code, full_name, w, lt, fill))
    return entries


CLASSES: list[tuple[str, str, float, str, tuple[Any, ...]]] = _build_class_table()

# Default canonical D/DOCK class per test-fit role
ROLE_CLASS: dict[str, str] = {
    "table": "82 STANDARD FURNITURE-new furniture",
    "chair": "82 STANDARD FURNITURE-new furniture",
    "rows": "82 STANDARD FURNITURE-new furniture",
    "perimeter": "72 MILLWORK-new furniture",
}

# Deliverables: key -> (file_suffix, design_layer, sheet_no, sheet_title)
DELIVERABLES: dict[str, tuple[str, str, str, str]] = {
    "DP":  ("_00-DP",  "00 Builders Plan",   "00-DP",  "Demolition Plan"),
    "BP":  ("_00-BP",  "00 Builders Plan",   "00-BP",  "Builders Plan"),
    "WFP": ("_00-WFP", "00 Builders Plan",   "00-WFP", "Wall Finish Plan"),
    "CFP": ("_00-CFP", "00 Ceiling Plan",    "00-CFP", "Ceiling Finish Plan"),
    "LP":  ("_00-LP",  "00 Ceiling Plan",    "00-LP",  "Lighting Plan"),
    "MEP": ("_00-MEP", "00 Mechanical Electrical Plumbing Plan", "00-MEP",
            "Mechanical Electrical Plumbing Plan"),
    "FFP": ("_00-FFP", "00 Floor Finish Plan", "00-FFP", "Floor Finish Plan"),
    "LRP": ("_00-LRP", "00 Furniture Plan",  "00-LRP", "Loose Rugs Plan"),
    "CP":  ("_00-CP",  "00 Furniture Plan",  "00-CP",  "Curtain Plan"),
    "MWP": ("_00-MWP", "00 Builders Plan",   "00-MWP", "Millwork Plan"),
    "SFP": ("_00-SFP", "00 Furniture Plan",  "00-SFP", "Standard Furniture Plan"),
    "FP":  ("_00-FP",  "00 Furniture Plan",  "00-FP",  "Furniture Plan"),
    "GSP": ("_00-GSP", "00 Builders Plan",   "00-GSP", "Graphic Signage Plan"),
    "GP":  ("_00-GP",  "00 Furniture Plan",  "00-GP",  "Greenery Plan"),
}

RESERVED_LAYER_NAMES: dict[str, str] = {
    "00 Existing Situation": (
        "reserved for the externally referenced ProjectCode_ProjectName_00-ES file; "
        "creating, modifying, or deleting objects on this layer causes a namespace collision"
    ),
}

_RESERVED_NORM_KEY = "00existingsituation"


def normalize_layer_name(name: str) -> str:
    return re.sub(r"[\s_\-]+", "", str(name)).lower()


def is_reserved_layer(name: str | None) -> bool:
    return bool(name) and normalize_layer_name(name) == _RESERVED_NORM_KEY


def layer_name_problem(name: str | None) -> str | None:
    if is_reserved_layer(name):
        return RESERVED_LAYER_NAMES["00 Existing Situation"]
    return None


def guard_reserved_layers(*names: str | None) -> dict[str, Any] | None:
    """Return a structured refusal dict if any layer name matches the reserved existing-situation layer."""
    for name in names:
        if is_reserved_layer(name):
            return {
                "ok": False,
                "status": "refused",
                "error": {
                    "code": "reserved_layer",
                    "message": (
                        f"Layer '{name}' is the reserved existing-situation layer "
                        "(externally referenced file). Writes and deletes to it are blocked."
                    ),
                },
            }
    return None


def mm_to_units(mm: float, unit_to_m: float | None) -> float:
    """Convert millimetres to document units (unit_to_m = metres per document unit)."""
    if not unit_to_m:
        return float(mm)
    return float(mm) * 0.001 / float(unit_to_m)


def class_attrs(entry: tuple[str, str, float, str, tuple[Any, ...]]) -> dict[str, Any]:
    """Convert a CLASSES entry into arguments for `setup_class`."""
    _code, name, weight_mm, ltype, fill = entry
    params: dict[str, Any] = {
        "class_name": name,
        "pen_weight_mm": weight_mm,
        "pen_rgb": [0, 0, 0],
        "line_type": ltype,
    }
    kind = fill[0]
    if kind == "none":
        params["fill"] = "none"
    elif kind == "solid":
        params["fill"] = "solid"
        if len(fill) > 1 and fill[1] is not None:
            params["fill_rgb"] = list(fill[1])
    return params


def find_class(key: str) -> tuple[str, str, float, str, tuple[Any, ...]] | None:
    cleaned = key.strip().lower()
    if not cleaned:
        return None
    # 1. Exact class name match (case-insensitive)
    for entry in CLASSES:
        if entry[1].lower() == cleaned:
            return entry
    # 2. Exact numeric group code or name prefix match
    for entry in CLASSES:
        if entry[0].lower() == cleaned or entry[1].lower().startswith(cleaned):
            return entry
    return None


# --- D/DOCK Millwork & Joinery Construction Standards (mm) -------------------
MILLWORK_STANDARDS_MM: dict[str, float | int | str] = {
    "board_thick_mm": 18.0,
    "back_thick_mm": 9.0,
    "back_recess_mm": 10.0,
    "door_thick_mm": 18.0,
    "door_standoff_mm": 2.0,
    "reveal_gap_mm": 3.0,
    "plinth_height_mm": 100.0,
    "plinth_recess_mm": 50.0,
    "countertop_thick_mm": 30.0,
    "countertop_overhang_mm": 20.0,
    "shelf_thick_mm": 22.0,
    "shelf_setback_mm": 25.0,
    "scribe_width_mm": 15.0,
    "drawer_runner_clearance_mm": 13.0,
    "framing_batten_mm": 44.0,
    "banquette_seat_height_mm": 450.0,
    "banquette_cushion_thick_mm": 50.0,
    "banquette_backrest_angle_deg": 98.0,
}

MILLWORK_DETAIL_CLASSES: dict[str, str] = {
    "cut_horizontal_board": "06 DETAILS-multiplex H",
    "cut_vertical_board": "06 DETAILS-multiplex V",
    "cut_hardwood_framing": "06 DETAILS-hardwood",
    "cut_stone_worktop": "06 DETAILS-nautural stone",
    "cut_steel_hardware": "06 DETAILS-steel",
    "cut_glass": "06 DETAILS-glass",
    "beyond_projection": "72 MILLWORK-new furniture",
    "dimensions_callouts": "06 DETAILS-text & dimensions",
    "section_datum": "00 BASIS-section lines",
}

MILLWORK_DRAFTING_RULES: list[str] = [
    "NEVER draw a millwork/joinery section as concentric perimeter offsets of a 3D bounding box.",
    "Always decompose joinery into discrete butt-jointed or mitered panels: outer gables/pilasters, internal dividers, rebated rear back panel, and separate front door/drawer leaves.",
    "Maintain real construction tolerances: 2-3 mm reveal gaps between adjacent doors/drawers, 2 mm bumper standoff off carcass face, 10 mm rear wall scribing void, 13 mm drawer runner clearance per side.",
    "Draw recessed plinths/toe-kicks (100 mm H x 50 mm setback) and banquette carcasses with structural timber framing battens marked with architectural 'X' diagonals.",
    "Apply strict cut vs. beyond hierarchy: 0.35 mm cut lines + material fill/hatch on sectioned boards ONLY (06 DETAILS-*); 0.13 mm no-fill lines on recessed shelves, swings, and geometry beyond the cut plane (72 MILLWORK-new furniture).",
    "Use `vw_section_from_3d` or `vw_draw_millwork_section` for standard typologies, and `vw_inspect_millwork_3d` before drafting custom bespoke pieces.",
]
