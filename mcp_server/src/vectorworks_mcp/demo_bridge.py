"""Sandboxed Demo Mock Bridge for the D/DOCK Studio Control Panel (--demo mode).

Provides rich, realistic interior architecture sample data (JOAN_HQ_FD_Demo.vwx)
so colleagues or clients can explore the landing page, login/profiles, tutorials,
Auto-Dimension, Auto-Tag v2, FF&E Excel export, Record QA, Handover Pipeline,
and RFI Preview completely safely — with ZERO connection to Vectorworks and
ZERO writes outside a temporary demo sandbox.
"""
from __future__ import annotations

import base64
import struct
import tempfile
import zlib
from pathlib import Path
from typing import Any


def _make_demo_floorplan_png(width: int = 640, height: int = 400) -> str:
    """Generate a crisp pure-stdlib architectural blueprint PNG (zero PIL dependency)."""
    # Off-white drafting paper with dark architectural walls, subtle grid, and orange D/DOCK callouts
    bg = (252, 252, 252)
    grid = (236, 236, 236)
    wall = (18, 18, 18)
    furn = (164, 164, 164)
    orange = (24, 24, 24)
    blue = (115, 115, 115)

    rows = bytearray()
    for y in range(height):
        rows.append(0)  # PNG filter type 0
        for x in range(width):
            r, g, b = bg
            if x % 32 == 0 or y % 32 == 0:
                r, g, b = grid
            # Outer building envelope walls
            in_outer = (60 <= x <= 580 and 50 <= y <= 350)
            on_outer = in_outer and (x <= 66 or x >= 574 or y <= 56 or y >= 344)
            # Interior partition walls (Reception, Meeting Room, Studio Open Floor)
            on_part1 = (240 <= x <= 245 and 50 <= y <= 240)
            on_part2 = (60 <= x <= 380 and 235 <= y <= 240)
            on_part3 = (410 <= x <= 415 and 160 <= y <= 350)
            # Architectural furniture blocks
            on_table = (100 <= x <= 200 and 100 <= y <= 175)
            on_desk1 = (290 <= x <= 370 and 95 <= y <= 135)
            on_desk2 = (290 <= x <= 370 and 155 <= y <= 195)
            on_lounge = (450 <= x <= 540 and 215 <= y <= 305)
            # Dimension lines in cobalt blue along top & right
            on_dim = (
                (60 <= x <= 580 and y == 30)
                or (x in (60, 242, 412, 580) and 24 <= y <= 46)
                or (x == 602 and 50 <= y <= 350)
                or (y in (50, 237, 350) and 586 <= x <= 608)
            )
            # Orange FF&E tag dots
            on_tag = (
                (144 <= x <= 156 and 132 <= y <= 144)
                or (324 <= x <= 336 and 110 <= y <= 122)
                or (324 <= x <= 336 and 170 <= y <= 182)
                or (489 <= x <= 501 and 254 <= y <= 266)
            )
            if on_outer or on_part1 or on_part2 or on_part3:
                r, g, b = wall
            elif on_tag:
                r, g, b = orange
            elif on_dim:
                r, g, b = blue
            elif on_table or on_desk1 or on_desk2 or on_lounge:
                r, g, b = furn
            rows.extend((r, g, b))

    def _chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(bytes(rows), 6))
        + _chunk(b"IEND", b"")
    )
    return base64.b64encode(png).decode("ascii")


_DEMO_PNG_B64 = _make_demo_floorplan_png()

_DEMO_FFE_SCHEDULE = [
    {
        "code": "LF-01", "category": "Furniture", "name": "Vitra Grand Repos Lounge Chair",
        "description": "High-back lounge chair, wool upholstery", "rooms": ["101 Reception", "104 Lounge"],
        "layers": ["00-FP"], "class": "82 STANDARD FURNITURE-new furniture",
        "width_mm": 740, "depth_mm": 810, "height_mm": 1100, "qty": 12,
        "manufacturer": "Vitra", "supplier": "D/DOCK Procurement", "sku": "VIT-GR-210",
        "phase": "Proposed", "lead_time": "6 wks", "status": "Specified",
        "finish": "Warm Oak / Oat Wool", "unit_cost": 3450.0, "notes": "Include matching ottoman",
        "uuids": ["demo-lf-01"],
    },
    {
        "code": "LF-02", "category": "Furniture", "name": "HAY CPH30 Conference Table",
        "description": "4.2m solid oak meeting table with cable tray", "rooms": ["102 Boardroom"],
        "layers": ["00-FP"], "class": "82 STANDARD FURNITURE-new furniture",
        "width_mm": 4200, "depth_mm": 1200, "height_mm": 740, "qty": 3,
        "manufacturer": "HAY", "supplier": "Studio Supply NL", "sku": "HAY-CPH30-420",
        "phase": "Proposed", "lead_time": "8 wks", "status": "Approved",
        "finish": "Soaped Oak / Off-White Linoleum", "unit_cost": 4890.0, "notes": "Floorbox centered",
        "uuids": ["demo-lf-02"],
    },
    {
        "code": "LT-01", "category": "Lighting", "name": "Flos Arrangements Linear Pendant",
        "description": "Suspended architectural LED luminaire 2700K", "rooms": ["102 Boardroom", "104 Lounge"],
        "layers": ["Lighting plan 1st floor"], "class": "63 LIGHTING-ceiling",
        "width_mm": 1850, "depth_mm": 60, "height_mm": 120, "qty": 18,
        "manufacturer": "Flos", "supplier": "Lichtstudio Amsterdam", "sku": "FLOS-ARR-L1",
        "phase": "Proposed", "lead_time": "5 wks", "status": "Specified",
        "finish": "Matte Black Anodized", "unit_cost": 1620.0, "notes": "DALI dimmable",
        "uuids": ["demo-lt-01"],
    },
    {
        "code": "LT-02", "category": "Lighting", "name": "Modular Smart Lotis Recessed Spot",
        "description": "Trimless ceiling downlight 3000K CRI95", "rooms": ["101 Reception", "103 Open Studio"],
        "layers": ["Lighting plan 1st floor"], "class": "63 LIGHTING-ceiling",
        "width_mm": 82, "depth_mm": 82, "height_mm": 95, "qty": 149,
        "manufacturer": "Modular", "supplier": "Lichtstudio Amsterdam", "sku": "MOD-SL-82",
        "phase": "Proposed", "lead_time": "3 wks", "status": "Approved",
        "finish": "Textured White", "unit_cost": 185.0, "notes": "Check plenum depth",
        "uuids": ["demo-lt-02"],
    },
    {
        "code": "FF-01", "category": "Millwork", "name": "Custom Reception Desk & Coffee Bar",
        "description": "Bespoke fluted oak joinery with travertine top", "rooms": ["101 Reception"],
        "layers": ["00-FP"], "class": "72 MILLWORK-custom",
        "width_mm": 3600, "depth_mm": 850, "height_mm": 1050, "qty": 1,
        "manufacturer": "Van Dijk Interieurbouw", "supplier": "Van Dijk Interieurbouw", "sku": "MW-REC-01",
        "phase": "Proposed", "lead_time": "10 wks", "status": "In Review",
        "finish": "Fluted Smoked Oak / Honed Travertine", "unit_cost": 18500.0, "notes": "Coordinate power & sink",
        "uuids": ["demo-ff-01"],
    },
    {
        "code": "EL-01", "category": "Electrical", "name": "Bachmann Recessed Floorbox 4xWCD + 2xRJ45",
        "description": "Flush stainless steel floor box", "rooms": ["102 Boardroom", "103 Open Studio"],
        "layers": ["MEP plan"], "class": "60 E INSTALLATIONS-e installation",
        "width_mm": 240, "depth_mm": 240, "height_mm": 85, "qty": 55,
        "manufacturer": "Bachmann", "supplier": "Technische Unie", "sku": "BAC-FB-42",
        "phase": "Proposed", "lead_time": "2 wks", "status": "Approved",
        "finish": "Brushed Stainless", "unit_cost": 295.0, "notes": "",
        "uuids": ["demo-el-01"],
    },
]


