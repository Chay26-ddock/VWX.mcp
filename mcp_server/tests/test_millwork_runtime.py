"""Comprehensive tests for the Architectural Millwork & Joinery Section Engine.

Covers:
  - Pure joinery math (zero concentric offset boxes, exact width conservation,
    door reveal/standoff tolerances, hollow boxed pilasters, plinth X-battens,
    overhanging worktops, recessed shelves, ceiling scribe, banquette cushions & table)
  - All 5 typologies & all 3 orthographic views (+ aligned full_package)
  - Document unit scaling (mm vs meters)
  - 3D inspection & section_from_3d (detailed multi-part 3D slicing vs conceptual 3D mass)
  - Safety rails (reserved layer 00 Existing Situation blocked, dry_run non-mutating)
  - MCP tool wrappers, vw_standards(topic="millwork"), and Studio Panel endpoints
"""

from __future__ import annotations

import ast
import importlib.util
import sys
import types
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from vectorworks_mcp import client as client_mod
from vectorworks_mcp.demo_bridge import DemoVWClient
from vectorworks_mcp.server import REGISTERED_TOOLS
from vectorworks_mcp.web_ui import create_web_app

RUNTIME = Path(__file__).resolve().parents[2] / "vw_runtime"


class FakeMillworkVS(types.ModuleType):
    """Minimal stand-in for Vectorworks `vs` supporting 2D/3D objects, groups, dims & units."""

    def __init__(self, upi: float = 25.4, unit_mark: str = "mm") -> None:
        super().__init__("vs")
        self.upi = upi
        self.unit_mark = unit_mark
        self.calls: list[tuple[Any, ...]] = []
        self.objs: dict[int, dict[str, Any]] = {}
        self.next_h = 0
        self.last: int | None = None
        self.active_layer = "02-Millwork"
        self.active_class = "None"
        self.classes = ["None", "72 MILLWORK-new furniture"]
        self.resources = {"ISO-02 Dashed": 5, "WoodSection": 9}
        self.group_depth = 0
        self._group_children: list[list[int]] = []

    def new(self, t: int, bbox: tuple[float, float, float, float], **extra: Any) -> int:
        self.next_h += 1
        h = self.next_h
        self.objs[h] = {
            "t": t,
            "b": bbox,
            "class": self.active_class,
            "layer": self.active_layer,
            "name": "",
            "selected": False,
            **extra,
        }
        self.last = h
        if self._group_children:
            self._group_children[-1].append(h)
        return h

    def GetUnits(self):  # noqa: N802
        return (1, 0, 0, self.upi, self.unit_mark, "sq m")

    def ActLayer(self):  # noqa: N802
        return self.active_layer

    def GetLName(self, h):  # noqa: N802
        return str(h)

    def Layer(self, name):  # noqa: N802
        self.active_layer = str(name)
        self.calls.append(("Layer", name))

    def GetLayerByName(self, name):  # noqa: N802
        return str(name)

    def ActiveClass(self):  # noqa: N802
        return self.active_class

    def NameClass(self, name):  # noqa: N802
        name = str(name)
        if name not in self.classes:
            self.classes.append(name)
        self.active_class = name

    def ClassNum(self):  # noqa: N802
        return len(self.classes)

    def ClassList(self, idx):  # noqa: N802
        return self.classes[idx - 1]

    def Name2Index(self, name):  # noqa: N802
        return self.resources.get(str(name), 0)

    def LNewObj(self):  # noqa: N802
        return self.last

    def GetObjectUuid(self, h):  # noqa: N802
        return f"uuid-{h}"

    def GetObjectByUuid(self, u):  # noqa: N802
        try:
            h = int(str(u).split("-")[1])
        except Exception:
            return None
        return h if h in self.objs else None

    def GetObject(self, name):  # noqa: N802
        for h, o in self.objs.items():
            if o.get("name") == name:
                return h
        return None

    def GetType(self, h):  # noqa: N802
        return self.objs[h]["t"]

    def GetTypeN(self, h):  # noqa: N802
        return self.objs[h]["t"]

    def GetClass(self, h):  # noqa: N802
        return self.objs[h].get("class", "None")

    def SetClass(self, h, cls):  # noqa: N802
        self.objs[h]["class"] = str(cls)

    def GetName(self, h):  # noqa: N802
        return self.objs[h].get("name", "")

    def SetName(self, h, name):  # noqa: N802
        self.objs[h]["name"] = str(name)

    def GetBBox(self, h):  # noqa: N802
        x1, y1, x2, y2 = self.objs[h]["b"]
        return (x1, y2), (x2, y1)

    def GetBBox3D(self, h):  # noqa: N802
        b3 = self.objs[h].get("b3")
        if b3:
            return b3
        x1, y1, x2, y2 = self.objs[h]["b"]
        z1, z2 = self.objs[h].get("z", (0.0, 0.0))
        return (x1, y1, z1, x2, y2, z2)

    def Get3DInfo(self, h):  # noqa: N802
        x1, y1, x2, y2 = self.objs[h]["b"]
        z1, z2 = self.objs[h].get("z", (0.0, 0.0))
        return (y2 - y1, x2 - x1, z2 - z1)

    def Get3DCntr(self, h):  # noqa: N802
        x1, y1, x2, y2 = self.objs[h]["b"]
        z1, z2 = self.objs[h].get("z", (0.0, 0.0))
        return ((x1 + x2) * 0.5, (y1 + y2) * 0.5), (z1 + z2) * 0.5

    def FSActLayer(self):  # noqa: N802
        for h, o in self.objs.items():
            if o.get("selected"):
                return h
        return None

    def FInGroup(self, h):  # noqa: N802
        kids = self.objs[h].get("children") or []
        return kids[0] if kids else None

    def NextObj(self, h):  # noqa: N802
        return self.objs[h].get("next")

    def NumRecords(self, h):  # noqa: N802
        return 0

    def Rect(self, a, b):  # noqa: N802
        bb = (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))
        self.calls.append(("Rect", bb))
        self.new(3, bb)

    def RRect(self, a, b, rad):  # noqa: N802
        bb = (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))
        self.calls.append(("RRect", bb, rad))
        self.new(13, bb, rad=rad)

    def Oval(self, a, b):  # noqa: N802
        bb = (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))
        self.calls.append(("Oval", bb))
        self.new(4, bb)

    def MoveTo(self, pt):  # noqa: N802
        self._pen = pt

    def LineTo(self, pt):  # noqa: N802
        p1 = getattr(self, "_pen", (0.0, 0.0))
        bb = (min(p1[0], pt[0]), min(p1[1], pt[1]), max(p1[0], pt[0]), max(p1[1], pt[1]))
        self.calls.append(("Line", p1, pt))
        self.new(2, bb, p1=p1, p2=pt)

    def BeginPoly(self):  # noqa: N802
        self._poly_pts: list[tuple[float, float]] = []

    def AddPoint(self, pt):  # noqa: N802
        self._poly_pts.append(pt)

    def EndPoly(self):  # noqa: N802
        xs = [p[0] for p in self._poly_pts]
        ys = [p[1] for p in self._poly_pts]
        bb = (min(xs), min(ys), max(xs), max(ys))
        self.calls.append(("Poly", list(self._poly_pts)))
        self.new(5, bb, pts=list(self._poly_pts))

    def TextOrigin(self, pt):  # noqa: N802
        self._text_pt = pt

    def CreateText(self, s):  # noqa: N802
        pt = getattr(self, "_text_pt", (0.0, 0.0))
        self.calls.append(("Text", pt, s))
        self.new(10, (pt[0], pt[1], pt[0] + 10.0, pt[1] + 10.0), text=s)

    def LinearDim(self, p1, p2, off, dt, *rest):  # noqa: N802
        self.calls.append(("LinearDim", p1, p2, off, dt))
        bb = (min(p1[0], p2[0]), min(p1[1], p2[1]), max(p1[0], p2[0]), max(p1[1], p2[1]))
        self.new(63, bb, p1=p1, p2=p2, off=off, dt=dt)

    def BeginGroup(self):  # noqa: N802
        self.group_depth += 1
        self._group_children.append([])

    def EndGroup(self):  # noqa: N802
        self.group_depth = max(0, self.group_depth - 1)
        kids = self._group_children.pop() if self._group_children else []
        if kids:
            xs1 = [self.objs[k]["b"][0] for k in kids]
            ys1 = [self.objs[k]["b"][1] for k in kids]
            xs2 = [self.objs[k]["b"][2] for k in kids]
            ys2 = [self.objs[k]["b"][3] for k in kids]
            bb = (min(xs1), min(ys1), max(xs2), max(ys2))
        else:
            bb = (0.0, 0.0, 0.0, 0.0)
        self.new(11, bb, children=kids)

    # Attribute setters (no-ops recording into obj dict)
    def SetFPat(self, h, v):  # noqa: N802
        self.objs[h]["fpat"] = v

    def SetFillFore(self, h, rgb):  # noqa: N802
        self.objs[h]["fill_rgb"] = rgb

    def SetFillBack(self, h, rgb):  # noqa: N802
        self.objs[h]["fill_back_rgb"] = rgb

    def SetPenFore(self, h, rgb):  # noqa: N802
        self.objs[h]["pen_rgb"] = rgb

    def SetPenBack(self, h, rgb):  # noqa: N802
        self.objs[h]["pen_back_rgb"] = rgb

    def SetLW(self, h, lw):  # noqa: N802
        self.objs[h]["lw"] = lw

    def SetLSN(self, h, ls):  # noqa: N802
        self.objs[h]["ls"] = ls

    def SetTextSize(self, h, a, b, sz):  # noqa: N802
        self.objs[h]["text_size"] = sz

    def SetTextJust(self, h, j):  # noqa: N802
        self.objs[h]["text_just"] = j

    def SetTextVerticalAlign(self, h, v):  # noqa: N802
        self.objs[h]["text_valign"] = v

    def SetTextStyle(self, h, a, b, st):  # noqa: N802
        self.objs[h]["text_style"] = st

    def SetObjEndMarker(self, *args):  # noqa: N802
        return True

    def GetDefaultEndMarker(self):  # noqa: N802
        return (True, 0, 15, 0.125, 0.0625, 0, 0.0)

    def ReDrawAll(self):  # noqa: N802
        pass


