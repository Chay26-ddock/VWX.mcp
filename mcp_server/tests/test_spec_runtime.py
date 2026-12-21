"""Unit tests for vw_runtime/cmd_spec.py (spec_context, apply_spec) against a stand-in for `vs`."""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import pytest

RUNTIME = Path(__file__).resolve().parents[2] / "vw_runtime"


class FakeVS(types.ModuleType):
    def __init__(self) -> None:
        super().__init__("vs")
        self.calls: list[tuple] = []
        self.active_class = "None"
        self.next_h = 0
        self.last = None
        self.sym_loc: dict[int, tuple[float, float]] = {}
        self.resources = {66: ["22 Concrete"], 109: ["DDOCK TEXT STYLE "], 127: ["Partition"]}

    # --- objects
    def _new(self, *call):
        self.calls.append(call)
        self.next_h += 1
        self.last = self.next_h
        return self.last

    def LNewObj(self):  # noqa: N802
        return self.last

    def GetObjectUuid(self, h):  # noqa: N802
        return f"uuid-{h}"

    def MoveTo(self, p):  # noqa: N802
        self.calls.append(("MoveTo", p))

    def LineTo(self, p):  # noqa: N802
        self._new("LineTo", p)

    def Oval(self, a, b):  # noqa: N802
        self._new("Oval", a, b)

    def Symbol(self, name, p, rot):  # noqa: N802
        h = self._new("Symbol", name, p, rot)
        self.sym_loc[h] = p

    def Mirror(self, h, dup, a, b):  # noqa: N802
        # Like Vectorworks: a symbol is mirrored as if it stood at the origin.
        self.calls.append(("Mirror", h, a, b))
        self.sym_loc[h] = (2 * a[0], 0.0)
        return h

    def GetSymLoc(self, h):  # noqa: N802
        return self.sym_loc[h]

    def HMove(self, h, dx, dy):  # noqa: N802
        x, y = self.sym_loc[h]
        self.sym_loc[h] = (x + dx, y + dy)

    def FSymDef(self):  # noqa: N802
        return "symdef"

    def NextSymDef(self, h):  # noqa: N802
        return None

    def GetName(self, h):  # noqa: N802
        return "Chair" if h == "symdef" else ""

    # --- classes and layers
    def ActiveClass(self):  # noqa: N802
        return self.active_class

    def NameClass(self, name):  # noqa: N802
        self.calls.append(("NameClass", name))
        self.active_class = name

    def SetClass(self, h, name):  # noqa: N802
        self.calls.append(("SetClass", h, name))

    def SetName(self, h, name):  # noqa: N802
        self.calls.append(("SetName", h, name))

    def GetLayerByName(self, name):  # noqa: N802
        return name == "Plan"

    def ActLayer(self):  # noqa: N802
        return "Plan"

    def GetLName(self, h):  # noqa: N802
        return str(h)

    # --- resources
    def BuildResourceList(self, t, folder, sub):  # noqa: N802
        return t, len(self.resources.get(t, []))

    def GetNameFromResourceList(self, lst, i):  # noqa: N802
        return self.resources[lst][i - 1]

    def GetObject(self, name):  # noqa: N802
        return "style:" + name

    def GetNumberOfComponents(self, h):  # noqa: N802
        return True, 2

    def GetComponentWidth(self, h, i):  # noqa: N802
        return True, {1: 100.0, 2: 12.5}[i]

    def GetUnits(self):  # noqa: N802
        return (0, 0, 0, 25.4, "mm", "sq m")

    def FLayer(self):  # noqa: N802
        return None

    def ClassNum(self):  # noqa: N802
        return 0

    def __getattr__(self, name):
        return lambda *a, **k: None


@pytest.fixture
def rt(monkeypatch):
    fake = FakeVS()
    monkeypatch.setitem(sys.modules, "vs", fake)
    mods = {}
    for name in ("vw_utils", "cmd_draw", "cmd_space", "cmd_spec"):
        spec = importlib.util.spec_from_file_location(name, RUNTIME / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, name, mod)
        spec.loader.exec_module(mod)
        mods[name] = mod
    mods["vw_utils"].CTX.reset()
    return fake, mods["vw_utils"].COMMANDS, mods["vw_utils"].MUTATING_COMMANDS


def test_registration(rt):
    _, commands, mutating = rt
    assert "spec_context" in commands and "spec_context" not in mutating
    assert "apply_spec" in commands and "apply_spec" in mutating


