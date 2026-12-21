"""Unit tests for the 2D drawing upgrades in vw_runtime (attributes, shape_op, spec regions,
arc snapping geometry) and the modify fixes, against a stand-in for `vs`."""

from __future__ import annotations

import importlib.util
import math
import sys
import types
from pathlib import Path

import pytest

RUNTIME = Path(__file__).resolve().parents[2] / "vw_runtime"

T_LINE, T_RECT, T_OVAL, T_POLYGON, T_ARC, T_GROUP, T_POLYLINE = 2, 3, 4, 5, 6, 11, 21


class FakeVS(types.ModuleType):
    """Objects are ints with a type, a bbox and a layer; deleted objects disappear."""

    def __init__(self) -> None:
        super().__init__("vs")
        self.calls: list[tuple] = []
        self.objs: dict[int, dict] = {}
        self.next_h = 0
        self.last = None
        self.resources = {"Concrete": 3, "Insulation": 4, "Hidden": 7}
        self.layer_of: dict[int, str] = {}
        self.active_class = "None"
        self.classes = ["None"]

    # --- objects
    def new(self, t, bbox, layer="Plan", **extra):
        self.next_h += 1
        h = self.next_h
        self.objs[h] = {"t": t, "b": bbox, **extra}
        self.layer_of[h] = layer
        self.last = h
        return h

    def LNewObj(self):  # noqa: N802
        return self.last

    def GetObjectUuid(self, h):  # noqa: N802
        return f"uuid-{h}"

    def GetObjectByUuid(self, u):  # noqa: N802
        h = int(str(u).split("-")[1])
        return h if h in self.objs else None

    def GetType(self, h):  # noqa: N802
        return self.objs[h]["t"]

    def GetBBox(self, h):  # noqa: N802
        x1, y1, x2, y2 = self.objs[h]["b"]
        return (x1, y2), (x2, y1)

    def GetLayer(self, h):  # noqa: N802
        return self.layer_of.get(h, "Plan")

    def GetLName(self, h):  # noqa: N802
        return str(h)

    def DelObject(self, h):  # noqa: N802
        self.calls.append(("DelObject", h))
        self.objs.pop(h, None)

    def HDuplicate(self, h, dx, dy):  # noqa: N802
        o = self.objs[h]
        return self.new(o["t"], o["b"], self.layer_of[h])

    def Rect(self, a, b):  # noqa: N802
        self.calls.append(("Rect", a, b))
        self.new(T_RECT, (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])))

    def Oval(self, a, b):  # noqa: N802
        self.calls.append(("Oval", a, b))
        self.new(T_OVAL, (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])))

    def HRotate(self, h, c, a):  # noqa: N802
        self.calls.append(("HRotate", h, c, a))

    def HAreaN(self, h):  # noqa: N802
        x1, y1, x2, y2 = self.objs[h]["b"]
        return (x2 - x1) * (y2 - y1) * self.objs[h].get("area_factor", 1.0)

    # --- surface operations (Vectorworks: AddSurface deletes both operands on success)
    def AddSurface(self, a, b):  # noqa: N802
        self.calls.append(("AddSurface", a, b))
        ba, bb = self.objs[a]["b"], self.objs[b]["b"]
        if ba[2] < bb[0] or bb[2] < ba[0] or ba[3] < bb[1] or bb[3] < ba[1]:
            return None
        h = self.new(T_POLYLINE, (min(ba[0], bb[0]), min(ba[1], bb[1]), max(ba[2], bb[2]), max(ba[3], bb[3])))
        self.objs.pop(a)
        self.objs.pop(b)
        return h

    def ClipSurfaceN(self, a, b):  # noqa: N802
        self.calls.append(("ClipSurfaceN", a, b))
        ba, bb = self.objs[a]["b"], self.objs[b]["b"]
        if ba[2] < bb[0] or bb[2] < ba[0] or ba[3] < bb[1] or bb[3] < ba[1]:
            return None
        return self.new(T_POLYLINE, ba)  # new object, operands left alone

    def IntersectSurface(self, a, b):  # noqa: N802
        self.calls.append(("IntersectSurface", a, b))
        ba, bb = self.objs[a]["b"], self.objs[b]["b"]
        box = (max(ba[0], bb[0]), max(ba[1], bb[1]), min(ba[2], bb[2]), min(ba[3], bb[3]))
        if box[0] >= box[2] or box[1] >= box[3]:
            return None
        return self.new(T_POLYLINE, box)

    def ConvertToPolyline(self, h):  # noqa: N802
        return self.new(T_POLYLINE, self.objs[h]["b"])

    def OffsetPolyN(self, h, d, smooth):  # noqa: N802
        # This fake's vertex order makes + shrink, so the runtime must flip the sign.
        self.calls.append(("OffsetPolyN", h, d))
        x1, y1, x2, y2 = self.objs[h]["b"]
        return self.new(T_POLYLINE, (x1 + d, y1 + d, x2 - d, y2 - d))

    # --- attributes
    def Name2Index(self, name):  # noqa: N802
        return self.resources.get(name, 0)

    def SetFPat(self, h, v):  # noqa: N802
        self.calls.append(("SetFPat", h, v))

    def SetLSN(self, h, v):  # noqa: N802
        self.calls.append(("SetLSN", h, v))

    def SetFillFore(self, h, c):  # noqa: N802
        self.calls.append(("SetFillFore", h))

    def SetClass(self, h, c):  # noqa: N802
        self.calls.append(("SetClass", h, c))

    def GetClass(self, h):  # noqa: N802
        return self.objs.get(h, {}).get("cls", "Walls")

    def GetDefaultEndMarker(self):  # noqa: N802
        return (True, 1280, 15, 0.125, 0.0625, 34, 2.0, True)

    def GetDefaultBeginningMarker(self):  # noqa: N802
        return (True, 1280, 15, 0.125, 0.0625, 34, 2.0, False)

    def SetObjEndMarker(self, h, *a):  # noqa: N802
        self.calls.append(("SetObjEndMarker", h) + a)
        return True

    def SetObjBeginningMarker(self, h, *a):  # noqa: N802
        self.calls.append(("SetObjBeginningMarker", h) + a)
        return True

    def ActiveClass(self):  # noqa: N802
        return self.active_class

    def NameClass(self, n):  # noqa: N802
        self.active_class = n

    def ClassNum(self):  # noqa: N802
        return len(self.classes)

    def ClassList(self, i):  # noqa: N802
        return self.classes[i - 1]

    def GetLayerByName(self, n):  # noqa: N802
        return n == "Plan"

    def ActLayer(self):  # noqa: N802
        return "Plan"

    def __getattr__(self, name):
        if name.startswith("Set") and name.endswith("ByClass"):
            return lambda h, *a: self.calls.append((name, h))
        return lambda *a, **k: None


