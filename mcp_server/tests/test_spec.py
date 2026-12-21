"""Unit tests for drawing specs (vectorworks_mcp/spec.py): normalising, the native-shape guard,
name checks against the drawing, doors in walls, dimensions on geometry, and the SVG preview."""

from __future__ import annotations

import math

import pytest

from vectorworks_mcp import spec as S

CTX = {
    "unit_mm": 1.0,
    "layers": ["Plan", "00 Existing Situation"],
    "classes": ["Furniture"],
    "symbols": ["Chair-01", "Table 1800"],
    "hatches": ["22 Concrete"],
    "text_styles": ["DDOCK TEXT STYLE "],
    "wall_styles": ["Partition 150"],
    "wall_style_widths": {"Partition 150": 150.0},
}


def spec(*elements, **top):
    out = {"units": "mm", "layer": "Plan", "elements": list(elements)}
    out.update(top)
    return out


def codes(result, key="errors"):
    return [i["code"] for i in result[key]]


def circle_points(cx, cy, r, step=15, stop=360):
    return [[cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a))] for a in range(0, stop, step)]


# ---------------------------------------------------------------------------------- guard
def test_poly_imitating_circle_is_refused_with_fix():
    res = S.check(spec({"id": "t", "kind": "poly", "points": circle_points(1000, 500, 600), "closed": True}), CTX)
    assert codes(res) == ["poly_imitates_circle"]
    fix = res["errors"][0]["fix"]
    assert fix["kind"] == "circle" and fix["center"] == [1000.0, 500.0] and fix["radius"] == pytest.approx(600)


def test_open_poly_imitating_arc_is_refused():
    pts = circle_points(0, 0, 900, step=10, stop=91)
    res = S.check(spec({"id": "a", "kind": "poly", "points": pts}), CTX)
    fix = res["errors"][0]["fix"]
    assert codes(res) == ["poly_imitates_arc"]
    assert fix["radius"] == pytest.approx(900) and fix["start"] == pytest.approx(0) and fix["sweep"] == pytest.approx(90)


@pytest.mark.parametrize("angle", [0, 30, -60])
def test_poly_rectangle_is_refused_even_when_rotated(angle):
    a = math.radians(angle)
    corners = [(0, 0), (800, 0), (800, 400), (0, 400)]
    pts = [[x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a)] for x, y in corners]
    res = S.check(spec({"id": "r", "kind": "poly", "points": pts + [pts[0]]}), CTX)  # closed by repeating
    assert codes(res) == ["poly_imitates_rect"]
    fix = res["errors"][0]["fix"]
    w, h = fix["p2"][0] - fix["p1"][0], fix["p2"][1] - fix["p1"][1]
    assert sorted([round(w), round(h)]) == [400, 800]


def test_real_polygons_pass_the_guard():
    hexagon = circle_points(0, 0, 500, step=60)  # a hexagonal table: 6 vertices, under the circle minimum
    l_shape = [[0, 0], [2000, 0], [2000, 600], [600, 600], [600, 1500], [0, 1500]]
    trapezoid = [[0, 0], [1000, 0], [800, 500], [200, 500]]
    filleted = [[0, 0], {"x": 600, "y": 0, "type": "arc", "radius": 100}, [600, 400], [0, 400]]
    res = S.check(spec(
        {"id": "h", "kind": "poly", "points": hexagon, "closed": True},
        {"id": "l", "kind": "poly", "points": l_shape, "closed": True},
        {"id": "z", "kind": "poly", "points": trapezoid, "closed": True},
        {"id": "f", "kind": "poly", "points": filleted, "closed": True},
    ), CTX)
    assert res["ok"], res["errors"]


def test_keep_poly_needs_a_note():
    pts = circle_points(0, 0, 300)
    res = S.check(spec({"id": "c", "kind": "poly", "points": pts, "closed": True, "keep_poly": True}), CTX)
    assert codes(res) == ["missing_note"]
    res = S.check(spec({"id": "c", "kind": "poly", "points": pts, "closed": True, "keep_poly": True,
                        "note": "traced from survey, must keep vertices"}), CTX)
    assert res["ok"]


