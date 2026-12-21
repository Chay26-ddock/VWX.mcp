"""Offline spatial test-fit planner, CAD standards, and live plan-apply tools.

Plans and measured symbol footprints are stored in `~/.vectorworks-mcp/`
(overrideable via `VW_MCP_DATA_DIR`), kept strictly separate from legacy `~/.vwx-bridge/`.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from .. import geometry as g
from .. import layout as L
from .. import standards as S
from ..client import VWBridgeError, get_client
from . import clean_params, safe_command

DEFAULT_DATA_DIR = Path.home() / ".vectorworks-mcp"


def _data_dir() -> Path:
    env = os.environ.get("VW_MCP_DATA_DIR", "").strip()
    base = Path(env).expanduser() if env else DEFAULT_DATA_DIR
    base.mkdir(parents=True, exist_ok=True)
    return base


def _plan_dir() -> Path:
    d = _data_dir() / "plans"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _symbols_file() -> Path:
    return _data_dir() / "symbols.json"


def _read_json(path: Path, default: Any = None) -> Any:
    try:
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        pass
    return default


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _load_symbols() -> dict[str, dict[str, float]]:
    data = _read_json(_symbols_file(), {})
    return data if isinstance(data, dict) else {}


def _save_symbols(symbols: dict[str, dict[str, float]]) -> None:
    _write_json(_symbols_file(), symbols)


def record_measured_symbols(measured: dict[str, Any]) -> None:
    """Persist measured symbol footprints returned by `measure_symbols`."""
    if not isinstance(measured, dict):
        return
    symbols = _load_symbols()
    changed = False
    for name, info in measured.items():
        if isinstance(info, dict) and "error" not in info and "w" in info and "d" in info:
            symbols[name] = {
                "w": float(info["w"]),
                "d": float(info["d"]),
                "offset_x": float(info.get("offset_x", 0.0)),
                "offset_y": float(info.get("offset_y", 0.0)),
            }
            changed = True
    if changed:
        _save_symbols(symbols)


def _plan_path(plan_id: str) -> Path:
    safe_id = re.sub(r"[^A-Za-z0-9_-]", "_", plan_id)
    return _plan_dir() / f"{safe_id}.json"


def _load_plan(plan_id: str) -> L.Plan:
    d = _read_json(_plan_path(plan_id))
    if not d:
        raise ValueError(f"Unknown plan '{plan_id}' (call vw_plan_list to see saved plans)")
    return L.Plan.from_dict(d)


def _save_plan(plan: L.Plan) -> None:
    _write_json(_plan_path(plan.id), plan.to_dict())


def _spec(symbol: str, w: float | None, d: float | None, front_deg: float) -> L.Spec:
    symbols = _load_symbols()
    info = symbols.get(symbol)
    if w is None or d is None:
        if not info:
            raise ValueError(
                f"Size of symbol '{symbol}' is unknown: call vw_measure_symbols(names=['{symbol}']), "
                "vw_set_symbol_size(...), or pass explicit w and d."
            )
        w = info["w"] if w is None else w
        d = info["d"] if d is None else d
    off = (info["offset_x"], info["offset_y"]) if info else (0.0, 0.0)
    return L.Spec(symbol, w, d, front_deg, off)


def _plan_result(plan: L.Plan, res: dict[str, Any], extra: dict[str, Any] | None = None) -> dict[str, Any]:
    out = {"ok": True, **res, "plan_id": plan.id, "plan_total_items": len(plan.placements)}
    if extra:
        out.update(extra)
    if res.get("added", 0) == 0 and "error" not in res:
        out["note"] = "nothing fits with these settings; try smaller aisle/clearances or another orientation"
    return out


def register(mcp: Any) -> dict[str, Any]:
    tools: dict[str, Any] = {}

    def tool(fn: Any) -> Any:
        mcp.tool()(fn)
        tools[fn.__name__] = fn
        return fn

    # ------------------------------------------------------------ CAD standards
    @tool
    def vw_standards(topic: str = "all") -> dict[str, Any]:
        """Return office CAD standards (NL-SfB Table 1 classes, deliverable layer/sheet specs,
        reserved layer rules, anthropometric clearances, and D/DOCK millwork/joinery construction rules in mm).
        topic: 'all', 'classes', 'layers', 'clearances', or 'millwork'."""
        out: dict[str, Any] = {"ok": True}
        if topic in ("all", "classes"):
            out["classes"] = [
                {
                    "code": e[0],
                    "name": e[1],
                    "pen_weight_mm": e[2],
                    "line_type": e[3],
                    "fill": list(e[4]),
                }
                for e in S.CLASSES
            ]
            out["groups"] = {k: list(v) for k, v in S.DDOCK_CLASS_GROUPS.items()}
            out["total_classes"] = len(S.DDOCK_CLASSES)
            out["default_class_by_role"] = dict(S.ROLE_CLASS)
        if topic in ("all", "layers"):
            out["deliverables"] = {
                k: {
                    "file_suffix": v[0],
                    "design_layer": v[1],
                    "sheet": v[2],
                    "title": v[3],
                }
                for k, v in S.DELIVERABLES.items()
            }
            out["reserved_layer_names"] = dict(S.RESERVED_LAYER_NAMES)
        if topic in ("all", "clearances"):
            out["clearances_mm"] = dict(S.CLEARANCES_MM)
            out["section_cut_plane_mm"] = S.SECTION_CUT_PLANE_MM
        if topic in ("all", "millwork"):
            out["millwork_standards_mm"] = dict(S.MILLWORK_STANDARDS_MM)
            out["millwork_detail_classes"] = dict(S.MILLWORK_DETAIL_CLASSES)
            out["millwork_drafting_rules"] = list(S.MILLWORK_DRAFTING_RULES)
        return out

    @tool
    def vw_setup_standard_classes(
        codes: list[str] | None = None,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        """Create canonical D/DOCK studio classes (`<GROUP>-<subclass>`) in the live Vectorworks document.
        codes: optional list of exact class names or group codes (e.g. ['82 STANDARD FURNITURE-new furniture']); empty/None creates all 140 D/DOCK classes."""
        chosen = S.CLASSES if not codes else [e for e in (S.find_class(c) for c in codes) if e]
        if codes and len(chosen) != len(codes):
            return {
                "ok": False,
                "error": {
                    "code": "invalid_params",
                    "message": "One or more unknown NL-SfB class codes.",
                },
                "known_codes": [e[0] for e in S.CLASSES],
            }
        created: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        client = get_client()
        for entry in chosen:
            params = S.class_attrs(entry)
            params["overwrite"] = overwrite
            params.pop("line_type", None)
            try:
                res = client.run_command(
                    "setup_class",
                    args=clean_params(params),
                    undo_name=f"AI: Setup Class {entry[1]}",
                    wrap_undo=True,
                )
                created.append({"class": entry[1], **res})
            except VWBridgeError as exc:
                errors.append({"class": entry[1], "error": exc.message, "code": exc.code})
                if exc.code in ("connection_refused", "connection_error", "timeout"):
                    break
        return {
            "ok": len(errors) == 0,
            "requested": len(chosen),
            "configured": len(created),
            "classes": [e[1] for e in chosen],
            "results": created,
            "errors": errors,
        }

    # ------------------------------------------------------------ symbol sizes
    @tool
    def vw_symbol_info(names: list[str] | None = None) -> dict[str, Any]:
        """Return cached symbol plan footprints (w, d, offset_x, offset_y) measured via
        vw_measure_symbols or set manually with vw_set_symbol_size."""
        symbols = _load_symbols()
        if names:
            return {"ok": True, "symbols": {n: symbols.get(n, "not measured") for n in names}}
        return {"ok": True, "symbols": symbols}

    @tool
    def vw_set_symbol_size(
        name: str,
        w: float,
        d: float,
        offset_x: float = 0.0,
        offset_y: float = 0.0,
    ) -> dict[str, Any]:
        """Manually record a symbol's plan footprint (w x d in document units) and insertion offset."""
        symbols = _load_symbols()
        symbols[name] = {
            "w": float(w),
            "d": float(d),
            "offset_x": float(offset_x),
            "offset_y": float(offset_y),
        }
        _save_symbols(symbols)
        return {"ok": True, "symbol": name, "size": symbols[name]}

    # ------------------------------------------------------------ offline test-fit plans
    @tool
    def vw_plan_list() -> dict[str, Any]:
        """List all saved offline spatial test-fit plans."""
        plans = []
        for p in sorted(_plan_dir().glob("*.json")):
            d = _read_json(p)
            if isinstance(d, dict) and "id" in d:
                plans.append(
                    {
                        "id": d["id"],
                        "name": d.get("name", ""),
                        "items": len(d.get("placements", [])),
                        "groups": len(d.get("groups", [])),
                        "applied": bool(d.get("applied")),
                    }
                )
        return {"ok": True, "plans": plans}

    @tool
    def vw_plan_create(
        room_uuid: str | None = None,
        room_points: list[list[float]] | None = None,
        obstacle_uuids: list[str] | None = None,
        obstacle_points: list[list[list[float]]] | None = None,
        unit_to_m: float | None = None,
        name: str = "",
        plan_id: str | None = None,
    ) -> dict[str, Any]:
        """Create a new offline spatial test-fit plan for a room.
        Provide `room_points` ([[x,y],...]) for fully offline planning, OR pass `room_uuid`
        (or omit both when a single closed polygon/polyline/rectangle is selected in Vectorworks)
        to pull geometry and document units directly from Vectorworks live."""
        warnings: list[str] = []
        units_info: dict[str, Any] | None = None
        state_sel: list[dict[str, Any]] = []

        need_live = room_points is None or bool(obstacle_uuids)
        if need_live:
            try:
                state = get_client().run_command("get_state", args={}, wrap_undo=False)
                state_sel = list(state.get("selection") or [])
                units_info = state.get("units")
                if unit_to_m is None and isinstance(units_info, dict):
                    unit_to_m = units_info.get("unit_to_m")
            except VWBridgeError as exc:
                return exc.to_dict()

        def _find_obj(uid: str) -> dict[str, Any]:
            for o in state_sel:
                if o.get("uuid") == uid:
                    return o
            raise ValueError(
                f"Object '{uid}' not found in current Vectorworks selection. "
                "Select the room/obstacle polygon in Vectorworks or pass room_points directly."
            )

        try:
            if room_points is None:
                if room_uuid is None:
                    cands = [o for o in state_sel if o.get("points") and o.get("closed")]
                    if len(cands) != 1:
                        return {
                            "ok": False,
                            "error": {
                                "code": "invalid_params",
                                "message": (
                                    f"Pass room_uuid or room_points ({len(cands)} closed shapes currently "
                                    f"selected: {[(c.get('uuid'), c.get('type_name')) for c in cands]})"
                                ),
                            },
                        }
                    room_uuid = cands[0]["uuid"]
                obj = _find_obj(room_uuid)
                if not obj.get("points"):
                    return {
                        "ok": False,
                        "error": {
                            "code": "invalid_params",
                            "message": f"Object {room_uuid} ({obj.get('type_name')}) has no readable polygon outline.",
                        },
                    }
                room_points = obj["points"]
                if obj.get("has_arcs"):
                    warnings.append("room has arc/curved vertices: treated as straight chords")
                if obj.get("points_from_bbox"):
                    warnings.append("room outline derived from rectangle bbox")
                if not obj.get("closed", True):
                    warnings.append("room polyline is open; treated as closed")

            obs = [[(float(pt[0]), float(pt[1])) for pt in poly] for poly in (obstacle_points or [])]
            for u in obstacle_uuids or []:
                obj = _find_obj(u)
                if not obj.get("points"):
                    return {
                        "ok": False,
                        "error": {"code": "invalid_params", "message": f"Obstacle {u} has no readable outline"},
                    }
                obs.append([(float(pt[0]), float(pt[1])) for pt in obj["points"]])

            existing = {p.stem for p in _plan_dir().glob("*.json")}
            pid = plan_id or f"plan{len(existing) + 1}"
            while plan_id is None and _plan_path(pid).stem in existing:
                pid += "x"

            plan = L.Plan(pid, room_points, obs, unit_to_m=unit_to_m, name=name)
            _save_plan(plan)
        except ValueError as exc:
            return {"ok": False, "error": {"code": "invalid_params", "message": str(exc)}}

        long_s, short_s = g.obb_size(plan.room)
        st = plan.stats()
        out: dict[str, Any] = {
            "ok": True,
            "plan_id": pid,
            "name": name,
            "room_vertices": len(plan.room),
            "obstacles": len(plan.obstacles),
            "room_area_units2": st["room_area_units2"],
            "bounding_rect_long_x_short": [round(long_s, 1), round(short_s, 1)],
            "long_axis_angle": round(g.principal_angle(plan.room), 2),
        }
        if units_info is not None:
            out["units"] = units_info
        if "room_area_m2" in st:
            out["room_area_m2"] = st["room_area_m2"]
        if warnings:
            out["warnings"] = warnings
        return out

    @tool
    def vw_plan_add_door(
        plan_id: str,
        x: float,
        y: float,
        width: float | None = None,
        hinge: str = "start",
        swing: str = "in",
        landing: float = 0.0,
    ) -> dict[str, Any]:
        """Register a door opening snapped to the nearest room wall edge.
        Add doors BEFORE furniture strategies so furniture avoids door swings (`swing='in'`)
        and landings. width defaults to 900 mm converted to document units."""
        try:
            plan = _load_plan(plan_id)
            eff_w = width if width is not None else S.mm_to_units(900.0, plan.unit_to_m)
            res = L.add_door(plan, x, y, width=eff_w, hinge=hinge, swing=swing, landing=landing)
            _save_plan(plan)
            return {"ok": True, "plan_id": plan.id, **res}
        except ValueError as exc:
            return {"ok": False, "error": {"code": "invalid_params", "message": str(exc)}}

    @tool
    def vw_plan_add_rows(
        plan_id: str,
        symbol: str,
        aisle: float,
        gap: float = 0.0,
        wall_clearance: float = 0.0,
        obstacle_clearance: float = 0.0,
        clearance: float = 0.0,
        pair_rows: bool = False,
        pair_style: str = "back_to_back",
        pair_gap: float = 0.0,
        facing: str = "-v",
        angle: float | None = None,
        try_both_orientations: bool = True,
        max_count: int | None = None,
        front_deg: float = 270.0,
        w: float | None = None,
        d: float | None = None,
        role: str = "rows",
        class_name: str | None = None,
    ) -> dict[str, Any]:
        """Offline planner: pack rows of a furniture symbol (desks, workstations, auditorium seating)
        maximising count across phases and orientations, respecting walls, obstacles, doors, and earlier groups."""
        try:
            plan = _load_plan(plan_id)
            spec = _spec(symbol, w, d, front_deg)
            res = L.add_rows(
                plan,
                spec,
                aisle=aisle,
                gap=gap,
                wall_clearance=wall_clearance,
                obstacle_clearance=obstacle_clearance,
                clearance=clearance,
                pair_rows=pair_rows,
                pair_style=pair_style,
                pair_gap=pair_gap,
                facing=facing,
                angle=angle,
                try_both_orientations=try_both_orientations,
                max_count=max_count,
                role=role,
                class_name=class_name,
            )
            _save_plan(plan)
            return _plan_result(plan, res)
        except ValueError as exc:
            return {"ok": False, "error": {"code": "invalid_params", "message": str(exc)}}

    @tool
    def vw_plan_add_perimeter(
        plan_id: str,
        symbol: str,
        gap: float = 0.0,
        corner_clearance: float = 0.0,
        wall_gap: float = 0.0,
        wall_clearance: float = 0.0,
        obstacle_clearance: float = 0.0,
        clearance: float = 0.0,
        align: str = "center",
        max_count: int | None = None,
        min_edge_length: float | None = None,
        longest_first: bool = True,
        edges: list[int] | None = None,
        front_deg: float = 270.0,
        w: float | None = None,
        d: float | None = None,
        role: str = "perimeter",
        class_name: str | None = None,
    ) -> dict[str, Any]:
        """Offline planner: line items along room perimeter walls with backs to the wall and fronts facing inward."""
        try:
            plan = _load_plan(plan_id)
            spec = _spec(symbol, w, d, front_deg)
            res = L.add_perimeter(
                plan,
                spec,
                gap=gap,
                corner_clearance=corner_clearance,
                wall_gap=wall_gap,
                wall_clearance=wall_clearance,
                obstacle_clearance=obstacle_clearance,
                align=align,
                max_count=max_count,
                min_edge_length=min_edge_length,
                longest_first=longest_first,
                edges=edges,
                role=role,
                class_name=class_name,
                clearance=clearance,
            )
            _save_plan(plan)
            return _plan_result(plan, res)
        except ValueError as exc:
            return {"ok": False, "error": {"code": "invalid_params", "message": str(exc)}}

    @tool
    def vw_plan_add_table_cluster(
        plan_id: str,
        table_symbol: str,
        chair_symbol: str | None = None,
        chairs_long: int | None = None,
        chairs_ends: int = 0,
        chair_gap: float = 100.0,
        chair_pullout: float = 0.0,
        circulation: float = 0.0,
        wall_clearance: float = 0.0,
        obstacle_clearance: float = 0.0,
        at: list[float] | None = None,
        angle: float | None = None,
        table_w: float | None = None,
        table_d: float | None = None,
        chair_w: float | None = None,
        chair_d: float | None = None,
        chair_front_deg: float = 270.0,
        table_class: str | None = None,
        chair_class: str | None = None,
    ) -> dict[str, Any]:
        """Offline planner: place a meeting/dining table with surrounding chairs at the roomiest spot (or `at=[x, y]`)."""
        try:
            plan = _load_plan(plan_id)
            table = _spec(table_symbol, table_w, table_d, 270.0)
            chair = _spec(chair_symbol, chair_w, chair_d, chair_front_deg) if chair_symbol else None
            res = L.add_table_cluster(
                plan,
                table,
                chair,
                chairs_long=chairs_long,
                chairs_ends=chairs_ends,
                chair_gap=chair_gap,
                chair_pullout=chair_pullout,
                at=at,
                angle=angle,
                wall_clearance=wall_clearance,
                obstacle_clearance=obstacle_clearance,
                circulation=circulation,
                class_name=table_class,
                chair_class_name=chair_class,
            )
            _save_plan(plan)
            return _plan_result(plan, res)
        except ValueError as exc:
            return {"ok": False, "error": {"code": "invalid_params", "message": str(exc)}}

    @tool
    def vw_plan_remove_group(plan_id: str, group: int) -> dict[str, Any]:
        """Remove a numbered placement group from a saved offline plan."""
        try:
            plan = _load_plan(plan_id)
            plan.remove_group(group)
            _save_plan(plan)
            return {"ok": True, "plan_id": plan.id, "remaining_items": len(plan.placements)}
        except ValueError as exc:
            return {"ok": False, "error": {"code": "invalid_params", "message": str(exc)}}

    @tool
    def vw_plan_summary(plan_id: str, list_items: bool = False) -> dict[str, Any]:
        """Summarize a saved offline plan: item counts by symbol/role, room area, footprint ratio, groups, and applied status."""
        try:
            plan = _load_plan(plan_id)
        except ValueError as exc:
            return {"ok": False, "error": {"code": "invalid_params", "message": str(exc)}}
        out: dict[str, Any] = {
            "ok": True,
            "plan_id": plan.id,
            "name": plan.name,
            "stats": plan.stats(),
            "groups": plan.groups,
            "doors": len(plan.doors),
            "applied": bool(plan.applied),
        }
        if list_items:
            out["items"] = [
                {k: (round(v, 2) if isinstance(v, float) else v) for k, v in p.items() if k != "offset"}
                for p in plan.placements
            ]
        return out

    @tool
    def vw_plan_check(
        plan_id: str,
        clear_width: float | None = None,
        turning_circle: bool = False,
    ) -> dict[str, Any]:
        """Check circulation connectivity (Minkowski disk grid from every door to every item,
        dead-end pockets, optional 1500mm wheelchair turning circle) and visual balance."""
        try:
            plan = _load_plan(plan_id)
        except ValueError as exc:
            return {"ok": False, "error": {"code": "invalid_params", "message": str(exc)}}
        cw = (
            clear_width
            if clear_width is not None
            else S.mm_to_units(float(S.CLEARANCES_MM["secondary_path"]), plan.unit_to_m)
        )
        td = (
            S.mm_to_units(float(S.CLEARANCES_MM["wheelchair_turning_diameter"]), plan.unit_to_m)
            if turning_circle
            else None
        )
        out = L.check_circulation(plan, cw, td)
        out["ok"] = True
        out["visual_balance"] = L.visual_balance(plan)
        out["visual_balance_note"] = "informational; primarily meaningful for lounge-type layouts"
        out["plan_id"] = plan.id
        return out

    @tool
    def vw_plan_apply(
        plan_id: str,
        layer: str | None = None,
        floor: str | None = None,
        replace: bool = False,
        standard_classes: bool = False,
        timeout_ms: int = 60000,
    ) -> dict[str, Any]:
        """Push an offline test-fit plan directly into the live Vectorworks document via `draw_batch`
        in a SINGLE Vectorworks undo step! Records placed UUIDs so `vw_plan_clear` or `replace=True`
        can cleanly remove/update them later."""
        try:
            plan = _load_plan(plan_id)
        except ValueError as exc:
            return {"ok": False, "error": {"code": "invalid_params", "message": str(exc)}}

        if not plan.placements:
            return {"ok": False, "error": {"code": "invalid_params", "message": "Plan has no placements"}}

        target_layer = layer
        if target_layer is None and floor:
            target_layer = f"{floor} Furniture Plan"

        guard = S.guard_reserved_layers(target_layer)
        if guard:
            return guard

        client = get_client()

        if plan.applied and plan.applied.get("uuids"):
            if not replace:
                return {
                    "ok": False,
                    "error": {
                        "code": "already_applied",
                        "message": (
                            f"Plan '{plan_id}' is already applied ({len(plan.applied['uuids'])} objects). "
                            "Pass replace=True to replace them or call vw_plan_clear first."
                        ),
                    },
                }
            try:
                client.run_command(
                    "delete_objects",
                    args={"uuids": list(plan.applied["uuids"])},
                    undo_name=f"AI: Clear Plan {plan_id}",
                    wrap_undo=True,
                    timeout_ms=timeout_ms,
                )
            except VWBridgeError as exc:
                return exc.to_dict()

        if standard_classes:
            used_classes: list[str] = []
            for p in plan.placements:
                if not p.get("class") and S.ROLE_CLASS.get(p["role"]):
                    p["class"] = S.ROLE_CLASS[p["role"]]
                if p.get("class") and p["class"] not in used_classes:
                    used_classes.append(p["class"])
            for cname in used_classes:
                entry = S.find_class(cname)
                if entry and entry[1] == cname:
                    prm = S.class_attrs(entry)
                    prm.pop("line_type", None)
                    try:
                        client.run_command(
                            "setup_class",
                            args=clean_params(prm),
                            undo_name=f"AI: Setup Class {cname}",
                            wrap_undo=True,
                        )
                    except VWBridgeError as exc:
                        return exc.to_dict()

        items = L.placement_batch_items(plan)
        symbols_cache = _load_symbols()
        unmeasured = sorted({p["symbol"] for p in plan.placements if p["symbol"] not in symbols_cache})

        try:
            batch_res = client.run_command(
                "draw_batch",
                args=clean_params({"layer": target_layer, "items": items}),
                undo_name=f"AI: Apply Plan {plan.id}",
                wrap_undo=True,
                timeout_ms=timeout_ms,
            )
        except VWBridgeError as exc:
            return exc.to_dict()

        placed_items = batch_res.get("items") or []
        uuids = [it["uuid"] for it in placed_items if isinstance(it, dict) and it.get("uuid")]
        errors = [it for it in placed_items if isinstance(it, dict) and it.get("error")]

        plan.applied = {"uuids": uuids, "layer": target_layer}
        _save_plan(plan)

        out: dict[str, Any] = {
            "ok": len(errors) == 0,
            "plan_id": plan.id,
            "layer": target_layer,
            "requested": len(items),
            "placed": len(uuids),
            "uuids": uuids,
        }
        if errors:
            out["errors"] = errors[:20]
        if unmeasured:
            out["warning"] = (
                "Some symbols were sized manually (no measured insertion offset); positions assume "
                f"insertion point is footprint centre: {unmeasured}"
            )
        return out

    @tool
    def vw_plan_clear(plan_id: str, timeout_ms: int = 30000) -> dict[str, Any]:
        """Delete from the live Vectorworks document all objects previously placed by `vw_plan_apply`."""
        try:
            plan = _load_plan(plan_id)
        except ValueError as exc:
            return {"ok": False, "error": {"code": "invalid_params", "message": str(exc)}}

        if not plan.applied or not plan.applied.get("uuids"):
            return {
                "ok": False,
                "error": {"code": "not_applied", "message": f"Plan '{plan_id}' has no applied objects to clear."},
            }
        uuids = list(plan.applied["uuids"])
        res = safe_command(
            "delete_objects",
            {"uuids": uuids},
            undo_name=f"AI: Clear Plan {plan.id}",
            wrap_undo=True,
            timeout_ms=timeout_ms,
        )
        if res.get("ok"):
            plan.applied = None
            _save_plan(plan)
            res["plan_id"] = plan.id
        return res

    return tools
