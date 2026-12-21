"""vw_runtime create_viewport against a stand-in for `vs` that models how Vectorworks 2026 maps a
viewport's design-layer content onto the sheet (measured live):

* a viewport fresh from CreateVP draws design point P at sheet point (P + o) / scale - o, where o is
  the document user origin (GetOrigin);
* SetVPCropObject reads the crop rectangle in sheet coordinates;
* HMove of a viewport moves its content and its crop together;
* a new viewport starts with every class hidden (-1).
"""

from __future__ import annotations

import importlib.util
import json
import sys
import types
from pathlib import Path

import pytest

from vectorworks_mcp.server import mcp

RUNTIME = Path(__file__).resolve().parents[2] / "vw_runtime"

T_RECT, T_VIEWPORT = 3, 122
DESIGN, SHEET = 1, 2


class FakeVS(types.ModuleType):
    def __init__(self) -> None:
        super().__init__("vs")
        self.next_h = 0
        self.objs: dict[int, dict] = {}
        self.layers: list[int] = []
        self.active = None
        self.last = None
        self.origin = (0.0, 0.0)
        self.classes = ["None", "Dimension", "Notes"]
        self.calls: list[tuple] = []

    # ---------------------------------------------------------------- handles
    def _new(self, **o):
        self.next_h += 1
        self.objs[self.next_h] = o
        return self.next_h

    def add_layer(self, name, kind=DESIGN):
        h = self._new(t="layer", name=name, kind=kind, items=[])
        self.layers.append(h)
        return h

    def add_obj(self, layer, bbox):
        lh = self.GetLayerByName(layer)
        h = self._new(t=T_RECT, b=tuple(bbox), layer=lh)
        self.objs[lh]["items"].append(h)
        return h

    # ---------------------------------------------------------------- layers
    def FLayer(self):  # noqa: N802
        return self.layers[0] if self.layers else None

    def NextLayer(self, h):  # noqa: N802
        i = self.layers.index(h) + 1
        return self.layers[i] if i < len(self.layers) else None

    def GetLName(self, h):  # noqa: N802
        return self.objs[h]["name"]

    def GetLayerByName(self, n):  # noqa: N802
        for h in self.layers:
            if self.objs[h]["name"] == n:
                return h
        return None

    def CreateLayer(self, n, kind):  # noqa: N802
        return self.add_layer(n, kind)

    def Layer(self, n):  # noqa: N802
        self.active = self.GetLayerByName(n) or self.add_layer(n)

    def ActLayer(self):  # noqa: N802
        return self.active

    def FInLayer(self, lh):  # noqa: N802
        items = self.objs[lh]["items"]
        return items[0] if items else None

    def NextObj(self, h):  # noqa: N802
        items = self.objs[self.objs[h]["layer"]]["items"]
        i = items.index(h) + 1
        return items[i] if i < len(items) else None

    def GetObjectVariableInt(self, h, sel):  # noqa: N802
        o = self.objs[h]
        if o["t"] == "layer" and sel == 154:
            return o["kind"]
        return o.get("int", {}).get(sel, 0)

    def GetOrigin(self):  # noqa: N802
        return self.origin

    # ---------------------------------------------------------------- objects
    def GetType(self, h):  # noqa: N802
        return self.objs[h]["t"]

    def GetObjectUuid(self, h):  # noqa: N802
        return f"uuid-{h}"

    def GetObjectByUuid(self, u):  # noqa: N802
        h = int(str(u).split("-")[1])
        return h if h in self.objs else None

    def Rect(self, a, b):  # noqa: N802
        self.calls.append(("Rect", a, b))
        bb = (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))
        h = self._new(t=T_RECT, b=bb, layer=self.active)
        self.objs[self.active]["items"].append(h)
        self.last = h

    def LNewObj(self):  # noqa: N802
        return self.last

    def DelObject(self, h):  # noqa: N802
        o = self.objs.pop(h)
        if o.get("layer"):
            self.objs[o["layer"]]["items"].remove(h)

    def GetBBox(self, h):  # noqa: N802
        o = self.objs[h]
        if o["t"] == T_VIEWPORT:
            b = self._vp_sheet_bbox(h)
        else:
            b = o["b"]
        return (b[0], b[3]), (b[2], b[1])

    def SetName(self, h, n):  # noqa: N802
        self.objs[h]["name"] = n

    def GetClass(self, h):  # noqa: N802
        return "None"

    def ClassNum(self):  # noqa: N802
        return len(self.classes)

    def ClassList(self, i):  # noqa: N802
        return self.classes[i - 1]

    def HMove(self, h, dx, dy):  # noqa: N802
        o = self.objs[h]
        o["off"] = (o["off"][0] + dx, o["off"][1] + dy)
        if o["crop"] is not None:
            c = o["crop"]
            o["crop"] = (c[0] + dx, c[1] + dy, c[2] + dx, c[3] + dy)

    # ---------------------------------------------------------------- viewports
    def CreateVP(self, sheet_h):  # noqa: N802
        h = self._new(
            t=T_VIEWPORT, layer=sheet_h, scale=1.0, off=(0.0, 0.0), crop=None,
            cls={c: -1 for c in self.classes}, lay={}, str={}, int={}, bool={},
        )
        self.objs[sheet_h]["items"].append(h)
        return h

    def SetObjectVariableReal(self, h, sel, v):  # noqa: N802
        if sel == 1003:
            self.objs[h]["scale"] = float(v)

    def GetObjectVariableReal(self, h, sel):  # noqa: N802
        return self.objs[h]["scale"] if sel == 1003 else 0.0

    def SetObjectVariableString(self, h, sel, v):  # noqa: N802
        self.objs[h]["str"][sel] = v

    def GetObjectVariableString(self, h, sel):  # noqa: N802
        return self.objs[h]["str"].get(sel, "")

    def SetObjectVariableInt(self, h, sel, v):  # noqa: N802
        self.objs[h]["int"][sel] = v

    def SetObjectVariableBoolean(self, h, sel, v):  # noqa: N802
        self.objs[h]["bool"][sel] = v

    def SetVPClassVisibility(self, h, c, v):  # noqa: N802
        self.objs[h]["cls"][c] = v

    def GetVPClassVisibility(self, h, c):  # noqa: N802
        return True, self.objs[h]["cls"][c]

    def SetVPLayerVisibility(self, h, lh, v):  # noqa: N802
        self.objs[h]["lay"][lh] = v

    def SetVPCropObject(self, h, ch):  # noqa: N802
        self.objs[h]["crop"] = self.objs[ch]["b"]  # read in sheet coordinates
        self.DelObject(ch)
        return True

    def GetVPCropObject(self, h):  # noqa: N802
        return None

    def UpdateVP(self, h):  # noqa: N802
        pass

    def ResetObject(self, h):  # noqa: N802
        pass

    def _vp_visible_design(self, h):
        vp = self.objs[h]
        out = []
        for lh in self.layers:
            if self.objs[lh]["kind"] != DESIGN or vp["lay"].get(lh, 0) != 0:
                continue
            out.extend(self.objs[i]["b"] for i in self.objs[lh]["items"])
        return out if any(v == 0 for v in vp["cls"].values()) else []

    def to_sheet(self, h, x, y):
        vp = self.objs[h]
        s, (ox, oy), (dx, dy) = vp["scale"], self.origin, vp["off"]
        return (x + ox) / s - ox + dx, (y + oy) / s - oy + dy

    def to_design(self, h, x, y):
        vp = self.objs[h]
        s, (ox, oy), (dx, dy) = vp["scale"], self.origin, vp["off"]
        return (x - dx + ox) * s - ox, (y - dy + oy) * s - oy

    def _vp_sheet_bbox(self, h):
        vp = self.objs[h]
        if vp["crop"] is not None:
            return vp["crop"]
        boxes = self._vp_visible_design(h)
        if not boxes:
            return (-14.0169, -14.0169, 14.0169, 14.0169)  # Vectorworks' empty placeholder
        a = self.to_sheet(h, min(b[0] for b in boxes), min(b[1] for b in boxes))
        b = self.to_sheet(h, max(b[2] for b in boxes), max(b[3] for b in boxes))
        return (a[0], a[1], b[0], b[1])

    def shown_design_region(self, h):
        """The design-layer rectangle the viewport's crop actually shows."""
        c = self.objs[h]["crop"]
        a = self.to_design(h, c[0], c[1])
        b = self.to_design(h, c[2], c[3])
        return [round(v, 6) for v in (a[0], a[1], b[0], b[1])]

    def __getattr__(self, name):
        return lambda *a, **k: None