@pytest.fixture
def rt(monkeypatch):
    fake = FakeVS()
    monkeypatch.setitem(sys.modules, "vs", fake)
    mods = {}
    for name in ("vw_utils", "cmd_draw", "cmd_space", "cmd_spec", "cmd_modify"):
        spec = importlib.util.spec_from_file_location(name, RUNTIME / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, name, mod)
        spec.loader.exec_module(mod)
        mods[name] = mod
    mods["vw_utils"].CTX.reset()
    return fake, mods


def _calls(fake, name):
    return [c for c in fake.calls if c[0] == name]


# ------------------------------------------------------------------------------- attributes
def test_hatch_line_type_and_markers_use_named_resources(rt):
    fake, m = rt
    h = fake.new(T_RECT, (0, 0, 10, 10))
    warns: list = []
    m["vw_utils"]._decorate(h, {"hatch": "Concrete", "line_type": "Hidden", "end_marker": True}, warns)
    assert ("SetFPat", h, -3) in fake.calls and ("SetLSN", h, -7) in fake.calls
    end = _calls(fake, "SetObjEndMarker")[0]
    assert end[2:4] == (1280, 15) and end[-1] is True  # the drawing's own marker, made visible
    assert not _calls(fake, "SetObjBeginningMarker") and warns == []