def test_line_runs_imitating_shapes_and_collinear_lines():
    pts = circle_points(0, 0, 400, step=30)
    ring = [{"id": f"l{i}", "kind": "line", "p1": pts[i], "p2": pts[(i + 1) % len(pts)]} for i in range(len(pts))]
    box = [
        {"id": "b1", "kind": "line", "p1": [5000, 0], "p2": [6000, 0]},
        {"id": "b2", "kind": "line", "p1": [6000, 500], "p2": [6000, 0]},  # reversed on purpose
        {"id": "b3", "kind": "line", "p1": [6000, 500], "p2": [5000, 500]},
        {"id": "b4", "kind": "line", "p1": [5000, 500], "p2": [5000, 0]},
    ]
    straight = [{"id": "s1", "kind": "line", "p1": [0, 3000], "p2": [1000, 3000]},
                {"id": "s2", "kind": "line", "p1": [1000, 3000], "p2": [2500, 3000]}]
    res = S.check(spec(*ring, *box, *straight), CTX)
    assert sorted(codes(res)) == ["lines_imitate_circle", "lines_imitate_rect"]
    assert "collinear_lines" in codes(res, "warnings")


def test_fit_circle_handles_degenerate_input():
    assert S.fit_circle([(0, 0), (1, 0)]) is None
    assert S.fit_circle([(0, 0), (1, 0), (2, 0), (3, 0)]) is None  # collinear


# --------------------------------------------------------------------------- names, layers
def test_unknown_names_get_nearest_suggestions():
    res = S.check(spec(
        {"id": "s", "kind": "symbol", "name": "Chair 01", "at": [0, 0]},
        {"id": "h", "kind": "hatch", "hatch": "22 concrete", "p1": [0, 0], "p2": [100, 100]},
        {"id": "w", "kind": "wall", "p1": [0, 0], "p2": [1000, 0], "style": "Partition 100"},
        {"id": "t", "kind": "text", "at": [0, 0], "text": "x", "style": "DDOCK TEXT STYLE"},
        {"id": "c", "kind": "rect", "p1": [0, 0], "p2": [10, 10], "class": "Furnture"},
    ), CTX)
    by = {e["code"]: e for e in res["errors"]}
    assert by["unknown_symbol"]["fix"]["nearest"][0] == "Chair-01"
    assert by["unknown_hatch"]["fix"]["nearest"][0] == "22 Concrete"
    assert by["unknown_wall_style"]["fix"]["nearest"][0] == "Partition 150"
    assert by["unknown_text_style"]["fix"]["nearest"][0] == "DDOCK TEXT STYLE "
    assert "new_class" in codes(res, "warnings")


def test_layer_checks():
    assert codes(S.check(spec({"kind": "line", "p1": [0, 0], "p2": [1, 0]}, layer="Nope"), CTX))[0] == "unknown_layer"
    assert "reserved_layer" in codes(S.check(spec({"kind": "line", "p1": [0, 0], "p2": [1, 0]},
                                                  layer="00 Existing Situation"), CTX))
    assert "missing_layer" in codes(S.check({"elements": [{"kind": "line", "p1": [0, 0], "p2": [9, 0]}]}, CTX))


def test_without_context_names_are_not_checked():
    res = S.check(spec({"id": "s", "kind": "symbol", "name": "Anything", "at": [0, 0]}, layer="Whatever"))
    assert res["ok"] and "not_checked_against_drawing" in codes(res, "warnings")


# --------------------------------------------------------------------- structure & values
def test_structure_errors():
    assert codes(S.check({"elements": []}, CTX)) == ["bad_spec"]
    assert codes(S.check(spec({"kind": "line", "p1": [0, 0], "p2": [1, 0]}, units="yards"), CTX)) == ["bad_spec"]
    res = S.check(spec(
        {"id": "a", "kind": "blob"},
        {"id": "b", "kind": "circle", "center": [0, 0]},
        {"id": "b", "kind": "line", "p1": [0, 0], "p2": [5, 0]},
        {"id": "c", "kind": "line", "p1": [0, 0], "p2": [0, 0]},
        {"id": "d", "kind": "arc", "center": [0, 0], "radius": 5, "start": 0, "sweep": 360},
        {"id": "e", "kind": "rrect", "p1": [0, 0], "p2": [100, 50], "radius": 40},
        {"id": "f", "kind": "line", "p1": "nope", "p2": [1, 1]},
    ), CTX)
    assert codes(res) == ["unknown_kind", "missing_field", "duplicate_id", "bad_value", "zero_size", "bad_value",
                          "bad_value"]


