"""Unit tests for vw_runtime/cmd_modify.py (mirror_objects) against a stand-in for `vs`."""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import pytest

RUNTIME = Path(__file__).resolve().parents[2] / "vw_runtime"

T_RECT = 3
T_SYMBOL = 15


def _reflect(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)
    fx, fy = a[0] + t * dx, a[1] + t * dy
    return (2 * fx - p[0], 2 * fy - p[1])


class FakeVS(types.ModuleType):
    """Objects are ints; `types` and `loc` hold each object's type and insertion point."""

    def __init__(self) -> None:
        super().__init__("vs")
        self.types: dict[int, int] = {}
        self.loc: dict[int, tuple[float, float]] = {}
        self.calls: list[tuple] = []
        self.next_h = 0

    def add(self, t, loc):
        self.next_h += 1
        self.types[self.next_h] = t
        self.loc[self.next_h] = loc
        return self.next_h

    def GetObjectByUuid(self, u):  # noqa: N802
        return int(u.split("-")[1])

    def GetObjectUuid(self, h):  # noqa: N802
        return f"uuid-{h}"

    def GetType(self, h):  # noqa: N802
        return self.types[h]

    def GetLayer(self, h):  # noqa: N802
        return "Plan"

    def GetLName(self, h):  # noqa: N802
        return str(h)

    def Mirror(self, h, dup, a, b):  # noqa: N802
        # Like Vectorworks 2026: a symbol is mirrored as if it stood at the drawing origin,
        # other objects end up where they should.
        self.calls.append(("Mirror", h, dup, a, b))
        if self.types[h] == T_SYMBOL:
            new_loc = _reflect((0.0, 0.0), a, b)
        else:
            new_loc = _reflect(self.loc[h], a, b)
        if dup:
            return self.add(self.types[h], new_loc)
        self.loc[h] = new_loc
        return None

    def GetSymLoc(self, h):  # noqa: N802
        return self.loc[h]

    def HMove(self, h, dx, dy):  # noqa: N802
        self.calls.append(("HMove", h, dx, dy))
        x, y = self.loc[h]
        self.loc[h] = (x + dx, y + dy)

    def __getattr__(self, name):
        return lambda *a, **k: None


@pytest.fixture
def rt(monkeypatch):
    fake = FakeVS()
    monkeypatch.setitem(sys.modules, "vs", fake)
    mods = {}
    for name in ("vw_utils", "cmd_modify"):
        spec = importlib.util.spec_from_file_location(name, RUNTIME / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, name, mod)
        spec.loader.exec_module(mod)
        mods[name] = mod
    mods["vw_utils"].CTX.reset()
    return fake, mods["vw_utils"].COMMANDS


def _mirror(cmds, uuids, a, b, dup=False):
    return cmds["mirror_objects"](
        {"uuids": uuids, "x1": a[0], "y1": a[1], "x2": b[0], "y2": b[1], "duplicate": dup}
    )


def test_symbol_moved_to_reflected_point(rt):
    fake, cmds = rt
    h = fake.add(T_SYMBOL, (36000.0, 9000.0))
    out = _mirror(cmds, [f"uuid-{h}"], (36000.0, 0.0), (36000.0, 1.0))
    assert out["mirrored"] == 1
    # The case found live: across x=36000 a symbol at (36000, 9000) stays at (36000, 9000),
    # not (72000, 0).
    assert fake.loc[h] == pytest.approx((36000.0, 9000.0))


def test_symbol_across_diagonal_line(rt):
    fake, cmds = rt
    h = fake.add(T_SYMBOL, (1000.0, 200.0))
    _mirror(cmds, [f"uuid-{h}"], (0.0, 500.0), (100.0, 600.0))
    assert fake.loc[h] == pytest.approx(_reflect((1000.0, 200.0), (0.0, 500.0), (100.0, 600.0)))


def test_duplicate_moves_the_copy_not_the_original(rt):
    fake, cmds = rt
    h = fake.add(T_SYMBOL, (100.0, 50.0))
    out = _mirror(cmds, [f"uuid-{h}"], (500.0, 0.0), (500.0, 10.0), dup=True)
    new = int(out["uuids"][0].split("-")[1])
    assert new != h
    assert fake.loc[h] == (100.0, 50.0)
    assert fake.loc[new] == pytest.approx((900.0, 50.0))
    assert [c for c in fake.calls if c[0] == "HMove"][0][1] == new