def _load_millwork_runtime(fake_vs: FakeMillworkVS):
    """Load vw_utils and millwork_engine fresh against `fake_vs`."""
    saved = {k: sys.modules.get(k) for k in ("vs", "vw_utils", "millwork_engine")}
    sys.modules["vs"] = fake_vs
    for mod_name in ("vw_utils", "millwork_engine"):
        sys.modules.pop(mod_name, None)
        spec = importlib.util.spec_from_file_location(mod_name, RUNTIME / f"{mod_name}.py")
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = mod
        spec.loader.exec_module(mod)
    return sys.modules["millwork_engine"], saved


def _restore_modules(saved: dict[str, Any]) -> None:
    for k, v in saved.items():
        if v is None:
            sys.modules.pop(k, None)
        else:
            sys.modules[k] = v


def test_millwork_engine_python39_compatible_and_stdlib_only():
    """vw_runtime/millwork_engine.py must parse cleanly with Python 3.9 syntax & stdlib-only imports."""
    src = (RUNTIME / "millwork_engine.py").read_text(encoding="utf-8")
    tree = ast.parse(src, feature_version=(3, 9))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name in ("math", "vs", "vw_utils")
        elif isinstance(node, ast.ImportFrom):
            assert node.module in ("vw_utils", None)


def test_plan_section_has_zero_concentric_offset_rings_and_exact_width_conservation():
    """Verify plan section builds discrete butt-jointed panels with exact clear widths & door reveals."""
    fake = FakeMillworkVS()
    mw, saved = _load_millwork_runtime(fake)
    try:
        res = mw.cmd_draw_millwork_section({
            "typology": "base_cabinet",
            "width_mm": 2400.0,
            "depth_mm": 600.0,
            "height_mm": 900.0,
            "views": ["plan_section"],
            "bays": [
                {"type": "drawers", "width": 600, "drawer_count": 3},
                {"type": "door", "width": 600, "hinge": "left"},
                {"type": "double_door", "width": 1200},
            ],
            "dry_run": True,
        })
        assert res["dry_run"] is True
        assert fake.objs == {}  # dry_run must not mutate VW document

        pv = res["views"]["plan_section"]
        rects = [p for p in pv["primitives"] if p["k"] == "rect"]

        # 1. ANTI-OFFSET CHECK: NO single rectangle may span both full width AND full depth!
        for r in rects:
            rw = r["x2"] - r["x1"]
            rh = r["y2"] - r["y1"]
            assert not (rw > 2000.0 and rh > 450.0), f"Found forbidden concentric/hollow full-box rect: {r}"

        # 2. Exact width conservation: left gable + clear bays + dividers + right gable == 2400.0 mm
        gables_and_divs = [r for r in rects if r["role"] in ("left_gable", "right_gable") or r["role"].startswith("divider_")]
        assert len(gables_and_divs) == 4  # 2 outer gables + 2 internal dividers for 3 bays
        board_sum = sum(r["x2"] - r["x1"] for r in gables_and_divs)
        clear_sum = sum(b["clear_width_mm"] for b in res["bays"])
        assert abs((board_sum + clear_sum) - 2400.0) < 0.01

        # 3. Back panel is rebated BETWEEN gables (not wrapping outside) with rear scribing void
        backs = [r for r in rects if r["role"] == "back_panel"]
        assert len(backs) == 1
        bk = backs[0]
        assert bk["x1"] == pytest.approx(18.0, abs=0.05)
        assert bk["x2"] == pytest.approx(2382.0, abs=0.05)
        assert (bk["y2"] - bk["y1"]) == pytest.approx(9.0, abs=0.05)
        assert (600.0 - bk["y2"]) == pytest.approx(10.0, abs=0.05)  # 10 mm rear wall scribing void

        # 4. Separate front door & drawer leaves with exact 3 mm reveal gap & 2 mm bumper standoff
        fronts = sorted(
            [r for r in rects if r["role"].startswith(("door_leaf_", "drawer_front_"))],
            key=lambda x: x["x1"],
        )
        assert len(fronts) == 4  # 1 drawer + 1 single door + 2 double-door leaves
        for a, b in zip(fronts, fronts[1:]):
            assert (b["x1"] - a["x2"]) == pytest.approx(3.0, abs=0.05)
        # Carcass front is 18 mm door + 2 mm standoff = 20 mm from y=0
        left_gable = next(r for r in rects if r["role"] == "left_gable")
        assert left_gable["y1"] == pytest.approx(20.0, abs=0.05)
    finally:
        _restore_modules(saved)