def test_hatch_wins_over_fill_colour_and_unknown_names_warn(rt):
    fake, m = rt
    h = fake.new(T_RECT, (0, 0, 10, 10))
    warns: list = []
    m["vw_utils"]._decorate(h, {"fill_rgb": [255, 0, 0], "hatch": "Concrete", "line_type": "Nope"}, warns)
    fpat = [c for c in fake.calls if c[0] == "SetFPat"]
    assert fpat[-1] == ("SetFPat", h, -3)  # the hatch is set after the colour
    assert any("no line type named 'Nope'" in w for w in warns)


def test_by_class_keeps_explicit_hatch_but_follows_class_for_the_rest(rt):
    fake, m = rt
    h = fake.new(T_RECT, (0, 0, 10, 10))
    m["vw_utils"]._decorate(h, {"class": "Concrete-Walls", "by_class": True, "hatch": "Concrete"}, [])
    by_class = {c[0] for c in fake.calls if c[0].endswith("ByClass")}
    assert "SetLWByClass" in by_class and "SetPenColorByClass" in by_class
    assert "SetFPatByClass" not in by_class and "SetFillColorByClass" not in by_class
    assert ("SetFPat", h, -3) in fake.calls


def test_by_class_without_class_name_uses_the_objects_class(rt):
    fake, m = rt
    h = fake.new(T_RECT, (0, 0, 10, 10), cls="Walls")
    m["vw_utils"]._decorate(h, {"by_class": True}, [])
    assert ("SetLWByClass", h) in fake.calls


def test_rotated_rectangle_and_oval(rt):
    fake, m = rt
    cmds = m["vw_utils"].COMMANDS
    cmds["draw_rectangle"]({"x1": 0, "y1": 0, "x2": 200, "y2": 100, "angle": 30})
    cmds["draw_oval"]({"x1": 0, "y1": 0, "x2": 200, "y2": 100, "angle": -15})
    rots = _calls(fake, "HRotate")
    assert [(r[2], r[3]) for r in rots] == [((100.0, 50.0), 30.0), ((100.0, 50.0), -15.0)]
    with pytest.raises(ValueError, match="must be > 0"):
        cmds["draw_rectangle"]({"x1": 0, "y1": 0, "x2": 0, "y2": 100})


def test_batch_wall_warning_uses_warnings_list(rt):
    fake, m = rt
    m["cmd_draw"]._set_wall_thickness = lambda h, t: "too thin"
    fake.Wall = lambda a, b: fake.new(68, (0, 0, 1, 1))
    out = m["vw_utils"].COMMANDS["draw_batch"]({"items": [{"k": "wall", "x1": 0, "y1": 0, "x2": 1, "y2": 0,
                                                           "thickness": 5}]})
    assert out["items"][0]["warnings"] == ["too thin"]


# --------------------------------------------------------------------------------- shape_op
def test_union_merges_and_consumes_operands(rt):
    fake, m = rt
    a = fake.new(T_RECT, (0, 0, 100, 50))
    b = fake.new(T_RECT, (80, 0, 120, 200))
    res = m["vw_utils"].COMMANDS["shape_op"]({"op": "union", "uuids": [f"uuid-{a}", f"uuid-{b}"],
                                              "hatch": "Concrete"})
    assert res["op"] == "union" and a not in fake.objs and b not in fake.objs
    new = int(res["uuid"].split("-")[1])
    assert fake.objs[new]["b"] == (0, 0, 120, 200) and ("SetFPat", new, -3) in fake.calls
    assert sorted(res["consumed"]) == sorted([f"uuid-{a}", f"uuid-{b}"])


def test_union_reports_parts_that_do_not_touch(rt):
    fake, m = rt
    a = fake.new(T_RECT, (0, 0, 10, 10))
    b = fake.new(T_RECT, (5, 5, 20, 20))
    c = fake.new(T_RECT, (500, 500, 510, 510))
    res = m["vw_utils"].COMMANDS["shape_op"]({"op": "add", "uuids": [f"uuid-{h}" for h in (a, b, c)]})
    assert res["skipped"] == [f"uuid-{c}"] and c in fake.objs
    assert "do not touch" in res["warnings"][0]


