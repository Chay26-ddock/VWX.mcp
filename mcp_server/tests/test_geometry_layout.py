"""Unit tests for pure-Python 2D geometry (`geometry.py`) and offline layout engine (`layout.py`)."""

from __future__ import annotations

import math

import pytest

from vectorworks_mcp import geometry as g
from vectorworks_mcp import layout as L
from vectorworks_mcp import standards as S


# ------------------------------------------------------------ geometry tests
def test_area_ccw_centroid_and_obb():
    # Clockwise 10 x 4 rectangle
    rect_cw = [(0, 0), (0, 4), (10, 4), (10, 0)]
    assert g.signed_area(rect_cw) == pytest.approx(-40.0)
    assert g.area(rect_cw) == pytest.approx(40.0)

    ccw = g.ensure_ccw(rect_cw)
    assert g.signed_area(ccw) == pytest.approx(40.0)
    assert g.centroid(ccw) == pytest.approx((5.0, 2.0))
    assert g.obb_size(ccw) == pytest.approx((10.0, 4.0))
    assert g.principal_angle(ccw) == pytest.approx(0.0)


def test_rotated_obb_principal_angle():
    # 20 x 5 rectangle rotated 30 degrees CCW
    poly = g.rect_corners(100.0, 200.0, 20.0, 5.0, 30.0)
    long_s, short_s = g.obb_size(poly)
    assert long_s == pytest.approx(20.0, abs=1e-4)
    assert short_s == pytest.approx(5.0, abs=1e-4)
    assert g.principal_angle(poly) == pytest.approx(30.0, abs=1e-4)


def test_concave_poly_inside_poly():
    # L-shaped room (concave reflex vertex at (5, 5))
    l_room = [(0, 0), (10, 0), (10, 5), (5, 5), (5, 10), (0, 10)]
    inside_box = g.rect_corners(2.5, 2.5, 4.0, 4.0)
    assert g.poly_inside_poly(inside_box, l_room) is True

    # Box spanning the notch cutout must NOT be inside
    notch_box = g.rect_corners(6.0, 6.0, 4.0, 4.0)
    assert g.poly_inside_poly(notch_box, l_room) is False


def test_convex_overlap_touching_vs_overlapping():
    a = g.rect_corners(0, 0, 2, 2)
    touching = g.rect_corners(2, 0, 2, 2)
    overlapping = g.rect_corners(1.5, 0, 2, 2)
    assert g.convex_overlap(a, touching) is False
    assert g.convex_overlap(a, overlapping) is True


def test_pole_of_inaccessibility():
    room = [(0, 0), (10000, 0), (10000, 6000), (0, 6000)]
    pt, radius = g.pole_of_inaccessibility(room, steps=40)
    assert radius == pytest.approx(3000.0, abs=150.0)
    assert 2500.0 <= pt[0] <= 7500.0
    assert pt[1] == pytest.approx(3000.0, abs=150.0)


# ------------------------------------------------------------ layout tests
def test_plan_rows_perimeter_and_circulation():
    # 10m x 6m room in mm
    room = [(0, 0), (10000, 0), (10000, 6000), (0, 6000)]
    plan = L.Plan("office_a", room, unit_to_m=0.001, name="Open Office")

    door_res = L.add_door(plan, 5000, 0, width=1000, hinge="start", swing="in", landing=500)
    assert door_res["swing_zone_added"] is True
    assert len(plan.doors) == 1
    assert len(plan.keepout) == 2  # swing + landing

    desk = L.Spec("Desk_1600x800", 1600, 800, front_deg=270.0, offset=(50.0, -25.0))
    row_res = L.add_rows(
        plan,
        desk,
        aisle=1400,
        gap=100,
        wall_clearance=1000,
        pair_rows=True,
        pair_style="back_to_back",
        pair_gap=50,
    )
    assert row_res["added"] >= 8

    circ = L.check_circulation(plan, clear_width=900.0, turning_diameter=1500.0)
    assert circ["passed"] is True
    assert circ["inaccessible_count"] == 0
    assert circ["turning_circle_ok"] is True

    # Narrow circulation requirement (clear_width > aisle) should fail
    tight = L.check_circulation(plan, clear_width=2000.0)
    assert tight["passed"] is False

    bal = L.visual_balance(plan)
    assert bal is not None
    assert "offset_mm" in bal

    # Verify placement_batch_items applies rotated symbol offset cleanly
    batch = L.placement_batch_items(plan)
    assert len(batch) == len(plan.placements)
    for item, pl in zip(batch, plan.placements):
        assert item["k"] == "symbol"
        assert item["name"] == "Desk_1600x800"
        rx, ry = g.rot((50.0, -25.0), pl["rot"])
        assert item["x"] == pytest.approx(pl["cx"] - rx)
        assert item["y"] == pytest.approx(pl["cy"] - ry)

    # Roundtrip serialization
    restored = L.Plan.from_dict(plan.to_dict())
    assert len(restored.placements) == len(plan.placements)
    assert len(restored.doors) == 1