def test_spec_context_wall_style_width_is_sum_of_components(rt):
    _, commands, _ = rt
    ctx = commands["spec_context"]({})
    assert ctx["hatches"] == ["22 Concrete"] and ctx["text_styles"] == ["DDOCK TEXT STYLE "]
    assert ctx["wall_styles"] == ["Partition"] and ctx["wall_style_widths"] == {"Partition": 112.5}
    assert ctx["unit_mm"] == pytest.approx(1.0) and ctx["symbols"] == ["Chair"]


def test_apply_restores_active_class_and_keeps_symbol_name_off_objects(rt):
    fake, commands, _ = rt
    res = commands["apply_spec"]({"layer": "Plan", "elements": [
        {"id": "t", "kind": "circle", "center": [0, 0], "radius": 500, "class": "Furniture"},
        {"id": "l", "kind": "line", "p1": [0, 0], "p2": [100, 0]},
        {"id": "s", "kind": "symbol", "name": "Chair", "at": [1000, 2000], "class": "Furniture"},
    ]})
    assert res["made"] == 3 and res["errors"] == []
    assert res["ids"] == {"t": "uuid-1", "l": "uuid-2", "s": "uuid-3"}
    names = [c for c in fake.calls if c[0] == "NameClass"]
    # Furniture created for t, then the start class is restored before l and at the end.
    assert ("NameClass", "None") in names and fake.active_class == "None"
    assert not [c for c in fake.calls if c[0] == "SetName"]  # the symbol's name is not an object name
    assert ("SetClass", 3, "Furniture") in fake.calls and not [c for c in fake.calls if c[:2] == ("SetClass", 2)]


def test_mirrored_symbol_is_moved_back_to_its_insertion_point(rt):
    fake, commands, _ = rt
    res = commands["apply_spec"]({"layer": "Plan", "elements": [
        {"id": "s", "kind": "symbol", "name": "Chair", "at": [1000, 2000], "mirror": True}]})
    assert res["made"] == 1
    assert fake.sym_loc[1] == (1000.0, 2000.0)
    mirror = [c for c in fake.calls if c[0] == "Mirror"][0]
    assert mirror[2] == (1000.0, 2000.0) and mirror[3][0] == pytest.approx(1000.0)  # vertical axis


def test_apply_reports_per_element_errors(rt):
    _, commands, _ = rt
    res = commands["apply_spec"]({"layer": "Plan", "elements": [
        {"id": "d", "kind": "door", "wall": "w", "offset": 10},
        {"id": "s", "kind": "symbol", "name": "Sofa", "at": [0, 0]},
        {"id": "c", "kind": "circle", "center": [0, 0], "radius": 5},
    ]})
    assert res["made"] == 1 and [e["id"] for e in res["errors"]] == ["d", "s"]
    assert "inserted by the server" in res["errors"][0]["error"] and "Sofa" in res["errors"][1]["error"]


def test_apply_refuses_unknown_layer(rt):
    _, commands, _ = rt
    with pytest.raises(ValueError, match="no layer named"):
        commands["apply_spec"]({"layer": "Nope", "elements": []})


class _Wall:
    """A wall whose width is set by its components, like the D/DOCK template's default wall."""

    def __init__(self, widths, accepts_thickness=False):
        self.widths = list(widths)
        self.accepts = accepts_thickness

    def install(self, fake):
        fake.GetNumberOfComponents = lambda h: (True, len(self.widths))
        fake.GetComponentWidth = lambda h, i: (True, self.widths[i - 1])
        fake.GetWallThickness = lambda h: (True, sum(self.widths))

        def set_comp(h, i, w):
            fake.calls.append(("SetComponentWidth", i, w))
            self.widths[i - 1] = w

        def set_thick(h, t):
            fake.calls.append(("SetWallThickness", t))
            if self.accepts:
                self.widths = [t]

        fake.SetComponentWidth = set_comp
        fake.SetWallThickness = set_thick
        fake.Wall = lambda a, b: fake._new("Wall", a, b)


def test_wall_thickness_widens_the_core_component(rt):
    fake, commands, _ = rt
    wall = _Wall([12.5, 75.0, 12.5])
    wall.install(fake)
    res = commands["apply_spec"]({"layer": "Plan", "elements": [
        {"id": "w", "kind": "wall", "p1": [0, 0], "p2": [4000, 0], "thickness": 200}]})
    assert res["made"] == 1 and res["errors"] == []
    assert wall.widths == [12.5, 175.0, 12.5]
    assert ("SetComponentWidth", 2, 175.0) in fake.calls
    assert "warnings" not in res["items"][0]