def test_subtract_cuts_holes_and_deletes_base_and_cutters(rt):
    fake, m = rt
    plate = fake.new(T_RECT, (0, 0, 300, 200))
    h1 = fake.new(T_OVAL, (40, 40, 60, 60))
    h2 = fake.new(T_OVAL, (240, 140, 260, 160))
    res = m["vw_utils"].COMMANDS["shape_op"]({"op": "subtract", "uuids": [f"uuid-{h}" for h in (plate, h1, h2)]})
    assert len(_calls(fake, "ClipSurfaceN")) == 2
    final = int(res["uuid"].split("-")[1])
    assert set(fake.objs) == {final}  # base, cutters and the intermediate result are gone


def test_subtract_with_no_overlap_fails_without_deleting(rt):
    fake, m = rt
    plate = fake.new(T_RECT, (0, 0, 10, 10))
    far = fake.new(T_OVAL, (100, 100, 110, 110))
    with pytest.raises(ValueError, match="nothing was cut"):
        m["vw_utils"].COMMANDS["shape_op"]({"op": "subtract", "uuids": [f"uuid-{plate}", f"uuid-{far}"]})
    assert plate in fake.objs and far in fake.objs


def test_intersect_keep_originals(rt):
    fake, m = rt
    a = fake.new(T_RECT, (0, 0, 100, 100))
    b = fake.new(T_OVAL, (50, 50, 150, 150))
    res = m["vw_utils"].COMMANDS["shape_op"]({"op": "intersect", "uuids": [f"uuid-{a}", f"uuid-{b}"],
                                              "keep_originals": True})
    assert a in fake.objs and b in fake.objs and res["consumed"] == []
    assert fake.objs[int(res["uuid"].split("-")[1])]["b"] == (50, 50, 100, 100)


def test_offset_circle_and_rectangle_stay_native(rt):
    fake, m = rt
    c = fake.new(T_OVAL, (-100, -100, 100, 100))
    res = m["vw_utils"].COMMANDS["shape_op"]({"op": "offset", "uuids": [f"uuid-{c}"], "distance": 25})
    assert fake.objs[int(res["uuid"].split("-")[1])] == {"t": T_OVAL, "b": (-125, -125, 125, 125)}
    assert c in fake.objs  # offset keeps its source by default
    r = fake.new(T_RECT, (0, 0, 100, 50))
    res = m["vw_utils"].COMMANDS["shape_op"]({"op": "offset", "uuids": [f"uuid-{r}"], "distance": -10})
    assert fake.objs[int(res["uuid"].split("-")[1])]["b"] == (10, 10, 90, 40)


def test_offset_polygon_makes_plus_mean_outward(rt):
    fake, m = rt
    poly = fake.new(T_POLYGON, (0, 0, 100, 100))
    res = m["vw_utils"].COMMANDS["shape_op"]({"op": "offset", "uuids": [f"uuid-{poly}"], "distance": 10})
    assert [c[2] for c in _calls(fake, "OffsetPolyN")] == [10.0, -10.0]
    assert fake.objs[int(res["uuid"].split("-")[1])]["b"] == (-10, -10, 110, 110)


def test_offset_rotated_rectangle_goes_through_an_exact_polyline(rt):
    fake, m = rt
    r = fake.new(T_RECT, (0, 0, 100, 100), area_factor=0.5)  # rotated: covers half its bbox
    m["vw_utils"].COMMANDS["shape_op"]({"op": "offset", "uuids": [f"uuid-{r}"], "distance": 5})
    assert _calls(fake, "OffsetPolyN") and r in fake.objs
    # the temporary duplicate and its polyline copy are cleaned up
    assert len(fake.objs) == 2


def test_shape_op_refuses_lines_and_reserved_layer(rt):
    fake, m = rt
    ln = fake.new(T_LINE, (0, 0, 10, 0))
    r = fake.new(T_RECT, (0, 0, 10, 10))
    with pytest.raises(ValueError, match="not a 2D shape"):
        m["vw_utils"].COMMANDS["shape_op"]({"op": "union", "uuids": [f"uuid-{ln}", f"uuid-{r}"]})
    fake.GetLName = lambda h: "00 Existing Situation"
    with pytest.raises(ValueError, match="reserved"):
        m["vw_utils"].COMMANDS["shape_op"]({"op": "offset", "uuids": [f"uuid-{r}"], "distance": 1})


