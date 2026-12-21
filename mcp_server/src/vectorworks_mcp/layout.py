"""Offline spatial test-fit layout engine for Vectorworks.

Pure Python, zero external dependencies. All coordinates are in document units.
Angles are in degrees, CCW, Y-up (Vectorworks convention).

Conventions:
  * A furniture item is described by its symbol's plan footprint at rotation 0:
    `w` (extent along local x) and `d` (extent along local y).
  * `front_deg` is the direction the symbol faces at rotation 0
    (0 = +x, 90 = +y, 180 = -x, 270 = -y; default 270).
  * Each placement records footprint centre (cx, cy), symbol rotation, and
    the measured centre offset from the symbol's insertion point.
"""

from __future__ import annotations

import math
from typing import Any, Callable, Sequence

from . import geometry as g


# ----------------------------------------------------------------- specs
class Spec:
    def __init__(
        self,
        symbol: str,
        w: float,
        d: float,
        front_deg: float = 270.0,
        offset: Sequence[float] = (0.0, 0.0),
    ) -> None:
        self.symbol = symbol
        self.w = float(w)
        self.d = float(d)
        self.front_deg = float(front_deg)
        self.offset = (float(offset[0]), float(offset[1]))


def extents(spec: Spec, rot_deg: float, frame_deg: float) -> tuple[float, float]:
    """Extent of the rotated footprint along frame u (frame_deg) and v (frame_deg + 90)."""
    r = math.radians(rot_deg - frame_deg)
    c, s = abs(math.cos(r)), abs(math.sin(r))
    return spec.w * c + spec.d * s, spec.w * s + spec.d * c