def test_hollow_pilasters_and_inset_doors():
    """Boxed pilasters >= 40 mm render as 4 discrete boards (like wire-chase pillars), and inset doors sit inside bays."""
    fake = FakeMillworkVS()
    mw, saved = _load_millwork_runtime(fake)
    try:
        res = mw.cmd_draw_millwork_section({
            "typology": "tall_cabinet",
            "width_mm": 2200.0,
            "depth_mm": 600.0,
            "height_mm": 2400.0,
            "views": ["plan_section"],
            "spec": {"end_pilaster_w": 80.0, "door_overlay": "inset", "reveal_gap": 3.0},
            "dry_run": True,
        })
        prims = res["views"]["plan_section"]["primitives"]
        pilaster_parts = [p for p in prims if p["role"].startswith(("left_pilaster_", "right_pilaster_"))]
        assert len(pilaster_parts) == 8  # 4 discrete boards per hollow pilaster
        doors = [p for p in prims if p["role"].startswith("door_leaf_")]
        assert doors
        for d in doors:
            assert d["x1"] >= 80.0 + 2.9
            assert d["x2"] <= 2120.0 - 2.9
    finally:
        _restore_modules(saved)


def test_vertical_section_has_plinth_x_battens_worktop_overhang_shelves_and_scribe():
    """Verify shelving_credenza vertical section includes real plinth X-framing, overhang, shelves, LED & scribe."""
    fake = FakeMillworkVS()
    mw, saved = _load_millwork_runtime(fake)
    try:
        res = mw.cmd_draw_millwork_section({
            "typology": "shelving_credenza",
            "width_mm": 2400.0,
            "depth_mm": 550.0,
            "height_mm": 2700.0,
            "views": ["vertical_section"],
            "dry_run": True,
        })
        prims = res["views"]["vertical_section"]["primitives"]
        roles = {p["role"] for p in prims}
        assert "plinth_kick_plate" in roles
        assert "plinth_batten_front" in roles
        assert "plinth_batten_front_x" in roles  # architectural X-cross lines inside timber batten!
        assert "carcass_bottom" in roles
        assert "carcass_back" in roles
        assert "carcass_top" in roles
        assert "countertop" in roles
        assert "led_channel" in roles
        assert "ceiling_scribe" in roles

        # Countertop extends exactly depth_mm + countertop_overhang (550 + 20 = 570 mm)
        ct = next(p for p in prims if p["role"] == "countertop")
        assert ct["x2"] == pytest.approx(570.0, abs=0.05)

        # Upper shelves are set back 25 mm from upper_depth (380 - 25 = 355 mm)
        up_shelves = [p for p in prims if p["role"].startswith("upper_shelf_")]
        assert len(up_shelves) == 4
        for sh in up_shelves:
            assert sh["x2"] == pytest.approx(355.0, abs=0.05)
    finally:
        _restore_modules(saved)