@pytest.fixture
def rt(monkeypatch):
    fake = FakeVS()
    fake.add_layer("Door Detail", DESIGN)
    fake.add_layer("Other", DESIGN)
    fake.add_obj("Door Detail", (-700, -1128, 4340, 4586))
    fake.add_obj("Other", (90000, 90000, 91000, 91000))
    monkeypatch.setitem(sys.modules, "vs", fake)
    mods = {}
    for name in ("vw_utils", "cmd_scene", "cmd_arch"):
        spec = importlib.util.spec_from_file_location(name, RUNTIME / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, name, mod)
        spec.loader.exec_module(mod)
        mods[name] = mod
    mods["vw_utils"].CTX.reset()
    return fake, mods["cmd_arch"]


def _vp(fake, res):
    return fake.GetObjectByUuid(res["uuid"])


# ------------------------------------------------------------------------- crop coordinates
def test_design_crop_is_drawn_in_sheet_coordinates_at_1_to_10(rt):
    fake, arch = rt
    crop = [-760, -1200, 3100, 4650]
    res = arch.cmd_create_viewport(
        {"sheet_layer": "A-501", "scale": 10, "visible_layers": ["Door Detail"], "crop_rect": crop}
    )
    vp = _vp(fake, res)
    # 3.86 m x 5.85 m of design becomes 386 x 585 on the sheet, not a 3.86 m sheet window.
    c = fake.objs[vp]["crop"]
    assert c == pytest.approx((-76.0, -120.0, 310.0, 465.0))
    assert fake.shown_design_region(vp) == pytest.approx(crop)
    assert res["crop_rect"] == crop and res["crop_space"] == "design"
    assert res["crop_sheet_rect"] == pytest.approx([-76.0, -120.0, 310.0, 465.0])
    assert "warnings" not in res