def test_units_and_origin_are_applied():
    res = S.check(spec({"id": "c", "kind": "circle", "center": [1, 2], "radius": 0.5},
                       {"id": "w", "kind": "wall", "p1": [0, 0], "p2": [4, 0], "thickness": 0.1},
                       units="m", origin=[10, 0]), CTX)
    el = {e["id"]: e for e in res["spec"]["elements"]}
    assert el["c"]["center"] == [11000.0, 2000.0] and el["c"]["radius"] == 500.0
    assert el["w"]["p2"] == [14000.0, 0.0] and el["w"]["thickness"] == pytest.approx(100.0)
    assert res["spec"]["scale_to_document"] == 1000.0


def test_wall_style_width_fills_thickness():
    res = S.check(spec({"id": "w", "kind": "wall", "p1": [0, 0], "p2": [3000, 0], "style": "Partition 150"}), CTX)
    assert res["spec"]["elements"][0]["thickness"] == 150.0


# ------------------------------------------------------------------- doors & dimensions
def test_doors_must_fit_in_their_wall():
    wall = {"id": "w", "kind": "wall", "p1": [0, 0], "p2": [3000, 0], "thickness": 100}
    ok = S.check(spec(wall, {"id": "d", "kind": "door", "wall": "w", "offset": 450, "width": 900}), CTX)
    assert ok["ok"]
    res = S.check(spec(wall, {"id": "d", "kind": "door", "wall": "w", "offset": 2700, "width": 900},
                       {"id": "x", "kind": "window", "wall": "nope", "offset": 10},
                       {"id": "y", "kind": "door", "wall": "c", "offset": 10},
                       {"id": "c", "kind": "circle", "center": [0, 0], "radius": 9}), CTX)
    assert codes(res) == ["outside_wall", "wall_missing", "wall_missing"]


def test_dimensions_must_measure_drawn_geometry():
    wall = {"id": "w", "kind": "wall", "p1": [0, 0], "p2": [4800, 0], "thickness": 100}
    tbl = {"id": "t", "kind": "circle", "center": [2400, 1500], "radius": 600}
    on = [
        {"id": "d1", "kind": "dimension", "p1": [0, 50], "p2": [4800, 50]},      # wall face
        {"id": "d2", "kind": "dimension", "p1": [2400, 1500], "p2": [3000, 1500]},  # circle centre -> edge
        {"id": "d3", "kind": "dimension", "p1": [0, 0], "p2": [2400, 900]},       # wall end -> circle edge
    ]
    assert S.check(spec(wall, tbl, *on), CTX)["ok"]
    res = S.check(spec(wall, tbl, {"id": "d4", "kind": "dimension", "p1": [0, 300], "p2": [4800, 300]}), CTX)
    assert codes(res) == ["dimension_floating"] and "are not on" in res["errors"][0]["message"]


def test_duplicates_and_low_confidence_are_warned():
    el = {"kind": "rect", "p1": [0, 0], "p2": [100, 100]}
    res = S.check(spec(dict(el, id="a"), dict(el, id="b", confidence=0.4)), CTX)
    assert res["ok"] and codes(res, "warnings") == ["duplicate", "low_confidence"]