# ----------------------------------------------------------------- plan
class Plan:
    def __init__(
        self,
        plan_id: str,
        room: Sequence[Sequence[float]],
        obstacles: Sequence[Sequence[Sequence[float]]] | None = None,
        unit_to_m: float | None = None,
        name: str = "",
    ) -> None:
        self.id = plan_id
        self.name = name
        self.room = g.ensure_ccw(g.dedupe(room))
        if len(self.room) < 3:
            raise ValueError("Room polygon must have at least 3 distinct vertices.")
        self.obstacles: list[g.Polygon] = [g.convex_hull(o) for o in (obstacles or []) if len(o) >= 3]
        self.unit_to_m = unit_to_m
        self.placements: list[dict[str, Any]] = []
        self.groups: list[dict[str, Any]] = []
        self.applied: dict[str, Any] | None = None
        self.keepout: list[g.Polygon] = []  # door swings/landings (avoid furniture, allow people)
        self.doors: list[dict[str, Any]] = []

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "room": [list(pt) for pt in self.room],
            "obstacles": [[list(pt) for pt in ob] for ob in self.obstacles],
            "unit_to_m": self.unit_to_m,
            "placements": self.placements,
            "groups": self.groups,
            "applied": self.applied,
            "keepout": [[list(pt) for pt in kz] for kz in self.keepout],
            "doors": self.doors,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Plan:
        p = cls(d["id"], d["room"], d.get("obstacles"), d.get("unit_to_m"), d.get("name", ""))
        p.obstacles = [[(float(pt[0]), float(pt[1])) for pt in o] for o in d.get("obstacles", [])]
        p.placements = list(d.get("placements", []))
        p.groups = list(d.get("groups", []))
        p.applied = d.get("applied")
        p.keepout = [[(float(pt[0]), float(pt[1])) for pt in z] for z in d.get("keepout", [])]
        p.doors = list(d.get("doors", []))
        return p

    def _existing(self) -> list[tuple[tuple[float, float, float, float], g.Polygon]]:
        out = []
        for pl in self.placements:
            cs = g.rect_corners(pl["cx"], pl["cy"], pl["w"], pl["d"], pl["rot"])
            xs = [c[0] for c in cs]
            ys = [c[1] for c in cs]
            out.append(((min(xs), min(ys), max(xs), max(ys)), cs))
        return out

    def can_place(
        self,
        cx: float,
        cy: float,
        w: float,
        d: float,
        rot: float,
        wall_clearance: float = 0.0,
        obstacle_clearance: float = 0.0,
        gap: float = 0.0,
        extra: Sequence[g.Polygon] | None = None,
        existing: list[tuple[tuple[float, float, float, float], g.Polygon]] | None = None,
    ) -> bool:
        wc = wall_clearance
        core = g.rect_corners(cx, cy, w, d, rot)
        xs = [c[0] for c in core]
        ys = [c[1] for c in core]
        rb = g.bbox(self.room)
        if (
            min(xs) - wc < rb[0] - 1e-9
            or max(xs) + wc > rb[2] + 1e-9
            or min(ys) - wc < rb[1] - 1e-9
            or max(ys) + wc > rb[3] + 1e-9
        ):
            return False
        infl = g.rect_corners(cx, cy, w + 2 * wc, d + 2 * wc, rot) if wc else core
        if not g.poly_inside_poly(infl, self.room):
            return False
        if self.obstacles:
            oc = g.rect_corners(cx, cy, w + 2 * obstacle_clearance, d + 2 * obstacle_clearance, rot)
            for ob in self.obstacles:
                if len(ob) >= 3 and g.convex_overlap(oc, ob):
                    return False
        for kz in self.keepout:
            if len(kz) >= 3 and g.convex_overlap(core, kz):
                return False
        mine = g.rect_corners(cx, cy, w + 2 * gap, d + 2 * gap, rot) if gap else core
        mb = (
            min(c[0] for c in mine),
            min(c[1] for c in mine),
            max(c[0] for c in mine),
            max(c[1] for c in mine),
        )
        if existing is None:
            existing = self._existing()
        for bb, cs in existing:
            if bb[0] > mb[2] or bb[2] < mb[0] or bb[1] > mb[3] or bb[3] < mb[1]:
                continue
            if g.convex_overlap(mine, cs):
                return False
        for cs in extra or ():
            if g.convex_overlap(core, cs):
                return False
        return True

    def _add(
        self,
        spec: Spec,
        cx: float,
        cy: float,
        rot: float,
        role: str,
        group: int,
        class_name: str | None = None,
    ) -> dict[str, Any]:
        pl = {
            "id": len(self.placements) + 1,
            "symbol": spec.symbol,
            "cx": cx,
            "cy": cy,
            "rot": rot % 360.0,
            "w": spec.w,
            "d": spec.d,
            "role": role,
            "group": group,
            "class": class_name,
            "offset": list(spec.offset),
        }
        self.placements.append(pl)
        return pl

    def new_group(self, strategy: str, params: dict[str, Any]) -> int:
        gid = (max((grp["group"] for grp in self.groups), default=0)) + 1
        self.groups.append({"group": gid, "strategy": strategy, "params": params, "count": 0})
        return gid

    def remove_group(self, gid: int) -> None:
        self.placements = [p for p in self.placements if p["group"] != gid]
        self.groups = [x for x in self.groups if x["group"] != gid]
        for i, p in enumerate(self.placements):
            p["id"] = i + 1

    def stats(self) -> dict[str, Any]:
        room_area = g.area(self.room) - sum(g.area(o) for o in self.obstacles)
        by_symbol: dict[str, int] = {}
        by_role: dict[str, int] = {}
        foot = 0.0
        for p in self.placements:
            by_symbol[p["symbol"]] = by_symbol.get(p["symbol"], 0) + 1
            by_role[p["role"]] = by_role.get(p["role"], 0) + 1
            foot += p["w"] * p["d"]
        s: dict[str, Any] = {
            "total_items": len(self.placements),
            "by_symbol": by_symbol,
            "by_role": by_role,
            "room_area_units2": round(room_area, 3),
            "furniture_footprint_units2": round(foot, 3),
            "footprint_ratio": round(foot / room_area, 4) if room_area > 0 else None,
        }
        if self.unit_to_m:
            f2 = self.unit_to_m ** 2
            s["room_area_m2"] = round(room_area * f2, 2)
            s["furniture_footprint_m2"] = round(foot * f2, 2)
        return s