@pytest.mark.parametrize("typology", ["base_cabinet", "tall_cabinet", "shelving_credenza", "banquette", "reception_desk"])
def test_all_five_typologies_full_package_emit_cleanly(typology: str):
    """Every typology emits aligned Plan Section + Front Elevation + Vertical Section cleanly inside named Groups."""
    fake = FakeMillworkVS(upi=25.4, unit_mark="mm")
    mw, saved = _load_millwork_runtime(fake)
    try:
        res = mw.cmd_draw_millwork_section({
            "typology": typology,
            "views": "full_package",
            "spec": {"include_table": typology == "banquette"},
            "dry_run": False,
        })
        assert res["dry_run"] is False
        assert set(res["views"].keys()) == {"plan_section", "front_elevation", "vertical_section"}
        assert res["total_objects"] > 40
        assert res["total_dimensions"] >= 10
        assert fake.group_depth == 0  # never leaves an unclosed group

        # Verify canonical D/DOCK detail classes were used
        used_classes = {o["class"] for o in fake.objs.values()}
        assert "06 DETAILS-text & dimensions" in used_classes
        assert "72 MILLWORK-new furniture" in used_classes
        assert any(c.startswith("06 DETAILS-") for c in used_classes)

        if typology == "banquette":
            # Banquette cushions MUST use true RRect rounded corners (never segmented polylines)
            assert any(c[0] == "RRect" for c in fake.calls)
            assert any(o["class"] == "06 DETAILS-steel" for o in fake.objs.values())
    finally:
        _restore_modules(saved)


