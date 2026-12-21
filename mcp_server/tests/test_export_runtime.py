"""Unit tests for the export_3d command in vw_runtime/cmd_io.py against a stand-in for `vs`.

The fake export functions write a small file (or nothing, to simulate Vectorworks failing) and
record their arguments, so the tests check path handling, scope mapping and error messages.
"""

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
        self.write = True  # False: the export "succeeds" but writes no file

    def _out(self, name, path, *args):
        self.calls.append((name, path, *args))
        if self.write:
            Path(path).write_bytes(b"solid data")
        return self.write

    def ExportSTEP(self, path, surfaces):  # noqa: N802
        return self._out("step", path, surfaces)

    def ExportSAT(self, path, surfaces):  # noqa: N802
        return self._out("sat", path, surfaces)

    def ExportIGES(self, path, surfaces):  # noqa: N802
        return self._out("iges", path, surfaces)

    def ExportSTL(self, path, binary, quality, scope):  # noqa: N802
        return self._out("stl", path, binary, quality, scope)

    def __getattr__(self, name):  # anything else the module touches at import time
        return lambda *a, **k: None


@pytest.fixture
def rt(monkeypatch):
    fake = FakeVS()
    monkeypatch.setitem(sys.modules, "vs", fake)
    mods = {}
    for name in ("vw_utils", "cmd_io"):
        spec = importlib.util.spec_from_file_location(name, RUNTIME / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, name, mod)
        spec.loader.exec_module(mod)
        mods[name] = mod
    return fake, mods["vw_utils"].COMMANDS, mods["vw_utils"].MUTATING_COMMANDS


def test_export_3d_is_read_only(rt):
    _, commands, mutating = rt
    assert "export_3d" in commands and "export_3d" not in mutating


@pytest.mark.parametrize(
    "fmt,name,call",
    [
        ("step", "m.step", ("step", True)),
        ("stp", "m.stp", ("step", True)),
        ("sat", "m.sat", ("sat", True)),
        ("iges", "m.igs", ("iges", True)),
    ],
)
def test_export_3d_solid_formats(rt, tmp_path, fmt, name, call):
    fake, commands, _ = rt
    path = tmp_path / "out" / name
    res = commands["export_3d"]({"format": fmt, "path": str(path), "solids_as_surfaces": True})
    assert res["path"] == str(path) and res["size_bytes"] == len(b"solid data")
    assert res["scope"] == "all visible 3D objects" and res["solids_as_surfaces"] is True
    assert fake.calls == [(call[0], str(path), call[1])]


def test_export_3d_stl_scope_quality_and_ascii(rt, tmp_path):
    fake, commands, _ = rt
    path = tmp_path / "m.stl"
    res = commands["export_3d"]({"format": "STL", "path": str(path), "scope": "selected", "quality": 80,
                                 "binary": False})
    assert res["format"] == "stl" and res["scope"] == "selected" and res["binary"] is False
    assert fake.calls == [("stl", str(path), False, 80.0, 0)]
    commands["export_3d"]({"format": "stl", "path": str(path)})
    assert fake.calls[-1] == ("stl", str(path), True, 50.0, 2)


def test_export_3d_replaces_existing_file(rt, tmp_path):
    fake, commands, _ = rt
    path = tmp_path / "m.sat"
    path.write_bytes(b"old old old old old old")
    res = commands["export_3d"]({"format": "sat", "path": str(path)})
    assert res["size_bytes"] == len(b"solid data")


def test_export_3d_expands_home(rt, tmp_path, monkeypatch):
    fake, commands, _ = rt
    monkeypatch.setenv("HOME", str(tmp_path))
    res = commands["export_3d"]({"format": "step", "path": "~/exports/m.step"})
    assert res["path"] == str(tmp_path / "exports" / "m.step")


@pytest.mark.parametrize(
    "args,message",
    [
        ({"format": "obj", "path": "/tmp/m.obj"}, "format must be one of"),
        ({"format": "step", "path": "m.step"}, "absolute file path"),
        ({"format": "step", "path": "/tmp/m.sat"}, "must end in .step or .stp"),
        ({"format": "stl", "path": "/tmp/m.stl", "scope": "visible"}, "scope must be one of"),
        ({"format": "stl", "path": "/tmp/m.stl", "quality": 120}, "between 0"),
    ],
)
def test_export_3d_rejects_bad_arguments(rt, args, message):
    fake, commands, _ = rt
    with pytest.raises(ValueError, match=message):
        commands["export_3d"](args)
    assert fake.calls == []


def test_export_3d_reports_missing_output(rt, tmp_path):
    fake, commands, _ = rt
    fake.write = False
    with pytest.raises(RuntimeError, match="no visible 3D objects"):
        commands["export_3d"]({"format": "step", "path": str(tmp_path / "m.step")})
    with pytest.raises(RuntimeError, match="Nothing 3D is selected"):
        commands["export_3d"]({"format": "stl", "path": str(tmp_path / "m.stl"), "scope": "selected"})