# ------------------------------------------------------------- strategy 1
def add_rows(
    plan: Plan,
    spec: Spec,
    aisle: float,
    gap: float = 0.0,
    wall_clearance: float = 0.0,
    obstacle_clearance: float = 0.0,
    pair_rows: bool = False,
    pair_style: str = "back_to_back",
    pair_gap: float = 0.0,
    facing: str = "-v",
    angle: float | None = None,
    try_both_orientations: bool = True,
    max_count: int | None = None,
    search: int = 3,
    role: str = "rows",
    class_name: str | None = None,
    clearance: float = 0.0,
) -> dict[str, Any]:
    base = g.principal_angle(plan.room) if angle is None else float(angle)
    thetas = [base]
    if try_both_orientations:
        thetas.append((base + 90.0) % 180.0)
    existing = plan._existing()
    best: tuple[float, list[tuple[float, float, float]]] | None = None
    tried = []
    for theta in thetas:
        res = _rows_for_theta(
            plan, spec, theta, aisle, gap, wall_clearance,
            obstacle_clearance, pair_rows, pair_style, pair_gap,
            facing, search, existing, clearance,
        )
        tried.append({"row_angle": round(theta, 3), "count": len(res)})
        if best is None or len(res) > len(best[1]):
            best = (theta, res)
    assert best is not None
    theta, cands = best
    if max_count is not None and len(cands) > max_count:
        cands = cands[:int(max_count)]
    gid = plan.new_group(
        "rows",
        {
            "symbol": spec.symbol,
            "aisle": aisle,
            "gap": gap,
            "pair_rows": pair_rows,
            "pair_style": pair_style,
            "facing": facing,
            "row_angle": theta,
        },
    )
    for cx, cy, rr in cands:
        plan._add(spec, cx, cy, rr, role, gid, class_name)
    plan.groups[-1]["count"] = len(cands)
    return {
        "group": gid,
        "added": len(cands),
        "row_angle": round(theta, 3),
        "orientations_tried": tried,
    }


def _phases(
    length: float,
    lo: float,
    pitch: float,
    wc: float,
    gap_extra: float,
    search: int,
) -> list[float]:
    del lo
    usable = length - 2 * wc + gap_extra
    left = usable % pitch if pitch > 0 else 0.0
    ph = [wc + left / 2.0, wc, wc + left]
    for i in range(1, search + 1):
        ph.append(wc + pitch * i / (search + 1.0))
    out: list[float] = []
    seen: set[float] = set()
    for p in ph:
        k = round(p, 4)
        if k not in seen:
            seen.add(k)
            out.append(p)
    return out


def _rows_for_theta(
    plan: Plan,
    spec: Spec,
    theta: float,
    aisle: float,
    gap: float,
    wc: float,
    oc: float,
    pair_rows: bool,
    pair_style: str,
    pair_gap: float,
    facing: str,
    search: int,
    existing: list[tuple[tuple[float, float, float, float], g.Polygon]],
    clearance: float = 0.0,
) -> list[tuple[float, float, float]]:
    face_dir = theta + (90.0 if facing == "+v" else -90.0)
    rot_a = face_dir - spec.front_deg
    if pair_rows:
        if pair_style == "face_to_face":
            face_a, face_b = theta + 90.0, theta - 90.0
        else:
            face_a, face_b = theta - 90.0, theta + 90.0
        rots = [face_a - spec.front_deg, face_b - spec.front_deg]
    else:
        rots = [rot_a]
    fw, fd = extents(spec, rots[0], theta)
    pitch_u = fw + gap
    pitch_v = (2 * fd + pair_gap + aisle) if pair_rows else (fd + aisle)
    if pitch_u <= 0 or pitch_v <= 0:
        return []
    rp = [g.rot(p, -theta) for p in plan.room]
    u0, v0, u1, v1 = g.bbox(rp)
    best: list[tuple[float, float, float]] = []
    uph = _phases(u1 - u0, u0, pitch_u, wc, gap, search)
    vph = _phases(v1 - v0, v0, pitch_v, wc, aisle, search)
    for du in uph:
        for dv in vph:
            cands: list[tuple[float, float, float]] = []
            k = 0
            while True:
                vb = v0 + dv + fd / 2.0 + k * pitch_v
                if vb - fd / 2.0 > v1 + 1e-9:
                    break
                bands = [(vb, rots[0])]
                if pair_rows:
                    bands.append((vb + fd + pair_gap, rots[1]))
                for vc, rr in bands:
                    j = 0
                    while True:
                        uc = u0 + du + fw / 2.0 + j * pitch_u
                        if uc - fw / 2.0 > u1 + 1e-9:
                            break
                        wx, wy = g.rot((uc, vc), theta)
                        if plan.can_place(wx, wy, spec.w, spec.d, rr, wc, oc, clearance, existing=existing):
                            cands.append((wx, wy, rr))
                        j += 1
                k += 1
            if len(cands) > len(best):
                best = cands
    best.sort(
        key=lambda c: (
            round(g.rot((c[0], c[1]), -theta)[1], 3),
            g.rot((c[0], c[1]), -theta)[0],
        )
    )
    return best


