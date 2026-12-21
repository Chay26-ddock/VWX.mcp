"""Unit tests for vw_runtime/cmd_opening.py against a small in-memory stand-in for `vs`.

The changes themselves are made by the C++ plugin (insert_opening / edit_openings, covered by
the live test); here the Python half is tested: the read-only plans the plugin follows,
listing loose and in-wall objects, validation, and the in-place fallback command.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import pytest

RUNTIME = Path(__file__).resolve().parents[2] / "vw_runtime"
FIELDS = {
    "Door": ["DoorWidth", "DoorHeight", "Width", "Height", "IDLabel", "Config"],
    "Window": ["OverallWidth", "OverallHeight", "Width", "Height", "IDLabel", "Elevation", "ElevationSetAt"],
}


class Obj:
    def __init__(self, kind, layer, **kw):
        self.kind, self.layer = kind, layer
        self.fields: dict[str, str] = {}
        self.children: list[Obj] = []
        self.cls = "None"
        self.records: dict[str, dict[str, str]] = {}
        self.uuid = f"uuid-{id(self)}"
        self.__dict__.update(kw)


class FakeVS(types.ModuleType):
    def __init__(self) -> None:
        super().__init__("vs")
        self.active = "Ground Floor"
        self.objs: list[Obj] = []
        self.dialogs = 0

    # layers / classes
    def ActLayer(self):  # noqa: N802
        return self.active

    def GetLName(self, h):  # noqa: N802
        return h

    def Layer(self, name):  # noqa: N802
        self.active = name

    def GetLayer(self, h):  # noqa: N802
        return h.layer

    def NameClass(self, name):  # noqa: N802
        pass

    def SetClass(self, h, c):  # noqa: N802
        h.cls = c

    def GetClass(self, h):  # noqa: N802
        return h.cls

    # walls
    def wall(self, p1, p2, layer="Ground Floor"):
        w = Obj("wall", layer, p1=p1, p2=p2)
        self.objs.append(w)
        return w

    def GetSegPt1(self, h):  # noqa: N802
        return h.p1

    def GetSegPt2(self, h):  # noqa: N802
        return h.p2

    def GetParent(self, h):  # noqa: N802
        return next((w for w in self.objs if h in w.children), h.layer)

    # plug-in objects
    def CreateCustomObjectN(self, name, pt, rot, show_pref):  # noqa: N802
        if show_pref:
            self.dialogs += 1
        o = Obj(name, self.active, loc=pt, rot=rot)
        o.fields = {"DoorWidth": "910", "DoorHeight": "2,058e03"} if name == "Door" else {
            "OverallWidth": "8,96e02", "OverallHeight": "1,786e03"}
        self.objs.append(o)
        return o

    def GetTypeN(self, h):  # noqa: N802
        if isinstance(h, str):
            return 31  # layer
        return {"wall": 68, "Door": 86, "Window": 86}.get(h.kind, 3)

    def GetParametricRecord(self, h):  # noqa: N802
        return h.kind if h.kind in FIELDS else None

    def GetName(self, h):  # noqa: N802
        return h[2] if isinstance(h, tuple) else h

    def GetObject(self, name):  # noqa: N802
        return name if name in FIELDS else None

    def NumFields(self, rec):  # noqa: N802
        return len(rec[1].records[rec[2]]) if isinstance(rec, tuple) else len(FIELDS[rec])

    def GetFldName(self, rec, i):  # noqa: N802
        return list(rec[1].records[rec[2]])[i - 1] if isinstance(rec, tuple) else FIELDS[rec][i - 1]

    def GetRField(self, h, rec, f):  # noqa: N802
        return h.records[rec].get(f, "") if rec in h.records else h.fields.get(f, "")

    def SetRField(self, h, rec, f, v):  # noqa: N802
        if rec in FIELDS:
            h.fields[f] = v
        else:
            h.records.setdefault(rec, {})[f] = v

    def ResetObject(self, h):  # noqa: N802
        pass

    def DelObject(self, h):  # noqa: N802
        self.objs.remove(h)

    # attached (non-parametric) records: the parametric one is record 1
    def NumRecords(self, h):  # noqa: N802
        return 1 + len(h.records)

    def GetRecord(self, h, i):  # noqa: N802
        return h.kind if i == 1 else ("rec", h, list(h.records)[i - 2])

    def SetRecord(self, h, name):  # noqa: N802
        h.records.setdefault(name, {})

    def GetSymLoc(self, h):  # noqa: N802
        return h.loc

    def GetSymRot(self, h):  # noqa: N802
        return h.rot

    def GetObjectUuid(self, h):  # noqa: N802
        return h.uuid

    def GetObjectByUuid(self, u):  # noqa: N802
        everything = self.objs + [c for w in self.objs for c in w.children]
        return next((o for o in everything if o.uuid == u), None)

    def ForEachObject(self, fn, crit):  # noqa: N802
        everything = list(self.objs) + [c for w in self.objs for c in w.children]
        for o in everything:
            if "PON" in crit and o.kind in FIELDS:
                fn(o)

    def insert_into_wall(self, obj, wall):
        """What the native AddBreak does: a copy goes into the wall, the loose one is removed."""
        self.objs.remove(obj)
        copy = Obj(obj.kind, wall.layer, loc=obj.loc, rot=obj.rot)
        copy.fields = dict(obj.fields)
        wall.children.append(copy)
        return copy


@pytest.fixture
def rt(monkeypatch):
    fake = FakeVS()
    monkeypatch.setitem(sys.modules, "vs", fake)
    for name in ("vw_utils", "cmd_opening"):
        spec = importlib.util.spec_from_file_location(name, RUNTIME / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, name, mod)
        spec.loader.exec_module(mod)
    utils = sys.modules["vw_utils"]
    utils.CTX.reset()
    return fake, utils.COMMANDS


def door(vs, wall=None, layer="Ground Floor", **fields):
    """A Door as the plugin would leave it: loose, or inserted in `wall`."""
    o = vs.CreateCustomObjectN("Door", (1000.0, 0.0), 0.0, False)
    o.layer = layer
    o.fields.update(fields)
    return vs.insert_into_wall(o, wall) if wall else o


def window(vs, wall=None, **fields):
    o = vs.CreateCustomObjectN("Window", (3000.0, 0.0), 0.0, False)
    o.fields.update(fields)
    return vs.insert_into_wall(o, wall) if wall else o


def test_commands_register(rt):
    import vw_utils

    _, cmds = rt
    assert {"list_openings", "plan_insert_opening", "plan_opening_edit", "set_opening_fields"} <= set(cmds)
    assert "prepare_opening" not in cmds
    assert not {"list_openings", "plan_insert_opening", "plan_opening_edit"} & vw_utils.MUTATING_COMMANDS
    assert "set_opening_fields" in vw_utils.MUTATING_COMMANDS


def test_plan_insert_on_wall_changes_nothing(rt):
    vs, cmds = rt
    w = vs.wall((0.0, 0.0), (0.0, 6000.0), layer="First Floor")
    n = len(vs.objs)
    plan = cmds["plan_insert_opening"]({"kind": "Door", "wall_uuid": w.uuid, "offset": 1500,
                                        "width": 1000, "id_label": "D01", "fields": {"Config": "Swing"},
                                        "class_name": "Doors"})
    assert len(vs.objs) == n and vs.dialogs == 0  # read-only
    assert plan["record"] == "Door" and plan["point"] == [0.0, 1500.0] and plan["angle"] == 90.0
    assert plan["fields"] == [["DoorWidth", "1000.0"], ["Width", "1000.0"], ["IDLabel", "D01"],
                              ["Config", "Swing"]]
    assert plan["set"] == ["width", "id", "Config"] and plan["class_name"] == "Doors"
    assert plan["wall_length"] == 6000.0 and "window_bottom" not in plan


def test_plan_insert_window_elevation(rt):
    vs, cmds = rt
    w = vs.wall((0.0, 0.0), (6000.0, 0.0))
    plan = cmds["plan_insert_opening"]({"kind": "window", "wall_uuid": w.uuid, "offset": 3000,
                                        "height": 1400, "elevation": 900})
    assert plan["fields"] == [["OverallHeight", "1400.0"], ["Height", "1400.0"],
                              ["ElevationSetAt", "Head of Window"]]
    assert plan["window_bottom"] == 900.0 and plan["set"] == ["height", "elevation"]


def test_plan_insert_validation(rt):
    vs, cmds = rt
    w = vs.wall((0.0, 0.0), (4000.0, 0.0))
    plan = cmds["plan_insert_opening"]
    with pytest.raises(ValueError, match="kind must be"):
        plan({"kind": "gate", "wall_uuid": w.uuid, "offset": 1})
    with pytest.raises(ValueError, match="outside the wall"):
        plan({"kind": "window", "wall_uuid": w.uuid, "offset": 4500})
    with pytest.raises(ValueError, match="no field 'Colour'"):
        plan({"kind": "window", "wall_uuid": w.uuid, "offset": 1, "fields": {"Colour": "x"}})
    with pytest.raises(ValueError, match="must be > 0"):
        plan({"kind": "door", "wall_uuid": w.uuid, "offset": 1, "width": 0})
    with pytest.raises(ValueError, match="not a straight wall"):
        plan({"kind": "door", "wall_uuid": door(vs).uuid, "offset": 1})
    reserved = vs.wall((0.0, 0.0), (1000.0, 0.0), layer="00 Existing Situation")
    with pytest.raises(ValueError, match="reserved"):
        plan({"kind": "door", "wall_uuid": reserved.uuid, "offset": 1})


def test_list_finds_loose_and_in_wall_with_numbers(rt):
    vs, cmds = rt
    w = vs.wall((0.0, 0.0), (6000.0, 0.0))
    inserted = door(vs, w, IDLabel="D01")
    window(vs, OverallWidth="1200.0")
    res = cmds["list_openings"]({"include_fields": ["Elevation", "Config"]})
    assert res["count"] == 2 and res["counts"] == {"door": 1, "window": 1}
    by_kind = {o["kind"]: o for o in res["openings"]}
    d, win = by_kind["door"], by_kind["window"]
    assert d["uuid"] == inserted.uuid and d["in_wall"] and d["wall_uuid"] == w.uuid
    assert d["id"] == "D01" and d["width"] == 910.0 and d["height"] == 2058.0
    assert d["fields"] == {"Config": ""}  # Elevation is not a Door field, so skipped
    assert not win["in_wall"] and win["width"] == 1200.0 and win["fields"] == {"Elevation": ""}
    assert cmds["list_openings"]({"kind": "window"})["count"] == 1
    assert cmds["list_openings"]({"layer": "Other"})["count"] == 0


def test_plan_edit_sets_loose_and_replaces_in_wall_resize(rt):
    vs, cmds = rt
    w = vs.wall((0.0, 0.0), (6000.0, 0.0))
    inside = door(vs, w)
    loose = door(vs)
    n = len(vs.objs)
    plan = cmds["plan_opening_edit"]({"uuids": [inside.uuid, loose.uuid], "width": 1200,
                                      "fields": {"Config": "Double"}})
    assert len(vs.objs) == n and inside.fields["DoorWidth"] == "910"  # read-only
    a, b = plan["items"]
    assert a["mode"] == "replace" and a["wall_uuid"] == w.uuid and "RoughOpenWIdth" in a["skip"]
    assert a["fields"] == [["DoorWidth", "1200.0"], ["Width", "1200.0"], ["Config", "Double"]]
    assert a["point"] == [1000.0, 0.0] and a["changed"] == ["width", "Config"]
    assert b["mode"] == "set" and "wall_uuid" not in b and b["fields"] == a["fields"]


def test_plan_edit_in_wall_without_resize_is_set_in_place(rt):
    vs, cmds = rt
    w = vs.wall((0.0, 0.0), (6000.0, 0.0))
    inside = door(vs, w)
    (item,) = cmds["plan_opening_edit"]({"uuids": [inside.uuid], "id_label": "D02"})["items"]
    assert item["mode"] == "set" and item["wall_uuid"] == w.uuid
    assert item["fields"] == [["IDLabel", "D02"]] and item["changed"] == ["id"]


def test_plan_edit_window_keeps_sill(rt):
    vs, cmds = rt
    w = vs.wall((0.0, 0.0), (6000.0, 0.0))
    win = window(vs, w, OverallHeight="1,4e03", ElevationSetAt="Head of Window", Elevation="2,3e03")
    (item,) = cmds["plan_opening_edit"]({"uuids": [win.uuid], "height": 1000})["items"]
    assert item["mode"] == "replace"
    assert ["Elevation", "1900.0"] in item["fields"]  # sill stays at 2300 - 1400 = 900


def test_plan_edit_validation(rt):
    vs, cmds = rt
    w = vs.wall((0.0, 0.0), (6000.0, 0.0))
    a, b = door(vs), window(vs)
    plan = cmds["plan_opening_edit"]
    with pytest.raises(ValueError, match="one door/window at a time"):
        plan({"uuids": [a.uuid, b.uuid], "id_label": "X"})
    with pytest.raises(ValueError, match="nothing to change"):
        plan({"uuids": [a.uuid]})
    with pytest.raises(ValueError, match="not a door or window"):
        plan({"uuids": [w.uuid], "width": 900})
    with pytest.raises(ValueError, match="must be > 0"):
        plan({"uuids": [a.uuid], "height": -1})
    with pytest.raises(ValueError, match="no field 'Colour'"):
        plan({"uuids": [a.uuid], "fields": {"Colour": "x"}})
    with pytest.raises(ValueError, match="reserved"):
        plan({"uuids": [door(vs, layer="00 Existing Situation").uuid], "width": 900})


def test_set_opening_fields_fallback(rt):
    vs, cmds = rt
    w = vs.wall((0.0, 0.0), (6000.0, 0.0))
    a, b = door(vs), window(vs)
    res = cmds["set_opening_fields"]({"uuids": [a.uuid, b.uuid], "height": 2100})
    assert [o["changed"] for o in res["openings"]] == [["height"], ["height"]]
    assert a.fields["DoorHeight"] == "2100.0" and a.fields["Height"] == "2100.0"
    assert b.fields["OverallHeight"] == "2100.0"
    inside = door(vs, w)
    with pytest.raises(ValueError, match="inside a wall.*3.7.0"):
        cmds["set_opening_fields"]({"uuids": [inside.uuid], "width": 1200})
    res = cmds["set_opening_fields"]({"uuids": [inside.uuid], "id_label": "D02"})
    assert res["openings"][0]["changed"] == ["id"] and inside.fields["IDLabel"] == "D02"
