"""Pure-Python 2D geometry toolkit for the Vectorworks test-fit engine.

Polygons are sequences of (x, y) tuples. Angles are degrees, counter-clockwise,
Y-up (Vectorworks convention). Zero third-party dependencies.
"""

from __future__ import annotations

import math
from typing import Sequence

Point = tuple[float, float]
Polygon = list[Point]

EPS = 1e-7


# ------------------------------------------------------------------ basics
def signed_area(poly: Sequence[Sequence[float]]) -> float:
    a = 0.0
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        a += x1 * y2 - x2 * y1
    return a / 2.0


def area(poly: Sequence[Sequence[float]]) -> float:
    return abs(signed_area(poly))


def ensure_ccw(poly: Sequence[Sequence[float]]) -> Polygon:
    pts = [(float(p[0]), float(p[1])) for p in poly]
    return pts if signed_area(pts) >= 0 else pts[::-1]


def dedupe(poly: Sequence[Sequence[float]], tol: float = 1e-6) -> Polygon:
    out: Polygon = []
    for p in poly:
        pt = (float(p[0]), float(p[1]))
        if not out or math.hypot(pt[0] - out[-1][0], pt[1] - out[-1][1]) > tol:
            out.append(pt)
    if len(out) > 1 and math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) <= tol:
        out.pop()
    return out


def centroid(poly: Sequence[Sequence[float]]) -> Point:
    a = signed_area(poly)
    if abs(a) < 1e-12:
        xs = [float(p[0]) for p in poly]
        ys = [float(p[1]) for p in poly]
        return (sum(xs) / len(xs), sum(ys) / len(ys))
    cx = cy = 0.0
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        f = x1 * y2 - x2 * y1
        cx += (x1 + x2) * f
        cy += (y1 + y2) * f
    return (cx / (6.0 * a), cy / (6.0 * a))


def bbox(poly: Sequence[Sequence[float]]) -> tuple[float, float, float, float]:
    xs = [float(p[0]) for p in poly]
    ys = [float(p[1]) for p in poly]
    return (min(xs), min(ys), max(xs), max(ys))


def rot(pt: Sequence[float], deg: float, about: Sequence[float] = (0.0, 0.0)) -> Point:
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    x, y = pt[0] - about[0], pt[1] - about[1]
    return (about[0] + x * c - y * s, about[1] + x * s + y * c)


def rect_corners(cx: float, cy: float, w: float, d: float, rot_deg: float = 0.0) -> Polygon:
    """Return CCW corners of a w x d rectangle centred at (cx, cy), rotated rot_deg CCW."""
    hw, hd = w / 2.0, d / 2.0
    pts = [(-hw, -hd), (hw, -hd), (hw, hd), (-hw, hd)]
    r = math.radians(rot_deg)
    c, s = math.cos(r), math.sin(r)
    return [(cx + x * c - y * s, cy + x * s + y * c) for x, y in pts]


def dist_pt_seg(p: Sequence[float], a: Sequence[float], b: Sequence[float]) -> float:
    ax, ay = a[0], a[1]
    bx, by = b[0], b[1]
    dx, dy = bx - ax, by - ay
    l2 = dx * dx + dy * dy
    if l2 < 1e-18:
        return math.hypot(p[0] - ax, p[1] - ay)
    t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / l2))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def dist_to_boundary(p: Sequence[float], poly: Sequence[Sequence[float]]) -> float:
    n = len(poly)
    return min(dist_pt_seg(p, poly[i], poly[(i + 1) % n]) for i in range(n))


# --------------------------------------------------------- point in polygon
def on_boundary(p: Sequence[float], poly: Sequence[Sequence[float]], tol: float = EPS) -> bool:
    return dist_to_boundary(p, poly) <= tol


def point_in_poly(
    p: Sequence[float],
    poly: Sequence[Sequence[float]],
    include_boundary: bool = True,
    tol: float = EPS,
) -> bool:
    if on_boundary(p, poly, tol):
        return include_boundary
    x, y = p[0], p[1]
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y):
            xint = (xj - xi) * (y - yi) / (yj - yi) + xi
            if x < xint:
                inside = not inside
        j = i
    return inside


# ------------------------------------------------------ segments & polygons
def _orient(a: Sequence[float], b: Sequence[float], c: Sequence[float]) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def segs_cross_properly(
    a: Sequence[float],
    b: Sequence[float],
    c: Sequence[float],
    d: Sequence[float],
    tol: float = 1e-9,
) -> bool:
    """True only if open segments (a,b) and (c,d) cross at a single interior point."""
    o1, o2 = _orient(a, b, c), _orient(a, b, d)
    o3, o4 = _orient(c, d, a), _orient(c, d, b)
    return (
        ((o1 > tol and o2 < -tol) or (o1 < -tol and o2 > tol))
        and ((o3 > tol and o4 < -tol) or (o3 < -tol and o4 > tol))
    )


