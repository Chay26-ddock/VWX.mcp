"""Unit tests for vw_runtime/cmd_space.py against a small in-memory stand-in for `vs`.

The real vw_utils module is loaded too (it only touches `vs` inside functions), so the
command logic runs with the same helpers it uses inside Vectorworks.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import pytest

RUNTIME = Path(__file__).resolve().parents[2] / "vw_runtime"
SPACE_FIELDS = ["11_Name", "Number", "NumberLabelText", "11_Number", "Area", "Gross Area",
                "11_Net Height", "Occupancy", "Description"]


class Obj:
    def __init__(self, kind, layer, pts=None):
        self.kind, self.layer, self.pts = kind, layer, pts or []
        self.fields: dict[str, str] = {}
        self.cls = "None"
        self.uuid = f"uuid-{id(self)}"


class FakeVS(types.ModuleType):
    def __init__(self) -> None:
        super().__init__("vs")
        self.layers = {"Ground Floor", "First Floor", "00 Existing Situation"}
        self.active = "Ground Floor"
        self.objs: list[Obj] = []
        self.rec = object()
        self._poly: list[tuple[float, float]] = []

    # units: mm
    def GetUnits(self):  # noqa: N802
        return (1, 0, 0, 25.4, "mm", "m²")

    # layers
    def ActLayer(self):  # noqa: N802
        return self.active

    def GetLName(self, h):  # noqa: N802
        return h

    def Layer(self, name):  # noqa: N802
        self.active = name

    def GetLayerByName(self, name):  # noqa: N802
        return name if name in self.layers else None

    def GetLayer(self, h):  # noqa: N802
        return h.layer

    # classes
    def NameClass(self, name):  # noqa: N802
        pass

    def SetClass(self, h, c):  # noqa: N802
        h.cls = c

    def GetClass(self, h):  # noqa: N802
        return h.cls

    # polygons and plug-in objects
    def ClosePoly(self):  # noqa: N802
        pass

    def BeginPoly(self):  # noqa: N802
        self._poly = []

    def AddPoint(self, pt):  # noqa: N802
        self._poly.append((float(pt[0]), float(pt[1])))

    def EndPoly(self):  # noqa: N802
        self.objs.append(Obj("poly", self.active, self._poly))

    def LNewObj(self):  # noqa: N802
        return self.objs[-1]

    def CreateCustomObjectPath(self, name, path, profile):  # noqa: N802
        self.objs.remove(path)
        sp = Obj("Space", self.active, path.pts)
        sp.fields.update({"11_Net Height": "3e03", "Area": "0m²"})
        self.objs.append(sp)
        return sp

    def GetCustomObjectPath(self, h):  # noqa: N802
        return h

    def GetVertNum(self, h):  # noqa: N802
        return len(h.pts)

    def GetPolylineVertex(self, h, i):  # noqa: N802
        return (h.pts[i - 1], 0, 0.0)

    def ResetObject(self, h):  # noqa: N802
        h.fields["11_Number"] = h.fields.get("Number", "")

    # records
    def GetObject(self, name):  # noqa: N802
        return self.rec if name == "Space" else None

    def NumFields(self, rec):  # noqa: N802
        return len(SPACE_FIELDS)

    def GetFldName(self, rec, i):  # noqa: N802
        return SPACE_FIELDS[i - 1]

    def GetRField(self, h, rec, f):  # noqa: N802
        return h.fields.get(f, "")

    def SetRField(self, h, rec, f, v):  # noqa: N802
        h.fields[f] = v

    def GetTypeN(self, h):  # noqa: N802
        return 86 if h.kind == "Space" else 5

    def GetParametricRecord(self, h):  # noqa: N802
        return "Space" if h.kind == "Space" else None

    def GetName(self, h):  # noqa: N802
        return h

    # uuids and search
    def GetObjectUuid(self, h):  # noqa: N802
        return h.uuid

    def GetObjectByUuid(self, u):  # noqa: N802
        return next((o for o in self.objs if o.uuid == u), None)

    def ForEachObject(self, fn, crit):  # noqa: N802
        for o in list(self.objs):
            if o.kind == "Space" and ("L=" not in crit or f"(L='{o.layer}')" in crit):
                fn(o)


@pytest.fixture
def rt(monkeypatch):
    fake = FakeVS()
    monkeypatch.setitem(sys.modules, "vs", fake)
    mods = {}
    for name in ("vw_utils", "cmd_space"):
        spec = importlib.util.spec_from_file_location(name, RUNTIME / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, name, mod)
        spec.loader.exec_module(mod)
        mods[name] = mod
    mods["vw_utils"].CTX.reset()
    return fake, mods["vw_utils"].COMMANDS


RECT = [[0, 0], [6000, 0], [6000, 4000], [0, 4000]]


def test_commands_register_with_mutating_flags(rt):
    import vw_utils

    _, cmds = rt
    assert {"list_spaces", "create_space", "set_space_fields"} <= set(cmds)
    assert "list_spaces" not in vw_utils.MUTATING_COMMANDS
    assert {"create_space", "set_space_fields"} <= vw_utils.MUTATING_COMMANDS


def test_create_space_returns_numeric_area_and_sets_number(rt):
    vs, cmds = rt
    res = cmds["create_space"]({"points": RECT, "name": "Kitchen", "number": "0.01", "layer": "First Floor",
                                "class_name": "09 ZONE-space ", "fields": {"Occupancy": "4"}})
    assert res["area_m2"] == 24.0 and res["perimeter_m"] == 20.0 and res["vertices"] == 4
    assert res["layer"] == "First Floor" and res["class"] == "09 ZONE-space "
    sp = vs.objs[-1]
    assert sp.fields["11_Name"] == "Kitchen"
    assert sp.fields["Number"] == "0.01" and sp.fields["11_Number"] == "0.01"
    assert sp.fields["Occupancy"] == "4"
    assert [o.kind for o in vs.objs] == ["Space"]  # outline polygon consumed


def test_create_space_validation(rt):
    _, cmds = rt
    with pytest.raises(ValueError, match="3 to"):
        cmds["create_space"]({"points": [[0, 0], [1, 1]]})
    with pytest.raises(ValueError, match="no layer named"):
        cmds["create_space"]({"points": RECT, "layer": "Nope"})
    with pytest.raises(ValueError, match="reserved"):
        cmds["create_space"]({"points": RECT, "layer": "00 Existing Situation"})
    with pytest.raises(ValueError, match="heights follow the layer"):
        cmds["create_space"]({"points": RECT, "fields": {"11_Net Height": "2700"}})
    with pytest.raises(ValueError, match="computed by Vectorworks"):
        cmds["create_space"]({"points": RECT, "fields": {"Area": "5"}})
    with pytest.raises(ValueError, match="no field 'Colour'"):
        cmds["create_space"]({"points": RECT, "fields": {"Colour": "red"}})


def test_list_spaces_totals_and_layer_filter(rt):
    _, cmds = rt
    cmds["create_space"]({"points": RECT, "name": "A"})
    cmds["create_space"]({"points": [[0, 0], [3000, 0], [3000, 2500], [0, 2500]], "name": "B",
                          "layer": "First Floor"})
    res = cmds["list_spaces"]({"include_fields": ["Occupancy"]})
    assert res["count"] == 2 and res["total_area_m2"] == 31.5
    assert res["area_m2_by_layer"] == {"Ground Floor": 24.0, "First Floor": 7.5}
    assert res["spaces"][0]["name"] == "A" and res["spaces"][0]["fields"] == {"Occupancy": ""}
    only = cmds["list_spaces"]({"layer": "First Floor"})
    assert [s["name"] for s in only["spaces"]] == ["B"]
    with pytest.raises(ValueError, match="no field"):
        cmds["list_spaces"]({"include_fields": ["Bogus"]})


def test_set_space_fields(rt):
    vs, cmds = rt
    a = cmds["create_space"]({"points": RECT, "name": "A"})["uuid"]
    b = cmds["create_space"]({"points": RECT, "name": "B"})["uuid"]
    res = cmds["set_space_fields"]({"uuids": [a], "name": "Office", "number": "1.02"})
    assert res["spaces"] == [{"uuid": a, "changed": ["name", "number"]}]
    assert vs.objs[0].fields["11_Number"] == "1.02"
    res = cmds["set_space_fields"]({"uuids": [a, b], "fields": {"Description": "Open plan"}})
    assert res["count"] == 2 and all(o.fields["Description"] == "Open plan" for o in vs.objs)
    with pytest.raises(ValueError, match="one Space at a time"):
        cmds["set_space_fields"]({"uuids": [a, b], "name": "X"})
    with pytest.raises(ValueError, match="nothing to change"):
        cmds["set_space_fields"]({"uuids": [a]})
    vs.objs.append(Obj("poly", "Ground Floor"))
    with pytest.raises(ValueError, match="not a Space"):
        cmds["set_space_fields"]({"uuids": [vs.objs[-1].uuid], "name": "X"})