# ------------------------------------------------------------- strategy 2
def add_perimeter(
    plan: Plan,
    spec: Spec,
    gap: float = 0.0,
    corner_clearance: float = 0.0,
    wall_gap: float = 0.0,
    wall_clearance: float = 0.0,
    obstacle_clearance: float = 0.0,
    align: str = "center",
    max_count: int | None = None,
    min_edge_length: float | None = None,
    longest_first: bool = True,
    edges: Sequence[int] | None = None,
    role: str = "perimeter",
    class_name: str | None = None,
    clearance: float = 0.0,
) -> dict[str, Any]:
    room = plan.room
    n = len(room)
    order = list(range(n))
    lens = [
        math.hypot(room[(i + 1) % n][0] - room[i][0], room[(i + 1) % n][1] - room[i][1])
        for i in order
    ]
    if edges is not None:
        allowed = set(edges)
        order = [i for i in order if i in allowed]
    if longest_first:
        order.sort(key=lambda i: -lens[i])
    gid = plan.new_group(
        "perimeter",
        {"symbol": spec.symbol, "gap": gap, "align": align, "wall_gap": wall_gap},
    )
    existing = plan._existing()
    added = 0
    for i in order:
        if max_count is not None and added >= max_count:
            break
        a, b = room[i], room[(i + 1) % n]
        edge_len = lens[i]
        if edge_len < 1e-9 or (min_edge_length is not None and edge_len < min_edge_length):
            continue
        ex, ey = (b[0] - a[0]) / edge_len, (b[1] - a[1]) / edge_len
        e_ang = math.degrees(math.atan2(ey, ex))
        nx, ny = -ey, ex  # inward normal (room is CCW)
        n_ang = e_ang + 90.0
        rr = n_ang - spec.front_deg
        fw, fd = extents(spec, rr, e_ang)
        usable = edge_len - 2 * corner_clearance
        if usable < fw - 1e-9:
            continue
        cnt = int(math.floor((usable + gap) / (fw + gap) + 1e-9))
        if align == "center":
            start = corner_clearance + (usable - (cnt * (fw + gap) - gap)) / 2.0 + fw / 2.0
        else:
            start = corner_clearance + fw / 2.0
        for k in range(cnt):
            if max_count is not None and added >= max_count:
                break
            t = start + k * (fw + gap)
            off = wall_gap + fd / 2.0
            cx = a[0] + ex * t + nx * off
            cy = a[1] + ey * t + ny * off
            if plan.can_place(
                cx, cy, spec.w, spec.d, rr, wall_clearance,
                obstacle_clearance, clearance, existing=existing,
            ):
                pl = plan._add(spec, cx, cy, rr, role, gid, class_name)
                existing.append((_aabb(pl), g.rect_corners(cx, cy, spec.w, spec.d, rr)))
                added += 1
    plan.groups[-1]["count"] = added
    return {"group": gid, "added": added}


def _aabb(pl: dict[str, Any]) -> tuple[float, float, float, float]:
    cs = g.rect_corners(pl["cx"], pl["cy"], pl["w"], pl["d"], pl["rot"])
    return (
        min(c[0] for c in cs),
        min(c[1] for c in cs),
        max(c[0] for c in cs),
        max(c[1] for c in cs),
    )