def test_wall_thickness_without_components_uses_set_wall_thickness(rt):
    fake, commands, _ = rt
    wall = _Wall([], accepts_thickness=True)
    wall.install(fake)
    res = commands["apply_spec"]({"layer": "Plan", "elements": [
        {"id": "w", "kind": "wall", "p1": [0, 0], "p2": [4000, 0], "thickness": 150}]})
    assert res["made"] == 1 and wall.widths == [150.0]
    assert not [c for c in fake.calls if c[0] == "SetComponentWidth"]


def test_wall_thinner_than_its_finishes_is_reported_not_hidden(rt):
    fake, commands, _ = rt
    wall = _Wall([50.0, 50.0, 50.0])
    wall.install(fake)
    res = commands["apply_spec"]({"layer": "Plan", "elements": [
        {"id": "w", "kind": "wall", "p1": [0, 0], "p2": [4000, 0], "thickness": 40}]})
    assert res["made"] == 1
    assert "less than the wall's other components" in res["items"][0]["warnings"][0]
    assert wall.widths == [50.0, 50.0, 50.0]


def test_draw_wall_and_batch_use_the_same_thickness_fix(rt):
    fake, commands, _ = rt
    wall = _Wall([12.5, 75.0, 12.5])
    wall.install(fake)
    commands["draw_wall"]({"x1": 0, "y1": 0, "x2": 1000, "y2": 0, "thickness": 200})
    assert wall.widths == [12.5, 175.0, 12.5]
    wall.widths = [12.5, 75.0, 12.5]
    out = commands["draw_batch"]({"items": [{"k": "wall", "x1": 0, "y1": 0, "x2": 1000, "y2": 0, "thickness": 150}]})
    assert wall.widths == [12.5, 125.0, 12.5] and "warning" not in out["items"][0]


def _install_dims(fake, text_width=300.0):
    """Linear dimensions whose text box always sits left of the dimension line, like a vertical
    Vectorworks dimension: with a small offset the text decides where the box centre is."""
    boxes = {}

    def linear_dim(p1, p2, off, *rest):
        h = fake._new("LinearDim", p1, p2, off)
        xl = p1[0] + off
        boxes[h] = ((min(p1[0], xl - text_width), max(p1[1], p2[1])), (max(p1[0], xl), min(p1[1], p2[1])))

    fake.LinearDim = linear_dim
    fake.GetBBox = lambda h: boxes[h]
    fake.DelObject = lambda h: fake.calls.append(("DelObject", h))


def test_vertical_dimension_with_offset_zero_is_drawn_on_the_right_side(rt):
    fake, commands, _ = rt
    _install_dims(fake)
    res = commands["apply_spec"]({"layer": "Plan", "elements": [
        {"id": "d", "kind": "dimension", "p1": [2400, -5500], "p2": [2400, -5900], "offset": 0}]})
    assert res["errors"] == [] and res["made"] == 1
    dims = [c for c in fake.calls if c[0] == "LinearDim"]
    # Drawn on both sides; the +40 one lies further right and is kept, the other deleted.
    assert [c[3] for c in dims] == [40.0, -40.0]
    assert [c for c in fake.calls if c[0] == "DelObject"] == [("DelObject", 2)]


def test_upward_dimension_with_offset_zero_goes_left_despite_the_text(rt):
    fake, commands, _ = rt
    _install_dims(fake)
    # Upwards, positive offset = left. The +40 box (line right, text left) has its centre left of
    # the points too, so a one-box test accepts the wrong side; comparing both boxes does not.
    res = commands["apply_spec"]({"layer": "Plan", "elements": [
        {"id": "d", "kind": "dimension", "p1": [2400, -5900], "p2": [2400, -5500], "offset": 0}]})
    assert res["errors"] == [] and res["made"] == 1
    assert [c for c in fake.calls if c[0] == "DelObject"] == [("DelObject", 1)]


def test_dimension_with_a_clear_offset_keeps_the_requested_side(rt):
    fake, commands, _ = rt
    _install_dims(fake)
    res = commands["apply_spec"]({"layer": "Plan", "elements": [
        {"id": "d", "kind": "dimension", "p1": [2400, -5500], "p2": [2400, -5900], "offset": 600}]})
    assert res["errors"] == [] and res["made"] == 1
    assert [c[3] for c in fake.calls if c[0] == "LinearDim"] == [600.0, -600.0]
    assert [c for c in fake.calls if c[0] == "DelObject"] == [("DelObject", 2)]
