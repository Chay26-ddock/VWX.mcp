"""Vectorworks 2026 Drawing Statistics Engine (9 Categories + Headline Set + Provenance + Snapshots).

Consumes the raw JSON document inventory returned by `vw_runtime.cmd_stats.drawing_stats`
and computes structured architectural / interior design KPIs with explicit per-metric
provenance, honest missing-data handling, and persistent per-document version deltas.
"""

from __future__ import annotations

import datetime
import json
import math
import os
import re
from pathlib import Path
from typing import Any

DEFAULT_DATA_DIR = Path.home() / ".vectorworks-mcp"
VALID_AREA_STANDARDS = ("NEN 2580", "BOMA", "IPMS")
AREA_STANDARD_NOTES: dict[str, str] = {
    "NEN 2580": "NEN 2580 (Dutch standard): GFA = BVO (Bruto Vloeroppervlak), NUA = NVO/VVO (Netto/Verhuurbaar Vloeroppervlak).",
    "BOMA": "BOMA (North American office standard): GFA = Gross Building Area, NUA = Usable / Rentable Floor Area.",
    "IPMS": "IPMS (International Property Measurement Standard): GFA = IPMS 1 (External), NUA = IPMS 3 (Exclusive Occupant Area).",
}


def _normalize_timestamp(raw_ts: Any) -> str:
    """Convert Unix epoch float/int or ISO string to ISO-8601 UTC string."""
    if isinstance(raw_ts, (int, float)) and not isinstance(raw_ts, bool) and math.isfinite(raw_ts):
        return datetime.datetime.fromtimestamp(float(raw_ts), tz=datetime.timezone.utc).isoformat(timespec="seconds")
    if isinstance(raw_ts, str) and raw_ts.strip():
        s = raw_ts.strip()
        try:
            f = float(s)
            if math.isfinite(f):
                return datetime.datetime.fromtimestamp(f, tz=datetime.timezone.utc).isoformat(timespec="seconds")
        except ValueError:
            pass
        return s
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")

# Functional space buckets (normalized keywords, English + Dutch)
_SPACE_FUNCTION_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("meeting", ("meeting", "boardroom", "conference", "vergader", "huddle", "overleg", "workshop", "training", "project room")),
    ("focus", ("focus", "phone", "booth", "belcel", "concentr", "quiet", "stilte", "call", "pod")),
    ("workstations", ("work", "office", "kantoor", "studio", "open plan", "desk", "werkplek", "team", "atelier", "lab")),
    ("amenity", ("lounge", "pantry", "kitchen", "keuken", "cafe", "coffee", "canteen", "kantine", "break", "social", "dining", "lunch", "bar", "terrace", "wellness", "game", "gym")),
    ("circulation", ("circul", "corridor", "gang", "hall", "lobby", "entry", "entree", "foyer", "stair", "trap", "lift", "elevator", "passage", "vestibule", "reception", "ontvangst")),
    ("storage", ("stor", "opslag", "archiv", "archief", "coat", "garderobe", "locker", "closet", "warehouse", "magazijn", "server", "it ", "mdf", "idf")),
    ("support", ("toilet", "wc", "sanit", "restroom", "bath", "shower", "print", "copy", "mail", "clean", "schoonmaak", "tech", "mep", "utility", "plant", "janitor", "first aid")),
]

_SEAT_TYPE_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("hot_desk", ("hot desk", "hotdesk", "flex", "touchdown")),
    ("bookable", ("bookable", "reserv", "meeting", "conference", "vergader", "boardroom")),
    ("lounge", ("lounge", "sofa", "bank", "armchair", "fauteuil", "pouf", "ottoman", "bench", "soft")),
    ("shared", ("shared", "collab", "bench_desk", "project", "bar", "stool", "kruk", "cafe", "dining", "canteen")),
    ("assigned", ("desk", "bureau", "workstation", "task", "office chair", "bureaustoel", "chair", "stoel", "seat")),
]

_FFE_CATEGORY_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("Seating", ("82-1", "82.1", "chair", "stoel", "sofa", "bank", "lounge", "stool", "kruk", "seat", "pouf", "bench")),
    ("Tables & Desks", ("82-2", "82.2", "desk", "bureau", "table", "tafel", "workstation", "werkplek")),
    ("Millwork & Counters", ("72 millwork", "72", "79 fixed furniture", "millwork", "joinery", "maatwerk", "counter", "balie", "reception", "bar")),
    ("Kitchen & Pantry", ("73 kitchen", "73", "83", "kitchen", "keuken", "pantry", "fridge", "coffee", "applianc")),
    ("Storage & Lockers", ("76", "86", "cabinet", "kast", "locker", "shelf", "shelv", "storage", "credenza", "wardrobe", "pedestal")),
    ("Rugs & Textiles", ("loose rugs", "80 curtain", "curtain", "shade& blinds", "rug", "tapijt")),
    ("Lighting", ("63 lighting", "63", "light", "lamp", "verlicht", "pendant", "spot")),
    ("Acoustic & Screens", ("acoustic", "akoest", "screen", "scherm", "panel", "booth", "pod")),
    ("Sanitary", ("74 sanitary", "74", "sanit", "wc", "toilet", "sink", "wastafel")),
    ("Standard Furniture", ("82 standard furniture", "82")),
]

_PARTITION_TYPE_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("glazed", ("system wall glass", "glas", "glass", "glaz", "curtain", "31_", "31 external", "32-")),
    ("acoustic", ("acoust", "akoest", "sound", "geluid")),
    ("solid", ("22 inner wall", "21 exterior wall", "system wall closed", "wall", "wand", "beton", "concrete", "metalstud", "gyproc", "gips", "drywall", "brick", "21_", "22")),
]


def _snapshots_dir() -> Path:
    env = os.environ.get("VW_MCP_DATA_DIR", "").strip()
    base = Path(env).expanduser() if env else DEFAULT_DATA_DIR
    d = base / "snapshots"
    d.mkdir(parents=True, exist_ok=True)
    return d


def doc_slug(doc_name: str | None) -> str:
    raw = str(doc_name or "untitled").strip()
    if raw.lower().endswith(".vwx"):
        raw = raw[:-4]
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", raw).strip("_").lower()
    return slug or "untitled"


def _snapshot_path(doc_name: str | None) -> Path:
    return _snapshots_dir() / f"{doc_slug(doc_name)}.json"


def _to_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val) if math.isfinite(val) else None
    s = str(val).strip().replace(",", ".")
    m = re.search(r"-?[0-9]+(?:\.[0-9]+)?", s)
    if not m:
        return None
    try:
        f = float(m.group(0))
        return f if math.isfinite(f) else None
    except ValueError:
        return None


def _to_int(val: Any) -> int | None:
    f = _to_float(val)
    return int(round(f)) if f is not None else None