# ------------------------------------------------------------- strategy 3
def add_table_cluster(
    plan: Plan,
    table: Spec,
    chair: Spec | None = None,
    chairs_long: int | None = None,
    chairs_ends: int = 0,
    chair_gap: float = 100.0,
    chair_pullout: float = 0.0,
    at: Sequence[float] | None = None,
    angle: float | None = None,
    wall_clearance: float = 0.0,
    obstacle_clearance: float = 0.0,
    circulation: float = 0.0,
    role: str = "table",
    chair_role: str = "chair",
    class_name: str | None = None,
    chair_class_name: str | None = None,
) -> dict[str, Any]:
    long_side, short_side = (table.w, table.d) if table.w >= table.d else (table.d, table.w)
    base = g.principal_angle(plan.room) if angle is None else float(angle)
    angles = [base] if angle is not None else [base, (base + 90.0) % 180.0]
    pole, _ = g.pole_of_inaccessibility(plan.room)
    x0, y0, x1, y1 = g.bbox(plan.room)
    step = max(min(table.w, table.d) / 4.0, max(x1 - x0, y1 - y0) / 120.0)
    if at is not None:
        centres: list[g.Point] = [(float(at[0]), float(at[1]))]
    else:
        centres = []
        nx = int((x1 - x0) / step) + 1
        ny = int((y1 - y0) / step) + 1
        for i in range(nx + 1):
            for j in range(ny + 1):
                p = (x0 + i * step, y0 + j * step)
                if g.point_in_poly(p, plan.room):
                    centres.append(p)
        centres.sort(key=lambda p: (p[0] - pole[0]) ** 2 + (p[1] - pole[1]) ** 2)
    existing = plan._existing()
    wc = wall_clearance + circulation
    oc = obstacle_clearance + circulation
    for phi in angles:
        trot = phi if table.w >= table.d else phi - 90.0
        for c in centres:
            members = _cluster_members(
                table, chair, c, phi, trot, long_side, short_side,
                chairs_long, chairs_ends, chair_gap, chair_pullout,
            )
            ok = True
            seen: list[g.Polygon] = []
            for spec, cx, cy, rr, _ in members:
                if not plan.can_place(
                    cx, cy, spec.w, spec.d, rr, wc, oc, circulation,
                    extra=seen, existing=existing,
                ):
                    ok = False
                    break
                seen.append(g.rect_corners(cx, cy, spec.w, spec.d, rr))
            if ok:
                gid = plan.new_group(
                    "table_cluster",
                    {
                        "table": table.symbol,
                        "chair": chair.symbol if chair else None,
                        "angle": phi,
                        "centre": [c[0], c[1]],
                    },
                )
                nchairs = 0
                for spec, cx, cy, rr, r_ in members:
                    is_chair = r_ == "chair"
                    plan._add(
                        spec,
                        cx,
                        cy,
                        rr,
                        chair_role if is_chair else role,
                        gid,
                        chair_class_name if is_chair else class_name,
                    )
                    if is_chair:
                        nchairs += 1
                plan.groups[-1]["count"] = len(members)
                return {
                    "group": gid,
                    "added": len(members),
                    "chairs": nchairs,
                    "centre": [round(c[0], 3), round(c[1], 3)],
                    "angle": round(phi, 3),
                }
    return {
        "group": None,
        "added": 0,
        "error": (
            f"cluster does not fit (table {table.w:.0f} x {table.d:.0f} "
            "plus chairs and clearances)"
        ),
    }


def _cluster_members(
    table: Spec,
    chair: Spec | None,
    c: g.Point,
    phi: float,
    trot: float,
    length: float,
    width: float,
    chairs_long: int | None,
    chairs_ends: int,
    chair_gap: float,
    pullout: float,
) -> list[tuple[Spec, float, float, float, str]]:
    members: list[tuple[Spec, float, float, float, str]] = [(table, c[0], c[1], trot, "table")]
    if chair is None:
        return members
    for side in (+1, -1):
        out_ang = phi + 90.0 * side
        face = out_ang + 180.0
        rr = face - chair.front_deg
        fw, fd = extents(chair, rr, phi)
        n = (
            chairs_long
            if chairs_long is not None
            else int(math.floor((length + chair_gap) / (fw + chair_gap) + 1e-9))
        )
        n = max(0, n)
        for k in range(n):
            t = (k - (n - 1) / 2.0) * (fw + chair_gap)
            off = width / 2.0 + pullout + fd / 2.0
            lx, ly = t, side * off
            wx, wy = g.rot((lx, ly), phi, (0.0, 0.0))
            members.append((chair, c[0] + wx, c[1] + wy, rr, "chair"))
    for end in (+1, -1):
        out_ang = phi + (0.0 if end > 0 else 180.0)
        face = out_ang + 180.0
        rr = face - chair.front_deg
        fw, fd = extents(chair, rr, phi + 90.0)
        n = min(int(chairs_ends), int(math.floor((width + chair_gap) / (fw + chair_gap) + 1e-9)))
        for k in range(max(0, n)):
            t = (k - (n - 1) / 2.0) * (fw + chair_gap)
            off = length / 2.0 + pullout + fd / 2.0
            lx, ly = end * off, t
            wx, wy = g.rot((lx, ly), phi, (0.0, 0.0))
            members.append((chair, c[0] + wx, c[1] + wy, rr, "chair"))
    return members