def test_meter_document_scales_coordinates_accurately():
    """In a meters document (upi=0.0254), a 2400 mm cabinet emits at 2.400 m (not 2400 m!)."""
    fake = FakeMillworkVS(upi=0.0254, unit_mark="m")
    mw, saved = _load_millwork_runtime(fake)
    try:
        mw.cmd_draw_millwork_section({
            "typology": "base_cabinet",
            "width_mm": 2400.0,
            "depth_mm": 600.0,
            "height_mm": 900.0,
            "views": ["plan_section"],
            "spec": {"include_dims": False},
            "dry_run": False,
        })
        rect_bbs = [c[1] for c in fake.calls if c[0] == "Rect"]
        max_x = max(bb[2] for bb in rect_bbs)
        max_y = max(bb[3] for bb in rect_bbs)
        assert max_x == pytest.approx(2.4, abs=0.01)
        assert max_y == pytest.approx(0.6, abs=0.01)
    finally:
        _restore_modules(saved)


def test_inspect_and_section_from_3d_slices_detailed_group_and_builds_parametric_for_mass():
    """Detailed multi-part 3D group uses real CUT vs BEYOND slicing; conceptual 3D block uses parametric joinery."""
    fake = FakeMillworkVS(upi=25.4, unit_mark="mm")
    mw, saved = _load_millwork_runtime(fake)
    try:
        # 1. Build a detailed multi-part 3D Group (2 gables + back + bottom + top + countertop)
        p1 = fake.new(24, (0.0, 0.0, 18.0, 580.0), z=(100.0, 870.0), **{"class": "06 DETAILS-multiplex V"})
        p2 = fake.new(24, (1182.0, 0.0, 1200.0, 580.0), z=(100.0, 870.0), **{"class": "06 DETAILS-multiplex V"})
        p3 = fake.new(24, (18.0, 570.0, 1182.0, 580.0), z=(100.0, 870.0), **{"class": "06 DETAILS-multiplex V"})
        p4 = fake.new(24, (18.0, 0.0, 1182.0, 580.0), z=(100.0, 118.0), **{"class": "06 DETAILS-multiplex H"})  # below cut_z=500 -> BEYOND
        p5 = fake.new(24, (0.0, -20.0, 1200.0, 600.0), z=(870.0, 900.0), **{"class": "06 DETAILS-nautural stone"})
        for a, b in ((p1, p2), (p2, p3), (p3, p4), (p4, p5)):
            fake.objs[a]["next"] = b
        grp = fake.new(11, (0.0, -20.0, 1200.0, 600.0), z=(0.0, 900.0), name="Detailed_Cabinet_3D", children=[p1])

        insp = mw.cmd_inspect_millwork_3d({"uuid": f"uuid-{grp}", "cut_z_mm": 500.0})
        assert insp["classification"] == "detailed_3d"
        assert insp["subcomponent_count"] == 5
        assert insp["plan_slice"]["cut_count"] == 3      # 2 gables + back panel cut at z=500
        assert insp["plan_slice"]["beyond_count"] == 1   # bottom board below z=500

        sec_detailed = mw.cmd_section_from_3d({"uuid": f"uuid-{grp}", "mode": "auto", "cut_z_mm": 500.0})
        assert sec_detailed["strategy"] == "slice_3d"
        assert sec_detailed["views"]["plan_section"]["cut_parts"] == 3
        assert sec_detailed["views"]["plan_section"]["beyond_parts"] == 1

        # 2. Build a conceptual single-extrude 3D mass (2400 x 550 x 2700 mm)
        mass = fake.new(24, (5000.0, 0.0, 7400.0, 550.0), z=(0.0, 2700.0), name="Office_Bookcase_Mass")
        insp_mass = mw.cmd_inspect_millwork_3d({"uuid": f"uuid-{mass}"})
        assert insp_mass["classification"] == "conceptual_mass"
        assert insp_mass["inferred_typology"] == "shelving_credenza"

        sec_mass = mw.cmd_section_from_3d({"uuid": f"uuid-{mass}", "mode": "auto", "dry_run": True})
        assert sec_mass["strategy"] == "parametric_from_3d_envelope"
        assert sec_mass["width_mm"] == pytest.approx(2400.0, abs=0.1)
        assert sec_mass["depth_mm"] == pytest.approx(550.0, abs=0.1)
        assert sec_mass["height_mm"] == pytest.approx(2700.0, abs=0.1)
    finally:
        _restore_modules(saved)


