"""Drawing specs: a JSON description of a 2D drawing made only of native Vectorworks objects.

A spec sits between interpreting an instruction (by Claude) and drawing it (vw_spec_apply). This
module needs no Vectorworks: it normalises a spec, checks it (including the native-shape guard that
refuses polylines or line runs that imitate circles, arcs and rectangles), and renders an SVG
preview. The drawing itself happens in vw_runtime/cmd_spec.py (apply_spec) plus the native
insert_opening command for doors and windows.

Spec (version 1)::

    {
      "version": 1,
      "units": "mm",                 # mm, cm, m, in or ft; converted to document units on apply
      "layer": "Design Layer-1",     # target design layer
      "origin": [0, 0],              # added to every coordinate
      "elements": [ {"id": "w1", "kind": "wall", "p1": [0, 0], "p2": [4800, 0], ...}, ... ],
      "questions": ["..."]           # open questions for the designer (optional)
    }

Every element may carry: id, class, confidence (0-1), note, fill_rgb, no_fill, pen_rgb,
line_weight_mm, by_class, hatch (named hatch; closed shapes), line_type (named line type, e.g. a
dashed hidden line or a centre line), start_marker / end_marker / marker_size_mm (arrowheads on
lines, arcs and open polylines), and keep_poly (poly only; skips the native-shape guard, needs a note).

Complex outlines are built from native parts with a ``region`` element instead of being traced:

    {"id": "plate", "kind": "region", "op": "subtract", "of": ["slab", "hole1", "hole2"]}

op is union (Add Surface), subtract (Clip Surface: cut the later ids out of the first; a cutter
fully inside makes a hole), intersect (Intersect Surface) or offset (one id by ``distance``,
+ outward). The operands must be closed shapes drawn earlier in the spec (or earlier regions); they
are consumed (offset keeps its source unless keep_originals is false). Style keys on the region are
applied to the result.
"""

from __future__ import annotations

import copy
import difflib
import html
import math
from typing import Any

from .standards import is_reserved_layer

SPEC_VERSION = 1

UNIT_MM = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4, "ft": 304.8}

# Required fields per kind (besides the common ones).
KINDS: dict[str, tuple[str, ...]] = {
    "line": ("p1", "p2"),
    "rect": ("p1", "p2"),
    "rrect": ("p1", "p2", "radius"),
    "circle": ("center", "radius"),
    "arc": ("center", "radius", "start", "sweep"),
    "oval": ("p1", "p2"),
    "poly": ("points",),
    "hatch": ("hatch",),
    "wall": ("p1", "p2"),
    "door": ("wall", "offset"),
    "window": ("wall", "offset"),
    "symbol": ("name", "at"),
    "space": ("points",),
    "text": ("at", "text"),
    "dimension": ("p1", "p2"),
    "region": ("op", "of"),
}

POINT_FIELDS = ("p1", "p2", "center", "at")
LENGTH_FIELDS = ("radius", "thickness", "height", "offset", "width", "elevation", "fillet_radius", "wrap_width",
                 "distance")
STYLE_FIELDS = ("class", "fill_rgb", "no_fill", "pen_rgb", "line_weight_mm", "by_class", "hatch", "line_type",
                "start_marker", "end_marker", "marker_size_mm")
REGION_OPS = ("union", "subtract", "intersect", "offset")
REGION_ALIASES = {"add": "union", "combine": "union", "clip": "subtract", "difference": "subtract",
                  "cut": "subtract", "intersection": "intersect"}
# Kinds that are closed 2D shapes (a poly only when closed); only these take a hatch or a region op.
CLOSED_KINDS = ("rect", "rrect", "circle", "oval", "hatch", "region")
OPEN_KINDS = ("line", "arc")
OPENING_KINDS = ("door", "window")

# Guard thresholds.
MIN_CIRCLE_VERTICES = 8  # a closed run with fewer vertices may be a real polygon (hexagonal table)
MIN_ARC_VERTICES = 5
RIGHT_ANGLE_TOL_DEG = 0.5


class SpecError(ValueError):
    """The spec cannot be read at all (not a dict, no elements, ...)."""


# --------------------------------------------------------------------------------------- geometry
Pt = tuple[float, float]


def _pt(v: Any) -> Pt:
    if isinstance(v, dict):
        return float(v["x"]), float(v["y"])
    if not isinstance(v, (list, tuple)) or len(v) < 2:
        raise ValueError("a point must be [x, y]")
    return float(v[0]), float(v[1])


def _dist(a: Pt, b: Pt) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _seg_dist(p: Pt, a: Pt, b: Pt) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    ll = dx * dx + dy * dy
    if ll == 0.0:
        return _dist(p, a)
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / ll))
    return _dist(p, (a[0] + t * dx, a[1] + t * dy))


def _solve3(m: list[list[float]], v: list[float]) -> list[float] | None:
    """Solve a 3x3 linear system with Gaussian elimination; None if singular."""
    a = [row[:] + [v[i]] for i, row in enumerate(m)]
    for c in range(3):
        piv = max(range(c, 3), key=lambda r: abs(a[r][c]))
        if abs(a[piv][c]) < 1e-12:
            return None
        a[c], a[piv] = a[piv], a[c]
        for r in range(3):
            if r != c:
                f = a[r][c] / a[c][c]
                for k in range(c, 4):
                    a[r][k] -= f * a[c][k]
    return [a[i][3] / a[i][i] for i in range(3)]


def fit_circle(points: list[Pt]) -> tuple[Pt, float, float] | None:
    """Least-squares circle through points: (center, radius, largest deviation), or None."""
    if len(points) < 3:
        return None
    # Shift to the centroid for numerical stability.
    mx = sum(p[0] for p in points) / len(points)
    my = sum(p[1] for p in points) / len(points)
    pts = [(p[0] - mx, p[1] - my) for p in points]
    sxx = sum(x * x for x, _ in pts)
    syy = sum(y * y for _, y in pts)
    sxy = sum(x * y for x, y in pts)
    sx = sum(x for x, _ in pts)
    sy = sum(y for _, y in pts)
    n = float(len(pts))
    sz = [x * x + y * y for x, y in pts]
    rhs = [-sum(z * x for z, (x, _) in zip(sz, pts)), -sum(z * y for z, (_, y) in zip(sz, pts)), -sum(sz)]
    sol = _solve3([[sxx, sxy, sx], [sxy, syy, sy], [sx, sy, n]], rhs)
    if sol is None:
        return None
    d, e, f = sol
    cx, cy = -d / 2.0, -e / 2.0
    r2 = cx * cx + cy * cy - f
    if r2 <= 0.0:
        return None
    r = math.sqrt(r2)
    dev = max(abs(math.hypot(x - cx, y - cy) - r) for x, y in pts)
    return (cx + mx, cy + my), r, dev


