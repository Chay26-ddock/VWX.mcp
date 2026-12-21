"""Unit tests for vw_runtime/cmd_worksheet.py against a small in-memory stand-in for `vs`.

The real module runs inside Vectorworks' embedded Python; here a fake `vs` models just
the worksheet calls it uses, so the command logic (validation, layout, database rows,
number handling) is tested without Vectorworks.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import pytest

RUNTIME = Path(__file__).resolve().parents[2] / "vw_runtime"


class FakeWS:
    def __init__(self, name: str, rows: int, cols: int) -> None:
        self.name, self.rows, self.cols = name, rows, cols
        self.cells: dict[tuple[int, int], str] = {}
        self.image = None


class FakeVS(types.ModuleType):
    """Just enough of Vectorworks' `vs` worksheet API for cmd_worksheet."""

    def __init__(self) -> None:
        super().__init__("vs")
        self.objects: dict[str, object] = {}
        # objects a database row can list: (type, name, area)
        self.drawing = [("Door", "D01", 1.89), ("Door", "D02", 1.89), ("Window", "W01", 1.2)]

    # resources / lookup
    def BuildResourceList(self, t, folder, sub):  # noqa: N802
        self._list = [n for n, o in self.objects.items() if isinstance(o, FakeWS)]
        return (1, len(self._list))

    def GetNameFromResourceList(self, lid, i):  # noqa: N802
        return self._list[i - 1]

    def GetObject(self, name):  # noqa: N802
        return self.objects.get(name)

    def GetTypeN(self, h):  # noqa: N802
        return 18 if isinstance(h, FakeWS) else 3

    # worksheet structure
    def CreateWS(self, name, rows, cols):  # noqa: N802
        ws = FakeWS(name, rows, cols)
        self.objects[name] = ws
        return ws

    def GetWSRowColumnCount(self, ws):  # noqa: N802
        return (ws.rows, ws.cols)

    def InsertWSRows(self, ws, before, n):  # noqa: N802
        ws.rows += n

    def RecalculateWS(self, ws):  # noqa: N802
        pass

    def SetWSCellFormulaN(self, ws, r1, c1, r2, c2, formula):  # noqa: N802
        ws.cells[(r1, c1)] = formula

    def ClearWSCell(self, ws, r1, c1, r2, c2):  # noqa: N802
        ws.cells.pop((r1, c1), None)

    def GetWSCellFormula(self, ws, r, c):  # noqa: N802
        return ws.cells.get((r, c), "")

    def _eval(self, formula, obj=None):
        if not formula.startswith("="):
            return formula
        expr = formula[1:]
        if obj is not None:
            if expr == "N":
                return obj[1]
            if expr == "AREA":
                return obj[2]
        try:
            return float(eval(expr, {"__builtins__": {}}))  # test-only arithmetic like 2+3
        except Exception:
            return "#ERR"

    @staticmethod
    def _text(v):
        return f"{v:g}".replace(".", ",") if isinstance(v, float) else str(v)  # Dutch locale

    def GetWSCellString(self, ws, r, c):  # noqa: N802
        return self._text(self._eval(ws.cells.get((r, c), "")))

    def IsWSCellNumber(self, ws, r, c):  # noqa: N802
        return isinstance(self._eval(ws.cells.get((r, c), "")), float)

    def GetWSCellValue(self, ws, r, c):  # noqa: N802
        return self._eval(ws.cells.get((r, c), ""))

    # database rows
    def _matches(self, ws, r):
        crit = ws.cells.get((r, 0), "")
        if not crit.startswith("=DATABASE("):
            return []
        return [o for o in self.drawing if f"'{o[0]}'" in crit]

    def IsWSDatabaseRow(self, ws, r):  # noqa: N802
        return ws.cells.get((r, 0), "").startswith("=DATABASE(")

    def GetWSSubrowCount(self, ws, r):  # noqa: N802
        return len(self._matches(ws, r))

    def GetWSSubrowCellString(self, ws, r, c, s):  # noqa: N802
        return self._text(self._eval(ws.cells.get((r, c), ""), self._matches(ws, r)[s - 1]))

    def IsWSSubrowCellNumber(self, ws, r, c, s):  # noqa: N802
        return isinstance(self._eval(ws.cells.get((r, c), ""), self._matches(ws, r)[s - 1]), float)

    def GetWSSubrowCellValue(self, ws, r, c, s):  # noqa: N802
        return self._eval(ws.cells.get((r, c), ""), self._matches(ws, r)[s - 1])

    # placement
    def CreateWSImage(self, ws, pt):  # noqa: N802
        ws.image = pt
        return object()

    def GetWSImage(self, ws):  # noqa: N802
        return ws.image


