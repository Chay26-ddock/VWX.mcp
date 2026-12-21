"""Model health check: findings, scores and schedule completeness from `health_facts`.

The Vectorworks side (vw_runtime/cmd_health.py) only collects facts; every check is here, as
plain Python, so it can be tested without Vectorworks. Read-only: nothing here changes a
drawing. Rules and required fields come from a studio profile (JSON): the default ships with
the package, ~/.vectorworks-mcp/health-profile.json overrides it, and a `profile_path` given
per run overrides both.
"""

from __future__ import annotations

import copy
import datetime
import html
import json
import math
import os
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from .stats import doc_slug

DEFAULT_PROFILE_PATH = Path(__file__).with_name("health_profile_default.json")
DATA_DIR = Path.home() / ".vectorworks-mcp"

CATEGORIES = {
    "spatial": "Spatial & coordinates",
    "geometry": "Geometry hygiene",
    "relations": "Walls & openings",
    "data": "Data & naming",
    "file": "File size & resources",
}
SEVERITY_WEIGHT = {"error": 10.0, "warning": 3.0, "info": 0.0}
MAX_UUIDS = 200
T_LINE, T_TEXT, T_LOCUS, T_LOCUS3D, T_SYMBOL, T_GROUP, T_WALL, T_PIO, T_DIM = 2, 10, 17, 9, 15, 11, 68, 86, 63
NO_SIZE_TYPES = {T_TEXT, T_LOCUS, T_LOCUS3D}


# ------------------------------------------------------------------------- profile
def _data_dir() -> Path:
    env = os.environ.get("VW_MCP_DATA_DIR", "").strip()
    return Path(env).expanduser() if env else DATA_DIR


def _merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_profile(path: str | None = None) -> dict[str, Any]:
    """The default profile, overridden by ~/.vectorworks-mcp/health-profile.json and `path`.
    Dicts merge key by key; lists (schedules, placeholders) replace the default's list."""
    prof = json.loads(DEFAULT_PROFILE_PATH.read_text(encoding="utf-8"))
    sources = ["default"]
    for p in (_data_dir() / "health-profile.json", Path(path).expanduser() if path else None):
        if p and p.is_file():
            prof = _merge(prof, json.loads(p.read_text(encoding="utf-8")))
            sources.append(str(p))
    prof["_sources"] = sources
    return prof


def wanted_fields(profile: dict[str, Any]) -> list[str]:
    """Record field names the collector should return (every name any schedule asks for)."""
    out: set[str] = set()
    for s in profile.get("schedules") or []:
        for f in s.get("fields") or []:
            out.update(f.get("any") or [])
    return sorted(out)


# ------------------------------------------------------------------------- geometry
def _centre(bb: list[float]) -> tuple[float, float]:
    return (bb[0] + bb[2]) / 2.0, (bb[1] + bb[3]) / 2.0


def _seg_dist(p: list[float], a: list[float], b: list[float]) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy
    if L2 <= 0:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


def _shoelace(pts: list[list[float]]) -> float:
    a = 0.0
    for i in range(len(pts)):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % len(pts)]
        a += x1 * y2 - x2 * y1
    return abs(a) / 2.0