# ---------------------------------------------------- plan -> VW items
def placement_batch_items(plan: Plan) -> list[dict[str, Any]]:
    """Convert placements into `draw_batch` symbol items (`{"k": "symbol", ...}`)."""
    items: list[dict[str, Any]] = []
    for p in plan.placements:
        ox, oy = p.get("offset", [0.0, 0.0])
        rx, ry = g.rot((ox, oy), p["rot"])
        item: dict[str, Any] = {
            "k": "symbol",
            "name": p["symbol"],
            "x": p["cx"] - rx,
            "y": p["cy"] - ry,
            "rotation": p["rot"],
        }
        if p.get("class"):
            item["class"] = p["class"]
        items.append(item)
    return items


def placement_commands(plan: Plan, layer: str | None = None) -> list[dict[str, Any]]:
    """Convert placements into individual `place_symbol` command payloads."""
    cmds: list[dict[str, Any]] = []
    for p in plan.placements:
        ox, oy = p.get("offset", [0.0, 0.0])
        rx, ry = g.rot((ox, oy), p["rot"])
        params: dict[str, Any] = {
            "name": p["symbol"],
            "x": p["cx"] - rx,
            "y": p["cy"] - ry,
            "rotation": p["rot"],
        }
        if p.get("class"):
            params["class"] = p["class"]
        if layer:
            params["layer"] = layer
        cmds.append({"cmd": "place_symbol", "params": params})
    return cmds


# ------------------------------------------------------------------ doors
def add_door(
    plan: Plan,
    x: float,
    y: float,
    width: float = 900.0,
    hinge: str = "start",
    swing: str = "in",
    landing: float = 0.0,
) -> dict[str, Any]:
    room = plan.room
    n = len(room)
    best: tuple[float, int] | None = None
    for i in range(n):
        a, b = room[i], room[(i + 1) % n]
        dd = g.dist_pt_seg((x, y), a, b)
        if best is None or dd < best[0]:
            best = (dd, i)
    assert best is not None
    i = best[1]
    a, b = room[i], room[(i + 1) % n]
    edge_len = math.hypot(b[0] - a[0], b[1] - a[1])
    ex, ey = (b[0] - a[0]) / edge_len, (b[1] - a[1]) / edge_len
    t = max(width / 2.0, min(edge_len - width / 2.0, (x - a[0]) * ex + (y - a[1]) * ey))
    cx, cy = a[0] + ex * t, a[1] + ey * t
    e_ang = math.degrees(math.atan2(ey, ex))
    nx, ny = -ey, ex
    door = {
        "center": [cx, cy],
        "width": width,
        "edge": i,
        "n_angle": e_ang + 90.0,
        "hinge": hinge,
        "swing": swing,
    }
    if swing == "in":
        if hinge == "start":
            h = (cx - ex * width / 2.0, cy - ey * width / 2.0)
            a0 = e_ang
        else:
            h = (cx + ex * width / 2.0, cy + ey * width / 2.0)
            a0 = e_ang + 90.0
        pts: g.Polygon = [h] + [
            (
                h[0] + width * math.cos(math.radians(a0 + 90.0 * k / 12.0)),
                h[1] + width * math.sin(math.radians(a0 + 90.0 * k / 12.0)),
            )
            for k in range(13)
        ]
        plan.keepout.append(pts)
    if landing and landing > 0:
        plan.keepout.append([
            (cx - ex * width / 2.0, cy - ey * width / 2.0),
            (cx + ex * width / 2.0, cy + ey * width / 2.0),
            (cx + ex * width / 2.0 + nx * landing, cy + ey * width / 2.0 + ny * landing),
            (cx - ex * width / 2.0 + nx * landing, cy - ey * width / 2.0 + ny * landing),
        ])
    plan.doors.append(door)
    return {
        "door": len(plan.doors) - 1,
        "center": [round(cx, 2), round(cy, 2)],
        "wall_edge": i,
        "inward_angle": round(e_ang + 90.0, 2),
        "swing_zone_added": swing == "in",
    }


