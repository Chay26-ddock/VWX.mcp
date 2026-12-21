"""Unit tests for the area helper in vw_runtime/cmd_stats.py against a stand-in for `vs`."""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import pytest

RUNTIME = Path(__file__).resolve().parents[2] / "vw_runtime"

BBOX_M = (0.0, 0.0, 0.04, 0.03)  # a 40 x 30 mm bounding box, 0.0012 m2


class FakeVS(types.ModuleType):
    def __init__(self, harea_n, harea):
        super().__init__("vs")
        self._harea_n, self._harea = harea_n, harea

    def HAreaN(self, h):  # noqa: N802
        return self._harea_n

    def HArea(self, h):  # noqa: N802
        return self._harea

    def __getattr__(self, name):
        return lambda *a, **k: None


def _load(monkeypatch, fake):
    monkeypatch.setitem(sys.modules, "vs", fake)
    mods = {}
    for name in ("vw_utils", "cmd_stats"):
        spec = importlib.util.spec_from_file_location(name, RUNTIME / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, name, mod)
        spec.loader.exec_module(mod)
        mods[name] = mod
    return mods["cmd_stats"]


@pytest.mark.parametrize("harea_n,harea,expected_m2", [
    (600.0, None, 0.0006),  # Vectorworks 2026: HArea returns None, shape smaller than its bbox
    (None, 600.0, 0.0006),  # HAreaN unavailable: HArea still used
    (None, None, 0.0012),  # neither: bounding-box area
])
def test_safe_area(monkeypatch, harea_n, harea, expected_m2):
    mod = _load(monkeypatch, FakeVS(harea_n, harea))
    assert mod._safe_area_m2(object(), 0.001, BBOX_M) == pytest.approx(expected_m2)