def test_crop_survives_automatic_placement_next_to_an_existing_viewport(rt):
    fake, arch = rt
    arch.cmd_create_viewport({"sheet_layer": "A-501", "scale": 10, "crop_rect": [0, 0, 1000, 1000]})
    crop = [-760, -1200, 3100, 4650]
    res = arch.cmd_create_viewport(
        {"sheet_layer": "A-501", "scale": 10, "visible_layers": ["Door Detail"], "crop_rect": crop}
    )
    vp = _vp(fake, res)
    assert fake.objs[vp]["off"] != (0.0, 0.0)  # it was moved clear of the first viewport
    assert fake.shown_design_region(vp) == pytest.approx(crop)
    c = fake.objs[vp]["crop"]
    assert res["crop_sheet_rect"] == pytest.approx(list(c))
    assert res["bbox"] == pytest.approx(list(c))


def test_crop_accounts_for_the_user_origin(rt):
    fake, arch = rt
    fake.origin = (1000.0, 500.0)
    crop = [-760, -1200, 3100, 4650]
    res = arch.cmd_create_viewport({"sheet_layer": "A-501", "scale": 10, "crop_rect": crop, "center": [200, 300]})
    assert fake.shown_design_region(_vp(fake, res)) == pytest.approx(crop)


@pytest.mark.parametrize("scale", [1, 20, 50])
def test_auto_crop_frames_the_visible_layers_at_any_scale(rt, scale):
    fake, arch = rt
    res = arch.cmd_create_viewport(
        {"sheet_layer": "A-501", "scale": scale, "visible_layers": ["Door Detail"], "auto_crop": True, "crop_margin": 100}
    )
    vp = _vp(fake, res)
    want = [-800, -1228, 4440, 4686]
    assert res["crop_rect"] == pytest.approx(want)
    assert fake.shown_design_region(vp) == pytest.approx(want)
    c = fake.objs[vp]["crop"]
    assert c[2] - c[0] == pytest.approx(5240 / scale)