# ------------------------------------------------------------ circulation
def _inside_fast(p: g.Point, poly: g.Polygon) -> bool:
    x, y = p
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _free_grid(
    plan: Plan,
    rr: float,
    c: float,
    x0: float,
    y0: float,
    nx: int,
    ny: int,
) -> list[list[bool]]:
    room = plan.room
    free = [[False] * ny for _ in range(nx)]
    for i in range(nx):
        for j in range(ny):
            p = (x0 + (i + 0.5) * c, y0 + (j + 0.5) * c)
            if _inside_fast(p, room) and g.dist_to_boundary(p, room) >= rr - 1e-9:
                free[i][j] = True

    def block_box(
        bx0: float,
        by0: float,
        bx1: float,
        by1: float,
        distfn: Callable[[g.Point], float],
    ) -> None:
        i0 = max(0, int((bx0 - rr - x0) / c) - 1)
        i1 = min(nx - 1, int((bx1 + rr - x0) / c) + 1)
        j0 = max(0, int((by0 - rr - y0) / c) - 1)
        j1 = min(ny - 1, int((by1 + rr - y0) / c) + 1)
        for i in range(i0, i1 + 1):
            for j in range(j0, j1 + 1):
                if free[i][j] and distfn((x0 + (i + 0.5) * c, y0 + (j + 0.5) * c)) < rr - 1e-9:
                    free[i][j] = False

    for pl in plan.placements:
        cs = g.rect_corners(pl["cx"], pl["cy"], pl["w"], pl["d"], pl["rot"])
        bb = g.bbox(cs)
        block_box(bb[0], bb[1], bb[2], bb[3], _rect_dist(pl))
    for ob in plan.obstacles:
        if len(ob) >= 3:
            bb = g.bbox(ob)
            block_box(bb[0], bb[1], bb[2], bb[3], _poly_dist(ob))
    return free


def _rect_dist(pl: dict[str, Any]) -> Callable[[g.Point], float]:
    cx, cy, w, d, rot = pl["cx"], pl["cy"], pl["w"], pl["d"], pl["rot"]
    r = math.radians(-rot)
    cr, sr = math.cos(r), math.sin(r)

    def f(p: g.Point) -> float:
        dx, dy = p[0] - cx, p[1] - cy
        lx, ly = dx * cr - dy * sr, dx * sr + dy * cr
        ex, ey = max(abs(lx) - w / 2.0, 0.0), max(abs(ly) - d / 2.0, 0.0)
        return math.hypot(ex, ey)

    return f


def _poly_dist(poly: g.Polygon) -> Callable[[g.Point], float]:
    def f(p: g.Point) -> float:
        if g.point_in_poly(p, poly):
            return 0.0
        return g.dist_to_boundary(p, poly)

    return f


def _components(free: list[list[bool]], nx: int, ny: int) -> tuple[list[list[int]], list[int]]:
    lab = [[-1] * ny for _ in range(nx)]
    sizes: list[int] = []
    for i in range(nx):
        for j in range(ny):
            if free[i][j] and lab[i][j] < 0:
                k = len(sizes)
                lab[i][j] = k
                stack = [(i, j)]
                n = 0
                while stack:
                    a, b = stack.pop()
                    n += 1
                    for da, db in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        u, v = a + da, b + db
                        if 0 <= u < nx and 0 <= v < ny and free[u][v] and lab[u][v] < 0:
                            lab[u][v] = k
                            stack.append((u, v))
                sizes.append(n)
    return lab, sizes