# ----------------------------------------------------------------------------- preview
def test_svg_preview_contains_every_kind():
    sp = spec(
        {"id": "w", "kind": "wall", "p1": [0, 0], "p2": [4000, 0], "thickness": 100},
        {"id": "d", "kind": "door", "wall": "w", "offset": 800, "width": 900},
        {"id": "n", "kind": "window", "wall": "w", "offset": 2500, "width": 1200},
        {"id": "c", "kind": "circle", "center": [2000, 1500], "radius": 600, "confidence": 0.5},
        {"id": "a", "kind": "arc", "center": [0, 0], "radius": 300, "start": 0, "sweep": 90},
        {"id": "r", "kind": "rrect", "p1": [100, 100], "p2": [700, 400], "radius": 50},
        {"id": "o", "kind": "oval", "p1": [0, 2000], "p2": [400, 2300]},
        {"id": "h", "kind": "hatch", "hatch": "22 Concrete", "points": [[0, 0], [500, 0], [500, 500]]},
        {"id": "s", "kind": "symbol", "name": "Chair-01", "at": [1000, 1000]},
        {"id": "sp", "kind": "space", "points": [[0, 0], [4000, 0], [4000, 3000], [0, 3000]], "name": "Meeting",
         "number": "1.01"},
        {"id": "t", "kind": "text", "at": [100, 2800], "text": "A & B"},
        {"id": "dm", "kind": "dimension", "p1": [0, -50], "p2": [4000, -50], "offset": -500},
    )
    res = S.check(sp, CTX)
    assert res["ok"], res["errors"]
    svg = S.to_svg(res["spec"])
    assert svg.startswith("<svg") and svg.endswith("</svg>")
    for needle in ("<circle", "<path", "<ellipse", "url(#hatch)", "Meeting", "A &amp; B", "#e07000", ">4000<"):
        assert needle in svg, needle
    assert svg.count("<title>") == len(sp["elements"])


def test_split_for_apply_puts_openings_last():
    res = S.check(spec({"id": "w", "kind": "wall", "p1": [0, 0], "p2": [3000, 0]},
                       {"id": "d", "kind": "door", "wall": "w", "offset": 500, "width": 900},
                       {"id": "c", "kind": "circle", "center": [0, 900], "radius": 9}), CTX)
    drawn, openings = S.split_for_apply(res["spec"])
    assert [e["id"] for e in drawn] == ["w", "c"] and [e["id"] for e in openings] == ["d"]


# ------------------------------------------------------------------------- 2D upgrades: regions
CTX2 = {**CTX, "line_types": ["ISO-02 Dashed", "Centre"]}


def plate_with_holes(**region):
    return spec(
        {"id": "p", "kind": "rect", "p1": [0, 0], "p2": [300, 200]},
        {"id": "h1", "kind": "circle", "center": [50, 50], "radius": 10},
        {"id": "h2", "kind": "circle", "center": [250, 150], "radius": 10},
        {"id": "plate", "kind": "region", "op": "subtract", "of": ["p", "h1", "h2"], "hatch": "22 Concrete",
         **region},
    )


def test_region_subtract_plate_with_holes_passes():
    res = S.check(plate_with_holes(), CTX2)
    assert res["ok"], res["errors"]
    assert res["counts"]["region"] == 1


def test_region_op_aliases_are_normalised():
    res = S.check(plate_with_holes(op="clip"), CTX2)
    assert res["ok"] and res["spec"]["elements"][-1]["op"] == "subtract"


def test_region_operand_problems():
    res = S.check(spec(
        {"id": "r", "kind": "region", "op": "union", "of": ["a", "b"]},  # before its operands
        {"id": "a", "kind": "rect", "p1": [0, 0], "p2": [10, 10]},
        {"id": "b", "kind": "line", "p1": [0, 0], "p2": [10, 0]},
        {"id": "r2", "kind": "region", "op": "union", "of": ["a", "zz"]},
    ), CTX2)
    c = codes(res)
    assert "region_operand_order" in c and "region_operand_not_closed" in c
    assert "region_operand_missing" in c


def test_region_operand_cannot_be_used_twice_but_offset_keeps_it():
    base = [{"id": "a", "kind": "rect", "p1": [0, 0], "p2": [10, 10]},
            {"id": "b", "kind": "circle", "center": [10, 10], "radius": 4}]
    res = S.check(spec(*base, {"id": "u1", "kind": "region", "op": "union", "of": ["a", "b"]},
                       {"id": "u2", "kind": "region", "op": "intersect", "of": ["a", "b"]}), CTX2)
    assert "region_operand_reused" in codes(res)
    res = S.check(spec(*base, {"id": "o", "kind": "region", "op": "offset", "of": ["a"], "distance": 5},
                       {"id": "u", "kind": "region", "op": "union", "of": ["a", "b"]}), CTX2)
    assert res["ok"], res["errors"]