class DemoVWClient:
    """Drop-in mock replacement for VWClient used strictly in --demo sandbox mode."""

    def __init__(self, sandbox_dir: Path | None = None) -> None:
        self.host = "demo-sandbox"
        self.port = 0
        self.sandbox_dir = sandbox_dir or Path(tempfile.mkdtemp(prefix="vw_studio_demo_"))
        self.sandbox_dir.mkdir(parents=True, exist_ok=True)
        self._active_layer = "00-FP"
        self._auto_update = True

    def close(self) -> None:
        pass

    def call_native(self, method: str, params: dict[str, Any] | None = None, timeout_ms: int = 30000) -> dict[str, Any]:
        p = params or {}
        if method == "ping":
            return {"pong": True, "demo": True, "version": "3.10.0-demo"}
        if method == "host_info":
            return {
                "doc_name": "JOAN_HQ_FD_Demo.vwx",
                "doc_path": "/Demo/JOAN_HQ_FD_Demo.vwx",
                "doc_saved": True,
                "product_name": "Vectorworks (Demo Sandbox)",
                "product_version": "2026 Update 4 · Demo Mode",
                "units": {"unit_mark": "mm", "units_per_inch": 25.4},
                "demo": True,
            }
        if method == "capture_viewport":
            return {
                "base64": _DEMO_PNG_B64,
                "image_base64": _DEMO_PNG_B64,
                "mime_type": "image/png",
                "width": 640,
                "height": 400,
                "view": p.get("view") or "Top/Plan",
                "render_mode": p.get("render_mode") or "Wireframe",
                "layer": self._active_layer,
                "demo": True,
            }
        if method in ("export_pdf", "export_dwg", "export_ifc"):
            target = Path(str(p.get("path") or (self.sandbox_dir / f"demo.{method.split('_')[1]}")))
            # Always confine demo exports inside sandbox_dir
            safe_out = self.sandbox_dir / target.name
            safe_out.parent.mkdir(parents=True, exist_ok=True)
            if method == "export_pdf":
                safe_out.write_bytes(b"%PDF-1.4\n% D/DOCK Demo Preview PDF\n%%EOF\n")
            elif method == "export_dwg":
                safe_out.write_bytes(b"AC1032-DEMO-DWG" + b"\x00" * 64)
            else:
                safe_out.write_bytes(b"ISO-10303-21;\n/* D/DOCK Demo IFC4 */\nEND-ISO-10303-21;\n")
            return {"path": str(safe_out), "demo": True}
        if method == "get_viewport_auto_update":
            return {"enabled": self._auto_update}
        if method == "set_viewport_auto_update":
            self._auto_update = bool(p.get("enabled", True))
            return {"enabled": self._auto_update}
        if method in ("undo", "redo", "do_menu", "set_view", "set_render_mode", "restore_saved_view"):
            return {"ok": True, "demo": True, **p}
        return {"ok": True, "demo": True}

    def call_native_raw(self, method: str, params: dict[str, Any] | None = None, timeout_ms: int = 30000) -> dict[str, Any]:
        return {"ok": True, "result": self.call_native(method, params, timeout_ms=timeout_ms)}

    def run_command(
        self,
        command: str,
        args: dict[str, Any] | None = None,
        *,
        undo_name: str = "",
        wrap_undo: bool = True,
        timeout_ms: int = 30000,
    ) -> dict[str, Any]:
        a = args or {}

        if command == "list_layers":
            return {
                "active_layer": self._active_layer,
                "title_block_styles": ["D/DOCK Title Block A1", "D/DOCK Title Block A3"],
                "layers": [
                    {"name": "00-FP", "type": "design", "layer_type": "design", "scale": 50.0, "object_count": 612},
                    {"name": "Lighting plan 1st floor", "type": "design", "layer_type": "design", "scale": 50.0, "object_count": 171},
                    {"name": "MEP plan", "type": "design", "layer_type": "design", "scale": 50.0, "object_count": 88},
                    {"name": "Wall finish plan", "type": "design", "layer_type": "design", "scale": 50.0, "object_count": 42},
                    {"name": "00 Existing Situation", "type": "design", "layer_type": "design", "scale": 50.0, "object_count": 310, "reserved": True},
                    {"name": "00-ES", "type": "sheet", "layer_type": "sheet", "page_size": "A1", "orientation": "landscape", "dpi": 300, "viewport_count": 1},
                    {"name": "01-FP", "type": "sheet", "layer_type": "sheet", "page_size": "A1", "orientation": "landscape", "dpi": 300, "viewport_count": 2},
                    {"name": "02-LP", "type": "sheet", "layer_type": "sheet", "page_size": "A1", "orientation": "landscape", "dpi": 300, "viewport_count": 1},
                    {"name": "03-WF", "type": "sheet", "layer_type": "sheet", "page_size": "A1", "orientation": "landscape", "dpi": 300, "viewport_count": 1},
                    {"name": "04-FFE", "type": "sheet", "layer_type": "sheet", "page_size": "A1", "orientation": "landscape", "dpi": 300, "viewport_count": 2},
                ],
            }

        if command == "list_classes":
            return {
                "classes": [
                    "Dimension",
                    "22 INNER WALL-new",
                    "42 INNER WALL FINISH-WF01",
                    "42 INNER WALL FINISH-text & dimensions",
                    "43 FLOOR FINISH-PL01",
                    "43 FLOOR FINISH-TAGS",
                    "60 E INSTALLATIONS-e installation",
                    "60 E INSTALLATIONS-text & dimensions",
                    "63 LIGHTING-ceiling",
                    "63 LIGHTING-text & dimensions",
                    "72 MILLWORK-custom",
                    "82 STANDARD FURNITURE-new furniture",
                    "82 STANDARD FURNITURE-text & dimensions",
                ]
            }

        if command == "list_saved_views":
            return {"views": ["01 Ground Floor Plan", "02 Reception ISO", "03 Lighting Ceiling Plan"]}

        if command == "show_layer":
            if a.get("layer"):
                self._active_layer = str(a["layer"])
            return {"layer": self._active_layer, "demo": True}

        if command == "drawing_stats":
            return {
                "document": "JOAN_HQ_FD_Demo.vwx",
                "units": "mm",
                "spaces": [
                    {"number": "101", "name": "Reception & Coffee Bar", "layer": "00-FP", "area_m2": 184.5, "perimeter_m": 58.2, "category": "Circulation & Welcome"},
                    {"number": "102", "name": "Boardroom", "layer": "00-FP", "area_m2": 96.0, "perimeter_m": 40.0, "category": "Meeting"},
                    {"number": "103", "name": "Open Design Studio", "layer": "00-FP", "area_m2": 642.0, "perimeter_m": 112.4, "category": "Workspace"},
                    {"number": "104", "name": "Client Lounge", "layer": "00-FP", "area_m2": 148.5, "perimeter_m": 51.6, "category": "Hospitality"},
                    {"number": "105", "name": "Material Library", "layer": "00-FP", "area_m2": 114.0, "perimeter_m": 44.0, "category": "Support"},
                ],
                "furniture": [{"name": r["name"], "count": r["qty"], "category": r["category"]} for r in _DEMO_FFE_SCHEDULE if r["category"] in ("Furniture", "Millwork")],
                "lighting": [{"name": r["name"], "count": r["qty"]} for r in _DEMO_FFE_SCHEDULE if r["category"] == "Lighting"],
                "power_data": [{"name": r["name"], "count": r["qty"]} for r in _DEMO_FFE_SCHEDULE if r["category"] == "Electrical"],
                "walls": {"count": 184, "total_length_m": 412.6},
                "doors_windows": {"doors": 28, "windows": 44},
                "totals": {"total_area_m2": 1185.0, "gross_area_m2": 1420.0, "space_count": 5, "ffe_count": 238, "lighting_count": 167},
                "demo": True,
            }

        if command == "health_check":
            return {
                "score": 88,
                "counts": {"error": 0, "warning": 3, "info": 2},
                "findings": [
                    {"severity": "warning", "code": "UNCLASSIFIED_SYM", "title": "4 furniture symbols on None class", "detail": "Move to 82 STANDARD FURNITURE-new furniture", "uuids": ["demo-lf-01"], "layer": "00-FP"},
                    {"severity": "warning", "code": "MISSING_SKU", "title": "6 FF&E items missing Supplier / Lead Time", "detail": "Fix inline in Data QA & Sync", "uuids": ["demo-ff-01"], "layer": "00-FP"},
                    {"severity": "warning", "code": "OUT_OF_DATE_VP", "title": "2 sheet viewports need updating before PDF publish", "detail": "01-FP / Viewport-1, 04-FFE / Viewport-2", "uuids": ["demo-vp-1"], "layer": "01-FP"},
                    {"severity": "info", "code": "UNUSED_CLASSES", "title": "7 empty consultant DWG classes detected", "detail": "Run Clean Drawing to purge safely", "uuids": [], "layer": "00-FP"},
                ],
                "demo": True,
            }

        if command == "list_dim_standards":
            return {
                "active_standard": "D/DOCK",
                "standards": [
                    {"name": "D/DOCK", "index": -1, "custom": True, "active": True, "used_count": 142},
                    {"name": "ISO", "index": 5, "custom": False, "active": False, "used_count": 4},
                    {"name": "Arch", "index": 1, "custom": False, "active": False, "used_count": 0},
                ],
                "dim_classes": ["Dimension", "82 STANDARD FURNITURE-text & dimensions", "42 INNER WALL FINISH-text & dimensions"],
                "viewports": [
                    {"sheet": "01-FP", "name": "VP-FloorPlan-1F", "uuid": "demo-vp-1", "drawing_number": "01", "drawing_title": "1st Floor Plan", "scale": 50.0, "existing_dims": 24},
                    {"sheet": "02-LP", "name": "VP-Lighting-1F", "uuid": "demo-vp-2", "drawing_number": "02", "drawing_title": "Lighting Plan", "scale": 50.0, "existing_dims": 0},
                    {"sheet": "03-WF", "name": "VP-WallFinish-1F", "uuid": "demo-vp-3", "drawing_number": "03", "drawing_title": "Wall Finish Plan", "scale": 50.0, "existing_dims": 12},
                    {"sheet": "04-FFE", "name": "VP-FFE-Layout", "uuid": "demo-vp-4", "drawing_number": "04", "drawing_title": "FF&E Layout", "scale": 50.0, "existing_dims": 8},
                ],
                "design_layers": [
                    {"name": "00-FP", "scale": 50.0, "object_count": 612, "wall_count": 94, "existing_dims": 18, "reserved": False},
                    {"name": "Lighting plan 1st floor", "scale": 50.0, "object_count": 171, "wall_count": 0, "existing_dims": 0, "reserved": False},
                    {"name": "00 Existing Situation", "scale": 50.0, "object_count": 310, "wall_count": 62, "existing_dims": 0, "reserved": True},
                ],
            }

        if command == "auto_dimension":
            dry = bool(a.get("dry_run", False))
            tlist = a.get("viewports") or a.get("layers") or ["01-FP / VP-FloorPlan-1F"]
            targets = []
            for t in tlist:
                lbl = f"{t['sheet']} / {t['viewport']}" if isinstance(t, dict) else str(t)
                targets.append({
                    "target": lbl, "scale": 50.0,
                    "by_category": {"overall": 2, "wall_chain": 14, "opening_chain": 8 if a.get("include_openings") else 0, "room": 10},
                    "planned": 34 if a.get("include_openings") else 26,
                    "created": 0 if dry else (34 if a.get("include_openings") else 26),
                    "cleared": 0, "errors": 0,
                })
            tot = sum(x["planned"] for x in targets)
            return {
                "mode": a.get("mode", "viewports"), "detail_level": a.get("detail_level", "rooms"),
                "dim_standard": a.get("dim_standard") if a.get("dim_standard") not in (None, "", "auto") else "D/DOCK",
                "dim_class": a.get("dim_class") if a.get("dim_class") not in (None, "", "auto") else "Dimension",
                "include_openings": bool(a.get("include_openings", False)),
                "stagger_short": bool(a.get("stagger_short", True)),
                "dry_run": dry, "targets": targets,
                "total_planned": tot, "total_created": 0 if dry else tot, "total_cleared": 0, "total_errors": 0, "demo": True,
            }

        if command == "list_tag_context":
            return {
                "active_layer": self._active_layer,
                "data_tag_styles": ["LF Tags", "FF Tags", "FFL TAG FLOOR"],
                "tag_symbols": ["WD ID-TAG DDOCK", "M_Wall Tag - 12mm"],
                "record_formats": ["FFE_Spec", "Lighting_Schedule", "Wall_Finish_Data"],
                "classes": self.run_command("list_classes")["classes"],
                "design_layers": [
                    {"name": "00-FP", "scale": 50.0, "active": True, "reserved": False, "counts": {"furniture": 256, "lighting": 4, "walls": 184, "plinths": 24, "electrical": 5}, "total_items": 473, "existing_data_tags": 191},
                    {"name": "Lighting plan 1st floor", "scale": 50.0, "active": False, "reserved": False, "counts": {"furniture": 0, "lighting": 167, "walls": 0, "plinths": 0, "electrical": 0}, "total_items": 167, "existing_data_tags": 0},
                    {"name": "MEP plan", "scale": 50.0, "active": False, "reserved": False, "counts": {"furniture": 0, "lighting": 0, "walls": 0, "plinths": 0, "electrical": 50}, "total_items": 50, "existing_data_tags": 0},
                    {"name": "00 Existing Situation", "scale": 50.0, "active": False, "reserved": True, "counts": {"furniture": 0, "lighting": 0, "walls": 0, "plinths": 0, "electrical": 0}, "total_items": 0, "existing_data_tags": 0},
                ],
                "viewports": [
                    {"sheet": "01-FP", "name": "VP-FloorPlan-1F", "uuid": "demo-vp-1", "drawing_number": "01", "drawing_title": "1st Floor Plan", "scale": 50.0, "existing_tags": 14},
                    {"sheet": "02-LP", "name": "VP-Lighting-1F", "uuid": "demo-vp-2", "drawing_number": "02", "drawing_title": "Lighting Plan", "scale": 50.0, "existing_tags": 0},
                ],
                "categories": [
                    {"id": "furniture", "label": "Furniture", "count": 256, "default_style": "LF Tags", "default_class": "82 STANDARD FURNITURE-text & dimensions"},
                    {"id": "lighting", "label": "Lighting", "count": 171, "default_style": "__studio_badge__", "default_class": "63 LIGHTING-text & dimensions"},
                    {"id": "walls", "label": "Walls", "count": 184, "default_style": "__studio_badge__", "default_class": "42 INNER WALL FINISH-text & dimensions"},
                    {"id": "plinths", "label": "Plinths", "count": 24, "default_style": "FFL TAG FLOOR", "default_class": "43 FLOOR FINISH-TAGS"},
                    {"id": "electrical", "label": "Electrical", "count": 55, "default_style": "__studio_badge__", "default_class": "60 E INSTALLATIONS-text & dimensions"},
                ],
                "total_existing_data_tags": 191,
            }

        if command == "auto_tag_elements":
            dry = bool(a.get("dry_run", False))
            cats = a.get("categories") or ["furniture", "lighting", "walls", "plinths", "electrical"]
            smap = a.get("style_map") or {}
            cmap = a.get("class_map") or {}
            counts = {"furniture": (256, 219), "lighting": (171, 17), "walls": (184, 15), "plinths": (24, 4), "electrical": (55, 13)}
            out_cats = []
            for c in cats:
                fnd, alr = counts.get(c, (10, 0))
                if not a.get("skip_already_tagged", True):
                    alr = 0
                pl = max(0, fnd - alr)
                st = smap.get(c) or ("LF Tags" if c == "furniture" else ("FFL TAG FLOOR" if c == "plinths" else "__studio_badge__"))
                out_cats.append({
                    "category": c, "label": c.capitalize(),
                    "mode": "data_tag" if st in ("LF Tags", "FF Tags", "FFL TAG FLOOR") else "badge",
                    "style_used": st, "class_used": cmap.get(c) or "82 STANDARD FURNITURE-text & dimensions",
                    "found": fnd, "already_tagged": alr, "planned": pl,
                    "created": 0 if dry else pl, "nudged": 0 if dry else max(0, pl // 6),
                    "records_attached": (0 if dry else pl) if a.get("attach_record") else 0,
                    "errors": 0, "uuids": [] if dry else [f"demo-tag-{c}"],
                })
            return {
                "mode": a.get("mode", "design_layer"), "dry_run": dry,
                "layers": a.get("layers") or ["00-FP"],
                "categories": out_cats, "layer_reports": [],
                "total_found": sum(x["found"] for x in out_cats),
                "total_already_tagged": sum(x["already_tagged"] for x in out_cats),
                "total_planned": sum(x["planned"] for x in out_cats),
                "total_created": sum(x["created"] for x in out_cats),
                "total_nudged": sum(x["nudged"] for x in out_cats),
                "total_records_attached": sum(x["records_attached"] for x in out_cats),
                "total_errors": 0, "demo": True,
            }

        if command == "inspect_millwork_3d":
            return {
                "uuid": a.get("uuid") or "demo-mw-3d-001",
                "name": a.get("name") or "Pantry_Credenza_2400",
                "type": "Group",
                "class": "72 MILLWORK-new furniture",
                "classification": "detailed_3d",
                "inferred_typology": "shelving_credenza",
                "bbox3d_mm": [1000.0, 2000.0, 0.0, 3400.0, 2550.0, 2700.0],
                "width_mm": 2400.0,
                "depth_mm": 550.0,
                "height_mm": 2700.0,
                "subcomponent_count": 18,
                "panel_like_count": 16,
                "pio_params": {},
                "subcomponents_sample": [
                    {"uuid": "demo-p1", "type": "Extrude", "class": "06 DETAILS-multiplex V", "size_mm": [18.0, 530.0, 2685.0]},
                    {"uuid": "demo-p2", "type": "Extrude", "class": "06 DETAILS-nautural stone", "size_mm": [2400.0, 570.0, 30.0]},
                ],
                "demo": True,
            }

        if command in ("draw_millwork_section", "section_from_3d"):
            typology = str(a.get("typology") or "shelving_credenza")
            w = float(a.get("width_mm") or 2400.0)
            d = float(a.get("depth_mm") or 550.0)
            h = float(a.get("height_mm") or 2700.0)
            dry = bool(a.get("dry_run", False))
            raw_views = a.get("views") or "full_package"
            if raw_views in ("full_package", "all"):
                vlist = ["plan_section", "front_elevation", "vertical_section"]
            elif isinstance(raw_views, str):
                vlist = [raw_views]
            else:
                vlist = list(raw_views)
            n_bays = max(1, min(6, int(round((w - 36.0) / 600.0))))
            cw = round((w - 36.0 - (n_bays - 1) * 18.0) / n_bays, 1)
            views_out = {
                v: {
                    "view": v,
                    "group_name": f"MW_{typology}_{v}_{int(w)}x{int(h if v != 'plan_section' else d)}",
                    "group_uuid": None if dry else f"demo-mw-{v}",
                    "objects_created": 0 if dry else (34 if v == "vertical_section" else 28),
                    "dimensions_created": 0 if dry else (9 if v == "plan_section" else 7),
                    "panel_count": 14 if v == "plan_section" else 18,
                    "primitive_count": 32,
                    "dimension_count": 8,
                    "warnings": [],
                }
                for v in vlist
            }
            return {
                "dry_run": dry,
                "strategy": "parametric_from_3d_envelope" if command == "section_from_3d" else "parametric",
                "typology": typology,
                "width_mm": w,
                "depth_mm": d,
                "height_mm": h,
                "bays": [{"index": i + 1, "type": "drawers" if i == 0 else "door", "clear_width_mm": cw, "doors": 1} for i in range(n_bays)],
                "views": views_out,
                "total_objects": 0 if dry else sum(v["objects_created"] for v in views_out.values()),
                "total_dimensions": 0 if dry else sum(v["dimensions_created"] for v in views_out.values()),
                "demo": True,
            }

        if command == "ffe_schedule":
            sheet_used = str(a.get("sheet_layer") or "S-401 FF&E Plan")
            rows = []
            for r in _DEMO_FFE_SCHEDULE:
                loc = ", ".join(r.get("rooms") or []) if isinstance(r.get("rooms"), list) else str(r.get("rooms") or "")
                w_m, d_m, h_m = r.get("width_mm"), r.get("depth_mm"), r.get("height_mm")
                dims = f"{w_m}×{d_m}" + (f"×{h_m}" if h_m else "") + " mm" if (w_m and d_m) else ""
                rows.append({
                    **r,
                    "item_name": r.get("item_name") or r.get("name") or "",
                    "rooms": loc,
                    "placement_location": loc,
                    "tags": r.get("tags") or r.get("code") or "",
                    "dimensions": dims,
                    "snap_b64": "",
                    "layer": ", ".join(r.get("layers") or []) if isinstance(r.get("layers"), list) else str(r.get("layer") or "00-FP"),
                })
            # Include one realistic partially-unfilled item so users can test manual editing
            rows.append({
                "code": "", "category": "Loose Furniture", "item_name": "",
                "description": "", "rooms": "104 Client Lounge", "placement_location": "104 Client Lounge",
                "tags": "", "dimensions": "950×820×760 mm", "snap_b64": "",
                "layer": "00-FP", "class": "82 STANDARD FURNITURE-new furniture",
                "width_mm": 950, "depth_mm": 820, "height_mm": 760, "qty": 2,
                "manufacturer": "", "supplier": "", "sku": "", "phase": "Proposed",
                "finish": "", "unit_cost": None, "total_cost": None, "notes": "",
                "uuids": ["demo-lf-blank"], "has_record": False,
            })
            by_cat_map: dict[str, dict[str, Any]] = {}
            for r in rows:
                ce = by_cat_map.setdefault(r["category"], {"category": r["category"], "unique_types": 0, "total_qty": 0, "total_cost": 0.0})
                ce["unique_types"] += 1
                ce["total_qty"] += r["qty"]
                ce["total_cost"] += r["qty"] * (r["unit_cost"] or 0.0)
            return {
                "unique_types": len(rows),
                "total_instances": sum(r["qty"] for r in rows),
                "sheet_layer_used": sheet_used,
                "sheet_layers_available": ["S-101 General Arrangement", "S-201 Reflected Ceiling", "S-301 Interior Elevations", "S-401 FF&E Plan"],
                "schedule": rows,
                "by_category": list(by_cat_map.values()),
                "by_room": [
                    {"room": "101 Reception", "layer": "00-FP", "code": "FF-01", "category": "Millwork", "item_name": "Custom Reception Desk", "dimensions": "3600×850×1050 mm", "qty": 1},
                    {"room": "102 Boardroom", "layer": "00-FP", "code": "LF-02", "category": "Furniture", "item_name": "HAY CPH30 Conference Table", "dimensions": "4200×1200×740 mm", "qty": 3},
                ],
                "data_health": {"completeness_pct": 85.7, "untagged_count": 1, "missing_sku_count": 2, "unassigned_room_count": 0, "untagged_uuids": ["demo-lf-blank"], "unassigned_uuids": []},
                "demo": True,
            }

        if command == "room_finish_takeoff":
            only_layers = set(a.get("layers") or [])
            all_rooms = [
                {"number": "101", "name": "Reception & Coffee Bar", "layer": "00-FP", "area_m2": 184.5, "perimeter_m": 58.2, "ceiling_height_m": 3.2, "wall_area_m2": 186.2, "floor_finish": "FL01 — Smoked Oak", "wall_finish": "WF01 — Lime Plaster", "ceiling_finish": "CF01 — Acoustic Baffle", "baseboard_finish": "PL01 — 80mm Shadow Plinth", "missing_finishes": [], "uuid": "demo-sp-101"},
                {"number": "102", "name": "Boardroom", "layer": "00-FP", "area_m2": 96.0, "perimeter_m": 40.0, "ceiling_height_m": 3.2, "wall_area_m2": 128.0, "floor_finish": "FL01 — Smoked Oak", "wall_finish": "WF01 — Lime Plaster", "ceiling_finish": "CF02 — Acoustic Spray", "baseboard_finish": "PL01 — 80mm Shadow Plinth", "missing_finishes": [], "uuid": "demo-sp-102"},
                {"number": "103", "name": "Open Design Studio", "layer": "00-FP", "area_m2": 642.0, "perimeter_m": 112.4, "ceiling_height_m": 3.2, "wall_area_m2": 359.7, "floor_finish": "FL02 — Bolon Vinyl", "wall_finish": "WF01 — Lime Plaster", "ceiling_finish": "CF02 — Acoustic Spray", "baseboard_finish": "PL01 — 80mm Shadow Plinth", "missing_finishes": [], "uuid": "demo-sp-103"},
            ]
            filt_rooms = [r for r in all_rooms if not only_layers or r["layer"] in only_layers]
            return {
                "rooms_count": len(filt_rooms), "rollup_count": 4,
                "total_floor_area_m2": round(sum(r["area_m2"] for r in filt_rooms), 2),
                "total_wall_area_m2": round(sum(r["wall_area_m2"] for r in filt_rooms), 2),
                "source_layer_kind": "design_layers",
                "design_layers_scanned": sorted(only_layers) if only_layers else ["00-FP", "01-RCP", "02-Lighting"],
                "data_health": {"rooms_count": len(filt_rooms), "rooms_complete": len(filt_rooms), "rooms_missing_finishes": 0, "completeness_pct": 100.0, "missing_uuids": []},
                "rollup": [
                    {"finish_type": "Floor", "finish_code": "FL01 — Smoked Oak Herringbone", "rooms_count": 2, "rooms": "101 Reception, 102 Boardroom", "total_area_m2": 280.5, "total_length_m": 0.0},
                    {"finish_type": "Floor", "finish_code": "FL02 — Bolon Woven Vinyl", "rooms_count": 1, "rooms": "103 Open Design Studio", "total_area_m2": 642.0, "total_length_m": 0.0},
                    {"finish_type": "Wall", "finish_code": "WF01 — Acoustic Lime Plaster", "rooms_count": 3, "rooms": "101, 102, 103", "total_area_m2": 673.9, "total_length_m": 0.0},
                    {"finish_type": "Baseboard", "finish_code": "PL01 — Flush Shadow Gap Plinth 80mm", "rooms_count": 3, "rooms": "101, 102, 103", "total_area_m2": 0.0, "total_length_m": 210.6},
                ],
                "rooms": filt_rooms,
                "demo": True,
            }

        if command == "sync_schedule_edits":
            dry_run = bool(a.get("dry_run", True))
            edits = a.get("edits") or []
            actions = []
            warnings = []
            for ed in edits:
                ch = ed.get("changes") or {}
                lbl = ed.get("row_label") or ed.get("old_code") or "Row"
                if "dimensions" in ch:
                    warnings.append(f"{lbl}: Dimensions change is schedule-only (will not resize CAD geometry).")
                for fk, nv in ch.items():
                    if fk == "dimensions":
                        continue
                    actions.append({
                        "row": lbl,
                        "field": fk,
                        "before": str(ed.get("old_code") if fk == "code" else ""),
                        "after": str(nv or ""),
                        "target": f"Demo Preview · DDOCK_FFE_Data.{fk}",
                    })
            return {
                "dry_run": dry_run,
                "kind": a.get("kind") or "ffe",
                "actions_count": len(actions),
                "applied_count": 0 if dry_run else len(actions),
                "skipped_count": 0,
                "actions": actions,
                "cross_refs": [],
                "warnings": warnings,
                "demo": True,
            }

        if command == "boq_takeoff":
            items = [
                {"section": "01 Architectural", "code": "ARC-W01", "description": "Interior Partition Walls — 22 PARTITION-new (14 walls, 68.4 lm)", "unit": "m²", "qty": 218.88, "waste_pct": 5.0, "unit_rate": 145.0, "source": "Design Layers"},
                {"section": "01 Architectural", "code": "ARC-S01", "description": "Raised Acoustic Floor Slab (3 elements)", "unit": "m²", "qty": 922.5, "waste_pct": 5.0, "unit_rate": 92.0, "source": "Design Layers"},
                {"section": "02 Openings", "code": "OP-01", "description": "Door 1000 × 2300 · Fire 30 min", "unit": "pcs", "qty": 8, "waste_pct": 0.0, "unit_rate": 1250.0, "source": "Design Layers"},
                {"section": "02 Openings", "code": "OP-02", "description": "Acoustic Glass Partition Door 950 × 2600", "unit": "pcs", "qty": 6, "waste_pct": 0.0, "unit_rate": 1850.0, "source": "Design Layers"},
                {"section": "03 Finishes", "code": "FIN-01", "description": "Floor — FL01 Smoked Oak Herringbone", "unit": "m²", "qty": 280.5, "waste_pct": 10.0, "unit_rate": 135.0, "source": "Design Layers"},
                {"section": "03 Finishes", "code": "FIN-02", "description": "Floor — FL02 Bolon Woven Vinyl", "unit": "m²", "qty": 642.0, "waste_pct": 10.0, "unit_rate": 88.0, "source": "Design Layers"},
                {"section": "03 Finishes", "code": "FIN-03", "description": "Wall — WF01 Acoustic Lime Plaster", "unit": "m²", "qty": 673.9, "waste_pct": 10.0, "unit_rate": 64.0, "source": "Design Layers"},
                {"section": "03 Finishes", "code": "FIN-04", "description": "Baseboard — PL01 Flush Shadow Gap Plinth 80mm", "unit": "lm", "qty": 210.6, "waste_pct": 10.0, "unit_rate": 28.0, "source": "Design Layers"},
                {"section": "04 FF&E & Millwork", "code": "FF-01", "description": "Custom Reception Desk · 3600×850×1050 mm · Smoked Oak / Travertine", "unit": "pcs", "qty": 1, "waste_pct": 0.0, "unit_rate": 14800.0, "source": "Sheet A-201"},
                {"section": "04 FF&E & Millwork", "code": "LF-02", "description": "HAY CPH30 Conference Table · 4200×1200×740 mm · Linoleum Black / Oak", "unit": "pcs", "qty": 3, "waste_pct": 0.0, "unit_rate": 3200.0, "source": "Sheet A-201"},
                {"section": "04 FF&E & Millwork", "code": "LF-03", "description": "Vitra ID Trim Task Chair · 700×700×1050 mm · Charcoal Mesh", "unit": "pcs", "qty": 48, "waste_pct": 0.0, "unit_rate": 790.0, "source": "Sheet A-201"},
                {"section": "04 FF&E & Millwork", "code": "LT-01", "description": "Flos Arrangements Linear Pendant · 2400×60×60 mm · Matte Black", "unit": "pcs", "qty": 12, "waste_pct": 0.0, "unit_rate": 1450.0, "source": "Sheet A-201"},
            ]
            return {
                "doc_name": "DDOCK_HQ_Amsterdam_FD.vwx",
                "item_count": len(items),
                "items": items,
                "sections": [],
                "vw_reports": [
                    {"name": "Room Finish Schedule", "category": "finishes", "rows": 14, "cols": 6, "has_database": True, "placed": True},
                    {"name": "Door & Hardware Schedule", "category": "openings", "rows": 18, "cols": 7, "has_database": True, "placed": False},
                ],
                "demo": True,
            }

        if command == "import_vw_report":
            rname = str(a.get("name") or "VW Report")
            return {
                "name": rname,
                "headers": ["Code", "Description", "Unit", "Qty", "Unit Rate"],
                "item_count": 2,
                "items": [
                    {"section": f"00 VW Report · {rname}", "code": "RPT-01", "description": f"{rname} — Acoustic Timber Ceiling Baffles", "unit": "m²", "qty": 184.5, "waste_pct": 0.0, "unit_rate": 165.0, "source": f"VW Report: {rname}"},
                    {"section": f"00 VW Report · {rname}", "code": "RPT-02", "description": f"{rname} — Flush Shadow Gap Plinth", "unit": "lm", "qty": 124.0, "waste_pct": 0.0, "unit_rate": 32.0, "source": f"VW Report: {rname}"},
                ],
                "demo": True,
            }

        if command == "joinery_schedule":
            return {
                "total_units": 6,
                "schedule": [
                    {"code": "MW-01", "kind": "Reception Counter", "name": "Fluted Oak Reception Desk", "room": "101 Reception", "layer": "00-FP", "width_mm": 3600, "depth_mm": 850, "height_mm": 1050, "finish": "Smoked Oak / Travertine", "hardware": "Blum Legrabox", "qty": 1, "uuids": ["demo-ff-01"]},
                    {"code": "MW-02", "kind": "Pantry Cabinet", "name": "Coffee Bar Base & Wall Units", "room": "101 Reception", "layer": "00-FP", "width_mm": 2800, "depth_mm": 620, "height_mm": 2400, "finish": "Matte Warm Grey Fenix", "hardware": "Quooker + Soft-Close", "qty": 2, "uuids": ["demo-ff-02"]},
                    {"code": "MW-03", "kind": "Storage Wall", "name": "Acoustic Locker & Sample Wall", "room": "105 Material Library", "layer": "00-FP", "width_mm": 4800, "depth_mm": 500, "height_mm": 2700, "finish": "Natural Birch Veneer", "hardware": "Push-to-Open", "qty": 3, "uuids": ["demo-ff-03"]},
                ],
                "demo": True,
            }

        if command == "list_spaces":
            only_layers = set(a.get("layers") or [])
            if a.get("layer"):
                only_layers.add(str(a["layer"]))
            all_sp = [
                {"number": "101", "name": "Reception & Coffee Bar", "layer": "00-FP", "area_m2": 184.5, "perimeter_m": 58.2, "uuid": "demo-sp-101"},
                {"number": "102", "name": "Boardroom", "layer": "00-FP", "area_m2": 96.0, "perimeter_m": 40.0, "uuid": "demo-sp-102"},
                {"number": "103", "name": "Open Design Studio", "layer": "00-FP", "area_m2": 642.0, "perimeter_m": 112.4, "uuid": "demo-sp-103"},
                {"number": "104", "name": "Client Lounge", "layer": "00-FP", "area_m2": 148.5, "perimeter_m": 51.6, "uuid": "demo-sp-104"},
                {"number": "105", "name": "Material Library", "layer": "00-FP", "area_m2": 114.0, "perimeter_m": 44.0, "uuid": "demo-sp-105"},
            ]
            filt_sp = [s for s in all_sp if not only_layers or s["layer"] in only_layers]
            return {
                "count": len(filt_sp),
                "source_layer_kind": "design_layers",
                "design_layers_scanned": sorted(only_layers) if only_layers else ["00-FP"],
                "spaces": filt_sp,
            }

        if command == "list_openings":
            return {
                "count": 4,
                "openings": [
                    {"id": "D-01", "kind": "door", "layer": "00-FP", "width": 1000.0, "height": 2400.0, "fire_rating": "30 min", "uuid": "demo-d-01"},
                    {"id": "D-02", "kind": "door", "layer": "00-FP", "width": 930.0, "height": 2400.0, "fire_rating": "Acoustic 42dB", "uuid": "demo-d-02"},
                    {"id": "W-01", "kind": "window", "layer": "00-FP", "width": 2400.0, "height": 2600.0, "fire_rating": "—", "uuid": "demo-w-01"},
                    {"id": "W-02", "kind": "window", "layer": "00-FP", "width": 1800.0, "height": 2600.0, "fire_rating": "—", "uuid": "demo-w-02"},
                ],
            }

        if command == "list_worksheets":
            return {"count": 2, "worksheets": [{"name": "FF&E Schedule", "rows": 8, "cols": 10}, {"name": "Room Finish Legend", "rows": 6, "cols": 6}]}

        if command == "read_worksheet":
            return {"name": a.get("name") or "FF&E Schedule", "rows": 3, "cols": 4, "table": [["Code", "Item", "Room", "Qty"], ["LF-01", "Vitra Grand Repos", "101 Reception", "12"], ["LT-01", "Flos Linear Pendant", "102 Boardroom", "18"]]}

        if command == "record_qa_audit":
            rec = a.get("record_name") or "FFE_Spec"
            return {
                "active_record": rec,
                "object_count": 24, "data_tags_count": 191,
                "completeness_pct": 84.5, "blank_field_count": 9, "issues_count": 3,
                "formats": [
                    {"name": "FFE_Spec", "count": 24, "fields_count": 6},
                    {"name": "Lighting_Schedule", "count": 18, "fields_count": 5},
                ],
                "field_stats": [
                    {"field": "Code", "filled": 24, "blank": 0, "fill_pct": 100.0},
                    {"field": "Manufacturer", "filled": 23, "blank": 1, "fill_pct": 95.8},
                    {"field": "SKU", "filled": 21, "blank": 3, "fill_pct": 87.5},
                    {"field": "Supplier", "filled": 20, "blank": 4, "fill_pct": 83.3},
                    {"field": "Lead Time", "filled": 23, "blank": 1, "fill_pct": 95.8},
                ],
                "issues": [
                    {"uuid": "demo-lf-01", "name": "Vitra Grand Repos Lounge Chair", "layer": "00-FP", "class": "82 STANDARD FURNITURE-new furniture", "blank_fields": ["Supplier", "SKU"]},
                    {"uuid": "demo-ff-01", "name": "Custom Reception Desk", "layer": "00-FP", "class": "72 MILLWORK-custom", "blank_fields": ["Lead Time"]},
                    {"uuid": "demo-el-01", "name": "Bachmann Floorbox", "layer": "MEP plan", "class": "60 E INSTALLATIONS-e installation", "blank_fields": ["Supplier"]},
                ],
                "demo": True,
            }

        if command == "export_record_table":
            rec = a.get("record_name") or "FFE_Spec"
            return {
                "record_name": rec,
                "columns": ["VW_UUID", "Layer", "Class", "Object", "Code", "SKU", "Supplier", "Lead Time"],
                "record_fields": ["Code", "SKU", "Supplier", "Lead Time"],
                "row_count": 2,
                "rows": [
                    ["demo-lf-01", "00-FP", "82 STANDARD FURNITURE-new furniture", "Vitra Grand Repos", "LF-01", "VIT-GR-210", "", "6 wks"],
                    ["demo-ff-01", "00-FP", "72 MILLWORK-custom", "Custom Reception Desk", "FF-01", "MW-REC-01", "Van Dijk", ""],
                ],
            }

        if command == "sync_record_updates":
            rows = a.get("rows") or []
            dry = bool(a.get("dry_run", False))
            changes = [{"uuid": r.get("uuid", "demo"), "layer": "00-FP", "object": "Demo Object", "field": k, "old": "", "new": str(v)} for r in rows for k, v in (r.get("fields") or {}).items()]
            return {
                "record_name": a.get("record_name") or "FFE_Spec", "dry_run": dry,
                "rows_checked": len(rows), "changes_count": len(changes),
                "objects_affected": len(rows), "objects_updated": 0 if dry else len(rows),
                "missing_uuids": [], "skipped_reserved": [], "unattached": [], "errors": [],
                "changes": changes, "demo": True,
            }

        if command == "vp_list":
            return {
                "layer": a.get("layer") or "01-FP",
                "viewports": [
                    {"uuid": "demo-vp-1", "name": "VP-FloorPlan-1F", "scale": 50.0, "view": "top_plan", "render_mode": "wireframe", "out_of_date": True, "drawing_number": "01", "drawing_title": "1st Floor Plan"},
                ],
            }

        if command in ("get_title_blocks", "get_title_block_data"):
            return {
                "project_data": {"Project Name": "JOAN HQ Amsterdam (Demo)", "Client": "JOAN", "Project Number": "DD-2026-041"},
                "sheet_data": {"Revision": "Rev B", "Date": "2026-12-07", "Status": "Final Design", "Drawn By": "D/DOCK"},
                "sheets": [
                    {"layer": "01-FP", "sheet_number": "01-FP", "sheet_title": "1st Floor Plan", "revision": "Rev B", "date": "2026-12-07", "status": "Final Design", "drawn_by": "D/DOCK"},
                    {"layer": "02-LP", "sheet_number": "02-LP", "sheet_title": "Lighting Plan", "revision": "Rev B", "date": "2026-12-07", "status": "Final Design", "drawn_by": "D/DOCK"},
                ],
            }

        if command in ("focus_objects", "select_objects"):
            uuids = a.get("uuids") or []
            return {"selected": len(uuids), "layer": a.get("layer") or self._active_layer, "missing": [], "demo": True}

        if command == "update_viewports":
            return {"updated": 2, "demo": True}

        if command in ("update_title_blocks", "update_title_block_data"):
            return {"updated_sheets": len(a.get("sheet_updates") or a.get("sheets") or ["01-FP", "02-LP"]), "demo": True}

        if command in ("class_usage", "layer_census", "class_style_audit", "color_scan", "text_census"):
            return {"audit": command, "demo": True, "summary": "Demo sandbox audit snapshot", "count": 13}

        return {"ok": True, "command": command, "demo": True}