def _strip_closing(points: list[Pt], tol: float) -> tuple[list[Pt], bool]:
    """Remove a repeated closing point; report whether the run was closed by it."""
    if len(points) > 2 and _dist(points[0], points[-1]) <= tol:
        return points[:-1], True
    return points, False


def _drop_collinear(points: list[Pt], closed: bool, tol: float) -> list[Pt]:
    out = list(points)
    changed = True
    while changed and len(out) > (3 if closed else 2):
        changed = False
        n = len(out)
        rng = range(n) if closed else range(1, n - 1)
        for i in rng:
            a, b, c = out[i - 1], out[i], out[(i + 1) % n]
            if _seg_dist(b, a, c) <= tol and _dist(a, c) > tol:
                del out[i]
                changed = True
                break
    return out


def _angle_at(a: Pt, b: Pt, c: Pt) -> float:
    v1 = (a[0] - b[0], a[1] - b[1])
    v2 = (c[0] - b[0], c[1] - b[1])
    n1, n2 = math.hypot(*v1), math.hypot(*v2)
    if n1 == 0.0 or n2 == 0.0:
        return 0.0
    cosv = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (n1 * n2)))
    return math.degrees(math.acos(cosv))


def rect_from_corners(corners: list[Pt]) -> dict[str, Any]:
    """A rect element (p1, p2 and angle about the centre) for 4 right-angled corners."""
    a, b, _, d = corners
    angle = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
    # Normalise so the angle is within (-45, 45]: then width/height follow the drawing axes.
    w, h = _dist(a, b), _dist(a, d)
    while angle <= -45.0:
        angle += 90.0
        w, h = h, w
    while angle > 45.0:
        angle -= 90.0
        w, h = h, w
    cx = sum(p[0] for p in corners) / 4.0
    cy = sum(p[1] for p in corners) / 4.0
    out = {
        "kind": "rect",
        "p1": [round(cx - w / 2.0, 3), round(cy - h / 2.0, 3)],
        "p2": [round(cx + w / 2.0, 3), round(cy + h / 2.0, 3)],
    }
    if abs(angle) > 1e-6:
        out["angle"] = round(angle, 4)
    return out


def classify_run(points: list[Pt], closed: bool, tol: float) -> dict[str, Any] | None:
    """If a run of straight segments imitates a native shape, return that shape as an element."""
    pts, closed_by_point = _strip_closing(points, tol)
    closed = closed or closed_by_point
    simple = _drop_collinear(pts, closed, tol)
    if closed and len(simple) == 4:
        if all(abs(_angle_at(simple[i - 1], simple[i], simple[(i + 1) % 4]) - 90.0) <= RIGHT_ANGLE_TOL_DEG
               for i in range(4)):
            return rect_from_corners(simple)
    need = MIN_CIRCLE_VERTICES if closed else MIN_ARC_VERTICES
    if len(pts) < need:
        return None
    fit = fit_circle(pts)
    if fit is None:
        return None
    (cx, cy), r, dev = fit
    if dev > max(tol, 0.01 * r) or r > 1e6:
        return None
    if closed:
        return {"kind": "circle", "center": [round(cx, 3), round(cy, 3)], "radius": round(r, 3)}
    angs = [math.degrees(math.atan2(p[1] - cy, p[0] - cx)) for p in pts]
    sweep = 0.0
    for i in range(1, len(angs)):
        d = (angs[i] - angs[i - 1] + 180.0) % 360.0 - 180.0
        sweep += d
    if abs(sweep) < 10.0:
        return None
    if abs(sweep) >= 359.0:
        return {"kind": "circle", "center": [round(cx, 3), round(cy, 3)], "radius": round(r, 3)}
    return {
        "kind": "arc",
        "center": [round(cx, 3), round(cy, 3)],
        "radius": round(r, 3),
        "start": round(angs[0], 4),
        "sweep": round(sweep, 4),
    }


# ----------------------------------------------------------------------------------- normalising
def _scale_point(v: Any, f: float, origin: Pt) -> Any:
    if isinstance(v, dict):
        out = dict(v)
        out["x"] = float(v["x"]) * f + origin[0]
        out["y"] = float(v["y"]) * f + origin[1]
        if out.get("radius") is not None:
            out["radius"] = float(v["radius"]) * f
        return out
    x, y = _pt(v)
    return [x * f + origin[0], y * f + origin[1]]