def poly_edges(poly: Sequence[Sequence[float]]) -> list[tuple[Sequence[float], Sequence[float]]]:
    n = len(poly)
    return [(poly[i], poly[(i + 1) % n]) for i in range(n)]


def poly_inside_poly(
    inner: Sequence[Sequence[float]],
    outer: Sequence[Sequence[float]],
) -> bool:
    """Return True if `inner` lies completely within `outer` (boundary contact allowed)."""
    if not all(point_in_poly(p, outer) for p in inner):
        return False
    oe = poly_edges(outer)
    for a, b in poly_edges(inner):
        for c, d in oe:
            if segs_cross_properly(a, b, c, d):
                return False
    for v in outer:
        if point_in_poly(v, inner, include_boundary=False):
            return False
    return True


def convex_hull(points: Sequence[Sequence[float]]) -> Polygon:
    pts = sorted({(round(float(p[0]), 9), round(float(p[1]), 9)) for p in points})
    if len(pts) <= 2:
        return list(pts)

    def cross(o: Point, a: Point, b: Point) -> float:
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: Polygon = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper: Polygon = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def convex_overlap(
    poly_a: Sequence[Sequence[float]],
    poly_b: Sequence[Sequence[float]],
    tol: float = 1e-6,
) -> bool:
    """SAT test for two convex polygons: True if interiors overlap by > tol."""
    for poly in (poly_a, poly_b):
        n = len(poly)
        for i in range(n):
            x1, y1 = poly[i]
            x2, y2 = poly[(i + 1) % n]
            ax, ay = -(y2 - y1), (x2 - x1)
            length = math.hypot(ax, ay)
            if length < 1e-12:
                continue
            ax, ay = ax / length, ay / length
            pa = [p[0] * ax + p[1] * ay for p in poly_a]
            pb = [p[0] * ax + p[1] * ay for p in poly_b]
            if min(pa) >= max(pb) - tol or min(pb) >= max(pa) - tol:
                return False
    return True


# ------------------------------------------------------------- orientation
def principal_angle(poly: Sequence[Sequence[float]]) -> float:
    """Direction (deg, 0 <= a < 180) of the LONG side of the minimum-area bounding rect."""
    hull = convex_hull(poly)
    if len(hull) < 3:
        return 0.0
    best: tuple[float, float, float, float] | None = None
    n = len(hull)
    for i in range(n):
        x1, y1 = hull[i]
        x2, y2 = hull[(i + 1) % n]
        ang = math.degrees(math.atan2(y2 - y1, x2 - x1))
        pts = [rot(p, -ang) for p in hull]
        x0, y0, x1b, y1b = bbox(pts)
        w, h = x1b - x0, y1b - y0
        a = w * h
        if best is None or a < best[0] - 1e-9:
            best = (a, ang, w, h)
    assert best is not None
    _, ang, w, h = best
    if h > w:
        ang += 90.0
    return ang % 180.0


def obb_size(poly: Sequence[Sequence[float]]) -> tuple[float, float]:
    """Return (long_side, short_side) of the minimum-area oriented bounding box."""
    hull = convex_hull(poly)
    if len(hull) < 3:
        x0, y0, x1, y1 = bbox(poly)
        w, h = x1 - x0, y1 - y0
        return max(w, h), min(w, h)
    best: tuple[float, float, float] | None = None
    n = len(hull)
    for i in range(n):
        x1, y1 = hull[i]
        x2, y2 = hull[(i + 1) % n]
        ang = math.degrees(math.atan2(y2 - y1, x2 - x1))
        pts = [rot(p, -ang) for p in hull]
        x0, y0, x1b, y1b = bbox(pts)
        w, h = x1b - x0, y1b - y0
        if best is None or w * h < best[0] - 1e-9:
            best = (w * h, max(w, h), min(w, h))
    assert best is not None
    return best[1], best[2]


def pole_of_inaccessibility(
    poly: Sequence[Sequence[float]],
    steps: int = 60,
) -> tuple[Point, float]:
    """Approximate centre and radius of the largest inscribed circle (grid search)."""
    x0, y0, x1, y1 = bbox(poly)
    best, bp = -1.0, centroid(poly)
    for i in range(steps + 1):
        for j in range(steps + 1):
            p = (x0 + (x1 - x0) * i / steps, y0 + (y1 - y0) * j / steps)
            if point_in_poly(p, poly):
                d = dist_to_boundary(p, poly)
                if d > best:
                    best, bp = d, p
    return bp, best


def norm_deg(a: float) -> float:
    return a % 360.0