@pytest.fixture
def rt(monkeypatch):
    """Load cmd_worksheet as Vectorworks does (top-level module) with fake vs + vw_utils."""
    fake = FakeVS()
    commands: dict[str, object] = {}
    utils = types.ModuleType("vw_utils")

    def command(name, mutating=True):
        def deco(fn):
            commands[name] = fn
            return fn
        return deco

    utils.command = command
    monkeypatch.setitem(sys.modules, "vs", fake)
    monkeypatch.setitem(sys.modules, "vw_utils", utils)
    spec = importlib.util.spec_from_file_location("cmd_worksheet", RUNTIME / "cmd_worksheet.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return fake, commands


def test_all_five_commands_register(rt):
    _, cmds = rt
    assert set(cmds) == {
        "list_worksheets", "read_worksheet", "create_worksheet", "set_worksheet_cells", "create_schedule"
    }


def test_create_read_and_list(rt):
    vs, cmds = rt
    res = cmds["create_worksheet"]({
        "name": "Areas", "rows": 3, "cols": 2, "place_at": [0, -3000],
        "cells": [{"row": 1, "col": 1, "value": "Total"}, {"row": 1, "col": 2, "value": "=2+3.5"}],
    })
    assert res == {"name": "Areas", "rows": 3, "cols": 2, "cells_written": 2, "placed_at": [0.0, -3000.0]}

    table = cmds["read_worksheet"]({"name": "Areas"})["table"]
    assert len(table) == 1  # empty rows skipped by default
    total = table[0]["cells"][1]
    assert total["text"] == "5,5" and total["value"] == 5.5 and total["formula"] == "=2+3.5"

    listed = cmds["list_worksheets"]({})
    assert listed["worksheets"] == [{"name": "Areas", "rows": 3, "cols": 2, "database_rows": [], "placed": True}]


def test_create_rejects_duplicate_and_bad_sizes(rt):
    _, cmds = rt
    cmds["create_worksheet"]({"name": "A", "rows": 1, "cols": 1})
    with pytest.raises(ValueError, match="already exists"):
        cmds["create_worksheet"]({"name": "A"})
    with pytest.raises(ValueError, match="between 1 and"):
        cmds["create_worksheet"]({"name": "B", "rows": 0, "cols": 1})


def test_cells_outside_worksheet_are_rejected(rt):
    _, cmds = rt
    cmds["create_worksheet"]({"name": "S", "rows": 2, "cols": 2})
    with pytest.raises(ValueError, match="outside the worksheet"):
        cmds["set_worksheet_cells"]({"name": "S", "cells": [{"row": 3, "col": 1, "value": "x"}]})
    res = cmds["set_worksheet_cells"]({"name": "S", "add_rows": 1, "cells": [{"row": 3, "col": 1, "value": "x"}]})
    assert res["rows"] == 3 and res["cells_written"] == 1


def test_unknown_worksheet_message(rt):
    _, cmds = rt
    with pytest.raises(ValueError, match="no worksheet named 'Nope'"):
        cmds["read_worksheet"]({"name": "Nope"})


def test_schedule_lists_matching_objects_with_numbers(rt):
    _, cmds = rt
    res = cmds["create_schedule"]({
        "name": "Door Schedule", "title": "Doors", "criteria": "(PON='Door')",
        "columns": [{"header": "Mark", "formula": "=N"}, {"header": "Area", "formula": "AREA"}],
    })
    assert res["objects_matched"] == 2 and res["database_row"] == 3

    table = cmds["read_worksheet"]({"name": "Door Schedule"})["table"]
    title, header, db = table
    assert title["cells"][0]["text"] == "Doors"
    assert [c["text"] for c in header["cells"]] == ["Mark", "Area"]
    assert db["database"] is True and db["criteria"] == "=DATABASE((PON='Door'))"
    assert db["column_formulas"][1]["formula"] == "=AREA"  # '=' added when missing
    marks = [row[0]["text"] for row in db["subrows"]]
    areas = [row[1]["value"] for row in db["subrows"]]
    assert marks == ["D01", "D02"] and areas == [1.89, 1.89]

    assert cmds["list_worksheets"]({})["worksheets"][0]["database_rows"] == [3]


def test_schedule_validation(rt):
    _, cmds = rt
    with pytest.raises(ValueError, match="criteria"):
        cmds["create_schedule"]({"name": "X", "columns": [{"formula": "=N"}]})
    with pytest.raises(ValueError, match="non-empty list"):
        cmds["create_schedule"]({"name": "X", "criteria": "(T=RECT)", "columns": []})