def normalize(spec: dict[str, Any], doc_unit_mm: float | None = None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Return (normalised spec in document units with origin applied, problems).

    Element ids are filled in (e1, e2, ...). Problems are errors about the structure of single
    elements; the element is left out of the normalised spec when it cannot be read."""
    if not isinstance(spec, dict):
        raise SpecError("the spec must be a JSON object")
    elements = spec.get("elements")
    if not isinstance(elements, list) or not elements:
        raise SpecError("the spec needs a non-empty 'elements' list")
    if int(spec.get("version", SPEC_VERSION)) != SPEC_VERSION:
        raise SpecError("only spec version 1 is supported")
    units = str(spec.get("units") or "").strip().lower() or None
    if units is not None and units not in UNIT_MM:
        raise SpecError("units must be one of %s" % ", ".join(UNIT_MM))
    factor = 1.0
    if units is not None and doc_unit_mm:
        factor = UNIT_MM[units] / float(doc_unit_mm)
    try:
        ox, oy = _pt(spec.get("origin") or [0, 0])
    except (ValueError, KeyError, TypeError):
        raise SpecError("origin must be [x, y]") from None
    origin = (ox * factor, oy * factor)

    out_elems: list[dict[str, Any]] = []
    problems: list[dict[str, Any]] = []
    seen: set[str] = set()
    for i, raw in enumerate(elements, start=1):
        if not isinstance(raw, dict):
            problems.append(_issue(f"e{i}", None, "bad_element", "each element must be a JSON object"))
            continue
        el = copy.deepcopy(raw)
        el_id = str(el.get("id") or f"e{i}")
        if el_id in seen:
            problems.append(_issue(el_id, el.get("kind"), "duplicate_id", f"id '{el_id}' is used twice"))
            continue
        seen.add(el_id)
        el["id"] = el_id
        kind = str(el.get("kind") or el.get("k") or "").lower()
        el.pop("k", None)
        if kind not in KINDS:
            problems.append(_issue(el_id, kind or None, "unknown_kind",
                                   f"unknown kind '{kind}'; use one of {', '.join(KINDS)}"))
            continue
        el["kind"] = kind
        if kind == "region":
            op = str(el.get("op") or "").strip().lower()
            el["op"] = REGION_ALIASES.get(op, op) or None
            if isinstance(el.get("of"), str):
                el["of"] = [el["of"]]
        missing = [f for f in KINDS[kind] if el.get(f) is None]
        if kind == "hatch" and el.get("points") is None and (el.get("p1") is None or el.get("p2") is None):
            missing.append("points (or p1 and p2)")
        if missing:
            problems.append(_issue(el_id, kind, "missing_field", "missing " + ", ".join(missing)))
            continue
        try:
            for f in POINT_FIELDS:
                if el.get(f) is not None:
                    el[f] = _scale_point(el[f], factor, origin)
            if el.get("points") is not None:
                if not isinstance(el["points"], list):
                    raise ValueError("points must be a list")
                el["points"] = [_scale_point(p, factor, origin) for p in el["points"]]
            for f in LENGTH_FIELDS:
                if el.get(f) is not None:
                    el[f] = float(el[f]) * factor
            for f in ("start", "sweep", "angle", "rotation"):
                if el.get(f) is not None:
                    el[f] = float(el[f])
            if el.get("confidence") is not None:
                el["confidence"] = max(0.0, min(1.0, float(el["confidence"])))
        except (ValueError, KeyError, TypeError) as exc:
            problems.append(_issue(el_id, kind, "bad_value", str(exc)))
            continue
        out_elems.append(el)

    norm = {k: v for k, v in spec.items() if k not in ("elements", "origin", "units")}
    norm["version"] = SPEC_VERSION
    norm["elements"] = out_elems
    norm["origin_applied"] = [ox, oy]
    norm["units_given"] = units
    norm["scale_to_document"] = factor
    return norm, problems


def _issue(el_id: str | None, kind: str | None, code: str, message: str, fix: Any = None) -> dict[str, Any]:
    out: dict[str, Any] = {"id": el_id, "kind": kind, "code": code, "message": message}
    if fix is not None:
        out["fix"] = fix
    return out


# ------------------------------------------------------------------------------------- checking
def _points_of(el: dict[str, Any]) -> list[Pt]:
    return [_pt(p) for p in el.get("points") or []]


def _has_curved_vertices(el: dict[str, Any]) -> bool:
    for p in el.get("points") or []:
        if isinstance(p, dict) and (str(p.get("type", "corner")).lower() not in ("corner", "0")
                                    or float(p.get("radius") or 0) > 0):
            return True
    return bool(el.get("fillet_radius"))


def _snap_key(p: Pt, tol: float) -> tuple[int, int]:
    return round(p[0] / tol), round(p[1] / tol)


def _line_runs(lines: list[dict[str, Any]], tol: float) -> list[tuple[list[str], list[Pt], bool]]:
    """Chains of line elements joined end to end: (ids, points, closed)."""
    nodes: dict[tuple[int, int], list[tuple[int, int]]] = {}
    ends: list[tuple[tuple[int, int], tuple[int, int]]] = []
    pts: dict[tuple[int, int], Pt] = {}
    for i, ln in enumerate(lines):
        a, b = _pt(ln["p1"]), _pt(ln["p2"])
        ka, kb = _snap_key(a, tol), _snap_key(b, tol)
        pts.setdefault(ka, a)
        pts.setdefault(kb, b)
        ends.append((ka, kb))
        nodes.setdefault(ka, []).append((i, 0))
        nodes.setdefault(kb, []).append((i, 1))
    used: set[int] = set()
    runs = []
    for start in range(len(lines)):
        if start in used:
            continue
        # Walk back to a chain end (a node of degree != 2), then forward.
        i, side = start, 0
        visited = {start}
        while True:
            node = ends[i][side]
            nxt = [e for e in nodes[node] if e[0] != i]
            if len(nodes[node]) != 2 or not nxt or nxt[0][0] in visited:
                break
            i, side = nxt[0][0], 1 - nxt[0][1]
            visited.add(i)
        # Now walk forward from line i, leaving through the other end.
        side = 1 - side
        chain = [i]
        seq = [pts[ends[i][1 - side]], pts[ends[i][side]]]
        used.add(i)
        closed = False
        while True:
            node = ends[i][side]
            nxt = [e for e in nodes[node] if e[0] != i]
            if len(nodes[node]) != 2 or not nxt:
                break
            j, jside = nxt[0]
            if j in used:
                closed = j == chain[0]
                break
            used.add(j)
            chain.append(j)
            i, side = j, 1 - jside
            seq.append(pts[ends[i][side]])
        runs.append(([lines[k]["id"] for k in chain], seq, closed))
    return runs


def _nearest(name: str, names: list[str]) -> list[str]:
    return difflib.get_close_matches(name, names, n=3, cutoff=0.5)


def _anchor_geometry(elems: list[dict[str, Any]]) -> tuple[list[Pt], list[tuple[Pt, Pt]], list[tuple[Pt, float]]]:
    """Vertices, segments and circles a dimension may attach to."""
    verts: list[Pt] = []
    segs: list[tuple[Pt, Pt]] = []
    circles: list[tuple[Pt, float]] = []
    for el in elems:
        k = el["kind"]
        try:
            if k in ("line",):
                a, b = _pt(el["p1"]), _pt(el["p2"])
                verts += [a, b]
                segs.append((a, b))
            elif k in ("rect", "rrect", "oval") or (k == "hatch" and el.get("points") is None):
                cs = _rect_corners(el)
                verts += cs
                segs += [(cs[i], cs[(i + 1) % 4]) for i in range(4)]
            elif k in ("poly", "space", "hatch"):
                ps = _points_of(el)
                verts += ps
                segs += [(ps[i], ps[i + 1]) for i in range(len(ps) - 1)]
                if k != "poly" or el.get("closed"):
                    if len(ps) > 2:
                        segs.append((ps[-1], ps[0]))
            elif k in ("circle", "arc"):
                c = _pt(el["center"])
                verts.append(c)
                circles.append((c, float(el["radius"])))
            elif k == "wall":
                a, b = _pt(el["p1"]), _pt(el["p2"])
                verts += [a, b]
                segs.append((a, b))
                t = float(el.get("thickness") or 0.0)
                if t > 0:
                    f1, f2 = _wall_faces(a, b, t)
                    verts += [f1[0], f1[1], f2[0], f2[1]]
                    segs += [f1, f2, (f1[0], f2[0]), (f1[1], f2[1])]
            elif k in ("symbol", "text"):
                verts.append(_pt(el["at"]))
        except (ValueError, KeyError, TypeError):
            continue
    return verts, segs, circles


def _wall_faces(a: Pt, b: Pt, t: float) -> tuple[tuple[Pt, Pt], tuple[Pt, Pt]]:
    ln = _dist(a, b) or 1.0
    nx, ny = -(b[1] - a[1]) / ln * t / 2.0, (b[0] - a[0]) / ln * t / 2.0
    return (((a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny)),
            ((a[0] - nx, a[1] - ny), (b[0] - nx, b[1] - ny)))


def _rect_corners(el: dict[str, Any]) -> list[Pt]:
    (x1, y1), (x2, y2) = _pt(el["p1"]), _pt(el["p2"])
    cs = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
    ang = float(el.get("angle") or 0.0)
    if ang:
        cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        ca, sa = math.cos(math.radians(ang)), math.sin(math.radians(ang))
        cs = [(cx + (x - cx) * ca - (y - cy) * sa, cy + (x - cx) * sa + (y - cy) * ca) for x, y in cs]
    return cs


def _on_geometry(p: Pt, verts: list[Pt], segs: list[tuple[Pt, Pt]], circles: list[tuple[Pt, float]],
                 tol: float) -> bool:
    if any(_dist(p, v) <= tol for v in verts):
        return True
    if any(_seg_dist(p, a, b) <= tol for a, b in segs):
        return True
    return any(abs(_dist(p, c) - r) <= tol for c, r in circles)


def check(spec: dict[str, Any], context: dict[str, Any] | None = None) -> dict[str, Any]:
    """Check a spec. `context` comes from the open drawing (see spec_context in vw_runtime):
    units, layers, classes, symbols, hatches, text_styles, wall_styles. Without it, names are not
    checked against the drawing.

    Returns {"ok", "errors", "warnings", "counts", "spec"}: `spec` is the normalised spec (document
    units, origin applied) that vw_spec_apply draws; each error may carry a `fix` element."""
    ctx = context or {}
    doc_mm = ctx.get("unit_mm")
    try:
        norm, errors = normalize(spec, doc_mm)
    except SpecError as exc:
        return {"ok": False, "errors": [_issue(None, None, "bad_spec", str(exc))], "warnings": [],
                "counts": {}, "spec": None}
    warnings: list[dict[str, Any]] = []
    elems = norm["elements"]
    unit_mm = float(doc_mm or UNIT_MM.get(norm.get("units_given") or "mm", 1.0))
    tol = float(spec.get("tolerance") or (1.0 / unit_mm if unit_mm else 1.0))

    if context is None:
        warnings.append(_issue(None, None, "not_checked_against_drawing",
                               "layer, class, symbol, hatch and style names were not checked against "
                               "the open drawing"))
    if norm.get("units_given") is None:
        warnings.append(_issue(None, None, "units_assumed",
                               "no 'units' given: coordinates are taken as document units"))

    # Layer.
    layer = norm.get("layer")
    if not layer:
        errors.append(_issue(None, None, "missing_layer", "the spec needs a target design 'layer'"))
    elif is_reserved_layer(str(layer)):
        errors.append(_issue(None, None, "reserved_layer",
                             f"layer '{layer}' is the reserved existing-situation layer; drawing there is refused"))
    elif context is not None and layer not in (ctx.get("layers") or []):
        errors.append(_issue(None, None, "unknown_layer",
                             f"no design layer named '{layer}'",
                             fix={"nearest": _nearest(str(layer), ctx.get("layers") or [])}))

    # A wall with a style and no thickness takes the style's width (for faces, dimensions, preview).
    widths = ctx.get("wall_style_widths") or {}
    for el in elems:
        if el["kind"] == "wall" and el.get("thickness") is None and el.get("style") in widths:
            el["thickness"] = float(widths[el["style"]])

    by_id = {el["id"]: el for el in elems}

    for el in elems:
        k, eid = el["kind"], el["id"]
        try:
            _check_element(el, by_id, ctx, context is not None, tol, errors, warnings)
        except (ValueError, KeyError, TypeError) as exc:
            errors.append(_issue(eid, k, "bad_value", str(exc)))

    _check_regions(elems, errors, warnings)

    # Runs of separate lines that imitate shapes, or that should be one line.
    lines = [el for el in elems if el["kind"] == "line"]
    for ids, pts, closed in _line_runs(lines, tol):
        if len(ids) < 2:
            continue
        shape = classify_run(pts, closed, tol)
        if shape is not None:
            errors.append(_issue(",".join(ids), "line", "lines_imitate_" + shape["kind"],
                                 f"lines {', '.join(ids)} form a {shape['kind']}: draw one {shape['kind']} instead",
                                 fix=shape))
            continue
        simple = _drop_collinear(pts, closed, tol)
        if len(simple) < len(pts) - (1 if closed and _dist(pts[0], pts[-1]) <= tol else 0):
            warnings.append(_issue(",".join(ids), "line", "collinear_lines",
                                   f"lines {', '.join(ids)} continue each other in a straight line; "
                                   "use one line or one polyline"))

    # Exact duplicates.
    seen: dict[str, str] = {}
    for el in elems:
        key = repr({k: v for k, v in el.items() if k not in ("id", "confidence", "note")})
        if key in seen:
            warnings.append(_issue(el["id"], el["kind"], "duplicate", f"same as element {seen[key]}"))
        else:
            seen[key] = el["id"]

    # Dimensions must measure something that is drawn.
    dims = [el for el in elems if el["kind"] == "dimension"]
    if dims:
        geo = _anchor_geometry([el for el in elems if el["kind"] != "dimension"])
        for d in dims:
            loose = [f for f in ("p1", "p2") if not _on_geometry(_pt(d[f]), *geo, tol=max(tol, 1e-9))]
            if loose:
                errors.append(_issue(d["id"], "dimension", "dimension_floating",
                                     f"{' and '.join(loose)} of the dimension {'are' if len(loose) > 1 else 'is'} not on any drawn element; "
                                     "dimension points must lie on a vertex or edge of the spec"))

    counts: dict[str, int] = {}
    for el in elems:
        counts[el["kind"]] = counts.get(el["kind"], 0) + 1
    low = [el["id"] for el in elems if el.get("confidence") is not None and el["confidence"] < 0.7]
    if low:
        warnings.append(_issue(",".join(low), None, "low_confidence",
                               "these elements are guesses (confidence below 0.7); confirm them with the designer"))
    return {"ok": not errors, "errors": errors, "warnings": warnings, "counts": counts, "spec": norm}


def _check_regions(elems: list[dict[str, Any]], errors: list, warnings: list) -> None:
    """Region operands must be earlier closed shapes, each consumed by at most one region."""
    order = {el["id"]: i for i, el in enumerate(elems)}
    by_id = {el["id"]: el for el in elems}
    consumed_by: dict[str, str] = {}
    for i, el in enumerate(elems):
        if el["kind"] != "region":
            continue
        eid, op = el["id"], el.get("op")

        def err(code: str, msg: str) -> None:
            errors.append(_issue(eid, "region", code, msg))

        of = el.get("of")
        if not isinstance(of, list) or not all(isinstance(x, (str, int)) for x in of):
            err("bad_value", "'of' must be a list of element ids")
            continue
        of = [str(x) for x in of]
        el["of"] = of
        if op not in REGION_OPS:
            err("bad_value", f"op must be one of {', '.join(REGION_OPS)}")
            continue
        if op == "offset":
            if len(of) != 1:
                err("bad_value", "offset takes exactly one id in 'of'")
            if not el.get("distance"):
                err("bad_value", "offset needs a non-zero 'distance'")
        elif len(of) < 2:
            err("bad_value", f"{op} needs at least two ids in 'of'")
        if len(set(of)) != len(of):
            err("bad_value", "the same id is given twice in 'of'")
        for x in of:
            src = by_id.get(x)
            if src is None:
                err("region_operand_missing", f"'{x}' is not an element of this spec")
                continue
            if order[x] >= i:
                err("region_operand_order", f"'{x}' must come before region '{eid}' in the elements list")
            k = src["kind"]
            if not (k in CLOSED_KINDS or (k == "poly" and src.get("closed"))):
                err("region_operand_not_closed",
                    f"'{x}' is a {k}{' (open)' if k == 'poly' else ''}; regions combine closed shapes "
                    "(rect, rrect, circle, oval, hatch, closed poly or another region)")
            keeps = op == "offset" and el.get("keep_originals") is not False or el.get("keep_originals") is True
            if not keeps:
                if x in consumed_by:
                    err("region_operand_reused", f"'{x}' is already used up by region '{consumed_by[x]}'")
                else:
                    consumed_by[x] = eid
        if op in ("union", "intersect") and el.get("hatch") is None and any(
                by_id.get(x, {}).get("hatch") for x in of[1:]):
            warnings.append(_issue(eid, "region", "operand_style_lost",
                                   "the result takes the first shape's attributes; put the hatch on the region"))


def _check_element(el: dict[str, Any], by_id: dict[str, Any], ctx: dict[str, Any], have_ctx: bool, tol: float,
                   errors: list, warnings: list) -> None:
    k, eid = el["kind"], el["id"]

    def err(code: str, msg: str, fix: Any = None) -> None:
        errors.append(_issue(eid, k, code, msg, fix))

    def warn(code: str, msg: str) -> None:
        warnings.append(_issue(eid, k, code, msg))

    if k in ("line", "wall", "dimension"):
        if _dist(_pt(el["p1"]), _pt(el["p2"])) <= tol:
            err("zero_size", "start and end point are the same")
    if k in ("rect", "rrect", "oval") or (k == "hatch" and el.get("points") is None):
        (x1, y1), (x2, y2) = _pt(el["p1"]), _pt(el["p2"])
        if abs(x2 - x1) <= tol or abs(y2 - y1) <= tol:
            err("zero_size", "width or height is zero")
    if k in ("circle", "arc", "rrect") and float(el["radius"]) <= 0:
        err("zero_size", "radius must be more than 0")
    if k == "rrect":
        (x1, y1), (x2, y2) = _pt(el["p1"]), _pt(el["p2"])
        if 2 * float(el["radius"]) > min(abs(x2 - x1), abs(y2 - y1)) + tol:
            err("bad_value", "corner radius is more than half the shorter side")
    if k == "arc" and not (0 < abs(float(el["sweep"])) < 360):
        err("bad_value", "sweep must be between 0 and 360 degrees (use a circle for 360)")
    if k in ("poly", "space", "hatch") and el.get("points") is not None:
        pts = _points_of(el)
        need = 2 if k == "poly" else 3
        if len(pts) < need:
            err("missing_field", f"needs at least {need} points")
            return
    if k == "poly":
        if el.get("keep_poly"):
            if not el.get("note"):
                err("missing_note", "keep_poly needs a 'note' saying why this is not a native shape")
        elif not _has_curved_vertices(el):
            shape = classify_run(_points_of(el), bool(el.get("closed")), tol)
            if shape is not None:
                err("poly_imitates_" + shape["kind"],
                    f"this polyline is a {shape['kind']}: draw a {shape['kind']} instead "
                    "(or set keep_poly with a note if it must stay a polyline)", fix=shape)
    if k == "wall":
        if el.get("thickness") is not None and float(el["thickness"]) <= 0:
            err("bad_value", "thickness must be more than 0")
        style = el.get("style")
        if style and have_ctx and style not in (ctx.get("wall_styles") or []):
            err("unknown_wall_style", f"no wall style named '{style}' in the drawing",
                fix={"nearest": _nearest(style, ctx.get("wall_styles") or [])})
    if k in OPENING_KINDS:
        wall = by_id.get(str(el["wall"]))
        if wall is None or wall["kind"] != "wall":
            err("wall_missing", f"'{el['wall']}' is not a wall in this spec")
        else:
            length = _dist(_pt(wall["p1"]), _pt(wall["p2"]))
            half = float(el.get("width") or 0.0) / 2.0
            off = float(el["offset"])
            if off - half < -tol or off + half > length + tol:
                err("outside_wall", f"offset {off:g} (width {2 * half:g}) does not fit in wall "
                                    f"'{wall['id']}' of length {length:g}")
        for f in ("width", "height"):
            if el.get(f) is not None and float(el[f]) <= 0:
                err("bad_value", f"{f} must be more than 0")
    if k == "symbol":
        if have_ctx and el["name"] not in (ctx.get("symbols") or []):
            err("unknown_symbol", f"no symbol named '{el['name']}' in the drawing; pick one from the "
                                  "drawing (vw_list_symbols) or import it (vw_import_library_symbols) first",
                fix={"nearest": _nearest(str(el["name"]), ctx.get("symbols") or [])})
    if k == "hatch":
        if have_ctx and el["hatch"] not in (ctx.get("hatches") or []):
            err("unknown_hatch", f"no hatch named '{el['hatch']}' in the drawing",
                fix={"nearest": _nearest(str(el["hatch"]), ctx.get("hatches") or [])})
    if k == "text":
        if not str(el["text"]).strip():
            err("bad_value", "text is empty")
        style = el.get("style")
        if style and have_ctx and style not in (ctx.get("text_styles") or []):
            err("unknown_text_style", f"no text style named '{style}' in the drawing",
                fix={"nearest": _nearest(style, ctx.get("text_styles") or [])})
    closed = k in CLOSED_KINDS or (k in ("poly", "space") and (k == "space" or bool(el.get("closed"))))
    if el.get("hatch") and k != "hatch":
        if not closed:
            err("hatch_needs_closed_shape", "a hatch fills an area: put it on a closed shape (rect, circle, "
                                            "oval, closed poly, region), not on an open " + k)
        elif have_ctx and el["hatch"] not in (ctx.get("hatches") or []):
            err("unknown_hatch", f"no hatch named '{el['hatch']}' in the drawing",
                fix={"nearest": _nearest(str(el["hatch"]), ctx.get("hatches") or [])})
    if el.get("hatch") and (el.get("fill_rgb") or el.get("no_fill")):
        err("hatch_fill_conflict", "give either a hatch or fill_rgb/no_fill, not both: the fill would "
                                   "replace the hatch")
    lt = el.get("line_type")
    if lt and have_ctx and ctx.get("line_types") and lt not in ctx["line_types"]:
        err("unknown_line_type", f"no line type named '{lt}' in the drawing",
            fix={"nearest": _nearest(str(lt), ctx.get("line_types") or [])})
    if (el.get("start_marker") or el.get("end_marker")) and not (
            k in OPEN_KINDS or (k == "poly" and not el.get("closed"))):
        warn("marker_ignored", "arrowheads only show on lines, arcs and open polylines")
    cls = el.get("class")
    if cls and have_ctx and cls not in (ctx.get("classes") or []):
        near = _nearest(str(cls), ctx.get("classes") or [])
        warn("new_class", f"class '{cls}' is not in the drawing and will be created"
                          + (f" (similar: {', '.join(near)})" if near else ""))


# -------------------------------------------------------------------------------------- preview
def to_svg(spec: dict[str, Any], *, width_px: int = 900) -> str:
    """An SVG preview of a normalised spec (from check()['spec']). Doubtful elements (confidence
    below 0.7) are drawn in orange; every element has a tooltip with its id and kind."""
    elems = spec.get("elements") or []
    by_id = {el["id"]: el for el in elems}
    xs: list[float] = []
    ys: list[float] = []

    def add(p: Pt) -> None:
        xs.append(p[0])
        ys.append(p[1])

    for el in elems:
        try:
            for f in POINT_FIELDS:
                if el.get(f) is not None:
                    add(_pt(el[f]))
            for p in el.get("points") or []:
                add(_pt(p))
            if el.get("radius") is not None and el.get("center") is not None:
                c, r = _pt(el["center"]), float(el["radius"])
                add((c[0] - r, c[1] - r))
                add((c[0] + r, c[1] + r))
        except (ValueError, KeyError, TypeError):
            continue
    if not xs:
        return '<svg xmlns="http://www.w3.org/2000/svg" width="200" height="60"><text x="10" y="30">empty spec</text></svg>'
    minx, maxx, miny, maxy = min(xs), max(xs), min(ys), max(ys)
    span = max(maxx - minx, maxy - miny, 1.0)
    pad = span * 0.08
    minx, miny, maxx, maxy = minx - pad, miny - pad, maxx + pad, maxy + pad
    w, h = maxx - minx, maxy - miny
    height_px = max(120, int(width_px * h / w)) if w else width_px
    sw = span / 600.0  # stroke width in drawing units

    def P(p: Pt) -> str:  # noqa: N802 - flip y: SVG y goes down
        return f"{p[0]:.2f},{-p[1]:.2f}"

    roles: dict[str, str] = {}
    for el in elems:
        if el.get("kind") == "region" and isinstance(el.get("of"), list):
            for i, x in enumerate(el["of"]):
                op = el.get("op")
                roles[str(x)] = "base" if op == "subtract" and i == 0 else str(op)
    parts: list[str] = []
    for el in elems:
        try:
            parts.append(_svg_element(el, by_id, P, sw, roles.get(el["id"])))
        except (ValueError, KeyError, TypeError):
            continue
    vb = f"{minx:.2f} {-maxy:.2f} {w:.2f} {h:.2f}"
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}" width="{width_px}" height="{height_px}">'
        "<defs><pattern id=\"hatch\" patternUnits=\"userSpaceOnUse\" "
        f'width="{span / 60:.2f}" height="{span / 60:.2f}" patternTransform="rotate(45)">'
        f'<line x1="0" y1="0" x2="0" y2="{span / 60:.2f}" stroke="#7a7a7a" stroke-width="{sw:.3f}"/></pattern>'
        '<marker id="arrow" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="8" markerHeight="8" '
        'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#1f1f1f"/></marker></defs>'
        f'<rect x="{minx:.2f}" y="{-maxy:.2f}" width="{w:.2f}" height="{h:.2f}" fill="#ffffff"/>'
        f'<g fill="none" stroke-linecap="round" stroke-linejoin="round">{"".join(parts)}</g></svg>'
    )


def _svg_element(el: dict[str, Any], by_id: dict[str, Any], P: Any, sw: float,  # noqa: N803
                 role: str | None = None) -> str:
    k = el["kind"]
    doubtful = el.get("confidence") is not None and el["confidence"] < 0.7
    stroke = "#e07000" if doubtful else "#1f1f1f"
    tip = html.escape(f"{el['id']} · {k}" + (f" · {el['note']}" if el.get("note") else "")
                      + (f" · {role} operand" if role else ""))
    base = f'stroke="{stroke}" stroke-width="{sw:.3f}"'
    if role in ("union", "intersect"):
        # Merged or intersected parts: drawn as light construction lines, the result outline is
        # the outer (union) or shared (intersect) edge.
        base = f'stroke="#9a9a9a" stroke-width="{sw * 0.7:.3f}" stroke-dasharray="{sw * 3:.2f}"'
    elif el.get("line_type"):
        base += f' stroke-dasharray="{sw * 6:.2f} {sw * 3:.2f}"'
    if el.get("hatch") and k != "hatch" and role not in ("union", "intersect"):
        base += ' fill="url(#hatch)"'
    if el.get("start_marker"):
        base += ' marker-start="url(#arrow)"'
    if el.get("end_marker"):
        base += ' marker-end="url(#arrow)"'
    body = ""
    if k == "line":
        body = f'<polyline points="{P(_pt(el["p1"]))} {P(_pt(el["p2"]))}" {base}/>'
    elif k in ("rect", "rrect") or (k == "hatch" and el.get("points") is None):
        cs = _rect_corners(el)
        fill = ' fill="url(#hatch)"' if k == "hatch" else ""
        if k == "rrect" and not el.get("angle"):
            (x1, y1), (x2, y2) = _pt(el["p1"]), _pt(el["p2"])
            r = float(el["radius"])
            body = (f'<rect x="{min(x1, x2):.2f}" y="{-max(y1, y2):.2f}" width="{abs(x2 - x1):.2f}" '
                    f'height="{abs(y2 - y1):.2f}" rx="{r:.2f}" {base}/>')
        else:
            body = f'<polygon points="{" ".join(P(c) for c in cs)}" {base}{fill}/>'
    elif k == "oval":
        (x1, y1), (x2, y2) = _pt(el["p1"]), _pt(el["p2"])
        cx, cy = (x1 + x2) / 2, -(y1 + y2) / 2
        rot = f' transform="rotate({-float(el.get("angle") or 0.0):.4f} {cx:.2f} {cy:.2f})"' if el.get("angle") else ""
        body = (f'<ellipse cx="{cx:.2f}" cy="{cy:.2f}" rx="{abs(x2 - x1) / 2:.2f}" '
                f'ry="{abs(y2 - y1) / 2:.2f}"{rot} {base}/>')
    elif k == "circle":
        c = _pt(el["center"])
        body = f'<circle cx="{c[0]:.2f}" cy="{-c[1]:.2f}" r="{float(el["radius"]):.2f}" {base}/>'
    elif k == "arc":
        body = _svg_arc(_pt(el["center"]), float(el["radius"]), float(el["start"]), float(el["sweep"]), base)
    elif k in ("poly", "space", "hatch"):
        pts = " ".join(P(_pt(p)) for p in el["points"])
        if k == "poly" and not el.get("closed"):
            body = f'<polyline points="{pts}" {base}/>'
        elif k == "space":
            body = f'<polygon points="{pts}" stroke="#3a7bd5" stroke-width="{sw:.3f}" stroke-dasharray="{sw * 6:.2f}"/>'
            label = " ".join(str(x) for x in (el.get("number"), el.get("name")) if x)
            if label:
                ps = _points_of(el)
                cx = sum(p[0] for p in ps) / len(ps)
                cy = sum(p[1] for p in ps) / len(ps)
                body += _svg_text((cx, cy), label, sw * 14, "#3a7bd5")
        else:
            fill = ' fill="url(#hatch)"' if k == "hatch" else ""
            body = f'<polygon points="{pts}" {base}{fill}/>'
    elif k == "wall":
        a, b = _pt(el["p1"]), _pt(el["p2"])
        t = float(el.get("thickness") or sw * 8)
        f1, f2 = _wall_faces(a, b, t)
        body = (f'<polygon points="{P(f1[0])} {P(f1[1])} {P(f2[1])} {P(f2[0])}" {base} '
                f'fill="#d0d0d0"/>')
    elif k in OPENING_KINDS:
        wall = by_id.get(str(el["wall"]))
        if wall is None:
            return ""
        a, b = _pt(wall["p1"]), _pt(wall["p2"])
        ln = _dist(a, b) or 1.0
        ux, uy = (b[0] - a[0]) / ln, (b[1] - a[1]) / ln
        off, wd = float(el["offset"]), float(el.get("width") or 900.0)
        s = (a[0] + ux * (off - wd / 2), a[1] + uy * (off - wd / 2))
        e = (a[0] + ux * (off + wd / 2), a[1] + uy * (off + wd / 2))
        t = float(wall.get("thickness") or sw * 8)
        nx, ny = -uy, ux
        gap = [(s[0] + nx * t / 2, s[1] + ny * t / 2), (e[0] + nx * t / 2, e[1] + ny * t / 2),
               (e[0] - nx * t / 2, e[1] - ny * t / 2), (s[0] - nx * t / 2, s[1] - ny * t / 2)]
        body = f'<polygon points="{" ".join(P(g) for g in gap)}" fill="#ffffff" stroke="none"/>'
        if k == "door":
            sign = -1.0 if el.get("flip") else 1.0
            tip_pt = (s[0] + nx * wd * sign, s[1] + ny * wd * sign)
            body += f'<polyline points="{P(s)} {P(tip_pt)}" {base}/>'
            start = math.degrees(math.atan2(ny * sign, nx * sign))
            # The leaf is drawn open along the wall normal; the swing goes back to the wall.
            body += _svg_arc(s, wd, start, -90.0 * sign, base + f' stroke-dasharray="{sw * 4:.2f}"')
        else:
            body += f'<polyline points="{P(s)} {P(e)}" {base}/>'
            body += (f'<polyline points="{P((s[0] + nx * t / 4, s[1] + ny * t / 4))} '
                     f'{P((e[0] + nx * t / 4, e[1] + ny * t / 4))}" {base}/>')
    elif k == "symbol":
        at = _pt(el["at"])
        r = sw * 10
        body = (f'<circle cx="{at[0]:.2f}" cy="{-at[1]:.2f}" r="{r:.2f}" {base}/>'
                f'<polyline points="{P((at[0] - r, at[1]))} {P((at[0] + r, at[1]))}" {base}/>'
                f'<polyline points="{P((at[0], at[1] - r))} {P((at[0], at[1] + r))}" {base}/>')
        body += _svg_text((at[0] + r * 1.4, at[1] - r * 0.5), str(el["name"]), sw * 11, stroke)
    elif k == "text":
        body = _svg_text(_pt(el["at"]), str(el["text"]), sw * 14, stroke)
    elif k == "region":
        body = _svg_region(el, by_id, P, sw, base)
    elif k == "dimension":
        a, b = _pt(el["p1"]), _pt(el["p2"])
        off = float(el.get("offset") or 0.0)
        ln = _dist(a, b) or 1.0
        nx, ny = -(b[1] - a[1]) / ln, (b[0] - a[0]) / ln
        a2, b2 = (a[0] + nx * off, a[1] + ny * off), (b[0] + nx * off, b[1] + ny * off)
        col = "#2a8a3a" if not doubtful else stroke
        dbase = f'stroke="{col}" stroke-width="{sw * 0.8:.3f}"'
        body = (f'<polyline points="{P(a)} {P(a2)}" {dbase}/><polyline points="{P(b)} {P(b2)}" {dbase}/>'
                f'<polyline points="{P(a2)} {P(b2)}" {dbase}/>')
        mid = ((a2[0] + b2[0]) / 2 + nx * sw * 4, (a2[1] + b2[1]) / 2 + ny * sw * 4)
        body += _svg_text(mid, f"{ln:.0f}", sw * 11, col)
    return f"<g><title>{tip}</title>{body}</g>"


def _svg_region(el: dict[str, Any], by_id: dict[str, Any], P: Any, sw: float, base: str) -> str:  # noqa: N803
    """Union/intersect show their parts as construction lines (see _svg_element) plus a label;
    subtract needs nothing extra (the base and its cutters are the result's edges); an offset of
    a circle or an unrotated rectangle is drawn exactly, any other offset is labelled."""
    of = [by_id.get(str(x)) for x in el.get("of") or []]
    of = [o for o in of if o is not None]
    if not of:
        return ""
    op = el.get("op")
    if op == "offset":
        src, d = of[0], float(el.get("distance") or 0.0)
        if src["kind"] == "circle":
            c = _pt(src["center"])
            return f'<circle cx="{c[0]:.2f}" cy="{-c[1]:.2f}" r="{float(src["radius"]) + d:.2f}" {base}/>'
        if src["kind"] in ("rect", "rrect") and not src.get("angle"):
            (x1, y1), (x2, y2) = _pt(src["p1"]), _pt(src["p2"])
            r = float(src.get("radius") or 0.0) + (d if el.get("smooth_corners") or src["kind"] == "rrect" else 0)
            return (f'<rect x="{min(x1, x2) - d:.2f}" y="{-max(y1, y2) - d:.2f}" width="{abs(x2 - x1) + 2 * d:.2f}" '
                    f'height="{abs(y2 - y1) + 2 * d:.2f}" rx="{max(r, 0.0):.2f}" {base}/>')
    if op == "subtract":
        return ""
    xs: list[float] = []
    ys: list[float] = []
    for o in of:
        for f in POINT_FIELDS:
            if o.get(f) is not None:
                x, y = _pt(o[f])
                xs.append(x)
                ys.append(y)
        for q in o.get("points") or []:
            x, y = _pt(q)
            xs.append(x)
            ys.append(y)
    if not xs:
        return ""
    label = f"{el['id']}: {op}" + (f" {float(el.get('distance') or 0):g}" if op == "offset" else "")
    return _svg_text((sum(xs) / len(xs), max(ys)), label, sw * 11, "#3a7bd5")


def _svg_arc(c: Pt, r: float, start: float, sweep: float, base: str) -> str:
    a0 = math.radians(start)
    a1 = math.radians(start + sweep)
    p0 = (c[0] + r * math.cos(a0), c[1] + r * math.sin(a0))
    p1 = (c[0] + r * math.cos(a1), c[1] + r * math.sin(a1))
    large = 1 if abs(sweep) > 180 else 0
    sweep_flag = 0 if sweep > 0 else 1  # y is flipped
    return (f'<path d="M {p0[0]:.2f} {-p0[1]:.2f} A {r:.2f} {r:.2f} 0 {large} {sweep_flag} '
            f'{p1[0]:.2f} {-p1[1]:.2f}" {base}/>')


def _svg_text(at: Pt, text: str, size: float, colour: str) -> str:
    return (f'<text x="{at[0]:.2f}" y="{-at[1]:.2f}" font-size="{size:.2f}" fill="{colour}" stroke="none" '
            f'font-family="Helvetica, Arial, sans-serif">{html.escape(text)}</text>')


# ------------------------------------------------------------------------------- apply payloads
def split_for_apply(norm: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(elements drawn by the Python apply_spec command, doors/windows inserted natively after)."""
    drawn = [el for el in norm["elements"] if el["kind"] not in OPENING_KINDS]
    openings = [el for el in norm["elements"] if el["kind"] in OPENING_KINDS]
    return drawn, openings