def _metric(
    value: Any,
    unit: str,
    *,
    source: str,
    method: str,
    exclusions: str,
    model_version: str,
    timestamp: str,
    confidence: str,
) -> dict[str, Any]:
    """Wrap any statistic with mandatory provenance metadata."""
    return {
        "value": value,
        "unit": unit,
        "source": source,
        "method": method,
        "exclusions": exclusions,
        "model_version": model_version,
        "timestamp": timestamp,
        "confidence": confidence,
    }


def _classify_space_function(space: dict[str, Any]) -> str:
    hay = " ".join(
        str(space.get(k) or "") for k in ("function", "name", "department", "class", "number")
    ).lower()
    for fn_name, keywords in _SPACE_FUNCTION_RULES:
        if any(kw in hay for kw in keywords):
            return fn_name
    return "workstations" if "room" in hay else "other"


def _classify_ffe_category(item: dict[str, Any]) -> str:
    explicit = str(item.get("category") or "").strip()
    if explicit:
        return explicit
    hay = " ".join(str(item.get(k) or "") for k in ("class", "name", "type_name")).lower()
    for cat, keywords in _FFE_CATEGORY_RULES:
        if any(kw in hay for kw in keywords):
            return cat
    return "Other FF&E"


def _classify_seat(item: dict[str, Any]) -> tuple[str | None, int]:
    """Return (seat_type, seat_count) if an FF&E item represents seating, else (None, 0)."""
    explicit_type = str(item.get("seat_type") or "").strip().lower()
    explicit_count = _to_int(item.get("seat_count"))
    hay = " ".join(
        str(item.get(k) or "") for k in ("seat_type", "category", "name", "class")
    ).lower()

    if explicit_type:
        for stype, kws in _SEAT_TYPE_RULES:
            if explicit_type == stype or any(kw in explicit_type for kw in kws):
                return stype, max(1, explicit_count or 1)
        return "assigned", max(1, explicit_count or 1)

    if explicit_count and explicit_count > 0:
        for stype, kws in _SEAT_TYPE_RULES:
            if any(kw in hay for kw in kws):
                return stype, explicit_count
        return "assigned", explicit_count

    # Infer from symbol name / class (exclude tables unless explicitly seat_count)
    if any(w in hay for w in ("table", "tafel", "cabinet", "kast", "locker", "printer", "plant", "planter")):
        if not any(w in hay for w in ("chair", "stoel", "sofa", "stool", "seat", "workstation", "desk", "bureau")):
            return None, 0

    for stype, kws in _SEAT_TYPE_RULES:
        if any(kw in hay for kw in kws):
            # Sofas / benches default to 2-3 seats if named 2-seat/3-seat
            m = re.search(r"(\d+)\s*(?:seat|pers|zits)", hay)
            cnt = int(m.group(1)) if m else 1
            return stype, max(1, cnt)
    return None, 0


def _classify_partition(wall: dict[str, Any]) -> str:
    hay = " ".join(str(wall.get(k) or "") for k in ("style_name", "class")).lower()
    for ptype, kws in _PARTITION_TYPE_RULES:
        if any(kw in hay for kw in kws):
            return ptype
    return "solid"


def _point_in_bbox(pt: list[float] | None, bbox: list[float] | None) -> bool:
    if not pt or not bbox or len(pt) < 2 or len(bbox) < 4:
        return False
    return bbox[0] <= pt[0] <= bbox[2] and bbox[1] <= pt[1] <= bbox[3]


def _bboxes_overlap_significant(a: list[float] | None, b: list[float] | None) -> bool:
    if not a or not b or len(a) < 4 or len(b) < 4:
        return False
    ox = min(a[2], b[2]) - max(a[0], b[0])
    oy = min(a[3], b[3]) - max(a[1], b[1])
    if ox <= 0.05 or oy <= 0.05:
        return False
    inter = ox * oy
    area_a = max((a[2] - a[0]) * (a[3] - a[1]), 1e-6)
    area_b = max((b[2] - b[0]) * (b[3] - b[1]), 1e-6)
    return inter / min(area_a, area_b) > 0.15


def _assign_room(center_m: list[float] | None, layer: str | None, spaces: list[dict[str, Any]]) -> str | None:
    if not center_m or not spaces:
        return None
    # Prefer same layer first, then any layer
    for same_layer in (True, False):
        for sp in spaces:
            if same_layer and layer and sp.get("level") and sp.get("level") != layer:
                continue
            if _point_in_bbox(center_m, sp.get("bbox_m")):
                return sp.get("label") or sp.get("name") or sp.get("number") or sp.get("uuid")
    return None