def test_other_objects_are_left_to_vectorworks(rt):
    fake, cmds = rt
    h = fake.add(T_RECT, (100.0, 50.0))
    _mirror(cmds, [f"uuid-{h}"], (500.0, 0.0), (500.0, 10.0))
    assert fake.loc[h] == pytest.approx((900.0, 50.0))
    assert not [c for c in fake.calls if c[0] == "HMove"]


def test_symbol_at_origin_needs_no_move(rt):
    fake, cmds = rt
    h = fake.add(T_SYMBOL, (0.0, 0.0))
    _mirror(cmds, [f"uuid-{h}"], (0.0, -1.0), (0.0, 1.0))
    assert fake.loc[h] == pytest.approx((0.0, 0.0))
    assert not [c for c in fake.calls if c[0] == "HMove"]


class FakeSheetVS(types.ModuleType):
    """Fake Vectorworks `vs` module tracking layer object variables (154/155/156/159/165-168) and SetDrawingRect."""

    def __init__(self) -> None:
        super().__init__("vs")
        self.layers: dict[str, int] = {}
        self.layer_names: dict[int, str] = {}
        self.obj_str: dict[tuple[int, int], str] = {}
        self.obj_int: dict[tuple[int, int], int] = {}
        self.obj_real: dict[tuple[int, int], float] = {}
        self.obj_bool: dict[tuple[int, int], bool] = {}
        self.drawing_rects: dict[str, tuple[float, float]] = {}
        self.active_layer: str | None = None
        self.next_h = 100
        self.vp_counts: dict[int, int] = {}
        self.layer_objs: dict[int, list[int]] = {}
        self.obj_types: dict[int, int] = {}
        self.obj_pio_name: dict[int, str] = {}
        self.obj_style: dict[int, str] = {}
        self.obj_class: dict[int, str] = {}
        self.rfields: dict[tuple[int, str, str], str] = {}
        self.symdefs: list[tuple[int, str, str]] = []  # (handle, name, child_pio)

    def add_tbb_style(self, style_name: str) -> int:
        self.next_h += 1
        sh = self.next_h
        self.next_h += 1
        ch = self.next_h
        self.obj_types[ch] = 86
        self.obj_pio_name[ch] = "Title Block Border"
        self.symdefs.append((sh, style_name, ch))
        return sh

    def _add_layer(self, name: str, kind_code: int) -> int:
        self.next_h += 1
        h = self.next_h
        self.layers[name] = h
        self.layer_names[h] = name
        self.layer_objs[h] = []
        self.obj_int[(h, 154)] = kind_code
        if kind_code == 2:
            self.obj_int[(h, 155)] = 72  # Vectorworks default new sheet DPI
        self.active_layer = name
        return h

    def GetUnits(self):  # noqa: N802
        # Millimeters: upi = 25.4
        return (0, 0, 0, 25.4, "mm", "sq m")

    def GetLayerByName(self, name):  # noqa: N802
        return self.layers.get(name)

    def CreateLayer(self, name, kind_code):  # noqa: N802
        return self._add_layer(name, int(kind_code))

    def ActLayer(self):  # noqa: N802
        return self.layers.get(self.active_layer) if self.active_layer else None

    def GetLName(self, h):  # noqa: N802
        return self.layer_names.get(h, "")

    def Layer(self, name):  # noqa: N802
        if name in self.layers:
            self.active_layer = name

    def FLayer(self):  # noqa: N802
        vals = list(self.layers.values())
        return vals[0] if vals else None

    def NextLayer(self, h):  # noqa: N802
        vals = list(self.layers.values())
        idx = vals.index(h)
        return vals[idx + 1] if idx + 1 < len(vals) else None

    def GetLScale(self, h):  # noqa: N802
        return 1.0 if self.obj_int.get((h, 154)) == 2 else 50.0

    def GetLVis(self, h):  # noqa: N802
        return 0

    def GetLayerElevation(self, h):  # noqa: N802
        return (0.0, 2700.0)

    def SetObjectVariableString(self, h, sel, val):  # noqa: N802
        self.obj_str[(h, int(sel))] = str(val)

    def GetObjectVariableString(self, h, sel):  # noqa: N802
        return self.obj_str.get((h, int(sel)), "")

    def SetObjectVariableInt(self, h, sel, val):  # noqa: N802
        self.obj_int[(h, int(sel))] = int(val)

    def GetObjectVariableInt(self, h, sel):  # noqa: N802
        return self.obj_int.get((h, int(sel)), 0)

    def SetObjectVariableReal(self, h, sel, val):  # noqa: N802
        self.obj_real[(h, int(sel))] = float(val)

    def GetObjectVariableReal(self, h, sel):  # noqa: N802
        return self.obj_real.get((h, int(sel)), 0.0)

    def SetObjectVariableBoolean(self, h, sel, val):  # noqa: N802
        self.obj_bool[(h, int(sel))] = bool(val)
        # Mirror live Vectorworks 2026: setting ov156=True resets ov165/166 to OS printer default (ov167/168).
        if int(sel) == 156 and bool(val):
            pw = self.obj_real.get((h, 167), 33.345)
            ph = self.obj_real.get((h, 168), 23.6217)
            self.obj_real[(h, 165)] = pw
            self.obj_real[(h, 166)] = ph
            nm = self.layer_names.get(h)
            if nm:
                self.drawing_rects[nm] = (pw * 25.4, ph * 25.4)

    def GetObjectVariableBoolean(self, h, sel):  # noqa: N802
        return self.obj_bool.get((h, int(sel)), False)

    def SetDrawingRect(self, w, h):  # noqa: N802
        # Mirror live Vectorworks 2026: SetDrawingRect updates drawing rect, ov165/166 (inches), and ov156=False.
        if self.active_layer:
            self.drawing_rects[self.active_layer] = (float(w), float(h))
            lh = self.layers.get(self.active_layer)
            if lh:
                self.obj_real[(lh, 165)] = float(w) / 25.4
                self.obj_real[(lh, 166)] = float(h) / 25.4
                self.obj_bool[(lh, 156)] = False

    def GetDrawingSizeRectN(self, lh):  # noqa: N802
        nm = self.layer_names.get(lh)
        w, h = self.drawing_rects.get(nm, (846.96, 599.99))
        return ((-w / 2.0, h / 2.0), (w / 2.0, -h / 2.0))

    def FInLayer(self, lh):  # noqa: N802
        objs = self.layer_objs.get(lh) or []
        return objs[0] if objs else None

    def NextObj(self, h):  # noqa: N802
        for objs in self.layer_objs.values():
            if h in objs:
                i = objs.index(h)
                return objs[i + 1] if i + 1 < len(objs) else None
        return None

    def GetTypeN(self, h):  # noqa: N802
        return self.obj_types.get(h, 0)

    def GetType(self, h):  # noqa: N802
        return self.obj_types.get(h, 0)

    def GetParametricRecord(self, h):  # noqa: N802
        return h if h in self.obj_pio_name else None

    def GetName(self, h):  # noqa: N802
        return self.obj_pio_name.get(h, "")

    def BuildResourceList(self, obj_type, folder_idx, sub):  # noqa: N802
        if obj_type == 16:
            return (1, len(self.symdefs))
        return (0, 0)

    def GetResourceFromList(self, list_id, idx):  # noqa: N802
        return self.symdefs[idx - 1][0]

    def GetNameFromResourceList(self, list_id, idx):  # noqa: N802
        return self.symdefs[idx - 1][1]

    def FInSymDef(self, sh):  # noqa: N802
        for sym_h, _nm, ch in self.symdefs:
            if sym_h == sh:
                return ch
        return None

    def CreateCustomObjectN(self, pio_name, x, y, rot, show_dlg):  # noqa: N802
        assert show_dlg is False
        self.next_h += 1
        h = self.next_h
        self.obj_types[h] = 86
        self.obj_pio_name[h] = pio_name
        lh = self.layers[self.active_layer]
        self.layer_objs[lh].append(h)
        return h

    def SetClass(self, h, cls):  # noqa: N802
        self.obj_class[h] = cls

    def SetPluginStyle(self, h, style):  # noqa: N802
        self.obj_style[h] = style
        return True

    def GetPluginStyle(self, h):  # noqa: N802
        return self.obj_style.get(h, "")

    def SetRField(self, h, rec, fld, val):  # noqa: N802
        self.rfields[(h, rec, fld)] = str(val)

    def GetRField(self, h, rec, fld):  # noqa: N802
        return self.rfields.get((h, rec, fld), "")

    def NumRecords(self, h):  # noqa: N802
        return 0

    def ResetObject(self, h):  # noqa: N802
        pass

    def __getattr__(self, name):
        return lambda *a, **k: None