def test_region_offset_needs_one_id_and_a_distance():
    res = S.check(spec({"id": "a", "kind": "rect", "p1": [0, 0], "p2": [10, 10]},
                       {"id": "o", "kind": "region", "op": "offset", "of": ["a"]}), CTX2)
    assert "bad_value" in codes(res)


def test_region_distance_is_converted_to_document_units():
    s = spec({"id": "a", "kind": "rect", "p1": [0, 0], "p2": [1, 1]},
             {"id": "o", "kind": "region", "op": "offset", "of": ["a"], "distance": 0.05}, units="m")
    res = S.check(s, CTX2)
    assert res["spec"]["elements"][1]["distance"] == pytest.approx(50.0)


def test_wrap_width_is_converted_to_document_units():
    s = spec({"id": "t", "kind": "text", "at": [0, 0], "text": "Note", "wrap_width": 1.2}, units="m")
    assert S.check(s, CTX2)["spec"]["elements"][0]["wrap_width"] == pytest.approx(1200.0)


# ---------------------------------------------------------------- hatches, line types, markers
def test_hatch_attribute_on_closed_shapes_only():
    ok = S.check(spec({"id": "c", "kind": "circle", "center": [0, 0], "radius": 50, "hatch": "22 Concrete"}), CTX2)
    assert ok["ok"], ok["errors"]
    bad = S.check(spec({"id": "l", "kind": "line", "p1": [0, 0], "p2": [50, 0], "hatch": "22 Concrete"},
                       {"id": "p", "kind": "poly", "points": [[0, 0], [10, 5], [20, 0]], "hatch": "22 Concrete"}),
                  CTX2)
    assert codes(bad).count("hatch_needs_closed_shape") == 2


def test_hatch_with_fill_colour_conflicts_and_unknown_hatch_has_fix():
    res = S.check(spec({"id": "r", "kind": "rect", "p1": [0, 0], "p2": [10, 10], "hatch": "22 Concrete",
                        "fill_rgb": [255, 0, 0]},
                       {"id": "r2", "kind": "rect", "p1": [20, 0], "p2": [30, 10], "hatch": "22 Concret"}), CTX2)
    assert "hatch_fill_conflict" in codes(res)
    unknown = [e for e in res["errors"] if e["code"] == "unknown_hatch"][0]
    assert unknown["fix"]["nearest"] == ["22 Concrete"]


def test_line_type_names_are_checked_when_the_drawing_lists_them():
    res = S.check(spec({"id": "l", "kind": "line", "p1": [0, 0], "p2": [50, 0], "line_type": "ISO-02 Dash"}), CTX2)
    assert "unknown_line_type" in codes(res)
    res = S.check(spec({"id": "l", "kind": "line", "p1": [0, 0], "p2": [50, 0], "line_type": "Centre"}), CTX2)
    assert res["ok"]
    # an older plugin without line_types in the context: not checked
    assert S.check(spec({"id": "l", "kind": "line", "p1": [0, 0], "p2": [50, 0], "line_type": "Whatever"}), CTX)["ok"]


def test_markers_on_closed_shapes_warn():
    res = S.check(spec({"id": "r", "kind": "rect", "p1": [0, 0], "p2": [10, 10], "end_marker": True}), CTX2)
    assert "marker_ignored" in codes(res, "warnings")


def test_preview_draws_hatch_dashes_arrows_and_region_offset():
    s = spec({"id": "c", "kind": "circle", "center": [0, 0], "radius": 50, "hatch": "22 Concrete"},
             {"id": "l", "kind": "line", "p1": [0, 0], "p2": [100, 0], "line_type": "Centre", "end_marker": True},
             {"id": "o", "kind": "region", "op": "offset", "of": ["c"], "distance": 10},
             {"id": "e", "kind": "oval", "p1": [200, 0], "p2": [300, 50], "angle": 30})
    svg = S.to_svg(S.check(s, CTX2)["spec"])
    assert 'fill="url(#hatch)"' in svg and "stroke-dasharray" in svg and 'marker-end="url(#arrow)"' in svg
    assert 'r="60.00"' in svg and "rotate(-30" in svg