def check_circulation(
    plan: Plan,
    clear_width: float = 900.0,
    turning_diameter: float | None = None,
    cell: float | None = None,
    max_cells: int = 25000,
    access_slack: float = 1.5,
) -> dict[str, Any]:
    r = clear_width / 2.0
    x0, y0, x1, y1 = g.bbox(plan.room)
    c = cell or max(r / 8.0, math.sqrt(max((x1 - x0) * (y1 - y0), 1.0) / max_cells))
    nx, ny = int((x1 - x0) / c) + 1, int((y1 - y0) / c) + 1
    free = _free_grid(plan, r, c, x0, y0, nx, ny)
    lab, sizes = _components(free, nx, ny)
    total_free = sum(sizes)

    seeds: set[int] = set()
    door_report = []
    for k, dr in enumerate(plan.doors):
        cx, cy = dr["center"]
        na = math.radians(dr["n_angle"])
        nxv, nyv = math.cos(na), math.sin(na)
        ex, ey = nyv, -nxv
        found = False
        half_steps = int(dr["width"] / 2 / c)
        for dist in [r + c * s for s in range(0, 4)]:
            for off in [o * c for o in range(-half_steps, half_steps + 1)]:
                px, py = cx + nxv * dist + ex * off, cy + nyv * dist + ey * off
                i, j = int((px - x0) / c), int((py - y0) / c)
                if 0 <= i < nx and 0 <= j < ny and free[i][j]:
                    seeds.add(lab[i][j])
                    found = True
        door_report.append({"door": k, "connected": found})

    if plan.doors:
        reach_labels = seeds
        note = None
    else:
        reach_labels = {max(range(len(sizes)), key=lambda q: sizes[q])} if sizes else set()
        note = "no doors defined: analysing the largest free area"
    reach_cells = sum(sizes[q] for q in reach_labels)

    inaccessible = []
    slack = r + access_slack * c
    for pl in plan.placements:
        cs = g.rect_corners(pl["cx"], pl["cy"], pl["w"], pl["d"], pl["rot"])
        bb = g.bbox(cs)
        fn = _rect_dist(pl)
        i0 = max(0, int((bb[0] - slack - x0) / c) - 1)
        i1 = min(nx - 1, int((bb[2] + slack - x0) / c) + 1)
        j0 = max(0, int((bb[1] - slack - y0) / c) - 1)
        j1 = min(ny - 1, int((bb[3] + slack - y0) / c) + 1)
        ok = False
        for i in range(i0, i1 + 1):
            for j in range(j0, j1 + 1):
                if (
                    free[i][j]
                    and lab[i][j] in reach_labels
                    and fn((x0 + (i + 0.5) * c, y0 + (j + 0.5) * c)) <= slack
                ):
                    ok = True
                    break
            if ok:
                break
        if not ok:
            inaccessible.append({"id": pl["id"], "symbol": pl["symbol"], "role": pl["role"]})

    pocket_min = (2 * r) ** 2 / (c * c)
    pockets = [
        sizes[q] * c * c
        for q in range(len(sizes))
        if q not in reach_labels and sizes[q] >= pocket_min
    ]
    out: dict[str, Any] = {
        "clear_width": clear_width,
        "cell_size": round(c, 1),
        "free_cells": total_free,
        "reachable_fraction_of_free": round(reach_cells / total_free, 3) if total_free else 0.0,
        "doors": door_report,
        "inaccessible_items": inaccessible[:25],
        "inaccessible_count": len(inaccessible),
        "unreachable_pockets": len(pockets),
        "unreachable_pocket_areas_units2": [round(a, 1) for a in pockets[:10]],
    }
    if note:
        out["note"] = note
    if turning_diameter:
        rt = turning_diameter / 2.0
        free_t = _free_grid(plan, rt, c, x0, y0, nx, ny)
        out["turning_circle_ok"] = any(
            free_t[i][j] and lab[i][j] in reach_labels
            for i in range(nx)
            for j in range(ny)
        )
        out["turning_diameter"] = turning_diameter
    out["passed"] = (
        all(d["connected"] for d in door_report)
        and not inaccessible
        and not pockets
        and bool(reach_labels)
        and bool(out.get("turning_circle_ok", True))
    )
    return out


def visual_balance(plan: Plan) -> dict[str, Any] | None:
    if not plan.placements:
        return None
    tot = sum(p["w"] * p["d"] for p in plan.placements)
    if tot <= 0:
        return None
    comx = sum(p["w"] * p["d"] * p["cx"] for p in plan.placements) / tot
    comy = sum(p["w"] * p["d"] * p["cy"] for p in plan.placements) / tot
    rc = g.centroid(plan.room)
    off = math.hypot(comx - rc[0], comy - rc[1])
    out: dict[str, Any] = {
        "offset_units": round(off, 1),
        "furniture_com": [round(comx, 1), round(comy, 1)],
        "room_centroid": [round(rc[0], 1), round(rc[1], 1)],
    }
    if plan.unit_to_m:
        out["offset_mm"] = round(off * plan.unit_to_m * 1000.0, 1)
    return out