@pytest.fixture
def sheet_rt(monkeypatch):
    fake = FakeSheetVS()
    fake._add_layer("01 Plan", 1)
    monkeypatch.setitem(sys.modules, "vs", fake)
    mods = {}
    for name in ("vw_utils", "cmd_modify", "cmd_scene"):
        spec = importlib.util.spec_from_file_location(name, RUNTIME / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, name, mod)
        spec.loader.exec_module(mod)
        mods[name] = mod
    mods["vw_utils"].CTX.reset()
    return fake, mods["vw_utils"].COMMANDS


def test_setup_layer_uses_sdk_sheet_object_variables_and_reads_back(sheet_rt):
    fake, cmds = sheet_rt
    res = cmds["setup_layer"](
        {
            "name": "A-101",
            "kind": "sheet",
            "sheet_title": "Ground Floor Plan",
            "dpi": 300,
            "page_size": "A1",
            "orientation": "landscape",
        }
    )
    assert res["created"] is True
    assert res["sheet_title"] == "Ground Floor Plan"
    assert res["dpi"] == 300
    assert res["page_size"] == "A1"
    assert res["orientation"] == "landscape"
    assert res["page_width_mm"] == pytest.approx(841.0, abs=0.2)
    assert res["page_height_mm"] == pytest.approx(594.0, abs=0.2)

    lh = fake.layers["A-101"]
    # Verify exact live-verified VW 2026 behavior: 159 title, 155 DPI, SetDrawingRect -> 165/166 & 156=False
    assert fake.obj_str[(lh, 159)] == "Ground Floor Plan"
    assert (lh, 183) not in fake.obj_str
    assert fake.obj_int[(lh, 155)] == 300
    assert (lh, 184) not in fake.obj_real
    assert fake.obj_real[(lh, 165)] == pytest.approx(841.0 / 25.4, abs=1e-4)
    assert fake.obj_real[(lh, 166)] == pytest.approx(594.0 / 25.4, abs=1e-4)
    assert fake.obj_bool[(lh, 156)] is False
    assert fake.drawing_rects["A-101"] == pytest.approx((841.0, 594.0), abs=0.1)

    # list_layers exposes the enriched sheet metadata
    listed = cmds["list_layers"]({"include_details": True})
    sh = [x for x in listed["layers"] if x["name"] == "A-101"][0]
    assert sh["sheet_title"] == "Ground Floor Plan"
    assert sh["dpi"] == 300
    assert sh["page_size"] == "A1"
    assert sh["viewport_count"] == 0