# ------------------------------------------------------------------ Snapshots & Deltas
def list_snapshots(doc_name: str | None = None) -> dict[str, Any]:
    """List saved snapshots for a specific document or across all tracked documents."""
    snap_dir = _snapshots_dir()
    if doc_name:
        path = _snapshot_path(doc_name)
        if not path.is_file():
            return {"doc_name": doc_name, "doc_slug": doc_slug(doc_name), "count": 0, "snapshots": []}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            snaps = data.get("snapshots") if isinstance(data, dict) else []
        except (OSError, json.JSONDecodeError):
            snaps = []
        return {
            "doc_name": doc_name,
            "doc_slug": doc_slug(doc_name),
            "count": len(snaps),
            "snapshots": snaps,
        }

    docs = []
    for p in sorted(snap_dir.glob("*.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        snaps = data.get("snapshots") if isinstance(data, dict) else []
        docs.append(
            {
                "doc_slug": p.stem,
                "doc_name": data.get("doc_name") or p.stem,
                "count": len(snaps),
                "latest_timestamp": snaps[-1].get("timestamp") if snaps else None,
                "latest_summary": snaps[-1].get("headline") if snaps else None,
            }
        )
    return {"document_count": len(docs), "documents": docs}


def save_snapshot(
    doc_name: str,
    summary_record: dict[str, Any],
    *,
    label: str = "",
) -> dict[str, Any]:
    """Append a lightweight stats snapshot for `doc_name` and persist atomically."""
    path = _snapshot_path(doc_name)
    existing: dict[str, Any] = {"doc_name": doc_name, "doc_slug": doc_slug(doc_name), "snapshots": []}
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("snapshots"), list):
                existing = loaded
        except (OSError, json.JSONDecodeError):
            pass

    snaps: list[dict[str, Any]] = existing["snapshots"]
    entry = {
        "version": len(snaps) + 1,
        "label": label or f"v{len(snaps) + 1}",
        "timestamp": summary_record.get("timestamp")
        or datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "headline": summary_record,
    }
    snaps.append(entry)
    # Keep up to 100 snapshots per document
    if len(snaps) > 100:
        snaps = snaps[-100:]
    existing["doc_name"] = doc_name
    existing["snapshots"] = snaps

    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(existing, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    return entry


def compute_delta(current_compact: dict[str, Any], previous_snapshot: dict[str, Any] | None) -> dict[str, Any]:
    """Compute signed deltas vs previous snapshot plus a human-readable headline string."""
    if not previous_snapshot:
        return {
            "has_previous": False,
            "previous_version": None,
            "previous_timestamp": None,
            "deltas": {},
            "summary": "No prior snapshot saved — save a snapshot to track version deltas.",
        }

    prev = previous_snapshot.get("headline") or {}
    deltas: dict[str, Any] = {}
    parts: list[str] = []

    def _diff(key: str, label: str, unit: str = "", decimals: int = 1) -> None:
        c = current_compact.get(key)
        p = prev.get(key)
        if isinstance(c, (int, float)) and isinstance(p, (int, float)):
            d = round(c - p, decimals)
            deltas[key] = d
            if abs(d) > (10 ** (-decimals)) / 2.0:
                sign = "+" if d > 0 else ""
                fmt = f"{sign}{d:.{decimals}f}" if decimals > 0 else f"{sign}{int(round(d))}"
                parts.append(f"{label} {fmt}{(' ' + unit) if unit else ''}")

    _diff("nua_m2", "NUA", "m²", 1)
    _diff("gfa_m2", "GFA", "m²", 1)
    _diff("total_seats", "seats", "", 0)
    _diff("room_count", "rooms", "", 0)
    _diff("ffe_pieces", "FF&E", "", 0)
    _diff("completeness_pct", "completeness", "%", 1)

    prev_label = previous_snapshot.get("label") or f"v{previous_snapshot.get('version', '?')}"
    if parts:
        summary = f"{', '.join(parts)} since {prev_label}"
    else:
        summary = f"No headline changes since {prev_label}"

    return {
        "has_previous": True,
        "previous_version": prev_label,
        "previous_timestamp": previous_snapshot.get("timestamp"),
        "deltas": deltas,
        "summary": summary,
    }


# ------------------------------------------------------------------ Main Engine
def compute_drawing_stats(
    raw: dict[str, Any],
    *,
    area_standard: str = "NEN 2580",
    planned_fte: int | None = None,
    gross_area_override: float | None = None,
    save_snapshot_flag: bool = False,
    snapshot_label: str = "",
) -> dict[str, Any]:
    """Transform raw `drawing_stats` extraction into full 9-category architectural KPIs."""
    std = area_standard if area_standard in VALID_AREA_STANDARDS else "NEN 2580"
    doc = raw.get("doc") or {}
    doc_name = str(doc.get("file") or "Untitled.vwx")
    ts = _normalize_timestamp(doc.get("timestamp"))
    model_version = f"{doc_name} @ {ts[:19]}"

    spaces_raw: list[dict[str, Any]] = list(raw.get("spaces") or [])
    ffe_raw: list[dict[str, Any]] = list(raw.get("ffe") or [])
    ffe_truncated = bool(raw.get("ffe_truncated"))
    pof = raw.get("partitions_openings_finishes") or {}
    walls_raw: list[dict[str, Any]] = list(pof.get("walls") or [])
    doors_raw: list[dict[str, Any]] = list(pof.get("doors") or [])
    windows_raw: list[dict[str, Any]] = list(pof.get("windows") or [])
    slabs_raw: list[dict[str, Any]] = list(pof.get("slabs_finishes") or [])
    mep_raw = raw.get("mep_lighting") or {}
    luminaires_raw: list[dict[str, Any]] = list(mep_raw.get("lighting") or mep_raw.get("luminaires") or [])
    outlets_raw: list[dict[str, Any]] = list(mep_raw.get("power_data") or mep_raw.get("outlets") or [])
    health_raw = raw.get("health") or {}

    def M(value: Any, unit: str, source: str, method: str, exclusions: str, confidence: str) -> dict[str, Any]:
        return _metric(
            value,
            unit,
            source=source,
            method=method,
            exclusions=exclusions,
            model_version=model_version,
            timestamp=ts,
            confidence=confidence,
        )

    # -------------------------------------------------- 1. Space & Area
    rooms_table: list[dict[str, Any]] = []
    area_by_fn: dict[str, float] = {}
    room_counts_by_type: dict[str, int] = {}
    room_counts_by_capacity: dict[str, int] = {}
    space_sources: set[str] = set()
    unnamed_rooms = 0
    zero_area_rooms = 0
    seen_room_numbers: dict[str, int] = {}
    code_occ_total = 0
    has_code_occ = False

    for idx, sp in enumerate(spaces_raw):
        name = str(sp.get("name") or "").strip()
        number = str(sp.get("number") or "").strip()
        if not name:
            unnamed_rooms += 1
        if number:
            seen_room_numbers[number] = seen_room_numbers.get(number, 0) + 1

        area_m2 = _to_float(sp.get("area_m2")) or 0.0
        if area_m2 <= 0.001:
            zero_area_rooms += 1
        perim_m = _to_float(sp.get("perimeter_m"))
        ceil_h = _to_float(sp.get("ceiling_height_m"))
        vol_m3 = _to_float(sp.get("volume_m3"))
        if vol_m3 is None and area_m2 > 0 and ceil_h:
            vol_m3 = round(area_m2 * ceil_h, 2)

        fn = _classify_space_function(sp)
        area_by_fn[fn] = round(area_by_fn.get(fn, 0.0) + area_m2, 2)
        room_counts_by_type[fn] = room_counts_by_type.get(fn, 0) + 1

        cap = _to_int(sp.get("capacity"))
        if cap and cap > 0:
            cap_label = f"{cap}-person"
            room_counts_by_capacity[cap_label] = room_counts_by_capacity.get(cap_label, 0) + 1

        code_occ = _to_int(sp.get("code_occupant_load"))
        if code_occ is not None and code_occ > 0:
            code_occ_total += code_occ
            has_code_occ = True

        src_type = str(sp.get("source_type") or "Space PIO")
        space_sources.add(src_type)
        label = f"{number} {name}".strip() if (number or name) else f"Room #{idx + 1}"

        rooms_table.append(
            {
                "uuid": sp.get("uuid"),
                "label": label,
                "name": name or "(Unnamed)",
                "number": number,
                "level": sp.get("level") or "",
                "function": fn,
                "department": sp.get("department") or "",
                "area_m2": round(area_m2, 2),
                "perimeter_m": round(perim_m, 2) if perim_m is not None else None,
                "ceiling_height_m": round(ceil_h, 2) if ceil_h is not None else None,
                "volume_m3": round(vol_m3, 2) if vol_m3 is not None else None,
                "capacity": cap,
                "finish_set": {
                    "floor": sp.get("finish_floor") or "",
                    "wall": sp.get("finish_wall") or "",
                    "ceiling": sp.get("finish_ceiling") or "",
                },
                "source_type": src_type,
                "bbox_m": sp.get("bbox_m"),
            }
        )

    nua_m2 = round(sum(r["area_m2"] for r in rooms_table), 2) if rooms_table else None
    space_src_str = ", ".join(sorted(space_sources)) if space_sources else "None detected"
    has_only_pios = space_sources == {"Space PIO"}
    nua_conf = "high" if (nua_m2 and has_only_pios) else ("medium" if nua_m2 else "unavailable")

    # GFA derivation: explicit override > floor slabs sum > NUA * wall footprint estimate
    slab_floor_area = round(
        sum((_to_float(s.get("area_m2")) or 0.0) for s in slabs_raw if str(s.get("kind") or "floor") in ("slab", "floor")),
        2,
    )
    wall_footprint_area = round(
        sum(((_to_float(w.get("length_m")) or 0.0) * (_to_float(w.get("thickness_m")) or 0.0)) for w in walls_raw),
        2,
    )
    if gross_area_override is not None and gross_area_override > 0:
        gfa_m2: float | None = round(float(gross_area_override), 2)
        gfa_source = "User gross_area_override"
        gfa_method = f"Explicitly provided GFA under {std}"
        gfa_conf = "high"
    elif slab_floor_area > 0 and (nua_m2 is None or slab_floor_area >= nua_m2 * 0.95):
        gfa_m2 = slab_floor_area
        gfa_source = "Floor Slab / Floor Finish objects"
        gfa_method = f"Sum of floor slab areas ({std})"
        gfa_conf = "medium"
    elif nua_m2 and nua_m2 > 0:
        gfa_m2 = round(nua_m2 + wall_footprint_area, 2) if wall_footprint_area > 0 else nua_m2
        gfa_source = f"{space_src_str} + Walls" if wall_footprint_area > 0 else space_src_str
        gfa_method = (
            f"NUA + wall footprint estimate ({std}; pass gross_area_override for measured BVO/GFA)"
            if wall_footprint_area > 0
            else f"Approximated from NUA ({std}; no slab/GFA boundary detected)"
        )
        gfa_conf = "low"
    else:
        gfa_m2 = None
        gfa_source = "None detected"
        gfa_method = "No Space PIOs, area polygons, or floor slabs found"
        gfa_conf = "unavailable"

    nua_gfa_ratio = round(nua_m2 / gfa_m2, 3) if (nua_m2 and gfa_m2 and gfa_m2 > 0) else None
    area_by_function_pct = {
        fn: {
            "area_m2": a,
            "pct": round((a / nua_m2) * 100.0, 1) if (nua_m2 and nua_m2 > 0) else 0.0,
        }
        for fn, a in sorted(area_by_fn.items(), key=lambda kv: -kv[1])
    }

    # -------------------------------------------------- 2 & 3. Capacity & FF&E
    ffe_by_category: dict[str, int] = {}
    ffe_by_product: dict[str, dict[str, Any]] = {}
    ffe_by_room: dict[str, dict[str, int]] = {}
    seats_by_type: dict[str, int] = {
        "assigned": 0,
        "shared": 0,
        "hot_desk": 0,
        "lounge": 0,
        "bookable": 0,
    }
    status_counts: dict[str, int] = {"concept": 0, "specified": 0, "ordered": 0, "unspecified": 0}
    total_cost = 0.0
    priced_items = 0
    items_outside_rooms = 0

    # Sustainability accumulators
    gwp_total = 0.0
    epd_count = 0
    cert_count = 0
    reused_count = 0
    new_count = 0

    for item in ffe_raw:
        cat = _classify_ffe_category(item)
        ffe_by_category[cat] = ffe_by_category.get(cat, 0) + 1

        prod_name = str(item.get("name") or item.get("type_name") or "Unnamed Item").strip()
        p_entry = ffe_by_product.setdefault(
            prod_name,
            {
                "product": prod_name,
                "category": cat,
                "count": 0,
                "manufacturer": item.get("manufacturer") or "",
                "product_id": item.get("product_id") or "",
                "unit_price": _to_float(item.get("price")),
            },
        )
        p_entry["count"] += 1

        room_label = _assign_room(item.get("center_m"), item.get("layer"), rooms_table)
        if room_label:
            r_map = ffe_by_room.setdefault(room_label, {})
            r_map[cat] = r_map.get(cat, 0) + 1
        elif rooms_table:
            items_outside_rooms += 1

        st = str(item.get("status") or "").strip().lower()
        if "order" in st or "purchas" in st or "bestel" in st:
            status_counts["ordered"] += 1
        elif "spec" in st or "approv" in st or "definit" in st:
            status_counts["specified"] += 1
        elif "concept" in st or "draft" in st or "voorstel" in st:
            status_counts["concept"] += 1
        else:
            status_counts["unspecified"] += 1

        price = _to_float(item.get("price"))
        if price is not None and price > 0:
            total_cost += price
            priced_items += 1

        seat_type, seat_cnt = _classify_seat(item)
        if seat_type and seat_cnt > 0:
            seats_by_type[seat_type] = seats_by_type.get(seat_type, 0) + seat_cnt

        gwp = _to_float(item.get("epd_gwp"))
        has_epd = bool(item.get("has_epd")) or (gwp is not None)
        if has_epd:
            epd_count += 1
        if gwp is not None and gwp >= 0:
            gwp_total += gwp
        if item.get("certification"):
            cert_count += 1
        if item.get("reused"):
            reused_count += 1
        else:
            new_count += 1

    ffe_total_pieces = int(raw.get("ffe_total_count") or len(ffe_raw))
    unique_products = len(ffe_by_product)
    complexity_ratio = round(ffe_total_pieces / unique_products, 2) if unique_products > 0 else None
    ffe_per_m2 = round(ffe_total_pieces / nua_m2, 3) if (nua_m2 and nua_m2 > 0) else None

    # Per-room completeness flags (e.g. meeting room with 0 seating)
    room_completeness_flags: list[dict[str, Any]] = []
    for rm in rooms_table:
        lbl = rm["label"]
        cats = ffe_by_room.get(lbl, {})
        if rm["function"] == "meeting" and cats.get("Seating", 0) == 0:
            room_completeness_flags.append({"room": lbl, "issue": "Meeting room has 0 seating items detected"})
        elif rm["function"] == "workstations" and sum(cats.values()) == 0:
            room_completeness_flags.append({"room": lbl, "issue": "Workstation zone has 0 FF&E items detected"})

    total_seats = sum(seats_by_type.values())
    m2_per_seat = round(nua_m2 / total_seats, 2) if (nua_m2 and total_seats > 0) else None
    m2_per_fte = round(nua_m2 / planned_fte, 2) if (nua_m2 and planned_fte and planned_fte > 0) else None
    meeting_rooms_n = room_counts_by_type.get("meeting", 0)
    focus_rooms_n = room_counts_by_type.get("focus", 0)
    seats_per_meeting = round(total_seats / meeting_rooms_n, 1) if (total_seats > 0 and meeting_rooms_n > 0) else None
    booths_per_100 = round((focus_rooms_n / total_seats) * 100.0, 1) if (total_seats > 0 and focus_rooms_n > 0) else None
    desk_seats = seats_by_type["assigned"] + seats_by_type["shared"] + seats_by_type["hot_desk"]
    desk_sharing_ratio = round(planned_fte / desk_seats, 2) if (planned_fte and desk_seats > 0) else None

    # -------------------------------------------------- 4. Finishes, Partitions & Openings
    partition_lengths: dict[str, float] = {"solid": 0.0, "glazed": 0.0, "acoustic": 0.0}
    wall_area_total = 0.0
    skirting_length_m = 0.0
    for w in walls_raw:
        ln = _to_float(w.get("length_m")) or 0.0
        wa = _to_float(w.get("area_m2")) or 0.0
        pt = _classify_partition(w)
        partition_lengths[pt] = round(partition_lengths.get(pt, 0.0) + ln, 2)
        wall_area_total += wa
        skirting_length_m += 2.0 * ln

    doors_by_type: dict[str, int] = {}
    glazing_area_m2 = 0.0
    for d in doors_raw:
        dt = str(d.get("door_type") or d.get("class") or "Standard Door").strip()
        doors_by_type[dt] = doors_by_type.get(dt, 0) + 1
        glazing_area_m2 += _to_float(d.get("glazing_area_m2")) or 0.0
    for win in windows_raw:
        glazing_area_m2 += _to_float(win.get("glazing_area_m2")) or 0.0

    finish_areas: dict[str, dict[str, float]] = {"floor": {}, "wall": {}, "ceiling": {}}
    for sl in slabs_raw:
        kind = str(sl.get("kind") or "floor").lower()
        bucket = "ceiling" if "ceil" in kind else ("wall" if "wall" in kind else "floor")
        fin = str(sl.get("finish") or sl.get("class") or "Unspecified").strip()
        a = _to_float(sl.get("area_m2")) or 0.0
        finish_areas[bucket][fin] = round(finish_areas[bucket].get(fin, 0.0) + a, 2)
    # Also roll up Space PIO finish tags if slab finish areas are empty
    for rm in rooms_table:
        for k in ("floor", "wall", "ceiling"):
            fin = rm["finish_set"].get(k)
            if fin:
                if k == "wall":
                    est = (rm["perimeter_m"] or 0.0) * (rm["ceiling_height_m"] or 2.8)
                else:
                    est = rm["area_m2"]
                if est > 0 and not finish_areas[k].get(fin):
                    finish_areas[k][fin] = round(finish_areas[k].get(fin, 0.0) + est, 2)

    # -------------------------------------------------- 5. Lighting, Power & Data
    lum_by_type: dict[str, int] = {}
    watt_by_room: dict[str, float] = {}
    total_wattage = 0.0
    illum_records: list[dict[str, Any]] = []
    for lum in luminaires_raw:
        lname = str(lum.get("name") or lum.get("class") or "Luminaire").strip()
        lum_by_type[lname] = lum_by_type.get(lname, 0) + 1
        w = _to_float(lum.get("wattage_w"))
        if w is not None and w > 0:
            total_wattage += w
            rm_lbl = _assign_room(lum.get("center_m"), lum.get("layer"), rooms_table)
            if rm_lbl:
                watt_by_room[rm_lbl] = round(watt_by_room.get(rm_lbl, 0.0) + w, 1)
        if lum.get("illuminance_target") is not None or lum.get("illuminance_actual") is not None:
            illum_records.append(
                {
                    "name": lname,
                    "target_lux": _to_float(lum.get("illuminance_target")),
                    "actual_lux": _to_float(lum.get("illuminance_actual")),
                }
            )

    w_per_m2_overall = round(total_wattage / nua_m2, 2) if (total_wattage > 0 and nua_m2 and nua_m2 > 0) else None
    w_per_m2_by_room = {
        rm["label"]: round(watt_by_room[rm["label"]] / rm["area_m2"], 2)
        for rm in rooms_table
        if rm["label"] in watt_by_room and rm["area_m2"] > 0
    }

    outlets_by_kind: dict[str, int] = {"power": 0, "data": 0, "other": 0}
    outlets_by_room: dict[str, dict[str, int]] = {}
    for o in outlets_raw:
        k = str(o.get("kind") or "other").lower()
        k = k if k in ("power", "data") else "other"
        outlets_by_kind[k] += 1
        rm_lbl = _assign_room(o.get("center_m"), o.get("layer"), rooms_table)
        if rm_lbl:
            rm_o = outlets_by_room.setdefault(rm_lbl, {"power": 0, "data": 0, "other": 0})
            rm_o[k] += 1
    outlets_per_seat = (
        round((outlets_by_kind["power"] + outlets_by_kind["data"]) / total_seats, 2)
        if (total_seats > 0 and (outlets_by_kind["power"] + outlets_by_kind["data"]) > 0)
        else None
    )

    # -------------------------------------------------- 6. Sustainability
    gwp_per_m2 = round(gwp_total / nua_m2, 2) if (epd_count > 0 and gwp_total > 0 and nua_m2 and nua_m2 > 0) else None
    epd_pct = round((epd_count / ffe_total_pieces) * 100.0, 1) if ffe_total_pieces > 0 else None
    cert_pct = round((cert_count / ffe_total_pieces) * 100.0, 1) if ffe_total_pieces > 0 else None
    reused_pct = round((reused_count / ffe_total_pieces) * 100.0, 1) if ffe_total_pieces > 0 else None

    # -------------------------------------------------- 7. Model Health
    total_objects = int(health_raw.get("total_objects") or 0)
    default_class_objects = int(health_raw.get("default_class_objects") or 0)
    objs_with_records = int(health_raw.get("objects_with_records") or 0)
    objs_with_pid = int(health_raw.get("objects_with_product_id") or 0)
    objs_with_finish = int(health_raw.get("objects_with_finish") or 0)
    by_dim = dict(health_raw.get("by_dimension") or {})
    dim_2d = int(by_dim.get("2d") or 0)
    dim_3d = int(by_dim.get("3d") or 0)
    dim_hybrid = int(by_dim.get("hybrid_symbol") or 0)
    dim_annot = int(by_dim.get("annotation_text_dim") or 0)
    dim_other = int(by_dim.get("other") or 0)

    non_default_pct = (
        round(((total_objects - default_class_objects) / total_objects) * 100.0, 1)
        if total_objects > 0
        else 0.0
    )
    pid_pct = round((objs_with_pid / ffe_total_pieces) * 100.0, 1) if ffe_total_pieces > 0 else None
    finish_pct = (
        round((objs_with_finish / max(ffe_total_pieces + len(rooms_table), 1)) * 100.0, 1)
        if (ffe_total_pieces + len(rooms_table)) > 0
        else None
    )
    # Overall data completeness: weighted blend of non-default classing, named rooms, and FF&E metadata
    comp_parts: list[float] = [non_default_pct]
    if rooms_table:
        comp_parts.append(((len(rooms_table) - unnamed_rooms) / len(rooms_table)) * 100.0)
    if pid_pct is not None:
        comp_parts.append(pid_pct)
    completeness_pct = round(sum(comp_parts) / len(comp_parts), 1) if total_objects > 0 else 0.0

    # Overlapping spaces check
    overlapping_pairs: list[list[str]] = []
    for i in range(len(rooms_table)):
        for j in range(i + 1, len(rooms_table)):
            if rooms_table[i]["level"] == rooms_table[j]["level"] and _bboxes_overlap_significant(
                rooms_table[i].get("bbox_m"), rooms_table[j].get("bbox_m")
            ):
                overlapping_pairs.append([rooms_table[i]["label"], rooms_table[j]["label"]])
                if len(overlapping_pairs) >= 25:
                    break
        if len(overlapping_pairs) >= 25:
            break

    duplicate_room_numbers = sorted(num for num, cnt in seen_room_numbers.items() if cnt > 1)
    room_vs_gfa_gap_m2 = round(gfa_m2 - nua_m2, 2) if (gfa_m2 is not None and nua_m2 is not None) else None

    unused_symbols = list(health_raw.get("unused_symbols") or [])
    unused_symbols_total = int(
        health_raw.get("unused_symbols_total")
        if health_raw.get("unused_symbols_total") is not None
        else len(unused_symbols)
    )
    total_classes = int(health_raw.get("total_classes") or 0)
    non_standard_classes = list(health_raw.get("non_standard_classes") or [])

    # -------------------------------------------------- 8. Version Delta & Snapshot
    compact_headline = {
        "timestamp": ts,
        "area_standard": std,
        "gfa_m2": gfa_m2,
        "nua_m2": nua_m2,
        "nua_gfa_ratio": nua_gfa_ratio,
        "total_seats": total_seats,
        "m2_per_seat": m2_per_seat,
        "room_count": len(rooms_table),
        "ffe_pieces": ffe_total_pieces,
        "unique_products": unique_products,
        "completeness_pct": completeness_pct,
        "total_objects": total_objects,
    }

    hist = list_snapshots(doc_name)
    prev_snap = hist["snapshots"][-1] if hist["snapshots"] else None
    version_delta = compute_delta(compact_headline, prev_snap)

    saved_entry: dict[str, Any] | None = None
    if save_snapshot_flag:
        saved_entry = save_snapshot(doc_name, compact_headline, label=snapshot_label)
        hist = list_snapshots(doc_name)

    # -------------------------------------------------- Assemble 9 Sections + Headline
    headline = {
        "gfa_m2": M(gfa_m2, "m²", gfa_source, gfa_method, "Excludes hidden reference layers", gfa_conf),
        "nua_m2": M(
            nua_m2,
            "m²",
            space_src_str,
            f"Sum of detected room areas ({std})",
            "Excludes walls, shafts, and unmodeled rooms",
            nua_conf,
        ),
        "nua_gfa_ratio": M(
            nua_gfa_ratio,
            "ratio",
            f"{space_src_str} / {gfa_source}",
            f"NUA / GFA ({std})",
            "Requires both NUA and GFA",
            "high" if (nua_conf == "high" and gfa_conf == "high") else ("medium" if nua_gfa_ratio else "unavailable"),
        ),
        "area_standard": std,
        "total_seats": M(
            total_seats,
            "seats",
            "FF&E symbols & seat records",
            "Sum of seating symbols (seat_count record or heuristic)",
            "Excludes non-seating tables/storage; separate from code occupant load",
            "high" if any(it.get("seat_count") for it in ffe_raw) else ("medium" if total_seats > 0 else "unavailable"),
        ),
        "m2_per_seat": M(
            m2_per_seat,
            "m²/seat",
            "Spaces + FF&E seating",
            "NUA / total_seats",
            "Requires both rooms and seats",
            "medium" if m2_per_seat is not None else "unavailable",
        ),
        "room_counts_by_type": M(
            room_counts_by_type,
            "rooms",
            space_src_str,
            "Keyword classification of Space PIOs / Area Polygons",
            "Unnamed or unmodeled rooms excluded",
            nua_conf,
        ),
        "room_count": len(rooms_table),
        "ffe_pieces": M(
            ffe_total_pieces,
            "pieces",
            "Symbol instances & NL-SfB FF&E classes (72/73/79/82/89)",
            "Count of placed FF&E instances across design layers",
            "Excludes unused symbol definitions and sheet annotations",
            "high" if ffe_total_pieces > 0 else "unavailable",
        ),
        "unique_products": M(
            unique_products,
            "products",
            "Distinct symbol / object names",
            "Unique product count & pieces-per-product complexity ratio",
            "Same product with different symbol names counted separately",
            "high" if unique_products > 0 else "unavailable",
        ),
        "complexity_ratio": complexity_ratio,
        "data_completeness_pct": M(
            completeness_pct,
            "%",
            "Model health audit",
            "Mean of non-default class %, named room %, and FF&E product_id %",
            "Excludes sheet-layer viewports",
            "high" if total_objects > 0 else "unavailable",
        ),
        "version_delta_summary": version_delta["summary"],
    }

    sections = {
        "space_and_area": {
            "area_standard": std,
            "area_standard_note": AREA_STANDARD_NOTES.get(std, ""),
            "gfa_m2": headline["gfa_m2"],
            "nua_m2": headline["nua_m2"],
            "nua_gfa_ratio": headline["nua_gfa_ratio"],
            "area_by_function": M(
                area_by_function_pct,
                "m² / %",
                space_src_str,
                "Grouped by functional zone keywords (workstations, meeting, focus, support, amenity, circulation, storage)",
                "Unclassified spaces placed in 'other'",
                nua_conf,
            ),
            "room_counts_by_type": headline["room_counts_by_type"],
            "room_counts_by_capacity": M(
                room_counts_by_capacity,
                "rooms",
                "Space PIO capacity field",
                "Grouped by room capacity (e.g. 4-person, 8-person)",
                "Rooms without capacity record omitted",
                "high" if room_counts_by_capacity else "unavailable",
            ),
            "rooms": [{k: v for k, v in r.items() if k != "bbox_m"} for r in rooms_table],
        },
        "capacity_and_density": {
            "total_seats": headline["total_seats"],
            "seats_by_type": M(
                seats_by_type,
                "seats",
                "FF&E seating symbols & seat_type records",
                "Assigned, shared, hot_desk, lounge, bookable",
                "Heuristic fallback when seat_type record is absent",
                "medium" if total_seats > 0 else "unavailable",
            ),
            "m2_per_seat": headline["m2_per_seat"],
            "m2_per_fte": M(
                m2_per_fte,
                "m²/FTE",
                "Spaces + user planned_fte",
                "NUA / planned_fte",
                "Provide planned_fte parameter to compute",
                "high" if m2_per_fte is not None else "unavailable",
            ),
            "workplace_ratios": {
                "seats_per_meeting_room": M(
                    seats_per_meeting,
                    "seats/room",
                    "FF&E seating + Space PIOs",
                    "total_seats / meeting_room_count",
                    "Requires meeting rooms and seating",
                    "medium" if seats_per_meeting is not None else "unavailable",
                ),
                "phone_booths_per_100": M(
                    booths_per_100,
                    "booths/100 seats",
                    "Focus/booth spaces + seating",
                    "(focus_rooms / total_seats) * 100",
                    "Requires focus/phone-booth spaces",
                    "medium" if booths_per_100 is not None else "unavailable",
                ),
                "desk_sharing_ratio": M(
                    desk_sharing_ratio,
                    "FTE/desk",
                    "User planned_fte + desk seats",
                    "planned_fte / (assigned + shared + hot_desk)",
                    "Provide planned_fte parameter to compute",
                    "high" if desk_sharing_ratio is not None else "unavailable",
                ),
            },
            "code_occupant_load": M(
                code_occ_total if has_code_occ else None,
                "occupants",
                "Space PIO occupant load field",
                "Sum of statutory code occupant load (kept strictly separate from planned seats)",
                "Needs model data if Space PIO occupant load is blank",
                "high" if has_code_occ else "unavailable",
            ),
        },
        "ffe": {
            "total_pieces": headline["ffe_pieces"],
            "unique_products": headline["unique_products"],
            "complexity_ratio": M(
                complexity_ratio,
                "pieces/product",
                "FF&E inventory",
                "total_pieces / unique_products",
                "None",
                "high" if complexity_ratio is not None else "unavailable",
            ),
            "furniture_per_m2": M(
                ffe_per_m2,
                "pieces/m²",
                "FF&E inventory + Spaces",
                "total_pieces / NUA",
                "Requires rooms",
                "medium" if ffe_per_m2 is not None else "unavailable",
            ),
            "by_category": ffe_by_category,
            "by_room": ffe_by_room,
            "products": sorted(ffe_by_product.values(), key=lambda x: -x["count"])[:150],
            "status_breakdown": M(
                status_counts,
                "pieces",
                "Attached FF&E status record",
                "Count by concept / specified / ordered / unspecified",
                "Items without status record grouped under unspecified",
                "high" if (ffe_total_pieces - status_counts["unspecified"]) > 0 else "low",
            ),
            "total_cost": M(
                round(total_cost, 2) if priced_items > 0 else None,
                "currency",
                f"Attached price records ({priced_items}/{ffe_total_pieces} priced)",
                "Sum of unit prices across priced FF&E items",
                "Items without price record excluded (needs model data if 0 priced)",
                "high" if (ffe_total_pieces > 0 and priced_items == ffe_total_pieces) else ("medium" if priced_items > 0 else "unavailable"),
            ),
            "room_completeness_flags": room_completeness_flags,
            "truncated": ffe_truncated,
        },
        "finishes_partitions_openings": {
            "partition_lengths_m": M(
                partition_lengths,
                "m",
                f"Wall objects ({len(walls_raw)} walls)",
                "Sum of wall lengths grouped by solid / glazed / acoustic",
                "2D wall lines not modeled as VW Walls excluded",
                "high" if walls_raw else "unavailable",
            ),
            "wall_area_m2": M(
                round(wall_area_total, 2) if walls_raw else None,
                "m²",
                f"Wall objects ({len(walls_raw)} walls)",
                "Sum of wall length × height (single face)",
                "Openings not subtracted",
                "medium" if walls_raw else "unavailable",
            ),
            "skirting_trim_length_m": M(
                round(skirting_length_m, 2) if walls_raw else None,
                "m",
                "Wall objects (both faces)",
                "2 × sum of wall lengths (gross estimate before door deductions)",
                "Door widths not subtracted",
                "low" if walls_raw else "unavailable",
            ),
            "doors_by_type": M(
                doors_by_type,
                "doors",
                f"Door / WinDoor PIOs ({len(doors_raw)} doors)",
                "Count by door type / class",
                "2D-only door symbols without Door PIO excluded",
                "high" if doors_raw else "unavailable",
            ),
            "windows_count": len(windows_raw),
            "glazing_area_m2": M(
                round(glazing_area_m2, 2) if glazing_area_m2 > 0 else None,
                "m²",
                "Window & glazed Door PIOs",
                "Sum of glazing areas",
                "Requires Window/Door PIOs with width & height",
                "medium" if glazing_area_m2 > 0 else "unavailable",
            ),
            "finish_areas_m2": M(
                finish_areas,
                "m²",
                "Slabs, finish polygons & Space PIO finish fields",
                "Grouped by floor / wall / ceiling finish",
                "Unfinished or untagged surfaces excluded",
                "medium" if any(finish_areas[k] for k in finish_areas) else "unavailable",
            ),
        },
        "lighting_power_data": {
            "luminaire_count": M(
                len(luminaires_raw),
                "luminaires",
                "Lighting classes (63/light) & Lighting Device PIOs",
                "Count of lighting fixtures across design layers",
                "Unclassified lighting blocks excluded",
                "high" if luminaires_raw else "unavailable",
            ),
            "luminaires_by_type": lum_by_type,
            "lighting_w_per_m2": M(
                w_per_m2_overall,
                "W/m²",
                "Luminaire wattage records + NUA",
                "Total luminaire wattage / NUA",
                "Requires wattage record on luminaires and Space areas",
                "high" if w_per_m2_overall is not None else "unavailable",
            ),
            "lighting_w_per_m2_by_room": w_per_m2_by_room,
            "outlets_by_kind": M(
                outlets_by_kind,
                "points",
                "Electrical/data classes (60/elec/power/data/wcd)",
                "Count of power vs data outlets",
                "Requires outlets placed on MEP classes",
                "medium" if sum(outlets_by_kind.values()) > 0 else "unavailable",
            ),
            "outlets_by_room": outlets_by_room,
            "outlets_per_seat": M(
                outlets_per_seat,
                "points/seat",
                "MEP outlets + seating count",
                "(power + data) / total_seats",
                "Requires both outlets and seats",
                "medium" if outlets_per_seat is not None else "unavailable",
            ),
            "illuminance": M(
                illum_records if illum_records else None,
                "lux",
                "Attached illuminance target/actual records",
                "Per-luminaire/room lux comparison",
                "Needs model data if no illuminance records exist",
                "high" if illum_records else "unavailable",
            ),
        },
        "sustainability": {
            "gwp_total_kg_co2e": M(
                round(gwp_total, 1) if (epd_count > 0 and gwp_total > 0) else None,
                "kg CO₂e",
                f"EPD GWP records ({epd_count}/{ffe_total_pieces} items)",
                "Sum of embodied carbon GWP across EPD-linked items",
                "Non-EPD items excluded (needs EPD record data)",
                "high" if (epd_count > 0 and epd_count == ffe_total_pieces) else ("medium" if gwp_total > 0 else "unavailable"),
            ),
            "gwp_per_m2": M(
                gwp_per_m2,
                "kg CO₂e/m²",
                "EPD GWP records + NUA",
                "gwp_total / NUA",
                "Requires EPD GWP values and room areas",
                "medium" if gwp_per_m2 is not None else "unavailable",
            ),
            "epd_coverage_pct": M(
                epd_pct,
                "%",
                "FF&E EPD records",
                "(items_with_epd / total_ffe) * 100",
                "None",
                "high" if epd_count > 0 else ("low" if ffe_total_pieces > 0 else "unavailable"),
            ),
            "certification_pct": M(
                cert_pct,
                "%",
                "FF&E certification records (FSC/C2C/EU Ecolabel)",
                "(items_with_certification / total_ffe) * 100",
                "None",
                "high" if cert_count > 0 else ("low" if ffe_total_pieces > 0 else "unavailable"),
            ),
            "reused_vs_new": M(
                {"reused": reused_count, "new": new_count, "reused_pct": reused_pct},
                "pieces / %",
                "Reused record flag & existing/bestaand/reuse classes",
                "Count of retained/reused vs new FF&E pieces",
                "Defaults untagged items to 'new'",
                "medium" if ffe_total_pieces > 0 else "unavailable",
            ),
        },
        "model_health": {
            "data_completeness_pct": headline["data_completeness_pct"],
            "non_default_class_pct": M(
                non_default_pct,
                "%",
                "All layer objects",
                "(total_objects - objects_on_None) / total_objects * 100",
                "Excludes symbol definition internals",
                "high" if total_objects > 0 else "unavailable",
            ),
            "product_id_pct": M(
                pid_pct,
                "%",
                "FF&E attached records",
                "Objects with product_id / total_ffe * 100",
                "None",
                "high" if pid_pct is not None else "unavailable",
            ),
            "finish_tagged_pct": M(
                finish_pct,
                "%",
                "FF&E & Space finish records",
                "Objects with finish / (ffe + rooms) * 100",
                "None",
                "medium" if finish_pct is not None else "unavailable",
            ),
            "unnamed_rooms": unnamed_rooms,
            "default_class_objects": default_class_objects,
            "duplicate_room_numbers": duplicate_room_numbers,
            "geometry_sanity": {
                "zero_area_rooms": zero_area_rooms,
                "overlapping_spaces": overlapping_pairs,
                "ffe_outside_any_room": items_outside_rooms,
                "room_sum_vs_gfa_gap_m2": room_vs_gfa_gap_m2,
            },
            "hygiene": {
                "total_objects": total_objects,
                "file_size_bytes": doc.get("file_size_bytes"),
                "total_classes": total_classes,
                "defined_symbols_count": int(health_raw.get("defined_symbols_count") or 0),
                "used_symbols_count": int(health_raw.get("used_symbols_count") or 0),
                "unused_symbols_count": unused_symbols_total,
                "unused_symbols": unused_symbols[:50],
                "non_standard_classes_count": len(non_standard_classes),
                "non_standard_classes": non_standard_classes[:50],
                "objects_with_records": objs_with_records,
            },
            "dimension_split": M(
                {
                    "2d": dim_2d,
                    "3d": dim_3d,
                    "hybrid_symbol": dim_hybrid,
                    "annotation_text_dim": dim_annot,
                    "other": dim_other,
                },
                "objects",
                "All layer objects by VW object type",
                "Categorized into 2D geometry, 3D geometry, hybrid symbols, annotations/dims, other",
                "Excludes layer/symdef container nodes",
                "high" if total_objects > 0 else "unavailable",
            ),
        },
        "version_delta": {
            **version_delta,
            "saved_snapshot": saved_entry,
            "history_count": hist["count"],
            "history": hist["snapshots"][-20:],
        },
    }

    report: dict[str, Any] = {
        "doc": {
            "file": doc_name,
            "file_path": doc.get("file_path"),
            "file_size_bytes": doc.get("file_size_bytes"),
            "units": doc.get("units"),
            "timestamp": ts,
            "design_layers_count": len(doc.get("design_layers") or []),
            "sheet_layers_count": len(doc.get("sheet_layers") or []),
        },
        "provenance": {
            "model_version": model_version,
            "timestamp": ts,
            "area_standard": std,
            "area_standard_note": AREA_STANDARD_NOTES.get(std, ""),
            "ffe_truncated": ffe_truncated,
            "snapshot_storage": str(_snapshot_path(doc_name)),
        },
        "headline": headline,
        "sections": sections,
    }
    report["markdown_summary"] = format_markdown_summary(report)
    return report


def format_markdown_summary(report: dict[str, Any]) -> str:
    """Format a crisp studio-ready Markdown summary for 1-click Copy Note."""
    doc = report.get("doc") or {}
    hl = report.get("headline") or {}

    def _fmt(metric_obj: dict[str, Any] | None, suffix: str = "") -> str:
        if not isinstance(metric_obj, dict) or metric_obj.get("value") is None:
            return "Needs model data"
        val = metric_obj["value"]
        return f"{val}{suffix}"

    lines = [
        f"### Drawing Statistics — {doc.get('file', 'Untitled.vwx')}",
        f"- **Area ({hl.get('area_standard', 'NEN 2580')})**: "
        f"GFA {_fmt(hl.get('gfa_m2'), ' m²')} | NUA {_fmt(hl.get('nua_m2'), ' m²')} | "
        f"Ratio {_fmt(hl.get('nua_gfa_ratio'))}",
        f"- **Capacity**: {_fmt(hl.get('total_seats'), ' seats')} ({_fmt(hl.get('m2_per_seat'), ' m²/seat')})",
        f"- **Rooms**: {hl.get('room_count', 0)} ({hl.get('room_counts_by_type', {}).get('value') or {}})",
        f"- **FF&E**: {_fmt(hl.get('ffe_pieces'), ' pieces')} / {_fmt(hl.get('unique_products'), ' unique products')}",
        f"- **Model Completeness**: {_fmt(hl.get('data_completeness_pct'), '%')}",
        f"- **Delta**: {hl.get('version_delta_summary', 'N/A')}",
    ]
    return "\n".join(lines)