def test_sheet_space_crop_is_drawn_as_given(rt):
    fake, arch = rt
    res = arch.cmd_create_viewport(
        {"sheet_layer": "A-501", "scale": 10, "crop_rect": [10, 20, 110, 220], "crop_space": "sheet", "center": [60, 120]}
    )
    vp = _vp(fake, res)
    assert fake.objs[vp]["crop"] == pytest.approx((10, 20, 110, 220))
    assert res["crop_rect"] == pytest.approx([100, 200, 1100, 2200])  # reported in design coordinates
    assert fake.shown_design_region(vp) == pytest.approx([100, 200, 1100, 2200])


def test_bad_crop_space_is_refused(rt):
    _fake, arch = rt
    with pytest.raises(ValueError, match="crop_space"):
        arch.cmd_create_viewport({"sheet_layer": "A-501", "crop_rect": [0, 0, 1, 1], "crop_space": "paper"})


def test_crop_with_no_geometry_warns(rt):
    fake, arch = rt
    res = arch.cmd_create_viewport(
        {"sheet_layer": "A-501", "scale": 10, "visible_layers": ["Door Detail"], "crop_rect": [20000, 20000, 21000, 21000]}
    )
    assert any("no objects" in w for w in res["warnings"])


def test_design_rect_to_sheet_helper(rt):
    _fake, arch = rt
    assert arch._design_rect_to_sheet([100, 0, 0, 200], 10) == pytest.approx([0, 0, 10, 20])
    assert arch._design_rect_to_sheet([0, 0, 10, 10], 2, origin=(4, 6), offset=(1, 1)) == pytest.approx(
        [-1, -2, 4, 3]
    )


# ------------------------------------------------------------------------- class visibility
def test_new_viewport_shows_every_class_by_default(rt):
    fake, arch = rt
    res = arch.cmd_create_viewport({"sheet_layer": "A-501", "scale": 10, "visible_layers": ["Door Detail"]})
    vp = _vp(fake, res)
    assert set(fake.objs[vp]["cls"].values()) == {0}
    assert "warnings" not in res


def test_visible_classes_limits_the_classes(rt):
    fake, arch = rt
    res = arch.cmd_create_viewport({"sheet_layer": "A-501", "visible_classes": ["Dimension"]})
    cls = fake.objs[_vp(fake, res)]["cls"]
    assert cls == {"None": -1, "Dimension": 0, "Notes": -1}


def test_empty_viewport_warns(rt):
    fake, arch = rt
    res = arch.cmd_create_viewport({"sheet_layer": "A-501", "visible_classes": []})
    assert any("looks empty" in w for w in res["warnings"])


# ------------------------------------------------------------------------- drawing number
@pytest.mark.parametrize("given", [1, "1", '"1"', " '1' "])
def test_drawing_number_is_stored_as_plain_text(rt, given):
    fake, arch = rt
    res = arch.cmd_create_viewport({"sheet_layer": "A-501", "drawing_number": given})
    assert fake.objs[_vp(fake, res)]["str"][1033] == "1"
    assert res["drawing_number"] == "1"


@pytest.mark.asyncio
@pytest.mark.parametrize("given", [1, "1", '"1"'])
async def test_mcp_tool_accepts_numeric_drawing_number(wired_mock_bridge, given):
    res = await mcp.call_tool(
        "vw_create_viewport",
        {"sheet_layer": "A-501", "drawing_number": given, "crop_rect": [0, 0, 10, 10]},
    )
    assert not res.is_error
    out = json.loads(res.content[0].text)
    assert out["ok"] is True
    assert out["echo_args"]["drawing_number"] == "1"
    assert out["echo_args"]["crop_space"] == "design"


@pytest.mark.asyncio
async def test_mcp_tool_rejects_bad_crop_space(wired_mock_bridge):
    res = await mcp.call_tool("vw_create_viewport", {"sheet_layer": "A-501", "crop_space": "paper"})
    out = json.loads(res.content[0].text)
    assert out["ok"] is False and out["error"]["code"] == "invalid_params"