def test_reserved_layer_blocked_and_standards_millwork_exposed():
    """Reserved layer 00 Existing Situation is strictly refused; vw_standards(topic='millwork') works."""
    refusal = REGISTERED_TOOLS["vw_draw_millwork_section"](layer="00 Existing Situation")
    assert refusal["ok"] is False
    assert refusal["error"]["code"] == "reserved_layer"

    refusal_3d = REGISTERED_TOOLS["vw_section_from_3d"](target_layer="00 Existing Situation")
    assert refusal_3d["ok"] is False
    assert refusal_3d["error"]["code"] == "reserved_layer"

    std = REGISTERED_TOOLS["vw_standards"](topic="millwork")
    assert std["ok"] is True
    assert std["millwork_standards_mm"]["board_thick_mm"] == 18.0
    assert std["millwork_detail_classes"]["cut_vertical_board"] == "06 DETAILS-multiplex V"
    assert any("NEVER draw a millwork" in r for r in std["millwork_drafting_rules"])


def test_studio_panel_millwork_endpoints_and_demo_mode(tmp_path):
    """Studio Panel /api/drawing/millwork-section and /api/drawing/section-from-3d work cleanly in Demo mode."""
    prev = client_mod.get_client()
    demo = DemoVWClient(tmp_path / "sandbox")
    client_mod.set_client(demo)
    try:
        app = create_web_app(demo_mode=True, token="test-mw-token")
        tc = TestClient(app, base_url="http://127.0.0.1:8768", headers={"X-VW-Panel-Token": "test-mw-token"})

        r1 = tc.post(
            "/api/drawing/millwork-section",
            json={"typology": "shelving_credenza", "width_mm": 2400, "depth_mm": 550, "height_mm": 2700, "views": "full_package", "dry_run": True},
        )
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["ok"] is True
        assert d1["dry_run"] is True
        assert set(d1["views"].keys()) == {"plan_section", "front_elevation", "vertical_section"}

        r2 = tc.post(
            "/api/drawing/section-from-3d",
            json={"mode": "auto", "views": "full_package", "dry_run": False},
        )
        assert r2.status_code == 200
        d2 = r2.json()
        assert d2["ok"] is True
        assert d2["total_objects"] > 0

        # Reserved layer rejected with HTTP 400
        r3 = tc.post(
            "/api/drawing/millwork-section",
            json={"typology": "base_cabinet", "layer": "00 Existing Situation"},
        )
        assert r3.status_code == 400
        assert r3.json()["error"]["code"] == "reserved_layer"
    finally:
        client_mod.set_client(prev)