def test_table_cluster_and_remove_group():
    room = [(0, 0), (6000, 0), (6000, 5000), (0, 5000)]
    plan = L.Plan("meeting", room, unit_to_m=0.001)
    table = L.Spec("MeetTable", 2400, 1200)
    chair = L.Spec("Chair", 550, 550)

    res = L.add_table_cluster(
        plan,
        table,
        chair,
        chairs_long=3,
        chairs_ends=1,
        chair_gap=150,
        chair_pullout=100,
        circulation=900,
    )
    assert res["added"] == 1 + 6 + 2  # 1 table + 3*2 long + 1*2 ends
    assert res["chairs"] == 8

    gid = res["group"]
    plan.remove_group(gid)
    assert len(plan.placements) == 0
    assert len(plan.groups) == 0


def test_perimeter_respects_obstacles():
    room = [(0, 0), (8000, 0), (8000, 4000), (0, 4000)]
    # Column obstacle right on the bottom wall
    col = [(3500, 0), (4500, 0), (4500, 1000), (3500, 1000)]
    plan = L.Plan("storage", room, obstacles=[col], unit_to_m=0.001)
    locker = L.Spec("Locker", 800, 500)

    res = L.add_perimeter(plan, locker, gap=50, edges=[0], wall_gap=10)
    assert res["added"] > 0
    for pl in plan.placements:
        corners = g.rect_corners(pl["cx"], pl["cy"], pl["w"], pl["d"], pl["rot"])
        assert not g.convex_overlap(corners, col)


def test_standards_reserved_layer_guard():
    for variant in (
        "00 Existing Situation",
        "00-Existing Situation",
        "00_existing_situation",
        "00ExistingSituation",
    ):
        assert S.is_reserved_layer(variant) is True
        refusal = S.guard_reserved_layers(variant)
        assert refusal is not None and refusal["ok"] is False
    assert S.is_reserved_layer("00 Furniture Plan") is False
    assert S.guard_reserved_layers("00 Furniture Plan") is None


def test_canonical_ddock_140_classes_and_exact_spellings():
    assert len(S.DDOCK_CLASS_GROUPS) == 30
    assert len(S.DDOCK_CLASSES) == 140
    assert len(S.DDOCK_CLASS_SET) == 140
    assert len(S.CLASSES) == 140

    # Exact canonical spellings preserved verbatim
    for exact in (
        "00 BASIS-text & dimensions",
        "06 DETAILS-nautural stone",
        "09 ZONE-fire wbdbo 60",
        "09 ZONE-space",
        "22 INNER WALL-system wall glass",
        "42 INNER WALL FINISH-TAG",
        "43 FLOOR FINISH-TAGS",
        "45 PLAFONDAFWERKING-tekst & maatvoering",
        "72 MILLWORK-shade& blinds",
        "80 CURTAIN-text and dimentions",
        "82 STANDARD FURNITURE-Reuse furniture tag",
        "90 TERRAIN-indoor plants & trees",
    ):
        assert S.is_ddock_class(exact) is True
        assert S.find_class(exact) is not None

    # Non-canonical / legacy names must NOT pass is_ddock_class
    assert S.is_ddock_class("22-1_InternalWalls_NonLoad") is False
    assert S.is_ddock_class("None", include_builtins=False) is False
    assert S.is_ddock_class("None", include_builtins=True) is True
    assert S.ROLE_CLASS["table"] == "82 STANDARD FURNITURE-new furniture"
    assert S.ROLE_CLASS["perimeter"] == "72 MILLWORK-new furniture"