def test_create_sheets_batch_skip_update_and_optional_viewport(sheet_rt):
    fake, cmds = sheet_rt
    vp_calls: list[dict] = []
    cmds["create_viewport"] = lambda args: (vp_calls.append(args) or {"uuid": "vp-1"})

    # First batch: create 2 sheets, starter viewport OFF by default
    r1 = cmds["create_sheets"](
        {
            "sheets": [
                {"code": "A-101", "name": "Floor Plan", "page_size": "A1", "orientation": "landscape", "scale": 50, "dpi": 300},
                {"code": "A-102", "name": "Details", "page_size": "A3", "orientation": "portrait", "scale": 10, "dpi": 150},
            ],
        }
    )
    assert r1["created"] == 2
    assert r1["skipped"] == 0
    assert r1["failed"] == 0
    assert vp_calls == []
    assert fake.drawing_rects["A-102"] == pytest.approx((297.0, 420.0), abs=0.1)

    # Second batch with default if_exists='skip': A-101 skipped, A-103 created with starter viewport
    r2 = cmds["create_sheets"](
        {
            "sheets": [
                {"code": "A-101", "name": "Changed Title", "page_size": "A0"},
                {"code": "A-103", "name": "RCP", "page_size": "A2", "scale": 50, "dpi": 300},
            ],
            "if_exists": "skip",
            "create_viewport": True,
            "visible_layers": ["01 Plan"],
        }
    )
    assert r2["skipped"] == 1
    assert r2["created"] == 1
    assert fake.obj_str[(fake.layers["A-101"], 159)] == "Floor Plan"  # untouched
    assert len(vp_calls) == 1
    assert vp_calls[0]["sheet_layer"] == "A-103"
    assert vp_calls[0]["scale"] == 50.0
    assert vp_calls[0]["visible_layers"] == ["01 Plan"]

    # Third batch with if_exists='update': A-101 updated to A0 & new title
    r3 = cmds["create_sheets"](
        {
            "sheets": [{"code": "A-101", "name": "Updated Plan", "page_size": "A0", "dpi": 200}],
            "if_exists": "update",
        }
    )
    assert r3["updated"] == 1
    assert fake.obj_str[(fake.layers["A-101"], 159)] == "Updated Plan"
    assert fake.obj_int[(fake.layers["A-101"], 155)] == 200
    assert fake.drawing_rects["A-101"] == pytest.approx((1189.0, 841.0), abs=0.1)

    # Reserved layer and colliding design layer are rejected safely per row
    r4 = cmds["create_sheets"](
        {
            "sheets": [
                {"code": "00 Existing Situation", "name": "Nope", "page_size": "A1"},
                {"code": "01 Plan", "name": "Design Collision", "page_size": "A1"},
            ]
        }
    )
    assert r4["failed"] == 2
    assert r4["created"] == 0