def _inside(x: float, y: float, pts: list[list[float]]) -> bool:
    ins = False
    j = len(pts) - 1
    for i in range(len(pts)):
        xi, yi = pts[i]
        xj, yj = pts[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi:
            ins = not ins
        j = i
    return ins


def _segs_cross(a: list[float], b: list[float], c: list[float], d: list[float]) -> bool:
    def orient(p, q, r):
        v = (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
        return 0 if abs(v) < 1e-9 else (1 if v > 0 else -1)
    o1, o2, o3, o4 = orient(a, b, c), orient(a, b, d), orient(c, d, a), orient(c, d, b)
    return o1 != o2 and o3 != o4 and 0 not in (o1, o2, o3, o4)


def _self_intersects(pts: list[list[float]]) -> bool:
    n = len(pts)
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            if _segs_cross(a, b, pts[j], pts[(j + 1) % n]):
                return True
    return False


def _overlap_area(p1: list[list[float]], p2: list[list[float]], steps: int = 60) -> float:
    """Overlap area of two simple polygons, estimated on a grid over their common box."""
    b1 = [min(x for x, _ in p1), min(y for _, y in p1), max(x for x, _ in p1), max(y for _, y in p1)]
    b2 = [min(x for x, _ in p2), min(y for _, y in p2), max(x for x, _ in p2), max(y for _, y in p2)]
    x0, y0, x1, y1 = max(b1[0], b2[0]), max(b1[1], b2[1]), min(b1[2], b2[2]), min(b1[3], b2[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    dx, dy = (x1 - x0) / steps, (y1 - y0) / steps
    hits = 0
    for i in range(steps):
        x = x0 + (i + 0.5) * dx
        for j in range(steps):
            y = y0 + (j + 0.5) * dy
            if _inside(x, y, p1) and _inside(x, y, p2):
                hits += 1
    return hits * dx * dy


# ------------------------------------------------------------------------- findings
_SINGULAR = (
    ("1 objects", "1 object"), ("1 walls", "1 wall"), ("1 lines", "1 line"),
    ("1 exact duplicates", "1 exact duplicate"), ("1 doors/windows", "1 door/window"),
    ("1 wall ends stop", "1 wall end stops"), ("1 wall ends meet", "1 wall end meets"),
    ("1 wall ends butt", "1 wall end butts"), ("1 symbol definitions are", "1 symbol definition is"),
    ("1 sets of", "1 set of"),
)


class _Report:
    def __init__(self) -> None:
        self.findings: list[dict[str, Any]] = []

    def add(self, cat: str, sev: str, code: str, title: str, detail: str = "",
            objs: list[dict[str, Any]] | None = None, **extra: Any) -> None:
        objs = objs or []
        if title.startswith("1 "):
            for many, one in _SINGULAR:
                if title.startswith(many):
                    title = one + title[len(many):]
                    break
        f = {"id": "%s-%d" % (code, len(self.findings) + 1), "category": cat, "severity": sev,
             "code": code, "title": title, "detail": detail, "count": len(objs),
             "uuids": [o["u"] for o in objs[:MAX_UUIDS]]}
        layers = sorted({o.get("l") for o in objs if o.get("l")})
        classes = sorted({o.get("c") for o in objs if o.get("c")})
        if layers:
            f["layers"] = layers[:10]
        if classes:
            f["classes"] = classes[:10]
        f.update(extra)
        if not objs:
            f["count"] = len(extra.get("names") or extra.get("sets") or extra.get("marks") or []) or 1
        self.findings.append(f)


def _check_spatial(r: _Report, facts: dict[str, Any], objs: list[dict], prof: dict, mm: float) -> None:
    th = prof["thresholds"]
    utm = mm / 1000.0
    far = th["far_from_origin_m"]
    by_layer = defaultdict(list)
    for o in objs:
        if o.get("d") or not o.get("bb"):
            continue
        cx, cy = _centre(o["bb"])
        if math.hypot(cx, cy) * utm > far:
            by_layer[o.get("l")].append(o)
    for layer, lst in by_layer.items():
        r.add("spatial", "error", "far_from_origin", "%d objects more than %g km from the internal origin on '%s'"
              % (len(lst), far / 1000.0, layer),
              "Far coordinates cause precision jitter, clipping errors and misaligned federated models. "
              "Move the drawing to the origin and use the user origin or georeferencing for real coordinates.", lst)
    uo = (facts.get("doc") or {}).get("user_origin")
    if uo and math.hypot(uo[0], uo[1]) * utm > far:
        r.add("spatial", "info", "user_origin_far", "The user origin is %.1f km from the internal origin"
              % (math.hypot(uo[0], uo[1]) * utm / 1000.0), "Fine if intended (site coordinates); check exports.")

    # Spaces: outline validity and overlaps
    spaces = [o for o in objs if o.get("n") == "Space"]
    good = []
    for s in spaces:
        pts = s.get("pts") or []
        if len(pts) >= 4 and _self_intersects(pts):
            r.add("spatial", "error", "space_self_intersects", "Space outline crosses itself",
                  "Areas of a self-crossing outline are wrong. Redraw the boundary.", [s])
        elif len(pts) < 3 or _shoelace(pts) * utm * utm < 0.01:
            r.add("spatial", "error", "space_no_area", "Space without a usable outline",
                  "The Space has fewer than 3 points or no area, so it adds nothing to area schedules.", [s])
        else:
            good.append(s)
    lim = th["space_overlap_m2"]
    for i in range(len(good)):
        for j in range(i + 1, len(good)):
            a, b = good[i], good[j]
            if a.get("l") != b.get("l"):
                continue
            A, B = a["bb"], b["bb"]
            if A[2] <= B[0] or B[2] <= A[0] or A[3] <= B[1] or B[3] <= A[1]:
                continue
            area = _overlap_area(a["pts"], b["pts"]) * utm * utm
            if area > lim:
                r.add("spatial", "error", "space_overlap", "Two Spaces overlap by about %.2f m²" % area,
                      "Overlapping rooms count the same floor area twice in area schedules.", [a, b],
                      overlap_m2=round(area, 2))

    # Non-uniform symbol scale
    lst = [o for o in objs if o.get("sc") and len({o["sc"][0], o["sc"][1], o["sc"][2]}) > 1]
    if lst:
        r.add("spatial", "warning", "symbol_nonuniform_scale", "%d symbols scaled unevenly (X ≠ Y ≠ Z)" % len(lst),
              "Unevenly scaled symbols distort products and their quantities. Use a symbol at its real size.", lst)

    # Unit sanity: real furniture and fixtures are 0.2 to 20 m.
    sizes = sorted(max(o["bb"][2] - o["bb"][0], o["bb"][3] - o["bb"][1]) * mm
                   for o in objs if o.get("t") == T_SYMBOL and not o.get("d") and o.get("bb"))
    if len(sizes) >= 5:
        med = sizes[len(sizes) // 2]
        if med < 20 or med > 20000:
            r.add("spatial", "warning", "unit_scale", "Symbols have a median size of %.4g mm" % med,
                  "That suggests a unit or scale error (for example metres drawn as millimetres).")


def _check_geometry(r: _Report, objs: list[dict], prof: dict, mm: float) -> None:
    th = prof["thresholds"]
    zero = [o for o in objs if o.get("bb") and o.get("t") not in NO_SIZE_TYPES
            and abs(o["bb"][2] - o["bb"][0]) * mm < 0.01 and abs(o["bb"][3] - o["bb"][1]) * mm < 0.01]
    if zero:
        r.add("geometry", "error", "zero_size", "%d objects with no size" % len(zero),
              "Zero-size objects are leftovers: invisible, but they count in schedules and exports.", zero)
    for kind, t, sev in (("walls", T_WALL, "error"), ("lines", T_LINE, "warning")):
        short = [o for o in objs if o.get("t") == t and o.get("p1") and o.get("p2")
                 and 0 < math.hypot(o["p2"][0] - o["p1"][0], o["p2"][1] - o["p1"][1]) * mm < th["short_mm"]]
        if short:
            r.add("geometry", sev, "short_" + kind, "%d %s shorter than %g mm" % (len(short), kind, th["short_mm"]),
                  "Tiny segments are usually slivers from trimming or joining; they break joins and take-offs.", short)
    tol = max(th["duplicate_tol_mm"] / mm, 1e-6)
    groups = defaultdict(list)
    for o in objs:
        if not o.get("bb") or o.get("t") in (T_DIM,):
            continue
        key = (o.get("t"), o.get("l"), o.get("c"), o.get("g"), o.get("s"), o.get("n"), o.get("sig"),
               tuple(round(v / tol) for v in o["bb"]))
        groups[key].append(o)
    dup = [lst for lst in groups.values() if len(lst) > 1]
    if dup:
        extra = [o for lst in dup for o in lst[1:]]
        r.add("geometry", "error", "duplicates", "%d exact duplicates (same type, class and place)" % len(extra),
              "Duplicates are counted twice in schedules and orders and flicker in 3D. The listed objects are "
              "the extra copies; one of each set is kept.", extra, sets=len(dup))


def _check_relations(r: _Report, objs: list[dict], prof: dict, mm: float) -> None:
    th = prof["thresholds"]
    loose = [o for o in objs if o.get("n") in ("Door", "Window") and not o.get("w")]
    if loose:
        r.add("relations", "error", "opening_not_in_wall", "%d doors/windows not inside a wall" % len(loose),
              "They make no hole in the wall and lose their wall relation in IFC (no IfcRelVoidsElement).", loose)
    short = th["short_mm"] / mm
    walls = [o for o in objs if o.get("t") == T_WALL and o.get("p1") and o.get("p2")
             and math.dist(o["p1"], o["p2"]) >= short]  # stubs are reported as short walls instead
    gap = th["wall_gap_mm"] / mm
    gaps, other_layer, butting = [], [], []
    for w in walls:
        for end in (w["p1"], w["p2"]):
            best, best_d = None, None
            for v in walls:
                if v is w:
                    continue
                d = _seg_dist(end, v["p1"], v["p2"])
                if best_d is None or d < best_d:
                    best, best_d = v, d
            if best is None:
                continue
            half = (best.get("th") or 0) / 2.0
            if best_d <= 0.5 / mm:
                continue
            if best.get("l") != w.get("l") and best_d <= half + gap:
                other_layer.append(w)
            elif abs(best_d - half) <= 1.0 / mm:
                butting.append(w)
            elif half + 1.0 / mm < best_d <= half + gap:  # ends inside the other wall are not gaps
                gaps.append((w, (best_d - half) * mm))
    if gaps:
        r.add("relations", "warning", "wall_gap", "%d wall ends stop just short of another wall" % len(gaps),
              "Gaps of %s mm leave open joints in plan and in take-offs. Join the walls."
              % ", ".join(sorted({"%.0f" % g for _, g in gaps})[:8]), [w for w, _ in gaps])
    if other_layer:
        r.add("relations", "warning", "wall_other_layer", "%d wall ends meet a wall on another layer" % len(other_layer),
              "Walls on different layers cannot join. Put the walls of one plan on one layer.", other_layer)
    if butting:
        r.add("relations", "info", "wall_butts_face", "%d wall ends butt against a wall face without a join"
              % len(butting), "This draws a line across the junction. Join them if they are one construction.",
              butting)
    wall_layers = sorted({w.get("l") for w in walls})
    if len(wall_layers) > 1:
        boxes = {}
        for w in walls:
            b = boxes.setdefault(w["l"], list(w["bb"]))
            b[0], b[1], b[2], b[3] = min(b[0], w["bb"][0]), min(b[1], w["bb"][1]), max(b[2], w["bb"][2]), max(b[3], w["bb"][3])
        clash = [(a, b) for i, a in enumerate(wall_layers) for b in wall_layers[i + 1:]
                 if not (boxes[a][2] < boxes[b][0] or boxes[b][2] < boxes[a][0]
                         or boxes[a][3] < boxes[b][1] or boxes[b][3] < boxes[a][1])]
        if clash:
            r.add("relations", "warning", "walls_split_layers", "Walls of one plan are on %d layers"
                  % len({x for pair in clash for x in pair}),
                  "Overlapping walls on " + "; ".join("'%s' + '%s'" % p for p in clash[:4])
                  + ". They cannot join and are easily counted twice.")
    sig = defaultdict(list)
    for o in objs:
        if o.get("t") == T_GROUP and o.get("sig") and (o.get("k") or 0) >= 2:
            sig[o["sig"]].append(o)
    for lst in sig.values():
        if len(lst) >= th["identical_groups_min"]:
            r.add("relations", "info", "groups_could_be_symbol", "%d identical groups (%d objects each)"
                  % (len(lst), lst[0].get("k") or 0),
                  "As one symbol they are lighter, change together and export as IfcMappedItem.", lst)


def _cell_value(o: dict, names: list[str]) -> str | None:
    f = o.get("f") or {}
    low = {k.lower(): v for k, v in f.items()}
    for n in names:
        v = low.get(n.lower())
        if v is not None and str(v).strip() != "":
            return str(v).strip()
    return None


def _calc(o: dict, what: str, mm: float) -> str | None:
    bb = o.get("bb")
    if what == "area_m2" and o.get("pts") and len(o["pts"]) >= 3:
        return "%.2f" % (_shoelace(o["pts"]) * (mm / 1000.0) ** 2)
    if what == "length_m" and o.get("p1") and o.get("p2"):
        return "%.2f" % (math.hypot(o["p2"][0] - o["p1"][0], o["p2"][1] - o["p1"][1]) * mm / 1000.0)
    if what == "thickness_mm" and o.get("th"):
        return "%.0f" % (o["th"] * mm)
    if what == "size_mm" and bb:
        return "%.0f × %.0f" % ((bb[2] - bb[0]) * mm, (bb[3] - bb[1]) * mm)
    if what == "symbol":
        return o.get("s")
    if what == "host_wall":
        return "yes" if o.get("w") else None
    return None


def _matches(o: dict, match: Any) -> bool:
    for alt in (match if isinstance(match, list) else [match]):
        ok = True
        if alt.get("pio") and o.get("n") not in alt["pio"]:
            ok = False
        if ok and alt.get("type"):
            tmap = {"symbol": T_SYMBOL, "wall": T_WALL, "group": T_GROUP, "plugin": T_PIO}
            if o.get("t") not in [tmap.get(t, -1) for t in alt["type"]]:
                ok = False
        if ok and alt.get("class_regex") and not re.search(alt["class_regex"], o.get("c") or ""):
            ok = False
        if ok:
            return True
    return False


def _schedules(r: _Report, objs: list[dict], prof: dict, mm: float) -> list[dict[str, Any]]:
    placeholders = {p.lower() for p in prof.get("placeholders") or []}
    out = []
    for s in prof.get("schedules") or []:
        rows = [o for o in objs if _matches(o, s.get("match") or {})]
        fields = s.get("fields") or []
        table, filled, total, placeholder_rows, marks = [], 0, 0, [], defaultdict(list)
        for o in rows:
            cells, missing, ph = {}, 0, False
            for f in fields:
                v = _calc(o, f["calc"], mm) if f.get("calc") else _cell_value(o, f.get("any") or [])
                total += 1
                if v is None:
                    missing += 1
                elif v.lower() in placeholders:
                    ph = True
                    missing += 1
                else:
                    filled += 1
                cells[f["label"]] = v
                if s.get("mark") and f["label"] == s["mark"] and v and v.lower() not in placeholders:
                    marks[v].append(o)
            if ph:
                placeholder_rows.append(o)
            table.append({"uuid": o["u"], "layer": o.get("l"), "class": o.get("c"), "cells": cells,
                          "missing": missing})
        pct = round(100.0 * filled / total, 1) if total else None
        out.append({"id": s["id"], "label": s["label"], "columns": [f["label"] for f in fields],
                    "count": len(rows), "complete_pct": pct, "rows": table[:2000]})
        dups = {k: lst for k, lst in marks.items() if len(lst) > 1}
        if dups:
            r.add("data", "error", "duplicate_marks", "%s: %s used more than once (%s)"
                  % (s["label"], "1 mark" if len(dups) == 1 else "%d marks" % len(dups), ", ".join(sorted(dups)[:6])),
                  "Each item needs its own mark for schedules, orders and site.",
                  [o for lst in dups.values() for o in lst], marks=sorted(dups))
        if placeholder_rows:
            r.add("data", "warning", "placeholder_values", "%s: %d items with placeholder values ('TBD', 'Generic'...)"
                  % (s["label"], len(placeholder_rows)), "Placeholders look filled but carry no information.",
                  placeholder_rows)
        if rows and pct is not None and pct < 50:
            r.add("data", "info", "schedule_incomplete", "%s: only %.0f%% of the required fields are filled"
                  % (s["label"], pct), "See the completeness table. Required fields come from the studio profile.",
                  rows)
    return out


def _check_data(r: _Report, facts: dict, objs: list[dict], prof: dict) -> None:
    none = [o for o in objs if (o.get("c") or "None") == "None" and o.get("t") not in (T_DIM,)]
    if none:
        r.add("data", "warning", "class_none", "%d objects in class 'None'" % len(none),
              "Unclassified objects can't be switched, styled or scheduled by class.", none)
    nm = prof.get("naming") or {}
    rx = re.compile(nm["class_regex"]) if nm.get("class_regex") else None
    exempt = set(nm.get("class_exempt") or [])
    prefixes = tuple(nm.get("class_exempt_prefixes") or [])
    if rx:
        used = defaultdict(list)
        for o in objs:
            used[o.get("c") or "None"].append(o)
        bad = sorted(c for c in used if c not in exempt and not c.startswith(prefixes) and not rx.search(c))
        if bad:
            lst = [o for c in bad for o in used[c]]
            r.add("data", "warning", "class_naming", "%d classes in use don't follow the studio naming" % len(bad),
                  "Classes: " + ", ".join(bad[:12]) + (" ..." if len(bad) > 12 else ""), lst, names=bad)
    lrx = re.compile(nm["layer_regex"]) if nm.get("layer_regex") else None
    if lrx:
        bad = [l["name"] for l in facts.get("layers") or [] if l.get("kind") == "design" and not lrx.search(l["name"])]
        if bad:
            r.add("data", "info", "layer_naming", "%d design layers don't follow the studio naming" % len(bad),
                  "Layers: " + ", ".join(bad[:12]), names=bad)


_DUP_SUFFIX = re.compile(r"(\s*\(\d+\)|[\s_-]*copy(\s*\d+)?|[\s_-]+\d+)$", re.IGNORECASE)


def _check_file(r: _Report, facts: dict, prof: dict) -> None:
    res = facts.get("resources") or {}
    use = facts.get("symbol_use") or {}
    unused = sorted(n for n in res.get("symbols") or [] if not use.get(n))
    if unused:
        r.add("file", "info", "unused_symbols", "%d symbol definitions are not used" % len(unused),
              "Purge them to make the file lighter: " + ", ".join(unused[:10]) + (" ..." if len(unused) > 10 else ""),
              names=unused)
    for kind, names in res.items():
        if not names:
            continue
        norm = defaultdict(list)
        for n in names:
            base = n
            while True:
                nb = _DUP_SUFFIX.sub("", base)
                if nb == base:
                    break
                base = nb
            norm[base.strip().lower()].append(n)
        sets = [v for v in norm.values() if len(v) > 1]
        if sets:
            r.add("file", "info", "near_duplicate_" + kind, "%d sets of near-duplicate %s"
                  % (len(sets), kind.replace("_", " ")),
                  "; ".join(" = ".join(s[:4]) for s in sets[:6]), sets=sets[:50])
    heavy = [l for l in facts.get("layers") or [] if (l.get("count") or 0) > prof["thresholds"]["heavy_layer_objects"]]
    for l in heavy:
        r.add("file", "info", "heavy_layer", "Layer '%s' has %d objects" % (l["name"], l["count"]),
              "Heavy layers slow down redraws. Look for exploded symbols, imported DWG detail or hatches as lines.")
    if facts.get("truncated"):
        r.add("file", "warning", "truncated", "The check stopped at the object limit",
              "Not every object was checked. Run it on fewer layers or raise max_objects.")


# ------------------------------------------------------------------------- scoring
def _score(findings: list[dict], cat: str) -> dict[str, Any]:
    pts = 0.0
    counts = {"error": 0, "warning": 0, "info": 0}
    for f in findings:
        if f["category"] != cat:
            continue
        counts[f["severity"]] += 1
        pts += SEVERITY_WEIGHT[f["severity"]] * (1.0 + math.log2(max(1, f.get("count") or 1)))
    score = round(100.0 * 30.0 / (30.0 + pts))
    light = "green" if score >= 90 else ("amber" if score >= 70 else "red")
    return {"label": CATEGORIES[cat], "score": score, "light": light, **counts}


def analyse(facts: dict[str, Any], profile: dict[str, Any] | None = None) -> dict[str, Any]:
    """Findings, category scores and schedule completeness for `health_facts` output."""
    prof = profile or load_profile()
    mm = float((facts.get("units") or {}).get("unit_to_mm") or 1.0)
    objs = [o for o in facts.get("objects") or [] if o.get("u")]
    r = _Report()
    _check_spatial(r, facts, objs, prof, mm)
    _check_geometry(r, objs, prof, mm)
    _check_relations(r, objs, prof, mm)
    _check_data(r, facts, objs, prof)
    schedules = _schedules(r, objs, prof, mm)
    _check_file(r, facts, prof)
    order = {"error": 0, "warning": 1, "info": 2}
    r.findings.sort(key=lambda f: (order[f["severity"]], list(CATEGORIES).index(f["category"]), -f["count"]))
    cats = {c: _score(r.findings, c) for c in CATEGORIES}
    overall = round(sum(c["score"] for c in cats.values()) / len(cats))
    doc = facts.get("doc") or {}
    return {
        "doc": doc.get("file"),
        "checked_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "profile": prof.get("name"),
        "profile_sources": prof.get("_sources"),
        "objects_checked": len(objs),
        "truncated": bool(facts.get("truncated")),
        "overall": overall,
        "categories": cats,
        "findings": r.findings,
        "schedules": schedules,
        "totals": {s: sum(1 for f in r.findings if f["severity"] == s) for s in ("error", "warning", "info")},
    }


# ------------------------------------------------------------------------- snapshots
def _history_path(doc: str | None) -> Path:
    d = _data_dir() / "health"
    d.mkdir(parents=True, exist_ok=True)
    return d / ("%s.json" % doc_slug(doc))


def save_snapshot(report: dict[str, Any]) -> dict[str, Any]:
    """Append a short summary of this run and return the change against the previous run."""
    path = _history_path(report.get("doc"))
    hist = []
    if path.is_file():
        try:
            hist = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            hist = []
    snap = {"at": report["checked_at"], "overall": report["overall"], "totals": report["totals"],
            "scores": {k: v["score"] for k, v in report["categories"].items()},
            "codes": sorted({f["code"] for f in report["findings"]})}
    prev = hist[-1] if hist else None
    hist = (hist + [snap])[-100:]
    path.write_text(json.dumps(hist, indent=1), encoding="utf-8")
    if not prev:
        return {"previous": None}
    return {"previous": prev["at"], "overall_delta": snap["overall"] - prev["overall"],
            "errors_delta": snap["totals"]["error"] - prev["totals"]["error"],
            "warnings_delta": snap["totals"]["warning"] - prev["totals"]["warning"],
            "new_codes": sorted(set(snap["codes"]) - set(prev["codes"])),
            "fixed_codes": sorted(set(prev["codes"]) - set(snap["codes"]))}


def history(doc: str | None) -> list[dict[str, Any]]:
    path = _history_path(doc)
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
    except (OSError, ValueError):
        return []


# ------------------------------------------------------------------------- report
def to_html(report: dict[str, Any]) -> str:
    """A self-contained HTML report (for the BIM coordinator or client)."""
    e = html.escape
    colours = {"green": "#2e7d32", "amber": "#ef8f00", "red": "#c62828"}
    cards = "".join(
        '<div class="card"><div class="s" style="color:%s">%d</div><div>%s</div><small>%d errors · %d warnings</small></div>'
        % (colours[c["light"]], c["score"], e(c["label"]), c["error"], c["warning"])
        for c in report["categories"].values())
    rows = "".join(
        "<tr><td class='%s'>%s</td><td>%s</td><td>%s<br><small>%s</small></td><td>%d</td><td>%s</td></tr>"
        % (f["severity"], f["severity"], e(CATEGORIES[f["category"]]), e(f["title"]), e(f.get("detail") or ""),
           f["count"], e(", ".join(f.get("layers") or [])))
        for f in report["findings"])
    sched = "".join(
        "<tr><td>%s</td><td>%d</td><td>%s</td></tr>"
        % (e(s["label"]), s["count"], "–" if s["complete_pct"] is None else "%.0f%%" % s["complete_pct"])
        for s in report["schedules"])
    return """<!DOCTYPE html><html><head><meta charset="utf-8"><title>Model health – %s</title><style>
body{font:14px -apple-system,Helvetica,sans-serif;margin:32px;color:#222}h1{margin:0 0 4px}
.cards{display:flex;gap:12px;margin:20px 0}.card{border:1px solid #ddd;border-radius:8px;padding:12px 16px;min-width:140px}
.s{font-size:32px;font-weight:700}table{border-collapse:collapse;width:100%%;margin:12px 0 28px}
td,th{border-bottom:1px solid #eee;padding:6px 8px;text-align:left;vertical-align:top}
.error{color:#c62828;font-weight:600}.warning{color:#ef8f00;font-weight:600}.info{color:#555}small{color:#666}
</style></head><body><h1>Model health: %s</h1><div>Checked %s · %d objects · profile: %s · overall %d/100</div>
<div class="cards">%s</div><h2>Findings</h2><table><tr><th>Severity</th><th>Category</th><th>Finding</th><th>Objects</th><th>Layers</th></tr>%s</table>
<h2>Schedule completeness</h2><table><tr><th>Schedule</th><th>Items</th><th>Fields filled</th></tr>%s</table></body></html>""" % (
        e(report.get("doc") or ""), e(report.get("doc") or ""), e(report["checked_at"]), report["objects_checked"],
        e(report.get("profile") or ""), report["overall"], cards, rows, sched)