# ------------------------------------------------------------------------------ spec regions
def test_apply_spec_region_subtract(rt):
    fake, m = rt
    res = m["vw_utils"].COMMANDS["apply_spec"]({"layer": "Plan", "elements": [
        {"id": "p", "kind": "rect", "p1": [0, 0], "p2": [300, 200]},
        {"id": "h1", "kind": "circle", "center": [50, 50], "radius": 10},
        {"id": "plate", "kind": "region", "op": "subtract", "of": ["p", "h1"], "hatch": "Concrete"},
    ]})
    assert res["errors"] == [] and set(res["ids"]) == {"plate"}
    consumed = {i["id"]: i.get("consumed_by") for i in res["items"]}
    assert consumed == {"p": "plate", "h1": "plate", "plate": None}
    new = int(res["ids"]["plate"].split("-")[1])
    assert ("SetFPat", new, -3) in fake.calls


def test_apply_spec_hatch_kind_keeps_hatch_with_by_class(rt):
    fake, m = rt
    fake.BeginPoly = lambda: None
    res = m["vw_utils"].COMMANDS["apply_spec"]({"layer": "Plan", "elements": [
        {"id": "h", "kind": "hatch", "hatch": "Insulation", "p1": [0, 0], "p2": [100, 50],
         "class": "Insulation", "by_class": True}]})
    assert res["errors"] == []
    h = int(res["ids"]["h"].split("-")[1])
    assert ("SetFPat", h, -4) in fake.calls and ("SetFPatByClass", h) not in fake.calls


# ------------------------------------------------------------------------------ arc geometry
@pytest.mark.parametrize("start,sweep", [(10.0, 20.0), (0.0, 90.0), (200.0, 120.0), (80.0, -50.0)])
def test_arc_geometry_recovers_centre_and_radius(rt, start, sweep):
    fake, m = rt
    cx, cy, r = 30.0, -40.0, 100.0
    angs = [start + sweep * i / 400.0 for i in range(401)]
    xs = [cx + r * math.cos(math.radians(a)) for a in angs]
    ys = [cy + r * math.sin(math.radians(a)) for a in angs]
    fake.HCenter = lambda h: (cx, cy)
    fake.GetArc = lambda h: (start, sweep)
    (gx, gy), gr, ends = m["vw_utils"]._arc_geometry(1, [min(xs), min(ys), max(xs), max(ys)])
    assert (gx, gy) == (cx, cy) and gr == pytest.approx(r, rel=1e-4)
    assert ends[0] == pytest.approx((xs[0], ys[0]), abs=1e-2)  # sampled bbox: tiny error


# -------------------------------------------------------------------------------- modify fixes
def test_move_fails_before_changing_anything_on_a_stale_uuid(rt):
    fake, m = rt
    good = fake.new(T_RECT, (0, 0, 1, 1))
    fake.HMove = lambda h, dx, dy: fake.calls.append(("HMove", h))
    with pytest.raises(ValueError, match="no object found"):
        m["vw_utils"].COMMANDS["move_objects"]({"uuids": [f"uuid-{good}", "uuid-999"], "dx": 5})
    assert not _calls(fake, "HMove")


def test_group_refuses_objects_on_different_layers(rt):
    fake, m = rt
    a = fake.new(T_RECT, (0, 0, 1, 1), layer="A")
    b = fake.new(T_RECT, (0, 0, 1, 1), layer="B")
    fake.GetLName = lambda h: h  # layer handles are their names here
    with pytest.raises(ValueError, match="different layers"):
        m["vw_utils"].COMMANDS["group_objects"]({"uuids": [f"uuid-{a}", f"uuid-{b}"]})


def test_group_without_a_group_result_is_an_error(rt):
    fake, m = rt
    a = fake.new(T_RECT, (0, 0, 1, 1))
    with pytest.raises(RuntimeError, match="did not create a group"):
        m["vw_utils"].COMMANDS["group_objects"]({"uuids": [f"uuid-{a}"]})