def test_title_block_discovery_and_placement_preserves_trailing_space(sheet_rt):
    fake, cmds = sheet_rt
    fake.add_tbb_style("DDOCK TITLE BLOCK ")

    listed = cmds["list_layers"]({"include_details": True})
    assert listed["title_block_styles"] == ["DDOCK TITLE BLOCK "]

    res = cmds["create_sheets"](
        {
            "sheets": [
                {"code": "A-101", "name": "Ground Floor", "page_size": "A1", "scale": 50, "dpi": 300},
            ],
            "title_block_style": "DDOCK TITLE BLOCK ",
        }
    )
    assert res["created"] == 1
    assert res["sheets"][0]["title_block_placed"] is True
    assert res["sheets"][0]["title_block_style"] == "DDOCK TITLE BLOCK "

    lh = fake.layers["A-101"]
    assert len(fake.layer_objs[lh]) == 1
    tbb = fake.layer_objs[lh][0]
    assert fake.obj_class[tbb] == "None"
    assert fake.obj_style[tbb] == "DDOCK TITLE BLOCK "
    assert fake.rfields[(tbb, "Title Block Sheet Data", "Sheet Number")] == "A-101"
    assert fake.rfields[(tbb, "Title Block Sheet Data", "Sheet Title")] == "Ground Floor"
    assert fake.rfields[(tbb, "Title Block Sheet Data", "Scale")] == "1:50"

    # Re-running with if_exists='update' must NOT duplicate the existing Title Block Border
    cmds["create_sheets"](
        {
            "sheets": [{"code": "A-101", "name": "Ground Floor Rev2", "page_size": "A1", "dpi": 300}],
            "if_exists": "update",
            "title_block_style": "DDOCK TITLE BLOCK ",
        }
    )
    assert len(fake.layer_objs[lh]) == 1

    # list_layers reports has_title_block and title_block_style on the sheet
    listed2 = cmds["list_layers"]({"include_details": True})
    sh = [x for x in listed2["layers"] if x["name"] == "A-101"][0]
    assert sh["has_title_block"] is True
    assert sh["title_block_style"] == "DDOCK TITLE BLOCK "


def test_get_and_update_title_block_data_across_sheets(sheet_rt):
    fake, cmds = sheet_rt
    fake.add_tbb_style("DDOCK TITLE BLOCK ")
    cmds["create_sheets"](
        {
            "sheets": [
                {"code": "A-101", "name": "Floor Plan", "page_size": "A1"},
                {"code": "A-102", "name": "Ceiling Plan", "page_size": "A1"},
            ],
            "title_block_style": "DDOCK TITLE BLOCK ",
        }
    )
    tbb1 = fake.layer_objs[fake.layers["A-101"]][0]
    tbb2 = fake.layer_objs[fake.layers["A-102"]][0]
    fake.SetRField(tbb1, "Title Block Project Data", "Project Name", "Old Proj")
    fake.SetRField(tbb1, "Title Block Sheet Data", "Status", "SO")
    fake.SetRField(tbb2, "Title Block Sheet Data", "Status", "DO")

    got = cmds["get_title_block_data"]({})
    assert got["sheets_with_tbb"] == 2
    assert got["project_data"]["Project Name"] == "Old Proj"
    assert "Status" in got["mixed_fields"]

    upd = cmds["update_title_block_data"](
        {
            "project_data": {"Project Name": "HQ Amsterdam", "Project Number": "2026-042"},
            "sheet_data": {"Status": "FD", "Drawn By": "SK"},
        }
    )
    assert upd["updated"] == 2
    assert fake.GetRField(tbb1, "Title Block Project Data", "Project Name") == "HQ Amsterdam"
    assert fake.GetRField(tbb2, "Title Block Project Data", "Project Number") == "2026-042"
    assert fake.GetRField(tbb1, "Title Block Sheet Data", "Status") == "FD"
    assert fake.GetRField(tbb2, "Title Block Sheet Data", "Drawn By") == "SK"
